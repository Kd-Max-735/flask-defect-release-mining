from pathlib import Path
import sys
import unittest

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from analysis.rq2 import DefectReleasePipeline


class ValidationTest(unittest.TestCase):
    def test_stable_release(self) -> None:
        self.assertTrue(DefectReleasePipeline.stable_release({"tag_name": "v16.11.0"}))
        self.assertFalse(DefectReleasePipeline.stable_release({"tag_name": "v16.11.0-rc1"}))
        self.assertFalse(DefectReleasePipeline.stable_release({"tag_name": "16.11"}))

    def test_validate_annotations(self) -> None:
        sample = pd.DataFrame({"iid": [1, 2]})
        valid = pd.DataFrame({"iid": [1, 2], "label": [0, 1], "reason": ["咨询", "报错"]})
        DefectReleasePipeline.validate_annotations(valid, sample)
        invalid = valid.copy()
        invalid.loc[0, "label"] = 2
        with self.assertRaises(ValueError):
            DefectReleasePipeline.validate_annotations(invalid, sample)

    def test_empty_annotation_rejected(self) -> None:
        with self.assertRaises(ValueError):
            DefectReleasePipeline.cohen_kappa([], [])

    def test_rate_ratio_confidence_interval(self) -> None:
        windows = pd.DataFrame(
            {
                "defects_pre": [1, 2, 1],
                "defects_post": [2, 2, 3],
            }
        )
        result = DefectReleasePipeline.release_effect(windows)
        self.assertAlmostEqual(result["rate_ratio"], 7 / 4)
        self.assertLess(result["rate_ratio_ci_low"], result["rate_ratio"])
        self.assertGreater(result["rate_ratio_ci_high"], result["rate_ratio"])


if __name__ == "__main__":
    unittest.main()