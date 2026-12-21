"""D6 R1：真实样本 release 级指标表的构表、独立复算与命令行入口测试。

只用 D5 的可手算金样做 fixture，不把样例当真实结果；真实产物另由生成入口
在 D3 的 ``rq3_release_windows.csv`` 上产生。
"""

from __future__ import annotations

import json
import math
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from analysis.rq3_release_metrics import (
    METRIC_COLUMNS,
    MetricsInputError,
    release_level_metrics,
)
from scripts.build_rq3_release_level_metrics import (
    OUTPUT_COLUMNS,
    SNAPSHOT_COLUMN,
    audit_against_windows,
    build_release_level_table,
    main,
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


def sample_windows_meta() -> dict[str, object]:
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
                "issues": {
                    "issues": 2784,
                    "pull_requests": 2875,
                    "first_created_at": "2010-04-13T03:31:11Z",
                    "last_created_at": "2026-12-17T10:08:25Z",
                    "collected_at": "2026-12-18T10:48:48+00:00",
                },
                "git": {
                    "remote": "https://github.com/pallets/flask.git",
                    "head_sha": "c" * 40,
                    "head_describe": "3.1.3-103-g49943b5a",
                },
            }
        },
    }


class BuildReleaseLevelTableTests(unittest.TestCase):
    def test_adds_inclusion_flag_and_snapshot_to_golden_metrics(self):
        result = build_release_level_table(golden_windows(), FAKE_SHA)

        self.assertEqual(tuple(result.columns), OUTPUT_COLUMNS)
        self.assertEqual(len(result), 3)
        self.assertEqual(result["tag"].tolist(), ["2.0.0", "2.1.0", "2.1.1"])
        self.assertTrue(result["included"].all())
        self.assertTrue((result[SNAPSHOT_COLUMN] == FAKE_SHA).all())
        self.assertEqual(tuple(result.columns[: len(METRIC_COLUMNS)]), METRIC_COLUMNS)
        for row, expected in zip(
            result.itertuples(index=False),
            load_fixture()["releases"],
            strict=True,
        ):
            with self.subTest(tag=row.tag):
                for metric in ("pre", "post", "delta"):
                    self.assertAlmostEqual(
                        getattr(row, metric), expected["expected"][metric], places=12
                    )
        pd.testing.assert_frame_equal(
            result.loc[:, list(METRIC_COLUMNS)], release_level_metrics(golden_windows())
        )

    def test_rejects_bad_snapshot_hash_and_invalid_windows(self):
        with self.assertRaises(ValueError):
            build_release_level_table(golden_windows(), "not-a-sha")
        broken = golden_windows().drop(index=0)
        with self.assertRaises(MetricsInputError):
            build_release_level_table(broken, FAKE_SHA)


class AuditAgainstWindowsTests(unittest.TestCase):
    def test_direct_groupby_recheck_agrees_with_pure_function(self):
        windows = golden_windows()
        metrics = build_release_level_table(windows, FAKE_SHA)
        self.assertLessEqual(audit_against_windows(metrics, windows), 1e-12)

    def test_detects_a_tampered_metric(self):
        windows = golden_windows()
        metrics = build_release_level_table(windows, FAKE_SHA)
        tampered = metrics.copy()
        tampered.loc[0, "pre"] = tampered.loc[0, "pre"] + 1e-6
        with self.assertRaises(ValueError):
            audit_against_windows(tampered, windows)


class EntryPointTests(unittest.TestCase):
    def test_entry_point_writes_table_and_meta_from_fixture_inputs(self):
        windows = golden_windows()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            windows_path = root / "rq3_release_windows.csv"
            meta_path = root / "rq3_release_windows_meta.json"
            output = root / "rq3_release_level_metrics.csv"
            output_meta = root / "rq3_release_level_metrics_meta.json"

            out = windows.copy()
            out["release_date"] = pd.to_datetime(out["release_date"], utc=True).dt.strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            )
            out.to_csv(windows_path, index=False, encoding="utf-8-sig", lineterminator="\n")
            meta_path.write_text(
                json.dumps(sample_windows_meta(), ensure_ascii=False, indent=2), encoding="utf-8"
            )

            exit_code = main(
                [
                    "--windows",
                    str(windows_path),
                    "--windows-meta",
                    str(meta_path),
                    "--output",
                    str(output),
                    "--meta-output",
                    str(output_meta),
                ]
            )

            self.assertEqual(exit_code, 0)
            written = pd.read_csv(output, encoding="utf-8-sig")
            self.assertEqual(tuple(written.columns), OUTPUT_COLUMNS)
            self.assertEqual(len(written), 3)
            self.assertTrue(written["included"].all())
            self.assertEqual(written[SNAPSHOT_COLUMN].nunique(), 1)
            self.assertEqual(written[SNAPSHOT_COLUMN].str.len().unique().tolist(), [64])
            for row in written.itertuples(index=False):
                self.assertTrue(math.isfinite(row.pre))
                self.assertAlmostEqual(row.delta, row.post - row.pre, places=9)
            meta = json.loads(output_meta.read_text(encoding="utf-8"))
            self.assertEqual(meta["table"], "rq3_release_level_metrics")
            self.assertEqual(meta["stage"], "D6 R1")
            self.assertFalse(meta["contains_intervals"])
            self.assertEqual(meta["summary"]["rows"], 3)
            self.assertEqual(meta["summary"]["counts_by_kind"], {"major": 1, "minor": 1, "patch": 1})
            self.assertTrue(meta["inclusion"]["all_rows_included"])
            self.assertEqual(meta["inputs"]["release_windows"]["rows"], 48)


if __name__ == "__main__":
    unittest.main()
