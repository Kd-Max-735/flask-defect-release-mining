"""Flask 缺陷规则的可用性诊断（不冒充人工标注）。

原 P2 交付分析的是 GitLab Runner，且其 120 条标注不能用于 Flask。
本模块只使用 Flask 冻结 ``issues.csv`` 中已有的标签与标题关键词两列：

* 在有标签的 issue 上，把 ``is_bug_label`` 当作**参照**，评价
  ``is_bug_keyword`` 的一致程度（混淆矩阵、precision/recall/F1、Cohen's κ）；
* 标签覆盖不全、标签本身也可能漏标，因此这只是“两种仓库信号的一致性”，
  不是人工金标准，也不能把 κ 写成标注者间信度；
* 没有标签时，主规则 ``is_bug`` 使用关键词；未标注部分没有任何人工复核，
  结论仍限定为“规则识别出的缺陷 issue”。

后续若完成双人独立人工标注与仲裁，应另交标注文件、κ 和规则指标，不能由
本模块的结果替代。
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Final

import numpy as np
import pandas as pd

KAPPA_BOOTSTRAP_N: Final[int] = 10_000
KAPPA_BOOTSTRAP_SEED: Final[int] = 20261227
REQUIRED_COLUMNS: Final[tuple[str, ...]] = (
    "kind",
    "label_count",
    "is_bug_label",
    "is_bug_keyword",
    "is_bug",
)


class DefectAuditInputError(ValueError):
    """缺陷规则诊断的输入不满足契约。"""


def _as_bool(series: pd.Series, *, name: str) -> pd.Series:
    if pd.api.types.is_bool_dtype(series):
        return series.fillna(False).astype(bool)
    text = series.astype(str).str.strip().str.lower()
    truthy = {"true", "1", "1.0", "yes"}
    falsy = {"false", "0", "0.0", "no", ""}
    unknown = ~text.isin(truthy | falsy)
    if unknown.any():
        raise DefectAuditInputError(
            f"{name} 存在无法解析的布尔值：{sorted(series[unknown].astype(str).unique())[:5]}"
        )
    return text.isin(truthy)


def binary_metrics(reference: Sequence[int], prediction: Sequence[int]) -> dict[str, float | int]:
    """二分类混淆矩阵与指标；1 是缺陷/正类。"""

    if len(reference) != len(prediction) or len(reference) == 0:
        raise DefectAuditInputError("reference/prediction 必须等长且非空")
    gold = [int(value) for value in reference]
    pred = [int(value) for value in prediction]
    if any(value not in (0, 1) for value in gold + pred):
        raise DefectAuditInputError("reference/prediction 必须是 0/1")
    tp = sum(g == 1 and p == 1 for g, p in zip(gold, pred))
    tn = sum(g == 0 and p == 0 for g, p in zip(gold, pred))
    fp = sum(g == 0 and p == 1 for g, p in zip(gold, pred))
    fn = sum(g == 1 and p == 0 for g, p in zip(gold, pred))
    precision = tp / (tp + fp) if tp + fp else float("nan")
    recall = tp / (tp + fn) if tp + fn else float("nan")
    specificity = tn / (tn + fp) if tn + fp else float("nan")
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "tp": tp,
        "tn": tn,
        "fp": fp,
        "fn": fn,
        "accuracy": (tp + tn) / len(gold),
        "precision": precision,
        "recall": recall,
        "specificity": specificity,
        "f1": f1,
    }


def cohen_kappa(first: Sequence[int], second: Sequence[int]) -> dict[str, float | int]:
    """两个二分类判定的 Cohen's κ（以观测一致率与期望一致率计算）。"""

    if len(first) != len(second) or len(first) == 0:
        raise DefectAuditInputError("annotation sequences 必须等长且非空")
    a = [int(value) for value in first]
    b = [int(value) for value in second]
    if any(value not in (0, 1) for value in a + b):
        raise DefectAuditInputError("annotation sequences 必须是 0/1")
    n = len(a)
    observed = sum(x == y for x, y in zip(a, b)) / n
    expected = (sum(a) * sum(b) + (n - sum(a)) * (n - sum(b))) / (n * n)
    if abs(1 - expected) < 1e-15:
        kappa = float("nan")
    else:
        kappa = (observed - expected) / (1 - expected)
    return {
        "n": n,
        "observed_agreement": observed,
        "expected_agreement": expected,
        "kappa": kappa,
    }


DEFECT_DEFINITIONS: Final[tuple[tuple[str, str, str], ...]] = (
    (
        "shared_rule",
        "主口径：有标签用标签，无标签退回标题关键词",
        "is_bug（共享规则）",
    ),
    (
        "keyword_only",
        "仅标题关键词",
        "is_bug_keyword",
    ),
    (
        "label_only",
        "仅仓库缺陷标签（无标签视为非缺陷）",
        "is_bug_label",
    ),
    (
        "label_or_keyword",
        "标签或标题关键词（并集）",
        "is_bug_label OR is_bug_keyword",
    ),
    (
        "label_and_keyword",
        "标签且标题关键词（交集）",
        "is_bug_label AND is_bug_keyword",
    ),
)


def bootstrap_kappa_ci(
    first: Sequence[int],
    second: Sequence[int],
    *,
    n_bootstrap: int = KAPPA_BOOTSTRAP_N,
    seed: int = KAPPA_BOOTSTRAP_SEED,
    ci_level: float = 0.95,
) -> dict[str, float | int | str]:
    """对配对标注做 release 无关的 percentile bootstrap，给出 κ 的区间。

    κ 在小样本或类别极不均衡时分布偏斜，单一点估计不足以表达不确定性。
    这里按样本编号配对重采样，保留两名标注者对同一条 issue 的配对结构。
    """

    if len(first) != len(second) or len(first) == 0:
        raise DefectAuditInputError("annotation sequences 必须等长且非空")
    a = np.asarray([int(value) for value in first], dtype=np.int8)
    b = np.asarray([int(value) for value in second], dtype=np.int8)
    if np.any((a != 0) & (a != 1)) or np.any((b != 0) & (b != 1)):
        raise DefectAuditInputError("annotation sequences 必须是 0/1")
    if n_bootstrap < 1:
        raise DefectAuditInputError("n_bootstrap 必须为正整数")
    if not 0 < ci_level < 1:
        raise DefectAuditInputError("ci_level 必须位于 (0, 1)")
    point = float(cohen_kappa(a.tolist(), b.tolist())["kappa"])
    if not math.isfinite(point):
        return {
            "ci_low": float("nan"),
            "ci_high": float("nan"),
            "ci_level": ci_level,
            "ci_method": "percentile",
            "ci_seed": seed,
            "ci_n_bootstrap": n_bootstrap,
            "ci_valid_resamples": 0,
            "ci_status": "not_estimable",
        }
    rng = np.random.Generator(np.random.PCG64(seed))
    n = len(a)
    values = np.empty(n_bootstrap, dtype=float)
    chunk = min(5000, n_bootstrap)
    cursor = 0
    while cursor < n_bootstrap:
        size = min(chunk, n_bootstrap - cursor)
        indices = rng.integers(0, n, size=(size, n))
        aa = a[indices]
        bb = b[indices]
        observed = (aa == bb).mean(axis=1)
        mean_a = aa.mean(axis=1)
        mean_b = bb.mean(axis=1)
        expected = mean_a * mean_b + (1.0 - mean_a) * (1.0 - mean_b)
        denom = 1.0 - expected
        valid = denom > 1e-15
        batch = np.full(size, np.nan, dtype=float)
        batch[valid] = (observed[valid] - expected[valid]) / denom[valid]
        values[cursor : cursor + size] = batch
        cursor += size
    valid_values = values[np.isfinite(values)]
    alpha = (1.0 - ci_level) / 2.0
    if len(valid_values) < max(1, int(0.95 * n_bootstrap)):
        low = high = float("nan")
        status = "not_estimable"
    else:
        low, high = np.quantile(
            valid_values, [alpha, 1.0 - alpha], method="linear"
        )
        low, high = float(low), float(high)
        status = "estimable"
    return {
        "ci_low": low,
        "ci_high": high,
        "ci_level": ci_level,
        "ci_method": "percentile",
        "ci_seed": seed,
        "ci_n_bootstrap": n_bootstrap,
        "ci_valid_resamples": int(len(valid_values)),
        "ci_status": status,
    }


def defect_definition_masks(issues: pd.DataFrame) -> dict[str, pd.Series]:
    """返回 RQ2 缺陷口径敏感性分析使用的互斥命名布尔序列。

    这里故意保留五种口径而不只重算主口径：标签覆盖率低、标签可能漏标，
    标题关键词又可能把提问误判为缺陷，敏感性表用于展示规则选择对结果的影响。
    """

    required = ("is_bug_label", "is_bug_keyword", "is_bug")
    missing = [column for column in required if column not in issues.columns]
    if missing:
        raise DefectAuditInputError(f"issues 缺少列：{missing}")
    label = _as_bool(issues["is_bug_label"], name="is_bug_label").astype(bool)
    keyword = _as_bool(issues["is_bug_keyword"], name="is_bug_keyword").astype(bool)
    shared = _as_bool(issues["is_bug"], name="is_bug").astype(bool)
    return {
        "shared_rule": shared,
        "keyword_only": keyword,
        "label_only": label,
        "label_or_keyword": label | keyword,
        "label_and_keyword": label & keyword,
    }


def diagnose_flask_rule(issues: pd.DataFrame) -> dict[str, object]:
    """只用 Flask issue 表计算标签/关键词规则的一致性诊断。"""

    missing = [column for column in REQUIRED_COLUMNS if column not in issues.columns]
    if missing:
        raise DefectAuditInputError(f"issues 缺少列：{missing}")
    frame = issues.loc[issues["kind"].astype(str).eq("issue")].copy()
    if frame.empty:
        raise DefectAuditInputError("没有 kind=issue 的记录")
    for column in ("is_bug_label", "is_bug_keyword", "is_bug"):
        frame[column] = _as_bool(frame[column], name=column)
    label_count = pd.to_numeric(frame["label_count"], errors="coerce")
    if label_count.isna().any() or (label_count < 0).any():
        raise DefectAuditInputError("label_count 必须是非负数值")
    has_any_label = label_count.gt(0)
    if not has_any_label.any():
        raise DefectAuditInputError("没有带标签的 issue，无法比较标签与关键词信号")
    labeled = frame.loc[has_any_label]
    unlabeled = frame.loc[~has_any_label]
    reference = labeled["is_bug_label"].astype(int)
    prediction = labeled["is_bug_keyword"].astype(int)
    metrics = binary_metrics(reference.tolist(), prediction.tolist())
    kappa = cohen_kappa(reference.tolist(), prediction.tolist())

    overall = {
        "issue_count": int(len(frame)),
        "labeled_count": int(len(labeled)),
        "unlabeled_count": int(len(unlabeled)),
        "label_coverage": float(has_any_label.mean()),
        "label_bug_count": int(frame["is_bug_label"].sum()),
        "keyword_bug_count": int(frame["is_bug_keyword"].sum()),
        "selected_rule_bug_count": int(frame["is_bug"].sum()),
        "selected_rule_bug_share": float(frame["is_bug"].mean()),
        "unlabeled_keyword_bug_count": int(unlabeled["is_bug"].sum()),
        "is_bug_matches_label_when_labeled": bool(
            frame.loc[has_any_label, "is_bug"].equals(frame.loc[has_any_label, "is_bug_label"])
        ),
    }
    labeled_vs_keyword = {
        "reference": "is_bug_label（仓库标签，仅作参照，不是人工金标准）",
        "prediction": "is_bug_keyword（标题关键词）",
        "n": int(len(labeled)),
        **metrics,
        **{key: kappa[key] for key in ("observed_agreement", "expected_agreement", "kappa")},
    }
    return {
        "overall": overall,
        "labeled_vs_keyword": labeled_vs_keyword,
        "notes": [
            "有标签时 is_bug 取 is_bug_label，故 is_bug 与标签在有标签子集完全一致是构造使然，不是验证结果。",
            f"标签覆盖为 {has_any_label.mean():.2%}，且标签可能漏标/过时；"
            "κ 描述标签与关键词两种仓库信号的一致性，不是人工标注者间信度。",
            f"无标签的 {len(unlabeled)} 条 issue 由标题关键词单独判定，尚无人工复核。",
        ],
    }


__all__ = [
    "DEFECT_DEFINITIONS",
    "KAPPA_BOOTSTRAP_N",
    "KAPPA_BOOTSTRAP_SEED",
    "REQUIRED_COLUMNS",
    "DefectAuditInputError",
    "binary_metrics",
    "bootstrap_kappa_ci",
    "cohen_kappa",
    "defect_definition_masks",
    "diagnose_flask_rule",
]
