# RQ3 发布类型异质性：D10 独立复现、交接清单与答辩要点

> **记录日期**：2026-12-25（D10，实际完成日期与计划一致，不回填日期）。
> **复现基线**：`main@6858a14284b87108ed34ebc3614b232f4c1a8fae`（2026-12-24 22:30:57 +0800）。
> **状态**：D10 R1 独立复现；D10 R2 的交接清单、答辩要点、贡献核对与未决问题见后续提交（本文件同一 PR）。
> **边界**：D10 只做验证、记录与交接；**不新增分析、不修改口径、不替换主结果、不改任何 RQ3 数值或主图**。
> **关联**：协议 v1.3 `docs/rq3-release-type-plan.md`、`docs/rq3-data-check.md`、`docs/findings.md`、`report/main.md` §5.3、D1 Issue #6（已关闭）。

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

*（以下内容在同一 PR 的第二个提交补齐。）*
