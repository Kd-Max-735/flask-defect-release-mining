"""RQ3 发布类型分类器的纯函数入口（协议 v1.1 §3.2–§3.3）。

这里是后续发布清单、窗口底表与稳健性 R5 共用的唯一发布类型真相源：

* 正式标签只接受共享常量 ``scripts.config.RELEASE_TAG_RE`` 的完整匹配，
  即 ``x.y`` 或 ``x.y.z``；预发布、带前缀、带后缀或段数不符的输入一律拒绝。
* 解析时把两段式 ``x.y`` 补成整数三元组 ``(x, y, 0)``，三段式原样解析。
* 只做语法层面的整数解析，不读取发布日期、提交内容或标签数量。
"""

from __future__ import annotations

import re
from typing import TypeAlias

from scripts.config import RELEASE_TAG_RE

ReleaseVersion: TypeAlias = tuple[int, int, int]

_RELEASE_TAG_PATTERN = re.compile(RELEASE_TAG_RE)


def is_release_tag(tag: object) -> bool:
    """判断 ``tag`` 是否完全匹配共享的正式发布标签正则。

    使用 ``fullmatch`` 而不是只做前缀匹配，确保末尾换行、前后空格或额外
    后缀都不会被误当成正式标签；非字符串输入直接视为非正式标签。
    """

    return isinstance(tag, str) and _RELEASE_TAG_PATTERN.fullmatch(tag) is not None


def parse_release_tag(tag: object) -> ReleaseVersion:
    """把正式标签解析为补全后的整数三元组 ``(x, y, z)``。

    两段式 ``x.y`` 补成 ``(x, y, 0)``；三段式 ``x.y.z`` 保持不变。
    预发布、非法格式或非字符串输入抛出带原始输入的可读 ``ValueError``，
    绝不静默猜测或补全成某个发布类型。
    """

    if not isinstance(tag, str):
        raise ValueError(
            f"发布标签必须是字符串，实际为 {type(tag).__name__}: {tag!r}"
        )
    if not is_release_tag(tag):
        raise ValueError(
            f"不是正式发布标签: {tag!r}（只接受共享正则定义的 x.y 或 x.y.z）"
        )

    parts = [int(part) for part in tag.split(".")]
    if len(parts) == 2:
        parts.append(0)
    x, y, z = parts
    return (x, y, z)
