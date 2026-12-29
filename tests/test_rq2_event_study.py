"""RQ2 总体事件研究的核心算术与边界测试。"""

import math
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from analysis.rq2_event_study import (
    EventStudyInputError,
    bootstrap_release_metrics,
    build_event_windows,
    coverage_start_for_lookback,
    eligible_release_tags,
    release_level_metrics,
    release_week_decomposition,
    release_weekly_counts,
    scenario_masks,
    score_interval,
    selected_metrics,
)


ANCHOR = pd.Timestamp("2020-01-01T00:00:00Z")
ROOT = Path(__file__).resolve().parents[1]


def _issue(created: pd.Timestamp, *, kind: str = "issue", is_bug: object = True) -> dict:
    return {"kind": kind, "is_bug": is_bug, "created_at": created}


class EventWindowConstructionTests(unittest.TestCase):
    def test_buckets_are_half_open_utc_and_only_rule_bug_issues_count(self):
        issues = pd.DataFrame(
            [
                _issue(ANCHOR - pd.Timedelta(weeks=26)),
                _issue(ANCHOR - pd.Timedelta(weeks=9)),
                _issue(ANCHOR - pd.Timedelta(weeks=8)),
                _issue(ANCHOR - pd.Timedelta(seconds=1)),
                _issue(ANCHOR),
                _issue(ANCHOR + pd.Timedelta(weeks=1) - pd.Timedelta(seconds=1)),
                _issue(ANCHOR + pd.Timedelta(weeks=1)),
                _issue(ANCHOR + pd.Timedelta(weeks=7)),
                _issue(ANCHOR + pd.Timedelta(weeks=8)),
                _issue(ANCHOR - pd.Timedelta(weeks=8), kind="pr"),
                _issue(ANCHOR - pd.Timedelta(weeks=8), is_bug=False),
                _issue(ANCHOR - pd.Timedelta(weeks=8), is_bug="false"),
            ]
        )
        releases = pd.DataFrame({"tag": ["2.0.0"], "release_date": [ANCHOR]})
        windows = build_event_windows(issues, releases)
        self.assertEqual(windows["week_offset"].tolist(), list(range(-8, 8)))
        counts = dict(zip(windows["week_offset"], windows["bug_count"]))
        self.assertEqual(counts[-8], 1)
        self.assertEqual(counts[-1], 1)
        self.assertEqual(counts[0], 2)
        self.assertEqual(counts[1], 1)
        self.assertEqual(counts[7], 1)
        self.assertEqual(sum(counts.values()), 6)
        self.assertEqual(set(windows["baseline_weekly_bugs"]), {round(2 / 18, 3)})
        self.assertEqual(windows.loc[windows["week_offset"] == -8, "ratio"].iloc[0], 9.0)
        self.assertEqual(windows["kind"].unique().tolist(), ["major"])
        self.assertTrue(windows["release_date"].dt.tz is not None)

    def test_microsecond_datetime_input_keeps_nanosecond_window_counts(self):
        issues = pd.DataFrame([_issue(ANCHOR)])
        issues["created_at"] = pd.to_datetime(issues["created_at"], utc=True).astype(
            "datetime64[us, UTC]"
        )
        releases = pd.DataFrame({"tag": ["2.0.0"], "release_date": [ANCHOR]})
        windows = build_event_windows(issues, releases)
        self.assertEqual(int(windows.loc[windows["week_offset"] == 0, "bug_count"].iloc[0]), 1)

    def test_zero_baseline_is_undefined_ratio_not_an_error_or_zero(self):
        issues = pd.DataFrame([_issue(ANCHOR)])
        releases = pd.DataFrame({"tag": ["1.0"], "release_date": [ANCHOR]})
        windows = build_event_windows(issues, releases)
        self.assertTrue((windows["baseline_weekly_bugs"] == 0).all())
        self.assertTrue(windows["ratio"].isna().all())
        with self.assertRaises(EventStudyInputError):
            release_level_metrics(windows)

    def test_placebo_anchor_moves_release_date_and_uses_earlier_baseline(self):
        issues = pd.DataFrame(
            [
                _issue(ANCHOR - pd.Timedelta(weeks=26)),
                _issue(ANCHOR - pd.Timedelta(weeks=6)),
            ]
        )
        releases = pd.DataFrame({"tag": ["2.0.0"], "release_date": [ANCHOR]})
        placebo = build_event_windows(issues, releases, shift_weeks=-26)
        self.assertEqual(placebo["release_date"].iloc[0], ANCHOR - pd.Timedelta(weeks=26))
        self.assertEqual(placebo["week_offset"].tolist(), list(range(-8, 8)))
        self.assertEqual(int(placebo.loc[placebo["week_offset"] == 0, "bug_count"].iloc[0]), 1)
        self.assertTrue((placebo["baseline_weekly_bugs"] == 0).all())
        self.assertTrue(placebo["ratio"].isna().all())

    def test_unknown_is_bug_value_is_rejected(self):
        issues = pd.DataFrame([_issue(ANCHOR, is_bug="maybe")])
        releases = pd.DataFrame({"tag": ["1.0"], "release_date": [ANCHOR]})
        with self.assertRaises(EventStudyInputError):
            build_event_windows(issues, releases)

    def test_duplicate_tag_is_rejected(self):
        issues = pd.DataFrame([_issue(ANCHOR)])
        releases = pd.DataFrame({"tag": ["1.0", "1.0"], "release_date": [ANCHOR, ANCHOR]})
        with self.assertRaises(EventStudyInputError):
            build_event_windows(issues, releases)


class ReleaseMetricTests(unittest.TestCase):
    def _windows(self, counts: list[int], baseline: float = 1.0) -> pd.DataFrame:
        self.assertEqual(len(counts), 16)
        return pd.DataFrame(
            {
                "tag": ["2.0.0"] * 16,
                "release_date": [ANCHOR] * 16,
                "kind": ["major"] * 16,
                "week_offset": list(range(-8, 8)),
                "bug_count": counts,
                "baseline_weekly_bugs": [baseline] * 16,
            }
        )

    def test_pre_post_delta_use_eight_equal_buckets(self):
        counts = [1] * 8 + [0] * 7 + [16]
        metrics = release_level_metrics(self._windows(counts, baseline=2.0))
        row = metrics.iloc[0]
        self.assertAlmostEqual(row.pre, 0.5)
        self.assertAlmostEqual(row.post, 1.0)
        self.assertAlmostEqual(row.delta, 0.5)

    def test_alternative_post_excludes_release_week_without_dividing_wrongly(self):
        counts = [0] * 8 + [8] + [1] * 7
        metrics = release_level_metrics(
            self._windows(counts), post_offsets=tuple(range(1, 8))
        )
        self.assertAlmostEqual(metrics.iloc[0].post, 1.0)
        self.assertAlmostEqual(metrics.iloc[0].delta, 1.0)

    def test_missing_offset_is_an_error_not_a_silent_zero(self):
        windows = self._windows([0] * 16).iloc[1:]
        with self.assertRaises(EventStudyInputError):
            release_level_metrics(windows)

    def test_negative_baseline_is_rejected(self):
        with self.assertRaises(EventStudyInputError):
            release_level_metrics(self._windows([0] * 16, baseline=-1.0))

    def test_unnormalized_counts_are_bug_counts_per_week(self):
        result = release_weekly_counts(self._windows([0] * 8 + [8] * 8))
        self.assertAlmostEqual(result.iloc[0].pre, 0.0)
        self.assertAlmostEqual(result.iloc[0].post, 8.0)
        self.assertAlmostEqual(result.iloc[0].delta, 8.0)


class ReleaseWeekDecompositionTests(unittest.TestCase):
    def test_release_week_decomposition_closes_exactly(self):
        rows = []
        for tag, week_zero, other_post in (("1.0.0", 16, 1), ("2.0.0", 8, 2)):
            for offset in range(-8, 8):
                count = 1 if offset < 0 else week_zero if offset == 0 else other_post
                rows.append(
                    {
                        "tag": tag,
                        "release_date": ANCHOR,
                        "kind": "major",
                        "week_offset": offset,
                        "bug_count": count,
                        "baseline_weekly_bugs": 1.0,
                    }
                )
        result = release_week_decomposition(pd.DataFrame(rows))
        self.assertEqual(result["n_releases"], 2)
        self.assertAlmostEqual(result["pre_mean_ratio"], 1.0)
        self.assertAlmostEqual(result["release_week_mean_ratio"], 12.0)
        self.assertAlmostEqual(result["other_post_mean_ratio"], 1.5)
        self.assertAlmostEqual(result["delta"], 1.8125)
        self.assertAlmostEqual(result["release_week_contribution"], 1.375)
        self.assertAlmostEqual(result["other_post_contribution"], 0.4375)
        self.assertAlmostEqual(
            result["release_week_contribution"] + result["other_post_contribution"],
            result["delta"],
        )
        self.assertAlmostEqual(result["release_week_share_of_delta"], 1.375 / 1.8125)


class BootstrapAndScenarioTests(unittest.TestCase):
    def setUp(self):
        self.metrics = pd.DataFrame(
            {
                "pre": np.linspace(0.5, 1.4, 10),
                "post": np.linspace(1.0, 2.0, 10),
            }
        )
        self.metrics["delta"] = self.metrics["post"] - self.metrics["pre"]

    def test_bootstrap_is_seeded_and_shares_draws_for_three_metrics(self):
        first = bootstrap_release_metrics(self.metrics, n_bootstrap=500, seed=7)
        second = bootstrap_release_metrics(self.metrics, n_bootstrap=500, seed=7)
        self.assertEqual(first, second)
        self.assertAlmostEqual(first["pre"], self.metrics["pre"].mean())
        self.assertAlmostEqual(first["post"], self.metrics["post"].mean())
        self.assertAlmostEqual(first["delta"], self.metrics["delta"].mean())
        self.assertLessEqual(first["delta_ci_low"], first["delta"])
        self.assertGreaterEqual(first["delta_ci_high"], first["delta"])
        self.assertEqual(first["ci_seed"], 7)
        self.assertEqual(first["ci_n_bootstrap"], 500)

    def test_median_is_alternative_estimator_and_single_release_has_no_fake_ci(self):
        median = bootstrap_release_metrics(self.metrics, estimator="median", n_bootstrap=200, seed=1)
        self.assertAlmostEqual(median["delta"], self.metrics["delta"].median())
        single = bootstrap_release_metrics(self.metrics.iloc[:1], n_bootstrap=50, seed=1)
        self.assertEqual(single["ci_status"], "single_release")
        self.assertTrue(math.isnan(single["delta_ci_low"]))
        self.assertTrue(math.isnan(single["delta_ci_high"]))

    def test_scenario_masks_keep_baseline_equal_one_and_greedy_members(self):
        windows = pd.DataFrame(
            {
                "tag": ["a", "b", "c"],
                "release_date": [ANCHOR, ANCHOR + pd.Timedelta(days=1), ANCHOR + pd.Timedelta(days=2)],
                "kind": ["major", "minor", "patch"],
                "baseline_weekly_bugs": [0.5, 1.0, 2.0],
            }
        )
        diagnostics = pd.DataFrame(
            {"tag": ["a", "b", "c"], "greedy_nonoverlap": [False, True, False]}
        )
        masks = scenario_masks(windows, diagnostics=diagnostics)
        self.assertEqual(masks["R2_baseline_ge_1"].tolist(), [False, True, True])
        self.assertEqual(masks["R3_greedy_nonoverlap"].tolist(), [False, True, False])
        metrics = pd.DataFrame({"delta": [1.0, 2.0, 3.0]})
        self.assertEqual(selected_metrics(metrics, masks["R2_baseline_ge_1"])["delta"].tolist(), [2.0, 3.0])

    def test_interval_position_is_descriptive_not_significance(self):
        self.assertEqual(score_interval(1.0, 0.1, 2.0), "interval_above_zero")
        self.assertEqual(score_interval(-1.0, -2.0, -0.1), "interval_below_zero")
        self.assertEqual(score_interval(0.1, 0.0, 0.2), "interval_includes_zero")
        self.assertEqual(score_interval(1.0, float("nan"), 2.0), "not_estimable")

    def test_eligibility_excludes_zero_baseline_and_incomplete_coverage(self):
        windows = pd.DataFrame(
            {
                "tag": ["a", "a", "b", "b", "c", "c"],
                "baseline_weekly_bugs": [0.0, 0.0, 1.0, 1.0, 2.0, 2.0],
            }
        )
        diagnostics = pd.DataFrame(
            {
                "tag": ["a", "b", "c"],
                "coverage_complete": [True, True, False],
                "window_complete": [True, True, True],
            }
        )
        self.assertEqual(eligible_release_tags(windows, diagnostics), {"b"})

    def test_eligibility_rejects_missing_diagnostics(self):
        windows = pd.DataFrame({"tag": ["a"], "baseline_weekly_bugs": [1.0]})
        diagnostics = pd.DataFrame(
            {"tag": ["b"], "coverage_complete": [True], "window_complete": [True]}
        )
        with self.assertRaises(EventStudyInputError):
            eligible_release_tags(windows, diagnostics)

    def test_lookback_coverage_start_translation_matches_required_window(self):
        # 原覆盖起点只够看到锚点前 20 周：应满足 13 周基线，不满足 52 周基线。
        coverage = ANCHOR - pd.Timedelta(weeks=20)
        for lookback in (13, 52):
            translated = coverage_start_for_lookback(coverage, lookback)
            diagnostic_pass = translated <= ANCHOR - pd.Timedelta(weeks=26)
            expected = coverage <= ANCHOR - pd.Timedelta(weeks=lookback)
            self.assertEqual(diagnostic_pass, expected, msg=f"lookback={lookback}")
        self.assertLess(coverage_start_for_lookback(coverage, 13), coverage)
        self.assertGreater(coverage_start_for_lookback(coverage, 52), coverage)


class CommittedRq2BundleTests(unittest.TestCase):
    def test_primary_bundle_is_complete_and_internally_consistent(self):
        processed = ROOT / "data" / "processed"
        effects = pd.read_csv(processed / "rq2_overall_effect.csv")
        metrics = pd.read_csv(processed / "rq2_release_metrics.csv")
        windows = pd.read_csv(processed / "rq2_event_windows.csv")
        main = effects.loc[effects["scenario"].eq("main")].iloc[0]
        self.assertEqual(len(windows), 44 * 16)
        self.assertEqual(len(metrics), 44)
        self.assertEqual(int(main["n_releases"]), 44)
        self.assertAlmostEqual(main["pre"], metrics["pre"].mean())
        self.assertAlmostEqual(main["post"], metrics["post"].mean())
        self.assertAlmostEqual(main["delta"], metrics["delta"].mean())
        self.assertLessEqual(main["delta_ci_low"], main["delta"])
        self.assertGreaterEqual(main["delta_ci_high"], main["delta"])
        self.assertEqual(set(effects["role"]), {"primary", "robustness", "placebo"})
        self.assertEqual(int((effects["role"] == "primary").sum()), 1)
        self.assertTrue((ROOT / "figures" / "rq2_event_window.png").is_file())
        self.assertTrue((ROOT / "figures" / "rq2_robustness.png").is_file())

        flow = pd.read_csv(processed / "rq2_data_flow.csv").set_index("step")
        self.assertEqual(int(flow.loc["issue_rows_retained", "count"]), 2784)
        self.assertEqual(int(flow.loc["candidate_releases_since_2015", "count"]), 44)
        sensitivity = pd.read_csv(processed / "rq2_definition_sensitivity.csv").set_index("definition")
        self.assertEqual(
            set(sensitivity.index),
            {"shared_rule", "keyword_only", "label_only", "label_or_keyword", "label_and_keyword"},
        )
        self.assertAlmostEqual(sensitivity.loc["shared_rule", "delta"], main["delta"])
        decomposition = pd.read_csv(processed / "rq2_release_week_decomposition.csv").iloc[0]
        self.assertAlmostEqual(decomposition["delta"], main["delta"])
        self.assertAlmostEqual(
            decomposition["release_week_contribution"] + decomposition["other_post_contribution"],
            decomposition["delta"],
        )


if __name__ == "__main__":
    unittest.main()
