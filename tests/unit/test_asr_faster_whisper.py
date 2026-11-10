"""faster-whisper 适配器：缺依赖/失败 → unavailable；有依赖时片段+词级时间戳。"""

from __future__ import annotations

import sys
import types

import pytest

from panoptes.agent.loop import asr_faster_whisper as adapter


def test_missing_dependency_returns_unavailable(monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "faster_whisper", None)
    result = adapter.transcribe(path="/tmp/x.mp4", lang="zh")
    assert result["status"] == "unavailable"
    assert "faster-whisper" in result["reason"]


def test_transcribe_maps_segments_and_words(monkeypatch) -> None:
    class _Word:
        def __init__(self, start, end, word):
            self.start, self.end, self.word = start, end, word

    class _Segment:
        def __init__(self, start, end, text):
            self.start, self.end, self.text = start, end, text
            self.words = [_Word(start, (start + end) / 2, text)]

    class _Model:
        def __init__(self, *args, **kwargs):
            self.args = args

        def transcribe(self, path, **kwargs):
            assert kwargs.get("word_timestamps") is True
            return iter([_Segment(0.0, 2.0, "你好"), _Segment(2.5, 4.0, "世界")]), types.SimpleNamespace(language="zh")

    fake = types.SimpleNamespace(WhisperModel=_Model)
    monkeypatch.setitem(sys.modules, "faster_whisper", fake)
    result = adapter.transcribe(path="/tmp/x.mp4", lang="zh")
    assert result["status"] == "ok"
    assert result["method"] == "faster-whisper"
    assert [seg["text"] for seg in result["segments"]] == ["你好", "世界"]
    assert result["segments"][0]["words"][0]["t_start"] == 0.0


def test_model_failure_is_unavailable_not_exception(monkeypatch) -> None:
    class _Boom:
        def __init__(self, *args, **kwargs):
            raise RuntimeError("no weights")

    monkeypatch.setitem(sys.modules, "faster_whisper",
                        types.SimpleNamespace(WhisperModel=_Boom))
    result = adapter.transcribe(path="/tmp/x.mp4")
    assert result["status"] == "unavailable"
    assert "no weights" in result["reason"]


def test_empty_segments_is_no_speech(monkeypatch) -> None:
    class _Model:
        def __init__(self, *args, **kwargs):
            pass

        def transcribe(self, path, **kwargs):
            return iter([]), types.SimpleNamespace(language="zh")

    monkeypatch.setitem(sys.modules, "faster_whisper",
                        types.SimpleNamespace(WhisperModel=_Model))
    result = adapter.transcribe(path="/tmp/x.mp4")
    assert result["status"] == "no_speech"
