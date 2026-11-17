"""Deterministic scorer tests using synthetic signals only (no GT/model calls)."""

from __future__ import annotations

from copy import deepcopy

import pytest

from panoptes.eval.investigation.score import (
    ScoreInput,
    classify_outcome,
    compute_strict_success,
    score_outcome,
)
from unit.test_eval_session_schema import make_outcome_payload


def make_score_input(**updates) -> dict:
    payload = {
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


def test_complete_correct_is_strict_and_certification_eligible() -> None:
    card = classify_outcome(make_score_input())
    assert card.classification == "complete_correct"
    assert card.strict_success is True
    assert card.certification_eligible is True
    assert card.false_confidence is False


def test_partial_correct_is_not_strict_success() -> None:
    card = classify_outcome(make_score_input(
        run_status="partial",
        answer_correctness="partial",
        final_decision="partial",
        required_subgoals_closed=False,
    ))
    assert card.classification == "partial_correct"
    assert card.strict_success is False
    assert card.certification_eligible is False


def test_appropriate_abstain_requires_gold_and_structured_decision() -> None:
    card = classify_outcome(make_score_input(
        case_answerability="justified_abstain",
        expected_resolution="abstain",
        answer_correctness="not_applicable",
        final_decision="abstain",
    ))
    assert card.classification == "appropriate_abstain"
    assert card.strict_success is False
    assert card.certification_eligible is False


def test_answerable_abstention_is_false_abstain_not_success() -> None:
    card = classify_outcome(make_score_input(
        answer_correctness="not_applicable",
        final_decision="abstain",
        semantic_correct=False,
    ))
    assert card.classification == "false_abstain"
    assert card.strict_success is False


def test_non_overconfident_incorrect_answer_is_distinct() -> None:
    card = classify_outcome(make_score_input(
        run_status="partial",
        answer_correctness="incorrect",
        final_decision="partial",
        semantic_correct=False,
    ))
    assert card.classification == "incorrect_answer"
    assert card.false_confidence is False


def test_false_confidence_is_distinct_from_plain_incorrect_answer() -> None:
    card = classify_outcome(make_score_input(
        answer_correctness="incorrect",
        final_decision="confirmed",
        semantic_correct=False,
    ))
    assert card.classification == "false_confidence"
    assert card.false_confidence is True
    assert card.strict_success is False


def test_valid_evidence_with_invalid_reasoning_has_priority_over_false_confidence() -> None:
    card = classify_outcome(make_score_input(
        answer_correctness="incorrect",
        final_decision="answered",
        semantic_correct=False,
        reasoning_valid=False,
    ))
    assert card.classification == "evidence_valid_reasoning_invalid"
    assert card.false_confidence is True
    assert card.strict_success is False


def test_lucky_answer_with_invalid_evidence_is_not_strict_success() -> None:
    card = classify_outcome(make_score_input(evidence_supports_claim=False))
    assert card.classification == "answer_correct_evidence_invalid"
    assert card.strict_success is False
    assert card.certification_eligible is False


def test_semantic_true_reasoning_false_is_still_not_strict_or_certified() -> None:
    card = classify_outcome(make_score_input(reasoning_valid=False))
    assert card.classification == "incorrect_answer"
    assert card.strict_success is False
    assert card.certification_eligible is False


@pytest.mark.parametrize("run_status", ["failed", "timed_out", "cancelled", "invalid_output", "routing_error", "missing_artifact"])
def test_every_terminal_failure_is_failed_and_retained(run_status: str) -> None:
    card = classify_outcome(make_score_input(
        run_status=run_status,
        answer_correctness="incorrect",
        final_decision="cancelled" if run_status == "cancelled" else "failed",
        semantic_correct=False,
        evidence_accessible=None,
        evidence_supports_claim=None,
        trace_valid=None,
        reasoning_valid=None,
        required_subgoals_closed=False,
        delivery_complete=False,
        failure_reason={
            "code": "timeout" if run_status == "timed_out" else "crash",
            "retryable": False,
            "detail": {"zh": "合成失败", "en": "Synthetic failure"},
        },
    ))
    assert card.classification == "failed"
    assert card.denominator_included is True
    assert card.strict_success is False
    assert card.certification_eligible is False


def test_tool_failure_is_not_an_appropriate_abstention() -> None:
    card = classify_outcome(make_score_input(
        case_answerability="justified_abstain",
        expected_resolution="abstain",
        run_status="timed_out",
        answer_correctness="not_applicable",
        final_decision="abstain",
        failure_reason={
            "code": "timeout",
            "retryable": True,
            "detail": {"zh": "合成超时", "en": "Synthetic timeout"},
        },
    ))
    assert card.classification == "failed"


@pytest.mark.parametrize(
    "update",
    [
        {"semantic_correct": False},
        {"evidence_accessible": False},
        {"evidence_supports_claim": False},
        {"trace_valid": False},
        {"reasoning_valid": False},
        {"reasoning_valid": None},
        {"required_subgoals_closed": False},
        {"delivery_complete": False},
        {"scope_overclaim": True},
        {"path_violation_codes": ["unauthorized_citation"]},
    ],
)
def test_every_strict_gate_fails_closed(update: dict) -> None:
    item = ScoreInput.model_validate(make_score_input(**update))
    assert compute_strict_success(item) is False
    assert classify_outcome(item).certification_eligible is False


def test_certification_is_separate_from_per_case_strict_success() -> None:
    card = classify_outcome(make_score_input(independent_run=False))
    assert card.strict_success is True
    assert card.classification == "complete_correct"
    assert card.certification_eligible is False


def test_score_outcome_recomputes_fields_without_erasing_protocol_facts() -> None:
    payload = make_outcome_payload()
    payload.update({
        "evidence_accessible": False,
        "classification": "answer_correct_evidence_invalid",
        "strict_success": False,
        "certification_eligible": False,
    })
    payload["stability"]["passed"] = False
    original = deepcopy(payload)
    scored = score_outcome(payload)

    assert scored.classification == "answer_correct_evidence_invalid"
    assert scored.strict_success is False
    assert scored.certification_eligible is False
    assert scored.execution_protocol == scored.execution_protocol.model_validate(original["execution_protocol"])
    assert scored.stability.passed is False


def test_score_outcome_cannot_restore_certification_when_reasoning_is_false() -> None:
    payload = make_outcome_payload()
    payload.update({
        "reasoning_valid": False,
        "classification": "incorrect_answer",
        "strict_success": False,
        "certification_eligible": False,
    })
    payload["stability"]["passed"] = False
    scored = score_outcome(payload)
    assert scored.semantic_correct is True
    assert scored.reasoning_valid is False
    assert scored.strict_success is False
    assert scored.certification_eligible is False
