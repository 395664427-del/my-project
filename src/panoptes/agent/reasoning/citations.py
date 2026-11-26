"""Safe, authorized media locators; local filesystem paths never leave the server."""
from __future__ import annotations

from pathlib import Path
from urllib.parse import quote


def frame_accessible(frame_path: str) -> bool:
    """引用是否真的能打开：以证据帧文件存在为准，而不是恒为 True（P1-B）。"""
    if not str(frame_path or "").strip():
        return False
    try:
        return Path(str(frame_path)).is_file()
    except OSError:
        return False


def citation_for_observation(*, citation_id: str, observation_id: str, video_id: str,
                             start_s: float, end_s: float | None = None,
                             frame_path: str = "",
                             accessible: bool | None = None) -> dict:
    encoded = quote(str(video_id), safe="")
    timestamp = max(0.0, float(start_s))
    if accessible is None:
        accessible = frame_accessible(frame_path)
    return {
        "citation_id": citation_id, "observation_id": observation_id, "video_id": video_id,
        "time_s": timestamp, "time_end_s": end_s,
        "stream_url": f"/api/videos/{encoded}/stream#t={timestamp:g}",
        "frame_url": f"/api/videos/{encoded}/frames/{timestamp:g}",
        "accessible": bool(accessible),
    }
