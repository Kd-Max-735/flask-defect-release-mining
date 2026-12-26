"""GitHub REST API 客户端。

四个设计目标，直接决定大作业能不能在一小时内跑完而不是被限流卡死：

1. 磁盘缓存：同一 URL+参数只请求一次，重跑脚本不重复消耗配额；
2. 断点续采：缓存命中即返回，中断后重跑自动从断点继续；
3. 限流自适应：剩余配额低时睡到重置时间，而不是硬撞 403；
4. 失败重试：5xx 与网络错误指数退避。

翻页按 page 参数递增实现（每页独立缓存），比跟随 Link 头更适配磁盘缓存。
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any, Iterator

import requests

from scripts.config import CACHE, PER_PAGE, REQUEST_INTERVAL

API_ROOT = "https://api.github.com"
TIMEOUT = 30
MAX_RETRIES = 5
MAX_PAGES = 2000
RATE_LIMIT_FLOOR = 20  # 剩余配额低于此值时先等重置


class GitHubError(RuntimeError):
    """API 不可恢复错误。"""


class GitHubClient:
    def __init__(
        self,
        token: str | None = None,
        cache_dir: Path | None = None,
        *,
        refresh: bool = False,
        interval: float | None = None,
    ) -> None:
        token = token or os.environ.get("GITHUB_TOKEN", "")
        if not token:
            raise SystemExit(
                "[错误] 未找到 GITHUB_TOKEN。\n"
                "  1) 复制 .env.example 为 .env\n"
                "  2) 填入 fine-grained 只读 PAT；classic 的 public_repo 含写权限，不是只读\n"
                "  3) 只离线重放时不要运行采集脚本，直接运行 scripts/run_all.py\n"
            )
        self.cache_dir = Path(cache_dir or CACHE)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.refresh = refresh
        self.interval = REQUEST_INTERVAL if interval is None else interval
        self.session = requests.Session()
        self.session.headers.update(
            {
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {token}",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "flask-defect-release-mining/0.1 (course project)",
            }
        )
        self.requests_made = 0
        self.cache_hits = 0

    # ------------------------------------------------------------------ 缓存
    def _cache_file(self, url: str, params: dict[str, Any] | None) -> Path:
        key = url + "?" + json.dumps(params or {}, sort_keys=True, ensure_ascii=False)
        digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:20]
        slug = url.replace(API_ROOT, "").strip("/").replace("/", "_")[:80]
        return self.cache_dir / f"{slug}.{digest}.json"

    # ------------------------------------------------------------------ 请求
    def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        """GET 一个 JSON 资源。path 可以是 /repos/... 相对路径或完整 URL。"""
        url = path if path.startswith("http") else f"{API_ROOT}{path}"
        cache_file = self._cache_file(url, params)
        if cache_file.exists() and not self.refresh:
            self.cache_hits += 1
            return json.loads(cache_file.read_text(encoding="utf-8"))

        last_error: Exception | None = None
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                resp = self.session.get(url, params=params, timeout=TIMEOUT)
            except requests.RequestException as exc:
                last_error = exc
                time.sleep(min(2**attempt, 30))
                continue

            self.requests_made += 1
            self._adapt_to_rate_limit(resp)

            if resp.status_code == 200:
                payload = resp.json()
                cache_file.write_text(
                    json.dumps(payload, ensure_ascii=False), encoding="utf-8"
                )
                if self.interval:
                    time.sleep(self.interval)
                return payload

            if resp.status_code in (403, 429):
                if resp.headers.get("X-RateLimit-Remaining") == "0" or resp.status_code == 429:
                    self._sleep_until_reset(resp)
                    continue
                wait = int(resp.headers.get("Retry-After", "60"))
                print(f"  [限流] {url} -> {resp.status_code}，等待 {wait}s", flush=True)
                time.sleep(wait)
                continue

            if 500 <= resp.status_code < 600:
                last_error = GitHubError(f"HTTP {resp.status_code}")
                time.sleep(min(2**attempt, 60))
                continue

            if resp.status_code == 404:
                raise GitHubError(f"404 Not Found: {url}")

            raise GitHubError(f"HTTP {resp.status_code}: {url} :: {resp.text[:300]}")

        raise GitHubError(f"重试 {MAX_RETRIES} 次仍失败: {url}（{last_error}）")

    # ------------------------------------------------------------------ 翻页
    def paginate(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        *,
        quiet: bool = True,
    ) -> Iterator[dict[str, Any]]:
        """按页遍历列表端点，自动翻到最后一页。"""
        base = dict(params or {})
        base.setdefault("per_page", PER_PAGE)
        per_page = int(base["per_page"])
        page = 1
        while page <= MAX_PAGES:
            payload = self.get(path, {**base, "page": page})
            if not isinstance(payload, list) or not payload:
                return
            if not quiet:
                print(f"  第 {page} 页：{len(payload)} 条", flush=True)
            yield from payload
            if len(payload) < per_page:
                return
            page += 1

    # ------------------------------------------------------------------ 限流
    def _adapt_to_rate_limit(self, resp: requests.Response) -> None:
        remaining = resp.headers.get("X-RateLimit-Remaining")
        if remaining is None:
            return
        if int(remaining) <= RATE_LIMIT_FLOOR:
            self._sleep_until_reset(resp)

    def _sleep_until_reset(self, resp: requests.Response) -> None:
        reset = resp.headers.get("X-RateLimit-Reset")
        wait = 60.0
        if reset and str(reset).isdigit():
            wait = max(0.0, float(reset) - time.time()) + 3
        wait = min(wait, 3700.0)
        print(
            f"  [配额] 即将用尽，等待 {wait:.0f}s 后继续"
            "（Ctrl-C 可中断，重跑会从断点续采）",
            flush=True,
        )
        time.sleep(wait)

    # ------------------------------------------------------------------ 统计
    def report_usage(self) -> None:
        print(
            f"请求 {self.requests_made} 次，缓存命中 {self.cache_hits} 次",
            flush=True,
        )
