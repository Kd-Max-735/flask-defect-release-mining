# RQ3 事件窗口数据核验（D3 R4）

> **后续说明（2026-12-26）**：本文是 2026-12-18 的当次数据核验历史记录。其后 RQ3 已在统一 2026-12-22 快照重跑，数值与图不变；原 P2 的 GitLab 交付已删除，人工确认缺陷编号表仍未提供，现行 `is_bug` 为共享规则诊断口径。当前数据血缘与入口以 `analysis/README.md`、`docs/methodology.md` 和 `rq3_release_windows_meta.json` 为准。

> **记录日期**：2026-12-18（按实际日期留痕，不补签）。
> **协议版本**：v1.3（`docs/rq3-release-type-plan.md` §10）。
> **生成入口**：`python -m scripts.build_rq3_release_windows`；伴随元数据 `data/processed/rq3_release_windows_meta.json`。
> **状态**：D3 R3–R4 已基于 **P3 本地重建的真实输入**完成；P1 的正式冻结快照与 P2 的 `is_bug` 冻结版本/窗口表仍未正式交付或书面确认。本记录不把用户指示或本地重建写成团队确认。

## 1. 结论摘要

- 正式 tag 共 **60** 个（D2 清单）；其中锚点早于 2015-01-01 的 **16** 个只作 `before_2015_background`，不进入主分析、不计入排除分母；2015 起的候选 release **44** 个。
- 44 个候选全部满足 C1–C6（正式标签/有效锚点、时间范围、16 个周桶、覆盖完整、基线 >0、可独立核验），**纳入 44、排除 0**；窗口底表 `data/processed/rq3_release_windows.csv` 共 **44 × 16 = 704 行**，无重复、无缺失。
- 三类 release 数：**major 3 / minor 7 / patch 34**（合计 44），与共享分类器判定下的 `rq3_release_inventory.csv` 的 2015 起子集一致；对应 `bug_count` 合计 **major 78 / minor 119 / patch 672**，总 **869**。
- 与独立重算对账通过：窗口表总 `bug_count` **869 = 869**，704 个 `(tag, week_offset)` 的计数、基线、ratio 与从 `issues.csv` 重新按 UTC 半开周桶点算的结果一致（0 个问题）。
- 低基线（`baseline_weekly_bugs < 1`）有 **28** 个 release；协议允许主分析保留（C5 只要求 >0），本日**未排除**，留给 D8 R3 作预设敏感性。

## 2. 输入快照、哈希与来源

所有哈希为 SHA-256。原始文件（`data/raw/`）未进 Git（`git ls-files data/raw` 仅 `.gitkeep`）；下表“是否入库”指本仓库当前提交。

| 文件 | 来源 / 生成入口 | 规模 | SHA-256（完整） | 入库 |
|---|---|---|---|---:|
| `data/raw/issues.jsonl` | P3 运行共享 `python -m scripts.collect_issues`：GitHub REST `/repos/pallets/flask/issues?state=all&sort=created&direction=asc`，57 次请求；`MANIFEST.issues.collected_at = 2026-12-18T10:48:48Z` | 27,372,655 bytes；2,784 issue + 2,875 PR = 5,659 行 | `48e4d87ac8ec2f086468f8c2f1c16caf06cb4497b9e3afc776f75446859fe504` | 否（raw） |
| `data/processed/issues.csv` | P3 运行共享 `python -m scripts.build_dataset`（仓库既有 `is_bug` 实现，未改规则） | 880,266 bytes；5,659 行（2,784 issue / 2,875 PR）；`kind == issue` 且 `is_bug` 为真 **698** 条 | `3413dc00657a19e885b60871e35fa03ccde5788600362bcb0bf2f8a0bf870944` | 否（本地） |
| `data/processed/rq2_event_windows.csv` | P3 运行仓库既有 `python analysis/02_release_event_study.py`（未修改脚本） | 38,100 bytes；44 release × 16 = 704 行 | `d56a940ae017c5d91ac5fb38568858cbd4a457c3374d09d4f69fea1b0dc01209` | 否（本地） |
| `data/processed/rq3_release_inventory.csv` | D2 产物（`scripts.build_rq3_release_inventory`）；输入 `git_tags.csv` | 2,714 bytes；60 个正式 tag | `89bb0c74de17ba003aa718dcdb3c95de3abb5a0ce74f64131cc00da3f22860a7` | 是 |
| `data/raw/git_tags.csv` | D2：P3 运行共享 `python -m scripts.collect_git`，`2026-12-18T10:30:01Z`；上游 `pallets/flask` HEAD `49943b5a94413a530761350f04e896f76e8d620e` | 9,337 bytes；69 个原始标签 | `6a0a41ce501b10f78191354f90181a4abcbe4aaf65b8d356dd350591a70da7ff` | 否（raw） |
| `data/raw/MANIFEST.json` | 共享采集脚本写入；含上述 issues 快照的计数、`first_created_at`、`last_created_at`、`collected_at` | 682 bytes；`issues.collected_at=2026-12-18T10:48:48+00:00` | `4c4983b638cd4ac6ceca4eed4de732ba1783518e0b45e652660ee1c5a21150b5` | 否（raw） |
| `data/processed/rq3_release_windows.csv` | 本记录生成入口的输出（仅纳入 release；见 §4） | 33,875 bytes；704 行 | `a829909986b423b0c3e1013c79a12aaba68e807911cdd04ce918eea275c3f068` | 是 |

**数据来源的诚实边界（与 v1.2 的 D2 标签快照同类）**：

- Issue 快照的计数与时间：`MANIFEST.issues` 记录 `issues=2784`、`pull_requests=2875`、`first_created_at=2010-04-13T03:31:11Z`、`last_created_at=2026-12-17T10:08:25Z`、`collected_at=2026-12-18T10:48:48+00:00`。
- `issues.csv` 的 `is_bug` 来自仓库现有共享实现（有标签用 `is_bug_label`，无标签用标题关键词 `is_bug_keyword`；`docs/methodology.md` §4），源码 SHA-256 `82a26398ba47f36dd98824ee7187de06662ec0bdaa6cf22d3e22ee32b1e7b629`；698 个缺陷 issue 中 36 个由标签命中、662 个只有关键词命中，标签覆盖率 13.6%。**这不是 P2 已确认的冻结版本**，待 P2 确认；若版本改变须重跑全部下游。
- `rq2_event_windows.csv` 由仓库现有 `analysis/02_release_event_study.py` 生成，不是 P2 的正式交付；其 `kind` 仍是旧 `release_kind`（见 §5），其 baseline/ratio 保留 3 位小数。P3 **没有修改** `analysis/02`，也没有另写一套计数逻辑替换 P2。
- 观测覆盖 `C_start` / `C_end` 由 `MANIFEST.issues.first_created_at` / `MANIFEST.issues.collected_at` 推导（P1 尚未确认这两个字段作为覆盖契约）：`C_start = 2010-04-13T03:31:11Z`，`C_end = 2026-12-18T10:48:48Z`。44 个候选均满足 `C_start <= anchor − 26周` 且 `C_end >= anchor + 8周`；最早基线起点为 `2015-11-29T09:02:23Z`，最晚窗口终点为 `2026-04-16T04:56:48Z`。`analysis/02` 在装桶前把 issue 预筛为 `created_at >= 2015-01-01`；本快照最早候选的基线起点已在 2015-11-29，**预筛不落在任何候选的基线/窗口内**，独立重算与 P2 表一致（§4）也印证了这一点。

## 3. 样本流程与纳入名单

### 3.1 逐步筛选（协议 §3.7 C1–C6）

| 步骤 | 判定 | 数量 | 说明 |
|---|---|---:|---|
| 正式标签清单 | `rq3_release_inventory.csv`（D2，共享 `RELEASE_TAG_RE` 与 `classify_release`） | 60 | 已从 69 个原始标签排除 9 个非正式标签；本表不重复列 |
| 2015 前背景 | `anchor < 2015-01-01T00:00:00Z` | 16 | 标 `before_2015_background`，不属主分析，不计入排除分母 |
| 候选 release | `anchor >= 2015-01-01T00:00:00Z` | **44** | 同时须满足 C1 正式标签与可解析 UTC 锚点 |
| C3 窗口结构 | 每个 tag 恰有 `week_offset = -8…+7` 的 16 个唯一周桶 | 44 通过 | 无缺失、无重复、无越界；窗口校验 `validate_event_windows` 问题 0 |
| C4 数据覆盖 | `C_start <= anchor − 26周` 且 `C_end >= anchor + 8周` | 44 通过 | 最早基线起点 `2015-11-29T09:02:23Z`；最晚窗口终点 `2026-04-16T04:56:48Z` |
| C5 基线可归一 | `baseline_weekly_bugs > 0`（基线 18 周，分母 18） | 44 通过 | 最小 0.167、最大 1.667；无零/负基线；**28 个 <1 仍保留**（D8 R3 再算） |
| C6 可独立核验 | 与 `issues.csv` 独立重算逐桶一致 | 44 通过 | 见 §4；无重复或冲突记录 |
| **纳入主分析** | 以上全部通过 | **44** | **排除 0**；`excluded_releases = 0`，`exclusions = []` |
| 输出窗口底表 | 纳入 tag × 16 | **704 行** | `rq3_release_windows.csv`；`(tag, week_offset)` 唯一，无缺失值 |

**排除名单（0 个）**：无。一个 release 若同时有多个问题，会逐条保留全部原因（本快照没有触发）。

**2015 前背景名单（16 个，仅背景，不是主分析排除）**：

`0.1`、`0.2`、`0.3`、`0.3.1`、`0.4`、`0.5`、`0.6`、`0.6.1`、`0.7`、`0.7.1`、`0.7.2`、`0.8`、`0.8.1`、`0.9`、`0.10`、`0.10.1`

### 3.2 纳入名单与三类样本数（44 个，`kind` 用共享分类器）

| 主类型 `kind` | release 数 n | 窗口行数 | `bug_count` 合计 | 纳入的 tag |
|---|---:|---:|---:|---|
| major | 3 | 48 | 78 | `1.0`、`2.0.0`、`3.0.0` |
| minor | 7 | 112 | 119 | `0.11`、`0.12`、`1.1.0`、`2.1.0`、`2.2.0`、`2.3.0`、`3.1.0` |
| patch | 34 | 544 | 672 | `0.11.1`、`0.12.1`、`0.12.2`、`0.12.3`、`0.12.4`、`1.0.1`、`1.0.2`、`1.0.3`、`1.0.4`、`1.1.1`、`0.12.5`、`1.1.2`、`1.1.3`、`1.1.4`、`2.0.1`、`2.0.2`、`2.0.3`、`2.1.1`、`2.1.2`、`2.1.3`、`2.2.1`、`2.2.2`、`2.2.3`、`2.2.4`、`2.3.1`、`2.3.2`、`2.2.5`、`2.3.3`、`3.0.1`、`3.0.2`、`3.0.3`、`3.1.1`、`3.1.2`、`3.1.3` |
| **合计** | **44** | **704** | **869** | `included_tags` 完整有序列表见 meta JSON |

- 三类 n **3 / 7 / 34** 与 `rq3_release_inventory.csv` 中 `release_date >= 2015-01-01` 的 44 个正式标签按共享分类器的计数一致（清单全量 60 个的计数 3 / 17 / 40，不用于主样本对照）。
- `bug_count_total = 869` 是 44 个 release × 16 个周桶的**窗口累计**（同一 issue 可因窗口重叠被多个 release 计数，也可能不在任何窗口内），不是去重后的缺陷总数，更不能和 698 个 `is_bug` issue 直接对比为“不相等”。
- 主窗口偏移精确为 `-8…+7`（16 桶，UTC 左闭右开 `[anchor + k 周, anchor + (k+1) 周)`；不是字面“±8 周”）；基线窗 `-26…-9` 共 18 桶，`baseline_weekly_bugs = 基线缺陷数 / 18`。release 锚点与 D2 清单的 `release_date` 44/44 一致。

## 4. 与 RQ2 总体缺陷数的独立对账

**独立重算**（`analysis.release_windows.recount_from_issues` / `reconcile_with_issues`）只读 `issues.csv` 中 `kind == "issue"` 且 `is_bug` 为真的 **698** 条 issue，以各 tag 的 UTC `release_date` 为锚，按 7×24 小时半开周桶重新点算 `-8…+7` 的 `bug_count`、基线窗 `-26…-9` 的基线计数 /18 及 ratio；PR 与 `is_bug=False` 的记录一律不计。它只用于核验，不改写 P2 表。

| 对账项 | P2 窗口表（经共享 `kind` 连接） | 从 `issues.csv` 独立重算 | 结果 |
|---|---:|---:|---|
| release 数 | 44 | 44 | 一致 |
| 行数 / 待核 `(tag, week_offset)` | 704 | 704 | 704 个键全部匹配；无单边键 |
| 总 `bug_count`（16 桶合计） | 869 | 869 | 一致（`recount_total_mismatch` 0） |
| major `bug_count` | 78 | 78 | 一致 |
| minor `bug_count` | 119 | 119 | 一致 |
| patch `bug_count` | 672 | 672 | 一致 |
| 每个 `(tag, week_offset)` 的 `bug_count` | 704 个桶 | 同 704 个桶 | 0 个不一致 |
| 每周 `baseline_weekly_bugs` / `ratio` | 704 行 | 同 704 行 | 按协议 §3.5 的 3 位小数舍入容差复算通过，0 个不一致 |
| 对账 `problems` | — | — | **0**；`reconciliation.ok = true` |

- **精度容差**：P2 现有 `02` 脚本用未舍入的基线计算 ratio，但写入 CSV 时把 `baseline_weekly_bugs` 与 `ratio` 都保留 3 位小数。独立复算按协议 §3.5 不把显示舍入当口径差异：`analysis/release_windows.py::_ratio_tolerance` 把基线半个末位 `0.0005` 经 `ratio = count / baseline` 传播，再加 ratio 的 `0.0005`；`baseline_weekly_bugs` 必须是整数基线缺陷数 / 18（3 位小数舍入内可复算，已验证）。容差只用于对账，不改写任何写表数值。
- R2 校验（`validate_event_windows`）对全表 704 行检查：16 个唯一 offsets、无重复、`kind ∈ {major, minor, patch}` 且与共享 `classify_release` 一致、`release_date` 同一 tag 唯一、`baseline` 同一 tag 一致、`ratio` 可复算；结果 **0 个问题**。
- 原始 P2 `rq2_event_windows.csv` 的旧 `kind` 不直接进底表：先经 `attach_shared_kind` 以共享分类器重判，P2 原值保留在 `kind_p2` 仅用于对账；见 §5。

## 5. 与 P2 旧 `release_kind` 的类型差异（D3 输入层）

P2 现有 `analysis/02` 仍用旧 `release_kind`，其原始 44 个 release 的 kind 计数为 major 3 / minor 5 / patch 36；改用共享 `classify_release` 后为 **major 3 / minor 7 / patch 34**。被共享分类器改判的 **2** 个 release（均 `patch → minor`，均为两段式 `x.y, y>0`）是：

| tag | release_date（UTC） | P2 旧 `kind_p2` | 共享 `kind`（底表） |
|---|---|---|---:|
| `0.11` | 2016-05-29T09:02:23Z | patch | minor |
| `0.12` | 2016-12-21T20:22:08Z | patch | minor |

底表 `rq3_release_windows.csv.kind` 一律取共享分类器（与 D2 `rq3_release_kind_diff.md` 的 12 个全量改判、其中 >=2015 的 2 个一致）；旧 `kind` 不参与主口径。P3 未修改 `analysis/02_release_event_study.py`，统一入口仍待 P2 决定；`rq2_event_windows.csv` 本地文件也保留旧 `kind`，因此“P2 原表三类 n”与“底表三类 n”不同是已解释的口径差异，不是丢样本。

## 6. 复算命令与验证结果

本地系统 Python 3.11（requests/pandas/pytest 已装）；采集时只用环境变量传入 `GITHUB_TOKEN`（未写入仓库，未提交 `data/raw/`）：

```powershell
python -m scripts.collect_issues                 # 57 次请求；issue 2784 + PR 2875；collected_at 2026-12-18T10:48:48Z
python -m scripts.build_dataset                 # issues.csv 5659 行；is_bug issue 698；issue_lifecycle.csv 698
python analysis/02_release_event_study.py        # rq2_event_windows.csv 704 行（44 release）；rq2_event_window.png 为 P2 旧图，未入库
python -m scripts.build_rq3_release_windows      # 输出 rq3_release_windows.csv 704 行；按类型 3/7/34；对账通过
python -m pytest -q tests                        # 全量测试（D3 新增 R1/R2/R3 测试）
python -m ruff check scripts analysis tests      # 本地以 ruff 0.17.8 运行；CI 的 ruff check scripts analysis 同口径
```

- 重跑时按 §2 的 SHA-256 核对输入；`build_rq3_release_windows` 若发现窗口不完整、kind 不一致、基线/ratio 复算不一致或对账不通过会**报错退出**，不会静默产出。
- 复算时必须先有 `data/raw/issues.jsonl`（hash 见 §2）、`issues.csv`、`rq2_event_windows.csv` 与 D2 的 `rq3_release_inventory.csv`/`git_tags.csv`；`data/raw` 与上述 P1/P2 中间表本地未入库。GitHub 之后会新增 issue/release，重新采集得到的是**新快照**，哈希会变，不能冒充本表的输入；要用官方 P1/P2 冻结快照则核对哈希后重跑全部下游并更新本记录。
- 生成文件：`rq3_release_windows.csv` 33,875 bytes，SHA-256 `a829909986b423b0c3e1013c79a12aaba68e807911cdd04ce918eea275c3f068`；伴生 `rq3_release_windows_meta.json` 记录本文件所有输入哈希、覆盖区间、纳入/排除、三类计数与对账明细。

## 7. 未决问题与后续边界

| 未决问题 | 当前处理（已留痕） | 影响 / 下一步 |
|---|---|---|
| P1 的正式冻结 `issues.csv`、`git_tags.csv` 与覆盖元数据未交付 | 使用 P3 按用户自行解阻指示运行的共享采集快照（`issues.jsonl` 2026-12-18T10:48:48Z；D2 标签快照 10:30:01Z）；`C_start`/`C_end` 取 MANIFEST 的 `first_created_at` / `collected_at` | 不是 P1 正式交付；若 P1 给出正式快照或不同覆盖字段，核对哈希并重跑；当前 44 个候选覆盖均通过 |
| P2 的冻结 `is_bug` 版本未交付/确认 | 使用仓库既有 `scripts/build_dataset.py`（§4 规则）生成 `issues.csv.is_bug`，源码哈希见 §2；698 条合格 issue | 不是 P2 确认版本；若 P2 规则或版本变化，重跑 `build_dataset`、`analysis/02`、`build_rq3_release_windows` 与全部下游并记修订 |
| P2 的 `rq2_event_windows.csv` 非正式交付；`kind` 仍旧实现，未统一 | P3 运行既有 `analysis/02` 生成窗口表；底表 `kind` 用共享 `classify_release`，`0.11`/`0.12` 改判 minor 并写入 meta | 待 P2 确认窗口字段/精度并统一到共用分类器；P3 不私改 `analysis/02`，D8 R5 仍保留旧分类敏感性 |
| P2 表 baseline/ratio 仅 3 位小数 | 读取保留输入值；独立重算用 `_ratio_tolerance` 的半末位传播容差；`baseline_weekly` 可还原为整数/18 | 当前对账 0 问题；若 P2 未来提供更高精度，重新对账即可，不改变口径 |
| 28/44 个 release 的 `baseline_weekly_bugs < 1`；窗口重叠尚未诊断 | 主分析按协议仅排除 `baseline <= 0`（本快照无）；低基线保留；重叠不在 D3 处理 | D8 R3 排除 `<1` 做敏感性；D4 诊断重叠比例/贪心非重叠子集；解读不可宣称显著或因果 |
| P2/P1/P4 的逐项书面确认仍未取得 | 用户已指示不再等待回复并自行解阻；v1.3 仅记录用户执行指示，未写成团队确认 | 后续若获正式确认/修订，按协议 §10 留痕并重跑受影响结果；所有下游结果须标注本地重建快照来源 |

**边界**：D3 只交付事件窗口的输入契约、校验/对账函数、`rq3_release_windows.csv` 底表与本记录；**不**发布 RQ3 的 release 级指标、类型汇总、区间或结论（D5–D9），**不**修改 `analysis/02_release_event_study.py` 或 P2 的总体计数，**不**把 `rq2_event_windows.csv`、`issues.csv` 或任何 raw 快照提交进 Git。
