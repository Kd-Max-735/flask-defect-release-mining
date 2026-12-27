"""冻结 P1 的公开快照清单。

原始数据（`data/raw/`）不入库，但团队和报告必须能回答：这批结果来自哪次
采集、覆盖什么时间范围、用了哪些文件。本脚本校验原始文件与派生表是否属于
同一次快照，再把可公开的摘要写到仓库根目录的 `MANIFEST.json`。

清单里只包含元数据、计数、时间边界与 SHA-256，不包含 issue 原文或 token。
原始文件仍然留在 `data/raw/`，由各人用同一套采集脚本重建。
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.config import ROOT, SLUG, RELEASE_TAG_RE, bootstrap  # noqa: E402

MANIFEST_SCHEMA = 2
MANIFEST_FILENAME = "MANIFEST.json"
DELIVERABLE_ROOTS = ("data/processed", "figures", "report", "docs", "README.md")
DELIVERABLE_SUFFIXES = {".csv", ".json", ".png", ".md", ".pdf", ".docx", ".svg"}
# 这两个 JSON 保存 lifelines/scipy 的完整浮点精度，不同平台末位可能不同；
# CI 在 Linux 实跑证明其字节不稳定。语义层面的统计在对应 CSV 中已有舍入版。
ENVIRONMENT_SENSITIVE_FILES = {
    "data/processed/rq4/evidence_logrank.json",
    "data/processed/rq4/survival_summary.json",
}

#: 公开清单中列出、且必须能由原始采集解释的文件（路径相对仓库根目录）
RAW_FILES = (
    ("issues.jsonl", "issues_jsonl"),
    ("git_tags.csv", "git_tags_csv"),
    ("git_commits.csv", "git_commits_csv"),
    ("git_meta.json", "git_meta_json"),
)
PROCESSED_FILES = ("issues.csv", "dataset_summary.json")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def file_entry(path: Path, root: Path, *, tracked: bool, rows: int | None = None) -> dict[str, Any]:
    return {
        "path": path.relative_to(root).as_posix(),
        "sha256": sha256_file(path),
        "bytes": path.stat().st_size,
        "rows": rows,
        "tracked": tracked,
    }


def to_utc_z(value: str) -> str:
    """归一化为带 Z 的 UTC ISO 8601，避免 +00:00 与 Z 两种写法混用。"""
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError(f"时间缺少时区：{value!r}")
    return parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def count_csv_rows(path: Path) -> int:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return sum(1 for _ in csv.DictReader(fh))


def count_jsonl_rows(path: Path) -> int:
    with path.open(encoding="utf-8") as fh:
        return sum(1 for line in fh if line.strip())


def scan_issues(path: Path) -> dict[str, Any]:
    """从原始 JSONL 独立重算 issue/PR 数与首末创建时间。"""
    issues = pull_requests = 0
    first_created: datetime | None = None
    last_created: datetime | None = None
    seen_numbers: set[int] = set()
    with path.open(encoding="utf-8") as fh:
        for line_no, line in enumerate(fh, 1):
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path.name} 第 {line_no} 行不是合法 JSON：{exc}") from exc
            number = item.get("number")
            if number in seen_numbers:
                raise ValueError(f"{path.name} 中 number={number} 重复")
            if number is not None:
                seen_numbers.add(number)
            if "pull_request" in item:
                pull_requests += 1
            else:
                issues += 1
            created_raw = item.get("created_at")
            if created_raw:
                created = datetime.fromisoformat(str(created_raw).replace("Z", "+00:00"))
                first_created = created if first_created is None or created < first_created else first_created
                last_created = created if last_created is None or created > last_created else last_created
    return {
        "issues": issues,
        "pull_requests": pull_requests,
        "first_created_at": first_created,
        "last_created_at": last_created,
    }


def _require_equal(label: str, actual: Any, expected: Any) -> None:
    if actual != expected:
        raise ValueError(f"{label} 不一致：实际 {actual!r}，清单/预期 {expected!r}")


def _json_load(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"缺少 {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def build_snapshot_manifest(root: Path = ROOT) -> dict[str, Any]:
    """校验同一次采集的 raw/processed 文件并返回可写入的 MANIFEST 对象。"""
    root = Path(root)
    raw = root / "data" / "raw"
    processed = root / "data" / "processed"
    raw_manifest_path = raw / "MANIFEST.json"
    raw_manifest = _json_load(raw_manifest_path)
    if "issues" not in raw_manifest or "git" not in raw_manifest:
        raise ValueError("data/raw/MANIFEST.json 缺少 issues 或 git 段，请先完成采集")

    issues_meta = raw_manifest["issues"]
    git_meta = raw_manifest["git"]
    issues_path = raw / "issues.jsonl"
    scan = scan_issues(issues_path)
    _require_equal("issues 行数", scan["issues"], int(issues_meta["issues"]))
    _require_equal("pull_requests 行数", scan["pull_requests"], int(issues_meta["pull_requests"]))
    _require_equal(
        "first_created_at",
        to_utc_z(scan["first_created_at"]) if scan["first_created_at"] else None,
        to_utc_z(issues_meta["first_created_at"]),
    )
    _require_equal(
        "last_created_at",
        to_utc_z(scan["last_created_at"]) if scan["last_created_at"] else None,
        to_utc_z(issues_meta["last_created_at"]),
    )

    tag_rows = count_csv_rows(raw / "git_tags.csv")
    commit_rows = count_csv_rows(raw / "git_commits.csv")
    _require_equal("git tag 行数", tag_rows, int(git_meta["tag_count"]))
    _require_equal("git commit 行数", commit_rows, int(git_meta["commit_count"]))

    issues_summary = _json_load(processed / "dataset_summary.json")
    processed_issues_rows = count_csv_rows(processed / "issues.csv")
    total_records = scan["issues"] + scan["pull_requests"]
    _require_equal("processed issues.csv 行数", processed_issues_rows, total_records)
    _require_equal("dataset_summary.issues", int(issues_summary["issues"]), scan["issues"])
    _require_equal(
        "dataset_summary.pull_requests",
        int(issues_summary["pull_requests"]),
        scan["pull_requests"],
    )

    scope = {
        "issues": True,
        "pull_requests": True,
        "git_tags": True,
        "git_commits": True,
        "timeline": False,
    }
    timeline_rows: int | None = None
    timeline_meta = raw_manifest.get("timeline")
    if timeline_meta:
        timeline_path = raw / "timeline.jsonl"
        if not timeline_path.exists():
            raise FileNotFoundError(f"清单声明了 timeline，但缺少 {timeline_path}")
        timeline_rows = count_jsonl_rows(timeline_path)
        failed = int(timeline_meta.get("failed", 0))
        if failed:
            raise ValueError(f"timeline 采集有 {failed} 条失败，不能冻结为完整快照")
        # collect_timeline 默认只采集非 PR issue；失败与未采条目都不能出现在官方冻结中。
        _require_equal(
            "timeline 行数",
            timeline_rows,
            scan["issues"],
        )
        scope["timeline"] = True

    raw_entries = [
        file_entry(raw / name, root, tracked=False, rows=(
            scan["issues"] + scan["pull_requests"] if name == "issues.jsonl"
            else tag_rows if name == "git_tags.csv"
            else commit_rows if name == "git_commits.csv"
            else None
        ))
        for name, _key in RAW_FILES
    ]
    if timeline_meta:
        raw_entries.append(
            file_entry(raw / "timeline.jsonl", root, tracked=False, rows=timeline_rows)
        )
    raw_entries.append(file_entry(raw_manifest_path, root, tracked=False))
    raw_entries.sort(key=lambda entry: entry["path"])

    processed_entries = []
    for name in PROCESSED_FILES:
        rows = processed_issues_rows if name == "issues.csv" else None
        processed_entries.append(file_entry(processed / name, root, tracked=True, rows=rows))
    processed_entries.sort(key=lambda entry: entry["path"])

    return {
        "manifest_schema": MANIFEST_SCHEMA,
        "dataset": "flask-defect-release-mining",
        "snapshot_id": to_utc_z(issues_meta["collected_at"]),
        "scope": scope,
        "coverage": {
            "C_start": to_utc_z(issues_meta["first_created_at"]),
            "C_end": to_utc_z(issues_meta["collected_at"]),
            "interval": "[C_start, C_end)",
            "derived_from": {
                "C_start": "issues.first_created_at",
                "C_end": "issues.collected_at",
            },
            "definition": (
                "观察区间是 UTC 半开区间；左端为 issue 快照中最早的创建时间，"
                "右端为本次 issue 列表采集完成时间。区间内 issue 创建事件视为完整观察，"
                "不得把区间外缺失当作 0。"
            ),
        },
        "source": {
            "repository": SLUG,
            "issues_endpoint": f"/repos/{SLUG}/issues?state=all&sort=created&direction=asc",
            "issue_state": issues_meta.get("state"),
            "git_remote": git_meta.get("remote"),
            "git_head_sha": git_meta.get("head_sha"),
            "git_head_describe": git_meta.get("head_describe"),
        },
        "counts": {
            "issues": scan["issues"],
            "pull_requests": scan["pull_requests"],
            "git_tags": tag_rows,
            "git_commits": commit_rows,
            "timeline_issues": timeline_rows,
            "bugs": issues_summary.get("bugs_total"),
            "label_coverage": issues_summary.get("label_coverage"),
        },
        "release_tag_pattern": RELEASE_TAG_RE,
        "files": {
            "raw": raw_entries,
            "processed": processed_entries,
        },
        "notes": [
            "raw 文件不入库；本清单记录其 SHA-256，供重新采集后核对。",
            "采集与派生文本统一用 LF 写出；清单哈希按工作区字节计算，跨平台重新生成应得到同一哈希。",
            "C_start/C_end 是团队 RQ2/RQ3 窗口覆盖契约的正式字段，来源见 coverage.derived_from。",
            "processed/issues.csv 是本次快照的公开分析表；其行数已与原始 JSONL 独立对账。",
        ],
    }


def render_manifest(manifest: dict[str, Any]) -> str:
    return json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def _deliverable_paths(root: Path) -> list[str]:
    """只取已跟踪交付物；被忽略的本地旧产物不能混入冻结清单。"""

    if (root / ".git").exists():
        proc = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z", "--", *DELIVERABLE_ROOTS],
            capture_output=True,
            check=False,
        )
        if proc.returncode == 0:
            names = [
                name
                for name in proc.stdout.decode("utf-8", errors="replace").split("\0")
                if name
            ]
            return sorted(
                name
                for name in names
                if (root / name).is_file()
                and (root / name).suffix.lower() in DELIVERABLE_SUFFIXES
                and not name.endswith(".gitkeep")
            )
    names = []
    for item in DELIVERABLE_ROOTS:
        path = root / item
        candidates = [path] if path.is_file() else list(path.rglob("*")) if path.exists() else []
        for candidate in candidates:
            relative = candidate.relative_to(root).as_posix()
            if (
                candidate.is_file()
                and candidate.suffix.lower() in DELIVERABLE_SUFFIXES
                and not relative.endswith(".gitkeep")
            ):
                names.append(relative)
    return sorted(names)


def _rows_for_path(path: Path) -> int | None:
    if path.suffix.lower() == ".csv":
        return count_csv_rows(path)
    return None


TEXT_SUFFIXES = {".csv", ".json", ".md", ".svg"}


def _canonical_content(path: Path) -> bytes:
    """文本按 LF 规范字节哈希，避免 Windows 工作树 CRLF 造成伪差异。"""

    content = path.read_bytes()
    if path.suffix.lower() in TEXT_SUFFIXES:
        content = content.replace(b"\r\n", b"\n")
    return content


def build_deliverable_manifest(root: Path = ROOT) -> dict[str, Any]:
    """从已跟踪交付物构建可验证清单；无需、也不采信本地 `data/raw`。"""

    root = Path(root)
    previous = _json_load(root / MANIFEST_FILENAME)
    processed_path: list[dict[str, Any]] = []
    figures_path: list[dict[str, Any]] = []
    reports_path: list[dict[str, Any]] = []
    volatile_audit_files: list[str] = []
    environment_sensitive_files: list[str] = []
    for relative in _deliverable_paths(root):
        if relative in ENVIRONMENT_SENSITIVE_FILES:
            environment_sensitive_files.append(relative)
            continue
        path = root / relative
        content = _canonical_content(path)
        if path.suffix.lower() == ".json":
            try:
                payload = json.loads(content.decode("utf-8"))
            except (OSError, json.JSONDecodeError):
                payload = None
            if isinstance(payload, dict) and "generated_at" in payload:
                # 审计元数据每次重放都会更新时间及下游哈希链，不能反向纳入内容冻结。
                volatile_audit_files.append(relative)
                continue
        rows = None
        if path.suffix.lower() == ".csv":
            rows = sum(
                1
                for _ in csv.DictReader(io.StringIO(content.decode("utf-8-sig")))
            )
        entry = {
            "path": relative,
            "sha256": hashlib.sha256(content).hexdigest(),
            "bytes": len(content),
            "rows": rows,
            "tracked": True,
        }
        if relative.startswith("data/processed/"):
            processed_path.append(entry)
        elif relative.startswith("figures/"):
            figures_path.append(entry)
        else:
            reports_path.append(entry)

    issues_path = root / "data" / "processed" / "issues.csv"
    issues = pull_requests = bugs = labeled_issues = 0
    with issues_path.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            if row.get("kind") == "issue":
                issues += 1
                if str(row.get("label_count", "0")).strip() not in {"", "0", "0.0"}:
                    labeled_issues += 1
                if str(row.get("is_bug", "")).strip().lower() in {"true", "1", "1.0"}:
                    bugs += 1
            elif row.get("kind") == "pr":
                pull_requests += 1
    counts = dict(previous.get("counts") or {})
    counts.update(
        {
            "issues": issues,
            "pull_requests": pull_requests,
            "bugs": bugs,
            "label_coverage": round(labeled_issues / issues, 4) if issues else None,
            "timeline_issues": None,
        }
    )
    return {
        "manifest_schema": MANIFEST_SCHEMA,
        "dataset": previous.get("dataset", "flask-defect-release-mining"),
        "snapshot_id": previous.get("snapshot_id"),
        "scope": {
            "issues": True,
            "pull_requests": True,
            "git_tags": True,
            "git_commits": True,
            "timeline": False,
            "tracked_deliverables": True,
        },
        "coverage": previous.get("coverage"),
        "source": previous.get("source"),
        "counts": counts,
        "release_tag_pattern": previous.get("release_tag_pattern", RELEASE_TAG_RE),
        "provenance": {
            "kind": "frozen_derived_deliverables",
            "raw_snapshot_included": False,
            "raw_snapshot_note": (
                "原始 API/Git 快照未随仓库分发；本清单只证明入库交付物之间的字节"
                "一致性，不能替代对原始采集的复核。本地 raw 是否对应同一快照，"
                "须另用采集清单与 quality 检查确认。"
            ),
            "volatile_audit_files": volatile_audit_files,
            "environment_sensitive_files": environment_sensitive_files,
        },
        "files": {
            "processed": processed_path,
            "figures": figures_path,
            "reports": reports_path,
        },
        "notes": [
            "清单哈希覆盖已跟踪的 processed 表、图及文档；不包含清单自身、源代码和未分发的原始快照。",
            "data/raw 与 RQ4 独立工作目录均不入库；重新采集得到的是新快照，不是对本冻结输入的复原。",
            "C_start/C_end 是原始数据快照的观察覆盖元数据；排序与哈希统一按工作区字节和 LF 计算。",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="校验并冻结入库交付物的 MANIFEST.json")
    parser.add_argument(
        "--out",
        default=str(ROOT / MANIFEST_FILENAME),
        help="输出路径（默认：仓库根 MANIFEST.json）",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="只检查现有清单是否与当前入库交付物一致，不写入",
    )
    parser.add_argument(
        "--from-raw",
        action="store_true",
        help="兼容旧流程：要求完整 raw 并据此生成清单，不能用于当前无 raw 的公开检出",
    )
    args = parser.parse_args()

    bootstrap()
    if args.from_raw and args.check:
        raise SystemExit("--from-raw 与 --check 不能同时使用")
    # raw/processed 始终相对仓库根解析，--out 只决定清单写到哪里。
    manifest = build_snapshot_manifest(ROOT) if args.from_raw else build_deliverable_manifest(ROOT)
    text = render_manifest(manifest)
    out = Path(args.out)

    if args.check:
        if not out.exists():
            raise SystemExit(f"缺少 {out}，先运行 python -m scripts.freeze_snapshot")
        if out.read_text(encoding="utf-8") != text:
            raise SystemExit("MANIFEST.json 与当前数据不一致，请重新生成并检查差异")
        print(f"清单一致：{out}")
        return 0

    out.write_text(text, encoding="utf-8", newline="\n")
    print(
        f"快照 {manifest['snapshot_id']}：issue {manifest['counts']['issues']}，"
        f"PR {manifest['counts']['pull_requests']}，tag {manifest['counts']['git_tags']}，"
        f"commit {manifest['counts']['git_commits']}"
    )
    print(f"时间覆盖 {manifest['coverage']['interval']}："
          f"{manifest['coverage']['C_start']} → {manifest['coverage']['C_end']}")
    print(f"已写入 {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
