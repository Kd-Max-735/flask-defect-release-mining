# data/

```
raw/        采集到的原始数据。git-ignored，由脚本重建。
interim/    中间结果。git-ignored。
processed/  派生小表。入库，供分析脚本与复核使用。
```

## 为什么 raw 不入库

1. **体积**：全量 issue JSON + upstream clone 数百 MB。
2. **许可**：GitHub 用户内容的再分发存在灰区，只做元数据分析更稳妥。
3. **可重采但不能复原**：原始快照由 `python -m scripts.collect_issues` / `collect_git`（RQ4 用 `analysis.rq4.collect`）重新采集；`python scripts/run_all.py` 只离线重放冻结派生表，不联网。

代价是"同一份代码在不同时间采集会得到不同快照"，所以：

- 每次采集都写 `raw/MANIFEST.json`（时间、条数、上游 HEAD）；
- 报告中引用的数字必须注明快照时间；
- 结题时把 `MANIFEST.json` 的一小段贴进报告附录即可。

## 根目录 `MANIFEST.json`（公开冻结清单）

`raw/MANIFEST.json` 只描述本机那次采集；2026-12-27 已在本地重新采集并核验完整快照（`issues.jsonl`、`git_*`；RQ4 的完整 Issue/Timeline/PR/upstream 位于被忽略的 `tmp/rq4-snapshot-20261227/`），但不随 Git 分发。`python -m scripts.freeze_snapshot` 只对已跟踪的稳定交付物构建和校验仓库根清单：

- `snapshot_id`、`C_start` / `C_end` 与 `[C_start, C_end)` 覆盖契约；
- issue、PR、Git tag、commit 的数量与上游 HEAD；
- `data/processed/` 稳定派生表、`figures/` 图、`report/` 与 `docs/` 的 SHA-256 和行数；
- 明确标注 `scope.timeline`：P1 的冻结快照目前覆盖 issue 列表与 Git 元数据，
  timeline 由 RQ4 自己的数据流程负责，不在这里冒充完整。

清单不含 issue 正文、token 或 raw 文件本身；根清单只证明入库交付物之间的字节一致，不能替代原始采集复核。本地 raw 不参与当前清单；`--from-raw` 是需完整 raw 的显式旧接口，本次新快照已用其完整性检查与 `analysis.rq4.collect check` 独立核验。

## processed 里放什么

只放**分析脚本真正读取的**小表：

- `issues.csv`（共享分类主表）与 `dataset_summary.json`
- `rq1_monthly.csv`、`rq1_weekly.csv`、`rq1_changepoints.csv` 等 RQ1 表
- `rq2_event_windows.csv`、`rq2_release_metrics.csv`、`rq2_overall_effect.csv` 等 RQ2 总体事件研究表与 `rq2_rule_diagnostic.json`
- `rq3_release_windows.csv`、`rq3_release_type_summary.csv`、`rq3_type_contrasts.csv`、`rq3_type_robustness.csv` 等 RQ3 表
- `rq4/` 下的关联、发布映射、生命周期、生存/覆盖/因素/审计表
- P1 的冻结公开清单在仓库根 `MANIFEST.json`，不放在 `processed/`，避免与采集工作清单混淆

旧三问脚手架的 `issue_lifecycle.csv`、`issue_fix_release.csv`、`link_report.json` 已不再属于现行交付；原 P2 的 `data/rq2/`、`data/processed/rq2/` 与 `data/annotations/rq2/` 已从当前树和重写后的分支历史删除。其他协作者需重新克隆；远端旧对象缓存见 `SECURITY.md`。

体积控制在 10 MB 以内；超过就说明放错了位置，应该去 `interim/`。

## 隐私

派生表不保留 issue 正文原文，只有长度、标签、时间等结构化字段。
如需引用某条 issue 的具体内容，在报告里直接给链接，不要复制到大表里。
