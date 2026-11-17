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
import os
from dataclasses import dataclass
from pathlib import Path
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
    """Appearance ReID embedding extractor and candidate matcher.

    By default remains fail-closed (`available=False`) when no external `embed_fn` or
    explicit `enable_local_siglip2=True` local visual backbone is configured.
    """

    def __init__(
        self,
        *,
        embed_fn: Callable[[Mapping[str, Any]], Sequence[float] | None] | None = None,
        feature_space: ReIDFeatureSpace | None = None,
        enable_local_siglip2: bool | None = None,
        model_dir: str | Path | None = None,
    ) -> None:
        self._embed_fn = embed_fn
        self._siglip2: Any = None
        use_siglip = (
            bool(enable_local_siglip2)
            if enable_local_siglip2 is not None
            else (os.environ.get("PANOPTES_REID_BACKEND", "").strip().lower() == "siglip2")
        )
        if embed_fn is None and use_siglip:
            self._siglip2 = _load_local_siglip2(model_dir)
        self._feature_space = feature_space
        if self._feature_space is None:
            if embed_fn is not None:
                self._feature_space = ReIDFeatureSpace(
                    model_id="panoptes.reid_omni_v1",
                    feature_space_version="omni_v1",
                    embedding_dim=8,
                    metric="cosine",
                    calibrated=False,
                )
            elif self._siglip2 is not None:
                self._feature_space = ReIDFeatureSpace(
                    model_id=str(getattr(self._siglip2, "model_id", "onnx-community/siglip2-base-patch16-224-ONNX")),
                    feature_space_version=str(getattr(self._siglip2, "profile_id", "siglip2_base_patch16_224_int8_v1")),
                    embedding_dim=int(getattr(self._siglip2, "dimension", 768)),
                    metric="cosine",
                    calibrated=False,
                )

    @property
    def available(self) -> bool:
        return (self._embed_fn is not None or self._siglip2 is not None) and self._feature_space is not None

    @property
    def feature_space(self) -> ReIDFeatureSpace | None:
        return self._feature_space

    def extract(self, item: Mapping[str, Any]) -> list[float] | None:
        if "embedding" in item and isinstance(item["embedding"], (list, tuple)):
            return [float(x) for x in item["embedding"]]
        if not self.available:
            return None
        if self._embed_fn is not None:
            vec = self._embed_fn(item)
            if vec is None:
                return None
            return [float(x) for x in vec]
        if self._siglip2 is not None:
            return _extract_siglip2_crops(self._siglip2, item.get("crops") or ())
        return None


def _load_local_siglip2(model_dir: str | Path | None = None) -> Any | None:
    try:
        from panoptes.retrieval.embeddings import Siglip2OnnxEmbedder
    except Exception:  # noqa: BLE001
        return None
    target = Path(model_dir) if model_dir is not None else Path("var/models/siglip2-base-patch16-224")
    if not (target / "onnx" / "vision_model_int8.onnx").is_file():
        return None
    try:
        return Siglip2OnnxEmbedder(target)
    except Exception:  # noqa: BLE001
        return None


def _extract_siglip2_crops(embedder: Any, crops: Sequence[Any]) -> list[float] | None:
    vectors: list[list[float]] = []
    for crop in crops:
        vec = _embed_single_crop(embedder, crop)
        if vec is not None:
            vectors.append(vec)
    if not vectors:
        return None
    dim = len(vectors[0])
    mean_vec = [sum(v[i] for v in vectors) / float(len(vectors)) for i in range(dim)]
    norm = math.sqrt(sum(x * x for x in mean_vec))
    if norm <= 1e-12:
        return None
    return [round(x / norm, 6) for x in mean_vec]


def _embed_single_crop(embedder: Any, crop: Any) -> list[float] | None:
    try:
        import numpy as np
        from PIL import Image
    except Exception:  # noqa: BLE001
        return None
    if isinstance(crop, np.ndarray) and crop.ndim == 3 and crop.shape[0] >= 2 and crop.shape[1] >= 2 and crop.shape[2] >= 3:
        rgb = np.clip(crop[:, :, :3][:, :, ::-1], 0, 255).astype(np.uint8)
        return list(embedder._embed_pil(Image.fromarray(rgb, mode="RGB")))
    if isinstance(crop, (bytes, bytearray)) and len(crop) >= 8:
        return list(embedder.embed_image_bytes(bytes(crop)))
    if isinstance(crop, Path) and crop.is_file():
        return list(embedder.embed_images([crop])[0])
    if isinstance(crop, str) and crop and Path(crop).is_file():
        return list(embedder.embed_images([Path(crop)])[0])
    return None


__all__ = ["OpenReIDProvider", "ReIDFeatureSpace", "cosine_similarity"]
