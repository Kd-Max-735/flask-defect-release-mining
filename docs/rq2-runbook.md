# RQ2（Flask 缺陷识别与发布效应）运行说明

RQ2 的研究对象是 **`pallets/flask`**，统一输入为 `data/processed/issues.csv`（2026-12-27 冻结快照）与共享正式发布清单 `data/processed/rq3_release_inventory.csv`。旧项目缓存、旧标注和旧报告已清理，不能用于 Flask 结论。

## 1. 数据采集、筛选与样本流

```powershell
python -m scripts.collect_issues          # 新采集，写入 data/raw/issues.jsonl（不入库）
python -m scripts.build_dataset           # 生成结构化 issues.csv（不含正文）
python -m analysis.02_release_event_study # 重建 RQ2 样本流、窗口、指标与图
```

`rq2_data_flow.csv` 把筛选过程逐行展开并与 `rq2_event_study_meta.json` 的输入哈希互证：

- `/issues` 端点共 5,659 行，其中 2,875 行是 PR；仅 2,784 条 `kind == issue` 进入分母；
- 379 条 issue 至少有一个 GitHub 标签（13.61%）；规则最终选中 637 条（22.88%），其中 601 条（94.35%）来自无标签时的标题关键词回退；
- 共享正式发布 60 个；剔除 2015-01-01 前的 16 个后，44 个候选 release 全部通过窗口完整、覆盖完整和正基线校验；
- 44 个 release 中，41 个事件窗与别的 release 重叠，30 个局部基线周均低于 1，贪心非重叠子集保留 16 个。

## 2. 总体发布事件研究

主口径把 2015-01-01 起的全部 44 个正式发布等权汇总，不按类型拆分：

- 事件窗：锚点前 `-8…-1` 与后 `0…+7`，共 16 个 UTC 半开周桶；
- 基线：锚点前 `-26…-9` 的 18 个周桶周均规则缺陷数，显式剔除事件窗；
- 只计 `kind == issue` 且 `is_bug` 为真的记录；分析单位是 release，周不是独立观测；
- 每个 release 计算 `Pre/Post/Δ`，总体为 44 个 release 等权均值；
- 95% 区间为 release 级 percentile bootstrap（B=10,000，seed=20261216，PCG64），同一批重采样同时计算 Pre/Post/Δ。

输出：

| 文件 | 用途 |
|---|---|
| `data/processed/rq2_data_flow.csv` | 采集、缺陷规则与 release 入组计数审计 |
| `data/processed/rq2_definition_sensitivity.csv` | 五种缺陷识别定义下的同口径敏感性 |
| `data/processed/rq2_release_week_decomposition.csv` | 发布当周与其余发布后周对 Δ 的精确贡献分解 |
| `data/processed/rq2_event_windows.csv` | 44 release × 16 周 = 704 行共享窗口底表 |
| `data/processed/rq2_release_metrics.csv` | 每个 release 的 Pre/Post/Δ |
| `data/processed/rq2_weekly_profile.csv` | 周对齐 ratio 均值与 bootstrap 区间 |
| `data/processed/rq2_overall_effect.csv` | 主口径、稳健性与安慰剂汇总 |
| `data/processed/rq2_unnormalized_summary.csv` | 未归一化的每周计数对照 |
| `data/processed/rq2_scenario_members.csv` | 各情景纳入/排除成员审计 |
| `data/processed/rq2_placebo_windows.csv` | 假锚点前移 26 周的安慰剂窗口 |
| `data/processed/rq2_event_study_meta.json` | 输入哈希、口径、定义敏感性与限制 |
| `figures/rq2_event_window.png` | 总体事件窗口图 |
| `figures/rq2_robustness.png` | 稳健性与安慰剂森林图 |

## 3. 缺陷规则、定义敏感性与人工标注

机器规则与人工编码边界见 [`rq2-defect-codebook.md`](rq2-defect-codebook.md)。`is_bug` 是共享规则：有标签时用缺陷标签集合，无标签时退回标题关键词；它识别的是“规则缺陷 Issue”，不是人工确认的缺陷真值。

```powershell
python -m scripts.evaluate_defect_rule
```

`rq2_rule_diagnostic.json/.csv` 在有标签的 379 条子集上把仓库标签作为弱参照、标题关键词作为预测，报告混淆矩阵、precision/recall/F1 和 Cohen's κ。这里的 κ 仅描述两种仓库信号的一致性，**不是人工标注者间信度**。`rq2_definition_sensitivity.csv` 在相同窗口、发布清单和 bootstrap 设定下重算五种定义：共享规则、仅关键词、仅标签、并集、交集；正基线筛选随定义重算。主口径保持共享规则不变，不按区间结果挑选定义。

人工 κ 必须来自两名标注者对同一批 250 条冻结样本的独立判定、分歧仲裁与完整留档。工具与命令见 [`annotation-guide.md`](annotation-guide.md)。**当前仓库尚未完成真实双人人工标注，因此不得引用人工 κ，也不得把规则诊断改写成“人工标注 250 条”。**

## 4. 测试与验收

```powershell
python -m pytest -q tests/test_rq2_event_study.py tests/test_rq2_defect_audit.py tests/test_rq2_data_audit.py tests/test_defect_annotation.py
python -m scripts.validate --strict
```

确认 `git status --short` 无意外改动后，再运行全仓 `python scripts/run_all.py`。
