"""比较三类最终修复关联证据的正式发布时延。"""

from __future__ import annotations

import argparse
import json
from fractions import Fraction
from pathlib import Path

from lifelines import KaplanMeierFitter
from lifelines.statistics import multivariate_logrank_test

from analysis.common import plt, setup
from analysis.rq4.coverage import release_event, unique_issues, write_table
from analysis.rq4.linkage import SHA_RE
from analysis.rq4.quality import rows_from
from scripts.config import FIGURES, PROCESSED

SOURCES = {
    "commit_message_closes_issue": "提交主题",
    "merged_pr_closes_issue": "合并 PR",
    "timeline_closed_commit": "关闭事件",
}
FIELDS = (
    "evidence_type", "cohort_count", "event_count", "censored_count",
    "km_median_days", "release_probability_90d", "release_probability_365d", "max_followup_days",
)


def group_cohort(cohort, links) -> dict[str, list[tuple[float, int]]]:
    members = unique_issues(cohort, "issue_number", "survival_cohort.csv")
    links_by_id = unique_issues(links, "issue_number", "issue_fix_links.csv")
    groups = {source: [] for source in SOURCES}
    for number, row in members.items():
        release_event(row, number)
        link = links_by_id.get(number)
        if link is None:
            raise ValueError(f"Issue #{number}：缺少最终关联")
        sha = row["fix_sha"]
        if not SHA_RE.fullmatch(sha) or link["fix_sha"] != sha:
            raise ValueError(f"Issue #{number}：修复 SHA 无效或不一致")
        if row["linkage_status"] != "linked" or link["linkage_status"] != "linked" or link["confidence"] != "high":
            raise ValueError(f"Issue #{number}：缺少已确认的高可信关联")
        source = link["evidence_type"]
        if source not in groups:
            raise ValueError(f"Issue #{number}：未知最终证据来源 {source!r}")
        groups[source].append((float(row["duration_days"]), int(row["event_observed"])))
    return groups


def exact_km_median(model: KaplanMeierFitter) -> float | None:
    """Use exact products at the 0.5 boundary to avoid a floating-point step delay."""
    survival = Fraction(1)
    for time, row in model.event_table.iterrows():
        risk, observed = int(row["at_risk"]), int(row["observed"])
        if observed:
            survival *= Fraction(risk - observed, risk)
            if survival <= Fraction(1, 2):
                return float(time)
    return None


def analyze(groups):
    summary, models = [], {}
    durations, sources, events = [], [], []
    for source, data in groups.items():
        row = dict.fromkeys(FIELDS)
        count = sum(event for _, event in data)
        row.update(evidence_type=source, cohort_count=len(data), event_count=count, censored_count=len(data) - count)
        if data:
            time, event = zip(*data)
            model = KaplanMeierFitter(label=f"{SOURCES[source]}（n={len(data)}）").fit(time, event)
            models[source] = model
            row["km_median_days"] = exact_km_median(model)
            row["max_followup_days"] = max(time)
            for day in (90, 365):
                if day <= max(time):
                    row[f"release_probability_{day}d"] = float(1 - model.predict(day))
            durations.extend(time)
            events.extend(event)
            sources.extend([source] * len(data))
        summary.append(row)

    test = {
        "method": "lifelines.multivariate_logrank_test",
        "sample_count": len(durations),
        "event_count": sum(events),
        "group_count": len(models),
        "degrees_of_freedom": None,
        "test_statistic": None,
        "p_value": None,
        "status": "requires_three_nonempty_groups_and_an_event",
    }
    if len(models) == len(SOURCES) and any(events):
        result = multivariate_logrank_test(durations, sources, events)
        test.update(
            degrees_of_freedom=int(result.degrees_of_freedom),
            test_statistic=float(result.test_statistic),
            p_value=float(result.p_value),
            status="estimated",
        )
    return summary, test, models


def save_figure(models, path: Path) -> None:
    setup()
    fig, (ax, risk) = plt.subplots(
        2, 1, sharex=True, figsize=(9, 6.1),
        gridspec_kw={"height_ratios": [4.5, 1]}, layout="constrained",
    )
    for model in models.values():
        model.plot_survival_function(ax=ax, ci_show=False, show_censors=True, censor_styles={"marker": "+", "ms": 8})
    ax.set(title="按最终修复关联证据分组的 Kaplan–Meier 曲线",
           ylabel="仍未进入正式发布的估计概率", ylim=(0, 1.05))
    ax.text(0.98, 0.98, "＋ 右删失", transform=ax.transAxes, ha="right", va="top")
    ax.legend(loc="upper right", bbox_to_anchor=(1, 0.91))
    risk.set(xlabel="距 Issue 上报的时间（天）", yticks=[], ylim=(0, 1))
    risk.spines[["top", "left", "right"]].set_visible(False)
    ticks = [tick for tick in ax.get_xticks() if 0 <= tick <= ax.get_xlim()[1]]
    risk.set_xticks(ticks)
    for i, (source, model) in enumerate(models.items()):
        y = 0.78 - i * 0.28
        risk.text(-0.02, y, SOURCES[source], transform=risk.transAxes, ha="right", va="center")
        for tick in ticks:
            risk.text(tick, y, str(int((model.durations >= tick).sum())), ha="center", va="center")
    risk.set_ylabel("时点前风险人数", labelpad=61)
    fig.savefig(path, dpi=300)
    plt.close(fig)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, default=PROCESSED / "rq4")
    parser.add_argument("--output-dir", type=Path, default=PROCESSED / "rq4")
    parser.add_argument("--figure-dir", type=Path, default=FIGURES / "rq4")
    args = parser.parse_args()
    groups = group_cohort(
        rows_from(args.input_dir / "survival_cohort.csv"),
        rows_from(args.input_dir / "issue_fix_links.csv"),
    )
    if not any(groups.values()):
        raise ValueError("生存队列为空")
    summary, test, models = analyze(groups)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    args.figure_dir.mkdir(parents=True, exist_ok=True)
    write_table(args.output_dir / "evidence_survival.csv", summary, FIELDS)
    (args.output_dir / "evidence_logrank.json").write_text(
        json.dumps(test, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    save_figure(models, args.figure_dir / "evidence_survival.png")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
