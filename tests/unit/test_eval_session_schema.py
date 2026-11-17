"""Offline synthetic fixtures for 043 typed contract tests.

These objects exercise validation only.  They are not independent GT, model
predictions, B0 results, or evidence of real task quality.
"""

from __future__ import annotations

from copy import deepcopy

import pytest
from pydantic import ValidationError

from panoptes.eval.investigation.schema import (
    EvaluationCase,
    EvaluationOutcome,
    ExecutionProtocol,
    HistoryManifest,
)

MEDIA_SHA256 = "01" * 32
ARTIFACT_SHA256 = "02" * 32
HISTORY_SHA256 = "03" * 32
ATTEMPT_MANIFEST_SHA256 = "04" * 32
GENERIC_ASSET_SHA256 = "05" * 32
FREEZE_SHA256 = "06" * 32


def _text(zh: str = "合成问题", en: str = "Synthetic question") -> dict[str, str]:
    return {"zh": zh, "en": en}


def _window() -> dict:
    return {
        "t_start": 0.0,
        "t_end": 2.0,
        "timebase_id": "offline-timebase",
        "timebase_version": "decoded-v1",
    }


def make_case_payload() -> dict:
    """Return a new valid v1 dev case-shaped synthetic fixture."""

    return {
        "schema_version": "1.0.0",
        "case_id": "case_fixture_1",
        "case_version": "fixture-case@1",
        "dataset_id": "offline-contract-fixture",
        "dataset_version": "fixture-dataset@1",
        "split": "dev",
        "task_type": "object_relation",
        "task_family": "object_relation",
        "comparison_protocol_ref": "043-evaluation-protocol@1",
        "segmentation_gold": [],
        "adversarial_tags": [],
        "paraphrase_group_id": None,
        "source": {
            "source_video_id": "video_fixture_1",
            "source_group_id": "source_group_fixture_1",
            "scene_id": "scene_fixture",
            "capture_session_id": "capture_fixture_1",
            "media_ref": "offline/media/fixture_1.mp4",
            "sha256": MEDIA_SHA256,
            "duration_s": 2.0,
            "fps": 2.0,
            "license_ref": "offline-fixture-license",
            "anonymization_status": "not_applicable",
            "clock_topology_ref": None,
            "timebase_id": "offline-timebase",
            "timebase_version": "decoded-v1",
            "independence_group_id": "independence_fixture_1",
            "measured_timing_evidence_ref": None,
        },
        "additional_sources": [],
        "status": "annotated",
        "block_reason": None,
        "question": _text(),
        "answerability": "answerable",
        "abstain_reason": None,
        "expected_resolution": "answer",
        "anonymous_entities": [{
            "entity_id": "entity_a",
            "source_video_id": "video_fixture_1",
            "label": _text("匿名对象甲", "Anonymous object A"),
            "real_world_identity": None,
        }],
        "key_intervals": [{
            "interval_id": "interval_fixture_1",
            "source_video_id": "video_fixture_1",
            "start_s": 0.0,
            "end_s": 2.0,
            "annotation_uncertainty_s": 0.1,
            "timebase_id": "offline-timebase",
            "timebase_version": "decoded-v1",
            "label": _text("合成区间", "Synthetic interval"),
            "required": True,
        }],
        "state_transitions": [],
        "expected_answer": {
            "slots": [{
                "slot_id": "slot_relation",
                "kind": "relation",
                "value": {"predicate": "holding"},
                "entity_ids": ["entity_a"],
                "window": _window(),
                "required": True,
            }],
            "unknown_slot_ids": [],
        },
        "acceptable_answers": [{
            "answer_id": "answer_fixture_1",
            "text": _text("合成可接受答案", "Synthetic acceptable answer"),
            "required_claims": [{
                "expectation_id": "expectation_relation",
                "claim_type": "holding_handover",
                "statement": _text("合成关系", "Synthetic relation"),
                "slots": [{
                    "slot_id": "slot_relation",
                    "kind": "relation",
                    "value": {"predicate": "holding"},
                    "entity_ids": ["entity_a"],
                    "window": _window(),
                    "required": True,
                }],
                "required": True,
            }],
            "forbidden_claims": [],
            "allow_abstention": False,
        }],
        "unacceptable_answers": [{
            "answer_id": "answer_wrong_fixture",
            "text": _text("合成错误答案", "Synthetic wrong answer"),
            "violation_codes": ["wrong_answer"],
        }],
        "required_evidence": [{
            "evidence_id": "obs_required",
            "kind": "observation",
            "source_video_id": "video_fixture_1",
            "window": _window(),
            "roi": {
                "kind": "full_frame",
                "coordinate_space": "not_applicable",
                "bbox": None,
                "polygon": None,
                "frame_width": None,
                "frame_height": None,
                "srid": None,
                "target_entity_ids": [],
                "target_tracklet_ids": [],
            },
            "modality": "visual",
            "measurement_requirement": "not_applicable",
            "control_policy_ref": None,
            "support_policy": "required",
            "content_support_required": True,
        }],
        "required_subgoals": [{
            "subgoal_id": "q_relation",
            "requirement": "required",
            "closure_condition": _text("关系已由内容证据支持", "Relation is supported by content evidence"),
            "evidence_policy_ref": "offline-evidence-policy@1",
        }],
        "delivery_requirements": [],
        "alternative_explanations": [],
        "evidence_policy_ref": "offline-evidence-policy@1",
        "time_tolerance": {
            "value_s": 0.25,
            "rationale": _text("合成标注容差", "Synthetic annotation tolerance"),
            "annotation_uncertainty_s": 0.1,
        },
        "independence": {
            "independent": True,
            "gold_origin": "human_raw_media",
            "system_output_seen": False,
            "platform_task_id": None,
            "platform_report_id": None,
            "witness_ids": [],
            "forbidden_inputs": ["platform_reports", "task_answers", "human_review_witnesses"],
            "provenance_review_ref": "offline/provenance/case_fixture_1.json",
        },
        "annotations": [{
            "annotation_id": "annotation_fixture_1",
            "annotator_id": "annotator-1",
            "role": "annotator",
            "annotation_ref": "offline/annotations/case_fixture_1.json",
            "submitted_at": "2026-11-16T01:00:00Z",
            "independence_declaration_ref": "offline/declarations/annotator-1.json",
        }],
        "review": {
            "reviewer_id": "reviewer-1",
            "status": "complete",
            "review_ref": "offline/reviews/case_fixture_1.json",
            "reviewed_at": "2026-11-16T01:05:00Z",
            "independence_declaration_ref": "offline/declarations/reviewer-1.json",
        },
        "adjudication": {
            "status": "not_required",
            "decision_ref": None,
            "adjudicator_id": None,
            "completed_at": None,
            "disagreement_refs": [],
        },
        "freeze": {
            "manifest_sha256": None,
            "frozen_by": None,
            "frozen_at": None,
            "change_log_ref": None,
        },
        "required_baseline_arms": [
            "single_frame",
            "uniform_frames",
            "fixed_window_pipeline",
            "no_memory",
            "no_index",
            "no_verifier",
        ],
        "mutation": None,
        "content_hash": "offline-case-content-fixture-v1",
        "created_at": "2026-11-16T01:10:00Z",
    }


def make_history_ref(*, answer_like_entries: int = 0) -> dict:
    return {
        "manifest_ref": "offline/history/hist_case_1.json",
        "sha256": HISTORY_SHA256,
        "origin_mode": "longitudinal_memory",
        "entries_count": 1,
        "answer_like_entries": answer_like_entries,
        "gold_witness_access": False,
        "provenance_complete": True,
        "access_audit_passed": True,
    }


def make_outcome_payload() -> dict:
    """Return a valid fresh/complete synthetic outcome with all required fields."""

    return {
        "schema_version": "1.0.0",
        "outcome_id": "out_fresh_1",
        "case_id": "case_fresh_1",
        "case_answerability": "answerable",
        "expected_resolution": "answer",
        "dataset_id": "offline-independent-fixture",
        "dataset_version": "1.0.0",
        "run_id": "run_fresh_1",
        "attempt_id": "attempt_fresh_1",
        "comparison_group_id": "comparison_fresh_1",
        "paraphrase_group_id": None,
        "arm": {
            "arm_id": "unified",
            "arm_class": "unified",
            "model_profile_id": "offline-fixture-model",
            "budget_policy_ref": "043-eval-budget@1",
            "parameters_hash": "fixture-parameters-v1",
            "history_policy": {
                "protocol_mode": "fresh_independent",
                "real_history": False,
                "history_ref": None,
                "history_manifest_sha256": None,
            },
        },
        "independent_run": True,
        "heldout_test": True,
        "certification_population": "test_general_30",
        "independence": {
            "case_independent": True,
            "violation_codes": [],
            "checked_inputs": ["platform_reports", "task_answers", "current_attempt_artifacts"],
            "witness_leak_detected": False,
            "validator_version": "offline-contract-fixture@1",
        },
        "execution_protocol": {
            "mode": "fresh_independent",
            "protocol_version": "043-execution-protocol@1",
            "protocol_valid": True,
            "preexisting_case_artifact_policy": "forbid_all",
            "current_attempt_artifact_policy": "allow_provenanced_raw_media_derivatives",
            "generic_asset_manifest_ref": None,
            "generic_asset_manifest_sha256": None,
            "current_attempt_manifest_ref": None,
            "current_attempt_manifest_sha256": None,
            "history_manifest": None,
            "accessed_artifact_classes": ["raw_media"],
            "forbidden_access_detected": False,
            "violation_codes": [],
        },
        "started_at": "2026-11-16T02:00:00Z",
        "ended_at": "2026-11-16T02:00:01Z",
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
        "false_confidence": False,
        "classification": "complete_correct",
        "strict_success": True,
        "certification_eligible": True,
        "claim_results": [{
            "expectation_id": "exp_answer",
            "observed_claim_ids": ["clm_answer"],
            "correctness": "complete",
            "support": "supported",
            "violation_codes": [],
        }],
        "evidence_results": [{
            "evidence_id": "obs_frame",
            "citation_ids": ["cit_frame"],
            "access": "accessible",
            "content_support": "supported",
            "formal_valid": True,
            "independent": True,
            "violation_codes": [],
        }],
        "path": {
            "violation_codes": [],
            "actual_tool_invocation_ids": ["call_observe"],
            "coverage_observation_ids": ["cov_window"],
        },
        "delivery_results": [],
        "stability": {
            "repeat_group_id": "repeat_fresh_1",
            "attempt_index": 1,
            "attempt_count": 5,
            "passed": True,
            "selection_policy": "all_attempts_reported",
        },
        "cost": {
            "usage": {
                "model_calls": 1,
                "input_tokens": 10,
                "output_tokens": 5,
                "cpu_s": 0.2,
                "wall_s": 1.0,
                "decoded_frames": 12,
                "storage_bytes": 100,
            },
            "unknown_dimensions": [],
            "cost_entry_ids": ["cost_fixture_1"],
            "media_decode_s": 0.1,
            "attribution_status": "complete",
        },
        "failure_reason": None,
        "trace_ref": {
            "trace_id": "trace_fixture_1",
            "run_id": "run_fresh_1",
            "contract_version": "041-trace@1",
            "last_event_id": "event_fixture_1",
            "last_seq": 1,
        },
        "raw_answer_artifact_ref": {
            "artifact_id": "answer_fixture_1",
            "kind": "raw_answer",
            "sha256": ARTIFACT_SHA256,
        },
        "grader": {
            "kind": "deterministic",
            "rules_version": "offline-contract-fixture@1",
            "result_ref": "offline/grades/out_fresh_1.json",
            "human_adjudication_refs": [],
        },
        "created_at": "2026-11-16T02:00:02Z",
    }


def make_history_payload() -> dict:
    return {
        "schema_version": "1.0.0",
        "manifest_id": "hist_case_1",
        "dataset_id": "offline-independent-fixture",
        "dataset_version": "1.0.0",
        "protocol_mode": "longitudinal_memory",
        "seed_policy": {
            "mode": "prior_turns",
            "frozen_before_comparison": True,
            "gold_witness_access": False,
            "seed_task_contract_hash": None,
        },
        "generic_assets": [{
            "asset_id": "offline-generic-tool-schema",
            "version": "1.0.0",
            "sha256": GENERIC_ASSET_SHA256,
            "case_content_review": "passed",
            "contains_case_content": False,
            "access_policy": "read_allowed",
        }],
        "entries": [{
            "history_id": "he_observation_1",
            "source_video_id": "video_fixture_1",
            "source_content_sha256": MEDIA_SHA256,
            "origin_mode": "fresh_independent",
            "origin_run_id": "run_origin_1",
            "origin_attempt_id": "attempt_origin_1",
            "origin_task_contract_hash": "task-contract-fixture-v1",
            "artifact_kind": "observation",
            "artifact_ref": "offline/history/observation_1.json",
            "artifact_sha256": ARTIFACT_SHA256,
            "producer": {
                "capability_id": "video.observe",
                "capability_version": "1.0.0",
                "model_profile_id": "offline-fixture-model",
                "prompt_version": "offline-prompt-v1",
                "tool_versions": {"observe": "1.0.0"},
                "parameters_hash": "producer-parameters-v1",
            },
            "fingerprint": {
                "content_hash": MEDIA_SHA256,
                "timebase_version": "decoded-frames-v1",
                "index_version": "none-v1",
                "criteria_version": "criteria-v1",
                "model_profile_id": "offline-fixture-model",
                "tool_versions": {"observe": "1.0.0"},
                "prompt_version": "offline-prompt-v1",
            },
            "parent_refs": ["media:video_fixture_1"],
            "answer_like": False,
            "gold_witness_access": False,
            "approval_status": "not_required",
            "withdrawn": False,
            "validity": "active",
            "access_policy": "read_allowed",
            "created_at": "2026-11-16T01:00:00Z",
        }],
        "created_at": "2026-11-16T01:05:00Z",
        "content_hash": HISTORY_SHA256,
    }


def test_valid_typed_case_outcome_execution_and_history() -> None:
    case = EvaluationCase.model_validate(make_case_payload())
    outcome = EvaluationOutcome.model_validate(make_outcome_payload())
    protocol = ExecutionProtocol.model_validate(make_outcome_payload()["execution_protocol"])
    history = HistoryManifest.model_validate(make_history_payload())

    assert case.independence.gold_origin == "human_raw_media"
    assert outcome.strict_success is True
    assert outcome.certification_eligible is True
    assert protocol.mode == "fresh_independent"
    assert history.entries[0].fingerprint.content_hash == MEDIA_SHA256
    assert outcome.model_dump(mode="json")["reasoning_valid"] is True


def test_unknown_fields_are_not_silently_accepted() -> None:
    payload = make_case_payload()
    payload["executor"] = "hidden-route"
    with pytest.raises(ValidationError, match="extra_forbidden"):
        EvaluationCase.model_validate(payload)


def test_platform_regression_cannot_be_relabelled_independent() -> None:
    payload = make_case_payload()
    payload["independence"]["gold_origin"] = "platform_regression"
    with pytest.raises(ValidationError, match="independent gold|platform regression"):
        EvaluationCase.model_validate(payload)


def test_test_case_requires_distinct_annotators_and_adjudication() -> None:
    payload = make_case_payload()
    payload["split"] = "test"
    with pytest.raises(ValidationError, match="two distinct annotators"):
        EvaluationCase.model_validate(payload)

    second = deepcopy(payload["annotations"][0])
    second.update({
        "annotation_id": "annotation_fixture_2",
        "annotator_id": "annotator-2",
        "annotation_ref": "offline/annotations/case_fixture_1_b.json",
    })
    payload["annotations"].append(second)
    payload["adjudication"] = {
        "status": "complete",
        "decision_ref": "offline/adjudication/case_fixture_1.json",
        "adjudicator_id": "adjudicator-1",
        "completed_at": "2026-11-16T01:08:00Z",
        "disagreement_refs": [],
    }
    assert EvaluationCase.model_validate(payload).split == "test"


def test_v2_case_requires_dense_baseline_and_measured_timing() -> None:
    payload = make_case_payload()
    payload.update({
        "schema_version": "1.1.0",
        "dataset_version": "043-independent-gt@2",
        "comparison_protocol_ref": "043-evaluation-protocol@2",
    })
    payload["required_baseline_arms"].append("dense_full_clip")
    with pytest.raises(ValidationError, match="measured source timing"):
        EvaluationCase.model_validate(payload)
    payload["source"]["measured_timing_evidence_ref"] = "offline/timing/video_fixture_1.json"
    case = EvaluationCase.model_validate(payload)
    assert "dense_full_clip" in case.required_baseline_arms


def test_v2_case_requires_explicit_segmentation_array() -> None:
    payload = make_case_payload()
    payload.update({
        "schema_version": "1.1.0",
        "dataset_version": "043-independent-gt@2",
        "comparison_protocol_ref": "043-evaluation-protocol@2",
    })
    payload["required_baseline_arms"].append("dense_full_clip")
    payload["source"]["measured_timing_evidence_ref"] = "offline/timing/video_fixture_1.json"
    payload.pop("segmentation_gold")
    with pytest.raises(ValidationError, match="explicit segmentation_gold"):
        EvaluationCase.model_validate(payload)
    payload["segmentation_gold"] = []
    assert EvaluationCase.model_validate(payload).segmentation_gold == []


def test_reasoning_false_can_never_claim_strict_success() -> None:
    payload = make_outcome_payload()
    payload["reasoning_valid"] = False
    with pytest.raises(ValidationError, match="strict_success"):
        EvaluationOutcome.model_validate(payload)

    payload.update({
        "classification": "incorrect_answer",
        "strict_success": False,
        "certification_eligible": False,
    })
    payload["stability"]["passed"] = False
    outcome = EvaluationOutcome.model_validate(payload)
    assert outcome.semantic_correct is True
    assert outcome.reasoning_valid is False
    assert outcome.strict_success is False
    assert outcome.certification_eligible is False


def test_delivery_failure_is_an_incorrect_task_result() -> None:
    payload = make_outcome_payload()
    payload.update({
        "classification": "incorrect_answer",
        "strict_success": False,
        "certification_eligible": False,
        "delivery_complete": False,
    })
    payload["stability"]["passed"] = False
    outcome = EvaluationOutcome.model_validate(payload)
    assert outcome.answer_correctness == "correct"
    assert outcome.delivery_complete is False
    assert outcome.strict_success is False


def test_fresh_protocol_rejects_preexisting_index_even_with_valid_flags() -> None:
    payload = make_outcome_payload()
    payload["execution_protocol"]["accessed_artifact_classes"].append("preexisting_index")
    with pytest.raises(ValidationError, match="preexisting/answer-like"):
        EvaluationOutcome.model_validate(payload)


def test_fresh_protocol_cannot_carry_history_manifest() -> None:
    protocol = make_outcome_payload()["execution_protocol"]
    protocol["history_manifest"] = make_history_ref()
    with pytest.raises(ValidationError, match="cannot carry a history"):
        ExecutionProtocol.model_validate(protocol)


def test_fresh_protocol_rejects_regression_artifact_policy() -> None:
    protocol = make_outcome_payload()["execution_protocol"]
    protocol["current_attempt_artifact_policy"] = "regression_unrestricted"
    with pytest.raises(ValidationError, match="cannot use regression_unrestricted"):
        ExecutionProtocol.model_validate(protocol)


def test_history_rejects_unapproved_negative_memory_and_gold_access() -> None:
    payload = make_history_payload()
    payload["entries"][0].update({
        "artifact_kind": "negative_memory",
        "answer_like": True,
        "approval_status": "pending_review",
    })
    with pytest.raises(ValidationError, match="requires approval"):
        HistoryManifest.model_validate(payload)

    payload = make_history_payload()
    payload["entries"][0]["gold_witness_access"] = True
    with pytest.raises(ValidationError):
        HistoryManifest.model_validate(payload)


def test_generic_asset_case_leak_cannot_be_read_allowed() -> None:
    payload = make_history_payload()
    payload["generic_assets"][0]["contains_case_content"] = True
    with pytest.raises(ValidationError, match="contain no case content"):
        HistoryManifest.model_validate(payload)


def test_longitudinal_history_refs_must_match_execution_manifest() -> None:
    payload = make_outcome_payload()
    payload.update({
        "independent_run": False,
        "heldout_test": False,
        "certification_population": "other",
        "certification_eligible": False,
    })
    payload["arm"]["history_policy"] = {
        "protocol_mode": "longitudinal_memory",
        "real_history": True,
        "history_ref": "offline/history/hist_case_1.json",
        "history_manifest_sha256": HISTORY_SHA256,
    }
    payload["execution_protocol"].update({
        "mode": "longitudinal_memory",
        "preexisting_case_artifact_policy": "allow_declared_history_only",
        "history_manifest": make_history_ref(),
        "accessed_artifact_classes": ["raw_media", "preexisting_observation"],
    })
    assert EvaluationOutcome.model_validate(payload).independent_run is False

    payload["arm"]["history_policy"]["history_manifest_sha256"] = ARTIFACT_SHA256
    with pytest.raises(ValidationError, match="must match the execution history"):
        EvaluationOutcome.model_validate(payload)


def test_v2_certification_requires_matching_dataset_protocol_and_thresholds() -> None:
    payload = make_outcome_payload()
    payload["execution_protocol"]["protocol_version"] = "043-execution-protocol@2"
    with pytest.raises(ValidationError, match="certification_profile"):
        EvaluationOutcome.model_validate(payload)
    payload.update({
        "certification_profile": "043-certification@2",
        "dataset_version": "043-independent-gt@2",
        "threshold_set_id": "thresholds-v1",
    })
    with pytest.raises(ValidationError, match="profiles cannot be mixed"):
        EvaluationOutcome.model_validate(payload)
    payload["threshold_set_id"] = "thresholds-v2"
    assert EvaluationOutcome.model_validate(payload).certification_eligible is True


def test_unknown_cost_is_null_not_zero() -> None:
    payload = make_outcome_payload()
    payload["cost"]["usage"]["input_tokens"] = None
    with pytest.raises(ValidationError, match="unknown_dimensions"):
        EvaluationOutcome.model_validate(payload)
    payload["cost"]["unknown_dimensions"].append("input_tokens")
    payload["cost"]["attribution_status"] = "partial"
    assert EvaluationOutcome.model_validate(payload).cost.usage.input_tokens is None


def test_frozen_case_requires_freeze_provenance() -> None:
    payload = make_case_payload()
    payload["status"] = "frozen"
    with pytest.raises(ValidationError, match="freeze provenance"):
        EvaluationCase.model_validate(payload)
    payload["freeze"] = {
        "manifest_sha256": FREEZE_SHA256,
        "frozen_by": "offline-freezer",
        "frozen_at": "2026-11-16T01:15:00Z",
        "change_log_ref": "offline/freeze/changelog.json",
    }
    assert EvaluationCase.model_validate(payload).status == "frozen"
