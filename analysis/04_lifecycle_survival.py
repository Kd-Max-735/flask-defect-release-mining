"""Analyze the RQ4 defect lifecycle with Kaplan-Meier estimates."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from analysis.rq4.survival import run
from scripts.config import setup_console


def main() -> int:
    setup_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--lifecycle",
        type=Path,
        default=Path("data/processed/rq4/lifecycle.csv"),
        help="RQ4 lifecycle table",
    )
    parser.add_argument(
        "--issues",
        type=Path,
        default=Path("data/processed/issues.csv"),
        help="Latest issue table with the P2 is_bug classification",
    )
    parser.add_argument("--cutoff", help="Observation cutoff in UTC ISO 8601 format")
    parser.add_argument("--output-dir", type=Path, default=Path("data/processed/rq4"))
    parser.add_argument("--figure-dir", type=Path, default=Path("figures/rq4"))
    args = parser.parse_args()
    cutoff = args.cutoff
    if cutoff is None:
        lifecycle_summary = json.loads(
            (args.lifecycle.parent / "lifecycle_summary.json").read_text(encoding="utf-8")
        )
        cutoff = lifecycle_summary["observation_end"]["timestamp"]
    summary = run(args.lifecycle, args.issues, args.output_dir, args.figure_dir, cutoff)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
