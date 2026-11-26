"""BUILD 目录的路径约定（033 T034 与后续 BUILD 编排共用）。"""

from __future__ import annotations

from pathlib import Path


def catalog_root(var_dir: str | Path, video_id: str) -> Path:
    """`<var_dir>/catalog/<video_id>`：状态 `catalog.json` + `artifacts/*.json`。"""
    video = str(video_id or "").strip()
    if not video or "/" in video or "\\" in video:
        raise ValueError("video_id 必须是非空单段标识")
    return Path(var_dir) / "catalog" / video


__all__ = ["catalog_root"]
