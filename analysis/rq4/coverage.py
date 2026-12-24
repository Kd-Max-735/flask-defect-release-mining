"""核对 RQ4 缺陷筛选、缺失证据和按 UTC 上报年统计的覆盖率。"""

from __future__ import annotations

import argparse
import csv
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

from analysis.common import PALETTE, plt, setup
from analysis.rq4.quality import rows_from, utc
from scripts.config import FIGURES, PROCESSED

EVENTS = {"observed_release": "1", "right_censored_unreleased": "0"}
UNCONFIRMED = ("unlinked", "reopened", "ambiguous", "unverified_candidate", "issue_open")
LINK_STATES = {"linked", "missing_data", *UNCONFIRMED}
OTHER_EXCLUSIONS = ("excluded_invalid_data", "excluded_duplicate")
EXCLUSIONS = ("missing_data", *UNCONFIRMED, *OTHER_EXCLUSIONS, "unmatched")
OUTCOMES = (*EVENTS, *EXCLUSIONS)
LIFECYCLE_LINKS = {
    **dict.fromkeys(EVENTS, {"linked"}),
    "excluded_missing_data": {"missing_data", "missing_link_record"},
    "excluded_unconfirmed_fix": set(UNCONFIRMED),
    **dict.fromkeys(OTHER_EXCLUSIONS, LINK_STATES | {"missing_link_record"}),
}
UNVERIFIED = (
    "commit_from_external_repository",
    "invalid_or_missing_sha",
    "invalid_sha_format",
    "pr_details_missing",
    "pr_details_unavailable",
    "pr_not_merged",
    "pr_targets_external_repository",
    "sha_absent_from_upstream_history",
)


def issue_number(row: dict, key: str, source: str) -> int:
    value = row.get(key, "")
    if not value.isascii() or not value.isdecimal() or int(value) <= 0:
        raise ValueError(f"{source}：非法 Issue 编号 {value!r}")
    return int(value)


def unique_issues(rows, key: str, source: str) -> dict[int, dict]:
    result = {}
    for row in rows:
        number = issue_number(row, key, source)
        if number in result:
            raise ValueError(f"{source}：Issue #{number} 重复")
        result[number] = row
    return result


def release_event(row: dict, number: int) -> str:
    status = row["lifecycle_status"]
    event = row["event_observed"]
    if status not in EVENTS or event != EVENTS[status]:
        raise ValueError(f"Issue #{number}：非法发布或删失状态 {status!r}/{event!r}")
    try:
        duration = float(row["duration_days"])
    except ValueError as exc:
        raise ValueError(f"Issue #{number}：缺少有效观察时长") from exc
    if not math.isfinite(duration) or duration < 0:
        raise ValueError(f"Issue #{number}：非法观察时长 {duration}")
    return status


def audit_issues(issues, links, lifecycle, cohort) -> tuple[list[dict], list[dict]]:
    """以规则缺陷为左表，保留未匹配的缺陷并核对队列成员和事件。"""
    issues_by_id = unique_issues(issues, "number", "issues.csv")
    links_by_id = unique_issues(links, "issue_number", "issue_fix_links.csv")
    life_by_id = unique_issues(lifecycle, "issue_number", "lifecycle.csv")
    cohort_by_id = unique_issues(cohort, "issue_number", "survival_cohort.csv")

    for number, link in links_by_id.items():
        if link["linkage_status"] not in LINK_STATES:
            raise ValueError(f"Issue #{number}：非法关联状态 {link['linkage_status']!r}")
    for number, life in life_by_id.items():
        status = life["lifecycle_status"]
        if life["linkage_status"] not in LIFECYCLE_LINKS.get(status, ()):
            raise ValueError(f"Issue #{number}：非法生命周期/关联状态 {status!r}/{life['linkage_status']!r}")
        if status in EVENTS:
            release_event(life, number)
        elif life["event_observed"]:
            raise ValueError(f"Issue #{number}：排除行带有事件标志")

    audited, unmatched = [], []
    expected_cohort = {}
    for number, issue in issues_by_id.items():
        if issue["kind"] != "issue":
            continue
        bug_flag = issue["is_bug"].lower()
        if bug_flag not in {"true", "false"}:
            raise ValueError(f"Issue #{number}：非法 is_bug {issue['is_bug']!r}")
        if bug_flag == "false":
            continue
        created = utc(issue["created_at"])
        year = created.year if created else None
        link, life = links_by_id.get(number), life_by_id.get(number)
        if link is None or life is None:
            outcome = "unmatched"
            unmatched.append({
                "issue_number": number, "report_year": year,
                "missing_link": int(link is None), "missing_lifecycle": int(life is None),
            })
        else:
            linkage = link["linkage_status"]
            status = life["lifecycle_status"]
            if life["linkage_status"] != linkage:
                raise ValueError(f"Issue #{number}：关联表和生命周期表状态不一致")
            if status in EVENTS:
                outcome = status
                expected_cohort[number] = life
            else:
                outcome = status if status in OTHER_EXCLUSIONS else linkage
        audited.append({"issue_number": number, "report_year": year, "outcome": outcome})

    missing = sorted(expected_cohort.keys() - cohort_by_id.keys())
    unexpected = sorted(cohort_by_id.keys() - expected_cohort.keys())
    if missing or unexpected:
        raise ValueError(f"生存队列成员不一致，缺少 {missing}，多出 {unexpected}")
    for number, life in expected_cohort.items():
        member = cohort_by_id[number]
        status = release_event(member, number)
        if status != life["lifecycle_status"] or not math.isclose(
            float(member["duration_days"]), float(life["duration_days"]), rel_tol=1e-12
        ):
            raise ValueError(f"Issue #{number}：队列与生命周期的事件或观察时长不一致")
    return audited, unmatched


def fraction(count: int, total: int) -> float | None:
    return round(count / total, 8) if total else None


def coverage_tables(audited: list[dict], cutoff_year: int) -> tuple[list[dict], list[dict]]:
    totals = Counter(row["outcome"] for row in audited)
    screening = [
        {"outcome": outcome, "issue_count": totals[outcome], "fraction": fraction(totals[outcome], len(audited))}
        for outcome in OUTCOMES
    ]
    by_year = defaultdict(Counter)
    for row in audited:
        by_year[row["report_year"]][row["outcome"]] += 1

    known_years = sorted(year for year in by_year if year is not None)
    years = list(range(known_years[0], max(known_years[-1], cutoff_year) + 1)) if known_years else []
    if None in by_year:
        years.append(None)
    annual = []
    for year in years:
        counts = by_year[year]
        total = sum(counts.values())
        observed, censored = (counts[status] for status in EVENTS)
        annual.append({
            "report_year": year,
            "incomplete_year": int(year == cutoff_year) if year is not None else None,
            "defect_count": total,
            "cohort_count": observed + censored,
            "released_count": observed,
            "right_censored_count": censored,
            **{reason: counts[reason] for reason in EXCLUSIONS},
            "cohort_fraction": fraction(observed + censored, total),
        })
    return screening, annual


def missing_evidence(audited: list[dict], candidates) -> list[dict]:
    missing_ids = {row["issue_number"] for row in audited if row["outcome"] == "missing_data"}
    by_issue = defaultdict(set)
    for row in candidates:
        number = issue_number(row, "issue_number", "issue_fix_candidates.csv")
        status = row["candidate_status"]
        if status == "verified_upstream_commit":
            continue
        if status not in UNVERIFIED:
            raise ValueError(f"Issue #{number}：非法候选状态 {status!r}")
        if number in missing_ids:
            by_issue[number].add(status)

    missing_rows = sorted(missing_ids - by_issue.keys())
    if missing_rows:
        raise ValueError(f"missing_data 缺陷缺少未验证候选：{missing_rows}")
    counts = Counter(status for statuses in by_issue.values() for status in statuses)
    counts["any_unverified_status"] = len(by_issue)
    counts["multiple_unverified_statuses"] = sum(len(statuses) > 1 for statuses in by_issue.values())
    return [
        {"candidate_status": status, "issue_count": counts[status],
         "fraction_of_missing_data": fraction(counts[status], len(missing_ids))}
        for status in (*UNVERIFIED, "any_unverified_status", "multiple_unverified_statuses")
    ]


def save_figure(annual: list[dict], path: Path, cutoff_year: int) -> None:
    setup()
    years = [row["report_year"] for row in annual]
    labels = ["未知" if year is None else str(year) for year in years]
    labels = [f"{label}*" if year == cutoff_year else label for year, label in zip(years, labels)]
    positions = range(len(annual))
    fig, (counts, rates) = plt.subplots(2, 1, figsize=(11, 5.2), sharex=True, layout="constrained")
    counts.bar(positions, [row["defect_count"] for row in annual], color=PALETTE[0])
    percentages = [
        100 * row["cohort_fraction"] if row["cohort_fraction"] is not None else math.nan
        for row in annual
    ]
    rates.plot(positions, percentages, color=PALETTE[1], marker="o", linewidth=1.5, markersize=4)
    counts.set(ylabel="规则缺陷数（条）", ylim=(0, None))
    rates.set(ylabel="队列纳入比例（%）", xlabel="UTC 上报年", ylim=(0, None))
    rates.set_xticks(list(positions), labels)
    fig.suptitle("RQ4 规则缺陷年度分母与生存队列覆盖率")
    if cutoff_year in years:
        rates.set_xlabel(f"UTC 上报年（* {cutoff_year} 年随访截至共同观察截止）")
    fig.savefig(path)
    plt.close(fig)


def write_table(path: Path, rows: list[dict], fields) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--issues", type=Path, default=PROCESSED / "issues.csv")
    parser.add_argument("--input-dir", type=Path, default=PROCESSED / "rq4")
    parser.add_argument("--output-dir", type=Path, default=PROCESSED / "rq4")
    parser.add_argument("--figure-dir", type=Path, default=FIGURES / "rq4")
    args = parser.parse_args()
    source = args.input_dir
    summary = json.loads((source / "lifecycle_summary.json").read_text(encoding="utf-8"))
    cutoff = utc(summary["observation_end"]["timestamp"])
    if cutoff is None:
        raise ValueError("lifecycle_summary.json 缺少有效的共同观察截止")
    audited, unmatched = audit_issues(
        rows_from(args.issues),
        rows_from(source / "issue_fix_links.csv"),
        rows_from(source / "lifecycle.csv"),
        rows_from(source / "survival_cohort.csv"),
    )
    screening, annual = coverage_tables(audited, cutoff.year)
    evidence = missing_evidence(audited, rows_from(source / "issue_fix_candidates.csv"))
    args.output_dir.mkdir(parents=True, exist_ok=True)
    args.figure_dir.mkdir(parents=True, exist_ok=True)
    annual_fields = (
        "report_year", "incomplete_year", "defect_count", "cohort_count", "released_count",
        "right_censored_count", *EXCLUSIONS, "cohort_fraction",
    )
    write_table(args.output_dir / "coverage_screening.csv", screening, screening[0])
    write_table(args.output_dir / "coverage_by_year.csv", annual, annual_fields)
    write_table(args.output_dir / "coverage_missing_evidence.csv", evidence, evidence[0])
    write_table(args.output_dir / "coverage_unmatched.csv", unmatched,
                ("issue_number", "report_year", "missing_link", "missing_lifecycle"))
    save_figure(annual, args.figure_dir / "coverage_by_year.png", cutoff.year)
    cohort_count = sum(row["cohort_count"] for row in annual)
    print(f"共同观察截止 {cutoff.isoformat()}，队列 {cohort_count}/{len(audited)}，未匹配 {len(unmatched)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
