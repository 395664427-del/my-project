from __future__ import annotations

import json
from pathlib import Path

import pytest

import panoptes.eval.benchmark.quality as quality
from panoptes.eval.benchmark.contracts import BenchmarkRun, Failure
from panoptes.eval.benchmark.quality import (
    adapt_score_input,
    compare_cost_dimensions,
    evaluate_pair,
    evaluate_run,
    score_side,
    summarize_costs,
    summarize_quality,
)
from panoptes.eval.investigation.schema import EvaluationOutcome
from unit.test_eval_session_schema import make_outcome_payload

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = ROOT / "specs/044-benchmark-vlx-harness/eval/paired-fixture.json"


def run_document() -> BenchmarkRun:
    return BenchmarkRun.model_validate(json.loads(FIXTURE.read_text(encoding="utf-8")))


def score_payload(**updates):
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
        "independent_run": True,
        "heldout_test": True,
        "certification_population": "test_general_30",
    }
    payload.update(updates)
    return payload


def incorrect_payload(**updates):
    return score_payload(
        answer_correctness="incorrect",
        semantic_correct=False,
        **updates,
    )


def assessment(payload, **dimensions):
    return {
        "score": payload,
        "time": dimensions.pop("time", True),
        "measurement": dimensions.pop("measurement", True),
        **dimensions,
    }


def test_both_correct_uses_043_strict_success() -> None:
    outcome = evaluate_pair(
        run_document().attempts[0],
        our=assessment(score_payload()),
        external=assessment(score_payload()),
        protocol_mode="fresh_independent",
        adjudication_refs=["gt://independent/case-1"],
    )
    assert outcome.comparison == "both_correct"
    assert outcome.difference_kind == "both_correct"
    assert outcome.our_scorecard.strict_success is True
    assert outcome.external_scorecard.strict_success is True
    assert outcome.independent_quality_claim is True


def test_highly_similar_answers_can_both_be_wrong() -> None:
    # The fixture answers are identical in every structured similarity facet.
    # Independent adjudication, not that similarity, determines both_wrong.
    outcome = evaluate_pair(
        run_document().attempts[0],
        our=assessment(incorrect_payload()),
        external=assessment(incorrect_payload()),
    )
    assert outcome.comparison == "both_wrong"
    assert outcome.difference_kind == "both_wrong"
    assert outcome.dimensions.semantic.our is False
    assert outcome.dimensions.semantic.external is False


def test_semantic_correctness_and_evidence_validity_stay_separate() -> None:
    outcome = evaluate_pair(
        run_document().attempts[0],
        our=assessment(score_payload(evidence_supports_claim=False)),
        external=assessment(score_payload()),
        protocol_mode="fresh_independent",
        adjudication_refs=["review://independent/1"],
    )
    assert outcome.our_scorecard.classification == "answer_correct_evidence_invalid"
    assert outcome.our_scorecard.strict_success is False
    assert outcome.dimensions.semantic.our is True
    assert outcome.dimensions.semantic.external is True
    assert outcome.dimensions.evidence.our is False
    assert outcome.dimensions.evidence.external is True
    assert outcome.comparison == "external_win"
    assert outcome.difference_kind == "evidence_advantage"


def test_appropriate_and_false_abstention_keep_043_classification() -> None:
    pair = run_document().attempts[0]
    appropriate = score_payload(
        case_answerability="justified_abstain",
        expected_resolution="abstain",
        answer_correctness="not_applicable",
        final_decision="abstain",
    )
    false_abstain = score_payload(
        answer_correctness="not_applicable",
        final_decision="abstain",
        semantic_correct=False,
    )
    assert score_side(pair, "our", appropriate).classification == "appropriate_abstain"
    assert score_side(pair, "external", false_abstain).classification == "false_abstain"


def test_regression_cannot_be_promoted_by_score_flags_or_adjudication_refs() -> None:
    pair = run_document().attempts[0]
    adapted = adapt_score_input(
        pair,
        "our",
        score_payload(),
        protocol_mode="non_independent_regression",
    )
    assert adapted.independent_run is False
    assert adapted.heldout_test is False
    assert adapted.certification_population == "non_independent_regression"
    outcome = evaluate_pair(
        pair,
        our=assessment(score_payload()),
        external=assessment(incorrect_payload()),
        protocol_mode="non_independent_regression",
        adjudication_refs=["platform://self-produced-report"],
    )
    assert outcome.comparison == "our_win"  # regression observation only
    assert outcome.independent_quality_claim is False
    assert any(item.reason_code == "non_independent_regression" for item in outcome.limitations)


def test_fresh_claim_requires_adjudication_and_both_scored_sides() -> None:
    pair = run_document().attempts[0]
    outcome = evaluate_pair(
        pair,
        our=assessment(score_payload()),
        external=assessment(score_payload()),
        protocol_mode="fresh_independent",
    )
    assert outcome.independent_quality_claim is False
    reason = next(item for item in outcome.limitations if item.reason_code == "adjudication_refs_missing")
    assert reason.detail_zh and reason.detail_en

    missing_external = evaluate_pair(
        pair,
        our=assessment(score_payload()),
        protocol_mode="fresh_independent",
        adjudication_refs=["gt://independent/1"],
    )
    assert missing_external.comparison == "undecidable"
    assert missing_external.external_scorecard.false_confidence is False
    assert missing_external.dimensions.semantic.our is None
    assert missing_external.dimensions.semantic.external is None
    assert missing_external.independent_quality_claim is False


def test_failure_is_not_rewritten_as_normal_negative_or_semantic_error() -> None:
    pair = run_document().attempts[0].model_copy(update={
        "our_status": "timed_out",
        "our_answer": None,
        "our_failure": Failure(
            code="timeout",
            retryable=True,
            detail_zh="合成超时",
            detail_en="Synthetic timeout",
        ),
    })
    outcome = evaluate_pair(pair, external=assessment(score_payload()))
    assert outcome.our_scorecard.classification == "failed"
    assert outcome.our_scorecard.denominator_included is True
    assert outcome.dimensions.semantic.status == "unknown"
    assert outcome.comparison == "external_win"
    assert outcome.difference_kind == "run_failure"


def test_partial_tie_reports_measurement_disagreement() -> None:
    partial = score_payload(
        run_status="partial",
        answer_correctness="partial",
        final_decision="partial",
        semantic_correct=False,
        required_subgoals_closed=False,
    )
    outcome = evaluate_pair(
        run_document().attempts[0],
        our=assessment(partial, measurement=0.25),
        external=assessment(partial, measurement=0.75),
    )
    assert outcome.comparison == "tie"
    assert outcome.difference_kind == "measurement_disagreement"
    assert outcome.dimensions.semantic.our == 0.5


def test_unknown_cost_is_null_and_wall_clock_is_not_total_cost() -> None:
    pair = run_document().attempts[0]
    costs = compare_cost_dimensions(pair)
    assert costs["input_tokens"].status == "unknown"
    assert costs["input_tokens"].our is None
    assert costs["input_tokens"].external is None
    assert costs["wall_s"].status == "comparable"
    assert costs["wall_s"].our == 1.0
    assert costs["wall_s"].external == 1.2

    outcome = evaluate_pair(pair)
    assert outcome.dimensions.cost.model_dump() == costs["wall_s"].model_dump()
    totals = summarize_costs([pair])
    assert totals["external"]["usage"]["input_tokens"] is None
    assert "input_tokens" in totals["external"]["unknown_dimensions"]
    assert totals["unknown_is_null_not_zero"] is True


def test_full_outcome_is_scored_through_043_score_outcome(monkeypatch) -> None:
    pair = run_document().attempts[0]
    outcome = make_outcome_payload()
    calls = []
    real_score_outcome = quality.score_outcome

    def spy(value, **kwargs):
        calls.append(value)
        return real_score_outcome(value, **kwargs)

    monkeypatch.setattr(quality, "score_outcome", spy)
    card = score_side(pair, "our", outcome)
    assert calls
    assert isinstance(calls[0], EvaluationOutcome)
    assert card.rules_version == "043-investigation-score@1"


def _fresh_outcome(pair_id: str):
    pair = run_document().attempts[0].model_copy(update={"pair_id": pair_id})
    return evaluate_pair(
        pair,
        our=assessment(score_payload()),
        external=assessment(incorrect_payload()),
        protocol_mode="fresh_independent",
        adjudication_refs=[f"gt://independent/{pair_id}"],
    )


def test_source_group_cluster_summary_supports_only_interval_backed_claim() -> None:
    outcomes = [_fresh_outcome(f"pair_{index}") for index in range(4)]
    groups = {"pair_0": "source_a", "pair_1": "source_a", "pair_2": "source_b", "pair_3": "source_b"}
    summary = summarize_quality(outcomes, source_groups=groups, bootstrap_replicates=40)
    assert summary["source_group_count"] == 2
    assert summary["source_cluster_bootstrap"]["cluster_key"] == "source_group_id"
    assert summary["source_cluster_bootstrap"]["delta_confidence_interval"]["low"] == 1.0
    assert summary["independent_quality_claim"] is True
    assert summary["quality_conclusion"] == "our_win"
    assert summary["provisional"] is False
    json.dumps(summary, allow_nan=False)


def test_one_source_group_and_regression_stay_provisional() -> None:
    fresh = summarize_quality(
        [_fresh_outcome("pair_0"), _fresh_outcome("pair_1")],
        source_groups={"pair_0": "same_source", "pair_1": "same_source"},
        bootstrap_replicates=20,
    )
    assert fresh["provisional"] is True
    assert fresh["independent_quality_claim"] is False
    assert fresh["quality_conclusion"] is None
    assert any(item["reason_code"] == "insufficient_source_groups" for item in fresh["limitations"])

    pair = run_document().attempts[0]
    regression = evaluate_pair(
        pair,
        our=assessment(score_payload()),
        external=assessment(incorrect_payload()),
    )
    summary = summarize_quality(
        [regression],
        source_groups={pair.pair_id: "source_a"},
        bootstrap_replicates=20,
    )
    assert summary["provisional"] is True
    assert summary["independent_quality_claim"] is False
    assert any(item["reason_code"] == "non_independent_regression_summary" for item in summary["limitations"])


def test_mixed_protocols_cannot_be_pooled_and_run_uses_embedded_quality() -> None:
    fresh = _fresh_outcome("fresh_pair")
    regression = evaluate_pair(run_document().attempts[0])
    with pytest.raises(ValueError, match="summarized separately"):
        summarize_quality(
            [fresh, regression],
            source_groups={"fresh_pair": "a", regression.pair_id: "b"},
        )

    # The run wrapper reads only explicit per-side quality packets, never text.
    run = run_document()
    assert evaluate_run(run)[0].comparison == "undecidable"


pytestmark = pytest.mark.unit
