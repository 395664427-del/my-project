"""043 T079/T080 evidence policies and deterministic conflicts."""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from panoptes.evidence.conflicts import (
    ConflictLedger,
    compare_measurement_and_model,
    resolve_conflict,
)
from panoptes.evidence.policies import all_policies, policy_for


def test_every_claim_type_has_a_versioned_policy() -> None:
    expected = {
        "scene_attribute", "temporal_localization", "unique_entity_count",
        "action_count_attribution", "holding_handover", "mechanism",
        "cross_source_association", "negative", "high_risk_event", "other",
    }
    assert set(all_policies()) == expected
    for claim_type, policy in all_policies().items():
        assert policy.claim_type == claim_type
        assert policy.policy_ref.endswith("@1")
        if policy.measurement_requirement == "not_applicable":
            assert policy.measurement_not_applicable_reason.text.zh
            assert policy.measurement_not_applicable_reason.text.en


def test_not_applicable_requires_bilingual_reason() -> None:
    with pytest.raises(ValidationError, match="bilingual reason"):
        policy_for("scene_attribute", measurement_not_applicable_reason=None)


def test_high_risk_always_requires_full_triplet() -> None:
    with pytest.raises(ValidationError, match="full evidence triplet"):
        policy_for("high_risk_event", triplet_required=False)
    with pytest.raises(ValidationError, match="full evidence triplet"):
        policy_for("high_risk_event", measurement_requirement="optional")


def test_measurement_and_quote_conflict_preserves_both_sources() -> None:
    assessment = compare_measurement_and_model(
        measurement={"contact": True, "validity": "valid", "evidence_ids": ["mea_1"]},
        model_claim={"contact": False, "observation_ids": ["obs_1"]},
    )
    assert assessment is not None
    assert assessment.conflict.left_evidence_ids == ["mea_1"]
    assert assessment.conflict.right_evidence_ids == ["obs_1"]
    assert assessment.conflict.resolution_policy == "measurement_first"
    assert "双方证据均保留" in assessment.conflict.reason.zh
    assert "Preserve both sources" in assessment.conflict.reason.en


def test_invalid_measurement_cannot_win_by_default() -> None:
    assessment = compare_measurement_and_model(
        measurement={"contact": True, "validity": "invalid", "evidence_ids": ["mea_1"]},
        model_claim={"contact": False, "observation_ids": ["obs_1"]},
    )
    assert assessment.conflict.resolution_policy == "manual_review"
    with pytest.raises(ValueError, match="invalid measurement"):
        resolve_conflict(assessment, policy="measurement_first", reviewer_id="reviewer_a", revision=2)


def test_valid_measurement_takes_priority_but_conflict_is_not_auto_confirmed() -> None:
    assessment = compare_measurement_and_model(
        measurement={"contact": True, "validity": "valid", "evidence_ids": ["mea_1"]},
        model_claim={"contact": False, "observation_ids": ["obs_1"]},
    )
    resolved = resolve_conflict(assessment, policy="measurement_first", reviewer_id="reviewer_a", revision=2)
    assert resolved.resolution.winning_side == "measurement"
    assert resolved.resolution.body_eligible is True
    assert resolved.resolution.claim_state == "suspected"


def test_preserve_and_manual_review_never_let_model_text_win() -> None:
    assessment = compare_measurement_and_model(
        measurement={"contact": True, "validity": "valid", "evidence_ids": ["mea_1"]},
        model_claim={"contact": False, "observation_ids": ["obs_1"]},
    )
    for policy in ("preserve_conflict", "manual_review"):
        resolved = resolve_conflict(assessment, policy=policy, reviewer_id="reviewer_a", revision=2)
        assert resolved.resolution.winning_side == "none"
        assert resolved.resolution.body_eligible is False
        assert resolved.resolution.claim_state == "unreviewed"


def test_conflict_ledger_is_append_only() -> None:
    assessment = compare_measurement_and_model(
        measurement={"contact": True, "validity": "valid", "evidence_ids": ["mea_1"]},
        model_claim={"contact": False, "observation_ids": ["obs_1"]},
    )
    ledger = ConflictLedger()
    ledger.append(assessment)
    assert ledger.body_eligible is False
    ledger.resolve(0, policy="measurement_first", reviewer_id="reviewer_a", revision=2)
    assert len(ledger.items) == 2
    assert ledger.body_eligible is True
    with pytest.raises(ValueError, match="duplicate conflict"):
        ledger.append(assessment)
