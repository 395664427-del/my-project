"""054 T023 (D7d): Verifier-judge cost accounting into 041 Trace, 043 BudgetLedger, and ReviewCostProof.

Mirrors :mod:`main_loop_accounting` so indirect ``verifier_judge`` model calls are
recorded as synthetic 041 invocations (``capability_id="session.verifier_judge"``,
``kind="indirect_model"``), ingested into the single 043 ``BudgetLedger``, and
linked as ``ReviewCostAttribution`` rows returned by ``review_cost_proof()``.

Honesty gates (Constitution V):
- When token counts or wall latency are missing (`None`), they stay `None` and
  are listed in ``unknown_dimensions`` — never fabricated as zero.
- ``model_calls`` is always exact (number of actual judge invocations).
- Accounting failures log a warning and never break claim delivery.
"""
from __future__ import annotations

import logging
import re
from collections.abc import Mapping, Sequence
from typing import Any

from .. import run_events
from .budget import DIMENSIONS, BudgetError, BudgetLedger
from .budget_review import ClaimReviewScope, ReviewCostAttribution, ReviewCostError
from .invocation import (
    ExecutionOutcome,
    InvocationError,
    PlanRequest,
    ToolDescriptor,
    ToolInvocationWrapper,
)

_LOG = logging.getLogger(__name__)

VERIFIER_CAPABILITY_ID = "session.verifier_judge"
_ID_SAFE = re.compile(r"[^A-Za-z0-9_-]")
_QUESTION_ID = re.compile(r"^q_[A-Za-z0-9_-]+$")

_INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["turn_id", "reentry", "model_calls"],
    "properties": {
        "turn_id": {"type": "string", "minLength": 1},
        "reentry": {"type": "integer", "minimum": 0},
        "model_calls": {"type": "integer", "minimum": 1},
        "input_tokens": {"type": ["integer", "null"], "minimum": 0},
        "output_tokens": {"type": ["integer", "null"], "minimum": 0},
        "wall_s": {"type": ["number", "null"], "minimum": 0},
    },
    "additionalProperties": False,
}


def _accounting_descriptor() -> ToolDescriptor:
    return ToolDescriptor(
        capability_id=VERIFIER_CAPABILITY_ID,
        capability_version="1.0.0",
        provider_id="builtin.session",
        provider_version="1.0.0",
        input_schema=_INPUT_SCHEMA,
        handler=None,
        permission="read",
        engine="openjiuwen.VerifierJudge",
    )


def _coverage_intent(question_id: str, wall_s: float | None) -> dict[str, Any]:
    return {
        "question_id": question_id,
        "partition": "sampled",
        "window": {
            "t_start": 0.0,
            "t_end": max(float(wall_s or 0.0), 0.001),
            "timebase_id": "tb_verifier",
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


def _aggregate_verifier_usage(entries: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Sum verifier cost rows without fabricating unknown tokens or latency."""
    unknown: list[str] = []

    def _sum_ints(key: str) -> int | None:
        total = 0
        for row in entries:
            val = row.get(key)
            if isinstance(val, bool) or not isinstance(val, int) or val < 0:
                unknown.append(key)
                return None
            total += int(val)
        return total

    input_tokens = _sum_ints("input_tokens")
    output_tokens = _sum_ints("output_tokens")

    wall_total: float | None = 0.0
    for row in entries:
        ms = row.get("wall_ms")
        if isinstance(ms, bool) or not isinstance(ms, (int, float)) or float(ms) < 0:
            unknown.append("wall_s")
            wall_total = None
            break
        assert wall_total is not None
        wall_total += float(ms) / 1000.0
    if wall_total is not None:
        wall_total = round(wall_total, 6)

    return {
        "model_calls": len(entries),
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cpu_s": 0.0,
        "wall_s": wall_total,
        "decoded_frames": 0,
        "storage_bytes": 0,
        "unknown_dimensions": unknown,
    }


def _build_claim_scope(
    claims: Sequence[Any],
    *,
    has_images: bool,
    fallback_manifest_ref: str,
) -> ClaimReviewScope:
    primary = claims[0] if claims else None
    claim_id = str(getattr(primary, "claim_id", "") or "") if primary is not None else ""
    if not claim_id and isinstance(primary, Mapping):
        claim_id = str(primary.get("claim_id") or "")
    claim_id = claim_id or "clm_turn_review"

    raw_rev = getattr(primary, "revision", None) if primary is not None else None
    if raw_rev is None and isinstance(primary, Mapping):
        raw_rev = primary.get("revision")
    claim_revision = max(1, int(raw_rev or 1))

    ev_ids: list[str] = []
    seen_ev: set[str] = set()
    for clm in claims:
        raw_eids = getattr(clm, "evidence_ids", None)
        if raw_eids is None and isinstance(clm, Mapping):
            raw_eids = clm.get("evidence_ids")
        for eid in raw_eids or ():
            s = str(eid or "").strip()
            if s and s not in seen_ev:
                seen_ev.add(s)
                ev_ids.append(s)

    modalities = ("visual",) if has_images else ()
    manifest_refs = () if ev_ids else (fallback_manifest_ref,)
    return ClaimReviewScope(
        claim_id=claim_id,
        claim_revision=claim_revision,
        claim_evidence_ids=tuple(ev_ids),
        actual_evidence_ids=tuple(ev_ids),
        actual_input_manifest_refs=manifest_refs,
        actual_modalities=modalities,
    )


def emit_verifier_cost_events(
    *,
    invocations: ToolInvocationWrapper,
    ledger: BudgetLedger,
    working_set_revision: int,
    question_id: str,
    reentry: int,
    cost_entries: Sequence[Mapping[str, Any]],
    claims: Sequence[Any],
    reviewer_id: str,
    reviewer_version: str,
    model_profile_id: str | None = None,
    parent_invocation_id: str | None = None,
    start_seq: int = 0,
) -> tuple[list[dict[str, Any]], list[ReviewCostAttribution]]:
    """Emit synthetic 041 invocations for verifier_judge calls and return (finished_events, attributions)."""
    rows = [dict(row) for row in (cost_entries or ()) if isinstance(row, Mapping)]
    if not rows:
        return [], []

    suffix = _ID_SAFE.sub("_", str(invocations.turn_id or "turn"))[:96] or "turn"
    qid = str(question_id or "")
    if not _QUESTION_ID.fullmatch(qid):
        qid = "q_verifier_review"

    known_trace_invocations = {
        str(evt.get("invocation_id") or "")
        for evt in invocations._events()
        if isinstance(evt.get("invocation_id"), str) and str(evt.get("invocation_id") or "").startswith("call_")
    }
    has_valid_parent = (
        isinstance(parent_invocation_id, str)
        and parent_invocation_id.startswith("call_")
        and parent_invocation_id in known_trace_invocations
    )
    parent_call_id: str | None = str(parent_invocation_id) if has_valid_parent else None
    operation_kind = "indirect_vlm" if has_valid_parent else "direct_vlm"
    entry_kind = "indirect_model" if has_valid_parent else "direct_model"

    eff_reviewer_id = str(reviewer_id or "verifier")
    eff_reviewer_version = str(reviewer_version or "verifier@1")

    existing_entry_ids = {str(e.get("entry_id") or "") for e in getattr(ledger, "entries", ())}
    seq = max(0, int(start_seq))
    while f"cost_verifier_{suffix}_{int(reentry)}_{seq}" in existing_entry_ids:
        seq += 1

    invocation_id = f"call_verifier_{suffix}_{int(reentry)}_{seq}"
    entry_id = f"cost_verifier_{suffix}_{int(reentry)}_{seq}"

    usage = _aggregate_verifier_usage(rows)
    has_images = any(int(r.get("image_count") or 0) > 0 for r in rows)
    cost_entry = {
        "entry_id": entry_id,
        "kind": entry_kind,
        "capability_id": VERIFIER_CAPABILITY_ID,
        "model_profile_id": model_profile_id,
        "prompt_version": eff_reviewer_version,
        "usage": usage,
    }
    scope = _build_claim_scope(
        claims,
        has_images=has_images,
        fallback_manifest_ref=f"manifest:verifier:{suffix}:{int(reentry)}:{seq}",
    )

    try:
        target_revision = max(1, int(working_set_revision) + 1)
        wrapper = ToolInvocationWrapper(
            invocations.db,
            tenant_id=invocations.tenant_id,
            user_id=invocations.user_id,
            trace_id=invocations.trace_id,
            run_id=invocations.run_id,
            turn_id=invocations.turn_id,
            investigation_id=invocations.investigation_id,
            tools=(_accounting_descriptor(),),
            config_hash=invocations.config_hash,
            ledger=ledger,
            lease_store=invocations.leases,
            clock=invocations.clock,
        )
        arguments = {
            "turn_id": str(invocations.turn_id or ""),
            "reentry": int(reentry),
            "model_calls": usage["model_calls"],
            "input_tokens": usage["input_tokens"],
            "output_tokens": usage["output_tokens"],
            "wall_s": usage["wall_s"],
        }
        request = PlanRequest(
            working_set_revision=target_revision,
            question_id=qid,
            capability_id=VERIFIER_CAPABILITY_ID,
            arguments=arguments,
            why={
                "zh": "补记本轮独立内容复核（verifier_judge）模型调用的实测成本入统一预算账本（审计入账，不产生新证据）。",
                "en": "Record the measured verifier_judge model-call cost into the unified budget ledger (audit accounting record, not new evidence).",
            },
            expected_evidence_gain={
                "zh": "账本 wall/model_calls/tokens 与实际内容复核消耗一致；无新增证据。",
                "en": "Ledger wall/model_calls/tokens match actual verifier consumption; no new evidence.",
            },
            gap_kind="delivery",
            estimated_usage=usage,
            estimated_budget_left={
                **{dimension: None for dimension in DIMENSIONS},
                "unknown_dimensions": list(DIMENSIONS),
            },
            coverage_intent=_coverage_intent(qid, usage["wall_s"]),
            idempotency_key=f"session.verifier_judge.{suffix}.{int(reentry)}.{seq}",
            invocation_id=invocation_id,
            parent_invocation_id=parent_call_id,
            permission="read",
        )
        planned = wrapper.plan(request)
        error_count = sum(1 for r in rows if str(r.get("status") or "") != "ok")
        view = wrapper.execute(
            planned["invocation_id"],
            current_working_set_revision=target_revision,
            precomputed_handler_result=ExecutionOutcome(
                cost_entries=(cost_entry,),
                result={
                    "accounting": "verifier_judge",
                    "model_calls": usage["model_calls"],
                    "input_tokens": usage["input_tokens"],
                    "output_tokens": usage["output_tokens"],
                    "wall_s": usage["wall_s"],
                    "error_calls": error_count,
                },
            ),
        )
        exec_status = str(view.get("execution_status") or "")
        if exec_status != "succeeded":
            _LOG.warning(
                "054 verifier accounting invocation status=%s for %s turn %s",
                exec_status, invocations.investigation_id, invocations.turn_id,
            )
            return [], []
        projection = run_events.project_trace(wrapper._events())
        finished = (projection["invocations"].get(invocation_id) or {}).get("finished")
        if not isinstance(finished, Mapping):
            _LOG.warning(
                "054 verifier accounting finished event missing for %s turn %s",
                invocations.investigation_id, invocations.turn_id,
            )
            return [], []
        attribution = ReviewCostAttribution(
            invocation_id=invocation_id,
            operation=operation_kind,
            scope=scope,
            cost_entry_ids=(entry_id,),
            reviewer_id=eff_reviewer_id,
            reviewer_version=eff_reviewer_version,
            status="succeeded",
            parent_invocation_id=parent_call_id,
        )
        return [dict(finished)], [attribution]
    except (InvocationError, BudgetError, ReviewCostError, run_events.TraceEventError, ValueError) as exc:
        _LOG.warning(
            "054 verifier cost emission skipped for %s turn %s reentry %s: %s: %s",
            getattr(invocations, "investigation_id", ""),
            getattr(invocations, "turn_id", ""),
            reentry, type(exc).__name__, exc,
        )
        return [], []
    except Exception as exc:  # noqa: BLE001 - 入账失败留痕，绝不阻断答案交付
        _LOG.warning(
            "054 verifier cost emission failed for %s turn %s reentry %s: %s: %s",
            getattr(invocations, "investigation_id", ""),
            getattr(invocations, "turn_id", ""),
            reentry, type(exc).__name__, exc,
        )
        return [], []


__all__ = [
    "VERIFIER_CAPABILITY_ID",
    "emit_verifier_cost_events",
]
