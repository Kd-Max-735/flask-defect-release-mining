"""生成 RQ3 三类发布的描述性汇总 v0（D6 R2）。

输入（D6 R1 已入库产物）：
  data/processed/rq3_release_level_metrics.csv
  data/processed/rq3_release_level_metrics_meta.json

输出（processed，入库）：
  data/processed/rq3_release_type_summary.csv
  data/processed/rq3_release_type_summary_meta.json

按 ``major -> minor -> patch`` 固定顺序，对每个类型汇总 release 数 n 与
release 级 ``Pre``、``Post``、``Δ`` 的等权算术平均。表内 ``estimate_status``
列与 meta 均标 ``descriptive``：本步**不加区间、不做两两对比、不计算 p 值、
不作推断**；bootstrap 95% CI 与两两差值由 D7 生成。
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
from analysis.rq3_release_metrics import (
    SUMMARY_COLUMNS,
    MetricsInputError,
    summarize_release_types,
)
from scripts.config import PROCESSED, ROOT, bootstrap

DEFAULT_METRICS = PROCESSED / "rq3_release_level_metrics.csv"
DEFAULT_METRICS_META = PROCESSED / "rq3_release_level_metrics_meta.json"
DEFAULT_OUTPUT = PROCESSED / "rq3_release_type_summary.csv"
DEFAULT_META_OUTPUT = PROCESSED / "rq3_release_type_summary_meta.json"

STATUS = "descriptive"
OUTPUT_COLUMNS = (*SUMMARY_COLUMNS, "estimate_status")

COLUMN_DESCRIPTIONS = {
    "kind": "发布类型：major / minor / patch，每类固定一行",
    "n_releases": "该类型的 release 数（不是周数、不是 issue 数）",
    "pre": "该类型内各 release 的 Pre_r 等权算术平均（辅助水平描述）",
    "post": "该类型内各 release 的 Post_r 等权算术平均（辅助水平描述）",
    "delta": "该类型内各 release 的 Δ_r 等权算术平均；Δ_r = Post_r − Pre_r",
    "estimate_status": "固定为 descriptive：表示仅有描述性点估计，尚无区间或推断",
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


def build_type_summary_table(metrics: pd.DataFrame) -> pd.DataFrame:
    """用 D5 纯函数汇总三型 Pre/Post/Δ，并给每行加 ``estimate_status=descriptive``。"""

    summary = summarize_release_types(metrics)
    result = summary.copy()
    result["estimate_status"] = STATUS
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成 RQ3 三类发布的描述性汇总 v0")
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
                f"缺少{label} {path}，D6 R2 需要 D6 R1 已生成的指标表；不能用示例数代替"
            )

    metrics_meta = _load_metrics_meta(args.metrics_meta)
    try:
        metrics = pd.read_csv(args.metrics, encoding="utf-8-sig")
    except Exception as exc:  # noqa: BLE001 - 原样回报读取错误
        raise SystemExit(f"无法读取 release 级指标表 {args.metrics}：{exc}") from exc

    required = ("tag", "kind", "pre", "post", "delta", "included")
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
    except (MetricsInputError, ValueError) as exc:
        raise SystemExit(f"类型汇总失败：{exc}") from exc

    if int(summary["n_releases"].sum()) != len(metrics):
        raise SystemExit(
            f"三组 n 之和 {int(summary['n_releases'].sum())} ≠ 纳入 release 数 {len(metrics)}"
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
    metadata: dict[str, object] = {
        "table": "rq3_release_type_summary",
        "stage": "D6 R2",
        "status": "descriptive",
        "descriptive_only": True,
        "contains_intervals": False,
        "contains_contrasts": False,
        "inference_status": "not_for_inference",
        "description": (
            "RQ3 D6 三类发布描述性汇总 v0（descriptive）：按 release 等权汇总 "
            "Pre/Post/Δ 点估计；尚未计算 95% 区间、两两差值或 p 值，不作推断。"
        ),
        "protocol_version": "v1.3",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "generator": "python -m scripts.build_rq3_release_type_summary",
        "functions": {
            "summarize_release_types": "analysis.rq3_release_metrics:summarize_release_types"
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
        "method": {
            "unit": "release",
            "group_order": list(RELEASE_TYPES),
            "aggregation": (
                "先在各 release 内对 8 个周的 ratio 等权平均得到 Pre_r/Post_r/Δ_r；"
                "再在每个类型内对 release 级 Pre/Post/Δ 做等权算术平均。"
            ),
            "n_definition": "n_releases 是该类型 release 数，不是周数或 issue 数；不按周或 issue 合池加权。",
            "empty_group": "若某类型 n=0，三列点估计记 NA（CSV 空值），不写 0、不插值。",
            "rounding": "CSV 浮点列写出 10 位小数；审计使用读入值，显示层才四舍五入。",
            "inference": "本表只有描述性点估计；待 D7 用分层 release 级 bootstrap（seed 20261216，10,000 次）补 95% CI 与两两 Δ 差值。",
        },
        "descriptive_marking": {
            "csv_column": "estimate_status",
            "csv_value": STATUS,
            "meta_status": "descriptive",
            "meta_flags": ["descriptive_only", "contains_intervals=false", "contains_contrasts=false"],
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
            "audit_max_abs_difference_vs_groupby": max_difference,
            "audit_rule": "直接从 release 级指标表按 kind 分组求均值与计数，最大绝对差须 ≤ 1e-9。",
        },
        "columns": COLUMN_DESCRIPTIONS,
    }
    args.meta_output.parent.mkdir(parents=True, exist_ok=True)
    args.meta_output.write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    print("三类发布描述性汇总（estimate_status=descriptive；尚无区间）：")
    for row in summary.itertuples(index=False):
        print(
            f"  {row.kind:5s} n={int(row.n_releases):2d}  "
            f"Pre={row.pre:.10f}  Post={row.post:.10f}  Δ={row.delta:.10f}"
        )
    print(
        f"三组 n 之和 {int(summary['n_releases'].sum())} = 纳入 release 数 {len(metrics)}；"
        f"独立复算最大绝对差 {max_difference:.3e}"
    )
    print(f"已写入 {args.output}")
    print(f"已写入 {args.meta_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
