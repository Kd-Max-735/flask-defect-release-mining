# RQ2（P2 缺陷识别与发布效应）运行说明

环境：Python 3.11。在仓库根目录安装依赖：

```bash
python -m pip install -r requirements.txt
```

## 目录位置

- `analysis/rq2/defect_release_pipeline.py`：核心流水线类 `DefectReleasePipeline`。
- `scripts/`：RQ2 采集、抽样、合并、分析、报告和验证脚本。
- `data/rq2/raw/`：裁剪后的 GitLab 公开 API 缓存与 `provenance.json`；按仓库 CI 规则不放入顶层 `data/raw/`。
- `data/annotations/rq2/`：标注规范、样本、A/B 原始标注、分歧、仲裁与金标准。
- `data/processed/rq2/`：规则评分、发布事件、配对窗口、月度表与统计 JSON。
- `figures/rq2/`：4 张报告用图。
- `report/P2_缺陷识别与发布效应_RQ2报告.docx`：Word 报告。
- `tests/rq2/`：RQ2 单元测试。

## 复现步骤

以下命令均在仓库根目录执行；仓库已包含本次交付的缓存、标注与结果。

1. `python scripts/collect_data.py`（仅在需要刷新 GitLab 公开数据缓存时运行；离线复现可跳过）
2. `python scripts/build_annotation_sample.py`（重新抽样时运行；本次交付样本已包含在 `data/annotations/rq2/`）
3. 按 `data/annotations/rq2/guidelines.txt` 独立完成四份分段标注；本次交付已包含 `annotator_a_001_060.csv`、`annotator_a_061_120.csv`、`annotator_b_001_060.csv`、`annotator_b_061_120.csv`。
4. `python scripts/merge_annotations.py`，再按 `adjudication_pack.txt` 完成 `adjudication.csv`；本次交付已包含仲裁结果。注意：此命令会重置 `adjudication.csv`，重跑前请备份。
5. `python scripts/analyze.py`
6. `python scripts/make_report.py`
7. `python scripts/verify_outputs.py`

## 测试与检查

```bash
python -m unittest discover -s tests/rq2 -v
python scripts/verify_outputs.py
```

说明：`DefectReleasePipeline` 是核心流水线类名。采集不需要令牌；网络不可用时可直接使用随仓库提交的缓存复现分析。