"""双人独立缺陷标注的抽样、空白录入表与一致性检查。

工具不生成人工标签，也不把仓库标签或规则预测混入标注者用的表；实际标注
必须由两名标注者独立完成。"""

from __future__ import annotations

import argparse
import csv
import json
import math
import random
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from analysis.rq2_defect_audit import (  # noqa: E402
    KAPPA_BOOTSTRAP_N,
    KAPPA_BOOTSTRAP_SEED,
    binary_metrics,
    bootstrap_kappa_ci,
    cohen_kappa,
)
from scripts.build_dataset import BUG_LABELS, has_bug_keyword  # noqa: E402

SAMPLE_FIELDS = ["sample_id", "title", "body", "url", "label", "reason", "notes"]
KEY_FIELDS = ["sample_id", "issue_number", "title", "url", "rule_is_bug"]


def load_issue_candidates(path: Path) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            item = json.loads(line)
            if "pull_request" in item:
                continue
            number = item.get("number")
            if type(number) is not int or number <= 0:
                raise ValueError(f"{path}:{line_number} 非法 Issue 编号 {number!r}")
            title = str(item.get("title") or "")
            labels = {
                str(label.get("name", "")).strip().lower()
                for label in (item.get("labels") or [])
                if isinstance(label, dict)
            }
            is_bug = any(label in BUG_LABELS for label in labels) if labels else has_bug_keyword(title)
            rows.append({
                "number": number,
                "title": title,
                "body": str(item.get("body") or ""),
                "url": str(item.get("html_url") or f"https://github.com/pallets/flask/issues/{number}"),
                "rule_is_bug": int(is_bug),
            })
    numbers = [int(row["number"]) for row in rows]
    if len(numbers) != len(set(numbers)):
        raise ValueError("输入 Issue 编号重复")
    return rows


def write_csv(path: Path, fields: list[str], rows: list[dict[str, object]]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def prepare(input_jsonl: Path, output_dir: Path, size: int, seed: int) -> None:
    rows = load_issue_candidates(input_jsonl)
    if size <= 0 or size > len(rows):
        raise ValueError(f"抽样数必须位于 1..{len(rows)}")
    rng = random.Random(seed)
    selected = rng.sample(sorted(rows, key=lambda row: int(row["number"])), size)
    rng.shuffle(selected)
    output_dir.mkdir(parents=True, exist_ok=True)
    targets = [output_dir / name for name in ("key.csv", "annotator_a.csv", "annotator_b.csv")]
    if any(path.exists() for path in targets):
        raise FileExistsError("输出目录已含标注表；请换新目录，避免覆盖人工结果")
    key_rows = [
        {
            "sample_id": f"F{index:03d}",
            "issue_number": row["number"],
            "title": row["title"],
            "url": row["url"],
            "rule_is_bug": row["rule_is_bug"],
        }
        for index, row in enumerate(selected, 1)
    ]
    blinded = [
        {
            "sample_id": key_row["sample_id"], "title": row["title"], "body": row["body"],
            "url": row["url"], "label": "", "reason": "", "notes": "",
        }
        for key_row, row in zip(key_rows, selected, strict=True)
    ]
    write_csv(targets[0], KEY_FIELDS, key_rows)
    for target in targets[1:]:
        write_csv(target, SAMPLE_FIELDS, blinded)
    print(f"已生成 {size} 条盲标样本：{output_dir}（key.csv 含规则预测，不可交给标注者）")


def read_annotations(path: Path) -> dict[str, tuple[int, str]]:
    result: dict[str, tuple[int, str]] = {}
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for line_number, row in enumerate(csv.DictReader(handle), 2):
            sample_id = str(row.get("sample_id") or "").strip()
            raw_label = str(row.get("label") or "").strip()
            if not sample_id or raw_label not in {"0", "1"}:
                raise ValueError(f"{path}:{line_number} 的 sample_id/label 非法；label 只填 0 或 1")
            if sample_id in result:
                raise ValueError(f"{path}:{line_number} sample_id 重复：{sample_id}")
            result[sample_id] = (int(raw_label), str(row.get("reason") or "").strip())
    return result


def score(a_path: Path, b_path: Path, key_path: Path | None = None) -> dict[str, object]:
    first, second = read_annotations(a_path), read_annotations(b_path)
    if set(first) != set(second):
        raise ValueError("两份标注的 sample_id 集合不一致")
    ids = sorted(first)
    if not ids:
        raise ValueError("标注表为空")
    a = [first[sample_id][0] for sample_id in ids]
    b = [second[sample_id][0] for sample_id in ids]
    kappa = cohen_kappa(a, b)
    interval = bootstrap_kappa_ci(a, b, n_bootstrap=KAPPA_BOOTSTRAP_N, seed=KAPPA_BOOTSTRAP_SEED)
    result: dict[str, object] = {
        "n": len(ids),
        "agreements": sum(x == y for x, y in zip(a, b)),
        "agreement": kappa["observed_agreement"],
        "kappa": None if math.isnan(float(kappa["kappa"])) else float(kappa["kappa"]),
        "kappa_ci_low": None if math.isnan(float(interval["ci_low"])) else float(interval["ci_low"]),
        "kappa_ci_high": None if math.isnan(float(interval["ci_high"])) else float(interval["ci_high"]),
        "kappa_ci_level": interval["ci_level"],
        "kappa_ci_method": interval["ci_method"],
        "kappa_ci_seed": interval["ci_seed"],
        "kappa_ci_n_bootstrap": interval["ci_n_bootstrap"],
        "kappa_ci_status": interval["ci_status"],
        "disagreements": [sample_id for sample_id, x, y in zip(ids, a, b, strict=True) if x != y],
    }
    if key_path is not None:
        with key_path.open(encoding="utf-8-sig", newline="") as handle:
            keys = {row["sample_id"]: int(row["rule_is_bug"]) for row in csv.DictReader(handle)}
        if set(keys) != set(ids):
            raise ValueError("key.csv 与标注表的 sample_id 集合不一致")
        prediction = [keys[sample_id] for sample_id in ids]
        result["rule_vs_a"] = binary_metrics(a, prediction)
        result["rule_vs_b"] = binary_metrics(b, prediction)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="双人独立缺陷标注工具")
    commands = parser.add_subparsers(dest="command", required=True)
    sample = commands.add_parser("prepare", help="从 issues.jsonl 抽样并生成盲标表")
    sample.add_argument("--issues-jsonl", type=Path, required=True)
    sample.add_argument("--output-dir", type=Path, required=True)
    sample.add_argument("--size", type=int, default=250)
    sample.add_argument("--seed", type=int, default=20261227)
    scored = commands.add_parser("score", help="检查两份独立标注的一致性")
    scored.add_argument("--a", type=Path, required=True)
    scored.add_argument("--b", type=Path, required=True)
    scored.add_argument("--key", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "prepare":
            prepare(args.issues_jsonl, args.output_dir, args.size, args.seed)
        else:
            print(json.dumps(score(args.a, args.b, args.key), ensure_ascii=False, indent=2))
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        parser.exit(1, f"{args.command}：{exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
