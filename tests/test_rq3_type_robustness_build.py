"""D8 汇总与图表入口的契约/真实产物回归测试（R1–R5）。

真实产物测试只读取已入库的 ``data/processed/rq3_type_robustness*.csv``，
确认 7 个情景 × 6 行、主口径未被替换、退化 CI 与方向派生列自洽；不重跑慢 bootstrap。
"""

from __future__ import annotations

import importlib
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from analysis.release_types import RELEASE_TYPES
from analysis.rq3_release_bootstrap import (
    BOOTSTRAP_SEED,
    CI_LEVEL,
    CI_METHOD,
    N_BOOTSTRAP,
    bootstrap_inference,
)
from analysis.rq3_type_robustness import (
    ROBUSTNESS_COLUMNS,
    SCENARIO_ORDER,
    build_tidy_table,
)
from scripts.build_rq3_type_robustness import FINAL_COLUMNS, validate_final_table
from tests.test_rq3_type_robustness import median_fixture

ROOT = Path(__file__).resolve().parents[1]
PROCESSED = ROOT / "data" / "processed"


class TidyTablePrimaryFlagTests(unittest.TestCase):
    def test_main_marks_both_group_and_contrast_rows_as_primary_design(self):
        metrics = median_fixture()
        group_summary, contrasts = bootstrap_inference(metrics, n_bootstrap=120)
        table = build_tidy_table(group_summary, contrasts, scenario="main", n_bootstrap=120)
        self.assertEqual(tuple(table.columns), ROBUSTNESS_COLUMNS)
        self.assertEqual(int((table["row_type"] == "group").sum()), 3)
        self.assertEqual(int((table["row_type"] == "contrast").sum()), 3)
        # 关键回归：main 的 contrast 行也必须 is_primary_design=True（曾经只标了 group）。
        self.assertTrue(bool(table["is_primary_design"].all()))
        self.assertFalse(bool(table["replaces_main"].any()))
        self.assertTrue((table["estimator"] == "mean").all())
        self.assertTrue((table["classification"] == "shared").all())
        self.assertTrue((table["ci_seed"] == BOOTSTRAP_SEED).all())
        self.assertTrue((table["ci_n_bootstrap"] == 120).all())

    def test_preset_table_never_marks_primary_or_replacement(self):
        metrics = median_fixture()
        group_summary, contrasts = bootstrap_inference(metrics, n_bootstrap=120)
        table = build_tidy_table(group_summary, contrasts, scenario="R3_baseline_ge_1")
        self.assertFalse(bool(table["is_primary_design"].any()))
        self.assertFalse(bool(table["replaces_main"].any()))


class FinalRobustnessArtifactTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.table = pd.read_csv(PROCESSED / "rq3_type_robustness.csv", encoding="utf-8-sig")

    def test_final_table_has_all_presets_and_passes_validator(self):
        table = self.table.copy()
        self.assertEqual(tuple(table.columns), FINAL_COLUMNS)
        self.assertEqual(int(len(table)), 42)
        self.assertEqual(table["scenario"].drop_duplicates().tolist(), list(SCENARIO_ORDER))
        validate_final_table(table)
        self.assertEqual(
            table.loc[table["is_primary_design"], "scenario"].unique().tolist(), ["main"]
        )
        self.assertEqual(int((table["scenario"] == "main").sum()), 6)
        self.assertFalse(bool(table["replaces_main"].any()))
        self.assertEqual(sorted(table["preset"].unique().tolist()), ["R1", "R2", "R3", "R4", "R5", "main"])
        self.assertTrue((table["ci_seed"] == BOOTSTRAP_SEED).all())
        self.assertTrue((table["ci_n_bootstrap"] == N_BOOTSTRAP).all())
        self.assertTrue((table["ci_level"].astype(float) == CI_LEVEL).all())
        self.assertTrue((table["ci_method"] == CI_METHOD).all())
        for scenario in SCENARIO_ORDER:
            subset = table.loc[table["scenario"] == scenario]
            groups = subset.loc[subset["row_type"] == "group"]
            self.assertEqual(groups["kind"].tolist(), list(RELEASE_TYPES))
            self.assertEqual(int(subset["row_type"].eq("contrast").sum()), 3)

    def test_expected_sample_sizes_and_degenerate_ci_statuses(self):
        table = self.table.copy()
        groups = table.loc[table["row_type"] == "group"]
        totals = {
            scenario: int(groups.loc[groups["scenario"] == scenario, "n_releases"].sum())
            for scenario in SCENARIO_ORDER
        }
        self.assertEqual(
            totals,
            {
                "main": 44,
                "R1_median": 44,
                "R2_baseline_13": 40,
                "R2_baseline_52": 44,
                "R3_baseline_ge_1": 14,
                "R4_greedy_nonoverlap": 16,
                "R5_legacy_kind": 44,
            },
        )
        r2_13 = groups.loc[groups["scenario"] == "R2_baseline_13"].set_index("kind")["n_releases"]
        self.assertEqual(r2_13.to_dict(), {"major": 3, "minor": 6, "patch": 31})
        r5 = groups.loc[groups["scenario"] == "R5_legacy_kind"].set_index("kind")["n_releases"]
        self.assertEqual(r5.to_dict(), {"major": 3, "minor": 5, "patch": 36})
        for scenario in ("R3_baseline_ge_1", "R4_greedy_nonoverlap"):
            major = groups.loc[
                (groups["scenario"] == scenario) & (groups["kind"] == "major")
            ].iloc[0]
            self.assertEqual(int(major["n_releases"]), 1)
            self.assertEqual(str(major["ci_status"]), "single_release")
            self.assertTrue(pd.isna(major["delta_ci_low"]))
            self.assertTrue(pd.isna(major["delta_ci_high"]))
        # R1 中位数与 R5 旧分类的 minor−patch 点估计均为正，但 CI 含义不同。
        contrasts = table.loc[table["row_type"] == "contrast"].set_index(["scenario", "contrast"])
        self.assertEqual(
            str(contrasts.loc[("R1_median", "minor-patch"), "ci_vs_zero"]),
            "excludes_zero_positive",
        )
        self.assertEqual(
            str(contrasts.loc[("R5_legacy_kind", "minor-patch"), "ci_vs_zero"]),
            "excludes_zero_positive",
        )
        self.assertEqual(
            str(contrasts.loc[("R3_baseline_ge_1", "major-minor"), "ci_status"]),
            "single_release",
        )

    def test_validator_rejects_replaced_main_or_wrong_primary_flag(self):
        bad_replace = self.table.copy()
        mask = (bad_replace["scenario"] == "R1_median") & (bad_replace["row_type"] == "group")
        bad_replace.loc[mask, "replaces_main"] = True
        with self.assertRaises(ValueError):
            validate_final_table(bad_replace)

        bad_primary = self.table.copy()
        mask = (bad_primary["scenario"] == "R1_median") & (bad_primary["row_type"] == "group")
        bad_primary.loc[mask, "is_primary_design"] = True
        with self.assertRaises(ValueError):
            validate_final_table(bad_primary)

    def test_r5_reclassified_list_matches_real_tags(self):
        path = PROCESSED / "rq3_type_robustness_r5_reclassified.csv"
        reclass = pd.read_csv(path, encoding="utf-8-sig", dtype={"tag": str})
        self.assertEqual(reclass["tag"].tolist(), ["0.11", "0.12"])
        self.assertTrue((reclass["kind_shared"] == "minor").all())
        self.assertTrue((reclass["kind_legacy"] == "patch").all())
        self.assertEqual(len(reclass), 2)

    def test_rendered_direction_figure_exists_from_final_table(self):
        module = importlib.import_module("analysis.03_rq3_type_robustness")
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "figure.png"
            path = module.render_robustness_figure(self.table.copy(), output)
            self.assertTrue(path.exists())
            self.assertGreater(path.stat().st_size, 10_000)
            self.assertEqual(path.suffix, ".png")


if __name__ == "__main__":
    unittest.main()
