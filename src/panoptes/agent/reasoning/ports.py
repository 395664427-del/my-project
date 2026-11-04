"""深推理的外部能力端口（012 plan.md §依赖方向）。

控制器只认这三个协议，不直接 import ffmpeg、数据库或模型客户端：

- `IndexPort`：分层时间索引与检索（读 `temporal_segments` / `index_records`）；
- `VisionPort`：对指定窗口抽帧并返回观察（真实实现走 `media.frames` + 网关）；
- `MemoryPort`：读写工作/情景/语义/负记忆（真实实现走 `evidence.memory`）。

这样单测可以注入确定性桩，而集成测试才付真实调用的成本。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable


@dataclass
class SegmentHit:
    """一个可定位的时间片段（来自分段索引或检索命中）。"""

    segment_id: str
    t_start: float
    t_end: float
    level: str = "segment"
    method: str = ""
    change_score: float = 0.0
    semantic: float = 0.0
    event_hit: float = 0.0
    motion: float = 0.0
    video_id: str = ""
    attributes: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "segment_id": self.segment_id,
            "video_id": self.video_id,
            "t_start": float(self.t_start),
            "t_end": float(self.t_end),
            "level": self.level,
            "method": self.method,
            "change_score": float(self.change_score),
        }


@dataclass
class FramePayload:
    """抽帧结果；`data_b64` 留给视觉调用，`path` 留给证据引用。"""

    t_s: float
    path: str = ""
    data_b64: str = ""


@dataclass
class VisionResult:
    ok: bool
    text: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    amount: float | None = None
    truncated: bool = False
    error: str = ""


@dataclass
class Interpretation:
    """模型对已收集证据的结构化解读；不是新证据，不能替代 Observation。"""

    ok: bool
    answer_zh: str = ""
    answer_en: str = ""
    time_s: float | None = None
    time_error_s: float | None = None
    count_value: int | None = None
    count_range: list[int] | None = None
    count_unit_zh: str = ""
    count_unit_en: str = ""
    chain: list[dict] = field(default_factory=list)
    premise_status: str = "unknown"  # holds | refuted | unknown
    refutation_zh: str = ""
    refutation_en: str = ""
    insufficient_reason_zh: str = ""
    insufficient_reason_en: str = ""
    confidence: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    amount: float | None = None
    error: str = ""

    def as_dict(self) -> dict:
        return {
            "ok": self.ok,
            "answer": {"zh": self.answer_zh, "en": self.answer_en},
            "time_s": self.time_s,
            "time_error_s": self.time_error_s,
            "count_value": self.count_value,
            "count_range": self.count_range,
            "chain": self.chain,
            "premise_status": self.premise_status,
            "refutation": {"zh": self.refutation_zh, "en": self.refutation_en},
            "insufficient_reason": {
                "zh": self.insufficient_reason_zh, "en": self.insufficient_reason_en},
            "confidence": self.confidence,
        }


@runtime_checkable
class IndexPort(Protocol):
    def segments(self, *, video_id: str, start_s: float = 0.0,
                 end_s: float | None = None, level: str = "",
                 limit: int = 200) -> list[dict]: ...

    def search(self, *, video_id: str, query: str, top_k: int = 10,
               time_range: dict | None = None) -> list[dict]: ...

    def index_status(self, *, video_id: str) -> dict: ...


@runtime_checkable
class VisionPort(Protocol):
    def extract(self, *, video_id: str, t_start: float, t_end: float,
                max_frames: int) -> list[FramePayload]: ...

    def observe(self, *, frames: list[FramePayload], question: str,
                system_note: str = "") -> VisionResult: ...

    def tool_evidence(self, *, video_id: str, t_start: float, t_end: float,
                      kind: str = "zoom", max_frames: int = 10): ...


@runtime_checkable
class MemoryPort(Protocol):
    def recall(self, *, video_id: str, question: str, time_range: dict | None = None,
               limit: int = 20) -> list[dict]: ...

    def record(self, records: list[dict]) -> None: ...

    def negative_findings(self, *, video_id: str, subject: str = "",
                          time_range: dict | None = None,
                          limit: int = 20) -> list[dict]: ...


@runtime_checkable
class InterpreterPort(Protocol):
    """把“问题 + 已收集证据”解读成结构化结论；失败必须返回 `ok=False`。"""

    def interpret(self, *, question: str, question_type: str,
                  observations: list[dict], coverage: dict,
                  lang: str = "zh") -> Interpretation: ...


class NullInterpreter:
    """没有解读能力时如实失败；调用方降级为“只列观察，不下结论”。"""

    def interpret(self, *, question: str, question_type: str,
                  observations: list[dict], coverage: dict,
                  lang: str = "zh") -> Interpretation:
        return Interpretation(ok=False, error="interpreter_unavailable")


class NullIndex:
    """没有索引时的显式空实现：`index_status` 必须说明“未建”，不能冒充“无命中”。"""

    version = "none"

    def segments(self, *, video_id: str, start_s: float = 0.0,
                 end_s: float | None = None, level: str = "",
                 limit: int = 200) -> list[dict]:
        return []

    def search(self, *, video_id: str, query: str, top_k: int = 10,
               time_range: dict | None = None) -> list[dict]:
        return []

    def index_status(self, *, video_id: str) -> dict:
        return {"status": "missing", "version": "none", "segments": 0,
                "note": "index_not_built"}


class NullMemory:
    """空记忆：追问时如实返回“没有可复用证据”，由控制器重新取证。"""

    def recall(self, *, video_id: str, question: str, time_range: dict | None = None,
               limit: int = 20) -> list[dict]:
        return []

    def record(self, records: list[dict]) -> None:
        return None

    def negative_findings(self, *, video_id: str, subject: str = "",
                          time_range: dict | None = None,
                          limit: int = 20) -> list[dict]:
        return []


class NullVision:
    """没有视觉能力时返回 `vision_unavailable`，不返回空字符串冒充“没看到”。"""

    def extract(self, *, video_id: str, t_start: float, t_end: float,
                max_frames: int) -> list[FramePayload]:
        return []

    def observe(self, *, frames: list[FramePayload], question: str,
                system_note: str = "") -> VisionResult:
        return VisionResult(ok=False, error="vision_unavailable")


def as_vision_result(value: Any) -> VisionResult:
    """把外部客户端的返回统一成 `VisionResult`（容错但不掩盖失败）。"""
    if isinstance(value, VisionResult):
        return value
    if value is None:
        return VisionResult(ok=False, error="model_error")
    return VisionResult(
        ok=bool(getattr(value, "ok", False)),
        text=str(getattr(value, "text", "") or ""),
        input_tokens=int(getattr(value, "input_tokens", 0) or 0),
        output_tokens=int(getattr(value, "output_tokens", 0) or 0),
        amount=float(getattr(value, "amount", 0.0) or 0.0),
        truncated=bool(getattr(value, "truncated", False)),
        error=str(getattr(value, "error", "") or ""),
    )
