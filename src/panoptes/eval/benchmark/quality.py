"""Paired 044 quality evaluation built on the frozen 043 scorer.

The adapter in this module never infers correctness from answer similarity or
text.  Each side must supply typed, already adjudicated 043 scoring signals (or
an ``EvaluationOutcome``).  Semantic and evidence dimensions are projected
independently, while strict success and classifications remain owned by 043.

A non-independent regression can produce observations, never an independent
quality claim.  Missing assessments, dimensions and costs stay explicit; no
network, media, model or provider API is used here.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
import math
from typing import Any, Iterable, Literal, Mapping

from panoptes.eval.investigation.outcomes import safe_ratio
from panoptes.eval.investigation.run import aggregate_costs
from panoptes.eval.investigation.schema import EvaluationOutcome
from panoptes.eval.investigation.score import (
    ScoreInput,
    classify_outcome,
    evaluate_evidence_matrix,
    score_outcome,
)
from panoptes.eval.investigation.statistics import (
    DEFAULT_REPLICATES,
    DEFAULT_SEED,
    paired_cluster_bootstrap,
)

from .contracts import (
    COST_DIMENSIONS,
    ComparisonCost,
    Dimension,
    LocalizedReason,
    PairedAttempt,
    QualityDimensions,
    QualityOutcome,
    Scorecard,
)

ProtocolMode = Literal["fresh_independent", "non_independent_regression"]
Side = Literal["our", "external"]
DimensionStatus = Literal["comparable", "unknown", "not_comparable"]
ScoreValue = ScoreInput | EvaluationOutcome | Mapping[str, Any]
Assessment = ScoreValue | None

_FAILURE_STATUSES = {"failed", "timed_out", "cancelled", "invalid_output", "blocked"}
_STATUS_MAP = {
    "planned": "partial",
    "running": "partial",
    "completed": "completed",
    "partial": "partial",
    "failed": "failed",
    "timed_out": "timed_out",
    "cancelled": "cancelled",
    "invalid_output": "invalid_output",
    # 043 has no preflight-blocked status.  Keep it as a failed/missing result,
    # never as a normal negative answer; the typed failure retains the reason.
    "blocked": "missing_artifact",
}
_DEFINITIVE_WRONG = {
    "incorrect_answer",
    "false_confidence",
    "false_abstain",
    "answer_correct_evidence_invalid",
    "evidence_valid_reasoning_invalid",
}


@dataclass(frozen=True)
class _SideEvaluation:
    scorecard: Scorecard
    semantic: float | bool | None
    evidence: bool | None
    time: float | bool | None
    time_status: DimensionStatus
    measurement: float | bool | None
    measurement_status: DimensionStatus
    coverage: bool | None
    compliance: bool | None
    independently_scored: bool
    independent_run: bool
    limitations: tuple[LocalizedReason, ...]


def _reason(code: str, zh: str, en: str) -> LocalizedReason:
    return LocalizedReason(reason_code=code, detail_zh=zh, detail_en=en)


def _answer(pair: PairedAttempt, side: Side):
    return pair.our_answer if side == "our" else pair.external_answer


def _embedded_assessment(pair: PairedAttempt, side: Side) -> Assessment:
    answer = _answer(pair, side)
    if answer is None or not answer.structured_facets:
        return None
    value = answer.structured_facets.get("quality")
    return value if isinstance(value, (ScoreInput, EvaluationOutcome, Mapping)) else None


def _score_payload(assessment: Assessment) -> tuple[ScoreValue | None, Mapping[str, Any]]:
    if assessment is None:
        return None, {}
    if isinstance(assessment, (ScoreInput, EvaluationOutcome)):
        return assessment, {}
    if not isinstance(assessment, Mapping):
        raise TypeError("quality assessment must be ScoreInput, EvaluationOutcome or a mapping")
    if "score" in assessment:
        score = assessment["score"]
        if not isinstance(score, (ScoreInput, EvaluationOutcome, Mapping)):
            raise TypeError("assessment.score must contain typed 043 scoring signals")
        return score, assessment
    if "case_answerability" in assessment or "outcome_id" in assessment:
        return assessment, assessment
    # Dimension-only metadata is not an adjudicated semantic score.
    return None, assessment


def _coerce_score(value: ScoreValue) -> ScoreInput | EvaluationOutcome:
    if isinstance(value, (ScoreInput, EvaluationOutcome)):
        return value
    if "outcome_id" in value:
        return EvaluationOutcome.model_validate(value)
    # A wrapper may carry quality dimensions beside direct ScoreInput fields.
    payload = {name: value[name] for name in ScoreInput.model_fields if name in value}
    return ScoreInput.model_validate(payload)


def _from_outcome(outcome: EvaluationOutcome) -> ScoreInput:
    """Project full 043 outcomes without dropping typed evidence/path rows."""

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


def _failure_reason(pair: PairedAttempt, side: Side) -> dict[str, Any] | None:
    status = getattr(pair, f"{side}_status")
    failure = pair.our_failure if side == "our" else pair.external_failure
    if failure is None:
        return None
    allowed = {
        "crash", "timeout", "cancelled", "invalid_output", "routing_error",
        "missing_artifact", "capability_gap", "budget_exhausted", "provider_error",
        "validation_failed",
    }
    fallback = {
        "timed_out": "timeout",
        "cancelled": "cancelled",
        "invalid_output": "invalid_output",
        "blocked": "capability_gap",
    }
    code = failure.code if failure.code in allowed else fallback.get(status, "provider_error")
    return {
        "code": code,
        "retryable": failure.retryable,
        "detail": {"zh": failure.detail_zh, "en": failure.detail_en},
    }


def _adapt_typed_score(
    typed: ScoreInput | EvaluationOutcome,
    pair: PairedAttempt,
    side: Side,
    protocol_mode: ProtocolMode,
) -> ScoreInput:
    item = _from_outcome(typed) if isinstance(typed, EvaluationOutcome) else typed
    status = getattr(pair, f"{side}_status")
    updates: dict[str, Any] = {
        "run_status": _STATUS_MAP[status],
        "denominator_included": True,
        "failure_reason": _failure_reason(pair, side),
    }
    if protocol_mode == "non_independent_regression":
        # The benchmark protocol is authoritative.  A caller cannot relabel a
        # regression outcome as fresh merely by setting ScoreInput flags.
        updates.update(
            independent_run=False,
            heldout_test=False,
            certification_population="non_independent_regression",
        )
    if status in _FAILURE_STATUSES:
        updates["final_decision"] = "cancelled" if status == "cancelled" else "failed"
    return item.model_copy(update=updates)


def adapt_score_input(
    pair: PairedAttempt,
    side: Side,
    assessment: Assessment = None,
    *,
    protocol_mode: ProtocolMode = "non_independent_regression",
) -> ScoreInput:
    """Adapt one side to 043 ``ScoreInput`` with pair/protocol facts enforced.

    ``assessment`` can be a ScoreInput, EvaluationOutcome, a direct ScoreInput
    mapping, or ``{"score": ..., "time": ..., "measurement": ...}``.  If it is
    omitted, only an explicit ``structured_facets.quality`` packet is read.
    A completed answer without such adjudication is rejected rather than being
    guessed from its text.
    """

    if side not in {"our", "external"}:
        raise ValueError("side must be 'our' or 'external'")
    selected = _embedded_assessment(pair, side) if assessment is None else assessment
    score, _ = _score_payload(selected)
    if score is None:
        raise ValueError(f"{side} quality assessment is missing")
    return _adapt_typed_score(_coerce_score(score), pair, side, protocol_mode)


def _project_scorecard(card: Any) -> Scorecard:
    return Scorecard(
        classification=card.classification,
        strict_success=card.strict_success,
        false_confidence=card.false_confidence,
        denominator_included=True,
        rules_version=card.rules_version,
        violations=list(card.violations),
    )


def _semantic_value(item: ScoreInput, card: Scorecard, scored: bool) -> float | bool | None:
    if not scored or card.classification == "failed" or item.run_status != "completed":
        return None
    if card.classification == "appropriate_abstain":
        return True
    if card.classification == "partial_correct" or item.answer_correctness == "partial":
        return 0.5
    if (
        item.answer_correctness == "correct"
        and item.semantic_correct is True
        and "semantic_incorrect" not in card.violations
        and "answer_incorrect" not in card.violations
    ):
        return True
    return False


def _evidence_value(item: ScoreInput, card: Scorecard, scored: bool) -> bool | None:
    false_codes = {"evidence_inaccessible", "evidence_unsupported", "evidence_missing"}
    unknown_codes = {
        "evidence_accessibility_unknown",
        "evidence_support_unknown",
        "evidence_independence_invalid",
    }
    if false_codes.intersection(card.violations):
        return False
    if item.evidence_accessible is False or item.evidence_supports_claim is False:
        return False
    if (
        not scored
        or unknown_codes.intersection(card.violations)
        or item.evidence_accessible is None
        or item.evidence_supports_claim is None
    ):
        return None
    return item.evidence_accessible is True and item.evidence_supports_claim is True


def _signal(metadata: Mapping[str, Any], name: str) -> tuple[float | bool | None, DimensionStatus]:
    raw = metadata.get(name)
    status = metadata.get(f"{name}_status")
    if isinstance(raw, Mapping):
        status = raw.get("status", status)
        raw = raw.get("value")
    if status is None:
        status = "comparable" if raw is not None else "unknown"
    if status not in {"comparable", "unknown", "not_comparable"}:
        raise ValueError(f"invalid {name}_status: {status}")
    if status != "comparable":
        return None, status
    if raw is None:
        raise ValueError(f"comparable {name} requires an adjudicated value")
    if isinstance(raw, bool):
        return raw, status
    if type(raw) not in {int, float} or not math.isfinite(raw):
        raise TypeError(f"{name} must be a finite number, boolean or unknown")
    return float(raw), status


def _optional_bool(metadata: Mapping[str, Any], name: str) -> bool | None:
    value = metadata.get(name)
    if value is not None and type(value) is not bool:
        raise TypeError(f"{name} must be true, false or null")
    return value


def _limitations(metadata: Mapping[str, Any]) -> tuple[LocalizedReason, ...]:
    rows = metadata.get("limitations") or ()
    return tuple(row if isinstance(row, LocalizedReason) else LocalizedReason.model_validate(row) for row in rows)


def _missing_scorecard() -> Scorecard:
    # The 044 schema has no "unscored" classification.  This explicit sentinel
    # is never treated as a measured wrong answer: comparison stays undecidable
    # and semantic/evidence values stay null.
    return Scorecard(
        classification="incorrect_answer",
        strict_success=False,
        false_confidence=False,
        denominator_included=True,
        rules_version="043-investigation-score@1",
        violations=["quality_assessment_missing"],
    )


def _failure_score(pair: PairedAttempt, side: Side, protocol_mode: ProtocolMode) -> ScoreInput:
    return _adapt_typed_score(
        ScoreInput(
            case_answerability="answerable",
            expected_resolution="answer",
            run_status="failed",
            answer_correctness="incorrect",
            final_decision="failed",
            semantic_correct=False,
            evidence_accessible=None,
            evidence_supports_claim=None,
            trace_valid=None,
            reasoning_valid=None,
            required_subgoals_closed=False,
            delivery_complete=False,
            scope_overclaim=False,
            independent_run=False,
            heldout_test=False,
            certification_population="other",
        ),
        pair,
        side,
        protocol_mode,
    )


def _evaluate_side(
    pair: PairedAttempt,
    side: Side,
    assessment: Assessment,
    protocol_mode: ProtocolMode,
    score_options: Mapping[str, Any] | None = None,
) -> _SideEvaluation:
    selected = _embedded_assessment(pair, side) if assessment is None else assessment
    score, metadata = _score_payload(selected)
    status = getattr(pair, f"{side}_status")
    synthetic_failure = score is None and status in _FAILURE_STATUSES
    if synthetic_failure:
        item = _failure_score(pair, side, protocol_mode)
        card = _project_scorecard(classify_outcome(item))
    elif score is None:
        item = None
        card = _missing_scorecard()
    else:
        typed = _coerce_score(score)
        options = dict(score_options or {})
        if isinstance(typed, EvaluationOutcome):
            # Full outcomes go through the actual 043 score_outcome API.  The
            # second classification only projects pair/protocol constraints;
            # no alternate strict-success formula is introduced here.
            scored_outcome = score_outcome(typed, **options)
            item = _adapt_typed_score(scored_outcome, pair, side, protocol_mode)
            card = _project_scorecard(classify_outcome(item))
        else:
            item = _adapt_typed_score(typed, pair, side, protocol_mode)
            card = _project_scorecard(evaluate_evidence_matrix(item, **options))

    time, time_status = _signal(metadata, "time")
    measurement, measurement_status = _signal(metadata, "measurement")
    scored = score is not None
    independent_run = bool(item.independent_run) if item is not None else False
    limitations = list(_limitations(metadata))
    if item is None:
        limitations.append(_reason(
            f"{side}_quality_assessment_missing",
            f"{'我方' if side == 'our' else '外部'}答案缺少独立评分输入，语义与证据保持未知",
            f"The {side} answer lacks adjudicated scoring input; semantic and evidence results remain unknown",
        ))
    return _SideEvaluation(
        scorecard=card,
        semantic=_semantic_value(item, card, scored) if item is not None else None,
        evidence=_evidence_value(item, card, scored) if item is not None else None,
        time=time,
        time_status=time_status,
        measurement=measurement,
        measurement_status=measurement_status,
        coverage=_optional_bool(metadata, "coverage"),
        compliance=_optional_bool(metadata, "compliance"),
        independently_scored=scored,
        independent_run=independent_run,
        limitations=tuple(limitations),
    )


def score_side(
    pair: PairedAttempt,
    side: Side,
    assessment: Assessment = None,
    *,
    protocol_mode: ProtocolMode = "non_independent_regression",
    score_options: Mapping[str, Any] | None = None,
) -> Scorecard:
    """Return the 043-owned scorecard projection for one paired side."""

    return _evaluate_side(pair, side, assessment, protocol_mode, score_options).scorecard


def _cost_value(cost: ComparisonCost, name: str) -> float | None:
    if name == "media_decode_s":
        return cost.media_decode_s
    return getattr(cost.usage, name)


def compare_cost_dimensions(pair: PairedAttempt) -> dict[str, Dimension]:
    """Project every cost dimension without turning unknown usage into zero."""

    result: dict[str, Dimension] = {}
    for name in COST_DIMENSIONS:
        our_value = _cost_value(pair.our_cost, name)
        external_value = _cost_value(pair.external_cost, name)
        not_comparable = (
            name in pair.our_cost.not_comparable_dimensions
            or name in pair.external_cost.not_comparable_dimensions
        )
        unknown = (
            name in pair.our_cost.unknown_dimensions
            or name in pair.external_cost.unknown_dimensions
            or our_value is None
            or external_value is None
        )
        if not_comparable:
            result[name] = Dimension(our=None, external=None, status="not_comparable")
        elif unknown:
            result[name] = Dimension(our=None, external=None, status="unknown")
        else:
            result[name] = Dimension(our=our_value, external=external_value, status="comparable")
    return result


def _dimension(
    our_value: float | bool | None,
    external_value: float | bool | None,
    our_status: DimensionStatus = "comparable",
    external_status: DimensionStatus = "comparable",
) -> Dimension:
    statuses = (our_status, external_status)
    if "not_comparable" in statuses:
        return Dimension(our=None, external=None, status="not_comparable")
    if (
        our_status == external_status == "comparable"
        and our_value is not None
        and external_value is not None
    ):
        return Dimension(our=our_value, external=external_value, status="comparable")
    return Dimension(our=None, external=None, status="unknown")


def _secondary_difference(our: _SideEvaluation, external: _SideEvaluation) -> str:
    if (
        our.measurement is not None
        and external.measurement is not None
        and our.measurement != external.measurement
    ):
        return "measurement_disagreement"
    if our.coverage is not None and external.coverage is not None and our.coverage != external.coverage:
        return "coverage_disagreement"
    if our.compliance is not None and external.compliance is not None and our.compliance != external.compliance:
        return "compliance_disagreement"
    return "undecidable"


def _comparison(our: _SideEvaluation, external: _SideEvaluation) -> tuple[str, str, list[LocalizedReason]]:
    limitations: list[LocalizedReason] = []
    our_correct = our.scorecard.strict_success or our.scorecard.classification == "appropriate_abstain"
    external_correct = external.scorecard.strict_success or external.scorecard.classification == "appropriate_abstain"
    if our_correct and external_correct:
        return "both_correct", "both_correct", limitations
    if (
        (not our.independently_scored and our.scorecard.classification != "failed")
        or (not external.independently_scored and external.scorecard.classification != "failed")
    ):
        return "undecidable", "undecidable", limitations
    if our_correct != external_correct:
        winner = "our_win" if our_correct else "external_win"
        other = external if our_correct else our
        if other.scorecard.classification == "failed":
            kind = "run_failure"
        elif our.semantic != external.semantic:
            kind = "semantic_advantage"
        elif our.evidence != external.evidence:
            kind = "evidence_advantage"
        else:
            kind = _secondary_difference(our, external)
            if kind == "undecidable":
                kind = "semantic_advantage"
        return winner, kind, limitations
    if our.scorecard.classification == "failed" or external.scorecard.classification == "failed":
        return "undecidable", "run_failure", limitations
    if not our.independently_scored or not external.independently_scored:
        return "undecidable", "undecidable", limitations
    if our.scorecard.classification in _DEFINITIVE_WRONG and external.scorecard.classification in _DEFINITIVE_WRONG:
        return "both_wrong", "both_wrong", limitations

    my_semantic = our.semantic
    external_semantic = external.semantic
    if my_semantic is None or external_semantic is None or our.evidence is None or external.evidence is None:
        return "undecidable", "undecidable", limitations
    semantic_advantage = (my_semantic or 0) - (external_semantic or 0)
    evidence_advantage = int(our.evidence) - int(external.evidence)
    if semantic_advantage and evidence_advantage and semantic_advantage * evidence_advantage < 0:
        limitations.append(_reason(
            "conflicting_dimension_advantages",
            "语义与证据优势方向相反，不能合成单方胜利",
            "Semantic and evidence advantages point in opposite directions, so no single-side win is inferred",
        ))
        return "undecidable", "undecidable", limitations
    if semantic_advantage:
        return ("our_win" if semantic_advantage > 0 else "external_win"), "semantic_advantage", limitations
    if evidence_advantage:
        return ("our_win" if evidence_advantage > 0 else "external_win"), "evidence_advantage", limitations
    return "tie", _secondary_difference(our, external), limitations


def _deduplicate_limitations(rows: Iterable[LocalizedReason]) -> list[LocalizedReason]:
    result: list[LocalizedReason] = []
    seen: set[tuple[str, str, str]] = set()
    for row in rows:
        key = (row.reason_code, row.detail_zh, row.detail_en)
        if key not in seen:
            seen.add(key)
            result.append(row)
    return result


def evaluate_pair(
    pair: PairedAttempt,
    *,
    our: Assessment = None,
    external: Assessment = None,
    protocol_mode: ProtocolMode = "non_independent_regression",
    adjudication_refs: Iterable[str] = (),
    our_score_options: Mapping[str, Any] | None = None,
    external_score_options: Mapping[str, Any] | None = None,
) -> QualityOutcome:
    """Score and compare one pair using independent inputs for the two sides."""

    if protocol_mode not in {"fresh_independent", "non_independent_regression"}:
        raise ValueError("unsupported quality protocol mode")
    our_result = _evaluate_side(pair, "our", our, protocol_mode, our_score_options)
    external_result = _evaluate_side(pair, "external", external, protocol_mode, external_score_options)
    refs = list(dict.fromkeys(str(ref) for ref in adjudication_refs if str(ref)))
    comparison, difference_kind, comparison_limitations = _comparison(our_result, external_result)
    cost = compare_cost_dimensions(pair)
    dimensions = QualityDimensions(
        semantic=_dimension(our_result.semantic, external_result.semantic),
        time=_dimension(
            our_result.time,
            external_result.time,
            our_result.time_status,
            external_result.time_status,
        ),
        measurement=_dimension(
            our_result.measurement,
            external_result.measurement,
            our_result.measurement_status,
            external_result.measurement_status,
        ),
        evidence=_dimension(our_result.evidence, external_result.evidence),
        cost=cost["wall_s"],
    )

    limitations = [*our_result.limitations, *external_result.limitations, *comparison_limitations]
    if protocol_mode == "non_independent_regression":
        limitations.append(_reason(
            "non_independent_regression",
            "本结果仅使用回归/自产口径，不能形成独立质量或优势声明",
            "This is a regression/platform-derived observation only; it cannot support an independent quality or advantage claim",
        ))
    elif not refs:
        limitations.append(_reason(
            "adjudication_refs_missing",
            "缺少独立 GT 或人工裁决引用，不能形成独立质量声明",
            "Independent GT or human-adjudication references are missing, so no independent quality claim is allowed",
        ))
    for side, result in (("our", our_result), ("external", external_result)):
        if protocol_mode == "fresh_independent" and result.independently_scored and not result.independent_run:
            limitations.append(_reason(
                f"{side}_independent_execution_unproven",
                f"{'我方' if side == 'our' else '外部'}运行独立性未得到协议证明",
                f"The {side} run does not carry proven fresh-independent execution",
            ))
        if result.scorecard.violations and result.scorecard.violations != ["quality_assessment_missing"]:
            codes = ", ".join(result.scorecard.violations)
            limitations.append(_reason(
                f"{side}_scorecard_violations",
                f"{'我方' if side == 'our' else '外部'}评分门未全部通过：{codes}",
                f"{side} scoring gates are not all satisfied: {codes}",
            ))
    for name in ("semantic", "time", "measurement", "evidence", "cost"):
        dimension = getattr(dimensions, name)
        if dimension.status != "comparable":
            limitations.append(_reason(
                f"{name}_dimension_{dimension.status}",
                f"{name} 维度缺失或口径不可比较，未填零或推断一致",
                f"The {name} dimension is missing or not comparable; no zero or agreement was inferred",
            ))
    for side, cost_envelope in (("our", pair.our_cost), ("external", pair.external_cost)):
        if cost_envelope.unknown_dimensions:
            names = ", ".join(cost_envelope.unknown_dimensions)
            limitations.append(_reason(
                f"{side}_cost_dimensions_unknown",
                f"{'我方' if side == 'our' else '外部'}成本未知维度保持 null：{names}",
                f"Unknown {side} cost dimensions remain null: {names}",
            ))
        if cost_envelope.not_comparable_dimensions:
            names = ", ".join(cost_envelope.not_comparable_dimensions)
            limitations.append(_reason(
                f"{side}_cost_dimensions_not_comparable",
                f"{'我方' if side == 'our' else '外部'}成本口径不可比较：{names}",
                f"{side} cost dimensions are not comparable: {names}",
            ))

    independent_claim = bool(
        protocol_mode == "fresh_independent"
        and refs
        and our_result.independently_scored
        and external_result.independently_scored
        and our_result.independent_run
        and external_result.independent_run
    )
    return QualityOutcome(
        schema_version="044-quality-outcome@1",
        quality_id=f"qual_{pair.pair_id}",
        pair_id=pair.pair_id,
        protocol_mode=protocol_mode,
        our_scorecard=our_result.scorecard,
        external_scorecard=external_result.scorecard,
        dimensions=dimensions,
        comparison=comparison,
        difference_kind=difference_kind,
        adjudication_refs=refs,
        independent_quality_claim=independent_claim,
        limitations=_deduplicate_limitations(limitations),
    )


def compare_attempts(
    attempts: Iterable[PairedAttempt],
    *,
    protocol_mode: ProtocolMode = "non_independent_regression",
    assessments: Mapping[str, Mapping[str, Any]] | None = None,
    adjudication_refs: Iterable[str] | Mapping[str, Iterable[str]] = (),
) -> list[QualityOutcome]:
    """Evaluate pairs without sharing adjudication data between the two arms.

    ``assessments[pair_id]`` may contain ``our``, ``external`` and optional
    ``adjudication_refs``.  Each side defaults only to its own explicit
    ``AnswerArtifact.structured_facets.quality`` packet.
    """

    results: list[QualityOutcome] = []
    for pair in attempts:
        entry = dict((assessments or {}).get(pair.pair_id) or {})
        if isinstance(adjudication_refs, Mapping):
            refs = adjudication_refs.get(pair.pair_id, ())
        else:
            refs = adjudication_refs
        refs = entry.get("adjudication_refs", refs)
        results.append(evaluate_pair(
            pair,
            our=entry.get("our"),
            external=entry.get("external"),
            protocol_mode=protocol_mode,
            adjudication_refs=refs,
            our_score_options=entry.get("our_score_options"),
            external_score_options=entry.get("external_score_options"),
        ))
    return results


def evaluate_run(run: Any, **kwargs: Any) -> list[QualityOutcome]:
    """BenchmarkRun-shaped convenience wrapper; no runner/CLI dependency."""

    return compare_attempts(run.attempts, protocol_mode=run.protocol_mode, **kwargs)


def summarize_costs(attempts: Iterable[PairedAttempt]) -> dict[str, Any]:
    """Aggregate paired costs through 043 while retaining null/unknown facts."""

    pairs = list(attempts)
    return {
        "our": aggregate_costs(pair.our_cost.model_dump(mode="python") for pair in pairs),
        "external": aggregate_costs(pair.external_cost.model_dump(mode="python") for pair in pairs),
        "our_not_comparable_dimensions": sorted({
            name for pair in pairs for name in pair.our_cost.not_comparable_dimensions
        }),
        "external_not_comparable_dimensions": sorted({
            name for pair in pairs for name in pair.external_cost.not_comparable_dimensions
        }),
        "unknown_is_null_not_zero": True,
    }


def _metadata(
    outcomes: list[QualityOutcome],
    source_groups: Mapping[str, str] | Iterable[Mapping[str, Any]] | None,
    pair_metadata: Mapping[str, Mapping[str, Any]] | None,
) -> dict[str, dict[str, Any]]:
    metadata = {pair_id: dict(value) for pair_id, value in (pair_metadata or {}).items()}
    if isinstance(source_groups, Mapping):
        for pair_id, group in source_groups.items():
            row = metadata.setdefault(pair_id, {})
            if row.get("source_group_id") not in {None, group}:
                raise ValueError(f"conflicting source_group_id for {pair_id}")
            row["source_group_id"] = group
    elif source_groups is not None:
        for row in source_groups:
            pair_id = row.get("pair_id")
            if not pair_id:
                raise ValueError("source group rows require pair_id")
            target = metadata.setdefault(pair_id, {})
            for key, value in row.items():
                if key in target and target[key] != value:
                    raise ValueError(f"conflicting {key} for {pair_id}")
                target[key] = value
    result: dict[str, dict[str, Any]] = {}
    for outcome in outcomes:
        row = dict(metadata.get(outcome.pair_id) or {})
        source = row.get("source", {})
        group = row.get("source_group_id") or source.get("source_group_id")
        if not isinstance(group, str) or not group:
            raise ValueError(f"{outcome.pair_id} requires source_group_id for clustered summary")
        row["source_group_id"] = group
        row.setdefault("case_id", outcome.pair_id)
        row.setdefault("attempt_index", 1)
        row.setdefault("task_type", "paired_quality")
        result[outcome.pair_id] = row
    return result


def summarize_quality(
    outcomes: Iterable[QualityOutcome],
    *,
    source_groups: Mapping[str, str] | Iterable[Mapping[str, Any]] | None = None,
    pair_metadata: Mapping[str, Mapping[str, Any]] | None = None,
    bootstrap_replicates: int = DEFAULT_REPLICATES,
    bootstrap_seed: int = DEFAULT_SEED,
) -> dict[str, Any]:
    """Summarize by whole source clusters using the 043 paired bootstrap.

    Fresh and regression outcomes must be summarized separately.  A formal
    advantage conclusion additionally needs independent per-pair claims, all
    five comparable dimensions, at least two source groups, and a delta interval
    that does not include zero.  Otherwise the result is explicitly provisional.
    """

    rows = list(outcomes)
    protocols = {row.protocol_mode for row in rows}
    if len(protocols) > 1:
        raise ValueError("fresh and regression quality outcomes must be summarized separately")
    protocol = next(iter(protocols), "non_independent_regression")
    metadata = _metadata(rows, source_groups, pair_metadata)
    limitations: list[LocalizedReason] = []
    if protocol == "non_independent_regression":
        limitations.append(_reason(
            "non_independent_regression_summary",
            "回归汇总只能作为观察，不支持独立准确率或优势声明",
            "A regression summary is observational only and supports no independent accuracy or advantage claim",
        ))

    comparison_counts = Counter(row.comparison for row in rows)
    source_counts: dict[str, list[QualityOutcome]] = defaultdict(list)
    for row in rows:
        source_counts[metadata[row.pair_id]["source_group_id"]].append(row)
    per_source = [
        {
            "source_group_id": group,
            "pair_count": len(group_rows),
            "our_strict_successes": sum(row.our_scorecard.strict_success for row in group_rows),
            "external_strict_successes": sum(row.external_scorecard.strict_success for row in group_rows),
            "comparison_counts": dict(Counter(row.comparison for row in group_rows)),
        }
        for group, group_rows in sorted(source_counts.items())
    ]

    cluster = None
    if rows:
        bootstrap_rows = []
        for row in rows:
            meta = metadata[row.pair_id]
            for side, card in (("our", row.our_scorecard), ("external", row.external_scorecard)):
                bootstrap_rows.append({
                    "case_id": meta["case_id"],
                    "arm_id": side,
                    "attempt_index": meta["attempt_index"],
                    "comparison_group_id": "044-quality",
                    "strict_success": card.strict_success,
                    "source_group_id": meta["source_group_id"],
                    "task_type": meta["task_type"],
                    "outcome_id": f"{row.quality_id}_{side}",
                })
        cluster = paired_cluster_bootstrap(
            bootstrap_rows,
            unified_arm_id="our",
            baseline_arm_ids=("external",),
            task_types=tuple(sorted({metadata[row.pair_id]["task_type"] for row in rows})),
            replicates=bootstrap_replicates,
            seed=bootstrap_seed,
        )

    if any(not row.independent_quality_claim for row in rows):
        limitations.append(_reason(
            "independent_pair_evidence_incomplete",
            "至少一个配对缺少独立协议、评分或裁决依据",
            "At least one pair lacks independent protocol, scoring or adjudication evidence",
        ))
    dimensions_complete = all(
        getattr(row.dimensions, name).status == "comparable"
        for row in rows
        for name in ("semantic", "time", "measurement", "evidence", "cost")
    )
    if rows and not dimensions_complete:
        limitations.append(_reason(
            "quality_dimensions_incomplete",
            "语义、时间、测量、证据或成本仍有未知/不可比较项",
            "Semantic, time, measurement, evidence or cost dimensions remain unknown or not comparable",
        ))
    if len(source_counts) < 2:
        limitations.append(_reason(
            "insufficient_source_groups",
            "少于两个独立源组，无法估计跨源变化；结论保持 provisional",
            "Fewer than two source groups cannot establish cross-source variability; the conclusion remains provisional",
        ))
    interval = (cluster or {}).get("delta_confidence_interval") or {}
    low, high = interval.get("low"), interval.get("high")
    if rows and (low is None or high is None):
        limitations.append(_reason(
            "source_cluster_interval_unavailable",
            "按源组聚类的统计区间不可用",
            "The source-cluster statistical interval is unavailable",
        ))
    elif low is not None and high is not None and low <= 0 <= high:
        limitations.append(_reason(
            "interval_includes_no_difference",
            "逐对差值区间包含零，不支持单方优势结论",
            "The paired delta interval includes zero, so no single-side advantage is supported",
        ))

    independent_summary = bool(
        rows
        and protocol == "fresh_independent"
        and all(row.independent_quality_claim for row in rows)
        and dimensions_complete
        and len(source_counts) >= 2
        and low is not None
        and high is not None
        and not (low <= 0 <= high)
    )
    conclusion = None
    if independent_summary:
        conclusion = "our_win" if low > 0 else "external_win"
    pair_count = len(rows)
    return {
        "protocol_mode": protocol,
        "independent_unit": "source_group_id",
        "attempts_are_independent_samples": False,
        "pair_count": pair_count,
        "source_group_count": len(source_counts),
        "comparison_counts": dict(comparison_counts),
        "comparison_rates": {
            name: safe_ratio(comparison_counts.get(name, 0), pair_count)
            for name in ("our_win", "external_win", "tie", "both_correct", "both_wrong", "undecidable")
        },
        "our_strict_success_rate": safe_ratio(sum(row.our_scorecard.strict_success for row in rows), pair_count),
        "external_strict_success_rate": safe_ratio(sum(row.external_scorecard.strict_success for row in rows), pair_count),
        "per_source_group": per_source,
        "source_cluster_bootstrap": cluster,
        "provisional": not independent_summary,
        "independent_quality_claim": independent_summary,
        "quality_conclusion": conclusion,
        "limitations": [
            item.model_dump(mode="json")
            for item in _deduplicate_limitations(limitations)
        ],
    }


# Public aliases for offline callers; all route to the same implementation.
compare_quality = evaluate_pair
evaluate_quality = evaluate_pair
quality_from_run = evaluate_run
quality_summary = summarize_quality
cost_dimensions = compare_cost_dimensions


__all__ = [
    "adapt_score_input",
    "compare_attempts",
    "compare_cost_dimensions",
    "compare_quality",
    "cost_dimensions",
    "evaluate_pair",
    "evaluate_quality",
    "evaluate_run",
    "quality_from_run",
    "quality_summary",
    "score_side",
    "summarize_costs",
    "summarize_quality",
]
