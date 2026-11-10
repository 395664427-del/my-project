"""勘查端点（032 · T042/T043）。

最小可用面：估算 / 受理 / 查询 / 取答案 / 取消。**不含写操作**，也不自动提交
P0–P6（FR-071）。

三条纪律：
- 租户纪律：所有按 id 的读写都带 `tenant_id + user_id`；跨用户返回同形 404；
- 不撒谎：能力缺失在响应里给 `capabilities[].status`，不让前端猜；
- 不阻塞过久：执行放在线程池里，并受 `investigation_wall_s` 约束。

**执行模式（P0-7）**：默认同步（兼容旧客户端，响应 `job.status="synchronous"`）；
传 `async=true` 时事务写 queued job 并返回 202，runner 逐步持久化快照，
支持 `POST /{id}/cancel` 与 `POST /{id}/resume`。
"""

from __future__ import annotations

import time
from typing import Any, Callable

from fastapi import Request
from fastapi.concurrency import run_in_threadpool

from ..agent.jobs import runner as jobs
from ..agent.loop import service as investigation_service
from ..config import DEFAULT_FAST_MODEL, DEFAULT_STRONG_MODEL
from ..agent.loop import store as investigation_store
from ..agent.tools import registry as tools_registry
from . import repo

#: 单次请求允许的勘查步数上限（防止脚本策略以外的东西无限跑）。
MAX_STEPS = 24


def mount_investigations_api(
    app,
    *,
    settings,
    db,
    principal_of: Callable,
    lang_response: Callable,
    lang_of: Callable,
    audit: Callable,
    api_error,
    box=None,
) -> None:
    """把 `/api/investigations*` 挂到应用上（在 create_app 内调用一次）。"""

    def _raise(code: str, status: int, lang: str, *, zh: str, en: str, **details) -> None:
        raise api_error(code, status, lang, detail_zh=zh, detail_en=en, **details)

    def _not_found(lang: str, field: str = "investigation_id") -> None:
        _raise("not_found", 404, lang,
               zh="找不到该勘查（不存在、属于其它用户，或当前不可见）。",
               en="Investigation not found (missing, owned by another user, or not visible).",
               field=field)

    def _enabled(lang: str) -> None:
        if not bool(getattr(settings, "investigation_enabled", False)):
            _raise("capability_gap", 503, lang,
                   zh="勘查能力未开启（PANOPTES_INVESTIGATION_ENABLED=false）。",
                   en="Investigation is disabled (PANOPTES_INVESTIGATION_ENABLED=false).",
                   capability="agent.investigation.loop")

    def _video(p, body: dict[str, Any], lang: str) -> dict[str, Any]:
        video_id = str(body.get("video_id") or "").strip()
        if not video_id:
            _raise("validation_failed", 400, lang,
                   zh="必须提供 video_id。", en="video_id is required.", field="video_id")
        video = repo.get_video(db, p.tenant_id, video_id, p.user_id)
        if not video:
            _not_found(lang, "video_id")
        return video

    # ---- 估算 -----------------------------------------------------------
    @app.post("/api/investigations/estimate")
    async def investigation_estimate(request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        _enabled(lang)
        body = await request.json()
        video = _video(p, body or {}, lang)
        preset = str((body or {}).get("preset") or "standard").strip().lower()
        data = investigation_service.estimate(settings=settings, video=video, preset=preset)
        audit(request, "investigation_estimate", p=p, target=str(video.get("id") or ""),
              detail=preset)
        return lang_response(request, data, p)

    # ---- 受理 -----------------------------------------------------------
    @app.post("/api/investigations")
    async def investigation_create(request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        _enabled(lang)
        body = await request.json()
        video = _video(p, body or {}, lang)
        question = str((body or {}).get("question") or "").strip()
        if not question:
            _raise("validation_failed", 400, lang,
                   zh="必须提供 question（开放问法即可）。",
                   en="question is required (an open question is fine).", field="question")
        preset = str((body or {}).get("preset") or "standard").strip().lower()
        if preset == "unlimited" and not bool((body or {}).get("ack_estimate")):
            _raise("acknowledgement_required", 400, lang,
                   zh="选择“不限”前必须先看预估并确认（ack_estimate=true）。",
                   en="Choosing 'unlimited' requires previewing the estimate and ack_estimate=true.",
                   field="ack_estimate")
        override = str((body or {}).get("catalog") or "").strip().lower()

        # 解析本次要用的模型（显式档案 > 用户默认 > 系统默认 > 本机 > 无）。
        # 解析失败不阻断勘查：没有视觉模型时如实降级为"只采样不判读"。
        resolved = None
        if box is not None:
            try:
                from . import modelconfig

                resolved = modelconfig.resolve(
                    db, settings, box, user_id=p.user_id,
                    fast_default=DEFAULT_FAST_MODEL, strong_default=DEFAULT_STRONG_MODEL,
                    lang=lang, profile_id=str((body or {}).get("model_profile_id") or ""))
            except Exception:  # noqa: BLE001 - 模型解析失败要降级而不是 500
                resolved = None

        if bool((body or {}).get("async")):
            job = jobs.create_job(
                db, tenant_id=p.tenant_id, user_id=p.user_id,
                video_id=str(video.get("id") or ""), question=question,
                preset=preset, lang=lang, max_steps=MAX_STEPS,
                catalog_override=override,
                model_profile_id=str((body or {}).get("model_profile_id") or ""))
            jobs.start_job_thread(db, settings, job["job_id"], resolved=resolved,
                                  tenant_id=p.tenant_id, user_id=p.user_id)
            audit(request, "investigation_create_async", p=p,
                  target=job["investigation_id"], detail=preset)
            return lang_response(request, {
                "investigation_id": job["investigation_id"],
                "status": "queued",
                "job": {"job_id": job["job_id"], "status": "queued",
                        "resumable": True},
                "video_id": str(video.get("id") or ""),
            }, p, status=202)

        started = time.perf_counter()
        try:
            result = await run_in_threadpool(
                investigation_service.run_once,
                db=db, settings=settings, tenant_id=p.tenant_id, user_id=p.user_id,
                video=video, question=question, preset=preset, lang=lang,
                max_steps=MAX_STEPS, catalog_override=override, resolved=resolved,
            )
        except ValueError as exc:
            code = str(exc)
            if code in ("media_missing", "duration_unknown"):
                _raise("media_unavailable", 409, lang,
                       zh="这段视频的源文件不可读或时长未知，无法勘查。不要猜测内容。",
                       en="The source file is unreadable or its duration is unknown; "
                          "refusing to guess.", capability="media")
            _raise("investigation_failed", 500, lang,
                   zh=f"勘查失败：{code}", en=f"investigation failed: {code}", reason=code)
        except RuntimeError as exc:
            _raise("investigation_failed", 500, lang,
                   zh=f"勘查中止（账本或收尾失败）：{exc}",
                   en=f"investigation aborted (ledger or finish failed): {exc}",
                   reason=str(exc))

        elapsed = round((time.perf_counter() - started) * 1000.0, 1)
        audit(request, "investigation_create", p=p,
              target=result.state.investigation_id, detail=preset)
        return lang_response(request, {
            "investigation_id": result.state.investigation_id,
            "status": result.state.status,
            "role_id": result.state.role_id,
            "plan": result.plan,
            "answer": result.answer,
            "coverage": result.state.coverage,
            "budget": result.state.budget,
            "capabilities": tools_registry.describe(lang),
            "model": {"source": getattr(resolved, "source", "none"),
                      "label": getattr(resolved, "label", ""),
                      "vision_ok": bool(getattr(resolved, "vision_ok", False))},
            "job": {"status": "synchronous", "elapsed_ms": elapsed,
                    "resumable": False,
                    "note_zh": "本版为同步执行；断线续跑在 US6",
                    "note_en": "synchronous in this version; resumable jobs land in US6"},
        }, p, status=200)

    # ---- 列表 -----------------------------------------------------------
    @app.get("/api/investigations")
    async def investigation_list(request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        _enabled(lang)
        raw = request.query_params.get("limit")
        try:
            limit = int(raw) if raw else 20
        except (TypeError, ValueError):
            limit = 20
        rows = investigation_store.list_recent(db, tenant_id=p.tenant_id,
                                               user_id=p.user_id, limit=limit)
        return lang_response(request, {"items": rows, "count": len(rows)}, p)

    # ---- 详情 -----------------------------------------------------------
    @app.get("/api/investigations/{investigation_id}")
    async def investigation_detail(investigation_id: str, request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        _enabled(lang)
        state = investigation_store.load(db, investigation_id,
                                         tenant_id=p.tenant_id, user_id=p.user_id)
        if state is None:
            job = jobs.job_for_investigation(db, p.tenant_id, p.user_id, investigation_id)
            if job is not None:
                return lang_response(request, {
                    "investigation_id": investigation_id,
                    "status": str(job.get("status") or "queued"),
                    "state_version": int(job.get("last_consistent_version") or 0),
                    "job": _job_public(db, p, investigation_id),
                    "capabilities": tools_registry.describe(lang),
                }, p)
            _not_found(lang)
        return lang_response(request, {
            "investigation_id": state.investigation_id,
            "status": state.status,
            "role_id": state.role_id,
            "state_version": int(state.to_dict().get("state_version") or 1),
            "coverage": state.coverage,
            "budget": state.budget,
            "free_signal": {"passed": state.free_signal_passed,
                            "detail": state.to_dict().get("free_signal_detail")},
            "steps": investigation_store.steps(db, investigation_id,
                                               tenant_id=p.tenant_id, user_id=p.user_id),
            "job": _job_public(db, p, investigation_id),
            # 能力清单随详情返回：前端不必再猜"哪些原语现在是好的"。
            "capabilities": tools_registry.describe(lang),
        }, p)

    @app.get("/api/investigations/{investigation_id}/answer")
    async def investigation_answer(investigation_id: str, request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        _enabled(lang)
        state = investigation_store.load(db, investigation_id,
                                         tenant_id=p.tenant_id, user_id=p.user_id)
        if state is None:
            _not_found(lang)
        try:
            answer = investigation_service._finish(  # noqa: SLF001 - 同一出口，避免第二套闸门
                state, lang=lang, plan={"mode": "direct", "reason_zh": "", "reason_en": ""})
        except Exception as exc:  # noqa: BLE001 - 收尾失败要如实说
            _raise("investigation_failed", 500, lang,
                   zh=f"无法从当前状态生成答案：{exc}",
                   en=f"cannot build an answer from the current state: {exc}",
                   reason=type(exc).__name__)
        return lang_response(request, {"investigation_id": investigation_id, "answer": answer}, p)

    # ---- 取消 -----------------------------------------------------------
    @app.post("/api/investigations/{investigation_id}/cancel")
    async def investigation_cancel(investigation_id: str, request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        _enabled(lang)
        job = jobs.job_for_investigation(db, p.tenant_id, p.user_id, investigation_id)
        if job is not None and str(job.get("status")) in jobs.ACTIVE:
            jobs.request_cancel(db, p.tenant_id, p.user_id, str(job["job_id"]))
            audit(request, "investigation_cancel_requested", p=p, target=investigation_id)
            return lang_response(request, {
                "investigation_id": investigation_id,
                "status": "cancelling",
                "job": {"job_id": job["job_id"], "status": "cancelling",
                        "resumable": True},
            }, p, status=202)
        state = investigation_store.load(db, investigation_id,
                                         tenant_id=p.tenant_id, user_id=p.user_id)
        if state is None:
            _not_found(lang)
        try:
            state = state.transition("cancelled")
        except ValueError as exc:
            _raise("conflict", 409, lang,
                   zh=f"当前状态不可取消：{exc}", en=f"cannot cancel in this state: {exc}",
                   current_status=state.status)
        investigation_store.save(db, state, tenant_id=p.tenant_id, user_id=p.user_id)
        audit(request, "investigation_cancel", p=p, target=investigation_id)
        return lang_response(request, {"investigation_id": investigation_id,
                                       "status": state.status}, p)


    # ---- 恢复 -----------------------------------------------------------
    @app.post("/api/investigations/{investigation_id}/resume")
    async def investigation_resume(investigation_id: str, request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        _enabled(lang)
        job = jobs.job_for_investigation(db, p.tenant_id, p.user_id, investigation_id)
        if job is None:
            _not_found(lang)
        status = str(job.get("status") or "")
        if status not in ("failed", "cancelled"):
            _raise("conflict", 409, lang,
                   zh=f"当前作业状态不可恢复：{status}",
                   en=f"job cannot be resumed in status: {status}",
                   current_status=status)
        if not str(job.get("state_json") or ""):
            _raise("conflict", 409, lang,
                   zh="没有可恢复的一致快照。",
                   en="no consistent snapshot to resume from.")
        with db.tx() as cur:
            cur.execute(
                "UPDATE investigation_jobs SET status='queued', error='',"
                " cancel_requested_at='', updated_at=?"
                " WHERE job_id=? AND tenant_id=? AND user_id=?",
                (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                 str(job["job_id"]), p.tenant_id, p.user_id))
        jobs.start_job_thread(db, settings, str(job["job_id"]),
                              tenant_id=p.tenant_id, user_id=p.user_id)
        audit(request, "investigation_resume", p=p, target=investigation_id)
        return lang_response(request, {
            "investigation_id": investigation_id,
            "job": {"job_id": job["job_id"], "status": "queued", "resumable": True},
        }, p, status=202)


def _job_public(db, p, investigation_id: str) -> dict[str, Any] | None:
    job = jobs.job_for_investigation(db, p.tenant_id, p.user_id, investigation_id)
    if job is None:
        return None
    return {
        "job_id": job.get("job_id"),
        "status": job.get("status"),
        "resumable": str(job.get("status")) in ("failed", "cancelled", "queued", "running"),
        "last_consistent_version": int(job.get("last_consistent_version") or 0),
        "error": str(job.get("error") or ""),
    }


__all__ = ["mount_investigations_api", "MAX_STEPS"]
