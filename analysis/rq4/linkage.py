"""把 Flask Issue 的显式关闭证据关联到上游修复提交。"""

from __future__ import annotations

import argparse
import csv
import json
import re
import subprocess
from datetime import datetime, timezone
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlparse

from analysis.rq4.quality import rows_from, utc
from scripts.config import PROCESSED

SHA_RE = re.compile(r"^[0-9a-f]{40}$")
CLOSING_RE = re.compile(
    r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s+(?:https?://github\.com/pallets/flask/issues/|pallets/flask#|#)(\d+)\b",
    re.IGNORECASE,
)
COMMIT_CLOSING_RE = re.compile(
    r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s+#(\d+)\b", re.IGNORECASE
)
EVIDENCE_PRIORITY = {
    "timeline_closed_commit": 0,
    "merged_pr_closes_issue": 1,
    "commit_message_closes_issue": 2,
    "merged_pr_cross_reference": 3,
    "unmerged_pr_reference": 4,
    "external_pr_reference": 5,
    "external_commit_reference": 6,
    "cross_referenced_pr_missing_details": 7,
    "ordinary_reference": 4,
}


def collect_pr_details(work: Path, client) -> int:
    """只为被 Timeline 引用的 PR 补采最小关联字段，不保存正文或用户信息。"""
    referenced = {
        number
        for row in rows_from(work / "timeline.jsonl")
        for event in row.get("events", [])
        if (number := _pull_number(event)) is not None
    }
    output = work / "pull_requests.jsonl"
    existing = {}
    if output.exists():
        existing = {row["number"]: row for row in rows_from(output)}
    for number in sorted(referenced - existing.keys()):
        try:
            detail = client.get(f"/repos/pallets/flask/pulls/{number}")
        except Exception as exc:
            from scripts.github_client import GitHubError

            if not isinstance(exc, GitHubError) or "404 Not Found" not in str(exc):
                raise
            existing[number] = {
                "number": number,
                "available": False,
                "base_repo": "",
                "closes_issue_numbers": [],
                "url": f"https://github.com/pallets/flask/pull/{number}",
            }
            continue
        base_repo = ((detail.get("base") or {}).get("repo") or {}).get("full_name")
        existing[number] = {
            "number": number,
            "available": True,
            "state": detail.get("state"),
            "merged_at": detail.get("merged_at"),
            "merge_commit_sha": detail.get("merge_commit_sha"),
            "base_repo": base_repo,
            "closes_issue_numbers": sorted(_closes_issues(detail.get("body"))),
            "url": detail.get("html_url"),
            "collected_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
    output.write_text(
        "".join(json.dumps(existing[number], ensure_ascii=False) + "\n" for number in sorted(existing)),
        encoding="utf-8",
        newline="\n",
    )
    return len(referenced)


def _sha(value) -> str | None:
    return value.lower() if isinstance(value, str) and SHA_RE.fullmatch(value.lower()) else None


def _pull_number(event: dict) -> int | None:
    if event.get("event") != "cross-referenced" or not event.get("source_is_pr"):
        return None
    number = event.get("source_number")
    return number if type(number) is int and number > 0 else None


def _closes_issues(text: str | None) -> set[int]:
    if not text:
        return set()
    return {int(number) for number in CLOSING_RE.findall(text)}


def _commit_refs(text: str | None) -> tuple[set[int], set[int]]:
    if not text:
        return set(), set()
    closes = {int(number) for number in COMMIT_CLOSING_RE.findall(text)}
    references = {int(number) for number in re.findall(r"(?<![\w])#(\d+)\b", text)} - closes
    return closes, references


def _candidate_reason(row: dict) -> str:
    """Return a reason that matches the candidate's verification status."""
    if row.get("reason"):
        return row["reason"]
    status = row.get("candidate_status")
    if status == "invalid_or_missing_sha":
        return "候选未提供修复 SHA，无法验证。"
    if status == "invalid_sha_format":
        return "候选 SHA 格式无效，无法验证。"
    if status == "sha_absent_from_upstream_history":
        return "候选 SHA 格式有效，但不在 Flask 上游完整 Git 历史中。"
    if status == "verified_upstream_commit":
        return "上游提交 SHA 已验证。"
    return "候选证据未完成上游验证。"


def _best_unselected_candidate(options: list[dict]) -> dict:
    """Choose a deterministic explanation for an unselected candidate."""
    status_priority = {
        "pr_details_missing": 0,
        "pr_details_unavailable": 1,
        "pr_not_merged": 2,
        "pr_targets_external_repository": 3,
        "commit_from_external_repository": 4,
        "invalid_or_missing_sha": 5,
        "invalid_sha_format": 6,
        "sha_absent_from_upstream_history": 7,
        "verified_upstream_commit": 8,
    }
    return min(
        options,
        key=lambda row: (
            status_priority.get(row.get("candidate_status"), 99),
            EVIDENCE_PRIORITY.get(row.get("evidence_type"), 99),
            row.get("evidence_time") or "",
            row.get("fix_sha") or "",
            row.get("pr_number") or 0,
        ),
    )


def collect_candidates(
    issues: dict[int, dict],
    timelines: dict[int, list[dict]],
    commits: list[dict],
    pull_requests: dict[int, dict],
    *,
    git_dir: Path,
) -> list[dict]:
    """保留全部候选，并验证 SHA 确实存在于上游 Git 历史。"""
    issue_numbers = {number for number, row in issues.items() if "pull_request" not in row}
    commit_by_sha = {sha: row for row in commits if (sha := _sha(row.get("sha")))}
    candidates: dict[tuple[int, str, str, int | str], dict] = {}
    existence: dict[str, bool] = {}

    def offer(number: int, sha_value, evidence: str, **detail) -> None:
        sha = _sha(sha_value)
        if number not in issue_numbers:
            return
        valid_format = bool(sha)
        exists = bool(valid_format and sha in commit_by_sha)
        if exists and sha not in existence:
            existence[sha] = subprocess.run(
                ["git", "cat-file", "-e", f"{sha}^{{commit}}"],
                cwd=git_dir,
                capture_output=True,
                check=False,
            ).returncode == 0
        exists = exists and existence[sha]
        key = (number, sha or str(sha_value or ""), evidence, detail.get("pr_number", ""))
        commit = commit_by_sha.get(sha, {}) if sha else {}
        status = detail.get("candidate_status") or (
            "verified_upstream_commit" if exists else (
                "invalid_or_missing_sha" if not sha_value else
                "invalid_sha_format" if not valid_format else
                "sha_absent_from_upstream_history"
            )
        )
        supplied_reason = detail.get("reason", "")
        if status != "verified_upstream_commit" and evidence == "timeline_closed_commit":
            supplied_reason = ""
        candidates.setdefault(key, {
            "issue_number": number,
            "fix_sha": sha or str(sha_value or ""),
            "fix_time": commit.get("committed_at", ""),
            "pr_number": detail.get("pr_number", ""),
            "evidence_type": evidence,
            "confidence": "none" if not exists else (
                "high" if evidence in EVIDENCE_PRIORITY and EVIDENCE_PRIORITY[evidence] < 3 else "low"
            ),
            "candidate_status": status,
            "evidence_time": detail.get("evidence_time", ""),
            "reason": supplied_reason or _candidate_reason({"candidate_status": status}),
        })

    for number, events in timelines.items():
        for event in events:
            if event.get("event") == "closed":
                commit_url = event.get("commit_url") or ""
                parsed_url = urlparse(commit_url)
                repo_path = parsed_url.path.strip("/").split("/")
                external = bool(commit_url) and (
                    parsed_url.netloc != "api.github.com"
                    or len(repo_path) < 5
                    or repo_path[:4] != ["repos", "pallets", "flask", "commits"]
                )
                if external:
                    offer(
                        number, event.get("commit_id"), "external_commit_reference",
                        candidate_status="commit_from_external_repository",
                        evidence_time=event.get("created_at"),
                        reason="Timeline closed 事件的 commit_url 指向 pallets/flask 以外的仓库。",
                    )
                else:
                    offer(
                        number, event.get("commit_id"), "timeline_closed_commit",
                        evidence_time=event.get("created_at"),
                        reason="GitHub Timeline closed 事件提供 commit_id，且完整 SHA 存在于 Flask 上游历史。",
                    )
            pr_number = _pull_number(event)
            if pr_number is None:
                continue
            pr = pull_requests.get(pr_number)
            if not pr:
                offer(
                    number, None, "cross_referenced_pr_missing_details",
                    candidate_status="pr_details_missing",
                    pr_number=pr_number, evidence_time=event.get("created_at"),
                    reason=f"Timeline 引用了 PR #{pr_number}，但本地没有该 PR 详情。",
                )
                continue
            if pr.get("available") is False:
                offer(
                    number, None, "cross_referenced_pr_missing_details",
                    candidate_status="pr_details_unavailable",
                    pr_number=pr_number, evidence_time=event.get("created_at"),
                    reason=f"GitHub 没有提供 PR #{pr_number} 的详情，无法验证合并状态。",
                )
                continue
            merged = bool(pr.get("merged_at") and pr.get("state") == "closed")
            if pr.get("base_repo") != "pallets/flask":
                offer(
                    number, pr.get("merge_commit_sha"), "external_pr_reference", pr_number=pr_number,
                    candidate_status="pr_targets_external_repository",
                    evidence_time=event.get("created_at"),
                    reason=f"PR #{pr_number} 的目标仓库不是 pallets/flask，不能当作本仓库修复。",
                )
                continue
            if not merged:
                offer(
                    number, pr.get("merge_commit_sha"), "unmerged_pr_reference",
                    candidate_status="pr_not_merged",
                    pr_number=pr_number, evidence_time=event.get("created_at"),
                    reason=f"同仓库 PR #{pr_number} 未合并，不能作为已进入上游历史的修复。",
                )
                continue
            pr_closes = set(pr.get("closes_issue_numbers") or [])
            explicit_close = number in pr_closes
            evidence = "merged_pr_closes_issue" if explicit_close else "merged_pr_cross_reference"
            offer(
                number, pr.get("merge_commit_sha"), evidence,
                pr_number=pr_number, evidence_time=pr.get("merged_at"),
                reason=(
                    f"同仓库 PR #{pr_number} 已合并，PR 正文明确关闭此 Issue，merge_commit_sha 存在于上游历史。"
                    if explicit_close else
                    f"同仓库 PR #{pr_number} 已合并并交叉引用此 Issue，但未找到明确关闭语句。"
                ),
            )

    for commit in commits:
        sha = _sha(commit.get("sha"))
        if not sha:
            continue
        # 完整提交信息包含 subject；旧快照没有 message 列时退回 subject。
        message = commit.get("message")
        if message is None:
            message = commit.get("subject")
        closes, references = _commit_refs(message)
        for number in closes:
            offer(number, sha, "commit_message_closes_issue", reason="上游提交信息包含明确的 Fixes/Closes/Resolves #N 语句。")
        for number in references:
            offer(number, sha, "ordinary_reference", reason="上游提交信息仅普通引用 Issue 编号。")
    return sorted(candidates.values(), key=lambda row: (
        row["issue_number"], EVIDENCE_PRIORITY[row["evidence_type"]],
        row["evidence_time"] or "", row["fix_sha"], row["pr_number"] or 0,
    ))


def select_links(
    issues: dict[int, dict], candidates: list[dict], *, sample_scope: str,
    timelines: dict[int, list[dict]] | None = None,
) -> list[dict]:
    """仅在恰有一个不同的高可信 SHA 时选择，多个修复提交保留歧义状态。"""
    by_issue: dict[int, list[dict]] = defaultdict(list)
    for row in candidates:
        by_issue[row["issue_number"]].append(row)
    rows = []
    for number, issue in sorted(issues.items()):
        if "pull_request" in issue:
            continue
        options = by_issue[number]
        high = [row for row in options if row["confidence"] == "high"]
        high_shas = sorted({row["fix_sha"] for row in high})
        selected = None
        events = (timelines or {}).get(number, [])
        reopened_at = max((utc(event.get("created_at")) for event in events if event.get("event") == "reopened" and utc(event.get("created_at"))), default=None)
        closed_at = max((utc(event.get("created_at")) for event in events if event.get("event") == "closed" and utc(event.get("created_at"))), default=None)
        if reopened_at and issue.get("state") == "closed":
            high = [
                row for row in high
                if (utc(row.get("evidence_time")) or utc(row.get("fix_time")))
                and (utc(row.get("evidence_time")) or utc(row.get("fix_time"))) > reopened_at
            ]
            high_shas = sorted({row["fix_sha"] for row in high})
        if issue.get("state") == "open" and reopened_at and (closed_at is None or reopened_at > closed_at):
            status = "reopened"
            reason = "Issue 在最近一次关闭事件之后被重新打开，保留旧候选但不作为最终修复关联。"
        elif issue.get("state") == "closed" and reopened_at and not high:
            status = "reopened"
            reason = "Issue 在旧修复候选后被重新打开，当前快照虽为 closed 但未找到重新关闭后的修复提交。"
        elif issue.get("state") == "open" and high:
            status = "issue_open"
            reason = "Issue 当前仍为 open，已有关闭候选不能作为最终关闭修复关联。"
        elif len(high_shas) == 1:
            selected = min(
                (row for row in high if row["fix_sha"] == high_shas[0]),
                key=lambda row: (EVIDENCE_PRIORITY[row["evidence_type"]], row["evidence_time"] or "", row["pr_number"] or 0),
            )
            status = "linked"
            reason = selected["reason"]
        elif len(high_shas) > 1:
            status = "ambiguous"
            reason = f"存在 {len(high_shas)} 个不同的高可信修复 SHA，保留候选并暂不选择。"
        elif options:
            missing = any(row["candidate_status"] != "verified_upstream_commit" for row in options)
            status = "missing_data" if missing else "unverified_candidate"
            reason = _candidate_reason(_best_unselected_candidate(options)) if missing else "只有普通引用证据，不能据此认定修复提交。"
        else:
            status = "unlinked"
            reason = "没有找到可验证的关闭提交、明确关闭 Issue 的已合并 PR 或关闭型提交信息。"
        rows.append({
            "issue_number": number,
            "sample_scope": sample_scope,
            "fix_sha": selected["fix_sha"] if selected else "",
            "fix_time": selected["fix_time"] if selected else "",
            "pr_number": selected["pr_number"] if selected else "",
            "evidence_type": selected["evidence_type"] if selected else "",
            "confidence": selected["confidence"] if selected else "none",
            "linkage_status": status,
            "candidate_count": len(options),
            "high_confidence_sha_count": len(high_shas),
            "reason": reason,
        })
    return rows


def summarize_links(candidates: list[dict], links: list[dict]) -> dict:
    total = len(links)
    linked = sum(row["linkage_status"] == "linked" for row in links)
    return {
        "population": total,
        "denominator": "全部输入的非 PR Issue；探索性样本包含所有 Issue，正式缺陷列表接入后按其数量重算。",
        "linked": linked,
        "linkage_rate": linked / total if total else None,
        "high_confidence_links": linked,
        "multiple_candidate_issues": sum(row["candidate_count"] > 1 for row in links),
        "unlinked_issues": sum(row["linkage_status"] == "unlinked" for row in links),
        "ambiguous_issues": sum(row["linkage_status"] == "ambiguous" for row in links),
        "unverified_candidate_issues": sum(row["linkage_status"] == "unverified_candidate" for row in links),
        "missing_evidence_issues": sum(row["linkage_status"] == "unlinked" for row in links),
        "issues_with_incomplete_candidate_data": sum(
            any(candidate["issue_number"] == row["issue_number"] and candidate["candidate_status"] != "verified_upstream_commit" for candidate in candidates)
            for row in links
        ),
        "missing_data_issues": sum(row["linkage_status"] == "missing_data" for row in links),
        "candidate_rows": len(candidates),
        "issues_with_candidate": sum(row["candidate_count"] > 0 for row in links),
        "fix_sha_not_verified": sum(row["candidate_status"] != "verified_upstream_commit" for row in candidates),
        "evidence_types": dict(sorted(Counter(row["evidence_type"] for row in candidates).items())),
        "candidate_statuses": dict(sorted(Counter(row["candidate_status"] for row in candidates).items())),
        "linkage_statuses": dict(sorted(Counter(row["linkage_status"] for row in links).items())),
        "reopened_issues": sum(row["linkage_status"] == "reopened" for row in links),
        "sample_scope": links[0]["sample_scope"] if links else "exploratory_all_issues",
    }


def _read_inputs(work: Path):
    issues = {row["number"]: row for row in rows_from(work / "issues.jsonl")}
    timelines = {row["issue"]: row.get("events", []) for row in rows_from(work / "timeline.jsonl")}
    commits = list(rows_from(work / "git_commits.csv"))
    prs_path = work / "pull_requests.jsonl"
    prs = {row["number"]: row for row in rows_from(prs_path)} if prs_path.exists() else {}
    return issues, timelines, commits, prs


def _write_csv(path: Path, rows: list[dict], columns: list[str]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-dir", type=Path, required=True)
    parser.add_argument("--defects-file", type=Path, help="可选正式缺陷编号 JSON 数组，尚未提供时分析全部 Issue")
    parser.add_argument("--fetch-pr-details", action="store_true", help="按需读取已交叉引用 PR 的合并状态及关闭语句")
    parser.add_argument("--output-dir", type=Path, default=PROCESSED / "rq4")
    args = parser.parse_args()
    work = args.work_dir.resolve()
    if args.fetch_pr_details:
        from scripts.github_client import GitHubClient

        client = GitHubClient(cache_dir=work / "cache" / "pr-details")
        try:
            count = collect_pr_details(work, client)
            print(f"已补齐 {count} 个被引用 PR 的详情")
            client.report_usage()
        finally:
            client.session.close()
    issues, timelines, commits, prs = _read_inputs(work)
    missing_message = sum(not row.get("message") for row in commits)
    if missing_message:
        raise ValueError(
            f"git_commits.csv 有 {missing_message}/{len(commits)} 条缺少完整 message；"
            "旧的主题级快照不能继续生成正文关联结果，请用当前采集流程重采"
        )
    scope = "formal_p2_defects" if args.defects_file else "exploratory_all_issues"
    if args.defects_file:
        numbers = set(json.loads(args.defects_file.read_text(encoding="utf-8")))
        issues = {number: row for number, row in issues.items() if number in numbers}
    candidates = collect_candidates(issues, timelines, commits, prs, git_dir=work / "upstream")
    links = select_links(issues, candidates, sample_scope=scope, timelines=timelines)
    output = args.output_dir
    output.mkdir(parents=True, exist_ok=True)
    _write_csv(output / "issue_fix_candidates.csv", candidates, list(candidates[0]) if candidates else [
        "issue_number", "fix_sha", "fix_time", "pr_number", "evidence_type", "confidence", "candidate_status", "evidence_time", "reason",
    ])
    _write_csv(output / "issue_fix_links.csv", links, list(links[0]) if links else [
        "issue_number", "sample_scope", "fix_sha", "fix_time", "pr_number", "evidence_type", "confidence", "linkage_status", "candidate_count", "high_confidence_sha_count", "reason",
    ])
    report = summarize_links(candidates, links)
    referenced_prs = {
        number
        for events in timelines.values()
        for event in events
        if (number := _pull_number(event)) is not None
    }
    issue_snapshot = json.loads((work / "issues_snapshot.json").read_text(encoding="utf-8"))
    git_meta = json.loads((work / "git_meta.json").read_text(encoding="utf-8"))
    report.update({
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source_snapshot": {
            "upstream": "pallets/flask",
            "issues_completed_at": issue_snapshot.get("completed_at"),
            "upstream_head_sha": git_meta.get("head_sha"),
            "referenced_pull_requests": len(referenced_prs),
            "pull_request_details_available": len(referenced_prs & prs.keys()),
            "pull_request_details_missing": len(referenced_prs - prs.keys()),
        },
    })
    report_path = output / "linkage_summary.json"
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
