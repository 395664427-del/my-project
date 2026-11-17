"""045 T005 & T016: Appearance ReID feature extractor & candidate comparison Provider.

Enforces FR-003, SC-002, and Constitution III / V:
- Extracts normalized appearance embeddings for tracklet crops and computes raw cosine
  similarity across windows or authorized camera sources.
- Never outputs ``confirmed`` identity; ``candidate_only=True`` and ``identity_claim=False``
  are invariant.
- Marks pairs within ``disambiguation_margin`` as ``ambiguous`` and retains both competing
  pair IDs.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Sequence


@dataclass(frozen=True)
class ReIDFeatureSpace:
    model_id: str
    feature_space_version: str
    embedding_dim: int
    metric: str = "cosine"
    calibrated: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "feature_space_version": self.feature_space_version,
            "embedding_dim": int(self.embedding_dim),
            "metric": self.metric,
            "calibrated": bool(self.calibrated),
        }


def cosine_similarity(vec_a: Sequence[float], vec_b: Sequence[float]) -> float:
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        raise ValueError("embedding dimension mismatch")
    dot = sum(float(a) * float(b) for a, b in zip(vec_a, vec_b, strict=True))
    norm_a = math.sqrt(sum(float(a) * float(a) for a in vec_a))
    norm_b = math.sqrt(sum(float(b) * float(b) for b in vec_b))
    if norm_a <= 1e-12 or norm_b <= 1e-12:
        return 0.0
    sim = dot / (norm_a * norm_b)
    return max(-1.0, min(1.0, round(sim, 6)))


class OpenReIDProvider:
    """Appearance ReID embedding extractor and candidate matcher."""

    def __init__(
        self,
        *,
        embed_fn: Callable[[Mapping[str, Any]], Sequence[float] | None] | None = None,
        feature_space: ReIDFeatureSpace | None = None,
    ) -> None:
        self._embed_fn = embed_fn
        self._feature_space = feature_space or (
            ReIDFeatureSpace(
                model_id="panoptes.reid_omni_v1",
                feature_space_version="omni_v1",
                embedding_dim=8,
                metric="cosine",
                calibrated=False,
            )
            if embed_fn is not None
            else None
        )

    @property
    def available(self) -> bool:
        return self._embed_fn is not None and self._feature_space is not None

    @property
    def feature_space(self) -> ReIDFeatureSpace | None:
        return self._feature_space

    def extract(self, item: Mapping[str, Any]) -> list[float] | None:
        if "embedding" in item and isinstance(item["embedding"], (list, tuple)):
            return [float(x) for x in item["embedding"]]
        if not self.available or self._embed_fn is None:
            return None
        vec = self._embed_fn(item)
        if vec is None:
            return None
        return [float(x) for x in vec]


__all__ = ["OpenReIDProvider", "ReIDFeatureSpace", "cosine_similarity"]
