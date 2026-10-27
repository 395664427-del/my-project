"""检索作为 Agent 工具（011 FR-033–037）。

关键区别：**“服务不可用”与“没有结果”是两件事**。前者返回 `status=unavailable`
并带原因；后者返回 `status=ok` + `no_hit_reason`。调用方不得把前者写成“没找到”。

命中先落 Observation 才能被 Citation 引用（FR-021/086）；ID 由内容记录稳定派生，
同一命中重复检索不会产生重复证据。
"""

from __future__ import annotations

import hashlib

from ..evidence.models import Citation, LocalizedText, Observation
from ..evidence import store as evidence_store
from ..platform.db import Database
from ..retrieval import service as retrieval_service
from ..retrieval.errors import RetrievalError
from ..retrieval.models import SearchFilters, SearchRequest, normalize_time_range


def _obs_id(hit: dict) -> str:
    seed = f"{hit.get('content_type')}:{hit.get('record_id')}:{hit.get('event_id') or ''}"
    return "obs_" + hashlib.sha1(seed.encode("utf-8")).hexdigest()[:16]


def search(db: Database, settings, *, tenant_id: str, user_id: str, lang: str,
           query: str = "", modality: str = "text", image_base64: str = "",
           asset_id: str = "",
           video_ids: list[str] | None = None, task_ids: list[str] | None = None,
           time_range: dict | None = None, camera_id: str = "", site_id: str = "",
           pack: str = "", top_k: int = 10) -> dict:
    try:
        normalized_time = normalize_time_range(time_range)
    except ValueError as exc:
        # 键名不一致/类型错误必须报错：静默不过滤会把“只查这段”变成“查了全库”。
        return {
            "status": "invalid_input", "hits": [], "groups": [],
            "degraded": True, "degraded_reason": "invalid_time_range",
            "error_detail": str(exc), "no_hit_reason": None,
            "filters": {"time_range": time_range},
        }
    filters = SearchFilters(
        video_ids=video_ids or [],
        task_ids=task_ids or [],
        scenario_packs=[pack] if pack else [],
        time_range=normalized_time,
    )
    if not getattr(settings, "retrieval_enabled", True):
        return {
            "status": "unavailable", "hits": [], "groups": [],
            "degraded": True, "degraded_reason": "retrieval_disabled",
            "no_hit_reason": None, "filters": filters.model_dump(mode="json"),
        }
    request = SearchRequest(
        modality=modality,  # type: ignore[arg-type]
        text=query, image_base64=image_base64, asset_id=asset_id, lang=lang,
        filters=filters, top_k=max(1, min(int(top_k or 10), 100)),
    )
    try:
        result = retrieval_service.search(
            db, settings=settings, tenant_id=tenant_id, user_id=user_id,
            lang=lang, request=request,
        )
    except RetrievalError as exc:
        return {
            "status": "unavailable", "hits": [], "groups": [],
            "degraded": True, "degraded_reason": exc.code or "retrieval_unavailable",
            "error_detail": exc.detail, "no_hit_reason": None,
            "filters": filters.model_dump(mode="json"),
        }
    except Exception as exc:  # noqa: BLE001 - 检索故障必须如实降级
        return {
            "status": "unavailable", "hits": [], "groups": [],
            "degraded": True, "degraded_reason": type(exc).__name__,
            "no_hit_reason": None, "filters": filters.model_dump(mode="json"),
        }
    hits = result.get("hits") or []
    status = "ok"
    reason = str(result.get("degraded_reason") or
                 ((result.get("spaces") or [{}])[0].get("reason") or ""))
    if result.get("degraded"):
        status = "unavailable" if reason in ("index_unavailable", "retrieval_disabled") else "degraded"
    return {
        "status": status,
        "hits": hits,
        "groups": result.get("groups") or [],
        "degraded": bool(result.get("degraded")),
        "degraded_reason": reason,
        "no_hit_reason": result.get("no_hit_reason"),
        "spaces": result.get("spaces") or [],
        "filters": filters.model_dump(mode="json"),
        "next_cursor": result.get("next_cursor"),
        "suggestions": result.get("suggestions") or [],
        "query_id": result.get("query_id"),
    }


def _hit_source(hit: dict) -> tuple[str, str]:
    content_type = str(hit.get("content_type") or "")
    video_id = str(hit.get("video_id") or "")
    task_id = str(hit.get("task_id") or "")
    if content_type in ("frame", "clip"):
        return ("frame" if content_type == "frame" else "clip",
                video_id or task_id or str(hit.get("record_id")))
    if content_type in ("event", "report_chunk"):
        return "task", task_id or video_id or str(hit.get("event_id") or hit.get("record_id"))
    return "video", video_id or task_id or str(hit.get("record_id"))


def persist_hits(db: Database, hits: list[dict], *, tenant_id: str, user_id: str,
                 run_id: str = "") -> tuple[list[Observation], list[Citation]]:
    """把检索命中写成 Observation，并返回可解析的 Citation。"""
    observations: list[Observation] = []
    citations: list[Citation] = []
    for index, hit in enumerate(hits):
        obs_id = _obs_id(hit)
        existing = evidence_store.get_observation(db, tenant_id, user_id, obs_id)
        source_type, source_id = _hit_source(hit)
        title = str(hit.get("title") or hit.get("content_type") or "hit")
        content_type = str(hit.get("content_type") or "hit")
        obs = evidence_store.make_observation(
            observation_id=obs_id, tenant_id=tenant_id, user_id=user_id,
            source_type=source_type, source_id=source_id,
            modality="visual" if content_type in ("frame", "clip") else "text",
            summary=LocalizedText(
                zh=f"检索命中（{content_type}）：{title}",
                en=f"Retrieval hit ({content_type}): {title}",
            ),
            capability_id=("retrieval.visual.crossmodal"
                           if "visual" in (hit.get("basis") or []) else "retrieval.lexical.text"),
            version="1.0.0",
            score=float(hit.get("score") or 0.0), calibrated=False,
            confidence_source="fusion",
            start_s=float(hit.get("t_start") or 0.0),
            end_s=float(hit.get("t_end") or hit.get("t_start") or 0.0),
            frame_path=str(hit.get("thumb_url") or ""),
            label=content_type,
            attributes={
                "band": hit.get("band"), "basis": hit.get("basis") or [],
                "record_id": hit.get("record_id"), "task_id": hit.get("task_id"),
                "video_id": hit.get("video_id"),
            },
            value={"score": hit.get("score"), "band": hit.get("band")},
        )
        if not existing:
            evidence_store.create_observation(
                db, obs, run_id=run_id, task_id=str(hit.get("task_id") or ""),
                video_id=str(hit.get("video_id") or ""))
        observations.append(obs)
        citations.append(Citation(
            citation_id=f"cit_{index + 1}",
            observation_id=obs_id,
            locator={
                "time": hit.get("t_start"), "thumb_url": hit.get("thumb_url"),
                "task_id": hit.get("task_id"), "video_id": hit.get("video_id"),
            },
            label=LocalizedText(
                zh=f"检索命中 {index + 1}", en=f"Retrieval hit {index + 1}"),
            accessible=True,
        ))
    return observations, citations


def search_payload(result: dict) -> dict:
    """给对话/CLI 的检索卡片形状；保留 unavailable 与 no-hit 的区分。"""
    return {
        "status": result.get("status"),
        "hits": [
            {
                "record_id": h.get("record_id"), "content_type": h.get("content_type"),
                "video_id": h.get("video_id"), "task_id": h.get("task_id"),
                "event_id": h.get("event_id"), "t_start": h.get("t_start"),
                "t_end": h.get("t_end"), "title": h.get("title"),
                "snippet": h.get("snippet"), "score": h.get("score"),
                "band": h.get("band"), "basis": h.get("basis"),
                "thumb_url": h.get("thumb_url"), "actions": h.get("actions"),
            }
            for h in (result.get("hits") or [])
        ],
        "degraded": result.get("degraded"),
        "degraded_reason": result.get("degraded_reason"),
        "no_hit_reason": result.get("no_hit_reason"),
        "filters": result.get("filters"),
        "suggestions": result.get("suggestions") or [],
    }
