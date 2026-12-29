"""当前 Flask 项目的文档、仓库纪律、表格与跨 RQ 一致性自检。

用法：
  python -m scripts.validate            # 必需交付缺失或口径不一致即失败
  python -m scripts.validate --strict   # 另外把警告视为失败

早期脚手架检查的 ``issue_lifecycle.csv``、``issue_fix_release.csv`` 与
``link_report.json`` 已不再是现行主链交付；校验器改为检查 RQ2 总体事件研究、
RQ3 发布类型异质性与 RQ4 生命周期/覆盖率产物。
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd

from scripts.config import PROCESSED, ROOT, bootstrap

REQUIRED_DOCS = [
    "README.md",
    "LICENSE",
    "MANIFEST.json",
    "analysis/README.md",
    "analysis/rq4/README.md",
    "docs/methodology.md",
    "docs/data-dictionary.md",
    "docs/threats-to-validity.md",
    "docs/rq2-runbook.md",
    "docs/rq2-defect-codebook.md",
    "docs/annotation-guide.md",
    "report/main.md",
    "report/p4_rq4.md",
]

REQUIRED_OUTPUTS = [
    "data/processed/rq3_type_robustness.csv",
    "data/processed/rq4/factor_summary.json",
    "data/processed/rq4/ast_summary.csv",
    "data/processed/rq4/evidence_survival.csv",
    "data/processed/rq4/coverage_by_year.csv",
    "figures/rq4/survival_groups.png",
]

REQUIRED_COLUMNS: dict[str, list[str]] = {
    "issues.csv": [
        "number", "kind", "state", "created_at", "closed_at",
        "author_association", "labels", "is_bug", "is_bug_label",
        "is_bug_keyword", "title_len", "body_len", "time_to_close_days",
    ],
    "rq2_event_windows.csv": [
        "tag", "release_date", "kind", "week_offset", "bug_count",
        "baseline_weekly_bugs", "ratio",
    ],
    "rq2_release_metrics.csv": [
        "tag", "release_date", "kind", "baseline_weekly_bugs", "pre", "post", "delta",
    ],
    "rq2_overall_effect.csv": [
        "scenario", "role", "n_releases", "estimator", "pre", "post", "delta",
        "pre_ci_low", "pre_ci_high", "post_ci_low", "post_ci_high",
        "delta_ci_low", "delta_ci_high", "ci_status",
    ],
    "rq2_data_flow.csv": ["stage", "step", "count", "denominator", "fraction", "notes"],
    "rq2_definition_sensitivity.csv": [
        "definition", "bug_issues", "eligible_releases", "pre", "post", "delta",
        "delta_ci_low", "delta_ci_high", "ci_status",
    ],
    "rq2_release_week_decomposition.csv": [
        "n_releases", "pre_mean_ratio", "release_week_mean_ratio",
        "other_post_mean_ratio", "post_mean_ratio", "delta",
        "release_week_contribution", "other_post_contribution",
        "release_week_share_of_delta",
    ],
    "rq3_release_windows.csv": [
        "tag", "release_date", "kind", "week_offset", "bug_count",
        "baseline_weekly_bugs", "ratio",
    ],
    "rq3_release_type_summary.csv": [
        "kind", "n_releases", "pre", "post", "delta", "pre_ci_low", "pre_ci_high",
        "post_ci_low", "post_ci_high", "delta_ci_low", "delta_ci_high", "ci_status",
    ],
    "rq3_type_contrasts.csv": [
        "contrast", "estimate", "ci_low", "ci_high", "ci_status",
    ],
    "rq4/lifecycle.csv": [
        "issue_number", "created_at", "duration_days", "event_observed",
        "lifecycle_status", "observation_end",
    ],
    "rq4/survival_cohort.csv": [
        "issue_number", "duration_days", "event_observed", "lifecycle_status",
    ],
    "rq4/coverage_screening.csv": ["outcome", "issue_count", "fraction"],
    "rq4/evidence_survival.csv": [
        "evidence_type", "cohort_count", "event_count", "censored_count",
    ],
}

class Report:
    def __init__(self, strict: bool) -> None:
        self.strict = strict
        self.failures: list[str] = []
        self.warnings: list[str] = []

    def ok(self, message: str) -> None:
        print(f"[ OK ] {message}")

    def warn(self, message: str) -> None:
        print(f"[WARN] {message}")
        self.warnings.append(message)

    def fail(self, message: str) -> None:
        print(f"[FAIL] {message}")
        self.failures.append(message)

    def check(self, message: str, passed: bool, *, hard: bool = True) -> None:
        if passed:
            self.ok(message)
        elif hard:
            self.fail(message)
        else:
            self.warn(message)


def _load_json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def is_git_repo() -> bool:
    return (ROOT / ".git").exists()


def tracked_files(prefix: str) -> list[str]:
    proc = subprocess.run(
        ["git", "ls-files", "--", prefix],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return [line for line in proc.stdout.splitlines() if line.strip()]


def check_docs(report: Report) -> None:
    for relative in REQUIRED_DOCS:
        path = ROOT / relative
        report.check(f"文档存在：{relative}", path.exists() and path.stat().st_size > 0)
    for relative in REQUIRED_OUTPUTS:
        path = ROOT / relative
        report.check(f"交付物存在：{relative}", path.exists() and path.stat().st_size > 0)
    main_report = ROOT / "report" / "main.md"
    if main_report.exists():
        report.check(
            "主报告不含 TODO 占位符",
            "TODO" not in main_report.read_text(encoding="utf-8"),
        )


def check_manifest(report: Report) -> None:
    """校验数据与文档的清单内容；环境相关的图表字节由 freeze_snapshot --check 校验。

    run_all 会在不同字体/依赖的机器上重绘 PNG，因此末尾的自检不能要求重绘
    后 PNG 与提交时的字节仍相同；CI 在重放前仍会执行完整的 freeze --check。
    """

    from scripts.freeze_snapshot import build_deliverable_manifest

    manifest_path = ROOT / "MANIFEST.json"
    try:
        saved = json.loads(manifest_path.read_text(encoding="utf-8"))
        built = build_deliverable_manifest(ROOT)
        built["files"]["figures"] = saved.get("files", {}).get("figures", [])
        if saved == built:
            report.ok("MANIFEST.json 与入库数据、文档哈希一致")
        else:
            changed = [
                key for key in sorted(set(saved) | set(built)) if saved.get(key) != built.get(key)
            ]
            details = ",".join(changed)
            if "files" in changed:
                paths = []
                for group in ("processed", "reports"):
                    old_entries = {
                        item["path"]: item
                        for item in saved.get("files", {}).get(group, [])
                    }
                    new_entries = {
                        item["path"]: item
                        for item in built.get("files", {}).get(group, [])
                    }
                    paths.extend(
                        path
                        for path in sorted(set(old_entries) | set(new_entries))
                        if old_entries.get(path) != new_entries.get(path)
                    )
                details += ":" + ",".join(paths[:20])
            report.fail(f"MANIFEST.json 与入库数据、文档哈希一致（差异：{details}）")
    except Exception as exc:  # noqa: BLE001 - 校验结果需要直接展示原因
        report.fail(f"MANIFEST.json 无法校验：{exc}")


def check_hygiene(report: Report) -> None:
    if not is_git_repo():
        report.warn("当前目录不是 Git 仓库，跳过跟踪文件检查（git init 后重跑）")
        return
    for prefix, label in [
        (".env", ".env 凭证文件"),
        ("data/raw", "data/raw 原始数据"),
        ("data/interim", "data/interim 中间数据"),
    ]:
        found = [f for f in tracked_files(prefix) if not f.endswith(".gitkeep")]
        report.check(f"{label}未被跟踪", not found, hard=False)
        if found:
            report.warn(f"  被跟踪的路径：{', '.join(found[:5])}")
    legacy = [
        f
        for f in tracked_files("data")
        if f.startswith(("data/rq2/raw/", "data/processed/rq2/"))
    ]
    report.check("错误项目的 RQ2 原始/缓存文件未入库", not legacy, hard=False)
    if legacy:
        report.warn(f"  误入库路径：{', '.join(legacy[:5])}")


def check_tables(report: Report) -> None:
    for filename, columns in REQUIRED_COLUMNS.items():
        path = PROCESSED / filename
        if not path.exists():
            report.fail(f"缺少必需表：data/processed/{filename}")
            continue
        try:
            frame = pd.read_csv(path, encoding="utf-8-sig")
        except Exception as exc:  # noqa: BLE001 - 把原始解析错误给组员看
            report.fail(f"{filename} 无法解析：{exc}")
            continue
        report.check(f"{filename} 非空", len(frame) > 0)
        missing = [column for column in columns if column not in frame.columns]
        report.check(f"{filename} 字段齐全", not missing)
        if missing:
            report.fail(f"  {filename} 缺字段：{missing}")

        if "number" in frame.columns:
            key = "number"
        elif "issue_number" in frame.columns:
            key = "issue_number"
        else:
            key = None
        if key is not None:
            duplicated = int(frame[key].duplicated().sum())
            report.check(f"{filename} 中 {key} 唯一", duplicated == 0)
            report.check(f"{filename} 中 {key} 无空值", int(frame[key].isna().sum()) == 0)

        if "created_at" in frame.columns:
            created = pd.to_datetime(frame["created_at"], utc=True, errors="coerce", format="ISO8601")
            report.check(f"{filename} 中 created_at 可解析", int(created.isna().sum()) == 0)
            if created.notna().any():
                future = int((created > pd.Timestamp.now(tz="UTC")).sum())
                report.check(f"{filename} 中无未来时间", future == 0)


def check_release_windows(report: Report) -> None:
    from analysis.release_windows import assert_event_windows_valid

    frames: dict[str, pd.DataFrame] = {}
    for filename in ("rq2_event_windows.csv", "rq3_release_windows.csv"):
        path = PROCESSED / filename
        if not path.exists():
            continue
        frame = pd.read_csv(path, encoding="utf-8-sig")
        if "week_offset" not in frame.columns or "tag" not in frame.columns:
            continue
        try:
            assert_event_windows_valid(frame)
            report.ok(f"{filename} 通过共享窗口契约")
        except Exception as exc:  # noqa: BLE001 - 原样呈现契约错误
            report.fail(f"{filename} 未通过共享窗口契约：{exc}")
            continue
        counts = frame.groupby("tag")["week_offset"].nunique()
        report.check(f"{filename} 每个 release 恰有 16 个周桶", bool((counts == 16).all()))
        report.check(
            f"{filename} 无重复 release×offset",
            not frame.duplicated(["tag", "week_offset"]).any(),
        )
        frames[filename] = frame

    if len(frames) == 2:
        left = frames["rq2_event_windows.csv"].sort_values(["tag", "week_offset"]).reset_index(drop=True)
        right = frames["rq3_release_windows.csv"].sort_values(["tag", "week_offset"]).reset_index(drop=True)
        columns = ["tag", "week_offset", "bug_count", "baseline_weekly_bugs", "ratio"]
        equal = len(left) == len(right) and left[columns].equals(right[columns])
        report.check("RQ2 与 RQ3 共用同一份 44 release × 16 周缺陷计数", equal)


def check_cross_outputs(report: Report) -> None:
    issues_path = PROCESSED / "issues.csv"
    effect_path = PROCESSED / "rq2_overall_effect.csv"
    metrics_path = PROCESSED / "rq2_release_metrics.csv"
    summary_path = PROCESSED / "rq3_release_type_summary.csv"
    rq4_summary_path = PROCESSED / "rq4/lifecycle_summary.json"
    screening_path = PROCESSED / "rq4/coverage_screening.csv"
    rule_path = PROCESSED / "rq2_rule_diagnostic.json"
    required = (issues_path, effect_path, metrics_path, summary_path, rq4_summary_path, screening_path, rule_path)
    if not all(path.exists() for path in required):
        report.warn("跨 RQ 核对跳过：有输入文件缺失（已在上方记为失败）")
        return
    issues = pd.read_csv(issues_path, encoding="utf-8-sig")
    effect = pd.read_csv(effect_path, encoding="utf-8-sig")
    metrics = pd.read_csv(metrics_path, encoding="utf-8-sig")
    summary = pd.read_csv(summary_path, encoding="utf-8-sig")
    rule = _load_json(rule_path)
    screening = pd.read_csv(screening_path, encoding="utf-8-sig")
    primary = effect.loc[effect["scenario"].eq("main")]
    flow_path = PROCESSED / "rq2_data_flow.csv"
    sensitivity_path = PROCESSED / "rq2_definition_sensitivity.csv"
    decomposition_path = PROCESSED / "rq2_release_week_decomposition.csv"
    if flow_path.exists() and sensitivity_path.exists() and decomposition_path.exists():
        flow = pd.read_csv(flow_path, encoding="utf-8-sig").set_index("step")
        sensitivity = pd.read_csv(sensitivity_path, encoding="utf-8-sig").set_index("definition")
        decomposition = pd.read_csv(decomposition_path, encoding="utf-8-sig").iloc[0]
        report.check(
            "RQ2 样本流保留 issue 数与规则诊断一致",
            int(flow.loc["issue_rows_retained", "count"]) == rule["overall"]["issue_count"],
        )
        report.check(
            "RQ2 样本流候选 release 数与主口径一致",
            int(flow.loc["candidate_releases_since_2015", "count"]) == len(metrics),
        )
        shared = sensitivity.loc["shared_rule"]
        report.check(
            "RQ2 定义敏感性主口径与主结果一致",
            int(shared["eligible_releases"]) == len(metrics)
            and len(primary) == 1
            and abs(float(shared["delta"]) - float(primary.iloc[0]["delta"])) < 1e-8,
        )
        report.check(
            "RQ2 发布当周分解闭合且 delta 与主口径一致",
            len(primary) == 1
            and abs(float(decomposition["delta"]) - float(primary.iloc[0]["delta"])) < 1e-8
            and abs(
                float(decomposition["release_week_contribution"])
                + float(decomposition["other_post_contribution"])
                - float(decomposition["delta"])
            )
            < 1e-8,
        )
    else:
        report.warn("RQ2 新增审计表缺失，跳过样本流/敏感性/当周分解核对")

    report.check("RQ2 总体效应恰有一行主口径", len(primary) == 1)
    if len(primary) == 1:
        row = primary.iloc[0]
        report.check("RQ2 主口径只使用一个主设计", effect["role"].eq("primary").sum() == 1)
        report.check("RQ2 主口径 n 与 release 指标行数一致", int(row["n_releases"]) == len(metrics))
        for column in ("pre", "post", "delta"):
            report.check(
                f"RQ2 主口径 {column} 等于 release 等权均值",
                abs(float(row[column]) - float(metrics[column].mean())) < 1e-8,
            )
        report.check(
            "RQ2 主口径 delta 等于 post-pre",
            abs(float(row["delta"]) - (float(row["post"]) - float(row["pre"]))) < 1e-8,
        )
        report.check(
            "RQ2 主口径 95% 区间包含点估计",
            float(row["delta_ci_low"]) <= float(row["delta"]) <= float(row["delta_ci_high"]),
        )
    report.check("RQ3 三组 n 之和等于纳入 release 数", int(summary["n_releases"].sum()) == len(metrics))
    report.check("RQ3 只有三个类型组", set(summary["kind"]) == {"major", "minor", "patch"})

    kind_issue = issues.loc[issues["kind"].eq("issue")]
    report.check("规则诊断的 issue 数与主表一致", int(rule["overall"]["issue_count"]) == len(kind_issue))
    bug_count = int(kind_issue["is_bug"].astype(str).str.lower().isin({"true", "1"}).sum())
    report.check("规则诊断的选中缺陷数可复算", int(rule["overall"]["selected_rule_bug_count"]) == bug_count)

    screening_total = int(screening["issue_count"].sum())
    report.check("RQ4 互斥筛选合计等于规则缺陷数", screening_total == bug_count)
    survival_path = PROCESSED / "rq4/survival_cohort.csv"
    if survival_path.exists():
        cohort = pd.read_csv(survival_path, encoding="utf-8-sig")
        included = int(
            screening.loc[
                screening["outcome"].isin(["observed_release", "right_censored_unreleased"]),
                "issue_count",
            ].sum()
        )
        report.check("RQ4 survival_cohort 行数等于发布+右删失", len(cohort) == included)
        report.check("RQ4 生存队列事件数等于 observed_release", int(cohort["event_observed"].sum()) == int(
            screening.loc[screening["outcome"].eq("observed_release"), "issue_count"].sum()
        ))
        report.check(
            "RQ4 survival_summary 的样本数与 survival_cohort 一致",
            int(_load_json(PROCESSED / "rq4/survival_summary.json").get("sample_count", -1)) == len(cohort),
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="项目文档、仓库纪律与跨 RQ 数据自检")
    parser.add_argument("--strict", action="store_true", help="警告也视为失败")
    args = parser.parse_args()

    bootstrap()
    report = Report(strict=args.strict)

    print("== 文档 ==")
    check_docs(report)
    print("\n== 仓库纪律 ==")
    check_hygiene(report)
    print("\n== 公开清单 ==")
    check_manifest(report)
    print("\n== 必需数据表 ==")
    check_tables(report)
    print("\n== 共享发布窗口 ==")
    check_release_windows(report)
    print("\n== 跨 RQ 一致性 ==")
    check_cross_outputs(report)

    print(f"\n失败 {len(report.failures)} 项，警告 {len(report.warnings)} 项")
    if report.failures:
        return 1
    if args.strict and report.warnings:
        print("--strict 模式下警告视为失败。")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
