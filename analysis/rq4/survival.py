"""Kaplan-Meier analysis and descriptive statistics for the RQ4 defect cohort."""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from lifelines import KaplanMeierFitter
from lifelines.plotting import add_at_risk_counts

DAY = 86400
EVENT_STATUSES = {"observed_release", "right_censored_unreleased"}


def load_cohort(lifecycle_path: Path, issues_path: Path | None = None) -> pd.DataFrame:
    lifecycle = pd.read_csv(lifecycle_path)
    if issues_path is not None:
        issues = pd.read_csv(issues_path)
        issues = issues.loc[issues["kind"].eq("issue"), ["number", "is_bug"]]
        issues = issues.rename(columns={"number": "issue_number"})
        lifecycle = lifecycle.merge(issues, on="issue_number", how="left", validate="one_to_one")
        lifecycle = lifecycle.loc[lifecycle["is_bug"].astype("string").str.lower().eq("true")]
    lifecycle = lifecycle.loc[lifecycle["lifecycle_status"].isin(EVENT_STATUSES)].copy()
    lifecycle["duration_days"] = pd.to_numeric(lifecycle["duration_days"], errors="coerce")
    lifecycle["event_observed"] = pd.to_numeric(lifecycle["event_observed"], errors="coerce")
    lifecycle = lifecycle.dropna(subset=["duration_days", "event_observed"])
    lifecycle = lifecycle.loc[lifecycle["duration_days"].ge(0)]
    lifecycle["event_observed"] = lifecycle["event_observed"].astype(int)
    if lifecycle.empty:
        raise ValueError("RQ4 生存队列为空，检查缺陷分类和生命周期输入是否匹配")
    return lifecycle


def quantiles(values: pd.Series) -> dict[str, float | None]:
    if values.empty:
        return {key: None for key in ("mean", "median", "p25", "p75", "p90", "min", "max")}
    return {
        "mean": float(values.mean()),
        "median": float(values.median()),
        "p25": float(values.quantile(0.25)),
        "p75": float(values.quantile(0.75)),
        "p90": float(values.quantile(0.90)),
        "min": float(values.min()),
        "max": float(values.max()),
    }


def summarize(cohort: pd.DataFrame, cutoff: str) -> dict:
    events = cohort.loc[cohort["event_observed"].eq(1)]
    censored = cohort.loc[cohort["event_observed"].eq(0)]
    km = KaplanMeierFitter().fit(cohort["duration_days"], cohort["event_observed"])
    supported_days = float(cohort["duration_days"].max())
    timepoints = {}
    for day in (7, 30, 90, 180, 365):
        if day <= supported_days:
            survival = float(km.predict(day))
            interval = km.confidence_interval_.reindex([day], method="ffill").iloc[0]
            timepoints[str(day)] = {
                "survival_probability": survival,
                "cumulative_release_probability": 1 - survival,
                "survival_ci_95": [float(interval.iloc[0]), float(interval.iloc[1])],
                "cumulative_release_ci_95": [
                    1 - float(interval.iloc[1]),
                    1 - float(interval.iloc[0]),
                ],
            }
    median = float(km.median_survival_time_)
    return {
        "population": "P2 is_bug=True Flask issues with unique confirmed fix links and valid lifecycle observations",
        "observation_cutoff_utc": cutoff,
        "sample_count": int(len(cohort)),
        "event_count": int(len(events)),
        "right_censored_count": int(len(censored)),
        "event_fraction": float(len(events) / len(cohort)),
        "published_issue_release_days": quantiles(events["duration_days"]),
        "reported_to_fix_days": quantiles(pd.to_numeric(events["time_to_fix"], errors="coerce").dropna()),
        "fix_to_release_days": quantiles(pd.to_numeric(events["release_wait"], errors="coerce").dropna()),
        "max_observed_followup_days": supported_days,
        "km_median_days": None if math.isinf(median) else median,
        "km_median_status": "not_estimable" if math.isinf(median) else "estimated",
        "km_at_days": timepoints,
        "tail_note": "置信区间反映 KM 估计不确定性；尾部风险集较小时需谨慎解释。",
    }


def save_figures(cohort: pd.DataFrame, output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "Arial Unicode MS", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    km = KaplanMeierFitter(label="仍未进入正式发布")
    km.fit(cohort["duration_days"], cohort["event_observed"])
    fig, ax = plt.subplots(figsize=(8.2, 5.2), constrained_layout=True)
    km.plot_survival_function(
        ax=ax,
        ci_show=True,
        show_censors=True,
        censor_styles={"marker": "+", "ms": 8, "mew": 1.5},
    )
    add_at_risk_counts(km, ax=ax, rows_to_show=["At risk"])
    ax.set(xlabel="自 Issue 上报起经过时间（天）", ylabel="仍未进入正式发布的估计概率", ylim=(0, 1.03))
    ax.set_title(f"Flask 缺陷生命周期 Kaplan–Meier 曲线（n={len(cohort)}）")
    ax.grid(axis="y", alpha=0.25)
    fig.savefig(output_dir / "survival_curve.png", dpi=300)
    plt.close(fig)

    events = cohort.loc[cohort["event_observed"].eq(1), "duration_days"]
    fig, ax = plt.subplots(figsize=(7.8, 4.8), constrained_layout=True)
    ax.hist(events, bins="fd", color="#416b8a", edgecolor="white")
    ax.set(xlabel="Issue 上报至首次正式发布（天）", ylabel="已发布 Issue 数")
    ax.set_title(f"已发布缺陷的生命周期分布（n={len(events)}）")
    ax.grid(axis="y", alpha=0.25)
    fig.savefig(output_dir / "lifecycle_distribution.png", dpi=300)
    plt.close(fig)


def run(
    lifecycle_path: Path,
    issues_path: Path | None,
    output_dir: Path,
    figure_dir: Path,
    cutoff: str,
) -> dict:
    cohort = load_cohort(lifecycle_path, issues_path)
    summary = summarize(cohort, cutoff)
    output_dir.mkdir(parents=True, exist_ok=True)
    cohort.to_csv(
        output_dir / "survival_cohort.csv",
        index=False,
        encoding="utf-8-sig",
        lineterminator="\n",
    )
    (output_dir / "survival_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    save_figures(cohort, figure_dir)
    with (output_dir / "survival_summary.csv").open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["metric", "value"])
        for key, value in summary.items():
            if isinstance(value, (int, float, str)) or value is None:
                writer.writerow([key, value])
    return summary
