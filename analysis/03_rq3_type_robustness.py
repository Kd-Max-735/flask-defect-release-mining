"""RQ3 D8 稳健性方向对照图（R1–R5 与主口径并列）。

输入（入库真实产物）：
  data/processed/rq3_type_robustness.csv       D8 R4 最终预设稳健性汇总长表（42 行）

输出（入库）：
  figures/rq3_type_robustness.png              2×3 方向对照图：
        上排三个主对比（major−minor、major−patch、minor−patch）在各情景的
        点估计与百分位 95% bootstrap CI（R1 为替代量 Δ 中位数差）；
        下排三个类型内 Δ 在各情景的点估计与 95% CI（R1 为中位数）。
        点旁 n 是 release 数（group 为该组 n；contrast 为 n_a/n_b）；
        CI 不可估计（n=1 的 single_release 或 n=0 的 empty_group）用空心点并标 CI NA。

本脚本只读最终长表绘图，不重新计算、不新增口径、不修改任何表值；数值逐点取自
`rq3_type_robustness.csv`。探索性方向对照，不计算 p 值、不写“显著”，main 只作参考、
R1–R5 均不替换主口径。
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
import pandas as pd  # noqa: E402

from analysis.common import PALETTE, footnote, setup  # noqa: E402
from analysis.release_types import RELEASE_TYPES  # noqa: E402
from analysis.rq3_release_bootstrap import CONTRASTS  # noqa: E402
from analysis.rq3_type_robustness import SCENARIO_ORDER  # noqa: E402
from scripts.config import FIGURES, PROCESSED  # noqa: E402

DEFAULT_TABLE = PROCESSED / "rq3_type_robustness.csv"
DEFAULT_FIGURE = FIGURES / "rq3_type_robustness.png"

KIND_COLORS = {"major": PALETTE[1], "minor": PALETTE[0], "patch": PALETTE[2]}
CONTRAST_COLOR = "#2F4B7C"
SCENARIO_TICKS = [
    "main\n(主口径)",
    "R1\n中位数",
    "R2-13\n基线13周",
    "R2-52\n基线52周",
    "R3\n排除低基线",
    "R4\n贪心非重叠",
    "R5\n旧分类",
]
REQUIRED_COLUMNS = (
    "scenario",
    "row_type",
    "estimator",
    "classification",
    "kind",
    "contrast",
    "n_releases",
    "n_a",
    "n_b",
    "delta",
    "delta_ci_low",
    "delta_ci_high",
    "estimate",
    "ci_low",
    "ci_high",
    "ci_status",
    "ci_seed",
    "ci_n_bootstrap",
    "is_primary_design",
    "replaces_main",
)


def _finite(value: object) -> bool:
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def validate_table(table: pd.DataFrame) -> None:
    missing = [column for column in REQUIRED_COLUMNS if column not in table.columns]
    if missing:
        raise ValueError(f"最终稳健性长表缺少绘图必需列：{missing}")
    if table["scenario"].drop_duplicates().tolist() != list(SCENARIO_ORDER):
        raise ValueError("稳健性长表情景顺序必须为 main → R1 → R2-13 → R2-52 → R3 → R4 → R5")
    for scenario in SCENARIO_ORDER:
        subset = table.loc[table["scenario"] == scenario]
        groups = subset.loc[subset["row_type"] == "group"]
        contrasts = subset.loc[subset["row_type"] == "contrast"]
        if groups["kind"].tolist() != list(RELEASE_TYPES):
            raise ValueError(f"{scenario} 的 group 行必须为 major → minor → patch")
        if contrasts["contrast"].tolist() != [
            f"{kind_a}-{kind_b}" for kind_a, kind_b in CONTRASTS
        ]:
            raise ValueError(f"{scenario} 的 contrast 行顺序异常")
    if not bool(table["replaces_main"].astype(str).str.lower().eq("false").all()):
        raise ValueError("图中任何情景都不应替换主口径（replaces_main 必须全 False）")


def _panel_limits(values: list[float]) -> tuple[float, float]:
    finite = [value for value in values if _finite(value)]
    low = min([0.0, *finite])
    high = max([0.0, *finite])
    span = max(high - low, 0.2)
    return low - span * 0.17, high + span * 0.23


def _style_axis(ax, *, title: str, color: str, values: list[float]) -> None:
    ax.axvspan(-0.45, 0.45, color="#E9EDF2", alpha=0.55, zorder=0)
    ax.axvline(0.5, color="#9AA3AD", linewidth=0.8, linestyle=":", zorder=1)
    ax.axhline(0.0, color="#555555", linewidth=1.1, linestyle="--", zorder=1)
    ax.set_xlim(-0.55, len(SCENARIO_ORDER) - 0.45)
    ax.set_xticks(range(len(SCENARIO_ORDER)))
    ax.set_xticklabels(SCENARIO_TICKS, fontsize=8.2)
    ax.set_title(title, fontsize=10.8, pad=8, color=color)
    lower, upper = _panel_limits(values)
    ax.set_ylim(lower, upper)
    ax.grid(axis="x", alpha=0.0)
    ax.tick_params(axis="y", labelsize=8.4)


def render_robustness_figure(table: pd.DataFrame, output_path: Path) -> Path:
    """读取最终长表绘制 2×3 方向对照图；返回输出路径。"""

    validate_table(table)
    setup()
    fig, axes = plt.subplots(2, 3, figsize=(18.8, 11.6))
    fig.subplots_adjust(left=0.055, right=0.985, top=0.865, bottom=0.20, hspace=0.62, wspace=0.25)

    # 上排：三个预设主对比方向（R1 为 Δ 中位数差替代量）。
    for column, (kind_a, kind_b) in enumerate(CONTRASTS):
        ax = axes[0, column]
        name = f"{kind_a}-{kind_b}"
        subset = (
            table.loc[(table["row_type"] == "contrast") & (table["contrast"] == name)]
            .set_index("scenario")
            .loc[list(SCENARIO_ORDER)]
        )
        values: list[float] = []
        for x, scenario in enumerate(SCENARIO_ORDER):
            row = subset.loc[scenario]
            estimate = float(row["estimate"])
            if not _finite(estimate):
                continue
            values.append(estimate)
            status = str(row["ci_status"])
            n_text = f"n={int(row['n_a'])}/{int(row['n_b'])}"
            if status == "estimable":
                low, high = float(row["ci_low"]), float(row["ci_high"])
                values.extend([low, high])
                ax.errorbar(
                    x,
                    estimate,
                    yerr=[[estimate - low], [high - estimate]],
                    fmt="o",
                    color=CONTRAST_COLOR,
                    ecolor=CONTRAST_COLOR,
                    elinewidth=1.7,
                    capsize=4.5,
                    capthick=1.4,
                    markersize=6.6,
                    zorder=3,
                )
                ax.annotate(
                    n_text,
                    xy=(x, high),
                    xytext=(0, 4),
                    textcoords="offset points",
                    ha="center",
                    va="bottom",
                    fontsize=7.4,
                    color="#4A4A4A",
                    zorder=4,
                )
            else:
                ax.plot(
                    x,
                    estimate,
                    marker="o",
                    markerfacecolor="white",
                    markeredgecolor=CONTRAST_COLOR,
                    markeredgewidth=1.6,
                    markersize=6.6,
                    linestyle="none",
                    zorder=3,
                )
                ax.annotate(
                    f"{n_text}\nCI NA",
                    xy=(x, estimate),
                    xytext=(0, 8),
                    textcoords="offset points",
                    ha="center",
                    va="bottom",
                    fontsize=7.3,
                    color="#6A6A6A",
                    zorder=4,
                )
        title_suffix = "（R1 为 Δ 中位数差·替代量）" if column == 0 else ""
        _style_axis(
            ax,
            title=f"主对比 {kind_a} − {kind_b}：Δ 差值方向{title_suffix}",
            color=CONTRAST_COLOR,
            values=values,
        )

    # 下排：三个类型的组内 Δ 方向（R1 为中位数汇总）。
    for column, kind in enumerate(RELEASE_TYPES):
        ax = axes[1, column]
        subset = (
            table.loc[(table["row_type"] == "group") & (table["kind"] == kind)]
            .set_index("scenario")
            .loc[list(SCENARIO_ORDER)]
        )
        values = []
        for x, scenario in enumerate(SCENARIO_ORDER):
            row = subset.loc[scenario]
            delta = float(row["delta"])
            n_text = f"n={int(row['n_releases'])}"
            if not _finite(delta):
                ax.annotate(
                    f"{n_text}\n缺失",
                    xy=(x, 0),
                    xytext=(0, 8),
                    textcoords="offset points",
                    ha="center",
                    fontsize=7.3,
                    color="#6A6A6A",
                )
                continue
            values.append(delta)
            status = str(row["ci_status"])
            color = KIND_COLORS[kind]
            if status == "estimable":
                low, high = float(row["delta_ci_low"]), float(row["delta_ci_high"])
                values.extend([low, high])
                ax.errorbar(
                    x,
                    delta,
                    yerr=[[delta - low], [high - delta]],
                    fmt="o",
                    color=color,
                    ecolor=color,
                    elinewidth=1.7,
                    capsize=4.5,
                    capthick=1.4,
                    markersize=6.6,
                    zorder=3,
                )
                ax.annotate(
                    n_text,
                    xy=(x, high),
                    xytext=(0, 4),
                    textcoords="offset points",
                    ha="center",
                    va="bottom",
                    fontsize=7.4,
                    color="#4A4A4A",
                    zorder=4,
                )
            else:
                ax.plot(
                    x,
                    delta,
                    marker="o",
                    markerfacecolor="white",
                    markeredgecolor=color,
                    markeredgewidth=1.6,
                    markersize=6.6,
                    linestyle="none",
                    zorder=3,
                )
                ax.annotate(
                    f"{n_text}\nCI NA",
                    xy=(x, delta),
                    xytext=(0, 8),
                    textcoords="offset points",
                    ha="center",
                    va="bottom",
                    fontsize=7.3,
                    color="#6A6A6A",
                    zorder=4,
                )
        _style_axis(
            ax,
            title=f"组内 Δ：{kind}（main/R2–R5 均值，R1 中位数）",
            color=KIND_COLORS[kind],
            values=values,
        )

    for row_index in (0, 1):
        axes[row_index, 0].set_ylabel("Δ 或 Δ 差值（比值差单位；0 = 无变化）", fontsize=9.2)
    for column in range(3):
        axes[1, column].set_xlabel("预设稳健性情景（按协议固定顺序；main 为主口径参考）", fontsize=9.2)

    fig.suptitle(
        "RQ3 发布类型异质性：D8 预设稳健性 R1–R5 方向对照（探索性）\n"
        "点为原始样本点估计 · 误差线为百分位 95% 分层 release 级 bootstrap CI · 空心点=CI 不可估计",
        fontsize=14.2,
        y=0.975,
    )
    handles = [
        Line2D(
            [0],
            [0],
            color=CONTRAST_COLOR,
            marker="o",
            markersize=6.6,
            linewidth=1.7,
            label="点估计 + 百分位 95% CI（可估计）",
        ),
        Line2D(
            [0],
            [0],
            color=CONTRAST_COLOR,
            marker="o",
            markerfacecolor="white",
            markeredgewidth=1.6,
            markersize=6.6,
            linewidth=0,
            label="点估计（CI NA：single_release / empty_group）",
        ),
        Line2D([0], [0], color="#555555", linewidth=1.1, linestyle="--", label="无变化（0）"),
        Line2D([0], [0], color="#9AA3AD", linewidth=0.8, linestyle=":", label="main 参考 / 预设情景分界"),
    ]
    fig.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, 0.935), ncol=4, frameon=False, fontsize=9.0)

    kind_counts = {}
    for scenario in SCENARIO_ORDER:
        subset = table.loc[(table["scenario"] == scenario) & (table["row_type"] == "group")]
        counts = "/".join(str(int(subset.loc[subset["kind"] == kind, "n_releases"].iloc[0])) for kind in RELEASE_TYPES)
        kind_counts[scenario] = counts
    short_names = {
        "main": "main",
        "R1_median": "R1",
        "R2_baseline_13": "R2-13",
        "R2_baseline_52": "R2-52",
        "R3_baseline_ge_1": "R3",
        "R4_greedy_nonoverlap": "R4",
        "R5_legacy_kind": "R5",
    }
    scenario_line = "、".join(
        f"{short_names[scenario]}（{kind_counts[scenario]}；共 {int(table.loc[(table['scenario'] == scenario) & (table['row_type'] == 'group'), 'n_releases'].sum())}）"
        for scenario in SCENARIO_ORDER
    )
    minor_patch = table.loc[
        (table["row_type"] == "contrast") & (table["contrast"] == "minor-patch")
    ].set_index("scenario")
    above_zero = [
        scenario
        for scenario in SCENARIO_ORDER
        if str(minor_patch.loc[scenario, "ci_vs_zero"]) == "excludes_zero_positive"
    ]
    crosses_zero = [
        scenario
        for scenario in SCENARIO_ORDER
        if str(minor_patch.loc[scenario, "ci_vs_zero"]) == "includes_zero"
    ]
    direction_reading = (
        f"minor−patch 的 CI 在 {'、'.join(short_names[item] for item in above_zero)} 位于 0 上方，"
        f"在 {'、'.join(short_names[item] for item in crosses_zero)} 跨 0"
    )
    footnote(
        axes[0, 0],
        "\n".join(
            [
                "单位与口径：Δ_r = Post_r − Pre_r（发布后 8 周 ratio 均值 − 发布前 8 周 ratio 均值）；ratio = 该周 bug_count ÷ baseline_weekly_bugs。",
                "上排：两两 Δ 差值（前者 − 后者；R1 为 Δ 中位数差，是替代量非主对比）；下排：类型内 Δ。main 为主口径参考：release 等权均值、共享分类、主基线 -26…-9（18 桶）、44 个 release。",
                "n 是 release 数（group 标该组 n；contrast 标 n_a/n_b），不是周数或 issue 数。各情景实际 n（major/minor/patch；共 n）：",
                "　" + scenario_line + "。",
                "情景定义：R1 类型内中位数替代均值（逐 release 指标不变，每次重采样重算中位数；n 与 main 同为 44，对比为 Δ 中位数差）。",
                "R2-13/R2-52 按 P3 可执行解释回看 13/52 周再剔除事件窗 → 有效基线 -13…-9（5 桶，分母 5）/ -52…-9（44 桶，分母 44）；从冻结 issues 重点算基线并按 L 重新纳入。",
                "　R2-13 排除 4 个零基线 tag：0.11、0.11.1、3.0.1、3.1.2；R2-52 纳入全部 44 个。",
                "R3 从 main 纳入集合严格排除主基线周均 <1（=1 保留；只筛 release 不重算指标），剩 16；R4 采用 D4 预定义贪心非重叠子集",
                "　（按 anchor UTC 升序、tag 升序，只接受与全部已接受窗口无正时长相交者；44 中 41 个有重叠=93.18%；选中 16，不按类型分别贪心）。",
                "R5 仅在 main 样本上把 kind 换为冻结旧 release_kind（两段式 x.y (y>0) 旧判 patch；0.11、0.12 由 minor→patch）；旧分类 n=3/5/36，周计数、基线、ratio、Pre/Post/Δ 不变。",
                "区间：每情景独立重建 PCG64(20261216)、B=10,000，按 kind 分层、类型内有放回抽 n_g 个 release 的完整 (Pre,Post,Δ) 三元组；2.5%/97.5% 百分位（numpy.quantile linear），组内与差值同一批 draws。",
                "n_g=1 或 0 时 CI NA（空心点）：R3/R4 的 major 均仅 n=1，故涉及 major 的组内/对比 CI 不可估计。",
                "读法：R1–R5 为看数据前预设的稳健性检查，全部如实并列，主口径未被替换；不计算 p 值、不宣称确认性显著或因果；CI 跨 0 不等于无影响/无差异。",
                f"点估计方向同为正面不等于稳健：{direction_reading}，且 major 相关对比区间宽/不可估计。",
                "数值逐点来源：data/processed/rq3_type_robustness.csv（生成入口 python -m scripts.build_rq3_type_robustness）；本图由 python -m analysis.03_rq3_type_robustness 生成。",
            ]
        ),
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path)
    plt.close(fig)
    return output_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="绘制 RQ3 D8 稳健性 R1–R5 方向对照图")
    parser.add_argument("--table", type=Path, default=DEFAULT_TABLE)
    parser.add_argument("--figure-output", type=Path, default=DEFAULT_FIGURE)
    args = parser.parse_args(argv)

    if not args.table.exists():
        raise SystemExit(f"缺少 D8 汇总表 {args.table}，请先运行 python -m scripts.build_rq3_type_robustness")
    try:
        table = pd.read_csv(args.table, encoding="utf-8-sig")
        path = render_robustness_figure(table, args.figure_output)
    except ValueError as exc:
        raise SystemExit(f"稳健性方向对照图绘制失败：{exc}") from exc
    print(f"已按最终稳健性长表逐点绘制 {len(table)} 行（{table['scenario'].nunique()} 情景）")
    print(f"已写入 {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
