"""Independent content-support review for 043 evaluation (T030).

A readable citation is only formal/access evidence. Content support additionally
requires actual scoped evidence reads, explicit adjudication and (by default) an
independent reviewer/method/model/sensor. The module is offline: pixels, tracks,
measurements, OCR/ASR artifacts and reviewer decisions are all injected.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any, Iterable, Literal, Mapping, Protocol

from pydantic import AwareDatetime, Field, StrictBool, StrictInt

from .citations import CitationResolution
from .schema import ArtifactRef, ContractModel, LocalizedText
from .score import ScoreInput, Scorecard, classify_outcome

_LOG = logging.getLogger(__name__)

Verdict = Literal["supported", "unsupported", "undecidable"]
Aspect = Literal["occurrence", "process", "completion", "outcome", "boundary", "actor", "negative"]


class ContentEvidenceResolver(Protocol):
    """Scoped raw-evidence read port; no filesystem/DB/model is implied."""

    def read_evidence(
        self, *, tenant_id: str, user_id: str, evidence_id: str
    ) -> Mapping[str, Any] | None: ...


class ProducerContext(ContractModel):
    model_profile_id: str | None
    context_hash: str | None
    method_id: str = Field(min_length=1)
    sensor_id: str | None = None


class ReviewerContext(ContractModel):
    kind: Literal["human", "model", "measurement", "sensor"]
    reviewer_id: str = Field(min_length=1)
    model_profile_id: str | None = None
    context_hash: str | None = None
    method_id: str = Field(min_length=1)
    sensor_id: str | None = None
    basis: Literal[
        "different_method",
        "different_model",
        "different_sensor",
        "human_review",
        "same_model_same_context",
        "not_applicable",
    ]


class EvidenceRead(ContractModel):
    evidence_id: str
    artifact_ref: ArtifactRef
    media_content_sha256: str
    source_id: str
    timestamps: list[float] = Field(default_factory=list)
    content: Any
    read_status: Literal["read"] = "read"


class ReviewAspectInput(ContractModel):
    aspect: Aspect
    required_evidence_ids: list[str] = Field(min_length=1)
    question_id: str


class ContentReviewInput(ContractModel):
    claim: dict[str, Any]
    citation_results: list[CitationResolution]
    aspects: list[ReviewAspectInput]
    original_context: ProducerContext
    reads: list[EvidenceRead]
    read_errors: list[str] = Field(default_factory=list)
    input_complete: StrictBool


class IndependenceAssessment(ContractModel):
    status: Literal["independent", "not_independent", "not_applicable"]
    basis: Literal[
        "different_method",
        "different_model",
        "different_sensor",
        "human_review",
        "same_model_same_context",
        "not_applicable",
    ]
    context_hash: str | None = None


class VerificationLayerResult(ContractModel):
    execution_status: Literal["performed", "not_performed"]
    verdict: Verdict | None
    method: str
    version: str
    evidence_ids: list[str] = Field(default_factory=list)
    reads: list[EvidenceRead] = Field(default_factory=list)
    limitations: list[LocalizedText] = Field(default_factory=list)
    reviewer: ReviewerContext
    checked_at: AwareDatetime | None = None
    independence: IndependenceAssessment


class AspectVerificationResult(ContractModel):
    aspect: Aspect
    required_evidence_ids: list[str]
    formal: VerificationLayerResult
    content: VerificationLayerResult
    reasoning: VerificationLayerResult
    reopen_question_ids: list[str] = Field(default_factory=list)


class ReviewCorrection(ContractModel):
    from_claim_id: str
    from_status: str
    to_status: str
    revision: StrictInt = Field(ge=1)
    reason: LocalizedText
    basis_evidence_ids: list[str] = Field(min_length=1)
    reviewer: ReviewerContext


class ContentReviewRecord(ContractModel):
    verification_id: str
    claim_id: str
    revision: StrictInt = Field(ge=1)
    as_of: AwareDatetime
    formal: VerificationLayerResult
    content: VerificationLayerResult
    reasoning: VerificationLayerResult
    independent: VerificationLayerResult
    aspects: list[AspectVerificationResult]
    citations_accessible: StrictBool
    evidence_supports_claim: StrictBool | None
    body_eligible: StrictBool
    after_status: str
    reopen_question_ids: list[str] = Field(default_factory=list)
    correction: ReviewCorrection | None = None
    report_complete: StrictBool


class StrictReviewGate(ContractModel):
    strict_success: StrictBool
    certification_eligible: StrictBool
    report_status: Literal["COMPLETE", "INCOMPLETE"]
    evidence_supports_claim: StrictBool | None
    scorecard: Scorecard | None = None


def _localized(value: Mapping[str, str] | LocalizedText) -> LocalizedText:
    return value if isinstance(value, LocalizedText) else LocalizedText.model_validate(value)


def _hash_valid(value: Any) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(char in "0123456789abcdefABCDEF" for char in value)


def build_content_review_input(
    *,
    claim: Mapping[str, Any],
    citation_results: Iterable[CitationResolution | Mapping[str, Any]],
    aspects: Iterable[Mapping[str, Any] | ReviewAspectInput],
    original_context: ProducerContext,
    resolver: ContentEvidenceResolver,
    tenant_id: str,
    user_id: str,
) -> ContentReviewInput:
    """Resolve actual evidence payloads and build the reviewer-only input packet."""

    claim_data = dict(claim)
    citations = [
        item if isinstance(item, CitationResolution) else CitationResolution.model_validate(item)
        for item in citation_results
    ]
    aspect_rows = [
        item if isinstance(item, ReviewAspectInput) else ReviewAspectInput.model_validate(item)
        for item in aspects
    ]
    errors: list[str] = []
    citation_ids = list(claim_data.get("citation_ids") or [])
    by_id = {citation.citation_id: citation for citation in citations}
    for citation_id in citation_ids:
        citation = by_id.get(citation_id)
        if citation is None:
            errors.append(f"citation_missing:{citation_id}")
        elif not citation.accessible or citation.claim_id not in {None, claim_data.get("claim_id")}:
            errors.append(f"citation_inaccessible:{citation_id}")
    if not citation_ids:
        errors.append("citation_missing:claim")

    evidence_ids = list(dict.fromkeys([
        *(str(item) for item in claim_data.get("evidence_ids") or []),
        *(evidence_id for aspect in aspect_rows for evidence_id in aspect.required_evidence_ids),
    ]))
    if not evidence_ids:
        errors.append("evidence_missing:claim")
    reads: list[EvidenceRead] = []
    for evidence_id in evidence_ids:
        try:
            record = resolver.read_evidence(
                tenant_id=tenant_id,
                user_id=user_id,
                evidence_id=evidence_id,
            )
        except Exception as exc:  # noqa: BLE001 - 读失败诚实记 evidence_not_found，但必须留痕
            # 051 follow-up: a resolver crash (e.g. a malformed raw payload) used to
            # vanish into evidence_not_found and silently unreview every claim.
            # Log the machine identifiers only — never evidence content (VIII).
            _LOG.warning(
                "content review evidence read failed: evidence_id=%s error=%s: %s",
                evidence_id, type(exc).__name__, exc,
            )
            record = None
        if not isinstance(record, Mapping) or record.get("evidence_id") != evidence_id:
            errors.append(f"evidence_not_found:{evidence_id}")
            continue
        if record.get("tenant_id") != tenant_id or record.get("user_id") != user_id:
            errors.append(f"evidence_not_found:{evidence_id}")
            continue
        artifact_value = record.get("artifact_ref")
        try:
            artifact = ArtifactRef.model_validate(artifact_value)
        except Exception:
            errors.append(f"invalid_evidence_read:{evidence_id}")
            continue
        actual_artifact_hash = record.get("artifact_sha256")
        if actual_artifact_hash is not None and str(actual_artifact_hash).lower() != artifact.sha256.lower():
            errors.append(f"artifact_hash_mismatch:{evidence_id}")
            continue
        if "content" not in record or record.get("content") is None:
            errors.append(f"invalid_evidence_read:{evidence_id}")
            continue
        media_hash = record.get("media_content_sha256")
        if not _hash_valid(media_hash):
            errors.append(f"invalid_evidence_read:{evidence_id}")
            continue
        timestamps = record.get("timestamps") or []
        if not isinstance(timestamps, (list, tuple)):
            errors.append(f"invalid_evidence_read:{evidence_id}")
            continue
        reads.append(
            EvidenceRead(
                evidence_id=evidence_id,
                artifact_ref=artifact,
                media_content_sha256=str(media_hash).lower(),
                source_id=str(record.get("source_id", "")),
                timestamps=[float(value) for value in timestamps],
                content=record["content"],
            )
        )
    complete = not errors and bool(reads) and len(reads) == len(evidence_ids)
    return ContentReviewInput(
        claim=claim_data,
        citation_results=citations,
        aspects=aspect_rows,
        original_context=original_context,
        reads=reads,
        read_errors=list(dict.fromkeys(errors)),
        input_complete=complete,
    )


def classify_review_independence(
    original: ProducerContext,
    reviewer: ReviewerContext,
) -> IndependenceAssessment:
    """Same model *or* same context second answer is never independent."""

    same_model_same_context = (
        reviewer.kind == "model"
        and reviewer.model_profile_id == original.model_profile_id
        and reviewer.context_hash == original.context_hash
    )
    if same_model_same_context or reviewer.basis == "same_model_same_context":
        return IndependenceAssessment(
            status="not_independent",
            basis="same_model_same_context",
            context_hash=reviewer.context_hash,
        )
    if reviewer.kind == "human" and reviewer.basis == "human_review":
        status = "independent"
    elif reviewer.basis == "different_method":
        status = "independent" if reviewer.method_id != original.method_id else "not_independent"
    elif reviewer.basis == "different_sensor":
        status = (
            "independent"
            if reviewer.sensor_id is not None and reviewer.sensor_id != original.sensor_id
            else "not_independent"
        )
    elif reviewer.basis == "different_model":
        status = (
            "independent"
            if reviewer.kind == "model"
            and reviewer.model_profile_id is not None
            and reviewer.model_profile_id != original.model_profile_id
            and reviewer.context_hash is not None
            and original.context_hash is not None
            and reviewer.context_hash != original.context_hash
            else "not_independent"
        )
    else:
        status = "not_independent"
    basis = reviewer.basis if status == "independent" else (
        "same_model_same_context" if reviewer.kind == "model" else "not_applicable"
    )
    return IndependenceAssessment(
        status=status,
        basis=basis,
        context_hash=reviewer.context_hash,
    )


def _layer(
    *,
    performed: bool,
    verdict: Verdict | None,
    method: str,
    version: str,
    evidence_ids: list[str],
    reads: list[EvidenceRead],
    limitations: list[LocalizedText],
    reviewer: ReviewerContext,
    checked_at: datetime | None,
    independence: IndependenceAssessment,
) -> VerificationLayerResult:
    return VerificationLayerResult(
        execution_status="performed" if performed else "not_performed",
        verdict=verdict if performed else None,
        method=method,
        version=version,
        evidence_ids=evidence_ids,
        reads=reads,
        limitations=limitations,
        reviewer=reviewer,
        checked_at=checked_at if performed else None,
        independence=independence,
    )


def _worst(verdicts: Iterable[Verdict]) -> Verdict:
    rows = list(verdicts)
    if "unsupported" in rows:
        return "unsupported"
    if "undecidable" in rows:
        return "undecidable"
    return "supported"


def adjudicate_content_support(
    request: ContentReviewInput,
    *,
    verdict: Verdict,
    reviewer: ReviewerContext,
    method: str,
    version: str,
    reason: Mapping[str, str] | LocalizedText,
    formal_verdict: Verdict = "supported",
    reasoning_verdict: Verdict = "supported",
    limitations: Iterable[Mapping[str, str] | LocalizedText] = (),
    checked_at: str | datetime,
    aspect_verdicts: Mapping[str, Mapping[str, Verdict]] | None = None,
    require_independent: bool = True,
) -> ContentReviewRecord:
    """Record four-layer adjudication without overwriting the prior Claim."""

    if verdict not in {"supported", "unsupported", "undecidable"}:
        raise ValueError("invalid content verdict")
    if formal_verdict not in {"supported", "unsupported", "undecidable"}:
        raise ValueError("invalid formal verdict")
    if reasoning_verdict not in {"supported", "unsupported", "undecidable"}:
        raise ValueError("invalid reasoning verdict")
    checked = datetime.fromisoformat(checked_at.replace("Z", "+00:00")) if isinstance(checked_at, str) else checked_at
    if checked.tzinfo is None:
        raise ValueError("checked_at must be timezone-aware")
    claim = request.claim
    claim_id = str(claim.get("claim_id", ""))
    if not claim_id:
        raise ValueError("claim_id is required")
    evidence_ids = [read.evidence_id for read in request.reads]
    reason_text = _localized(reason)
    limitation_rows = [_localized(item) for item in limitations]
    independence = classify_review_independence(request.original_context, reviewer)
    citations_accessible = not any(
        error.startswith("citation_") for error in request.read_errors
    )

    actual_formal = formal_verdict if citations_accessible else "unsupported"
    actual_content = verdict if request.input_complete else "undecidable"
    aspect_results: list[AspectVerificationResult] = []
    reopen: list[str] = []
    aspect_overrides = aspect_verdicts or {}
    for aspect in request.aspects:
        override = aspect_overrides.get(aspect.aspect, {})
        aspect_formal = override.get("formal", actual_formal)
        aspect_content = override.get("content", actual_content)
        aspect_reasoning = override.get("reasoning", reasoning_verdict)
        aspect_read_ids = [
            read.evidence_id for read in request.reads if read.evidence_id in aspect.required_evidence_ids
        ]
        if len(aspect_read_ids) != len(set(aspect.required_evidence_ids)):
            aspect_content = "undecidable"
        aspect_reads = [read for read in request.reads if read.evidence_id in aspect_read_ids]
        aspect_reopen = [aspect.question_id] if "unsupported" in {aspect_content, aspect_reasoning} else []
        reopen.extend(aspect_reopen)
        common = dict(
            performed=True,
            method=method,
            version=version,
            evidence_ids=aspect_read_ids,
            reads=aspect_reads,
            limitations=limitation_rows,
            reviewer=reviewer,
            checked_at=checked,
            independence=independence,
        )
        aspect_results.append(
            AspectVerificationResult(
                aspect=aspect.aspect,
                required_evidence_ids=list(aspect.required_evidence_ids),
                formal=_layer(verdict=aspect_formal, **common),
                content=_layer(verdict=aspect_content, **common),
                reasoning=_layer(verdict=aspect_reasoning, **common),
                reopen_question_ids=aspect_reopen,
            )
        )
    if aspect_results:
        actual_formal = _worst([aspect.formal.verdict for aspect in aspect_results if aspect.formal.verdict])
        actual_content = _worst([aspect.content.verdict for aspect in aspect_results if aspect.content.verdict])
        actual_reasoning = _worst(
            [aspect.reasoning.verdict for aspect in aspect_results if aspect.reasoning.verdict]
        )
    else:
        actual_reasoning = reasoning_verdict

    common = dict(
        performed=True,
        method=method,
        version=version,
        evidence_ids=evidence_ids,
        reads=list(request.reads),
        limitations=limitation_rows,
        reviewer=reviewer,
        checked_at=checked,
    )
    formal = _layer(verdict=actual_formal, independence=independence, **common)
    content = _layer(verdict=actual_content, independence=independence, **common)
    reasoning = _layer(verdict=actual_reasoning, independence=independence, **common)
    independent = _layer(
        verdict="supported" if independence.status == "independent" else "unsupported",
        independence=independence,
        **common,
    )

    independent_ok = independence.status == "independent" or not require_independent
    body_eligible = bool(
        request.input_complete
        and actual_formal == "supported"
        and actual_content == "supported"
        and actual_reasoning == "supported"
        and independent_ok
        and claim.get("lifecycle_state", "active") == "active"
        and not reopen
    )
    if actual_content == "undecidable":
        evidence_support: bool | None = None
    elif actual_formal != "supported" or actual_content != "supported" or actual_reasoning != "supported":
        # A known unsupported claim remains unsupported even when the reviewer
        # is not independent; independence is a separate verification layer.
        evidence_support = False
    elif not independent_ok:
        evidence_support = None
    else:
        evidence_support = True

    before_status = str(claim.get("status", "unreviewed"))
    if body_eligible:
        after_status = "suspected" if before_status == "unreviewed" else before_status
    else:
        after_status = "unreviewed"
    correction = None
    if after_status != before_status:
        correction = ReviewCorrection(
            from_claim_id=claim_id,
            from_status=before_status,
            to_status=after_status,
            revision=int(claim.get("revision", 1)) + 1,
            reason=reason_text,
            basis_evidence_ids=evidence_ids or [str(item) for item in claim.get("evidence_ids") or []],
            reviewer=reviewer,
        )
    return ContentReviewRecord(
        verification_id=f"ver_{claim_id}_r{int(claim.get('revision', 1))}",
        claim_id=claim_id,
        revision=int(claim.get("revision", 1)),
        as_of=checked,
        formal=formal,
        content=content,
        reasoning=reasoning,
        independent=independent,
        aspects=aspect_results,
        citations_accessible=citations_accessible,
        evidence_supports_claim=evidence_support,
        body_eligible=body_eligible,
        after_status=after_status,
        reopen_question_ids=list(dict.fromkeys(reopen)),
        correction=correction,
        report_complete=evidence_support is not None,
    )


def unreviewed_content_review(
    request: ContentReviewInput,
    *,
    method: str,
    version: str,
    reviewer: ReviewerContext | None = None,
    as_of: str | datetime | None = None,
) -> ContentReviewRecord:
    """Represent not-performed review honestly; it is not unsupported content."""

    checked = (
        datetime.fromisoformat(as_of.replace("Z", "+00:00"))
        if isinstance(as_of, str)
        else as_of or datetime.now(UTC)
    )
    if checked.tzinfo is None:
        raise ValueError("as_of must be timezone-aware")
    reviewer = reviewer or ReviewerContext(
        kind="human",
        reviewer_id="unassigned",
        method_id=method,
        basis="not_applicable",
    )
    claim = request.claim
    claim_id = str(claim.get("claim_id", ""))
    independence = IndependenceAssessment(status="not_applicable", basis="not_applicable")
    citations_accessible = not any(error.startswith("citation_") for error in request.read_errors)
    formal = _layer(
        performed=True,
        verdict="supported" if citations_accessible else "unsupported",
        method=method,
        version=version,
        evidence_ids=[read.evidence_id for read in request.reads],
        reads=list(request.reads),
        limitations=[],
        reviewer=reviewer,
        checked_at=checked,
        independence=independence,
    )
    pending = _layer(
        performed=False,
        verdict=None,
        method=method,
        version=version,
        evidence_ids=[],
        reads=[],
        limitations=[],
        reviewer=reviewer,
        checked_at=None,
        independence=independence,
    )
    return ContentReviewRecord(
        verification_id=f"ver_{claim_id}_r{int(claim.get('revision', 1))}_pending",
        claim_id=claim_id,
        revision=int(claim.get("revision", 1)),
        as_of=checked,
        formal=formal,
        content=pending,
        reasoning=pending,
        independent=pending,
        aspects=[],
        citations_accessible=citations_accessible,
        evidence_supports_claim=None,
        body_eligible=False,
        after_status=str(claim.get("status", "unreviewed")),
        report_complete=False,
    )


def gate_strict_success(
    score: ScoreInput | Mapping[str, Any],
    reviews: ContentReviewRecord | Iterable[ContentReviewRecord],
    *,
    content_required: bool = True,
    independent_required: bool = True,
) -> StrictReviewGate:
    """Combine content review with the existing deterministic strict scorer.

    Unknown/unreviewed content yields ``INCOMPLETE`` and no scorecard, never an
    implicit false or a lucky success. ``no_verifier`` can disable only content
    and independent layers; all formal/reasoning/trace/delivery gates remain.
    """

    item = score if isinstance(score, ScoreInput) else ScoreInput.model_validate(score)
    rows = [reviews] if isinstance(reviews, ContentReviewRecord) else list(reviews)
    if content_required:
        if not rows or any(
            not row.report_complete
            or row.evidence_supports_claim is None
            or (
                independent_required
                and row.evidence_supports_claim is not False
                and row.independent.independence.status != "independent"
            )
            for row in rows
        ):
            return StrictReviewGate(
                strict_success=False,
                certification_eligible=False,
                report_status="INCOMPLETE",
                evidence_supports_claim=None,
            )
        support = all(row.evidence_supports_claim is True for row in rows)
        accessible = item.evidence_accessible is not False and all(row.citations_accessible for row in rows)
        item = item.model_copy(
            update={
                "evidence_supports_claim": support,
                "evidence_accessible": accessible,
            }
        )
    elif independent_required:
        if not rows or any(row.independent.independence.status != "independent" for row in rows):
            return StrictReviewGate(
                strict_success=False,
                certification_eligible=False,
                report_status="INCOMPLETE",
                evidence_supports_claim=item.evidence_supports_claim,
            )

    card = classify_outcome(item)
    return StrictReviewGate(
        strict_success=card.strict_success,
        certification_eligible=card.certification_eligible,
        report_status="COMPLETE",
        evidence_supports_claim=item.evidence_supports_claim,
        scorecard=card,
    )


# Runner-friendly descriptive aliases.
build_review_input = build_content_review_input
review_content_support = adjudicate_content_support
strict_review_gate = gate_strict_success


__all__ = [
    "AspectVerificationResult",
    "ContentEvidenceResolver",
    "ContentReviewInput",
    "ContentReviewRecord",
    "EvidenceRead",
    "IndependenceAssessment",
    "ProducerContext",
    "ReviewAspectInput",
    "ReviewCorrection",
    "ReviewerContext",
    "StrictReviewGate",
    "VerificationLayerResult",
    "adjudicate_content_support",
    "build_content_review_input",
    "build_review_input",
    "classify_review_independence",
    "gate_strict_success",
    "review_content_support",
    "strict_review_gate",
    "unreviewed_content_review",
]
