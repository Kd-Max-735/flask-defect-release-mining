"""RQ1：缺陷上报率的时间演化 + 结构性拐点。

输出：
  figures/rq1_monthly_activity.png   月度上报量（总量与缺陷量）
  figures/rq1_bug_share.png          缺陷占比
  data/processed/rq1_monthly.csv     月度明细（报告表格直接用）

注意：早期年份（2010–2012）数据稀疏且上报渠道不同（邮件列表 / IRC），
图上要标注起止样本量与"分析窗口"的建议边界，不要把它当作同等质量的数据。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import matplotlib.pyplot as plt
import pandas as pd

from analysis.common import PALETTE, footnote, load, save, setup
from scripts.config import PROCESSED


def monthly_table(issues: pd.DataFrame) -> pd.DataFrame:
    frame = issues[issues["kind"] == "issue"].copy()
    frame["created_at"] = pd.to_datetime(frame["created_at"], utc=True)
    monthly = (
        frame.set_index("created_at")
        .resample("MS")
        .agg(total=("number", "count"), bugs=("is_bug", "sum"))
        .reset_index()
    )
    monthly["bug_share"] = (monthly["bugs"] / monthly["total"].where(monthly["total"] > 0)).round(4)
    monthly["total_roll12"] = monthly["total"].rolling(12, min_periods=3).mean().round(2)
    monthly["bugs_roll12"] = monthly["bugs"].rolling(12, min_periods=3).mean().round(2)
    return monthly


def detect_changepoints(monthly: pd.DataFrame, pen: float) -> list[pd.Timestamp]:
    """在月度缺陷量上做 PELT 变点检测。

    pen 是惩罚系数，直接决定变点个数——它不是"客观真理"，
    报告里必须写明取值并做敏感性分析（例如 pen=5/10/20 各跑一次）。
    """
    try:
        import numpy as np
        import ruptures as rpt
    except ImportError:
        print("[提示] 未安装 ruptures，跳过变点检测：pip install ruptures")
        return []

    signal = monthly["bugs"].to_numpy(dtype=float).reshape(-1, 1)
    if len(signal) < 12:
        return []
    algo = rpt.Pelt(model="rbf", min_size=6).fit(signal)
    try:
        breaks = algo.predict(pen=pen)
    except Exception as exc:  # noqa: BLE001 - 参数不合适时给出可读提示
        print(f"[提示] 变点检测失败（{exc}），可调小 --pen")
        return []

    points = [monthly["created_at"].iloc[idx - 1] for idx in breaks if 0 < idx < len(monthly)]
    print(f"检测到 {len(points)} 个变点（pen={pen}）：")
    for point in points:
        print(f"  {point:%Y-%m}")
    return points


def main() -> int:
    parser = argparse.ArgumentParser(description="RQ1 时间序列与变点")
    parser.add_argument("--pen", type=float, default=10.0, help="PELT 惩罚系数")
    args = parser.parse_args()

    setup()
    issues = load("issues.csv", parse_dates=["created_at"])
    monthly = monthly_table(issues)

    figure, axes = plt.subplots(2, 1, figsize=(11, 7), sharex=True, height_ratios=[2, 1])

    ax = axes[0]
    ax.bar(monthly["created_at"], monthly["total"], width=24, color=PALETTE[4],
           alpha=0.45, label="全部 issue")
    ax.bar(monthly["created_at"], monthly["bugs"], width=24, color=PALETTE[0],
           alpha=0.85, label="缺陷 issue（is_bug）")
    ax.plot(monthly["created_at"], monthly["total_roll12"], color=PALETTE[1],
            linewidth=1.8, label="总量 12 月滚动均值")
    ax.set_ylabel("上报数量（条/月）")
    ax.set_title("RQ1-a  Flask 月度上报量：全部 issue 与缺陷 issue")
    ax.legend(loc="upper left", ncol=3)

    for point in detect_changepoints(monthly, args.pen):
        for target in axes:
            target.axvline(point, color="#444444", linestyle=":", linewidth=1.2)
        ax.annotate(f"{point:%Y-%m}", xy=(point, ax.get_ylim()[1] * 0.92),
                    fontsize=8, rotation=90, ha="right", color="#444444")

    ax2 = axes[1]
    ax2.plot(monthly["created_at"], monthly["bug_share"], color=PALETTE[2], linewidth=1.4,
             label="缺陷占比")
    ax2.plot(monthly["created_at"], monthly["bug_share"].rolling(12, min_periods=3).mean(),
             color=PALETTE[1], linewidth=1.8, linestyle="--", label="12 月滚动均值")
    ax2.set_ylabel("缺陷占比")
    ax2.set_xlabel("上报时间（月，UTC）")
    ax2.set_title("RQ1-b  缺陷 issue 占全部 issue 的比例")
    ax2.legend(loc="upper right")
    ax2.set_ylim(0, 1)

    footnote(
        ax2,
        f"样本：pallets/flask issue {int((issues['kind'] == 'issue').sum())} 条；"
        f"缺陷判定 = 有标签时用标签、无标签时用标题关键词；时间均为 UTC。"
        "早期月份样本量小，占比波动大，解读时需结合样本量。",
    )

    save(figure, "rq1_monthly_activity.png")
    monthly.to_csv(PROCESSED / "rq1_monthly.csv", index=False, encoding="utf-8-sig")

    bugs = issues[(issues["kind"] == "issue") & issues["is_bug"]]
    peak = monthly.loc[monthly["total"].idxmax()]
    print(f"issue 总数 {int((issues['kind'] == 'issue').sum())}，缺陷 {len(bugs)}")
    print(f"缺陷占比 {len(bugs) / max(int((issues['kind'] == 'issue').sum()), 1):.1%}")
    print(f"上报量最高月份：{peak['created_at']:%Y-%m}（{int(peak['total'])} 条）")
    print(f"月度明细 -> {PROCESSED / 'rq1_monthly.csv'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
