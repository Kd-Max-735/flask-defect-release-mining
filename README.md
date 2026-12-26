# 基于 Git 本地历史与 GitHub Issue 的 Flask 缺陷上报与版本发布时序规律研究

> Temporal Patterns of Defect Reporting and Release in Flask:
> Mining Local Git History and GitHub Issues

**课程**：开源软件基础 · 小组大作业 &nbsp;|&nbsp; **组员**：4 人  
**当前状态**：RQ1–RQ4 的分析代码、派生表、图表与可复现主链已补齐；**最终整合报告与答辩材料仍待完成**（主报告保留 RQ1/RQ3 正文，其余章节尚未整合）。

---

## 1. 研究问题

本项目以 `pallets/flask` 为对象，研究缺陷上报与版本发布的时间关系。现行口径是四个研究问题，四名成员分别负责一个：

| 编号 | 研究问题 | 方法 | 现行交付 |
|---|---|---|---|
| **RQ1** | 缺陷上报量随时间如何变化？是否有结构拐点？ | 月度计数、周粒度诊断、PELT 惩罚敏感性、2018 起窗口复核 | `analysis/01_overview.py`、`report/main.md` §5.1 |
| **RQ2** | 正式发布前后总体缺陷上报是否变化？ | release 级局部基线事件研究、bootstrap、稳健性、负向时间安慰剂 | `analysis/02_release_event_study.py`、`docs/rq2-runbook.md` |
| **RQ3** | patch/minor/major 三类发布的发布前后变化是否不同？ | 同一窗口底表、三组 Pre/Post/Δ、分层 bootstrap、R1–R5 | `analysis/03_release_type_compare.py`、`report/main.md` §5.3 |
| **RQ4** | 缺陷从上报到进入首个正式版本要多久？受何影响？ | 修复证据核验、Git 可达性、KM/Cox、AST、覆盖率与案例 | `analysis/04_lifecycle_survival.py`、`report/p4_rq4.md` |

**重要说明**：原 P2 的 GitLab Runner 数据、120 条标注、Word 报告及其代码已于 2026-12-26 移除。它们不是 Flask 的证据，不能用于任何 RQ。现行 RQ2 已改在 Flask 冻结数据上重建；缺陷分类仍是共享 `is_bug` 规则，**没有完成 Flask 双人独立人工标注和人工 κ**，详见第 4 节。

## 2. 数据版本与口径

| 用途 | 版本/文件 | 说明 |
|---|---|---|
| RQ1、RQ2、RQ3 | `MANIFEST.json`：2026-12-22T08:19:31Z | 2,783 个 issue、2,875 个 PR，`issues.csv` 5,658 行；RQ1/RQ2 直接读它，RQ3 主链已于 2026-12-26 在该快照重跑，数值与原 12-18 版一致 |
| 共享发布清单 | `data/processed/rq3_release_inventory.csv` | 69 个原始标签 → 60 个正式发布；2015 起 44 个纳入 RQ2/RQ3（major 3 / minor 7 / patch 34）；类型由 `analysis/release_types.py` 共享判定 |
| RQ2/RQ3 周窗口 | `data/processed/rq2_event_windows.csv` | 44 release × 16 个 UTC 半开周桶；基线 `-26…-9` 共 18 桶，事件窗 `-8…+7`；`rq3_release_windows.csv` 与它的缺陷计数逐行一致 |
| RQ4 | 2026-12-15 的修复/Timeline 快照 + 2026-12-22 的规则缺陷表 | 观察截止取 2026-12-15T13:27:15Z；698 条规则缺陷中 67 条入组（64 发布、3 右删失），其余为证据不足/未确认修复，不能当删失 |

时间统一为 UTC；正式版本只取 `x.y` / `x.y.z` 标签，锚点为 `creator_date`（annotated 取 tagger 时间，lightweight 取目标提交时间）。完整定义见 `docs/methodology.md`、`docs/data-dictionary.md`。

### 缺陷判定

`is_bug` 是共享规则：有标签时用 `is_bug_label`（`bug`、`type: bug`、`defect`、`regression` 等），无标签时退回标题关键词。2026-12-26 新增可复现的规则诊断：

- 2,783 条 issue 中 378 条至少有一个标签（覆盖 13.58%）；
- 在有标签子集上，标签与标题关键词的 acc=0.7831、precision=0.2444、recall=0.6111、F1=0.3492、κ=0.2467；
- 这里标签只是仓库参照，**不是人工金标准**，该 κ 也不是标注者间信度；未标注 issue 没有人工复核。

详见 `docs/rq2-runbook.md`、`data/processed/rq2_rule_diagnostic.json`。所有“缺陷”结论都应理解为“规则识别出的缺陷 issue”，不能当作缺陷真值。

## 3. 目录与主要交付

```
.
├── README.md
├── MANIFEST.json                    # 公开冻结清单（P1 快照）
├── docs/                            # 方法、字段、局限、贡献、RQ2/RQ3/RQ4 说明
├── scripts/                         # 采集、建表、共享发布清单、RQ3 构建器、校验与 run_all
├── analysis/
│   ├── 01_overview.py               # RQ1 入口；仅依赖 tracked issues + MANIFEST
│   ├── 02_release_event_study.py    # RQ2 总体事件研究
│   ├── rq2_event_study.py           # RQ2 纯函数（窗口/指标/bootstrap）
│   ├── rq2_defect_audit.py          # 规则 vs 标签诊断
│   ├── 03_release_type_compare.py   # RQ3 主图
│   ├── 03_rq3_type_robustness.py    # RQ3 稳健性图
│   ├── 04_lifecycle_survival.py     # RQ4 KM 入口
│   └── rq4/                         # RQ4 采集/关联/发布/生命周期/覆盖率/因素/审计
├── data/processed/                  # 当前 RQ1–RQ4 小表（入库）
├── figures/                         # RQ1–RQ4 报告用图（入库）
├── report/                          # 中间稿（待整合）与 RQ4 独立报告
└── tests/                           # 281 项单元/集成测试（2026-12-26 实跑通过）
```

旧 `issue_lifecycle.csv`、`issue_fix_release.csv`、`link_report.json` 与旧 `rq3_survival_*`/`rq3_cox_*` 不再是现行交付；现行 RQ4 表在 `data/processed/rq4/`。

## 4. 快速开始与复现

需要 Python 3.10+ 与 Git。建议在仓库根目录：

```powershell
python -m venv .venv
.venv\Scripts\activate                 # macOS/Linux: source .venv/bin/activate
python -m pip install -r requirements.txt
# 如需跑完整测试与 lint：
python -m pip install -r requirements-dev.txt
```

### 一键重放当前冻结主链（不需要网络）

```powershell
python scripts/run_all.py
```

它从**已入库**的冻结输入离线重放：

1. RQ2 规则诊断、RQ1 全部表图；
2. RQ2 总体事件研究及稳健性/安慰剂；
3. RQ3 共享窗口、诊断、指标、三组/对比、R1–R5、图；
4. RQ4 从已冻结 `lifecycle.csv` 重算 KM、覆盖率、证据分组、上报者身份；
5. 最后运行 `python -m scripts.validate --strict`。

`python scripts/run_all.py --list` 可看全部阶段；`--from rq2 --to rq3-type-contrasts` 可局部重跑。该入口**不会联网重新采集快照**；重新采集会产生新数据、需要单独重建与复核，不能保证得到相同哈希/数值。审计元数据的 `generated_at` 每次会更新，这是预期行为。

逐段入口：

```powershell
python -m scripts.evaluate_defect_rule      # RQ2 规则诊断
python -m analysis.01_overview              # RQ1
python -m analysis.02_release_event_study   # RQ2
# RQ3 完整顺序见 analysis/README.md（run_all 已包含）
python -m analysis.04_lifecycle_survival    # RQ4 KM（从冻结派生表离线）
python -m analysis.rq4.coverage
python -m analysis.rq4.evidence_survival
python -m analysis.rq4.reporter_groups
```

RQ4 的**从原始快照全量重建**（关联、发布映射、Cox、AST、案例审计）需要独立 workdir 中的 issue/timeline/Git/PR 缓存，不随 tracked 仓库分发；步骤见 `analysis/rq4/README.md`。仓库能离线重算的是已冻结的生存/覆盖/证据分组/上报者结果。

### 测试与自检

```powershell
python -m pytest -q
python -m scripts.validate --strict
```

2026-12-26 实跑：281 项测试通过；`ruff check scripts analysis tests` 通过；`scripts/run_all.py` 全链退出 0；严格自检 0 失败、0 警告。CI 同样运行 lint、编译、pytest、`run_all.py` 与严格自检。

## 5. 现行结果边界（简述，详见各报告节）

- **RQ1**：2015-01–2026-11 的 143 个完整月中，主口径 `is_bug` 在 `pen=5/10` 下候选变点为 2024-03，但 `pen=20` 未检出，不能称稳健结构断点；仅关键词口径的 2023-10 对起点窗口敏感。
- **RQ2**：44 个正式发布等权，Pre=1.378530、Post=1.746071、Δ=+0.367542（95% release bootstrap CI [+0.118797, +0.624011]）；剔除发布当周后 Δ=+0.151384，CI 跨 0；负向安慰剂（伪锚点前移 26 周）Δ=−0.067213，CI 跨 0。结论是探索性关联，不是“发布导致缺陷”。
- **RQ3**：三类 n=3/7/34；minor−patch 主对比 +0.427939（[+0.048297, +0.800316]），但在 R1、R2-13、R3、R4 的 CI 均跨 0；major 相关区间宽或不可估计。当前样本不足以可靠区分类型差异。
- **RQ4**：67/698 条规则缺陷入组（9.60%），KM 中位 106.1 天；577 条因关联证据缺失未入组。结果只适用于有可核对修复证据的子群，选择偏差显著；上报年份/修复规模未发现稳健影响。

这些限制是研究结论的边界，不是待删除的 TODO；报告中不得将其改写为因果结论。

## 6. 分工与贡献

现行实际分工见 `docs/contributions.md`：P1 负责 RQ1、数据冻结与复现工程；P2 负责 RQ2 总体事件研究与规则诊断；P3 负责 RQ3 发布类型异质性；P4 负责 RQ4 生命周期。每人贡献按已合入提交/PR 记录，不按旧提案的三问分工改写历史。

**未完成事项**：本仓库当前没有答辩 slides；`report/main.md` 仍是待整合中间稿（摘要/引言/相关工作/方法/数据概览/RQ2 章节/讨论/效度威胁/结论/AI 声明/参考文献等尚需补写，RQ4 尚未并入），本阶段按用户要求不完成最终整合报告。

## 7. 协作、数据纪律与许可

- 禁止直接提交 `.env`、`data/raw/`、`data/interim/` 或原始 issue 正文；派生表只保留结构化字段。
- 原 P2 的 `data/rq2/raw`、`data/processed/rq2`、`data/annotations/rq2` 已删除，避免错误项目内容继续入库或造成隐私/许可问题。
- 代码 MIT；派生数据与报告 CC BY 4.0；上游 Flask BSD-3-Clause；只使用公开元数据，不对个人贡献者做负面排名。
- 协作流程见 `docs/team-workflow.md`；旧的三问提案保留为历史文档，研究问题与交付以本 README、`docs/methodology.md` 与 `analysis/README.md` 为准。

## 8. 已知限制

详见 `docs/threats-to-validity.md`。摘要：issue ≠ 缺陷且规则未经人工验证；发布窗口大量重叠（41/44）与低基线（28/44）；发布样本少且类型极不均衡；RQ4 关联覆盖率低且缺失非随机；GitHub 历史快照重采不能复原；标签/关键词稳定性和早期数据可比性有限。所有结论定位为**探索性描述**。

## 9. 引用

见 `CITATION.cff`。
