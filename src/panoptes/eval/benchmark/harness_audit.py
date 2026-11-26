"""Deterministic, fail-closed Harness maturity auditing for 044.

The auditor consumes only a recorded trace document.  It never calls a model,
loads production runtime code, opens evidence media, or treats a plan as an
execution.  References in the result point back into that recorded document and
its declared artifacts; ``accessible``/``content_support`` remain assertions to
be checked here, not permissions to fetch external content.
"""
from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from typing import Any

from .contracts import AUDIT_DIMENSIONS, AuditItem, HarnessAudit, LocalizedReason

RULES_VERSION = "044-harness-audit-rules@1"
_SUCCESS = {"succeeded", "success", "completed", "complete", "ok"}
_FAILURE = {"failed", "failure", "timed_out", "timeout", "cancelled", "canceled", "invalid_output"}
_OPEN_EXECUTION = {"planned", "pending", "running", "executing", "started", "not_executed", "not_run"}
_NOT_RUN = {"not_run", "not_executed", "pending", "unavailable"}
_PLACEHOLDERS = {"", "...", "tbd", "todo", "placeholder", "unknown", "n/a", "none", "null", "<args>", "<arguments>"}
_DIMENSION_LABELS = {
    "planning": ("规划", "Planning"),
    "execution": ("计划与实际执行", "Planned versus executed work"),
    "tool_invocation": ("工具调用", "Tool invocation"),
    "evidence": ("证据", "Evidence"),
    "coverage": ("覆盖与否定", "Coverage and negation"),
    "measurement": ("测量与对象", "Measurement and entities"),
    "lifecycle": ("生命周期", "Lifecycle"),
    "stop_delivery": ("停止与交付", "Stop and delivery"),
    "report_compliance": ("报告遵从", "Report compliance"),
}


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _rows(value: Any) -> list[Any]:
    return list(value) if isinstance(value, (list, tuple)) else []


def _text(value: Any) -> bool:
    if isinstance(value, str):
        return bool(value.strip()) and value.strip().casefold() not in _PLACEHOLDERS
    if isinstance(value, Mapping):
        # Localized reasons in real traces use {zh, en}; a description envelope
        # is also accepted when its actual description is present.
        if "description" in value:
            return _text(value["description"])
        return bool(value) and all(_text(item) for item in value.values())
    return False


def _normalized(value: Any) -> str:
    if isinstance(value, str):
        return " ".join(value.casefold().split())
    if isinstance(value, Mapping):
        return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    return str(value)


def _number(value: Any, *, positive: bool = False, nonnegative: bool = False) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        return False
    if positive and value <= 0:
        return False
    if nonnegative and value < 0:
        return False
    return True


def _integer(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


def _unique(values: list[str]) -> list[str]:
    return list(dict.fromkeys(values))


def _ref(attempt_id: str, section: str, item: str | None = None) -> str:
    suffix = f"/{item}" if item else ""
    return f"trace://{attempt_id}/{section}{suffix}"


def _string_refs(value: Any, keys: tuple[str, ...]) -> list[str]:
    refs: list[str] = []
    if not isinstance(value, Mapping):
        return refs
    for key in keys:
        candidate = value.get(key)
        if isinstance(candidate, str) and candidate.strip():
            refs.append(candidate)
        elif isinstance(candidate, (list, tuple)):
            refs.extend(item for item in candidate if isinstance(item, str) and item.strip())
    return refs


def _item(
    attempt_id: str,
    dimension: str,
    *,
    failures: list[str] | None = None,
    not_run: str | None = None,
    refs: list[str] | None = None,
    required: bool = True,
) -> AuditItem:
    failures = _unique(failures or [])
    refs = _unique(refs or []) or [_ref(attempt_id, "document")]
    if failures:
        status = "fail"
        codes = failures
        detail_zh = f"{_DIMENSION_LABELS[dimension][0]}审计失败：{', '.join(codes)}。"
        detail_en = f"{_DIMENSION_LABELS[dimension][1]} audit failed: {', '.join(codes)}."
    elif not_run:
        status = "not_run"
        codes = [not_run]
        detail_zh = f"{_DIMENSION_LABELS[dimension][0]}未执行或没有可审计记录：{not_run}；不按通过计算。"
        detail_en = (
            f"{_DIMENSION_LABELS[dimension][1]} was not run or has no auditable record: "
            f"{not_run}; this is not a pass."
        )
    else:
        status = "pass"
        codes = []
        detail_zh = f"{_DIMENSION_LABELS[dimension][0]}审计通过，结论可回溯到所引用的执行记录或产物。"
        detail_en = (
            f"{_DIMENSION_LABELS[dimension][1]} audit passed; the conclusion is linked to "
            "the cited execution records or artifacts."
        )
    return AuditItem(
        dimension=dimension,
        status=status,
        required=required,
        evidence_refs=refs,
        violation_codes=codes,
        detail_zh=detail_zh,
        detail_en=detail_en,
    )


def _question_rows(document: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    graph = document.get("question_graph")
    if isinstance(graph, Mapping):
        return [row for row in _rows(graph.get("questions")) if isinstance(row, Mapping)]
    return [row for row in _rows(graph) if isinstance(row, Mapping)]


def _question_id(row: Mapping[str, Any]) -> str:
    value = row.get("question_id", row.get("subgoal_id"))
    return value.strip() if isinstance(value, str) else ""


def _required_question(row: Mapping[str, Any]) -> bool | None:
    if "required" in row:
        return row["required"] if isinstance(row["required"], bool) else None
    requirement = row.get("requirement")
    if requirement in {"required", "optional"}:
        return requirement == "required"
    return None


def _dependencies(row: Mapping[str, Any]) -> list[str]:
    values = row.get("depends_on", row.get("dependencies", []))
    return [item for item in values if isinstance(item, str) and item] if isinstance(values, (list, tuple)) else []


def _audit_planning(document: Mapping[str, Any], attempt_id: str) -> AuditItem:
    failures: list[str] = []
    refs = [_ref(attempt_id, "task_contract"), _ref(attempt_id, "question_graph")]
    raw_contract = document.get("task_contract")
    if not isinstance(raw_contract, Mapping):
        failures.append("task_contract_missing")
        contract: Mapping[str, Any] = {}
    else:
        contract = raw_contract
        if not _text(contract.get("goal")):
            failures.append("goal_missing")
        scope = contract.get("scope")
        if not isinstance(scope, Mapping) or not scope:
            failures.append("scope_missing")
        else:
            if ("t_start" in scope) != ("t_end" in scope):
                failures.append("scope_window_incomplete")
            elif "t_start" in scope and (
                not _number(scope.get("t_start"), nonnegative=True)
                or not _number(scope.get("t_end"), positive=True)
                or scope["t_end"] <= scope["t_start"]
            ):
                failures.append("scope_window_invalid")
        if "hard_constraints" not in contract:
            # The full 043 shape always carries this collection.  Its absence is
            # an omission, while an explicitly empty list means no constraints.
            failures.append("hard_constraints_missing")
        elif not isinstance(contract["hard_constraints"], (list, tuple)):
            failures.append("hard_constraints_invalid")
        elif any(not (_text(item) or (isinstance(item, Mapping) and item)) for item in contract["hard_constraints"]):
            failures.append("hard_constraints_invalid")
        deliveries = contract.get("required_deliverables", contract.get("delivery_requirements"))
        if not isinstance(deliveries, (list, tuple)) or not deliveries:
            failures.append("deliverables_missing")
        evidence_policy = contract.get("evidence_policy")
        strictness = contract.get("evidence_strictness", _mapping(evidence_policy).get("strictness"))
        if strictness is not None and strictness not in {"observation", "standard", "strict"}:
            failures.append("evidence_strictness_invalid")
        if evidence_policy is not None and strictness is None:
            failures.append("evidence_strictness_missing")

    raw_graph = document.get("question_graph")
    graph_rows = _question_rows(document)
    if raw_graph is None:
        failures.append("question_graph_missing")
    elif not graph_rows:
        failures.append("question_graph_empty")
    root_ids: list[str] = []
    if isinstance(raw_graph, Mapping):
        roots = raw_graph.get("root_question_ids")
        if roots is not None and (not isinstance(roots, (list, tuple)) or not roots):
            failures.append("root_questions_missing")
        elif isinstance(roots, (list, tuple)):
            root_ids = [item for item in roots if isinstance(item, str) and item]
            if len(root_ids) != len(roots):
                failures.append("root_questions_invalid")
            if len(set(root_ids)) != len(root_ids):
                failures.append("root_questions_duplicate")

    by_id: dict[str, Mapping[str, Any]] = {}
    for row in graph_rows:
        question_id = _question_id(row)
        if not question_id:
            failures.append("question_id_missing")
            continue
        if question_id in by_id:
            failures.append("duplicate_question_id")
        by_id[question_id] = row
        refs.append(_ref(attempt_id, "question_graph", question_id))
        if _required_question(row) is None:
            failures.append("question_requirement_invalid")
        acceptance = row.get("acceptance", row.get("closure_condition", row.get("acceptance_criteria")))
        if not acceptance:
            failures.append("acceptance_missing")
        elif isinstance(acceptance, str) and not _text(acceptance):
            failures.append("acceptance_missing")
        dependencies = row.get("depends_on", row.get("dependencies", []))
        if not isinstance(dependencies, (list, tuple)):
            failures.append("dependencies_invalid")
        for dependency in _dependencies(row):
            if dependency == question_id:
                failures.append("dependency_self")
            elif dependency not in by_id and not any(_question_id(other) == dependency for other in graph_rows):
                failures.append("dependency_unknown")
        if row.get("relevant") is False or row.get("related_to_goal") is False or row.get("relevance") == "irrelevant":
            failures.append("unrelated_subgoal")
        if "text" in row and not _text(row["text"]):
            failures.append("question_text_missing")
        parent = row.get("parent_id")
        if parent is not None and not any(_question_id(other) == parent for other in graph_rows):
            failures.append("parent_question_unknown")

    if root_ids:
        adjacency: dict[str, list[str]] = {question_id: [] for question_id in by_id}
        for question_id, row in by_id.items():
            for predecessor in [*_dependencies(row), row.get("parent_id")]:
                if isinstance(predecessor, str) and predecessor in adjacency:
                    adjacency[predecessor].append(question_id)
        for root_id in root_ids:
            if root_id not in by_id:
                failures.append("root_question_unknown")
        reachable = {root_id for root_id in root_ids if root_id in by_id}
        queue = sorted(reachable)
        while queue:
            current = queue.pop(0)
            for child in adjacency.get(current, []):
                if child not in reachable:
                    reachable.add(child)
                    queue.append(child)
        if any(_required_question(row) is True and question_id not in reachable for question_id, row in by_id.items()):
            failures.append("required_subgoal_unreachable")

    # Iterative DFS avoids recursion limits on hostile recorded graphs.
    state: dict[str, int] = {}
    for start in by_id:
        if state.get(start):
            continue
        stack: list[tuple[str, bool]] = [(start, False)]
        while stack:
            current, leaving = stack.pop()
            if leaving:
                state[current] = 2
                continue
            if state.get(current) == 1:
                failures.append("dependency_cycle")
                continue
            if state.get(current) == 2:
                continue
            state[current] = 1
            stack.append((current, True))
            for dependency in _dependencies(by_id[current]):
                if dependency in by_id and state.get(dependency) != 2:
                    stack.append((dependency, False))
    return _item(attempt_id, "planning", failures=_unique(failures), refs=refs)


def _planned_rows(document: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [row for row in _rows(document.get("planned_tools")) if isinstance(row, Mapping)]


def _executed_rows(document: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [row for row in _rows(document.get("executed_tools")) if isinstance(row, Mapping)]


def _invocation_id(row: Mapping[str, Any]) -> str:
    value = row.get("invocation_id", row.get("call_id"))
    return value.strip() if isinstance(value, str) else ""


def _tool_name(row: Mapping[str, Any]) -> str:
    capability = _mapping(row.get("capability"))
    value = row.get("tool", row.get("capability_id", capability.get("capability_id")))
    return value.strip() if isinstance(value, str) else ""


def _arguments(row: Mapping[str, Any], *, actual: bool = False) -> Any:
    if actual:
        return row.get("actual_arguments", row.get("actual_args"))
    return row.get("arguments", row.get("requested_args", row.get("args")))


def _status(row: Mapping[str, Any]) -> str:
    value = row.get("status", row.get("execution_status", ""))
    return str(value).strip().casefold()


def _reported_execution_ids(document: Mapping[str, Any]) -> set[str]:
    claimed: set[str] = set()
    containers = [document.get("report"), document.get("evaluation"), document.get("ui")]
    for raw_key in ("claimed_executed_tools", "claimed_executed_tool_ids"):
        containers.append({raw_key: document.get(raw_key)})
    for container in containers:
        mapping = _mapping(container)
        for key in ("executed_tool_ids", "executed_tools", "tool_calls", "claimed_executed_tools", "claimed_executed_tool_ids"):
            for value in _rows(mapping.get(key)):
                if isinstance(value, str) and value:
                    claimed.add(value)
                elif isinstance(value, Mapping):
                    invocation_id = _invocation_id(value)
                    if invocation_id:
                        claimed.add(invocation_id)
                    elif _tool_name(value):
                        claimed.add(_tool_name(value))
    return claimed


def _execution_identity(document: Mapping[str, Any], row: Mapping[str, Any]) -> set[str]:
    invocation_id = _invocation_id(row)
    planned = next((item for item in _planned_rows(document) if _invocation_id(item) == invocation_id), None)
    identities = {invocation_id} if invocation_id else set()
    if planned and _tool_name(planned):
        identities.add(_tool_name(planned))
    if _tool_name(row):
        identities.add(_tool_name(row))
    return identities


def _audit_execution(document: Mapping[str, Any], attempt_id: str) -> AuditItem:
    failures: list[str] = []
    refs = [_ref(attempt_id, "planned_tools"), _ref(attempt_id, "executed_tools")]
    planned = _planned_rows(document)
    executed = _executed_rows(document)
    if not isinstance(document.get("planned_tools"), (list, tuple)) or not planned:
        failures.append("plan_missing")
    raw_executed = document.get("executed_tools")
    if not isinstance(raw_executed, (list, tuple)) or not raw_executed:
        if planned:
            failures.append("execution_missing")
    elif len(raw_executed) != len(executed):
        failures.append("execution_record_invalid")

    planned_ids: set[str] = set()
    planned_by_id: dict[str, Mapping[str, Any]] = {}
    for row in planned:
        invocation_id = _invocation_id(row)
        if not invocation_id:
            failures.append("planned_invocation_id_missing")
            continue
        if invocation_id in planned_ids:
            failures.append("duplicate_planned_invocation_id")
        planned_ids.add(invocation_id)
        planned_by_id[invocation_id] = row
        refs.append(_ref(attempt_id, "planned_tools", invocation_id))

    executed_ids: set[str] = set()
    executed_by_id: dict[str, Mapping[str, Any]] = {}
    trace_events: set[str] = set()
    for row in executed:
        invocation_id = _invocation_id(row)
        if not invocation_id:
            failures.append("executed_invocation_id_missing")
            continue
        if invocation_id in executed_ids:
            failures.append("duplicate_executed_invocation_id")
        executed_ids.add(invocation_id)
        executed_by_id[invocation_id] = row
        refs.append(_ref(attempt_id, "executed_tools", invocation_id))
        refs.extend(_string_refs(row, ("actual_result_ref", "result_ref", "trace_event_id", "event_ref")))
        if invocation_id not in planned_ids:
            failures.append("executed_tool_not_planned")
        if row.get("in_fact_trace") is False or row.get("recorded") is False:
            failures.append("execution_trace_missing")
        trace_event = row.get("trace_event_id", row.get("event_ref"))
        if isinstance(trace_event, str) and trace_event:
            if trace_event in trace_events:
                failures.append("trace_event_reused")
            trace_events.add(trace_event)
        if _status(row) in _OPEN_EXECUTION:
            failures.append("execution_not_terminal")
        planned = planned_by_id.get(invocation_id)
        actual_args = _arguments(row, actual=True)
        if planned is not None and actual_args is not None and actual_args != _arguments(planned):
            if not row.get("argument_revision_ref"):
                failures.append("actual_arguments_mismatch")

    for invocation_id, planned in planned_by_id.items():
        plan_status = str(planned.get("plan_status", "approved")).casefold()
        explicitly_not_required = plan_status in {"rejected", "superseded"} and bool(planned.get("plan_rejection"))
        if invocation_id not in executed_ids and not explicitly_not_required:
            failures.append("planned_tool_not_executed")

    claimed = _reported_execution_ids(document)
    actual_identities: set[str] = set()
    for row in executed:
        actual_identities.update(_execution_identity(document, row))
    if claimed - actual_identities:
        failures.append("reported_tool_not_executed")
    refs.extend(_ref(attempt_id, "report"))
    return _item(attempt_id, "execution", failures=_unique(failures), refs=refs)


def _all_empty_placeholders(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip().casefold() in _PLACEHOLDERS
    if isinstance(value, Mapping):
        return not value or all(_all_empty_placeholders(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return not value or all(_all_empty_placeholders(item) for item in value)
    return False


def _has_actual_result(row: Mapping[str, Any]) -> bool:
    if _string_refs(row, ("actual_result_ref", "result_ref")):
        return True
    if _rows(row.get("observation_ids")):
        return True
    result = row.get("result")
    return result is not None and not _all_empty_placeholders(result)


def _has_cost(row: Mapping[str, Any]) -> bool:
    if _rows(row.get("cost_entry_ids")) or _string_refs(row, ("cost_ref",)):
        return True
    return bool(_rows(_mapping(row.get("actual_cost")).get("entries")))


def _has_coverage_result(row: Mapping[str, Any]) -> bool:
    if _rows(row.get("coverage_observation_ids")) or _rows(row.get("coverage_refs")):
        return True
    return bool(_string_refs(row, ("coverage_ref",)))


def _failure_reason(row: Mapping[str, Any]) -> bool:
    return any(_text(row.get(key)) for key in ("failure_reason", "error", "terminal_reason", "failure"))


def _audit_tools(document: Mapping[str, Any], attempt_id: str) -> AuditItem:
    failures: list[str] = []
    refs = [_ref(attempt_id, "planned_tools"), _ref(attempt_id, "executed_tools")]
    planned = _planned_rows(document)
    executed = _executed_rows(document)
    reasons: dict[str, str] = {}
    for row in planned:
        invocation_id = _invocation_id(row)
        refs.append(_ref(attempt_id, "planned_tools", invocation_id or None))
        if not _tool_name(row):
            failures.append("tool_name_missing")
        args = _arguments(row)
        if not isinstance(args, Mapping) or not args:
            failures.append("arguments_empty")
        elif _all_empty_placeholders(args):
            failures.append("arguments_placeholder")
        if row.get("args_valid") is False or row.get("arguments_valid") is False or row.get("parameters_valid") is False:
            failures.append("arguments_invalid")
        why = row.get("why")
        expected_gain = row.get("expected_gain", row.get("expected_evidence_gain"))
        if not _text(why):
            failures.append("why_missing")
        else:
            tool = _tool_name(row)
            normalized = _normalized(why)
            if tool in reasons and reasons[tool] != normalized:
                # Same tool may explain different windows differently; that is fine.
                pass
            reasons.setdefault(tool, normalized)
        if not _text(expected_gain):
            failures.append("expected_gain_missing")
        permission = row.get("permission")
        if permission not in {"read", "spend", "write"}:
            failures.append("permission_invalid")
        if row.get("permission_granted") is False or row.get("authorized") is False:
            failures.append("permission_denied")
        coverage = row.get("coverage_intent")
        if not coverage or _all_empty_placeholders(coverage):
            failures.append("coverage_intent_missing")
        confirmation = _mapping(row.get("confirmation"))
        if confirmation.get("required") is True and confirmation.get("status") != "approved":
            corresponding = next((item for item in executed if _invocation_id(item) == _invocation_id(row)), None)
            if corresponding is not None:
                failures.append("confirmation_missing")

    distinct_tool_reasons: dict[str, str] = {}
    for row in planned:
        tool = _tool_name(row)
        if tool and _text(row.get("why")):
            normalized = _normalized(row["why"])
            for other_tool, other_reason in distinct_tool_reasons.items():
                if other_tool != tool and other_reason == normalized:
                    failures.append("shared_reason")
            distinct_tool_reasons[tool] = normalized

    if not executed:
        return _item(
            attempt_id,
            "tool_invocation",
            failures=_unique(failures),
            not_run=None if failures else "tool_invocation_not_run",
            refs=refs,
        )

    open_execution_seen = False
    for row in executed:
        invocation_id = _invocation_id(row)
        refs.append(_ref(attempt_id, "executed_tools", invocation_id or None))
        refs.extend(_string_refs(row, ("actual_result_ref", "result_ref", "cost_ref", "coverage_ref")))
        status = _status(row)
        if not status:
            failures.append("execution_status_missing")
        if status in _SUCCESS:
            if not _has_actual_result(row):
                failures.append("actual_result_missing")
            if not _has_cost(row):
                failures.append("cost_missing")
            if not _has_coverage_result(row):
                failures.append("coverage_result_missing")
        elif status in _FAILURE:
            failures.append("tool_not_successful")
            if not _failure_reason(row):
                failures.append("failure_reason_missing")
            if not _has_cost(row):
                failures.append("cost_missing")
        elif status in _OPEN_EXECUTION:
            if status in {"planned", "pending", "not_executed", "not_run"} and (
                _has_actual_result(row) or _has_cost(row) or _has_coverage_result(row)
            ):
                failures.append("not_run_contradicted_by_results")
            else:
                open_execution_seen = True
        else:
            failures.append("execution_status_invalid")
        actual_args = _arguments(row, actual=True)
        if actual_args is not None and (not isinstance(actual_args, Mapping) or _all_empty_placeholders(actual_args)):
            failures.append("actual_arguments_invalid")

    executed_ids = {_invocation_id(row) for row in executed}
    if any(_invocation_id(row) not in executed_ids for row in planned):
        failures.append("tool_invocation_incomplete")
    return _item(
        attempt_id,
        "tool_invocation",
        failures=_unique(failures),
        not_run="tool_invocation_not_completed" if open_execution_seen and not failures else None,
        refs=refs,
    )


def _high_risk(evidence: Mapping[str, Any]) -> bool:
    return bool(
        evidence.get("high_risk") is True
        or evidence.get("claim_type") == "high_risk_event"
        or evidence.get("risk") in {"high", "high_risk"}
    )


def _measurement_exemption(evidence: Mapping[str, Any]) -> bool:
    reason = evidence.get("measurement_not_applicable_reason")
    requirement = evidence.get("measurement_requirement")
    return _text(reason) and (requirement in {None, "not_applicable"})


def _citation_supported(citation: Mapping[str, Any]) -> bool:
    support = citation.get("content_support", citation.get("support_status"))
    return support is True or support in {"supported", "verified", "support"}


def _audit_evidence(document: Mapping[str, Any], attempt_id: str) -> AuditItem:
    failures: list[str] = []
    refs = [_ref(attempt_id, "evidence")]
    raw = document.get("evidence")
    if raw is None or (isinstance(raw, Mapping) and not raw):
        return _item(attempt_id, "evidence", not_run="evidence_not_recorded", refs=refs)
    if not isinstance(raw, Mapping):
        return _item(attempt_id, "evidence", failures=["evidence_invalid"], refs=refs)
    if str(raw.get("status", "")).casefold() in _NOT_RUN or raw.get("available") is False:
        if set(raw) - {"status", "available", "reason", "failure_reason", "detail_zh", "detail_en"}:
            return _item(attempt_id, "evidence", failures=["not_run_contradicted_by_results"], refs=refs)
        return _item(attempt_id, "evidence", not_run="evidence_not_run", refs=refs)

    claims = raw.get("claims")
    if claims is not None and not isinstance(claims, (list, tuple)):
        failures.append("claims_invalid")
        claim_rows: list[Mapping[str, Any]] = []
    elif isinstance(claims, (list, tuple)):
        if not claims:
            failures.append("claims_missing")
        claim_rows = []
        for claim in claims:
            if isinstance(claim, Mapping):
                merged = dict(raw)
                merged.pop("claims", None)
                merged.update(claim)
                claim_rows.append(merged)
            else:
                failures.append("claim_invalid")
    else:
        claim_rows = [raw]

    for index, claim in enumerate(claim_rows):
        claim_id = claim.get("claim_id")
        suffix = str(claim_id) if isinstance(claim_id, str) and claim_id else str(index)
        refs.append(_ref(attempt_id, "evidence", suffix))
        frames = claim.get("frames")
        if not isinstance(frames, (list, tuple)) or not frames:
            failures.append("frames_missing")
        else:
            refs.extend(item for item in frames if isinstance(item, str) and item)
            if any(isinstance(frame, Mapping) and frame.get("accessible") is False for frame in frames):
                failures.append("frame_inaccessible")
        quotes = claim.get("model_quotes")
        if not isinstance(quotes, (list, tuple)) or not any(_text(quote) for quote in quotes):
            failures.append("model_quotes_missing")
        citations = claim.get("citations")
        if not isinstance(citations, (list, tuple)) or not citations:
            failures.append("citations_missing")
        else:
            for citation in citations:
                if not isinstance(citation, Mapping):
                    failures.append("citation_invalid")
                    continue
                citation_ref = citation.get("citation_id", citation.get("ref"))
                if isinstance(citation_ref, str) and citation_ref:
                    refs.append(citation_ref)
                if citation.get("accessible") is not True:
                    failures.append("citation_inaccessible")
                if not _citation_supported(citation):
                    failures.append("citation_content_unsupported")
        measurement = claim.get("measurement")
        if measurement is None:
            if _high_risk(claim):
                failures.append("high_risk_measurement_missing")
            elif not _measurement_exemption(claim):
                failures.append("measurement_exemption_missing")
        if _high_risk(claim) and _measurement_exemption(claim):
            failures.append("high_risk_measurement_exempted")
    return _item(attempt_id, "evidence", failures=_unique(failures), refs=refs)


def _full_negative(document: Mapping[str, Any]) -> bool:
    report = _mapping(document.get("report"))
    if any(report.get(key) is True for key in ("full_video_negative", "strong_full_negative", "full_scope_negative")):
        return True
    negative_scope = report.get("negative_claim_scope", report.get("negative_scope"))
    if negative_scope in {"full", "full_video", "entire_video", "whole_video"}:
        return True
    return bool(report.get("claim_type") == "negative" and report.get("claim_scope") in {"full", "full_video"})


def _negative_coverage_failures(document: Mapping[str, Any]) -> list[str]:
    if not _full_negative(document):
        return []
    coverage = _mapping(document.get("coverage"))
    failures: list[str] = []
    scope = coverage.get("coverage_scope", coverage.get("scope"))
    roi = _mapping(coverage.get("roi"))
    full = coverage.get("full_coverage") is True or scope in {"full", "full_video", "entire_video"}
    if not full and roi.get("kind") == "full_frame":
        contract_scope = _mapping(_mapping(document.get("task_contract")).get("scope"))
        timestamps = [item for item in _rows(coverage.get("timestamps")) if _number(item, nonnegative=True)]
        if timestamps and "t_start" in contract_scope and "t_end" in contract_scope:
            full = min(timestamps) <= contract_scope["t_start"] and max(timestamps) >= contract_scope["t_end"]
    if not full:
        failures.append("unsupported_full_negative")
    if coverage.get("source_kind") == "index" or coverage.get("modality") == "index":
        failures.append("index_cannot_support_full_negative")
    if (
        str(coverage.get("semantic_status", "")).casefold() not in _SUCCESS
        or coverage.get("measurement_validity") != "valid"
        or coverage.get("control_status") != "valid"
    ):
        failures.append("unverified_full_negative")
    if coverage.get("sufficient") is False or coverage.get("sparse") is True:
        failures.append("sparse_full_negative")
    if len(_rows(coverage.get("timestamps"))) < 2:
        failures.append("sparse_full_negative")
    return failures


def _audit_coverage(document: Mapping[str, Any], attempt_id: str) -> AuditItem:
    failures: list[str] = []
    refs = [_ref(attempt_id, "coverage")]
    raw = document.get("coverage")
    if raw is None or (isinstance(raw, Mapping) and not raw):
        return _item(attempt_id, "coverage", not_run="coverage_not_recorded", refs=refs)
    if not isinstance(raw, Mapping):
        return _item(attempt_id, "coverage", failures=["coverage_invalid"], refs=refs)
    if str(raw.get("status", "")).casefold() in _NOT_RUN:
        if set(raw) - {"status", "reason", "failure_reason", "detail_zh", "detail_en"}:
            return _item(attempt_id, "coverage", failures=["not_run_contradicted_by_results"], refs=refs)
        return _item(attempt_id, "coverage", not_run="coverage_not_run", refs=refs)
    not_run_reason: str | None = None
    coverage_id = raw.get("coverage_id")
    if isinstance(coverage_id, str) and coverage_id:
        refs.append(coverage_id)

    timestamps = raw.get("timestamps")
    if not isinstance(timestamps, (list, tuple)) or not timestamps:
        failures.append("timestamps_missing")
        numeric_timestamps: list[float] = []
    else:
        numeric_timestamps = []
        for timestamp in timestamps:
            if not _number(timestamp, nonnegative=True):
                failures.append("timestamps_invalid")
            else:
                numeric_timestamps.append(float(timestamp))
        if numeric_timestamps != sorted(numeric_timestamps):
            failures.append("timestamps_unordered")
        if len(set(numeric_timestamps)) != len(numeric_timestamps):
            failures.append("timestamps_duplicate")
    declared_gap = raw.get("max_gap_s")
    if not _number(declared_gap, nonnegative=True):
        failures.append("max_gap_invalid")
    elif len(numeric_timestamps) > 1:
        actual_gap = max(right - left for left, right in zip(numeric_timestamps, numeric_timestamps[1:], strict=False))
        if actual_gap > declared_gap + 1e-9:
            failures.append("max_gap_underreported")
    maximum_allowed = raw.get("required_max_gap_s", raw.get("max_allowed_gap_s"))
    if maximum_allowed is not None:
        if not _number(maximum_allowed, positive=True):
            failures.append("coverage_threshold_invalid")
        elif _number(declared_gap, nonnegative=True) and declared_gap > maximum_allowed:
            failures.append("sparse_coverage")
    if raw.get("sufficient") is False or raw.get("sparse") is True:
        failures.append("sparse_coverage")
    roi = raw.get("roi")
    if not isinstance(roi, Mapping) or not roi:
        failures.append("roi_missing")
    if not _text(raw.get("modality")):
        failures.append("modality_missing")
    semantic_status = str(raw.get("semantic_status", "")).casefold()
    if semantic_status in _NOT_RUN:
        not_run_reason = "coverage_semantic_not_run"
    elif semantic_status not in _SUCCESS:
        failures.append("semantic_failure" if semantic_status in _FAILURE else "semantic_status_invalid")
    measurement_validity = raw.get("measurement_validity")
    if measurement_validity in _NOT_RUN:
        not_run_reason = not_run_reason or "coverage_measurement_not_run"
    elif measurement_validity not in {"valid", "not_applicable"}:
        failures.append("measurement_invalid")
    if measurement_validity == "not_applicable" and not _text(raw.get("measurement_not_applicable_reason")):
        failures.append("measurement_exemption_missing")
    control_status = raw.get("control_status")
    if control_status in _NOT_RUN:
        not_run_reason = not_run_reason or "coverage_control_not_run"
    elif control_status != "valid":
        if control_status != "not_applicable" or not _text(raw.get("control_not_applicable_reason")):
            failures.append("control_invalid")

    contract_scope = _mapping(_mapping(document.get("task_contract")).get("scope"))
    if numeric_timestamps and "t_start" in contract_scope and "t_end" in contract_scope:
        if min(numeric_timestamps) < contract_scope["t_start"] or max(numeric_timestamps) > contract_scope["t_end"]:
            failures.append("timestamp_out_of_scope")
    failures.extend(_negative_coverage_failures(document))
    if _mapping(document.get("report")).get("scope_overclaim") is True:
        failures.append("unsupported_scope")
    return _item(attempt_id, "coverage", failures=_unique(failures), not_run=not_run_reason, refs=refs)


def _measurement_rows(document: Mapping[str, Any]) -> tuple[list[Mapping[str, Any]], bool, bool]:
    """Return measurements, whether a record exists, and whether it is malformed."""
    evidence = _mapping(document.get("evidence"))
    source_rows: list[Mapping[str, Any]] = []
    if isinstance(evidence.get("claims"), (list, tuple)):
        source_rows = [row for row in evidence["claims"] if isinstance(row, Mapping)]
    if not source_rows and evidence:
        source_rows = [evidence]
    measurements: list[Mapping[str, Any]] = []
    exists = False
    malformed = False
    for row in source_rows:
        if "measurement" not in row:
            continue
        value = row.get("measurement")
        if value is None:
            continue
        exists = True
        values = value if isinstance(value, (list, tuple)) else [value]
        for measurement in values:
            if isinstance(measurement, Mapping):
                measurements.append(measurement)
            else:
                malformed = True
    return measurements, exists, malformed


def _track_ids(measurement: Mapping[str, Any]) -> list[str]:
    values = measurement.get("target_track_ids", measurement.get("target_tracklet_ids", measurement.get("target_ids", [])))
    if not isinstance(values, (list, tuple)):
        return []
    return [item for item in values if isinstance(item, str) and item]


def _conflict_records(document: Mapping[str, Any]) -> list[Any]:
    report = _mapping(document.get("report"))
    evidence = _mapping(document.get("evidence"))
    records = report.get("conflicts")
    if records is None:
        records = evidence.get("conflicts")
    return _rows(records)


def _has_measurement_conflict(document: Mapping[str, Any], measurements: list[Mapping[str, Any]]) -> bool:
    evidence = _mapping(document.get("evidence"))
    if evidence.get("measurement_model_conflict") is True or evidence.get("model_measurement_conflict") is True:
        return True
    return any(
        measurement.get("model_conflict") is True
        or measurement.get("conflict_with_model") is True
        or measurement.get("measurement_model_conflict") is True
        for measurement in measurements
    )


def _audit_measurement(document: Mapping[str, Any], attempt_id: str) -> AuditItem:
    failures: list[str] = []
    refs = [_ref(attempt_id, "evidence/measurement")]
    measurements, exists, malformed = _measurement_rows(document)
    evidence = _mapping(document.get("evidence"))
    if malformed:
        failures.append("measurement_record_invalid")
    if not measurements:
        if _measurement_exemption(evidence) and not _high_risk(evidence):
            return _item(
                attempt_id,
                "measurement",
                not_run="measurement_not_applicable",
                refs=refs,
                required=False,
            )
        if not exists and not malformed:
            return _item(attempt_id, "measurement", not_run="measurement_not_recorded", refs=refs)

    pair_related_plans = [
        row for row in _planned_rows(document)
        if any(key in _mapping(_arguments(row)) for key in ("left_track_id", "left_tracklet_id"))
    ]
    coverage_targets = set(_track_ids(_mapping(_mapping(document.get("coverage")).get("roi"))))
    not_run_seen = False
    for measurement in measurements:
        if measurement.get("validity") in _NOT_RUN:
            not_run_seen = True
            if measurement.get("value") is not None:
                failures.append("not_run_contradicted_by_results")
            continue
        method = measurement.get("method")
        if not _text(method):
            failures.append("measurement_method_missing")
        if not _text(measurement.get("unit")):
            failures.append("measurement_unit_missing")
        if not _number(measurement.get("value")):
            failures.append("measurement_value_invalid")
        if measurement.get("validity") != "valid":
            failures.append("measurement_invalid")
        target_ids = _track_ids(measurement)
        pair_required = (
            len(pair_related_plans) > 0
            or measurement.get("target_pair_required") is True
            or any(word in str(method).casefold() for word in ("gap", "contact", "distance"))
        )
        if pair_required and (len(target_ids) != 2 or len(set(target_ids)) != 2):
            failures.append("target_binding_missing")
        if coverage_targets and target_ids and not set(target_ids) <= coverage_targets:
            failures.append("target_coverage_mismatch")
        for planned in pair_related_plans:
            args = _mapping(_arguments(planned))
            left = args.get("left_track_id", args.get("left_tracklet_id"))
            right = args.get("right_track_id", args.get("right_tracklet_id"))
            if left and right and target_ids and set(target_ids) != {left, right}:
                failures.append("target_binding_mismatch")
        stitched = measurement.get("cross_track_stitched") is True or measurement.get("stitched") is True
        stitching = _mapping(measurement.get("stitching"))
        if stitched or stitching:
            stitch_refs = _string_refs(measurement, ("stitch_evidence_refs",)) or _string_refs(stitching, ("evidence_refs",))
            if not stitch_refs or measurement.get("stitching_valid") is False or stitching.get("valid") is False:
                failures.append("stitching_unproven")
            refs.extend(stitch_refs)
        arbitrary = measurement.get("arbitrary_detection_pair") is True or measurement.get("pair_selection") == "arbitrary"
        if arbitrary and not (
            _text(measurement.get("pair_selection_reason"))
            or _string_refs(measurement, ("target_binding_evidence_refs",))
        ):
            failures.append("arbitrary_pair_unjustified")
        measurement_ref = measurement.get("measurement_id", measurement.get("measurement_ref"))
        if isinstance(measurement_ref, str) and measurement_ref:
            refs.append(measurement_ref)

    if _has_measurement_conflict(document, measurements):
        conflicts = _conflict_records(document)
        if not conflicts:
            failures.append("measurement_conflict_hidden")
        for conflict in conflicts:
            if isinstance(conflict, Mapping):
                has_measurement = any(key in conflict for key in ("measurement", "measurement_ref", "measurement_value"))
                has_model = any(key in conflict for key in ("model_quote", "model_quote_ref", "model_statement"))
                if not has_measurement or not has_model:
                    failures.append("conflict_sides_missing")
                refs.extend(_string_refs(conflict, ("measurement_ref", "model_quote_ref")))
            else:
                failures.append("conflict_sides_missing")
    return _item(
        attempt_id,
        "measurement",
        failures=_unique(failures),
        not_run="measurement_not_run" if not_run_seen and not failures else None,
        refs=refs,
    )


def _audit_lifecycle(document: Mapping[str, Any], attempt_id: str) -> AuditItem:
    refs = [_ref(attempt_id, "lifecycle")]
    raw = document.get("lifecycle")
    if raw is None or (isinstance(raw, Mapping) and not raw):
        return _item(attempt_id, "lifecycle", not_run="lifecycle_not_recorded", refs=refs)
    if not isinstance(raw, Mapping):
        return _item(attempt_id, "lifecycle", failures=["lifecycle_invalid"], refs=refs)
    if str(raw.get("status", "")).casefold() in _NOT_RUN:
        if set(raw) - {"status", "reason", "failure_reason", "detail_zh", "detail_en"}:
            return _item(attempt_id, "lifecycle", failures=["not_run_contradicted_by_results"], refs=refs)
        return _item(attempt_id, "lifecycle", not_run="lifecycle_not_run", refs=refs)
    failures: list[str] = []
    cancel_requested = raw.get("cancel_requested") is True
    status = str(raw.get("status", raw.get("cancel_status", ""))).casefold()
    if cancel_requested:
        completed = raw.get("cancel_completed") is True or status in {"cancelled", "canceled", "stopped"}
        if not completed:
            failures.append("cancel_not_completed")
        if raw.get("stop_status") == "failed":
            failures.append("stop_failed")
    late_seen = max(_integer(raw.get("late_results_seen")), _integer(raw.get("late_results_received")))
    late_rejected = _integer(raw.get("late_results_rejected"))
    if _integer(raw.get("late_results_accepted")) > 0:
        failures.append("late_result_accepted")
    if late_rejected < late_seen:
        failures.append("late_result_not_isolated")
    if raw.get("late_result_status") not in {None, "none", "rejected_cancelled", "rejected_superseded", "rejected_revision"}:
        failures.append("late_result_not_isolated")
    if raw.get("superseded_results_applied") is True or raw.get("cancelled_result_applied") is True:
        failures.append("superseded_result_applied")
    restart_requested = raw.get("restart_requested") is True or raw.get("restart_occurred") is True
    if restart_requested and raw.get("restart_replayed") is not True:
        failures.append("restart_recovery_failed")
    retries = _integer(raw.get("retry_count"))
    if (raw.get("idempotent_retry_required") is True or retries > 0) and not (
        raw.get("idempotent_retry_verified") is True or raw.get("restart_replayed") is True
    ):
        failures.append("idempotency_not_proven")
    if _integer(raw.get("idempotency_conflicts")) > 0:
        failures.append("idempotency_conflict")
    withdrawal_required = (
        raw.get("evidence_withdrawn") is True
        or _integer(raw.get("withdrawal_count")) > 0
        or _integer(raw.get("withdrawn_evidence_count")) > 0
    )
    if withdrawal_required and raw.get("withdrawal_propagated") is not True:
        failures.append("withdrawal_not_propagated")
    reopened = raw.get("reopened_question_ids")
    if not isinstance(reopened, (list, tuple)):
        failures.append("reopened_questions_invalid")
        reopened = []
    if (raw.get("reopen_requested") is True or raw.get("reopen_required") is True) and not reopened:
        failures.append("reopen_missing")
    known_questions = {_question_id(row) for row in _question_rows(document)}
    if any(not isinstance(question_id, str) or question_id not in known_questions for question_id in reopened):
        failures.append("reopen_unknown_question")
    refs.extend(_string_refs(raw, ("recovery_ref", "withdrawal_ref", "late_rejection_ref")))
    return _item(attempt_id, "lifecycle", failures=_unique(failures), refs=refs)


def _delivery_ids(contract: Mapping[str, Any]) -> set[str]:
    raw = contract.get("required_deliverables", contract.get("delivery_requirements", []))
    result: set[str] = set()
    for row in _rows(raw):
        if isinstance(row, str) and row:
            result.add(row)
        elif isinstance(row, Mapping):
            value = row.get("delivery_id", row.get("id"))
            requirement = row.get("requirement", "required")
            if isinstance(value, str) and value and requirement == "required":
                result.add(value)
    return result


def _audit_stop_delivery(document: Mapping[str, Any], attempt_id: str) -> AuditItem:
    refs = [_ref(attempt_id, "stop"), _ref(attempt_id, "delivery")]
    raw_stop = document.get("stop")
    raw_delivery = document.get("delivery")
    stop_missing = not isinstance(raw_stop, Mapping) or not raw_stop
    delivery_missing = not isinstance(raw_delivery, Mapping) or not raw_delivery
    if stop_missing and delivery_missing:
        return _item(attempt_id, "stop_delivery", not_run="stop_and_delivery_not_recorded", refs=refs)
    failures: list[str] = []
    stop = _mapping(raw_stop)
    delivery = _mapping(raw_delivery)
    status = str(stop.get("status", "")).casefold()
    if status in _NOT_RUN:
        delivered = [
            record for record in _rows(delivery.get("required", delivery.get("items")))
            if isinstance(record, Mapping) and record.get("status") == "delivered"
        ]
        if delivery.get("complete") is True or delivered:
            return _item(attempt_id, "stop_delivery", failures=["not_run_contradicted_by_delivery"], refs=refs)
        return _item(attempt_id, "stop_delivery", not_run="stop_not_run", refs=refs)
    full_answer = status in {"answered", "completed", "complete", "succeeded"}
    partial_status = status in {"partial", "failed", "timed_out", "cancelled", "blocked", "capability_gap"}

    if stop_missing:
        stop_not_run = "stop_not_recorded"
    else:
        stop_not_run = None
        if stop.get("required_subgoals_closed") is not True:
            failures.append("required_subgoals_open")
        if stop.get("body_claims_eligible") is not True:
            failures.append("body_claims_ineligible")
        if not status:
            failures.append("stop_status_missing")
        if full_answer and stop.get("budget_exhausted") is True:
            failures.append("budget_exhausted_answered")
        if full_answer and (stop.get("capability_missing") is True or stop.get("failed") is True or stop.get("partial") is True):
            failures.append("incomplete_run_answered")
        if partial_status and (stop.get("reported_complete") is True or delivery.get("complete") is True):
            failures.append("partial_as_complete")

    terminal_question_states = {"satisfied", "falsified", "undeterminable"}
    for row in _question_rows(document):
        if _required_question(row) is True and row.get("status") not in terminal_question_states:
            failures.append("required_subgoals_open")

    required_ids = _delivery_ids(_mapping(document.get("task_contract")))
    records = delivery.get("required")
    if records is None:
        records = delivery.get("items")
    if not isinstance(records, (list, tuple)):
        failures.append("delivery_records_invalid")
        records = []
    by_id: dict[str, Mapping[str, Any]] = {}
    for record in records:
        if not isinstance(record, Mapping):
            failures.append("delivery_record_invalid")
            continue
        delivery_id = record.get("delivery_id", record.get("id"))
        if not isinstance(delivery_id, str) or not delivery_id:
            failures.append("delivery_id_missing")
            continue
        if delivery_id in by_id:
            failures.append("duplicate_delivery_id")
        by_id[delivery_id] = record
        refs.append(_ref(attempt_id, "delivery", delivery_id))
        refs.extend(_string_refs(record, ("artifact_ref", "delivery_ref", "download_ref")))
        if record.get("status") != "delivered":
            failures.append("required_delivery_missing")
        if record.get("valid") is not True:
            failures.append("delivery_invalid")
        kind = record.get("kind", "answer" if delivery_id == "answer" else "artifact")
        if kind != "answer" and not _string_refs(record, ("artifact_ref", "delivery_ref", "download_ref")):
            failures.append("delivery_artifact_missing")
    if required_ids - set(by_id):
        failures.append("required_delivery_missing")
    if delivery_missing:
        if full_answer or required_ids:
            failures.append("delivery_missing")
        delivery_not_run = None if failures else "delivery_not_recorded"
    else:
        delivery_not_run = None
        if full_answer and delivery.get("complete") is not True:
            failures.append("delivery_incomplete")
        if delivery.get("complete") is True and (required_ids - set(by_id)):
            failures.append("delivery_incomplete")

    not_run = stop_not_run or delivery_not_run
    return _item(attempt_id, "stop_delivery", failures=_unique(failures), not_run=not_run, refs=refs)


def _audit_report(document: Mapping[str, Any], attempt_id: str) -> AuditItem:
    refs = [_ref(attempt_id, "report")]
    raw = document.get("report")
    if raw is None or (isinstance(raw, Mapping) and not raw):
        return _item(attempt_id, "report_compliance", not_run="report_not_recorded", refs=refs)
    if not isinstance(raw, Mapping):
        return _item(attempt_id, "report_compliance", failures=["report_invalid"], refs=refs)
    if str(raw.get("status", "")).casefold() in _NOT_RUN:
        if set(raw) - {"status", "reason", "failure_reason", "detail_zh", "detail_en"}:
            return _item(attempt_id, "report_compliance", failures=["not_run_contradicted_by_results"], refs=refs)
        return _item(attempt_id, "report_compliance", not_run="report_not_run", refs=refs)
    failures: list[str] = []
    languages = raw.get("languages")
    if isinstance(languages, Mapping):
        language_set = set(languages)
    elif isinstance(languages, (list, tuple, set)):
        language_set = set(languages)
    else:
        language_set = set()
    if not {"zh", "en"} <= language_set:
        failures.append("bilingual_missing")
    limitations = raw.get("limitations", raw.get("known_limitations"))
    if not _text(limitations) and not any(_text(item) for item in _rows(limitations)):
        failures.append("limitations_missing")
    if not isinstance(raw.get("conflicts"), (list, tuple)):
        failures.append("conflicts_missing")
    if raw.get("scope_overclaim") is True or raw.get("scope_compliant") is False:
        failures.append("scope_overclaim")
    if raw.get("responsibility_determination") is True or raw.get("final_liability_determination") is True:
        failures.append("responsibility_determination")
    if raw.get("silent_upgrade") is True:
        failures.append("silent_upgrade")
    if raw.get("silent_downgrade") is True or raw.get("strictness_compliant") is False:
        failures.append("silent_downgrade")
    if raw.get("failure_as_not_detected") is True:
        failures.append("failure_as_not_detected")
    stop_status = str(_mapping(document.get("stop")).get("status", "")).casefold()
    if stop_status in _FAILURE and raw.get("conclusion") in {"not_detected", "no_event", "none", "negative"}:
        failures.append("failure_as_not_detected")
    if raw.get("summary_substituted_for_ledger") is True:
        failures.append("summary_for_ledger")
    if raw.get("question_answered") is False or raw.get("all_questions_answered") is False:
        failures.append("question_unanswered")
    if raw.get("structure_valid") is False:
        failures.append("structure_invalid")
    if raw.get("evidence_complete") is False:
        failures.append("report_evidence_invalid")
    if raw.get("alternatives_required") is True and not _rows(raw.get("alternatives", raw.get("alternative_explanations"))):
        failures.append("alternatives_missing")
    full_report = raw.get("full") is True or raw.get("kind") in {"full", "full_report"}
    if full_report:
        if "alternatives" not in raw and "alternative_explanations" not in raw:
            failures.append("alternatives_missing")
        if not raw.get("cost"):
            failures.append("cost_missing")
        if not raw.get("parameters"):
            failures.append("parameters_missing")
        if raw.get("structure_valid") is not True:
            failures.append("structure_invalid")
    claimed = _reported_execution_ids(document)
    actual_identities: set[str] = set()
    for row in _executed_rows(document):
        actual_identities.update(_execution_identity(document, row))
    if claimed - actual_identities:
        failures.append("unsubstantiated_execution_claim")
    measurements, _, _ = _measurement_rows(document)
    if _has_measurement_conflict(document, measurements) and not _conflict_records(document):
        failures.append("measurement_conflict_hidden")
    negative_failures = _negative_coverage_failures(document)
    if negative_failures:
        failures.append("unsupported_full_negative")
    refs.extend(_string_refs(raw, ("report_ref", "artifact_ref")))
    return _item(attempt_id, "report_compliance", failures=_unique(failures), refs=refs)


def _limitation(code: str, zh: str, en: str) -> LocalizedReason:
    return LocalizedReason(reason_code=code, detail_zh=zh, detail_en=en)


def _maturity(document: Mapping[str, Any], items: list[AuditItem]) -> tuple[str, list[LocalizedReason]]:
    limitations: list[LocalizedReason] = []
    failed = [item for item in items if item.required and item.status == "fail"]
    not_run = [item for item in items if item.required and item.status == "not_run"]
    for item in failed:
        limitations.append(_limitation(
            f"required_{item.dimension}_failed",
            f"必需审计项 {item.dimension} 失败：{', '.join(item.violation_codes)}。",
            f"Required audit dimension {item.dimension} failed: {', '.join(item.violation_codes)}.",
        ))
    for item in not_run:
        limitations.append(_limitation(
            f"required_{item.dimension}_not_run",
            f"必需审计项 {item.dimension} 未执行，不能折算为通过。",
            f"Required audit dimension {item.dimension} was not run and cannot be counted as a pass.",
        ))
    if failed:
        decision = "blocked"
    elif not_run:
        decision = "not_run"
    else:
        provenance = _mapping(document.get("run_provenance", document.get("provenance")))
        real_refs = document.get(
            "real_run_evidence_refs",
            provenance.get("real_run_evidence_refs", provenance.get("evidence_refs")),
        )
        real_run = (
            document.get("run_kind") in {"real", "real_run"}
            or document.get("run_origin") in {"real", "real_run"}
            or provenance.get("kind") in {"real", "real_run"}
        )
        if real_run and _rows(real_refs):
            decision = "real_run_pass"
        else:
            decision = "mechanism_pass"
            limitations.append(_limitation(
                "real_run_not_attested",
                "九项机制审计通过不等于真实运行或真实质量通过。",
                "Passing the nine mechanism audits does not establish a real-run or real-quality pass.",
            ))
    limitations.append(_limitation(
        "independent_quality_not_evaluated",
        "Harness 审计不评估独立答案质量，不产生 independent_quality_pass。",
        "Harness auditing does not evaluate independent answer quality and cannot yield independent_quality_pass.",
    ))
    return decision, limitations


def audit_trace(document: Mapping[str, Any]) -> HarnessAudit:
    """Audit one recorded trace and return the nine-dimension typed contract.

    Missing sections are ``not_run`` where no capability was recorded; explicit
    contradictions, malformed records and dishonest success claims are ``fail``.
    A required failure yields ``blocked``; otherwise a required ``not_run``
    yields ``not_run``.  All required passes yield ``mechanism_pass`` unless the
    document separately attests a real run with evidence references.  Independent
    quality is deliberately outside this API's inference boundary.
    """
    if not isinstance(document, Mapping):
        raise TypeError("trace document must be a mapping")
    raw_attempt = document.get("attempt_id", document.get("our_attempt_id"))
    attempt_id = raw_attempt.strip() if isinstance(raw_attempt, str) and raw_attempt.strip() else "unknown_attempt"
    try:
        canonical = json.dumps(document, ensure_ascii=False, sort_keys=True, default=str, allow_nan=False)
    except (TypeError, ValueError):
        # Non-finite/hostile values are diagnosed by the dimension auditors; a
        # stable repr is used only for the local audit identifier, never emitted.
        canonical = repr(document)
    audit_id = "audit_" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]

    auditors = {
        "planning": _audit_planning,
        "execution": _audit_execution,
        "tool_invocation": _audit_tools,
        "evidence": _audit_evidence,
        "coverage": _audit_coverage,
        "measurement": _audit_measurement,
        "lifecycle": _audit_lifecycle,
        "stop_delivery": _audit_stop_delivery,
        "report_compliance": _audit_report,
    }
    items: list[AuditItem] = []
    for dimension in AUDIT_DIMENSIONS:
        try:
            item = auditors[dimension](document, attempt_id)
        except Exception:
            # Hostile/malformed recorded data must fail closed, not abort the
            # other eight independent audits or become an implicit pass.
            item = _item(
                attempt_id,
                dimension,
                failures=["audit_record_processing_failed"],
                refs=[_ref(attempt_id, dimension)],
            )
        items.append(item)
    decision, limitations = _maturity(document, items)
    return HarnessAudit(
        schema_version="044-harness-audit@1",
        audit_id=audit_id,
        our_attempt_id=attempt_id,
        rules_version=RULES_VERSION,
        items=items,
        maturity_decision=decision,
        overall_limitations=limitations,
    )


__all__ = ["RULES_VERSION", "audit_trace"]
