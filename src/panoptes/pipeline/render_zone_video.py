"""区域闯入监测 HUD 渲染（spec 014，US2）。

与 render_stats_video（013）同构：按采样帧绘制 → 复制至 24fps 编码。
- 区域多边形半透明高亮 + 描边（红色）；
- 人员框三色：区域内红（粗）+ 轨迹编号，区域外灰（细），漏检不画框并在画面声明；
- 列车横幅三态：已确认"列车在场"（红）/ 未复核"疑似列车（未确认）"（橙）/ 被否决不显示；
- 左上角累计闯入事件数 = 台账按当前时刻的确定性推导值（SC-004）。

文案唯一来源 `i18n/strings.py`（宪法 IV）；zh 渲染用内置 CJK 字体（复用 013 字体链）。
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

import cv2

from ..i18n import strings as i18n
from ..perception.zone import event_train_state
from .render_stats_video import _load_font, _put_text

OUT_FPS = 24
FRAMES_PER_SAMPLE = 12  # 2fps 采样 × 12 帧 = 24fps 播放（与 013 一致）
SAMPLE_EPS = 0.51  # 采样点半周期容差（s）


def render_zone_video(
    video_path: str | Path,
    *,
    fps: float,
    width: int,
    height: int,
    events: list[dict],
    tracks: list[dict],
    points_by_id: dict[int, list],
    zones: list[dict],
    train_intervals: list[dict],
    spec,
    lang: str = "zh",
    out_path: str | Path = "video_annotated.mp4",
) -> list[str]:
    """渲染区域标注 HUD 视频；返回 notes（供 run_log 留痕）。"""
    notes: list[str] = []
    font = _load_font(0.55)
    tolerance = spec.risk_tolerance_s
    confirmed_ids = {t["track_id"] for t in tracks}
    step = max(1, int(round(fps / spec.sample_fps)))

    with tempfile.TemporaryDirectory(prefix="panoptes_zonehud_") as td:
        tmp = Path(td)
        cap = cv2.VideoCapture(str(video_path))
        n_written = 0
        frame_idx = 0
        while True:
            ok = cap.grab()
            if not ok:
                break
            if frame_idx % step == 0:
                ok, fr = cap.retrieve()
                if not ok:
                    break
                t_s = frame_idx / fps
                fr = cv2.resize(fr, (width, height)) if fr.shape[1] != width else fr
                # 区域多边形：半透明填充 + 描边
                overlay = fr.copy()
                import numpy as np

                for z in zones:
                    pts = [(int(x), int(y)) for x, y in z["polygon"]]
                    cv2.fillPoly(overlay, [np.array(pts, np.int32)], (0, 0, 255))
                    cv2.polylines(fr, [np.array(pts, np.int32)], True, (0, 0, 255), 2)
                fr = cv2.addWeighted(overlay, 0.18, fr, 0.82, 0)

                # 人员框：区域内红粗 + 编号；区域外灰细；漏检不画框
                for track_id, pts in points_by_id.items():
                    if track_id not in confirmed_ids:
                        continue
                    near = [p for p in pts if abs(p[0] - t_s) <= SAMPLE_EPS]
                    if not near:
                        continue  # 漏检目标不画框（不画预测框冒充检出）
                    p = min(near, key=lambda q: abs(q[0] - t_s))
                    t_pt, bbox, detected, inz = p
                    if not detected:
                        continue
                    x, y, w, h = (int(v) for v in bbox)
                    color = (0, 0, 255) if inz else (170, 170, 170)
                    cv2.rectangle(fr, (x, y), (x + w, y + h), color, 2 if inz else 1)
                    _put_text(fr, f"id{track_id}", (x, max(14, y - 16)), color, 0.5, font)

                # HUD 文案
                n_events = sum(1 for e in events if e["t_enter"] <= t_s + 1e-6)
                _put_text(fr, i18n.t("zone.hud.title", lang, n=n_events), (10, 8),
                          (255, 255, 255), 0.55, font)
                state = event_train_state(t_s, t_s, train_intervals, tolerance)
                if state == "confirmed":
                    _put_text(fr, i18n.t("zone.hud.banner_train", lang),
                              (width - 150, 8), (0, 0, 255), 0.6, font)
                elif state == "suspected":
                    _put_text(fr, i18n.t("zone.hud.banner_suspect", lang),
                              (width - 260, 8), (0, 140, 255), 0.55, font)
                _put_text(fr, i18n.t("zone.hud.missed", lang), (10, height - 26),
                          (200, 200, 200), 0.45, font)

                for _ in range(FRAMES_PER_SAMPLE):
                    cv2.imwrite(str(tmp / f"{n_written:05d}.png"), fr)
                    n_written += 1
            frame_idx += 1
        cap.release()

        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-r", str(OUT_FPS),
             "-i", str(tmp / "%05d.png"), "-c:v", "libx264", "-pix_fmt", "yuv420p",
             str(out_path)],
            check=True,
        )
    notes.append(f"HUD frames={n_written} (24fps, {FRAMES_PER_SAMPLE}x/sample)")
    return notes
