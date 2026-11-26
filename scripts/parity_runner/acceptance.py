"""Deterministic acceptance and cap-semantics checks for offline fault injection."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from .common import RunnerError, require

DIRECT_VISUAL_TOOLS = frozenset({"scan", "dense_frames", "zoom"})
UNIFIED_TOOLS = (
    "inspect_video_window",
    "detect_window",
    "measure_gap_window",
    "crop_window",
)


def _number(value: Any, label: str) -> Decimal:
    require(
        not isinstance(value, bool) and isinstance(value, (int, float, Decimal)),
        "INVALID_CAP_NUMBER",
        f"{label} 必须是有限非负数。",
        f"{label} must be a finite non-negative number.",
    )
    try:
        result = Decimal(str(value))
    except InvalidOperation as exc:
        raise RunnerError("INVALID_CAP_NUMBER", "cap 数字无效。", "Invalid cap number.") from exc
    require(
        result.is_finite() and result >= 0,
        "INVALID_CAP_NUMBER",
        f"{label} 必须是有限非负数。",
        f"{label} must be a finite non-negative number.",
    )
    return result


def would_exceed(used: int | float, increment: int | float, cap: int | float) -> bool:
    """Only a proposed action whose *new* total is greater than cap is denied."""
    used_n = _number(used, "used")
    increment_n = _number(increment, "increment")
    cap_n = _number(cap, "cap")
    require(
        increment_n >= 0,
        "INVALID_INCREMENT",
        "新增用量不得为负数。",
        "An increment cannot be negative.",
    )
    return used_n + increment_n > cap_n


def reserve(used: int, increment: int, cap: int, *, label: str) -> int:
    require(
        isinstance(used, int) and not isinstance(used, bool) and used >= 0
        and isinstance(increment, int) and not isinstance(increment, bool) and increment >= 0
        and isinstance(cap, int) and not isinstance(cap, bool) and cap >= 0,
        "INVALID_RESERVATION",
        "计数预留只接受非负整数。",
        "Counter reservations require non-negative integers.",
    )
    if would_exceed(used, increment, cap):
        raise RunnerError(
            "CAP_RESERVATION_DENIED",
            f"{label} 的新增动作会使 used>cap，已在动作前拒绝。",
            f"The proposed {label} action would make used>cap and was denied before execution.",
        )
    return used + increment


def normalize_usage(value: Any) -> dict[str, Any]:
    """Return unknown/null unless both token counts are reliably available.

    In particular, an error-branch payload containing numeric zero is not evidence of
    zero cost. The caller can explicitly mark a genuinely no-model unit separately.
    """
    unknown = {"input_tokens": None, "output_tokens": None, "usage_available": False}
    if not isinstance(value, dict) or value.get("usage_available") is False:
        return unknown
    nested = value.get("usage")
    payload = nested if isinstance(nested, dict) else value
    if isinstance(nested, dict) and nested.get("usage_available") is False:
        return unknown
    input_tokens = payload.get("input_tokens")
    output_tokens = payload.get("output_tokens")
    valid = all(isinstance(v, int) and not isinstance(v, bool) and v >= 0
                for v in (input_tokens, output_tokens))
    if not valid:
        return unknown
    # Numeric zero from a normal-looking/error payload is not self-authenticating.
    # It is accepted only when the producer explicitly attests usage availability.
    if payload.get("usage_available") is not True and input_tokens == 0 and output_tokens == 0:
        return unknown
    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "usage_available": True,
    }


def validate_shared_opsis(facts: dict[str, Any], *, max_model_calls: int = 4) -> list[str]:
    """Validate actual shared-Opsis facts, never output-file presence or prose."""
    candidates = facts.get("p2_candidate_count")
    runs = facts.get("shared_opsis_runs")
    calls = facts.get("react_model_calls")
    events = facts.get("actual_tool_events") or []
    names: list[str] = []
    for item in events:
        if isinstance(item, dict):
            status = str(item.get("status") or "").lower()
            if item.get("executed") is False or item.get("ok") is False or status in {
                "failed", "planned", "rejected", "cancelled", "canceled",
            }:
                continue
            names.append(str(item.get("name") or item.get("tool") or ""))
        else:
            names.append(str(item))
    errors: list[str] = []
    if not isinstance(candidates, int) or isinstance(candidates, bool) or candidates < 0:
        return ["P2_CANDIDATE_COUNT_UNKNOWN"]
    vqa_calls = facts.get("p2_vqa_calls")
    if not isinstance(vqa_calls, int) or isinstance(vqa_calls, bool) or vqa_calls != 0:
        errors.append("P2_VQA_NOT_ALLOWED")
    if candidates == 0:
        if not isinstance(runs, int) or isinstance(runs, bool) or runs != 0:
            errors.append("SHARED_OPSIS_UNEXPECTED_RUN")
        if not isinstance(calls, int) or isinstance(calls, bool) or calls != 0:
            errors.append("SHARED_OPSIS_UNEXPECTED_MODEL_CALL")
        return errors
    if not isinstance(runs, int) or isinstance(runs, bool) or runs != 1:
        errors.append("SHARED_OPSIS_RUN_REQUIRED")
    if not isinstance(calls, int) or isinstance(calls, bool) or not 1 <= calls <= max_model_calls:
        errors.append("SHARED_OPSIS_MODEL_CALL_COUNT_INVALID")
    if not str(facts.get("run_id") or "").strip():
        errors.append("SHARED_OPSIS_RUN_ID_MISSING")
    if "get_p2_evidence" not in names:
        errors.append("GET_P2_EVIDENCE_EVENT_MISSING")
    fallback = facts.get("fallback") or facts.get("agent_error")
    if fallback:
        errors.append("SHARED_OPSIS_FALLBACK_NOT_ACCEPTED")
    return errors


def validate_direct_visual(payload: dict[str, Any]) -> list[str]:
    """Enforce the current require_direct_visual acceptance shape."""
    if payload.get("error"):
        return ["DIRECT_VISUAL_PAYLOAD_ERROR"]
    errors: list[str] = []
    chosen = str(payload.get("evidence_tool") or payload.get("chosen") or "")
    if chosen not in DIRECT_VISUAL_TOOLS:
        errors.append("DIRECT_VISUAL_TOOL_NOT_ACCEPTED")
    if not str(payload.get("observation") or "").strip():
        errors.append("DIRECT_VISUAL_OBSERVATION_MISSING")
    visual = payload.get("direct_visual")
    if not isinstance(visual, dict):
        return errors + ["DIRECT_VISUAL_FACTS_MISSING"]
    call_count = visual.get("call_count")
    if not isinstance(call_count, int) or isinstance(call_count, bool) or call_count != 1:
        errors.append("DIRECT_VISUAL_CALL_COUNT_INVALID")
    frame_count = visual.get("frame_count")
    if not isinstance(frame_count, int) or isinstance(frame_count, bool) or frame_count <= 0:
        errors.append("DIRECT_VISUAL_FRAMES_MISSING")
    timestamps = visual.get("timestamps")
    if not isinstance(timestamps, list) or not isinstance(frame_count, int) or len(timestamps) != frame_count:
        errors.append("DIRECT_VISUAL_FRAME_LIST_INCOMPLETE")
    if visual.get("truncated") is not False:
        errors.append("DIRECT_VISUAL_TRUNCATED")
    usage = normalize_usage(payload.get("usage"))
    if visual.get("usage_available") is not True or not usage["usage_available"]:
        errors.append("DIRECT_VISUAL_USAGE_UNKNOWN")
    elif usage["input_tokens"] <= 0 or usage["output_tokens"] <= 0:
        errors.append("DIRECT_VISUAL_USAGE_NOT_POSITIVE")
    return errors


def build_tool_execution_policy(unit: dict[str, Any]) -> dict[str, Any]:
    allowed = list(unit.get("allowed_tool_ids") or [])
    required = dict(unit.get("required_tool_call_counts") or {})
    required_successful = tuple(unit.get("required_successful_tool_ids") or [])
    parameters = (unit.get("execution") or {}).get("parameters") or {}
    allowed_counts = parameters.get("allowed_tool_call_counts") or {}
    require(
        tuple(allowed) == UNIFIED_TOOLS
        and tuple(required) == UNIFIED_TOOLS
        and required_successful == UNIFIED_TOOLS
        and all(required.get(name) == 1 and allowed_counts.get(name) == 1 for name in UNIFIED_TOOLS)
        and parameters.get("require_direct_visual") is True,
        "UNIFIED_TOOL_POLICY_MISMATCH",
        "unified 必须四工具各一次且 require_direct_visual=true。",
        "Unified requires each of the four tools exactly once and require_direct_visual=true.",
    )
    return {
        "allowed_tool_ids": allowed,
        "required_tool_call_counts": required,
        "require_direct_visual": True,
    }


def record_tool_invocation(policy: dict[str, Any], counts: dict[str, int], name: str) -> int:
    """Count a tool attempt before execution; non-whitelist/repeats fail closed."""
    allowed = set(policy.get("allowed_tool_ids") or [])
    require(
        name in allowed,
        "TOOL_NOT_ALLOWED",
        "工具不在本单元目录白名单内。",
        "The tool is outside this unit's catalog whitelist.",
    )
    required = policy.get("required_tool_call_counts") or {}
    cap = required.get(name)
    require(
        isinstance(cap, int) and not isinstance(cap, bool) and cap >= 0,
        "TOOL_CAP_MISSING",
        "工具缺少逐工具次数上限。",
        "The tool has no per-tool invocation cap.",
    )
    next_count = reserve(int(counts.get(name, 0)), 1, cap, label=f"tool:{name}")
    counts[name] = next_count
    return next_count


def validate_film_structure(facts: dict[str, Any]) -> list[str]:
    """Current zero-token run_build structural gate; cards/titles are out of scope."""
    errors: list[str] = []

    def nonnegative_int(name: str) -> int:
        value = facts.get(name)
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            errors.append(f"FILM_{name.upper()}_INVALID")
            return 0
        return value

    shots = nonnegative_int("shots_total")
    attributed = nonnegative_int("shots_attributed")
    unprocessed = nonnegative_int("shots_unprocessed")
    scenes = nonnegative_int("scenes_total")
    characters = nonnegative_int("characters_total")
    relations = nonnegative_int("relations_total")
    with_evidence = nonnegative_int("relations_with_evidence")
    acts = nonnegative_int("acts_total")
    scenes_with_act = nonnegative_int("scenes_with_act")
    orphan = nonnegative_int("orphan_act_id")
    missing = nonnegative_int("missing_act_id")
    if shots <= 0 or attributed != shots or unprocessed != 0:
        errors.append("FILM_SHOTS_INCOMPLETE")
    if scenes < 2:
        errors.append("FILM_SCENES_INSUFFICIENT")
    if characters <= 0:
        errors.append("FILM_CHARACTERS_MISSING")
    if relations <= 0 or with_evidence != relations:
        errors.append("FILM_RELATION_EVIDENCE_MISSING")
    if acts <= 0 or scenes_with_act != scenes or orphan != 0 or missing != 0:
        errors.append("FILM_ACT_TREE_INCOMPLETE")
    if facts.get("scene_keyframes_decodable") is not True or facts.get("relation_evidence_files_present") is not True:
        errors.append("FILM_EVIDENCE_NOT_DECODABLE")
    if facts.get("assemble_tree_valid") is not True or facts.get("ownership_valid") is not True:
        errors.append("FILM_ASSEMBLE_OR_OWNERSHIP_INVALID")
    return list(dict.fromkeys(errors))
