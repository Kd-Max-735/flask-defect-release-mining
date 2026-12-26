# 发现记录（RQ2 / RQ3）

> **2026-12-26 更新**：原 P2 的 GitLab Runner 结果已删除。以下先记录现行 Flask RQ2；RQ3 主链已在统一 2026-12-22 快照重跑，数值/图与下列 D3–D8 记录一致，仅元数据更新。RQ3 所有区间仍是按 `kind` 分层的 release 级百分位 bootstrap（seed `20261216`、B=10,000），只作**探索性不确定性描述**，不作确认性显著、因果解读。

## RQ2 — Flask 总体发布事件研究（2026-12-26）

输入为 2026-12-22 冻结的 `issues.csv`（规则 `is_bug`）与共享正式发布清单，2015 起 44 个正式发布；不按类型分组，分析单位为 release。主口径：基线 `-26…-9`（18 桶）周均规则缺陷，事件窗 `-8…+7`；Pre/Post/Δ 在每个 release 内先算 ratio 后等权汇总；95% 区间为 release 级 percentile bootstrap（B=10,000，seed=20261216，PCG64）。来源：`data/processed/rq2_overall_effect.csv` 与 `rq2_event_study_meta.json`。

| 情景 | n release | Pre | Post | Δ [95% CI] | 说明 |
|---|---:|---:|---:|---:|---|
| 主口径（均值） | 44 | 1.378530 | 1.746071 | +0.367542 [+0.118797, +0.624011] | 仅探索性 |
| R1 中位数 | 44 | 1.349406 | 1.650660 | +0.348131 [0.000000, +0.666845] | 替代估计量，区间含 0 |
| R2 基线 ≥1 | 16 | 1.028194 | 1.559745 | +0.531551 [+0.200181, +0.848151] | 排除低基线 |
| R3 贪心非重叠 | 16 | 1.012000 | 1.555833 | +0.543832 [+0.065381, +1.073247] | 日历不交叠 ≠ 独立 |
| R4 剔除发布当周 | 44 | 1.378530 | 1.529913 | +0.151384 [−0.109750, +0.411584] | 区间含 0 |
| R5 基线 13 周 | 40 | 1.457143 | 1.865774 | +0.408631 [+0.081207, +0.767299] | 排除 4 个零基线 |
| R5 基线 52 周 | 44 | 1.140965 | 1.488538 | +0.347573 [+0.119165, +0.576580] | — |
| P1 假锚点前移 26 周 | 44 | 1.026748 | 0.959535 | −0.067213 [−0.317593, +0.182594] | 负向时间安慰剂，区间含 0 |

未归一化每周缺陷计数：Pre=1.053977、Post=1.414773、Δ=+0.360795 [0.156250, 0.571023]（`rq2_unnormalized_summary.csv`），只作量级对照。**结论**：规则缺陷 issue 在正式发布后的总体 ratio 高于发布前局部基线，但峰值集中在发布当周附近；剔除当周后点估计变小且区间跨 0，中位数汇总也跨 0。不能称“发布导致缺陷”或确认性显著；只能报告为探索性描述。

缺陷规则诊断（`rq2_rule_diagnostic.json`）：有标签的 378 条 issue 上，标签 `is_bug_label` vs 标题关键词 `is_bug_keyword`：TP=22、TN=274、FP=68、FN=14，accuracy=0.7831、precision=0.2444、recall=0.6111、F1=0.3492、κ=0.2467。该 κ 是仓库信号一致性而非人工信度，**没有完成 250 条人工标注/人工 κ**，不能写成“人工验证通过”。

> 以下 D4–D10 为 RQ3 历史记录（数值与结论仍是现行口径）。

## D4 样本诊断提醒（保留）

- **样本提醒（D4）**：44 个纳入 release 中有 41 个（93.18%）至少与另一个 release 的 16 周事件窗口重叠，28 个（63.64%）的基线周均缺陷数 `<1`，按预定贪心规则保留的非重叠子集有 16 个（major 1 / minor 3 / patch 12）；这些诊断不删减主分析样本，D8 将据此按 R3/R4 做预设敏感性。

> 来源：`data/processed/rq3_release_diagnostics.csv` 与 `data/processed/rq3_release_diagnostics_meta.json`（生成入口：`python -m scripts.build_rq3_release_diagnostics`）。

## D6 初步描述性发现与样本流程（2026-12-21；历史 v0，点估计保持）

> **D6 历史状态：当时仅描述性 v0、待 D7 补区间**。本节三组数值是当时的 `estimate_status=descriptive` 点估计，不是推断结论；不写“显著”，不把 `Post` 的组间排序当作发布效应排序。计算口径沿用协议 v1.3（未改口径、未增删样本）；D7 已保持同一批点估计并补充 95% CI 与两两差值（见下节）。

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

### D6 三类描述性汇总 v0（历史快照；当时尚无区间）

| `kind` | `n_releases` | Pre | Post | Δ = Post − Pre |
|---|---:|---:|---:|---:|
| major | 3 | 1.312867 | 2.622090 | 1.309223 |
| minor | 7 | 0.928263 | 1.581777 | 0.653514 |
| patch | 34 | 1.477026 | 1.702601 | 0.225575 |
| **合计** | **44** | — | — | — |

- 数值来源：`data/processed/rq3_release_type_summary.csv`（D6 v0 当时 `estimate_status=descriptive`；D7 当前文件已升级为 `exploratory_95ci` 并含 95% CI，见下节；展示为 6 位小数，CSV 保留 10 位）。`Prē_g`/`Post̄_g` 是该类型各 release 水平摘要的等权均值（辅助描述），`Δ̄_g` 是各 release `Δ_r = Post_r − Pre_r` 的等权均值；`n_releases` 是 release 数，不是周数或 issue 数。**D6 v0 当时没有 95% 区间或两两差值**，合计行不计算跨类型合并均值。

### 初步观察（D6 描述性；D7 区间见下节）

1. **三组 `Δ` 的点估计都为正，样本内大小顺序为 major（1.309223）> minor（0.653514）> patch（0.225575），但这不是类型间差异的检验结论。** major 只有 3 个 release，且组内方向不一致：`2.0.0` 的 `Δ=3.372302`，而 `3.0.0` 的 `Δ=-1.038781`（另有 `1.0` 的 `Δ=1.594149`）；单个 release 即可明显改变 major 的均值。`Pre` 水平三组也不同（patch 1.477026、major 1.312867、minor 0.928263），因此不能把 `Post` 或 `Δ` 的排序直接当作“发布类型效应”。（来源：`rq3_release_type_summary.csv`、`rq3_release_level_metrics.csv`）
2. **周对齐曲线初稿里，三组的均值都在 `week_offset=0`（发布当周，UTC 周桶 `[anchor, anchor+1周)`）达到各自窗口内的最高点：major 6.870441（n=3）、minor 4.202893（n=7）、patch 2.746242（n=34），相对基线 `ratio=1.0` 均偏高。** 这是按偏移对组内 release 的周 `ratio` 等权平均，不是池化原始 issue 数；D6 初稿当时图中未加区间、未检验峰值是否稳定，也不能据此说“发布导致缺陷上升”；D7 已补区间带（见下节）。（来源：`data/processed/rq3_release_type_profiles.csv` 的 `week_offset=0` 行；图：`figures/rq3_release_type_profiles.png`，生成入口 `python -m analysis.03_release_type_compare`）

**D6 当时计划的下一步（D7，现已完成）**：用协议预设的分层 release 级 bootstrap（类型内有放回重采样，`seed=20261216`，10,000 次，百分位 95% CI）计算三组 Pre/Post/Δ 的区间与三个两两 `Δ` 均值差（major−minor、major−patch、minor−patch），再完善带区间的主图与森林图。D7 的实际结果与解释边界见下节。

> **数据来源边界（沿用 D3）**：输入为 P3 按用户指示用共享脚本本地重建的真实快照，不是 P1/P2 的正式交付；`is_bug` 使用仓库既有实现、尚未获 P2 确认。若官方冻结快照到达，应核对哈希并重跑全部下游后再更新本记录。

## D7 探索性 95% 区间与两两 Δ 对比（2026-12-22）

> **状态（D7 当时）：D7 R1–R4 已完成；D8 当时尚未执行，其结果见下节（实际完成 2026-12-24）。** 本节区间是协议 v1.3 §5 预设的**按 `kind` 分层、类型内有放回重采样 release 的非参数 bootstrap**：每次重采样为每组抽 `n_g` 个 release（带完整 `(Pre_r, Post_r, Δ_r)` 三元组），`seed=20261216`、`B=10,000`、`PCG64`，百分位 95% CI 取 `numpy.quantile(method="linear")` 的 2.5%/97.5% 分位。组内 CI、三个两两差值 CI 与周曲线区间带使用同一 seed、类型顺序（major → minor → patch）与组内顺序（`release_date` UTC 升序、`tag` 升序）的主重采样；**不把周当独立样本，不计算 p 值，不宣称确认性显著或因果**。

### 样本与方法审计

- 主分析纳入 **44 个 release**（major 3 / minor 7 / patch 34；D3 排除 0），三组均 `n>=2`，组内与两两区间全部 `ci_status=estimable`；点估计仍是原始完整样本的组内 release 等权均值，**没有用 bootstrap 均值替换**。空组 `n=0` 会记 `empty_group`、单例 `n=1` 记 `single_release` 且 CI 为 NA（不报 `[x,x]` 假窄区间），本次真实数据未触发退化状态，但已由单测覆盖。
- D7 R1 纯函数：`analysis/rq3_release_bootstrap.py`（同 seed 两次逐值一致、每个类型只在自己的 release 内抽样、固定顺序、`n=0/1` 退化处理、确定性参考序列与 `numpy.quantile linear` 单测）。
- D7 R2 区间汇总：`python -m scripts.build_rq3_release_type_summary` → `data/processed/rq3_release_type_summary.csv` 与 `rq3_release_type_summary_meta.json`（`stage=D7 R2`、`status=exploratory_95ci`、`contains_intervals=true`、`inference_status=exploratory_not_causal`）；三组点估计对 release 级表 `groupby(kind).mean()` 的最大绝对差 `2.220e-16`（阈值 `1e-9`）。
- D7 R3 两两对比：`python -m scripts.build_rq3_type_contrasts` → `data/processed/rq3_type_contrasts.csv` 与 `rq3_type_contrasts_meta.json`（`stage=D7 R3`）；`estimate == delta_a − delta_b` 与三组 `Δ` 的最大差 `0.0`，代数恒等式 `(major-patch)=(major-minor)+(minor-patch)` 的点估计残差 `0.0`；本入口同套重采样重算的三组汇总区间与 D7 R2 写回的汇总表逐值最大差 `4.286e-11`（容差 `1e-8`）。
- D7 R4 最终成图：`python -m analysis.03_release_type_compare` → `data/processed/rq3_release_type_profiles.csv`/`_meta.json`（`stage=D7 R4`，48 行 = 3 类 × 16 偏移，三类区间带均可估计）与两张主图；周均值对窗口底表直接 `groupby(kind, week_offset).mean()` 的最大绝对差 `8.882e-16`（阈值 `1e-12`）。森林图直接读取 D7 R3 对比表，图值对表。

### 三组 `Pre/Post/Δ` 与百分位 95% CI（D7 R2）

| `kind` | `n_releases` | `Pre` [95% CI] | `Post` [95% CI] | `Δ = Post − Pre` [95% CI] |
|---|---:|---:|---:|---:|
| major | 3 | 1.312867 [1.031508, 1.558172] | 2.622090 [0.519391, 4.721223] | 1.309223 [−1.038781, 3.372302] |
| minor | 7 | 0.928263 [0.467467, 1.456936] | 1.581777 [1.224109, 1.939034] | 0.653514 [0.356559, 0.931136] |
| patch | 34 | 1.477026 [1.217358, 1.760456] | 1.702601 [1.389950, 2.049565] | 0.225575 [−0.019481, 0.472319] |

- 数值来源：`data/processed/rq3_release_type_summary.csv`（`estimate_status=exploratory_95ci`、`ci_level=0.95`、`ci_method=percentile`、`ci_seed=20261216`、`ci_n_bootstrap=10000`；10 位小数见 CSV，这里展示 6 位）。`Pre`/`Post` 是辅助水平描述，`Δ` 的组内均值才是主对比的组成分量。
- **major 只有 3 个 release，Δ 的区间 `[−1.038781, 3.372302]` 很宽，端点恰为其三个 release 的 Δ 最小值/最大值**（`3.0.0` 为 −1.038781、`1.0` 为 1.594149、`2.0.0` 为 3.372302），方向不确定性明显；**patch 的 Δ 区间跨 0**（点估计 0.225575，区间含负值），不能据此写成“无影响/没有变化”；minor 的 Δ 区间在本样本中位于 0 上方（点估计 0.653514），但也只是探索性区间，不能写成“确认显著”或“发布导致更多缺陷”。

### 两两 `Δ` 均值差与 95% CI（D7 R3，主对比族）

方向固定为**前者减后者**；`estimate = Δ̄_a − Δ̄_b`，其中 `Δ̄_g` 是该类型各 release `Δ_r = Post_r − Pre_r` 的等权均值。**主对比是 `Δ` 的组间差，不是 `Post` 的组间差**（`Post` 组间差未被本表替代或报告）。

| 对比（前者 − 后者） | `n_a` vs `n_b` | `Δ̄_a` | `Δ̄_b` | `estimate` | 95% CI |
|---|---:|---:|---:|---:|---:|
| major − minor | 3 vs 7 | 1.309223 | 0.653514 | +0.655709 | [−1.628847, +2.665359] |
| major − patch | 3 vs 34 | 1.309223 | 0.225575 | +1.083648 | [−1.220827, +3.095480] |
| minor − patch | 7 vs 34 | 0.653514 | 0.225575 | +0.427939 | [+0.048297, +0.800316] |

- 数值来源：`data/processed/rq3_type_contrasts.csv`（`metric=delta`，每行含 `n_a/n_b`、`estimate`、百分位 95% `ci_low/ci_high`、`ci_status=estimable`、`ci_seed=20261216`、`ci_n_bootstrap=10000`）；点估计的代数关系 `(major−patch) = (major−minor) + (minor−patch)` 残差 `0.0`。该恒等式只核对点估计，不对 CI 端点要求可加。
- **涉及 major 的两个对比区间都很宽且跨 0**：major−minor 点估计 +0.655709（95% CI `[−1.628847, +2.665359]`），major−patch 点估计 +1.083648（95% CI `[−1.220827, +3.095480]`）。本样本不足以可靠区分 major 与 minor/patch 的 `Δ` 差异，不能宣称 major 更高或更低；单看 `Δ` 排序会忽略这种宽不确定性。
- **minor−patch 在本样本中的点估计为正（+0.427939），95% CI `[+0.048297, +0.800316]` 位于 0 上方**；这只是探索性不确定性描述：幅度较小、依赖该样本与分类口径，D7 当时尚未执行 D8 的预设稳健性（中位数、13/52 周基线、低基线/非重叠子集、旧分类），不能称为稳健或确认性显著，也不能作因果解读。三项对比只作预设探索性依次报告，不做 p 值筛选、不因 CI 是否跨 0 改写措辞为“证明/显著提高”。D8 的实际结果见下节：该区间在多个预设情景下跨 0。

### 最终周对齐曲线与两张主图（D7 R4）

- **`figures/rq3_release_type_profiles.png`（最终分组主图）**：三组周对齐 `ratio` 折线为组内 release 等权均值，阴影为每个 `kind × week_offset` 的百分位 95% bootstrap 区间带（按 kind 分层、类型内重采样 release 并带整条 16 周曲线）；三类区间带均可估计（`ci_status=estimable`）。发布当周（`week_offset=0`，UTC 半开桶 `[anchor, anchor+1周)`）的点估计与区间为：major `6.870441 [2.770083, 12.589928]`（n=3）、minor `4.202893 [1.867412, 6.852865]`（n=7）、patch `2.746242 [1.852089, 3.714917]`（n=34）。这些是辅助描述，**不是主对比**；major 的区间带非常宽（上端 12.589928），图上纵轴完整显示至最高上界以上，未截断真实值。
- **`figures/rq3_type_contrasts.png`（森林图）**：逐行绘制三个两两 `Δ` 均值差（点估计）与同一套重采样的百分位 95% CI，标注两组 release 数 n、0 参考线、单位/口径、CI 类型、seed、B、窗口重叠/低基线保留与探索性边界；图中不写“显著”或因果结论。数值来自 `data/processed/rq3_type_contrasts.csv`，图与表一致。
- 两张图的生成入口均为 `python -m analysis.03_release_type_compare`；对应底表为 `rq3_release_type_profiles.csv`（48 行，包含 `mean_ratio`、`ci_low`、`ci_high`、`ci_status`）与 `rq3_type_contrasts.csv`；元数据为 `rq3_release_type_profiles_meta.json`（`stage=D7 R4`、`bootstrap` 版本/seed/顺序/退化规则、输入哈希与审计）、`rq3_release_type_summary_meta.json`（`stage=D7 R2`）与 `rq3_type_contrasts_meta.json`（`stage=D7 R3`）。

### 解释边界与下一步（D7 收工）

- 上述区间只描述**给定分类口径与冻结输入下，release 级重采样的样本内变异性**；不是潜在缺陷总数或发布造成的因果效应。区间宽、方向混合的不确定性必须与点估计同时报告；“区间跨 0”不等于“无差异/无影响”，“区间不跨 0”不等于确认性显著。
- 主要限制：major 仅 3 个 release、minor 7 个、patch 34 个；D4 诊断显示 44 个纳入 release 中 41 个（93.18%）与至少另一个 release 的 16 周窗口重叠、28 个（63.64%）基线周均缺陷数 `<1`，按协议均保留在主分析；bootstrap 不修复窗口重叠/时间依赖，也不吸收分类不确定性。输入仍是 P3 按用户指示本地重建的真实快照，不是 P1/P2 的正式交付；`is_bug` 使用仓库既有实现、尚未获 P2 确认，官方冻结快照到达后应核对哈希并重跑。
- **下一步（D7 收工时记录，D8 现已完成）**：按协议 v1.3 §6 完成预设稳健性 R1（中位数）、R2（13/52 周基线）、R3（排除低基线）、R4（窗口重叠与贪心非重叠子集）、R5（旧 `release_kind` 替代分类），全部如实报告并保留主口径；D8 结果见下节。

## D8 预设稳健性 R1–R5（实际完成 2026-12-24；计划排期 12-23）

> **状态：D8 四轮（R1 中位数 → R2 基线长度 → R3–R4 低基线/非重叠子集 → R5 旧分类与汇总）全部完成并如实报告。主口径未被替换、未被重算。**
> 日期如实记录：计划把 D8 排在 2026-12-23，实际于 **2026-12-24** 完成，未回填日期。输入沿用 D3/D6/D7 同一冻结真实快照（`issues.csv` 为按用户自行解阻指示由共享管线本地重建，不是 P1/P2 的正式交付；`is_bug` 仍为仓库既有实现，未获 P2 确认）；R2 的 13/52 周基线与 `0.11`/`0.12` 两段式分类均未获 P1/P2 书面确认，按协议 v1.3 §6 的 P3 可执行解释与用户指示执行，**不声称已获团队冻结**。
> 口径未变：主分析仍为 2015 起 44 个纳入 release（major 3 / minor 7 / patch 34）、主基线 `-26…-9` 共 18 桶、共享 `classify_release`、release 等权均值、`seed=20261216`、`B=10,000`、百分位 95% 分层 release 级 bootstrap。全部结果为**探索性描述**；不计算 p 值、不写“显著/证明/导致”，CI 跨 0 不写成“无影响/无差异”。

### 产物、复现与审计

- 生成入口（均已实际运行）：
  `python -m scripts.build_rq3_robustness_median`（R1）→ `python -m scripts.build_rq3_robustness_baseline`（R2）→ `python -m scripts.build_rq3_robustness_subsets`（R3–R4）→ `python -m scripts.build_rq3_robustness_legacy`（R5）→ `python -m scripts.build_rq3_type_robustness`（汇总）→ `python -m analysis.03_rq3_type_robustness`（方向对照图）。
- **最终稳健性表 `data/processed/rq3_type_robustness.csv`**：42 行 = 7 个情景（`main` + R1 + R2-13 + R2-52 + R3 + R4 + R5）× 每个情景 3 个 `group` 行（各组实际 n、Pre/Post/Δ 点估计与 95% CI）+ 3 个 `contrast` 行（两两 Δ 差值/R1 的 Δ 中位数差、95% CI、`ci_status`）。附派生列 `direction_vs_main`（点估计符号相对 main）与 `ci_vs_zero`（95% CI 相对 0 的位置）；元数据 `rq3_type_robustness_meta.json` 含全部输入哈希、情景 n、方向总览与审计。
- 分轮可审计产物：`rq3_type_robustness_r1_median.csv`/`_meta.json`；`rq3_type_robustness_r2_baseline.csv`、`rq3_type_robustness_r2_releases.csv`（逐 release 的替代基线偏移/桶数/分母/计数/覆盖与排除）与 `_meta.json`；`rq3_type_robustness_r3_r4_subsets.csv`、`rq3_type_robustness_subset_members.csv`（每情景×每个 release 是否纳入与原因）与 `_meta.json`；`rq3_type_robustness_r5_legacy.csv`、`rq3_type_robustness_r5_reclassified.csv` 与 `_meta.json`。
- **方向对照图 `figures/rq3_type_robustness.png`**：2×3 面板，上排三个主对比差值与 CI，下排三个类型内 Δ 与 CI；各点旁标 release 数 n，CI 不可估计用空心点并标 CI NA；图注写明情景定义、实际 n、seed/B/CI 类型与探索性边界，数值逐点来自最终表。
- 审计：7 情景齐全且顺序固定、42 行；**仅 main 的 6 行 `is_primary_design=True`，全部 42 行 `replaces_main=False`**；main 点估计对 D6 release 级主指标重算最大差 `4.286e-11`（容差 `1e-9`）；全部情景 `ci_seed=20261216`、`ci_n_bootstrap=10000`、`ci_level=0.95`、`ci_method=percentile`。R2 独立逐周重算的事件窗 704 行计数与 D3 底表逐行一致；main 基线 `-26…-9` 复算与 3 位小数底表最大差 `4.444e-4`（容差 `5e-4`）。D8 新增纯函数/汇总/图表测试 21 个通过，`ruff check` 通过。
- 每个情景都新建 `PCG64(20261216)`、B=10,000，按 kind 分层、类型内有放回抽 n_g 个 release 的完整 `(Pre_r, Post_r, Δ_r)` 三元组；`n_g=0` 为 `empty_group`（点估计与 CI 均 NA），`n_g=1` 为 `single_release`（点估计照报、CI NA，不报假窄区间）。R1 每次重采样后**重新计算中位数**；R3/R4 只筛 release 集合，主基线/ratio/逐 release 指标不变。

### R1｜中位数替代均值（同一样本、同一 release 指标；替代估计量/替代对比量）

| 行 | n | 中位数点估计 | 95% CI | 状态 |
|---|---:|---:|---:|---|
| major Δ | 3 | +1.594149 | [−1.038781, +3.372302] | estimable |
| minor Δ | 7 | +0.750000 | [+0.306874, +1.124101] | estimable |
| patch Δ | 34 | +0.168499 | [+0.000000, +0.562219] | estimable |
| major−minor（Δ 中位数差） | 3 vs 7 | +0.844149 | [−2.162882, +3.065428] | estimable |
| major−patch（Δ 中位数差） | 3 vs 34 | +1.425650 | [−1.471824, +3.372302] | estimable |
| minor−patch（Δ 中位数差） | 7 vs 34 | +0.581501 | [−0.097001, +1.124101] | estimable |

- 与主口径均值**并列而非替换**（主口径均值仍见上节 D7 与最终表 `main` 行）。Δ 对照：major 均值 +1.309223 → 中位数 +1.594149（高 +0.284926）；minor +0.653514 → +0.750000（高 +0.096486）；patch +0.225575 → +0.168499（低 −0.057076）。中位数组的 Pre/Post/Δ 全量点估计与 CI 已写入分轮表。
- **极端值影响**：major 仅 3 个 release，Δ 为 `2.0.0` +3.372302、`1.0` +1.594149、`3.0.0` −1.038781；中位数恰为中间的 `1.0`（+1.594149），均值被单个负向 `3.0.0` 拉低。逐一剔除一个 release 的均值灵敏度为 **0.277684…2.483225**（剔除 `3.0.0` 均值升 +1.174002，剔除 `2.0.0` 降 −1.031539），说明 major 均值由一两个 release 主导；minor 的留一均值范围 0.574914…0.762433、patch 为 0.184103…0.277865，虽有右尾但不由单个 release 支配。这是“均值 vs 中位数并列”的描述，不换主估计量。
- **minor−patch 的替代对比量点估计更大（+0.581501）但 95% CI 跨 0 `[−0.097001, +1.124101]`**（main 的 Δ 均值差 CI 原本在 0 上方）；major 两个对比仍宽且跨 0。“点估计为正”不等于稳健或显著。R1 的差值是 Δ 中位数差，估计量与主对比不同，不称主对比。

### R2｜基线回看长度 13 周 / 52 周（P3 可执行解释，未获 P2 确认）

有效基线为回看 L 周再剔除事件窗 `[−8,0)`：**R2-13 = `−13…−9` 共 5 桶、分母 5；R2-52 = `−52…−9` 共 44 桶、分母 44**（分母是 `L−8` 不是 L）。事件周 `−8…+7` 的合格 `bug_count` 不变，从冻结 `issues.csv` 重新点算替代基线、`ratio`、`Pre/Post/Δ`，并按每个 L 重算纳入集合；不沿用主口径基线硬算。两套 L 均无覆盖不足（`C_start` 均足够早），差异来自零基线排除。

**R2-13**：纳入 **n=40**（major 3 / minor 6 / patch 31）；主分析 44 中排除 **4** 个替代基线 `B^(13)=0` 的 tag：`0.11`（minor）、`0.11.1`（patch）、`3.0.1`（patch）、`3.1.2`（patch）；实际 n 已按 L 重算。

| 行 | n | 点估计 | 95% CI | 状态 |
|---|---:|---:|---:|---|
| major Δ | 3 | +0.864583 | [−1.875000, +2.343750] | estimable |
| minor Δ | 6 | +0.600198 | [+0.297619, +0.902778] | estimable |
| patch Δ | 31 | +0.327429 | [−0.008564, +0.758165] | estimable |
| major−minor | 3 vs 6 | +0.264385 | [−2.415675, +1.857639] | estimable |
| major−patch | 3 vs 31 | +0.537154 | [−2.110321, +2.179842] | estimable |
| minor−patch | 6 vs 31 | +0.272769 | [−0.254484, +0.739803] | estimable |

**R2-52**：纳入 **n=44**（major 3 / minor 7 / patch 34），无排除。

| 行 | n | 点估计 | 95% CI | 状态 |
|---|---:|---:|---:|---|
| major Δ | 3 | +1.012153 | [−1.375000, +2.578125] | estimable |
| minor Δ | 7 | +0.618758 | [+0.338340, +0.881966] | estimable |
| patch Δ | 34 | +0.233113 | [+0.019825, +0.458254] | estimable |
| major−minor | 3 vs 7 | +0.393395 | [−1.933001, +1.950640] | estimable |
| major−patch | 3 vs 34 | +0.779040 | [−1.564767, +2.323744] | estimable |
| minor−patch | 7 vs 34 | +0.385645 | [+0.035994, +0.726763] | estimable |

- 两套 L 的三组 Δ 与三个差值点估计全为正，与 main 同向；但 **R2-13 的 minor−patch CI 跨 0 `[−0.254484, +0.739803]`**（main 在 0 上方），R2-52 的 minor−patch CI 仅在 0 上方一点 `[+0.035994, +0.726763]`，说明 short/local baseline 下该差值不再能与 0 区分；涉及 major 的区间始终很宽跨 0。patch 组内 Δ 的主口径 CI 原本跨 0，R2-13 仍跨 0（`−0.008564` 起），R2-52 才略在 0 上方。R2-13 的排除是协议要求的零基线逐条排除，不是看结果挑样本。

### R3｜排除低基线 release（主基线周均 `<1`，严格小于；`=1.0` 保留）

从 main 的 44 个已纳入 release 出发，按主基线 `baseline_weekly_bugs<1` 排除 **28** 个（major 2 / minor 3 / patch 23），剩余 **n=16**（major **1** / minor 4 / patch 11）。主基线、ratio、逐 release Pre/Post/Δ 不重算，只改变参与汇总的集合。被排除/保留名单可查 `rq3_type_robustness_subset_members.csv` 与分轮 meta。唯一保留的 major 是 `1.0`（基线 1.333，Δ +1.594149）。

| 行 | n | 点估计 | 95% CI | 状态 |
|---|---:|---:|---:|---|
| major Δ | 1 | +1.594149 | NA | single_release |
| minor Δ | 4 | +0.750079 | [+0.434738, +1.031334] | estimable |
| patch Δ | 11 | +0.355487 | [−0.054963, +0.742267] | estimable |
| major−minor | 1 vs 4 | +0.844069 | NA | single_release |
| major−patch | 1 vs 11 | +1.238662 | NA | single_release |
| minor−patch | 4 vs 11 | +0.394593 | [−0.091660, +0.897161] | estimable |

- 排除低基线后 **minor−patch 点估计仍为正（+0.394593）但 95% CI 跨 0 `[−0.091660, +0.897161]`**；patch 组内 Δ 的 CI 也跨 0。major 组仅 1 个 release，涉及 major 的区间按协议一律 NA（不报假窄区间）；该子集不当主发现、不替换主口径。

### R4｜预定义贪心非重叠子集（仅换参与汇总的 release 集合）

主分析 44 个 release 中 **41 个（93.18%）与至少另一个 release 的 16 周事件窗有正时长重叠**；按 D4 预定义贪心规则（按 `(anchor UTC 升序, tag 升序)`，只接受与全部已接受窗口无正时长相交者，边界相接允许，不按类型分别贪心、不按结果替换）得到 **n=16**（major **1** / minor 3 / patch 12），未选中 28 个（major 2 / minor 4 / patch 22）。额外核查选中窗口两两确实无正时长交集；但“日历窗口不交叠”不等于观测独立，不能据此作独立性或因果声明。

| 行 | n | 点估计 | 95% CI | 状态 |
|---|---:|---:|---:|---|
| major Δ | 1 | +3.372302 | NA | single_release |
| minor Δ | 3 | +0.726992 | [+0.306874, +1.124101] | estimable |
| patch Δ | 12 | +0.262337 | [−0.175420, +0.702431] | estimable |
| major−minor | 1 vs 3 | +2.645311 | NA | single_release |
| major−patch | 1 vs 12 | +3.109965 | NA | single_release |
| minor−patch | 3 vs 12 | +0.464655 | [−0.113553, +1.031174] | estimable |

- 非重叠子集中唯一保留的 major 变为 `2.0.0`（Δ +3.372302，与 R3 保留的 `1.0` 不同——正是不同子集样本构成差异的直接提醒）；major 仍仅 1 个，涉及 major 的区间全部不可估计。**minor−patch 点估计仍正（+0.464655）但 95% CI 跨 0 `[−0.113553, +1.031174]`**，patch 组内 Δ CI 亦跨 0。重叠比例高、子集 n 小且 major 单例，结果只能作如实敏感性，不称“非重叠所以稳健”。

### R5｜旧 `release_kind` 替代分类（冻结 `main@be5215a` 旧实现；样本与指标不变）

在 main 已纳入的 44 个 release 上仅把 `kind` 换成 `legacy_release_kind`，周计数、主基线、ratio、Pre/Post/Δ 完全不变（审计：除 kind 外所有列逐值相等，最大 Δ 变化 0）。被改判 **2 个 tag**：`0.11`（minor→patch）、`0.12`（minor→patch）——两段式 `x.y (y>0)` 旧判 patch、共享分类判 minor。共享分类 n=3/7/34 → 旧分类 **n=3/5/36**（样本仍 44，无增删；major 不涉改判故不变）。完整改判清单见 `rq3_type_robustness_r5_reclassified.csv`。

| 行 | n | 点估计 | 95% CI | 状态 |
|---|---:|---:|---:|---|
| major Δ | 3 | +1.309223 | [−1.038781, +3.372302] | estimable |
| minor Δ | 5 | +0.703545 | [+0.314856, +1.063351] | estimable |
| patch Δ | 36 | +0.242401 | [+0.004540, +0.468195] | estimable |
| major−minor | 3 vs 5 | +0.605678 | [−1.668898, +2.595132] | estimable |
| major−patch | 3 vs 36 | +1.066822 | [−1.237295, +3.088335] | estimable |
| minor−patch | 5 vs 36 | +0.461144 | [+0.005240, +0.882205] | estimable |

- 旧分类下 minor−patch 点估计 +0.461144（主口径 +0.427939），95% CI `[+0.005240, +0.882205]` 仍勉强在 0 上方（下端由 +0.048297 缩到 +0.005240）；major 两个对比仍宽且跨 0。旧分类只作替代分类敏感性，不写回主指标、不改 `analysis/02`、不替换共享分类主口径。

### 稳健性结论（按协议 §6.9，全部预设如实报告）

1. **方向不是稳健性的全部**：42 行里 36 个预设行（相对 main 的 6 个参考行）点估计符号全部与 main 相同为正（`direction_vs_main=same`），但 95% CI 对口径敏感：最终表 `ci_vs_zero` 为 `includes_zero` 24 行、`excludes_zero_positive` 12 行、`not_estimable` 6 行。不能只报同向点估计。
2. **major 与其它类型的差异当前样本无法可靠区分**：main 的 major−minor `+0.655709 [−1.628847,+2.665359]`、major−patch `+1.083648 [−1.220827,+3.095480]` 以及 R1/R2/R5 对应区间全部宽且跨 0；R3/R4 中 major 均只剩 n=1，涉及 major 的 CI 全部 NA（`single_release`）。major 自身 Δ 的 CI 全部跨 0 或不可估计，均值还明显受一两个 release 支配。
3. **唯一在 main CI 位于 0 上方的 minor−patch（Δ 均值差 +0.427939 [+0.048297,+0.800316]）不稳健**：仅 R2-52 `[+0.035994,+0.726763]` 与 R5 `[+0.005240,+0.882205]` 仍在 0 上方且下端很靠近 0；在 **R1 中位数 `[−0.097001,+1.124101]`、R2-13 `[−0.254484,+0.739803]`、R3 `[−0.091660,+0.897161]`、R4 `[−0.113553,+1.031174]` 均跨 0**。因此不能称“minor 比 patch 的 Δ 更高”是稳健或确认性显著；按协议应表述为：**探索性点估计在各预设均为正，但区间/量级随汇总估计量、基线长度与子集口径变化；当前样本不足以可靠区分 minor 与 patch 的 Δ 差异，更不足以作类型因果排序。**（R1 为 Δ 中位数差的替代对比量，估计量不同；把其方向作对照时需明示。）
4. **组内变化也须分开看**：minor 的组内 Δ 在所有可估计情景（main、R1、R2-13、R2-52、R3、R4、R5）点估计为正且 CI 在 0 上方；但这是发布前后组内 ratio 变化，不是类型间主对比，不替代 minor−patch 差值，也不能作因果或确认性显著声明。patch 的组内 Δ CI 在 main/R1/R2-13/R3/R4 跨 0，只在 R2-52 与 R5 勉强在 0 上方，不稳健。major 不确定。
5. **样本/口径限制更明确**：总样本仍只有 44 个 release；R3/R4 子集各 16 个且 major 只剩 1 个（R3 留 `1.0`、R4 留 `2.0.0`），涉及 major 的区间不可估计；R2-13 依协议排除 4 个零基线 tag；R1 为中位数替代估计量；R5 仅 2 个 tag 改判但使主对比下端从 +0.048 缩到 +0.005；窗口重叠 41/44（93.18%）与低基线 28/44 仍在主口径中，bootstrap 不修复重叠/时间依赖。所有结论仍为探索性，不换主口径、不只报有利结果、不追加事后口径。

**下一步（D9）**：把 D7 主结果与上述 D8 全部预设稳健性同步写入报告主文、稳健性/效度威胁、方法/数据字典/分析索引；本 D8 节仅记录真实分析结果，不预先宣称报告已完成。

## D9 报告主文、稳健性与口径同步（2026-12-24）

> **状态：D9 三轮已完成；未新增分析、未改主口径或任何 D3–D8 数值结果。** 实际完成日期为 2026-12-24，按真实日期记录。

- **R1 报告研究设计与主结果**：`report/main.md` §5.3 已替换为 RQ3“发布类型异质性：三类正式发布前后的缺陷 issue 上报变化”，写入问题与措辞边界、2026-12-18 本地重建快照与口径、样本流程（69→60→44；major 3 / minor 7 / patch 34；704 行）、主估计量与分层 release 级 bootstrap、表 RQ3-2 三组 `Pre/Post/Δ` 与 95% CI、表 RQ3-3 三个两两 `Δ` 均值差、图 RQ3-1 分组周曲线与图 RQ3-2 森林图；每个数值标明来源 CSV/图/元数据，未写因果或“显著”。
- **R2 稳健性、解释边界与效度威胁**：`report/main.md` §5.3 增补表 RQ3-4 与 R1–R5 叙述；`docs/threats-to-validity.md` 第 6 节增补 RQ3 专项威胁——构念与快照、窗口重叠（41/44）、小样本与 major 单例、低基线（28/44）、分类敏感性（0.11/0.12 改判）、基线长度/汇总估计量、多重比较、混淆与外部效度，逐项说明影响方向与缓解/承认。结论与 D8 一致：**minor−patch 主口径点估计 +0.427939、95% CI `[+0.048297, +0.800316]`，但在 R1、R2-13、R3、R4 均跨 0，不稳健；major 相关对比宽或不可估计；当前样本不足以可靠区分三类发布前后缺陷 issue 上报变化的差异**。CI 跨 0 不写成“无影响”，主口径未替换。
- **R3 口径同步**：`docs/methodology.md` §6 RQ3 改为发布类型异质性方法（旧 RQ3 生存分析原段移除并已在 RQ4 5.7–5.9 记录）；`docs/data-dictionary.md` 补齐 `rq3_release_diagnostics*` 与 `rq3_type_robustness*`（含 R1–R5 分轮表、R2 逐 release、R3/R4 成员与 R5 改判清单）字段说明，并把 `issue_lifecycle.csv`、`rq3_survival_input.csv`、`rq3_cox_summary.csv` 标为旧三问编号遗留（现归 RQ4）；`analysis/README.md` 更新 RQ3 脚本清单与 D2–D8 全流程入口、输出名；本 findings 文件更新阶段状态并留存本 D9 记录。
- **同行复核状态（如实）**：按用户本次要求，PR 不 @ 其他人；未取得 P2/P4 对新文档的逐项书面审阅意见，不把“未收到修改意见”写成已审阅通过。D10 交接时继续如实记录待复核项；若无文字需改，不为凑轮次造“审阅修复”提交。
- **数值追溯**：D9 未重算结果；主结果见 `rq3_release_type_summary.csv` 与 `rq3_type_contrasts.csv`，稳健性见 `rq3_type_robustness.csv`（42 行）及 `rq3_type_robustness_meta.json`，样本诊断见 `rq3_release_diagnostics.csv`。报告表 RQ3-2/3/4 的展示值均为这些表 6 位小数舍入；完整精度以 CSV 10 位小数为准。

## D10 独立复现与交接（2026-12-25）

> **状态：D10 R1–R2 完成；只做验证、核对与交接，未新增分析、未改口径、未改 D3–D9 任何数值结果或主图。** 实际完成日期 2026-12-25，与计划一致。完整记录见 `docs/p3-rq3-handoff.md`。

- **R1 干净环境复现**：在 `main@6858a14` 上新建临时 detached worktree、全新 Python 3.11.4 venv（pandas 2.2.3 / numpy 2.2.5 / matplotlib 3.10.3 / scipy 1.17.1 / pytest 8.3.4 / ruff 0.17.8 / requests 2.34.2），从 P3 本地 2026-12-18 冻结快照放入同一输入：`issues.jsonl` 48e4…、`MANIFEST.json`（raw）4c49…、`git_tags.csv` 6a0a…、`git_commits.csv` 8a32…、`git_meta.json` d0fc…、`rq2_event_windows.csv` d56a…；用 D3 当时版本 `501d630:scripts/build_dataset.py` 从旧 raw 重建 `issues.csv`，得到原哈希 `3413dc00…`（880,266 bytes，5,659 条，698 个 is_bug issue）。**174 个 P3 测试通过（5.46s）；ruff check 通过；14 个 RQ3 入口全部 exit 0（约 11.4s）；`scripts.validate` exit 0（2 条 RQ3 外警告）**。
- **复现结果**：与 `HEAD` 入库版本逐项对比，**15 张 RQ3 CSV 全部 SHA-256 与行数一致**（清单 60、窗口 704、诊断 44、release 指标 44、三组汇总 3、两两对比 3、周曲线 48、稳健性长表 42 及 7 张分轮表），**3 张 RQ3 PNG 字节与像素均一致**，再生 `docs/rq3-release-kind-diff.md` 逐字节一致（31 个在库 RQ3 产物中 19 个字节一致；完整哈希见交接单 §1.4）。无任何点估计、区间、n 或样本量变化。
- **仅元数据差异（已解释）**：12 个 `*_meta.json` 只在 `generated_at`、父/子 meta 哈希与字节数、D3→HEAD 源文件换行哈希（`82a26398…`→`c3452c1d…`，`44eaad7` 仅改写出换行，规则不变）以及 R2 输入血缘上不同。另确认 `rq3_type_robustness_meta.json` 记录的 `part_R1_meta` 哈希对应 CRLF 版（12,237 bytes / `01e7…`），入库 LF 版为 11,967 bytes / `1b2b…`，复算只是行尾差异，非数据损坏。
- **发现并保留的两项口径事实**：① `main` 当前 `issues.csv` 已是 P1 2026-12-22 快照 `099b…`（5,658 条），RQ3 主链输入是旧快照 `3413…`（5,659 条）；两快照只差 1 条非缺陷 issue #6199，698 个缺陷 issue 一致，raw 与旧 `issues.csv` 不入库，复现需按交接单 §1.2 重建/取得同哈希输入；② D8 R2 原执行时读到较新 `099b…` 快照，本次用主快照 `3413…` 重跑 R2 的 `_r2_baseline.csv` 与 `_r2_releases.csv` 仍与入库逐字节一致，数值不受影响，但 meta 血缘与正文“同一快照”的措辞需 P1 定稿时留意。均为遗留风险，未改主结果。
- **R2 交接与贡献核对**：`docs/p3-rq3-handoff.md` 补齐交付物索引、一页答辩要点（问题/口径/样本/估计量/主结果/稳健性/一句话收尾/常见追问）、未决问题 O1–O7 与交接确认清单。GitHub 查询确认 P3 在 D1–D9 的 **20 个 PR 全部 MERGED、CI SUCCESS、均用 Merge commit**；`docs/contributions.md` 中 D1–D9 的 9 条实质贡献行逐一对应实质 PR，**无漏补**（D1 行同时引用 Issue #6）。D1 Issue #6 已是 `CLOSED/COMPLETED`（2026-12-18T10:14:28Z 关闭），D10 不再重复关闭，以交接文档 + 主 PR + Issue #6 收尾评论留痕，未 @ 任何人。仍未取得 P1 确认收到、P2 `is_bug` 正式确认、P1 正式冻结快照、P2/P4 书面审阅，均如实列为未决，不写成已确认。
