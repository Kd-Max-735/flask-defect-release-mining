"""生成 RQ3 发布类型事件窗口底表（D3 R3）。

输入（本地冻结快照；原始数据不入 Git）：
  data/processed/rq2_event_windows.csv       P2 的总体事件窗口表（读取契约见
                                              analysis.release_windows）
  data/processed/issues.csv                  P1/P2 的规范化 issue 表（独立对账用）
  data/processed/rq3_release_inventory.csv  D2 的 60 个正式发布清单（共享 kind）
  data/raw/MANIFEST.json                     观测覆盖元数据（issues.first_created_at
                                             与 issues.collected_at）

输出（processed，入库）：
  data/processed/rq3_release_windows.csv
      仅纳入主分析的 release × 16 个周桶，列：
      tag, release_date, kind, week_offset, bug_count, baseline_weekly_bugs, ratio
      其中 kind 一律来自共享 analysis.release_types.classify_release。
  data/processed/rq3_release_windows_meta.json
      输入哈希、覆盖区间、纳入/排除名单与原因、三类样本数、分类改判、对账结果。

本脚本**只读取与校验** P2 的逐周计数，不重新生成 P2 总体结果；独立重算
``reconcile_with_issues`` 只用于核验并在不一致时失败，不会悄悄改写输入。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from analysis.release_types import RELEASE_TYPES  # noqa: E402
from analysis.release_windows import (  # noqa: E402
    BASELINE_BUCKETS,
    BASELINE_WEEKS,
    EXPECTED_OFFSETS,
    WINDOW_WEEKS,
    EventWindowContractError,
    attach_shared_kind,
    assert_event_windows_valid,
    read_rq2_event_windows,
    reconcile_with_issues,
)
from scripts.config import PROCESSED, RAW, ROOT, bootstrap  # noqa: E402

ANALYSIS_START = pd.Timestamp("2015-01-01T00:00:00Z")
WINDOW_COLUMNS = [
    "tag",
    "release_date",
    "kind",
    "week_offset",
    "bug_count",
    "baseline_weekly_bugs",
    "ratio",
]
COLUMN_DESCRIPTIONS = {
    "tag": "共享 RELEASE_TAG_RE 的正式发布标签；每 tag 16 行",
    "release_date": "tag.creator_date 的 UTC 锚点，ISO 8601（Z 结尾）",
    "kind": "共享 analysis.release_types.classify_release 判定的 major / minor / patch",
    "week_offset": "相对发布锚点的周偏移，-8…+7 共 16 个 UTC 半开周桶",
    "bug_count": "该周桶内 kind == issue 且 is_bug 为真的 issue 数（不含 PR）",
    "baseline_weekly_bugs": "基线窗 -26…-9 共 18 周的周均缺陷数（取自 P2 窗口表）",
    "ratio": "bug_count / baseline_weekly_bugs（取自 P2 窗口表；基线为 0 时为空）",
}

DEFAULT_WINDOWS = PROCESSED / "rq2_event_windows.csv"
DEFAULT_INVENTORY = PROCESSED / "rq3_release_inventory.csv"
DEFAULT_ISSUES = PROCESSED / "issues.csv"
DEFAULT_OUTPUT = PROCESSED / "rq3_release_windows.csv"
DEFAULT_META_OUTPUT = PROCESSED / "rq3_release_windows_meta.json"
DEFAULT_MANIFEST = ROOT / "MANIFEST.json"


@dataclass(frozen=True)
class EligibilityReport:
    """候选 release 的纳入/排除决定（可被测试直接检查）。"""

    candidates: tuple[str, ...]
    included: tuple[str, ...]
    exclusions: tuple[dict[str, object], ...]
    background: tuple[dict[str, object], ...]


def _as_utc_timestamp(value: object, *, label: str) -> pd.Timestamp:
    timestamp = pd.Timestamp(value)
    if pd.isna(timestamp):
        raise EventWindowContractError(f"{label} 缺失，不能用于覆盖判定")
    if timestamp.tzinfo is None:
        raise EventWindowContractError(f"{label} 无时区，不能擅自当作 UTC：{value!r}")
    return timestamp.tz_convert("UTC")


def _iso_z(timestamp: pd.Timestamp) -> str:
    return timestamp.tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")


def select_included_windows(
    inventory: pd.DataFrame,
    windows: pd.DataFrame,
    *,
    coverage_start: pd.Timestamp,
    coverage_end: pd.Timestamp,
) -> tuple[pd.DataFrame, EligibilityReport]:
    """按协议 §3.7 的 C1–C6 选出纳入主分析的窗口，并逐条记录所有排除原因。

    ``windows`` 是已通过 :func:`read_rq2_event_windows` 并
    :func:`attach_shared_kind`（共享 kind）的窗口表；``inventory`` 是 D2 的正式
    发布清单。覆盖作为显式参数传入，``C_start`` / ``C_end`` 的来源记入 meta。
    """

    for column in ("tag", "release_date", "kind"):
        if column not in inventory.columns:
            raise EventWindowContractError(f"发布清单缺少必需列：{column}")
        if column not in windows.columns:
            raise EventWindowContractError(f"窗口表缺少必需列：{column}")
    if inventory["tag"].duplicated().any():
        raise EventWindowContractError("发布清单 tag 必须唯一")
    if coverage_start.tzinfo is None or coverage_end.tzinfo is None:
        raise EventWindowContractError("覆盖区间必须是带时区的 UTC 时间")
    coverage_start = coverage_start.tz_convert("UTC")
    coverage_end = coverage_end.tz_convert("UTC")

    inventory = inventory.copy()
    inventory["release_date"] = pd.to_datetime(inventory["release_date"], utc=True, errors="raise")
    inventory["tag"] = inventory["tag"].astype(str)

    unknown_window_tags = sorted(set(windows["tag"].astype(str)) - set(inventory["tag"]))
    if unknown_window_tags:
        raise EventWindowContractError(
            f"P2 窗口表含发布清单之外的 tag，不能对账：{unknown_window_tags}"
        )

    background: list[dict[str, object]] = []
    exclusions: list[dict[str, object]] = []
    included: list[str] = []
    candidates: list[str] = []

    for row in inventory.itertuples(index=False):
        tag = str(row.tag)
        anchor = row.release_date
        if anchor < ANALYSIS_START:
            background.append(
                {
                    "tag": tag,
                    "release_date": _iso_z(anchor),
                    "kind": str(row.kind),
                    "reason": "before_2015_background",
                }
            )
            continue
        candidates.append(tag)
        group = windows[windows["tag"].astype(str) == tag]
        reasons: list[dict[str, str]] = []
        if group.empty:
            reasons.append(
                {"code": "window_rows_incomplete", "detail": "P2 窗口表没有该 tag 的 16 个周桶行"}
            )
        else:
            offsets = sorted(int(value) for value in group["week_offset"].tolist())
            if offsets != list(EXPECTED_OFFSETS) or len(group) != len(EXPECTED_OFFSETS):
                reasons.append(
                    {
                        "code": "window_rows_incomplete",
                        "detail": f"窗口应恰有 {list(EXPECTED_OFFSETS)}；实际 {offsets}",
                    }
                )
            baselines = pd.to_numeric(group["baseline_weekly_bugs"], errors="coerce").dropna()
            if baselines.empty or bool((baselines <= 0).any()):
                reasons.append(
                    {
                        "code": "baseline_nonpositive",
                        "detail": f"baseline_weekly_bugs={sorted(set(baselines.tolist()))}，"
                        "基线不大于 0 时不定义 ratio",
                    }
                )
            group_anchor = pd.to_datetime(group["release_date"], utc=True).iloc[0]
            if group_anchor != anchor:
                reasons.append(
                    {
                        "code": "invalid_or_missing_anchor",
                        "detail": f"窗口表 release_date={_iso_z(group_anchor)} 与清单 "
                        f"release_date={_iso_z(anchor)} 不一致",
                    }
                )
            covered_start = coverage_start <= anchor - pd.Timedelta(weeks=BASELINE_WEEKS)
            covered_end = coverage_end >= anchor + pd.Timedelta(weeks=WINDOW_WEEKS)
            if not (covered_start and covered_end):
                reasons.append(
                    {
                        "code": "coverage_incomplete",
                        "detail": f"需 C_start <= {_iso_z(anchor - pd.Timedelta(weeks=BASELINE_WEEKS))} "
                        f"且 C_end >= {_iso_z(anchor + pd.Timedelta(weeks=WINDOW_WEEKS))}；"
                        f"实际 C_start={_iso_z(coverage_start)}, C_end={_iso_z(coverage_end)}",
                    }
                )
        if reasons:
            exclusions.append(
                {
                    "tag": tag,
                    "release_date": _iso_z(anchor),
                    "kind": str(row.kind),
                    "anchor": _iso_z(anchor),
                    "reasons": reasons,
                }
            )
        else:
            included.append(tag)

    included_set = set(included)
    included_windows = windows[windows["tag"].astype(str).isin(included_set)].copy()
    included_windows["week_offset"] = included_windows["week_offset"].astype("int64")
    included_windows = included_windows.sort_values(
        ["release_date", "tag", "week_offset"], kind="mergesort"
    ).reset_index(drop=True)
    report = EligibilityReport(
        candidates=tuple(candidates),
        included=tuple(included),
        exclusions=tuple(exclusions),
        background=tuple(background),
    )
    return included_windows, report


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _input_record(path: Path, **extra: object) -> dict[str, object]:
    try:
        display = path.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        display = str(path)
    record: dict[str, object] = {
        "path": display,
        "sha256": _sha256(path),
        "bytes": path.stat().st_size,
    }
    record.update(extra)
    return record


def _load_manifest(path: Path) -> dict[str, object]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise EventWindowContractError(f"无法读取快照 MANIFEST：{path}：{exc}") from exc
    if not isinstance(payload, dict):
        raise EventWindowContractError(f"MANIFEST 顶层必须是对象：{path}")
    return payload


def _preview(values: list[str], limit: int = 5) -> str:
    if len(values) <= limit:
        return "、".join(values)
    return "、".join(values[:limit]) + f" 等 {len(values)} 个"


def main() -> int:
    parser = argparse.ArgumentParser(description="生成 RQ3 发布类型事件窗口底表")
    parser.add_argument("--windows", type=Path, default=DEFAULT_WINDOWS)
    parser.add_argument("--inventory", type=Path, default=DEFAULT_INVENTORY)
    parser.add_argument("--issues", type=Path, default=DEFAULT_ISSUES)
    parser.add_argument(
        "--manifest",
        type=Path,
        default=DEFAULT_MANIFEST,
        help="公开冻结清单（默认根 MANIFEST.json）；也兼容旧 data/raw/MANIFEST.json 的 issues 结构",
    )
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--meta-output", type=Path, default=DEFAULT_META_OUTPUT)
    args = parser.parse_args()

    bootstrap()
    for label, path in (
        ("P2 事件窗口表", args.windows),
        ("D2 发布清单", args.inventory),
        ("issues 表", args.issues),
        ("快照 MANIFEST", args.manifest),
    ):
        if not path.exists():
            raise SystemExit(f"缺少{label} {path}，D3 R3 需要真实冻结输入；不能用示例数代替")

    raw_windows = read_rq2_event_windows(args.windows)
    windows = attach_shared_kind(raw_windows)
    assert_event_windows_valid(windows)

    inventory = pd.read_csv(args.inventory, encoding="utf-8-sig")
    issues = pd.read_csv(args.issues, encoding="utf-8-sig")
    manifest = _load_manifest(args.manifest)
    issues_meta = manifest.get("issues")
    if not isinstance(issues_meta, dict) and isinstance(manifest.get("coverage"), dict):
        coverage_meta = manifest["coverage"]
        if {"C_start", "C_end"}.issubset(coverage_meta):
            counts = manifest.get("counts") if isinstance(manifest.get("counts"), dict) else {}
            issues_meta = {
                "first_created_at": coverage_meta["C_start"],
                "collected_at": coverage_meta["C_end"],
                "issues": counts.get("issues"),
                "pull_requests": counts.get("pull_requests"),
                "coverage_derivation": coverage_meta.get("derived_from"),
            }
    if not isinstance(issues_meta, dict):
        raise SystemExit(
            "快照 MANIFEST 缺少 issues/coverage 元数据（first_created_at / collected_at），"
            "不能用文件最后修改时间猜覆盖区间"
        )
    try:
        c_start_raw = issues_meta.get("first_created_at", issues_meta.get("C_start"))
        c_end_raw = issues_meta.get("collected_at", issues_meta.get("C_end"))
        coverage_start = _as_utc_timestamp(c_start_raw, label="C_start")
        coverage_end = _as_utc_timestamp(c_end_raw, label="C_end")
    except KeyError as exc:
        raise SystemExit(f"MANIFEST.issues 缺少覆盖字段：{exc}") from exc

    reconciliation = reconcile_with_issues(windows, issues)
    if not reconciliation.ok:
        detail = "\n".join(str(problem) for problem in reconciliation.problems[:20])
        raise SystemExit(f"窗口表与合格 issue 独立重算不一致，停止生成底表：\n{detail}")

    included_windows, report = select_included_windows(
        inventory,
        windows,
        coverage_start=coverage_start,
        coverage_end=coverage_end,
    )
    included_tags = set(report.included)
    included_all = windows[windows["tag"].astype(str).isin(included_tags)].copy()
    if len(included_windows) != len(included_all):
        raise SystemExit("纳入窗口行数异常：筛选前后不一致")

    out = included_windows.loc[:, WINDOW_COLUMNS].copy()
    out["release_date"] = out["release_date"].dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(args.output, index=False, encoding="utf-8-sig", lineterminator="\n")

    counts_by_kind = {
        kind: int((out.drop_duplicates("tag")["kind"] == kind).sum()) for kind in RELEASE_TYPES
    }
    rows_by_kind = {
        kind: int((out["kind"] == kind).sum()) for kind in RELEASE_TYPES
    }
    bug_count_by_kind = {
        kind: int(out.loc[out["kind"] == kind, "bug_count"].sum()) for kind in RELEASE_TYPES
    }
    baseline_by_tag = out.drop_duplicates("tag")["baseline_weekly_bugs"]
    changed_kind = windows.loc[~windows["kind_agrees"].astype(bool)]
    reclassified = (
        changed_kind.loc[:, ["tag", "kind_p2", "kind"]]
        .drop_duplicates()
        .sort_values("tag")
        .to_dict("records")
    )

    raw_issues_snapshot = RAW / "issues.jsonl"
    raw_snapshot_record = (
        _input_record(raw_issues_snapshot, tracked=False, rows=len(issues))
        if raw_issues_snapshot.exists()
        else {"path": "data/raw/issues.jsonl", "exists": False, "note": "本地原始快照未入库"}
    )
    inputs: dict[str, object] = {
        "rq2_event_windows": _input_record(
            args.windows,
            rows=int(len(raw_windows)),
            releases=int(raw_windows["tag"].nunique()),
        ),
        "issues": _input_record(args.issues, rows=int(len(issues))),
        "release_inventory": _input_record(args.inventory, rows=int(len(inventory))),
        "snapshot_manifest": _input_record(
            args.manifest,
            issues=issues_meta,
            git=manifest.get("git") or manifest.get("source"),
        ),
        "raw_issues_snapshot": raw_snapshot_record,
    }

    metadata: dict[str, object] = {
        "table": "rq3_release_windows",
        "description": "RQ3 发布类型事件窗口底表：仅纳入主分析的正式 release × 16 个 UTC 周桶；kind 取共享分类器。",
        "protocol_version": "v1.3",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "generator": "python -m scripts.build_rq3_release_windows",
        "window": {
            "offsets": list(EXPECTED_OFFSETS),
            "n_offsets": len(EXPECTED_OFFSETS),
            "window_weeks": WINDOW_WEEKS,
            "baseline_weeks": BASELINE_WEEKS,
            "baseline_buckets": BASELINE_BUCKETS,
            "analysis_start": _iso_z(ANALYSIS_START),
            "week_definition": "UTC 的 7×24 小时；第 k 桶 [anchor+k周, anchor+(k+1)周)，左闭右开",
        },
        "classification": {
            "module": "analysis.release_types",
            "function": "classify_release",
            "source_sha256": _sha256(ROOT / "analysis" / "release_types.py"),
            "p2_kind_reclassified_count": len(reclassified),
            "p2_kind_reclassified": reclassified,
            "note": "kind 列已改用共享分类器；P2 原值仅保留在对账字段 kind_p2。",
        },
        "coverage": {
            "c_start": _iso_z(coverage_start),
            "c_end": _iso_z(coverage_end),
            "c_start_derivation": "MANIFEST.issues.first_created_at：快照中最早 issue 的创建时间",
            "c_end_derivation": "MANIFEST.issues.collected_at：issues 列表采集完成的 UTC 时间",
            "criterion": "C_start <= anchor - 26 周 且 C_end >= anchor + 8 周",
        },
        "is_bug_rule": {
            "source": "scripts/build_dataset.py（仓库既有共享实现）",
            "source_sha256": _sha256(ROOT / "scripts" / "build_dataset.py"),
            "definition": "有标签时用 is_bug_label，否则用标题关键词 is_bug_keyword（docs/methodology.md §4）",
            "eligible_issue_count": int(
                ((issues["kind"] == "issue") & issues["is_bug"].astype(bool)).sum()
            ),
            "confirmed_by_p2": False,
            "status": "P2 冻结 is_bug 版本未交付；P3 本地重建使用仓库既有实现，不是 P2 确认的冻结版本",
        },
        "inputs": inputs,
        "summary": {
            "formal_tags_total": int(len(inventory)),
            "background_before_2015": len(report.background),
            "candidates_ge_2015": len(report.candidates),
            "included_releases": len(report.included),
            "excluded_releases": len(report.exclusions),
            "window_rows": int(len(out)),
            "counts_by_kind": counts_by_kind,
            "rows_by_kind": rows_by_kind,
            "bug_count_total": int(out["bug_count"].sum()),
            "bug_count_by_kind": bug_count_by_kind,
            "baseline_nonpositive_count": int((baseline_by_tag <= 0).sum()),
            "baseline_lt_1_count": int((baseline_by_tag < 1).sum()),
            "notes": "baseline < 1 的 release 主分析仍纳入（D8 R3 才做敏感性排除）。",
        },
        "included_tags": list(report.included),
        "exclusions": list(report.exclusions),
        "background": list(report.background),
        "reconciliation": {
            "ok": reconciliation.ok,
            "table_releases": reconciliation.table_releases,
            "table_rows": reconciliation.table_rows,
            "table_total_bug_count": reconciliation.table_total_bug_count,
            "recounted_total_bug_count": reconciliation.recounted_total_bug_count,
            "table_bug_count_by_kind": reconciliation.table_bug_count_by_kind,
            "recounted_bug_count_by_kind": reconciliation.recounted_bug_count_by_kind,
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
        f"正式标签 {len(inventory)} 个：2015 前背景 {len(report.background)} 个，"
        f"候选 {len(report.candidates)} 个"
    )
    print(
        f"纳入 release {len(report.included)} 个，排除 {len(report.exclusions)} 个，"
        f"窗口行 {len(out)} 行"
    )
    print(f"三类 n：{counts_by_kind}")
    print(f"缺陷数合计：{int(out['bug_count'].sum())}；按共享类型 {bug_count_by_kind}")
    print(f"P2 旧 kind 改判 {len(reclassified)} 个：{reclassified}")
    print(f"对账通过：{reconciliation.ok}（表 {reconciliation.table_total_bug_count} = 重算 {reconciliation.recounted_total_bug_count}）")
    if report.exclusions:
        print(
            "排除："
            + _preview(
                [f"{item['tag']}（{'/'.join(reason['code'] for reason in item['reasons'])}）" for item in report.exclusions]
            )
        )
    print(f"已写入 {args.output}")
    print(f"已写入 {args.meta_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
