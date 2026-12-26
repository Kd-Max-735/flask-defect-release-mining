# RQ2（Flask 缺陷识别与发布效应）运行说明

RQ2 的研究对象是 **`pallets/flask`**，不再使用 GitLab Runner 的旧缓存或旧报告。
统一输入为 `data/processed/issues.csv`（2026-12-22 冻结快照）与共享正式发布清单
`data/processed/rq3_release_inventory.csv`。

## 1. 总体发布事件研究

在仓库根目录安装依赖并运行：

```powershell
pip install -r requirements.txt
python -m analysis.02_release_event_study
```

主口径把 2015-01-01 起的全部 44 个正式发布等权汇总，不按发布类型拆分：

- 事件窗：锚点前 `-8…-1` 与后 `0…+7`，共 16 个 UTC 半开周桶；
- 基线：锚点前 `-26…-9` 的 18 个周桶周均缺陷数，剔除事件窗；
- 只计 `kind == issue` 且 `is_bug` 为真的记录；
- 每个 release 计算 `Pre/Post/Δ`，总体点估计为 44 个 release 的等权均值；
- 区间来自 release 级 percentile bootstrap（B=10,000，seed=20261216，PCG64），
  同一批重采样同时计算 Pre/Post/Δ；
- 主要限制：窗口重叠、低基线、少量 release，且 `is_bug` 只是规则口径。

输出：

| 文件 | 用途 |
|---|---|
| `data/processed/rq2_event_windows.csv` | 44 release × 16 周 = 704 行共享窗口底表 |
| `data/processed/rq2_release_metrics.csv` | 每个 release 的 Pre/Post/Δ |
| `data/processed/rq2_weekly_profile.csv` | 周对齐均值与 bootstrap 区间 |
| `data/processed/rq2_overall_effect.csv` | 主口径、稳健性与安慰剂汇总 |
| `data/processed/rq2_unnormalized_summary.csv` | 未归一化的每周计数对照 |
| `data/processed/rq2_scenario_members.csv` | 各情景纳入/排除成员审计 |
| `data/processed/rq2_placebo_windows.csv` | 假锚点前移 26 周的安慰剂窗口 |
| `data/processed/rq2_event_study_meta.json` | 输入哈希、口径与限制 |
| `figures/rq2_event_window.png` | 总体事件窗口图 |
| `figures/rq2_robustness.png` | 稳健性与安慰剂森林图 |

`rq3_release_inventory.csv` 的文件名带 `rq3_` 是历史命名；该清单及
`analysis.release_types.classify_release` 是共享输入。RQ2 只汇总总体效应，
RQ3 才估计三类的组间差异。

## 2. 缺陷规则可用性诊断

```powershell
python -m scripts.evaluate_defect_rule
```

输出 `data/processed/rq2_rule_diagnostic.json` 与 `.csv`。脚本在带标签的
378 条 issue 上比较 `is_bug_label` 与 `is_bug_keyword`，报告混淆矩阵、
precision/recall/F1 和 Cohen's κ。这里标签仅是仓库参照，**不是人工金标准**；
κ 也不是两名标注者之间的信度。标签覆盖只有 13.58%，未标注的 issue 仍由标题
关键词判定。

原 P2 的 GitLab Runner 结果、120 条标注和旧 Word 报告已从当前树移除，但仍留在 Git 历史中，不能作为 Flask 的人工验证结果。现阶段不得把规则诊断写成“人工标注 250 条”或
“人工复核通过”；若课程结题必须提供人工 κ，需要新增 Flask 双人独立标注、
分歧仲裁与可核对的标注文件后再补充。

## 3. 测试

```powershell
python -m pytest -q tests/test_rq2_event_study.py tests/test_rq2_defect_audit.py
```

确认 `git status --short` 无意外改动后，再运行全仓检查。
