# analysis/

每个脚本对应一个研究问题，输出图到 `figures/`、表到 `data/processed/`。

| 脚本 | 研究问题 | 输出 |
|---|---|---|
| `01_overview.py` | RQ1 上报率演化 + 变点 + 漂移诊断 + 周粒度诊断 + 窗口稳健性 | `rq1_monthly_activity.png`、`rq1_bug_share.png`、`rq1_changepoint_sensitivity.png`、`rq1_weekly_activity.png`、`rq1_monthly.csv`、`rq1_weekly.csv`、`rq1_changepoints.csv`、`rq1_window_sensitivity.csv`、`rq1_shift_summary.csv`、`rq1_changepoints_meta.json` |
| `02_release_event_study.py` | RQ2 发布事件窗口 | `rq2_event_window.png`、`rq2_event_windows.csv` |
| `03_release_type_compare.py` | RQ3 发布类型异质性（D7 最终分组周曲线 + 95% CI 区间带；并绘制类型差值森林图） | `rq3_release_type_profiles.png`、`rq3_type_contrasts.png`、`rq3_release_type_profiles.csv`、`rq3_release_type_profiles_meta.json` |
| `03_lifecycle_survival.py` | RQ3 缺陷到发布的时延（旧编号，待迁移 RQ4） | `rq3_km.png`、`rq3_survival_input.csv`、`rq3_cox_summary.csv` |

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

## RQ3（D7）推断表的生成入口

- `python -m scripts.build_rq3_release_type_summary`：读取 D6 R1 release 级指标，生成三组 `Pre/Post/Δ` 点估计与百分位 95% bootstrap CI（`data/processed/rq3_release_type_summary.csv`）。
- `python -m scripts.build_rq3_type_contrasts`：读取 release 级指标与上一步汇总，生成三个预设两两 `Δ` 均值差与同套重采样 CI（`data/processed/rq3_type_contrasts.csv`），并审计组内区间复算/代数关系。
- `python -m analysis.03_release_type_compare`：生成带 95% CI 区间带的周曲线底表与两张最终主图（`figures/rq3_release_type_profiles.png`、`figures/rq3_type_contrasts.png`）；森林图直接读取上一步对比表。

分层 release 级 bootstrap 纯函数在 `analysis/rq3_release_bootstrap.py`（按 kind 分层、类型内有放回重采样 release，seed `20261216`、B=10,000、PCG64、百分位 2.5%/97.5%）；`n_g=0/1` 按协议 §5.3 记 `empty_group`/`single_release` 并抑制退化 CI。所有区间为探索性描述，不计算 p 值、不宣称显著或因果。
