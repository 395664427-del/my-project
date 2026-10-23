"""Stub embedder 的确定性与诚实标记（004 P0），以及 EmbeddingGemma 2 的失败路径。"""

from __future__ import annotations

import math
from types import SimpleNamespace

import pytest

from panoptes.retrieval.embeddings import (
    EmbedderUnavailable,
    EmbeddingGemma2Embedder,
    StubEmbedder,
    cosine,
)


def test_stub_is_deterministic_and_normalized():
    embedder = StubEmbedder()
    a1, b1 = embedder.embed_texts(["白色面包车", "灰色轿车"])
    a2 = embedder.embed_texts(["白色面包车"])[0]
    assert a1 == a2
    assert len(a1) == 768
    assert abs(math.sqrt(sum(x * x for x in a1)) - 1.0) < 1e-9
    assert a1 != b1


def test_stub_is_explicitly_not_semantic():
    profile = StubEmbedder().profile()
    assert profile["semantic"] is False
    assert profile["status"] == "degraded"
    assert profile["reason"] == "stub_embedder_not_semantic"


def test_cosine_bounds():
    assert cosine([1.0, 0.0], [1.0, 0.0]) == 1.0
    assert cosine([1.0, 0.0], [0.0, 1.0]) == 0.0
    assert cosine([1.0], [1.0, 2.0]) == 0.0


def test_embeddinggemma_requires_weights_directory(tmp_path):
    # 目录不存在必须在碰 torch 之前就失败：外置盘未挂载时也要给出确定的降级原因。
    with pytest.raises(EmbedderUnavailable, match="retrieval_model_missing"):
        EmbeddingGemma2Embedder(tmp_path / "not-mounted")


def test_embeddinggemma_rejects_fp16(tmp_path):
    pytest.importorskip("torch")
    (tmp_path / "model.safetensors").write_bytes(b"")
    with pytest.raises(EmbedderUnavailable, match="fp16"):
        EmbeddingGemma2Embedder(tmp_path, dtype="fp16")


def test_visual_limits_prefer_profile_calibration_over_legacy():
    from panoptes.retrieval.search import _visual_limits

    class Embedder:
        profile_id = "omni_v1"

        def profile(self) -> dict:
            return {"thresholds": {"text_weak": 0.5, "text_strong": 0.6}}

    settings = SimpleNamespace(
        retrieval_visual_text_weak=0.0, retrieval_visual_text_strong=0.0,
    )
    assert _visual_limits(settings, Embedder(), "text") == (0.5, 0.6)


def test_visual_limits_allow_explicit_override():
    from panoptes.retrieval.search import _visual_limits

    class Embedder:
        profile_id = "omni_v1"

        def profile(self) -> dict:
            return {"thresholds": {"text_weak": 0.5, "text_strong": 0.6}}

    settings = SimpleNamespace(
        retrieval_visual_text_weak=0.3, retrieval_visual_text_strong=0.45,
    )
    assert _visual_limits(settings, Embedder(), "text") == (0.3, 0.45)


def test_visual_limits_fall_back_to_legacy_when_profile_has_none():
    from panoptes.retrieval.search import _visual_limits

    class Embedder:
        profile_id = "siglip"

        def profile(self) -> dict:
            return {}

    settings = SimpleNamespace(
        retrieval_visual_text_weak=0.0, retrieval_visual_text_strong=0.0,
    )
    assert _visual_limits(settings, Embedder(), "text") == (0.095, 0.16)
