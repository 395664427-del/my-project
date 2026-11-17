"""T110 adversarial content-review fixtures for evaluation-driven repair.

Every case starts with accessible citations and actual scoped pixel/artifact
reads.  Mutations attack a specific formal/content/reasoning aspect; assertions
require body rejection and a bilingual reopen directive.  These fixtures are a
repair suite, not a scoreboard, independent GT, or real-model quality evidence.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pytest

from panoptes.agent.session.actions import EvidenceConfidence, PhaseEvidence
from panoptes.agent.session.segmentation import compute_policy_confidence
from panoptes.agent.session.verify import apply_verification
from unit.session.test_verification import (
    _case,
    _codes,
    _supportive_judge,
    _verify,
)

pytestmark = pytest.mark.unit

Overrides = dict[str, Any]
Mutator = Callable[[dict[str, Any]], Overrides]


def _segment(
    case: dict[str, Any],
    changes: dict[str, Any],
    *,
    repair_confidence: bool = True,
) -> Overrides:
    """Use a segment-only subject and remove unrelated boundary-gate failures."""

    raw_segment = case["segment"]
    segment = raw_segment.model_dump(mode="python") if hasattr(raw_segment, "model_dump") else dict(raw_segment)
    segment["start_uncertainty"] = None
    segment["end_uncertainty"] = None
    segment.update(changes)
    if repair_confidence:
        confidence = segment["confidence"]
        direct = tuple(PhaseEvidence.model_validate(item) for item in segment["direct_evidence"])
        limiting = tuple(
            item for item in confidence.get("limiting_factors") or () if item != "boundary_uncertain"
        )
        try:
            segment["confidence"] = compute_policy_confidence(
                resolution_status=segment["resolution_status"],
                activity_status=segment["activity_status"],
                end_visibility=segment["end_visibility"],
                direct_evidence=direct,
                content_verification_status=confidence["content_verification_status"],
                limiting_factors=limiting,
                boundary_uncertain=False,
                policy_ref=confidence["policy_ref"],
                producer_score=confidence.get("producer_score"),
                producer_score_semantics=confidence.get("producer_score_semantics"),
                calibration_ref=confidence.get("calibration_ref"),
            ).model_dump(mode="python")
        except ValueError:
            # Deliberately invalid lifecycle fixtures keep their stale producer
            # confidence; the verifier must reject the semantic facet as well.
            pass
    return {"segment": segment, "action": segment, "segmentation": None}


def _judge_aspect(aspect: str, layer: str, verdict: str, *, require_pixels: bool = False):
    def judge(context: dict[str, Any]):
        if require_pixels:
            assert any(
                isinstance(read.content, dict) and "pixels" in read.content
                for read in context["reads"]
            )
        response = _supportive_judge(context)
        assert aspect in response["aspects"]
        response["aspects"][aspect] = {
            "content": verdict if layer == "content" else "supported",
            "reasoning": verdict if layer == "reasoning" else "supported",
        }
        response["reason"] = {
            "zh": f"实际证据的 {aspect} 分面不支持该结论",
            "en": f"Actual evidence does not support the {aspect} aspect",
        }
        return response

    return judge


def _pixel_aspect(aspect: str) -> Mutator:
    def mutate(case: dict[str, Any]) -> Overrides:
        overrides: Overrides = {}
        if aspect == "outcome":
            overrides = _segment(case, {"outcome_observed": True, "outcome_status": "succeeded"})
        return {**overrides, "judge": _judge_aspect(aspect, "content", "unsupported", require_pixels=True)}

    return mutate


def _reasoning_aspect(aspect: str) -> Mutator:
    def mutate(case: dict[str, Any]) -> Overrides:
        overrides: Overrides = {}
        if aspect == "outcome":
            overrides = _segment(case, {"outcome_observed": True, "outcome_status": "succeeded"})
        return {**overrides, "judge": _judge_aspect(aspect, "reasoning", "unsupported")}

    return mutate


def _raw_visual(case: dict[str, Any], evidence_id: str = "obs_process_1") -> dict[str, Any]:
    return case["resolver"].records[("tenant", "user", evidence_id)]["content"]


def _raw_measurement(case: dict[str, Any]) -> dict[str, Any]:
    return case["resolver"].records[("tenant", "user", "mea_contact")]["content"]["measurement"]


def _wrong_actor(case: dict[str, Any]) -> Overrides:
    _raw_visual(case)["actor_entity_id"] = "ent_wrong_actor"
    return {}


def _wrong_track(case: dict[str, Any]) -> Overrides:
    _raw_visual(case)["actor_tracklet_id"] = "trk_wrong_actor"
    return {}


def _wrong_target(case: dict[str, Any]) -> Overrides:
    _raw_visual(case)["target_entity_ids"] = ["ent_wrong_target"]
    return {}


def _wrong_roi(case: dict[str, Any]) -> Overrides:
    _raw_visual(case)["roi"]["bbox"] = [400.0, 400.0, 500.0, 500.0]
    return {}


def _invalid_measurement(case: dict[str, Any]) -> Overrides:
    _raw_measurement(case).update({"validity": "invalid", "invalid_reason_code": "occluded"})
    return {}


def _empty_invalid_measurement(case: dict[str, Any]) -> Overrides:
    _raw_measurement(case).update({
        "validity": "invalid", "invalid_reason_code": "provider_missing", "values": []
    })
    return {}


def _wrong_measurement_pair(case: dict[str, Any]) -> Overrides:
    _raw_measurement(case)["targets"][1]["entity_id"] = "ent_wrong_target"
    return {}


def _wrong_measurement_value(case: dict[str, Any]) -> Overrides:
    _raw_measurement(case)["values"][0]["value"] = 99.0
    return {}


def _wrong_measurement_question(case: dict[str, Any]) -> Overrides:
    _raw_measurement(case)["question_id"] = "q_unrelated"
    return {}


def _missing_measurement_artifact(case: dict[str, Any]) -> Overrides:
    content = case["resolver"].records[("tenant", "user", "mea_contact")]["content"]
    del content["measurement"]
    return {}


def _after_state_ongoing(case: dict[str, Any]) -> Overrides:
    segment = case["segment"].model_dump(mode="python")
    return _segment(case, {
        "activity_status": "ongoing",
        "activity_observed": True,
        "end_visibility": "unknown",
        "direct_evidence": [segment["direct_evidence"][-1]],
    })


def _appearance_ongoing(case: dict[str, Any]) -> Overrides:
    segment = case["segment"].model_dump(mode="python")
    return _segment(case, {
        "activity_status": "ongoing",
        "activity_observed": True,
        "end_visibility": "unknown",
        "direct_evidence": [segment["direct_evidence"][0]],
    })


def _contact_as_process(case: dict[str, Any]) -> Overrides:
    _raw_visual(case)["pixels"]["contact_only"] = True
    return {"judge": _judge_aspect("process", "reasoning", "unsupported", require_pixels=True)}


def _completed_without_after(case: dict[str, Any]) -> Overrides:
    segment = case["segment"].model_dump(mode="python")
    return _segment(case, {"direct_evidence": segment["direct_evidence"][:-1]})


def _completed_occluded(case: dict[str, Any]) -> Overrides:
    return _segment(case, {"end_visibility": "occluded"})


def _completed_without_before(case: dict[str, Any]) -> Overrides:
    segment = case["segment"].model_dump(mode="python")
    return _segment(case, {"direct_evidence": segment["direct_evidence"][1:]})


def _attempt_success(observed: bool | None) -> Mutator:
    def mutate(case: dict[str, Any]) -> Overrides:
        return _segment(case, {"outcome_observed": observed, "outcome_status": "succeeded"})

    return mutate


def _reason(code: str, evidence_id: str = "obs_process_1") -> dict[str, Any]:
    return {
        "code": code,
        "text": {"zh": "夹具原因", "en": "Fixture reason"},
        "evidence_ids": [evidence_id],
    }


def _other_unknown(case: dict[str, Any]) -> Overrides:
    return _segment(case, {
        "category": {"id": "other", "label": {"zh": "其他", "en": "Other"}},
        "resolution_status": "other",
        "activity_status": "undeterminable",
        "activity_observed": None,
        "outcome_observed": None,
        "outcome_status": "undeterminable",
        "end_visibility": "unknown",
        "reason": _reason("other_taxonomy"),
    })


def _other_sampling_gap(case: dict[str, Any]) -> Overrides:
    return _segment(case, {
        "category": {"id": "other", "label": {"zh": "其他", "en": "Other"}},
        "resolution_status": "other",
        "activity_status": "undeterminable",
        "activity_observed": None,
        "outcome_observed": None,
        "outcome_status": "not_assessed",
        "end_visibility": "unknown",
        "reason": _reason("sampling_gap"),
    })


def _content_unknown_from_sampling(case: dict[str, Any]) -> Overrides:
    return _segment(case, {
        "resolution_status": "content_undeterminable",
        "activity_status": "undeterminable",
        "activity_observed": None,
        "outcome_observed": None,
        "outcome_status": "not_assessed",
        "end_visibility": "unknown",
        "reason": _reason("sampling_gap"),
    })


def _content_unknown_without_readable_evidence(case: dict[str, Any]) -> Overrides:
    return _segment(case, {
        "resolution_status": "content_undeterminable",
        "activity_status": "undeterminable",
        "activity_observed": None,
        "outcome_observed": None,
        "outcome_status": "not_assessed",
        "end_visibility": "unknown",
        "direct_evidence": [],
        "reason": _reason("ambiguous_visible_evidence"),
    })


def _unavailable_from_ambiguous_content(case: dict[str, Any]) -> Overrides:
    return _segment(case, {
        "resolution_status": "observation_unavailable",
        "activity_status": "undeterminable",
        "activity_observed": None,
        "outcome_observed": None,
        "outcome_status": "not_assessed",
        "end_visibility": "unknown",
        "direct_evidence": [],
        "reason": _reason("ambiguous_visible_evidence"),
    })


def _self_reported_confidence(case: dict[str, Any]) -> Overrides:
    segment = case["segment"].model_dump(mode="python")
    segment["confidence"].update({
        "level": "high",
        "producer_score": 0.999,
        "producer_score_semantics": "uncalibrated",
    })
    return {"segment": segment, "action": segment, "segmentation": None}


def _other_unknown_high_confidence(case: dict[str, Any]) -> Overrides:
    overrides = _other_unknown(case)
    overrides["segment"]["confidence"].update({
        "level": "not_applicable", "producer_score": 0.99, "producer_score_semantics": "uncalibrated"
    })
    return overrides


def _omitted_alternative(case: dict[str, Any]) -> Overrides:
    case["claim"]["alternative_hypothesis_ids"] = []
    return _segment(case, {
        "alternative_explanations": [{
            "hypothesis_id": "hyp_alternative",
            "status": "not_excluded",
            "evidence_ids": ["obs_after"],
        }]
    })


def _unresolved_conflict(case: dict[str, Any]) -> Overrides:
    case["claim"]["conflicts"] = [{
        "code": "measurement_quote_conflict",
        "left_evidence_ids": ["mea_contact"],
        "right_evidence_ids": ["obs_process_1"],
        "resolution_policy": "preserve_conflict",
        "reason": {"zh": "测量与原话冲突", "en": "Measurement and quote conflict"},
    }]
    return _segment(case, {})


@dataclass(frozen=True)
class AdversarialFixture:
    fixture_id: str
    mutate: Mutator
    expected_codes: tuple[str, ...]
    aspect: str
    layer: str
    verdict: str | None = "unsupported"
    evidence_support: bool | None = False
    execution_status: str = "performed"
    after_status: str = "unreviewed"


def _f(
    fixture_id: str,
    mutate: Mutator,
    codes: tuple[str, ...],
    aspect: str,
    layer: str,
    verdict: str | None = "unsupported",
    support: bool | None = False,
    execution: str = "performed",
    after: str = "unreviewed",
) -> AdversarialFixture:
    return AdversarialFixture(
        fixture_id, mutate, codes, aspect, layer, verdict, support, execution, after
    )


ADVERSARIAL_FIXTURES = (
    _f("pixel-occurrence-mismatch", _pixel_aspect("occurrence"), ("content_unsupported",), "occurrence", "content"),
    _f("pixel-process-mismatch", _pixel_aspect("process"), ("content_unsupported",), "process", "content"),
    _f("pixel-completion-mismatch", _pixel_aspect("completion"), ("content_unsupported",), "completion", "content"),
    _f("pixel-boundary-mismatch", _pixel_aspect("boundary"), ("content_unsupported",), "boundary", "content"),
    _f("pixel-actor-mismatch", _pixel_aspect("actor"), ("content_unsupported",), "actor", "content"),
    _f("pixel-outcome-mismatch", _pixel_aspect("outcome"), ("content_unsupported",), "outcome", "content"),
    _f("wrong-actor-entity", _wrong_actor, ("actor_mismatch",), "actor", "formal"),
    _f("wrong-actor-track", _wrong_track, ("actor_mismatch",), "actor", "formal"),
    _f("wrong-target-entity", _wrong_target, ("target_mismatch",), "process", "formal"),
    _f("wrong-roi", _wrong_roi, ("roi_mismatch",), "process", "formal"),
    _f("invalid-measurement", _invalid_measurement, ("measurement_invalid",), "process", "formal"),
    _f("empty-invalid-measurement", _empty_invalid_measurement, ("measurement_invalid",), "process", "formal"),
    _f("wrong-measurement-pair", _wrong_measurement_pair, ("measurement_mismatch",), "process", "formal"),
    _f("wrong-measurement-value", _wrong_measurement_value, ("measurement_mismatch",), "process", "formal"),
    _f("wrong-measurement-question", _wrong_measurement_question, ("measurement_mismatch",), "process", "formal"),
    _f("missing-measurement-artifact", _missing_measurement_artifact, ("measurement_mismatch",), "process", "formal"),
    _f("afterstate-not-ongoing", _after_state_ongoing, ("after_state_not_process",), "process", "reasoning"),
    _f("appearance-not-process", _appearance_ongoing, ("process_evidence_missing",), "process", "reasoning"),
    _f("contact-not-process", _contact_as_process, ("reasoning_unsupported",), "process", "reasoning"),
    _f("completed-without-afterstate", _completed_without_after, ("invalid_completion",), "completion", "reasoning"),
    _f("completed-occluded-end", _completed_occluded, ("invalid_completion",), "completion", "reasoning"),
    _f("completed-without-before-state", _completed_without_before, ("invalid_completion",), "completion", "reasoning"),
    _f("attempt-false-observation-not-success", _attempt_success(False), ("outcome_without_observation",), "outcome", "reasoning"),
    _f("attempt-unknown-observation-not-success", _attempt_success(None), ("outcome_without_observation",), "outcome", "reasoning"),
    _f("residual-trace-not-outcome", _reasoning_aspect("outcome"), ("reasoning_unsupported",), "outcome", "reasoning"),
    _f("other-absorbs-unknown", _other_unknown, ("invalid_resolution",), "occurrence", "reasoning"),
    _f("other-absorbs-sampling-gap", _other_sampling_gap, ("invalid_resolution",), "occurrence", "reasoning"),
    _f("content-unknown-from-sampling", _content_unknown_from_sampling, ("invalid_resolution",), "occurrence", "reasoning"),
    _f(
        "content-unknown-without-readable-evidence",
        _content_unknown_without_readable_evidence,
        ("invalid_resolution", "evidence_read_missing"),
        "occurrence",
        "reasoning",
        verdict=None,
        support=None,
        execution="not_performed",
        after="suspected",
    ),
    _f(
        "unavailable-from-ambiguous-content",
        _unavailable_from_ambiguous_content,
        ("invalid_resolution", "evidence_read_missing"),
        "occurrence",
        "reasoning",
        verdict=None,
        support=None,
        execution="not_performed",
        after="suspected",
    ),
    _f("self-reported-confidence", _self_reported_confidence, ("invalid_confidence",), "occurrence", "formal"),
    _f("other-unknown-high-confidence", _other_unknown_high_confidence, ("invalid_resolution", "invalid_confidence"), "occurrence", "reasoning"),
    _f("omitted-alternative", _omitted_alternative, ("alternative_explanation_missing",), "occurrence", "reasoning", "undecidable", False),
    _f("unresolved-conflict", _unresolved_conflict, ("unresolved_claim_conflict",), "occurrence", "reasoning", "undecidable", False),
    _f("reasoning-overreach", _reasoning_aspect("completion"), ("reasoning_unsupported",), "completion", "reasoning"),
)


@pytest.mark.parametrize("fixture", ADVERSARIAL_FIXTURES, ids=lambda item: item.fixture_id)
def test_adversarial_content_is_rejected_and_reopens_the_correct_aspect(
    fixture: AdversarialFixture,
) -> None:
    case = _case()
    assert all(item["accessible"] for item in case["citation_results"])
    overrides = fixture.mutate(case)

    result = _verify(case, **overrides)

    assert result.evaluation.citations_accessible is True
    assert result.body_eligible is False
    assert result.evaluation.after_status == fixture.after_status
    assert result.evaluation.evidence_supports_claim is fixture.evidence_support
    assert set(fixture.expected_codes) <= _codes(result), fixture.fixture_id
    assert result.record[fixture.layer]["execution_status"] == fixture.execution_status
    assert result.record[fixture.layer]["verdict"] == fixture.verdict
    assert any(item.aspect == fixture.aspect for item in result.reopens)
    assert case["resolver"].calls, "review must actually read scoped raw evidence"
    assert all(item.reason.text.zh and item.reason.text.en for item in result.reopens)
    assert all(item.to_stop_directive().question_id == item.question_id for item in result.reopens)


def test_adversarial_registry_has_at_least_twenty_unique_cases_and_required_families() -> None:
    ids = {item.fixture_id for item in ADVERSARIAL_FIXTURES}
    assert len(ids) == len(ADVERSARIAL_FIXTURES) >= 20
    required_fragments = (
        "pixel", "wrong-actor", "invalid-measurement", "afterstate", "attempt",
        "other", "confidence", "contact", "residual", "unknown",
    )
    assert all(any(fragment in fixture_id for fixture_id in ids) for fragment in required_fragments)


def test_positive_process_and_result_control_is_not_rejected_by_default() -> None:
    case = _case()
    result = _verify(case)
    assert result.body_eligible is True
    assert result.reopens == ()

    outcome = _verify(case, **_segment(case, {
        "outcome_observed": True,
        "outcome_status": "succeeded",
    }))
    assert outcome.body_eligible is True
    assert outcome.reopens == ()


def test_valid_other_taxonomy_positive_control_does_not_mean_unknown() -> None:
    case = _case()
    result = _verify(case, **_segment(case, {
        "category": {"id": "other", "label": {"zh": "其他", "en": "Other"}},
        "resolution_status": "other",
        "reason": _reason("other_taxonomy"),
    }))

    assert result.body_eligible is True
    assert "invalid_resolution" not in _codes(result)


def test_producer_score_is_audited_metadata_not_a_policy_promotion() -> None:
    case = _case()
    segment = case["segment"].model_dump(mode="python")
    segment["confidence"].update({
        "producer_score": 0.999,
        "producer_score_semantics": "uncalibrated",
    })
    case["segment"] = segment
    overrides = _segment(case, {})

    result = _verify(case, **overrides)

    assert result.body_eligible is True
    confidence = result.evaluation.content
    assert confidence.verdict == "supported"
    assert overrides["segment"]["confidence"]["producer_score"] == 0.999
    assert overrides["segment"]["confidence"]["level"] != "high" or (
        overrides["segment"]["confidence"]["direct_continuous_evidence"] is True
    )


def _unknown_segment(case: dict[str, Any], resolution: str, reason_code: str) -> Overrides:
    changes: dict[str, Any] = {
        "resolution_status": resolution,
        "activity_status": "undeterminable",
        "activity_observed": None,
        "outcome_observed": None,
        "outcome_status": "not_assessed",
        "end_visibility": "unknown",
        "reason": _reason(reason_code),
    }
    if resolution == "observation_unavailable":
        changes["direct_evidence"] = []
    return _segment(case, changes)


@pytest.mark.parametrize(
    ("resolution", "reason_code"),
    [
        ("content_undeterminable", "ambiguous_visible_evidence"),
        ("observation_unavailable", "sampling_gap"),
    ],
)
def test_valid_unknown_controls_stay_unknown_not_other_or_success(
    resolution: str, reason_code: str
) -> None:
    case = _case()
    overrides = _unknown_segment(case, resolution, reason_code)

    def judge(context: dict[str, Any]):
        response = _supportive_judge(context)
        response["resolution"] = {"content": "undecidable", "reasoning": "undecidable"}
        response["aspects"]["occurrence"] = {"content": "undecidable", "reasoning": "undecidable"}
        return response

    result = _verify(case, **overrides, judge=judge)

    assert result.body_eligible is False
    assert result.evaluation.evidence_supports_claim is None
    assert result.evaluation.report_complete is False
    if resolution == "observation_unavailable":
        assert result.record["content"]["execution_status"] == "not_performed"
        assert result.record["content"]["verdict"] is None
        assert result.evaluation.after_status == "suspected"
        assert "evidence_read_missing" in _codes(result)
        assert any(item.code == "evidence_read_missing" for item in result.reopens)
    else:
        assert result.record["content"]["execution_status"] == "performed"
        assert result.record["content"]["verdict"] == "undecidable"
        assert result.evaluation.after_status == "unreviewed"
        assert any(item.aspect == "occurrence" for item in result.reopens)
    assert "invalid_resolution" not in _codes(result)
    assert "invalid_confidence" not in _codes(result)


def test_rejected_content_appends_correction_without_overwriting_tested_output() -> None:
    case = _case()
    original = case["claim"].copy()
    result = _verify(case, judge=_judge_aspect("process", "content", "unsupported", require_pixels=True))

    revised = apply_verification(case["claim"], result)

    assert case["claim"] == original
    assert revised.revision == 2
    assert revised.supersedes == ["clm_action"]
    assert revised.status == "unreviewed"
    assert revised.body_eligible is False
    assert revised.correction is not None
    assert revised.correction.reviewer.reviewer_id == "human-1"
    assert result.evaluation.correction is not None
    assert EvidenceConfidence.model_validate(case["segment"].confidence)
