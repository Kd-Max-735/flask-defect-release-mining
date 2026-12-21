"""RQ3 release 级指标、三型汇总与周对齐曲线的纯函数（D5/D6 R3，协议 v1.3 §4.1–§4.4）。

只做计算，不读写真实数据文件、不访问网络、不依赖运行时间。输入是已经
按协议纳入主分析的周级窗口表；本模块不重做纳入/排除，也不重定义缺陷。

固定算术约定
------------

* 每个 release 的 ``week_offset`` 必须恰为 ``-8…+7`` 各一次（共 16 周）。
  ``-8…-1`` 属 Pre、``0…+7`` 属 Post，**各自固定除以 8**；缺周或重复
  直接报错，绝不把缺失周补 0 后按剩余周求均值。
* ``ratio[r,k] = bug_count[r,k] / baseline_weekly_bugs[r]``，其中主基线
  ``baseline_weekly_bugs[r] = B_r / 18``（``-26…-9`` 共 18 个周桶）。
  本函数使用传入的基线数值直接计算、不提前舍入；若输入带 ``ratio`` 列，
  只按协议的 3 位小数舍入容差做交叉校验，计算仍以重新相除的值为准。
* ``Pre_r`` = 发布前 8 周 ratio 的等权算术平均；``Post_r`` = 发布后
  8 周 ratio 的等权算术平均；``Delta_r = Post_r - Pre_r``。
* 周计数为 0 是有效观察零：``ratio = 0.0`` 并参与 8 周平均。
* 缺失不是 0：``bug_count`` / ``baseline_weekly_bugs`` / ``release_date`` /
  ``kind`` / ``tag`` 缺失或非法时抛出 :class:`MetricsInputError`，消息带
  ``tag`` 与 ``week_offset``。不静默补零、不悄悄丢周或丢 release。
* ``baseline_weekly_bugs <= 0`` 时 ratio 不定义：零/负基线由上游纳入阶段
  逐条记录排除；本函数直接报错，不替换为 0、不跳过该周、不静默删除。
  ``0 < baseline_weekly_bugs < 1`` 的低基线不是错误，主口径仍参与计算。
* 输出每个纳入 release 一行，按 ``(release_date UTC 升序, tag 升序)``
  排序；类型汇总按 ``major -> minor -> patch`` 固定顺序每类一行。

类型汇总
--------

``summarize_release_types`` 只接受 release 级指标表（每个 release 一行），
先在各 release 内得到 ``Pre/Post/Delta``，再在类型内按 **release 等权**
算术平均。``n_releases`` 是 release 数，不是周数或 issue 数；它不读取周
级表，因此不存在把所有周或原始计数合池的路径。某类型 ``n_releases = 0``
时三个点估计为 ``NaN``（缺失/NA），不写 0、不插值、不跨类型合并。

本模块不把 PR 计入缺陷计数：``bug_count`` 按输入契约已经是
``kind == issue`` 且 ``is_bug`` 为真的合格缺陷 issue 周计数，``kind`` 列
是发布类型（major/minor/patch），不存在把 PR 当 release 的分支。

周对齐曲线
----------

``weekly_ratio_profiles`` 只做 D6 R3 初稿主图的辅助描述：对每个类型与偏移
``k=-8…+7``，先在各 release 内用未舍入的 ``bug_count / baseline_weekly_bugs``
得到 ``ratio``，再在类型内对 release 等权平均（n 仍是 release 数）。它不把周
当独立观测、不合并原始计数、不给区间或推断；空组 mean 为 NaN。
"""

from __future__ import annotations

import math
from collections import Counter
from typing import Final

import numpy as np
import pandas as pd

from analysis.release_types import RELEASE_TYPES
from analysis.release_windows import EXPECTED_OFFSETS, ROUNDING_HALF_UNIT, WINDOW_WEEKS

#: 发布前 8 个周桶：-8, -7, ..., -1。
PRE_OFFSETS: Final[tuple[int, ...]] = tuple(range(-WINDOW_WEEKS, 0))
#: 发布后 8 个周桶：0, 1, ..., 7。
POST_OFFSETS: Final[tuple[int, ...]] = tuple(range(0, WINDOW_WEEKS))

#: ``release_level_metrics`` 的必需列；``ratio`` 列可选（给出时做一致性校验）。
REQUIRED_COLUMNS: Final[tuple[str, ...]] = (
    "tag",
    "release_date",
    "kind",
    "week_offset",
    "bug_count",
    "baseline_weekly_bugs",
)

#: release 级输出列顺序：每个纳入 release 一行。
METRIC_COLUMNS: Final[tuple[str, ...]] = (
    "tag",
    "release_date",
    "kind",
    "baseline_weekly_bugs",
    "pre",
    "post",
    "delta",
)

#: ``summarize_release_types`` 的必需输入列（可含其它列，如 baseline/日期）。
SUMMARY_INPUT_COLUMNS: Final[tuple[str, ...]] = ("tag", "kind", "pre", "post", "delta")

#: 三型汇总输出列顺序；每类固定一行，空组 n=0 且点估计为 NaN。
SUMMARY_COLUMNS: Final[tuple[str, ...]] = (
    "kind",
    "n_releases",
    "pre",
    "post",
    "delta",
)

#: 三型周对齐曲线输出列顺序；每类 × 每个周偏移一行（固定 3 × 16 = 48 行）。
PROFILE_COLUMNS: Final[tuple[str, ...]] = (
    "kind",
    "week_offset",
    "n_releases",
    "mean_ratio",
)


class MetricsInputError(ValueError):
    """周级/release 级输入违反 D5 算术契约时抛出，消息带 tag 与周偏移。"""


def _is_missing(value: object) -> bool:
    try:
        missing = pd.isna(value)
    except (TypeError, ValueError):
        return False
    return bool(missing) if isinstance(missing, (bool, np.bool_)) else False


def _as_integer(value: object, *, field: str, context: str) -> int:
    if isinstance(value, (bool, np.bool_)) or _is_missing(value):
        raise MetricsInputError(f"{context}：{field} 缺失或为布尔值，必须是整数，实际为 {value!r}")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise MetricsInputError(
            f"{context}：{field} 必须是整数，实际为 {value!r}"
        ) from exc
    if not math.isfinite(number) or not number.is_integer():
        raise MetricsInputError(f"{context}：{field} 必须是整数，实际为 {value!r}")
    return int(number)


def _as_finite_number(
    value: object,
    *,
    field: str,
    context: str,
    nonnegative: bool = False,
) -> float:
    if isinstance(value, (bool, np.bool_)) or _is_missing(value):
        requirement = "非负有限数值" if nonnegative else "有限数值"
        raise MetricsInputError(
            f"{context}：{field} 缺失或为布尔值，必须是{requirement}，实际为 {value!r}"
        )
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        requirement = "非负有限数值" if nonnegative else "有限数值"
        raise MetricsInputError(
            f"{context}：{field} 必须是{requirement}，实际为 {value!r}"
        ) from exc
    if not math.isfinite(number) or (nonnegative and number < 0):
        requirement = "非负有限数值" if nonnegative else "有限数值"
        raise MetricsInputError(
            f"{context}：{field} 必须是{requirement}，实际为 {value!r}"
        )
    return number


def _as_positive_baseline(value: object, *, context: str) -> float:
    baseline = _as_finite_number(value, field="baseline_weekly_bugs", context=context)
    if baseline <= 0:
        raise MetricsInputError(
            f"{context}：baseline_weekly_bugs 必须是正数才能定义 ratio，实际为 {value!r}；"
            "零/负基线应由上游纳入阶段逐条排除并留痕，不能在这里静默删除或按 0 处理"
        )
    return baseline


def _as_utc_timestamp(value: object, *, label: str) -> pd.Timestamp:
    if _is_missing(value):
        raise MetricsInputError(f"{label} 缺失，不能参与计算：{value!r}")
    try:
        timestamp = pd.Timestamp(value)
    except (TypeError, ValueError) as exc:
        raise MetricsInputError(f"{label} 不是可解析的时间：{value!r}") from exc
    if pd.isna(timestamp):
        raise MetricsInputError(f"{label} 缺失，不能参与计算：{value!r}")
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise MetricsInputError(
            f"{label} 必须带时区（Z 或 ±HH:MM），不能擅自当作 UTC：{value!r}"
        )
    return timestamp.tz_convert("UTC")


def _ratio_tolerance(expected_ratio: float, baseline_weekly: float) -> float:
    """协议 §3.5 的 3 位小数舍入容差：基线半个末位经 ratio 传播，再加 ratio 半个末位。"""

    return ROUNDING_HALF_UNIT + expected_ratio * ROUNDING_HALF_UNIT / baseline_weekly + 1e-9


def release_level_metrics(windows: pd.DataFrame) -> pd.DataFrame:
    """从周级事件窗口表计算每个 release 的 ``pre``、``post``、``delta``。

    参数
    ----
    windows:
        至少含 :data:`REQUIRED_COLUMNS` 的周级表；每个 ``tag`` 必须恰有
        ``-8…+7`` 的 16 个唯一 ``week_offset``。同一 tag 的 ``release_date``、
        ``kind``、``baseline_weekly_bugs`` 必须各自一致。``ratio`` 列可选：
        存在时逐行校验其等于 ``bug_count / baseline_weekly_bugs``（协议
        舍入容差内），但计算始终用重新相除的值，不直接信任存储的 ratio。

    返回
    ----
    每行一个 release，列见 :data:`METRIC_COLUMNS`，按
    ``(release_date UTC 升序, tag 升序)`` 排序；不修改入参、不读文件/网络。
    任何非法或不完整输入抛出 :class:`MetricsInputError`，绝不静默丢样本。
    """

    missing_columns = [column for column in REQUIRED_COLUMNS if column not in windows.columns]
    if missing_columns:
        raise MetricsInputError(f"窗口表缺少计算 release 级指标必需列：{missing_columns}")
    if windows.empty:
        raise MetricsInputError("窗口表没有数据行，无法计算 release 级指标")

    has_ratio = "ratio" in windows.columns
    release_meta: dict[str, tuple[pd.Timestamp, str, float]] = {}
    rows_by_tag: dict[str, list[tuple[int, float]]] = {}

    for _, row in windows.iterrows():
        raw_tag = row["tag"]
        if _is_missing(raw_tag) or not isinstance(raw_tag, str) or not raw_tag.strip():
            raise MetricsInputError(f"窗口表存在缺失、空白或非字符串 tag：{raw_tag!r}")
        tag = raw_tag
        raw_offset = row["week_offset"]
        context = f"tag={tag!r}, week_offset={raw_offset!r}"

        offset = _as_integer(raw_offset, field="week_offset", context=context)
        raw_count = row["bug_count"]
        bug_count = _as_integer(raw_count, field="bug_count", context=context)
        if bug_count < 0:
            raise MetricsInputError(
                f"{context}：bug_count 不能为负，实际为 {raw_count!r}"
            )
        baseline = _as_positive_baseline(row["baseline_weekly_bugs"], context=context)

        raw_kind = row["kind"]
        if _is_missing(raw_kind) or raw_kind not in RELEASE_TYPES:
            raise MetricsInputError(
                f"{context}：kind 必须是 {list(RELEASE_TYPES)} 之一，实际为 {raw_kind!r}"
            )
        kind = str(raw_kind)
        anchor = _as_utc_timestamp(
            row["release_date"], label=f"{context} 的 release_date"
        )

        expected_ratio = bug_count / baseline
        if has_ratio:
            stored_ratio = _as_finite_number(
                row["ratio"], field="ratio", context=context, nonnegative=True
            )
            tolerance = _ratio_tolerance(expected_ratio, baseline)
            if abs(stored_ratio - expected_ratio) > tolerance:
                raise MetricsInputError(
                    f"{context}：ratio={stored_ratio!r} 与 bug_count / "
                    f"baseline_weekly_bugs={expected_ratio!r} 不一致（容差 {tolerance:.9g}）"
                )

        if tag in release_meta:
            previous_anchor, previous_kind, previous_baseline = release_meta[tag]
            if anchor != previous_anchor:
                raise MetricsInputError(
                    f"tag={tag!r}：release_date 在同一 release 的行间不一致："
                    f"{previous_anchor.isoformat()} vs {anchor.isoformat()}"
                )
            if kind != previous_kind:
                raise MetricsInputError(
                    f"tag={tag!r}：kind 在同一 release 的行间不一致："
                    f"{previous_kind!r} vs {kind!r}"
                )
            if baseline != previous_baseline:
                raise MetricsInputError(
                    f"tag={tag!r}：baseline_weekly_bugs 在同一 release 的行间不一致："
                    f"{previous_baseline!r} vs {baseline!r}"
                )
        else:
            release_meta[tag] = (anchor, kind, baseline)
            rows_by_tag[tag] = []
        rows_by_tag[tag].append((offset, expected_ratio))

    records: list[dict[str, object]] = []
    ordered_tags = sorted(rows_by_tag, key=lambda tag: (release_meta[tag][0], tag))
    for tag in ordered_tags:
        entries = rows_by_tag[tag]
        counter = Counter(offset for offset, _ in entries)
        duplicates = sorted(offset for offset, count in counter.items() if count > 1)
        missing_offsets = [offset for offset in EXPECTED_OFFSETS if offset not in counter]
        extra_offsets = sorted(offset for offset in counter if offset not in EXPECTED_OFFSETS)
        if missing_offsets or extra_offsets or duplicates or len(entries) != len(EXPECTED_OFFSETS):
            raise MetricsInputError(
                f"tag={tag!r}：主窗口要求 week_offset 恰为 -8…+7 各一次；"
                f"缺少 {missing_offsets}，多出 {extra_offsets}，重复 {duplicates}"
                f"（实际 {len(entries)} 行）"
            )

        ratio_by_offset = dict(entries)
        pre = sum(ratio_by_offset[offset] for offset in PRE_OFFSETS) / len(PRE_OFFSETS)
        post = sum(ratio_by_offset[offset] for offset in POST_OFFSETS) / len(POST_OFFSETS)
        anchor, kind, baseline = release_meta[tag]
        records.append(
            {
                "tag": tag,
                "release_date": anchor,
                "kind": kind,
                "baseline_weekly_bugs": baseline,
                "pre": pre,
                "post": post,
                "delta": post - pre,
            }
        )

    result = pd.DataFrame.from_records(records, columns=list(METRIC_COLUMNS))
    result["release_date"] = pd.to_datetime(result["release_date"], utc=True)
    return result


def summarize_release_types(metrics: pd.DataFrame) -> pd.DataFrame:
    """按发布类型等权汇总 release 级 ``pre``、``post``、``delta``。

    参数
    ----
    metrics:
        :func:`release_level_metrics` 形式的 release 级表，至少含
        :data:`SUMMARY_INPUT_COLUMNS`；每行一个 release，``tag`` 必须唯一。
        额外列（如 ``release_date``、``baseline_weekly_bugs``）被忽略。
        空表（有列无行）允许，返回三组 ``n_releases=0`` 与 NaN 点估计。

    返回
    ----
    固定按 ``major -> minor -> patch`` 每类一行，列见 :data:`SUMMARY_COLUMNS`。
    ``n_releases`` 是该类 release 数；三个点估计是该类 release 指标的等权
    算术平均。某类没有 release 时为 ``NaN``（NA），不写 0、不插值。
    缺失/非有限指标、非法 kind、重复 tag 或缺少必需列抛出
    :class:`MetricsInputError`；不修改入参、不读取周级表。
    """

    missing_columns = [
        column for column in SUMMARY_INPUT_COLUMNS if column not in metrics.columns
    ]
    if missing_columns:
        raise MetricsInputError(f"release 级指标表缺少汇总必需列：{missing_columns}")

    validated: list[tuple[str, str, float, float, float]] = []
    seen_tags: set[str] = set()
    for _, row in metrics.iterrows():
        raw_tag = row["tag"]
        if _is_missing(raw_tag) or not isinstance(raw_tag, str) or not raw_tag.strip():
            raise MetricsInputError(f"release 级指标表存在缺失、空白或非字符串 tag：{raw_tag!r}")
        tag = raw_tag
        if tag in seen_tags:
            raise MetricsInputError(
                f"release 级指标表 tag={tag!r} 重复：每个 release 只应有一行，"
                "不能把同一 release 重复计入 n 或均值"
            )
        seen_tags.add(tag)

        raw_kind = row["kind"]
        if _is_missing(raw_kind) or raw_kind not in RELEASE_TYPES:
            raise MetricsInputError(
                f"tag={tag!r}：kind 必须是 {list(RELEASE_TYPES)} 之一，实际为 {raw_kind!r}"
            )
        kind = str(raw_kind)
        context = f"tag={tag!r}"
        pre = _as_finite_number(row["pre"], field="pre", context=context)
        post = _as_finite_number(row["post"], field="post", context=context)
        delta = _as_finite_number(row["delta"], field="delta", context=context)
        validated.append((tag, kind, pre, post, delta))

    records: list[dict[str, object]] = []
    for kind in RELEASE_TYPES:
        members = [row for row in validated if row[1] == kind]
        n_releases = len(members)
        if members:
            pre = sum(row[2] for row in members) / n_releases
            post = sum(row[3] for row in members) / n_releases
            delta = sum(row[4] for row in members) / n_releases
        else:
            pre = post = delta = math.nan
        records.append(
            {
                "kind": kind,
                "n_releases": n_releases,
                "pre": pre,
                "post": post,
                "delta": delta,
            }
        )

    return pd.DataFrame.from_records(records, columns=list(SUMMARY_COLUMNS))


def weekly_ratio_profiles(windows: pd.DataFrame) -> pd.DataFrame:
    """计算三型周对齐曲线：每个类型 × 每个周偏移上 release 的等权平均 ratio。

    这是协议 §4.4 的辅助描述量（D6 R3 初版主图的数据底表），不是主估计量：

    * 先按 :func:`release_level_metrics` 的同一契约校验输入（16 个偏移唯一且
      完整、kind/release_date/baseline 合法且同 tag 一致、stored ``ratio`` 在
      容差内）；任何不合法输入直接抛 :class:`MetricsInputError`。
    * 周 ratio 始终用未提前舍入的 ``bug_count / baseline_weekly_bugs`` 重新相除，
      不直接取存储的 3 位小数列。每个释放偏移上的周 ratio 先在各 release 内
      定义，再在该类型内对 release 等权平均：
      ``ȳ[g,k] = (1/n_g) * Σ_{r∈g} ratio[r,k]``；不是按周数或 issue 数合池加权。
    * ``n_releases`` 是该类型的 release 数，在每个偏移行重复；``n_g=0`` 时
      ``mean_ratio`` 为 NaN，仍保留该类型 × 偏移行，不插值、不补 0。
    * 输出固定按 ``major -> minor -> patch``、``week_offset = -8…+7`` 排序，
      共 ``3 × 16 = 48`` 行。**只给描述性点估计，无区间、无推断**；95% 区间带
      由 D7 bootstrap 另行计算。

    返回列见 :data:`PROFILE_COLUMNS`；不修改入参、不读文件/网络、确定性。
    """

    metrics = release_level_metrics(windows)
    ratio_by_tag_offset: dict[tuple[str, int], float] = {}
    for _, row in windows.iterrows():
        tag = row["tag"]
        offset = int(row["week_offset"])
        ratio_by_tag_offset[(tag, offset)] = float(row["bug_count"]) / float(
            row["baseline_weekly_bugs"]
        )

    records: list[dict[str, object]] = []
    for kind in RELEASE_TYPES:
        tags = metrics.loc[metrics["kind"] == kind, "tag"].tolist()
        n_releases = len(tags)
        for offset in EXPECTED_OFFSETS:
            if n_releases:
                mean_ratio = (
                    sum(ratio_by_tag_offset[(tag, offset)] for tag in tags) / n_releases
                )
            else:
                mean_ratio = math.nan
            records.append(
                {
                    "kind": kind,
                    "week_offset": offset,
                    "n_releases": n_releases,
                    "mean_ratio": mean_ratio,
                }
            )

    result = pd.DataFrame.from_records(records, columns=list(PROFILE_COLUMNS))
    result["week_offset"] = result["week_offset"].astype("int64")
    result["n_releases"] = result["n_releases"].astype("int64")
    return result


__all__ = [
    "METRIC_COLUMNS",
    "POST_OFFSETS",
    "PRE_OFFSETS",
    "PROFILE_COLUMNS",
    "REQUIRED_COLUMNS",
    "SUMMARY_COLUMNS",
    "SUMMARY_INPUT_COLUMNS",
    "MetricsInputError",
    "release_level_metrics",
    "summarize_release_types",
    "weekly_ratio_profiles",
]
