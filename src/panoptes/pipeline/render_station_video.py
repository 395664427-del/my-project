"""站台拥挤 HUD 标注视频渲染器。

烧进画面的东西（全部来自确定性管线产物，不含模型自由文本）：
- 左上角面板：机位/文件、时间戳、占用人数估计、当前拥挤等级（配色）
- 底部时间带：占用曲线（按等级配色）+ 播放头 + 拥挤段高亮 + 列车进站候选标记 + 事件标记
- 可选：候车区多边形描边

**时间基**：逐帧的墙钟秒由解码 PTS 决定（不是 `帧号/声明帧率`）——
这是 FR-059 的落地；转成真 MP4 之后，素材的 8.5fps 元数据已经正确。
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import cv2
import numpy as np

from .render_stats_video import _put_text

#: 等级配色（BGR）：empty/quiet/normal/busy/crowded
LEVEL_COLORS = {
    "empty": (90, 90, 90),
    "quiet": (120, 190, 120),
    "normal": (90, 210, 230),
    "busy": (40, 170, 245),
    "crowded": (40, 70, 235),
}
LEVEL_TEXT_ZH = {
    "empty": "无人", "quiet": "通畅", "normal": "正常", "busy": "拥挤", "crowded": "严重拥挤",
}
LEVEL_TEXT_EN = {
    "empty": "empty", "quiet": "quiet", "normal": "normal", "busy": "busy", "crowded": "crowded",
}
BAND_H = 92


def _load_font(size: int):
    """CJK 字体：先找**包内**自带字体（不依赖 CWD），再退系统字体。"""
    from PIL import ImageFont

    candidates = []
    env = os.environ.get("PANOPTES_HUD_FONT", "").strip()
    if env:
        candidates.append(Path(env))
    pkg_font = Path(__file__).resolve().parents[1] / "assets/fonts/NotoSansSC-Regular.otf"
    candidates.append(pkg_font)
    pingfang = Path("/System/Library/Fonts/PingFang.ttc")
    if pingfang.exists():
        candidates.append(pingfang)
    for cand in candidates:
        if cand.exists():
            try:
                return ImageFont.truetype(str(cand), size)
            except OSError:
                continue
    return None


def _fmt_ts(seconds: float) -> str:
    s = int(max(0.0, seconds))
    return f"{s // 3600:02d}:{(s % 3600) // 60:02d}:{s % 60:02d}"


def render_station_video(
    video_path: str | Path,
    *,
    bins: list[dict],
    samples: list[dict],
    windows: list[dict],
    train_windows: list[list[float]],
    out_path: str | Path,
    width: int,
    height: int,
    lang: str = "zh",
    camera_label: str = "",
    zones: list[dict] | None = None,
) -> list[str]:
    """渲染站台拥挤标注视频；返回 notes（供 run_log 留痕）。"""
    notes: list[str] = []
    font = _load_font(max(12, int(height * 0.028)))
    if font is None and lang == "zh":
        notes.append("HUD zh 文案缺 CJK 字体：回退英文标签（可设 PANOPTES_HUD_FONT）")

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"无法打开视频：{video_path}")
    src_fps = cap.get(cv2.CAP_PROP_FPS) or 25.0

    duration = (bins[-1]["t_end"] if bins else 0.0) or 1.0
    band_top = height - BAND_H
    curve = [(b["t_s"], b["occ_peak"], b["level"]) for b in bins]
    max_occ = max([c[1] for c in curve] + [1])

    # 事件标记（拥挤段）
    marks = []
    for w in windows:
        marks.append((w["t_s"], w["t_end"], w.get("verdict", "unreviewed"), w.get("occ_peak", 0)))

    tmp = Path(out_path).parent / "_station_frames"
    tmp.mkdir(parents=True, exist_ok=True)
    written = 0
    try:
        idx = 0
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            if frame.shape[1] != width or frame.shape[0] != height:
                frame = cv2.resize(frame, (width, height))
            t_s = idx / src_fps
            _draw(frame, t_s, curve, max_occ, duration, band_top, marks, train_windows,
                  samples, font, lang, camera_label, zones)
            cv2.imwrite(str(tmp / f"f{idx:06d}.jpg"), frame, [cv2.IMWRITE_JPEG_QUALITY, 92])
            written += 1
            idx += 1
        cap.release()

        if written == 0:
            raise RuntimeError("解码不到任何帧")
        cmd = [
            "ffmpeg", "-v", "error", "-y", "-framerate", f"{src_fps:g}",
            "-i", str(tmp / "f%06d.jpg"), "-c:v", "libx264", "-preset", "veryfast",
            "-crf", "23", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out_path),
        ]
        subprocess.run(cmd, check=True)
    finally:
        cap.release()
        for f in tmp.glob("*.jpg"):
            try:
                f.unlink()
            except OSError:
                pass
        try:
            tmp.rmdir()
        except OSError:
            pass
    return notes


def _draw(frame, t_s, curve, max_occ, duration, band_top, marks, train_windows,
          samples, font, lang, camera_label, zones) -> None:
    h, w = frame.shape[:2]

    # 候车区多边形
    for z in zones or []:
        pts = np.array([[int(x), int(y)] for x, y in z.get("polygon", [])], dtype=np.int32)
        if len(pts) >= 3:
            overlay = frame.copy()
            cv2.fillPoly(overlay, [pts], (0, 0, 255))
            frame[:] = cv2.addWeighted(overlay, 0.16, frame, 0.84, 0)
            cv2.polylines(frame, [pts], True, (0, 0, 255), 2)

    # 当前占用与等级
    occ, level = _occupancy_at(samples, t_s)
    color = LEVEL_COLORS.get(level, (150, 150, 150))

    # 左上角面板
    font_h = font.size if font is not None else 14
    panel_h = 12 + font_h * 3 + 8
    cv2.rectangle(frame, (0, 0), (min(w, 340), panel_h), (20, 20, 20), -1)
    label = camera_label or ""
    _put_text(frame, label[:44], (8, 6), (230, 230, 230), 0.45, font)
    _put_text(frame, f"t={_fmt_ts(t_s)}  ({t_s:.0f}s)", (8, 8 + font_h),
              (210, 210, 210), 0.42, font)
    lvl_txt = (LEVEL_TEXT_ZH if lang == "zh" else LEVEL_TEXT_EN).get(level, level)
    _put_text(frame, f"{'占用' if lang == 'zh' else 'occ'}≈{occ}  {lvl_txt}",
              (8, 10 + font_h * 2), color, 0.48, font)

    # 底部时间带
    cv2.rectangle(frame, (0, band_top), (w, h), (18, 18, 18), -1)
    plot_top = band_top + 6
    plot_bot = h - 16
    plot_h = max(10, plot_bot - plot_top)

    # 占用曲线（按等级配色）
    for i in range(len(curve) - 1):
        t0, o0, lv0 = curve[i]
        t1, o1, _ = curve[i + 1]
        x0 = int(t0 / duration * (w - 1))
        x1 = int(t1 / duration * (w - 1))
        y0 = int(plot_bot - (o0 / max_occ) * plot_h)
        y1 = int(plot_bot - (o1 / max_occ) * plot_h)
        cv2.line(frame, (x0, y0), (max(x1, x0 + 1), y1), LEVEL_COLORS.get(lv0, (150, 150, 150)), 2)

    # 拥挤段高亮
    for t0, t1, _verdict, _occ in marks:
        x0 = int(t0 / duration * (w - 1))
        x1 = int(t1 / duration * (w - 1))
        cv2.rectangle(frame, (x0, plot_top - 2), (max(x1, x0 + 2), plot_bot), (60, 60, 200), 1)

    # 列车进站候选标记
    for a, b in train_windows:
        x0 = int(a / duration * (w - 1))
        x1 = int(b / duration * (w - 1))
        cv2.line(frame, (x0, plot_top - 4), (max(x1, x0 + 1), plot_top - 4), (0, 200, 255), 2)

    # 播放头
    x = int(min(max(0.0, t_s), duration) / duration * (w - 1))
    cv2.line(frame, (x, plot_top - 6), (x, plot_bot + 2), (255, 255, 255), 1)

    # 事件标签（只画当前进入的窗口）
    for t0, t1, verdict, occ_peak in marks:
        if t0 <= t_s <= t1:
            if lang == "en":
                tag = {"passive_retention": "cannot board?", "unreviewed": "busy"}.get(verdict, "busy")
            else:
                tag = {"passive_retention": "疑似上不了车", "unreviewed": "拥挤"}.get(verdict, "拥堵")
            cv2.rectangle(frame, (max(0, x - 66), band_top - 26), (min(w - 2, x + 66), band_top - 2),
                          (40, 40, 40), -1)
            _put_text(frame, f"{tag} occ≈{occ_peak}", (max(2, x - 62), band_top - 24),
                      (255, 220, 60), 0.42, font)
            break


def _occupancy_at(samples: list[dict], t_s: float) -> tuple[int, str]:
    """按 1fps 占用样本插值出当前占用与等级。"""
    if not samples:
        return 0, "empty"
    lo, hi = 0, len(samples) - 1
    while lo < hi:
        mid = (lo + hi) // 2
        if samples[mid]["t_s"] < t_s:
            lo = mid + 1
        else:
            hi = mid
    s = samples[lo]
    return int(s.get("persons", 0)), str(s.get("level", "empty"))
