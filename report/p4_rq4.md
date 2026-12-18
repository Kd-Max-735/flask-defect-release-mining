# RQ4 Issue 到修复提交关联

## 目标与范围

本阶段把 Flask 非 PR Issue 关联到有证据支持的上游修复提交。数据来自 2026-12-15 的 Issue、Timeline 和 Git 快照；被引用 PR 的最小合并元数据于 2026-12-18 补采。上游 Git 快照 HEAD 为 `49943b5a94413a530761350f04e896f76e8d620e`。

P2 正式缺陷分类尚未出现在现有 Issue 数据中，数据没有 `is_bug` 或 `kind` 字段，GitHub Issue `type` 字段也均为空。因此本次以全部非 PR Issue 作为探索性分母，不把结果解释为正式缺陷样本的关联率。程序提供 `--defects-file` 接口，供 P2 提供正式缺陷编号后重算。

## 方法

高可信关联仅接受 Timeline `closed` 事件提供且在上游 Git 对象库中存在的提交、已合并到 `pallets/flask` 且 PR 正文明确关闭目标 Issue 的 PR merge commit，或提交主题明确写出 `Fixes/Closes/Resolves #N` 的上游提交。所有 SHA 均要求为完整 40 位，并同时存在于导出的提交清单和 `git cat-file` 可验证的 Git 历史。

普通编号引用、没有明确关闭语句的已合并 PR、未合并 PR、跨仓库 PR、缺失 PR 详情和未能验证的 SHA 都保留在候选表中，但不计为高可信修复。Issue 有多个不同的高可信 SHA 时标为歧义，不做任意选择。当前仍打开的 Issue 和重新打开后没有新修复证据的 Issue 不保留旧提交作为最终关联。

## 结果

| 指标 | 结果 |
|---|---:|
| 探索性分母（非 PR Issue） | 2,782 |
| 高可信关联 | 376（13.5%） |
| 多候选 Issue | 690 |
| 其中不同高可信 SHA 歧义 | 20 |
| 无关联证据 | 115 |
| 只有未验证候选 | 3 |
| 重新打开且不选旧修复 | 63 |
| 缺少数据、无法确定 | 2,205 |
| 候选关系行数 | 3,746 |
| 未通过上游 SHA 验证的候选行 | 3,078 |

关联率分母是快照内全部 2,782 条非 PR Issue，不是缺陷数。结果是探索性 Issue 关联率，不能代替正式缺陷关联率。2,569 个 Issue 至少有一项不完整候选数据，该数字与最终状态有重叠，因为其中部分 Issue 另有可用的高可信修复。

候选证据类型按关系行数统计如下。

| 证据类型 | 行数 |
|---|---:|
| Timeline 关闭事件 | 2,620 |
| 明确关闭目标 Issue 的已合并 PR | 295 |
| 已合并但未证明关闭目标 Issue 的 PR | 205 |
| 未合并 PR | 295 |
| PR 详情缺失 | 142 |
| 提交主题明确关闭 Issue | 117 |
| 提交主题普通编号引用 | 69 |
| 指向外部 Werkzeug 仓库的关闭提交 | 3 |

Timeline 关闭事件的 2,620 行里有 71 个 SHA 通过上游验证，2,548 行没有有效 SHA，1 行 SHA 不在本地 Flask 历史中；另有 3 行明确来自 Werkzeug 仓库并按外部引用处理。全部证据中有 90 行格式完整的 SHA 未出现在本次 Flask 历史。PR 补采覆盖 843 个不同 PR 编号中的 724 个，119 个编号返回 GitHub 404，对应 142 条 Issue 与 PR 的候选关系。

## 可核实案例

- [Issue #224](https://github.com/pallets/flask/issues/224) 的 Timeline `closed` 事件记录提交 [`017117778ec477205eaba6acab951951808a60a5`](https://github.com/pallets/flask/commit/017117778ec477205eaba6acab951951808a60a5)。该 SHA 在本地上游历史中存在，因此被选为高可信关联。
- [Issue #289](https://github.com/pallets/flask/issues/289) 由已合并的 [PR #4658](https://github.com/pallets/flask/pull/4658) 明确关闭。PR 的 `merge_commit_sha` 为 [`12d3f4fdf0b91a1b367dcda0421dfcd0774b6dd2`](https://github.com/pallets/flask/commit/12d3f4fdf0b91a1b367dcda0421dfcd0774b6dd2)，并通过本地 Git 历史验证。
- [Issue #104](https://github.com/pallets/flask/issues/104) 有来自 [PR #1988](https://github.com/pallets/flask/pull/1988) 的交叉引用，但 PR 正文没有明确关闭语句。这条 PR 关系保留为低可信候选，不覆盖其提交主题关闭语句提供的高可信关联。

## 产物与局限

- `data/processed/rq4/issue_fix_candidates.csv` 保存候选证据及验证状态。
- `data/processed/rq4/issue_fix_links.csv` 每个非 PR Issue 一行，保存最终状态和选择依据。
- `data/processed/rq4/linkage_summary.json` 保存统计分母及汇总计数。

当前缺失的 PR 详情和关闭事件 SHA 使 2,205 个 Issue 不能确定最终关联。GitHub 404 的旧 PR 无法在本次快照中验证。P2 分类样本尚未提供，因此结果不能代表正式缺陷集合。下一阶段还需将已经验证的 `fix_sha` 映射到正式 Tag；本报告没有执行 Tag 映射、生存分析或影响因素模型。
