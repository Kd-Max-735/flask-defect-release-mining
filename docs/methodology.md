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

### RQ1 — 时间序列与变点

- 月度聚合：`total`（全部 issue）、`bugs`（缺陷 issue）、`bug_share`；
- 12 个月滚动均值平滑；
- PELT 变点检测（`ruptures`，`model="rbf"`，`min_size=6`），作用在月度缺陷量上；
- **惩罚系数 `pen` 必须做敏感性分析**（如 5 / 10 / 20），只报一个值等于隐去主观选择。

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
| （待填） | | | |

### 5.7 RQ4 生命周期与右删失

生命周期数据由 `python -m analysis.rq4.lifecycle --work-dir <快照目录>` 从独立快照、修复关联表和正式版本映射表生成。共同观察截止取 `MANIFEST.json` 中 Issue 完整采集结束、Git 快照采集完成和 Timeline 覆盖结束三个时间的最早值，并记录来源与 UTC 时区。它不由最后一个成功发布样本反推。

上报到修复、关闭、首次正式发布和修复到发布的时间均以 UTC 时间戳的实际总秒数除以 86,400 计算。确认修复且截止时没有已观察到的正式发布，按截止时间右删失。无唯一高可信修复关联、证据缺失、重复候选和时间异常的 Issue 单独标记，不当作右删失。负时间不截为零。重新打开问题沿用前序关联阶段的筛选，当前 `closed_at` 仍表示 Issue 快照中的关闭时间，因此它描述当前关闭状态，不等同于修复事件时间。

现有正式缺陷分类表尚未进入 main，当前数据是 2,782 条非 PR Issue 的探索性范围。生命周期队列包含 376 条唯一确认修复关联，其中 366 条在共同截止前观察到正式发布，10 条右删失；其余 2,406 条因证据缺失或未确认修复而排除。任何生存结果都只适用于该确认修复子群，不能推广到全部缺陷。

核对最新 `origin/main` 后发现新合入的 P2 原始资料来源为 `gitlab-org/gitlab-runner`，不是本研究的 `pallets/flask` Issue；因此不能作为 Flask 正式缺陷编号清单接入。当前可用的 Flask 关联输入仍没有 P2 正式分类字段。
