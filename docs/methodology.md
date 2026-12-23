# 方法论

本文档定义所有口径。**报告里的每个数字都应该能在这里找到对应的定义。**

---

## 1. 数据源与快照

| 项 | 定义 |
|---|---|
| 上游仓库 | `pallets/flask`（GitHub） |
| Issue 数据 | `GET /repos/{owner}/{repo}/issues?state=all&sort=created&direction=asc` |
| Timeline | `GET /repos/{owner}/{repo}/issues/{n}/timeline` |
| Git 数据 | 完整 clone 后本地抽取，不依赖 GitHub API |
| 快照记录 | 采集工作清单 `data/raw/MANIFEST.json`：采集时间、条数、上游 HEAD SHA |
| 公开冻结清单 | 仓库根 `MANIFEST.json`：`snapshot_id`、`coverage`、`source`、计数与 raw/processed 文件 SHA-256 |
| 观察边界 | `C_start = issues.first_created_at`；`C_end = issues.collected_at`；观察区间为 UTC 半开区间 `[C_start, C_end)`，字段也写入根 `MANIFEST.json` 的 `coverage`。区间外缺失不视为 0。 |

**为什么保留原始 JSON**：派生表的口径会随分析推进而调整，原始数据不动才能重算。
`data/raw/` 不入库，任何人用同一套脚本重采即可；受 API 时序影响，重采结果会有增量差异，
因此报告中所有数字都必须注明对应的快照时间。`python -m scripts.freeze_snapshot` 会独立
重数 raw JSONL/CSV 的行与首末时间，核对 `issues.csv` 行数，再写出仓库根 `MANIFEST.json`；
清单不包含 issue 正文或任何 token，原始文件仍留在本机 `data/raw/`。采集与派生文本统一用
LF 行尾写出，避免 Windows/Linux 的换行差异让清单 SHA-256 无法复核。

## 2. 时间口径

- 所有时间戳统一为 **UTC**。GitHub 返回的是 UTC；本地 Git 的时间带时区偏移，抽取时保留 ISO 格式，分析时转 UTC。
- **发布时间**取 tag 的 `creator_date`（`git for-each-ref %(creatordate)`）：
  - annotated tag → tagger 时间；
  - lightweight tag → 对应提交时间。
  两者语义略有差异，选定后不再混用；`git_tags.csv` 里同时保留 `tagger_date` 以便复核。
- 分析粒度：**周 / 月**。不做小时级分析——贡献者遍布全球，小时分布反映的是时区而非工作节奏。

## 3. Issue 与 PR 的区分

GitHub 的 `/issues` 端点同时返回 PR。判定规则：**存在 `pull_request` 字段即为 PR**。

- RQ1 / RQ2 的分母只用真正的 issue；
- PR 本身用于关联（PR 合并提交 → 发布版本）。

## 4. 缺陷判定（issue ≠ 缺陷）

两段式规则：

1. `is_bug_label`：labels 命中 `bug`、`type: bug`、`defect`、`regression` 等；
2. `is_bug_keyword`：**标题**命中 `error / crash / exception / traceback / fail / broken / regression / 报错` 等词；
3. `is_bug`：**有标签时用标签，无标签时退化为关键词**。

选择理由：Flask 的 label 覆盖率并非 100%，只靠标签会漏掉大量早期 issue；只靠关键词会把
"how to handle error" 这类提问误判为缺陷。分标签/关键词两列保留，便于在报告中做敏感性对比。

**验证**：P2 随机抽 250 条 issue 人工标注，两人独立标注后计算 Cohen's κ；
规则相对人工标注的 precision / recall 写进报告。κ < 0.6 时需修订判定规则。

## 5. issue → 修复提交 → 发布版本

### 5.1 修复提交的三个来源（按可靠性降序）

| 优先级 | 来源 | 依据 |
|---|---|---|
| 0 | `timeline_closed` | timeline 中 `closed` 事件的 `commit_id` |
| 1 | `cross_referenced_pr` | issue 被某 PR 交叉引用，取该 PR 的 `merge_commit_sha` |
| 2 | `commit_message` | 提交信息匹配 `fixes|closes|resolves #N` |

同一 issue 有多个来源时保留优先级最高者；`link_source` 字段记录来源，便于分来源对比。

### 5.2 提交 → 首个包含它的发布版本

对每个正式 tag 执行 `git rev-list <tag>` 得到可达提交集，建立 `提交 → 包含它的 tag` 反查表。
对某个修复提交，取：

- `first_tag`：版本号升序的第一个包含版本（默认口径）；
- `first_tag_by_date`：发布时间最早的那个包含版本。

两者可能不同——维护分支上打了补丁版本，发布时间早于主线的下一个 minor。
报告默认用 `first_tag`，差异在讨论章节说明。

### 5.3 正式发布的定义

正则 `^\d+(\.\d+){1,2}$`，即 `x.y` 或 `x.y.z`。**排除** `1.0rc1`、`0.10-dev`、`0.9b1` 等预发布标签。

### 5.4 关联率

`关联率 = 能连到修复提交的 issue 数 / issue 总数`，按来源和年份分别统计，写入 `link_report.json`。
这不是"数据质量瑕疵"，而是研究对象本身的性质：很多 issue 被维护者手动关闭，没有对应提交。
报告必须给出该比例，并讨论它对 RQ3 结论的影响。

### 5.5 RQ4 修复提交证据

RQ4 使用独立快照中的非 PR Issue、Timeline、提交清单和完整上游 Git 历史。高可信候选仅接受：Timeline `closed` 事件直接提供且可由 `git cat-file` 验证的提交；已合并、目标仓库为 `pallets/flask`、明确包含关闭目标 Issue 语法且 `merge_commit_sha` 可验证的 PR；或上游提交主题明确包含 `Fixes/Closes/Resolves #N` 且 SHA 可验证的提交。普通编号引用、未合并 PR、外部仓库 PR、缺少详情或不存在于本地上游历史的 SHA 作为未验证候选保留，不计为修复。

同一 Issue 若有多个不同的高可信 SHA，标记为多候选歧义并暂不选择。Issue 当前为 open，或在候选修复后重新打开且没有后续可验证关闭候选时，不作为最终关闭关联。候选按证据优先级、证据时间和 SHA 稳定排序，保留全部候选及选择理由。

P2 正式缺陷编号表接入前，统计范围标为探索性全体非 PR Issue，不把它解释为缺陷关联率。程序支持通过 `--defects-file` 提供正式缺陷编号 JSON 数组重新计算。

### 5.6 修复提交 → 首次正式发布

RQ4 只对已确认的修复 SHA 建立发布映射。正式 tag 按 `^\d+(\.\d+){1,2}$` 筛选，排除预发布标签；通过提交图可达关系判断 tag 是否包含修复提交。首次正式发布按候选 tag 的可信发布时间升序确定，不按版本号排序。annotated tag 使用 `tagger_date`，lightweight tag 使用目标提交时间作为代理并在结果中标明。所有时间统一为 UTC。

若 SHA 不在本地上游历史、存在多个未消歧修复 SHA、可达 tag 时间早于修复提交，或没有正式 tag 包含该 SHA，则保留相应状态，不断言修复已发布。仅有 cherry-pick 等价修改而原始 SHA 不可达时也不视为已映射。

## 6. 分析方法

### RQ1 — 缺陷上报率、结构性变点与上报行为漂移

**数据单元与窗口**

- 月度聚合（UTC）：`total` 只计 `kind == issue`，PR 单独计为 `prs`；
- 主分析窗口为 **2015-01 至最后一个完整月**（当前快照为 2026-11，共 143 个月）。
  完整月指整个月都落在 `MANIFEST.json` 的 `[C_start, C_end)` 内。2010–2014 只作背景，
  不进入 PELT 分析窗口；
- 面板保留观测范围内的全部月份；无记录的月份计数记为 0，分母为 0 时比率缺失，不做插值；
- 12 个月滚动均值只用完整月，`min_periods=12`。

**周粒度诊断**

- 周桶为周一 00:00 UTC 开始的 7 天半开区间；无记录周补 0，分母为 0 时比率缺失；
- 周粒度只用月度主窗口内的完整周（周起点不得早于窗口起点、周终点不得晚于最后完整月的下一个月首）。
  当前快照为 2015-01-05 至 2026-11-30，共 621 个完整周；2010–2014 仍只作背景；
- 13 周滚动只用完整周（`min_periods=13`）；计数列是周均，`bug_share_roll13` /
  `bug_share_keyword_roll13` 是 13 周合计的缺陷数 / 13 周合计的 issue 数（不是周占比的简单平均，
  避免零 issue 周把整段占比变成缺失）；
- 周粒度只作描述性分辨率补充，**不是 PELT 输入**。当前窗口有 9.8% 的周无 issue、47.5% 的周无缺陷；
  周计数稀疏且零膨胀，`pen` 也按月度计数校准，直接对周序列做 PELT 会改变推断尺度。

**指标与漂移校正**

- 主口径缺陷量 `bugs` 使用 `issues.csv:is_bug`（有标签时按标签，否则标题关键词；这是现有规则，
  仍待 P2 的人工标注与 κ 验证）；
- 对照口径 `bugs_keyword` 只使用 `is_bug_keyword`，完全忽略标签；
- 活动归一化：`bug_share = bugs / total`，即每 100 条 issue 中有多少条缺陷 issue；
  另报告 `bugs_keyword / total`、`label_coverage`（至少一个标签的 issue 比例）与 PR 量；
- 这三项用来区分三种解释：缺陷占比变化、标签/标题口径变化、以及整体上报/开发活动变化。
  PELT 的惩罚系数按月度**计数**校准，因此不把同一组 `pen` 直接施加到 0–1 比例的
  `bug_share` 上；对占比使用候选变点前后的月度均值与 12 个月滚动值作描述性核对。
- PR 活动只作背景，不作缺陷量的分母；它不能替代 issue 上报量，也不能证明"上报行为"的因果变化。

**PELT 与敏感性**

- 在分析窗口内对 `bugs`、`total`、`bugs_keyword` 三条月度计数序列分别做 PELT：
  `ruptures`，`model="rbf"`，`min_size=6`；
- **惩罚系数必须做敏感性分析**：主网格为 `pen ∈ {5, 10, 20}`，主报告值为 `pen=10`；
- 输出中的 `change_month` 是新段第一个月，`previous_month` 是旧段最后一个月，边界在两者之间；
  同时保留 `n_breaks=0` 的显式行，不把"未检出"写成缺失；
- 报告列出每个变点由哪些惩罚值支持；未在多个取值下重复出现的点只作候选，不表述为
  稳健结构断点。PELT 结果只描述均值结构变化，不提供因果解释或 p 值；
- 项目史事件只使用可核对的正式 release 标签（当前为 1.0、2.0.0、3.0.0）作图上的
  定位标记；仓库数据本身不能给出"引入 PR 流程"等未打标签治理变更的唯一日期。

### RQ2 — 发布事件研究

- 锚点：分析窗口内的每次正式发布；窗口 ±8 周，按周对齐；
- 归一化：基线 = 该发布前 26 周的周均缺陷数（剔除窗口期），纵轴为 `本周缺陷数 / 基线`；
- 按 `major / minor / patch` 分组，画均值与 95% 置信区间（用各发布的标准误近似）；
- 已知问题：相邻发布窗口可能重叠，导致样本不独立；报告中需说明，不做强推断。

### RQ3 — 生存分析

- 事件定义：修复提交首次被某个正式 tag 包含；
- 时长：`first_tag_date - created_at`（天）；
- 删失：到快照时间仍未进入任何正式版本 → 右删失，时长取 `snapshot_at - created_at`；
- 快照时间取数据中最晚的发布日；
- 估计：Kaplan–Meier 分组曲线（核心成员 / 外部贡献者）；
- 协变量：评论数、标题长度、正文长度、是否核心成员——仅作控制，不作因果解释。

## 7. 可复现性

1. `cp .env.example .env` 并填入只读 PAT；
2. `pip install -r requirements.txt`；
3. `python scripts/run_all.py`；
4. **复现验收**：在全新 clone 中执行同样步骤，`figures/` 下的图与提交版本一致。

`data/raw/` 不入库是有意为之：数据体积大，且 GitHub 用户内容的再分发存在许可灰区。
入库的是采集脚本与派生表，保证"任何人能在自己机器上重建"。

## 8. 参数与口径变更记录

| 日期 | 变更 | 原因 | 影响 |
|---|---|---|---|
| 2026-12-22 | RQ1：主窗口固定 2015-01 至最后完整月；12 月滚动改为只用完整月（`min_periods=12`）；PELT 主序列为 `bugs`，并对 `total`、`bugs_keyword` 复核；`bug_share` 不套用同数值 `pen`，改用候选点前后均值与滚动值核对；新增 `label_coverage`、PR 活动作为漂移诊断 | 避免早期口径差异、把计数尺度惩罚套到比例上、以及把标签口径漂移误读成缺陷趋势 | RQ1 月度表、变点表、图与第 5.1 节；不影响 RQ2–RQ4 |
| 2026-12-23 | RQ1：新增周粒度诊断（UTC 周一 7 天周桶、补零、13 周滚动、占比重采样为 13 周合计 bugs/total）；不把周序列输入 PELT | 补齐 README 的周/月粒度要求，同时保留月度 PELT 的尺度一致性 | RQ1 周表、周诊断图、第 5.1 节；不改变月度变点结论 |

### 5.7 RQ4 生命周期与右删失

生命周期数据由 `python -m analysis.rq4.lifecycle --work-dir <快照目录>` 从独立快照、修复关联表和正式版本映射表生成。共同观察截止取 `MANIFEST.json` 中 Issue 完整采集结束、Git 快照采集完成和 Timeline 覆盖结束三个时间的最早值，并记录来源与 UTC 时区。它不由最后一个成功发布样本反推。

上报到修复、关闭、首次正式发布和修复到发布的时间均以 UTC 时间戳的实际总秒数除以 86,400 计算。确认修复且截止时没有已观察到的正式发布，按截止时间右删失。无唯一高可信修复关联、证据缺失、重复候选和时间异常的 Issue 单独标记，不当作右删失。负时间不截为零。重新打开问题沿用前序关联阶段的筛选，当前 `closed_at` 仍表示 Issue 快照中的关闭时间，因此它描述当前关闭状态，不等同于修复事件时间。

截至 2026-12-21 生命周期表生成时，正式缺陷分类表尚未进入 main，队列按 2,782 条非 PR Issue 的探索性范围构建。生命周期队列包含 376 条唯一确认修复关联，其中 366 条在共同截止前观察到正式发布，10 条右删失；其余 2,406 条因证据缺失或未确认修复而排除。任何生存结果都只适用于该确认修复子群，不能推广到全部缺陷。

当时核对 `origin/main` 发现 P2 原始资料来源为 `gitlab-org/gitlab-runner`，不是本研究的 `pallets/flask` Issue，因此未将其作为 Flask 缺陷分类输入。2026-12-22 主线更新后，Flask `issues.csv` 已提供规则生成的 `is_bug` 字段，后续 RQ4 生存分析按此字段筛选，详见 5.8。

### 5.8 RQ4 Kaplan–Meier 生存分析

分析入口 `python -m analysis.04_lifecycle_survival` 将最新 `data/processed/issues.csv` 的 `is_bug=True` Issue 与已提交的 RQ4 生命周期表按 Issue 编号连接。分析队列只包括 `observed_release` 和 `right_censored_unreleased` 两种状态。事件表示首次正式发布，删失时长取 RQ4 生命周期表中共同观察截止减去 Issue 上报时间。共同截止沿用完整 Issue、Git 和 Timeline 快照中的最早覆盖时间，不随 P2 缺陷分类更新而延长。

KM 生存函数表示 Issue 自上报以来仍未进入正式发布的概率。报告 7、30、90、180、365 天生存概率及 Greenwood 对数-对数 95% 置信区间，并以一减生存概率得到累计发布概率和相应区间。中位生存时间为曲线首次降至 0.5 的时间；曲线未达到 0.5 时记为尚不可估计。仅在最大随访时间内给出时间点估计，不外推至数据支持范围之外。已发布样本的时延分位数与含删失的 KM 估计分别报告。

### 5.9 RQ4 上报时影响因素与修复后等待

Cox 分析的队列沿用 `survival_cohort.csv`，事件是修复提交首次进入正式版本，右删失时长截至共同观察截止。上报年份作为线性协变量，上报时距离上一次正式版本的天数按三分位分层进入模型，以允许不同发布周期位置具有不同基线风险。作者的最终 `author_association`、评论数、关闭时间、修复后 AST 变化和最终发布等待时间不进入基线模型，因为当前数据不能可靠还原这些值在上报时已知。使用 0.01 ridge 惩罚缓解小样本拟合不稳定，并报告 HR、95% 区间、p 值、样本和事件数及 Schoenfeld 秩变换比例风险检验。HR 大于 1 表示模型假设成立时更高的正式发布即时率，不作因果解释。检查仅使用 `confidence=high` 的修复关联子集重算。样本过少或比例风险诊断提示不满足时，结果作为探索性关联并配合描述，不作确认性推断。

AST 分析从本地 Flask Git 对象库读取确认修复提交及其父提交中的 Python 源码。普通提交与唯一父提交比较；合并提交使用第一父提交作为主线基线并在输出中标记。纳入 `flask.py`、`flask/`、`src/flask/` 及 `tests/` 下 Python 文件，排除文档、生成物和其他非 Python 文件。新增和删除文件按空 AST 处理；重命名由 Git `-M` 识别。函数以嵌套作用域名和规范化 AST 比较，因此函数体变更也计为修改；异步函数和受影响类另计。语法解析失败显式进入失败数量与覆盖率，不能解释为没有代码变化。修复后等待从修复提交时间开始，已发布事件使用首次正式发布时间，删失记录使用共同观察截止。按变更 Python 文件数中位数分组作 KM 与 log-rank 探索性比较。
