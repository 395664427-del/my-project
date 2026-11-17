"""T036 baseline registration, dense accounting and guard unit tests (offline only)."""

from __future__ import annotations

from copy import deepcopy

import pytest

from panoptes.eval.investigation.baselines import (
    BASELINE_IDS,
    FRESH_BASELINE_IDS,
    MEMORY_STORES,
    BaselineConfigurationError,
    BaselineGuard,
    ToolBudgetGuard,
    audit_baseline_arm,
    audit_dense_input_manifest,
    baseline_config,
    build_dense_attempt,
    build_dense_attestation,
    dense_max_gap,
    eligible_arm_ids,
    freeze_baseline_plan,
    freeze_dense_plan,
    provider_comparison_group,
    strongest_controlled_baseline,
)
from unit.test_eval_session_schema import make_history_payload


def _artifact(name: str = "artifact") -> dict:
    return {"artifact_id": name, "kind": "offline_fixture", "sha256": "03" * 32}


def _frame(index: int, *, step_ms: int = 500) -> dict:
    pts = 1000 + index * step_ms
    return {
        "source_id": "video_offline",
        "stream_index": 0,
        "timebase_id": "offline-timebase",
        "timebase_version": "decoded-v1",
        "presentation_index": index,
        "decode_index": index,
        "pts_ticks": pts,
        "codec_time_base": {"numerator": 1, "denominator": 1000},
        "source_start_pts_ticks": 1000,
        "pts_time_s": pts / 1000,
        "normalized_t_s": index * step_ms / 1000,
        "frame_artifact_ref": _artifact(f"frame_{index}"),
        "decode_status": "decoded",
        "seek_measurement_id": None,
        "clock_source": "decoded_pts",
        "calibration_ref": None,
        "estimated": False,
        "estimation_reason": None,
        "boundary_eligible": True,
    }


def _scope(end_s: float = 2.0) -> dict:
    return {
        "t_start": 0.0,
        "t_end": end_s,
        "timebase_id": "offline-timebase",
        "timebase_version": "decoded-v1",
    }


def _l0(end_s: float = 2.0) -> dict:
    return {
        "full_duration": True,
        "scope": _scope(end_s),
        "cpu_s": 0.125,
        "free_signal_artifact_ref": _artifact("l0_signals"),
        "semantic_use": "candidates_only",
    }


def _execution(arm_id: str, *, frames: int = 1) -> dict:
    result = {
        "protocol_mode": "fresh_independent",
        "model_snapshot_id": "offline-model@1",
        "budget_policy_ref": "043-eval-budget@1",
        "budget_limits_hash": "b" * 64,
        "accessed_artifact_classes": ["raw_media"],
        "history_reads": [],
        "l0_coverage": _l0(),
        "events": [
            {"sequence": 0, "type": "l0_completed", "zero_model": True},
            {"sequence": 1, "type": "model_call", "call_id": "call_model"},
        ],
        "tool_calls": [],
        "budget": {
            "limits": {"model_calls": 4, "input_tokens": 100},
            "usage": {"model_calls": 1, "input_tokens": 10},
        },
    }
    if arm_id == "single_frame":
        result["evidence_frames"] = ["frame_0"]
    elif arm_id == "uniform_frames":
        result.update({
            "frozen_plan": freeze_baseline_plan(
                arm_id, frame_keys=[f"frame_{index}" for index in range(frames)]
            ),
            "frame_keys": [f"frame_{index}" for index in range(frames)],
        })
    elif arm_id == "fixed_window_pipeline":
        result.update({
            "frozen_plan": freeze_baseline_plan(arm_id, path=["fixed_window", "model_generate"]),
            "tool_calls": [{"tool_id": "fixed_window"}, {"tool_id": "model_generate"}],
        })
    elif arm_id == "no_index":
        result.update({
            "current_attempt_artifact_policy": "allow_except_index_and_catalog",
            "index_reads": 0,
            "catalog_reads": 0,
            "preexisting_catalog_reads": 0,
            "current_catalog_reads": 0,
        })
    elif arm_id == "no_verifier":
        result["verification_gates"] = {
            "content": False,
            "schema": True,
            "citation": True,
            "permission": True,
            "formal": True,
            "reasoning": True,
        }
    return result


def _dense(frames_count: int = 46, *, batch_mode: str = "fixed_batch", profile: str = "standard", retries: bool = False) -> dict:
    frames = [_frame(index) for index in range(frames_count)]
    end_s = frames_count * 0.5
    scope = _scope(end_s)
    plan = freeze_dense_plan(
        attempt_id="attempt_dense",
        model_snapshot_id="offline-model@1",
        scope=scope,
        source_frames=frames,
        density_fps=2.0,
        batch_mode=batch_mode,
        payload_profile=profile,
    )
    results = []
    for template in plan["call_templates"]:
        count = len(template["source_frames"])
        result = {
            "decoded_frame_count": count + 2,
            "semantic_success_frame_count": count,
            "payload_bytes": 4096,
            "resolution": {"width": 640, "height": 360},
            "request_response_ref": _artifact(f"response_{template['invocation_index']}"),
        }
        if retries and template["invocation_index"] == 1:
            result["retry_records"] = [{
                "retry_index": 1,
                "decoded_frame_count": count,
                "model_input_frame_count": count,
                "semantic_success_frame_count": 0,
                "source_frames": template["source_frames"],
                "request_response_ref": _artifact("retry_response_1"),
            }]
        results.append(result)
    materialized = build_dense_attempt(plan, l0_coverage=_l0(end_s), call_results=results)
    manifest = materialized["manifest"]
    attestation = build_dense_attestation(
        manifest, manifest_ref="offline/dense/attempt_dense.json", retry_records=materialized["retry_records"]
    )
    execution = _execution("dense_full_clip")
    execution.update({
        "l0_coverage": _l0(end_s),
        "frozen_plan": plan,
        "dense_manifest": manifest,
        "retry_records": materialized["retry_records"],
        "dense_input_attestation": attestation.model_dump(mode="json"),
    })
    execution["events"] = [
        {"sequence": 0, "type": "l0_completed", "zero_model": True},
        *[
            {"sequence": index, "type": "model_call", "call_id": f"call_dense_{index}"}
            for index in range(1, len(manifest["calls"]) + 1)
        ],
    ]
    execution["budget"]["usage"]["model_calls"] = len(manifest["calls"]) + len(materialized["retry_records"])
    execution["budget"]["usage"]["model_input_frames"] = (
        sum(call["model_input_frame_count"] for call in manifest["calls"])
        + sum(retry["model_input_frame_count"] for retry in materialized["retry_records"])
    )
    execution["budget"]["limits"]["model_input_frames"] = 200
    return execution


def test_exactly_seven_registered_arms_and_protocol_eligibility() -> None:
    assert len(BASELINE_IDS) == 7
    assert set(FRESH_BASELINE_IDS) == set(eligible_arm_ids("fresh_independent"))
    assert "no_memory" not in eligible_arm_ids("fresh_independent")
    assert "no_memory" in eligible_arm_ids("longitudinal_memory")
    assert eligible_arm_ids("longitudinal_memory", include_unified=True) == ("unified", "no_memory")
    assert eligible_arm_ids("fresh_independent", comparison_group="provider") == ()
    assert eligible_arm_ids("non_independent_regression", comparison_group="provider") == ("provider_real",)
    assert baseline_config("no_memory")["eligible_for_controlled_uplift"] is False
    assert provider_comparison_group()["eligible_for_controlled_max"] is False


def test_controlled_max_cannot_use_no_memory_or_real_provider() -> None:
    scores = {arm_id: 0.1 for arm_id in FRESH_BASELINE_IDS}
    scores.update({"dense_full_clip": 0.8, "no_memory": 1.0, "provider_real": 1.0})
    assert strongest_controlled_baseline(scores) == ("dense_full_clip", 0.8)
    del scores["uniform_frames"]
    with pytest.raises(ValueError, match="missing required arms"):
        strongest_controlled_baseline(scores)


def test_single_frame_requires_exactly_one_registered_evidence_frame() -> None:
    assert audit_baseline_arm("single_frame", _execution("single_frame")).valid is True
    for count in (0, 2):
        execution = _execution("single_frame")
        execution["evidence_frames"] = [f"frame_{index}" for index in range(count)]
        audit = audit_baseline_arm("single_frame", execution)
        assert audit.valid is False
        assert "single_frame_requires_exactly_one_evidence_frame" in audit.issues


def test_uniform_rejects_dynamic_focus_hidden_index_and_changed_frames() -> None:
    assert audit_baseline_arm("uniform_frames", _execution("uniform_frames", frames=4)).valid is True
    execution = _execution("uniform_frames", frames=4)
    execution["tool_calls"] = [{"tool_id": "zoom", "dynamic_focus": True}]
    assert "dynamic_focus_forbidden" in audit_baseline_arm("uniform_frames", execution).issues
    execution = _execution("uniform_frames", frames=4)
    execution["accessed_artifact_classes"].append("current_attempt_index")
    assert audit_baseline_arm("uniform_frames", execution).valid is False
    execution = _execution("uniform_frames", frames=4)
    execution["frame_keys"][2] = "evidence_driven_frame"
    assert "uniform_actual_frames_differ_from_frozen_plan" in audit_baseline_arm("uniform_frames", execution).issues


def test_fixed_pipeline_cannot_change_path_after_new_evidence() -> None:
    assert audit_baseline_arm("fixed_window_pipeline", _execution("fixed_window_pipeline")).valid is True
    execution = _execution("fixed_window_pipeline")
    execution["tool_calls"].append({"tool_id": "zoom", "why": "new evidence"})
    assert "fixed_path_changed_from_frozen_plan" in audit_baseline_arm("fixed_window_pipeline", execution).issues
    execution = _execution("fixed_window_pipeline")
    execution["frozen_plan"]["path"].append("zoom")
    execution["tool_calls"].append({"tool_id": "zoom"})
    assert "frozen_plan_hash_missing_or_mismatch" in audit_baseline_arm("fixed_window_pipeline", execution).issues


def test_dense_fixed_batch_recomputes_pts_gaps_counts_and_retry_sidecar() -> None:
    execution = _dense(retries=True)
    audit = audit_baseline_arm("dense_full_clip", execution)
    assert audit.valid, audit.issues
    dense = audit.details["dense"]
    assert dense["totals"]["call_count"] == 2
    assert dense["totals"]["decoded_frame_count"] == 50
    assert dense["totals"]["model_input_frame_count"] == 46
    assert dense["totals"]["semantic_success_frame_count"] == 46
    assert dense["totals"]["retry_count"] == 1
    assert dense["totals"]["retry_model_input_frame_count"] == 45
    assert dense["max_gap_by_call"] == {"call_dense_1": 0.5, "call_dense_2": 0.5}
    assert dense["inter_batch_gap_by_call"] == {"call_dense_2": 0.5}
    assert len(execution["dense_manifest"]["calls"][0]["source_frames"]) == 45
    assert len(execution["dense_manifest"]["calls"][1]["source_frames"]) == 1


def test_dense_once_payload_limit_and_narrative_limit() -> None:
    frames = [_frame(index) for index in range(46)]
    with pytest.raises(BaselineConfigurationError, match="use_fixed_batch"):
        freeze_dense_plan(
            attempt_id="too_many", model_snapshot_id="m", scope=_scope(23), source_frames=frames,
            density_fps=2, batch_mode="once", payload_profile="standard",
        )
    narrative = _dense(batch_mode="once", profile="narrative")
    assert audit_baseline_arm("dense_full_clip", narrative).valid is True
    narrative["dense_manifest"]["calls"][0]["payload_profile"] = "standard"
    assert audit_baseline_arm("dense_full_clip", narrative).valid is False


def test_fixed_density_is_verified_against_time_grid_not_only_declared() -> None:
    frames = [_frame(index) for index in range(5)]  # 2 fps over a 3 s scope needs six frames.
    with pytest.raises(BaselineConfigurationError, match="fixed_density_requires_6_frames"):
        freeze_dense_plan(
            attempt_id="missing_frame", model_snapshot_id="m", scope=_scope(3), source_frames=frames,
            density_fps=2, batch_mode="fixed_batch", payload_profile="standard",
        )


def test_dense_rejects_wrong_gap_unmeasured_frames_and_plan_drift() -> None:
    execution = _dense()
    execution["dense_manifest"]["calls"][0]["max_gap_s"] = 0.0
    assert any("max_gap_s" in issue for issue in audit_baseline_arm("dense_full_clip", execution).issues)

    execution = _dense()
    frame = execution["dense_manifest"]["calls"][0]["source_frames"][0]
    frame.update({
        "pts_ticks": None,
        "source_start_pts_ticks": None,
        "pts_time_s": None,
        "clock_source": "synthesized_unverified",
        "estimated": True,
        "estimation_reason": {
            "code": "legacy_unverified",
            "text": {"zh": "未验证", "en": "Unverified"},
        },
        "boundary_eligible": False,
    })
    assert audit_baseline_arm("dense_full_clip", execution).valid is False

    execution = _dense()
    execution["dense_manifest"]["calls"][0]["source_frames"].reverse()
    assert audit_baseline_arm("dense_full_clip", execution).valid is False

    execution = _dense(retries=True)
    execution["retry_records"][0]["source_frames"] = execution["retry_records"][0]["source_frames"][:1]
    execution["retry_records"][0]["model_input_frame_count"] = 1
    execution["retry_records"][0]["decoded_frame_count"] = 1
    assert any("retry payload differs" in issue for issue in audit_baseline_arm("dense_full_clip", execution).issues)


def test_dense_requires_l0_before_models_measured_cpu_and_frozen_batch_windows() -> None:
    execution = _dense()
    execution["events"] = [
        {"sequence": 0, "type": "model_call", "call_id": "call_model"},
        {"sequence": 1, "type": "l0_completed", "zero_model": True},
    ]
    assert "semantic_model_call_precedes_l0" in audit_baseline_arm("dense_full_clip", execution).issues
    execution = _dense()
    execution["dense_manifest"]["l0_coverage"]["cpu_s"] = None
    assert audit_baseline_arm("dense_full_clip", execution).valid is False
    execution = _dense()
    execution["dense_manifest"]["calls"][1]["window"]["t_start"] += 0.1
    assert audit_baseline_arm("dense_full_clip", execution).valid is False
    execution = _dense()
    execution["events"].pop()
    assert "dense_model_events_differ_from_actual_input_manifest" in audit_baseline_arm("dense_full_clip", execution).issues
    execution = _dense()
    execution["budget"]["usage"]["model_calls"] = 1
    assert "dense_model_call_cost_count_mismatch" in audit_baseline_arm("dense_full_clip", execution).issues


def test_no_memory_is_longitudinal_only_and_requires_real_clear_plus_real_memory_arm() -> None:
    fresh = _execution("no_memory")
    assert "baseline_protocol_ineligible" in audit_baseline_arm("no_memory", fresh).issues

    execution = _execution("no_memory")
    execution.update({
        "protocol_mode": "longitudinal_memory",
        "memory_state": {store: [] for store in MEMORY_STORES},
        "memory_arm_history": make_history_payload(),
    })
    assert audit_baseline_arm("no_memory", execution).valid is True
    execution["memory_state"]["summaries"] = ["old answer"]
    assert "no_memory_store_not_cleared:summaries" in audit_baseline_arm("no_memory", execution).issues
    execution["memory_state"]["summaries"] = []
    execution["history_reads"] = ["he_observation_1"]
    assert "no_memory_cross_turn_history_read" in audit_baseline_arm("no_memory", execution).issues
    execution["history_reads"] = []
    execution["memory_arm_history"]["entries"] = []
    assert audit_baseline_arm("no_memory", execution).valid is False


@pytest.mark.parametrize("index_class", ["preexisting_index", "current_attempt_index", "evidence_unit"])
def test_no_index_blocks_preexisting_current_and_derived_index_reads(index_class: str) -> None:
    execution = _execution("no_index")
    execution["accessed_artifact_classes"].append(index_class)
    assert "no_index_preexisting_or_current_index_read" in audit_baseline_arm("no_index", execution).issues
    execution = _execution("no_index")
    execution["current_catalog_reads"] = 1
    assert audit_baseline_arm("no_index", execution).valid is False


def test_no_verifier_disables_only_content_and_keeps_formal_reasoning_gates() -> None:
    assert audit_baseline_arm("no_verifier", _execution("no_verifier")).valid is True
    execution = _execution("no_verifier")
    execution["verification_gates"]["reasoning"] = False
    assert "no_verifier_reasoning_gate_must_remain_enabled" in audit_baseline_arm("no_verifier", execution).issues
    execution = _execution("no_verifier")
    execution["tool_calls"] = [{"tool_id": "verify_content", "kind": "content_verification"}]
    assert "content_verifier_must_be_disabled" in audit_baseline_arm("no_verifier", execution).issues


def test_all_fresh_arms_reject_case_history_even_when_their_own_rules_pass() -> None:
    for arm_id in FRESH_BASELINE_IDS:
        execution = _dense() if arm_id == "dense_full_clip" else _execution(arm_id)
        execution["history_reads"] = ["undeclared-history"]
        audit = audit_baseline_arm(arm_id, execution)
        assert audit.valid is False, arm_id
        assert "fresh_case_history_forbidden" in audit.issues


def test_tool_and_budget_preflight_guards_reject_before_execution() -> None:
    guard = BaselineGuard("no_index")
    with pytest.raises(BaselineConfigurationError, match="index_or_catalog"):
        guard.check_tool_call({"tool_id": "read_catalog"})
    budget = ToolBudgetGuard({"model_calls": 1, "model_input_frames_per_call": 45})
    with pytest.raises(BaselineConfigurationError, match="model_calls_exceeded"):
        budget.check_call({}, used={"model_calls": 1}, projected={"model_calls": 1})
    with pytest.raises(BaselineConfigurationError, match="model_input_frames_per_call"):
        budget.check_call({"source_frames": [{}] * 46}, projected={})
    unknown = ToolBudgetGuard({"input_tokens": None})
    with pytest.raises(BaselineConfigurationError, match="input_tokens_unknown"):
        unknown.check_call({}, used={"input_tokens": 0}, projected={"input_tokens": 1})


def test_dense_max_gap_uses_first_adjacent_and_last_not_container_fps() -> None:
    frames = [_frame(0), _frame(1), _frame(3)]
    # Third frame has PTS 2.5s rather than frame_no/container-FPS 1.5s.
    assert dense_max_gap(_scope(3.0), frames) == pytest.approx(1.5)
