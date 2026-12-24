"""生成 RQ3 D8 R1 中位数稳健性检验表（协议 v1.3 §6 R1）。

输入（D6 R1 真实产物，只读）：
  data/processed/rq3_release_level_metrics.csv        release 级 Pre/Post/Δ（44 行）
  data/processed/rq3_release_level_metrics_meta.json  主指标元数据与样本计数
  data/processed/rq3_release_type_summary.csv         D7 R2 主口径均值汇总（仅作并列/未替换审计）

输出（processed，入库）：
  data/processed/rq3_type_robustness_r1_median.csv
      统一稳健性长表：3 个 group 行（三组中位数 Pre/Post/Δ 与 95% CI）+ 3 个
      contrast 行（两两 Δ 中位数差与 95% CI 的替代对比量），共 6 行。
  data/processed/rq3_type_robustness_r1_median_meta.json
      输入哈希、估计量/重采样口径、均值与中位数并列对照、审计残差。

口径（D8 R1）：
  * 逐 release 的 Pre/Post/Δ 不变，只把类型内汇总从等权算术均值改为样本中位数；
  * 中位数点估计取原始完整样本，不用 bootstrap 分布的中位数替代；
  * 每次重采样按 kind 分层、类型内有放回抽 n_g 个 release 的完整三元组，
    随后重新计算中位数及两两 Δ 中位数差；每个情景重新初始化 seed=20261216、B=10,000；
  * n=0 无定义（NA/empty_group）；n=1 点估计照报但 CI 为 NA（single_release）；
  * 均值主口径同时保留、不替换；R1 的差值只称替代对比量，不称主对比。
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from analysis.release_types import RELEASE_TYPES
from analysis.rq3_release_bootstrap import (
    BOOTSTRAP_SEED,
    N_BOOTSTRAP,
    bootstrap_provenance,
)
from analysis.rq3_release_metrics import summarize_release_types
from analysis.rq3_type_robustness import (
    ROBUSTNESS_COLUMN_DESCRIPTIONS,
    ROBUSTNESS_COLUMNS,
    SCENARIO_LABELS,
    SCENARIO_ORDER,
    build_tidy_table,
    median_inference,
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
DEFAULT_OUTPUT = PROCESSED / "rq3_type_robustness_r1_median.csv"
DEFAULT_META_OUTPUT = PROCESSED / "rq3_type_robustness_r1_median_meta.json"

SCENARIO = "R1_median"


def build_r1_table(
    metrics: pd.DataFrame,
    *,
    n_bootstrap: int = N_BOOTSTRAP,
    seed: int = BOOTSTRAP_SEED,
) -> pd.DataFrame:
    """从 release 级主指标生成 R1 中位数稳健性长表（仅 R1_median 情景，6 行）。"""

    group_summary, contrasts = median_inference(
        metrics, n_bootstrap=n_bootstrap, seed=seed
    )
    return build_tidy_table(
        group_summary,
        contrasts,
        scenario=SCENARIO,
        seed=seed,
        n_bootstrap=n_bootstrap,
    )


def audit_mean_reference(metrics: pd.DataFrame, main_summary: pd.DataFrame) -> float:
    """核对 D7 R2 均值主口径表未被改动：点估计应等于主指标的组内算术均值。"""

    required = ("kind", "n_releases", "pre", "post", "delta")
    missing = [column for column in required if column not in main_summary.columns]
    if missing:
        raise ValueError(f"D7 R2 主口径汇总表缺少列：{missing}")
    computed = summarize_release_types(metrics).set_index("kind")
    stored = main_summary.set_index("kind")
    if list(stored.index.astype(str)) != list(RELEASE_TYPES):
        raise ValueError("D7 R2 主口径汇总表 kind 必须为 major → minor → patch")
    max_difference = 0.0
    for kind in RELEASE_TYPES:
        if int(stored.loc[kind, "n_releases"]) != int(computed.loc[kind, "n_releases"]):
            raise ValueError(f"{kind} 主口径汇总表 n_releases 与 release 级指标不一致")
        for metric in ("pre", "post", "delta"):
            difference = abs(float(stored.loc[kind, metric]) - float(computed.loc[kind, metric]))
            if difference > 1e-9:
                raise ValueError(
                    f"{kind} 主口径均值 {metric} 与 release 级指标重算不一致（差 {difference:.3e}）"
                )
            max_difference = max(max_difference, difference)
    return max_difference


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成 RQ3 D8 R1 中位数稳健性检验表")
    parser.add_argument("--metrics", type=Path, default=DEFAULT_METRICS)
    parser.add_argument("--metrics-meta", type=Path, default=DEFAULT_METRICS_META)
    parser.add_argument("--main-summary", type=Path, default=DEFAULT_MAIN_SUMMARY)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--meta-output", type=Path, default=DEFAULT_META_OUTPUT)
    args = parser.parse_args(argv)

    bootstrap()
    metrics, metrics_meta = load_main_metrics(args.metrics, args.metrics_meta)
    if not args.main_summary.exists():
        raise SystemExit(f"缺少 D7 R2 主口径汇总表 {args.main_summary}，无法核对均值主口径仍保留")
    main_summary = pd.read_csv(args.main_summary, encoding="utf-8-sig")

    try:
        mean_reference_diff = audit_mean_reference(metrics, main_summary)
        table = build_r1_table(metrics)
    except ValueError as exc:
        raise SystemExit(f"R1 中位数稳健性计算或审计失败：{exc}") from exc

    # 独立复算中位数点估计，确认没有拿 bootstrap 分布统计量替换原始样本点估计。
    recomputed = summarize_release_types(metrics).set_index("kind")
    median_groups = table.loc[table["row_type"] == "group"].set_index("kind")
    max_median_difference = 0.0
    for kind in RELEASE_TYPES:
        members = metrics.loc[metrics["kind"] == kind, ["pre", "post", "delta"]].astype(float)
        for metric in ("pre", "post", "delta"):
            expected = float(np.median(members[metric].to_numpy(dtype=np.float64)))
            actual = float(median_groups.loc[kind, metric])
            max_median_difference = max(max_median_difference, abs(actual - expected))
    if max_median_difference > 1e-12:
        raise SystemExit(f"R1 中位数点估计与 numpy.median 重算不一致：{max_median_difference:.3e}")

    write_csv(table, args.output)

    comparison: dict[str, dict[str, object]] = {}
    for kind in RELEASE_TYPES:
        comparison[kind] = {
            "n_releases": int(median_groups.loc[kind, "n_releases"]),
            "mean_reference": {
                metric: finite_or_none(recomputed.loc[kind, metric])
                for metric in ("pre", "post", "delta")
            },
            "median": {
                metric: finite_or_none(median_groups.loc[kind, metric])
                for metric in ("pre", "post", "delta")
            },
            "median_minus_mean": {
                metric: finite_or_none(
                    float(median_groups.loc[kind, metric])
                    - float(recomputed.loc[kind, metric])
                )
                for metric in ("pre", "post", "delta")
            },
            "median_ci": {
                metric: {
                    "low": finite_or_none(median_groups.loc[kind, f"{metric}_ci_low"]),
                    "high": finite_or_none(median_groups.loc[kind, f"{metric}_ci_high"]),
                }
                for metric in ("pre", "post", "delta")
            },
        }

    contrast_rows: dict[str, dict[str, object]] = {}
    for row in table.loc[table["row_type"] == "contrast"].itertuples(index=False):
        contrast_rows[str(row.contrast)] = {
            "estimate": finite_or_none(row.estimate),
            "ci_low": finite_or_none(row.ci_low),
            "ci_high": finite_or_none(row.ci_high),
            "ci_status": str(row.ci_status),
            "n_a": int(row.n_a),
            "n_b": int(row.n_b),
            "note": "R1 替代对比量：两组 Δ 中位数之差；不是主口径的 Δ 均值差",
        }

    snapshot_hashes = (
        metrics["input_snapshot_sha256"].dropna().astype(str).unique().tolist()
        if "input_snapshot_sha256" in metrics.columns
        else []
    )
    metadata: dict[str, object] = {
        "table": "rq3_type_robustness_r1_median",
        "stage": "D8 R1",
        "status": "preset_robustness_result",
        "exploratory_only": True,
        "inference_status": "exploratory_not_causal",
        "protocol_version": "v1.3",
        "description": (
            "RQ3 D8 R1 中位数替代均值（协议 §6 R1）：逐 release 的 Pre/Post/Δ 不变，"
            "只把类型内汇总改为样本中位数；区间仍按 kind 分层的 release 级有放回 "
            "bootstrap，每次重新计算中位数；两两差值为 Δ 中位数差（替代对比量，非主对比）。"
            "主口径均值保留，未被替换。"
        ),
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "generator": "python -m scripts.build_rq3_robustness_median",
        "scenario": SCENARIO,
        "scenario_label": SCENARIO_LABELS[SCENARIO],
        "estimator": "median",
        "classification": "shared",
        "functions": {
            "median_inference": "analysis.rq3_type_robustness:median_inference",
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
            "main_mean_summary": input_record(
                args.main_summary,
                rows=int(len(main_summary)),
                note="D7 R2 均值主口径表；只读核对仍等于 release 级指标的组内算术均值，未被中位数替换。",
            ),
        },
        "source_snapshot": {
            "input_windows_sha256": snapshot_hashes,
            "note": "来自 D6 R1 release 级指标表；快照/对账/分类细节见 rq3_release_level_metrics_meta.json。",
        },
        "method": {
            "unit": "release；n_releases 是该类型 release 数，不是周数或 issue 数",
            "release_metrics": "逐 release 的 Pre_r/Post_r/Δ_r 保持 §4.1 主口径不变；不重新定义 ratio 或窗口",
            "aggregation": "类型内对 release 的 Pre/Post/Δ 分别取常规样本中位数（偶数个取中间两值平均）；空组 NA",
            "contrast": "两两 Δ 中位数差 = Median_g1(Δ) − Median_g2(Δ)，是 R1 替代对比量，不称主对比",
            "point_estimate": "原始完整样本的组内中位数，不由 bootstrap 均值/中位数替代",
            "interval": (
                "每次重采样按 kind 分层、类型内有放回抽 n_g 个 release 的完整 (Pre,Post,Δ) 三元组，"
                "重新计算各组中位数与两两 Δ 中位数差；取 2.5%/97.5% 百分位（numpy.quantile method=linear）"
            ),
            "seed_policy": (
                f"每个情景独立重新初始化 numpy.random.Generator(numpy.random.PCG64({BOOTSTRAP_SEED}))；"
                "类型顺序 major→minor→patch，组内顺序 release_date UTC 升序、tag 升序"
            ),
            "degenerate": {
                "n_g=0": "不抽样；组内点估计与 CI 均 NA，ci_status=empty_group；涉及该组的差值为 NA",
                "n_g=1": "该唯一 release 的 Pre/Post/Δ 点估计照报；组内/涉及该组的差值 CI 为 NA，ci_status=single_release，不报假窄区间",
                "n_g>=2": "按重采样中位数的 2.5%/97.5% 百分位报告；大量相同或离散也照实报告，不宣称精确",
            },
            "no_p_values": "不计算 p 值、不宣称确认性显著或因果；主口径与所有预设稳健性并列、全部报告",
        },
        "bootstrap": {
            **bootstrap_provenance(),
            "estimator": "median",
            "unit": "release（完整 Pre/Post/Δ 三元组）",
            "stratification": "kind（major / minor / patch），类型内各自有放回抽 n_g 个",
            "group_order": list(RELEASE_TYPES),
            "within_group_order": "release_date（UTC 升序），tag（升序）",
            "same_resampling_for_group_and_contrast": True,
        },
        "summary": {
            "rows": int(len(table)),
            "group_rows": int((table["row_type"] == "group").sum()),
            "contrast_rows": int((table["row_type"] == "contrast").sum()),
            "counts_by_kind": {
                kind: int(median_groups.loc[kind, "n_releases"]) for kind in RELEASE_TYPES
            },
            "n_equals_main": bool(
                {kind: int(median_groups.loc[kind, "n_releases"]) for kind in RELEASE_TYPES}
                == {kind: int((metrics["kind"] == kind).sum()) for kind in RELEASE_TYPES}
            ),
            "mean_vs_median": comparison,
            "r1_alternative_contrasts": contrast_rows,
            "main_mean_reference_unchanged": True,
            "main_retained_alongside_median": True,
        },
        "audits": {
            "max_abs_mean_reference_point_vs_recomputed": mean_reference_diff,
            "mean_reference_tolerance": 1e-9,
            "max_abs_median_point_vs_numpy_median": max_median_difference,
            "median_recompute_tolerance": 1e-12,
            "n_equals_main": bool(
                {kind: int(median_groups.loc[kind, "n_releases"]) for kind in RELEASE_TYPES}
                == {kind: int((metrics["kind"] == kind).sum()) for kind in RELEASE_TYPES}
            ),
            "scenario_row_count": int(len(table)),
            "scenario_order": [SCENARIO],
        },
        "columns": {column: ROBUSTNESS_COLUMN_DESCRIPTIONS.get(column, "") for column in ROBUSTNESS_COLUMNS},
    }
    write_json(metadata, args.meta_output)

    print(f"RQ3 D8 R1 中位数稳健性（seed={BOOTSTRAP_SEED}，B={N_BOOTSTRAP}；同一 44 release 样本）：")
    for kind in RELEASE_TYPES:
        item = comparison[kind]
        mean_delta = item["mean_reference"]["delta"]
        median_delta = item["median"]["delta"]
        ci = item["median_ci"]["delta"]
        print(
            f"  {kind:5s} n={item['n_releases']:2d}  mean Δ={mean_delta:+.6f}  "
            f"median Δ={median_delta:+.6f}  95% CI [{ci['low']:+.6f}, {ci['high']:+.6f}]"
        )
    for name, item in contrast_rows.items():
        if item["ci_status"] == "estimable":
            ci_text = f"[{item['ci_low']:+.6f}, {item['ci_high']:+.6f}]"
        else:
            ci_text = f"NA（{item['ci_status']}）"
        print(
            f"  {name:12s} 替代对比量（Δ中位数差）={item['estimate']:+.6f}  95% CI {ci_text}"
        )
    print(f"均值主口径参考点估计最大差 {mean_reference_diff:.3e}（容差 1e-9）；主口径保留未替换")
    print(f"已写入 {args.output}")
    print(f"已写入 {args.meta_output}")
    print(f"最终长表情景顺序：{list(SCENARIO_ORDER)}（R1 为其中第二个）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
