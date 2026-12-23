"""Fit exploratory Cox models using information available when an issue was reported."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
import pandas as pd
from lifelines import CoxPHFitter
from lifelines.statistics import proportional_hazard_test


def load_baseline(cohort_path: Path, issues_path: Path, tags_path: Path) -> pd.DataFrame:
    cohort = pd.read_csv(cohort_path)[
        ["issue_number", "duration_days", "event_observed"]
    ]
    issues = pd.read_csv(issues_path)
    tags = pd.read_csv(tags_path)
    issues = issues.loc[issues["kind"].eq("issue"),
                        ["number", "created_at"]].copy()
    issues = issues.rename(columns={"number": "issue_number", "created_at": "reported_at"})
    data = cohort.merge(issues, on="issue_number", validate="one_to_one")
    data["reported_at"] = pd.to_datetime(data["reported_at"], utc=True, errors="coerce")
    data["created_year"] = data["reported_at"].dt.year
    tags = tags.loc[tags["is_release"].astype(str).eq("1")].copy()
    tags["release_at"] = pd.to_datetime(tags["creator_date"], utc=True, errors="coerce")
    release_dates = sorted(tags["release_at"].dropna())

    def days_since_release(reported_at: pd.Timestamp) -> float:
        previous = [date for date in release_dates if date <= reported_at]
        if not previous:
            return float("nan")
        return (reported_at - previous[-1]).total_seconds() / 86400

    data["days_since_release"] = data["reported_at"].map(days_since_release)
    data["duration_days"] = pd.to_numeric(data["duration_days"], errors="coerce")
    data["event_observed"] = pd.to_numeric(data["event_observed"], errors="coerce")
    return data


def fit_model(data: pd.DataFrame, covariates: list[str]) -> tuple[CoxPHFitter, pd.DataFrame]:
    model_data = data[["duration_days", "event_observed", *covariates,
                       "days_since_release"]].dropna().copy()
    model_data["release_gap_stratum"] = pd.qcut(
        model_data["days_since_release"], q=3, labels=False, duplicates="drop"
    )
    model_data = model_data.drop(columns="days_since_release")
    model = CoxPHFitter(penalizer=0.01)
    model.fit(
        model_data,
        duration_col="duration_days",
        event_col="event_observed",
        strata=["release_gap_stratum"],
    )
    return model, model_data


def run(cohort_path: Path, issues_path: Path, tags_path: Path, output_dir: Path,
        figure_dir: Path, links_path: Path) -> dict:
    data = load_baseline(cohort_path, issues_path, tags_path)
    covariates = ["created_year"]
    model_data = data[["duration_days", "event_observed", *covariates,
                       "days_since_release"]].dropna()
    event_count = int(model_data["event_observed"].sum())
    results = {
        "population": "P2 rule-classified bug issues with verified fix and observable release/censoring",
        "event_definition": "first formal release containing the verified fix commit",
        "sample_count": len(model_data),
        "event_count": event_count,
        "censored_count": len(model_data) - event_count,
        "covariates": covariates,
        "strata": "tertiles of days from previous formal release to issue report",
        "post_report_fields_excluded": [
            "comments", "closed_at", "final author_association", "release_wait", "AST metrics"
        ],
        "interpretation": "HR > 1 means a higher instantaneous formal-release rate under the model assumptions, not causation.",
        "diagnostics": {},
        "effects": [],
    }
    if event_count < 10 or model_data[covariates].nunique().min() < 2:
        results["model_status"] = "not_fit"
        results["reason"] = "Too few events or a constant covariate after complete-case filtering."
    else:
        try:
            model, model_data = fit_model(data, covariates)
            results["model_status"] = "fit_with_ridge_penalty_0.01"
            results["sample_count"] = len(model_data)
            results["event_count"] = int(model_data["event_observed"].sum())
            results["censored_count"] = len(model_data) - results["event_count"]
            results["log_likelihood"] = float(model.log_likelihood_)
            results["concordance"] = float(model.concordance_index_)
            for name, row in model.summary.iterrows():
                results["effects"].append({
                    "variable": name,
                    "coefficient": float(row["coef"]),
                    "hazard_ratio": float(row["exp(coef)"]),
                    "ci_lower": float(row["exp(coef) lower 95%"]),
                    "ci_upper": float(row["exp(coef) upper 95%"]),
                    "p_value": float(row["p"]),
                })
            ph = proportional_hazard_test(model, model_data, time_transform="rank")
            results["diagnostics"]["proportional_hazards_rank_test"] = {
                name: {"test_statistic": float(row["test_statistic"]),
                       "p_value": float(row["p"])}
                for name, row in ph.summary.iterrows()
            }
            results["diagnostics"]["penalizer"] = 0.01
            results["diagnostics"]["ph_note"] = "Small exploratory sample; PH tests have limited power."
            figure_dir.mkdir(parents=True, exist_ok=True)
            font_path = Path("C:/Windows/Fonts/msyh.ttc")
            if font_path.exists():
                font_manager.fontManager.addfont(str(font_path))
                plt.rcParams["font.sans-serif"] = [font_manager.FontProperties(fname=font_path).get_name()]
            else:
                plt.rcParams["font.sans-serif"] = ["DejaVu Sans"]
            plt.rcParams["axes.unicode_minus"] = False
            effects = pd.DataFrame(results["effects"])
            fig, ax = plt.subplots(figsize=(7.5, 4.5), constrained_layout=True)
            ax.errorbar(effects["hazard_ratio"], range(len(effects)),
                        xerr=[effects["hazard_ratio"] - effects["ci_lower"],
                              effects["ci_upper"] - effects["hazard_ratio"]],
                        fmt="o", color="#315c78", capsize=3)
            ax.axvline(1, color="#777777", linestyle="--", linewidth=1)
            ax.set_yticks(range(len(effects)), effects["variable"])
            ax.set_xlabel("正式发布即时率比 HR（95% CI）")
            ax.set_title(f"RQ4 上报时可用因素的 Cox 模型（n={len(model_data)}, 事件={results['event_count']}）")
            ax.grid(axis="x", alpha=0.25)
            fig.savefig(figure_dir / "factor_effects.png", dpi=300)
            plt.close(fig)
        except (ArithmeticError, ValueError, RuntimeError) as error:
            results["model_status"] = "unreliable_fit"
            results["reason"] = str(error)
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "factor_summary.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    pd.DataFrame(results["effects"]).to_csv(output_dir / "factor_effects.csv", index=False)

    links = pd.read_csv(links_path)
    high_ids = set(links.loc[links["confidence"].eq("high"), "issue_number"])
    robust = data.loc[data["issue_number"].isin(high_ids)].copy()
    robust_complete = robust.dropna(subset=["duration_days", "event_observed", *covariates])
    results["high_confidence_sensitivity"] = {
        "criterion": "linkage confidence == high in committed RQ4 issue_fix_links.csv",
        "sample_count": len(robust_complete),
        "event_count": int(pd.to_numeric(robust_complete["event_observed"]).sum()),
        "status": "descriptive only; refit requires at least 10 events and nonconstant covariates",
    }
    if results["high_confidence_sensitivity"]["event_count"] >= 10:
        try:
            robust_model, robust_complete = fit_model(robust_complete, covariates)
            results["high_confidence_sensitivity"]["status"] = "refit"
            results["high_confidence_sensitivity"]["sample_count"] = len(robust_complete)
            results["high_confidence_sensitivity"]["effects"] = {
                name: float(row["exp(coef)"])
                for name, row in robust_model.summary.iterrows()
            }
        except (ArithmeticError, ValueError, RuntimeError) as error:
            results["high_confidence_sensitivity"]["status"] = "unreliable_fit"
            results["high_confidence_sensitivity"]["reason"] = str(error)
    (output_dir / "factor_summary.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    pd.DataFrame(results["effects"]).to_csv(output_dir / "factor_effects.csv", index=False)
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cohort", type=Path, default=Path("data/processed/rq4/survival_cohort.csv"))
    parser.add_argument("--issues", type=Path, default=Path("data/processed/issues.csv"))
    parser.add_argument("--tags", type=Path, required=True)
    parser.add_argument("--links", type=Path, default=Path("data/processed/rq4/issue_fix_links.csv"))
    parser.add_argument("--output-dir", type=Path, default=Path("data/processed/rq4"))
    parser.add_argument("--figure-dir", type=Path, default=Path("figures/rq4"))
    args = parser.parse_args()
    result = run(args.cohort, args.issues, args.tags, args.output_dir, args.figure_dir, args.links)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
