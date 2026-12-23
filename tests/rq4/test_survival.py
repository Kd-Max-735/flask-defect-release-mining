import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd

from analysis.rq4.survival import load_cohort, summarize


class SurvivalTest(unittest.TestCase):
    def test_manual_kaplan_meier_with_event_and_censor(self):
        cohort = pd.DataFrame(
            {
                "duration_days": [10.0, 20.0, 30.0],
                "event_observed": [1, 0, 1],
                "lifecycle_status": [
                    "observed_release",
                    "right_censored_unreleased",
                    "observed_release",
                ],
                "time_to_fix": [4.0, None, 6.0],
                "release_wait": [6.0, None, 24.0],
            }
        )
        summary = summarize(cohort, "2026-12-15T13:27:15+00:00")
        self.assertEqual(summary["event_count"], 2)
        self.assertEqual(summary["right_censored_count"], 1)
        self.assertAlmostEqual(summary["km_at_days"]["7"]["survival_probability"], 1.0)
        self.assertAlmostEqual(summary["km_at_days"]["30"]["survival_probability"], 0.0)
        self.assertAlmostEqual(summary["published_issue_release_days"]["mean"], 20.0)
        probabilities = [
            point["survival_probability"] for point in summary["km_at_days"].values()
        ]
        self.assertEqual(probabilities, sorted(probabilities, reverse=True))
        self.assertTrue(all(0 <= probability <= 1 for probability in probabilities))
        self.assertEqual(summary["sample_count"], 3)
        self.assertEqual(summary["event_count"] + summary["right_censored_count"], 3)

    def test_median_is_not_reported_when_curve_stays_above_half(self):
        cohort = pd.DataFrame(
            {
                "duration_days": [10.0, 20.0],
                "event_observed": [0, 0],
                "lifecycle_status": ["right_censored_unreleased"] * 2,
                "time_to_fix": [None, None],
                "release_wait": [None, None],
            }
        )
        summary = summarize(cohort, "2026-12-15T13:27:15+00:00")
        self.assertIsNone(summary["km_median_days"])
        self.assertEqual(summary["km_median_status"], "not_estimable")

    def test_rejects_invalid_rows_and_keeps_only_classified_defects(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            lifecycle = root / "lifecycle.csv"
            issues = root / "issues.csv"
            pd.DataFrame(
                {
                    "issue_number": [1, 2, 3],
                    "lifecycle_status": ["observed_release", "right_censored_unreleased", "excluded_missing_data"],
                    "duration_days": [10, "bad", 12],
                    "event_observed": [1, 0, ""],
                    "time_to_fix": [4, "", ""],
                    "release_wait": [6, "", ""],
                }
            ).to_csv(lifecycle, index=False)
            pd.DataFrame(
                {"number": [1, 2, 3], "kind": ["issue", "issue", "pull_request"], "is_bug": [True, False, True]}
            ).to_csv(issues, index=False)
            cohort = load_cohort(lifecycle, issues)
            self.assertEqual(cohort["issue_number"].tolist(), [1])
            self.assertTrue(cohort["duration_days"].between(0, 10).all())


if __name__ == "__main__":
    unittest.main()
