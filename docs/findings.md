# RQ3 发现记录

> 当前阶段：D4 发布窗口诊断（2026-12-19）。这里只记录样本诊断提醒，尚未计算或报告发布类型效应。

- **样本提醒（D4）**：44 个纳入 release 中有 41 个（93.18%）至少与另一个 release 的 16 周事件窗口重叠，28 个（63.64%）的基线周均缺陷数 `<1`，按预定贪心规则保留的非重叠子集有 16 个（major 1 / minor 3 / patch 12）；这些诊断不删减主分析样本，D8 将据此按 R3/R4 做预设敏感性。

> 来源：`data/processed/rq3_release_diagnostics.csv` 与 `data/processed/rq3_release_diagnostics_meta.json`（生成入口：`python -m scripts.build_rq3_release_diagnostics`）。
