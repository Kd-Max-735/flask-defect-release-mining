"""RQ2：发布事件前后缺陷上报的事件研究。

设计：以每个正式发布为锚点，取 ±8 周窗口，按周对齐后聚合。
关键在**归一化**：直接画发布后的原始计数没有意义，因为项目整体活跃度
本身随年份变化。这里用"该发布前 26 周的周均缺陷量"作为局部基线，
画的是相对基线的比值 —— 1.0 表示与发布前半年持平。

输出：
  figures/rq2_event_window.png        按发布类型分组的周对齐曲线
  data/processed/rq2_event_windows.csv 每个发布 × 每个偏移周的明细
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import matplotlib.pyplot as plt
import pandas as pd

from analysis.common import PALETTE, footnote, load, save, setup
from scripts.config import PROCESSED, RAW, RELEASE_TAG_RE

WINDOW_WEEKS = 8
BASELINE_WEEKS = 26


def release_kind(tag: str) -> str:
    parts = [int(p) for p in tag.split(".")]
    if len(parts) == 3 and parts[1] == 0 and parts[2] == 0:
        return "major"
    if len(parts) >= 2 and parts[1] == 0 and len(parts) == 2:
        return "major"
    if len(parts) == 3 and parts[2] == 0:
        return "minor"
    return "patch"


def load_releases() -> pd.DataFrame:
    path = RAW / "git_tags.csv"
    if not path.exists():
        raise SystemExit(f"缺少 {path}，请先运行：python -m scripts.collect_git")
    rows = []
    with path.open(encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            if not pd.Series([row["tag"]]).str.match(RELEASE_TAG_RE).iloc[0]:
                continue
            rows.append(
                {
                    "tag": row["tag"],
                    "release_date": pd.to_datetime(row["creator_date"], utc=True, errors="coerce"),
                }
            )
    frame = pd.DataFrame(rows).dropna(subset=["release_date"]).sort_values("release_date")
    frame["kind"] = frame["tag"].map(release_kind)
    return frame.reset_index(drop=True)


def build_windows(issues: pd.DataFrame, releases: pd.DataFrame) -> pd.DataFrame:
    frame = issues[(issues["kind"] == "issue") & issues["is_bug"]].copy()
    created = pd.to_datetime(frame["created_at"], utc=True)

    records = []
    for _, release in releases.iterrows():
        anchor = release["release_date"]
        lower = anchor - pd.Timedelta(weeks=BASELINE_WEEKS)
        in_window = (created >= anchor - pd.Timedelta(weeks=WINDOW_WEEKS)) & (
            created < anchor + pd.Timedelta(weeks=WINDOW_WEEKS)
        )
        baseline = ((created >= lower) & (created < anchor - pd.Timedelta(weeks=WINDOW_WEEKS))).sum()
        baseline_weekly = baseline / (BASELINE_WEEKS - WINDOW_WEEKS)
        for offset in range(-WINDOW_WEEKS, WINDOW_WEEKS):
            start = anchor + pd.Timedelta(weeks=offset)
            end = start + pd.Timedelta(weeks=1)
            count = int(((created >= start) & (created < end)).sum())
            records.append(
                {
                    "tag": release["tag"],
                    "release_date": anchor,
                    "kind": release["kind"],
                    "week_offset": offset,
                    "bug_count": count,
                    "baseline_weekly_bugs": round(baseline_weekly, 3),
                    "ratio": round(count / baseline_weekly, 3) if baseline_weekly > 0 else None,
                }
            )
    return pd.DataFrame.from_records(records)


def main() -> int:
    parser = argparse.ArgumentParser(description="RQ2 发布事件研究")
    parser.add_argument("--min-date", default="2015-01-01",
                        help="分析起始日期（早期上报渠道不同，默认剔除）")
    parser.add_argument("--ymax", type=float, default=6.0,
                        help="纵轴上限（基线接近 0 时比值会爆掉，截断并把说明写进脚注）")
    args = parser.parse_args()

    setup()
    issues = load("issues.csv", parse_dates=["created_at"])
    issues = issues[pd.to_datetime(issues["created_at"], utc=True) >= pd.Timestamp(args.min_date, tz="UTC")]
    releases = load_releases()
    releases = releases[releases["release_date"] >= pd.Timestamp(args.min_date, tz="UTC")]

    if releases.empty:
        raise SystemExit("分析窗口内没有正式发布，检查 --min-date 或 git_tags.csv")

    windows = build_windows(issues, releases)
    windows.to_csv(PROCESSED / "rq2_event_windows.csv", index=False, encoding="utf-8-sig")

    figure, ax = plt.subplots(figsize=(9, 5))
    colors = {"major": PALETTE[1], "minor": PALETTE[0], "patch": PALETTE[2]}
    for offset, (kind, group) in enumerate(windows.groupby("kind")):
        if kind not in colors:
            continue
        agg = group.groupby("week_offset")["ratio"].agg(["mean", "count", "std"]).reset_index()
        agg["sem"] = agg["std"] / agg["count"] ** 0.5
        ax.plot(agg["week_offset"], agg["mean"], marker="o", markersize=4,
                color=colors[kind], label=f"{kind}（n={int(group['tag'].nunique())} 次发布）")
        ax.fill_between(
            agg["week_offset"],
            agg["mean"] - 1.96 * agg["sem"],
            agg["mean"] + 1.96 * agg["sem"],
            color=colors[kind],
            alpha=0.15,
            linewidth=0,
        )

    ax.set_xlabel("相对发布日的周偏移（0 = 发布当周）")
    ax.set_ylabel("缺陷上报量 / 发布前基线")
    ax.set_title("RQ2  发布事件前后的缺陷上报（周对齐，阴影为 95% 置信区间）")
    ax.set_ylim(0, args.ymax)
    ax.axvline(0, color="#333333", linewidth=1.2, linestyle="-")
    ax.axhline(1.0, color="#888888", linewidth=1.0, linestyle="--")
    ax.annotate("发布", xy=(0.2, args.ymax * 0.95), fontsize=9, color="#333333")
    ax.legend(loc="upper left")
    footnote(
        ax,
        f"基线 = 各发布前 {BASELINE_WEEKS} 周的周均缺陷数（剔除窗口期）；"
        f"窗口 ±{WINDOW_WEEKS} 周；样本起点 {args.min_date}；比值 1.0 表示与基线持平。"
        f"纵轴截断于 {args.ymax}——基线接近 0 时比值会异常放大，截断部分属小样本噪声。"
        "发布窗口可能互相重叠，解读时需注意。",
    )
    save(figure, "rq2_event_window.png")

    print(f"纳入发布 {len(releases)} 次，事件窗口样本 {len(windows)} 行")
    for kind, group in windows.groupby("kind"):
        pre = group[group["week_offset"] < 0]["ratio"].mean()
        post = group[group["week_offset"] >= 0]["ratio"].mean()
        print(f"  {kind:6s} 发布前均值 {pre:.2f}，发布后均值 {post:.2f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
