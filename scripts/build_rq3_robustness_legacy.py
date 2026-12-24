"""生成 RQ3 D8 R5 旧分类敏感性（协议 v1.3 §6 R5）。

输入（D6 R1 主指标，只读）：
  data/processed/rq3_release_level_metrics.csv / _meta.json

输出（processed，入库）：
  data/processed/rq3_type_robustness_r5_legacy.csv
      统一稳健性长表：R5_legacy_kind 的 3 group + 3 contrast 行。
  data/processed/rq3_type_robustness_r5_reclassified.csv
      被旧 release_kind 改判的全部 tag（新→旧类型）及其未变的主指标。
  data/processed/rq3_type_robustness_r5_legacy_meta.json
      输入哈希、改判清单/流转矩阵、新旧各组 n、均值与 CI、审计与 bootstrap 口径。

口径：
  * 只在主分析已纳入集合 M（44 release）上，把 ``kind`` 替换为冻结旧实现
    ``analysis.release_types.legacy_release_kind``（两段式 x.y (y>0) 旧判 patch，
    共享分类判 minor）；逐 release 的周计数、主基线、ratio、Pre/Post/Δ 完全不变。
  * 按旧 kind 重新做类型内均值、各组 n、两两 Δ 均值差与 bootstrap 区间；
    每个情景重新初始化 seed=20261216、B=10,000；退化按 §5.3。
  * 旧分类只作替代分类敏感性，不写回主指标、不改 analysis/02、不替换主口径。
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from analysis.release_types import RELEASE_TYPES
from analysis.rq3_release_bootstrap import bootstrap_inference, bootstrap_provenance
from analysis.rq3_type_robustness import (
    RECLASSIFICATION_COLUMNS,
    ROBUSTNESS_COLUMN_DESCRIPTIONS,
    ROBUSTNESS_COLUMNS,
    SCENARIO_LABELS,
    apply_legacy_release_kind,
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
DEFAULT_OUTPUT = PROCESSED / "rq3_type_robustness_r5_legacy.csv"
DEFAULT_RECLASS_OUTPUT = PROCESSED / "rq3_type_robustness_r5_reclassified.csv"
DEFAULT_META_OUTPUT = PROCESSED / "rq3_type_robustness_r5_legacy_meta.json"

SCENARIO = "R5_legacy_kind"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成 RQ3 D8 R5 旧 release_kind 替代分类敏感性")
    parser.add_argument("--metrics", type=Path, default=DEFAULT_METRICS)
    parser.add_argument("--metrics-meta", type=Path, default=DEFAULT_METRICS_META)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--reclassified-output", type=Path, default=DEFAULT_RECLASS_OUTPUT)
    parser.add_argument("--meta-output", type=Path, default=DEFAULT_META_OUTPUT)
    args = parser.parse_args(argv)

    bootstrap()
    metrics, metrics_meta = load_main_metrics(args.metrics, args.metrics_meta)
    try:
        legacy_metrics, reclass = apply_legacy_release_kind(metrics)
        if legacy_metrics["tag"].tolist() != metrics["tag"].tolist():
            raise ValueError("R5 改变了 release 顺序或样本集合")
        for column in legacy_metrics.columns:
            if column == "kind":
                continue
            if not legacy_metrics[column].equals(metrics[column]):
                raise ValueError(f"R5 不应修改 kind 之外的列：{column}")
        changed_tags = set(
            legacy_metrics.loc[legacy_metrics["kind"] != metrics["kind"], "tag"].astype(str)
        )
        if changed_tags != set(reclass["tag"].astype(str)):
            raise ValueError("R5 改判清单与 kind 实际变化不一致")

        group_summary, contrasts = bootstrap_inference(legacy_metrics)
        tidy = build_tidy_table(group_summary, contrasts, scenario=SCENARIO)

        groups = tidy.loc[tidy["row_type"] == "group"].set_index("kind")
        for kind in RELEASE_TYPES:
            members = legacy_metrics.loc[legacy_metrics["kind"] == kind]
            n_tidy = int(groups.loc[kind, "n_releases"])
            if n_tidy != len(members):
                raise ValueError(f"R5 {kind} n_releases 与实际旧分类成员数不一致")
            if len(members) == 0:
                continue
            for metric in ("pre", "post", "delta"):
                expected = float(members[metric].astype(float).mean())
                actual = float(groups.loc[kind, metric])
                if abs(expected - actual) > 1e-12:
                    raise ValueError(f"R5 {kind} {metric} 点估计与旧分类 release 均值不一致")
    except ValueError as exc:
        raise SystemExit(f"R5 旧分类敏感性计算或审计失败：{exc}") from exc

    # 改判 tag 清单：附带未变的主指标，方便核对“只换 kind”。
    if reclass.empty:
        reclass_out = pd.DataFrame(columns=[*RECLASSIFICATION_COLUMNS, "release_date", "baseline_weekly_bugs", "pre", "post", "delta"])
    else:
        reclass_out = reclass.merge(
            metrics.loc[
                :,
                ["tag", "release_date", "baseline_weekly_bugs", "pre", "post", "delta"],
            ],
            on="tag",
            how="left",
            validate="one_to_one",
        )
        reclass_out = reclass_out.loc[
            :,
            [
                "tag",
                "kind_shared",
                "kind_legacy",
                "release_date",
                "baseline_weekly_bugs",
                "pre",
                "post",
                "delta",
            ],
        ].sort_values("tag", kind="mergesort").reset_index(drop=True)

    write_csv(tidy, args.output)
    write_csv(reclass_out, args.reclassified_output)

    shared_counts = {kind: int((metrics["kind"] == kind).sum()) for kind in RELEASE_TYPES}
    legacy_counts = {
        kind: int((legacy_metrics["kind"] == kind).sum()) for kind in RELEASE_TYPES
    }
    transitions = []
    for shared_kind in RELEASE_TYPES:
        for legacy_kind in RELEASE_TYPES:
            count = int(
                (
                    (metrics["kind"] == shared_kind)
                    & (legacy_metrics["kind"] == legacy_kind)
                ).sum()
            )
            if count:
                transitions.append(
                    {
                        "kind_shared": shared_kind,
                        "kind_legacy": legacy_kind,
                        "n": count,
                    }
                )
    reclassified_records = [
        {
            "tag": str(row.tag),
            "kind_shared": str(row.kind_shared),
            "kind_legacy": str(row.kind_legacy),
        }
        for row in reclass.itertuples(index=False)
    ]
    group_estimates = {}
    for row in tidy.loc[tidy["row_type"] == "group"].itertuples(index=False):
        group_estimates[str(row.kind)] = {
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
    contrast_estimates = {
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

    snapshot_hashes = (
        metrics["input_snapshot_sha256"].dropna().astype(str).unique().tolist()
        if "input_snapshot_sha256" in metrics.columns
        else []
    )
    unchanged_gap = float(
        (legacy_metrics["delta"].astype(float) - metrics["delta"].astype(float))
        .abs()
        .max()
    )
    metadata: dict[str, object] = {
        "table": "rq3_type_robustness_r5_legacy",
        "stage": "D8 R4（R5）",
        "status": "preset_robustness_result",
        "exploratory_only": True,
        "inference_status": "exploratory_not_causal",
        "protocol_version": "v1.3",
        "description": (
            "RQ3 D8 R5 旧 release_kind 替代分类敏感性：在主分析纳入集合 M 上仅将 kind "
            "替换为冻结旧实现 legacy_release_kind（main@be5215a 的 release_kind），逐 "
            "release 的周计数、主基线、ratio、Pre/Post/Δ 完全不变；按旧分类重做三组均值、"
            "n、两两 Δ 均值差与分层 bootstrap CI，并列出全部改判 tag。"
        ),
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "generator": "python -m scripts.build_rq3_robustness_legacy",
        "scenario": SCENARIO,
        "scenario_label": SCENARIO_LABELS[SCENARIO],
        "scenario_order_in_table": [SCENARIO],
        "functions": {
            "legacy_release_kind": "analysis.release_types:legacy_release_kind",
            "apply_legacy_release_kind": "analysis.rq3_type_robustness:apply_legacy_release_kind",
            "build_tidy_table": "analysis.rq3_type_robustness:build_tidy_table",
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
        },
        "source_snapshot": {
            "input_windows_sha256": snapshot_hashes,
            "note": "来自 D6 R1 release 级指标表；R5 不改周计数/基线/ratio，只替换 kind。",
        },
        "method": {
            "unit": "release；n_releases 是旧分类下该类型 release 数，不是周数或 issue 数",
            "legacy_rule": (
                "冻结旧实现（main@be5215a 的 analysis/02_release_event_study.py::release_kind）："
                "三段式 x.0.0 -> major；两段式 x.0 -> major；其余 x.y.0 (y>0) -> minor；"
                "其余落 patch。因此两段式 x.y (y>0) 旧判 patch，共享分类判 minor。"
            ),
            "what_changes": "仅 kind 列（改用 legacy_release_kind）；周计数、主基线、ratio、Pre/Post/Δ、样本 M 不变",
            "what_does_not_change": "不写回 rq3_release_level_metrics.csv；不修改 analysis/02 或 P2 输出；不替换主口径",
            "aggregation": "旧分类下类型内 release 等权算术均值；两两对比 = Δ̄_a − Δ̄_b（主式）",
            "interval": (
                "每情景新建 PCG64(20261216)、B=10,000；按旧 kind 分层、类型内有放回抽 n_g 个 "
                "release 的完整 Pre/Post/Δ 三元组；组内与两两差值同一批 draws 的 2.5%/97.5% 百分位"
            ),
            "degenerate": "n_g=0 -> empty_group（NA）；n_g=1 -> 点估计照报但 CI NA（single_release）",
            "no_p_values": "不计算 p 值、不宣称显著或因果；R5 只作分类敏感性，主口径与共享分类保留",
        },
        "bootstrap": {
            **bootstrap_provenance(),
            "per_scenario_fresh_generator": True,
            "unit": "release（完整 Pre/Post/Δ 三元组）",
            "stratification": "legacy kind（major / minor / patch），类型内各自有放回抽 n_g 个",
            "group_order": list(RELEASE_TYPES),
            "within_group_order": "release_date（UTC 升序），tag（升序）",
        },
        "classification_sensitivity": {
            "shared_rule": "analysis.release_types.classify_release",
            "legacy_rule": "analysis.release_types.legacy_release_kind（冻结 main@be5215a）",
            "counts_by_kind_shared": shared_counts,
            "counts_by_kind_legacy": legacy_counts,
            "n_reclassified": int(len(reclass)),
            "reclassified": reclassified_records,
            "transition_matrix_shared_to_legacy": transitions,
            "n_reclassified_minor_to_patch": int(
                (
                    (metrics["kind"] == "minor")
                    & (legacy_metrics["kind"] == "patch")
                ).sum()
            ),
        },
        "summary": {
            "rows": int(len(tidy)),
            "group_rows": int((tidy["row_type"] == "group").sum()),
            "contrast_rows": int((tidy["row_type"] == "contrast").sum()),
            "rows_in_reclassified_table": int(len(reclass_out)),
            "counts_by_kind_shared": shared_counts,
            "counts_by_kind_legacy": legacy_counts,
            "n_main_total": int(len(metrics)),
            "n_legacy_total": int(len(legacy_metrics)),
            "sample_unchanged": True,
            "group_estimates": group_estimates,
            "contrast_estimates": contrast_estimates,
            "main_reference_unchanged": True,
            "main_retained_alongside_r5": True,
            "r5_not_primary": True,
        },
        "audits": {
            "only_kind_column_changed": True,
            "sample_tag_order_unchanged": True,
            "max_abs_delta_change": unchanged_gap,
            "reclassified_tags_equal_kind_changes": True,
            "point_estimate_vs_legacy_release_mean_tolerance": 1e-12,
            "counts_sum_to_main_total": {
                "shared": sum(shared_counts.values()),
                "legacy": sum(legacy_counts.values()),
            },
            "scenario_row_count": int(len(tidy)),
        },
        "columns": {
            **{column: ROBUSTNESS_COLUMN_DESCRIPTIONS.get(column, "") for column in ROBUSTNESS_COLUMNS},
            "r5_reclassified_columns": {
                "tag": "被改判的正式发布标签",
                "kind_shared": "共享 classify_release 的分类（主口径）",
                "kind_legacy": "冻结旧 release_kind 的分类（R5 替代口径）",
                "release_date / baseline_weekly_bugs / pre / post / delta": "原样保留的主指标，便于核对只换 kind 未改数值",
            },
        },
    }
    write_json(metadata, args.meta_output)

    print(
        f"RQ3 D8 R5 旧 release_kind 敏感性：样本仍 {len(legacy_metrics)} 个（未增删）；"
        f"共享分类 n={shared_counts} → 旧分类 n={legacy_counts}"
    )
    print(
        "改判 tag（共享→旧）："
        + ("、".join(f"{item['tag']}（{item['kind_shared']}→{item['kind_legacy']}）" for item in reclassified_records) or "无")
    )
    for kind in RELEASE_TYPES:
        item = group_estimates[kind]
        ci = (
            f"[{item['delta_ci_low']:+.6f}, {item['delta_ci_high']:+.6f}]"
            if item["ci_status"] == "estimable"
            else f"NA（{item['ci_status']}）"
        )
        print(f"  {kind:5s} n={item['n_releases']:2d} Δ={item['delta']:+.6f} 95% CI {ci}")
    for name, item in contrast_estimates.items():
        ci = (
            f"[{item['ci_low']:+.6f}, {item['ci_high']:+.6f}]"
            if item["ci_status"] == "estimable"
            else f"NA（{item['ci_status']}）"
        )
        estimate_text = f"{item['estimate']:+.6f}" if item["estimate"] is not None else "NA"
        print(f"  {name:12s} estimate={estimate_text} 95% CI {ci}")
    print(f"已写入 {args.output}")
    print(f"已写入 {args.reclassified_output}")
    print(f"已写入 {args.meta_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
