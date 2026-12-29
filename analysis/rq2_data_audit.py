"""RQ2 数据采集、筛选与入组流程审计。

本模块只汇总已冻结的结构化输入，不访问网络、不读取 issue 正文。
输出每个筛选步骤的计数、分母和比例，避免把原始 PR、非缺陷 issue 或
不合格 release 混入发布效应样本。
"""

from __future__ import annotations

from typing import Final

import pandas as pd

ANALYSIS_START: Final[pd.Timestamp] = pd.Timestamp("2015-01-01T00:00:00Z")
FLOW_COLUMNS: Final[tuple[str, ...]] = (
    "stage",
    "step",
    "count",
    "denominator",
    "fraction",
    "notes",
)
REQUIRED_ISSUE_COLUMNS: Final[tuple[str, ...]] = (
    "kind",
    "is_bug_label",
    "is_bug_keyword",
    "is_bug",
    "label_count",
)


class DataFlowInputError(ValueError):
    """RQ2 数据流程审计输入不满足契约。"""


def _as_bool(series: pd.Series, *, name: str) -> pd.Series:
    if pd.api.types.is_bool_dtype(series):
        return series.fillna(False).astype(bool)
    text = series.astype(str).str.strip().str.lower()
    truthy = {"true", "1", "1.0", "yes"}
    falsy = {"false", "0", "0.0", "no", ""}
    unknown = ~text.isin(truthy | falsy)
    if unknown.any():
        raise DataFlowInputError(
            f"{name} 存在无法解析的布尔值：{sorted(series[unknown].astype(str).unique())[:5]}"
        )
    return text.isin(truthy)


def _row(
    stage: str,
    step: str,
    count: int,
    denominator: int | None,
    notes: str,
) -> dict[str, object]:
    fraction = None if denominator in (None, 0) else count / denominator
    return {
        "stage": stage,
        "step": step,
        "count": int(count),
        "denominator": None if denominator is None else int(denominator),
        "fraction": fraction,
        "notes": notes,
    }


def build_rq2_data_flow(
    issues: pd.DataFrame,
    inventory: pd.DataFrame,
    diagnostics: pd.DataFrame,
    *,
    analysis_start: pd.Timestamp | str = ANALYSIS_START,
) -> pd.DataFrame:
    """把 RQ2 从原始记录到主分析队列的筛选过程展开为可审计长表。"""

    missing_issues = sorted(set(REQUIRED_ISSUE_COLUMNS) - set(issues.columns))
    if missing_issues:
        raise DataFlowInputError(f"issues 缺少列：{missing_issues}")
    missing_inventory = sorted({"tag", "release_date"} - set(inventory.columns))
    if missing_inventory:
        raise DataFlowInputError(f"inventory 缺少列：{missing_inventory}")
    required_diag = {
        "tag",
        "coverage_complete",
        "window_complete",
        "overlaps_any",
        "low_baseline",
        "greedy_nonoverlap",
    }
    missing_diag = sorted(required_diag - set(diagnostics.columns))
    if missing_diag:
        raise DataFlowInputError(f"diagnostics 缺少列：{missing_diag}")
    if diagnostics["tag"].astype(str).duplicated().any():
        raise DataFlowInputError("diagnostics 的 tag 必须唯一")

    frame = issues.copy()
    for column in ("is_bug_label", "is_bug_keyword", "is_bug"):
        frame[column] = _as_bool(frame[column], name=column)
    label_count = pd.to_numeric(frame["label_count"], errors="coerce")
    if label_count.isna().any() or (label_count < 0).any():
        raise DataFlowInputError("label_count 必须是非负数值")
    is_issue = frame["kind"].astype(str).eq("issue")
    issue_frame = frame.loc[is_issue]
    labeled = issue_frame.loc[label_count.loc[is_issue].gt(0)]
    rule_bugs = issue_frame.loc[issue_frame["is_bug"]]
    fallback_bugs = rule_bugs.loc[~label_count.loc[rule_bugs.index].gt(0)]

    total_rows = len(frame)
    rows = [
        _row(
            "collection",
            "api_rows_all",
            total_rows,
            None,
            "GitHub /issues 端点返回的 issue 与 PR 记录总数",
        ),
        _row(
            "collection",
            "pull_requests_excluded",
            int((~is_issue).sum()),
            total_rows,
            "存在 pull_request 字段，RQ2 事件计数不使用 PR",
        ),
        _row(
            "collection",
            "issue_rows_retained",
            len(issue_frame),
            total_rows,
            "仅保留 kind == issue",
        ),
        _row(
            "defect_rule",
            "issues_with_any_label",
            len(labeled),
            len(issue_frame),
            "至少有一个 GitHub 标签，用于规则可用性诊断",
        ),
        _row(
            "defect_rule",
            "issues_bug_label",
            int(issue_frame["is_bug_label"].sum()),
            len(issue_frame),
            "标签命中共享缺陷标签词表",
        ),
        _row(
            "defect_rule",
            "issues_bug_keyword",
            int(issue_frame["is_bug_keyword"].sum()),
            len(issue_frame),
            "标题命中共享缺陷关键词模式",
        ),
        _row(
            "defect_rule",
            "rule_selected_bug_issues",
            len(rule_bugs),
            len(issue_frame),
            "有标签时取标签，无标签时退回标题关键词",
        ),
        _row(
            "defect_rule",
            "rule_bugs_by_keyword_fallback",
            len(fallback_bugs),
            len(rule_bugs),
            "规则缺陷中无任何标签、仅靠标题关键词入组的数量",
        ),
    ]

    release_dates = pd.to_datetime(inventory["release_date"], utc=True, errors="raise")
    start = pd.Timestamp(analysis_start)
    start = start.tz_localize("UTC") if start.tzinfo is None else start.tz_convert("UTC")
    candidate_count = int(release_dates.ge(start).sum())
    candidate_tags = set(inventory.loc[release_dates.ge(start), "tag"].astype(str))
    diag_tags = set(diagnostics["tag"].astype(str))
    eligible = diagnostics.loc[diagnostics["tag"].astype(str).isin(candidate_tags)]
    if set(eligible["tag"].astype(str)) != candidate_tags:
        absent = sorted(candidate_tags - diag_tags)
        raise DataFlowInputError(f"diagnostics 未覆盖候选 release：{absent[:5]}")

    rows.extend(
        [
            _row(
                "release_filter",
                "formal_releases_all",
                len(inventory),
                None,
                "共享正式发布清单中的 x.y / x.y.z 标签",
            ),
            _row(
                "release_filter",
                "releases_before_analysis_start",
                int((~release_dates.ge(start)).sum()),
                len(inventory),
                "早于 2015-01-01 的正式发布不进入 RQ2",
            ),
            _row(
                "release_filter",
                "candidate_releases_since_2015",
                candidate_count,
                len(inventory),
                "2015-01-01 起的正式发布候选集",
            ),
            _row(
                "release_filter",
                "window_complete_releases",
                int(eligible["window_complete"].astype(bool).sum()),
                candidate_count,
                "16 个周偏移齐全",
            ),
            _row(
                "release_filter",
                "coverage_complete_releases",
                int(eligible["coverage_complete"].astype(bool).sum()),
                candidate_count,
                "冻结观察区间覆盖所需基线及事件窗",
            ),
            _row(
                "diagnostics",
                "releases_overlapping_any",
                int(eligible["overlaps_any"].astype(bool).sum()),
                candidate_count,
                "事件窗与至少一个其他 release 的事件窗重叠",
            ),
            _row(
                "diagnostics",
                "low_baseline_releases",
                int(eligible["low_baseline"].astype(bool).sum()),
                candidate_count,
                "主基线周均规则缺陷数低于 1",
            ),
            _row(
                "diagnostics",
                "greedy_nonoverlap_releases",
                int(eligible["greedy_nonoverlap"].astype(bool).sum()),
                candidate_count,
                "按发布日期贪心保留的日历非重叠子集",
            ),
        ]
    )
    result = pd.DataFrame.from_records(rows, columns=list(FLOW_COLUMNS))
    result["denominator"] = pd.array(result["denominator"], dtype="Int64")
    return result


__all__ = [
    "ANALYSIS_START",
    "FLOW_COLUMNS",
    "DataFlowInputError",
    "build_rq2_data_flow",
]
