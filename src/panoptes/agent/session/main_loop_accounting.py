"""051 L0.2/T021: main-loop model-call accounting into the sole 041 ledger.

The ReAct main loop's model calls are not tool invocations, so their measured
cost never reached the 043 BudgetLedger (wall/model_calls/tokens under-reported:
ledger wall 199s/204s/250s vs actual 331s/436s/638s). This module records them
as one first-class 041 invocation per turn/reentry: a synthetic
``call_mainloop_*`` planned→executed→finished chain whose finished event carries
a fully-known ``direct_model`` cost entry. The ledger consumes it through the
existing invocation-finished ingestion path — **no budget contract change and no
second cost source** (Constitution XII). The dedicated wrapper below is only a
041 emission facade; it shares the session's trace, lease store and ledger, and
is never exposed to the model-facing tool catalogue.

Honesty gates (Constitution V):
- Emit only when the harness measured tokens (``usage_available=True``). When
  tokens are unavailable nothing is emitted: the ledger keeps its known balance
  and honestly under-reports, instead of fabricating zeros or poisoning the
  token aggregates with unknown (which would re-lock reentry, undoing L0.1).
- Non-consumed dimensions (cpu_s/decoded_frames/storage_bytes) are explicit
  known zeros: the main-loop model call itself decodes no frames and writes no
  storage; its wall time is the measured harness latency.

Ordering: the caller emits after ``HarnessRuntime.run`` returns and consumes the
finished event before the service stop decision. The chain is recorded at
``working_set_revision + 1`` so ``rebuild`` replay applies the follow-up
``runtime_update`` snapshot (which carries the ledger projection) instead of
merging the synthetic invocation a second time through ``observe``.
"""
from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from typing import Any

from .. import run_events
from .budget import DIMENSIONS, BudgetError, BudgetLedger
from .invocation import (
    ExecutionOutcome,
    InvocationError,
    PlanRequest,
    ToolDescriptor,
    ToolInvocationWrapper,
)

_LOG = logging.getLogger(__name__)

MAIN_LOOP_CAPABILITY_ID = "session.main_loop_model"
# 051 T019/L4: the bounded evidence-driven synthesis call is accounted through the
# SAME 041 synthetic-invocation path (Constitution XII: one trace, one ledger);
# only the capability/id prefix distinguishes it from the main-loop record.
SYNTHESIS_CAPABILITY_ID = "session.evidence_synthesis_model"
_ID_SAFE = re.compile(r"[^A-Za-z0-9_-]")
_QUESTION_ID = re.compile(r"^q_[A-Za-z0-9_-]+$")

# Bilingual audit wording per accounting label; the default stays byte-identical
# to the original main-loop record so existing replays/fingerprints are unchanged.
_ACCOUNTING_LABEL_TEXT: dict[str, tuple[str, str]] = {
    "main_loop_model": ("主循环", "main-loop"),
    "evidence_synthesis": ("证据驱动综合", "evidence-driven synthesis"),
}

_INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["turn_id", "reentry", "model_calls", "input_tokens", "output_tokens", "wall_s"],
    "properties": {
        "turn_id": {"type": "string", "minLength": 1},
        "reentry": {"type": "integer", "minimum": 0},
        "model_calls": {"type": "integer", "minimum": 1},
        "input_tokens": {"type": "integer", "minimum": 0},
        "output_tokens": {"type": "integer", "minimum": 0},
        "wall_s": {"type": "number", "minimum": 0},
        "main_loop_run_id": {"type": "string"},
    },
    "additionalProperties": False,
}


def main_loop_tokens_available(usage: Any) -> bool:
    """True only for measured main-loop usage; unknown tokens never pass."""
    if not isinstance(usage, Mapping) or not bool(usage.get("usage_available")):
        return False
    for field in ("input_tokens", "output_tokens"):
        value = usage.get(field)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            return False
    return True


def build_main_loop_cost_entry(
    *,
    entry_id: str,
    model_calls: int,
    input_tokens: int,
    output_tokens: int,
    wall_s: float,
    model_profile_id: str | None = None,
    prompt_version: str | None = None,
    capability_id: str = MAIN_LOOP_CAPABILITY_ID,
) -> dict[str, Any]:
    """One fully-known direct_model entry; raises instead of guessing unknowns."""
    if isinstance(model_calls, bool) or not isinstance(model_calls, int) or model_calls < 1:
        raise ValueError("main_loop_model_calls_required")
    for value in (input_tokens, output_tokens):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError("main_loop_tokens_required")
    if isinstance(wall_s, bool) or not isinstance(wall_s, (int, float)) or wall_s < 0:
        raise ValueError("main_loop_wall_required")
    usage = {
        "model_calls": int(model_calls),
        "input_tokens": int(input_tokens),
        "output_tokens": int(output_tokens),
        # The main-loop model call itself performs no local decode/storage work;
        # these are explicit known zeros, not unknown placeholders.
        "cpu_s": 0.0,
        "wall_s": float(wall_s),
        "decoded_frames": 0,
        "storage_bytes": 0,
        "unknown_dimensions": [],
    }
    return {
        "entry_id": entry_id,
        "kind": "direct_model",
        "capability_id": capability_id,
        "model_profile_id": model_profile_id,
        "prompt_version": prompt_version,
        "usage": usage,
    }


def _accounting_descriptor(capability_id: str = MAIN_LOOP_CAPABILITY_ID) -> ToolDescriptor:
    return ToolDescriptor(
        capability_id=capability_id,
        capability_version="1.0.0",
        provider_id="builtin.session",
        provider_version="1.0.0",
        input_schema=_INPUT_SCHEMA,
        handler=None,
        permission="read",
        engine="openjiuwen.ReActAgent",
    )


def _coverage_intent(question_id: str, wall_s: float) -> dict[str, Any]:
    return {
        "question_id": question_id,
        "partition": "sampled",
        "window": {
            "t_start": 0.0,
            "t_end": max(float(wall_s), 0.001),
            "timebase_id": "tb_main_loop",
            "timebase_version": "wall-clock-v1",
        },
        "roi": {
            "kind": "not_applicable",
            "coordinate_space": "not_applicable",
            "bbox": None,
            "polygon": None,
            "frame_width": None,
            "frame_height": None,
            "srid": None,
            "target_entity_ids": [],
            "target_tracklet_ids": [],
        },
        "modality": "metadata",
        "max_gap_target_s": None,
        "semantic_required": False,
        "measurement_required": False,
    }


def emit_main_loop_cost_event(
    *,
    invocations: ToolInvocationWrapper,
    ledger: BudgetLedger,
    working_set_revision: int,
    question_id: str,
    reentry: int,
    usage: Mapping[str, Any],
    latency_ms: int | float,
    model_profile_id: str | None = None,
    prompt_version: str | None = None,
    main_loop_run_id: str = "",
    capability_id: str = MAIN_LOOP_CAPABILITY_ID,
    id_prefix: str = "mainloop",
    accounting_label: str = "main_loop_model",
) -> dict[str, Any] | None:
    """Emit the synthetic 041 invocation chain; return its finished event.

    Returns ``None`` (with a log trail) when tokens are unavailable or emission
    fails — never fabricates cost and never raises into the answer path.
    """
    if not main_loop_tokens_available(usage):
        _LOG.info(
            "051 L0.2 %s usage unavailable for %s turn %s reentry %s; "
            "ledger keeps known balance and honestly under-reports this model cost",
            accounting_label,
            getattr(invocations, "investigation_id", ""),
            getattr(invocations, "turn_id", ""),
            reentry,
        )
        return None
    try:
        model_calls = max(1, int(usage.get("model_calls") or 0))
        wall_s = max(0.0, float(latency_ms or 0) / 1000.0)
        suffix = _ID_SAFE.sub("_", str(invocations.turn_id or "turn"))[:130]
        invocation_id = f"call_{id_prefix}_{suffix}_{int(reentry)}"
        entry_id = f"cost_{id_prefix}_{suffix}_{int(reentry)}"
        entry = build_main_loop_cost_entry(
            entry_id=entry_id,
            model_calls=model_calls,
            input_tokens=int(usage["input_tokens"]),
            output_tokens=int(usage["output_tokens"]),
            wall_s=wall_s,
            model_profile_id=model_profile_id,
            prompt_version=prompt_version,
            capability_id=capability_id,
        )
        qid = str(question_id or "")
        if not _QUESTION_ID.fullmatch(qid):
            qid = "q_main_loop"
        # Record at revision+1: the follow-up runtime_update command owns the
        # working-set transition, and rebuild replay must apply that snapshot
        # rather than merge this synthetic invocation again via observe().
        target_revision = max(1, int(working_set_revision) + 1)
        arguments = {
            "turn_id": str(invocations.turn_id or ""),
            "reentry": int(reentry),
            "model_calls": model_calls,
            "input_tokens": int(usage["input_tokens"]),
            "output_tokens": int(usage["output_tokens"]),
            "wall_s": wall_s,
            "main_loop_run_id": str(main_loop_run_id or ""),
        }
        wrapper = ToolInvocationWrapper(
            invocations.db,
            tenant_id=invocations.tenant_id,
            user_id=invocations.user_id,
            trace_id=invocations.trace_id,
            run_id=invocations.run_id,
            turn_id=invocations.turn_id,
            investigation_id=invocations.investigation_id,
            tools=(_accounting_descriptor(capability_id),),
            config_hash=invocations.config_hash,
            ledger=ledger,
            lease_store=invocations.leases,
            clock=invocations.clock,
        )
        label_zh, label_en = _ACCOUNTING_LABEL_TEXT.get(
            accounting_label, _ACCOUNTING_LABEL_TEXT["main_loop_model"],
        )
        # Keep the original main-loop idempotency scope byte-identical so persisted
        # traces replay exactly; other accounting kinds get their own scope.
        key_scope = "session.main_loop" if accounting_label == "main_loop_model" else f"session.{id_prefix}"
        request = PlanRequest(
            working_set_revision=target_revision,
            question_id=qid,
            capability_id=capability_id,
            arguments=arguments,
            why={
                "zh": f"补记本轮{label_zh}模型调用的实测成本入统一预算账本（执行已完成，本记录为审计入账，不产生新证据）。",
                "en": f"Record the measured {label_en} model-call cost into the unified budget ledger (execution already completed; this is an audit accounting record, not new evidence).",
            },
            expected_evidence_gain={
                "zh": f"账本 wall/model_calls/tokens 与{label_zh}实际消耗一致；无新增证据。",
                "en": f"Ledger wall/model_calls/tokens match the actual {label_en} consumption; no new evidence.",
            },
            gap_kind="delivery",
            estimated_usage=entry["usage"],
            # Post-hoc record: make no claim about the remaining budget, and keep
            # the planned fingerprint independent of live ledger state so an
            # idempotent replay matches the original planned event exactly.
            estimated_budget_left={
                **{dimension: None for dimension in DIMENSIONS},
                "unknown_dimensions": list(DIMENSIONS),
            },
            coverage_intent=_coverage_intent(qid, wall_s),
            idempotency_key=f"{key_scope}.{suffix}.{int(reentry)}",
            invocation_id=invocation_id,
            permission="read",
        )
        planned = wrapper.plan(request)
        result_payload = {
            "accounting": accounting_label,
            "usage_available": True,
            "model_calls": model_calls,
            "input_tokens": int(usage["input_tokens"]),
            "output_tokens": int(usage["output_tokens"]),
            "wall_s": wall_s,
            "main_loop_run_id": str(main_loop_run_id or ""),
        }
        view = wrapper.execute(
            planned["invocation_id"],
            current_working_set_revision=target_revision,
            precomputed_handler_result=ExecutionOutcome(
                cost_entries=(entry,),
                result=result_payload,
            ),
        )
        if str(view.get("execution_status") or "") != "succeeded":
            _LOG.warning(
                "051 L0.2 main-loop accounting invocation did not succeed for %s turn %s",
                invocations.investigation_id, invocations.turn_id,
            )
            return None
        # The ledger consumes the raw 041 finished event (same shape as the
        # observation hook's invocation-finished ingestion path).
        projection = run_events.project_trace(wrapper._events())
        finished = (projection["invocations"].get(invocation_id) or {}).get("finished")
        if not isinstance(finished, Mapping):
            _LOG.warning(
                "051 L0.2 main-loop accounting finished event missing for %s turn %s",
                invocations.investigation_id, invocations.turn_id,
            )
            return None
        return dict(finished)
    except (InvocationError, BudgetError, run_events.TraceEventError, ValueError) as exc:
        _LOG.warning(
            "051 L0.2 main-loop cost emission skipped for %s turn %s reentry %s: %s: %s",
            getattr(invocations, "investigation_id", ""),
            getattr(invocations, "turn_id", ""),
            reentry, type(exc).__name__, exc,
        )
        return None
    except Exception as exc:  # noqa: BLE001 - 入账失败留痕，绝不阻断答案交付
        _LOG.warning(
            "051 L0.2 main-loop cost emission failed for %s turn %s reentry %s: %s: %s",
            getattr(invocations, "investigation_id", ""),
            getattr(invocations, "turn_id", ""),
            reentry, type(exc).__name__, exc,
        )
        return None


__all__ = [
    "MAIN_LOOP_CAPABILITY_ID",
    "SYNTHESIS_CAPABILITY_ID",
    "build_main_loop_cost_entry",
    "emit_main_loop_cost_event",
    "main_loop_tokens_available",
]
