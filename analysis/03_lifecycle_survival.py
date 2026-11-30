"""RQ3：缺陷从上报到"进入首个正式版本"的时延（生存分析）。

为什么用生存分析而不是"平均时延"：
  大量 issue 到快照时仍未被修复/未被关联，属于**右删失**。
  直接算平均会把删失样本丢掉，系统性低估时延。KM 能保留删失信息。

输出：
  figures/rq3_km.png            按报告者身份分组的生存曲线
  data/processed/rq3_survival_input.csv  建模输入（可复核每个样本的删失标记）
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

MAX_DAYS = 1095  # 画图截到 3 年，尾部样本太少，曲线不可靠


def build_survival_input(bugs: pd.DataFrame) -> pd.DataFrame:
    frame = bugs.copy()
    frame["first_tag_date"] = pd.to_datetime(frame["first_tag_date"], utc=True, errors="coerce")
    frame["created_at"] = pd.to_datetime(frame["created_at"], utc=True, errors="coerce")
    frame["has_release"] = (
        frame["has_release"].astype(str).str.lower().isin(["true", "1"])
        & frame["first_tag_date"].notna()
    )

    # 删失：到快照（最后一次发布）仍未进入任何正式版本
    snapshot = frame["first_tag_date"].max()
    if pd.isna(snapshot):
        raise SystemExit("没有可用的发布关联数据，请先跑 link_issue_to_release 与 build_dataset")
    frame["snapshot_at"] = snapshot

    observed_end = frame["first_tag_date"].where(frame["has_release"], snapshot)
    frame["duration_days"] = (observed_end - frame["created_at"]).dt.total_seconds() / 86400
    frame["event"] = frame["has_release"].astype(int)

    frame = frame[frame["duration_days"].notna() & (frame["duration_days"] >= 0)]
    frame["group"] = frame["is_core_author"].map(lambda v: "核心成员" if v else "外部贡献者")
    return frame


def main() -> int:
    parser = argparse.ArgumentParser(description="RQ3 缺陷生命周期生存分析")
    parser.add_argument("--max-days", type=int, default=MAX_DAYS)
    args = parser.parse_args()

    setup()
    try:
        from lifelines import CoxPHFitter, KaplanMeierFitter
    except ImportError:
        raise SystemExit("缺少 lifelines：pip install -r requirements.txt") from None

    bugs = load("issue_lifecycle.csv")
    frame = build_survival_input(bugs)
    frame.to_csv(PROCESSED / "rq3_survival_input.csv", index=False, encoding="utf-8-sig")

    print(f"样本 {len(frame)} 条，其中观察到'进入正式版本'的 {int(frame['event'].sum())} 条"
          f"（删失 {int((1 - frame['event']).sum())} 条）")
    print(f"快照时间（末次发布）：{frame['snapshot_at'].iloc[0]}")

    figure, ax = plt.subplots(figsize=(9, 5))
    for index, (name, group) in enumerate(frame.groupby("group")):
        if group.empty:
            continue
        km = KaplanMeierFitter(label=f"{name}（n={len(group)}）")
        km.fit(group["duration_days"], event_observed=group["event"])
        km.plot_survival_function(ax=ax, ci_show=True, color=PALETTE[index], linewidth=1.8)
        median = km.median_survival_time_
        print(f"  {name}: 中位时延 {median:.0f} 天" if pd.notna(median) else f"  {name}: 中位数未达到")
        ax.annotate(
            f"{name} 中位 {median:.0f} 天" if pd.notna(median) else f"{name} 中位未达到",
            xy=(0.02, 0.30 - 0.08 * index),
            xycoords="axes fraction",
            fontsize=8.5,
            color=PALETTE[index],
        )

    ax.set_xlim(0, args.max_days)
    ax.set_ylim(0, 1.02)
    ax.set_xlabel("自上报起的天数")
    ax.set_ylabel("仍未进入正式版本的比例")
    ax.set_title("RQ3  缺陷从上报到进入首个正式版本的生存曲线")
    footnote(
        ax,
        f"事件 = issue 的修复提交首次被某个正式 tag 包含；"
        f"删失 = 到快照（{frame['snapshot_at'].iloc[0]:%Y-%m-%d}）仍未关联到发布；"
        f"仅画前 {args.max_days} 天。",
    )
    save(figure, "rq3_km.png")

    # Cox：只能说明"相关"，不能说明因果；样本量有限，系数解读要克制
    covariates = ["comments", "title_len", "body_len", "is_core_author"]
    model_input = frame[["duration_days", "event", *covariates]].dropna()
    model_input["is_core_author"] = model_input["is_core_author"].astype(int)
    if len(model_input) > 50 and model_input["event"].sum() > 10:
        cph = CoxPHFitter()
        try:
            cph.fit(model_input, duration_col="duration_days", event_col="event")
            cph.print_summary(decimals=3)
            cph.summary.to_csv(PROCESSED / "rq3_cox_summary.csv", encoding="utf-8-sig")
            print(f"Cox 结果 -> {PROCESSED / 'rq3_cox_summary.csv'}")
            print("提示：协变量只是控制项，别把 hazard ratio 讲成因果。")
        except Exception as exc:  # noqa: BLE001 - 共线/收敛问题在报告里说明即可
            print(f"[提示] Cox 拟合失败：{exc}")
    else:
        print("[提示] 事件数不足，跳过 Cox 模型（至少需要 10 个事件）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
