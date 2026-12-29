"""Flask 缺陷规则一致性诊断测试。"""

import math
import unittest

import pandas as pd

from analysis.rq2_defect_audit import (
    DefectAuditInputError,
    binary_metrics,
    bootstrap_kappa_ci,
    cohen_kappa,
    defect_definition_masks,
    diagnose_flask_rule,
)


class DefectAuditMetricTests(unittest.TestCase):
    def test_binary_metrics_counts_are_explicit(self):
        result = binary_metrics([1, 1, 0, 0], [1, 0, 1, 0])
        self.assertEqual((result["tp"], result["fn"], result["fp"], result["tn"]), (1, 1, 1, 1))
        self.assertAlmostEqual(result["accuracy"], 0.5)
        self.assertAlmostEqual(result["precision"], 0.5)
        self.assertAlmostEqual(result["recall"], 0.5)
        self.assertAlmostEqual(result["specificity"], 0.5)
        self.assertAlmostEqual(result["f1"], 0.5)

    def test_kappa_is_one_for_identical_and_zero_for_independent_balanced(self):
        self.assertAlmostEqual(cohen_kappa([1, 1, 0, 0], [1, 1, 0, 0])["kappa"], 1.0)
        self.assertAlmostEqual(cohen_kappa([1, 1, 0, 0], [1, 0, 1, 0])["kappa"], 0.0)
        self.assertAlmostEqual(cohen_kappa([1, 0], [1, 0])["observed_agreement"], 1.0)

    def test_constant_labels_return_nan_kappa_not_zero(self):
        self.assertTrue(math.isnan(cohen_kappa([1, 1, 1], [1, 1, 1])["kappa"]))

    def test_bad_lengths_and_non_binary_values_raise(self):
        with self.assertRaises(DefectAuditInputError):
            cohen_kappa([1], [1, 0])
        with self.assertRaises(DefectAuditInputError):
            binary_metrics([1, 2], [1, 0])
        with self.assertRaises(DefectAuditInputError):
            bootstrap_kappa_ci([1], [1, 0])

    def test_kappa_bootstrap_interval_is_seeded_and_brackets_point(self):
        first = [1, 1, 0, 0, 1, 0, 1, 0, 1, 0]
        second = [1, 0, 0, 0, 1, 1, 1, 0, 1, 0]
        point = cohen_kappa(first, second)["kappa"]
        first_run = bootstrap_kappa_ci(first, second, n_bootstrap=500, seed=7)
        second_run = bootstrap_kappa_ci(first, second, n_bootstrap=500, seed=7)
        self.assertEqual(first_run, second_run)
        self.assertEqual(first_run["ci_status"], "estimable")
        self.assertLessEqual(first_run["ci_low"], point)
        self.assertGreaterEqual(first_run["ci_high"], point)
        constant = bootstrap_kappa_ci([1, 1], [1, 1], n_bootstrap=50)
        self.assertEqual(constant["ci_status"], "not_estimable")
        self.assertTrue(math.isnan(constant["ci_low"]))


class DefectAuditTableTests(unittest.TestCase):
    def _issues(self):
        return pd.DataFrame(
            {
                "kind": ["issue", "issue", "issue", "pr"],
                "label_count": [1, 1, 0, 1],
                "is_bug_label": [True, False, False, True],
                "is_bug_keyword": [True, True, True, True],
                "is_bug": [True, False, True, True],
            }
        )

    def test_diagnostic_separates_labeled_comparison_and_unlabeled_fallback(self):
        result = diagnose_flask_rule(self._issues())
        overall = result["overall"]
        self.assertEqual(overall["issue_count"], 3)
        self.assertEqual(overall["labeled_count"], 2)
        self.assertEqual(overall["unlabeled_count"], 1)
        self.assertAlmostEqual(overall["label_coverage"], 2 / 3)
        self.assertTrue(overall["is_bug_matches_label_when_labeled"])
        comparison = result["labeled_vs_keyword"]
        self.assertEqual((comparison["tp"], comparison["fp"], comparison["fn"], comparison["tn"]), (1, 1, 0, 0))
        self.assertAlmostEqual(comparison["kappa"], 0.0)

    def test_definition_masks_cover_union_intersection_and_shared_rule(self):
        masks = defect_definition_masks(self._issues())
        self.assertEqual(
            list(masks),
            ["shared_rule", "keyword_only", "label_only", "label_or_keyword", "label_and_keyword"],
        )
        self.assertEqual(masks["shared_rule"].tolist(), [True, False, True, True])
        self.assertEqual(masks["keyword_only"].tolist(), [True, True, True, True])
        self.assertEqual(masks["label_only"].tolist(), [True, False, False, True])
        self.assertEqual(masks["label_or_keyword"].tolist(), [True, True, True, True])
        self.assertEqual(masks["label_and_keyword"].tolist(), [True, False, False, True])

    def test_missing_columns_are_rejected(self):
        with self.assertRaises(DefectAuditInputError):
            diagnose_flask_rule(pd.DataFrame({"kind": ["issue"]}))
        with self.assertRaises(DefectAuditInputError):
            defect_definition_masks(pd.DataFrame({"is_bug": [True]}))


if __name__ == "__main__":
    unittest.main()
