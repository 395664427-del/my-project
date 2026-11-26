"""Long-media source identity and deterministic chunk planning (043 T116-T118).

This module does not decode media and never infers a measured duration from a
container hint.  ``injected_simulation`` exists for controlled mechanism tests; its
30--120 minute timeline is deliberately not a real-media performance result.
"""
from __future__ import annotations

import hashlib
import math
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..agent.session.reuse import canonical_fingerprint
from ..evidence.graph import Window

MIN_LONG_VIDEO_S = 30.0 * 60.0
MAX_LONG_VIDEO_S = 120.0 * 60.0
DEFAULT_CHUNK_S = 300.0
MAX_CHUNK_S = 15.0 * 60.0
_DURATION_ORIGINS = frozenset({"measured_decode", "injected_simulation"})


class LongVideoError(ValueError):
    """Stable, safe failure code; no source path or media payload is exposed."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def _content_hash(value: Any) -> str:
    text = str(value or "").strip().lower()
    if text.startswith("sha256:"):
        text = text.removeprefix("sha256:")
    if len(text) != 64 or any(character not in "0123456789abcdef" for character in text):
        raise LongVideoError("source_content_hash_invalid")
    return text


def sha256_file(path: str | Path, *, block_size: int = 1024 * 1024) -> str:
    """Hash actual source bytes in bounded blocks; filenames are never identities."""
    if block_size < 1:
        raise ValueError("block_size must be positive")
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        while block := handle.read(block_size):
            digest.update(block)
    return digest.hexdigest()


@dataclass(frozen=True)
class LongVideoSource:
    """One content-hash-bound source timeline of 30--120 minutes."""

    source_id: str
    content_hash: str
    duration_s: float
    timebase_id: str
    timebase_version: str
    duration_origin: str = "injected_simulation"

    def __post_init__(self) -> None:
        source_id = str(self.source_id or "").strip()
        timebase_id = str(self.timebase_id or "").strip()
        timebase_version = str(self.timebase_version or "").strip()
        if not source_id or "/" in source_id or "\\" in source_id:
            raise LongVideoError("source_id_invalid")
        if not timebase_id or not timebase_version:
            raise LongVideoError("source_timebase_invalid")
        try:
            duration = float(self.duration_s)
        except (TypeError, ValueError) as exc:
            raise LongVideoError("source_duration_invalid") from exc
        if not math.isfinite(duration) or not MIN_LONG_VIDEO_S <= duration <= MAX_LONG_VIDEO_S:
            raise LongVideoError("long_video_duration_out_of_scope")
        if self.duration_origin not in _DURATION_ORIGINS:
            raise LongVideoError("source_duration_origin_invalid")
        object.__setattr__(self, "source_id", source_id)
        object.__setattr__(self, "content_hash", _content_hash(self.content_hash))
        object.__setattr__(self, "duration_s", duration)
        object.__setattr__(self, "timebase_id", timebase_id)
        object.__setattr__(self, "timebase_version", timebase_version)

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> LongVideoSource:
        if not isinstance(value, Mapping):
            raise LongVideoError("source_invalid")
        try:
            return cls(**dict(value))
        except TypeError as exc:
            raise LongVideoError("source_invalid") from exc

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "content_hash": self.content_hash,
            "duration_s": self.duration_s,
            "timebase_id": self.timebase_id,
            "timebase_version": self.timebase_version,
            "duration_origin": self.duration_origin,
        }

    def window(self, start: float, end: float) -> Window:
        return Window(
            t_start=start,
            t_end=end,
            timebase_id=self.timebase_id,
            timebase_version=self.timebase_version,
        )

    def require_hash(self, actual_content_hash: str) -> None:
        if _content_hash(actual_content_hash) != self.content_hash:
            raise LongVideoError("source_hash_mismatch")

    @property
    def validation_gate(self) -> dict[str, Any]:
        """A BUILD result never doubles as the independent real-long-video Gate."""
        simulated = self.duration_origin == "injected_simulation"
        return {
            "status": "not_run",
            "reason_code": "real_long_media_evaluation_required",
            "duration_origin": self.duration_origin,
            "evidence_class": "mechanism_simulation" if simulated else "real_source_ready",
            "performance_claim": "not_established",
            "message": {
                "zh": (
                    "当前为注入时间线/分片机制证据；未运行真实30分钟媒体性能或质量验收。"
                    if simulated else
                    "来源已声明为实测解码；真实长视频质量与性能Gate仍需独立运行。"
                ),
                "en": (
                    "This is injected-timeline/chunk mechanism evidence; no real 30-minute "
                    "media performance or quality evaluation was run."
                    if simulated else
                    "The source declares measured decoding; the independent real-long-video "
                    "quality and performance Gate still has to be run."
                ),
            },
        }


@dataclass(frozen=True)
class MediaChunk:
    """A deterministic half-open source window; no frames are synthesized here."""

    chunk_id: str
    index: int
    source_id: str
    content_hash: str
    window: Window

    @property
    def t_start(self) -> float:
        return self.window.t_start

    @property
    def t_end(self) -> float:
        return self.window.t_end

    def to_dict(self) -> dict[str, Any]:
        return {
            "chunk_id": self.chunk_id,
            "index": self.index,
            "source_id": self.source_id,
            "content_hash": self.content_hash,
            "window": self.window.model_dump(mode="json"),
        }


def chunk_source(source: LongVideoSource, *, chunk_s: float = DEFAULT_CHUNK_S) -> tuple[MediaChunk, ...]:
    """Partition the entire declared timeline with no gaps or overlap."""
    try:
        size = float(chunk_s)
    except (TypeError, ValueError) as exc:
        raise LongVideoError("chunk_size_invalid") from exc
    if not math.isfinite(size) or not 0 < size <= MAX_CHUNK_S:
        raise LongVideoError("chunk_size_invalid")
    chunks = []
    count = int(math.ceil(source.duration_s / size))
    for index in range(count):
        start = index * size
        end = min(source.duration_s, (index + 1) * size)
        identity = {
            "source_id": source.source_id,
            "content_hash": source.content_hash,
            "timebase_id": source.timebase_id,
            "timebase_version": source.timebase_version,
            "index": index,
            "t_start": start,
            "t_end": end,
        }
        digest = hashlib.sha256(
            repr(sorted(identity.items())).encode("utf-8"),
        ).hexdigest()[:20]
        chunks.append(MediaChunk(
            chunk_id=f"chunk_{digest}",
            index=index,
            source_id=source.source_id,
            content_hash=source.content_hash,
            window=source.window(start, end),
        ))
    return tuple(chunks)


def source_fingerprint(
    source: LongVideoSource,
    **values: Any,
) -> dict[str, Any]:
    """Build T091's strict seven-item fingerprint from the actual source hash."""
    fingerprint = {
        "source_id": source.source_id,
        "content_hash": source.content_hash,
        "timebase_version": source.timebase_version,
        "index_version": "none",
        "criteria_version": "criteria@1",
        "model_profile_id": "local-deterministic@1",
        "tool_versions": {"legacy_tools": "unknown@1"},
        "prompt_version": "none@1",
        **values,
    }
    try:
        return canonical_fingerprint(fingerprint)
    except (TypeError, ValueError) as exc:
        raise LongVideoError("fingerprint_invalid") from exc


__all__ = [
    "DEFAULT_CHUNK_S",
    "MAX_CHUNK_S",
    "MAX_LONG_VIDEO_S",
    "MIN_LONG_VIDEO_S",
    "LongVideoError",
    "LongVideoSource",
    "MediaChunk",
    "chunk_source",
    "sha256_file",
    "source_fingerprint",
]
