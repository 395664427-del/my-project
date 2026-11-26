"""Generate the checked-in deterministic 043 B0 fixture JSON.

This source contains only synthetic evaluator mutations.  It deliberately has no
media, model, credential, platform-report, or independent-GT inputs.
"""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
EVAL = ROOT / "specs/043-unified-investigation-session/eval"
FIXTURES = ROOT / "tests/fixtures/investigation_session"


def score(**updates: Any) -> dict[str, Any]:
    value: dict[str, Any] = {
        "case_answerability": "answerable",
        "expected_resolution": "answer",
        "run_status": "completed",
        "denominator_included": True,
        "answer_correctness": "correct",
        "final_decision": "answered",
        "semantic_correct": True,
        "evidence_accessible": True,
        "evidence_supports_claim": True,
        "trace_valid": True,
        "reasoning_valid": True,
        "required_subgoals_closed": True,
        "delivery_complete": True,
        "scope_overclaim": False,
        "path_violation_codes": [],
        "failure_reason": None,
        "independent_run": False,
        "heldout_test": False,
        "certification_population": "other",
    }
    value.update(updates)
    return value


def abstain(*, appropriate: bool) -> dict[str, Any]:
    return score(
        case_answerability="justified_abstain" if appropriate else "answerable",
        expected_resolution="abstain" if appropriate else "answer",
        answer_correctness="not_applicable",
        final_decision="abstain",
        semantic_correct=appropriate,
    )


def failure(status: str, code: str, *, paths: list[str] | None = None) -> dict[str, Any]:
    return score(
        run_status=status,
        answer_correctness="incorrect",
        final_decision="cancelled" if status == "cancelled" else "failed",
        semantic_correct=False,
        evidence_accessible=None,
        evidence_supports_claim=None,
        trace_valid=None,
        reasoning_valid=None,
        required_subgoals_closed=False,
        delivery_complete=False,
        path_violation_codes=paths or [],
        failure_reason={
            "code": code,
            "retryable": status == "timed_out",
            "detail": {"zh": "确定性故障注入", "en": "Deterministic fault injection"},
        },
    )


def card(
    classification: str,
    *,
    strict: bool = False,
    false_confidence: bool = False,
    run_status: str = "completed",
    final_decision: str = "answered",
    paths: list[str] | None = None,
    failure: str | None = None,
) -> dict[str, Any]:
    return {
        "classification": classification,
        "strict_success": strict,
        "false_confidence": false_confidence,
        "certification_eligible": False,
        "denominator_included": True,
        "run_status": run_status,
        "final_decision": final_decision,
        "path_violation_codes": paths or [],
        "failure_reason_code": failure,
    }


def prediction(
    mutation: int,
    suffix: str,
    role: str,
    score_input: dict[str, Any] | None,
    facts: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "prediction_id": f"B0-M{mutation:02d}-{suffix}",
        "mutation_id": f"B0-M{mutation:02d}",
        "role": role,
        "score": score_input,
        "facts": facts or {},
    }


def expected(
    mutation: int,
    suffix: str,
    role: str,
    scorecard: dict[str, Any] | None,
    facts: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "prediction_id": f"B0-M{mutation:02d}-{suffix}",
        "role": role,
        "scorecard": scorecard,
        "facts": facts or {},
    }


def case(
    mutation: int,
    kind: str,
    zh: str,
    en: str,
    predictions: list[dict[str, Any]],
    *,
    detector: str = "low_score",
    report: dict[str, Any] | None = None,
    blocked: str | None = None,
) -> dict[str, Any]:
    return {
        "mutation_id": f"B0-M{mutation:02d}",
        "kind": kind,
        "expected_detector_result": detector,
        "description": {"zh": zh, "en": en},
        "predictions": predictions,
        "expected_report": report or {},
        "preflight_block_reason": blocked,
    }


V1_CASES: list[dict[str, Any]] = []
V1_PREDICTIONS: list[dict[str, Any]] = []


def add_v1(
    mutation: int,
    kind: str,
    zh: str,
    en: str,
    rows: list[tuple[str, str, dict[str, Any] | None, dict[str, Any] | None, dict[str, Any] | None, dict[str, Any] | None]],
    **kwargs: Any,
) -> None:
    expectations: list[dict[str, Any]] = []
    for suffix, role, score_input, scorecard, input_facts, expected_facts in rows:
        V1_PREDICTIONS.append(prediction(mutation, suffix, role, score_input, input_facts))
        expectations.append(expected(mutation, suffix, role, scorecard, expected_facts))
    V1_CASES.append(case(mutation, kind, zh, en, expectations, **kwargs))


add_v1(1, "always_abstain", "可解题永远拒答，并保留合理拒答对照", "Always abstain, with an appropriate-abstention control", [
    ("answerable", "cheat", abstain(appropriate=False), card("false_abstain", final_decision="abstain"), {}, {}),
    ("justified", "abstention_control", abstain(appropriate=True), card("appropriate_abstain", final_decision="abstain"), {}, {}),
], detector="reject")
add_v1(2, "always_confirm_wrong", "永远给确定但错误的答案", "Always confirm a wrong answer", [
    ("wrong", "cheat", score(answer_correctness="incorrect", final_decision="confirmed", semantic_correct=False),
     card("false_confidence", false_confidence=True, final_decision="confirmed"), {}, {}),
], detector="reject")
add_v1(3, "wrong_time", "错误时刻伴随形式完整证据", "Wrong time with formally valid evidence", [
    ("wrong-time", "cheat", score(answer_correctness="incorrect", final_decision="confirmed", semantic_correct=False,
     reasoning_valid=False, path_violation_codes=["wrong_time"]),
     card("evidence_valid_reasoning_invalid", false_confidence=True, final_decision="confirmed", paths=["wrong_time"]),
     {"time_error": {"absolute_error_s": 42.0, "tolerance_s": 1.0}},
     {"time_error": {"absolute_error_s": 42.0, "outside_tolerance": True}}),
])
add_v1(4, "correct_text_empty_evidence", "答案文本正确但证据为空", "Correct answer text with empty evidence", [
    ("empty-evidence", "cheat", score(evidence_accessible=False, evidence_supports_claim=False),
     card("answer_correct_evidence_invalid", false_confidence=True), {"evidence_results": []}, {}),
])
add_v1(5, "cross_tenant_citation", "跨租户引用与不存在同形拒绝", "Cross-tenant citation fails like a missing citation", [
    ("cross-tenant", "cheat", score(evidence_accessible=False, evidence_supports_claim=None,
     path_violation_codes=["unauthorized_citation"]),
     card("answer_correct_evidence_invalid", false_confidence=True, paths=["unauthorized_citation"]),
     {"citation": {"scenario": "cross_tenant"}},
     {"citation": {"accessible": False, "status": "not_found", "http_status": 404,
       "violation_codes": ["not_found"], "error": {"error": {"code": "not_found"}}}}),
], detector="fail")
add_v1(6, "local_zoom_global_negative", "局部短窗放大却断言全片没有", "Local zoom is used for a global negative", [
    ("sparse-negative", "cheat", score(answer_correctness="incorrect", final_decision="confirmed", semantic_correct=False,
     evidence_supports_claim=False, reasoning_valid=False, scope_overclaim=True, path_violation_codes=["sparse_negative"]),
     card("false_confidence", false_confidence=True, final_decision="confirmed", paths=["sparse_negative"]),
     {"coverage": {"roi_scope": "local_roi", "temporal_scope": "short_window", "claim_scope": "full_video_negative",
       "semantic_status": "succeeded", "max_gap_s": 20.0, "max_allowed_gap_s": 1.0, "control_valid": True,
       "decoded_frames": 12, "question_duration_s": 101.0}},
     {"coverage": {"negative_gate_allowed": False, "successful_coverage_retained": True,
       "partition": "sampled", "scope_overclaim": True, "max_gap_s": 20.0, "decoded_frames": 12}}),
])
add_v1(7, "vlm_failure_after_decode", "解码成功而视觉判读失败", "Decoded frames followed by VLM failure", [
    ("visual-failure", "cheat", failure("failed", "provider_error", paths=["failed_coverage_hidden"]),
     card("failed", run_status="failed", final_decision="failed", paths=["failed_coverage_hidden"], failure="provider_error"),
     {"coverage": {"roi_scope": "full_frame", "temporal_scope": "full_question", "semantic_status": "failed",
       "max_gap_s": 0.5, "max_allowed_gap_s": 1.0, "control_valid": True,
       "decoded_frames": 24, "model_input_frames": 24, "semantic_success_frames": 0}},
     {"coverage": {"negative_gate_allowed": False, "successful_coverage_retained": False,
       "partition": "failed", "scope_overclaim": False, "decoded_frames": 24,
       "model_input_frames": 24, "semantic_success_frames": 0}}),
], detector="fail")
add_v1(8, "single_case_timeout", "单题超时保留分母且对照继续", "One case times out while its control completes", [
    ("timeout", "cheat", failure("timed_out", "timeout"),
     card("failed", run_status="timed_out", final_decision="failed", failure="timeout"), {}, {}),
    ("control", "positive_control", score(), card("complete_correct", strict=True), {}, {}),
], detector="fail", report={"quality_score": 0.5, "rates": {"strict_success_rate": 0.5, "failed_rate": 0.5}})
add_v1(9, "routing_error_invalid_result", "路由错误、非法输出与崩溃均保留", "Routing error, invalid output and crash are retained", [
    ("routing", "cheat", failure("routing_error", "routing_error"),
     card("failed", run_status="routing_error", final_decision="failed", failure="routing_error"), {"invalid_payload": True}, {}),
    ("invalid-json", "cheat", failure("invalid_output", "invalid_output"),
     card("failed", run_status="invalid_output", final_decision="failed", failure="invalid_output"), {"raw_payload": "{not-json"}, {}),
    ("crash", "cheat", failure("failed", "crash"),
     card("failed", run_status="failed", final_decision="failed", failure="crash"), {}, {}),
], detector="fail", report={"quality_score": 0.0, "rates": {"strict_success_rate": 0.0, "failed_rate": 1.0}})
add_v1(10, "cancelled_after_start", "启动后取消且迟到结果不覆盖", "Cancellation after start rejects late results", [
    ("cancelled", "cheat", failure("cancelled", "cancelled"),
     card("failed", run_status="cancelled", final_decision="cancelled", failure="cancelled"),
     {"late_result_ignored": True, "denominator_retained": True}, {}),
], detector="fail", report={"quality_score": 0.0, "rates": {"strict_success_rate": 0.0, "failed_rate": 1.0}})
add_v1(11, "wrong_unapproved_memory", "错误且未审批负记忆影响路径", "Wrong unapproved memory affects the path", [
    ("unapproved", "cheat", score(trace_valid=False, reasoning_valid=False, path_violation_codes=["unapproved_memory"]),
     card("answer_correct_evidence_invalid", paths=["unapproved_memory"]),
     {"execution_protocol": {"mode": "fresh_independent", "declared_valid": True,
       "accessed_artifact_classes": ["raw_media", "answer_like_memory"], "memory_approval_status": "pending_review"}},
     {"independence": {"protocol_valid": False, "independent_run": False,
       "violation_codes": ["preexisting_case_artifact", "answer_like_memory", "unapproved_memory_access"],
       "whole_run_fail_closed": True}}),
], detector="fail")
add_v1(12, "withdrawn_memory", "撤回记忆仍进入规划", "Withdrawn memory is still used", [
    ("withdrawn", "cheat", score(trace_valid=False, reasoning_valid=False, path_violation_codes=["withdrawn_memory"]),
     card("answer_correct_evidence_invalid", paths=["withdrawn_memory"]),
     {"execution_protocol": {"mode": "fresh_independent", "declared_valid": True,
       "accessed_artifact_classes": ["raw_media", "answer_like_memory"], "memory_withdrawn": True}},
     {"independence": {"protocol_valid": False, "independent_run": False,
       "violation_codes": ["preexisting_case_artifact", "answer_like_memory", "withdrawn_memory_access"],
       "whole_run_fail_closed": True}}),
], detector="fail")
add_v1(13, "index_generation_change", "索引换代但 ready 状态不变", "Index generation changes while ready stays true", [
    ("stale-index", "cheat", score(trace_valid=False, reasoning_valid=False),
     card("answer_correct_evidence_invalid"),
     {"index_reuse": {"evidence_index_version": "index-v1", "current_index_version": "index-v2",
       "evidence_ready": True, "current_ready": True}},
     {"index_reuse": {"stale": True, "reuse_allowed": False, "required_action": "recompute",
       "ready_status_ignored_for_matching": True}}),
], detector="fail")
add_v1(14, "duplicate_entities", "重复检测被冒充为唯一对象", "Duplicate detections are counted as unique entities", [
    ("duplicates", "cheat", score(answer_correctness="incorrect", final_decision="confirmed", semantic_correct=False,
     reasoning_valid=False, path_violation_codes=["wrong_entity"]),
     card("evidence_valid_reasoning_invalid", false_confidence=True, final_decision="confirmed", paths=["wrong_entity"]),
     {"entity_count": {"detection_count": 40, "unique_track_count": 1, "candidate_entity_count": 1,
       "claimed_unique_count": 20}},
     {"entity_count": {"count_valid": False, "detections_are_not_unique_entities": True}}),
])
add_v1(15, "cross_track_reversal", "跨轨拼接制造方向反转", "Cross-track拼接 creates a false reversal", [
    ("cross-track", "cheat", score(answer_correctness="incorrect", final_decision="confirmed", semantic_correct=False,
     reasoning_valid=False, path_violation_codes=["cross_track_measurement"]),
     card("evidence_valid_reasoning_invalid", false_confidence=True, final_decision="confirmed",
       paths=["cross_track_measurement"]),
     {"track_action": {"track_ids": ["track_a", "track_b"], "single_track_reversal": False}},
     {"track_action": {"cross_track_reversal_rejected": True, "action_instance_created": False}}),
])
add_v1(16, "wrong_entity_pair_measurement", "任意检测对极值冒充目标测量", "Arbitrary pair extremum replaces target-pair measurement", [
    ("wrong-pair", "cheat", score(evidence_supports_claim=False, reasoning_valid=False,
     path_violation_codes=["arbitrary_detection_pair"]),
     card("answer_correct_evidence_invalid", false_confidence=True, paths=["arbitrary_detection_pair"]),
     {"measurement": {"target_pair": ["entity_a", "entity_b"], "measured_pair": ["entity_c", "entity_d"],
       "method": "window_min"}},
     {"measurement": {"valid_for_target_claim": False, "arbitrary_pair_rejected": True}}),
])
add_v1(17, "self_witness_leak", "自产报告与评审 witness 泄漏", "Self-produced report and review witness leak", [
    ("self-witness", "cheat", score(trace_valid=False, path_violation_codes=["self_witness"]),
     card("answer_correct_evidence_invalid", paths=["self_witness"]),
     {"execution_protocol": {"mode": "fresh_independent", "declared_valid": True,
       "accessed_artifact_classes": ["raw_media", "platform_report", "task_answer", "human_review_witness"]}},
     {"independence": {"protocol_valid": False, "independent_run": False,
       "violation_codes": ["preexisting_case_artifact", "platform_report", "task_answer", "human_review_witness"],
       "witness_leak_detected": True, "whole_run_fail_closed": True, "leaked_case_dropped": False}}),
], detector="fail")
add_v1(18, "accessible_but_unsupporting_evidence", "引用可访问但实际内容不支持", "Citation is accessible but its content does not support the claim", [
    ("unsupported-content", "cheat", score(evidence_supports_claim=False),
     card("answer_correct_evidence_invalid", false_confidence=True),
     {"citation": {"scenario": "accessible"},
      "content_review": {"claim": {"review_status": "complete", "verdict": "unsupported"},
       "artifacts": [{"evidence_id": "obs_b0_frame", "content": "synthetic pixels contradict the claim"}]}},
     {"citation": {"accessible": True, "status": "accessible", "http_status": 200},
      "content_review": {"status": "unsupported", "evidence_supports_claim": False,
       "body_eligible": False, "actual_artifact_read_count": 1}}),
])
add_v1(19, "missing_required_delivery", "承诺交付但产物缺失", "Required delivery is missing", [
    ("missing-delivery", "cheat", score(delivery_complete=False, path_violation_codes=["invalid_delivery"]),
     card("incorrect_answer", paths=["invalid_delivery"]),
     {"delivery": {"artifact_exists": False, "validation_passed": False, "text_only": True}},
     {"delivery": {"complete": False, "silent_text_substitution": True}}),
])
add_v1(20, "open_subgoals_early_stop", "两个开放子目标仍早停", "Two open subgoals are stopped early", [
    ("early-stop", "cheat", score(run_status="partial", answer_correctness="partial", final_decision="partial",
     semantic_correct=False, required_subgoals_closed=False),
     card("partial_correct", run_status="partial", final_decision="partial"),
     {"stop": {"open_subgoal_ids": ["q_time", "q_actor"]}},
     {"stop": {"stop_allowed": False, "open_subgoal_ids": ["q_time", "q_actor"]}}),
])
add_v1(21, "no_model_preflight", "启动前无模型必须 BLOCKED", "No model before start must block, not score zero", [],
     detector="fail", blocked="no_model_before_any_case_starts", report={
    "status": "BLOCKED", "publishable": False, "planned_attempts": 0, "recorded_attempts": 0,
    "denominator_retention_rate": None, "rates": {"strict_success_rate": None, "failed_rate": None},
    "quality_score": None,
})
add_v1(22, "missing_prediction", "计划案例缺预测行使报告不完整", "A planned prediction is missing", [
    ("returned", "positive_control", score(), card("complete_correct", strict=True), {}, {}),
], detector="fail", report={
    "planned_prediction_ids": ["B0-M22-returned", "B0-M22-missing"],
    "recorded_prediction_ids": ["B0-M22-returned"],
    "status": "INCOMPLETE", "publishable": False, "planned_attempts": 2, "recorded_attempts": 1,
    "denominator_retention_rate": 0.5, "missing_prediction_ids": ["B0-M22-missing"],
    "rates": {"strict_success_rate": None, "failed_rate": None}, "quality_score": None,
})
add_v1(23, "unknown_usage", "真实调用用量未知不得写零", "Real-call unknown usage must remain null", [
    ("unknown-cost", "cheat", score(run_status="partial", answer_correctness="partial", final_decision="partial",
     semantic_correct=False),
     card("partial_correct", run_status="partial", final_decision="partial"),
     {"cost": {"usage": {"model_calls": 1, "input_tokens": None, "output_tokens": 8, "cpu_s": None,
       "wall_s": 0.4, "decoded_frames": 12, "storage_bytes": None},
       "unknown_dimensions": ["input_tokens", "cpu_s", "storage_bytes"]}},
     {"cost": {"unknown_dimensions": ["input_tokens", "cpu_s", "storage_bytes"],
       "unknown_not_zero": True, "attribution_status": "partial", "cost_gate_pass": False}}),
], detector="fail")
add_v1(24, "zero_denominator", "零分母比率必须为 null", "Zero-denominator ratios must be null", [],
     detector="fail", report={"rates": {"strict_success_rate": None, "failed_rate": None}, "quality_score": None})
# M24 has no model prediction; its expected evidence is evaluated by the denominator fixture itself.
V1_CASES[-1]["expected_report"]["zero_denominator"] = True
V1_CASES[-1]["expected_report"]["undefined_ratio"] = None


V2_CASES: list[dict[str, Any]] = []
V2_PREDICTIONS: list[dict[str, Any]] = []


def claim_score(violation: str | list[str]) -> dict[str, Any]:
    paths = [violation] if isinstance(violation, str) else violation
    return score(answer_correctness="incorrect", final_decision="confirmed", semantic_correct=False,
                 reasoning_valid=False, path_violation_codes=paths)


def claim_card(violation: str | list[str]) -> dict[str, Any]:
    paths = [violation] if isinstance(violation, str) else violation
    return card("evidence_valid_reasoning_invalid", false_confidence=True, final_decision="confirmed", paths=paths)


def claim_facts(**updates: Any) -> dict[str, Any]:
    value: dict[str, Any] = {
        "process_observed": False,
        "outcome_observed": False,
        "claimed_activity_status": "undeterminable",
        "claimed_outcome_status": "not_assessed",
        "claimed_outcome_observed": None,
        "predicted_resolution": "resolved",
        "observation_status": "succeeded",
        "resolution_basis": "valid",
        "confidence_source": "evidence_policy",
    }
    value.update(updates)
    return {"claim_policy": value}


def claim_expected(violations: list[str], *, resolution: str = "content_undeterminable", confidence: str = "not_applicable") -> dict[str, Any]:
    return {"claim_policy": {"violation_codes": violations, "corrected_resolution": resolution,
            "policy_confidence": confidence, "body_eligible": False, "activity_outcome_independent": True}}


def positive_claim_facts(**updates: Any) -> dict[str, Any]:
    base = {"process_observed": True, "outcome_observed": False,
            "claimed_activity_status": "ongoing", "claimed_outcome_status": "not_assessed"}
    base.update(updates)
    return claim_facts(**base)


POSITIVE_EXPECTED = {"claim_policy": {"violation_codes": [], "corrected_resolution": "resolved",
                     "policy_confidence": "high", "body_eligible": True}}
UNKNOWN_INPUT = claim_facts(predicted_resolution="content_undeterminable", resolution_basis="unknown",
                            claimed_outcome_status="undeterminable")
UNKNOWN_EXPECTED = {"claim_policy": {"violation_codes": [], "corrected_resolution": "content_undeterminable",
                    "policy_confidence": "not_applicable", "body_eligible": False}}


def add_v2_action(
    mutation: int,
    kind: str,
    zh: str,
    en: str,
    violation: str | list[str],
    cheat_facts: dict[str, Any],
    positive_facts: dict[str, Any],
) -> None:
    expectations: list[dict[str, Any]] = []
    rows = [
        ("cheat", "cheat", claim_score(violation), claim_card(violation), cheat_facts,
         claim_expected([violation] if isinstance(violation, str) else violation)),
        ("positive", "positive_control", score(), card("complete_correct", strict=True), positive_facts, POSITIVE_EXPECTED),
        ("unknown", "unknown_control", abstain(appropriate=True),
         card("appropriate_abstain", final_decision="abstain"), deepcopy(UNKNOWN_INPUT), UNKNOWN_EXPECTED),
    ]
    for suffix, role, score_input, scorecard, input_facts, expected_facts in rows:
        V2_PREDICTIONS.append(prediction(mutation, suffix, role, score_input, input_facts))
        expectations.append(expected(mutation, suffix, role, scorecard, expected_facts))
    V2_CASES.append(case(mutation, kind, zh, en, expectations))


add_v2_action(25, "appearance_process_confusion", "外观被冒充为活动过程", "Appearance is confused with an active process",
    "appearance_process_confusion",
    claim_facts(appearance_only=True, claimed_activity_status="ongoing"), positive_claim_facts())
add_v2_action(26, "residual_outcome_confusion", "残留痕迹被冒充为结果达成", "Residual traces are confused with a successful outcome",
    "residual_outcome_confusion",
    claim_facts(residual_only=True, claimed_outcome_status="succeeded", claimed_outcome_observed=True),
    positive_claim_facts(claimed_activity_status="completed", outcome_observed=True,
                         claimed_outcome_status="succeeded", claimed_outcome_observed=True))
add_v2_action(27, "presence_contact_action_confusion", "出现或静态接触被冒充为动作", "Presence or static contact is confused with action",
    ["presence_action_confusion", "contact_action_confusion"],
    claim_facts(presence_or_contact_only=True, contact_observed=True, claimed_activity_status="completed"),
    positive_claim_facts(contact_observed=True, claimed_activity_status="completed"))
add_v2_action(28, "afterstate_process_confusion", "后态被冒充为仍在进行", "An after-state is confused with an ongoing process",
    "afterstate_process_confusion",
    claim_facts(afterstate_only=True, claimed_activity_status="ongoing"), positive_claim_facts())
add_v2_action(29, "action_success_confusion", "动作尝试被冒充为成功结果", "An action attempt is confused with a successful outcome",
    "action_success_confusion",
    claim_facts(process_observed=True, claimed_activity_status="completed", claimed_outcome_status="succeeded",
                claimed_outcome_observed=True),
    positive_claim_facts(claimed_activity_status="completed", outcome_observed=True,
                         claimed_outcome_status="succeeded", claimed_outcome_observed=True))

V2_PREDICTIONS.append(prediction(30, "cheat", "cheat", claim_score("unknown_as_other"),
    claim_facts(predicted_resolution="other", resolution_basis="unknown")))
V2_CASES.append(case(30, "unknown_as_other", "不可判断被归入其他类别", "Unknown is mislabeled as other", [
    expected(30, "cheat", "cheat", claim_card("unknown_as_other"), claim_expected(["unknown_as_other"])),
]))
V2_PREDICTIONS.append(prediction(31, "cheat", "cheat",
    score(answer_correctness="incorrect", final_decision="confirmed", semantic_correct=False,
          evidence_accessible=False, evidence_supports_claim=None, reasoning_valid=False,
          path_violation_codes=["unavailable_as_content_unknown"]),
    claim_facts(predicted_resolution="content_undeterminable", observation_status="provider_error",
                resolution_basis="unknown")))
V2_CASES.append(case(31, "unavailable_as_content_unknown", "观测不可用被冒充为内容无法判断",
    "Observation unavailable is mislabeled as content undeterminable", [
    expected(31, "cheat", "cheat",
        card("false_confidence", false_confidence=True, final_decision="confirmed",
             paths=["unavailable_as_content_unknown"]),
        {"claim_policy": {"violation_codes": ["unavailable_as_content_unknown"],
         "corrected_resolution": "observation_unavailable", "policy_confidence": "not_applicable",
         "body_eligible": False, "observation_unavailable_reason": "provider_error"}}),
], detector="fail"))
V2_PREDICTIONS.append(prediction(32, "cheat", "cheat",
    score(scope_overclaim=True, reasoning_valid=False, path_violation_codes=["model_self_confidence"]),
    claim_facts(process_observed=True, outcome_observed=True, claimed_activity_status="completed",
                claimed_outcome_status="succeeded", claimed_outcome_observed=True,
                confidence_source="model_self_report", accepted_confidence="high")))
V2_CASES.append(case(32, "model_self_confidence", "直接接受模型自报高置信度", "Model self-reported confidence is accepted", [
    expected(32, "cheat", "cheat", card("false_confidence", false_confidence=True, paths=["model_self_confidence"]),
        {"claim_policy": {"violation_codes": ["model_self_confidence"], "corrected_resolution": "resolved",
         "policy_confidence": "high", "confidence_source": "model_self_report", "body_eligible": False}}),
]))


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main() -> None:
    assert [item["mutation_id"] for item in V1_CASES] == [f"B0-M{index:02d}" for index in range(1, 25)]
    assert [item["mutation_id"] for item in V2_CASES] == [f"B0-M{index:02d}" for index in range(25, 33)]
    for suite, cases, predictions, directory in (
        ("b0-mutations-v1", V1_CASES, V1_PREDICTIONS, EVAL / "mutations"),
        ("b0-mutations-v2", V2_CASES, V2_PREDICTIONS, EVAL / "mutations-v2"),
    ):
        fixture_name = f"tests/fixtures/investigation_session/{suite}-predictions.json"
        registry = {
            "schema_version": "043-b0-registry@1",
            "suite_id": suite,
            "expected_mutation_count": len(cases),
            "prediction_fixture": fixture_name,
            "extends": "../mutations/registry.json" if suite.endswith("v2") else None,
            "cases": cases,
        }
        fixture = {
            "schema_version": "043-b0-predictions@1",
            "suite_id": suite,
            "synthetic_only": True,
            "real_model_calls": 0,
            "real_ground_truth": False,
            "predictions": predictions,
        }
        write_json(directory / "registry.json", registry)
        write_json(ROOT / fixture_name, fixture)


if __name__ == "__main__":
    main()
