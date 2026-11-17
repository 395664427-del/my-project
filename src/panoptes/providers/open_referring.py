"""045 T005 & T011: Open-vocabulary and reference-crop referring Provider adapter.

Enforces FR-001, FR-002, SC-001, and Constitution III / V:
- Supports text-phrase referring queries and same-owner reference-crop queries.
- Never falls back to closed-set COCO-80 classes (``CLOSED_CLASSES``) when open
  referring weights or sidecars are unavailable; returns explicit
  ``capability_gap (referring_expression_unavailable)``.
- Records ``provider_identity`` with ``open_vocabulary=True``, ``weight_version``,
  and ``artifact_sha256``.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Sequence


@dataclass(frozen=True)
class OpenReferringIdentity:
    provider_id: str
    model_name: str
    weight_version: str
    artifact_sha256: str
    open_vocabulary: bool = True

    def to_dict(self) -> dict[str, Any]:
        if not self.open_vocabulary:
            raise ValueError("OpenReferringIdentity requires open_vocabulary=True")
        return {
            "provider_id": self.provider_id,
            "model_name": self.model_name,
            "weight_version": self.weight_version,
            "artifact_sha256": self.artifact_sha256,
            "open_vocabulary": True,
        }


class OpenReferringProvider:
    """Adapter for optional open-vocabulary/reference-crop grounding backends."""

    def __init__(
        self,
        *,
        backend_fn: Callable[[Mapping[str, Any]], Sequence[Mapping[str, Any]]] | None = None,
        identity: OpenReferringIdentity | None = None,
        min_confidence: float = 0.25,
    ) -> None:
        self._backend_fn = backend_fn
        self._identity = identity or (
            OpenReferringIdentity(
                provider_id="panoptes.open_referring",
                model_name="open-grounding-adapter",
                weight_version="1.0.0",
                artifact_sha256=hashlib.sha256(b"panoptes.open_referring@1.0.0").hexdigest(),
                open_vocabulary=True,
            )
            if backend_fn is not None
            else None
        )
        self.min_confidence = max(0.0, min(1.0, float(min_confidence)))

    @property
    def available(self) -> bool:
        return self._backend_fn is not None and self._identity is not None

    @property
    def identity(self) -> OpenReferringIdentity | None:
        return self._identity

    def locate(
        self,
        *,
        frames: Sequence[tuple[float, Any]],
        query_mode: str,
        text_query: str | None = None,
        reference_crop: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        if query_mode not in {"text_phrase", "reference_crop"}:
            raise ValueError(f"unsupported query_mode: {query_mode}")
        if not self.available or self._backend_fn is None or self._identity is None:
            return {
                "available": False,
                "status": "capability_gap",
                "open_referring_resolved": False,
                "provider_identity": None,
                "capability_gap": {
                    "code": "referring_expression_unavailable",
                    "zh": "开放词汇或参考图指称模型未启用或权重缺失；禁止用 COCO 闭集类别近似替猜。",
                    "en": "Open-vocabulary or reference-crop referring model is disabled or missing weights; closed-set COCO substitution is prohibited.",
                },
                "raw_candidates": [],
            }

        raw = self._backend_fn({
            "frames": frames,
            "query_mode": query_mode,
            "text_query": text_query,
            "reference_crop": dict(reference_crop) if reference_crop is not None else None,
        })
        filtered = [
            dict(item)
            for item in (raw or ())
            if float(item.get("confidence", 0.0)) >= self.min_confidence
        ]
        return {
            "available": True,
            "status": "matched" if filtered else "no_confident_match",
            "open_referring_resolved": True,
            "provider_identity": self._identity.to_dict(),
            "capability_gap": None,
            "raw_candidates": filtered,
        }


__all__ = ["OpenReferringIdentity", "OpenReferringProvider"]
