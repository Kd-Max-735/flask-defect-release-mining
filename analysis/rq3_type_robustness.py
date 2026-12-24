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

from analysis.release_types import RELEASE_TYPES, legacy_release_kind
from analysis.release_windows import EXPECTED_OFFSETS, WINDOW_WEEKS
from analysis.rq3_diagnostics import LOW_BASELINE_THRESHOLD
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

#: R2 两套预设的基线回看长度 L（协议 §6 R2：13 周与 52 周）。
BASELINE_SENSITIVITY_LOOKBACKS: Final[tuple[int, ...]] = (13, 52)

#: 从合格 issue 点算逐周计数时的默认偏移范围：覆盖 R2-52 的最长基线到 +7。
WEEKLY_COUNT_MIN_OFFSET: Final[int] = -52
WEEKLY_COUNT_MAX_OFFSET: Final[int] = 7

#: ``recompute_metrics_for_baseline`` 的固定输出列。
BASELINE_METRIC_COLUMNS: Final[tuple[str, ...]] = (
    "tag",
    "release_date",
    "kind",
    "lookback_weeks",
    "baseline_offset_start",
    "baseline_offset_end",
    "baseline_buckets",
    "baseline_bug_count",
    "baseline_weekly_bugs",
    "pre",
    "post",
    "delta",
)

#: R2 逐 release 审计表的固定输出列（含覆盖与纳入标记）。
BASELINE_AUDIT_COLUMNS: Final[tuple[str, ...]] = (
    "scenario",
    "lookback_weeks",
    "tag",
    "release_date",
    "kind",
    "baseline_offset_start",
    "baseline_offset_end",
    "baseline_buckets",
    "baseline_bug_count",
    "baseline_weekly_bugs",
    "pre",
    "post",
    "delta",
    "coverage_start_ok",
    "coverage_end_ok",
    "baseline_positive",
    "included",
    "exclusion_reason",
)

#: R3/R4 子集成员审计表列：每个情景 × 每个主分析纳入 release 一行。
SUBSET_MEMBER_COLUMNS: Final[tuple[str, ...]] = (
    "scenario",
    "tag",
    "release_date",
    "kind",
    "baseline_weekly_bugs",
    "overlap_count",
    "overlap_fraction",
    "greedy_nonoverlap",
    "low_baseline",
    "included",
    "exclusion_reason",
)

#: R5 被改判 tag 清单的固定输出列：共享分类 → 旧 release_kind。
RECLASSIFICATION_COLUMNS: Final[tuple[str, ...]] = (
    "tag",
    "kind_shared",
    "kind_legacy",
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


def _is_missing(value: object) -> bool:
    try:
        missing = pd.isna(value)
    except (TypeError, ValueError):
        return False
    return bool(missing) if isinstance(missing, (bool, np.bool_)) else False


def _as_integer(value: object, *, field: str, context: str) -> int:
    if isinstance(value, (bool, np.bool_)) or _is_missing(value):
        raise RobustnessInputError(f"{context}：{field} 缺失或为布尔值，必须是整数，实际为 {value!r}")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise RobustnessInputError(
            f"{context}：{field} 必须是整数，实际为 {value!r}"
        ) from exc
    if not math.isfinite(number) or not number.is_integer():
        raise RobustnessInputError(f"{context}：{field} 必须是整数，实际为 {value!r}")
    return int(number)


def _as_utc_timestamp(value: object, *, label: str) -> pd.Timestamp:
    if _is_missing(value):
        raise RobustnessInputError(f"{label} 缺失，不能参与计算：{value!r}")
    try:
        timestamp = pd.Timestamp(value)
    except (TypeError, ValueError) as exc:
        raise RobustnessInputError(f"{label} 不是可解析的时间：{value!r}") from exc
    if pd.isna(timestamp):
        raise RobustnessInputError(f"{label} 缺失，不能参与计算：{value!r}")
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise RobustnessInputError(
            f"{label} 必须带时区（Z 或 ±HH:MM），不能擅自当作 UTC：{value!r}"
        )
    return timestamp.tz_convert("UTC")


def _normalise_is_bug(series: pd.Series) -> pd.Series:
    if pd.api.types.is_bool_dtype(series):
        return series.astype(bool)
    normalised = series.astype(str).str.strip().str.lower()
    mapping = {"true": True, "false": False, "1": True, "0": False}
    unknown = normalised[~normalised.isin(mapping)]
    if not unknown.empty:
        raise RobustnessInputError(
            f"is_bug 含无法识别的取值（只接受 bool/True/False/1/0）：{unknown.unique().tolist()}"
        )
    return normalised.map(mapping).astype(bool)


def baseline_offsets(lookback_weeks: int) -> tuple[int, ...]:
    """R2 的有效基线偏移：回看 L 周再剔除事件窗 ``[-8, 0)``，即 ``-L…-9``。

    L=13 时为 ``-13…-9`` 共 5 桶（分母 5）；L=52 时为 ``-52…-9`` 共 44 桶
    （分母 44）。这是协议 §6 R2 的 P3 可执行解释（回看长度 L 而非有效桶数）。
    """

    if isinstance(lookback_weeks, (bool, np.bool_)) or not isinstance(
        lookback_weeks, (int, np.integer)
    ):
        raise RobustnessInputError(f"lookback_weeks 必须是整数，实际为 {lookback_weeks!r}")
    value = int(lookback_weeks)
    if value <= WINDOW_WEEKS:
        raise RobustnessInputError(
            f"lookback_weeks 必须大于事件窗前 8 周（否则有效基线桶 <=0），实际为 {value}"
        )
    return tuple(range(-value, -WINDOW_WEEKS))


def count_weekly_bugs_from_issues(
    issues: pd.DataFrame,
    anchors: pd.DataFrame,
    *,
    min_offset: int = WEEKLY_COUNT_MIN_OFFSET,
    max_offset: int = WEEKLY_COUNT_MAX_OFFSET,
) -> pd.DataFrame:
    """从冻结的合格 issue 点算每个 release 的逐周 ``bug_count``（R2 输入底表）。

    与主口径同一套计数语义（协议 §3.4–§3.6）：只计 ``kind == "issue"`` 且
    ``is_bug`` 为真的记录，按 ``created_at``（UTC）落入
    ``[anchor + k 周, anchor + (k+1) 周)`` 的半开周桶；PR、非缺陷与缺失时间
    都不计/报错。输出 ``tag, release_date, kind, week_offset, bug_count``，
    覆盖 ``min_offset…max_offset`` 的每个整数偏移（默认 -52…+7，共 60 个）。
    不按 release 类型或日期过滤 anchors；由调用方传入主分析纳入的 anchors。
    """

    for name, value in (("min_offset", min_offset), ("max_offset", max_offset)):
        if isinstance(value, (bool, np.bool_)) or not isinstance(value, (int, np.integer)):
            raise RobustnessInputError(f"{name} 必须是整数，实际为 {value!r}")
    low = int(min_offset)
    high = int(max_offset)
    if low > -WINDOW_WEEKS or high < WINDOW_WEEKS - 1:
        raise RobustnessInputError(
            f"count_weekly_bugs_from_issues 需覆盖事件窗 -8…+7 且 min_offset<=max_offset；"
            f"实际 min_offset={low}, max_offset={high}"
        )
    if low > high:
        raise RobustnessInputError(f"min_offset={low} 不能大于 max_offset={high}")

    missing_issues = [
        column for column in ("kind", "is_bug", "created_at") if column not in issues.columns
    ]
    if missing_issues:
        raise RobustnessInputError(f"issues 输入缺少必需列：{missing_issues}")
    missing_anchors = [
        column for column in ("tag", "release_date", "kind") if column not in anchors.columns
    ]
    if missing_anchors:
        raise RobustnessInputError(f"anchors 缺少必需列：{missing_anchors}")

    kind_mask = issues["kind"].astype(str) == "issue"
    is_bug = _normalise_is_bug(issues["is_bug"])
    created = pd.to_datetime(issues["created_at"], utc=True, errors="coerce")
    if bool(created.isna().any()):
        raise RobustnessInputError(
            f"issues.created_at 含 {int(created.isna().sum())} 个缺失/无法解析的值，不能重算"
        )
    times = created.loc[kind_mask & is_bug]

    parsed_anchors: list[tuple[str, pd.Timestamp, str]] = []
    seen_tags: set[str] = set()
    for row in anchors.itertuples(index=False):
        tag = row.tag
        if _is_missing(tag) or not isinstance(tag, str) or not tag.strip():
            raise RobustnessInputError(f"anchors 存在缺失、空白或非字符串 tag：{tag!r}")
        if tag in seen_tags:
            raise RobustnessInputError(f"anchors 中 tag={tag!r} 重复，无法唯一重算")
        seen_tags.add(tag)
        kind = row.kind
        if _is_missing(kind) or kind not in RELEASE_TYPES:
            raise RobustnessInputError(
                f"anchors tag={tag!r}：kind 必须是 {list(RELEASE_TYPES)} 之一，实际为 {kind!r}"
            )
        anchor = _as_utc_timestamp(row.release_date, label=f"tag={tag!r} 的 release_date")
        parsed_anchors.append((tag, anchor, str(kind)))
    parsed_anchors.sort(key=lambda item: (item[1], item[0]))

    week = pd.Timedelta(weeks=1)
    records: list[dict[str, object]] = []
    for tag, anchor, kind in parsed_anchors:
        for offset in range(low, high + 1):
            start = anchor + offset * week
            count = int(((times >= start) & (times < start + week)).sum())
            records.append(
                {
                    "tag": tag,
                    "release_date": anchor,
                    "kind": kind,
                    "week_offset": offset,
                    "bug_count": count,
                }
            )
    frame = pd.DataFrame.from_records(
        records, columns=["tag", "release_date", "kind", "week_offset", "bug_count"]
    )
    if not frame.empty:
        frame["release_date"] = pd.to_datetime(frame["release_date"], utc=True)
        frame["week_offset"] = frame["week_offset"].astype("int64")
        frame["bug_count"] = frame["bug_count"].astype("int64")
    return frame


def recompute_metrics_for_baseline(
    weekly_counts: pd.DataFrame,
    *,
    lookback_weeks: int,
) -> pd.DataFrame:
    """R2：用替代基线长度重算每个 release 的基线、ratio 与 Pre/Post/Δ。

    ``weekly_counts`` 至少含 ``tag, release_date, kind, week_offset, bug_count``。
    每个 release 必须恰好有事件窗 ``-8…+7`` 与替代基线 ``-L…-9`` 的唯一条目；
    更长的基线偏移（例如把 -52…+7 的底表用于 L=13）允许存在但被忽略。
    基线计数 ``B_r^(L)`` 为 ``-L…-9`` 的 ``bug_count`` 之和，分母为
    ``L−8``（L=13→5，L=52→44），**不是** L；``ratio = bug_count / (B_r^(L)/(L−8))``。
    只有基线 >0 时 ratio 有定义；基线为 0 的 release 仍保留一行、其
    ``pre/post/delta`` 为 NaN，由上层按协议逐条记 ``baseline_nonpositive`` 排除，
    绝不补零或沿用主口径基线。
    """

    offsets = baseline_offsets(lookback_weeks)
    required = ("tag", "release_date", "kind", "week_offset", "bug_count")
    missing = [column for column in required if column not in weekly_counts.columns]
    if missing:
        raise RobustnessInputError(f"逐周计数表缺少 R2 重算必需列：{missing}")
    if weekly_counts.empty:
        raise RobustnessInputError("逐周计数表没有数据行，无法重算 R2 基线")

    metadata: dict[str, tuple[pd.Timestamp, str]] = {}
    counts: dict[str, dict[int, int]] = {}
    for _, row in weekly_counts.iterrows():
        raw_tag = row["tag"]
        if _is_missing(raw_tag) or not isinstance(raw_tag, str) or not raw_tag.strip():
            raise RobustnessInputError(f"逐周计数表存在缺失、空白或非字符串 tag：{raw_tag!r}")
        tag = raw_tag
        raw_offset = row["week_offset"]
        context = f"tag={tag!r}, week_offset={raw_offset!r}"
        offset = _as_integer(raw_offset, field="week_offset", context=context)
        count = _as_integer(row["bug_count"], field="bug_count", context=context)
        if count < 0:
            raise RobustnessInputError(f"{context}：bug_count 不能为负，实际为 {row['bug_count']!r}")
        raw_kind = row["kind"]
        if _is_missing(raw_kind) or raw_kind not in RELEASE_TYPES:
            raise RobustnessInputError(
                f"{context}：kind 必须是 {list(RELEASE_TYPES)} 之一，实际为 {raw_kind!r}"
            )
        kind = str(raw_kind)
        anchor = _as_utc_timestamp(row["release_date"], label=f"{context} 的 release_date")
        if tag in metadata:
            previous_anchor, previous_kind = metadata[tag]
            if anchor != previous_anchor:
                raise RobustnessInputError(
                    f"tag={tag!r}：release_date 在同一 release 的行间不一致"
                )
            if kind != previous_kind:
                raise RobustnessInputError(f"tag={tag!r}：kind 在同一 release 的行间不一致")
        else:
            metadata[tag] = (anchor, kind)
            counts[tag] = {}
        if offset in counts[tag]:
            raise RobustnessInputError(f"{context}：同一 tag 的 week_offset 重复")
        counts[tag][offset] = count

    required_offsets = tuple(offsets) + tuple(EXPECTED_OFFSETS)
    buckets = len(offsets)
    records: list[dict[str, object]] = []
    for tag in sorted(counts, key=lambda item: (metadata[item][0], item)):
        present = counts[tag]
        absent = [offset for offset in required_offsets if offset not in present]
        if absent:
            raise RobustnessInputError(
                f"tag={tag!r}：R2 L={lookback_weeks} 要求基线 {offsets[0]}…{offsets[-1]} 与事件窗 "
                f"-8…+7 完整，缺少偏移 {absent}"
            )
        baseline_count = sum(present[offset] for offset in offsets)
        baseline_weekly = baseline_count / buckets
        if baseline_count > 0:
            pre = (
                sum(present[offset] / baseline_weekly for offset in range(-8, 0)) / 8.0
            )
            post = sum(present[offset] / baseline_weekly for offset in range(0, 8)) / 8.0
            delta = post - pre
        else:
            pre = post = delta = math.nan
        anchor, kind = metadata[tag]
        records.append(
            {
                "tag": tag,
                "release_date": anchor,
                "kind": kind,
                "lookback_weeks": int(lookback_weeks),
                "baseline_offset_start": int(offsets[0]),
                "baseline_offset_end": int(offsets[-1]),
                "baseline_buckets": int(buckets),
                "baseline_bug_count": int(baseline_count),
                "baseline_weekly_bugs": float(baseline_weekly),
                "pre": float(pre),
                "post": float(post),
                "delta": float(delta),
            }
        )
    result = pd.DataFrame.from_records(records, columns=list(BASELINE_METRIC_COLUMNS))
    result["release_date"] = pd.to_datetime(result["release_date"], utc=True)
    return result


def annotate_baseline_inclusion(
    metrics_with_baseline: pd.DataFrame,
    *,
    lookback_weeks: int,
    coverage_start: pd.Timestamp | str,
    coverage_end: pd.Timestamp | str,
) -> pd.DataFrame:
    """R2 纳入/覆盖标记：替代基线覆盖到 ``a−L 周`` 且基线 >0 才参与该 L 情景。

    从主分析纳入集合出发（事件窗完整、同一 is_bug、快照覆盖到事件窗末），
    仍逐 release 检查 ``C_start <= a−L 周``、``C_end >= a+8 周`` 与
    ``baseline_weekly_bugs^(L) > 0``；不满足者保留在审计表并写明原因，
    不补零、不硬算。返回副本，追加 ``coverage_start_ok, coverage_end_ok,
    baseline_positive, included, exclusion_reason`` 五列。
    """

    required = (
        "tag",
        "release_date",
        "kind",
        "baseline_bug_count",
        "baseline_weekly_bugs",
    )
    missing = [column for column in required if column not in metrics_with_baseline.columns]
    if missing:
        raise RobustnessInputError(f"R2 基线指标缺少纳入判定所需列：{missing}")
    baseline_offsets(lookback_weeks)  # validation
    lookback_weeks = int(lookback_weeks)
    cover_start = _as_utc_timestamp(coverage_start, label="coverage_start")
    cover_end = _as_utc_timestamp(coverage_end, label="coverage_end")
    if cover_start > cover_end:
        raise RobustnessInputError(
            f"coverage_start={cover_start.isoformat()} 晚于 coverage_end={cover_end.isoformat()}"
        )

    week = pd.Timedelta(weeks=1)
    records: list[dict[str, object]] = []
    for row in metrics_with_baseline.to_dict("records"):
        anchor = _as_utc_timestamp(row["release_date"], label=f"tag={row['tag']!r} 的 release_date")
        required_start = anchor - lookback_weeks * week
        required_end = anchor + WINDOW_WEEKS * week
        baseline_count = float(row["baseline_bug_count"])
        baseline_weekly = float(row["baseline_weekly_bugs"])
        if not math.isfinite(baseline_count) or baseline_count < 0:
            raise RobustnessInputError(f"tag={row['tag']!r}：baseline_bug_count 非法：{baseline_count!r}")
        if not math.isfinite(baseline_weekly) or baseline_weekly < 0:
            raise RobustnessInputError(f"tag={row['tag']!r}：baseline_weekly_bugs 非法：{baseline_weekly!r}")
        coverage_start_ok = bool(cover_start <= required_start)
        coverage_end_ok = bool(cover_end >= required_end)
        baseline_positive = bool(baseline_count > 0 and baseline_weekly > 0)
        reasons: list[str] = []
        if not coverage_start_ok:
            reasons.append(
                f"coverage_incomplete:C_start={cover_start.strftime('%Y-%m-%dT%H:%M:%SZ')}"
                f">a-{lookback_weeks}w={required_start.strftime('%Y-%m-%dT%H:%M:%SZ')}"
            )
        if not coverage_end_ok:
            reasons.append(
                f"coverage_incomplete:C_end={cover_end.strftime('%Y-%m-%dT%H:%M:%SZ')}"
                f"<a+8w={required_end.strftime('%Y-%m-%dT%H:%M:%SZ')}"
            )
        if not baseline_positive:
            reasons.append(f"baseline_nonpositive:B_r^(L)={int(baseline_count)}")
        record = dict(row)
        record.update(
            {
                "coverage_start_ok": coverage_start_ok,
                "coverage_end_ok": coverage_end_ok,
                "baseline_positive": baseline_positive,
                "included": bool(coverage_start_ok and coverage_end_ok and baseline_positive),
                "exclusion_reason": ";".join(reasons),
            }
        )
        records.append(record)
    return pd.DataFrame.from_records(records)


def _normalise_bool_series(series: pd.Series, *, field: str) -> pd.Series:
    if pd.api.types.is_bool_dtype(series):
        return series.astype(bool)
    normalised = series.astype(str).str.strip().str.lower()
    mapping = {"true": True, "false": False, "1": True, "0": False}
    unknown = normalised[~normalised.isin(mapping)]
    if not unknown.empty:
        raise RobustnessInputError(
            f"{field} 含无法识别的取值（只接受 bool/True/False/1/0）："
            f"{unknown.unique().tolist()}"
        )
    return normalised.map(mapping).astype(bool)


def split_low_baseline(
    metrics: pd.DataFrame,
    *,
    threshold: float = LOW_BASELINE_THRESHOLD,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """R3：从主分析纳入集合按主基线周均 ``< threshold`` 排除（严格小于）。

    阈值按协议预定义为 1.0：``baseline_weekly_bugs == 1.0`` 不排除。主口径的
    baseline、周 ratio 与逐 release ``Pre/Post/Δ`` 不重算，只改变参与组内汇总
    的 release 集合。返回 ``(retained, excluded)``，两份都保留原指标列并各含
    一行一个 release；``excluded`` 可按 tag 查询被排除对象。空集返回 0 行。
    """

    prepare_group_metrics(metrics)  # 复用主口径指标校验（tag/kind/日期/三元组）
    if "baseline_weekly_bugs" not in metrics.columns:
        raise RobustnessInputError("R3 需要主口径的 baseline_weekly_bugs 列，不能沿用别的基线")
    if isinstance(threshold, (bool, np.bool_)) or not isinstance(
        threshold, (int, float, np.number)
    ):
        raise RobustnessInputError(f"R3 low-baseline threshold 必须是数值，实际为 {threshold!r}")
    limit = float(threshold)
    if not math.isfinite(limit) or limit < 0:
        raise RobustnessInputError(f"R3 low-baseline threshold 必须是非负有限数，实际为 {threshold!r}")

    frame = metrics.copy().reset_index(drop=True)
    baselines = pd.to_numeric(frame["baseline_weekly_bugs"], errors="coerce")
    if bool(baselines.isna().any()) or not bool(np.isfinite(baselines.to_numpy(dtype=float)).all()):
        raise RobustnessInputError("R3 baseline_weekly_bugs 存在缺失或非有限值，不能判定低基线")
    if bool((baselines < 0).any()):
        raise RobustnessInputError("R3 baseline_weekly_bugs 不能为负")
    low = baselines < limit
    retained = frame.loc[~low].reset_index(drop=True)
    excluded = frame.loc[low].reset_index(drop=True)
    return retained, excluded


def select_greedy_nonoverlap(
    metrics: pd.DataFrame,
    diagnostics: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """R4：按 D4 诊断中预定义的贪心非重叠标记筛选主分析纳入集合。

    ``diagnostics`` 至少含 ``tag, greedy_nonoverlap``，且 tag 集合必须与
    ``metrics`` 完全一致（一对一）。返回 ``(selected, not_selected)``：
    selected 即 ``S``，保持主口径的 ``Pre/Post/Δ`` 与主基线不变，不重算、
    不按类型分别贪心、不按结果替换已接受窗口。未选中对象可按 tag 查询。
    """

    prepare_group_metrics(metrics)
    missing = [
        column for column in ("tag", "greedy_nonoverlap") if column not in diagnostics.columns
    ]
    if missing:
        raise RobustnessInputError(f"R4 诊断表缺少列：{missing}")
    diag = diagnostics.loc[:, ["tag", "greedy_nonoverlap"]].copy()
    if diag["tag"].isna().any():
        raise RobustnessInputError("R4 诊断表存在缺失 tag")
    diag["tag"] = diag["tag"].astype(str)
    if diag["tag"].duplicated().any():
        raise RobustnessInputError("R4 诊断表 tag 重复，无法唯一确定贪心子集")
    flags = _normalise_bool_series(diag["greedy_nonoverlap"], field="greedy_nonoverlap")
    diag["greedy_nonoverlap"] = flags
    lookup = dict(zip(diag["tag"].tolist(), flags.tolist(), strict=True))

    frame = metrics.copy().reset_index(drop=True)
    frame["tag"] = frame["tag"].astype(str)
    metric_tags = set(frame["tag"])
    if metric_tags != set(lookup):
        missing_in_diag = sorted(metric_tags - set(lookup))
        extra_in_diag = sorted(set(lookup) - metric_tags)
        raise RobustnessInputError(
            "R4 诊断表与 release 级指标的 tag 集合不一致："
            f"诊断缺少 {missing_in_diag}，诊断多出 {extra_in_diag}"
        )
    keep = frame["tag"].map(lookup).astype(bool)
    selected = frame.loc[keep].reset_index(drop=True)
    not_selected = frame.loc[~keep].reset_index(drop=True)
    return selected, not_selected


def apply_legacy_release_kind(
    metrics: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """R5：在主分析纳入集合上只把 ``kind`` 替换为冻结旧 ``release_kind``。

    逐 release 的周计数、主基线、ratio、``Pre_r/Post_r/Δ_r`` 与样本集合完全
    不变；只调用 :func:`analysis.release_types.legacy_release_kind` 重新贴标签
    （两段式 ``x.y (y>0)`` 旧实现判 patch，共享分类判 minor）。返回
    ``(legacy_metrics, reclassifications)``：前者列与主指标相同（``kind`` 已替换，
    不修改入参），后者列出所有被改判 ``tag, kind_shared, kind_legacy``（无改判时
    为 0 行）。旧分类只作替代分类敏感性，绝不写回主指标或 ``analysis/02``。
    """

    prepare_group_metrics(metrics)  # 先按主口径校验 tag/kind/日期/三元组
    frame = metrics.copy().reset_index(drop=True)
    new_kinds: list[str] = []
    records: list[dict[str, object]] = []
    for _, row in frame.iterrows():
        tag = str(row["tag"])
        shared_kind = str(row["kind"])
        legacy_kind = legacy_release_kind(tag)
        new_kinds.append(legacy_kind)
        if shared_kind != legacy_kind:
            records.append(
                {
                    "tag": tag,
                    "kind_shared": shared_kind,
                    "kind_legacy": legacy_kind,
                }
            )
    frame["kind"] = new_kinds
    reclassifications = pd.DataFrame.from_records(
        records, columns=list(RECLASSIFICATION_COLUMNS)
    )
    return frame, reclassifications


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
                "is_primary_design": is_primary,
                "replaces_main": False,
            }
        )
        rows.append(record)

    frame = pd.DataFrame.from_records(rows, columns=list(ROBUSTNESS_COLUMNS))
    for column in ("n_releases", "n_a", "n_b"):
        frame[column] = frame[column].astype("Int64")
    return frame


__all__ = [
    "BASELINE_AUDIT_COLUMNS",
    "BASELINE_METRIC_COLUMNS",
    "BASELINE_SENSITIVITY_LOOKBACKS",
    "RECLASSIFICATION_COLUMNS",
    "ROBUSTNESS_COLUMN_DESCRIPTIONS",
    "ROBUSTNESS_COLUMNS",
    "SCENARIO_CLASSIFICATIONS",
    "SCENARIO_ESTIMATORS",
    "SCENARIO_LABELS",
    "SCENARIO_ORDER",
    "SCENARIO_PRESETS",
    "SUBSET_MEMBER_COLUMNS",
    "RobustnessInputError",
    "WEEKLY_COUNT_MAX_OFFSET",
    "WEEKLY_COUNT_MIN_OFFSET",
    "annotate_baseline_inclusion",
    "apply_legacy_release_kind",
    "baseline_offsets",
    "build_tidy_table",
    "count_weekly_bugs_from_issues",
    "median_inference",
    "recompute_metrics_for_baseline",
    "select_greedy_nonoverlap",
    "split_low_baseline",
]
