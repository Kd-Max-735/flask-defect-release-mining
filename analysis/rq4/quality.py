"""读取 RQ4 快照并检查覆盖率、重复记录和时间字段。"""

from __future__ import annotations

import csv
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from scripts.config import RELEASE_TAG_RE


def utc(value) -> datetime | None:
    if not isinstance(value, str):
        return None
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed.astimezone(timezone.utc) if parsed.tzinfo is not None else None


def rows_from(path: Path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        if path.suffix == ".csv":
            reader = csv.DictReader(handle)
            for row in reader:
                if None in row or None in row.values():
                    raise ValueError(f"{path.name}:{reader.line_num}：CSV 列数不符")
                yield row
        else:
            for number, line in enumerate(handle, 1):
                try:
                    row = json.loads(line)
                    if not isinstance(row, dict):
                        raise ValueError("预期 JSON 对象")
                except ValueError as exc:
                    raise ValueError(f"{path.name}:{number}：{exc}") from exc
                yield row


def indexed(path: Path, key: str, valid):
    rows = list(rows_from(path))
    unique = {}
    for line, row in enumerate(rows, 2 if path.suffix == ".csv" else 1):
        value = row.get(key)
        if not valid(value):
            raise ValueError(f"{path.name}:{line}：缺少或无效的 {key}")
        unique.setdefault(value, row)
    return rows, unique


def positive_int(value) -> bool:
    return type(value) is int and value > 0


def read_issues(path: Path):
    return indexed(path, "number", positive_int)


def stats(rows, field: str, *, required=lambda row: True) -> dict:
    dates = []
    missing = invalid = 0
    for row in rows:
        value = row.get(field)
        if value in (None, ""):
            missing += bool(required(row))
        elif (parsed := utc(value)) is None:
            invalid += 1
        else:
            dates.append(parsed)
    return {
        "missing_required": missing,
        "invalid": invalid,
        "earliest": min(dates).isoformat() if dates else None,
        "latest": max(dates).isoformat() if dates else None,
    }


def summarize(work: Path) -> tuple[dict, dict]:
    raw, unique = read_issues(work / "issues.jsonl")
    issue = [row for row in unique.values() if "pull_request" not in row]
    pr = [row for row in unique.values() if "pull_request" in row]
    issue_numbers = {row["number"] for row in issue}
    raw_commits, commits = indexed(
        work / "git_commits.csv", "sha",
        lambda value: isinstance(value, str) and re.fullmatch(r"[0-9a-f]{40}", value),
    )
    raw_tags, tags = indexed(work / "git_tags.csv", "tag", lambda value: bool(value))
    releases = [row for name, row in tags.items() if re.fullmatch(RELEASE_TAG_RE, name)]
    issue_snapshot = json.loads((work / "issues_snapshot.json").read_text(encoding="utf-8"))
    git = json.loads((work / "git_meta.json").read_text(encoding="utf-8"))

    timeline = work / "timeline.jsonl"
    timeline_raw, timelines = indexed(timeline, "issue", positive_int) if timeline.exists() else ([], {})
    checkpoint_dir = work / "timeline-checkpoints"
    for checkpoint in checkpoint_dir.glob("[0-9]*.json"):
        row = json.loads(checkpoint.read_text(encoding="utf-8"))
        if not isinstance(row, dict) or checkpoint.stem != str(row.get("issue")) or not positive_int(row["issue"]):
            raise ValueError(f"{checkpoint.name}：无效的 Timeline 检查点")
        timelines[row["issue"]] = row
    covered = issue_numbers & timelines.keys()
    events = []
    timeline_dates = []
    for number, row in timelines.items():
        if not isinstance(row.get("events"), list) or any(
            not isinstance(event, dict) or not isinstance(event.get("event"), str)
            for event in row["events"]
        ):
            raise ValueError(f"timeline.jsonl：#{number} 的 events 无效")
        if number in covered:
            events.extend(row["events"])
            timeline_dates.append(row)
    timeline_full = bool(issue_snapshot.get("completed_at") and issue_numbers) and covered == issue_numbers
    missing_parents_field = sum(row.get("parents") is None for row in commits.values())
    missing_message_field = sum(
        row.get("message") in (None, "") for row in commits.values()
    )
    parent_gaps = {sha for row in commits.values() for sha in (row.get("parents") or "").split()} - commits.keys()
    tag_gaps = {row.get("target_sha") for row in tags.values()} - commits.keys()
    git_full = (
        git.get("shallow") is False and git.get("fsck_passed") is True
        and git.get("head_sha") in commits and git.get("commit_count") == len(commits)
        and git.get("tag_count") == len(tags)
        and not missing_parents_field and not missing_message_field
        and not parent_gaps and not tag_gaps
    )
    manifest = {
        "upstream": "pallets/flask",
        "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "issues": issue_snapshot,
        "git": git,
        "timeline": {
            "scope": "issues_only",
            "complete": timeline_full,
            "target_count": len(issue_numbers),
            "covered_count": len(covered),
            "collection_range": stats(timeline_dates, "collected_at"),
        },
        "files": [
            "issues.jsonl", "issues_snapshot.json", "git_commits.csv", "git_tags.csv",
            "git_meta.json", "upstream/", "quality.json", "timeline-checkpoints/", "cache/",
            *(["timeline.jsonl"] if timeline.exists() else []),
        ],
    }
    quality = {
        "issue_list_complete": bool(issue_snapshot.get("completed_at")),
        "issues_prs": {
            "rows": len(raw),
            "raw_issues": sum("pull_request" not in row for row in raw),
            "raw_prs": sum("pull_request" in row for row in raw),
            "issues": len(issue),
            "prs": len(pr),
            "duplicate_numbers": len(raw) - len(unique),
            "missing_or_invalid_state": sum(row.get("state") not in ("open", "closed") for row in unique.values()),
            "missing_or_invalid_labels": sum(not isinstance(row.get("labels"), list) for row in unique.values()),
            "created_at": stats(unique.values(), "created_at"),
            "closed_at": stats(unique.values(), "closed_at", required=lambda row: row.get("state") == "closed"),
        },
        "commits": {
            "unique": len(commits),
            "duplicate_shas": len(raw_commits) - len(commits),
            "missing_parents_field": missing_parents_field,
            "missing_message_field": missing_message_field,
            "committed_at": stats(commits.values(), "committed_at"),
            "authored_at": stats(commits.values(), "authored_at"),
        },
        "tags": {
            "unique": len(tags),
            "duplicate_names": len(raw_tags) - len(tags),
            "formal_releases": len(releases),
            "kinds": dict(Counter(row.get("kind") or "unknown" for row in tags.values())),
            "creator_date": stats(tags.values(), "creator_date"),
            "tagger_date": stats(tags.values(), "tagger_date", required=lambda row: row.get("kind") == "annotated"),
            "release_date": stats(releases, "creator_date"),
        },
        "git_history": {
            "complete": git_full, "head": git.get("head_sha"),
            "missing_parent_shas": len(parent_gaps), "missing_tag_target_shas": len(tag_gaps),
        },
        "timeline": {
            "complete": timeline_full,
            "covered": len(covered),
            "targets_in_issue_list": len(issue_numbers),
            "coverage": len(covered) / len(issue_numbers) if issue_numbers else None,
            "missing": len(issue_numbers - covered),
            "outside_issue_targets": len(timelines.keys() - issue_numbers),
            "duplicate_issues": len(timeline_raw) - len({row["issue"] for row in timeline_raw}),
            "events_by_type": dict(sorted(Counter(row["event"] for row in events).items())),
            "event_created_at": stats(events, "created_at", required=lambda row: row["event"] != "committed"),
            "closed_events_with_commit": sum(row["event"] == "closed" and bool(row.get("commit_id")) for row in events),
        },
        "examples": {
            "issue_numbers": sorted(issue_numbers)[:3],
            "pr_numbers": sorted(row["number"] for row in pr)[:3],
            "timeline_issues": sorted(covered)[:3],
            "release_tags": [row["tag"] for row in releases[:3]],
            "commit_sha": list(commits)[:3],
        },
    }
    return manifest, quality
