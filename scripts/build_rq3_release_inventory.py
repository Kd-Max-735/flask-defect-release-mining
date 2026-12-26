"""从共享 Git 标签快照生成 RQ3 正式发布清单（D2 R3）。

输入（raw，不入库，可用 ``python -m scripts.collect_git`` 重建）：
  data/raw/git_tags.csv   标签名与 creator_date
  data/raw/git_meta.json  上游 HEAD、采集时间、tag/commit 数
  data/raw/MANIFEST.json  快照清单

输出（processed，入库）：
  data/processed/rq3_release_inventory.csv
      每个通过共享 RELEASE_TAG_RE 的正式标签一行，恰有一个 major/minor/patch 类型；
      按 (release_date UTC 升序, tag 升序) 排序，不含预发布/通配分支等非正式标签。
  data/processed/rq3_release_inventory_meta.json
      输入文件哈希、快照与上游 HEAD、分类器源码哈希、各类型/年份计数与字段说明。

分类规则只来自 ``analysis.release_types``（协议 v1.1 §3.2–§3.3），
本脚本不重新实现正则或类型判断，也不修改 P2 的 ``analysis/02``。
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from collections import Counter
from collections.abc import Iterable, Mapping
from datetime import datetime, timezone
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from analysis.release_types import (  # noqa: E402
    RELEASE_TYPES,
    classify_release,
    is_release_tag,
    parse_release_tag,
)
from scripts.config import PROCESSED, RAW, ROOT, SNAPSHOT_MANIFEST, bootstrap  # noqa: E402

INVENTORY_COLUMNS = (
    "tag",
    "release_date",
    "release_year",
    "version_major",
    "version_minor",
    "version_patch",
    "kind",
)

COLUMN_DESCRIPTIONS = {
    "tag": "原始正式标签字符串；一 formal tag 一行，唯一",
    "release_date": "tag.creator_date 归一后的 UTC 时刻，ISO 8601（Z 结尾）",
    "release_year": "release_date 的 UTC 年份（用于年度计数）",
    "version_major": "补全后的整数三元组 (x, y, z) 的 x",
    "version_minor": "补全后的整数三元组 (x, y, z) 的 y（两段式 x.y 的 y）",
    "version_patch": "补全后的整数三元组 (x, y, z) 的 z（两段式补 0）",
    "kind": "按协议 §3.3 判定的发布类型：major / minor / patch 三者之一",
}

DEFAULT_OUTPUT = PROCESSED / "rq3_release_inventory.csv"
DEFAULT_META_OUTPUT = PROCESSED / "rq3_release_inventory_meta.json"
DEFAULT_INPUT = RAW / "git_tags.csv"
DEFAULT_GIT_META = RAW / "git_meta.json"


def _parse_creator_date_utc(value: object, tag: str) -> datetime:
    """把 creator_date 解析为带时区的 UTC；缺失/无时区/不可解析时明确报错。"""

    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"正式标签 {tag!r} 缺少 creator_date，不能猜锚点")
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"正式标签 {tag!r} 的 creator_date 不可解析: {value!r}") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"正式标签 {tag!r} 的 creator_date 缺时区: {value!r}")
    return parsed.astimezone(timezone.utc)


def build_inventory(
    tag_rows: Iterable[Mapping[str, object]],
) -> tuple[list[dict[str, object]], dict[str, object]]:
    """从原始标签行生成正式发布清单记录与计数摘要（纯函数，不读写文件）。

    重复 tag 直接报错（不静默去重）；非正式标签（预发布、通配分支等）只进入
    ``excluded_nonformal_tags`` 列表，不进入清单；正式标签必须带可解析的
    creator_date，否则报错而不是填入猜测的日期。
    """

    rows = list(tag_rows)
    names: list[str] = []
    for line_number, row in enumerate(rows, start=2):
        value = row.get("tag")
        if not isinstance(value, str) or not value:
            raise ValueError(f"git_tags 第 {line_number} 行缺少非空字符串 tag")
        names.append(value)

    duplicated = sorted(name for name, count in Counter(names).items() if count > 1)
    if duplicated:
        raise ValueError(f"git_tags 中存在重复 tag（不静默去重）: {duplicated}")

    records: list[dict[str, object]] = []
    excluded: list[str] = []
    for row in rows:
        tag = row["tag"]
        assert isinstance(tag, str)
        if not is_release_tag(tag):
            excluded.append(tag)
            continue
        anchor = _parse_creator_date_utc(row.get("creator_date"), tag)
        major, minor, patch = parse_release_tag(tag)
        kind = classify_release(tag)
        records.append(
            {
                "tag": tag,
                "release_date": anchor.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "release_year": anchor.year,
                "version_major": major,
                "version_minor": minor,
                "version_patch": patch,
                "kind": kind,
            }
        )

    records.sort(key=lambda item: (str(item["release_date"]), str(item["tag"])))

    kind_counts = Counter(str(record["kind"]) for record in records)
    year_counts = Counter(int(record["release_year"]) for record in records)
    kind_year_counts: dict[str, dict[str, int]] = {kind: {} for kind in RELEASE_TYPES}
    for kind in RELEASE_TYPES:
        per_year = Counter(
            int(record["release_year"])
            for record in records
            if record["kind"] == kind
        )
        kind_year_counts[kind] = {str(year): per_year[year] for year in sorted(per_year)}

    summary: dict[str, object] = {
        "raw_tag_count": len(rows),
        "formal_tag_count": len(records),
        "excluded_nonformal_count": len(excluded),
        "duplicate_tag_count": 0,
        "excluded_nonformal_tags": sorted(excluded),
        "counts_by_kind": {kind: kind_counts.get(kind, 0) for kind in RELEASE_TYPES},
        "counts_by_year": {str(year): year_counts[year] for year in sorted(year_counts)},
        "counts_by_kind_year": kind_year_counts,
    }
    return records, summary


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_json(path: Path) -> dict[str, object]:
    return json.loads(path.read_text(encoding="utf-8"))


def _read_tag_rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def _write_inventory(path: Path, records: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(INVENTORY_COLUMNS), lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)


def main() -> int:
    parser = argparse.ArgumentParser(description="生成 RQ3 正式发布清单")
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--git-meta", type=Path, default=DEFAULT_GIT_META)
    parser.add_argument("--manifest", type=Path, default=SNAPSHOT_MANIFEST)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--meta-output", type=Path, default=DEFAULT_META_OUTPUT)
    args = parser.parse_args()

    bootstrap()
    for label, path in (
        ("冻结标签快照", args.input),
        ("Git 快照元数据", args.git_meta),
        ("快照清单", args.manifest),
    ):
        if not path.exists():
            raise SystemExit(f"缺少{label} {path}；请先运行：python -m scripts.collect_git")

    rows = _read_tag_rows(args.input)
    records, summary = build_inventory(rows)
    git_meta = _read_json(args.git_meta)
    manifest = _read_json(args.manifest)

    if git_meta.get("tag_count") != len(rows):
        raise SystemExit(
            f"git_meta.json 的 tag_count={git_meta.get('tag_count')!r} 与 "
            f"git_tags.csv 行数 {len(rows)} 不一致，快照不匹配"
        )
    manifest_git = manifest.get("git")
    if not isinstance(manifest_git, dict) or manifest_git.get("tag_count") != len(rows):
        raise SystemExit(
            f"MANIFEST.json 的 git.tag_count 与 git_tags.csv 行数 {len(rows)} 不一致，快照不匹配"
        )

    _write_inventory(args.output, records)

    source = ROOT / "analysis" / "release_types.py"
    try:
        input_display = args.input.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        input_display = str(args.input)

    metadata: dict[str, object] = {
        "table": "rq3_release_inventory",
        "description": "RQ3 正式发布清单：共享 RELEASE_TAG_RE 完整匹配的每个正式标签一行，类型由 analysis.release_types 判定。",
        "protocol_version": "v1.2",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "generator": "python -m scripts.build_rq3_release_inventory",
        "classifier": {
            "module": "analysis.release_types",
            "function": "classify_release",
            "source_sha256": _sha256(source),
        },
        "input": {
            "path": input_display,
            "sha256": _sha256(args.input),
            "bytes": args.input.stat().st_size,
            "rows": len(rows),
            "snapshot_created_at": manifest.get("created_at"),
            "git_meta": git_meta,
        },
        "summary": summary,
        "columns": COLUMN_DESCRIPTIONS,
    }
    args.meta_output.parent.mkdir(parents=True, exist_ok=True)
    args.meta_output.write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    print(f"原始标签 {summary['raw_tag_count']} 个，正式标签 {summary['formal_tag_count']} 条")
    print(f"类型计数：{summary['counts_by_kind']}")
    print(f"年份计数：{summary['counts_by_year']}")
    print(f"排除非正式标签：{summary['excluded_nonformal_count']} 个 {summary['excluded_nonformal_tags']}")
    print(f"已写入 {args.output}")
    print(f"已写入 {args.meta_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
