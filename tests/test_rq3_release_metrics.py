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
import unittest
from pathlib import Path

import pandas as pd

from analysis.release_types import RELEASE_TYPES
from analysis.release_windows import EXPECTED_OFFSETS
from analysis.rq3_release_metrics import (
    METRIC_COLUMNS,
    SUMMARY_COLUMNS,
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


if __name__ == "__main__":
    unittest.main()
