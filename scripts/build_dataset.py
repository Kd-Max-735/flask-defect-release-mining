"""归一化原始 issue JSONL，生成共享分析主表。

  data/processed/issues.csv          全部 issue + PR 的结构化字段（RQ1–RQ4 共享）
  data/processed/dataset_summary.json 规模摘要

RQ4 的修复关联/发布映射/生命周期由 ``analysis.rq4`` 独立生成，不再由本脚本
合并旧的 ``issue_fix_release.csv`` 或输出 ``issue_lifecycle.csv``。

缺陷判定采用"标签优先、关键词兜底"的两段式：
  - is_bug_label   ：labels 命中 BUG_LABELS；
  - is_bug_keyword ：标题命中缺陷词表（只用标题，正文噪声太大）；
  - is_bug         ：有标签用标签，无标签退化为关键词 —— 这个选择必须写进报告。
规则与仓库标签/标题关键词的一致性诊断由 ``scripts.evaluate_defect_rule`` 生成。
"""

from __future__ import annotations

import argparse
import json
import re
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
# 关键词按英文词边界匹配，避免把 debug / debugger 里的 bug 当作缺陷。
# 词尾只接受常见屈折和 bugfix，保留原有词表的语义。
BUG_KEYWORD_PATTERNS = (
    # 普通词按词边界；同时保留 TypeError、HTTPException 等驼峰类名、
    # 大写配置名及 errorhandler / *_exception 等明确属于错误处理的标识符。
    re.compile(
        r"\berrors?\b|Errors?\b|ERRORS?\b|"
        r"(?i:\b(?:error|errors)(?:handler|handlers|handling)\b)|"
        r"(?<![A-Za-z])(?:error|errors)_\w+|\b\w+_errors?\b"
    ),
    re.compile(r"\bcrash(?:es|ed|ing)?\b", re.IGNORECASE),
    re.compile(
        r"\bexceptions?\b|Exceptions?\b|EXCEPTIONS?\b|\b\w+_exceptions?\b"
    ),
    re.compile(r"\btracebacks?\b", re.IGNORECASE),
    re.compile(r"\bfail(?:s|ed|ing|ure|ures)?\b", re.IGNORECASE),
    re.compile(r"\bbroken\b", re.IGNORECASE),
    re.compile(r"\bwrong(?:ly)?\b", re.IGNORECASE),
    re.compile(r"\bbug(?:s|gy|fix(?:es|ing)?)?\b", re.IGNORECASE),
    re.compile(r"\bregressions?\b", re.IGNORECASE),
    re.compile(r"\bdoesn't work\b", re.IGNORECASE),
    re.compile(r"\bdoes not work\b", re.IGNORECASE),
    re.compile(r"\bnot working\b", re.IGNORECASE),
    re.compile(r"报错", re.IGNORECASE),
    re.compile(r"错误", re.IGNORECASE),
)
CORE_ASSOCIATIONS = {"OWNER", "MEMBER", "COLLABORATOR"}


def has_bug_keyword(title: str) -> bool:
    """判断标题是否命中缺陷关键词；英文按词边界匹配。"""

    return any(pattern.search(title) for pattern in BUG_KEYWORD_PATTERNS)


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
            bug_keyword = has_bug_keyword(title)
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

    bug_issues = issues[(issues["kind"] == "issue") & issues["is_bug"]]

    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "issues": int((issues["kind"] == "issue").sum()),
        "pull_requests": int((issues["kind"] == "pr").sum()),
        "created_range": [
            str(issues["created_at"].min()),
            str(issues["created_at"].max()),
        ],
        "bugs_total": int(len(bug_issues)),
        "bugs_with_label": int(bug_issues["is_bug_label"].sum()),
        "bugs_by_keyword_only": int((~bug_issues["is_bug_label"]).sum()),
        "label_coverage": round(float(issues.loc[issues["kind"] == "issue", "label_count"].gt(0).mean()), 4),
    }
    (PROCESSED / "dataset_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    if not args.quiet:
        print(f"issues.csv         {len(issues):>6} 行")
        print(f"  issue {summary['issues']} / PR {summary['pull_requests']}")
        print(f"  规则缺陷 issue {summary['bugs_total']}（规则口径，非人工验证真值）")
        print(f"  标签覆盖率 {summary['label_coverage']:.1%}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
