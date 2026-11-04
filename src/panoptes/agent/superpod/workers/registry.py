"""worker 注册表：能力、成本档、延迟画像、确定性、健康与弃用。

注册表是"这次运行能做什么"的唯一来源：能力接口与降级判断都读它，
不允许在调用点写"如果有视觉模型就用"的隐藏分支。
"""

from __future__ import annotations

from .base import WorkerSpec
from .frame_verify import FrameVerifyWorker
from .index_reuse import IndexReuseWorker
from .l0 import L0Worker
from .measure import MeasureWorker
from .segment import SegmentWorker
from .tile import TileDetectWorker
from .window import WindowWorker

BUILTINS = {
    "perception.l0_scan": L0Worker,
    "index.reuse": IndexReuseWorker,
    "perception.segment_scan": SegmentWorker,
    "perception.tile_detect": TileDetectWorker,
    "vision.window_observe": WindowWorker,
    "vision.frame_verify": FrameVerifyWorker,
    "measure.geometry": MeasureWorker,
}


class WorkerRegistry:
    def __init__(self) -> None:
        self._workers: dict[str, object] = {}
        self._specs: dict[str, WorkerSpec] = {}

    def register(self, worker) -> None:
        spec = getattr(worker, "spec", None)
        if spec is None:
            raise ValueError("worker has no spec")
        if not spec.enabled:
            raise ValueError(f"worker {spec.worker_id} is deprecated/disabled (FR-019)")
        self._workers[spec.worker_id] = worker
        self._specs[spec.worker_id] = spec

    def get(self, worker_id: str, *, version: str | None = None):
        worker = self._workers.get(worker_id)
        if worker is None:
            raise KeyError(f"worker not registered: {worker_id}")
        if version and self._specs[worker_id].version != version:
            raise KeyError(f"worker version mismatch: {worker_id}@{version}")
        return worker

    def spec(self, worker_id: str) -> WorkerSpec:
        return self._specs[worker_id]

    def versions(self) -> dict[str, str]:
        return {worker_id: spec.version for worker_id, spec in sorted(self._specs.items())}

    def describe(self, *, vision_available: bool = False,
                 detector_available: bool = False) -> list[dict]:
        out = []
        for worker_id in sorted(self._specs):
            spec = self._specs[worker_id]
            health = spec.health
            if spec.kind == "vision" and not vision_available:
                health = "unavailable"
            row = spec.as_dict()
            row["health"] = health
            if spec.worker_id == "perception.segment_scan" and not detector_available:
                row["health"] = "degraded"
                row["note_zh"] = "未配置检测器：只输出活动分数"
                row["note_en"] = "No detector: activity scores only"
            out.append(row)
        return out


def default_registry() -> WorkerRegistry:
    registry = WorkerRegistry()
    for factory in BUILTINS.values():
        registry.register(factory())
    return registry
