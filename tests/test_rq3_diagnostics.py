"""D4 R1 窗口重叠、低基线、贪心子集与覆盖诊断的纯函数测试。"""

from __future__ import annotations

import unittest
from datetime import timedelta

import pandas as pd

from analysis.release_windows import EXPECTED_OFFSETS
from analysis.rq3_diagnostics import (
    DIAGNOSTIC_COLUMNS,
    DiagnosticsInputError,
    diagnose_release_windows,
)

BASE_ANCHOR = pd.Timestamp("2024-01-01T00:00:00Z")
COVERAGE_START = pd.Timestamp("2010-01-01T00:00:00Z")
COVERAGE_END = pd.Timestamp("2030-01-01T00:00:00Z")


def _window(
    tag: str,
    anchor: pd.Timestamp | str,
    *,
    kind: str = "patch",
    baseline: float = 1.5,
    offsets: tuple[int, ...] = EXPECTED_OFFSETS,
) -> list[dict[str, object]]:
    return [
        {
            "tag": tag,
            "release_date": anchor,
            "kind": kind,
            "baseline_weekly_bugs": baseline,
            "week_offset": offset,
        }
        for offset in offsets
    ]


def _frame(*groups: list[dict[str, object]]) -> pd.DataFrame:
    return pd.DataFrame([row for group in groups for row in group])


class DiagnoseReleaseWindowsTests(unittest.TestCase):
    def test_single_release_does_not_overlap_itself_and_is_greedy_selected(self):
        frame = _frame(_window("1.0.0", BASE_ANCHOR))
        result = diagnose_release_windows(
            frame, coverage_start=COVERAGE_START, coverage_end=COVERAGE_END
        )

        self.assertEqual(tuple(result.columns), DIAGNOSTIC_COLUMNS)
        self.assertEqual(len(result), 1)
        row = result.iloc[0]
        self.assertEqual(row["tag"], "1.0.0")
        self.assertEqual(row["overlap_count"], 0)
        self.assertFalse(row["overlaps_any"])
        self.assertEqual(row["overlap_tags"], "")
        self.assertEqual(row["overlap_fraction"], 0.0)
        self.assertTrue(row["greedy_nonoverlap"])
        self.assertEqual(row["greedy_accepted_order"], 1)
        self.assertTrue(row["coverage_complete"])
        self.assertTrue(row["window_complete"])

    def test_boundary_touching_is_not_overlap_but_one_second_is(self):
        touching = _frame(
            _window("1.0.0", BASE_ANCHOR),
            _window("1.0.1", BASE_ANCHOR + pd.Timedelta(weeks=16)),
        )
        result = diagnose_release_windows(
            touching, coverage_start=COVERAGE_START, coverage_end=COVERAGE_END
        )
        self.assertFalse(result["overlaps_any"].any())
        self.assertTrue(result["greedy_nonoverlap"].all())
        self.assertEqual(result["greedy_accepted_order"].tolist(), [1, 2])
        self.assertTrue((result["overlap_fraction"] == 0.0).all())

        touching.loc[touching["tag"] == "1.0.1", "release_date"] = (
            BASE_ANCHOR + pd.Timedelta(weeks=16) - pd.Timedelta(seconds=1)
        )
        result = diagnose_release_windows(
            touching, coverage_start=COVERAGE_START, coverage_end=COVERAGE_END
        )
        self.assertTrue(result["overlaps_any"].all())
        self.assertEqual(result["overlap_tags"].tolist(), ["1.0.1", "1.0.0"])
        self.assertEqual(result["overlap_count"].tolist(), [1, 1])
        expected_fraction = float(timedelta(seconds=1) / timedelta(weeks=16))
        self.assertAlmostEqual(result.iloc[0]["overlap_fraction"], expected_fraction, places=12)
        self.assertAlmostEqual(result.iloc[1]["overlap_fraction"], expected_fraction, places=12)
        # 第二个窗口只比第一个晚 1 秒，贪心只接受更早的 1.0.0。
        self.assertEqual(result["greedy_nonoverlap"].tolist(), [True, False])
        self.assertEqual(result["greedy_accepted_order"].tolist(), [1, 0])

    def test_overlap_fraction_uses_union_not_sum_of_pairwise_overlaps(self):
        frame = _frame(
            _window("left", BASE_ANCHOR - pd.Timedelta(weeks=4)),
            _window("center", BASE_ANCHOR),
            _window("right", BASE_ANCHOR + pd.Timedelta(weeks=4)),
        )
        result = diagnose_release_windows(
            frame, coverage_start=COVERAGE_START, coverage_end=COVERAGE_END
        ).set_index("tag")

        # 三个 16 周窗口整体覆盖 [-12, 12) 共 24 周。center 被左右两窗各交集
        # 12 周，但二者在 center 内重叠于 [-4, 4)，并集应为 16 周而非 24 周；
        # 左右两端各有 4 周未被其他窗口覆盖，因此并集比例是 12/16。
        self.assertEqual(result.loc["left", "overlap_tags"], "center;right")
        self.assertEqual(result.loc["center", "overlap_tags"], "left;right")
        self.assertEqual(result.loc["right", "overlap_tags"], "left;center")
        self.assertEqual(result["overlap_count"].tolist(), [2, 2, 2])
        self.assertEqual(result["overlap_fraction"].tolist(), [0.75, 1.0, 0.75])
        self.assertTrue(result["overlaps_any"].all())

    def test_greedy_accepts_earliest_then_skips_overlaps_and_resumes_at_boundary(self):
        frame = _frame(
            _window("d", BASE_ANCHOR + pd.Timedelta(weeks=20)),
            _window("c", BASE_ANCHOR + pd.Timedelta(weeks=8)),
            _window("a", BASE_ANCHOR),
            _window("b", BASE_ANCHOR + pd.Timedelta(weeks=4)),
        )
        result = diagnose_release_windows(
            frame, coverage_start=COVERAGE_START, coverage_end=COVERAGE_END
        )
        self.assertEqual(result["tag"].tolist(), ["a", "b", "c", "d"])
        # a=[a, a+16) 接受；b=a+4、c=a+8 均与 a 重叠而跳过；d=a+20 与 a 不交叠。
        self.assertEqual(
            result["greedy_nonoverlap"].tolist(), [True, False, False, True]
        )
        self.assertEqual(result["greedy_accepted_order"].tolist(), [1, 0, 0, 2])
        # d 的窗口起点恰为 b 的窗口终点（相接不计）；它只与 c 正时长相交。
        self.assertEqual(result.loc[result["tag"] == "d", "overlap_tags"].item(), "c")
        self.assertEqual(result.loc[result["tag"] == "d", "overlap_count"].item(), 1)
        self.assertEqual(result.loc[result["tag"] == "b", "overlap_count"].item(), 2)
        self.assertEqual(result.loc[result["tag"] == "c", "overlap_count"].item(), 3)

    def test_greedy_tie_break_is_tag_ascending_and_depends_on_included_rows_only(self):
        anchor = BASE_ANCHOR
        frame = _frame(
            _window("2.0.1", anchor),
            _window("2.0.10", anchor),
            _window("0.9.9", anchor),
        )
        result = diagnose_release_windows(
            frame, coverage_start=COVERAGE_START, coverage_end=COVERAGE_END
        )
        # 字符串 tag 升序：0.9.9 < 2.0.1 < 2.0.10；同锚点只能接受第一个。
        self.assertEqual(result["tag"].tolist(), ["0.9.9", "2.0.1", "2.0.10"])
        self.assertEqual(result["greedy_nonoverlap"].tolist(), [True, False, False])
        self.assertEqual(result["greedy_accepted_order"].tolist(), [1, 0, 0])
        self.assertEqual(result.iloc[0]["overlap_tags"], "2.0.1;2.0.10")
        self.assertEqual(result.iloc[0]["overlap_fraction"], 1.0)

        # 被排除在输入 M 之外的 release 不参与重叠或贪心，不能阻断接受。
        only_one = diagnose_release_windows(
            frame[frame["tag"] == "2.0.1"].reset_index(drop=True),
            coverage_start=COVERAGE_START,
            coverage_end=COVERAGE_END,
        )
        self.assertEqual(only_one["greedy_nonoverlap"].tolist(), [True])
        self.assertEqual(only_one["overlap_count"].tolist(), [0])

    def test_low_baseline_is_strictly_less_than_one_and_equal_one_is_retained(self):
        frame = _frame(
            _window("low", BASE_ANCHOR, baseline=0.99),
            _window("equal", BASE_ANCHOR + pd.Timedelta(weeks=16), baseline=1.0),
            _window("high", BASE_ANCHOR + pd.Timedelta(weeks=32), baseline=2.0),
        )
        result = diagnose_release_windows(
            frame, coverage_start=COVERAGE_START, coverage_end=COVERAGE_END
        ).set_index("tag")
        self.assertTrue(result.loc["low", "low_baseline"])
        self.assertFalse(result.loc["equal", "low_baseline"])
        self.assertFalse(result.loc["high", "low_baseline"])
        self.assertEqual(result["baseline_weekly_bugs"].tolist(), [0.99, 1.0, 2.0])

    def test_coverage_boundaries_are_inclusive_and_failures_are_kept_not_dropped(self):
        anchor = BASE_ANCHOR
        exact = diagnose_release_windows(
            _frame(_window("a", anchor)),
            coverage_start=anchor - pd.Timedelta(weeks=26),
            coverage_end=anchor + pd.Timedelta(weeks=8),
        )
        self.assertTrue(exact.iloc[0]["coverage_start_ok"])
        self.assertTrue(exact.iloc[0]["coverage_end_ok"])
        self.assertTrue(exact.iloc[0]["coverage_complete"])
        self.assertEqual(exact.iloc[0]["required_coverage_start"], anchor - pd.Timedelta(weeks=26))
        self.assertEqual(exact.iloc[0]["required_coverage_end"], anchor + pd.Timedelta(weeks=8))

        late_start = diagnose_release_windows(
            _frame(_window("a", anchor)),
            coverage_start=anchor - pd.Timedelta(weeks=26) + pd.Timedelta(seconds=1),
            coverage_end=anchor + pd.Timedelta(weeks=8),
        )
        self.assertEqual(len(late_start), 1)
        self.assertFalse(late_start.iloc[0]["coverage_start_ok"])
        self.assertTrue(late_start.iloc[0]["coverage_end_ok"])
        self.assertFalse(late_start.iloc[0]["coverage_complete"])

        early_end = diagnose_release_windows(
            _frame(_window("a", anchor)),
            coverage_start=anchor - pd.Timedelta(weeks=26),
            coverage_end=anchor + pd.Timedelta(weeks=8) - pd.Timedelta(seconds=1),
        )
        self.assertEqual(len(early_end), 1)
        self.assertTrue(early_end.iloc[0]["coverage_start_ok"])
        self.assertFalse(early_end.iloc[0]["coverage_end_ok"])
        self.assertFalse(early_end.iloc[0]["coverage_complete"])

    def test_missing_offsets_are_flagged_but_release_is_not_dropped(self):
        frame = _frame(
            _window("complete", BASE_ANCHOR),
            _window("missing", BASE_ANCHOR + pd.Timedelta(weeks=16), offsets=EXPECTED_OFFSETS[:-1]),
        )
        result = diagnose_release_windows(
            frame, coverage_start=COVERAGE_START, coverage_end=COVERAGE_END
        ).set_index("tag")
        self.assertEqual(len(result), 2)
        self.assertTrue(result.loc["complete", "window_complete"])
        self.assertFalse(result.loc["missing", "window_complete"])
        self.assertEqual(result.loc["complete", "window_rows"], 16)
        self.assertEqual(result.loc["missing", "window_rows"], 15)

    def test_does_not_mutate_input_and_is_deterministic(self):
        frame = _frame(
            _window("b", BASE_ANCHOR + pd.Timedelta(weeks=4), baseline=0.5),
            _window("a", BASE_ANCHOR),
        )
        original = frame.copy(deep=True)
        first = diagnose_release_windows(
            frame, coverage_start=COVERAGE_START, coverage_end=COVERAGE_END
        )
        second = diagnose_release_windows(
            frame.sample(frac=1, random_state=7),
            coverage_start=COVERAGE_START,
            coverage_end=COVERAGE_END,
        )
        pd.testing.assert_frame_equal(frame, original)
        pd.testing.assert_frame_equal(first, second)

    def test_invalid_inputs_have_readable_errors(self):
        frame = _frame(_window("a", BASE_ANCHOR))
        with self.assertRaisesRegex(DiagnosticsInputError, "缺少诊断必需列"):
            diagnose_release_windows(
                frame.drop(columns=["week_offset"]),
                coverage_start=COVERAGE_START,
                coverage_end=COVERAGE_END,
            )
        frame["release_date"] = "2024-01-01T00:00:00"
        with self.assertRaisesRegex(DiagnosticsInputError, "必须带时区"):
            diagnose_release_windows(
                frame, coverage_start=COVERAGE_START, coverage_end=COVERAGE_END
            )
        with self.assertRaisesRegex(DiagnosticsInputError, "coverage_start"):
            diagnose_release_windows(
                _frame(_window("a", BASE_ANCHOR)),
                coverage_start=COVERAGE_END,
                coverage_end=COVERAGE_START,
            )
        mixed = _frame(_window("a", BASE_ANCHOR, baseline=2.0))
        mixed.loc[0, "baseline_weekly_bugs"] = 1.0
        with self.assertRaisesRegex(DiagnosticsInputError, "baseline_weekly_bugs.*不唯一"):
            diagnose_release_windows(
                mixed, coverage_start=COVERAGE_START, coverage_end=COVERAGE_END
            )


if __name__ == "__main__":
    unittest.main()
