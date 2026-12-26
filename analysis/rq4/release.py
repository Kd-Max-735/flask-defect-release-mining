"""映射已验证的修复提交到最早包含它的正式 Flask 发布。"""

from __future__ import annotations

import argparse
import csv
import json
import re
import subprocess
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from analysis.rq4.quality import rows_from, utc
from scripts.config import PROCESSED, RELEASE_TAG_RE

SHA_RE = re.compile(r"^[0-9a-f]{40}$")
MAPPING_COLUMNS = [
    "issue_number", "fix_sha", "fix_time", "first_release", "release_time",
    "release_status", "tag_time_source", "candidate_count", "mapping_reason",
]
CANDIDATE_COLUMNS = [
    "issue_number", "fix_sha", "tag", "release_time", "tag_time_source",
    "target_sha", "status",
]


def _git(git_dir: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=git_dir, capture_output=True, text=True, check=False,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or f"git {' '.join(args)} failed")
    return result.stdout.strip()


def _tag_time(tag: dict) -> tuple[datetime | None, str]:
    if tag.get("kind") == "annotated" or tag.get("object_type") == "tag":
        return utc(tag.get("tagger_date")), "tagger_date"
    return utc(tag.get("creator_date")), "creator_date_commit_time_proxy"


def map_releases(links: list[dict], tags: list[dict], git_dir: Path) -> tuple[list[dict], list[dict]]:
    """按 Git 可达关系筛选正式 tag，并按可信发布时间排序。"""
    formal_tags = [tag for tag in tags if re.fullmatch(RELEASE_TAG_RE, str(tag.get("tag", "")))]
    reachable_by_tag: dict[str, set[str] | None] = {}
    for tag in formal_tags:
        target = str(tag.get("target_sha") or "").lower()
        try:
            reachable_by_tag[tag["tag"]] = (
                set(_git(git_dir, "rev-list", target).splitlines())
                if SHA_RE.fullmatch(target) else None
            )
        except RuntimeError:
            reachable_by_tag[tag["tag"]] = None

    mappings = []
    candidates = []
    for link in links:
        issue = int(link["issue_number"])
        fix_sha = str(link.get("fix_sha") or "").lower()
        fix_time = utc(link.get("fix_time"))
        fix_exists = bool(SHA_RE.fullmatch(fix_sha)) and subprocess.run(
            ["git", "cat-file", "-e", f"{fix_sha}^{{commit}}"],
            cwd=git_dir, capture_output=True, check=False,
        ).returncode == 0
        linkage_status = link.get("linkage_status")
        matching_tags = []
        issue_candidates = []
        candidate_tags = formal_tags if linkage_status == "linked" and fix_exists else []
        for tag in candidate_tags:
            name = tag["tag"]
            reachable = reachable_by_tag[name]
            tag_time, source = _tag_time(tag)
            if reachable is None:
                candidate_status = "invalid_tag"
            elif not fix_exists:
                candidate_status = "invalid_fix_sha"
            elif fix_sha not in reachable:
                continue
            elif tag_time is None:
                candidate_status = "invalid_tag_time"
            elif fix_time and tag_time < fix_time:
                candidate_status = "tag_before_fix"
            else:
                candidate_status = "contains_fix"
                matching_tags.append({"tag": name, "time": tag_time, "source": source})
            issue_candidates.append({
                "issue_number": issue, "fix_sha": fix_sha, "tag": name,
                "release_time": tag_time.isoformat() if tag_time else "",
                "tag_time_source": source, "target_sha": tag.get("target_sha", ""),
                "status": candidate_status,
            })

        selected = None
        if linkage_status == "ambiguous":
            status = "ambiguous_fix_commit"
            reason = "Issue 有多个不同的高可信修复提交，需先解决提交关联歧义。"
        elif linkage_status != "linked":
            status = {
                "unlinked": "no_fix_commit", "reopened": "issue_reopened",
                "missing_data": "fix_link_data_incomplete", "unverified_candidate": "fix_sha_unverified",
                "issue_open": "issue_open",
            }.get(linkage_status, "fix_link_not_confirmed")
            reason = f"修复提交关联状态为 {linkage_status or 'unknown'}，没有确定的可映射 SHA。"
        elif not SHA_RE.fullmatch(fix_sha):
            status = "invalid_fix_sha"
            reason = "已关联的修复 SHA 格式无效。"
        elif not fix_exists:
            status = "fix_sha_not_in_history"
            reason = "修复 SHA 格式有效，但不存在于当前 Flask 上游 Git 历史。"
        elif matching_tags:
            matching_tags.sort(key=lambda row: (row["time"], row["tag"]))
            selected = matching_tags[0]
            status = "published"
            reason = f"SHA 可从正式 tag {selected['tag']} 到达，且该 tag 的可信发布时间最早。"
        elif any(row["status"] == "tag_before_fix" for row in issue_candidates):
            status = "tag_before_fix"
            reason = "可达正式 tag 的发布时间均早于修复提交时间，未认定已发布。"
        elif any(row["status"].startswith("invalid_tag") for row in issue_candidates):
            status = "invalid_tag_data"
            reason = "快照中存在无法验证或无法确定发布时间的正式 tag。"
        else:
            status = "unreleased"
            reason = "完整 Flask Git 历史中没有正式 tag 包含该原始修复 SHA。"

        mappings.append({
            "issue_number": issue,
            "fix_sha": fix_sha if SHA_RE.fullmatch(fix_sha) else "",
            "fix_time": link.get("fix_time", ""),
            "first_release": selected["tag"] if selected else "",
            "release_time": selected["time"].isoformat() if selected else "",
            "release_status": status,
            "tag_time_source": selected["source"] if selected else "",
            "candidate_count": len(matching_tags),
            "mapping_reason": reason,
        })
        candidates.extend(issue_candidates)
    return mappings, candidates


def _write_csv(path: Path, rows: list[dict], columns: list[str]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-dir", type=Path, required=True, help="RQ4 独立快照目录")
    parser.add_argument("--output-dir", type=Path, default=PROCESSED / "rq4")
    args = parser.parse_args()
    work = args.work_dir.resolve()
    links = list(rows_from(args.output_dir / "issue_fix_links.csv"))
    tags = list(rows_from(work / "git_tags.csv"))
    mappings, candidates = map_releases(links, tags, work / "upstream")
    output = args.output_dir
    _write_csv(output / "issue_release_mapping.csv", mappings, MAPPING_COLUMNS)
    _write_csv(output / "release_candidates.csv", candidates, CANDIDATE_COLUMNS)
    status_counts = Counter(row["release_status"] for row in mappings)
    published = status_counts["published"]
    linked = sum(row.get("linkage_status") == "linked" for row in links)
    dates = [utc(row["release_time"]) for row in mappings if row["release_status"] == "published"]
    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "upstream": "pallets/flask",
        "issue_count": len(mappings),
        "confirmed_fix_commit_count": linked,
        "published_count": published,
        "unreleased_count": status_counts["unreleased"],
        "invalid_mapping_count": sum(
            count for status, count in status_counts.items()
            if status in {
                "invalid_fix_sha", "fix_sha_not_in_history", "invalid_tag_data", "tag_before_fix",
            }
        ),
        "release_coverage": published / linked if linked else None,
        "status_counts": dict(sorted(status_counts.items())),
        "tag_time_policy": {
            "annotated": "tagger_date (UTC)",
            "lightweight": "creator_date, the target commit time, used as a proxy (UTC)",
        },
        "earliest_mapped_release_time": min(dates).isoformat() if dates else None,
        "latest_mapped_release_time": max(dates).isoformat() if dates else None,
        "candidate_rows": len(candidates),
        "sample_mappings": [row for row in mappings if row["release_status"] == "published"][:5],
    }
    (output / "release_mapping_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
