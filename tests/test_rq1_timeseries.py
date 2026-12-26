import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from analysis.rq1_timeseries import (  # noqa: E402
    build_monthly_table,
    build_weekly_table,
    default_breaks,
    pelt_changepoints,
    pelt_results_nested,
    pelt_window_sensitivity,
    restrict_analysis_window,
    shift_summary,
)


def _issue_rows() -> pd.DataFrame:
    months = pd.date_range("2014-12-01", periods=18, freq="MS", tz="UTC")
    records = []
    for index, month in enumerate(months):
        created = month + pd.Timedelta(days=5)
        records.append(
            {
                "number": 1000 + index,
                "kind": "issue",
                "created_at": created,
                "is_bug": index % 2 == 0,
                "is_bug_keyword": index % 3 == 0,
                "label_count": 1 if index in (0, 1, 2) else 0,
            }
        )
        records.append(
            {
                "number": 2000 + index,
                "kind": "pr",
                "created_at": created,
                "is_bug": False,
                "is_bug_keyword": False,
                "label_count": 0,
            }
        )
    return pd.DataFrame(records)


def _weekly_rows() -> pd.DataFrame:
    weeks = pd.date_range("2020-01-06", periods=24, freq="7D", tz="UTC")
    records = []
    for index, week in enumerate(weeks):
        created = week + pd.Timedelta(days=2)
        records.append(
            {
                "number": 1000 + index,
                "kind": "issue",
                "created_at": created,
                "is_bug": index % 2 == 0,
                "is_bug_keyword": index % 3 == 0,
                "label_count": 1 if index in (0, 1, 2) else 0,
            }
        )
        records.append(
            {
                "number": 2000 + index,
                "kind": "pr",
                "created_at": created,
                "is_bug": False,
                "is_bug_keyword": False,
                "label_count": 0,
            }
        )
    return pd.DataFrame(records)


def _pelt_input(values: np.ndarray) -> pd.DataFrame:
    months = pd.date_range("2020-01-01", periods=len(values), freq="MS", tz="UTC")
    return pd.DataFrame(
        {
            "created_at": months,
            "total": values,
            "bugs": values,
            "bugs_keyword": values,
            "is_complete_month": True,
            "in_analysis_window": True,
        }
    )


class MonthlyTableTest(unittest.TestCase):
    def test_window_flags_counts_and_rolling(self) -> None:
        frame = build_monthly_table(
            _issue_rows(),
            coverage_start="2014-12-10T00:00:00Z",
            coverage_end="2016-05-10T00:00:00Z",
            analysis_start="2015-01-01",
        )
        self.assertEqual(len(frame), 18)
        self.assertFalse(bool(frame.iloc[0]["is_complete_month"]))
        self.assertFalse(bool(frame.iloc[0]["in_analysis_window"]))
        self.assertTrue(bool(frame.iloc[1]["is_complete_month"]))
        self.assertTrue(bool(frame.iloc[1]["in_analysis_window"]))
        self.assertFalse(bool(frame.iloc[-1]["is_complete_month"]))
        self.assertFalse(bool(frame.iloc[-1]["in_analysis_window"]))
        self.assertEqual(int(frame["in_analysis_window"].sum()), 16)
        self.assertEqual(int(frame.iloc[1]["total"]), 1)
        self.assertEqual(int(frame.iloc[1]["prs"]), 1)
        self.assertEqual(int(frame.iloc[1]["bugs"]), 0)
        self.assertEqual(int(frame.iloc[2]["bugs"]), 1)
        self.assertEqual(int(frame.iloc[1]["bugs_keyword"]), 0)
        self.assertAlmostEqual(float(frame.iloc[1]["label_coverage"]), 1.0)
        self.assertAlmostEqual(float(frame.iloc[2]["label_coverage"]), 1.0)
        self.assertAlmostEqual(float(frame.iloc[3]["label_coverage"]), 0.0)

        # 第 13 行（2015-12）之前只有 12 个完整月份，滚动均值从此开始。
        self.assertTrue(pd.isna(frame.iloc[11]["total_roll12"]))
        self.assertAlmostEqual(float(frame.iloc[12]["total_roll12"]), 1.0)
        self.assertAlmostEqual(float(frame.iloc[12]["bugs_roll12"]), 0.5)
        self.assertTrue(pd.isna(frame.iloc[-1]["total_roll12"]))
        self.assertAlmostEqual(float(frame.loc[frame["created_at"].dt.strftime("%Y-%m") == "2016-02", "prs_roll12"].iloc[0]), 1.0)

    def test_zero_issue_month_has_nan_rate(self) -> None:
        rows = _issue_rows().iloc[:6].copy()
        rows.loc[rows["number"] == 1000, "kind"] = "pr"  # 第一个月只剩 PR
        frame = build_monthly_table(
            rows,
            coverage_start="2014-12-01T00:00:00Z",
            coverage_end="2015-03-20T00:00:00Z",
        )
        zero = frame.loc[frame["total"] == 0]
        self.assertFalse(zero.empty)
        self.assertTrue(zero["bug_share"].isna().all())
        self.assertTrue(zero["label_coverage"].isna().all())

    def test_trailing_zero_months_follow_coverage_not_last_record(self) -> None:
        rows = _issue_rows().iloc[:2].copy()  # 仅 2014-12 有记录
        frame = build_monthly_table(
            rows,
            coverage_start="2014-12-01T00:00:00Z",
            coverage_end="2015-03-01T00:00:00Z",
        )
        self.assertEqual(
            frame["created_at"].dt.strftime("%Y-%m").tolist(),
            ["2014-12", "2015-01", "2015-02"],
        )
        self.assertTrue(bool(frame.iloc[-1]["is_complete_month"]))
        self.assertEqual(int(frame.iloc[-1]["total"]), 0)
        self.assertTrue(pd.isna(frame.iloc[-1]["bug_share"]))


class WeeklyTableTest(unittest.TestCase):
    def test_week_buckets_flags_counts_and_13_week_rolling(self) -> None:
        frame = build_weekly_table(
            _weekly_rows(),
            coverage_start="2020-01-10T00:00:00Z",
            coverage_end="2020-06-17T00:00:00Z",
            analysis_start="2020-01-13T00:00:00Z",
            analysis_end="2020-06-15T00:00:00Z",
        )
        self.assertEqual(len(frame), 24)
        self.assertEqual(frame.iloc[0]["week_start"].weekday(), 0)
        self.assertEqual(
            frame.iloc[0]["week_end"] - frame.iloc[0]["week_start"],
            pd.Timedelta(days=7),
        )
        self.assertFalse(bool(frame.iloc[0]["is_complete_week"]))
        self.assertTrue(bool(frame.iloc[1]["is_complete_week"]))
        self.assertTrue(bool(frame.iloc[1]["in_analysis_window"]))
        self.assertFalse(bool(frame.iloc[-1]["is_complete_week"]))
        self.assertFalse(bool(frame.iloc[-1]["in_analysis_window"]))
        self.assertEqual(int(frame["in_analysis_window"].sum()), 22)
        self.assertEqual(int(frame.iloc[1]["total"]), 1)
        self.assertEqual(int(frame.iloc[1]["prs"]), 1)
        self.assertEqual(int(frame.iloc[1]["bugs"]), 0)
        self.assertEqual(int(frame.iloc[2]["bugs"]), 1)
        self.assertAlmostEqual(float(frame.iloc[1]["bug_share"]), 0.0)
        self.assertAlmostEqual(float(frame.iloc[3]["label_coverage"]), 0.0)

        self.assertTrue(pd.isna(frame.iloc[12]["total_roll13"]))
        self.assertAlmostEqual(float(frame.iloc[13]["total_roll13"]), 1.0)
        self.assertAlmostEqual(float(frame.iloc[13]["bugs_roll13"]), 0.461538, places=6)
        self.assertAlmostEqual(float(frame.iloc[13]["bug_share_roll13"]), 0.461538, places=6)
        self.assertTrue(pd.isna(frame.iloc[-1]["total_roll13"]))

    def test_weighted_rolling_share_survives_zero_issue_week(self) -> None:
        rows = _weekly_rows()
        rows.loc[rows["number"] == 1010, "kind"] = "pr"
        frame = build_weekly_table(
            rows,
            coverage_start="2020-01-06T00:00:00Z",
            coverage_end="2020-06-22T00:00:00Z",
            analysis_start="2020-01-06T00:00:00Z",
            analysis_end="2020-06-22T00:00:00Z",
        )
        self.assertEqual(int(frame.iloc[10]["total"]), 0)
        self.assertTrue(pd.isna(frame.iloc[10]["bug_share"]))
        self.assertFalse(pd.isna(frame.iloc[22]["bug_share_roll13"]))
        self.assertAlmostEqual(
            float(frame.iloc[22]["bug_share_roll13"]),
            float(frame.iloc[22]["bugs_roll13"]) / float(frame.iloc[22]["total_roll13"]),
            places=5,
        )

    def test_zero_issue_week_has_missing_rate(self) -> None:
        rows = _weekly_rows()
        rows.loc[rows["number"] == 1000, "kind"] = "pr"
        frame = build_weekly_table(
            rows,
            coverage_start="2020-01-06T00:00:00Z",
            coverage_end="2020-01-27T00:00:00Z",
        )
        zero = frame.loc[frame["total"] == 0]
        self.assertEqual(len(zero), 1)
        self.assertTrue(zero["bug_share"].isna().all())
        self.assertTrue(zero["label_coverage"].isna().all())

    def test_trailing_zero_weeks_follow_coverage_not_last_record(self) -> None:
        rows = _weekly_rows().iloc[:2].copy()  # 仅 2020-01-06 周有记录
        frame = build_weekly_table(
            rows,
            coverage_start="2020-01-06T00:00:00Z",
            coverage_end="2020-02-03T00:00:00Z",
        )
        self.assertEqual(
            frame["week_start"].dt.strftime("%Y-%m-%d").tolist(),
            ["2020-01-06", "2020-01-13", "2020-01-20", "2020-01-27"],
        )
        self.assertTrue(bool(frame.iloc[-1]["is_complete_week"]))
        self.assertEqual(int(frame.iloc[-1]["total"]), 0)
        self.assertTrue(pd.isna(frame.iloc[-1]["bug_share"]))


class ChangepointTest(unittest.TestCase):
    def test_pelt_detects_step_and_uses_new_segment_month(self) -> None:
        values = np.array([10.0] * 15 + [30.0] * 15)
        result = pelt_changepoints(
            _pelt_input(values),
            series=("bugs",),
            penalties=(5.0,),
        )
        self.assertEqual(len(result), 1)
        self.assertEqual(int(result.iloc[0]["n_breaks"]), 1)
        self.assertEqual(int(result.iloc[0]["break_index"]), 15)
        self.assertEqual(result.iloc[0]["change_month"], "2021-04")
        self.assertEqual(result.iloc[0]["previous_month"], "2021-03")

    def test_no_break_is_kept_as_explicit_row(self) -> None:
        values = np.array([10.0] * 30)
        result = pelt_changepoints(
            _pelt_input(values),
            series=("bugs",),
            penalties=(20.0,),
        )
        self.assertEqual(len(result), 1)
        self.assertEqual(int(result.iloc[0]["n_breaks"]), 0)
        self.assertTrue(pd.isna(result.iloc[0]["change_month"]))
        self.assertTrue(pd.isna(result.iloc[0]["break_index"]))

    def test_default_breaks_and_nested_results(self) -> None:
        changepoints = pd.DataFrame(
            [
                {"series": "bugs", "pen": 5.0, "n_breaks": 1, "break_order": 1,
                 "change_month": "2024-03", "previous_month": "2024-02", "break_index": 110},
                {"series": "bugs", "pen": 10.0, "n_breaks": 1, "break_order": 1,
                 "change_month": "2024-03", "previous_month": "2024-02", "break_index": 110},
                {"series": "bugs", "pen": 20.0, "n_breaks": 0, "break_order": None,
                 "change_month": None, "previous_month": None, "break_index": None},
                {"series": "total", "pen": 10.0, "n_breaks": 1, "break_order": 1,
                 "change_month": "2020-06", "previous_month": "2020-05", "break_index": 65},
            ]
        )
        self.assertEqual(default_breaks(changepoints), ["2024-03"])
        self.assertEqual(default_breaks(changepoints, pen=5.0), ["2024-03"])
        nested = pelt_results_nested(changepoints)
        self.assertEqual(nested["bugs"]["10"], ["2024-03"])
        self.assertEqual(nested["bugs"]["20"], [])
        self.assertEqual(nested["total"]["10"], ["2020-06"])


class WindowSensitivityTest(unittest.TestCase):
    def test_restrict_analysis_window_flags_without_mutating_input(self) -> None:
        monthly = _pelt_input(np.array([1.0] * 12))
        restricted = restrict_analysis_window(monthly, analysis_start="2020-07-15")
        self.assertTrue(bool(monthly["in_analysis_window"].all()))
        self.assertFalse(bool(restricted["in_analysis_window"].iloc[:6].any()))
        self.assertTrue(bool(restricted["in_analysis_window"].iloc[6:].all()))
        self.assertEqual(restricted["created_at"].iloc[6].strftime("%Y-%m"), "2020-07")

    def test_pelt_window_sensitivity_keeps_window_metadata(self) -> None:
        values = np.array([10.0] * 15 + [30.0] * 15)
        result = pelt_window_sensitivity(
            _pelt_input(values),
            windows=[("all", "2020-01-01"), ("late", "2020-07-01")],
            penalties=(5.0,),
        )
        self.assertEqual(set(result["window"]), {"all", "late"})
        all_rows = result.loc[result["window"] == "all"]
        late_rows = result.loc[result["window"] == "late"]
        self.assertEqual(int(all_rows["n_months"].iloc[0]), 30)
        self.assertEqual(int(late_rows["n_months"].iloc[0]), 24)
        self.assertEqual(all_rows["window_start"].iloc[0], "2020-01")
        self.assertEqual(late_rows["window_start"].iloc[0], "2020-07")
        self.assertEqual(all_rows["window_end"].iloc[0], "2022-06")
        self.assertEqual(late_rows["window_end"].iloc[0], "2022-06")
        self.assertIn("break_index", result.columns)

    def test_empty_windows_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "windows 不能为空"):
            pelt_window_sensitivity(_pelt_input(np.ones(12)), windows=[])


class ShiftSummaryTest(unittest.TestCase):
    def test_pre_post_means(self) -> None:
        months = pd.date_range("2020-01-01", periods=6, freq="MS", tz="UTC")
        monthly = pd.DataFrame(
            {
                "created_at": months,
                "total": [10, 10, 10, 20, 20, 20],
                "in_analysis_window": True,
            }
        )
        result = shift_summary(monthly, ["2020-04"], metrics=("total",))
        self.assertEqual(len(result), 1)
        self.assertAlmostEqual(float(result.iloc[0]["pre_mean"]), 10.0)
        self.assertAlmostEqual(float(result.iloc[0]["post_mean"]), 20.0)
        self.assertAlmostEqual(float(result.iloc[0]["ratio"]), 2.0)
        self.assertAlmostEqual(float(result.iloc[0]["pct_change"]), 100.0)
        self.assertEqual(int(result.iloc[0]["n_pre"]), 3)
        self.assertEqual(int(result.iloc[0]["n_post"]), 3)

    def test_empty_breaks_returns_empty_frame_with_columns(self) -> None:
        monthly = pd.DataFrame(
            {
                "created_at": pd.date_range("2020-01-01", periods=3, freq="MS", tz="UTC"),
                "total": [1, 2, 3],
                "in_analysis_window": True,
            }
        )
        result = shift_summary(monthly, [], metrics=("total",))
        self.assertTrue(result.empty)
        self.assertIn("pct_change", result.columns)


if __name__ == "__main__":
    unittest.main()
