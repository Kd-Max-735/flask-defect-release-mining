# Flask 缺陷人工标注执行说明

仓库标签与标题关键词都不是人工金标准。若要报告人工 κ，必须由两名标注者独立完成并保留原始录入表。

## 生成盲标样本

用新采集的 `issues.jsonl`（不得放入 Git）在本地生成 250 条均匀随机样本，输出到被忽略的工作目录：

```powershell
python -m scripts.defect_annotation prepare --issues-jsonl D:/path/snapshot/issues.jsonl --output-dir tmp/annotation_sample_20261227 --size 250 --seed 20261227
```

输出中 `key.csv` 含规则预测与 Issue 编号，**不得交给标注者**。`annotator_a.csv` 和 `annotator_b.csv` 只有 `sample_id`、标题、正文、链接和空白的 `label`、`reason`、`notes`。

## 独立标注

- 标注者对每个样本只填 `label`：明显是缺陷报告／可复现错误填 `1`，功能请求、提问、文档改进等填 `0`；在 `reason` 写一句依据。
- 两名标注者不得互看录入表，不查 `key.csv`，不按 GitHub 现有标签或关闭状态反推。
- 建议将 250 条分两批完成，保留原始记录；不得在事后删样本。

## 计算一致性与规则指标

```powershell
python -m scripts.defect_annotation score --a tmp/annotation_sample_20261227/annotator_a.csv --b tmp/annotation_sample_20261227/annotator_b.csv --key tmp/annotation_sample_20261227/key.csv
```

`kappa` 才是标注者间一致性；`rule_vs_a`、`rule_vs_b` 是规则对单名标注的参考指标。对不一致样本先由第三人或协商仲裁，再另行保存仲裁表并报告仲裁后共识。工具不会生成标签，也不会把任何仓库标签当作人工标签。

当前仓库**没有完成人工标注**，所以仍不得引用人工 κ。
