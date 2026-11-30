"""全局配置与路径。

所有路径都相对仓库根目录解析，保证在任何机器上 clone 下来都能复现。
环境变量优先从 .env 读取（不引入 python-dotenv，减少一个依赖）。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

DATA = ROOT / "data"
RAW = DATA / "raw"
INTERIM = DATA / "interim"
PROCESSED = DATA / "processed"
CACHE = RAW / "cache"
FIGURES = ROOT / "figures"
REPORT = ROOT / "report"


def load_dotenv(path: Path | None = None) -> None:
    """极简 .env 读取器：只为这一个功能引入依赖不划算。"""
    path = path or ROOT / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_dotenv()

OWNER = os.environ.get("REPO_OWNER", "pallets")
NAME = os.environ.get("REPO_NAME", "flask")
SLUG = f"{OWNER}/{NAME}"
UPSTREAM_URL = f"https://github.com/{SLUG}.git"
CLONE_DIR = RAW / "upstream"

#: 只把 x.y / x.y.z 视为正式发布，排除 1.0rc1、0.10-dev 这类预发布标签
RELEASE_TAG_RE = r"^\d+(?:\.\d+){1,2}$"

PER_PAGE = 100
#: 每个请求后的主动休眠（秒）；0 表示只依赖限流自动等待
REQUEST_INTERVAL = float(os.environ.get("REQUEST_INTERVAL", "0"))

SNAPSHOT_MANIFEST = RAW / "MANIFEST.json"


def ensure_dirs() -> None:
    for d in (RAW, INTERIM, PROCESSED, CACHE, FIGURES):
        d.mkdir(parents=True, exist_ok=True)


def setup_console() -> None:
    """Windows 终端默认 GBK，直接 print 中文会抛 UnicodeEncodeError。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):  # 被重定向时可能不是 TextIOWrapper
            pass


def bootstrap() -> None:
    """脚本入口统一调用：建目录 + 修正控制台编码。"""
    ensure_dirs()
    setup_console()
