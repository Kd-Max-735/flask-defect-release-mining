# RQ3 发现记录

> 当前阶段：**D7 探索性区间与两两对比（2026-12-22）**。以下点估计与 95% CI 均来自 D3 真实窗口底表及其 D6/D7 派生表；区间为按 `kind` 分层的 release 级百分位 bootstrap（seed `20261216`、B=10,000），仅为**探索性不确定性描述**，不作确认性显著、因果或“影响”解读。D6 描述性 v0 保留为历史记录，当时“待 bootstrap”的状态已由下方 D7 节补充完成。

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

> **状态：D7 R1–R4 已完成；D8 预设稳健性（R1–R5）尚未执行。** 本节区间是协议 v1.3 §5 预设的**按 `kind` 分层、类型内有放回重采样 release 的非参数 bootstrap**：每次重采样为每组抽 `n_g` 个 release（带完整 `(Pre_r, Post_r, Δ_r)` 三元组），`seed=20261216`、`B=10,000`、`PCG64`，百分位 95% CI 取 `numpy.quantile(method="linear")` 的 2.5%/97.5% 分位。组内 CI、三个两两差值 CI 与周曲线区间带使用同一 seed、类型顺序（major → minor → patch）与组内顺序（`release_date` UTC 升序、`tag` 升序）的主重采样；**不把周当独立样本，不计算 p 值，不宣称确认性显著或因果**。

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
- **minor−patch 在本样本中的点估计为正（+0.427939），95% CI `[+0.048297, +0.800316]` 位于 0 上方**；这只是探索性不确定性描述：幅度较小、依赖该样本与分类口径，D8 的预设稳健性（中位数、13/52 周基线、低基线/非重叠子集、旧分类）尚未执行，不能称为稳健或确认性显著，也不能作因果解读。三项对比只作预设探索性依次报告，不做 p 值筛选、不因 CI 是否跨 0 改写措辞为“证明/显著提高”。

### 最终周对齐曲线与两张主图（D7 R4）

- **`figures/rq3_release_type_profiles.png`（最终分组主图）**：三组周对齐 `ratio` 折线为组内 release 等权均值，阴影为每个 `kind × week_offset` 的百分位 95% bootstrap 区间带（按 kind 分层、类型内重采样 release 并带整条 16 周曲线）；三类区间带均可估计（`ci_status=estimable`）。发布当周（`week_offset=0`，UTC 半开桶 `[anchor, anchor+1周)`）的点估计与区间为：major `6.870441 [2.770083, 12.589928]`（n=3）、minor `4.202893 [1.867412, 6.852865]`（n=7）、patch `2.746242 [1.852089, 3.714917]`（n=34）。这些是辅助描述，**不是主对比**；major 的区间带非常宽（上端 12.589928），图上纵轴完整显示至最高上界以上，未截断真实值。
- **`figures/rq3_type_contrasts.png`（森林图）**：逐行绘制三个两两 `Δ` 均值差（点估计）与同一套重采样的百分位 95% CI，标注两组 release 数 n、0 参考线、单位/口径、CI 类型、seed、B、窗口重叠/低基线保留与探索性边界；图中不写“显著”或因果结论。数值来自 `data/processed/rq3_type_contrasts.csv`，图与表一致。
- 两张图的生成入口均为 `python -m analysis.03_release_type_compare`；对应底表为 `rq3_release_type_profiles.csv`（48 行，包含 `mean_ratio`、`ci_low`、`ci_high`、`ci_status`）与 `rq3_type_contrasts.csv`；元数据为 `rq3_release_type_profiles_meta.json`（`stage=D7 R4`、`bootstrap` 版本/seed/顺序/退化规则、输入哈希与审计）、`rq3_release_type_summary_meta.json`（`stage=D7 R2`）与 `rq3_type_contrasts_meta.json`（`stage=D7 R3`）。

### 解释边界与下一步（D7 收工）

- 上述区间只描述**给定分类口径与冻结输入下，release 级重采样的样本内变异性**；不是潜在缺陷总数或发布造成的因果效应。区间宽、方向混合的不确定性必须与点估计同时报告；“区间跨 0”不等于“无差异/无影响”，“区间不跨 0”不等于确认性显著。
- 主要限制：major 仅 3 个 release、minor 7 个、patch 34 个；D4 诊断显示 44 个纳入 release 中 41 个（93.18%）与至少另一个 release 的 16 周窗口重叠、28 个（63.64%）基线周均缺陷数 `<1`，按协议均保留在主分析；bootstrap 不修复窗口重叠/时间依赖，也不吸收分类不确定性。输入仍是 P3 按用户指示本地重建的真实快照，不是 P1/P2 的正式交付；`is_bug` 使用仓库既有实现、尚未获 P2 确认，官方冻结快照到达后应核对哈希并重跑。
- **下一步（D8）**：按协议 v1.3 §6 完成预设稳健性 R1（中位数）、R2（13/52 周基线）、R3（排除低基线）、R4（窗口重叠与贪心非重叠子集）、R5（旧 `release_kind` 替代分类），全部如实报告并保留主口径；在此之前不追加事后口径或改写主结果。
