"""RQ2 数据流程审计的计数与筛选边界测试。"""

import unittest

import pandas as pd

from analysis.rq2_data_audit import DataFlowInputError, FLOW_COLUMNS, build_rq2_data_flow


class Rq2DataFlowTests(unittest.TestCase):
    def _inputs(self):
        issues = pd.DataFrame(
            [
                {"kind": "issue", "label_count": 1, "is_bug_label": True,
                 "is_bug_keyword": False, "is_bug": True},
                {"kind": "issue", "label_count": 0, "is_bug_label": False,
                 "is_bug_keyword": True, "is_bug": True},
                {"kind": "issue", "label_count": 1, "is_bug_label": False,
                 "is_bug_keyword": False, "is_bug": False},
                {"kind": "pr", "label_count": 0, "is_bug_label": False,
                 "is_bug_keyword": True, "is_bug": True},
            ]
        )
        inventory = pd.DataFrame(
            {
                "tag": ["0.1", "1.0.0", "1.1.0"],
                "release_date": ["2014-01-01T00:00:00Z", "2020-01-01T00:00:00Z", "2021-01-01T00:00:00Z"],
            }
        )
        diagnostics = pd.DataFrame(
            [
                {"tag": "1.0.0", "window_complete": True, "coverage_complete": True,
                 "overlaps_any": True, "low_baseline": False, "greedy_nonoverlap": True},
                {"tag": "1.1.0", "window_complete": True, "coverage_complete": True,
                 "overlaps_any": False, "low_baseline": True, "greedy_nonoverlap": False},
            ]
        )
        return issues, inventory, diagnostics

    def test_flow_separates_pr_rule_fallback_and_release_filters(self):
        issues, inventory, diagnostics = self._inputs()
        result = build_rq2_data_flow(issues, inventory, diagnostics)
        self.assertEqual(tuple(result.columns), FLOW_COLUMNS)
        lookup = result.set_index("step")
        self.assertEqual(lookup.loc["api_rows_all", "count"], 4)
        self.assertEqual(lookup.loc["pull_requests_excluded", "count"], 1)
        self.assertEqual(lookup.loc["issue_rows_retained", "count"], 3)
        self.assertEqual(lookup.loc["issues_with_any_label", "count"], 2)
        self.assertEqual(lookup.loc["rule_selected_bug_issues", "count"], 2)
        self.assertEqual(lookup.loc["rule_bugs_by_keyword_fallback", "count"], 1)
        self.assertEqual(lookup.loc["formal_releases_all", "count"], 3)
        self.assertEqual(lookup.loc["releases_before_analysis_start", "count"], 1)
        self.assertEqual(lookup.loc["candidate_releases_since_2015", "count"], 2)
        self.assertEqual(lookup.loc["window_complete_releases", "count"], 2)
        self.assertEqual(lookup.loc["releases_overlapping_any", "count"], 1)
        self.assertEqual(lookup.loc["low_baseline_releases", "count"], 1)
        self.assertEqual(lookup.loc["greedy_nonoverlap_releases", "count"], 1)
        self.assertAlmostEqual(lookup.loc["pull_requests_excluded", "fraction"], 0.25)

    def test_missing_columns_are_rejected(self):
        issues, inventory, diagnostics = self._inputs()
        with self.assertRaises(DataFlowInputError):
            build_rq2_data_flow(issues.drop(columns=["is_bug"]), inventory, diagnostics)
        with self.assertRaises(DataFlowInputError):
            build_rq2_data_flow(issues, inventory, diagnostics.drop(columns=["low_baseline"]))


if __name__ == "__main__":
    unittest.main()
