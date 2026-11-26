"""worker 协议：结果形状、错误分类、版本与确定性声明。

`WorkerResult` 的字段与 `contracts/worker-result.schema.json` 同形；这里统一构造，
避免每个 worker 自己拼字典（拼错一个字段就会在收尾校验时才炸）。
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import numpy as np

from ....platform.db import now_iso
from ..contracts import WorkerResult


@dataclass(frozen=True)
class WorkerSpec:
    worker_id: str
    version: str
    kind: str
    deterministic: bool
    inputs: tuple[str, ...]
    outputs: tuple[str, ...]
    cost_tier: str
    latency_p50_ms: int | None = None
    latency_p95_ms: int | None = None
    health: str = "ok"
    enabled: bool = True

    def as_dict(self) -> dict:
        return {
            "worker_id": self.worker_id, "version": self.version, "kind": self.kind,
            "deterministic": self.deterministic, "inputs": list(self.inputs),
            "outputs": list(self.outputs), "cost_tier": self.cost_tier,
            "latency_p50_ms": self.latency_p50_ms, "latency_p95_ms": self.latency_p95_ms,
            "health": self.health, "enabled": self.enabled,
        }


@dataclass
class WorkerContext:
    run_id: str
    media_path: str
    duration_s: float
    fps: float
    width: int
    height: int
    camera_id: str = "default"
    lang: str = "zh"
    pack_id: str = "generic"
    prompts: dict = field(default_factory=dict)
    media_digest: str = ""
    vision: Callable[..., dict] | None = None
    detector: Callable[..., list] | None = None
    raster: Any = None
    cache: Any = None
    call_log: str | Path | None = None
    cancel_event: threading.Event | None = None
    index_manifest: dict | None = None
    result_index: dict[str, dict] = field(default_factory=dict)

    def cancelled(self) -> bool:
        return bool(self.cancel_event and self.cancel_event.is_set())


def _zero_cost(*, calls: int = 0, frames: int | None = None, duration_ms: int = 0) -> dict:
    return {"calls": calls, "input_tokens": None, "output_tokens": None, "frames": frames,
            "duration_ms": duration_ms, "amount": 0.0, "amount_status": "exact"}


def build_result(ctx: WorkerContext, node, spec: WorkerSpec, *, status: str = "ok",
                 started_at: str | None = None, finished_at: str | None = None,
                 scope: dict | None = None, cost: dict | None = None,
                 notes_zh: str = "", notes_en: str = "", **fields) -> dict:
    """构造并校验一条 WorkerResult；校验失败会立即抛错（不写坏产物）。"""
    started = started_at or now_iso()
    finished = finished_at or now_iso()
    payload: dict[str, Any] = {
        "schema_version": 1,
        "result_id": f"res_{node.node_id.replace(':', '_').replace('.', '_')}",
        "run_id": ctx.run_id,
        "node_id": node.node_id,
        "worker_id": spec.worker_id,
        "worker_version": spec.version,
        "worker_kind": spec.kind,
        "status": status,
        "scope": dict(scope or node.scope),
        "camera_id": ctx.camera_id,
        "entities": [], "measurement": None, "model_quotes": [], "confidence": None,
        "observations": [], "claims": [], "cache": None,
        "cost": cost or _zero_cost(),
        "notes_zh": notes_zh or None, "notes_en": notes_en or None,
        "started_at": started, "finished_at": finished,
        "deterministic": spec.deterministic,
        "prompt_version": None, "source_frames": [], "created_at": finished,
    }
    payload.update(fields)
    # `Entity.class` 是别名；不用 by_alias 会让内存结果与 results.jsonl 的字段名
    # 不一致（合并阶段读不到 class，所有目标都变成 "object"）。
    return WorkerResult.model_validate(payload).model_dump(
        mode="json", exclude_none=True, by_alias=True)


def frame_diff_scores(frames: list[np.ndarray]) -> list[float]:
    """相邻帧的平均绝对差（灰度、缩到 64×36）；确定性且零模型调用。"""
    if len(frames) < 2:
        return []
    small = []
    for frame in frames:
        if frame.ndim == 3:
            frame = frame.mean(axis=2)
        h, w = frame.shape[:2]
        step_y, step_x = max(1, h // 36), max(1, w // 64)
        small.append(frame[::step_y, ::step_x].astype(np.float32))
    scores: list[float] = []
    for prev, cur in zip(small, small[1:], strict=False):
        if prev.shape != cur.shape:
            continue
        scores.append(float(np.mean(np.abs(cur - prev))) / 255.0)
    return [round(value, 5) for value in scores]


def change_points(scores: list[float], *, offset_s: float = 0.0, fps: float = 1.0) -> list[dict]:
    """超过均值 +2σ 的相邻帧变化（确定性阈值，不是模型判断）。"""
    if len(scores) < 3:
        return []
    values = np.asarray(scores, dtype=np.float32)
    threshold = float(values.mean() + 2.0 * values.std())
    return [{"t": round(offset_s + (idx + 1) / max(fps, 1e-6), 3), "score": round(float(value), 5)}
            for idx, value in enumerate(values) if float(value) >= threshold and value > 0]


def activity_summary(scores: list[float]) -> dict:
    if not scores:
        return {"mean": 0.0, "peak": 0.0, "peak_index": -1}
    peak = max(scores)
    return {"mean": round(float(np.mean(scores)), 5), "peak": round(float(peak), 5),
            "peak_index": scores.index(peak)}


def now_pair() -> tuple[str, str]:
    return now_iso(), now_iso()


def elapsed_ms(started_monotonic: float) -> int:
    return int(round((time.monotonic() - started_monotonic) * 1000))
