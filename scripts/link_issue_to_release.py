"""把 issue 的修复提交映射到"首个包含它的正式发布版本"。

这是全项目的方法论支点：只有把 Git 提交图和 GitHub Issue 接起来，
才能把"缺陷"和"发布"放进同一条时间轴。

三种关联来源，按可靠性排序：
  1. timeline_closed      ClosedEvent.commit_id —— 最可靠，issue 被哪个提交关闭
  2. cross_referenced_pr  issue 被某个 PR 引用，取该 PR 的 merge_commit_sha
  3. commit_message       兜底：从提交信息里解析 "fixes/closes/resolves #123"

实现要点：逐个提交跑 `git tag --contains` 会做 N×M 次历史遍历，很慢。
这里改成对每个发布 tag 跑一次 `git rev-list <tag>` 得到可达提交集，
再建"提交 → 包含它的 tag"反查表，几十秒即可完成。

关联率本身就是重要发现，完整写进 data/processed/link_report.json。
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import subprocess
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.config import CLONE_DIR, PROCESSED, RAW, RELEASE_TAG_RE, bootstrap
from scripts.manifest import update_manifest

RELEASE_RE = re.compile(RELEASE_TAG_RE)
#: "fixes #123" / "closes #123" / "resolved #12" 等提交信息引用
ISSUE_REF_RE = re.compile(
    r"\b(?:fix(?:e[sd])?|close[sd]?|resolve[sd]?)\b[^\n#]{0,20}#(\d+)", re.IGNORECASE
)
SOURCE_PRIORITY = {"timeline_closed": 0, "cross_referenced_pr": 1, "commit_message": 2}


def git(*args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(CLONE_DIR),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} 失败：{proc.stderr.strip()[:300]}")
    return proc.stdout


def version_key(tag: str) -> tuple[int, int, int]:
    parts = [int(p) for p in tag.split(".") if p.isdigit()]
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:3])  # type: ignore[return-value]


# --------------------------------------------------------------------- 数据读取
def load_release_tags() -> list[dict]:
    path = RAW / "git_tags.csv"
    if not path.exists():
        raise SystemExit("缺少 data/raw/git_tags.csv，请先运行：python -m scripts.collect_git")
    rows = []
    with path.open(encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            if RELEASE_RE.match(row["tag"]):
                rows.append(row)
    rows.sort(key=lambda r: version_key(r["tag"]))
    return rows


def load_issues() -> dict[int, dict]:
    path = RAW / "issues.jsonl"
    if not path.exists():
        raise SystemExit("缺少 data/raw/issues.jsonl，请先运行：python -m scripts.collect_issues")
    by_number: dict[int, dict] = {}
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            item = json.loads(line)
            by_number[item["number"]] = item
    return by_number


def load_timeline() -> dict[int, list[dict]]:
    path = RAW / "timeline.jsonl"
    if not path.exists():
        raise SystemExit("缺少 data/raw/timeline.jsonl，请先运行：python -m scripts.collect_timeline")
    out: dict[int, list[dict]] = defaultdict(list)
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            record = json.loads(line)
            out[record["issue"]].extend(record.get("events") or [])
    return out


def load_commits() -> list[dict]:
    path = RAW / "git_commits.csv"
    if not path.exists():
        raise SystemExit("缺少 data/raw/git_commits.csv，请先运行：python -m scripts.collect_git")
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


# --------------------------------------------------------------------- 核心逻辑
def build_containment(tags: list[dict]) -> dict[str, list[str]]:
    """提交 SHA -> 包含它的发布 tag 列表（按版本号升序）。"""
    commit_tags: dict[str, list[str]] = defaultdict(list)
    for row in tags:
        tag = row["tag"]
        shas = git("rev-list", tag).split()
        for sha in shas:
            commit_tags[sha].append(tag)
    return commit_tags


def collect_fix_candidates(
    issues: dict[int, dict], timeline: dict[int, list[dict]], commits: list[dict]
) -> dict[int, dict]:
    """issue 号 -> {sha, source}，同一 issue 保留优先级最高的来源。"""
    candidates: dict[int, dict] = {}

    def offer(issue_number: int, sha: str | None, source: str) -> None:
        if not sha or issue_number not in issues:
            return
        current = candidates.get(issue_number)
        if current and SOURCE_PRIORITY[current["source"]] <= SOURCE_PRIORITY[source]:
            return
        candidates[issue_number] = {"sha": sha, "source": source}

    # 来源 1 & 2：timeline
    for issue_number, events in timeline.items():
        for event in events:
            if event.get("event") == "closed" and event.get("commit_id"):
                offer(issue_number, event["commit_id"], "timeline_closed")
        for event in events:
            if event.get("event") != "cross-referenced":
                continue
            if not event.get("source_is_pr"):
                continue
            pr = issues.get(int(event["source_number"] or 0))
            if not pr:
                continue
            merged_sha = (pr.get("pull_request") or {}).get("merge_commit_sha")
            if merged_sha:
                offer(issue_number, merged_sha, "cross_referenced_pr")

    # 来源 3：提交信息兜底
    for commit in commits:
        for match in ISSUE_REF_RE.finditer(commit["subject"]):
            offer(int(match.group(1)), commit["sha"], "commit_message")

    return candidates


def main() -> int:
    parser = argparse.ArgumentParser(description="关联 issue -> 修复提交 -> 首个发布版本")
    parser.add_argument("--no-contains", action="store_true", help="跳过 rev-list 可达性计算（调试）")
    args = parser.parse_args()

    bootstrap()
    issues = load_issues()
    timeline = load_timeline()
    commits = load_commits()
    tags = load_release_tags()
    print(f"正式发布 tag {len(tags)} 个，issue/PR {len(issues)} 条，timeline {len(timeline)} 条")

    candidates = collect_fix_candidates(issues, timeline, commits)
    print(f"已找到修复提交候选的 issue：{len(candidates)} 条")

    # 版本号升序排列，便于取"首个包含"；另按发布时间排序取"最早发布"口径
    tags_by_date = sorted(tags, key=lambda r: r["creator_date"])
    date_order = {row["tag"]: i for i, row in enumerate(tags_by_date)}

    commit_tags: dict[str, list[str]] = {}
    if not args.no_contains:
        print("计算 tag 可达提交集（每个 tag 一次 rev-list）……")
        commit_tags = build_containment(tags)

    rows: list[dict] = []
    linked_with_tag = 0
    for issue_number, info in sorted(candidates.items()):
        sha = info["sha"]
        containing = commit_tags.get(sha, [])
        first_version = containing[0] if containing else ""
        first_by_date = (
            min(containing, key=lambda t: date_order[t]) if containing else ""
        )
        release_date = ""
        if first_version:
            release_date = next(r["creator_date"] for r in tags if r["tag"] == first_version)
            linked_with_tag += 1

        issue = issues[issue_number]
        rows.append(
            {
                "number": issue_number,
                "link_source": info["source"],
                "commit_sha": sha,
                "first_tag": first_version,
                "first_tag_date": release_date,
                "first_tag_by_date": first_by_date,
                "created_at": issue.get("created_at", ""),
                "closed_at": issue.get("closed_at", ""),
                "author_association": issue.get("author_association", ""),
            }
        )

    out = PROCESSED / "issue_fix_release.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()) if rows else ["number"])
        writer.writeheader()
        writer.writerows(rows)

    # 关联率：本身就是要写进报告的发现，按来源和年份拆开
    total_issues = sum(1 for i in issues.values() if "pull_request" not in i)
    by_source: dict[str, int] = defaultdict(int)
    for info in candidates.values():
        by_source[info["source"]] += 1
    by_year: dict[str, dict[str, int]] = defaultdict(lambda: {"candidates": 0})
    for issue_number in candidates:
        year = (issues[issue_number].get("created_at") or "")[:4]
        by_year[year]["candidates"] += 1
    for issue_number, issue in issues.items():
        if "pull_request" in issue:
            continue
        year = (issue.get("created_at") or "")[:4]
        by_year[year].setdefault("issues", 0)
        by_year[year]["issues"] += 1

    no_release = len(candidates) - linked_with_tag
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "total_issues": total_issues,
        "total_pull_requests": len(issues) - total_issues,
        "release_tags": len(tags),
        "issues_with_fix_commit": len(candidates),
        "issues_with_fix_commit_rate": round(len(candidates) / total_issues, 4) if total_issues else 0,
        "issues_mapped_to_release": linked_with_tag,
        "issues_mapped_to_release_rate": round(linked_with_tag / total_issues, 4) if total_issues else 0,
        "fix_commits_not_in_any_release": no_release,
        "by_source": dict(by_source),
        "by_year": {k: v for k, v in sorted(by_year.items()) if k},
        "notes": [
            "关联率偏低时，RQ3 的样本会偏向'被开发者顺手关掉的 issue'，需在效度威胁中讨论。",
            "fix_commits_not_in_any_release 通常是最后一个发布之后合入的提交。",
            "first_tag 取版本号升序的首个包含版本；first_tag_by_date 取发布最早的那个，二者可能不同（维护分支打补丁）。",
        ],
    }
    (PROCESSED / "link_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    print(f"\n关联结果 -> {out}")
    print(f"  issue 总数            {total_issues}")
    print(f"  能连到修复提交        {len(candidates)}  ({report['issues_with_fix_commit_rate']:.1%})")
    print(f"  能连到正式发布版本    {linked_with_tag}  ({report['issues_mapped_to_release_rate']:.1%})")
    print(f"  按来源：{dict(by_source)}")
    update_manifest("link", {k: report[k] for k in ("total_issues", "issues_with_fix_commit",
                                                    "issues_mapped_to_release", "by_source")})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
