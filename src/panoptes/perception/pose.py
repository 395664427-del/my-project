"""可选姿态适配（RTMPose/RTMW ONNX，Apache-2.0）。

姿态不是 v1 的必需路径：倒地判定先用框长宽比塌缩 + 高度下降的确定性线索。
有姿态模型时，这里提供**可插拔**的关键点输出；模型缺失/许可不允许时
`available=False`，调用方继续用框线索，不阻断分析。

边界：不引入 torch/mmpose；只接受 ONNX 与 COCO-17 关键点约定。
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .manifest import find_available, resolve_asset
from .types import ModelEntry, ModelManifest


@dataclass
class PoseResult:
    keypoints: list[tuple[float, float, float]]
    """COCO-17 `(x, y, score)`，源视频像素。"""
    torso_angle_deg: float | None = None
    """肩—髋连线相对竖直方向的角度；接近 90° 可辅助倒地判断。"""


class PoseEstimator:
    def __init__(self, entry: ModelEntry | None) -> None:
        self.entry = entry
        self.available = False
        self.notes: list[str] = []
        self._session = None
        if entry is None:
            self.notes.append("清单中没有可用的姿态模型（可选能力，不影响框线索）")
            return
        try:
            import onnxruntime as ort

            self._session = ort.InferenceSession(
                str(resolve_asset(entry.path)), providers=["CPUExecutionProvider"]
            )
            self.available = True
        except Exception as exc:  # noqa: BLE001
            self.notes.append(f"姿态模型加载失败：{type(exc).__name__}（继续用框线索）")

    def estimate(self, frame, bbox) -> PoseResult | None:
        """返回关键点；本次 v1 未内置 top-down 预处理时不猜测姿态。"""
        if not self.available or self._session is None:
            return None
        # 模型特定的预处理/后处理未在本版本实现：明确返回 None，而不是伪造关键点。
        return None


def build(manifest: ModelManifest | None) -> PoseEstimator:
    entry = find_available(manifest, "pose") if manifest is not None else None
    return PoseEstimator(entry)


def torso_angle(keypoints: list[tuple[float, float, float]]) -> float | None:
    """肩(5,6) 中点与髋(11,12) 中点的连线角；缺关键点返回 None。"""
    if len(keypoints) < 13:
        return None
    needed = [5, 6, 11, 12]
    if any(keypoints[i][2] <= 0.1 for i in needed):
        return None
    sx = (keypoints[5][0] + keypoints[6][0]) / 2.0
    sy = (keypoints[5][1] + keypoints[6][1]) / 2.0
    hx = (keypoints[11][0] + keypoints[12][0]) / 2.0
    hy = (keypoints[11][1] + keypoints[12][1]) / 2.0
    if abs(hy - sy) + abs(hx - sx) < 1e-6:
        return None
    return float(np.degrees(np.arctan2(abs(hx - sx), abs(hy - sy))))
