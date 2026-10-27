"""多视频/多摄像头调查（011 FR-045–049）。

只做三件事：统一时间线、外观相似候选、覆盖缺口；**不做身份确认或责任认定**。
调查基于已有分析产物与检索索引；没有产物时如实写“没有已分析事件”，不把
“没有分析”当成“没有异常”。
"""

from __future__ import annotations

import json
from pathlib import Path

from ..platform import repo
from ..platform.config import PlatformSettings
from ..platform.db import Database
from . import composer, search_tools, timeline as timeline_mod


def _localized(zh: str, en: str) -> dict:
    return {"zh": zh, "en": en}


def _events_from_task(task: dict) -> list[dict]:
    run_dir = Path(str(task.get("run_dir") or ""))
    package = run_dir / "player_package.json"
    if not package.is_file():
        return []
    try:
        payload = json.loads(package.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    events = []
    for event in payload.get("events") or []:
        events.append({
            "event_id": event.get("event_id"),
            "type": event.get("type"),
            "name_zh": event.get("name_zh"),
            "name_en": event.get("name_en"),
            "severity": event.get("severity"),
            "state": event.get("state"),
            "t_start": event.get("t_start"),
            "t_end": event.get("t_end"),
        })
    return events


def candidate_links_from_hits(hits: list[dict]) -> list[dict]:
    links: list[dict] = []
    for hit in hits:
        links.append({
            "video_id": hit.get("video_id") or "",
            "task_id": hit.get("task_id") or "",
            "t_start": hit.get("t_start"),
            "t_end": hit.get("t_end"),
            "title": hit.get("title") or "",
            "score": hit.get("score"),
            "band": hit.get("band"),
            "basis": hit.get("basis") or [],
            "label": _localized(
                "外观相似线索（非身份结论）", "Appearance-similarity lead (not identity)"),
            "requires_human_review": True,
        })
    return links


def investigate(db: Database, settings: PlatformSettings, *, tenant_id: str, user_id: str,
                video_ids: list[str], query: str = "", lang: str = "zh",
                time_range: dict | None = None) -> dict:
    videos = [
        video for video in repo.list_videos(db, tenant_id, user_id)
        if not video_ids or str(video.get("id")) in video_ids
    ]
    if not videos:
        return {
            "status": "unavailable",
            "reason": "no_videos",
            "message": _localized("没有选中可用于调查的视频。", "No videos selected for the investigation."),
        }
    events_by_video: dict[str, list[dict]] = {}
    analyzed = 0
    for task in repo.list_tasks(db, tenant_id, limit=200, user_id=user_id):
        video_id = str(task.get("video_id") or "")
        if video_id not in {str(v.get("id")) for v in videos}:
            continue
        events = _events_from_task(task)
        if events:
            analyzed += 1
        events_by_video.setdefault(video_id, []).extend(events)
    timezone = str(videos[0].get("timezone") or "UTC")
    timeline = timeline_mod.build_timeline(videos, events_by_video, timezone=timezone)
    gaps, unexplained = timeline_mod.coverage_gaps(videos, events_by_video)

    links: list[dict] = []
    search_status = ""
    if query.strip():
        result = search_tools.search(
            db, settings, tenant_id=tenant_id, user_id=user_id, lang=lang,
            query=query, video_ids=[str(v.get("id")) for v in videos],
            time_range=time_range, top_k=30)
        search_status = str(result.get("status") or "")
        links = candidate_links_from_hits(result.get("hits") or [])

    limitations: list[str] = []
    if any(not str(v.get("capture_time") or "") for v in videos):
        limitations.append("部分视频没有拍摄时间；时间线未做墙钟对齐。")
    if analyzed == 0:
        limitations.append("没有已分析产物；时间线为空，不代表没有异常。")
    if not links:
        limitations.append("没有检索到跨视频外观相似候选；这不等于不存在关联。")
    if search_status == "unavailable":
        limitations.append("检索服务不可用；候选关联为空是因为不可用，不是没有结果。")

    dossier = composer.compose_dossier(
        timeline=timeline.get("entries") or [],
        candidate_links=links,
        coverage_gaps=gaps,
        unexplained_periods=unexplained,
        scope={"video_ids": [str(v.get("id")) for v in videos],
               "time_range": time_range, "query": query},
        limitations=limitations,
    )
    dossier["alignment"] = {
        "status": timeline.get("alignment"),
        "assumptions": timeline.get("assumptions") or [],
    }
    dossier["search_status"] = search_status or "not_requested"
    dossier["videos"] = [{
        "video_id": v.get("id"), "name": v.get("name"),
        "duration_s": v.get("duration_s"), "camera_id": v.get("camera_id") or "",
        "site_id": v.get("site_id") or "", "capture_time": v.get("capture_time") or "",
    } for v in videos]
    return {"status": "ok", "dossier": dossier, "timeline": timeline}
