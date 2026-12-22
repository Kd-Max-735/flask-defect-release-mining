"""归一化原始数据，生成分析用的两张主表。

  data/processed/issues.csv          全部 issue + PR 的结构化字段（RQ1 / RQ2 用）
  data/processed/issue_lifecycle.csv 缺陷 issue + 发布关联（RQ3 用）

缺陷判定采用"标签优先、关键词兜底"的两段式：
  - is_bug_label   ：labels 命中 BUG_LABELS；
  - is_bug_keyword ：标题命中缺陷词表（只用标题，正文噪声太大）；
  - is_bug         ：有标签用标签，无标签退化为关键词 —— 这个选择必须写进报告。
P2 的人工标注集用来估计这套规则的准确率与 κ。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

if __package__ in (None, ""):
    # 支持 `python scripts/build_dataset.py` 直接运行，而不只是 `python -m ...`
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd

from scripts.config import PROCESSED, RAW, bootstrap

BUG_LABELS = {
    "bug",
    "type: bug",
    "defect",
    "confirmed bug",
    "bug report",
    "bugfix",
    "regression",
}
BUG_KEYWORDS = (
    "error",
    "crash",
    "exception",
    "traceback",
    "fail",
    "broken",
    "wrong",
    "bug",
    "regression",
    "doesn't work",
    "does not work",
    "not working",
    "报错",
    "错误",
)
CORE_ASSOCIATIONS = {"OWNER", "MEMBER", "COLLABORATOR"}


def load_raw_issues() -> pd.DataFrame:
    path = RAW / "issues.jsonl"
    if not path.exists():
        raise SystemExit("缺少 data/raw/issues.jsonl，请先运行：python -m scripts.collect_issues")

    records = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            item = json.loads(line)
            labels = [lab["name"] for lab in item.get("labels") or []]
            title = item.get("title") or ""
            is_pr = "pull_request" in item
            pr = item.get("pull_request") or {}
            bug_label = any(lab.strip().lower() in BUG_LABELS for lab in labels)
            lowered = title.lower()
            bug_keyword = any(word in lowered for word in BUG_KEYWORDS)
            records.append(
                {
                    "number": item["number"],
                    "kind": "pr" if is_pr else "issue",
                    "state": item.get("state"),
                    "created_at": item.get("created_at"),
                    "closed_at": item.get("closed_at"),
                    "author": (item.get("user") or {}).get("login"),
                    "author_association": item.get("author_association"),
                    "comments": item.get("comments", 0),
                    "labels": ";".join(labels),
                    "label_count": len(labels),
                    "title_len": len(title),
                    "body_len": len(item.get("body") or ""),
                    "is_bug_label": bool(bug_label),
                    "is_bug_keyword": bool(bug_keyword),
                    "is_bug": bool(bug_label) if labels else bool(bug_keyword),
                    "is_merged": bool(pr.get("merged_at")),
                    "merged_at": pr.get("merged_at"),
                    "merge_commit_sha": pr.get("merge_commit_sha"),
                }
            )
    frame = pd.DataFrame.from_records(records)
    return frame


def to_utc(series: pd.Series) -> pd.Series:
    return pd.to_datetime(series, utc=True, errors="coerce", format="ISO8601")


def main() -> int:
    parser = argparse.ArgumentParser(description="构建 processed 分析表")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()

    bootstrap()
    issues = load_raw_issues()
    issues["created_at"] = to_utc(issues["created_at"])
    issues["closed_at"] = to_utc(issues["closed_at"])
    issues["created_year"] = issues["created_at"].dt.year
    # 用 strftime 而不是 to_period：避免 pandas 丢弃时区时的告警噪声
    issues["created_month"] = issues["created_at"].dt.strftime("%Y-%m")
    issues["time_to_close_days"] = (
        (issues["closed_at"] - issues["created_at"]).dt.total_seconds() / 86400
    ).round(2)
    issues["is_core_author"] = issues["author_association"].isin(CORE_ASSOCIATIONS)
    issues = issues.sort_values("created_at").reset_index(drop=True)

    PROCESSED.mkdir(parents=True, exist_ok=True)
    issues_path = PROCESSED / "issues.csv"
    issues.to_csv(issues_path, index=False, encoding="utf-8-sig", lineterminator="\n")

    # ---- RQ3 输入表：缺陷 issue + 发布关联 ----
    link_path = PROCESSED / "issue_fix_release.csv"
    if link_path.exists():
        link = pd.read_csv(link_path, encoding="utf-8-sig")
        link["first_tag_date"] = to_utc(link["first_tag_date"])
        merged = issues.merge(
            link[["number", "link_source", "commit_sha", "first_tag", "first_tag_date",
                  "first_tag_by_date"]],
            on="number",
            how="left",
        )
    else:
        print("[提示] 未找到 issue_fix_release.csv，跳过发布关联（先跑 link_issue_to_release）")
        merged = issues.copy()
        merged["link_source"] = ""
        merged["commit_sha"] = ""
        merged["first_tag"] = ""
        merged["first_tag_by_date"] = ""
        # 用 NaT 而非 None：保证列仍是 datetime64，后面做时间差才不会退化成 object
        merged["first_tag_date"] = pd.NaT

    # 只保留 issue：PR 也可能被打上 bug 标签，混进来会污染 RQ3 的样本
    bugs = merged[(merged["kind"] == "issue") & merged["is_bug"]].copy()
    # 上游无论是 datetime64 还是字符串，这里统一强制解析，避免 dtype 差异让减法直接报错
    bugs["first_tag_date"] = pd.to_datetime(bugs["first_tag_date"], utc=True, errors="coerce")
    bugs["created_at"] = pd.to_datetime(bugs["created_at"], utc=True, errors="coerce")
    bugs["days_to_first_release"] = (
        (bugs["first_tag_date"] - bugs["created_at"]).dt.total_seconds() / 86400
    ).round(2)
    bugs["has_release"] = bugs["first_tag"].notna() & (bugs["first_tag"].astype(str).str.len() > 0)

    lifecycle_path = PROCESSED / "issue_lifecycle.csv"
    bugs.to_csv(lifecycle_path, index=False, encoding="utf-8-sig", lineterminator="\n")

    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "issues": int((issues["kind"] == "issue").sum()),
        "pull_requests": int((issues["kind"] == "pr").sum()),
        "created_range": [
            str(issues["created_at"].min()),
            str(issues["created_at"].max()),
        ],
        "bugs_total": int(len(bugs)),
        "bugs_with_release": int(bugs["has_release"].sum()),
        "bugs_with_label": int(bugs["is_bug_label"].sum()),
        "bugs_by_keyword_only": int((~bugs["is_bug_label"]).sum()),
        "label_coverage": round(float(issues.loc[issues["kind"] == "issue", "label_count"].gt(0).mean()), 4),
    }
    (PROCESSED / "dataset_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    if not args.quiet:
        print(f"issues.csv         {len(issues):>6} 行")
        print(f"issue_lifecycle.csv{len(bugs):>6} 行（缺陷 issue，含发布关联）")
        print(f"  issue {summary['issues']} / PR {summary['pull_requests']}")
        print(f"  缺陷 issue {summary['bugs_total']}，其中能连到发布版本 {summary['bugs_with_release']}")
        print(f"  标签覆盖率 {summary['label_coverage']:.1%}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
