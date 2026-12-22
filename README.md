# 基于 Git 本地历史与 GitHub Issue 的 Flask 缺陷上报与版本发布时序规律研究

> Temporal Patterns of Defect Reporting and Release in Flask:
> Mining Local Git History and GitHub Issues

**课程**：开源软件基础 · 小组大作业 &nbsp;|&nbsp; **组员**：4 人 &nbsp;|&nbsp; **状态**：进行中（W0 脚手架）

---

## 1. 我们在研究什么

Flask 是一个维护了 15 年以上、模型成熟的中小型开源项目。我们想知道：**它的缺陷上报和版本发布在时间上到底是什么关系**——是"发布引出缺陷"，还是"缺陷节奏被维护者带宽支配"？

围绕这一主题，项目设置四个研究问题，四名成员各负责一个问题的分析、图表与报告章节，并通过共享数据口径和交叉复核保证结论可比较。

四个研究问题：

| 编号 | 研究问题 | 核心方法 | 主要产出 | 负责人 |
|---|---|---|---|---|
| **RQ1** | 缺陷上报率随时间如何演化？是否存在结构性拐点？ | 周/月粒度时间序列、变点检测（PELT）、上报行为漂移校正 | 时间序列图 + 拐点清单 | P1 |
| **RQ2** | 发布事件前后，缺陷上报量是否存在系统性变化？ | 事件研究（±8 周窗口）、活跃度归一化、安慰剂/稳健性检验 | 事件窗口图 + 总体效应表 | P2 |
| **RQ3** | patch、minor、major 三类发布对缺陷上报的影响是否不同？ | 按发布类型分层的事件研究、组间差异比较、置信区间估计 | 分组事件图 + 类型对比表 | P3 |
| **RQ4** | 一条缺陷从被上报到"进入某个正式版本"要多久？受什么因素影响？ | issue → 修复提交 → 首个包含它的 tag 映射；Kaplan–Meier / Cox | 生存曲线 + 影响因素表 | P4 |

RQ4 是本项目的方法论支点：只有把 **Git 本地历史**（tag、提交图）和 **GitHub Issue** 两边接起来，才能把"缺陷"和"发布"放进同一个时间轴。`git tag --contains` 是这个连接的技术核心。

## 2. 数据来源与口径

| 项 | 取值 |
|---|---|
| 上游仓库 | `pallets/flask`（GitHub） |
| Issue 数据 | GitHub REST API：`/issues`（含 PR，需过滤）、`/issues/{n}/timeline` |
| Git 数据 | 本地完整 clone；tag 列表、提交清单、提交可达集 |
| 发布时间口径 | 正式版本 tag（`x.y` / `x.y.z`，排除 `rc`/`dev`/`b`），取 **tag 创建时间** |
| 时区 | 全部归一化为 **UTC** |
| 快照 | 采集日期与 clone HEAD 写入 `data/raw/MANIFEST.json`；可公开的冻结副本写入仓库根 `MANIFEST.json` |

**可复现性约定**：`data/raw/` 不入库（体积大、且 GitHub 用户内容的再分发存在许可灰区），入库的是**采集脚本 + 派生小表**。任何人 `git clone` 后按第 5 节跑一遍，应得到相同的图。

## 3. 仓库结构

```
.
├── README.md                  # 本文件：研究问题、复现步骤、分工
├── docs/
│   ├── proposal.md            # 选题提案（给老师看的版本）
│   ├── methodology.md         # 数据口径、指标定义、分析方法
│   ├── data-dictionary.md     # 每张表的字段说明（改字段必须同步这里）
│   ├── threats-to-validity.md # 效度威胁与缓解措施
│   ├── contributions.md       # 分工与贡献记录
│   └── meetings/              # 每周会议记录
├── data/
│   ├── raw/                   # 采集原始数据（git-ignored，脚本可重建）
│   ├── interim/               # 中间结果（git-ignored）
│   └── processed/             # 派生小表（入库，供分析与复核）
├── scripts/                   # 数据管线：采集 → 关联 → 建表 → 校验
├── analysis/                  # 分析脚本（RQ1/RQ2/RQ3/RQ4），输出到 figures/
├── figures/                   # 报告用图（入库）
├── report/                    # 报告正文
└── .github/                   # Issue/PR 模板、CI、CODEOWNERS
```

## 4. 快速开始

需要 Python 3.10+ 与 Git。

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env        # 填入 GITHUB_TOKEN（只读 public_repo 即可）
```

在 GitHub → Settings → Developer settings → Personal access tokens 生成 classic token，勾选 `public_repo` 即可；不要提交 `.env`。

## 5. 复现流程

```bash
python scripts/run_all.py            # 全流程：采集 → Git 抽取 → 关联 → 建表 → 校验
python scripts/run_all.py --skip-collect   # 已有 raw 数据时只重建派生表和图
```

也可以逐段跑（Windows 无 `make` 时同样适用）：

```bash
python -m scripts.collect_issues      # Issue + PR 全量（约 90 次请求）
python -m scripts.collect_timeline    # 每条 issue 的 timeline（约 1–2 小时，可断点续采）
python -m scripts.collect_git         # clone + tag/commit 抽取
python -m scripts.link_issue_to_release  # 修复提交 → 首个包含它的发布版本
python -m scripts.build_dataset       # 归一化、缺陷识别、生成 processed 表
python -m scripts.validate            # 数据自检（--strict 用于结题）
python -m scripts.freeze_snapshot     # 校验 raw/processed 并写冻结清单 MANIFEST.json
python -m analysis.01_overview        # 生成 RQ1 图
python -m analysis.02_release_event_study
python -m analysis.03_release_type_compare
python -m analysis.04_lifecycle_survival
```

有 GNU Make 时可用 `make all` / `make collect` / `make analyze`。

**结题前必须做的复现测试**：换一个全新目录 `git clone` 本仓库 → 按上面跑一遍 → 图与提交在 `figures/` 里的版本一致。复现失败比结论平淡扣分更多。

## 6. 分工与里程碑

| 角色 | 负责研究问题 | 研究任务 | 主要交付物 |
|---|---|---|---|
| **P1 数据与时序演化** | **RQ1** | 数据工程基线（API、限流/缓存、Git 抽取、复现）、缺陷上报率时间序列与变点检测 | `scripts/`、`MANIFEST.json`、`analysis/01`、第 5.1 节 |
| **P2 缺陷识别与发布效应** | **RQ2** | 缺陷判定规则与人工标注（250 条 + Cohen's κ）、发布前后总体事件研究 | 判定规则、标注集、κ 报告、`analysis/02`、第 5.2 节 |
| **P3 发布类型异质性** | **RQ3** | patch / minor / major 分层、组间差异比较与稳健性检验 | `analysis/03`、分组对比表、第 5.3 节 |
| **P4 生命周期** | **RQ4** | issue→commit→tag 关联、生存分析与影响因素分析 | `analysis/04`、关联率报告、第 5.4 节 |
| **全员** | 共同支撑 | 维护数据口径与效度威胁清单；各写本人负责章节；一人统筹整合与答辩 slides（建议 P1） | 报告、slides |

| 周 | 里程碑 | 出口标准 |
|---|---|---|
| W1 | 全链路小样本跑通 | 2018 年后子集端到端出图；**关联率试算完成**（<30% 则改用 PR 合并路径为主） |
| W2 | 数据集 v1 冻结 | 全量 raw + `MANIFEST.json`；标注集与 κ；RQ1/RQ2/RQ3 初版 |
| W3 | 分析收尾 | RQ4 完成；四个研究问题统一复核；图定稿；`threats-to-validity.md` 完稿 |
| W4 | 整合与复现 | 报告定稿、slides、全新 clone 复现通过；留 3–4 天 buffer |

## 7. 协作约定

- **分支**：`feat/<模块>`、`data/<数据集>`、`fix/<问题>`、`docs/<章节>`；禁止直接推 `main`。
- **PR**：必须一名队友 approve 后自行合入（轮换合入人，不要固定一个人当 merger）。
- **提交信息**：`<type>(<scope>): <subject>`，type 取 `feat|fix|data|analysis|docs|chore|refactor`。
- **字段变更**：任何 processed 表字段改动，同一个 PR 内更新 `docs/data-dictionary.md`，否则 CI 会提醒。
- **数据纪律**：`data/raw/`、`.env` 永不入库；大文件先用 `data/interim/` 过渡。

## 8. 数据、许可与伦理

- **代码**：MIT（见 `LICENSE`）。
- **数据与报告**：CC BY 4.0。派生表可自由复用，请注明来源为本项目。
- 上游 Flask 代码为 BSD-3-Clause，本项目不复制其源码，仅使用提交元数据（SHA、时间、作者名、提交信息）。
- Issue 正文可能含用户邮箱、traceback 中的路径等个人信息。**入库的派生表不保留原文**，只保留长度、标签、时间等结构化指标。
- 不对个人贡献者做负面排名；分析中以"核心成员 / 外部贡献者"聚合呈现。

## 9. AI 使用声明

本项目在**脚手架生成、绘图样式、文档润色、代码 review** 环节使用了 AI 辅助，所有分析口径、缺陷判定规则与研究结论由组员讨论决定并对内容负责。报告中不使用 AI 生成的虚构数据或虚构文献。若课程另有 AI 使用规定，以课程要求为准并在提交时补充声明。

## 10. 从私有转为公开的检查清单

1. `.env`、`data/raw/`、`data/interim/` 未被跟踪：`git ls-files | findstr /i ".env data/raw"`（或 `grep`）。
2. 提交历史里没有出现过 token：`git log -p --all | grep -i "ghp_\|github_pat_"`，有则**吊销 token**后重写历史。
3. 报告与图表中不含个人隐私信息，无对个人贡献者的负面评价。
4. 上游仓库许可与 GitHub ToS 允许你的使用方式（本项目只做元数据分析）。
5. 助教已知仓库地址；若一直私有，需提前把助教加为 Read 权限协作者。
6. 公开后补上 topics（`msr`、`mining-software-repositories`、`empirical-study`、`flask`、`release-engineering`）。

## 11. 引用

见 `CITATION.cff`。

## 12. 已知限制

参见 [`docs/threats-to-validity.md`](docs/threats-to-validity.md)。摘要版：

1. Issue 上报行为在 2010–2015 与之后不同，早期数据只作背景。
2. 发布前有 feature freeze，发布后报告上升可能来自"升级才遇到"，需按活跃度归一。
3. issue ≠ 缺陷：label 不全，需规则 + 人工标注双重判定，报告 κ。
4. 正式发布仅约 50 个，统计功效有限，结论定位为**探索性**。
