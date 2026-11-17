"""043 评测执行协议的永久离线 Schema 正反例。

这些 fixture 只验证契约，不调用模型、不读取真实 gold，也不代表 B0 已运行。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

REPO = Path(__file__).resolve().parents[3]
CONTRACTS = REPO / "specs/043-unified-investigation-session/contracts"
OUTCOME_SCHEMA = "evaluation-outcome.schema.json"
HISTORY_SCHEMA = "evaluation-history-manifest.schema.json"

MEDIA_SHA256 = "01" * 32
ARTIFACT_SHA256 = "02" * 32
HISTORY_SHA256 = "03" * 32
ATTEMPT_MANIFEST_SHA256 = "04" * 32
GENERIC_ASSET_SHA256 = "05" * 32


def _load_schema(filename: str) -> dict:
    return json.loads((CONTRACTS / filename).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def outcome_validator() -> Draft202012Validator:
    return Draft202012Validator(
        _load_schema(OUTCOME_SCHEMA),
        format_checker=Draft202012Validator.FORMAT_CHECKER,
    )


@pytest.fixture(scope="module")
def history_validator() -> Draft202012Validator:
    return Draft202012Validator(
        _load_schema(HISTORY_SCHEMA),
        format_checker=Draft202012Validator.FORMAT_CHECKER,
    )


def _history_ref(*, answer_like_entries: int = 0) -> dict:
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


def _fresh_outcome() -> dict:
    """最小但完整的合法 fresh 正向控制例；每次调用均返回新对象。"""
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
            "checked_inputs": [
                "platform_reports",
                "task_answers",
                "human_review_witnesses",
                "platform_memory",
                "source_splits",
                "near_duplicates",
                "prior_case_observations",
                "prior_case_measurements",
                "derived_indexes",
                "derived_semantic_artifacts",
                "entity_timelines",
                "instance_ledgers",
                "answer_like_memories",
                "evidence_units",
                "generic_static_assets",
                "current_attempt_artifacts",
            ],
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


def _longitudinal_outcome(arm_id: str) -> dict:
    outcome = _fresh_outcome()
    outcome["outcome_id"] = f"out_longitudinal_{arm_id}"
    outcome["run_id"] = f"run_longitudinal_{arm_id}"
    outcome["attempt_id"] = f"attempt_longitudinal_{arm_id}"
    outcome["trace_ref"]["run_id"] = outcome["run_id"]
    outcome["independent_run"] = False
    outcome["heldout_test"] = False
    outcome["certification_population"] = "other"
    outcome["certification_eligible"] = False

    has_history = arm_id == "unified"
    outcome["arm"]["arm_id"] = arm_id
    outcome["arm"]["history_policy"] = {
        "protocol_mode": "longitudinal_memory",
        "real_history": has_history,
        "history_ref": "offline/history/hist_case_1.json" if has_history else None,
        "history_manifest_sha256": HISTORY_SHA256 if has_history else None,
    }
    protocol = outcome["execution_protocol"]
    protocol.update({
        "mode": "longitudinal_memory",
        "preexisting_case_artifact_policy": "allow_declared_history_only",
        "history_manifest": _history_ref(),
        "accessed_artifact_classes": (
            ["raw_media", "preexisting_observation"] if has_history else ["raw_media"]
        ),
    })
    return outcome


def _valid_history_manifest() -> dict:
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


def _errors(validator: Draft202012Validator, payload: dict) -> list:
    return sorted(
        validator.iter_errors(payload),
        key=lambda error: (
            tuple(str(part) for part in error.absolute_path),
            error.validator,
            error.message,
        ),
    )


def _summary(errors: list) -> str:
    return "; ".join(
        f"{list(error.absolute_path)} [{error.validator}]: {error.message}"
        for error in errors
    )


def _assert_valid(validator: Draft202012Validator, payload: dict) -> None:
    errors = _errors(validator, payload)
    assert not errors, _summary(errors)


def _assert_rejected_at(
    validator: Draft202012Validator,
    payload: dict,
    path: tuple[str | int, ...],
    validator_name: str,
) -> None:
    errors = _errors(validator, payload)
    assert errors, "非法 fixture 必须被 Schema 拒绝"
    matches = [
        error for error in errors
        if tuple(error.absolute_path) == path and error.validator == validator_name
    ]
    assert matches, f"未因预期字段/规则被拒绝：{_summary(errors)}"


@pytest.mark.parametrize("filename", [OUTCOME_SCHEMA, HISTORY_SCHEMA])
def test_evaluation_schemas_meta_validate(filename: str) -> None:
    """包括 evaluation-history-manifest 在内，契约自身必须满足 Draft 2020-12。"""
    Draft202012Validator.check_schema(_load_schema(filename))


def test_fresh_independent_valid_outcome(
    outcome_validator: Draft202012Validator,
) -> None:
    outcome = _fresh_outcome()
    _assert_valid(outcome_validator, outcome)
    assert outcome["independent_run"] is True
    assert outcome["certification_eligible"] is True


def test_strict_success_rejects_invalid_reasoning_even_when_semantics_match(
    outcome_validator: Draft202012Validator,
) -> None:
    outcome = _fresh_outcome()
    outcome["reasoning_valid"] = False
    _assert_rejected_at(
        outcome_validator,
        outcome,
        ("reasoning_valid",),
        "const",
    )


def test_correct_text_with_missing_delivery_is_an_incorrect_task_result(
    outcome_validator: Draft202012Validator,
) -> None:
    outcome = _fresh_outcome()
    outcome["classification"] = "incorrect_answer"
    outcome["strict_success"] = False
    outcome["certification_eligible"] = False
    outcome["delivery_complete"] = False
    _assert_valid(outcome_validator, outcome)
    assert outcome["answer_correctness"] == "correct"
    assert outcome["strict_success"] is False


def test_fresh_rejects_preexisting_index_even_with_valid_flags(
    outcome_validator: Draft202012Validator,
) -> None:
    outcome = _fresh_outcome()
    outcome["execution_protocol"]["accessed_artifact_classes"].append(
        "preexisting_index"
    )
    _assert_rejected_at(
        outcome_validator,
        outcome,
        ("execution_protocol", "accessed_artifact_classes"),
        "not",
    )


def test_execution_and_arm_protocol_modes_must_match(
    outcome_validator: Draft202012Validator,
) -> None:
    outcome = _fresh_outcome()
    outcome["arm"]["history_policy"]["protocol_mode"] = "longitudinal_memory"
    _assert_rejected_at(
        outcome_validator,
        outcome,
        ("arm", "history_policy", "protocol_mode"),
        "const",
    )


def test_no_index_rejects_current_attempt_index(
    outcome_validator: Draft202012Validator,
) -> None:
    outcome = _fresh_outcome()
    outcome["arm"]["arm_id"] = "no_index"
    protocol = outcome["execution_protocol"]
    protocol.update({
        "current_attempt_artifact_policy": "allow_except_index_and_catalog",
        "current_attempt_manifest_ref": "offline/attempts/attempt_fresh_1.json",
        "current_attempt_manifest_sha256": ATTEMPT_MANIFEST_SHA256,
        "accessed_artifact_classes": ["raw_media", "current_attempt_observation"],
    })
    _assert_valid(outcome_validator, outcome)

    protocol["accessed_artifact_classes"] = ["raw_media", "current_attempt_index"]
    _assert_rejected_at(
        outcome_validator,
        outcome,
        ("execution_protocol", "accessed_artifact_classes"),
        "not",
    )


@pytest.mark.parametrize("arm_id", ["unified", "no_memory"])
def test_longitudinal_unified_and_no_memory_are_valid_but_not_fresh(
    outcome_validator: Draft202012Validator,
    arm_id: str,
) -> None:
    outcome = _longitudinal_outcome(arm_id)
    _assert_valid(outcome_validator, outcome)
    assert outcome["execution_protocol"]["mode"] == "longitudinal_memory"
    assert outcome["arm"]["history_policy"]["real_history"] is (arm_id == "unified")
    assert outcome["independent_run"] is False
    assert outcome["certification_eligible"] is False


def test_longitudinal_memory_arm_cannot_have_empty_history(
    outcome_validator: Draft202012Validator,
) -> None:
    outcome = _longitudinal_outcome("unified")
    outcome["arm"]["history_policy"].update({
        "real_history": False,
        "history_ref": None,
        "history_manifest_sha256": None,
    })
    _assert_rejected_at(
        outcome_validator,
        outcome,
        ("arm", "history_policy", "real_history"),
        "const",
    )
    outcome["execution_protocol"]["protocol_valid"] = False
    _assert_valid(outcome_validator, outcome)


def test_non_independent_regression_allows_real_history_but_never_fresh(
    outcome_validator: Draft202012Validator,
) -> None:
    outcome = _fresh_outcome()
    outcome["outcome_id"] = "out_regression_1"
    outcome["run_id"] = "run_regression_1"
    outcome["attempt_id"] = "attempt_regression_1"
    outcome["trace_ref"]["run_id"] = outcome["run_id"]
    outcome["independent_run"] = False
    outcome["heldout_test"] = False
    outcome["certification_population"] = "non_independent_regression"
    outcome["certification_eligible"] = False
    outcome["independence"].update({
        "case_independent": False,
        "violation_codes": ["platform_report", "answer_like_memory"],
        "witness_leak_detected": True,
    })
    outcome["arm"]["history_policy"] = {
        "protocol_mode": "non_independent_regression",
        "real_history": True,
        "history_ref": "offline/history/hist_case_1.json",
        "history_manifest_sha256": HISTORY_SHA256,
    }
    outcome["execution_protocol"].update({
        "mode": "non_independent_regression",
        "preexisting_case_artifact_policy": "allow_regression_only",
        "current_attempt_artifact_policy": "regression_unrestricted",
        "history_manifest": _history_ref(answer_like_entries=1),
        "accessed_artifact_classes": [
            "raw_media",
            "preexisting_observation",
            "platform_report",
            "answer_like_memory",
        ],
    })
    _assert_valid(outcome_validator, outcome)
    assert outcome["arm"]["history_policy"]["real_history"] is True
    assert outcome["independent_run"] is False
    assert outcome["certification_eligible"] is False


def test_history_manifest_valid_fixture(
    history_validator: Draft202012Validator,
) -> None:
    _assert_valid(history_validator, _valid_history_manifest())


def test_history_manifest_rejects_unapproved_negative_memory_read(
    history_validator: Draft202012Validator,
) -> None:
    manifest = _valid_history_manifest()
    manifest["entries"][0].update({
        "artifact_kind": "negative_memory",
        "answer_like": True,
        "approval_status": "pending_review",
    })
    _assert_rejected_at(
        history_validator,
        manifest,
        ("entries", 0, "approval_status"),
        "const",
    )


def test_history_manifest_rejects_gold_or_witness_access(
    history_validator: Draft202012Validator,
) -> None:
    manifest = _valid_history_manifest()
    manifest["entries"][0]["gold_witness_access"] = True
    _assert_rejected_at(
        history_validator,
        manifest,
        ("entries", 0, "gold_witness_access"),
        "const",
    )


def test_dense_full_clip_requires_actual_input_manifest(
    outcome_validator: Draft202012Validator,
) -> None:
    outcome = _fresh_outcome()
    outcome["arm"]["arm_id"] = "dense_full_clip"
    outcome["dense_input_attestation"] = {
        "manifest_ref": "offline/attempts/dense_frames.json",
        "manifest_sha256": ATTEMPT_MANIFEST_SHA256,
        "manifest_schema": "evaluation-input-manifest@1",
        "validation_status": "passed",
        "call_count": 1,
        "decoded_frame_count": 30,
        "model_input_frame_count": 30,
        "semantic_success_frame_count": 30,
        "l0_full_duration_coverage": True,
    }
    outcome["execution_protocol"].update({
        "current_attempt_manifest_ref": "offline/attempts/dense_frames.json",
        "current_attempt_manifest_sha256": ATTEMPT_MANIFEST_SHA256,
        "accessed_artifact_classes": ["raw_media", "current_attempt_observation"],
    })
    _assert_valid(outcome_validator, outcome)

    outcome["execution_protocol"]["current_attempt_manifest_ref"] = None
    _assert_rejected_at(
        outcome_validator,
        outcome,
        ("execution_protocol", "current_attempt_manifest_ref"),
        "type",
    )
    outcome["execution_protocol"]["current_attempt_manifest_ref"] = "offline/attempts/dense_frames.json"
    outcome["dense_input_attestation"]["validation_status"] = "failed"
    _assert_rejected_at(
        outcome_validator,
        outcome,
        ("dense_input_attestation", "validation_status"),
        "const",
    )


def test_no_memory_is_not_a_valid_fresh_baseline(
    outcome_validator: Draft202012Validator,
) -> None:
    outcome = _fresh_outcome()
    outcome["arm"]["arm_id"] = "no_memory"
    outcome["independent_run"] = False
    outcome["certification_eligible"] = False
    outcome["execution_protocol"]["protocol_valid"] = False
    _assert_valid(outcome_validator, outcome)

    outcome["independent_run"] = True
    outcome["certification_eligible"] = True
    outcome["execution_protocol"]["protocol_valid"] = True
    _assert_rejected_at(
        outcome_validator,
        outcome,
        ("execution_protocol", "protocol_valid"),
        "const",
    )


def test_v2_certification_requires_matching_profile(
    outcome_validator: Draft202012Validator,
) -> None:
    outcome = _fresh_outcome()
    outcome["execution_protocol"]["protocol_version"] = "043-execution-protocol@2"
    assert _errors(outcome_validator, outcome), "v2 缺 certification_profile 必须被拒绝"
    outcome["certification_profile"] = "043-certification@2"
    outcome["dataset_version"] = "043-independent-gt@2"
    outcome["threshold_set_id"] = "thresholds-v2"
    _assert_valid(outcome_validator, outcome)
    outcome["threshold_set_id"] = "thresholds-v1"
    _assert_rejected_at(
        outcome_validator,
        outcome,
        ("threshold_set_id",),
        "const",
    )


def test_real_provider_is_separate_from_controlled_baselines(
    outcome_validator: Draft202012Validator,
) -> None:
    outcome = _fresh_outcome()
    outcome["arm"].update({
        "arm_id": "provider_real",
        "arm_class": "provider_comparison",
    })
    outcome["independent_run"] = False
    outcome["heldout_test"] = False
    outcome["certification_population"] = "other"
    outcome["certification_eligible"] = False
    outcome["provider_attestation"] = None
    _assert_rejected_at(
        outcome_validator,
        outcome,
        ("provider_attestation",),
        "type",
    )
    outcome["provider_attestation"] = {
        "provider_manifest_ref": "offline/providers/interaction.json",
        "provider_version": "1.0.0",
        "implementation_digest": "provider-fixture-digest",
        "admission": "evaluation_only",
        "real_call_count": 1,
        "mock_call_count": 0,
        "request_response_manifest_ref": {
            "artifact_id": "provider_calls_1",
            "kind": "provider_call_manifest",
            "sha256": ARTIFACT_SHA256,
        },
    }
    _assert_valid(outcome_validator, outcome)
    assert outcome["certification_eligible"] is False

