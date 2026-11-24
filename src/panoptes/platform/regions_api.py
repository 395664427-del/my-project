"""055 US4 区域元数据 API（T034/T035/T036 · FR-015/016/017/018/019/024）。

区域相机组 / 拓扑通行边 / 时钟标定 CRUD + reachability 门控 + 墙钟时间线 +
区域案卷只读投影 + fuse 触发占位。风格沿 `investigations_api.py`：挂载函数注入
平台依赖，端点集中在 `APIRouter(prefix="/api/regions")`，注册时平铺为带前缀的
APIRoute（与既有装饰器挂载同形，见 mount_regions_api 注释）。

三条纪律（宪法租户隔离 / V 诚实降级 / IV 双语）：
- 所有查询 `tenant_id + user_id` 双收窄（内容表）；repo 助手返回 None → 同形 404，
  跨用户与不存在不可区分；
- 未知时钟偏移绝不写 0：`alignment=unknown` 且 `offset_s != null` → 422；
  缺拍摄时间的时间线条目显式 unknown + 「未做墙钟对齐」声明（±60s 扩窗）；
- 错误一律双语 `detail_zh/detail_en`（i18n region.error.* 键）。

reachability 复用 `loop/camera_topology.CameraTopology.reachability`（未登记边 →
unknown 非 rejected）；时间线复用 `session/region_timeline.build_region_timeline`
（逐源唯一 TimeBase + 对齐三态）。修正边/标定 → 依赖融合事件 stale=true/version+1
（撤回传播，零重解码；精确传播由 T038/US5 收口，这里按组/按佐证来源保守标记）。

**fuse 端点是占位**：确定性融合归约器由 US5（region_fusion）提供，本模块不实现
融合逻辑，POST /fuse 如实返回 501 capability_gap，不伪造融合事件。
"""

from __future__ import annotations

import json
from typing import Any, Callable

from fastapi import APIRouter, Request

from ..agent.loop.camera_topology import (
    DEFAULT_PASS_TIME_TOLERANCE_S,
    CameraEdge,
    CameraTopology,
    measured_offset,
    offset_from,
)
from ..agent.session.region_timeline import DEFAULT_UNCERTAINTY_S, build_region_timeline
from ..i18n.strings import t
from . import repo

ALIGNMENTS: tuple[str, ...] = ("shared", "measured", "unknown")
OFFSET_SOURCES: tuple[str, ...] = ("manual", "anchor", "unknown")
EDGE_SOURCES: tuple[str, ...] = ("manual", "measured")


def _num(value: Any) -> float:
    """严格数值（拒绝 bool/None/非有限）；非法抛 ValueError 由端点转 422。"""
    if isinstance(value, bool) or value is None:
        raise ValueError("not_a_number")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError("not_a_number")
    if number != number or number in (float("inf"), float("-inf")):
        raise ValueError("not_finite")
    return number


def _num_or_none(value: Any) -> float | None:
    return None if value is None else _num(value)


def _text(value: Any) -> str:
    return str(value or "").strip()


def _loads(value: Any, fallback: Any) -> Any:
    try:
        parsed = json.loads(value) if isinstance(value, str) else value
    except (TypeError, ValueError):
        return fallback
    return parsed if parsed is not None else fallback


def _group_public(row: dict) -> dict:
    return {key: row.get(key) for key in (
        "group_id", "name_zh", "name_en", "site_id", "shared_timebase_id",
        "created_at", "updated_at")}


def _camera_public(row: dict) -> dict:
    return {key: row.get(key) for key in (
        "group_id", "camera_id", "video_id", "display_name_zh", "display_name_en")}


def _edge_public(row: dict) -> dict:
    return {key: row.get(key) for key in (
        "edge_id", "group_id", "from_camera", "to_camera", "min_pass_s", "max_pass_s",
        "confidence", "source", "version", "created_at", "updated_at")}


def _cal_public(row: dict) -> dict:
    return {key: row.get(key) for key in (
        "calibration_id", "video_id", "camera_id", "offset_s", "uncertainty_s",
        "offset_source", "alignment", "basis_zh", "basis_en", "anchor_from_ms",
        "anchor_to_ms", "version", "supersedes", "created_at", "updated_at")}


def _fused_public(row: dict, corroborations: list[dict]) -> dict:
    """V35 行 → region-fusion.schema.json FusedRegionEvent 只读投影。"""
    return {
        "fused_event_id": row.get("fused_event_id"),
        "investigation_id": row.get("investigation_id"),
        "group_id": row.get("group_id") or None,
        "subject_key": row.get("subject_key"),
        "subject_key_kind": row.get("subject_key_kind"),
        "event_type": row.get("event_type"),
        "camera_ids": _loads(row.get("camera_ids_json"), []),
        "wall_start": row.get("wall_start"),
        "wall_end": row.get("wall_end"),
        "alignment": row.get("alignment"),
        "uncertainty_s": float(row.get("uncertainty_s") or 0.0),
        "status": row.get("status"),
        "body_eligible": bool(row.get("body_eligible")),
        "evidence": {
            "frames": _loads(row.get("evidence_frames_json"), []),
            "measurement": _loads(row.get("evidence_measurement_json"), {}),
            "model_quotes": _loads(row.get("evidence_quotes_json"), []),
        },
        "independent_corroboration_count": int(row.get("independent_corroboration_count") or 0),
        "corroborations": [{
            "source_video_id": cor.get("source_video_id"),
            "source_camera_id": cor.get("source_camera_id") or "",
            "source_event_ref": cor.get("source_event_ref"),
            "track": cor.get("track"),
            "independent": bool(cor.get("independent")),
            "independence_group_id": cor.get("independence_group_id") or "",
            "content_hash": cor.get("content_hash") or "",
            "non_independent_reason": cor.get("non_independent_reason"),
        } for cor in corroborations],
        "reachability_verdict": row.get("reachability_verdict") or "unknown",
        "name_zh": row.get("name_zh"),
        "name_en": row.get("name_en"),
        "version": int(row.get("version") or 1),
        "stale": bool(row.get("stale")),
    }


def build_regions_router(
    *,
    db,
    principal_of: Callable,
    lang_response: Callable,
    lang_of: Callable,
    audit: Callable,
    api_error: Callable,
) -> APIRouter:
    """构建 `/api/regions` 路由（依赖由挂载方注入；不声明第二权威 Writer）。"""

    router = APIRouter(prefix="/api/regions", tags=["regions"])

    def _err(lang: str, code: str, status: int, key: str, **details) -> None:
        raise api_error(code, status, lang,
                        detail_zh=t(key, "zh"), detail_en=t(key, "en"), **details)

    def _not_found(lang: str, key: str, field: str) -> None:
        _err(lang, "not_found", 404, key, field=field)

    def _invalid(lang: str, field: str) -> None:
        _err(lang, "validation_failed", 422, "region.error.validation_failed", field=field)

    async def _body(request: Request) -> dict:
        try:
            data = await request.json()
        except Exception:  # noqa: BLE001 - 坏 JSON 统一走参数校验，不泄露解析细节
            data = {}
        return data if isinstance(data, dict) else {}

    def _group(p, group_id: str, lang: str) -> dict:
        row = repo.get_region_group(db, p.tenant_id, group_id, p.user_id)
        if row is None:
            _not_found(lang, "region.error.group_not_found", "group_id")
        return row

    def _video(p, video_id: str, lang: str) -> dict:
        row = repo.get_video(db, p.tenant_id, video_id, p.user_id)
        if row is None:
            _not_found(lang, "region.error.source_not_authorized", "video_id")
        return row

    def _edge_row(p, edge_id: str, lang: str) -> dict:
        row = repo.get_topology_edge(db, p.tenant_id, edge_id, p.user_id)
        if row is None:
            _not_found(lang, "region.error.edge_not_found", "edge_id")
        return row

    def _cal_row(p, calibration_id: str, lang: str) -> dict:
        row = repo.get_clock_calibration(db, p.tenant_id, calibration_id, p.user_id)
        if row is None:
            _not_found(lang, "region.error.calibration_not_found", "calibration_id")
        return row

    def _stale_group(p, group_id: str) -> int:
        return repo.mark_fused_events_stale(db, tenant_id=p.tenant_id, user_id=p.user_id,
                                            group_id=group_id)

    def _stale_video(p, video_id: str, camera_id: str) -> int:
        """标定修正的撤回传播：按佐证来源/机位找到受影响勘查，保守整卷标 stale。

        只标 stale/version+1（不改写历史审计、零重解码）；精确到事件的传播由
        T038（US5）收口。没有依赖时返回 0，不伪造影响面。
        """
        affected: set[str] = set()
        for event in repo.list_fused_events(db, tenant_id=p.tenant_id, user_id=p.user_id):
            cameras = _loads(event.get("camera_ids_json"), [])
            hit = bool(camera_id) and camera_id in cameras
            if not hit:
                for cor in repo.list_event_corroborations(
                        db, tenant_id=p.tenant_id, user_id=p.user_id,
                        fused_event_id=event["fused_event_id"]):
                    if cor.get("source_video_id") == video_id:
                        hit = True
                        break
            if hit:
                affected.add(str(event.get("investigation_id") or ""))
        total = 0
        for investigation_id in sorted(affected):
            if investigation_id:
                total += repo.mark_fused_events_stale(
                    db, tenant_id=p.tenant_id, user_id=p.user_id,
                    investigation_id=investigation_id)
        return total

    def _validate_calibration(
        lang: str, *, alignment: str, offset_source: str,
        offset_s: float | None, uncertainty_s: float | None,
        anchor_from_ms: float | None, anchor_to_ms: float | None,
    ) -> float | None:
        if alignment not in ALIGNMENTS:
            _err(lang, "validation_failed", 422, "region.error.invalid_alignment",
                 field="alignment")
        if offset_source not in OFFSET_SOURCES:
            _err(lang, "validation_failed", 422, "region.error.invalid_offset_source",
                 field="offset_source")
        if alignment == "unknown" and offset_s is not None:
            _err(lang, "unknown_offset_must_be_null", 422,
                 "region.error.unknown_offset_must_be_null", field="offset_s")
        if alignment == "shared" and offset_s not in (None, 0, 0.0):
            _err(lang, "validation_failed", 422, "region.error.shared_offset_must_be_zero",
                 field="offset_s")
        if offset_source == "anchor" and (anchor_from_ms is None or anchor_to_ms is None):
            _err(lang, "validation_failed", 422, "region.error.anchor_values_required",
                 field="anchor_from_ms/anchor_to_ms")
        if alignment == "measured":
            if offset_s is None and anchor_from_ms is not None and anchor_to_ms is not None:
                # 锚点可追溯：偏移由锚点差实测推导（复用 camera_topology 原语）。
                offset_s = measured_offset(anchor_from_ms, anchor_to_ms).offset_s
            if offset_s is None or uncertainty_s is None:
                _err(lang, "validation_failed", 422, "region.error.measured_offset_required",
                     field="offset_s/uncertainty_s")
        if uncertainty_s is not None and uncertainty_s < 0:
            _invalid(lang, "uncertainty_s")
        return offset_s

    def _timeline_sources(p, body: dict, lang: str) -> tuple[list[dict], list[dict], str]:
        """解析时间线源集合：group 成员 + 显式 source_ids（双收窄 404）。"""
        group_id = _text(body.get("group_id"))
        source_ids = body.get("source_ids") or []
        if not group_id and not source_ids:
            _err(lang, "validation_failed", 422, "region.error.timeline_sources_required",
                 field="source_ids/group_id")
        if source_ids and not isinstance(source_ids, list):
            _invalid(lang, "source_ids")
        if group_id:
            _group(p, group_id, lang)
        sources: list[dict] = []
        unavailable: list[dict] = []
        seen: set[str] = set()

        def _add_video(video: dict, camera_id: str) -> None:
            video_id = str(video.get("id") or "")
            if video_id in seen:
                return
            seen.add(video_id)
            sources.append({
                "source_id": video_id,
                "camera_id": camera_id or _text(video.get("camera_id")) or video_id,
                "capture_time": video.get("capture_time") or "",
                "timezone": _text(video.get("timezone")) or "UTC",
                "duration_s": video.get("duration_s"),
                "content_hash": video.get("sha256") or "",
            })

        if group_id:
            for member in repo.list_region_cameras(db, tenant_id=p.tenant_id,
                                                   user_id=p.user_id, group_id=group_id):
                video_id = _text(member.get("video_id"))
                if not video_id:
                    continue  # 登记机位但未绑定媒体：没有可投影的时间线
                video = repo.get_video(db, p.tenant_id, video_id, p.user_id)
                if video is None:
                    unavailable.append({
                        "source_id": video_id,
                        "camera_id": member.get("camera_id"),
                        "reason_code": "video_unavailable",
                        "uncertainty_s": DEFAULT_UNCERTAINTY_S,
                        "declaration_zh": t("region.declaration.unaligned", "zh"),
                        "declaration_en": t("region.declaration.unaligned", "en"),
                    })
                    continue
                _add_video(video, _text(member.get("camera_id")))
        if isinstance(source_ids, list):
            for raw_id in source_ids:
                video_id = _text(raw_id)
                if not video_id:
                    _invalid(lang, "source_ids")
                video = _video(p, video_id, lang)
                _add_video(video, "")
        return sources, unavailable, group_id

    # ---- 区域相机组（FR-015） -------------------------------------------
    @router.post("/groups", status_code=201)
    async def group_create(request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        body = await _body(request)
        name_zh, name_en = _text(body.get("name_zh")), _text(body.get("name_en"))
        if not name_zh or not name_en:
            _err(lang, "name_bilingual_required", 422,
                 "region.error.name_bilingual_required", field="name_zh/name_en")
        row = repo.create_region_group(
            db, tenant_id=p.tenant_id, user_id=p.user_id,
            name_zh=name_zh, name_en=name_en,
            site_id=_text(body.get("site_id")),
            shared_timebase_id=_text(body.get("shared_timebase_id")))
        audit(request, "region_group_create", p=p, target=row["group_id"])
        return lang_response(request, _group_public(row), p, status=201)

    @router.get("/groups")
    async def group_list(request: Request):
        p = principal_of(request)
        try:
            limit = min(max(int(request.query_params.get("limit") or 50), 1), 200)
            offset = max(int(request.query_params.get("offset") or 0), 0)
        except (TypeError, ValueError):
            limit, offset = 50, 0
        rows = repo.list_region_groups(db, tenant_id=p.tenant_id, user_id=p.user_id)
        page = rows[offset:offset + limit]
        return lang_response(request, {
            "items": [_group_public(row) for row in page],
            "count": len(page), "total": len(rows), "limit": limit, "offset": offset,
        }, p)

    @router.get("/groups/{group_id}")
    async def group_detail(group_id: str, request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        row = _group(p, group_id, lang)
        cameras = repo.list_region_cameras(db, tenant_id=p.tenant_id, user_id=p.user_id,
                                           group_id=group_id)
        return lang_response(request, {
            **_group_public(row),
            "cameras": [_camera_public(cam) for cam in cameras],
        }, p)

    @router.patch("/groups/{group_id}")
    async def group_update(group_id: str, request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        _group(p, group_id, lang)
        body = await _body(request)
        patch = {key: body[key] for key in ("name_zh", "name_en", "site_id",
                                            "shared_timebase_id") if key in body}
        if "name_zh" in patch or "name_en" in patch:
            if not _text(patch.get("name_zh")) or not _text(patch.get("name_en")):
                _err(lang, "name_bilingual_required", 422,
                     "region.error.name_bilingual_required", field="name_zh/name_en")
        row = repo.update_region_group(db, p.tenant_id, p.user_id, group_id, patch)
        if row is None:
            _not_found(lang, "region.error.group_not_found", "group_id")
        audit(request, "region_group_update", p=p, target=group_id)
        return lang_response(request, _group_public(row), p)

    @router.delete("/groups/{group_id}")
    async def group_delete(group_id: str, request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        _group(p, group_id, lang)
        if not repo.delete_region_group(db, p.tenant_id, p.user_id, group_id):
            _not_found(lang, "region.error.group_not_found", "group_id")
        stale = _stale_group(p, group_id)
        audit(request, "region_group_delete", p=p, target=group_id)
        return lang_response(request, {"group_id": group_id, "deleted": True,
                                       "stale_fused_events": stale}, p)

    @router.post("/groups/{group_id}/cameras", status_code=201)
    async def camera_add(group_id: str, request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        _group(p, group_id, lang)
        body = await _body(request)
        camera_id = _text(body.get("camera_id"))
        if not camera_id:
            _invalid(lang, "camera_id")
        video_id = _text(body.get("video_id"))
        if video_id:
            _video(p, video_id, lang)  # 成员媒体须本人所有（同形 404）
        row = repo.add_region_camera(
            db, tenant_id=p.tenant_id, user_id=p.user_id, group_id=group_id,
            camera_id=camera_id, video_id=video_id,
            display_name_zh=_text(body.get("display_name_zh")),
            display_name_en=_text(body.get("display_name_en")))
        if row is None:
            _not_found(lang, "region.error.group_not_found", "group_id")
        audit(request, "region_camera_add", p=p, target=f"{group_id}/{camera_id}")
        return lang_response(request, _camera_public(row), p, status=201)

    @router.delete("/groups/{group_id}/cameras/{camera_id}")
    async def camera_remove(group_id: str, camera_id: str, request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        _group(p, group_id, lang)
        if not repo.remove_region_camera(db, p.tenant_id, p.user_id, group_id, camera_id):
            _not_found(lang, "region.error.camera_not_found", "camera_id")
        audit(request, "region_camera_remove", p=p, target=f"{group_id}/{camera_id}")
        return lang_response(request, {"group_id": group_id, "camera_id": camera_id,
                                       "deleted": True}, p)

    # ---- 拓扑通行边（FR-018） -------------------------------------------
    @router.post("/groups/{group_id}/edges", status_code=201)
    async def edge_create(group_id: str, request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        _group(p, group_id, lang)
        body = await _body(request)
        from_camera, to_camera = _text(body.get("from_camera")), _text(body.get("to_camera"))
        if not from_camera or not to_camera:
            _invalid(lang, "from_camera/to_camera")
        if body.get("min_pass_s") is None:
            _invalid(lang, "min_pass_s")
        try:
            min_pass = _num(body.get("min_pass_s"))
            max_pass = _num_or_none(body.get("max_pass_s"))
            confidence = _num(body.get("confidence")) if body.get("confidence") is not None else 0.8
            edge = CameraEdge(from_camera, to_camera, min_pass_s=min_pass,
                              max_pass_s=max_pass, confidence=confidence)
        except ValueError:
            _err(lang, "invalid_topology_edge", 422,
                 "region.error.invalid_topology_edge", field="from_camera/to_camera/min_pass_s/max_pass_s")
            return  # unreachable：_err 必抛
        source = _text(body.get("source")) or "manual"
        if source not in EDGE_SOURCES:
            _invalid(lang, "source")
        row = repo.create_topology_edge(
            db, tenant_id=p.tenant_id, user_id=p.user_id, group_id=group_id,
            from_camera=edge.from_camera, to_camera=edge.to_camera,
            min_pass_s=edge.min_pass_s, max_pass_s=edge.max_pass_s,
            confidence=edge.confidence, source=source)
        audit(request, "region_edge_create", p=p, target=row["edge_id"])
        return lang_response(request, _edge_public(row), p, status=201)

    @router.get("/groups/{group_id}/edges")
    async def edge_list(group_id: str, request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        _group(p, group_id, lang)
        rows = repo.list_topology_edges(db, tenant_id=p.tenant_id, user_id=p.user_id,
                                        group_id=group_id)
        return lang_response(request, {"items": [_edge_public(row) for row in rows],
                                       "count": len(rows)}, p)

    @router.patch("/edges/{edge_id}")
    async def edge_update(edge_id: str, request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        current = _edge_row(p, edge_id, lang)
        body = await _body(request)
        patch = {key: body[key] for key in ("min_pass_s", "max_pass_s", "confidence",
                                            "source") if key in body}
        if "source" in patch and _text(patch["source"]) not in EDGE_SOURCES:
            _invalid(lang, "source")
        merged = {
            "min_pass_s": patch.get("min_pass_s", current["min_pass_s"]),
            "max_pass_s": patch.get("max_pass_s", current["max_pass_s"]),
            "confidence": patch.get("confidence", current["confidence"]),
        }
        try:
            CameraEdge(current["from_camera"], current["to_camera"],
                       min_pass_s=_num(merged["min_pass_s"]),
                       max_pass_s=_num_or_none(merged["max_pass_s"]),
                       confidence=_num(merged["confidence"]))
        except ValueError:
            _err(lang, "invalid_topology_edge", 422,
                 "region.error.invalid_topology_edge", field="min_pass_s/max_pass_s/confidence")
        row = repo.update_topology_edge(db, p.tenant_id, p.user_id, edge_id, patch)
        if row is None:
            _not_found(lang, "region.error.edge_not_found", "edge_id")
        stale = _stale_group(p, current["group_id"]) if patch else 0
        audit(request, "region_edge_update", p=p, target=edge_id, detail=f"version={row['version']}")
        return lang_response(request, {"edge": _edge_public(row),
                                       "stale_fused_events": stale}, p)

    @router.delete("/edges/{edge_id}")
    async def edge_delete(edge_id: str, request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        current = _edge_row(p, edge_id, lang)
        if not repo.delete_topology_edge(db, p.tenant_id, p.user_id, edge_id):
            _not_found(lang, "region.error.edge_not_found", "edge_id")
        stale = _stale_group(p, current["group_id"])
        audit(request, "region_edge_delete", p=p, target=edge_id)
        return lang_response(request, {"edge_id": edge_id, "deleted": True,
                                       "stale_fused_events": stale}, p)

    @router.post("/reachability")
    async def reachability(request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        body = await _body(request)
        from_camera, to_camera = _text(body.get("from_camera")), _text(body.get("to_camera"))
        if not from_camera or not to_camera:
            _invalid(lang, "from_camera/to_camera")
        group_id = _text(body.get("group_id"))
        edges: list[dict] = []
        if group_id:
            _group(p, group_id, lang)
            edges = repo.list_topology_edges(db, tenant_id=p.tenant_id, user_id=p.user_id,
                                             group_id=group_id)
        topology = CameraTopology(edges=edges)
        try:
            offset = offset_from(body.get("offset"))
            tolerance = (_num(body.get("tolerance_s"))
                         if body.get("tolerance_s") is not None
                         else DEFAULT_PASS_TIME_TOLERANCE_S)
            result = topology.reachability(
                from_camera, to_camera,
                t_from_s=body.get("t_from_s"), t_to_s=body.get("t_to_s"),
                elapsed_s=body.get("elapsed_s"), offset=offset, tolerance_s=tolerance)
        except ValueError:
            _err(lang, "validation_failed", 422, "region.error.reachability_input",
                 field="elapsed_s/t_from_s/t_to_s/offset/tolerance_s")
            return  # unreachable：_err 必抛
        clock = result.get("offset") or {}
        result["group_id"] = group_id
        result["trace_summary"] = {
            "offset_s": None if clock.get("unknown") else clock.get("offset_s"),
            "elapsed_s": result.get("elapsed_s"),
            "edge": result.get("edge"),
            "allowed_window": result.get("pass_time_s"),
        }
        if result.get("reason_code") == "no_topology_edge":
            result["declaration_zh"] = t("region.declaration.no_topology", "zh")
            result["declaration_en"] = t("region.declaration.no_topology", "en")
        return lang_response(request, result, p)

    # ---- 时钟标定（FR-016） ---------------------------------------------
    @router.post("/calibrations", status_code=201)
    async def calibration_create(request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        body = await _body(request)
        video_id = _text(body.get("video_id"))
        if not video_id:
            _invalid(lang, "video_id")
        video = _video(p, video_id, lang)
        alignment = _text(body.get("alignment")) or "unknown"
        offset_source = _text(body.get("offset_source")) or "unknown"
        try:
            offset_s = _num_or_none(body.get("offset_s"))
            uncertainty_s = (_num(body.get("uncertainty_s"))
                             if body.get("uncertainty_s") is not None else None)
            anchor_from_ms = _num_or_none(body.get("anchor_from_ms"))
            anchor_to_ms = _num_or_none(body.get("anchor_to_ms"))
        except ValueError:
            _invalid(lang, "offset_s/uncertainty_s/anchor_from_ms/anchor_to_ms")
            return  # unreachable：_err 必抛
        offset_s = _validate_calibration(
            lang, alignment=alignment, offset_source=offset_source,
            offset_s=offset_s, uncertainty_s=uncertainty_s,
            anchor_from_ms=anchor_from_ms, anchor_to_ms=anchor_to_ms)
        if alignment == "unknown":
            uncertainty_s = uncertainty_s if uncertainty_s is not None else DEFAULT_UNCERTAINTY_S
        elif alignment == "shared" and uncertainty_s is None:
            uncertainty_s = 0.0  # 声明共享时基即声明同钟；不确定度缺省 0
        row = repo.create_clock_calibration(
            db, tenant_id=p.tenant_id, user_id=p.user_id, video_id=video_id,
            camera_id=_text(body.get("camera_id")) or _text(video.get("camera_id")),
            offset_s=offset_s,
            uncertainty_s=uncertainty_s if uncertainty_s is not None else DEFAULT_UNCERTAINTY_S,
            offset_source=offset_source, alignment=alignment,
            basis_zh=_text(body.get("basis_zh")), basis_en=_text(body.get("basis_en")),
            anchor_from_ms=anchor_from_ms, anchor_to_ms=anchor_to_ms)
        audit(request, "region_calibration_create", p=p, target=row["calibration_id"])
        return lang_response(request, _cal_public(row), p, status=201)

    @router.get("/calibrations")
    async def calibration_list(request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        video_id = _text(request.query_params.get("video_id"))
        if video_id:
            _video(p, video_id, lang)
        rows = repo.list_clock_calibrations(db, tenant_id=p.tenant_id, user_id=p.user_id,
                                            video_id=video_id or None)
        return lang_response(request, {"items": [_cal_public(row) for row in rows],
                                       "count": len(rows)}, p)

    @router.patch("/calibrations/{calibration_id}")
    async def calibration_update(calibration_id: str, request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        current = _cal_row(p, calibration_id, lang)
        body = await _body(request)
        allowed = ("offset_s", "uncertainty_s", "offset_source", "alignment",
                   "basis_zh", "basis_en", "anchor_from_ms", "anchor_to_ms", "camera_id")
        patch = {key: body[key] for key in allowed if key in body}
        merged = {key: patch.get(key, current.get(key)) for key in (
            "offset_s", "uncertainty_s", "offset_source", "alignment",
            "anchor_from_ms", "anchor_to_ms")}
        try:
            offset_s = _num_or_none(merged["offset_s"])
            uncertainty_s = _num_or_none(merged["uncertainty_s"])
            anchor_from_ms = _num_or_none(merged["anchor_from_ms"])
            anchor_to_ms = _num_or_none(merged["anchor_to_ms"])
        except ValueError:
            _invalid(lang, "offset_s/uncertainty_s/anchor_from_ms/anchor_to_ms")
            return  # unreachable：_err 必抛
        validated_offset = _validate_calibration(
            lang, alignment=_text(merged["alignment"]) or "unknown",
            offset_source=_text(merged["offset_source"]) or "unknown",
            offset_s=offset_s, uncertainty_s=uncertainty_s,
            anchor_from_ms=anchor_from_ms, anchor_to_ms=anchor_to_ms)
        if "offset_s" not in patch and validated_offset is not None:
            # 锚点推导出的偏移必须落库（否则 measured 缺 offset 会被 repo 拒绝）。
            patch["offset_s"] = validated_offset
        try:
            row = repo.update_clock_calibration(db, p.tenant_id, p.user_id, calibration_id, patch)
        except ValueError:
            _err(lang, "validation_failed", 422, "region.error.measured_offset_required",
                 field="offset_s/uncertainty_s")
            return  # unreachable：_err 必抛
        if row is None:
            _not_found(lang, "region.error.calibration_not_found", "calibration_id")
        stale = _stale_video(p, current["video_id"], _text(current.get("camera_id"))) if patch else 0
        audit(request, "region_calibration_update", p=p, target=calibration_id,
              detail=f"version={row['version']}")
        return lang_response(request, {"calibration": _cal_public(row),
                                       "stale_fused_events": stale}, p)

    # ---- 墙钟时间线（FR-017） -------------------------------------------
    @router.post("/timeline")
    async def timeline(request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        body = await _body(request)
        sources, unavailable, group_id = _timeline_sources(p, body, lang)
        calibrations = {
            source["source_id"]: cal
            for source in sources
            if (cal := repo.latest_clock_calibration(
                db, tenant_id=p.tenant_id, user_id=p.user_id,
                video_id=source["source_id"])) is not None
        }
        try:
            result = build_region_timeline(sources, calibrations)
        except ValueError:
            _invalid(lang, "sources")
            return  # unreachable：_err 必抛
        result["unaligned_sources"] = [*unavailable, *result["unaligned_sources"]]
        result["group_id"] = group_id
        if not result["items"]:
            result["declaration_zh"] = t("region.declaration.empty_timeline", "zh")
            result["declaration_en"] = t("region.declaration.empty_timeline", "en")
        return lang_response(request, result, p)

    # ---- 区域案卷只读投影（FR-024） -------------------------------------
    @router.get("/dossier/{investigation_id}")
    async def dossier(investigation_id: str, request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        row = db.one(
            "SELECT investigation_id, video_id FROM investigations"
            " WHERE investigation_id = ? AND tenant_id = ? AND user_id = ?",
            (investigation_id, p.tenant_id, p.user_id),
        )
        if row is None:
            _not_found(lang, "region.error.investigation_not_found", "investigation_id")
        group_id = _text(request.query_params.get("group_id"))
        timeline_items: list[dict] = []
        if group_id:
            sources, unavailable, _ = _timeline_sources(p, {"group_id": group_id}, lang)
            calibrations = {
                source["source_id"]: cal
                for source in sources
                if (cal := repo.latest_clock_calibration(
                    db, tenant_id=p.tenant_id, user_id=p.user_id,
                    video_id=source["source_id"])) is not None
            }
            projection = build_region_timeline(sources, calibrations)
            timeline_items = projection["items"]
        elif _text(row["video_id"]):
            video = repo.get_video(db, p.tenant_id, _text(row["video_id"]), p.user_id)
            if video is not None:
                cal = repo.latest_clock_calibration(db, tenant_id=p.tenant_id,
                                                    user_id=p.user_id, video_id=video["id"])
                projection = build_region_timeline(
                    [{"source_id": video["id"],
                      "camera_id": _text(video.get("camera_id")) or video["id"],
                      "capture_time": video.get("capture_time") or "",
                      "timezone": _text(video.get("timezone")) or "UTC",
                      "duration_s": video.get("duration_s"),
                      "content_hash": video.get("sha256") or ""}],
                    {video["id"]: cal} if cal else {})
                timeline_items = projection["items"]
        events = repo.list_fused_events(db, tenant_id=p.tenant_id, user_id=p.user_id,
                                        investigation_id=investigation_id)
        body_events: list[dict] = []
        missing_triplet: list[str] = []
        for event in events:
            corroborations = repo.list_event_corroborations(
                db, tenant_id=p.tenant_id, user_id=p.user_id,
                fused_event_id=event["fused_event_id"])
            projected = _fused_public(event, corroborations)
            if projected["body_eligible"]:
                body_events.append(projected)
            else:
                missing_triplet.append(str(event["fused_event_id"]))
        limitations_zh = [t("region.declaration.fusion_pending", "zh")]
        limitations_en = [t("region.declaration.fusion_pending", "en")]
        if not body_events and not timeline_items:
            limitations_zh.append(t("region.declaration.empty_timeline", "zh"))
            limitations_en.append(t("region.declaration.empty_timeline", "en"))
        revision_row = db.one(
            "SELECT revision FROM investigation_working_sets"
            " WHERE investigation_id = ? AND tenant_id = ? AND user_id = ?"
            " AND status = 'current' ORDER BY revision DESC LIMIT 1",
            (investigation_id, p.tenant_id, p.user_id),
        )
        payload = {
            "investigation_id": investigation_id,
            "group_id": group_id or None,
            "schema_version": "region-dossier@1",
            "timeline": timeline_items,
            "fused_events": body_events,
            "cross_source_candidates": [],
            "coverage": {"per_source": [], "region_gaps": [], "unexplained_periods": []},
            "cost": {
                "parent": {"model_calls": None, "input_tokens": None, "output_tokens": None,
                           "cpu_s": None, "wall_s": None, "decoded_frames": None,
                           "storage_bytes": None, "balance_state": "unknown"},
                "children": [],
                "queue_wall_s": None,
            },
            "limitations": {"zh": limitations_zh, "en": limitations_en,
                            "events_missing_triplet": missing_triplet},
            "status": "partial",
        }
        if revision_row is not None:
            payload["working_set_revision"] = int(revision_row["revision"])
        return lang_response(request, payload, p)

    # ---- 融合触发（US5 T047：确定性归约器，零模型调用，FR-020/021） ------
    @router.post("/fuse")
    async def fuse(request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        body = await _body(request)
        investigation_id = _text(body.get("investigation_id"))
        if not investigation_id:
            _err(lang, "validation_failed", 422, "region.error.validation_failed",
                 field="investigation_id")
            return  # unreachable：_err 必抛
        row = db.one(
            "SELECT investigation_id FROM investigations"
            " WHERE investigation_id = ? AND tenant_id = ? AND user_id = ?",
            (investigation_id, p.tenant_id, p.user_id),
        )
        if row is None:
            _not_found(lang, "region.error.investigation_not_found", "investigation_id")
        sources, unavailable, group_id = _timeline_sources(p, body, lang)
        calibrations = {
            source["source_id"]: cal
            for source in sources
            if (cal := repo.latest_clock_calibration(
                db, tenant_id=p.tenant_id, user_id=p.user_id,
                video_id=source["source_id"])) is not None
        }
        edges = (repo.list_topology_edges(db, tenant_id=p.tenant_id,
                                          user_id=p.user_id, group_id=group_id)
                 if group_id else [])
        topology = CameraTopology(edges=edges)
        from ..agent.session.region_fusion import build_region_dossier, fuse_region_events
        inputs = {
            "sources": sources,
            "measurement_track": body.get("measurement_track") or [],
            "semantic_track": body.get("semantic_track") or [],
            "appearances": body.get("appearances") or [],
            "zone_aliases": body.get("zone_aliases") or {},
            "investigation_id": investigation_id,
            "group_id": group_id,
            "topology": topology,
            "unsubmitted_sources": unavailable,
            "source_failures": body.get("source_failures") or [],
        }
        try:
            result = fuse_region_events(inputs, tenant_id=p.tenant_id,
                                        user_id=p.user_id, db=db)
        except ValueError as exc:
            _err(lang, "validation_failed", 422, "region.error.validation_failed",
                 field=str(exc))
            return  # unreachable：_err 必抛
        try:
            timeline = build_region_timeline(sources, calibrations)
        except ValueError:
            timeline = {"items": [], "unaligned_sources": [], "count": 0}
        coverage = body.get("coverage") or {
            "per_source": [], "region_gaps": [], "unexplained_periods": []}
        cost = body.get("cost") or {"parent": {}, "children": []}
        dossier = build_region_dossier(
            result, timeline, coverage, cost, lang=lang if lang in ("zh", "en") else "zh")
        audit(request, "region_fuse", p=p, target=investigation_id,
              detail=f"fused={len(result.get('fused_events') or [])} group={group_id}")
        return lang_response(request, {"fusion": result, "dossier": dossier}, p)

    return router


def mount_regions_api(
    app,
    *,
    settings=None,
    db,
    principal_of: Callable,
    lang_response: Callable,
    lang_of: Callable,
    audit: Callable,
    api_error: Callable,
) -> None:
    """把 `/api/regions*` 挂到应用上（在 create_app 内调用一次）。

    端点定义集中在 `APIRouter(prefix="/api/regions")`；注册时按旧版
    include_router 语义把已带前缀的 APIRoute 平铺进 app.router——FastAPI
    0.153 的 include_router 会包一层 `_IncludedRouter`（无 `.path`），破坏
    既有契约测试对 `route.path` 的遍历（test_evaluation_api 等）。平铺后与
    平台既有装饰器挂载在 app.routes 里同形。
    """
    router = build_regions_router(
        db=db, principal_of=principal_of, lang_response=lang_response,
        lang_of=lang_of, audit=audit, api_error=api_error,
    )
    app.router.routes.extend(router.routes)
