# analysis/

每个 RQ 都有独立入口和可测试纯函数；当前一键入口为 `python scripts/run_all.py`（离线重放已冻结输入），不需要联网。

| 入口 | 研究问题 | 主要输出 |
|---|---|---|
| `01_overview.py` | RQ1 上报率演化、PELT、漂移与窗口/周粒度诊断 | `figures/rq1_*.png`、`data/processed/rq1_*.csv`、`rq1_changepoints_meta.json` |
| `02_release_event_study.py` | RQ2 **Flask 总体**发布事件研究（不按 type 分组） | `figures/rq2_event_window.png`、`figures/rq2_robustness.png`、`data/processed/rq2_data_flow.csv`、`rq2_definition_sensitivity.csv`、`rq2_release_week_decomposition.csv`、`rq2_event_windows.csv`、`rq2_release_metrics.csv`、`rq2_weekly_profile.csv`、`rq2_overall_effect.csv`、`rq2_unnormalized_summary.csv`、`rq2_scenario_members.csv`、`rq2_placebo_windows.csv`、`rq2_event_study_meta.json` |
| `evaluate_defect_rule.py`（`scripts/`） | RQ2 缺陷规则 vs 标签一致性诊断（非人工验证） | `data/processed/rq2_rule_diagnostic.csv/.json` |
| `03_release_type_compare.py` | RQ3 发布类型异质性：三类发布 Pre/Post/Δ 周曲线 + 森林图 | `figures/rq3_release_type_profiles.png`、`figures/rq3_type_contrasts.png`、`data/processed/rq3_release_type_profiles.csv`、`rq3_type_contrasts.csv` 及 `*_meta.json` |
| `03_rq3_type_robustness.py` | RQ3 R1–R5 方向对照图 | `figures/rq3_type_robustness.png` |
| `04_lifecycle_survival.py` | RQ4 KM/耗时分布（从冻结 RQ4 派生表）。现行完整采集、关联、发布映射、Cox、AST、案例审计模块在 `analysis/rq4/` | `data/processed/rq4/*`、`figures/rq4/*` |

## RQ1

```powershell
python -m analysis.01_overview
```

默认窗口 2015-01 至最后完整月（当前 2026-11），PELT 主网格 pen=5/10/20；先核对 `issues.csv` 与根 `MANIFEST.json` 的哈希。周粒度只作描述，不输入 PELT。纯函数在 `analysis/rq1_timeseries.py`，测试在 `tests/test_rq1_timeseries.py`。

## RQ2 — Flask 总体发布事件研究

```powershell
python -m analysis.02_release_event_study
python -m scripts.evaluate_defect_rule
```

**输入是 Flask，不是 GitLab Runner。** 主口径在 2026-12-27 新快照的 44 个正式发布上等权汇总，基线为 `-26…-9`（18 周）的周均规则缺陷，事件窗 `-8…+7`；release 级百分位 bootstrap 的 seed=20261216、B=10,000；另给中位数、低基线、非重叠子集、剔除发布当周、13/52 周基线、假锚点前移 26 周的安慰剂。详细结果与运行说明见 `docs/rq2-runbook.md`。纯函数在 `analysis/rq2_event_study.py`、`analysis/rq2_data_audit.py`、`analysis/rq2_defect_audit.py`；人工标注工具在 `scripts/defect_annotation.py`。

**缺陷分类限制**：`is_bug` 仍是规则口径；新快照上的标签/关键词诊断 κ=0.2384（379 条有标签 issue 上），不能写成人工 κ 或人工验证通过。原 P2 的 GitLab 结果已从当前树和重写后的分支历史移除；远端旧对象缓存是否清零由 GitHub 控制。

## RQ3 — 发布类型异质性

共享底表：`rq2_event_windows.csv` 由 RQ2 脚本生成，RQ3 建立 `rq3_release_windows.csv` 并按共享分类器/覆盖规则纳入 44 个 release。完整重跑（`run_all.py` 已包含，亦可逐条）：

```powershell
python -m scripts.build_rq3_release_windows
python -m scripts.build_rq3_release_diagnostics
python -m scripts.build_rq3_release_level_metrics
python -m scripts.build_rq3_release_type_summary
python -m scripts.build_rq3_type_contrasts
python -m analysis.03_release_type_compare
python -m scripts.build_rq3_robustness_median
python -m scripts.build_rq3_robustness_baseline
python -m scripts.build_rq3_robustness_subsets
python -m scripts.build_rq3_robustness_legacy
python -m scripts.build_rq3_type_robustness
python -m analysis.03_rq3_type_robustness
```

现行主链在修正缺陷关键词后已重算：44 release（major 3 / minor 7 / patch 34），minor−patch 主对比 +0.733850（[+0.299911, +1.197694]）；R1、R2、R5 的区间在 0 上方，但 R3 排除低基线、R4 贪心非重叠子集的区间跨 0；major 区间宽或不可估计，结论仅为探索性。口径见 `docs/methodology.md`，输入血缘与对账结果见 `data/processed/rq3_*_meta.json`。

## RQ4 — 生命周期

```powershell
python -m analysis.04_lifecycle_survival     # 离线：从冻结 RQ4 表重算 KM/分布
python -m analysis.rq4.coverage
python -m analysis.rq4.evidence_survival
python -m analysis.rq4.reporter_groups
```

完整原始快照重建（关联、发布映射、Cox、AST）需要本地独立 workdir 及原始 Git/Timeline/PR 缓存，步骤见 `analysis/rq4/README.md`；这些原始文件不入库。当前离线入口只重算已冻结派生表的统计，不冒称重新完成原始采集；案例独立回查因缓存缺失已移除。现行结果覆盖 64/637 条规则缺陷（10.05%），详见 `report/p4_rq4.md`。

## 通用约定

- 脚本都能独立运行，不依赖别的脚本留下的内存状态。
- 输出 `*_meta.json` 记录输入哈希、参数与限制；Windows 下 JSON 元数据统一写 LF。
- 改字段/口径时同步 `docs/data-dictionary.md`、`docs/methodology.md`，并跑 `python scripts/run_all.py` 与 `python -m pytest -q`。
- 旧三问时期的 `analysis/03_lifecycle_survival.py` 与旧 `scripts.link_issue_to_release` 已移除，不再属于现行主链；RQ4 的数据流统一在 `analysis/rq4/`。
