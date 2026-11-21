"""045 T034: TaskCompletionRail for early-stop interception via StopPolicy & steering.

Hooks ``AFTER_MODEL_CALL`` inside the single ``ReActAgent`` loop.  When the model
attempts to finish without tool calls (``not ai_message.tool_calls``), this Rail
evaluates ``StopPolicy`` and checks whether required questions or unverified claims
remain open while budget and progress allow continuing.  If so, it calls
``ctx.push_steering(...)`` with a bilingual ``CompletionGateDirective`` to continue
the investigation; if budget is exhausted or ``NoProgressSignal`` fires (2 consecutive
no-progress rounds), it releases termination so ``StopPolicy`` can honestly report
``partial`` / ``unknown``.
"""
from __future__ import annotations

import asyncio
from typing import Any, Callable, Mapping

from . import RailTraceEmitter

try:
    from openjiuwen.core.single_agent.rail.base import AgentRail as _BaseAgentRail
except Exception:  # pragma: no cover - SDK-less fallback
    class _BaseAgentRail:  # type: ignore[no-redef]
        pass


class TaskCompletionRail(_BaseAgentRail):
    """Intercept premature model termination using StopPolicy and ctx.push_steering."""

    def __init__(
        self,
        *,
        working_set_provider: Callable[[], Any],
        stop_evaluator: Callable[[], Any] | None = None,
        budget_remaining_fn: Callable[[], bool] | None = None,
        no_progress_fn: Callable[[], bool] | None = None,
        max_steering_interceptions: int = 2,
        trace_emitter: RailTraceEmitter | None = None,
        lang: str = "zh",
    ) -> None:
        super().__init__()
        self._working_set_provider = working_set_provider
        self._stop_evaluator = stop_evaluator
        self._budget_remaining_fn = budget_remaining_fn
        self._no_progress_fn = no_progress_fn
        self.max_steering_interceptions = max(0, int(max_steering_interceptions))
        self.trace_emitter = trace_emitter
        self.lang = "en" if str(lang).lower().startswith("en") else "zh"
        self.interception_count = 0
        self.last_directive: dict[str, Any] | None = None

    def evaluate_completion_gate(self, *, emit_trace: bool = False) -> dict[str, Any]:
        ws = self._working_set_provider()
        rev = int(getattr(ws, "revision", 0) or 0)
        budget_ok = True if self._budget_remaining_fn is None else bool(self._budget_remaining_fn())
        no_progress = False if self._no_progress_fn is None else bool(self._no_progress_fn())

        decision = self._stop_evaluator() if self._stop_evaluator is not None else None
        status = str(getattr(decision, "status", "") or "unknown")
        reasons_raw = list(getattr(decision, "reasons", ()) or ())
        if not reasons_raw and decision is None:
            qg = getattr(ws, "question_graph", None)
            open_q = tuple(getattr(qg, "required_open_question_ids", ()) or ())
            if open_q:
                reasons_raw = [{
                    "code": "required_questions_open",
                    "text_zh": "仍有必需子问题未闭合。",
                    "text_en": "Required subquestions remain open.",
                    "evidence_ids": list(open_q),
                }]
            else:
                status = "answered"

        blocking_reasons: list[dict[str, Any]] = []
        remediation_hints: list[dict[str, Any]] = []
        for r in reasons_raw:
            if isinstance(r, Mapping):
                code = str(r.get("code") or "incomplete")
                zh = str(r.get("text_zh") or (r.get("text") or {}).get("zh") or code)
                en = str(r.get("text_en") or (r.get("text") or {}).get("en") or code)
                ev_ids = list(r.get("evidence_ids") or ())
            else:
                code = str(getattr(r, "code", "incomplete"))
                txt = getattr(r, "text", None)
                zh = str(getattr(txt, "zh", code))
                en = str(getattr(txt, "en", code))
                ev_ids = list(getattr(r, "evidence_ids", ()) or ())
            blocking_reasons.append({
                "code": code,
                "text_zh": zh,
                "text_en": en,
                "evidence_ids": ev_ids,
            })
            remediation_hints.append({
                "action_kind": f"resolve_{code}",
                "target_ids": ev_ids,
                "hint_zh": f"请针对缺口 `{code}` 补充取证或如实声明未覆盖边界。",
                "hint_en": f"Gather evidence for `{code}` or state the uncovered boundary honestly.",
            })

        should_block = bool(
            status != "answered"
            and blocking_reasons
            and budget_ok
            and not no_progress
            and self.interception_count < self.max_steering_interceptions
        )

        directive = {
            "blocked_stop": should_block,
            "stop_candidate_status": status if status in {"answered", "partial_verified", "partial", "unknown", "blocked"} else "unknown",
            "blocking_reasons": blocking_reasons,
            "next_remediation_hints": remediation_hints,
        }
        self.last_directive = directive
        self._last_eval_meta = {
            "working_set_revision": rev,
            "budget_ok": budget_ok,
            "no_progress": no_progress,
        }

        if emit_trace and self.trace_emitter is not None:
            self.trace_emitter.emit(
                rail_id="task_completion_rail",
                hook_event="AFTER_MODEL_CALL",
                working_set_revision=rev,
                action_taken="push_steering_reopen" if should_block else "allow_stop",
                reason={
                    "code": blocking_reasons[0]["code"] if blocking_reasons else "stop_allowed",
                    "blocked_stop": should_block,
                    "budget_ok": budget_ok,
                    "no_progress": no_progress,
                    "interception_count": self.interception_count,
                },
            )
        return directive

    def format_steering_message(self, directive: Mapping[str, Any]) -> str:
        reasons = directive.get("blocking_reasons") or []
        codes = ", ".join(str(r.get("code")) for r in reasons)
        details = [
            str(r.get("text_en" if self.lang == "en" else "text_zh") or "").strip()
            for r in reasons
            if str(r.get("text_en" if self.lang == "en" else "text_zh") or "").strip()
        ]
        detail_line = (" " + " | ".join(details[:2])) if details else ""
        if self.lang == "en":
            return (
                f"[CompletionGate Blocked: {codes}]{detail_line} "
                "Required subquestions or evidence checks are still open and budget remains. "
                "Call the appropriate inspection/state tool to close the gap before concluding."
            )
        return (
            f"【完成门拦截：{codes}】{detail_line}"
            "当前仍有未闭合的必需子问题或证据缺口，且预算允许继续。"
            "请先调用相应取证或状态更新工具补齐缺口后再结束回答。"
        )

    async def before_invoke(self, ctx: Any) -> None:
        if hasattr(ctx, "bind_steering_queue") and getattr(ctx, "steering_queue", None) is None:
            ctx.bind_steering_queue(asyncio.Queue())

    async def after_model_call(self, ctx: Any) -> None:
        inputs = getattr(ctx, "inputs", None)
        ai_msg = (
            getattr(ctx, "ai_message", None)
            or (getattr(inputs, "response", None) if inputs is not None else None)
            or getattr(ctx, "response", None)
        )
        tool_calls = getattr(ai_msg, "tool_calls", None) if ai_msg is not None else None
        if tool_calls:
            return
        directive = self.evaluate_completion_gate(emit_trace=False)
        meta = getattr(self, "_last_eval_meta", {}) or {}
        rev = int(meta.get("working_set_revision") or 0)
        budget_ok = bool(meta.get("budget_ok", True))
        no_progress = bool(meta.get("no_progress", False))
        blocking = list(directive.get("blocking_reasons") or ())
        if directive["blocked_stop"]:
            push = getattr(ctx, "push_steering", None)
            if callable(push):
                if hasattr(ctx, "bind_steering_queue") and getattr(ctx, "steering_queue", None) is None:
                    ctx.bind_steering_queue(asyncio.Queue())
                push(self.format_steering_message(directive))
                queued = (
                    True
                    if not hasattr(ctx, "has_pending_steering")
                    else bool(ctx.has_pending_steering())
                )
                if queued:
                    self.interception_count += 1
                    if self.trace_emitter is not None:
                        self.trace_emitter.emit(
                            rail_id="task_completion_rail",
                            hook_event="AFTER_MODEL_CALL",
                            working_set_revision=rev,
                            action_taken="push_steering_reopen",
                            reason={
                                "code": blocking[0]["code"] if blocking else "incomplete",
                                "blocked_stop": True,
                                "budget_ok": budget_ok,
                                "no_progress": no_progress,
                                "interception_count": self.interception_count,
                            },
                        )
        else:
            if self.trace_emitter is not None:
                self.trace_emitter.emit(
                    rail_id="task_completion_rail",
                    hook_event="AFTER_MODEL_CALL",
                    working_set_revision=rev,
                    action_taken="allow_stop",
                    reason={
                        "code": blocking[0]["code"] if blocking else "stop_allowed",
                        "blocked_stop": False,
                        "budget_ok": budget_ok,
                        "no_progress": no_progress,
                        "interception_count": self.interception_count,
                    },
                )


__all__ = ["TaskCompletionRail"]
