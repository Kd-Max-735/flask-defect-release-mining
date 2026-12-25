import json
from pathlib import Path
import sys

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import stats

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from analysis.rq2 import DefectReleasePipeline


def save_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def bootstrap_kappa(first: pd.Series, second: pd.Series) -> tuple[float, float]:
    rng = np.random.default_rng(20261218)
    a = first.to_numpy(dtype=int)
    b = second.to_numpy(dtype=int)
    values = []
    for _ in range(5000):
        index = rng.integers(0, len(a), len(a))
        value = DefectReleasePipeline.cohen_kappa(a[index], b[index])["kappa"]
        if np.isfinite(value):
            values.append(value)
    return tuple(np.percentile(values, [2.5, 97.5]))


def configure_plots() -> None:
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    plt.rcParams["figure.dpi"] = 120


def make_figures(
    annotation: pd.DataFrame,
    windows: pd.DataFrame,
    daily: pd.DataFrame,
    monthly: pd.DataFrame,
    figures: Path,
) -> None:
    configure_plots()
    figures.mkdir(parents=True, exist_ok=True)
    matrix = np.array(
        [
            [
                int(((annotation.label_a == 0) & (annotation.label_b == value)).sum())
                for value in (0, 1)
            ],
            [
                int(((annotation.label_a == 1) & (annotation.label_b == value)).sum())
                for value in (0, 1)
            ],
        ]
    )
    fig, ax = plt.subplots(figsize=(5.2, 4.4))
    image = ax.imshow(matrix, cmap="Blues")
    for i in range(2):
        for j in range(2):
            ax.text(j, i, str(matrix[i, j]), ha="center", va="center", fontsize=15)
    ax.set_xticks([0, 1], ["非缺陷", "缺陷"])
    ax.set_yticks([0, 1], ["非缺陷", "缺陷"])
    ax.set_xlabel("标注者 B")
    ax.set_ylabel("标注者 A")
    ax.set_title("双路独立标注混淆矩阵")
    fig.colorbar(image, ax=ax, shrink=0.75)
    fig.tight_layout()
    fig.savefig(figures / "figure1_annotation_matrix.png", dpi=300)
    plt.close(fig)

    ordered = windows.sort_values("release_day")
    x = np.arange(len(ordered))
    fig, ax = plt.subplots(figsize=(10, 4.8))
    for index, row in enumerate(ordered.itertuples(index=False)):
        color = "#c44e52" if row.defects_post > row.defects_pre else "#4c72b0"
        ax.plot([index, index], [row.defects_pre, row.defects_post], color=color, alpha=0.55)
    ax.scatter(x, ordered.defects_pre, label="发布前14天", s=34)
    ax.scatter(x, ordered.defects_post, label="发布后14天", s=34, marker="s")
    ax.set_xticks(x, pd.to_datetime(ordered.release_day).dt.strftime("%y-%m-%d"), rotation=65, ha="right")
    ax.set_ylabel("缺陷 issue 数")
    ax.set_xlabel("发布事件（同日多个稳定版本合并）")
    ax.set_title("各发布事件前后缺陷事件数")
    ax.legend()
    ax.grid(axis="y", alpha=0.25)
    fig.tight_layout()
    fig.savefig(figures / "figure2_release_pairs.png", dpi=300)
    plt.close(fig)

    grouped = daily.groupby("offset")["defects"].agg(["mean", "std", "count"]).reset_index()
    grouped["se"] = grouped["std"].fillna(0) / np.sqrt(grouped["count"])
    fig, ax = plt.subplots(figsize=(8.5, 4.6))
    ax.plot(grouped.offset, grouped["mean"], color="#4c72b0", linewidth=2)
    ax.fill_between(
        grouped.offset,
        grouped["mean"] - 1.96 * grouped.se,
        grouped["mean"] + 1.96 * grouped.se,
        alpha=0.2,
        label="均值近似95%区间",
    )
    ax.axvline(0, color="#c44e52", linestyle="--", label="发布日")
    ax.set_xlabel("相对发布日（天）")
    ax.set_ylabel("平均每事件新增缺陷 issue 数")
    ax.set_title("发布日前后缺陷事件的时间分布")
    ax.legend()
    ax.grid(alpha=0.25)
    fig.tight_layout()
    fig.savefig(figures / "figure3_event_study.png", dpi=300)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(10, 4.8))
    x = np.arange(len(monthly))
    ax.bar(x, monthly.issues, color="#c7d7ee", label="全部 issue")
    ax.bar(x, monthly.defects, color="#4c72b0", label="缺陷 issue")
    ax.set_xticks(x[::2], monthly.month.iloc[::2], rotation=55, ha="right")
    ax.set_ylabel("每月新增 issue 数")
    ax.set_title("2024—2025 年 issue 与缺陷事件月度变化")
    ax.legend()
    ax.grid(axis="y", alpha=0.25)
    fig.tight_layout()
    fig.savefig(figures / "figure4_monthly_counts.png", dpi=300)
    plt.close(fig)


def main() -> None:
    pipeline = DefectReleasePipeline(ROOT)
    raw_issues = pipeline.read_json(pipeline.raw / "issues_2024_2025.json")
    issues = pd.DataFrame(raw_issues)
    issues["defect"] = [pipeline.rule_label(issue) for issue in raw_issues]
    issues.to_csv(pipeline.processed / "issues_scored.csv", index=False, encoding="utf-8-sig")
    sample = pd.read_csv(pipeline.annotations / "annotation_sample.csv")
    first = pd.read_csv(pipeline.annotations / "annotator_a.csv")
    second = pd.read_csv(pipeline.annotations / "annotator_b.csv")
    adjudication = pd.read_csv(pipeline.annotations / "adjudication.csv")
    merged = sample[["sample_id", "iid", "title", "labels", "created_at", "web_url"]].copy()
    merged["label_a"] = first["label"]
    merged["reason_a"] = first["reason"]
    merged["label_b"] = second["label"]
    merged["reason_b"] = second["reason"]
    merged["rule_label"] = merged["iid"].map(issues.set_index("iid")["defect"])
    merged["consensus"] = merged["label_a"]
    disagreement = merged["label_a"] != merged["label_b"]
    if disagreement.sum() != len(adjudication):
        raise ValueError("Adjudication count must equal the number of A/B disagreements")
    if len(adjudication):
        pipeline.validate_annotations(adjudication, merged.loc[disagreement])
        arbitration = adjudication.set_index("iid")
        merged.loc[disagreement, "consensus"] = merged.loc[disagreement, "iid"].map(arbitration["label"])
        merged["consensus_reason"] = merged["reason_a"]
        merged.loc[disagreement, "consensus_reason"] = merged.loc[disagreement, "iid"].map(arbitration["reason"])
    else:
        merged["consensus_reason"] = merged["reason_a"]
    merged["agreement"] = merged.label_a == merged.label_b
    merged["rule_correct"] = merged.rule_label == merged.consensus
    merged.to_csv(pipeline.annotations / "annotation_results.csv", index=False, encoding="utf-8-sig")
    consensus = merged[["iid", "consensus", "consensus_reason"]].rename(
        columns={"consensus": "label", "consensus_reason": "reason"}
    )
    consensus.to_csv(pipeline.annotations / "consensus.csv", index=False, encoding="utf-8-sig")

    tables = pipeline.processed
    kappa = pipeline.cohen_kappa(merged.label_a.tolist(), merged.label_b.tolist())
    kappa["bootstrap_ci_low"], kappa["bootstrap_ci_high"] = bootstrap_kappa(merged.label_a, merged.label_b)
    kappa["bootstrap_samples"] = 5000
    save_json(tables / "cohen_kappa.json", kappa)
    metrics = pipeline.binary_metrics(merged.consensus.tolist(), merged.rule_label.tolist())
    metrics["sample_size"] = len(merged)
    metrics["consensus_defects"] = int(merged.consensus.sum())
    save_json(tables / "rule_metrics.json", metrics)

    releases = pipeline.read_json(pipeline.raw / "releases_2024_2025.json")
    events = pipeline.release_events(releases)
    events.to_csv(pipeline.processed / "release_events.csv", index=False, encoding="utf-8-sig")
    windows, daily = pipeline.build_windows(events, issues)
    windows.to_csv(pipeline.processed / "release_windows.csv", index=False, encoding="utf-8-sig")
    daily.to_csv(pipeline.processed / "event_study_daily.csv", index=False, encoding="utf-8-sig")
    effect = pipeline.release_effect(windows)
    issue_windows = windows.copy()
    issue_windows["defects_pre"] = issue_windows["issues_pre"]
    issue_windows["defects_post"] = issue_windows["issues_post"]
    issue_effect = pipeline.release_effect(issue_windows)
    effect["all_issue_rate_ratio"] = issue_effect["rate_ratio"]
    effect["all_issue_pooled_p"] = issue_effect["pooled_p"]
    pre_defects = int(windows.defects_pre.sum())
    post_defects = int(windows.defects_post.sum())
    pre_total = int(windows.issues_pre.sum())
    post_total = int(windows.issues_post.sum())
    odds, fisher_p = stats.fisher_exact(
        [[pre_defects, pre_total - pre_defects], [post_defects, post_total - post_defects]]
    )
    effect["pre_defect_share"] = pre_defects / pre_total if pre_total else float("nan")
    effect["post_defect_share"] = post_defects / post_total if post_total else float("nan")
    effect["defect_share_odds_ratio"] = float(odds)
    effect["defect_share_fisher_p"] = float(fisher_p)
    save_json(tables / "release_effect.json", effect)

    issues["month"] = pd.to_datetime(issues.created_at, utc=True).dt.strftime("%Y-%m")
    monthly = issues.groupby("month").agg(issues=("iid", "count"), defects=("defect", "sum")).reset_index()
    monthly["defect_share"] = monthly.defects / monthly.issues
    monthly.to_csv(pipeline.processed / "monthly_counts.csv", index=False, encoding="utf-8-sig")
    make_figures(merged, windows, daily, monthly, pipeline.figures)
    summary = {
        "project": pipeline.project,
        "issue_count": len(issues),
        "release_count": len(releases),
        "stable_event_count": len(events),
        "sample_size": len(merged),
        "sample_consensus_defects": int(merged.consensus.sum()),
        "all_rule_defects": int(issues.defect.sum()),
        "all_rule_defect_share": float(issues.defect.mean()),
        "annotation_disagreements": int(disagreement.sum()),
    }
    save_json(tables / "summary.json", summary)
    print(json.dumps({"summary": summary, "kappa": kappa, "metrics": metrics, "effect": effect}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
