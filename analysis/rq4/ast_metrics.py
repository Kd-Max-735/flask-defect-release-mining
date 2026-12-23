"""Measure Python AST changes in verified Flask fix commits."""

from __future__ import annotations

import argparse
import ast
import csv
import json
import subprocess
from collections import Counter
from datetime import datetime
from pathlib import Path


def git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, check=False
    )
    if result.returncode:
        raise RuntimeError(result.stderr.decode("utf-8", errors="replace").strip())
    return result.stdout.decode("utf-8", errors="replace")


def changed_python_files(repo: Path, fix_sha: str) -> tuple[str | None, list[tuple[str, str]]]:
    parents = git(repo, "rev-list", "--parents", "-n", "1", fix_sha).split()[1:]
    if not parents:
        return None, []
    base = parents[0]
    rows = git(repo, "diff", "--name-status", "-M", base, fix_sha).splitlines()
    changes: list[tuple[str, str]] = []
    for row in rows:
        parts = row.split("\t")
        status = parts[0][0]
        path = parts[-1]
        if path.endswith(".py") and (
            path == "flask.py" or path.startswith("src/flask/") or
            path.startswith("flask/") or path.startswith("tests/")
        ):
            changes.append((status, path))
    return base, changes


def file_text(repo: Path, revision: str, path: str) -> str | None:
    result = subprocess.run(
        ["git", "-C", str(repo), "show", f"{revision}:{path}"],
        capture_output=True,
        check=False,
    )
    if result.returncode:
        return None
    return result.stdout.decode("utf-8", errors="replace")


def structure(source: str) -> tuple[dict[str, str], set[str], set[str]]:
    tree = ast.parse(source)
    functions: dict[str, str] = {}
    classes: set[str] = set()

    def visit(body: list[ast.stmt], scope: tuple[str, ...]) -> None:
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                name = ".".join((*scope, node.name))
                functions[name] = ast.dump(node, include_attributes=False)
                visit(node.body, (*scope, node.name))
            elif isinstance(node, ast.ClassDef):
                name = ".".join((*scope, node.name))
                classes.add(name)
                visit(node.body, (*scope, node.name))

    visit(tree.body, ())
    async_names = {
        name
        for name, node in _function_nodes(tree)
        if isinstance(node, ast.AsyncFunctionDef)
    }
    return functions, classes, async_names


def _function_nodes(tree: ast.AST) -> list[tuple[str, ast.AST]]:
    found: list[tuple[str, ast.AST]] = []

    def visit(body: list[ast.stmt], scope: tuple[str, ...]) -> None:
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                name = ".".join((*scope, node.name))
                found.append((name, node))
                visit(node.body, (*scope, node.name))
            elif isinstance(node, ast.ClassDef):
                visit(node.body, (*scope, node.name))

    if isinstance(tree, ast.Module):
        visit(tree.body, ())
    return found


def compare_sources(before: str | None, after: str | None) -> dict:
    result = {
        "functions_added": 0,
        "functions_deleted": 0,
        "functions_modified": 0,
        "async_functions_affected": 0,
        "classes_affected": 0,
        "test_file_changed": False,
        "parse_failures": 0,
    }
    parsed: list[tuple[dict[str, str], set[str], set[str]]] = []
    for source in (before, after):
        if source is None:
            parsed.append(({}, set(), set()))
            continue
        try:
            parsed.append(structure(source))
        except (SyntaxError, ValueError, RecursionError):
            result["parse_failures"] += 1
            parsed.append(({}, set(), set()))
    old, new = parsed
    if result["parse_failures"]:
        return result
    old_functions, new_functions = old[0], new[0]
    added = set(new_functions) - set(old_functions)
    deleted = set(old_functions) - set(new_functions)
    modified = {name for name in old_functions.keys() & new_functions.keys()
                if old_functions[name] != new_functions[name]}
    result["functions_added"] = len(added)
    result["functions_deleted"] = len(deleted)
    result["functions_modified"] = len(modified)
    result["async_functions_affected"] = len((added | deleted | modified) & (old[2] | new[2]))
    result["classes_affected"] = len((old[1] ^ new[1]) | {
        name for name in old[1] & new[1]
        if any(fn.startswith(name + ".") for fn in added | deleted | modified)
    })
    return result


def analyze_commit(repo: Path, fix_sha: str) -> dict:
    base, changes = changed_python_files(repo, fix_sha)
    totals = Counter()
    failures = 0
    parsed_files = 0
    for status, path in changes:
        old_path = path
        if status == "R":
            parts = git(repo, "diff", "--name-status", "-M", base or "", fix_sha).splitlines()
            old_path = next((line.split("\t")[1] for line in parts
                             if line.startswith("R") and line.endswith("\t" + path)), path)
        before = file_text(repo, base, old_path) if base else None
        after = file_text(repo, fix_sha, path)
        measured = compare_sources(before, after)
        if measured["parse_failures"]:
            failures += 1
        else:
            parsed_files += 1
        if not measured["parse_failures"]:
            totals.update({key: value for key, value in measured.items() if isinstance(value, int)})
        if path.startswith("tests/"):
            totals["test_files_changed"] += 1
    return {
        "fix_sha": fix_sha,
        "base_sha": base,
        "changed_python_files": len(changes),
        "parsed_files": parsed_files,
        "parse_failed_files": failures,
        "parse_coverage": parsed_files / len(changes) if changes else 1.0,
        "test_files_changed": totals["test_files_changed"],
        "functions_added": totals["functions_added"],
        "functions_deleted": totals["functions_deleted"],
        "functions_modified": totals["functions_modified"],
        "async_functions_affected": totals["async_functions_affected"],
        "classes_affected": totals["classes_affected"],
        "merge_commit_first_parent_base": len(git(repo, "rev-list", "--parents", "-n", "1", fix_sha).split()) > 2,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-dir", type=Path, required=True)
    parser.add_argument("--cohort", type=Path, default=Path("data/processed/rq4/survival_cohort.csv"))
    parser.add_argument("--lifecycle", type=Path, default=Path("data/processed/rq4/lifecycle.csv"))
    parser.add_argument("--output", type=Path, default=Path("data/processed/rq4/ast_summary.csv"))
    parser.add_argument("--repo", type=Path, help="Local Flask Git repository")
    args = parser.parse_args()
    repo = args.repo or args.work_dir / "upstream"
    with args.cohort.open(encoding="utf-8-sig", newline="") as handle:
        cohort = list(csv.DictReader(handle))
    with args.lifecycle.open(encoding="utf-8-sig", newline="") as handle:
        lifecycle = {row["issue_number"]: row for row in csv.DictReader(handle)}
    rows = []
    for issue in cohort:
        if not issue.get("fix_sha"):
            continue
        life = lifecycle.get(issue["issue_number"], {})
        if issue.get("event_observed") == "1":
            followup = float(issue["release_wait"])
        else:
            fixed = datetime.fromisoformat(life["fix_time"])
            cutoff = datetime.fromisoformat(life["observation_end"])
            followup = (cutoff - fixed).total_seconds() / 86400
        rows.append({"issue_number": issue["issue_number"],
                     "release_wait": followup,
                     "event_observed": issue.get("event_observed"),
                     **analyze_commit(repo, issue["fix_sha"])})
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]) if rows else ["issue_number"])
        writer.writeheader()
        writer.writerows(rows)
    groups = {"small": [], "large": []}
    changed_sizes = [row["changed_python_files"] for row in rows]
    threshold = sorted(changed_sizes)[len(changed_sizes) // 2] if changed_sizes else 0
    for row in rows:
        group = "small" if row["changed_python_files"] <= threshold else "large"
        groups[group].append(row)
        row["change_group"] = group
    with args.output.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]) if rows else ["issue_number"])
        writer.writeheader()
        writer.writerows(rows)
    from lifelines import KaplanMeierFitter
    from lifelines.statistics import logrank_test

    group_stats = {}
    for name, sample in groups.items():
        durations = [float(row["release_wait"]) for row in sample]
        events = [int(row["event_observed"]) for row in sample]
        km = KaplanMeierFitter().fit(durations, events)
        median = float(km.median_survival_time_)
        group_stats[name] = {
            "n": len(sample), "events": sum(events), "median_days": None if median == float("inf") else median,
        }
    group_stats["cutoff_changed_python_files"] = threshold
    group_stats["definition"] = "small <= sample median changed Python files; large > median"
    if groups["small"] and groups["large"]:
        test = logrank_test(
            [float(row["release_wait"]) for row in groups["small"]],
            [float(row["release_wait"]) for row in groups["large"]],
            event_observed_A=[int(row["event_observed"]) for row in groups["small"]],
            event_observed_B=[int(row["event_observed"]) for row in groups["large"]],
        )
        group_stats["logrank"] = {"test_statistic": float(test.test_statistic), "p_value": float(test.p_value)}
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib import font_manager

        figure_dir = Path("figures/rq4")
        figure_dir.mkdir(parents=True, exist_ok=True)
        font_path = Path("C:/Windows/Fonts/msyh.ttc")
        if font_path.exists():
            font_manager.fontManager.addfont(str(font_path))
            plt.rcParams["font.sans-serif"] = [font_manager.FontProperties(fname=font_path).get_name()]
        else:
            plt.rcParams["font.sans-serif"] = ["DejaVu Sans"]
        plt.rcParams["axes.unicode_minus"] = False
        fig, ax = plt.subplots(figsize=(7.8, 5), constrained_layout=True)
        for name, sample in groups.items():
            KaplanMeierFitter(label=f"{name} (n={len(sample)})").fit(
                [float(row["release_wait"]) for row in sample],
                [int(row["event_observed"]) for row in sample],
            ).plot_survival_function(ax=ax, ci_show=True)
        ax.set(xlabel="修复提交后经过时间（天）", ylabel="仍未进入正式发布的估计概率", ylim=(0, 1.03))
        ax.set_title("修复后发布等待时间（按变更 Python 文件数分组）")
        ax.grid(axis="y", alpha=0.25)
        fig.savefig(figure_dir / "survival_groups.png", dpi=300)
        plt.close(fig)
    summary_path = args.output.with_name("ast_group_summary.json")
    summary_path.write_text(json.dumps(group_stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"analyzed_fixes": len(rows), "output": str(args.output)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
