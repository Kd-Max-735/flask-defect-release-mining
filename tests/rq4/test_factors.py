import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from analysis.rq4.factors import fit_model, load_baseline


class FactorAnalysisTests(unittest.TestCase):
    def test_baseline_uses_report_time_fields_and_excludes_outcomes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pd.DataFrame([{
                "issue_number": 1, "duration_days": 10, "event_observed": 1,
                "comments": 999, "closed_at": "2020-01-02", "release_wait": 4,
            }]).to_csv(root / "cohort.csv", index=False)
            pd.DataFrame([{
                "number": 1, "kind": "issue", "author_association": "MEMBER",
                "created_at": "2020-01-01T00:00:00Z",
            }]).to_csv(root / "issues.csv", index=False)
            pd.DataFrame([{
                "tag": "1.0", "creator_date": "2019-12-01T00:00:00Z", "is_release": 1,
            }]).to_csv(root / "tags.csv", index=False)
            baseline = load_baseline(root / "cohort.csv", root / "issues.csv", root / "tags.csv")
            self.assertEqual(baseline.loc[0, "created_year"], 2020)
            self.assertAlmostEqual(baseline.loc[0, "days_since_release"], 31)
            self.assertNotIn("comments", baseline.columns)
            self.assertNotIn("release_wait", baseline.columns)

    def test_model_hr_and_confidence_limits_match_coefficients(self):
        rows = pd.DataFrame({
            "duration_days": list(range(1, 25)),
            "event_observed": [1] * 20 + [0] * 4,
            "created_year": [2010 + (index % 8) for index in range(24)],
            "days_since_release": [2 + (index % 15) for index in range(24)],
        })
        model, fitted = fit_model(rows, ["created_year"])
        self.assertEqual(len(fitted), 24)
        effect = model.summary.loc["created_year"]
        self.assertAlmostEqual(effect["exp(coef)"], np.exp(effect["coef"]))
        self.assertLessEqual(effect["exp(coef) lower 95%"], effect["exp(coef)"])
        self.assertGreaterEqual(effect["exp(coef) upper 95%"], effect["exp(coef)"])


if __name__ == "__main__":
    unittest.main()
