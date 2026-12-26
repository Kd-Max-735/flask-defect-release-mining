"""生成 RQ3 三个预设的类型间 Δ 均值差及其 95% 区间（D7 R3，协议 v1.3 §4.3/§5）。

输入（全部入库的 D6/D7 产物）：
  data/processed/rq3_release_level_metrics.csv      release 级 Pre/Post/Δ
  data/processed/rq3_release_level_metrics_meta.json
  data/processed/rq3_release_type_summary.csv       D7 R2 的三组点估计与 95% CI

输出（processed，入库）：
  data/processed/rq3_type_contrasts.csv
  data/processed/rq3_type_contrasts_meta.json

主对比族固定为三个方向（前者减后者）：
  major − minor、major − patch、minor − patch
其中 ``estimate = Δ̄_a − Δ̄_b``，``Δ_r = Post_r − Pre_r``——**是 Δ 的组间差，
不是 Post 的组间差**。区间来自与 D7 R2 组内区间相同 seed/顺序/次数的同一套
分层 release 级 bootstrap：每次重采样对每类抽各自的 release，随后在同一批
重采样汇总上取 ``Δ̄_a^(b) − Δ̄_b^(b)`` 的 2.5%/97.5% 百分位。

退化规则沿用协议 §5.3：任一组 n=0 时点估计与 CI 均为 NA（``ci_status=empty_group``）；
任一组 n=1 时点估计可算但差值的 CI 为 NA（``ci_status=single_release``），
不用只反映另一组变异性的退化区间冒充 95% CI。本步不计算 p 值，不宣称
确认性显著或因果；多重比较只作探索性依次报告。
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
    CONTRASTS,
    N_BOOTSTRAP,
    BootstrapInputError,
    bootstrap_inference,
    bootstrap_provenance,
    compute_contrasts,
)
from scripts.config import PROCESSED, ROOT, bootstrap

DEFAULT_METRICS = PROCESSED / "rq3_release_level_metrics.csv"
DEFAULT_METRICS_META = PROCESSED / "rq3_release_level_metrics_meta.json"
DEFAULT_SUMMARY = PROCESSED / "rq3_release_type_summary.csv"
DEFAULT_OUTPUT = PROCESSED / "rq3_type_contrasts.csv"
DEFAULT_META_OUTPUT = PROCESSED / "rq3_type_contrasts_meta.json"

STATUS = "exploratory_95ci"

OUTPUT_COLUMNS = (
    "contrast",
    "metric",
    "kind_a",
    "kind_b",
    "n_a",
    "n_b",
    "delta_a",
    "delta_b",
    "estimate",
    "ci_low",
    "ci_high",
    "ci_status",
    "ci_level",
    "ci_method",
    "ci_seed",
    "ci_n_bootstrap",
)

COLUMN_DESCRIPTIONS = {
    "contrast": "预设对比标签：major-minor / major-patch / minor-patch，固定顺序每行一个",
    "metric": "固定为 delta：对比量是 Δ̄ 的组间差，而不是 Post 或 Pre 的组间差",
    "kind_a": "被减数类型（前者）；正估计表示该类型的 Δ̄ 更高",
    "kind_b": "减数类型（后者）",
    "n_a": "kind_a 的 release 数（不是周数或 issue 数）",
    "n_b": "kind_b 的 release 数（不是周数或 issue 数）",
    "delta_a": "kind_a 的 Δ̄ 点估计：该类型各 release Δ_r 的等权算术平均",
    "delta_b": "kind_b 的 Δ̄ 点估计：该类型各 release Δ_r 的等权算术平均",
    "estimate": "主对比点估计 = delta_a − delta_b（原始完整样本；正=前者的 Δ̄ 更高）",
    "ci_low": "差值的百分位 95% CI 下端点（同一套重采样的 2.5% 分位）；不可估计时为 NA",
    "ci_high": "差值的百分位 95% CI 上端点（同一套重采样的 97.5% 分位）；不可估计时为 NA",
    "ci_status": (
        "estimable（两组 n 均>=2，按百分位报告）；single_release（至少一组 n=1，"
        "点估计可算但 CI 为 NA）；empty_group（至少一组 n=0，点估计和 CI 均为 NA）"
    ),
    "ci_level": "置信水平，固定 0.95",
    "ci_method": "区间方法，固定 percentile（与 D7 R2 组内 CI 同一套重采样）",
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


def _finite_or_none(value: object) -> float | None:
    number = float(value)
    return number if math.isfinite(number) else None


def _same_number(left: float, right: float, *, atol: float) -> bool:
    if math.isnan(left) and math.isnan(right):
        return True
    if math.isnan(left) or math.isnan(right):
        return False
    return abs(left - right) <= atol


def _format_contrast_table(
    contrasts: pd.DataFrame,
    *,
    n_bootstrap: int = N_BOOTSTRAP,
    seed: int = BOOTSTRAP_SEED,
) -> pd.DataFrame:
    result = contrasts.copy()
    result.insert(1, "metric", "delta")
    result["ci_level"] = CI_LEVEL
    result["ci_method"] = CI_METHOD
    result["ci_seed"] = int(seed)
    result["ci_n_bootstrap"] = int(n_bootstrap)
    return result.loc[:, list(OUTPUT_COLUMNS)].reset_index(drop=True)


def build_contrast_table(
    metrics: pd.DataFrame,
    *,
    n_bootstrap: int = N_BOOTSTRAP,
    seed: int = BOOTSTRAP_SEED,
) -> pd.DataFrame:
    """从 release 级指标直接生成三个两两 Δ 均值差表（含同一套 bootstrap CI）。"""

    core = compute_contrasts(metrics, n_bootstrap=n_bootstrap, seed=seed)
    return _format_contrast_table(core, n_bootstrap=n_bootstrap, seed=seed)


def audit_contrast_table(
    contrasts: pd.DataFrame,
    group_summary: pd.DataFrame,
    *,
    seed: int = BOOTSTRAP_SEED,
    n_bootstrap: int = N_BOOTSTRAP,
) -> dict[str, float]:
    """检查对比表与三组汇总的代数关系、方向和结构，返回审计残差。

    * 三行固定为 major-minor、major-patch、minor-patch，方向为前者减后者；
    * ``estimate == delta_a - delta_b``，且 ``delta_a``/``delta_b``/``n_a``/``n_b``
      与三组汇总一致——确保主对比是 Δ 的组间差而不是 Post 的差；
    * 点估计满足 ``(major-patch) = (major-minor) + (minor-patch)``；
    * CI 状态与两组 n 的退化规则一致，不可估计时 CI 必须全是 NA。
    """

    if tuple(contrasts.columns) != OUTPUT_COLUMNS:
        raise ValueError("对比表列顺序/列名与 D7 R3 契约不一致")
    expected_labels = [f"{kind_a}-{kind_b}" for kind_a, kind_b in CONTRASTS]
    if contrasts["contrast"].tolist() != expected_labels:
        raise ValueError(f"对比行必须固定为 {expected_labels}，实际 {contrasts['contrast'].tolist()}")
    if not bool((contrasts["metric"] == "delta").all()):
        raise ValueError("metric 必须固定为 delta（主对比是 Δ 的组间差）")
    if not bool((contrasts["ci_level"] == CI_LEVEL).all()):
        raise ValueError(f"ci_level 必须固定为 {CI_LEVEL}")
    if not bool((contrasts["ci_method"] == CI_METHOD).all()):
        raise ValueError(f"ci_method 必须固定为 {CI_METHOD}")
    if not bool((contrasts["ci_seed"] == int(seed)).all()):
        raise ValueError(f"ci_seed 必须固定为 {seed}")
    if not bool((contrasts["ci_n_bootstrap"] == int(n_bootstrap)).all()):
        raise ValueError(f"ci_n_bootstrap 必须固定为 {n_bootstrap}")

    by_kind = group_summary.set_index("kind")
    if by_kind.index.tolist() != list(RELEASE_TYPES):
        raise ValueError("三组汇总必须按 major -> minor -> patch 各一行")
    max_point_residual = 0.0
    for row in contrasts.itertuples(index=False):
        kind_a = str(row.kind_a)
        kind_b = str(row.kind_b)
        group_a = by_kind.loc[kind_a]
        group_b = by_kind.loc[kind_b]
        n_a = int(group_a["n_releases"])
        n_b = int(group_b["n_releases"])
        if int(row.n_a) != n_a or int(row.n_b) != n_b:
            raise ValueError(f"{row.contrast} 的 n_a/n_b 与三组汇总不一致")
        delta_a = float(group_a["delta"])
        delta_b = float(group_b["delta"])
        if not _same_number(float(row.delta_a), delta_a, atol=1e-9) or not _same_number(
            float(row.delta_b), delta_b, atol=1e-9
        ):
            raise ValueError(f"{row.contrast} 的 delta_a/delta_b 与三组汇总不一致")
        expected_estimate = delta_a - delta_b if n_a >= 1 and n_b >= 1 else math.nan
        if not _same_number(float(row.estimate), expected_estimate, atol=1e-9):
            raise ValueError(
                f"{row.contrast} 的 estimate={row.estimate!r} 不等于 delta_a − delta_b="
                f"{expected_estimate!r}"
            )
        residual = (
            0.0 if math.isnan(expected_estimate) else abs(float(row.estimate) - expected_estimate)
        )
        max_point_residual = max(max_point_residual, residual)
        low = float(row.ci_low)
        high = float(row.ci_high)
        status = str(row.ci_status)
        if n_a >= 2 and n_b >= 2:
            if status != CI_ESTIMABLE:
                raise ValueError(f"{row.contrast} 两组 n>=2，ci_status 应为 estimable")
            if not (math.isfinite(low) and math.isfinite(high)) or low > high:
                raise ValueError(f"{row.contrast} 标记 estimable 但 CI 非有限或端点反转")
        else:
            expected_status = CI_EMPTY_GROUP if n_a == 0 or n_b == 0 else CI_SINGLE_RELEASE
            if status != expected_status:
                raise ValueError(
                    f"{row.contrast} ci_status={status!r} 与 n_a={n_a}, n_b={n_b} 不匹配，"
                    f"应为 {expected_status!r}"
                )
            if not (math.isnan(low) and math.isnan(high)):
                raise ValueError(f"{row.contrast} 在 {status} 状态下 CI 必须为 NA")

    estimates = contrasts.set_index("contrast")["estimate"].astype(float)
    major_minor = float(estimates.loc["major-minor"])
    minor_patch = float(estimates.loc["minor-patch"])
    major_patch = float(estimates.loc["major-patch"])
    if any(math.isnan(value) for value in (major_minor, minor_patch, major_patch)):
        algebra_residual = math.nan
    else:
        algebra_residual = abs(major_patch - (major_minor + minor_patch))
        if algebra_residual > 1e-9:
            raise ValueError(
                f"点估计代数关系 (major-patch)=(major-minor)+(minor-patch) 残差 "
                f"{algebra_residual:.3e} 超过 1e-9"
            )
    return {
        "max_abs_point_vs_group_delta": max_point_residual,
        "max_abs_algebra_residual_major_patch_vs_sum": algebra_residual,
    }


def audit_group_ci_reproduction(
    group_summary: pd.DataFrame,
    summary_table: pd.DataFrame,
    *,
    seed: int = BOOTSTRAP_SEED,
    n_bootstrap: int = N_BOOTSTRAP,
    atol: float = 1e-8,
) -> float:
    """核对本入口同套重采样重算的三组 CI 与 D7 R2 已写回的汇总表一致。

    若汇总表被单独重跑/篡改导致区间不是同一套重采样，立即报错并从 R3 停止。
    """

    required = (
        "kind",
        "n_releases",
        "pre",
        "post",
        "delta",
        "pre_ci_low",
        "pre_ci_high",
        "post_ci_low",
        "post_ci_high",
        "delta_ci_low",
        "delta_ci_high",
        "ci_status",
        "ci_seed",
        "ci_n_bootstrap",
    )
    missing = [column for column in required if column not in summary_table.columns]
    if missing:
        raise ValueError(f"三组汇总表缺少核对区间所需列：{missing}")
    if summary_table["kind"].tolist() != list(RELEASE_TYPES):
        raise ValueError("三组汇总表 kind 必须为 major -> minor -> patch")
    if not bool((summary_table["ci_seed"] == int(seed)).all()):
        raise ValueError(f"三组汇总表 ci_seed 不是 {seed}，不能确认同套重采样")
    if not bool((summary_table["ci_n_bootstrap"] == int(n_bootstrap)).all()):
        raise ValueError(f"三组汇总表 ci_n_bootstrap 不是 {n_bootstrap}，不能确认同套重采样")

    computed = group_summary.set_index("kind")
    stored = summary_table.set_index("kind")
    max_difference = 0.0
    for kind in RELEASE_TYPES:
        computed_row = computed.loc[kind]
        stored_row = stored.loc[kind]
        if int(stored_row["n_releases"]) != int(computed_row["n_releases"]):
            raise ValueError(f"{kind} 汇总表 n_releases 与本入口重算不一致")
        if str(stored_row["ci_status"]) != str(computed_row["ci_status"]):
            raise ValueError(
                f"{kind} 汇总表 ci_status={stored_row['ci_status']!r} 与重算 "
                f"{computed_row['ci_status']!r} 不一致"
            )
        for metric in ("pre", "post", "delta"):
            pairs = [
                (float(stored_row[metric]), float(computed_row[metric])),
                (float(stored_row[f"{metric}_ci_low"]), float(computed_row[f"{metric}_ci_low"])),
                (
                    float(stored_row[f"{metric}_ci_high"]),
                    float(computed_row[f"{metric}_ci_high"]),
                ),
            ]
            for stored_value, computed_value in pairs:
                if math.isnan(stored_value) and math.isnan(computed_value):
                    continue
                difference = abs(stored_value - computed_value)
                if math.isnan(difference) or difference > atol:
                    raise ValueError(
                        f"{kind} 的 {metric} 汇总表值与同套重采样重算不一致："
                        f"{stored_value!r} vs {computed_value!r}（容差 {atol}）"
                    )
                max_difference = max(max_difference, difference)
    return max_difference


def _load_metrics_meta(path: Path) -> dict[str, object]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"无法读取 release 级指标元数据 {path}：{exc}") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("summary"), dict):
        raise SystemExit("release 级指标元数据顶层须为对象且含 summary")
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成 RQ3 类型间两两 Δ 差值与置信区间表（D7 R3）")
    parser.add_argument("--metrics", type=Path, default=DEFAULT_METRICS)
    parser.add_argument("--metrics-meta", type=Path, default=DEFAULT_METRICS_META)
    parser.add_argument("--summary", type=Path, default=DEFAULT_SUMMARY)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--meta-output", type=Path, default=DEFAULT_META_OUTPUT)
    args = parser.parse_args(argv)

    bootstrap()
    for label, path in (
        ("D6 R1 release 级指标表", args.metrics),
        ("D6 R1 release 级指标元数据", args.metrics_meta),
        ("D7 R2 三组汇总表", args.summary),
    ):
        if not path.exists():
            raise SystemExit(
                f"缺少{label} {path}，D7 R3 需要 D6 R1 与 D7 R2 已生成的产物；不能用示例数代替"
            )

    metrics_meta = _load_metrics_meta(args.metrics_meta)
    try:
        metrics = pd.read_csv(args.metrics, encoding="utf-8-sig")
        summary_table = pd.read_csv(args.summary, encoding="utf-8-sig")
    except Exception as exc:  # noqa: BLE001 - 原样回报读取错误
        raise SystemExit(f"无法读取 D7 R3 输入表：{exc}") from exc

    required = ("tag", "kind", "release_date", "pre", "post", "delta", "included")
    missing = [column for column in required if column not in metrics.columns]
    if missing:
        raise SystemExit(f"release 级指标表缺少列：{missing}")
    if metrics.empty:
        raise SystemExit("release 级指标表没有数据行，不能计算两两差值")
    metrics["tag"] = metrics["tag"].astype(str)
    metrics["kind"] = metrics["kind"].astype(str)
    if not bool(metrics["included"].all()):
        raise SystemExit("release 级指标表存在 included=False 的行；本入口只比较主分析纳入行")
    expected = metrics_meta["summary"]
    assert isinstance(expected, dict)
    if int(expected.get("included_releases", -1)) != len(metrics):
        raise SystemExit(
            f"release 级指标表 {len(metrics)} 行与元数据 included_releases="
            f"{expected.get('included_releases')!r} 不一致"
        )
    if metrics["tag"].duplicated().any():
        raise SystemExit("release 级指标表存在重复 tag，停止计算差值")
    actual_counts = {kind: int((metrics["kind"] == kind).sum()) for kind in RELEASE_TYPES}
    expected_counts = expected.get("counts_by_kind")
    if isinstance(expected_counts, dict) and {
        kind: int(expected_counts.get(kind, -1)) for kind in RELEASE_TYPES
    } != actual_counts:
        raise SystemExit(f"release 级指标分类计数 {actual_counts} 与元数据不一致")
    delta_gap = (
        metrics["delta"].astype(float)
        - (metrics["post"].astype(float) - metrics["pre"].astype(float))
    ).abs().max()
    if float(delta_gap) > 1e-8:
        raise SystemExit(f"release 级指标存在 Δ ≠ Post − Pre（最大差 {float(delta_gap):.3e}）")

    try:
        group_summary, contrasts_core = bootstrap_inference(metrics)
        output = _format_contrast_table(contrasts_core, n_bootstrap=N_BOOTSTRAP, seed=BOOTSTRAP_SEED)
        algebra_audit = audit_contrast_table(output, group_summary)
        group_ci_difference = audit_group_ci_reproduction(group_summary, summary_table)
    except (BootstrapInputError, ValueError) as exc:
        raise SystemExit(f"两两差值/区间计算或审计失败：{exc}") from exc

    args.output.parent.mkdir(parents=True, exist_ok=True)
    output.to_csv(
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
    provenance = bootstrap_provenance()
    point_estimates: dict[str, dict[str, object]] = {}
    for row in output.itertuples(index=False):
        point_estimates[str(row.contrast)] = {
            "kind_a": str(row.kind_a),
            "kind_b": str(row.kind_b),
            "n_a": int(row.n_a),
            "n_b": int(row.n_b),
            "delta_a": _finite_or_none(row.delta_a),
            "delta_b": _finite_or_none(row.delta_b),
            "estimate": _finite_or_none(row.estimate),
            "ci_low": _finite_or_none(row.ci_low),
            "ci_high": _finite_or_none(row.ci_high),
            "ci_status": str(row.ci_status),
        }
    metadata: dict[str, object] = {
        "table": "rq3_type_contrasts",
        "stage": "D7 R3",
        "status": STATUS,
        "exploratory_only": True,
        "contains_intervals": True,
        "contains_contrasts": True,
        "inference_status": "exploratory_not_causal",
        "description": (
            "RQ3 D7 R3 三个预设类型间两两 Δ 均值差表（主对比族）：major−minor、"
            "major−patch、minor−patch，方向为前者减后者。点估计 = 两组 Δ̄ 的差"
            "（Δ_r = Post_r − Pre_r）；95% CI 为同一套按 kind 分层、release 级有放回"
            "bootstrap（seed=20261216，B=10,000）的 2.5%/97.5% 百分位。仅探索性"
            "不确定性描述，不计算 p 值，不宣称确认性显著或因果。"
        ),
        "protocol_version": "v1.3",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "generator": "python -m scripts.build_rq3_type_contrasts",
        "functions": {
            "bootstrap_inference": "analysis.rq3_release_bootstrap:bootstrap_inference",
            "compute_contrasts": "analysis.rq3_release_bootstrap:compute_contrasts",
            "stratified_bootstrap": "analysis.rq3_release_bootstrap:stratified_bootstrap",
        },
        "inputs": {
            "release_level_metrics": _input_record(
                args.metrics,
                rows=int(len(metrics)),
                releases=int(len(metrics)),
                snapshot_sha256=snapshot_hashes[0] if len(snapshot_hashes) == 1 else snapshot_hashes,
            ),
            "release_level_metrics_meta": _input_record(
                args.metrics_meta, included_releases=expected.get("included_releases")
            ),
            "release_type_summary": _input_record(
                args.summary,
                rows=int(len(summary_table)),
                note="D7 R2 组内点估计与 95% CI；本入口用同一套重采样重算并逐值核对一致后才写出对比表。",
            ),
        },
        "source_snapshot": {
            "input_windows_sha256": snapshot_hashes,
            "note": "输入快照哈希转录自 release 级指标表；完整快照/覆盖/分类器信息见 rq3_release_level_metrics_meta.json。",
        },
        "bootstrap": {
            **provenance,
            "unit": "release（每个被抽中的 release 带完整 Pre/Post/Δ 三元组）",
            "stratification": "kind（major / minor / patch），类型内各自有放回抽 n_g 个",
            "group_order": list(RELEASE_TYPES),
            "within_group_order": "release_date（UTC 升序），tag（升序）",
            "same_resampling_as_group_ci": True,
            "same_resampling_evidence": (
                "本入口一次 bootstrap_inference 产生同批 draws：组内 CI 与三组汇总表逐值"
                "重算一致，两两差值 CI 直接取同批 draws 的 Δ̄_a^(b) − Δ̄_b^(b) 百分位。"
            ),
            "group_ci_reproduction_tolerance": 1e-8,
            "degenerate": {
                "任一 n_g=0": "该组不抽；涉及它的差值点估计与 CI 均 NA；ci_status=empty_group",
                "任一 n_g=1": "差值点估计照报；涉及它的差值 CI 记 NA；ci_status=single_release，不报假窄区间",
                "两组 n_g>=2": "差值 CI 按同批 draws 的 2.5%/97.5% 经验分位数报告",
            },
        },
        "method": {
            "contrast_family": [f"{kind_a}-{kind_b}" for kind_a, kind_b in CONTRASTS],
            "direction": "前者减后者（kind_a − kind_b）；正估计表示前者 Δ̄ 更高，负估计表示更低",
            "estimand": "Δ̄_a − Δ̄_b，其中 Δ_r = Post_r − Pre_r = 发布后 8 周 ratio 均值 − 发布前 8 周 ratio 均值",
            "not_post_difference": "主对比是 Δ 的组间差，不是 Post 的组间差，也不是 P2 的总体发布效应；Post/Pre 组间差未被本表替代或报告。",
            "point_estimate": "原始完整样本的三组 Δ̄ 之差；不由 bootstrap 均值替代。",
            "interval": (
                "同一套分层 release 级 bootstrap draws 的差值：每次 b 取 Δ̄_a^(b) − Δ̄_b^(b)，"
                "取 2.5%/97.5% 经验分位数（numpy.quantile method=linear）；与组内 CI 同 seed/顺序/次数。"
            ),
            "unit": "release；n_a/n_b 是两组 release 数，不是周数或 issue 数。",
            "rounding": "CSV 浮点列写出 10 位小数；计算与区间使用未舍入的 release 级指标。",
            "no_p_values": "不计算 p 值、不做周级 t 检验、不宣称确认性显著；三项预设对比只作探索性依次报告。",
        },
        "audits": {
            **algebra_audit,
            "max_abs_group_ci_reproduction_vs_summary_csv": group_ci_difference,
            "group_ci_reproduction_tolerance": 1e-8,
            "same_resampling_as_summary_csv": True,
            "direction_definition": "estimate = delta_a − delta_b；delta_a/delta_b 与三组汇总完全一致；不是 Post 差。",
            "algebra_identity": "(major-patch) = (major-minor) + (minor-patch) 对点估计恒等；只用于核对点估计，不对 CI 端点要求可加。",
        },
        "summary": {
            "rows": int(len(output)),
            "counts_by_kind": actual_counts,
            "contrasts": point_estimates,
            "estimable_contrasts": [
                str(row.contrast)
                for row in output.itertuples(index=False)
                if str(row.ci_status) == CI_ESTIMABLE
            ],
            "all_estimable": bool((output["ci_status"] == CI_ESTIMABLE).all()),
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
        f"类型间两两 Δ 均值差与百分位 95% 区间（seed={BOOTSTRAP_SEED}，B={N_BOOTSTRAP}；"
        "主对比 = Δ̄_a − Δ̄_b）："
    )
    for row in output.itertuples(index=False):
        print(
            f"  {row.contrast:12s} {row.kind_a:5s}(n={int(row.n_a):2d}) − {row.kind_b:5s}"
            f"(n={int(row.n_b):2d})  estimate={row.estimate:+.6f}  "
            f"95% CI [{row.ci_low:+.6f}, {row.ci_high:+.6f}]  ci_status={row.ci_status}"
        )
    print(
        f"点估计与组 Δ 最大差 {algebra_audit['max_abs_point_vs_group_delta']:.3e}；"
        f"代数残差 {algebra_audit['max_abs_algebra_residual_major_patch_vs_sum']:.3e}；"
        f"与 D7 R2 汇总表区间复算最大差 {group_ci_difference:.3e}（容差 1e-8）"
    )
    print(f"已写入 {args.output}")
    print(f"已写入 {args.meta_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
