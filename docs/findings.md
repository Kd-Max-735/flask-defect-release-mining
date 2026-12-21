# RQ3 发现记录

> 当前阶段：**D6 描述性结果（2026-12-21）**。以下均为 D3 真实窗口底表上的**描述性点估计**；尚未计算 bootstrap 95% 区间与两两 `Δ` 差值，**不作统计推断、显著性、因果或“影响”解读**，结论待 D7 验证。

## D4 样本诊断提醒（保留）

- **样本提醒（D4）**：44 个纳入 release 中有 41 个（93.18%）至少与另一个 release 的 16 周事件窗口重叠，28 个（63.64%）的基线周均缺陷数 `<1`，按预定贪心规则保留的非重叠子集有 16 个（major 1 / minor 3 / patch 12）；这些诊断不删减主分析样本，D8 将据此按 R3/R4 做预设敏感性。

> 来源：`data/processed/rq3_release_diagnostics.csv` 与 `data/processed/rq3_release_diagnostics_meta.json`（生成入口：`python -m scripts.build_rq3_release_diagnostics`）。

## D6 初步描述性发现与样本流程（2026-12-21）

> **状态：待 bootstrap 验证（D7 尚未执行）**。本节三组数值是 `estimate_status=descriptive` 的 v0 点估计，不是推断结论；不写“显著”，不把 `Post` 的组间排序当作发布效应排序。计算口径沿用协议 v1.3（未改口径、未增删样本）。

### 样本流程

| 步骤 | 数量 | 依据 |
|---|---:|---|
| D2 正式发布标签清单 | 60 | `rq3_release_inventory.csv`（共享 `RELEASE_TAG_RE`） |
| 锚点早于 2015-01-01，仅作背景 | 16 | 不计入主分析，也不计入排除分母 |
| 2015-01-01 起候选 release | 44 | 有效锚点的正式发布 |
| D3 通过 C1–C6 纳入主分析 | **44** | major 3 / minor 7 / patch 34；排除 0（`exclusions=[]`） |
| D6 R1 release 级指标 | **44 行** | `included=True` 44/44；每个纳入 release 一行 |
| D6 R2 三组汇总 | **n 合计 44** | 3 + 7 + 34 = 44 = 纳入 release 数 |

- 当前快照**没有排除记录**：D3 的窗口结构、数据覆盖与基线复算校验全部通过，零/负基线为 0；`baseline_weekly_bugs < 1` 的 28 个 release 与有窗口重叠的 41 个 release 按协议仍留在主分析（分别留待 D8 的 R3/R4 敏感性），不是被悄悄删除。
- R1 的 release 级 `Pre/Post/Δ` 由周级 `bug_count / baseline_weekly_bugs` 重新相除、未提前舍入后计算（`-8…-1` 八个周桶为 Pre，`0…+7` 八个周桶为 Post，各除以 8）；直接按 release 对底表 `groupby` 独立复算的 Pre/Post/Δ 最大绝对差为 `8.882e-16`（阈值 `1e-12`）。

> 流程来源：`data/processed/rq3_release_level_metrics.csv`、`data/processed/rq3_release_level_metrics_meta.json`、`data/processed/rq3_release_type_summary_meta.json`；D3 的输入与对账见 `docs/rq3-data-check.md`（44 release × 16 = 704 行，输入窗口表 SHA-256 `a829909986b4…`，与 RQ2 总体对账 869 = 869 通过）。

### 三类描述性汇总 v0（release 等权；尚无区间）

| `kind` | `n_releases` | Pre | Post | Δ = Post − Pre |
|---|---:|---:|---:|---:|
| major | 3 | 1.312867 | 2.622090 | 1.309223 |
| minor | 7 | 0.928263 | 1.581777 | 0.653514 |
| patch | 34 | 1.477026 | 1.702601 | 0.225575 |
| **合计** | **44** | — | — | — |

- 数值来源：`data/processed/rq3_release_type_summary.csv`（`estimate_status=descriptive`；展示为 6 位小数，CSV 保留 10 位）。`Prē_g`/`Post̄_g` 是该类型各 release 水平摘要的等权均值（辅助描述），`Δ̄_g` 是各 release `Δ_r = Post_r − Pre_r` 的等权均值；`n_releases` 是 release 数，不是周数或 issue 数。**本表没有 95% 区间或两两差值**，合计行不计算跨类型合并均值。

### 初步观察（描述性，待 bootstrap 验证）

1. **三组 `Δ` 的点估计都为正，样本内大小顺序为 major（1.309223）> minor（0.653514）> patch（0.225575），但这不是类型间差异的检验结论。** major 只有 3 个 release，且组内方向不一致：`2.0.0` 的 `Δ=3.372302`，而 `3.0.0` 的 `Δ=-1.038781`（另有 `1.0` 的 `Δ=1.594149`）；单个 release 即可明显改变 major 的均值。`Pre` 水平三组也不同（patch 1.477026、major 1.312867、minor 0.928263），因此不能把 `Post` 或 `Δ` 的排序直接当作“发布类型效应”。（来源：`rq3_release_type_summary.csv`、`rq3_release_level_metrics.csv`）
2. **周对齐曲线初稿里，三组的均值都在 `week_offset=0`（发布当周，UTC 周桶 `[anchor, anchor+1周)`）达到各自窗口内的最高点：major 6.870441（n=3）、minor 4.202893（n=7）、patch 2.746242（n=34），相对基线 `ratio=1.0` 均偏高。** 这是按偏移对组内 release 的周 `ratio` 等权平均，不是池化原始 issue 数；图中未加区间，未检验峰值是否稳定，也不能据此说“发布导致缺陷上升”。（来源：`data/processed/rq3_release_type_profiles.csv` 的 `week_offset=0` 行；图：`figures/rq3_release_type_profiles.png`，生成入口 `python -m analysis.03_release_type_compare`）

**下一步（D7）**：用协议预设的分层 release 级 bootstrap（类型内有放回重采样，`seed=20261216`，10,000 次，百分位 95% CI）计算三组 Pre/Post/Δ 的区间与三个两两 `Δ` 均值差（major−minor、major−patch、minor−patch），再完善带区间的主图与森林图；在看到 CI 之前，这里不给出“更大/更小”的推断性结论。

> **数据来源边界（沿用 D3）**：输入为 P3 按用户指示用共享脚本本地重建的真实快照，不是 P1/P2 的正式交付；`is_bug` 使用仓库既有实现、尚未获 P2 确认。若官方冻结快照到达，应核对哈希并重跑全部下游后再更新本记录。
