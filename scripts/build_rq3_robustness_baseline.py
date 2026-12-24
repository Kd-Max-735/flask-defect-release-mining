"""生成 RQ3 D8 R2 基线回看长度稳健性（13 周 / 52 周，协议 v1.3 §6 R2）。

输入（同一冻结输入，只读）：
  data/processed/issues.csv                        合格 issue 的 created_at / is_bug / kind
  data/processed/rq3_release_windows.csv            主事件窗口底表（事件计数与主基线校准）
  data/processed/rq3_release_windows_meta.json      观测覆盖 C_start/C_end 与输入哈希
  data/processed/rq3_release_level_metrics.csv      主分析纳入的 44 个 release anchors
  data/processed/rq3_release_level_metrics_meta.json

输出（processed，入库）：
  data/processed/rq3_type_robustness_r2_baseline.csv
      统一稳健性长表：R2_baseline_13 与 R2_baseline_52 各 6 行（3 group + 3 contrast）。
  data/processed/rq3_type_robustness_r2_releases.csv
      逐 release × 两个 L 的审计表：基线偏移/桶数/基线缺陷数/分母/重算指标/覆盖与纳入/排除原因。
  data/processed/rq3_type_robustness_r2_baseline_meta.json
      输入哈希、覆盖与排除明细、分母与审计残差、bootstrap 口径。

口径（P3 协议 v1.3 §6 R2 的可执行解释，未获 P2 书面确认、不声称已冻结）：
  * 回看 L 周后剔除事件窗 [-8,0)：有效基线 -L…-9，桶数/分母 = L−8；
    R2-13 为 -13…-9 共 5 桶（/5），R2-52 为 -52…-9 共 44 桶（/44）；
  * 事件周 -8…+7 的 bug_count 与主口径完全相同（逐行对账），只用合格
    kind==issue & is_bug 的 created_at 重新点算替代基线窗口；
  * 替代基线须覆盖到 a−L 周且 B_r^(L)>0 才纳入；覆盖不足或零基线逐条排除并
    写明原因，实际 n 按每个 L 重新计算，不沿用主口径样本硬算；
  * 逐 release 重算基线、ratio、Pre/Post/Δ，再做类型内均值与两两 Δ 均值差及
    分层 release 级 bootstrap（每情景重新 seed=20261216、B=10,000）。
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from analysis.release_types import RELEASE_TYPES
from analysis.release_windows import EXPECTED_OFFSETS, ROUNDING_HALF_UNIT, WINDOW_WEEKS
from analysis.rq3_release_bootstrap import (
    BOOTSTRAP_SEED,
    N_BOOTSTRAP,
    bootstrap_inference,
    bootstrap_provenance,
)
from analysis.rq3_type_robustness import (
    BASELINE_AUDIT_COLUMNS,
    BASELINE_SENSITIVITY_LOOKBACKS,
    ROBUSTNESS_COLUMN_DESCRIPTIONS,
    ROBUSTNESS_COLUMNS,
    annotate_baseline_inclusion,
    baseline_offsets,
    build_tidy_table,
    count_weekly_bugs_from_issues,
    recompute_metrics_for_baseline,
)
from scripts.config import PROCESSED, bootstrap
from scripts.rq3_robustness_io import (
    finite_or_none,
    input_record,
    load_main_metrics,
    write_csv,
    write_json,
)

DEFAULT_ISSUES = PROCESSED / "issues.csv"
DEFAULT_WINDOWS = PROCESSED / "rq3_release_windows.csv"
DEFAULT_WINDOWS_META = PROCESSED / "rq3_release_windows_meta.json"
DEFAULT_METRICS = PROCESSED / "rq3_release_level_metrics.csv"
DEFAULT_METRICS_META = PROCESSED / "rq3_release_level_metrics_meta.json"
DEFAULT_OUTPUT = PROCESSED / "rq3_type_robustness_r2_baseline.csv"
DEFAULT_RELEASES_OUTPUT = PROCESSED / "rq3_type_robustness_r2_releases.csv"
DEFAULT_META_OUTPUT = PROCESSED / "rq3_type_robustness_r2_baseline_meta.json"

LOOKBACK_SCENARIOS = {13: "R2_baseline_13", 52: "R2_baseline_52"}


def build_baseline_scenario(
    all_release_metrics: pd.DataFrame,
    *,
    lookback_weeks: int,
    coverage_start: pd.Timestamp | str,
    coverage_end: pd.Timestamp | str,
    n_bootstrap: int = N_BOOTSTRAP,
    seed: int = BOOTSTRAP_SEED,
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, object]]:
    """由 ``recompute_metrics_for_baseline`` 的全量结果生成一个 L 情景。

    返回 ``(tidy_table, release_audit, info)``；未纳入 release 的指标保留在
    审计表但不出现在 bootstrap 样本中，逐条记录原因与实际 n。
    """

    if lookback_weeks not in LOOKBACK_SCENARIOS:
        raise ValueError(f"R2 只预设 L∈{sorted(LOOKBACK_SCENARIOS)}，实际 {lookback_weeks}")
    scenario = LOOKBACK_SCENARIOS[lookback_weeks]
    annotated = annotate_baseline_inclusion(
        all_release_metrics,
        lookback_weeks=lookback_weeks,
        coverage_start=coverage_start,
        coverage_end=coverage_end,
    )
    included = annotated.loc[annotated["included"]].reset_index(drop=True)
    excluded = annotated.loc[~annotated["included"]].reset_index(drop=True)
    if included.empty:
        raise ValueError(f"{scenario} 没有任何纳入 release，不能生成稳健性表")
    group_summary, contrasts = bootstrap_inference(
        included, n_bootstrap=n_bootstrap, seed=seed
    )
    tidy = build_tidy_table(
        group_summary, contrasts, scenario=scenario, seed=seed, n_bootstrap=n_bootstrap
    )

    audit = annotated.copy()
    audit.insert(0, "scenario", scenario)
    audit["release_date"] = pd.to_datetime(audit["release_date"], utc=True).dt.strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    audit = audit.loc[:, list(BASELINE_AUDIT_COLUMNS)].reset_index(drop=True)

    offsets = baseline_offsets(lookback_weeks)
    excluded_records = [
        {
            "tag": str(row.tag),
            "release_date": pd.Timestamp(row.release_date).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "kind": str(row.kind),
            "baseline_bug_count": int(row.baseline_bug_count),
            "baseline_weekly_bugs": finite_or_none(row.baseline_weekly_bugs),
            "reason": str(row.exclusion_reason),
        }
        for row in excluded.itertuples(index=False)
    ]
    included_counts = {
        kind: int((included["kind"] == kind).sum()) for kind in RELEASE_TYPES
    }
    all_counts = {
        kind: int((annotated["kind"] == kind).sum()) for kind in RELEASE_TYPES
    }
    info: dict[str, object] = {
        "scenario": scenario,
        "lookback_weeks": int(lookback_weeks),
        "baseline_offset_start": int(offsets[0]),
        "baseline_offset_end": int(offsets[-1]),
        "baseline_buckets": int(len(offsets)),
        "denominator": int(len(offsets)),
        "counts_by_kind_included": included_counts,
        "counts_by_kind_excluded": {
            kind: all_counts[kind] - included_counts[kind] for kind in RELEASE_TYPES
        },
        "n_included": int(len(included)),
        "n_excluded": int(len(excluded)),
        "excluded": excluded_records,
    }
    return tidy, audit, info


def audit_against_main(
    counts: pd.DataFrame,
    windows: pd.DataFrame,
    *,
    baseline_tolerance: float = ROUNDING_HALF_UNIT,
) -> dict[str, object]:
    """核对独立点算的逐周计数：事件窗逐行等于底表，-26…-9 基线复算在主表精度内。"""

    event = counts.loc[
        counts["week_offset"].isin(EXPECTED_OFFSETS), ["tag", "week_offset", "bug_count"]
    ]
    frozen = windows.loc[:, ["tag", "week_offset", "bug_count"]].copy()
    event = event.copy()
    event["tag"] = event["tag"].astype(str)
    frozen["tag"] = frozen["tag"].astype(str)
    event["week_offset"] = event["week_offset"].astype(int)
    frozen["week_offset"] = frozen["week_offset"].astype(int)
    merged = event.merge(
        frozen,
        on=["tag", "week_offset"],
        how="outer",
        suffixes=("_recount", "_frozen"),
        indicator=True,
    )
    unmatched = int((merged["_merge"] != "both").sum())
    both = merged.loc[merged["_merge"] == "both"]
    mismatches = int((both["bug_count_recount"] != both["bug_count_frozen"]).sum())
    if unmatched or mismatches or len(merged) != len(frozen):
        raise ValueError(
            f"事件周计数对账失败：unmatched={unmatched}, bug_count_mismatches={mismatches}, "
            f"merged_rows={len(merged)}, frozen_rows={len(frozen)}"
        )

    main_offsets = list(range(-26, -8))
    baseline_counts = (
        counts.loc[counts["week_offset"].isin(main_offsets)]
        .groupby("tag", sort=False)["bug_count"]
        .sum()
        / len(main_offsets)
    )
    stored = windows.drop_duplicates("tag").set_index("tag")["baseline_weekly_bugs"].astype(float)
    if set(baseline_counts.index.astype(str)) != set(stored.index.astype(str)):
        raise ValueError("主基线复算的 tag 集合与窗口底表不一致")
    baseline_counts.index = baseline_counts.index.astype(str)
    stored.index = stored.index.astype(str)
    differences = (baseline_counts - stored).abs()
    max_difference = float(differences.max())
    over_tolerance = int((differences > baseline_tolerance + 1e-12).sum())
    if over_tolerance:
        raise ValueError(
            f"主基线 -26…-9 复算与底表 3 位小数差最大 {max_difference:.6g}，"
            f"超过容差 {baseline_tolerance} 的 tag 数 {over_tolerance}"
        )
    return {
        "event_rows_compared": int(len(frozen)),
        "event_rows_unmatched": unmatched,
        "event_bug_count_mismatches": mismatches,
        "event_recount_matches_frozen": True,
        "main_baseline_offsets": "-26…-9",
        "main_baseline_buckets": len(main_offsets),
        "main_baseline_max_abs_diff_vs_frozen_3dp": max_difference,
        "main_baseline_rounding_tolerance": baseline_tolerance,
        "main_baseline_tags_over_tolerance": over_tolerance,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成 RQ3 D8 R2 基线回看长度敏感性")
    parser.add_argument("--issues", type=Path, default=DEFAULT_ISSUES)
    parser.add_argument("--windows", type=Path, default=DEFAULT_WINDOWS)
    parser.add_argument("--windows-meta", type=Path, default=DEFAULT_WINDOWS_META)
    parser.add_argument("--metrics", type=Path, default=DEFAULT_METRICS)
    parser.add_argument("--metrics-meta", type=Path, default=DEFAULT_METRICS_META)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--releases-output", type=Path, default=DEFAULT_RELEASES_OUTPUT)
    parser.add_argument("--meta-output", type=Path, default=DEFAULT_META_OUTPUT)
    args = parser.parse_args(argv)

    bootstrap()
    for label, path in (
        ("issues 表", args.issues),
        ("主窗口底表", args.windows),
        ("主窗口元数据", args.windows_meta),
    ):
        if not path.exists():
            raise SystemExit(f"缺少{label} {path}，R2 必须使用同一冻结输入重算，不能用示例数代替")
    metrics, metrics_meta = load_main_metrics(args.metrics, args.metrics_meta)
    try:
        windows_meta = json.loads(args.windows_meta.read_text(encoding="utf-8"))
        coverage = windows_meta["coverage"]
        coverage_start = pd.Timestamp(coverage["c_start"])
        coverage_end = pd.Timestamp(coverage["c_end"])
    except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        raise SystemExit(f"无法读取主窗口元数据的 obs coverage：{exc}") from exc

    issues = pd.read_csv(args.issues, encoding="utf-8-sig")
    windows = pd.read_csv(args.windows, encoding="utf-8-sig")
    anchors = metrics.loc[:, ["tag", "release_date", "kind"]].copy()
    try:
        counts = count_weekly_bugs_from_issues(
            issues, anchors, min_offset=-52, max_offset=WINDOW_WEEKS - 1
        )
        calibration = audit_against_main(counts, windows)
    except ValueError as exc:
        raise SystemExit(f"R2 逐周重算或主口径校准失败：{exc}") from exc

    if set(counts["tag"].astype(str)) != set(metrics["tag"].astype(str)):
        raise SystemExit("R2 逐周计数表的 tag 集合与主分析纳入集合不一致")

    tidy_parts: list[pd.DataFrame] = []
    audits: list[pd.DataFrame] = []
    scenario_info: dict[str, dict[str, object]] = {}
    try:
        for lookback in BASELINE_SENSITIVITY_LOOKBACKS:
            all_metrics = recompute_metrics_for_baseline(counts, lookback_weeks=lookback)
            tidy, audit, info = build_baseline_scenario(
                all_metrics,
                lookback_weeks=lookback,
                coverage_start=coverage_start,
                coverage_end=coverage_end,
            )
            # 独立复算点估计：纳入 release 的组内算术均值应与长表一致。
            included = audit.loc[audit["included"].astype(bool)]
            group_rows = tidy.loc[tidy["row_type"] == "group"].set_index("kind")
            for kind in RELEASE_TYPES:
                subset = included.loc[included["kind"] == kind]
                for metric in ("pre", "post", "delta"):
                    expected = float(subset[metric].astype(float).mean())
                    actual = float(group_rows.loc[kind, metric])
                    if abs(expected - actual) > 1e-12:
                        raise ValueError(
                            f"{info['scenario']} {kind} {metric} 点估计与纳入 release 均值不一致"
                        )
            info["counts_actual_n"] = {
                kind: int(group_rows.loc[kind, "n_releases"]) for kind in RELEASE_TYPES
            }
            info["group_estimates"] = {
                str(row.kind): {
                    "n_releases": int(row.n_releases),
                    "pre": finite_or_none(row.pre),
                    "post": finite_or_none(row.post),
                    "delta": finite_or_none(row.delta),
                    "pre_ci_low": finite_or_none(row.pre_ci_low),
                    "pre_ci_high": finite_or_none(row.pre_ci_high),
                    "post_ci_low": finite_or_none(row.post_ci_low),
                    "post_ci_high": finite_or_none(row.post_ci_high),
                    "delta_ci_low": finite_or_none(row.delta_ci_low),
                    "delta_ci_high": finite_or_none(row.delta_ci_high),
                    "ci_status": str(row.ci_status),
                }
                for row in tidy.loc[tidy["row_type"] == "group"].itertuples(index=False)
            }
            info["contrast_estimates"] = {
                str(row.contrast): {
                    "n_a": int(row.n_a),
                    "n_b": int(row.n_b),
                    "delta_a": finite_or_none(row.delta_a),
                    "delta_b": finite_or_none(row.delta_b),
                    "estimate": finite_or_none(row.estimate),
                    "ci_low": finite_or_none(row.ci_low),
                    "ci_high": finite_or_none(row.ci_high),
                    "ci_status": str(row.ci_status),
                }
                for row in tidy.loc[tidy["row_type"] == "contrast"].itertuples(index=False)
            }
            scenario_info[str(info["scenario"])] = info
            tidy_parts.append(tidy)
            audits.append(audit)
    except ValueError as exc:
        raise SystemExit(f"R2 基线敏感性计算失败：{exc}") from exc

    tidy_table = pd.concat(tidy_parts, ignore_index=True)
    audit_table = pd.concat(audits, ignore_index=True)
    if tidy_table["scenario"].tolist() != [
        scenario for lookback in BASELINE_SENSITIVITY_LOOKBACKS for scenario in [LOOKBACK_SCENARIOS[lookback]] * 6
    ]:
        # 仅作结构自检；真正的固定顺序由 build_tidy_table 保证。
        raise SystemExit("R2 稳健性长表情景行顺序异常")
    write_csv(tidy_table, args.output)
    write_csv(audit_table, args.releases_output)

    snapshot_hashes = (
        metrics["input_snapshot_sha256"].dropna().astype(str).unique().tolist()
        if "input_snapshot_sha256" in metrics.columns
        else []
    )
    metadata: dict[str, object] = {
        "table": "rq3_type_robustness_r2_baseline",
        "stage": "D8 R2",
        "status": "preset_robustness_result",
        "exploratory_only": True,
        "inference_status": "exploratory_not_causal",
        "protocol_version": "v1.3",
        "description": (
            "RQ3 D8 R2 基线回看长度敏感性（协议 §6 R2）：按 P3 可执行解释，R2-13 回看 13 周"
            "并剔除事件窗，有效基线 -13…-9 共 5 桶（分母 5）；R2-52 为 -52…-9 共 44 桶"
            "（分母 44）。同一 is_bug、同一合格 issue 与事件计数，重新点算替代基线、ratio、"
            "Pre/Post/Δ、三组均值与两两 Δ 均值差及分层 bootstrap 区间；实际 n 按每个 L 重算。"
        ),
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "generator": "python -m scripts.build_rq3_robustness_baseline",
        "interpretation_status": (
            "P3 协议 v1.3 §6 R2 的可执行解释（回看 L 周再剔除事件窗，分母 L−8）；"
            "P1/P2 的书面确认未取得，不声称 R2 偏移已由团队冻结；按用户指示的自解阻口径执行。"
        ),
        "scenarios": list(LOOKBACK_SCENARIOS.values()),
        "scenario_order_in_table": list(LOOKBACK_SCENARIOS.values()),
        "functions": {
            "count_weekly_bugs_from_issues": "analysis.rq3_type_robustness:count_weekly_bugs_from_issues",
            "recompute_metrics_for_baseline": "analysis.rq3_type_robustness:recompute_metrics_for_baseline",
            "annotate_baseline_inclusion": "analysis.rq3_type_robustness:annotate_baseline_inclusion",
            "build_tidy_table": "analysis.rq3_type_robustness:build_tidy_table",
        },
        "inputs": {
            "issues": input_record(args.issues, rows=int(len(issues))),
            "rq3_release_windows": input_record(
                args.windows, rows=int(len(windows)), tags=int(windows["tag"].nunique())
            ),
            "rq3_release_windows_meta": input_record(
                args.windows_meta,
                c_start=str(coverage.get("c_start")),
                c_end=str(coverage.get("c_end")),
            ),
            "release_level_metrics": input_record(
                args.metrics,
                rows=int(len(metrics)),
                snapshot_sha256=snapshot_hashes[0] if len(snapshot_hashes) == 1 else snapshot_hashes,
            ),
            "release_level_metrics_meta": input_record(
                args.metrics_meta,
                included_releases=metrics_meta["summary"].get("included_releases"),
            ),
        },
        "source_snapshot": {
            "input_windows_sha256": snapshot_hashes,
            "coverage_start": str(coverage.get("c_start")),
            "coverage_end": str(coverage.get("c_end")),
            "note": "与 D3/D7 同一冻结输入；原始 issues 快照不入库，哈希见 inputs。",
        },
        "method": {
            "lookback_semantics": "从锚点 a 向前回看 L 周再剔除事件窗 [-8,0)：有效偏移 -L…-9，桶数/分母 = L−8",
            "baseline_weekly_bugs": "B_r^(L) / (L−8)，其中 B_r^(L)=Σ_{k=-L}^{-9} bug_count[r,k]；分母不是 L",
            "ratio": "bug_count[r,k] / baseline_weekly_bugs^(L)，事件周 k=-8…+7 的 bug_count 不变",
            "release_metrics": "Pre_r/Post_r 为事件窗前/后 8 周 ratio 的等权均值；Δ_r = Post_r − Pre_r",
            "aggregation": "类型内对 release 的 Pre/Post/Δ 等权算术平均；两两对比 = Δ̄_a − Δ̄_b（主式）",
            "inclusion": (
                "从主分析纳入集合出发（事件窗完整、同一 is_bug、C_end>=a+8 周已满足）；"
                "替代基线还须 C_start <= a−L 周且 baseline_weekly_bugs^(L) > 0；"
                "不满足者逐条写 excluded，不补零、不沿用主口径基线"
            ),
            "point_estimate": "原始纳入样本的组内算术均值，不由 bootstrap 均值替代",
            "interval": (
                "每个 L 情景重新初始化 PCG64(20261216)、B=10,000；按 kind 分层、类型内有放回抽 "
                "n_g 个 release 的完整三元组；组内与两两差值同一批 draws 取 2.5%/97.5% 百分位"
            ),
            "degenerate": "n_g=0 为 empty_group（NA）；n_g=1 点估计照报但 CI NA（single_release）；不补样本/不合并类型",
            "no_p_values": "不计算 p 值、不宣称确认性显著或因果；主口径保留且不被替换",
        },
        "bootstrap": {
            **bootstrap_provenance(),
            "per_scenario_fresh_generator": True,
            "unit": "release（完整 Pre/Post/Δ 三元组）",
            "stratification": "kind（major / minor / patch），类型内各自有放回抽 n_g 个",
            "group_order": list(RELEASE_TYPES),
            "within_group_order": "release_date（UTC 升序），tag（升序）",
        },
        "calibration_against_main": calibration,
        "summary": {
            "rows": int(len(tidy_table)),
            "group_rows": int((tidy_table["row_type"] == "group").sum()),
            "contrast_rows": int((tidy_table["row_type"] == "contrast").sum()),
            "scenarios": scenario_info,
            "all_scenarios_have_both_lengths": sorted(scenario_info) == sorted(
                LOOKBACK_SCENARIOS.values()
            ),
            "main_reference_unchanged": True,
            "main_retained_alongside_r2": True,
        },
        "audits": {
            "event_counts_compared": calibration["event_rows_compared"],
            "event_counts_all_match_frozen": calibration["event_recount_matches_frozen"],
            "main_baseline_max_abs_diff_vs_frozen_3dp": calibration[
                "main_baseline_max_abs_diff_vs_frozen_3dp"
            ],
            "main_baseline_rounding_tolerance": calibration["main_baseline_rounding_tolerance"],
            "audit_release_rows": int(len(audit_table)),
            "audit_rows_per_scenario": {
                scenario: int((audit_table["scenario"] == scenario).sum())
                for scenario in LOOKBACK_SCENARIOS.values()
            },
            "point_estimate_vs_included_release_mean_tolerance": 1e-12,
            "n_counts_match_tidy_table": all(
                info["counts_actual_n"] == info["counts_by_kind_included"]
                for info in scenario_info.values()
            ),
            "scenario_row_count": {
                scenario: int((tidy_table["scenario"] == scenario).sum())
                for scenario in LOOKBACK_SCENARIOS.values()
            },
        },
        "columns": {
            **{column: ROBUSTNESS_COLUMN_DESCRIPTIONS.get(column, "") for column in ROBUSTNESS_COLUMNS},
            "r2_releases_columns": {
                "scenario": "R2_baseline_13 / R2_baseline_52",
                "lookback_weeks": "回看长度 L∈{13,52} 周",
                "baseline_offset_start": "有效基线首桶偏移 = -L",
                "baseline_offset_end": "有效基线末桶偏移 = -9（不含事件窗 -8…-1）",
                "baseline_buckets": "有效基线桶数/分母 = L−8（5 或 44）",
                "baseline_bug_count": "B_r^(L)：替代基线各周 bug_count 之和（整数）",
                "baseline_weekly_bugs": "B_r^(L) / (L−8)，未提前舍入",
                "pre/post/delta": "用替代 baseline/ratio 重算的 release 级指标；基线为 0 时为空",
                "coverage_start_ok": "C_start <= a−L 周",
                "coverage_end_ok": "C_end >= a+8 周",
                "baseline_positive": "B_r^(L) > 0（等价于 baseline_weekly_bugs^(L)>0）",
                "included": "该 L 情景是否参与类型汇总与 bootstrap",
                "exclusion_reason": "未纳入原因（coverage_incomplete / baseline_nonpositive）；纳入行为空",
            },
        },
    }
    write_json(metadata, args.meta_output)

    for scenario, info in scenario_info.items():
        print(
            f"{scenario}: L={info['lookback_weeks']}，有效基线 "
            f"{info['baseline_offset_start']}…{info['baseline_offset_end']} 共 {info['baseline_buckets']} 桶"
            f"（分母 {info['denominator']}）；纳入 n={info['n_included']}，排除 {info['n_excluded']}"
            f" 实际按类 {info['counts_actual_n']}"
        )
        if info["excluded"]:
            print(
                "  排除："
                + "、".join(
                    f"{item['tag']}（{item['kind']}，{item['reason']}）" for item in info["excluded"]
                )
            )
        for kind in RELEASE_TYPES:
            item = info["group_estimates"][kind]
            ci = (
                f"[{item['delta_ci_low']:+.6f}, {item['delta_ci_high']:+.6f}]"
                if item["ci_status"] == "estimable"
                else f"NA（{item['ci_status']}）"
            )
            print(
                f"  {kind:5s} n={item['n_releases']:2d} Δ={item['delta']:+.6f} 95% CI {ci}"
            )
        for name, item in info["contrast_estimates"].items():
            ci = (
                f"[{item['ci_low']:+.6f}, {item['ci_high']:+.6f}]"
                if item["ci_status"] == "estimable"
                else f"NA（{item['ci_status']}）"
            )
            print(f"  {name:12s} estimate={item['estimate']:+.6f} 95% CI {ci}")
    print(
        f"事件周计数对账 {calibration['event_rows_compared']} 行全部一致；"
        f"主基线 -26…-9 复算最大差 {calibration['main_baseline_max_abs_diff_vs_frozen_3dp']:.6g}"
        f"（容差 {calibration['main_baseline_rounding_tolerance']}）"
    )
    print(f"已写入 {args.output}")
    print(f"已写入 {args.releases_output}")
    print(f"已写入 {args.meta_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
