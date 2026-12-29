# Flask 缺陷人工标注执行说明

仓库标签与标题关键词都不是人工金标准。人工 κ 只能来自两名标注者对同一批 Issue 的独立二进制判定；工具可以生成盲标表、检查完整性并计算一致性和仲裁后指标，但不会伪造人工标签。完整判定边界见 [`rq2-defect-codebook.md`](rq2-defect-codebook.md)。

## 1. 生成 250 条盲标样本

用本地新采集的 `data/raw/issues.jsonl` 生成样本；原始正文不入库，输出放在被忽略的 `tmp/`。

```powershell
python -m scripts.defect_annotation prepare `
  --issues-jsonl data/raw/issues.jsonl `
  --eligible-csv data/processed/issues.csv `
  --output-dir tmp/rq2_annotation_250 `
  --size 250 --seed 20261227
```

`--eligible-csv` 会把抽样框锁定为 `data/processed/issues.csv` 的 2,784 条冻结 Issue，并直接采用该文件的 `is_bug` 作为规则预测；若 raw 缺少任一冻结 Issue，会直接报错而不是悄悄换样本。

输出：

- `key.csv`：样本编号、Issue 编号、标题、链接和规则预测，**不得交给标注者**；
- `annotator_a.csv`、`annotator_b.csv`：只有 `sample_id`、标题、正文、链接及空白 `label`、`reason`、`notes`。

## 2. 双人独立标注

1. 两名标注者各自阅读 `rq2-defect-codebook.md`，逐条只填 `label`（缺陷报告填 `1`，否则 `0`）和一句 `reason`。
2. 不互看录入表，不查 `key.csv`，不按 GitHub 现有标签、关闭状态或作者身份反推。
3. 保留原始记录，不事后删样本；建议 250 条分两批完成。

## 3. 一致性与仲裁

```powershell
python -m scripts.defect_annotation score `
  --a tmp/rq2_annotation_250/annotator_a.csv `
  --b tmp/rq2_annotation_250/annotator_b.csv `
  --key tmp/rq2_annotation_250/key.csv `
  --output tmp/rq2_annotation_250/score.json
```

`score` 输出：两人观测一致率、Cohen's κ、配对 percentile bootstrap 95% 区间（B=10,000，seed=20261227，PCG64）、分歧样本编号、双方缺失 `reason` 的编号，以及规则分别对两名标注者的参考指标。建议以 κ ≥ 0.61（较强一致）作为可接受门槛；区间和分歧清单必须一并保留，不能只摘 κ 点估计。

```powershell
python -m scripts.defect_annotation adjudicate `
  --a tmp/rq2_annotation_250/annotator_a.csv `
  --b tmp/rq2_annotation_250/annotator_b.csv `
  --key tmp/rq2_annotation_250/key.csv `
  --output tmp/rq2_annotation_250/adjudication.csv
```

`adjudication.csv` 不含规则预测和 GitHub 标签。一致样本预填 `consensus_label`，分歧样本留空，由第三名成员依据编码手册填写 `consensus_label`、`consensus_reason` 和 `arbitrator`；一致样本的共识标签不得改写。

第三人或协商仲裁完成后运行：

```powershell
python -m scripts.defect_annotation score `
  --a tmp/rq2_annotation_250/annotator_a.csv `
  --b tmp/rq2_annotation_250/annotator_b.csv `
  --key tmp/rq2_annotation_250/key.csv `
  --consensus tmp/rq2_annotation_250/adjudication.csv `
  --output tmp/rq2_annotation_250/final_score.json
```

最终结果同时保留**原始双人 κ**与**仲裁后共识相对规则的 precision/recall/F1**，两者不能混写。当前仓库未完成真实双人人工标注，因此不再引用任何人工 κ；在标注完成前，RQ2 只能表述为“规则识别出的缺陷 Issue”探索性分析。
