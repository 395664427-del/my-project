"""统计 AR HUD 标注视频渲染（spec 013 US2，原型 v3 固化）。

画面：被跟踪车辆画框（绿=行驶，红=≥3s 停车段内，加粗 + 实时计时），行人独立配色
（不计入车辆统计），左下角统计面板（累计车辆/分车型、当前在框、当前停车、停车累计、
行人计数、进度条）。面板文案经 `i18n/strings.py` 按任务语言渲染（zh 需 CJK 字体，
见 `_load_font` 的回退链）；框位置对采样点做线性插值，遮挡缺口 >1.5s 不画框
（不画预测框冒充检出——诚实边界）。

HUD 数字是台账在同一时刻的确定性推导值（与 `perception.stats.summary_of` 同口径）。
"""

from __future__ import annotations

import os
from pathlib import Path

import cv2
import numpy as np

from ..i18n import strings as i18n
from ..scenario.schema import StatisticsSpec

GREEN = (0, 200, 0)
RED = (0, 0, 255)
ORANGE = (0, 140, 255)
WHITE = (255, 255, 255)
GREY = (170, 170, 170)
GAP_SKIP_S = 1.5
OUT_WIDTH = 1280

_FONT_CANDIDATES = (
    Path("src/panoptes/assets/fonts/NotoSansSC-Regular.otf"),
    Path("src/panoptes/assets/fonts/NotoSansSC-Regular.ttf"),
)


def _load_font(scale: float):
    """HUD 中文字体：环境变量 → 仓库内置 → macOS 系统字体 → None（ASCII 回退）。

    返回 (PIL ImageFont | None)；None 时调用方回退英文标签（cv2.putText 不支持 CJK）。
    """
    try:
        from PIL import ImageFont
    except ImportError:
        return None
    candidates: list[Path] = []
    env = os.environ.get("PANOPTES_HUD_FONT", "").strip()
    if env:
        candidates.append(Path(env))
    candidates.extend(_FONT_CANDIDATES)
    pingfang = Path("/System/Library/Fonts/PingFang.ttc")
    if pingfang.exists():
        candidates.append(pingfang)
    for cand in candidates:
        if cand.exists():
            try:
                return ImageFont.truetype(str(cand), int(22 * scale))
            except OSError:
                continue
    return None


def _put_text(img, text, org, color, scale=0.55, font=None):
    """有 CJK 字体走 PIL（支持中文），否则 cv2.putText（ASCII 回退）。"""
    if font is not None:
        from PIL import ImageDraw, Image

        pil = Image.fromarray(img[:, :, ::-1])
        draw = ImageDraw.Draw(pil)
        draw.text(org, text, font=font, fill=(color[2], color[1], color[0]))
        img[:, :] = np.array(pil)[:, :, ::-1]
        return
    cv2.putText(img, text, org, cv2.FONT_HERSHEY_SIMPLEX, scale, color, 1, cv2.LINE_AA)


def _fmt_mmss(t: float) -> str:
    m, s = divmod(max(0, int(t)), 60)
    return f"{m:02d}:{s:02d}"


def _interpolate(points, t: float, ptr: dict, out_w: int, scale: float):
    """返回 (found, bbox_in_out_size)。points 为 (t, bbox[, score]) 序列；缺口 > GAP_SKIP_S 不画。"""
    n = len(points)
    if n == 0:
        return False, None
    i = ptr.get("_i", 0)
    while i < n - 1 and points[i + 1][0] < t:
        i += 1
    ptr["_i"] = i
    tp, bp = points[i][0], points[i][1]
    if t < tp - 1e-6 or i >= n - 1:
        return False, None
    tq, bq = points[i + 1][0], points[i + 1][1]
    gap = tq - tp
    if gap > GAP_SKIP_S:
        return False, None
    a = (t - tp) / gap if gap > 0 else 0.0
    box = [bp[k] + (bq[k] - bp[k]) * a for k in range(4)]
    p1 = (int(box[0] * scale), int(box[1] * scale))
    p2 = (int((box[0] + box[2]) * scale), int((box[1] + box[3]) * scale))
    return True, (p1, p2)


def render_stats_video(
    video_path: str | Path,
    *,
    fps: float,
    width: int,
    height: int,
    rows,
    points_by_id: dict[int, list],
    person_tracks: list[dict],
    spec: StatisticsSpec,
    lang: str = "zh",
    out_path: str | Path,
    render_fps: float | None = None,
) -> list[str]:
    """渲染统计 HUD 标注视频；返回说明 notes（写入 run_log / 报告）。"""
    out_path = Path(out_path)
    tmp_dir = out_path.parent / f".hud_frames_{out_path.stem}"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    out_w = OUT_WIDTH
    out_h = max(2, int(height * out_w / float(width)) // 2 * 2)
    scale = out_w / float(width)

    font = _load_font(scale)
    font_panel = None
    if font is not None:
        font_panel = font
    if lang == "zh" and font is None:
        note = "HUD zh 文案缺 CJK 字体：回退英文标签（可设 PANOPTES_HUD_FONT 或补 assets/fonts）"
    else:
        note = f"HUD lang={lang}"

    def hud_label(key: str, **fmt) -> str:
        try:
            return i18n.t(key, lang, **fmt)
        except KeyError:
            return i18n.t(key, "en", **fmt)

    cls_short = {"motorcycle": "M", "car": "C", "truck": "T", "bus": "B", "bicycle": "Bi"}
    firsts_by_cls: dict[str, list[float]] = {}
    for r in rows:
        firsts_by_cls.setdefault(r.class_name, []).append(r.first_seen_s)
    firsts_by_cls = {k: sorted(v) for k, v in firsts_by_cls.items()}
    cls_ptr = {k: 0 for k in firsts_by_cls}
    person_firsts = sorted(p["points"][0][0] for p in person_tracks if p["points"])
    stops_started = sorted(seg.start_s for r in rows for seg in r.stop_segments)
    total_duration = max([r.last_seen_s for r in rows] or [0.0])

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"无法打开视频：{video_path}")
    vptr: dict[int, dict] = {r.vehicle_id: {} for r in rows}
    pptr: dict[int, dict] = {p["id"]: {} for p in person_tracks}
    written = 0
    idx = 0
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            t = idx / fps
            vis = cv2.resize(frame, (out_w, out_h))
            on_screen = 0
            now_stopped = 0
            for r in rows:
                pts = points_by_id.get(r.vehicle_id) or []
                ptr = vptr.setdefault(r.vehicle_id, 0)
                found, box = _interpolate(pts, t, ptr, out_w, scale)
                if not found:
                    continue
                on_screen += 1
                stop_state = None
                for seg in r.stop_segments:
                    if seg.start_s - 0.3 <= t <= seg.end_s + 0.3:
                        stop_state = t - seg.start_s
                        break
                if stop_state is not None:
                    now_stopped += 1
                color = RED if stop_state is not None else GREEN
                p1, p2 = box
                cv2.rectangle(vis, p1, p2, color, 3 if stop_state is not None else 2)
                label = f"#{r.vehicle_id} {r.class_name}"
                if stop_state is not None:
                    label += " " + i18n.t("stats.hud.stop_prefix", lang, seconds=stop_state)
                cv2.putText(vis, label, (p1[0], max(16, p1[1] - 6)),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.52, color, 1, cv2.LINE_AA)
            persons_on = 0
            for p in person_tracks:
                ptr = pptr.setdefault(p["id"], 0)
                found, box = _interpolate(p["points"], t, ptr, out_w, scale)
                if not found:
                    continue
                persons_on += 1
                p1, p2 = box
                cv2.rectangle(vis, p1, p2, ORANGE, 2)
                cv2.putText(vis, f"#P{p['id']} person", (p1[0], max(16, p1[1] - 6)),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.52, ORANGE, 1, cv2.LINE_AA)

            cum = sum(1 for r in rows if r.first_seen_s <= t)
            for k, arr in firsts_by_cls.items():
                while cls_ptr[k] < len(arr) and arr[cls_ptr[k]] <= t:
                    cls_ptr[k] += 1
            person_cum = sum(1 for x in person_firsts if x <= t)
            stopped_cum = sum(1 for x in stops_started if x <= t)

            # ---- 左下角统计面板 ----
            pad, line_h, pw, n_rows = 8, 20, 430, 6
            ph = pad * 2 + n_rows * line_h + 8
            x0, y0 = 8, out_h - ph - 28
            roi = vis[y0:y0 + ph, x0:x0 + pw]
            vis[y0:y0 + ph, x0:x0 + pw] = cv2.addWeighted(
                np.full_like(roi, 25), 0.62, roi, 0.38, 0)
            cv2.rectangle(vis, (x0, y0), (x0 + pw, y0 + ph), (160, 160, 160), 1)
            tx, ty = x0 + pad, y0 + pad + 14
            f_panel = font_panel
            if f_panel is not None:
                _put_text(vis, f"{i18n.t('stats.hud.title', lang)}  t {_fmt_mmss(t)}",
                          (tx, ty - 14), WHITE, font=f_panel)
            else:
                cv2.putText(vis, f"{i18n.t('stats.hud.title', lang)}  t {_fmt_mmss(t)}",
                            (tx, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.48, WHITE, 1, cv2.LINE_AA)
            parts = " ".join(f"{cls_short.get(k, k)}{cls_ptr[k]}/{len(arr)}"
                             for k, arr in firsts_by_cls.items())
            _put_text(vis, i18n.t("stats.hud.vehicles", lang, cum=cum, parts=parts),
                      (tx, ty + line_h), (200, 255, 200), font=f_panel)
            _put_text(vis, i18n.t("stats.hud.on_screen", lang, on_screen=on_screen,
                                  now_stopped=now_stopped),
                      (tx, ty + 2 * line_h),
                      (0, 255, 255) if now_stopped else WHITE, font=f_panel)
            _put_text(vis, i18n.t("stats.hud.stopped_cum", lang,
                                  min_stop=int(spec.min_stop_s), stopped_cum=stopped_cum),
                      (tx, ty + 3 * line_h), (0, 170, 255), font=f_panel)
            _put_text(vis, i18n.t("stats.hud.persons", lang, persons_cum=person_cum,
                                  persons_on=persons_on),
                      (tx, ty + 4 * line_h), ORANGE, font=f_panel)
            _put_text(vis, i18n.t("stats.hud.disclaimer", lang),
                      (tx, ty + 5 * line_h), GREY, font=f_panel)
            bar_y = y0 + ph - 7
            cv2.rectangle(vis, (x0 + pad, bar_y), (x0 + pw - pad, bar_y + 3), (90, 90, 90), -1)
            px = int((x0 + pad) + (pw - 2 * pad - 2) * min(1.0, t / max(1e-6, total_duration)))
            cv2.rectangle(vis, (x0 + pad, bar_y), (px, bar_y + 3), (0, 200, 0), -1)
            _put_text(vis, i18n.t("stats.hud.legend", lang),
                      (out_w - 430, 24), WHITE, scale=0.55, font=f_panel)

            cv2.imwrite(str(tmp_dir / f"f_{written:06d}.jpg"), vis,
                        [cv2.IMWRITE_JPEG_QUALITY, 88])
            written += 1
            idx += 1
    finally:
        cap.release()

    import subprocess

    proc = subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-framerate", str(int(fps)),
         "-i", str(tmp_dir / "f_%06d.jpg"), "-c:v", "libx264", "-pix_fmt", "yuv420p",
         "-crf", "25", str(out_path)], capture_output=True, text=True)
    import shutil

    shutil.rmtree(tmp_dir, ignore_errors=True)
    if proc.returncode != 0:
        out_path.unlink(missing_ok=True)
        raise RuntimeError(f"ffmpeg 编码失败：{proc.stderr.strip()[:300]}")
    notes = [f"HUD 渲染 {written} 帧 @{int(fps)}fps → {out_path.name}；{note}"]
    return notes
