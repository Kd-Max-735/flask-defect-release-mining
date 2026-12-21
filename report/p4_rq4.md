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

当前缺失的 PR 详情和关闭事件 SHA 使 2,205 个 Issue 不能确定最终关联。GitHub 404 的旧 PR 无法在本次快照中验证。P2 分类样本尚未提供，因此结果不能代表正式缺陷集合。本阶段已将已确认的 `fix_sha` 映射到正式 Tag，仍未执行最终生命周期建模、生存分析或影响因素模型。

## 修复提交到首次正式发布

程序使用 RQ4 快照中的完整 Flask Git 历史和 tag 清单。正式版本限定为 `x.y` 或 `x.y.z`，预发布标签排除。对每个已确认的修复 SHA，通过 `git rev-list <tag目标>` 计算提交可达集合。首次发布按 tag 的可信发布时间排序，不按版本号排序。Annotated tag 使用 UTC `tagger_date`；lightweight tag 使用 UTC 目标提交时间作为代理，该时间不能代表实际打标签或公开发布时间。

| 指标 | 结果 |
|---|---:|
| 探索性 Issue 总数 | 2,782 |
| 已确认修复提交 | 376 |
| 映射到正式发布 | 366（已确认修复提交的 97.3%） |
| 没有可达正式发布 | 10 |
| 时间早于修复或无效映射 | 0 |
| 多修复提交歧义，未尝试选择 | 20 |
| 因数据不足等原因未有确定修复 SHA | 2,406 |

`issue_release_mapping.csv` 保留每条非 PR Issue 的修复和发布状态；`release_candidates.csv` 记录 SHA 可达的正式 tag；`release_mapping_summary.json` 给出状态分布与覆盖率。样本结果可在汇总文件和 CSV 中按 Issue 编号追溯。本节覆盖率以 376 条已经确认的修复提交为分母，不代表全部 Issue 或正式缺陷的发布率。P2 正式缺陷编号尚未接入，因此本阶段结果仍是探索性范围。原始 SHA 无法通过可达性验证时，即使存在 cherry-pick 等价改动也不据此断言已经发布。

## RQ4 生命周期数据集

生命周期指标来自 `lifecycle.csv`，时间差按实际秒数换算为天。共同观察截止为 2026-12-15 13:27:15 UTC，即 Issue 快照完成时间；Git 快照完成于 13:27:55 UTC，Timeline 覆盖至 13:40:24 UTC。选择三类数据完整覆盖时间的最早值，不以最后一个发布样本反推截止时间。

| 指标 | 数量 |
|---|---:|
| 唯一非 PR Issue 输入 | 2,782 |
| P2 正式缺陷 | 尚未提供 |
| 唯一确认修复关联 | 376 |
| 截止前观察到正式发布 | 366 |
| 确认修复但右删失 | 10 |
| 因关联数据缺失排除 | 2,205 |
| 因歧义、未关联或未验证修复排除 | 201 |
| 重复 Issue | 0 |
| 负时间或其他异常时间 | 0 |

376 = 366 + 10；2,782 = 376 + 2,205 + 201。队列仅覆盖有唯一高可信修复提交关联的 Issue，不能推广到所有缺陷。10 条删失记录以共同截止时间计算持续时间。未生成生存模型或最终研究结论。

最新 `origin/main` 中虽然新增 P2 数据目录，但其来源是 GitLab Runner，和 Flask 研究对象不一致。本阶段未将其混入 Flask 关联数据。
