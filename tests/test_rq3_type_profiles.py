"""D7 R4：三型周对齐曲线点估计、95% bootstrap 区间带、森林图与入口测试。

只用手算金样与小型合成 fixture；真实 44 个 release 的曲线、区间与两张
最终主图由 ``analysis/03_release_type_compare.py`` 在 D3/D7 R3 真实产物上生成。
"""

from __future__ import annotations

import importlib
import json
import math
import tempfile
import unittest
from pathlib import Path

import pandas as pd
import numpy as np

from analysis.release_types import RELEASE_TYPES
from analysis.release_windows import EXPECTED_OFFSETS
from analysis.rq3_release_bootstrap import (
    BOOTSTRAP_SEED,
    CI_EMPTY_GROUP,
    CI_ESTIMABLE,
    CI_SINGLE_RELEASE,
    N_BOOTSTRAP,
    PROFILE_CI_COLUMNS,
    stratified_bootstrap,
    weekly_profiles_with_ci,
)
from analysis.rq3_release_metrics import (
    PROFILE_COLUMNS,
    MetricsInputError,
    release_level_metrics,
    weekly_ratio_profiles,
)
from scripts.build_rq3_type_contrasts import build_contrast_table

# analysis 下的脚本模块名以数字开头，用标准 importlib 载入更方便。
_compare = importlib.import_module("analysis.03_release_type_compare")
audit_profiles_against_windows = _compare.audit_profiles_against_windows
compare_main = _compare.main
audit_profile_intervals = _compare.audit_profile_intervals
load_contrasts_for_forest = _compare.load_contrasts_for_forest
render_forest_figure = _compare.render_forest_figure

FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "rq3_release_metrics_golden.json"
WINDOW_COLUMNS = (
    "tag",
    "release_date",
    "kind",
    "week_offset",
    "bug_count",
    "baseline_weekly_bugs",
    "ratio",
)


def load_fixture() -> dict[str, object]:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def golden_windows() -> pd.DataFrame:
    fixture = load_fixture()
    records: list[dict[str, object]] = []
    for release in fixture["releases"]:
        for offset, count, ratio in zip(
            release["week_offsets"],
            release["bug_counts"],
            release["ratios"],
            strict=True,
        ):
            records.append(
                {
                    "tag": release["tag"],
                    "release_date": release["release_date"],
                    "kind": release["kind"],
                    "week_offset": offset,
                    "bug_count": count,
                    "baseline_weekly_bugs": release["baseline_weekly_bugs"],
                    "ratio": ratio,
                }
            )
    return pd.DataFrame.from_records(records, columns=list(WINDOW_COLUMNS))


def make_windows(specs: list[dict[str, object]]) -> pd.DataFrame:
    records: list[dict[str, object]] = []
    for spec in specs:
        for offset in EXPECTED_OFFSETS:
            raw_counts = spec["counts"]
            if isinstance(raw_counts, dict):
                count = raw_counts[offset]
            elif isinstance(raw_counts, (list, tuple)):
                count = raw_counts[offset + len(EXPECTED_OFFSETS) // 2]
            else:
                count = raw_counts
            record = {
                "tag": spec["tag"],
                "release_date": spec["release_date"],
                "kind": spec["kind"],
                "week_offset": offset,
                "bug_count": count,
                "baseline_weekly_bugs": spec["baseline_weekly_bugs"],
            }
            if "stored_ratio" in spec:
                record["ratio"] = spec["stored_ratio"]
            records.append(record)
    return pd.DataFrame.from_records(records)


class WeeklyRatioProfilesGoldenTests(unittest.TestCase):
    def test_golden_profiles_have_fixed_rows_and_match_hand_computed_ratios(self):
        result = weekly_ratio_profiles(golden_windows())
        fixture = load_fixture()

        self.assertEqual(tuple(result.columns), PROFILE_COLUMNS)
        self.assertEqual(len(result), 3 * 16)
        self.assertEqual(result["kind"].tolist(), [k for k in RELEASE_TYPES for _ in range(16)])
        self.assertEqual(result["week_offset"].tolist(), list(EXPECTED_OFFSETS) * 3)
        self.assertTrue((result["n_releases"] == 1).all())
        for release in fixture["releases"]:
            subset = result.loc[result["kind"] == release["kind"]].sort_values("week_offset")
            self.assertEqual(subset["week_offset"].tolist(), list(EXPECTED_OFFSETS))
            for got, expected in zip(subset["mean_ratio"], release["ratios"], strict=True):
                self.assertAlmostEqual(float(got), float(expected), places=12)

    def test_equal_weight_release_average_not_pooled_across_baselines(self):
        windows = make_windows(
            [
                {
                    "tag": "9.9.1",
                    "release_date": "2024-01-01T00:00:00Z",
                    "kind": "patch",
                    "baseline_weekly_bugs": 1.0,
                    "counts": 10,
                },
                {
                    "tag": "9.9.2",
                    "release_date": "2024-06-01T00:00:00Z",
                    "kind": "patch",
                    "baseline_weekly_bugs": 10.0,
                    "counts": 10,
                },
            ]
        )
        result = weekly_ratio_profiles(windows).set_index(["kind", "week_offset"])
        # release 1: 10/1=10；release 2: 10/10=1；release 等权均值=(10+1)/2=5.5。
        for offset in EXPECTED_OFFSETS:
            self.assertEqual(int(result.loc[("patch", offset), "n_releases"]), 2)
            self.assertAlmostEqual(float(result.loc[("patch", offset), "mean_ratio"]), 5.5, places=12)
        for kind in ("major", "minor"):
            for offset in EXPECTED_OFFSETS:
                self.assertEqual(int(result.loc[(kind, offset), "n_releases"]), 0)
                self.assertTrue(math.isnan(float(result.loc[(kind, offset), "mean_ratio"])))

    def test_ratio_is_recomputed_unrounded_instead_of_using_stored_three_decimals(self):
        windows = make_windows(
            [
                {
                    "tag": "9.9.3",
                    "release_date": "2024-01-01T00:00:00Z",
                    "kind": "patch",
                    "baseline_weekly_bugs": 0.667,
                    "counts": 1,
                    "stored_ratio": 1.499,
                }
            ]
        )
        result = weekly_ratio_profiles(windows)
        patch = result.loc[result["kind"] == "patch"]
        expected = 1.0 / 0.667
        self.assertAlmostEqual(expected, 1.4992503748125937, places=12)
        for got in patch["mean_ratio"]:
            self.assertAlmostEqual(float(got), expected, places=12)
            self.assertNotAlmostEqual(float(got), 1.499, places=6)

    def test_invalid_incomplete_windows_raise_metrics_input_error(self):
        windows = golden_windows().drop(index=3)
        with self.assertRaises(MetricsInputError):
            weekly_ratio_profiles(windows)

    def test_is_deterministic_and_does_not_mutate_input(self):
        windows = golden_windows()
        before = windows.copy(deep=True)
        first = weekly_ratio_profiles(windows)
        second = weekly_ratio_profiles(windows)
        pd.testing.assert_frame_equal(windows, before)
        pd.testing.assert_frame_equal(first, second)


def make_profile_windows() -> pd.DataFrame:
    """1 major / 2 minor / 3 patch：用于周曲线点估计、区间带与审计的合成 fixture。"""

    def ramp(pre_count: int, post_count: int) -> list[int]:
        return [pre_count] * 8 + [post_count] * 8

    return make_windows(
        [
            {
                "tag": "1.0.0",
                "release_date": "2020-01-01T00:00:00Z",
                "kind": "major",
                "baseline_weekly_bugs": 1.0,
                "counts": ramp(1, 3),
            },
            {
                "tag": "1.1.0",
                "release_date": "2020-02-01T00:00:00Z",
                "kind": "minor",
                "baseline_weekly_bugs": 1.0,
                "counts": ramp(1, 2),
            },
            {
                "tag": "1.2.0",
                "release_date": "2020-03-01T00:00:00Z",
                "kind": "minor",
                "baseline_weekly_bugs": 1.0,
                "counts": ramp(2, 4),
            },
            {
                "tag": "1.0.1",
                "release_date": "2020-01-02T00:00:00Z",
                "kind": "patch",
                "baseline_weekly_bugs": 1.0,
                "counts": ramp(1, 1),
            },
            {
                "tag": "1.0.2",
                "release_date": "2020-01-03T00:00:00Z",
                "kind": "patch",
                "baseline_weekly_bugs": 1.0,
                "counts": ramp(2, 5),
            },
            {
                "tag": "1.0.3",
                "release_date": "2020-01-04T00:00:00Z",
                "kind": "patch",
                "baseline_weekly_bugs": 1.0,
                "counts": ramp(3, 2),
            },
        ]
    )


class ProfileIntervalBandTests(unittest.TestCase):
    def test_profile_ci_columns_rows_order_and_determinism(self):
        windows = make_profile_windows()
        first = weekly_profiles_with_ci(windows, n_bootstrap=800, seed=123)
        second = weekly_profiles_with_ci(windows, n_bootstrap=800, seed=123)
        before = windows.copy(deep=True)
        pd.testing.assert_frame_equal(first, second)
        pd.testing.assert_frame_equal(windows, before)
        self.assertEqual(tuple(first.columns), PROFILE_CI_COLUMNS)
        self.assertEqual(len(first), 48)
        self.assertEqual(first["kind"].tolist(), [k for k in RELEASE_TYPES for _ in range(16)])
        self.assertEqual(first["week_offset"].tolist(), list(EXPECTED_OFFSETS) * 3)
        self.assertEqual(
            first.groupby("kind")["n_releases"].first().to_dict(),
            {"major": 1, "minor": 2, "patch": 3},
        )
        points = weekly_ratio_profiles(windows)
        np.testing.assert_allclose(
            first["mean_ratio"].to_numpy(dtype=float),
            points["mean_ratio"].to_numpy(dtype=float),
            rtol=0,
            atol=1e-15,
        )
        major = first.loc[first["kind"] == "major"]
        self.assertTrue((major["ci_status"] == CI_SINGLE_RELEASE).all())
        self.assertTrue(major["ci_low"].isna().all())
        self.assertTrue(major["ci_high"].isna().all())
        self.assertTrue(major["mean_ratio"].map(math.isfinite).all())
        for kind in ("minor", "patch"):
            subset = first.loc[first["kind"] == kind]
            self.assertTrue((subset["ci_status"] == CI_ESTIMABLE).all())
            self.assertTrue(subset["ci_low"].map(math.isfinite).all())
            self.assertTrue(subset["ci_high"].map(math.isfinite).all())
            self.assertTrue((subset["ci_low"] <= subset["ci_high"]).all())

    def test_profile_ci_matches_percentiles_of_same_stratified_draws(self):
        windows = make_profile_windows()
        profiles = weekly_profiles_with_ci(windows, n_bootstrap=600, seed=77)
        metrics = release_level_metrics(windows)
        result = stratified_bootstrap(metrics, n_bootstrap=600, seed=77)
        ratio_lookup = {
            (str(row.tag), int(row.week_offset)): float(row.bug_count)
            / float(row.baseline_weekly_bugs)
            for row in windows.itertuples(index=False)
        }
        tags = result.tags_by_kind["minor"]
        matrix = np.array(
            [[ratio_lookup[(tag, offset)] for offset in EXPECTED_OFFSETS] for tag in tags]
        )
        draw_means = matrix[result.indices["minor"]].mean(axis=1)
        subset = profiles.loc[profiles["kind"] == "minor"].set_index("week_offset")
        for position, offset in enumerate(EXPECTED_OFFSETS):
            low, high = np.quantile(draw_means[:, position], [0.025, 0.975], method="linear")
            self.assertAlmostEqual(float(subset.loc[offset, "ci_low"]), float(low), places=12)
            self.assertAlmostEqual(float(subset.loc[offset, "ci_high"]), float(high), places=12)

    def test_empty_group_profile_has_nan_points_and_ci(self):
        windows = make_profile_windows()
        windows = windows.loc[windows["kind"] != "major"].reset_index(drop=True)
        profiles = weekly_profiles_with_ci(windows, n_bootstrap=200, seed=5)
        major = profiles.loc[profiles["kind"] == "major"]
        self.assertTrue((major["ci_status"] == CI_EMPTY_GROUP).all())
        self.assertTrue((major["n_releases"] == 0).all())
        for column in ("mean_ratio", "ci_low", "ci_high"):
            self.assertTrue(major[column].isna().all())

    def test_profile_interval_audit_accepts_and_detects_tampering(self):
        windows = make_profile_windows()
        profiles = weekly_profiles_with_ci(windows, n_bootstrap=300, seed=5)
        self.assertEqual(audit_profile_intervals(profiles), 2)
        tampered = profiles.copy()
        row = tampered.loc[tampered["kind"] == "major"].index[0]
        tampered.loc[row, "ci_low"] = 0.0
        with self.assertRaises(ValueError):
            audit_profile_intervals(tampered)
        tampered_band = profiles.copy()
        row = tampered_band.loc[tampered_band["kind"] == "minor"].index[0]
        tampered_band.loc[row, "ci_low"] = tampered_band.loc[row, "ci_high"] + 1.0
        with self.assertRaises(ValueError):
            audit_profile_intervals(tampered_band)


class ProfileAuditAndEntryPointTests(unittest.TestCase):
    def test_audit_accepts_golden_profile_and_rejects_tampering(self):
        windows = golden_windows()
        profiles = weekly_ratio_profiles(windows)
        self.assertLessEqual(audit_profiles_against_windows(profiles, windows), 1e-12)
        tampered = profiles.copy()
        tampered.loc[0, "mean_ratio"] = tampered.loc[0, "mean_ratio"] + 1e-6
        with self.assertRaises(ValueError):
            audit_profiles_against_windows(tampered, windows)

    def test_main_writes_profiles_with_bands_forest_png_and_meta_from_fixtures(self):
        windows = golden_windows().copy()
        windows["release_date"] = pd.to_datetime(windows["release_date"], utc=True).dt.strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            windows_path = root / "rq3_release_windows.csv"
            profiles_path = root / "rq3_release_type_profiles.csv"
            meta_path = root / "rq3_release_type_profiles_meta.json"
            figure_path = root / "rq3_release_type_profiles.png"
            contrasts_path = root / "rq3_type_contrasts.csv"
            forest_path = root / "rq3_type_contrasts.png"
            contrasts = build_contrast_table(
                release_level_metrics(windows),
                n_bootstrap=N_BOOTSTRAP,
                seed=BOOTSTRAP_SEED,
            )
            contrasts.to_csv(
                contrasts_path, index=False, encoding="utf-8-sig", lineterminator="\n"
            )
            windows.to_csv(windows_path, index=False, encoding="utf-8-sig", lineterminator="\n")
            exit_code = compare_main(
                [
                    "--windows",
                    str(windows_path),
                    "--profiles-output",
                    str(profiles_path),
                    "--meta-output",
                    str(meta_path),
                    "--figure-output",
                    str(figure_path),
                    "--contrasts",
                    str(contrasts_path),
                    "--forest-figure-output",
                    str(forest_path),
                ]
            )
            self.assertEqual(exit_code, 0)
            profiles = pd.read_csv(profiles_path, encoding="utf-8-sig")
            self.assertEqual(tuple(profiles.columns), PROFILE_CI_COLUMNS)
            self.assertEqual(len(profiles), 48)
            self.assertEqual(profiles.groupby("kind")["n_releases"].first().to_dict(), {
                "major": 1, "minor": 1, "patch": 1
            })
            self.assertTrue((profiles["ci_status"] == CI_SINGLE_RELEASE).all())
            self.assertTrue(profiles["ci_low"].isna().all())
            self.assertTrue(profiles["ci_high"].isna().all())
            self.assertTrue(figure_path.exists())
            self.assertEqual(figure_path.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
            self.assertTrue(forest_path.exists())
            self.assertEqual(forest_path.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            self.assertEqual(meta["table"], "rq3_release_type_profiles")
            self.assertEqual(meta["stage"], "D7 R4")
            self.assertEqual(meta["status"], "exploratory_95ci")
            self.assertTrue(meta["contains_intervals"])
            self.assertFalse(meta["contains_contrasts"])
            self.assertTrue(meta["exploratory_only"])
            self.assertFalse(meta["descriptive_only"])
            self.assertEqual(meta["bootstrap"]["seed"], BOOTSTRAP_SEED)
            self.assertEqual(meta["bootstrap"]["n_bootstrap"], N_BOOTSTRAP)
            self.assertEqual(meta["bootstrap"]["rng_algorithm"], "PCG64")
            self.assertTrue(meta["bootstrap"]["same_seed_as_summary_and_contrasts"])
            self.assertEqual(meta["summary"]["rows"], 48)
            self.assertEqual(meta["summary"]["total_releases"], 3)
            self.assertEqual(meta["summary"]["estimable_interval_groups"], 0)
            self.assertFalse(meta["summary"]["all_three_bands_estimable"])
            self.assertEqual(meta["summary"]["contrast_rows"], 3)
            self.assertIn("release_windows", meta["inputs"])
            self.assertIn("type_contrasts", meta["inputs"])
            self.assertEqual(
                meta["summary"]["figures"],
                {"profiles": str(figure_path), "contrasts_forest": str(forest_path)},
            )

    def test_forest_renderer_accepts_mixed_estimable_and_single_release_contrasts(self):
        metrics = release_level_metrics(make_profile_windows())
        contrasts = build_contrast_table(
            metrics, n_bootstrap=N_BOOTSTRAP, seed=BOOTSTRAP_SEED
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            contrasts_path = root / "rq3_type_contrasts.csv"
            contrasts.to_csv(
                contrasts_path, index=False, encoding="utf-8-sig", lineterminator="\n"
            )
            loaded = load_contrasts_for_forest(contrasts_path)
            self.assertEqual(len(loaded), 3)
            self.assertIn(CI_ESTIMABLE, loaded["ci_status"].tolist())
            self.assertIn(CI_SINGLE_RELEASE, loaded["ci_status"].tolist())
            forest_path = root / "rq3_type_contrasts.png"
            render_forest_figure(
                loaded,
                forest_path,
                counts_by_kind={"major": 1, "minor": 2, "patch": 3},
                total_releases=6,
                snapshot_sha256="b" * 64,
            )
            self.assertTrue(forest_path.exists())
            self.assertEqual(forest_path.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
            self.assertGreater(forest_path.stat().st_size, 20_000)
            tampered = loaded.copy()
            tampered.loc[0, "metric"] = "post"
            with self.assertRaises(ValueError):
                bad_path = root / "bad_contrasts.csv"
                tampered.to_csv(
                    bad_path, index=False, encoding="utf-8-sig", lineterminator="\n"
                )
                load_contrasts_for_forest(bad_path)


if __name__ == "__main__":
    unittest.main()
