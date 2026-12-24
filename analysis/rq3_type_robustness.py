"""RQ3 预设稳健性 R1–R5 的纯函数（D8，协议 v1.3 §6）。

主口径（均值汇总、共享 ``classify_release``、主基线 -26…-9、全部主分析纳入
release）在 D8 中保持不变。本模块只计算预先固定的替代口径，供脚本生成
``rq3_type_robustness*.csv``；不读文件、不访问网络、不依赖运行时间。

D8 第一轮（R1）
---------------

``median_inference`` 把类型内汇总从 release 等权算术均值改为**样本中位数**：

* 逐 release 的 ``Pre_r/Post_r/Δ_r`` 完全不变，仍是 §4.1 的八周 ratio 均值；
* 先算原始完整样本的组内中位数作为点估计，不拿 bootstrap 均值/中位数替代；
* 每次重采样仍按 ``kind`` 分层、类型内有放回抽 ``n_g`` 个 release 的完整
  ``(Pre_r, Post_r, Δ_r)`` 三元组，随后**重新计算中位数**；
* 两两对比是替代量“两组 Δ 中位数之差”，不是主口径的 Δ 均值差；
* 每个情景重新初始化 ``PCG64(20261216)``，B=10,000，百分位 95% CI 仍用
  ``numpy.quantile(method="linear")``；
* ``n_g=0`` 无定义（NA、``empty_group``）；``n_g=1`` 照报点估计但 CI 为 NA
  （``single_release``），不报 ``[x, x]`` 假窄区间。

后续轮次（R2–R5）的实现见各函数文档；所有情景的 n、点估计、区间与两两差值
汇入统一长表 :data:`ROBUSTNESS_COLUMNS`，并用 ``is_primary_design`` /
``replaces_main`` 明确主口径未被替换。
"""

from __future__ import annotations

import math
from typing import Final

import numpy as np
import pandas as pd

from analysis.release_types import RELEASE_TYPES
from analysis.rq3_release_bootstrap import (
    BOOTSTRAP_SEED,
    CI_EMPTY_GROUP,
    CI_ESTIMABLE,
    CI_LEVEL,
    CI_METHOD,
    CI_SINGLE_RELEASE,
    CONTRAST_COLUMNS,
    CONTRASTS,
    GROUP_CI_COLUMNS,
    N_BOOTSTRAP,
    draw_stratified_indices,
    percentile_interval,
    prepare_group_metrics,
)

#: 最终稳健性长表的固定情景顺序：主口径参考在前，随后 R1 → R5。
SCENARIO_ORDER: Final[tuple[str, ...]] = (
    "main",
    "R1_median",
    "R2_baseline_13",
    "R2_baseline_52",
    "R3_baseline_ge_1",
    "R4_greedy_nonoverlap",
    "R5_legacy_kind",
)

#: 每个情景的预设编号（主口径为 main，其余为协议 §6 的 R1–R5）。
SCENARIO_PRESETS: Final[dict[str, str]] = {
    "main": "main",
    "R1_median": "R1",
    "R2_baseline_13": "R2",
    "R2_baseline_52": "R2",
    "R3_baseline_ge_1": "R3",
    "R4_greedy_nonoverlap": "R4",
    "R5_legacy_kind": "R5",
}

#: 情景的一句话说明（写入表与元数据，避免表离开正文看不懂）。
SCENARIO_LABELS: Final[dict[str, str]] = {
    "main": "主口径：release 等权均值 + 共享分类 + 主基线 -26…-9（全部纳入）",
    "R1_median": "R1：类型内样本中位数替代算术均值（同一样本与 release 级指标）",
    "R2_baseline_13": "R2-13：回看 13 周并剔除事件窗，有效基线 -13…-9 共 5 周",
    "R2_baseline_52": "R2-52：回看 52 周并剔除事件窗，有效基线 -52…-9 共 44 周",
    "R3_baseline_ge_1": "R3：从主分析纳入集合排除主基线周均 <1 的 release（保留 ≥1）",
    "R4_greedy_nonoverlap": "R4：主分析纳入集合上的预定义贪心非重叠子集",
    "R5_legacy_kind": "R5：旧 release_kind 替代分类（样本、计数、基线、ratio 不变）",
}

#: 汇总估计量：仅 R1 为 median，其余（含主口径与 R5）为均值。
SCENARIO_ESTIMATORS: Final[dict[str, str]] = {
    scenario: ("median" if scenario == "R1_median" else "mean")
    for scenario in SCENARIO_ORDER
}

#: 分类规则：仅 R5 用冻结的旧实现，其余（含主口径）用共享 classify_release。
SCENARIO_CLASSIFICATIONS: Final[dict[str, str]] = {
    scenario: ("legacy" if scenario == "R5_legacy_kind" else "shared")
    for scenario in SCENARIO_ORDER
}

#: 最终长表的固定列顺序（group 行与 contrast 行共用；不适用列为空/NA）。
ROBUSTNESS_COLUMNS: Final[tuple[str, ...]] = (
    "scenario",
    "preset",
    "scenario_label",
    "row_type",
    "estimator",
    "classification",
    "kind",
    "contrast",
    "kind_a",
    "kind_b",
    "n_releases",
    "n_a",
    "n_b",
    "pre",
    "post",
    "delta",
    "pre_ci_low",
    "pre_ci_high",
    "post_ci_low",
    "post_ci_high",
    "delta_ci_low",
    "delta_ci_high",
    "delta_a",
    "delta_b",
    "estimate",
    "ci_low",
    "ci_high",
    "ci_status",
    "ci_level",
    "ci_method",
    "ci_seed",
    "ci_n_bootstrap",
    "is_primary_design",
    "replaces_main",
)


#: 最终长表各列的中文口径说明（写入元数据，供 D9 报告/字典同步）。
ROBUSTNESS_COLUMN_DESCRIPTIONS: Final[dict[str, str]] = {
    "scenario": "情景标识：main（主口径参考）、R1_median、R2_baseline_13、R2_baseline_52、R3_baseline_ge_1、R4_greedy_nonoverlap、R5_legacy_kind",
    "preset": "协议 §6 的预设编号：main / R1 / R2 / R2 / R3 / R4 / R5",
    "scenario_label": "情景的一句话口径说明",
    "row_type": "group（三组 Pre/Post/Δ 汇总）或 contrast（两两 Δ 差；R1 为 Δ 中位数差）",
    "estimator": "类型内汇总估计量：mean（release 等权算术均值）或 median（样本中位数，仅 R1）",
    "classification": "分类规则：shared（共享 classify_release）或 legacy（冻结旧 release_kind，仅 R5）",
    "kind": "group 行的发布类型 major / minor / patch；contrast 行为空",
    "contrast": "contrast 行的对比标签 major-minor / major-patch / minor-patch；group 行为空",
    "kind_a": "contrast 行前者类型（被减数）；group 行为空",
    "kind_b": "contrast 行后者类型（减数）；group 行为空",
    "n_releases": "group 行该类型实际参与汇总的 release 数（不是周数或 issue 数）；contrast 行为空",
    "n_a": "contrast 行 kind_a 的 release 数；group 行为空",
    "n_b": "contrast 行 kind_b 的 release 数；group 行为空",
    "pre": "group 行 Pre 点估计：各 release Pre_r 的类型内均值（main/R2–R5）或中位数（R1）",
    "post": "group 行 Post 点估计：各 release Post_r 的类型内均值（main/R2–R5）或中位数（R1）",
    "delta": "group 行 Δ 点估计：各 release Δ_r = Post_r − Pre_r 的类型内均值或中位数（R1）",
    "pre_ci_low": "group 行 Pre 的百分位 95% CI 下端点（2.5% 分位）；退化时为空",
    "pre_ci_high": "group 行 Pre 的百分位 95% CI 上端点（97.5% 分位）；退化时为空",
    "post_ci_low": "group 行 Post 的百分位 95% CI 下端点；退化时为空",
    "post_ci_high": "group 行 Post 的百分位 95% CI 上端点；退化时为空",
    "delta_ci_low": "group 行 Δ 的百分位 95% CI 下端点；退化时为空",
    "delta_ci_high": "group 行 Δ 的百分位 95% CI 上端点；退化时为空",
    "delta_a": "contrast 行 kind_a 的 Δ 汇总点估计（主口径与 R2–R5 为均值；R1 为 Δ 中位数）",
    "delta_b": "contrast 行 kind_b 的 Δ 汇总点估计（主口径与 R2–R5 为均值；R1 为 Δ 中位数）",
    "estimate": "contrast 行点估计 = delta_a − delta_b（R1 为替代量“Δ 中位数差”，不称主对比）",
    "ci_low": "contrast 行差值的百分位 95% CI 下端点（同一情景同一套重采样的 2.5% 分位）；退化时为空",
    "ci_high": "contrast 行差值的百分位 95% CI 上端点（同一情景同一套重采样的 97.5% 分位）；退化时为空",
    "ci_status": "estimable（涉及组 n 均 >=2，CI 可估计）；single_release（至少一组 n=1，点估计可算但 CI 为空）；empty_group（至少一组 n=0，点估计与 CI 均为空）",
    "ci_level": "置信水平，固定 0.95",
    "ci_method": "区间方法，固定 percentile（百分位法）",
    "ci_seed": "该情景独立重新初始化的 bootstrap 种子，固定 20261216",
    "ci_n_bootstrap": "每个情景的重采样次数，固定 10000",
    "is_primary_design": "只有 main 行为 True（主口径设计）；所有 R1–R5 替代口径均为 False",
    "replaces_main": "恒为 False：稳健性情景只并列呈现，不替换主口径",
}


class RobustnessInputError(ValueError):
    """稳健性输入或情景参数违反协议约定时抛出，消息带 tag 等定位信息。"""


def _ci_status_for_n(n_releases: int) -> str:
    if n_releases == 0:
        return CI_EMPTY_GROUP
    if n_releases == 1:
        return CI_SINGLE_RELEASE
    return CI_ESTIMABLE


def median_inference(
    metrics: pd.DataFrame,
    *,
    n_bootstrap: int = N_BOOTSTRAP,
    seed: int = BOOTSTRAP_SEED,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """R1：组内中位数汇总与两两 Δ 中位数差的百分位 95% CI。

    返回 ``(group_summary, contrasts)`` 两个 DataFrame，列分别与主口径的
    :data:`analysis.rq3_release_bootstrap.GROUP_CI_COLUMNS` /
    :data:`CONTRAST_COLUMNS` 相同，因此可直接并入统一稳健性长表。点估计是
    原始完整样本的组内中位数；CI 来自该情景重新初始化的分层 release 级
    bootstrap，每次重采样后重新计算各组中位数及其中位数差。
    """

    groups = prepare_group_metrics(metrics)
    sizes = {kind: int(len(groups[kind])) for kind in RELEASE_TYPES}
    indices = draw_stratified_indices(sizes, n_bootstrap=n_bootstrap, seed=seed)
    draws_count = int(indices[RELEASE_TYPES[0]].shape[0])
    draws: dict[str, np.ndarray] = {}
    points: dict[str, np.ndarray] = {}
    for kind in RELEASE_TYPES:
        values = groups[kind].loc[:, ["pre", "post", "delta"]].to_numpy(dtype=np.float64)
        if values.shape[0] == 0:
            draws[kind] = np.full((draws_count, 3), np.nan, dtype=np.float64)
            points[kind] = np.full(3, np.nan, dtype=np.float64)
            continue
        draws[kind] = np.median(values[indices[kind]], axis=1)
        points[kind] = np.median(values, axis=0)

    group_records: list[dict[str, object]] = []
    for kind in RELEASE_TYPES:
        n_releases = sizes[kind]
        status = _ci_status_for_n(n_releases)
        record: dict[str, object] = {
            "kind": kind,
            "n_releases": n_releases,
            "pre": float(points[kind][0]),
            "post": float(points[kind][1]),
            "delta": float(points[kind][2]),
        }
        for column_index, metric in enumerate(("pre", "post", "delta")):
            low = high = math.nan
            if status == CI_ESTIMABLE:
                low, high = percentile_interval(draws[kind][:, column_index])
            record[f"{metric}_ci_low"] = low
            record[f"{metric}_ci_high"] = high
        record["ci_status"] = status
        group_records.append(record)
    group_summary = pd.DataFrame.from_records(group_records, columns=list(GROUP_CI_COLUMNS))

    contrast_records: list[dict[str, object]] = []
    for kind_a, kind_b in CONTRASTS:
        n_a = sizes[kind_a]
        n_b = sizes[kind_b]
        delta_a = float(points[kind_a][2])
        delta_b = float(points[kind_b][2])
        if n_a >= 1 and n_b >= 1:
            estimate = delta_a - delta_b
        else:
            estimate = math.nan
        if n_a >= 2 and n_b >= 2:
            low, high = percentile_interval(draws[kind_a][:, 2] - draws[kind_b][:, 2])
            status = CI_ESTIMABLE
        else:
            low = high = math.nan
            status = CI_EMPTY_GROUP if n_a == 0 or n_b == 0 else CI_SINGLE_RELEASE
        contrast_records.append(
            {
                "contrast": f"{kind_a}-{kind_b}",
                "kind_a": kind_a,
                "kind_b": kind_b,
                "n_a": n_a,
                "n_b": n_b,
                "delta_a": delta_a,
                "delta_b": delta_b,
                "estimate": estimate,
                "ci_low": low,
                "ci_high": high,
                "ci_status": status,
            }
        )
    contrasts = pd.DataFrame.from_records(contrast_records, columns=list(CONTRAST_COLUMNS))
    return group_summary, contrasts


def build_tidy_table(
    group_summary: pd.DataFrame,
    contrasts: pd.DataFrame,
    *,
    scenario: str,
    seed: int = BOOTSTRAP_SEED,
    n_bootstrap: int = N_BOOTSTRAP,
) -> pd.DataFrame:
    """把某个情景的三组汇总/三个对比整理为统一稳健性长表（6 行）。

    行的顺序固定：先 ``major → minor → patch`` 三条 ``row_type=group``，再
    ``major-minor → major-patch → minor-patch`` 三条 ``row_type=contrast``。
    表内每行都写 ``is_primary_design`` 与 ``replaces_main``：只有主口径的
    ``is_primary_design=True``，任何情景（含主口径）的 ``replaces_main`` 都为
    False——稳健性只并列呈现，不替换主口径。
    """

    if scenario not in SCENARIO_LABELS:
        raise RobustnessInputError(f"未知稳健性情景：{scenario!r}")
    group_missing = [column for column in GROUP_CI_COLUMNS if column not in group_summary.columns]
    if group_missing:
        raise RobustnessInputError(f"{scenario} 的组汇总缺少列：{group_missing}")
    contrast_missing = [column for column in CONTRAST_COLUMNS if column not in contrasts.columns]
    if contrast_missing:
        raise RobustnessInputError(f"{scenario} 的对比表缺少列：{contrast_missing}")
    if group_summary["kind"].astype(str).tolist() != list(RELEASE_TYPES):
        raise RobustnessInputError(f"{scenario} 的组汇总必须固定为 major → minor → patch 各一行")
    expected_contrasts = [f"{kind_a}-{kind_b}" for kind_a, kind_b in CONTRASTS]
    if contrasts["contrast"].astype(str).tolist() != expected_contrasts:
        raise RobustnessInputError(f"{scenario} 的对比行必须固定为 {expected_contrasts}")

    estimator = SCENARIO_ESTIMATORS[scenario]
    classification = SCENARIO_CLASSIFICATIONS[scenario]
    is_primary = scenario == "main"
    rows: list[dict[str, object]] = []

    for _, row in group_summary.iterrows():
        record: dict[str, object] = {column: np.nan for column in ROBUSTNESS_COLUMNS}
        record.update(
            {
                "scenario": scenario,
                "preset": SCENARIO_PRESETS[scenario],
                "scenario_label": SCENARIO_LABELS[scenario],
                "row_type": "group",
                "estimator": estimator,
                "classification": classification,
                "kind": str(row["kind"]),
                "contrast": "",
                "kind_a": "",
                "kind_b": "",
                "n_releases": int(row["n_releases"]),
                "pre": float(row["pre"]),
                "post": float(row["post"]),
                "delta": float(row["delta"]),
                "pre_ci_low": float(row["pre_ci_low"]),
                "pre_ci_high": float(row["pre_ci_high"]),
                "post_ci_low": float(row["post_ci_low"]),
                "post_ci_high": float(row["post_ci_high"]),
                "delta_ci_low": float(row["delta_ci_low"]),
                "delta_ci_high": float(row["delta_ci_high"]),
                "ci_status": str(row["ci_status"]),
                "ci_level": CI_LEVEL,
                "ci_method": CI_METHOD,
                "ci_seed": int(seed),
                "ci_n_bootstrap": int(n_bootstrap),
                "is_primary_design": is_primary,
                "replaces_main": False,
            }
        )
        rows.append(record)

    for _, row in contrasts.iterrows():
        record = {column: np.nan for column in ROBUSTNESS_COLUMNS}
        record.update(
            {
                "scenario": scenario,
                "preset": SCENARIO_PRESETS[scenario],
                "scenario_label": SCENARIO_LABELS[scenario],
                "row_type": "contrast",
                "estimator": estimator,
                "classification": classification,
                "kind": "",
                "contrast": str(row["contrast"]),
                "kind_a": str(row["kind_a"]),
                "kind_b": str(row["kind_b"]),
                "n_a": int(row["n_a"]),
                "n_b": int(row["n_b"]),
                "delta_a": float(row["delta_a"]),
                "delta_b": float(row["delta_b"]),
                "estimate": float(row["estimate"]),
                "ci_low": float(row["ci_low"]),
                "ci_high": float(row["ci_high"]),
                "ci_status": str(row["ci_status"]),
                "ci_level": CI_LEVEL,
                "ci_method": CI_METHOD,
                "ci_seed": int(seed),
                "ci_n_bootstrap": int(n_bootstrap),
                "is_primary_design": False,
                "replaces_main": False,
            }
        )
        rows.append(record)

    frame = pd.DataFrame.from_records(rows, columns=list(ROBUSTNESS_COLUMNS))
    for column in ("n_releases", "n_a", "n_b"):
        frame[column] = frame[column].astype("Int64")
    return frame


__all__ = [
    "ROBUSTNESS_COLUMN_DESCRIPTIONS",
    "ROBUSTNESS_COLUMNS",
    "SCENARIO_CLASSIFICATIONS",
    "SCENARIO_ESTIMATORS",
    "SCENARIO_LABELS",
    "SCENARIO_ORDER",
    "SCENARIO_PRESETS",
    "RobustnessInputError",
    "build_tidy_table",
    "median_inference",
]
