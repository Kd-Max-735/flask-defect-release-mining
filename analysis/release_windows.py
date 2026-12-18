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
