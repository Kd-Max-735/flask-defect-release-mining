# data/

```
raw/        采集到的原始数据。git-ignored，由脚本重建。
interim/    中间结果。git-ignored。
processed/  派生小表。入库，供分析脚本与复核使用。
```

## 为什么 raw 不入库

1. **体积**：全量 issue JSON + upstream clone 数百 MB。
2. **许可**：GitHub 用户内容的再分发存在灰区，只做元数据分析更稳妥。
3. **可重建**：`python scripts/run_all.py` 能从上游重新采集。

代价是"同一份代码在不同时间采集会得到不同快照"，所以：

- 每次采集都写 `raw/MANIFEST.json`（时间、条数、上游 HEAD）；
- 报告中引用的数字必须注明快照时间；
- 结题时把 `MANIFEST.json` 的一小段贴进报告附录即可。

## processed 里放什么

只放**分析脚本真正读取的**小表：

- `issues.csv`、`issue_lifecycle.csv`、`issue_fix_release.csv`
- 各 RQ 的中间表（`rq1_monthly.csv` 等）
- `link_report.json`、`dataset_summary.json`

体积控制在 10 MB 以内；超过就说明放错了位置，应该去 `interim/`。

## 隐私

派生表不保留 issue 正文原文，只有长度、标签、时间等结构化字段。
如需引用某条 issue 的具体内容，在报告里直接给链接，不要复制到大表里。
