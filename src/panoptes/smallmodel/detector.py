"""可离线运行的小模型检测器。

三条边界：

1. **只用 OpenCV**：YOLOX-S 走 `cv2.dnn`（不需要 torch/ultralytics），权重缺失时
   `available=False`，由调用方如实降级——绝不假装"没检出"。
2. **检测器不做场景结论**：YOLO 只给车辆框，背景差分只给前景团块，亮斑只给车灯；
   "这是抛洒物/逆行"由规则层与大模型复核共同完成。
3. **坐标一致**：所有 bbox 都换算回输入帧的像素坐标，时间戳用小模型采样时钟。
"""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np

from .types import Detection

# COCO 80 类（YOLOX-S 输出顺序）
COCO_NAMES: tuple[str, ...] = (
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
VEHICLE_CLASS_IDS = frozenset({1, 2, 3, 5, 7})  # bicycle/car/motorcycle/bus/truck


def _repo_root() -> Path:
    # src/panoptes/smallmodel/detector.py -> 仓库根
    return Path(__file__).resolve().parents[3]


def resolve_model_path(path: str) -> Path:
    """解析权重路径：绝对路径原样返回；相对路径以仓库根为基准。

    `var/...` 在设置 `PANOPTES_VAR_DIR` 时映射到该目录——容器里仓库根只读，
    `var` 挂载在 `/data`，权重应落在 `/data/models/` 而不是镜像内的 `/app/var/`。
    """
    p = Path(path)
    if p.is_absolute():
        return p
    var_dir = os.environ.get("PANOPTES_VAR_DIR", "").strip()
    if var_dir and p.parts and p.parts[0] == "var":
        return Path(var_dir).joinpath(*p.parts[1:])
    return _repo_root() / p


def _decode_yolox(raw: np.ndarray, input_size: int = 640) -> np.ndarray:
    """把 YOLOX 原始输出解成 [x1,y1,x2,y2,obj,cls...]，坐标是**输入画布**像素。

    该 ONNX 导出没有内置 decode，输出按 stride 8 → 16 → 32 排列（小网格在前）；
    早期版本按 32→16→8 解码，框会落到天空/机盖上——这是真实模型输出，
    不是合成测试能覆盖的顺序问题。调用方负责把 letterbox 坐标映射回原视频。
    """
    out = raw[0] if raw.ndim == 3 else raw
    if out.ndim != 2 or out.shape[1] < 6:
        return np.zeros((0, 6), dtype=np.float32)
    # 已经 decode 过的模型（cx,cy,w,h 在输入像素尺度）直接换算
    if float(np.max(out[:, 0:4])) > 50.0:
        cx, cy, w, h = out[:, 0], out[:, 1], out[:, 2], out[:, 3]
        boxes = np.stack(
            [cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2], axis=1
        )
        return np.concatenate([boxes, out[:, 4:]], axis=1).astype(np.float32)

    decoded: list[np.ndarray] = []
    rest = out
    for stride in (8, 16, 32):
        side = input_size // stride
        n = side * side
        chunk = rest[:n]
        rest = rest[n:]
        gy, gx = np.meshgrid(np.arange(side), np.arange(side), indexing="ij")
        gx = gx.reshape(-1, 1).astype(np.float32)
        gy = gy.reshape(-1, 1).astype(np.float32)
        cx = (chunk[:, 0:1] + gx) * stride
        cy = (chunk[:, 1:2] + gy) * stride
        w = np.exp(np.clip(chunk[:, 2:3], -10.0, 10.0)) * stride
        h = np.exp(np.clip(chunk[:, 3:4], -10.0, 10.0)) * stride
        boxes = np.concatenate([cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2], axis=1)
        decoded.append(np.concatenate([boxes, chunk[:, 4:]], axis=1))
    if not decoded:
        return np.zeros((0, 6), dtype=np.float32)
    return np.concatenate(decoded, axis=0).astype(np.float32)


def _letterbox(frame: np.ndarray, input_size: int = 640) -> tuple[np.ndarray, float]:
    """保持宽高比缩放 + 右下补 114 灰边，转 RGB（YOLOX 官方预处理）。

    直接拉伸到 640×640 会改变长宽比，实测会把近景大车漏掉、把楼宇认成车。
    """
    import cv2

    h, w = frame.shape[:2]
    ratio = min(input_size / float(h), input_size / float(w))
    nw, nh = int(round(w * ratio)), int(round(h * ratio))
    canvas = np.full((input_size, input_size, 3), 114.0, dtype=np.float32)
    resized = cv2.resize(frame, (nw, nh), interpolation=cv2.INTER_LINEAR)
    canvas[:nh, :nw] = resized[:, :, ::-1]
    return canvas, ratio


class YoloXDetector:
    """YOLOX-S（COCO）ONNX 检测器。"""

    def __init__(
        self,
        model_path: str,
        *,
        conf_threshold: float = 0.35,
        nms_threshold: float = 0.45,
        input_size: int = 640,
        vehicles_only: bool = True,
    ) -> None:
        self.model_path = resolve_model_path(model_path)
        self.conf_threshold = float(conf_threshold)
        self.nms_threshold = float(nms_threshold)
        self.input_size = int(input_size)
        self.vehicles_only = vehicles_only
        self.error = ""
        self._net = None
        self._load()

    def _load(self) -> None:
        if not self.model_path.exists():
            self.error = f"小模型权重不存在：{self.model_path}"
            return
        try:
            import cv2

            self._net = cv2.dnn.readNetFromONNX(str(self.model_path))
        except Exception as exc:  # noqa: BLE001 - 权重损坏/OpenCV 缺 DNN 都要如实降级
            self.error = f"小模型加载失败：{type(exc).__name__}: {exc}"

    @property
    def available(self) -> bool:
        return self._net is not None

    def detect(self, frame: np.ndarray, *, t_s: float, frame_index: int) -> list[Detection]:
        if self._net is None:
            return []
        import cv2

        h, w = frame.shape[:2]
        canvas, ratio = _letterbox(frame, self.input_size)
        blob = cv2.dnn.blobFromImage(
            canvas, 1.0, (self.input_size, self.input_size), swapRB=False, crop=False
        )
        self._net.setInput(blob)
        pred = _decode_yolox(self._net.forward(), self.input_size)
        if pred.size == 0:
            return []
        # letterbox 坐标 → 原视频像素；补边区域裁掉，退化框丢弃
        pred[:, 0] = np.clip(pred[:, 0] / ratio, 0.0, float(w))
        pred[:, 1] = np.clip(pred[:, 1] / ratio, 0.0, float(h))
        pred[:, 2] = np.clip(pred[:, 2] / ratio, 0.0, float(w))
        pred[:, 3] = np.clip(pred[:, 3] / ratio, 0.0, float(h))
        pred = pred[(pred[:, 2] > pred[:, 0] + 1.0) & (pred[:, 3] > pred[:, 1] + 1.0)]
        if pred.size == 0:
            return []
        scores_all = pred[:, 4:5] * pred[:, 5:]
        conf = scores_all.max(axis=1)
        cls = scores_all.argmax(axis=1)
        keep = conf >= self.conf_threshold
        if self.vehicles_only:
            keep &= np.isin(cls, list(VEHICLE_CLASS_IDS))
        if not np.any(keep):
            return []
        boxes_xywh = []
        for x1, y1, x2, y2 in pred[keep, :4]:
            boxes_xywh.append([float(x1), float(y1), float(x2 - x1), float(y2 - y1)])
        scores = [float(v) for v in conf[keep]]
        idx = cv2.dnn.NMSBoxes(
            boxes_xywh, scores, self.conf_threshold, self.nms_threshold
        )
        out: list[Detection] = []
        classes = cls[keep]
        for i in np.array(idx).flatten():
            cid = int(classes[int(i)])
            x, y, bw, bh = boxes_xywh[int(i)]
            out.append(
                Detection(
                    t_s=t_s,
                    frame_index=frame_index,
                    label=COCO_NAMES[cid] if cid < len(COCO_NAMES) else str(cid),
                    confidence=float(scores[int(i)]),
                    bbox=(x, y, bw, bh),
                    source="yolox_s",
                )
            )
        return out


class MotionBlobDetector:
    """背景差分：找路面上新出现、随后静止的团块（抛洒物候选）。"""

    def __init__(self) -> None:
        import cv2

        self._bg = cv2.createBackgroundSubtractorMOG2(
            history=240, varThreshold=26, detectShadows=False
        )
        self.error = ""

    @property
    def available(self) -> bool:
        return True

    def reset(self) -> None:
        self._bg.clear()

    def detect(
        self,
        frame: np.ndarray,
        *,
        t_s: float,
        frame_index: int,
        roi: list[float],
        min_area_ratio: float,
        max_area_ratio: float,
    ) -> list[Detection]:
        import cv2

        h, w = frame.shape[:2]
        x1, y1, x2, y2 = (int(v * d) for v, d in zip(roi, (w, h, w, h), strict=True))
        x1, x2 = max(0, x1), min(w, x2)
        y1, y2 = max(0, y1), min(h, y2)
        if x2 <= x1 or y2 <= y1:
            return []
        mask = self._bg.apply(frame)
        mask = mask[y1:y2, x1:x2]
        kernel = np.ones((3, 3), np.uint8)
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel, iterations=1)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel, iterations=3)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        frame_area = float(w * h)
        out: list[Detection] = []
        for c in contours:
            area = float(cv2.contourArea(c))
            ratio = area / frame_area
            if ratio < min_area_ratio or ratio > max_area_ratio:
                continue
            bx, by, bw, bh = cv2.boundingRect(c)
            # 细长线条多为车道线/护栏边缘噪声，不当作面状抛洒物
            if bw <= 3 or bh <= 3:
                continue
            aspect = bw / max(bh, 1)
            if aspect > 8.0 or aspect < 0.12:
                continue
            out.append(
                Detection(
                    t_s=t_s,
                    frame_index=frame_index,
                    label="foreground",
                    confidence=min(1.0, 0.35 + ratio * 12.0),
                    bbox=(float(bx + x1), float(by + y1), float(bw), float(bh)),
                    source="mog2",
                )
            )
        return out


class WhiteBlobDetector:
    """固定机位路面白色抛洒物检测（纸箱/板材/塑料布）。

    为什么在背景差分之外再加一路：隧道/夜间画面的曝光变化会让 MOG2 把墙面
    整片判成前景，而真实抛洒物是**高亮、低饱和、横向扁平**的团块。这一路用
    HSV 阈值直接找"路面上的白/浅色面状物"，对隧道灯光再用位置与长宽比排除。
    """

    def __init__(self, threshold: int = 145, max_saturation: int = 75) -> None:
        self.threshold = int(threshold)
        self.max_saturation = int(max_saturation)

    @property
    def available(self) -> bool:
        return True

    def detect(
        self,
        frame: np.ndarray,
        *,
        t_s: float,
        frame_index: int,
        roi: list[float],
        min_area_ratio: float = 0.00025,
        max_area_ratio: float = 0.03,
    ) -> list[Detection]:
        import cv2

        h, w = frame.shape[:2]
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        v, s = hsv[..., 2], hsv[..., 1]
        mask = ((v > self.threshold) & (s < self.max_saturation)).astype(np.uint8) * 255
        x1, y1, x2, y2 = (int(val * dim) for val, dim in zip(roi, (w, h, w, h), strict=True))
        # 抛洒物在路面上：再收紧到画面下半部，排除隧道顶灯/天空
        y1 = max(y1, int(h * 0.40))
        x1, x2 = max(0, x1), min(w, x2)
        y1, y2 = max(0, y1), min(h, y2)
        if x2 <= x1 or y2 <= y1:
            return []
        sub = mask[y1:y2, x1:x2]
        sub = cv2.morphologyEx(sub, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        sub = cv2.morphologyEx(sub, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8), iterations=2)
        contours, _ = cv2.findContours(sub, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        frame_area = float(w * h)
        out: list[Detection] = []
        for c in contours:
            area = float(cv2.contourArea(c))
            ratio = area / frame_area
            if ratio < min_area_ratio or ratio > max_area_ratio:
                continue
            bx, by, bw, bh = cv2.boundingRect(c)
            if bw <= 5 or bh <= 4:
                continue
            aspect = bw / max(bh, 1)
            # 圆形高亮多为隧道灯/反光；抛洒物通常是扁平或块状
            if aspect < 1.25 or aspect > 9.0:
                continue
            out.append(
                Detection(
                    t_s=t_s,
                    frame_index=frame_index,
                    label="white_object",
                    confidence=min(1.0, 0.45 + ratio * 18.0),
                    bbox=(float(bx + x1), float(by + y1), float(bw), float(bh)),
                    source="white_blob",
                )
            )
        return out


class BrightBlobDetector:
    """夜间亮斑检测（车灯）。用于固定机位/车载逆行的方向与逼近线索。"""

    def __init__(self, threshold: int = 205) -> None:
        self.threshold = int(threshold)

    @property
    def available(self) -> bool:
        return True

    def detect(
        self,
        frame: np.ndarray,
        *,
        t_s: float,
        frame_index: int,
        roi: list[float],
        min_area_ratio: float = 0.00002,
        max_area_ratio: float = 0.03,
    ) -> list[Detection]:
        import cv2

        h, w = frame.shape[:2]
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        x1, y1, x2, y2 = (int(v * d) for v, d in zip(roi, (w, h, w, h), strict=True))
        x1, x2 = max(0, x1), min(w, x2)
        y1, y2 = max(0, y1), min(h, y2)
        if x2 <= x1 or y2 <= y1:
            return []
        sub = gray[y1:y2, x1:x2]
        _, mask = cv2.threshold(sub, self.threshold, 255, cv2.THRESH_BINARY)
        # 一对车灯/同一辆车的光晕合并成一个目标，避免把左右灯当成两辆车
        mask = cv2.dilate(mask, np.ones((9, 9), np.uint8), iterations=2)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        frame_area = float(w * h)
        out: list[Detection] = []
        for c in contours:
            area = float(cv2.contourArea(c))
            ratio = area / frame_area
            if ratio < min_area_ratio or ratio > max_area_ratio:
                continue
            bx, by, bw, bh = cv2.boundingRect(c)
            out.append(
                Detection(
                    t_s=t_s,
                    frame_index=frame_index,
                    label="headlight",
                    confidence=min(1.0, 0.4 + ratio * 40.0),
                    bbox=(float(bx + x1), float(by + y1), float(bw), float(bh)),
                    source="bright_blob",
                )
            )
        return out
