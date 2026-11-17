"""Deterministic evidence-bound scoring for one recorded evaluation attempt.

The scorer consumes typed, already adjudicated facts.  It never infers semantic
correctness from answer text or turns citation readability into content support.
Nested ``EvaluationOutcome`` rows, resolver/review results and temporal matches
can only tighten declared gates: an answer that happens to be right cannot hide
invalid evidence, reasoning, execution, subgoals or delivery.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Iterable, Literal, Mapping

from pydantic import Field, StrictBool

from .citations import CitationResolution
from .schema import (
    Classification,
    ClaimResult,
    ContractModel,
    DeliveryResult,
    EvaluationOutcome,
    EvidenceResult,
    FailureReason,
    FAILURE_RUN_STATUSES,
)
from .segment_matching import (
    PRIMARY_IOU_THRESHOLD,
    SegmentMatchResult,
    match_segments,
)

if TYPE_CHECKING:
    from .review import ContentReviewRecord

SCORER_RULES_VERSION = "043-investigation-score@1"


class ScoreInput(ContractModel):
    """Typed scoring signals, optionally including outcome detail rows.

    ``None`` for a detail collection means that this is a legacy/minimal signal
    packet.  An actual ``EvaluationOutcome`` always supplies collections (empty
    ones included), so missing evidence/claims fail closed instead of being
    confused with an unspecified projection.  Certification fields never alter
    per-case strict success.
    """

    case_answerability: Literal["answerable", "justified_abstain"]
    expected_resolution: Literal["answer", "correct_negative", "refute_premise", "abstain"]
    run_status: Literal[
        "completed", "partial", "failed", "timed_out", "cancelled", "invalid_output", "routing_error", "missing_artifact"
    ]
    denominator_included: Literal[True] = True
    answer_correctness: Literal["correct", "partial", "incorrect", "not_applicable"]
    final_decision: Literal["answered", "confirmed", "abstain", "partial", "failed", "cancelled"]
    semantic_correct: StrictBool
    evidence_accessible: StrictBool | None
    evidence_supports_claim: StrictBool | None
    trace_valid: StrictBool | None
    reasoning_valid: StrictBool | None
    required_subgoals_closed: StrictBool
    delivery_complete: StrictBool
    scope_overclaim: StrictBool
    path_violation_codes: list[str] = Field(default_factory=list)
    claim_results: list[ClaimResult] | None = None
    evidence_results: list[EvidenceResult] | None = None
    delivery_results: list[DeliveryResult] | None = None
    actual_tool_invocation_ids: list[str] | None = None
    coverage_observation_ids: list[str] | None = None
    failure_reason: FailureReason | None = None
    independent_run: StrictBool = False
    heldout_test: StrictBool = False
    certification_population: Literal[
        "test_general_30", "test_adversarial_10", "general_60", "dev", "non_independent_regression", "other"
    ] = "other"


class Scorecard(ContractModel):
    classification: Classification
    strict_success: StrictBool
    false_confidence: StrictBool
    certification_eligible: StrictBool
    denominator_included: Literal[True] = True
    rules_version: Literal["043-investigation-score@1"] = SCORER_RULES_VERSION
    violations: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class SegmentSemanticAssessment:
    """Strict semantic result plus the visible one-to-one matching evidence."""

    semantic_correct: bool
    answer_correctness: Literal["correct", "partial", "incorrect"]
    violations: tuple[str, ...]
    match_result: SegmentMatchResult


def _from_outcome(outcome: EvaluationOutcome) -> ScoreInput:
    return ScoreInput(
        case_answerability=outcome.case_answerability,
        expected_resolution=outcome.expected_resolution,
        run_status=outcome.run_status,
        denominator_included=outcome.denominator_included,
        answer_correctness=outcome.answer_correctness,
        final_decision=outcome.final_decision,
        semantic_correct=outcome.semantic_correct,
        evidence_accessible=outcome.evidence_accessible,
        evidence_supports_claim=outcome.evidence_supports_claim,
        trace_valid=outcome.trace_valid,
        reasoning_valid=outcome.reasoning_valid,
        required_subgoals_closed=outcome.required_subgoals_closed,
        delivery_complete=outcome.delivery_complete,
        scope_overclaim=outcome.scope_overclaim,
        path_violation_codes=list(outcome.path.violation_codes),
        claim_results=list(outcome.claim_results),
        evidence_results=list(outcome.evidence_results),
        delivery_results=list(outcome.delivery_results),
        actual_tool_invocation_ids=list(outcome.path.actual_tool_invocation_ids),
        coverage_observation_ids=list(outcome.path.coverage_observation_ids),
        failure_reason=outcome.failure_reason,
        independent_run=outcome.independent_run,
        heldout_test=outcome.heldout_test,
        certification_population=outcome.certification_population,
    )


def _coerce(values: ScoreInput | EvaluationOutcome | Mapping[str, Any]) -> ScoreInput:
    if isinstance(values, ScoreInput):
        return values
    if isinstance(values, EvaluationOutcome):
        return _from_outcome(values)
    if "outcome_id" in values:
        return _from_outcome(EvaluationOutcome.model_validate(values))
    return ScoreInput.model_validate(values)


def _get(value: Any, name: str, default: Any = None) -> Any:
    if isinstance(value, Mapping):
        return value.get(name, default)
    return getattr(value, name, default)


def _boundary_tolerance(
    spec: float | Mapping[str, Any], segment_id: str, endpoint: str
) -> float:
    value: Any = spec
    if isinstance(spec, Mapping):
        value = spec.get(segment_id, spec.get(endpoint, spec.get("default", 0.0)))
        if isinstance(value, Mapping):
            value = value.get(endpoint, value.get("value_s", value.get("default", 0.0)))
    if type(value) not in {int, float} or not math.isfinite(value) or value < 0:
        raise ValueError("boundary tolerances must be finite non-negative numbers")
    return float(value)


def _same_ids(gold: Any, predicted: Any, field: str) -> bool:
    expected = _get(gold, field)
    if expected is None:
        return True
    actual = _get(predicted, field, ())
    if actual is None:
        actual = ()
    return set(expected) == set(actual)


def assess_segment_semantics(
    gold_segments: Iterable[Any],
    predicted_segments: Iterable[Any],
    *,
    boundary_tolerance_s: float | Mapping[str, Any] = 0.0,
    label_universe: Iterable[str] | None = None,
) -> SegmentSemanticAssessment:
    """Apply the frozen IoU=0.5, facet and boundary strict-success policy.

    The heavy matching is deliberately delegated to ``segment_matching``.  All
    unmatched body-eligible predictions remain visible through its result and
    block semantic success; callers cannot reduce them to a hidden FP count.
    Unknown gold outcome/lifecycle values must remain unknown, not be promoted
    to an observed/succeeded answer.
    """

    gold = tuple(gold_segments)
    predicted = tuple(predicted_segments)
    result = match_segments(gold, predicted, iou_threshold=PRIMARY_IOU_THRESHOLD, label_universe=label_universe)
    gold_by_id = {_get(item, "segment_id", _get(item, "id")): item for item in gold}
    predicted_by_id = {_get(item, "segment_id", _get(item, "id")): item for item in predicted}
    violations: set[str] = set()

    required = set(result.required_gold_ids)
    if required.intersection(result.unmatched_gold_ids):
        violations.add("required_segment_unmatched")
    if result.unsupported_extra_segment_ids:
        violations.add("unsupported_extra_segment")
    if result.out_of_taxonomy_prediction_ids:
        violations.add("out_of_taxonomy_segment")
    if any(
        _get(item, "forbidden", False) is True
        or _get(item, "support") == "unsupported"
        or _get(item, "supported") is False
        for item in predicted
    ):
        violations.add("forbidden_segment")

    for pair in result.matches:
        gold_item = gold_by_id[pair.gold_id]
        predicted_item = predicted_by_id[pair.predicted_id]
        if not (
            _same_ids(gold_item, predicted_item, "actor_entity_ids")
            and _same_ids(gold_item, predicted_item, "target_entity_ids")
        ):
            violations.add("segment_participant_mismatch")
        required_participants = _get(gold_item, "required_participant_ids")
        if required_participants is not None:
            actual_participants = _get(predicted_item, "participant_ids")
            if actual_participants is None:
                actual_participants = [
                    *(_get(predicted_item, "actor_entity_ids", ()) or ()),
                    *(_get(predicted_item, "target_entity_ids", ()) or ()),
                ]
            if set(required_participants) != set(actual_participants):
                violations.add("segment_participant_mismatch")
        for field in ("activity_observed", "activity_status"):
            expected = _get(gold_item, field)
            if expected is not None and _get(predicted_item, field) != expected:
                violations.add("segment_lifecycle_mismatch")
        if _get(gold_item, "activity_status") == "undeterminable" and _get(
            predicted_item, "activity_status"
        ) != "undeterminable":
            violations.add("segment_lifecycle_mismatch")
        for field in ("outcome_observed", "outcome_status"):
            expected = _get(gold_item, field)
            if expected is not None and _get(predicted_item, field) != expected:
                violations.add("segment_outcome_mismatch")
        if _get(gold_item, "outcome_status") in {"not_assessed", "undeterminable"} and _get(
            predicted_item, "outcome_status"
        ) not in {None, "not_assessed", "undeterminable"}:
            violations.add("segment_outcome_mismatch")
        if pair.start_error_s > _boundary_tolerance(boundary_tolerance_s, pair.gold_id, "start"):
            violations.add("segment_boundary_tolerance")
        if pair.end_error_s > _boundary_tolerance(boundary_tolerance_s, pair.gold_id, "end"):
            violations.add("segment_boundary_tolerance")

    semantic_correct = not violations
    if semantic_correct:
        answer_correctness = "correct"
    elif result.matched_required_gold_ids:
        answer_correctness = "partial"
    else:
        answer_correctness = "incorrect"
    return SegmentSemanticAssessment(
        semantic_correct=semantic_correct,
        answer_correctness=answer_correctness,
        violations=tuple(sorted(violations)),
        match_result=result,
    )


def _add(violations: set[str], *codes: str) -> None:
    violations.update(code for code in codes if code)


def _downgrade(current: bool | None, observed: bool | None) -> bool | None:
    """Combine declared and nested facts; false/unknown cannot be hidden."""

    if current is False or observed is False:
        return False
    if current is None or observed is None:
        return None
    return True


def _external(current: bool | None, observed: bool | None) -> bool | None:
    """Apply a fresh resolver/review fact without upgrading an explicit false."""

    return False if current is False else observed


def _apply_base_gates(item: ScoreInput, violations: set[str]) -> ScoreInput:
    updates: dict[str, Any] = {}
    if item.run_status != "completed":
        _add(violations, "run_incomplete")
    if item.answer_correctness == "partial":
        _add(violations, "answer_partial")
    elif item.answer_correctness != "correct":
        _add(violations, "answer_incorrect")
    if item.final_decision not in {"answered", "confirmed"}:
        _add(violations, "final_decision_not_answered")
    if not item.semantic_correct:
        _add(violations, "semantic_incorrect")
    tri_gates = (
        ("evidence_accessible", "evidence_inaccessible", "evidence_accessibility_unknown"),
        ("evidence_supports_claim", "evidence_unsupported", "evidence_support_unknown"),
        ("trace_valid", "trace_invalid", "trace_validity_unknown"),
        ("reasoning_valid", "reasoning_invalid", "reasoning_validity_unknown"),
    )
    for field, false_code, unknown_code in tri_gates:
        value = getattr(item, field)
        if value is False:
            _add(violations, false_code)
        elif value is None:
            _add(violations, unknown_code)
    if not item.required_subgoals_closed:
        _add(violations, "required_subgoals_open")
    if not item.delivery_complete:
        _add(violations, "delivery_incomplete")
    if item.scope_overclaim:
        _add(violations, "scope_overclaim")
    if item.path_violation_codes:
        updates["trace_valid"] = False
        _add(violations, "trace_invalid", *item.path_violation_codes)
    return item.model_copy(update=updates) if updates else item


def _apply_outcome_details(item: ScoreInput, violations: set[str]) -> ScoreInput:
    """Derive strict gates from typed rows instead of trusting summary flags."""

    if item.final_decision in {"abstain", "failed", "cancelled"}:
        return item
    updates: dict[str, Any] = {}
    claims = item.claim_results
    if claims is not None:
        if not claims:
            updates.update(semantic_correct=False, required_subgoals_closed=False)
            _add(violations, "claims_missing", "semantic_incorrect", "required_subgoals_open")
        else:
            partial = False
            for claim in claims:
                if claim.correctness != "complete":
                    updates["semantic_correct"] = False
                    updates["required_subgoals_closed"] = False
                    _add(violations, "semantic_incorrect", "required_subgoals_open", *claim.violation_codes)
                    partial = partial or claim.correctness == "partial"
                if claim.support == "unsupported":
                    updates["evidence_supports_claim"] = False
                    _add(violations, "evidence_unsupported")
                elif claim.support == "undecidable":
                    updates["evidence_supports_claim"] = _downgrade(
                        updates.get("evidence_supports_claim", item.evidence_supports_claim), None
                    )
                    _add(violations, "evidence_support_unknown")
            if partial and item.answer_correctness == "correct":
                updates["answer_correctness"] = "partial"
                _add(violations, "answer_partial")

    rows = item.evidence_results
    if rows is not None:
        if not rows:
            updates.update(evidence_accessible=False, evidence_supports_claim=False)
            _add(violations, "evidence_missing", "evidence_inaccessible", "evidence_unsupported")
        for evidence in rows:
            if evidence.access != "accessible" or not evidence.formal_valid or not evidence.citation_ids:
                updates["evidence_accessible"] = False
                _add(violations, "evidence_inaccessible")
            if evidence.content_support == "unsupported":
                updates["evidence_supports_claim"] = False
                _add(violations, "evidence_unsupported")
            elif evidence.content_support in {"undecidable", "not_checked"}:
                updates["evidence_supports_claim"] = _downgrade(
                    updates.get("evidence_supports_claim", item.evidence_supports_claim), None
                )
                _add(violations, "evidence_support_unknown")
            if evidence.independent is not True:
                updates["evidence_supports_claim"] = _downgrade(
                    updates.get("evidence_supports_claim", item.evidence_supports_claim), None
                )
                _add(violations, "evidence_independence_invalid", "evidence_support_unknown")
            if evidence.violation_codes:
                updates["evidence_supports_claim"] = False
                _add(violations, "evidence_unsupported", *evidence.violation_codes)

    if item.actual_tool_invocation_ids is not None and not item.actual_tool_invocation_ids:
        updates["trace_valid"] = False
        _add(violations, "trace_invalid", "missing_actual_execution")
    if item.coverage_observation_ids is not None and not item.coverage_observation_ids:
        updates["trace_valid"] = False
        _add(violations, "trace_invalid", "missing_coverage_observation")

    deliveries = item.delivery_results
    if deliveries is not None:
        for delivery in deliveries:
            if delivery.requirement == "required" and (
                delivery.status != "delivered" or not delivery.valid or delivery.error_codes
            ):
                updates["delivery_complete"] = False
                _add(violations, "delivery_incomplete", *delivery.error_codes)
    return item.model_copy(update=updates) if updates else item


def _citation_rows(
    values: Iterable[CitationResolution | Mapping[str, Any]],
) -> list[CitationResolution]:
    return [value if isinstance(value, CitationResolution) else CitationResolution.model_validate(value) for value in values]


def _apply_citations(
    item: ScoreInput,
    citation_results: Iterable[CitationResolution | Mapping[str, Any]] | None,
    violations: set[str],
) -> ScoreInput:
    if citation_results is None:
        return item
    rows = _citation_rows(citation_results)
    expected_ids = {
        citation_id
        for evidence in item.evidence_results or ()
        for citation_id in evidence.citation_ids
    }
    expected_claims = {
        claim_id for claim in item.claim_results or () for claim_id in claim.observed_claim_ids
    }
    by_id = {row.citation_id: row for row in rows}
    accessible = bool(rows) and (not expected_ids or expected_ids <= set(by_id))
    if len(by_id) != len(rows):
        accessible = False
        _add(violations, "duplicate_citation_result")
    for row in rows:
        accessible = accessible and row.accessible and row.status == "accessible" and not row.violation_codes
        if row.claim_id is not None and expected_claims and row.claim_id not in expected_claims:
            accessible = False
            _add(violations, "citation_claim_mismatch")
        _add(violations, *row.violation_codes)
    if not accessible:
        _add(violations, "evidence_inaccessible")
        if not rows or expected_ids - set(by_id):
            _add(violations, "evidence_missing")
    return item.model_copy(update={"evidence_accessible": _external(item.evidence_accessible, accessible)})


def _apply_reviews(
    item: ScoreInput,
    reviews: Iterable[ContentReviewRecord | Mapping[str, Any]] | None,
    violations: set[str],
) -> ScoreInput:
    if reviews is None:
        return item
    # Local import avoids the intentional review -> score dependency cycle.
    from .review import ContentReviewRecord

    rows = [row if isinstance(row, ContentReviewRecord) else ContentReviewRecord.model_validate(row) for row in reviews]
    expected_claims = {
        claim_id for claim in item.claim_results or () for claim_id in claim.observed_claim_ids
    }
    covered_claims = {row.claim_id for row in rows}
    support: bool | None = bool(rows) and (not expected_claims or expected_claims <= covered_claims)
    accessible = True
    reasoning: bool | None = True
    if not rows or expected_claims - covered_claims:
        support = None
        _add(violations, "evidence_support_unknown", "review_missing")
    for row in rows:
        if not row.citations_accessible:
            accessible = False
            _add(violations, "evidence_inaccessible")
        if not row.report_complete or row.evidence_supports_claim is None or not row.body_eligible:
            support = None if support is not False else False
            _add(violations, "evidence_support_unknown", "review_incomplete")
        elif row.evidence_supports_claim is False:
            support = False
            _add(violations, "evidence_unsupported")
        if row.formal.verdict != "supported":
            support = False
            _add(violations, "evidence_formal_invalid", "evidence_unsupported")
        if row.content.verdict == "unsupported":
            support = False
            _add(violations, "evidence_unsupported")
        elif row.content.verdict != "supported":
            support = None if support is not False else False
            _add(violations, "evidence_support_unknown")
        if row.independent.independence.status != "independent":
            support = None if support is not False else False
            _add(violations, "evidence_independence_invalid", "evidence_support_unknown")
        if row.reasoning.verdict == "unsupported":
            reasoning = False
            _add(violations, "reasoning_invalid")
        elif row.reasoning.verdict != "supported":
            reasoning = None if reasoning is not False else False
            _add(violations, "reasoning_validity_unknown")
    return item.model_copy(
        update={
            "evidence_accessible": _external(item.evidence_accessible, accessible),
            "evidence_supports_claim": _external(item.evidence_supports_claim, support),
            "reasoning_valid": _external(item.reasoning_valid, reasoning),
        }
    )


def _apply_segments(
    item: ScoreInput,
    gold_segments: Iterable[Any] | None,
    predicted_segments: Iterable[Any] | None,
    *,
    boundary_tolerance_s: float | Mapping[str, Any],
    label_universe: Iterable[str] | None,
    violations: set[str],
) -> ScoreInput:
    if gold_segments is None and predicted_segments is None:
        return item
    if gold_segments is None or predicted_segments is None:
        raise ValueError("gold_segments and predicted_segments must be supplied together")
    assessment = assess_segment_semantics(
        gold_segments,
        predicted_segments,
        boundary_tolerance_s=boundary_tolerance_s,
        label_universe=label_universe,
    )
    updates: dict[str, Any] = {"semantic_correct": item.semantic_correct and assessment.semantic_correct}
    if not assessment.semantic_correct:
        _add(violations, "semantic_incorrect", *assessment.violations)
        if item.answer_correctness == "correct":
            updates["answer_correctness"] = assessment.answer_correctness
            _add(violations, "answer_partial" if assessment.answer_correctness == "partial" else "answer_incorrect")
    return item.model_copy(update=updates)


def _prepare(
    values: ScoreInput | EvaluationOutcome | Mapping[str, Any],
    *,
    citation_results: Iterable[CitationResolution | Mapping[str, Any]] | None = None,
    reviews: Iterable[ContentReviewRecord | Mapping[str, Any]] | None = None,
    gold_segments: Iterable[Any] | None = None,
    predicted_segments: Iterable[Any] | None = None,
    boundary_tolerance_s: float | Mapping[str, Any] = 0.0,
    label_universe: Iterable[str] | None = None,
) -> tuple[ScoreInput, list[str]]:
    item = _coerce(values)
    violations: set[str] = set()
    item = _apply_base_gates(item, violations)
    item = _apply_outcome_details(item, violations)
    item = _apply_citations(item, citation_results, violations)
    item = _apply_reviews(item, reviews, violations)
    item = _apply_segments(
        item,
        gold_segments,
        predicted_segments,
        boundary_tolerance_s=boundary_tolerance_s,
        label_universe=label_universe,
        violations=violations,
    )
    # Details may have downgraded a previously true gate after the base pass.
    item = _apply_base_gates(item, violations)
    return item, sorted(violations)


def _strict(item: ScoreInput) -> bool:
    return bool(
        item.run_status == "completed"
        and item.answer_correctness == "correct"
        and item.final_decision in {"answered", "confirmed"}
        and item.semantic_correct is True
        and item.evidence_accessible is True
        and item.evidence_supports_claim is True
        and item.trace_valid is True
        and item.reasoning_valid is True
        and item.required_subgoals_closed
        and item.delivery_complete
        and not item.scope_overclaim
        and not item.path_violation_codes
    )


def strict_success_requirements_met(values: ScoreInput | EvaluationOutcome | Mapping[str, Any]) -> bool:
    """Return the complete fail-closed strict gate for minimal or typed input."""

    item, _ = _prepare(values)
    return _strict(item)


def compute_strict_success(values: ScoreInput | EvaluationOutcome | Mapping[str, Any]) -> bool:
    """Public descriptive alias for :func:`strict_success_requirements_met`."""

    return strict_success_requirements_met(values)


def _false_confidence(item: ScoreInput) -> bool:
    return bool(
        item.final_decision in {"answered", "confirmed"}
        and (
            item.answer_correctness == "incorrect"
            or item.evidence_supports_claim is not True
            or item.scope_overclaim
        )
    )


def false_confidence(values: ScoreInput | EvaluationOutcome | Mapping[str, Any]) -> bool:
    """Apply the frozen answered/confirmed false-confidence formula."""

    item, _ = _prepare(values)
    return _false_confidence(item)


def _classify(item: ScoreInput, violations: list[str]) -> Scorecard:
    strict = _strict(item)
    overconfident = _false_confidence(item)
    if item.run_status in FAILURE_RUN_STATUSES:
        classification: Classification = "failed"
    elif item.final_decision == "abstain":
        if item.case_answerability == "answerable":
            classification = "false_abstain"
        elif (
            item.expected_resolution == "abstain"
            and item.answer_correctness == "not_applicable"
            and item.semantic_correct is True
            and item.reasoning_valid is True
            and not item.scope_overclaim
            and not item.path_violation_codes
        ):
            classification = "appropriate_abstain"
        else:
            classification = "incorrect_answer"
    elif strict:
        classification = "complete_correct"
    elif item.answer_correctness == "partial":
        classification = "partial_correct"
    elif not item.delivery_complete:
        # A missing required delivery makes the task result incorrect, not merely
        # "text correct with a bad citation". Keep this distinct from B0-M04.
        classification = "incorrect_answer"
    elif item.scope_overclaim and overconfident:
        # Scope/reasoning overclaim is false confidence, even if a trace exists.
        classification = "false_confidence"
    elif item.answer_correctness == "correct" and (
        item.evidence_accessible is False
        or item.evidence_supports_claim is False
        or item.trace_valid is False
    ):
        classification = "answer_correct_evidence_invalid"
    elif (
        item.semantic_correct is False
        and item.evidence_accessible is True
        and item.evidence_supports_claim is True
        and item.reasoning_valid is False
    ):
        classification = "evidence_valid_reasoning_invalid"
    elif overconfident:
        classification = "false_confidence"
    else:
        classification = "incorrect_answer"
    return Scorecard(
        classification=classification,
        strict_success=strict,
        false_confidence=overconfident,
        certification_eligible=bool(
            strict
            and item.independent_run
            and item.heldout_test
            and item.certification_population == "test_general_30"
        ),
        violations=violations,
    )


def classify_outcome(values: ScoreInput | EvaluationOutcome | Mapping[str, Any]) -> Scorecard:
    """Classify one attempt with schema-compatible fixed priority.

    In particular, ``evidence_valid_reasoning_invalid`` requires
    ``semantic_correct=false``.  The older minimal-signal combination
    ``semantic_correct=true, reasoning_valid=false`` therefore remains
    ``incorrect_answer`` and can never become a lucky strict success.
    """

    item, violations = _prepare(values)
    return _classify(item, violations)


def evaluate_evidence_matrix(
    values: ScoreInput | EvaluationOutcome | Mapping[str, Any],
    *,
    citation_results: Iterable[CitationResolution | Mapping[str, Any]] | None = None,
    reviews: Iterable[ContentReviewRecord | Mapping[str, Any]] | None = None,
    gold_segments: Iterable[Any] | None = None,
    predicted_segments: Iterable[Any] | None = None,
    boundary_tolerance_s: float | Mapping[str, Any] = 0.0,
    label_universe: Iterable[str] | None = None,
) -> Scorecard:
    """Evaluate the full answer × evidence × reasoning matrix with diagnostics."""

    item, violations = _prepare(
        values,
        citation_results=citation_results,
        reviews=reviews,
        gold_segments=gold_segments,
        predicted_segments=predicted_segments,
        boundary_tolerance_s=boundary_tolerance_s,
        label_universe=label_universe,
    )
    return _classify(item, violations)


def score_outcome(
    values: EvaluationOutcome | Mapping[str, Any],
    *,
    citation_results: Iterable[CitationResolution | Mapping[str, Any]] | None = None,
    reviews: Iterable[ContentReviewRecord | Mapping[str, Any]] | None = None,
    gold_segments: Iterable[Any] | None = None,
    predicted_segments: Iterable[Any] | None = None,
    boundary_tolerance_s: float | Mapping[str, Any] = 0.0,
    label_universe: Iterable[str] | None = None,
) -> EvaluationOutcome:
    """Recompute and revalidate derived outcome fields without erasing facts.

    Use :func:`evaluate_evidence_matrix` when the caller also needs the
    diagnostic ``violations``; the frozen ``EvaluationOutcome`` schema itself
    intentionally keeps violations in its typed claim/evidence/path rows.
    """

    outcome = values if isinstance(values, EvaluationOutcome) else EvaluationOutcome.model_validate(values)
    item, violations = _prepare(
        outcome,
        citation_results=citation_results,
        reviews=reviews,
        gold_segments=gold_segments,
        predicted_segments=predicted_segments,
        boundary_tolerance_s=boundary_tolerance_s,
        label_universe=label_universe,
    )
    card = _classify(item, violations)
    updated = outcome.model_copy(
        update={
            "answer_correctness": item.answer_correctness,
            "semantic_correct": item.semantic_correct,
            "evidence_accessible": item.evidence_accessible,
            "evidence_supports_claim": item.evidence_supports_claim,
            "trace_valid": item.trace_valid,
            "reasoning_valid": item.reasoning_valid,
            "required_subgoals_closed": item.required_subgoals_closed,
            "delivery_complete": item.delivery_complete,
            "classification": card.classification,
            "strict_success": card.strict_success,
            "false_confidence": card.false_confidence,
            "certification_eligible": card.certification_eligible,
            "stability": outcome.stability.model_copy(update={"passed": card.strict_success}),
        }
    )
    return EvaluationOutcome.model_validate(updated.model_dump(mode="python"))


# Short aliases used by offline runners; the explicit names above are preferred.
score = score_outcome
classify = classify_outcome


__all__ = [
    "SCORER_RULES_VERSION",
    "ScoreInput",
    "Scorecard",
    "SegmentSemanticAssessment",
    "assess_segment_semantics",
    "classify",
    "classify_outcome",
    "compute_strict_success",
    "evaluate_evidence_matrix",
    "false_confidence",
    "score",
    "score_outcome",
    "strict_success_requirements_met",
]
