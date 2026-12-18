# RQ3 发布类型：与旧 `release_kind` 的逐 tag 对账（D2 R4）

> **记录日期**：2026-12-18（按实际日期留痕，不补签）。
> **状态**：对账已按真实正式标签完成；**P2 的书面确认尚未取得**。本记录不把 P3 提案、用户指示或自己生成的清单写成 P2 的 `OK`。
> **生成入口**：`python -m scripts.build_rq3_release_kind_diff`（读取 D2 R3 清单并重写本文件）。

## 1. 对账口径与输入快照

- **新规则（主口径，协议 v1.1 §3.3）**：`analysis.release_types.classify_release`。正式标签两段式 `x.y` 先补成 `x.y.0` 再判定：`y=0 且 z=0 → major`，`z=0 且 y>0 → minor`，`z>0 → patch`；非法/预发布输入直接拒绝，不落回 `patch`。
- **旧规则（冻结快照）**：`main@be5215a` 中 `analysis/02_release_event_study.py::release_kind`；已核对与当前 `main@9f65740` 的同名函数逐行一致。`analysis.release_types.legacy_release_kind` 逐字保留其判定条件，仅用于本次对账与 D8 R5 替代分类敏感性，**不是主分类**。
- **输入清单**：`data/processed/rq3_release_inventory.csv`（60 行；SHA-256 `89bb0c74de17ba003aa718dcdb3c95de3abb5a0ce74f64131cc00da3f22860a7`）。
- **标签快照**：用户要求 P3 自行解除数据阻塞后，P3 于 `2026-12-18T10:30:01+00:00` 运行共享 `python -m scripts.collect_git` 生成的本地真实上游标签快照：`data/raw/git_tags.csv`，69 行，SHA-256 `6a0a41ce501b10f78191354f90181a4abcbe4aaf65b8d356dd350591a70da7ff`；上游 `https://github.com/pallets/flask.git`，HEAD `49943b5a94413a530761350f04e896f76e8d620e`（`3.1.3-103-g49943b5a`），tag 69 个、commit 5607 条。原始文件不入库；**这是 P3 按用户指示采集的本地快照，不是 P1 的正式交付，也没有团队逐项确认**（协议 v1.2 §10）。
- **过滤**：只比较通过共享 `RELEASE_TAG_RE` 的 60 个正式标签；9 个非正式标签（`0.12.x`, `1.0.x`, `1.1.x`, `2.0.0rc1`, `2.0.0rc2`, `2.0.x`, `2.1.x`, `2.2.x`, `2.3.x`）在清单阶段已排除，不参与类型对账。
- **时间范围**：全量正式标签为 60 个；另单列锚点 `>= 2015-01-01T00:00:00Z`（含边界）的 44 个正式标签，供协议 §3.7 与 D8 R5 参考，不把早期背景标签当主样本。

## 2. 规则差异与原因

| 标签形态 | 旧 `release_kind` | 新 `classify_release`（主口径） | 是否一致 |
|---|---|---|---|
| 三段 `x.0.0` | major | major | 一致 |
| 两段 `x.0` | major | major | 一致 |
| 三段 `x.y.0`（`y>0`） | minor | minor | 一致 |
| 三段 `x.y.z`（`z>0`） | patch | patch | 一致 |
| **两段 `x.y`（`y>0`）** | **patch** | **minor** | **不一致（全部改判来源）** |

原因：旧实现只有 `len(parts) == 3 and parts[2] == 0` 才返回 `minor`；两段式 `x.y (y>0)` 不满足任何三段条件而落到 `patch`。新规则先把两段式补成 `x.y.0`，此时 `z=0` 且 `y>0`，按协议判为 `minor`。两段式 `x.0` 在两边都是 `major`；所有三段式在两边一致。

## 3. 对账总计（全部正式标签）

- 正式标签 **60** 个：**改判 12** 个（20.0%），未改判 48 个。
- 旧 `release_kind` 计数：major 3 / minor 5 / patch 52。
- 新 `classify_release` 计数：major 3 / minor 17 / patch 40（与 `rq3_release_inventory_meta.json` 一致）。
- **全部改判方向均为 `patch → minor`**；没有 `major` 改判，也没有改判为 `patch` 的 tag。未改判的 5 个旧 `minor` 都是三段式（`1.1.0`、`2.1.0`、`2.2.0`、`2.3.0`、`3.1.0`）。

转移矩阵（行=旧 `release_kind`，列=新 `classify_release`，单位=tag 数）：

| 旧 `release_kind` \ 新 `classify_release` | major | minor | patch | 合计 |
|---|---:|---:|---:|---:|
| major | 3 | 0 | 0 | 3 |
| minor | 0 | 5 | 0 | 5 |
| patch | 0 | 12 | 40 | 52 |
| 合计 | 3 | 17 | 40 | 60 |

### 3.1 锚点 `>= 2015-01-01T00:00:00Z` 的正式标签（供 D8 R5 参考）

- 共 **44** 个：改判 **2** 个（`0.11`, `0.12`）；未改判 42 个。
- 旧计数：major 3 / minor 5 / patch 36；新计数：major 3 / minor 7 / patch 34。
- 两段式改判影响：旧 `patch` 中 2 个转入新 `minor`，其余不变。

## 4. 全部改判 tag（逐条可解释）

| tag | release_date（UTC） | 旧 `release_kind` | 新 `classify_release` | 原因 |
|---|---|---|---|---|
| `0.1` | 2010-04-16T12:25:24Z | patch | minor | 两段式 `x.y`（`y>0`）未补 `.0` → 旧实现落 `patch`；补成 `x.y.0` 后 `z=0, y>0` → 新规则 `minor` |
| `0.2` | 2010-05-11T23:30:10Z | patch | minor | 两段式 `x.y`（`y>0`）未补 `.0` → 旧实现落 `patch`；补成 `x.y.0` 后 `z=0, y>0` → 新规则 `minor` |
| `0.3` | 2010-05-27T23:18:29Z | patch | minor | 两段式 `x.y`（`y>0`）未补 `.0` → 旧实现落 `patch`；补成 `x.y.0` 后 `z=0, y>0` → 新规则 `minor` |
| `0.4` | 2010-06-18T15:13:32Z | patch | minor | 两段式 `x.y`（`y>0`）未补 `.0` → 旧实现落 `patch`；补成 `x.y.0` 后 `z=0, y>0` → 新规则 `minor` |
| `0.5` | 2010-07-06T14:25:44Z | patch | minor | 两段式 `x.y`（`y>0`）未补 `.0` → 旧实现落 `patch`；补成 `x.y.0` 后 `z=0, y>0` → 新规则 `minor` |
| `0.6` | 2010-07-27T12:38:59Z | patch | minor | 两段式 `x.y`（`y>0`）未补 `.0` → 旧实现落 `patch`；补成 `x.y.0` 后 `z=0, y>0` → 新规则 `minor` |
| `0.7` | 2011-06-28T12:36:52Z | patch | minor | 两段式 `x.y`（`y>0`）未补 `.0` → 旧实现落 `patch`；补成 `x.y.0` 后 `z=0, y>0` → 新规则 `minor` |
| `0.8` | 2011-09-29T21:34:02Z | patch | minor | 两段式 `x.y`（`y>0`）未补 `.0` → 旧实现落 `patch`；补成 `x.y.0` 后 `z=0, y>0` → 新规则 `minor` |
| `0.9` | 2012-07-01T11:12:36Z | patch | minor | 两段式 `x.y`（`y>0`）未补 `.0` → 旧实现落 `patch`；补成 `x.y.0` 后 `z=0, y>0` → 新规则 `minor` |
| `0.10` | 2013-06-13T08:35:35Z | patch | minor | 两段式 `x.y`（`y>0`）未补 `.0` → 旧实现落 `patch`；补成 `x.y.0` 后 `z=0, y>0` → 新规则 `minor` |
| `0.11` | 2016-05-29T09:02:23Z | patch | minor | 两段式 `x.y`（`y>0`）未补 `.0` → 旧实现落 `patch`；补成 `x.y.0` 后 `z=0, y>0` → 新规则 `minor` |
| `0.12` | 2016-12-21T20:22:08Z | patch | minor | 两段式 `x.y`（`y>0`）未补 `.0` → 旧实现落 `patch`；补成 `x.y.0` 后 `z=0, y>0` → 新规则 `minor` |

## 5. 共用入口与 P2 确认状态

- **P3 建议的唯一共用入口**：`analysis.release_types.classify_release`（`release_types` 为同一函数对象）。P2 的 `analysis/02_release_event_study.py::release_kind` 仍保持旧实现；**P3 未修改 `analysis/02`，未覆盖 P2 的总体结果**。
- **P2 是否已确认/统一**：截至本记录写入，未取得 P2 对共用入口或两段式补 `.0` 规则的书面回复，也未发生 P2 的统一修改。协议 v1.2 的用户指示解除了等待回复的前置，但用户指示不是 P2 的逐项确认。
- **后续统一建议（待 P2 决定，不在本 PR 私改）**：由 P2 将 `analysis/02` 的类型判定委托给 `analysis.release_types.classify_release`（或给出书面替代规则，按协议 §10 记录并重跑）。D8 R5 无条件保留旧 `release_kind` 作为替代分类重算，并列出被改判 tag；本记录的 12 条即其完整清单。
- **主口径结论**：协议 v1.1 §3.3 不变，主分类继续用 `classify_release`；老实现差异共 12 条，全部是两段式 `x.y (y>0)` 从旧 `patch` 改判为新 `minor`。若 P2 日后不同意，须按 §10 修订并重跑，不静默换口径。

## 附录：全部正式标签逐 tag 对账

| tag | release_date（UTC） | 旧 `release_kind` | 新 `classify_release` | 是否改判 |
|---|---|---|---|---|
| `0.1` | 2010-04-16T12:25:24Z | patch | minor | **改判** |
| `0.2` | 2010-05-11T23:30:10Z | patch | minor | **改判** |
| `0.3` | 2010-05-27T23:18:29Z | patch | minor | **改判** |
| `0.3.1` | 2010-05-28T19:21:28Z | patch | patch | 一致 |
| `0.4` | 2010-06-18T15:13:32Z | patch | minor | **改判** |
| `0.5` | 2010-07-06T14:25:44Z | patch | minor | **改判** |
| `0.6` | 2010-07-27T12:38:59Z | patch | minor | **改判** |
| `0.6.1` | 2010-12-31T14:21:46Z | patch | patch | 一致 |
| `0.7` | 2011-06-28T12:36:52Z | patch | minor | **改判** |
| `0.7.1` | 2011-06-29T16:37:22Z | patch | patch | 一致 |
| `0.7.2` | 2011-07-06T08:19:27Z | patch | patch | 一致 |
| `0.8` | 2011-09-29T21:34:02Z | patch | minor | **改判** |
| `0.8.1` | 2012-07-01T11:08:38Z | patch | patch | 一致 |
| `0.9` | 2012-07-01T11:12:36Z | patch | minor | **改判** |
| `0.10` | 2013-06-13T08:35:35Z | patch | minor | **改判** |
| `0.10.1` | 2013-06-14T08:54:07Z | patch | patch | 一致 |
| `0.11` | 2016-05-29T09:02:23Z | patch | minor | **改判** |
| `0.11.1` | 2016-06-07T16:22:43Z | patch | patch | 一致 |
| `0.12` | 2016-12-21T20:22:08Z | patch | minor | **改判** |
| `0.12.1` | 2017-03-31T16:43:36Z | patch | patch | 一致 |
| `0.12.2` | 2017-05-16T06:39:30Z | patch | patch | 一致 |
| `0.12.3` | 2018-04-26T19:12:11Z | patch | patch | 一致 |
| `1.0` | 2018-04-26T19:25:54Z | major | major | 一致 |
| `0.12.4` | 2018-04-30T01:23:30Z | patch | patch | 一致 |
| `1.0.1` | 2018-04-30T02:08:16Z | patch | patch | 一致 |
| `1.0.2` | 2018-05-02T14:16:14Z | patch | patch | 一致 |
| `1.0.3` | 2019-05-17T17:57:51Z | patch | patch | 一致 |
| `1.0.4` | 2019-07-04T22:33:46Z | patch | patch | 一致 |
| `1.1.0` | 2019-07-04T23:04:42Z | minor | minor | 一致 |
| `1.1.1` | 2019-07-08T17:58:12Z | patch | patch | 一致 |
| `0.12.5` | 2020-02-10T19:30:59Z | patch | patch | 一致 |
| `1.1.2` | 2020-04-03T17:10:38Z | patch | patch | 一致 |
| `2.0.0` | 2021-05-11T21:44:16Z | major | major | 一致 |
| `1.1.3` | 2021-05-13T23:25:31Z | patch | patch | 一致 |
| `1.1.4` | 2021-05-14T01:45:17Z | patch | patch | 一致 |
| `2.0.1` | 2021-05-21T15:52:43Z | patch | patch | 一致 |
| `2.0.2` | 2021-10-04T14:35:54Z | patch | patch | 一致 |
| `2.0.3` | 2022-02-14T19:47:04Z | patch | patch | 一致 |
| `2.1.0` | 2022-03-28T19:12:29Z | minor | minor | 一致 |
| `2.1.1` | 2022-03-30T21:38:55Z | patch | patch | 一致 |
| `2.1.2` | 2022-04-28T17:48:24Z | patch | patch | 一致 |
| `2.1.3` | 2022-07-13T20:54:55Z | patch | patch | 一致 |
| `2.2.0` | 2022-08-02T00:14:22Z | minor | minor | 一致 |
| `2.2.1` | 2022-08-03T23:51:45Z | patch | patch | 一致 |
| `2.2.2` | 2022-08-08T23:25:33Z | patch | patch | 一致 |
| `2.2.3` | 2023-02-15T22:39:24Z | patch | patch | 一致 |
| `2.2.4` | 2023-04-25T17:44:49Z | patch | patch | 一致 |
| `2.3.0` | 2023-04-25T18:36:50Z | minor | minor | 一致 |
| `2.3.1` | 2023-04-25T20:14:58Z | patch | patch | 一致 |
| `2.3.2` | 2023-05-01T15:35:38Z | patch | patch | 一致 |
| `2.2.5` | 2023-05-02T14:36:00Z | patch | patch | 一致 |
| `2.3.3` | 2023-08-21T17:57:53Z | patch | patch | 一致 |
| `3.0.0` | 2023-09-30T14:26:06Z | major | major | 一致 |
| `3.0.1` | 2024-01-18T19:57:54Z | patch | patch | 一致 |
| `3.0.2` | 2024-02-03T21:03:16Z | patch | patch | 一致 |
| `3.0.3` | 2024-04-07T19:19:46Z | patch | patch | 一致 |
| `3.1.0` | 2024-11-13T18:20:14Z | minor | minor | 一致 |
| `3.1.1` | 2025-05-13T14:53:02Z | patch | patch | 一致 |
| `3.1.2` | 2025-08-19T20:57:58Z | patch | patch | 一致 |
| `3.1.3` | 2026-02-19T04:56:48Z | patch | patch | 一致 |

---

核对：本表逐行来自 `rq3_release_inventory.csv`（60 行）对每个正式 tag 同时运行新、旧函数；改判行数等于第 3 节总计，未改判行数与转移矩阵一致。输入快照哈希、上游 HEAD 与清单生成信息见 `data/processed/rq3_release_inventory_meta.json`。
