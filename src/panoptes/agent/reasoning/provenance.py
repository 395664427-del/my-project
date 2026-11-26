"""Serializable provenance for trace v2; separate from legacy Observation storage."""
from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import quote

from .costs import ModelCallRecord


@dataclass(frozen=True)
class FrameRef:
    frame_id: str
    time_s: float
    stream_url: str
    frame_url: str | None

    @classmethod
    def create(cls, *, video_id: str, time_s: float, frame_id: str) -> "FrameRef":
        encoded = quote(video_id, safe="")
        return cls(frame_id=frame_id, time_s=float(time_s),
                   stream_url=f"/api/videos/{encoded}/stream#t={float(time_s):g}",
                   frame_url=f"/api/videos/{encoded}/frames/{float(time_s):g}")

    def as_dict(self) -> dict:
        return {"frame_id": self.frame_id, "time_s": self.time_s,
                "stream_url": self.stream_url, "frame_url": self.frame_url}


@dataclass(frozen=True)
class ObservationProvenance:
    observation_id: str
    task_id: str
    candidate_id: str | None
    observation_kind: str
    model_call_id: str | None
    corroboration_group: str
    frame_refs: tuple[FrameRef, ...]
    content: dict
    confidence: float = 0.0
    source_type: str = "model"
    raw_quote: str = ""

    def as_dict(self) -> dict:
        data = {
            "observation_id": self.observation_id, "task_id": self.task_id,
            "candidate_id": self.candidate_id, "source_type": self.source_type,
            "observation_kind": self.observation_kind, "model_call_id": self.model_call_id,
            "corroboration_group": self.corroboration_group,
            "frame_refs": [item.as_dict() for item in self.frame_refs],
            "content": self.content, "confidence": self.confidence,
        }
        if self.raw_quote:
            data["raw_quote"] = self.raw_quote
        return data


@dataclass
class CallProvenance:
    call: ModelCallRecord
    observations: list[ObservationProvenance] = field(default_factory=list)
