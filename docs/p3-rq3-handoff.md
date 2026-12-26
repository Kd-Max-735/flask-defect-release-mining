# RQ3 发布类型异质性：D10 独立复现、交接清单与答辩要点

> **记录日期**：2026-12-25（D10，实际完成日期与计划一致，不回填日期）。
> **复现基线**：`main@6858a14284b87108ed34ebc3614b232f4c1a8fae`（2026-12-24 22:30:57 +0800）。
> **状态**：D10 R1 独立复现；D10 R2 的交接清单、答辩要点、贡献核对与未决问题见后续提交（本文件同一 PR）。
> **边界**：D10 只做验证、记录与交接；**不新增分析、不修改口径、不替换主结果、不改任何 RQ3 数值或主图**。
> **关联**：协议 v1.3 `docs/rq3-release-type-plan.md`、`docs/rq3-data-check.md`、`docs/findings.md`、`report/main.md` §5.3、D1 Issue #6（已关闭）。

> **后续状态（2026-12-26）**：本文保留为 D10 当日的真实复现与交接记录。其后 RQ3 主链已统一到 2026-12-22 的 `MANIFEST.json`/`issues.csv` 并在 `run_all.py` 重跑；全部 RQ3 数值 CSV 与图不变，审计元数据更新；旧 `rq2_event_windows.csv` 现由 RQ2 脚本生成并入库。因此下文 O2 的“全新 clone 无法取得旧输入”和 O6 的部分文档 TODO 已处理，旧 O1/O3 中关于临时 12-18 输入/P2 确认的表述以现行 README、methodology、data-dictionary 为准；P2 的 GitLab Runner 交付已全部删除。

## 0. 结论速览

- 在**全新临时 worktree + 全新 Python 虚拟环境**中恢复 2026-12-18 的同一冻结输入后，重跑 P3 的 **174 个测试全部通过**，**14 个 RQ3 入口命令全部 exit 0**。
- 与 `HEAD` 入库版本对比：**15 张 RQ3 核心/分轮 CSV 全部逐字节一致**；**3 张 RQ3 图全部逐字节一致且像素一致**；`docs/rq3-release-kind-diff.md` 再生结果也逐字节一致。共 31 个在库 RQ3 跟踪产物中 19 个字节级一致。
- 其余 **12 个 `*_meta.json`** 只在 `generated_at`、输入/子 meta 的哈希与字节数、D3→HEAD 源文件行尾哈希、以及 R2 的输入快照血缘上不同；**没有任何点估计、区间、n、样本量或数值字段变化**。元数据差异的逐项原因见 §1.5。
- 复现中确认并记录了两项**不影响数值、但必须在交接中说清**的事实：① `main` 当前 `data/processed/issues.csv` 已被 P1 的 2026-12-22 快照覆盖，RQ3 主链使用的是 2026-12-18 的旧快照；② D8 R2 原始执行时读到了较新的 `issues.csv`，本次用 RQ3 主快照重跑 R2 的 CSV 仍逐字节一致（两快照仅差 1 条非缺陷 issue）。这两项列入 §1.5 与 §2.5 的遗留风险，交给 P1/P2 定稿时处理，不在 D10 悄悄改口径或改结果。

---

## 1. D10 R1｜干净环境独立复现

### 1.1 环境与起点

| 项 | 实际值 |
|---|---|
| 宿主 | Microsoft Windows 11 企业版 10.0.26200（64-bit） |
| 仓库基线 | `main@6858a14284b87108ed34ebc3614b232f4c1a8fae`，起始跟踪工作区干净 |
| 干净目录 | 由 `git worktree add --detach tmp/p3-clean-repro HEAD` 新建的临时 worktree，无任何未跟踪 raw/processed 输入；目录仅本地使用、未入库 |
| Python | 全新 venv，Python 3.11.4 |
| 主包版本 | pandas 2.2.3、numpy 2.2.5、matplotlib 3.10.3、scipy 1.17.1、pytest 8.3.4、ruff 0.17.8、requests 2.34.2（与工作区现有版本一致；干净 venv 只装 RQ3 测试/入口所需的这一子集） |
| 源码 | 复现使用 `HEAD` 的 P3 脚本与测试，未改任何跟踪文件；输入恢复用的临时脚本未提交 |

### 1.2 放入同一冻结输入

`data/raw/` 不入库，全新 worktree 中不存在；本次从 P3 本地保留的 2026-12-18 快照复制下列文件。复制后逐一核对 SHA-256：

| 文件 | 字节数 | SHA-256 | 用途 |
|---|---:|---|---|
| `data/raw/issues.jsonl` | 27,372,655 | `48e4d87ac8ec2f086468f8c2f1c16caf06cb4497b9e3afc776f75446859fe504` | 恢复 `issues.csv` 的原始输入（2,784 issue + 2,875 PR） |
| `data/raw/MANIFEST.json` | 682 | `4c4983b638cd4ac6ceca4eed4de732ba1783518e0b45e652660ee1c5a21150b5` | 覆盖区间 `C_start/C_end`（不是根目录的 P1 新 `MANIFEST.json`） |
| `data/raw/git_tags.csv` | 9,337 | `6a0a41ce501b10f78191354f90181a4abcbe4aaf65b8d356dd350591a70da7ff` | D2 发布清单输入（69 个原始 tag） |
| `data/raw/git_meta.json` | 250 | `d0fc0d1a351095aab6a9ac82de5e9b3037253da24e105ad09c7c14a8334e3205` | D2 清单的 Git 元数据 |
| `data/raw/git_commits.csv` | 1,284,798 | `8a32e431c3428479d0c155256be3ffded908ecbfa0bb8b090b1f48bd549f9554` | 随冻结快照复制（RQ3 入口未直接读取） |
| `data/processed/rq2_event_windows.csv` | 38,100 | `d56a940ae017c5d91ac5fb38568858cbd4a457c3374d09d4f69fea1b0dc01209` | P2 旧 `analysis/02` 输出的 44 release × 16 周窗口表 |
| RQ3 版 `data/processed/issues.csv` | 880,266 | `3413dc00657a19e885b60871e35fa03ccde5788600362bcb0bf2f8a0bf870944` | D3–D7 主链输入；5,659 条数据行，`is_bug` issue 698 条 |

**恢复原始 `issues.csv` 的可复核方法**：`main` 当前跟踪的 `data/processed/issues.csv` 已被 P1 于 2026-12-22 换成新快照（`099b3b66…`，5,658 条，874,447 bytes），不是 RQ3 主链输入。本复现在干净 worktree 里取 **D3 当时版本**的 `build_dataset.py`（commit `501d630`）从旧的 `data/raw/issues.jsonl` 重建：

```powershell
git show 501d630:scripts/build_dataset.py > scripts/_repro_old_build_dataset.py   # 临时辅助，不入提交
python -m scripts._repro_old_build_dataset --quiet
# 产物校验：880,266 bytes；SHA-256 3413dc00657a19e885b60871e35fa03ccde5788600362bcb0bf2f8a0bf870944
```

该旧版在 Windows 上写出的 CRLF 属于原输入字节；D3 当时的源文件 SHA-256 为 `82a26398…`（CRLF 版），`HEAD` 的 `scripts/build_dataset.py` 为 `c3452c1d…`（`44eaad7` 只统一了写 CSV 的换行符，`is_bug` 规则语义未变）。不要对恢复后的 `issues.csv` 做行尾归一化，否则字节哈希会变。

> 注意：`data/raw/` 全部不入库；`data/processed/issues.csv` 与 `data/processed/rq2_event_windows.csv` 也未入库（本地另有 `.git/info/exclude` 约定）。因此**任何全新 clone 都必须从 P3 本地/交接介质取得同哈希副本**，或由 P1 正式冻结快照替代并按协议重跑；不能直接从 GitHub 取到这些输入。

### 1.3 重跑测试与入口

在干净 worktree 的 `.venv` 中执行（均 exit 0）：

```powershell
python -m pytest -q tests/test_release_types.py tests/test_release_inventory.py tests/test_release_kind_diff.py `
  tests/test_release_windows.py tests/test_release_window_validation.py tests/test_build_rq3_release_windows.py `
  tests/test_rq3_diagnostics.py tests/test_rq3_release_metrics.py tests/test_rq3_release_bootstrap.py `
  tests/test_rq3_release_level_metrics_build.py tests/test_rq3_release_type_summary_build.py `
  tests/test_rq3_type_contrasts_build.py tests/test_rq3_type_profiles.py tests/test_rq3_type_robustness.py `
  tests/test_rq3_type_robustness_build.py
# 结果：174 passed in 5.46s

ruff check scripts analysis
# 结果：All checks passed!

python -m scripts.validate
# 结果：exit 0；失败 0 项，警告 2 项（clean worktree 无 RQ4 的 issue_fix_release.csv 与 link_report.json，非 RQ3 范围）
```

随后按 `analysis/README.md` 的 RQ3 完整顺序（14 个入口，全部 exit 0，合计约 11.4 秒）：

```powershell
python -m scripts.build_rq3_release_inventory
python -m scripts.build_rq3_release_kind_diff
python -m scripts.build_rq3_release_windows
python -m scripts.build_rq3_release_diagnostics
python -m scripts.build_rq3_release_level_metrics
python -m scripts.build_rq3_release_type_summary
python -m scripts.build_rq3_type_contrasts
python -m analysis.03_release_type_compare
python -m scripts.build_rq3_robustness_median
python -m scripts.build_rq3_robustness_baseline
python -m scripts.build_rq3_robustness_subsets
python -m scripts.build_rq3_robustness_legacy
python -m scripts.build_rq3_type_robustness
python -m analysis.03_rq3_type_robustness
```

复现结束后 `git status --short` 只出现：恢复的旧输入 `data/processed/issues.csv`（相对 `HEAD` 的新快照）、重建 `issues.csv` 时顺带重建的 `data/processed/dataset_summary.json`、12 个 `*_meta.json`、临时恢复脚本；**没有任何核心 CSV、图或文档被改动**（`docs/rq3-release-kind-diff.md` 再生后也逐字节一致）。

### 1.4 核心表、图与文档逐项对比

下表为 `HEAD` 入库文件与干净 worktree 重跑文件的 SHA-256；15/15 完全一致：

| 核心/分轮表 | 数据行 | SHA-256（两边相同） |
|---|---:|---|
| `data/processed/rq3_release_inventory.csv` | 60 | `89bb0c74de17ba003aa718dcdb3c95de3abb5a0ce74f64131cc00da3f22860a7` |
| `data/processed/rq3_release_windows.csv` | 704 | `a829909986b423b0c3e1013c79a12aaba68e807911cdd04ce918eea275c3f068` |
| `data/processed/rq3_release_diagnostics.csv` | 44 | `a9999aae8d028fdc40023f4e03365eea090ddab6ee82b5ac5729fdef2036b922` |
| `data/processed/rq3_release_level_metrics.csv` | 44 | `4dea2eac5a0e99606389cb9f3d3a3772aa166bec09e06186095f34a107b04e38` |
| `data/processed/rq3_release_type_summary.csv` | 3 | `5b8c6383fc42d124fb47c440c6531bfd218656e95603144e22b1c6e316dc2b25` |
| `data/processed/rq3_type_contrasts.csv` | 3 | `e654d7709e69a19474964a0b3c041a4685fc8916bf83f6ab1785a13f8381db7e` |
| `data/processed/rq3_release_type_profiles.csv` | 48 | `187a249c92f08dea4022fed94b17a24526d9b30066c667f1ec6b51f2e854003c` |
| `data/processed/rq3_type_robustness.csv` | 42 | `cb270a9bb64082c0176db4dd23f5b02972bec0c9696982bfb22bffe7ca105a8a` |
| `data/processed/rq3_type_robustness_r1_median.csv` | 6 | `f649a70d5c02c9259a7221313cf34ec6b1ef146bc177044db0d49579a86b0dbb` |
| `data/processed/rq3_type_robustness_r2_baseline.csv` | 12 | `ca662a67d6189420b4ddff4a608ffc5e72380a4442b4e9166a17c714b0ac783b` |
| `data/processed/rq3_type_robustness_r2_releases.csv` | 88 | `f20f3ef5d1ca62dd555f5d5c662e9eb62d252666498610d0de02d153b50461dc` |
| `data/processed/rq3_type_robustness_r3_r4_subsets.csv` | 12 | `1d1b8dacb8fbc95b03999fa8d75ab1c993958f824414a0e39818599987ff0285` |
| `data/processed/rq3_type_robustness_r5_legacy.csv` | 6 | `df913af5331fc88db285afeaeb13fae3f0aca5fe60a249ff959de9550d46fc3d` |
| `data/processed/rq3_type_robustness_r5_reclassified.csv` | 2 | `8bd6cc85fbd5bbbc76aa92e98c92b6c4b93d4a01b1f66143d2ed75cc3afdaeff` |
| `data/processed/rq3_type_robustness_subset_members.csv` | 88 | `05bcc9ffbb6f015ae5668467b2f27e84f19fdbbbbc510ec59b60e3e16fe99827` |

主图与再生文档（字节与像素均一致）：

| 文件 | 字节数 | SHA-256（两边相同） |
|---|---:|---|
| `figures/rq3_release_type_profiles.png` | 528,356 | `1e962b892bd61714e63d6acb7beae8d0fdd2833a08a84129189a0a72145ca6bb` |
| `figures/rq3_type_contrasts.png` | 271,485 | `08e39b783368464d36cde6ce91680c61a0aae13339b9b73eb38d77090236eaf5` |
| `figures/rq3_type_robustness.png` | 817,950 | `251c57a9db99fd246d56d5540bab27b56782780b52dfe5e1132a5de1dfb08486` |
| `docs/rq3-release-kind-diff.md` | 11,696 | `a986341d7a34226d98c8123ec804de63eddd11a6021dcc1aba537337dbcb18a1` |

逐值/逐像素核对：15 张 CSV 的 SHA-256 与行数全部相同（故无需再做浮点容差比较）；三张 PNG 同时通过原始字节与 RGBA 像素数组相等检查；再生 `docs/rq3-release-kind-diff.md` 也完全一致。

### 1.5 差异与原因（只有元数据，无数值差异）

31 个 RQ3 在库跟踪产物中，19 个字节一致、12 个 `*_meta.json` 字节不同。用递归 JSON 对比逐字段检查，12 个 meta 的差异仅有以下五类：

1. **`generated_at`**：12 个 meta 都因本次重跑时间（2026-12-25T04:15Z 左右）而变。
2. **`is_bug_rule.source_sha256`**（`rq3_release_windows_meta`、`rq3_release_level_metrics_meta`）：`82a26398…` → `c3452c1d…`。前者是 D3 当时 CRLF 版 `scripts/build_dataset.py`（`501d630`）的字节哈希，后者是 `HEAD` 的 LF 版；`44eaad7` 只改写出换行（及无关格式），规则语义与 `is_bug` 完全一致。
3. **父 meta 记录的输入/子 meta 的 `sha256`、`bytes` 链式变化**：子 meta 重跑后带新 `generated_at`（及部分平台行尾），父 meta 如实记录新哈希；涉及 `release_windows_meta`、`release_level_metrics_meta`、`release_diagnostics_meta` 以及 `rq3_type_robustness_meta` 的 `part_R1_meta`/`part_R2_meta`/`part_R3_R4_meta`/`part_R5_meta` 条目。没有数值字段随这些哈希改变。
4. **R2 的输入快照血缘**（`rq3_type_robustness_r2_baseline_meta.inputs.issues`）：入库版记录 `099b3b66…` / 5,658 行 / 874,447 bytes（P1 的 2026-12-22 新快照），本次干净复现记录 `3413dc00…` / 5,659 行 / 880,266 bytes（RQ3 的 2026-12-18 原快照）。这是原 D8 R2 执行时 `data/processed/issues.csv` 已被 P1 更新留下的真实血缘差异。**两快照唯一差别是旧快照多 1 条非缺陷 issue（#6199，`is_bug=False`，2026-12-17）；698 个 `is_bug` issue 集合与其余 5,658 行完全一致。** 用旧快照重跑 D8 R2 得到的 `rq3_type_robustness_r2_baseline.csv` 与 `_r2_releases.csv` 均与入库版逐字节一致（见 §1.4），因此其数值/结论不受影响；但交接/正文如再描述“D8 全部沿用同一快照”时应注明此点，或由 P1 在定稿时处理措辞。
5. **行尾归一化的元数据哈希假差异**：Git 的 `eol=lf` 会把入库 meta 归一为 LF。已核对 `rq3_type_robustness_meta.json` 在 `HEAD` 记录的 `part_R1_meta` 是 `bytes=12,237 / sha=01e7edd6…`，而实际入库的 R1 meta 是 LF 版 `11,967 bytes / 1b2b75ed…`；把后者转回 CRLF 恰好得到前者（`01e7edd6…` / 12,237），确认只是行尾差异而非数据损坏。若以后自动校验 meta 哈希，应先统一行尾；核心 CSV 与图不受影响。

**复现判定**：核心数值表、主图、发布类型差异文档 **可复跑且完全一致**；元数据的可复现性受 `generated_at`、工作树行尾与输入快照血缘影响，已逐项解释并保留为遗留风险，未修改任何 D3–D9 入库结果。

---

## 2. D10 R2｜交接清单、答辩要点、贡献核对与未决问题

> **状态**：D10 R2 完成（2026-12-25）。只做验证、核对与交接，不新增分析、不改数值。本节与 §1 同属 D10，两个逻辑提交分别对应 R1 与 R2。

### 2.1 交付物索引（P1 整合用）

| 层 | 交付物 | 位置 / 说明 |
|---|---|---|
| 协议 | RQ3 分析协议 v1.3（口径、估计量、bootstrap、R1–R5、修订记录） | `docs/rq3-release-type-plan.md` |
| 数据核验 | 输入快照/哈希、纳入排除、与 RQ2 总体数对账 | `docs/rq3-data-check.md`、`data/processed/rq3_release_windows_meta.json` |
| 分类对账 | 共享分类器与旧 `release_kind` 的逐 tag 差异 | `docs/rq3-release-kind-diff.md`（可由 `build_rq3_release_kind_diff` 再生） |
| 代码（纯函数） | 正式标签/类型、窗口契约与校验、诊断、指标、bootstrap、稳健性 | `analysis/release_types.py`、`analysis/release_windows.py`、`analysis/rq3_diagnostics.py`、`analysis/rq3_release_metrics.py`、`analysis/rq3_release_bootstrap.py`、`analysis/rq3_type_robustness.py` |
| 代码（入口） | 清单、窗口、诊断、指标/汇总、对比、稳健性、两张主图 | `scripts/build_rq3_*.py`、`scripts/rq3_robustness_io.py`、`analysis/03_release_type_compare.py`、`analysis/03_rq3_type_robustness.py`；完整命令见 `analysis/README.md` 的 RQ3 节 |
| 测试 | 发布类型/窗口/诊断/指标/bootstrap/汇总/稳健性等 15 个 P3 测试文件 + 手算金样 fixture | `tests/test_release*.py`、`tests/test_build_rq3_release_windows.py`、`tests/test_rq3_*.py`、`tests/fixtures/rq3_release_metrics_golden.json` |
| 核心/分轮表 | 15 张 RQ3 CSV（清单、窗口、诊断、release 指标、三组汇总、对比、周曲线、42 行稳健性长表及分轮表） | `data/processed/rq3_*.csv`；行数与 SHA-256 见 §1.4 |
| 图 | 分组周曲线（含 95% CI）、两两 Δ 森林图、R1–R5 方向对照图 | `figures/rq3_release_type_profiles.png`、`figures/rq3_type_contrasts.png`、`figures/rq3_type_robustness.png` |
| 报告 | RQ3 节：问题、口径、样本、主结果（表 RQ3-1..4）、图 RQ3-1..3、稳健性、限制 | `report/main.md` §5.3；图表清单见该文附录 B |
| 方法与规范 | RQ3 方法、字段字典、效度威胁 | `docs/methodology.md` RQ3 节、`docs/data-dictionary.md` 的 `rq3_*` 字段、`docs/threats-to-validity.md` 第 6 节 |
| 发现记录 | D4 样本提醒、D6 描述性 v0、D7 主结果与区间、D8 稳健性、D9 报告同步、D10 复现与交接 | `docs/findings.md` |
| 独立复现 | 命令、冻结输入、哈希/逐值/逐像素结果、差异与风险 | 本文件 §1 |
| 答辩 | 一页答辩要点与常见追问 | 本文件 §2.2 |

### 2.2 一页答辩要点（可直接照着讲）

**① 研究问题与边界（20 秒）。** RQ3 问：在统一的正式发布事件窗口和归一化口径下，**patch、minor、major 三类发布前后，经 `is_bug` 规则识别出的缺陷 issue 上报变化是否不同**；主对比是两两类型的 **Δ 均值差**，不是重复估计 RQ2 的总体发布前后效应，也不是发布“造成”缺陷的因果效应。因变量只是 issue 上报量，不是潜在缺陷总数；全部结论为**探索性描述**，不计算 p 值、不说“显著/导致”。

**② 数据与口径（30 秒）。** 使用 P3 按用户指示于 **2026-12-18** 用共享采集/派生脚本本地重建并冻结的 `pallets/flask` 快照：2,784 个 issue + 2,875 个 PR，共 5,659 行，`is_bug` issue 698 条，采集完成于 2026-12-18T10:48:48Z，上游 Git HEAD `49943b5a…`；**不是 P1/P2 正式交付**，`is_bug` 沿用仓库既有“标签优先、关键词兜底”规则（未获 P2 确认），也不同于 RQ1 的 2026-12-22 快照。正式标签正则 `^\d+(?:\.\d+){1,2}$`，锚点为 tag 的 `creator_date` UTC，两段式 `x.y` 补 `.0` 后判类型：`y=0,z=0`→major；`z=0,y>0`→minor；`z>0`→patch。每个 release 以锚点定 UTC 半开周桶，主窗口 `-8…+7` 共 **16 桶**，基线 `-26…-9` 共 **18 桶**；`baseline_weekly_bugs = 基线缺陷数/18`，`ratio = 周缺陷数 / baseline_weekly_bugs`；只计 `kind == issue` 且 `is_bug` 为真的记录。

**③ 样本流程（15 秒）。** 69 个原始 tag → 60 个正式发布；16 个早于 2015-01-01 仅背景；2015 起 **44 个候选全部通过窗口完整、数据覆盖、基线 >0、与 RQ2 独立对账**并纳入（排除 0 个）：**major 3 / minor 7 / patch 34**；窗口底表 **44 × 16 = 704 行**；与独立重算总体缺陷数 `869 = 869`、704 个 `(tag, week_offset)` 全部一致。

**④ 估计量与区间（20 秒）。** 每个 release：`Pre_r` = `-8…-1` 的 8 桶 `ratio` 均值，`Post_r` = `0…+7` 的 8 桶均值，`Δ_r = Post_r − Pre_r`；组内对 release **等权**取均值；主对比为 `Δ` 的两两均值差（前者减后者）。按发布类型**分层**的 release 级非参数 bootstrap：类型内有放回重采样 release 的完整 `(Pre, Post, Δ)` 三元组，**B=10,000、seed=20261216（PCG64）、2.5%/97.5% 百分位 95% CI**；两两对比与组内区间用同一套重采样；分析单位是 release，不以周为独立样本，不做普通 t 检验，不因某周突出改窗口。

**⑤ 主结果（30 秒，数值为 6 位展示值，完整精度见 CSV）。**

| 类型 | n（release） | Pre [95% CI] | Post [95% CI] | Δ [95% CI] |
|---|---:|---:|---:|---:|
| major | 3 | 1.312867 [1.031508, 1.558172] | 2.622090 [0.519391, 4.721223] | 1.309223 [−1.038781, 3.372302] |
| minor | 7 | 0.928263 [0.467467, 1.456936] | 1.581777 [1.224109, 1.939034] | 0.653514 [0.356559, 0.931136] |
| patch | 34 | 1.477026 [1.217358, 1.760456] | 1.702601 [1.389950, 2.049565] | 0.225575 [−0.019481, 0.472319] |

| 主对比（前者 − 后者） | n_a vs n_b | Δ 均值差 [95% CI] |
|---|---:|---:|
| major − minor | 3 vs 7 | +0.655709 [−1.628847, +2.665359] |
| major − patch | 3 vs 34 | +1.083648 [−1.220827, +3.095480] |
| minor − patch | 7 vs 34 | +0.427939 [+0.048297, +0.800316] |

三组 `Δ` 点估计均为正（major 1.309223 > minor 0.653514 > patch 0.225575），但涉及 major 的两个主对比区间很宽且跨 0（n=3），**不能作类型效应排序**。minor 组内 Δ 的 CI 在本样本 0 上方，但这是组内发布前后变化、不是类型间主对比；patch 组内 Δ 区间跨 0。主口径唯一在 0 上方的 **minor−patch** 点估计 +0.427939、CI `[+0.048297, +0.800316]` 也必须结合稳健性读（见⑥）。来源：`data/processed/rq3_release_type_summary.csv`、`rq3_type_contrasts.csv`。

**⑥ 预设稳健性 R1–R5（30 秒，全部如实报告，主口径不替换）。** R1 用中位数替代均值（对比量变为 Δ 中位数差，是替代估计量）：minor−patch +0.581501，CI `[−0.097001,+1.124101]` 跨 0；major 点估计受 1–2 个 release 主导。R2 基线回看 13/52 周（P3 可执行解释：回看 L 周再剔除事件窗，有效基线 `-13…-9` 为 5 桶、`-52…-9` 为 44 桶）：R2-13 n=40（3/6/31，排除 4 个替代基线为 0 的 tag），minor−patch +0.272769 `[−0.254484,+0.739803]` 跨 0；R2-52 n=44，+0.385645 `[+0.035994,+0.726763]` 下端贴近 0。R3 排除主基线周均 `<1` 的 28 个后 n=16（1/4/11），minor−patch +0.394593 `[−0.091660,+0.897161]` 跨 0，major 仅 1 个、相关 CI 为 NA。R4 预定义贪心非重叠子集 n=16（1/3/12；主样本 41/44=93.18% 有窗口重叠），minor−patch +0.464655 `[−0.113553,+1.031174]` 跨 0，major 仅 1 个、CI 为 NA。R5 旧 `release_kind` 分类：`0.11`、`0.12` 两段式标签由 minor 改判 patch，n=3/5/36，minor−patch +0.461144 `[+0.005240,+0.882205]` 仍勉强在 0 上方。最终长表 42 行：36 个预设行点估计全与 main 同为正；CI 为 `includes_zero` 24 行、`excludes_zero_positive` 12 行、`not_estimable` 6 行。**结论：main 的 minor−patch 在 R1、R2-13、R3、R4 均跨 0，不稳健；major 相关对比宽或不可估计。**

**⑦ 一句话收尾。** **探索性点估计在各预设口径下方向一致为正，但区间与量级随汇总估计量、基线长度、样本子集与分类规则变化；当前样本不足以可靠区分三类发布前后缺陷 issue 上报变化的差异。** 不能称为稳健、确认性显著或类型因果排序；CI 跨 0 也不写成“无影响/无差异”。来源：`data/processed/rq3_type_robustness.csv`、`docs/findings.md` D8 节、`report/main.md` §5.3。

**常见追问的短答：**
- **为什么不用 t 检验或报 p 值？** 分析单位是 release、n 很小且重尾；协议预定 release 级分层非参数 bootstrap，只报效应量、95% CI 与 n，不做事后 p 值筛选，不宣称确认性显著；三个主对比未作多重比较校正。
- **为什么 major 只有 3 个？** 2015 起正式 major 发布就 `1.0`、`2.0.0`、`3.0.0` 三个；区间宽/NA 是真实不确定性，不用 b 样本凑数或用周当样本。
- **CI 跨 0 是不是“没差异”？** 不是；只能说当前样本的探索性区间未能与 0 区分，不能证明无影响，也不能说“显著”。
- **为什么 RQ3 和 RQ1 的数字/快照不一样？** RQ3 用 2026-12-18 的本地重建快照，RQ1 用 P1 的 2026-12-22 快照；`is_bug` 规则未获 P2 正式确认，RQ3 的 P2 窗口表也是 P3 用既有 `analysis/02` 生成而非 P2 正式交付。这些已写进报告与效度威胁；若正式冻结快照到达，核对哈希后全部重跑。
- **分类争议会不会改变结论？** 共享分类器对两段式 `x.y` 补 `.0`，`0.11`/`0.12` 改判 minor；旧分类下 n=3/5/36，minor−patch CI 下端由 +0.048297 缩到 +0.005240，主口径不替换，R5 已如实报告。
- **为什么 R1 的对比值不同？** R1 是替代估计量（Δ 的中位数差），不是主对比均值差的重复计算；作为方向对照而非主口径。

### 2.3 真实贡献核对（2026-12-25 查询 GitHub + `docs/contributions.md`）

已核对 P3 在 D1–D9 的 **20 个 PR**：均为 `MERGED`、都用 **Merge commit**（未 Squash/Rebase）、GitHub 返回的 CI `check` conclusion 均为 **SUCCESS**；`docs/contributions.md` 中 P3 的实质贡献行覆盖 D1–D9 全部实质 PR，**无漏补**。

| 日 | 实质 PR（merge 日期，UTC） | 贡献补录 PR | `docs/contributions.md` 该行引用 |
|---|---|---|---:|
| D1 | #7（2026-12-18） | #8 | #7、#6 |
| D2 | #9（2026-12-18） | #10 | #9 |
| D3 | #11（2026-12-18） | #12 | #11 |
| D4 | #14（2026-12-19） | #15 | #14 |
| D5 | #16（2026-12-20） | #17 | #16 |
| D6 | #19（2026-12-21） | #20 | #19 |
| D7 | #26（2026-12-22） | #27 | #26 |
| D8 | #36（2026-12-24） | #37 | #36 |
| D9 | #38（2026-12-24） | #39 | #38 |

- 贡献行引用的都是真实合入 PR；贡献补录 PR 本身写入对应的行，按既有约定不单独占贡献行。
- **D1 Issue #6 已为 `CLOSED / COMPLETED`**（`closedAt=2026-12-18T10:14:28Z`，由 Kd-Max-735 关闭）；D10 不再重复关闭，以本交接文档 + 主 PR + Issue #6 的收尾评论留痕。交接未 @ 任何成员。
- D10 自己的 PR 与贡献补录行按同一约定在合并后写入 `docs/contributions.md`（行日期 2026-12-25；PR 编号以该行/ GitHub 为准）。核对只补漏、不编造；未改他人的角色或贡献行。

### 2.4 未决问题与遗留风险（交接给 P1 / P2）

| 编号 | 未决问题 / 风险 | 当前事实与已做处理 | 建议 / 影响 |
|---|---|---|---|
| O1 | P1/P2/P4 的逐项书面确认未取得 | D1 后无成员文字回复；按用户指示用执行基线推进，未写成团队确认。`is_bug` 用仓库既有实现（D3 时源哈希 `82a26398…`，`HEAD` 同规则 LF 版 `c3452c1d…`）；`rq2_event_windows.csv` 是 P3 用既有 `analysis/02` 生成；两段式补零与 R2 的 13/52 回看解释均未获 P2 书面确认 | 若 P2 给出正式 `is_bug` 版本/窗口表或 P1 给正式冻结快照：核对哈希，按协议重跑全部受影响结果并留修订；当前结论仅供探索性参考 |
| O2 | 快照漂移与复现输入不入库 | RQ3 主链是 2026-12-18 P3 快照（`issues.csv` `3413…`）；`main` 当前 `issues.csv` 已被 P1 2026-12-22 快照 `099b…` 替换；`data/raw/`、`rq2_event_windows.csv`、旧 `issues.csv` 不在 Git。本次用 `501d630` 版 `build_dataset.py` 从旧 raw 重建得到 `3413…`（§1.2）；两快照仅差 1 条非缺陷 issue #6199，698 个缺陷 issue 一致 | 全新 clone 无法直接取得旧输入；须由 P3/P1 交接同哈希副本（或 P1 给出正式快照后重跑）。不要把 `main` 当前的 `issues.csv` 当作 RQ3 输入 |
| O3 | D8 R2 的输入快照血缘与正文措辞 | 入库 `rq3_type_robustness_r2_baseline_meta.json` 记录 `issues.csv=099b…`（D8 12-24 执行时 `main` 已是新快照）；本次用主快照 `3413…` 重跑 R2 的两个 CSV 与入库**逐字节一致**，数值不受影响。§1.5 已披露 | P1 定稿报告/方法时建议补一句快照差异说明，或由 P1/P2 确认用正式统一快照重跑；不改主结果 |
| O4 | `*_meta.json` 的可复现性（非数据问题） | 12 个 meta 在重跑后只在 `generated_at`、父/子 meta 哈希链、源文件换行哈希与 R2 输入血缘上不同；无点估计/CI/n 变化。另 `rq3_type_robustness_meta.json` 原记录的 `part_R1_meta` 哈希对应 CRLF 版（12,237 bytes / `01e7…`），入库 LF 版为 11,967 bytes / `1b2b…`，复算已确认仅行尾 | 自动化核对请比较核心 CSV/重算值，不要直接比 meta SHA；若要比 meta 先统一行尾或忽略 `generated_at` / 链式哈希 |
| O5 | 样本与统计限制 | 44 release（major 3 / minor 7 / patch 34）；窗口重叠 41/44=93.18%；低基线 28/44=63.64%；major 在 R3/R4 仅剩 1 个、相关 CI 为 NA；R1 是替代估计量；三个主对比未作多重比较校正；release 级 bootstrap 不修复时间依赖 | 已在报告 §5.3 与 `docs/threats-to-validity.md` 第 6 节逐项承认；答辩保持“探索性、当前样本不足以可靠区分”的措辞，不追加事后口径 |
| O6 | 文档整合与评审未完成 | `docs/contributions.md` 角色表/章节主笔仍有旧三问版占位与 TODO（D1 约定由 P1 统一更新）；`report/main.md` 其他 RQ/讨论/结论/参考文献仍是团队 TODO；未取得 P2/P4 书面审阅或 P1 确认收到 | P1 统一整合、更新旧分工与主笔并确认接收；D10 只交 RQ3 证据与本交接单，不抢改其他章节；不声称已评审通过 |
| O7 | 干净 RQ3-only 环境的两条 warning | `python -m scripts.validate` exit 0，但缺 RQ4 的 `issue_fix_release.csv` 与 `link_report.json` 报 2 条 warn（因干净 worktree 未恢复 RQ4/关联中间表） | 非 RQ3 失败；全量数据工程复现时应补跑 RQ4/关联入口或忽略这两条 RQ3 外警告 |

### 2.5 交接确认（勾选状态如实写）

- [x] 协议、口径、R1–R5 稳健性与修订记录：`docs/rq3-release-type-plan.md` v1.3
- [x] 发布清单、窗口底表、独立诊断、release 指标、三组汇总、两两对比、稳健性表与三张图均已入库且可由入口重跑（§1.3–§1.4）
- [x] 报告 §5.3、方法、字典、效度威胁、分析索引与 findings 已同步（D9）
- [x] P3 测试 174 passed；`ruff check scripts analysis` 通过；干净 worktree 14 个 RQ3 入口全部 exit 0；15 张 CSV 与 3 张 PNG 与入库完全一致
- [x] D1–D9 共 20 个 P3 PR 均 MERGED、CI SUCCESS、保留 Merge commit；贡献行无漏补
- [x] D1 Issue #6 已关闭；D10 以交接文档/PR/Issue 收尾评论留痕（未 @ 人）
- [ ] P1 确认收到交接；如需统一正式快照/措辞（O2、O3、O6），由 P1/P2 决定并重跑或修订
- [ ] P2 `is_bug` 冻结版本、P1 正式冻结快照、P2/P4 书面审阅：**仍未取得**，不写成已确认

**交接对象**：P1（数据与整合）负责最终合并与答辩统筹；RQ3 证据当前已可由 `main` 上的入口与本文 §1 复跑。全部数值追溯以 `data/processed/rq3_*.csv` 与 `docs/findings.md` 为准，本文件不新增任何数值结论。
