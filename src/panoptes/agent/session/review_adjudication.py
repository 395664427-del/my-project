"""043 T112 candidate review, Claim adjudication and instance lineage.

The regular path delegates actual multimodal review to :mod:`session.verify`
and strict scoring to :mod:`eval.investigation.review`; it does not create a
second reviewer Agent or a second verdict engine.  A no-verifier baseline only
leaves the content layer ``not_performed``: formal, reasoning and independence
facts still participate in the same strict gate.

The small annotation-adjudication API at the end preserves the protocol's
accept_a/accept_b/relabel/rebind/merge/split/mark_unknown actions and every
original-instance -> final-gold mapping.  Unreviewed work never becomes final
gold or strict success.  Claim corrections are appended with revision, reason,
basis evidence and reopen directives rather than overwriting history.
"""
from __future__ import annotations

import copy
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from ...eval.investigation.review import (
    ContentReviewRecord,
    StrictReviewGate,
    classify_review_independence,
    gate_strict_success,
)
from ...eval.investigation.score import ScoreInput, classify_outcome, false_confidence
from ...evidence.graph import Claim
from .contracts import LocalizedText, Reason, SessionContractModel
from .verify import (
    ProducerIdentity,
    ReviewerIdentity,
    SessionVerificationResult,
    VerificationReopen,
    apply_verification,
    verify_claim,
)

REVIEW_ASPECTS = ("occurrence", "process", "completion", "outcome")
ADJUDICATION_ACTIONS = (
    "accept_a",
    "accept_b",
    "relabel",
    "rebind",
    "merge",
    "split",
    "mark_unknown",
)
ReviewAspect = Literal["occurrence", "process", "completion", "outcome", "boundary", "actor", "negative"]
AdjudicationAction = Literal[
    "accept_a", "accept_b", "relabel", "rebind", "merge", "split", "mark_unknown",
]


class ReviewAdjudicationError(ValueError):
    """A stable fail-closed adjudication contract violation."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class ReviewCandidate:
    """Triage inputs; flags select work but never assert a successful review."""

    claim: Claim | Mapping[str, Any]
    score: ScoreInput | Mapping[str, Any]
    adversarial: bool = False
    strict_success_candidate: bool = False
    suspected_false_confidence: bool = False
    required_aspects: tuple[ReviewAspect, ...] = ()

    def score_input(self) -> ScoreInput:
        return self.score if isinstance(self.score, ScoreInput) else ScoreInput.model_validate(self.score)

    def requires_review(self) -> bool:
        score = self.score_input()
        strict_candidate = self.strict_success_candidate or classify_outcome(score).strict_success
        adversarial_non_abstain = (
            self.adversarial
            and score.final_decision not in {"abstain", "failed", "cancelled"}
        )
        suspected = self.suspected_false_confidence or false_confidence(score)
        return bool(strict_candidate or adversarial_non_abstain or suspected)

    def selection_reasons(self) -> tuple[str, ...]:
        score = self.score_input()
        reasons: list[str] = []
        if self.strict_success_candidate or classify_outcome(score).strict_success:
            reasons.append("strict_success_candidate")
        if self.adversarial and score.final_decision not in {"abstain", "failed", "cancelled"}:
            reasons.append("adversarial_non_abstain")
        if self.suspected_false_confidence or false_confidence(score):
            reasons.append("suspected_false_confidence")
        return tuple(reasons)


def select_review_candidates(candidates: Iterable[ReviewCandidate]) -> tuple[ReviewCandidate, ...]:
    """Select strict-success, adversarial non-abstain and false-confidence work."""

    return tuple(candidate for candidate in candidates if candidate.requires_review())


def _at(value: datetime | str) -> datetime:
    result = datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) else value
    if result.tzinfo is None:
        raise ReviewAdjudicationError("checked_at_must_be_timezone_aware")
    return result


def _verdict(value: bool | None) -> Literal["supported", "unsupported", "undecidable"]:
    if value is True:
        return "supported"
    if value is False:
        return "unsupported"
    return "undecidable"


def _reopen(
    *,
    question_id: str,
    aspect: str,
    layer: Literal["formal", "content", "reasoning", "independent"],
    code: str,
    evidence_ids: Iterable[str],
) -> VerificationReopen:
    text = {
        "reasoning_unsupported": (
            "推理门不支持该正文结论；必须保留改判依据并重查。",
            "The reasoning gate does not support the body Claim; preserve the basis and reopen investigation.",
        ),
        "reasoning_undecidable": (
            "推理门无法判定该结论，不能按通过处理。",
            "The reasoning gate cannot decide this Claim; it cannot be treated as passed.",
        ),
        "not_independent": (
            "复核者与原回答不满足独立证据要求。",
            "The reviewer and original answer do not satisfy independent-evidence requirements.",
        ),
    }[code]
    return VerificationReopen(
        question_id=question_id,
        aspect=aspect,
        layer=layer,
        code=code,
        reason=Reason(
            code=code,
            text=LocalizedText(zh=text[0], en=text[1]),
            evidence_ids=tuple(dict.fromkeys(str(item) for item in evidence_ids)),
        ),
        required_evidence_ids=tuple(dict.fromkeys(str(item) for item in evidence_ids)),
    )


def _assert_required_aspects(candidate: ReviewCandidate, record: ContentReviewRecord) -> None:
    actual = {aspect.aspect for aspect in record.aspects}
    missing = set(candidate.required_aspects) - actual
    if missing:
        raise ReviewAdjudicationError("required_review_aspect_missing:" + ",".join(sorted(missing)))


@dataclass(frozen=True)
class ClaimAdjudicationResult:
    """Review record, optional appended Claim head, and the existing strict gate."""

    candidate: ReviewCandidate
    verification: SessionVerificationResult
    revised_claim: Claim | None
    strict_gate: StrictReviewGate
    reviewer_version: Mapping[str, str]
    mode: Literal["independent_content_review", "no_verifier"]
    selection_reasons: tuple[str, ...]

    @property
    def reopens(self) -> tuple[VerificationReopen, ...]:
        return self.verification.reopens

    @property
    def reopen_directives(self) -> tuple[Any, ...]:
        return tuple(item.to_stop_directive() for item in self.reopens)

    @property
    def unreviewed(self) -> bool:
        return self.strict_gate.report_status == "INCOMPLETE"

    @property
    def body_eligible(self) -> bool:
        return bool(self.revised_claim is not None and self.revised_claim.body_eligible)

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "selection_reasons": list(self.selection_reasons),
            "verification": self.verification.record,
            "reviewer_version": dict(self.reviewer_version),
            "revised_claim": (
                self.revised_claim.model_dump(mode="json") if self.revised_claim is not None else None
            ),
            "reopens": [item.model_dump(mode="json") for item in self.reopens],
            "strict_gate": self.strict_gate.model_dump(mode="json"),
            "unreviewed": self.unreviewed,
            "body_eligible": self.body_eligible,
        }


def _reviewer_version(reviewer: ReviewerIdentity, record: ContentReviewRecord) -> dict[str, Any]:
    return {
        "reviewer_id": reviewer.reviewer_id,
        "provider_id": reviewer.provider_id,
        "model_id": reviewer.model_id,
        "model_status": "declared" if reviewer.model_id else "not_applicable",
        "prompt_version": reviewer.prompt_id,
        "method_id": reviewer.method_id,
        "verification_version": record.content.version,
    }


def _resolve_independent_required(
    claim: Claim | Mapping[str, Any],
    explicit: bool | None,
) -> bool:
    if explicit is not None:
        return bool(explicit)
    policy = (
        claim.get("evidence_policy") if isinstance(claim, Mapping)
        else getattr(claim, "evidence_policy", None)
    )
    if isinstance(policy, Mapping) and "independent_verification_required" in policy:
        return bool(policy["independent_verification_required"])
    if policy is not None and hasattr(policy, "independent_verification_required"):
        return bool(policy.independent_verification_required)
    return True


def adjudicate_candidate(
    candidate: ReviewCandidate,
    *,
    tenant_id: str,
    user_id: str,
    evidence_resolver: Any,
    producer: ProducerIdentity | Mapping[str, Any],
    reviewer: ReviewerIdentity | Mapping[str, Any],
    judge: Any,
    checked_at: datetime | str,
    action: Any = None,
    segment: Any = None,
    segmentation: Any = None,
    boundary_refinements: Iterable[Any] = (),
    citations: Iterable[Any] = (),
    citation_results: Iterable[Any] | None = None,
    citation_resolver: Any = None,
    expected_media_hashes: Mapping[str, str] | None = None,
    aspect_questions: Mapping[str, str] | None = None,
    independent_required: bool | None = None,
) -> ClaimAdjudicationResult:
    """Independently review one selected candidate and append any correction."""

    if not candidate.requires_review():
        raise ReviewAdjudicationError("candidate_does_not_require_review")
    checked = _at(checked_at)
    ind_required = _resolve_independent_required(candidate.claim, independent_required)
    reviewer_identity = reviewer if isinstance(reviewer, ReviewerIdentity) else ReviewerIdentity.model_validate(reviewer)
    result = verify_claim(
        candidate.claim,
        tenant_id=tenant_id,
        user_id=user_id,
        evidence_resolver=evidence_resolver,
        producer=producer,
        reviewer=reviewer_identity,
        judge=judge,
        action=action,
        segment=segment,
        segmentation=segmentation,
        boundary_refinements=boundary_refinements,
        citations=citations,
        citation_results=citation_results,
        citation_resolver=citation_resolver,
        expected_media_hashes=expected_media_hashes,
        aspect_questions=aspect_questions,
        independent_required=ind_required,
        checked_at=checked,
    )
    _assert_required_aspects(candidate, result.evaluation)
    performed = all(
        getattr(result.evaluation, layer).execution_status == "performed"
        for layer in ("formal", "content", "reasoning", "independent")
    )
    revised = apply_verification(candidate.claim, result) if performed else None
    strict = gate_strict_success(
        candidate.score_input(),
        result.evaluation,
        content_required=True,
        independent_required=ind_required,
    )
    return ClaimAdjudicationResult(
        candidate=candidate,
        verification=result,
        revised_claim=revised,
        strict_gate=strict,
        reviewer_version=_reviewer_version(reviewer_identity, result.evaluation),
        mode="independent_content_review",
        selection_reasons=candidate.selection_reasons(),
    )


def _no_verifier_result(
    candidate: ReviewCandidate,
    result: SessionVerificationResult,
    producer: ProducerIdentity,
    reviewer: ReviewerIdentity,
    *,
    independent_required: bool = True,
) -> SessionVerificationResult:
    """Disable only content; retain formal/reasoning/independent review facts."""

    score = candidate.score_input()
    record = result.evaluation
    reviewer_context = reviewer.as_eval_context()
    independence = classify_review_independence(producer.as_eval_context(), reviewer_context)
    reasoning_verdict = _verdict(score.reasoning_valid)
    reasoning_reopens = [item for item in result.reopens if item.layer == "reasoning"]
    if reasoning_reopens and reasoning_verdict != "unsupported":
        reasoning_verdict = (
            "undecidable"
            if any("undecidable" in item.code for item in reasoning_reopens)
            else "unsupported"
        )
    common = {
        "method": record.formal.method,
        "version": record.formal.version,
        "reviewer": reviewer_context,
        "checked_at": record.as_of,
        "independence": independence,
    }
    reasoning = record.reasoning.model_copy(update={
        "execution_status": "performed",
        "verdict": reasoning_verdict,
        "evidence_ids": list(record.formal.evidence_ids),
        "reads": list(record.formal.reads),
        **common,
    })
    independent = record.independent.model_copy(update={
        "execution_status": "performed",
        "verdict": "supported" if independence.status == "independent" else "unsupported",
        "evidence_ids": list(record.formal.evidence_ids),
        "reads": list(record.formal.reads),
        **common,
    })
    aspects = []
    for aspect in record.aspects:
        aspect_reasoning = aspect.reasoning.model_copy(update={
            "execution_status": "performed",
            "verdict": reasoning_verdict,
            "evidence_ids": list(aspect.required_evidence_ids),
            "reads": [
                read for read in record.formal.reads if read.evidence_id in aspect.required_evidence_ids
            ],
            **common,
        })
        aspects.append(aspect.model_copy(update={"reasoning": aspect_reasoning}))
    record = record.model_copy(update={
        "reasoning": reasoning,
        "independent": independent,
        "aspects": aspects,
        "evidence_supports_claim": None,
        "body_eligible": False,
        "after_status": str(candidate.claim.status if isinstance(candidate.claim, Claim)
                            else candidate.claim.get("status", "unreviewed")),
        "correction": None,
        # Content is deliberately absent in this arm; this remains visible and
        # cannot be misread as a normal complete content-review report.
        "report_complete": False,
    })
    reopens = tuple(
        item for item in result.reopens
        if item.layer in {"formal", "reasoning", "independent"} and item.code != "reviewer_unavailable"
    )
    rows = list(reopens)
    question_id = next(
        (item.question_id for item in result.reopens if item.question_id),
        "q_occurrence",
    )
    if reasoning_verdict != "supported" and not any(item.layer == "reasoning" for item in rows):
        code = "reasoning_unsupported" if reasoning_verdict == "unsupported" else "reasoning_undecidable"
        rows.append(_reopen(
            question_id=question_id,
            aspect="occurrence",
            layer="reasoning",
            code=code,
            evidence_ids=record.formal.evidence_ids,
        ))
    if independent_required and independence.status != "independent" and not any(
        item.code == "not_independent" for item in rows
    ):
        rows.append(_reopen(
            question_id=question_id,
            aspect="independence",
            layer="independent",
            code="not_independent",
            evidence_ids=record.formal.evidence_ids,
        ))
    if rows:
        # This is an actual formal/reasoning/independence rejection, not merely
        # the deliberately disabled content layer.  The appended head must not
        # retain a body-eligible/suspected status.
        record = record.model_copy(update={"after_status": "unreviewed"})
    return SessionVerificationResult(
        evaluation=record,
        producer=result.producer,
        reviewer=result.reviewer,
        reopens=tuple(rows),
        judge_verdicts=result.judge_verdicts,
    )


def adjudicate_candidate_no_verifier(
    candidate: ReviewCandidate,
    *,
    tenant_id: str,
    user_id: str,
    evidence_resolver: Any,
    producer: ProducerIdentity | Mapping[str, Any],
    reviewer: ReviewerIdentity | Mapping[str, Any],
    checked_at: datetime | str,
    action: Any = None,
    segment: Any = None,
    segmentation: Any = None,
    boundary_refinements: Iterable[Any] = (),
    citations: Iterable[Any] = (),
    citation_results: Iterable[Any] | None = None,
    citation_resolver: Any = None,
    expected_media_hashes: Mapping[str, str] | None = None,
    aspect_questions: Mapping[str, str] | None = None,
    independent_required: bool | None = None,
) -> ClaimAdjudicationResult:
    """Run the no-verifier ablation without disabling formal/reasoning gates."""

    if not candidate.requires_review():
        raise ReviewAdjudicationError("candidate_does_not_require_review")
    ind_required = _resolve_independent_required(candidate.claim, independent_required)
    producer_identity = producer if isinstance(producer, ProducerIdentity) else ProducerIdentity.model_validate(producer)
    reviewer_identity = reviewer if isinstance(reviewer, ReviewerIdentity) else ReviewerIdentity.model_validate(reviewer)
    base = verify_claim(
        candidate.claim,
        tenant_id=tenant_id,
        user_id=user_id,
        evidence_resolver=evidence_resolver,
        producer=producer_identity,
        reviewer=reviewer_identity,
        judge=None,
        action=action,
        segment=segment,
        segmentation=segmentation,
        boundary_refinements=boundary_refinements,
        citations=citations,
        citation_results=citation_results,
        citation_resolver=citation_resolver,
        expected_media_hashes=expected_media_hashes,
        aspect_questions=aspect_questions,
        independent_required=ind_required,
        checked_at=_at(checked_at),
    )
    result = _no_verifier_result(
        candidate,
        base,
        producer_identity,
        reviewer_identity,
        independent_required=ind_required,
    )
    _assert_required_aspects(candidate, result.evaluation)
    # Only an actual formal/reasoning/independence rejection creates a revision.
    # Merely switching off content review does not fabricate a content correction.
    revised = apply_verification(candidate.claim, result) if result.reopens else None
    strict = gate_strict_success(
        candidate.score_input(),
        result.evaluation,
        content_required=False,
        independent_required=ind_required,
    )
    return ClaimAdjudicationResult(
        candidate=candidate,
        verification=result,
        revised_claim=revised,
        strict_gate=strict,
        reviewer_version=_reviewer_version(reviewer_identity, result.evaluation),
        mode="no_verifier",
        selection_reasons=candidate.selection_reasons(),
    )


# ---------------------------------------------------------------------------
# Independent annotation adjudication and original-instance lineage
# ---------------------------------------------------------------------------
class InstanceRef(SessionContractModel):
    annotation_id: str
    instance_id: str


class AnnotationInstance(SessionContractModel):
    instance_id: str
    payload: dict[str, Any] = {}


class AnnotationSet(SessionContractModel):
    annotation_id: str
    annotator_id: str
    instances: tuple[AnnotationInstance, ...]

    def refs(self) -> tuple[InstanceRef, ...]:
        return tuple(
            InstanceRef(annotation_id=self.annotation_id, instance_id=item.instance_id)
            for item in self.instances
        )


class InstanceMapping(SessionContractModel):
    """One mapping; empty final ids explicitly mean not accepted into final gold."""

    sources: tuple[InstanceRef, ...]
    final_instance_ids: tuple[str, ...] = ()


class AnnotationAdjudicationInput(SessionContractModel):
    case_id: str
    revision: int
    annotations: tuple[AnnotationSet, AnnotationSet]
    action: AdjudicationAction
    mappings: tuple[InstanceMapping, ...]
    reviewer: ReviewerIdentity
    reason: LocalizedText
    basis_evidence_ids: tuple[str, ...]
    reopen_question_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class InstanceAdjudicationResult:
    case_id: str
    revision: int
    action: str | None
    annotations: tuple[AnnotationSet, ...]
    mappings: tuple[InstanceMapping, ...]
    reviewer: ReviewerIdentity | None
    reason: LocalizedText
    basis_evidence_ids: tuple[str, ...]
    reopen_question_ids: tuple[str, ...]
    status: Literal["complete", "unreviewed"]
    final_instance_ids: tuple[str, ...]

    @property
    def gold_complete(self) -> bool:
        return self.status == "complete" and not self.reopen_question_ids

    @property
    def report_status(self) -> str:
        return "COMPLETE" if self.gold_complete else "INCOMPLETE"

    def to_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "revision": self.revision,
            "action": self.action,
            "original_annotations": [item.model_dump(mode="json") for item in self.annotations],
            "instance_mappings": [item.model_dump(mode="json") for item in self.mappings],
            "reviewer": self.reviewer.model_dump(mode="json") if self.reviewer is not None else None,
            "reviewer_version": self.reviewer.prompt_id if self.reviewer is not None else None,
            "reason": self.reason.model_dump(mode="json"),
            "basis_evidence_ids": list(self.basis_evidence_ids),
            "reopen_question_ids": list(self.reopen_question_ids),
            "status": self.status,
            "report_status": self.report_status,
            "gold_complete": self.gold_complete,
            "final_instance_ids": list(self.final_instance_ids),
        }


def build_adjudication_input(**values: Any) -> AnnotationAdjudicationInput:
    """Typed constructor alias for callers building an adjudication packet."""

    return AnnotationAdjudicationInput.model_validate(values)


def _validate_action(request: AnnotationAdjudicationInput) -> None:
    annotations = {item.annotation_id: item for item in request.annotations}
    if len(annotations) != 2:
        raise ReviewAdjudicationError("two_original_annotations_required")
    if len({item.annotator_id for item in request.annotations}) != 2:
        raise ReviewAdjudicationError("independent_annotators_required")
    reviewer = request.reviewer
    if reviewer.kind != "human" or reviewer.basis != "human_review":
        raise ReviewAdjudicationError("independent_human_adjudicator_required")
    if reviewer.reviewer_id in {item.annotator_id for item in request.annotations}:
        raise ReviewAdjudicationError("adjudicator_must_be_third_person")
    if not request.basis_evidence_ids:
        raise ReviewAdjudicationError("adjudication_basis_required")

    original = [ref for item in request.annotations for ref in item.refs()]
    original_keys = [(ref.annotation_id, ref.instance_id) for ref in original]
    if len(set(original_keys)) != len(original_keys):
        raise ReviewAdjudicationError("duplicate_original_instance")
    sources = [ref for mapping in request.mappings for ref in mapping.sources]
    source_keys = [(ref.annotation_id, ref.instance_id) for ref in sources]
    if len(set(source_keys)) != len(source_keys) or set(source_keys) != set(original_keys):
        raise ReviewAdjudicationError("original_instance_mapping_incomplete")
    if any(ref.annotation_id not in annotations for ref in sources):
        raise ReviewAdjudicationError("unknown_source_annotation")
    final_ids = [item for mapping in request.mappings for item in mapping.final_instance_ids]
    if len(set(final_ids)) != len(final_ids):
        raise ReviewAdjudicationError("duplicate_final_instance_id")

    action = request.action
    if action in {"accept_a", "accept_b"}:
        accepted_id = request.annotations[0 if action == "accept_a" else 1].annotation_id
        for mapping in request.mappings:
            if len(mapping.sources) != 1 or len(mapping.final_instance_ids) > 1:
                raise ReviewAdjudicationError("accept_action_requires_one_to_one_mapping")
            accepted = mapping.sources[0].annotation_id == accepted_id
            if accepted and len(mapping.final_instance_ids) != 1:
                raise ReviewAdjudicationError("accepted_instance_missing_final_id")
            if not accepted and mapping.final_instance_ids:
                raise ReviewAdjudicationError("rejected_annotation_cannot_enter_final_gold")
    elif action in {"relabel", "rebind"}:
        if any(len(mapping.sources) != 1 or len(mapping.final_instance_ids) != 1
               for mapping in request.mappings):
            raise ReviewAdjudicationError("one_to_one_instance_mapping_required")
    elif action == "merge":
        if not any(len(mapping.sources) >= 2 and len(mapping.final_instance_ids) == 1
                   for mapping in request.mappings):
            raise ReviewAdjudicationError("merge_requires_multi_source_mapping")
        if any(len(mapping.final_instance_ids) != 1 for mapping in request.mappings):
            raise ReviewAdjudicationError("merge_requires_one_final_per_mapping")
    elif action == "split":
        if not any(len(mapping.sources) == 1 and len(mapping.final_instance_ids) >= 2
                   for mapping in request.mappings):
            raise ReviewAdjudicationError("split_requires_one_to_many_mapping")
        if any(len(mapping.sources) != 1 or not mapping.final_instance_ids
               for mapping in request.mappings):
            raise ReviewAdjudicationError("split_requires_nonempty_one_source_mappings")
    elif action == "mark_unknown":
        if any(len(mapping.final_instance_ids) != 1 for mapping in request.mappings):
            raise ReviewAdjudicationError("unknown_requires_explicit_final_marker")
        if any(not item.startswith("unknown_") for item in final_ids):
            raise ReviewAdjudicationError("unknown_requires_explicit_final_marker")


def adjudicate_instances(request: AnnotationAdjudicationInput | Mapping[str, Any]) -> InstanceAdjudicationResult:
    """Adjudicate without deleting dissent or losing original-instance lineage."""

    typed = request if isinstance(request, AnnotationAdjudicationInput) \
        else AnnotationAdjudicationInput.model_validate(request)
    if typed.revision < 1:
        raise ReviewAdjudicationError("invalid_adjudication_revision")
    _validate_action(typed)
    final_ids = tuple(item for mapping in typed.mappings for item in mapping.final_instance_ids)
    status: Literal["complete", "unreviewed"] = "unreviewed" if typed.reopen_question_ids else "complete"
    return InstanceAdjudicationResult(
        case_id=typed.case_id,
        revision=typed.revision,
        action=typed.action,
        annotations=copy.deepcopy(typed.annotations),
        mappings=copy.deepcopy(typed.mappings),
        reviewer=typed.reviewer,
        reason=typed.reason,
        basis_evidence_ids=tuple(dict.fromkeys(typed.basis_evidence_ids)),
        reopen_question_ids=tuple(dict.fromkeys(typed.reopen_question_ids)),
        status=status,
        final_instance_ids=final_ids if status == "complete" else (),
    )


def unreviewed_instance_adjudication(
    *,
    case_id: str,
    revision: int,
    annotations: Iterable[AnnotationSet | Mapping[str, Any]],
    reason: LocalizedText | Mapping[str, str],
    reviewer: ReviewerIdentity | Mapping[str, Any] | None = None,
    reopen_question_ids: Iterable[str] = (),
) -> InstanceAdjudicationResult:
    """Represent pending/failed adjudication; no mappings become final gold."""

    if isinstance(revision, bool) or not isinstance(revision, int) or revision < 1:
        raise ReviewAdjudicationError("invalid_adjudication_revision")
    rows = tuple(item if isinstance(item, AnnotationSet) else AnnotationSet.model_validate(item)
                 for item in annotations)
    reviewer_identity = reviewer if reviewer is None or isinstance(reviewer, ReviewerIdentity) \
        else ReviewerIdentity.model_validate(reviewer)
    reason_text = reason if isinstance(reason, LocalizedText) else LocalizedText.model_validate(reason)
    return InstanceAdjudicationResult(
        case_id=case_id,
        revision=revision,
        action=None,
        annotations=copy.deepcopy(rows),
        mappings=(),
        reviewer=reviewer_identity,
        reason=reason_text,
        basis_evidence_ids=(),
        reopen_question_ids=tuple(dict.fromkeys(reopen_question_ids)),
        status="unreviewed",
        final_instance_ids=(),
    )


__all__ = [
    "ADJUDICATION_ACTIONS",
    "REVIEW_ASPECTS",
    "AdjudicationAction",
    "AnnotationAdjudicationInput",
    "AnnotationInstance",
    "AnnotationSet",
    "ClaimAdjudicationResult",
    "InstanceAdjudicationResult",
    "InstanceMapping",
    "InstanceRef",
    "ReviewAdjudicationError",
    "ReviewAspect",
    "ReviewCandidate",
    "adjudicate_candidate",
    "adjudicate_candidate_no_verifier",
    "adjudicate_instances",
    "build_adjudication_input",
    "select_review_candidates",
    "unreviewed_instance_adjudication",
]
