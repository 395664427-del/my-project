"""T031 ASR stage：可插拔后端 / 无后端或无语义源不写 ready / 转写覆盖声明。"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from panoptes.agent.loop import asr as asr_backend
from panoptes.catalog import artifacts as artifacts_mod
from panoptes.catalog import asr_stage
from panoptes.catalog.store import CatalogStore


def _profile(duration: float = 10.0) -> SimpleNamespace:
    return SimpleNamespace(duration_s=duration, content_hash="sha_asr")


@pytest.fixture()
def stores(tmp_path):
    root = tmp_path / "catalog" / "v1"
    root.mkdir(parents=True)
    return CatalogStore(root, video_id="v1"), artifacts_mod.ArtifactStore(root)


def _ok_transcriber(path, lang="zh"):
    return {"status": "ok", "method": "fake-whisper", "model": "tiny",
            "segments": [
                {"t_start": 0.0, "t_end": 2.0, "text": "第一句", "confidence": 0.9},
                {"t_start": 2.5, "t_end": 5.0, "text": "第二句"},
            ]}


def test_asr_ready_records_segments_and_coverage(stores) -> None:
    store, artifacts = stores
    run = asr_stage.run_asr(store, artifacts, path="/tmp/x.mp4", profile=_profile(),
                            transcriber=_ok_transcriber)
    assert run.record.status.value == "ready", run.record.error
    art = artifacts.payload("asr")
    assert art["count"] == 2 and art["method"] == "fake-whisper"
    assert art["covered_s"] == 4.5 and art["coverage"]["ratio"] == 0.45
    assert art["coverage"]["level"] == "audio_transcript"
    assert "不等于没有对白" in art["note_zh"]


def test_asr_without_backend_fails_and_does_not_write_ready(stores, monkeypatch) -> None:
    store, artifacts = stores
    monkeypatch.delenv("PANOPTES_ASR_BACKEND", raising=False)
    asr_backend.register_backend(None)
    run = asr_stage.run_asr(store, artifacts, path="/tmp/x.mp4", profile=_profile())
    assert run.record.status.value == "failed"
    assert "asr_backend_missing" in (run.record.error or "")


def test_asr_backend_unavailable_is_failed_not_empty_transcript(stores) -> None:
    store, artifacts = stores
    run = asr_stage.run_asr(store, artifacts, path="/tmp/x.mp4", profile=_profile(),
                            transcriber=lambda **kw: {"status": "unavailable",
                                                      "reason": "weights missing"})
    assert run.record.status.value == "failed"
    assert "asr_unavailable" in (run.record.error or "")


def test_asr_no_speech_source_fails_and_says_so(stores) -> None:
    store, artifacts = stores
    run = asr_stage.run_asr(store, artifacts, path="/tmp/x.mp4", profile=_profile(),
                            transcriber=lambda **kw: {"status": "no_speech",
                                                      "segments": []})
    assert run.record.status.value == "failed"
    assert "asr_no_speech_source" in (run.record.error or "")


def test_asr_zero_segments_without_status_is_not_ready(stores) -> None:
    store, artifacts = stores
    run = asr_stage.run_asr(store, artifacts, path="/tmp/x.mp4", profile=_profile(),
                            transcriber=lambda **kw: {"status": "ok", "segments": []})
    assert run.record.status.value == "failed"
    assert "asr_no_speech_source" in (run.record.error or "")


def test_asr_invalid_segment_fails_stage(stores) -> None:
    store, artifacts = stores
    run = asr_stage.run_asr(store, artifacts, path="/tmp/x.mp4", profile=_profile(),
                            transcriber=lambda **kw: {
                                "status": "ok",
                                "segments": [{"t_start": 5.0, "t_end": 1.0,
                                              "text": "倒序"}]})
    assert run.record.status.value == "failed"
    assert "结束早于开始" in (run.record.error or "")


def test_asr_backend_exception_fails_stage(stores) -> None:
    store, artifacts = stores
    def _boom(**kwargs):
        raise ConnectionError("model server down")
    run = asr_stage.run_asr(store, artifacts, path="/tmp/x.mp4", profile=_profile(),
                            transcriber=_boom)
    assert run.record.status.value == "failed"
    assert "ConnectionError" in (run.record.error or "")
