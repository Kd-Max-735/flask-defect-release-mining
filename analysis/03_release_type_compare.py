"""RQ3 发布类型异质性：三类发布的周对齐缺陷上报曲线初稿（D6 R3）。

输入（D3 已入库真实底表）：
  data/processed/rq3_release_windows.csv        主分析纳入 release × -8…+7 共 16 周
输出（入库）：
  figures/rq3_release_type_profiles.png         初版主图（仅点估计，尚无区间）
  data/processed/rq3_release_type_profiles.csv  kind × week_offset 的周均值底表（48 行）
  data/processed/rq3_release_type_profiles_meta.json 输入哈希、口径、计数与列说明

图上的每个点都是协议 §4.4 的辅助描述量：
``ȳ[g,k] = (1/n_g) * Σ_{r∈g} ratio[r,k]``，其中周
``ratio = bug_count / baseline_weekly_bugs``（用未提前舍入的计数与基线重新相除），
``n_g`` 为该类型的 release 数。不是把原始 issue 计数或周数合池，也不是主估计量；
**D6 只画描述性点估计，没有置信区间、没有两两差值、不作推断或因果解读**。
D7 将在此基础上补 bootstrap 区间带与两两对比。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import matplotlib.pyplot as plt  # noqa: E402

from analysis.common import PALETTE, footnote, setup  # noqa: E402
from analysis.release_types import RELEASE_TYPES  # noqa: E402
from analysis.release_windows import (  # noqa: E402
    EXPECTED_OFFSETS,
    attach_shared_kind,
    assert_event_windows_valid,
    read_rq2_event_windows,
)
from analysis.rq3_release_metrics import (  # noqa: E402
    PROFILE_COLUMNS,
    weekly_ratio_profiles,
)
from scripts.config import FIGURES, PROCESSED, ROOT, bootstrap  # noqa: E402

DEFAULT_WINDOWS = PROCESSED / "rq3_release_windows.csv"
DEFAULT_PROFILES_OUTPUT = PROCESSED / "rq3_release_type_profiles.csv"
DEFAULT_PROFILES_META_OUTPUT = PROCESSED / "rq3_release_type_profiles_meta.json"
DEFAULT_FIGURE_OUTPUT = FIGURES / "rq3_release_type_profiles.png"

#: 与 analysis/02 的分类配色保持一致：major 红、minor 蓝、patch 绿。
KIND_COLORS = {"major": PALETTE[1], "minor": PALETTE[0], "patch": PALETTE[2]}
KIND_MARKERS = {"major": "o", "minor": "s", "patch": "^"}
KIND_ZORDER = {"major": 4, "minor": 3, "patch": 2}

COLUMN_DESCRIPTIONS = {
    "kind": "发布类型：major / minor / patch，固定顺序每类 16 行",
    "week_offset": "相对发布锚点的周偏移，-8…+7（主窗口 16 个 UTC 半开周桶）",
    "n_releases": "该类型的 release 数；在每个偏移行重复，不是周数或 issue 数",
    "mean_ratio": "该类型在该偏移上各 release ratio 的等权算术平均；空组为 NA",
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _display_path(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(ROOT.resolve()).as_posix())
    except ValueError:
        return str(path)


def load_validated_windows(windows_path: Path):
    """按 D3 读取契约读窗口表、连接共享 kind 并做完整性校验。"""

    raw_windows = read_rq2_event_windows(windows_path)
    windows = attach_shared_kind(raw_windows)
    if not bool(windows["kind_agrees"].all()):
        raise ValueError("窗口底表的 kind 与共享分类器不一致")
    assert_event_windows_valid(windows)
    return windows


def audit_profiles_against_windows(profiles, windows) -> float:
    """不经过 weekly_ratio_profiles，直接由窗口底表 groupby 重算周均值并比较。"""

    frame = windows.loc[:, ["kind", "week_offset", "tag", "bug_count", "baseline_weekly_bugs"]].copy()
    frame["_ratio"] = frame["bug_count"].astype("float64") / frame[
        "baseline_weekly_bugs"
    ].astype("float64")
    direct = frame.groupby(["kind", "week_offset"])["_ratio"].mean()
    max_difference = 0.0
    for row in profiles.itertuples(index=False):
        if int(row.n_releases) == 0:
            if not math.isnan(float(row.mean_ratio)):
                raise ValueError(f"{row.kind} n=0 时 mean_ratio 必须是 NA")
            continue
        expected = float(direct.loc[(row.kind, int(row.week_offset))])
        difference = abs(float(row.mean_ratio) - expected)
        max_difference = max(max_difference, difference)
    if max_difference > 1e-12:
        raise ValueError(
            f"周对齐均值与底表直接 groupby 重算最大绝对差 {max_difference:.3e} 超过 1e-12"
        )
    return max_difference


def render_profiles_figure(
    profiles,
    output_path: Path,
    *,
    counts_by_kind: dict[str, int],
    total_releases: int,
    snapshot_sha256: str,
) -> Path:
    """绘制三类发布的周对齐曲线初稿：仅点估计、无区间，纵轴不截断真实值。"""

    setup()
    fig, ax = plt.subplots(figsize=(12.6, 7.4))

    for kind in RELEASE_TYPES:
        subset = profiles.loc[profiles["kind"] == kind].sort_values("week_offset")
        finite = subset["mean_ratio"].notna()
        if not bool(finite.any()):
            continue
        n_releases = int(subset["n_releases"].iloc[0])
        ax.plot(
            subset.loc[finite, "week_offset"],
            subset.loc[finite, "mean_ratio"],
            color=KIND_COLORS[kind],
            marker=KIND_MARKERS[kind],
            markersize=4.8,
            linewidth=2.0,
            zorder=KIND_ZORDER[kind],
            label=f"{kind}（n={n_releases} 个 release）",
        )

    ax.axhline(
        1.0,
        color="#777777",
        linewidth=1.0,
        linestyle="--",
        zorder=1,
        label="基线 ratio = 1.0",
    )
    ax.axvline(
        0,
        color="#333333",
        linewidth=1.2,
        linestyle="-",
        zorder=1,
        label="发布锚点（offset 0）",
    )

    finite_values = profiles["mean_ratio"].dropna()
    upper = max(float(finite_values.max()) if not finite_values.empty else 1.0, 1.0)
    ax.set_ylim(bottom=0.0, top=upper * 1.15 + 0.25)
    ax.set_xlim(min(EXPECTED_OFFSETS) - 0.4, max(EXPECTED_OFFSETS) + 0.4)
    ax.set_xticks(list(EXPECTED_OFFSETS))
    ax.set_xlabel("相对发布锚点的周偏移（UTC 周桶；0 = 发布当周，主窗口 -8…+7 共 16 桶）")
    ax.set_ylabel("组内 release 等权平均 ratio（该周缺陷 issue 数 ÷ 基线周均缺陷数）")
    ax.set_title(
        "RQ3 发布类型异质性：三类发布的周对齐缺陷上报曲线\nD6 描述性初稿 · 仅点估计，尚无区间",
        fontsize=13,
        pad=10,
    )
    ax.legend(loc="upper right", frameon=True, framealpha=0.92, fontsize=9)

    counts_text = "、".join(
        f"{kind} n={counts_by_kind.get(kind, 0)}" for kind in RELEASE_TYPES
    )
    footnote(
        ax,
        "\n".join(
            [
                "单位与口径：ratio = 该周 bug_count ÷ baseline_weekly_bugs（发布前 -26…-9 共 18 周周均，计算不舍入）；"
                "点为每个 week_offset 上组内各 release 的等权平均，n 为 release 数（不是周数或 issue 数）。",
                f"样本：2015-01-01 起主分析纳入的 {total_releases} 个正式 release（{counts_text}）；"
                "ratio = 1.0 表示与局部基线持平；周桶为 UTC 左闭右开 [anchor+k 周, anchor+(k+1) 周)，k = -8…+7。",
                "本图仅描述性点估计，未加区间，不作推断或因果解读；窗口重叠与低基线样本未删除，待 D7 bootstrap 验证。"
                f"输入快照：rq3_release_windows.csv（SHA-256 {snapshot_sha256[:12]}…）。",
            ]
        ),
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path)
    plt.close(fig)
    return output_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="RQ3 三类发布的周对齐曲线初稿（D6 R3）")
    parser.add_argument("--windows", type=Path, default=DEFAULT_WINDOWS)
    parser.add_argument("--profiles-output", type=Path, default=DEFAULT_PROFILES_OUTPUT)
    parser.add_argument("--meta-output", type=Path, default=DEFAULT_PROFILES_META_OUTPUT)
    parser.add_argument("--figure-output", type=Path, default=DEFAULT_FIGURE_OUTPUT)
    args = parser.parse_args(argv)

    bootstrap()
    if not args.windows.exists():
        raise SystemExit(
            f"缺少 D3 窗口底表 {args.windows}，D6 R3 需要真实底表；不能用示例数代替"
        )

    try:
        windows = load_validated_windows(args.windows)
        profiles = weekly_ratio_profiles(windows)
        audit_max_difference = audit_profiles_against_windows(profiles, windows)
    except ValueError as exc:
        raise SystemExit(f"周对齐曲线计算失败：{exc}") from exc

    counts_by_kind = {
        kind: int(windows.loc[windows["kind"] == kind, "tag"].nunique())
        for kind in RELEASE_TYPES
    }
    total_releases = int(windows["tag"].nunique())
    if int(profiles["n_releases"].sum()) != total_releases * len(EXPECTED_OFFSETS):
        raise SystemExit(
            "周对齐曲线的 n_releases 合计与底表 release 数 × 16 不一致，停止写出"
        )
    snapshot_sha256 = _sha256(args.windows)

    args.profiles_output.parent.mkdir(parents=True, exist_ok=True)
    profiles.loc[:, list(PROFILE_COLUMNS)].to_csv(
        args.profiles_output,
        index=False,
        encoding="utf-8-sig",
        lineterminator="\n",
        float_format="%.10f",
    )
    render_profiles_figure(
        profiles,
        args.figure_output,
        counts_by_kind=counts_by_kind,
        total_releases=total_releases,
        snapshot_sha256=snapshot_sha256,
    )

    finite = profiles["mean_ratio"].dropna()
    metadata: dict[str, object] = {
        "table": "rq3_release_type_profiles",
        "stage": "D6 R3",
        "status": "descriptive_point_estimates",
        "contains_intervals": False,
        "contains_contrasts": False,
        "inference_status": "not_for_inference",
        "description": (
            "RQ3 D6 R3 三型周对齐曲线初稿的数据底表：每个 kind × week_offset 的"
            "组内 release 等权平均 ratio；仅描述性点估计，无 95% 区间或推断。"
        ),
        "protocol_version": "v1.3",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "generator": "python analysis/03_release_type_compare.py（等价：python -m analysis.03_release_type_compare）",
        "inputs": {
            "release_windows": {
                "path": _display_path(args.windows),
                "sha256": snapshot_sha256,
                "bytes": args.windows.stat().st_size,
                "rows": int(len(windows)),
                "releases": total_releases,
            }
        },
        "method": {
            "profile": "ȳ[g,k] = (1/n_g) × Σ_{r∈g} ratio[r,k]，k = -8…+7",
            "ratio": "ratio[r,k] = bug_count[r,k] / baseline_weekly_bugs[r]；用计数与基线重新相除、计算前不舍入，不直接用存储的 3 位小数列。",
            "n_definition": "n_releases 为该类型 release 数，在每个偏移行重复；不按周数或 issue 数加权。",
            "empty_group": "某类型 n=0 时 mean_ratio 为 NA，仍保留该类型 × 偏移行，不插值。",
            "ordering": "kind 固定 major → minor → patch；week_offset 固定 -8 → +7；共 48 行。",
            "rounding": "CSV 浮点列写出 10 位小数；计算与审计使用未舍入值。",
            "intervals": "未计算；D7 bootstrap 将另加区间带，本表不作推断。",
        },
        "summary": {
            "rows": int(len(profiles)),
            "total_releases": total_releases,
            "counts_by_kind": counts_by_kind,
            "min_mean_ratio": float(finite.min()) if not finite.empty else None,
            "max_mean_ratio": float(finite.max()) if not finite.empty else None,
            "audit_max_abs_difference_vs_windows": audit_max_difference,
            "audit_rule": "直接由窗口底表按 kind × week_offset groupby 求 mean(ratio)，最大绝对差须 ≤ 1e-12。",
            "figure": _display_path(args.figure_output),
        },
        "columns": COLUMN_DESCRIPTIONS,
    }
    args.meta_output.parent.mkdir(parents=True, exist_ok=True)
    args.meta_output.write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    print(
        f"周对齐曲线底表 {len(profiles)} 行；纳入 release {total_releases}："
        + "，".join(f"{kind} n={counts_by_kind[kind]}" for kind in RELEASE_TYPES)
    )
    print(f"与底表直接 groupby 重算最大绝对差：{audit_max_difference:.3e}（阈值 1e-12）")
    print(f"已写入 {args.profiles_output}")
    print(f"已写入 {args.meta_output}")
    print(f"已写入 {args.figure_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
