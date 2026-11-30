"""数据与仓库自检。

两类检查：
  硬错误（hard）—— 结果不可信或违反仓库纪律，必须修；
  警告（warn）  —— 影响质量但可以解释，写进效度威胁。

用法：
  python -m scripts.validate            # 日常检查，警告不阻塞
  python -m scripts.validate --strict   # 结题前：警告也算失败
"""

from __future__ import annotations

import argparse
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
    "docs/proposal.md",
    "docs/methodology.md",
    "docs/data-dictionary.md",
    "docs/threats-to-validity.md",
    "docs/contributions.md",
]

REQUIRED_COLUMNS = {
    "issues.csv": [
        "number", "kind", "state", "created_at", "closed_at",
        "author_association", "labels", "is_bug", "is_bug_label",
        "is_bug_keyword", "title_len", "body_len", "time_to_close_days",
    ],
    "issue_lifecycle.csv": [
        "number", "is_bug", "first_tag", "days_to_first_release", "has_release",
    ],
    "issue_fix_release.csv": [
        "number", "link_source", "commit_sha", "first_tag",
    ],
}

MIN_LINK_RATE = 0.20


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


def check_hygiene(report: Report) -> None:
    if not is_git_repo():
        report.warn("当前目录不是 Git 仓库，跳过跟踪文件检查（git init 后重跑）")
        return
    for prefix, label in [
        (".env", ".env 凭证文件"),
        ("data/raw", "data/raw 原始数据"),
        ("data/interim", "data/interim 中间数据"),
    ]:
        # .gitkeep 是占位文件，本来就该被跟踪，不算违规
        found = [f for f in tracked_files(prefix) if not f.endswith(".gitkeep")]
        report.check(f"{label}未被跟踪", not found, hard=False)
        if found:
            report.warn(f"  被跟踪的路径：{', '.join(found[:5])}")


def check_tables(report: Report) -> None:
    for filename, columns in REQUIRED_COLUMNS.items():
        path = PROCESSED / filename
        if not path.exists():
            report.warn(f"缺少 {filename}（先跑 build_dataset）")
            continue
        try:
            frame = pd.read_csv(path, encoding="utf-8-sig")
        except Exception as exc:  # noqa: BLE001 - 报错信息要原样给组员看
            report.fail(f"{filename} 无法解析：{exc}")
            continue

        missing = [col for col in columns if col not in frame.columns]
        report.check(f"{filename} 字段齐全", not missing, hard=False)
        if missing:
            report.warn(f"  缺字段：{missing}（对照 docs/data-dictionary.md）")

        if "number" in frame.columns:
            duplicated = int(frame["number"].duplicated().sum())
            report.check(f"{filename} 中 number 唯一", duplicated == 0)
            report.check(f"{filename} 中 number 无空值", int(frame["number"].isna().sum()) == 0)

        if "created_at" in frame.columns:
            created = pd.to_datetime(frame["created_at"], utc=True, errors="coerce", format="ISO8601")
            report.check(f"{filename} 中 created_at 可解析", int(created.isna().sum()) == 0, hard=False)
            future = int((created > pd.Timestamp.now(tz="UTC")).sum())
            report.check(f"{filename} 中无未来时间", future == 0)


def check_link_rate(report: Report) -> None:
    path = PROCESSED / "link_report.json"
    if not path.exists():
        report.warn("缺少 link_report.json，跳过关联率检查")
        return
    import json

    payload = json.loads(path.read_text(encoding="utf-8"))
    rate = float(payload.get("issues_with_fix_commit_rate", 0))
    report.check(
        f"issue→修复提交关联率 {rate:.1%}（阈值 {MIN_LINK_RATE:.0%}）",
        rate >= MIN_LINK_RATE,
        hard=False,
    )
    print("       关联率偏低不一定是错误，但必须在 threats-to-validity 中讨论选择性偏差。")


def main() -> int:
    parser = argparse.ArgumentParser(description="数据与仓库自检")
    parser.add_argument("--strict", action="store_true", help="警告也视为失败（结题前用）")
    args = parser.parse_args()

    bootstrap()
    report = Report(strict=args.strict)

    print("== 文档 ==")
    check_docs(report)
    print("\n== 仓库纪律 ==")
    check_hygiene(report)
    print("\n== 数据表 ==")
    check_tables(report)
    print("\n== 关联质量 ==")
    check_link_rate(report)

    print(f"\n失败 {len(report.failures)} 项，警告 {len(report.warnings)} 项")
    if report.failures:
        return 1
    if args.strict and report.warnings:
        print("--strict 模式下警告视为失败。")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
