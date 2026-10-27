"""Time claims bound to real observations, never decoder estimates alone."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass

from .models import localized


@dataclass(frozen=True)
class TimeAssertion:
    video_id: str
    granularity: str
    binding_method: str
    evidence_ids: tuple[str, ...]
    value_s: float | None = None
    start_s: float | None = None
    end_s: float | None = None
    error_s: float | None = None
    assertion_id: str = ""
    notes: dict | None = None

    def __post_init__(self) -> None:
        if not self.video_id or not self.evidence_ids:
            raise ValueError("time assertion requires video and evidence")
        if (self.value_s is None) == (self.start_s is None):
            raise ValueError("exactly one of value_s and range is required")
        if self.start_s is not None:
            if self.end_s is None or self.end_s <= self.start_s or self.start_s < 0:
                raise ValueError("invalid time assertion interval")
            if self.binding_method in ("bracketed_frames", "index_interval") and self.end_s <= self.start_s:
                raise ValueError("bracketed assertion requires an interval")
        if self.value_s is not None and self.value_s < 0:
            raise ValueError("negative time assertion")
        if self.binding_method in ("bracketed_frames", "index_interval") and self.value_s is not None:
            raise ValueError("interval binding cannot publish an exact value")
        if not self.assertion_id:
            seed = f"{self.video_id}:{self.value_s}:{self.start_s}:{self.end_s}:{self.evidence_ids}"
            object.__setattr__(self, "assertion_id", "time_" + hashlib.sha1(seed.encode()).hexdigest()[:16])

    @classmethod
    def bracketed(cls, *, video_id: str, start_s: float, end_s: float,
                  evidence_ids: list[str]) -> "TimeAssertion":
        return cls(video_id=video_id, start_s=float(start_s), end_s=float(end_s),
                   granularity="interval", binding_method="bracketed_frames",
                   error_s=(float(end_s) - float(start_s)) / 2,
                   evidence_ids=tuple(evidence_ids),
                   notes=localized("时刻只能定位到已观察帧之间", "Time is bounded by observed frames"))

    @classmethod
    def observed(cls, *, video_id: str, value_s: float, evidence_ids: list[str],
                 frame_interval_s: float) -> "TimeAssertion":
        if frame_interval_s <= 0:
            raise ValueError("frame interval must be positive")
        return cls(video_id=video_id, value_s=float(value_s), granularity="frame",
                   binding_method="observed_frame", error_s=float(frame_interval_s) / 2,
                   evidence_ids=tuple(evidence_ids),
                   notes=localized("时刻来自解码帧时间戳", "Time comes from a decoded frame timestamp"))

    def as_dict(self) -> dict:
        data = {
            "assertion_id": self.assertion_id, "video_id": self.video_id,
            "granularity": self.granularity, "error_s": self.error_s,
            "binding_method": self.binding_method,
            "evidence_ids": list(self.evidence_ids),
            "notes": self.notes or localized("时间断言已绑定证据", "Time assertion is evidence-bound"),
        }
        if self.value_s is not None:
            data["value_s"] = self.value_s
        else:
            data["range"] = {"start_s": self.start_s, "end_s": self.end_s}
        return data
