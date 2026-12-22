"""D7 R2：三型汇总的等权算术、百分位 95% bootstrap CI 与入口测试。

只用手算金样与小型合成 fixture；真实 44 个 release 的三组区间由命令行
入口在 D6 R1 真实产物上生成并写入 ``data/processed/rq3_release_type_summary.csv``。
"""

from __future__ import annotations

import json
import math
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from analysis.release_types import RELEASE_TYPES
from analysis.rq3_release_bootstrap import (
    BOOTSTRAP_SEED,
    CI_EMPTY_GROUP,
    CI_ESTIMABLE,
    CI_SINGLE_RELEASE,
    N_BOOTSTRAP,
    summarize_groups_with_ci,
)
from scripts.build_rq3_release_level_metrics import (
    build_release_level_table,
    main as build_release_level_metrics,
)
from scripts.build_rq3_release_type_summary import (
    OUTPUT_COLUMNS,
    STATUS,
    audit_group_means,
    audit_interval_table,
    build_type_summary_table,
    main as build_type_summary,
)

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
FAKE_SHA = "a" * 64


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


def golden_metrics() -> pd.DataFrame:
    return build_release_level_table(golden_windows(), FAKE_SHA)


def fixture_windows_meta() -> dict[str, object]:
    return {
        "summary": {
            "included_releases": 3,
            "excluded_releases": 0,
            "window_rows": 48,
            "counts_by_kind": {"major": 1, "minor": 1, "patch": 1},
            "baseline_nonpositive_count": 0,
            "baseline_lt_1_count": 1,
        },
        "exclusions": [],
        "inputs": {
            "snapshot_manifest": {
                "path": "data/raw/MANIFEST.json",
                "sha256": "b" * 64,
                "issues": {"issues": 2784, "pull_requests": 2875},
                "git": {"head_sha": "c" * 40},
            }
        },
    }


class BuildTypeSummaryTableTests(unittest.TestCase):
    def test_golden_summary_points_are_equal_weight_and_single_release_ci_is_suppressed(self):
        result = build_type_summary_table(golden_metrics())

        self.assertEqual(tuple(result.columns), OUTPUT_COLUMNS)
        self.assertEqual(result["kind"].tolist(), list(RELEASE_TYPES))
        self.assertTrue((result["estimate_status"] == STATUS).all())
        self.assertTrue((result["ci_status"] == CI_SINGLE_RELEASE).all())
        self.assertTrue((result["ci_seed"] == BOOTSTRAP_SEED).all())
        self.assertTrue((result["ci_n_bootstrap"] == N_BOOTSTRAP).all())
        self.assertTrue((result["ci_level"] == 0.95).all())
        self.assertTrue((result["ci_method"] == "percentile").all())
        for metric in ("pre", "post", "delta"):
            self.assertTrue(result[f"{metric}_ci_low"].isna().all())
            self.assertTrue(result[f"{metric}_ci_high"].isna().all())
        for row, expected in zip(
            result.itertuples(index=False),
            load_fixture()["expected_summary"],
            strict=True,
        ):
            with self.subTest(kind=row.kind):
                self.assertEqual(row.kind, expected["kind"])
                self.assertEqual(int(row.n_releases), expected["n_releases"])
                for metric in ("pre", "post", "delta"):
                    self.assertAlmostEqual(getattr(row, metric), expected[metric], places=12)
                self.assertAlmostEqual(row.delta, row.post - row.pre, places=12)
        self.assertEqual(audit_interval_table(result), 0)

    def test_multiple_releases_in_one_type_are_averaged_equally_not_pooled_by_week(self):
        metrics = pd.DataFrame(
            [
                {"tag": "a", "release_date": "2020-01-01T00:00:00Z", "kind": "minor", "pre": 0.0, "post": 2.0, "delta": 2.0},
                {"tag": "b", "release_date": "2020-02-01T00:00:00Z", "kind": "minor", "pre": 4.0, "post": 4.0, "delta": 0.0},
                {"tag": "c", "release_date": "2020-03-01T00:00:00Z", "kind": "patch", "pre": 1.0, "post": 3.0, "delta": 2.0},
            ]
        )
        result = build_type_summary_table(metrics, n_bootstrap=400, seed=BOOTSTRAP_SEED).set_index(
            "kind"
        )
        self.assertEqual(result.loc["minor", "n_releases"], 2)
        # minor: Pre=(0+4)/2=2, Post=(2+4)/2=3, Delta=(2+0)/2=1；不是按周数加权。
        self.assertAlmostEqual(result.loc["minor", "pre"], 2.0, places=12)
        self.assertAlmostEqual(result.loc["minor", "post"], 3.0, places=12)
        self.assertAlmostEqual(result.loc["minor", "delta"], 1.0, places=12)
        self.assertEqual(result.loc["major", "n_releases"], 0)
        for metric in ("pre", "post", "delta"):
            self.assertTrue(math.isnan(float(result.loc["major", metric])))
            self.assertTrue(math.isnan(float(result.loc["major", f"{metric}_ci_low"])))
            self.assertTrue(math.isnan(float(result.loc["major", f"{metric}_ci_high"])))
        self.assertEqual(result.loc["major", "ci_status"], CI_EMPTY_GROUP)
        self.assertEqual(result.loc["patch", "n_releases"], 1)
        self.assertEqual(result.loc["patch", "ci_status"], CI_SINGLE_RELEASE)
        for metric in ("pre", "post", "delta"):
            self.assertTrue(math.isnan(float(result.loc["patch", f"{metric}_ci_low"])))
            self.assertTrue(math.isnan(float(result.loc["patch", f"{metric}_ci_high"])))
        self.assertEqual(result.loc["minor", "ci_status"], CI_ESTIMABLE)
        for metric in ("pre", "post", "delta"):
            low = float(result.loc["minor", f"{metric}_ci_low"])
            high = float(result.loc["minor", f"{metric}_ci_high"])
            self.assertTrue(math.isfinite(low))
            self.assertTrue(math.isfinite(high))
            self.assertLessEqual(low, high)
        self.assertTrue((result["estimate_status"] == STATUS).all())
        self.assertEqual(
            audit_interval_table(
                result.reset_index(), n_bootstrap=400, seed=BOOTSTRAP_SEED
            ),
            1,
        )

    def test_multi_release_groups_get_finite_deterministic_ci_from_helper(self):
        metrics = pd.DataFrame(
            [
                {"tag": "1.0.0", "release_date": "2020-01-01T00:00:00Z", "kind": "major", "pre": 1.0, "post": 3.0, "delta": 2.0},
                {"tag": "2.0.0", "release_date": "2021-01-01T00:00:00Z", "kind": "major", "pre": 2.0, "post": 6.0, "delta": 4.0},
                {"tag": "1.1.0", "release_date": "2020-02-01T00:00:00Z", "kind": "minor", "pre": 1.0, "post": 2.0, "delta": 1.0},
                {"tag": "1.2.0", "release_date": "2020-03-01T00:00:00Z", "kind": "minor", "pre": 2.0, "post": 4.0, "delta": 2.0},
                {"tag": "1.3.0", "release_date": "2020-04-01T00:00:00Z", "kind": "minor", "pre": 4.0, "post": 5.0, "delta": 1.0},
                {"tag": "1.0.1", "release_date": "2020-01-02T00:00:00Z", "kind": "patch", "pre": 0.5, "post": 1.5, "delta": 1.0},
                {"tag": "1.0.2", "release_date": "2020-01-03T00:00:00Z", "kind": "patch", "pre": 1.5, "post": 2.5, "delta": 1.0},
                {"tag": "1.0.3", "release_date": "2020-01-04T00:00:00Z", "kind": "patch", "pre": 2.5, "post": 3.5, "delta": 1.0},
                {"tag": "1.0.4", "release_date": "2020-01-05T00:00:00Z", "kind": "patch", "pre": 3.5, "post": 4.5, "delta": 1.0},
            ]
        )
        first = build_type_summary_table(metrics, n_bootstrap=1200, seed=BOOTSTRAP_SEED)
        second = build_type_summary_table(metrics, n_bootstrap=1200, seed=BOOTSTRAP_SEED)
        pd.testing.assert_frame_equal(first, second)
        self.assertEqual(first["ci_status"].tolist(), [CI_ESTIMABLE] * 3)
        self.assertEqual(audit_interval_table(first, n_bootstrap=1200, seed=BOOTSTRAP_SEED), 3)
        for metric in ("pre", "post", "delta"):
            self.assertTrue(first[f"{metric}_ci_low"].map(math.isfinite).all())
            self.assertTrue(first[f"{metric}_ci_high"].map(math.isfinite).all())
            self.assertTrue((first[f"{metric}_ci_low"] <= first[f"{metric}_ci_high"]).all())
        helper = summarize_groups_with_ci(metrics, n_bootstrap=1200, seed=BOOTSTRAP_SEED)
        for metric in ("pre", "post", "delta"):
            pd.testing.assert_series_equal(
                first[f"{metric}_ci_low"], helper[f"{metric}_ci_low"], check_names=False
            )
            pd.testing.assert_series_equal(
                first[f"{metric}_ci_high"], helper[f"{metric}_ci_high"], check_names=False
            )
        self.assertEqual(first.set_index("kind").loc["major", "pre"], 1.5)
        self.assertEqual(first.set_index("kind").loc["major", "delta"], 3.0)

    def test_audit_detects_tampered_summary(self):
        metrics = golden_metrics()
        summary = build_type_summary_table(metrics)
        self.assertLessEqual(audit_group_means(summary, metrics), 1e-9)
        tampered = summary.copy()
        tampered.loc[0, "pre"] = tampered.loc[0, "pre"] + 1e-4
        with self.assertRaises(ValueError):
            audit_group_means(tampered, metrics)
        multi = pd.DataFrame(
            [
                {"tag": "1.0.0", "release_date": "2020-01-01T00:00:00Z", "kind": "major", "pre": 1.0, "post": 2.0, "delta": 1.0},
                {"tag": "2.0.0", "release_date": "2021-01-01T00:00:00Z", "kind": "major", "pre": 2.0, "post": 4.0, "delta": 2.0},
                {"tag": "1.1.0", "release_date": "2020-02-01T00:00:00Z", "kind": "minor", "pre": 1.0, "post": 2.0, "delta": 1.0},
                {"tag": "1.0.1", "release_date": "2020-01-02T00:00:00Z", "kind": "patch", "pre": 1.0, "post": 3.0, "delta": 2.0},
                {"tag": "1.0.2", "release_date": "2020-01-03T00:00:00Z", "kind": "patch", "pre": 2.0, "post": 4.0, "delta": 2.0},
            ]
        )
        tampered_ci = build_type_summary_table(multi, n_bootstrap=100)
        tampered_ci.loc[0, "delta_ci_low"] = tampered_ci.loc[0, "delta_ci_high"] + 1.0
        with self.assertRaises(ValueError):
            audit_interval_table(tampered_ci, n_bootstrap=100)


class SummaryEntryPointTests(unittest.TestCase):
    def test_entry_point_consumes_r1_fixture_outputs_and_writes_ci_columns(self):
        windows = golden_windows()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            windows_path = root / "rq3_release_windows.csv"
            windows_meta_path = root / "rq3_release_windows_meta.json"
            metrics_path = root / "rq3_release_level_metrics.csv"
            metrics_meta_path = root / "rq3_release_level_metrics_meta.json"
            summary_path = root / "rq3_release_type_summary.csv"
            summary_meta_path = root / "rq3_release_type_summary_meta.json"

            out = windows.copy()
            out["release_date"] = pd.to_datetime(out["release_date"], utc=True).dt.strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            )
            out.to_csv(windows_path, index=False, encoding="utf-8-sig", lineterminator="\n")
            windows_meta_path.write_text(
                json.dumps(fixture_windows_meta(), ensure_ascii=False, indent=2), encoding="utf-8"
            )
            self.assertEqual(
                build_release_level_metrics(
                    [
                        "--windows",
                        str(windows_path),
                        "--windows-meta",
                        str(windows_meta_path),
                        "--output",
                        str(metrics_path),
                        "--meta-output",
                        str(metrics_meta_path),
                    ]
                ),
                0,
            )
            self.assertEqual(
                build_type_summary(
                    [
                        "--metrics",
                        str(metrics_path),
                        "--metrics-meta",
                        str(metrics_meta_path),
                        "--output",
                        str(summary_path),
                        "--meta-output",
                        str(summary_meta_path),
                    ]
                ),
                0,
            )

            summary = pd.read_csv(summary_path, encoding="utf-8-sig")
            self.assertEqual(tuple(summary.columns), OUTPUT_COLUMNS)
            self.assertEqual(summary["kind"].tolist(), ["major", "minor", "patch"])
            self.assertEqual(summary["n_releases"].tolist(), [1, 1, 1])
            self.assertTrue((summary["estimate_status"] == STATUS).all())
            self.assertTrue((summary["ci_status"] == CI_SINGLE_RELEASE).all())
            for metric in ("pre", "post", "delta"):
                self.assertTrue(summary[f"{metric}_ci_low"].isna().all())
                self.assertTrue(summary[f"{metric}_ci_high"].isna().all())
            for row, expected in zip(
                summary.itertuples(index=False),
                load_fixture()["expected_summary"],
                strict=True,
            ):
                for metric in ("pre", "post", "delta"):
                    self.assertAlmostEqual(getattr(row, metric), expected[metric], places=9)
            meta = json.loads(summary_meta_path.read_text(encoding="utf-8"))
            self.assertEqual(meta["status"], STATUS)
            self.assertEqual(meta["stage"], "D7 R2")
            self.assertFalse(meta["descriptive_only"])
            self.assertTrue(meta["exploratory_only"])
            self.assertTrue(meta["contains_intervals"])
            self.assertFalse(meta["contains_contrasts"])
            self.assertEqual(meta["inference_status"], "exploratory_not_causal")
            self.assertEqual(meta["summary"]["total_releases"], 3)
            self.assertTrue(meta["summary"]["n_sum_equals_included_releases"])
            self.assertEqual(meta["status_marking"]["csv_value"], STATUS)
            self.assertEqual(meta["inputs"]["release_level_metrics"]["rows"], 3)
            self.assertEqual(meta["bootstrap"]["seed"], BOOTSTRAP_SEED)
            self.assertEqual(meta["bootstrap"]["n_bootstrap"], N_BOOTSTRAP)
            self.assertEqual(meta["bootstrap"]["rng_algorithm"], "PCG64")
            self.assertEqual(meta["bootstrap"]["quantile_method"], "linear")
            self.assertIn("numpy_version", meta["bootstrap"])
            self.assertEqual(meta["summary"]["ci_status_by_kind"], {
                "major": CI_SINGLE_RELEASE,
                "minor": CI_SINGLE_RELEASE,
                "patch": CI_SINGLE_RELEASE,
            })
            self.assertEqual(meta["summary"]["estimable_interval_groups"], 0)
            self.assertFalse(meta["summary"]["all_estimable"])
            self.assertIsNone(meta["summary"]["interval_estimates"]["major"]["pre"]["ci_low"])
            self.assertFalse(meta["summary"]["interval_estimates"]["major"]["pre"]["estimable"])

    def test_entry_point_refuses_non_included_rows(self):
        metrics = golden_metrics()
        metrics.loc[0, "included"] = False
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            metrics_path = root / "metrics.csv"
            metrics_meta_path = root / "metrics_meta.json"
            metrics.to_csv(metrics_path, index=False, encoding="utf-8-sig")
            metrics_meta_path.write_text(
                json.dumps(
                    {
                        "summary": {
                            "included_releases": 3,
                            "counts_by_kind": {"major": 1, "minor": 1, "patch": 1},
                        }
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaises(SystemExit):
                build_type_summary(
                    [
                        "--metrics",
                        str(metrics_path),
                        "--metrics-meta",
                        str(metrics_meta_path),
                        "--output",
                        str(root / "out.csv"),
                        "--meta-output",
                        str(root / "out.json"),
                    ]
                )


if __name__ == "__main__":
    unittest.main()
