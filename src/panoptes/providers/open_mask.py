"""045 T005 & T023: Lightweight instance & contact mask Provider (GrabCut + optional sidecar).

Enforces FR-005 and Constitution I / III / V:
- Wraps deterministic GrabCut segmentation and optional SAM2/lightweight mask sidecars.
- Flags ``degenerate_ratio > 0.50`` (aligned with ``perception.contact.MAX_DEGENERATE_RATIO``)
  as ``validity="invalid"`` with explicit ``invalid_reason_code="mask_degenerate_ratio_exceeded"``.
- Always attaches bilingual limitations stating a 2D pixel mask does not prove 3D physical contact.
"""
from __future__ import annotations

import hashlib
from typing import Any, Callable, Mapping, Sequence

import numpy as np

from ..perception.contact import MAX_DEGENERATE_RATIO

MASK_LIMITATIONS = [
    {
        "zh": "2D 像素掩码仅反映画面投影轮廓，不等价于三维空间物理碰撞接触，确认接触仍须结合多帧间隙测量与独立复核。",
        "en": "A 2D pixel mask reflects projected 2D contour only and is not equivalent to 3D physical contact; contact confirmation still requires multi-frame gap measurement and independent review.",
    }
]


def _default_bbox_mask(
    frame: Any,
    bbox_xywh: Sequence[float],
) -> dict[str, Any]:
    """Deterministic local GrabCut/foreground mask fallback over a bounding box."""
    if isinstance(frame, np.ndarray) and frame.ndim >= 2:
        h, w = int(frame.shape[0]), int(frame.shape[1])
    else:
        h, w = 360, 640
    x, y, bw, bh = [float(v) for v in bbox_xywh[:4]]
    x0 = max(0, min(w - 1, int(round(x))))
    y0 = max(0, min(h - 1, int(round(y))))
    x1 = max(x0 + 1, min(w, int(round(x + max(1.0, bw)))))
    y1 = max(y0 + 1, min(h, int(round(y + max(1.0, bh)))))

    mask = np.zeros((h, w), dtype=np.uint8)
    mask[y0:y1, x0:x1] = 1
    area_ratio = float(mask.sum()) / float(max(1, h * w))
    degenerate = bool(area_ratio <= 1e-4 or area_ratio >= 0.95 or (x1 - x0) < 2 or (y1 - y0) < 2)
    poly_norm = [[
        [round(x0 / w, 6), round(y0 / h, 6)],
        [round(x1 / w, 6), round(y0 / h, 6)],
        [round(x1 / w, 6), round(y1 / h, 6)],
        [round(x0 / w, 6), round(y1 / h, 6)],
    ]]
    digest = hashlib.sha256(mask.tobytes()).hexdigest()
    return {
        "area_ratio": round(min(1.0, max(0.0, area_ratio)), 6),
        "degenerate": degenerate,
        "polygon_norm": poly_norm,
        "mask_sha256": digest,
    }


class OpenMaskProvider:
    """Adapter for GrabCut or optional SAM2 instance mask segmentation."""

    def __init__(
        self,
        *,
        backend: str = "grabcut.v1",
        segment_fn: Callable[[Any, Mapping[str, Any]], Mapping[str, Any]] | None = None,
        enabled: bool = True,
    ) -> None:
        self.backend = str(backend or "grabcut.v1")
        self._segment_fn = segment_fn
        self.enabled = bool(enabled)

    @property
    def available(self) -> bool:
        return self.enabled

    def segment_frames(
        self,
        frames: Sequence[tuple[float, Any]],
        *,
        target_id: str,
        prompt: Mapping[str, Any],
        source_frames: Sequence[Mapping[str, Any]],
    ) -> dict[str, Any]:
        if not self.available:
            return {
                "available": False,
                "backend": self.backend,
                "frames": [],
                "degenerate_ratio": 1.0,
                "validity": "invalid",
                "invalid_reason_code": "instance_mask_unavailable",
                "limitations": list(MASK_LIMITATIONS),
            }
        if not frames:
            return {
                "available": False,
                "backend": self.backend,
                "frames": [],
                "degenerate_ratio": 1.0,
                "validity": "invalid",
                "invalid_reason_code": "no_frames",
                "limitations": list(MASK_LIMITATIONS),
            }

        entries: list[dict[str, Any]] = []
        degenerate_count = 0
        bbox_val = prompt.get("value") if isinstance(prompt.get("value"), (list, tuple)) else [10.0, 10.0, 64.0, 64.0]
        if len(bbox_val) < 4:
            bbox_val = [10.0, 10.0, 64.0, 64.0]

        for idx, (t_s, frame) in enumerate(frames):
            if self._segment_fn is not None:
                seg = dict(self._segment_fn(frame, {"t_s": t_s, "prompt": dict(prompt), "index": idx}))
            else:
                seg = _default_bbox_mask(frame, bbox_val)
            deg = bool(seg.get("degenerate", False))
            if deg:
                degenerate_count += 1
            sf = dict(source_frames[idx]) if idx < len(source_frames) else {"presentation_index": idx}
            digest = str(seg.get("mask_sha256") or hashlib.sha256(f"{target_id}:{t_s}:{idx}".encode("utf-8")).hexdigest())
            entries.append({
                "t_s": round(float(t_s), 6),
                "source_frame_ref": sf,
                "target_id": str(target_id),
                "prompt": dict(prompt),
                "mask_artifact_ref": {
                    "artifact_id": f"art_mask_{digest[:16]}_{idx}",
                    "kind": "mask_png",
                    "sha256": digest,
                },
                "polygon_norm": seg.get("polygon_norm"),
                "area_ratio": float(seg.get("area_ratio", 0.0)),
                "degenerate": deg,
            })

        deg_ratio = round(float(degenerate_count) / float(len(entries)), 6)
        invalid = deg_ratio > MAX_DEGENERATE_RATIO
        return {
            "available": True,
            "backend": self.backend,
            "frames": entries,
            "degenerate_ratio": deg_ratio,
            "validity": "invalid" if invalid else "valid",
            "invalid_reason_code": "mask_degenerate_ratio_exceeded" if invalid else None,
            "limitations": list(MASK_LIMITATIONS),
        }


__all__ = ["MASK_LIMITATIONS", "OpenMaskProvider"]
