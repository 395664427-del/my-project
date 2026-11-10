"""BUILD 目录只读接口（033 T034）。

两条端点：

- `GET /api/catalog/{video_id}/coverage`：目录版本 / 各 stage 状态 / 阶段级覆盖 /
  各目标 `ready_for`（缺什么、替代路径）；**不返回画面内容**。
- `GET /api/catalog/{video_id}/quality[?stage=]`：质量报告（未验证 ≠ 通过）。

纪律：租户+属主收窄（跨用户与不存在同形 404）；目录文件损坏返回 409
`catalog_corrupt`，不折成"没建"（那会让客户端误以为补建即可）。
"""

from __future__ import annotations

from typing import Callable

from fastapi import FastAPI, Request

from ..catalog.artifacts import ArtifactStore
from ..catalog.paths import catalog_root
from ..catalog.ready import GOAL_STAGES, ready_for
from ..catalog.store import CatalogError, CatalogStore
from . import repo

READY_GOALS = tuple(GOAL_STAGES)


def mount_catalog_api(
    app: FastAPI,
    *,
    settings,
    db,
    principal_of: Callable,
    lang_response: Callable,
    lang_of: Callable,
    api_error,
) -> None:
    """把 `/api/catalog/*` 挂到应用上（只读）。"""

    def _store(p, video_id: str, lang: str) -> tuple[CatalogStore, ArtifactStore]:
        video = repo.get_video(db, p.tenant_id, video_id, p.user_id)
        if not video:
            raise api_error(
                "not_found", 404, lang,
                detail_zh="找不到该视频（不存在、属于其它用户，或当前不可见）。",
                detail_en="Video not found (missing, owned by another user, or not visible).",
                field="video_id")
        root = catalog_root(getattr(settings, "var_dir", "var"), video_id)
        return CatalogStore(root, video_id=video_id), ArtifactStore(root)

    @app.get("/api/catalog/{video_id}/coverage")
    async def catalog_coverage(request: Request, video_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        store, artifacts = _store(p, video_id, lang)
        try:
            ready = {}
            for goal in READY_GOALS:
                try:
                    ready[goal] = ready_for(goal, store, artifacts=artifacts)
                except CatalogError as exc:  # 坏文件：每个 goal 都如实写 unknown
                    ready[goal] = {"goal": goal, "ready": False,
                                   "missing": [{"stage": "catalog", "status": "corrupt",
                                                "hint_zh": str(exc), "hint_en": str(exc)}],
                                   "alternative": {"action": "direct_pass",
                                                   "available": True}}
            payload = {
                "video_id": video_id,
                "catalog_version": store.catalog_version,
                "stages": store.statuses(),
                "coverage": store.coverage(),
                "ready_for": ready,
                "read_only": True,
            }
        except CatalogError as exc:
            raise api_error(
                "catalog_corrupt", 409, lang,
                detail_zh=f"目录文件损坏，拒绝读取：{exc}",
                detail_en=f"Catalog file is corrupt; refusing to read: {exc}") from exc
        return lang_response(request, payload, p)

    @app.get("/api/catalog/{video_id}/quality")
    async def catalog_quality(request: Request, video_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        store, _artifacts = _store(p, video_id, lang)
        stage = str(request.query_params.get("stage") or "").strip()
        try:
            report = store.quality_report(stage)
        except CatalogError as exc:
            raise api_error(
                "catalog_corrupt", 409, lang,
                detail_zh=f"目录文件损坏，拒绝读取质量报告：{exc}",
                detail_en=f"Catalog file is corrupt; refusing quality read: {exc}") from exc
        return lang_response(request, {"video_id": video_id, "stage": stage,
                                       "report": report}, p)

    # 仅为让调用方知道"有哪些查询目标"，不暴露内部实现。
    @app.get("/api/catalog/goals")
    async def catalog_goals(request: Request):
        p = principal_of(request)
        return lang_response(request, {"goals": list(GOAL_STAGES)}, p)


__all__ = ["READY_GOALS", "mount_catalog_api"]
