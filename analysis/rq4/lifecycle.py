"""Build a reproducible RQ4 lifecycle dataset."""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from analysis.rq4.quality import rows_from, utc
from scripts.config import PROCESSED

SECONDS_PER_DAY = 86400
FIELDS = [
    "issue_number",
    "created_at",
    "closed_at",
    "fix_sha",
    "fix_time",
    "first_release",
    "release_time",
    "time_to_fix",
    "time_to_close",
    "time_to_release",
    "release_wait",
    "duration_days",
    "event_observed",
    "linkage_status",
    "lifecycle_status",
    "observation_end",
    "exclusion_reason",
]


def days(start: datetime, end: datetime) -> float:
    return (end - start).total_seconds() / SECONDS_PER_DAY


def observation_end(work: Path) -> tuple[datetime, dict]:
    manifest = json.loads((work / "MANIFEST.json").read_text(encoding="utf-8"))
    if manifest.get("timeline", {}).get("complete") is not True:
        raise ValueError("Timeline 快照不完整，不能生成生命周期表")
    git_meta = manifest.get("git", {})
    if git_meta.get("shallow") is not False or git_meta.get("fsck_passed") is not True:
        raise ValueError("Git 快照不完整，不能生成生命周期表")
    source = {
        "issue_snapshot_completed_at": utc(manifest.get("issues", {}).get("completed_at")),
        "git_snapshot_collected_at": utc(git_meta.get("collected_at")),
        "timeline_collection_latest": utc(
            manifest.get("timeline", {}).get("collection_range", {}).get("latest")
        ),
    }
    if any(value is None for value in source.values()):
        raise ValueError("MANIFEST.json 缺少有效的 Issue、Git 或 Timeline 快照时间")
    end = min(value for value in source.values() if value is not None)
    return end, {
        "timestamp": end.isoformat(),
        "timezone": "UTC",
        "rule": "采用 Issue、Git、Timeline 三类完整覆盖时间的最早值。",
        "source_timestamps": {key: value.isoformat() for key, value in source.items()},
    }


def build_lifecycle(
    issues: list[dict], links: list[dict], releases: list[dict], cutoff: datetime
) -> tuple[list[dict], dict]:
    issue_counts = Counter(row.get("number") for row in issues)
    link_counts = Counter(row.get("issue_number") for row in links)
    release_counts = Counter(row.get("issue_number") for row in releases)
    issue_by_id = {row["number"]: row for row in issues}
    link_by_id = {row["issue_number"]: row for row in links}
    release_by_id = {row["issue_number"]: row for row in releases}
    result = []
    exclusions = Counter()
    for number, issue in sorted(issue_by_id.items()):
        link = link_by_id.get(number, {})
        release = release_by_id.get(number, {})
        created, closed = utc(issue.get("created_at")), utc(issue.get("closed_at"))
        fixed, released = utc(link.get("fix_time")), utc(release.get("release_time"))
        linkage = link.get("linkage_status", "missing_link_record")
        reason, status, event, duration = "", "excluded_unconfirmed_fix", None, None
        if issue_counts[number] > 1 or link_counts[number] > 1 or release_counts[number] > 1:
            status, reason = "excluded_duplicate", "duplicate_issue_or_candidate_record"
        elif created is None:
            status, reason = "excluded_invalid_data", "missing_or_invalid_created_at"
        elif created > cutoff:
            status, reason = "excluded_invalid_data", "created_after_observation_end"
        elif closed and closed < created:
            status, reason = "excluded_invalid_data", "closed_before_created"
        elif linkage == "linked":
            if fixed is None:
                status, reason = "excluded_invalid_data", "linked_fix_time_missing_or_invalid"
            elif fixed < created:
                status, reason = "excluded_invalid_data", "fix_before_created"
            elif not release:
                status, reason = "excluded_invalid_data", "release_mapping_record_missing"
            elif release.get("release_status") == "published" and released is None:
                status, reason = (
                    "excluded_invalid_data",
                    "published_release_time_missing_or_invalid",
                )
            elif released and released < fixed:
                status, reason = "excluded_invalid_data", "release_before_fix"
            elif released and released < created:
                status, reason = "excluded_invalid_data", "release_before_created"
            elif release.get("release_status") == "published" and released <= cutoff:
                event, duration, status = 1, days(created, released), "observed_release"
            else:
                event, duration, status = 0, days(created, cutoff), "right_censored_unreleased"
                if released and released > cutoff:
                    reason = "release_after_observation_end"
        elif linkage in ("missing_data", "missing_link_record"):
            status, reason = "excluded_missing_data", "fix_linkage_data_missing"
        else:
            reason = f"fix_not_confirmed:{linkage}"
        if reason:
            exclusions[reason] += 1
        result.append(
            {
                "issue_number": number,
                "created_at": created.isoformat() if created else "",
                "closed_at": closed.isoformat() if closed else "",
                "fix_sha": link.get("fix_sha", ""),
                "fix_time": fixed.isoformat() if fixed else "",
                "first_release": release.get("first_release", ""),
                "release_time": released.isoformat() if released else "",
                "time_to_fix": days(created, fixed)
                if created and fixed and fixed >= created
                else None,
                "time_to_close": days(created, closed)
                if created and closed and closed >= created
                else None,
                "time_to_release": days(created, released)
                if event and created and released
                else None,
                "release_wait": days(fixed, released) if event and fixed and released else None,
                "duration_days": duration,
                "event_observed": event,
                "linkage_status": linkage,
                "lifecycle_status": status,
                "observation_end": cutoff.isoformat(),
                "exclusion_reason": reason,
            }
        )
    statuses = Counter(row["lifecycle_status"] for row in result)
    summary = {
        "input_issue_rows": len(issues),
        "unique_issues": len(result),
        "duplicate_issue_numbers": sum(count > 1 for count in issue_counts.values()),
        "confirmed_fix_count": sum(row["linkage_status"] == "linked" for row in result),
        "observed_release_count": statuses["observed_release"],
        "right_censored_count": statuses["right_censored_unreleased"],
        "excluded_count": sum(
            count for status, count in statuses.items() if status.startswith("excluded_")
        ),
        "lifecycle_status_counts": dict(sorted(statuses.items())),
        "exclusion_reasons": dict(sorted(exclusions.items())),
        "formal_defect_count": None,
        "formal_defect_status": "P2 正式缺陷编号清单尚未提供，本表为探索性非 PR Issue 范围。",
        "survival_population": "仅纳入唯一且修复提交已确认的 Issue，结果不能推广到全部缺陷。",
    }
    return result, summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, default=PROCESSED / "rq4")
    args = parser.parse_args()
    work = args.work_dir.resolve()
    issues = [row for row in rows_from(work / "issues.jsonl") if "pull_request" not in row]
    base = args.output_dir
    links = [
        {**row, "issue_number": int(row["issue_number"])}
        for row in rows_from(base / "issue_fix_links.csv")
    ]
    releases = [
        {**row, "issue_number": int(row["issue_number"])}
        for row in rows_from(base / "issue_release_mapping.csv")
    ]
    cutoff, source = observation_end(work)
    rows, summary = build_lifecycle(issues, links, releases, cutoff)
    with (base / "lifecycle.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    summary.update(
        {
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "upstream": "pallets/flask",
            "observation_end": source,
            "duration_unit": "days (elapsed seconds / 86400)",
            "reopen_policy": "closed_at uses the issue snapshot; linkage uses the selected post-reopen evidence where available.",
        }
    )
    summary_rows = [
        ("all_input_issues", summary["unique_issues"], "唯一非 PR Issue"),
        ("formal_defects", "", "P2 正式缺陷编号清单未提供"),
        ("confirmed_fix_links", summary["confirmed_fix_count"], "高可信且唯一的修复 SHA"),
        ("observed_releases", summary["observed_release_count"], "正式发布时间不晚于共同观察截止"),
        ("right_censored", summary["right_censored_count"], "确认修复但截止时未观察到正式发布"),
        (
            "excluded_missing_data",
            summary["lifecycle_status_counts"].get("excluded_missing_data", 0),
            "关联证据或数据缺失",
        ),
        (
            "excluded_unconfirmed_fix",
            summary["lifecycle_status_counts"].get("excluded_unconfirmed_fix", 0),
            "歧义、未关联或未验证候选",
        ),
        (
            "excluded_invalid_data",
            summary["lifecycle_status_counts"].get("excluded_invalid_data", 0),
            "时间或其他字段异常",
        ),
        (
            "excluded_duplicate",
            summary["lifecycle_status_counts"].get("excluded_duplicate", 0),
            "重复 Issue 或候选",
        ),
    ]
    with (base / "linkage_summary.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["metric", "count", "notes"])
        writer.writerows(summary_rows)
    (base / "lifecycle_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
