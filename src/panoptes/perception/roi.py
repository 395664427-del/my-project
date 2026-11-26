"""原生像素 ROI 裁片（spec 008 FR-024 / T025）。

VLM 裁决只该看"接触部位"，不该看整帧缩略图：远场骑手在 640px 整帧里可能只有
十几个像素。裁片从**原生分辨率**读取，围绕涉事两框的并集外扩，单张宽度压到
≤640px 后交给模型；同时保留一张整帧缩略图作为上下文。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

MAX_CROP_WIDTH = 640


@dataclass
class ROICrop:
    label: str
    t_s: float
    path: str
    bbox: tuple[int, int, int, int]
    width: int
    height: int


def union_bbox(boxes, *, margin: float = 0.25, frame_w: int = 0, frame_h: int = 0):
    if not boxes:
        return None
    xs1 = [b[0] for b in boxes]
    ys1 = [b[1] for b in boxes]
    xs2 = [b[0] + b[2] for b in boxes]
    ys2 = [b[1] + b[3] for b in boxes]
    x1, y1, x2, y2 = min(xs1), min(ys1), max(xs2), max(ys2)
    mx = (x2 - x1) * margin
    my = (y2 - y1) * margin
    x1, y1, x2, y2 = int(x1 - mx), int(y1 - my), int(x2 + mx), int(y2 + my)
    if frame_w:
        x1, x2 = max(0, x1), min(frame_w, x2)
    if frame_h:
        y1, y2 = max(0, y1), min(frame_h, y2)
    if x2 <= x1 or y2 <= y1:
        return None
    return x1, y1, x2 - x1, y2 - y1


def extract_roi_crops(
    video_path: str,
    out_dir: str | Path,
    *,
    t_contact: float,
    boxes_at_contact: list[list[float]],
    duration_s: float,
    pre_s: float = 0.5,
    post_s: float = 0.5,
    frame_w: int = 0,
    frame_h: int = 0,
) -> list[ROICrop]:
    """按接触前/接触时/接触后三时刻裁片；取不到的时刻跳过，不伪造。"""
    import cv2

    box = union_bbox(boxes_at_contact, frame_w=frame_w, frame_h=frame_h)
    if box is None:
        return []
    out_dir = Path(out_dir) / "roi"
    out_dir.mkdir(parents=True, exist_ok=True)
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        return []
    times = [
        ("pre", max(0.0, t_contact - pre_s)),
        ("contact", max(0.0, min(duration_s, t_contact))),
        ("post", max(0.0, min(duration_s, t_contact + post_s))),
    ]
    crops: list[ROICrop] = []
    try:
        for label, t_s in times:
            cap.set(cv2.CAP_PROP_POS_MSEC, t_s * 1000.0)
            ok, frame = cap.read()
            if not ok or frame is None:
                continue
            x, y, w, h = box
            h_frame, w_frame = frame.shape[:2]
            x, y = max(0, min(x, w_frame - 2)), max(0, min(y, h_frame - 2))
            w, h = min(w, w_frame - x), min(h, h_frame - y)
            crop = frame[y : y + h, x : x + w]
            if crop.size == 0:
                continue
            crop, out_w, out_h = _fit_width(crop, MAX_CROP_WIDTH)
            name = f"roi_{label}_{t_s:07.2f}s.jpg".replace(".", "_", 1).replace("_s", "s")
            path = out_dir / name
            cv2.imwrite(str(path), crop, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
            crops.append(
                ROICrop(
                    label=label,
                    t_s=round(t_s, 3),
                    path=str(path),
                    bbox=(x, y, w, h),
                    width=out_w,
                    height=out_h,
                )
            )
    finally:
        cap.release()
    return crops


def _fit_width(image: np.ndarray, max_width: int) -> tuple[np.ndarray, int, int]:
    import cv2

    h, w = image.shape[:2]
    if w <= max_width:
        return image, w, h
    scale = max_width / float(w)
    out = cv2.resize(image, (max_width, max(1, int(round(h * scale)))))
    return out, out.shape[1], out.shape[0]


def context_frame(video_path: str, out_dir: str | Path, *, t_s: float, width: int = 640) -> str:
    """整帧上下文缩略图（同样是原生像素读入再缩放，不是先缩后裁）。"""
    import cv2

    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        return ""
    try:
        cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, t_s) * 1000.0)
        ok, frame = cap.read()
        if not ok or frame is None:
            return ""
        path = Path(out_dir) / "roi" / f"context_{t_s:07.2f}s.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        resized, _, _ = _fit_width(frame, width)
        cv2.imwrite(str(path), resized, [int(cv2.IMWRITE_JPEG_QUALITY), 82])
        return str(path)
    finally:
        cap.release()


def image_b64(path: str) -> str:
    """把裁片读成 base64（JPEG）；读不到返回空串，不伪造图片。"""
    import base64

    p = Path(path)
    if not p.exists():
        return ""
    return base64.b64encode(p.read_bytes()).decode("ascii")
