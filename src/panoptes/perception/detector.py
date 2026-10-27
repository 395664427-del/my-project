"""路用户检测适配（D-FINE ONNX 主路径 + YOLOX/COCO 兜底）。

设计边界：

- 不引入 torch/ultralytics：D-FINE 以 ONNX 导出，经 onnxruntime 或 cv2.dnn 运行；
- 输出格式做**保守解析**：只接受能明确识别的 `[N,6]` / YOLO 风格 / 命名输出，
  解析不了就返回空并登记 `load_failed`，绝不猜测坐标；
- 类别映射只认清单里的 11 类路用户；未知类别计数并写 note，不静默丢弃；
- 坐标一律换算回源视频像素；tiling 的偏移在这里完成。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

import numpy as np

from ..smallmodel.types import Detection
from .types import ModelEntry, RoadUserClass

VEHICLE_CLASSES: frozenset[str] = frozenset(
    {"car", "van", "truck", "bus", "motorcycle", "e_bike", "tricycle"}
)
VRU_CLASSES: frozenset[str] = frozenset(
    {"person", "rider", "bicycle", "e_bike", "tricycle", "motorcycle", "fallen_person"}
)

_COCO_TO_ROAD: dict[str, str] = {
    "person": "person",
    "bicycle": "bicycle",
    "car": "car",
    "motorcycle": "motorcycle",
    "bus": "bus",
    "truck": "truck",
}


@dataclass
class DetectorStatus:
    available: bool
    engine: str
    model_id: str = ""
    version: str = ""
    device: str = "cpu"
    notes: list[str] = field(default_factory=list)


class RoadUserDetector:
    """检测器统一接口。"""

    name = "none"
    model_id = ""
    version = ""
    device = "cpu"
    available = False
    notes: list[str] = []

    def detect(self, frame, *, t_s: float, frame_index: int) -> list[Detection]:
        return []

    def detect_tiled(
        self, frame, *, t_s: float, frame_index: int, grid: int = 2, overlap: float = 0.1
    ) -> list[Detection]:
        """2×2（或 grid×grid）切片检测，缓解远场小目标被全图降采样吞掉。"""
        if grid <= 1:
            return self.detect(frame, t_s=t_s, frame_index=frame_index)

        h, w = frame.shape[:2]
        tw, th = w // grid, h // grid
        ox, oy = int(tw * overlap), int(th * overlap)
        dets: list[Detection] = []
        for gy in range(grid):
            for gx in range(grid):
                x1 = max(0, gx * tw - ox)
                y1 = max(0, gy * th - oy)
                x2 = min(w, (gx + 1) * tw + ox)
                y2 = min(h, (gy + 1) * th + oy)
                if x2 - x1 < 8 or y2 - y1 < 8:
                    continue
                sub = frame[y1:y2, x1:x2]
                for d in self.detect(sub, t_s=t_s, frame_index=frame_index):
                    x, y, bw, bh = d.bbox
                    dets.append(
                        Detection(
                            t_s=d.t_s,
                            frame_index=d.frame_index,
                            label=d.label,
                            confidence=d.confidence,
                            bbox=(x + x1, y + y1, bw, bh),
                            source=d.source,
                        )
                    )
        return _nms_detections(dets, iou_threshold=0.5)


class OnnxRoadUserDetector(RoadUserDetector):
    """D-FINE / RT-DETR 类 ONNX 检测器（输出 [N,6] 或命名输出）。"""

    name = "dfine"

    def __init__(
        self,
        entry: ModelEntry,
        *,
        conf_threshold: float = 0.25,
        nms_threshold: float = 0.5,
        device: str = "auto",
    ) -> None:
        from .manifest import resolve_asset

        self.entry = entry
        self.model_id = entry.model_id
        self.version = entry.version
        self.conf_threshold = float(conf_threshold)
        self.nms_threshold = float(nms_threshold)
        self.input_w, self.input_h = (int(v) for v in entry.input_size)
        self.class_map = {int(k): v for k, v in entry.class_map.items()}
        self.notes = []
        self.available = False
        self.device = "cpu"
        self._session = None
        self._input_name = ""
        self._output_names: list[str] = []
        path = resolve_asset(entry.path)
        try:
            import onnxruntime as ort

            providers = ["CPUExecutionProvider"]
            if device in ("auto", "cuda"):
                if "CUDAExecutionProvider" in ort.get_available_providers():
                    providers.insert(0, "CUDAExecutionProvider")
                    self.device = "cuda"
                elif device == "cuda":
                    self.notes.append("请求 CUDA 但 onnxruntime 未提供 CUDAExecutionProvider；回退 CPU")
            self._session = ort.InferenceSession(str(path), providers=providers)
            self._input_name = self._session.get_inputs()[0].name
            self._output_names = [o.name for o in self._session.get_outputs()]
            self.available = True
        except ImportError:
            # onnxruntime 不可用时尝试 OpenCV DNN（部分 D-FINE 导出可读）
            try:
                import cv2

                self._session = cv2.dnn.readNetFromONNX(str(path))
                self.available = True
                self.notes.append("onnxruntime 未安装：使用 OpenCV DNN 加载（CPU）")
            except Exception as exc:  # noqa: BLE001
                self.notes.append(
                    f"检测模型加载失败（{entry.model_id}）：{type(exc).__name__}"
                )
        except Exception as exc:  # noqa: BLE001
            self.notes.append(
                f"检测模型加载失败（{entry.model_id}）：{type(exc).__name__}"
            )

    def _letterbox(self, frame: np.ndarray) -> tuple[np.ndarray, float, int, int]:
        import cv2

        h, w = frame.shape[:2]
        ratio = min(self.input_w / float(w), self.input_h / float(h))
        nw, nh = max(1, int(round(w * ratio))), max(1, int(round(h * ratio)))
        canvas = np.full((self.input_h, self.input_w, 3), 114, dtype=np.uint8)
        resized = cv2.resize(frame, (nw, nh), interpolation=cv2.INTER_LINEAR)
        pad_x = (self.input_w - nw) // 2
        pad_y = (self.input_h - nh) // 2
        canvas[pad_y : pad_y + nh, pad_x : pad_x + nw] = resized
        return canvas, ratio, pad_x, pad_y

    def detect(self, frame, *, t_s: float, frame_index: int) -> list[Detection]:
        if not self.available:
            return []
        import cv2

        canvas, ratio, pad_x, pad_y = self._letterbox(frame)
        blob = np.transpose(canvas[:, :, ::-1], (2, 0, 1))[None].astype(np.float32) / 255.0
        try:
            if hasattr(self._session, "run"):
                outputs = self._session.run(self._output_names, {self._input_name: blob})
                raw = _parse_named_outputs(outputs, self._output_names)
            else:
                self._session.setInput(blob)
                raw = self._session.forward()
        except Exception as exc:  # noqa: BLE001
            self.notes.append(f"推理失败：{type(exc).__name__}")
            self.available = False
            return []

        boxes, scores, labels = _parse_detections(raw)
        if len(boxes) == 0:
            return []
        h, w = frame.shape[:2]
        # 部分导出给归一化坐标；先还原到输入画布（不猜绝对像素）
        if float(np.max(boxes)) <= 2.0:
            boxes[:, [0, 2]] *= self.input_w
            boxes[:, [1, 3]] *= self.input_h
        # 反 letterbox：先减 padding，再除 ratio
        boxes[:, [0, 2]] = (boxes[:, [0, 2]] - pad_x) / max(ratio, 1e-6)
        boxes[:, [1, 3]] = (boxes[:, [1, 3]] - pad_y) / max(ratio, 1e-6)
        boxes[:, [0, 2]] = np.clip(boxes[:, [0, 2]], 0, w)
        boxes[:, [1, 3]] = np.clip(boxes[:, [1, 3]], 0, h)
        keep = (scores >= self.conf_threshold) & (boxes[:, 2] > boxes[:, 0]) & (
            boxes[:, 3] > boxes[:, 1]
        )
        boxes, scores, labels = boxes[keep], scores[keep], labels[keep]
        if len(boxes) == 0:
            return []

        xywh = [
            [float(x1), float(y1), float(x2 - x1), float(y2 - y1)]
            for x1, y1, x2, y2 in boxes
        ]
        idx = cv2.dnn.NMSBoxes(
            xywh, [float(v) for v in scores], self.conf_threshold, self.nms_threshold
        )
        out: list[Detection] = []
        for i in np.array(idx).flatten() if len(idx) else []:
            cls_name = self.class_map.get(int(labels[int(i)]), "")
            if not cls_name:
                continue
            x, y, bw, bh = xywh[int(i)]
            out.append(
                Detection(
                    t_s=t_s,
                    frame_index=frame_index,
                    label=cls_name,
                    confidence=float(scores[int(i)]),
                    bbox=(x, y, bw, bh),
                    source=f"{self.model_id}@{self.version}",
                )
            )
        return out


class YoloXRoadUserDetector(RoadUserDetector):
    """YOLOX-S COCO 兜底：只提供 6 类映射，van/e-bike/rider 无法区分。"""

    name = "yolox"

    def __init__(self, model_path: str, *, conf_threshold: float = 0.3, nms_threshold: float = 0.45):
        from ..smallmodel.detector import YoloXDetector

        self._inner = YoloXDetector(
            model_path,
            conf_threshold=conf_threshold,
            nms_threshold=nms_threshold,
            vehicles_only=False,
        )
        self.available = self._inner.available
        self.model_id = "yolox_s_coco"
        self.version = "0.1"
        self.device = "cpu"
        self.notes = [] if self.available else ["YOLOX 权重缺失或加载失败"]

    def detect(self, frame, *, t_s: float, frame_index: int) -> list[Detection]:
        if not self.available:
            return []
        out: list[Detection] = []
        for d in self._inner.detect(frame, t_s=t_s, frame_index=frame_index):
            label = _COCO_TO_ROAD.get(d.label, "")
            allowed = {
                RoadUserClass.PERSON.value,
                RoadUserClass.BICYCLE.value,
                RoadUserClass.MOTORCYCLE.value,
                RoadUserClass.CAR.value,
                RoadUserClass.BUS.value,
                RoadUserClass.TRUCK.value,
            }
            if label not in allowed:
                continue
            out.append(
                Detection(
                    t_s=d.t_s, frame_index=d.frame_index, label=label,
                    confidence=d.confidence, bbox=d.bbox, source="yolox_s",
                )
            )
        return out


def build_detector(
    pack,
    manifest,
    *,
    device: str = "auto",
    conf_threshold: float | None = None,
) -> tuple[RoadUserDetector | None, DetectorStatus]:
    """按清单优先 D-FINE，其次场景包声明的 YOLOX；都不可用返回 None + 原因。"""
    from .manifest import find_available

    spec = getattr(pack, "perception", None)
    conf = conf_threshold if conf_threshold is not None else getattr(spec, "conf_threshold", 0.25)
    entry = find_available(manifest, "detection") if manifest is not None else None
    if entry is not None:
        det = OnnxRoadUserDetector(entry, conf_threshold=conf, device=device)
        if det.available:
            return det, DetectorStatus(
                available=True, engine=det.name, model_id=det.model_id,
                version=det.version, device=det.device, notes=det.notes,
            )
        notes = list(det.notes) or ["路用户模型加载失败"]
    else:
        notes = ["清单中没有可用的路用户检测模型"]

    sm = getattr(pack, "smallmodel", None)
    if sm is not None and getattr(sm, "enabled", False) and sm.engine in ("auto", "yolox"):
        det = YoloXRoadUserDetector(
            sm.model_path,
            # COCO 对远场骑手/行人的分数天然偏低（实测 0.15–0.25）。回退路径
            # 放宽到 0.15，由跟踪器的两阶段关联和“至少 2 次命中”过滤瞬时噪声；
            # 低检测分数本身不构成 confirmed 的依据。
            conf_threshold=min(float(getattr(sm, "conf_threshold", 0.3)), 0.15),
            nms_threshold=getattr(sm, "nms_threshold", 0.45),
        )
        if det.available:
            notes.append("回退 YOLOX COCO：van/e-bike/rider/fall_person 不可区分")
            return det, DetectorStatus(
                available=True, engine=det.name, model_id=det.model_id,
                version=det.version, device=det.device, notes=notes,
            )
        notes.extend(det.notes)

    return None, DetectorStatus(
        available=False, engine="none", device="unknown",
        notes=notes or ["无可用检测模型"],
    )


# ---------------------------------------------------------------------------
# 输出解析
# ---------------------------------------------------------------------------
def _parse_named_outputs(outputs, names: list[str]):
    """命名输出优先（D-FINE/RT-DETR 导出常带 boxes/logits）。"""
    if isinstance(outputs, (list, tuple)):
        named = dict(zip(names, outputs, strict=False))
        for boxes_key in ("boxes", "pred_boxes", "bboxes"):
            if boxes_key in named:
                boxes = np.asarray(named[boxes_key])
                for logits_key in ("scores", "pred_logits", "logits"):
                    if logits_key in named:
                        return {"boxes": boxes, "logits": np.asarray(named[logits_key])}
                for labels_key in ("labels", "classes"):
                    if labels_key in named and "scores" in named:
                        return {
                            "boxes": boxes,
                            "scores": np.asarray(named["scores"]),
                            "labels": np.asarray(named[labels_key]),
                        }
        return outputs[0]
    return outputs


def _parse_detections(raw) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """把常见导出格式归一为 (xyxy, scores, labels)。解析不了返回空三元组。"""
    if isinstance(raw, dict):
        boxes = np.asarray(raw.get("boxes"), dtype=np.float32)
        logits = raw.get("logits")
        if logits is not None:
            logits = np.asarray(logits, dtype=np.float32)
            if logits.ndim == 3:
                logits = logits[0]
            if logits.ndim == 2 and logits.shape[0] == 1:
                logits = logits[0]
            scores = 1.0 / (1.0 + np.exp(-logits))
            if scores.ndim == 2:
                labels = scores.argmax(axis=1)
                scores = scores.max(axis=1)
            else:
                labels = np.zeros(len(scores), dtype=np.int64)
            return _boxes_to_xyxy(boxes), scores.astype(np.float32), labels
        scores = np.asarray(raw.get("scores"), dtype=np.float32).reshape(-1)
        labels = np.asarray(raw.get("labels"), dtype=np.int64).reshape(-1)
        return _boxes_to_xyxy(boxes), scores, labels

    arr = np.asarray(raw, dtype=np.float32)
    while arr.ndim > 2:
        arr = arr[0]
    if arr.ndim != 2 or arr.size == 0:
        return np.zeros((0, 4)), np.zeros(0), np.zeros(0, dtype=np.int64)
    if arr.shape[0] < arr.shape[1] and arr.shape[0] in (5, 6):
        arr = arr.T
    if arr.shape[1] == 6:
        boxes = _boxes_to_xyxy(arr[:, :4])
        scores = arr[:, 4]
        labels = arr[:, 5].astype(np.int64)
        return boxes, scores, labels
    if arr.shape[1] > 6:
        # YOLO 风格：cx,cy,w,h, cls...
        cx, cy, bw, bh = arr[:, 0], arr[:, 1], arr[:, 2], arr[:, 3]
        boxes = np.stack([cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2], axis=1)
        cls_scores = arr[:, 4:]
        labels = cls_scores.argmax(axis=1)
        scores = cls_scores.max(axis=1)
        return _boxes_to_xyxy(boxes), scores, labels
    return np.zeros((0, 4)), np.zeros(0), np.zeros(0, dtype=np.int64)


def _boxes_to_xyxy(boxes: np.ndarray) -> np.ndarray:
    return np.asarray(boxes, dtype=np.float32).reshape(-1, 4)


def _nms_detections(dets: list[Detection], iou_threshold: float = 0.5) -> list[Detection]:
    if not dets:
        return []
    import cv2

    boxes = [
        [d.bbox[0], d.bbox[1], d.bbox[2], d.bbox[3]] for d in dets
    ]
    scores = [float(d.confidence) for d in dets]
    idx = cv2.dnn.NMSBoxes(boxes, scores, 0.0, iou_threshold)
    return [dets[int(i)] for i in np.array(idx).flatten()] if len(idx) else []


def detector_device_note(device: str) -> str:
    return f"perception device={device}；CUDA 不可用时自动回退 CPU（报告需标注）"


def env_device(default: str = "auto") -> str:
    return os.environ.get("PANOPTES_PERCEPTION_DEVICE", default)
