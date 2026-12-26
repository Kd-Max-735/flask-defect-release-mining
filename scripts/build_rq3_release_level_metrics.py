"""生成 RQ3 真实样本的 release 级 Pre/Post/Δ 指标表（D6 R1）。

输入（已入库的 D3 产物）：
  data/processed/rq3_release_windows.csv       主分析纳入 release × 16 周底表
  data/processed/rq3_release_windows_meta.json 输入哈希、快照摘要与纳入计数

输出（processed，入库）：
  data/processed/rq3_release_level_metrics.csv       每个纳入 release 一行
  data/processed/rq3_release_level_metrics_meta.json 输入/快照、规则、列说明与核对结果

本入口只把 D5 的纯函数接到真实窗口底表：对每个已纳入主分析的 release 计算
``Pre``（-8…-1 八个周桶 ratio 的均值）、``Post``（0…+7）与 ``Δ = Post − Pre``。
ratio 使用未提前舍入的 ``bug_count / baseline_weekly_bugs``；本入口不重做
纳入/排除、不改底表、不生成区间或两两对比（D7 另行计算）。
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from analysis.release_types import RELEASE_TYPES
from analysis.release_windows import (
    BASELINE_BUCKETS,
    EXPECTED_OFFSETS,
    attach_shared_kind,
    assert_event_windows_valid,
    read_rq2_event_windows,
)
from analysis.rq3_release_metrics import (
    METRIC_COLUMNS,
    POST_OFFSETS,
    PRE_OFFSETS,
    release_level_metrics,
)
from scripts.config import PROCESSED, ROOT, bootstrap

DEFAULT_WINDOWS = PROCESSED / "rq3_release_windows.csv"
DEFAULT_WINDOWS_META = PROCESSED / "rq3_release_windows_meta.json"
DEFAULT_OUTPUT = PROCESSED / "rq3_release_level_metrics.csv"
DEFAULT_META_OUTPUT = PROCESSED / "rq3_release_level_metrics_meta.json"

SNAPSHOT_COLUMN = "input_snapshot_sha256"
#: release 级派生表的列顺序：纯函数七列 + 纳入标记 + 输入快照哈希。
OUTPUT_COLUMNS = (*METRIC_COLUMNS, "included", SNAPSHOT_COLUMN)

COLUMN_DESCRIPTIONS = {
    "tag": "纳入主分析的正式发布标签；每 tag 一行，唯一",
    "release_date": "tag.creator_date 的 UTC 锚点，ISO 8601（Z 结尾）",
    "kind": "共享 classify_release 判定的 major / minor / patch",
    "baseline_weekly_bugs": "主基线窗 -26…-9 共 18 个周桶的周均缺陷数（沿用底表）",
    "pre": "Pre_r = (-8…-1) 八个周桶 ratio 的等权算术平均；计算不舍入",
    "post": "Post_r = (0…+7) 八个周桶 ratio 的等权算术平均；计算不舍入",
    "delta": "Δ_r = Post_r − Pre_r，单位为相对基线周均缺陷上报量的比值差",
    "included": "主分析纳入标记；本表只收 D3 已纳入 release，每行均为 True",
    SNAPSHOT_COLUMN: "输入快照 rq3_release_windows.csv 的完整 SHA-256（每行重复，便于单表追溯）",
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


def _load_windows_meta(path: Path) -> dict[str, object]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"无法读取窗口底表元数据 {path}：{exc}") from exc
    if not isinstance(payload, dict):
        raise SystemExit(f"窗口底表元数据顶层必须是对象：{path}")
    if not isinstance(payload.get("summary"), dict):
        raise SystemExit("窗口底表元数据缺少 summary，无法核对纳入 release 数与类型计数")
    return payload


def build_release_level_table(windows, snapshot_sha256: str):
    """调用 D5 纯函数计算真实/样例窗口的 release 级指标并附加纳入标记与快照哈希。"""

    if not isinstance(snapshot_sha256, str) or len(snapshot_sha256) != 64:
        raise ValueError("snapshot_sha256 必须是 64 位十六进制 SHA-256 字符串")
    metrics = release_level_metrics(windows)
    result = metrics.copy()
    result["included"] = True
    result[SNAPSHOT_COLUMN] = snapshot_sha256
    return result.loc[:, list(OUTPUT_COLUMNS)].reset_index(drop=True)


def audit_against_windows(metrics, windows) -> float:
    """不调用纯函数、直接从周级计数/基线重算 Pre/Post/Δ，返回最大绝对差。"""

    frame = windows.loc[:, ["tag", "week_offset", "bug_count", "baseline_weekly_bugs"]].copy()
    frame["_ratio"] = frame["bug_count"].astype("float64") / frame[
        "baseline_weekly_bugs"
    ].astype("float64")
    pre = frame.loc[frame["week_offset"] < 0].groupby("tag")["_ratio"].mean()
    post = frame.loc[frame["week_offset"] >= 0].groupby("tag")["_ratio"].mean()
    expected = {
        "pre": pre,
        "post": post,
        "delta": post - pre,
    }
    max_difference = 0.0
    for row in metrics.itertuples(index=False):
        for metric in ("pre", "post", "delta"):
            difference = abs(float(getattr(row, metric)) - float(expected[metric].loc[row.tag]))
            max_difference = max(max_difference, difference)
    if max_difference > 1e-12:
        raise ValueError(
            f"独立复算与 release 级指标最大绝对差 {max_difference:.3e} 超过 1e-12，停止写出"
        )
    return max_difference


def _source_snapshot(windows_meta: dict[str, object]) -> dict[str, object]:
    inputs = windows_meta.get("inputs")
    inputs = inputs if isinstance(inputs, dict) else {}
    manifest = inputs.get("snapshot_manifest")
    manifest = manifest if isinstance(manifest, dict) else {}
    issues_info = manifest.get("issues")
    issues_info = issues_info if isinstance(issues_info, dict) else {}
    git_info = manifest.get("git")
    git_info = git_info if isinstance(git_info, dict) else {}
    return {
        "snapshot_manifest": {
            "path": manifest.get("path"),
            "sha256": manifest.get("sha256"),
            "bytes": manifest.get("bytes"),
        },
        "issues_snapshot": {
            "issues": issues_info.get("issues"),
            "pull_requests": issues_info.get("pull_requests"),
            "first_created_at": issues_info.get("first_created_at"),
            "last_created_at": issues_info.get("last_created_at"),
            "collected_at": issues_info.get("collected_at"),
        },
        "upstream_git": {
            "remote": git_info.get("remote"),
            "head_sha": git_info.get("head_sha"),
            "head_describe": git_info.get("head_describe"),
            "tag_count": git_info.get("tag_count"),
        },
        "coverage": windows_meta.get("coverage"),
        "classification": windows_meta.get("classification"),
        "is_bug_rule": windows_meta.get("is_bug_rule"),
        "note": "输入快照信息转录自 rq3_release_windows_meta.json；本表不另采数据。",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成 RQ3 真实样本的 release 级 Pre/Post/Δ 指标表")
    parser.add_argument("--windows", type=Path, default=DEFAULT_WINDOWS)
    parser.add_argument("--windows-meta", type=Path, default=DEFAULT_WINDOWS_META)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--meta-output", type=Path, default=DEFAULT_META_OUTPUT)
    args = parser.parse_args(argv)

    bootstrap()
    for label, path in (
        ("D3 窗口底表", args.windows),
        ("D3 窗口底表元数据", args.windows_meta),
    ):
        if not path.exists():
            raise SystemExit(
                f"缺少{label} {path}，D6 R1 需要 D3 已生成的真实底表；不能用示例数代替"
            )

    windows_meta = _load_windows_meta(args.windows_meta)
    snapshot_sha256 = _sha256(args.windows)

    try:
        raw_windows = read_rq2_event_windows(args.windows)
        windows = attach_shared_kind(raw_windows)
        if not bool(windows["kind_agrees"].all()):
            raise SystemExit("窗口底表的 kind 与共享分类器不一致，停止生成 release 级指标")
        assert_event_windows_valid(windows)
        metrics = build_release_level_table(windows, snapshot_sha256)
        audit_max_difference = audit_against_windows(metrics, windows)
    except ValueError as exc:
        raise SystemExit(f"release 级指标计算失败：{exc}") from exc

    expected = windows_meta["summary"]
    assert isinstance(expected, dict)
    if int(expected.get("included_releases", -1)) != len(metrics):
        raise SystemExit(
            f"release 级指标 {len(metrics)} 行与窗口元数据 included_releases="
            f"{expected.get('included_releases')!r} 不一致"
        )
    if int(expected.get("window_rows", -1)) != len(windows):
        raise SystemExit(
            f"窗口底表 {len(windows)} 行与窗口元数据 window_rows="
            f"{expected.get('window_rows')!r} 不一致"
        )
    if len(metrics) != int(windows["tag"].nunique()) or len(windows) != len(metrics) * 16:
        raise SystemExit(
            f"release 级指标必须与底表 release 一一对应：底表 {len(windows)} 行 / "
            f"{windows['tag'].nunique()} 个 tag，指标 {len(metrics)} 行"
        )
    if not bool(metrics["included"].all()):
        raise SystemExit("release 级指标存在 included=False 的行，停止写出")

    actual_counts = {
        kind: int((metrics["kind"] == kind).sum()) for kind in RELEASE_TYPES
    }
    expected_counts = expected.get("counts_by_kind")
    if isinstance(expected_counts, dict) and {
        kind: int(expected_counts.get(kind, -1)) for kind in RELEASE_TYPES
    } != actual_counts:
        raise SystemExit(
            f"release 级指标分类计数 {actual_counts} 与窗口元数据 counts_by_kind="
            f"{expected_counts!r} 不一致"
        )

    out = metrics.copy()
    out["release_date"] = out["release_date"].dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    out = out.loc[:, list(OUTPUT_COLUMNS)]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(
        args.output,
        index=False,
        encoding="utf-8-sig",
        lineterminator="\n",
        float_format="%.10f",
    )

    exclusions = windows_meta.get("exclusions", [])
    if not isinstance(exclusions, list):
        exclusions = []
    metadata: dict[str, object] = {
        "table": "rq3_release_level_metrics",
        "stage": "D6 R1",
        "description": (
            "RQ3 D6 release 级指标：对 D3 主分析纳入的每个正式 release 计算 "
            "Pre/Post/Δ（描述性点估计；尚无区间、两两对比或推断）。"
        ),
        "status": "descriptive_point_estimates",
        "contains_intervals": False,
        "protocol_version": "v1.3",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "generator": "python -m scripts.build_rq3_release_level_metrics",
        "functions": {
            "release_level_metrics": "analysis.rq3_release_metrics:release_level_metrics",
            "contract": "analysis.rq3_release_metrics（D5 纯函数，未改口径）",
        },
        "inputs": {
            "release_windows": _input_record(
                args.windows, rows=int(len(windows)), releases=int(len(metrics))
            ),
            "release_windows_meta": _input_record(
                args.windows_meta, included_releases=expected.get("included_releases")
            ),
        },
        "source_snapshot": _source_snapshot(windows_meta),
        "inclusion": {
            "unit": "release",
            "row_level_flag": "included",
            "all_rows_included": bool(metrics["included"].all()),
            "included_releases": int(len(metrics)),
            "excluded_releases": int(expected.get("excluded_releases", len(exclusions))),
            "exclusions_from_source_meta": exclusions,
            "baseline_nonpositive_count": expected.get("baseline_nonpositive_count"),
            "baseline_lt_1_count": expected.get("baseline_lt_1_count"),
            "handling": (
                "rq3_release_windows.csv 只含通过 D3 C1–C6 的主分析纳入 release；"
                "不完整窗口与零/负基线等由 D3 逐条留痕排除，本入口不重新纳入、不静默删除。"
                "低基线（<1）与窗口重叠不是排除理由，主口径保留全部纳入 release。"
            ),
        },
        "method": {
            "ratio": (
                "ratio[r,k] = bug_count[r,k] / baseline_weekly_bugs[r]；计算前不舍入"
                "（输入 ratio 列仅按协议 3 位小数舍入容差交叉校验，不直接信任）。"
            ),
            "pre": "Pre_r = (1/8) × Σ_{k∈-8…-1} ratio[r,k]",
            "post": "Post_r = (1/8) × Σ_{k∈0…+7} ratio[r,k]",
            "delta": "Δ_r = Post_r − Pre_r",
            "pre_offsets": list(PRE_OFFSETS),
            "post_offsets": list(POST_OFFSETS),
            "event_offsets": list(EXPECTED_OFFSETS),
            "baseline_buckets": BASELINE_BUCKETS,
            "ordering": "按 (release_date UTC 升序, tag 升序) 每个 release 一行。",
            "rounding": (
                "CSV 浮点列写出 10 位小数；计算与独立复核使用未舍入值，展示层才四舍五入。"
            ),
        },
        "summary": {
            "rows": int(len(metrics)),
            "included_releases": int(len(metrics)),
            "counts_by_kind": actual_counts,
            "all_included_flag_true": bool(metrics["included"].all()),
            "audit_max_abs_difference_vs_windows": audit_max_difference,
            "audit_rule": "直接从周级 bug_count / baseline_weekly_bugs 分组重算 Pre/Post/Δ，最大绝对差须 ≤ 1e-12。",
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
        f"release 级指标 {len(metrics)} 行（每个纳入 release 一行）："
        + "，".join(f"{kind} {actual_counts[kind]}" for kind in RELEASE_TYPES)
    )
    print(f"独立复算最大绝对差：{audit_max_difference:.3e}（阈值 1e-12）")
    print(f"已写入 {args.output}")
    print(f"已写入 {args.meta_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
