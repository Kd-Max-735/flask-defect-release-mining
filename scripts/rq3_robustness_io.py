"""D8 稳健性脚本共用的小工具：哈希、路径、CSV 写出与主指标输入校验。

不是命令行入口；只服务 ``scripts/build_rq3_*robust*.py``，避免五个脚本各写
一份哈希/校验逻辑。不读网络、不修改任何输入文件。
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import pandas as pd

from analysis.release_types import RELEASE_TYPES
from scripts.config import ROOT

MAIN_METRICS_REQUIRED_COLUMNS = (
    "tag",
    "kind",
    "release_date",
    "baseline_weekly_bugs",
    "pre",
    "post",
    "delta",
    "included",
)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def display_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return str(path)


def input_record(path: Path, **extra: object) -> dict[str, object]:
    record: dict[str, object] = {
        "path": display_path(path),
        "sha256": sha256(path),
        "bytes": path.stat().st_size,
    }
    record.update(extra)
    return record


def finite_or_none(value: object) -> float | None:
    number = float(value)
    return number if math.isfinite(number) else None


def write_csv(frame: pd.DataFrame, path: Path, *, float_format: str = "%.10f") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(
        path,
        index=False,
        encoding="utf-8-sig",
        lineterminator="\n",
        float_format=float_format,
    )


def write_json(payload: dict[str, object], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    path.write_bytes(text.encode("utf-8"))


def load_main_metrics(metrics_path: Path, meta_path: Path) -> tuple[pd.DataFrame, dict[str, object]]:
    """读取 D6 R1 release 级主指标并核对列、included 标记、计数与 Δ 恒等式。"""

    for label, path in (("release 级指标表", metrics_path), ("release 级指标元数据", meta_path)):
        if not path.exists():
            raise SystemExit(f"缺少{label} {path}，D8 稳健性必须基于 D6 R1 真实产物")
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"无法读取 release 级指标元数据 {meta_path}：{exc}") from exc
    if not isinstance(meta, dict) or not isinstance(meta.get("summary"), dict):
        raise SystemExit("release 级指标元数据顶层须为对象且含 summary")
    try:
        metrics = pd.read_csv(metrics_path, encoding="utf-8-sig")
    except Exception as exc:  # noqa: BLE001 - 原样回报读取错误
        raise SystemExit(f"无法读取 release 级指标表 {metrics_path}：{exc}") from exc
    missing = [column for column in MAIN_METRICS_REQUIRED_COLUMNS if column not in metrics.columns]
    if missing:
        raise SystemExit(f"release 级指标表缺少列：{missing}")
    if metrics.empty:
        raise SystemExit("release 级指标表没有数据行，不能计算稳健性")
    metrics["tag"] = metrics["tag"].astype(str)
    metrics["kind"] = metrics["kind"].astype(str)
    if not bool(metrics["included"].astype(bool).all()):
        raise SystemExit("release 级指标表存在 included=False 的行；D8 从主分析纳入集合出发")
    expected = meta["summary"]
    assert isinstance(expected, dict)
    if int(expected.get("included_releases", -1)) != len(metrics):
        raise SystemExit(
            f"release 级指标表 {len(metrics)} 行与元数据 included_releases="
            f"{expected.get('included_releases')!r} 不一致"
        )
    if metrics["tag"].duplicated().any():
        raise SystemExit("release 级指标表存在重复 tag")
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
    return metrics, meta
