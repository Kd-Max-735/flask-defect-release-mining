"""从已入库的冻结输入一键重放 RQ1–RQ4 的当前主链并做严格自检。

这是**离线复现**入口：不访问 GitHub，不冒充重新采集历史快照。输入均为仓库已跟踪的
``data/processed/issues.csv``、共享发布清单和 RQ4 已冻结派生表；原始快照的重新
采集见 ``data/README.md`` 与 ``analysis/rq4/README.md``，新采快照不会自动等于本次冻结值。

用法：
  python scripts/run_all.py
  python scripts/run_all.py --from rq2 --to rq3-type-contrasts
  python scripts/run_all.py --list
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _use_utf8_console() -> None:
    """Windows 终端默认 GBK，阶段名中的箭头/中文不能因此让入口崩溃。"""

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def _mod(module: str, *args: str) -> list[str]:
    return [sys.executable, "-B", "-m", module, *args]


def _script(relative: str, *args: str) -> list[str]:
    return [sys.executable, "-B", str(ROOT / relative), *args]


#: (阶段名, 命令, 用途)。顺序即依赖关系；所有阶段只读运行时都不会联网。
STAGES: list[tuple[str, list[str], str]] = [
    ("rule-diagnostic", _mod("scripts.evaluate_defect_rule"), "Flask 规则 vs 标签一致性诊断"),
    ("rq1", _script("analysis/01_overview.py"), "RQ1 月度/周粒度、PELT 与窗口稳健性"),
    ("rq2", _mod("analysis.02_release_event_study"), "RQ2 Flask 总体发布事件研究"),
    ("rq3-windows", _mod("scripts.build_rq3_release_windows"), "RQ3 共享窗口/纳入口径"),
    ("rq3-diagnostics", _mod("scripts.build_rq3_release_diagnostics"), "RQ3 重叠/低基线诊断"),
    ("rq3-release-metrics", _mod("scripts.build_rq3_release_level_metrics"), "RQ3 release 级 Pre/Post/Δ"),
    ("rq3-type-summary", _mod("scripts.build_rq3_release_type_summary"), "RQ3 三组汇总与 bootstrap"),
    ("rq3-type-contrasts", _mod("scripts.build_rq3_type_contrasts"), "RQ3 三个两两对比"),
    ("rq3-figures", _mod("analysis.03_release_type_compare"), "RQ3 周曲线与森林图"),
    ("rq3-robust-median", _mod("scripts.build_rq3_robustness_median"), "RQ3 R1 中位数"),
    ("rq3-robust-baseline", _mod("scripts.build_rq3_robustness_baseline"), "RQ3 R2 13/52 周基线"),
    ("rq3-robust-subsets", _mod("scripts.build_rq3_robustness_subsets"), "RQ3 R3/R4 子集"),
    ("rq3-robust-legacy", _mod("scripts.build_rq3_robustness_legacy"), "RQ3 R5 旧分类"),
    ("rq3-robust-summary", _mod("scripts.build_rq3_type_robustness"), "RQ3 预设稳健性汇总"),
    ("rq3-robust-figure", _mod("analysis.03_rq3_type_robustness"), "RQ3 稳健性图"),
    ("rq4-survival", _mod("analysis.04_lifecycle_survival"), "RQ4 KM/分布图（从冻结派生表离线重算）"),
    ("rq4-coverage", _mod("analysis.rq4.coverage"), "RQ4 规则缺陷年度覆盖"),
    ("rq4-evidence", _mod("analysis.rq4.evidence_survival"), "RQ4 证据来源分组 KM"),
    ("rq4-reporters", _mod("analysis.rq4.reporter_groups"), "RQ4 上报者身份聚合"),
    ("validate-strict", _mod("scripts.validate", "--strict"), "文档、仓库与跨 RQ 一致性验收"),
]


def run_stage(name: str, cmd: list[str], purpose: str) -> None:
    print(f"\n{'=' * 72}\n▶ {name}：{purpose}\n{'=' * 72}", flush=True)
    started = time.time()
    proc = subprocess.run(cmd, cwd=str(ROOT), check=False)
    elapsed = time.time() - started
    if proc.returncode != 0:
        raise SystemExit(f"✗ 阶段 {name} 失败（退出码 {proc.returncode}）")
    print(f"✓ {name} 完成，用时 {elapsed:.1f}s", flush=True)


def main() -> int:
    _use_utf8_console()
    parser = argparse.ArgumentParser(
        description="从冻结输入离线重放当前 RQ1–RQ4 主链；不联网重新采集"
    )
    parser.add_argument("--from", dest="start", default=None, help="从指定阶段开始")
    parser.add_argument("--to", dest="end", default=None, help="到指定阶段结束")
    parser.add_argument("--list", action="store_true", help="列出各阶段名称后退出")
    args = parser.parse_args()

    names = [name for name, _, _ in STAGES]
    if args.list:
        for name, _, purpose in STAGES:
            print(f"{name:24s} {purpose}")
        return 0
    if args.start and args.start not in names:
        raise SystemExit(f"未知阶段 {args.start}，可选：{', '.join(names)}")
    if args.end and args.end not in names:
        raise SystemExit(f"未知阶段 {args.end}，可选：{', '.join(names)}")
    if args.start and args.end and names.index(args.start) > names.index(args.end):
        raise SystemExit(f"--from {args.start} 晚于 --to {args.end}")

    active = STAGES[names.index(args.start or names[0]) :]
    if args.end:
        active = active[: [name for name, _, _ in active].index(args.end) + 1]

    total = time.time()
    for name, cmd, purpose in active:
        run_stage(name, cmd, purpose)
    print(f"\n全部完成，总用时 {(time.time() - total) / 60:.1f} 分钟")
    print("提示：运行会更新审计元数据的 generated_at；不会重新联网采集快照。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
