"""汇总 RQ3 D8 预设稳健性 R1–R5 到最终长表 ``rq3_type_robustness.csv``。

输入（已入库的 D7 主口径结果 + D8 分轮结果，只读）：
  data/processed/rq3_release_type_summary.csv             主口径三组均值与 95% CI
  data/processed/rq3_type_contrasts.csv                   主口径三个两两 Δ 均值差与 95% CI
  data/processed/rq3_release_level_metrics.csv / _meta.json  主指标（审计 main 参考）
  data/processed/rq3_type_robustness_r1_median.csv        R1 中位数
  data/processed/rq3_type_robustness_r2_baseline.csv      R2-13 / R2-52
  data/processed/rq3_type_robustness_r3_r4_subsets.csv    R3 / R4 子集
  data/processed/rq3_type_robustness_r5_legacy.csv        R5 旧分类

输出（processed，入库）：
  data/processed/rq3_type_robustness.csv
      7 个情景（main + R1–R5，共 42 行 = 7×3 group + 7×3 contrast）的统一长表。
      在固定 34 列后追加两个派生列：
        direction_vs_main：该行主要点估计（group 的 delta / contrast 的 estimate）
          与 main 同键点估计的符号关系（same / opposite / zero / NA；main 为 reference）
        ci_vs_zero：该行 Δ/差值的 95% CI 相对 0 的位置
          （excludes_zero_positive / excludes_zero_negative / includes_zero / not_estimable）
  data/processed/rq3_type_robustness_meta.json
      全部输入哈希、情景清单与实际 n、主口径未替换审计、方向总览、列说明。

重要：主口径（main）只作为参考并列；R1–R5 全部 `is_primary_design=False` 且
`replaces_main=False`。本脚本只汇总与校验，不修改任何主口径输入文件。
"""

from __future__ import annotations

import argparse
import math
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from analysis.release_types import RELEASE_TYPES
from analysis.rq3_release_bootstrap import (
    BOOTSTRAP_SEED,
    CI_EMPTY_GROUP,
    CI_ESTIMABLE,
    CI_LEVEL,
    CI_METHOD,
    CI_SINGLE_RELEASE,
    CONTRAST_COLUMNS,
    CONTRASTS,
    GROUP_CI_COLUMNS,
    N_BOOTSTRAP,
    bootstrap_provenance,
)
from analysis.rq3_release_metrics import summarize_release_types
from analysis.rq3_type_robustness import (
    ROBUSTNESS_COLUMN_DESCRIPTIONS,
    ROBUSTNESS_COLUMNS,
    SCENARIO_CLASSIFICATIONS,
    SCENARIO_ESTIMATORS,
    SCENARIO_LABELS,
    SCENARIO_ORDER,
    SCENARIO_PRESETS,
    build_tidy_table,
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
DEFAULT_MAIN_SUMMARY = PROCESSED / "rq3_release_type_summary.csv"
DEFAULT_MAIN_CONTRASTS = PROCESSED / "rq3_type_contrasts.csv"
DEFAULT_PARTS = {
    "R1": PROCESSED / "rq3_type_robustness_r1_median.csv",
    "R2": PROCESSED / "rq3_type_robustness_r2_baseline.csv",
    "R3_R4": PROCESSED / "rq3_type_robustness_r3_r4_subsets.csv",
    "R5": PROCESSED / "rq3_type_robustness_r5_legacy.csv",
}
DEFAULT_PART_METAS = {
    "R1": PROCESSED / "rq3_type_robustness_r1_median_meta.json",
    "R2": PROCESSED / "rq3_type_robustness_r2_baseline_meta.json",
    "R3_R4": PROCESSED / "rq3_type_robustness_r3_r4_subsets_meta.json",
    "R5": PROCESSED / "rq3_type_robustness_r5_legacy_meta.json",
}
DEFAULT_OUTPUT = PROCESSED / "rq3_type_robustness.csv"
DEFAULT_META_OUTPUT = PROCESSED / "rq3_type_robustness_meta.json"

DERIVED_COLUMNS = ("direction_vs_main", "ci_vs_zero")
FINAL_COLUMNS = (*ROBUSTNESS_COLUMNS, *DERIVED_COLUMNS)


def _expected_status(n: int) -> str:
    if n == 0:
        return CI_EMPTY_GROUP
    if n == 1:
        return CI_SINGLE_RELEASE
    return CI_ESTIMABLE


def _ci_vs_zero(low: float, high: float) -> str:
    if not (math.isfinite(low) and math.isfinite(high)):
        return "not_estimable"
    if low > 0:
        return "excludes_zero_positive"
    if high < 0:
        return "excludes_zero_negative"
    return "includes_zero"


def _sign_text(value: float) -> str:
    if not math.isfinite(value):
        return "NA"
    if value > 0:
        return "positive"
    if value < 0:
        return "negative"
    return "zero"


def _direction_vs_main(point: float, main_point: float) -> str:
    current = _sign_text(point)
    reference = _sign_text(main_point)
    if current == "NA" or reference == "NA":
        return "NA"
    if current == reference:
        return "same"
    if current == "zero":
        return "zero"
    return "opposite"


def validate_final_table(table: pd.DataFrame) -> None:
    """校验 7 个情景齐全、顺序固定、CI 退化规则与主口径标记一致。"""

    if tuple(table.columns) != FINAL_COLUMNS:
        raise ValueError("最终稳健性表列顺序/列名不符合契约")
    if table["scenario"].tolist() != [
        scenario for scenario in SCENARIO_ORDER for _ in range(6)
    ]:
        raise ValueError("最终表必须按 main → R1 → R2-13 → R2-52 → R3 → R4 → R5 各 6 行排列")
    if len(table) != len(SCENARIO_ORDER) * 6:
        raise ValueError(f"最终表应为 {len(SCENARIO_ORDER) * 6} 行，实际 {len(table)}")
    for scenario in SCENARIO_ORDER:
        subset = table.loc[table["scenario"] == scenario]
        groups = subset.loc[subset["row_type"] == "group"]
        contrasts = subset.loc[subset["row_type"] == "contrast"]
        if groups["kind"].tolist() != list(RELEASE_TYPES):
            raise ValueError(f"{scenario} 的 group 行必须为 major → minor → patch")
        if contrasts["contrast"].tolist() != [
            f"{kind_a}-{kind_b}" for kind_a, kind_b in CONTRASTS
        ]:
            raise ValueError(f"{scenario} 的 contrast 行顺序异常")
        if not bool((subset["estimator"] == SCENARIO_ESTIMATORS[scenario]).all()):
            raise ValueError(f"{scenario} 的 estimator 标记与情景定义不一致")
        if not bool((subset["classification"] == SCENARIO_CLASSIFICATIONS[scenario]).all()):
            raise ValueError(f"{scenario} 的 classification 标记与情景定义不一致")
        if not bool((subset["preset"] == SCENARIO_PRESETS[scenario]).all()):
            raise ValueError(f"{scenario} 的 preset 标记与情景定义不一致")
        if not bool((subset["ci_seed"] == BOOTSTRAP_SEED).all()):
            raise ValueError(f"{scenario} 的 ci_seed 不是 {BOOTSTRAP_SEED}")
        if not bool((subset["ci_n_bootstrap"] == N_BOOTSTRAP).all()):
            raise ValueError(f"{scenario} 的 ci_n_bootstrap 不是 {N_BOOTSTRAP}")
        if not bool((subset["ci_level"].astype(float) == CI_LEVEL).all()):
            raise ValueError(f"{scenario} 的 ci_level 不是 {CI_LEVEL}")
        if not bool((subset["ci_method"] == CI_METHOD).all()):
            raise ValueError(f"{scenario} 的 ci_method 不是 {CI_METHOD}")
        if not bool((subset["is_primary_design"] == (scenario == "main")).all()):
            raise ValueError(f"{scenario} 的 is_primary_design 标记错误")
        if bool(subset["replaces_main"].any()):
            raise ValueError(f"{scenario} 标记了 replaces_main=True，违反主口径不替换原则")

        for row in groups.itertuples(index=False):
            n = int(row.n_releases)
            status = str(row.ci_status)
            if status != _expected_status(n):
                raise ValueError(f"{scenario}/{row.kind} ci_status={status!r} 与 n={n} 不匹配")
            low = float(row.delta_ci_low)
            high = float(row.delta_ci_high)
            value = float(row.delta)
            if n == 0:
                if not math.isnan(value):
                    raise ValueError(f"{scenario}/{row.kind} 空组 delta 应为 NA")
            if status == CI_ESTIMABLE:
                if not (math.isfinite(low) and math.isfinite(high) and low <= high):
                    raise ValueError(f"{scenario}/{row.kind} estimable 但 delta CI 非法")
            elif not (math.isnan(low) and math.isnan(high)):
                raise ValueError(f"{scenario}/{row.kind} 退化组 CI 应为 NA")

        for row in contrasts.itertuples(index=False):
            n_a = int(row.n_a)
            n_b = int(row.n_b)
            status = str(row.ci_status)
            if n_a >= 2 and n_b >= 2:
                expected = CI_ESTIMABLE
            elif n_a == 0 or n_b == 0:
                expected = CI_EMPTY_GROUP
            else:
                expected = CI_SINGLE_RELEASE
            if status != expected:
                raise ValueError(f"{scenario}/{row.contrast} ci_status 与 n_a/n_b 不匹配")
            delta_a = float(row.delta_a)
            delta_b = float(row.delta_b)
            estimate = float(row.estimate)
            if n_a >= 1 and n_b >= 1:
                if abs(estimate - (delta_a - delta_b)) > 1e-9:
                    raise ValueError(f"{scenario}/{row.contrast} estimate != delta_a − delta_b")
            elif not math.isnan(estimate):
                raise ValueError(f"{scenario}/{row.contrast} 空组差值应为 NA")
            low = float(row.ci_low)
            high = float(row.ci_high)
            if status == CI_ESTIMABLE:
                if not (math.isfinite(low) and math.isfinite(high) and low <= high):
                    raise ValueError(f"{scenario}/{row.contrast} estimable 但 CI 非法")
            elif not (math.isnan(low) and math.isnan(high)):
                raise ValueError(f"{scenario}/{row.contrast} 退化组 CI 应为 NA")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="汇总 RQ3 D8 预设稳健性 R1–R5 到最终长表")
    parser.add_argument("--metrics", type=Path, default=DEFAULT_METRICS)
    parser.add_argument("--metrics-meta", type=Path, default=DEFAULT_METRICS_META)
    parser.add_argument("--main-summary", type=Path, default=DEFAULT_MAIN_SUMMARY)
    parser.add_argument("--main-contrasts", type=Path, default=DEFAULT_MAIN_CONTRASTS)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--meta-output", type=Path, default=DEFAULT_META_OUTPUT)
    for key, path in DEFAULT_PARTS.items():
        parser.add_argument(f"--{key.lower()}-table", type=Path, default=path)
    for key, path in DEFAULT_PART_METAS.items():
        parser.add_argument(f"--{key.lower()}-meta", type=Path, default=path)
    args = parser.parse_args(argv)

    bootstrap()
    metrics, metrics_meta = load_main_metrics(args.metrics, args.metrics_meta)
    part_paths = {
        "R1": args.r1_table,
        "R2": args.r2_table,
        "R3_R4": args.r3_r4_table,
        "R5": args.r5_table,
    }
    part_meta_paths = {
        "R1": args.r1_meta,
        "R2": args.r2_meta,
        "R3_R4": args.r3_r4_meta,
        "R5": args.r5_meta,
    }
    for label, path in (
        ("D7 R2 主口径汇总表", args.main_summary),
        ("D7 R3 主口径对比表", args.main_contrasts),
    ):
        if not path.exists():
            raise SystemExit(f"缺少{label} {path}，最终稳健性表需要 main 参考并列")
    missing_parts = [str(path) for path in part_paths.values() if not path.exists()]
    if missing_parts:
        raise SystemExit(f"缺少 D8 分轮稳健性结果，不能汇总：{missing_parts}")

    main_summary = pd.read_csv(args.main_summary, encoding="utf-8-sig")
    main_contrasts = pd.read_csv(args.main_contrasts, encoding="utf-8-sig")
    try:
        main_missing_cols = [
            column for column in GROUP_CI_COLUMNS if column not in main_summary.columns
        ] + [column for column in CONTRAST_COLUMNS if column not in main_contrasts.columns]
        if main_missing_cols:
            raise ValueError(f"主口径输入缺少列：{main_missing_cols}")
        main_table = build_tidy_table(main_summary, main_contrasts, scenario="main")

        # 主口径 point 参考必须仍等于 D6 release 级指标重算值（只读审计）。
        recomputed = summarize_release_types(metrics).set_index("kind")
        main_groups = main_table.loc[main_table["row_type"] == "group"].set_index("kind")
        main_reference_diff = 0.0
        for kind in RELEASE_TYPES:
            if int(main_groups.loc[kind, "n_releases"]) != int(recomputed.loc[kind, "n_releases"]):
                raise ValueError(f"main {kind} n_releases 与 D6 主指标不一致")
            for metric in ("pre", "post", "delta"):
                difference = abs(
                    float(main_groups.loc[kind, metric]) - float(recomputed.loc[kind, metric])
                )
                main_reference_diff = max(main_reference_diff, difference)
        if main_reference_diff > 1e-9:
            raise ValueError(
                f"main 主口径点估计与 D6 主指标均值最大差 {main_reference_diff:.3e} 超过 1e-9"
            )

        parts: list[pd.DataFrame] = []
        for key, path in part_paths.items():
            part = pd.read_csv(path, encoding="utf-8-sig")
            if tuple(part.columns) != ROBUSTNESS_COLUMNS:
                raise ValueError(f"{key} 分表列与统一稳健性长表契约不一致")
            parts.append(part)
        table = pd.concat([main_table, *parts], ignore_index=True)
        for column in ("n_releases", "n_a", "n_b"):
            table[column] = pd.to_numeric(table[column], errors="coerce").astype("Int64")
        for column in ("ci_seed", "ci_n_bootstrap"):
            table[column] = table[column].astype(int)
        for column in ("is_primary_design", "replaces_main"):
            table[column] = table[column].astype(str).str.lower().map(
                {"true": True, "false": False}
            )
            if table[column].isna().any():
                raise ValueError(f"{column} 含无法识别的布尔值")
            table[column] = table[column].astype(bool)

        # 派生方向列：按 (row_type, kind/contrast) 对齐 main 同键点估计。
        main_points: dict[tuple[str, str], float] = {}
        for row in main_table.itertuples(index=False):
            if row.row_type == "group":
                main_points[("group", str(row.kind))] = float(row.delta)
            else:
                main_points[("contrast", str(row.contrast))] = float(row.estimate)
        directions: list[str] = []
        ci_positions: list[str] = []
        for row in table.itertuples(index=False):
            if row.row_type == "group":
                key = ("group", str(row.kind))
                point = float(row.delta)
                low, high = float(row.delta_ci_low), float(row.delta_ci_high)
            else:
                key = ("contrast", str(row.contrast))
                point = float(row.estimate)
                low, high = float(row.ci_low), float(row.ci_high)
            directions.append(
                "reference"
                if row.scenario == "main"
                else _direction_vs_main(point, main_points[key])
            )
            ci_positions.append(_ci_vs_zero(low, high))
        table["direction_vs_main"] = directions
        table["ci_vs_zero"] = ci_positions
        validate_final_table(table)
    except ValueError as exc:
        raise SystemExit(f"最终稳健性表汇总或校验失败：{exc}") from exc

    write_csv(table, args.output)

    scenario_details: dict[str, dict[str, object]] = {}
    for scenario in SCENARIO_ORDER:
        subset = table.loc[table["scenario"] == scenario]
        groups = subset.loc[subset["row_type"] == "group"]
        contrasts = subset.loc[subset["row_type"] == "contrast"]
        counts = {str(row.kind): int(row.n_releases) for row in groups.itertuples(index=False)}
        total = int(sum(counts.values()))
        scenario_details[scenario] = {
            "scenario": scenario,
            "preset": SCENARIO_PRESETS[scenario],
            "scenario_label": SCENARIO_LABELS[scenario],
            "estimator": SCENARIO_ESTIMATORS[scenario],
            "classification": SCENARIO_CLASSIFICATIONS[scenario],
            "is_primary_design": scenario == "main",
            "replaces_main": False,
            "rows": int(len(subset)),
            "total_n_releases": total,
            "n_change_vs_main": total - int(main_groups["n_releases"].sum()),
            "counts_by_kind": counts,
            "degenerate_group_ci": [
                str(row.kind)
                for row in groups.itertuples(index=False)
                if str(row.ci_status) != CI_ESTIMABLE
            ],
            "degenerate_contrast_ci": [
                str(row.contrast)
                for row in contrasts.itertuples(index=False)
                if str(row.ci_status) != CI_ESTIMABLE
            ],
        }

    contrasts_overview: dict[str, dict[str, object]] = {}
    for kind_a, kind_b in CONTRASTS:
        name = f"{kind_a}-{kind_b}"
        rows = table.loc[(table["row_type"] == "contrast") & (table["contrast"] == name)]
        contrasts_overview[name] = {
            str(row.scenario): {
                "estimate": finite_or_none(row.estimate),
                "ci_low": finite_or_none(row.ci_low),
                "ci_high": finite_or_none(row.ci_high),
                "ci_status": str(row.ci_status),
                "ci_vs_zero": str(row.ci_vs_zero),
                "direction_vs_main": str(row.direction_vs_main),
                "n_a": int(row.n_a),
                "n_b": int(row.n_b),
                "estimator": str(row.estimator),
                "classification": str(row.classification),
            }
            for row in rows.itertuples(index=False)
        }

    group_delta_overview: dict[str, dict[str, object]] = {}
    for kind in RELEASE_TYPES:
        rows = table.loc[(table["row_type"] == "group") & (table["kind"] == kind)]
        group_delta_overview[kind] = {
            str(row.scenario): {
                "n_releases": int(row.n_releases),
                "delta": finite_or_none(row.delta),
                "delta_ci_low": finite_or_none(row.delta_ci_low),
                "delta_ci_high": finite_or_none(row.delta_ci_high),
                "ci_status": str(row.ci_status),
                "ci_vs_zero": str(row.ci_vs_zero),
                "direction_vs_main": str(row.direction_vs_main),
                "estimator": str(row.estimator),
            }
            for row in rows.itertuples(index=False)
        }

    inputs: dict[str, object] = {
        "release_level_metrics": input_record(
            args.metrics,
            rows=int(len(metrics)),
            included_releases=metrics_meta["summary"].get("included_releases"),
        ),
        "release_level_metrics_meta": input_record(args.metrics_meta),
        "main_summary": input_record(args.main_summary, rows=int(len(main_summary))),
        "main_contrasts": input_record(args.main_contrasts, rows=int(len(main_contrasts))),
    }
    for key, path in part_paths.items():
        part_rows = int((table["scenario"].isin(
            {
                "R1": ["R1_median"],
                "R2": ["R2_baseline_13", "R2_baseline_52"],
                "R3_R4": ["R3_baseline_ge_1", "R4_greedy_nonoverlap"],
                "R5": ["R5_legacy_kind"],
            }[key]
        )).sum())
        inputs[f"part_{key}"] = input_record(path, rows=part_rows)
        if part_meta_paths[key].exists():
            inputs[f"part_{key}_meta"] = input_record(part_meta_paths[key])
        else:
            inputs[f"part_{key}_meta"] = {"path": str(part_meta_paths[key]), "exists": False}

    snapshot_hashes = (
        metrics["input_snapshot_sha256"].dropna().astype(str).unique().tolist()
        if "input_snapshot_sha256" in metrics.columns
        else []
    )
    final_row_counts = table.groupby(["scenario", "row_type"], sort=False).size().to_dict()
    metadata: dict[str, object] = {
        "table": "rq3_type_robustness",
        "stage": "D8 R4",
        "status": "preset_robustness_summary",
        "exploratory_only": True,
        "inference_status": "exploratory_not_causal",
        "protocol_version": "v1.3",
        "description": (
            "RQ3 D8 预设稳健性汇总长表：main 参考 + R1 中位数、R2 基线 13/52 周、"
            "R3 排除低基线、R4 贪心非重叠子集、R5 旧 release_kind 替代分类，全部预先"
            "固定并如实报告。每情景 3 个 group 行（各组 n、Pre/Post/Δ 与 95% CI）和 "
            "3 个 contrast 行（两两 Δ 差值/ R1 为 Δ 中位数差与 95% CI）。主口径始终保留、"
            "未被替换；全部为探索性描述，不计算 p 值、不作因果或确认性显著表述。"
        ),
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "generator": "python -m scripts.build_rq3_type_robustness",
        "primary_design": {
            "scenario": "main",
            "estimator": "mean",
            "classification": "shared",
            "sample": "主分析纳入集合 M（44 个 release，主基线 -26…-9 共 18 桶）",
            "unchanged_in_d8": True,
            "replaced_by_any_scenario": False,
            "note": "R1–R5 全部 is_primary_design=False 且 replaces_main=False；主口径只作并列参考。",
        },
        "scenarios": list(SCENARIO_ORDER),
        "presets_covered": ["main", "R1", "R2", "R3", "R4", "R5"],
        "scenario_details": scenario_details,
        "functions": {
            "build_tidy_table": "analysis.rq3_type_robustness:build_tidy_table",
            "main_reference": "analysis.rq3_release_bootstrap:bootstrap_inference（D7 产物）",
            "parts": {
                "R1": "scripts.build_rq3_robustness_median",
                "R2": "scripts.build_rq3_robustness_baseline",
                "R3_R4": "scripts.build_rq3_robustness_subsets",
                "R5": "scripts.build_rq3_robustness_legacy",
            },
        },
        "inputs": inputs,
        "source_snapshot": {
            "input_windows_sha256": snapshot_hashes,
            "note": "与 D3/D6/D7 同一冻结输入；R2 额外读取 issues.csv 点算替代基线（哈希见分轮 meta）。",
        },
        "method": {
            "primary_family": "main 的三个两两 Δ 均值差（major−minor、major−patch、minor−patch）是唯一主对比族",
            "r1_alternative_estimator": "R1 的 group 为样本中位数、contrast 为 Δ 中位数差（替代估计量/替代对比量，不称主对比）",
            "r2_sensitivity": "R2-13 / R2-52 按 P3 可执行解释重算替代基线与指标；实际 n 与排除见 rq3_type_robustness_r2_baseline_meta.json",
            "r3_sensitivity": "R3 严格排除主基线周均 <1（=1 保留），不重算逐 release 指标",
            "r4_sensitivity": "R4 为主分析集合上的预定义贪心非重叠子集；不能称非重叠即独立",
            "r5_sensitivity": "R5 仅在 M 上把 kind 替换为冻结旧 release_kind；样本与 Pre/Post/Δ 不变",
            "interval": (
                "每个情景独立重新初始化 PCG64(20261216)、B=10,000、百分位 95% CI "
                "(numpy.quantile linear)；按 kind 分层、类型内有放回抽 n_g 个 release 的完整三元组；"
                "组内与两两差值用同一批 draws"
            ),
            "degenerate": "n_g=0 -> empty_group（NA）；n_g=1 -> 点估计照报但 CI NA（single_release），不报假窄区间",
            "no_p_values": "不计算 p 值、不宣称显著或因果；不按结果选择性报告，不替换主口径",
        },
        "bootstrap": {
            **bootstrap_provenance(),
            "per_scenario_fresh_generator": True,
            "unit": "release（完整 Pre/Post/Δ 三元组）",
            "stratification": "kind（共享或 R5 的旧 kind），类型内各自有放回抽 n_g 个",
            "group_order": list(RELEASE_TYPES),
            "within_group_order": "release_date（UTC 升序），tag（升序）",
        },
        "summary": {
            "rows": int(len(table)),
            "group_rows": int((table["row_type"] == "group").sum()),
            "contrast_rows": int((table["row_type"] == "contrast").sum()),
            "scenario_count": int(table["scenario"].nunique()),
            "scenario_details": scenario_details,
            "contrasts_overview": contrasts_overview,
            "group_delta_overview": group_delta_overview,
            "main_retained_and_unchanged": True,
            "all_presets_reported": True,
        },
        "audits": {
            "row_count": int(len(table)),
            "expected_row_count": len(SCENARIO_ORDER) * 6,
            "scenario_order": list(SCENARIO_ORDER),
            "all_presets_present": sorted(table["preset"].unique().tolist())
            == sorted(["main", "R1", "R2", "R3", "R4", "R5"]),
            "main_point_vs_d6_recomputed_max_abs_diff": main_reference_diff,
            "main_point_tolerance": 1e-9,
            "only_main_is_primary_design": bool(
                table.loc[table["is_primary_design"], "scenario"].unique().tolist() == ["main"]
            ),
            "no_scenario_replaces_main": not bool(table["replaces_main"].any()),
            "ci_seed_all_20261216": bool((table["ci_seed"] == BOOTSTRAP_SEED).all()),
            "ci_n_bootstrap_all_10000": bool((table["ci_n_bootstrap"] == N_BOOTSTRAP).all()),
            "ci_level_all_0.95": bool((table["ci_level"].astype(float) == CI_LEVEL).all()),
            "ci_method_all_percentile": bool((table["ci_method"] == CI_METHOD).all()),
            "direction_vs_main_values": {
                str(key): int(value)
                for key, value in table["direction_vs_main"].value_counts().items()
            },
            "ci_vs_zero_values": {
                str(key): int(value)
                for key, value in table["ci_vs_zero"].value_counts().items()
            },
            "row_counts_by_scenario_type": {
                f"{scenario}/{row_type}": int(count)
                for (scenario, row_type), count in final_row_counts.items()
            },
            "contrast_point_direction_changes_vs_main": [
                {
                    "scenario": scenario,
                    "contrast": name,
                    "direction_vs_main": item["direction_vs_main"],
                }
                for name, by_scenario in contrasts_overview.items()
                for scenario, item in by_scenario.items()
                if scenario != "main" and item["direction_vs_main"] == "opposite"
            ],
        },
        "columns": {
            **{column: ROBUSTNESS_COLUMN_DESCRIPTIONS.get(column, "") for column in ROBUSTNESS_COLUMNS},
            "direction_vs_main": (
                "派生列：group 行按 delta、contrast 行按 estimate 与 main 同键点估计的符号比较："
                "same（同号）/ opposite（反号）/ zero（本情景为 0）/ NA（不可算或 main 为 0 而本情景非 0）/ "
                "reference（main 自身）。只描述点估计符号，不判断 CI 或显著性。"
            ),
            "ci_vs_zero": (
                "派生列：group 行用 delta 的 95% CI，contrast 行用差值的 95% CI；"
                "excludes_zero_positive（低端>0）、excludes_zero_negative（高端<0）、"
                "includes_zero（跨 0 或端点含 0）、not_estimable（CI 为 NA）。"
                "仅描述区间位置，不等同于确认性显著或因果关系。"
            ),
        },
    }
    write_json(metadata, args.meta_output)

    print(f"RQ3 D8 预设稳健性汇总：{len(table)} 行 = {len(SCENARIO_ORDER)} 情景 × (3 group + 3 contrast)")
    for scenario in SCENARIO_ORDER:
        info = scenario_details[scenario]
        print(
            f"  {scenario:22s} estimator={info['estimator']:6s} classification={info['classification']:6s} "
            f"n_total={info['total_n_releases']:2d} counts={info['counts_by_kind']}"
            + (f" degenerate={info['degenerate_group_ci']}" if info["degenerate_group_ci"] else "")
        )
    print("三个主对比在各情景的点估计方向与 CI 相对 0：")
    for name, by_scenario in contrasts_overview.items():
        cells = []
        for scenario in SCENARIO_ORDER:
            item = by_scenario[scenario]
            if item["ci_status"] == "estimable":
                cells.append(
                    f"{scenario}:{item['estimate']:+.3f}[{item['ci_low']:+.3f},{item['ci_high']:+.3f}]"
                )
            else:
                cells.append(f"{scenario}:{item['estimate']:+.3f}(CI NA/{item['ci_status']})")
        print(f"  {name}: " + " | ".join(cells))
    print(
        f"主口径未替换：唯一 is_primary_design=True 为 main；replaces_main 全 False；"
        f"主口径点估计对 D6 重算最大差 {main_reference_diff:.3e}"
    )
    print(f"已写入 {args.output}")
    print(f"已写入 {args.meta_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
