"""Declarative scene-evidence policy type; no executor branches."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ScenePolicy:
    domain: str
    tools: tuple[str, ...]
    prefer: str
    max_window_s: float
    default_window_s: float
    note_zh: str
    note_en: str
    pose_reason: str = ""

    def as_dict(self) -> dict:
        return {
            "domain": self.domain,
            "tools": list(self.tools),
            "prefer": self.prefer,
            "max_window_s": self.max_window_s,
            "default_window_s": self.default_window_s,
            "pose_reason": self.pose_reason,
            "note_zh": self.note_zh,
            "note_en": self.note_en,
        }


__all__ = ["ScenePolicy"]
