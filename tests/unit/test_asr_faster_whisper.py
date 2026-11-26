"""faster-whisper 适配器：缺后端/失败 → unavailable；有后端时片段+词级时间戳。"""

from __future__ import annotations

import pytest

from panoptes.agent.loop import asr_faster_whisper as adapter
from panoptes.media.audio import (
    ASRBackendError,
    AudioWindow,
    BackendIdentity,
    TranscriptionStatus,
)


class _Backend:
    def __init__(self, raw: dict | None = None, error: str = "") -> None:
        self.raw = raw or {}
        self.error = error

    def identity(self) -> BackendIdentity:
        return BackendIdentity(
            backend_id="faster_whisper.local",
            backend_version="1.0.0",
            model_id="small",
            model_version="test",
            weights_hash="a" * 64,
            parameters_hash="b" * 64,
        )

    def transcribe(self, *, path, window, language, cancellation):
        del path, window, language, cancellation
        if self.error:
            raise ASRBackendError(self.error)
        return self.raw


WINDOW = AudioWindow(t_start=0.0, t_end=4.0)


def test_missing_backend_returns_unavailable_with_structured_reason(monkeypatch) -> None:
    monkeypatch.setattr(
        adapter, "backend_from_env",
        lambda: (None, adapter._gap("asr_dependency_missing")),
    )
    result = adapter.transcribe(path="/tmp/x.mp4", lang="zh")
    assert result["status"] == "unavailable"
    assert result["reason"]["code"] == "asr_backend_missing"
    assert result["reason"]["zh"] and result["reason"]["en"]
    assert result["capability_gap"]["alternatives"]


def test_transcribe_maps_segments_and_words() -> None:
    backend = _Backend({
        "status": "ok",
        "complete": True,
        "language": "zh",
        "segments": [
            {"t_start": 0.0, "t_end": 2.0, "text": "你好",
             "words": [{"t_start": 0.0, "t_end": 1.0, "text": "你好"}]},
            {"t_start": 2.5, "t_end": 4.0, "text": "世界",
             "words": [{"t_start": 2.5, "t_end": 3.5, "text": "世界"}]},
        ],
    })
    result = adapter.transcribe_backend(backend, path="/tmp/x.mp4", window=WINDOW)
    assert result["status"] == "ok"
    assert result["method"] == "faster_whisper.local"
    assert [seg["text"] for seg in result["segments"]] == ["你好", "世界"]
    assert result["segments"][0]["words"][0]["t_start"] == 0.0
    assert result["speaker"] == "unknown"
    assert result["speaker_status"] == "unknown"


def test_model_failure_is_unavailable_not_exception() -> None:
    result = adapter.transcribe_backend(
        _Backend(error="asr_dependency_missing"), path="/tmp/x.mp4", window=WINDOW)
    assert result["status"] == "unavailable"
    assert result["reason"]["code"] == "asr_dependency_missing"


def test_empty_segments_is_no_speech() -> None:
    result = adapter.transcribe_backend(
        _Backend({"status": "no_speech", "complete": True, "segments": []}),
        path="/tmp/x.mp4", window=WINDOW)
    assert result["status"] == "no_speech"
    assert result["reason"]["code"] == "no_speech"


def test_empty_success_without_explicit_no_speech_fails_closed() -> None:
    result = adapter.transcribe_backend(
        _Backend({"status": "ok", "complete": True, "segments": []}),
        path="/tmp/x.mp4", window=WINDOW)
    assert result["status"] == "failed"
    assert result["reason"]["code"] == "empty_success_requires_explicit_no_speech"
