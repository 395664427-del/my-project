"""A2A 适配器（011 FR-052）。

实现 Agent Card、`message/send`、`tasks/get`、`tasks/cancel` 的最小生命周期；
需要确认时返回 `input-required`，**不假装任务已完成**。流式与推送通知未实现，
在 Agent Card 中声明 `streaming=false` / `pushNotifications=false`。
"""

from __future__ import annotations

from typing import Any

from ...agent import core, run_record
from ...platform import repo

AGENT_VERSION = "1.0.0"


def agent_card(base_url: str = "", *, settings=None) -> dict:
    base = (base_url or str(getattr(settings, "a2a_base_url", "") or "")).rstrip("/")
    return {
        "name": "Video Arts Agentic Video Platform",
        "description": (
            "Unified video-analysis agent: answer questions, retrieve clips, plan deep analysis, "
            "and return evidence-bound claims. No identity or fault determination."
        ),
        "url": base or "/api/a2a",
        "version": AGENT_VERSION,
        "protocolVersion": "0.2",
        "capabilities": {"streaming": False, "pushNotifications": False,
                         "stateTransitionHistory": True},
        "defaultInputModes": ["text", "data"],
        "defaultOutputModes": ["text", "data"],
        "skills": [
            {
                "id": "video_question",
                "name": "Video question answering",
                "description": "A0–A4 ladder with evidence coverage; deep analysis requires confirmation.",
                "tags": ["video", "analysis", "evidence"],
                "examples": ["画面里有没有人", "有没有交通事故", "这两段里有哪些相似片段"],
            },
            {
                "id": "search",
                "name": "Cross-modal retrieval",
                "description": "Text/image/video retrieval over the caller's indexed assets.",
                "tags": ["search", "retrieval"],
                "examples": ["找白色面包车"],
            },
        ],
        "securitySchemes": {"apiKey": {"type": "apiKey", "in": "header", "name": "Authorization"}},
        "security": [{"apiKey": []}],
    }


def _error(request_id: Any, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _text_parts(message: dict) -> str:
    parts = (message or {}).get("parts") or []
    return "\n".join(str(part.get("text") or "") for part in parts
                     if isinstance(part, dict) and part.get("type") == "text").strip()


def _task(result: dict) -> dict:
    level = (result.get("ladder") or {}).get("level")
    answer = (result.get("answer") or {}).get("text") or {}
    status = result.get("status")
    if status == "awaiting_confirmation":
        state = "input-required"
    elif status in ("unsupported", "clarification_required", "degraded"):
        state = "completed"
    elif status == "failed":
        state = "failed"
    else:
        state = "completed"
    task = {
        "id": (result.get("run") or {}).get("run_id") or "",
        "contextId": result.get("conversation_id") or "",
        "status": {"state": state},
        "metadata": {
            "level": level,
            "evidence_coverage": (result.get("answer") or {}).get("evidence_coverage"),
            "requires_confirmation": bool(result.get("requires_confirmation")),
            "degradations": result.get("degradations") or [],
        },
        "artifacts": [{
            "artifactId": (result.get("answer") or {}).get("answer_id") or "answer",
            "name": "answer",
            "parts": [{"type": "text", "text": answer.get("en") or answer.get("zh") or ""}],
        }] if answer else [],
    }
    if result.get("confirmation") and result.get("plan"):
        task["metadata"]["confirmation"] = result["confirmation"]
        task["metadata"]["plan"] = {
            "plan_id": result["plan"]["plan_id"], "level": result["plan"]["level"],
            "step_count": len(result["plan"].get("steps") or []),
            "estimated_cost": result["plan"].get("estimated_cost"),
        }
    return task


def dispatch(*, request: dict, db, settings, box, principal,
             submit_task=None) -> dict | None:
    request_id = request.get("id")
    if request.get("jsonrpc") != "2.0":
        return _error(request_id, -32600, "invalid request")
    method = str(request.get("method") or "")
    params = request.get("params") if isinstance(request.get("params"), dict) else {}
    if method == "message/send":
        text = _text_parts(params.get("message") or {})
        if not text:
            return _error(request_id, -32602, "message has no text part")
        metadata = params.get("metadata") if isinstance(params.get("metadata"), dict) else {}
        video_ids = [str(v) for v in metadata.get("video_ids") or []]
        for video_id in video_ids:
            if not repo.get_video(db, principal.tenant_id, video_id, principal.user_id):
                return _error(request_id, -32001, "video not found")
        conversation_id = str(metadata.get("conversation_id") or params.get("contextId") or "")
        if conversation_id and not repo.get_conversation(
                db, principal.tenant_id, principal.user_id, conversation_id):
            return _error(request_id, -32001, "conversation not found")
        if not conversation_id:
            conv = repo.create_conversation(
                db, tenant_id=principal.tenant_id, user_id=principal.user_id,
                title=text[:40] or "A2A")
            conversation_id = conv["id"]
        result = core.handle_turn(
            db, settings, box, tenant_id=principal.tenant_id, user_id=principal.user_id,
            conversation_id=conversation_id, text=text, lang=str(metadata.get("lang") or "zh"),
            video_ids=video_ids, context={"pack": str(metadata.get("pack") or "")},
            requested_ladder=str(metadata.get("ladder") or ""),
        )
        return {"jsonrpc": "2.0", "id": request_id, "result": _task(result)}
    if method == "tasks/get":
        task_id = str(params.get("id") or params.get("task_id") or "")
        record = run_record.get(db, principal.tenant_id, principal.user_id, task_id)
        if not record:
            return _error(request_id, -32001, "task not found")
        plan_status = str((record.get("plan") or {}).get("status") or "")
        run_status = str(record.get("execution_status") or record.get("status") or "")
        state = ("input-required" if plan_status in ("awaiting_confirmation", "approved")
                 else "completed" if run_status in ("completed", "degraded", "succeeded")
                 or plan_status in ("completed", "succeeded")
                 else "failed" if run_status in ("failed", "cancelled", "canceled")
                 or plan_status in ("failed", "canceled") else "working")
        return {"jsonrpc": "2.0", "id": request_id, "result": {
            "id": task_id, "status": {"state": state},
            "metadata": {"plan_status": plan_status, "run_status": run_status},
        }}
    if method == "tasks/cancel":
        task_id = str(params.get("id") or params.get("task_id") or "")
        record = run_record.get(db, principal.tenant_id, principal.user_id, task_id)
        if not record:
            return _error(request_id, -32001, "task not found")
        plan_id = str((record.get("plan") or {}).get("plan_id") or "")
        if not plan_id:
            return _error(request_id, -32004, "task has no cancelable plan")
        with db.tx() as cur:
            cur.execute(
                "UPDATE agent_plans SET status = 'canceled', updated_at = CURRENT_TIMESTAMP"
                " WHERE plan_id = ? AND tenant_id = ? AND user_id = ?",
                (plan_id, principal.tenant_id, principal.user_id),
            )
        return {"jsonrpc": "2.0", "id": request_id, "result": {
            "id": task_id, "status": {"state": "canceled"}}}
    return _error(request_id, -32601, f"method not found: {method}")
