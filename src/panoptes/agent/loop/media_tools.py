"""生产类媒体工具（T150 第二批）：裁切 / 快看 / 检测框标注 / AR HUD 片段。

这四件事都是**确定性产物**：给定视频与参数，输出可播放/可打开的文件，
不经过模型、不猜内容。失败一律返回 `ok=False` + 原因码 + 双语说明，
绝不返回一个空文件冒充产物。

| 工具 | 作用 | 成本 |
|---|---|---|
| `crop_window` | 按时间窗（可选画面区域）裁出一段可播放片段 | 本地转码，0 token |
| `skim_fast` | 快放片段 + 缩略图拼版，用于"快进/跳转" | 本地转码，0 token |
| `bbox_overlay` | 把已有检测框画到对应帧上，产出标注图/截图包 | 本地绘制，0 token |
| `render_hud` | 复用 P5 管线渲染器，把事件画成 AR HUD 片段 | 本地渲染，0 token |

边界（写在这里，也写进工具卡）：

- **不改判**：这些工具只把已有事实画出来/裁出来；`bbox_overlay` 不新增检测，
  检测框必须由调用方（`detect_window` 等）给出；
- **不越过时长**：`render_hud` 默认只渲染 ≤300s 的窗口，超长必须显式给 `t0/t1`；
- **不伪造产物**：ffmpeg 失败时删掉半截文件并如实报错。
"""

from __future__ import annotations

import json
import math
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

#: ffmpeg 单次调用的硬上限（渲染/转码卡住时不让对话一直等）。
DEFAULT_TIMEOUT_S = 300

#: `render_hud` 单次默认渲染窗口上限（再长就要求显式窗口）。
MAX_HUD_SPAN_S = 300.0

#: `crop_window` 单段输出上限，避免误裁整部电影。
MAX_CROP_SPAN_S = 3600.0

#: 059 T011：`reverse_clip` 导出单段倒放 MP4 的硬上限（防止 ffmpeg `reverse` 内存溢出）。
MAX_REVERSE_SPAN_S = 30.0

#: 拼版列数（4 列；行数按帧数算）。
SHEET_COLS = 4


def _msg(zh: str, en: str) -> dict[str, str]:
    return {"zh": zh, "en": en}


def _fail(reason: str, zh: str, en: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "reason": reason, "message": _msg(zh, en), **extra}


def _ffmpeg(args: list[str], *, timeout_s: int = DEFAULT_TIMEOUT_S) -> tuple[bool, str]:
    """跑一次 ffmpeg；失败返回 (False, stderr 摘要)。ffmpeg 缺失也算失败。"""
    if shutil.which("ffmpeg") is None:
        return False, "ffmpeg 不在 PATH 中"
    try:
        proc = subprocess.run(["ffmpeg", *args], capture_output=True, text=True,
                              timeout=max(5, int(timeout_s)))
    except subprocess.TimeoutExpired:
        return False, f"ffmpeg 超时（>{int(timeout_s)}s）"
    except OSError as exc:  # noqa: BLE001 - 环境问题也必须降级
        return False, f"{type(exc).__name__}: {exc}"
    if proc.returncode != 0:
        return False, (proc.stderr or "").strip()[:400]
    return True, ""


def probe_media(path: str | Path) -> dict[str, Any]:
    """读媒体尺寸/时长/帧率（cv2，不调 ffprobe）。失败返回 ok=False。"""
    import cv2

    src = Path(str(path))
    if not src.is_file():
        return _fail("media_missing", "视频文件不存在。", "The video file does not exist.")
    cap = cv2.VideoCapture(str(src))
    try:
        if not cap.isOpened():
            return _fail("media_unreadable", "视频无法解码。", "The video cannot be decoded.")
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    finally:
        cap.release()
    duration = (total / fps) if fps > 0 and total > 0 else 0.0
    if width <= 0 or height <= 0:
        return _fail("media_unreadable", "视频没有可用画面。", "The video has no usable frames.")
    return {"ok": True, "path": str(src), "width": width, "height": height,
            "fps": round(fps, 3), "duration_s": round(duration, 3)}


def _clamp_window(meta: Mapping[str, Any], t0: Any, t1: Any) -> tuple[float, float, str]:
    """把时间窗钳到 [0, duration]；返回 (t0, t1, 钳制说明)。"""
    duration = float(meta.get("duration_s") or 0.0)
    start = max(0.0, float(t0 or 0.0))
    end = float(t1) if t1 not in (None, "", 0, 0.0) else duration
    note = ""
    if duration > 0:
        if start > duration:
            start, note = 0.0, "起点超过视频时长，已改为从 0 开始"
        end = min(duration, end)
    if end <= start:
        end = min(duration, start + 2.0) if duration > 0 else start + 2.0
        note = (note + "；" if note else "") + "区间无效，按 2 秒兜底"
    return round(start, 3), round(end, 3), note


def _safe_name(text: str) -> str:
    keep = [c for c in str(text or "") if c.isalnum() or c in ("-", "_", ".")]
    return "".join(keep).strip("._") or "clip"


def crop_window(video: str | Path, t0: float = 0.0, t1: float = 0.0, *,
                region: Iterable[int] | None = None, out_dir: str | Path,
                name: str = "crop", timeout_s: int = DEFAULT_TIMEOUT_S) -> dict[str, Any]:
    """裁出一段片段：时间窗 + 可选画面区域 `(x, y, w, h)`。

    `region=None` 表示整幅画面（只做时间裁切）；区域会被钳到画面内并对齐偶数
    （H.264 要求）。输出 `mp4`（H.264，无音轨）。
    """
    meta = probe_media(video)
    if not meta.get("ok"):
        return meta
    start, end, note = _clamp_window(meta, t0, t1)
    span = end - start
    if span > MAX_CROP_SPAN_S:
        return _fail("window_too_long",
                     f"单次裁切上限 {int(MAX_CROP_SPAN_S)} 秒，请缩短时间窗。",
                     f"a single crop is capped at {int(MAX_CROP_SPAN_S)}s; narrow the window.")
    filters: list[str] = []
    out_w, out_h = meta["width"], meta["height"]
    if region is not None:
        try:
            x, y, w, h = (int(v) for v in region)
        except (TypeError, ValueError):
            return _fail("region_invalid", "region 必须是 4 个整数 (x, y, w, h)。",
                         "region must be four integers (x, y, w, h).")
        x = max(0, min(x, meta["width"] - 2))
        y = max(0, min(y, meta["height"] - 2))
        w = max(2, min(w, meta["width"] - x))
        h = max(2, min(h, meta["height"] - y))
        w -= w % 2
        h -= h % 2
        out_w, out_h = w, h
        filters.append(f"crop={w}:{h}:{x}:{y}")
    dest_dir = Path(str(out_dir))
    dest_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{_safe_name(name)}_{start:.1f}-{end:.1f}"
    out_path = dest_dir / f"{stem}.mp4"
    args = ["-y", "-v", "error", "-ss", f"{start:.3f}", "-i", str(video),
            "-t", f"{span:.3f}"]
    if filters:
        args += ["-vf", ",".join(filters)]
    args += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
             "-pix_fmt", "yuv420p", "-an", str(out_path)]
    ok, err = _ffmpeg(args, timeout_s=timeout_s)
    if not ok:
        out_path.unlink(missing_ok=True)
        return _fail("ffmpeg_failed", f"裁切失败：{err}", f"crop failed: {err}")
    if not out_path.is_file() or out_path.stat().st_size <= 0:
        out_path.unlink(missing_ok=True)
        return _fail("output_missing", "ffmpeg 没有产出文件。", "ffmpeg produced no output.")
    return {"ok": True, "path": str(out_path), "t0": start, "t1": end,
            "duration_s": round(span, 3), "width": out_w, "height": out_h,
            "size_bytes": out_path.stat().st_size,
            "region": list(region) if region is not None else None,
            "note": note}


def skim_fast(video: str | Path, t0: float = 0.0, t1: float = 0.0, *,
              out_dir: str | Path, speed: float = 4.0, frames: int = 12,
              timeout_s: int = DEFAULT_TIMEOUT_S) -> dict[str, Any]:
    """快看：快放片段（`setpts` 加速）+ 缩略图拼版。

    - 快放片段不带音轨（变频不变调需要 atempo，这里不做，避免误导）；
    - 拼版按 `frames` 张（2–24）均匀取样，4 列，单张 320px 宽；
    - 两件产物任何一件失败都如实返回 `ok=False`，不拿另一件冒充完成。
    """
    meta = probe_media(video)
    if not meta.get("ok"):
        return meta
    start, end, note = _clamp_window(meta, t0, t1)
    span = end - start
    try:
        rate = float(speed or 0.0)
    except (TypeError, ValueError):
        rate = 0.0
    if rate <= 0:
        rate = 4.0
    rate = min(16.0, max(1.0, rate))
    try:
        n_frames = int(frames or 0)
    except (TypeError, ValueError):
        n_frames = 12
    n_frames = min(24, max(2, n_frames))

    dest_dir = Path(str(out_dir))
    dest_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{_safe_name(Path(str(video)).stem)}_{start:.1f}-{end:.1f}"
    clip = dest_dir / f"skim_{stem}_x{rate:g}.mp4"
    sheet = dest_dir / f"sheet_{stem}.jpg"

    ok, err = _ffmpeg(["-y", "-v", "error", "-ss", f"{start:.3f}", "-i", str(video),
                       "-t", f"{span:.3f}", "-vf", f"setpts=PTS/{rate:g}",
                       "-c:v", "libx264", "-preset", "veryfast", "-crf", "28",
                       "-pix_fmt", "yuv420p", "-an", str(clip)], timeout_s=timeout_s)
    if not ok:
        clip.unlink(missing_ok=True)
        return _fail("ffmpeg_failed", f"快放片段生成失败：{err}", f"fast clip failed: {err}")

    # 拼版：按目标帧数反推采样帧率；末尾不足一格时 ffmpeg 会补黑（已验证）。
    sample_fps = max(0.05, n_frames / max(0.2, span))
    rows = max(1, math.ceil(n_frames / SHEET_COLS))
    vf = (f"fps={sample_fps:.4f},scale=320:-2:force_original_aspect_ratio=decrease,"
          f"tile={SHEET_COLS}x{rows}:padding=2")
    ok, err = _ffmpeg(["-y", "-v", "error", "-ss", f"{start:.3f}", "-i", str(video),
                       "-t", f"{span:.3f}", "-vf", vf, "-frames:v", "1",
                       str(sheet)], timeout_s=timeout_s)
    if not ok:
        sheet.unlink(missing_ok=True)
        clip.unlink(missing_ok=True)
        return _fail("ffmpeg_failed", f"缩略图拼版生成失败：{err}",
                     f"contact sheet failed: {err}")
    if not clip.is_file() or not sheet.is_file():
        clip.unlink(missing_ok=True)
        sheet.unlink(missing_ok=True)
        return _fail("output_missing", "ffmpeg 没有产出全部文件。",
                     "ffmpeg did not produce every output.")
    stamps = [round(start + span * (i + 0.5) / n_frames, 2) for i in range(n_frames)]
    return {"ok": True, "clip": str(clip), "sheet": str(sheet),
            "t0": start, "t1": end, "speed": rate, "frames": n_frames,
            "timestamps": stamps,
            "clip_size_bytes": clip.stat().st_size,
            "sheet_size_bytes": sheet.stat().st_size,
            "note": note}


def _norm_bbox(raw: Any) -> list[float] | None:
    try:
        values = [float(v) for v in (raw or [])]
    except (TypeError, ValueError):
        return None
    if len(values) != 4:
        return None
    if values[2] <= 0 or values[3] <= 0:
        return None
    return values


def bbox_overlay(video: str | Path, detections: Iterable[Mapping[str, Any]], *,
                 out_dir: str | Path, t0: float = 0.0, t1: float = 0.0,
                 max_frames: int = 8, src_width: int = 0, src_height: int = 0,
                 labels: bool = True) -> dict[str, Any]:
    """把**已有检测结果**画到对应帧上，产出标注图（jpg）+ manifest。

    输入 `detections`：`[{t, label, bbox:[x,y,w,h], confidence?}, ...]`，
    与 `detect_window` 的输出同形。坐标默认按原视频像素；若检测是在缩放帧上
    跑出来的，传 `src_width/src_height` 让本工具换算回原图。

    **不新增检测**：没有框就没有产物（`no_detections`），不会用模型补。
    """
    meta = probe_media(video)
    if not meta.get("ok"):
        return meta
    rows: list[dict[str, Any]] = []
    for item in detections or []:
        if not isinstance(item, Mapping):
            continue
        box = _norm_bbox(item.get("bbox"))
        if box is None:
            continue
        try:
            t_s = float(item.get("t") or 0.0)
        except (TypeError, ValueError):
            continue
        rows.append({"t": round(t_s, 2), "label": str(item.get("label") or ""),
                     "bbox": box, "confidence": float(item.get("confidence") or 0.0)})
    if t0 or t1:
        start, end, _ = _clamp_window(meta, t0, t1)
        rows = [r for r in rows if start - 0.05 <= r["t"] <= end + 0.05]
    else:
        start, end = 0.0, float(meta.get("duration_s") or 0.0)
    if not rows:
        return _fail("no_detections",
                     "这个窗口没有可用的检测框（先跑检测，再标注）。",
                     "No detections in this window (run detection first, then annotate).",
                     window=[start, end])

    import cv2

    cap = cv2.VideoCapture(str(video))
    if not cap.isOpened():
        return _fail("media_unreadable", "视频无法解码。", "The video cannot be decoded.")
    dest_dir = Path(str(out_dir))
    dest_dir.mkdir(parents=True, exist_ok=True)
    cap_w = float(src_width or meta["width"])
    cap_h = float(src_height or meta["height"])
    sx = float(meta["width"]) / cap_w if cap_w > 0 else 1.0
    sy = float(meta["height"]) / cap_h if cap_h > 0 else 1.0

    by_t: dict[float, list[dict[str, Any]]] = {}
    for row in rows:
        by_t.setdefault(row["t"], []).append(row)
    times = sorted(by_t)[:max(1, min(24, int(max_frames or 8)))]
    produced: list[dict[str, Any]] = []
    try:
        for index, t_s in enumerate(times):
            cap.set(cv2.CAP_PROP_POS_MSEC, t_s * 1000.0)
            ok, frame = cap.read()
            if not ok or frame is None:
                continue
            for det in by_t[t_s]:
                x, y, w, h = det["bbox"]
                x1 = int(round(x * sx))
                y1 = int(round(y * sy))
                x2 = int(round((x + w) * sx))
                y2 = int(round((y + h) * sy))
                cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 200, 255), 2)
                if labels and det["label"]:
                    text = det["label"]
                    if det["confidence"] > 0:
                        text += f" {det['confidence']:.2f}"
                    (tw, th), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
                    ty = max(y1 - 6, th + 4)
                    cv2.rectangle(frame, (x1, ty - th - 4), (x1 + tw + 6, ty), (0, 200, 255), -1)
                    cv2.putText(frame, text, (x1 + 3, ty - 3), cv2.FONT_HERSHEY_SIMPLEX,
                                0.5, (0, 0, 0), 1, cv2.LINE_AA)
            out_file = dest_dir / f"bbox_{index:02d}_{t_s:.2f}s.jpg"
            cv2.imwrite(str(out_file), frame, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
            if out_file.is_file():
                produced.append({"t": t_s, "path": str(out_file),
                                 "boxes": len(by_t[t_s])})
    finally:
        cap.release()
    if not produced:
        return _fail("decode_failed", "这些时间点都没有解出帧。",
                     "No frame could be decoded at these timestamps.")
    manifest = dest_dir / "manifest.json"
    manifest.write_text(json.dumps({"count": len(produced), "items": produced,
                                    "detections": len(rows),
                                    "source": str(Path(str(video)).name),
                                    "window": [start, end]},
                                   ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True, "count": len(produced), "items": produced,
            "manifest": str(manifest), "detections": len(rows),
            "window": [start, end]}


def render_hud(video: str | Path, events: Iterable[Mapping[str, Any]], *,
               out_dir: str | Path, name: str = "hud", t0: float = 0.0, t1: float = 0.0,
               width: int = 960, render_fps: int = 10,
               timeout_s: int = DEFAULT_TIMEOUT_S) -> dict[str, Any]:
    """复用 P5 `render_annotated_video` 把事件渲染成 AR HUD 片段。

    事件必须**已经定型**（`events.json` 里的条目）；没有事件就如实返回
    `no_events`，不会渲染一段"看起来有事"的空 HUD。窗口超过 300s 时拒绝，
    避免在对话里渲染整部电影。
    """
    items = [dict(e) for e in (events or []) if isinstance(e, Mapping)]
    if not items:
        return _fail("no_events",
                     "这次任务没有已定型事件，AR HUD 需要事件才能标注。",
                     "No confirmed events; AR HUD needs events to annotate.")
    meta = probe_media(video)
    if not meta.get("ok"):
        return meta
    start, end, note = _clamp_window(meta, t0, t1)
    span = end - start
    if span > MAX_HUD_SPAN_S:
        return _fail("window_too_long",
                     f"AR HUD 单次渲染上限 {int(MAX_HUD_SPAN_S)} 秒，请给 t0/t1 缩小窗口。",
                     f"a single AR HUD render is capped at {int(MAX_HUD_SPAN_S)}s; pass t0/t1.")

    from ...media.probe import probe as probe_profile
    from ...models.event import Event
    from ...pipeline import p5_annotate

    dest_dir = Path(str(out_dir))
    dest_dir.mkdir(parents=True, exist_ok=True)
    out_path = dest_dir / f"{_safe_name(name)}.mp4"
    tmp_dir: Path | None = None
    try:
        events_models = [Event.model_validate(e) for e in items]
        window_video = str(video)
        original_duration = float(meta.get("duration_s") or 0.0)
        if start > 0.05 or (end < original_duration - 0.05):
            # 只渲染窗口：先裁片段，再把事件时间平移到片内（HUD 内是片内时间，
            # 回答里必须同时给绝对窗口，避免"片内 3s"被读成全片 3s）。
            tmp_dir = Path(tempfile.mkdtemp(prefix="panoptes_hud_"))
            cropped = crop_window(video, start, end, out_dir=tmp_dir,
                                  name="window", timeout_s=timeout_s)
            if not cropped.get("ok"):
                return {**cropped, "hud_stage": "crop"}
            window_video = cropped["path"]
            for ev in events_models:
                ev.t_start = max(0.0, float(ev.t_start) - start)
                ev.t_end = max(0.01, float(ev.t_end) - start)
                if ev.t_contact_est is not None:
                    shifted = float(ev.t_contact_est) - start
                    ev.t_contact_est = shifted if shifted >= 0 else 0.0
        profile = probe_profile(window_video, count_frames=False)
        ok, notes = p5_annotate.render_annotated_video(
            window_video, out_path, events_models, profile=profile,
            render_fps=max(2, min(30, int(render_fps or 10))),
            width=max(320, min(1920, int(width or 960))),
        )
    except Exception as exc:  # noqa: BLE001 - 渲染失败必须降级为原因，不抛给对话
        out_path.unlink(missing_ok=True)
        return _fail("render_failed", f"AR HUD 渲染失败：{type(exc).__name__}: {exc}",
                     f"AR HUD render failed: {type(exc).__name__}: {exc}")
    finally:
        if tmp_dir is not None:
            shutil.rmtree(tmp_dir, ignore_errors=True)
    if not ok:
        out_path.unlink(missing_ok=True)
        return _fail("render_failed", "；".join(notes)[:500], "；".join(notes)[:500])
    if not out_path.is_file() or out_path.stat().st_size <= 0:
        out_path.unlink(missing_ok=True)
        return _fail("output_missing", "渲染没有产出文件。", "Rendering produced no file.")
    return {"ok": True, "path": str(out_path), "window": [start, end],
            "span_s": round(span, 3), "events": len(items),
            "render_fps": int(render_fps or 10), "width": int(width or 960),
            "size_bytes": out_path.stat().st_size, "notes": notes, "note": note,
            "time_base": "window_relative" if (start > 0.05 or end < original_duration - 0.05)
                         else "source_absolute"}


def render_session_hud(
    video: str | Path,
    *,
    out_dir: str | Path,
    name: str = "session_hud",
    t0: float = 0.0,
    t1: float = 0.0,
    hud_frames: Sequence[Mapping[str, Any]] | None = None,
    spans: Sequence[Mapping[str, Any]] | None = None,
    width: int = 960,
    render_fps: int = 8,
    timeout_s: int = DEFAULT_TIMEOUT_S,
) -> dict[str, Any]:
    """Render an on-demand AR HUD MP4 clip from real session BBOX tracks & observed windows."""
    meta = probe_media(video)
    if not meta.get("ok"):
        return meta
    frame_rows = [
        dict(row) for row in (hud_frames or [])
        if isinstance(row, Mapping) and row.get("t_s") is not None
    ]
    span_rows = [
        dict(row) for row in (spans or [])
        if isinstance(row, Mapping) and row.get("t_start") is not None
    ]
    if not frame_rows and not span_rows:
        return _fail(
            "no_hud_data",
            "本次会话没有可用的检测框或已观察片段，无法渲染 AR HUD 视频。",
            "No detector boxes or observed intervals are available to render an AR HUD video.",
        )

    start, end, note = _clamp_window(meta, t0, t1)
    span = end - start
    if span > MAX_HUD_SPAN_S:
        return _fail(
            "window_too_long",
            f"AR HUD 单次渲染上限 {int(MAX_HUD_SPAN_S)} 秒，请缩小时间范围。",
            f"AR HUD render is capped at {int(MAX_HUD_SPAN_S)}s; narrow the window.",
        )

    import cv2
    import numpy as np
    from PIL import Image
    from ...media.frames import stamp_timestamp

    dest_dir = Path(str(out_dir))
    dest_dir.mkdir(parents=True, exist_ok=True)
    out_path = dest_dir / f"{_safe_name(name)}.mp4"
    tmp_dir = Path(tempfile.mkdtemp(prefix="panoptes_session_hud_"))
    frames_dir = tmp_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)

    sorted_hud = sorted(frame_rows, key=lambda r: float(r.get("t_s") or 0.0))
    fps_src = float(meta.get("fps") or 25.0)
    target_fps = max(2, min(15, int(render_fps or 8)))
    src_w = max(1, int(meta.get("width") or 640))
    src_h = max(1, int(meta.get("height") or 360))
    out_w = max(320, min(1920, int(width or 960)))
    out_w -= out_w % 2
    out_h = max(2, int(round(src_h * float(out_w) / float(src_w))))
    out_h -= out_h % 2

    cap = cv2.VideoCapture(str(video))
    if not cap.isOpened():
        shutil.rmtree(tmp_dir, ignore_errors=True)
        return _fail("media_unreadable", "视频无法解码。", "The video cannot be decoded.")

    written = 0
    step_s = 1.0 / float(target_fps)
    try:
        t_cur = start
        while t_cur <= end + 1e-4:
            cap.set(cv2.CAP_PROP_POS_MSEC, t_cur * 1000.0)
            ok, frame = cap.read()
            if ok and frame is not None:
                canvas = cv2.resize(frame, (out_w, out_h))
                overlay = canvas.copy()
                matched_boxes: list[Mapping[str, Any]] = []
                if sorted_hud:
                    best = min(sorted_hud, key=lambda r: abs(float(r.get("t_s") or 0.0) - t_cur))
                    if abs(float(best.get("t_s") or 0.0) - t_cur) <= 0.75:
                        matched_boxes = [
                            b for b in (best.get("boxes") or [])
                            if isinstance(b, Mapping) and isinstance(b.get("bbox"), (list, tuple))
                        ]
                for box_item in matched_boxes:
                    bbox = box_item["bbox"]
                    if len(bbox) != 4:
                        continue
                    nx, ny, nw, nh = (float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3]))
                    if str(box_item.get("coordinate_space") or "normalized_xywh") not in {"normalized", "normalized_xywh", "ratio"} and src_w > 0 and src_h > 0:
                        nx, ny, nw, nh = nx / src_w, ny / src_h, nw / src_w, nh / src_h
                    x1 = max(0, min(out_w - 1, int(round(nx * out_w))))
                    y1 = max(0, min(out_h - 1, int(round(ny * out_h))))
                    x2 = max(x1 + 1, min(out_w, int(round((nx + nw) * out_w))))
                    y2 = max(y1 + 1, min(out_h, int(round((ny + nh) * out_h))))
                    cv2.rectangle(overlay, (x1, y1), (x2, y2), (242, 169, 34), -1)
                    cv2.rectangle(canvas, (x1, y1), (x2, y2), (242, 169, 34), 2)
                    label = str(box_item.get("label") or "object")
                    tid = box_item.get("track_id")
                    conf = float(box_item.get("confidence") or 0.0)
                    tag = f"#{tid} {label}" if tid else label
                    if conf > 0:
                        tag += f" {conf:.2f}"
                    (tw, th), _ = cv2.getTextSize(tag, cv2.FONT_HERSHEY_SIMPLEX, 0.48, 1)
                    ty = max(y1 - 4, th + 6)
                    cv2.rectangle(canvas, (x1, ty - th - 6), (min(out_w, x1 + tw + 8), ty), (242, 169, 34), -1)
                    cv2.putText(canvas, tag, (x1 + 4, ty - 4), cv2.FONT_HERSHEY_SIMPLEX,
                                0.48, (18, 24, 34), 1, cv2.LINE_AA)
                cv2.addWeighted(overlay, 0.16, canvas, 0.84, 0, canvas)

                active_span = next(
                    (sp for sp in span_rows if float(sp.get("t_start") or 0.0) <= t_cur <= float(sp.get("t_end") or 0.0)),
                    None,
                )
                hud_pill = f"AR HUD · {t_cur:.1f}s · {len(matched_boxes)} boxes"
                if active_span is not None:
                    hud_pill += f" · OBS {float(active_span.get('t_start') or 0.0):.1f}-{float(active_span.get('t_end') or 0.0):.1f}s"
                cv2.rectangle(canvas, (10, out_h - 32), (min(out_w - 10, 14 + len(hud_pill) * 9), out_h - 8), (20, 26, 36), -1)
                cv2.putText(canvas, hud_pill, (16, out_h - 14), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (240, 246, 255), 1, cv2.LINE_AA)

                pil = Image.fromarray(canvas[:, :, ::-1])
                stamp_timestamp(pil, t_cur, 1.0)
                stamped = np.ascontiguousarray(np.array(pil)[:, :, ::-1])
                cv2.imwrite(str(frames_dir / f"f_{written:06d}.jpg"), stamped, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
                written += 1
            t_cur += step_s
    finally:
        cap.release()

    try:
        if written == 0:
            return _fail("decode_failed", "目标窗口未能解出视频帧。", "Failed to decode frames in the requested window.")
        cmd = [
            "ffmpeg", "-y", "-v", "error",
            "-framerate", str(target_fps),
            "-i", str(frames_dir / "f_%06d.jpg"),
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "26",
            "-movflags", "+faststart",
            str(out_path),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=max(30, int(timeout_s or DEFAULT_TIMEOUT_S)))
        if proc.returncode != 0 or not out_path.is_file() or out_path.stat().st_size <= 0:
            out_path.unlink(missing_ok=True)
            err = (proc.stderr or "ffmpeg_failed").strip()[:240]
            return _fail("render_failed", f"AR HUD 视频编码失败：{err}", f"AR HUD video encode failed: {err}")
        return {
            "ok": True,
            "path": str(out_path),
            "window": [round(start, 2), round(end, 2)],
            "span_s": round(span, 2),
            "frames": written,
            "render_fps": target_fps,
            "width": out_w,
            "height": out_h,
            "size_bytes": out_path.stat().st_size,
            "source_fps": fps_src,
            "note": note,
        }
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def reverse_clip(
    video: str | Path,
    t0: float = 0.0,
    t1: float = 0.0,
    *,
    out_dir: str | Path,
    name: str = "reverse",
    max_span_s: float = MAX_REVERSE_SPAN_S,
    timeout_s: int = DEFAULT_TIMEOUT_S,
) -> dict[str, Any]:
    """059 T011：导出供用户回看的可播放倒放证据 MP4（仅限媒体导出用途，严禁超出 30s）。"""
    meta = probe_media(video)
    if not meta.get("ok"):
        return meta
    start, end, note = _clamp_window(meta, t0, t1)
    span = end - start
    limit = min(MAX_REVERSE_SPAN_S, max(1.0, float(max_span_s or MAX_REVERSE_SPAN_S)))
    if span > limit:
        return _fail(
            "reverse_span_exceeded",
            f"倒放窗口超出单次最大时长限制（{int(limit)}s），请缩小时间区间后重试。",
            f"Reverse clip span exceeds the {int(limit)}s maximum cap; narrow the window and retry.",
            span_s=round(span, 3),
            max_span_s=limit,
        )
    dest_dir = Path(str(out_dir))
    dest_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{_safe_name(name)}_{start:.1f}-{end:.1f}"
    out_path = dest_dir / f"rev_{stem}.mp4"
    args = [
        "-y", "-v", "error",
        "-ss", f"{start:.3f}", "-t", f"{span:.3f}", "-i", str(video),
        "-vf", "reverse",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-pix_fmt", "yuv420p", "-an",
        str(out_path),
    ]
    ok, err = _ffmpeg(args, timeout_s=timeout_s)
    if not ok:
        out_path.unlink(missing_ok=True)
        return _fail("ffmpeg_failed", f"倒放导出失败：{err}", f"reverse export failed: {err}")
    if not out_path.is_file() or out_path.stat().st_size <= 0:
        out_path.unlink(missing_ok=True)
        return _fail("output_missing", "ffmpeg 没有产出倒放文件。", "ffmpeg produced no reverse clip output.")
    return {
        "ok": True,
        "path": str(out_path),
        "t0": start,
        "t1": end,
        "duration_s": round(span, 3),
        "width": meta["width"],
        "height": meta["height"],
        "size_bytes": out_path.stat().st_size,
        "order": "reverse",
        "note": note,
    }


__all__ = [
    "DEFAULT_TIMEOUT_S",
    "MAX_CROP_SPAN_S",
    "MAX_HUD_SPAN_S",
    "MAX_REVERSE_SPAN_S",
    "SHEET_COLS",
    "bbox_overlay",
    "crop_window",
    "probe_media",
    "render_hud",
    "render_session_hud",
    "reverse_clip",
    "skim_fast",
]
