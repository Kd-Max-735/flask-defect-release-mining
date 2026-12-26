"""RQ1 时序分析的纯函数：月度面板、周粒度诊断、PELT 与漂移分析。

这些函数不写文件、不读全局数据，方便在测试里用小型 DataFrame 复核。
数据与图的入口在 ``analysis/01_overview.py``。
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Sequence

import numpy as np
import pandas as pd
import ruptures as rpt

ANALYSIS_START = "2015-01-01"
SECONDARY_ANALYSIS_START = "2018-01-01"
DEFAULT_PENALTIES = (5.0, 10.0, 20.0)
DEFAULT_PEN = 10.0
PELT_MODEL = "rbf"
PELT_MIN_SIZE = 6
PELT_SERIES = ("bugs", "total", "bugs_keyword")
PELT_SERIES_LABELS = {
    "bugs": "缺陷 issue（主口径）",
    "total": "全部 issue",
    "bugs_keyword": "缺陷 issue（仅关键词）",
}
SHIFT_METRICS = (
    "total",
    "bugs",
    "bugs_keyword",
    "bug_share",
    "bug_share_keyword",
    "label_coverage",
    "prs",
)
ROLLING_COLUMNS = {
    "total": "total_roll12",
    "bugs": "bugs_roll12",
    "bugs_keyword": "bugs_keyword_roll12",
    "bug_share": "bug_share_roll12",
    "bug_share_keyword": "bug_share_keyword_roll12",
    "label_coverage": "label_coverage_roll12",
    "prs": "prs_roll12",
}
WEEKLY_ROLL_WINDOW = 13
WEEKLY_ROLLING_COLUMNS = {
    "total": "total_roll13",
    "bugs": "bugs_roll13",
    "bugs_keyword": "bugs_keyword_roll13",
    "prs": "prs_roll13",
}
WEEKLY_COLUMNS = [
    "week_start",
    "week_end",
    "total",
    "bugs",
    "bug_share",
    "bugs_keyword",
    "bug_share_keyword",
    "label_coverage",
    "prs",
    "total_roll13",
    "bugs_roll13",
    "bug_share_roll13",
    "bugs_keyword_roll13",
    "bug_share_keyword_roll13",
    "prs_roll13",
    "is_complete_week",
    "in_analysis_window",
]
MONTHLY_COLUMNS = [
    "created_at",
    "total",
    "bugs",
    "bug_share",
    "bugs_keyword",
    "bug_share_keyword",
    "label_coverage",
    "prs",
    "total_roll12",
    "bugs_roll12",
    "bug_share_roll12",
    "bugs_keyword_roll12",
    "bug_share_keyword_roll12",
    "label_coverage_roll12",
    "prs_roll12",
    "is_complete_month",
    "in_analysis_window",
]
CHANGEPOINT_COLUMNS = [
    "series",
    "pen",
    "n_breaks",
    "break_order",
    "change_month",
    "previous_month",
    "break_index",
]
WINDOW_SENSITIVITY_COLUMNS = [
    "window",
    "window_start",
    "window_end",
    "n_months",
    "series",
    "pen",
    "n_breaks",
    "break_order",
    "change_month",
    "previous_month",
    "break_index",
]
SHIFT_COLUMNS = [
    "break_month",
    "metric",
    "pre_mean",
    "post_mean",
    "difference",
    "ratio",
    "pct_change",
    "n_pre",
    "n_post",
]


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _to_utc(value: str | pd.Timestamp) -> pd.Timestamp:
    timestamp = pd.Timestamp(value)
    if timestamp.tzinfo is None:
        return timestamp.tz_localize("UTC")
    return timestamp.tz_convert("UTC")


def _month_floor(value: str | pd.Timestamp) -> pd.Timestamp:
    return _to_utc(value).floor("D").replace(day=1)


def _week_floor(value: str | pd.Timestamp) -> pd.Timestamp:
    timestamp = _to_utc(value).floor("D")
    return timestamp - pd.Timedelta(days=timestamp.weekday())


def build_monthly_table(
    issues: pd.DataFrame,
    *,
    coverage_start: str | pd.Timestamp,
    coverage_end: str | pd.Timestamp,
    analysis_start: str | pd.Timestamp = ANALYSIS_START,
    roll_window: int = 12,
) -> pd.DataFrame:
    """生成 RQ1 月度面板（含 PR、标签覆盖率、滚动均值与窗口标记）。"""
    required = {"kind", "created_at", "is_bug", "is_bug_keyword", "label_count", "number"}
    missing = sorted(required - set(issues.columns))
    if missing:
        raise ValueError(f"issues 缺少字段：{missing}")
    if roll_window < 2:
        raise ValueError("roll_window 至少为 2")

    frame = issues.copy()
    frame["created_at"] = pd.to_datetime(frame["created_at"], utc=True, errors="raise")
    if frame["created_at"].isna().any():
        raise ValueError("created_at 存在无法解析的日期")
    start = _to_utc(coverage_start)
    end = _to_utc(coverage_end)
    if end <= start:
        raise ValueError("coverage_end 必须晚于 coverage_start")

    # 面板范围由观察覆盖决定，而不是由首末记录决定；否则边界上的完整零月
    # 会被整段省略，PELT 与滚动均值将看不到真实的“零上报”区间。
    earliest = _month_floor(start)
    latest = _month_floor(end - pd.Timedelta(nanoseconds=1))
    months = pd.date_range(earliest, latest, freq="MS")

    issue_part = frame[frame["kind"] == "issue"].copy()
    if issue_part.empty:
        raise ValueError("issues 中没有 kind == 'issue' 的记录")
    issue_part["has_label"] = issue_part["label_count"].fillna(0).astype(int).gt(0)
    issue_month = issue_part.set_index("created_at").resample("MS").agg(
        total=("number", "count"),
        bugs=("is_bug", "sum"),
        bugs_keyword=("is_bug_keyword", "sum"),
        label_coverage=("has_label", "mean"),
    )

    pr_part = frame[frame["kind"] == "pr"]
    pr_month = (
        pr_part.set_index("created_at").resample("MS").size().rename("prs")
        if not pr_part.empty
        else pd.Series(dtype="int64", name="prs")
    )

    panel = issue_month.reindex(months)
    for column in ("total", "bugs", "bugs_keyword"):
        panel[column] = panel[column].fillna(0).astype(int)
    panel["label_coverage"] = panel["label_coverage"].where(panel["total"] > 0)
    panel["prs"] = pr_month.reindex(months).fillna(0).astype(int)

    denominator = panel["total"].where(panel["total"] > 0)
    panel["bug_share"] = panel["bugs"] / denominator
    panel["bug_share_keyword"] = panel["bugs_keyword"] / denominator

    complete = (months >= start) & (months + pd.offsets.MonthBegin(1) <= end)
    analysis_begin = _month_floor(analysis_start)
    in_window = complete & (months >= analysis_begin)

    panel["is_complete_month"] = complete
    panel["in_analysis_window"] = in_window
    mask = pd.Series(complete, index=months)
    for source, destination in ROLLING_COLUMNS.items():
        base = panel[source].where(mask)
        panel[destination] = base.rolling(roll_window, min_periods=roll_window).mean()

    for column in (
        "label_coverage",
        "bug_share",
        "bug_share_keyword",
        *ROLLING_COLUMNS.values(),
    ):
        panel[column] = panel[column].round(6)

    panel.index.name = "created_at"
    result = panel.reset_index()
    if len(result) != len(months):
        raise AssertionError("月度面板行数异常")
    return result[MONTHLY_COLUMNS]


def build_weekly_table(
    issues: pd.DataFrame,
    *,
    coverage_start: str | pd.Timestamp,
    coverage_end: str | pd.Timestamp,
    analysis_start: str | pd.Timestamp = ANALYSIS_START,
    analysis_end: str | pd.Timestamp | None = None,
    roll_window: int = WEEKLY_ROLL_WINDOW,
) -> pd.DataFrame:
    """生成 RQ1 周粒度诊断面板（UTC 周一开始、半开周桶）。

    周计数通常远小于月计数，且缺陷量常出现零周，因此这里只作为描述性
    分辨率补充；PELT 推断仍以月度面板为准。无记录周补 0，周总量为 0 时
    bug_share / label_coverage 留空，不把「没记录」写成 0 缺陷占比。
    """
    required = {
        "kind",
        "created_at",
        "is_bug",
        "is_bug_keyword",
        "label_count",
        "number",
    }
    missing = sorted(required - set(issues.columns))
    if missing:
        raise ValueError(f"issues 缺少字段：{missing}")
    if roll_window < 2:
        raise ValueError("roll_window 至少为 2")

    frame = issues.copy()
    frame["created_at"] = pd.to_datetime(frame["created_at"], utc=True, errors="raise")
    if frame["created_at"].isna().any():
        raise ValueError("created_at 存在无法解析的日期")
    start = _to_utc(coverage_start)
    end = _to_utc(coverage_end)
    if end <= start:
        raise ValueError("coverage_end 必须晚于 coverage_start")
    limit = end if analysis_end is None else _to_utc(analysis_end)
    if limit <= start:
        raise ValueError("analysis_end 必须晚于 coverage_start")

    frame["week_start"] = frame["created_at"].dt.normalize() - pd.to_timedelta(
        frame["created_at"].dt.weekday, unit="D"
    )
    # 与月度面板相同，由覆盖区间生成全部周桶，保留首尾无记录周。
    weeks = pd.date_range(
        _week_floor(start),
        _week_floor(end - pd.Timedelta(nanoseconds=1)),
        freq="7D",
    )
    week_ends = weeks + pd.Timedelta(days=7)

    issue_part = frame[frame["kind"] == "issue"].copy()
    if issue_part.empty:
        raise ValueError("issues 中没有 kind == 'issue' 的记录")
    issue_part["has_label"] = issue_part["label_count"].fillna(0).astype(int).gt(0)
    issue_week = issue_part.groupby("week_start").agg(
        total=("number", "count"),
        bugs=("is_bug", "sum"),
        bugs_keyword=("is_bug_keyword", "sum"),
        label_coverage=("has_label", "mean"),
    )
    pr_part = frame[frame["kind"] == "pr"]
    pr_week = (
        pr_part.groupby("week_start").size().rename("prs")
        if not pr_part.empty
        else pd.Series(dtype="int64", name="prs")
    )

    panel = issue_week.reindex(weeks)
    for column in ("total", "bugs", "bugs_keyword"):
        panel[column] = panel[column].fillna(0).astype(int)
    panel["label_coverage"] = panel["label_coverage"].where(panel["total"] > 0)
    panel["prs"] = pr_week.reindex(weeks).fillna(0).astype(int)

    denominator = panel["total"].where(panel["total"] > 0)
    panel["bug_share"] = panel["bugs"] / denominator
    panel["bug_share_keyword"] = panel["bugs_keyword"] / denominator

    complete = (weeks >= start) & (week_ends <= end)
    in_window = complete & (weeks >= _to_utc(analysis_start)) & (week_ends <= limit)
    panel["is_complete_week"] = complete
    panel["in_analysis_window"] = in_window
    mask = pd.Series(complete, index=weeks)
    for source, destination in WEEKLY_ROLLING_COLUMNS.items():
        base = panel[source].where(mask)
        panel[destination] = base.rolling(roll_window, min_periods=roll_window).mean()
    # 周比率用 13 周合计的 bugs / total，避免零 issue 周把整段滚动占比变成缺失；
    # 这与月度面板对"月度占比再平均"的口径不同，故在字段名/文档中明确区分。
    rolling_denominator = panel["total_roll13"].where(panel["total_roll13"] > 0)
    panel["bug_share_roll13"] = panel["bugs_roll13"] / rolling_denominator
    panel["bug_share_keyword_roll13"] = panel["bugs_keyword_roll13"] / rolling_denominator

    for column in (
        "label_coverage",
        "bug_share",
        "bug_share_keyword",
        "bug_share_roll13",
        "bug_share_keyword_roll13",
        *WEEKLY_ROLLING_COLUMNS.values(),
    ):
        panel[column] = panel[column].round(6)

    panel.index.name = "week_start"
    result = panel.reset_index()
    result.insert(1, "week_end", week_ends)
    if len(result) != len(weeks):
        raise AssertionError("周面板行数异常")
    return result[WEEKLY_COLUMNS]


def pelt_changepoints(
    monthly: pd.DataFrame,
    *,
    series: Sequence[str] = PELT_SERIES,
    penalties: Sequence[float] = DEFAULT_PENALTIES,
    model: str = PELT_MODEL,
    min_size: int = PELT_MIN_SIZE,
) -> pd.DataFrame:
    """对分析窗口内每个月序列运行 PELT，返回 long 表。

    ``change_month`` 是新段的第一个月，``previous_month`` 是旧段的最后一个月：
    两者之间的边界即 PELT 输出的变点。没有检出变点的序列/惩罚组合也会保留一行
    （``n_breaks == 0``），避免把“没运行”与“未检出”混在一起。
    """
    if "in_analysis_window" not in monthly.columns:
        raise ValueError("monthly 缺少 in_analysis_window")
    window = monthly.loc[monthly["in_analysis_window"].astype(bool)].reset_index(drop=True)
    if window.empty:
        raise ValueError("分析窗口为空")
    if min_size < 1:
        raise ValueError("min_size 必须为正整数")
    penalties = tuple(float(value) for value in penalties)
    if not penalties or any(value <= 0 for value in penalties):
        raise ValueError("penalties 必须为正数")

    rows: list[dict] = []
    for name in series:
        if name not in window.columns:
            raise ValueError(f"monthly 缺少序列 {name}")
        signal = window[name].to_numpy(dtype=float)
        if np.isnan(signal).any():
            raise ValueError(f"序列 {name} 在分析窗口内有缺失值")
        fit = rpt.Pelt(model=model, min_size=int(min_size)).fit(signal.reshape(-1, 1))

        for pen in penalties:
            if len(signal) < 2 * min_size:
                breaks: list[int] = []
            else:
                try:
                    breaks = list(fit.predict(pen=pen))
                except Exception as exc:  # ruptures 在退化序列上会抛无可读错误
                    raise RuntimeError(f"PELT 失败：series={name}, pen={pen}") from exc
            break_indices = [int(index) for index in breaks if 0 < int(index) < len(signal)]
            n_breaks = len(break_indices)
            if not break_indices:
                rows.append(
                    {
                        "series": name,
                        "pen": pen,
                        "n_breaks": 0,
                        "break_order": None,
                        "change_month": None,
                        "previous_month": None,
                        "break_index": None,
                    }
                )
                continue
            for order, index in enumerate(break_indices, 1):
                rows.append(
                    {
                        "series": name,
                        "pen": pen,
                        "n_breaks": n_breaks,
                        "break_order": order,
                        "change_month": window["created_at"].iloc[index].strftime("%Y-%m"),
                        "previous_month": window["created_at"].iloc[index - 1].strftime("%Y-%m"),
                        "break_index": index,
                    }
                )

    result = pd.DataFrame(rows, columns=CHANGEPOINT_COLUMNS)
    for column in ("n_breaks", "break_order", "break_index"):
        result[column] = result[column].astype("Int64")
    return result


def restrict_analysis_window(
    monthly: pd.DataFrame,
    *,
    analysis_start: str | pd.Timestamp,
) -> pd.DataFrame:
    """在完整月度面板上重新设定分析起点，不修改原表。"""
    required = {"created_at", "is_complete_month"}
    missing = sorted(required - set(monthly.columns))
    if missing:
        raise ValueError(f"monthly 缺少字段：{missing}")
    result = monthly.copy()
    start = _month_floor(analysis_start)
    result["in_analysis_window"] = result["is_complete_month"].astype(bool) & (
        result["created_at"] >= start
    )
    return result


def pelt_window_sensitivity(
    monthly: pd.DataFrame,
    *,
    windows: Sequence[tuple[str, str | pd.Timestamp]],
    penalties: Sequence[float] = DEFAULT_PENALTIES,
    model: str = PELT_MODEL,
    min_size: int = PELT_MIN_SIZE,
) -> pd.DataFrame:
    """以不同起点重跑同一 PELT 设置，返回每个窗口的 long 变点表。

    所有窗口使用相同的终点与 PELT 参数；``break_index`` 相对于各窗口自己的
    月度序列。没有检出变点时同样保留 ``n_breaks == 0`` 的显式行。
    """
    if not windows:
        raise ValueError("windows 不能为空")
    frames: list[pd.DataFrame] = []
    for label, analysis_start in windows:
        restricted = restrict_analysis_window(monthly, analysis_start=analysis_start)
        selected = restricted.loc[restricted["in_analysis_window"]]
        if selected.empty:
            raise ValueError(f"窗口 {label} 为空")
        points = pelt_changepoints(
            restricted,
            penalties=penalties,
            model=model,
            min_size=min_size,
        )
        points["window"] = label
        points["window_start"] = selected["created_at"].iloc[0].strftime("%Y-%m")
        points["window_end"] = selected["created_at"].iloc[-1].strftime("%Y-%m")
        points["n_months"] = len(selected)
        frames.append(points[WINDOW_SENSITIVITY_COLUMNS])
    return pd.concat(frames, ignore_index=True)[WINDOW_SENSITIVITY_COLUMNS]


def pelt_results_nested(changepoints: pd.DataFrame) -> dict[str, dict[str, list[str]]]:
    """把 long 变点表转成写 metadata 用的嵌套结构。"""
    results: dict[str, dict[str, list[str]]] = {}
    for series in PELT_SERIES:
        subset = changepoints[changepoints["series"] == series]
        results[series] = {}
        for pen in sorted(subset["pen"].unique()):
            points = subset[
                (np.isclose(subset["pen"], pen)) & subset["change_month"].notna()
            ]["change_month"].tolist()
            results[series][f"{float(pen):g}"] = points
    return results


def default_breaks(
    changepoints: pd.DataFrame,
    *,
    series: str = "bugs",
    pen: float = DEFAULT_PEN,
) -> list[str]:
    """返回主口径/主惩罚下检出的变点月份（按时间顺序）。"""
    subset = changepoints[
        (changepoints["series"] == series) & np.isclose(changepoints["pen"], pen)
    ]
    return subset.loc[subset["change_month"].notna(), "change_month"].tolist()


def shift_summary(
    monthly: pd.DataFrame,
    break_months: Sequence[str],
    *,
    metrics: Sequence[str] = SHIFT_METRICS,
) -> pd.DataFrame:
    """描述每个候选变点前后的月度均值变化（不计算 p 值、不作因果解释）。"""
    window = monthly.loc[monthly["in_analysis_window"].astype(bool)].copy()
    if window.empty:
        raise ValueError("分析窗口为空")
    missing = sorted(set(metrics) - set(window.columns))
    if missing:
        raise ValueError(f"monthly 缺少指标：{missing}")

    rows: list[dict] = []
    for value in break_months:
        month = pd.Timestamp(f"{value}-01") if len(str(value)) == 7 else pd.Timestamp(value)
        month = _to_utc(month).floor("D").replace(day=1)
        pre = window[window["created_at"] < month]
        post = window[window["created_at"] >= month]
        if pre.empty or post.empty:
            continue
        for metric in metrics:
            pre_mean = float(pre[metric].mean())
            post_mean = float(post[metric].mean())
            ratio = post_mean / pre_mean if pre_mean != 0 else float("nan")
            rows.append(
                {
                    "break_month": month.strftime("%Y-%m"),
                    "metric": metric,
                    "pre_mean": pre_mean,
                    "post_mean": post_mean,
                    "difference": post_mean - pre_mean,
                    "ratio": ratio,
                    "pct_change": (ratio - 1.0) * 100.0 if np.isfinite(ratio) else float("nan"),
                    "n_pre": len(pre),
                    "n_post": len(post),
                }
            )
    if not rows:
        return pd.DataFrame(columns=SHIFT_COLUMNS)
    frame = pd.DataFrame(rows)
    for column in ("pre_mean", "post_mean", "difference", "ratio", "pct_change"):
        frame[column] = frame[column].round(6)
    return frame[SHIFT_COLUMNS]


def load_major_releases(path: Path) -> pd.DataFrame:
    """读取共享正式发布清单中的 major 版本，仅用于图上的项目史标记。"""
    releases = pd.read_csv(path, encoding="utf-8-sig")
    if "kind" not in releases.columns or "release_date" not in releases.columns:
        raise ValueError(f"{path} 缺少 kind 或 release_date")
    major = releases.loc[releases["kind"] == "major"].copy()
    major["release_date"] = pd.to_datetime(major["release_date"], utc=True, errors="raise")
    return major.sort_values(["release_date", "tag"]).reset_index(drop=True)
