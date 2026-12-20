"""D5 R1 手算金样：3 个合成 release 的周计数、基线、ratio 与 Pre/Post/Δ。

金样只固定算术约定，不是真实 Flask 数据，也不产出真实结论。手算口径：

* 每个 release 的 ``week_offset`` 必须恰为 ``-8…+7`` 各一次（共 16 周）；
  ``-8…-1`` 属 Pre，``0…+7`` 属 Post，各自除以 8（不是按剩余周求均值）。
* ``baseline_weekly_bugs = B_r / 18``（主基线 ``-26…-9`` 共 18 个周桶）；
  每周 ``ratio = bug_count / baseline_weekly_bugs``，中间不提前舍入。
* ``Pre_r`` = 发布前 8 周 ratio 的等权算术平均；``Post_r`` = 发布后 8 周
  ratio 的等权算术平均；``Δ_r = Post_r − Pre_r``。
* 先在各 release 内平均，再在类型内按 release 等权算术平均；``n_g`` 是
  release 数，不是周数或 issue 数。空组（``n_g=0``）的三个点估计为缺失 NA。
* ``bug_count=0`` 是有效观测（ratio=0.0），参与 8 周平均；缺失不是 0。
* ``baseline_weekly_bugs <= 0`` 时 ratio 不定义：由上游纳入/排除阶段逐条
  留痕，纯函数对零/负基线报错，绝不替换为 0、跳过该周或静默删除 release。
"""

from __future__ import annotations

import json
import math
import unittest
from pathlib import Path

import pandas as pd

from analysis.release_types import RELEASE_TYPES
from analysis.release_windows import EXPECTED_OFFSETS
from analysis.rq3_release_metrics import (
    METRIC_COLUMNS,
    SUMMARY_COLUMNS,
    MetricsInputError,
    release_level_metrics,
    summarize_release_types,
)

FIXTURE_PATH = (
    Path(__file__).resolve().parent / "fixtures" / "rq3_release_metrics_golden.json"
)

WINDOW_COLUMNS = (
    "tag",
    "release_date",
    "kind",
    "week_offset",
    "bug_count",
    "baseline_weekly_bugs",
    "ratio",
)


def load_golden_fixture() -> dict[str, object]:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def golden_windows() -> pd.DataFrame:
    fixture = load_golden_fixture()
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
    return release_level_metrics(golden_windows())


class GoldenFixtureHandArithmeticTests(unittest.TestCase):
    """不依赖生产函数的独立手算复核：先证明金样自身的期望值可复算。"""

    def test_fixture_has_exactly_three_releases_one_per_type(self):
        fixture = load_golden_fixture()
        releases = fixture["releases"]
        self.assertEqual(len(releases), 3)
        self.assertEqual([release["kind"] for release in releases], list(RELEASE_TYPES))
        self.assertEqual(len({release["tag"] for release in releases}), 3)

    def test_offsets_and_denominators_match_the_frozen_main_window(self):
        fixture = load_golden_fixture()
        conventions = fixture["conventions"]
        self.assertEqual(
            conventions["week_offsets"], list(EXPECTED_OFFSETS)
        )
        self.assertEqual(conventions["pre_offsets"], list(range(-8, 0)))
        self.assertEqual(conventions["post_offsets"], list(range(0, 8)))
        self.assertEqual(conventions["pre_denominator_weeks"], 8)
        self.assertEqual(conventions["post_denominator_weeks"], 8)
        self.assertEqual(conventions["baseline_denominator_weeks"], 18)
        self.assertIn("ratio 不定义", conventions["zero_baseline"])
        self.assertIn("缺失不是 0", conventions["missing_values"])
        for release in fixture["releases"]:
            self.assertEqual(release["week_offsets"], list(EXPECTED_OFFSETS))
            self.assertEqual(len(release["bug_counts"]), 16)
            self.assertEqual(len(release["ratios"]), 16)

    def test_every_weekly_ratio_reproduces_by_hand(self):
        fixture = load_golden_fixture()
        for release in fixture["releases"]:
            with self.subTest(tag=release["tag"]):
                baseline = release["baseline_weekly_bugs"]
                self.assertGreater(baseline, 0.0)
                for offset, count, ratio in zip(
                    release["week_offsets"],
                    release["bug_counts"],
                    release["ratios"],
                    strict=True,
                ):
                    with self.subTest(offset=offset):
                        self.assertAlmostEqual(
                            ratio, count / baseline, places=12
                        )

    def test_every_expected_pre_post_delta_reproduces_by_hand(self):
        fixture = load_golden_fixture()
        for release in fixture["releases"]:
            with self.subTest(tag=release["tag"]):
                ratios = release["ratios"]
                pre = sum(ratios[:8]) / 8
                post = sum(ratios[8:]) / 8
                expected = release["expected"]
                self.assertAlmostEqual(pre, expected["pre"], places=12)
                self.assertAlmostEqual(post, expected["post"], places=12)
                self.assertAlmostEqual(post - pre, expected["delta"], places=12)

    def test_fixture_exercises_zero_counts_and_a_sub_unit_positive_baseline(self):
        fixture = load_golden_fixture()
        counts = [
            count
            for release in fixture["releases"]
            for count in release["bug_counts"]
        ]
        baselines = [
            release["baseline_weekly_bugs"] for release in fixture["releases"]
        ]
        self.assertIn(0, counts)
        self.assertTrue(any(0 < baseline < 1 for baseline in baselines))
        self.assertNotIn(0.0, baselines)


class ReleaseLevelMetricsGoldenTests(unittest.TestCase):
    def test_release_level_metrics_matches_hand_computed_golden_values(self):
        result = release_level_metrics(golden_windows())
        fixture = load_golden_fixture()

        self.assertEqual(tuple(result.columns), METRIC_COLUMNS)
        self.assertEqual(result["tag"].tolist(), ["2.0.0", "2.1.0", "2.1.1"])
        expected_by_tag = {release["tag"]: release for release in fixture["releases"]}
        for _, row in result.iterrows():
            expected = expected_by_tag[row["tag"]]
            with self.subTest(tag=row["tag"]):
                self.assertEqual(row["kind"], expected["kind"])
                self.assertEqual(
                    row["release_date"], pd.Timestamp(expected["release_date"])
                )
                self.assertAlmostEqual(
                    row["baseline_weekly_bugs"],
                    expected["baseline_weekly_bugs"],
                    places=12,
                )
                for metric in ("pre", "post", "delta"):
                    self.assertAlmostEqual(
                        row[metric], expected["expected"][metric], places=12
                    )
                self.assertAlmostEqual(
                    row["delta"], row["post"] - row["pre"], places=12
                )

    def test_release_level_metrics_is_invariant_to_input_row_order(self):
        original = release_level_metrics(golden_windows())
        reversed_rows = golden_windows().iloc[::-1].reset_index(drop=True)
        reordered = release_level_metrics(reversed_rows)
        pd.testing.assert_frame_equal(original, reordered)


class SummarizeReleaseTypesGoldenTests(unittest.TestCase):
    def test_summarize_release_types_matches_hand_computed_golden_summary(self):
        fixture = load_golden_fixture()
        summary = summarize_release_types(golden_metrics())

        self.assertEqual(tuple(summary.columns), SUMMARY_COLUMNS)
        self.assertEqual(summary["kind"].tolist(), ["major", "minor", "patch"])
        for row, expected in zip(
            summary.itertuples(index=False),
            fixture["expected_summary"],
            strict=True,
        ):
            with self.subTest(kind=row.kind):
                self.assertEqual(row.kind, expected["kind"])
                self.assertEqual(int(row.n_releases), expected["n_releases"])
                for metric in ("pre", "post", "delta"):
                    self.assertAlmostEqual(
                        getattr(row, metric), expected[metric], places=12
                    )


def set_cell(
    frame: pd.DataFrame, tag: str, offset: int, column: str, value: object
) -> pd.DataFrame:
    """复制金样表并改一个单元格，避免就地修改影响其它断言。"""

    result = frame.copy(deep=True)
    mask = (result["tag"] == tag) & (result["week_offset"] == offset)
    if int(mask.sum()) != 1:
        raise AssertionError(f"金样中 tag={tag!r}, offset={offset} 不唯一")
    result[column] = result[column].astype(object)
    result.loc[mask, column] = value
    return result


class ReleaseLevelMetricsContractTests(unittest.TestCase):
    """R2：异常与边界输入必须可定位地报错，不静默补零或删除。"""

    def assert_metrics_error(self, frame: pd.DataFrame, *fragments: str) -> None:
        with self.assertRaises(MetricsInputError) as caught:
            release_level_metrics(frame)
        message = str(caught.exception)
        for fragment in fragments:
            self.assertIn(fragment, message)

    def test_missing_required_column_is_named(self):
        frame = golden_windows().drop(columns=["bug_count"])
        self.assert_metrics_error(frame, "bug_count")

    def test_empty_windows_are_rejected(self):
        frame = pd.DataFrame(columns=list(WINDOW_COLUMNS))
        self.assert_metrics_error(frame, "没有数据行")

    def test_missing_week_offset_is_rejected_with_tag_and_offset(self):
        frame = golden_windows()
        frame = frame.drop(frame.index[(frame["tag"] == "2.1.0") & (frame["week_offset"] == 7)])
        self.assert_metrics_error(frame, "'2.1.0'", "缺少 [7]")

    def test_duplicate_week_offset_is_rejected_with_tag_and_offset(self):
        frame = golden_windows()
        frame = pd.concat([frame, frame.iloc[[0]]], ignore_index=True)
        self.assert_metrics_error(frame, "'2.0.0'", "重复 [-8]")

    def test_out_of_window_offset_is_rejected_as_extra(self):
        frame = set_cell(golden_windows(), "2.1.1", 7, "week_offset", 8)
        self.assert_metrics_error(frame, "'2.1.1'", "多出 [8]", "缺少 [7]")

    def test_missing_bug_count_is_not_treated_as_zero(self):
        frame = set_cell(golden_windows(), "2.0.0", -8, "bug_count", float("nan"))
        self.assert_metrics_error(frame, "'2.0.0'", "bug_count", "缺失")

    def test_non_integer_negative_or_boolean_bug_count_is_rejected(self):
        for value in (-1, 1.5, True):
            with self.subTest(value=value):
                frame = set_cell(golden_windows(), "2.0.0", -8, "bug_count", value)
                self.assert_metrics_error(frame, "'2.0.0'", "bug_count")

    def test_zero_negative_or_missing_baseline_is_rejected_not_dropped(self):
        for value in (0.0, -1.0, float("nan")):
            with self.subTest(value=value):
                frame = set_cell(
                    golden_windows(), "2.1.0", -8, "baseline_weekly_bugs", value
                )
                self.assert_metrics_error(frame, "'2.1.0'", "baseline_weekly_bugs")
        self.assert_metrics_error(
            set_cell(golden_windows(), "2.1.0", -8, "baseline_weekly_bugs", 0.0),
            "正数",
        )

    def test_baseline_must_be_constant_within_a_release(self):
        frame = set_cell(
            golden_windows(), "2.0.0", 0, "baseline_weekly_bugs", 2.5
        )
        self.assert_metrics_error(
            frame, "'2.0.0'", "baseline_weekly_bugs", "不一致"
        )

    def test_invalid_or_inconsistent_kind_is_rejected(self):
        invalid = golden_windows()
        invalid["kind"] = invalid["kind"].astype(object)
        invalid.loc[invalid["tag"] == "2.0.0", "kind"] = "pr"
        self.assert_metrics_error(invalid, "'2.0.0'", "kind 必须是", "'pr'")

        inconsistent = set_cell(golden_windows(), "2.0.0", 0, "kind", "patch")
        self.assert_metrics_error(inconsistent, "'2.0.0'", "kind", "不一致")

    def test_naive_or_inconsistent_release_date_is_rejected(self):
        naive = golden_windows()
        naive["release_date"] = naive["release_date"].astype(object)
        naive.loc[naive["tag"] == "2.1.0", "release_date"] = "2024-03-01 00:00:00"
        self.assert_metrics_error(naive, "'2.1.0'", "release_date", "必须带时区")

        inconsistent = set_cell(
            golden_windows(), "2.0.0", 0, "release_date", "2024-01-02T00:00:00Z"
        )
        self.assert_metrics_error(inconsistent, "'2.0.0'", "release_date", "不一致")

    def test_blank_or_non_string_tag_is_rejected(self):
        for value in ("   ", None, 123):
            with self.subTest(value=value):
                frame = set_cell(golden_windows(), "2.0.0", -8, "tag", value)
                self.assert_metrics_error(frame, "tag")

    def test_stored_ratio_must_be_present_finite_and_consistent(self):
        for value in (float("nan"), float("inf"), 999.0):
            with self.subTest(value=value):
                frame = set_cell(golden_windows(), "2.0.0", -8, "ratio", value)
                self.assert_metrics_error(frame, "'2.0.0'", "ratio")
        mismatched = set_cell(golden_windows(), "2.0.0", -8, "ratio", 999.0)
        self.assert_metrics_error(mismatched, "不一致")

    def test_ratio_column_is_optional_and_recomputed_from_counts_and_baseline(self):
        without_ratio = golden_windows().drop(columns=["ratio"])
        result = release_level_metrics(without_ratio)
        pd.testing.assert_frame_equal(result, golden_metrics())

    def test_input_is_not_mutated_and_output_is_deterministic(self):
        frame = golden_windows()
        before = frame.copy(deep=True)
        first = release_level_metrics(frame)
        second = release_level_metrics(frame)
        pd.testing.assert_frame_equal(frame, before)
        pd.testing.assert_frame_equal(first, second)
        self.assertEqual(first.index.tolist(), [0, 1, 2])


def hand_written_metrics() -> pd.DataFrame:
    """6 个合成 release 的 release 级表，用来单独检查汇总的等权算术。"""

    return pd.DataFrame(
        [
            {"tag": "maj-1", "kind": "major", "pre": 1.0, "post": 3.0, "delta": 2.0},
            {"tag": "min-1", "kind": "minor", "pre": 0.0, "post": 2.0, "delta": 2.0},
            {"tag": "min-2", "kind": "minor", "pre": 2.0, "post": 2.0, "delta": 0.0},
            {"tag": "pat-1", "kind": "patch", "pre": 1.0, "post": 2.0, "delta": 1.0},
            {"tag": "pat-2", "kind": "patch", "pre": 2.0, "post": 4.0, "delta": 2.0},
            {"tag": "pat-3", "kind": "patch", "pre": 6.0, "post": 9.0, "delta": 3.0},
        ]
    )


class SummarizeReleaseTypesContractTests(unittest.TestCase):
    def assert_summary_error(self, metrics: pd.DataFrame, *fragments: str) -> None:
        with self.assertRaises(MetricsInputError) as caught:
            summarize_release_types(metrics)
        message = str(caught.exception)
        for fragment in fragments:
            self.assertIn(fragment, message)

    def test_type_summary_averages_releases_equally_with_release_count_n(self):
        summary = summarize_release_types(hand_written_metrics())

        self.assertEqual(tuple(summary.columns), SUMMARY_COLUMNS)
        self.assertEqual(summary["kind"].tolist(), ["major", "minor", "patch"])
        self.assertEqual(summary["n_releases"].tolist(), [1, 2, 3])
        # minor: Pre=(0+2)/2=1, Post=(2+2)/2=2, Delta=(2+0)/2=1；
        # patch: Pre=(1+2+6)/3=3, Post=(2+4+9)/3=5, Delta=(1+2+3)/3=2。
        expected = {
            "major": (1.0, 3.0, 2.0),
            "minor": (1.0, 2.0, 1.0),
            "patch": (3.0, 5.0, 2.0),
        }
        for row in summary.itertuples(index=False):
            with self.subTest(kind=row.kind):
                for metric, value in zip(
                    ("pre", "post", "delta"), expected[row.kind], strict=True
                ):
                    self.assertAlmostEqual(getattr(row, metric), value, places=12)

    def test_empty_group_is_na_not_zero_and_all_three_types_remain(self):
        metrics = golden_metrics()
        only_patch = metrics.loc[metrics["kind"] == "patch"].reset_index(drop=True)
        summary = summarize_release_types(only_patch).set_index("kind")

        self.assertEqual(summary.index.tolist(), ["major", "minor", "patch"])
        self.assertEqual(summary["n_releases"].tolist(), [0, 0, 1])
        for kind in ("major", "minor"):
            with self.subTest(kind=kind):
                self.assertEqual(summary.loc[kind, "n_releases"], 0)
                for metric in ("pre", "post", "delta"):
                    self.assertTrue(math.isnan(float(summary.loc[kind, metric])))
        self.assertAlmostEqual(float(summary.loc["patch", "pre"]), 0.625, places=12)
        self.assertAlmostEqual(float(summary.loc["patch", "post"]), 1.125, places=12)
        self.assertAlmostEqual(float(summary.loc["patch", "delta"]), 0.5, places=12)

    def test_empty_metrics_table_gives_three_na_groups(self):
        summary = summarize_release_types(
            pd.DataFrame(columns=["tag", "kind", "pre", "post", "delta"])
        )
        self.assertEqual(summary["kind"].tolist(), ["major", "minor", "patch"])
        self.assertEqual(summary["n_releases"].tolist(), [0, 0, 0])
        for metric in ("pre", "post", "delta"):
            self.assertTrue(summary[metric].isna().all())

    def test_missing_columns_and_invalid_metric_values_are_rejected(self):
        self.assert_summary_error(
            hand_written_metrics().drop(columns=["delta"]), "delta"
        )
        for field, value in (("pre", float("nan")), ("post", float("inf")), ("delta", True)):
            with self.subTest(field=field, value=value):
                metrics = hand_written_metrics()
                metrics[field] = metrics[field].astype(object)
                metrics.loc[metrics["tag"] == "maj-1", field] = value
                self.assert_summary_error(metrics, "'maj-1'", field)

    def test_invalid_kind_and_duplicate_tag_are_rejected(self):
        invalid = hand_written_metrics()
        invalid["kind"] = invalid["kind"].astype(object)
        invalid.loc[invalid["tag"] == "maj-1", "kind"] = "pr"
        self.assert_summary_error(invalid, "'maj-1'", "kind 必须是", "'pr'")

        duplicated = pd.concat(
            [hand_written_metrics(), hand_written_metrics().iloc[[0]]],
            ignore_index=True,
        )
        self.assert_summary_error(duplicated, "'maj-1'", "重复")

    def test_input_is_not_mutated_and_output_is_deterministic(self):
        metrics = hand_written_metrics()
        before = metrics.copy(deep=True)
        first = summarize_release_types(metrics)
        second = summarize_release_types(metrics)
        pd.testing.assert_frame_equal(metrics, before)
        pd.testing.assert_frame_equal(first, second)
        self.assertEqual(first.index.tolist(), [0, 1, 2])


if __name__ == "__main__":
    unittest.main()
