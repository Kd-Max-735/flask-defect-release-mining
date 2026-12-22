"""快照清单。

记录每次采集的时间、条数和上游 HEAD，让"这份结果是什么时候的数据"可追溯。
报告里凡出现数字，都应能对上 MANIFEST 里的一次快照。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from scripts.config import SNAPSHOT_MANIFEST


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def read_manifest() -> dict[str, Any]:
    if not SNAPSHOT_MANIFEST.exists():
        return {}
    try:
        return json.loads(SNAPSHOT_MANIFEST.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def update_manifest(key: str, payload: dict[str, Any]) -> dict[str, Any]:
    """合并写入一个顶层键，避免各脚本互相覆盖。"""
    data = read_manifest()
    data.setdefault("dataset", "flask-defect-release-mining")
    data.setdefault("created_at", _now())
    data[key] = payload
    data["updated_at"] = _now()
    SNAPSHOT_MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    SNAPSHOT_MANIFEST.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return data
