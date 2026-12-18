"""RQ3 事件窗口输入的契约、读取与完整性校验（D3）。

P2 的 ``data/processed/rq2_event_windows.csv`` 是 RQ3 唯一的逐周事件窗口输入。
本模块只负责三件事：

1. 按明确的契约读取并规范化 P2 的窗口表；**不重新计数、不复制 P2 的计数逻辑**；
2. 把 P2 的 ``kind`` 与共享的 ``analysis.release_types.classify_release`` 连接，
   主口径统一使用共享分类器的结果，P2 原值保留为 ``kind_p2`` 供对账；
3. 检查窗口完整性、类型有效、基线/ratio 可复算，并与独立重算的缺陷数对账。

契约（协议 ``docs/rq3-release-type-plan.md`` §3.4–§3.7，v1.2）：

* 必需列：``tag``、``release_date``、``kind``、``week_offset``、``bug_count``、
  ``baseline_weekly_bugs``、``ratio``（与 ``docs/data-dictionary.md`` 一致）。
* ``tag``：通过共享 ``RELEASE_TAG_RE`` 的正式标签字符串。
* ``release_date``：带显式 UTC 偏移的 ISO 8601 时间；读取后一律归一为 UTC。
  无时区的“本地时间”直接报错，不擅自假定为 UTC。
* ``kind``：``major`` / ``minor`` / ``patch`` 三者之一。读取器保留 P2 输入值；
  RQ3 主口径请调用 :func:`attach_shared_kind` 使用共享分类器的 ``kind``。
* ``week_offset``：整数；主窗口恰为 ``-8…+7`` 共 16 个。
* ``bug_count``：非负整数；``baseline_weekly_bugs``：有限非负数；
  ``ratio``：有限非负数或空值（空值只用于基线为 0 的未定义情况）。

额外列不进入结果；读取器只返回上述 7 个必需列。
"""

from __future__ import annotations

import csv
import math
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from analysis.release_types import RELEASE_TYPES, classify_release, is_release_tag

WINDOW_WEEKS = 8
#: 主事件窗口 offsets：-8, -7, ..., +7，共 16 个周桶（左闭右开）。
EXPECTED_OFFSETS: tuple[int, ...] = tuple(range(-WINDOW_WEEKS, WINDOW_WEEKS))
BASELINE_WEEKS = 26
BASELINE_BUCKETS = BASELINE_WEEKS - WINDOW_WEEKS  # 18

#: P2 现有 CSV 的 baseline_weekly_bugs / ratio 保留 3 位小数，复算容差按半个末位。
ROUNDING_HALF_UNIT = 0.0005

#: P2 ``rq2_event_windows.csv`` 的必需字段（与 docs/data-dictionary.md 一致）。
REQUIRED_COLUMNS: tuple[str, ...] = (
    "tag",
    "release_date",
    "kind",
    "week_offset",
    "bug_count",
    "baseline_weekly_bugs",
    "ratio",
)

_INTEGER_PATTERN = re.compile(r"[+-]?\d+")


class EventWindowContractError(ValueError):
    """事件窗口输入违反契约时抛出；消息带行号、tag 与 week_offset 方便定位。"""


def _row_context(line_number: int, tag: object, week_offset: object) -> str:
    return f"第 {line_number} 行（tag={tag!r}, week_offset={week_offset!r}）"


def _parse_release_date(raw: object, context: str) -> datetime:
    """严格解析带时区的 ISO 8601 时间并转为 UTC；无时区不猜测。"""

    if not isinstance(raw, str) or not raw.strip():
        raise EventWindowContractError(
            f"{context}：release_date 不能为空，必须是带 UTC 偏移的 ISO 8601 时间"
        )
    text = raw.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise EventWindowContractError(
            f"{context}：release_date 不是可解析的 ISO 8601 时间：{raw!r}"
        ) from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise EventWindowContractError(
            f"{context}：release_date 必须带 UTC 偏移（Z 或 ±HH:MM），"
            f"不能把无时区时间当 UTC：{raw!r}"
        )
    return parsed.astimezone(timezone.utc)


def _parse_integer(raw: object, field: str, context: str) -> int:
    text = raw.strip() if isinstance(raw, str) else ""
    if not _INTEGER_PATTERN.fullmatch(text):
        raise EventWindowContractError(f"{context}：{field} 必须是整数，实际为 {raw!r}")
    return int(text)


def _parse_number(
    raw: object,
    field: str,
    context: str,
    *,
    allow_blank: bool = False,
) -> float:
    text = raw.strip() if isinstance(raw, str) else ""
    if allow_blank and text == "":
        return float("nan")
    try:
        number = float(text)
    except ValueError as exc:
        raise EventWindowContractError(
            f"{context}：{field} 必须是数值，实际为 {raw!r}"
        ) from exc
    if not math.isfinite(number):
        raise EventWindowContractError(f"{context}：{field} 必须是有限数值，实际为 {raw!r}")
    if number < 0:
        raise EventWindowContractError(f"{context}：{field} 不能为负，实际为 {raw!r}")
    return number


def read_rq2_event_windows(path: str | Path) -> pd.DataFrame:
    """读取并规范化 P2 的 ``rq2_event_windows.csv``（只校验契约，不重算计数）。

    返回值只包含 :data:`REQUIRED_COLUMNS` 七列，``release_date`` 为带 UTC 的
    datetime，``week_offset`` / ``bug_count`` 为 int64，
    ``baseline_weekly_bugs`` / ``ratio`` 为 float64（ratio 空值为 NaN）。
    ``kind`` 是 P2 输入里的原值；主口径请继续调用 :func:`attach_shared_kind`。
    """

    source = Path(path)
    if not source.exists():
        raise EventWindowContractError(f"找不到事件窗口输入：{source}")

    with source.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        fieldnames = reader.fieldnames
        if fieldnames is None:
            raise EventWindowContractError(f"事件窗口表 {source} 为空（没有表头）")
        missing = [column for column in REQUIRED_COLUMNS if column not in fieldnames]
        if missing:
            raise EventWindowContractError(
                f"事件窗口表 {source} 缺少必需列：{missing}；"
                f"必需列为：{list(REQUIRED_COLUMNS)}"
            )

        records: list[dict[str, object]] = []
        for row in reader:
            line_number = reader.line_num
            tag = row.get("tag", "")
            context = _row_context(line_number, tag, row.get("week_offset"))
            if not is_release_tag(tag):
                raise EventWindowContractError(
                    f"{context}：tag 必须是共享 RELEASE_TAG_RE 的正式发布标签（x.y 或 x.y.z），"
                    f"实际为 {tag!r}"
                )
            kind = row.get("kind", "")
            if kind not in RELEASE_TYPES:
                raise EventWindowContractError(
                    f"{context}：kind 必须是 {list(RELEASE_TYPES)} 之一，实际为 {kind!r}"
                )
            release_date = _parse_release_date(row.get("release_date"), context)
            week_offset = _parse_integer(row.get("week_offset"), "week_offset", context)
            bug_count = _parse_integer(row.get("bug_count"), "bug_count", context)
            if bug_count < 0:
                raise EventWindowContractError(
                    f"{context}：bug_count 不能为负，实际为 {bug_count}"
                )
            baseline = _parse_number(
                row.get("baseline_weekly_bugs"), "baseline_weekly_bugs", context
            )
            ratio = _parse_number(row.get("ratio"), "ratio", context, allow_blank=True)
            records.append(
                {
                    "tag": tag,
                    "release_date": release_date,
                    "kind": kind,
                    "week_offset": week_offset,
                    "bug_count": bug_count,
                    "baseline_weekly_bugs": baseline,
                    "ratio": ratio,
                }
            )

    if not records:
        raise EventWindowContractError(f"事件窗口表 {source} 没有数据行（只有表头或为空）")

    frame = pd.DataFrame.from_records(records, columns=list(REQUIRED_COLUMNS))
    frame["release_date"] = pd.to_datetime(frame["release_date"], utc=True)
    for column in ("week_offset", "bug_count"):
        frame[column] = frame[column].astype("int64")
    for column in ("baseline_weekly_bugs", "ratio"):
        frame[column] = frame[column].astype("float64")
    return frame


def attach_shared_kind(windows: pd.DataFrame) -> pd.DataFrame:
    """把共享分类器的 ``kind`` 连接到窗口表，保留 P2 原 kind 供对账。

    返回新表（不修改入参）：``kind`` 一律由
    ``analysis.release_types.classify_release(tag)`` 重新判定；P2 原始值保存在
    ``kind_p2``，两者是否一致写入布尔列 ``kind_agrees``。重复调用幂等，
    ``kind_p2`` 始终保留第一次传入的 P2 原值。
    """

    missing = [column for column in ("tag", "kind") if column not in windows.columns]
    if missing:
        raise EventWindowContractError(f"窗口表缺少列，无法连接共用 kind：{missing}")

    result = windows.copy()
    if "kind_p2" not in result.columns:
        result["kind_p2"] = result["kind"]
    result["kind"] = [classify_release(tag) for tag in result["tag"]]
    result["kind_agrees"] = result["kind"].astype(str) == result["kind_p2"].astype(str)
    return result


@dataclass(frozen=True)
class WindowIssue:
    """一条可定位的窗口校验问题。"""

    code: str
    message: str
    tag: str | None = None
    week_offset: int | None = None

    def __str__(self) -> str:
        return f"[{self.code}] {self.message}"


class EventWindowValidationError(ValueError):
    """窗口完整性/对账校验失败时抛出，携带全部可定位的问题。"""

    def __init__(self, problems: list[WindowIssue] | tuple[WindowIssue, ...]) -> None:
        self.problems = tuple(problems)
        detail = "\n".join(str(problem) for problem in self.problems)
        super().__init__(f"事件窗口校验失败 {len(self.problems)} 项：\n{detail}")


def _missing(value: object) -> bool:
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def _coerce_integer(value: object) -> int | None:
    """把数值/字符串值规整为 int；非整数、布尔、缺失或非有限数返回 None。"""

    if isinstance(value, bool) or _missing(value):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or not number.is_integer():
        return None
    return int(number)


def _coerce_nonnegative_number(value: object) -> float | None:
    if isinstance(value, bool) or _missing(value):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or number < 0:
        return None
    return number


def _ratio_tolerance(expected_ratio: float, baseline_weekly: float) -> float:
    """复算 ratio 的舍入容差。

    P2 现有脚本把 baseline_weekly_bugs 与 ratio 都写为 3 位小数，但是用未舍入的
    基线算 ratio。因此只给 0.0005 的绝对容差会在低基线处误报；这里把基线半个
    末位（0.0005）经 ``ratio = count / baseline`` 传播，再加 ratio 本身的 0.0005。
    """

    return ROUNDING_HALF_UNIT + expected_ratio * ROUNDING_HALF_UNIT / baseline_weekly + 1e-9


def validate_event_windows(frame: pd.DataFrame) -> list[WindowIssue]:
    """对规范化后的窗口表做独立结构校验，返回可定位的问题列表（空列表 = 通过）。

    规则（协议 §3.4–§3.6）：

    * 每个 tag 恰有 ``-8…+7`` 的 16 个唯一 ``week_offset``；无缺失、无重复、无越界；
    * ``kind`` 有效，且与共享 ``classify_release(tag)`` 一致（请先
      :func:`attach_shared_kind`；P2 旧的 ``kind_p2`` 只留作对账）；
    * 同一 tag 的 ``release_date`` 唯一、``baseline_weekly_bugs`` 唯一；
      ``baseline_weekly_bugs`` 必须能写成整数基线缺陷数 / 18（3 位小数舍入内）；
    * 每个周桶 ``ratio = bug_count / baseline_weekly_bugs`` 可复算；
      基线为 0 时 ratio 必须缺失而不是 0；
    * 行级基本类型：week_offset 整数、bug_count 非负整数、baseline 非负有限数、
      ratio 非负有限数或缺失。
    """

    problems: list[WindowIssue] = []

    def add(
        code: str,
        message: str,
        tag: object = None,
        week_offset: int | None = None,
    ) -> None:
        problems.append(
            WindowIssue(
                code=code,
                message=message,
                tag=str(tag) if tag is not None else None,
                week_offset=week_offset,
            )
        )

    missing = [column for column in REQUIRED_COLUMNS if column not in frame.columns]
    if missing:
        return [WindowIssue("missing_columns", f"窗口表缺少必需列：{missing}")]
    if frame.empty:
        return [WindowIssue("empty_table", "窗口表没有数据行")]

    for _, row in frame.iterrows():
        raw_tag = row["tag"]
        tag_text = raw_tag if isinstance(raw_tag, str) else str(raw_tag)
        raw_offset = row["week_offset"]
        offset = _coerce_integer(raw_offset)
        context = f"tag={tag_text!r}, week_offset={raw_offset!r}"

        shared_kind: str | None = None
        if not isinstance(raw_tag, str) or not is_release_tag(raw_tag):
            add("invalid_tag", f"{context}：tag 不是正式发布标签：{raw_tag!r}", tag_text, offset)
        else:
            shared_kind = classify_release(raw_tag)

        if offset is None:
            add(
                "invalid_week_offset_type",
                f"{context}：week_offset 必须是整数，实际为 {raw_offset!r}",
                tag_text,
                None,
            )
        elif offset not in EXPECTED_OFFSETS:
            add(
                "invalid_week_offset",
                f"{context}：week_offset 不在主窗口 -8…+7 内",
                tag_text,
                offset,
            )

        kind = row["kind"]
        if kind not in RELEASE_TYPES:
            add(
                "invalid_kind",
                f"{context}：kind 必须是 {list(RELEASE_TYPES)} 之一，实际为 {kind!r}",
                tag_text,
                offset,
            )
        elif shared_kind is not None and kind != shared_kind:
            add(
                "kind_mismatch",
                f"{context}：P2 kind={kind!r} 与共享分类器 {shared_kind!r} 不一致；"
                "主口径应先调用 attach_shared_kind",
                tag_text,
                offset,
            )

        bug_count = _coerce_integer(row["bug_count"])
        if bug_count is None or bug_count < 0:
            add(
                "invalid_bug_count",
                f"{context}：bug_count 必须是非负整数，实际为 {row['bug_count']!r}",
                tag_text,
                offset,
            )

        if _coerce_nonnegative_number(row["baseline_weekly_bugs"]) is None:
            add(
                "invalid_baseline",
                f"{context}：baseline_weekly_bugs 必须是非负有限数，"
                f"实际为 {row['baseline_weekly_bugs']!r}",
                tag_text,
                offset,
            )

        raw_ratio = row["ratio"]
        if not _missing(raw_ratio) and _coerce_nonnegative_number(raw_ratio) is None:
            add(
                "invalid_ratio",
                f"{context}：ratio 必须是非负有限数或缺失，实际为 {raw_ratio!r}",
                tag_text,
                offset,
            )

    duplicated = frame.groupby(["tag", "week_offset"], dropna=False).size()
    for (tag, raw_offset), count in duplicated.items():
        if int(count) > 1:
            offset = _coerce_integer(raw_offset)
            add(
                "duplicate_offset",
                f"tag={tag!r}, week_offset={raw_offset!r}：同一周桶出现 {int(count)} 次",
                tag,
                offset,
            )

    for tag, group in frame.groupby("tag", sort=True, dropna=False):
        tag_text = str(tag)
        raw_offsets = [_coerce_integer(value) for value in group["week_offset"]]
        present_offsets = {offset for offset in raw_offsets if offset is not None}
        for offset in sorted(set(EXPECTED_OFFSETS) - present_offsets):
            add(
                "missing_offset",
                f"tag={tag_text!r}, week_offset={offset}：缺少该周桶（应恰为 -8…+7 共 16 个）",
                tag_text,
                offset,
            )

        valid_dates = pd.to_datetime(group["release_date"], utc=True, errors="coerce")
        if valid_dates.isna().any() or valid_dates.nunique() != 1:
            values = sorted({str(value) for value in group["release_date"].tolist()})
            add(
                "inconsistent_release_date",
                f"tag={tag_text!r}：release_date 缺失或不唯一（同一 tag 必须一个 UTC 锚点）：{values}",
                tag_text,
            )

        baselines = [
            value
            for value in (
                _coerce_nonnegative_number(item)
                for item in group["baseline_weekly_bugs"]
            )
            if value is not None
        ]
        if baselines:
            unique_baselines = sorted(set(baselines))
            if len(unique_baselines) > 1:
                add(
                    "inconsistent_baseline",
                    f"tag={tag_text!r}：baseline_weekly_bugs 在行间不一致：{unique_baselines}",
                    tag_text,
                )
            else:
                baseline = unique_baselines[0]
                implied_count = baseline * BASELINE_BUCKETS
                if abs(implied_count - round(implied_count)) > (
                    ROUNDING_HALF_UNIT * BASELINE_BUCKETS + 1e-9
                ):
                    add(
                        "baseline_not_count_over_18",
                        f"tag={tag_text!r}：baseline_weekly_bugs={baseline} 不是整数基线缺陷数 / 18"
                        f"（18 周基线，3 位小数舍入内不可复算）",
                        tag_text,
                    )

        for _, row in group.iterrows():
            raw_offset = row["week_offset"]
            offset = _coerce_integer(raw_offset)
            bug_count = _coerce_integer(row["bug_count"])
            baseline = _coerce_nonnegative_number(row["baseline_weekly_bugs"])
            raw_ratio = row["ratio"]
            if bug_count is None or bug_count < 0 or baseline is None:
                continue
            context = f"tag={tag_text!r}, week_offset={raw_offset!r}"
            if baseline == 0:
                if not _missing(raw_ratio):
                    add(
                        "ratio_undefined_but_present",
                        f"{context}：baseline_weekly_bugs=0 时 ratio 必须缺失/空值，"
                        f"实际为 {raw_ratio!r}",
                        tag_text,
                        offset,
                    )
                continue
            if _missing(raw_ratio):
                add(
                    "ratio_missing",
                    f"{context}：baseline_weekly_bugs={baseline} > 0，ratio 不应缺失",
                    tag_text,
                    offset,
                )
                continue
            ratio = _coerce_nonnegative_number(raw_ratio)
            if ratio is None:
                continue
            expected_ratio = bug_count / baseline
            tolerance = _ratio_tolerance(expected_ratio, baseline)
            if abs(ratio - expected_ratio) > tolerance:
                add(
                    "ratio_mismatch",
                    f"{context}：ratio={ratio!r} 与 bug_count/baseline_weekly_bugs="
                    f"{expected_ratio:.6f} 不一致（容差 {tolerance:.6f}）",
                    tag_text,
                    offset,
                )

    return problems


def assert_event_windows_valid(frame: pd.DataFrame) -> None:
    """校验窗口表；有问题时抛出带全部定位信息的 :class:`EventWindowValidationError`。"""

    problems = validate_event_windows(frame)
    if problems:
        raise EventWindowValidationError(problems)


def _as_boolean(series: pd.Series) -> pd.Series:
    """把 is_bug 的布尔列/字符串列规整为 bool；无法识别的取值直接报错。"""

    if pd.api.types.is_bool_dtype(series):
        return series.astype(bool)
    normalised = series.astype(str).str.strip().str.lower()
    mapping = {"true": True, "false": False, "1": True, "0": False}
    unknown = normalised[~normalised.isin(mapping)]
    if not unknown.empty:
        raise EventWindowContractError(
            f"is_bug 含无法识别的取值（只接受 bool/True/False/1/0）：{unknown.unique().tolist()}"
        )
    return normalised.map(mapping).astype(bool)


def recount_from_issues(issues: pd.DataFrame, anchors: pd.DataFrame) -> pd.DataFrame:
    """从合格 issue 的 ``created_at`` 独立重算每个 release 的窗口计数与基线。

    ``issues`` 至少含 ``kind``、``is_bug``、``created_at``；只计
    ``kind == "issue"`` 且 ``is_bug`` 为真的记录（PR 与 is_bug=False 都被排除）。
    ``anchors`` 每个 tag 一行，至少含 ``tag``、``release_date``、``kind``
    （通常是已校验窗口表按 tag 去重后的那三列）。

    重算使用协议 §3.4–§3.5 的 UTC 半开周桶：``[anchor + k周, anchor + (k+1)周)``，
    ``k = -8…+7``；基线为 ``[anchor - 26周, anchor - 8周)``，分母恒为 18。
    返回列：``tag, release_date, kind, week_offset, bug_count,
    baseline_bug_count, baseline_weekly_bugs, ratio``。
    """

    missing = [column for column in ("kind", "is_bug", "created_at") if column not in issues.columns]
    if missing:
        raise EventWindowContractError(f"issues 输入缺少必需列：{missing}")
    anchor_missing = [
        column for column in ("tag", "release_date", "kind") if column not in anchors.columns
    ]
    if anchor_missing:
        raise EventWindowContractError(f"anchors 缺少必需列：{anchor_missing}")
    if anchors["tag"].duplicated().any():
        raise EventWindowContractError("anchors 中 tag 必须唯一，才能独立重算")

    kind_mask = issues["kind"].astype(str) == "issue"
    is_bug = _as_boolean(issues["is_bug"])
    created = pd.to_datetime(issues["created_at"], utc=True, errors="coerce")
    if created.isna().any():
        raise EventWindowContractError(
            f"issues.created_at 含 {int(created.isna().sum())} 个缺失/无法解析的值，不能重算"
        )
    times = created[kind_mask & is_bug]

    week = pd.Timedelta(weeks=1)
    records: list[dict[str, object]] = []
    for anchor_row in anchors.itertuples(index=False):
        tag = str(anchor_row.tag)
        anchor = pd.Timestamp(anchor_row.release_date)
        if anchor.tzinfo is None:
            raise EventWindowContractError(f"anchor tag={tag!r} 的 release_date 无时区，不能当 UTC")
        anchor = anchor.tz_convert("UTC")
        kind = str(anchor_row.kind)
        baseline_start = anchor - BASELINE_WEEKS * week
        baseline_end = anchor - WINDOW_WEEKS * week
        baseline_count = int(
            ((times >= baseline_start) & (times < baseline_end)).sum()
        )
        baseline_weekly = baseline_count / BASELINE_BUCKETS
        for offset in EXPECTED_OFFSETS:
            start = anchor + offset * week
            count = int(((times >= start) & (times < start + week)).sum())
            records.append(
                {
                    "tag": tag,
                    "release_date": anchor,
                    "kind": kind,
                    "week_offset": offset,
                    "bug_count": count,
                    "baseline_bug_count": baseline_count,
                    "baseline_weekly_bugs": baseline_weekly,
                    "ratio": count / baseline_weekly if baseline_weekly > 0 else float("nan"),
                }
            )
    frame = pd.DataFrame.from_records(records)
    if not frame.empty:
        frame["release_date"] = pd.to_datetime(frame["release_date"], utc=True)
    return frame


@dataclass(frozen=True)
class ReconciliationResult:
    """窗口表与独立重算的总体对账结果。"""

    problems: tuple[WindowIssue, ...]
    table_releases: int
    table_rows: int
    table_total_bug_count: int
    recounted_total_bug_count: int
    table_bug_count_by_kind: dict[str, int]
    recounted_bug_count_by_kind: dict[str, int]

    @property
    def ok(self) -> bool:
        return not self.problems


def reconcile_with_issues(
    windows: pd.DataFrame,
    issues: pd.DataFrame,
) -> ReconciliationResult:
    """把窗口表逐 ``(tag, week_offset)`` 与合格 issue 独立重算结果对账，并核对总体。

    这是**独立校验**，不是 P3 生成/替换 P2 的总体计数：任何不一致都作为问题返回，
    不改写输入。比较内容：每个周桶的 ``bug_count``、每周基线、``ratio``，以及
    总体缺陷数（总 ``bug_count``、各类型合计与 release/行数）。
    """

    missing = [column for column in REQUIRED_COLUMNS if column not in windows.columns]
    if missing:
        return ReconciliationResult(
            problems=(WindowIssue("missing_columns", f"窗口表缺少必需列：{missing}"),),
            table_releases=0,
            table_rows=0,
            table_total_bug_count=0,
            recounted_total_bug_count=0,
            table_bug_count_by_kind={},
            recounted_bug_count_by_kind={},
        )

    anchors = windows.loc[:, ["tag", "release_date", "kind"]].drop_duplicates()
    if anchors["tag"].duplicated().any():
        raise EventWindowContractError("窗口表中同一 tag 的 release_date/kind 不唯一，无法独立重算")
    expected = recount_from_issues(issues, anchors.reset_index(drop=True))

    problems: list[WindowIssue] = []

    def add(
        code: str,
        message: str,
        tag: object = None,
        week_offset: int | None = None,
    ) -> None:
        problems.append(
            WindowIssue(
                code=code,
                message=message,
                tag=str(tag) if tag is not None else None,
                week_offset=week_offset,
            )
        )

    table_side = windows.loc[
        :, ["tag", "week_offset", "bug_count", "baseline_weekly_bugs", "ratio"]
    ]
    expected_side = expected.loc[
        :, ["tag", "week_offset", "bug_count", "baseline_weekly_bugs", "ratio"]
    ]
    merged = table_side.merge(
        expected_side,
        on=["tag", "week_offset"],
        how="outer",
        suffixes=("_table", "_recount"),
        indicator=True,
    )
    for _, row in merged.iterrows():
        tag = row["tag"]
        offset = _coerce_integer(row["week_offset"])
        indicator = row["_merge"]
        if indicator != "both":
            side = "窗口表" if indicator == "left_only" else "独立重算"
            add(
                "recount_key_mismatch",
                f"tag={tag!r}, week_offset={row['week_offset']!r}：只出现在{side}中",
                tag,
                offset,
            )
            continue

        table_count = _coerce_integer(row["bug_count_table"])
        recount_count = _coerce_integer(row["bug_count_recount"])
        if table_count != recount_count:
            add(
                "recount_bug_count_mismatch",
                f"tag={tag!r}, week_offset={offset}：窗口表 bug_count={row['bug_count_table']!r} "
                f"与合格 issue 独立重算 {recount_count!r} 不一致",
                tag,
                offset,
            )

        table_baseline = _coerce_nonnegative_number(row["baseline_weekly_bugs_table"])
        recount_baseline = _coerce_nonnegative_number(row["baseline_weekly_bugs_recount"])
        if (
            table_baseline is None
            or recount_baseline is None
            or abs(table_baseline - recount_baseline) > ROUNDING_HALF_UNIT + 1e-9
        ):
            add(
                "recount_baseline_mismatch",
                f"tag={tag!r}, week_offset={offset}：窗口表 baseline_weekly_bugs="
                f"{row['baseline_weekly_bugs_table']!r} 与独立重算 {row['baseline_weekly_bugs_recount']!r} 不一致",
                tag,
                offset,
            )

        table_ratio_raw = row["ratio_table"]
        recount_ratio_raw = row["ratio_recount"]
        table_ratio = _coerce_nonnegative_number(table_ratio_raw)
        recount_ratio = _coerce_nonnegative_number(recount_ratio_raw)
        if _missing(table_ratio_raw) or _missing(recount_ratio_raw):
            if _missing(table_ratio_raw) != _missing(recount_ratio_raw):
                add(
                    "recount_ratio_mismatch",
                    f"tag={tag!r}, week_offset={offset}：窗口表 ratio={table_ratio_raw!r} "
                    f"与独立重算 {recount_ratio_raw!r} 的缺失状态不一致",
                    tag,
                    offset,
                )
        elif table_ratio is not None and recount_ratio is not None and recount_baseline:
            tolerance = _ratio_tolerance(recount_ratio, recount_baseline)
            if abs(table_ratio - recount_ratio) > tolerance:
                add(
                    "recount_ratio_mismatch",
                    f"tag={tag!r}, week_offset={offset}：窗口表 ratio={table_ratio!r} "
                    f"与独立重算 {recount_ratio!r} 不一致（容差 {tolerance:.6f}）",
                    tag,
                    offset,
                )

    table_total = int(pd.to_numeric(windows["bug_count"], errors="coerce").fillna(0).sum())
    recounted_total = int(pd.to_numeric(expected["bug_count"], errors="coerce").fillna(0).sum())
    if table_total != recounted_total:
        add(
            "recount_total_mismatch",
            f"总体缺陷数（16 桶 bug_count 合计）窗口表 {table_total} ≠ 独立重算 {recounted_total}",
        )

    table_by_kind = {
        str(kind): int(value)
        for kind, value in windows.groupby("kind")["bug_count"].sum().items()
    }
    recounted_by_kind = {
        str(kind): int(value)
        for kind, value in expected.groupby("kind")["bug_count"].sum().items()
    }
    for kind in RELEASE_TYPES:
        if table_by_kind.get(kind, 0) != recounted_by_kind.get(kind, 0):
            add(
                "recount_total_by_kind_mismatch",
                f"类型 {kind!r} 的缺陷数合计 窗口表 {table_by_kind.get(kind, 0)} "
                f"≠ 独立重算 {recounted_by_kind.get(kind, 0)}",
            )

    return ReconciliationResult(
        problems=tuple(problems),
        table_releases=int(windows["tag"].nunique()),
        table_rows=int(len(windows)),
        table_total_bug_count=table_total,
        recounted_total_bug_count=recounted_total,
        table_bug_count_by_kind=table_by_kind,
        recounted_bug_count_by_kind=recounted_by_kind,
    )
