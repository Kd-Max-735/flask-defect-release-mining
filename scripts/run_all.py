"""一键跑通全流程。

顺序：采集 → Git 抽取 → 关联 → 建表 → 校验 → 出图。
每个阶段都可以单独跑，这里只是省得记命令。

  python scripts/run_all.py                  # 全流程
  python scripts/run_all.py --skip-collect   # 已有 raw 数据，只重建派生表和图
  python scripts/run_all.py --from link      # 从某一步开始
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

#: (阶段名, 命令, 需要网络)
STAGES: list[tuple[str, list[str], bool]] = [
    ("collect-issues", [sys.executable, "-m", "scripts.collect_issues"], True),
    ("collect-timeline", [sys.executable, "-m", "scripts.collect_timeline"], True),
    ("collect-git", [sys.executable, "-m", "scripts.collect_git"], True),
    ("link", [sys.executable, "-m", "scripts.link_issue_to_release"], False),
    ("dataset", [sys.executable, "-m", "scripts.build_dataset"], False),
    ("validate", [sys.executable, "-m", "scripts.validate"], False),
    ("snapshot-manifest", [sys.executable, "-m", "scripts.freeze_snapshot"], False),
    ("figure-rq1", [sys.executable, str(ROOT / "analysis" / "01_overview.py")], False),
    ("figure-rq2", [sys.executable, str(ROOT / "analysis" / "02_release_event_study.py")], False),
    ("figure-rq3", [sys.executable, str(ROOT / "analysis" / "03_lifecycle_survival.py")], False),
]
COLLECT_STAGES = {"collect-issues", "collect-timeline", "collect-git"}


def run_stage(name: str, cmd: list[str]) -> None:
    print(f"\n{'=' * 60}\n▶ {name}\n{'=' * 60}", flush=True)
    started = time.time()
    # 不捕获输出：让进度条和日志直接打到终端，长任务也能看到进展
    proc = subprocess.run(cmd, cwd=str(ROOT), check=False)
    elapsed = time.time() - started
    if proc.returncode != 0:
        raise SystemExit(f"✗ 阶段 {name} 失败（退出码 {proc.returncode}）")
    print(f"✓ {name} 完成，用时 {elapsed:.1f}s", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="一键运行全流程")
    parser.add_argument("--skip-collect", action="store_true", help="跳过所有需要网络的采集阶段")
    parser.add_argument("--from", dest="start", default=None, help="从指定阶段开始")
    parser.add_argument("--to", dest="end", default=None, help="到指定阶段结束")
    args = parser.parse_args()

    names = [name for name, _, _ in STAGES]
    if args.start and args.start not in names:
        raise SystemExit(f"未知阶段 {args.start}，可选：{', '.join(names)}")
    if args.end and args.end not in names:
        raise SystemExit(f"未知阶段 {args.end}，可选：{', '.join(names)}")

    active = STAGES[names.index(args.start or names[0]) :]
    if args.end:
        active = active[: [n for n, _, _ in active].index(args.end) + 1]
    if args.skip_collect:
        active = [stage for stage in active if stage[0] not in COLLECT_STAGES]

    total = time.time()
    for name, cmd, _ in active:
        run_stage(name, cmd)
    print(f"\n全部完成，总用时 {(time.time() - total) / 60:.1f} 分钟")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
