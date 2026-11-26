"""检索门面：API 与 worker 只依赖这里，不直接碰 SQL/embedder。

调用顺序：
1. 能力/索引状态查询不做写入（只读）；
2. 检索前先补历史任务并处理 pending outbox（有界批量），保证"分析完成即可搜"
   在新旧任务上都成立；
3. 具体召回/排序在 `search.py`，索引构建在 `indexer.py`。
"""

from __future__ import annotations

from ..platform.db import Database
from . import capabilities as capabilities_mod
from . import indexer
from . import search as search_mod
from . import space as space_mod
from .embeddings import get_embedder
from .models import SearchRequest


def capabilities(db: Database, *, settings, tenant_id: str) -> dict:
    return capabilities_mod.capabilities(db, settings=settings, tenant_id=tenant_id)


def index_status(db: Database, *, settings, tenant_id: str, user_id: str, task_id: str) -> dict:
    return capabilities_mod.index_status(
        db, tenant_id=tenant_id, user_id=user_id, task_id=task_id
    )


def video_index_status(db: Database, *, settings, tenant_id: str, user_id: str,
                       video_id: str) -> dict:
    return capabilities_mod.video_index_status(
        db, tenant_id=tenant_id, user_id=user_id, video_id=video_id
    )


def search(db: Database, *, settings, tenant_id: str, user_id: str, lang: str,
           request: SearchRequest) -> dict:
    if getattr(settings, "retrieval_enabled", True):
        indexer.backfill_missing(
            db, settings=settings, tenant_id=tenant_id, user_id=user_id
        )
    return search_mod.search(
        db, settings=settings, tenant_id=tenant_id, user_id=user_id,
        lang=lang, request=request,
    )


def enqueue_task(db: Database, task: dict, *, settings) -> str | None:
    return indexer.enqueue_task(db, task, settings=settings)


def index_task_now(db: Database, task: dict, *, settings) -> dict:
    return indexer.index_task(db, task, settings=settings)


def enqueue_video(db: Database, video: dict, *, settings) -> str | None:
    return indexer.enqueue_video(db, video, settings=settings)


def index_video_now(db: Database, video: dict, *, settings) -> dict:
    return indexer.index_library_video(db, video, settings=settings)


def process_video_outbox(db: Database, *, settings, limit: int = 1,
                         video_id: str = "") -> dict:
    return indexer.process_video_outbox(
        db, settings=settings, limit=limit, video_id=video_id
    )


def space_view(db: Database, *, settings, tenant_id: str, user_id: str) -> dict:
    """空间视图底图：只读，不触发回填与 outbox。"""
    embedder = get_embedder(settings)
    return space_mod.view(
        db, tenant_id=tenant_id, user_id=user_id, profile_id=embedder.profile_id
    )


def space_query(db: Database, *, settings, tenant_id: str, user_id: str, lang: str,
                request: SearchRequest) -> dict:
    """查询点亮：检索结果原样返回，另附每记录余弦与查询落位。

    打分与检索完全同源（同编码器、同查询 prompt、同向量），因此空间里标注的前 N 名
    就是检索结果的前 N 名；投影坐标本身不参与排序（spec 010 FR-011）。
    """
    embedder = get_embedder(settings)
    view = space_mod.view(
        db, tenant_id=tenant_id, user_id=user_id, profile_id=embedder.profile_id
    )
    if view.get("status") != "ok":
        return view

    snapshot = space_mod.load(
        db, tenant_id=tenant_id, user_id=user_id, profile_id=embedder.profile_id
    )
    space_block: dict = {
        "projection_id": view["projection"]["id"],
        "algo": view["projection"]["algo"],
        "scores": [],
        "anchor": None,
        "stats": {"max": 0.0, "p90": 0.0, "margin": 0.0, "count": 0},
        "degraded": False,
        "degraded_reason": "",
    }
    encoded: tuple[list[list[float]], dict] | None = None
    if snapshot:
        space_mod.attach_vectors(db, snapshot, embedder.profile_id)
        if snapshot.get("_vectors"):
            encoded = search_mod.query_vectors(
                db, settings=settings, embedder=embedder, request=request,
                tenant_id=tenant_id, user_id=user_id,
            )
            scored = space_mod.score(snapshot, encoded[0])
            space_block.update(scored)
        else:
            # 没有当前代际的向量就如实说"点不亮"，不要退化成按二维距离找最近点。
            space_block["degraded"] = True
            space_block["degraded_reason"] = "vectors_missing_for_profile"

    result = search_mod.search(
        db, settings=settings, tenant_id=tenant_id, user_id=user_id,
        lang=lang, request=request, embedder=embedder, query_vectors=encoded,
    )
    result["space"] = space_block
    return result
