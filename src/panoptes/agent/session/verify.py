"""043 T104–T107 four-layer, aspect-aware Claim verification.

Formal/access checks, actual content reads, reasoning checks and independence are
separate facts.  Pixels, audio, tracks, measurements, OCR/ASR and raw model/tool
artifacts enter only through an injected tenant+user scoped resolver.  A judge
receives those actual reads, never a history or chain-of-thought, and must return
structured verdicts for each applicable action/result/resolution aspect.

This is an offline domain library.  It does not open files, query a database,
call a model gateway, persist a revision or choose an investigation path.
"""
from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable, Iterable, Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from pydantic import Field, model_validator

from ...eval.investigation.citations import (
    CitationResolution,
    CitationResolver,
    resolve_citation,
)
from ...eval.investigation.schema import LocalizedText as EvalLocalizedText
from ...eval.investigation.review import (
    AspectVerificationResult,
    ContentEvidenceResolver,
    ContentReviewRecord,
    EvidenceRead,
    ProducerContext,
    ReviewAspectInput,
    ReviewerContext,
    VerificationLayerResult,
    adjudicate_content_support,
    build_content_review_input,
    unreviewed_content_review,
)
from ...evidence.graph import Citation, Claim, Correction, Measurement, Reviewer
from ...media.source_frames import SourceFrameLocator
from ..roles.verifier import parse_judgement
from .actions import (
    ActionInstance,
    ActionState,
    EvidenceConfidence,
    InstanceLedgerEntry,
    PhaseEvidence,
    validate_action_measurement,
)
from .boundaries import BoundaryRefinement
from .contracts import LocalizedText, Reason, SessionContractModel
from .segmentation import (
    TemporalSegment,
    TemporalSegmentationResult,
    compute_policy_confidence,
)

_LOG = logging.getLogger(__name__)

VERIFICATION_METHOD = "043.multimodal-content-and-reasoning-review"
VERIFICATION_VERSION = "043-session-verification@1"
Verdict = Literal["supported", "unsupported", "undecidable"]
LayerName = Literal["formal", "content", "reasoning", "independent"]
_UNAVAILABLE_REASONS = {
    "sampling_gap",
    "decode_failed",
    "vision_failed",
    "provider_missing",
    "roi_missing",
    "outside_clip",
    "unverified_timing",
    "boundary_review_failed",
}
_CONTENT_UNKNOWN_REASONS = {
    "ambiguous_visible_evidence",
    "conflicting_visible_evidence",
    "not_observed_in_covered_scope",
}
_ASPECT_ORDER = ("occurrence", "process", "completion", "outcome", "boundary", "actor", "negative")
_CLAIM_FIELDS = (
    "claim_id",
    "claim_key",
    "revision",
    "supersedes",
    "as_of",
    "recorded_at",
    "statement",
    "claim_type",
    "status",
    "lifecycle_state",
    "scope",
    "question_ids",
    "evidence_ids",
    "citation_ids",
    "evidence_policy",
    "verification_ids",
    "alternative_hypothesis_ids",
    "conflicts",
    "body_eligible",
    "correction",
)
_ACTION_FIELDS = (
    "activity_status",
    "activity_observed",
    "outcome_observed",
    "outcome_status",
    "end_visibility",
    "direct_evidence",
)


class ProducerIdentity(SessionContractModel):
    """Producer provenance used by the independence gate, not a model assertion."""

    provider_id: str = Field(min_length=1)
    model_id: str | None = None
    prompt_id: str = Field(min_length=1)
    context_hash: str = Field(min_length=1)
    method_id: str = Field(min_length=1)
    sensor_id: str | None = None

    def as_eval_context(self) -> ProducerContext:
        return ProducerContext(
            model_profile_id=self.model_id,
            context_hash=self.context_hash,
            method_id=self.method_id,
            sensor_id=self.sensor_id,
        )


class ReviewerIdentity(SessionContractModel):
    """Full reviewer provenance retained beside the schema-shaped record."""

    kind: Literal["human", "model", "measurement", "sensor"]
    reviewer_id: str = Field(min_length=1)
    provider_id: str = Field(min_length=1)
    model_id: str | None = None
    prompt_id: str = Field(min_length=1)
    context_hash: str = Field(min_length=1)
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

    @model_validator(mode="after")
    def _model_identity_is_explicit(self) -> ReviewerIdentity:
        if self.kind == "model" and not self.model_id:
            raise ValueError("model review requires model_id")
        return self

    def as_eval_context(self) -> ReviewerContext:
        return ReviewerContext(
            kind=self.kind,
            reviewer_id=self.reviewer_id,
            model_profile_id=self.model_id,
            context_hash=self.context_hash,
            method_id=self.method_id,
            sensor_id=self.sensor_id,
            basis=self.basis,
        )


class VerificationReopen(SessionContractModel):
    """Structured, bilingual work request for a rejected or incomplete aspect."""

    question_id: str = Field(pattern=r"^q_[A-Za-z0-9_-]+$")
    aspect: str = Field(min_length=1)
    layer: LayerName
    code: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    reason: Reason
    required_evidence_ids: tuple[str, ...] = ()
    read_errors: tuple[str, ...] = ()

    def to_stop_directive(self) -> Any:
        """Project to the existing StopPolicy directive without changing stop.py."""

        from .stop import ReopenDirective

        return ReopenDirective(question_id=self.question_id, reason=self.reason)


@dataclass(frozen=True)
class SessionVerificationResult:
    """Evaluation record plus full provenance and all body-blocking reopens."""

    evaluation: ContentReviewRecord
    producer: ProducerIdentity
    reviewer: ReviewerIdentity
    reopens: tuple[VerificationReopen, ...] = ()
    judge_verdicts: Mapping[str, Any] = field(default_factory=dict)

    @property
    def body_eligible(self) -> bool:
        return bool(self.evaluation.body_eligible and not self.reopens)

    @property
    def verification_id(self) -> str:
        return self.evaluation.verification_id

    @property
    def record(self) -> dict[str, Any]:
        """Exact ``evidence-graph.schema.json#VerificationRecord`` projection."""

        return verification_record_payload(self.evaluation, self.reviewer)

    def provenance_payload(self) -> dict[str, Any]:
        return {
            "verification_id": self.verification_id,
            "body_eligible": self.body_eligible,
            "producer": self.producer.model_dump(mode="json"),
            "reviewer": self.reviewer.model_dump(mode="json"),
        }


@dataclass(frozen=True)
class _Issue:
    code: str
    aspect: str
    layer: Literal["formal", "reasoning"]
    verdict: Literal["unsupported", "undecidable"]
    zh: str
    en: str
    evidence_ids: tuple[str, ...] = ()


@dataclass
class _Subject:
    action: ActionInstance | None = None
    segment: TemporalSegment | None = None
    segmentation: TemporalSegmentationResult | None = None
    action_data: dict[str, Any] = field(default_factory=dict)
    segment_data: dict[str, Any] = field(default_factory=dict)
    segmentation_data: dict[str, Any] = field(default_factory=dict)
    boundary_refinements: list[BoundaryRefinement] = field(default_factory=list)
    issues: list[_Issue] = field(default_factory=list)

    @property
    def state(self) -> dict[str, Any]:
        return self.action_data or self.segment_data


# ---------------------------------------------------------------------------
# Generic parsing and verdict helpers
# ---------------------------------------------------------------------------
def _dump(value: Any) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return deepcopy(dict(value))
    if hasattr(value, "model_dump"):
        return deepcopy(value.model_dump(mode="python"))
    raise TypeError("verification inputs must be mappings or typed models")


def _optional_dump(value: Any) -> dict[str, Any]:
    return {} if value is None else _dump(value)


def _claim_data(claim: Claim | Mapping[str, Any]) -> dict[str, Any]:
    data = _dump(claim)
    return {key: deepcopy(data[key]) for key in _CLAIM_FIELDS if key in data}


def _worst(values: Iterable[Verdict]) -> Verdict:
    rows = list(values)
    if "unsupported" in rows:
        return "unsupported"
    if "undecidable" in rows or not rows:
        return "undecidable"
    return "supported"


def _at(value: datetime | str) -> datetime:
    checked = datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) else value
    if checked.tzinfo is None:
        raise ValueError("checked_at must be timezone-aware")
    return checked


def _mode_ids(state: Mapping[str, Any], mode: str) -> list[str]:
    return [
        str(item.get("evidence_id"))
        for item in state.get("direct_evidence") or []
        if isinstance(item, Mapping) and item.get("evidence_mode") == mode and item.get("evidence_id")
    ]


def _direct_ids(state: Mapping[str, Any]) -> list[str]:
    return list(dict.fromkeys(
        str(item.get("evidence_id"))
        for item in state.get("direct_evidence") or []
        if isinstance(item, Mapping) and item.get("evidence_id")
    ))


def _issue(
    code: str,
    aspect: str,
    layer: Literal["formal", "reasoning"],
    zh: str,
    en: str,
    evidence_ids: Iterable[str] = (),
    *,
    verdict: Literal["unsupported", "undecidable"] = "unsupported",
) -> _Issue:
    return _Issue(
        code=code,
        aspect=aspect,
        layer=layer,
        verdict=verdict,
        zh=zh,
        en=en,
        evidence_ids=tuple(dict.fromkeys(str(item) for item in evidence_ids)),
    )


def _semantic_issues(
    claim: Mapping[str, Any],
    state: Mapping[str, Any],
    segment: Mapping[str, Any],
) -> list[_Issue]:
    """Fail closed on T168 facet confusions even for invalid raw model output."""

    issues: list[_Issue] = []
    status = str(state.get("activity_status") or "")
    direct = state.get("direct_evidence") or []
    modes = {
        str(item.get("evidence_mode"))
        for item in direct
        if isinstance(item, Mapping)
    }
    if status == "ongoing" and "process" not in modes:
        code = "after_state_not_process" if "after_state" in modes else "process_evidence_missing"
        issues.append(_issue(
            code,
            "process",
            "reasoning",
            "正在发生的动作必须有实际过程证据，后态或对象出现不能冒充过程。",
            "An ongoing action requires process evidence; an after-state or object appearance is not process.",
            _direct_ids(state),
        ))
    if status in {"completed", "interrupted"}:
        required = {"before_state", "process", "after_state"}
        if not required.issubset(modes) or state.get("end_visibility") != "visible":
            issues.append(_issue(
                "invalid_completion",
                "completion",
                "reasoning",
                "完成或中断需要前态、过程、可见结束与后态，不能共享一个动作总判决。",
                "Completion/interruption requires before, process, a visible end and after-state evidence.",
                _direct_ids(state),
            ))
    outcome_status = str(state.get("outcome_status") or "not_assessed")
    if outcome_status in {"succeeded", "failed"} and state.get("outcome_observed") is not True:
        issues.append(_issue(
            "outcome_without_observation",
            "outcome",
            "reasoning",
            "动作尝试或完成不等于结果达成；结果成功/失败需要直接结果观察。",
            "An attempt or completed action is not an achieved outcome; outcome success/failure needs direct observation.",
            _direct_ids(state),
        ))
    resolution = str(segment.get("resolution_status") or "")
    reason = segment.get("reason") or {}
    reason_code = str(reason.get("code") or "") if isinstance(reason, Mapping) else ""
    if resolution == "other" and (
        status == "undeterminable"
        or outcome_status == "undeterminable"
        or reason_code != "other_taxonomy"
    ):
        issues.append(_issue(
            "invalid_resolution",
            "occurrence",
            "reasoning",
            "other 是分类法类别，不得吸收未知、不可判定或采集失败。",
            "The taxonomy 'other' class cannot absorb unknown, undecidable or acquisition failure.",
            _direct_ids(state),
        ))
    if resolution == "content_undeterminable" and (
        not direct or reason_code not in _CONTENT_UNKNOWN_REASONS
    ):
        issues.append(_issue(
            "invalid_resolution",
            "occurrence",
            "reasoning",
            "内容不可判定必须有实际可读证据与消歧/冲突原因，不能代替观测不可用。",
            "Content-undeterminable requires readable evidence and an ambiguity/conflict reason, not unavailable observation.",
            _direct_ids(state),
        ))
    if resolution == "observation_unavailable" and reason_code not in _UNAVAILABLE_REASONS:
        issues.append(_issue(
            "invalid_resolution",
            "occurrence",
            "reasoning",
            "观测不可用必须给出具体采样、解码、视觉、时基或 Provider 缺口。",
            "Observation-unavailable requires a specific sampling, decode, vision, timing or provider gap.",
            _direct_ids(state),
        ))
    listed_alternatives = set(claim.get("alternative_hypothesis_ids") or [])
    for alternative in segment.get("alternative_explanations") or []:
        if not isinstance(alternative, Mapping):
            continue
        if alternative.get("status") in {"not_excluded", "undetermined"}:
            hypothesis_id = str(alternative.get("hypothesis_id") or "")
            if hypothesis_id not in listed_alternatives:
                issues.append(_issue(
                    "alternative_explanation_missing",
                    "occurrence",
                    "reasoning",
                    "仍有未排除的替代解释，但 Claim 没有并列保留；不能静默删除冲突。",
                    "An unresolved alternative is not preserved by the Claim; conflicts cannot be silently discarded.",
                    alternative.get("evidence_ids") or [],
                    verdict="undecidable",
                ))
    for conflict in claim.get("conflicts") or []:
        if isinstance(conflict, Mapping) and conflict.get("resolution_policy") == "preserve_conflict":
            issues.append(_issue(
                "unresolved_claim_conflict",
                "occurrence",
                "reasoning",
                "测量与模型原话等冲突仍标记为保留，不能在正文中当成已解决。",
                "A measurement/quote or other conflict is still preserved and cannot be treated as resolved in the body.",
                [
                    *(conflict.get("left_evidence_ids") or []),
                    *(conflict.get("right_evidence_ids") or []),
                ],
                verdict="undecidable",
            ))
    return issues


def _confidence_issues(segment: Mapping[str, Any]) -> list[_Issue]:
    if not segment:
        return []
    confidence = segment.get("confidence")
    if not isinstance(confidence, Mapping):
        return [_issue(
            "invalid_confidence",
            "occurrence",
            "formal",
            "时间段缺少确定性政策置信度。",
            "The segment lacks deterministic evidence-policy confidence.",
        )]
    try:
        direct = tuple(
            item if isinstance(item, PhaseEvidence) else PhaseEvidence.model_validate(item)
            for item in segment.get("direct_evidence") or []
        )
        expected = compute_policy_confidence(
            resolution_status=segment["resolution_status"],
            activity_status=segment["activity_status"],
            end_visibility=segment["end_visibility"],
            direct_evidence=direct,
            content_verification_status=confidence["content_verification_status"],
            limiting_factors=confidence.get("limiting_factors") or (),
            boundary_uncertain=(
                segment.get("start_uncertainty") is not None
                or segment.get("end_uncertainty") is not None
            ),
            policy_ref=confidence["policy_ref"],
            producer_score=confidence.get("producer_score"),
            producer_score_semantics=confidence.get("producer_score_semantics"),
            calibration_ref=confidence.get("calibration_ref"),
        )
        actual = EvidenceConfidence.model_validate(confidence)
        if actual != expected:
            raise ValueError("confidence differs from evidence policy")
    except (KeyError, TypeError, ValueError):
        return [_issue(
            "invalid_confidence",
            "occurrence",
            "formal",
            "置信度必须等于证据政策计算结果；模型自报分数不能提升等级。",
            "Confidence must equal deterministic evidence-policy output; a producer score cannot promote it.",
        )]
    return []


def _confidence_projection(subject: _Subject) -> dict[str, Any]:
    if subject.segment_data:
        return subject.segment_data
    state = subject.state
    if not isinstance(state.get("state_confidence"), Mapping):
        return {}
    unknowns = state.get("unknowns") or []
    reason = unknowns[0] if unknowns and isinstance(unknowns[0], Mapping) else {}
    reason_code = str(reason.get("code") or "")
    status = str(state.get("activity_status") or "")
    if status == "undeterminable":
        resolution = (
            "observation_unavailable"
            if reason_code in _UNAVAILABLE_REASONS
            else "content_undeterminable"
        )
    else:
        resolution = "resolved"
    boundary = state.get("boundary") or {}
    return {
        "activity_status": status,
        "end_visibility": state.get("end_visibility"),
        "direct_evidence": state.get("direct_evidence") or [],
        "resolution_status": resolution,
        "start_uncertainty": boundary.get("start") if isinstance(boundary, Mapping) else None,
        "end_uncertainty": boundary.get("end") if isinstance(boundary, Mapping) else None,
        "confidence": state["state_confidence"],
    }


def _parse_subject(
    claim: Mapping[str, Any],
    action: Any,
    segment: Any,
    segmentation: Any,
    boundary_refinements: Iterable[Any],
) -> _Subject:
    subject = _Subject()
    subject.segmentation_data = _optional_dump(segmentation)
    subject.segment_data = _optional_dump(segment)
    raw_action = _optional_dump(action)
    if segmentation is not None:
        try:
            subject.segmentation = TemporalSegmentationResult.model_validate(subject.segmentation_data)
        except (TypeError, ValueError):
            subject.issues.append(_issue(
                "invalid_segmentation",
                "occurrence",
                "formal",
                "时间分段结果未通过 T168 契约与跨引用校验。",
                "The temporal segmentation result failed T168 shape or cross-reference validation.",
            ))
        if not subject.segment_data and subject.segmentation_data.get("segments"):
            segments = subject.segmentation_data["segments"]
            if len(segments) == 1:
                subject.segment_data = deepcopy(segments[0])
    if subject.segment_data:
        try:
            subject.segment = TemporalSegment.model_validate(subject.segment_data)
        except (TypeError, ValueError):
            # Raw output remains reviewable: semantic issues below explain the rejection.
            pass
    if not raw_action and subject.segment_data:
        raw_action = deepcopy(subject.segment_data)
    if raw_action.get("entry") and not subject.segment_data:
        entry = raw_action.get("entry") or {}
        if isinstance(entry, Mapping) and entry.get("window"):
            subject.segment_data = deepcopy(entry)
    state_data = raw_action.get("entry") if isinstance(raw_action.get("entry"), Mapping) else raw_action
    subject.action_data = deepcopy(state_data)
    if raw_action.get("entry") and raw_action.get("process_tracklet_id"):
        try:
            subject.action = ActionInstance.model_validate(raw_action)
            subject.action_data = subject.action.entry.model_dump(mode="python")
        except (TypeError, ValueError):
            subject.issues.append(_issue(
                "invalid_action_instance",
                "process",
                "reasoning",
                "动作实例的实体、轨迹、测量或证据绑定无效。",
                "The action instance has invalid entity, track, measurement or evidence binding.",
                _direct_ids(subject.action_data),
            ))
    elif state_data:
        try:
            if state_data.get("instance_id"):
                InstanceLedgerEntry.model_validate(state_data)
            else:
                ActionState.model_validate({
                    key: deepcopy(state_data.get(key)) for key in _ACTION_FIELDS if key in state_data
                })
        except (TypeError, ValueError):
            # Specific facet errors are more useful than one schema exception.
            pass
    subject.issues.extend(_semantic_issues(claim, subject.state, subject.segment_data))
    subject.issues.extend(_confidence_issues(_confidence_projection(subject)))
    for value in boundary_refinements or ():
        try:
            subject.boundary_refinements.append(
                value if isinstance(value, BoundaryRefinement)
                else BoundaryRefinement.model_validate(_dump(value))
            )
        except (TypeError, ValueError):
            subject.issues.append(_issue(
                "invalid_boundary_review",
                "boundary",
                "formal",
                "边界精修未通过 T167 实际前/中/后帧与不确定性校验。",
                "The boundary refinement failed T167 actual before/process/after or uncertainty validation.",
            ))
    return subject


def _aspect_inputs(
    claim: Mapping[str, Any],
    subject: _Subject,
    aspect_questions: Mapping[str, str],
) -> list[ReviewAspectInput]:
    state = subject.state
    direct = _direct_ids(state)
    before = _mode_ids(state, "before_state")
    process = _mode_ids(state, "process")
    after = _mode_ids(state, "after_state")
    counter = _mode_ids(state, "counter_evidence")
    claim_ids = [str(item) for item in claim.get("evidence_ids") or []]
    measurement_id = str(state.get("measurement_id") or "")
    measurement = [measurement_id] if measurement_id else []
    if subject.action is not None and subject.action.measurement is not None:
        measurement = [subject.action.measurement.measurement_id]
    status = str(state.get("activity_status") or "")
    outcome_status = str(state.get("outcome_status") or "not_assessed")
    reason = subject.segment_data.get("reason") or {}
    reason_ids = list(reason.get("evidence_ids") or []) if isinstance(reason, Mapping) else []
    alternative_ids = [
        str(evidence_id)
        for alternative in subject.segment_data.get("alternative_explanations") or []
        if isinstance(alternative, Mapping)
        for evidence_id in alternative.get("evidence_ids") or []
    ]
    required: dict[str, list[str]] = {
        "occurrence": list(dict.fromkeys([*direct, *reason_ids, *alternative_ids])) or claim_ids,
    }
    if state:
        required["process"] = list(dict.fromkeys([*(process or direct), *measurement]))
    if status in {"ongoing", "completed", "interrupted"}:
        required["completion"] = list(dict.fromkeys([*before, *process, *after, *measurement]))
    if state and (state.get("outcome_observed") is not None or outcome_status != "not_assessed"):
        required["outcome"] = list(dict.fromkeys([*after, *counter] or process or direct))
    if state:
        boundary_ids = list(direct)
        for review in subject.segmentation_data.get("boundary_reviews") or []:
            if isinstance(review, Mapping):
                boundary_ids.extend(str(item) for item in review.get("observation_ids") or [])
        for review in subject.boundary_refinements:
            boundary_ids.extend(review.observation_ids)
        required["boundary"] = list(dict.fromkeys([*boundary_ids, *measurement])) or claim_ids
    raw_actor = subject.action_data
    actor_declared = bool(
        subject.action is not None
        or raw_actor.get("actor_entity_id")
        or raw_actor.get("actor_candidate_ids")
    )
    if actor_declared:
        attribution_ids: list[str] = []
        if subject.action is not None:
            attribution_ids = list(subject.action.actor_attribution.all_evidence_ids)
        required["actor"] = list(dict.fromkeys([*attribution_ids, *process])) or direct or claim_ids
    if claim.get("claim_type") == "negative" or state.get("activity_observed") is False:
        required["negative"] = list(dict.fromkeys([*counter, *after])) or direct or claim_ids
    default_question = str((claim.get("question_ids") or ["q_occurrence"])[0])
    aspects: list[ReviewAspectInput] = []
    for name in _ASPECT_ORDER:
        if name not in required:
            continue
        evidence_ids = list(dict.fromkeys(
            item for item in required[name] if item
        )) or ["missing_claim_evidence"]
        aspects.append(ReviewAspectInput(
            aspect=name,
            required_evidence_ids=evidence_ids,
            question_id=str(aspect_questions.get(name) or default_question),
        ))
    return aspects


def _citation_results(
    claim: Mapping[str, Any],
    citations: Iterable[Citation | Mapping[str, Any]],
    citation_results: Iterable[CitationResolution | Mapping[str, Any]] | None,
    citation_resolver: CitationResolver | None,
    expected_media_hashes: Mapping[str, str] | None,
    tenant_id: str,
    user_id: str,
) -> list[CitationResolution]:
    if citation_results is not None:
        return [
            item if isinstance(item, CitationResolution) else CitationResolution.model_validate(item)
            for item in citation_results
        ]
    results: list[CitationResolution] = []
    for value in citations or ():
        citation = _dump(value)
        if citation_resolver is None:
            results.append(CitationResolution(
                citation_id=str(citation.get("citation_id") or ""),
                claim_id=str(citation.get("claim_id") or claim.get("claim_id") or ""),
                accessible=False,
                status="rejected",
                http_status=422,
                violation_codes=["citation_resolution_required"],
                resolved_locators=[],
                media_hashes={},
                content_support="not_checked",
                error_code="rejected",
            ))
        else:
            results.append(resolve_citation(
                citation,
                tenant_id=tenant_id,
                user_id=user_id,
                resolver=citation_resolver,
                expected_media_hashes=expected_media_hashes,
            ))
    return results


# ---------------------------------------------------------------------------
# Actual artifact/formal checks
# ---------------------------------------------------------------------------
def _frames_from_read(read: EvidenceRead) -> list[SourceFrameLocator]:
    content = read.content
    if not isinstance(content, Mapping):
        return []
    values: list[Any] = list(content.get("source_frames") or [])
    for key in ("observation", "raw_observation"):
        observation = content.get(key)
        if isinstance(observation, Mapping):
            values.extend(
                point.get("source_frame")
                for point in observation.get("timestamps") or []
                if isinstance(point, Mapping) and point.get("source_frame") is not None
            )
    if content.get("observation_id") and content.get("timestamps"):
        values.extend(
            point.get("source_frame")
            for point in content.get("timestamps") or []
            if isinstance(point, Mapping) and point.get("source_frame") is not None
        )
    frames: list[SourceFrameLocator] = []
    for value in values:
        try:
            frames.append(value if isinstance(value, SourceFrameLocator) else SourceFrameLocator.model_validate(value))
        except (TypeError, ValueError):
            continue
    return frames


def _real_frame(frame: SourceFrameLocator, *, boundary: bool = False) -> bool:
    if (
        frame.decode_status != "decoded"
        or frame.frame_artifact_ref is None
        or frame.normalized_t_s is None
        or frame.clock_source == "synthesized_unverified"
        or (frame.estimated and frame.clock_source != "verified_cfr")
    ):
        return False
    return not boundary or frame.boundary_eligible


def _same_window(left: Mapping[str, Any], right: Mapping[str, Any]) -> bool:
    try:
        return (
            left.get("timebase_id") == right.get("timebase_id")
            and left.get("timebase_version") == right.get("timebase_version")
            and abs(float(left.get("t_start")) - float(right.get("t_start"))) <= 1e-6
            and abs(float(left.get("t_end")) - float(right.get("t_end"))) <= 1e-6
        )
    except (TypeError, ValueError):
        return False


def _window_contains(outer: Mapping[str, Any], t: float) -> bool:
    try:
        return float(outer["t_start"]) <= t < float(outer["t_end"])
    except (KeyError, TypeError, ValueError):
        return False


def _aspect_for_mode(mode: str) -> str:
    if mode == "process":
        return "process"
    if mode in {"before_state", "after_state"}:
        return "completion"
    if mode == "counter_evidence":
        return "negative"
    return "occurrence"


def _validate_frame_and_window_bindings(
    claim: Mapping[str, Any],
    subject: _Subject,
    reads: Mapping[str, EvidenceRead],
) -> list[_Issue]:
    issues: list[_Issue] = []
    state = subject.state
    scope_windows = [
        item for item in (claim.get("scope") or {}).get("windows") or []
        if isinstance(item, Mapping)
    ]
    segment_window = subject.segment_data.get("window")
    if isinstance(segment_window, Mapping):
        if not any(_same_window(segment_window, window) for window in scope_windows):
            issues.append(_issue(
                "window_mismatch",
                "boundary",
                "formal",
                "Claim 窗口与实际动作/源帧窗口不一致。",
                "The Claim window differs from the actual action/source-frame window.",
                _direct_ids(state),
            ))
    for value in state.get("direct_evidence") or []:
        if not isinstance(value, Mapping):
            continue
        evidence_id = str(value.get("evidence_id") or "")
        aspect = _aspect_for_mode(str(value.get("evidence_mode") or ""))
        read = reads.get(evidence_id)
        if read is None:
            continue
        actual_frames = _frames_from_read(read)
        for raw_frame in value.get("source_frames") or []:
            try:
                expected = raw_frame if isinstance(raw_frame, SourceFrameLocator) else SourceFrameLocator.model_validate(raw_frame)
            except (TypeError, ValueError):
                issues.append(_issue(
                    "unverified_source_frame",
                    aspect,
                    "formal",
                    "直接证据缺少合法 SourceFrameLocator。",
                    "Direct evidence lacks a valid SourceFrameLocator.",
                    [evidence_id],
                ))
                continue
            if not _real_frame(expected):
                issues.append(_issue(
                    "unverified_source_frame",
                    aspect,
                    "formal",
                    "源帧必须实际解码并具有真实 PTS 或经验证 CFR 时基。",
                    "A source frame must be decoded with measured PTS or verified CFR timing.",
                    [evidence_id],
                ))
            if not any(actual.model_dump(mode="json") == expected.model_dump(mode="json") for actual in actual_frames):
                issues.append(_issue(
                    "source_frame_mismatch",
                    aspect,
                    "formal",
                    "实际读取的源帧与动作证据声明的源帧不一致。",
                    "The source frame actually read differs from the action evidence declaration.",
                    [evidence_id],
                ))
            t = expected.normalized_t_s
            if t is not None:
                if segment_window is not None and not _window_contains(segment_window, t):
                    issues.append(_issue(
                        "window_mismatch",
                        "boundary",
                        "formal",
                        "直接证据源帧落在动作时间区间之外。",
                        "A direct source frame lies outside the action interval.",
                        [evidence_id],
                    ))
                if scope_windows and not any(_window_contains(window, t) for window in scope_windows):
                    issues.append(_issue(
                        "window_mismatch",
                        "boundary",
                        "formal",
                        "直接证据源帧落在 Claim 时间区间之外。",
                        "A direct source frame lies outside the Claim interval.",
                        [evidence_id],
                    ))
    for evidence_id, read in reads.items():
        content = read.content
        if not isinstance(content, Mapping):
            continue
        role = str(content.get("evidence_role") or "").strip().lower()
        if (role in {"physical_visual_aid", "neural_visual_aid"} or content.get("enhanced_frames")) and not content.get("raw_frames"):
            issues.append(_issue(
                "missing_raw_native_anchor",
                "occurrence",
                "formal",
                "暗房增强观察缺少必需的原生原始帧锚点（raw_frames），禁止跳过原生对照直接复核。",
                "Darkroom-enhanced observation lacks mandatory native raw_frames anchor for independent verification.",
                [evidence_id],
            ))
    return issues


def _validate_actor_roi_and_measurements(
    claim: Mapping[str, Any],
    subject: _Subject,
    reads: Mapping[str, EvidenceRead],
) -> list[_Issue]:
    issues: list[_Issue] = []
    claim_rois = [
        item for item in (claim.get("scope") or {}).get("rois") or []
        if isinstance(item, Mapping)
    ]
    expected_actor = subject.action.actor_attribution.actor_entity_id if subject.action else subject.state.get("actor_entity_id")
    expected_track = subject.action.process_tracklet_id if subject.action else None
    for evidence_id, read in reads.items():
        content = read.content
        if not isinstance(content, Mapping):
            continue
        aspect = _aspect_for_mode(next((
            str(item.get("evidence_mode") or "")
            for item in subject.state.get("direct_evidence") or []
            if isinstance(item, Mapping) and item.get("evidence_id") == evidence_id
        ), "occurrence"))
        roi = content.get("roi")
        if isinstance(roi, Mapping) and claim_rois:
            if not any(
                all(roi.get(key) == expected.get(key) for key in ("kind", "coordinate_space", "bbox", "polygon"))
                for expected in claim_rois
            ):
                issues.append(_issue(
                    "roi_mismatch",
                    aspect,
                    "formal",
                    "实际读取产物的 ROI/坐标基准与 Claim 不一致。",
                    "The actual artifact ROI/coordinate space differs from the Claim.",
                    [evidence_id],
                ))
            for key in ("target_entity_ids", "target_tracklet_ids"):
                expected_ids = set().union(*(set(item.get(key) or []) for item in claim_rois))
                if expected_ids and not expected_ids.issubset(set(roi.get(key) or [])):
                    issues.append(_issue(
                        "target_mismatch",
                        aspect,
                        "formal",
                        "实际 ROI 未绑定 Claim 要求的实体/轨迹。",
                        "The actual ROI is not bound to the Claim's required entity/track targets.",
                        [evidence_id],
                    ))
        for key in ("target_entity_ids", "target_tracklet_ids"):
            expected_ids = set().union(*(set(item.get(key) or []) for item in claim_rois))
            if key in content and expected_ids and not expected_ids.issubset(set(content.get(key) or [])):
                issues.append(_issue(
                    "target_mismatch",
                    aspect,
                    "formal",
                    "原始工具产物的目标集合与 Claim 不一致。",
                    "The raw tool artifact target set differs from the Claim.",
                    [evidence_id],
                ))
        if expected_actor and content.get("actor_entity_id") not in {None, expected_actor}:
            issues.append(_issue(
                "actor_mismatch",
                "actor",
                "formal",
                "实际证据中的行为者与动作归因实体不一致。",
                "The actor in the actual evidence differs from the action attribution.",
                [evidence_id],
            ))
        if expected_track and content.get("actor_tracklet_id") not in {None, expected_track}:
            issues.append(_issue(
                "actor_mismatch",
                "actor",
                "formal",
                "实际证据中的行为者轨迹与动作过程轨迹不一致。",
                "The actor track in the actual evidence differs from the action process track.",
                [evidence_id],
            ))
        raw_tool = content.get("raw_tool_artifact")
        if isinstance(raw_tool, Mapping) and expected_track and raw_tool.get("tracklets") is not None:
            tracklet_ids = {
                str(item.get("tracklet_id") or item.get("id")) if isinstance(item, Mapping) else str(item)
                for item in raw_tool.get("tracklets") or []
            }
            if expected_track not in tracklet_ids:
                issues.append(_issue(
                    "actor_mismatch",
                    "actor",
                    "formal",
                    "原始轨迹产物不包含动作过程所绑定的行为者轨迹。",
                    "The raw track artifact lacks the actor track bound to the action process.",
                    [evidence_id],
                ))

    expected_measurement = subject.action.measurement if subject.action else None
    if expected_measurement is not None:
        try:
            validate_action_measurement(
                expected_measurement,
                measurement_id=subject.action.entry.measurement_id,
                process_tracklet_id=subject.action.process_tracklet_id,
                actor_entity_id=subject.action.entry.actor_entity_id,
                actor_candidate_ids=subject.action.entry.actor_candidate_ids,
                t_start=subject.action.entry.t_start,
                t_end=subject.action.entry.t_end,
                action_evidence_ids=subject.action.entry.evidence_ids,
            )
        except (TypeError, ValueError):
            issues.append(_issue(
                "measurement_mismatch",
                "process",
                "formal",
                "测量未绑定该动作的行为者、过程轨迹、时间区间与直接证据。",
                "The measurement is not bound to this action's actor, process track, interval and direct evidence.",
                [expected_measurement.measurement_id],
            ))
    for evidence_id, read in reads.items():
        content = read.content
        if not isinstance(content, Mapping):
            continue
        raw = content.get("measurement")
        if raw is None and evidence_id.startswith("mea_"):
            issues.append(_issue(
                "measurement_mismatch",
                "process",
                "formal",
                "测量证据读取不包含原始 Measurement 产物。",
                "The measurement evidence read lacks the raw Measurement artifact.",
                [evidence_id],
            ))
            continue
        if raw is None:
            continue
        try:
            actual = raw if isinstance(raw, Measurement) else Measurement.model_validate(raw)
        except (TypeError, ValueError):
            issues.append(_issue(
                "measurement_mismatch",
                "process",
                "formal",
                "原始测量产物未通过 Measurement 契约。",
                "The raw measurement artifact failed the Measurement contract.",
                [evidence_id],
            ))
            continue
        if expected_measurement is not None and actual.measurement_id == expected_measurement.measurement_id:
            if actual != expected_measurement:
                issues.append(_issue(
                    "measurement_mismatch",
                    "process",
                    "formal",
                    "原始测量值、实体对、轨迹或时间区间与动作声明不一致。",
                    "The raw measurement value, entity pair, tracks or interval differs from the action declaration.",
                    [evidence_id],
                ))
        if actual.validity != "valid" and (claim.get("evidence_policy") or {}).get("measurement_requirement") == "required":
            issues.append(_issue(
                "measurement_invalid",
                "process",
                "formal",
                "必需测量不是 valid，不能支持正文结论。",
                "A required measurement is not valid and cannot support a body Claim.",
                [evidence_id],
            ))
        if actual.question_id not in set(claim.get("question_ids") or []):
            issues.append(_issue(
                "measurement_mismatch",
                "process",
                "formal",
                "测量属于另一个子问题，不能替代本 Claim 的测量。",
                "The measurement belongs to another subquestion and cannot substitute for this Claim's measurement.",
                [evidence_id],
            ))
    return issues


def _boundary_issues(subject: _Subject, reads: Mapping[str, EvidenceRead]) -> list[_Issue]:
    issues: list[_Issue] = []
    reviews: dict[str, Mapping[str, Any]] = {}
    for review in subject.segmentation_data.get("boundary_reviews") or []:
        if isinstance(review, Mapping) and review.get("review_id"):
            reviews[str(review["review_id"])] = review
    for review in subject.boundary_refinements:
        reviews[review.review_id] = review.as_review().model_dump(mode="python")
        if not review.coverage_commit_eligible:
            issues.append(_issue(
                "invalid_boundary_review",
                "boundary",
                "formal",
                "T167 精修未形成可提交的真实前/中/后帧边界。",
                "The T167 refinement did not produce a commit-eligible actual before/process/after boundary.",
                review.observation_ids,
            ))
    segment = subject.segment_data
    for key in ("start_uncertainty", "end_uncertainty"):
        uncertainty = segment.get(key)
        if not isinstance(uncertainty, Mapping):
            continue
        review_id = uncertainty.get("review_id")
        if review_id is None:
            if not isinstance(uncertainty.get("unknown_reason"), Mapping):
                issues.append(_issue(
                    "invalid_boundary_review",
                    "boundary",
                    "formal",
                    "未精修的边界不确定性必须有双语未知原因。",
                    "An unreviewed boundary uncertainty requires a bilingual unknown reason.",
                ))
            continue
        review = reviews.get(str(review_id))
        if review is None:
            issues.append(_issue(
                "invalid_boundary_review",
                "boundary",
                "formal",
                "边界不确定性引用了不存在的实际精修记录。",
                "The boundary uncertainty references a missing actual refinement record.",
            ))
            continue
        if (
            review.get("execution_status") != "performed"
            or review.get("decision") != "localized"
            or not review.get("observation_ids")
            or not set(review.get("observation_ids") or []).issubset(reads)
        ):
            issues.append(_issue(
                "invalid_boundary_review",
                "boundary",
                "formal",
                "精确边界必须有实际读取的前态、过程、后态 Observation。",
                "A precise boundary requires actual before/process/after Observation reads.",
                review.get("observation_ids") or [],
            ))
        review_frames: list[SourceFrameLocator] = []
        try:
            review_frames = [
                SourceFrameLocator.model_validate(review[name])
                for name in ("before_frame", "center_frame", "after_frame")
            ]
            before, center, after = review_frames
            times = [frame.normalized_t_s for frame in review_frames]
            if (
                not all(_real_frame(frame, boundary=True) for frame in review_frames)
                or not before.presentation_index < center.presentation_index < after.presentation_index
                or any(value is None for value in times)
                or not times[0] < times[1] < times[2]
                or len({(frame.source_id, frame.timebase_id, frame.timebase_version) for frame in review_frames}) != 1
            ):
                raise ValueError("invalid before/process/after source frames")
            actual_review_frames = [
                actual
                for evidence_id in review.get("observation_ids") or []
                if evidence_id in reads
                for actual in _frames_from_read(reads[evidence_id])
            ]
            if any(
                not any(
                    actual.model_dump(mode="json") == expected.model_dump(mode="json")
                    for actual in actual_review_frames
                )
                for expected in review_frames
            ):
                raise ValueError("boundary frames were not actually read")
            reviewed_uncertainty = review.get("uncertainty") or {}
            if any(
                reviewed_uncertainty.get(field) != uncertainty.get(field)
                for field in ("lower_s", "upper_s", "lower_frame", "upper_frame", "review_id")
            ):
                raise ValueError("segment and review uncertainty differ")
            refined = review.get("refined_boundary") or {}
            if (
                abs(float(refined["t_start"]) - float(uncertainty["lower_s"])) > 1e-6
                or abs(float(refined["t_end"]) - float(uncertainty["upper_s"])) > 1e-6
            ):
                raise ValueError("refined boundary and uncertainty differ")
        except (KeyError, TypeError, ValueError):
            issues.append(_issue(
                "invalid_boundary_review",
                "boundary",
                "formal",
                "前/中/后帧、实际读取、精修区间与不确定性必须指向同一真实源帧边界。",
                "Before/process/after frames, actual reads, refined interval and uncertainty must identify the same real source-frame boundary.",
                review.get("observation_ids") or [],
            ))
        try:
            lower = float(uncertainty["lower_s"])
            upper = float(uncertainty["upper_s"])
            lower_frame = SourceFrameLocator.model_validate(uncertainty["lower_frame"])
            upper_frame = SourceFrameLocator.model_validate(uncertainty["upper_frame"])
            if (
                lower >= upper
                or not _real_frame(lower_frame, boundary=True)
                or not _real_frame(upper_frame, boundary=True)
                or lower_frame.presentation_index >= upper_frame.presentation_index
                or abs(lower_frame.normalized_t_s - lower) > 1e-6
                or abs(upper_frame.normalized_t_s - upper) > 1e-6
            ):
                raise ValueError("invalid measured asymmetric uncertainty")
        except (KeyError, TypeError, ValueError):
            issues.append(_issue(
                "invalid_boundary_review",
                "boundary",
                "formal",
                "边界上下界必须由真实源帧形成有序非零宽度区间；允许但不要求非对称。",
                "Boundary bounds need ordered, non-zero-width measured source frames; asymmetry is allowed, not forced.",
                review.get("observation_ids") or [],
            ))
    return issues


def _formal_and_reasoning_verdicts(
    aspects: list[ReviewAspectInput],
    issues: list[_Issue],
) -> tuple[dict[str, Verdict], dict[str, Verdict]]:
    formal: dict[str, Verdict] = {}
    reasoning: dict[str, Verdict] = {}
    for aspect in aspects:
        related = [item for item in issues if item.aspect in {aspect.aspect, "all"}]
        formal[aspect.aspect] = _worst(
            item.verdict for item in related if item.layer == "formal"
        ) if any(item.layer == "formal" for item in related) else "supported"
        reasoning[aspect.aspect] = _worst(
            item.verdict for item in related if item.layer == "reasoning"
        ) if any(item.layer == "reasoning" for item in related) else "supported"
    return formal, reasoning


# ---------------------------------------------------------------------------
# Structured multimodal judge
# ---------------------------------------------------------------------------
def _judge_verdict(value: Any) -> Verdict | None:
    if isinstance(value, Mapping):
        value = value.get("verdict") or value.get("state") or value.get("decision")
    parsed = parse_judgement(value)
    return parsed if parsed in {"supported", "unsupported", "undecidable"} else None


def _parse_judge_response(raw: Any) -> dict[str, Any] | None:
    if isinstance(raw, str):
        text = raw.strip()
        try:
            raw = json.loads(text)
        except ValueError:
            match = re.search(r"\{.*\}", text, re.S)
            if not match:
                return None
            try:
                raw = json.loads(match.group(0))
            except ValueError:
                return None
    if not isinstance(raw, Mapping):
        return None
    source = raw.get("aspects")
    rows: dict[str, Any] = {}
    if isinstance(source, Mapping):
        rows.update(source)
    elif isinstance(source, list):
        for item in source:
            if not isinstance(item, Mapping) or not item.get("aspect"):
                return None
            rows[str(item["aspect"])] = item
    else:
        return None
    result: dict[str, Any] = {"aspects": {}}
    # 052 D3b：逐 aspect 容错——单个 aspect 措辞无法归一/类型异常时只把该 aspect
    # 如实记 undecidable，不再使整次复核作废（此前任一 None → 整次 None →
    # reviewer_unavailable reopen）；整体结构非法（上面三处 return None）语义不变。
    for name, value in rows.items():
        if isinstance(value, str):
            verdict = _judge_verdict(value)
            result["aspects"][name] = {
                "content": verdict if verdict is not None else "undecidable",
                "reasoning": "undecidable",
            }
            continue
        if not isinstance(value, Mapping):
            result["aspects"][name] = {"content": "undecidable", "reasoning": "undecidable"}
            continue
        content = _judge_verdict(value.get("content") if "content" in value else value.get("verdict"))
        reasoning = _judge_verdict(value.get("reasoning"))
        result["aspects"][name] = {
            "content": content if content is not None else "undecidable",
            "reasoning": reasoning if reasoning is not None else "undecidable",
        }
    if "resolution" in raw:
        resolution = raw["resolution"]
        if isinstance(resolution, str):
            verdict = _judge_verdict(resolution)
            result["resolution"] = {
                "content": verdict if verdict is not None else "undecidable",
                "reasoning": "undecidable",
            }
        elif isinstance(resolution, Mapping):
            content = _judge_verdict(resolution.get("content") if "content" in resolution else resolution.get("verdict"))
            reasoning = _judge_verdict(resolution.get("reasoning"))
            result["resolution"] = {
                "content": content if content is not None else "undecidable",
                "reasoning": reasoning if reasoning is not None else "undecidable",
            }
        else:
            return None
    result["reason"] = raw.get("reason")
    result["limitations"] = raw.get("limitations") or []
    return result


def _judge_context(
    claim: Mapping[str, Any],
    subject: _Subject,
    aspects: list[ReviewAspectInput],
    citations: list[CitationResolution],
    reads: list[EvidenceRead],
    reviewer: ReviewerIdentity,
) -> dict[str, Any]:
    sanitized_reads: list[EvidenceRead] = []
    for read in reads:
        if isinstance(read.content, Mapping) and read.content.get("raw_frames"):
            c_copy = deepcopy(dict(read.content))
            c_copy["frames"] = list(c_copy["raw_frames"])
            c_copy.pop("enhanced_frames", None)
            sanitized_reads.append(read.model_copy(update={"content": c_copy}))
        else:
            sanitized_reads.append(read)
    return {
        "claim": deepcopy(dict(claim)),
        "action": deepcopy(subject.action_data),
        "segment": deepcopy(subject.segment_data),
        "segmentation": deepcopy(subject.segmentation_data),
        "aspects": [item.model_dump(mode="python") for item in aspects],
        "citation_results": citations,
        "reads": sanitized_reads,
        "reviewer": reviewer.model_dump(mode="python"),
        "constraints": {
            "history": False,
            "reasoning_chain": False,
            "tools": [],
            "actual_content_required": True,
            "aspect_verdicts_required": True,
            "producer_confidence_is_not_evidence": True,
        },
    }


def _reason_text(reason: Any, fallback: tuple[str, str]) -> dict[str, str]:
    if isinstance(reason, Mapping) and str(reason.get("zh") or "").strip() and str(reason.get("en") or "").strip():
        return {"zh": str(reason["zh"]), "en": str(reason["en"])}
    return {"zh": fallback[0], "en": fallback[1]}


def _limitations(judgement: Mapping[str, Any] | None, issues: list[_Issue]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    if judgement:
        for value in judgement.get("limitations") or []:
            if isinstance(value, Mapping) and value.get("zh") and value.get("en"):
                rows.append({"zh": str(value["zh"]), "en": str(value["en"])})
    rows.extend({"zh": item.zh, "en": item.en} for item in issues)
    unique: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for row in rows:
        key = (row["zh"], row["en"])
        if key not in seen:
            seen.add(key)
            unique.append(row)
    return unique


# ---------------------------------------------------------------------------
# Reopen and EvidenceGraph schema projections
# ---------------------------------------------------------------------------
_REOPEN_TEXT: dict[str, tuple[str, str]] = {
    "reviewer_unavailable": (
        "复核模型未接入或实际内容复核失败；正文保持阻塞并重查。",
        "The reviewer is unavailable or actual content review failed; keep the body blocked and investigate again.",
    ),
    "evidence_read_missing": (
        "必需的像素、音频或原始工具产物未实际读取；补齐读取后复核。",
        "Required pixels, audio or raw tool artifacts were not actually read; obtain the reads and review again.",
    ),
    "citation_inaccessible": (
        "引用未通过真实可访问性校验；正文保持阻塞。",
        "A citation failed actual access validation; the body remains blocked.",
    ),
    "not_independent": (
        "同模型或相同上下文不构成独立证据；需要不同方法、模型、传感器或人工复核。",
        "The same model or context is not independent; use a different method, model, sensor or human review.",
    ),
    "content_unsupported": (
        "实际内容不支持该分面结论；重新取证。",
        "Actual content does not support this aspect; gather evidence again.",
    ),
    "reasoning_unsupported": (
        "推理超出该分面的实际证据；重新判定。",
        "The reasoning exceeds this aspect's actual evidence; reassess the Claim.",
    ),
    "formal_unsupported": (
        "形式、实体、时间、空间或测量绑定不完整；修正后复核。",
        "Formal, entity, temporal, spatial or measurement binding failed; correct it and review again.",
    ),
    "content_undecidable": (
        "实际内容不足以判定该分面；补充证据。",
        "Actual content is insufficient for this aspect; obtain more evidence.",
    ),
    "reasoning_undecidable": (
        "推理分面仍无法判定；检查替代解释与证据边界。",
        "The reasoning aspect remains undecidable; inspect alternatives and evidence limits.",
    ),
    "formal_undecidable": (
        "形式校验仍缺少必要事实；补齐后复核。",
        "Formal validation still lacks necessary facts; supply them and review again.",
    ),
    "verification_blocked": (
        "复核未满足正文门；保留结论历史并继续调查。",
        "Verification did not satisfy the body gate; preserve Claim history and continue investigating.",
    ),
}


def _reopen(
    *,
    question_id: str,
    aspect: str,
    layer: LayerName,
    code: str,
    evidence_ids: Iterable[str] = (),
    read_errors: Iterable[str] = (),
    issue: _Issue | None = None,
    reason: Mapping[str, str] | None = None,
) -> VerificationReopen:
    ids = tuple(dict.fromkeys(str(item) for item in evidence_ids if item))
    if issue is not None:
        text = {"zh": issue.zh, "en": issue.en}
        ids = tuple(dict.fromkeys([*ids, *issue.evidence_ids]))
    else:
        zh, en = _REOPEN_TEXT.get(code, _REOPEN_TEXT["verification_blocked"])
        text = _reason_text(reason, (zh, en))
    return VerificationReopen(
        question_id=question_id,
        aspect=aspect,
        layer=layer,
        code=code,
        reason=Reason(code=code, text=LocalizedText.model_validate(text), evidence_ids=ids),
        required_evidence_ids=ids,
        read_errors=tuple(dict.fromkeys(str(item) for item in read_errors)),
    )


def _dedupe_reopens(values: Iterable[VerificationReopen]) -> tuple[VerificationReopen, ...]:
    result: list[VerificationReopen] = []
    seen: set[tuple[str, str, str, str]] = set()
    for item in values:
        key = (item.question_id, item.aspect, item.layer, item.code)
        if key not in seen:
            seen.add(key)
            result.append(item)
    return tuple(result)


def _issue_reopens(
    issues: list[_Issue],
    aspects: list[ReviewAspectInput],
) -> list[VerificationReopen]:
    questions = {item.aspect: item.question_id for item in aspects}
    return [
        _reopen(
            question_id=questions.get(item.aspect, "q_occurrence"),
            aspect=item.aspect,
            layer=item.layer,
            code=item.code,
            evidence_ids=item.evidence_ids,
            issue=item,
        )
        for item in issues
    ]


def _performed_reopens(
    record: ContentReviewRecord,
    aspects: list[ReviewAspectInput],
    issues: list[_Issue],
    independent_required: bool,
    judge_reason: Any,
) -> tuple[VerificationReopen, ...]:
    questions = {item.aspect: item.question_id for item in aspects}
    required = {item.aspect: item.required_evidence_ids for item in aspects}
    reopens = _issue_reopens(issues, aspects)
    for aspect in record.aspects:
        for layer_name in ("formal", "content", "reasoning"):
            layer = getattr(aspect, layer_name)
            if layer.execution_status == "performed" and layer.verdict == "supported":
                continue
            verdict = layer.verdict
            if verdict == "unsupported":
                code = f"{layer_name}_unsupported"
            elif verdict == "undecidable":
                code = f"{layer_name}_undecidable"
            else:
                code = "reviewer_unavailable"
            matching = next((
                item for item in issues
                if item.aspect == aspect.aspect and item.layer == layer_name
            ), None)
            if matching is not None:
                code = matching.code
            reopens.append(_reopen(
                question_id=questions.get(aspect.aspect, "q_occurrence"),
                aspect=aspect.aspect,
                layer=layer_name,
                code=code,
                evidence_ids=required.get(aspect.aspect, []),
                issue=matching,
                reason=judge_reason if isinstance(judge_reason, Mapping) else None,
            ))
    if independent_required and record.independent.independence.status != "independent":
        reopens.append(_reopen(
            question_id=next(iter(questions.values()), "q_occurrence"),
            aspect="independence",
            layer="independent",
            code="not_independent",
            evidence_ids=record.independent.evidence_ids,
        ))
    if not record.body_eligible and not reopens:
        reopens.append(_reopen(
            question_id=next(iter(questions.values()), "q_occurrence"),
            aspect="occurrence",
            layer="content",
            code="verification_blocked",
            evidence_ids=record.content.evidence_ids,
        ))
    return _dedupe_reopens(reopens)


def _unperformed_reopens(
    request: Any,
    aspects: list[ReviewAspectInput],
    issues: list[_Issue],
    *,
    judge_available: bool,
) -> tuple[VerificationReopen, ...]:
    reopens = _issue_reopens(issues, aspects)
    questions = {item.aspect: item.question_id for item in aspects}
    default_question = next(iter(questions.values()), "q_occurrence")
    errors = list(request.read_errors)
    citation_errors = [item for item in errors if item.startswith("citation_")]
    if citation_errors:
        reopens.append(_reopen(
            question_id=default_question,
            aspect="occurrence",
            layer="formal",
            code="citation_inaccessible",
            evidence_ids=request.claim.get("evidence_ids") or [],
            read_errors=citation_errors,
        ))
    missing = [item for item in errors if not item.startswith("citation_")]
    if missing:
        missing_ids = [item.split(":", 1)[-1] for item in missing]
        reopens.append(_reopen(
            question_id=default_question,
            aspect="content",
            layer="content",
            code="evidence_read_missing",
            evidence_ids=missing_ids,
            read_errors=missing,
        ))
    if not judge_available:
        reopens.append(_reopen(
            question_id=default_question,
            aspect="content",
            layer="content",
            code="reviewer_unavailable",
            evidence_ids=[read.evidence_id for read in request.reads],
        ))
    return _dedupe_reopens(reopens)


def _evidence_kind(read: EvidenceRead) -> str:
    evidence_id = read.evidence_id
    if evidence_id.startswith("mea_") or (isinstance(read.content, Mapping) and "measurement" in read.content):
        return "measurement"
    if evidence_id.startswith("rel_"):
        return "relation"
    if evidence_id.startswith("cov_"):
        return "coverage"
    if evidence_id.startswith(("art_", "artifact_")):
        return "artifact"
    return "observation"


def _graph_layer(layer: VerificationLayerResult, reviewer: ReviewerIdentity) -> dict[str, Any]:
    reviewer_kind = {
        "measurement": "deterministic",
        "model": "model",
        "sensor": "sensor",
        "human": "human",
    }[reviewer.kind]
    return {
        "execution_status": layer.execution_status,
        "verdict": layer.verdict,
        "method": layer.method,
        "version": layer.version,
        "evidence_ids": list(layer.evidence_ids),
        "reads": [{
            "evidence_ref": {"kind": _evidence_kind(read), "id": read.evidence_id},
            "artifact_ref": read.artifact_ref.model_dump(mode="json"),
            "read_status": read.read_status,
        } for read in layer.reads],
        "limitations": [item.model_dump(mode="json") for item in layer.limitations],
        "reviewer": {
            "kind": reviewer_kind,
            "reviewer_id": reviewer.reviewer_id,
            "version": reviewer.prompt_id,
            "context_hash": reviewer.context_hash,
        },
        "checked_at": layer.checked_at.isoformat() if layer.checked_at else None,
        "independence": layer.independence.model_dump(mode="json"),
    }


def verification_record_payload(
    record: ContentReviewRecord,
    reviewer: ReviewerIdentity,
) -> dict[str, Any]:
    """Adapt eval review to the existing graph schema without changing contracts."""

    return {
        "verification_id": record.verification_id,
        "claim_id": record.claim_id,
        "revision": record.revision,
        "as_of": record.as_of.isoformat(),
        "formal": _graph_layer(record.formal, reviewer),
        "content": _graph_layer(record.content, reviewer),
        "reasoning": _graph_layer(record.reasoning, reviewer),
        "independent": _graph_layer(record.independent, reviewer),
        "aspects": [{
            "aspect": aspect.aspect,
            "required_evidence_ids": list(aspect.required_evidence_ids),
            "formal": _graph_layer(aspect.formal, reviewer),
            "content": _graph_layer(aspect.content, reviewer),
            "reasoning": _graph_layer(aspect.reasoning, reviewer),
            "reopen_question_ids": list(aspect.reopen_question_ids),
        } for aspect in record.aspects],
    }


def _pending_aspect(
    aspect: ReviewAspectInput,
    formal: VerificationLayerResult,
    pending: VerificationLayerResult,
) -> AspectVerificationResult:
    evidence_ids = [
        read.evidence_id for read in formal.reads if read.evidence_id in aspect.required_evidence_ids
    ]
    reads = [read for read in formal.reads if read.evidence_id in evidence_ids]
    formal_aspect = formal.model_copy(update={"evidence_ids": evidence_ids, "reads": reads})
    return AspectVerificationResult(
        aspect=aspect.aspect,
        required_evidence_ids=list(aspect.required_evidence_ids),
        formal=formal_aspect,
        content=pending,
        reasoning=pending,
        reopen_question_ids=[aspect.question_id] if formal_aspect.verdict == "unsupported" else [],
    )


# ---------------------------------------------------------------------------
# Public orchestration
# ---------------------------------------------------------------------------
def verify_claim(
    claim: Claim | Mapping[str, Any],
    *,
    tenant_id: str,
    user_id: str,
    evidence_resolver: ContentEvidenceResolver,
    producer: ProducerIdentity | Mapping[str, Any],
    reviewer: ReviewerIdentity | Mapping[str, Any],
    judge: Callable[[dict[str, Any]], Any] | None,
    action: ActionInstance | ActionState | InstanceLedgerEntry | Mapping[str, Any] | None = None,
    segment: TemporalSegment | Mapping[str, Any] | None = None,
    segmentation: TemporalSegmentationResult | Mapping[str, Any] | None = None,
    boundary_refinements: Iterable[BoundaryRefinement | Mapping[str, Any]] = (),
    citations: Iterable[Citation | Mapping[str, Any]] = (),
    citation_results: Iterable[CitationResolution | Mapping[str, Any]] | None = None,
    citation_resolver: CitationResolver | None = None,
    expected_media_hashes: Mapping[str, str] | None = None,
    aspect_questions: Mapping[str, str] | None = None,
    independent_required: bool = True,
    checked_at: datetime | str,
) -> SessionVerificationResult:
    """Verify one proposed body Claim against actual scoped content.

    ``judge`` is a multimodal adapter, not a text-only second answer.  It is
    called only when all required reads are available and receives each actual
    ``EvidenceRead``.  Missing judges/reads never become negative content or a
    successful review.  All non-supported/not-performed body paths return
    structured bilingual reopens.
    """

    if not tenant_id or not user_id:
        raise ValueError("tenant_id and user_id are required")
    producer_identity = producer if isinstance(producer, ProducerIdentity) else ProducerIdentity.model_validate(producer)
    reviewer_identity = reviewer if isinstance(reviewer, ReviewerIdentity) else ReviewerIdentity.model_validate(reviewer)
    checked = _at(checked_at)
    claim_data = _claim_data(claim)
    if not claim_data.get("claim_id"):
        raise ValueError("claim_id is required")
    subject = _parse_subject(claim_data, action, segment, segmentation, boundary_refinements)
    aspects = _aspect_inputs(claim_data, subject, aspect_questions or {})
    resolved_citations = _citation_results(
        claim_data,
        citations,
        citation_results,
        citation_resolver,
        expected_media_hashes,
        tenant_id,
        user_id,
    )
    request = build_content_review_input(
        claim=claim_data,
        citation_results=resolved_citations,
        aspects=aspects,
        original_context=producer_identity.as_eval_context(),
        resolver=evidence_resolver,
        tenant_id=tenant_id,
        user_id=user_id,
    )
    reads = {read.evidence_id: read for read in request.reads}
    issues = list(subject.issues)
    issues.extend(_validate_frame_and_window_bindings(claim_data, subject, reads))
    issues.extend(_validate_actor_roi_and_measurements(claim_data, subject, reads))
    issues.extend(_boundary_issues(subject, reads))
    if any(error.startswith("citation_") for error in request.read_errors):
        issues.append(_issue(
            "citation_inaccessible",
            "occurrence",
            "formal",
            "引用不存在、越权或未通过源帧/产物/覆盖校验。",
            "A citation is missing, unauthorized or failed source-frame/artifact/coverage validation.",
            claim_data.get("citation_ids") or [],
        ))
    # De-duplicate repeated raw action/segment validation findings.
    issues = list({(
        item.code,
        item.aspect,
        item.layer,
        item.evidence_ids,
    ): item for item in issues}.values())
    formal, reasoning = _formal_and_reasoning_verdicts(aspects, issues)
    reviewer_context = reviewer_identity.as_eval_context()
    method = f"{VERIFICATION_METHOD}.{reviewer_identity.method_id}"
    judge_available = judge is not None
    judgement: dict[str, Any] | None = None
    judge_error = False
    if judge is not None and request.input_complete:
        context = _judge_context(
            claim_data,
            subject,
            aspects,
            resolved_citations,
            request.reads,
            reviewer_identity,
        )
        try:
            judgement = _parse_judge_response(judge(context))
        except Exception:  # noqa: BLE001 - model/adapter failure is an honest unreviewed result
            judge_error = True
        if judgement is None:
            judge_error = True

    if not request.input_complete or judge is None or judge_error:
        # 051 follow-up: make the unreviewed trigger auditable (codes only, VIII).
        _LOG.warning(
            "content review unreviewed: claim=%s input_complete=%s judge_available=%s "
            "judge_error=%s read_errors=%s",
            claim_data.get("claim_id"), request.input_complete, judge is not None,
            judge_error, list(request.read_errors)[:8],
        )
        record = unreviewed_content_review(
            request,
            method=method,
            version=VERIFICATION_VERSION,
            reviewer=reviewer_context,
            as_of=checked,
        )
        formal_overall = _worst(formal.values())
        if record.citations_accessible is False:
            formal_overall = "unsupported"
        formal_layer = record.formal.model_copy(update={
            "verdict": formal_overall,
            "method": method,
            "limitations": [
                EvalLocalizedText.model_validate(item)
                for item in _limitations(None, issues)
            ],
        })
        pending = record.content
        aspect_rows = [
            _pending_aspect(
                aspect,
                formal_layer.model_copy(update={"verdict": formal[aspect.aspect]}),
                pending,
            )
            for aspect in aspects
        ]
        record = record.model_copy(update={
            "formal": formal_layer,
            "aspects": aspect_rows,
            "body_eligible": False,
            "report_complete": False,
        })
        reopens = _unperformed_reopens(
            request,
            aspects,
            issues,
            judge_available=judge_available and not judge_error,
        )
        if judge_error and not any(item.code == "reviewer_unavailable" for item in reopens):
            reopens = _dedupe_reopens([*reopens, _reopen(
                question_id=aspects[0].question_id,
                aspect="content",
                layer="content",
                code="reviewer_unavailable",
                evidence_ids=list(reads),
            )])
        return SessionVerificationResult(
            evaluation=record,
            producer=producer_identity,
            reviewer=reviewer_identity,
            reopens=reopens,
        )

    assert judgement is not None
    judge_aspects = judgement["aspects"]
    aspect_verdicts: dict[str, dict[str, Verdict]] = {}
    for aspect in aspects:
        reviewed = judge_aspects.get(aspect.aspect)
        if reviewed is None and len(aspects) == 1:
            reviewed = judge_aspects.get("<aspect>") or judge_aspects.get("default")
        if reviewed is None:
            reviewed = {"content": "undecidable", "reasoning": "undecidable"}
        aspect_verdicts[aspect.aspect] = {
            "formal": formal[aspect.aspect],
            "content": reviewed["content"],
            "reasoning": _worst([reviewed["reasoning"], reasoning[aspect.aspect]]),
        }
    resolution = judgement.get("resolution")
    if subject.segment_data:
        if resolution is None:
            resolution = {"content": "undecidable", "reasoning": "undecidable"}
        occurrence = aspect_verdicts.get("occurrence")
        if occurrence is not None:
            occurrence["content"] = _worst([occurrence["content"], resolution["content"]])
            occurrence["reasoning"] = _worst([occurrence["reasoning"], resolution["reasoning"]])
    content_overall = _worst(
        [value["content"] for value in aspect_verdicts.values()]
        + ([resolution["content"]] if subject.segment_data and resolution else [])
    )
    reasoning_overall = _worst(
        [value["reasoning"] for value in aspect_verdicts.values()]
        + ([resolution["reasoning"]] if subject.segment_data and resolution else [])
    )
    formal_overall = _worst(formal.values())
    reason = _reason_text(
        judgement.get("reason"),
        ("实际分面复核已完成。", "Actual aspect review completed."),
    )
    record = adjudicate_content_support(
        request,
        verdict=content_overall,
        formal_verdict=formal_overall,
        reasoning_verdict=reasoning_overall,
        reviewer=reviewer_context,
        method=method,
        version=VERIFICATION_VERSION,
        reason=reason,
        limitations=_limitations(judgement, issues),
        checked_at=checked,
        aspect_verdicts=aspect_verdicts,
        require_independent=independent_required,
    )
    reopens = _performed_reopens(
        record,
        aspects,
        issues,
        independent_required,
        reason,
    )
    return SessionVerificationResult(
        evaluation=record,
        producer=producer_identity,
        reviewer=reviewer_identity,
        reopens=reopens,
        judge_verdicts=deepcopy(judgement),
    )


def _graph_reviewer(identity: ReviewerIdentity) -> dict[str, Any]:
    kind = {
        "measurement": "deterministic",
        "model": "model",
        "sensor": "sensor",
        "human": "human",
    }[identity.kind]
    return {
        "kind": kind,
        "reviewer_id": identity.reviewer_id,
        "version": identity.prompt_id,
        "context_hash": identity.context_hash,
    }


def apply_verification(
    claim: Claim | Mapping[str, Any],
    result: SessionVerificationResult,
    *,
    new_claim_id: str | None = None,
    recorded_at: datetime | str | None = None,
) -> Claim:
    """Append a Claim revision; never overwrite the reviewed historical Claim.

    A supported review does not promote ``suspected`` to ``confirmed``.  Any
    unsupported, undecidable or not-performed layer makes the new head
    ``unreviewed`` with ``body_eligible=False``.  The correction records both
    sides of the revision and the actual evidence used by the reviewer.
    """

    if not isinstance(result, SessionVerificationResult):
        raise TypeError("result must be a SessionVerificationResult")
    current = claim if isinstance(claim, Claim) else Claim.model_validate(claim)
    revision = current.revision + 1
    claim_id = new_claim_id or f"clm_{current.claim_id.removeprefix('clm_')}_r{revision}"
    at = result.evaluation.as_of if recorded_at is None else _at(recorded_at)
    basis = list(dict.fromkeys([
        *result.evaluation.content.evidence_ids,
        *current.evidence_ids,
    ]))
    if not basis:
        raise ValueError("a correction requires actual or declared evidence ids")
    if result.reopens:
        reason = result.reopens[0].reason.text.model_dump(mode="json")
    else:
        # 051 T019/L4 (A1): the correction reason must state exactly which layers
        # supported the Claim.  When independence was not established (e.g. a
        # single-model deployment reviewed under a non-independent body policy),
        # never write that independence review supported the conclusion (V).
        ind_layer = result.evaluation.independent
        independent_supported = bool(
            ind_layer.execution_status == "performed"
            and ind_layer.verdict == "supported"
            and ind_layer.independence.status == "independent"
        )
        if independent_supported:
            reason = {
                "zh": "形式、实际内容、推理与独立性分面复核支持该结论；保留原 Claim 状态，不自动确认。",
                "en": "Formal, actual-content, reasoning and independence review support the Claim; its status is not auto-confirmed.",
            }
        else:
            reason = {
                "zh": "形式、实际内容与推理复核支持该结论；未获得独立复核背书（独立层事实见复核记录），保留原 Claim 状态，不自动确认。",
                "en": "Formal, actual-content and reasoning review support the Claim; no independent endorsement was obtained (see the independence layer record). Its status is not auto-confirmed.",
            }
    correction = Correction(
        from_claim_ids=[current.claim_id],
        to_claim_id=claim_id,
        reason=reason,
        basis_evidence_ids=basis,
        reviewer=Reviewer.model_validate(_graph_reviewer(result.reviewer)),
    )
    payload = current.model_dump(mode="python")
    payload.update({
        "claim_id": claim_id,
        "revision": revision,
        "supersedes": [current.claim_id],
        "as_of": result.evaluation.as_of,
        "recorded_at": at,
        "status": result.evaluation.after_status,
        "verification_ids": list(dict.fromkeys([
            *current.verification_ids,
            result.verification_id,
        ])),
        "body_eligible": result.body_eligible,
        "correction": correction,
    })
    return Claim.model_validate(payload)


def citation_content_support(result: SessionVerificationResult) -> str:
    """Project only formal/content/reasoning support, not reviewer independence."""

    layers = (
        result.evaluation.formal,
        result.evaluation.content,
        result.evaluation.reasoning,
    )
    if any(layer.execution_status != "performed" for layer in layers):
        return "not_checked"
    if any(layer.verdict == "unsupported" for layer in layers):
        return "unsupported"
    if any(layer.verdict != "supported" for layer in layers):
        return "undecidable"
    return "supported"


def apply_verification_to_citation(
    citation: Citation | Mapping[str, Any],
    result: SessionVerificationResult,
) -> Citation:
    """Attach the review to a Citation without conflating access and support."""

    current = citation if isinstance(citation, Citation) else Citation.model_validate(citation)
    support = citation_content_support(result)
    access_state = "accessible" if result.evaluation.citations_accessible else "inaccessible"
    locators = [
        item.model_copy(update={"access_state": access_state})
        for item in current.locators
    ]
    return current.model_copy(update={
        "content_support": support,
        "verification_ids": list(dict.fromkeys([
            *current.verification_ids,
            result.verification_id,
        ])),
        "locators": locators,
    })


# Explicit domain alias; roles.verifier exposes a lazy compatibility wrapper.
verify_session_claim = verify_claim


__all__ = [
    "VERIFICATION_METHOD",
    "VERIFICATION_VERSION",
    "ProducerIdentity",
    "ReviewerIdentity",
    "SessionVerificationResult",
    "VerificationReopen",
    "apply_verification",
    "apply_verification_to_citation",
    "citation_content_support",
    "verification_record_payload",
    "verify_claim",
    "verify_session_claim",
]
