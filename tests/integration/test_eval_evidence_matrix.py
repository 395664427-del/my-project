"""T086 integration matrix for evidence-bound strict scoring.

All media/reviewer inputs are deterministic synthetic typed fixtures.  They test
scoring mechanics only; they are not independent GT or real-model quality
results.
"""

from __future__ import annotations

from typing import Any

import pytest

from panoptes.eval.investigation.citations import resolve_citation
from panoptes.eval.investigation.review import adjudicate_content_support
from panoptes.eval.investigation.schema import EvaluationOutcome
from panoptes.eval.investigation.score import (
    ScoreInput,
    assess_segment_semantics,
    classify_outcome,
    evaluate_evidence_matrix,
    score_outcome,
)
from unit.test_eval_citations import MEDIA_SHA256, FakeResolver, _citation
from unit.test_eval_review import _adjudicate, _request
from unit.test_eval_session_schema import make_outcome_payload


def score_payload(**updates: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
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
        "independent_run": True,
        "heldout_test": True,
        "certification_population": "test_general_30",
    }
    payload.update(updates)
    return payload


def outcome_payload() -> dict[str, Any]:
    payload = make_outcome_payload()
    payload["claim_results"][0]["observed_claim_ids"] = ["clm_synthetic"]
    payload["evidence_results"][0].update(
        evidence_id="obs_frame_12", citation_ids=["cit_frame_12"]
    )
    payload["delivery_results"] = [
        {
            "delivery_id": "del_report",
            "requirement": "required",
            "status": "delivered",
            "valid": True,
            "error_codes": [],
        }
    ]
    return payload


def typed_outcome() -> EvaluationOutcome:
    return EvaluationOutcome.model_validate(outcome_payload())


def segment(segment_id: str, start: float, end: float, **updates: Any) -> dict[str, Any]:
    value: dict[str, Any] = {
        "segment_id": segment_id,
        "start_s": start,
        "end_s": end,
        "label": "pour",
        "required": True,
        "actor_entity_ids": ["actor_a"],
        "target_entity_ids": ["target_b"],
        "activity_observed": True,
        "activity_status": "completed",
        "outcome_observed": True,
        "outcome_status": "succeeded",
        "body_eligible": True,
    }
    value.update(updates)
    return value


def two_segments(prefix: str) -> list[dict[str, Any]]:
    return [segment(f"{prefix}1", 0, 10), segment(f"{prefix}2", 20, 30)]


@pytest.mark.parametrize(
    ("updates", "expected", "violation"),
    [
        ({}, "complete_correct", None),
        ({"evidence_accessible": False}, "answer_correct_evidence_invalid", "evidence_inaccessible"),
        ({"evidence_supports_claim": False}, "answer_correct_evidence_invalid", "evidence_unsupported"),
        ({"trace_valid": False}, "answer_correct_evidence_invalid", "trace_invalid"),
        ({"reasoning_valid": False}, "incorrect_answer", "reasoning_invalid"),
        ({"required_subgoals_closed": False}, "incorrect_answer", "required_subgoals_open"),
        ({"delivery_complete": False}, "incorrect_answer", "delivery_incomplete"),
        (
            {
                "answer_correctness": "incorrect",
                "semantic_correct": False,
                "reasoning_valid": False,
            },
            "evidence_valid_reasoning_invalid",
            "reasoning_invalid",
        ),
        (
            {"answer_correctness": "incorrect", "semantic_correct": False},
            "false_confidence",
            "semantic_incorrect",
        ),
        (
            {
                "answer_correctness": "partial",
                "semantic_correct": False,
                "required_subgoals_closed": False,
            },
            "partial_correct",
            "required_subgoals_open",
        ),
        (
            {"answer_correctness": "incorrect", "semantic_correct": False, "evidence_accessible": False},
            "false_confidence",
            "evidence_inaccessible",
        ),
    ],
)
def test_complete_answer_evidence_reasoning_matrix(
    updates: dict[str, Any], expected: str, violation: str | None
) -> None:
    card = classify_outcome(ScoreInput.model_validate(score_payload(**updates)))
    assert card.classification == expected
    assert card.strict_success is (expected == "complete_correct")
    assert card.certification_eligible is (expected == "complete_correct")
    if violation is None:
        assert card.violations == []
    else:
        assert violation in card.violations


@pytest.mark.parametrize(
    ("path", "value", "expected", "violation"),
    [
        (("evidence_results", 0, "access"), "inaccessible", "answer_correct_evidence_invalid", "evidence_inaccessible"),
        (("evidence_results", 0, "content_support"), "unsupported", "answer_correct_evidence_invalid", "evidence_unsupported"),
        (("evidence_results", 0, "formal_valid"), False, "answer_correct_evidence_invalid", "evidence_inaccessible"),
        (("claim_results", 0, "support"), "unsupported", "answer_correct_evidence_invalid", "evidence_unsupported"),
        (("path", "violation_codes"), ["unauthorized_citation"], "answer_correct_evidence_invalid", "trace_invalid"),
        (("path", "actual_tool_invocation_ids"), [], "answer_correct_evidence_invalid", "trace_invalid"),
        (("claim_results", 0, "correctness"), "missing", "incorrect_answer", "required_subgoals_open"),
        (("delivery_results", 0, "status"), "missing", "incorrect_answer", "delivery_incomplete"),
    ],
)
def test_typed_outcome_details_override_contradictory_top_level_success_flags(
    path: tuple[Any, ...], value: Any, expected: str, violation: str
) -> None:
    payload = outcome_payload()
    target = payload
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    if path == ("delivery_results", 0, "status"):
        payload["delivery_results"][0]["valid"] = False
        payload["delivery_results"][0]["error_codes"] = ["artifact_missing"]
    if path == ("path", "violation_codes"):
        payload.update(
            classification="incorrect_answer",
            strict_success=False,
            certification_eligible=False,
        )
        payload["stability"]["passed"] = False

    # The input is schema-valid: T086 must find nested contradictions rather
    # than relying on a ValidationError or trusting the declared strict gates.
    outcome = EvaluationOutcome.model_validate(payload)
    card = evaluate_evidence_matrix(outcome)
    assert card.classification == expected
    assert card.strict_success is False
    assert card.certification_eligible is False
    assert violation in card.violations


def test_cross_tenant_citation_is_invalid_even_when_answer_and_other_gates_look_correct() -> None:
    citation = _citation()
    citation["claim_id"] = "clm_synthetic"
    denied = resolve_citation(
        citation,
        tenant_id="tenant_b",
        user_id="user_1",
        resolver=FakeResolver(),
        expected_media_hashes={"video_1": MEDIA_SHA256},
    )
    assert denied.status == "not_found"
    assert denied.http_status == 404

    card = evaluate_evidence_matrix(typed_outcome(), citation_results=[denied])
    assert card.classification == "answer_correct_evidence_invalid"
    assert card.strict_success is False
    assert "evidence_inaccessible" in card.violations
    assert "not_found" in card.violations


def test_accessible_content_that_does_not_support_claim_cannot_be_lucky_success() -> None:
    review = _adjudicate(_request(), verdict="unsupported")
    assert review.citations_accessible is True
    assert review.content.verdict == "unsupported"
    assert review.evidence_supports_claim is False

    card = evaluate_evidence_matrix(typed_outcome(), reviews=[review])
    assert card.classification == "answer_correct_evidence_invalid"
    assert card.strict_success is False
    assert "evidence_unsupported" in card.violations


def test_valid_scoped_citation_and_actual_content_review_can_close_evidence_gates() -> None:
    citation = _citation()
    citation["claim_id"] = "clm_synthetic"
    resolved = resolve_citation(
        citation,
        tenant_id="tenant_a",
        user_id="user_1",
        resolver=FakeResolver(),
        expected_media_hashes={"video_1": MEDIA_SHA256},
    )
    review = _adjudicate(_request())
    card = evaluate_evidence_matrix(
        typed_outcome(), citation_results=[resolved], reviews=[review]
    )
    assert card.classification == "complete_correct"
    assert card.strict_success is True
    assert card.violations == []


def test_typed_reasoning_counterexample_stays_evidence_valid_reasoning_invalid() -> None:
    payload = outcome_payload()
    payload.update(
        answer_correctness="incorrect",
        semantic_correct=False,
        reasoning_valid=False,
        false_confidence=True,
        classification="evidence_valid_reasoning_invalid",
        strict_success=False,
        certification_eligible=False,
    )
    payload["stability"]["passed"] = False
    payload["claim_results"][0]["correctness"] = "incorrect"
    outcome = EvaluationOutcome.model_validate(payload)

    scored = score_outcome(outcome)
    assert isinstance(scored, EvaluationOutcome)
    assert scored.classification == "evidence_valid_reasoning_invalid"
    assert scored.evidence_accessible is True
    assert scored.evidence_supports_claim is True
    assert scored.reasoning_valid is False
    assert scored.strict_success is False


def test_segment_semantics_requires_one_to_one_required_matches_at_primary_iou() -> None:
    gold = two_segments("g")
    exact = assess_segment_semantics(gold, two_segments("p"), boundary_tolerance_s=0.25)
    assert exact.semantic_correct is True
    assert exact.answer_correctness == "correct"
    assert all(pair.iou >= 0.5 for pair in exact.match_result.matches)
    assert exact.violations == ()

    partial = assess_segment_semantics(gold, [segment("p1", 0, 10)], boundary_tolerance_s=0.25)
    assert partial.semantic_correct is False
    assert partial.answer_correctness == "partial"
    assert "required_segment_unmatched" in partial.violations
    assert partial.match_result.unmatched_gold_ids == ("g2",)

    at_threshold = assess_segment_semantics(
        [segment("g", 0, 10)], [segment("p", 0, 5)], boundary_tolerance_s=5
    )
    assert at_threshold.match_result.matches[0].iou == pytest.approx(0.5)
    assert at_threshold.semantic_correct is True

    below_threshold = assess_segment_semantics(
        [segment("g", 0, 10)], [segment("p", 0, 4.999)], boundary_tolerance_s=5
    )
    assert below_threshold.semantic_correct is False
    assert "required_segment_unmatched" in below_threshold.violations


@pytest.mark.parametrize(
    ("prediction_update", "violation"),
    [
        ({"label": "different"}, "required_segment_unmatched"),
        ({"actor_entity_ids": ["actor_wrong"]}, "segment_participant_mismatch"),
        ({"activity_status": "ongoing"}, "segment_lifecycle_mismatch"),
        ({"activity_observed": False}, "segment_lifecycle_mismatch"),
        ({"outcome_status": "failed"}, "segment_outcome_mismatch"),
        ({"outcome_observed": False}, "segment_outcome_mismatch"),
        ({"start_s": 0.3}, "segment_boundary_tolerance"),
    ],
)
def test_segment_category_participants_lifecycle_outcome_and_boundary_all_gate(
    prediction_update: dict[str, Any], violation: str
) -> None:
    prediction = segment("p", 0, 10, **prediction_update)
    assessment = assess_segment_semantics(
        [segment("g", 0, 10)], [prediction], boundary_tolerance_s=0.25
    )
    assert assessment.semantic_correct is False
    assert violation in assessment.violations


def test_unknown_gold_outcome_cannot_be_forced_to_success() -> None:
    gold = segment(
        "g", 0, 10, outcome_observed=None, outcome_status="not_assessed"
    )
    predicted = segment("p", 0, 10, outcome_observed=True, outcome_status="succeeded")
    assessment = assess_segment_semantics([gold], [predicted])
    assert assessment.semantic_correct is False
    assert "segment_outcome_mismatch" in assessment.violations


def test_extra_unsupported_segment_remains_visible_and_blocks_typed_strict_success() -> None:
    gold = two_segments("g")
    predicted = [*two_segments("p"), segment("p_extra", 40, 41)]
    assessment = assess_segment_semantics(gold, predicted, boundary_tolerance_s=0.25)
    assert assessment.semantic_correct is False
    assert "unsupported_extra_segment" in assessment.violations
    assert assessment.match_result.unsupported_extra_segment_ids == ("p_extra",)

    scored = score_outcome(
        typed_outcome(),
        gold_segments=gold,
        predicted_segments=predicted,
        boundary_tolerance_s=0.25,
    )
    assert isinstance(scored, EvaluationOutcome)
    assert scored.semantic_correct is False
    assert scored.strict_success is False
    assert scored.classification != "complete_correct"
    assert scored.certification_eligible is False


def test_scored_typed_lucky_answer_is_revalidated_against_outcome_schema() -> None:
    outcome = typed_outcome()
    scored = score_outcome(
        outcome,
        reviews=[_adjudicate(_request(), verdict="unsupported")],
    )
    revalidated = EvaluationOutcome.model_validate(scored.model_dump(mode="python"))
    assert revalidated.answer_correctness == "correct"
    assert revalidated.evidence_supports_claim is False
    assert revalidated.classification == "answer_correct_evidence_invalid"
    assert revalidated.strict_success is False
    assert revalidated.certification_eligible is False
