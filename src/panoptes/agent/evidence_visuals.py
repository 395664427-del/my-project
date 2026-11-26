"""Keyframe screenshot caching and zero-token small-model BBOX hydration for session answers and AR HUD.

This module is strictly media/measurement-level:
- Caches decoded keyframe JPEGs into the existing per-user video frame directory so
  ``/api/videos/{video_id}/frames/{t_s:.2f}s.jpg`` resolves with owner-checked files.
- Projects real detector/tracker boxes from the current turn (e.g. ``detect_window``,
  ``track_window``, ``WorkingSet.entity_graph.tracklets``) into normalized ``[0..1]`` XYWH overlays.
- When observed or cited timestamps lack detector boxes and local ``yolox_s.onnx`` weights exist,
  runs zero-token local YOLOX + MOT to hydrate real bounding boxes without fabricating detections.
- When weights or media are unavailable, returns explicit ``detector_available=False`` status.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any, Mapping, Sequence

DEFAULT_MODEL_PATH = "var/models/yolox_s.onnx"
DEFAULT_CONF_THRESHOLD = 0.25
DEFAULT_MAX_KEYFRAMES = 8
DEFAULT_HUD_MAX_FRAMES = 16
MAX_KEYFRAME_WIDTH = 640

_DETECTOR_LOCK = threading.Lock()
_CACHED_DETECTOR_KEY: tuple[str, float] | None = None
_CACHED_DETECTOR: Any = None


def _safe_float(value: Any, default: float | None = None) -> float | None:
    try:
        if value is None or isinstance(value, bool):
            return default
        out = float(value)
        if out != out:  # NaN guard
            return default
        return out
    except (TypeError, ValueError):
        return default


def _clip_norm(val: float) -> float:
    return max(0.0, min(1.0, float(val)))


def _normalize_xywh(
    bbox: Any,
    width: float,
    height: float,
    *,
    coordinate_space: str = "pixel",
) -> tuple[list[float], list[float]] | None:
    """Return ``(normalized_xywh, pixel_xywh)`` or ``None`` if invalid/empty."""
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        return None
    nums = [_safe_float(v) for v in bbox]
    if any(v is None for v in nums):
        return None
    x, y, w, h = (float(nums[0]), float(nums[1]), float(nums[2]), float(nums[3]))
    if w <= 0.0 or h <= 0.0:
        return None
    space = str(coordinate_space or "pixel").strip().lower()
    if space in {"normalized", "normalized_xywh", "ratio"}:
        nx = _clip_norm(x)
        ny = _clip_norm(y)
        nw = _clip_norm(min(w, 1.0 - nx))
        nh = _clip_norm(min(h, 1.0 - ny))
        if nw <= 0.0 or nh <= 0.0:
            return None
        px = [
            round(nx * max(1.0, width), 1),
            round(ny * max(1.0, height), 1),
            round(nw * max(1.0, width), 1),
            round(nh * max(1.0, height), 1),
        ]
        return ([round(nx, 4), round(ny, 4), round(nw, 4), round(nh, 4)], px)

    if width <= 0.0 or height <= 0.0:
        return None
    nx = _clip_norm(x / width)
    ny = _clip_norm(y / height)
    nw = _clip_norm(min(w / width, 1.0 - nx))
    nh = _clip_norm(min(h / height, 1.0 - ny))
    if nw <= 0.0 or nh <= 0.0:
        return None
    px = [round(x, 1), round(y, 1), round(w, 1), round(h, 1)]
    return ([round(nx, 4), round(ny, 4), round(nw, 4), round(nh, 4)], px)


def _get_detector() -> tuple[Any, str]:
    """Load local YOLOX-S detector if weights are available (never fabricates weights)."""
    global _CACHED_DETECTOR_KEY, _CACHED_DETECTOR
    from ..smallmodel.detector import YoloXDetector, resolve_model_path

    try:
        path = resolve_model_path(DEFAULT_MODEL_PATH)
    except Exception:  # noqa: BLE001
        return None, "detector_unavailable"
    if not path.is_file():
        return None, "detector_unavailable"
    try:
        mtime = float(os.path.getmtime(path))
    except OSError:
        mtime = 0.0
    key = (str(path), mtime)
    with _DETECTOR_LOCK:
        if _CACHED_DETECTOR_KEY == key and _CACHED_DETECTOR is not None:
            return _CACHED_DETECTOR, ""
        detector = YoloXDetector(
            str(path),
            conf_threshold=DEFAULT_CONF_THRESHOLD,
            vehicles_only=False,
        )
        if not getattr(detector, "available", False):
            return None, "detector_unavailable"
        _CACHED_DETECTOR_KEY = key
        _CACHED_DETECTOR = detector
        return detector, ""


def _video_source_path(settings: Any, video: Mapping[str, Any] | None) -> Path | None:
    if not isinstance(video, Mapping):
        return None
    rel = str(video.get("rel_path") or "").strip()
    if not rel:
        return None
    var_dir = Path(str(getattr(settings, "var_dir", "") or "var"))
    path = var_dir / rel
    return path if path.is_file() else None


def _video_frames_dir(settings: Any, *, tenant_id: str, user_id: str, video_id: str) -> Path:
    var_dir = Path(str(getattr(settings, "var_dir", "") or "var"))
    return var_dir / "library" / str(tenant_id) / str(user_id) / str(video_id) / "frames"


def _hud_cache_path(settings: Any, *, tenant_id: str, user_id: str, video_id: str) -> Path:
    var_dir = Path(str(getattr(settings, "var_dir", "") or "var"))
    return var_dir / "library" / str(tenant_id) / str(user_id) / str(video_id) / "hud_boxes.json"


def _frame_url(video_id: str, t_s: float) -> str:
    return f"/api/videos/{video_id}/frames/{max(0.0, float(t_s)):.2f}s.jpg"


def _frame_filename(t_s: float) -> str:
    return f"{max(0.0, float(t_s)):.2f}s.jpg"


def _bbox_filename(t_s: float) -> str:
    return f"bbox_{max(0.0, float(t_s)):.2f}s.jpg"


def _merge_sorted_times(raw_times: Sequence[float], *, min_gap_s: float = 0.35, limit: int = 8) -> list[float]:
    clean = sorted({round(max(0.0, float(t)), 2) for t in raw_times if _safe_float(t) is not None})
    if not clean:
        return []
    merged: list[float] = []
    for t in clean:
        if not merged or abs(t - merged[-1]) >= min_gap_s:
            merged.append(t)
    if len(merged) <= limit:
        return merged
    if limit <= 1:
        return [merged[0]]
    step = (len(merged) - 1) / float(limit - 1)
    chosen = [merged[int(round(i * step))] for i in range(limit)]
    return list(dict.fromkeys(chosen))


def _clamp_time(t_s: float, duration_s: float) -> float:
    t = max(0.0, float(t_s))
    if duration_s > 0.0:
        cap = max(0.0, duration_s - 0.05) if duration_s > 0.1 else duration_s
        t = min(t, cap)
    return round(t, 2)


def _extract_turn_boxes(
    *,
    video_id: str,
    answer: Mapping[str, Any],
    working_set: Mapping[str, Any] | None,
    width: float,
    height: float,
) -> tuple[dict[float, list[dict[str, Any]]], str]:
    """Collect real detector/tracklet boxes already attached to this turn."""
    boxes_by_t: dict[float, list[dict[str, Any]]] = {}
    method = ""

    def _add_box(
        t_val: Any,
        *,
        label: Any,
        confidence: Any,
        bbox: Any,
        track_id: Any = None,
        source: str = "detect_window",
        coordinate_space: str = "pixel",
    ) -> None:
        t_num = _safe_float(t_val)
        if t_num is None:
            return
        norm = _normalize_xywh(bbox, width, height, coordinate_space=coordinate_space)
        if norm is None:
            return
        norm_xywh, px_xywh = norm
        t_key = round(max(0.0, t_num), 2)
        entry = {
            "label": str(label or "object"),
            "confidence": round(float(_safe_float(confidence, 0.0) or 0.0), 3),
            "track_id": str(track_id) if track_id not in (None, "") else None,
            "bbox": norm_xywh,
            "bbox_px": px_xywh,
            "source": source,
            "coordinate_space": "normalized_xywh",
        }
        bucket = boxes_by_t.setdefault(t_key, [])
        # Deduplicate exact/identical track+label+bbox on same rounded timestamp
        sig = (entry["label"], entry["track_id"], tuple(entry["bbox"]))
        if all((x.get("label"), x.get("track_id"), tuple(x.get("bbox") or ())) != sig for x in bucket):
            bucket.append(entry)

    # 1. Observations typed payloads (detection / tracking)
    for obs in answer.get("observations") or []:
        if not isinstance(obs, Mapping):
            continue
        obs_src = str(obs.get("source_id") or (obs.get("evidence") or {}).get("source", {}).get("id") or "")
        if video_id and obs_src and obs_src != video_id:
            continue
        typed = obs.get("typed_payload") if isinstance(obs.get("typed_payload"), Mapping) else {}
        fields = typed.get("fields") if isinstance(typed.get("fields"), Mapping) else {}
        for container in (typed, fields, obs):
            if not isinstance(container, Mapping):
                continue
            coord_space = str(container.get("coordinate_space") or "pixel")
            if container.get("method") and not method:
                method = str(container.get("method"))
            for det in container.get("detections") or []:
                if isinstance(det, Mapping):
                    _add_box(
                        det.get("t", det.get("t_s")),
                        label=det.get("label") or det.get("class_name"),
                        confidence=det.get("confidence", det.get("score")),
                        bbox=det.get("bbox"),
                        track_id=det.get("track_id"),
                        source=str(container.get("method") or "detect_window"),
                        coordinate_space=str(det.get("coordinate_space") or coord_space),
                    )
            for trk in container.get("tracks") or []:
                if not isinstance(trk, Mapping):
                    continue
                tid = trk.get("track_id")
                cname = trk.get("class_name") or trk.get("label")
                for b in trk.get("boxes") or []:
                    if isinstance(b, Mapping):
                        _add_box(
                            b.get("t", b.get("t_s")),
                            label=b.get("label") or cname,
                            confidence=b.get("confidence", b.get("score")),
                            bbox=b.get("bbox"),
                            track_id=tid,
                            source=str(container.get("method") or "track_window"),
                            coordinate_space=str(b.get("coordinate_space") or coord_space),
                        )

    # 2. WorkingSet entity_graph.tracklets (if present)
    if isinstance(working_set, Mapping):
        eg = working_set.get("entity_graph") if isinstance(working_set.get("entity_graph"), Mapping) else {}
        for trk in eg.get("tracklets") or []:
            if not isinstance(trk, Mapping):
                continue
            trk_src = str(trk.get("source_id") or "")
            if video_id and trk_src and trk_src != video_id:
                continue
            tid = trk.get("tracklet_id") or trk.get("track_id")
            cname = trk.get("class_name") or trk.get("label")
            for pt in trk.get("boxes") or trk.get("trajectory") or []:
                if isinstance(pt, Mapping):
                    _add_box(
                        pt.get("t", pt.get("t_s")),
                        label=pt.get("label") or cname,
                        confidence=pt.get("confidence", pt.get("score")),
                        bbox=pt.get("bbox"),
                        track_id=tid,
                        source="entity_graph.tracklet",
                        coordinate_space=str(pt.get("coordinate_space") or trk.get("coordinate_space") or "pixel"),
                    )

    # 3. Citations with pre-existing overlays
    for cit in answer.get("citations") or []:
        if not isinstance(cit, Mapping):
            continue
        loc = cit.get("locator") if isinstance(cit.get("locator"), Mapping) else {}
        cit_src = str(loc.get("source_id") or "")
        if video_id and cit_src and cit_src != video_id:
            continue
        t_c = _safe_float(cit.get("time_s"), _safe_float(loc.get("time")))
        for ov in cit.get("overlays") or []:
            if isinstance(ov, Mapping):
                _add_box(
                    ov.get("t_s", t_c),
                    label=ov.get("label"),
                    confidence=ov.get("confidence"),
                    bbox=ov.get("bbox"),
                    track_id=ov.get("track_id"),
                    source=str(ov.get("source") or "citation_overlay"),
                    coordinate_space=str(ov.get("coordinate_space") or "normalized_xywh"),
                )

    return boxes_by_t, method


def _collect_keyframe_and_hud_times(
    *,
    video_id: str,
    duration_s: float,
    answer: Mapping[str, Any],
    boxes_by_t: Mapping[float, list[dict[str, Any]]],
    max_keyframes: int,
    hud_max_frames: int,
) -> tuple[list[float], list[float], dict[float, list[str]], dict[float, list[str]], dict[float, str]]:
    """Gather keyframe timestamps & HUD sampling timestamps from turn citations, observations, and coverage."""
    raw_key_times: list[float] = []
    cit_times_map: dict[float, list[str]] = {}
    obs_times_map: dict[float, list[str]] = {}
    summary_by_t: dict[float, str] = {}

    for cit in answer.get("citations") or []:
        if not isinstance(cit, Mapping):
            continue
        loc = cit.get("locator") if isinstance(cit.get("locator"), Mapping) else {}
        src_id = str(loc.get("source_id") or "")
        if video_id and src_id and src_id != video_id:
            continue
        cid = str(cit.get("citation_id") or "")
        t_list: list[float] = []
        for sf in loc.get("source_frames") or []:
            if isinstance(sf, Mapping) and _safe_float(sf.get("t")) is not None:
                t_list.append(float(sf["t"]))
        t_direct = _safe_float(cit.get("time_s"), _safe_float(loc.get("time")))
        if t_direct is not None:
            t_list.append(t_direct)
        elif isinstance(loc.get("window"), Mapping):
            w0 = _safe_float(loc["window"].get("t_start"))
            w1 = _safe_float(loc["window"].get("t_end"))
            if w0 is not None and w1 is not None:
                t_list.append((w0 + w1) / 2.0)
            elif w0 is not None:
                t_list.append(w0)
        for raw_t in t_list[:2]:
            tc = _clamp_time(raw_t, duration_s)
            raw_key_times.append(tc)
            if cid:
                cit_times_map.setdefault(tc, []).append(cid)

    obs_windows: list[tuple[float, float]] = []
    for obs in answer.get("observations") or []:
        if not isinstance(obs, Mapping):
            continue
        ev = obs.get("evidence") if isinstance(obs.get("evidence"), Mapping) else {}
        src_id = str(obs.get("source_id") or (ev.get("source") or {}).get("id") or "")
        if video_id and src_id and src_id != video_id:
            continue
        oid = str(obs.get("observation_id") or ev.get("id") or "")
        win = obs.get("window") or ev.get("window") or {}
        if isinstance(win, Mapping):
            w0 = _safe_float(win.get("t_start"))
            w1 = _safe_float(win.get("t_end"))
            if w0 is not None and w1 is not None:
                obs_windows.append((max(0.0, w0), max(w0, w1)))
                mid = _clamp_time((w0 + w1) / 2.0, duration_s)
                raw_key_times.append(mid)
                if oid:
                    obs_times_map.setdefault(mid, []).append(oid)
                txt = str(obs.get("summary") or ev.get("summary") or "").strip()
                if txt and mid not in summary_by_t:
                    summary_by_t[mid] = txt[:160]
        for pt in (obs.get("timestamps") or ev.get("timestamps") or [])[:4]:
            pt_val = pt.get("t") if isinstance(pt, Mapping) else pt
            tp = _safe_float(pt_val)
            if tp is not None:
                tc = _clamp_time(tp, duration_s)
                raw_key_times.append(tc)
                if oid:
                    obs_times_map.setdefault(tc, []).append(oid)

    cov = answer.get("evidence_coverage") if isinstance(answer.get("evidence_coverage"), Mapping) else {}
    cov_ranges: list[Mapping[str, Any]] = [
        w for w in (cov.get("observed_windows") or []) if isinstance(w, Mapping)
    ]
    for container in (
        cov.get("coverage_map") if isinstance(cov.get("coverage_map"), Mapping) else {},
        answer.get("coverage_map") if isinstance(answer.get("coverage_map"), Mapping) else {},
    ):
        for w in container.get("scanned_ranges") or container.get("ranges") or []:
            if isinstance(w, Mapping) and str(w.get("mode") or "fine") not in {"gap", "unscanned"}:
                cov_ranges.append(w)
    for w in cov_ranges:
        w0 = _safe_float(w.get("t_start", w.get("start_s")))
        w1 = _safe_float(w.get("t_end", w.get("end_s")))
        if w0 is not None and w1 is not None:
            obs_windows.append((max(0.0, w0), max(w0, w1)))
            mid = _clamp_time((w0 + w1) / 2.0, duration_s)
            raw_key_times.append(mid)

    # Also include frames where detector already ran this turn
    for t_det in sorted(boxes_by_t.keys()):
        raw_key_times.append(_clamp_time(t_det, duration_s))

    # If still empty, only add evenly spaced frames if the turn actually watched frames
    watched = int(_safe_float(cov.get("watched_frames"), 0) or 0)
    if not raw_key_times and duration_s > 0.0 and watched > 0:
        span_n = min(4, max(2, max_keyframes // 2))
        for idx in range(span_n):
            frac = idx / float(max(1, span_n - 1))
            raw_key_times.append(_clamp_time(frac * max(0.1, duration_s - 0.1), duration_s))

    keyframe_times = _merge_sorted_times(raw_key_times, min_gap_s=0.45, limit=max(1, max_keyframes))

    # HUD timeline: span union of observed windows (or keyframe span) up to hud_max_frames
    hud_candidates = list(keyframe_times)
    if obs_windows:
        t_min = min(w[0] for w in obs_windows)
        t_max = max(w[1] for w in obs_windows)
        if duration_s > 0.0:
            t_max = min(t_max, duration_s)
        if t_max > t_min + 0.2:
            slots = max(2, hud_max_frames)
            for idx in range(slots):
                t_s = t_min + (t_max - t_min) * (idx / float(slots - 1))
                hud_candidates.append(_clamp_time(t_s, duration_s))
    elif len(keyframe_times) >= 2:
        t_min, t_max = keyframe_times[0], keyframe_times[-1]
        slots = min(hud_max_frames, max(4, len(keyframe_times) * 2))
        for idx in range(slots):
            t_s = t_min + (t_max - t_min) * (idx / float(max(1, slots - 1)))
            hud_candidates.append(_clamp_time(t_s, duration_s))

    hud_times = _merge_sorted_times(hud_candidates, min_gap_s=0.25, limit=max(1, hud_max_frames))
    return keyframe_times, hud_times, cit_times_map, obs_times_map, summary_by_t


def _read_video_meta(cap: Any, video: Mapping[str, Any] | None) -> tuple[float, float, float]:
    import cv2

    w = float(_safe_float((video or {}).get("width"), 0.0) or 0.0)
    h = float(_safe_float((video or {}).get("height"), 0.0) or 0.0)
    dur = float(_safe_float((video or {}).get("duration_s"), 0.0) or 0.0)
    if w <= 0.0:
        w = float(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0.0)
    if h <= 0.0:
        h = float(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0.0)
    if dur <= 0.0:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        n_frames = float(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0.0)
        if fps > 0.0 and n_frames > 0.0:
            dur = n_frames / fps
    return w, h, dur


def _write_jpeg_thumbnail(frame: Any, out_path: Path) -> bool:
    import cv2

    if out_path.is_file() and out_path.stat().st_size > 0:
        return True
    try:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        h, w = frame.shape[:2]
        img = frame
        if w > MAX_KEYFRAME_WIDTH:
            new_h = max(2, int(round(h * float(MAX_KEYFRAME_WIDTH) / float(w))))
            new_h -= new_h % 2
            img = cv2.resize(frame, (MAX_KEYFRAME_WIDTH, max(2, new_h)))
        ok = cv2.imwrite(str(out_path), img, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
        return bool(ok and out_path.is_file() and out_path.stat().st_size > 0)
    except Exception:  # noqa: BLE001
        return False


def _write_annotated_jpeg(
    frame: Any,
    out_path: Path,
    boxes: Sequence[Mapping[str, Any]],
) -> bool:
    import cv2

    if not boxes:
        return False
    try:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        h, w = frame.shape[:2]
        canvas = frame.copy()
        if w > MAX_KEYFRAME_WIDTH:
            new_h = max(2, int(round(h * float(MAX_KEYFRAME_WIDTH) / float(w))))
            new_h -= new_h % 2
            canvas = cv2.resize(canvas, (MAX_KEYFRAME_WIDTH, max(2, new_h)))
        ch, cw = canvas.shape[:2]
        for item in boxes:
            bbox = item.get("bbox")
            if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
                continue
            nx, ny, nw, nh = (float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3]))
            x1 = max(0, min(cw - 1, int(round(nx * cw))))
            y1 = max(0, min(ch - 1, int(round(ny * ch))))
            x2 = max(x1 + 1, min(cw, int(round((nx + nw) * cw))))
            y2 = max(y1 + 1, min(ch, int(round((ny + nh) * ch))))
            cv2.rectangle(canvas, (x1, y1), (x2, y2), (242, 169, 34), 2)
            label = str(item.get("label") or "object")
            conf = float(_safe_float(item.get("confidence"), 0.0) or 0.0)
            tid = item.get("track_id")
            text = f"#{tid} {label}" if tid else label
            if conf > 0.0:
                text += f" {conf:.2f}"
            (tw, th), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.48, 1)
            ty = max(y1 - 4, th + 6)
            cv2.rectangle(canvas, (x1, ty - th - 6), (min(cw, x1 + tw + 8), ty), (242, 169, 34), -1)
            cv2.putText(canvas, text, (x1 + 4, ty - 4), cv2.FONT_HERSHEY_SIMPLEX,
                        0.48, (18, 24, 34), 1, cv2.LINE_AA)
        ok = cv2.imwrite(str(out_path), canvas, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
        return bool(ok and out_path.is_file() and out_path.stat().st_size > 0)
    except Exception:  # noqa: BLE001
        return False


def _run_local_yolox_with_tracking(
    decoded_frames: list[tuple[float, Any]],
    detector: Any,
    width: float,
    height: float,
) -> dict[float, list[dict[str, Any]]]:
    """Run local zero-token YOLOX + MOT over chronologically sorted frames."""
    from .tools import detect as detect_tool
    from .tools import track as track_tool

    if not decoded_frames or detector is None:
        return {}
    ordered = sorted(decoded_frames, key=lambda item: item[0])
    times = [float(item[0]) for item in ordered]
    deltas = [right - left for left, right in zip(times, times[1:], strict=False) if right > left]
    sample_fps = 1.0 / (sum(deltas) / len(deltas)) if deltas else 2.0
    result_by_t: dict[float, list[dict[str, Any]]] = {}

    # MOT tracking is only physically meaningful over densely sampled intervals (max gap <= 3.5s).
    # Over sparse keyframes (e.g. 24s apart), per-frame YOLOX detection preserves exact timestamps.
    if len(ordered) >= 2 and deltas and max(deltas) <= 3.5:
        try:
            tracker = track_tool.create_tracker()
            tracked = detect_tool.detect_window(
                [frm for _t, frm in ordered],
                detector=lambda frame, at, index: detector.detect(frame, t_s=at, frame_index=index),
                span={"t_start": min(times), "t_end": max(times) + 1e-6},
                fps=sample_fps,
                tracker=tracker,
                finish=True,
                detector_method="yolox_s_coco_640",
            )
            if tracked.get("available"):
                def _snap_time(raw_t: float) -> float:
                    idx_est = int(round((raw_t - times[0]) * sample_fps))
                    if 0 <= idx_est < len(times):
                        return round(times[idx_est], 2)
                    return round(min(times, key=lambda candidate: abs(candidate - raw_t)), 2)

                for trk in tracked.get("tracks") or []:
                    tid = trk.get("track_id")
                    cname = str(trk.get("class_name") or trk.get("label") or "object")
                    for b in trk.get("boxes") or []:
                        if not isinstance(b, Mapping):
                            continue
                        bt = _safe_float(b.get("t", b.get("t_s")))
                        if bt is None:
                            continue
                        norm = _normalize_xywh(b.get("bbox"), width, height, coordinate_space="pixel")
                        if norm is None:
                            continue
                        norm_xywh, px_xywh = norm
                        result_by_t.setdefault(_snap_time(bt), []).append({
                            "label": str(b.get("label") or cname),
                            "confidence": round(float(_safe_float(b.get("confidence", b.get("score")), 0.0) or 0.0), 3),
                            "track_id": str(tid) if tid not in (None, "") else None,
                            "bbox": norm_xywh,
                            "bbox_px": px_xywh,
                            "source": "yolox_s_coco_640",
                            "coordinate_space": "normalized_xywh",
                        })
                for det in tracked.get("detections") or []:
                    if not isinstance(det, Mapping):
                        continue
                    dt = _safe_float(det.get("t", det.get("t_s")))
                    if dt is None:
                        continue
                    norm = _normalize_xywh(det.get("bbox"), width, height, coordinate_space="pixel")
                    if norm is None:
                        continue
                    norm_xywh, px_xywh = norm
                    t_key = _snap_time(dt)
                    existing = result_by_t.setdefault(t_key, [])
                    dup = any(
                        abs(float(ex["bbox"][0]) - norm_xywh[0]) < 0.02
                        and abs(float(ex["bbox"][1]) - norm_xywh[1]) < 0.02
                        and abs(float(ex["bbox"][2]) - norm_xywh[2]) < 0.03
                        for ex in existing
                    )
                    if not dup:
                        existing.append({
                            "label": str(det.get("label") or "object"),
                            "confidence": round(float(_safe_float(det.get("confidence"), 0.0) or 0.0), 3),
                            "track_id": None,
                            "bbox": norm_xywh,
                            "bbox_px": px_xywh,
                            "source": "yolox_s_coco_640",
                            "coordinate_space": "normalized_xywh",
                        })
                return result_by_t
        except Exception:  # noqa: BLE001 - fall back to frame-wise detection below
            pass

    for idx, (t_s, frm) in enumerate(ordered):
        t_key = round(float(t_s), 2)
        bucket: list[dict[str, Any]] = []
        for det in detector.detect(frm, t_s=t_key, frame_index=idx) or []:
            norm = _normalize_xywh(getattr(det, "bbox", None), width, height, coordinate_space="pixel")
            if norm is None:
                continue
            norm_xywh, px_xywh = norm
            bucket.append({
                "label": str(getattr(det, "label", "object") or "object"),
                "confidence": round(float(getattr(det, "confidence", 0.0) or 0.0), 3),
                "track_id": None,
                "bbox": norm_xywh,
                "bbox_px": px_xywh,
                "source": "yolox_s_coco_640",
                "coordinate_space": "normalized_xywh",
            })
        result_by_t[t_key] = bucket
    return result_by_t


def _read_hud_cache(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _write_hud_cache(path: Path, payload: Mapping[str, Any]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


def scan_video_hud_boxes(
    settings: Any,
    *,
    tenant_id: str,
    user_id: str,
    video: Mapping[str, Any] | None,
    times: Sequence[float] | None = None,
    t_start: float | None = None,
    t_end: float | None = None,
    max_frames: int = DEFAULT_HUD_MAX_FRAMES,
) -> dict[str, Any]:
    """Return real YOLOX-S BBOX tracks for a video at requested or evenly sampled timestamps."""
    video_id = str((video or {}).get("id") or "")
    if not video_id or not isinstance(video, Mapping):
        return {
            "schema_version": "panoptes.hud_tracks@1",
            "video_id": video_id,
            "detector_available": False,
            "method": None,
            "reason_code": "video_missing",
            "coordinate_space": "normalized_xywh",
            "frame_width": 0,
            "frame_height": 0,
            "frames": [],
        }

    src = _video_source_path(settings, video)
    if src is None:
        return {
            "schema_version": "panoptes.hud_tracks@1",
            "video_id": video_id,
            "detector_available": False,
            "method": None,
            "reason_code": "media_unreadable",
            "coordinate_space": "normalized_xywh",
            "frame_width": int(_safe_float(video.get("width"), 0) or 0),
            "frame_height": int(_safe_float(video.get("height"), 0) or 0),
            "frames": [],
        }

    import cv2

    detector, det_err = _get_detector()
    cap = cv2.VideoCapture(str(src))
    if not cap.isOpened():
        return {
            "schema_version": "panoptes.hud_tracks@1",
            "video_id": video_id,
            "detector_available": False,
            "method": None,
            "reason_code": "media_unreadable",
            "coordinate_space": "normalized_xywh",
            "frame_width": int(_safe_float(video.get("width"), 0) or 0),
            "frame_height": int(_safe_float(video.get("height"), 0) or 0),
            "frames": [],
        }

    try:
        width, height, duration = _read_video_meta(cap, video)
        cap_frames = max(2, min(48, int(max_frames or DEFAULT_HUD_MAX_FRAMES)))
        target_times: list[float] = []
        if times:
            target_times = _merge_sorted_times(
                [_clamp_time(float(t), duration) for t in times if _safe_float(t) is not None],
                min_gap_s=0.2,
                limit=cap_frames,
            )
        else:
            s0 = max(0.0, float(_safe_float(t_start, 0.0) or 0.0))
            s1 = float(_safe_float(t_end, duration) or duration)
            if duration > 0.0:
                s1 = min(duration, s1 if s1 > s0 else duration)
            if s1 <= s0:
                s1 = s0 + 0.1
            n = min(cap_frames, max(4, int(round((s1 - s0) * 1.5)) + 1)) if duration > 0.0 else 4
            target_times = _merge_sorted_times(
                [_clamp_time(s0 + (s1 - s0) * (i / float(max(1, n - 1))), duration) for i in range(n)],
                min_gap_s=0.2,
                limit=cap_frames,
            )

        cache_path = _hud_cache_path(settings, tenant_id=tenant_id, user_id=user_id, video_id=video_id)
        cached = _read_hud_cache(cache_path)
        cached_frames_map: dict[float, list[dict[str, Any]]] = {}
        if str(cached.get("detector_version") or "") == "yolox_s_coco_640.v2":
            for item in cached.get("frames") or []:
                if isinstance(item, Mapping) and _safe_float(item.get("t_s")) is not None:
                    cached_frames_map[round(float(item["t_s"]), 2)] = [
                        dict(b) for b in (item.get("boxes") or []) if isinstance(b, Mapping)
                    ]

        if detector is None:
            return {
                "schema_version": "panoptes.hud_tracks@1",
                "video_id": video_id,
                "detector_available": False,
                "method": None,
                "reason_code": det_err or "detector_unavailable",
                "coordinate_space": "normalized_xywh",
                "frame_width": int(round(width)),
                "frame_height": int(round(height)),
                "frames": [
                    {
                        "t_s": t_s,
                        "frame_url": _frame_url(video_id, t_s),
                        "boxes": cached_frames_map.get(t_s, []),
                    }
                    for t_s in target_times
                ] if cached_frames_map else [],
            }

        frames_dir = _video_frames_dir(settings, tenant_id=tenant_id, user_id=user_id, video_id=video_id)
        decoded_missing: list[tuple[float, Any]] = []
        for t_s in target_times:
            if t_s in cached_frames_map:
                continue
            cap.set(cv2.CAP_PROP_POS_MSEC, t_s * 1000.0)
            ok, frame = cap.read()
            if ok and frame is not None:
                if width <= 0.0 or height <= 0.0:
                    height, width = float(frame.shape[0]), float(frame.shape[1])
                decoded_missing.append((t_s, frame))
                _write_jpeg_thumbnail(frame, frames_dir / _frame_filename(t_s))

        if decoded_missing:
            detected = _run_local_yolox_with_tracking(decoded_missing, detector, width, height)
            for t_s, _frame in decoded_missing:
                cached_frames_map[t_s] = detected.get(t_s, [])
            persisted = {
                "schema_version": "panoptes.hud_tracks@1",
                "video_id": video_id,
                "method": "yolox_s_coco_640",
                "detector_version": "yolox_s_coco_640.v2",
                "coordinate_space": "normalized_xywh",
                "frame_width": int(round(width)),
                "frame_height": int(round(height)),
                "frames": [
                    {
                        "t_s": round(t_key, 2),
                        "frame_url": _frame_url(video_id, t_key),
                        "boxes": cached_frames_map[t_key],
                    }
                    for t_key in sorted(cached_frames_map.keys())
                ],
            }
            _write_hud_cache(cache_path, persisted)

        frames_out = [
            {
                "t_s": t_s,
                "frame_url": _frame_url(video_id, t_s),
                "boxes": cached_frames_map.get(t_s, []),
            }
            for t_s in target_times
        ]
        return {
            "schema_version": "panoptes.hud_tracks@1",
            "video_id": video_id,
            "detector_available": True,
            "method": "yolox_s_coco_640",
            "reason_code": "",
            "coordinate_space": "normalized_xywh",
            "frame_width": int(round(width)),
            "frame_height": int(round(height)),
            "frames": frames_out,
        }
    finally:
        cap.release()


def _nearest_key(t_val: float, candidates: Sequence[float], max_dist: float = 2.0) -> float | None:
    if not candidates:
        return None
    best = min(candidates, key=lambda k: abs(k - t_val))
    if abs(best - t_val) <= max_dist:
        return best
    return best


def enrich_turn_visuals(
    settings: Any,
    *,
    tenant_id: str,
    user_id: str,
    videos: Sequence[Mapping[str, Any]],
    answer: dict[str, Any],
    working_set: Mapping[str, Any] | None = None,
    question: str = "",
    max_keyframes: int = DEFAULT_MAX_KEYFRAMES,
    hud_max_frames: int = DEFAULT_HUD_MAX_FRAMES,
) -> dict[str, Any]:
    """Hydrate keyframe JPEGs and small-model BBOX overlays onto ``answer`` cleanly."""
    from .loop import deliverables as deliverables_mod

    if not isinstance(answer, dict) or not videos or settings is None:
        return {"enriched": False, "artifacts": []}

    video = dict(videos[0])
    video_id = str(video.get("id") or "")
    if not video_id:
        return {"enriched": False, "artifacts": []}

    src = _video_source_path(settings, video)
    frames_dir = _video_frames_dir(settings, tenant_id=tenant_id, user_id=user_id, video_id=video_id)
    est_w = float(_safe_float(video.get("width"), 0.0) or 0.0)
    est_h = float(_safe_float(video.get("height"), 0.0) or 0.0)
    est_dur = float(_safe_float(video.get("duration_s"), 0.0) or 0.0)

    boxes_by_t, existing_method = _extract_turn_boxes(
        video_id=video_id,
        answer=answer,
        working_set=working_set,
        width=est_w,
        height=est_h,
    )
    keyframe_times, hud_times, cit_times_map, obs_times_map, summary_by_t = _collect_keyframe_and_hud_times(
        video_id=video_id,
        duration_s=est_dur,
        answer=answer,
        boxes_by_t=boxes_by_t,
        max_keyframes=max_keyframes,
        hud_max_frames=hud_max_frames,
    )

    if src is None:
        # Still provide honest status and attach any pre-existing overlays without claiming accessible screenshots.
        answer.setdefault("hud_tracks", {
            "schema_version": "panoptes.hud_tracks@1",
            "video_id": video_id,
            "detector_available": False,
            "method": existing_method or None,
            "reason_code": "media_unreadable",
            "coordinate_space": "normalized_xywh",
            "frame_width": int(round(est_w)),
            "frame_height": int(round(est_h)),
            "frames": [],
        })
        return {"enriched": False, "artifacts": []}

    import cv2

    cap = cv2.VideoCapture(str(src))
    if not cap.isOpened():
        return {"enriched": False, "artifacts": []}

    artifacts: list[dict[str, Any]] = []
    detector_available = False
    detector_reason = ""
    used_method = existing_method or ""
    annotated_paths: list[str] = []

    try:
        width, height, duration = _read_video_meta(cap, video)
        # Re-normalize existing turn boxes now that true video width/height are confirmed.
        if (width != est_w or height != est_h) and (width > 0.0 and height > 0.0):
            boxes_by_t, existing_method = _extract_turn_boxes(
                video_id=video_id,
                answer=answer,
                working_set=working_set,
                width=width,
                height=height,
            )
            used_method = existing_method or used_method

        # Ensure target times respect actual video duration
        keyframe_times = _merge_sorted_times([_clamp_time(t, duration) for t in keyframe_times],
                                             min_gap_s=0.45, limit=max(1, max_keyframes))
        hud_times = _merge_sorted_times([_clamp_time(t, duration) for t in hud_times],
                                        min_gap_s=0.25, limit=max(1, hud_max_frames))

        all_target_times = sorted(set(keyframe_times) | set(hud_times))
        decoded_map: dict[float, Any] = {}
        keyframe_files: dict[float, Path] = {}
        detector, det_err = _get_detector()
        if detector is not None:
            detector_available = True
            if not used_method:
                used_method = "yolox_s_coco_640"
        else:
            detector_reason = det_err or "detector_unavailable"

        need_detector_frames: list[tuple[float, Any]] = []
        for t_s in all_target_times:
            cap.set(cv2.CAP_PROP_POS_MSEC, t_s * 1000.0)
            ok, frame = cap.read()
            if not ok or frame is None:
                continue
            if width <= 0.0 or height <= 0.0:
                height, width = float(frame.shape[0]), float(frame.shape[1])
            decoded_map[t_s] = frame
            if t_s in keyframe_times:
                out_jpg = frames_dir / _frame_filename(t_s)
                if _write_jpeg_thumbnail(frame, out_jpg):
                    keyframe_files[t_s] = out_jpg
            # Run YOLOX for any frame lacking turn detector boxes
            has_existing = any(abs(k - t_s) <= 0.25 for k in boxes_by_t)
            if detector is not None and not has_existing:
                need_detector_frames.append((t_s, frame))

        if detector is not None and need_detector_frames:
            yolox_boxes = _run_local_yolox_with_tracking(need_detector_frames, detector, width, height)
            for t_s, boxes in yolox_boxes.items():
                boxes_by_t[t_s] = boxes

        # Persist merged hud_boxes.json for fast reload on HUD workbench
        hud_frames_out: list[dict[str, Any]] = []
        cache_path = _hud_cache_path(settings, tenant_id=tenant_id, user_id=user_id, video_id=video_id)
        cached = _read_hud_cache(cache_path)
        cached_map: dict[float, list[dict[str, Any]]] = {}
        if str(cached.get("detector_version") or "") == "yolox_s_coco_640.v2":
            for item in cached.get("frames") or []:
                if isinstance(item, Mapping) and _safe_float(item.get("t_s")) is not None:
                    cached_map[round(float(item["t_s"]), 2)] = [
                        dict(b) for b in (item.get("boxes") or []) if isinstance(b, Mapping)
                    ]

        for t_s in sorted(hud_times):
            near = next((k for k in sorted(boxes_by_t.keys()) if abs(k - t_s) <= 0.25), None)
            frame_boxes = list(boxes_by_t[near]) if near is not None else []
            if frame_boxes or t_s not in cached_map:
                cached_map[t_s] = frame_boxes
            hud_frames_out.append({
                "t_s": t_s,
                "frame_url": _frame_url(video_id, t_s),
                "boxes": frame_boxes,
            })

        if detector_available or boxes_by_t:
            _write_hud_cache(cache_path, {
                "schema_version": "panoptes.hud_tracks@1",
                "video_id": video_id,
                "method": used_method or "yolox_s_coco_640",
                "detector_version": "yolox_s_coco_640.v2",
                "coordinate_space": "normalized_xywh",
                "frame_width": int(round(width)),
                "frame_height": int(round(height)),
                "frames": [
                    {
                        "t_s": round(tk, 2),
                        "frame_url": _frame_url(video_id, tk),
                        "boxes": cached_map[tk],
                    }
                    for tk in sorted(cached_map.keys())
                ],
            })

        # Build evidence_frames gallery and annotated still images
        evidence_frames: list[dict[str, Any]] = []
        for idx, t_s in enumerate(keyframe_times):
            near = next((k for k in sorted(boxes_by_t.keys()) if abs(k - t_s) <= 0.25), None)
            overlays = list(boxes_by_t[near]) if near is not None else []
            jpg_path = keyframe_files.get(t_s) or (frames_dir / _frame_filename(t_s))
            accessible = jpg_path.is_file() and jpg_path.stat().st_size > 0
            bbox_url = ""
            if overlays and t_s in decoded_map:
                bbox_path = frames_dir / _bbox_filename(t_s)
                if _write_annotated_jpeg(decoded_map[t_s], bbox_path, overlays):
                    bbox_url = f"/api/videos/{video_id}/frames/{_bbox_filename(t_s)}"
                    annotated_paths.append(str(bbox_path))
            # Gather citation & observation ids near this keyframe
            near_cids: list[str] = []
            for ct, cids in cit_times_map.items():
                if abs(ct - t_s) <= 0.8:
                    near_cids.extend(c for c in cids if c not in near_cids)
            near_oids: list[str] = []
            for ot, oids in obs_times_map.items():
                if abs(ot - t_s) <= 0.8:
                    near_oids.extend(o for o in oids if o not in near_oids)
            summary = summary_by_t.get(t_s) or next(
                (summary_by_t[st] for st in sorted(summary_by_t) if abs(st - t_s) <= 0.8),
                "",
            )
            evidence_frames.append({
                "frame_id": f"kf_{video_id}_{idx + 1}",
                "video_id": video_id,
                "t_s": t_s,
                "frame_url": _frame_url(video_id, t_s),
                "annotated_url": bbox_url or None,
                "accessible": bool(accessible),
                "citation_ids": near_cids,
                "observation_ids": near_oids,
                "summary": summary,
                "overlays": overlays,
                "overlay_count": len(overlays),
                "detector_method": used_method if (detector_available or overlays) else None,
            })

        # Enrich existing citations with accessible frame_url + nearest keyframe overlays
        citations = [dict(c) for c in (answer.get("citations") or []) if isinstance(c, Mapping)]
        for cit in citations:
            loc = dict(cit.get("locator") or {}) if isinstance(cit.get("locator"), Mapping) else {}
            src_id = str(loc.get("source_id") or "")
            if video_id and src_id and src_id != video_id:
                cit["locator"] = loc
                continue
            t_raw = _safe_float(cit.get("time_s"), _safe_float(loc.get("time")))
            if t_raw is None and isinstance(loc.get("window"), Mapping):
                w0 = _safe_float(loc["window"].get("t_start"))
                w1 = _safe_float(loc["window"].get("t_end"))
                if w0 is not None and w1 is not None:
                    t_raw = (w0 + w1) / 2.0
                elif w0 is not None:
                    t_raw = w0
            if t_raw is None and evidence_frames:
                t_raw = evidence_frames[0]["t_s"]
            if t_raw is not None:
                tc = _clamp_time(t_raw, duration)
                best_k = _nearest_key(tc, keyframe_times) if keyframe_times else tc
                t_use = best_k if best_k is not None else tc
                kf = next((item for item in evidence_frames if item["t_s"] == t_use), None)
                loc["source_id"] = loc.get("source_id") or video_id
                if loc.get("time") is None:
                    loc["time"] = tc
                frame_url = _frame_url(video_id, t_use)
                loc["frame_url"] = frame_url
                if kf and kf.get("annotated_url"):
                    loc["annotated_url"] = kf["annotated_url"]
                cit["frame_url"] = frame_url
                cit["time_s"] = tc
                if kf:
                    cit["accessible"] = bool(kf["accessible"])
                    cit["overlays"] = list(kf["overlays"])
                    cit["overlay_count"] = int(kf["overlay_count"])
                elif (frames_dir / _frame_filename(t_use)).is_file():
                    cit["accessible"] = True
            cit["locator"] = loc

        answer["citations"] = citations
        answer["evidence_frames"] = evidence_frames
        answer["hud_tracks"] = {
            "schema_version": "panoptes.hud_tracks@1",
            "video_id": video_id,
            "detector_available": bool(detector_available or bool(boxes_by_t)),
            "method": used_method or None,
            "reason_code": "" if (detector_available or boxes_by_t) else (detector_reason or "detector_unavailable"),
            "coordinate_space": "normalized_xywh",
            "frame_width": int(round(width)),
            "frame_height": int(round(height)),
            "frames": hud_frames_out,
        }

        if any(item.get("accessible") for item in evidence_frames):
            artifacts.append({"kind": "screenshots", "count": sum(1 for i in evidence_frames if i["accessible"])})
        if annotated_paths:
            artifacts.append({
                "kind": "bbox_overlay",
                "path": annotated_paths[0],
                "paths": annotated_paths,
                "method": used_method or "yolox_s_coco_640",
            })

        # Reconcile deliverables honestly: remove stale missing warnings/suggestions that are now fulfilled.
        if question or answer.get("deliverables"):
            stale_lines: set[str] = set()
            stale_alts: set[str] = set()
            if any(item.get("accessible") for item in evidence_frames):
                stale_lines.add(deliverables_mod._MISSING["screenshots"]["zh"])
                stale_alts.add(deliverables_mod._MISSING["screenshots"]["alt_zh"])
            if annotated_paths:
                stale_lines.add(deliverables_mod._MISSING["bbox_overlay"]["zh"])
                stale_alts.add(deliverables_mod._MISSING["bbox_overlay"]["alt_zh"])
            if stale_lines and isinstance(answer.get("limitations"), list):
                answer["limitations"] = [
                    line for line in answer["limitations"]
                    if line not in stale_lines
                ]
            if stale_alts and isinstance(answer.get("suggested_next"), list):
                answer["suggested_next"] = [
                    item for item in answer["suggested_next"]
                    if not (isinstance(item, Mapping) and str(item.get("zh") or "") in stale_alts)
                ]
            deliverables_mod.apply(answer, str(question or ""), artifacts=artifacts)

        return {
            "enriched": True,
            "artifacts": artifacts,
            "keyframes": len(evidence_frames),
            "annotated_keyframes": len(annotated_paths),
            "detector_available": bool(detector_available or bool(boxes_by_t)),
            "method": used_method or None,
        }
    finally:
        cap.release()


__all__ = [
    "DEFAULT_CONF_THRESHOLD",
    "DEFAULT_HUD_MAX_FRAMES",
    "DEFAULT_MAX_KEYFRAMES",
    "DEFAULT_MODEL_PATH",
    "enrich_turn_visuals",
    "scan_video_hud_boxes",
]
