"""观察层的"凑近看"：定位运动区域 → 裁切放大 → 逐帧精看（spec 021）。

人看视频是两段的：先扫全片看"哪里动了"，再凑近看"到底发生了什么"。
这里补上第二段，服务于对话观察（A2），与交通管线的 ROI 裁决（服务候选事件）无关。

设计约束（见 specs/021-observe-roi-focus/）：
- 只做**一轮**精看，最多一次额外模型调用、12 帧；
- 放大倍数封顶 2.5×（再大就是插值噪声，模型会编细节）；
- 时间戳沿用源视频绝对秒数，保证引用点不漂。
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

import cv2
import numpy as np

#: 命中这些词时，即使画面没明显运动也做一次精看（静止的小目标不会产生帧差）。
FOCUS_TERMS = (
    "刀", "棍", "箱", "包裹", "手机", "持械", "武器", "遗留", "放大", "看清", "细节",
    "knife", "box", "bag", "phone", "weapon", "zoom", "close", "detail",
)


@dataclass(frozen=True)
class FocusRegion:
    """一次精看的目标区域。坐标是源视频像素系。"""

    x: int
    y: int
    w: int
    h: int
    t_start: float
    t_end: float
    area_ratio: float
    reason: str

    def padded(self, pad: float, frame_w: int, frame_h: int) -> "FocusRegion":
        px = int(self.w * pad)
        py = int(self.h * pad)
        x = max(0, self.x - px)
        y = max(0, self.y - py)
        w = min(frame_w - x, self.w + 2 * px)
        h = min(frame_h - y, self.h + 2 * py)
        return FocusRegion(x, y, w, h, self.t_start, self.t_end, self.area_ratio, self.reason)


def should_focus(question: str) -> bool:
    """问题是否在问"小目标/细节"——这类诉求光靠全片抽样看不出来。"""
    text = str(question or "").lower()
    return any(term in text for term in FOCUS_TERMS)


def detect_motion_region(
    frames: list[np.ndarray],
    timestamps: list[float],
    *,
    min_area_ratio: float = 0.005,
    min_span_s: float = 0.3,
) -> FocusRegion | None:
    """在已抽样的全片帧里找"动得最厉害的一块"，作为精看区域。

    返回 None 表示没有值得凑近看的地方（画面几乎静止），调用方应保持现状、不新增调用。

    实现要点（2026-11-01 实测调整）：
    - **逐间隔选峰**，不是把全片运动并成一块。旧做法会把 0s 的车和 15s 的人并进一个
      巨大的框，精看窗口落在片头（对"铁轨附近有没有人"这类问题毫无帮助）。
    - 选**单帧内最大连通域面积**最大的那个间隔；窗口取该间隔前后各 2 个采样点，
      让精看能看到"变化前后"。
    """
    if len(frames) < 2 or len(frames) != len(timestamps):
        return None
    gray = [cv2.cvtColor(f, cv2.COLOR_BGR2GRAY) if f.ndim == 3 else f for f in frames]
    h, w = gray[0].shape[:2]
    kernel = np.ones((9, 9), np.uint8)
    best: tuple[float, int, tuple[int, int, int, int], float] | None = None
    for idx in range(1, len(gray)):
        diff = cv2.absdiff(gray[idx], gray[idx - 1])
        diff = cv2.GaussianBlur(diff, (5, 5), 0)
        _, mask = cv2.threshold(diff, 25, 255, cv2.THRESH_BINARY)
        total_ratio = float((mask > 0).mean())
        if total_ratio < min_area_ratio:
            continue
        merged = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel, iterations=2)
        contours, _ = cv2.findContours(merged, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            continue
        blob = max(contours, key=cv2.contourArea)
        blob_area = float(cv2.contourArea(blob))
        if blob_area < 16 * 16:
            continue
        x, y, bw, bh = cv2.boundingRect(blob)
        # 打分：连通块面积占比（越大越值得看）
        score = blob_area / float(max(1, w * h))
        if best is None or score > best[0]:
            best = (score, idx, (int(x), int(y), int(bw), int(bh)), total_ratio)
    if best is None:
        return None
    score, idx, bbox, _ = best
    lo = max(0, idx - 2)
    hi = min(len(timestamps) - 1, idx + 2)
    span = float(timestamps[hi]) - float(timestamps[lo])
    if span < min_span_s and len(timestamps) <= 3:
        return None
    x, y, bw, bh = bbox
    return FocusRegion(
        x=x, y=y, w=bw, h=bh,
        t_start=float(timestamps[lo]), t_end=float(timestamps[hi]),
        area_ratio=round(score, 4), reason="motion",
    )


def _extract_focus_uncached(
    video_path: str | Path,
    region: FocusRegion,
    *,
    frame_w: int,
    frame_h: int,
    fps: float = 6.0,
    max_frames: int = 12,
    pad: float = 0.2,
    upscale_cap: float = 2.5,
    min_short_side: int = 256,
    jpeg_quality: int = 88,
) -> tuple[list[str], list[float], float]:
    """裁切 + 放大 + 叠加绝对时间戳；返回 (base64 帧, 时间戳, 实际放大倍数)。"""
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return [], [], 1.0
    try:
        duration = float(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0) / max(1.0, float(cap.get(cv2.CAP_PROP_FPS) or 25.0))
        t0 = max(0.0, float(region.t_start))
        t1 = min(duration or float(region.t_end), float(region.t_end))
        if t1 <= t0:
            t1 = min(duration or t0 + 1.0, t0 + 1.0)
        step = 1.0 / max(1.0, float(fps))
        stamps: list[float] = []
        t = t0
        while t <= t1 + 1e-6 and len(stamps) < max_frames:
            stamps.append(round(t, 3))
            t += step
        if len(stamps) < 2:
            stamps = [t0, min(t1, t0 + step)]

        area = region.padded(pad, frame_w, frame_h)
        scale = 1.0
        short_side = min(area.w, area.h)
        if short_side > 0 and short_side < min_short_side:
            scale = min(upscale_cap, max(1.0, min_short_side / float(short_side)))
        payloads: list[str] = []
        kept: list[float] = []
        for stamp in stamps:
            cap.set(cv2.CAP_PROP_POS_MSEC, stamp * 1000.0)
            ok, frame = cap.read()
            if not ok:
                continue
            crop = frame[area.y:area.y + area.h, area.x:area.x + area.w]
            if crop.size == 0:
                continue
            if scale > 1.0:
                crop = cv2.resize(crop, (int(area.w * scale), int(area.h * scale)),
                                  interpolation=cv2.INTER_CUBIC)
            # 与全片帧同口径：左上角写绝对秒数，引用点才不会漂。
            cv2.putText(crop, f"t={stamp:.2f}s x{scale:.1f}", (6, 18),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 2)
            ok_jpg, buf = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, jpeg_quality])
            if not ok_jpg:
                continue
            payloads.append(base64.b64encode(buf.tobytes()).decode("ascii"))
            kept.append(stamp)
        return payloads, kept, round(scale, 2)
    finally:
        cap.release()

def extract_focus_frames(
    video_path: str | Path,
    region: FocusRegion,
    *,
    frame_w: int,
    frame_h: int,
    fps: float = 6.0,
    max_frames: int = 12,
    pad: float = 0.2,
    upscale_cap: float = 2.5,
    min_short_side: int = 256,
    jpeg_quality: int = 88,
) -> tuple[list[str], list[float], float]:
    """带缓存的 ROI 抽帧入口（P1-A）；参数与 `_extract_focus_uncached` 一致。"""
    from ..media import frame_cache

    if not frame_cache.enabled():
        return _extract_focus_uncached(
            video_path, region, frame_w=frame_w, frame_h=frame_h, fps=fps,
            max_frames=max_frames, pad=pad, upscale_cap=upscale_cap,
            min_short_side=min_short_side, jpeg_quality=jpeg_quality)
    key = frame_cache.make_key(video_path, kind="roi_focus", params={
        "region": [float(region.x), float(region.y), float(region.w),
                   float(region.h), float(region.t_start), float(region.t_end)],
        "frame_w": int(frame_w), "frame_h": int(frame_h), "fps": float(fps),
        "max_frames": int(max_frames), "pad": float(pad),
        "upscale_cap": float(upscale_cap), "min_short_side": int(min_short_side),
        "jpeg_quality": int(jpeg_quality),
    })
    hit = frame_cache.load(key)
    if hit is not None:
        try:
            return list(hit["frames"]), [float(x) for x in hit["stamps"]], float(hit["scale"])
        except (KeyError, TypeError, ValueError):
            pass
    frames, stamps, scale = _extract_focus_uncached(
        video_path, region, frame_w=frame_w, frame_h=frame_h, fps=fps,
        max_frames=max_frames, pad=pad, upscale_cap=upscale_cap,
        min_short_side=min_short_side, jpeg_quality=jpeg_quality)
    if frames:
        frame_cache.store(key, {"frames": list(frames),
                                "stamps": [float(x) for x in stamps],
                                "scale": float(scale)})
    return frames, stamps, scale


def extract_dynamic_focus_frames(
    video_path: str | Path,
    crop_sequence: Sequence[Any],
    *,
    frames_bgr: Sequence[Any] | None = None,
    fps: float = 6.0,
    upscale_cap: float = 2.5,
    min_short_side: int = 256,
    jpeg_quality: int = 88,
    target_label: str = "",
) -> tuple[list[str], list[float], float, dict[str, Any]]:
    """059 T015：按 1€ Filter / SOT 逐帧跟踪框裁切并稳尺寸放大，明确水印 `[handle·interp]` / `[track_lost_pad]`。"""
    import base64

    import cv2

    from ..media import frames as frames_mod

    if not crop_sequence:
        return [], [], 1.0, {"dynamic_tracking": False}

    seq = list(crop_sequence)
    if frames_bgr is None or len(frames_bgr) != len(seq):
        t0 = max(0.0, float(seq[0].t))
        t1 = max(t0 + 0.4, float(seq[-1].t))
        step_res = frames_mod.decode_step_frames(
            video_path,
            t0,
            t1,
            frame_step=1,
            width=1280,
            max_frames=min(24, max(4, len(seq))),
        )
        frames_bgr = step_res.frames_bgr
        decoded_times = step_res.timestamps
        src_frames = step_res.source_frames
    else:
        decoded_times = [float(c.t) for c in seq]
        src_frames = []

    if not frames_bgr:
        return [], [], 1.0, {"dynamic_tracking": True, "frames_decoded": 0}

    ref_crop = seq[0]
    short_side = max(1, min(int(ref_crop.w), int(ref_crop.h)))
    scale = min(upscale_cap, max(1.0, float(min_short_side) / float(short_side))) if short_side < min_short_side else 1.0
    out_w = max(64, int(round(float(ref_crop.w) * scale)) & ~1)
    out_h = max(64, int(round(float(ref_crop.h) * scale)) & ~1)

    payloads: list[str] = []
    kept: list[float] = []
    states: list[str] = []
    for idx, frame in enumerate(frames_bgr):
        fh, fw = frame.shape[:2]
        ts = float(decoded_times[idx]) if idx < len(decoded_times) else float(seq[-1].t)
        box = min(seq, key=lambda c: abs(float(c.t) - ts))
        # Clamp per-frame moving crop relative to actual decoded frame size
        cx = max(0, min(fw - 2, int(round(float(box.x)))))
        cy = max(0, min(fh - 2, int(round(float(box.y)))))
        cw = max(2, min(fw - cx, int(round(float(box.w)))))
        ch = max(2, min(fh - cy, int(round(float(box.h)))))
        crop = frame[cy : cy + ch, cx : cx + cw]
        if crop.size == 0:
            continue
        interp = cv2.INTER_CUBIC if (out_w > cw or out_h > ch) else cv2.INTER_AREA
        resized = cv2.resize(crop, (out_w, out_h), interpolation=interp)
        state = str(getattr(box, "state", "observed") or "observed")
        states.append(state)
        badge = f"t={ts:.2f}s x{scale:.1f}"
        if state == "interp":
            tag = f"{target_label}·interp" if target_label else "interp"
            badge += f" [{tag}]"
        elif state == "track_lost_pad":
            badge += " [track_lost_pad]"
        cv2.rectangle(resized, (2, 2), (min(out_w - 2, 12 + len(badge) * 8), 24), (10, 14, 22), -1)
        color = (0, 140, 255) if state == "track_lost_pad" else (0, 255, 255)
        cv2.putText(resized, badge, (6, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.44, color, 1, cv2.LINE_AA)
        ok_jpg, buf = cv2.imencode(".jpg", resized, [int(cv2.IMWRITE_JPEG_QUALITY), jpeg_quality])
        if not ok_jpg:
            continue
        payloads.append(base64.b64encode(buf.tobytes()).decode("ascii"))
        kept.append(round(ts, 4))

    return payloads, kept, round(scale, 2), {
        "dynamic_tracking": True,
        "output_size": [out_w, out_h],
        "states": states,
        "interp_count": sum(1 for s in states if s == "interp"),
        "track_lost_count": sum(1 for s in states if s == "track_lost_pad"),
        "source_frames": src_frames,
    }

