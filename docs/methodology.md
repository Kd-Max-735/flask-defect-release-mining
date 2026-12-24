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
报告必须给出该比例，并讨论它对 RQ4 结论的影响。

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

**窗口敏感性**

- 主窗口为 2015-01 起；按 W1 的 2018 年后子集要求，另以 2018-01 为起点、相同终点
  （最后完整月）和相同 PELT 设置重跑，作为稳健性检查；当前快照两个窗口分别为
  143 / 107 个月；
- 只改变起点，不改 `pen`、`model`、`min_size` 或序列定义；每个窗口独立输出
  `rq1_window_sensitivity.csv`，`break_index` 相对于该窗口自己的月度序列；
- 该检查只比较两个预设起点，不对所有可能切分穷举；变点边界为 2024-03 还是 2024-04
  这类月份差异仍属同一时间邻域的预探索性证据，不表述为因果或确认性发现。

### RQ2 — 发布事件研究

- 锚点：分析窗口内的每次正式发布；窗口 ±8 周，按周对齐；
- 归一化：基线 = 该发布前 26 周的周均缺陷数（剔除窗口期），纵轴为 `本周缺陷数 / 基线`；
- 按 `major / minor / patch` 分组，画均值与 95% 置信区间（用各发布的标准误近似）；
- 已知问题：相邻发布窗口可能重叠，导致样本不独立；报告中需说明，不做强推断。

### RQ3 — 发布类型异质性：三类正式发布前后的缺陷 issue 上报变化

> 状态（2026-12-24 D9 同步）：本节以 D2–D8 实际实现与产物为准（协议 v1.3）；D9 只同步文档，不新增分析、不改主口径。RQ3 当前输入是 P3 按用户指示于 2026-12-18 用共享采集/派生脚本本地重建的真实快照（2,784 issue / 2,875 PR；`issues.csv` 5,659 行；采集完成 `2026-12-18T10:48:48Z`；上游 Git HEAD `49943b5a…`），不是 P1/P2 正式交付，也不是 RQ1 使用的 2026-12-22 快照；`is_bug` 沿用仓库既有规则、尚未获 P2 正式确认。现行 RQ3 的所有输出使用 `rq3_release_type_*`、`rq3_type_*`、`rq3_release_*` 或 `rq3_release_diagnostics*` 前缀；旧 `rq3_survival_input.csv`、`rq3_cox_summary.csv` 是旧三问编号遗留，归 RQ4，不属于本节。

**正式发布与类型**

- 正式标签沿用 `RELEASE_TAG_RE = ^\d+(?:\.\d+){1,2}$`（`x.y` 或 `x.y.z`），排除预发布/开发标签；锚点为 `creator_date`（annotated 取 tagger、lightweight 取提交时间），统一转 UTC。
- 发布类型只由版本号语法判定：两段式 `x.y` 先补为 `x.y.0`，记三元组为 `(x,y,z)`；`y=0 且 z=0` → `major`，`z=0 且 y>0` → `minor`，`z>0` → `patch`。不按发布日期、提交内容或版本规模推断；唯一真相源为 `analysis/release_types.py::classify_release`（旧 `analysis/02` 的 `release_kind` 仅作 R5 替代分类）。
- 当前快照：69 个原始标签 → 60 个正式发布；16 个早于 2015-01-01 仅作背景；2015-01-01 起的 44 个候选全部纳入（major 3 / minor 7 / patch 34，排除 0），窗口底表 44 × 16 = 704 行。逐条排除与哈希见 `rq3_release_windows_meta.json`。

**事件窗口与基线**

- 对每个 release `r`，锚点为 `a_r`；`week_offset=k` 的周桶为 UTC 半开区间 `[a_r+k周, a_r+(k+1)周)`（7×24 小时，不是自然周）。主事件窗口固定为 `-8…+7` 共 16 桶，其中 `-8…-1` 为发布前、`0…+7` 为发布后；不以自然周或所谓“±8 周”替代精确偏移。
- 主基线为发布前 `-26…-9` 共 18 桶，`baseline_weekly_bugs_r = 基线桶合格缺陷数 / 18`；`ratio_{r,k} = bug_count_{r,k} / baseline_weekly_bugs_r`，仅在基线 `>0` 时有定义。只计 `kind == issue` 且 `is_bug` 为真的记录，按 `created_at` 的 UTC 时刻归桶，不计 PR。完整窗口、覆盖 `C_start <= anchor−26周` 与 `C_end >= anchor+8周`、基线 `>0` 为纳入前提；不完整窗口不补零、不静默删除。

**指标、主对比与区间**

- 逐 release：`Pre_r = mean(ratio_{r,-8…-1})`（8 桶等权），`Post_r = mean(ratio_{r,0…+7})`（8 桶等权），`Δ_r = Post_r − Pre_r`；某周缺失不按剩余周重算均值。
- 类型汇总：在类型 `g` 内对 release 的 `Pre_r/Post_r/Δ_r` 取等权算术平均（`n_g` 为该类型 release 数，不是周数或 issue 数）；`Prē_g/Post̄_g` 为辅助水平描述，主对比是三个固定的两两 `Δ` 均值差（前者减后者）：`major−minor`、`major−patch`、`minor−patch`，不是 `Post` 的组间差。
- 区间：按发布类型分层的 release 级非参数 bootstrap。每个情景独立初始化 `numpy.random.PCG64(20261216)`，`B=10,000`；对每个非空类型 `g` 有放回抽 `n_g` 个 release 的完整 `(Pre,Post,Δ)` 三元组；类型顺序 `major→minor→patch`，组内按 `release_date` UTC 升序、`tag` 升序；用同一批重采样同时计算组内 `Pre/Post/Δ` 与三个两两差值，取 `numpy.quantile(method="linear")` 的 2.5%/97.5% 百分位为 95% CI。点估计始终是原始完整样本统计量。`n_g=0` 记 `empty_group`（NA）；`n_g=1` 点估计保留但 CI 记 NA（`single_release`），不报假窄区间。不计算 p 值、不做周级 t 检验，全部为探索性描述，不宣称确认性显著或因果。

**预设稳健性 R1–R5（全部报告，主口径不替换）**

- **R1 中位数**：同一 44 个 release 的 `Pre/Post/Δ` 不变，类型内汇总改为样本中位数；每次 bootstrap 重新计算中位数及两两 `Δ` 中位数差（替代估计量/对比量，不称主对比）。
- **R2 基线长度 13/52 周**：按协议 v1.3 §6 的 P3 可执行解释“回看 `L` 周再剔除事件窗”，有效基线为 `-13…-9`（5 桶、n=40，排除 4 个替代基线为 0 的 tag）与 `-52…-9`（44 桶、n=44）；从冻结 `issues.csv` 重新点算替代基线、ratio 与 `Pre/Post/Δ` 并重新判定纳入。该解释未获 P2 书面确认。
- **R3 低基线**：从主分析 44 个 release 中严格排除主基线周均 `<1` 的 28 个（`=1.0` 保留），剩 n=16（major 1 / minor 4 / patch 11），不重算逐 release 指标。
- **R4 贪心非重叠子集**：在主分析 44 个 release 上按 `(anchor UTC 升序, tag 升序)` 贪心接受与已接受窗口无正时长交集的窗口，边界相接允许；得 n=16（major 1 / minor 3 / patch 12）。主样本 41/44（93.18%）与其他窗口重叠；日历不交叠不等于观测独立。
- **R5 旧分类**：仅在主样本上把共享 `kind` 替换为冻结的旧 `release_kind`（`0.11`、`0.12` 由 minor 改判 patch），其余计数、基线、ratio 与 `Pre/Post/Δ` 不变，得 n=3/5/36；不改 `analysis/02`，不写回主指标。
- 汇总产物 `rq3_type_robustness.csv` 为 7 情景（main + R1 + R2-13 + R2-52 + R3 + R4 + R5）×（3 组 + 3 对比）= 42 行；仅 main 的 6 行 `is_primary_design=True`，全部 `replaces_main=False`。方向统计为派生列，最终解释以 `docs/findings.md` 与报告 §5.3 为准。

**解释边界**

- 因变量是 `is_bug` 识别的 issue 上报量，不是真实缺陷数量；`is_bug` 误判、标签覆盖/上报习惯漂移、快照与 RQ1 不同都会影响比值。窗口重叠（41/44）与低基线（28/44）按协议保留在主口径，release 级 bootstrap 不修复时间依赖，可能低估不确定性；低基线可能放大 ratio。major 仅 3 个 release，均值受个别 release 影响；R3/R4 中 major 单例的 CI 为 NA。预设稳健性显示点估计方向一致为正，但 minor−patch 在 R1、R2-13、R3、R4 区间跨 0，不能称稳健、显著或因果。正式冻结输入或 P2 规则若到达，须核对哈希并重跑全部 RQ3 派生结果。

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
| 2026-12-24 | RQ1：按 W1 的 2018 年后子集增加窗口敏感性（2015-01 与 2018-01 两个起点，终点与 PELT 参数不变） | 检验候选是否由早期样本驱动 | 新增 `rq1_window_sensitivity.csv`；报告说明仅关键词的 2023-10 依赖主窗口 |
| 2026-12-24 | 无参数口径变更；D9 将 RQ3 发布类型异质性方法、字段与入口同步为 D2–D8 实际实现（协议 v1.3）：共享分类/`-8…+7` 16 窗/`-26…-9` 18 桶基线、release 级 `Pre/Post/Δ` 与两两差值、`seed=20261216`/`B=10,000` 分层 bootstrap、R1–R5（含 R2 的 P3 可执行解释与 R5 旧分类）；并标注旧 `rq3_survival_*`/`rq3_cox_*` 为 RQ4 遗留名 | D8 时预留给 D9 的方法/字典/索引同步；如实区分 RQ3 发布类型异质性与 RQ4 生命周期 | 仅文档对齐；不改输入、主口径与已有结果，不需要重跑数值 |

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
