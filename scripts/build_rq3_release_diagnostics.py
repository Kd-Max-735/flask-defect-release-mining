"""生成 RQ3 真实样本的发布窗口诊断表（D4 R2）。

输入（均为已入库的 D3 产物）：
  data/processed/rq3_release_windows.csv       主分析纳入 release × 16 周底表
  data/processed/rq3_release_windows_meta.json 输入哈希、覆盖区间与样本摘要

输出（processed，入库）：
  data/processed/rq3_release_diagnostics.csv       每个纳入 release 一行
  data/processed/rq3_release_diagnostics_meta.json 输入哈希、规则、汇总与列说明

本入口只做 D4 描述性诊断，**不按重叠或低基线删样本、不改主分析 n、不估计
发布效应、不生成区间**。窗口重叠比例、贪心非重叠子集、低基线标记与覆盖
判定的定义在 ``analysis.rq3_diagnostics``；D8 R3/R4 可直接读取诊断表。
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from analysis.release_types import RELEASE_TYPES
from analysis.release_windows import (
    attach_shared_kind,
    assert_event_windows_valid,
    read_rq2_event_windows,
)
from analysis.rq3_diagnostics import (
    DIAGNOSTIC_COLUMNS,
    LOW_BASELINE_THRESHOLD,
    DiagnosticsInputError,
    diagnose_release_windows,
)
from scripts.config import PROCESSED, ROOT, bootstrap

DEFAULT_WINDOWS = PROCESSED / "rq3_release_windows.csv"
DEFAULT_WINDOWS_META = PROCESSED / "rq3_release_windows_meta.json"
DEFAULT_OUTPUT = PROCESSED / "rq3_release_diagnostics.csv"
DEFAULT_META_OUTPUT = PROCESSED / "rq3_release_diagnostics_meta.json"

COLUMN_DESCRIPTIONS = {
    "tag": "纳入主分析的正式发布标签；每 tag 一行",
    "release_date": "tag.creator_date 的 UTC 锚点，ISO 8601（Z 结尾）",
    "kind": "共享 classify_release 判定的 major / minor / patch",
    "baseline_weekly_bugs": "主基线窗 -26…-9 共 18 周的周均缺陷数（沿用底表）",
    "window_start": "事件窗口起点 anchor - 8 周（UTC，含）",
    "window_end": "事件窗口终点 anchor + 8 周（UTC，不含）",
    "required_coverage_start": "数据覆盖起点须不晚于 anchor - 26 周（UTC）",
    "required_coverage_end": "数据覆盖终点须不早于 anchor + 8 周（UTC）",
    "coverage_start_ok": "C_start <= anchor - 26 周；仅记录，不删样本",
    "coverage_end_ok": "C_end >= anchor + 8 周；仅记录，不删样本",
    "coverage_complete": "coverage_start_ok 且 coverage_end_ok",
    "window_rows": "该 tag 在窗口底表中的行数（应为 16）",
    "window_complete": "window_rows == 16 且 week_offset 集合恰为 -8…+7",
    "low_baseline": "baseline_weekly_bugs < 1.0（严格小于；=1.0 不标）；D8 R3 读取",
    "overlap_count": "O_r 的对象数：与自身以外窗口有正时长交集的其他已纳入 release 数",
    "overlaps_any": "overlap_count > 0；主重叠比例的分子按该列逐 release 计数",
    "overlap_tags": "O_r 的 tag，按 (anchor UTC, tag) 排序，以分号连接；空集为空串",
    "overlap_fraction": "E_r 与所有 O_r 窗口并集相交的时长 / 16 周；按并集计，不重复计；CSV 保留 6 位小数",
    "greedy_nonoverlap": "按 (anchor UTC 升序, tag 升序) 贪心接受的 16 周非重叠子集成员；D8 R4 读取",
    "greedy_accepted_order": "贪心接受顺序（从 1 起）；未接受为 0",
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
    coverage = payload.get("coverage")
    if not isinstance(coverage, dict):
        raise SystemExit("窗口底表元数据缺少 coverage，不能取得 C_start / C_end")
    if not coverage.get("c_start") or not coverage.get("c_end"):
        raise SystemExit("窗口底表元数据 coverage 缺少 c_start / c_end")
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="生成 RQ3 真实样本的发布窗口诊断表")
    parser.add_argument("--windows", type=Path, default=DEFAULT_WINDOWS)
    parser.add_argument("--windows-meta", type=Path, default=DEFAULT_WINDOWS_META)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--meta-output", type=Path, default=DEFAULT_META_OUTPUT)
    args = parser.parse_args()

    bootstrap()
    for label, path in (
        ("D3 窗口底表", args.windows),
        ("D3 窗口底表元数据", args.windows_meta),
    ):
        if not path.exists():
            raise SystemExit(f"缺少{label} {path}，D4 R2 需要 D3 已生成的真实底表；不能用示例数代替")

    windows_meta = _load_windows_meta(args.windows_meta)
    coverage = windows_meta["coverage"]
    assert isinstance(coverage, dict)
    coverage_start = str(coverage["c_start"])
    coverage_end = str(coverage["c_end"])

    raw_windows = read_rq2_event_windows(args.windows)
    windows = attach_shared_kind(raw_windows)
    if not bool(windows["kind_agrees"].all()):
        raise SystemExit("窗口底表的 kind 与共享分类器不一致，停止生成诊断表")
    assert_event_windows_valid(windows)

    try:
        diagnostics = diagnose_release_windows(
            windows,
            coverage_start=coverage_start,
            coverage_end=coverage_end,
        )
    except DiagnosticsInputError as exc:
        raise SystemExit(f"窗口诊断失败：{exc}") from exc

    input_tags = set(windows["tag"].astype(str))
    output_tags = set(diagnostics["tag"].astype(str))
    expected = windows_meta.get("summary")
    if not isinstance(expected, dict):
        raise SystemExit("窗口底表元数据缺少 summary，无法核对诊断样本数")
    if output_tags != input_tags or len(diagnostics) != windows["tag"].nunique():
        raise SystemExit(
            f"诊断必须与底表一一对应（底表 {len(input_tags)} 个 tag，诊断 {len(diagnostics)} 行）；"
            "本入口不得删除或新增样本"
        )
    if int(expected.get("included_releases", -1)) != len(diagnostics):
        raise SystemExit(
            f"诊断 release 数 {len(diagnostics)} 与窗口元数据 included_releases="
            f"{expected.get('included_releases')!r} 不一致"
        )
    if int(expected.get("window_rows", -1)) != len(windows):
        raise SystemExit(
            f"窗口底表 {len(windows)} 行与窗口元数据 window_rows="
            f"{expected.get('window_rows')!r} 不一致"
        )
    if len(windows) != len(diagnostics) * 16:
        # 这里只报告事实；window_complete 会逐行保留任何缺失，供调查与 D8 使用。
        print(
            f"提醒：底表 {len(windows)} 行不是诊断 release 数 ×16；"
            "仍然只记录 window_complete，不在这里删样本。"
        )

    out = diagnostics.copy()
    for column in (
        "release_date",
        "window_start",
        "window_end",
        "required_coverage_start",
        "required_coverage_end",
    ):
        out[column] = out[column].dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    out["overlap_fraction"] = out["overlap_fraction"].round(6)
    out = out.loc[:, list(DIAGNOSTIC_COLUMNS)]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(args.output, index=False, encoding="utf-8-sig", lineterminator="\n")

    n_releases = len(diagnostics)
    overlaps_any_count = int(diagnostics["overlaps_any"].sum())
    low_baseline_count = int(diagnostics["low_baseline"].sum())
    greedy_count = int(diagnostics["greedy_nonoverlap"].sum())
    coverage_incomplete_tags = diagnostics.loc[
        ~diagnostics["coverage_complete"], "tag"
    ].tolist()
    window_incomplete_tags = diagnostics.loc[
        ~diagnostics["window_complete"], "tag"
    ].tolist()

    summary: dict[str, object] = {
        "releases": n_releases,
        "window_rows": int(len(windows)),
        "overlaps_any_count": overlaps_any_count,
        "overlaps_any_proportion": overlaps_any_count / n_releases if n_releases else None,
        "overlap_count_mean": float(diagnostics["overlap_count"].mean()) if n_releases else None,
        "overlap_fraction_mean": float(diagnostics["overlap_fraction"].mean()) if n_releases else None,
        "overlap_fraction_max": float(diagnostics["overlap_fraction"].max()) if n_releases else None,
        "low_baseline_count": low_baseline_count,
        "low_baseline_proportion": low_baseline_count / n_releases if n_releases else None,
        "greedy_nonoverlap_count": greedy_count,
        "coverage_complete_count": int(diagnostics["coverage_complete"].sum()),
        "coverage_incomplete_tags": coverage_incomplete_tags,
        "window_complete_count": int(diagnostics["window_complete"].sum()),
        "window_incomplete_tags": window_incomplete_tags,
        "counts_by_kind": {
            kind: {
                "releases": int((diagnostics["kind"] == kind).sum()),
                "overlaps_any": int(
                    diagnostics.loc[diagnostics["kind"] == kind, "overlaps_any"].sum()
                ),
                "low_baseline": int(
                    diagnostics.loc[diagnostics["kind"] == kind, "low_baseline"].sum()
                ),
                "greedy_nonoverlap": int(
                    diagnostics.loc[diagnostics["kind"] == kind, "greedy_nonoverlap"].sum()
                ),
            }
            for kind in RELEASE_TYPES
        },
        "overlapping_tags": diagnostics.loc[diagnostics["overlaps_any"], "tag"].tolist(),
        "low_baseline_tags": diagnostics.loc[diagnostics["low_baseline"], "tag"].tolist(),
        "greedy_nonoverlap_tags": diagnostics.loc[
            diagnostics["greedy_nonoverlap"], "tag"
        ].tolist(),
        "not_selected_by_greedy_tags": diagnostics.loc[
            ~diagnostics["greedy_nonoverlap"], "tag"
        ].tolist(),
        "sample_policy": {
            "diagnostic_only": True,
            "rows_removed": 0,
            "main_analysis_sample_changed": False,
            "note": "重叠、低基线与覆盖均只作诊断；主分析仍保留底表全部纳入 release。",
        },
        "counts_note": "贪心非重叠子集与 D8 R3 的低基线筛选是不同敏感性口径，二者可以交叠。",
    }

    metadata: dict[str, object] = {
        "table": "rq3_release_diagnostics",
        "description": (
            "RQ3 D4 发布窗口诊断：每个主分析纳入 release 一行；仅描述窗口重叠、"
            "贪心非重叠子集、低基线与数据覆盖，不删除样本、不报告发布效应。"
        ),
        "protocol_version": "v1.3",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "generator": "python -m scripts.build_rq3_release_diagnostics",
        "inputs": {
            "release_windows": _input_record(
                args.windows, rows=int(len(windows)), releases=int(windows["tag"].nunique())
            ),
            "release_windows_meta": _input_record(
                args.windows_meta, included_releases=expected.get("included_releases")
            ),
        },
        "coverage": coverage,
        "rules": {
            "event_window": "E_r = [anchor - 8 周, anchor + 8 周)，UTC 左闭右开，长度 16 周。",
            "overlap": "仅当 E_s ∩ E_r 具有正时长才记 s∈O_r；s≠r；首尾恰好相接不算。",
            "overlap_fraction": (
                "duration(E_r ∩ union_{s∈O_r} E_s) / duration(E_r)；按并集避免重复计时。"
            ),
            "main_overlap_proportion": "overlaps_any 为真的 release 数 / 全部纳入 release 数。",
            "greedy_nonoverlap": (
                "只在纳入集合 M 上按 (release_date UTC 升序, tag 升序) 考察；"
                "与全部已接受窗口均无正时长交集才接受；边界相接允许；不按类型分别贪心。"
            ),
            "low_baseline": f"baseline_weekly_bugs < {LOW_BASELINE_THRESHOLD}（严格小于；等于 1.0 不标）。",
            "coverage": "C_start <= anchor - 26 周 且 C_end >= anchor + 8 周。",
            "window_complete": "每个 tag 恰有 16 行且 week_offset 集合为 -8…+7。",
            "rounding": "CSV 的 overlap_fraction 保留 6 位小数；其余数值沿用底表或整数计数。",
        },
        "summary": summary,
        "columns": COLUMN_DESCRIPTIONS,
    }
    args.meta_output.parent.mkdir(parents=True, exist_ok=True)
    args.meta_output.write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    print(f"诊断 release {n_releases} 个，窗口行 {len(windows)} 行（与底表一一对应，未删样本）")
    print(
        f"有任一窗口重叠 {overlaps_any_count}/{n_releases}"
        f"（{overlaps_any_count / n_releases:.2%}）；"
        f"低基线 {low_baseline_count}/{n_releases}（{low_baseline_count / n_releases:.2%}）；"
        f"贪心非重叠子集 {greedy_count}/{n_releases}"
    )
    print(
        "贪心子集按类型："
        + str(
            {
                kind: summary["counts_by_kind"][kind]["greedy_nonoverlap"]
                for kind in RELEASE_TYPES
            }
        )
    )
    print(
        f"覆盖完整 {summary['coverage_complete_count']}/{n_releases}；"
        f"窗口结构完整 {summary['window_complete_count']}/{n_releases}"
    )
    print(f"已写入 {args.output}")
    print(f"已写入 {args.meta_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
