"""Cross-check the published RQ4 tables without a local GitHub snapshot."""

import json
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from analysis.rq4.survival import load_cohort, summarize

DATA = Path(__file__).resolve().parents[2] / "data" / "processed" / "rq4"


def summary(name):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


class ReproductionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cohort = load_cohort(DATA / "lifecycle.csv", DATA.parent / "issues.csv")

    def test_linkage_and_followup(self):
        life = pd.read_csv(DATA / "lifecycle.csv")
        links = pd.read_csv(DATA / "issue_fix_links.csv")
        releases = pd.read_csv(DATA / "issue_release_mapping.csv")
        self.assertTrue(life.issue_number.is_unique)
        self.assertEqual(len(life), summary("linkage_summary.json")["population"])
        for table in (links, releases):
            self.assertCountEqual(life.issue_number, table.issue_number)
        self.assertEqual(life.lifecycle_status.value_counts().to_dict(),
                         summary("lifecycle_summary.json")["lifecycle_status_counts"])
        for row in self.cohort.itertuples():
            end = row.release_time if row.event_observed else row.observation_end
            self.assertEqual(bool(row.event_observed), pd.notna(row.first_release))
            self.assertLessEqual(pd.Timestamp(end), pd.Timestamp(row.observation_end))
            elapsed = (pd.Timestamp(end) - pd.Timestamp(row.created_at)).total_seconds()
            self.assertAlmostEqual(row.duration_days, elapsed / 86400)

    def test_reproduce_survival(self):
        expected = pd.read_csv(DATA / "survival_cohort.csv", dtype={"exclusion_reason": object})
        pd.testing.assert_frame_equal(self.cohort.reset_index(drop=True), expected)
        cutoff, = self.cohort.observation_end.unique()
        actual = summarize(self.cohort, cutoff)
        saved = summary("survival_summary.json")
        self.assertEqual(cutoff, saved["observation_cutoff_utc"])
        self.assertAlmostEqual(actual["km_median_days"], saved["km_median_days"])
        self.assertEqual(actual["km_at_days"].keys(), saved["km_at_days"].keys())
        for day, point in actual["km_at_days"].items():
            for key, value in point.items():
                np.testing.assert_allclose(value, saved["km_at_days"][day][key], atol=1e-10)

    def test_model_and_ast_denominators(self):
        model = summary("factor_summary.json")
        # #8 早于首个正式标签，没有“距上次正式发布”的协变量，Cox 完整案例少 1 条。
        self.assertEqual(model["sample_count"], len(self.cohort) - 1)
        self.assertEqual(model["event_count"], self.cohort.event_observed.sum() - 1)
        sensitivity = model["high_confidence_sensitivity"]
        self.assertEqual(sensitivity["sample_count"], model["sample_count"])
        self.assertEqual(sensitivity["event_count"], model["event_count"])
        ast = pd.read_csv(DATA / "ast_summary.csv")
        self.assertCountEqual(ast.issue_number, self.cohort.issue_number)
        self.assertTrue((ast.parsed_files + ast.parse_failed_files == ast.changed_python_files).all())
        stats = summary("ast_group_summary.json")
        for group, rows in ast.groupby("change_group"):
            self.assertEqual(stats[group]["n"], len(rows))
            self.assertEqual(stats[group]["events"], rows.event_observed.sum())
