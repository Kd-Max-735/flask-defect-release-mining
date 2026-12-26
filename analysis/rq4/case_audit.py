"""从冻结证据独立核验版本映射，并导出可回查的 RQ4 案例。"""

from __future__ import annotations

import argparse
import json
import math
import re
from collections import defaultdict
from pathlib import Path

from analysis.rq4.coverage import EVENTS, release_event, unique_issues
from analysis.rq4.lifecycle import days, observation_end
from analysis.rq4.linkage import COMMIT_CLOSING_RE, SHA_RE
from analysis.rq4.quality import rows_from, utc
from analysis.rq4.release import _git, _tag_time
from scripts.config import PROCESSED, RELEASE_TAG_RE

UPSTREAM = "https://github.com/pallets/flask"
MERGED_PR = "merged_pr_closes_issue"
CASE_RULES = (
    ("published", 24), ("right_censored", 6071), ("missing_sha", 33), ("published_merged_pr", None),
)


def verify_outcome(row: dict, released, cutoff) -> None:
    status = row["lifecycle_status"]
    if status not in EVENTS:
        if row["event_observed"] or row["duration_days"]:
            raise ValueError("排除案例含有观察事件")
        return
    observed = int(released is not None and released <= cutoff)
    release_event(row, int(row["issue_number"]))
    expected = days(utc(row["created_at"]), released if observed else cutoff)
    if str(observed) != row["event_observed"] or not math.isclose(float(row["duration_days"]), expected):
        raise ValueError(f"Issue #{row['issue_number']}：事件或观察时长不一致")


def verify_git(git_dir: Path, sha: str, tags: dict, fix_time):
    if not SHA_RE.fullmatch(sha):
        raise ValueError("非法修复 SHA")
    _git(git_dir, "cat-file", "-e", f"{sha}^{{commit}}")
    actual_time = utc(_git(git_dir, "show", "-s", "--format=%cI", sha))
    if actual_time != fix_time:
        raise ValueError(f"{sha} 的提交时间与冻结记录不一致")
    releases = []
    for name in _git(git_dir, "tag", "--contains", sha).splitlines():
        if not re.fullmatch(RELEASE_TAG_RE, name):
            continue
        tag = tags[name]
        if _git(git_dir, "rev-parse", f"refs/tags/{name}^{{commit}}") != tag["target_sha"]:
            raise ValueError(f"正式标签 {name} 的目标与快照不一致")
        timestamp, origin = _tag_time(tag)
        format_key = "taggerdate" if origin == "tagger_date" else "creatordate"
        actual_timestamp = utc(_git(
            git_dir, "for-each-ref", f"--format=%({format_key}:iso-strict)", f"refs/tags/{name}",
        ))
        if timestamp is None or actual_timestamp != timestamp:
            raise ValueError(f"正式标签 {name} 的时间与快照不一致")
        if timestamp >= fix_time:
            releases.append((timestamp, name, origin))
    return min(releases, default=(None, "", ""))


def run(work: Path, issues_path: Path, input_dir: Path) -> dict:
    cohort = unique_issues(rows_from(input_dir / "survival_cohort.csv"), "issue_number", "队列")
    links = unique_issues(rows_from(input_dir / "issue_fix_links.csv"), "issue_number", "关联表")
    life = unique_issues(rows_from(input_dir / "lifecycle.csv"), "issue_number", "生命周期")
    mapping = unique_issues(rows_from(input_dir / "issue_release_mapping.csv"), "issue_number", "版本映射")
    classified = unique_issues(rows_from(issues_path), "number", "分类表")
    defects = {n for n, row in classified.items() if row["kind"] == "issue" and row["is_bug"].lower() == "true"}
    candidates = defaultdict(list)
    for row in rows_from(input_dir / "issue_fix_candidates.csv"):
        candidates[int(row["issue_number"])].append(row)
    published = {n for n in cohort if cohort[n]["event_observed"] == "1"}
    eligible = {
        "published": published,
        "right_censored": cohort.keys() - published,
        "missing_sha": {
            n for n, row in links.items() if row["linkage_status"] == "missing_data" and not row["fix_sha"]
            and any(c["candidate_status"] == "invalid_or_missing_sha" for c in candidates[n])
        },
        "published_merged_pr": {n for n in published if links[n]["evidence_type"] == MERGED_PR},
    }
    selections = {
        category: preferred if preferred in eligible[category] else min(eligible[category], default=None)
        for category, preferred in CASE_RULES
    }
    frozen_issues = {row["number"]: row for row in rows_from(work / "issues.jsonl") if "pull_request" not in row}
    timeline = {row["issue"]: row["events"] for row in rows_from(work / "timeline.jsonl")}
    prs = {row["number"]: row for row in rows_from(work / "pull_requests.jsonl")}
    tags = {row["tag"]: row for row in rows_from(work / "git_tags.csv")}
    cutoff, _ = observation_end(work)
    git_dir = work / "upstream"
    checked = {}
    for number, row in cohort.items():
        source = life[number]
        for key in ("fix_sha", "fix_time", "first_release", "release_time", "created_at", "observation_end"):
            if row[key] != source[key]:
                raise ValueError(f"Issue #{number}：队列与生命周期的 {key} 不一致")
        link = links[number]
        sha, fix_time = row["fix_sha"], utc(row["fix_time"])
        if number not in defects or sha != link["fix_sha"] or fix_time != utc(link["fix_time"]):
            raise ValueError(f"Issue #{number}：缺陷分类或修复联表不一致")
        if utc(row["observation_end"]) != cutoff:
            raise ValueError(f"Issue #{number}：共同截止时间不一致")
        released, tag, origin = verify_git(git_dir, sha, tags, fix_time)
        if (released, tag, origin) != (
            utc(row["release_time"]), row["first_release"], mapping[number]["tag_time_source"],
        ):
            raise ValueError(f"Issue #{number}：独立 Git 检查与版本映射不一致")
        verify_outcome(row, released, cutoff)
        checked[number] = (released, tag, origin)

    cases = []
    for category, preferred in CASE_RULES:
        number = selections[category]
        if number is None:
            cases.append({"category": category, "preferred_issue": preferred, "status": "no_eligible_case"})
            continue
        row, link, issue = life[number], links[number], frozen_issues[number]
        for key in ("created_at", "closed_at"):
            if utc(issue.get(key)) != utc(row[key]):
                raise ValueError(f"Issue #{number}：冻结 Issue 的 {key} 不一致")
        _, tag, origin = checked.get(number, (None, "", ""))
        sha = link["fix_sha"]
        pr_number = int(link["pr_number"]) if link["pr_number"] else None
        events = [
            {key: event.get(key) for key in ("event", "created_at", "commit_id", "source_number", "source_url")}
            for event in timeline[number]
            if event["event"] in {"closed", "reopened"} or (pr_number and event.get("source_number") == pr_number)
        ]
        commit_subject = _git(git_dir, "show", "-s", "--format=%s", sha) if sha else ""
        if link["evidence_type"] == MERGED_PR:
            pr = prs[pr_number]
            if (pr["base_repo"] != "pallets/flask" or not pr["merged_at"] or pr["merge_commit_sha"] != sha
                    or number not in pr["closes_issue_numbers"]
                    or not any(event["source_number"] == pr_number for event in events)):
                raise ValueError(f"Issue #{number}：冻结 PR 关闭证据不完整")
        elif link["evidence_type"] == "commit_message_closes_issue":
            if str(number) not in COMMIT_CLOSING_RE.findall(commit_subject):
                raise ValueError(f"Issue #{number}：冻结提交主题缺乏关闭证据")
        elif link["evidence_type"] == "timeline_closed_commit":
            if not any(event["event"] == "closed" and event["commit_id"] == sha for event in events):
                raise ValueError(f"Issue #{number}：冻结 Timeline 缺乏关闭证据")
        if category == "missing_sha" and not any(
            event["event"] == "closed" and not event["commit_id"] for event in events
        ):
            raise ValueError(f"Issue #{number}：未找到缺少 SHA 的关闭事件")
        if number not in checked:
            verify_outcome(row, None, cutoff)
        cases.append({
            "category": category, "preferred_issue": preferred, "issue_number": number,
            "selection_reason": "preferred" if preferred == number else "smallest_eligible_issue_number",
            "rule_defined_defect": number in defects, "in_survival_cohort": number in cohort,
            "issue_url": f"{UPSTREAM}/issues/{number}", "issue_title": issue["title"],
            "pr_url": f"{UPSTREAM}/pull/{pr_number}" if pr_number else None,
            "commit_url": f"{UPSTREAM}/commit/{sha}" if sha else None,
            "tag_url": f"{UPSTREAM}/tree/{tag}" if tag else None,
            "tag_time_source": origin, "evidence_type": link["evidence_type"],
            "linkage_reason": link["reason"], "commit_subject": commit_subject,
            "timeline_evidence": events, "lifecycle": row,
        })
    return {
        "verified_cohort_count": len(checked), "observation_cutoff_utc": cutoff.isoformat(),
        "scope": "automated frozen-record and Git verification; fix semantics and package upload time are not determined",
        "cases": cases,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-dir", type=Path, required=True)
    parser.add_argument("--issues", type=Path, default=PROCESSED / "issues.csv")
    parser.add_argument("--input-dir", type=Path, default=PROCESSED / "rq4")
    parser.add_argument("--output-dir", type=Path, default=PROCESSED / "rq4")
    args = parser.parse_args()
    result = run(args.work_dir, args.issues, args.input_dir)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "case_audit.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
