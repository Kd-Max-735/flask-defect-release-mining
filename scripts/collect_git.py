"""抽取上游 Git 历史：tag 清单、提交清单、上游 HEAD。

为什么单独抽 tag 和提交：
- tag → 发布时间（RQ2 的事件锚点）；
- 提交 → 修复提交、提交信息里的 issue 引用；
- 两者的可达关系供 RQ4 的修复提交→首次正式发布映射使用。

产物：data/raw/git_tags.csv、data/raw/git_commits.csv、data/raw/git_meta.json
"""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.config import CLONE_DIR, RAW, UPSTREAM_URL, bootstrap
from scripts.manifest import update_manifest

SEP = "\x1f"  # 字段分隔符：比逗号/制表符更不容易出现在提交信息里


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
        raise RuntimeError(f"git {' '.join(args)} 失败：{proc.stderr.strip()[:400]}")
    return proc.stdout


def ensure_clone(fetch: bool) -> None:
    """首次完整 clone；已有仓库时按需 fetch。"""
    if (CLONE_DIR / ".git").exists() or (CLONE_DIR / "HEAD").exists():
        if fetch:
            print(f"已有仓库，执行 fetch --tags：{CLONE_DIR}")
            git("fetch", "--tags", "--prune", "origin")
        else:
            print(f"复用已有仓库：{CLONE_DIR}")
        return
    print(f"克隆 {UPSTREAM_URL} -> {CLONE_DIR}（完整历史，可能需要几分钟）")
    CLONE_DIR.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["git", "clone", "--quiet", UPSTREAM_URL, str(CLONE_DIR)],
        check=True,
    )


def collect_tags() -> list[dict]:
    fmt = SEP.join(
        [
            "%(refname:short)",
            "%(objecttype)",
            "%(taggerdate:iso-strict)",
            "%(creatordate:iso-strict)",
            "%(objectname)",
            "%(*objectname)",
        ]
    )
    rows: list[dict] = []
    for line in git("for-each-ref", f"--format={fmt}", "refs/tags").splitlines():
        parts = line.split(SEP)
        if len(parts) != 6:
            continue
        name, obj_type, tagger, creator, obj_sha, target_sha = parts
        rows.append(
            {
                "tag": name,
                "object_type": obj_type,
                # annotated tag 有独立的 tagger 时间；lightweight tag 该字段为空
                "tagger_date": tagger,
                # creator_date 统一了两种情况，作为"发布时间"口径
                "creator_date": creator,
                "object_sha": obj_sha,
                "target_sha": target_sha or obj_sha,
            }
        )
    rows.sort(key=lambda r: r["creator_date"])
    return rows


def collect_commits() -> list[dict]:
    fmt = SEP.join(["%H", "%an", "%ae", "%aI", "%cI", "%P", "%s", "%B"]) + "\x1e"
    rows: list[dict] = []
    # 提交正文可以包含换行，因此不能用 splitlines()；用记录分隔符保留完整 %B。
    for record in git("log", "--all", f"--pretty=format:{fmt}").split("\x1e"):
        record = record.lstrip("\r\n")
        if not record.strip():
            continue
        parts = record.split(SEP, 7)
        if len(parts) != 8:
            continue
        sha, an, ae, ad, cd, parents, subject, message = parts
        rows.append(
            {
                "sha": sha,
                "author_name": an,
                "author_email": ae,
                "authored_at": ad,
                "committed_at": cd,
                "is_merge": "1" if len(parents.split()) > 1 else "0",
                "parents": parents,
                "subject": subject,
                "message": message.rstrip("\r\n"),
            }
        )
    return rows


def write_csv(path: Path, rows: list[dict], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description="抽取上游 tag 与提交历史")
    parser.add_argument("--fetch", action="store_true", help="对已有仓库执行 fetch --tags")
    args = parser.parse_args()

    bootstrap()
    ensure_clone(args.fetch)

    tags = collect_tags()
    commits = collect_commits()
    write_csv(
        RAW / "git_tags.csv",
        tags,
        ["tag", "object_type", "tagger_date", "creator_date", "object_sha", "target_sha"],
    )
    write_csv(
        RAW / "git_commits.csv",
        commits,
        [
            "sha",
            "author_name",
            "author_email",
            "authored_at",
            "committed_at",
            "is_merge",
            "parents",
            "subject",
            "message",
        ],
    )

    head = git("rev-parse", "HEAD").strip()
    meta = {
        "remote": UPSTREAM_URL,
        "head_sha": head,
        "head_describe": git("describe", "--tags", "--always").strip(),
        "tag_count": len(tags),
        "commit_count": len(commits),
        "cloned_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    (RAW / "git_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )

    print(f"tag {len(tags)} 个，提交 {len(commits)} 条，HEAD {head[:10]}")
    update_manifest("git", meta)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
