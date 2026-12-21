"""D3 R3 窗口底表纳入/排除规则的正反例测试。"""

from __future__ import annotations

import unittest

import pandas as pd

from analysis.release_windows import EXPECTED_OFFSETS, EventWindowContractError
from scripts.build_rq3_release_windows import select_included_windows

COVERAGE_START = pd.Timestamp("2010-04-13T03:31:11Z")
COVERAGE_END = pd.Timestamp("2026-12-18T10:48:48Z")


def _window(
    tag: str,
    anchor: str,
    kind: str,
    *,
    baseline: float = 1.0,
    drop_offset: int | None = None,
) -> list[dict[str, object]]:
    records = []
    for offset in EXPECTED_OFFSETS:
        if offset == drop_offset:
            continue
        count = 1 if offset == 0 else 0
        records.append(
            {
                "tag": tag,
                "release_date": pd.Timestamp(anchor),
                "kind": kind,
                "week_offset": offset,
                "bug_count": count,
                "baseline_weekly_bugs": baseline,
                "ratio": count / baseline if baseline > 0 else float("nan"),
            }
        )
    return records


def _inventory(rows: list[tuple[str, str, str]]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "tag": [row[0] for row in rows],
            "release_date": [pd.Timestamp(row[1]) for row in rows],
            "kind": [row[2] for row in rows],
        }
    )


class SelectIncludedWindowsTests(unittest.TestCase):
    def test_includes_complete_covered_releases_and_marks_background(self):
        inventory = _inventory(
            [
                ("0.10.1", "2013-06-14T08:54:07Z", "patch"),
                ("2.0.1", "2021-05-21T15:52:43Z", "patch"),
                ("2.1.0", "2022-03-28T19:12:29Z", "minor"),
                ("3.0.0", "2023-09-30T14:26:06Z", "major"),
            ]
        )
        windows = pd.DataFrame(
            _window("2.0.1", "2021-05-21T15:52:43Z", "patch")
            + _window("2.1.0", "2022-03-28T19:12:29Z", "minor")
            + _window("3.0.0", "2023-09-30T14:26:06Z", "major")
        )
        included, report = select_included_windows(
            inventory,
            windows,
            coverage_start=COVERAGE_START,
            coverage_end=COVERAGE_END,
        )

        self.assertEqual(report.candidates, ("2.0.1", "2.1.0", "3.0.0"))
        self.assertEqual(report.included, report.candidates)
        self.assertEqual(report.exclusions, ())
        self.assertEqual(len(report.background), 1)
        self.assertEqual(report.background[0]["tag"], "0.10.1")
        self.assertEqual(report.background[0]["reason"], "before_2015_background")
        self.assertEqual(len(included), 48)
        self.assertEqual(included["tag"].nunique(), 3)
        self.assertEqual(included["week_offset"].min(), -8)
        self.assertEqual(included["week_offset"].max(), 7)
        self.assertTrue((included.groupby("tag").size() == 16).all())
        self.assertEqual(included["tag"].unique().tolist(), ["2.0.1", "2.1.0", "3.0.0"])

    def test_every_exclusion_reason_is_recorded_with_tag_and_all_reasons(self):
        inventory = _inventory(
            [
                ("2.0.1", "2021-05-21T15:52:43Z", "patch"),
                ("2.1.0", "2022-03-28T19:12:29Z", "minor"),
                ("2.2.0", "2022-08-02T00:14:22Z", "minor"),
                ("2.3.0", "2023-04-25T18:36:50Z", "minor"),
                ("2.3.1", "2023-04-25T20:14:58Z", "patch"),
                ("3.0.0", "2023-09-30T14:26:06Z", "major"),
                ("3.1.0", "2024-11-13T18:20:14Z", "minor"),
            ]
        )
        windows = pd.DataFrame(
            _window("2.0.1", "2021-05-21T15:52:43Z", "patch")
            + _window("2.1.0", "2022-03-28T19:12:29Z", "minor", drop_offset=0)
            + _window("2.2.0", "2022-08-02T00:14:22Z", "minor", baseline=0.0)
            + _window("2.3.0", "2023-04-25T18:36:50Z", "minor")
            + _window("3.0.0", "2023-09-30T14:26:06Z", "major")
            + _window("3.1.0", "2024-11-13T18:20:14Z", "minor")
        )
        # 2.3.0 完全不在窗口表；2.2.0 baseline=0；3.0.0 coverage_end 不足；
        # 3.1.0 coverage_end 不足；2.1.0 缺一个 offset。
        windows = windows[~((windows["tag"] == "2.3.0"))].reset_index(drop=True)
        included, report = select_included_windows(
            inventory,
            windows,
            coverage_start=pd.Timestamp("2017-01-01T00:00:00Z"),
            coverage_end=pd.Timestamp("2023-11-01T00:00:00Z"),
        )

        self.assertEqual(report.included, ("2.0.1",))
        by_tag = {item["tag"]: item for item in report.exclusions}
        self.assertEqual(set(by_tag), {"2.1.0", "2.2.0", "2.3.0", "3.0.0", "3.1.0", "2.3.1"})
        self.assertEqual([r["code"] for r in by_tag["2.1.0"]["reasons"]], ["window_rows_incomplete"])
        self.assertEqual(
            [r["code"] for r in by_tag["2.2.0"]["reasons"]],
            ["baseline_nonpositive"],
        )
        self.assertEqual(
            [r["code"] for r in by_tag["2.3.0"]["reasons"]], ["window_rows_incomplete"]
        )
        self.assertIn("coverage_incomplete", [r["code"] for r in by_tag["3.0.0"]["reasons"]])
        self.assertIn("coverage_incomplete", [r["code"] for r in by_tag["3.1.0"]["reasons"]])
        self.assertEqual([r["code"] for r in by_tag["2.3.1"]["reasons"]], ["window_rows_incomplete"])
        self.assertEqual(len(included), 16)

    def test_coverage_boundaries_are_inclusive(self):
        anchor = pd.Timestamp("2021-05-21T15:52:43Z")
        inventory = _inventory([("2.0.1", str(anchor), "patch")])
        windows = pd.DataFrame(_window("2.0.1", str(anchor), "patch"))
        included, report = select_included_windows(
            inventory,
            windows,
            coverage_start=anchor - pd.Timedelta(weeks=26),
            coverage_end=anchor + pd.Timedelta(weeks=8),
        )
        self.assertEqual(report.included, ("2.0.1",))
        self.assertEqual(report.exclusions, ())
        self.assertEqual(len(included), 16)

        _included, report = select_included_windows(
            inventory,
            windows,
            coverage_start=anchor - pd.Timedelta(weeks=26) + pd.Timedelta(seconds=1),
            coverage_end=anchor + pd.Timedelta(weeks=8),
        )
        self.assertEqual(report.included, ())
        self.assertEqual(report.exclusions[0]["reasons"][0]["code"], "coverage_incomplete")

    def test_window_tag_missing_from_inventory_is_an_error(self):
        inventory = _inventory([("2.0.1", "2021-05-21T15:52:43Z", "patch")])
        windows = pd.DataFrame(
            _window("2.0.1", "2021-05-21T15:52:43Z", "patch")
            + _window("2.1.0", "2022-03-28T19:12:29Z", "minor")
        )
        with self.assertRaises(EventWindowContractError):
            select_included_windows(
                inventory,
                windows,
                coverage_start=COVERAGE_START,
                coverage_end=COVERAGE_END,
            )


if __name__ == "__main__":
    unittest.main()
