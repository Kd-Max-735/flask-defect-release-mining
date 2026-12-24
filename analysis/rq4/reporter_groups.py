"""按冻结分类表的 Issue 上报者身份统计覆盖率和事件数。"""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

from analysis.rq4.coverage import fraction, release_event, unique_issues, write_table
from analysis.rq4.quality import rows_from
from scripts.build_dataset import CORE_ASSOCIATIONS
from scripts.config import PROCESSED

GROUPS = ("core", "other", "unknown")
KNOWN_ASSOCIATIONS = CORE_ASSOCIATIONS | {
    "CONTRIBUTOR", "FIRST_TIME_CONTRIBUTOR", "FIRST_TIMER", "MANNEQUIN", "NONE",
}
FIELDS = ("reporter_group", "defect_count", "cohort_count", "coverage_rate", "event_count", "censored_count")


def reporter_group(issue: dict) -> str:
    flag = (issue.get("is_core_author") or "").strip().lower()
    if flag not in {"", "true", "false"}:
        raise ValueError(f"非法 is_core_author：{flag!r}")
    association = (issue.get("author_association") or "").strip().upper()
    if not flag or association not in KNOWN_ASSOCIATIONS:
        return "unknown"
    if (flag == "true") != (association in CORE_ASSOCIATIONS):
        raise ValueError(f"Issue #{issue['number']}：身份字段不一致")
    return "core" if flag == "true" else "other"


def summarize(issues, cohort) -> list[dict]:
    indexed = unique_issues(issues, "number", "issues.csv")
    members = unique_issues(cohort, "issue_number", "survival_cohort.csv")
    groups = {}
    for number, issue in indexed.items():
        if issue["kind"] != "issue":
            continue
        flag = issue["is_bug"].strip().lower()
        if flag not in {"true", "false"}:
            raise ValueError(f"Issue #{number}：非法 is_bug")
        if flag == "true":
            groups[number] = reporter_group(issue)
    if extra := members.keys() - groups.keys():
        raise ValueError(f"队列含有未匹配的规则缺陷：{sorted(extra)}")

    totals = Counter(groups.values())
    counts = Counter()
    observed = Counter()
    for number, member in members.items():
        release_event(member, number)
        group = groups[number]
        counts[group] += 1
        observed[group] += int(member["event_observed"])
    return [
        {
            "reporter_group": group, "defect_count": totals[group], "cohort_count": counts[group],
            "coverage_rate": fraction(counts[group], totals[group]), "event_count": observed[group],
            "censored_count": counts[group] - observed[group],
        }
        for group in GROUPS
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--issues", type=Path, default=PROCESSED / "issues.csv")
    parser.add_argument("--input-dir", type=Path, default=PROCESSED / "rq4")
    parser.add_argument("--output-dir", type=Path, default=PROCESSED / "rq4")
    args = parser.parse_args()
    rows = summarize(rows_from(args.issues), rows_from(args.input_dir / "survival_cohort.csv"))
    args.output_dir.mkdir(parents=True, exist_ok=True)
    write_table(args.output_dir / "reporter_groups.csv", rows, FIELDS)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
