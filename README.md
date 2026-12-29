# 基于 Git 本地历史与 GitHub Issue 的 Flask 缺陷上报与版本发布时序规律研究

> Temporal Patterns of Defect Reporting and Release in Flask:
> Mining Local Git History and GitHub Issues

本项目包含 RQ1–RQ4 的数据分析代码、派生表、图表与可复现入口。

---

## 1. 研究问题

本项目以 `pallets/flask` 为对象，研究缺陷上报与版本发布的时间关系。现行口径包括四个研究问题：

| 编号 | 研究问题 | 方法 | 现行交付 |
|---|---|---|---|
| **RQ1** | 缺陷上报量随时间如何变化？是否有结构拐点？ | 月度计数、周粒度诊断、PELT 惩罚敏感性、2018 起窗口复核 | `analysis/01_overview.py`、`report/main.md` §5.1 |
| **RQ2** | 正式发布前后总体缺陷上报是否变化？ | 样本流审计、规则诊断与定义敏感性、release 级局部基线事件研究、发布当周分解、bootstrap/稳健性/安慰剂 | `analysis/02_release_event_study.py`、`docs/rq2-runbook.md`、`docs/rq2-defect-codebook.md` |
| **RQ3** | patch/minor/major 三类发布的发布前后变化是否不同？ | 同一窗口底表、三组 Pre/Post/Δ、分层 bootstrap、R1–R5 | `analysis/03_release_type_compare.py`、`report/main.md` §5.3 |
| **RQ4** | 缺陷从上报到进入首个正式版本要多久？受何影响？ | 修复证据核验、Git 可达性、KM/Cox、AST、覆盖率与案例 | `analysis/04_lifecycle_survival.py`、`report/p4_rq4.md` |

**口径说明**：GitLab Runner 的旧数据、120 条标注、Word 报告及其代码已从当前工作树和全部分支历史中移除（2026-12-27 重写历史并同步全部远端分支）；但 GitHub 侧旧提交缓存与 PR 引用是否已彻底清除，普通 Git 推送无法保证，需必要时联系 GitHub Support。旧材料不能用于任何 Flask 研究问题。现行 RQ2 使用 Flask 冻结数据；缺陷分类仍是共享 `is_bug` 规则，**没有完成 Flask 双人独立人工标注和人工 κ**，详见第 4 节。

## 2. 数据版本与口径

| 用途 | 版本/文件 | 说明 |
|---|---|---|
| RQ1、RQ2、RQ3 | `MANIFEST.json`：2026-12-27T07:46:47Z | 2,784 个 issue、2,875 个 PR，`issues.csv` 5,659 行、637 条规则缺陷；R1–RQ3 已在新快照上重算 |
| 共享发布清单 | `data/processed/rq3_release_inventory.csv` | 源自 2026-12-27 的 Git 标签快照：69 个原始标签 → 60 个正式发布；2015 起 44 个纳入 RQ2/RQ3（major 3 / minor 7 / patch 34）；类型由 `analysis/release_types.py` 共享判定 |
| RQ2/RQ3 周窗口 | `data/processed/rq2_event_windows.csv` | 44 release × 16 个 UTC 半开周桶；基线 `-26…-9` 共 18 桶，事件窗 `-8…+7`；`rq3_release_windows.csv` 与它的缺陷计数逐行一致 |
| RQ4 | 2026-12-27 的完整修复/Timeline 快照 + 同日规则缺陷表 | 观察截止取 2026-12-27T07:46:47Z；2,784 个非 PR Issue、2,784 条 Timeline 全覆盖；637 条规则缺陷中 64 条入组（61 发布、3 右删失），其余为证据不足/未确认修复，不能当删失 |

时间统一为 UTC；正式版本只取 `x.y` / `x.y.z` 标签，锚点为 `creator_date`（annotated 取 tagger 时间，lightweight 取目标提交时间）。完整定义见 `docs/methodology.md`、`docs/data-dictionary.md`。

### 缺陷判定

`is_bug` 是共享规则：有标签时用 `is_bug_label`（`bug`、`type: bug`、`defect`、`regression` 等），无标签时退回标题关键词。英文普通词按词边界匹配，`debug/debugger/debugging` 不会因含 `bug` 子串而命中；异常类名仍可命中。2026-12-26 修订后的规则诊断：

- 2,784 条 issue 中 379 条至少有一个标签（覆盖 13.61%），共识别出 637 条规则缺陷（22.9%）；
- 在有标签子集上，标签与标题关键词的 acc=0.7942、precision=0.2439、recall=0.5556、F1=0.3390、κ=0.2384；
- 这里标签只是仓库参照，**不是人工金标准**，该 κ 也不是标注者间信度；未标注 issue 没有人工复核。

详见 `docs/rq2-runbook.md`、`data/processed/rq2_rule_diagnostic.json`。所有“缺陷”结论都应理解为“规则识别出的缺陷 issue”，不能当作缺陷真值。

## 3. 目录与主要交付

```
.
├── README.md
├── MANIFEST.json                    # 公开冻结清单
├── docs/                            # 方法、字段、局限与 RQ2/RQ3/RQ4 说明
├── scripts/                         # 采集、建表、共享发布清单、RQ3 构建器、校验与 run_all
├── analysis/
│   ├── 01_overview.py               # RQ1 入口；依赖 tracked issues、共享发布清单与 MANIFEST
│   ├── 02_release_event_study.py    # RQ2 总体事件研究
│   ├── rq2_event_study.py           # RQ2 纯函数（窗口/指标/bootstrap/当周分解）
│   ├── rq2_data_audit.py            # RQ2 采集筛选与样本流入组审计
│   ├── rq2_defect_audit.py          # 规则 vs 标签诊断、五定义敏感性、κ 区间
│   ├── 03_release_type_compare.py   # RQ3 主图
│   ├── 03_rq3_type_robustness.py    # RQ3 稳健性图
│   ├── 04_lifecycle_survival.py     # RQ4 KM 入口
│   └── rq4/                         # RQ4 采集/关联/发布/生命周期/覆盖率/因素/审计
├── data/processed/                  # 当前 RQ1–RQ4 小表（入库）
├── figures/                         # RQ1–RQ4 报告用图（入库）
├── report/                          # 研究文档
└── tests/                           # 单元、集成与回归测试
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

`python scripts/run_all.py --list` 可看全部阶段；`--from rq2 --to rq3-type-contrasts` 可局部重跑。该入口**不会联网重新采集快照**；重新采集会产生新数据、需要单独重建与复核，不能保证得到相同哈希/数值。审计元数据的 `generated_at` 每次会更新，这是预期行为；这些易变元数据不进入根清单，根清单覆盖稳定的 CSV、图和文档。可先用 `python -m scripts.freeze_snapshot --check` 验证入库交付物。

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

RQ4 的**从原始快照全量重建**（关联、发布映射、Cox、AST、案例审计）需要独立 workdir 中的 issue/timeline/Git/PR 缓存。2026-12-27 已在本地重新采集完整快照（2,784 条 Issue、2,784 条 Timeline、843 个被引用 PR 详情、完整 Git 历史）并逐阶段重建全部分析；原始缓存位于被 Git 忽略的本地目录，不随仓库分发。外部复核者可按 `analysis/rq4/README.md` 采集新快照重跑；仓库内的离线入口只重算冻结派生表的统计。

### 测试与自检

```powershell
python -m pytest -q
python -m scripts.validate --strict
```

2026-12-27 实跑：全量测试通过；`ruff check scripts analysis tests` 通过；`scripts/run_all.py` 全链退出 0；严格自检 0 失败、0 警告。CI 运行 lint、编译、pytest、根清单校验、`run_all.py`、数值表回放差异检查与严格自检。当前测试数量以 `pytest --collect-only` 为准，不在文档中硬编码。

缺陷判定与人工标注的完整编码边界见 [`docs/rq2-defect-codebook.md`](docs/rq2-defect-codebook.md)，执行步骤见 [`docs/annotation-guide.md`](docs/annotation-guide.md)。工具支持把 250 条盲标样本锁定到冻结 Issue 集合、输出不含规则预测的双人标注表、生成分歧仲裁表，并用配对 percentile bootstrap 计算标注者间 Cohen's κ 区间及仲裁后共识相对规则的指标。工具不会生成人工标签；当前未完成真实双人独立标注，仍不得引用人工 κ。

## 5. 现行结果边界（简述，详见各报告节）

- **RQ1**：2015-01–2026-11 的 143 个完整月中，主口径 `is_bug` 在 `pen=5/10` 下候选变点为 2022-07，但 `pen=20` 未检出；2018 起窗口主口径为 2024-09，不能称稳健结构断点。
- **RQ2**：44 个正式发布等权，Pre=1.668146、Post=2.049345、Δ=+0.381199（95% release bootstrap CI [+0.019428, +0.706430]）；发布当周贡献 +0.336133，占正向增量 88.18%，剔除当周后 Δ=+0.051504，CI 跨 0；仅关键词、标签并集等替代缺陷定义的区间也跨 0，负向安慰剂 Δ=+0.115452，CI 跨 0。结论是规则与发布周依赖的探索性关联，不是“发布导致缺陷”。
- **RQ3**：三类 n=3/7/34；minor−patch 主对比 +0.733850（[+0.299911, +1.197694]），在 R3（排除低基线）和 R4（贪心非重叠）的 CI 跨 0；major 相关区间宽或不可估计。当前样本不足以可靠区分类型差异。
- **RQ4**：64/637 条规则缺陷入组（10.05%），KM 中位 97.3 天；520 条因关联证据缺失未入组。结果只适用于有可核对修复证据的子群，选择偏差显著；上报年份/修复规模未发现稳健影响。

这些限制是研究结论的边界，不是待删除的 TODO；报告中不得将其改写为因果结论。

## 6. 数据纪律与许可

- 禁止直接提交 `.env`、`data/raw/`、`data/interim/` 或原始 issue 正文；派生表只保留结构化字段。
- 旧的 GitLab Runner 原始缓存、标注及处理结果已从当前树和全部分支历史清理，并已重写、强推全部远端分支；远端旧对象缓存或 PR 引用如仍可访问，需交 GitHub Support 处理。其他协作者应重新克隆，不要继续使用旧克隆的历史。
- 安全与合规边界见 `SECURITY.md`；离线重放不需要 GitHub token，采集也应使用最小权限的只读凭据。
- 代码 MIT；派生数据与报告 CC BY 4.0；上游 Flask BSD-3-Clause；只使用公开元数据，不对个人贡献者做负面排名。

## 7. 已知限制

详见 `docs/threats-to-validity.md`。摘要：issue ≠ 缺陷且规则未经人工验证；发布窗口大量重叠（41/44）与低基线（30/44）；发布样本少且类型极不均衡；RQ4 关联覆盖率低且缺失非随机；GitHub 历史快照重采不能复原；标签/关键词稳定性和早期数据可比性有限。所有结论定位为**探索性描述**。
