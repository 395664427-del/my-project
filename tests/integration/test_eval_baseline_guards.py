"""Protocol-level integration assertions for 043 T037, using only synthetic fixtures."""

from __future__ import annotations

from copy import deepcopy

import pytest

from panoptes.eval.investigation.baselines import (
    FRESH_BASELINE_IDS,
    MEMORY_STORES,
    audit_baseline_arm,
    eligible_arm_ids,
    provider_comparison_group,
    strongest_controlled_baseline,
)
from panoptes.eval.investigation.independence import audit_execution_protocol
from panoptes.eval.investigation.review import gate_strict_success
from panoptes.eval.investigation.schema import EvaluationOutcome
from panoptes.eval.investigation.score import ScoreInput
from unit.test_eval_baselines import _dense, _execution
from unit.test_eval_session_schema import (
    ATTEMPT_MANIFEST_SHA256,
    MEDIA_SHA256,
    make_history_payload,
    make_history_ref,
    make_outcome_payload,
)


@pytest.mark.parametrize("arm_id", FRESH_BASELINE_IDS)
def test_every_fresh_valid_arm_has_no_case_history_and_a_controlled_budget(arm_id: str) -> None:
    execution = _dense() if arm_id == "dense_full_clip" else _execution(arm_id)
    paired = {
        "model_snapshot_id": "offline-model@1",
        "budget_policy_ref": "043-eval-budget@1",
        "budget_limits_hash": "b" * 64,
    }
    audit = audit_baseline_arm(arm_id, execution, paired_context=paired)
    assert audit.valid, audit.issues
    assert audit.comparison_group == "controlled"
    assert execution["history_reads"] == []
    assert execution.get("history_manifest") is None
    assert "no_memory" not in eligible_arm_ids("fresh_independent")


def test_dense_actual_input_attestation_integrates_with_existing_outcome_schema() -> None:
    execution = _dense(retries=True)
    payload = make_outcome_payload()
    payload["arm"].update({"arm_id": "dense_full_clip", "arm_class": "simple_baseline"})
    payload["dense_input_attestation"] = execution["dense_input_attestation"]
    payload["execution_protocol"].update({
        "current_attempt_manifest_ref": "offline/attempts/attempt_fresh_1.json",
        "current_attempt_manifest_sha256": ATTEMPT_MANIFEST_SHA256,
        "accessed_artifact_classes": ["raw_media", "current_attempt_observation"],
    })
    outcome = EvaluationOutcome.model_validate(payload)
    assert outcome.dense_input_attestation is not None
    assert outcome.dense_input_attestation.model_input_frame_count == 46
    assert outcome.dense_input_attestation.decoded_frame_count == 50
    assert outcome.dense_input_attestation.semantic_success_frame_count == 46
    # Retry accounting remains linked but is not conflated with first-pass inputs.
    assert execution["retry_records"][0]["model_input_frame_count"] == 45
    assert "retry_records" not in execution["dense_manifest"]


def _memory_arm_audit():
    protocol = deepcopy(make_outcome_payload()["execution_protocol"])
    protocol.update({
        "mode": "longitudinal_memory",
        "protocol_version": "043-execution-protocol@2",
        "preexisting_case_artifact_policy": "allow_declared_history_only",
        "history_manifest": make_history_ref(),
        "accessed_artifact_classes": ["raw_media", "preexisting_observation"],
    })
    arm = deepcopy(make_outcome_payload()["arm"])
    arm["history_policy"] = {
        "protocol_mode": "longitudinal_memory",
        "real_history": True,
        "history_ref": make_history_ref()["manifest_ref"],
        "history_manifest_sha256": make_history_ref()["sha256"],
    }
    history = make_history_payload()
    return audit_execution_protocol(
        protocol,
        arm=arm,
        history_manifest=history,
        expected_source_hashes={"video_fixture_1": MEDIA_SHA256},
        expected_fingerprints={"video_fixture_1": history["entries"][0]["fingerprint"]},
        accessed_history_ids=["he_observation_1"],
    )


def test_longitudinal_memory_and_no_memory_are_separate_real_switch_pair() -> None:
    memory = _memory_arm_audit()
    assert memory.protocol_valid is True
    assert memory.independent_run is False

    no_memory = _execution("no_memory")
    no_memory.update({
        "protocol_mode": "longitudinal_memory",
        "memory_state": {store: [] for store in MEMORY_STORES},
        "memory_arm_history": make_history_payload(),
    })
    audit = audit_baseline_arm("no_memory", no_memory)
    assert audit.valid, audit.issues
    assert audit.comparison_group == "longitudinal_memory"

    # Two history-free arms are not a valid memory-ablation experiment.
    no_memory["memory_arm_history"] = None
    assert audit_baseline_arm("no_memory", no_memory).valid is False
    fresh = deepcopy(no_memory)
    fresh["protocol_mode"] = "fresh_independent"
    assert audit_baseline_arm("no_memory", fresh).valid is False


def test_no_index_disables_both_catalogs_and_no_verifier_keeps_reasoning_gate() -> None:
    no_index = _execution("no_index")
    assert audit_baseline_arm("no_index", no_index).valid is True
    for field in ("preexisting_catalog_reads", "current_catalog_reads"):
        changed = deepcopy(no_index)
        changed[field] = 1
        assert audit_baseline_arm("no_index", changed).valid is False

    score = ScoreInput(
        case_answerability="answerable",
        expected_resolution="answer",
        run_status="completed",
        answer_correctness="correct",
        final_decision="answered",
        semantic_correct=True,
        evidence_accessible=True,
        evidence_supports_claim=True,
        trace_valid=True,
        reasoning_valid=True,
        required_subgoals_closed=True,
        delivery_complete=True,
        scope_overclaim=False,
        independent_run=True,
        heldout_test=True,
        certification_population="test_general_30",
    )
    # Content/independent review are the only disabled layers in this ablation.
    ablated = gate_strict_success(score, [], content_required=False, independent_required=False)
    assert ablated.strict_success is True
    reasoning_disabled = gate_strict_success(
        score.model_copy(update={"reasoning_valid": False}), [], content_required=False, independent_required=False
    )
    assert reasoning_disabled.strict_success is False


def test_real_provider_is_a_separate_group_and_never_enters_controlled_max() -> None:
    provider = provider_comparison_group()
    assert provider["arm_ids"] == ["provider_real"]
    assert provider["eligible_for_controlled_max"] is False
    assert "provider_real" not in eligible_arm_ids("fresh_independent", include_unified=True)
    scores = {arm_id: 0.2 for arm_id in FRESH_BASELINE_IDS}
    scores["provider_real"] = 1.0
    assert strongest_controlled_baseline(scores)[0] != "provider_real"
