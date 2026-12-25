from pathlib import Path
import sys
import unittest

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from analysis.rq2 import DefectReleasePipeline


class DefectReleasePipelineTest(unittest.TestCase):
    def test_label_rule_uses_explicit_bug_label(self) -> None:
        issue = {"title": "Add option", "description": "Enhancement", "labels": ["type::bug"]}
        self.assertEqual(DefectReleasePipeline.rule_label(issue), 1)

    def test_label_rule_rejects_feature_request(self) -> None:
        issue = {"title": "Add ARM support", "description": "New feature", "labels": ["type::feature"]}
        self.assertEqual(DefectReleasePipeline.rule_label(issue), 0)

    def test_kappa_perfect_agreement(self) -> None:
        result = DefectReleasePipeline.cohen_kappa([1, 1, 0, 0], [1, 1, 0, 0])
        self.assertEqual(result["kappa"], 1.0)
        self.assertEqual(result["observed_agreement"], 1.0)

    def test_kappa_known_value(self) -> None:
        result = DefectReleasePipeline.cohen_kappa(np.array([1, 1, 0, 0]), np.array([1, 0, 1, 0]))
        self.assertAlmostEqual(result["kappa"], 0.0)

    def test_binary_metrics(self) -> None:
        result = DefectReleasePipeline.binary_metrics([1, 1, 0, 0], [1, 0, 1, 0])
        self.assertEqual(result["tp"], 1)
        self.assertEqual(result["fp"], 1)
        self.assertAlmostEqual(result["accuracy"], 0.5)

    def test_release_events_group_and_skip_overlaps(self) -> None:
        releases = [
            {"tag_name": "v1.0.0", "released_at": "2024-02-01T10:00:00Z"},
            {"tag_name": "v1.0.1", "released_at": "2024-02-01T12:00:00Z"},
            {"tag_name": "v1.1.0-rc1", "released_at": "2024-03-01T00:00:00Z"},
            {"tag_name": "v1.1.0", "released_at": "2024-02-10T00:00:00Z"},
        ]
        events = DefectReleasePipeline.release_events(releases, start="2024-01-01", end="2024-05-01")
        self.assertEqual(len(events), 1)
        self.assertEqual(events.iloc[0]["tags"], "v1.0.0;v1.0.1")

    def test_build_windows_and_effect(self) -> None:
        events = pd.DataFrame(
            [{"event_id": 1, "release_day": pd.Timestamp("2024-02-01", tz="UTC"), "tags": "v1.0.0", "window_days": 14}]
        )
        issues = pd.DataFrame(
            {
                "created_at": ["2024-01-20T00:00:00Z", "2024-02-03T00:00:00Z", "2024-02-04T00:00:00Z"],
                "defect": [1, 1, 1],
            }
        )
        windows, daily = DefectReleasePipeline.build_windows(events, issues)
        self.assertEqual(windows.iloc[0]["defects_pre"], 1)
        self.assertEqual(windows.iloc[0]["defects_post"], 2)
        self.assertEqual(len(daily), 28)
        effect = DefectReleasePipeline.release_effect(windows)
        self.assertEqual(effect["defects_pre"], 1)
        self.assertEqual(effect["defects_post"], 2)


if __name__ == "__main__":
    unittest.main()