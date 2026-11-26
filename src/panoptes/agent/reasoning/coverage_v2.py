"""Coverage v2 derived from unique decoded frame timestamps."""
from __future__ import annotations

from ...platform.db import now_iso
from .coverage import gaps, normalize_ranges
from .models import localized


def build_coverage_v2(*, video_id: str, duration_s: float, frame_times: list[float],
                      index_ranges: list[dict] | None = None, index_version: str = "none",
                      sufficient: bool = False, failed_decode: bool = False,
                      observed_ranges: list[dict] | None = None) -> dict:
    times = sorted({max(0.0, min(float(duration_s), float(value))) for value in frame_times})
    fine_ranges: list[dict] = []
    if times:
        fine_ranges = [dict(item, mode="fine") for item in (observed_ranges or [])]
        if not fine_ranges:
            fine_ranges.append({"start_s": times[0], "end_s": min(float(duration_s), times[-1] + 0.001),
                                "mode": "fine"})
    index = normalize_ranges(
        [dict(item, mode="index_only") for item in (index_ranges or [])], duration_s=duration_s)
    combined = normalize_ranges(fine_ranges + index, duration_s=duration_s)
    ranges = []
    for item in combined:
        mode = item["mode"]
        start, end = float(item["start_s"]), float(item["end_s"])
        selected = [value for value in times if start - 0.001 <= value <= end + 0.001] if mode == "fine" else []
        span = max(0.001, selected[-1] - selected[0]) if len(selected) > 1 else 0.0
        intervals = [b - a for a, b in zip(selected, selected[1:], strict=False)]
        ranges.append({
            "video_id": video_id, "start_s": start, "end_s": end, "mode": mode,
            "frame_count": len(selected), "unique_frame_count": len(selected),
            "effective_fps": round((len(selected) - 1) / span, 6) if span else (1.0 if selected else 0.0),
            "max_gap_s": round(max(intervals), 6) if intervals else (0.0 if selected else None),
            "method": "decoded_frames" if selected else "segment_index",
            "index_version": index_version,
        })
    missing = gaps(0.0, duration_s, combined)
    for item in missing:
        ranges.append({"video_id": video_id, "start_s": item["start_s"], "end_s": item["end_s"],
                       "mode": "unscanned", "frame_count": 0, "unique_frame_count": 0,
                       "effective_fps": 0.0, "max_gap_s": None, "method": "none", "index_version": ""})
    ranges.sort(key=lambda row: (row["start_s"], row["mode"]))
    fully_fine = bool(times) and not missing and all(row["mode"] == "fine" for row in ranges)
    max_gap = max((row["max_gap_s"] or 0 for row in ranges if row["mode"] == "fine"), default=0)
    negation = fully_fine and max_gap <= 2.0 and not failed_decode
    reason = "eligible" if negation else "sampling_gap" if fully_fine else "insufficient_fine_coverage"
    return {
        "schema_version": "reasoning.coverage@2",
        "scope": {"video_ids": [video_id], "time": {"start_s": 0.0, "end_s": float(duration_s),
                  "alignment": "exact" if times else "unknown", "error_s": None}},
        "ranges": ranges,
        "gaps": [{"video_id": video_id, "start_s": row["start_s"], "end_s": row["end_s"],
                  "reason": "decode_failed" if failed_decode else "not_observed"} for row in missing],
        "index_versions": [index_version or "none"],
        "evidence_status": "sufficient" if sufficient else "insufficient",
        "negation_eligible": negation, "negation_reason": reason,
        "notes": localized("覆盖率由实际解码帧计算，不代表语义完备。", "Coverage uses decoded frames and does not imply semantic completeness."),
        "created_at": now_iso(),
    }
