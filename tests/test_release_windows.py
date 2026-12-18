"""RQ3 事件窗口输入契约与读取器的 schema 测试（D3 R1）。"""

from __future__ import annotations

import csv
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path

import pandas as pd

from analysis.release_windows import (
    EXPECTED_OFFSETS,
    REQUIRED_COLUMNS,
    EventWindowContractError,
    attach_shared_kind,
    read_rq2_event_windows,
)


def _valid_rows(
    *,
    tag: str = "2.0.1",
    kind: str = "patch",
    release_date: str = "2020-01-01T02:00:00+02:00",
    baseline: float = 2.0,
) -> list[dict[str, object]]:
    rows = []
    for offset in EXPECTED_OFFSETS:
        count = 1 if offset in (-1, 0) else 0
        rows.append(
            {
                "tag": tag,
                "release_date": release_date,
                "kind": kind,
                "week_offset": offset,
                "bug_count": count,
                "baseline_weekly_bugs": baseline,
                "ratio": count / baseline if baseline > 0 else "",
            }
        )
    return rows


@contextmanager
def _write_csv(rows, columns=REQUIRED_COLUMNS):
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "rq2_event_windows.csv"
        with path.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(columns))
            writer.writeheader()
            for row in rows:
                writer.writerow({column: row.get(column, "") for column in columns})
        yield path


class ReadRq2EventWindowsTests(unittest.TestCase):
    def test_valid_sample_is_read_with_expected_types_and_utc_normalization(self):
        with _write_csv(_valid_rows()) as path:
            frame = read_rq2_event_windows(path)

        self.assertEqual(list(frame.columns), list(REQUIRED_COLUMNS))
        self.assertEqual(len(frame), 16)
        self.assertEqual(frame["week_offset"].tolist(), list(EXPECTED_OFFSETS))
        self.assertEqual(str(frame["release_date"].dtype), "datetime64[ns, UTC]")
        self.assertEqual(
            frame["release_date"].iloc[0], pd.Timestamp("2020-01-01T00:00:00Z")
        )
        self.assertTrue((frame["tag"] == "2.0.1").all())
        self.assertTrue((frame["kind"] == "patch").all())
        self.assertEqual(frame["bug_count"].tolist(), [1 if k in (-1, 0) else 0 for k in EXPECTED_OFFSETS])
        self.assertTrue((frame["baseline_weekly_bugs"] == 2.0).all())
        self.assertAlmostEqual(float(frame.loc[frame["week_offset"] == 0, "ratio"].iloc[0]), 0.5)

    def test_different_utc_offsets_normalize_to_same_utc_instant(self):
        rows = _valid_rows(release_date="2024-03-01T00:30:00+08:00")
        with _write_csv(rows) as path:
            frame = read_rq2_event_windows(path)
        self.assertEqual(frame["release_date"].iloc[0], pd.Timestamp("2024-02-29T16:30:00Z"))
        self.assertEqual(str(frame["release_date"].dt.tz), "UTC")

    def test_missing_required_column_is_a_readable_error(self):
        columns = [column for column in REQUIRED_COLUMNS if column != "ratio"]
        with _write_csv(_valid_rows(), columns=columns) as path:
            with self.assertRaises(EventWindowContractError) as context:
                read_rq2_event_windows(path)
        message = str(context.exception)
        self.assertIn("缺少必需列", message)
        self.assertIn("ratio", message)
        self.assertIn("baseline_weekly_bugs", message)

    def test_wrong_week_offset_type_names_row_tag_and_offset(self):
        rows = _valid_rows()
        rows[3]["week_offset"] = "1.5"
        with _write_csv(rows) as path:
            with self.assertRaises(EventWindowContractError) as context:
                read_rq2_event_windows(path)
        message = str(context.exception)
        self.assertIn("week_offset", message)
        self.assertIn("整数", message)
        self.assertIn("'2.0.1'", message)
        self.assertIn("'1.5'", message)

    def test_bad_numeric_values_are_rejected_with_row_context(self):
        cases = [
            ("bug_count", "3.5"),
            ("bug_count", "-1"),
            ("baseline_weekly_bugs", "abc"),
            ("baseline_weekly_bugs", "-0.5"),
            ("baseline_weekly_bugs", "nan"),
            ("ratio", "inf"),
            ("ratio", "-0.1"),
            ("ratio", "not-a-number"),
        ]
        for column, value in cases:
            with self.subTest(column=column, value=value):
                rows = _valid_rows()
                rows[0][column] = value
                with _write_csv(rows) as path:
                    with self.assertRaises(EventWindowContractError) as context:
                        read_rq2_event_windows(path)
                message = str(context.exception)
                self.assertIn(column, message)
                self.assertIn("'2.0.1'", message)
                self.assertIn("week_offset='-8'", message)

    def test_rate_and_baseline_are_not_recomputed_by_reader(self):
        rows = _valid_rows()
        rows[0]["ratio"] = 99.0
        with _write_csv(rows) as path:
            frame = read_rq2_event_windows(path)
        self.assertEqual(float(frame.loc[0, "ratio"]), 99.0)

    def test_naive_datetime_is_rejected_instead_of_assumed_utc(self):
        for value in ("2020-01-01T00:00:00", "2020-01-01", "not-a-date", ""):
            with self.subTest(value=value):
                with _write_csv(_valid_rows(release_date=value)) as path:
                    with self.assertRaises(EventWindowContractError) as context:
                        read_rq2_event_windows(path)
                self.assertIn("release_date", str(context.exception))
                self.assertIn("'2.0.1'", str(context.exception))

    def test_nonformal_tag_and_invalid_kind_are_rejected_with_context(self):
        with _write_csv(_valid_rows(tag="2.0.0rc1", kind="patch")) as path:
            with self.assertRaises(EventWindowContractError) as context:
                read_rq2_event_windows(path)
        self.assertIn("正式发布标签", str(context.exception))
        self.assertIn("2.0.0rc1", str(context.exception))

        rows = _valid_rows()
        rows[0]["kind"] = "feature"
        with _write_csv(rows) as path:
            with self.assertRaises(EventWindowContractError) as context:
                read_rq2_event_windows(path)
        message = str(context.exception)
        self.assertIn("kind", message)
        self.assertIn("feature", message)
        self.assertIn("'2.0.1'", message)
        self.assertIn("week_offset='-8'", message)

    def test_blank_ratio_is_kept_as_missing_not_zero(self):
        rows = _valid_rows(baseline=0.0)
        with _write_csv(rows) as path:
            frame = read_rq2_event_windows(path)
        self.assertTrue(frame["ratio"].isna().all())
        self.assertTrue((frame["baseline_weekly_bugs"] == 0.0).all())

    def test_empty_table_and_missing_file_are_readable_errors(self):
        with _write_csv([]) as path:
            with self.assertRaises(EventWindowContractError) as context:
                read_rq2_event_windows(path)
        self.assertIn("没有数据行", str(context.exception))

        with self.assertRaises(EventWindowContractError) as context:
            read_rq2_event_windows("does-not-exist.csv")
        self.assertIn("找不到", str(context.exception))


class AttachSharedKindTests(unittest.TestCase):
    def test_shared_classifier_replaces_p2_kind_and_keeps_original_for_audit(self):
        rows = (
            _valid_rows(tag="0.11", kind="patch")
            + _valid_rows(tag="2.0.1", kind="patch")
            + _valid_rows(tag="2.1.0", kind="minor")
        )
        with _write_csv(rows) as path:
            original = read_rq2_event_windows(path)

        connected = attach_shared_kind(original)

        first = connected.groupby("tag", sort=False).first()
        self.assertEqual(first.loc["0.11", "kind"], "minor")
        self.assertEqual(first.loc["0.11", "kind_p2"], "patch")
        self.assertFalse(bool(first.loc["0.11", "kind_agrees"]))
        self.assertEqual(first.loc["2.0.1", "kind"], "patch")
        self.assertEqual(first.loc["2.1.0", "kind"], "minor")
        self.assertTrue(bool(first.loc["2.1.0", "kind_agrees"]))
        # 入参不被修改：原表的 kind 仍是 P2 输入值，也没有多出审计列。
        self.assertEqual(set(original["kind"]), {"patch", "minor"})
        self.assertNotIn("kind_p2", original.columns)
        self.assertNotIn("kind_agrees", original.columns)

    def test_attach_shared_kind_is_idempotent(self):
        with _write_csv(_valid_rows(tag="0.12", kind="patch")) as path:
            original = read_rq2_event_windows(path)
        once = attach_shared_kind(original)
        twice = attach_shared_kind(once)
        self.assertEqual(twice["kind"].tolist(), ["minor"] * 16)
        self.assertEqual(twice["kind_p2"].tolist(), ["patch"] * 16)
        self.assertFalse(bool(twice["kind_agrees"].any()))

    def test_attach_shared_kind_rejects_invalid_tag(self):
        frame = pd.DataFrame({"tag": ["2.0.0rc1"], "kind": ["patch"]})
        with self.assertRaises(ValueError):
            attach_shared_kind(frame)


if __name__ == "__main__":
    unittest.main()
