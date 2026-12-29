# 数据字典

**改字段必须同步本文档**，否则 CI 与 `scripts/validate.py` 会对不上。

CSV 为 UTF-8，多数派生表带 BOM 方便 Excel 打开，部分分析输出不带 BOM；读取统一使用 `utf-8-sig`。时间字段为 ISO 8601 UTC。

---

## data/raw/（不入库，脚本可重建）

| 文件 | 内容 |
|---|---|
| `issues.jsonl` | `/issues` 端点原始对象，每行一条（含 PR） |
| `timeline.jsonl` | 每行 `{"issue": N, "events": [...]}`，只保留关联分析需要的字段 |
| `git_tags.csv` | 上游 tag 清单 |
| `git_commits.csv` | 上游提交清单（`--all`） |
| `git_meta.json` | 上游 HEAD、tag 数、提交数、采集时间 |
| `MANIFEST.json` | 全局快照清单：各数据集条数、采集时间 |
| `upstream/` | 上游 Git 仓库 clone |
| `cache/` | GitHub API 响应缓存（每请求一个文件） |

### `git_tags.csv`

| 字段 | 类型 | 说明 |
|---|---|---|
| `tag` | str | 标签名，如 `2.2.2` |
| `object_type` | str | `tag`（annotated）或 `commit`（lightweight） |
| `tagger_date` | ISO/空 | annotated tag 的打标签时间；lightweight 为空 |
| `creator_date` | ISO | **发布时间口径**：annotated 取 tagger，lightweight 取提交时间 |
| `object_sha` | str | tag 对象或提交的 SHA |
| `target_sha` | str | tag 指向的提交 SHA |

### `git_commits.csv`

| 字段 | 类型 | 说明 |
|---|---|---|
| `sha` | str | 提交完整 SHA |
| `author_name` / `author_email` | str | 作者（用于识别核心成员，报告中做聚合，不点名评价） |
| `authored_at` / `committed_at` | ISO | 作者时间 / 提交时间 |
| `is_merge` | 0/1 | 是否合并提交 |
| `parents` | str | 父提交 SHA，空格分隔 |
| `subject` | str | 提交信息首行 |
| `message` | str | 完整提交信息（subject 与正文，用于识别正文中的关闭语句）；旧快照缺失此列时质量检查会标记不完整 |

## 根目录 `MANIFEST.json`（P1 公开冻结清单，入库）

由 `python -m scripts.freeze_snapshot` 从已跟踪的稳定交付物生成，用于校验入库 CSV、图和文档的字节一致性。它不包含 issue 原文、token，也不声称本地 `data/raw` 与该快照一致；原始数据需另行采集且不入库。

| 字段 | 说明 |
|---|---|
| `manifest_schema` | 清单结构版本，当前为 2 |
| `dataset` | 数据集名 |
| `snapshot_id` | 本次 issue 列表采集完成时间（UTC），与 `coverage.C_end` 相同 |
| `scope` | 是否为 `issues` / `pull_requests` / `git_tags` / `git_commits` / `timeline` 冻结；P1 当前不冻结 timeline |
| `coverage.C_start` / `C_end` | 观察区间 UTC 半开边界；分别等于 `issues.first_created_at` / `issues.collected_at` |
| `coverage.interval` | 固定为 `[C_start, C_end)` |
| `coverage.derived_from` | 两个边界的原始字段来源 |
| `source` | 上游仓库、issue 接口、Git remote 与 clone HEAD SHA |
| `counts` | issue、PR、Git tag、commit、缺陷 issue 与标签覆盖率；`timeline_issues` 不在范围内时为 null |
| `release_tag_pattern` | 正式发布标签正则（与 `scripts.config.RELEASE_TAG_RE` 一致） |
| `files.processed[]` / `figures[]` / `reports[]` | 已跟踪稳定交付物的路径、SHA-256、字节数、CSV 行数与 `tracked=true` |
| `provenance.raw_snapshot_included` | 固定为 false：raw 不随仓库分发，本地 raw 不属于此清单 |
| `provenance.volatile_audit_files` | 含 `generated_at`、每次重放都会变化的审计 JSON；不进入内容冻结 |
| `notes` | 冻结范围与使用注意事项 |

清单从 `issues.csv` 重新计算 issue/PR/缺陷数和标签覆盖率，并对每个已跟踪稳定交付物取 SHA-256；`--check` 只比较现有清单，不写入。旧 raw 清单构建函数保留为 `--from-raw` 显式入口，不用于公开检出。

## data/processed/（入库）

### `issues.csv` — 全部 issue + PR

| 字段 | 类型 | 说明 |
|---|---|---|
| `number` | int | issue/PR 编号，唯一 |
| `kind` | str | `issue` 或 `pr` |
| `state` | str | `open` / `closed` |
| `created_at` / `closed_at` | datetime | UTC |
| `created_year` / `created_month` | int/str | 派生字段，`created_month` 形如 `2023-05` |
| `author` | str | 提交者登录名 |
| `author_association` | str | `OWNER / MEMBER / COLLABORATOR / CONTRIBUTOR / NONE` |
| `comments` | int | 评论数（不含正文） |
| `labels` | str | 分号分隔的标签名 |
| `label_count` | int | 标签数 |
| `title_len` / `body_len` | int | 字符长度，不保留原文 |
| `is_bug_label` | bool | 标签判定为缺陷 |
| `is_bug_keyword` | bool | 标题关键词判定为缺陷 |
| `is_bug` | bool | 最终判定（有标签用标签，否则用关键词） |
| `is_merged` / `merged_at` / `merge_commit_sha` | bool/datetime/str | 仅 PR 有值 |
| `is_core_author` | bool | `author_association` 属于 OWNER/MEMBER/COLLABORATOR |
| `time_to_close_days` | float | 关闭耗时（天），未关闭为空 |

### 旧 P1 关联表（已不在现行主链）

`issue_fix_release.csv`、`issue_lifecycle.csv` 与 `link_report.json` 是早期三问脚手架的旧口径，已由 RQ4 的独立关联/发布/生命周期表替代，**不是现行主链交付，也不要求入库**。现行关联质量与样本筛选请看 `data/processed/rq4/linkage_summary.json`、`lifecycle_summary.json`、`coverage_screening.csv` 及 `analysis/rq4/README.md`。校验器已不再把旧三表缺失当警告。

### `dataset_summary.json`

数据规模摘要：issue / PR 数、时间范围、规则缺陷数、标签覆盖率。缺陷是共享 `is_bug` 规则口径，不是人工验证真值。

### `rq1_monthly.csv` — RQ1 月度面板

| 字段 | 类型 | 说明 |
|---|---|---|
| `created_at` | datetime | 月首日（UTC），含完整月与边界不完整月 |
| `total` | int | 当月 `kind == issue` 的数量（不含 PR） |
| `bugs` | int | 主口径缺陷 issue 数（`is_bug`） |
| `bug_share` | float | `bugs / total`；`total == 0` 时为空 |
| `bugs_keyword` | int | 仅标题关键词口径缺陷 issue 数（`is_bug_keyword`） |
| `bug_share_keyword` | float | `bugs_keyword / total`；`total == 0` 时为空 |
| `label_coverage` | float | 当月至少有一个 label 的 issue 占比；`total == 0` 时为空 |
| `prs` | int | 当月 PR 数（`kind == pr`） |
| `total_roll12` / `bugs_roll12` | float | 12 个月滚动均值，只用完整月 |
| `bug_share_roll12` | float | 月度 `bug_share` 的 12 个月滚动均值 |
| `bugs_keyword_roll12` / `bug_share_keyword_roll12` | float | 仅关键词口径的 12 个月滚动均值 |
| `label_coverage_roll12` | float | 标签覆盖率的 12 个月滚动均值 |
| `prs_roll12` | float | PR 的 12 个月滚动均值 |
| `is_complete_month` | bool | 该月是否完整落在根 `MANIFEST.coverage` 的 `[C_start, C_end)` |
| `in_analysis_window` | bool | 完整月且不早于 `2015-01`（当前快照为 2015-01–2026-11） |

所有滚动列均使用 `min_periods=12`；不完整月不参与滚动，但保留在表中便于复核边界。
`total` 是 issue 量而非 PR 量；`bug_share` 是对整体 issue 上报活动的归一化，不是缺陷"概率"。

### `rq1_weekly.csv` — RQ1 周粒度诊断面板

由同一入口生成，只作描述性分辨率补充，不输入 PELT。周定义为 **UTC 周一 00:00 起、7 天半开周桶**
（`[week_start, week_end)`）；范围内无记录的周补 0，分母为 0 时比率缺失。
表包含观测范围内的全部周（含边界不完整周），用两个布尔列标识窗口。

| 字段 | 类型 | 说明 |
|---|---|---|
| `week_start` / `week_end` | datetime | 周一 00:00 UTC / 下一个周一 00:00 UTC |
| `total` | int | 当周 `kind == issue` 的数量（不含 PR） |
| `bugs` | int | 主口径缺陷 issue 数（`is_bug`） |
| `bug_share` | float | `bugs / total`；`total == 0` 时为空 |
| `bugs_keyword` | int | 仅标题关键词口径缺陷 issue 数 |
| `bug_share_keyword` | float | `bugs_keyword / total`；`total == 0` 时为空 |
| `label_coverage` | float | 当周至少有一个 label 的 issue 占比；`total == 0` 时为空 |
| `prs` | int | 当周 PR 数 |
| `total_roll13` / `bugs_roll13` | float | 13 周滚动均值，只用完整周，`min_periods=13` |
| `bug_share_roll13` | float | 13 周滚动口径的缺陷占比：`bugs_roll13 / total_roll13`（加权，不是周占比的简单平均） |
| `bugs_keyword_roll13` / `bug_share_keyword_roll13` | float | 仅关键词口径的 13 周滚动计数 / 加权占比 |
| `prs_roll13` | float | PR 的 13 周滚动均值 |
| `is_complete_week` | bool | 该周是否完整落在根 `MANIFEST.coverage` 的 `[C_start, C_end)` |
| `in_analysis_window` | bool | 完整周且落在月度主窗口范围内（当前快照为 2015-01-05–2026-11-30，621 周） |

周表不计算 `label_coverage` 的滚动列；月度标签覆盖率见 `rq1_monthly.csv`。

### `rq1_changepoints.csv` — PELT 变点 long 表

由 `python -m analysis.01_overview` 生成。`series` 取 `bugs`（主口径）、`total`、`bugs_keyword`；
每行一个检出点；`n_breaks == 0` 的行保留空字段，表示该序列/惩罚值未检出。

| 字段 | 说明 |
|---|---|
| `series` / `pen` | 序列名 / PELT 惩罚系数 |
| `n_breaks` | 该序列在该惩罚值下的变点个数 |
| `break_order` | 该惩罚值内第几个变点（1 起） |
| `change_month` | 新段第一个月（`YYYY-MM`） |
| `previous_month` | 旧段最后一个月；边界在两者之间 |
| `break_index` | 该月在分析窗口月度序列中的 0 基位置 |

### `rq1_window_sensitivity.csv` — 起窗口稳健性

在相同终点与相同 PELT 设置下比较 2015-01 与 2018-01 两个起点（2018-01 对应 W1 的 2018 年后子集）。
每行是某个窗口 × 序列 × 惩罚值的一个检出点；未检出时保留 `n_breaks=0` 的空字段行。
`break_index` 相对于该窗口自己的月度序列，`window_start` / `window_end` 为该窗口的首末分析月。

| 字段 | 说明 |
|---|---|
| `window` | 窗口标签，如 `2015-01`、`2018-01`（起点） |
| `window_start` / `window_end` | 该窗口首末完整月（`YYYY-MM`） |
| `n_months` | 该窗口的完整月数（当前为 143 / 107） |
| `series` / `pen` / `n_breaks` / `break_order` | 同 `rq1_changepoints.csv` |
| `change_month` / `previous_month` / `break_index` | 同 `rq1_changepoints.csv`，但索引相对本窗口 |

### `rq1_shift_summary.csv` — 候选变点前后的月度均值

以主口径 `pen=10` 的候选变点为界，对完整分析窗口做描述性前后对比；不计算 p 值。
`pre_mean`/`post_mean` 是月度序列的算术平均，`pct_change` 以百分比记录；`ratio = post / pre`。

| 字段 | 说明 |
|---|---|
| `break_month` | 候选新段起始月（`YYYY-MM`） |
| `metric` | `total` / `bugs` / `bugs_keyword` / `bug_share` / `bug_share_keyword` / `label_coverage` / `prs` |
| `pre_mean` / `post_mean` | 变点前、后的月度均值 |
| `difference` | `post_mean - pre_mean` |
| `ratio` / `pct_change` | `post_mean / pre_mean` 及其百分比变化 |
| `n_pre` / `n_post` | 变点前、后参与计算的完整月数 |

### `rq1_changepoints_meta.json` — RQ1 审计元数据

记录根快照 ID、`MANIFEST.json` 和 `issues.csv` 的 SHA-256、输入 `rq3_release_inventory.csv`
哈希、月度分析窗口、缺陷口径、12 个月滚动定义、行为漂移诊断说明、`weekly_diagnostic`
（周定义、周数、起止、13 周滚动、零 issue/零缺陷周比例及“不输入 PELT”的说明）、PELT 参数
（`ruptures` 版本、rbf、`min_size=6`、pen 网格与主惩罚）、三个序列的检出结果、
`window_sensitivity`（2015-01 / 2018-01 起点的窗口信息与各窗口结果）、主候选月份、
major 发布日期和解释边界。主候选只来自主口径 `bugs` 的默认 `pen`；没有检出的组合写成空列表，不写缺失。

### `rq2_event_windows.csv` — RQ2/RQ3 共享事件窗口（2026-12-27 快照）

| 字段 | 说明 |
|---|---|
| `tag` / `release_date` / `kind` | 共享正式发布清单的 tag、UTC 锚点、`classify_release` 类型（major/minor/patch） |
| `week_offset` | 相对发布锚点的周偏移（-8…+7，共 16 个 UTC 半开周桶） |
| `bug_count` | 该周 `kind=issue` 且 `is_bug` 为真的记录数（不含 PR） |
| `baseline_weekly_bugs` | 发布前 -26…-9 共 18 周的周均缺陷数（不含事件窗） |
| `ratio` | `bug_count / baseline_weekly_bugs`（三小数；零基线时为空） |

由 `python -m analysis.02_release_event_study` 从 `issues.csv` 与共享发布清单生成并入库；旧版本曾由 P3 临时生成且不入库，现已统一到当前快照。

### RQ2 总体事件研究新增表

| 文件 | 字段/内容 |
|---|---|
| `rq2_data_flow.csv` | 采集、缺陷规则与发布筛选长表：`stage, step, count, denominator, fraction, notes`；逐项记录 5,659→2,784 issue、637 规则缺陷、60→44 release 及重叠/低基线/非重叠计数 |
| `rq2_definition_sensitivity.csv` | 五种预先命名缺陷定义的 `definition, definition_label, rule_expression, bug_issues, eligible_releases, pre, post, delta, *_ci_*, delta_interval_position, ci_status, ci_level, ci_method, ci_seed, ci_n_bootstrap, note` |
| `rq2_release_week_decomposition.csv` | 单行发布周分解：`n_releases, pre_mean_ratio, release_week_mean_ratio, other_post_mean_ratio, post_mean_ratio, delta, release_week_contribution, other_post_contribution, release_week_share_of_delta, release_week_mean_bug_count, other_post_mean_bug_count` |
| `rq2_release_metrics.csv` | 每个 release 的 `tag, release_date, kind, baseline_weekly_bugs, pre, post, delta, input_snapshot_sha256`；`delta=post-pre` |
| `rq2_weekly_profile.csv` | 每个周偏移 `week_offset` 的 `n_releases, mean_ratio, ci_low, ci_high, mean_bug_count`；区间为 release 级 bootstrap |
| `rq2_overall_effect.csv` | `scenario, scenario_label, role, n_releases, estimator, pre, post, delta, pre_ci_*, post_ci_*, delta_ci_*, delta_interval_position, ci_status, ci_level, ci_method, ci_seed, ci_n_bootstrap`；含主口径、R1–R5 与 P1 安慰剂；未归一化计数单独在 `rq2_unnormalized_summary.csv` |
| `rq2_unnormalized_summary.csv` | 未归一化每周缺陷计数（bugs/week）的 Pre/Post/Δ 与 bootstrap 区间，仅作量级对照 |
| `rq2_scenario_members.csv` | 每个情景 × release 的纳入标记（`included`）和审计字段 |
| `rq2_placebo_windows.csv` | 伪锚点前移 26 周的窗口计数；`release_date` 是伪锚点，不是真实发布日期 |
| `rq2_event_study_meta.json` | 输入哈希、窗口、bootstrap/情景定义、发布周分解、五定义敏感性与限制 |
| `rq2_rule_diagnostic.csv/.json` | 有标签子集上标签 vs 标题关键词的混淆矩阵/指标/κ 及覆盖说明（非人工金标准） |

人工标注工具的本地临时产物不纳入 Git：`key.csv` 含 `sample_id, issue_number, title, url, rule_is_bug`（不得交给标注者）；`annotator_a.csv`/`annotator_b.csv` 含 `sample_id, title, body, url, label, reason, notes`；`adjudication.csv` 含 `sample_id, title, body, url, label_a, reason_a, label_b, reason_b, consensus_label, consensus_reason, arbitrator`，不含规则预测。评分 JSON 报告观测一致率、Cohen's κ、配对 bootstrap 95% 区间、缺失理由编号、分歧清单与规则对照指标。

### `rq3_release_inventory.csv` — RQ3 正式发布清单（D2 R3）

由 `python -m scripts.build_rq3_release_inventory` 从本地冻结的 `data/raw/git_tags.csv` 生成；该构建步骤需要原始标签快照，而入库后的清单可直接供 RQ2/RQ3 使用，`run_all.py` 不重采/重建它。只含完全匹配共享 `RELEASE_TAG_RE` 的正式标签，一个标签一行，按 `release_date` UTC 升序、`tag` 升序排列。非正式标签不进入本表，只在伴随的 `rq3_release_inventory_meta.json` 中列出。

| 字段 | 类型 | 说明 |
|---|---|---|
| `tag` | str | 原始正式标签，如 `2.0`、`2.0.0`、`0.10`；唯一 |
| `release_date` | datetime | `tag.creator_date` 归一后的 UTC 时刻，ISO 8601（`Z` 结尾） |
| `release_year` | int | `release_date` 的 UTC 年份，用于类型/年份计数 |
| `version_major` / `version_minor` / `version_patch` | int | 补全后的整数三元组 `(x, y, z)`；两段式 `x.y` 的 `z` 补 0 |
| `kind` | str | `major` / `minor` / `patch` 三者之一，由 `analysis.release_types.classify_release` 判定 |

伴随文件 `rq3_release_inventory_meta.json` 记录输入 `git_tags.csv` 的 SHA-256 与行数、`git_meta.json`（上游 remote/HEAD/采集时间/tag 与 commit 数）、分类器源码 SHA-256、各类型计数、各年份计数、类型×年份计数及被排除的非正式标签名单。

### `rq3_release_windows.csv` — RQ3 发布类型事件窗口底表（D3 R3）

由 `python -m scripts.build_rq3_release_windows` 读取 RQ2 的 `rq2_event_windows.csv`，经输入契约校验、共享 `kind` 连接与独立对账后生成；只含**纳入主分析的 release × 16 个周桶**（一行一个 `tag × week_offset`，按 `release_date`、`tag`、`week_offset` 升序）。`kind` 一律来自共享 `analysis.release_types.classify_release`。现行 RQ2 窗口已直接用共享分类器，因此 `kind_p2` 对账改判为 0；R5 的旧 `release_kind` 敏感性仍会改判 `0.11`、`0.12`。

| 字段 | 类型 | 说明 |
|---|---|---|
| `tag` | str | 正式发布标签；每个 tag 恰 16 行 |
| `release_date` | datetime | tag `creator_date` 的 UTC 锚点，ISO 8601（`Z` 结尾） |
| `kind` | str | 共享分类器的 `major` / `minor` / `patch` |
| `week_offset` | int | 周偏移，-8…+7（16 个 UTC 半开周桶 `[anchor+k周, anchor+(k+1)周)`） |
| `bug_count` | int | 该周桶内 `kind == issue` 且 `is_bug` 为真的 issue 数（取自 RQ2 窗口表，不含 PR） |
| `baseline_weekly_bugs` | float | 基线窗 -26…-9 共 18 周的周均缺陷数（取自 RQ2 窗口表） |
| `ratio` | float | `bug_count / baseline_weekly_bugs`（取自 RQ2 窗口表；基线为 0 时缺失） |

伴随文件 `rq3_release_windows_meta.json` 记录输入 `rq2_event_windows.csv`、`issues.csv`、`rq3_release_inventory.csv` 与根 `MANIFEST.json` 的观测覆盖、纳入/排除名单与原因、三类 release 数与缺陷数，以及独立重算的对账结果（总 `bug_count` 与分类型合计）。2026-12-27 新快照重跑后 RQ2/RQ3 结果保持稳定；2015 前正式标签只记为 `background`，不属于主分析排除；`baseline < 1` 的 release 主分析仍纳入（D8 R3 才做敏感性排除）。

### `rq3_release_diagnostics.csv` — RQ3 发布窗口重叠、低基线与覆盖诊断（D4 R2）

由 `python -m scripts.build_rq3_release_diagnostics` 读取 D3 `rq3_release_windows.csv` 与伴随元数据生成，每个纳入主分析的 release 一行（44 行，按 release 顺序）；**只做诊断、不删主样本、不改主口径**。当前快照汇总：44 个 release 均覆盖/窗口完整；`overlaps_any=true` 41 个（41/44 = 93.18%）；`low_baseline=true` 30 个（30/44 = 68.18%，`baseline_weekly_bugs < 1`）；贪心非重叠子集 16 个（major 1 / minor 3 / patch 12）。伴随 `rq3_release_diagnostics_meta.json` 记录输入哈希、规则、按类型汇总、`overlapping_tags`、`low_baseline_tags`、`greedy_nonoverlap_tags`、未选中 tags 与列说明。

| 字段 | 类型 | 说明 |
|---|---|---|
| `tag` / `release_date` / `kind` | str / datetime / str | 纳入主分析的发布标识、UTC 锚点与共享分类 |
| `baseline_weekly_bugs` | float | 主基线周均（`-26…-9` 18 桶，沿用底表） |
| `window_start` / `window_end` | datetime | 16 周事件窗 `[anchor−8周, anchor+8周)` 的 UTC 起止 |
| `required_coverage_start` / `required_coverage_end` | datetime | 完整覆盖所需区间起点 `anchor−26周` 与终点 `anchor+8周` |
| `coverage_start_ok` / `coverage_end_ok` / `coverage_complete` | bool | 快照覆盖是否满足基线起点/事件终点/两者；当前均 true |
| `window_rows` / `window_complete` | int / bool | 该 release 在底表中的行数与是否恰有 16 个唯一合法偏移；当前均 16 / true |
| `low_baseline` | bool | 主基线周均严格 `<1`（`=1.0` 为 false）；主口径仍纳入 |
| `overlap_count` | int | 与其它 release 的 16 周事件窗有正时长交叠的 release 个数（不含自己） |
| `overlaps_any` | bool | `overlap_count > 0` |
| `overlap_tags` | str | 重叠对象标签，`;` 分隔；无重叠为空 |
| `overlap_fraction` | float | 与所有重叠对象窗口并集的交集时长 / 本人 16 周窗口时长（0–1） |
| `greedy_nonoverlap` | bool | 按预定义贪心 `(anchor UTC 升序, tag 升序)` 是否被接受；边界相接允许接受 |
| `greedy_accepted_order` | int | 被接受时的 1 基接受顺序；未被选中为 0 |

### `rq3_release_level_metrics.csv` — RQ3 release 级 Pre/Post/Δ 指标（D6 R1）

由 `python -m scripts.build_rq3_release_level_metrics` 读取 D3 `rq3_release_windows.csv`，调用 D5 纯函数 `analysis.rq3_release_metrics.release_level_metrics` 生成；只含主分析纳入 release，每个 release 一行（按 `release_date` UTC 升序、`tag` 升序），44 行；**只有描述性点估计，没有区间/两两对比/推断**。

| 字段 | 类型 | 说明 |
|---|---|---|
| `tag` | str | 纳入主分析的正式发布标签；唯一 |
| `release_date` | datetime | UTC 锚点，ISO 8601（`Z` 结尾） |
| `kind` | str | 共享分类器的 `major` / `minor` / `patch` |
| `baseline_weekly_bugs` | float | 主基线 `-26…-9` 共 18 桶的周均缺陷数（沿用底表） |
| `pre` | float | `Pre_r`：`-8…-1` 八个周桶 `ratio` 的等权算术平均 |
| `post` | float | `Post_r`：`0…+7` 八个周桶 `ratio` 的等权算术平均 |
| `delta` | float | `Δ_r = Post_r − Pre_r`（相对基线周均缺陷上报量的比值差） |
| `included` | bool | 主分析纳入标记；本表每行均为 `True`（只收 D3 已纳入 release） |
| `input_snapshot_sha256` | str | 输入 `rq3_release_windows.csv` 的完整 SHA-256（每行重复，单表可追溯） |

计算不提前舍入：`ratio = bug_count / baseline_weekly_bugs`，CSV 浮点列写出 10 位小数。不完整窗口、零/负基线等排除由 D3 逐条留痕，本表不重新纳入、不静默删除；低基线（`<1`）与窗口重叠不是排除理由。伴随 `rq3_release_level_metrics_meta.json` 记录输入文件哈希、源快照（`MANIFEST`/上游 HEAD/issues 采集时间/覆盖/分类器/`is_bug` 规则）、纳入与不计入说明、计算口径、列说明，以及直接由周级计数/基线独立复算的最大绝对差（当前 `8.882e-16`，阈值 `1e-12`）。

### `rq3_release_type_summary.csv` — RQ3 三类发布汇总与 95% bootstrap 区间（D7 R2）

由 `python -m scripts.build_rq3_release_type_summary` 读取 D6 R1 `rq3_release_level_metrics.csv`，先用 `analysis.rq3_release_metrics.summarize_release_types` 得到三组 `Pre/Post/Δ` 的 release 等权算术平均，再用 `analysis.rq3_release_bootstrap.summarize_groups_with_ci` 补百分位 95% CI。固定 `major -> minor -> patch` 每类一行（当前 3 / 7 / 34，n 合计 44 = 纳入 release 数）。**区间来自按 kind 分层、类型内有放回重采样 release 的非参数 bootstrap（seed=`20261216`、B=10,000、2.5%/97.5% 分位、`numpy.quantile(method="linear")`），定位为探索性不确定性描述**；点估计仍是原始完整样本的组内均值，不由 bootstrap 均值替代。两两 `Δ` 差值见 `rq3_type_contrasts.csv`；本表不计算 p 值，不宣称确认性显著或因果。

| 字段 | 类型 | 说明 |
|---|---|---|
| `kind` | str | `major` / `minor` / `patch` |
| `n_releases` | int | 该类型的 release 数（不是周数或 issue 数） |
| `pre` | float | 该类型内各 release `Pre_r` 的等权算术平均 |
| `post` | float | 该类型内各 release `Post_r` 的等权算术平均 |
| `delta` | float | 该类型内各 release `Δ_r` 的等权算术平均；恒等于 `post - pre`（主对比的组内分量） |
| `estimate_status` | str | 固定 `exploratory_95ci`：点估计 + 百分位 95% CI 的探索性汇总 |
| `pre_ci_low` / `pre_ci_high` | float | `Pre` 的百分位 95% CI 下/上端点（2.5% / 97.5% 分位）；不可估计时为 NA |
| `post_ci_low` / `post_ci_high` | float | `Post` 的百分位 95% CI 下/上端点；不可估计时为 NA |
| `delta_ci_low` / `delta_ci_high` | float | `Δ` 的百分位 95% CI 下/上端点；不可估计时为 NA |
| `ci_status` | str | `estimable`（n≥2，有限区间）；`single_release`（n=1，点估计保留但 CI 为 NA，不报假窄区间）；`empty_group`（n=0，点估计与 CI 均 NA） |
| `ci_level` | float | 置信水平，固定 `0.95` |
| `ci_method` | str | 固定 `percentile`（经验分布百分位，不做正态近似/偏差校正） |
| `ci_seed` | int | bootstrap 种子，固定 `20261216` |
| `ci_n_bootstrap` | int | 重采样次数，固定 `10000` |

当前快照（release 等权；点估计 10 位小数见 CSV，区间展示 6 位）：major `n=3, Pre=1.394459 [1.125205, 1.558172], Post=2.760419 [0.519391, 5.000000], Δ=1.365960 [-1.038781, 3.500000]`；minor `n=7, Pre=1.142893 [0.465316, 2.099470], Post=2.060595 [1.259379, 3.220439], Δ=0.917702 [0.663962, 1.173499]`；patch `n=34, Pre=1.800435 [1.321267, 2.338646], Post=1.984287 [1.540266, 2.470711], Δ=0.183852 [-0.217627, 0.528154]`。伴随元数据记录 `stage=D7 R2`、`status=exploratory_95ci`、输入指标表哈希、等权汇总口径、三组点估计与区间、bootstrap 参数、`groupby` 独立复算差及区间内部一致性审计。空组 `n=0` 时点估计写空值（NA），不写 0、不插值；单例组 `n=1` 点估计照报但 CI 写 NA。

### `rq3_type_contrasts.csv` — RQ3 类型间两两 Δ 均值差与 95% 区间（D7 R3）

由 `python -m scripts.build_rq3_type_contrasts` 读取 D6 R1 `rq3_release_level_metrics.csv` 与 D7 R2 `rq3_release_type_summary.csv`，调用 `analysis.rq3_release_bootstrap.bootstrap_inference` 生成。固定三个预设对比（前者减后者）：`major-minor`、`major-patch`、`minor-patch`，每行一个。**主对比 = 两组 `Δ̄` 的差（`Δ_r = Post_r − Pre_r`），不是 `Post` 的组间差**；点估计是原始完整样本的 `delta_a − delta_b`，不由 bootstrap 均值替代。95% CI 来自与 D7 R2 组内区间**同一套**按 kind 分层、类型内有放回重采样 release 的主 bootstrap（seed=`20261216`、B=10,000）：每次取 `Δ̄_a^(b) − Δ̄_b^(b)` 的 2.5%/97.5% 经验分位数。仅探索性不确定性描述，不计算 p 值、不做周级 t 检验、不宣称确认性显著或因果。

| 字段 | 类型 | 说明 |
|---|---|---|
| `contrast` | str | 预设对比标签：`major-minor` / `major-patch` / `minor-patch`，固定顺序每行一个 |
| `metric` | str | 固定 `delta`：对比量是 `Δ̄` 的组间差，不是 `Post` 或 `Pre` 的组间差 |
| `kind_a` | str | 被减数类型（前者）；正估计表示该类型 `Δ̄` 更高 |
| `kind_b` | str | 减数类型（后者） |
| `n_a` / `n_b` | int | 两组的 release 数（不是周数或 issue 数） |
| `delta_a` / `delta_b` | float | 两组各自的 `Δ̄` 点估计（各类型 release 的 `Δ_r` 等权均值；与汇总表一致） |
| `estimate` | float | 主对比点估计 = `delta_a − delta_b`；正=前者的 `Δ̄` 更高 |
| `ci_low` | float | 差值的百分位 95% CI 下端点（同一套重采样的 2.5% 分位）；不可估计时为 NA |
| `ci_high` | float | 差值的百分位 95% CI 上端点（同一套重采样的 97.5% 分位）；不可估计时为 NA |
| `ci_status` | str | `estimable`（两组 n 均≥2）；`single_release`（至少一组 n=1：点估计可算但 CI 为 NA，不报假窄区间）；`empty_group`（至少一组 n=0：点估计与 CI 均 NA） |
| `ci_level` | float | 置信水平，固定 `0.95` |
| `ci_method` | str | 固定 `percentile`（与 D7 R2 组内 CI 同一套重采样） |
| `ci_seed` | int | bootstrap 种子，固定 `20261216` |
| `ci_n_bootstrap` | int | 重采样次数，固定 `10000` |

当前快照（6 位展示，完整 10 位见 CSV）：`major-minor` n=3 vs 7，estimate `+0.448258`，95% CI `[-1.904546, +2.543228]`；`major-patch` n=3 vs 34，estimate `+1.182108`，95% CI `[-1.158427, +3.236551]`；`minor-patch` n=7 vs 34，estimate `+0.733850`，95% CI `[+0.299911, +1.197694]`；三行 `ci_status=estimable`。伴随 `rq3_type_contrasts_meta.json` 记录输入指标表/汇总表哈希、三组对比点估计与区间、`bootstrap` 同套重采样证据，以及 `estimate == delta_a − delta_b` 与点估计代数残差审计。代数恒等式只用于点估计核对，不对 CI 端点要求可加；多重组对比只作探索性依次报告。

### `rq3_release_type_profiles.csv` — RQ3 最终分组周曲线底表（D7 R4）

由 `python analysis/03_release_type_compare.py`（等价 `python -m analysis.03_release_type_compare`）读取 D3 `rq3_release_windows.csv`，调用 `analysis.rq3_release_bootstrap.weekly_profiles_with_ci` 生成；固定 `kind = major -> minor -> patch` × `week_offset = -8…+7`，共 **48 行**（每类 16 行）。它是协议 §4.4 的辅助描述量：**D7 R4 在 D6 点估计上补齐每个 `kind × week_offset` 的百分位 95% bootstrap 区间带**（与主汇总/两两对比同一 seed、类型顺序、次数的主分层 release 级重采样；按 kind 分层、类型内有放回重采样 release，每次带整条 16 周 ratio 曲线；seed=`20261216`、B=10,000、2.5%/97.5% 分位、`numpy.quantile(method="linear")`）。周曲线区间带不是主对比（主对比是 `rq3_type_contrasts.csv` 的两两 `Δ̄` 差值），仅作探索性描述，不宣称显著或因果。

| 字段 | 类型 | 说明 |
|---|---|---|
| `kind` | str | `major` / `minor` / `patch`，每类 16 行 |
| `week_offset` | int | 周偏移 `-8…+7`（UTC 半开周桶） |
| `n_releases` | int | 该类型的 release 数（每个偏移行重复；不是周数或 issue 数） |
| `mean_ratio` | float | 该类型在该偏移上各 release `ratio` 的等权算术平均 `ȳ[g,k] = (1/n_g) Σ ratio[r,k]`；空组为 NA |
| `ci_low` / `ci_high` | float | 该偏移上组内 release 等权平均 `ratio` 的百分位 95% CI 下/上端点（2.5% / 97.5% 分位）；不可估计时为 NA |
| `ci_status` | str | `estimable`（n≥2，有限区间带）；`single_release`（n=1，点估计保留但 CI 为 NA，不画假窄区间带）；`empty_group`（n=0，点估计与 CI 均 NA） |

`ratio = bug_count / baseline_weekly_bugs` 用未提前舍入的计数与基线重新相除，不直接使用存储的 3 位小数列；不按周数或原始 issue 数合池加权。CSV 浮点列写出 10 位小数。当前快照三类 `ci_status` 均为 `estimable`；全部 48 行点估计与 `groupby(kind, week_offset).mean()` 的独立复算对账见 `rq3_release_type_profiles_meta.json`。该元数据还记录输入哈希、bootstrap 算法/顺序/参数、等权口径、三类 n、最小/最大周均值及区间范围与一致性审计。同入口输出周曲线和对比森林图，图中写明 n、ratio 口径、UTC 周桶、CI 类型、seed、B 与探索性边界，不作因果解读。

### `rq3_type_robustness.csv` — RQ3 预设稳健性汇总长表（D8 R4）

由 `python -m scripts.build_rq3_type_robustness` 汇总 D8 各分轮结果与主口径参考生成；**42 行 = 7 个情景 ×（3 个 group 行 + 3 个 contrast 行）**，情景固定顺序为 `main`、`R1_median`、`R2_baseline_13`、`R2_baseline_52`、`R3_baseline_ge_1`、`R4_greedy_nonoverlap`、`R5_legacy_kind`。**仅 `main` 的 6 行 `is_primary_design=True`，全部 42 行 `replaces_main=False`**；各替代情景只作预设敏感性，不替换主口径、不写回主表。每个情景独立初始化 `PCG64(20261216)`、`B=10,000`、`ci_level=0.95`、`percentile`；`n_g=0` 为 `empty_group`（NA），`n_g=1` 点估计保留但 CI 为 NA（`single_release`）。当前审计：`direction_vs_main` 为 `same` 36 行、`reference` 6 行；`ci_vs_zero` 为 `includes_zero` 22 行、`excludes_zero_positive` 14 行、`not_estimable` 6 行。伴随 `rq3_type_robustness_meta.json` 记录 `stage=D8 R4`、`status=preset_robustness_summary`、`scenario_details`（各情景 estimator/classification/n 与退化）、`bootstrap`、`audits`、输入哈希及完整 `columns`。

| 字段 | 类型 | 说明 |
|---|---|---|
| `scenario` / `preset` / `scenario_label` | str | 情景标识、预设编号（`main`/`R1`/`R2`/`R3`/`R4`/`R5`）与中文标签 |
| `row_type` | str | `group`（类型内汇总）或 `contrast`（两两差值） |
| `estimator` / `classification` | str | `mean` 或 `median`；`shared`（共享分类）或 `legacy`（旧分类，仅 R5） |
| `kind` | str | `group` 行的类型（major/minor/patch）；`contrast` 行为空 |
| `contrast` / `kind_a` / `kind_b` | str | `contrast` 行的对比标签（如 `minor-patch`）与被减数/减数类型；`group` 行为空 |
| `n_releases` / `n_a` / `n_b` | int | 实际参与的 release 数：`group` 行用 `n_releases`，`contrast` 行用 `n_a`/`n_b`（不是周数或 issue 数） |
| `pre` / `post` / `delta` 及 `pre_ci_low` / `pre_ci_high` / `post_ci_low` / `post_ci_high` / `delta_ci_low` / `delta_ci_high` | float | `group` 行的类型内汇总与 95% CI（R1 为样本中位数；其余为 release 等权均值；group 行才有值） |
| `delta_a` / `delta_b` | float | `contrast` 行两组的 `Δ` 汇总点估计（R1 为中位数）；与组内表一致 |
| `estimate` / `ci_low` / `ci_high` | float | `contrast` 行的两两差值点估计（前者减后者；R1 为 `Δ` 中位数差，属替代对比量）与 95% CI；`group` 行为空 |
| `ci_status` | str | `estimable` / `single_release` / `empty_group`；不可估计时 CI 为 NA |
| `ci_level` / `ci_method` / `ci_seed` / `ci_n_bootstrap` | float/str/int/int | 固定 0.95、`percentile`、20261216、10000 |
| `is_primary_design` / `replaces_main` | bool | 仅 main 的 6 行为 True/False；全部 `replaces_main=False` |
| `direction_vs_main` | str | 派生：点估计符号相对 main 为 `same`，main 为 `reference` |
| `ci_vs_zero` | str | 派生：CI 相对 0 的位置 `includes_zero` / `excludes_zero_positive` / `not_estimable` |

**D8 分轮表与元数据**

- `rq3_type_robustness_r1_median.csv`（6 行）：R1 中位数汇总；字段与最终长表相同，但没有派生列 `direction_vs_main`/`ci_vs_zero`；伴随 `rq3_type_robustness_r1_median_meta.json`。
- `rq3_type_robustness_r2_baseline.csv`（12 行 = R2-13/R2-52 各 6 行）：R2 两种基线长度的组内与对比结果，字段同分轮表；伴随 `rq3_type_robustness_r2_baseline_meta.json`（同时记录逐 release 审计文件 `rq3_type_robustness_r2_releases.csv` 的输入与汇总）。`rq3_type_robustness_r2_releases.csv`（88 行 = 2 种 L × 44 release）逐 release 审计替代基线：`scenario, lookback_weeks, tag, release_date, kind, baseline_offset_start, baseline_offset_end, baseline_buckets, baseline_bug_count, baseline_weekly_bugs, pre, post, delta, coverage_start_ok, coverage_end_ok, baseline_positive, included, exclusion_reason`；`exclusion_reason` 当前把 4 个零基线 tag 标为 `baseline_nonpositive:B_r^(L)=0`。
- `rq3_type_robustness_r3_r4_subsets.csv`（12 行 = R3/R4 各 6 行）：子集情景组内与对比结果，字段同分轮表；`rq3_type_robustness_subset_members.csv`（88 行 = 2 情景 × 44 release）逐 release 标记 `scenario, tag, release_date, kind, baseline_weekly_bugs, overlap_count, overlap_fraction, greedy_nonoverlap, low_baseline, included, exclusion_reason`（R3 排除原因为 `low_baseline_lt_1`；R4 未选中原因为 `not_selected_by_greedy_nonoverlap`）；伴随 `rq3_type_robustness_r3_r4_subsets_meta.json`（记录上述两个子集表与成员表）。
- `rq3_type_robustness_r5_legacy.csv`（6 行）：旧 `release_kind` 替代分类结果（n=3/5/36），字段同分轮表；`rq3_type_robustness_r5_reclassified.csv`（2 行：`0.11`、`0.12`）字段为 `tag, kind_shared, kind_legacy, release_date, baseline_weekly_bugs, pre, post, delta`，记录 `minor→patch` 改判及其未变的 release 指标；伴随 `rq3_type_robustness_r5_legacy_meta.json`。
- 方向对照图 `figures/rq3_type_robustness.png` 由 `python -m analysis.03_rq3_type_robustness` 从最终表生成，图值逐点来自 `rq3_type_robustness.csv`，空心点表示 CI 不可估计（NA）；各分轮/汇总 `*_meta.json` 均记录生成入口、输入 SHA-256、算法、样本 n、汇总与审计。

### `rq3_survival_input.csv`（旧 RQ3 生存分析遗留；现归 RQ4）

> 以下两项是旧三问编号时期的 RQ3 生存分析输出，不属于现行 RQ3“发布类型异质性”，也不再是现行 RQ4 的交付；现行 RQ4 生存分析产物见 `data/processed/rq4/`、`figures/rq4/`、主报告 RQ4 节与独立报告 `report/p4_rq4.md`。

| 字段 | 说明 |
|---|---|
| `duration_days` | 生存时长（天） |
| `event` | 1 = 观察到进入正式版本；0 = 删失 |
| `snapshot_at` | 快照时间（末次发布） |
| `group` | `核心成员` / `外部贡献者` |
| `comments` / `title_len` / `body_len` | 协变量 |

### `rq3_cox_summary.csv`（旧 RQ3 生存分析遗留；现归 RQ4）

Cox 模型系数表（`lifelines` 输出），含 `coef`、`exp(coef)`、`p`。

## RQ4 独立采集目录（本地）

目录由 `analysis.rq4.collect --work-dir` 指定。Issue 和 Git CSV 继承上述原始表口径，Git 时间统一为 UTC。新增字段和清单如下。

| 文件 | 字段或内容 |
|---|---|
| `git_tags.csv` | `kind` 为 `annotated` / `lightweight`，`is_release` 为 1（正式版本）或 0 |
| `timeline.jsonl` | 每条 Issue 一行。保留公共 Timeline 字段，并记录 `collected_at`（UTC）、事件 `event_id`、`source_url` 和 `commit_url`（源数据提供时） |
| `issues_snapshot.json` | Issue/PR 的创建时间截点 `started_at`、列表采集完成时间 `completed_at`、原始行数 `rows`（完成后） |
| `git_meta.json` | Git 上游地址、HEAD、采集时间、提交和标签数量、浅克隆及对象完整性检查结果 |
| `pull_requests.jsonl` | 仅保留按需补采的 PR 编号、状态、合并时间、`merge_commit_sha`、目标仓库、PR 正文中明确关闭的 Issue 编号及采集时间；不保留正文和用户资料 |
| `MANIFEST.json` / `quality.json` | 快照清单、唯一计数、时间和字段异常、Timeline 覆盖及可追溯示例 |

## data/processed/rq4/（入库）

### `issue_fix_candidates.csv`

每行保留一个 Issue、SHA、证据类型及 PR 的候选关系，包括无法验证的候选。字段包括 `issue_number`、`fix_sha`、`fix_time`、`pr_number`、`evidence_type`、`confidence`、`candidate_status`、`evidence_time` 和 `reason`。缺失或不属于上游历史的 SHA 不得进入最终选择。

### `issue_fix_links.csv`

每个纳入范围的非 PR Issue 一行。含 `issue_number`、`sample_scope`、`fix_sha`、`fix_time`、`pr_number`、`evidence_type`、`confidence`、`linkage_status`、候选数量和选择理由。多项不同的高可信 SHA 标记为 `ambiguous` 并留空最终 SHA。经人工确认的缺陷编号清单尚未提供时，`sample_scope` 为 `exploratory_all_issues`。

### `linkage_summary.json`

记录分母口径、成功关联率、高可信关联数、多候选、未关联、重新打开、缺少数据及证据类型和状态分布。关联率分母为 `issue_fix_links.csv` 纳入的非 PR Issue 数量。

### `issue_release_mapping.csv` 与 `release_candidates.csv`

`issue_release_mapping.csv` 每个非 PR Issue 一行，依据已确定的修复 SHA 映射正式发布。`release_candidates.csv` 保留该 SHA 可达的正式 tag 及无效 tag 数据，支持复核。

| 字段 | 类型 | 说明 |
|---|---|---|
| `issue_number` | int | Flask Issue 编号 |
| `fix_sha` / `fix_time` | str / ISO | 已关联修复提交 SHA 及提交时间，均为 UTC |
| `first_release` | str | 按可信发布时间最早的正式 tag，不按版本号排序 |
| `release_time` | ISO | 首次正式发布的可信时间，UTC |
| `release_status` | str | `published`、`unreleased`、`ambiguous_fix_commit`、`tag_before_fix` 等映射状态 |
| `tag_time_source` | str | annotated tag 的 `tagger_date`，或 lightweight tag 的提交时间代理 |
| `candidate_count` | int | 包含该修复提交且时间有效的正式 tag 数 |
| `mapping_reason` | str | 映射结果或无法确认的理由 |

发布映射汇总保存于 `release_mapping_summary.json`，包含各状态数量、映射覆盖率和时间口径。

### `rq4/lifecycle.csv` 与 `rq4/lifecycle_summary.json`

RQ4 生命周期表每个唯一非 PR Issue 一行。`created_at`、`closed_at`、`fix_time`、`release_time` 与 `observation_end` 是 ISO 8601 UTC 时间；`time_to_fix`、`time_to_close`、`time_to_release`、`release_wait` 和 `duration_days` 以实际经过秒数除以 86,400 计算，保留小数。`event_observed=1` 表示首次正式发布时间不晚于共同观察截止，`0` 表示确认修复后截至截止时间仍未观察到发布；空值表示该行未进入生存队列。`lifecycle_status` 区分已发布、右删失、缺失关联、未确认修复、异常和重复记录；`exclusion_reason` 记录排除原因。主要生存队列只包括确认修复的 Issue，不能外推到全部缺陷。

`lifecycle_summary.json` 记录观察截止来源、UTC 时区、队列范围及可核对的状态计数。`rq4/linkage_summary.csv` 用 `metric,count,notes` 汇总输入、正式缺陷、修复、发布、删失和排除数量。经人工确认的缺陷编号清单尚未提供时，正式缺陷数量留空。

### RQ4 生存分析输出

`survival_cohort.csv` 为按共享 `is_bug=True` 规则连接后进入生存分析的缺陷队列，保留生命周期字段并仅包括已观察发布和右删失状态。`survival_summary.json` 与 `survival_summary.csv` 保存样本数、事件数、删失数、已发布样本的上报至发布/上报至修复/修复至发布描述统计、KM 中位生存时间及可支持时间点的估计。`km_at_days` 中生存概率表示仍未发布概率，累计发布概率为其补数，两者的 95% 区间均为 Greenwood 对数－对数区间。图表写入 `figures/rq4/survival_curve.png` 和 `figures/rq4/lifecycle_distribution.png`。

### RQ4 缺陷筛选与覆盖率输出

| 文件 | 字段和粒度 |
|---|---|
| `rq4/coverage_screening.csv` | 每个互斥 `outcome` 一行。包括已发布、右删失、关联状态排除、生命周期异常及 `unmatched`。 `issue_count` 为缺陷数，`fraction` 为除以全部规则缺陷数后的比例。 |
| `rq4/coverage_by_year.csv` | 按 UTC 上报年 `report_year` 分行，无法解析时留空。共同观察截止所在年 `incomplete_year=1`。 `defect_count` 为分母，`cohort_count` 是 `released_count` 与 `right_censored_count` 之和。各排除列按互斥结果计数。 `cohort_fraction=cohort_count/defect_count`。 |
| `rq4/coverage_missing_evidence.csv` | 每个未验证 `candidate_status` 一行，`issue_count` 是具有该状态的去重缺陷数，`fraction_of_missing_data` 以全部 `missing_data` 缺陷为分母。状态允许重叠，`any_unverified_status` 和 `multiple_unverified_statuses` 为至少一种和至少两种状态的汇总行。 |
| `rq4/coverage_unmatched.csv` | 每个未匹配的规则缺陷一行，记录 `issue_number`、`report_year`，以及二值标记 `missing_link`、`missing_lifecycle`。 |

覆盖率表中的比例取 0 到 1，分母为零时留空。

### RQ4 影响因素与修复 AST 输出

`factor_effects.csv` 和 `factor_summary.json` 保存 Cox 模型使用的上报年份、上报时距离上次正式发布天数分层、样本数、事件数、HR、95% 区间、显著性和比例风险诊断。模型仅使用上报时间可得的上报年份和距离上次正式发布时间；后者按三分位分层以允许其基线风险不同。作者当前身份与评论、关闭、修复后等待时间及 AST 变量不作为基线协变量。`ast_summary.csv` 按缺陷记录已确认修复提交的 Python AST 变化、修复后正式发布等待时间和解析覆盖；`ast_group_summary.json` 保存按变更 Python 文件数中位数分组的样本数、事件数及 log-rank 探索性检验。`factor_effects.png` 与 `survival_groups.png` 分别展示影响因素 HR 和修复后的分组 KM 曲线。

### RQ4 证据分组、身份和案例

- `evidence_survival.csv` 按唯一的最终 `evidence_type` 分组，记录 `cohort_count`、`event_count`、`censored_count`、`km_median_days`、`max_followup_days`、`release_probability_90d` 和 `release_probability_365d`。概率范围为 0–1。中位点未达到、组为空或估计日超出组内随访时，相应字段留空。
- `evidence_logrank.json` 记录三组总体检验的方法、事件数、样本量、统计量、自由度、p 值和估计状态。
- `reporter_groups.csv` 按 `reporter_group` 聚合，含规则缺陷数、队列数、覆盖率、发布数和删失数。核心、其他和未知互斥。分母为零时覆盖率留空。
- `case_audit.json` 由 `analysis.rq4.case_audit` 使用完整的原始 Timeline/PR 缓存重新生成（2026-12-27 新快照），记录案例类别、证据链接、时间源、冻结 Timeline 证据和生命周期字段；当前覆盖全部 64 条队列。
