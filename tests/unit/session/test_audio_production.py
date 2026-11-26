"""043 T128–T132 production ASR wiring; all providers are local fixtures."""
from __future__ import annotations

import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from panoptes.agent import doctor
from panoptes.agent.loop import asr, asr_faster_whisper, platform_tools, speech
from panoptes.agent.session.audio_tools import AudioToolService
from panoptes.agent.session.build import SessionBuild
from panoptes.agent.session.budget import BudgetLedger
from panoptes.catalog import asr_stage
from panoptes.catalog.artifacts import ArtifactStore
from panoptes.catalog.store import CatalogStore
from panoptes.evidence.coverage import CoverageCube
from panoptes.i18n import strings
from panoptes.media.audio import (
    AudioMediaInfo,
    AudioWindow,
    BackendIdentity,
    CancellationToken,
    TranscriptionStatus,
)


IDENTITY = BackendIdentity(
    backend_id="fixture.faster_whisper",
    backend_version="4.5.6",
    model_id="fixture-whisper",
    model_version="weights-v7",
    weights_hash="a" * 64,
    parameters_hash="b" * 64,
)


def raw_transcript() -> dict:
    return {
        "status": "ok",
        "complete": True,
        "language": "en",
        "segments": [{
            "segment_id": "seg_real_words",
            "t_start": 0.25,
            "t_end": 1.75,
            "text": "real words",
            "words": [
                {"t_start": 0.25, "t_end": 0.75, "text": "real"},
                {"t_start": 1.0, "t_end": 1.75, "text": "words"},
            ],
        }],
    }


class FakeBackend:
    def __init__(self, raw=None, exc: Exception | None = None) -> None:
        self.raw = raw if raw is not None else raw_transcript()
        self.exc = exc
        self.calls = 0

    def identity(self) -> BackendIdentity:
        return IDENTITY

    def transcribe(self, **_kwargs):
        self.calls += 1
        if self.exc is not None:
            raise self.exc
        return self.raw


class BlockingBackend(FakeBackend):
    def __init__(self) -> None:
        super().__init__()
        self.started = threading.Event()
        self.release = threading.Event()

    def transcribe(self, **_kwargs):
        self.calls += 1
        self.started.set()
        assert self.release.wait(5), "fixture provider was not released"
        return self.raw


def service(backend, media: Path, *, has_audio: bool = True) -> AudioToolService:
    return AudioToolService(
        backend=backend,
        prober=lambda _path: AudioMediaInfo(
            path=media,
            has_audio=has_audio,
            duration_s=4.0,
            audio_stream_count=int(has_audio),
            content_hash="c" * 64,
        ),
    )


def fingerprint() -> dict:
    return {
        "source_id": "v_audio",
        "content_hash": "c" * 64,
        "timebase_version": "pts-v1",
        "index_version": "catalog@1",
        "criteria_version": "criteria@1",
        "model_profile_id": IDENTITY.fingerprint,
        "tool_versions": {"asr": asr_stage.STAGE_VERSION},
        "prompt_version": "none@1",
    }


def test_faster_whisper_adapter_requires_existing_weights_without_calling_a_service(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PANOPTES_ASR_BACKEND", "faster_whisper")
    monkeypatch.setenv("PANOPTES_ASR_MODEL_PATH", str(tmp_path / "absent-weights"))
    monkeypatch.setattr(
        asr_faster_whisper.FasterWhisperBackend,
        "transcribe",
        lambda *_args, **_kwargs: pytest.fail("missing weights must not invoke ASR"),
    )

    result = asr_faster_whisper.transcribe(path=tmp_path / "media.mp4", lang="en")

    assert result["status"] == "unavailable"
    assert result["reason_code"] == "asr_backend_missing"
    assert result["reason"]["zh"] and result["reason"]["en"]
    assert result["capability_gap"]["code"] == "asr_backend_missing"
    assert result["backend"] is None


def test_faster_whisper_adapter_delegates_real_word_timing_and_backend_identity(
    tmp_path: Path,
) -> None:
    backend = FakeBackend()
    result = asr_faster_whisper.transcribe_backend(
        backend,
        path=tmp_path / "media.mp4",
        window=AudioWindow(t_start=0.0, t_end=4.0),
        lang="en",
        cancellation=CancellationToken(),
    )

    assert result["status"] == "ok"
    assert result["complete"] is True
    assert result["backend"] == IDENTITY.model_dump(mode="json")
    assert result["backend_fingerprint"] == IDENTITY.fingerprint
    assert result["segments"][0]["words"][1]["t_start"] == 1.0
    assert result["speaker"] == "unknown"
    assert result["speaker_status"] == "unknown"
    assert result["cost"]["audio_s"] == 4.0
    assert backend.calls == 1


def test_five_audio_states_and_doctor_configuration_are_bilingual_and_honest(
    tmp_path: Path,
) -> None:
    expected = {
        "no_audio_track",
        "no_speech",
        "backend_missing",
        "transcription_failed",
        "speaker_unknown",
    }
    assert set(asr.FIVE_STATES) == expected
    for state in asr.FIVE_STATES:
        payload = asr.state_payload(state)
        assert payload["status"] == state
        assert payload["reason"]["zh"] and payload["reason"]["en"]
        key = f"audio.state.{state}"
        assert key in strings.STRINGS
        assert all(strings.STRINGS[key])
    assert len({asr.state_payload(state)["reason"]["zh"] for state in expected}) == 5

    media = tmp_path / "media.mp4"
    media.write_bytes(b"fixture")
    missing = doctor._check_asr(service=AudioToolService(
        backend_loader=lambda: (None, None),
    ))[0]
    assert missing["status"] == "info"
    assert missing["audio_state"] == "backend_missing"
    assert missing["evidence"]["capability_gap"]["code"] == "asr_backend_missing"
    assert {item["status"] for item in missing["evidence"]["five_states"]} == expected

    configured = doctor._check_asr(service=service(FakeBackend(), media))[0]
    assert configured["status"] == "degraded"  # configuration is not a real-media pass
    assert configured["audio_state"] == "speaker_unknown"
    assert configured["evidence"]["backend"]["backend_version"] == "4.5.6"
    assert configured["evidence"]["backend_fingerprint"] == IDENTITY.fingerprint
    assert configured["evidence"]["real_material_gate"] == "not_run"
    assert configured["evidence"]["diarization"]["speaker"] == "unknown"


def test_run_stage_asr_words_typed_coverage_cost_cache_and_readonly_catalog_search(
    tmp_path: Path,
) -> None:
    var_dir = tmp_path / "var"
    media = var_dir / "media" / "real.mp4"
    media.parent.mkdir(parents=True)
    media.write_bytes(b"real local media fixture")
    backend = FakeBackend()
    asr_service = service(backend, media)
    video = {
        "id": "v_audio",
        "rel_path": "media/real.mp4",
        "duration_s": 4.0,
        "sha256": "c" * 64,
    }
    settings = SimpleNamespace(var_dir=str(var_dir))

    first = platform_tools.run_stage(
        None,
        settings,
        tenant_id="tenant_a",
        user_id="user_a",
        video=video,
        stage="asr",
        heavy=True,
        lang="en",
        asr_service=asr_service,
    )

    assert first["ok"] is True, first
    assert first["stage"] == "asr"
    assert "asr" in platform_tools.STAGES
    assert "asr" in platform_tools.HEAVY_STAGES
    artifact = ArtifactStore(var_dir / "catalog" / "v_audio").payload("asr")
    assert artifact is not None
    assert artifact["status"] == "succeeded"
    assert artifact["backend"]["model_version"] == "weights-v7"
    assert artifact["segments"][0]["words"][0]["text"] == "real"
    assert artifact["speaker_status"] == "unknown"
    assert artifact["coverage"]["complete"] is True
    assert artifact["coverage"]["audio_s"] == 4.0
    assert artifact["cost"]["audio_s"] == 4.0
    assert artifact["cost"]["model_calls"] == 1
    coverage = artifact["coverage_observations"]
    assert len(coverage) == 1
    assert coverage[0]["modality"] == "audio"
    assert coverage[0]["partition"] == "indexed"
    assert coverage[0]["record_status"] == "committed"
    assert [point["t"] for point in coverage[0]["timestamps"]] == [0.25, 1.0]
    assert first["speech_coverage"]["attempted_ratio"] == 1.0

    before = {
        path: path.read_bytes()
        for path in (var_dir / "catalog" / "v_audio").rglob("*.json")
    }
    found = speech.search_catalog(
        root=var_dir / "catalog",
        path=media,
        span={"t_start": 0.0, "t_end": 4.0},
        query="WORDS",
        max_hits=5,
        tenant_id="tenant_a",
        user_id="user_a",
    )
    missing = speech.search_catalog(
        root=var_dir / "catalog",
        path=media,
        span={"t_start": 0.0, "t_end": 4.0},
        query="not present",
        max_hits=5,
        tenant_id="tenant_a",
        user_id="user_a",
    )
    cross_owner = speech.search_catalog(
        root=var_dir / "catalog",
        path=media,
        span={"t_start": 0.0, "t_end": 4.0},
        query="WORDS",
        max_hits=5,
        tenant_id="tenant_b",
        user_id="user_b",
    )
    assert found["status"] == "succeeded"
    assert found["hits"][0]["words"][0]["t_start"] == 0.25
    assert found["backend_fingerprint"] == IDENTITY.fingerprint
    assert found["speaker"] == "unknown"
    assert missing["hits"] == []
    assert missing["negative_allowed"] is False
    assert missing["coverage"] == "accepted_transcribed_speech_only"
    assert cross_owner["reason_code"] == "asr_catalog_missing"
    assert cross_owner["hits"] == []
    assert backend.calls == 1, "read-only speech search must not invoke ASR again"
    after = {
        path: path.read_bytes()
        for path in (var_dir / "catalog" / "v_audio").rglob("*.json")
    }
    assert after == before

    second = platform_tools.run_stage(
        None,
        settings,
        tenant_id="tenant_a",
        user_id="user_a",
        video=video,
        stage="asr",
        heavy=True,
        lang="en",
        asr_service=asr_service,
    )
    assert second["ok"] is True and second["skipped"] is True
    assert backend.calls == 1


def test_production_stage_distinguishes_no_track_no_speech_missing_and_failure(
    tmp_path: Path,
) -> None:
    media = tmp_path / "states.mp4"
    media.write_bytes(b"fixture")
    cases = [
        (
            service(FakeBackend(), media, has_audio=False),
            TranscriptionStatus.NO_AUDIO_TRACK,
        ),
        (
            service(FakeBackend({"status": "no_speech", "complete": True, "segments": []}), media),
            TranscriptionStatus.NO_SPEECH,
        ),
        (
            AudioToolService(
                prober=lambda _path: AudioMediaInfo(path=media, has_audio=True, duration_s=4.0),
                backend_loader=lambda: (None, None),
            ),
            TranscriptionStatus.BACKEND_MISSING,
        ),
        (
            service(FakeBackend(exc=RuntimeError("decoder failed")), media),
            TranscriptionStatus.FAILED,
        ),
    ]
    seen = set()
    for index, (asr_service, expected) in enumerate(cases):
        store = CatalogStore(tmp_path / f"state-{index}", video_id="v_audio")
        run = asr_stage.run_asr(
            store,
            ArtifactStore(store.root),
            path=str(media),
            content_hash="c" * 64,
            profile=SimpleNamespace(duration_s=4.0, content_hash="c" * 64),
            lang="en",
            service=asr_service,
        )
        assert run.record.status.value == "failed"
        assert expected.value in (run.record.error or "")
        artifact = ArtifactStore(store.root).payload("asr")
        assert artifact is not None
        assert artifact["status"] == expected.value
        assert artifact["reason"]["zh"] and artifact["reason"]["en"]
        assert artifact["coverage_observations"] == []
        seen.add(artifact["status"])
    assert seen == {
        "no_audio_track",
        "no_speech",
        "backend_missing",
        "transcription_failed",
    }


def test_session_build_asr_handler_projects_quality_coverage_and_audio_cost(
    tmp_path: Path,
) -> None:
    media = tmp_path / "build.mp4"
    media.write_bytes(b"fixture")
    backend = FakeBackend()
    store = CatalogStore(tmp_path / "session-catalog", video_id="v_audio")
    cube = CoverageCube(coverage_cube_id="cc_audio", investigation_id="inv_audio")
    ledger = BudgetLedger("inv_audio", as_of="2026-11-17T00:00:00Z")
    handler = asr_stage.asr_session_handler(
        path=media,
        tenant_id="tenant_a",
        user_id="user_a",
        service=service(backend, media),
    )
    builder = SessionBuild(
        store,
        handlers={"asr": handler},
        coverage_cube=cube,
        budget_ledger=ledger,
    )
    builder.enqueue(
        investigation_id="inv_audio",
        source_id="v_audio",
        fingerprint=fingerprint(),
        stages=("asr",),
        scope={"investigation_id": "inv_audio", "gaps": [{
            "t_start": 0.0,
            "t_end": 4.0,
            "timebase_id": "tb_audio",
            "timebase_version": "pts-v1",
            "question_id": "q_audio",
        }]},
        build_id="build_asr",
    )

    result = builder.run("build_asr")

    assert result["status"] == "ready", result
    assert result["checkpoints"]["asr"]["checkpoint"]["audio_s"] == 4.0
    assert len(cube.records) == 1
    assert cube.records[0].modality == "audio"
    assert len(cube.records[0].timestamps) == 2
    entries = ledger.entries
    assert len(entries) == 1
    assert entries[0]["usage"]["model_calls"] == 1
    assert entries[0]["usage"]["input_tokens"] is None
    assert store.stage("asr").quality["ok"] is True
    assert backend.calls == 1

    reused = builder.run("build_asr")
    assert reused["reused_stages"] == ["asr"]
    assert backend.calls == 1


def test_production_asr_stage_cancel_late_quarantine_and_resume(tmp_path: Path) -> None:
    media = tmp_path / "cancel.mp4"
    media.write_bytes(b"fixture")
    backend = BlockingBackend()
    store = CatalogStore(tmp_path / "cancel-catalog", video_id="v_audio")
    cube = CoverageCube(coverage_cube_id="cc_cancel", investigation_id="inv_cancel")
    ledger = BudgetLedger("inv_cancel", as_of="2026-11-17T00:00:00Z")
    builder = SessionBuild(
        store,
        handlers={"asr": asr_stage.asr_session_handler(
            path=media,
            tenant_id="tenant_a",
            user_id="user_a",
            service=service(backend, media),
        )},
        coverage_cube=cube,
        budget_ledger=ledger,
    )
    builder.enqueue(
        investigation_id="inv_cancel",
        source_id="v_audio",
        fingerprint=fingerprint() | {"source_id": "v_audio"},
        stages=("asr",),
        scope={"investigation_id": "inv_cancel", "gaps": [{
            "t_start": 0.0,
            "t_end": 4.0,
            "timebase_id": "tb_audio",
            "timebase_version": "pts-v1",
            "question_id": "q_audio",
        }]},
        build_id="build_cancel_asr",
        auto_start=True,
    )
    assert backend.started.wait(1)

    builder.cancel("build_cancel_asr")
    backend.release.set()
    cancelled = builder.join("build_cancel_asr", timeout=2)

    assert cancelled["status"] == "cancelled"
    assert cancelled["late_rejections"][0]["stage"] == "asr"
    assert cancelled["late_rejections"][0]["merge_policy"] == "audit_only_no_checkpoint_merge"
    assert cube.records == []
    assert store.stage("asr").status.value != "ready"

    resumed = builder.resume("build_cancel_asr")
    assert resumed["status"] == "ready"
    assert backend.calls == 2
    assert len(cube.records) == 1
    assert len(ledger.entries) == 1, "only the accepted resume enters the working-set ledger"


def test_incremental_audio_scope_reuses_matching_asr_unit(tmp_path: Path) -> None:
    media = tmp_path / "incremental.mp4"
    media.write_bytes(b"fixture")
    backend = FakeBackend()
    store = CatalogStore(tmp_path / "incremental-catalog", video_id="v_audio")
    cube = CoverageCube(coverage_cube_id="cc_incremental", investigation_id="inv_audio")
    ledger = BudgetLedger("inv_audio", as_of="2026-11-17T00:00:00Z")
    builder = SessionBuild(
        store,
        handlers={"asr": asr_stage.asr_session_handler(
            path=media,
            tenant_id="tenant_a",
            user_id="user_a",
            service=service(backend, media),
        )},
        coverage_cube=cube,
        budget_ledger=ledger,
    )
    scope = {
        "incremental": True,
        "incremental_version": "catalog-incremental@1",
        "full_build": False,
        "question_id": "q_audio",
        "gaps": [{
            "question_id": "q_audio",
            "window": {
                "t_start": 0.0,
                "t_end": 4.0,
                "timebase_id": "tb_audio",
                "timebase_version": "pts-v1",
            },
            "roi": {"kind": "not_applicable", "coordinate_space": "not_applicable"},
            "modality": "audio",
            "stages": ["asr"],
            "reason_code": "audio_missing",
        }],
    }
    builder.enqueue(
        investigation_id="inv_audio",
        source_id="v_audio",
        fingerprint=fingerprint(),
        stages=("asr",),
        scope=scope,
        build_id="build_incremental_asr",
    )

    result = builder.run("build_incremental_asr")
    assert result["stage_status"]["asr"] == "ready", result.get("error")
    assert result["incremental_checkpoints"]
    assert backend.calls == 1

    again = builder.run("build_incremental_asr")
    assert again["status"] == "ready"
    assert backend.calls == 1
