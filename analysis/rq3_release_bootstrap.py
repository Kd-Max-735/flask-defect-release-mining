"""RQ3 按发布类型分层的 release 级非参数 bootstrap（D7 R1，协议 v1.3 §5）。

本模块只做纯计算：读取已经纳入主分析的 release 级 ``Pre/Post/Δ`` 指标，
按类型分层做有放回重采样，给出组内指标的百分位 95% 区间与两两 ``Δ``
均值差的区间。它不读文件、不访问网络、不依赖运行时间；真实数据表由
``scripts/`` 与 ``analysis/`` 的入口在冻结底表上生成。

冻结的随机算法（协议 §5.2）
----------------------------

* ``B = 10,000``，种子 ``20261216``，新建
  ``numpy.random.Generator(numpy.random.PCG64(seed))``，每次分析从同一
  初始状态开始。
* 每个类型内先按 ``(release_date UTC 升序, tag 升序)`` 排序；类型顺序固定
  ``major -> minor -> patch``。
* 第 ``b`` 次重采样依次对每个非空类型 ``g`` 抽 ``n_g`` 个索引：
  ``rng.integers(0, n_g, size=n_g)``。``n_g = 0`` 的类型不抽样；``n_g = 1``
  时仍执行一次抽样（只会得到索引 0），但 **不报告** 退化区间。
* 同一次重采样得到的 release 完整三元组 ``(Pre_r, Post_r, Δ_r)`` 用于组内
  ``Pre/Post/Δ`` 区间与两两 ``Δ`` 均值差的区间：**同一套重采样**，不为
  差值另起随机流。
* 百分位区间使用 ``numpy.quantile(..., method="linear")`` 的 2.5% / 97.5%。

退化与缺失（协议 §5.3）
-----------------------

* ``n_g = 0``：组内点估计为 NaN/NA，不抽样、CI 为 NaN，``ci_status=empty_group``；
  涉及该组的差值为 NaN，CI 状态同为 ``empty_group``。
* ``n_g = 1``：该唯一 release 的 ``Pre/Post/Δ`` 可计算并照常报告；组内 CI 记
  NaN，``ci_status=single_release``。涉及单例组的差值点估计可算（另一组非空时），
  但 CI 记 NaN（``ci_status=single_release``），绝不报告 ``[x, x]`` 假窄区间。
* ``n_g >= 2``：即使重采样值大量相同或离散，也照实报告原始百分位端点，
  不擅自改写为 NA，也不据此宣称精确。

点估计始终是原始完整样本的 ``Pre/Post/Δ`` 组内均值，不由 bootstrap 均值替代。
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

import numpy as np
import pandas as pd

from analysis.release_types import RELEASE_TYPES
from analysis.release_windows import EXPECTED_OFFSETS
from analysis.rq3_release_metrics import (
    release_level_metrics,
    summarize_release_types,
    weekly_ratio_profiles,
)

#: 协议冻结的种子与次数。
BOOTSTRAP_SEED: Final[int] = 20261216
N_BOOTSTRAP: Final[int] = 10_000

#: 固定 95% 百分位区间与分位数算法。
CI_LEVEL: Final[float] = 0.95
CI_LOWER_QUANTILE: Final[float] = 0.025
CI_UPPER_QUANTILE: Final[float] = 0.975
CI_METHOD: Final[str] = "percentile"
QUANTILE_METHOD: Final[str] = "linear"
RNG_ALGORITHM: Final[str] = "PCG64"

#: release 级三元组的固定列顺序（与 :func:`stratified_bootstrap` 的 draws 列一致）。
METRIC_TRIPLE: Final[tuple[str, ...]] = ("pre", "post", "delta")

#: 三个预设的两两对比方向：前者减后者。
CONTRASTS: Final[tuple[tuple[str, str], ...]] = (
    ("major", "minor"),
    ("major", "patch"),
    ("minor", "patch"),
)

#: bootstrap 所需的 release 级输入列（需要 ``release_date`` 来冻结组内顺序）。
BOOTSTRAP_REQUIRED_COLUMNS: Final[tuple[str, ...]] = (
    "tag",
    "kind",
    "release_date",
    "pre",
    "post",
    "delta",
)

#: 组内带 95% CI 的汇总表列（不含脚本附加的 seed/次数等常量列）。
GROUP_CI_COLUMNS: Final[tuple[str, ...]] = (
    "kind",
    "n_releases",
    "pre",
    "post",
    "delta",
    "pre_ci_low",
    "pre_ci_high",
    "post_ci_low",
    "post_ci_high",
    "delta_ci_low",
    "delta_ci_high",
    "ci_status",
)

#: 两两差值表列：``estimate = delta_a - delta_b``。
CONTRAST_COLUMNS: Final[tuple[str, ...]] = (
    "contrast",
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
)

#: D7 R4 周对齐曲线底表列：D6 点估计 + 每个 kind × 偏移的百分位 95% CI。
PROFILE_CI_COLUMNS: Final[tuple[str, ...]] = (
    "kind",
    "week_offset",
    "n_releases",
    "mean_ratio",
    "ci_low",
    "ci_high",
    "ci_status",
)

#: ``ci_status`` 的三个取值。
CI_ESTIMABLE: Final[str] = "estimable"
CI_SINGLE_RELEASE: Final[str] = "single_release"
CI_EMPTY_GROUP: Final[str] = "empty_group"


class BootstrapInputError(ValueError):
    """release 级输入违反 bootstrap 契约时抛出。"""


@dataclass(frozen=True)
class StratifiedBootstrap:
    """一次分层 bootstrap 的全部可复核结果。

    属性
    ----
    n_by_kind:
        各类型的原始 release 数 ``n_g``。
    tags_by_kind:
        各类型内按 ``(release_date UTC 升序, tag 升序)`` 冻结的 tag 顺序；
        重采样索引是在这个顺序上的位置索引。
    indices:
        ``{kind: ndarray(B, n_g)}``，每行是对应类型第 ``b`` 次抽到的位置索引；
        ``n_g = 0`` 时形状为 ``(B, 0)``。
    draws:
        ``{kind: ndarray(B, 3)}``，列为 ``Pre/Post/Δ`` 的同一次重采样组内
        算术均值；``n_g = 0`` 时为 NaN。
    """

    seed: int
    n_bootstrap: int
    rng_algorithm: str
    n_by_kind: dict[str, int]
    tags_by_kind: dict[str, tuple[str, ...]]
    indices: dict[str, np.ndarray]
    draws: dict[str, np.ndarray]


def _is_bool(value: object) -> bool:
    return isinstance(value, (bool, np.bool_))


def _as_nonnegative_int(value: object, *, name: str) -> int:
    if _is_bool(value) or not isinstance(value, (int, np.integer)):
        raise BootstrapInputError(f"{name} 必须是非负整数，实际为 {value!r}")
    number = int(value)
    if number < 0:
        raise BootstrapInputError(f"{name} 必须是非负整数，实际为 {value!r}")
    return number


def _validate_group_sizes(group_sizes: Mapping[str, int]) -> dict[str, int]:
    if not isinstance(group_sizes, Mapping):
        raise BootstrapInputError(f"group_sizes 必须是映射，实际为 {type(group_sizes).__name__}")
    unknown = [kind for kind in group_sizes if kind not in RELEASE_TYPES]
    if unknown:
        raise BootstrapInputError(f"group_sizes 含未知发布类型：{unknown}")
    missing = [kind for kind in RELEASE_TYPES if kind not in group_sizes]
    if missing:
        raise BootstrapInputError(f"group_sizes 缺少发布类型：{missing}")
    return {
        kind: _as_nonnegative_int(group_sizes[kind], name=f"group_sizes[{kind!r}]")
        for kind in RELEASE_TYPES
    }


def _validate_bootstrap_options(n_bootstrap: object, seed: object) -> tuple[int, int]:
    if _is_bool(n_bootstrap) or not isinstance(n_bootstrap, (int, np.integer)):
        raise BootstrapInputError(f"n_bootstrap 必须是正整数，实际为 {n_bootstrap!r}")
    draws = int(n_bootstrap)
    if draws <= 0:
        raise BootstrapInputError(f"n_bootstrap 必须是正整数，实际为 {n_bootstrap!r}")
    if _is_bool(seed) or not isinstance(seed, (int, np.integer)):
        raise BootstrapInputError(f"seed 必须是非负整数，实际为 {seed!r}")
    seed_value = int(seed)
    if seed_value < 0:
        raise BootstrapInputError(f"seed 必须是非负整数，实际为 {seed!r}")
    return draws, seed_value


def _is_missing(value: object) -> bool:
    try:
        missing = pd.isna(value)
    except (TypeError, ValueError):
        return False
    return bool(missing) if isinstance(missing, (bool, np.bool_)) else False


def _as_utc_timestamp(value: object, *, tag: str) -> pd.Timestamp:
    if _is_missing(value):
        raise BootstrapInputError(f"tag={tag!r}：release_date 缺失，不能参与 bootstrap")
    try:
        timestamp = pd.Timestamp(value)
    except (TypeError, ValueError) as exc:
        raise BootstrapInputError(
            f"tag={tag!r}：release_date 不是可解析的时间：{value!r}"
        ) from exc
    if pd.isna(timestamp):
        raise BootstrapInputError(f"tag={tag!r}：release_date 缺失，不能参与 bootstrap")
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise BootstrapInputError(
            f"tag={tag!r}：release_date 必须带时区（Z 或 ±HH:MM），不能擅自当作 UTC：{value!r}"
        )
    return timestamp.tz_convert("UTC")


def _as_finite_number(value: object, *, field: str, tag: str) -> float:
    if _is_bool(value) or _is_missing(value):
        raise BootstrapInputError(f"tag={tag!r}：{field} 缺失或为布尔值，必须是有限数值")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise BootstrapInputError(
            f"tag={tag!r}：{field} 必须是有限数值，实际为 {value!r}"
        ) from exc
    if not math.isfinite(number):
        raise BootstrapInputError(f"tag={tag!r}：{field} 必须是有限数值，实际为 {value!r}")
    return number


def prepare_group_metrics(metrics: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """校验 release 级指标，并按类型与冻结顺序返回分组副本。

    返回 ``{kind: DataFrame(tag, pre, post, delta)}``，组内按
    ``(release_date UTC 升序, tag 升序)`` 排序。空组返回 0 行（保留列）。
    不修改入参；任何缺失、重复 tag、非法 kind、无时区时间、非有限指标或
    ``delta != post - pre``（超过 1e-8 的舍入容差）都抛出 :class:`BootstrapInputError`。
    """

    if not isinstance(metrics, pd.DataFrame):
        raise BootstrapInputError(f"metrics 必须是 DataFrame，实际为 {type(metrics).__name__}")
    missing_columns = [
        column for column in BOOTSTRAP_REQUIRED_COLUMNS if column not in metrics.columns
    ]
    if missing_columns:
        raise BootstrapInputError(f"release 级指标表缺少 bootstrap 必需列：{missing_columns}")

    records: list[dict[str, object]] = []
    seen_tags: set[str] = set()
    for _, row in metrics.iterrows():
        raw_tag = row["tag"]
        if _is_missing(raw_tag) or not isinstance(raw_tag, str) or not raw_tag.strip():
            raise BootstrapInputError(f"release 级指标表存在缺失、空白或非字符串 tag：{raw_tag!r}")
        tag = raw_tag
        if tag in seen_tags:
            raise BootstrapInputError(f"release 级指标表 tag={tag!r} 重复：每个 release 只应有一行")
        seen_tags.add(tag)
        raw_kind = row["kind"]
        if _is_missing(raw_kind) or raw_kind not in RELEASE_TYPES:
            raise BootstrapInputError(
                f"tag={tag!r}：kind 必须是 {list(RELEASE_TYPES)} 之一，实际为 {raw_kind!r}"
            )
        values = {
            field: _as_finite_number(row[field], field=field, tag=tag) for field in METRIC_TRIPLE
        }
        if abs(values["delta"] - (values["post"] - values["pre"])) > 1e-8:
            raise BootstrapInputError(
                f"tag={tag!r}：delta={values['delta']!r} 与 post - pre="
                f"{values['post'] - values['pre']!r} 不一致"
            )
        records.append(
            {
                "tag": tag,
                "kind": str(raw_kind),
                "release_date": _as_utc_timestamp(row["release_date"], tag=tag),
                "pre": values["pre"],
                "post": values["post"],
                "delta": values["delta"],
            }
        )

    frame = pd.DataFrame.from_records(
        records, columns=["tag", "kind", "release_date", "pre", "post", "delta"]
    )
    groups: dict[str, pd.DataFrame] = {}
    for kind in RELEASE_TYPES:
        if frame.empty:
            subset = frame.copy()
        else:
            subset = frame.loc[frame["kind"] == kind].sort_values(
                ["release_date", "tag"], kind="mergesort"
            )
        groups[kind] = subset.loc[:, ["tag", "pre", "post", "delta"]].reset_index(drop=True)
    return groups


def draw_stratified_indices(
    group_sizes: Mapping[str, int],
    *,
    n_bootstrap: int = N_BOOTSTRAP,
    seed: int = BOOTSTRAP_SEED,
) -> dict[str, np.ndarray]:
    """按协议 §5.2 的类型顺序与逐次抽样顺序生成重采样位置索引。

    每类内部从 ``0..n_g-1`` 有放回抽取 ``n_g`` 个索引；``n_g=0`` 不抽样。
    返回 ``{kind: int64 ndarray(n_bootstrap, n_g)}``；相同输入、seed 与
    NumPy 版本逐值可复现。
    """

    sizes = _validate_group_sizes(group_sizes)
    draws_count, seed_value = _validate_bootstrap_options(n_bootstrap, seed)
    rng = np.random.Generator(np.random.PCG64(seed_value))
    indices: dict[str, np.ndarray] = {
        kind: np.empty((draws_count, sizes[kind]), dtype=np.int64) for kind in RELEASE_TYPES
    }
    for draw in range(draws_count):
        for kind in RELEASE_TYPES:
            n_releases = sizes[kind]
            if n_releases == 0:
                continue
            indices[kind][draw] = rng.integers(0, n_releases, size=n_releases)
    return indices


def stratified_bootstrap(
    metrics: pd.DataFrame,
    *,
    n_bootstrap: int = N_BOOTSTRAP,
    seed: int = BOOTSTRAP_SEED,
) -> StratifiedBootstrap:
    """对 release 级指标做类型内分层重采样，返回索引与组内均值 draws。

    重采样单位为 release：每个被抽中的 release 带着完整 ``(Pre, Post, Δ)``
    三元组进入样本；同一次抽样同时服务组内区间与两两差值。空组不抽样，
    其 draws 为 NaN；单例组仍按协议抽样但不在此处生成区间（由上层按
    ``ci_status`` 抑制退化 CI）。
    """

    draws_count, seed_value = _validate_bootstrap_options(n_bootstrap, seed)
    groups = prepare_group_metrics(metrics)
    sizes = {kind: int(len(groups[kind])) for kind in RELEASE_TYPES}
    indices = draw_stratified_indices(sizes, n_bootstrap=draws_count, seed=seed_value)
    draws: dict[str, np.ndarray] = {}
    for kind in RELEASE_TYPES:
        n_releases = sizes[kind]
        if n_releases == 0:
            draws[kind] = np.full((draws_count, len(METRIC_TRIPLE)), np.nan, dtype=np.float64)
            continue
        values = groups[kind].loc[:, list(METRIC_TRIPLE)].to_numpy(dtype=np.float64)
        sampled = values[indices[kind]]  # (B, n_g, 3)
        draws[kind] = sampled.mean(axis=1)
    return StratifiedBootstrap(
        seed=seed_value,
        n_bootstrap=draws_count,
        rng_algorithm=RNG_ALGORITHM,
        n_by_kind=sizes,
        tags_by_kind={
            kind: tuple(str(tag) for tag in groups[kind]["tag"].tolist())
            for kind in RELEASE_TYPES
        },
        indices=indices,
        draws=draws,
    )


def percentile_interval(values: np.ndarray, *, level: float = CI_LEVEL) -> tuple[float, float]:
    """按经验分布的百分位返回双侧区间端点（``method="linear"`` 线性插值）。

    输入必须是非空的一维有限数值数组；``level`` 必须满足 ``0 < level < 1``。
    端点顺序固定为 ``(低, 高)``，不进行正态近似、偏差校正或 bootstrap-t。
    """

    if _is_bool(level) or not isinstance(level, (int, float, np.number)):
        raise BootstrapInputError(f"level 必须是 (0, 1) 内的数值，实际为 {level!r}")
    confidence = float(level)
    if not math.isfinite(confidence) or not 0.0 < confidence < 1.0:
        raise BootstrapInputError(f"level 必须是 (0, 1) 内的数值，实际为 {level!r}")
    array = np.asarray(values, dtype=np.float64)
    if array.ndim != 1:
        raise BootstrapInputError(f"percentile_interval 只接受一维数组，实际维度 {array.ndim}")
    if array.size == 0:
        raise BootstrapInputError("percentile_interval 需要非空数组，不能对空重采样求区间")
    if not bool(np.isfinite(array).all()):
        raise BootstrapInputError("percentile_interval 的输入含 NaN 或无穷值")
    alpha = 1.0 - confidence
    lower, upper = np.quantile(
        array, [alpha / 2.0, 1.0 - alpha / 2.0], method=QUANTILE_METHOD
    )
    return float(lower), float(upper)


def _group_ci_status(n_releases: int) -> str:
    if n_releases == 0:
        return CI_EMPTY_GROUP
    if n_releases == 1:
        return CI_SINGLE_RELEASE
    return CI_ESTIMABLE


def _group_summary_from_bootstrap(
    result: StratifiedBootstrap, metrics: pd.DataFrame
) -> pd.DataFrame:
    summary = summarize_release_types(metrics)
    records: list[dict[str, object]] = []
    for row in summary.itertuples(index=False):
        kind = str(row.kind)
        n_releases = int(row.n_releases)
        status = _group_ci_status(n_releases)
        record: dict[str, object] = {
            "kind": kind,
            "n_releases": n_releases,
            "pre": float(row.pre),
            "post": float(row.post),
            "delta": float(row.delta),
        }
        for column_index, metric in enumerate(METRIC_TRIPLE):
            low = high = math.nan
            if status == CI_ESTIMABLE:
                low, high = percentile_interval(result.draws[kind][:, column_index])
            record[f"{metric}_ci_low"] = low
            record[f"{metric}_ci_high"] = high
        record["ci_status"] = status
        records.append(record)
    return pd.DataFrame.from_records(records, columns=list(GROUP_CI_COLUMNS))


def summarize_groups_with_ci(
    metrics: pd.DataFrame,
    *,
    n_bootstrap: int = N_BOOTSTRAP,
    seed: int = BOOTSTRAP_SEED,
) -> pd.DataFrame:
    """返回三组 ``Pre/Post/Δ`` 点估计与百分位 95% CI 的汇总表。

    点估计仍是原始完整样本的组内 release 均值（来自
    :func:`analysis.rq3_release_metrics.summarize_release_types`），不由
    bootstrap 均值替代。列见 :data:`GROUP_CI_COLUMNS`。
    """

    result = stratified_bootstrap(metrics, n_bootstrap=n_bootstrap, seed=seed)
    return _group_summary_from_bootstrap(result, metrics)


def _contrasts_from_bootstrap(
    result: StratifiedBootstrap, metrics: pd.DataFrame
) -> pd.DataFrame:
    summary = summarize_release_types(metrics).set_index("kind")
    records: list[dict[str, object]] = []
    for kind_a, kind_b in CONTRASTS:
        row_a = summary.loc[kind_a]
        row_b = summary.loc[kind_b]
        n_a = int(row_a["n_releases"])
        n_b = int(row_b["n_releases"])
        delta_a = float(row_a["delta"])
        delta_b = float(row_b["delta"])
        estimate = delta_a - delta_b if n_a >= 1 and n_b >= 1 else math.nan
        if n_a >= 2 and n_b >= 2:
            low, high = percentile_interval(
                result.draws[kind_a][:, 2] - result.draws[kind_b][:, 2]
            )
            status = CI_ESTIMABLE
        else:
            low = high = math.nan
            status = CI_EMPTY_GROUP if n_a == 0 or n_b == 0 else CI_SINGLE_RELEASE
        records.append(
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
    return pd.DataFrame.from_records(records, columns=list(CONTRAST_COLUMNS))


def bootstrap_inference(
    metrics: pd.DataFrame,
    *,
    n_bootstrap: int = N_BOOTSTRAP,
    seed: int = BOOTSTRAP_SEED,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """从**同一套重采样**返回（三组带 95% CI 的汇总，三个两两 Δ 差值）。

    点估计取原始完整样本；组内区间与差值区间都由同一次
    :func:`stratified_bootstrap` 的 draws 计算，不重复抽样。
    """

    result = stratified_bootstrap(metrics, n_bootstrap=n_bootstrap, seed=seed)
    return _group_summary_from_bootstrap(result, metrics), _contrasts_from_bootstrap(
        result, metrics
    )


def compute_contrasts(
    metrics: pd.DataFrame,
    *,
    n_bootstrap: int = N_BOOTSTRAP,
    seed: int = BOOTSTRAP_SEED,
) -> pd.DataFrame:
    """返回三个预设方向的两两 ``Δ`` 均值差及其百分位 95% CI。

    主对比为 ``Δ̄_a − Δ̄_b``（``Δ_r = Post_r − Pre_r``），不是 ``Post`` 的
    组间差；区间来自与组内汇总相同的分层 release 级重采样。
    """

    result = stratified_bootstrap(metrics, n_bootstrap=n_bootstrap, seed=seed)
    return _contrasts_from_bootstrap(result, metrics)


def weekly_profiles_with_ci(
    windows: pd.DataFrame,
    *,
    n_bootstrap: int = N_BOOTSTRAP,
    seed: int = BOOTSTRAP_SEED,
) -> pd.DataFrame:
    """计算三型周对齐曲线的点估计与每个偏移的百分位 95% CI（D7 R4）。

    * 点估计沿用 :func:`analysis.rq3_release_metrics.weekly_ratio_profiles`：
      每个 ``kind × week_offset`` 上组内 release 的周 ratio 等权均值；ratio 用
      未舍入的 ``bug_count / baseline_weekly_bugs`` 重新相除。
    * 区间用与主汇总/两两对比相同 seed、类型顺序和次数的主分层重采样：每次
      在类型内有放回抽取 ``n_g`` 个 release，被抽中的 release 带着整条 16 周
      ratio 曲线进入该次重采样，随后对该类型在该偏移上的 release 等权均值取
      2.5%/97.5% 经验分位数。不是按周独立重采样，也不是对原始 issue 合池。
    * ``n_g=0`` 点/区间均 NA（``empty_group``）；``n_g=1`` 点估计照报但 CI NA
      （``single_release``，不报假窄区间）；``n_g>=2`` 按百分位报告区间。

    这是协议 §4.4 的**辅助描述量**，用于分组事件图的区间带；主对比仍是
    D7 R3 的两两 ``Δ̄`` 差值。不宣称显著或因果。输出列见
    :data:`PROFILE_CI_COLUMNS`，固定 3 × 16 = 48 行。
    """

    points = weekly_ratio_profiles(windows)
    metrics = release_level_metrics(windows)
    result = stratified_bootstrap(metrics, n_bootstrap=n_bootstrap, seed=seed)
    ratio_lookup: dict[tuple[str, int], float] = {}
    for _, row in windows.iterrows():
        ratio_lookup[(str(row["tag"]), int(row["week_offset"]))] = float(
            row["bug_count"]
        ) / float(row["baseline_weekly_bugs"])

    records: list[dict[str, object]] = []
    for kind in RELEASE_TYPES:
        tags = result.tags_by_kind[kind]
        n_releases = len(tags)
        status = _group_ci_status(n_releases)
        subset = points.loc[points["kind"] == kind].sort_values("week_offset")
        draw_means: np.ndarray | None = None
        if n_releases > 0:
            matrix = np.array(
                [
                    [ratio_lookup[(tag, offset)] for offset in EXPECTED_OFFSETS]
                    for tag in tags
                ],
                dtype=np.float64,
            )
            draw_means = matrix[result.indices[kind]].mean(axis=1)
        for position, offset in enumerate(EXPECTED_OFFSETS):
            point_row = subset.iloc[position]
            if int(point_row["week_offset"]) != offset:
                raise BootstrapInputError(
                    f"{kind} 周对齐曲线偏移顺序异常：期望 {offset}，实际 {point_row['week_offset']}"
                )
            if status == CI_ESTIMABLE and draw_means is not None:
                low, high = percentile_interval(draw_means[:, position])
            else:
                low = high = math.nan
            records.append(
                {
                    "kind": kind,
                    "week_offset": offset,
                    "n_releases": int(point_row["n_releases"]),
                    "mean_ratio": float(point_row["mean_ratio"]),
                    "ci_low": low,
                    "ci_high": high,
                    "ci_status": status,
                }
            )
    frame = pd.DataFrame.from_records(records, columns=list(PROFILE_CI_COLUMNS))
    frame["week_offset"] = frame["week_offset"].astype("int64")
    frame["n_releases"] = frame["n_releases"].astype("int64")
    return frame


def bootstrap_provenance(
    *, n_bootstrap: int = N_BOOTSTRAP, seed: int = BOOTSTRAP_SEED
) -> dict[str, object]:
    """返回应写入伴随元数据的 seed/次数/算法/库版本记录。"""

    draws_count, seed_value = _validate_bootstrap_options(n_bootstrap, seed)
    return {
        "seed": seed_value,
        "n_bootstrap": draws_count,
        "ci_level": CI_LEVEL,
        "ci_method": CI_METHOD,
        "lower_quantile": CI_LOWER_QUANTILE,
        "upper_quantile": CI_UPPER_QUANTILE,
        "quantile_method": QUANTILE_METHOD,
        "rng_algorithm": RNG_ALGORITHM,
        "numpy_version": np.__version__,
    }


__all__ = [
    "BOOTSTRAP_REQUIRED_COLUMNS",
    "BOOTSTRAP_SEED",
    "CI_EMPTY_GROUP",
    "CI_ESTIMABLE",
    "CI_LEVEL",
    "CI_METHOD",
    "CI_SINGLE_RELEASE",
    "CONTRASTS",
    "CONTRAST_COLUMNS",
    "GROUP_CI_COLUMNS",
    "N_BOOTSTRAP",
    "PROFILE_CI_COLUMNS",
    "QUANTILE_METHOD",
    "RNG_ALGORITHM",
    "BootstrapInputError",
    "StratifiedBootstrap",
    "bootstrap_inference",
    "bootstrap_provenance",
    "compute_contrasts",
    "draw_stratified_indices",
    "percentile_interval",
    "prepare_group_metrics",
    "stratified_bootstrap",
    "summarize_groups_with_ci",
    "weekly_profiles_with_ci",
]
