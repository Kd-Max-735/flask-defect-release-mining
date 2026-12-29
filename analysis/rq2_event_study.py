"""RQ2 总体发布事件研究：窗口构建、汇总、bootstrap 与稳健性辅助函数。

本模块只做可测试的纯计算，不读写真实数据。输入约定：

* ``issues`` 至少包含 ``kind``、``is_bug``、``created_at``；
* ``releases`` 至少包含 ``tag``、``release_date``，发布类型由共享
  :func:`analysis.release_types.classify_release` 重新判定；
* 事件窗口为 ``-8…+7`` 共 16 个 UTC 半开周桶，``-8…-1`` 为发布前；
* 基线为锚点前 ``-26…-9`` 共 18 个周桶的周均缺陷 issue 数，不含事件窗口；
* 分析单位是 release。周不是独立观测，区间由 release 级重采样得到。

主口径不把发布类型分组：RQ2 回答总体发布前后是否变化，RQ3 才回答
major / minor / patch 的组间差异。
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Final

import numpy as np
import pandas as pd

from analysis.release_types import classify_release
from analysis.release_windows import (
    BASELINE_WEEKS,
    EXPECTED_OFFSETS,
    WINDOW_WEEKS,
)

BOOTSTRAP_SEED: Final[int] = 20261216
N_BOOTSTRAP: Final[int] = 10_000
CI_LEVEL: Final[float] = 0.95
QUANTILE_METHOD: Final[str] = "linear"
RNG_ALGORITHM: Final[str] = "PCG64"
PRE_OFFSETS: Final[tuple[int, ...]] = tuple(range(-WINDOW_WEEKS, 0))
POST_OFFSETS: Final[tuple[int, ...]] = tuple(range(0, WINDOW_WEEKS))
PLACEBO_SHIFT_WEEKS: Final[int] = 26
WINDOW_COLUMNS: Final[tuple[str, ...]] = (
    "tag",
    "release_date",
    "kind",
    "week_offset",
    "bug_count",
    "baseline_weekly_bugs",
    "ratio",
)
RELEASE_METRIC_COLUMNS: Final[tuple[str, ...]] = (
    "tag",
    "release_date",
    "kind",
    "baseline_weekly_bugs",
    "pre",
    "post",
    "delta",
)


class EventStudyInputError(ValueError):
    """RQ2 输入违反事件研究契约。"""


def _is_true(series: pd.Series) -> pd.Series:
    """显式解析 CSV 中常见的布尔写法，未知值直接报错。"""

    if pd.api.types.is_bool_dtype(series):
        return series.fillna(False)
    text = series.astype(str).str.strip().str.lower()
    truthy = {"true", "1", "1.0", "yes"}
    falsy = {"false", "0", "0.0", "no"}
    unknown = ~text.isin(truthy | falsy)
    if unknown.any():
        raise EventStudyInputError(
            f"is_bug 存在无法解析的值：{sorted(series[unknown].astype(str).unique().tolist())[:5]}"
        )
    return text.isin(truthy)


def _prepare_issues(issues: pd.DataFrame) -> np.ndarray:
    missing = [column for column in ("kind", "is_bug", "created_at") if column not in issues]
    if missing:
        raise EventStudyInputError(f"issues 缺少列：{missing}")
    bugs = issues.loc[
        issues["kind"].astype(str).eq("issue") & _is_true(issues["is_bug"])
    ].copy()
    created = pd.to_datetime(bugs["created_at"], utc=True, errors="raise")
    # 统一到纳秒精度，避免 pandas 3 的微秒 datetime 在 int64 比较时被放大 1000 倍。
    created_ns = created.astype("datetime64[ns, UTC]")
    # 排序后的 int64 纳秒时间允许用 searchsorted 对每个半开区间精确计数。
    return np.sort(created_ns.astype("int64").to_numpy())


def _prepare_releases(releases: pd.DataFrame) -> pd.DataFrame:
    missing = [column for column in ("tag", "release_date") if column not in releases]
    if missing:
        raise EventStudyInputError(f"releases 缺少列：{missing}")
    result = releases.loc[:, ["tag", "release_date"]].copy()
    result["tag"] = result["tag"].astype(str)
    if result["tag"].duplicated().any():
        duplicated = sorted(result.loc[result["tag"].duplicated(), "tag"].unique().tolist())
        raise EventStudyInputError(f"release tag 必须唯一：{duplicated[:5]}")
    parsed = pd.to_datetime(result["release_date"], utc=True, errors="raise")
    result["release_date"] = parsed
    result["kind"] = [classify_release(tag) for tag in result["tag"]]
    return result.sort_values(["release_date", "tag"], kind="mergesort").reset_index(drop=True)


def _count_half_open(created: np.ndarray, start: int, end: int) -> int:
    if end <= start:
        return 0
    left = int(np.searchsorted(created, start, side="left"))
    right = int(np.searchsorted(created, end, side="left"))
    return max(right - left, 0)


def build_event_windows(
    issues: pd.DataFrame,
    releases: pd.DataFrame,
    *,
    baseline_lookback_weeks: int = BASELINE_WEEKS,
    shift_weeks: int = 0,
    window_weeks: int = WINDOW_WEEKS,
    round_decimals: int = 3,
) -> pd.DataFrame:
    """按周偏移为每个 release 计数并计算局部基线 ratio。

    ``shift_weeks`` 只移动锚点，用于安慰剂检验；``baseline_lookback_weeks``
    从锚点向前回看，事件窗口本身始终不计入基线。窗口与基线都是左闭右开。
    """

    if window_weeks < 1:
        raise EventStudyInputError("window_weeks 必须为正整数")
    if baseline_lookback_weeks <= window_weeks:
        raise EventStudyInputError("baseline_lookback_weeks 必须大于 window_weeks")
    created = _prepare_issues(issues)
    anchors = _prepare_releases(releases)
    week_ns = pd.Timedelta(weeks=1).value
    rows: list[dict[str, object]] = []
    for release in anchors.itertuples(index=False):
        anchor_ns = int(pd.Timestamp(release.release_date).value) + int(shift_weeks) * week_ns
        anchor = pd.Timestamp(anchor_ns, tz="UTC")
        baseline_start = anchor_ns - window_weeks * week_ns
        lookback_start = anchor_ns - baseline_lookback_weeks * week_ns
        baseline_count = _count_half_open(created, lookback_start, baseline_start)
        baseline_weekly = baseline_count / (baseline_lookback_weeks - window_weeks)
        for offset in range(-window_weeks, window_weeks):
            start = anchor_ns + offset * week_ns
            bug_count = _count_half_open(created, start, start + week_ns)
            rows.append(
                {
                    "tag": release.tag,
                    # 安慰剂窗口的 release_date 是移动后的伪锚点，不能冒充真实发布日期。
                    "release_date": anchor,
                    "kind": release.kind,
                    "week_offset": offset,
                    "bug_count": bug_count,
                    "baseline_weekly_bugs": round(baseline_weekly, round_decimals),
                    "ratio": (
                        round(bug_count / baseline_weekly, round_decimals)
                        if baseline_weekly > 0
                        else math.nan
                    ),
                }
            )
    result = pd.DataFrame.from_records(rows, columns=list(WINDOW_COLUMNS))
    result["release_date"] = pd.to_datetime(result["release_date"], utc=True)
    result["week_offset"] = result["week_offset"].astype("int64")
    result["bug_count"] = result["bug_count"].astype("int64")
    for column in ("baseline_weekly_bugs", "ratio"):
        result[column] = pd.to_numeric(result[column], errors="coerce").astype("float64")
    return result.sort_values(
        ["release_date", "tag", "week_offset"], kind="mergesort"
    ).reset_index(drop=True)


def release_level_metrics(
    windows: pd.DataFrame,
    *,
    pre_offsets: Sequence[int] = PRE_OFFSETS,
    post_offsets: Sequence[int] = POST_OFFSETS,
) -> pd.DataFrame:
    """从周级窗口计算每个 release 的 ``Pre/Post/Delta``。

    ratio 使用未提前舍入的 ``bug_count / baseline_weekly_bugs``。每个 release
    必须恰好覆盖请求的 pre/post 偏移；零计数是有效观察，零基线直接报错。
    """

    required = {"tag", "release_date", "kind", "week_offset", "bug_count", "baseline_weekly_bugs"}
    missing = sorted(required - set(windows.columns))
    if missing:
        raise EventStudyInputError(f"windows 缺少列：{missing}")
    pre = tuple(int(value) for value in pre_offsets)
    post = tuple(int(value) for value in post_offsets)
    if not pre or not post or set(pre) & set(post):
        raise EventStudyInputError("pre/post 偏移必须非空且互不重叠")
    rows: list[dict[str, object]] = []
    for tag, group in windows.groupby("tag", sort=False):
        baseline = pd.to_numeric(group["baseline_weekly_bugs"], errors="coerce")
        if baseline.isna().any() or (baseline <= 0).any():
            raise EventStudyInputError(f"tag={tag!r} 的 baseline_weekly_bugs 必须为正有限数")
        if baseline.nunique(dropna=False) != 1:
            raise EventStudyInputError(f"tag={tag!r} 的 baseline_weekly_bugs 必须恒定")
        dates = pd.to_datetime(group["release_date"], utc=True)
        if dates.nunique() != 1:
            raise EventStudyInputError(f"tag={tag!r} 的 release_date 必须唯一")
        kinds = group["kind"].astype(str).unique()
        if len(kinds) != 1:
            raise EventStudyInputError(f"tag={tag!r} 的 kind 必须唯一")
        indexed = group.set_index(group["week_offset"].astype(int))
        if indexed.index.duplicated().any():
            raise EventStudyInputError(f"tag={tag!r} 存在重复 week_offset")
        missing_offsets = sorted(set(pre + post) - set(indexed.index))
        if missing_offsets:
            raise EventStudyInputError(f"tag={tag!r} 缺少 week_offset：{missing_offsets}")
        counts = pd.to_numeric(indexed["bug_count"], errors="coerce")
        if counts.loc[list(pre + post)].isna().any():
            raise EventStudyInputError(f"tag={tag!r} 的 bug_count 不能缺失")
        ratio = counts.loc[list(pre + post)].astype(float) / float(baseline.iloc[0])
        pre_value = float(ratio.loc[list(pre)].mean())
        post_value = float(ratio.loc[list(post)].mean())
        rows.append(
            {
                "tag": str(tag),
                "release_date": dates.iloc[0],
                "kind": str(kinds[0]),
                "baseline_weekly_bugs": float(baseline.iloc[0]),
                "pre": pre_value,
                "post": post_value,
                "delta": post_value - pre_value,
            }
        )
    result = pd.DataFrame.from_records(rows, columns=list(RELEASE_METRIC_COLUMNS))
    result["release_date"] = pd.to_datetime(result["release_date"], utc=True)
    return result.sort_values(["release_date", "tag"], kind="mergesort").reset_index(drop=True)


def _statistic(values: np.ndarray, name: str, *, axis: int = 0) -> np.ndarray:
    if name == "mean":
        return np.mean(values, axis=axis)
    if name == "median":
        return np.median(values, axis=axis)
    raise EventStudyInputError(f"不支持的 estimator：{name!r}")


def bootstrap_release_metrics(
    metrics: pd.DataFrame,
    *,
    estimator: str = "mean",
    n_bootstrap: int = N_BOOTSTRAP,
    seed: int = BOOTSTRAP_SEED,
) -> dict[str, object]:
    """对 release 行做有放回重采样，同一抽样同时计算 Pre/Post/Delta 区间。"""

    columns = ("pre", "post", "delta")
    missing = [column for column in columns if column not in metrics]
    if missing:
        raise EventStudyInputError(f"metrics 缺少列：{missing}")
    values = metrics.loc[:, list(columns)].to_numpy(dtype=float)
    if len(values) == 0:
        raise EventStudyInputError("至少需要一个 release")
    if not np.isfinite(values).all():
        raise EventStudyInputError("Pre/Post/Delta 必须全部为有限数值")
    if n_bootstrap < 1:
        raise EventStudyInputError("n_bootstrap 必须为正整数")
    point = _statistic(values, estimator)
    n = len(values)
    rng = np.random.Generator(np.random.PCG64(seed))
    draws = np.empty((n_bootstrap, len(columns)), dtype=float)
    chunk = min(1000, n_bootstrap)
    for start in range(0, n_bootstrap, chunk):
        size = min(chunk, n_bootstrap - start)
        indices = rng.integers(0, n, size=(size, n))
        draws[start : start + size] = _statistic(values[indices], estimator, axis=1)
    if n < 2:
        lows = np.full(len(columns), np.nan)
        highs = np.full(len(columns), np.nan)
        status = "single_release"
    else:
        lows, highs = np.quantile(
            draws, [0.025, 0.975], axis=0, method=QUANTILE_METHOD
        )
        status = "estimable"
    result: dict[str, object] = {
        "n_releases": n,
        "estimator": estimator,
        "ci_status": status,
        "ci_method": "percentile",
        "ci_level": CI_LEVEL,
        "ci_seed": seed,
        "ci_n_bootstrap": n_bootstrap,
        "rng_algorithm": RNG_ALGORITHM,
    }
    for index, column in enumerate(columns):
        result[column] = float(point[index])
        result[f"{column}_ci_low"] = float(lows[index])
        result[f"{column}_ci_high"] = float(highs[index])
    return result


def bootstrap_weekly_profile(
    windows: pd.DataFrame,
    *,
    estimator: str = "mean",
    n_bootstrap: int = N_BOOTSTRAP,
    seed: int = BOOTSTRAP_SEED,
) -> pd.DataFrame:
    """给每个周偏移的 release 等权均值绘制 percentile bootstrap 区间带。"""

    required = {"tag", "week_offset", "bug_count", "baseline_weekly_bugs"}
    missing = sorted(required - set(windows.columns))
    if missing:
        raise EventStudyInputError(f"windows 缺少列：{missing}")
    frame = windows.copy()
    offsets = tuple(int(value) for value in EXPECTED_OFFSETS)
    tags = frame.loc[:, ["tag", "release_date"]].drop_duplicates("tag")
    tags["release_date"] = pd.to_datetime(tags["release_date"], utc=True)
    tags = tags.sort_values(["release_date", "tag"], kind="mergesort")
    n = len(tags)
    matrix = np.empty((n, len(offsets)), dtype=float)
    counts = np.empty((n, len(offsets)), dtype=float)
    for row, tag in enumerate(tags["tag"].astype(str)):
        group = frame.loc[frame["tag"].astype(str) == tag].set_index("week_offset")
        if sorted(group.index.astype(int).tolist()) != list(offsets):
            raise EventStudyInputError(f"tag={tag!r} 的周偏移不完整")
        baseline = pd.to_numeric(group["baseline_weekly_bugs"], errors="coerce")
        if baseline.isna().any() or (baseline <= 0).any():
            raise EventStudyInputError(f"tag={tag!r} 存在非正基线")
        bug_count = pd.to_numeric(group["bug_count"]).reindex(list(offsets)).to_numpy(dtype=float)
        matrix[row] = bug_count / float(baseline.iloc[0])
        counts[row] = bug_count
    rng = np.random.Generator(np.random.PCG64(seed))
    draws = np.empty((n_bootstrap, len(offsets)), dtype=float)
    chunk = min(1000, n_bootstrap)
    for start in range(0, n_bootstrap, chunk):
        size = min(chunk, n_bootstrap - start)
        indices = rng.integers(0, n, size=(size, n))
        draws[start : start + size] = _statistic(matrix[indices], estimator, axis=1)
    point = _statistic(matrix, estimator)
    if n < 2:
        lows = np.full(len(offsets), np.nan)
        highs = np.full(len(offsets), np.nan)
    else:
        lows, highs = np.quantile(draws, [0.025, 0.975], axis=0, method=QUANTILE_METHOD)
    return pd.DataFrame(
        {
            "week_offset": list(offsets),
            "n_releases": n,
            "mean_ratio": point,
            "ci_low": lows,
            "ci_high": highs,
            "mean_bug_count": counts.mean(axis=0),
        }
    )


def release_week_decomposition(windows: pd.DataFrame) -> dict[str, float | int]:
    """把等权 Post−Pre 差精确分解为发布当周与其余发布后周的贡献。

    先对每个 release 计算周 ratio，再对 release 等权平均，最后按各段周数
    加权。该分解只描述发布后增量集中在哪一周，不作因果归因。
    """

    required = {"tag", "week_offset", "bug_count", "baseline_weekly_bugs"}
    missing = sorted(required - set(windows.columns))
    if missing:
        raise EventStudyInputError(f"windows 缺少列：{missing}")
    frame = windows.copy()
    frame["tag"] = frame["tag"].astype(str)
    tags = sorted(frame["tag"].unique())
    if not tags:
        raise EventStudyInputError("windows 不能为空")
    pre_values: list[float] = []
    release_values: list[float] = []
    other_values: list[float] = []
    release_counts: list[float] = []
    other_counts: list[float] = []
    for tag in tags:
        group = frame.loc[frame["tag"] == tag].set_index("week_offset")
        expected = set(PRE_OFFSETS) | set(POST_OFFSETS)
        if set(group.index.astype(int)) != expected or len(group) != len(expected):
            raise EventStudyInputError(f"tag={tag!r} 的周偏移不完整或重复")
        baseline = pd.to_numeric(group["baseline_weekly_bugs"], errors="coerce")
        if baseline.isna().any() or (baseline <= 0).any() or baseline.nunique() != 1:
            raise EventStudyInputError(f"tag={tag!r} 的 baseline_weekly_bugs 必须为恒定正数")
        counts = pd.to_numeric(group["bug_count"], errors="raise").astype(float)
        ratios = counts / float(baseline.iloc[0])
        pre_values.append(float(ratios.loc[list(PRE_OFFSETS)].mean()))
        release_values.append(float(ratios.loc[0]))
        other_values.append(float(ratios.loc[list(range(1, WINDOW_WEEKS))].mean()))
        release_counts.append(float(counts.loc[0]))
        other_counts.append(float(counts.loc[list(range(1, WINDOW_WEEKS))].mean()))
    pre_mean = float(np.mean(pre_values))
    release_mean = float(np.mean(release_values))
    other_mean = float(np.mean(other_values))
    post_mean = (release_mean + (WINDOW_WEEKS - 1) * other_mean) / WINDOW_WEEKS
    delta = post_mean - pre_mean
    release_contribution = (release_mean - pre_mean) / WINDOW_WEEKS
    other_contribution = (WINDOW_WEEKS - 1) / WINDOW_WEEKS * (other_mean - pre_mean)
    if not math.isclose(release_contribution + other_contribution, delta, rel_tol=1e-12, abs_tol=1e-12):
        raise EventStudyInputError("发布当周分解未能闭合")
    share = release_contribution / delta if abs(delta) > 1e-15 else math.nan
    return {
        "n_releases": len(tags),
        "pre_mean_ratio": pre_mean,
        "release_week_mean_ratio": release_mean,
        "other_post_mean_ratio": other_mean,
        "post_mean_ratio": post_mean,
        "delta": delta,
        "release_week_contribution": release_contribution,
        "other_post_contribution": other_contribution,
        "release_week_share_of_delta": share,
        "release_week_mean_bug_count": float(np.mean(release_counts)),
        "other_post_mean_bug_count": float(np.mean(other_counts)),
    }


def release_weekly_counts(
    windows: pd.DataFrame,
    *,
    post_offsets: Sequence[int] = POST_OFFSETS,
) -> pd.DataFrame:
    """未归一化的每周缺陷计数，用于展示归一化前后量级。"""

    post = tuple(int(value) for value in post_offsets)
    if not post:
        raise EventStudyInputError("post_offsets 不能为空")
    rows: list[dict[str, object]] = []
    for tag, group in windows.groupby("tag", sort=False):
        indexed = group.set_index(group["week_offset"].astype(int))["bug_count"].astype(float)
        missing = sorted(set(PRE_OFFSETS + post) - set(indexed.index))
        if missing:
            raise EventStudyInputError(f"tag={tag!r} 缺少 week_offset：{missing}")
        pre_value = float(indexed.loc[list(PRE_OFFSETS)].mean())
        post_value = float(indexed.loc[list(post)].mean())
        rows.append(
            {
                "tag": str(tag),
                "release_date": pd.to_datetime(group["release_date"], utc=True).iloc[0],
                "pre": pre_value,
                "post": post_value,
                "delta": post_value - pre_value,
            }
        )
    result = pd.DataFrame(rows)
    return result.sort_values(["release_date", "tag"], kind="mergesort").reset_index(drop=True)


def scenario_masks(
    windows: pd.DataFrame,
    *,
    diagnostics: pd.DataFrame,
) -> dict[str, pd.Series]:
    """用 release 级诊断构造低基线与贪心非重叠子集成员掩码。"""

    tags = (
        windows.loc[:, ["tag", "release_date", "kind", "baseline_weekly_bugs"]]
        .drop_duplicates("tag")
        .copy()
    )
    tags["tag"] = tags["tag"].astype(str)
    required = {"tag", "greedy_nonoverlap"}
    if not required.issubset(diagnostics.columns):
        raise EventStudyInputError(f"diagnostics 缺少列：{sorted(required - set(diagnostics.columns))}")
    lookup = diagnostics.assign(tag=diagnostics["tag"].astype(str)).set_index("tag")
    if not tags["tag"].isin(lookup.index).all():
        raise EventStudyInputError("diagnostics 未覆盖全部 release")
    baseline = pd.to_numeric(tags["baseline_weekly_bugs"], errors="coerce")
    greedy = lookup.loc[tags["tag"], "greedy_nonoverlap"].astype(str).str.lower().isin({"true", "1"})
    return {
        "all": pd.Series(True, index=tags.index),
        "R2_baseline_ge_1": pd.Series(baseline.ge(1.0).to_numpy(), index=tags.index),
        "R3_greedy_nonoverlap": pd.Series(greedy.to_numpy(), index=tags.index),
    }


def selected_metrics(metrics: pd.DataFrame, mask: Sequence[bool]) -> pd.DataFrame:
    """按 release 位置掩码返回子集，保持排序与重复检查。"""

    flags = np.asarray(mask, dtype=bool)
    if len(flags) != len(metrics):
        raise EventStudyInputError("成员掩码长度必须与 release 指标表一致")
    if not flags.any():
        raise EventStudyInputError("情景没有纳入任何 release")
    return metrics.loc[flags].reset_index(drop=True)


def eligible_release_tags(windows: pd.DataFrame, diagnostics: pd.DataFrame) -> set[str]:
    """返回窗口完整、覆盖完整且主基线为正的 release 标签。

    覆盖不完整时，窗口外的缺失会被计数为 0；零基线则无法定义 ratio。
    这两类 release 必须在进入汇总前显式排除，不能混入主口径。
    """

    required = {"tag", "baseline_weekly_bugs"}
    missing = sorted(required - set(windows.columns))
    if missing:
        raise EventStudyInputError(f"windows 缺少列：{missing}")
    required_diag = {"tag", "coverage_complete", "window_complete"}
    missing = sorted(required_diag - set(diagnostics.columns))
    if missing:
        raise EventStudyInputError(f"diagnostics 缺少列：{missing}")
    tags = windows["tag"].astype(str)
    if diagnostics["tag"].astype(str).duplicated().any():
        raise EventStudyInputError("diagnostics 的 tag 必须唯一")
    diag = diagnostics.assign(tag=diagnostics["tag"].astype(str)).set_index("tag")
    unique_tags = tags.drop_duplicates()
    absent = sorted(set(unique_tags) - set(diag.index))
    if absent:
        raise EventStudyInputError(f"diagnostics 未覆盖 release：{absent[:5]}")
    baseline = pd.to_numeric(
        windows.assign(tag=tags).groupby("tag")["baseline_weekly_bugs"].first(),
        errors="coerce",
    )
    if baseline.loc[unique_tags].isna().any() or (baseline.loc[unique_tags] < 0).any():
        raise EventStudyInputError("baseline_weekly_bugs 必须是非负数值")
    coverage_ok = diag.loc[unique_tags, "coverage_complete"].astype(bool)
    window_ok = diag.loc[unique_tags, "window_complete"].astype(bool)
    eligible = coverage_ok & window_ok & baseline.loc[unique_tags].gt(0)
    return {str(tag) for tag in unique_tags if bool(eligible.loc[tag])}


def coverage_start_for_lookback(
    coverage_start: pd.Timestamp | str, lookback_weeks: int
) -> pd.Timestamp:
    """把 L 周基线所需的覆盖起点换算成诊断器固定 26 周口径下的等价输入。"""

    if lookback_weeks <= 0:
        raise EventStudyInputError("lookback_weeks 必须为正整数")
    start = pd.Timestamp(coverage_start)
    if start.tzinfo is None:
        raise EventStudyInputError("coverage_start 必须带时区")
    return start + pd.Timedelta(weeks=int(lookback_weeks) - BASELINE_WEEKS)


def score_interval(delta: float, low: float, high: float) -> str:
    """给出区间相对 0 的位置；字符串仅作描述，不代表显著性判定。"""

    if not all(math.isfinite(value) for value in (delta, low, high)):
        return "not_estimable"
    if low > 0:
        return "interval_above_zero"
    if high < 0:
        return "interval_below_zero"
    return "interval_includes_zero"


__all__ = [
    "BOOTSTRAP_SEED",
    "CI_LEVEL",
    "N_BOOTSTRAP",
    "PLACEBO_SHIFT_WEEKS",
    "POST_OFFSETS",
    "PRE_OFFSETS",
    "EventStudyInputError",
    "bootstrap_release_metrics",
    "bootstrap_weekly_profile",
    "build_event_windows",
    "coverage_start_for_lookback",
    "eligible_release_tags",
    "release_level_metrics",
    "release_week_decomposition",
    "release_weekly_counts",
    "scenario_masks",
    "score_interval",
    "selected_metrics",
]
