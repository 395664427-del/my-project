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
from typing import Callable

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from starlette.background import BackgroundTask

from ..agent import core, memory, planning, run_record, run_events
from ..agent.reasoning import execution, review
from ..agent import intent as intent_mod
from ..agent.errors import AgentError
from ..agent.recipes import builtin as recipes_builtin
from ..capabilities.registry import build_registry
from ..evidence import store as evidence_store
from ..evidence.models import EvidenceRuleError
from ..packs import loader as pack_loader
from ..platform import idempotency, repo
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
}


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


def _last_conversation_video_id(db, tenant_id: str, user_id: str,
                                conversation_id: str) -> str:
    """会话最近一次附加的视频；用于“这个视频”类追问不重复上传。"""
    if not conversation_id:
        return ""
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
        for item in payload.get("attachments") or []:
            if isinstance(item, dict) and item.get("kind") == "video":
                video_id = str(item.get("video_id") or "")
                if video_id:
                    return video_id
    return ""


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


    # ------------------------------------------------------------------
    # Chat
    # ------------------------------------------------------------------
    @app.post("/api/agent/chat")
    async def agent_chat(request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        body = await _body(request)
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
        async_requested = ("respond-async" in str(request.headers.get("Prefer") or "")
                           and str(body.get("mode") or "") == "deep")
        idem_key = str(request.headers.get("Idempotency-Key") or "")
        request_hash = hashlib.sha256(json.dumps({
            "text": text, "video_ids": video_ids, "mode": body.get("mode"),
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
        inherited_video_id = ""
        if not video_ids and conversation_id:
            # 同一会话内“这个视频/再仔细看看”不应强制重新上传；沿用最近一次
            # 用户消息里的视频附件。仍按 tenant/user 校验，删除/越权不回退。
            prior_video = _last_conversation_video_id(
                db, p.tenant_id, p.user_id, conversation_id)
            if prior_video and repo.get_video(
                    db, p.tenant_id, prior_video, p.user_id):
                video_ids = [prior_video]
                inherited_video_id = prior_video
        context = body.get("context") if isinstance(body.get("context"), dict) else {}
        for key in ("tenant_id", "user_id"):
            context.pop(key, None)
        mode = str(body.get("mode") or "").strip().lower()
        if mode and mode not in ("auto", "analysis", "deep", "statistics", "monitoring"):
            raise api_error("invalid_input", 422, lang, detail="mode")
        if mode in ("statistics", "monitoring"):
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
            # 决定快答还是多轮取证。`select_ladder` + `routing.deep_decision` 是唯一判定链，
            # 判定理由随本轮 `routing` 一起返回（界面显示为协同链第一步）。
            context["reasoning"] = "auto"
            context["force_deep"] = False
        context["video_ids"] = video_ids
        # 用户视角的模式名（auto/analysis/deep/statistics/monitoring）：路由记录按它
        # 解释"是谁决定的"，不要把内部 reasoning=off 当成用户选择。
        context["requested_mode"] = mode or "auto"
        # 只有本轮明确提供/新上传的视频才进 attachments；沿用的上下文视频
        # 单独记 `context_video_id`，否则每条追问都会在对话里重复渲染附件卡。
        attachments = [{"kind": "video", "video_id": v} for v in provided_video_ids]
        if body.get("image_base64"):
            attachments.append({"kind": "image", "name": str(body.get("image_name") or "query.jpg")})
        user_payload = {"attachments": attachments}
        if inherited_video_id:
            user_payload["context_video_id"] = inherited_video_id
        if mode:
            user_payload["mode"] = mode
        user_msg = repo.add_message(
            db, conversation_id=conversation_id, tenant_id=p.tenant_id, user_id=p.user_id,
            role="user", kind="attachment" if attachments else "text", text=text,
            payload=user_payload,
        )
        if mode == "statistics":
            # 013：显式统计模式直接建统计任务并返回 turn 消息流——不走 A0–A4
            # 意图/计划/确认（宪法 IX：显式请求直接执行，不做档位闸门）。
            # 主线零大模型调用；Recipe（flow_stats.ledger.v1）是能力声明与路由依据。
            if not video_ids:
                raise api_error("invalid_input", 422, lang,
                                detail="video_ids（统计模式需要视频附件）")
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
                user_id=p.user_id, run_id=run_id)
            audit(request, "agent_chat_async", p=p, target=run_id, detail="deep")
            return response
        try:
            result = await run_in_threadpool(
                core.handle_turn, db, settings, box,
                tenant_id=p.tenant_id, user_id=p.user_id,
                conversation_id=conversation_id, text=text, lang=lang,
                video_ids=video_ids,
                image_base64=str(body.get("image_base64") or ""),
                context=context,
                profile_id=str(body.get("model_profile_id") or ""),
                requested_ladder=str(body.get("ladder") or ""),
            )
        except Exception as exc:  # noqa: BLE001 - 统一映射为稳定错误码
            _error(api_error, exc, lang)
            raise
        answer = result.get("answer") or {}
        level = str((result.get("ladder") or {}).get("level") or "")
        routing = result.get("routing") or {}
        # 实际执行形态以路由记录为准（它和判定是同一次计算出来的）；
        # 没有记录时退回旧口径，避免旧调用方拿到空字段。
        executed_mode = (
            "deep" if routing.get("executed") == "deep" or answer.get("reasoning")
            else "pipeline" if routing.get("executed") == "pipeline" or level in ("A3", "A4")
            else "analysis")
        payload = {
            "agent": memory.state_payload(
                result.get("intent") or {}, result.get("reasoning_memory")),
            "answer": answer,
            "ladder": result.get("ladder"),
            "plan": result.get("plan"),
            "confirmation": result.get("confirmation"),
            "run_id": (result.get("run") or {}).get("run_id", ""),
            "cards": _cards(result),
            "i18n": (answer or {}).get("text") or {},
            "requested_mode": mode or "auto",
            "executed_mode": executed_mode,
            "routing": routing,
        }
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
        plan = result.get("plan") or {}
        for step in plan.get("steps") or []:
            app.state.run_events.publish(run_id, "step.planned", {
                "step_id": step.get("id"), "use": step.get("use"),
                "status": step.get("status", "pending"),
            })
        answer = result.get("answer") or {}
        for citation in answer.get("citations") or []:
            app.state.run_events.publish(run_id, "observation.referenced", {
                "observation_id": citation.get("observation_id"),
                "citation_id": citation.get("citation_id"),
            })
        for observation_id in (result.get("run") or {}).get("evidence_ids") or []:
            app.state.run_events.publish(run_id, "observation.created",
                                         {"observation_id": observation_id})
        for claim_id in (result.get("run") or {}).get("claim_ids") or []:
            app.state.run_events.publish(run_id, "claim.created", {"claim_id": claim_id})
        app.state.run_events.publish(
            run_id, "run.finished",
            {"status": result.get("status"), "level": (result.get("ladder") or {}).get("level")})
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
            "routing": routing,
            "result": result,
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
            investigation_result = await run_in_threadpool(
                investigation.investigate, db, settings,
                tenant_id=p.tenant_id, user_id=p.user_id,
                video_ids=[str(v) for v in (scope.get("video_ids") or [])],
                query=str(scope.get("query") or ""), lang=lang,
                time_range=scope.get("time_range") if isinstance(scope.get("time_range"), dict) else None,
            )
            if investigation_result.get("status") != "ok":
                return lang_response(request, {
                    "plan": plan,
                    "execution": {
                        "status": "unavailable",
                        "code": "capability_unavailable",
                        "reason": investigation_result.get("reason") or "no_videos",
                    },
                }, p)
            plan = {**plan, "status": "completed", "updated_at": now_iso()}
            with db.tx() as cur:
                cur.execute(
                    "UPDATE agent_plans SET status = 'completed', plan_json = ?, updated_at = ?"
                    " WHERE plan_id = ? AND tenant_id = ? AND user_id = ?",
                    (json.dumps(plan, ensure_ascii=False, default=str), now_iso(),
                     plan_id, p.tenant_id, p.user_id),
                )
            run_record.patch(
                db, p.tenant_id, p.user_id, str(plan.get("run_id") or ""),
                plan=plan, status="completed")
            audit(request, "agent_plan_confirm", p=p, target=plan_id,
                  detail="A4 dossier completed")
            return lang_response(request, {
                "plan": plan,
                "execution": {"status": "completed", "dossier": investigation_result["dossier"],
                              "timeline": investigation_result["timeline"]},
            }, p, status=202)
        task, _video, meta = submit_task(request, p, {
            "video_id": video_ids[0],
            "mode": "analyze",
            "concern": str((plan.get("scope") or {}).get("query")
                           or plan.get("goal", {}).get("zh") or "")[:2000],
            "pack": str(plan.get("pack_id") or ""),
            "strictness": "normal",
            "lang": lang,
            "model_profile_id": str(body.get("model_profile_id") or ""),
        }, lang)
        plan = {**plan, "status": "running", "task_id": task["id"], "updated_at": now_iso()}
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
        audit(request, "agent_plan_confirm", p=p, target=plan_id,
              detail=f"task={task['id']}")
        app.state.run_events.publish(plan.get("run_id", ""), "run.confirmed",
                                     {"plan_id": plan_id, "task_id": task["id"]})
        return lang_response(request, {"plan": plan, "task": task, "meta": meta}, p, status=202)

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
        persistent = bool(run_events.list_events(db, p.tenant_id, p.user_id, run_id, limit=1))
        accept = str(request.headers.get("Accept") or "")
        if "text/event-stream" not in accept and (persistent or "application/json" in accept):
            if not persistent:
                return lang_response(request, {"run_id": run_id, "items": [], "next_after_seq": after,
                                               "execution_status": "legacy", "terminal": True}, p)
            limit = max(1, min(int(request.query_params.get("limit") or 200), 500))
            items = run_events.list_events(db, p.tenant_id, p.user_id, run_id,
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
                    events = run_events.list_events(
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
                enabled=bool(body.get("enabled", True)))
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

        result = await run_in_threadpool(
            investigation.investigate, db, settings,
            tenant_id=p.tenant_id, user_id=p.user_id, video_ids=video_ids,
            query=str(body.get("query") or ""), lang=lang,
            time_range=body.get("time_range") if isinstance(body.get("time_range"), dict) else None,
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
        trace = (snapshot or {}).get("trace") or (record.get("plan") or {}).get("reasoning")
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
