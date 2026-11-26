"""043 T133 optional diarization Provider; unknown is never inferred from pixels."""
from __future__ import annotations

import pytest

from panoptes.capabilities.providers import diarization
from panoptes.media.audio import (
    AudioWindow,
    BackendCost,
    BackendIdentity,
    CancellationToken,
    SpeakerStatus,
    TranscriptionStatus,
    normalize_transcript,
)


ASR_IDENTITY = BackendIdentity(
    backend_id="fixture.asr",
    backend_version="1",
    model_id="fixture-whisper",
    model_version="1",
    weights_hash="a" * 64,
    parameters_hash="b" * 64,
)
DIARIZATION_IDENTITY = BackendIdentity(
    backend_id="fixture.diarization",
    backend_version="2.3.4",
    model_id="anonymous-speakers",
    model_version="weights-v2",
    weights_hash="c" * 64,
    parameters_hash="d" * 64,
)


def outcome():
    return normalize_transcript(
        {
            "status": "ok",
            "complete": True,
            "segments": [{
                "segment_id": "seg_a",
                "t_start": 0.0,
                "t_end": 2.0,
                "text": "hello there",
                "words": [
                    {"t_start": 0.0, "t_end": 0.8, "text": "hello"},
                    {"t_start": 1.0, "t_end": 2.0, "text": "there"},
                ],
            }],
        },
        identity=ASR_IDENTITY,
        requested=AudioWindow(t_start=0.0, t_end=4.0),
        attempted=[AudioWindow(t_start=0.0, t_end=4.0)],
        cost=BackendCost.local(cpu_s=0.2, wall_s=0.3, audio_s=4.0),
    )


class FakeDiarizationBackend:
    def __init__(self, turns=None, exc: Exception | None = None) -> None:
        self.turns = list(turns or [])
        self.exc = exc
        self.calls = 0

    def identity(self) -> BackendIdentity:
        return DIARIZATION_IDENTITY

    def diarize(self, **_kwargs):
        self.calls += 1
        if self.exc is not None:
            raise self.exc
        return {"status": "ok", "complete": True, "turns": self.turns}


def test_unconfigured_provider_is_a_structured_gap_and_never_invokes_paid_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("PANOPTES_DIARIZATION_BACKEND", raising=False)
    monkeypatch.setattr(
        diarization,
        "_import_backend",
        lambda _spec: pytest.fail("unconfigured diarization must not import or call a backend"),
    )

    provider, gap = diarization.load_diarization_provider()
    result = diarization.apply_diarization(outcome(), provider=provider)

    assert provider is None
    assert gap is not None and gap.code == "diarization_provider_missing"
    assert result.status == TranscriptionStatus.SUCCEEDED
    assert result.speaker_status == SpeakerStatus.UNKNOWN
    assert result.speaker_state == "speaker_unknown"
    assert result.transcript is not None
    assert result.transcript.segments[0].speaker == "unknown"
    assert result.capability_gap is not None
    assert result.capability_gap.code == "diarization_provider_missing"
    assert result.reason.zh and result.reason.en
    assert result.provider is None
    assert result.provider_cost.model_calls == 0


def test_real_optional_provider_emits_only_anonymous_candidates_with_version_and_cost() -> None:
    backend = FakeDiarizationBackend([
        {
            "t_start": 0.0,
            "t_end": 2.0,
            "speaker_label": "speaker_01",
            "candidate": True,
            "entity_id": "ent_anonymous",
            "tracklet_id": "trk_anonymous",
        },
    ])
    provider = diarization.DiarizationProvider(backend)

    result = diarization.apply_diarization(outcome(), provider=provider)

    assert backend.calls == 1
    assert result.status == TranscriptionStatus.SUCCEEDED
    assert result.speaker_status == SpeakerStatus.CANDIDATE
    assert result.speaker_state == "speaker_candidate"
    assert result.identity_confirmed is False
    assert result.provider == DIARIZATION_IDENTITY
    assert result.provider_cost.audio_s == 4.0
    segment = result.transcript.segments[0]
    assert segment.speaker == "speaker_01"
    assert segment.speaker_candidates == ("speaker_01",)
    assert result.turns[0].entity_id == "ent_anonymous"
    assert result.turns[0].tracklet_id == "trk_anonymous"
    assert result.turns[0].candidate is True


def test_provider_failure_preserves_transcript_and_downgrades_speaker_to_unknown() -> None:
    backend = FakeDiarizationBackend(exc=RuntimeError("sidecar unavailable"))
    provider = diarization.DiarizationProvider(backend)

    result = diarization.apply_diarization(outcome(), provider=provider)

    assert result.status == TranscriptionStatus.SUCCEEDED
    assert result.speaker_status == SpeakerStatus.UNKNOWN
    assert result.speaker_state == "speaker_unknown"
    assert result.transcript.segments[0].speaker == "unknown"
    assert result.provider_error == "diarization_failed"
    assert result.provider == DIARIZATION_IDENTITY
    assert result.provider_cost.wall_s is not None


@pytest.mark.parametrize("turn", [
    {"t_start": 0.0, "t_end": 2.0, "speaker_label": "main_person", "candidate": True},
    {"t_start": 0.0, "t_end": 2.0, "speaker_label": "speaker_01", "candidate": False},
    {"t_start": 0.0, "t_end": 2.0, "speaker_label": "speaker_01", "candidate": True,
     "entity_id": "ent_without_tracklet"},
])
def test_invalid_or_unbound_attribution_cannot_become_a_speaker_claim(turn) -> None:
    provider = diarization.DiarizationProvider(FakeDiarizationBackend([turn]))

    result = diarization.apply_diarization(outcome(), provider=provider)

    assert result.speaker_status == SpeakerStatus.UNKNOWN
    assert result.transcript.segments[0].speaker == "unknown"
    assert result.identity_confirmed is False
    assert result.provider_error in {
        "diarization_candidate_required",
        "diarization_binding_required",
        "diarization_label_not_anonymous",
    }


def test_overlapping_candidates_are_not_resolved_by_visual_salience() -> None:
    backend = FakeDiarizationBackend([
        {"t_start": 0.0, "t_end": 2.0, "speaker_label": "speaker_01", "candidate": True,
         "entity_id": "ent_a", "tracklet_id": "trk_a"},
        {"t_start": 0.0, "t_end": 2.0, "speaker_label": "speaker_02", "candidate": True,
         "entity_id": "ent_b", "tracklet_id": "trk_b"},
    ])
    result = diarization.apply_diarization(
        outcome(),
        provider=diarization.DiarizationProvider(backend),
    )

    assert result.speaker_status == SpeakerStatus.UNKNOWN
    assert result.transcript.segments[0].speaker == "unknown"
    assert result.provider_error == "diarization_ambiguous"
    assert len(result.turns) == 2


def test_provider_status_is_read_only_and_explicitly_not_a_real_gate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("PANOPTES_DIARIZATION_BACKEND", raising=False)
    status = diarization.diarization_capability_status()

    assert status["available"] is False
    assert status["speaker"] == "unknown"
    assert status["speaker_state"] == "speaker_unknown"
    assert status["real_material_gate"] == "blocked"
    assert status["capability_gap"]["reason"]["zh"]
    assert status["capability_gap"]["reason"]["en"]
    assert status["permission"] == "read"
    assert status["paid_fallback"] is False
