"""RQ1：缺陷上报率的时间演化、结构变点与上报行为漂移校正。

输出：
  figures/rq1_monthly_activity.png         月度 issue/缺陷量与活动对比
  figures/rq1_bug_share.png                缺陷占比与标签覆盖率
  figures/rq1_changepoint_sensitivity.png  PELT 惩罚系数敏感性
  figures/rq1_weekly_activity.png          周粒度描述性诊断（13 周滚动）
  data/processed/rq1_monthly.csv           月度明细
  data/processed/rq1_weekly.csv            周粒度诊断明细（周一 UTC 周桶）
  data/processed/rq1_changepoints.csv      PELT 检出变点（long 表，含未检出记录）
  data/processed/rq1_window_sensitivity.csv 2015/2018 起点的 PELT 窗口稳健性
  data/processed/rq1_shift_summary.csv     主口径候选变点前后的均值对比
  data/processed/rq1_changepoints_meta.json 输入、窗口、参数与结果审计

主分析窗口固定为 2015-01 至最后一个完整月；2010–2014 只作背景展示。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import pandas as pd
import ruptures as rpt

from analysis.common import PALETTE, footnote, load, save, setup
from analysis.rq1_timeseries import (
    ANALYSIS_START,
    DEFAULT_PEN,
    DEFAULT_PENALTIES,
    PELT_MIN_SIZE,
    PELT_MODEL,
    PELT_SERIES,
    SECONDARY_ANALYSIS_START,
    build_monthly_table,
    build_weekly_table,
    default_breaks,
    load_major_releases,
    pelt_changepoints,
    pelt_results_nested,
    pelt_window_sensitivity,
    sha256_file,
    shift_summary,
)
from scripts.config import PROCESSED, ROOT

MANIFEST_PATH = ROOT / "MANIFEST.json"
RELEASE_INVENTORY = PROCESSED / "rq3_release_inventory.csv"


def _load_snapshot() -> dict:
    if not MANIFEST_PATH.exists():
        raise SystemExit("缺少根 MANIFEST.json；先运行 python -m scripts.freeze_snapshot")
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    entries = {entry["path"]: entry for entry in manifest["files"]["processed"]}
    issues_entry = entries.get("data/processed/issues.csv")
    if not issues_entry:
        raise SystemExit("根 MANIFEST.json 中没有 data/processed/issues.csv")
    issues_path = PROCESSED / "issues.csv"
    if not issues_path.exists():
        raise SystemExit("缺少 data/processed/issues.csv")
    actual = sha256_file(issues_path)
    if actual != issues_entry["sha256"]:
        raise SystemExit(
            "issues.csv 与根 MANIFEST.json 不一致；请先运行 "
            "python -m scripts.freeze_snapshot 或核对当前冻结快照"
        )
    return manifest


def _parse_penalties(text: str) -> tuple[float, ...]:
    values: list[float] = []
    for token in text.split(","):
        token = token.strip()
        if not token:
            continue
        try:
            value = float(token)
        except ValueError as exc:
            raise SystemExit(f"无法解析惩罚系数：{token!r}") from exc
        if value <= 0:
            raise SystemExit("惩罚系数必须为正数")
        values.append(value)
    if not values:
        raise SystemExit("至少需要一个惩罚系数")
    return tuple(values)


def _month_ts(value: str) -> pd.Timestamp:
    return pd.Timestamp(f"{value}-01", tz="UTC")


def _naive(value: pd.Timestamp) -> datetime:
    timestamp = pd.Timestamp(value)
    if timestamp.tzinfo is not None:
        timestamp = timestamp.tz_convert("UTC").tz_localize(None)
    return timestamp.to_pydatetime()


def _input_hash(path: Path) -> dict:
    with path.open(encoding="utf-8-sig") as fh:
        rows = max(sum(1 for _ in fh) - 1, 0)
    return {
        "path": path.relative_to(ROOT).as_posix(),
        "sha256": sha256_file(path),
        "rows": rows,
    }


def _shade_background(ax: plt.Axes, plot_start: datetime, analysis_start: datetime) -> None:
    if plot_start < analysis_start:
        ax.axvspan(
            plot_start,
            analysis_start,
            facecolor="#EAEAEA",
            edgecolor="none",
            alpha=0.7,
            zorder=0,
        )


def _mark_release_events(
    axes: list[plt.Axes],
    releases: pd.DataFrame,
    *,
    label_axis: plt.Axes | None = None,
) -> None:
    for ax in axes:
        for _, row in releases.iterrows():
            ax.axvline(
                _naive(row["release_date"]),
                color="#8A8A8A",
                linestyle=(0, (2, 2)),
                linewidth=0.8,
                alpha=0.65,
                zorder=1,
            )
        if label_axis is ax:
            for _, row in releases.iterrows():
                ax.text(
                    _naive(row["release_date"]),
                    0.98,
                    row["tag"],
                    transform=ax.get_xaxis_transform(),
                    rotation=90,
                    ha="right",
                    va="top",
                    fontsize=7.5,
                    color="#666666",
                )


def _mark_candidates(
    axes: list[plt.Axes],
    candidate_months: list[str],
    *,
    label_axis: plt.Axes | None = None,
) -> None:
    for ax in axes:
        for month in candidate_months:
            ax.axvline(
                _naive(_month_ts(month)),
                color="#8B1A1A",
                linestyle="--",
                linewidth=1.2,
                zorder=2,
            )
        if label_axis is ax:
            for month in candidate_months:
                ax.text(
                    _naive(_month_ts(month)),
                    0.78,
                    f"候选 {month}",
                    transform=ax.get_xaxis_transform(),
                    ha="center",
                    va="top",
                    fontsize=8,
                    color="#8B1A1A",
                    bbox={"boxstyle": "round,pad=0.15", "fc": "white", "ec": "none", "alpha": 0.78},
                )


def _setup_x_axis(ax: plt.Axes, label: str = "时间（月，UTC；完整月）") -> None:
    ax.xaxis.set_major_locator(mdates.YearLocator(2))
    ax.xaxis.set_minor_locator(mdates.MonthLocator(bymonth=[1, 7]))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    ax.grid(True, axis="y", alpha=0.25)
    ax.set_xlabel(label)


def _plot_activity(
    monthly: pd.DataFrame,
    releases: pd.DataFrame,
    candidate_months: list[str],
    analysis_start: pd.Timestamp,
    *,
    snapshot_id: str,
    primary_pen: float,
) -> None:
    plot = monthly.loc[monthly["is_complete_month"]].copy()
    if plot.empty:
        raise ValueError("没有完整月可用于绘图")
    dates = [_naive(value) for value in plot["created_at"]]
    plot_start = dates[0]
    analysis_start = _naive(analysis_start)

    fig, (top, bottom) = plt.subplots(
        2,
        1,
        figsize=(12.5, 7.2),
        sharex=True,
        gridspec_kw={"height_ratios": [1.75, 1.0]},
    )
    _shade_background(top, plot_start, analysis_start)
    _shade_background(bottom, plot_start, analysis_start)
    _mark_release_events([top, bottom], releases, label_axis=top)
    _mark_candidates([top, bottom], candidate_months, label_axis=top)

    top.bar(
        dates,
        plot["total"],
        width=18,
        color=PALETTE[0],
        alpha=0.30,
        label="全部 issue（月）",
        zorder=2,
    )
    top.bar(
        dates,
        plot["bugs"],
        width=18,
        color=PALETTE[1],
        alpha=0.85,
        label="缺陷 issue（月）",
        zorder=3,
    )
    top.plot(
        dates,
        plot["total_roll12"],
        color="#1F4E79",
        linewidth=1.6,
        label="全部 issue · 12 月滚动",
        zorder=4,
    )
    top.plot(
        dates,
        plot["bugs_roll12"],
        color="#8B2E1F",
        linewidth=1.8,
        label="缺陷 issue · 12 月滚动",
        zorder=5,
    )
    top.set_ylabel("数量（条/月）")
    top.set_title("RQ1-a  Flask 月度 issue 与缺陷上报量")
    top.set_ylim(0, float(max(plot["total"].max(), plot["total_roll12"].max())) * 1.18)
    top.legend(loc="upper left", ncol=2, fontsize=8, framealpha=0.92)
    top.grid(True, axis="y", alpha=0.25)

    bottom.plot(
        dates,
        plot["total_roll12"],
        color=PALETTE[0],
        linewidth=1.7,
        label="issue · 12 月滚动",
    )
    bottom.plot(
        dates,
        plot["prs_roll12"],
        color=PALETTE[3],
        linewidth=1.7,
        linestyle="--",
        label="PR · 12 月滚动",
    )
    bottom.set_ylabel("数量（条/月）")
    bottom.set_title("RQ1-b  上报活动（issue）与代码贡献活动（PR）的滚动对比")
    bottom.set_ylim(bottom=0)
    bottom.legend(loc="upper left", fontsize=8, framealpha=0.92)
    _setup_x_axis(bottom)

    for ax in (top, bottom):
        ax.set_xlim(dates[0] - pd.Timedelta(days=15), dates[-1] + pd.Timedelta(days=15))

    release_text = " / ".join(releases["tag"].tolist())
    if candidate_months:
        candidate_text = (
            f"红虚线为主口径 PELT 在 pen={primary_pen:g} 下的候选变点，仅作探索性提示。"
        )
    else:
        candidate_text = f"主口径 PELT 在 pen={primary_pen:g} 下未检出候选变点。"
    footnote(
        bottom,
        f"样本：pallets/flask 根 MANIFEST.json（{str(snapshot_id)[:10]} 快照）；仅完整月。"
        f"灰底为分析起点前的背景期，主分析从 {analysis_start:%Y-%m} 开始。"
        "缺陷 = is_bug（有标签用标签，否则标题关键词）；"
        f"灰虚线为 {release_text or '无'} major 发布。"
        + candidate_text,
    )
    save(fig, "rq1_monthly_activity.png")


def _plot_share(
    monthly: pd.DataFrame,
    releases: pd.DataFrame,
    candidate_months: list[str],
    analysis_start: pd.Timestamp,
    *,
    primary_pen: float,
) -> None:
    plot = monthly.loc[monthly["is_complete_month"]].copy()
    if plot.empty:
        raise ValueError("没有完整月可用于绘图")
    dates = [_naive(value) for value in plot["created_at"]]
    plot_start = dates[0]
    analysis_start = _naive(analysis_start)

    fig, (top, bottom) = plt.subplots(
        2,
        1,
        figsize=(12.5, 6.8),
        sharex=True,
        gridspec_kw={"height_ratios": [1.35, 1.0]},
    )
    _shade_background(top, plot_start, analysis_start)
    _shade_background(bottom, plot_start, analysis_start)
    _mark_release_events([top, bottom], releases)
    _mark_candidates([top, bottom], candidate_months)

    top.plot(dates, plot["bug_share"], color=PALETTE[1], linewidth=0.7, alpha=0.30)
    top.plot(
        dates,
        plot["bug_share_roll12"],
        color=PALETTE[1],
        linewidth=1.8,
        label="缺陷占比（主口径，12 月滚动）",
    )
    top.plot(dates, plot["bug_share_keyword"], color=PALETTE[0], linewidth=0.7, alpha=0.30)
    top.plot(
        dates,
        plot["bug_share_keyword_roll12"],
        color=PALETTE[0],
        linewidth=1.6,
        label="缺陷占比（仅关键词，12 月滚动）",
    )
    top.set_ylabel("缺陷 issue / 全部 issue")
    top.set_title("RQ1-c  缺陷占比：主口径与仅关键词口径")
    top.set_ylim(0, 1)
    top.legend(loc="upper right", fontsize=8, framealpha=0.92)

    bottom.plot(dates, plot["label_coverage"], color=PALETTE[2], linewidth=0.7, alpha=0.35)
    bottom.plot(
        dates,
        plot["label_coverage_roll12"],
        color=PALETTE[2],
        linewidth=1.8,
        label="标签覆盖率（12 月滚动）",
    )
    bottom.set_ylabel("有标签的 issue 占比")
    bottom.set_title("RQ1-d  标签覆盖率（至少一个标签的 issue 占比）")
    bottom.set_ylim(0, 1)
    bottom.legend(loc="upper right", fontsize=8, framealpha=0.92)
    _setup_x_axis(bottom)

    for ax in (top, bottom):
        ax.set_xlim(dates[0] - pd.Timedelta(days=15), dates[-1] + pd.Timedelta(days=15))

    candidate_text = (
        f"红虚线为主口径 PELT 在 pen={primary_pen:g} 下的候选变点。"
        if candidate_months
        else f"主口径 PELT 在 pen={primary_pen:g} 下未检出候选变点。"
    )
    footnote(
        bottom,
        "样本同图 1；细线为月度值，粗线为 12 个月滚动均值。"
        "主口径有标签时使用标签，无标签时退化为标题关键词；仅关键词口径完全忽略标签。"
        "标签覆盖率是至少一个 label 的 issue 比例，不是缺陷判定正确率。"
        "灰虚线为 major 发布。" + candidate_text,
    )
    save(fig, "rq1_bug_share.png")


def _plot_weekly_diagnostic(
    weekly: pd.DataFrame,
    releases: pd.DataFrame,
    candidate_months: list[str],
    *,
    snapshot_id: str,
    primary_pen: float,
    zero_bug_ratio: float,
    zero_issue_ratio: float,
) -> None:
    plot = weekly.loc[weekly["in_analysis_window"]].copy()
    if plot.empty:
        raise ValueError("没有完整周可用于绘图")
    dates = [_naive(value) for value in plot["week_start"]]

    fig, (top, bottom) = plt.subplots(
        2,
        1,
        figsize=(12.5, 7.0),
        sharex=True,
        gridspec_kw={"height_ratios": [1.45, 1.0]},
    )
    _mark_release_events([top, bottom], releases, label_axis=top)
    _mark_candidates([top, bottom], candidate_months, label_axis=top)

    top.plot(
        dates,
        plot["total_roll13"],
        color=PALETTE[0],
        linewidth=1.7,
        label="全部 issue · 13 周滚动",
    )
    top.plot(
        dates,
        plot["bugs_roll13"],
        color=PALETTE[1],
        linewidth=1.7,
        label="缺陷 issue · 13 周滚动",
    )
    top.set_ylabel("数量（条/周）")
    top.set_title("RQ1-f  周粒度诊断：issue 与缺陷的 13 周滚动")
    top.set_ylim(0, float(plot["total_roll13"].max()) * 1.16)
    top.legend(loc="upper left", fontsize=8, framealpha=0.92)
    top.grid(True, axis="y", alpha=0.25)

    bottom.plot(
        dates,
        plot["bug_share_roll13"],
        color=PALETTE[1],
        linewidth=1.7,
        label="缺陷占比（13 周合计 bugs / total）",
    )
    bottom.set_ylabel("比例")
    bottom.set_title("RQ1-g  缺陷占比（13 周滚动，主口径）")
    bottom.set_ylim(0, 1)
    bottom.legend(loc="upper right", fontsize=8, framealpha=0.92)
    _setup_x_axis(bottom, "时间（周，UTC；周一开始）")

    for ax in (top, bottom):
        ax.set_xlim(dates[0] - pd.Timedelta(days=7), dates[-1] + pd.Timedelta(days=7))

    release_text = " / ".join(releases["tag"].tolist())
    candidate_text = (
        f"红虚线为主口径 PELT 在 pen={primary_pen:g} 下的候选点。"
        if candidate_months
        else f"主口径 PELT 在 pen={primary_pen:g} 下未检出候选点。"
    )
    footnote(
        bottom,
        f"样本：pallets/flask 根 MANIFEST.json（{str(snapshot_id)[:10]} 快照）；"
        f"周桶为 UTC 周一开始的 7 天半开区间；13 周滚动只用完整周（min_periods=13）；"
        f"周内无 issue {zero_issue_ratio:.1%}、无缺陷 {zero_bug_ratio:.1%}。\n"
        "图中只画 13 周滚动（原始周值见 rq1_weekly.csv）；周粒度仅作描述性诊断，"
        f"PELT 仍使用月度面板。灰虚线为 {release_text or '无'} major 发布。"
        + candidate_text,
    )
    save(fig, "rq1_weekly_activity.png")


def _plot_sensitivity_figure(
    monthly: pd.DataFrame,
    changepoints: pd.DataFrame,
    releases: pd.DataFrame,
    *,
    penalties: tuple[float, ...],
) -> None:
    window = monthly.loc[monthly["in_analysis_window"]].copy()
    if window.empty:
        raise ValueError("分析窗口为空")
    x_min = _naive(window["created_at"].iloc[0])
    x_max = _naive(window["created_at"].iloc[-1])
    colors = {"bugs": PALETTE[1], "total": PALETTE[0], "bugs_keyword": PALETTE[2]}
    titles = {
        "bugs": "RQ1-e1  缺陷 issue（主口径）",
        "total": "RQ1-e2  全部 issue",
        "bugs_keyword": "RQ1-e3  缺陷 issue（仅关键词）",
    }
    penalty_values = sorted(float(value) for value in penalties)
    fig, axes = plt.subplots(
        len(PELT_SERIES),
        1,
        figsize=(12.5, 7.0),
        sharex=True,
    )
    for index, (ax, series) in enumerate(zip(axes, PELT_SERIES)):
        color = colors[series]
        _mark_release_events(
            [ax],
            releases,
            label_axis=ax if index == 0 else None,
        )
        subset = changepoints[
            (changepoints["series"] == series) & changepoints["change_month"].notna()
        ]
        if subset.empty:
            xs: list[datetime] = []
            ys: list[float] = []
            labels: list[str] = []
        else:
            xs = [_naive(_month_ts(value)) for value in subset["change_month"]]
            ys = [float(value) for value in subset["pen"]]
            labels = list(subset["change_month"])
        ax.scatter(xs, ys, s=72, color=color, edgecolors="white", linewidths=0.6, zorder=4)
        for x, y, label in zip(xs, ys, labels):
            ax.annotate(
                label,
                (x, y),
                xytext=(0, 8),
                textcoords="offset points",
                ha="center",
                va="bottom",
                fontsize=8,
                color=color,
            )
        detected = set(float(value) for value in subset["pen"])
        for pen in penalty_values:
            if pen not in detected:
                ax.text(
                    0.995,
                    pen,
                    "未检出",
                    transform=ax.get_yaxis_transform(),
                    ha="right",
                    va="center",
                    fontsize=8,
                    color="#8A8A8A",
                )
        ax.set_ylabel("pen")
        ax.set_title(titles[series])
        ax.set_yticks(penalty_values)
        ax.set_ylim(0, max(penalty_values) + 5)
        ax.set_xlim(x_min - pd.Timedelta(days=15), x_max + pd.Timedelta(days=15))
        ax.grid(True, axis="x", alpha=0.25)
    _setup_x_axis(axes[-1])
    penalty_text = "/".join(f"{value:g}" for value in penalty_values)
    release_text = " / ".join(releases["tag"].tolist())
    footnote(
        axes[-1],
        f"点 = 新段第一个月；PELT（ruptures {rpt.__version__}，model=rbf，"
        f"min_size={PELT_MIN_SIZE}，pen={penalty_text}）。窗口 "
        f"{window['created_at'].iloc[0]:%Y-%m}–{window['created_at'].iloc[-1]:%Y-%m}；"
        "空白行（未检出）表示该惩罚系数下未检出变点。"
        f"灰虚线为 {release_text or '无'} major 发布。",
    )
    save(fig, "rq1_changepoint_sensitivity.png")


def _build_meta(
    *,
    snapshot: dict,
    issues_path: Path,
    release_path: Path,
    monthly: pd.DataFrame,
    weekly: pd.DataFrame,
    weekly_zero_issue_ratio: float,
    weekly_zero_bug_ratio: float,
    changepoints: pd.DataFrame,
    window_sensitivity: pd.DataFrame,
    primary_candidates: list[str],
    penalties: tuple[float, ...],
    default_pen: float,
) -> dict:
    window = monthly.loc[monthly["in_analysis_window"]]
    weekly_window = weekly.loc[weekly["in_analysis_window"]]
    if window.empty:
        raise ValueError("分析窗口为空")
    if weekly_window.empty:
        raise ValueError("周粒度分析窗口为空")
    release_events = load_major_releases(release_path)
    results = pelt_results_nested(changepoints)
    sensitivity_results = {
        label: pelt_results_nested(group)
        for label, group in window_sensitivity.groupby("window", sort=False)
    }
    window_rows = (
        window_sensitivity[["window", "window_start", "window_end", "n_months"]]
        .drop_duplicates()
        .to_dict(orient="records")
    )
    return {
        "table": "rq1_timeseries",
        "stage": "RQ1",
        "status": "descriptive_exploratory",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "generator": "python -m analysis.01_overview",
        "snapshot": {
            "snapshot_id": snapshot.get("snapshot_id"),
            "C_start": snapshot.get("coverage", {}).get("C_start"),
            "C_end": snapshot.get("coverage", {}).get("C_end"),
            "manifest": "MANIFEST.json",
            "manifest_sha256": sha256_file(MANIFEST_PATH),
        },
        "inputs": {
            "issues": _input_hash(issues_path),
            "release_inventory": _input_hash(release_path),
        },
        "window": {
            "analysis_start": window["created_at"].iloc[0].strftime("%Y-%m"),
            "analysis_end": window["created_at"].iloc[-1].strftime("%Y-%m"),
            "months": len(window),
            "complete_months_only": True,
            "background_start": monthly.loc[monthly["is_complete_month"]]["created_at"].iloc[0].strftime("%Y-%m"),
            "early_years_note": "分析起点之前的月份只用于背景展示，不进入 PELT 分析窗口。",
        },
        "defect_definition": {
            "primary": "issues.csv:is_bug（有标签时按标签，否则按标题关键词；继承仓库规则，尚未由 P2 人工标注确认）",
            "alternative": "issues.csv:is_bug_keyword（只按标题关键词，完全忽略标签）",
            "label_coverage": "issue 记录中 label_count>0 的比例",
        },
        "monthly_panel": {
            "aggregation": "created_at（UTC）按月聚合；total 只计 kind == issue，PR 单独为 prs",
            "shares": "bugs / total、bugs_keyword / total，分母为 0 时缺失",
            "rolling": "12 个月滚动均值；仅用完整月，min_periods=12",
            "analysis_window": (
                f"完整月且 >= {window['created_at'].iloc[0].strftime('%Y-%m')}"
            ),
            "complete_month": "完全落在根 MANIFEST.coverage 的 UTC 半开区间 [C_start, C_end) 内",
        },
        "weekly_diagnostic": {
            "week_definition": "周一 00:00 UTC 起的 7 天半开周桶",
            "weeks": len(weekly_window),
            "start": weekly_window["week_start"].iloc[0].strftime("%Y-%m-%d"),
            "end": weekly_window["week_end"].iloc[-1].strftime("%Y-%m-%d"),
            "rolling": "13 周滚动均值/合计（min_periods=13）；计数为周均，占比为 13 周合计 bugs / total",
            "zero_issue_week_ratio": round(weekly_zero_issue_ratio, 6),
            "zero_defect_week_ratio": round(weekly_zero_bug_ratio, 6),
            "usage": "描述性分辨率补充，不输入 PELT；PELT 仍使用月度计数",
        },
        "behavior_drift_diagnostics": {
            "activity_normalization": "用 bug_share = bugs / total 校正 issue 总量变化；同时展示 issue 与 PR 的 12 月滚动活动",
            "definition_drift": "用 is_bug_keyword（完全忽略标签）复核主口径 is_bug，并展示 label_coverage 的变化",
            "pelt_note": "PELT 的惩罚系数在方法论中按月度缺陷量校准；对所占比例不另做同数值 PELT，避免把尺度差异当作结构差异，改用候选变点前后均值与 12 月滚动占比描述。",
        },
        "pelt": {
            "library": "ruptures",
            "version": rpt.__version__,
            "model": PELT_MODEL,
            "min_size": PELT_MIN_SIZE,
            "series": list(PELT_SERIES),
            "penalties": list(penalties),
            "default_pen": default_pen,
            "convention": "change_month 是新段第一个月，previous_month 是旧段最后一个月；边界在两者之间。",
        },
        "results": results,
        "window_sensitivity": {
            "definition": (
                "同一终点、同一 PELT 设置下只改变分析起点；2018-01 对应 W1 的"
                "2018 年后子集稳健性检查；break_index 相对于各窗口自己的序列。"
            ),
            "windows": [
                {
                    "window": str(row["window"]),
                    "start": str(row["window_start"]),
                    "end": str(row["window_end"]),
                    "months": int(row["n_months"]),
                }
                for row in window_rows
            ],
            "results": sensitivity_results,
        },
        "primary_candidates": primary_candidates,
        "major_releases": [
            {"tag": row["tag"], "release_date": _naive(row["release_date"]).strftime("%Y-%m-%d")}
            for _, row in release_events.iterrows()
        ],
        "interpretation_boundary": (
            "PELT 只描述序列均值结构变化，不作因果解释；pen 敏感性及行为漂移校正结果"
            "须与图表一并阅读。"
        ),
    }


def _write_csv(frame: pd.DataFrame, filename: str) -> Path:
    path = PROCESSED / filename
    frame.to_csv(path, index=False, encoding="utf-8-sig", lineterminator="\n")
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description="RQ1 时间序列与变点检测")
    parser.add_argument(
        "--penalties",
        default=",".join(f"{value:g}" for value in DEFAULT_PENALTIES),
        help="PELT 惩罚系数，逗号分隔（默认 5,10,20）",
    )
    parser.add_argument("--pen", type=float, default=DEFAULT_PEN, help="主分析惩罚系数")
    parser.add_argument(
        "--analysis-start",
        default=ANALYSIS_START,
        help="主分析窗口起点（默认 2015-01-01；2010–2014 只作背景）",
    )
    args = parser.parse_args()

    penalties = _parse_penalties(args.penalties)
    if not any(abs(value - args.pen) < 1e-9 for value in penalties):
        raise SystemExit("--pen 必须包含在 --penalties 中")
    analysis_start = pd.Timestamp(args.analysis_start)
    if analysis_start.tzinfo is None:
        analysis_start = analysis_start.tz_localize("UTC")
    else:
        analysis_start = analysis_start.tz_convert("UTC")

    setup()
    snapshot = _load_snapshot()
    issues = load("issues.csv", parse_dates=["created_at"])
    monthly = build_monthly_table(
        issues,
        coverage_start=snapshot["coverage"]["C_start"],
        coverage_end=snapshot["coverage"]["C_end"],
        analysis_start=analysis_start,
    )
    window = monthly.loc[monthly["in_analysis_window"]]
    weekly_limit = window["created_at"].iloc[-1] + pd.offsets.MonthBegin(1)
    weekly = build_weekly_table(
        issues,
        coverage_start=snapshot["coverage"]["C_start"],
        coverage_end=snapshot["coverage"]["C_end"],
        analysis_start=window["created_at"].iloc[0],
        analysis_end=weekly_limit,
    )
    weekly_window = weekly.loc[weekly["in_analysis_window"]]
    if weekly_window.empty:
        raise SystemExit("周粒度分析窗口为空")
    weekly_zero_issue_ratio = float((weekly_window["total"] == 0).mean())
    weekly_zero_bug_ratio = float((weekly_window["bugs"] == 0).mean())
    changepoints = pelt_changepoints(monthly, penalties=penalties)
    primary_candidates = default_breaks(changepoints, pen=args.pen)
    sensitivity_windows: list[tuple[str, pd.Timestamp]] = [
        (window["created_at"].iloc[0].strftime("%Y-%m"), window["created_at"].iloc[0])
    ]
    secondary_start = pd.Timestamp(SECONDARY_ANALYSIS_START, tz="UTC")
    if secondary_start > window["created_at"].iloc[0]:
        sensitivity_windows.append(("2018-01", secondary_start))
    window_sensitivity = pelt_window_sensitivity(
        monthly,
        windows=sensitivity_windows,
        penalties=penalties,
    )
    shift = shift_summary(monthly, primary_candidates)
    if not RELEASE_INVENTORY.exists():
        raise SystemExit(
            "缺少 data/processed/rq3_release_inventory.csv，无法标注 major 发布；"
            "请先同步 main 上的发布清单"
        )
    releases = load_major_releases(RELEASE_INVENTORY)

    monthly_path = _write_csv(monthly, "rq1_monthly.csv")
    weekly_path = _write_csv(weekly, "rq1_weekly.csv")
    changepoints_path = _write_csv(changepoints, "rq1_changepoints.csv")
    window_sensitivity_path = _write_csv(window_sensitivity, "rq1_window_sensitivity.csv")
    shift_path = _write_csv(shift, "rq1_shift_summary.csv")
    meta = _build_meta(
        snapshot=snapshot,
        issues_path=PROCESSED / "issues.csv",
        release_path=RELEASE_INVENTORY,
        monthly=monthly,
        weekly=weekly,
        weekly_zero_issue_ratio=weekly_zero_issue_ratio,
        weekly_zero_bug_ratio=weekly_zero_bug_ratio,
        changepoints=changepoints,
        window_sensitivity=window_sensitivity,
        primary_candidates=primary_candidates,
        penalties=penalties,
        default_pen=args.pen,
    )
    meta_path = PROCESSED / "rq1_changepoints_meta.json"
    meta_path.write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    _plot_activity(
        monthly,
        releases,
        primary_candidates,
        window["created_at"].iloc[0],
        snapshot_id=snapshot["snapshot_id"],
        primary_pen=args.pen,
    )
    _plot_share(
        monthly,
        releases,
        primary_candidates,
        window["created_at"].iloc[0],
        primary_pen=args.pen,
    )
    _plot_sensitivity_figure(monthly, changepoints, releases, penalties=penalties)
    _plot_weekly_diagnostic(
        weekly,
        releases,
        primary_candidates,
        snapshot_id=snapshot["snapshot_id"],
        primary_pen=args.pen,
        zero_bug_ratio=weekly_zero_bug_ratio,
        zero_issue_ratio=weekly_zero_issue_ratio,
    )

    print(f"快照 {snapshot['snapshot_id']}；分析窗口 {window['created_at'].iloc[0]:%Y-%m}"
          f"–{window['created_at'].iloc[-1]:%Y-%m}，{len(window)} 个完整月")
    for series in PELT_SERIES:
        for pen in penalties:
            subset = changepoints[
                (changepoints["series"] == series) & (changepoints["pen"] == pen)
            ]
            months = subset.loc[subset["change_month"].notna(), "change_month"].tolist()
            print(f"  {series:12s} pen={pen:g}: {', '.join(months) if months else '未检出'}")
    print(f"主口径候选变点（pen={args.pen:g}）：{primary_candidates}")
    print(
        f"周粒度窗口 {weekly_window['week_start'].iloc[0]:%Y-%m-%d}–"
        f"{weekly_window['week_end'].iloc[-1]:%Y-%m-%d}，{len(weekly_window)} 周；"
        f"零 issue 周 {weekly_zero_issue_ratio:.1%}，零缺陷周 {weekly_zero_bug_ratio:.1%}"
    )
    print(f"月度表 -> {monthly_path}")
    print(f"周粒度表 -> {weekly_path}")
    print(f"变点表 -> {changepoints_path}")
    print(f"窗口敏感性 -> {window_sensitivity_path}")
    for window_label, group in window_sensitivity.groupby("window", sort=False):
        for series in PELT_SERIES:
            selected = group[(group["series"] == series) & group["change_month"].notna()]
            detail = selected.groupby("pen")["change_month"].apply(list).to_dict()
            print(f"  {window_label} {series:12s}: {detail or '未检出'}")
    print(f"变点前后对照 -> {shift_path}")
    print(f"审计元数据 -> {meta_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
