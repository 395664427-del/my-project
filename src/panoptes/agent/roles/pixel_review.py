"""Scoped pixel/audio/visual evidence reads for 043 T105.

Before/process/after neighborhoods are resolved as actual EvidenceRead objects with
real SourceFrameLocator validation. No historical dialogue or CoT is returned.
"""
from __future__ import annotations

from collections.abc import Mapping

from ...eval.investigation.review import EvidenceRead
from ...media.source_frames import SourceFrameLocator
from .artifact_review import ScopedEvidenceReader

_PHASES = ("before", "process", "after")


class PixelReviewReader(ScopedEvidenceReader):
    """Read actual visual/audio neighborhoods with boundary eligibility checks."""

    def read_before_process_after(
        self,
        neighborhoods: Mapping[str, list[str]],
        *,
        tenant_id: str,
        user_id: str,
        require_boundary_eligible: bool = True,
    ) -> dict[str, list[EvidenceRead]]:
        unknown = set(neighborhoods) - set(_PHASES)
        if unknown:
            raise ValueError("unknown boundary phase")
        result: dict[str, list[EvidenceRead]] = {}
        for phase in _PHASES:
            ids = neighborhoods.get(phase, [])
            reads = self.read_artifacts(ids, tenant_id=tenant_id, user_id=user_id)
            if len(reads) != len(set(ids)):
                result[phase] = []
                continue
            if require_boundary_eligible:
                eligible = True
                for read in reads:
                    content = read.content
                    raw_frames = content.get("source_frames") if isinstance(content, Mapping) else None
                    if not isinstance(raw_frames, (list, tuple)) or not raw_frames:
                        eligible = False
                        break
                    try:
                        frames = [SourceFrameLocator.model_validate(frame) for frame in raw_frames]
                    except Exception:
                        eligible = False
                        break
                    if any(not frame.boundary_eligible for frame in frames):
                        eligible = False
                        break
                if not eligible:
                    result[phase] = []
                    continue
            result[phase] = reads
        return result

    @staticmethod
    def neighborhoods_complete(neighborhoods: Mapping[str, list[EvidenceRead]]) -> bool:
        return all(neighborhoods.get(phase) for phase in _PHASES)


__all__ = ["PixelReviewReader"]
