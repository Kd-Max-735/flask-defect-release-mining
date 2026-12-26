"""RQ3 发布类型异质性：最终分组周曲线与类型差值森林图（D7 R4）。

输入（入库真实产物）：
  data/processed/rq3_release_windows.csv          D3 真实主窗口底表（纳入 release × -8…+7）
  data/processed/rq3_type_contrasts.csv           D7 R3 三个两两 Δ 均值差与 95% CI

输出（入库）：
  figures/rq3_release_type_profiles.png          最终分组主图：组内 release 等权周曲线 + 95% CI 区间带
  figures/rq3_type_contrasts.png                 最终森林图：三个两两 Δ 均值差点估计 + 95% CI
  data/processed/rq3_release_type_profiles.csv   kind × week_offset 的点估计与区间底表（48 行）
  data/processed/rq3_release_type_profiles_meta.json 输入哈希、口径、列说明与审计

周对齐点估计是协议 §4.4 的辅助描述量：
``ȳ[g,k] = (1/n_g) * Σ_{r∈g} ratio[r,k]``，其中
``ratio = bug_count / baseline_weekly_bugs``（未提前舍入），``n_g`` 为该类型的
release 数；不是把原始 issue 计数或周数合池。区间带来自与主汇总/两两对比相同
seed、类型顺序和次数的主分层 release 级 bootstrap（按 kind 分层、类型内有放回
重采样 release，每次带整条 16 周曲线；seed ``20261216``，B=10,000，百分位
2.5%/97.5%）；``n_g=0/1`` 的退化按协议 §5.3 处理，不报假窄区间。

森林图直接读取 D7 R3 的 ``rq3_type_contrasts.csv``（主对比 = Δ̄_a − Δ̄_b）绘制，
保证图值逐行来自表；不计算 p 值，不写“显著”，所有区间仅作探索性不确定性
描述，不作因果解读。D7 R4 不再只是 D6 初稿；本模块的输出是 D7 最终两张主图。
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
from matplotlib.lines import Line2D  # noqa: E402
import pandas as pd  # noqa: E402

from analysis.common import PALETTE, footnote, setup  # noqa: E402
from analysis.release_types import RELEASE_TYPES  # noqa: E402
from analysis.release_windows import (  # noqa: E402
    EXPECTED_OFFSETS,
    attach_shared_kind,
    assert_event_windows_valid,
    read_rq2_event_windows,
)
from analysis.rq3_release_bootstrap import (  # noqa: E402
    BOOTSTRAP_SEED,
    CI_EMPTY_GROUP,
    CI_ESTIMABLE,
    CI_SINGLE_RELEASE,
    CONTRASTS,
    N_BOOTSTRAP,
    PROFILE_CI_COLUMNS,
    bootstrap_provenance,
    weekly_profiles_with_ci,
)
from scripts.config import FIGURES, PROCESSED, ROOT, bootstrap  # noqa: E402

DEFAULT_WINDOWS = PROCESSED / "rq3_release_windows.csv"
DEFAULT_PROFILES_OUTPUT = PROCESSED / "rq3_release_type_profiles.csv"
DEFAULT_PROFILES_META_OUTPUT = PROCESSED / "rq3_release_type_profiles_meta.json"
DEFAULT_FIGURE_OUTPUT = FIGURES / "rq3_release_type_profiles.png"
DEFAULT_CONTRASTS = PROCESSED / "rq3_type_contrasts.csv"
DEFAULT_FOREST_FIGURE_OUTPUT = FIGURES / "rq3_type_contrasts.png"

#: 与 analysis/02 的分类配色保持一致：major 红、minor 蓝、patch 绿。
KIND_COLORS = {"major": PALETTE[1], "minor": PALETTE[0], "patch": PALETTE[2]}
KIND_MARKERS = {"major": "o", "minor": "s", "patch": "^"}
KIND_ZORDER = {"major": 4, "minor": 3, "patch": 2}
FOREST_COLOR = "#2F4B7C"

COLUMN_DESCRIPTIONS = {
    "kind": "发布类型：major / minor / patch，固定顺序每类 16 行",
    "week_offset": "相对发布锚点的周偏移，-8…+7（主窗口 16 个 UTC 半开周桶）",
    "n_releases": "该类型的 release 数；在每个偏移行重复，不是周数或 issue 数",
    "mean_ratio": "该类型在该偏移上各 release ratio 的等权算术平均；空组为 NA",
    "ci_low": "该偏移上 release 等权平均 ratio 的百分位 95% CI 下端点（2.5% 分位）；不可估计时为 NA",
    "ci_high": "该偏移上 release 等权平均 ratio 的百分位 95% CI 上端点（97.5% 分位）；不可估计时为 NA",
    "ci_status": "estimable（n>=2，有限区间带）；single_release（n=1，点估计照报但 CI 为 NA，不画假窄区间带）；empty_group（n=0，点估计与 CI 均 NA）",
}

FOREST_REQUIRED_COLUMNS = (
    "contrast",
    "metric",
    "kind_a",
    "kind_b",
    "n_a",
    "n_b",
    "delta_a",
    "delta_b",
    "estimate",
    "ci_low",
    "ci_high",
    "ci_status",
    "ci_seed",
    "ci_n_bootstrap",
)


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


def audit_profile_intervals(profiles) -> int:
    """检查周曲线表列名、固定行序、退化状态与区间内部一致性，返回可估计区间带的组数。"""

    if tuple(profiles.columns) != PROFILE_CI_COLUMNS:
        raise ValueError("周曲线底表列顺序/列名与 D7 R4 契约不一致")
    if len(profiles) != len(RELEASE_TYPES) * len(EXPECTED_OFFSETS):
        raise ValueError(
            f"周曲线底表应恰有 {len(RELEASE_TYPES)} × {len(EXPECTED_OFFSETS)} = 48 行，"
            f"实际 {len(profiles)}"
        )
    if profiles["kind"].tolist() != [
        kind for kind in RELEASE_TYPES for _ in EXPECTED_OFFSETS
    ]:
        raise ValueError("周曲线底表必须按 major -> minor -> patch，各偏移 -8…+7 固定顺序")
    if profiles["week_offset"].tolist() != list(EXPECTED_OFFSETS) * len(RELEASE_TYPES):
        raise ValueError("周曲线底表 week_offset 顺序必须为每类 -8…+7 各一次")
    estimable_groups = 0
    for kind in RELEASE_TYPES:
        subset = profiles.loc[profiles["kind"] == kind]
        n_values = subset["n_releases"].unique().tolist()
        if len(n_values) != 1:
            raise ValueError(f"{kind} 的 n_releases 在各偏移行不一致：{n_values}")
        n_releases = int(n_values[0])
        expected_status = (
            CI_EMPTY_GROUP
            if n_releases == 0
            else CI_SINGLE_RELEASE
            if n_releases == 1
            else CI_ESTIMABLE
        )
        if not bool((subset["ci_status"] == expected_status).all()):
            raise ValueError(
                f"{kind} n={n_releases} 的 ci_status 应为 {expected_status}，"
                f"实际 {subset['ci_status'].unique().tolist()}"
            )
        for row in subset.itertuples(index=False):
            mean = float(row.mean_ratio)
            low = float(row.ci_low)
            high = float(row.ci_high)
            if expected_status == CI_ESTIMABLE:
                if not (math.isfinite(mean) and math.isfinite(low) and math.isfinite(high)):
                    raise ValueError(
                        f"{kind} 偏移 {row.week_offset} 标记 estimable 但点估计/区间非有限"
                    )
                if low > high:
                    raise ValueError(
                        f"{kind} 偏移 {row.week_offset} CI 端点反转：{low!r} > {high!r}"
                    )
            elif expected_status == CI_SINGLE_RELEASE:
                if not math.isfinite(mean):
                    raise ValueError(f"{kind} 偏移 {row.week_offset} 单例组点估计应为有限值")
                if not (math.isnan(low) and math.isnan(high)):
                    raise ValueError(
                        f"{kind} 偏移 {row.week_offset} 单例组 CI 必须为 NA（不得报假窄区间）"
                    )
            else:
                if not (math.isnan(mean) and math.isnan(low) and math.isnan(high)):
                    raise ValueError(
                        f"{kind} 偏移 {row.week_offset} 空组点估计与 CI 必须全部为 NA"
                    )
        if expected_status == CI_ESTIMABLE:
            estimable_groups += 1
    return estimable_groups


def load_contrasts_for_forest(contrasts_path: Path):
    """读取 D7 R3 对比表并校验结构/方向/状态，森林图只从这张表取数值。"""

    try:
        contrasts = pd.read_csv(contrasts_path, encoding="utf-8-sig")
    except Exception as exc:  # noqa: BLE001 - 原样回报读取错误
        raise ValueError(f"无法读取 D7 R3 对比表 {contrasts_path}：{exc}") from exc
    missing = [column for column in FOREST_REQUIRED_COLUMNS if column not in contrasts.columns]
    if missing:
        raise ValueError(f"D7 R3 对比表缺少森林图所需列：{missing}")
    expected_labels = [f"{kind_a}-{kind_b}" for kind_a, kind_b in CONTRASTS]
    if contrasts["contrast"].tolist() != expected_labels:
        raise ValueError(
            f"对比表行必须固定为 {expected_labels}，实际 {contrasts['contrast'].tolist()}"
        )
    if not bool((contrasts["metric"] == "delta").all()):
        raise ValueError("对比表 metric 必须固定为 delta（主对比是 Δ 的组间差）")
    if not bool((contrasts["ci_seed"] == BOOTSTRAP_SEED).all()):
        raise ValueError(f"对比表 ci_seed 必须固定为 {BOOTSTRAP_SEED}")
    if not bool((contrasts["ci_n_bootstrap"] == N_BOOTSTRAP).all()):
        raise ValueError(f"对比表 ci_n_bootstrap 必须固定为 {N_BOOTSTRAP}")
    for row in contrasts.itertuples(index=False):
        expected_kinds = row.contrast.split("-")
        if str(row.kind_a) != expected_kinds[0] or str(row.kind_b) != expected_kinds[1]:
            raise ValueError(f"{row.contrast} 的 kind_a/kind_b 与标签方向不一致")
        n_a = int(row.n_a)
        n_b = int(row.n_b)
        status = str(row.ci_status)
        low = float(row.ci_low)
        high = float(row.ci_high)
        estimate = float(row.estimate)
        if n_a >= 1 and n_b >= 1:
            if not math.isfinite(estimate):
                raise ValueError(f"{row.contrast} 两组均非空但 estimate 非有限")
            if abs(estimate - (float(row.delta_a) - float(row.delta_b))) > 1e-8:
                raise ValueError(f"{row.contrast} estimate != delta_a − delta_b")
        if n_a >= 2 and n_b >= 2:
            if status != CI_ESTIMABLE:
                raise ValueError(f"{row.contrast} 两组 n>=2，ci_status 应为 estimable")
            if not (math.isfinite(low) and math.isfinite(high)) or low > high:
                raise ValueError(f"{row.contrast} CI 非有限或端点反转")
        else:
            if status not in (CI_SINGLE_RELEASE, CI_EMPTY_GROUP):
                raise ValueError(f"{row.contrast} 退化组 ci_status 非法：{status!r}")
            if not (math.isnan(low) and math.isnan(high)):
                raise ValueError(f"{row.contrast} 退化组 CI 必须为 NA")
    return contrasts


def render_profiles_figure(
    profiles,
    output_path: Path,
    *,
    counts_by_kind: dict[str, int],
    total_releases: int,
    low_baseline_releases: int,
    snapshot_sha256: str,
) -> Path:
    """绘制最终三型周曲线：release 等权均值折线 + 百分位 95% bootstrap 区间带。"""

    setup()
    fig, ax = plt.subplots(figsize=(12.8, 8.0))

    for kind in RELEASE_TYPES:
        subset = profiles.loc[profiles["kind"] == kind].sort_values("week_offset")
        finite = subset["mean_ratio"].notna()
        if not bool(finite.any()):
            continue
        n_releases = int(subset["n_releases"].iloc[0])
        color = KIND_COLORS[kind]
        band_mask = finite & subset["ci_low"].notna() & subset["ci_high"].notna()
        if bool(band_mask.any()):
            ax.fill_between(
                subset.loc[band_mask, "week_offset"].astype(float),
                subset.loc[band_mask, "ci_low"].astype(float),
                subset.loc[band_mask, "ci_high"].astype(float),
                color=color,
                alpha=0.18,
                linewidth=0,
                zorder=1,
            )
        ax.plot(
            subset.loc[finite, "week_offset"],
            subset.loc[finite, "mean_ratio"],
            color=color,
            marker=KIND_MARKERS[kind],
            markersize=4.8,
            linewidth=2.0,
            zorder=KIND_ZORDER[kind],
            label=f"{kind}（n={n_releases} 个 release；阴影=95% CI）",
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
    ci_values = profiles[["ci_low", "ci_high"]].stack().dropna()
    upper = max(
        float(finite_values.max()) if not finite_values.empty else 1.0,
        float(ci_values.max()) if not ci_values.empty else 1.0,
        1.0,
    )
    ax.set_ylim(bottom=0.0, top=upper * 1.12 + 0.25)
    ax.set_xlim(min(EXPECTED_OFFSETS) - 0.4, max(EXPECTED_OFFSETS) + 0.4)
    ax.set_xticks(list(EXPECTED_OFFSETS))
    ax.set_xlabel("相对发布锚点的周偏移（UTC 周桶；0 = 发布当周，主窗口 -8…+7 共 16 桶）")
    ax.set_ylabel("组内 release 等权平均 ratio（该周缺陷 issue 数 ÷ 基线周均缺陷数）")
    ax.set_title(
        "RQ3 发布类型异质性：三类发布的周对齐缺陷上报曲线（探索性）\n"
        "点为组内 release 等权均值 · 阴影为百分位 95% 分层 release 级 bootstrap 区间",
        fontsize=12.8,
        pad=12,
    )
    ax.legend(loc="upper right", frameon=True, framealpha=0.92, fontsize=8.8)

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
                "区间带：每个 kind × 偏移上，组内 release 等权平均 ratio 的 2.5%/97.5% 百分位 95% CI；按 kind 分层、"
                "类型内有放回重采样 release（每次带整条 16 周曲线），B = 10,000，seed = 20261216，PCG64，numpy.quantile linear；"
                "与主汇总/两两对比使用同一 seed 与抽样顺序。",
                "探索性辅助描述：周曲线区间带不是主对比（主对比 = D7 R3 的两两 Δ 均值差），不宣称显著或因果；"
                "release 级重采样未修复窗口重叠/时间依赖。"
                f"低基线 {low_baseline_releases}/{total_releases} 的 release 仍保留在主分析。"
                f"输入快照：rq3_release_windows.csv（SHA-256 {snapshot_sha256[:12]}…）；底表：rq3_release_type_profiles.csv。",
            ]
        ),
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path)
    plt.close(fig)
    return output_path


def render_forest_figure(
    contrasts,
    output_path: Path,
    *,
    counts_by_kind: dict[str, int],
    total_releases: int,
    snapshot_sha256: str,
) -> Path:
    """绘制类型差值森林图：点为原始样本 Δ̄ 组间差，横线为同一套 bootstrap 95% CI。"""

    setup()
    fig, ax = plt.subplots(figsize=(12.6, 6.2))
    fig.subplots_adjust(bottom=0.20)
    rows = list(contrasts.itertuples(index=False))
    positions = list(range(len(rows)))

    values = [0.0]
    for row in rows:
        if math.isfinite(float(row.estimate)):
            values.append(float(row.estimate))
        if str(row.ci_status) == CI_ESTIMABLE:
            values.extend([float(row.ci_low), float(row.ci_high)])
    x_min = min(values)
    x_max = max(values)
    span = max(x_max - x_min, 0.1)
    pad = span * 0.10
    ax.set_xlim(x_min - pad, x_max + pad)

    labels: list[str] = []
    for y, row in zip(positions, rows, strict=True):
        labels.append(
            f"{row.kind_a} − {row.kind_b}（n={int(row.n_a)} vs {int(row.n_b)}）"
        )
        estimate = float(row.estimate)
        status = str(row.ci_status)
        if status == CI_ESTIMABLE:
            low = float(row.ci_low)
            high = float(row.ci_high)
            ax.errorbar(
                estimate,
                y,
                xerr=[[estimate - low], [high - estimate]],
                fmt="o",
                color=FOREST_COLOR,
                ecolor=FOREST_COLOR,
                elinewidth=1.8,
                capsize=5,
                capthick=1.6,
                markersize=8.2,
                zorder=3,
            )
            text = f"{estimate:+.3f}   95% CI [{low:+.3f}, {high:+.3f}]"
            anchor_x = high
        else:
            if math.isfinite(estimate):
                ax.plot(estimate, y, marker="o", color=FOREST_COLOR, markersize=8.2, zorder=3)
            text = f"{estimate:+.3f}   CI 不可估计（{status}）" if math.isfinite(estimate) else (
                f"NA   CI 不可估计（{status}）"
            )
            anchor_x = estimate if math.isfinite(estimate) else 0.0
        ax.annotate(
            text,
            xy=(anchor_x, y),
            xytext=(10, 0),
            textcoords="offset points",
            va="center",
            ha="left",
            fontsize=9.2,
            color="#333333",
            zorder=4,
        )

    ax.axvline(0.0, color="#555555", linewidth=1.1, linestyle="--", zorder=1)
    ax.set_yticks(positions)
    ax.set_yticklabels(labels, fontsize=10.2)
    ax.set_ylim(len(rows) - 0.5, -0.6)
    ax.set_xlabel("Δ 均值差（前者 − 后者；单位：相对基线周均缺陷上报量的比值差）")
    ax.set_title(
        "RQ3 发布类型异质性：类型间 Δ 均值差（前者 − 后者）与 95% 区间\n"
        "探索性 · 点为原始完整样本的组内 Δ 均值差 · 横线为百分位 95% 分层 release 级 bootstrap CI",
        fontsize=12.6,
        pad=12,
    )
    handles = [
        Line2D(
            [0],
            [0],
            color=FOREST_COLOR,
            marker="o",
            markersize=7.5,
            linewidth=1.8,
            label="点估计与百分位 95% CI",
        ),
        Line2D(
            [0],
            [0],
            color="#555555",
            linewidth=1.1,
            linestyle="--",
            label="无差异（0）",
        ),
    ]
    ax.legend(handles=handles, loc="lower left", frameon=True, framealpha=0.92, fontsize=8.6)

    counts_text = "、".join(
        f"{kind} n={counts_by_kind.get(kind, 0)}" for kind in RELEASE_TYPES
    )
    footnote(
        ax,
        "\n".join(
            [
                "单位与口径：Δ_r = Post_r − Pre_r = 发布后 8 周 ratio 均值 − 发布前 8 周 ratio 均值；"
                "ratio = bug_count ÷ baseline_weekly_bugs（基线 -26…-9 共 18 周周均，计算不舍入）。"
                "主对比 = 两组 Δ 均值之差（前者减后者），不是 Post 的组间差。",
                f"样本：2015-01-01 起主分析纳入的 {total_releases} 个正式 release（{counts_text}）；"
                "每组 n 为 release 数，不是周数或 issue 数；点为原始完整样本的组内 Δ 均值差。",
                "区间：同一套按 kind 分层、类型内有放回重采样 release（每次带完整 Pre/Post/Δ 三元组）的 bootstrap；"
                "B = 10,000，seed = 20261216，PCG64，2.5%/97.5% 百分位（numpy.quantile linear）。与组内 CI 为同一套重采样。",
                "探索性描述：区间跨 0 不代表‘无影响’，不跨 0 也不等于确认性显著；不宣称因果。"
                "窗口重叠与低基线样本保留在主分析，未按结果增删对比。"
                f"来源：rq3_type_contrasts.csv（输入窗口快照 SHA-256 {snapshot_sha256[:12]}…）。",
            ]
        ),
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path)
    plt.close(fig)
    return output_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="RQ3 最终分组周曲线与类型差值森林图（D7 R4）")
    parser.add_argument("--windows", type=Path, default=DEFAULT_WINDOWS)
    parser.add_argument("--profiles-output", type=Path, default=DEFAULT_PROFILES_OUTPUT)
    parser.add_argument("--meta-output", type=Path, default=DEFAULT_PROFILES_META_OUTPUT)
    parser.add_argument("--figure-output", type=Path, default=DEFAULT_FIGURE_OUTPUT)
    parser.add_argument("--contrasts", type=Path, default=DEFAULT_CONTRASTS)
    parser.add_argument(
        "--forest-figure-output", type=Path, default=DEFAULT_FOREST_FIGURE_OUTPUT
    )
    args = parser.parse_args(argv)

    bootstrap()
    if not args.windows.exists():
        raise SystemExit(
            f"缺少 D3 窗口底表 {args.windows}，D7 R4 需要真实底表；不能用示例数代替"
        )
    if not args.contrasts.exists():
        raise SystemExit(
            f"缺少 D7 R3 对比表 {args.contrasts}；请先运行 python -m scripts.build_rq3_type_contrasts"
        )

    try:
        windows = load_validated_windows(args.windows)
        profiles = weekly_profiles_with_ci(windows)
        audit_max_difference = audit_profiles_against_windows(profiles, windows)
        estimable_groups = audit_profile_intervals(profiles)
        contrasts = load_contrasts_for_forest(args.contrasts)
    except ValueError as exc:
        raise SystemExit(f"最终主图计算/读取失败：{exc}") from exc

    counts_by_kind = {
        kind: int(windows.loc[windows["kind"] == kind, "tag"].nunique())
        for kind in RELEASE_TYPES
    }
    total_releases = int(windows["tag"].nunique())
    low_baseline_releases = int(
        windows.drop_duplicates("tag")["baseline_weekly_bugs"].lt(1.0).sum()
    )
    if int(profiles["n_releases"].sum()) != total_releases * len(EXPECTED_OFFSETS):
        raise SystemExit(
            "周对齐曲线的 n_releases 合计与底表 release 数 × 16 不一致，停止写出"
        )
    snapshot_sha256 = _sha256(args.windows)

    args.profiles_output.parent.mkdir(parents=True, exist_ok=True)
    profiles.loc[:, list(PROFILE_CI_COLUMNS)].to_csv(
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
        low_baseline_releases=low_baseline_releases,
        snapshot_sha256=snapshot_sha256,
    )
    render_forest_figure(
        contrasts,
        args.forest_figure_output,
        counts_by_kind=counts_by_kind,
        total_releases=total_releases,
        snapshot_sha256=snapshot_sha256,
    )

    finite = profiles["mean_ratio"].dropna()
    finite_low = profiles["ci_low"].dropna()
    finite_high = profiles["ci_high"].dropna()
    metadata: dict[str, object] = {
        "table": "rq3_release_type_profiles",
        "stage": "D7 R4",
        "status": "exploratory_95ci",
        "descriptive_only": False,
        "exploratory_only": True,
        "contains_intervals": True,
        "contains_contrasts": False,
        "inference_status": "exploratory_not_causal",
        "description": (
            "RQ3 D7 R4 最终分组周曲线的数据底表：三型周对齐 ratio 的 release 等权点估计，"
            "以及每个 kind × week_offset 的百分位 95% CI 区间带（同一套主分层 release 级 "
            "bootstrap）。同入口输出最终分组主图 figures/rq3_release_type_profiles.png 与"
            "类型差值森林图 figures/rq3_type_contrasts.png（森林图直接读取 D7 R3 对比表）。"
            "仅为探索性描述，不宣称显著或因果。"
        ),
        "protocol_version": "v1.3",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "generator": "python analysis/03_release_type_compare.py（等价：python -m analysis.03_release_type_compare）",
        "functions": {
            "weekly_profiles_with_ci": "analysis.rq3_release_bootstrap:weekly_profiles_with_ci",
            "weekly_ratio_profiles": "analysis.rq3_release_metrics:weekly_ratio_profiles",
            "stratified_bootstrap": "analysis.rq3_release_bootstrap:stratified_bootstrap",
        },
        "inputs": {
            "release_windows": {
                "path": _display_path(args.windows),
                "sha256": snapshot_sha256,
                "bytes": args.windows.stat().st_size,
                "rows": int(len(windows)),
                "releases": total_releases,
            },
            "type_contrasts": {
                "path": _display_path(args.contrasts),
                "sha256": _sha256(args.contrasts),
                "bytes": args.contrasts.stat().st_size,
                "rows": int(len(contrasts)),
                "note": "D7 R3 主对比表；森林图逐行用其 estimate/ci_low/ci_high/n/kind 绘制，保证图值对表。",
            },
        },
        "bootstrap": {
            **bootstrap_provenance(),
            "unit": "release（每个被抽中的 release 带整条 16 周 ratio 曲线）",
            "stratification": "kind（major / minor / patch）；类型间不混抽",
            "group_order": list(RELEASE_TYPES),
            "within_group_order": "release_date（UTC 升序），tag（升序）；该顺序与 D7 R2/R3 的 release 级 bootstrap 一致",
            "sampling": "每个第 b 次重采样依次对每个非空类型 g 抽 n_g 个位置索引，rng.integers(0, n_g, size=n_g)",
            "same_seed_as_summary_and_contrasts": True,
            "degenerate": {
                "n_g=0": "不抽样；mean_ratio 与 ci_low/ci_high 均 NA；ci_status=empty_group",
                "n_g=1": "点估计照报；不画区间带，CI 记 NA（single_release）；不报 [x,x] 假窄区间",
                "n_g>=2": "对每次重采样的组内 release 等权均值取 2.5%/97.5% 经验分位数，照实报端点",
            },
        },
        "method": {
            "profile": "ȳ[g,k] = (1/n_g) × Σ_{r∈g} ratio[r,k]，k = -8…+7",
            "ratio": "ratio[r,k] = bug_count[r,k] / baseline_weekly_bugs[r]；用计数与基线重新相除、计算前不舍入，不直接用存储的 3 位小数列。",
            "n_definition": "n_releases 为该类型 release 数，在每个偏移行重复；不按周数或 issue 数加权。",
            "empty_group": "某类型 n=0 时点估计/区间均 NA，仍保留该类型 × 偏移行，不插值。",
            "ordering": "kind 固定 major → minor → patch；week_offset 固定 -8 → +7；共 48 行。",
            "rounding": "CSV 浮点列写出 10 位小数；计算与审计使用未舍入值。",
            "intervals": (
                "每个 kind × 偏移的组内 release 等权平均 ratio 的百分位 95% CI：按 kind 分层、"
                "类型内有放回重采样 release（每次带整条 16 周曲线，保留周间依赖），"
                "B=10,000，seed=20261216，PCG64，2.5%/97.5% 分位（numpy.quantile linear）；"
                "与 D7 R2 组内 CI、D7 R3 差值 CI 使用同一 seed、类型顺序与次数。"
            ),
            "forest_plot": "直接读取 D7 R3 rq3_type_contrasts.csv 的 estimate、ci_low、ci_high、n_a/n_b；不重算、不改写表值。",
            "no_p_values": "不计算 p 值、不做普通周级 t 检验、不写“显著”；区间只是探索性不确定性描述。",
        },
        "summary": {
            "rows": int(len(profiles)),
            "total_releases": total_releases,
            "counts_by_kind": counts_by_kind,
            "estimable_interval_groups": estimable_groups,
            "all_three_bands_estimable": estimable_groups == len(RELEASE_TYPES),
            "min_mean_ratio": float(finite.min()) if not finite.empty else None,
            "max_mean_ratio": float(finite.max()) if not finite.empty else None,
            "min_ci_low": float(finite_low.min()) if not finite_low.empty else None,
            "max_ci_high": float(finite_high.max()) if not finite_high.empty else None,
            "audit_max_abs_difference_vs_windows": audit_max_difference,
            "audit_rule": "直接由窗口底表按 kind × week_offset groupby 求 mean(ratio)，最大绝对差须 ≤ 1e-12。",
            "interval_audit_rule": (
                "estimable 组各偏移点估计/CI 端点有限且 ci_low<=ci_high；single_release/empty_group "
                "的 CI 必须全为 NA；固定 48 行、kind/offset 顺序与 n 一致。"
            ),
            "figures": {
                "profiles": _display_path(args.figure_output),
                "contrasts_forest": _display_path(args.forest_figure_output),
            },
            "contrast_table": _display_path(args.contrasts),
            "contrast_rows": int(len(contrasts)),
        },
        "columns": COLUMN_DESCRIPTIONS,
    }
    args.meta_output.parent.mkdir(parents=True, exist_ok=True)
    args.meta_output.write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    print(
        f"最终周曲线底表 {len(profiles)} 行；纳入 release {total_releases}："
        + "，".join(f"{kind} n={counts_by_kind[kind]}" for kind in RELEASE_TYPES)
    )
    print(
        f"与底表直接 groupby 重算最大绝对差：{audit_max_difference:.3e}（阈值 1e-12）；"
        f"可估计区间带的组数：{estimable_groups}/3"
    )
    print(
        f"森林图读取 {len(contrasts)} 行对比表（全部来自 D7 R3 rq3_type_contrasts.csv）"
    )
    print(f"已写入 {args.profiles_output}")
    print(f"已写入 {args.meta_output}")
    print(f"已写入 {args.figure_output}")
    print(f"已写入 {args.forest_figure_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
