"""分析脚本共用工具：路径、中文字体、绘图与保存。

中文字体是个坑：matplotlib 默认字体不含中文字形，图上会显示成方框。
这里按 Windows / macOS / Linux 常见字体依次回退。
"""

from __future__ import annotations

import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import matplotlib

matplotlib.use("Agg")  # 无界面后端，服务器/CI 上也能出图

import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

from scripts.config import FIGURES, PROCESSED, bootstrap  # noqa: E402

PALETTE = ["#3B6EA5", "#C1553D", "#4E8A5B", "#8A6BA8", "#B5893B", "#6B6B6B"]


def setup() -> None:
    bootstrap()
    plt.rcParams.update(
        {
            "figure.dpi": 130,
            "savefig.dpi": 220,
            "savefig.bbox": "tight",
            "axes.grid": True,
            "grid.alpha": 0.3,
            "grid.linestyle": "--",
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.titlesize": 12,
            "axes.labelsize": 10,
            "legend.fontsize": 9,
            "xtick.labelsize": 9,
            "ytick.labelsize": 9,
            "font.sans-serif": [
                "Microsoft YaHei",
                "SimHei",
                "Noto Sans CJK SC",
                "PingFang SC",
                "DejaVu Sans",
            ],
            "axes.unicode_minus": False,
        }
    )


def require(filename: str) -> Path:
    path = PROCESSED / filename
    if not path.exists():
        raise SystemExit(f"缺少 {path}\n请先运行：python scripts/run_all.py")
    return path


def load(filename: str, **kwargs) -> pd.DataFrame:
    return pd.read_csv(require(filename), encoding="utf-8-sig", **kwargs)


def save(fig: plt.Figure, name: str) -> Path:
    out = FIGURES / name
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out)
    plt.close(fig)
    print(f"  图已保存：{out}")
    return out


def footnote(ax: plt.Axes, text: str) -> None:
    """在图下方加一行数据口径说明，避免图离开正文就看不懂。"""
    ax.figure.text(0.01, -0.02, text, fontsize=7.5, color="#555555", ha="left")
