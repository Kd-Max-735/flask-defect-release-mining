"""生成 RQ3 D8 R3–R4 子集稳健性（低基线与贪心非重叠，协议 v1.3 §6 R3/R4）。

输入（D6 R1 主指标 + D4 诊断，只读）：
  data/processed/rq3_release_level_metrics.csv / _meta.json     release 级主指标与纳入集合
  data/processed/rq3_release_diagnostics.csv / _meta.json       D4 的 low_baseline / overlaps_any /
                                                                 overlap_fraction / greedy_nonoverlap

输出（processed，入库）：
  data/processed/rq3_type_robustness_r3_r4_subsets.csv
      统一稳健性长表：R3_baseline_ge_1 与 R4_greedy_nonoverlap 各 6 行（3 group + 3 contrast）。
  data/processed/rq3_type_robustness_subset_members.csv
      每个情景 × 每个主分析纳入 release 的成员审计：是否纳入、原因、主基线、重叠与贪心标记。
  data/processed/rq3_type_robustness_r3_r4_subsets_meta.json
      输入哈希、成员/排除名单、重叠汇总、实际 n、退化状态、审计与 bootstrap 口径。

口径：
  * R3：从主分析已纳入集合出发，严格排除 ``baseline_weekly_bugs < 1``（等于 1 保留）；
    主基线、ratio 与逐 release Pre/Post/Δ 不重算，只改变参与汇总的 release 集合。
  * R4：直接使用 D4 按预定义规则（anchor UTC 升序、tag 升序，仅与已接受窗口无正时长
    相交才接受）得到的 ``greedy_nonoverlap`` 子集；不重写规则、不按类型贪心、不按结果替换。
  * 两个情景各自按主式重算类型内均值/两两 Δ 均值差，并重新初始化 seed=20261216、
    B=10,000 做分层 release 级 bootstrap；n=1/0 按协议 §5.3 报 NA 与退化状态。
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from analysis.release_types import RELEASE_TYPES
from analysis.rq3_diagnostics import LOW_BASELINE_THRESHOLD
from analysis.rq3_release_bootstrap import (
    bootstrap_inference,
    bootstrap_provenance,
)
from analysis.rq3_type_robustness import (
    ROBUSTNESS_COLUMN_DESCRIPTIONS,
    ROBUSTNESS_COLUMNS,
    SCENARIO_LABELS,
    SUBSET_MEMBER_COLUMNS,
    build_tidy_table,
    select_greedy_nonoverlap,
    split_low_baseline,
)
from scripts.config import PROCESSED, bootstrap
from scripts.rq3_robustness_io import (
    finite_or_none,
    input_record,
    load_main_metrics,
    write_csv,
    write_json,
)

DEFAULT_METRICS = PROCESSED / "rq3_release_level_metrics.csv"
DEFAULT_METRICS_META = PROCESSED / "rq3_release_level_metrics_meta.json"
DEFAULT_DIAGNOSTICS = PROCESSED / "rq3_release_diagnostics.csv"
DEFAULT_DIAGNOSTICS_META = PROCESSED / "rq3_release_diagnostics_meta.json"
DEFAULT_OUTPUT = PROCESSED / "rq3_type_robustness_r3_r4_subsets.csv"
DEFAULT_MEMBERS_OUTPUT = PROCESSED / "rq3_type_robustness_subset_members.csv"
DEFAULT_META_OUTPUT = PROCESSED / "rq3_type_robustness_r3_r4_subsets_meta.json"

SCENARIO_R3 = "R3_baseline_ge_1"
SCENARIO_R4 = "R4_greedy_nonoverlap"


def _estimate_summary(tidy: pd.DataFrame) -> tuple[dict[str, object], dict[str, object]]:
    groups = tidy.loc[tidy["row_type"] == "group"].set_index("kind")
    group_estimates: dict[str, object] = {}
    for kind in RELEASE_TYPES:
        row = groups.loc[kind]
        group_estimates[str(kind)] = {
            "n_releases": int(row["n_releases"]),
            "pre": finite_or_none(row["pre"]),
            "post": finite_or_none(row["post"]),
            "delta": finite_or_none(row["delta"]),
            "pre_ci_low": finite_or_none(row["pre_ci_low"]),
            "pre_ci_high": finite_or_none(row["pre_ci_high"]),
            "post_ci_low": finite_or_none(row["post_ci_low"]),
            "post_ci_high": finite_or_none(row["post_ci_high"]),
            "delta_ci_low": finite_or_none(row["delta_ci_low"]),
            "delta_ci_high": finite_or_none(row["delta_ci_high"]),
            "ci_status": str(row["ci_status"]),
        }
    contrasts = tidy.loc[tidy["row_type"] == "contrast"]
    contrast_estimates: dict[str, object] = {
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
        for row in contrasts.itertuples(index=False)
    }
    return group_estimates, contrast_estimates


def _audit_subset_points(tidy: pd.DataFrame, subset: pd.DataFrame, scenario: str) -> None:
    groups = tidy.loc[tidy["row_type"] == "group"].set_index("kind")
    for kind in RELEASE_TYPES:
        members = subset.loc[subset["kind"] == kind]
        n_tidy = int(groups.loc[kind, "n_releases"])
        if n_tidy != len(members):
            raise ValueError(f"{scenario} {kind} n_releases={n_tidy} 与子集行数 {len(members)} 不一致")
        if len(members) == 0:
            continue
        for metric in ("pre", "post", "delta"):
            expected = float(members[metric].astype(float).mean())
            actual = float(groups.loc[kind, metric])
            if abs(expected - actual) > 1e-12:
                raise ValueError(f"{scenario} {kind} {metric} 点估计与子集 release 均值不一致")


def _bool_series(series: pd.Series, *, field: str) -> pd.Series:
    if pd.api.types.is_bool_dtype(series):
        return series.astype(bool)
    normalised = series.astype(str).str.strip().str.lower()
    mapping = {"true": True, "false": False, "1": True, "0": False}
    unknown = normalised[~normalised.isin(mapping)]
    if not unknown.empty:
        raise ValueError(f"诊断表 {field} 含无法识别的取值：{unknown.unique().tolist()}")
    return normalised.map(mapping).astype(bool)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成 RQ3 D8 R3–R4 低基线与贪心非重叠子集稳健性")
    parser.add_argument("--metrics", type=Path, default=DEFAULT_METRICS)
    parser.add_argument("--metrics-meta", type=Path, default=DEFAULT_METRICS_META)
    parser.add_argument("--diagnostics", type=Path, default=DEFAULT_DIAGNOSTICS)
    parser.add_argument("--diagnostics-meta", type=Path, default=DEFAULT_DIAGNOSTICS_META)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--members-output", type=Path, default=DEFAULT_MEMBERS_OUTPUT)
    parser.add_argument("--meta-output", type=Path, default=DEFAULT_META_OUTPUT)
    args = parser.parse_args(argv)

    bootstrap()
    if not args.diagnostics.exists():
        raise SystemExit(f"缺少 D4 诊断表 {args.diagnostics}，R3/R4 必须读取真实子集标记")
    metrics, metrics_meta = load_main_metrics(args.metrics, args.metrics_meta)
    diagnostics = pd.read_csv(args.diagnostics, encoding="utf-8-sig")
    required_diag = (
        "tag",
        "kind",
        "release_date",
        "baseline_weekly_bugs",
        "overlap_count",
        "overlaps_any",
        "overlap_fraction",
        "window_start",
        "window_end",
        "greedy_nonoverlap",
        "low_baseline",
    )
    missing_diag = [column for column in required_diag if column not in diagnostics.columns]
    if missing_diag:
        raise SystemExit(f"D4 诊断表缺少列：{missing_diag}")
    diagnostics["tag"] = diagnostics["tag"].astype(str)
    if len(diagnostics) != len(metrics) or set(diagnostics["tag"]) != set(metrics["tag"]):
        raise SystemExit("D4 诊断表与 D6 主指标表的 release 集合不一致，停止 R3/R4")
    diagnostics["low_baseline"] = _bool_series(diagnostics["low_baseline"], field="low_baseline")
    diagnostics["greedy_nonoverlap"] = _bool_series(
        diagnostics["greedy_nonoverlap"], field="greedy_nonoverlap"
    )
    diagnostics["overlaps_any"] = _bool_series(diagnostics["overlaps_any"], field="overlaps_any")

    try:
        retained_r3, excluded_r3 = split_low_baseline(metrics, threshold=LOW_BASELINE_THRESHOLD)
        diag_low_tags = set(diagnostics.loc[diagnostics["low_baseline"], "tag"])
        if diag_low_tags != set(excluded_r3["tag"].astype(str)):
            raise ValueError("R3 排除 tag 与 D4 诊断 low_baseline 标记不一致")
        if bool(retained_r3["baseline_weekly_bugs"].astype(float).lt(LOW_BASELINE_THRESHOLD).any()):
            raise ValueError("R3 保留集合仍含 baseline_weekly_bugs < 1 的 release")
        if bool(excluded_r3["baseline_weekly_bugs"].astype(float).ge(LOW_BASELINE_THRESHOLD).any()):
            raise ValueError("R3 排除集合含 baseline_weekly_bugs >= 1 的 release（阈值必须严格小于）")

        selected_r4, unselected_r4 = select_greedy_nonoverlap(metrics, diagnostics)
        diag_greedy_tags = set(diagnostics.loc[diagnostics["greedy_nonoverlap"], "tag"])
        if diag_greedy_tags != set(selected_r4["tag"].astype(str)):
            raise ValueError("R4 选中 tag 与 D4 诊断 greedy_nonoverlap 标记不一致")

        # 额外核查选中窗口两两没有正时长交集（半开区间边界相接允许）。
        diag_index = diagnostics.set_index("tag")
        intervals = []
        for tag in selected_r4["tag"].astype(str):
            row = diag_index.loc[tag]
            start = pd.Timestamp(row["window_start"])
            end = pd.Timestamp(row["window_end"])
            if start.tzinfo is None or end.tzinfo is None or end <= start:
                raise ValueError(f"R4 选中窗口 tag={tag!r} 的 window_start/window_end 非法")
            intervals.append((start, end, tag))
        for index, (start_a, end_a, tag_a) in enumerate(intervals):
            for start_b, end_b, tag_b in intervals[index + 1 :]:
                if max(start_a, start_b) < min(end_a, end_b):
                    raise ValueError(f"R4 贪心选中窗口仍有重叠：{tag_a} 与 {tag_b}")
        selected_disjoint = True

        summary_r3, contrasts_r3 = bootstrap_inference(retained_r3)
        tidy_r3 = build_tidy_table(summary_r3, contrasts_r3, scenario=SCENARIO_R3)
        _audit_subset_points(tidy_r3, retained_r3, SCENARIO_R3)

        summary_r4, contrasts_r4 = bootstrap_inference(selected_r4)
        tidy_r4 = build_tidy_table(summary_r4, contrasts_r4, scenario=SCENARIO_R4)
        _audit_subset_points(tidy_r4, selected_r4, SCENARIO_R4)
    except ValueError as exc:
        raise SystemExit(f"R3/R4 子集稳健性计算或审计失败：{exc}") from exc

    tidy_table = pd.concat([tidy_r3, tidy_r4], ignore_index=True)

    member_frames: list[pd.DataFrame] = []
    ordered = metrics.copy()
    ordered["_anchor"] = pd.to_datetime(ordered["release_date"], utc=True)
    ordered = ordered.sort_values(["_anchor", "tag"], kind="mergesort").reset_index(drop=True)
    diag_by_tag = diagnostics.set_index("tag")
    for scenario, include_mask, excluded_reason in (
        (
            SCENARIO_R3,
            ordered["tag"].astype(str).isin(set(retained_r3["tag"].astype(str))),
            f"low_baseline_lt_{LOW_BASELINE_THRESHOLD:g}",
        ),
        (
            SCENARIO_R4,
            ordered["tag"].astype(str).isin(set(selected_r4["tag"].astype(str))),
            "not_selected_by_greedy_nonoverlap",
        ),
    ):
        rows: list[dict[str, object]] = []
        for row in ordered.itertuples():
            tag = str(row.tag)
            diag_row = diag_by_tag.loc[tag]
            included = bool(include_mask.loc[row.Index])
            rows.append(
                {
                    "scenario": scenario,
                    "tag": tag,
                    "release_date": pd.Timestamp(row.release_date).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "kind": str(row.kind),
                    "baseline_weekly_bugs": float(row.baseline_weekly_bugs),
                    "overlap_count": int(diag_row["overlap_count"]),
                    "overlap_fraction": float(diag_row["overlap_fraction"]),
                    "greedy_nonoverlap": bool(diag_row["greedy_nonoverlap"]),
                    "low_baseline": bool(diag_row["low_baseline"]),
                    "included": included,
                    "exclusion_reason": "" if included else excluded_reason,
                }
            )
        member_frames.append(pd.DataFrame.from_records(rows, columns=list(SUBSET_MEMBER_COLUMNS)))
    members = pd.concat(member_frames, ignore_index=True)

    write_csv(tidy_table, args.output)
    write_csv(members, args.members_output, float_format="%.10f")

    n_total = int(len(metrics))
    overlap_diag = {
        "n_main_included": n_total,
        "n_overlaps_any": int(diagnostics["overlaps_any"].sum()),
        "overlap_any_fraction": float(diagnostics["overlaps_any"].mean()),
        "overlap_any_definition": "n(overlaps_any)/|M|；窗口 E_r=[a−8周,a+8周) 有正时长交集的其它主分析 release",
        "mean_overlap_fraction_union_duration": float(diagnostics["overlap_fraction"].mean()),
        "max_overlap_fraction_union_duration": float(diagnostics["overlap_fraction"].max()),
        "n_low_baseline": int(diagnostics["low_baseline"].sum()),
        "n_greedy_nonoverlap": int(diagnostics["greedy_nonoverlap"].sum()),
    }

    group_r3, contrast_r3 = _estimate_summary(tidy_r3)
    group_r4, contrast_r4 = _estimate_summary(tidy_r4)
    excluded_r3_counts = {
        kind: int((excluded_r3["kind"] == kind).sum()) for kind in RELEASE_TYPES
    }
    unselected_r4_counts = {
        kind: int((unselected_r4["kind"] == kind).sum()) for kind in RELEASE_TYPES
    }

    scenario_info: dict[str, dict[str, object]] = {
        SCENARIO_R3: {
            "scenario": SCENARIO_R3,
            "scenario_label": SCENARIO_LABELS[SCENARIO_R3],
            "rule": f"从主分析已纳入 {n_total} 个 release 中排除主基线 baseline_weekly_bugs < {LOW_BASELINE_THRESHOLD:g}（严格小于）",
            "threshold": float(LOW_BASELINE_THRESHOLD),
            "n_main": n_total,
            "n_excluded": int(len(excluded_r3)),
            "n_remaining": int(len(retained_r3)),
            "counts_by_kind_main": {
                kind: int((metrics["kind"] == kind).sum()) for kind in RELEASE_TYPES
            },
            "counts_by_kind_excluded": excluded_r3_counts,
            "counts_by_kind_remaining": {
                kind: int((retained_r3["kind"] == kind).sum()) for kind in RELEASE_TYPES
            },
            "excluded": [
                {
                    "tag": str(row.tag),
                    "kind": str(row.kind),
                    "release_date": str(row.release_date),
                    "baseline_weekly_bugs": float(row.baseline_weekly_bugs),
                }
                for row in excluded_r3.itertuples(index=False)
            ],
            "group_estimates": group_r3,
            "contrast_estimates": contrast_r3,
            "degenerate_groups": [
                str(row.kind)
                for row in tidy_r3.loc[tidy_r3["row_type"] == "group"].itertuples(index=False)
                if str(row.ci_status) != "estimable"
            ],
        },
        SCENARIO_R4: {
            "scenario": SCENARIO_R4,
            "scenario_label": SCENARIO_LABELS[SCENARIO_R4],
            "rule": "D4 预定义贪心：按 (anchor UTC 升序, tag 升序) 考察，仅与所有已接受窗口无正时长相交才接受；边界相接允许",
            "n_main": n_total,
            "n_selected": int(len(selected_r4)),
            "n_not_selected": int(len(unselected_r4)),
            "counts_by_kind_main": {
                kind: int((metrics["kind"] == kind).sum()) for kind in RELEASE_TYPES
            },
            "counts_by_kind_selected": {
                kind: int((selected_r4["kind"] == kind).sum()) for kind in RELEASE_TYPES
            },
            "counts_by_kind_not_selected": unselected_r4_counts,
            "selected_tags": [str(tag) for tag in selected_r4["tag"].tolist()],
            "not_selected_tags": [str(tag) for tag in unselected_r4["tag"].tolist()],
            "group_estimates": group_r4,
            "contrast_estimates": contrast_r4,
            "degenerate_groups": [
                str(row.kind)
                for row in tidy_r4.loc[tidy_r4["row_type"] == "group"].itertuples(index=False)
                if str(row.ci_status) != "estimable"
            ],
        },
    }

    snapshot_hashes = (
        metrics["input_snapshot_sha256"].dropna().astype(str).unique().tolist()
        if "input_snapshot_sha256" in metrics.columns
        else []
    )
    metadata: dict[str, object] = {
        "table": "rq3_type_robustness_r3_r4_subsets",
        "stage": "D8 R3–R4",
        "status": "preset_robustness_result",
        "exploratory_only": True,
        "inference_status": "exploratory_not_causal",
        "protocol_version": "v1.3",
        "description": (
            "RQ3 D8 R3–R4 子集稳健性：R3 从主分析纳入集合排除主基线周均 <1 的 release；"
            "R4 按 D4 预定义贪心规则取非重叠子集。两情景都保留主口径逐 release 指标，"
            "仅改变参与汇总的 release 集合，再按主式重算三组均值/两两 Δ 均值差与分层 bootstrap CI；"
            "子集结果不替换主口径。"
        ),
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "generator": "python -m scripts.build_rq3_robustness_subsets",
        "scenarios": [SCENARIO_R3, SCENARIO_R4],
        "scenario_order_in_table": [SCENARIO_R3, SCENARIO_R4],
        "functions": {
            "split_low_baseline": "analysis.rq3_type_robustness:split_low_baseline",
            "select_greedy_nonoverlap": "analysis.rq3_type_robustness:select_greedy_nonoverlap",
            "build_tidy_table": "analysis.rq3_type_robustness:build_tidy_table",
            "bootstrap_inference": "analysis.rq3_release_bootstrap:bootstrap_inference",
        },
        "inputs": {
            "release_level_metrics": input_record(
                args.metrics,
                rows=int(len(metrics)),
                snapshot_sha256=snapshot_hashes[0] if len(snapshot_hashes) == 1 else snapshot_hashes,
            ),
            "release_level_metrics_meta": input_record(
                args.metrics_meta,
                included_releases=metrics_meta["summary"].get("included_releases"),
            ),
            "release_diagnostics": input_record(
                args.diagnostics, rows=int(len(diagnostics)), tags=int(diagnostics["tag"].nunique())
            ),
            "release_diagnostics_meta": input_record(
                args.diagnostics_meta, exists=True
            )
            if args.diagnostics_meta.exists()
            else {"path": args.diagnostics_meta.name, "exists": False},
        },
        "source_snapshot": {
            "input_windows_sha256": snapshot_hashes,
            "note": "来自 D6 R1 release 级指标表；子集标记来自 D4 真实窗口诊断表（同一批 release）。",
        },
        "method": {
            "unit": "release；n_releases 为该子集内该类型 release 数，不是周数/issue 数",
            "release_metrics_unchanged": "R3/R4 都不重算主基线与逐 release Pre/Post/Δ，只筛 release 集合",
            "aggregation": "子集内类型内 release 等权算术均值；两两对比 = Δ̄_a − Δ̄_b（主式）",
            "r3_rule": "排除 baseline_weekly_bugs < 1.0（严格小于；=1.0 保留）；不把 R3 子集当主发现",
            "r4_rule": "只采用 D4 预定义的 greedy_nonoverlap=True 子集；不重写贪心顺序/不按类型分别贪心/不按结果替换",
            "r4_overlap_definition": "E_r=[a−8周,a+8周) 半开区间有正时长交集才算重叠；相接不算；overlap_fraction 为与所有重叠对象窗口并集的时长比例",
            "interval": (
                "每个情景新建 PCG64(20261216)、B=10,000；按 kind 分层、类型内有放回抽 n_g 个 "
                "release 的完整三元组；组内与两两差值同一批 draws 取 2.5%/97.5% 百分位"
            ),
            "degenerate": "n_g=0 -> empty_group（NA）；n_g=1 -> 点估计照报但 CI NA（single_release）；涉及 n=1 组的差值 CI 同样 NA",
            "no_p_values": "不计算 p 值、不宣称显著或因果；R3/R4 仅为预设子集敏感性，主口径保留",
        },
        "bootstrap": {
            **bootstrap_provenance(),
            "per_scenario_fresh_generator": True,
            "unit": "release（完整 Pre/Post/Δ 三元组）",
            "stratification": "kind（major / minor / patch），类型内各自有放回抽 n_g 个",
            "group_order": list(RELEASE_TYPES),
            "within_group_order": "release_date（UTC 升序），tag（升序）",
        },
        "overlap_diagnosis": overlap_diag,
        "summary": {
            "rows": int(len(tidy_table)),
            "group_rows": int((tidy_table["row_type"] == "group").sum()),
            "contrast_rows": int((tidy_table["row_type"] == "contrast").sum()),
            "scenarios": scenario_info,
            "main_reference_unchanged": True,
            "main_retained_alongside_subsets": True,
            "subsets_not_primary": True,
        },
        "audits": {
            "r3_excluded_tags_equal_d4_low_baseline": True,
            "r3_retained_all_baseline_ge_1": True,
            "r3_excluded_all_baseline_lt_1": True,
            "r4_selected_tags_equal_d4_greedy_nonoverlap": True,
            "r4_selected_windows_pairwise_disjoint": selected_disjoint,
            "point_estimate_vs_subset_release_mean_tolerance": 1e-12,
            "membership_rows": int(len(members)),
            "membership_rows_per_scenario": {
                scenario: int((members["scenario"] == scenario).sum())
                for scenario in (SCENARIO_R3, SCENARIO_R4)
            },
            "scenario_row_count": {
                scenario: int((tidy_table["scenario"] == scenario).sum())
                for scenario in (SCENARIO_R3, SCENARIO_R4)
            },
            "n_counts_match_members": all(
                info["counts_by_kind_remaining" if scenario == SCENARIO_R3 else "counts_by_kind_selected"]
                == {
                    kind: int(info["group_estimates"][kind]["n_releases"])
                    for kind in RELEASE_TYPES
                }
                for scenario, info in scenario_info.items()
            ),
        },
        "columns": {
            **{column: ROBUSTNESS_COLUMN_DESCRIPTIONS.get(column, "") for column in ROBUSTNESS_COLUMNS},
            "subset_members_columns": {
                "scenario": "R3_baseline_ge_1 / R4_greedy_nonoverlap",
                "tag": "主分析纳入的正式发布标签",
                "release_date": "release anchor（UTC，ISO 8601 Z）",
                "kind": "共享分类器的发布类型",
                "baseline_weekly_bugs": "主口径 baseline_weekly_bugs（未重算）",
                "overlap_count": "D4 诊断：与该窗口有正时长相交的其它主分析 release 数",
                "overlap_fraction": "D4 诊断：与所有重叠对象窗口并集的相交时长 / 16 周",
                "greedy_nonoverlap": "D4 预定义贪心是否接受该 release",
                "low_baseline": "主口径 baseline_weekly_bugs < 1.0",
                "included": "是否属于该情景的汇总子集",
                "exclusion_reason": "未纳入原因（low_baseline_lt_1 / not_selected_by_greedy_nonoverlap）；纳入行为空",
            },
        },
    }
    write_json(metadata, args.meta_output)

    print(
        f"RQ3 D8 R3–R4 子集稳健性（主分析 n={n_total}；重叠 {overlap_diag['n_overlaps_any']}/{n_total}"
        f"={overlap_diag['overlap_any_fraction']:.2%}；低基线 {overlap_diag['n_low_baseline']}）："
    )
    print(
        f"  R3 排除主基线<1：剩余 n={scenario_info[SCENARIO_R3]['n_remaining']} "
        f"{scenario_info[SCENARIO_R3]['counts_by_kind_remaining']}；"
        f"排除 {scenario_info[SCENARIO_R3]['counts_by_kind_excluded']}"
    )
    print(
        f"  R4 贪心非重叠：选中 n={scenario_info[SCENARIO_R4]['n_selected']} "
        f"{scenario_info[SCENARIO_R4]['counts_by_kind_selected']}；"
        f"未选中 {scenario_info[SCENARIO_R4]['counts_by_kind_not_selected']}；选中窗口两两不相交={selected_disjoint}"
    )
    for scenario, info in scenario_info.items():
        print(f"  [{scenario}]")
        for kind in RELEASE_TYPES:
            item = info["group_estimates"][kind]
            ci = (
                f"[{item['delta_ci_low']:+.6f}, {item['delta_ci_high']:+.6f}]"
                if item["ci_status"] == "estimable"
                else f"NA（{item['ci_status']}）"
            )
            print(
                f"    {kind:5s} n={item['n_releases']:2d} Δ={item['delta']:+.6f} 95% CI {ci}"
            )
        for name, item in info["contrast_estimates"].items():
            ci = (
                f"[{item['ci_low']:+.6f}, {item['ci_high']:+.6f}]"
                if item["ci_status"] == "estimable"
                else f"NA（{item['ci_status']}）"
            )
            estimate_text = f"{item['estimate']:+.6f}" if item["estimate"] is not None else "NA"
            print(f"    {name:12s} estimate={estimate_text} 95% CI {ci}")
    print(f"已写入 {args.output}")
    print(f"已写入 {args.members_output}")
    print(f"已写入 {args.meta_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
