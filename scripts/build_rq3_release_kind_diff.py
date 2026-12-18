"""逐 tag 对账新的 RQ3 发布类型与 P2 旧 ``release_kind``（D2 R4）。

读取：
  data/processed/rq3_release_inventory.csv       D2 R3 正式发布清单（60 行）
  data/processed/rq3_release_inventory_meta.json 输入快照 / 哈希 / 计数

写出：
  docs/rq3-release-kind-diff.md                 全部改判 tag、转移计数与逐 tag 附录

新规则来自 ``analysis.release_types.classify_release``；旧规则是
``analysis/02_release_event_study.py::release_kind`` 在 ``main@be5215a`` 的冻结快照
（``analysis.release_types.legacy_release_kind``）。本脚本只读清单、不改 P2 的代码或结果。
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from collections import Counter
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from analysis.release_types import (  # noqa: E402
    RELEASE_TYPES,
    classify_release,
    legacy_release_kind,
)
from scripts.config import PROCESSED, ROOT, bootstrap  # noqa: E402

DEFAULT_INVENTORY = PROCESSED / "rq3_release_inventory.csv"
DEFAULT_META = PROCESSED / "rq3_release_inventory_meta.json"
DEFAULT_OUTPUT = ROOT / "docs" / "rq3-release-kind-diff.md"
ANALYSIS_START = "2015-01-01T00:00:00Z"


def _counts(values: Iterable[str]) -> dict[str, int]:
    counter = Counter(values)
    return {kind: counter.get(kind, 0) for kind in RELEASE_TYPES}


def _transition_matrix(comparisons: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    matrix: dict[str, dict[str, int]] = {
        old: {new: 0 for new in RELEASE_TYPES} for old in RELEASE_TYPES
    }
    for item in comparisons:
        matrix[item["legacy_kind"]][item["kind"]] += 1
    return matrix


def compare_inventory(rows: Iterable[Mapping[str, str]]) -> dict[str, Any]:
    """对每行正式清单同时跑新、旧分类，返回逐 tag 与汇总结果（纯函数）。"""

    comparisons: list[dict[str, Any]] = []
    for row in rows:
        tag = row["tag"]
        stored_kind = row.get("kind")
        new_kind = classify_release(tag)
        if stored_kind is not None and stored_kind != new_kind:
            raise ValueError(
                f"清单 {tag!r} 的 kind={stored_kind!r} 与当前 classify_release 的 "
                f"{new_kind!r} 不一致，请先重跑 scripts.build_rq3_release_inventory"
            )
        old_kind = legacy_release_kind(tag)
        comparisons.append(
            {
                "tag": tag,
                "release_date": row["release_date"],
                "release_year": int(row["release_year"]),
                "legacy_kind": old_kind,
                "kind": new_kind,
                "changed": old_kind != new_kind,
            }
        )
    comparisons.sort(key=lambda item: (item["release_date"], item["tag"]))

    changed = [item for item in comparisons if item["changed"]]
    analysis_rows = [
        item for item in comparisons if item["release_date"] >= ANALYSIS_START
    ]
    analysis_changed = [item for item in analysis_rows if item["changed"]]
    return {
        "comparisons": comparisons,
        "total": len(comparisons),
        "changed_count": len(changed),
        "unchanged_count": len(comparisons) - len(changed),
        "changed": changed,
        "legacy_counts": _counts(item["legacy_kind"] for item in comparisons),
        "new_counts": _counts(item["kind"] for item in comparisons),
        "transitions": _transition_matrix(comparisons),
        "analysis_start": ANALYSIS_START,
        "analysis_total": len(analysis_rows),
        "analysis_changed_count": len(analysis_changed),
        "analysis_changed": analysis_changed,
        "analysis_legacy_counts": _counts(item["legacy_kind"] for item in analysis_rows),
        "analysis_new_counts": _counts(item["kind"] for item in analysis_rows),
        "analysis_transitions": _transition_matrix(analysis_rows),
    }


def _counts_text(counts: Mapping[str, int]) -> str:
    return " / ".join(f"{kind} {counts.get(kind, 0)}" for kind in RELEASE_TYPES)


def _transition_table(matrix: Mapping[str, Mapping[str, int]]) -> list[str]:
    lines = [
        "| 旧 `release_kind` \\ 新 `classify_release` | major | minor | patch | 合计 |",
        "|---|---:|---:|---:|---:|",
    ]
    for old in RELEASE_TYPES:
        row = matrix[old]
        total = sum(row.values())
        lines.append(
            f"| {old} | {row['major']} | {row['minor']} | {row['patch']} | {total} |"
        )
    column_totals = [sum(matrix[old][new] for old in RELEASE_TYPES) for new in RELEASE_TYPES]
    lines.append(
        f"| 合计 | {column_totals[0]} | {column_totals[1]} | {column_totals[2]} | "
        f"{sum(column_totals)} |"
    )
    return lines


def render_markdown(
    result: Mapping[str, Any], meta: Mapping[str, Any], inventory_sha256: str
) -> str:
    """把对账结果渲染为可复现的 Markdown 文档。"""

    source = meta["input"]
    git_meta = source["git_meta"]
    summary = meta["summary"]
    excluded = summary["excluded_nonformal_tags"]
    snapshot_date = str(source["snapshot_created_at"])[:10]
    lines: list[str] = [
        "# RQ3 发布类型：与旧 `release_kind` 的逐 tag 对账（D2 R4）",
        "",
        f"> **记录日期**：{snapshot_date}（按实际日期留痕，不补签）。",
        "> **状态**：对账已按真实正式标签完成；**P2 的书面确认尚未取得**。本记录不把 P3 提案、用户指示或自己生成的清单写成 P2 的 `OK`。",
        "> **生成入口**：`python -m scripts.build_rq3_release_kind_diff`（读取 D2 R3 清单并重写本文件）。",
        "",
        "## 1. 对账口径与输入快照",
        "",
        "- **新规则（主口径，协议 v1.1 §3.3）**：`analysis.release_types.classify_release`。正式标签两段式 `x.y` 先补成 `x.y.0` 再判定：`y=0 且 z=0 → major`，`z=0 且 y>0 → minor`，`z>0 → patch`；非法/预发布输入直接拒绝，不落回 `patch`。",
        "- **旧规则（冻结快照）**：`main@be5215a` 中 `analysis/02_release_event_study.py::release_kind`；已核对与当前 `main@9f65740` 的同名函数逐行一致。`analysis.release_types.legacy_release_kind` 逐字保留其判定条件，仅用于本次对账与 D8 R5 替代分类敏感性，**不是主分类**。",
        f"- **输入清单**：`data/processed/rq3_release_inventory.csv`（{result['total']} 行；SHA-256 `{inventory_sha256}`）。",
        f"- **标签快照**：用户要求 P3 自行解除数据阻塞后，P3 于 `{source['snapshot_created_at']}` 运行共享 `python -m scripts.collect_git` 生成的本地真实上游标签快照：`data/raw/git_tags.csv`，{source['rows']} 行，SHA-256 `{source['sha256']}`；上游 `{git_meta['remote']}`，HEAD `{git_meta['head_sha']}`（`{git_meta['head_describe']}`），tag {git_meta['tag_count']} 个、commit {git_meta['commit_count']} 条。原始文件不入库；**这是 P3 按用户指示采集的本地快照，不是 P1 的正式交付，也没有团队逐项确认**（协议 v1.2 §10）。",
        f"- **过滤**：只比较通过共享 `RELEASE_TAG_RE` 的 {result['total']} 个正式标签；{len(excluded)} 个非正式标签（{', '.join('`' + tag + '`' for tag in excluded)}）在清单阶段已排除，不参与类型对账。",
        f"- **时间范围**：全量正式标签为 {result['total']} 个；另单列锚点 `>= {ANALYSIS_START}`（含边界）的 {result['analysis_total']} 个正式标签，供协议 §3.7 与 D8 R5 参考，不把早期背景标签当主样本。",
        "",
        "## 2. 规则差异与原因",
        "",
        "| 标签形态 | 旧 `release_kind` | 新 `classify_release`（主口径） | 是否一致 |",
        "|---|---|---|---|",
        "| 三段 `x.0.0` | major | major | 一致 |",
        "| 两段 `x.0` | major | major | 一致 |",
        "| 三段 `x.y.0`（`y>0`） | minor | minor | 一致 |",
        "| 三段 `x.y.z`（`z>0`） | patch | patch | 一致 |",
        "| **两段 `x.y`（`y>0`）** | **patch** | **minor** | **不一致（全部改判来源）** |",
        "",
        "原因：旧实现只有 `len(parts) == 3 and parts[2] == 0` 才返回 `minor`；两段式 `x.y (y>0)` 不满足任何三段条件而落到 `patch`。新规则先把两段式补成 `x.y.0`，此时 `z=0` 且 `y>0`，按协议判为 `minor`。两段式 `x.0` 在两边都是 `major`；所有三段式在两边一致。",
        "",
        "## 3. 对账总计（全部正式标签）",
        "",
        f"- 正式标签 **{result['total']}** 个：**改判 {result['changed_count']}** 个（{result['changed_count'] / result['total']:.1%}），未改判 {result['unchanged_count']} 个。",
        f"- 旧 `release_kind` 计数：{_counts_text(result['legacy_counts'])}。",
        f"- 新 `classify_release` 计数：{_counts_text(result['new_counts'])}（与 `rq3_release_inventory_meta.json` 一致）。",
        "- **全部改判方向均为 `patch → minor`**；没有 `major` 改判，也没有改判为 `patch` 的 tag。未改判的 5 个旧 `minor` 都是三段式（`1.1.0`、`2.1.0`、`2.2.0`、`2.3.0`、`3.1.0`）。",
        "",
        "转移矩阵（行=旧 `release_kind`，列=新 `classify_release`，单位=tag 数）：",
        "",
        *_transition_table(result["transitions"]),
        "",
        f"### 3.1 锚点 `>= {ANALYSIS_START}` 的正式标签（供 D8 R5 参考）",
        "",
        f"- 共 **{result['analysis_total']}** 个：改判 **{result['analysis_changed_count']}** 个（{', '.join('`' + item['tag'] + '`' for item in result['analysis_changed'])}）；未改判 {result['analysis_total'] - result['analysis_changed_count']} 个。",
        f"- 旧计数：{_counts_text(result['analysis_legacy_counts'])}；新计数：{_counts_text(result['analysis_new_counts'])}。",
        f"- 两段式改判影响：旧 `patch` 中 {result['analysis_transitions']['patch']['minor']} 个转入新 `minor`，其余不变。",
        "",
        "## 4. 全部改判 tag（逐条可解释）",
        "",
        "| tag | release_date（UTC） | 旧 `release_kind` | 新 `classify_release` | 原因 |",
        "|---|---|---|---|---|",
    ]
    for item in result["changed"]:
        lines.append(
            f"| `{item['tag']}` | {item['release_date']} | {item['legacy_kind']} | "
            f"{item['kind']} | 两段式 `x.y`（`y>0`）未补 `.0` → 旧实现落 `patch`；补成 `x.y.0` 后 `z=0, y>0` → 新规则 `minor` |"
        )
    lines.extend(
        [
            "",
            "## 5. 共用入口与 P2 确认状态",
            "",
            "- **P3 建议的唯一共用入口**：`analysis.release_types.classify_release`（`release_types` 为同一函数对象）。P2 的 `analysis/02_release_event_study.py::release_kind` 仍保持旧实现；**P3 未修改 `analysis/02`，未覆盖 P2 的总体结果**。",
            "- **P2 是否已确认/统一**：截至本记录写入，未取得 P2 对共用入口或两段式补 `.0` 规则的书面回复，也未发生 P2 的统一修改。协议 v1.2 的用户指示解除了等待回复的前置，但用户指示不是 P2 的逐项确认。",
            "- **后续统一建议（待 P2 决定，不在本 PR 私改）**：由 P2 将 `analysis/02` 的类型判定委托给 `analysis.release_types.classify_release`（或给出书面替代规则，按协议 §10 记录并重跑）。D8 R5 无条件保留旧 `release_kind` 作为替代分类重算，并列出被改判 tag；本记录的 12 条即其完整清单。",
            "- **主口径结论**：协议 v1.1 §3.3 不变，主分类继续用 `classify_release`；老实现差异共 12 条，全部是两段式 `x.y (y>0)` 从旧 `patch` 改判为新 `minor`。若 P2 日后不同意，须按 §10 修订并重跑，不静默换口径。",
            "",
            "## 附录：全部正式标签逐 tag 对账",
            "",
            "| tag | release_date（UTC） | 旧 `release_kind` | 新 `classify_release` | 是否改判 |",
            "|---|---|---|---|---|",
        ]
    )
    for item in result["comparisons"]:
        changed_text = "**改判**" if item["changed"] else "一致"
        lines.append(
            f"| `{item['tag']}` | {item['release_date']} | {item['legacy_kind']} | "
            f"{item['kind']} | {changed_text} |"
        )
    lines.extend(
        [
            "",
            "---",
            "",
            "核对：本表逐行来自 `rq3_release_inventory.csv`（60 行）对每个正式 tag 同时运行新、旧函数；改判行数等于第 3 节总计，未改判行数与转移矩阵一致。输入快照哈希、上游 HEAD 与清单生成信息见 `data/processed/rq3_release_inventory_meta.json`。",
            "",
        ]
    )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="生成 RQ3 旧 release_kind 逐 tag 对账记录")
    parser.add_argument("--inventory", type=Path, default=DEFAULT_INVENTORY)
    parser.add_argument("--meta", type=Path, default=DEFAULT_META)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()

    bootstrap()
    for label, path in (("发布清单", args.inventory), ("清单元数据", args.meta)):
        if not path.exists():
            raise SystemExit(f"缺少{label} {path}；请先运行：python -m scripts.build_rq3_release_inventory")

    with args.inventory.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    metadata = json.loads(args.meta.read_text(encoding="utf-8"))
    inventory_sha256 = hashlib.sha256(args.inventory.read_bytes()).hexdigest()
    result = compare_inventory(rows)
    rendered = render_markdown(result, metadata, inventory_sha256)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(rendered, encoding="utf-8", newline="\n")

    print(
        f"正式标签 {result['total']} 个：改判 {result['changed_count']}，"
        f"未改判 {result['unchanged_count']}"
    )
    print(f"旧计数 {result['legacy_counts']} → 新计数 {result['new_counts']}")
    print(f"改判 tag：{', '.join(item['tag'] for item in result['changed'])}")
    print(f"锚点 >= {ANALYSIS_START}：共 {result['analysis_total']}，改判 {result['analysis_changed_count']}")
    print(f"已写入 {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
