"""采集每条 issue 的 timeline，抽取"关闭事件里的提交"与"交叉引用"。

这是 issue → 修复提交 关联的第一优先数据源：
- `ClosedEvent.commit_id`：直接给出关闭该 issue 的提交（比 grep 提交信息可靠）；
- `CrossReferencedEvent`：给出引用该 issue 的 PR 编号，可再取其 `merge_commit_sha`。

断点续采：每采完一条立即追加写盘，重跑时按已完成的 issue 号跳过。
产物：data/raw/timeline.jsonl，每行 {"issue": N, "events": [...]}
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.config import RAW, SLUG, bootstrap
from scripts.github_client import GitHubClient, GitHubError
from scripts.manifest import update_manifest

KEEP_EVENTS = {"closed", "reopened", "cross-referenced", "referenced", "committed"}


def condense(event: dict) -> dict:
    """只保留关联分析用得上的字段，压缩 JSONL 体积。"""
    source = ((event.get("source") or {}).get("issue")) or {}
    return {
        "event": event.get("event"),
        "created_at": event.get("created_at"),
        "actor": (event.get("actor") or {}).get("login"),
        "commit_id": event.get("commit_id"),
        "source_number": source.get("number"),
        "source_is_pr": bool(source.get("pull_request")),
    }


def load_target_numbers(path: Path, include_prs: bool) -> list[int]:
    numbers: list[int] = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            item = json.loads(line)
            if "pull_request" in item and not include_prs:
                continue
            numbers.append(item["number"])
    return numbers


def load_done(path: Path) -> set[int]:
    done: set[int] = set()
    if not path.exists():
        return done
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                done.add(json.loads(line)["issue"])
            except (json.JSONDecodeError, KeyError):
                continue
    return done


def main() -> int:
    parser = argparse.ArgumentParser(description="采集 issue timeline")
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--include-prs", action="store_true", help="同时采集 PR 的 timeline")
    parser.add_argument("--limit", type=int, default=0, help="只采前 N 条（调试用）")
    args = parser.parse_args()

    bootstrap()
    issues_path = RAW / "issues.jsonl"
    if not issues_path.exists():
        raise SystemExit("缺少 data/raw/issues.jsonl，请先运行：python -m scripts.collect_issues")

    numbers = load_target_numbers(issues_path, args.include_prs)
    out = RAW / "timeline.jsonl"
    done = load_done(out)
    if args.refresh:
        out.unlink(missing_ok=True)
        done = set()
    todo = [n for n in numbers if n not in done]
    if args.limit:
        todo = todo[: args.limit]

    print(f"目标 {len(numbers)} 条，已完成 {len(done)} 条，本次待采 {len(todo)} 条")
    if not todo:
        print("无需采集。")
        return 0

    client = GitHubClient(refresh=args.refresh)
    started = time.time()
    failed = 0

    with out.open("a", encoding="utf-8", newline="\n") as fh:
        for i, number in enumerate(todo, 1):
            events: list[dict] = []
            try:
                for event in client.paginate(
                    f"/repos/{SLUG}/issues/{number}/timeline", quiet=True
                ):
                    if event.get("event") in KEEP_EVENTS:
                        events.append(condense(event))
            except GitHubError as exc:
                failed += 1
                print(f"  [跳过] #{number}: {exc}", flush=True)
                continue
            fh.write(json.dumps({"issue": number, "events": events}, ensure_ascii=False) + "\n")
            fh.flush()

            if i % 50 == 0 or i == len(todo):
                elapsed = time.time() - started
                eta = elapsed / i * (len(todo) - i) / 60
                print(f"  {i}/{len(todo)}  已用 {elapsed / 60:.1f} 分钟，预计剩余 {eta:.0f} 分钟",
                      flush=True)

    client.report_usage()
    print(f"\n完成：写入 {len(todo) - failed} 条，失败 {failed} 条 -> {out}")
    update_manifest(
        "timeline",
        {
            "file": out.name,
            "requested": len(todo),
            "failed": failed,
            "collected_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        },
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
