"""043 T128/T131/T132: offline ASR contracts and word-level provenance."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from panoptes.agent.session.audio_tools import (
    AudioToolService,
    TranscriptionRequest,
    audio_capability_status,
    search_speech,
)
from panoptes.evidence.audio import transcript_evidence
from panoptes.media.audio import (
    ASRBackendError,
    AudioMediaInfo,
    AudioWindow,
    BackendCost,
    BackendIdentity,
    FasterWhisperBackend,
    SpeakerStatus,
    TranscriptionStatus,
    load_asr_backend,
    normalize_transcript,
    probe_audio,
)


IDENTITY = BackendIdentity(
    backend_id="fixture.asr",
    backend_version="1.2.3",
    model_id="fixture-whisper",
    model_version="2026-11-01",
    weights_hash="a" * 64,
    parameters_hash="b" * 64,
)


def raw_transcript(*, complete: bool = True) -> dict:
    return {
        "status": "ok",
        "complete": complete,
        "segments": [{
            "segment_id": "seg_a",
            "t_start": 1.0,
            "t_end": 2.0,
            "text": "hello world",
            "words": [
                {"t_start": 1.0, "t_end": 1.4, "text": "hello"},
                {"t_start": 1.5, "t_end": 2.0, "text": "world"},
            ],
        }],
        "speech_detected": True,
        "language": "en",
    }


def test_backend_identity_and_word_timestamps_drive_complete_coverage() -> None:
    outcome = normalize_transcript(
        raw_transcript(),
        identity=IDENTITY,
        requested=AudioWindow(t_start=0.0, t_end=4.0),
        attempted=[AudioWindow(t_start=0.0, t_end=4.0)],
        cost=BackendCost.local(cpu_s=1.25, wall_s=1.5, audio_s=4.0),
    )

    assert outcome.status == TranscriptionStatus.SUCCEEDED
    assert outcome.merge_allowed is True
    assert outcome.speaker_status == SpeakerStatus.UNKNOWN
    assert outcome.transcript is not None
    words = outcome.transcript.segments[0].words
    assert [(word.text, word.t_start, word.t_end) for word in words] == [
        ("hello", 1.0, 1.4), ("world", 1.5, 2.0),
    ]
    assert outcome.coverage is not None
    assert outcome.coverage.complete is True
    assert outcome.coverage.attempted_ratio == 1.0
    assert outcome.coverage.transcribed_ratio == 0.25
    assert outcome.backend is not None
    assert len(outcome.backend.fingerprint) == 64
    usage = outcome.cost.usage()
    assert usage["cpu_s"] == 1.25
    assert usage["wall_s"] == 1.5
    assert usage["audio_s"] == 4.0
    assert usage["input_tokens"] is None
    assert "input_tokens" in usage["unknown_dimensions"]


def test_invalid_word_time_is_a_backend_contract_failure_not_a_guess() -> None:
    raw = raw_transcript()
    raw["segments"][0]["words"][0]["t_end"] = 3.0
    with pytest.raises(ASRBackendError, match="word_outside_segment"):
        normalize_transcript(
            raw,
            identity=IDENTITY,
            requested=AudioWindow(t_start=0.0, t_end=4.0),
            attempted=[AudioWindow(t_start=0.0, t_end=4.0)],
            cost=BackendCost.local(cpu_s=0.1, wall_s=0.1, audio_s=4.0),
        )


def test_partial_transcript_never_commits_or_upgrades_audio_coverage() -> None:
    outcome = normalize_transcript(
        raw_transcript(complete=False),
        identity=IDENTITY,
        requested=AudioWindow(t_start=0.0, t_end=4.0),
        attempted=[AudioWindow(t_start=0.0, t_end=2.0)],
        cost=BackendCost.local(cpu_s=0.1, wall_s=0.1, audio_s=2.0),
    )
    evidence = transcript_evidence(
        outcome,
        investigation_id="inv_audio",
        tenant_id="tenant_a",
        user_id="user_a",
        source_id="video_a",
        content_hash="c" * 64,
        timebase_id="tb_a",
        timebase_version="pts-v1",
        question_id="q_audio",
        tool_invocation_id="call_audio",
    )

    assert outcome.status == TranscriptionStatus.PARTIAL
    assert outcome.merge_allowed is False
    assert outcome.coverage is not None and outcome.coverage.complete is False
    assert evidence.complete is False
    assert evidence.observations == ()
    assert evidence.coverage_observations == ()


def test_no_track_backend_missing_no_speech_failure_and_unknown_speaker_are_distinct(
    tmp_path: Path,
) -> None:
    media = tmp_path / "sample.mp4"
    media.write_bytes(b"fixture")
    window = AudioWindow(t_start=0.0, t_end=4.0)

    no_track = AudioToolService(
        prober=lambda _path: AudioMediaInfo(path=media, has_audio=False, duration_s=4.0),
        backend_loader=lambda: pytest.fail("no-track media must not resolve a backend"),
    ).transcribe(TranscriptionRequest(
        invocation_id="call_no_track", working_set_revision=1, path=media, window=window,
    ))
    assert no_track.status == TranscriptionStatus.NO_AUDIO_TRACK

    missing = AudioToolService(
        prober=lambda _path: AudioMediaInfo(path=media, has_audio=True, duration_s=4.0),
        backend_loader=lambda: (None, None),
    ).transcribe(TranscriptionRequest(
        invocation_id="call_missing", working_set_revision=1, path=media, window=window,
    ))
    assert missing.status == TranscriptionStatus.BACKEND_MISSING
    assert missing.outcome.capability_gap is not None
    assert missing.outcome.capability_gap.reason.zh
    assert missing.outcome.capability_gap.reason.en

    class Backend:
        def __init__(self, raw=None, exc=None):
            self.raw = raw
            self.exc = exc

        def identity(self):
            return IDENTITY

        def transcribe(self, **_kwargs):
            if self.exc is not None:
                raise self.exc
            return self.raw

    no_speech = AudioToolService(
        prober=lambda _path: AudioMediaInfo(path=media, has_audio=True, duration_s=4.0),
        backend=Backend({"status": "no_speech", "complete": True, "segments": []}),
    ).transcribe(TranscriptionRequest(
        invocation_id="call_no_speech", working_set_revision=1, path=media, window=window,
    ))
    assert no_speech.status == TranscriptionStatus.NO_SPEECH
    assert no_speech.status != no_track.status

    failed = AudioToolService(
        prober=lambda _path: AudioMediaInfo(path=media, has_audio=True, duration_s=4.0),
        backend=Backend(exc=RuntimeError("decoder exploded")),
    ).transcribe(TranscriptionRequest(
        invocation_id="call_failed", working_set_revision=1, path=media, window=window,
    ))
    assert failed.status == TranscriptionStatus.FAILED
    assert failed.status != TranscriptionStatus.TIMED_OUT

    succeeded = AudioToolService(
        prober=lambda _path: AudioMediaInfo(path=media, has_audio=True, duration_s=4.0),
        backend=Backend(raw_transcript()),
    ).transcribe(TranscriptionRequest(
        invocation_id="call_success", working_set_revision=1, path=media, window=window,
    ))
    assert succeeded.status == TranscriptionStatus.SUCCEEDED
    assert succeeded.outcome.speaker_status == SpeakerStatus.UNKNOWN


def test_incomplete_empty_result_is_partial_not_confirmed_no_speech() -> None:
    outcome = normalize_transcript(
        {"status": "no_speech", "complete": False, "segments": []},
        identity=IDENTITY,
        requested=AudioWindow(t_start=0.0, t_end=4.0),
        attempted=[AudioWindow(t_start=0.0, t_end=2.0)],
        cost=BackendCost.local(cpu_s=0.1, wall_s=0.1, audio_s=2.0),
    )
    assert outcome.status == TranscriptionStatus.PARTIAL
    assert outcome.status != TranscriptionStatus.NO_SPEECH
    assert outcome.coverage is not None and outcome.coverage.complete is False
    assert outcome.merge_allowed is False


def test_doctor_and_speech_search_expose_real_scope_without_negative_overclaim() -> None:
    status = audio_capability_status(AudioToolService(backend_loader=lambda: (None, None)))
    assert status["available"] is False
    assert status["status"] == "info"
    assert status["capability_gap"]["code"] == "asr_backend_missing"
    assert status["diarization"]["speaker"] == "unknown"

    outcome = normalize_transcript(
        raw_transcript(), identity=IDENTITY,
        requested=AudioWindow(t_start=0.0, t_end=4.0),
        attempted=[AudioWindow(t_start=0.0, t_end=4.0)],
        cost=BackendCost.local(cpu_s=0.1, wall_s=0.1, audio_s=4.0),
    )
    evidence = transcript_evidence(
        outcome,
        investigation_id="inv_audio", tenant_id="tenant_a", user_id="user_a",
        source_id="video_a", content_hash="c" * 64,
        timebase_id="tb_a", timebase_version="pts-v1", question_id="q_audio",
        tool_invocation_id="call_audio",
    )
    hit = search_speech(evidence, query="HELLO")
    miss = search_speech(evidence, query="absent")
    assert hit["hit_count"] == 1
    assert hit["hits"][0]["words"][0]["t_start"] == 1.0
    assert miss["hit_count"] == 0
    assert miss["negative_allowed"] is False
    assert miss["coverage_scope"] == "accepted_transcribed_speech_only"


def test_ffprobe_audio_track_detection_and_local_model_hash(tmp_path: Path) -> None:
    media = tmp_path / "silent.mp4"
    media.write_bytes(b"fixture")

    class Result:
        stdout = json.dumps({
            "streams": [{"codec_type": "video", "duration": "4.0"}],
            "format": {"duration": "4.0"},
        })
        returncode = 0
        stderr = ""

    info = probe_audio(media, runner=lambda *_args, **_kwargs: Result())
    assert info.has_audio is False
    assert info.duration_source == "container_hint"

    weights = tmp_path / "weights"
    weights.mkdir()
    (weights / "model.bin").write_bytes(b"local-only-weights")
    (weights / "config.json").write_text(json.dumps({"model_type": "whisper", "version": "1"}))
    backend = FasterWhisperBackend(weights)
    identity = backend.identity()
    assert identity.backend_id == "faster_whisper.local"
    assert identity.model_version == "1"
    assert len(identity.weights_hash) == 64
    assert len(identity.parameters_hash) == 64


def test_default_backend_resolution_is_an_honest_capability_gap(monkeypatch) -> None:
    monkeypatch.delenv("PANOPTES_ASR_BACKEND", raising=False)
    backend, gap = load_asr_backend()
    assert backend is None
    assert gap is not None
    assert gap.code == "asr_backend_missing"
    assert "local" in gap.capability_id
