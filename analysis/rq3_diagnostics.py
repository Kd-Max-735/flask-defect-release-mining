"""RQ3 发布窗口诊断：重叠、低基线、贪心非重叠子集与覆盖（D4）。

本模块只对已经纳入主分析的窗口作描述性诊断，**不删除样本、不改写计数**。
规则来自 ``docs/rq3-release-type-plan.md`` v1.3 §3.7 与 §6 R3–R4：

* 事件窗口 ``E_r = [anchor_r - 8 周, anchor_r + 8 周)``，实际长度为 16 周；
* 只有两个半开区间的交集具有正时长才称为重叠，首尾恰好相接不算；
* 每个 release 的 ``overlap_tags`` 不含自身，按 ``(anchor UTC, tag)`` 排序后以
  分号连接；``overlap_fraction`` 是它与**所有重叠对象窗口并集**相交的时长
  除以自身 16 周窗口时长，避免多个对象覆盖同一时段时重复计时；
* 贪心非重叠子集只在传入的已纳入集合上运行：按
  ``(release_date UTC 升序, tag 升序)`` 依次考察，只有与全部已接受窗口都不
  相交才接受，不因后续结果回退或替换；
* 低基线严格定义为 ``baseline_weekly_bugs < 1.0``（等于 1.0 不标低基线）；
* 覆盖检查要求 ``C_start <= anchor - 26 周`` 且
  ``C_end >= anchor + 8 周``；两份窗口行数各 tag 恰好为 ``-8…+7`` 共 16 行。

输入时间必须带时区；返回每个 tag 一行的新 ``DataFrame``，行按上面的贪心
顺序排列。函数不读写文件、不访问网络、不依赖运行时间，相同输入得到相同
输出。缺失覆盖或缺少窗口行的 release 仍保留在结果中并标为 ``False``，
是否排除由后续敏感性分析按预定口径决定。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Final

import pandas as pd

from analysis.release_types import RELEASE_TYPES
from analysis.release_windows import BASELINE_WEEKS, EXPECTED_OFFSETS, WINDOW_WEEKS

LOW_BASELINE_THRESHOLD: Final[float] = 1.0
REQUIRED_COLUMNS: tuple[str, ...] = (
    "tag",
    "release_date",
    "kind",
    "baseline_weekly_bugs",
    "week_offset",
)

#: 诊断结果的列顺序；后两列是覆盖要求的区间边界，便于逐行复核。
DIAGNOSTIC_COLUMNS: tuple[str, ...] = (
    "tag",
    "release_date",
    "kind",
    "baseline_weekly_bugs",
    "window_start",
    "window_end",
    "required_coverage_start",
    "required_coverage_end",
    "coverage_start_ok",
    "coverage_end_ok",
    "coverage_complete",
    "window_rows",
    "window_complete",
    "low_baseline",
    "overlap_count",
    "overlaps_any",
    "overlap_tags",
    "overlap_fraction",
    "greedy_nonoverlap",
    "greedy_accepted_order",
)


class DiagnosticsInputError(ValueError):
    """诊断输入缺失、类型不符或同一 release 的元数据冲突时抛出。"""


@dataclass(frozen=True)
class _Release:
    tag: str
    anchor: pd.Timestamp
    kind: str
    baseline_weekly_bugs: float
    window_rows: int
    offsets: frozenset[int]

    @property
    def window_start(self) -> pd.Timestamp:
        return self.anchor - pd.Timedelta(weeks=WINDOW_WEEKS)

    @property
    def window_end(self) -> pd.Timestamp:
        return self.anchor + pd.Timedelta(weeks=WINDOW_WEEKS)


def _as_utc_timestamp(value: object, *, label: str) -> pd.Timestamp:
    try:
        timestamp = pd.Timestamp(value)
    except (TypeError, ValueError) as exc:
        raise DiagnosticsInputError(f"{label} 不是可解析的时间：{value!r}") from exc
    if pd.isna(timestamp):
        raise DiagnosticsInputError(f"{label} 缺失，不能用于诊断：{value!r}")
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise DiagnosticsInputError(
            f"{label} 必须带时区（Z 或 ±HH:MM），不能擅自当作 UTC：{value!r}"
        )
    return timestamp.tz_convert("UTC")


def _as_baseline(value: object, *, tag: str) -> float:
    if isinstance(value, bool) or pd.isna(value):
        raise DiagnosticsInputError(f"tag={tag!r}：baseline_weekly_bugs 缺失或为布尔值")
    try:
        baseline = float(value)
    except (TypeError, ValueError) as exc:
        raise DiagnosticsInputError(
            f"tag={tag!r}：baseline_weekly_bugs 必须是数值，实际为 {value!r}"
        ) from exc
    if not math.isfinite(baseline) or baseline < 0:
        raise DiagnosticsInputError(
            f"tag={tag!r}：baseline_weekly_bugs 必须是非负有限数，实际为 {value!r}"
        )
    return baseline


def _integer_offset(value: object) -> int | None:
    if isinstance(value, bool) or pd.isna(value):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or not number.is_integer():
        return None
    return int(number)


def _load_releases(windows: pd.DataFrame) -> list[_Release]:
    missing = [column for column in REQUIRED_COLUMNS if column not in windows.columns]
    if missing:
        raise DiagnosticsInputError(f"窗口表缺少诊断必需列：{missing}")
    if windows.empty:
        raise DiagnosticsInputError("窗口表没有数据行，无法诊断")

    releases: list[_Release] = []
    for raw_tag, group in windows.groupby("tag", sort=False, dropna=False):
        if pd.isna(raw_tag):
            raise DiagnosticsInputError("窗口表存在缺失 tag")
        tag = str(raw_tag)
        if not tag.strip():
            raise DiagnosticsInputError("窗口表存在空 tag")

        anchors = [_as_utc_timestamp(value, label=f"tag={tag!r} 的 release_date") for value in group["release_date"]]
        if len(set(anchors)) != 1:
            raise DiagnosticsInputError(
                f"tag={tag!r}：release_date 在同一 tag 的行间不唯一：{sorted(set(anchors))}"
            )

        kinds = group["kind"].astype(str)
        if kinds.nunique() != 1:
            raise DiagnosticsInputError(
                f"tag={tag!r}：kind 在同一 tag 的行间不唯一：{sorted(kinds.unique().tolist())}"
            )
        kind = str(kinds.iloc[0])
        if kind not in RELEASE_TYPES:
            raise DiagnosticsInputError(
                f"tag={tag!r}：kind 必须是 {list(RELEASE_TYPES)} 之一，实际为 {kind!r}"
            )

        baselines = [_as_baseline(value, tag=tag) for value in group["baseline_weekly_bugs"]]
        if len(set(baselines)) != 1:
            raise DiagnosticsInputError(
                f"tag={tag!r}：baseline_weekly_bugs 在同一 tag 的行间不唯一：{sorted(set(baselines))}"
            )

        offsets = {
            offset
            for value in group["week_offset"]
            if (offset := _integer_offset(value)) is not None
        }
        releases.append(
            _Release(
                tag=tag,
                anchor=anchors[0],
                kind=kind,
                baseline_weekly_bugs=baselines[0],
                window_rows=len(group),
                offsets=frozenset(offsets),
            )
        )

    return sorted(releases, key=lambda release: (release.anchor, release.tag))


def _clip_overlap(
    start: pd.Timestamp,
    end: pd.Timestamp,
    other_start: pd.Timestamp,
    other_end: pd.Timestamp,
) -> tuple[pd.Timestamp, pd.Timestamp] | None:
    """返回两个半开区间的正时长交集；相接或无交集返回 None。"""

    left = max(start, other_start)
    right = min(end, other_end)
    if left >= right:
        return None
    return (left, right)


def _union_duration(intervals: list[tuple[pd.Timestamp, pd.Timestamp]]) -> pd.Timedelta:
    if not intervals:
        return pd.Timedelta(0)
    ordered = sorted(intervals, key=lambda interval: (interval[0], interval[1]))
    current_start, current_end = ordered[0]
    total = pd.Timedelta(0)
    for left, right in ordered[1:]:
        if left <= current_end:
            current_end = max(current_end, right)
        else:
            total += current_end - current_start
            current_start, current_end = left, right
    return total + (current_end - current_start)


def diagnose_release_windows(
    windows: pd.DataFrame,
    *,
    coverage_start: pd.Timestamp | str,
    coverage_end: pd.Timestamp | str,
    low_baseline_threshold: float = LOW_BASELINE_THRESHOLD,
) -> pd.DataFrame:
    """为每个纳入 release 生成一行窗口诊断（纯函数，不修改入参）。

    参数
    ----
    windows:
        至少含 ``tag``、``release_date``、``kind``、``baseline_weekly_bugs``、
        ``week_offset`` 的窗口表；每个 tag 可以有多行周桶。同一 tag 的
        ``release_date``、``kind``、``baseline_weekly_bugs`` 必须各自唯一。
    coverage_start, coverage_end:
        冻结快照的 UTC 观察覆盖起点/终点（带时区）。仅用于逐 release 的覆盖
        检查，不会据此过滤或删除任何行。
    low_baseline_threshold:
        低基线阈值，采用严格小于；默认 1.0。

    返回列见 :data:`DIAGNOSTIC_COLUMNS`。``overlap_fraction`` 为 0–1 的并集
    时长比例；``greedy_accepted_order`` 从 1 开始，未被接受为 0。
    """

    if isinstance(low_baseline_threshold, bool) or not math.isfinite(
        float(low_baseline_threshold)
    ):
        raise DiagnosticsInputError(
            f"low_baseline_threshold 必须是有限数值，实际为 {low_baseline_threshold!r}"
        )
    threshold = float(low_baseline_threshold)
    if threshold < 0:
        raise DiagnosticsInputError(
            f"low_baseline_threshold 不能为负，实际为 {low_baseline_threshold!r}"
        )

    cover_start = _as_utc_timestamp(coverage_start, label="coverage_start")
    cover_end = _as_utc_timestamp(coverage_end, label="coverage_end")
    if cover_start > cover_end:
        raise DiagnosticsInputError(
            f"coverage_start={cover_start.isoformat()} 晚于 coverage_end={cover_end.isoformat()}"
        )

    releases = _load_releases(windows)
    expected_offsets = frozenset(EXPECTED_OFFSETS)
    window_duration = pd.Timedelta(weeks=WINDOW_WEEKS) * 2

    overlap_details: dict[str, tuple[list[str], float]] = {}
    for release in releases:
        clipped: list[tuple[pd.Timestamp, pd.Timestamp]] = []
        overlap_tags: list[str] = []
        for other in releases:
            if other.tag == release.tag:
                continue
            intersection = _clip_overlap(
                release.window_start,
                release.window_end,
                other.window_start,
                other.window_end,
            )
            if intersection is not None:
                overlap_tags.append(other.tag)
                clipped.append(intersection)
        duration = _union_duration(clipped)
        overlap_details[release.tag] = (
            overlap_tags,
            float(duration / window_duration),
        )

    greedy_order: dict[str, int] = {}
    accepted: list[tuple[pd.Timestamp, pd.Timestamp]] = []
    for release in releases:
        if all(
            _clip_overlap(
                release.window_start, release.window_end, accepted_start, accepted_end
            )
            is None
            for accepted_start, accepted_end in accepted
        ):
            accepted.append((release.window_start, release.window_end))
            greedy_order[release.tag] = len(accepted)

    records: list[dict[str, object]] = []
    for release in releases:
        overlap_tags, overlap_fraction = overlap_details[release.tag]
        required_start = release.anchor - pd.Timedelta(weeks=BASELINE_WEEKS)
        required_end = release.anchor + pd.Timedelta(weeks=WINDOW_WEEKS)
        coverage_start_ok = cover_start <= required_start
        coverage_end_ok = cover_end >= required_end
        records.append(
            {
                "tag": release.tag,
                "release_date": release.anchor,
                "kind": release.kind,
                "baseline_weekly_bugs": release.baseline_weekly_bugs,
                "window_start": release.window_start,
                "window_end": release.window_end,
                "required_coverage_start": required_start,
                "required_coverage_end": required_end,
                "coverage_start_ok": bool(coverage_start_ok),
                "coverage_end_ok": bool(coverage_end_ok),
                "coverage_complete": bool(coverage_start_ok and coverage_end_ok),
                "window_rows": release.window_rows,
                "window_complete": bool(
                    release.window_rows == len(EXPECTED_OFFSETS)
                    and release.offsets == expected_offsets
                ),
                "low_baseline": bool(release.baseline_weekly_bugs < threshold),
                "overlap_count": len(overlap_tags),
                "overlaps_any": bool(overlap_tags),
                "overlap_tags": ";".join(overlap_tags),
                "overlap_fraction": overlap_fraction,
                "greedy_nonoverlap": release.tag in greedy_order,
                "greedy_accepted_order": greedy_order.get(release.tag, 0),
            }
        )

    result = pd.DataFrame.from_records(records, columns=list(DIAGNOSTIC_COLUMNS))
    for column in (
        "release_date",
        "window_start",
        "window_end",
        "required_coverage_start",
        "required_coverage_end",
    ):
        result[column] = pd.to_datetime(result[column], utc=True)
    return result


__all__ = [
    "DIAGNOSTIC_COLUMNS",
    "LOW_BASELINE_THRESHOLD",
    "REQUIRED_COLUMNS",
    "DiagnosticsInputError",
    "diagnose_release_windows",
]
