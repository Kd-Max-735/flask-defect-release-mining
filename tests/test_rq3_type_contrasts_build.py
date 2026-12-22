"""D7 R3：三个类型间两两 Δ 均值差、同套重采样 CI 与代数审计测试。

只用手算/小型合成 fixture；真实 44 个 release 的对比表由
``python -m scripts.build_rq3_type_contrasts`` 在 D6/D7 R2 真实产物上生成。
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
    CONTRAST_COLUMNS,
    N_BOOTSTRAP,
    bootstrap_inference,
    compute_contrasts,
)
from scripts.build_rq3_release_level_metrics import (
    build_release_level_table,
)
from scripts.build_rq3_release_type_summary import (
    build_type_summary_table,
    main as build_type_summary,
)
from scripts.build_rq3_type_contrasts import (
    OUTPUT_COLUMNS,
    audit_contrast_table,
    audit_group_ci_reproduction,
    build_contrast_table,
    main as build_type_contrasts,
)

FAKE_SHA = "a" * 64


def multi_metrics() -> pd.DataFrame:
    """2 major / 3 minor / 4 patch；手算 Δ̄ = 3, 4/3, 1。"""

    specs = [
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
    return pd.DataFrame.from_records(records)


def with_contract_columns(metrics: pd.DataFrame) -> pd.DataFrame:
    frame = metrics.copy()
    frame["baseline_weekly_bugs"] = 1.0
    frame["included"] = True
    frame["input_snapshot_sha256"] = FAKE_SHA
    return frame


def metrics_meta_for(metrics: pd.DataFrame) -> dict[str, object]:
    counts = {kind: int((metrics["kind"] == kind).sum()) for kind in RELEASE_TYPES}
    return {
        "summary": {
            "rows": int(len(metrics)),
            "included_releases": int(len(metrics)),
            "counts_by_kind": counts,
            "all_included_flag_true": True,
        },
        "inputs": {},
    }


class ContrastTableTests(unittest.TestCase):
    def test_three_presets_point_estimates_are_delta_differences_with_cis(self):
        metrics = multi_metrics()
        table = build_contrast_table(metrics, n_bootstrap=1500, seed=BOOTSTRAP_SEED)

        self.assertEqual(tuple(table.columns), OUTPUT_COLUMNS)
        self.assertEqual(
            table["contrast"].tolist(), ["major-minor", "major-patch", "minor-patch"]
        )
        self.assertTrue((table["metric"] == "delta").all())
        self.assertEqual(table["ci_status"].tolist(), [CI_ESTIMABLE] * 3)
        self.assertEqual(int(table.loc[0, "n_a"]), 2)
        self.assertEqual(int(table.loc[0, "n_b"]), 3)
        self.assertEqual(int(table.loc[1, "n_a"]), 2)
        self.assertEqual(int(table.loc[1, "n_b"]), 4)
        self.assertEqual(int(table.loc[2, "n_a"]), 3)
        self.assertEqual(int(table.loc[2, "n_b"]), 4)
        self.assertTrue((table["ci_seed"] == BOOTSTRAP_SEED).all())
        self.assertTrue((table["ci_n_bootstrap"] == 1500).all())

        estimates = table.set_index("contrast")
        self.assertAlmostEqual(float(estimates.loc["major-minor", "delta_a"]), 3.0, places=12)
        self.assertAlmostEqual(float(estimates.loc["major-minor", "delta_b"]), 4.0 / 3.0, places=12)
        self.assertAlmostEqual(
            float(estimates.loc["major-minor", "estimate"]), 3.0 - 4.0 / 3.0, places=12
        )
        self.assertAlmostEqual(float(estimates.loc["major-patch", "estimate"]), 2.0, places=12)
        self.assertAlmostEqual(
            float(estimates.loc["minor-patch", "estimate"]), 1.0 / 3.0, places=12
        )
        for row in table.itertuples(index=False):
            low = float(row.ci_low)
            high = float(row.ci_high)
            self.assertTrue(math.isfinite(low))
            self.assertTrue(math.isfinite(high))
            self.assertLessEqual(low, high)
        # 点估计代数恒等：(major-patch) = (major-minor) + (minor-patch)。
        self.assertAlmostEqual(
            float(estimates.loc["major-patch", "estimate"]),
            float(estimates.loc["major-minor", "estimate"])
            + float(estimates.loc["minor-patch", "estimate"]),
            places=12,
        )

    def test_contrast_table_matches_same_bootstrap_inference_and_audit(self):
        metrics = multi_metrics()
        n_bootstrap = 900
        seed = 424242
        group_summary, core = bootstrap_inference(metrics, n_bootstrap=n_bootstrap, seed=seed)
        table = build_contrast_table(metrics, n_bootstrap=n_bootstrap, seed=seed)
        self.assertEqual(tuple(core.columns), CONTRAST_COLUMNS)
        for column in (
            "contrast",
            "kind_a",
            "kind_b",
            "n_a",
            "n_b",
            "delta_a",
            "delta_b",
            "estimate",
            "ci_low",
            "ci_high",
            "ci_status",
        ):
            pd.testing.assert_series_equal(table[column], core[column], check_names=False)
        direct = compute_contrasts(metrics, n_bootstrap=n_bootstrap, seed=seed)
        pd.testing.assert_frame_equal(core, direct)

        summary_table = build_type_summary_table(metrics, n_bootstrap=n_bootstrap, seed=seed)
        audit = audit_contrast_table(
            table, group_summary, seed=seed, n_bootstrap=n_bootstrap
        )
        self.assertLessEqual(audit["max_abs_point_vs_group_delta"], 1e-12)
        self.assertLessEqual(audit["max_abs_algebra_residual_major_patch_vs_sum"], 1e-12)
        difference = audit_group_ci_reproduction(
            group_summary, summary_table, seed=seed, n_bootstrap=n_bootstrap
        )
        self.assertLessEqual(difference, 1e-12)

    def test_main_contrast_is_delta_difference_not_post_difference(self):
        metrics = pd.DataFrame(
            [
                {"tag": "1.0.0", "release_date": "2020-01-01T00:00:00Z", "kind": "major", "pre": 10.0, "post": 12.0, "delta": 2.0},
                {"tag": "2.0.0", "release_date": "2021-01-01T00:00:00Z", "kind": "major", "pre": 8.0, "post": 12.0, "delta": 4.0},
                {"tag": "1.1.0", "release_date": "2020-02-01T00:00:00Z", "kind": "minor", "pre": 0.0, "post": 5.0, "delta": 5.0},
                {"tag": "1.2.0", "release_date": "2020-03-01T00:00:00Z", "kind": "minor", "pre": 2.0, "post": 5.0, "delta": 3.0},
                {"tag": "1.0.1", "release_date": "2020-01-02T00:00:00Z", "kind": "patch", "pre": 1.0, "post": 2.0, "delta": 1.0},
                {"tag": "1.0.2", "release_date": "2020-01-03T00:00:00Z", "kind": "patch", "pre": 1.0, "post": 2.0, "delta": 1.0},
            ]
        )
        table = build_contrast_table(metrics, n_bootstrap=400, seed=5).set_index("contrast")
        row = table.loc["major-minor"]
        self.assertAlmostEqual(float(row["delta_a"]), 3.0, places=12)
        self.assertAlmostEqual(float(row["delta_b"]), 4.0, places=12)
        # Δ 组间差 = 3 − 4 = −1；而 Post 组间差 = 12 − 5 = +7，符号相反。
        self.assertAlmostEqual(float(row["estimate"]), -1.0, places=12)
        self.assertNotAlmostEqual(
            float(row["estimate"]), 12.0 - 5.0, places=6
        )
        self.assertEqual(row["ci_status"], CI_ESTIMABLE)

    def test_degenerate_groups_suppress_contrast_ci(self):
        single = pd.DataFrame(
            [
                {"tag": "1.0.0", "release_date": "2020-01-01T00:00:00Z", "kind": "major", "pre": 1.0, "post": 3.0, "delta": 2.0},
                {"tag": "1.1.0", "release_date": "2020-02-01T00:00:00Z", "kind": "minor", "pre": 1.0, "post": 2.0, "delta": 1.0},
                {"tag": "1.2.0", "release_date": "2020-03-01T00:00:00Z", "kind": "minor", "pre": 2.0, "post": 4.0, "delta": 2.0},
                {"tag": "1.0.1", "release_date": "2020-01-02T00:00:00Z", "kind": "patch", "pre": 2.0, "post": 3.0, "delta": 1.0},
                {"tag": "1.0.2", "release_date": "2020-01-03T00:00:00Z", "kind": "patch", "pre": 4.0, "post": 6.0, "delta": 2.0},
            ]
        )
        table = build_contrast_table(single, n_bootstrap=300, seed=5).set_index("contrast")
        for label in ("major-minor", "major-patch"):
            row = table.loc[label]
            self.assertEqual(row["ci_status"], CI_SINGLE_RELEASE)
            self.assertTrue(math.isfinite(float(row["estimate"])))
            self.assertTrue(math.isnan(float(row["ci_low"])))
            self.assertTrue(math.isnan(float(row["ci_high"])))
        self.assertEqual(table.loc["minor-patch", "ci_status"], CI_ESTIMABLE)
        self.assertTrue(math.isfinite(float(table.loc["minor-patch", "ci_low"])))

        empty = single.loc[single["kind"] != "major"].reset_index(drop=True)
        table_empty = build_contrast_table(empty, n_bootstrap=300, seed=5).set_index("contrast")
        for label in ("major-minor", "major-patch"):
            row = table_empty.loc[label]
            self.assertEqual(row["ci_status"], CI_EMPTY_GROUP)
            for column in ("estimate", "ci_low", "ci_high"):
                self.assertTrue(math.isnan(float(row[column])))
        self.assertEqual(table_empty.loc["minor-patch", "ci_status"], CI_ESTIMABLE)

    def test_audit_detects_tampered_estimate_ci_direction_or_schema(self):
        metrics = multi_metrics()
        table = build_contrast_table(metrics, n_bootstrap=300, seed=5)
        summary, _ = bootstrap_inference(metrics, n_bootstrap=300, seed=5)
        audit_contrast_table(table, summary, seed=5, n_bootstrap=300)

        bad_estimate = table.copy()
        bad_estimate.loc[0, "estimate"] = bad_estimate.loc[0, "estimate"] + 0.01
        with self.assertRaises(ValueError):
            audit_contrast_table(bad_estimate, summary, seed=5, n_bootstrap=300)

        bad_ci = table.copy()
        bad_ci.loc[0, "ci_low"] = bad_ci.loc[0, "ci_high"] + 1.0
        with self.assertRaises(ValueError):
            audit_contrast_table(bad_ci, summary, seed=5, n_bootstrap=300)

        bad_metric = table.copy()
        bad_metric["metric"] = "post"
        with self.assertRaises(ValueError):
            audit_contrast_table(bad_metric, summary, seed=5, n_bootstrap=300)

        bad_order = table.iloc[[0, 2, 1]].reset_index(drop=True)
        with self.assertRaises(ValueError):
            audit_contrast_table(bad_order, summary, seed=5, n_bootstrap=300)


class ContrastEntryPointTests(unittest.TestCase):
    def _write_inputs(self, root: Path) -> tuple[pd.DataFrame, Path, Path, Path]:
        metrics = with_contract_columns(multi_metrics())
        metrics_path = root / "rq3_release_level_metrics.csv"
        metrics_meta_path = root / "rq3_release_level_metrics_meta.json"
        summary_path = root / "rq3_release_type_summary.csv"
        summary_meta_path = root / "rq3_release_type_summary_meta.json"
        metrics.to_csv(metrics_path, index=False, encoding="utf-8-sig", lineterminator="\n")
        metrics_meta_path.write_text(
            json.dumps(metrics_meta_for(metrics), ensure_ascii=False, indent=2), encoding="utf-8"
        )
        code = build_type_summary(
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
        )
        self.assertEqual(code, 0)
        return metrics, metrics_path, metrics_meta_path, summary_path

    def test_entry_point_writes_contrasts_and_meta_with_audits(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, metrics_path, metrics_meta_path, summary_path = self._write_inputs(root)
            output_path = root / "rq3_type_contrasts.csv"
            meta_path = root / "rq3_type_contrasts_meta.json"
            code = build_type_contrasts(
                [
                    "--metrics",
                    str(metrics_path),
                    "--metrics-meta",
                    str(metrics_meta_path),
                    "--summary",
                    str(summary_path),
                    "--output",
                    str(output_path),
                    "--meta-output",
                    str(meta_path),
                ]
            )
            self.assertEqual(code, 0)
            table = pd.read_csv(output_path, encoding="utf-8-sig")
            self.assertEqual(tuple(table.columns), OUTPUT_COLUMNS)
            self.assertEqual(
                table["contrast"].tolist(), ["major-minor", "major-patch", "minor-patch"]
            )
            self.assertTrue((table["ci_status"] == CI_ESTIMABLE).all())
            self.assertTrue(table["ci_low"].map(math.isfinite).all())
            self.assertTrue(table["ci_high"].map(math.isfinite).all())
            self.assertTrue((table["ci_low"] <= table["ci_high"]).all())
            self.assertTrue((table["ci_seed"] == BOOTSTRAP_SEED).all())
            self.assertTrue((table["ci_n_bootstrap"] == N_BOOTSTRAP).all())
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            self.assertEqual(meta["table"], "rq3_type_contrasts")
            self.assertEqual(meta["stage"], "D7 R3")
            self.assertTrue(meta["exploratory_only"])
            self.assertTrue(meta["contains_intervals"])
            self.assertTrue(meta["contains_contrasts"])
            self.assertEqual(meta["bootstrap"]["seed"], BOOTSTRAP_SEED)
            self.assertEqual(meta["bootstrap"]["n_bootstrap"], N_BOOTSTRAP)
            self.assertEqual(meta["bootstrap"]["rng_algorithm"], "PCG64")
            self.assertTrue(meta["bootstrap"]["same_resampling_as_group_ci"])
            self.assertTrue(meta["audits"]["same_resampling_as_summary_csv"])
            self.assertLessEqual(meta["audits"]["max_abs_group_ci_reproduction_vs_summary_csv"], 1e-8)
            self.assertLessEqual(meta["audits"]["max_abs_algebra_residual_major_patch_vs_sum"], 1e-9)
            self.assertEqual(meta["summary"]["rows"], 3)
            self.assertTrue(meta["summary"]["all_estimable"])
            self.assertEqual(meta["summary"]["counts_by_kind"], {"major": 2, "minor": 3, "patch": 4})
            self.assertIn("release_type_summary", meta["inputs"])
            self.assertIn("release_level_metrics", meta["inputs"])
            self.assertIn("major-minor", meta["summary"]["contrasts"])
            self.assertEqual(meta["method"]["contrast_family"], [
                "major-minor", "major-patch", "minor-patch"
            ])

    def test_entry_point_refuses_summary_ci_from_different_resampling(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, metrics_path, metrics_meta_path, summary_path = self._write_inputs(root)
            tampered = pd.read_csv(summary_path, encoding="utf-8-sig")
            tampered.loc[tampered["kind"] == "major", "delta_ci_low"] = (
                tampered.loc[tampered["kind"] == "major", "delta_ci_low"] + 0.25
            )
            tampered_path = root / "tampered_summary.csv"
            tampered.to_csv(tampered_path, index=False, encoding="utf-8-sig", lineterminator="\n")
            with self.assertRaises(SystemExit):
                build_type_contrasts(
                    [
                        "--metrics",
                        str(metrics_path),
                        "--metrics-meta",
                        str(metrics_meta_path),
                        "--summary",
                        str(tampered_path),
                        "--output",
                        str(root / "out.csv"),
                        "--meta-output",
                        str(root / "out.json"),
                    ]
                )


class GoldenFixtureReuseTests(unittest.TestCase):
    def test_golden_fixture_three_single_release_groups_give_all_na_contrast_ci(self):
        fixture = json.loads(
            (Path(__file__).resolve().parent / "fixtures" / "rq3_release_metrics_golden.json")
            .read_text(encoding="utf-8")
        )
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
        windows = pd.DataFrame.from_records(records)
        metrics = build_release_level_table(windows, FAKE_SHA)
        table = build_contrast_table(metrics, n_bootstrap=200, seed=BOOTSTRAP_SEED)
        self.assertEqual(table["ci_status"].tolist(), [CI_SINGLE_RELEASE] * 3)
        for row in table.itertuples(index=False):
            self.assertTrue(math.isfinite(float(row.estimate)))
            self.assertTrue(math.isnan(float(row.ci_low)))
            self.assertTrue(math.isnan(float(row.ci_high)))


if __name__ == "__main__":
    unittest.main()
