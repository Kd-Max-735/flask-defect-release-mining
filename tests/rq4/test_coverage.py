"""Check coverage edge cases and reconcile the published RQ4 population."""

import unittest
from collections import Counter
from pathlib import Path

from analysis.rq4.coverage import audit_issues, coverage_tables, missing_evidence
from analysis.rq4.quality import rows_from

DATA = Path(__file__).resolve().parents[2] / "data" / "processed"
RQ4 = DATA / "rq4"


def issue(number, created_at="2024-06-01T00:00:00Z", kind="issue", is_bug="True"):
    return {"number": str(number), "kind": kind, "is_bug": is_bug, "created_at": created_at}


def link(number, status="linked"):
    return {"issue_number": str(number), "linkage_status": status}


def life(number, status="observed_release", event="1"):
    return {
        **link(number), "lifecycle_status": status, "event_observed": event, "duration_days": "10",
    }


def candidate(number, status):
    return {"issue_number": str(number), "candidate_status": status}


class CoverageTests(unittest.TestCase):
    def test_denominator_uses_utc_year_and_retains_right_censoring(self):
        issues = [
            issue(1, "2025-01-01T00:30:00+01:00"), issue(2, "2026-01-01T00:00:00Z"),
            issue(3, kind="pull_request"), issue(4, is_bug="False"),
        ]
        rows = [life(1), life(2, "right_censored_unreleased", "0")]
        audited, unmatched = audit_issues(issues, [link(1), link(2)], rows, rows)
        self.assertEqual(unmatched, [])
        screening, annual = coverage_tables(audited, 2026)
        self.assertEqual(sum(row["issue_count"] for row in screening), 2)
        self.assertEqual([row["report_year"] for row in annual], [2024, 2025, 2026])
        self.assertEqual([row["defect_count"] for row in annual], [1, 0, 1])
        self.assertEqual([row["cohort_fraction"] for row in annual], [1, None, 1])
        self.assertEqual(annual[-1]["incomplete_year"], 1)
        self.assertEqual(annual[-1]["right_censored_count"], 1)
        self.assertEqual(annual[-1]["released_count"], 0)

    def test_empty_population_has_no_denominator(self):
        screening, annual = coverage_tables([], 2026)
        self.assertTrue(all(row["fraction"] is None for row in screening))
        self.assertEqual(annual, [])
        self.assertTrue(all(row["fraction_of_missing_data"] is None for row in missing_evidence([], [])))

    def test_duplicate_keys_fail_in_each_one_to_one_table(self):
        inputs = [[issue(1)], [link(1)], [life(1)], [life(1)]]
        for index, source in enumerate(("issues.csv", "issue_fix_links.csv", "lifecycle.csv", "survival_cohort.csv")):
            with self.subTest(source=source), self.assertRaisesRegex(ValueError, rf"{source}.*重复"):
                duplicated = inputs.copy()
                duplicated[index] = inputs[index] * 2
                audit_issues(*duplicated)

    def test_missing_join_rows_are_retained_once(self):
        audited, unmatched = audit_issues([issue(1), issue(2), issue(3)], [link(1)], [life(2)], [])
        self.assertEqual([row["outcome"] for row in audited], ["unmatched"] * 3)
        self.assertEqual(
            [(row["missing_link"], row["missing_lifecycle"]) for row in unmatched],
            [(0, 1), (1, 0), (1, 1)],
        )

    def test_checks_lifecycle_status_and_cohort_membership(self):
        with self.assertRaisesRegex(ValueError, "非法关联状态"):
            audit_issues([issue(1)], [link(1, "typo")], [life(1)], [])
        with self.assertRaisesRegex(ValueError, "非法生命周期"):
            audit_issues([issue(1)], [link(1)], [life(1, "typo")], [])
        with self.assertRaisesRegex(ValueError, r"缺少 \[1\]，多出 \[2\]"):
            audit_issues([issue(1)], [link(1)], [life(1)], [life(2)])
        with self.assertRaisesRegex(ValueError, "非法发布或删失状态"):
            audit_issues([issue(1)], [link(1)], [life(1, "right_censored_unreleased", "1")], [])
        with self.assertRaisesRegex(ValueError, "事件或观察时长不一致"):
            audit_issues([issue(1)], [link(1)], [life(1)], [life(1, "right_censored_unreleased", "0")])

    def test_candidate_status_counts_unique_issues_and_retains_overlap(self):
        audited = [{"issue_number": 1, "outcome": "missing_data"}, {"issue_number": 2, "outcome": "unlinked"}]
        candidates = [
            candidate(1, "pr_details_missing"), candidate(1, "pr_details_missing"),
            candidate(1, "pr_not_merged"), candidate(2, "pr_not_merged"),
        ]
        counts = {row["candidate_status"]: row["issue_count"] for row in missing_evidence(audited, candidates)}
        self.assertEqual(counts["pr_details_missing"], 1)
        self.assertEqual(counts["pr_not_merged"], 1)
        self.assertEqual(counts["any_unverified_status"], 1)
        self.assertEqual(counts["multiple_unverified_statuses"], 1)
        with self.assertRaisesRegex(ValueError, "缺少未验证候选"):
            missing_evidence(audited, candidates[-1:])

    def test_reconciles_committed_frozen_snapshot(self):
        cohort = list(rows_from(RQ4 / "survival_cohort.csv"))
        audited, unmatched = audit_issues(
            rows_from(DATA / "issues.csv"), rows_from(RQ4 / "issue_fix_links.csv"),
            rows_from(RQ4 / "lifecycle.csv"), cohort,
        )
        self.assertEqual(unmatched, [])
        self.assertEqual(len(audited), 638)
        self.assertEqual(Counter(row["outcome"] for row in audited), {
            "observed_release": 61, "right_censored_unreleased": 3, "missing_data": 521,
            "unlinked": 20, "reopened": 22, "ambiguous": 10, "unverified_candidate": 1,
        })
        screening, annual = coverage_tables(audited, 2026)
        self.assertEqual(sum(row["defect_count"] for row in annual), 638)
        self.assertEqual(sum(row["cohort_count"] for row in annual), 64)
        self.assertAlmostEqual(64 / 638, 0.10031348)
        for row in screening:
            year_field = {
                "observed_release": "released_count", "right_censored_unreleased": "right_censored_count",
            }.get(row["outcome"], row["outcome"])
            self.assertEqual(sum(year[year_field] for year in annual), row["issue_count"])
        self.assertSetEqual(
            {row["issue_number"] for row in audited if row["outcome"] in {
                "observed_release", "right_censored_unreleased",
            }},
            {int(row["issue_number"]) for row in cohort},
        )
