"""011 Agent HTTP 适配器。

入口只做协议转换、鉴权与呈现；业务全部在 `panoptes.agent.core`。这样 Web/CLI/
MCP/A2A 不会各自实现一套意图/计划/证据规则（FR-076）。

路由挂在 `/api/agent/*`、`/api/evidence/*`、`/api/claims/*`；`/api/v1` 别名由
`create_app` 的中间件统一处理。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import threading
from pathlib import Path
from typing import Any, Callable

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from starlette.background import BackgroundTask

from ..agent import core, memory, planning, run_record
from ..config import RunConfig
from ..llm.client import LLMClient
from ..llm.credentials import Gateway
from ..agent.reasoning import execution, review
from ..agent import intent as intent_mod
from ..agent.errors import AgentError
from ..agent.recipes import builtin as recipes_builtin
from ..capabilities.registry import build_registry
from ..evidence import store as evidence_store
from ..evidence.models import EvidenceRuleError
from ..packs import loader as pack_loader
from ..platform import idempotency, repo
from ..platform import superpod as superpod_index
from ..platform.chat_progress import ChatProgressRecorder, build_persisted_thinking_steps
from ..platform.db import now_iso
from ..platform.events import sse_format
from ..platform.security import gen_id


#: 统计/监测的显式入口（宪法 IX：直接执行，不做档位闸门）。
#: 但"直接执行"不等于"没有运行记录"：报告页执行轨迹读的就是这条记录。
_FLOW_RUN_SPEC = {
    "statistics": {
        "recipe_id": "flow_stats.ledger.v1", "pack": "flow_stats", "intent": "statistics",
        "goal": {"zh": "给出全视频逐车流量台账与双语报告",
                 "en": "Produce a per-vehicle flow ledger and bilingual report"},
    },
    "monitoring": {
        "recipe_id": "zone_intrusion.watch.v1", "pack": "zone_intrusion",
        "intent": "observe",
        "goal": {"zh": "给出区域闯入事件时间线与巡检记录",
                 "en": "Produce a zone-intrusion timeline and patrol record"},
    },
    "superpod": {
        "recipe_id": "superpod.scan.v1", "pack": "generic", "intent": "investigate",
        "goal": {"zh": "并行粗扫全片，给出候选时间线、覆盖声明与证据化结论",
                 "en": "Scan the whole video in parallel and return candidates, "
                        "coverage statements and evidence-backed claims"},
    },
}


def _session_dossier_summary(result: dict) -> dict | None:
    """Project bounded 043/046 session dossier metadata for chat UI & reloaded history."""
    inv_id = str(result.get("investigation_id") or "")
    raw_session = result.get("session") or {}
    session = raw_session.get("session") if isinstance(raw_session.get("session"), dict) else raw_session
    ws = session.get("working_set") or {}
    if not inv_id and not ws:
        return None
    qg = (ws.get("question_graph") or {}).get("questions") or []
    hs = (ws.get("hypothesis_set") or {}).get("hypotheses") or []
    eg = ws.get("entity_graph") or {}
    trace_ref = session.get("trace_ref") or ws.get("trace_cursor") or {}
    return {
        "investigation_id": inv_id,
        "session_run_id": str(result.get("session_run_id") or ""),
        "status": str(session.get("status") or ""),
        "working_set_revision": int(session.get("working_set_revision") or ws.get("revision") or 0),
        "open_questions": sum(
            1 for q in qg if str(q.get("status") or "") in ("investigating", "reopened")
        ),
        "total_questions": len(qg),
        "active_hypotheses": sum(
            1 for h in hs if str(h.get("status") or "") == "active"
        ),
        "tracklets": len(eg.get("tracklets") or []),
        "candidate_entities": len(eg.get("candidates") or []),
        "unique_entities": len(eg.get("entities") or []),
        "trace_id": str(trace_ref.get("trace_id") or ""),
    }


def _fused_row_to_schema(row: dict) -> dict:
    """V35 region_fused_events 行 → region-fusion.schema 事件形状（只读投影）。"""
    def _loads(key: str, default: str):
        try:
            return json.loads(row.get(key) or default)
        except (TypeError, ValueError):
            return json.loads(default)
    return {
        "fused_event_id": str(row.get("fused_event_id") or ""),
        "subject_key": str(row.get("subject_key") or ""),
        "subject_key_kind": str(row.get("subject_key_kind") or "track_local"),
        "event_type": str(row.get("event_type") or ""),
        "camera_ids": _loads("camera_ids_json", "[]"),
        "wall_start": row.get("wall_start"),
        "wall_end": row.get("wall_end"),
        "alignment": str(row.get("alignment") or "unknown"),
        "uncertainty_s": float(row.get("uncertainty_s") or 0.0),
        "status": str(row.get("status") or "suspected"),
        "body_eligible": bool(row.get("body_eligible")),
        "evidence": {
            "frames": _loads("evidence_frames_json", "[]"),
            "measurement": _loads("evidence_measurement_json", "{}"),
            "model_quotes": _loads("evidence_quotes_json", "[]"),
        },
        "independent_corroboration_count": int(row.get("independent_corroboration_count") or 0),
        "reachability_verdict": str(row.get("reachability_verdict") or "unknown"),
        "name_zh": str(row.get("name_zh") or ""),
        "name_en": str(row.get("name_en") or ""),
        "stale": bool(row.get("stale")),
    }


def _region_dossier_summary(db, *, tenant_id: str, user_id: str, video_ids: list,
                            investigation_id: str, lang: str) -> dict | None:
    """055 T047：多视频区域案卷只读投影（接线 region_timeline + region_fusion）。

    墙钟时间线 + 已落库融合事件经 ``build_region_dossier`` 投影；确定性零模型调用。
    无融合产物时如实给时间线 + 0 计数（不伪造）。仅 ≥2 路触发；父上下文只持有界计数。
    """
    ids = [str(v) for v in (video_ids or []) if str(v)]
    if len(ids) < 2:
        return None
    from ..agent.session.region_timeline import build_region_timeline
    from ..agent.session.region_fusion import build_region_dossier
    videos = [repo.get_video(db, tenant_id, v, user_id) for v in ids]
    videos = [v for v in videos if v]
    if len(videos) < 2:
        return None
    sources = [{
        "source_id": str(v["id"]),
        "camera_id": str(v.get("camera_id") or ""),
        "capture_time": str(v.get("capture_time") or ""),
        "timezone": str(v.get("timezone") or "UTC"),
        "duration_s": float(v.get("duration_s") or 0.0),
        "content_hash": str(v.get("sha256") or ""),
    } for v in videos]
    calibrations: dict[str, dict] = {}
    for v in videos:
        cal = repo.latest_clock_calibration(
            db, tenant_id=tenant_id, user_id=user_id, video_id=str(v["id"]))
        if cal:
            calibrations[str(v["id"])] = cal
    try:
        timeline = build_region_timeline(sources, calibrations)
    except ValueError:
        timeline = {"items": [], "unaligned_sources": [], "count": 0}
    rows = (repo.list_fused_events(
        db, tenant_id=tenant_id, user_id=user_id, investigation_id=investigation_id)
        if investigation_id else [])
    fused = [_fused_row_to_schema(r) for r in rows]
    fusion_result = {"fused_events": fused, "independent_events_kept": [], "candidates": [],
                     "region_coverage_gaps": [], "limitations_zh": [], "limitations_en": []}
    coverage = {"per_source": [], "region_gaps": [], "unexplained_periods": []}
    cost = {"parent": {}, "children": []}
    try:
        dossier = build_region_dossier(
            fusion_result, timeline, coverage, cost, lang=lang if lang in ("zh", "en") else "zh")
    except ValueError:
        dossier = {}
    body = [e for e in fused if e.get("body_eligible") and not e.get("stale")]
    return {
        "schema_version": "region-dossier-summary@1",
        "source_count": len(videos),
        "timeline_items": timeline.get("items") or [],
        "unaligned_sources": timeline.get("unaligned_sources") or [],
        "fused_event_count": len(fused),
        "confirmed_count": sum(1 for e in body if e.get("status") == "confirmed"),
        "independent_corroboration_total": sum(
            int(e.get("independent_corroboration_count") or 0) for e in body),
        "stale_count": sum(1 for e in fused if e.get("stale")),
        "dossier_status": str(dossier.get("status") or ""),
    }


def _apply_region_summary(db, payload: dict, *, tenant_id: str, user_id: str,
                          video_ids: list, investigation_id: str, lang: str) -> None:
    """055 T066：把区域案卷投影并入聊天 payload（同步/异步同口径，修复异步缺接线）。

    只并就绪字段，不伪造；dossier_summary 的区域计数键名对齐 chat.js。
    ``_build_chat_payload`` 已把 dossier_summary 放进 payload，这里原地合并。
    """
    region_summary = _region_dossier_summary(
        db, tenant_id=tenant_id, user_id=user_id,
        video_ids=video_ids, investigation_id=investigation_id, lang=lang)
    if region_summary is None:
        return
    payload["region_dossier_summary"] = region_summary
    dossier_summary = payload.get("dossier_summary")
    if dossier_summary is not None:
        dossier_summary["region_source_count"] = region_summary["source_count"]
        dossier_summary["fused_events_count"] = region_summary["fused_event_count"]
        dossier_summary["independent_corroboration_count"] = (
            region_summary["independent_corroboration_total"])
        dossier_summary["region_stale_count"] = region_summary["stale_count"]
        payload["dossier_summary"] = dossier_summary


def _record_flow_run(db, settings, *, tenant_id: str, user_id: str, conversation_id: str,
                     task: dict, mode: str, video: dict, lang: str) -> str:
    """给统计/监测任务写一条 Agent 运行记录（步骤取 Recipe 声明）。

    背景（2026-10-26 实测）：这两条路径按宪法 IX 直接建任务、不生成 A3 计划，
    报告页按 task_id 反查时 404，于是告诉用户"这是直接提交/旧版入口"——
    与实际入口（对话页显式统计/监测模式）不符。
    终态（completed/failed/canceled）由 `tasks._finish` → `run_record.sync_task_status` 补。
    """
    spec = _FLOW_RUN_SPEC[mode]
    recipe = recipes_builtin.load(spec["recipe_id"])
    run_id = run_record.new_run_id()
    plan_steps = []
    steps = []
    for item in recipe.steps:
        # submit 在写记录这一刻已经执行完（任务已入库并提交队列）；其余待任务跑完再补
        state = "succeeded" if item.id == "submit" else "pending"
        plan_steps.append({"id": item.id, "use": item.use, "needs": list(item.needs),
                           "status": state})
        steps.append({"step_id": item.id, "capability_id": item.use,
                      "status": state, "attempt": 1})
    plan = {
        "plan_id": gen_id("plan_"), "run_id": run_id, "level": "A3",
        "status": "running", "version": 1,
        # 不用 A3 的"计划确认"语义：这是显式确定性管线，由引擎子进程执行
        "execution": "deterministic_pipeline",
        "conversation_id": conversation_id, "task_id": task["id"],
        "intent": spec["intent"], "goal": spec["goal"],
        "pack_id": spec["pack"], "recipe_id": recipe.recipe_id,
        "recipe_version": recipe.version,
        "scope": {"video_ids": [video["id"]]},
        "steps": plan_steps,
        "created_at": now_iso(), "updated_at": now_iso(),
    }
    record = run_record.build_record(
        run_id=run_id, tenant_id=tenant_id, user_id=user_id,
        intent={"intent": spec["intent"],
                "slots": {"video_ids": [video["id"]], "pack": spec["pack"]}},
        plan=plan, steps=steps,
        versions={"pack": spec["pack"], "recipe": f"{recipe.recipe_id}@{recipe.version}",
                  "model": "none", "prompt": "none", "capability": "registry@1"},
        conversation_id=conversation_id, task_id=task["id"])
    run_record.write(db, record, var_dir=settings.var_dir)
    return run_id


def _error(api_error, exc: Exception, lang: str):
    if isinstance(exc, AgentError):
        raise api_error(exc.code, exc.status, lang, detail=exc.detail)
    if isinstance(exc, EvidenceRuleError):
        if exc.code in ("claim_not_found", "observation_not_found"):
            raise api_error("not_found", 404, lang, detail=exc.detail)
        code = "citation_unresolved" if exc.code.startswith("citation") else "evidence_insufficient"
        raise api_error(code, 422, lang, detail=exc.detail)
    if isinstance(exc, planning.ConfirmationError):
        raise api_error(exc.code, 409, lang, detail=exc.detail)
    if isinstance(exc, planning.LadderError):
        raise api_error("validation_failed", 422, lang, detail=exc.detail)
    raise exc


def _answer_text(answer: dict | None, lang: str) -> str:
    if not answer:
        return ""
    text = answer.get("text") or {}
    return str(text.get("en" if lang == "en" else "zh") or text.get("zh") or "")


def _last_conversation_video_ids(db, tenant_id: str, user_id: str,
                                 conversation_id: str) -> list[str]:
    """会话最近一次用户消息附加的**完整视频集合**（有序去重）；055 多视频追问继承。

    取最近一条含视频附件的 user 消息的全部 video_id（而非仅首段），使
    “这几路画面里…”类追问继承整个区域集合。仍按 tenant/user 收窄。
    """
    if not conversation_id:
        return []
    rows = db.query(
        "SELECT payload_json FROM messages WHERE conversation_id = ?"
        " AND tenant_id = ? AND user_id = ? AND role = 'user'"
        " ORDER BY created_at DESC, id DESC LIMIT 50",
        (conversation_id, tenant_id, user_id),
    )
    for row in rows:
        try:
            payload = json.loads(dict(row).get("payload_json") or "{}")
        except (TypeError, ValueError):
            continue
        seen: set[str] = set()
        ordered: list[str] = []
        for item in payload.get("attachments") or []:
            if isinstance(item, dict) and item.get("kind") == "video":
                video_id = str(item.get("video_id") or "")
                if video_id and video_id not in seen:
                    seen.add(video_id)
                    ordered.append(video_id)
        if ordered:
            return ordered
    return []


def _last_conversation_video_id(db, tenant_id: str, user_id: str,
                                conversation_id: str) -> str:
    """兼容单值读取方（platform/app.py:1008）：返回最近集合的首个视频。"""
    ids = _last_conversation_video_ids(db, tenant_id, user_id, conversation_id)
    return ids[0] if ids else ""


def _cards(result: dict) -> list[dict]:
    cards: list[dict] = []
    answer = result.get("answer")
    if answer:
        cards.append({
            "type": "answer",
            "level": answer.get("level"),
            "text": answer.get("text"),
            "evidence_coverage": answer.get("evidence_coverage"),
            "citations": answer.get("citations") or [],
            "evidence_frames": answer.get("evidence_frames") or [],
            "hud_tracks": answer.get("hud_tracks"),
            "deliverables": answer.get("deliverables"),
            "limitations": answer.get("limitations") or [],
            "suggested_next": answer.get("suggested_next") or [],
        })
    plan = result.get("plan")
    if plan:
        cards.append({
            "type": "plan",
            "plan_id": plan.get("plan_id"),
            "level": plan.get("level"),
            "goal": plan.get("goal"),
            "steps": plan.get("steps") or [],
            "estimated_cost": plan.get("estimated_cost"),
            "estimated_duration_s": plan.get("estimated_duration_s"),
            "data_boundary": plan.get("data_boundary"),
            "degradation_risks": plan.get("degradation_risks") or [],
            "status": plan.get("status"),
        })
    confirmation = result.get("confirmation")
    if confirmation and plan:
        cards.append({
            "type": "confirmation",
            "plan_id": plan.get("plan_id"),
            "token": confirmation.get("confirmation_token"),
            "expires_in_s": confirmation.get("expires_in_s"),
            "level": plan.get("level"),
            "estimated_cost": plan.get("estimated_cost"),
            "estimated_duration_s": plan.get("estimated_duration_s"),
        })
    return cards


class InvestigationUnavailable(RuntimeError):
    """勘查内核没能产出答案；`code` 是能写进轨迹的原因码（不是给人看的句子）。"""

    def __init__(self, code: str):
        super().__init__(str(code or "internal_error"))
        self.code = str(code or "internal_error")


_INVESTIGATION_ENGINE = "panoptes.InvestigationLoop"

#: 失败原因 -> 双语说明。新增原因码必须同时补中英（宪法 IV）。
_INVESTIGATION_REASONS: dict[str, tuple[str, str]] = {
    "media_missing": ("视频文件不可读，本次没有完成取证（不是“没有异常”）。",
                      "The video file is unreadable; this round did not complete "
                      "(this is not a negative finding)."),
    "duration_unknown": ("视频时长未知，勘查无法建立时间轴，本次没有完成取证（不是“没有异常”）。",
                         "The video duration is unknown, so no timeline could be built; "
                         "this round did not complete (this is not a negative finding)."),
    "invariant_failed": ("勘查状态机不变量校验失败，本次没有完成取证（不是“没有异常”）。",
                         "An investigation invariant failed; this round did not complete "
                         "(this is not a negative finding)."),
    "internal_error": ("勘查内核执行异常，本次没有完成取证（不是“没有异常”）。",
                       "The investigation kernel raised; this round did not complete "
                       "(this is not a negative finding)."),
}


def _investigation_failure_code(exc: Exception) -> str:
    text = str(exc).strip()
    if text in _INVESTIGATION_REASONS:
        return text
    if text.startswith("invariant_or_rollback_failed"):
        return "invariant_failed"
    return "internal_error"


def _shadow_sample(conversation_id: str, text: str) -> float:
    """稳定采样：同一会话同一句的判定可复现，便于排查与回归。"""
    digest = hashlib.sha256(
        f"{conversation_id or ''}\x00{text or ''}".encode("utf-8")).hexdigest()
    return int(digest[:8], 16) / float(0xFFFFFFFF)


def _index_ready(db, tenant_id: str, user_id: str, video_id: str) -> bool:
    try:
        from ..retrieval import segment_repo

        status = segment_repo.index_status(db, tenant_id, user_id, video_id)
        return str((status or {}).get("status") or "") in ("ready", "stale")
    except Exception:  # noqa: BLE001 - 索引状态读不到就当没有
        return False


def _project_inherited(prev, *, question: str, lang: str, video: dict,
                       settings, conversation_id: str):
    """把上一轮账本投影成本轮起点（FR-053/058）。

    只带**可复用的产物**：覆盖、观察、结论、被否证假设、指纹；不带步骤与推理链。
    预算不继承（P3/T058 才做余额投影），避免旧账把新轮预算算成已花完。
    """
    from ..agent.loop.service import budget_dims
    from ..agent.loop.state import InvestigationState

    state = InvestigationState.new(
        question=question, lang=lang, video_id=str(video.get("id") or ""),
        duration_s=float(video.get("duration_s") or 0.0),
        fps_measured=float(video.get("fps") or 0.0), preset="standard",
        budget_dims=budget_dims(settings, "standard"),
        threshold=float(getattr(settings, "investigation_budget_warn_ratio", 0.8)))
    patch: dict = {
        "scope": {**dict(state.raw.get("scope") or {}),
                  "conversation_id": str(conversation_id or "")},
        "fingerprint": prev.raw.get("fingerprint"),
        "inherited_from": prev.investigation_id,
    }
    for key in ("coverage", "observations", "findings", "falsified"):
        value = prev.raw.get(key)
        if value:
            patch[key] = value
    return state.evolve(**patch)


def _investigation_reply(db, settings, box, *, p, video_id: str, text: str,
                         lang: str, conversation_id: str, mode: str,
                         trace: dict):
    """用勘查循环回答"看画面"类问题，并把结果包成 `Reply`。

    `mode` 决定失败怎么办（P0-5）：`shadow` 失败返回 None，由调用方回退旧路径
    并写明原因；`investigation_only` 失败返回一条**显式降级**的 Reply，绝不再
    静默回退——否则"内核接管"只是名义上的。
    """
    from ..agent import assistant as assistant_mod
    from ..agent.loop import fingerprint as fingerprint_mod
    from ..agent.loop import service as investigation_service
    from ..agent.loop import store as investigation_store
    from ..agent.loop import transitions as loop_transitions
    from ..config import DEFAULT_FAST_MODEL, DEFAULT_STRONG_MODEL
    from . import modelconfig, repo

    trace.update({"requested_mode": mode, "actual_engine": "", "reason_code": ""})
    try:
        video = repo.get_video(db, p.tenant_id, video_id, p.user_id)
        if not video:
            raise InvestigationUnavailable("media_missing")
        resolved = modelconfig.resolve(
            db, settings, box, user_id=p.user_id,
            fast_default=DEFAULT_FAST_MODEL, strong_default=DEFAULT_STRONG_MODEL, lang=lang)
        has_index = _index_ready(db, p.tenant_id, p.user_id, video_id)
        current = fingerprint_mod.build(
            video=video, has_index=has_index,
            model=str(getattr(resolved, "fast_model", "") or ""))
        # FR-053/054：同视频同会话先读上一轮账本，指纹对得上才接续。
        inheritance = {"status": "none", "reason_code": "", "reason_zh": "", "reason_en": "",
                       "invalidated": [], "degraded": []}
        initial_state = None
        prev = investigation_store.load_latest(
            db, tenant_id=p.tenant_id, user_id=p.user_id, video_id=video_id,
            conversation_id=conversation_id)
        if prev is not None:
            cmp = fingerprint_mod.compare(prev.raw.get("fingerprint"), current)
            inheritance.update({
                "status": "inherited" if cmp["ok"] else "refused",
                "reason_code": cmp["reason_code"],
                "reason_zh": cmp["reason_zh"], "reason_en": cmp["reason_en"],
                "invalidated": cmp["invalidated"], "degraded": cmp["degraded"],
                "inherited_from": prev.investigation_id,
            })
            if cmp["ok"]:
                initial_state = _project_inherited(
                    prev, question=text, lang=lang, video=video,
                    settings=settings, conversation_id=conversation_id)
        trace["inheritance"] = inheritance
        session_delegate = getattr(settings, "investigation_session_delegate", None)
        run_fn = (
            investigation_service.run_shadow_once
            if mode == "shadow"
            else investigation_service.run_once
        )
        run_kwargs: dict[str, Any] = {
            "db": db, "settings": settings, "tenant_id": p.tenant_id, "user_id": p.user_id,
            "video": video, "question": text, "preset": "standard", "lang": lang,
            "max_steps": 5, "resolved": resolved, "initial_state": initial_state,
            "conversation_id": conversation_id,
        }
        if callable(session_delegate):
            run_kwargs["session_delegate"] = session_delegate
        elif mode != "shadow":
            run_kwargs["offline_replay"] = True
        result = run_fn(**run_kwargs)
        claims = loop_transitions.body_claims(result.answer)
        zh = "\n".join(str(c.get("statement_zh") or "") for c in claims).strip()
        en = "\n".join(str(c.get("statement_en") or "") for c in claims).strip()
        trace_steps = []
        for obs in result.state.observations:
            span = obs.get("span") or {}
            count = int((obs.get("frames") or {}).get("count") or 0)
            trace_steps.append({
                "tool": str(obs.get("op") or ""),
                "summary": f"{obs.get('op')} {float(span.get('t_start') or 0):.1f}-"
                           f"{float(span.get('t_end') or 0):.1f}s {count} frames",
                "ok": not obs.get("degraded"),
                "latency_ms": float((obs.get("cost") or {}).get("wall_ms") or 0),
            })
        gaps = result.answer.get("gaps") or []
        gap_note = ""
        if gaps:
            gap_note = f"未覆盖 {result.answer.get('gaps_total_s', 0)}s，逐段见缺口字段。"
        # `Reply.text` 只有一个语言槽：按请求语言二选一，而不是把中文塞给英文用户。
        body = (en if str(lang).lower().startswith("en") else zh)
        body += (("\n\n" + gap_note) if gap_note else "")
        trace.update({"actual_engine": _INVESTIGATION_ENGINE, "reason_code": "ok",
                      "reason_zh": "勘查内核已接管本轮观察。",
                      "reason_en": "The investigation kernel handled this observation round."})
        return assistant_mod.Reply(
            ok=True, text=body, engine=_INVESTIGATION_ENGINE,
            model=str(getattr(resolved, "fast_model", "") or ""),
            source=str(getattr(resolved, "source", "") or ""),
            input_tokens=int((result.answer.get("budget_summary") or {}).get("used", {}).get("tokens", 0) or 0),
            output_tokens=0, latency_ms=0, tool_trace=trace_steps,
            plan={"source": "investigation", "steps": trace_steps[:6],
                  "complexity": "investigation", "requested_mode": mode,
                  "actual_engine": _INVESTIGATION_ENGINE, "reason_code": "ok",
                  "inheritance": inheritance},
        )
    except Exception as exc:  # noqa: BLE001 - 失败按 mode 决定"回退"还是"显式降级"
        code = _investigation_failure_code(exc)
        zh, en = _INVESTIGATION_REASONS[code]
        trace.update({
            "actual_engine": ("investigation_degraded" if mode == "investigation_only"
                              else "legacy"),
            "reason_code": code, "reason_zh": zh, "reason_en": en,
        })
        if mode != "investigation_only":
            return None
        return assistant_mod.Reply(
            ok=False, text=(en if str(lang).lower().startswith("en") else zh),
            engine=_INVESTIGATION_ENGINE, reason=code,
            plan={"source": "investigation", "steps": [], "complexity": "investigation",
                  "requested_mode": mode, "actual_engine": "investigation_degraded",
                  "reason_code": code},
        )


def _maybe_defer_chat_investigation(
    db, settings, box, *, p, conversation_id: str, video_ids: list[str], text: str,
    lang: str, profile_id: str, user_msg: dict | None,
) -> dict | None:
    """T098：`investigation_only` + 单视频超阈值 → 202 + 后台作业（不阻塞请求）。

    阈值 0 表示关闭；只有 `investigation_only` 才走这条，`shadow/legacy` 不受影响。
    055：本延迟分支的作业跑器是单视频（jobs_runner.create_job video_id），故 len!=1
    时返回 None——多视频区域异步勘查由 `_accept_async_chat_run` 受理（plan.video_ids
    存完整集合），不强行塞进单视频作业。多视频不被静默丢弃。
    """
    from ..agent.jobs import runner as jobs_runner
    from . import repo

    mode = str(getattr(settings, "investigation_mode", "legacy") or "legacy")
    threshold = float(getattr(settings, "investigation_chat_async_threshold_s", 0.0) or 0.0)
    if mode != "investigation_only" or threshold <= 0 or len(video_ids) != 1:
        return None
    video = repo.get_video(db, p.tenant_id, str(video_ids[0]), p.user_id)
    if not video:
        return None
    duration = float(video.get("duration_s") or 0.0)
    if duration < threshold:
        return None
    # T063: the chat turn, the background job and the Session state share one
    # deterministic Session ID.  A random per-job id would make the written-back
    # message point at a different Session than the one the conversation resumes.
    session_id = core._session_id_for(
        p.tenant_id, p.user_id, conversation_id, "")
    job = jobs_runner.create_job(
        db, tenant_id=p.tenant_id, user_id=p.user_id, video_id=str(video["id"]),
        question=text, preset="standard", lang=lang, max_steps=5,
        model_profile_id=profile_id, conversation_id=conversation_id,
        investigation_id=session_id)
    assistant = repo.add_message(
        db, conversation_id=conversation_id, tenant_id=p.tenant_id, user_id=p.user_id,
        role="assistant", kind="agent",
        text=("已受理长视频勘查，正在后台取证；完成后会回写本条消息。"
              if not str(lang).lower().startswith("en")
              else "Long-video investigation accepted; evidence collection runs in the "
                   "background and will update this message."),
        payload={"execution_status": "queued", "requested_mode": "investigation",
                 "actual_engine": "panoptes.InvestigationLoop",
                 "job_id": job["job_id"], "investigation_id": job["investigation_id"]})
    return {"job": job, "assistant": assistant, "video": video}


def _finish_chat_investigation(db, settings, box, *, p, job: dict,
                               assistant_message_id: str, conversation_id: str,
                               lang: str, video_id: str, profile_id: str,
                               question: str) -> None:
    """后台作业结束后回写助手消息（成功/失败/取消都写，绝不静默）。"""
    from ..agent.jobs import runner as jobs_runner
    from ..agent.loop import service as investigation_service
    from ..agent.loop import store as inv_store
    from ..config import DEFAULT_FAST_MODEL, DEFAULT_STRONG_MODEL
    from . import modelconfig, repo

    payload: dict = {"execution_status": "failed", "requested_mode": "investigation",
                     "actual_engine": "panoptes.InvestigationLoop",
                     "job_id": job["job_id"], "investigation_id": job["investigation_id"]}
    en = str(lang).lower().startswith("en")
    try:
        resolved = modelconfig.resolve(
            db, settings, box, user_id=p.user_id, fast_default=DEFAULT_FAST_MODEL,
            strong_default=DEFAULT_STRONG_MODEL, lang=lang)
        result = jobs_runner.run_job(
            db, settings, job["job_id"], resolved=resolved,
            tenant_id=p.tenant_id, user_id=p.user_id)
        status = str(result.get("status") or "failed")
        if status == "succeeded":
            state = inv_store.load(db, job["investigation_id"],
                                   tenant_id=p.tenant_id, user_id=p.user_id)
            from ..agent.loop import transitions as loop_transitions

            answer = investigation_service._finish(
                state, lang=lang,
                plan={"mode": "direct", "planner": "heuristic",
                      "reason_zh": "", "reason_en": ""}) if state else {}
            claims = loop_transitions.body_claims(answer)
            lines = [str(c.get("statement_en" if en else "statement_zh") or "")
                     for c in claims if str(c.get("statement_zh") or c.get("statement_en"))]
            body = "\n".join(line for line in lines if line).strip()
            if not body:
                body = ("Investigation finished without a publishable conclusion."
                        if en else "勘查完成，但没有可发布结论。")
            payload.update({"execution_status": "succeeded",
                            "coverage": answer.get("coverage"),
                            "claim_count": len(claims)})
        elif status == "cancelled":
            body = "Investigation cancelled." if en else "勘查已取消。"
            payload["execution_status"] = "cancelled"
        else:
            error = str(result.get("error") or "failed")
            body = (f"Investigation did not finish ({error}); this is not a negative finding."
                    if en else f"勘查未完成（{error}）；这不等于“没有异常”。")
            payload.update({"execution_status": "failed", "error": error})
    except Exception as exc:  # noqa: BLE001 - 后台失败必须回写，不能让消息停在 queued
        body = (f"Investigation failed: {type(exc).__name__}; this is not a negative finding."
                if en else f"勘查失败：{type(exc).__name__}；这不等于“没有异常”。")
        payload.update({"execution_status": "failed", "error": type(exc).__name__})
    try:
        repo.update_message(db, conversation_id=conversation_id,
                            message_id=assistant_message_id, tenant_id=p.tenant_id,
                            user_id=p.user_id, text=body, payload=payload)
    except Exception:  # noqa: BLE001 - 回写失败不能把后台线程打崩
        return


def _publish_chat_run_events(run_events_bus, run_id: str, result: dict) -> None:
    plan = result.get("plan") or {}
    for step in plan.get("steps") or []:
        run_events_bus.publish(run_id, "step.planned", {
            "step_id": step.get("id"), "use": step.get("use"),
            "status": step.get("status", "pending"),
        })
    answer = result.get("answer") or {}
    for citation in answer.get("citations") or []:
        run_events_bus.publish(run_id, "observation.referenced", {
            "observation_id": citation.get("observation_id"),
            "citation_id": citation.get("citation_id"),
        })
    for observation_id in (result.get("run") or {}).get("evidence_ids") or []:
        run_events_bus.publish(run_id, "observation.created",
                               {"observation_id": observation_id})
    for claim_id in (result.get("run") or {}).get("claim_ids") or []:
        run_events_bus.publish(run_id, "claim.created", {"claim_id": claim_id})
    run_events_bus.publish(
        run_id, "run.finished",
        {"status": result.get("status"), "level": (result.get("ladder") or {}).get("level")})


def _build_chat_payload(
    result: dict,
    *,
    requested_mode: str,
    effort: str = "",
    effort_source: str = "",
    execution_status: str | None = None,
    live_steps: list[dict[str, Any]] | None = None,
    started_at: str = "",
) -> tuple[dict[str, Any], str, dict[str, Any], str]:
    answer = result.get("answer") or {}
    level = str((result.get("ladder") or {}).get("level") or "")
    routing = result.get("routing") or {}
    executed_mode = (
        "deep" if routing.get("executed") == "deep" or answer.get("reasoning")
        else "pipeline" if routing.get("executed") == "pipeline" or level in ("A3", "A4")
        else "analysis"
    )
    dossier_summary = _session_dossier_summary(result)
    investigation_id = str(result.get("investigation_id") or "")
    session_run_id = str(result.get("session_run_id") or "")
    thinking_steps = build_persisted_thinking_steps(result, live_steps=live_steps)
    payload: dict[str, Any] = {
        "agent": memory.state_payload(
            result.get("intent") or {}, result.get("reasoning_memory")),
        "answer": answer,
        "ladder": result.get("ladder"),
        "plan": result.get("plan"),
        "confirmation": result.get("confirmation"),
        "run_id": (result.get("run") or {}).get("run_id", ""),
        "investigation_id": investigation_id,
        "session_run_id": session_run_id,
        "dossier_summary": dossier_summary,
        "cards": _cards(result),
        "i18n": (answer or {}).get("text") or {},
        "requested_mode": requested_mode or "auto",
        "executed_mode": executed_mode,
        "effort": effort or str(result.get("effort") or "high"),
        "effort_source": effort_source or str(result.get("effort_source") or ""),
        "routing": routing,
        "dispatch_shadow": result.get("dispatch_shadow"),
        "thinking_steps": thinking_steps,
    }
    if live_steps is not None:
        payload["progress_steps"] = thinking_steps
        last_ms = next(
            (s.get("latency_ms") for s in reversed(live_steps) if s.get("id") == "phase_answer" and s.get("latency_ms")),
            None,
        )
        if last_ms is not None:
            payload["elapsed_ms"] = last_ms
    if started_at:
        payload["started_at"] = started_at
    if execution_status is not None:
        st = str(result.get("status") or "")
        ans = result.get("answer") if isinstance(result.get("answer"), dict) else {}
        is_self_reviewed_clean = (
            ans.get("execution_degraded") is False and ans.get("self_reviewed_only") is True
        )
        payload["execution_status"] = (
            "awaiting_confirmation" if st == "awaiting_confirmation"
            else "degraded" if (st == "degraded" and not is_self_reviewed_clean)
            else execution_status
        )
    a4_label: dict[str, Any] = {}
    if level == "A4":
        if answer.get("execution_consistency"):
            a4_label = {
                "execution_consistency": answer.get("execution_consistency"),
                "execution_consistency_note": answer.get("execution_consistency_note") or {},
            }
        else:
            from ..agent import investigation

            a4_label = investigation.consistency_label()
        payload.update(a4_label)
    if result.get("chat"):
        payload["chat"] = result["chat"]
    return payload, executed_mode, a4_label, dossier_summary


def _enrich_chat_turn_visuals(
    db,
    settings,
    *,
    tenant_id: str,
    user_id: str,
    video_ids: list[str],
    question: str,
    result: dict,
) -> dict:
    """Hydrate real keyframe JPEGs, zero-token YOLOX BBOX overlays, and answer snapshot."""
    if not isinstance(result, dict):
        return result
    answer = result.get("answer")
    if not isinstance(answer, dict):
        return result
    if video_ids:
        try:
            from ..agent import evidence_visuals

            owned_videos = [
                row for vid in video_ids
                if (row := repo.get_video(db, tenant_id, str(vid), user_id))
            ]
            if owned_videos:
                session_ws = (
                    (result.get("session") or {}).get("working_set")
                    or result.get("reasoning_memory")
                )
                evidence_visuals.enrich_turn_visuals(
                    settings,
                    tenant_id=tenant_id,
                    user_id=user_id,
                    videos=owned_videos,
                    answer=answer,
                    working_set=session_ws if isinstance(session_ws, dict) else None,
                    question=question,
                )
                if isinstance(answer.get("citations"), list):
                    result["citations"] = list(answer["citations"])
        except Exception:  # noqa: BLE001 - visual enrichment must never crash completed answer
            pass
    run_id = str((result.get("run") or {}).get("run_id") or "")
    if run_id and video_ids:
        try:
            if not execution.latest_snapshot(db, tenant_id, user_id, run_id):
                trace_seed = {
                    "citations": list(answer.get("citations") or []),
                    "observations": list(answer.get("observations") or result.get("observations") or []),
                    "coverage": answer.get("evidence_coverage") or {},
                }
                execution.save_snapshot(
                    db,
                    tenant_id=tenant_id,
                    user_id=user_id,
                    run_id=run_id,
                    answer=answer,
                    trace=trace_seed,
                )
        except Exception:  # noqa: BLE001
            pass
    return result


def _run_chat_turn_sync(
    db, settings, box, app, *,
    p, conversation_id: str, text: str, lang: str, video_ids: list[str],
    image_base64: str, context: dict[str, Any], profile_id: str,
    requested_ladder: str, user_msg_id: str, run_id: str = "",
    progress_cb: Callable[[dict[str, Any]], None] | None = None,
) -> dict:
    from ..agent import agent_runtime as agent_runtime_mod
    from ..agent.assistant import conversation_history
    from ..agent.memory import compact_history
    from ..agent.session.stop import StopPolicy

    ctx_copy = dict(context)
    runtime = getattr(app.state, "agent_runtime", None)
    runtime_on = runtime is not None and getattr(runtime, "mode", "off") != "off"
    investigation_mode = str(getattr(settings, "investigation_mode", "legacy") or "legacy")
    ctx_copy["investigation_mode"] = investigation_mode
    ctx_copy["investigation_only"] = investigation_mode == "investigation_only"
    kernel_enabled = investigation_mode == "investigation_only" or (
        investigation_mode == "shadow" and runtime_on)
    loop_enabled = bool(runtime_on and getattr(settings, "agent_loop_enabled", True))
    try:
        prior = compact_history(conversation_history(db, conversation_id, before_id=user_msg_id))
    except Exception:  # noqa: BLE001 - 历史读取失败不阻塞取证
        prior = []

    session_turn_runner = None
    session_tools: tuple[Any, ...] = ()
    session_runtime_error = ""
    if runtime_on and video_ids:
        try:
            session_turn_runner, session_tools = (
                agent_runtime_mod.build_session_turn_runner(
                    runtime, db, settings, box,
                    tenant_id=p.tenant_id, user_id=p.user_id,
                    profile_id=profile_id, lang=lang, text=text, history=prior,
                    context=dict(ctx_copy), conversation_id=conversation_id,
                    stop_policy=StopPolicy(),
                    progress_cb=progress_cb,
                ))
        except agent_runtime_mod.SessionRuntimeUnavailable as exc:
            session_runtime_error = f"{exc.reason}: {exc.detail}"[:240]
        except Exception as exc:  # noqa: BLE001 - 装配失败必须显式，不得静默
            from ..llm.credentials import redact

            session_runtime_error = redact(str(exc))[:240]
    if session_runtime_error:
        ctx_copy["session_runtime_error"] = session_runtime_error

    observe_agent = None
    if loop_enabled or kernel_enabled:
        react_context = dict(ctx_copy)
        react_context["goal"] = text

        def observe_agent(*, text: str, video_id: str, lang: str,
                          tier: str = "standard",
                          video_ids: list[str] | None = None,
                          prior_coverage: dict | None = None,
                          duration_s: float = 0.0):
            ids = [str(v) for v in (video_ids or []) if str(v)] or [video_id]
            if len(ids) > 1:
                from ..agent.assistant import Reply as _Reply

                multi_videos = [
                    row for vid in ids
                    if (row := repo.get_video(db, p.tenant_id, vid, p.user_id))
                ]
                if not multi_videos:
                    return _Reply(ok=False, reason="not_found",
                                  engine="panoptes.VideoAgentLoop.for_each",
                                  error="no owned videos")
                multi = core._run_multi_video_loop(
                    db, settings, tenant_id=p.tenant_id, user_id=p.user_id,
                    conversation_id=conversation_id, text=text, lang=lang,
                    videos=multi_videos,
                    observe_agent=observe_agent, tier=tier or "standard",
                )
                answer = multi.get("answer") or {}
                cost = multi.get("cost") or {}
                return _Reply(
                    ok=True,
                    text=str((answer.get("text") or {}).get(lang)
                             or (answer.get("text") or {}).get("zh") or ""),
                    engine="panoptes.VideoAgentLoop.for_each",
                    tool_trace=list(answer.get("tool_trace") or []),
                    coverage=dict(answer.get("coverage_union") or {}),
                    unseen=list(answer.get("unseen") or []),
                    evidence_budget={"multi": True},
                    input_tokens=int(cost.get("input_tokens") or 0),
                    output_tokens=int(cost.get("output_tokens") or 0),
                    multi_answer=multi,
                )

            ctx = {**react_context, "video_ids": [video_id], "video_id": video_id}
            ctx["budget_tier"] = tier or "standard"
            if prior_coverage:
                ctx["prior_coverage"] = dict(prior_coverage)
            if duration_s:
                ctx["video_duration_s"] = float(duration_s)
            if not ctx.get("task_id"):
                try:
                    for task in repo.list_tasks(db, p.tenant_id, limit=8, user_id=p.user_id):
                        if str(task.get("video_id") or "") == video_id and str(task.get("status") or "") == "succeeded":
                            ctx["task_id"] = task["id"]
                            break
                except Exception:  # noqa: BLE001
                    pass
            fallback = agent_runtime_mod.answer_with_fallback(
                runtime, db, settings, box,
                user_id=p.user_id, tenant_id=p.tenant_id,
                profile_id=profile_id, lang=lang, context=ctx,
                conversation_id=conversation_id, text=text,
                history=prior, task_facts="")
            return _attach_dispatch_shadow(
                fallback, text=text, video_ids=video_ids, context=ctx_copy)

    result = core.handle_turn(
        db, settings, box,
        tenant_id=p.tenant_id, user_id=p.user_id,
        conversation_id=conversation_id, text=text, lang=lang,
        video_ids=video_ids, image_base64=image_base64,
        context=ctx_copy, profile_id=profile_id,
        requested_ladder=requested_ladder, run_id=run_id,
        observe_agent=observe_agent,
        session_turn_runner=session_turn_runner,
        session_tools=session_tools,
    )
    _enrich_chat_turn_visuals(
        db,
        settings,
        tenant_id=p.tenant_id,
        user_id=p.user_id,
        video_ids=video_ids,
        question=text,
        result=result,
    )
    return _attach_dispatch_shadow(result, text=text, video_ids=video_ids, context=ctx_copy)


def _accept_async_chat_run(
    db, settings, *, run_id: str, tenant_id: str, user_id: str,
    conversation_id: str, video_ids: list[str], profile_id: str = "",
    text: str = "",
) -> dict:
    """受理异步聊天轮次时**立刻**落一条运行记录（status=running）。

    043 之后聊天轮次由 InvestigationSession 执行，但推理工作台是按 run_id 取数的
    （`/api/agent/runs/{id}` 与 plan/trace/artifacts/events）。若受理时不落记录，
    这些端点在整个运行期间全部 404（跨用户/不存在同形 404），工作台只会显示
    "加载失败"，用户看到的就是"跑着跑着停了"。

    这里补一条受理记录；终态由 `core._finish_run` 追加（041 append-only，不覆盖）。
    受理记录只写状态与作用域，不写 prompt 原文/凭证。
    """
    plan = {
        "plan_id": gen_id("plan_"), "run_id": run_id, "level": "A2",
        "status": "running", "plan_version": "investigation_session@1",
        "question_contract": {"question": str(text or "")[:400], "question_type": "auto"},
        "task_graph": {"nodes": [], "edges": [], "plan_version": "investigation_session@1"},
        "video_ids": list(video_ids or []), "model_profile_id": profile_id,
        "execution": "investigation_session",
        "created_at": now_iso(), "updated_at": now_iso(),
    }
    record = run_record.build_record(
        run_id=run_id, tenant_id=tenant_id, user_id=user_id,
        intent={"intent": "observe", "slots": {"video_ids": list(video_ids or [])}},
        plan=plan, steps=[],
        versions={"pack": "none", "recipe": "investigation_session@1",
                  "model": profile_id or "none", "prompt": "none",
                  "capability": "registry@1"},
        conversation_id=conversation_id,
    )
    return run_record.write(db, record, var_dir=settings.var_dir)


def _fail_async_chat_run(
    db, settings, *, run_id: str, tenant_id: str, user_id: str,
    conversation_id: str, summary: str,
) -> None:
    """后台失败时补终态记录，避免工作台永远停在 running。"""
    try:
        record = run_record.get(db, tenant_id, user_id, run_id)
        if not record:
            return
        plan = dict(record.get("plan") or {})
        if str(plan.get("status") or "") in execution.TERMINAL:
            return
        plan["status"] = "failed"
        plan["updated_at"] = now_iso()
        record["plan"] = plan
        record["degradations"] = [{
            "code": "async_chat_failed", "reason": str(summary or "")[:200],
            "step": "chat_turn", "capability": "agent.session", "impact": "answer_unavailable",
        }]
        run_record.write(db, record, var_dir=settings.var_dir)
    except Exception:  # noqa: BLE001 - 终态补写失败不能盖掉原始异常
        pass


def _finish_async_video_turn(
    db, settings, box, app, *,
    p, conversation_id: str, assistant_message_id: str, user_msg_id: str,
    text: str, lang: str, video_ids: list[str], image_base64: str,
    context: dict[str, Any], profile_id: str, requested_ladder: str,
    requested_mode: str, run_id: str, recorder: ChatProgressRecorder,
) -> None:
    try:
        result = _run_chat_turn_sync(
            db, settings, box, app, p=p,
            conversation_id=conversation_id, text=text, lang=lang,
            video_ids=video_ids, image_base64=image_base64,
            context=context, profile_id=profile_id,
            requested_ladder=requested_ladder, user_msg_id=user_msg_id,
            run_id=run_id, progress_cb=recorder.on_event,
        )
        live_steps = recorder.finalize()
        payload, _exec_mode, _a4, _ds = _build_chat_payload(
            result,
            requested_mode=requested_mode,
            effort=str(context.get("effort") or ""),
            effort_source=str(context.get("effort_source") or ""),
            execution_status="completed",
            live_steps=live_steps,
            started_at=recorder.started_at,
        )
        _apply_region_summary(
            db, payload, tenant_id=p.tenant_id, user_id=p.user_id,
            video_ids=video_ids,
            investigation_id=str(result.get("investigation_id")
                                 or payload.get("investigation_id") or ""),
            lang=lang)
        answer = result.get("answer") or {}
        final_run_id = str(payload.get("run_id") or run_id)
        repo.update_message(
            db, conversation_id=conversation_id, message_id=assistant_message_id,
            tenant_id=p.tenant_id, user_id=p.user_id,
            text=_answer_text(answer, lang), payload=payload,
        )
        if not (repo.get_conversation(db, p.tenant_id, p.user_id, conversation_id) or {}).get("title"):
            repo.touch_conversation(db, conversation_id, title=text[:40] or "Agent")
        else:
            repo.touch_conversation(db, conversation_id)
        _publish_chat_run_events(app.state.run_events, final_run_id, result)
    except Exception as exc:  # noqa: BLE001 - 后台异常必须回写，绝不卡在 running
        import traceback as _tb
        from ..llm.credentials import redact

        summary = redact(f"{type(exc).__name__}: {exc}")[:240]
        print(f"[agent_chat_async] run {run_id} failed: {summary}\n" + _tb.format_exc(limit=6),
              file=__import__("sys").stderr)
        _fail_async_chat_run(
            db, settings, run_id=run_id, tenant_id=p.tenant_id, user_id=p.user_id,
            conversation_id=conversation_id, summary=summary,
        )
        live_steps = recorder.finalize()
        msg = (
            f"Analysis did not finish ({type(exc).__name__}); please verify your model configuration and retry."
            if str(lang).lower().startswith("en")
            else f"视频分析未完成（{type(exc).__name__}）；请检查模型配置或稍后重试。"
        )
        try:
            repo.update_message(
                db, conversation_id=conversation_id, message_id=assistant_message_id,
                tenant_id=p.tenant_id, user_id=p.user_id, text=msg,
                payload={
                    "execution_status": "failed",
                    "requested_mode": requested_mode,
                    "run_id": run_id,
                    "started_at": recorder.started_at,
                    "thinking_steps": live_steps,
                    "progress_steps": live_steps,
                    "error": {"code": "async_chat_failed", "message": summary},
                },
            )
            app.state.run_events.publish(run_id, "run.finished", {"status": "failed"})
        except Exception:  # noqa: BLE001
            pass


def _attach_dispatch_shadow(result: dict, *, text: str, video_ids: list[str],
                             context: dict | None) -> dict:
    """T086/T123 运行时分发记录：优先读 core 的同源 RunPlan，旧结果才回退重算。

    与 `core.handle_turn` 的判定**并行**：dispatch 的 level 与 `routing.level` 不一致时
    只写进 `dispatch_shadow.match=false` 与 reason，不改变 ladder/执行/回答。
    任何异常都只降级成 `dispatch_shadow.error`，绝不影响本轮对话。
    """
    if not isinstance(result, dict):
        return result
    routing = result.get("routing") or {}
    oracle = str(routing.get("level") or "")
    if not oracle:
        return result
    signals = routing.get("signals") or {}
    ctx = context or {}
    # T123 同源：core 已用 dispatch 判定，并把 RunPlan 摘要写进 routing；
    # 这里直接读，不再第二次计算（避免少传信号导致的假不一致）。
    recorded = routing.get("dispatch") or {}
    if isinstance(recorded, dict) and (recorded.get("legacy_label") or recorded.get("level")):
        label = str(recorded.get("legacy_label") or recorded.get("level") or "")
        result["dispatch_shadow"] = {
            "version": str(recorded.get("version") or "dispatch.toolplan@2"),
            "legacy_label": label,
            "tools": list(recorded.get("tools") or []),
            "budget": dict(recorded.get("budget") or {}),
            "oracle_level": oracle,
            "match": label == oracle,
            "requires_confirmation": bool(recorded.get("requires_confirmation")),
            "reason_codes": list(recorded.get("reason_codes") or []),
            "reasons": [],
            "source": "core",
            "applied": True,
        }
        return result
    try:
        from ..agent.loop.dispatch import SHADOW_VERSION, TurnContext, dispatch

        turn = TurnContext(
            question=str(text or ""),
            video_count=int(signals.get("video_count")
                            if signals.get("video_count") is not None
                            else len(video_ids)),
            requested=str(ctx.get("requested_ladder") or ""),
            reasoning=str(ctx.get("reasoning") or "auto"),
            force_deep=bool(ctx.get("force_deep")),
            observe_agent=bool(signals.get("vision_available")),
            open_exploration=bool(ctx.get("allow_open_exploration", True)),
            task_id=str(ctx.get("task_id") or ""),
            has_index=signals.get("has_index"),
            question_type=str(signals.get("question_type") or ""),
        )
        plan = dispatch(turn)
        result["dispatch_shadow"] = {
            "version": SHADOW_VERSION,
            "legacy_label": plan.legacy_label,
            "tools": list(plan.ops),
            "budget": dict(plan.cost_hint),
            "oracle_level": oracle,
            "match": plan.legacy_label == oracle,
            "requires_confirmation": bool(plan.requires_confirmation),
            "reason_codes": list(plan.reason_codes),
            "reasons": list(plan.reasons),
            "applied": False,
        }
    except Exception as exc:  # noqa: BLE001 - 影子失败不能影响真实回答
        result["dispatch_shadow"] = {
            "version": "dispatch.shadow@1",
            "match": None,
            "error": f"{type(exc).__name__}: {exc}"[:200],
            "applied": False,
        }
    return result


def mount_agent_api(
    app: FastAPI,
    *,
    settings,
    db,
    box,
    principal_of: Callable,
    lang_response: Callable,
    lang_of: Callable,
    audit: Callable,
    api_error,
    submit_task: Callable,
    run_in_threadpool: Callable,
) -> None:
    """把 Agent 路由挂到应用上（在 create_app 内调用一次）。"""

    async def _body(request: Request) -> dict:
        try:
            payload = await request.json()
        except (ValueError, TypeError):
            return {}
        return payload if isinstance(payload, dict) else {}

    def _model_snapshot(p, lang: str, profile_id: str):
        from ..agent.core import _resolve_model, _snapshot

        resolved, _err = _resolve_model(
            db, settings, box, user_id=p.user_id, lang=lang, profile_id=profile_id)
        return _snapshot(resolved), resolved

    def _multi_child_runner(p, *, lang: str, query: str, profile_id: str = "",
                            conversation_id: str = ""):
        """T-20261110-03：A4 的真实 child 执行器（与聊天同一条 Video Agent Loop）。

        运行时关闭/不可用时返回 None，让 `investigation` 走只读产物回退，并保留
        `bypass_pending_migration` 标注——不把“没跑”说成“跑过了”。
        """
        runtime = getattr(app.state, "agent_runtime", None)
        if runtime is None or getattr(runtime, "mode", "off") == "off":
            return None
        if not bool(getattr(settings, "agent_loop_enabled", True)):
            return None
        from ..agent import multi_video

        # 058 P0-D：切到合规子执行器（同一 InvestigationSession 内核 + VWM 折叠 + 成本隔离），
        # 不再走 legacy runtime_child_runner 的 plain ReAct（绕过 VWM→1M token 400 崩溃）。
        return multi_video.session_child_runner(
            runtime, db, settings, box,
            tenant_id=p.tenant_id, user_id=p.user_id,
            conversation_id=conversation_id, profile_id=profile_id,
            lang=lang, query=query, tier="standard",
        )


    # ------------------------------------------------------------------
    # Chat
    # ------------------------------------------------------------------
    @app.post("/api/agent/chat")
    async def agent_chat(request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        body = await _body(request)
        # DSH 式具体模型选择：本轮对话/取证/ReAct（含异步后台轮次，同一请求上下文）
        # 统一使用用户选中的模型；留空 = 沿用档案快/强。非法 ID 显式 422，不静默换模型。
        from . import modelconfig
        raw_model = str(body.get("model") or "").strip()
        if raw_model and not modelconfig.normalize_model_id(raw_model):
            raise api_error("invalid_input", 422, lang, detail="model")
        modelconfig.set_model_override(raw_model)
        text = str(body.get("text") or "").strip()
        if len(text) > 4000:
            raise api_error("invalid_input", 422, lang, detail="text too long (4000 chars)")
        raw_ids = body.get("video_ids")
        if not isinstance(raw_ids, list):
            raw_ids = [body.get("video_id")] if body.get("video_id") else []
        provided_video_ids = [str(v) for v in raw_ids if str(v)]
        video_ids = list(provided_video_ids)
        for video_id in video_ids:
            if not repo.get_video(db, p.tenant_id, video_id, p.user_id):
                raise api_error("not_found", 404, lang, detail="video_id")
        from ..agent.effort import EFFORT_LEVELS, legacy_preset_for_effort, resolve_effort

        raw_effort = str(body.get("effort") or "").strip().lower()
        if raw_effort and raw_effort not in EFFORT_LEVELS:
            raise api_error("invalid_input", 422, lang, detail="effort")
        raw_ctx = body.get("context") if isinstance(body.get("context"), dict) else {}
        raw_mode = str(body.get("mode") or "").strip().lower()
        effort_level, effort_source = resolve_effort(
            effort=raw_effort or None,
            preset=body.get("preset"),
            budget_tier=body.get("budget_tier"),
            mode=raw_mode or None,
            context=raw_ctx,
        )
        prefer_async = (
            "respond-async" in str(request.headers.get("Prefer") or "")
            or bool(body.get("respond_async"))
        )
        async_requested = prefer_async and raw_mode == "deep"
        idem_key = str(request.headers.get("Idempotency-Key") or "")
        request_hash = hashlib.sha256(json.dumps({
            "text": text, "video_ids": video_ids, "mode": body.get("mode"),
            "effort": effort_level,
            "conversation_id": body.get("conversation_id"),
            "model_profile_id": body.get("model_profile_id"),
        }, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
        if async_requested and idem_key:
            problem = idempotency.key_problem(idem_key)
            if problem:
                raise api_error("invalid_input", 422, lang, detail=problem)
            previous = idempotency.lookup(db, tenant_id=p.tenant_id, user_id=p.user_id, key=idem_key)
            if previous:
                if previous.get("request_hash") != request_hash:
                    raise api_error("idempotency_conflict", 409, lang, detail="Idempotency-Key")
                previous_run = execution.run_view(db, p.tenant_id, p.user_id, previous["task_id"])
                if previous_run:
                    return lang_response(request, {
                        "run_id": previous_run["run_id"], "run": previous_run,
                        "reasoning": previous_run, "idempotent_replay": True}, p)
        conversation_id = str(body.get("conversation_id") or "")
        if conversation_id:
            conv = repo.get_conversation(db, p.tenant_id, p.user_id, conversation_id)
            if not conv:
                raise api_error("not_found", 404, lang, detail="conversation_id")
        else:
            conv = repo.create_conversation(
                db, tenant_id=p.tenant_id, user_id=p.user_id, title=text[:40] or "Agent")
            conversation_id = conv["id"]
        inherited_video_ids: list[str] = []
        if not video_ids and conversation_id:
            # 同一会话内“这几路画面/再仔细看看”不应强制重新上传；沿用最近一次
            # 用户消息里的**完整视频集合**（055 多视频继承）。仍按 tenant/user 校验，
            # 删除/越权的源不回退（逐个过滤），不静默丢弃合法源。
            prior_ids = _last_conversation_video_ids(
                db, p.tenant_id, p.user_id, conversation_id)
            inherited_video_ids = [
                v for v in prior_ids
                if repo.get_video(db, p.tenant_id, v, p.user_id)
            ]
            if inherited_video_ids:
                video_ids = list(inherited_video_ids)
        context = body.get("context") if isinstance(body.get("context"), dict) else {}
        for key in ("tenant_id", "user_id"):
            context.pop(key, None)
        mode = str(body.get("mode") or "").strip().lower()
        if mode and mode not in ("auto", "analysis", "deep", "statistics", "monitoring",
                                 "superpod"):
            raise api_error("invalid_input", 422, lang, detail="mode")
        if mode == "superpod":
            # 016：并行分析是显式执行请求，不走深推理档位；缺能力时返回具体缺口。
            context["reasoning"] = "off"
            context["force_deep"] = False
        elif mode in ("statistics", "monitoring"):
            # 013/014 显式确定性模式不走深推理上下文；分支在 user 消息落库后处理。
            context["reasoning"] = "off"
            context["force_deep"] = False
        elif mode == "analysis":
            # 用户显式选「视频分析」= 接受单轮/管线，不自动升级深推理。
            context["reasoning"] = "off"
            context["force_deep"] = False
        elif mode == "deep":
            context["reasoning"] = "deep"
            context["force_deep"] = True
        else:
            # 默认（含显式 auto）：Agent 自己判——题型、提示词、索引与视频内容可用性
            # 决定快答还是多轮取证。`loop.dispatch.dispatch` 是唯一判定链，
            # 判定理由随本轮 `routing` 一起返回（界面显示为协同链第一步）。
            context["reasoning"] = "auto"
            context["force_deep"] = False
        context["video_ids"] = video_ids
        # 049：统一显性勘查投入度（medium / high[默认] / max），兼容历史 preset/budget_tier/mode。
        context["effort"] = effort_level
        context["effort_source"] = effort_source
        context.setdefault("budget_tier", legacy_preset_for_effort(effort_level))
        # 用户视角的模式名（auto/analysis/deep/statistics/monitoring）：路由记录按它
        # 解释"是谁决定的"，不要把内部 reasoning=off 当成用户选择。
        context["requested_mode"] = mode or "auto"
        # 只有本轮明确提供/新上传的视频才进 attachments；沿用的上下文视频
        # 单独记 `context_video_id`，否则每条追问都会在对话里重复渲染附件卡。
        attachments = [{"kind": "video", "video_id": v} for v in provided_video_ids]
        if body.get("image_base64"):
            attachments.append({"kind": "image", "name": str(body.get("image_name") or "query.jpg")})
        user_payload = {"attachments": attachments, "effort": effort_level}
        if inherited_video_ids:
            # 055：继承集合记 context_video_ids；保留 context_video_id 单值兼容旧读取方。
            user_payload["context_video_ids"] = inherited_video_ids
            user_payload["context_video_id"] = inherited_video_ids[0]
        if mode:
            user_payload["mode"] = mode
        user_msg = repo.add_message(
            db, conversation_id=conversation_id, tenant_id=p.tenant_id, user_id=p.user_id,
            role="user", kind="attachment" if attachments else "text", text=text,
            payload=user_payload,
        )
        if mode == "superpod":
            # 016：显式并行分析入口。宪法 IX：直接建任务并提交，不做档位闸门；
            # 但"直接执行"不等于"没有运行记录"——先写 RunRecord + 运行索引，再入队，
            # 否则任务可能在记录落库前跑完，报告页永远停在"执行中"。
            if not video_ids:
                raise api_error("invalid_input", 422, lang,
                                detail="video_ids（并行分析需要视频附件）")
            if not settings.superpod_enabled:
                raise api_error("superpod_disabled", 409, lang,
                                detail="PANOPTES_SUPERPOD 未启用（默认关闭直到 SP1 出口）")
            if len(video_ids) > 1:
                # 055 FR-004：单路确定性管线不得静默截取首段产「假完整」结论；
                # 多路明确返回 capability_gap（逐路提交或改统一勘查入口）。
                from ..i18n import strings as _i18n
                raise api_error(
                    "capability_gap", 422, lang,
                    detail_zh=_i18n.t("region.error.multi_video_single_mode", "zh", mode=mode),
                    detail_en=_i18n.t("region.error.multi_video_single_mode", "en", mode=mode),
                    details={"capability_gaps": [
                        {"mode": mode, "reason": "multi_video_single_source_pipeline"}],
                        "alternatives": ["auto", "analysis", "per-source submission"]},
                )
            video = repo.get_video(db, p.tenant_id, video_ids[0], p.user_id)
            if not video:
                raise api_error("not_found", 404, lang)
            if (video.get("media_kind") or "video") != "video":
                raise api_error(
                    "invalid_input", 422, lang,
                    detail=("图像请在「并行分析」页上传并提交；对话入口只接受视频附件"
                            if lang == "zh" else
                            "Upload images on the Parallel analysis page; chat only accepts video attachments"),
                )
            from ..i18n import strings as i18n_strings
            from . import conversations as conversations_mod

            params = {
                "superpod_mode": "scan",
                "question": (text or "")[:2000],
                "granularity": "segment",
                "budget": {"max_calls": 240, "deadline_s": 600},
                "media_kind": "video",
                "vision": True,
            }
            task = repo.create_task(
                db, tenant_id=p.tenant_id, user_id=p.user_id, video_id=video["id"],
                mode="superpod",
                concern=text or i18n_strings.t("superpod.task.concern", lang),
                pack="generic", strictness="normal", lang=lang,
                model_source="", model_label="", model_profile_id="",
                model_fast="", model_strong="",
                params=json.dumps(params, ensure_ascii=False),
            )
            run_row = superpod_index.ensure_run(db, settings, task)
            run_id = _record_flow_run(
                db, settings, tenant_id=p.tenant_id, user_id=p.user_id,
                conversation_id=conversation_id, task=task, mode="superpod",
                video=video, lang=lang)
            app.state.runner.submit(task["id"])
            audit(request, "agent_chat_superpod", p=p, target=task["id"],
                  detail=f"video={video['name']} run={run_row['run_id']} record={run_id}")
            turn = repo.add_message(
                db, conversation_id=conversation_id, tenant_id=p.tenant_id,
                user_id=p.user_id, role="assistant", kind="turn", text="",
                task_id=task["id"],
                payload={"video_name": video["name"], "mode": "superpod",
                         "run_id": run_row["run_id"]},
            )
            turn_msgs = conversations_mod.turn_messages(db, settings, turn, lang)
            for m in turn_msgs:
                m.setdefault("task_id", task["id"])
            if not (repo.get_conversation(db, p.tenant_id, p.user_id,
                                          conversation_id) or {}).get("title"):
                repo.touch_conversation(db, conversation_id, title=text[:40] or "Agent")
            else:
                repo.touch_conversation(db, conversation_id)
            return lang_response(request, {
                "conversation": {
                    "id": conversation_id,
                    "title": (repo.get_conversation(db, p.tenant_id, p.user_id,
                                                    conversation_id) or {}).get("title", ""),
                },
                "messages": [
                    {"id": user_msg["id"], "role": "user", "kind": user_msg["kind"],
                     "created_at": user_msg["created_at"], "text": text,
                     "payload": user_msg["payload"]},
                    *turn_msgs,
                ],
                "requested_mode": "superpod",
                "executed_mode": "superpod",
                "task_id": task["id"],
                "run_id": run_row["run_id"],
            }, p, status=201)
        if mode == "statistics":
            # 013：显式统计模式直接建统计任务并返回 turn 消息流——不走 A0–A4
            # 意图/计划/确认（宪法 IX：显式请求直接执行，不做档位闸门）。
            # 主线零大模型调用；Recipe（flow_stats.ledger.v1）是能力声明与路由依据。
            if not video_ids:
                raise api_error("invalid_input", 422, lang,
                                detail="video_ids（统计模式需要视频附件）")
            if len(video_ids) > 1:
                # 055 FR-004：单路确定性管线不得静默截取首段产「假完整」结论；
                # 多路明确返回 capability_gap（逐路提交或改统一勘查入口）。
                from ..i18n import strings as _i18n
                raise api_error(
                    "capability_gap", 422, lang,
                    detail_zh=_i18n.t("region.error.multi_video_single_mode", "zh", mode=mode),
                    detail_en=_i18n.t("region.error.multi_video_single_mode", "en", mode=mode),
                    details={"capability_gaps": [
                        {"mode": mode, "reason": "multi_video_single_source_pipeline"}],
                        "alternatives": ["auto", "analysis", "per-source submission"]},
                )
            video = repo.get_video(db, p.tenant_id, video_ids[0], p.user_id)
            if not video:
                raise api_error("not_found", 404, lang)
            from ..i18n import strings as i18n_strings
            from . import conversations as conversations_mod

            task = repo.create_task(
                db, tenant_id=p.tenant_id, user_id=p.user_id, video_id=video["id"],
                mode="statistics",
                concern=text or i18n_strings.t("stats.task.concern", lang),
                pack="flow_stats", strictness="normal", lang=lang,
                model_source="", model_label="", model_profile_id="",
                model_fast="", model_strong="",
            )
            # 先写运行记录再提交队列：任务可能在记录落库前就跑完，
            # 那样 `_finish` 的状态同步会找不到记录，报告页永远显示"执行中"。
            run_id = _record_flow_run(
                db, settings, tenant_id=p.tenant_id, user_id=p.user_id,
                conversation_id=conversation_id, task=task, mode="statistics",
                video=video, lang=lang)
            app.state.runner.submit(task["id"])
            audit(request, "agent_chat_stats", p=p, target=task["id"],
                  detail=f"video={video['name']} run={run_id}")
            turn = repo.add_message(
                db, conversation_id=conversation_id, tenant_id=p.tenant_id,
                user_id=p.user_id, role="assistant", kind="turn", text="",
                task_id=task["id"],
                payload={"video_name": video["name"], "mode": "statistics",
                         "run_id": run_id},
            )
            turn_msgs = conversations_mod.turn_messages(db, settings, turn, lang)
            for m in turn_msgs:
                m.setdefault("task_id", task["id"])
            if not (repo.get_conversation(db, p.tenant_id, p.user_id, conversation_id) or {}).get("title"):
                repo.touch_conversation(db, conversation_id, title=text[:40] or "Agent")
            else:
                repo.touch_conversation(db, conversation_id)
            return lang_response(request, {
                "conversation": {
                    "id": conversation_id,
                    "title": (repo.get_conversation(db, p.tenant_id, p.user_id,
                                                    conversation_id) or {}).get("title", ""),
                },
                "messages": [
                    {"id": user_msg["id"], "role": "user", "kind": user_msg["kind"],
                     "created_at": user_msg["created_at"], "text": text,
                     "payload": user_msg["payload"]},
                    *turn_msgs,
                ],
                "requested_mode": "statistics",
                "executed_mode": "statistics",
                "task_id": task["id"],
                "run_id": run_id,
            }, p, status=201)
        if mode == "monitoring":
            # 014：显式区域监测模式直接建监测任务并返回 turn 消息流——不走 A0–A4
            # 意图/计划/确认（宪法 IX：显式请求直接执行）。缺区域时明示使用包默认
            # 示例区域（不静默兜底）；Recipe（zone_intrusion.watch.v1）是路由依据。
            if not video_ids:
                raise api_error("invalid_input", 422, lang,
                                detail="video_ids（监测模式需要视频附件）")
            if len(video_ids) > 1:
                # 055 FR-004：单路确定性管线不得静默截取首段产「假完整」结论；
                # 多路明确返回 capability_gap（逐路提交或改统一勘查入口）。
                from ..i18n import strings as _i18n
                raise api_error(
                    "capability_gap", 422, lang,
                    detail_zh=_i18n.t("region.error.multi_video_single_mode", "zh", mode=mode),
                    detail_en=_i18n.t("region.error.multi_video_single_mode", "en", mode=mode),
                    details={"capability_gaps": [
                        {"mode": mode, "reason": "multi_video_single_source_pipeline"}],
                        "alternatives": ["auto", "analysis", "per-source submission"]},
                )
            video = repo.get_video(db, p.tenant_id, video_ids[0], p.user_id)
            if not video:
                raise api_error("not_found", 404, lang)
            from ..i18n import strings as i18n_strings
            from . import conversations as conversations_mod

            zones_body = body.get("zones")
            if isinstance(zones_body, list) and zones_body:
                zones = zones_body
                zone_note = ""
            else:
                zones = [{"name": "default_zone",
                          "polygon": [[940, 480], [1160, 480], [1160, 220], [940, 220]]}]
                zone_note = i18n_strings.t("zone.ack.zone_default", lang)
            task = repo.create_task(
                db, tenant_id=p.tenant_id, user_id=p.user_id, video_id=video["id"],
                mode="monitoring",
                concern=text or ("区域闯入监测" if lang == "zh" else "Zone intrusion monitoring"),
                pack="zone_intrusion", strictness="normal", lang=lang,
                model_source="", model_label="", model_profile_id="",
                model_fast="", model_strong="",
                params=json.dumps({"zones": zones}, ensure_ascii=False),
            )
            run_id = _record_flow_run(
                db, settings, tenant_id=p.tenant_id, user_id=p.user_id,
                conversation_id=conversation_id, task=task, mode="monitoring",
                video=video, lang=lang)
            app.state.runner.submit(task["id"])
            audit(request, "agent_chat_zone", p=p, target=task["id"],
                  detail=f"video={video['name']} zones={len(zones)} run={run_id}")
            turn = repo.add_message(
                db, conversation_id=conversation_id, tenant_id=p.tenant_id,
                user_id=p.user_id, role="assistant", kind="turn", text="",
                task_id=task["id"],
                payload={"video_name": video["name"], "mode": "monitoring",
                         "zone_note": zone_note, "run_id": run_id},
            )
            turn_msgs = conversations_mod.turn_messages(db, settings, turn, lang)
            for m in turn_msgs:
                m.setdefault("task_id", task["id"])
            if not (repo.get_conversation(db, p.tenant_id, p.user_id, conversation_id) or {}).get("title"):
                repo.touch_conversation(db, conversation_id, title=text[:40] or "Agent")
            else:
                repo.touch_conversation(db, conversation_id)
            return lang_response(request, {
                "conversation": {
                    "id": conversation_id,
                    "title": (repo.get_conversation(db, p.tenant_id, p.user_id,
                                                    conversation_id) or {}).get("title", ""),
                },
                "messages": [
                    {"id": user_msg["id"], "role": "user", "kind": user_msg["kind"],
                     "created_at": user_msg["created_at"], "text": text,
                     "payload": user_msg["payload"]},
                    *turn_msgs,
                ],
                "requested_mode": "monitoring",
                "executed_mode": "monitoring",
                "task_id": task["id"],
                "run_id": run_id,
            }, p, status=201)
        if async_requested:
            if not video_ids:
                raise api_error("invalid_input", 422, lang, detail="video_ids (async deep reasoning)")
            assistant = repo.add_message(
                db, conversation_id=conversation_id, tenant_id=p.tenant_id, user_id=p.user_id,
                role="assistant", kind="agent", text="已接受分析任务，正在等待取证。"
                if lang != "en" else "Analysis accepted; waiting for evidence collection.",
                payload={"execution_status": "queued", "requested_mode": "deep",
                         "executed_mode": "deep"})
            record = execution.accept(
                db, settings, tenant_id=p.tenant_id, user_id=p.user_id,
                conversation_id=conversation_id, assistant_message_id=assistant["id"],
                text=text, video_ids=video_ids,
                profile_id=str(body.get("model_profile_id") or ""), lang=lang)
            run_id = record["run_id"]
            assistant["payload"] = {**assistant["payload"], "run_id": run_id}
            repo.update_message(db, conversation_id=conversation_id, message_id=assistant["id"],
                                tenant_id=p.tenant_id, user_id=p.user_id, text=assistant["text"],
                                payload=assistant["payload"])
            if idem_key:
                idempotency.remember(db, tenant_id=p.tenant_id, user_id=p.user_id,
                                     key=idem_key, request_hash=request_hash, task_id=run_id)
            run = execution.run_view(db, p.tenant_id, p.user_id, run_id)
            response = lang_response(request, {
                "run_id": run_id, "run": run, "reasoning": run,
                "answer": {"message_id": assistant["id"], "status": "pending",
                           "text": {"zh": "已开始取证。", "en": "Evidence collection has started."}},
                "conversation": {"id": conversation_id, "title": text[:40] or "Agent"},
                "messages": [user_msg, assistant],
                "result": {"status": "queued", "run": record, "answer": None},
                "requested_mode": "deep", "executed_mode": "deep",
            }, p, status=202, headers={"Preference-Applied": "respond-async"})
            response.background = BackgroundTask(
                execution.execute, db, settings, box, tenant_id=p.tenant_id,
                user_id=p.user_id, run_id=run_id,
                runtime=getattr(app.state, "agent_runtime", None))
            audit(request, "agent_chat_async", p=p, target=run_id, detail="deep")
            return response
        if (
            prefer_async
            and bool(video_ids)
            and (mode in ("", "auto", "analysis"))
        ):
            run_id = gen_id("run_")
            # 受理即落运行记录：否则工作台在整轮运行期间都拿不到 run（404）。
            _accept_async_chat_run(
                db, settings, run_id=run_id, tenant_id=p.tenant_id, user_id=p.user_id,
                conversation_id=conversation_id, video_ids=video_ids,
                profile_id=str(body.get("model_profile_id") or ""), text=text,
            )
            recorder = ChatProgressRecorder(
                db,
                tenant_id=p.tenant_id,
                user_id=p.user_id,
                conversation_id=conversation_id,
                assistant_message_id="",
                run_id=run_id,
                requested_mode=mode or "auto",
                lang=lang,
                run_events_bus=app.state.run_events,
                video_count=len(video_ids),
            )
            assistant = repo.add_message(
                db,
                conversation_id=conversation_id,
                tenant_id=p.tenant_id,
                user_id=p.user_id,
                role="assistant",
                kind="agent",
                text=(
                    "Analyzing video and collecting evidence…"
                    if str(lang).lower().startswith("en")
                    else "正在分析视频画面并采集证据…"
                ),
                payload=recorder.initial_payload(),
            )
            recorder.bind_message(assistant["id"])
            if not (repo.get_conversation(db, p.tenant_id, p.user_id, conversation_id) or {}).get("title"):
                repo.touch_conversation(db, conversation_id, title=text[:40] or "Agent")
            else:
                repo.touch_conversation(db, conversation_id)
            response = lang_response(request, {
                "run_id": run_id,
                "execution_status": "running",
                "effort": effort_level,
                "effort_source": effort_source,
                "answer": {
                    "message_id": assistant["id"],
                    "status": "pending",
                    "text": {"zh": "正在分析视频画面并采集证据…", "en": "Analyzing video and collecting evidence…"},
                },
                "conversation": {
                    "id": conversation_id,
                    "title": (repo.get_conversation(db, p.tenant_id, p.user_id, conversation_id) or {}).get("title", "")
                             or (text[:40] or "Agent"),
                },
                "messages": [
                    {"id": user_msg["id"], "role": "user", "kind": user_msg["kind"],
                     "created_at": user_msg["created_at"], "text": text,
                     "payload": user_msg["payload"]},
                    assistant,
                ],
                "requested_mode": mode or "auto",
                "executed_mode": "investigation_session",
            }, p, status=202, headers={"Preference-Applied": "respond-async"})
            response.background = BackgroundTask(
                _finish_async_video_turn,
                db, settings, box, app,
                p=p,
                conversation_id=conversation_id,
                assistant_message_id=assistant["id"],
                user_msg_id=str(user_msg.get("id") or ""),
                text=text,
                lang=lang,
                video_ids=video_ids,
                image_base64=str(body.get("image_base64") or ""),
                context=dict(context),
                profile_id=str(body.get("model_profile_id") or ""),
                requested_ladder=str(body.get("ladder") or ""),
                requested_mode=mode or "auto",
                run_id=run_id,
                recorder=recorder,
            )
            audit(request, "agent_chat_async", p=p, target=run_id, detail=mode or "auto")
            return response
        # 025：A2 的"需要看画面"问题交给同一个 ReAct 取证环；失败由 core 回退确定性 A2。
        # 只有 agent 运行时开启时才提供回调，避免把"单次回答"误当成取证结果。
        # T098：investigation_only + 单视频超阈值 → 202 + 后台作业，不阻塞请求。
        deferred = _maybe_defer_chat_investigation(
            db, settings, box, p=p, conversation_id=conversation_id,
            video_ids=video_ids, text=text, lang=lang,
            profile_id=str(body.get("model_profile_id") or ""), user_msg=user_msg)
        if deferred is not None:
            job = deferred["job"]
            assistant = deferred["assistant"]
            response = lang_response(request, {
                "investigation_id": job["investigation_id"],
                "job_id": job["job_id"],
                "answer": {"message_id": assistant["id"], "status": "queued",
                           "text": assistant["text"]},
                "conversation": {"id": conversation_id, "title": text[:40] or "Agent"},
                "messages": [user_msg, assistant],
                "result": {"status": "queued",
                           "investigation_id": job["investigation_id"],
                           "job_id": job["job_id"]},
                "requested_mode": "investigation", "executed_mode": "investigation",
            }, p, status=202)
            response.background = BackgroundTask(
                _finish_chat_investigation, db, settings, box, p=p, job=job,
                assistant_message_id=assistant["id"], conversation_id=conversation_id,
                lang=lang, video_id=str(deferred["video"]["id"]),
                profile_id=str(body.get("model_profile_id") or ""), question=text)
            audit(request, "agent_chat_async", p=p, target=job["job_id"],
                  detail="investigation")
            return response

        try:
            result = await run_in_threadpool(
                _run_chat_turn_sync, db, settings, box, app,
                p=p, conversation_id=conversation_id, text=text, lang=lang,
                video_ids=video_ids,
                image_base64=str(body.get("image_base64") or ""),
                context=context,
                profile_id=str(body.get("model_profile_id") or ""),
                requested_ladder=str(body.get("ladder") or ""),
                user_msg_id=str(user_msg.get("id") or ""),
            )
        except Exception as exc:  # noqa: BLE001 - 统一映射为稳定错误码
            _error(api_error, exc, lang)
            raise
        payload, executed_mode, a4_label, dossier_summary = _build_chat_payload(
            result,
            requested_mode=mode or "auto",
            effort=effort_level,
            effort_source=effort_source,
        )
        answer = result.get("answer") or {}
        routing = result.get("routing") or {}
        investigation_id = str(result.get("investigation_id") or "")
        session_run_id = str(result.get("session_run_id") or "")
        _apply_region_summary(
            db, payload, tenant_id=p.tenant_id, user_id=p.user_id,
            video_ids=video_ids, investigation_id=investigation_id, lang=lang)
        stored = repo.add_message(
            db, conversation_id=conversation_id, tenant_id=p.tenant_id, user_id=p.user_id,
            role="assistant", kind="agent", text=_answer_text(answer, lang), payload=payload,
        )
        if not (repo.get_conversation(db, p.tenant_id, p.user_id, conversation_id) or {}).get("title"):
            repo.touch_conversation(db, conversation_id, title=text[:40] or "Agent")
        else:
            repo.touch_conversation(db, conversation_id)
        audit(request, "agent_chat", p=p, target=conversation_id,
              detail=f"level={result.get('ladder', {}).get('level')} "
                     f"status={result.get('status')} run={(result.get('run') or {}).get('run_id', '')}")
        run_id = (result.get("run") or {}).get("run_id", gen_id("run_"))
        _publish_chat_run_events(app.state.run_events, run_id, result)
        return lang_response(request, {
            "conversation": {
                "id": conversation_id,
                "title": (repo.get_conversation(db, p.tenant_id, p.user_id, conversation_id) or {}).get("title", ""),
            },
            "messages": [
                {"id": user_msg["id"], "role": "user", "kind": user_msg["kind"],
                 "created_at": user_msg["created_at"], "text": text,
                 "payload": user_msg["payload"]},
                {"id": stored["id"], "role": "assistant", "kind": "agent",
                 "created_at": stored["created_at"], "text": stored["text"],
                 "payload": stored["payload"]},
            ],
            "requested_mode": mode or "auto",
            "executed_mode": executed_mode,
            "effort": effort_level,
            "effort_source": effort_source,
            "investigation_id": investigation_id,
            "session_run_id": session_run_id,
            "dossier_summary": dossier_summary,
            "routing": routing,
            "dispatch_shadow": result.get("dispatch_shadow"),
            "result": result,
            **a4_label,
        }, p, status=201)

    # ------------------------------------------------------------------
    # Plans
    # ------------------------------------------------------------------
    @app.get("/api/agent/plans/{plan_id}")
    async def get_agent_plan(request: Request, plan_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        plan = planning.get_plan(db, p.tenant_id, p.user_id, plan_id)
        if not plan:
            raise api_error("not_found", 404, lang, detail="plan_id")
        return lang_response(request, {"plan": plan}, p)

    @app.post("/api/agent/plans/{plan_id}/confirm")
    async def confirm_agent_plan(request: Request, plan_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        body = await _body(request)
        token = str(body.get("token") or body.get("confirmation_token") or "")
        if not token:
            raise api_error("invalid_input", 422, lang, detail="token")
        existing = planning.get_plan(db, p.tenant_id, p.user_id, plan_id)
        if not existing:
            raise api_error("not_found", 404, lang, detail="plan_id")
        scope = existing.get("scope") or {}
        plan_scene: dict | None = None
        video_ids = [str(v) for v in (scope.get("video_ids") or []) if str(v)]
        if not video_ids:
            raise api_error("clarification_required", 200, lang, detail="video_ids")
        if existing.get("level") == "A3":
            # 执行前置校验必须在消耗确认令牌之前：模型没配置/没过多模态测试时，
            # 确认本身没有意义，计划应保持待确认而不是“已批准但立即失败”。
            snapshot, resolved = _model_snapshot(p, lang, str(body.get("model_profile_id") or ""))
            if not snapshot.configured:
                raise api_error("model_not_configured", 422, lang,
                                detail="configure a model profile before deep analysis")
            if not bool(getattr(resolved, "vision_ok", False)):
                raise api_error("model_not_verified", 422, lang,
                                detail="model profile has not passed the multimodal test")
            # 场景适配门禁（2026-11-01）：先把场景认清楚，再决定这个场景包能不能用。
            # 反例：铁路视频走 traffic 包，报告写成"机动车—行人近距冲突"。
            # 判定失败（没模型/没帧/解析不出）一律放行——"判不出来"不等于"不适用"。
            try:
                from ..agent import scene_guard

                guard_video = repo.get_video(db, p.tenant_id, video_ids[0], p.user_id)
                if guard_video:
                    probe = scene_guard.cached(settings, db, p.tenant_id, p.user_id, guard_video) \
                        or scene_guard.probe(settings, resolved, db, tenant_id=p.tenant_id,
                                             user_id=p.user_id, video=guard_video, lang=lang)
                    pack_id = str(existing.get("pack_id") or "traffic")
                    if probe and not scene_guard.fit(pack_id, probe["domain"]):
                        override = scene_guard.monitoring_reroute(
                            pack_id,
                            probe["domain"],
                            int((guard_video or {}).get("width") or 1280),
                            int((guard_video or {}).get("height") or 720),
                        )
                        if override is not None:
                            submit_override = override
                            reroute_note = f"scene={probe['domain']} pack=traffic->monitoring evidence={probe['evidence']}"
                        else:
                            # 043 T064：场景检查只形成知识/能力缺口，绝不返回固定的
                            # task.mode/pack 执行回退。确认令牌尚未消耗、任务尚未提交；
                            # 由同一 ReAct（或用户换匹配包）决定后续工具。
                            plan_scene = scene_guard.scene_context(
                                probe, pack_id=pack_id)
                            raise api_error(
                                "capability_gap", 422,
                                lang,
                                detail_zh=plan_scene["capability_gap"]["detail_zh"],
                                detail_en=plan_scene["capability_gap"]["detail_en"],
                                details={
                                    "scene_guard": plan_scene,
                                    "capability_gaps": [plan_scene["capability_gap"]],
                                    "alternatives": plan_scene["tool_context"]["candidate_packs"],
                                },
                            )
            except Exception as exc:  # noqa: BLE001
                # 门禁自身故障不得阻塞确认；只有能力缺口要向上抛。
                if type(exc).__name__ == "ApiError":
                    raise
        try:
            plan = planning.confirm_plan(
                db, tenant_id=p.tenant_id, user_id=p.user_id, plan_id=plan_id,
                token=token, secret=settings.media_secret())
        except Exception as exc:  # noqa: BLE001
            _error(api_error, exc, lang)
            raise
        if plan.get("level") == "A4":
            from ..agent import investigation

            scope = plan.get("scope") or {}
            query = str(scope.get("query") or "")
            child_runner = _multi_child_runner(
                p, lang=lang, query=query,
                profile_id=str(body.get("model_profile_id") or ""),
                conversation_id=str(plan.get("conversation_id") or ""))
            investigation_result = await run_in_threadpool(
                investigation.investigate, db, settings,
                tenant_id=p.tenant_id, user_id=p.user_id,
                video_ids=[str(v) for v in (scope.get("video_ids") or [])],
                query=query, lang=lang,
                time_range=scope.get("time_range") if isinstance(scope.get("time_range"), dict) else None,
                run_child=child_runner,
                executor_name=(investigation.EXECUTOR_AGENT_LOOP if child_runner else ""),
            )
            if (investigation_result.get("status") not in ("ok", "degraded")
                    or not investigation_result.get("child_views")):
                return lang_response(request, {
                    "plan": plan,
                    "execution": {
                        "status": "unavailable",
                        "code": "capability_unavailable",
                        "reason": investigation_result.get("reason") or "no_videos",
                        # T103/FR-076：失败也是一次 A4 执行，口径标注不能只在成功时给。
                        **{
                            key: investigation_result.get(key)
                            for key in ("execution_consistency",
                                        "execution_consistency_note")
                        },
                    },
                }, p)
            execution_status = ("completed"
                                if investigation_result.get("status") == "ok"
                                else "degraded")
            plan = {**plan, "status": execution_status, "updated_at": now_iso()}
            with db.tx() as cur:
                cur.execute(
                    "UPDATE agent_plans SET status = ?, plan_json = ?, updated_at = ?"
                    " WHERE plan_id = ? AND tenant_id = ? AND user_id = ?",
                    (execution_status,
                     json.dumps(plan, ensure_ascii=False, default=str), now_iso(),
                     plan_id, p.tenant_id, p.user_id),
                )
            run_record.patch(
                db, p.tenant_id, p.user_id, str(plan.get("run_id") or ""),
                plan=plan, status=execution_status)
            audit(request, "agent_plan_confirm", p=p, target=plan_id,
                  detail=f"A4 for-each {execution_status}")
            return lang_response(request, {
                "plan": plan,
                "execution": {"status": execution_status,
                              "dossier": investigation_result["dossier"],
                              "timeline": investigation_result["timeline"],
                              "children": investigation_result.get("child_views") or [],
                              "merge": investigation_result.get("merge"),
                              # T103/FR-076：A4 旁路的响应字段上再显式标一次（dossier 里也有）。
                              **{
                                  key: investigation_result.get(key)
                                  for key in ("execution_consistency",
                                              "execution_consistency_note")
                              }},
            }, p, status=202)
        submit_payload = {
            "video_id": video_ids[0],
            "mode": "analyze",
            "concern": str((plan.get("scope") or {}).get("query")
                           or plan.get("goal", {}).get("zh") or "")[:2000],
            "pack": str(plan.get("pack_id") or ""),
            "strictness": "normal",
            "lang": lang,
            "model_profile_id": str(body.get("model_profile_id") or ""),
        }
        submit_payload.update(locals().get("submit_override") or {})
        task, _video, meta = submit_task(request, p, submit_payload, lang)
        plan = {**plan, "status": "running", "task_id": task["id"], "updated_at": now_iso()}
        if plan_scene is not None:
            plan["scene_guard"] = plan_scene
        with db.tx() as cur:
            cur.execute(
                "UPDATE agent_plans SET status = 'running', plan_json = ?, updated_at = ?"
                " WHERE plan_id = ? AND tenant_id = ? AND user_id = ?",
                (json.dumps(plan, ensure_ascii=False, default=str), now_iso(),
                 plan_id, p.tenant_id, p.user_id),
            )
        # 报告/工作台按 task_id 反查这次 Agent turn；确认前记录里没有 task_id。
        run_record.patch(
            db, p.tenant_id, p.user_id, str(plan.get("run_id") or ""),
            plan=plan, status="running", task_id=task["id"],
            conversation_id=str(plan.get("conversation_id") or ""))
        # 复用已完成任务时（同视频同问题命中幂等），任务终态早于本 run 建立，
        # tasks._finish 的回调不会再触发一次；这里补一次同步，否则 run 永远停在 running。
        run_record.sync_task_status(
            db, tenant_id=p.tenant_id, user_id=p.user_id,
            task_id=str(task.get("id") or ""), status=str(task.get("status") or ""))
        audit(request, "agent_plan_confirm", p=p, target=plan_id,
              detail=f"task={task['id']}" + (f" {locals().get('reroute_note')}" if locals().get('reroute_note') else ""))
        app.state.run_events.publish(plan.get("run_id", ""), "run.confirmed",
                                     {"plan_id": plan_id, "task_id": task["id"]})
        return lang_response(request, {"plan": plan, "task": task, "meta": meta}, p, status=202)

    def _json_from_text(raw: str) -> dict:
        text = str(raw or "").strip()
        if text.startswith("```"):
            text = text.strip("`")
            if text.lower().startswith("json"):
                text = text[4:]
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            return {}
        try:
            value = json.loads(text[start:end + 1])
        except ValueError:
            return {}
        return value if isinstance(value, dict) else {}

    # ------------------------------------------------------------------
    # 技能包流程画布（spec 023）：读图 / 打补丁 / 自然语言改流程
    # ------------------------------------------------------------------
    def _recipe_or_404(recipe_id: str, lang: str):
        from ..agent.recipes import builtin as recipes_builtin

        for recipe in recipes_builtin.all_recipes():
            if recipe.recipe_id == recipe_id:
                return recipe
        raise api_error("not_found", 404, lang, detail="recipe_id")

    def _effective_recipe(recipe, tenant_id: str):
        from ..agent.recipes import overrides as recipe_overrides

        return recipe_overrides.load(Path(settings.var_dir), tenant_id, recipe)

    @app.get("/api/recipes")
    async def list_recipes(request: Request):
        p = principal_of(request)
        from ..agent.recipes import builtin as recipes_builtin
        from ..agent.recipes import graph as recipe_graph

        items = []
        for item in recipe_graph.list_recipes(recipes_builtin.all_recipes()):
            _effective, status = _effective_recipe(
                _recipe_or_404(item["recipe_id"], lang_of(request, p)), p.tenant_id)
            items.append({**item, "override": status})
        return lang_response(request, {"recipes": items}, p)

    @app.get("/api/recipes/{recipe_id}/graph")
    async def recipe_graph_view(request: Request, recipe_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        from ..agent.recipes import graph as recipe_graph

        base = _recipe_or_404(recipe_id, lang)
        effective, status = _effective_recipe(base, p.tenant_id)
        payload = recipe_graph.to_graph(effective, overridden=status == "applied")
        payload["meta"]["override_status"] = status
        return lang_response(request, payload, p)

    @app.post("/api/recipes/{recipe_id}/graph/apply")
    async def recipe_graph_apply(request: Request, recipe_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        body = await _body(request)
        from ..agent.recipes import graph as recipe_graph
        from ..agent.recipes import overrides as recipe_overrides
        from ..agent.recipes import patch as recipe_patch

        base = _recipe_or_404(recipe_id, lang)
        effective, _status = _effective_recipe(base, p.tenant_id)
        ops = body.get("ops")
        if not isinstance(ops, list) or not ops:
            raise api_error("invalid_input", 422, lang, detail="ops")
        try:
            patched = recipe_patch.apply_ops(effective, ops)
        except recipe_patch.PatchError as exc:
            raise api_error("invalid_patch", 422, lang,
                            detail_zh=exc.detail_zh, detail_en=exc.detail_en) from exc
        recipe_overrides.save(Path(settings.var_dir), p.tenant_id, patched)
        audit(request, "recipe_patch_applied", p=p, target=recipe_id,
              detail=f"ops={len(ops)}")
        payload = recipe_graph.to_graph(patched, overridden=True)
        payload["diff"] = recipe_patch.preview(effective, patched)
        return lang_response(request, payload, p)

    @app.delete("/api/recipes/{recipe_id}/override")
    async def recipe_graph_reset(request: Request, recipe_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        from ..agent.recipes import overrides as recipe_overrides

        _recipe_or_404(recipe_id, lang)
        removed = recipe_overrides.clear(Path(settings.var_dir), p.tenant_id, recipe_id)
        audit(request, "recipe_override_cleared", p=p, target=recipe_id,
              detail="cleared" if removed else "noop")
        return lang_response(request, {"cleared": removed}, p)

    @app.post("/api/recipes/{recipe_id}/graph/ask")
    async def recipe_graph_ask(request: Request, recipe_id: str):
        """自然语言 → 补丁（**只预览**，不落盘）。"""
        p = principal_of(request)
        lang = lang_of(request, p)
        body = await _body(request)
        text = str(body.get("text") or "").strip()
        if not text:
            raise api_error("invalid_input", 422, lang, detail="text")
        from ..agent.recipes import graph as recipe_graph
        from ..agent.recipes import patch as recipe_patch

        base = _recipe_or_404(recipe_id, lang)
        effective, _status = _effective_recipe(base, p.tenant_id)
        snapshot, resolved = _model_snapshot(p, lang, str(body.get("model_profile_id") or ""))
        if not snapshot.configured:
            raise api_error("model_not_configured", 422, lang,
                            detail="configure a model profile before editing by language")
        current = recipe_graph.to_graph(effective)
        brief = "\n".join(
            f'- id={n["id"]} use={n["use"]} needs={",".join(e["from"] for e in current["edges"] if e["to"] == n["id"]) or "无"}'
            f' when={n["when"] or "无"} label={n["label"]}'
            for n in current["nodes"])
        prompt = (
            "你在帮用户改一条视频分析流程（DAG）。只能输出 JSON：\n"
            '{"ops":[...],"summary":"一句话说明改了什么"}\n'
            "允许的 op：\n"
            '{"op":"rename","step_id":"...","label":"新的中文标题"}\n'
            '{"op":"set","step_id":"...","field":"when|checkpoint","value":...}\n'
            '{"op":"add","step":{"id":"小写字母数字下划线","use":"report.compose","needs":["已存在的id"],"params":{"label_zh":"标题"}}}\n'
            '{"op":"remove","step_id":"..."}\n'
            '{"op":"reorder","order":["全部步骤id，不重不漏"]}\n'
            f"当前步骤：\n{brief}\n"
            f"用户要求：{text[:800]}\n"
            "只输出 JSON，不要解释。"
        )
        client = LLMClient(
            Gateway(base_url=resolved.base_url, api_key=resolved.api_key,
                    source=resolved.source),
            RunConfig(lang=lang, timeout_s=45.0, max_retries=0,
                      fast_model=resolved.fast_model, strong_model=resolved.strong_model),
        )
        result = client.call_text([{"role": "user", "content": prompt}],
                                  model=resolved.fast_model, max_tokens=900, timeout=45.0)
        if not getattr(result, "ok", False):
            raise api_error("model_error", 503, lang,
                            detail=str(getattr(result, "error", ""))[:160])
        data = _json_from_text(str(getattr(result, "text", "") or ""))
        ops = data.get("ops") if isinstance(data, dict) else None
        if not isinstance(ops, list) or not ops:
            raise api_error("invalid_patch", 422, lang,
                            detail_zh="没听懂要改什么，请说得更具体（例如：把复核拆成两步）",
                            detail_en="Could not derive a patch from that sentence")
        try:
            patched = recipe_patch.apply_ops(effective, ops)
        except recipe_patch.PatchError as exc:
            raise api_error("invalid_patch", 422, lang,
                            detail_zh=f"按你说的改会破坏流程：{exc.detail_zh}",
                            detail_en=exc.detail_en) from exc
        return lang_response(request, {
            "ops": ops,
            "summary": str(data.get("summary") or "")[:200],
            "diff": recipe_patch.preview(effective, patched),
            "applied": False,
        }, p)

    # ------------------------------------------------------------------
    # Runs / SSE
    # ------------------------------------------------------------------
    @app.get("/api/agent/runs")
    async def list_agent_runs(request: Request):
        p = principal_of(request)
        limit = int(request.query_params.get("limit") or 50)
        return lang_response(request, {"runs": run_record.list_runs(
            db, p.tenant_id, p.user_id, limit=limit)}, p)

    @app.get("/api/agent/tasks/{task_id}/run")
    async def get_task_agent_run(request: Request, task_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        if not repo.get_task(db, p.tenant_id, task_id, p.user_id):
            raise api_error("not_found", 404, lang, detail="task_id")
        record = run_record.latest_for_task(db, p.tenant_id, p.user_id, task_id)
        if not record:
            raise api_error("not_found", 404, lang, detail="run")
        return lang_response(request, {"run": record}, p)

    @app.get("/api/agent/runs/{run_id}")
    async def get_agent_run(request: Request, run_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        record = run_record.get(db, p.tenant_id, p.user_id, run_id)
        if not record:
            raise api_error("not_found", 404, lang, detail="run_id")
        return lang_response(request, {"run": record,
                                      "reasoning_run": execution.run_view(
                                          db, p.tenant_id, p.user_id, run_id)}, p)

    @app.get("/api/agent/runs/{run_id}/events")
    async def stream_agent_run(request: Request, run_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        if not run_record.get(db, p.tenant_id, p.user_id, run_id):
            raise api_error("not_found", 404, lang, detail="run_id")
        try:
            after = max(int(request.headers.get("Last-Event-ID") or 0),
                        int(request.query_params.get("after_seq") or request.query_params.get("after") or 0))
        except ValueError:
            after = 0
        after = max(0, after)
        persistent = bool(run_record.compat_events(db, p.tenant_id, p.user_id, run_id, limit=1))
        accept = str(request.headers.get("Accept") or "")
        # 只有客户端**明确要 SSE**时才开流；否则一律回 JSON 快照。
        # 反例（2026-11-01 修）：浏览器 fetch 默认 Accept: */*，若走到流分支，
        # 一个没有持久事件的 run 会拿到永不结束的 SSE，前端 Promise.all 永远不 resolve，
        # 表现就是"推理工作台打不开/空白"。
        if "text/event-stream" not in accept:
            if not persistent:
                return lang_response(request, {"run_id": run_id, "items": [], "next_after_seq": after,
                                               "execution_status": "legacy", "terminal": True}, p)
            limit = max(1, min(int(request.query_params.get("limit") or 200), 500))
            items = run_record.compat_events(db, p.tenant_id, p.user_id, run_id,
                                           after_seq=after, limit=limit)
            view = execution.run_view(db, p.tenant_id, p.user_id, run_id) or {}
            return lang_response(request, {
                "run_id": run_id, "items": items,
                "next_after_seq": max([after, *[int(item["seq"]) for item in items]]),
                "execution_status": view.get("execution_status") or "unknown",
                "terminal": view.get("execution_status") in execution.TERMINAL,
            }, p)

        async def generate():
            if persistent:
                cursor = after
                while not await request.is_disconnected():
                    events = run_record.compat_events(
                        db, p.tenant_id, p.user_id, run_id, after_seq=cursor)
                    if not events:
                        yield ": heartbeat\n\n"
                        await asyncio.sleep(5)
                        continue
                    for event in events:
                        cursor = max(cursor, int(event["seq"]))
                        yield sse_format(event)
                        if event["type"] in {"run_cancelled", "run_completed", "run_degraded", "run_failed"}:
                            return
                    await asyncio.sleep(0.2)
            else:
                async for event in app.state.run_events.stream(run_id, after_seq=after):
                    if await request.is_disconnected():
                        break
                    yield sse_format(event)

        return StreamingResponse(generate(), media_type="text/event-stream", headers={
            "Cache-Control": "no-store", "X-Accel-Buffering": "no",
        })

    @app.get("/api/agent/runs/{run_id}/plan")
    async def get_reasoning_plan(request: Request, run_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        plan = execution.plan_view(db, p.tenant_id, p.user_id, run_id,
                                   str(request.query_params.get("plan_version") or ""))
        if not plan:
            raise api_error("not_found", 404, lang, detail="run_id or plan_version")
        return lang_response(request, {"plan": plan}, p)

    @app.get("/api/agent/runs/{run_id}/snapshots")
    async def get_reasoning_snapshots(request: Request, run_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        if not run_record.get(db, p.tenant_id, p.user_id, run_id):
            raise api_error("not_found", 404, lang, detail="run_id")
        return lang_response(request, {"run_id": run_id, "items": execution.list_snapshots(
            db, p.tenant_id, p.user_id, run_id)}, p)

    @app.get("/api/agent/runs/{run_id}/answers/{version}")
    async def get_reasoning_answer(request: Request, run_id: str, version: int):
        p = principal_of(request)
        lang = lang_of(request, p)
        snapshot = execution.latest_snapshot(db, p.tenant_id, p.user_id, run_id, version)
        if not snapshot:
            raise api_error("not_found", 404, lang, detail="answer_version")
        return lang_response(request, {"snapshot": snapshot}, p)

    @app.post("/api/agent/runs/{run_id}/cancel")
    async def cancel_reasoning_run(request: Request, run_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        record = run_record.get(db, p.tenant_id, p.user_id, run_id)
        if not record:
            raise api_error("not_found", 404, lang, detail="run_id")
        status = str((record.get("plan") or {}).get("status") or "")
        if status in {"completed", "degraded", "failed"}:
            raise api_error("run_not_cancellable", 409, lang, detail=status)
        key = str(request.headers.get("Idempotency-Key") or "")
        request_hash = hashlib.sha256(f"cancel:{run_id}".encode()).hexdigest()
        if key:
            problem = idempotency.key_problem(key)
            if problem:
                raise api_error("invalid_input", 422, lang, detail=problem)
            previous = idempotency.lookup(db, tenant_id=p.tenant_id, user_id=p.user_id, key=key)
            if previous:
                if previous["request_hash"] != request_hash:
                    raise api_error("idempotency_conflict", 409, lang, detail="Idempotency-Key")
                return lang_response(request, {"run": execution.run_view(
                    db, p.tenant_id, p.user_id, run_id), "idempotent_replay": True}, p)
        updated = execution.cancel(db, tenant_id=p.tenant_id, user_id=p.user_id, run_id=run_id)
        if key:
            idempotency.remember(db, tenant_id=p.tenant_id, user_id=p.user_id, key=key,
                                 request_hash=request_hash, task_id=run_id)
        audit(request, "reasoning_cancel", p=p, target=run_id, detail=status)
        return lang_response(request, {"run": execution.run_view(
            db, p.tenant_id, p.user_id, run_id), "record": updated}, p, status=202)

    @app.post("/api/agent/runs/{run_id}/corrections")
    async def correct_reasoning_run(request: Request, run_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        body = await _body(request)
        key = str(request.headers.get("Idempotency-Key") or "")
        request_hash = hashlib.sha256(json.dumps({"run_id": run_id, "body": body},
                                                   ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        if key:
            problem = idempotency.key_problem(key)
            if problem:
                raise api_error("invalid_input", 422, lang, detail=problem)
            previous = idempotency.lookup(db, tenant_id=p.tenant_id, user_id=p.user_id, key=key)
            if previous:
                if previous["request_hash"] != request_hash:
                    raise api_error("idempotency_conflict", 409, lang, detail="Idempotency-Key")
                row = db.one("SELECT correction_json FROM reasoning_corrections WHERE correction_id = ?"
                             " AND tenant_id = ? AND user_id = ?", (previous["task_id"], p.tenant_id, p.user_id))
                if row:
                    return lang_response(request, {"correction": json.loads(dict(row)["correction_json"]),
                                                   "idempotent_replay": True}, p, status=202)
        try:
            created = execution.create_correction(db, settings, tenant_id=p.tenant_id,
                                                  user_id=p.user_id, run_id=run_id, body=body)
        except ValueError as exc:
            if str(exc) == "plan_changed":
                raise api_error("plan_changed", 409, lang, detail="expected_plan_version") from exc
            raise api_error("invalid_input", 422, lang, detail=str(exc)) from exc
        if not created:
            raise api_error("not_found", 404, lang, detail="run_id")
        target, correction = created
        target_id = target["run_id"]
        if key:
            idempotency.remember(db, tenant_id=p.tenant_id, user_id=p.user_id, key=key,
                                 request_hash=request_hash, task_id=correction["correction_id"])
        response = lang_response(request, {"correction": correction, "run": execution.run_view(
            db, p.tenant_id, p.user_id, target_id)}, p, status=202)
        response.background = BackgroundTask(execution.execute, db, settings, box,
                                             tenant_id=p.tenant_id, user_id=p.user_id, run_id=target_id)
        audit(request, "reasoning_correction", p=p, target=target_id,
              detail=f"source={run_id} correction={correction['correction_id']}")
        return response

    @app.get("/api/agent/runs/{run_id}/artifacts")
    async def list_reasoning_artifacts(request: Request, run_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        if not run_record.get(db, p.tenant_id, p.user_id, run_id):
            raise api_error("not_found", 404, lang, detail="run_id")
        return lang_response(request, {"items": review.list_artifacts(
            db, p.tenant_id, p.user_id, run_id)}, p)

    @app.get("/api/agent/artifacts/{artifact_id}")
    async def get_reasoning_artifact(request: Request, artifact_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        raw_version = request.query_params.get("artifact_version")
        item = review.get_artifact(db, p.tenant_id, p.user_id, artifact_id,
                                   int(raw_version) if raw_version else None)
        if not item:
            raise api_error("not_found", 404, lang, detail="artifact_id")
        return lang_response(request, {"artifact": item}, p)

    @app.get("/api/agent/artifacts/{artifact_id}/content")
    async def get_reasoning_artifact_content(request: Request, artifact_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        item = review.get_artifact(db, p.tenant_id, p.user_id, artifact_id)
        raw_version = request.query_params.get("artifact_version")
        version = int(raw_version) if raw_version else int((item or {}).get("artifact_version") or 0)
        content = review.artifact_content(db, p.tenant_id, p.user_id, artifact_id, version)
        if not item or not content:
            raise api_error("not_found", 404, lang, detail="artifact_id")
        return JSONResponse(content, headers={"Cache-Control": "no-store"})

    @app.post("/api/agent/runs/{run_id}/reports")
    async def create_reasoning_report(request: Request, run_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        body = await _body(request)
        key = str(request.headers.get("Idempotency-Key") or "")
        request_hash = hashlib.sha256(json.dumps({"run_id": run_id, "body": body},
                                                   ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        if key:
            previous = idempotency.lookup(db, tenant_id=p.tenant_id, user_id=p.user_id, key=key)
            if previous:
                if previous["request_hash"] != request_hash:
                    raise api_error("idempotency_conflict", 409, lang, detail="Idempotency-Key")
                row = db.one("SELECT report_id FROM reasoning_reports WHERE report_run_id = ?"
                             " AND tenant_id = ? AND user_id = ?", (previous["task_id"], p.tenant_id, p.user_id))
                if row:
                    return lang_response(request, {"report": review.get_report(
                        db, p.tenant_id, p.user_id, dict(row)["report_id"]), "idempotent_replay": True}, p, status=202)
        try:
            report = review.create_report(db, settings, tenant_id=p.tenant_id,
                                          user_id=p.user_id, run_id=run_id, body=body)
        except LookupError as exc:
            raise api_error("not_found", 404, lang, detail="run_id") from exc
        except ValueError as exc:
            code = str(exc) if str(exc) in {"report_changed", "report_source_invalid"} else "report_unpublishable"
            raise api_error(code, 409 if code == "report_changed" else 422, lang) from exc
        if key:
            row = db.one("SELECT report_run_id FROM reasoning_reports WHERE report_id = ? AND report_version = ?",
                         (report["report_id"], report["report_version"]))
            idempotency.remember(db, tenant_id=p.tenant_id, user_id=p.user_id, key=key,
                                 request_hash=request_hash, task_id=dict(row)["report_run_id"])
        return lang_response(request, {"report": report, "execution_status": "completed"}, p, status=202)

    @app.get("/api/agent/reports/{report_id}")
    async def get_reasoning_report(request: Request, report_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        raw_version = request.query_params.get("report_version")
        report = review.get_report(db, p.tenant_id, p.user_id, report_id,
                                   int(raw_version) if raw_version else None)
        if not report:
            raise api_error("not_found", 404, lang, detail="report_id")
        return lang_response(request, {"report": report}, p)

    @app.post("/api/agent/runs/{run_id}/feedback")
    async def create_reasoning_feedback(request: Request, run_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        body = await _body(request)
        key = str(request.headers.get("Idempotency-Key") or "")
        request_hash = hashlib.sha256(json.dumps({"run_id": run_id, "body": body},
                                                   ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        if key:
            previous = idempotency.lookup(db, tenant_id=p.tenant_id, user_id=p.user_id, key=key)
            if previous:
                if previous["request_hash"] != request_hash:
                    raise api_error("idempotency_conflict", 409, lang, detail="Idempotency-Key")
                row = db.one("SELECT feedback_id, status, created_at FROM reasoning_feedback"
                             " WHERE feedback_id = ? AND tenant_id = ? AND user_id = ?",
                             (previous["task_id"], p.tenant_id, p.user_id))
                if row:
                    return lang_response(request, {"feedback": dict(row), "idempotent_replay": True}, p, status=201)
        try:
            feedback = review.record_feedback(db, tenant_id=p.tenant_id, user_id=p.user_id,
                                              run_id=run_id, body=body)
        except LookupError as exc:
            raise api_error("not_found", 404, lang, detail="run_id") from exc
        except ValueError as exc:
            raise api_error("feedback_target_invalid", 422, lang) from exc
        if key:
            idempotency.remember(db, tenant_id=p.tenant_id, user_id=p.user_id, key=key,
                                 request_hash=request_hash, task_id=feedback["feedback_id"])
        return lang_response(request, {"feedback": {k: feedback[k] for k in
                                      ("feedback_id", "review_status", "created_at")}}, p, status=201)

    @app.get("/api/agent/improvements/releases")
    async def list_improvement_releases(request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        if str((p.user or {}).get("role") or "") not in {"platform_admin", "admin", "owner"}:
            raise api_error("forbidden", 403, lang)
        return lang_response(request, {"items": review.list_releases(db, tenant_id=p.tenant_id)}, p)

    @app.get("/api/agent/improvements/releases/{release_id}")
    async def get_improvement_release(request: Request, release_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        if str((p.user or {}).get("role") or "") not in {"platform_admin", "admin", "owner"}:
            raise api_error("forbidden", 403, lang)
        rel = review.get_release(db, tenant_id=p.tenant_id, release_id=release_id)
        if not rel:
            raise api_error("not_found", 404, lang, detail="release_id")
        return lang_response(request, {"release": rel}, p)

    @app.post("/api/agent/improvements/releases")
    async def create_improvement_release(request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        if str((p.user or {}).get("role") or "") not in {"platform_admin", "admin", "owner"}:
            raise api_error("forbidden", 403, lang)
        try:
            release = review.create_release(db, tenant_id=p.tenant_id, user_id=p.user_id,
                                            body=await _body(request))
        except ValueError as exc:
            raise api_error("improvement_release_gate_failed", 409, lang) from exc
        audit(request, "improvement_release", p=p, target=release["release_id"],
              detail=f"rollout={release['rollout_percent']}")
        return lang_response(request, {"release": release}, p, status=201)

    @app.post("/api/agent/improvements/releases/{release_id}/rollout")
    async def rollout_improvement_release(request: Request, release_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        if str((p.user or {}).get("role") or "") not in {"platform_admin", "admin", "owner"}:
            raise api_error("forbidden", 403, lang)
        try:
            release = review.update_release_rollout(
                db, tenant_id=p.tenant_id, user_id=p.user_id, release_id=release_id,
                body=await _body(request))
        except LookupError as exc:
            raise api_error("not_found", 404, lang, detail="release_id") from exc
        except ValueError as exc:
            raise api_error("improvement_release_gate_failed", 409, lang) from exc
        audit(request, "improvement_release_rollout", p=p, target=release_id,
              detail=f"status={release['status']} rollout={release['rollout_percent']}")
        return lang_response(request, {"release": release}, p)

    @app.post("/api/agent/improvements/releases/{release_id}/rollback")
    async def rollback_improvement_release(request: Request, release_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        if str((p.user or {}).get("role") or "") not in {"platform_admin", "admin", "owner"}:
            raise api_error("forbidden", 403, lang)
        body = await _body(request)
        try:
            release = review.rollback_release(
                db, tenant_id=p.tenant_id, user_id=p.user_id, release_id=release_id,
                reason=str(body.get("reason") or "manual_rollback"))
        except LookupError as exc:
            raise api_error("not_found", 404, lang, detail="release_id") from exc
        except ValueError as exc:
            raise api_error("improvement_release_gate_failed", 409, lang) from exc
        audit(request, "improvement_release_rollback", p=p, target=release_id,
              detail=f"active={release['active_version']}")
        return lang_response(request, {"release": release}, p)

    # ------------------------------------------------------------------
    # Capabilities / packs / recipes
    # ------------------------------------------------------------------
    @app.get("/api/agent/memory/search")
    async def agent_memory_search(request: Request):
        """跨视频记忆检索（T104）：只读、租户+属主收窄、缺 embedder 显式降级。"""
        p = principal_of(request)
        lang_of(request, p)
        from ..agent import memory_recall

        raw_kinds = str(request.query_params.get("kinds") or "")
        kinds = [item.strip() for item in raw_kinds.split(",") if item.strip()] or None
        try:
            limit = int(request.query_params.get("limit") or 5)
        except ValueError:
            limit = 5
        result = memory_recall.recall(
            db, tenant_id=p.tenant_id, user_id=p.user_id,
            query=str(request.query_params.get("q") or ""), kinds=kinds,
            limit=limit, video_id=str(request.query_params.get("video_id") or ""),
            settings=settings)
        return lang_response(request, result, p)

    @app.post("/api/agent/memory/withdraw")
    async def agent_memory_withdraw(request: Request):
        """撤回一条记忆并传播到报告（T118）：ledger + 结构化报告 + 任务报告标记。"""
        p = principal_of(request)
        lang = lang_of(request, p)
        body = await _body(request)
        kind = str(body.get("kind") or "").strip()
        record_id = str(body.get("record_id") or "").strip()
        if not record_id:
            raise api_error("record_id_required", 422, lang, detail="record_id")
        from ..platform import memory_withdraw

        try:
            if not memory_withdraw.record_exists(
                db, tenant_id=p.tenant_id, user_id=p.user_id, kind=kind, record_id=record_id,
            ):
                request.state.request_id = "memory_withdraw_not_found"
                raise api_error("not_found", 404, lang, detail="record_id")
            out = memory_withdraw.withdraw_and_propagate(
                db, settings, tenant_id=p.tenant_id, user_id=p.user_id,
                kind=kind, record_id=record_id, reason=str(body.get("reason") or ""))
        except ValueError as exc:
            raise api_error(str(exc) or "invalid_withdrawal", 422, lang) from exc
        audit(request, "memory_withdraw", p=p, target=f"{kind}:{record_id}",
              detail=f"already={out.get('already')} "
                     f"reports={len((out.get('propagation') or {}).get('reasoning_reports') or [])} "
                     f"tasks={len((out.get('propagation') or {}).get('task_reports') or [])}")
        return lang_response(request, out, p)

    @app.get("/api/agent/capabilities")
    async def agent_capabilities(request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        snapshot, _resolved = _model_snapshot(p, lang, str(request.query_params.get("profile_id") or ""))
        registry = build_registry(settings, model=snapshot, db=db, tenant_id=p.tenant_id)
        from ..platform import profiles

        profile = profiles.active(settings)
        payload = registry.capabilities_payload(deployment=profile["kind"])
        payload["deployment_profile"] = profile
        payload["registry_version"] = "capability-registry@1"
        return lang_response(request, payload, p)

    @app.get("/api/agent/deployment")
    async def agent_deployment(request: Request):
        p = principal_of(request)
        from ..platform import profiles

        return lang_response(request, {
            "profile": profiles.active(settings),
            "profiles": profiles.catalog(repo_root=getattr(settings, "repo_root", None)),
        }, p)

    @app.post("/api/agent/edge/merge")
    async def edge_merge(request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        body = await _body(request)
        observations = body.get("observations")
        if not isinstance(observations, list) or not observations:
            raise api_error("invalid_input", 422, lang, detail="observations")
        if len(observations) > 500:
            raise api_error("invalid_input", 422, lang, detail="at most 500 observations per batch")
        from ..platform import edge

        result = edge.merge_batch(db, tenant_id=p.tenant_id, user_id=p.user_id,
                                  observations=observations)
        audit(request, "edge_merge", p=p, detail=(
            f"accepted={result['accepted']} conflicts={result['conflicts']} "
            f"rejected={len(result['rejected'])}"))
        return lang_response(request, result, p)

    @app.post("/api/agent/edge/outbox")
    async def edge_outbox_enqueue(request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        body = await _body(request)
        observations = body.get("observations")
        if not isinstance(observations, list) or not observations:
            raise api_error("invalid_input", 422, lang, detail="observations")
        from ..platform import edge

        result = edge.enqueue_offline(db, tenant_id=p.tenant_id,
                                      user_id=p.user_id, observations=observations)
        return lang_response(request, result, p, status=201)

    @app.post("/api/agent/edge/sync")
    async def edge_sync(request: Request):
        p = principal_of(request)
        from ..platform import edge

        result = edge.sync_pending(db, tenant_id=p.tenant_id, user_id=p.user_id,
                                   limit=int(request.query_params.get("limit") or 10))
        audit(request, "edge_sync", p=p,
              detail=f"synced={result['synced']} failed={result['failed']}")
        return lang_response(request, result, p)

    @app.get("/api/agent/edge/status")
    async def edge_status(request: Request):
        p = principal_of(request)
        from ..platform import edge

        return lang_response(request, {
            "outbox": edge.outbox_status(db, p.tenant_id, p.user_id),
            "conflicts": edge.edge_status(db, p.tenant_id),
        }, p)

    @app.get("/api/agent/edge/conflicts")
    async def edge_conflicts(request: Request):
        p = principal_of(request)
        from ..platform import edge

        return lang_response(request, {
            "conflicts": edge.list_conflicts(
                db, p.tenant_id, p.user_id,
                limit=int(request.query_params.get("limit") or 100)),
            "status": edge.edge_status(db, p.tenant_id),
        }, p)

    @app.post("/api/agent/edge/conflicts/{conflict_id}/resolve")
    async def resolve_edge_conflict(request: Request, conflict_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        body = await _body(request)
        from ..platform import edge

        item = edge.resolve_conflict(
            db, p.tenant_id, p.user_id, conflict_id,
            note=str(body.get("note") or ""))
        if not item:
            raise api_error("not_found", 404, lang, detail="conflict_id")
        audit(request, "edge_conflict_resolve", p=p, target=conflict_id)
        return lang_response(request, {"conflict": item}, p)

    @app.get("/api/agent/packs")
    async def agent_packs(request: Request):
        p = principal_of(request)
        return lang_response(request, {
            "packs": pack_loader.pack_catalog(db, tenant_id=p.tenant_id),
            "deployment_profile": str(getattr(settings, "deployment_profile", "on_prem")),
            "note": {
                "zh": "draft 包只能 dry-run，不能宣称真实识别能力。",
                "en": "draft packs may be dry-run only; do not claim real detection quality.",
            },
        }, p)

    @app.get("/api/agent/packs/{pack_id}")
    async def agent_pack(request: Request, pack_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        try:
            manifest = pack_loader.resolve(db, pack_id, tenant_id=p.tenant_id)
        except pack_loader.PackError as exc:
            raise api_error("not_found", 404, lang, detail=exc.detail or exc.code)
        return lang_response(request, {
            "pack": manifest.model_dump(mode="json", exclude_none=True),
            "recipes": [r.model_dump(mode="json", exclude_none=True)
                        for r in recipes_builtin.recipes_for(pack_id)],
        }, p)

    @app.get("/api/agent/packs/{pack_id}/benchmark")
    async def get_benchmark(request: Request, pack_id: str):
        p = principal_of(request)
        return lang_response(request, {
            "cards": pack_loader.list_benchmark_cards(db, pack_id=pack_id)}, p)

    @app.post("/api/agent/packs/{pack_id}/benchmark")
    async def publish_benchmark(request: Request, pack_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        body = await _body(request)
        try:
            card = pack_loader.publish_benchmark_card(
                db, pack_id=pack_id, version=str(body.get("version") or ""),
                dataset=str(body.get("dataset") or ""),
                sample_size=int(body.get("sample_size") or 0),
                metrics=body.get("metrics") if isinstance(body.get("metrics"), dict) else {},
                maturity=str(body.get("maturity") or "draft"),
                known_limitations=[str(x) for x in body.get("known_limitations") or []])
        except pack_loader.PackError as exc:
            raise api_error("invalid_input", 422, lang, detail=exc.detail or exc.code)
        audit(request, "pack_benchmark_publish", p=p, target=pack_id,
              detail=f"{card.get('version')} n={card.get('sample_size')}")
        return lang_response(request, {"card": card}, p, status=201)

    @app.post("/api/agent/packs/{pack_id}/promote")
    async def promote_pack(request: Request, pack_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        body = await _body(request)
        try:
            item = pack_loader.promote(
                db, pack_id=pack_id, tenant_id=p.tenant_id,
                version=str(body.get("version") or ""),
                target=str(body.get("target") or "shadow"))
        except pack_loader.PackError as exc:
            raise api_error("invalid_input", 422, lang, detail=exc.detail or exc.code)
        audit(request, "pack_promote", p=p, target=pack_id,
              detail=f"-> {item.get('maturity')}")
        return lang_response(request, {"pack": item}, p)

    @app.post("/api/agent/packs/{pack_id}/rollback")
    async def rollback_pack(request: Request, pack_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        body = await _body(request)
        try:
            item = pack_loader.rollback(
                db, pack_id=pack_id, tenant_id=p.tenant_id,
                to_version=str(body.get("to_version") or ""))
        except pack_loader.PackError as exc:
            raise api_error("invalid_input", 422, lang, detail=exc.detail or exc.code)
        audit(request, "pack_rollback", p=p, target=pack_id,
              detail=f"-> {item.get('version')}")
        return lang_response(request, {"pack": item}, p)

    @app.post("/api/agent/packs/{pack_id}/rollout")
    async def rollout_pack(request: Request, pack_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        body = await _body(request)
        try:
            item = pack_loader.set_rollout(
                db, pack_id=pack_id, tenant_id=p.tenant_id,
                version=str(body.get("version") or ""),
                percent=int(body.get("percent") or 0),
                channel=str(body.get("channel") or "canary"))
        except (pack_loader.PackError, ValueError) as exc:
            raise api_error("invalid_input", 422, lang,
                            detail=getattr(exc, "detail", "") or str(exc))
        audit(request, "pack_rollout", p=p, target=pack_id,
              detail=f"{item['version']} {item['channel']} {item['rollout_percent']}%")
        return lang_response(request, {"rollout": item}, p)

    @app.post("/api/agent/packs/{pack_id}/dry-run")
    async def dry_run_pack(request: Request, pack_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        body = await _body(request)
        manifest = pack_loader.resolve(db, pack_id, tenant_id=p.tenant_id)
        recipe_id = str(body.get("recipe_id") or "")
        candidates = recipes_builtin.recipes_for(pack_id)
        recipe = (next((r for r in candidates if r.recipe_id == recipe_id), None)
                  if recipe_id else (candidates[0] if candidates else None))
        if recipe is None:
            raise api_error("not_found", 404, lang, detail="recipe_id")
        return lang_response(request, pack_loader.dry_run(manifest, recipe), p)

    @app.get("/api/agent/extensions")
    async def list_extensions(request: Request):
        p = principal_of(request)
        from ..capabilities import extensions

        return lang_response(request, {"extensions": extensions.list_extensions(
            db, p.tenant_id,
            kind=str(request.query_params.get("kind") or ""),
            enabled_only=str(request.query_params.get("enabled") or "") in ("1", "true"))}, p)

    @app.post("/api/agent/extensions")
    async def register_extension(request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        body = await _body(request)
        from ..capabilities import extensions

        try:
            item = extensions.register(
                db, tenant_id=p.tenant_id,
                extension_id=str(body.get("extension_id") or ""),
                kind=str(body.get("kind") or ""),
                name_zh=str(body.get("name_zh") or ""),
                name_en=str(body.get("name_en") or ""),
                version=str(body.get("version") or ""),
                entrypoint=str(body.get("entrypoint") or ""),
                maturity=str(body.get("maturity") or "draft"),
                evaluation=body.get("evaluation") if isinstance(body.get("evaluation"), dict) else {},
                enabled=bool(body.get("enabled", True)),
                superseded_by=str(body.get("superseded_by") or ""))
        except extensions.ExtensionError as exc:
            raise api_error("invalid_input", 422, lang, detail=exc.detail or exc.code)
        return lang_response(request, {"extension": item}, p, status=201)

    @app.patch("/api/agent/extensions/{extension_id}")
    async def toggle_extension(request: Request, extension_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        body = await _body(request)
        from ..capabilities import extensions

        try:
            item = extensions.set_enabled(
                db, p.tenant_id, extension_id, bool(body.get("enabled", True)))
        except extensions.ExtensionError as exc:
            raise api_error("not_found", 404, lang, detail=exc.detail or exc.code)
        return lang_response(request, {"extension": item}, p)

    @app.get("/api/agent/recipes")
    async def agent_recipes(request: Request):
        p = principal_of(request)
        pack_id = str(request.query_params.get("pack") or "")
        recipes = (recipes_builtin.recipes_for(pack_id) if pack_id
                   else recipes_builtin.all_recipes())
        return lang_response(request, {
            "recipes": [r.model_dump(mode="json", exclude_none=True) for r in recipes],
        }, p)

    # ------------------------------------------------------------------
    # Evidence / claims
    # ------------------------------------------------------------------
    @app.get("/api/evidence")
    async def list_evidence(request: Request):
        p = principal_of(request)
        rows = evidence_store.list_observations(
            db, p.tenant_id, p.user_id,
            run_id=str(request.query_params.get("run_id") or ""),
            task_id=str(request.query_params.get("task_id") or ""),
            video_id=str(request.query_params.get("video_id") or ""),
            limit=int(request.query_params.get("limit") or 200))
        return lang_response(request, {"observations": rows}, p)

    @app.get("/api/evidence/{observation_id}")
    async def get_evidence(request: Request, observation_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        obs = evidence_store.get_observation(db, p.tenant_id, p.user_id, observation_id)
        if not obs:
            raise api_error("not_found", 404, lang, detail="observation_id")
        return lang_response(request, {"observation": obs}, p)

    @app.get("/api/agent/observations/{observation_id}/frame")
    async def get_observation_frame(request: Request, observation_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        obs = evidence_store.get_observation(db, p.tenant_id, p.user_id, observation_id)
        if not obs:
            raise api_error("not_found", 404, lang, detail="observation_id")
        video_id = str(obs.get("video_id") or "")
        if not video_id:
            source_id = str((obs.get("source") or {}).get("id") or "")
            if ":" in source_id:
                video_id = source_id.split(":", 1)[0]
        video = repo.get_video(db, p.tenant_id, video_id, p.user_id) if video_id else None
        if video_id and not video:
            raise api_error("not_found", 404, lang, detail="video_id")
        attrs = (obs.get("content") or {}).get("attributes") or {}
        run_id = str(obs.get("run_id") or attrs.get("run_id") or "obs")
        frame_name = Path(str(attrs.get("frame_name") or f"{observation_id}.jpg")).name
        frame_dir = Path(settings.var_dir) / "agent_runs" / run_id / "frames"
        path = frame_dir / frame_name
        if not path.is_file() and video and video.get("rel_path"):
            src = Path(settings.var_dir) / str(video["rel_path"])
            t_s = float((obs.get("time") or {}).get("start_s") or 0.0)
            if src.is_file() and t_s >= 0.0:
                try:
                    import subprocess as _sp

                    frame_dir.mkdir(parents=True, exist_ok=True)
                    await run_in_threadpool(
                        _sp.run,
                        ["ffmpeg", "-y", "-v", "error", "-ss", f"{max(0.0, t_s):.3f}",
                         "-i", str(src), "-frames:v", "1", "-vf", "scale=640:-2",
                         "-q:v", "3", str(path)],
                        check=False,
                    )
                except Exception:  # noqa: BLE001
                    pass
        if not path.is_file():
            raise api_error("not_found", 404, lang, detail="frame")
        return FileResponse(
            path, media_type="image/jpeg",
            headers={"Cache-Control": "private, max-age=3600"},
        )

    @app.get("/api/claims")
    async def list_claims(request: Request):
        p = principal_of(request)
        rows = evidence_store.list_claims(
            db, p.tenant_id, p.user_id,
            run_id=str(request.query_params.get("run_id") or ""),
            task_id=str(request.query_params.get("task_id") or ""),
            state=str(request.query_params.get("state") or ""),
            limit=int(request.query_params.get("limit") or 200))
        return lang_response(request, {"claims": rows}, p)

    @app.get("/api/claims/{claim_id}")
    async def get_claim(request: Request, claim_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        claim = evidence_store.get_claim(db, p.tenant_id, p.user_id, claim_id)
        if not claim:
            raise api_error("not_found", 404, lang, detail="claim_id")
        return lang_response(request, {"claim": claim}, p)

    @app.post("/api/claims/{claim_id}/state")
    async def transition_claim(request: Request, claim_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        body = await _body(request)
        target = str(body.get("state") or "")
        if target not in ("suspected", "confirmed", "refuted"):
            raise api_error("invalid_input", 422, lang, detail="state")
        review = body.get("review") if isinstance(body.get("review"), dict) else None
        try:
            claim = evidence_store.update_claim_state(
                db, p.tenant_id, p.user_id, claim_id, target,
                review=review, note=str(body.get("note") or ""))
        except Exception as exc:  # noqa: BLE001
            _error(api_error, exc, lang)
            raise
        audit(request, "claim_state", p=p, target=claim_id,
              detail=f"{target} note={str(body.get('note') or '')[:120]}")
        return lang_response(request, {"claim": claim}, p)

    # ------------------------------------------------------------------
    # Video metadata / multi-video investigation (US5)
    # ------------------------------------------------------------------
    @app.patch("/api/videos/{video_id}/metadata")
    async def patch_video_metadata(request: Request, video_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        body = await _body(request)
        video = repo.update_video_metadata(
            db, p.tenant_id, p.user_id, video_id,
            {k: body.get(k) for k in ("camera_id", "site_id", "capture_time", "timezone")
             if k in body})
        if not video:
            raise api_error("not_found", 404, lang, detail="video_id")
        audit(request, "video_metadata", p=p, target=video_id,
              detail=",".join(sorted(k for k in body if k in (
                  "camera_id", "site_id", "capture_time", "timezone"))))
        return lang_response(request, {"video": {
            "id": video["id"], "camera_id": video.get("camera_id", ""),
            "site_id": video.get("site_id", ""),
            "capture_time": video.get("capture_time", ""),
            "timezone": video.get("timezone", ""),
        }}, p)

    @app.post("/api/agent/investigate")
    async def investigate(request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        body = await _body(request)
        raw_ids = body.get("video_ids")
        if not isinstance(raw_ids, list):
            raw_ids = [body.get("video_id")] if body.get("video_id") else []
        video_ids = [str(v) for v in raw_ids if str(v)]
        if len(video_ids) < 2:
            raise api_error("clarification_required", 200, lang, detail="video_ids")
        for video_id in video_ids:
            if not repo.get_video(db, p.tenant_id, video_id, p.user_id):
                raise api_error("not_found", 404, lang, detail="video_id")
        from ..agent import investigation

        query = str(body.get("query") or "")
        child_runner = _multi_child_runner(
            p, lang=lang, query=query,
            profile_id=str(body.get("model_profile_id") or ""))
        result = await run_in_threadpool(
            investigation.investigate, db, settings,
            tenant_id=p.tenant_id, user_id=p.user_id, video_ids=video_ids,
            query=query, lang=lang,
            time_range=body.get("time_range") if isinstance(body.get("time_range"), dict) else None,
            run_child=child_runner,
            executor_name=(investigation.EXECUTOR_AGENT_LOOP if child_runner else ""),
        )
        run_id = gen_id("run_")
        record = run_record.build_record(
            run_id=run_id, tenant_id=p.tenant_id, user_id=p.user_id,
            intent={"intent": "compare", "slots": {"video_ids": video_ids}},
            plan={"plan_id": gen_id("plan_"), "level": "A4",
                  "status": "completed" if result.get("status") == "ok" else "degraded"},
            steps=[{"step_id": "align", "use": "timeline.align", "status": "succeeded"},
                   {"step_id": "dossier", "use": "dossier.compose",
                    "status": "succeeded" if result.get("status") == "ok" else "failed"}],
            versions={"pack": "none", "recipe": "investigation.multi_video.v1@1.0.0",
                      "model": "none", "prompt": "pack-default", "capability": "registry@1"},
            evidence_ids=[], claim_ids=[], cost={},
            degradations=([{"code": "degraded", "reason": result.get("reason", "")}]
                          if result.get("status") != "ok" else []),
            input_hashes=[],
        )
        run_record.write(db, record, var_dir=settings.var_dir)
        audit(request, "agent_investigate", p=p, target=run_id,
              detail=f"videos={len(video_ids)}")
        return lang_response(request, {**result, "run": record}, p)

    # ------------------------------------------------------------------
    # Alerts / dispositions (US4)
    # ------------------------------------------------------------------
    @app.get("/api/alerts")
    async def list_alerts(request: Request):
        p = principal_of(request)
        from ..platform import alerts

        items = alerts.list_alerts(
            db, p.tenant_id, p.user_id,
            status=str(request.query_params.get("status") or ""),
            queue=str(request.query_params.get("queue") or ""),
            review_only=str(request.query_params.get("review") or "") in ("1", "true"),
            limit=int(request.query_params.get("limit") or 100),
        )
        return lang_response(request, {"alerts": items}, p)

    @app.get("/api/alerts/{alert_id}")
    async def get_alert(request: Request, alert_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        from ..platform import alerts

        item = alerts.get_alert(db, p.tenant_id, p.user_id, alert_id)
        if not item:
            raise api_error("not_found", 404, lang, detail="alert_id")
        return lang_response(request, {
            "alert": item,
            "transitions": alerts.list_transitions(db, p.tenant_id, alert_id),
            "feedback": alerts.list_feedback(db, p.tenant_id, p.user_id, alert_id=alert_id),
        }, p)

    @app.post("/api/alerts/{alert_id}/transition")
    async def transition_alert(request: Request, alert_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        body = await _body(request)
        target = str(body.get("status") or "")
        from ..platform import alerts

        try:
            item = alerts.transition_alert(
                db, p.tenant_id, p.user_id, alert_id, target,
                actor=p.user.get("username", ""), note=str(body.get("note") or ""),
                assignee=str(body.get("assignee") or ""), queue=str(body.get("queue") or ""))
        except alerts.AlertError as exc:
            raise api_error("not_found" if exc.code == "not_found" else "invalid_input",
                            404 if exc.code == "not_found" else 422, lang,
                            detail=exc.detail or exc.code)
        audit(request, "alert_transition", p=p, target=alert_id, detail=f"-> {target}")
        return lang_response(request, {"alert": item}, p)

    @app.post("/api/alerts/{alert_id}/feedback")
    async def alert_feedback(request: Request, alert_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        body = await _body(request)
        from ..platform import alerts

        try:
            item = alerts.record_feedback(
                db, tenant_id=p.tenant_id, user_id=p.user_id, alert_id=alert_id,
                verdict=str(body.get("verdict") or ""),
                note=str(body.get("note") or ""),
                eval_hint=str(body.get("eval_hint") or ""))
        except alerts.AlertError as exc:
            raise api_error("not_found" if exc.code == "not_found" else "invalid_input",
                            404 if exc.code == "not_found" else 422, lang,
                            detail=exc.detail or exc.code)
        audit(request, "alert_feedback", p=p, target=alert_id,
              detail=str(body.get("verdict") or ""))
        return lang_response(request, {"feedback": item}, p, status=201)

    @app.get("/api/agent/feedback")
    async def export_alert_feedback(request: Request):
        p = principal_of(request)
        from ..eval import feedback

        return lang_response(request, feedback.export_feedback(
            db, tenant_id=p.tenant_id, user_id=p.user_id), p)

    @app.post("/api/alerts/{alert_id}/notify")
    async def notify_alert(request: Request, alert_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        body = await _body(request)
        from ..platform import alerts, notifications

        item = alerts.get_alert(db, p.tenant_id, p.user_id, alert_id)
        if not item:
            raise api_error("not_found", 404, lang, detail="alert_id")
        result = notifications.dispatch(
            str(body.get("channel") or "web"),
            notifications.payload_for_alert(item),
            target=str(body.get("target") or ""))
        audit(request, "alert_notify", p=p, target=alert_id,
              detail=f"channel={result.get('channel')} status={result.get('status')}")
        return lang_response(request, {"notification": result}, p)

    @app.post("/api/alerts/sync/{task_id}")
    async def sync_alerts(request: Request, task_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        task = repo.get_task(db, p.tenant_id, task_id, p.user_id)
        if not task:
            raise api_error("not_found", 404, lang, detail="task_id")
        from ..platform import alerts
        from . import artifacts

        run_dir = Path(str(task.get("run_dir") or ""))
        package = artifacts._read_json(run_dir / "player_package.json") if run_dir.is_dir() else None
        if not package:
            raise api_error("artifact_not_found", 404, lang, detail="player_package.json")
        created = alerts.sync_task_events(
            db, tenant_id=p.tenant_id, user_id=p.user_id, task=task, package=package)
        return lang_response(request, {"created": created}, p, status=201)

    # ------------------------------------------------------------------
    # Write actions: propose → user confirmation → execute (FR-042/069)
    # ------------------------------------------------------------------
    @app.post("/api/agent/actions")
    async def propose_action(request: Request):
        import hashlib
        import secrets

        p = principal_of(request)
        lang = lang_of(request, p)
        body = await _body(request)
        action = str(body.get("action") or "")
        payload = body.get("payload") if isinstance(body.get("payload"), dict) else {}
        if action not in ("start_analysis", "export_evidence", "disposition"):
            raise api_error("unsupported", 422, lang, detail="action")
        if action == "start_analysis":
            if not repo.get_video(db, p.tenant_id, str(payload.get("video_id") or ""), p.user_id):
                raise api_error("not_found", 404, lang, detail="video_id")
        if action in ("export_evidence", "disposition"):
            task = repo.get_task(db, p.tenant_id, str(payload.get("task_id") or ""), p.user_id)
            if not task:
                raise api_error("not_found", 404, lang, detail="task_id")
        request_id = gen_id("act_")
        token = secrets.token_urlsafe(24)
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        now = now_iso()
        with db.tx() as cur:
            cur.execute(
                "INSERT INTO action_requests (request_id, tenant_id, user_id, action,"
                " payload_json, status, confirmation_hash, expires_at, result_json,"
                " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (request_id, p.tenant_id, p.user_id, action,
                 json.dumps(payload, ensure_ascii=False), "proposed", digest,
                 None, "{}", now, now),
            )
        audit(request, "action_proposed", p=p, target=request_id,
              detail=f"action={action} (not executed)")
        return lang_response(request, {
            "action_request": {
                "request_id": request_id, "action": action, "status": "proposed",
                "payload": payload, "confirmation_token": token,
                "one_time": True,
            },
        }, p, status=201)

    @app.get("/api/agent/actions/{request_id}")
    async def get_action(request: Request, request_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        from ..platform import actions

        item = actions.get(db, p.tenant_id, p.user_id, request_id)
        if not item:
            raise api_error("not_found", 404, lang, detail="request_id")
        return lang_response(request, {"action_request": item}, p)

    @app.post("/api/agent/actions/{request_id}/confirm")
    async def confirm_action(request: Request, request_id: str):
        import hashlib

        p = principal_of(request)
        lang = lang_of(request, p)
        body = await _body(request)
        token = str(body.get("token") or "")
        row = db.one(
            "SELECT * FROM action_requests WHERE request_id = ? AND tenant_id = ? AND user_id = ?",
            (request_id, p.tenant_id, p.user_id))
        if not row:
            raise api_error("not_found", 404, lang, detail="request_id")
        data = dict(row)
        if data.get("status") != "proposed":
            raise api_error("confirmation_expired", 409, lang, detail="already handled")
        expected = hashlib.sha256(token.encode("utf-8")).hexdigest()
        if not token or expected != data.get("confirmation_hash"):
            raise api_error("confirmation_expired", 409, lang, detail="invalid token")
        payload = json.loads(data.get("payload_json") or "{}")
        action = data["action"]
        result: dict = {}
        if action == "start_analysis":
            task, _video, meta = submit_task(request, p, {
                "video_id": payload.get("video_id"),
                "mode": str(payload.get("mode") or "scan"),
                "concern": str(payload.get("concern") or "")[:2000],
                "pack": str(payload.get("pack") or "traffic"),
                "strictness": str(payload.get("strictness") or "normal"),
                "lang": lang,
                "model_profile_id": str(payload.get("model_profile_id") or ""),
            }, lang)
            result = {"task": task, "meta": meta}
        elif action == "export_evidence":
            result = {"href": f"/api/tasks/{payload.get('task_id')}/export/evidence"}
        else:
            task_id = str(payload.get("task_id") or "")
            event_id = str(payload.get("event_id") or "")
            task = repo.get_task(db, p.tenant_id, task_id, p.user_id)
            if not task:
                raise api_error("not_found", 404, lang, detail="task_id")
            from . import artifacts as artifacts_mod

            run_dir = Path(str(task.get("run_dir") or ""))
            package = (artifacts_mod._read_json(run_dir / "player_package.json")
                       if run_dir.is_dir() else None)
            valid_events = {str(e.get("event_id")) for e in (package or {}).get("events") or []}
            if event_id not in valid_events:
                raise api_error("not_found", 404, lang, detail="event_id")
            result = {"disposition": repo.upsert_disposition(
                db, tenant_id=p.tenant_id, task_id=task_id, event_id=event_id,
                action=str(payload.get("disposition") or "review"),
                note=str(payload.get("note") or ""), actor=p.user.get("username", ""),
                user_id=p.user_id)}
        with db.tx() as cur:
            cur.execute(
                "UPDATE action_requests SET status = 'executed', result_json = ?,"
                " updated_at = ? WHERE request_id = ?",
                (json.dumps(result, ensure_ascii=False, default=str), now_iso(), request_id),
            )
        audit(request, "action_executed", p=p, target=request_id, detail=f"action={action}")
        return lang_response(request, {"action_request_id": request_id,
                                       "status": "executed", "result": result}, p)

    # ------------------------------------------------------------------
    # MCP / A2A adapters (US7)
    # ------------------------------------------------------------------
    @app.post("/api/mcp")
    async def mcp_endpoint(request: Request):
        p = principal_of(request)
        if not bool(getattr(settings, "mcp_enabled", False)):
            return JSONResponse({
                "jsonrpc": "2.0", "id": None,
                "error": {"code": -32000, "message": "capability_unavailable: MCP is disabled"},
            }, status_code=503)
        body = await _body(request)
        from ..interfaces.mcp import server as mcp_server

        try:
            result = mcp_server.dispatch(
                request=body, db=db, settings=settings, principal=p,
                submit_task=lambda principal, payload: submit_task(
                    request, principal, payload, lang_of(request, principal))[:1] + (None, {}),
            )
        except Exception as exc:  # noqa: BLE001 - JSON-RPC 错误形状
            return JSONResponse({"jsonrpc": "2.0", "id": body.get("id"),
                                 "error": {"code": -32603, "message": type(exc).__name__}},
                                status_code=500)
        if result is None:
            return JSONResponse(status_code=204, content=None)
        audit(request, "mcp_call", p=p,
              detail=str((body.get("params") or {}).get("name") or body.get("method") or ""))
        return JSONResponse(result)

    @app.post("/api/a2a")
    async def a2a_endpoint(request: Request):
        p = principal_of(request)
        if not bool(getattr(settings, "a2a_enabled", False)):
            return JSONResponse({
                "jsonrpc": "2.0", "id": None,
                "error": {"code": -32000, "message": "capability_unavailable: A2A is disabled"},
            }, status_code=503)
        body = await _body(request)
        from ..interfaces.a2a import agent as a2a_agent

        result = await run_in_threadpool(
            a2a_agent.dispatch, request=body, db=db, settings=settings, box=box,
            principal=p)
        audit(request, "a2a_call", p=p, detail=str(body.get("method") or ""))
        return JSONResponse(result)

    @app.get("/api/a2a/agent-card")
    async def a2a_agent_card(request: Request):
        if not bool(getattr(settings, "a2a_enabled", False)):
            from fastapi import HTTPException

            raise HTTPException(status_code=404)
        from ..interfaces.a2a import agent as a2a_agent

        base = str(getattr(settings, "a2a_base_url", "") or
                   f"{request.url.scheme}://{request.headers.get('host', request.url.netloc)}")
        return JSONResponse(a2a_agent.agent_card(base, settings=settings))

    @app.get("/.well-known/agent.json")
    async def a2a_well_known(request: Request):
        return await a2a_agent_card(request)

    @app.get("/api/agent/parity")
    async def agent_parity(request: Request):
        p = principal_of(request)
        from ..interfaces.parity import parity_matrix

        return lang_response(request, parity_matrix(
            settings=settings, surface="rest"), p)

    # ------------------------------------------------------------------
    # 012 深推理：分段索引 / 记忆 / 取证轨迹
    # ------------------------------------------------------------------
    _indexing_lock = threading.Lock()
    _indexing: set[tuple[str, str, str]] = set()

    @app.get("/api/videos/{video_id}/segments")
    async def list_video_segments(request: Request, video_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        if not repo.get_video(db, p.tenant_id, video_id, p.user_id):
            raise api_error("not_found", 404, lang, detail="video_id")
        from ..retrieval import segment_repo

        start_s = float(request.query_params.get("start_s") or 0.0)
        raw_end = request.query_params.get("end_s")
        end_s = float(raw_end) if raw_end not in (None, "") else None
        level = str(request.query_params.get("level") or "")
        limit = int(request.query_params.get("limit") or 200)
        rows = segment_repo.list_segments(
            db, p.tenant_id, p.user_id, video_id, start_s=start_s, end_s=end_s,
            level=level, limit=limit)
        return lang_response(request, {
            "video_id": video_id,
            "segments": rows,
            "index": segment_repo.index_status(db, p.tenant_id, p.user_id, video_id),
        }, p)

    @app.get("/api/videos/{video_id}/memory")
    async def list_video_memory(request: Request, video_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        if not repo.get_video(db, p.tenant_id, video_id, p.user_id):
            raise api_error("not_found", 404, lang, detail="video_id")
        from ..evidence import memory as memory_mod

        kind = str(request.query_params.get("kind") or "")
        start_s = float(request.query_params.get("start_s") or 0.0)
        raw_end = request.query_params.get("end_s")
        end_s = float(raw_end) if raw_end not in (None, "") else None
        limit = int(request.query_params.get("limit") or 100)
        records: list[dict] = []
        if kind in ("", "working", "semantic"):
            records.extend(memory_mod.list_summaries(
                db, p.tenant_id, p.user_id, video_id=video_id, kind=kind,
                start_s=start_s, end_s=end_s, limit=limit))
        if kind in ("", "episodic"):
            records.extend(memory_mod.observations_as_records(
                db, p.tenant_id, p.user_id, video_id=video_id,
                start_s=start_s, end_s=end_s, limit=limit))
        if kind in ("", "negative"):
            current = memory_mod.current_index_version(
                db, p.tenant_id, p.user_id, video_id)
            for record in memory_mod.list_negative_findings(
                    db, p.tenant_id, p.user_id, video_id=video_id,
                    start_s=start_s, end_s=end_s, limit=limit):
                record["stale"] = bool(
                    current and record["coverage"].get("index_version") != current)
                records.append(record)
        return lang_response(request, {
            "video_id": video_id, "memory": records,
            "note": ("摘要不可作为证据；可引用的只有指向的 observation_id。"
                     if lang != "en" else
                     "Summaries are not evidence; only the referenced observation ids are citable."),
        }, p)

    @app.get("/api/agent/runs/{run_id}/trace")
    async def get_reasoning_trace(request: Request, run_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        record = run_record.get(db, p.tenant_id, p.user_id, run_id)
        if not record:
            raise api_error("not_found", 404, lang, detail="run_id")
        snapshot = execution.latest_snapshot(db, p.tenant_id, p.user_id, run_id)
        plan = record.get("plan") or {}
        trace = (snapshot or {}).get("trace") or plan.get("reasoning")
        # 043/046 cutover: the authoritative trace is the 041 append-only stream.  A
        # legacy/session projection may only carry session_trace_id without a deep trace;
        # expose the read-only 041 events explicitly instead of returning trace=null.
        if not trace or not trace.get("schema_version"):
            from ..agent import run_events

            trace_id = (
                str(plan.get("session_trace_id") or "")
                or run_record.trace_id_for_run(db, p.tenant_id, p.user_id, run_id)
            )
            if trace_id:
                events = run_events.read_trace(
                    db, p.tenant_id, p.user_id, trace_id, after_seq=0, limit=2000)
                if events or trace is not None:
                    trace = {
                        **(trace or {}),
                        "schema_version": "panoptes.trace@1",
                        "trace_id": trace_id,
                        "investigation_id": plan.get("investigation_id"),
                        "working_set_revision": plan.get("working_set_revision"),
                        "events": events,
                        "authority": "041_append_only",
                        "note_zh": "这是 041 只读 Trace 投影；不是 reasoning.trace@2。",
                        "note_en": "Read-only 041 Trace projection; not reasoning.trace@2.",
                    }
        requested_version = str(request.query_params.get("version") or "")
        native_version = 2 if str((trace or {}).get("schema_version") or "") == "reasoning.trace@2" else 1
        if requested_version and int(requested_version) != native_version:
            raise api_error("contract_version_unsupported", 409, lang,
                            detail=f"native version is {native_version}")
        if trace and request.query_params.get("include_rounds") == "false":
            trace = {**trace, "rounds": []}
        return lang_response(request, {
            "run_id": run_id, "answer_version": (snapshot or {}).get("answer_version"),
            "trace": trace,
            "note": ("" if trace else
                     ("该运行没有深推理轨迹（可能是 A0/A1/A3 或旧记录）。"
                      if lang != "en" else
                      "This run has no deep-reasoning trace (A0/A1/A3 or an older record).")),
        }, p)

    @app.post("/api/videos/{video_id}/segment-index")
    async def build_video_segment_index(request: Request, video_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        video = repo.get_video(db, p.tenant_id, video_id, p.user_id)
        if not video:
            raise api_error("not_found", 404, lang, detail="video_id")
        body = await _body(request)
        rebuild = bool(body.get("rebuild"))
        key = (p.tenant_id, p.user_id, video_id)
        with _indexing_lock:
            if key in _indexing:
                return lang_response(request, {
                    "video_id": video_id, "status": "building",
                    "note": ("索引正在构建；完成后可重新查询。"
                             if lang != "en" else
                             "The index is being built; query again once it finishes."),
                }, p, status=202)
            _indexing.add(key)
        try:
            from ..retrieval import segment_service

            result = await run_in_threadpool(
                segment_service.build_index, db, settings,
                tenant_id=p.tenant_id, user_id=p.user_id, video=video,
                rebuild=rebuild)
        except Exception as exc:  # noqa: BLE001 - 构建失败必须如实返回
            _error(api_error, exc, lang)
            raise
        finally:
            with _indexing_lock:
                _indexing.discard(key)
        status = str(result.get("status") or "failed")
        audit(request, "segment_index", p=p, target=video_id,
              detail=f"status={status} segments={result.get('segments', 0)}")
        return lang_response(request, result, p,
                             status=200 if status in ("ready", "skipped") else 500)

    # ------------------------------------------------------------------
    # Intent preview (CLI/others can inspect without spending model calls)
    # ------------------------------------------------------------------
    @app.post("/api/agent/intent")
    async def agent_intent(request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        body = await _body(request)
        text = str(body.get("text") or "").strip()
        context = body.get("context") if isinstance(body.get("context"), dict) else {}
        for key in ("tenant_id", "user_id"):
            context.pop(key, None)
        record = intent_mod.classify(
            text, context=context, lang=lang,
            image_count=1 if body.get("image_base64") else 0,
            db=db, settings=settings, box=box,
            profile_id=str(body.get("model_profile_id") or ""),
        )
        return lang_response(request, {"intent": record.as_dict()}, p)
