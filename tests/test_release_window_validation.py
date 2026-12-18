"""RQ3 窗口完整性、可复算与总体对账校验的正反例测试（D3 R2）。"""

from __future__ import annotations

import unittest

import pandas as pd

from analysis.release_windows import (
    EXPECTED_OFFSETS,
    attach_shared_kind,
    recount_from_issues,
    reconcile_with_issues,
    validate_event_windows,
)

ANCHOR = pd.Timestamp("2020-01-01T00:00:00Z")


def _build_window(
    *,
    tag: str = "2.0.1",
    kind: str = "patch",
    anchor: pd.Timestamp = ANCHOR,
    baseline: float = 2.0,
    counts: list[int] | None = None,
    shared: bool = True,
) -> pd.DataFrame:
    if counts is None:
        counts = [1 if offset in (-1, 0) else 0 for offset in EXPECTED_OFFSETS]
    rows = []
    for offset, count in zip(EXPECTED_OFFSETS, counts):
        rows.append(
            {
                "tag": tag,
                "release_date": anchor,
                "kind": kind,
                "week_offset": offset,
                "bug_count": count,
                "baseline_weekly_bugs": baseline,
                "ratio": count / baseline if baseline > 0 else float("nan"),
            }
        )
    frame = pd.DataFrame.from_records(rows)
    frame["release_date"] = pd.to_datetime(frame["release_date"], utc=True)
    return attach_shared_kind(frame) if shared else frame


def _codes(problems) -> list[str]:
    return [problem.code for problem in problems]


class WindowIntegrityValidationTests(unittest.TestCase):
    def test_complete_valid_table_passes_for_multiple_kinds(self):
        frame = pd.concat(
            [
                _build_window(tag="2.0.0", kind="major", baseline=3.0),
                _build_window(tag="2.1.0", kind="minor", baseline=2.0),
                _build_window(tag="2.1.1", kind="patch", baseline=2.0),
            ],
            ignore_index=True,
        )
        self.assertEqual(validate_event_windows(frame), [])

    def test_missing_offset_is_reported_with_tag_and_week_offset(self):
        frame = _build_window()
        incomplete = frame[frame["week_offset"] != 3].copy()
        problems = validate_event_windows(incomplete)
        self.assertEqual(_codes(problems), ["missing_offset"])
        self.assertEqual(problems[0].tag, "2.0.1")
        self.assertEqual(problems[0].week_offset, 3)
        self.assertIn("week_offset=3", str(problems[0]))

    def test_duplicate_offset_is_reported_with_tag_and_week_offset(self):
        frame = _build_window()
        duplicated = pd.concat([frame, frame.iloc[[0]]], ignore_index=True)
        problems = validate_event_windows(duplicated)
        self.assertEqual(_codes(problems), ["duplicate_offset"])
        self.assertEqual(problems[0].tag, "2.0.1")
        self.assertEqual(problems[0].week_offset, -8)
        self.assertIn("出现 2 次", str(problems[0]))

    def test_out_of_window_offset_is_rejected_and_its_slot_becomes_missing(self):
        frame = _build_window()
        frame.loc[frame["week_offset"] == 7, "week_offset"] = 8
        problems = validate_event_windows(frame)
        self.assertEqual(sorted(_codes(problems)), ["invalid_week_offset", "missing_offset"])
        by_code = {problem.code: problem for problem in problems}
        self.assertEqual(by_code["invalid_week_offset"].week_offset, 8)
        self.assertEqual(by_code["missing_offset"].week_offset, 7)
        self.assertTrue(all(problem.tag == "2.0.1" for problem in problems))

    def test_invalid_kind_and_legacy_kind_mismatch_are_reported(self):
        invalid = _build_window()
        invalid.loc[invalid["week_offset"] == 0, "kind"] = "feature"
        problems = validate_event_windows(invalid)
        self.assertEqual(_codes(problems), ["invalid_kind"])
        self.assertEqual(problems[0].week_offset, 0)
        self.assertIn("feature", str(problems[0]))

        legacy = _build_window(tag="0.11", kind="patch", shared=False)
        problems = validate_event_windows(legacy)
        self.assertEqual(set(_codes(problems)), {"kind_mismatch"})
        self.assertEqual(len(problems), 16)
        self.assertTrue(all(problem.tag == "0.11" for problem in problems))
        self.assertTrue(all(problem.week_offset in EXPECTED_OFFSETS for problem in problems))
        self.assertIn("minor", str(problems[0]))
        self.assertEqual(validate_event_windows(attach_shared_kind(legacy)), [])

    def test_inconsistent_release_date_within_one_tag_is_reported(self):
        frame = _build_window()
        frame.loc[0, "release_date"] = pd.Timestamp("2019-12-31T00:00:00Z")
        problems = validate_event_windows(frame)
        self.assertEqual(_codes(problems), ["inconsistent_release_date"])
        self.assertEqual(problems[0].tag, "2.0.1")
        self.assertIn("release_date", str(problems[0]))

    def test_inconsistent_baseline_within_one_tag_is_reported(self):
        frame = _build_window()
        frame.loc[0, "baseline_weekly_bugs"] = 4.0
        problems = validate_event_windows(frame)
        self.assertEqual(_codes(problems), ["inconsistent_baseline"])
        self.assertEqual(problems[0].tag, "2.0.1")

    def test_baseline_must_be_reproducible_as_integer_count_over_18(self):
        frame = _build_window(baseline=1.234)
        problems = validate_event_windows(frame)
        self.assertEqual(_codes(problems), ["baseline_not_count_over_18"])
        self.assertIn("1.234", str(problems[0]))

    def test_ratio_is_recomputed_from_bug_count_and_baseline(self):
        frame = _build_window()
        frame.loc[frame["week_offset"] == 0, "ratio"] = 0.9
        problems = validate_event_windows(frame)
        self.assertEqual(_codes(problems), ["ratio_mismatch"])
        self.assertEqual(problems[0].tag, "2.0.1")
        self.assertEqual(problems[0].week_offset, 0)
        self.assertIn("0.5", str(problems[0]))

    def test_ratio_tolerance_propagates_three_decimal_baseline_rounding(self):
        # 10/18=0.5556 被 P2 写成 0.556；ratio=10/0.5556=18.0（不是 10/0.556）。
        counts = [0] * 8 + [10] + [0] * 7
        frame = _build_window(baseline=0.556, counts=counts)
        frame.loc[frame["week_offset"] == 0, "ratio"] = 18.0
        self.assertEqual(validate_event_windows(frame), [])

    def test_missing_ratio_and_ratio_under_zero_baseline(self):
        frame = _build_window()
        frame.loc[frame["week_offset"] == 0, "ratio"] = float("nan")
        problems = validate_event_windows(frame)
        self.assertEqual(_codes(problems), ["ratio_missing"])
        self.assertEqual(problems[0].week_offset, 0)

        zero = _build_window(baseline=0.0, counts=[0] * 16)
        self.assertEqual(validate_event_windows(zero), [])
        zero.loc[zero["week_offset"] == 0, "ratio"] = 0.0
        problems = validate_event_windows(zero)
        self.assertEqual(_codes(problems), ["ratio_undefined_but_present"])
        self.assertEqual(problems[0].week_offset, 0)

    def test_non_integer_bug_count_and_missing_columns_and_empty_table(self):
        frame = _build_window()
        frame["bug_count"] = frame["bug_count"].astype(float)
        frame.loc[frame["week_offset"] == 0, "bug_count"] = 1.5
        problems = validate_event_windows(frame)
        self.assertIn("invalid_bug_count", _codes(problems))
        self.assertEqual(problems[0].tag, "2.0.1")

        self.assertEqual(_codes(validate_event_windows(pd.DataFrame())), ["missing_columns"])
        self.assertEqual(_codes(validate_event_windows(frame.iloc[0:0])), ["empty_table"])

    def test_all_problems_are_reported_together(self):
        frame = _build_window()
        frame = pd.concat([frame, frame.iloc[[1]]], ignore_index=True)
        frame = frame[frame["week_offset"] != 4].copy()
        frame.loc[frame["week_offset"] == 0, "ratio"] = 99.0
        codes = set(_codes(validate_event_windows(frame)))
        self.assertEqual(codes, {"duplicate_offset", "missing_offset", "ratio_mismatch"})


def _make_issues(
    *,
    anchor: pd.Timestamp = ANCHOR,
    counts: list[int] | None = None,
    baseline_bugs: int = 36,
    with_distractors: bool = True,
) -> pd.DataFrame:
    if counts is None:
        counts = [1 if offset in (-1, 0) else 0 for offset in EXPECTED_OFFSETS]
    rows = []
    for index in range(baseline_bugs):
        rows.append(
            {
                "kind": "issue",
                "is_bug": True,
                "created_at": anchor - pd.Timedelta(weeks=26) + pd.Timedelta(days=3 * index),
            }
        )
    for offset, count in zip(EXPECTED_OFFSETS, counts):
        for index in range(count):
            rows.append(
                {
                    "kind": "issue",
                    "is_bug": True,
                    "created_at": anchor + pd.Timedelta(weeks=offset) + pd.Timedelta(hours=1 + index),
                }
            )
    if with_distractors:
        rows.extend(
            [
                {"kind": "pr", "is_bug": True, "created_at": anchor + pd.Timedelta(hours=2)},
                {"kind": "issue", "is_bug": False, "created_at": anchor + pd.Timedelta(hours=3)},
                {
                    "kind": "issue",
                    "is_bug": True,
                    "created_at": anchor - pd.Timedelta(weeks=27),
                },
                {
                    "kind": "issue",
                    "is_bug": True,
                    "created_at": anchor + pd.Timedelta(weeks=8),
                },
            ]
        )
    frame = pd.DataFrame.from_records(rows)
    # 用字符串 UTC 时间模拟 CSV 读入后的 issues 表。
    frame["created_at"] = frame["created_at"].dt.strftime("%Y-%m-%dT%H:%M:%S%z")
    return frame


def _anchors(tag: str = "2.0.1", kind: str = "patch", anchor: pd.Timestamp = ANCHOR):
    return pd.DataFrame({"tag": [tag], "release_date": [anchor], "kind": [kind]})


def _p2_style_windows(issues: pd.DataFrame, anchors: pd.DataFrame) -> pd.DataFrame:
    """把独立重算结果按 P2 现有 CSV 的 3 位小数格式写成窗口表。"""

    expected = recount_from_issues(issues, anchors)
    windows = expected[
        ["tag", "release_date", "kind", "week_offset", "bug_count", "baseline_weekly_bugs", "ratio"]
    ].copy()
    windows["baseline_weekly_bugs"] = windows["baseline_weekly_bugs"].round(3)
    windows["ratio"] = windows["ratio"].round(3)
    return windows


class IndependentRecountAndReconciliationTests(unittest.TestCase):
    def test_recount_uses_utc_half_open_buckets_and_filters_pr_and_nonbugs(self):
        anchor = ANCHOR
        week = pd.Timedelta(weeks=1)
        specials = [
            ("issue", True, anchor - 26 * week),  # 基线首桶（含）
            ("issue", True, anchor - 26 * week - pd.Timedelta(seconds=1)),  # 基线外
            ("issue", True, anchor - 8 * week),  # offset -8 的起点，不属于基线
            ("issue", True, anchor - pd.Timedelta(microseconds=1)),  # offset -1
            ("issue", True, anchor),  # offset 0
            ("issue", True, anchor + 7 * week),  # offset +7
            ("issue", True, anchor + 8 * week),  # 窗口右端开，不计
            ("pr", True, anchor),  # PR 不计
            ("issue", False, anchor),  # 非 bug 不计
        ]
        issues = pd.DataFrame(
            [
                {"kind": kind, "is_bug": is_bug, "created_at": created}
                for kind, is_bug, created in specials
            ]
        )
        recounted = recount_from_issues(issues, _anchors())
        by_offset = recounted.set_index("week_offset")

        self.assertEqual(len(recounted), 16)
        self.assertEqual(int(by_offset.loc[-8, "bug_count"]), 1)
        self.assertEqual(int(by_offset.loc[-1, "bug_count"]), 1)
        self.assertEqual(int(by_offset.loc[0, "bug_count"]), 1)
        self.assertEqual(int(by_offset.loc[7, "bug_count"]), 1)
        self.assertEqual(int(by_offset["bug_count"].sum()), 4)
        self.assertEqual(int(by_offset.loc[0, "baseline_bug_count"]), 1)
        self.assertAlmostEqual(float(by_offset.loc[0, "baseline_weekly_bugs"]), 1 / 18)
        self.assertAlmostEqual(float(by_offset.loc[0, "ratio"]), 18.0)

    def test_reconcile_passes_on_valid_table_and_reports_equal_totals(self):
        counts = [1, 0, 2, 1, 0, 3, 1, 0, 2, 0, 1, 1, 0, 0, 2, 1]
        issues = _make_issues(counts=counts, baseline_bugs=10)
        windows = _p2_style_windows(issues, _anchors())

        self.assertEqual(validate_event_windows(attach_shared_kind(windows)), [])
        result = reconcile_with_issues(windows, issues)

        self.assertTrue(result.ok, [str(problem) for problem in result.problems])
        self.assertEqual(result.table_releases, 1)
        self.assertEqual(result.table_rows, 16)
        self.assertEqual(result.table_total_bug_count, sum(counts))
        self.assertEqual(result.recounted_total_bug_count, sum(counts))
        self.assertEqual(result.table_bug_count_by_kind, {"patch": sum(counts)})
        self.assertEqual(result.recounted_bug_count_by_kind, {"patch": sum(counts)})

    def test_reconcile_detects_tampered_bug_count_and_total_mismatch(self):
        issues = _make_issues(counts=[1] * 16)
        windows = _p2_style_windows(issues, _anchors())
        tampered = windows.copy()
        tampered.loc[tampered["week_offset"] == 2, "bug_count"] = 99

        result = reconcile_with_issues(tampered, issues)

        self.assertFalse(result.ok)
        codes = _codes(result.problems)
        self.assertIn("recount_bug_count_mismatch", codes)
        self.assertIn("recount_total_mismatch", codes)
        mismatch = next(p for p in result.problems if p.code == "recount_bug_count_mismatch")
        self.assertEqual(mismatch.tag, "2.0.1")
        self.assertEqual(mismatch.week_offset, 2)
        self.assertIn("99", str(mismatch))
        self.assertNotEqual(result.table_total_bug_count, result.recounted_total_bug_count)

    def test_reconcile_detects_tampered_baseline_ratio_and_removed_issue(self):
        issues = _make_issues(counts=[1] * 16, baseline_bugs=10)
        windows = _p2_style_windows(issues, _anchors())

        baseline_changed = windows.copy()
        baseline_changed["baseline_weekly_bugs"] = 0.6
        result = reconcile_with_issues(baseline_changed, issues)
        self.assertIn("recount_baseline_mismatch", _codes(result.problems))

        ratio_changed = windows.copy()
        ratio_changed.loc[ratio_changed["week_offset"] == 0, "ratio"] = 9.9
        result = reconcile_with_issues(ratio_changed, issues)
        self.assertIn("recount_ratio_mismatch", _codes(result.problems))
        mismatch = next(p for p in result.problems if p.code == "recount_ratio_mismatch")
        self.assertEqual(mismatch.week_offset, 0)

        removed = issues.drop(index=issues.index[issues["created_at"].str.startswith("2020-01-01T01:")][0])
        result = reconcile_with_issues(windows, removed)
        self.assertIn("recount_bug_count_mismatch", _codes(result.problems))

    def test_reconcile_reports_missing_key_on_either_side(self):
        issues = _make_issues(counts=[1] * 16)
        windows = _p2_style_windows(issues, _anchors())
        partial = windows[windows["week_offset"] != 0].copy()
        result = reconcile_with_issues(partial, issues)
        codes = _codes(result.problems)
        self.assertIn("recount_key_mismatch", codes)
        self.assertIn("recount_total_mismatch", codes)

    def test_totals_by_kind_for_multiple_releases(self):
        first_issues = _make_issues(counts=[1] * 16, baseline_bugs=18)
        second_anchor = pd.Timestamp("2024-01-01T00:00:00Z")
        second_issues = _make_issues(anchor=second_anchor, counts=[2] * 16, baseline_bugs=18)
        issues = pd.concat([first_issues, second_issues], ignore_index=True)
        anchors = pd.DataFrame(
            {
                "tag": ["2.0.1", "2.1.0"],
                "release_date": [ANCHOR, second_anchor],
                "kind": ["patch", "minor"],
            }
        )
        windows = _p2_style_windows(issues, anchors)
        result = reconcile_with_issues(windows, issues)
        self.assertTrue(result.ok, [str(problem) for problem in result.problems])
        self.assertEqual(result.table_bug_count_by_kind, {"patch": 16, "minor": 32})
        self.assertEqual(result.table_total_bug_count, 48)

    def test_invalid_is_bug_value_is_not_silently_treated_as_false(self):
        issues = _make_issues(with_distractors=False)
        issues["is_bug"] = issues["is_bug"].astype(object)
        issues.loc[0, "is_bug"] = "maybe"
        with self.assertRaises(ValueError):
            recount_from_issues(issues, _anchors())

    def test_recount_accepts_real_boolean_dtype_too(self):
        issues = _make_issues(counts=[1] * 16)
        issues["is_bug"] = issues["is_bug"].astype(bool)
        issues["created_at"] = pd.to_datetime(issues["created_at"], utc=True)
        recounted = recount_from_issues(issues, _anchors())
        self.assertEqual(int(recounted["bug_count"].sum()), 16)
        self.assertEqual(int(recounted.loc[recounted["week_offset"] == 0, "bug_count"].iloc[0]), 1)


if __name__ == "__main__":
    unittest.main()
