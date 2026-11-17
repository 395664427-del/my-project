"""T038：语音检索可插拔；未配置时明确不可用，不以空结果冒充“没有”。"""

from __future__ import annotations

import pytest

from panoptes.agent.loop import speech
from panoptes.agent.loop.adapters import RealPorts
from panoptes.agent.tools import registry


@pytest.fixture(autouse=True)
def _clean_backend(monkeypatch):
    monkeypatch.delenv("PANOPTES_SPEECH_BACKEND", raising=False)
    speech.register_backend(None)
    yield
    speech.register_backend(None)


def _span() -> dict:
    return {"t_start": 0.0, "t_end": 10.0}


def test_no_backend_is_explicitly_unavailable() -> None:
    result = RealPorts().search_speech(span=_span(), query="刹车")
    assert result.ok is False
    assert result.degraded["reason_code"] == "speech_backend_missing"
    assert "不等于" in result.degraded["message_zh"]


def test_registered_backend_maps_hits() -> None:
    speech.register_backend(lambda **kwargs: {
        "hits": [{"t_start": 1.0, "t_end": 2.5, "text": "踩刹车", "score": 0.82}],
        "method": "fake_asr@1",
        "coverage": "audio_index_only",
    })
    result = RealPorts().search_speech(span=_span(), query="刹车")
    assert result.ok is True
    assert result.fields["hits"][0]["text"] == "踩刹车"
    assert result.fields["method"] == "fake_asr@1"
    assert "1" in result.summary


def test_empty_hits_do_not_claim_absence() -> None:
    speech.register_backend(lambda **kwargs: {"hits": [], "method": "fake_asr@1"})
    result = RealPorts().search_speech(span=_span(), query="刹车")
    assert result.ok is True
    assert result.fields["hits"] == []
    # 0 命中只能说“覆盖范围内没命中”，不能说“没有相关语音”。
    assert "0 命中" in result.summary
    assert "不等于没有" in result.summary


def test_backend_failure_is_reported_not_swallowed() -> None:
    def _boom(**kwargs):
        raise RuntimeError("asr crashed")

    speech.register_backend(_boom)
    result = RealPorts().search_speech(span=_span(), query="刹车")
    assert result.ok is False
    assert result.degraded["reason_code"] == "speech_backend_failed"
    assert "RuntimeError" in result.degraded["message_zh"]


def test_registry_reason_says_pluggable_not_silent() -> None:
    rows = {row["op"]: row for row in registry.describe("zh")}
    assert rows["search_speech"]["status"] == "degraded"
    assert "ready" in rows["search_speech"]["note"]
    assert "空命中" in rows["search_speech"]["note"]
