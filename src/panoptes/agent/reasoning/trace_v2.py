"""Build the v2 public trace without exposing prompts, responses or local paths."""
from __future__ import annotations

from .assertions import TimeAssertion
from .citations import citation_for_observation
from .models import ReasoningState, localized
from .task_contract import build_question_contract


def _candidate(window: dict, *, video_id: str, index_version: str, round_index: int) -> dict:
    start, end = float(window["start_s"]), float(window["end_s"])
    candidate_id = str(window.get("candidate_id") or f"cand_fixed_{round_index}_{start:g}")
    return {
        "candidate_id": candidate_id, "video_id": video_id,
        "slot_id": str(window.get("slot_id") or "slot_event1"),
        "anchor_start_s": float(window.get("anchor_start_s", start)),
        "anchor_end_s": float(window.get("anchor_end_s", end)),
        "start_s": start, "end_s": end, "source": window.get("source") or "index",
        "score": float(window.get("score") or 0.0),
        "score_parts": window.get("score_parts") or {},
        "selection_reason": str(window.get("selection_reason") or "fixed_window_fallback"),
        "dedup_key": str(window.get("dedup_key") or f"{video_id}:{candidate_id}"),
        "index_version": str(window.get("index_version") or index_version),
        "revisit_reason": window.get("revisit_reason"),
    }


def build(state: ReasoningState, *, question: str, video_id: str,
          provenance: list, model_calls: list, coverage: dict,
          candidates_by_round: dict[int, list[dict]], chains_by_round: dict[int, dict],
          assessment_by_round: dict[int, dict], answer: dict, plan_version: str,
          provenance_by_round: dict[int, list]) -> dict:
    contract = build_question_contract(question)
    del provenance  # round-local provenance is the authoritative grouping
    rounds = []
    for legacy in state.rounds:
        index = legacy.round_index + 1
        candidates = [_candidate(item, video_id=video_id, index_version=state.versions.get("segment_index", "none"),
                                 round_index=index)
                      for item in candidates_by_round.get(index, legacy.candidate_windows)]
        observations = [item.as_dict() for item in provenance_by_round.get(index, [])]
        call_ids = [item["model_call_id"] for item in observations if item.get("model_call_id")]
        chain = chains_by_round.get(index) or {"nodes": [], "edges": []}
        nodes = []
        for node_index, node in enumerate(chain.get("nodes") or [], 1):
            if not node.get("evidence_ids"):
                continue
            start = float(node.get("t_s") or 0.0)
            nodes.append({"node_id": str(node.get("node_id") or f"node_{node_index}"),
                          "start_s": start, "end_s": start + 0.001,
                          "label": node.get("label") or localized(node.get("label_zh", "观察"), node.get("label_en", "Observation")),
                          "mode": "observed" if node.get("kind") == "observed" else "inferred",
                          "evidence_ids": node["evidence_ids"]})
        assessment = assessment_by_round.get(index) or {
            "slot_filled": legacy.slot_filled, "slot_total": legacy.slot_total,
            "new_evidence_groups": len({item.get("corroboration_group") for item in observations}),
            "marginal_gain": 0.0, "decision": "stop", "reason": "sufficient",
        }
        rounds.append({"round_index": index,
                       "locate": {"candidate_windows": candidates, "excluded_dedup_keys": []},
                       "observe": {"observations": observations, "model_call_ids": list(dict.fromkeys(call_ids)),
                                   "frames_observed": legacy.frames_observed},
                       "link": {"nodes": nodes, "edges": []}, "assess": assessment,
                       "latency_ms": legacy.latency_ms})
    # Keep citation order identical to the answer's legacy observations.
    citations = []
    for index, item in enumerate(answer.get("citations") or [], 1):
        locator = item.get("locator") or {}
        citations.append(citation_for_observation(
            citation_id=f"cit_{index}", observation_id=str(item["observation_id"]), video_id=video_id,
            start_s=float(locator.get("time") or 0.0), end_s=locator.get("time_end")))
    time_assertions = []
    interpretation = answer.get("interpretation") or {}
    if interpretation.get("time_s") is not None and citations:
        nearest = min(citations, key=lambda item: abs(item["time_s"] - interpretation["time_s"]))
        time_assertions.append(TimeAssertion.observed(
            video_id=video_id, value_s=float(interpretation["time_s"]),
            evidence_ids=[nearest["observation_id"]],
            frame_interval_s=max(0.001, float(interpretation.get("time_error_s") or 1.0) * 2),
        ).as_dict())
    _ACTION_MAP = {
        "reduce_fps": "reduce_fps",
        "merge_or_expand_windows": "merge_or_expand_windows",
        "skip_optional_continuous_validation": "skip_optional_continuous_validation",
        "skip_optional_review": "skip_optional_review",
    }
    degradations = [{
        "code": str(item.get("code") or "degraded"),
        "action": _ACTION_MAP.get(str(item.get("action") or ""), "reduce_fps"),
        "reason": (item["reason_text"] if isinstance(item.get("reason_text"), dict)
                   else localized(str(item.get("reason") or "已降级"), str(item.get("reason") or "Degraded"))),
        "created_at": state.created_at,
    } for item in state.degradations]
    termination_dict = state.termination.as_dict() if state.termination else None
    if termination_dict and any(item.get("code") == "cost_cap_unverifiable" for item in state.degradations):
        termination_dict = {**termination_dict, "reason": "cost_cap_unverifiable"}
    claims = []
    for claim in answer.get("claims") or []:
        citation_ids = [item["citation_id"] for item in citations
                        if item["observation_id"] in set(claim.get("evidence_ids") or [])]
        if citation_ids:
            claims.append({"claim_id": claim["claim_id"], "state": claim["state"],
                           "evidence_ids": claim.get("evidence_ids") or [],
                           "counter_evidence_ids": claim.get("counter_evidence_ids") or [],
                           "citation_ids": citation_ids, "review_status": "pending"})
    premise = interpretation.get("premise_status") or "not_applicable"
    if state.question_type != "T6" and premise == "unknown":
        premise = "not_applicable"
    return {
        "schema_version": "reasoning.trace@2", "run_id": state.run_id,
        "tenant_id": state.tenant_id, "user_id": state.user_id,
        "conversation_id": state.conversation_id, "question_contract": "reasoning.question@2",
        "question_type": contract["question_type"], "evaluation_tags": contract["evaluation_tags"],
        "plan_version": plan_version, "current_answer_version": 1,
        "question": question, "execution_status": "degraded" if state.degradations else "completed",
        "evidence_status": answer.get("evidence_status") or
        ("sufficient" if (answer.get("assessment") or {}).get("sufficient") else "insufficient"),
        "premise_status": premise, "slots": [slot.as_trace_dict() for slot in state.slots],
        "observations": [], "rounds": rounds, "time_assertions": time_assertions,
        "coverage": coverage, "termination": termination_dict,
        "model_calls": [call.as_dict() for call in model_calls],
        "cost": answer.get("cost_v2") or {"call_count": len(model_calls), "vision_call_count": 0,
                                         "input_tokens": None, "output_tokens": None,
                                         "amount": None, "amount_status": "unavailable", "currency": "USD"},
        "versions": {"segment_index": state.versions.get("segment_index", "none"),
                     "prompt": {"observe": "reasoning.observe@1", "interpret": "reasoning.interpret@1"},
                     "model": {"vision": str(state.versions.get("model") or "unknown")},
                     "reasoning": "reasoning.controller@2"},
        "degradations": degradations, "claims": claims, "citations": citations,
        "created_at": state.created_at,
    }
