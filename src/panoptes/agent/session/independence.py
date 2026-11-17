"""043 T109 independent-evidence provenance and fail-closed classification.

Independence is a property of *how evidence was produced*, never of how confident
its text sounds.  A model response is not independent from another response by
the same model, even with a new prompt or provider.  Two model responses also
share dependence when their context hash is identical.  A genuinely different
measurement method, a different physical sensor, or human review of actual raw
artifacts can supply independent evidence.

The record under review is the *tested output*, not evidence for itself.  Exact
copies, use of that output as reviewer input evidence, and derivatives of it are
rejected before any model/method/sensor comparison.  Hashes and lineage are
caller-supplied provenance facts; this module deliberately performs no file,
network, database, model, or credential access.

This is a deterministic mechanism library, not a quality score or a claim that
supporting evidence is semantically correct.  Content/formal/reasoning review
remain separate gates.
"""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Annotated, Any, Literal

from pydantic import Field, StringConstraints, model_validator

from .contracts import LocalizedText, NonEmptyStr, Reason, SessionContractModel

Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
ProducerKind = Literal["model", "measurement", "sensor", "human"]
IndependenceBasis = Literal[
    "different_model",
    "different_method",
    "different_sensor",
    "human_review",
    "not_applicable",
]
IndependenceReasonCode = Literal[
    "independent_different_model",
    "independent_different_method",
    "independent_different_sensor",
    "independent_human_review",
    "same_model_same_context",
    "same_model",
    "same_context",
    "same_actor",
    "tested_output_reuse",
    "tested_output_as_input",
    "tested_output_derivative",
    "duplicate_output",
    "duplicate_sensor_source",
    "invalid_evidence",
    "invalid_provenance",
    "no_independent_basis",
]


class EvidenceProvenance(SessionContractModel):
    """Producer identity needed to audit independence.

    ``provider_id`` and ``model_id`` identify deployments/models, while
    ``prompt_hash`` and ``context_hash`` bind the exact prompt and input
    context.  ``provenance_payload()`` also includes non-secret provider/model
    fingerprints.  Provider changes do not disguise a repeated model.
    Non-model producers may omit model/prompt identity, but must still identify
    their method and context.  ``actor_id`` distinguishes human reviewers and
    producer runs; it is not a natural-person identity.
    """

    kind: ProducerKind
    actor_id: NonEmptyStr
    provider_id: NonEmptyStr
    model_id: NonEmptyStr | None = None
    prompt_hash: Sha256 | None = None
    context_hash: Sha256
    method_id: NonEmptyStr
    sensor_id: NonEmptyStr | None = None

    @model_validator(mode="after")
    def _producer_identity_is_complete(self) -> EvidenceProvenance:
        if self.kind == "model" and (self.model_id is None or self.prompt_hash is None):
            raise ValueError("model evidence requires model_id and prompt_hash")
        if self.kind == "sensor" and self.sensor_id is None:
            raise ValueError("sensor evidence requires sensor_id")
        return self

    @property
    def provider_hash(self) -> str:
        """Non-secret provider fingerprint; a provider rename is not independence."""

        return canonical_sha256({"provider_id": self.provider_id})

    @property
    def model_hash(self) -> str | None:
        """Non-secret model fingerprint, or null for a non-model producer."""

        if self.model_id is None:
            return None
        return canonical_sha256({"provider_id": self.provider_id, "model_id": self.model_id})

    def provenance_payload(self) -> dict[str, Any]:
        """Serialize ids and all provider/model/prompt/context hashes."""

        return {
            **self.model_dump(mode="json"),
            "provider_hash": self.provider_hash,
            "model_hash": self.model_hash,
        }


class EvidenceRecord(SessionContractModel):
    """Evidence plus the provenance needed to reject output laundering.

    ``observed_artifact_hashes`` lists actual raw artifacts read by the
    producer.  The tested Claim/output must not appear there.  It may be the
    *target* of review, but cannot become independent support for itself.
    ``derived_from_*`` records semantic derivatives, not the raw media that a
    reviewer legitimately re-reads.
    """

    evidence_id: NonEmptyStr
    provenance: EvidenceProvenance
    source_content_hash: Sha256
    output_content_hash: Sha256
    observed_artifact_hashes: tuple[Sha256, ...] = Field(min_length=1)
    derived_from_evidence_ids: tuple[NonEmptyStr, ...] = ()
    derived_from_output_hashes: tuple[Sha256, ...] = ()
    validity: Literal["valid", "invalid", "unknown"] = "valid"

    @model_validator(mode="after")
    def _provenance_lists_are_unique(self) -> EvidenceRecord:
        for values in (
            self.observed_artifact_hashes,
            self.derived_from_evidence_ids,
            self.derived_from_output_hashes,
        ):
            if len(set(values)) != len(values):
                raise ValueError("evidence provenance hashes/ids must be unique")
        return self


_REASON_TEXT: dict[IndependenceReasonCode, tuple[str, str]] = {
    "independent_different_model": (
        "不同模型且不同上下文产生的回答可计为独立复核。",
        "Answers from different models with different context hashes can count as independent review.",
    ),
    "independent_different_method": (
        "不同测量或观测方法产生的有效证据可计为独立证据。",
        "Valid evidence from a different measurement or observation method can be independent.",
    ),
    "independent_different_sensor": (
        "不同物理传感器且非同一内容副本产生的证据可计为独立证据。",
        "Evidence from different physical sensors, not duplicate source content, can be independent.",
    ),
    "independent_human_review": (
        "人工基于实际原始产物而非被测输出进行的复核可计为独立证据。",
        "Human review of actual raw artifacts, rather than the tested output, can be independent.",
    ),
    "same_model_same_context": (
        "同一模型在相同上下文中的再次回答不是独立证据。",
        "A repeated answer by the same model in the same context is not independent evidence.",
    ),
    "same_model": (
        "同一模型即使更换提示词、Provider 或上下文，也不构成独立模型复核。",
        "The same model is not an independent model review even with a new prompt, provider or context.",
    ),
    "same_context": (
        "不同模型读取完全相同的上下文仍属同源再次回答，不计独立证据。",
        "Different models reading the identical context are same-context answers, not independent evidence.",
    ),
    "same_actor": (
        "同一人工复核者的重复意见不能增加独立证据数量。",
        "Repeated opinions by the same human reviewer cannot increase the independent evidence count.",
    ),
    "tested_output_reuse": (
        "被测输出不能作为自己的独立证据。",
        "The tested output cannot be independent evidence for itself.",
    ),
    "tested_output_as_input": (
        "复核把被测输出当作输入证据，不能形成独立支持。",
        "The reviewer used the tested output as input evidence, so it cannot independently support it.",
    ),
    "tested_output_derivative": (
        "被测输出的摘要、改写或其他派生物不是独立证据。",
        "A summary, paraphrase or other derivative of the tested output is not independent evidence.",
    ),
    "duplicate_output": (
        "内容哈希相同的输出副本只能作为非独立佐证。",
        "An output copy with the same content hash is only non-independent corroboration.",
    ),
    "duplicate_sensor_source": (
        "更换传感器标签不能使同一内容副本变成独立传感器证据。",
        "Relabelling a duplicate source with another sensor id does not create independent sensor evidence.",
    ),
    "invalid_evidence": (
        "无效或有效性未知的候选不能计为独立证据。",
        "An invalid or unknown-validity candidate cannot count as independent evidence.",
    ),
    "invalid_provenance": (
        "缺少完整、合法的 Provider/模型/提示词/上下文或方法来源时，独立性判定失败关闭。",
        "Missing or invalid provider/model/prompt/context/method provenance fails the independence gate closed.",
    ),
    "no_independent_basis": (
        "候选没有不同模型、不同方法、不同传感器或人工原始证据复核的独立依据。",
        "The candidate has no independent basis in a different model, method, sensor or raw-artifact human review.",
    ),
}


class IndependenceAssessment(SessionContractModel):
    """Auditable pairwise result; non-independence never means content falsity."""

    status: Literal["independent", "not_independent"]
    basis: IndependenceBasis
    reason_code: IndependenceReasonCode
    reason: Reason
    original_evidence_id: NonEmptyStr
    candidate_evidence_id: NonEmptyStr
    original_provenance: EvidenceProvenance | None = None
    candidate_provenance: EvidenceProvenance | None = None
    original_output_hash: Sha256 | None = None
    candidate_output_hash: Sha256 | None = None

    @property
    def independent(self) -> bool:
        return self.status == "independent"

    def verification_payload(self) -> dict[str, Any]:
        """Project to the existing review shape plus non-lossy audit provenance."""

        return {
            "status": self.status,
            "basis": self.basis,
            "context_hash": (
                self.candidate_provenance.context_hash if self.candidate_provenance is not None else None
            ),
            "reason_code": self.reason_code,
            "reason": self.reason.model_dump(mode="json"),
            "original": {
                "evidence_id": self.original_evidence_id,
                "output_content_hash": self.original_output_hash,
                "provenance": (
                    self.original_provenance.provenance_payload()
                    if self.original_provenance is not None else None
                ),
            },
            "candidate": {
                "evidence_id": self.candidate_evidence_id,
                "output_content_hash": self.candidate_output_hash,
                "provenance": (
                    self.candidate_provenance.provenance_payload()
                    if self.candidate_provenance is not None else None
                ),
            },
        }


class IndependentSetAssessment(SessionContractModel):
    """Deterministic de-duplication result, explicitly not a quality metric."""

    original_evidence_id: NonEmptyStr
    accepted_evidence_ids: tuple[NonEmptyStr, ...] = ()
    rejected_evidence_ids: tuple[NonEmptyStr, ...] = ()
    independent_count: int = 0
    assessments: tuple[IndependenceAssessment, ...] = ()


def canonical_sha256(value: Any) -> str:
    """Hash a JSON-compatible context/prompt without reading external data."""

    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="python")
    encoded = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
        allow_nan=False,
    ).encode("utf-8")
    import hashlib

    return hashlib.sha256(encoded).hexdigest()


def _record_id(value: EvidenceRecord | Mapping[str, Any], fallback: str) -> str:
    if isinstance(value, EvidenceRecord):
        return value.evidence_id
    raw = value.get("evidence_id")
    return str(raw) if raw else fallback


def _assessment(
    *,
    status: Literal["independent", "not_independent"],
    basis: IndependenceBasis,
    code: IndependenceReasonCode,
    original: EvidenceRecord | None,
    candidate: EvidenceRecord | None,
    original_id: str = "original",
    candidate_id: str = "candidate",
) -> IndependenceAssessment:
    original_id = original.evidence_id if original is not None else original_id
    candidate_id = candidate.evidence_id if candidate is not None else candidate_id
    zh, en = _REASON_TEXT[code]
    evidence_ids = tuple(dict.fromkeys((original_id, candidate_id)))
    return IndependenceAssessment(
        status=status,
        basis=basis,
        reason_code=code,
        reason=Reason(
            code=code,
            text=LocalizedText(zh=zh, en=en),
            evidence_ids=evidence_ids,
        ),
        original_evidence_id=original_id,
        candidate_evidence_id=candidate_id,
        original_provenance=original.provenance if original is not None else None,
        candidate_provenance=candidate.provenance if candidate is not None else None,
        original_output_hash=original.output_content_hash if original is not None else None,
        candidate_output_hash=candidate.output_content_hash if candidate is not None else None,
    )


def _accept(
    basis: Literal["different_model", "different_method", "different_sensor", "human_review"],
    original: EvidenceRecord,
    candidate: EvidenceRecord,
) -> IndependenceAssessment:
    return _assessment(
        status="independent",
        basis=basis,
        code=f"independent_{basis}",
        original=original,
        candidate=candidate,
    )


def _reject(
    code: IndependenceReasonCode,
    original: EvidenceRecord | None,
    candidate: EvidenceRecord | None,
    *,
    original_id: str = "original",
    candidate_id: str = "candidate",
) -> IndependenceAssessment:
    return _assessment(
        status="not_independent",
        basis="not_applicable",
        code=code,
        original=original,
        candidate=candidate,
        original_id=original_id,
        candidate_id=candidate_id,
    )


def classify_independence(
    original: EvidenceRecord | Mapping[str, Any],
    candidate: EvidenceRecord | Mapping[str, Any],
) -> IndependenceAssessment:
    """Classify a candidate against the tested output, deriving the basis.

    Declared ``basis`` strings are intentionally not accepted as proof.  Invalid
    provenance returns ``not_independent`` rather than raising or guessing.
    """

    original_id = _record_id(original, "original")
    candidate_id = _record_id(candidate, "candidate")
    try:
        left = original if isinstance(original, EvidenceRecord) else EvidenceRecord.model_validate(original)
        right = candidate if isinstance(candidate, EvidenceRecord) else EvidenceRecord.model_validate(candidate)
    except (TypeError, ValueError):
        return _reject(
            "invalid_provenance",
            None,
            None,
            original_id=original_id,
            candidate_id=candidate_id,
        )

    if right.validity != "valid":
        return _reject("invalid_evidence", left, right)
    if left.evidence_id == right.evidence_id:
        return _reject("tested_output_reuse", left, right)
    if left.output_content_hash == right.output_content_hash:
        return _reject("duplicate_output", left, right)
    if (
        left.evidence_id in right.derived_from_evidence_ids
        or left.output_content_hash in right.derived_from_output_hashes
    ):
        return _reject("tested_output_derivative", left, right)
    if left.output_content_hash in right.observed_artifact_hashes:
        return _reject("tested_output_as_input", left, right)

    left_producer = left.provenance
    right_producer = right.provenance
    if (
        left_producer.kind == right_producer.kind == "human"
        and left_producer.actor_id == right_producer.actor_id
    ):
        return _reject("same_actor", left, right)

    # A genuinely different physical sensor is independent even when the same
    # semantic model analyses both streams.  Equal source bytes cannot prove a
    # second sensor, although another model/method may still be independent.
    different_sensor_ids = (
        left_producer.sensor_id is not None
        and right_producer.sensor_id is not None
        and left_producer.sensor_id != right_producer.sensor_id
    )
    sensor_source_duplicate = different_sensor_ids and left.source_content_hash == right.source_content_hash
    if different_sensor_ids and not sensor_source_duplicate:
        return _accept("different_sensor", left, right)

    if right_producer.kind == "human":
        return _accept("human_review", left, right)

    if left_producer.kind == right_producer.kind == "model":
        same_model = left_producer.model_id == right_producer.model_id
        same_context = left_producer.context_hash == right_producer.context_hash
        if same_model and same_context:
            return _reject("same_model_same_context", left, right)
        if same_model:
            return _reject("same_model", left, right)
        if same_context:
            return _reject("same_context", left, right)
        return _accept("different_model", left, right)

    if left_producer.method_id != right_producer.method_id:
        return _accept("different_method", left, right)
    if sensor_source_duplicate:
        return _reject("duplicate_sensor_source", left, right)
    return _reject("no_independent_basis", left, right)


def assess_independent_set(
    original: EvidenceRecord | Mapping[str, Any],
    candidates: Sequence[EvidenceRecord | Mapping[str, Any]],
) -> IndependentSetAssessment:
    """Count candidates independent of both the output and accepted candidates.

    Input order is retained for replay.  Rejection is not a semantic failure;
    it only means that the candidate adds no independent provenance dimension.
    """

    left = original if isinstance(original, EvidenceRecord) else EvidenceRecord.model_validate(original)
    accepted: list[EvidenceRecord] = []
    rejected: list[str] = []
    final: list[IndependenceAssessment] = []
    for value in candidates:
        candidate_id = _record_id(value, f"candidate_{len(final) + 1}")
        try:
            right = value if isinstance(value, EvidenceRecord) else EvidenceRecord.model_validate(value)
        except (TypeError, ValueError):
            final.append(_reject(
                "invalid_provenance",
                left,
                None,
                candidate_id=candidate_id,
            ))
            rejected.append(candidate_id)
            continue
        assessment = classify_independence(left, right)
        if assessment.independent:
            for existing in accepted:
                pairwise = classify_independence(existing, right)
                if not pairwise.independent:
                    assessment = pairwise
                    break
        if assessment.independent:
            accepted.append(right)
        else:
            rejected.append(right.evidence_id)
        final.append(assessment)
    return IndependentSetAssessment(
        original_evidence_id=left.evidence_id,
        accepted_evidence_ids=tuple(item.evidence_id for item in accepted),
        rejected_evidence_ids=tuple(rejected),
        independent_count=len(accepted),
        assessments=tuple(final),
    )


# Descriptive aliases for callers that use review terminology.
classify_review_independence = classify_independence
review_independent_evidence = assess_independent_set


__all__ = [
    "EvidenceProvenance",
    "EvidenceRecord",
    "IndependenceAssessment",
    "IndependenceBasis",
    "IndependentSetAssessment",
    "ProducerKind",
    "Sha256",
    "assess_independent_set",
    "canonical_sha256",
    "classify_independence",
    "classify_review_independence",
    "review_independent_evidence",
]
