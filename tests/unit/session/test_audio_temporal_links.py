"""043 audio/video temporal links, typed claims and append-only withdrawal."""
from __future__ import annotations

from datetime import UTC, datetime
import uuid

import pytest

from panoptes.evidence.adapters import asr_observation, visual_observation
from panoptes.evidence.audio import (
    active_audio_visual_claims,
    append_audio_visual_claim,
    build_audio_visual_claim,
    diarization_capability_gap,
    link_audio_visual,
    transcript_evidence,
    withdraw_audio_visual_claim,
)
from panoptes.evidence.graph import EvidenceGraph, MethodRef
from panoptes.media.audio import (
    AudioWindow,
    BackendCost,
    BackendIdentity,
    SpeakerStatus,
    TranscriptionStatus,
    normalize_transcript,
)

T0 = datetime(2026, 11, 17, 1, 0, tzinfo=UTC)
T1 = datetime(2026, 11, 17, 1, 1, tzinfo=UTC)
T2 = datetime(2026, 11, 17, 1, 2, tzinfo=UTC)
OWNER = {"tenant_id": "tenant_a", "user_id": "user_a"}
IDENTITY = BackendIdentity(
    backend_id="fixture.asr", backend_version="1", model_id="fixture",
    model_version="1", weights_hash="a" * 64, parameters_hash="b" * 64,
)
METHOD = MethodRef(
    capability_id="fixture.visual", capability_version="1", provider_id="fixture",
    provider_version="1", parameters_hash="visual-fixture",
)
CONTEXT = {
    "investigation_id": "inv_av",
    **OWNER,
    "source_id": "video_a",
    "content_hash": "c" * 64,
    "timebase_id": "tb_a",
    "timebase_version": "pts-v1",
    "question_id": "q_av",
    "tool_invocation_id": "call_av",
}


def ids(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


def complete_outcome():
    return normalize_transcript(
        {
            "status": "ok", "complete": True, "language": "en",
            "segments": [{
                "segment_id": "seg_a", "t_start": 1.0, "t_end": 3.0, "text": "open the gate",
                "words": [
                    {"t_start": 1.0, "t_end": 1.4, "text": "open"},
                    {"t_start": 1.5, "t_end": 1.9, "text": "the"},
                    {"t_start": 2.0, "t_end": 3.0, "text": "gate"},
                ],
            }],
        },
        identity=IDENTITY,
        requested=AudioWindow(t_start=0.0, t_end=4.0),
        attempted=[AudioWindow(t_start=0.0, t_end=4.0)],
        cost=BackendCost.local(cpu_s=1.0, wall_s=1.1, audio_s=4.0),
    )


def visual(*, start=0.0, end=4.0, source_id="video_a", timebase_version="pts-v1"):
    return visual_observation(
        {"answer": "one anonymous person is visible", "validity": "valid"},
        observation_id="obs_visual",
        investigation_id="inv_av",
        **OWNER,
        tool_invocation_id="call_visual",
        source_id=source_id,
        content_hash="c" * 64,
        window={
            "t_start": start, "t_end": end,
            "timebase_id": "tb_a", "timebase_version": timebase_version,
        },
        timestamps=[(start + end) / 2],
        roi={
            "kind": "full_frame", "coordinate_space": "not_applicable",
            "target_entity_ids": ["ent_main"], "target_tracklet_ids": ["trk_main"],
        },
        method=METHOD,
        created_at=T0,
    )


def graph() -> EvidenceGraph:
    return EvidenceGraph(
        evidence_graph_id="evg_av", investigation_id="inv_av", **OWNER,
        revision=1, as_of=T0, status="active", policy_version="1",
    )


def test_overlap_links_both_modalities_without_guessing_main_person_as_speaker() -> None:
    evidence = transcript_evidence(complete_outcome(), **CONTEXT)
    links = link_audio_visual(evidence, [visual()], id_factory=ids, as_of=T0)

    assert evidence.complete is True
    assert len(evidence.observations) == 1
    assert evidence.observations[0].observation_type == "asr"
    assert evidence.observations[0].modality == "audio"
    assert len(evidence.observations[0].timestamps) == 3
    assert len(evidence.coverage_observations) == 1
    coverage = evidence.coverage_observations[0]
    assert coverage.partition == "indexed"
    assert coverage.record_status == "committed"
    assert coverage.modality == "audio"
    assert coverage.roi.kind == "not_applicable"

    assert len(links) == 1
    link = links[0]
    assert link.speaker_status == SpeakerStatus.UNKNOWN
    assert link.speaker_label == "unknown"
    assert link.relation.relation_type == "temporal"
    assert link.relation.subject is None
    assert set(link.relation.evidence_ids) == {"obs_visual", evidence.observations[0].observation_id}
    assert link.window.t_start == 1.0
    assert link.window.t_end == 3.0


def test_non_overlap_and_timebase_mismatch_do_not_form_av_evidence() -> None:
    evidence = transcript_evidence(complete_outcome(), **CONTEXT)
    assert link_audio_visual(evidence, [visual(start=3.0, end=4.0)], id_factory=ids, as_of=T0) == ()
    assert link_audio_visual(
        evidence, [visual(timebase_version="other")], id_factory=ids, as_of=T0,
    ) == ()


def test_diarization_candidate_requires_explicit_anonymous_entity_evidence() -> None:
    evidence = transcript_evidence(complete_outcome(), **CONTEXT)
    picture = visual()
    diarization = asr_observation(
        {
            "diarization": True,
            "speaker_label": "speaker_01",
            "entity_id": "ent_main",
            "tracklet_id": "trk_main",
            "candidate": True,
        },
        observation_id="obs_diarization",
        investigation_id="inv_av",
        **OWNER,
        tool_invocation_id="call_diarization",
        source_id="video_a",
        content_hash="c" * 64,
        window={
            "t_start": 1.0, "t_end": 3.0,
            "timebase_id": "tb_a", "timebase_version": "pts-v1",
        },
        timestamps=[1.0],
        roi={"kind": "not_applicable", "coordinate_space": "not_applicable"},
        modality="audio",
        method=IDENTITY.method_ref("diarization.local"),
        created_at=T0,
    )
    links = link_audio_visual(
        evidence, [picture], speaker_evidence=[diarization], id_factory=ids, as_of=T0,
    )
    assert links[0].speaker_status == SpeakerStatus.CANDIDATE
    assert links[0].speaker_label == "speaker_01"
    assert links[0].relation.relation_type == "speaker_candidate"
    assert links[0].relation.subject is not None
    assert links[0].relation.subject.entity_id == "ent_main"
    assert "obs_diarization" in links[0].relation.evidence_ids

    gap = diarization_capability_gap()
    assert gap.reason.zh and gap.reason.en
    unknown = link_audio_visual(evidence, [picture], id_factory=ids, as_of=T0)
    assert unknown[0].speaker_status == SpeakerStatus.UNKNOWN


def test_audio_visual_claim_has_two_sided_citations_and_withdrawal_is_append_only() -> None:
    evidence = transcript_evidence(complete_outcome(), **CONTEXT)
    picture = visual()
    link = link_audio_visual(evidence, [picture], id_factory=ids, as_of=T0)[0]
    bundle = build_audio_visual_claim(
        link,
        claim_id="clm_av1", claim_key="clk_av", question_id="q_av",
        as_of=T1, citation_access_state="accessible", citation_content_support="supported", id_factory=ids,
    )
    current = graph()
    current.add_observation(evidence.observations[0])
    current.add_observation(picture)
    append_audio_visual_claim(current, bundle)

    assert bundle.claim.status == "suspected"
    assert bundle.claim.body_eligible is True
    assert set(bundle.claim.evidence_ids) >= {
        evidence.observations[0].observation_id, picture.observation_id, link.relation.relation_id,
    }
    assert len(bundle.citations) == 2
    assert {citation.locators[0].source_id for citation in bundle.citations} == {"video_a"}
    assert {ref.kind for citation in bundle.citations for ref in citation.evidence_refs} >= {"observation", "relation"}
    assert "unknown" not in bundle.claim.statement.en.lower() or "speaker" in bundle.claim.statement.en.lower()
    assert "ent_main" not in bundle.claim.statement.en
    assert active_audio_visual_claims(current, T1) == [bundle.claim]

    withdrawn = withdraw_audio_visual_claim(
        current,
        claim_key="clk_av",
        claim_id="clm_av2",
        as_of=T2,
        reason={"zh": "音频证据被复核撤回。", "en": "The audio evidence was withdrawn on review."},
        reviewer={"kind": "human", "reviewer_id": "reviewer_a", "version": "1", "context_hash": None},
        basis_evidence_ids=[evidence.observations[0].observation_id],
    )

    assert withdrawn.revision == 2
    assert withdrawn.supersedes == ["clm_av1"]
    assert withdrawn.lifecycle_state == "withdrawn"
    assert withdrawn.body_eligible is False
    assert active_audio_visual_claims(current, T2) == []
    assert active_audio_visual_claims(current, T1) == [bundle.claim]
    assert len(current.claims) == 2
    assert current.claims[0].body_eligible is True


def test_citation_access_and_content_support_are_independent_gates() -> None:
    evidence = transcript_evidence(complete_outcome(), **CONTEXT)
    link = link_audio_visual(evidence, [visual()], id_factory=ids, as_of=T0)[0]
    accessible_only = build_audio_visual_claim(
        link, claim_id="clm_access", claim_key="clk_access", question_id="q_av",
        as_of=T1, citation_access_state="accessible", citation_content_support="not_checked",
        id_factory=ids,
    )
    assert accessible_only.claim.body_eligible is False
    assert all(citation.content_support == "not_checked" for citation in accessible_only.citations)

    supported_but_inaccessible = build_audio_visual_claim(
        link, claim_id="clm_inaccessible", claim_key="clk_inaccessible", question_id="q_av",
        as_of=T1, citation_access_state="inaccessible", citation_content_support="supported",
        id_factory=ids,
    )
    assert supported_but_inaccessible.claim.body_eligible is False


def test_withdrawal_requires_real_basis_and_current_revision() -> None:
    evidence = transcript_evidence(complete_outcome(), **CONTEXT)
    current = graph()
    current.add_observation(evidence.observations[0])
    with pytest.raises(ValueError, match="correction_evidence_required"):
        withdraw_audio_visual_claim(
            current, claim_key="clk_missing", claim_id="clm_x", as_of=T2,
            reason={"zh": "无理由", "en": "No reason"},
            reviewer={"kind": "human", "reviewer_id": "r", "version": "1", "context_hash": None},
            basis_evidence_ids=[],
        )
