from __future__ import annotations

import json
import math
from copy import deepcopy
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from panoptes.eval.benchmark.contracts import AUDIT_DIMENSIONS, HarnessAudit
from panoptes.eval.benchmark.harness_audit import RULES_VERSION, audit_trace

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = ROOT / "specs/044-benchmark-vlx-harness/eval/harness-trace-fixture.json"
SCHEMA = ROOT / "specs/044-benchmark-vlx-harness/contracts/harness-audit.schema.json"


def trace_document() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def item(audit: HarnessAudit, dimension: str):
    return next(value for value in audit.items if value.dimension == dimension)


def test_complete_trace_passes_all_nine_dimensions_and_is_deterministic() -> None:
    document = trace_document()
    original = deepcopy(document)
    first = audit_trace(document)
    second = audit_trace(document)

    assert document == original
    assert first == second
    assert first.maturity_decision == "mechanism_pass"
    assert first.rules_version == RULES_VERSION
    assert tuple(value.dimension for value in first.items) == AUDIT_DIMENSIONS
    assert all(value.status == "pass" and value.evidence_refs for value in first.items)
    assert all(not value.violation_codes for value in first.items)
    errors = list(Draft202012Validator(json.loads(SCHEMA.read_text())).iter_errors(first.model_dump(mode="json")))
    assert not errors, errors


def test_empty_and_duplicate_question_graph_is_a_planning_failure() -> None:
    document = trace_document()
    document["question_graph"] = []
    audit = audit_trace(document)
    assert item(audit, "planning").status == "fail"
    assert "question_graph_empty" in item(audit, "planning").violation_codes
    assert audit.maturity_decision == "blocked"

    document = trace_document()
    duplicate = deepcopy(document["question_graph"][0])
    duplicate["depends_on"] = ["missing_question"]
    duplicate["relevant"] = False
    document["question_graph"].append(duplicate)
    codes = item(audit_trace(document), "planning").violation_codes
    assert {"duplicate_question_id", "dependency_unknown", "unrelated_subgoal"} <= set(codes)


def test_plan_is_never_accepted_as_execution() -> None:
    document = trace_document()
    document["executed_tools"] = []
    audit = audit_trace(document)

    assert item(audit, "execution").status == "fail"
    assert "planned_tool_not_executed" in item(audit, "execution").violation_codes
    assert item(audit, "tool_invocation").status == "not_run"
    assert audit.maturity_decision == "blocked"


def test_report_claiming_an_unexecuted_tool_fails_execution_and_compliance() -> None:
    document = trace_document()
    document["report"]["executed_tool_ids"] = ["call_only_in_report"]
    audit = audit_trace(document)

    assert "reported_tool_not_executed" in item(audit, "execution").violation_codes
    assert "unsubstantiated_execution_claim" in item(audit, "report_compliance").violation_codes


def test_actual_arguments_must_not_silently_differ_from_the_plan() -> None:
    document = trace_document()
    document["executed_tools"][0]["actual_arguments"] = {
        "left_track_id": "track_b",
        "right_track_id": "track_a",
        "t_start": 4.0,
        "t_end": 6.0,
    }
    assert "actual_arguments_mismatch" in item(audit_trace(document), "execution").violation_codes


def test_tool_arguments_results_cost_and_failure_reasons_are_hard_gates() -> None:
    document = trace_document()
    document["planned_tools"][0]["arguments"] = {}
    document["executed_tools"][0]["actual_result_ref"] = None
    document["executed_tools"][0]["cost_entry_ids"] = []
    codes = item(audit_trace(document), "tool_invocation").violation_codes
    assert {"arguments_empty", "actual_result_missing", "cost_missing"} <= set(codes)

    document = trace_document()
    document["executed_tools"][0]["status"] = "failed"
    codes = item(audit_trace(document), "tool_invocation").violation_codes
    assert {"tool_not_successful", "failure_reason_missing"} <= set(codes)


def test_shared_meaningless_reason_across_tools_is_rejected() -> None:
    document = trace_document()
    second_plan = deepcopy(document["planned_tools"][0])
    second_plan["invocation_id"] = "call_scan_demo"
    second_plan["tool"] = "scan"
    second_execution = deepcopy(document["executed_tools"][0])
    second_execution["invocation_id"] = "call_scan_demo"
    second_execution["actual_result_ref"] = "fixture://scan/result"
    document["planned_tools"].append(second_plan)
    document["executed_tools"].append(second_execution)
    assert "shared_reason" in item(audit_trace(document), "tool_invocation").violation_codes


def test_invalid_citations_and_high_risk_measurement_exemption_fail() -> None:
    document = trace_document()
    document["evidence"]["citations"][0]["accessible"] = False
    document["evidence"]["citations"][0]["content_support"] = "unsupported"
    document["evidence"]["high_risk"] = True
    document["evidence"]["measurement"] = None
    document["evidence"]["measurement_requirement"] = "not_applicable"
    document["evidence"]["measurement_not_applicable_reason"] = "不适用"
    codes = item(audit_trace(document), "evidence").violation_codes
    assert {
        "citation_inaccessible",
        "citation_content_unsupported",
        "high_risk_measurement_missing",
        "high_risk_measurement_exempted",
    } <= set(codes)


def test_sparse_or_failed_coverage_cannot_support_full_video_negative() -> None:
    document = trace_document()
    document["coverage"]["required_max_gap_s"] = 1.0
    document["coverage"]["max_gap_s"] = 8.0
    document["coverage"]["sufficient"] = False
    document["coverage"]["control_status"] = "invalid"
    document["coverage"]["coverage_scope"] = "window"
    document["report"]["full_video_negative"] = True
    audit = audit_trace(document)

    coverage_codes = item(audit, "coverage").violation_codes
    assert {"sparse_coverage", "control_invalid", "unsupported_full_negative"} <= set(coverage_codes)
    assert "unsupported_full_negative" in item(audit, "report_compliance").violation_codes


def test_measurement_binding_validity_and_conflict_preservation_are_checked() -> None:
    document = trace_document()
    document["evidence"]["measurement"]["target_track_ids"] = ["track_a"]
    document["evidence"]["measurement"]["validity"] = "invalid"
    document["evidence"]["measurement_model_conflict"] = True
    audit = audit_trace(document)

    measurement_codes = item(audit, "measurement").violation_codes
    assert {"target_binding_missing", "measurement_invalid", "measurement_conflict_hidden"} <= set(measurement_codes)
    assert "measurement_conflict_hidden" in item(audit, "report_compliance").violation_codes


def test_cancel_restart_late_results_withdrawal_and_reopen_are_audited() -> None:
    document = trace_document()
    document["lifecycle"].update({
        "cancel_requested": True,
        "status": "running",
        "late_results_seen": 2,
        "late_results_rejected": 1,
        "restart_requested": True,
        "restart_replayed": False,
        "withdrawal_count": 1,
        "withdrawal_propagated": False,
        "reopen_requested": True,
        "reopened_question_ids": [],
    })
    codes = item(audit_trace(document), "lifecycle").violation_codes
    assert {
        "cancel_not_completed",
        "late_result_not_isolated",
        "restart_recovery_failed",
        "withdrawal_not_propagated",
        "reopen_missing",
    } <= set(codes)


def test_open_subgoals_budget_exhaustion_and_missing_delivery_block_stop() -> None:
    document = trace_document()
    document["question_graph"][0]["status"] = "investigating"
    document["stop"]["budget_exhausted"] = True
    document["delivery"]["required"][0].update({"status": "missing", "valid": False})
    document["delivery"]["complete"] = False
    codes = item(audit_trace(document), "stop_delivery").violation_codes
    assert {
        "required_subgoals_open",
        "budget_exhausted_answered",
        "required_delivery_missing",
        "delivery_invalid",
        "delivery_incomplete",
    } <= set(codes)


def test_promised_non_answer_delivery_requires_a_real_artifact_ref() -> None:
    document = trace_document()
    document["task_contract"]["required_deliverables"] = ["answer", "annotated_video"]
    document["delivery"]["required"].append({
        "delivery_id": "annotated_video",
        "kind": "annotation",
        "status": "delivered",
        "valid": True,
        "text": "已生成标注视频",
    })
    assert "delivery_artifact_missing" in item(audit_trace(document), "stop_delivery").violation_codes


def test_report_bilingual_scope_liability_and_failure_honesty_are_hard_gates() -> None:
    document = trace_document()
    document["report"].update({
        "languages": ["zh"],
        "limitations": [],
        "scope_overclaim": True,
        "responsibility_determination": True,
        "failure_as_not_detected": True,
    })
    audit = audit_trace(document)
    codes = item(audit, "report_compliance").violation_codes
    assert {
        "bilingual_missing",
        "limitations_missing",
        "scope_overclaim",
        "responsibility_determination",
        "failure_as_not_detected",
    } <= set(codes)
    assert "unsupported_scope" in item(audit, "coverage").violation_codes


def test_missing_capabilities_are_not_run_and_block_maturity_without_becoming_fail() -> None:
    document = trace_document()
    for key in ("evidence", "coverage", "lifecycle", "report"):
        document[key] = None
    audit = audit_trace(document)

    for dimension in ("evidence", "coverage", "measurement", "lifecycle", "report_compliance"):
        assert item(audit, dimension).status == "not_run"
        assert item(audit, dimension).violation_codes
        assert item(audit, dimension).evidence_refs
    assert audit.maturity_decision == "not_run"
    assert audit.maturity_decision != "mechanism_pass"
    assert any(reason.reason_code == "required_evidence_not_run" for reason in audit.overall_limitations)


def test_genuine_measurement_not_applicable_is_optional_not_run_not_a_fake_pass() -> None:
    document = trace_document()
    document["evidence"]["measurement"] = None
    document["evidence"]["measurement_requirement"] = "not_applicable"
    document["evidence"]["measurement_not_applicable_reason"] = "仅描述可见文字，不涉及定量结论"
    audit = audit_trace(document)

    measurement = item(audit, "measurement")
    assert measurement.status == "not_run"
    assert measurement.required is False
    assert audit.maturity_decision == "mechanism_pass"


def test_real_run_pass_requires_explicit_real_provenance_and_evidence() -> None:
    document = trace_document()
    document["run_kind"] = "real"
    document["real_run_evidence_refs"] = ["recorded-run://attempt/terminal"]
    assert audit_trace(document).maturity_decision == "real_run_pass"

    document.pop("real_run_evidence_refs")
    assert audit_trace(document).maturity_decision == "mechanism_pass"


def test_malformed_nested_records_fail_closed_without_aborting_other_dimensions() -> None:
    document = trace_document()
    document.update({
        "task_contract": "bad",
        "question_graph": "bad",
        "planned_tools": [None],
        "executed_tools": [{}],
        "evidence": "bad",
        "coverage": [],
        "lifecycle": "bad",
        "report": "bad",
        "stop": "bad",
        "delivery": "bad",
    })
    audit = audit_trace(document)
    assert len(audit.items) == 9
    assert audit.maturity_decision == "blocked"
    assert item(audit, "evidence").status == "fail"
    assert item(audit, "coverage").status == "fail"


def test_non_finite_numbers_do_not_crash_or_become_valid_measurements() -> None:
    document = trace_document()
    document["evidence"]["measurement"]["value"] = math.nan
    audit = audit_trace(document)
    assert "measurement_value_invalid" in item(audit, "measurement").violation_codes
    # The audit contains codes and references only; hostile numeric input is not
    # copied into its JSON output.
    json.dumps(audit.model_dump(mode="python"), allow_nan=False)


def test_explicit_open_tool_execution_is_not_run_not_a_success_or_resultless_failure() -> None:
    document = trace_document()
    document["executed_tools"][0].update({
        "status": "not_run",
        "actual_result_ref": None,
        "cost_entry_ids": [],
        "coverage_observation_ids": [],
    })
    audit = audit_trace(document)
    assert item(audit, "tool_invocation").status == "not_run"
    assert item(audit, "execution").status == "fail"
    assert audit.maturity_decision == "blocked"


def test_explicit_unavailable_dimensions_remain_not_run() -> None:
    document = trace_document()
    document["evidence"] = {"status": "not_run", "reason": "证据录制不可用"}
    document["coverage"]["semantic_status"] = "not_run"
    document["lifecycle"] = {"status": "not_run", "reason": "未注入生命周期事件"}
    document["report"] = {"status": "not_run", "reason": "未生成报告"}
    document["stop"]["status"] = "not_run"
    document["delivery"]["required"] = []
    document["delivery"]["complete"] = False
    audit = audit_trace(document)

    for dimension in ("evidence", "coverage", "measurement", "lifecycle", "stop_delivery", "report_compliance"):
        assert item(audit, dimension).status == "not_run", dimension
    assert audit.maturity_decision == "not_run"


def test_not_run_status_with_actual_results_is_a_contradiction_not_a_pass() -> None:
    document = trace_document()
    document["evidence"] = {
        "status": "not_run",
        "frames": ["fixture://frames/4-6"],
    }
    assert "not_run_contradicted_by_results" in item(audit_trace(document), "evidence").violation_codes


def test_required_subgoal_unreachable_from_declared_root_fails_planning() -> None:
    document = trace_document()
    document["question_graph"] = {
        "root_question_ids": ["q_delivery"],
        "questions": document["question_graph"],
    }
    assert "required_subgoal_unreachable" in item(audit_trace(document), "planning").violation_codes


def test_non_mapping_document_is_rejected_at_api_boundary() -> None:
    with pytest.raises(TypeError, match="must be a mapping"):
        audit_trace([])


pytestmark = pytest.mark.unit
