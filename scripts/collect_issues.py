"""采集 pallets/flask 的全部 issue 与 PR。

⚠️ 关键坑：GitHub 的 `/issues` 端点**会把 PR 一起返回**。
必须靠 `pull_request` 字段区分，否则 RQ1 的分母会被 PR 污染，
"缺陷上报率"会被高估数倍。本脚本同时统计两类数量并写进 MANIFEST。

产物：data/raw/issues.jsonl（每行一个原始对象，原样保留便于回溯）
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.config import RAW, SLUG, bootstrap
from scripts.github_client import GitHubClient
from scripts.manifest import update_manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="采集 issue 与 PR 列表")
    cache_group = parser.add_mutually_exclusive_group()
    cache_group.add_argument("--refresh", action="store_true", help="重新请求（现为默认）")
    cache_group.add_argument(
        "--resume-cache",
        action="store_true",
        help="限流或中断后续采时复用旧页；完成后仍需用 --refresh 取得新增 issue",
    )
    parser.add_argument("--state", default="all", choices=["all", "open", "closed"])
    args = parser.parse_args()

    bootstrap()
    # 普通新采集必须绕过旧缓存：旧末页可能不足 100 条，短页会掩盖后续新增记录。
    client = GitHubClient(refresh=not args.resume_cache)

    out = RAW / "issues.jsonl"
    tmp = out.with_suffix(".jsonl.tmp")
    n_issue = n_pr = 0
    first_created = last_created = None

    # 显式固定 LF：快照清单记录文本 SHA-256，不能因 Windows/Linux 换行差异变化。
    with tmp.open("w", encoding="utf-8", newline="\n") as fh:
        for item in client.paginate(
            f"/repos/{SLUG}/issues",
            {"state": args.state, "sort": "created", "direction": "asc"},
            quiet=False,
        ):
            if "pull_request" in item:
                n_pr += 1
            else:
                n_issue += 1
            created = item.get("created_at")
            first_created = first_created or created
            last_created = created or last_created
            fh.write(json.dumps(item, ensure_ascii=False) + "\n")
    tmp.replace(out)

    print(f"\n完成：issue {n_issue} 条，PR {n_pr} 条")
    print(f"  时间跨度：{first_created} ~ {last_created}")
    print(f"  输出：{out}")
    client.report_usage()

    update_manifest(
        "issues",
        {
            "file": out.name,
            "state": args.state,
            "issues": n_issue,
            "pull_requests": n_pr,
            "first_created_at": first_created,
            "last_created_at": last_created,
            "collected_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        },
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
