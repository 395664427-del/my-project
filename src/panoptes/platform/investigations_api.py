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

import copy
import hashlib
import inspect
import json
import re
import time
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any, Callable

from fastapi import Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from ..agent import run_events
from ..agent.jobs import runner as jobs
from ..agent.loop import cost as cost_mod
from ..agent.loop import service as investigation_service
from ..agent.loop import store as investigation_store
from ..agent.session import delivery as session_delivery
from ..agent.session import service as session_service
from ..agent.session.budget import BudgetError
from ..agent.session.contracts import Reason
from ..agent.session.errors import SessionError
from ..agent.session.invocation import InvocationError
from ..agent.session.state import DeliveryState, EvidenceGraphRef
from ..agent.session.store import (
    InvestigationSessionStore,
    RevisionConflict,
    SessionNotFound,
    SessionStoreError,
)
from ..agent.tools import registry as tools_registry
from ..config import DEFAULT_FAST_MODEL, DEFAULT_STRONG_MODEL
from ..evidence import graph as evidence_domain
from ..evidence import store as evidence_store
from ..evidence.coverage import CoverageObservation
from ..media.long_video import LongVideoError, LongVideoSource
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
    session_factory: Callable | None = None,
    session_tools=(),
    session_turn_runner: Callable | None = None,
    initial_assessor: Callable | None = None,
    evidence_graph_loader: Callable | None = None,
    long_video_catalog_factory: Callable | None = None,
) -> None:
    """把 `/api/investigations*` 挂到应用上（在 create_app 内调用一次）。

    043 的 `/api/investigation-sessions*` 复用本入口；执行器和初始 assess 均由
    挂载方显式注入，缺省时只提供持久化/只读能力并如实返回 Provider 缺口。
    """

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
            if str(exc) == "legacy_investigation_loop_retired":
                _raise(
                    "capability_gap", 410, lang,
                    zh="旧勘查循环已退出生产；请使用统一 InvestigationSession 入口。",
                    en="The legacy investigation loop is retired; use the unified "
                       "InvestigationSession entrypoint.",
                    reason=str(exc),
                )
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

    # ---- 成本报表（T106 / FR-096）--------------------------------------
    @app.get("/api/investigations/{investigation_id}/cost")
    async def investigation_cost(investigation_id: str, request: Request):
        """只读的成本报表：按能力归因 + SC-012 达标判定。

        三条纪律：
        - 租户 + 属主收窄，跨用户与不存在同形 404（`store.load` 已按属主过滤）；
        - 没有账本时返回**空说明**（`available=false`、`totals=null`），
          不把"没有记录"当成"成本为 0"，更不编数字；
        - 未知用量只计入 `unknown_entries`，不参与合计。
        """
        p = principal_of(request)
        lang = lang_of(request, p)
        _enabled(lang)
        state = investigation_store.load(db, investigation_id,
                                         tenant_id=p.tenant_id, user_id=p.user_id)
        if state is None:
            _not_found(lang)
        entries = state.cost_entries
        state_version = int(state.to_dict().get("state_version") or 1)
        if not entries:
            return lang_response(request, {
                "investigation_id": investigation_id,
                "available": False,
                "status": state.status,
                "state_version": state_version,
                "ledger": {"present": False, "entries": 0},
                "totals": None,
                "capabilities": [],
                "common": None,
                "unattributed": None,
                "attributed_share": None,
                "share_basis": None,
                "target": cost_mod.ATTRIBUTION_TARGET,
                "meets_target": None,
                "budget": None,
                "summary_zh": ("本次勘查没有成本账本（可能早于 032 成本记账，或尚未记录）；"
                               "不给出任何成本数字——“没有记录”不等于“成本为零”。"),
                "summary_en": ("This investigation has no cost ledger (it may predate 032 "
                               "cost accounting, or nothing has been recorded yet); no cost "
                               "numbers are reported: 'no record' is not 'zero cost'."),
                "note_zh": "补跑或等待记账后再查询，才能得到按能力归因的成本。",
                "note_en": "Re-run or wait for accounting before expecting a per-capability report.",
            }, p)

        report = cost_mod.by_capability(entries, budget=state.budget)
        return lang_response(request, {
            "investigation_id": investigation_id,
            "available": True,
            "status": state.status,
            "state_version": state_version,
            "ledger": {"present": True, "entries": len(entries)},
            "totals": report["totals"],
            "capabilities": report["capabilities"],
            "common": report["common"],
            "unattributed": report["unattributed"],
            "attributed": report["attributed"],
            "attributed_share": report["attributed_share"],
            "share_basis": report["share_basis"],
            "target": report["target"],
            "meets_target": report["meets_target"],
            "budget": report["budget"],
            "summary_zh": _cost_summary(report, zh=True),
            "summary_en": _cost_summary(report, zh=False),
            "note_zh": ("成本来自成本账本（cost_entries）的逐笔记录；用量未知的调用计入 "
                        "unknown_entries，不当作 0；能力标签见 capabilities/op 与 role 的映射。"),
            "note_en": ("Costs come from the per-invocation ledger (cost_entries); calls with "
                        "unknown usage are counted in unknown_entries and never treated as 0."),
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

    # 043 T062：统一 InvestigationSession HTTP 投影。与上述 032 路由无路径冲突。
    _mount_investigation_session_api(
        app,
        settings=settings,
        db=db,
        principal_of=principal_of,
        lang_response=lang_response,
        lang_of=lang_of,
        audit=audit,
        session_factory=session_factory,
        session_tools=session_tools,
        session_turn_runner=session_turn_runner,
        initial_assessor=initial_assessor,
        evidence_graph_loader=evidence_graph_loader,
        long_video_catalog_factory=long_video_catalog_factory,
    )


#: 份额基准轴的中英标签（成本报表 summary 用；未知轴原样显示）。
_COST_BASIS_LABELS: dict[str, tuple[str, str]] = {
    "tokens": ("tokens", "tokens"),
    "wall_ms": ("墙钟", "wall time"),
    "cpu_s": ("CPU", "CPU time"),
    "amount": ("金额", "amount"),
    "entries": ("条目数", "entries"),
}


def _cost_summary(report: dict[str, Any], *, zh: bool) -> str:
    """成本报表的一句话摘要（双语）：数字只来自账本，裁掉未知用量。"""
    totals = report.get("totals") or {}
    entries = int(totals.get("entries") or 0)
    tokens = float(totals.get("tokens") or 0.0)
    wall_s = float(totals.get("wall_ms") or 0.0) / 1000.0
    cpu_s = float(totals.get("cpu_s") or 0.0)
    unknown = int(totals.get("unknown_entries") or 0)
    share = report.get("attributed_share")
    target = float(report.get("target") or 0.9)
    basis = report.get("share_basis") or ""
    common = (report.get("common") or {}).get("totals") or {}
    common_entries = int(common.get("entries") or 0)
    budget = report.get("budget") or {}
    ratio = budget.get("ratio")
    axis = str(budget.get("axis") or "")
    if zh:
        parts = [f"本次勘查成本账本 {entries} 笔：tokens {tokens:.0f}、墙钟 {wall_s:.2f}s、"
                 f"CPU {cpu_s:.2f}s（未知用量 {unknown} 笔，不计入数字）"]
        if share is None:
            parts.append("没有任何可归因的用量")
        else:
            basis_zh = _COST_BASIS_LABELS.get(basis, (basis, basis))[0]
            verdict = "达标" if report.get("meets_target") else "未达标"
            parts.append(f"按能力归因 {share:.1%}（基准：{basis_zh}，目标 ≥{target:.0%}，{verdict}）")
        if common_entries:
            parts.append(f"公共成本（合并/调度）{common_entries} 笔")
        if ratio is not None:
            parts.append(f"已用 {axis} 预算中 {ratio:.1%} 可按能力归因")
        return "；".join(parts) + "。"
    parts_en = [f"cost ledger has {entries} entries: tokens {tokens:.0f}, wall {wall_s:.2f}s, "
                f"CPU {cpu_s:.2f}s (unknown usage: {unknown} entries, excluded from sums)"]
    if share is None:
        parts_en.append("no attributable usage")
    else:
        basis_en = _COST_BASIS_LABELS.get(basis, (basis, basis))[1]
        verdict_en = "meets" if report.get("meets_target") else "below"
        parts_en.append(f"{share:.1%} attributable by capability on {basis_en} "
                        f"(target >={target:.0%}, {verdict_en} target)")
    if common_entries:
        parts_en.append(f"common cost (merge/scheduling): {common_entries} entries")
    if ratio is not None:
        parts_en.append(f"{ratio:.1%} of used {axis} budget is attributable")
    return "; ".join(parts_en) + "."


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


_SESSION_ERROR_TEXT: dict[str, tuple[str, str]] = {
    "not_found": ("资源不存在", "Resource not found"),
    "invalid_json": ("请求体不是有效 JSON。", "Request body is not valid JSON."),
    "schema_validation_failed": ("请求不符合调查会话契约。", "The request does not satisfy the investigation-session contract."),
    "question_graph_invalid": ("初始子问题图为空、悬空、成环或非法。", "The initial question graph is empty, dangling, cyclic or invalid."),
    "idempotency_key_required": ("写请求必须带至少 8 个字符的 Idempotency-Key。", "Writes require an Idempotency-Key of at least 8 characters."),
    "idempotency_conflict": ("同一 Idempotency-Key 不能用于不同请求。", "The same Idempotency-Key cannot be reused for a different request."),
    "revision_conflict": ("资源修订已变化，请基于最新修订重试。", "The resource revision changed; retry against the latest revision."),
    "correction_evidence_required": ("人工改判必须引用实际依据证据。", "A human correction must cite its basis evidence."),
    "confirmation_required": ("该工具调用尚未获得用户批准。", "This tool invocation has not been approved by the user."),
    "cost_approval_required": ("支出缺少有效批准；未知价格、币种或余额不得按零放行。", "Spend lacks valid approval; unknown price, currency or balance is never treated as zero."),
    "budget_exceeded": ("预算已触顶；未执行新的非必要支出。", "The budget is exhausted; no new non-essential spend was executed."),
    "trace_upstream_unavailable": ("041 Trace 上游不可用；未创建备用账本。", "The 041 trace upstream is unavailable; no fallback ledger was created."),
    "provider_unavailable": ("执行 Provider 不可用；未启动另一套执行器。", "The execution provider is unavailable; no alternate executor was started."),
    "provider_timeout": ("Provider 调用超时；已保留已知成本与失败状态。", "The provider timed out; known costs and failure state were preserved."),
    "trace_projection_insufficient": ("轨迹缺少生成该只读投影所需的事实，未补造缺失字段。", "The trace lacks facts required for this read projection; missing fields were not invented."),
    "superseded": ("当前动作已被新修订取代。", "This action was superseded by a newer revision."),
    "session_cancelled": ("会话已取消，不能发起新执行。", "The session is cancelled and cannot start new execution."),
    "internal_error": ("调查会话请求失败；未返回内部错误详情。", "The investigation-session request failed; internal error details are not exposed."),
}


def _session_now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _json_value(value: Any) -> Any:
    """Convert Pydantic/datetime values before they enter a 041 canonical command."""

    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    return copy.deepcopy(value)


def _session_digest(*parts: str) -> str:
    return hashlib.sha256("\0".join(str(part) for part in parts).encode("utf-8")).hexdigest()[:24]


def _session_localized(value: Any, *, reason_shape: bool = False) -> dict[str, Any]:
    """Validate public bilingual text without reflecting arbitrary nested values."""

    if isinstance(value, Mapping) and "text" in value:
        value = value.get("text")
    if not isinstance(value, Mapping) or any(
        not isinstance(value.get(name), str) or not value[name].strip() for name in ("zh", "en")
    ):
        raise SessionError("schema_validation_failed")
    text = {"zh": value["zh"].strip(), "en": value["en"].strip()}
    if reason_shape:
        code = "user_confirmation"
        return {"code": code, "text": text, "evidence_refs": []}
    return text


class _InvestigationSessionAPI:
    """043 HTTP adapter; no planner, executor, event table or alternate ledger."""

    def __init__(
        self,
        app,
        *,
        settings,
        db,
        principal_of: Callable,
        lang_response: Callable,
        lang_of: Callable,
        audit: Callable | None,
        session_factory: Callable | None,
        session_tools,
        session_turn_runner: Callable | None,
        initial_assessor: Callable | None,
        evidence_graph_loader: Callable | None,
        long_video_catalog_factory: Callable | None = None,
    ) -> None:
        self.app = app
        self.settings = settings
        self.db = db
        self.principal_of = principal_of
        self.lang_response = lang_response
        self.lang_of = lang_of
        self.audit = audit
        self.session_factory = session_factory or getattr(
            getattr(app, "state", None), "investigation_session_factory", None,
        )
        self.session_tools = tuple(session_tools or getattr(
            getattr(app, "state", None), "investigation_session_tools", (),
        ))
        self.turn_runner = session_turn_runner or getattr(
            getattr(app, "state", None), "investigation_session_turn_runner", None,
        )
        self.initial_assessor = initial_assessor or getattr(
            getattr(app, "state", None), "investigation_session_initial_assessor", None,
        )
        self.graph_loader = evidence_graph_loader
        self.long_video_catalog_factory = long_video_catalog_factory or getattr(
            getattr(app, "state", None), "long_video_catalog_factory", None,
        )
        self._services: dict[tuple[str, str], session_service.InvestigationSession] = {}

    def _service(self, principal) -> session_service.InvestigationSession:
        key = (principal.tenant_id, principal.user_id)
        if key not in self._services:
            if self.session_factory is not None:
                service = self.session_factory(
                    db=self.db,
                    settings=self.settings,
                    tenant_id=principal.tenant_id,
                    user_id=principal.user_id,
                )
            else:
                service = session_service.InvestigationSession(
                    self.db,
                    tenant_id=principal.tenant_id,
                    user_id=principal.user_id,
                    tools=self.session_tools,
                    turn_runner=self.turn_runner,
                    evidence_graph_loader=self.graph_loader,
                    config_hash="api.investigation-session@1",
                )
            self._services[key] = service
        return self._services[key]

    def _store(self, principal) -> InvestigationSessionStore:
        return self._service(principal).store

    def _graphs(self, principal) -> evidence_store.EvidenceGraphStore:
        return evidence_store.EvidenceGraphStore(
            self.db, tenant_id=principal.tenant_id, user_id=principal.user_id,
        )

    def _validate_sources(self, principal, source_refs) -> None:
        """Resolve every declared source inside the authenticated owner scope."""

        for reference in source_refs:
            if not isinstance(reference, Mapping):
                continue
            source_id = str(reference.get("source_id") or "")
            video = repo.get_video(self.db, principal.tenant_id, source_id, principal.user_id)
            if video is None:
                raise SessionNotFound()
            declared_kind = str(reference.get("media_kind") or "video")
            actual_kind = str(video.get("media_kind") or "video")
            if declared_kind != actual_kind:
                raise SessionError("schema_validation_failed")
            actual_hash = str(video.get("sha256") or "")
            declared_hash = str(reference.get("content_hash") or "")
            if actual_hash and declared_hash not in {actual_hash, f"sha256:{actual_hash}"}:
                raise SessionError("schema_validation_failed")

    def _validate_turn_sources(self, principal, investigation_id: str, contract) -> None:
        session = self._service(principal).get(investigation_id).session
        known = {item["source_id"]: item for item in session["source_refs"]}
        source_ids = ((contract or {}).get("scope") or {}).get("source_ids") or []
        if not source_ids or any(source_id not in known for source_id in source_ids):
            raise SessionNotFound()
        self._validate_sources(
            principal,
            [known[source_id] for source_id in source_ids],
        )

    @staticmethod
    def _details(
        *,
        field_errors: list[dict[str, str]] | None = None,
        expected: int | None = None,
        actual: int | None = None,
    ) -> dict[str, Any]:
        return {
            "field_errors": field_errors or [],
            "question_ids": [],
            "capability_gaps": [],
            "alternatives": [],
            "expected_revision": expected,
            "actual_revision": actual,
        }

    def _error_response(self, request: Request, exc: Exception) -> JSONResponse:
        code = "internal_error"
        status = 500
        message = _SESSION_ERROR_TEXT[code]
        details = self._details()
        if isinstance(exc, SessionStoreError):
            code = exc.code
            status = exc.status_code
            message = tuple(exc.message.get(name, "") for name in ("zh", "en"))
            details = self._details(expected=exc.expected_revision, actual=exc.actual_revision)
        elif isinstance(exc, SessionError):
            code = exc.code
            status = int(exc.status or 422)
            message = _SESSION_ERROR_TEXT.get(code, (
                "调查会话请求被拒绝。",
                "The investigation-session request was rejected.",
            ))
            safe = exc.details
            details = self._details(
                field_errors=[
                    {"path": str(item.get("path", "")), "code": str(item.get("code", "invalid"))}
                    for item in safe.get("field_errors", []) if isinstance(item, Mapping)
                ],
                expected=safe.get("expected_revision"),
                actual=safe.get("actual_revision"),
            )
        elif isinstance(exc, InvocationError):
            code = exc.code
            message = tuple(exc.message.get(name, "") for name in ("zh", "en"))
            if code in {"invocation_not_found", "capability_not_found"}:
                code, status, message = "not_found", 404, _SESSION_ERROR_TEXT["not_found"]
            elif code == "revision_conflict":
                status = 409
            elif code in {"budget_limit_exceeded", "budget_exhausted", "budget_exceeded"}:
                code, status, message = "budget_exceeded", 429, _SESSION_ERROR_TEXT["budget_exceeded"]
            elif code in {
                "unapproved_nonessential_spend", "spend_confirmation_required",
                "spend_threshold_exceeded", "approval_required", "approval_mismatch",
                "approval_config_mismatch", "expansion_approval_required",
            }:
                code, status, message = "cost_approval_required", 422, _SESSION_ERROR_TEXT["cost_approval_required"]
            elif code == "provider_unavailable":
                status = 503
            elif code == "provider_timeout":
                status = 504
            else:
                status = 422
        elif isinstance(exc, evidence_store.EvidenceStoreError):
            code = exc.code
            status = exc.status_code
            message = tuple(exc.message.get(name, "") for name in ("zh", "en"))
        elif isinstance(exc, run_events.TraceEventError):
            code = exc.code
            status = 404 if code == "trace_not_found" else 409 if code == "idempotency_conflict" else 422
            message = tuple(exc.message.get(name, "") for name in ("zh", "en"))
            if code == "trace_not_found":
                code, message = "not_found", _SESSION_ERROR_TEXT["not_found"]
        elif isinstance(exc, BudgetError):
            code = exc.code
            if code in {"budget_limit_exceeded", "budget_exhausted", "budget_exceeded"}:
                code, status = "budget_exceeded", 429
            elif code == "budget_closed":
                status = 409
            else:
                status = 422
            message = _SESSION_ERROR_TEXT.get(code, _SESSION_ERROR_TEXT["cost_approval_required"])
        elif isinstance(exc, evidence_domain.EvidenceError):
            code, status = "schema_validation_failed", 422
            message = _SESSION_ERROR_TEXT[code]
        elif isinstance(exc, LongVideoError):
            if exc.code == "build_not_found":
                code, status, message = "not_found", 404, _SESSION_ERROR_TEXT["not_found"]
            elif exc.code == "revision_conflict":
                code, status, message = "revision_conflict", 409, _SESSION_ERROR_TEXT["revision_conflict"]
            elif exc.code == "build_superseded":
                code, status, message = "superseded", 409, _SESSION_ERROR_TEXT["superseded"]
            elif exc.code in {"build_idempotency_conflict", "idempotency_conflict"}:
                code, status, message = "idempotency_conflict", 409, _SESSION_ERROR_TEXT["idempotency_conflict"]
            else:
                code, status, message = "schema_validation_failed", 422, _SESSION_ERROR_TEXT["schema_validation_failed"]
        elif isinstance(exc, (ValidationError, TypeError, ValueError)):
            code, status = "schema_validation_failed", 422
            message = _SESSION_ERROR_TEXT[code]
        if code in {"not_found", "invocation_not_found"}:
            code, status, message = "not_found", 404, _SESSION_ERROR_TEXT["not_found"]
            details = self._details()
        if code == "revision_conflict" and not message[0]:
            message = _SESSION_ERROR_TEXT[code]
        request_id = str(getattr(request.state, "request_id", "") or "")
        payload = {
            "error": {
                "code": code,
                "message": {"zh": message[0] or _SESSION_ERROR_TEXT["internal_error"][0],
                            "en": message[1] or _SESSION_ERROR_TEXT["internal_error"][1]},
                "request_id": request_id,
                "retryable": status in {503, 504},
                "details": details,
                "trace_ref": None,
            },
        }
        return JSONResponse(
            payload,
            status_code=status,
            headers={"X-Request-Id": request_id, "Content-Language": self._lang(request, None)},
        )

    def _lang(self, request: Request, principal) -> str:
        try:
            return self.lang_of(request, principal)
        except Exception:  # 错误路径不能因语言协商再次泄露内部异常
            return "en" if str(request.headers.get("Accept-Language", "")).lower().startswith("en") else "zh"

    async def _perform(
        self,
        request: Request,
        principal,
        operation: Callable[[], Any],
        *,
        status: int = 200,
        strict: bool = False,
        headers: dict[str, str] | None = None,
        audit_action: str = "",
        audit_target: str = "",
        audit_detail: str = "",
    ) -> Any:
        lang = self._lang(request, principal)
        try:
            result = operation()
            if inspect.isawaitable(result):
                result = await result
        except Exception as exc:  # 公共错误白名单；绝不回显异常原文/secret
            return self._error_response(request, exc)
        if audit_action and self.audit is not None:
            self.audit(
                request, audit_action, p=principal, target=audit_target,
                detail=audit_detail,
            )
        if strict:
            merged_headers = {"Content-Language": lang, **(headers or {})}
            return JSONResponse(result, status_code=status, headers=merged_headers)
        return self.lang_response(request, result, principal, status=status, headers=headers or {})

    async def _body(self, request: Request) -> dict[str, Any]:
        content_type = str(request.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if content_type != "application/json" and not content_type.endswith("+json"):
            raise SessionError("invalid_json", status=400)
        try:
            value = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
            raise SessionError("invalid_json", status=400) from None
        if not isinstance(value, dict):
            raise SessionError("schema_validation_failed")
        return value

    @staticmethod
    def _key(request: Request) -> str:
        value = str(request.headers.get("Idempotency-Key") or "").strip()
        if len(value) < 8 or len(value) > 128:
            raise SessionError("idempotency_key_required")
        return value

    @staticmethod
    def _etag_revision(raw: str) -> int:
        value = raw.strip()
        if value.startswith("W/"):
            value = value[2:].strip()
        value = value.strip('"')
        try:
            revision = int(value)
        except (TypeError, ValueError):
            raise SessionError("schema_validation_failed", details={
                "field_errors": [{"path": "If-Match", "code": "revision"}],
            }) from None
        if revision < 1:
            raise SessionError("schema_validation_failed", details={
                "field_errors": [{"path": "If-Match", "code": "revision"}],
            })
        return revision

    def _revision(
        self,
        request: Request,
        body: Mapping[str, Any],
        *,
        field: str = "expected_working_set_revision",
        require_body: bool = False,
    ) -> int:
        raw = request.headers.get("If-Match")
        if not raw:
            raise SessionError("schema_validation_failed", details={
                "field_errors": [{"path": "If-Match", "code": "required"}],
            })
        header_revision = self._etag_revision(raw)
        supplied = body.get(field)
        if supplied is None:
            if require_body:
                raise SessionError("schema_validation_failed", details={
                    "field_errors": [{"path": field, "code": "required"}],
                })
            return header_revision
        if isinstance(supplied, bool) or not isinstance(supplied, int) or supplied < 1:
            raise SessionError("schema_validation_failed", details={
                "field_errors": [{"path": field, "code": "revision"}],
            })
        if supplied != header_revision:
            raise RevisionConflict(expected_revision=supplied, actual_revision=header_revision)
        return header_revision

    @staticmethod
    def _cutoff(request: Request) -> datetime | None:
        raw = request.query_params.get("as_of")
        if not raw:
            return None
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            raise SessionError("schema_validation_failed") from None
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise SessionError("schema_validation_failed")
        return parsed.astimezone(UTC)

    @staticmethod
    def _assert_revision(current, expected: int) -> None:
        if current.revision != expected:
            raise RevisionConflict(expected_revision=expected, actual_revision=current.revision)

    @staticmethod
    def _request_hash(key: str, operation: str, investigation_id: str, body: Mapping[str, Any]) -> str:
        return run_events.canonical_hash({
            "idempotency_key": key,
            "operation": operation,
            "investigation_id": investigation_id,
            "body": body,
        })

    def _replay(
        self,
        service: session_service.InvestigationSession,
        investigation_id: str,
        key: str,
        operation: str,
        request_hash: str,
    ) -> dict[str, Any] | None:
        trace_id = service._trace_id(investigation_id)  # noqa: SLF001 - 复用 T020 幂等事实
        command = service._command(trace_id, key, kinds=("runtime_update",))  # noqa: SLF001
        if command is None or command[1].get("api_operation") != operation:
            return None
        service._check_command(command, request_hash)  # noqa: SLF001
        return copy.deepcopy(command[1].get("response") or {})

    def _commit(
        self,
        service: session_service.InvestigationSession,
        investigation_id: str,
        *,
        key: str,
        operation: str,
        request_hash: str,
        current,
        updates: Mapping[str, Any],
        response: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Append a T020 runtime command then CAS the corresponding snapshot."""

        trace_id = service._trace_id(investigation_id)  # noqa: SLF001
        commands = service._commands(trace_id)  # noqa: SLF001
        if not commands:
            raise SessionError("session_state_invalid", status=409)
        token = _session_digest(service.tenant_id, service.user_id, investigation_id, operation, key)
        event = service._append_service_command(  # noqa: SLF001
            trace_id=trace_id,
            run_id=f"run_{token}",
            turn_id=f"turn_{token}",
            working_set_revision=current.revision + 1,
            key=key,
            kind="runtime_update",
            data={
                "request_hash": request_hash,
                "api_operation": operation,
                "updates": _json_value(updates),
                "response": _json_value(response),
            },
            cause=commands[-1][0],
            contract=service._current_contract(investigation_id),  # noqa: SLF001
        )
        candidate = service._next_snapshot(current, event, **dict(updates))  # noqa: SLF001
        service._append_snapshot(current, candidate)  # noqa: SLF001
        return copy.deepcopy(dict(response))

    async def _create(self, request: Request):
        principal = self.principal_of(request)

        async def operation() -> dict[str, Any]:
            key = self._key(request)
            body = await self._body(request)
            service = self._service(principal)
            supplied_id = str(body.get("investigation_id") or "").strip()
            investigation_id = supplied_id or f"inv_{_session_digest(principal.tenant_id, principal.user_id, 'create', key)}"
            existing = service.store.find_session(investigation_id)
            previous_contract = None
            previous_graph = None
            if existing is not None:
                previous = service._command(  # noqa: SLF001
                    existing["trace_ref"]["trace_id"], key, kinds=("create",),
                )
                if previous is not None:
                    previous_contract = previous[1].get("task_contract")
                    previous_graph = previous[1].get("question_graph")
            raw_contract = body.get("task_contract")
            if raw_contract is None:
                required = (
                    "goal", "source_refs", "scope", "preferences", "evidence_policy",
                    "delivery_requirements", "budget_limits",
                )
                if any(name not in body for name in required):
                    raise SessionError("schema_validation_failed", details={
                        "field_errors": [
                            {"path": name, "code": "required"} for name in required if name not in body
                        ],
                    })
                created_at = str((previous_contract or {}).get("created_at") or _session_now())
                as_of = str((previous_contract or {}).get("as_of") or created_at)
                raw_contract = {
                    "task_contract_id": f"tsc_{_session_digest(principal.tenant_id, principal.user_id, investigation_id, 'contract')}",
                    "investigation_id": investigation_id,
                    "tenant_id": principal.tenant_id,
                    "user_id": principal.user_id,
                    "revision": 1,
                    "supersedes": [],
                    "as_of": as_of,
                    "goal": body["goal"],
                    "scope": body["scope"],
                    "hard_constraints": body.get("hard_constraints", []),
                    "preferences": body["preferences"],
                    "evidence_policy": body["evidence_policy"],
                    "delivery_requirements": body["delivery_requirements"],
                    "budget_limits": body["budget_limits"],
                    "status": "active",
                    "created_by": "user",
                    "created_at": created_at,
                }
            else:
                raw_contract = copy.deepcopy(raw_contract)
                raw_contract.setdefault("investigation_id", investigation_id)
                raw_contract.setdefault("tenant_id", principal.tenant_id)
                raw_contract.setdefault("user_id", principal.user_id)
            if raw_contract.get("investigation_id") != investigation_id:
                raise SessionError("schema_validation_failed")
            graph = body.get("question_graph") or previous_graph
            initial = body.get("initial_assess") or {}
            graph = graph or initial.get("question_graph")
            if graph is None and self.initial_assessor is not None:
                graph = self.initial_assessor(
                    task_contract=raw_contract,
                    request_body=copy.deepcopy(body),
                    tenant_id=principal.tenant_id,
                    user_id=principal.user_id,
                )
                if inspect.isawaitable(graph):
                    graph = await graph
            if graph is None:
                raise SessionError("question_graph_invalid")
            allowed = {
                "conversation_id", "parent_investigation_id", "fingerprints", "entity_graph",
                "hypothesis_set", "delivery_state", "coverage_cube", "prompt_version",
            }
            extras = {name: copy.deepcopy(body[name]) for name in allowed if name in body}
            if existing is None:
                self._validate_sources(principal, body.get("source_refs") or [])
            result = service.create(
                investigation_id=investigation_id,
                task_contract=raw_contract,
                question_graph=graph,
                source_refs=body.get("source_refs") or [],
                idempotency_key=key,
                **extras,
            )
            return result.session

        return await self._perform(
            request, principal, operation, status=201, strict=True,
            audit_action="investigation_session_create", audit_target="session",
        )

    async def _list(self, request: Request):
        principal = self.principal_of(request)

        def operation() -> dict[str, Any]:
            service = self._service(principal)
            try:
                limit = int(request.query_params.get("limit") or 50)
                offset = int(request.query_params.get("cursor") or 0)
            except ValueError:
                raise SessionError("schema_validation_failed") from None
            if not 1 <= limit <= 200 or offset < 0:
                raise SessionError("schema_validation_failed")
            conversation = request.query_params.get("conversation_id")
            status = request.query_params.get("status")
            rows = [
                row for row in service.store.list_sessions(limit=200)
                if (conversation is None or row.get("conversation_id") == conversation)
                and (status is None or row.get("status") == status)
                and int(row.get("working_set_revision") or 0) > 0
            ]
            page = rows[offset:offset + limit]
            items = [service.get(row["investigation_id"]).session for row in page]
            next_offset = offset + len(page)
            return {
                "items": items,
                "count": len(items),
                "next_cursor": str(next_offset) if next_offset < len(rows) else None,
            }

        return await self._perform(request, principal, operation)

    async def _get(self, investigation_id: str, request: Request):
        principal = self.principal_of(request)

        def operation() -> dict[str, Any]:
            return self._service(principal).get(investigation_id).session

        head = self._store(principal).find_session(investigation_id)
        result_revision = int(head["working_set_revision"]) if head is not None else None
        return await self._perform(
            request, principal, operation, strict=True,
            headers={"ETag": f'"{result_revision}"'} if result_revision is not None else None,
        )

    async def _working_set(self, investigation_id: str, request: Request):
        principal = self.principal_of(request)

        def operation() -> dict[str, Any]:
            store = self._store(principal)
            store.get_session(investigation_id)
            cutoff = self._cutoff(request)
            raw_revision = request.query_params.get("revision")
            try:
                revision = int(raw_revision) if raw_revision is not None else None
            except ValueError:
                raise SessionError("schema_validation_failed") from None
            if revision is not None and revision < 1:
                raise SessionError("schema_validation_failed")
            if cutoff is None and revision is not None:
                snapshot = store.get_working_set(investigation_id, revision=revision)
            else:
                snapshots = store.list_working_sets(investigation_id)
                visible = [
                    item for item in snapshots
                    if (revision is None or item.revision == revision)
                    and (cutoff is None or item.as_of <= cutoff)
                ]
                if not visible:
                    raise SessionNotFound()
                snapshot = visible[-1]
            if snapshot is None:
                raise SessionNotFound()
            return snapshot.model_dump(mode="json")

        return await self._perform(request, principal, operation, strict=True)

    @staticmethod
    def _turn_projection(result: session_service.SessionResult) -> dict[str, Any]:
        session = result.session
        return {
            "investigation_id": result.investigation_id,
            "run_id": result.run_id,
            "turn_id": result.turn_id,
            "status": session["status"],
            "working_set_revision": result.working_set_revision,
            "trace_ref": result.trace_ref,
            "preprocessing": {
                "status": "not_required",
                "stage": "session_service",
                "reason": {
                    "zh": "本轮由 T020 同步门面受理；未另行伪造 BUILD 预处理状态。",
                    "en": "T020 accepted this synchronous turn; no separate BUILD preprocessing state was fabricated.",
                },
                "coverage_observation_ids": [],
            },
            "stop_decision": result.stop_decision.model_dump(mode="json") if result.stop_decision else None,
            "recovery_status": result.recovery_status,
        }

    async def _turn(self, investigation_id: str, request: Request):
        principal = self.principal_of(request)

        async def operation() -> dict[str, Any]:
            key = self._key(request)
            body = await self._body(request)
            expected = self._revision(request, body, require_body=True)
            if "task_contract" not in body:
                raise SessionError("schema_validation_failed", details={
                    "field_errors": [{"path": "task_contract", "code": "required"}],
                })
            service = self._service(principal)
            kwargs = {
                name: body[name] for name in ("question_graph", "delivery_state") if name in body
            }
            self._validate_turn_sources(principal, investigation_id, body["task_contract"])
            result = await run_in_threadpool(
                service.turn,
                investigation_id,
                task_contract=body["task_contract"],
                expected_working_set_revision=expected,
                idempotency_key=key,
                **kwargs,
            )
            return self._turn_projection(result)

        return await self._perform(
            request, principal, operation, status=202,
            audit_action="investigation_session_turn", audit_target=investigation_id,
        )

    def _invocation_parts(
        self,
        service: session_service.InvestigationSession,
        investigation_id: str,
        call_id: str,
        request: Request,
    ) -> tuple[list[dict[str, Any]], dict[str, Any], str]:
        trace_id = service._trace_id(investigation_id)  # noqa: SLF001
        events = service._events(trace_id)  # noqa: SLF001
        planned = next(
            (
                event for event in events
                if event.get("event_type") == "planned" and event.get("invocation_id") == call_id
            ),
            None,
        )
        if planned is None:
            raise InvocationError("invocation_not_found")
        coverage = (planned["payload"].get("coverage_intent") or [{}])[0]
        gap_kind = str(
            request.query_params.get("gap_kind")
            or coverage.get("gap_kind")
            or planned["payload"].get("gap_kind")
            or ""
        )
        allowed = {
            "time", "space", "entity", "modality", "measurement",
            "alternative_hypothesis", "verification", "delivery",
        }
        if not gap_kind:
            # T017 的 041 planned payload 早期未单存 gap_kind；只由同一条
            # coverage intent 做保守的兼容投影，不读取问题文本或另选工具路径。
            if coverage.get("measurement_required") or coverage.get("partition") == "measured":
                gap_kind = "measurement"
            elif (coverage.get("roi") or {}).get("kind") in {"bounding_box", "polygon"}:
                gap_kind = "space"
            elif coverage.get("modality") not in {None, "visual"}:
                gap_kind = "modality"
            else:
                gap_kind = "time"
        if gap_kind not in allowed:
            raise SessionError("trace_projection_insufficient")
        return events, planned, gap_kind

    def _wrapper(
        self,
        service: session_service.InvestigationSession,
        investigation_id: str,
        planned: Mapping[str, Any],
    ):
        current = service.store.current_working_set(investigation_id)
        if current is None:
            raise SessionError("session_state_invalid", status=409)
        ledger = service._restore_ledger(current.budget_ledger)  # noqa: SLF001
        return service._wrapper(  # noqa: SLF001
            investigation_id=investigation_id,
            trace_id=str(planned["trace_id"]),
            run_id=str(planned["run_id"]),
            turn_id=str(planned["turn_id"]),
            ledger=ledger,
        )

    async def _invocation(self, investigation_id: str, call_id: str, request: Request):
        principal = self.principal_of(request)

        def operation() -> dict[str, Any]:
            service = self._service(principal)
            _events, planned, gap_kind = self._invocation_parts(
                service, investigation_id, call_id, request,
            )
            wrapper = self._wrapper(service, investigation_id, planned)
            return wrapper.get(call_id, gap_kind=gap_kind)

        return await self._perform(request, principal, operation, strict=True)

    async def _confirm(self, investigation_id: str, request: Request):
        principal = self.principal_of(request)

        async def operation() -> dict[str, Any]:
            key = self._key(request)
            body = await self._body(request)
            expected = self._revision(request, body, require_body=True)
            service = self._service(principal)
            request_hash = self._request_hash(key, "confirmation", investigation_id, body)
            replay = self._replay(service, investigation_id, key, "confirmation", request_hash)
            if replay is not None:
                return replay
            kind = body.get("subject_kind")
            subject_id = str(body.get("subject_id") or "")
            decision = body.get("decision")
            if kind not in {"tool_invocation", "budget_expansion"} \
                    or not subject_id or decision not in {"approved", "rejected"}:
                raise SessionError("schema_validation_failed")
            reason = _session_localized(body.get("reason"))
            current = service.store.current_working_set(investigation_id)
            if current is None:
                raise SessionError("session_state_invalid", status=409)
            self._assert_revision(current, expected)
            if kind == "budget_expansion":
                return self._expand_budget(
                    service,
                    investigation_id,
                    key=key,
                    request_hash=request_hash,
                    current=current,
                    subject_id=subject_id,
                    decision=decision,
                    reason=reason,
                    body=body,
                    principal=principal,
                )
            _events, planned, gap_kind = self._invocation_parts(
                service, investigation_id, subject_id, request,
            )
            wrapper = self._wrapper(service, investigation_id, planned)
            # Cache T017 projection context before confirm/reject, which intentionally
            # call _context without presentation-only gap metadata.
            wrapper.get(subject_id, gap_kind=gap_kind)
            if decision == "approved":
                approval = {
                    "ref": f"confirmation_{_session_digest(principal.tenant_id, principal.user_id, investigation_id, key)}",
                    "kind": "user",
                    "config_hash": service.config_hash,
                    "approved_by": principal.user_id,
                    "approved_at": _session_now(),
                }
                invocation = wrapper.confirm(
                    subject_id,
                    approval=approval,
                    expected_working_set_revision=expected,
                )
            else:
                invocation = wrapper.reject(
                    subject_id,
                    reason=_session_localized(reason, reason_shape=True),
                )
            return self._commit(
                service,
                investigation_id,
                key=key,
                operation="confirmation",
                request_hash=request_hash,
                current=current,
                updates={},
                response=invocation,
            )

        return await self._perform(
            request, principal, operation, strict=True,
            audit_action="investigation_session_confirmation", audit_target=investigation_id,
        )

    def _expand_budget(
        self,
        service: session_service.InvestigationSession,
        investigation_id: str,
        *,
        key: str,
        request_hash: str,
        current,
        subject_id: str,
        decision: str,
        reason: dict[str, str],
        body: Mapping[str, Any],
        principal,
    ) -> dict[str, Any]:
        if not re.fullmatch(r"exp_[A-Za-z0-9_-]+", subject_id):
            raise SessionError("schema_validation_failed")
        ledger = service._restore_ledger(current.budget_ledger)  # noqa: SLF001
        if ledger.balance_state == "unknown":
            raise SessionError("cost_approval_required", details={
                "field_errors": [{"path": "budget_ledger.balance_state", "code": "unknown"}],
            })
        if decision == "approved":
            expansion = body.get("expansion") if isinstance(body.get("expansion"), Mapping) else body
            delta = expansion.get("delta") or body.get("delta")
            if not isinstance(delta, Mapping):
                raise SessionError("schema_validation_failed", details={
                    "field_errors": [{"path": "delta", "code": "required"}],
                })
            ledger.expand(
                delta=delta,
                reason=reason,
                approval={
                    "ref": subject_id,
                    "kind": "user",
                    "config_hash": service.config_hash,
                    "approved_by": principal.user_id,
                    "approved_at": _session_now(),
                },
                config_hash=service.config_hash,
            )
            # The client expansion id is the idempotency subject, not a second
            # server-generated approval.  Keep it stable across exact replays.
            ledger._expansions[-1]["expansion_id"] = subject_id  # noqa: SLF001
            updates = {"budget_ledger": ledger.snapshot()}
        else:
            updates = {}
        snapshot = ledger.snapshot()
        return self._commit(
            service,
            investigation_id,
            key=key,
            operation="confirmation",
            request_hash=request_hash,
            current=current,
            updates=updates,
            response=snapshot,
        )

    async def _cancel(self, investigation_id: str, request: Request):
        principal = self.principal_of(request)

        async def operation() -> dict[str, Any]:
            key = self._key(request)
            body = await self._body(request)
            expected = self._revision(request, body)
            result = self._service(principal).cancel(
                investigation_id,
                expected_working_set_revision=expected,
                idempotency_key=key,
            )
            projected = self._turn_projection(result)
            projected["status"] = "cancelling"
            projected["session_status"] = result.session["status"]
            return projected

        return await self._perform(
            request, principal, operation, status=202,
            audit_action="investigation_session_cancel", audit_target=investigation_id,
        )

    async def _resume(self, investigation_id: str, request: Request):
        principal = self.principal_of(request)

        async def operation() -> dict[str, Any]:
            key = self._key(request)
            body = await self._body(request)
            expected = self._revision(request, body)
            result = self._service(principal).resume(
                investigation_id,
                expected_working_set_revision=expected,
                idempotency_key=key,
            )
            projected = self._turn_projection(result)
            projected["status"] = "queued"
            projected["replayed_events"] = result.replayed_events
            projected["side_effect_replays"] = result.side_effect_replays
            return projected

        return await self._perform(
            request, principal, operation, status=202,
            audit_action="investigation_session_resume", audit_target=investigation_id,
        )

    async def _evidence_graph(self, investigation_id: str, request: Request):
        principal = self.principal_of(request)

        def operation() -> dict[str, Any]:
            service = self._service(principal)
            session = service.get(investigation_id)
            cutoff = self._cutoff(request)
            graph = self._graphs(principal).find_graph(investigation_id, as_of=cutoff)
            if graph is None:
                current = service.store.current_working_set(investigation_id)
                assert current is not None
                candidate = service.evidence_graph_loader(current.evidence_graph_ref)
                if candidate is not None and (
                    candidate.investigation_id != investigation_id
                    or candidate.tenant_id != principal.tenant_id
                    or candidate.user_id != principal.user_id
                ):
                    raise SessionError("trace_projection_insufficient")
                graph = candidate
            if graph is None:
                current = service.store.current_working_set(investigation_id)
                assert current is not None
                graph = evidence_domain.EvidenceGraph(
                    evidence_graph_id=current.evidence_graph_ref.graph_id,
                    investigation_id=investigation_id,
                    tenant_id=principal.tenant_id,
                    user_id=principal.user_id,
                    revision=current.evidence_graph_ref.revision,
                    as_of=cutoff or current.as_of,
                    status="building",
                    policy_version=session.session["task_contract"]["evidence_policy"]["version"],
                )
            return graph.model_dump(mode="json")

        return await self._perform(request, principal, operation, strict=True)

    async def _claim_revision(self, investigation_id: str, request: Request):
        principal = self.principal_of(request)

        async def operation() -> dict[str, Any]:
            key = self._key(request)
            body = await self._body(request)
            expected_working_set = self._revision(request, body)
            expected_claim = body.get("expected_claim_revision")
            if isinstance(expected_claim, bool) or not isinstance(expected_claim, int) or expected_claim < 1:
                raise SessionError("schema_validation_failed", details={
                    "field_errors": [{"path": "expected_claim_revision", "code": "required"}],
                })
            service = self._service(principal)
            request_hash = self._request_hash(key, "claim_revision", investigation_id, body)
            replay = self._replay(service, investigation_id, key, "claim_revision", request_hash)
            if replay is not None:
                return replay
            current = service.store.current_working_set(investigation_id)
            if current is None:
                raise SessionError("session_state_invalid", status=409)
            self._assert_revision(current, expected_working_set)
            graph_store = self._graphs(principal)
            graph = graph_store.load_graph(investigation_id)
            basis = body.get("basis_evidence_ids")
            if not isinstance(basis, list) or not basis or any(
                not isinstance(item, str) or not item for item in basis
            ):
                raise SessionError("correction_evidence_required")
            claim_key = str(body.get("claim_key") or "")
            candidates = [item for item in graph.claims if item.claim_key == claim_key]
            if not candidates:
                raise evidence_store.EvidenceNotFound()
            head = max(candidates, key=lambda item: item.revision)
            if head.revision != expected_claim:
                raise RevisionConflict(expected_revision=expected_claim, actual_revision=head.revision)
            reason = _session_localized(body.get("reason"))
            status = body.get("status")
            lifecycle = body.get("lifecycle_state")
            if status not in {"confirmed", "suspected", "unreviewed"} \
                    or lifecycle not in {"active", "withdrawn"}:
                raise SessionError("schema_validation_failed")
            statement = _session_localized(body.get("statement"))
            supplied_reviewer = body.get("reviewer") if isinstance(body.get("reviewer"), Mapping) else {}
            reviewer = {
                "kind": "human",
                "reviewer_id": principal.user_id,
                "version": str(supplied_reviewer.get("version") or "1"),
                "context_hash": supplied_reviewer.get("context_hash"),
            }
            now_dt = max(datetime.now(UTC), head.as_of.astimezone(UTC) + timedelta(microseconds=1))
            now = now_dt.isoformat().replace("+00:00", "Z")
            token = _session_digest(principal.tenant_id, principal.user_id, investigation_id, "claim", key)
            claim_id = f"clm_{token}"
            verification_id = f"ver_{token}"
            payload = head.model_dump(mode="json")
            payload.update({
                "claim_id": claim_id,
                "revision": head.revision + 1,
                "supersedes": [head.claim_id],
                "as_of": now,
                "recorded_at": now,
                "statement": statement,
                "status": status,
                "lifecycle_state": lifecycle,
                "citation_ids": [],
                "verification_ids": [verification_id],
                "body_eligible": False,
                "correction": {
                    "from_claim_ids": [head.claim_id],
                    "to_claim_id": claim_id,
                    "reason": reason,
                    "basis_evidence_ids": basis,
                    "reviewer": reviewer,
                },
            })
            corrected = evidence_domain.Claim.model_validate(payload)
            layer = {
                "execution_status": "not_performed",
                "verdict": None,
                "method": "api.human_correction@1",
                "version": "1",
                "evidence_ids": basis,
                "reads": [],
                "limitations": [{
                    "zh": "API 记录了人工改判，但未代替复核员重新读取像素。",
                    "en": "The API recorded the human correction but did not re-read pixels on the reviewer's behalf.",
                }],
                "reviewer": reviewer,
                "checked_at": None,
                "independence": {
                    "status": "not_applicable",
                    "basis": "not_applicable",
                    "context_hash": None,
                },
            }
            verification = {
                "verification_id": verification_id,
                "claim_id": claim_id,
                "revision": corrected.revision,
                "as_of": now_dt.isoformat(),
                "formal": copy.deepcopy(layer),
                "content": copy.deepcopy(layer),
                "reasoning": copy.deepcopy(layer),
                "independent": copy.deepcopy(layer),
                "aspects": [{
                    "aspect": "occurrence",
                    "required_evidence_ids": basis,
                    "formal": copy.deepcopy(layer),
                    "content": copy.deepcopy(layer),
                    "reasoning": copy.deepcopy(layer),
                    "reopen_question_ids": (
                        head.question_ids if status == "unreviewed" or lifecycle == "withdrawn" else []
                    ),
                }],
            }
            graph_store.append_claim_revision(
                investigation_id,
                corrected,
                verifications=[verification],
                expected_revision=graph.revision,
            )
            updated_graph = graph_store.load_graph(investigation_id)
            updates: dict[str, Any] = {
                "evidence_graph_ref": EvidenceGraphRef(
                    graph_id=updated_graph.evidence_graph_id,
                    revision=updated_graph.revision,
                    head_claim_ids=tuple(updated_graph.head_claim_ids),
                ),
            }
            reopened = list(head.question_ids) if status == "unreviewed" or lifecycle == "withdrawn" else []
            question_graph = current.question_graph
            for question_id in reopened:
                node = next(item for item in question_graph.questions if item.question_id == question_id)
                if node.status in {"satisfied", "falsified", "undeterminable"}:
                    question_graph = question_graph.reopen(
                        question_id,
                        reason=Reason(
                            code="verification_unsupported",
                            text=reason,
                            evidence_ids=tuple(basis),
                        ),
                        evidence_ids=tuple(basis),
                        as_of=now_dt,
                    )
            if question_graph.revision != current.question_graph.revision:
                updates["question_graph"] = question_graph
            delivery = session_delivery.supersede_withdrawn_deliveries(
                current.delivery_state,
                withdrawn_ids=[head.claim_id],
                checked_at=now_dt,
            )
            if delivery.revision != current.delivery_state.revision:
                updates["delivery_state"] = delivery
            claim = graph_store.get_claim(investigation_id, claim_id).model_dump(mode="json")
            return self._commit(
                service,
                investigation_id,
                key=key,
                operation="claim_revision",
                request_hash=request_hash,
                current=current,
                updates=updates,
                response=claim,
            )

        return await self._perform(
            request, principal, operation, status=201, strict=True,
            audit_action="investigation_session_claim_revision", audit_target=investigation_id,
        )

    def _coverage_from_trace(
        self,
        service: session_service.InvestigationSession,
        investigation_id: str,
        current,
    ) -> list[dict[str, Any]]:
        events = service._events(current.trace_cursor.trace_id)  # noqa: SLF001
        projection = run_events.project_trace(events)
        event_by_id = {event["event_id"]: event for event in events}
        by_coverage = {
            item["coverage_id"]: view
            for view in projection["invocations"].values()
            for item in view.get("coverage_delta", [])
        }
        session = service.get(investigation_id).session
        source_ids = session["task_contract"]["scope"]["source_ids"]
        items: list[dict[str, Any]] = []
        for raw in projection["coverage_delta"]:
            view = by_coverage[raw["coverage_id"]]
            if len(source_ids) != 1 and not raw.get("source_id"):
                raise SessionError("trace_projection_insufficient")
            observed_id = (view.get("observed_event_ids") or [None])[-1]
            occurred_at = (
                event_by_id[observed_id]["occurred_at"] if observed_id in event_by_id
                else (view.get("finished") or view["planned"])["occurred_at"]
            )
            evidence_refs = raw.get("evidence_refs") or []
            payload = {
                "schema_version": "1.1.0",
                "coverage_id": raw["coverage_id"],
                "investigation_id": investigation_id,
                "tenant_id": service.tenant_id,
                "user_id": service.user_id,
                "working_set_revision": view["working_set_revision"],
                "question_id": raw["question_id"],
                "observation_ids": raw.get("observation_ids") or [
                    ref["id"] for ref in evidence_refs if ref.get("kind") == "observation"
                ],
                "tool_invocation_id": view["invocation_id"],
                "source_id": raw.get("source_id") or source_ids[0],
                "timebase_id": raw["window"]["timebase_id"],
                "window": raw["window"],
                "timestamps": raw["timestamps"],
                "max_gap_s": raw["max_gap_s"],
                "roi": raw["roi"],
                "modality": raw["modality"],
                "method": raw["method"],
                "partition": raw["partition"],
                "semantic_status": raw["semantic_status"],
                "semantic_failure_code": raw.get("semantic_failure_code") or (
                    "semantic_failed" if raw["partition"] == "failed" else None
                ),
                "measurement_validity": raw["measurement_validity"],
                "measurement_ids": raw.get("measurement_ids") or [],
                "control": raw.get("control") or {
                    "status": "unknown",
                    "control_id": None,
                    "evidence_ids": [],
                    "reason_code": "control_unavailable",
                },
                "record_status": raw.get("record_status") or "committed",
                "revision": raw.get("revision") or 1,
                "supersedes": raw.get("supersedes") or [],
                "as_of": raw.get("as_of") or occurred_at,
                "created_at": raw.get("created_at") or occurred_at,
                "derivation": raw.get("derivation") or "tool_result",
            }
            items.append(CoverageObservation.model_validate(payload).model_dump(mode="json"))
        return items

    async def _coverage(self, investigation_id: str, request: Request):
        principal = self.principal_of(request)

        def operation() -> dict[str, Any]:
            service = self._service(principal)
            current = service.store.current_working_set(investigation_id)
            if current is None:
                raise SessionError("session_state_invalid", status=409)
            raw_records = current.coverage_cube.get("records") or []
            items = (
                [
                    (item if isinstance(item, CoverageObservation) else CoverageObservation.model_validate(item))
                    .model_dump(mode="json")
                    for item in raw_records
                ]
                if raw_records else self._coverage_from_trace(service, investigation_id, current)
            )
            question_id = request.query_params.get("question_id")
            partition = request.query_params.get("partition")
            if partition is not None and partition not in {
                "inspected", "measured", "sampled", "indexed", "failed", "unknown",
            }:
                raise SessionError("schema_validation_failed")
            items = [
                item for item in items
                if (question_id is None or item["question_id"] == question_id)
                and (partition is None or item["partition"] == partition)
            ]
            cube = copy.deepcopy(current.coverage_cube)
            partitions = cube.get("partitions") or {}
            cube["partitions"] = {
                name: copy.deepcopy(partitions.get(name) or [])
                for name in ("inspected", "measured", "sampled", "indexed", "failed", "unknown")
            }
            return {"items": items, "coverage_cube": cube}

        return await self._perform(request, principal, operation)

    async def _budget(self, investigation_id: str, request: Request):
        principal = self.principal_of(request)

        def operation() -> dict[str, Any]:
            current = self._store(principal).current_working_set(investigation_id)
            if current is None:
                raise SessionError("session_state_invalid", status=409)
            return copy.deepcopy(current.budget_ledger)

        return await self._perform(request, principal, operation, strict=True)

    async def _deliveries(self, investigation_id: str, request: Request):
        principal = self.principal_of(request)

        def operation() -> dict[str, Any]:
            current = self._store(principal).current_working_set(investigation_id)
            if current is None:
                raise SessionError("session_state_invalid", status=409)
            state = current.delivery_state
            if not isinstance(state, DeliveryState):
                state = DeliveryState.model_validate(state)
            return state.model_dump(mode="json")

        return await self._perform(request, principal, operation, strict=True)

    # ---- 051 L2.1/T016 authorized inline-delivery artifact content ---------
    def _delivery_artifact_response(self, principal, investigation_id: str,
                                    delivery_id: str, artifact_id: str):
        """Re-validate a delivered inline artifact, then stream only its bytes.

        租户纪律：working set 与 storage_objects 都按 tenant+user 双收窄；跨用户/
        不存在/未交付/完整性失败同形 404（DeliveryValidator 裁决）。不返回本地路径。
        """
        from fastapi.responses import Response

        from ..agent.session.delivery import DeliveryIncompleteError, DeliveryValidator
        from .session_delivery import StorageObjectResolver
        from .storage import make_storage

        current = self._store(principal).current_working_set(investigation_id)
        if current is None:
            raise SessionNotFound()
        state = current.delivery_state
        if not isinstance(state, DeliveryState):
            state = DeliveryState.model_validate(state)
        validator = DeliveryValidator(
            root=self.settings.objects_dir,
            resolver=StorageObjectResolver(self.db),
        )
        # Real-file revalidation (owner scope + sha256 + size + type) before any byte
        # is served; stale/missing/denied share the existing 404/422 error shapes.
        validator.authorized_download_ref(
            state,
            delivery_id=delivery_id,
            artifact_id=artifact_id,
            tenant_id=principal.tenant_id,
            user_id=principal.user_id,
        )
        record = validator.resolver.resolve_artifact(
            tenant_id=principal.tenant_id,
            user_id=principal.user_id,
            artifact_id=artifact_id,
        )
        if record is None:
            raise SessionNotFound()
        if record.size_bytes > 16 * 1024 * 1024:
            raise DeliveryIncompleteError()
        storage = make_storage(self.settings)
        data = b"".join(storage.open_range(
            record.object_key, scope=(principal.tenant_id, principal.user_id),
        ))
        return Response(
            content=data,
            media_type=record.content_type,
            headers={"Cache-Control": "no-store"},
        )

    async def _delivery_artifact_content(self, investigation_id: str, delivery_id: str,
                                         artifact_id: str, request: Request):
        principal = self.principal_of(request)
        try:
            return await run_in_threadpool(
                self._delivery_artifact_response,
                principal, investigation_id, delivery_id, artifact_id,
            )
        except Exception as exc:  # 公共错误白名单；绝不回显异常原文/secret/本地路径
            return self._error_response(request, exc)

    # ---- 043 T116-T118 durable long-video catalog facade -----------------
    def _long_catalog(self, principal, investigation_id: str, *, source=None, body=None):
        if self.long_video_catalog_factory is None:
            raise SessionError("provider_unavailable", status=503)
        # The Session itself remains the tenant+user ownership boundary.  A caller
        # cannot point the catalog factory at another user's investigation.
        self._store(principal).get_session(investigation_id)
        if source is not None:
            video = repo.get_video(
                self.db, principal.tenant_id, source.source_id, principal.user_id,
            )
            if video is None:
                raise SessionNotFound()
            actual_hash = str(video.get("sha256") or "")
            if actual_hash:
                source.require_hash(actual_hash)
        catalog = self.long_video_catalog_factory(
            db=self.db,
            settings=self.settings,
            tenant_id=principal.tenant_id,
            user_id=principal.user_id,
            investigation_id=investigation_id,
            source=source,
            request_body=copy.deepcopy(body or {}),
        )
        if catalog is None:
            raise SessionError("provider_unavailable", status=503)
        return catalog

    async def _long_build(self, investigation_id: str, request: Request):
        principal = self.principal_of(request)

        async def operation() -> dict[str, Any]:
            key = self._key(request)
            body = await self._body(request)
            source = LongVideoSource.from_dict(body.get("source") or {})
            catalog = self._long_catalog(
                principal, investigation_id, source=source, body=body,
            )
            replay = catalog.api_replay(key, "build", body)
            if replay is not None:
                return replay
            queued = catalog.enqueue(
                source=source,
                fingerprint=body.get("fingerprint") or {},
                stages=body.get("stages") or (),
                chunk_s=body.get("chunk_s", 300.0),
                question_id=str(body.get("question_id") or "q_root"),
                build_id=str(body.get("build_id") or "") or None,
                auto_start=False,
            )
            if bool(body.get("execute")):
                catalog.start(queued["build_id"])
            return catalog.api_checkpoint(
                key, "build", body, catalog.status(queued["build_id"]),
            )

        return await self._perform(
            request, principal, operation, status=202,
            audit_action="long_video_build", audit_target=investigation_id,
        )

    async def _long_status(self, investigation_id: str, build_id: str, request: Request):
        principal = self.principal_of(request)

        def operation() -> dict[str, Any]:
            catalog = self._long_catalog(principal, investigation_id)
            return catalog.status(build_id)

        return await self._perform(request, principal, operation, strict=True)

    async def _long_cancel(self, investigation_id: str, build_id: str, request: Request):
        principal = self.principal_of(request)

        async def operation() -> dict[str, Any]:
            key = self._key(request)
            body = await self._body(request)
            expected = self._revision(request, body, field="expected_build_revision")
            catalog = self._long_catalog(principal, investigation_id)
            command = {"body": body, "expected_build_revision": expected}
            replay = catalog.api_replay(key, "cancel", command)
            if replay is not None:
                return replay
            result = catalog.cancel(build_id, expected_revision=expected)
            return catalog.api_checkpoint(key, "cancel", command, result)

        return await self._perform(
            request, principal, operation, status=202,
            audit_action="long_video_cancel", audit_target=build_id,
        )

    async def _long_resume(self, investigation_id: str, build_id: str, request: Request):
        principal = self.principal_of(request)

        async def operation() -> dict[str, Any]:
            key = self._key(request)
            body = await self._body(request)
            expected = self._revision(request, body, field="expected_build_revision")
            execute = bool(body.get("execute"))
            catalog = self._long_catalog(principal, investigation_id)
            command = {"body": body, "expected_build_revision": expected}
            replay = catalog.api_replay(key, "resume", command)
            if replay is not None:
                return replay
            catalog.resume(
                build_id,
                expected_revision=expected,
                auto_start=execute,
                execute=execute,
            )
            return catalog.api_checkpoint(
                key, "resume", command, catalog.status(build_id),
            )

        return await self._perform(
            request, principal, operation, status=202,
            audit_action="long_video_resume", audit_target=build_id,
        )

    async def _long_query(self, investigation_id: str, request: Request):
        principal = self.principal_of(request)

        async def operation() -> dict[str, Any]:
            from ..catalog.incremental import IncrementalRequest

            key = self._key(request)
            body = await self._body(request)
            catalog = self._long_catalog(principal, investigation_id)
            replay = catalog.api_replay(key, "query", body)
            if replay is not None:
                return replay
            scope = IncrementalRequest.from_scope(body.get("request") or {})
            result = catalog.query(
                scope,
                build_id=str(body.get("build_id") or "") or None,
                resume=bool(body.get("resume")),
            )
            return catalog.api_checkpoint(key, "query", body, result)

        return await self._perform(
            request, principal, operation,
            audit_action="long_video_query", audit_target=investigation_id,
        )

    def mount(self) -> None:
        self.app.post("/api/investigation-sessions")(self._create)
        self.app.get("/api/investigation-sessions")(self._list)
        self.app.get("/api/investigation-sessions/{investigation_id}")(self._get)
        self.app.get("/api/investigation-sessions/{investigation_id}/working-set")(self._working_set)
        self.app.post("/api/investigation-sessions/{investigation_id}/turns")(self._turn)
        self.app.get("/api/investigation-sessions/{investigation_id}/tool-invocations/{call_id}")(self._invocation)
        self.app.post("/api/investigation-sessions/{investigation_id}/confirmations")(self._confirm)
        self.app.post("/api/investigation-sessions/{investigation_id}/cancel")(self._cancel)
        self.app.post("/api/investigation-sessions/{investigation_id}/resume")(self._resume)
        self.app.get("/api/investigation-sessions/{investigation_id}/evidence-graph")(self._evidence_graph)
        self.app.post("/api/investigation-sessions/{investigation_id}/claim-revisions")(self._claim_revision)
        self.app.get("/api/investigation-sessions/{investigation_id}/coverage")(self._coverage)
        self.app.get("/api/investigation-sessions/{investigation_id}/budget")(self._budget)
        self.app.get("/api/investigation-sessions/{investigation_id}/deliveries")(self._deliveries)
        self.app.get(
            "/api/investigation-sessions/{investigation_id}/deliveries/{delivery_id}"
            "/artifacts/{artifact_id}/content"
        )(self._delivery_artifact_content)
        self.app.post("/api/investigation-sessions/{investigation_id}/long-video/build")(self._long_build)
        self.app.get("/api/investigation-sessions/{investigation_id}/long-video/builds/{build_id}")(self._long_status)
        self.app.post("/api/investigation-sessions/{investigation_id}/long-video/builds/{build_id}/cancel")(self._long_cancel)
        self.app.post("/api/investigation-sessions/{investigation_id}/long-video/builds/{build_id}/resume")(self._long_resume)
        self.app.post("/api/investigation-sessions/{investigation_id}/long-video/query")(self._long_query)


def _mount_investigation_session_api(app, **kwargs) -> None:
    _InvestigationSessionAPI(app, **kwargs).mount()


__all__ = ["mount_investigations_api", "MAX_STEPS"]
