"""采集独立的 RQ4 上游快照并输出质量检查。"""

from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from threading import Event
from urllib.parse import parse_qsl, urlsplit

import requests

from analysis.rq4.quality import read_issues, summarize, utc
from scripts import collect_git
from scripts.collect_timeline import KEEP_EVENTS, condense
from scripts.config import DATA, RELEASE_TAG_RE, REQUEST_INTERVAL, setup_console
from scripts.github_client import API_ROOT, GitHubClient, GitHubError

SLUG = "pallets/flask"
UPSTREAM = f"https://github.com/{SLUG}.git"


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", dir=path.parent, encoding="utf-8", newline="\n", delete=False
    ) as handle:
        temp = Path(handle.name)
        try:
            handle.write(text)
        except BaseException:
            handle.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def write_json(path: Path, value: dict) -> None:
    write_text(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def write_jsonl(path: Path, rows) -> None:
    write_text(path, "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))


class RateLimited(GitHubError):
    """本轮 API 配额用完，保留检查点。"""


class CollectionClient(GitHubClient):
    """复用公共客户端，并在本轮配额耗尽时返回可恢复的错误。"""

    def __init__(self, cache_dir: Path) -> None:
        token = os.environ.get("GITHUB_TOKEN")
        interval = max(0.5, REQUEST_INTERVAL)
        if token:
            super().__init__(cache_dir=cache_dir, interval=interval)
        else:
            # 公共数据允许匿名访问，仍使用公共客户端的缓存、分页和重试。
            self.cache_dir = cache_dir
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            self.refresh = False
            self.interval = interval
            self.session = requests.Session()
            self.session.headers.update({
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "flask-defect-release-mining-rq4",
            })
            self.requests_made = self.cache_hits = 0
        self.primary_reset = 0
        self.next_page = None
        self.session.hooks["response"].append(self.capture_next_page)

    def capture_next_page(self, response, **kwargs):
        if response.ok:
            self.next_page = response.links.get("next", {}).get("url")

    def _adapt_to_rate_limit(self, resp: requests.Response) -> None:
        if resp.headers.get("X-RateLimit-Remaining") == "0":
            self.primary_reset = int(resp.headers.get("X-RateLimit-Reset") or time.time() + 60)

    def _sleep_until_reset(self, resp: requests.Response) -> None:
        retry_after = resp.headers.get("Retry-After")
        if retry_after and retry_after.isdigit():
            self.primary_reset = max(self.primary_reset, int(time.time()) + int(retry_after))
        resume_at = datetime.fromtimestamp(
            self.primary_reset or time.time() + 60, timezone.utc
        ).isoformat(timespec="seconds")
        raise RateLimited(f"GitHub API 限流，已保留检查点。可在 {resume_at} 后重跑。")

    def get(self, path: str, params: dict | None = None):
        cache_file = self._cache_file(f"{API_ROOT}{path}", params)
        link_file = cache_file.with_suffix(".link.json")
        if cache_file.exists() and link_file.exists():
            try:
                payload = json.loads(cache_file.read_text(encoding="utf-8"))
                self.next_page = json.loads(link_file.read_text(encoding="utf-8"))["next"]
            except (json.JSONDecodeError, UnicodeDecodeError):
                pass
            else:
                self.cache_hits += 1
                return self.require_list(path, payload)
        if time.time() < self.primary_reset:
            self._sleep_until_reset(requests.Response())
        # 页面和 next 链接都写好才算检查点。中断时最多重取这一页。
        link_file.unlink(missing_ok=True)
        cache_file.unlink(missing_ok=True)
        self.next_page = None
        payload = self.require_list(path, super().get(path, params))
        write_json(link_file, {"next": self.next_page})
        return payload

    def paginate(self, path: str, params: dict | None = None, *, quiet: bool = True):
        # 大型 /issues 列表只支持用 Link 头里的游标继续翻页。
        query = {"per_page": 100, **(params or {})}
        page = 1
        seen = set()
        while True:
            rows = self.get(path, query)
            if not quiet:
                print(f"  第 {page} 页：{len(rows)} 条", flush=True)
            yield from rows
            link = self.next_page
            if not link:
                return
            target = urlsplit(link)
            if target.scheme != "https" or target.netloc != "api.github.com" or link in seen:
                raise GitHubError("GitHub 返回了无效或重复的分页链接")
            seen.add(link)
            path = target.path
            query = dict(parse_qsl(target.query, keep_blank_values=True))
            page += 1

    @staticmethod
    def require_list(path: str, payload):
        if not isinstance(payload, list) or any(not isinstance(row, dict) for row in payload):
            raise GitHubError(f"{path} 返回了无效的列表")
        return payload


def collect_issues(work: Path) -> None:
    state_path = work / "issues_snapshot.json"
    state = (
        json.loads(state_path.read_text(encoding="utf-8"))
        if state_path.exists()
        else {"started_at": now()}
    )
    if state.get("completed_at") and (work / "issues.jsonl").is_file():
        print("复用已完成的 Issue/PR 快照")
        return
    write_json(state_path, state)
    client = CollectionClient(work / "cache" / "issues-cursor")
    rows = []
    try:
        for row in client.paginate(
            f"/repos/{SLUG}/issues",
            {"state": "all", "sort": "created", "direction": "asc"},
            quiet=False,
        ):
            created = utc(row.get("created_at"))
            if created is not None and created > utc(state["started_at"]):
                break
            rows.append(row)
    finally:
        # 重跑从磁盘读已取得的页，再接着请求，避免跨次扫描重复追加。
        write_jsonl(work / "issues.jsonl", rows)
    write_json(state_path, {**state, "completed_at": now(), "rows": len(rows)})
    client.report_usage()


def fetch_timeline(client: CollectionClient, number: int) -> dict:
    events = []
    seen = set()
    for event in client.paginate(f"/repos/{SLUG}/issues/{number}/timeline"):
        if event.get("event") not in KEEP_EVENTS:
            continue
        key = event.get("node_id") or event.get("id")
        if key is not None:
            if key in seen:
                continue
            seen.add(key)
        item = condense(event)
        parsed = utc(item["created_at"])
        if parsed:
            item["created_at"] = parsed.isoformat()
        item.update(
            event_id=key,
            source_url=((event.get("source") or {}).get("issue") or {}).get("html_url"),
            commit_url=event.get("commit_url"),
        )
        events.append(item)
    return {"issue": number, "events": events, "collected_at": now()}


def collect_timeline(work: Path, limit: int, workers: int = 1) -> None:
    snapshot = json.loads((work / "issues_snapshot.json").read_text(encoding="utf-8"))
    if not snapshot.get("completed_at") and not limit:
        raise ValueError("全量 Timeline 需要先完成 Issue/PR 列表采集")
    _, issues = read_issues(work / "issues.jsonl")
    checkpoints = work / "timeline-checkpoints"
    done = {}
    for number, issue in issues.items():
        if "pull_request" in issue:
            continue
        path = checkpoints / f"{number}.json"
        if path.exists():
            row = json.loads(path.read_text(encoding="utf-8"))
            if row.get("issue") != number or not isinstance(row.get("events"), list):
                raise ValueError(f"{path}：无效的 Timeline 检查点")
            done[number] = row
    todo = [n for n, item in issues.items() if "pull_request" not in item and n not in done]
    total = len(todo) + len(done)
    numbers = sorted(todo)[: limit or None]
    stop = Event()

    def run_batch(batch: list[int]) -> None:
        client = CollectionClient(work / "cache" / "timeline")
        try:
            for index, number in enumerate(batch, 1):
                if stop.is_set():
                    return
                row = fetch_timeline(client, number)
                write_json(checkpoints / f"{number}.json", row)
                done[number] = row
                if index % 50 == 0:
                    print(f"Timeline 累计 {len(done)} 条", flush=True)
        except BaseException:
            stop.set()
            raise
        finally:
            client.session.close()
            client.report_usage()

    try:
        if numbers and workers > 1:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                batches = [numbers[index::workers] for index in range(workers)]
                jobs = [pool.submit(run_batch, batch) for batch in batches if batch]
                try:
                    for job in jobs:
                        job.result()
                finally:
                    stop.set()
        elif numbers:
            run_batch(numbers)
    finally:
        write_jsonl(work / "timeline.jsonl", (done[n] for n in sorted(done)))
        print(f"Timeline 已有 {len(done)}/{total} 条")


def collect_history(work: Path) -> None:
    upstream = work / "upstream"
    previous = collect_git.CLONE_DIR
    previous_url = collect_git.UPSTREAM_URL
    collect_git.CLONE_DIR = upstream
    collect_git.UPSTREAM_URL = UPSTREAM
    try:
        collect_git.ensure_clone(fetch=False)
        git = collect_git.git
        if git("remote", "get-url", "origin").strip().removesuffix(".git") != UPSTREAM[:-4]:
            raise ValueError("现有 Git 副本的远程地址不是 pallets/flask")
        if git("rev-parse", "--is-shallow-repository").strip() != "false":
            raise ValueError("上游 Git 副本是浅克隆，需要完整历史")
        if git("config", "--default", "false", "--get", "remote.origin.promisor").strip() != "false":
            raise ValueError("上游 Git 副本是部分克隆")
        git("fsck", "--full", "--no-dangling")
        head = git("rev-parse", "HEAD").strip()
        count = int(git("rev-list", "--count", "--all"))
        tag_count = len(git("tag", "--list").splitlines())
        commits = collect_git.collect_commits()
        tags = collect_git.collect_tags()
        shas = {row["sha"] for row in commits}
        missing_parents = {sha for row in commits for sha in row["parents"].split()} - shas
        missing_targets = {row["target_sha"] for row in tags} - shas
        if len(shas) != count or head not in shas or missing_parents or missing_targets:
            raise ValueError("Git 提交清单未覆盖完整的 HEAD、父提交和 tag 目标")
        if len(tags) != tag_count:
            raise ValueError("Git 标签清单未覆盖所有 tag")
        for row in tags:
            row["kind"] = "annotated" if row["object_type"] == "tag" else "lightweight"
            row["is_release"] = int(bool(re.fullmatch(RELEASE_TAG_RE, row["tag"])))
        for rows, dates in (
            (tags, ("tagger_date", "creator_date")),
            (commits, ("authored_at", "committed_at")),
        ):
            for row in rows:
                for key in dates:
                    value = utc(row[key])
                    if value:
                        row[key] = value.isoformat()
        collect_git.write_csv(work / "git_tags.csv", tags, list(tags[0]))
        collect_git.write_csv(work / "git_commits.csv", commits, list(commits[0]))
        write_json(work / "git_meta.json", {
            "upstream": UPSTREAM,
            "head_sha": head,
            "collected_at": now(),
            "commit_count": count,
            "tag_count": tag_count,
            "shallow": False,
            "fsck_passed": True,
        })
        print(f"Git 共 {count} 个提交、{tag_count} 个 tag，HEAD {head}")
    finally:
        collect_git.CLONE_DIR = previous
        collect_git.UPSTREAM_URL = previous_url


def main() -> int:
    setup_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-dir", type=Path, required=True, help="独立快照目录")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("git", "issues", "check"):
        commands.add_parser(name)
    timeline = commands.add_parser("timeline")
    timeline.add_argument("--limit", type=int, default=0, help="仅采接下来的 N 条 Issue")
    timeline.add_argument("--workers", type=int, choices=range(1, 7), default=1)
    args = parser.parse_args()
    work = args.work_dir.resolve()
    if work.is_relative_to(DATA.resolve()):
        parser.error("--work-dir 必须位于共享 data/ 目录之外")
    try:
        if args.command == "git":
            collect_history(work)
        elif args.command == "issues":
            collect_issues(work)
        elif args.command == "timeline":
            if args.limit < 0:
                parser.error("--limit 不能为负数")
            collect_timeline(work, args.limit, args.workers)
        else:
            manifest, quality = summarize(work)
            write_json(work / "MANIFEST.json", manifest)
            write_json(work / "quality.json", quality)
            print(json.dumps(quality, ensure_ascii=False, indent=2))
            if not (
                quality.get("issue_list_complete")
                and quality.get("git_history", {}).get("complete")
                and quality.get("timeline", {}).get("complete")
            ):
                raise ValueError("快照不完整，不能作为修复关联与生命周期的冻结输入")
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(1, f"{args.command}：{exc}\n")
    except KeyboardInterrupt:
        parser.exit(130, "采集已中断，重跑时继续使用已有检查点。\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
