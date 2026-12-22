"""D7 R1：按发布类型分层的 release 级 bootstrap 基础与退化行为测试。

只用手算/小型合成 fixture；真实 44 个 release 的 95% CI 由 D7
``scripts/build_rq3_release_type_summary.py`` 与
``scripts/build_rq3_type_contrasts.py`` 在冻结底表上生成。
"""

from __future__ import annotations

import math
import unittest

import numpy as np
import pandas as pd

from analysis.release_types import RELEASE_TYPES
from analysis.rq3_release_bootstrap import (
    BOOTSTRAP_SEED,
    CI_EMPTY_GROUP,
    CI_ESTIMABLE,
    CI_SINGLE_RELEASE,
    CONTRAST_COLUMNS,
    GROUP_CI_COLUMNS,
    N_BOOTSTRAP,
    BootstrapInputError,
    bootstrap_inference,
    bootstrap_provenance,
    compute_contrasts,
    draw_stratified_indices,
    percentile_interval,
    prepare_group_metrics,
    stratified_bootstrap,
    summarize_groups_with_ci,
)


def make_metrics(specs: list[tuple[str, str, str, float, float]]) -> pd.DataFrame:
    """specs: (tag, release_date, kind, pre, post)，delta 由 post - pre 算出。"""

    records = [
        {
            "tag": tag,
            "release_date": date,
            "kind": kind,
            "pre": pre,
            "post": post,
            "delta": post - pre,
        }
        for tag, date, kind, pre, post in specs
    ]
    return pd.DataFrame.from_records(
        records, columns=["tag", "release_date", "kind", "pre", "post", "delta"]
    )


def balanced_metrics() -> pd.DataFrame:
    return make_metrics(
        [
            ("1.0.0", "2020-01-01T00:00:00Z", "major", 1.0, 3.0),
            ("2.0.0", "2021-01-01T00:00:00Z", "major", 2.0, 6.0),
            ("1.1.0", "2020-02-01T00:00:00Z", "minor", 1.0, 2.0),
            ("1.2.0", "2020-03-01T00:00:00Z", "minor", 2.0, 4.0),
            ("1.3.0", "2020-04-01T00:00:00Z", "minor", 4.0, 5.0),
            ("1.0.1", "2020-01-02T00:00:00Z", "patch", 0.5, 1.5),
            ("1.0.2", "2020-01-03T00:00:00Z", "patch", 1.5, 2.5),
            ("1.0.3", "2020-01-04T00:00:00Z", "patch", 2.5, 3.5),
            ("1.0.4", "2020-01-05T00:00:00Z", "patch", 3.5, 4.5),
        ]
    )


class StratifiedResamplingTests(unittest.TestCase):
    def test_frozen_constants_are_seed_20261216_and_10000_draws(self):
        self.assertEqual(BOOTSTRAP_SEED, 20261216)
        self.assertEqual(N_BOOTSTRAP, 10_000)
        result = stratified_bootstrap(balanced_metrics())
        self.assertEqual(result.seed, 20261216)
        self.assertEqual(result.n_bootstrap, 10_000)
        self.assertEqual(result.rng_algorithm, "PCG64")
        self.assertEqual(result.n_by_kind, {"major": 2, "minor": 3, "patch": 4})
        self.assertEqual(result.draws["major"].shape, (10_000, 3))
        self.assertEqual(result.indices["minor"].shape, (10_000, 3))
        provenance = bootstrap_provenance()
        self.assertEqual(provenance["seed"], BOOTSTRAP_SEED)
        self.assertEqual(provenance["n_bootstrap"], N_BOOTSTRAP)
        self.assertEqual(provenance["ci_level"], 0.95)
        self.assertEqual(provenance["ci_method"], "percentile")
        self.assertEqual(provenance["quantile_method"], "linear")
        self.assertEqual(provenance["rng_algorithm"], "PCG64")
        self.assertIsInstance(provenance["numpy_version"], str)

    def test_draw_order_matches_frozen_protocol_reference(self):
        sizes = {"major": 2, "minor": 3, "patch": 1}
        n_bootstrap = 6
        seed = 987654321
        got = draw_stratified_indices(sizes, n_bootstrap=n_bootstrap, seed=seed)
        rng = np.random.Generator(np.random.PCG64(seed))
        expected = {
            kind: np.empty((n_bootstrap, sizes[kind]), dtype=np.int64)
            for kind in RELEASE_TYPES
        }
        # 协议 §5.2：外层第 b 次重采样，内层按 major -> minor -> patch 依次抽；
        # n_g=1 仍执行 rng.integers(0, 1, size=1)，n_g=0 不抽。
        for draw in range(n_bootstrap):
            for kind in RELEASE_TYPES:
                n_releases = sizes[kind]
                if n_releases == 0:
                    continue
                expected[kind][draw] = rng.integers(0, n_releases, size=n_releases)
        for kind in RELEASE_TYPES:
            np.testing.assert_array_equal(got[kind], expected[kind])
            self.assertEqual(got[kind].dtype, np.int64)

    def test_same_seed_is_bitwise_deterministic_and_different_seed_differs(self):
        metrics = balanced_metrics()
        first = stratified_bootstrap(metrics, n_bootstrap=400, seed=20261216)
        second = stratified_bootstrap(metrics, n_bootstrap=400, seed=20261216)
        for kind in RELEASE_TYPES:
            np.testing.assert_array_equal(first.indices[kind], second.indices[kind])
            np.testing.assert_array_equal(first.draws[kind], second.draws[kind])
            self.assertEqual(first.tags_by_kind[kind], second.tags_by_kind[kind])
        other = stratified_bootstrap(metrics, n_bootstrap=400, seed=20261217)
        self.assertFalse(np.array_equal(first.indices["major"], other.indices["major"]))
        self.assertFalse(np.array_equal(first.draws["major"], other.draws["major"]))

    def test_each_stratum_samples_only_its_own_releases_and_keeps_n(self):
        metrics = balanced_metrics()
        result = stratified_bootstrap(metrics, n_bootstrap=500, seed=99)
        for kind in RELEASE_TYPES:
            n_releases = result.n_by_kind[kind]
            self.assertEqual(result.indices[kind].shape, (500, n_releases))
            self.assertGreaterEqual(int(result.indices[kind].min()), 0)
            self.assertLess(int(result.indices[kind].max()), n_releases)
            values = (
                prepare_group_metrics(metrics)[kind]
                .loc[:, ["pre", "post", "delta"]]
                .to_numpy(dtype=float)
            )
            selected = values[result.indices[kind]]
            np.testing.assert_allclose(result.draws[kind], selected.mean(axis=1), rtol=0, atol=1e-15)
        self.assertEqual(result.tags_by_kind["major"], ("1.0.0", "2.0.0"))
        self.assertEqual(result.tags_by_kind["minor"], ("1.1.0", "1.2.0", "1.3.0"))
        self.assertEqual(
            result.tags_by_kind["patch"], ("1.0.1", "1.0.2", "1.0.3", "1.0.4")
        )

    def test_changing_one_stratum_values_does_not_change_other_strata_draws(self):
        metrics = balanced_metrics()
        original = stratified_bootstrap(metrics, n_bootstrap=300, seed=123)
        changed = metrics.copy()
        mask = changed["kind"] == "major"
        changed.loc[mask, "pre"] = changed.loc[mask, "pre"] + 100.0
        changed.loc[mask, "post"] = changed.loc[mask, "post"] + 100.0
        updated = stratified_bootstrap(changed, n_bootstrap=300, seed=123)
        for kind in ("minor", "patch"):
            np.testing.assert_array_equal(original.indices[kind], updated.indices[kind])
            np.testing.assert_array_equal(original.draws[kind], updated.draws[kind])
        np.testing.assert_array_equal(original.indices["major"], updated.indices["major"])
        self.assertFalse(np.allclose(original.draws["major"], updated.draws["major"]))
        # 类型内保持原 release 三元组：major 每行 Pre/Post 都整体 +100，Δ 不变。
        difference = updated.draws["major"] - original.draws["major"]
        np.testing.assert_allclose(difference[:, 0], 100.0, atol=1e-12)
        np.testing.assert_allclose(difference[:, 1], 100.0, atol=1e-12)
        np.testing.assert_allclose(difference[:, 2], 0.0, atol=1e-12)

    def test_group_order_is_release_date_then_tag_and_input_row_order_irrelevant(self):
        metrics = make_metrics(
            [
                ("c", "2020-01-02T00:00:00Z", "minor", 1.0, 2.0),
                ("b", "2020-01-01T00:00:00Z", "minor", 2.0, 4.0),
                ("a", "2020-01-01T00:00:00Z", "minor", 4.0, 5.0),
            ]
        )
        shuffled = metrics.iloc[[2, 0, 1]].reset_index(drop=True)
        first = stratified_bootstrap(metrics, n_bootstrap=200, seed=7)
        second = stratified_bootstrap(shuffled, n_bootstrap=200, seed=7)
        self.assertEqual(first.tags_by_kind["minor"], ("a", "b", "c"))
        self.assertEqual(second.tags_by_kind["minor"], ("a", "b", "c"))
        np.testing.assert_array_equal(first.indices["minor"], second.indices["minor"])
        np.testing.assert_array_equal(first.draws["minor"], second.draws["minor"])

    def test_group_point_estimates_are_sample_means_not_bootstrap_means(self):
        # 点估计是原始样本的组内均值；bootstrap 均值只用于百分位 CI。
        metrics = balanced_metrics()
        summary = summarize_groups_with_ci(metrics, n_bootstrap=800, seed=11)
        by_kind = summary.set_index("kind")
        self.assertEqual(int(by_kind.loc["minor", "n_releases"]), 3)
        self.assertAlmostEqual(float(by_kind.loc["minor", "pre"]), (1 + 2 + 4) / 3, places=12)
        self.assertAlmostEqual(float(by_kind.loc["minor", "post"]), (2 + 4 + 5) / 3, places=12)
        self.assertAlmostEqual(float(by_kind.loc["minor", "delta"]), 4.0 / 3.0, places=12)


class DegenerateGroupTests(unittest.TestCase):
    def test_single_release_group_has_point_estimate_but_no_fake_narrow_ci(self):
        metrics = make_metrics(
            [
                ("1.0.0", "2020-01-01T00:00:00Z", "major", 1.0, 3.0),
                ("1.1.0", "2020-02-01T00:00:00Z", "minor", 1.0, 2.0),
                ("1.2.0", "2020-03-01T00:00:00Z", "minor", 2.0, 4.0),
                ("1.0.1", "2020-01-02T00:00:00Z", "patch", 2.0, 3.0),
                ("1.0.2", "2020-01-03T00:00:00Z", "patch", 4.0, 6.0),
            ]
        )
        result = stratified_bootstrap(metrics, n_bootstrap=300, seed=5)
        self.assertEqual(result.indices["major"].shape, (300, 1))
        self.assertTrue((result.indices["major"] == 0).all())
        np.testing.assert_allclose(result.draws["major"][:, 0], 1.0)
        np.testing.assert_allclose(result.draws["major"][:, 1], 3.0)
        np.testing.assert_allclose(result.draws["major"][:, 2], 2.0)

        summary = summarize_groups_with_ci(metrics, n_bootstrap=300, seed=5)
        self.assertEqual(tuple(summary.columns), GROUP_CI_COLUMNS)
        row = summary.set_index("kind").loc["major"]
        self.assertEqual(int(row["n_releases"]), 1)
        self.assertAlmostEqual(float(row["pre"]), 1.0)
        self.assertAlmostEqual(float(row["post"]), 3.0)
        self.assertAlmostEqual(float(row["delta"]), 2.0)
        self.assertEqual(row["ci_status"], CI_SINGLE_RELEASE)
        for metric in ("pre", "post", "delta"):
            self.assertTrue(math.isnan(float(row[f"{metric}_ci_low"])))
            self.assertTrue(math.isnan(float(row[f"{metric}_ci_high"])))

        contrasts = compute_contrasts(metrics, n_bootstrap=300, seed=5).set_index("contrast")
        self.assertEqual(tuple(contrasts.reset_index().columns), CONTRAST_COLUMNS)
        for label in ("major-minor", "major-patch"):
            row = contrasts.loc[label]
            self.assertEqual(row["ci_status"], CI_SINGLE_RELEASE)
            self.assertTrue(math.isnan(float(row["ci_low"])))
            self.assertTrue(math.isnan(float(row["ci_high"])))
            self.assertTrue(math.isfinite(float(row["estimate"])))
        minor_patch = contrasts.loc["minor-patch"]
        self.assertEqual(minor_patch["ci_status"], CI_ESTIMABLE)
        self.assertTrue(math.isfinite(float(minor_patch["ci_low"])))
        self.assertTrue(math.isfinite(float(minor_patch["ci_high"])))
        self.assertLessEqual(float(minor_patch["ci_low"]), float(minor_patch["ci_high"]))

    def test_empty_group_has_nan_points_and_nan_ci(self):
        metrics = make_metrics(
            [
                ("1.1.0", "2020-02-01T00:00:00Z", "minor", 1.0, 2.0),
                ("1.2.0", "2020-03-01T00:00:00Z", "minor", 2.0, 4.0),
                ("1.0.1", "2020-01-02T00:00:00Z", "patch", 2.0, 3.0),
                ("1.0.2", "2020-01-03T00:00:00Z", "patch", 4.0, 6.0),
            ]
        )
        result = stratified_bootstrap(metrics, n_bootstrap=200, seed=5)
        self.assertEqual(result.n_by_kind["major"], 0)
        self.assertEqual(result.indices["major"].shape, (200, 0))
        self.assertTrue(np.isnan(result.draws["major"]).all())

        summary = summarize_groups_with_ci(metrics, n_bootstrap=200, seed=5)
        row = summary.set_index("kind").loc["major"]
        self.assertEqual(int(row["n_releases"]), 0)
        self.assertEqual(row["ci_status"], CI_EMPTY_GROUP)
        for column in (
            "pre",
            "post",
            "delta",
            "pre_ci_low",
            "pre_ci_high",
            "post_ci_low",
            "post_ci_high",
            "delta_ci_low",
            "delta_ci_high",
        ):
            self.assertTrue(math.isnan(float(row[column])), column)
        for kind in ("minor", "patch"):
            self.assertEqual(summary.set_index("kind").loc[kind, "ci_status"], CI_ESTIMABLE)

        contrasts = compute_contrasts(metrics, n_bootstrap=200, seed=5).set_index("contrast")
        for label in ("major-minor", "major-patch"):
            row = contrasts.loc[label]
            self.assertEqual(row["ci_status"], CI_EMPTY_GROUP)
            for column in ("estimate", "ci_low", "ci_high"):
                self.assertTrue(math.isnan(float(row[column])), column)
        self.assertEqual(contrasts.loc["minor-patch", "ci_status"], CI_ESTIMABLE)


class PercentileAndValidationTests(unittest.TestCase):
    def test_percentile_interval_uses_linear_quantile(self):
        values = np.array([0.0, 1.0, 2.0, 3.0, 4.0, 10.0])
        low, high = percentile_interval(values)
        expected_low, expected_high = np.quantile(
            values, [0.025, 0.975], method="linear"
        )
        self.assertAlmostEqual(low, float(expected_low), places=15)
        self.assertAlmostEqual(high, float(expected_high), places=15)
        self.assertLess(low, high)
        before = values.copy()
        percentile_interval(values, level=0.90)
        np.testing.assert_array_equal(values, before)

    def test_percentile_interval_rejects_empty_nan_and_bad_level(self):
        for values in (np.array([]), np.array([1.0, np.nan]), np.array([1.0, np.inf])):
            with self.assertRaises(BootstrapInputError):
                percentile_interval(values)
        with self.assertRaises(BootstrapInputError):
            percentile_interval(np.array([1.0, 2.0]), level=1.0)
        with self.assertRaises(BootstrapInputError):
            percentile_interval(np.array([[1.0, 2.0]]))

    def test_invalid_release_metrics_raise_clear_errors(self):
        base = balanced_metrics()
        cases: dict[str, pd.DataFrame] = {}
        cases["missing_column"] = base.drop(columns=["delta"])
        cases["duplicate_tag"] = pd.concat([base, base.iloc[[0]]], ignore_index=True)
        naive = base.copy()
        naive.loc[0, "release_date"] = "2020-01-01 00:00:00"
        cases["naive_timestamp"] = naive
        bad_kind = base.copy()
        bad_kind.loc[0, "kind"] = "premajor"
        cases["bad_kind"] = bad_kind
        nonfinite = base.copy()
        nonfinite.loc[0, "pre"] = np.nan
        cases["nonfinite_metric"] = nonfinite
        inconsistent = base.copy()
        inconsistent.loc[0, "delta"] = inconsistent.loc[0, "delta"] + 1.0
        cases["delta_inconsistent"] = inconsistent
        for name, frame in cases.items():
            with self.subTest(case=name):
                with self.assertRaises(BootstrapInputError):
                    stratified_bootstrap(frame, n_bootstrap=10, seed=1)
        with self.assertRaises(BootstrapInputError):
            draw_stratified_indices({"major": 1, "minor": 2}, n_bootstrap=10)
        with self.assertRaises(BootstrapInputError):
            draw_stratified_indices(
                {"major": -1, "minor": 2, "patch": 2}, n_bootstrap=10
            )
        with self.assertRaises(BootstrapInputError):
            draw_stratified_indices(
                {"major": 1, "minor": 2, "patch": 2}, n_bootstrap=0
            )

    def test_bootstrap_inference_uses_same_draws_for_group_and_contrast_intervals(self):
        metrics = balanced_metrics()
        result = stratified_bootstrap(metrics, n_bootstrap=700, seed=222)
        summary, contrasts = bootstrap_inference(metrics, n_bootstrap=700, seed=222)
        self.assertEqual(tuple(summary.columns), GROUP_CI_COLUMNS)
        self.assertEqual(tuple(contrasts.columns), CONTRAST_COLUMNS)
        minor_patch = contrasts.set_index("contrast").loc["minor-patch"]
        diffs = result.draws["minor"][:, 2] - result.draws["patch"][:, 2]
        expected_low, expected_high = np.quantile(diffs, [0.025, 0.975], method="linear")
        self.assertAlmostEqual(float(minor_patch["ci_low"]), float(expected_low), places=12)
        self.assertAlmostEqual(float(minor_patch["ci_high"]), float(expected_high), places=12)
        row = summary.set_index("kind").loc["minor"]
        expected_low, expected_high = np.quantile(
            result.draws["minor"][:, 2], [0.025, 0.975], method="linear"
        )
        self.assertAlmostEqual(float(row["delta_ci_low"]), float(expected_low), places=12)
        self.assertAlmostEqual(float(row["delta_ci_high"]), float(expected_high), places=12)

    def test_input_is_not_mutated(self):
        metrics = balanced_metrics()
        before = metrics.copy(deep=True)
        stratified_bootstrap(metrics, n_bootstrap=50, seed=1)
        summarize_groups_with_ci(metrics, n_bootstrap=50, seed=1)
        compute_contrasts(metrics, n_bootstrap=50, seed=1)
        pd.testing.assert_frame_equal(metrics, before)


if __name__ == "__main__":
    unittest.main()
