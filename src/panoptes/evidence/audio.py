"""Typed ASR evidence, audio/video alignment and Claim withdrawal for 043.

No speaker is inferred from visual salience.  Temporal intersection is evidence
of temporal co-occurrence only.  A ``speaker_candidate`` relation additionally
requires explicit diarization evidence and a matching anonymous entity/tracklet
on the visual Observation.  Partial transcripts never create committed coverage.
"""
from __future__ import annotations

import uuid
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from ..media.audio import (
    AudioReason,
    CapabilityGap,
    SpeakerStatus,
    TranscriptionOutcome,
    TranscriptionStatus,
    stable_hash,
)
from .adapters import asr_observation
from .coverage import CoverageObservation, coverage_from_observation
from .graph import (
    Citation,
    CitationFrameRef,
    CitationLocator,
    Claim,
    ClaimPolicy,
    EntityEndpoint,
    EvidenceGraph,
    EvidenceRef,
    LocalizedText,
    MethodRef,
    Observation,
    Reason,
    Relation,
    Reviewer,
    Scope,
    TimeOrder,
    Window,
)


IdFactory = Callable[[str], str]


def _id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


class AudioEvidenceModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, arbitrary_types_allowed=True)


class TranscriptEvidence(AudioEvidenceModel):
    status: TranscriptionStatus
    complete: bool
    observations: tuple[Observation, ...] = ()
    coverage_observations: tuple[CoverageObservation, ...] = ()
    capability_gaps: tuple[CapabilityGap, ...] = ()


class AudioVisualLink(AudioEvidenceModel):
    audio_observation: Observation
    visual_observation: Observation
    window: Window
    relation: Relation
    speaker_status: SpeakerStatus
    speaker_label: str = "unknown"
    candidate_entity_ids: tuple[str, ...] = ()
    diarization_observation_id: str | None = None


class AudioVisualClaimBundle(AudioEvidenceModel):
    link: AudioVisualLink
    claim: Claim
    citations: tuple[Citation, ...]


def _at(value: datetime | str | None) -> datetime:
    if value is None:
        return datetime.now(UTC)
    if isinstance(value, str):
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError("aware datetime required")
        return parsed
    if value.tzinfo is None:
        raise ValueError("aware datetime required")
    return value


def _window(start: float, end: float, source: Window) -> Window:
    return Window(
        t_start=start,
        t_end=end,
        timebase_id=source.timebase_id,
        timebase_version=source.timebase_version,
    )


def transcript_evidence(
    outcome: TranscriptionOutcome,
    *,
    investigation_id: str,
    tenant_id: str,
    user_id: str,
    source_id: str,
    content_hash: str,
    timebase_id: str,
    timebase_version: str,
    question_id: str,
    tool_invocation_id: str | None,
    working_set_revision: int = 1,
    raw_artifact_refs: Sequence[Any] = (),
    created_at: datetime | str | None = None,
    id_factory: IdFactory = _id,
) -> TranscriptEvidence:
    """Project only a complete, word-timed transcript into committed evidence."""
    gaps = (outcome.capability_gap,) if outcome.capability_gap is not None else ()
    if not outcome.merge_allowed or outcome.transcript is None or outcome.backend is None:
        return TranscriptEvidence(
            status=outcome.status,
            complete=False,
            capability_gaps=gaps,
        )
    at = _at(created_at)
    observations: list[Observation] = []
    coverage: list[CoverageObservation] = []
    backend = outcome.backend
    for segment in outcome.transcript.segments:
        observation_id = id_factory("obs")
        raw = {
            "segment": segment.model_dump(mode="json"),
            "text": segment.text,
            "words": [word.model_dump(mode="json") for word in segment.words],
            "language": outcome.transcript.language,
            "speaker": "unknown",
            "speaker_status": SpeakerStatus.UNKNOWN.value,
            "transcript_complete": True,
            "backend": backend.model_dump(mode="json"),
            "backend_fingerprint": backend.fingerprint,
            "speech_coverage": outcome.transcript.coverage.model_dump(mode="json"),
            "cost": outcome.cost.usage(),
        }
        observation = asr_observation(
            raw,
            observation_id=observation_id,
            investigation_id=investigation_id,
            tenant_id=tenant_id,
            user_id=user_id,
            tool_invocation_id=tool_invocation_id,
            source_id=source_id,
            content_hash=content_hash,
            window={
                "t_start": segment.t_start,
                "t_end": segment.t_end,
                "timebase_id": timebase_id,
                "timebase_version": timebase_version,
            },
            timestamps=[{"t": word.t_start} for word in segment.words],
            roi={"kind": "not_applicable", "coordinate_space": "not_applicable"},
            modality="audio",
            method=backend.method_ref(),
            raw_artifact_refs=raw_artifact_refs,
            semantic_status="succeeded",
            created_at=at,
        )
        observations.append(observation)
        coverage.append(coverage_from_observation(
            observation,
            coverage_id=id_factory("cov"),
            question_id=question_id,
            partition="indexed",
            working_set_revision=working_set_revision,
            measurement_validity="not_applicable",
            record_status="committed",
            as_of=at,
        ))
    return TranscriptEvidence(
        status=outcome.status,
        complete=True,
        observations=tuple(observations),
        coverage_observations=tuple(coverage),
        capability_gaps=gaps,
    )


def diarization_capability_gap() -> CapabilityGap:
    return CapabilityGap(
        code="diarization_provider_missing",
        capability_id="diarization.local",
        reason=AudioReason(
            code="diarization_missing",
            zh="未配置真实说话人分离 Provider；说话人保持未知，不能按画面人物猜测。",
            en="No real diarization provider is configured; the speaker remains unknown and is not guessed from visible people.",
        ),
        alternatives=("configure_diarization_provider", "keep_speaker_unknown"),
    )


def _alignment_method() -> MethodRef:
    return MethodRef(
        capability_id="evidence.av_alignment",
        capability_version="panoptes.av_alignment@1",
        provider_id="panoptes.deterministic",
        provider_version="1",
        parameters_hash=stable_hash({
            "intersection": "half_open@1",
            "speaker_policy": "explicit_diarization_and_entity_binding@1",
        }),
    )


def _usable(observation: Observation) -> bool:
    return (
        observation.validity.state == "valid"
        and observation.semantic_status in {"succeeded", "not_applicable"}
    )


def _same_source(audio: Observation, visual: Observation) -> bool:
    return (
        audio.investigation_id == visual.investigation_id
        and audio.tenant_id == visual.tenant_id
        and audio.user_id == visual.user_id
        and audio.source_id == visual.source_id
        and audio.content_hash == visual.content_hash
        and audio.timebase_id == visual.timebase_id
        and audio.window.timebase_version == visual.window.timebase_version
    )


def _speaker_evidence(
    audio: Observation,
    visual: Observation,
    intersection: Window,
    speaker_evidence: Sequence[Observation],
) -> tuple[Observation, str, str, str] | None:
    candidates: list[tuple[Observation, str, str, str]] = []
    for item in speaker_evidence:
        if not _usable(item) or not _same_source(audio, item) or not _same_source(visual, item):
            continue
        fields = item.payload.fields
        if not fields.get("diarization") or not fields.get("candidate"):
            continue
        entity_id = str(fields.get("entity_id") or "")
        tracklet_id = str(fields.get("tracklet_id") or "")
        speaker_label = str(fields.get("speaker_label") or "")
        if not entity_id or not tracklet_id or not speaker_label:
            continue
        if entity_id not in visual.roi.target_entity_ids or tracklet_id not in visual.roi.target_tracklet_ids:
            continue
        if item.window.t_start > intersection.t_start or item.window.t_end < intersection.t_end:
            continue
        candidates.append((item, entity_id, tracklet_id, speaker_label))
    if len(candidates) != 1:
        # Multiple candidates are not resolved by choosing the most salient one.
        return None
    return candidates[0]


def link_audio_visual(
    evidence: TranscriptEvidence,
    visual_observations: Sequence[Observation],
    *,
    speaker_evidence: Sequence[Observation] = (),
    id_factory: IdFactory = _id,
    as_of: datetime | str,
) -> tuple[AudioVisualLink, ...]:
    """Link actual observations by half-open temporal intersection, never identity."""
    if not evidence.complete:
        return ()
    at = _at(as_of)
    links: list[AudioVisualLink] = []
    for audio in evidence.observations:
        for visual in visual_observations:
            if not _usable(audio) or not _usable(visual) or not _same_source(audio, visual):
                continue
            start = max(audio.window.t_start, visual.window.t_start)
            end = min(audio.window.t_end, visual.window.t_end)
            if end <= start:
                continue
            intersection = _window(start, end, audio.window)
            candidate = _speaker_evidence(audio, visual, intersection, speaker_evidence)
            evidence_ids = [audio.observation_id, visual.observation_id]
            subject = None
            speaker_status = SpeakerStatus.UNKNOWN
            speaker_label = "unknown"
            candidate_entity_ids: tuple[str, ...] = ()
            diarization_id = None
            relation_type = "temporal"
            predicate = "audio_visual_temporal_overlap"
            if candidate is not None:
                diarization, entity_id, tracklet_id, speaker_label = candidate
                diarization_id = diarization.observation_id
                evidence_ids.append(diarization_id)
                subject = EntityEndpoint(entity_id=entity_id, tracklet_id=tracklet_id)
                candidate_entity_ids = (entity_id,)
                speaker_status = SpeakerStatus.CANDIDATE
                relation_type = "speaker_candidate"
                predicate = "anonymous_speaker_candidate"
            relation = Relation(
                relation_id=id_factory("rel"),
                relation_type=relation_type,
                subject=subject,
                object=None,
                predicate=predicate,
                window=intersection,
                time_order=TimeOrder(
                    subject_window=audio.window,
                    object_window=visual.window,
                    order="overlap",
                    tolerance_s=0.0,
                    evidence_ids=[audio.observation_id, visual.observation_id],
                ),
                evidence_ids=evidence_ids,
                mechanism_evidence_ids=[],
                alternative_explanations=[],
                alternative_search=None,
                validity="valid",
                method=_alignment_method(),
                revision=1,
                as_of=at,
                supersedes=[],
            )
            links.append(AudioVisualLink(
                audio_observation=audio,
                visual_observation=visual,
                window=intersection,
                relation=relation,
                speaker_status=speaker_status,
                speaker_label=speaker_label,
                candidate_entity_ids=candidate_entity_ids,
                diarization_observation_id=diarization_id,
            ))
    return tuple(links)


def _claim_statement(link: AudioVisualLink) -> LocalizedText:
    start = f"{link.window.t_start:.3f}"
    end = f"{link.window.t_end:.3f}"
    if link.speaker_status == SpeakerStatus.UNKNOWN:
        return LocalizedText(
            zh=f"在 {start}–{end} 秒，语音转写与视觉观察具有时间交集；说话人未知，未按画面人物归因。",
            en=f"From {start} to {end} seconds, the transcript and visual observation overlap in time; the speaker is unknown and is not inferred from visible people.",
        )
    return LocalizedText(
        zh=f"在 {start}–{end} 秒，语音与画面存在匿名说话人候选关联；该关联未确认身份，仍需复核。",
        en=f"From {start} to {end} seconds, audio and video support an anonymous speaker candidate; identity is unconfirmed and review is still required.",
    )


def build_audio_visual_claim(
    link: AudioVisualLink,
    *,
    claim_id: str,
    claim_key: str,
    question_id: str,
    as_of: datetime | str,
    recorded_at: datetime | str | None = None,
    citation_access_state: Literal["accessible", "inaccessible", "not_checked"] = "not_checked",
    citation_content_support: Literal["supported", "unsupported", "undecidable", "not_checked"] = "not_checked",
    id_factory: IdFactory = _id,
) -> AudioVisualClaimBundle:
    """Build a suspected two-sided Claim and one typed Citation per modality."""
    at = _at(as_of)
    recorded = _at(recorded_at) if recorded_at is not None else at
    audio = link.audio_observation
    visual = link.visual_observation
    relation = link.relation
    evidence_ids = list(relation.evidence_ids)
    if relation.relation_id not in evidence_ids:
        evidence_ids.append(relation.relation_id)
    support = citation_content_support
    audio_citation = Citation(
        citation_id=id_factory("cit"),
        claim_id=claim_id,
        evidence_refs=[
            EvidenceRef(kind="observation", id=audio.observation_id),
            EvidenceRef(kind="relation", id=relation.relation_id),
        ],
        locators=[CitationLocator(
            source_id=audio.source_id,
            window=audio.window,
            frame_refs=[],
            roi=audio.roi,
            artifact_ref=audio.raw_artifact_refs[0] if audio.raw_artifact_refs else None,
            access_state=citation_access_state,
        )],
        content_support=support,
        verification_ids=[],
    )
    visual_citation = Citation(
        citation_id=id_factory("cit"),
        claim_id=claim_id,
        evidence_refs=[
            EvidenceRef(kind="observation", id=visual.observation_id),
            EvidenceRef(kind="relation", id=relation.relation_id),
        ],
        locators=[CitationLocator(
            source_id=visual.source_id,
            window=visual.window,
            frame_refs=[CitationFrameRef(
                t=point.t,
                frame_no=point.frame_no,
                source_frame=point.source_frame,
            ) for point in visual.timestamps],
            roi=visual.roi,
            artifact_ref=visual.raw_artifact_refs[0] if visual.raw_artifact_refs else None,
            access_state=citation_access_state,
        )],
        content_support=support,
        verification_ids=[],
    )
    policy = ClaimPolicy(
        claim_type="scene_attribute",
        policy_ref="policy.av_temporal@1",
        measurement_requirement="not_applicable",
        measurement_not_applicable_reason=Reason(
            code="av_alignment_not_measurement",
            text=LocalizedText(
                zh="音视时间交集是观察关联，不是物理量测量；说话人归因另需独立证据。",
                en="Audio/video temporal overlap is an observational link, not a physical measurement; speaker attribution needs separate evidence.",
            ),
            evidence_ids=evidence_ids,
        ),
        negative_assessment_ref=None,
        triplet_required=False,
    )
    claim = Claim(
        claim_id=claim_id,
        claim_key=claim_key,
        revision=1,
        supersedes=[],
        as_of=at,
        recorded_at=recorded,
        statement=_claim_statement(link),
        claim_type="scene_attribute",
        status="suspected",
        lifecycle_state="active",
        scope=Scope(
            source_ids=[audio.source_id],
            windows=[link.window],
            rois=[audio.roi, visual.roi],
        ),
        question_ids=[question_id],
        evidence_ids=evidence_ids,
        citation_ids=[audio_citation.citation_id, visual_citation.citation_id],
        evidence_policy=policy,
        verification_ids=[],
        alternative_hypothesis_ids=[],
        conflicts=[],
        body_eligible=citation_access_state == "accessible" and citation_content_support == "supported",
        correction=None,
    )
    return AudioVisualClaimBundle(
        link=link,
        claim=claim,
        citations=(audio_citation, visual_citation),
    )


def append_audio_visual_claim(graph: EvidenceGraph, bundle: AudioVisualClaimBundle) -> None:
    """Append relation → citations → Claim to an existing typed projection."""
    graph.add_relation(bundle.link.relation)
    for citation in bundle.citations:
        graph.add_citation(citation)
    graph.add_claim(bundle.claim)


def active_audio_visual_claims(graph: EvidenceGraph, as_of: datetime | str) -> list[Claim]:
    """Current body-eligible AV heads at a knowledge cutoff; withdrawn history stays readable."""
    return [
        item for item in graph.claims_as_of(_at(as_of))
        if item.evidence_policy.policy_ref == "policy.av_temporal@1"
        and item.lifecycle_state == "active"
        and item.body_eligible
    ]


def withdraw_audio_visual_claim(
    graph: EvidenceGraph,
    *,
    claim_key: str,
    claim_id: str,
    as_of: datetime | str,
    reason: LocalizedText | dict[str, str],
    reviewer: Reviewer | dict[str, Any],
    basis_evidence_ids: Sequence[str],
) -> Claim:
    """Append a withdrawn revision; never mutate or delete the previous Claim."""
    if not basis_evidence_ids:
        raise ValueError("correction_evidence_required")
    candidates = [item for item in graph.claims if item.claim_key == claim_key]
    if not candidates:
        raise ValueError("claim_not_found")
    head = max(candidates, key=lambda item: item.revision)
    if head.lifecycle_state == "withdrawn":
        raise ValueError("claim_already_withdrawn")
    at = _at(as_of)
    payload = head.model_dump(mode="json")
    payload.update({
        "claim_id": claim_id,
        "revision": head.revision + 1,
        "supersedes": [head.claim_id],
        "as_of": at.isoformat(),
        "recorded_at": at.isoformat(),
        "lifecycle_state": "withdrawn",
        "body_eligible": False,
        "correction": {
            "from_claim_ids": [head.claim_id],
            "to_claim_id": claim_id,
            "reason": reason,
            "basis_evidence_ids": list(basis_evidence_ids),
            "reviewer": reviewer,
        },
    })
    withdrawn = Claim.model_validate(payload)
    graph.add_claim(withdrawn)
    return withdrawn


__all__ = [
    "AudioVisualClaimBundle",
    "AudioVisualLink",
    "TranscriptEvidence",
    "active_audio_visual_claims",
    "append_audio_visual_claim",
    "build_audio_visual_claim",
    "diarization_capability_gap",
    "link_audio_visual",
    "transcript_evidence",
    "withdraw_audio_visual_claim",
]
