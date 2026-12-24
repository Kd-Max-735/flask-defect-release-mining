"""D8 预设稳健性纯函数测试：R1 中位数及后续 R2–R5 的手算/边界 fixture。

只使用小型合成数据；真实 44 个 release 的稳健性表由 scripts/build_rq3_* 生成。
"""

from __future__ import annotations

import math
import unittest

import numpy as np
import pandas as pd

from analysis.release_types import RELEASE_TYPES
from analysis.rq3_release_bootstrap import (
    draw_stratified_indices,
    percentile_interval,
    prepare_group_metrics,
)
from analysis.rq3_release_metrics import summarize_release_types
from analysis.rq3_type_robustness import (
    ROBUSTNESS_COLUMNS,
    SCENARIO_LABELS,
    SCENARIO_ORDER,
    build_tidy_table,
    median_inference,
)


def metrics_from_specs(specs):
    """specs: (tag, date, kind, pre, post) -> release 级指标表（Δ = Post − Pre）。"""

    return pd.DataFrame.from_records(
        [
            {
                "tag": tag,
                "release_date": date,
                "kind": kind,
                "pre": float(pre),
                "post": float(post),
                "delta": float(post) - float(pre),
            }
            for tag, date, kind, pre, post in specs
        ]
    )


def median_fixture():
    """major 3 个、minor 4 个（偶数中位）、patch 5 个（含高端离群）。

    手算 Δ：
    - major: 2.0, 0.0, 4.0 -> median 2.0，mean 2.0
    - minor: 1.0, 2.0, 3.0, 10.0 -> median 2.5，mean 4.0
    - patch: 0.1, 0.2, 0.3, 0.4, 10.0 -> median 0.3，mean 2.2
    """

    specs = [
        ("1.0.0", "2020-01-01T00:00:00Z", "major", 1.0, 3.0),
        ("2.0.0", "2021-01-01T00:00:00Z", "major", 2.0, 2.0),
        ("3.0.0", "2022-01-01T00:00:00Z", "major", 1.5, 5.5),
        ("1.1.0", "2020-02-01T00:00:00Z", "minor", 1.0, 2.0),
        ("1.2.0", "2020-03-01T00:00:00Z", "minor", 2.0, 4.0),
        ("1.3.0", "2020-04-01T00:00:00Z", "minor", 3.0, 6.0),
        ("1.4.0", "2020-05-01T00:00:00Z", "minor", 4.0, 14.0),
        ("1.0.1", "2020-01-02T00:00:00Z", "patch", 1.0, 1.1),
        ("1.0.2", "2020-01-03T00:00:00Z", "patch", 1.0, 1.2),
        ("1.0.3", "2020-01-04T00:00:00Z", "patch", 1.0, 1.3),
        ("1.0.4", "2020-01-05T00:00:00Z", "patch", 1.0, 1.4),
        ("1.0.5", "2020-01-06T00:00:00Z", "patch", 1.0, 11.0),
    ]
    return metrics_from_specs(specs)


class MedianInferenceTests(unittest.TestCase):
    def test_median_points_match_hand_calculation(self):
        summary, contrasts = median_inference(median_fixture(), n_bootstrap=400)
        grouped = summary.set_index("kind")
        self.assertEqual(summary["kind"].tolist(), list(RELEASE_TYPES))
        # Δ 中位数：major 2.0、minor (2+3)/2=2.5、patch 0.3。
        self.assertAlmostEqual(float(grouped.loc["major", "delta"]), 2.0, places=12)
        self.assertAlmostEqual(float(grouped.loc["minor", "delta"]), 2.5, places=12)
        self.assertAlmostEqual(float(grouped.loc["patch", "delta"]), 0.3, places=12)
        # Pre/Post 也分别取类型内中位数。
        self.assertAlmostEqual(float(grouped.loc["minor", "pre"]), 2.5, places=12)
        self.assertAlmostEqual(float(grouped.loc["minor", "post"]), 5.0, places=12)
        self.assertEqual(grouped["ci_status"].tolist(), ["estimable"] * 3)
        for kind in RELEASE_TYPES:
            for metric in ("pre", "post", "delta"):
                low = float(grouped.loc[kind, f"{metric}_ci_low"])
                high = float(grouped.loc[kind, f"{metric}_ci_high"])
                value = float(grouped.loc[kind, metric])
                self.assertTrue(math.isfinite(low) and math.isfinite(high))
                self.assertLessEqual(low, value + 1e-12)
                self.assertGreaterEqual(high, value - 1e-12)

        by_contrast = contrasts.set_index("contrast")
        self.assertEqual(
            by_contrast.index.tolist(), ["major-minor", "major-patch", "minor-patch"]
        )
        self.assertAlmostEqual(
            float(by_contrast.loc["major-minor", "estimate"]), 2.0 - 2.5, places=12
        )
        self.assertAlmostEqual(
            float(by_contrast.loc["major-patch", "estimate"]), 2.0 - 0.3, places=12
        )
        self.assertAlmostEqual(
            float(by_contrast.loc["minor-patch", "estimate"]), 2.5 - 0.3, places=12
        )
        self.assertTrue((contrasts["ci_status"] == "estimable").all())
        # 点估计是原始样本中位数，不由 bootstrap 分布统计量替换。
        self.assertAlmostEqual(float(by_contrast.loc["major-minor", "delta_a"]), 2.0, places=12)

    def test_median_is_robust_to_one_extreme_release_but_mean_is_not(self):
        base = median_fixture()
        changed = base.copy()
        mask = (changed["kind"] == "patch") & (changed["tag"] == "1.0.5")
        changed.loc[mask, "post"] = 1001.0
        changed.loc[mask, "delta"] = changed.loc[mask, "post"] - changed.loc[mask, "pre"]
        base_median, _ = median_inference(base, n_bootstrap=200)
        changed_median, _ = median_inference(changed, n_bootstrap=200)
        base_delta = float(base_median.set_index("kind").loc["patch", "delta"])
        changed_delta = float(changed_median.set_index("kind").loc["patch", "delta"])
        self.assertAlmostEqual(base_delta, 0.3, places=12)
        self.assertAlmostEqual(changed_delta, 0.3, places=12)
        base_mean = float(summarize_release_types(base).set_index("kind").loc["patch", "delta"])
        changed_mean = float(
            summarize_release_types(changed).set_index("kind").loc["patch", "delta"]
        )
        self.assertGreater(changed_mean, base_mean + 100.0)
        # 与主口径并列而非替换：patch 的均值/中位数在原始样本上清楚不同。
        self.assertGreater(abs(changed_mean - changed_delta), 100.0)

    def test_same_seed_is_deterministic_and_scenarios_reinitialize(self):
        metrics = median_fixture()
        first_summary, first_contrasts = median_inference(metrics, n_bootstrap=300, seed=12345)
        second_summary, second_contrasts = median_inference(metrics, n_bootstrap=300, seed=12345)
        pd.testing.assert_frame_equal(first_summary, second_summary)
        pd.testing.assert_frame_equal(first_contrasts, second_contrasts)
        # 每次调用都从同一初始状态新建 PCG64(seed)，与手工同 seed 分层抽样的中位数 CI 一致。
        groups = prepare_group_metrics(metrics)
        sizes = {kind: int(len(groups[kind])) for kind in RELEASE_TYPES}
        indices = draw_stratified_indices(sizes, n_bootstrap=300, seed=12345)
        patch_values = groups["patch"].loc[:, ["pre", "post", "delta"]].to_numpy(dtype=np.float64)
        patch_draws = np.median(patch_values[indices["patch"]], axis=1)
        expected_low, expected_high = percentile_interval(patch_draws[:, 2])
        patch_row = first_summary.set_index("kind").loc["patch"]
        self.assertAlmostEqual(float(patch_row["delta_ci_low"]), expected_low, places=12)
        self.assertAlmostEqual(float(patch_row["delta_ci_high"]), expected_high, places=12)
        # 中间再跑另一 seed 的情景，不会消耗或污染下一次同 seed 的调用。
        median_inference(metrics, n_bootstrap=300, seed=54321)
        third_summary, _ = median_inference(metrics, n_bootstrap=300, seed=12345)
        pd.testing.assert_frame_equal(first_summary, third_summary)

    def test_single_release_and_empty_group_degenerate_ci(self):
        metrics = metrics_from_specs(
            [
                ("1.0.0", "2020-01-01T00:00:00Z", "major", 1.0, 3.0),
                ("1.1.0", "2020-02-01T00:00:00Z", "minor", 1.0, 4.0),
                ("1.2.0", "2020-03-01T00:00:00Z", "minor", 2.0, 8.0),
            ]
        )
        summary, contrasts = median_inference(metrics, n_bootstrap=100)
        grouped = summary.set_index("kind")
        self.assertEqual(int(grouped.loc["major", "n_releases"]), 1)
        self.assertEqual(grouped.loc["major", "ci_status"], "single_release")
        self.assertAlmostEqual(float(grouped.loc["major", "delta"]), 2.0, places=12)
        for metric in ("pre", "post", "delta"):
            self.assertTrue(math.isnan(float(grouped.loc["major", f"{metric}_ci_low"])))
            self.assertTrue(math.isnan(float(grouped.loc["major", f"{metric}_ci_high"])))
        self.assertEqual(grouped.loc["patch", "ci_status"], "empty_group")
        self.assertTrue(math.isnan(float(grouped.loc["patch", "delta"])))
        self.assertTrue(math.isnan(float(grouped.loc["patch", "delta_ci_low"])))

        by_contrast = contrasts.set_index("contrast")
        major_minor = by_contrast.loc["major-minor"]
        self.assertAlmostEqual(float(major_minor["estimate"]), 2.0 - 4.5, places=12)
        self.assertEqual(major_minor["ci_status"], "single_release")
        self.assertTrue(math.isnan(float(major_minor["ci_low"])))
        self.assertTrue(math.isnan(float(major_minor["ci_high"])))
        for name in ("major-patch", "minor-patch"):
            row = by_contrast.loc[name]
            self.assertEqual(row["ci_status"], "empty_group")
            self.assertTrue(math.isnan(float(row["estimate"])))
            self.assertTrue(math.isnan(float(row["ci_low"])))
            self.assertTrue(math.isnan(float(row["ci_high"])))

    def test_build_tidy_table_schema_order_and_flags(self):
        metrics = median_fixture()
        summary, contrasts = median_inference(metrics, n_bootstrap=150)
        table = build_tidy_table(summary, contrasts, scenario="R1_median", n_bootstrap=150)
        self.assertEqual(tuple(table.columns), ROBUSTNESS_COLUMNS)
        self.assertEqual(int(len(table)), 6)
        self.assertEqual(
            table["row_type"].tolist(),
            ["group", "group", "group", "contrast", "contrast", "contrast"],
        )
        self.assertEqual(
            table.loc[table["row_type"] == "group", "kind"].tolist(), list(RELEASE_TYPES)
        )
        self.assertEqual(
            table.loc[table["row_type"] == "contrast", "contrast"].tolist(),
            ["major-minor", "major-patch", "minor-patch"],
        )
        self.assertTrue((table["scenario"] == "R1_median").all())
        self.assertTrue((table["estimator"] == "median").all())
        self.assertTrue((table["classification"] == "shared").all())
        self.assertTrue((table["ci_n_bootstrap"] == 150).all())
        self.assertTrue((table["is_primary_design"] == False).all())  # noqa: E712
        self.assertTrue((table["replaces_main"] == False).all())  # noqa: E712
        self.assertEqual(table.loc[0, "scenario_label"], SCENARIO_LABELS["R1_median"])
        self.assertEqual(table["n_releases"].tolist()[:3], [3, 4, 5])
        self.assertTrue(pd.isna(table.loc[3, "n_releases"]))
        self.assertEqual(table["n_a"].tolist()[3:], [3, 3, 4])
        self.assertTrue(all(kind in SCENARIO_ORDER for kind in table["scenario"]))
        with self.assertRaises(ValueError):
            build_tidy_table(summary, contrasts, scenario="not_a_scenario")


if __name__ == "__main__":
    unittest.main()
