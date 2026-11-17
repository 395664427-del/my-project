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


def _bbox_proxy_fallback(
    w: int,
    h: int,
    bbox_xywh: Sequence[float],
    *,
    reason: str = "bbox_proxy_not_pixel_mask",
) -> dict[str, Any]:
    """Explicit rectangular fallback marked invalid/degenerate (never presented as GrabCut)."""
    x, y, bw, bh = [float(v) for v in bbox_xywh[:4]]
    x0 = max(0, min(w - 1, int(round(x))))
    y0 = max(0, min(h - 1, int(round(y))))
    x1 = max(x0 + 1, min(w, int(round(x + max(1.0, bw)))))
    y1 = max(y0 + 1, min(h, int(round(y + max(1.0, bh)))))
    proxy_bytes = f"bbox_proxy:{w}x{h}:{x0},{y0},{x1},{y1}:{reason}".encode("utf-8")
    area_ratio = float((x1 - x0) * (y1 - y0)) / float(max(1, h * w))
    return {
        "area_ratio": round(min(1.0, max(0.0, area_ratio)), 6),
        "degenerate": True,
        "is_bbox_proxy": True,
        "backend": "bbox_proxy.v1",
        "polygon_norm": None,
        "frame_wh": [int(w), int(h)],
        "mask_sha256": hashlib.sha256(proxy_bytes).hexdigest(),
        "invalid_reason_code": "bbox_proxy_not_pixel_mask",
        "proxy_reason": str(reason),
    }


def _grabcut_pixel_mask(
    frame: Any,
    bbox_xywh: Sequence[float],
) -> dict[str, Any]:
    """Genuine pixel-level GrabCut segmentation over an HxWxC pixel image."""
    if not (isinstance(frame, np.ndarray) and frame.ndim == 3 and frame.shape[2] >= 3):
        return _bbox_proxy_fallback(640, 360, bbox_xywh, reason="non_image_input")
    h, w = int(frame.shape[0]), int(frame.shape[1])
    if h < 8 or w < 8:
        return _bbox_proxy_fallback(max(1, w), max(1, h), bbox_xywh, reason="frame_too_small")

    frame_bgr = frame[:, :, :3]
    if frame_bgr.dtype != np.uint8:
        frame_bgr = np.clip(frame_bgr, 0, 255).astype(np.uint8)

    x, y, bw, bh = [float(v) for v in bbox_xywh[:4]]
    # Leave at least 1px outer ring so cv2.grabCut has non-empty background samples.
    x0 = max(1, min(w - 3, int(round(x))))
    y0 = max(1, min(h - 3, int(round(y))))
    x1 = max(x0 + 4, min(w - 1, int(round(x + max(1.0, bw)))))
    y1 = max(y0 + 4, min(h - 1, int(round(y + max(1.0, bh)))))
    rw, rh = x1 - x0, y1 - y0
    if rw < 4 or rh < 4 or x1 >= w or y1 >= h:
        return _bbox_proxy_fallback(w, h, bbox_xywh, reason="bbox_too_small")

    roi = frame_bgr[y0:y1, x0:x1]
    if float(frame_bgr.std()) < 1.0 or float(roi.std()) < 0.5:
        return _bbox_proxy_fallback(w, h, bbox_xywh, reason="uniform_image_no_contrast")

    try:
        import cv2
    except Exception:  # noqa: BLE001
        return _bbox_proxy_fallback(w, h, bbox_xywh, reason="opencv_unavailable")

    mask = np.zeros((h, w), dtype=np.uint8)
    bgd_model = np.zeros((1, 65), dtype=np.float64)
    fgd_model = np.zeros((1, 65), dtype=np.float64)
    try:
        cv2.grabCut(
            np.ascontiguousarray(frame_bgr),
            mask,
            (x0, y0, rw, rh),
            bgd_model,
            fgd_model,
            5,
            cv2.GC_INIT_WITH_RECT,
        )
    except cv2.error:
        return _bbox_proxy_fallback(w, h, bbox_xywh, reason="grabcut_failed")

    fg_mask = np.where((mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD), 1, 0).astype(np.uint8)
    fg_pixels = int(fg_mask.sum())
    if fg_pixels == 0:
        return _bbox_proxy_fallback(w, h, bbox_xywh, reason="empty_foreground")

    inside_rect_fg = int(fg_mask[y0:y1, x0:x1].sum())
    rect_pixels = max(1, rw * rh)
    contours, _ = cv2.findContours(fg_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return _bbox_proxy_fallback(w, h, bbox_xywh, reason="no_contours")

    # Detect GrabCut failing to separate any sub-region inside the initialized rectangle.
    if inside_rect_fg >= int(rect_pixels * 0.995) and fg_pixels == inside_rect_fg:
        if len(contours) == 1 and len(contours[0]) <= 4:
            return _bbox_proxy_fallback(w, h, bbox_xywh, reason="rect_fill_without_refinement")

    largest = max(contours, key=cv2.contourArea)
    if float(cv2.contourArea(largest)) < 4.0:
        return _bbox_proxy_fallback(w, h, bbox_xywh, reason="contour_too_small")
    peri = float(cv2.arcLength(largest, True))
    approx = cv2.approxPolyDP(largest, max(1.0, 0.008 * peri), True)
    pts = approx.reshape(-1, 2)
    if len(pts) < 3:
        pts = largest.reshape(-1, 2)
    if len(pts) < 3:
        return _bbox_proxy_fallback(w, h, bbox_xywh, reason="degenerate_contour")

    area_ratio = float(fg_pixels) / float(max(1, h * w))
    degenerate = bool(area_ratio <= 1e-4 or area_ratio >= 0.95)
    poly_norm = [[[round(float(px) / float(w), 6), round(float(py) / float(h), 6)] for px, py in pts]]
    digest = hashlib.sha256(fg_mask.tobytes()).hexdigest()
    return {
        "area_ratio": round(min(1.0, max(0.0, area_ratio)), 6),
        "degenerate": degenerate,
        "is_bbox_proxy": False,
        "backend": "grabcut.v1",
        "polygon_norm": poly_norm,
        "frame_wh": [w, h],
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
                "is_bbox_proxy": False,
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
                "is_bbox_proxy": False,
                "limitations": list(MASK_LIMITATIONS),
            }

        entries: list[dict[str, Any]] = []
        degenerate_count = 0
        any_bbox_proxy = False
        bbox_val = prompt.get("value") if isinstance(prompt.get("value"), (list, tuple)) else [10.0, 10.0, 64.0, 64.0]
        if len(bbox_val) < 4:
            bbox_val = [10.0, 10.0, 64.0, 64.0]

        for idx, (t_s, frame) in enumerate(frames):
            if self._segment_fn is not None:
                seg = dict(self._segment_fn(frame, {"t_s": t_s, "prompt": dict(prompt), "index": idx}))
                seg_backend = str(seg.get("backend") or self.backend)
            else:
                seg = _grabcut_pixel_mask(frame, bbox_val)
                seg_backend = str(seg.get("backend") or self.backend)
            is_proxy = bool(seg.get("is_bbox_proxy", False))
            if is_proxy:
                any_bbox_proxy = True
            deg = bool(seg.get("degenerate", False)) or is_proxy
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
                "frame_wh": seg.get("frame_wh"),
                "area_ratio": float(seg.get("area_ratio", 0.0)),
                "degenerate": deg,
                "is_bbox_proxy": is_proxy,
                "backend": seg_backend,
            })

        deg_ratio = round(float(degenerate_count) / float(len(entries)), 6)
        invalid = deg_ratio > MAX_DEGENERATE_RATIO or any_bbox_proxy
        effective_backend = "bbox_proxy.v1" if any_bbox_proxy and self._segment_fn is None else self.backend
        if any_bbox_proxy:
            invalid_reason = "bbox_proxy_not_pixel_mask"
        elif invalid:
            invalid_reason = "mask_degenerate_ratio_exceeded"
        else:
            invalid_reason = None
        return {
            "available": not invalid,
            "backend": effective_backend,
            "frames": entries,
            "degenerate_ratio": deg_ratio,
            "validity": "invalid" if invalid else "valid",
            "invalid_reason_code": invalid_reason,
            "is_bbox_proxy": any_bbox_proxy,
            "limitations": list(MASK_LIMITATIONS),
        }


__all__ = ["MASK_LIMITATIONS", "OpenMaskProvider"]
