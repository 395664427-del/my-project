"""043 真实源时基与通用时间分段契约正反例；不读取真实媒体或模型。"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from scripts.check_investigation_eval_manifest import (
    dataset_manifest_issues,
    dense_manifest_issues,
)

REPO = Path(__file__).resolve().parents[3]
FEATURE = REPO / "specs/043-unified-investigation-session"
CONTRACTS = FEATURE / "contracts"
SHA = "02" * 32


def _schema(name: str) -> dict:
    return json.loads((CONTRACTS / name).read_text(encoding="utf-8"))


def _validator(name: str) -> Draft202012Validator:
    return Draft202012Validator(
        _schema(name),
        format_checker=Draft202012Validator.FORMAT_CHECKER,
    )


def _errors(validator: Draft202012Validator, payload: dict) -> list:
    return sorted(validator.iter_errors(payload), key=lambda error: list(error.absolute_path))


def _assert_valid(validator: Draft202012Validator, payload: dict) -> None:
    errors = _errors(validator, payload)
    assert not errors, "\n".join(error.message for error in errors)


def _assert_invalid(validator: Draft202012Validator, payload: dict) -> None:
    assert _errors(validator, payload), "非法 fixture 必须被 Schema 拒绝"


def _artifact(artifact_id: str) -> dict:
    return {"artifact_id": artifact_id, "kind": "source_frame", "sha256": SHA}


def _reason(code: str = "review_complete", *, evidence: bool = True) -> dict:
    return {
        "code": code,
        "text": {"zh": "复核完成", "en": "Review complete"},
        "evidence_ids": ["obs_process"] if evidence else [],
    }


def _frame(index: int, *, clock_source: str = "decoded_pts") -> dict:
    actual = clock_source != "synthesized_unverified"
    return {
        "source_id": "video_fixture",
        "stream_index": 0,
        "timebase_id": "tb_fixture",
        "timebase_version": "pts-v1",
        "presentation_index": index,
        "decode_index": index,
        "pts_ticks": 90000 + index * 3000 if actual else None,
        "codec_time_base": {"numerator": 1, "denominator": 90000},
        "source_start_pts_ticks": 90000 if actual else None,
        "pts_time_s": 1.0 + index / 30 if actual else None,
        "normalized_t_s": index / 30 if actual else index / 30,
        "frame_artifact_ref": _artifact(f"frame_{index}"),
        "decode_status": "decoded",
        "seek_measurement_id": "seek_fixture" if index == 0 else None,
        "clock_source": clock_source,
        "calibration_ref": "cfr-anchor-review-v1" if clock_source == "verified_cfr" else None,
        "estimated": clock_source != "decoded_pts" and clock_source != "packet_pts",
        "estimation_reason": None if actual else _reason("unverified_timing", evidence=False),
        "boundary_eligible": actual,
    }


def _source_manifest() -> dict:
    frames = [_frame(0), _frame(1), _frame(2)]
    return {
        "schema_version": "1.0.0",
        "timing": {
            "timing_id": "tim_fixture",
            "source_id": "video_fixture",
            "timebase_id": "tb_fixture",
            "timebase_version": "pts-v1",
            "fps_mode": "cfr",
            "first_pts_ticks": 90000,
            "last_pts_ticks": 96000,
            "source_start_time_s": 1.0,
            "decoded_frame_count": 3,
            "measured_duration_s": 0.1,
            "frame_interval_stats": {
                "min_s": 1 / 30,
                "max_s": 1 / 30,
                "mean_s": 1 / 30,
                "p50_s": 1 / 30,
                "p95_s": 1 / 30,
            },
            "duplicate_or_nonmonotonic_pts": False,
            "frame_manifest_ref": _artifact("independent_decode_manifest"),
            "method": {
                "capability_id": "media.decode.pts",
                "capability_version": "1.0.0",
                "parameters_hash": "decode-fixture-v1",
            },
            "validity": "valid",
            "origin": "independent_decoder",
        },
        "frames": frames,
        "seeks": [{
            "seek_measurement_id": "seek_fixture",
            "requested_t_s": 0.0,
            "landed_frame": frames[0],
            "seek_mode": "accurate_seek",
            "signed_error_s": 0.0,
            "abs_error_s": 0.0,
            "tolerance_ref": "seek-test-tolerance-v1",
            "validity": "valid",
            "unknown_reason": None,
        }],
    }


def _uncertainty() -> dict:
    return {
        "lower_s": 0.0,
        "upper_s": 2 / 30,
        "lower_frame": _frame(0),
        "upper_frame": _frame(2),
        "review_id": "brev_fixture",
        "unknown_reason": None,
    }


def _phase(evidence_id: str, mode: str, index: int) -> dict:
    return {
        "evidence_id": evidence_id,
        "evidence_mode": mode,
        "source_frames": [_frame(index)],
    }


def _confidence(level: str = "medium") -> dict:
    return {
        "level": level,
        "policy_ref": "evidence-confidence-v1",
        "basis": [{"zh": "证据政策计算", "en": "Computed by the evidence policy"}],
        "direct_continuous_evidence": True,
        "content_verification_status": "supported",
        "limiting_factors": ["boundary_uncertain"] if level == "medium" else [],
        "calibration_ref": None,
        "producer_score": 0.8,
        "producer_score_semantics": "uncalibrated",
    }


def _result() -> dict:
    return {
        "schema_version": "1.0.0",
        "result_id": "tsr_fixture",
        "investigation_id": "inv_fixture",
        "tenant_id": "tenant_fixture",
        "user_id": "user_fixture",
        "source_timing": {
            "timing_id": "tim_fixture",
            "source_id": "video_fixture",
            "timebase_id": "tb_fixture",
            "timebase_version": "pts-v1",
            "fps_mode": "cfr",
            "frame_manifest_ref": _artifact("independent_decode_manifest"),
            "validity": "valid",
            "origin": "independent_decoder",
        },
        "scope": {"t_start": 0.0, "t_end": 0.1, "timebase_id": "tb_fixture", "timebase_version": "pts-v1"},
        "category_taxonomy_ref": "generic-actions-v1",
        "criteria_ref": "generic-action-evidence-v1",
        "review_policy_ref": "boundary-review-v1",
        "candidate_boundaries": [{
            "boundary_id": "bnd_fixture",
            "kind": "transition",
            "provisional_t_s": 1 / 30,
            "candidate_neighborhood": {"t_start": 0.0, "t_end": 0.1, "timebase_id": "tb_fixture", "timebase_version": "pts-v1"},
            "evidence_ids": ["obs_candidate"],
        }],
        "boundary_reviews": [{
            "review_id": "brev_fixture",
            "candidate_boundary_id": "bnd_fixture",
            "execution_status": "performed",
            "decision": "localized",
            "before_frame": _frame(0),
            "center_frame": _frame(1),
            "after_frame": _frame(2),
            "observation_ids": ["obs_before", "obs_process", "obs_after"],
            "refined_boundary": {"t_start": 0.02, "t_end": 0.04, "timebase_id": "tb_fixture", "timebase_version": "pts-v1"},
            "uncertainty": _uncertainty(),
            "iterations": 1,
            "stop_reason": _reason(),
        }],
        "segments": [{
            "segment_id": "seg_fixture",
            "window": {"t_start": 0.0, "t_end": 1 / 30, "timebase_id": "tb_fixture", "timebase_version": "pts-v1"},
            "start_uncertainty": None,
            "end_uncertainty": _uncertainty(),
            "category": {"id": "generic_action", "label": {"zh": "通用动作", "en": "Generic action"}},
            "activity_status": "completed",
            "activity_observed": True,
            "outcome_observed": None,
            "outcome_status": "not_assessed",
            "end_visibility": "visible",
            "direct_evidence": [
                _phase("obs_before", "before_state", 0),
                _phase("obs_process", "process", 1),
                _phase("obs_after", "after_state", 2),
            ],
            "coverage_refs": ["cov_fixture"],
            "alternative_explanations": [],
            "resolution_status": "resolved",
            "reason": None,
            "confidence": _confidence(),
        }],
        "observation_ids": ["obs_before", "obs_process", "obs_after"],
        "coverage_observation_ids": ["cov_fixture"],
        "uncovered_windows": [],
        "unknowns": [],
        "validity": "valid",
        "method": {
            "capability_id": "video.temporal.segment",
            "capability_version": "1.0.0",
            "provider_id": "prv_fixture",
            "provider_version": "1.0.0",
            "parameters_hash": "segment-fixture-v1",
        },
        "created_at": "2026-11-16T04:00:00Z",
    }


@pytest.mark.parametrize("filename", [
    "source-frame-locator.schema.json",
    "temporal-segmentation.schema.json",
    "investigation-session.schema.json",
    "evidence-graph.schema.json",
    "coverage-observation.schema.json",
    "provider-manifest.schema.json",
    "evaluation-case.schema.json",
    "evaluation-outcome.schema.json",
])
def test_temporal_related_schemas_meta_validate(filename: str) -> None:
    Draft202012Validator.check_schema(_schema(filename))


def test_eval_manifest_schema_meta_validates() -> None:
    Draft202012Validator.check_schema(
        json.loads((FEATURE / "eval/manifest.schema.json").read_text(encoding="utf-8"))
    )


def test_source_manifest_accepts_measured_nonzero_origin_pts() -> None:
    _assert_valid(_validator("source-frame-locator.schema.json"), _source_manifest())


def test_unverified_frame_no_over_fps_cannot_be_boundary_eligible() -> None:
    manifest = _source_manifest()
    manifest["frames"][0] = _frame(0, clock_source="synthesized_unverified")
    manifest["frames"][0]["boundary_eligible"] = True
    _assert_invalid(_validator("source-frame-locator.schema.json"), manifest)


def test_unknown_seek_error_must_be_null_not_zero() -> None:
    manifest = _source_manifest()
    manifest["seeks"][0].update({
        "validity": "unknown",
        "landed_frame": None,
        "signed_error_s": 0.0,
        "abs_error_s": 0.0,
        "unknown_reason": _reason("unverified_timing", evidence=False),
    })
    _assert_invalid(_validator("source-frame-locator.schema.json"), manifest)


def test_completed_segment_with_phase_evidence_is_valid() -> None:
    _assert_valid(_validator("temporal-segmentation.schema.json"), _result())


def test_completed_without_process_evidence_is_rejected() -> None:
    result = _result()
    result["segments"][0]["direct_evidence"] = [
        evidence for evidence in result["segments"][0]["direct_evidence"]
        if evidence["evidence_mode"] != "process"
    ]
    _assert_invalid(_validator("temporal-segmentation.schema.json"), result)


def test_outcome_success_cannot_be_invented_from_action_completion() -> None:
    result = _result()
    result["segments"][0]["outcome_status"] = "succeeded"
    _assert_invalid(_validator("temporal-segmentation.schema.json"), result)


def test_outcome_observed_false_requires_counter_evidence() -> None:
    result = _result()
    result["segments"][0]["outcome_observed"] = False
    result["segments"][0]["outcome_status"] = "failed"
    _assert_invalid(_validator("temporal-segmentation.schema.json"), result)


def test_provider_failure_is_unavailable_not_content_undeterminable() -> None:
    result = _result()
    segment = result["segments"][0]
    segment.update({
        "activity_status": "undeterminable",
        "resolution_status": "observation_unavailable",
        "reason": _reason("provider_missing"),
        "confidence": _confidence("not_applicable"),
    })
    _assert_valid(_validator("temporal-segmentation.schema.json"), result)
    segment["resolution_status"] = "content_undeterminable"
    _assert_invalid(_validator("temporal-segmentation.schema.json"), result)


def test_sampling_gap_cannot_be_hidden_inside_other_category() -> None:
    result = _result()
    result["segments"][0]["resolution_status"] = "other"
    result["segments"][0]["reason"] = _reason("sampling_gap")
    _assert_invalid(_validator("temporal-segmentation.schema.json"), result)


def test_unavailable_segment_cannot_remain_completed() -> None:
    result = _result()
    result["segments"][0]["resolution_status"] = "observation_unavailable"
    result["segments"][0]["reason"] = _reason("sampling_gap")
    result["segments"][0]["confidence"] = _confidence("not_applicable")
    _assert_invalid(_validator("temporal-segmentation.schema.json"), result)


def test_activity_not_observed_requires_counter_evidence() -> None:
    result = _result()
    result["segments"][0]["activity_observed"] = False
    _assert_invalid(_validator("temporal-segmentation.schema.json"), result)


def test_high_confidence_requires_content_verification() -> None:
    result = _result()
    confidence = _confidence("high")
    confidence["content_verification_status"] = "not_performed"
    result["segments"][0]["confidence"] = confidence
    _assert_invalid(_validator("temporal-segmentation.schema.json"), result)


def test_localized_boundary_requires_before_process_after_frames() -> None:
    result = _result()
    result["boundary_reviews"][0]["after_frame"] = None
    _assert_invalid(_validator("temporal-segmentation.schema.json"), result)


def test_legacy_null_source_frame_is_allowed_but_unverified_true_is_rejected() -> None:
    schema = _schema("coverage-observation.schema.json")
    validator = Draft202012Validator({"$defs": schema["$defs"], "$ref": "#/$defs/ObservedInstant"})
    instant = {"t": 0.0, "frame_no": 0, "observation_id": "obs_legacy", "source_frame": None}
    _assert_valid(validator, instant)
    instant["source_frame"] = _frame(0, clock_source="synthesized_unverified")
    instant["source_frame"]["boundary_eligible"] = True
    _assert_invalid(validator, instant)


def _provider_manifest(status: str = "evaluation_only") -> dict:
    bilingual = {"zh": "对象交互测量", "en": "Object interaction measurement"}
    return {
        "schema_version": "1.1.0",
        "provider_id": "prv_interaction",
        "capability_id": "video.interaction.measure",
        "version": "1.0.0",
        "status": status,
        "capability": {
            "kind": "interaction_measurement",
            "layer": "measurement",
            "name": bilingual,
            "description": bilingual,
            "not_capable": {"zh": "不证明结果达成", "en": "Does not prove outcome achievement"},
        },
        "claim_support": {
            "presence_only": "supported",
            "contact_or_relation": "supported",
            "measurement_only": "supported",
            "continuous_process": "supported",
            "outcome_observation": "unknown",
            "outcome_achievement": "unsupported",
        },
        "implementation": {
            "kind": "builtin",
            "artifact_ref": "providers/interaction",
            "digest": "provider-fixture-digest",
            "entrypoint": "panoptes.providers.interaction:run",
            "runtime": "python-3.11",
            "declarative_only": False,
        },
        "input_schema": {"$schema": "https://json-schema.org/draft/2020-12/schema", "type": "object"},
        "output_schema": {"$schema": "https://json-schema.org/draft/2020-12/schema", "type": "object"},
        "argument_policy": {
            "empty_object_rule": "allowed_only_when_input_schema_has_no_required_inputs",
            "typed_schema_is_authoritative": True,
            "secrets_forbidden": True,
        },
        "tool_card": {
            "name": "measure_interaction",
            "layer": "measurement",
            "input_schema_ref": "#/input_schema",
            "output_schema_ref": "#/output_schema",
            "cost": {"tokens": 0, "wall_s": None, "frames": None, "small_model": True},
            "permission": "read",
            "coverage": {"lane": "measured", "density_fps": 2.0},
            "failure": {"code": "measurement_invalid", "fallback": {"zh": "测量无效", "en": "Measurement invalid"}},
            "evidence": {"shape": "measurement"},
            "not_capable": bilingual,
            "i18n": bilingual,
        },
        "cost_model": {
            "estimate_method": "actual_wrapper_measurement",
            "usage_dimensions": ["cpu_s", "wall_s"],
            "unknown_policy": "null_not_zero",
            "direct_and_indirect_model_calls_required": True,
            "local_compute_required": True,
        },
        "coverage_semantics": {
            "partition": "measured",
            "failure_partition": "failed",
            "modalities": ["visual"],
            "roi_policy": "required",
            "actual_timestamps_required": True,
            "max_gap_required": True,
            "question_scoped_required": True,
            "semantic_status_required": True,
            "measurement_validity_required": True,
            "source_frame_refs_required": True,
            "seek_measurement_required": True,
            "actual_model_input_manifest_required": True,
        },
        "validity_semantics": {
            "measurement_validity_values": ["valid", "invalid", "unknown"],
            "invalid_reason_codes": ["target_missing"],
            "control_policy_ref": None,
            "not_applicable_reason_required": True,
        },
        "invocation": {
            "timeout_s": 10,
            "idempotency_required": True,
            "cancellation": {
                "supported": True,
                "grace_s": 1,
                "late_result_policy": "record_rejected_without_state_merge",
            },
            "health": {
                "check_method": "local_self_test",
                "interval_s": 60,
                "timeout_s": 2,
                "status": "ready",
                "last_checked_at": None,
                "reason_code": None,
            },
        },
        "security": {
            "license": {"spdx_id": "Apache-2.0", "status": "approved", "review_ref": "license-review-v1"},
            "signature": {"algorithm": "sha256", "signed_digest": "provider-signature-digest", "status": "verified", "review_ref": "signature-review-v1"},
            "sandbox": {
                "profile": "local-restricted",
                "filesystem_policy": "read_refs_only",
                "network_policy": "disabled",
                "resource_limits": {"cpu_s": None, "wall_s": None, "memory_bytes": None, "storage_bytes": None},
            },
            "permissions": ["read_media"],
            "credentials_policy": "runtime_injection_only_no_manifest_credentials",
            "supply_chain_review_ref": "supply-review-v1",
            "withdrawal_review_ref": "withdrawal-review-v1",
        },
        "quality_gate": {
            "status": "pending" if status == "evaluation_only" else "passed",
            "independent_dataset_ref": None,
            "baseline_refs": [],
            "human_review_ref": None,
            "bilingual_review_ref": None,
            "rollback_plan_ref": "provider-rollback-v1",
            "evidence_refs": [],
        },
        "isolation": {
            "configuration_scope": "tenant",
            "content_scope": "tenant_user",
            "unauthorized_and_missing_share_404": True,
        },
        "registration": {
            "extension_registration_ref": "extension-interaction-v1",
            "pack_installation_ref": None,
            "capability_catalog_ref": "video.interaction.measure",
        },
        "dependencies": [],
        "created_at": "2026-11-16T04:00:00Z",
        "updated_at": "2026-11-16T04:00:00Z",
    }


def test_evaluation_only_provider_is_not_production_active() -> None:
    validator = _validator("provider-manifest.schema.json")
    _assert_valid(validator, _provider_manifest("evaluation_only"))
    active = _provider_manifest("active")
    active["quality_gate"]["status"] = "pending"
    _assert_invalid(validator, active)


def test_v1_provider_is_legacy_but_cannot_use_evaluation_only() -> None:
    validator = _validator("provider-manifest.schema.json")
    legacy = _provider_manifest("draft")
    legacy["schema_version"] = "1.0.0"
    del legacy["claim_support"]
    _assert_valid(validator, legacy)
    legacy["status"] = "evaluation_only"
    legacy["quality_gate"]["status"] = "pending"
    _assert_invalid(validator, legacy)


def test_v1_active_provider_cannot_bypass_v11_quality_admission() -> None:
    manifest = _provider_manifest("active")
    manifest["schema_version"] = "1.0.0"
    del manifest["claim_support"]
    _assert_invalid(_validator("provider-manifest.schema.json"), manifest)


def test_visual_provider_cannot_waive_source_frame_and_input_manifest() -> None:
    manifest = _provider_manifest("evaluation_only")
    manifest["coverage_semantics"]["source_frame_refs_required"] = False
    manifest["coverage_semantics"]["actual_model_input_manifest_required"] = False
    _assert_invalid(_validator("provider-manifest.schema.json"), manifest)


def test_v2_case_protocol_cannot_use_a_v1_schema_profile() -> None:
    validator = _validator("evaluation-case.schema.json")
    payload = {
        "schema_version": "1.0.0",
        "comparison_protocol_ref": "043-evaluation-protocol@2",
    }
    errors = _errors(validator, payload)
    assert any(
        tuple(error.absolute_path) == ("schema_version",) and error.validator == "const"
        for error in errors
    ), "v1 schema_version 与 v2 comparison_protocol_ref 必须被拒绝"


def _window(start: float = 0.0, end: float = 0.1) -> dict:
    return {
        "t_start": start,
        "t_end": end,
        "timebase_id": "tb_fixture",
        "timebase_version": "pts-v1",
    }


def _roi() -> dict:
    return {
        "kind": "full_frame",
        "coordinate_space": "not_applicable",
        "bbox": None,
        "polygon": None,
        "frame_width": None,
        "frame_height": None,
        "srid": None,
        "target_entity_ids": [],
        "target_tracklet_ids": [],
    }


def _boundary_gold(lower: float, upper: float) -> dict:
    return {
        "lower_s": lower,
        "upper_s": upper,
        "lower_frame_ref": "frame_0",
        "upper_frame_ref": "frame_2",
    }


def _segmentation_gold() -> dict:
    return {
        "segment_id": "seg_gold",
        "window": _window(),
        "category_id": "generic_action",
        "taxonomy_version": "generic-actions-v1",
        "activity_status": "completed",
        "activity_observed": True,
        "outcome_observed": None,
        "outcome_status": "not_assessed",
        "end_visibility": "visible",
        "actor_entity_ids": ["entity_actor"],
        "target_entity_ids": ["entity_target"],
        "start_uncertainty": _boundary_gold(0.0, 0.02),
        "end_uncertainty": _boundary_gold(0.02, 0.04),
        "evidence_ids": ["gold_evidence_1"],
        "resolution_status": "resolved",
    }


def _evaluation_case() -> dict:
    window = _window()
    return {
        "schema_version": "1.1.0",
        "case_id": "case_v2",
        "case_version": "1.0.0",
        "dataset_id": "offline-v2-fixture",
        "dataset_version": "043-independent-gt@2",
        "split": "test",
        "task_type": "temporal_state",
        "task_family": "temporal_state",
        "comparison_protocol_ref": "043-evaluation-protocol@2",
        "segmentation_gold": [_segmentation_gold()],
        "adversarial_tags": [],
        "paraphrase_group_id": None,
        "source": {
            "source_video_id": "video_fixture",
            "source_group_id": "source_group_fixture",
            "scene_id": "scene_fixture",
            "capture_session_id": "capture_fixture",
            "media_ref": "offline/video.mp4",
            "sha256": SHA,
            "duration_s": 0.1,
            "fps": 30.0,
            "license_ref": "license-fixture",
            "anonymization_status": "complete",
            "clock_topology_ref": None,
            "timebase_id": "tb_fixture",
            "timebase_version": "pts-v1",
            "independence_group_id": "independence_fixture",
            "measured_timing_evidence_ref": "offline/independent_pts.json",
        },
        "additional_sources": [],
        "status": "draft",
        "block_reason": None,
        "question": {"zh": "发生了什么状态变化？", "en": "What state change occurred?"},
        "answerability": "answerable",
        "abstain_reason": None,
        "expected_resolution": "answer",
        "anonymous_entities": [{
            "entity_id": "entity_actor",
            "source_video_id": "video_fixture",
            "label": {"zh": "匿名主体", "en": "Anonymous actor"},
            "real_world_identity": None,
        }],
        "key_intervals": [{
            "interval_id": "interval_gold",
            "source_video_id": "video_fixture",
            "start_s": 0.0,
            "end_s": 0.1,
            "annotation_uncertainty_s": 0.02,
            "timebase_id": "tb_fixture",
            "timebase_version": "pts-v1",
            "label": {"zh": "目标区间", "en": "Target interval"},
            "required": True,
        }],
        "state_transitions": [
            {
                "transition_id": "transition_1",
                "entity_id": "entity_actor",
                "from_state": "before",
                "to_state": "process",
                "start_s": 0.0,
                "end_s": 0.03,
                "representative_t": 0.02,
                "annotation_uncertainty_s": 0.01,
                "visibility": "observed",
                "evidence_ids": ["gold_evidence_1"],
            },
            {
                "transition_id": "transition_2",
                "entity_id": "entity_actor",
                "from_state": "process",
                "to_state": "after",
                "start_s": 0.03,
                "end_s": 0.06,
                "representative_t": 0.04,
                "annotation_uncertainty_s": 0.01,
                "visibility": "observed",
                "evidence_ids": ["gold_evidence_2"],
            },
        ],
        "expected_answer": {
            "slots": [{
                "slot_id": "slot_state",
                "kind": "state",
                "value": "after",
                "entity_ids": ["entity_actor"],
                "window": window,
                "required": True,
            }],
            "unknown_slot_ids": [],
        },
        "acceptable_answers": [{
            "answer_id": "answer_gold",
            "text": {"zh": "状态已改变", "en": "The state changed"},
            "required_claims": [{
                "expectation_id": "expect_state",
                "claim_type": "temporal_localization",
                "statement": {"zh": "状态已改变", "en": "The state changed"},
                "slots": [{
                    "slot_id": "slot_state",
                    "kind": "state",
                    "value": "after",
                    "entity_ids": ["entity_actor"],
                    "window": window,
                    "required": True,
                }],
                "required": True,
            }],
            "forbidden_claims": [],
            "allow_abstention": False,
        }],
        "unacceptable_answers": [{
            "answer_id": "answer_wrong",
            "text": {"zh": "状态未改变", "en": "The state did not change"},
            "violation_codes": ["wrong_answer"],
        }],
        "required_evidence": [{
            "evidence_id": "gold_evidence_1",
            "kind": "observation",
            "source_video_id": "video_fixture",
            "window": window,
            "roi": _roi(),
            "modality": "visual",
            "measurement_requirement": "not_applicable",
            "control_policy_ref": None,
            "support_policy": "required",
            "content_support_required": True,
        }],
        "required_subgoals": [{
            "subgoal_id": "q_state",
            "requirement": "required",
            "closure_condition": {"zh": "状态与证据均核对", "en": "State and evidence verified"},
            "evidence_policy_ref": "generic-evidence-v1",
        }],
        "delivery_requirements": [],
        "alternative_explanations": [],
        "evidence_policy_ref": "generic-evidence-v1",
        "time_tolerance": {
            "value_s": 0.03,
            "rationale": {"zh": "逐案标注容差", "en": "Case-specific annotation tolerance"},
            "annotation_uncertainty_s": 0.02,
        },
        "independence": {
            "independent": True,
            "gold_origin": "human_raw_media",
            "system_output_seen": False,
            "platform_task_id": None,
            "platform_report_id": None,
            "witness_ids": [],
            "forbidden_inputs": [],
            "provenance_review_ref": "independence-review-v1",
        },
        "annotations": [
            {
                "annotation_id": "annotation_a",
                "annotator_id": "annotator_a",
                "role": "annotator",
                "annotation_ref": "offline/annotation_a.json",
                "submitted_at": "2026-11-16T04:00:00Z",
                "independence_declaration_ref": "declaration-a",
            },
            {
                "annotation_id": "annotation_b",
                "annotator_id": "annotator_b",
                "role": "annotator",
                "annotation_ref": "offline/annotation_b.json",
                "submitted_at": "2026-11-16T04:00:00Z",
                "independence_declaration_ref": "declaration-b",
            },
        ],
        "review": {
            "reviewer_id": "reviewer_independent",
            "status": "complete",
            "review_ref": "review-independent-v1",
            "reviewed_at": "2026-11-16T04:00:00Z",
            "independence_declaration_ref": "reviewer-declaration-v1",
        },
        "adjudication": {
            "status": "complete",
            "decision_ref": "adjudication-v1",
            "adjudicator_id": "adjudicator_c",
            "completed_at": "2026-11-16T04:00:00Z",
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
            "dense_full_clip",
            "no_memory",
            "no_index",
            "no_verifier",
        ],
        "mutation": None,
        "content_hash": "case-fixture-v1",
        "created_at": "2026-11-16T04:00:00Z",
    }


def test_complete_v2_evaluation_case_is_valid() -> None:
    _assert_valid(_validator("evaluation-case.schema.json"), _evaluation_case())


def test_v2_case_rejects_v1_dataset_and_v1_schema_with_v2_content() -> None:
    validator = _validator("evaluation-case.schema.json")
    wrong_dataset = _evaluation_case()
    wrong_dataset["dataset_version"] = "1.0.0"
    _assert_invalid(validator, wrong_dataset)
    wrong_schema = _evaluation_case()
    wrong_schema["schema_version"] = "1.0.0"
    _assert_invalid(validator, wrong_schema)


def test_gold_boundary_cannot_be_empty_and_right_censor_is_explicit() -> None:
    validator = _validator("evaluation-case.schema.json")
    case = _evaluation_case()
    case["segmentation_gold"][0]["end_uncertainty"] = {
        "lower_s": None,
        "upper_s": None,
        "lower_frame_ref": None,
        "upper_frame_ref": None,
    }
    _assert_invalid(validator, case)

    censored = _evaluation_case()
    segment = censored["segmentation_gold"][0]
    segment["activity_status"] = "ongoing"
    segment["end_visibility"] = "outside_clip"
    segment["end_uncertainty"] = {
        "lower_s": 0.02,
        "upper_s": None,
        "lower_frame_ref": "frame_2",
        "upper_frame_ref": None,
    }
    _assert_valid(validator, censored)


def test_source_locator_definitions_stay_identical_across_contracts() -> None:
    source = _schema("source-frame-locator.schema.json")["$defs"]["SourceFrameLocator"]
    for filename in ["coverage-observation.schema.json", "evidence-graph.schema.json"]:
        assert _schema(filename)["$defs"]["SourceFrameLocator"] == source
        validator = Draft202012Validator({
            "$defs": _schema(filename)["$defs"],
            "$ref": "#/$defs/ObservedInstant",
        })
        frame = _frame(0, clock_source="verified_cfr")
        frame["estimated"] = False
        frame["calibration_ref"] = None
        instant = {"t": 0.0, "frame_no": 0, "observation_id": "obs_cfr", "source_frame": frame}
        _assert_invalid(validator, instant)


def test_interrupted_requires_process_and_other_requires_reason() -> None:
    validator = _validator("temporal-segmentation.schema.json")
    interrupted = _result()
    segment = interrupted["segments"][0]
    segment["activity_status"] = "interrupted"
    segment["direct_evidence"] = [_phase("obs_after", "after_state", 2)]
    _assert_invalid(validator, interrupted)

    other = _result()
    other["segments"][0]["resolution_status"] = "other"
    other["segments"][0]["reason"] = None
    _assert_invalid(validator, other)


def test_high_evidence_conditions_cannot_be_downgraded_to_low() -> None:
    result = _result()
    confidence = _confidence("high")
    confidence["level"] = "low"
    result["segments"][0]["confidence"] = confidence
    _assert_invalid(_validator("temporal-segmentation.schema.json"), result)


def test_localized_boundary_rejects_empty_uncertainty() -> None:
    result = _result()
    result["boundary_reviews"][0]["uncertainty"] = {
        "lower_s": None,
        "upper_s": None,
        "lower_frame": None,
        "upper_frame": None,
        "review_id": None,
        "unknown_reason": _reason("unverified_timing", evidence=False),
    }
    _assert_invalid(_validator("temporal-segmentation.schema.json"), result)


def _verification_layer(verdict: str | None = None) -> dict:
    return {
        "execution_status": "performed" if verdict else "not_performed",
        "verdict": verdict,
        "method": "offline-review",
        "version": "review-v1",
        "evidence_ids": ["obs_process"] if verdict else [],
        "reads": [{
            "evidence_ref": {"kind": "observation", "id": "obs_process"},
            "artifact_ref": None,
            "read_status": "read",
        }] if verdict else [],
        "limitations": [],
        "reviewer": {
            "kind": "human",
            "reviewer_id": "reviewer_fixture",
            "version": "review-v1",
            "context_hash": "context-fixture",
        },
        "checked_at": "2026-11-16T04:00:00Z" if verdict else None,
        "independence": {
            "status": "independent",
            "basis": "human_review",
            "context_hash": "context-fixture",
        },
    }


def _verification_record() -> dict:
    return {
        "verification_id": "ver_fixture",
        "claim_id": "clm_fixture",
        "revision": 1,
        "as_of": "2026-11-16T04:00:00Z",
        "formal": _verification_layer(),
        "content": _verification_layer(),
        "reasoning": _verification_layer(),
        "independent": _verification_layer(),
        "aspects": [{
            "aspect": "process",
            "required_evidence_ids": ["obs_process"],
            "formal": _verification_layer("supported"),
            "content": _verification_layer("supported"),
            "reasoning": _verification_layer("supported"),
            "reopen_question_ids": [],
        }],
    }


def test_verification_record_has_action_aspects_and_reopen_targets() -> None:
    schema = _schema("evidence-graph.schema.json")
    validator = Draft202012Validator({"$defs": schema["$defs"], "$ref": "#/$defs/VerificationRecord"})
    record = _verification_record()
    _assert_valid(validator, record)
    record["aspects"][0]["content"] = _verification_layer("unsupported")
    _assert_invalid(validator, record)
    record["aspects"][0]["reopen_question_ids"] = ["q_process"]
    _assert_valid(validator, record)


def _arm(arm_id: str, arm_class: str, modes: list[str], eligible: bool) -> dict:
    return {
        "arm_id": arm_id,
        "arm_class": arm_class,
        "protocol_modes": modes,
        "model_snapshot_id": "offline-model-v1",
        "budget_policy_ref": "043-eval-budget@1",
        "verification_policy": "full-content-review" if arm_id != "no_verifier" else "formal-and-reasoning-only",
        "execution_mode": "real",
        "input_mode": "agent_tools" if arm_id in {"unified", "no_memory", "no_index", "no_verifier"} else "fixed_frames",
        "eligible_for_controlled_uplift": eligible,
        "parameters_hash": f"{arm_id}-params-v1",
        "provider_manifest_ref": None,
    }


def _dataset_fixture() -> tuple[dict, list[dict]]:
    cases: list[dict] = []
    refs: list[dict] = []
    groups: list[dict] = []
    tags = [
        "appearance_not_process",
        "residual_trace_not_outcome",
        "presence_or_contact_not_action",
        "afterstate_not_ongoing",
        "action_not_success",
    ]
    for split in ("dev", "test"):
        for task_type in ("temporal_state", "object_relation", "repeat_attribution", "adversarial"):
            for index in range(10):
                case = _evaluation_case()
                case_id = f"case_{split}_{task_type}_{index}"
                group_id = f"group_{split}_{task_type}_{index}"
                sha = hashlib.sha256(case_id.encode("utf-8")).hexdigest()
                case["case_id"] = case_id
                case["split"] = split
                case["task_type"] = task_type
                case["task_family"] = task_type
                case["content_hash"] = sha
                case["source"]["source_video_id"] = f"video_{case_id}"
                case["source"]["source_group_id"] = group_id
                case["source"]["sha256"] = sha
                case["adversarial_tags"] = [tags[index]] if task_type == "adversarial" and index < 5 else []
                if task_type == "object_relation":
                    case["segmentation_gold"] = []
                if task_type == "temporal_state" and index < 4:
                    case["segmentation_gold"] = [
                        _segmentation_gold(),
                        _segmentation_gold(),
                        _segmentation_gold(),
                    ]
                cases.append(case)
                refs.append({
                    "case_id": case_id,
                    "path": f"cases/{case_id}.json",
                    "content_sha256": sha,
                    "source_group_id": group_id,
                    "split": split,
                })
                groups.append({
                    "source_group_id": group_id,
                    "split": split,
                    "content_hashes": [sha],
                    "scene_ids": ["scene_fixture"],
                    "case_ids": [case_id],
                })
    arms = [
        _arm("unified", "unified", ["fresh_independent", "longitudinal_memory"], False),
        _arm("single_frame", "simple_baseline", ["fresh_independent"], True),
        _arm("uniform_frames", "simple_baseline", ["fresh_independent"], True),
        _arm("fixed_window_pipeline", "simple_baseline", ["fresh_independent"], True),
        _arm("dense_full_clip", "simple_baseline", ["fresh_independent"], True),
        _arm("no_memory", "ablation", ["longitudinal_memory"], False),
        _arm("no_index", "ablation", ["fresh_independent"], True),
        _arm("no_verifier", "ablation", ["fresh_independent"], True),
    ]
    manifest = {
        "schema_version": "1.0.0",
        "dataset_id": "offline-v2-fixture",
        "dataset_version": "043-independent-gt@2",
        "annotation_protocol": "043-annotation-protocol@2",
        "comparison_protocol": "043-evaluation-protocol@2",
        "threshold_set": {
            "path": "specs/043-unified-investigation-session/eval/thresholds-v2.json",
            "content_sha256": "e56d562d0e6a3ba1eeee2ce17fcdb6d3bdea92221af1e338443ed91f0cfdbde2",
        },
        "previous_threshold_set": {
            "path": "specs/043-unified-investigation-session/eval/thresholds-v1.json",
            "content_sha256": "d88491397d5cc5f5e5081c2286e2c091388951bd9aec790dc58adf93365c3da3",
        },
        "case_refs": refs,
        "source_groups": groups,
        "taxonomy": {
            "taxonomy_ref": "generic-actions-v1",
            "version": "1.0.0",
            "label_universe": ["generic_action", "other"],
        },
        "quotas": {
            "total": 80,
            "dev": 40,
            "test": 40,
            "per_type_per_split": {
                "temporal_state": 10,
                "object_relation": 10,
                "repeat_attribution": 10,
                "adversarial": 10,
            },
            "multi_segment_temporal_state": {
                "total": 8,
                "dev": 4,
                "test": 4,
                "min_transitions": 2,
                "min_segments": 3,
            },
            "action_outcome_adversarial": {
                "total": 10,
                "dev": 5,
                "test": 5,
                "each_tag_per_split": 1,
                "tags": tags,
            },
        },
        "arms": arms,
        "budget_policy": {
            "policy_ref": "043-eval-budget@1",
            "strategy_sha256": "6cbf7736eb22665fbdd3371c8afa76fda6100283895bf3445b223b24f337fb94",
            "per_case_limits_ref": "offline/limits.json",
            "per_case_limits_sha256": SHA,
        },
        "metrics": {
            "version": "metrics-v2",
            "primary_match_iou": 0.5,
            "diagnostic_match_iou": [0.1, 0.3, 0.5, 0.7],
            "boundary_p95_algorithm": "numpy.percentile_linear",
            "selective_risk_coverage": [1.0, 0.8, 0.5],
            "cluster_key": "source_group_id",
            "recompute_matching_per_bootstrap_replicate": True,
        },
        "annotation_acceptance": {
            "base_double_annotation_unique_cases": 50,
            "additional_dev_multi_segment_cases": 4,
            "additional_dev_multi_segment_case_ids": [
                "case_dev_temporal_state_0",
                "case_dev_temporal_state_1",
                "case_dev_temporal_state_2",
                "case_dev_temporal_state_3",
            ],
            "double_annotation_unique_cases": 54,
            "double_annotation_coverage": 1.0,
            "adjudication_coverage": 1.0,
            "original_annotations_preserved": True,
            "instance_mapping_preserved": True,
        },
        "freeze": {
            "status": "draft",
            "manifest_sha256": None,
            "frozen_by": None,
            "frozen_at": None,
            "change_log_ref": None,
        },
    }
    return manifest, cases


def test_dataset_validator_accepts_real_80_case_composition() -> None:
    manifest, cases = _dataset_fixture()
    assert dataset_manifest_issues(manifest, cases) == []


def test_dataset_validator_rejects_duplicate_group_split_and_hash_leaks() -> None:
    manifest, cases = _dataset_fixture()
    duplicate = copy.deepcopy(manifest)
    duplicate["case_refs"][0]["case_id"] = duplicate["case_refs"][1]["case_id"]
    assert any("duplicate case_id" in issue for issue in dataset_manifest_issues(duplicate, cases))

    split_mismatch = copy.deepcopy(manifest)
    split_mismatch["source_groups"][0]["split"] = "test"
    assert any("split mismatch" in issue for issue in dataset_manifest_issues(split_mismatch, cases))

    hash_leak = copy.deepcopy(manifest)
    dev_group = next(group for group in hash_leak["source_groups"] if group["split"] == "dev")
    test_group = next(group for group in hash_leak["source_groups"] if group["split"] == "test")
    test_group["content_hashes"] = list(dev_group["content_hashes"])
    assert any("content hash overlap" in issue for issue in dataset_manifest_issues(hash_leak, cases))


def test_dataset_validator_checks_actual_quotas_and_double_annotation() -> None:
    manifest, cases = _dataset_fixture()
    multi = copy.deepcopy(manifest)
    multi_cases = copy.deepcopy(cases)
    for case in multi_cases:
        if case["case_id"] == "case_dev_temporal_state_0":
            case["segmentation_gold"] = [_segmentation_gold()]
    assert any("multi-segment" in issue for issue in dataset_manifest_issues(multi, multi_cases))

    missing_tag = copy.deepcopy(manifest)
    tag_cases = copy.deepcopy(cases)
    for case in tag_cases:
        if case["split"] == "test" and case["task_type"] == "adversarial":
            case["adversarial_tags"] = []
    tag_issues = dataset_manifest_issues(missing_tag, tag_cases)
    assert any("action/outcome adversarial" in issue or "missing required adversarial" in issue for issue in tag_issues)

    one_annotator = copy.deepcopy(manifest)
    annotation_cases = copy.deepcopy(cases)
    annotation_cases[0]["annotations"] = annotation_cases[0]["annotations"][:1]
    assert any("double annotation" in issue for issue in dataset_manifest_issues(one_annotator, annotation_cases))


def test_dataset_validator_rejects_fresh_no_memory_and_provider_max() -> None:
    manifest, cases = _dataset_fixture()
    manifest["arms"][5]["protocol_modes"] = ["fresh_independent"]
    assert any("longitudinal_memory only" in issue for issue in dataset_manifest_issues(manifest, cases))
    manifest, cases = _dataset_fixture()
    manifest["arms"].append(_arm("provider_real", "provider_comparison", ["fresh_independent"], True))
    assert any("provider_real must not enter controlled max" in issue for issue in dataset_manifest_issues(manifest, cases))


def test_unified_cannot_use_a_different_model_or_larger_budget() -> None:
    manifest, cases = _dataset_fixture()
    manifest["arms"][0]["model_snapshot_id"] = "stronger-agent-only-model"
    assert any("different model snapshots" in issue for issue in dataset_manifest_issues(manifest, cases))
    manifest, cases = _dataset_fixture()
    manifest["arms"][0]["budget_policy_ref"] = "agent-only-expanded-budget"
    assert any("different budget policies" in issue for issue in dataset_manifest_issues(manifest, cases))


def test_extra_dev_multi_segment_beyond_registered_four_is_allowed() -> None:
    manifest, cases = _dataset_fixture()
    extra = next(case for case in cases if case["case_id"] == "case_dev_temporal_state_4")
    extra["segmentation_gold"] = [_segmentation_gold(), _segmentation_gold(), _segmentation_gold()]
    assert dataset_manifest_issues(manifest, cases) == []


def _dense_fixture() -> dict:
    frames = [_frame(index) for index in range(3)]
    return {
        "schema_version": "1.0.0",
        "manifest_id": "dim_fixture",
        "attempt_id": "attempt_dense",
        "arm_id": "dense_full_clip",
        "model_snapshot_id": "offline-model-v1",
        "selection_policy_ref": "dense-fixed-v1",
        "scope": _window(),
        "provider_internal_sampling": "known",
        "dynamic_focus": False,
        "l0_coverage": {
            "full_duration": True,
            "scope": _window(),
            "cpu_s": 0.1,
            "free_signal_artifact_ref": _artifact("l0_candidates"),
            "semantic_use": "candidates_only",
        },
        "calls": [{
            "call_id": "call_dense_1",
            "invocation_index": 1,
            "batch_mode": "once",
            "payload_profile": "standard",
            "window": _window(),
            "decoded_frame_count": 3,
            "model_input_frame_count": 3,
            "semantic_success_frame_count": 3,
            "max_gap_s": 1 / 30,
            "payload_bytes": 1000,
            "resolution": {"width": 640, "height": 360},
            "source_frames": frames,
            "request_response_ref": _artifact("dense_request_response"),
            "semantic_status": "succeeded",
        }],
    }


def _dense_attestation() -> dict:
    return {
        "call_count": 1,
        "decoded_frame_count": 3,
        "model_input_frame_count": 3,
        "semantic_success_frame_count": 3,
        "validation_status": "passed",
        "l0_full_duration_coverage": True,
    }


def test_dense_manifest_validates_per_call_frames_counts_and_l0() -> None:
    manifest = _dense_fixture()
    Draft202012Validator.check_schema(_schema("evaluation-input-manifest.schema.json"))
    assert dense_manifest_issues(manifest, _dense_attestation()) == []


def test_dense_manifest_rejects_payload_count_and_attestation_gaming() -> None:
    too_many = _dense_fixture()
    too_many["calls"][0]["source_frames"] = [_frame(index) for index in range(46)]
    too_many["calls"][0]["model_input_frame_count"] = 46
    too_many["calls"][0]["decoded_frame_count"] = 46
    too_many["calls"][0]["semantic_success_frame_count"] = 46
    assert dense_manifest_issues(too_many)

    mismatch = _dense_fixture()
    mismatch["calls"][0]["model_input_frame_count"] = 2
    assert any("actual source_frames length" in issue for issue in dense_manifest_issues(mismatch))

    attestation_mismatch = _dense_fixture()
    attestation = _dense_attestation()
    attestation["model_input_frame_count"] = 450
    assert any("does not match manifest" in issue for issue in dense_manifest_issues(attestation_mismatch, attestation))
    attestation = _dense_attestation()
    attestation["manifest_sha256"] = SHA
    assert any("manifest_sha256 does not match" in issue for issue in dense_manifest_issues(attestation_mismatch, attestation))

    no_l0 = _dense_fixture()
    no_l0["l0_coverage"]["full_duration"] = False
    assert dense_manifest_issues(no_l0)


def test_dense_max_gap_is_recomputed_from_real_frame_times() -> None:
    wrong_gap = _dense_fixture()
    wrong_gap["calls"][0]["max_gap_s"] = 99.0
    assert any("does not match measured" in issue for issue in dense_manifest_issues(wrong_gap))

    unordered = _dense_fixture()
    unordered["calls"][0]["source_frames"] = list(reversed(unordered["calls"][0]["source_frames"]))
    assert any("presentation order" in issue for issue in dense_manifest_issues(unordered))

    wrong_window = _dense_fixture()
    wrong_window["calls"][0]["window"]["t_end"] = 0.2
    assert any("does not match measured" in issue for issue in dense_manifest_issues(wrong_window))


def test_contiguous_fixed_batches_with_real_gaps_are_valid() -> None:
    manifest = _dense_fixture()
    first = manifest["calls"][0]
    second = copy.deepcopy(first)
    second.update({
        "call_id": "call_dense_2",
        "invocation_index": 2,
        "batch_mode": "fixed_batch",
        "window": _window(0.1, 0.2),
        "source_frames": [_frame(index) for index in range(3, 6)],
        "request_response_ref": _artifact("dense_request_response_2"),
    })
    first["batch_mode"] = "fixed_batch"
    manifest["calls"].append(second)
    manifest["scope"] = _window(0.0, 0.2)
    manifest["l0_coverage"]["scope"] = _window(0.0, 0.2)
    assert dense_manifest_issues(manifest) == []


def test_dense_must_cover_both_scope_boundaries() -> None:
    cropped_start = _dense_fixture()
    call = cropped_start["calls"][0]
    call["window"] = _window(0.01, 0.1)
    call["source_frames"] = [_frame(1), _frame(2)]
    call["decoded_frame_count"] = 2
    call["model_input_frame_count"] = 2
    call["semantic_success_frame_count"] = 2
    assert any("scope.t_start" in issue for issue in dense_manifest_issues(cropped_start))

    cropped_end = _dense_fixture()
    call = cropped_end["calls"][0]
    call["window"] = _window(0.0, 0.04)
    call["source_frames"] = [_frame(0), _frame(1)]
    call["decoded_frame_count"] = 2
    call["model_input_frame_count"] = 2
    call["semantic_success_frame_count"] = 2
    call["max_gap_s"] = 0.04 - 1 / 30
    assert any("scope.t_end" in issue for issue in dense_manifest_issues(cropped_end))

    middle_only = _dense_fixture()
    call = middle_only["calls"][0]
    call["window"] = _window(0.01, 0.04)
    call["source_frames"] = [_frame(1)]
    call["decoded_frame_count"] = 1
    call["model_input_frame_count"] = 1
    call["semantic_success_frame_count"] = 1
    call["max_gap_s"] = 1 / 30 - 0.01
    issues = dense_manifest_issues(middle_only)
    assert any("scope.t_start" in issue for issue in issues)
    assert any("scope.t_end" in issue for issue in issues)

