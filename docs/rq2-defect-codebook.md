# RQ2 缺陷判定与人工标注编码手册

本手册同时规定 RQ1–RQ4 共享的**机器规则口径**和 RQ2 人工复核使用的**人工判定口径**。两者不可混写：机器规则用于冻结数据上的可重放计数；人工双人标注用于检验规则是否可信，不能反过来用规则预测替代人工标签。

## 1. 分析单位与标签定义

- 分析单位是一条非 PR Issue（`kind == issue`），而不是 PR、comment 或 commit。
- 人工标签为二分类：`1` 表示缺陷报告，`0` 表示非缺陷报告。每条必须填写一句 `reason`，不得留空。
- 判定只看 Issue 的标题和正文所陈述的事实，不看 GitHub 标签、作者身份、关闭状态、评论中的修复结果或机器规则预测。

### 1.1 判为 1（缺陷报告）

只要文本描述或明确暗示 Flask 的实际行为不符合文档、既有契约或合理预期，即判为 `1`，包括：

1. 可复现的异常、崩溃、traceback、错误返回值或数据损坏；
2. 功能结果错误、边界条件失败或已有行为退化（regression）；
3. 文档明确承诺的行为未实现，或同一输入在不同版本间意外改变；
4. 缺陷的重复报告；重复状态不影响“它本身是否是缺陷报告”。

### 1.2 判为 0（非缺陷报告）

以下情况判为 `0`：

1. 使用求助、安装配置疑问、代码阅读提问，且未指出 Flask 行为错误；
2. 新功能、增强建议、重构、清理、性能优化设想，且没有描述现有错误行为；
3. 文档笔误、示例改进、翻译或排版建议；
4. 发布流程、依赖升级、CI、仓库维护等非产品行为问题；
5. 标题含 `error`、`crash`、`bug` 等词，但正文实际上是在询问用法或提出功能请求；
6. 信息不足以判断存在错误行为，且作者没有给出可核对的错误描述。

### 1.3 边界规则

| 情形 | 标签 | 依据 |
|---|---:|---|
| “为什么会出现 ValueError？是不是我用错了？”且未声称 Flask 错误 | 0 | 属于使用求助，异常词不等于缺陷 |
| “Flask 2.x 应返回 A，却返回 B；最小复现如下” | 1 | 明确说明实际与预期不符 |
| “请增加对 X 的支持” | 0 | 功能请求 |
| “X 在旧版本可用，升级后抛异常” | 1 | 回归/异常行为 |
| “文档示例运行报错”但无法确认是示例错误还是用户环境问题 | 0 | 证据不足，不把可能性当事实 |
| 缺陷重复报告 | 1 | 内容仍描述了错误行为 |
| Issue 已关闭或无人回复 | 按文本判 | 关闭状态不是缺陷真值 |

## 2. 共享机器规则（冻结统计口径）

规则在 `scripts/build_dataset.py` 中实现，按以下顺序执行：

1. `is_bug_label`：GitHub 标签名小写后命中
   `bug`、`type: bug`、`defect`、`confirmed bug`、`bug report`、`bugfix`、`regression`；
2. `is_bug_keyword`：仅匹配标题，不匹配正文；覆盖 `error`、`crash`、`exception`、`traceback`、`fail`、`broken`、`wrong`、`bug`、`regression`、`doesn't work`、`does not work`、`not working`、`报错`、`错误` 及常见词尾/异常类名；
3. `is_bug`：**有任意标签时取 `is_bug_label`，没有标签时才退回 `is_bug_keyword`**。

英文普通词按词边界匹配，`debug/debugger` 不命中 `bug`；`TypeError`、`HTTPException`、`errorhandler`、`*_exception` 等语义明确的标识符保留命中。规则结果不能称为人工缺陷真值。

2026-12-27 冻结快照上的规则计数为：2,784 条 issue，379 条有至少一个标签（13.61%），规则选中 637 条（22.88%），其中 601 条来自无标签时的标题关键词回退。规则可用性诊断和有标签子集的弱参照 κ 由 `python -m scripts.evaluate_defect_rule` 生成；该 κ **不是**标注者间信度。

## 3. 人工双人标注流程

1. **固定抽样框**：仅从 `data/processed/issues.csv` 的冻结 Issue 集合按编号抽样，不使用之后新增的 Issue。
2. **随机抽样**：默认等概率抽取 250 条，随机种子 `20261227`。生成器为 Python `random.Random`，先按 Issue 编号排序再抽样，随后再次打乱样本顺序。
3. **盲法**：`annotator_a.csv` 与 `annotator_b.csv` 只含 `sample_id`、标题、正文、链接和空白录入列；`key.csv` 含规则预测，不得交给标注者。两名标注者不得互看录入表。
4. **独立判定**：两人分别逐条填写 `label`（0/1）与 `reason`，不得参考 `key.csv`、GitHub 标签或关闭状态。建议分两批完成，保留原始表，不得事后删改样本。
5. **一致性**：用 `score` 计算原始标注的观测一致率、Cohen's κ 及配对 percentile bootstrap 95% 区间。κ 的常规描述区间为 `<0` 差、`0–0.20` 轻微、`0.21–0.40` 一般、`0.41–0.60` 中等、`0.61–0.80` 较强、`0.81–1.00` 很强；这些只是描述标签，不作为机械显著性结论。建议将 κ ≥ 0.61 作为可接受的人工复核门槛，若低于门槛先修订编码手册再重标。
6. **分歧仲裁**：仅对两人不一致的样本，由第三名成员依据同一手册给出 `consensus_label`、`consensus_reason` 与 `arbitrator`。一致样本的共识标签不得改写。
7. **报告边界**：`score` 同时给出原始标注 κ 与仲裁后共识相对机器规则的 precision/recall/F1；两者必须分开报告。若没有真实完成双人标注，只能报告规则诊断，不得写成“人工 κ”。

## 4. 可复现命令

```powershell
# 需要本地重新采集的 data/raw/issues.jsonl，raw 不入库
python -m scripts.defect_annotation prepare `
  --issues-jsonl data/raw/issues.jsonl `
  --eligible-csv data/processed/issues.csv `
  --output-dir tmp/rq2_annotation_250 `
  --size 250 --seed 20261227

python -m scripts.defect_annotation score `
  --a tmp/rq2_annotation_250/annotator_a.csv `
  --b tmp/rq2_annotation_250/annotator_b.csv `
  --key tmp/rq2_annotation_250/key.csv `
  --output tmp/rq2_annotation_250/score.json

python -m scripts.defect_annotation adjudicate `
  --a tmp/rq2_annotation_250/annotator_a.csv `
  --b tmp/rq2_annotation_250/annotator_b.csv `
  --key tmp/rq2_annotation_250/key.csv `
  --output tmp/rq2_annotation_250/adjudication.csv

# 第三人填完 arbitration 后
python -m scripts.defect_annotation score `
  --a tmp/rq2_annotation_250/annotator_a.csv `
  --b tmp/rq2_annotation_250/annotator_b.csv `
  --key tmp/rq2_annotation_250/key.csv `
  --consensus tmp/rq2_annotation_250/adjudication.csv `
  --output tmp/rq2_annotation_250/final_score.json
```

原始标题与正文只保存在被忽略的 `tmp/`，不得提交到 Git。
