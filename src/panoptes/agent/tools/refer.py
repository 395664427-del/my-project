"""045 T012: Open-vocabulary and reference-crop referring tool (`refer_window` / `refer_object`).

Produces schema-valid `ReferringTargetResult` (`specs/045-dynamic-visual-harness/contracts/wing-a-primitives.schema.json`)
and projects `Observation(observation_type="detection")` into the `EvidenceGraph`.
"""
from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime
from typing import Any, Mapping, Sequence

from panoptes.evidence.graph import (
    LocalizedText,
    MethodRef,
    Observation,
    ObservationPayload,
    ObservationValidity,
    ObservedInstant,
    Reason,
    ROI,
    Window,
)
from panoptes.providers.open_referring import OpenReferringProvider


def refer_window(
    frames: Sequence[tuple[float, Any]],
    *,
    query: str = "",
    reference_crop: Mapping[str, Any] | None = None,
    source_id: str = "unknown",
    start_s: float | None = None,
    end_s: float | None = None,
    provider: OpenReferringProvider | None = None,
    min_confidence: float = 0.25,
) -> dict[str, Any]:
    """Ground a natural-language phrase or reference crop across sampled window frames."""
    expr = str(query or "").strip()
    query_mode = "reference_crop" if reference_crop is not None else "text_phrase"
    active_provider = provider or OpenReferringProvider(min_confidence=min_confidence)
    timestamps = [float(item[0]) for item in frames] if frames else []
    t0 = float(start_s) if start_s is not None else (min(timestamps) if timestamps else 0.0)
    t1 = float(end_s) if end_s is not None else (max(timestamps) + 1e-6 if timestamps else max(0.25, t0 + 1.0))
    if t1 <= t0:
        t1 = t0 + 0.25

    located = active_provider.locate(
        frames=frames,
        query_mode=query_mode,
        text_query=expr if query_mode == "text_phrase" else None,
        reference_crop=reference_crop,
    )
    if not located.get("available"):
        gap = located.get("capability_gap") or {
            "code": "referring_expression_unavailable",
            "zh": "开放词汇或参考图指称模型未启用或权重缺失；禁止用 COCO 闭集类别近似替猜。",
            "en": "Open-vocabulary or reference-crop referring model is disabled or missing weights; closed-set COCO substitution is prohibited.",
        }
        semantics = {
            "detection_count": None,
            "unique_track_count": None,
            "candidate_entity_count": None,
            "unique_entity_count": None,
            "entity_count": None,
            "detections_are_not_entities": True,
        }
        return {
            "capability_id": "refer_window",
            "query_mode": query_mode,
            "text_query": expr if query_mode == "text_phrase" else None,
            "reference_crop": dict(reference_crop) if reference_crop is not None else None,
            "provider_identity": None,
            "status": "capability_gap",
            "open_referring_resolved": False,
            "capability_gap": gap,
            "candidates": [],
            "available": False,
            "error": gap["code"],
            "reason_code": gap["code"],
            "window": {"t_start": round(t0, 3), "t_end": round(t1, 3)},
            **semantics,
            "count_semantics": semantics,
        }

    raw_candidates = list(located.get("raw_candidates") or ())
    candidates: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_candidates):
        t_val = float(item.get("t_s", item.get("timestamp_s", t0)))
        bbox_px = [float(v) for v in (item.get("bbox_pixel_xywh") or item.get("bbox_xywh") or [0.0, 0.0, 32.0, 32.0])[:4]]
        bbox_norm = [float(v) for v in (item.get("bbox_norm_xyxy") or [0.0, 0.0, 0.1, 0.1])[:4]]
        candidates.append({
            "candidate_id": str(item.get("candidate_id") or f"refc_{idx:03d}"),
            "t_s": round(t_val, 3),
            "source_frame_ref": dict(item.get("source_frame_ref") or {"source_id": str(source_id), "presentation_index": idx}),
            "bbox_pixel_xywh": bbox_px,
            "bbox_norm_xyxy": bbox_norm,
            "confidence": round(min(1.0, max(0.0, float(item.get("confidence", 0.5)))), 4),
            "calibrated": False,
            "matched_phrase": str(item.get("matched_phrase") or item.get("matched_expression") or expr),
            "track_id": str(item.get("track_id") or f"trk_ref_{idx}"),
            "open_referring_resolved": True,
            "identity_claim_prohibited": True,
        })

    track_ids = sorted({str(c["track_id"]) for c in candidates if c.get("track_id")})
    semantics = {
        "detection_count": len(candidates),
        "unique_track_count": len(track_ids),
        "candidate_entity_count": len(track_ids),
        "unique_entity_count": None,
        "entity_count": None,
        "detections_are_not_entities": True,
    }
    return {
        "capability_id": "refer_window",
        "query_mode": query_mode,
        "text_query": expr if query_mode == "text_phrase" else None,
        "reference_crop": dict(reference_crop) if reference_crop is not None else None,
        "provider_identity": located.get("provider_identity"),
        "status": str(located.get("status") or ("matched" if candidates else "no_confident_match")),
        "open_referring_resolved": True,
        "capability_gap": None,
        "candidates": candidates,
        "available": True,
        "window": {"t_start": round(t0, 3), "t_end": round(t1, 3)},
        **semantics,
        "count_semantics": semantics,
    }


refer_object = refer_window


def project_referring_observation(
    result: Mapping[str, Any],
    *,
    investigation_id: str,
    tenant_id: str,
    user_id: str,
    source_id: str,
    timebase_id: str = "tb_legacy_video",
    timebase_version: str = "legacy",
    observation_id: str = "",
    tool_invocation_id: str = "",
) -> Observation:
    """Project a ReferringTargetResult into an EvidenceGraph Observation (`observation_type='detection'`)."""
    obs_id = observation_id or f"obs_ref_{uuid.uuid4().hex[:16]}"
    call_id = tool_invocation_id or f"call_ref_{uuid.uuid4().hex[:16]}"
    raw_win = result.get("window") or {"t_start": 0.0, "t_end": 1.0}
    t_start = float(raw_win.get("t_start", 0.0) if isinstance(raw_win, Mapping) else raw_win[0])
    t_end = float(raw_win.get("t_end", t_start + 1.0) if isinstance(raw_win, Mapping) else raw_win[-1])
    if t_end <= t_start:
        t_end = t_start + 0.25

    candidates = list(result.get("candidates") or ())
    stamps = sorted({float(c.get("t_s", t_start)) for c in candidates}) or [t_start]
    instants = [
        ObservedInstant(t=t, frame_no=idx, observation_id=obs_id, source_frame=None)
        for idx, t in enumerate(stamps)
    ]
    succeeded = bool(result.get("available"))
    gap_code = str((result.get("capability_gap") or {}).get("code") or "referring_expression_unavailable")
    query = str(result.get("text_query") or "reference_crop")
    track_ids = [str(c.get("track_id")) for c in candidates if str(c.get("track_id") or "").strip()]
    prov = result.get("provider_identity") or {}
    return Observation(
        observation_id=obs_id,
        investigation_id=investigation_id,
        tenant_id=tenant_id,
        user_id=user_id,
        tool_invocation_id=call_id,
        source_id=source_id,
        timebase_id=timebase_id,
        window=Window(
            t_start=t_start,
            t_end=t_end,
            timebase_id=timebase_id,
            timebase_version=timebase_version,
        ),
        timestamps=instants,
        roi=ROI(
            kind="full_frame",
            coordinate_space="not_applicable",
            target_tracklet_ids=list(dict.fromkeys(track_ids)),
        ),
        modality="visual",
        observation_type="detection",
        method=MethodRef(
            capability_id="refer_window",
            capability_version="1.0.0",
            provider_id=str(prov.get("provider_id") or "panoptes.open_referring"),
            provider_version=str(prov.get("weight_version") or "1.0.0"),
            parameters_hash="sha256:" + hashlib.sha256(query.encode("utf-8")).hexdigest(),
        ),
        payload=ObservationPayload(
            summary=Reason(
                code="open_referring_succeeded" if succeeded else gap_code,
                text=LocalizedText(
                    zh=(
                        f"开放指称「{query}」定位到 {len(candidates)} 个候选框"
                        if succeeded
                        else f"开放指称「{query}」不可用（{gap_code}）"
                    ),
                    en=(
                        f"Open referring '{query}' grounded {len(candidates)} candidate boxes"
                        if succeeded
                        else f"Open referring '{query}' unavailable ({gap_code})"
                    ),
                ),
            ),
            quotes=[],
            fields={
                "tool": "refer_window",
                "query_mode": result.get("query_mode"),
                "text_query": result.get("text_query"),
                "status": result.get("status"),
                "candidates": candidates,
                "capability_gap": result.get("capability_gap"),
                "count_semantics": result.get("count_semantics"),
            },
        ),
        raw_artifact_refs=[],
        content_hash=hashlib.sha256(f"{source_id}:{query}:{t_start}:{t_end}".encode("utf-8")).hexdigest(),
        validity=ObservationValidity(
            state="valid" if succeeded else "invalid",
            reason_code=None if succeeded else gap_code,
        ),
        semantic_status="not_applicable",
        created_at=datetime.now(UTC),
    )


__all__ = ["project_referring_observation", "refer_object", "refer_window"]
