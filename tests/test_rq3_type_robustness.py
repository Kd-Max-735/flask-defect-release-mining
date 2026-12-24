"""D8 预设稳健性纯函数测试：R1 中位数及后续 R2–R5 的手算/边界 fixture。

只使用小型合成数据；真实 44 个 release 的稳健性表由 scripts/build_rq3_* 生成。
"""

from __future__ import annotations

import math
import unittest

import numpy as np
import pandas as pd

from analysis.release_types import RELEASE_TYPES
from analysis.rq3_release_bootstrap import (
    draw_stratified_indices,
    percentile_interval,
    prepare_group_metrics,
)
from analysis.rq3_release_metrics import summarize_release_types
from analysis.rq3_type_robustness import (
    BASELINE_METRIC_COLUMNS,
    ROBUSTNESS_COLUMNS,
    SCENARIO_LABELS,
    SCENARIO_ORDER,
    annotate_baseline_inclusion,
    apply_legacy_release_kind,
    baseline_offsets,
    build_tidy_table,
    count_weekly_bugs_from_issues,
    median_inference,
    recompute_metrics_for_baseline,
    select_greedy_nonoverlap,
    split_low_baseline,
)


def metrics_from_specs(specs):
    """specs: (tag, date, kind, pre, post) -> release 级指标表（Δ = Post − Pre）。"""

    return pd.DataFrame.from_records(
        [
            {
                "tag": tag,
                "release_date": date,
                "kind": kind,
                "pre": float(pre),
                "post": float(post),
                "delta": float(post) - float(pre),
            }
            for tag, date, kind, pre, post in specs
        ]
    )


def median_fixture():
    """major 3 个、minor 4 个（偶数中位）、patch 5 个（含高端离群）。

    手算 Δ：
    - major: 2.0, 0.0, 4.0 -> median 2.0，mean 2.0
    - minor: 1.0, 2.0, 3.0, 10.0 -> median 2.5，mean 4.0
    - patch: 0.1, 0.2, 0.3, 0.4, 10.0 -> median 0.3，mean 2.2
    """

    specs = [
        ("1.0.0", "2020-01-01T00:00:00Z", "major", 1.0, 3.0),
        ("2.0.0", "2021-01-01T00:00:00Z", "major", 2.0, 2.0),
        ("3.0.0", "2022-01-01T00:00:00Z", "major", 1.5, 5.5),
        ("1.1.0", "2020-02-01T00:00:00Z", "minor", 1.0, 2.0),
        ("1.2.0", "2020-03-01T00:00:00Z", "minor", 2.0, 4.0),
        ("1.3.0", "2020-04-01T00:00:00Z", "minor", 3.0, 6.0),
        ("1.4.0", "2020-05-01T00:00:00Z", "minor", 4.0, 14.0),
        ("1.0.1", "2020-01-02T00:00:00Z", "patch", 1.0, 1.1),
        ("1.0.2", "2020-01-03T00:00:00Z", "patch", 1.0, 1.2),
        ("1.0.3", "2020-01-04T00:00:00Z", "patch", 1.0, 1.3),
        ("1.0.4", "2020-01-05T00:00:00Z", "patch", 1.0, 1.4),
        ("1.0.5", "2020-01-06T00:00:00Z", "patch", 1.0, 11.0),
    ]
    return metrics_from_specs(specs)


class MedianInferenceTests(unittest.TestCase):
    def test_median_points_match_hand_calculation(self):
        summary, contrasts = median_inference(median_fixture(), n_bootstrap=400)
        grouped = summary.set_index("kind")
        self.assertEqual(summary["kind"].tolist(), list(RELEASE_TYPES))
        # Δ 中位数：major 2.0、minor (2+3)/2=2.5、patch 0.3。
        self.assertAlmostEqual(float(grouped.loc["major", "delta"]), 2.0, places=12)
        self.assertAlmostEqual(float(grouped.loc["minor", "delta"]), 2.5, places=12)
        self.assertAlmostEqual(float(grouped.loc["patch", "delta"]), 0.3, places=12)
        # Pre/Post 也分别取类型内中位数。
        self.assertAlmostEqual(float(grouped.loc["minor", "pre"]), 2.5, places=12)
        self.assertAlmostEqual(float(grouped.loc["minor", "post"]), 5.0, places=12)
        self.assertEqual(grouped["ci_status"].tolist(), ["estimable"] * 3)
        for kind in RELEASE_TYPES:
            for metric in ("pre", "post", "delta"):
                low = float(grouped.loc[kind, f"{metric}_ci_low"])
                high = float(grouped.loc[kind, f"{metric}_ci_high"])
                value = float(grouped.loc[kind, metric])
                self.assertTrue(math.isfinite(low) and math.isfinite(high))
                self.assertLessEqual(low, value + 1e-12)
                self.assertGreaterEqual(high, value - 1e-12)

        by_contrast = contrasts.set_index("contrast")
        self.assertEqual(
            by_contrast.index.tolist(), ["major-minor", "major-patch", "minor-patch"]
        )
        self.assertAlmostEqual(
            float(by_contrast.loc["major-minor", "estimate"]), 2.0 - 2.5, places=12
        )
        self.assertAlmostEqual(
            float(by_contrast.loc["major-patch", "estimate"]), 2.0 - 0.3, places=12
        )
        self.assertAlmostEqual(
            float(by_contrast.loc["minor-patch", "estimate"]), 2.5 - 0.3, places=12
        )
        self.assertTrue((contrasts["ci_status"] == "estimable").all())
        # 点估计是原始样本中位数，不由 bootstrap 分布统计量替换。
        self.assertAlmostEqual(float(by_contrast.loc["major-minor", "delta_a"]), 2.0, places=12)

    def test_median_is_robust_to_one_extreme_release_but_mean_is_not(self):
        base = median_fixture()
        changed = base.copy()
        mask = (changed["kind"] == "patch") & (changed["tag"] == "1.0.5")
        changed.loc[mask, "post"] = 1001.0
        changed.loc[mask, "delta"] = changed.loc[mask, "post"] - changed.loc[mask, "pre"]
        base_median, _ = median_inference(base, n_bootstrap=200)
        changed_median, _ = median_inference(changed, n_bootstrap=200)
        base_delta = float(base_median.set_index("kind").loc["patch", "delta"])
        changed_delta = float(changed_median.set_index("kind").loc["patch", "delta"])
        self.assertAlmostEqual(base_delta, 0.3, places=12)
        self.assertAlmostEqual(changed_delta, 0.3, places=12)
        base_mean = float(summarize_release_types(base).set_index("kind").loc["patch", "delta"])
        changed_mean = float(
            summarize_release_types(changed).set_index("kind").loc["patch", "delta"]
        )
        self.assertGreater(changed_mean, base_mean + 100.0)
        # 与主口径并列而非替换：patch 的均值/中位数在原始样本上清楚不同。
        self.assertGreater(abs(changed_mean - changed_delta), 100.0)

    def test_same_seed_is_deterministic_and_scenarios_reinitialize(self):
        metrics = median_fixture()
        first_summary, first_contrasts = median_inference(metrics, n_bootstrap=300, seed=12345)
        second_summary, second_contrasts = median_inference(metrics, n_bootstrap=300, seed=12345)
        pd.testing.assert_frame_equal(first_summary, second_summary)
        pd.testing.assert_frame_equal(first_contrasts, second_contrasts)
        # 每次调用都从同一初始状态新建 PCG64(seed)，与手工同 seed 分层抽样的中位数 CI 一致。
        groups = prepare_group_metrics(metrics)
        sizes = {kind: int(len(groups[kind])) for kind in RELEASE_TYPES}
        indices = draw_stratified_indices(sizes, n_bootstrap=300, seed=12345)
        patch_values = groups["patch"].loc[:, ["pre", "post", "delta"]].to_numpy(dtype=np.float64)
        patch_draws = np.median(patch_values[indices["patch"]], axis=1)
        expected_low, expected_high = percentile_interval(patch_draws[:, 2])
        patch_row = first_summary.set_index("kind").loc["patch"]
        self.assertAlmostEqual(float(patch_row["delta_ci_low"]), expected_low, places=12)
        self.assertAlmostEqual(float(patch_row["delta_ci_high"]), expected_high, places=12)
        # 中间再跑另一 seed 的情景，不会消耗或污染下一次同 seed 的调用。
        median_inference(metrics, n_bootstrap=300, seed=54321)
        third_summary, _ = median_inference(metrics, n_bootstrap=300, seed=12345)
        pd.testing.assert_frame_equal(first_summary, third_summary)

    def test_single_release_and_empty_group_degenerate_ci(self):
        metrics = metrics_from_specs(
            [
                ("1.0.0", "2020-01-01T00:00:00Z", "major", 1.0, 3.0),
                ("1.1.0", "2020-02-01T00:00:00Z", "minor", 1.0, 4.0),
                ("1.2.0", "2020-03-01T00:00:00Z", "minor", 2.0, 8.0),
            ]
        )
        summary, contrasts = median_inference(metrics, n_bootstrap=100)
        grouped = summary.set_index("kind")
        self.assertEqual(int(grouped.loc["major", "n_releases"]), 1)
        self.assertEqual(grouped.loc["major", "ci_status"], "single_release")
        self.assertAlmostEqual(float(grouped.loc["major", "delta"]), 2.0, places=12)
        for metric in ("pre", "post", "delta"):
            self.assertTrue(math.isnan(float(grouped.loc["major", f"{metric}_ci_low"])))
            self.assertTrue(math.isnan(float(grouped.loc["major", f"{metric}_ci_high"])))
        self.assertEqual(grouped.loc["patch", "ci_status"], "empty_group")
        self.assertTrue(math.isnan(float(grouped.loc["patch", "delta"])))
        self.assertTrue(math.isnan(float(grouped.loc["patch", "delta_ci_low"])))

        by_contrast = contrasts.set_index("contrast")
        major_minor = by_contrast.loc["major-minor"]
        self.assertAlmostEqual(float(major_minor["estimate"]), 2.0 - 4.5, places=12)
        self.assertEqual(major_minor["ci_status"], "single_release")
        self.assertTrue(math.isnan(float(major_minor["ci_low"])))
        self.assertTrue(math.isnan(float(major_minor["ci_high"])))
        for name in ("major-patch", "minor-patch"):
            row = by_contrast.loc[name]
            self.assertEqual(row["ci_status"], "empty_group")
            self.assertTrue(math.isnan(float(row["estimate"])))
            self.assertTrue(math.isnan(float(row["ci_low"])))
            self.assertTrue(math.isnan(float(row["ci_high"])))

    def test_build_tidy_table_schema_order_and_flags(self):
        metrics = median_fixture()
        summary, contrasts = median_inference(metrics, n_bootstrap=150)
        table = build_tidy_table(summary, contrasts, scenario="R1_median", n_bootstrap=150)
        self.assertEqual(tuple(table.columns), ROBUSTNESS_COLUMNS)
        self.assertEqual(int(len(table)), 6)
        self.assertEqual(
            table["row_type"].tolist(),
            ["group", "group", "group", "contrast", "contrast", "contrast"],
        )
        self.assertEqual(
            table.loc[table["row_type"] == "group", "kind"].tolist(), list(RELEASE_TYPES)
        )
        self.assertEqual(
            table.loc[table["row_type"] == "contrast", "contrast"].tolist(),
            ["major-minor", "major-patch", "minor-patch"],
        )
        self.assertTrue((table["scenario"] == "R1_median").all())
        self.assertTrue((table["estimator"] == "median").all())
        self.assertTrue((table["classification"] == "shared").all())
        self.assertTrue((table["ci_n_bootstrap"] == 150).all())
        self.assertTrue((table["is_primary_design"] == False).all())  # noqa: E712
        self.assertTrue((table["replaces_main"] == False).all())  # noqa: E712
        self.assertEqual(table.loc[0, "scenario_label"], SCENARIO_LABELS["R1_median"])
        self.assertEqual(table["n_releases"].tolist()[:3], [3, 4, 5])
        self.assertTrue(pd.isna(table.loc[3, "n_releases"]))
        self.assertEqual(table["n_a"].tolist()[3:], [3, 3, 4])
        self.assertTrue(all(kind in SCENARIO_ORDER for kind in table["scenario"]))
        with self.assertRaises(ValueError):
            build_tidy_table(summary, contrasts, scenario="not_a_scenario")


def _counts_row(tag, date, kind, offset, count):
    return {
        "tag": tag,
        "release_date": date,
        "kind": kind,
        "week_offset": offset,
        "bug_count": count,
    }


def baseline_fixture():
    """两个 release 的 -52…+7 逐周计数。

    tag ``1.0.0``（major）：-13 周 1 条、-52 周 43 条，事件前 8 周 0 条、后 8 周各 1 条；
      L=13 时 B=1、分母 5、baseline=0.2、Post=1/0.2=5、Δ=5；
      L=52 时 B=44、分母 44、baseline=1.0、Post=1、Δ=1。
    tag ``1.1.0``（minor）：只在 -52 周有 1 条（-13…-9 为 0），事件周全 0；
      L=13 时基线为 0（须排除），L=52 时 baseline=1/44、ratio 全 0、Δ=0。
    """

    rows = []
    anchor_a = "2020-01-01T00:00:00Z"
    anchor_b = "2020-06-01T00:00:00Z"
    for offset in range(-52, 8):
        if offset == -13:
            count_a = 1
        elif offset == -52:
            count_a = 43
        elif offset >= 0:
            count_a = 1
        else:
            count_a = 0
        rows.append(_counts_row("1.0.0", anchor_a, "major", offset, count_a))
        rows.append(
            _counts_row(
                "1.1.0", anchor_b, "minor", offset, 1 if offset == -52 else 0
            )
        )
    return pd.DataFrame.from_records(rows)


class BaselineSensitivityTests(unittest.TestCase):
    def test_baseline_offsets_follow_lookback_minus_event_window(self):
        self.assertEqual(baseline_offsets(13), tuple(range(-13, -8)))
        self.assertEqual(len(baseline_offsets(13)), 5)
        self.assertEqual(baseline_offsets(52), tuple(range(-52, -8)))
        self.assertEqual(len(baseline_offsets(52)), 44)
        for bad in (8, 0, -13, True, 13.5, "13"):
            with self.assertRaises(ValueError):
                baseline_offsets(bad)  # type: ignore[arg-type]

    def test_count_weekly_bugs_uses_half_open_utc_buckets_and_eligible_issues_only(self):
        anchor = "2020-01-01T00:00:00Z"
        issues = pd.DataFrame.from_records(
            [
                {"kind": "issue", "is_bug": True, "created_at": "2019-10-02T00:00:00Z"},  # -13 周整
                {"kind": "issue", "is_bug": True, "created_at": "2019-11-06T00:00:00Z"},  # -8 周整
                {"kind": "issue", "is_bug": True, "created_at": "2020-01-01T00:00:00Z"},  # offset 0
                {"kind": "issue", "is_bug": True, "created_at": "2020-02-19T00:00:00Z"},  # +7 周整
                {"kind": "issue", "is_bug": True, "created_at": "2020-02-26T00:00:00Z"},  # +8 周，窗外
                {"kind": "issue", "is_bug": True, "created_at": "2019-10-01T23:59:59Z"},  # -14 周，窗外
                {"kind": "issue", "is_bug": False, "created_at": "2020-01-02T00:00:00Z"},  # 非缺陷
                {"kind": "pr", "is_bug": True, "created_at": "2020-01-03T00:00:00Z"},  # PR 不计
            ]
        )
        anchors = pd.DataFrame(
            [{"tag": "1.0.0", "release_date": anchor, "kind": "major"}]
        )
        counts = count_weekly_bugs_from_issues(
            issues, anchors, min_offset=-13, max_offset=7
        )
        self.assertEqual(len(counts), 21)
        self.assertEqual(counts["week_offset"].min(), -13)
        self.assertEqual(counts["week_offset"].max(), 7)
        by_offset = counts.set_index("week_offset")["bug_count"].to_dict()
        self.assertEqual(by_offset[-13], 1)
        self.assertEqual(by_offset[-8], 1)
        self.assertEqual(by_offset[0], 1)
        self.assertEqual(by_offset[7], 1)
        self.assertEqual(sum(by_offset.values()), 4)
        self.assertTrue((counts["tag"] == "1.0.0").all())
        self.assertEqual(counts["kind"].unique().tolist(), ["major"])

    def test_recompute_baseline_hand_calculation_and_zero_baseline(self):
        counts = baseline_fixture()
        result = recompute_metrics_for_baseline(counts, lookback_weeks=13)
        self.assertEqual(tuple(result.columns), BASELINE_METRIC_COLUMNS)
        self.assertEqual(len(result), 2)
        by_tag = result.set_index("tag")
        # L=13: 分母 5、基线 1/5=0.2；事件 Pre 全 0、Post 全 1 -> Post=5、Δ=5。
        self.assertEqual(int(by_tag.loc["1.0.0", "baseline_buckets"]), 5)
        self.assertEqual(int(by_tag.loc["1.0.0", "baseline_bug_count"]), 1)
        self.assertAlmostEqual(float(by_tag.loc["1.0.0", "baseline_weekly_bugs"]), 0.2)
        self.assertAlmostEqual(float(by_tag.loc["1.0.0", "pre"]), 0.0)
        self.assertAlmostEqual(float(by_tag.loc["1.0.0", "post"]), 5.0)
        self.assertAlmostEqual(float(by_tag.loc["1.0.0", "delta"]), 5.0)
        # L=13: 第二个 release 基线为 0 -> 指标是 NaN，而不是沿用主基线或填 0。
        self.assertEqual(int(by_tag.loc["1.1.0", "baseline_bug_count"]), 0)
        self.assertTrue(math.isnan(float(by_tag.loc["1.1.0", "delta"])))

        result_52 = recompute_metrics_for_baseline(counts, lookback_weeks=52)
        by_tag_52 = result_52.set_index("tag")
        # L=52: 分母 44、B=44、baseline=1.0；Post=1、Δ=1；第二个 release 也有基线。
        self.assertEqual(int(by_tag_52.loc["1.0.0", "baseline_buckets"]), 44)
        self.assertAlmostEqual(float(by_tag_52.loc["1.0.0", "baseline_weekly_bugs"]), 1.0)
        self.assertAlmostEqual(float(by_tag_52.loc["1.0.0", "post"]), 1.0)
        self.assertAlmostEqual(float(by_tag_52.loc["1.0.0", "delta"]), 1.0)
        self.assertAlmostEqual(float(by_tag_52.loc["1.1.0", "baseline_weekly_bugs"]), 1 / 44)
        self.assertAlmostEqual(float(by_tag_52.loc["1.1.0", "pre"]), 0.0)
        self.assertAlmostEqual(float(by_tag_52.loc["1.1.0", "delta"]), 0.0)

    def test_recompute_requires_complete_baseline_and_event_offsets(self):
        counts = baseline_fixture()
        missing_baseline = counts.loc[
            ~((counts["tag"] == "1.0.0") & (counts["week_offset"] == -52))
        ]
        with self.assertRaisesRegex(ValueError, "缺少偏移"):
            recompute_metrics_for_baseline(missing_baseline, lookback_weeks=52)
        # L=13 时仅要求 -13…-9，额外更早的 -52 缺失/存在不影响。
        result_13 = recompute_metrics_for_baseline(missing_baseline, lookback_weeks=13)
        self.assertEqual(len(result_13), 2)
        duplicate = pd.concat([counts, counts.iloc[[0]]], ignore_index=True)
        with self.assertRaisesRegex(ValueError, "重复"):
            recompute_metrics_for_baseline(duplicate, lookback_weeks=13)

    def test_baseline_inclusion_excludes_zero_baseline_and_coverage_gap(self):
        counts = baseline_fixture()
        parsed = recompute_metrics_for_baseline(counts, lookback_weeks=13)
        annotated = annotate_baseline_inclusion(
            parsed,
            lookback_weeks=13,
            coverage_start="2019-01-01T00:00:00Z",
            coverage_end="2025-01-01T00:00:00Z",
        )
        by_tag = annotated.set_index("tag")
        self.assertTrue(bool(by_tag.loc["1.0.0", "included"]))
        self.assertEqual(str(by_tag.loc["1.0.0", "exclusion_reason"]), "")
        self.assertFalse(bool(by_tag.loc["1.1.0", "included"]))
        self.assertIn("baseline_nonpositive", str(by_tag.loc["1.1.0", "exclusion_reason"]))

        # 覆盖起点晚于第二个 release 的 a−13 周 -> coverage_start_ok=False。
        late = annotate_baseline_inclusion(
            parsed,
            lookback_weeks=13,
            coverage_start="2020-03-10T00:00:00Z",
            coverage_end="2025-01-01T00:00:00Z",
        ).set_index("tag")
        self.assertFalse(bool(late.loc["1.1.0", "coverage_start_ok"]))
        self.assertIn("coverage_incomplete", str(late.loc["1.1.0", "exclusion_reason"]))

        # 52 周时第二个 release 有基线、覆盖也足够（2019-01 早于 2019-06-01−52 周）。
        parsed_52 = recompute_metrics_for_baseline(counts, lookback_weeks=52)
        ok_52 = annotate_baseline_inclusion(
            parsed_52,
            lookback_weeks=52,
            coverage_start="2019-01-01T00:00:00Z",
            coverage_end="2025-01-01T00:00:00Z",
        )
        self.assertTrue(bool(ok_52.loc[ok_52["tag"] == "1.1.0", "included"].iloc[0]))


def subset_metrics_fixture():
    metrics = median_fixture()
    baselines = {
        "1.0.0": 1.0,  # 等于 1.0：R3 保留
        "2.0.0": 2.0,
        "3.0.0": 0.5,  # 低基线：R3 排除
        "1.1.0": 1.0,
        "1.2.0": 1.5,
        "1.3.0": 0.167,
        "1.4.0": 2.0,
        "1.0.1": 1.0,
        "1.0.2": 1.0,
        "1.0.3": 0.944,
        "1.0.4": 1.0,
        "1.0.5": 1.0,
    }
    metrics["baseline_weekly_bugs"] = metrics["tag"].map(baselines).astype(float)
    return metrics


class SubsetRobustnessTests(unittest.TestCase):
    def test_split_low_baseline_is_strictly_less_than_one_and_keeps_metrics(self):
        metrics = subset_metrics_fixture()
        retained, excluded = split_low_baseline(metrics)
        self.assertEqual(
            set(excluded["tag"]), {"3.0.0", "1.3.0", "1.0.3"}
        )
        self.assertEqual(len(retained) + len(excluded), len(metrics))
        self.assertTrue((retained["baseline_weekly_bugs"] >= 1.0).all())
        self.assertTrue((excluded["baseline_weekly_bugs"] < 1.0).all())
        # 恰好等于 1.0 的 release 必须保留。
        self.assertIn("1.0.0", set(retained["tag"]))
        self.assertNotIn("1.0.0", set(excluded["tag"]))
        original = metrics.set_index("tag")
        for _, row in pd.concat([retained, excluded]).iterrows():
            source = original.loc[row["tag"]]
            for column in ("pre", "post", "delta", "baseline_weekly_bugs"):
                self.assertEqual(row[column], source[column])
        self.assertEqual(
            {kind: int((retained["kind"] == kind).sum()) for kind in RELEASE_TYPES},
            {"major": 2, "minor": 3, "patch": 4},
        )
        with self.assertRaises(ValueError):
            split_low_baseline(metrics, threshold=-1)
        with self.assertRaises(ValueError):
            split_low_baseline(metrics.drop(columns=["baseline_weekly_bugs"]))

    def test_select_greedy_nonoverlap_uses_flags_and_rejects_tag_mismatch(self):
        metrics = subset_metrics_fixture()
        flags = {
            "1.0.0": True,
            "2.0.0": False,
            "3.0.0": False,
            "1.1.0": True,
            "1.2.0": False,
            "1.3.0": False,
            "1.4.0": False,
            "1.0.1": True,
            "1.0.2": False,
            "1.0.3": False,
            "1.0.4": False,
            "1.0.5": False,
        }
        diagnostics = pd.DataFrame(
            {"tag": list(flags), "greedy_nonoverlap": list(flags.values())}
        )
        selected, not_selected = select_greedy_nonoverlap(metrics, diagnostics)
        self.assertEqual(set(selected["tag"]), {"1.0.0", "1.1.0", "1.0.1"})
        self.assertEqual(len(selected) + len(not_selected), len(metrics))
        original = metrics.set_index("tag")
        for _, row in selected.iterrows():
            for column in ("pre", "post", "delta", "baseline_weekly_bugs", "kind"):
                self.assertEqual(row[column], original.loc[row["tag"], column])
        missing = diagnostics.iloc[:-1]
        with self.assertRaises(ValueError):
            select_greedy_nonoverlap(metrics, missing)
        with self.assertRaises(ValueError):
            select_greedy_nonoverlap(metrics, diagnostics.drop(columns=["greedy_nonoverlap"]))
        duplicated = pd.concat([diagnostics, diagnostics.iloc[[0]]], ignore_index=True)
        with self.assertRaises(ValueError):
            select_greedy_nonoverlap(metrics, duplicated)
        # 字符串布尔值也能被识别（CSV 读取可能出现 object 列）。
        as_text = diagnostics.copy()
        as_text["greedy_nonoverlap"] = as_text["greedy_nonoverlap"].map({True: "True", False: "False"})
        selected_text, _ = select_greedy_nonoverlap(metrics, as_text)
        self.assertEqual(set(selected_text["tag"]), set(selected["tag"]))


class LegacyKindTests(unittest.TestCase):
    def test_legacy_kind_only_relabels_and_lists_reclassified_tags(self):
        metrics = metrics_from_specs(
            [
                ("0.11", "2016-05-01T00:00:00Z", "minor", 1.0, 2.0),
                ("0.12", "2016-12-01T00:00:00Z", "minor", 2.0, 2.5),
                ("1.0", "2017-01-01T00:00:00Z", "major", 1.0, 3.0),
                ("1.1.0", "2018-01-01T00:00:00Z", "minor", 1.5, 2.0),
                ("1.0.1", "2018-02-01T00:00:00Z", "patch", 1.0, 1.1),
                ("2.0.0", "2019-01-01T00:00:00Z", "major", 2.0, 4.0),
                ("2.1", "2019-06-01T00:00:00Z", "minor", 0.5, 0.7),
            ]
        )
        original = metrics.copy()
        legacy, reclass = apply_legacy_release_kind(metrics)
        pd.testing.assert_frame_equal(metrics, original)
        self.assertEqual(tuple(reclass.columns), ("tag", "kind_shared", "kind_legacy"))
        self.assertEqual(reclass["tag"].tolist(), ["0.11", "0.12", "2.1"])
        self.assertTrue((reclass["kind_shared"] == "minor").all())
        self.assertTrue((reclass["kind_legacy"] == "patch").all())
        mapped = legacy.set_index("tag")["kind"].to_dict()
        self.assertEqual(mapped["0.11"], "patch")
        self.assertEqual(mapped["0.12"], "patch")
        self.assertEqual(mapped["2.1"], "patch")
        self.assertEqual(mapped["1.0"], "major")
        self.assertEqual(mapped["2.0.0"], "major")
        self.assertEqual(mapped["1.1.0"], "minor")
        self.assertEqual(mapped["1.0.1"], "patch")
        # 除 kind 外全部列完全不变（计数、基线、Pre/Post/Δ）。
        pd.testing.assert_frame_equal(metrics.drop(columns=["kind"]), legacy.drop(columns=["kind"]))
        self.assertEqual(
            {kind: int((legacy["kind"] == kind).sum()) for kind in RELEASE_TYPES},
            {"major": 2, "minor": 1, "patch": 4},
        )

    def test_no_reclassified_tags_returns_empty_table_with_columns(self):
        metrics = metrics_from_specs(
            [
                ("1.0", "2017-01-01T00:00:00Z", "major", 1.0, 3.0),
                ("1.1.0", "2018-01-01T00:00:00Z", "minor", 1.5, 2.0),
                ("1.0.1", "2018-02-01T00:00:00Z", "patch", 1.0, 1.1),
            ]
        )
        legacy, reclass = apply_legacy_release_kind(metrics)
        self.assertTrue(reclass.empty)
        self.assertEqual(tuple(reclass.columns), ("tag", "kind_shared", "kind_legacy"))
        self.assertEqual(legacy["kind"].tolist(), metrics["kind"].tolist())


if __name__ == "__main__":
    unittest.main()
