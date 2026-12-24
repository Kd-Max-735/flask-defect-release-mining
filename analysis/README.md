# analysis/

每个脚本对应一个研究问题，输出图到 `figures/`、表到 `data/processed/`。

| 脚本 | 研究问题 | 输出 |
|---|---|---|
| `01_overview.py` | RQ1 上报率演化 + 变点 + 漂移诊断 + 周粒度诊断 + 窗口稳健性 | `rq1_monthly_activity.png`、`rq1_bug_share.png`、`rq1_changepoint_sensitivity.png`、`rq1_weekly_activity.png`、`rq1_monthly.csv`、`rq1_weekly.csv`、`rq1_changepoints.csv`、`rq1_window_sensitivity.csv`、`rq1_shift_summary.csv`、`rq1_changepoints_meta.json` |
| `02_release_event_study.py` | RQ2 发布事件窗口 | `rq2_event_window.png`、`rq2_event_windows.csv` |
| `03_release_type_compare.py` | RQ3 发布类型异质性（D7 最终分组周曲线 + 95% CI 区间带；并绘制类型差值森林图） | `rq3_release_type_profiles.png`、`rq3_type_contrasts.png`、`rq3_release_type_profiles.csv`、`rq3_release_type_profiles_meta.json` |
| `03_rq3_type_robustness.py` | RQ3 预设稳健性 R1–R5 方向对照图（D8） | `rq3_type_robustness.png` |
| `03_lifecycle_survival.py` | 旧 RQ3 缺陷到发布时延（旧三问编号遗留，归 RQ4；现行 RQ4 入口见 `analysis/rq4/` 与 P4 报告） | `rq3_km.png`、`rq3_survival_input.csv`、`rq3_cox_summary.csv` |

## 为什么用 .py 而不是 .ipynb

1. **diff 干净**：notebook 的 JSON 里混着输出和 base64 图片，一次执行就是几百行 diff，review 基本没法看。
2. **能直接进 CI**：`python analysis/01_overview.py` 可以在无界面环境跑，notebook 要额外套 nbconvert。
3. **复现明确**：脚本从读表到出图是一条直线，不会出现"第 7 个单元格用了第 3 个单元格的旧变量"。

想交互式探索时，两种方式都行：

- VS Code 打开 `.py`，用 Interactive Window（按 `# %%` 分单元格）；
- 或转成 notebook：`jupytext --to ipynb analysis/01_overview.py`（记得把 `.ipynb` 加回 `.gitignore`，或只提交清空输出的版本）。

## 约定

- 每个脚本都必须能**独立运行**，不依赖别的脚本留下的内存状态。
- 图必须自解释：标题、坐标轴单位、样本量、口径说明（用 `common.footnote`）。
- 改分析口径时，同步更新 `docs/methodology.md`；改字段时同步 `docs/data-dictionary.md`。
- 阶段结论先写进 `docs/findings.md`（自建），再润色进报告——避免"结论只存在于某人脑子里"。

## RQ1 时间序列与变点

```powershell
python -m analysis.01_overview
```

默认分析窗口为 `2015-01` 至最后一个完整月（当前快照 2026-11），PELT 惩罚网格为
`pen=5/10/20`、主报告值为 `10`。脚本先核对 `data/processed/issues.csv` 与根
`MANIFEST.json` 的哈希，再生成 4 张图、月度面板、周粒度诊断表（周一 UTC 周桶）、变点 long 表、
`rq1_window_sensitivity.csv`（2018-01 起点的窗口稳健性）、候选变点前后均值和审计元数据；纯函数在
`analysis/rq1_timeseries.py`，测试在 `tests/test_rq1_timeseries.py`。`--pen` 必须在
`--penalties` 中。周粒度只作描述性诊断，13 周滚动的占比重采样为 13 周合计 `bugs / total`，
不输入 PELT（PELT 仍用月度计数）；窗口敏感性只比较 2015-01 与 2018-01 两个起点，
其余设置（终点、模型、`min_size`、`pen`）不变。

## RQ3 发布类型异质性：入口与产物（D2–D8，D9 同步）

RQ3 回答“patch、minor、major 三类正式发布前后的缺陷 issue 上报变化是否不同”，统一口径见 `docs/methodology.md` 的 RQ3 节与 `docs/rq3-release-type-plan.md`（协议 v1.3），字段见 `docs/data-dictionary.md`，结果记录见 `docs/findings.md`。**输入快照**为 P3 按用户指示于 2026-12-18 用共享脚本本地重建并冻结的真实数据（2,784 issue / 2,875 PR；`is_bug` 沿用仓库既有实现、尚未获 P2 确认；不是 P1/P2 正式交付，也不是 RQ1 的 2026-12-22 快照）。`data/processed/rq3_release_windows.csv` 是全部下游的共享底表（44 release × 16 = 704 行，输入 SHA-256 `a8299099…`）。D9 只同步文档，不新增分析、不改已有结果。

完整重跑顺序（从含冻结 `data/raw/` 的检出一致快照开始；各产物均入库并带伴随 `*_meta.json`）：

```powershell
# D2 正式发布清单与共享/旧分类逐 tag 对账（读 data/raw/git_tags.csv）
python -m scripts.build_rq3_release_inventory
python -m scripts.build_rq3_release_kind_diff
# D3 事件窗口底表（读 data/processed/rq2_event_windows.csv 与同一快照 issues.csv）
python -m scripts.build_rq3_release_windows
# D4 发布窗口重叠/低基线/覆盖诊断表
python -m scripts.build_rq3_release_diagnostics
# D6 release 级指标；D7 同入口为三组补 95% CI
python -m scripts.build_rq3_release_level_metrics
python -m scripts.build_rq3_release_type_summary
# D7 两两 Δ 差值表与两张主图（周曲线 + 森林图）
python -m scripts.build_rq3_type_contrasts
python -m analysis.03_release_type_compare
# D8 预设稳健性 R1–R5 分轮表 → 42 行汇总长表 → 方向对照图
python -m scripts.build_rq3_robustness_median
python -m scripts.build_rq3_robustness_baseline
python -m scripts.build_rq3_robustness_subsets
python -m scripts.build_rq3_robustness_legacy
python -m scripts.build_rq3_type_robustness
python -m analysis.03_rq3_type_robustness
```

- **类型与窗口**：共享 `analysis/release_types.py`（`x.y` 补 `.0`；major/minor/patch）；正式锚点 `creator_date` UTC；事件窗口 `-8…+7` 共 16 个半开周桶，基线 `-26…-9` 共 18 桶；只计 `kind == issue` 且 `is_bug` 的 issue，PR 不计。
- **主结果**：`data/processed/rq3_release_level_metrics.csv`（44 release 一行）、`rq3_release_type_summary.csv`（三组 `Pre/Post/Δ` 与 95% CI）、`rq3_type_contrasts.csv`（三个两两 `Δ` 均值差与同套重采样 CI）、`rq3_release_type_profiles.csv`（48 行周曲线底表）及 `figures/rq3_release_type_profiles.png`、`figures/rq3_type_contrasts.png`。
- **预设稳健性**：`data/processed/rq3_type_robustness.csv` 为 42 行长表（main + R1 中位数 + R2-13/R2-52 基线 + R3 低基线 + R4 贪心非重叠 + R5 旧分类；各情景 3 组 + 3 对比），分轮表 `rq3_type_robustness_r1_median.csv`、`_r2_baseline.csv`/`_r2_releases.csv`、`_r3_r4_subsets.csv`/`_subset_members.csv`、`_r5_legacy.csv`/`_r5_reclassified.csv`，方向对照图 `figures/rq3_type_robustness.png`。仅 main 为 `is_primary_design=True`，全部 `replaces_main=False`。
- **数值边界**：三组 `n=3/7/34`；主口径 minor−patch 点估计 +0.427939（95% CI `[+0.048297, +0.800316]`），但在 R1、R2-13、R3、R4 的 CI 跨 0，不稳健；major 相关对比宽或不可估计。全部为探索性描述，不计算 p 值、不宣称显著或因果，主口径未被替换。详见 `docs/findings.md` 与 `report/main.md` §5.3。

分层 release 级 bootstrap 纯函数在 `analysis/rq3_release_bootstrap.py`（按 kind 分层、类型内有放回重采样 release，seed `20261216`、B=10,000、PCG64、百分位 2.5%/97.5%）；`n_g=0/1` 按协议 §5.3 记 `empty_group`/`single_release` 并抑制退化 CI。诊断纯函数在 `analysis/rq3_diagnostics.py`，指标/汇总纯函数在 `analysis/rq3_release_metrics.py`，稳健性汇总纯函数在 `analysis/rq3_type_robustness.py`；对应单测在 `tests/test_release_types.py`、`tests/test_rq3_*.py`。
