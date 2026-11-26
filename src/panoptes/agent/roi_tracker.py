"""Dynamic target-following ROI smoother & zero-token local SOT fallback (059 US2 / T015).

- Replaces stationary center crop on `zoom` with velocity-adaptive **1€ Filter** smoothing
  around `WorkingSet.entity_graph` / `roi_keyframes` and dual-target union centering (+25% pad);
- Explicitly burns `[interp]` / `[track_lost_pad]` status annotations when interpolating or padding lost tracks;
- When `target_handle` is absent and single-frame `roi` + `anchor_t` are given, launches a
  deterministic zero-token local SOT fallback (`TrackerCSRT` when opencv-contrib is installed,
  else bidirectional Lucas-Kanade sparse optical flow + template NCC) controlled by
  `PANOPTES_ENABLE_LOCAL_SOT_FALLBACK`.
"""
from __future__ import annotations

import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

import cv2
import numpy as np


def local_sot_fallback_enabled() -> bool:
    raw = os.environ.get("PANOPTES_ENABLE_LOCAL_SOT_FALLBACK", "1").strip().lower()
    return raw not in ("0", "false", "no", "off")


class OneEuroFilter1D:
    """Casiez et al. (2012) 1€ adaptive low-pass filter for jitter-free, low-lag ROI tracking."""

    def __init__(
        self,
        *,
        min_cutoff: float = 1.2,
        beta: float = 0.015,
        d_cutoff: float = 1.0,
    ) -> None:
        self.min_cutoff = max(1e-4, float(min_cutoff))
        self.beta = max(0.0, float(beta))
        self.d_cutoff = max(1e-4, float(d_cutoff))
        self._x_prev: float | None = None
        self._dx_prev: float = 0.0
        self._t_prev: float | None = None

    @staticmethod
    def _alpha(cutoff: float, dt: float) -> float:
        tau = 1.0 / (2.0 * math.pi * max(1e-5, cutoff))
        return 1.0 / (1.0 + tau / max(1e-5, dt))

    def step(self, x: float, t: float) -> float:
        val = float(x)
        ts = float(t)
        if self._x_prev is None or self._t_prev is None or ts <= self._t_prev:
            self._x_prev = val
            self._dx_prev = 0.0
            self._t_prev = ts
            return val
        dt = max(1e-4, ts - self._t_prev)
        dx = (val - self._x_prev) / dt
        a_d = self._alpha(self.d_cutoff, dt)
        dx_hat = a_d * dx + (1.0 - a_d) * self._dx_prev
        cutoff = self.min_cutoff + self.beta * abs(dx_hat)
        a = self._alpha(cutoff, dt)
        x_hat = a * val + (1.0 - a) * self._x_prev
        self._x_prev = x_hat
        self._dx_prev = dx_hat
        self._t_prev = ts
        return x_hat


@dataclass(frozen=True)
class SmoothedCropFrame:
    t: float
    x: int
    y: int
    w: int
    h: int
    state: str  # "observed" | "interp" | "track_lost_pad"


def _norm_xyxy(box: Sequence[float]) -> tuple[float, float, float, float]:
    vals = [float(v) for v in box[:4]]
    x1, y1, x2, y2 = vals
    if x2 < x1:
        x1, x2 = x2, x1
    if y2 < y1:
        y1, y2 = y2, y1
    return x1, y1, max(x1 + 2.0, x2), max(y1 + 2.0, y2)


def _lerp_box_at(
    anchors: Sequence[tuple[float, tuple[float, float, float, float]]],
    t: float,
    *,
    gap_lost_s: float = 0.5,
) -> tuple[tuple[float, float, float, float], str]:
    """Interpolate sorted `[(t, xyxy), ...]` at `t` and classify observed / interp / track_lost_pad."""
    if len(anchors) == 1:
        t0, box0 = anchors[0]
        state = "observed" if abs(t - t0) <= 0.15 else ("interp" if abs(t - t0) <= gap_lost_s else "track_lost_pad")
        return box0, state
    first_t, first_box = anchors[0]
    last_t, last_box = anchors[-1]
    if t <= first_t:
        dist = first_t - t
        state = "observed" if dist <= 0.12 else ("interp" if dist <= gap_lost_s else "track_lost_pad")
        return first_box, state
    if t >= last_t:
        dist = t - last_t
        state = "observed" if dist <= 0.12 else ("interp" if dist <= gap_lost_s else "track_lost_pad")
        return last_box, state
    for (ta, ba), (tb, bb) in zip(anchors, anchors[1:], strict=False):
        if ta <= t <= tb:
            if abs(t - ta) <= 0.08 or abs(tb - t) <= 0.08:
                nearest = ba if abs(t - ta) <= abs(tb - t) else bb
                return nearest, "observed"
            gap = max(1e-4, tb - ta)
            ratio = (t - ta) / gap
            inter = tuple(ba[i] * (1.0 - ratio) + bb[i] * ratio for i in range(4))
            nearest_dist = min(t - ta, tb - t)
            state = "track_lost_pad" if nearest_dist > gap_lost_s else "interp"
            return (inter[0], inter[1], inter[2], inter[3]), state
    return last_box, "track_lost_pad"


def _union_xyxy(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    return min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])


def _expand_and_clamp(
    xyxy: tuple[float, float, float, float],
    *,
    pad: float,
    frame_w: int,
    frame_h: int,
    min_box_px: int = 16,
) -> tuple[int, int, int, int]:
    x1, y1, x2, y2 = xyxy
    bw = max(float(min_box_px), x2 - x1)
    bh = max(float(min_box_px), y2 - y1)
    cx = 0.5 * (x1 + x2)
    cy = 0.5 * (y1 + y2)
    ext_w = min(float(frame_w), bw * (1.0 + 2.0 * max(0.0, float(pad))))
    ext_h = min(float(frame_h), bh * (1.0 + 2.0 * max(0.0, float(pad))))
    nx1 = max(0, int(round(cx - ext_w * 0.5)))
    ny1 = max(0, int(round(cy - ext_h * 0.5)))
    if nx1 + ext_w > frame_w:
        nx1 = max(0, int(frame_w - ext_w))
    if ny1 + ext_h > frame_h:
        ny1 = max(0, int(frame_h - ext_h))
    nx2 = min(frame_w, max(nx1 + 2, int(round(nx1 + ext_w))))
    ny2 = min(frame_h, max(ny1 + 2, int(round(ny1 + ext_h))))
    return nx1, ny1, max(2, nx2 - nx1), max(2, ny2 - ny1)


def _parse_keyframes(
    keyframes: Sequence[Mapping[str, Any]],
) -> list[tuple[float, tuple[float, float, float, float]]]:
    parsed: list[tuple[float, tuple[float, float, float, float]]] = []
    for item in keyframes or ():
        if not isinstance(item, Mapping):
            continue
        raw_t = item.get("t")
        raw_box = item.get("bbox")
        if raw_t is None or not isinstance(raw_box, (list, tuple)) or len(raw_box) < 4:
            continue
        try:
            t_val = float(raw_t)
            box = _norm_xyxy(raw_box)
        except (TypeError, ValueError):
            continue
        if math.isfinite(t_val):
            parsed.append((t_val, box))
    parsed.sort(key=lambda pair: pair[0])
    return parsed


def smooth_keyframes(
    keyframes: Sequence[Mapping[str, Any]],
    target_times: Sequence[float],
    *,
    frame_w: int,
    frame_h: int,
    secondary_keyframes: Sequence[Mapping[str, Any]] | None = None,
    pad: float = 0.25,
    gap_lost_s: float = 0.5,
    min_cutoff: float = 1.2,
    beta: float = 0.015,
) -> list[SmoothedCropFrame]:
    """Smooth one trajectory (or dual-target real-time union) across timestamps via 1€ Filter."""
    anchors_a = _parse_keyframes(keyframes)
    if not anchors_a or not target_times or frame_w <= 0 or frame_h <= 0:
        return []
    anchors_b = _parse_keyframes(secondary_keyframes or ())

    f_cx = OneEuroFilter1D(min_cutoff=min_cutoff, beta=beta)
    f_cy = OneEuroFilter1D(min_cutoff=min_cutoff, beta=beta)
    f_w = OneEuroFilter1D(min_cutoff=max(0.5, min_cutoff * 0.7), beta=beta * 0.5)
    f_h = OneEuroFilter1D(min_cutoff=max(0.5, min_cutoff * 0.7), beta=beta * 0.5)

    out: list[SmoothedCropFrame] = []
    for ts in sorted(float(t) for t in target_times):
        box_a, state_a = _lerp_box_at(anchors_a, ts, gap_lost_s=gap_lost_s)
        box = box_a
        state = state_a
        if anchors_b:
            box_b, state_b = _lerp_box_at(anchors_b, ts, gap_lost_s=gap_lost_s)
            box = _union_xyxy(box_a, box_b)
            if state_a == "track_lost_pad" or state_b == "track_lost_pad":
                state = "track_lost_pad"
            elif state_a == "interp" or state_b == "interp":
                state = "interp"
        bw = max(8.0, box[2] - box[0])
        bh = max(8.0, box[3] - box[1])
        cx = f_cx.step(0.5 * (box[0] + box[2]), ts)
        cy = f_cy.step(0.5 * (box[1] + box[3]), ts)
        sw = max(8.0, f_w.step(bw, ts))
        sh = max(8.0, f_h.step(bh, ts))
        crop_x, crop_y, crop_w, crop_h = _expand_and_clamp(
            (cx - 0.5 * sw, cy - 0.5 * sh, cx + 0.5 * sw, cy + 0.5 * sh),
            pad=pad,
            frame_w=frame_w,
            frame_h=frame_h,
        )
        out.append(SmoothedCropFrame(t=round(ts, 4), x=crop_x, y=crop_y, w=crop_w, h=crop_h, state=state))
    return out


def _create_csrt_tracker():
    for owner in (cv2, getattr(cv2, "legacy", None)):
        if owner is None:
            continue
        creator = getattr(owner, "TrackerCSRT_create", None)
        if callable(creator):
            try:
                return creator()
            except Exception:  # noqa: BLE001
                continue
    return None


def _track_lk_step(
    prev_gray: np.ndarray,
    curr_gray: np.ndarray,
    prev_box: tuple[float, float, float, float],
    *,
    frame_w: int,
    frame_h: int,
) -> tuple[tuple[float, float, float, float] | None, float]:
    """Deterministic zero-token sparse LK optical-flow displacement for non-contrib OpenCV builds."""
    x, y, bw, bh = prev_box
    x0 = max(0, int(round(x)))
    y0 = max(0, int(round(y)))
    x1 = min(frame_w, int(round(x + bw)))
    y1 = min(frame_h, int(round(y + bh)))
    if x1 - x0 < 8 or y1 - y0 < 8:
        return None, 0.0
    roi_gray = prev_gray[y0:y1, x0:x1]
    pts = cv2.goodFeaturesToTrack(roi_gray, maxCorners=24, qualityLevel=0.05, minDistance=3)
    if pts is not None and len(pts) >= 3:
        p0 = pts.astype(np.float32)
        p0[:, 0, 0] += float(x0)
        p0[:, 0, 1] += float(y0)
        p1, st, _err = cv2.calcOpticalFlowPyrLK(
            prev_gray,
            curr_gray,
            p0,
            None,
            winSize=(15, 15),
            maxLevel=2,
        )
        if p1 is not None and st is not None:
            good_mask = st.reshape(-1) == 1
            if int(good_mask.sum()) >= 2:
                delta = p1.reshape(-1, 2)[good_mask] - p0.reshape(-1, 2)[good_mask]
                dx = float(np.median(delta[:, 0]))
                dy = float(np.median(delta[:, 1]))
                if math.isfinite(dx) and math.isfinite(dy):
                    nx = max(0.0, min(float(frame_w - bw), x + dx))
                    ny = max(0.0, min(float(frame_h - bh), y + dy))
                    conf = min(1.0, float(good_mask.sum()) / float(max(3, len(pts))))
                    return (nx, ny, bw, bh), conf

    # Fallback normalized cross-correlation search around prev_box
    pad_s = max(12, int(round(max(bw, bh) * 0.45)))
    sx0 = max(0, x0 - pad_s)
    sy0 = max(0, y0 - pad_s)
    sx1 = min(frame_w, x1 + pad_s)
    sy1 = min(frame_h, y1 + pad_s)
    search_patch = curr_gray[sy0:sy1, sx0:sx1]
    if search_patch.shape[0] <= roi_gray.shape[0] or search_patch.shape[1] <= roi_gray.shape[1]:
        return None, 0.0
    res = cv2.matchTemplate(search_patch, roi_gray, cv2.TM_CCOEFF_NORMED)
    _min_v, max_v, _min_l, max_l = cv2.minMaxLoc(res)
    if float(max_v) < 0.45:
        return None, 0.0
    return (float(sx0 + max_l[0]), float(sy0 + max_l[1]), float(bw), float(bh)), float(max_v)


def _track_direction(
    frames_bgr: Sequence[np.ndarray],
    timestamps: Sequence[float],
    order_indices: Sequence[int],
    anchor_box_xywh: tuple[float, float, float, float],
    *,
    frame_w: int,
    frame_h: int,
    use_csrt: bool,
) -> tuple[dict[int, tuple[tuple[float, float, float, float], str]], str]:
    results: dict[int, tuple[tuple[float, float, float, float], str]] = {}
    if not order_indices:
        return results, "none"
    idx0 = order_indices[0]
    results[idx0] = (anchor_box_xywh, "observed")
    if len(order_indices) == 1:
        return results, "csrt" if use_csrt else "lk_optical_flow_template"

    tracker = _create_csrt_tracker() if use_csrt else None
    method = "csrt" if tracker is not None else "lk_optical_flow_template"
    init_box = tuple(int(round(v)) for v in anchor_box_xywh)
    if tracker is not None:
        try:
            ok_init = tracker.init(frames_bgr[idx0], init_box)
            if ok_init is False:
                tracker = None
                method = "lk_optical_flow_template"
        except Exception:  # noqa: BLE001
            tracker = None
            method = "lk_optical_flow_template"

    last_box = anchor_box_xywh
    last_gray = cv2.cvtColor(frames_bgr[idx0], cv2.COLOR_BGR2GRAY)
    lost = False
    for idx in order_indices[1:]:
        if lost:
            results[idx] = (last_box, "track_lost_pad")
            continue
        frame = frames_bgr[idx]
        if tracker is not None:
            ok_trk, new_box = tracker.update(frame)
            if ok_trk and len(new_box) == 4 and float(new_box[2]) >= 4.0 and float(new_box[3]) >= 4.0:
                last_box = (
                    max(0.0, float(new_box[0])),
                    max(0.0, float(new_box[1])),
                    float(new_box[2]),
                    float(new_box[3]),
                )
                results[idx] = (last_box, "observed")
            else:
                lost = True
                results[idx] = (last_box, "track_lost_pad")
        else:
            curr_gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            next_box, conf = _track_lk_step(last_gray, curr_gray, last_box, frame_w=frame_w, frame_h=frame_h)
            if next_box is not None and conf >= 0.45:
                last_box = next_box
                last_gray = curr_gray
                results[idx] = (last_box, "observed")
            else:
                lost = True
                results[idx] = (last_box, "track_lost_pad")
    return results, method


def run_local_sot_tracker(
    video_path: str | Path,
    *,
    start_s: float,
    end_s: float,
    initial_xyxy: Sequence[float],
    anchor_t: float,
    fps: float = 6.0,
    max_frames: int = 16,
    pad: float = 0.25,
) -> dict[str, Any]:
    """Bidirectional zero-token local SOT fallback when detector target_handle is missing."""
    if not local_sot_fallback_enabled():
        return {
            "ok": False,
            "reason_code": "local_sot_disabled",
            "frames": [],
            "timestamps": [],
            "crops": [],
            "tracker_method": "disabled",
        }
    from ..media import frames as frames_mod

    path = Path(str(video_path))
    step_res = frames_mod.decode_step_frames(
        path,
        max(0.0, float(start_s)),
        max(float(start_s) + 0.4, float(end_s)),
        frame_step=max(1, int(round(25.0 / max(1.0, float(fps or 6.0))))) if float(fps or 0) > 0 else 1,
        width=960,
        max_frames=min(24, max(4, int(max_frames or 12))),
    )
    if not step_res.frames_bgr:
        return {
            "ok": False,
            "reason_code": "no_frames",
            "frames": [],
            "timestamps": [],
            "crops": [],
            "tracker_method": "unavailable",
        }

    frames_bgr = step_res.frames_bgr
    stamps = step_res.timestamps
    fh, fw = frames_bgr[0].shape[:2]
    ax1, ay1, ax2, ay2 = _norm_xyxy(initial_xyxy)
    # Clamp initial box inside decoded resolution
    ax1 = max(0.0, min(float(fw - 8), ax1))
    ay1 = max(0.0, min(float(fh - 8), ay1))
    ax2 = max(ax1 + 8.0, min(float(fw), ax2))
    ay2 = max(ay1 + 8.0, min(float(fh), ay2))
    init_xywh = (ax1, ay1, ax2 - ax1, ay2 - ay1)

    anchor_idx = min(range(len(stamps)), key=lambda i: abs(float(stamps[i]) - float(anchor_t)))
    fwd_indices = list(range(anchor_idx, len(frames_bgr)))
    bwd_indices = list(range(anchor_idx, -1, -1))
    has_csrt = _create_csrt_tracker() is not None

    fwd_map, method_f = _track_direction(
        frames_bgr, stamps, fwd_indices, init_xywh, frame_w=fw, frame_h=fh, use_csrt=has_csrt,
    )
    bwd_map, method_b = _track_direction(
        frames_bgr, stamps, bwd_indices, init_xywh, frame_w=fw, frame_h=fh, use_csrt=has_csrt,
    )
    combined = {**bwd_map, **fwd_map}
    keyframes = [
        {
            "t": stamps[i],
            "bbox": [
                combined[i][0][0],
                combined[i][0][1],
                combined[i][0][0] + combined[i][0][2],
                combined[i][0][1] + combined[i][0][3],
            ],
            "state": combined[i][1],
        }
        for i in range(len(frames_bgr))
        if i in combined
    ]
    smoothed = smooth_keyframes(keyframes, stamps, frame_w=fw, frame_h=fh, pad=pad)
    # Preserve explicit track_lost_pad labels propagated from SOT tracker
    crops: list[SmoothedCropFrame] = []
    for i, item in enumerate(smoothed):
        trk_state = combined.get(i, (None, "track_lost_pad"))[1]
        final_state = "track_lost_pad" if trk_state == "track_lost_pad" else item.state
        crops.append(SmoothedCropFrame(t=item.t, x=item.x, y=item.y, w=item.w, h=item.h, state=final_state))

    tracker_method = method_f if method_f == method_b else f"{method_f}+{method_b}"
    return {
        "ok": True,
        "frames_bgr": frames_bgr,
        "timestamps": stamps,
        "crops": crops,
        "tracker_method": tracker_method,
        "frame_size": [fw, fh],
        "anchor_index": anchor_idx,
        "source_frames": step_res.source_frames,
    }


__all__ = [
    "OneEuroFilter1D",
    "SmoothedCropFrame",
    "local_sot_fallback_enabled",
    "run_local_sot_tracker",
    "smooth_keyframes",
]
