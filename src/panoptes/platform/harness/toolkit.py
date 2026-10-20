"""Skopos 检索工具的装配壳（数据面属 spec 004）。

这里只提供**工具契约**：四类检索、统一的命中字段、以及"服务不可用 ≠ 无结果"
的诚实状态。索引/向量服务未接入时，函数返回 `service_unavailable`，不编造命中。
等 spec 004 落地后，替换 `_unavailable` 的实现即可，工具名与装配表不变。
"""

from __future__ import annotations

import json
from typing import Callable


def _unavailable(kind: str, query: str, limit: int) -> str:
    return json.dumps({
        "service": "unavailable",
        "kind": kind,
        "query": query,
        "limit": limit,
        "hits": [],
        "hint": (
            "检索索引尚未接入（spec 004）。这是服务不可用，不是“没有结果”；"
            "不要向用户声称已经检索过。"
        ),
    }, ensure_ascii=False)


def build_skopos_tools() -> dict[str, Callable[..., str]]:
    """返回四类检索的可调用工具（当前为诚实不可用桩）。"""

    def search_videos_by_text(query: str = "", limit: int = 10) -> str:
        return _unavailable("text_to_video", str(query or ""), int(limit or 10))

    def search_videos_by_image(image_ref: str = "", limit: int = 10) -> str:
        return _unavailable("image_to_video", str(image_ref or ""), int(limit or 10))

    def search_videos_by_video(video_id: str = "", limit: int = 10) -> str:
        return _unavailable("video_to_video", str(video_id or ""), int(limit or 10))

    def search_task_artifacts(task_id: str = "", query: str = "", limit: int = 10) -> str:
        payload = json.loads(_unavailable("task_artifacts", str(query or ""), int(limit or 10)))
        payload["task_id"] = str(task_id or "")
        return json.dumps(payload, ensure_ascii=False)

    return {
        "search_videos_by_text": search_videos_by_text,
        "search_videos_by_image": search_videos_by_image,
        "search_videos_by_video": search_videos_by_video,
        "search_task_artifacts": search_task_artifacts,
    }
