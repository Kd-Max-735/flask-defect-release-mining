"""RQ2：Flask 正式发布前后的总体缺陷上报事件研究。

数据：统一使用 ``data/processed/issues.csv`` 的 2026-12-27 冻结快照，以及
``data/processed/rq3_release_inventory.csv`` 的共享正式发布清单。这里的
``rq3_`` 只是历史文件名，发布清单/分类器本身是四个 RQ 的共享输入。

分析单位是 release。主口径把 44 个正式发布（所有类型合并）等权汇总：
局部基线为锚点前 26 周中剔除 ±8 周事件窗后的 18 周周均缺陷数，输出周对齐
ratio 与 release 级 ``Pre/Post/Delta``。RQ3 的 major/minor/patch 对比是另一个
研究问题，不在本脚本重复。

输出（入库）：
  data/processed/rq2_data_flow.csv
  data/processed/rq2_definition_sensitivity.csv
  data/processed/rq2_release_week_decomposition.csv
  data/processed/rq2_event_windows.csv
  data/processed/rq2_release_metrics.csv
  data/processed/rq2_weekly_profile.csv
  data/processed/rq2_overall_effect.csv
  data/processed/rq2_unnormalized_summary.csv
  data/processed/rq2_scenario_members.csv
  data/processed/rq2_placebo_windows.csv
  data/processed/rq2_event_study_meta.json
  figures/rq2_event_window.png
  figures/rq2_robustness.png
"""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from analysis.common import PALETTE, footnote, save, setup  # noqa: E402
from analysis.rq2_data_audit import build_rq2_data_flow  # noqa: E402
from analysis.rq2_defect_audit import (  # noqa: E402
    DEFECT_DEFINITIONS,
    defect_definition_masks,
)
from analysis.release_windows import (  # noqa: E402
    BASELINE_WEEKS,
    EXPECTED_OFFSETS,
    WINDOW_WEEKS,
)
from analysis.rq2_event_study import (  # noqa: E402
    BOOTSTRAP_SEED,
    N_BOOTSTRAP,
    PLACEBO_SHIFT_WEEKS,
    POST_OFFSETS,
    EventStudyInputError,
    bootstrap_release_metrics,
    bootstrap_weekly_profile,
    build_event_windows,
    coverage_start_for_lookback,
    eligible_release_tags,
    release_level_metrics,
    release_week_decomposition,
    release_weekly_counts,
    scenario_masks,
    score_interval,
    selected_metrics,
)
from analysis.rq3_diagnostics import diagnose_release_windows  # noqa: E402
from scripts.config import PROCESSED, ROOT  # noqa: E402

ANALYSIS_START = pd.Timestamp("2015-01-01T00:00:00Z")
ROOT_MANIFEST = ROOT / "MANIFEST.json"
SEED = BOOTSTRAP_SEED
B = N_BOOTSTRAP


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_csv(frame: pd.DataFrame, path: Path, float_format: str | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(
        path,
        index=False,
        encoding="utf-8",
        lineterminator="\n",
        float_format=float_format,
    )


def _scenario_row(
    scenario: str,
    label: str,
    role: str,
    metrics: pd.DataFrame,
    *,
    estimator: str = "mean",
) -> dict[str, object]:
    result = bootstrap_release_metrics(metrics, estimator=estimator, n_bootstrap=B, seed=SEED)
    row: dict[str, object] = {
        "scenario": scenario,
        "scenario_label": label,
        "role": role,
        "n_releases": int(result["n_releases"]),
        "estimator": estimator,
        "pre": result["pre"],
        "post": result["post"],
        "delta": result["delta"],
        "pre_ci_low": result["pre_ci_low"],
        "pre_ci_high": result["pre_ci_high"],
        "post_ci_low": result["post_ci_low"],
        "post_ci_high": result["post_ci_high"],
        "delta_ci_low": result["delta_ci_low"],
        "delta_ci_high": result["delta_ci_high"],
        "delta_interval_position": score_interval(
            float(result["delta"]),
            float(result["delta_ci_low"]),
            float(result["delta_ci_high"]),
        ),
        "ci_status": result["ci_status"],
        "ci_level": result["ci_level"],
        "ci_method": result["ci_method"],
        "ci_seed": result["ci_seed"],
        "ci_n_bootstrap": result["ci_n_bootstrap"],
    }
    return row


def _member_rows(
    scenario: str,
    metrics: pd.DataFrame,
    included_tags: set[str],
) -> list[dict[str, object]]:
    return [
        {
            "scenario": scenario,
            "tag": str(row.tag),
            "release_date": row.release_date,
            "kind": str(row.kind),
            "included": str(row.tag) in included_tags,
        }
        for row in metrics.itertuples(index=False)
    ]


def _definition_sensitivity_rows(
    issues: pd.DataFrame,
    releases: pd.DataFrame,
    *,
    coverage_start: pd.Timestamp,
    coverage_end: pd.Timestamp,
) -> list[dict[str, object]]:
    """在相同发布与窗口口径下比较五种缺陷识别定义。"""

    masks = defect_definition_masks(issues)
    is_issue = issues["kind"].astype(str).eq("issue")
    rows: list[dict[str, object]] = []
    for name, label, expression in DEFECT_DEFINITIONS:
        frame = issues.copy()
        frame["is_bug"] = masks[name].astype(bool).to_numpy()
        windows = build_event_windows(frame, releases)
        diagnostics = diagnose_release_windows(
            windows, coverage_start=coverage_start, coverage_end=coverage_end
        )
        tags = eligible_release_tags(windows, diagnostics)
        eligible = windows.loc[windows["tag"].astype(str).isin(tags)].copy()
        row: dict[str, object] = {
            "definition": name,
            "definition_label": label,
            "rule_expression": expression,
            "bug_issues": int((masks[name].astype(bool) & is_issue).sum()),
            "eligible_releases": len(tags),
        }
        if eligible.empty:
            for column in (
                "pre", "post", "delta", "pre_ci_low", "pre_ci_high",
                "post_ci_low", "post_ci_high", "delta_ci_low", "delta_ci_high",
            ):
                row[column] = float("nan")
            row.update(
                {
                    "delta_interval_position": "not_estimable",
                    "ci_status": "not_estimable",
                    "ci_level": 0.95,
                    "ci_method": "percentile",
                    "ci_seed": SEED,
                    "ci_n_bootstrap": B,
                    "note": "没有任何 release 同时满足窗口/覆盖完整且基线为正，不能估计。",
                }
            )
        else:
            metrics = release_level_metrics(eligible)
            result = bootstrap_release_metrics(metrics, n_bootstrap=B, seed=SEED)
            row.update(
                {
                    "pre": result["pre"],
                    "post": result["post"],
                    "delta": result["delta"],
                    "pre_ci_low": result["pre_ci_low"],
                    "pre_ci_high": result["pre_ci_high"],
                    "post_ci_low": result["post_ci_low"],
                    "post_ci_high": result["post_ci_high"],
                    "delta_ci_low": result["delta_ci_low"],
                    "delta_ci_high": result["delta_ci_high"],
                    "delta_interval_position": score_interval(
                        float(result["delta"]),
                        float(result["delta_ci_low"]),
                        float(result["delta_ci_high"]),
                    ),
                    "ci_status": result["ci_status"],
                    "ci_level": result["ci_level"],
                    "ci_method": result["ci_method"],
                    "ci_seed": result["ci_seed"],
                    "ci_n_bootstrap": result["ci_n_bootstrap"],
                    "note": "仅改变缺陷识别定义；窗口、发布清单与 bootstrap 参数保持一致，正基线筛选随定义重算。",
                }
            )
        rows.append(row)
    return rows


def _make_figures(profile: pd.DataFrame, effects: pd.DataFrame) -> None:
    figure, ax = plt.subplots(figsize=(9, 5.2))
    x = profile["week_offset"].astype(int).to_numpy()
    ax.fill_between(
        x,
        profile["ci_low"].astype(float),
        profile["ci_high"].astype(float),
        color=PALETTE[0],
        alpha=0.18,
        linewidth=0,
        label="release 级 bootstrap 95% 区间",
    )
    ax.plot(
        x,
        profile["mean_ratio"].astype(float),
        color=PALETTE[0],
        marker="o",
        markersize=4,
        linewidth=2,
        label="各偏移周的 release 等权均值",
    )
    ax.axhline(1.0, color="#888888", linestyle="--", linewidth=1, label="发布前局部基线 1.0")
    ax.axvline(0, color="#333333", linewidth=1.2)
    ax.set_xlabel("相对发布锚点的周偏移（0 = 发布当周）")
    ax.set_ylabel("缺陷 issue 上报量 / 局部基线")
    n_releases = int(profile["n_releases"].iloc[0])
    ax.set_title(f"RQ2  Flask 正式发布前后的总体缺陷 issue 上报（n={n_releases} 次发布）")
    ax.legend(loc="upper left")
    footnote(
        ax,
        "数据：2026-12-27 pallets/flask 快照；缺陷口径为共享 is_bug 规则。"
        "基线 = 发布前 -26…-9 周（18 桶）周均缺陷数；事件窗 = -8…+7 周。"
        "区间来自 release 级有放回 bootstrap（B=10,000，seed=20261216）；周不是独立观测。",
    )
    save(figure, "rq2_event_window.png")

    ordered = effects.loc[effects["scenario"] != "raw_weekly_counts"].copy()
    display_order = [
        "main",
        "R1_median",
        "R2_baseline_ge_1",
        "R3_greedy_nonoverlap",
        "R4_exclude_release_week",
        "R5_baseline_13",
        "R5_baseline_52",
        "P1_placebo_shift_26w",
    ]
    ordered["_order"] = ordered["scenario"].map({name: index for index, name in enumerate(display_order)})
    ordered = ordered.sort_values("_order", ascending=False)
    colors = [
        PALETTE[1]
        if role == "primary"
        else ("#777777" if role == "placebo" else PALETTE[0])
        for role in ordered["role"]
    ]
    figure, ax = plt.subplots(figsize=(9, 5.6))
    y = np.arange(len(ordered))
    for index, row in enumerate(ordered.itertuples(index=False)):
        low = float(row.delta_ci_low)
        high = float(row.delta_ci_high)
        ax.errorbar(
            float(row.delta),
            index,
            xerr=[[float(row.delta) - low], [high - float(row.delta)]],
            fmt="o",
            color=colors[index],
            capsize=3,
            markersize=6,
            linewidth=1.6,
        )
    ax.axvline(0, color="#333333", linewidth=1.1, linestyle="--")
    ax.set_yticks(y, ordered["scenario_label"].astype(str))
    ax.set_xlabel("Delta = 发布后 8 周平均 ratio − 发布前 8 周平均 ratio")
    ax.set_title("RQ2  总体发布前后差异的预设稳健性与负向时间安慰剂")
    footnote(
        ax,
        "点为 release 等权汇总，横线为 95% percentile bootstrap 区间；中位数为替代估计量。"
        "各情景样本/口径不同，不按区间是否跨 0 筛选主结果；安慰剂把伪锚点前移 26 周。",
    )
    save(figure, "rq2_robustness.png")


def run_analysis() -> dict[str, object]:
    issues_path = PROCESSED / "issues.csv"
    inventory_path = PROCESSED / "rq3_release_inventory.csv"
    if not issues_path.exists() or not inventory_path.exists():
        raise SystemExit("缺少 RQ2 输入；请先准备 data/processed/issues.csv 与共享发布清单")

    issues = pd.read_csv(issues_path, encoding="utf-8-sig")
    inventory = pd.read_csv(inventory_path, encoding="utf-8-sig")
    inventory["release_date"] = pd.to_datetime(inventory["release_date"], utc=True, errors="raise")
    releases = inventory.loc[
        inventory["release_date"] >= ANALYSIS_START, ["tag", "release_date"]
    ].copy()
    if releases.empty:
        raise EventStudyInputError("2015-01-01 之后没有正式发布")

    # 主窗口只由已入库的 issues.csv + 共享发布清单重建；无需 raw git_tags.csv。
    primary = build_event_windows(issues, releases)
    if sorted(primary["week_offset"].unique().tolist()) != list(EXPECTED_OFFSETS):
        raise EventStudyInputError("主窗口周偏移不完整")
    if primary.duplicated(["tag", "week_offset"]).any():
        raise EventStudyInputError("主窗口存在重复 release × offset")

    manifest = json.loads(ROOT_MANIFEST.read_text(encoding="utf-8"))
    coverage = manifest["coverage"]
    coverage_start = pd.Timestamp(coverage["C_start"]).tz_convert("UTC")
    coverage_end = pd.Timestamp(coverage["C_end"]).tz_convert("UTC")
    week = pd.Timedelta(weeks=1)
    diagnostics_all = diagnose_release_windows(
        primary, coverage_start=coverage_start, coverage_end=coverage_end
    )
    eligible_tags = eligible_release_tags(primary, diagnostics_all)
    flow_frame = build_rq2_data_flow(
        issues, inventory, diagnostics_all, analysis_start=ANALYSIS_START
    )
    eligible = primary.loc[primary["tag"].astype(str).isin(eligible_tags)].copy()
    diagnostics = diagnostics_all.loc[
        diagnostics_all["tag"].astype(str).isin(eligible_tags)
    ].reset_index(drop=True)
    if eligible.empty:
        raise EventStudyInputError("没有窗口、覆盖完整且基线为正的 release")

    base_metrics = release_level_metrics(eligible)
    masks = scenario_masks(eligible, diagnostics=diagnostics)
    effects: list[dict[str, object]] = []
    members: list[dict[str, object]] = []
    retained_tags = set(eligible["tag"].astype(str))

    def add(
        scenario: str,
        label: str,
        role: str,
        metrics: pd.DataFrame,
        included_tags: set[str],
        *,
        estimator: str = "mean",
    ) -> None:
        effects.append(_scenario_row(scenario, label, role, metrics, estimator=estimator))
        members.extend(_member_rows(scenario, base_metrics, included_tags))

    # 月/日均不分组：所有 release 等权。主口径在脚本运行前已固定，不被事后情景替换。
    add("main", "主口径：全部 release", "primary", selected_metrics(base_metrics, masks["all"]), retained_tags)
    add(
        "R1_median",
        "R1：类型内(总体)中位数汇总",
        "robustness",
        base_metrics,
        retained_tags,
        estimator="median",
    )
    for scenario, label in (
        ("R2_baseline_ge_1", "R2：排除基线周均 <1 的 release"),
        ("R3_greedy_nonoverlap", "R3：贪心非重叠日历窗口子集"),
    ):
        subset = selected_metrics(base_metrics, masks[scenario])
        add(scenario, label, "robustness", subset, set(subset["tag"].astype(str)))
    excluded_release_week = release_level_metrics(
        eligible, post_offsets=tuple(offset for offset in POST_OFFSETS if offset != 0)
    )
    add(
        "R4_exclude_release_week",
        "R4：剔除发布当周（0）",
        "robustness",
        excluded_release_week,
        retained_tags,
    )

    for lookback in (13, 52):
        windows_l = build_event_windows(issues, releases, baseline_lookback_weeks=lookback)
        # diagnose_release_windows 固定按 26 周判断覆盖起点；平移输入边界后，
        # 它等价于要求 C_start <= anchor - lookback 周（13 周更宽，52 周更严）。
        diagnostics_l = diagnose_release_windows(
            windows_l,
            coverage_start=coverage_start_for_lookback(coverage_start, lookback),
            coverage_end=coverage_end,
        )
        tags_l = eligible_release_tags(windows_l, diagnostics_l)
        metrics_l_all = release_level_metrics(
            windows_l.loc[windows_l["tag"].astype(str).isin(tags_l)]
        )
        included_l = set(metrics_l_all["tag"].astype(str))
        add(
            f"R5_baseline_{lookback}",
            f"R5：局部基线回看 {lookback} 周",
            "robustness",
            metrics_l_all,
            included_l,
        )

    shift_weeks = -PLACEBO_SHIFT_WEEKS
    placebo_windows = build_event_windows(issues, releases, shift_weeks=shift_weeks)
    placebo_diagnostics = diagnose_release_windows(
        placebo_windows,
        coverage_start=coverage_start - shift_weeks * week,
        coverage_end=coverage_end,
    )
    placebo_tags = eligible_release_tags(placebo_windows, placebo_diagnostics)
    placebo_metrics = release_level_metrics(
        placebo_windows.loc[placebo_windows["tag"].astype(str).isin(placebo_tags)]
    )
    add(
        "P1_placebo_shift_26w",
        "P1：假锚点前移 26 周（安慰剂）",
        "placebo",
        placebo_metrics,
        set(placebo_metrics["tag"].astype(str)),
    )

    effects_frame = pd.DataFrame.from_records(effects)
    effect_columns = [
        "scenario",
        "scenario_label",
        "role",
        "n_releases",
        "estimator",
        "pre",
        "post",
        "delta",
        "pre_ci_low",
        "pre_ci_high",
        "post_ci_low",
        "post_ci_high",
        "delta_ci_low",
        "delta_ci_high",
        "delta_interval_position",
        "ci_status",
        "ci_level",
        "ci_method",
        "ci_seed",
        "ci_n_bootstrap",
    ]
    effects_frame = effects_frame.loc[:, effect_columns]

    raw_counts = release_weekly_counts(eligible)
    raw_result = bootstrap_release_metrics(raw_counts, n_bootstrap=B, seed=SEED)
    raw_frame = pd.DataFrame(
        [
            {
                "scenario": "raw_weekly_counts",
                "scenario_label": "未归一化：每周缺陷 issue 数",
                "n_releases": raw_result["n_releases"],
                **{key: raw_result[key] for key in ("pre", "post", "delta")},
                "pre_ci_low": raw_result["pre_ci_low"],
                "pre_ci_high": raw_result["pre_ci_high"],
                "post_ci_low": raw_result["post_ci_low"],
                "post_ci_high": raw_result["post_ci_high"],
                "delta_ci_low": raw_result["delta_ci_low"],
                "delta_ci_high": raw_result["delta_ci_high"],
                "ci_status": raw_result["ci_status"],
                "ci_method": raw_result["ci_method"],
                "ci_level": raw_result["ci_level"],
                "ci_seed": raw_result["ci_seed"],
                "ci_n_bootstrap": raw_result["ci_n_bootstrap"],
            }
        ]
    )
    profile = bootstrap_weekly_profile(eligible, n_bootstrap=B, seed=SEED)
    week_decomposition = release_week_decomposition(eligible)
    definition_sensitivity = pd.DataFrame.from_records(
        _definition_sensitivity_rows(
            issues,
            releases,
            coverage_start=coverage_start,
            coverage_end=coverage_end,
        )
    )
    members_frame = pd.DataFrame.from_records(members)
    primary_metrics = base_metrics.copy()
    primary_metrics["input_snapshot_sha256"] = _sha256(issues_path)

    _write_csv(flow_frame, PROCESSED / "rq2_data_flow.csv", "%.10f")
    _write_csv(definition_sensitivity, PROCESSED / "rq2_definition_sensitivity.csv", "%.10f")
    _write_csv(
        pd.DataFrame([week_decomposition]),
        PROCESSED / "rq2_release_week_decomposition.csv",
        "%.10f",
    )
    _write_csv(primary, PROCESSED / "rq2_event_windows.csv")
    _write_csv(primary_metrics, PROCESSED / "rq2_release_metrics.csv", "%.10f")
    _write_csv(profile, PROCESSED / "rq2_weekly_profile.csv", "%.10f")
    _write_csv(effects_frame, PROCESSED / "rq2_overall_effect.csv", "%.10f")
    _write_csv(raw_frame, PROCESSED / "rq2_unnormalized_summary.csv", "%.10f")
    _write_csv(members_frame, PROCESSED / "rq2_scenario_members.csv")
    _write_csv(placebo_windows, PROCESSED / "rq2_placebo_windows.csv")

    meta: dict[str, object] = {
        "table": "rq2_event_study",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "generator": "python -m analysis.02_release_event_study",
        "analysis_start": "2015-01-01T00:00:00Z",
        "data_snapshot": {
            "file": "MANIFEST.json",
            "snapshot_id": manifest.get("snapshot_id"),
            "sha256": _sha256(ROOT_MANIFEST),
            "coverage": manifest.get("coverage"),
        },
        "inputs": {
            "issues": {
                "path": "data/processed/issues.csv",
                "sha256": _sha256(issues_path),
                "rows": int(len(issues)),
            },
            "release_inventory": {
                "path": "data/processed/rq3_release_inventory.csv",
                "sha256": _sha256(inventory_path),
                "rows": int(len(inventory)),
                "note": "rq3_ 为历史文件名；该清单使用共享正式 tag 与 classify_release 分类。",
            },
        },
        "defect_definition": "kind == issue 且 is_bug 为真；is_bug 为共享规则口径，尚未人工验证。",
        "window": {
            "window_weeks": WINDOW_WEEKS,
            "offsets": list(EXPECTED_OFFSETS),
            "baseline_weeks": BASELINE_WEEKS,
            "baseline_buckets": BASELINE_WEEKS - WINDOW_WEEKS,
            "baseline_offsets": "-26…-9（不含事件窗）",
            "half_open": "[anchor+k周, anchor+(k+1)周)，UTC",
        },
        "summary": {
            "candidate_releases": int(primary["tag"].nunique()),
            "releases_total": int(len(eligible_tags)),
            "releases_with_positive_baseline": int(
                (primary.groupby("tag")["baseline_weekly_bugs"].first() > 0).sum()
            ),
            "excluded_zero_baseline": int(
                (primary.groupby("tag")["baseline_weekly_bugs"].first() <= 0).sum()
            ),
            "excluded_incomplete_coverage": int((~diagnostics_all["coverage_complete"]).sum()),
            "overlap_any_releases": int(diagnostics["overlaps_any"].sum()),
            "low_baseline_releases": int(diagnostics["low_baseline"].sum()),
            "greedy_nonoverlap_releases": int(diagnostics["greedy_nonoverlap"].sum()),
        },
        "bootstrap": {
            "unit": "release",
            "seed": SEED,
            "n_bootstrap": B,
            "rng": "PCG64",
            "ci_level": 0.95,
            "method": "percentile",
            "quantile_method": "linear",
        },
        "scenarios": {
            row["scenario"]: {
                "label": row["scenario_label"],
                "role": row["role"],
                "n_releases": int(row["n_releases"]),
                "estimator": row["estimator"],
            }
            for row in effects
        },
        "release_week_decomposition": week_decomposition,
        "defect_definition_sensitivity": {
            row["definition"]: {
                "label": row["definition_label"],
                "rule_expression": row["rule_expression"],
                "bug_issues": int(row["bug_issues"]),
                "eligible_releases": int(row["eligible_releases"]),
                "ci_status": str(row["ci_status"]),
            }
            for row in definition_sensitivity.to_dict(orient="records")
        },
        "interpretation_limits": [
            "release 等权、周不是独立观测；置信区间不修复窗口重叠带来的时间依赖。",
            "主口径是探索性描述，不作发布导致缺陷的因果解释；不得以区间是否跨 0 替换预设主口径。",
            "安慰剂检验只把一个固定的负向伪锚点前移 26 周，不等同于随机化检验。",
            (
                f"覆盖 {int(diagnostics['overlaps_any'].sum())}/{len(eligible_tags)} 窗口重叠、"
                f"{int(diagnostics['low_baseline'].sum())}/{len(eligible_tags)} 低基线等限制"
                "须与 RQ3 共同披露。"
            ),
        ],
    }
    (PROCESSED / "rq2_event_study_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    try:
        _make_figures(profile, effects_frame)
    except Exception as exc:  # 图是交付物，失败必须让入口失败，不能静默跳过
        raise RuntimeError("RQ2 图生成失败") from exc
    return {
        "main": effects_frame.loc[effects_frame["scenario"] == "main"].iloc[0].to_dict(),
        "raw": raw_frame.iloc[0].to_dict(),
        "counts": meta["summary"],
    }


def main() -> int:
    setup()
    result = run_analysis()
    main_row = result["main"]
    raw_row = result["raw"]
    print(
        "RQ2 主口径："
        f"n={int(main_row['n_releases'])}，Pre={main_row['pre']:.6f}，"
        f"Post={main_row['post']:.6f}，Delta={main_row['delta']:.6f} "
        f"95% CI [{main_row['delta_ci_low']:.6f}, {main_row['delta_ci_high']:.6f}]"
    )
    print(
        "未归一化计数/周："
        f"Pre={raw_row['pre']:.6f}，Post={raw_row['post']:.6f}，"
        f"Delta={raw_row['delta']:.6f} [{raw_row['delta_ci_low']:.6f}, {raw_row['delta_ci_high']:.6f}]"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
