"""生成 RQ3 三类发布的汇总与 95% bootstrap 区间（D7 R2，协议 v1.3 §4.2/§5）。

输入（D6 R1 已入库产物）：
  data/processed/rq3_release_level_metrics.csv
  data/processed/rq3_release_level_metrics_meta.json

输出（processed，入库）：
  data/processed/rq3_release_type_summary.csv
  data/processed/rq3_release_type_summary_meta.json

按 ``major -> minor -> patch`` 固定顺序，对每个类型汇总 release 数 n 与
release 级 ``Pre``、``Post``、``Δ`` 的等权算术平均；点估计沿用 D6 R2。
D7 R2 为三组指标各补 **百分位 95% CI**：按 kind 分层、类型内有放回重采样
release（每次带完整 Pre/Post/Δ 三元组），固定 seed ``20261216``、10,000 次。
点估计始终是原始完整样本的组内均值，不由 bootstrap 均值替代。

``n_g=0`` 无点估计/无区间（``ci_status=empty_group``）；``n_g=1`` 照报点估计
但 CI 记 NA（``ci_status=single_release``），不报假窄区间；``n_g>=2`` 按
2.5%/97.5% 百分位报告区间。结果定位为**探索性不确定性描述**：不含两两差值
（由 D7 R3 输出）、不计算 p 值、不宣称确认性显著或因果。
"""

from __future__ import annotations

import argparse
import hashlib
import json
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
    N_BOOTSTRAP,
    bootstrap_provenance,
    summarize_groups_with_ci,
)
from analysis.rq3_release_metrics import MetricsInputError
from scripts.config import PROCESSED, ROOT, bootstrap

DEFAULT_METRICS = PROCESSED / "rq3_release_level_metrics.csv"
DEFAULT_METRICS_META = PROCESSED / "rq3_release_level_metrics_meta.json"
DEFAULT_OUTPUT = PROCESSED / "rq3_release_type_summary.csv"
DEFAULT_META_OUTPUT = PROCESSED / "rq3_release_type_summary_meta.json"

#: D6 的 ``descriptive`` 状态在 D7 加入区间后升级为探索性 95% 区间汇总。
STATUS = "exploratory_95ci"

OUTPUT_COLUMNS = (
    "kind",
    "n_releases",
    "pre",
    "post",
    "delta",
    "estimate_status",
    "pre_ci_low",
    "pre_ci_high",
    "post_ci_low",
    "post_ci_high",
    "delta_ci_low",
    "delta_ci_high",
    "ci_status",
    "ci_level",
    "ci_method",
    "ci_seed",
    "ci_n_bootstrap",
)

COLUMN_DESCRIPTIONS = {
    "kind": "发布类型：major / minor / patch，每类固定一行",
    "n_releases": "该类型的 release 数（不是周数、不是 issue 数）",
    "pre": "该类型内各 release 的 Pre_r 等权算术平均（辅助水平描述）",
    "post": "该类型内各 release 的 Post_r 等权算术平均（辅助水平描述）",
    "delta": "该类型内各 release 的 Δ_r 等权算术平均；Δ_r = Post_r − Pre_r（主对比的组内分量）",
    "estimate_status": f"固定为 {STATUS}：探索性点估计 + 百分位 95% bootstrap 区间，不作因果/确认性显著解读",
    "pre_ci_low": "Pre 的百分位 95% CI 下端点（2.5% 分位数）；不可估计时为 NA",
    "pre_ci_high": "Pre 的百分位 95% CI 上端点（97.5% 分位数）；不可估计时为 NA",
    "post_ci_low": "Post 的百分位 95% CI 下端点（2.5% 分位数）；不可估计时为 NA",
    "post_ci_high": "Post 的百分位 95% CI 上端点（97.5% 分位数）；不可估计时为 NA",
    "delta_ci_low": "Δ 的百分位 95% CI 下端点（2.5% 分位数）；不可估计时为 NA",
    "delta_ci_high": "Δ 的百分位 95% CI 上端点（97.5% 分位数）；不可估计时为 NA",
    "ci_status": (
        "区间状态：estimable（n>=2，按百分位报告）；single_release（n=1，点估计保留但 CI 为 NA，"
        "不报假窄区间）；empty_group（n=0，点估计与 CI 均为 NA）"
    ),
    "ci_level": "置信水平，固定 0.95",
    "ci_method": "区间方法，固定 percentile（经验分布的 2.5%/97.5% 分位数）",
    "ci_seed": f"bootstrap 随机种子，固定 {BOOTSTRAP_SEED}",
    "ci_n_bootstrap": f"bootstrap 重采样次数，固定 {N_BOOTSTRAP}",
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _display_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return str(path)


def _input_record(path: Path, **extra: object) -> dict[str, object]:
    record: dict[str, object] = {
        "path": _display_path(path),
        "sha256": _sha256(path),
        "bytes": path.stat().st_size,
    }
    record.update(extra)
    return record


def _load_metrics_meta(path: Path) -> dict[str, object]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"无法读取 release 级指标元数据 {path}：{exc}") from exc
    if not isinstance(payload, dict):
        raise SystemExit(f"release 级指标元数据顶层必须是对象：{path}")
    if not isinstance(payload.get("summary"), dict):
        raise SystemExit("release 级指标元数据缺少 summary，无法核对纳入数")
    return payload


def _finite_or_none(value: object) -> float | None:
    number = float(value)
    return number if math.isfinite(number) else None


def build_type_summary_table(
    metrics: pd.DataFrame,
    *,
    n_bootstrap: int = N_BOOTSTRAP,
    seed: int = BOOTSTRAP_SEED,
) -> pd.DataFrame:
    """汇总三型 Pre/Post/Δ 点估计并补按类型分层的百分位 95% CI。"""

    summary = summarize_groups_with_ci(metrics, n_bootstrap=n_bootstrap, seed=seed)
    result = summary.copy()
    result["estimate_status"] = STATUS
    result["ci_level"] = CI_LEVEL
    result["ci_method"] = CI_METHOD
    result["ci_seed"] = int(seed)
    result["ci_n_bootstrap"] = int(n_bootstrap)
    return result.loc[:, list(OUTPUT_COLUMNS)].reset_index(drop=True)


def audit_group_means(summary: pd.DataFrame, metrics: pd.DataFrame) -> float:
    """不经过纯函数，用 pandas groupby 从 release 级表独立重算三型均值并比较。"""

    means = metrics.groupby("kind")[["pre", "post", "delta"]].mean()
    counts = metrics.groupby("kind").size()
    max_difference = 0.0
    for row in summary.itertuples(index=False):
        kind = row.kind
        expected_n = int(counts.get(kind, 0))
        if int(row.n_releases) != expected_n:
            raise ValueError(
                f"{kind} 的 n_releases={row.n_releases} 与 release 表分组计数 {expected_n} 不一致"
            )
        if expected_n == 0:
            for metric in ("pre", "post", "delta"):
                if not math.isnan(float(getattr(row, metric))):
                    raise ValueError(f"{kind} n=0 时 {metric} 必须是 NA，实际 {getattr(row, metric)!r}")
            continue
        for metric in ("pre", "post", "delta"):
            difference = abs(float(getattr(row, metric)) - float(means.loc[kind, metric]))
            max_difference = max(max_difference, difference)
    if max_difference > 1e-9:
        raise ValueError(
            f"类型汇总与 release 级表 groupby 重算最大绝对差 {max_difference:.3e} 超过 1e-9"
        )
    return max_difference


def audit_interval_table(
    summary: pd.DataFrame,
    *,
    n_bootstrap: int = N_BOOTSTRAP,
    seed: int = BOOTSTRAP_SEED,
) -> int:
    """检查区间列与状态的内部一致性，返回可估计（有限 CI）的组数。

    * ``estimable``（n>=2）：三个指标都有有限且 ``ci_low <= ci_high`` 的端点；
    * ``single_release``（n=1）：点估计有限，但六个 CI 端点全部为 NA；
    * ``empty_group``（n=0）：点估计与六个 CI 端点全部为 NA。
    * seed/次数/水平/方法四列必须等于协议冻结值。
    """

    if tuple(summary.columns) != OUTPUT_COLUMNS:
        raise ValueError("汇总表列顺序/列名与 D7 R2 契约不一致")
    if summary["kind"].tolist() != list(RELEASE_TYPES):
        raise ValueError("汇总表必须按 major -> minor -> patch 固定顺序各一行")
    if len(summary) != len(RELEASE_TYPES):
        raise ValueError(f"汇总表应恰有 {len(RELEASE_TYPES)} 行，实际 {len(summary)}")
    if not bool((summary["estimate_status"] == STATUS).all()):
        raise ValueError(f"estimate_status 必须固定为 {STATUS}")
    if not bool((summary["ci_seed"] == int(seed)).all()):
        raise ValueError(f"ci_seed 必须固定为 {seed}")
    if not bool((summary["ci_n_bootstrap"] == int(n_bootstrap)).all()):
        raise ValueError(f"ci_n_bootstrap 必须固定为 {n_bootstrap}")
    if not bool((summary["ci_level"] == CI_LEVEL).all()):
        raise ValueError(f"ci_level 必须固定为 {CI_LEVEL}")
    if not bool((summary["ci_method"] == CI_METHOD).all()):
        raise ValueError(f"ci_method 必须固定为 {CI_METHOD}")

    estimable = 0
    for row in summary.itertuples(index=False):
        n_releases = int(row.n_releases)
        status = str(row.ci_status)
        expected_status = (
            CI_EMPTY_GROUP
            if n_releases == 0
            else CI_SINGLE_RELEASE
            if n_releases == 1
            else CI_ESTIMABLE
        )
        if status != expected_status:
            raise ValueError(
                f"{row.kind} 的 ci_status={status!r} 与 n_releases={n_releases} 不匹配，"
                f"应为 {expected_status!r}"
            )
        for metric in ("pre", "post", "delta"):
            point = float(getattr(row, metric))
            low = float(getattr(row, f"{metric}_ci_low"))
            high = float(getattr(row, f"{metric}_ci_high"))
            if status == CI_ESTIMABLE:
                if not (math.isfinite(point) and math.isfinite(low) and math.isfinite(high)):
                    raise ValueError(
                        f"{row.kind} 的 {metric} 标记为 estimable 但存在非有限点估计/端点"
                    )
                if low > high:
                    raise ValueError(
                        f"{row.kind} 的 {metric} CI 端点反转：ci_low={low!r} > ci_high={high!r}"
                    )
            elif status == CI_SINGLE_RELEASE:
                if not math.isfinite(point):
                    raise ValueError(f"{row.kind} n>=1 时 {metric} 点估计应为有限值")
                if not (math.isnan(low) and math.isnan(high)):
                    raise ValueError(
                        f"{row.kind} 的 {metric} 在 {status} 状态下 CI 必须为 NA（不得报退化区间）"
                    )
            else:
                if not (math.isnan(point) and math.isnan(low) and math.isnan(high)):
                    raise ValueError(
                        f"{row.kind} n=0 时 {metric} 点估计与 CI 必须全部为 NA，不写 0"
                    )
        if status == CI_ESTIMABLE:
            estimable += 1
    return estimable


def _interval_estimates(summary: pd.DataFrame) -> dict[str, dict[str, object]]:
    payload: dict[str, dict[str, object]] = {}
    for row in summary.itertuples(index=False):
        item: dict[str, object] = {
            "n_releases": int(row.n_releases),
            "ci_status": str(row.ci_status),
        }
        for metric in ("pre", "post", "delta"):
            low = _finite_or_none(getattr(row, f"{metric}_ci_low"))
            high = _finite_or_none(getattr(row, f"{metric}_ci_high"))
            item[metric] = {
                "ci_low": low,
                "ci_high": high,
                "estimable": low is not None and high is not None,
            }
        payload[str(row.kind)] = item
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成 RQ3 三类发布的汇总与 95% bootstrap 区间（D7 R2）")
    parser.add_argument("--metrics", type=Path, default=DEFAULT_METRICS)
    parser.add_argument("--metrics-meta", type=Path, default=DEFAULT_METRICS_META)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--meta-output", type=Path, default=DEFAULT_META_OUTPUT)
    args = parser.parse_args(argv)

    bootstrap()
    for label, path in (
        ("D6 R1 release 级指标表", args.metrics),
        ("D6 R1 release 级指标元数据", args.metrics_meta),
    ):
        if not path.exists():
            raise SystemExit(
                f"缺少{label} {path}，D7 R2 需要 D6 R1 已生成的指标表；不能用示例数代替"
            )

    metrics_meta = _load_metrics_meta(args.metrics_meta)
    try:
        metrics = pd.read_csv(args.metrics, encoding="utf-8-sig")
    except Exception as exc:  # noqa: BLE001 - 原样回报读取错误
        raise SystemExit(f"无法读取 release 级指标表 {args.metrics}：{exc}") from exc

    required = ("tag", "kind", "release_date", "pre", "post", "delta", "included")
    missing = [column for column in required if column not in metrics.columns]
    if missing:
        raise SystemExit(f"release 级指标表缺少列：{missing}")
    if metrics.empty:
        raise SystemExit("release 级指标表没有数据行，不能汇总")
    metrics["tag"] = metrics["tag"].astype(str)
    metrics["kind"] = metrics["kind"].astype(str)
    if not bool(metrics["included"].all()):
        raise SystemExit("release 级指标表存在 included=False 的行；本入口只汇总主分析纳入行")

    expected = metrics_meta["summary"]
    assert isinstance(expected, dict)
    if int(expected.get("included_releases", -1)) != len(metrics):
        raise SystemExit(
            f"release 级指标表 {len(metrics)} 行与元数据 included_releases="
            f"{expected.get('included_releases')!r} 不一致"
        )
    if metrics["tag"].duplicated().any():
        raise SystemExit("release 级指标表存在重复 tag，停止汇总")

    actual_counts = {kind: int((metrics["kind"] == kind).sum()) for kind in RELEASE_TYPES}
    expected_counts = expected.get("counts_by_kind")
    if isinstance(expected_counts, dict) and {
        kind: int(expected_counts.get(kind, -1)) for kind in RELEASE_TYPES
    } != actual_counts:
        raise SystemExit(
            f"release 级指标分类计数 {actual_counts} 与元数据 counts_by_kind="
            f"{expected_counts!r} 不一致"
        )
    inconsistent_delta = (
        metrics["delta"].astype(float) - (metrics["post"].astype(float) - metrics["pre"].astype(float))
    ).abs()
    if float(inconsistent_delta.max()) > 1e-8:
        raise SystemExit(
            f"release 级指标存在 Δ ≠ Post − Pre（最大差 {float(inconsistent_delta.max()):.3e}）"
        )

    try:
        summary = build_type_summary_table(metrics)
        max_difference = audit_group_means(summary, metrics)
        estimable_groups = audit_interval_table(summary)
    except (MetricsInputError, ValueError) as exc:
        raise SystemExit(f"类型汇总/区间计算失败：{exc}") from exc

    if int(summary["n_releases"].sum()) != len(metrics):
        raise SystemExit(
            f"三组 n 之和 {int(summary['n_releases'].sum())} ≠ 纳入 release 数 {len(metrics)}"
        )
    if estimable_groups != sum(count >= 2 for count in actual_counts.values()):
        raise SystemExit(
            f"可估计区间的组数 {estimable_groups} 与 n>=2 的组数不一致；请检查退化处理"
        )

    out = summary.copy()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(
        args.output,
        index=False,
        encoding="utf-8-sig",
        lineterminator="\n",
        float_format="%.10f",
    )

    snapshot_hashes = (
        metrics["input_snapshot_sha256"].dropna().astype(str).unique().tolist()
        if "input_snapshot_sha256" in metrics.columns
        else []
    )
    point_estimates: dict[str, dict[str, object]] = {}
    for row in summary.itertuples(index=False):
        point_estimates[str(row.kind)] = {
            "n_releases": int(row.n_releases),
            "pre": _finite_or_none(row.pre),
            "post": _finite_or_none(row.post),
            "delta": _finite_or_none(row.delta),
        }
    provenance = bootstrap_provenance()
    metadata: dict[str, object] = {
        "table": "rq3_release_type_summary",
        "stage": "D7 R2",
        "status": STATUS,
        "descriptive_only": False,
        "exploratory_only": True,
        "contains_intervals": True,
        "contains_contrasts": False,
        "inference_status": "exploratory_not_causal",
        "description": (
            "RQ3 D7 R2 三类发布汇总：按 release 等权的 Pre/Post/Δ 点估计与组内"
            "百分位 95% bootstrap CI（按 kind 分层、release 级有放回重采样，"
            "seed=20261216，B=10,000）。区间仅作探索性不确定性描述；两两 Δ 差值"
            "在 rq3_type_contrasts.csv 单独报告，本表不计算 p 值、不宣称确认性显著或因果。"
        ),
        "protocol_version": "v1.3",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "generator": "python -m scripts.build_rq3_release_type_summary",
        "functions": {
            "summarize_groups_with_ci": "analysis.rq3_release_bootstrap:summarize_groups_with_ci",
            "summarize_release_types": "analysis.rq3_release_metrics:summarize_release_types",
            "resampling": "analysis.rq3_release_bootstrap:stratified_bootstrap",
        },
        "inputs": {
            "release_level_metrics": _input_record(
                args.metrics,
                rows=int(len(metrics)),
                releases=int(len(metrics)),
                snapshot_sha256=snapshot_hashes[0] if len(snapshot_hashes) == 1 else snapshot_hashes,
            ),
            "release_level_metrics_meta": _input_record(
                args.metrics_meta,
                included_releases=expected.get("included_releases"),
            ),
        },
        "source_snapshot": {
            "input_windows_sha256": snapshot_hashes,
            "note": "输入快照哈希转录自 release 级指标表；完整快照/覆盖/分类器信息见 rq3_release_level_metrics_meta.json。",
        },
        "bootstrap": {
            **provenance,
            "unit": "release（每个被抽中的 release 带完整 Pre/Post/Δ 三元组）",
            "stratification": "kind（major / minor / patch）；类型间不混抽、不重分配样本",
            "group_order": list(RELEASE_TYPES),
            "within_group_order": "release_date（UTC 升序），tag（升序）",
            "sampling": "每个第 b 次重采样依次对每个非空类型 g 抽 n_g 个位置索引，rng.integers(0, n_g, size=n_g)",
            "point_estimate": "原始完整样本的组内 release 等权算术平均；不由 bootstrap 均值替代",
            "degenerate": {
                "n_g=0": "不抽样；点估计与 CI 均 NA；ci_status=empty_group",
                "n_g=1": "点估计照报；CI 记 NA，不报 [x,x] 假窄区间；ci_status=single_release",
                "n_g>=2": "按 2.5%/97.5% 经验分位数报告；即使离散/大量相同也照实报端点",
            },
        },
        "method": {
            "unit": "release",
            "group_order": list(RELEASE_TYPES),
            "aggregation": (
                "先在各 release 内对 8 个周的 ratio 等权平均得到 Pre_r/Post_r/Δ_r；"
                "再在每个类型内对 release 级 Pre/Post/Δ 做等权算术平均。"
            ),
            "n_definition": "n_releases 是该类型 release 数，不是周数或 issue 数；不按周或 issue 合池加权。",
            "empty_group": "若某类型 n=0，三列点估计记 NA（CSV 空值），CI 亦为 NA，不写 0、不插值。",
            "rounding": "CSV 浮点列写出 10 位小数；计算与区间使用未舍入的 release 级指标。",
            "interval": (
                "按 kind 分层、release 级非参数 bootstrap；组内百分位 95% CI 为经验分布的"
                "2.5%/97.5% 分位数（numpy.quantile method=linear）；与 D7 R3 的两两差值"
                "及 D7 R4 的周曲线区间来自同一 seed/顺序/次数的主重采样。"
            ),
            "no_p_values": "不计算 p 值、不做普通周级 t 检验、不宣称确认性显著；三项对比为预设探索性描述。",
        },
        "status_marking": {
            "csv_column": "estimate_status",
            "csv_value": STATUS,
            "csv_ci_status_column": "ci_status",
            "meta_status": STATUS,
            "meta_flags": [
                "exploratory_only",
                "contains_intervals=true",
                "contains_contrasts=false",
                "inference_status=exploratory_not_causal",
            ],
        },
        "summary": {
            "rows": int(len(summary)),
            "total_releases": int(summary["n_releases"].sum()),
            "included_releases_from_input_meta": expected.get("included_releases"),
            "n_sum_equals_included_releases": int(summary["n_releases"].sum())
            == int(expected.get("included_releases", -1)),
            "counts_by_kind": actual_counts,
            "all_three_groups_present": all(count > 0 for count in actual_counts.values()),
            "point_estimates": point_estimates,
            "interval_estimates": _interval_estimates(summary),
            "ci_status_by_kind": {
                str(row.kind): str(row.ci_status) for row in summary.itertuples(index=False)
            },
            "estimable_interval_groups": estimable_groups,
            "all_estimable": estimable_groups == len(RELEASE_TYPES),
            "audit_max_abs_difference_vs_groupby": max_difference,
            "audit_rule": "直接从 release 级指标表按 kind 分组求均值与计数，最大绝对差须 ≤ 1e-9。",
            "interval_audit_rule": (
                "estimable 组三段点估计/CI 端点必须有限且 ci_low<=ci_high；"
                "single_release/empty_group 的 CI 必须全为 NA；seed/次数/水平/方法必须等于冻结值。"
            ),
        },
        "columns": COLUMN_DESCRIPTIONS,
    }
    args.meta_output.parent.mkdir(parents=True, exist_ok=True)
    args.meta_output.write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    print(
        f"三类发布汇总与百分位 95% 区间（estimate_status={STATUS}；"
        f"seed={BOOTSTRAP_SEED}，B={N_BOOTSTRAP}）："
    )
    for row in summary.itertuples(index=False):
        print(
            f"  {row.kind:5s} n={int(row.n_releases):2d}  "
            f"Pre={row.pre:.6f} [{row.pre_ci_low:.6f}, {row.pre_ci_high:.6f}]  "
            f"Post={row.post:.6f} [{row.post_ci_low:.6f}, {row.post_ci_high:.6f}]  "
            f"Δ={row.delta:.6f} [{row.delta_ci_low:.6f}, {row.delta_ci_high:.6f}]  "
            f"ci_status={row.ci_status}"
        )
    print(
        f"三组 n 之和 {int(summary['n_releases'].sum())} = 纳入 release 数 {len(metrics)}；"
        f"独立复算最大绝对差 {max_difference:.3e}；可估计区间组数 {estimable_groups}/3"
    )
    print(f"已写入 {args.output}")
    print(f"已写入 {args.meta_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
