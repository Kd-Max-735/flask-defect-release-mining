"""D6 R3：三型周对齐曲线纯函数、底表核对与初稿绘图入口测试。

只用手算金样与小型合成 fixture；真实 44 个 release 的曲线与图由
``analysis/03_release_type_compare.py`` 在 D3 真实底表上生成。
"""

from __future__ import annotations

import importlib
import json
import math
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from analysis.release_types import RELEASE_TYPES
from analysis.release_windows import EXPECTED_OFFSETS
from analysis.rq3_release_metrics import (
    PROFILE_COLUMNS,
    MetricsInputError,
    weekly_ratio_profiles,
)

# analysis 下的脚本模块名以数字开头，用标准 importlib 载入更方便。
_compare = importlib.import_module("analysis.03_release_type_compare")
audit_profiles_against_windows = _compare.audit_profiles_against_windows
compare_main = _compare.main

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
            record = {
                "tag": spec["tag"],
                "release_date": spec["release_date"],
                "kind": spec["kind"],
                "week_offset": offset,
                "bug_count": spec["counts"][offset] if isinstance(spec["counts"], dict) else spec["counts"],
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


class ProfileAuditAndEntryPointTests(unittest.TestCase):
    def test_audit_accepts_golden_profile_and_rejects_tampering(self):
        windows = golden_windows()
        profiles = weekly_ratio_profiles(windows)
        self.assertLessEqual(audit_profiles_against_windows(profiles, windows), 1e-12)
        tampered = profiles.copy()
        tampered.loc[0, "mean_ratio"] = tampered.loc[0, "mean_ratio"] + 1e-6
        with self.assertRaises(ValueError):
            audit_profiles_against_windows(tampered, windows)

    def test_main_writes_profiles_meta_and_png_from_fixture_windows(self):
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
                ]
            )
            self.assertEqual(exit_code, 0)
            profiles = pd.read_csv(profiles_path, encoding="utf-8-sig")
            self.assertEqual(tuple(profiles.columns), PROFILE_COLUMNS)
            self.assertEqual(len(profiles), 48)
            self.assertEqual(profiles.groupby("kind")["n_releases"].first().to_dict(), {
                "major": 1, "minor": 1, "patch": 1
            })
            self.assertTrue(figure_path.exists())
            self.assertEqual(figure_path.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            self.assertEqual(meta["table"], "rq3_release_type_profiles")
            self.assertEqual(meta["stage"], "D6 R3")
            self.assertFalse(meta["contains_intervals"])
            self.assertEqual(meta["summary"]["rows"], 48)
            self.assertEqual(meta["summary"]["total_releases"], 3)
            self.assertIn("release_windows", meta["inputs"])


if __name__ == "__main__":
    unittest.main()
