#!/usr/bin/env python3
"""对 web/paris/video/clips/*.mp4 跑真实 YOLOX-S（COCO）推理 + 简单 IoU 跟踪。

产出 `web/paris/data/real/detections/<clip>.json`：

    {
      "clip": "cam02_wide",
      "fps": 5.0,
      "frames": [{"t": 0.0, "boxes": [[x, y, w, h, conf, cls], ...]}, ...],
      "tracks": [{"id": 3, "cls": 0, "frames": [{"t": 0.0, "box": [x,y,w,h]}, ...],
                  "firstT": 0.0, "lastT": 1.8, "hits": 10, "avgConf": 0.71}],
      "model": {...}, "classNames": {...}, "stats": {...}
    }

坐标一律归一化到 0–1（相对 clip 画面），与前端 canvas 尺寸无关。
模型只做**目标检测**：COCO 80 类里的 person/bicycle/car/motorcycle/bus/truck。
它不识别武器、暴力、投掷、跌倒——这些是 `data/real/events.json` 里的人工标注，
文档不得把检测说成行为识别。

用法：
    python web/paris/tools/video/detect_clips.py            # 全部
    python web/paris/tools/video/detect_clips.py --only cam02_wide
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).resolve()
PARIS = HERE.parents[2]           # web/paris
REPO = HERE.parents[4]            # 仓库根
CLIPS = PARIS / "video" / "clips"
OUT = PARIS / "data" / "real" / "detections"
MODEL = REPO / "var" / "models" / "yolox_s.onnx"

COCO_NAMES = (
    "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck",
    "boat", "traffic light", "fire hydrant", "stop sign", "parking meter", "bench",
    "bird", "cat", "dog", "horse", "sheep", "cow", "elephant", "bear", "zebra",
    "giraffe", "backpack", "umbrella", "handbag", "tie", "suitcase", "frisbee",
    "skis", "snowboard", "sports ball", "kite", "baseball bat", "baseball glove",
    "skateboard", "surfboard", "tennis racket", "bottle", "wine glass", "cup",
    "fork", "knife", "spoon", "bowl", "banana", "apple", "sandwich", "orange",
    "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair", "couch",
    "potted plant", "bed", "dining table", "toilet", "tv", "laptop", "mouse",
    "remote", "keyboard", "cell phone", "microwave", "oven", "toaster", "sink",
    "refrigerator", "book", "clock", "vase", "scissors", "teddy bear", "hair drier",
    "toothbrush",
)
# 演示只关心「人 + 车」这几类；其余命中的类只计数不落框（避免背包/雨伞糊满画面）。
KEEP = {0: "person", 1: "bicycle", 2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}

CONF = 0.35
NMS = 0.45
IOU_MATCH = 0.20
CENTER_MATCH = 0.55  # 中心距 / 平均框对角线；人群密集时 IoU 会掉到 0.1 以下
MAX_AGE = 3          # 允许 3 个采样点（0.6s@5fps）断档
SAMPLE_FPS = 5.0


def _letterbox(frame: np.ndarray, size: int = 640) -> tuple[np.ndarray, float]:
    h, w = frame.shape[:2]
    ratio = min(size / float(h), size / float(w))
    nw, nh = max(1, int(round(w * ratio))), max(1, int(round(h * ratio)))
    canvas = np.full((size, size, 3), 114.0, dtype=np.float32)
    canvas[:nh, :nw] = cv2.resize(frame, (nw, nh), interpolation=cv2.INTER_LINEAR)[:, :, ::-1]
    return canvas, ratio


def _decode(raw: np.ndarray, size: int = 640) -> np.ndarray:
    """YOLOX 原始输出解算（stride 8→16→32，输出未内置 decode）。"""
    out = raw[0] if raw.ndim == 3 else raw
    if out.ndim != 2 or out.shape[1] < 6:
        return np.zeros((0, 6), dtype=np.float32)
    if float(np.max(out[:, 0:4])) > 50.0:  # 已 decode 的导出
        cx, cy, w, h = out[:, 0], out[:, 1], out[:, 2], out[:, 3]
        boxes = np.stack([cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2], axis=1)
        return np.concatenate([boxes, out[:, 4:]], axis=1).astype(np.float32)
    decoded, rest = [], out
    for stride in (8, 16, 32):
        side = size // stride
        n = side * side
        chunk, rest = rest[:n], rest[n:]
        gy, gx = np.meshgrid(np.arange(side), np.arange(side), indexing="ij")
        gx = gx.reshape(-1, 1).astype(np.float32)
        gy = gy.reshape(-1, 1).astype(np.float32)
        cx = (chunk[:, 0:1] + gx) * stride
        cy = (chunk[:, 1:2] + gy) * stride
        w = np.exp(np.clip(chunk[:, 2:3], -10.0, 10.0)) * stride
        h = np.exp(np.clip(chunk[:, 3:4], -10.0, 10.0)) * stride
        boxes = np.concatenate([cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2], axis=1)
        decoded.append(np.concatenate([boxes, chunk[:, 4:]], axis=1))
    return np.concatenate(decoded, axis=0).astype(np.float32)


class Detector:
    def __init__(self, model_path: Path) -> None:
        if not model_path.exists():
            raise SystemExit(f"模型缺失：{model_path}")
        self.net = cv2.dnn.readNetFromONNX(str(model_path))
        self.size = 640

    def __call__(self, frame: np.ndarray) -> list[tuple[list[float], float, int]]:
        h, w = frame.shape[:2]
        canvas, ratio = _letterbox(frame, self.size)
        blob = cv2.dnn.blobFromImage(canvas, 1.0, (self.size, self.size), swapRB=False, crop=False)
        self.net.setInput(blob)
        pred = _decode(self.net.forward(), self.size)
        if pred.size == 0:
            return []
        pred[:, 0] = np.clip(pred[:, 0] / ratio, 0, w)
        pred[:, 1] = np.clip(pred[:, 1] / ratio, 0, h)
        pred[:, 2] = np.clip(pred[:, 2] / ratio, 0, w)
        pred[:, 3] = np.clip(pred[:, 3] / ratio, 0, h)
        pred = pred[(pred[:, 2] > pred[:, 0] + 1) & (pred[:, 3] > pred[:, 1] + 1)]
        if pred.size == 0:
            return []
        scores_all = pred[:, 4:5] * pred[:, 5:]
        conf = scores_all.max(axis=1)
        cls = scores_all.argmax(axis=1)
        keep = conf >= CONF
        if not np.any(keep):
            return []
        xywh = [[float(a), float(b), float(c - a), float(d - b)] for a, b, c, d in pred[keep, :4]]
        idx = cv2.dnn.NMSBoxes(xywh, [float(v) for v in conf[keep]], CONF, NMS)
        dets: list[tuple[list[float], float, int]] = []
        classes = cls[keep]
        confs = conf[keep]
        for i in np.array(idx).flatten() if len(idx) else []:
            x, y, bw, bh = xywh[int(i)]
            dets.append(([x, y, bw, bh], float(confs[int(i)]), int(classes[int(i)])))
        return dets


def iou(a: list[float], b: list[float]) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    x1, y1 = max(ax, bx), max(ay, by)
    x2, y2 = min(ax + aw, bx + bw), min(ay + ah, by + bh)
    iw, ih = max(0.0, x2 - x1), max(0.0, y2 - y1)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    return inter / float(aw * ah + bw * bh - inter)


def _center_cost(a: list[float], b: list[float]) -> float:
    """中心距 / 平均框对角线。密集人群里 IoU 常常 <0.2，用中心距兜底。"""
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    acx, acy = ax + aw / 2, ay + ah / 2
    bcx, bcy = bx + bw / 2, by + bh / 2
    dist = ((acx - bcx) ** 2 + (acy - bcy) ** 2) ** 0.5
    diag = ((aw**2 + ah**2) ** 0.5 + (bw**2 + bh**2) ** 0.5) / 2 or 1e-6
    return dist / diag


class IouTracker:
    """极简跟踪：同类别，IoU 优先、中心距兜底，允许 MAX_AGE 个采样点断档。"""

    def __init__(self) -> None:
        self.tracks: list[dict] = []   # 全部轨迹（输出用）
        self.active: list[dict] = []   # 仍可匹配的轨迹
        self._next = 1

    def update(self, dets: list[tuple[list[float], float, int]], t: float) -> None:
        for tr in self.active:
            tr["age"] += 1
        candidates = list(self.active)
        for box, conf, cls in sorted(dets, key=lambda d: -d[1]):
            best, best_score = None, 0.0
            for tr in candidates:
                if tr["cls"] != cls:
                    continue
                i = iou(tr["last_box"], box)
                if i >= IOU_MATCH:
                    score = 1.0 + i
                else:
                    cd = _center_cost(tr["last_box"], box)
                    score = 1.0 - cd if cd <= CENTER_MATCH else 0.0
                if score > best_score:
                    best, best_score = tr, score
            if best is None:
                best = {"id": self._next, "cls": cls, "frames": [], "age": 0,
                        "firstT": t, "lastT": t, "conf": []}
                self._next += 1
                self.tracks.append(best)
                self.active.append(best)
            if best in candidates:
                candidates.remove(best)  # 同一帧一条轨迹只吃一个检测
            best["frames"].append({"t": round(t, 3), "box": [round(v, 4) for v in box],
                                   "conf": round(conf, 3)})
            best["last_box"] = box
            best["lastT"] = t
            best["age"] = 0
            best["conf"].append(conf)
        self.active = [tr for tr in self.active if tr["age"] <= MAX_AGE]


def run_clip(det: Detector, path: Path, out_dir: Path) -> dict:
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise SystemExit(f"打不开：{path}")
    src_fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    step = max(1, int(round(src_fps / SAMPLE_FPS)))
    tracker = IouTracker()
    frames: list[dict] = []
    others: dict[str, int] = {}
    fi = 0
    t0 = time.time()
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        if fi % step == 0:
            t = fi / src_fps
            dets = det(frame)
            boxes: list[list[float]] = []
            for box, conf, cls in dets:
                name = COCO_NAMES[cls] if cls < len(COCO_NAMES) else str(cls)
                if cls not in KEEP:
                    others[name] = others.get(name, 0) + 1
                    continue
                nx = [round(box[0] / w, 4), round(box[1] / h, 4),
                      round(box[2] / w, 4), round(box[3] / h, 4)]
                boxes.append(nx + [round(conf, 3), cls])
            boxes.sort(key=lambda b: -b[4])
            frames.append({"t": round(t, 2), "boxes": boxes})
            tracker.update([(b[:4], b[4], int(b[5])) for b in boxes], t)
        fi += 1
    cap.release()

    tracks = []
    for tr in sorted(tracker.tracks, key=lambda x: x["firstT"]):
        tracks.append({
            "id": tr["id"],
            "cls": tr["cls"],
            "label": KEEP.get(tr["cls"], "other"),
            "firstT": round(tr["firstT"], 2),
            "lastT": round(tr["lastT"], 2),
            "hits": len(tr["frames"]),
            "avgConf": round(float(np.mean(tr["conf"])), 3),
            "frames": [{"t": f["t"], "box": f["box"]} for f in tr["frames"]],
        })

    n_person = sum(1 for f in frames for b in f["boxes"] if int(b[5]) == 0)
    n_veh = sum(1 for f in frames for b in f["boxes"] if int(b[5]) != 0)
    max_person = max((sum(1 for b in f["boxes"] if int(b[5]) == 0) for f in frames), default=0)
    duration = frames[-1]["t"] if frames else 0.0

    doc = {
        "clip": path.stem,
        "clipPath": f"web/paris/video/clips/{path.name}",
        "width": w,
        "height": h,
        "fps": round(len(frames) / duration, 2) if duration else SAMPLE_FPS,
        "sampleFps": SAMPLE_FPS,
        "frameCount": len(frames),
        "durationS": round(duration + 1.0 / SAMPLE_FPS, 2),
        "model": {
            "name": "YOLOX-S (COCO)",
            "file": "var/models/yolox_s.onnx",
            "input": "1x3x640x640",
            "inputSize": 640,
            "preprocess": "letterbox(pad=114) + BGR→RGB + /255",
            "runtime": "opencv-dnn (CPU)",
            "confThreshold": CONF,
            "nmsThreshold": NMS,
            "classes": "COCO 80；本演示只保留 person/bicycle/car/motorcycle/bus/truck",
            "canDetect": ["person", "bicycle", "car", "motorcycle", "bus", "truck"],
            "cannotDetect": [
                "武器/投掷/摔倒/暴力行为", "人群密度估计（无 CSRNet）", "跨镜头重识别",
            ],
        },
        "tracking": {
            "method": "greedy IoU matching",
            "iouThreshold": IOU_MATCH,
            "maxGapSamples": MAX_AGE,
            "minHits": 2,
        },
        "classNames": {str(k): v for k, v in KEEP.items()},
        "frames": frames,
        "tracks": tracks,
        "stats": {
            "frames": len(frames),
            "boxes": int(n_person + n_veh),
            "personBoxes": int(n_person),
            "vehicleBoxes": int(n_veh),
            "maxPersonsInFrame": int(max_person),
            "tracks": len(tracks),
            "trackedPersons": sum(1 for t in tracks if t["cls"] == 0),
            "droppedOtherClasses": others,
            "inferSeconds": round(time.time() - t0, 1),
        },
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{path.stem}.json").write_text(
        json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    return doc


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    ap.add_argument("--clip-dir", default=str(CLIPS))
    args = ap.parse_args()
    det = Detector(MODEL)
    clip_dir = Path(args.clip_dir)
    files = sorted(clip_dir.glob("*.mp4"))
    if args.only:
        files = [f for f in files if f.stem == args.only]
    if not files:
        raise SystemExit("没有 clip 可跑")
    index = []
    for f in files:
        doc = run_clip(det, f, OUT)
        s = doc["stats"]
        print(f"{doc['clip']:22s} frames={s['frames']:3d} person={s['personBoxes']:4d} "
              f"veh={s['vehicleBoxes']:4d} maxP={s['maxPersonsInFrame']:3d} "
              f"tracks={s['tracks']:3d} {s['inferSeconds']}s")
        index.append({
            "clip": doc["clip"],
            "json": f"web/paris/data/real/detections/{doc['clip']}.json",
            "durationS": doc["durationS"],
            "frames": s["frames"],
            "personBoxes": s["personBoxes"],
            "vehicleBoxes": s["vehicleBoxes"],
            "maxPersonsInFrame": s["maxPersonsInFrame"],
            "tracks": s["tracks"],
        })
    # --only 时保留其他 clip 的索引条目，避免把 index.json 写残
    index_path = OUT / "index.json"
    if args.only and index_path.exists():
        try:
            old_index = json.loads(index_path.read_text()).get("clips", [])
        except Exception:  # noqa: BLE001 - 旧索引损坏就整体重写
            old_index = []
        keep = [c for c in old_index if c["clip"] not in {n["clip"] for n in index}]
        index = keep + index
    index.sort(key=lambda c: c["clip"])
    index_path.write_text(
        json.dumps({
            "generatedBy": "web/paris/tools/video/detect_clips.py",
            "sampleFps": SAMPLE_FPS,
            "model": "YOLOX-S COCO (var/models/yolox_s.onnx) via opencv-dnn",
            "confThreshold": CONF,
            "clips": index,
        }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n写入 {OUT} ({len(files)} 个 clip)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
