"""045 T022: Promptable pixel mask segmentation & contour distance tool (`segment_mask`).

Produces schema-valid `InstanceMaskResult` (`specs/045-dynamic-visual-harness/contracts/wing-a-primitives.schema.json`)
and projects `Observation` + `Measurement(quantity="gap", unit="px")`.
"""
from __future__ import annotations

import hashlib
import math
import uuid
from datetime import UTC, datetime
from typing import Any, Mapping, Sequence

from panoptes.evidence.graph import (
    LocalizedText,
    Measurement,
    MeasurementTarget,
    MeasurementValue,
    MethodRef,
    Observation,
    ObservationPayload,
    ObservationValidity,
    ObservedInstant,
    Reason,
    ROI,
    Window,
)
from panoptes.providers.open_mask import MASK_LIMITATIONS, OpenMaskProvider


def _polygon_gap_px(poly_a: Sequence[Sequence[float]], poly_b: Sequence[Sequence[float]], *, w: float = 640.0, h: float = 360.0) -> float:
    best = float("inf")
    for pa in poly_a:
        for pb in poly_b:
            dx = (float(pa[0]) - float(pb[0])) * (w if max(abs(float(pa[0])), abs(float(pb[0]))) <= 1.0 else 1.0)
            dy = (float(pa[1]) - float(pb[1])) * (h if max(abs(float(pa[1])), abs(float(pb[1]))) <= 1.0 else 1.0)
            dist = math.hypot(dx, dy)
            if dist < best:
                best = dist
    return round(best, 2) if math.isfinite(best) else 0.0


def segment_mask(
    frame: Any,
    *,
    timestamp_s: float = 0.0,
    prompts: Sequence[Mapping[str, Any]] | None = None,
    source_id: str = "v_1",
    provider: OpenMaskProvider | None = None,
) -> dict[str, Any]:
    """Segment prompted regions/tracklets and return schema-valid `InstanceMaskResult`."""
    active_provider = provider or OpenMaskProvider()
    if not active_provider.available:
        gap = {
            "code": "mask_provider_unavailable",
            "zh": "精细掩码分割 Provider 不可用；仅靠 2D 矩形框重叠不能判定物理接触。",
            "en": "Fine mask segmentation provider is unavailable; 2D bbox overlap cannot confirm physical contact.",
        }
        return {
            "capability_id": "segment_mask",
            "backend": active_provider.backend,
            "frames": [],
            "degenerate_ratio": 1.0,
            "validity": "invalid",
            "invalid_reason_code": "instance_mask_unavailable",
            "limitations": list(MASK_LIMITATIONS),
            "available": False,
            "status": "unavailable",
            "error": gap["code"],
            "reason_code": gap["code"],
            "capability_gap": gap,
            "timestamp_s": round(float(timestamp_s), 3),
            "min_contour_gap_px": None,
        }

    prompt_list = list(prompts or ())
    if not prompt_list:
        prompt_list = [{"prompt_id": "p_default", "track_id": "trk_1", "kind": "bbox_xywh", "value": [10.0, 10.0, 64.0, 64.0]}]

    all_frames: list[dict[str, Any]] = []
    deg_count = 0
    for idx, p in enumerate(prompt_list):
        tid = str(p.get("track_id") or p.get("target_id") or f"trk_{idx}")
        bbox = list(p.get("value") or p.get("bbox_xywh") or [10.0, 10.0, 64.0, 64.0])
        prompt_obj = {"kind": str(p.get("kind") or "bbox_xywh"), "value": bbox}
        seg_res = active_provider.segment_frames(
            [(float(timestamp_s), frame)],
            target_id=tid,
            prompt=prompt_obj,
            source_frames=[{"source_id": str(source_id), "presentation_index": idx}],
        )
        for entry in seg_res.get("frames") or ():
            all_frames.append(entry)
            if entry.get("degenerate"):
                deg_count += 1

    total = max(1, len(all_frames))
    deg_ratio = round(deg_count / total, 6)
    invalid = deg_ratio > 0.50 or not all_frames
    min_gap: float | None = None
    if len(all_frames) >= 2 and not invalid:
        p0 = (all_frames[0].get("polygon_norm") or [[]])[0]
        p1 = (all_frames[1].get("polygon_norm") or [[]])[0]
        if p0 and p1:
            min_gap = _polygon_gap_px(p0, p1)

    return {
        "capability_id": "segment_mask",
        "backend": active_provider.backend,
        "frames": all_frames,
        "degenerate_ratio": deg_ratio,
        "validity": "invalid" if invalid else "valid",
        "invalid_reason_code": "mask_degenerate_ratio_exceeded" if invalid else None,
        "limitations": list(MASK_LIMITATIONS),
        "available": not invalid,
        "status": "failed" if invalid else "succeeded",
        "reason_code": "mask_degenerate_ratio_exceeded" if invalid else None,
        "timestamp_s": round(float(timestamp_s), 3),
        "min_contour_gap_px": min_gap,
        "capability_gap": None,
    }


def project_mask_evidence(
    result: Mapping[str, Any],
    *,
    investigation_id: str,
    tenant_id: str,
    user_id: str,
    source_id: str,
    subject_track_id: str = "trk_subject",
    object_track_id: str = "trk_object",
    question_id: str = "q_turn_1",
    timebase_id: str = "tb_legacy_video",
    timebase_version: str = "legacy",
    observation_id: str = "",
    measurement_id: str = "",
    tool_invocation_id: str = "",
) -> tuple[Observation, Measurement]:
    """Project an InstanceMaskResult into Observation + contour-gap Measurement."""
    obs_id = observation_id or f"obs_msk_{uuid.uuid4().hex[:16]}"
    mea_id = measurement_id or f"mea_msk_{uuid.uuid4().hex[:16]}"
    call_id = tool_invocation_id or f"call_msk_{uuid.uuid4().hex[:16]}"
    ts = max(0.0, float(result.get("timestamp_s") or 0.0))
    win = Window(
        t_start=ts,
        t_end=ts + 0.25,
        timebase_id=timebase_id,
        timebase_version=timebase_version,
    )
    succeeded = result.get("validity") == "valid"
    gap_px = result.get("min_contour_gap_px")
    valid_measurement = succeeded and gap_px is not None
    gap_code = str(
        (result.get("capability_gap") or {}).get("code")
        or result.get("invalid_reason_code")
        or ("single_mask_no_pair_gap" if succeeded else "mask_provider_unavailable")
    )
    method = MethodRef(
        capability_id="segment_mask",
        capability_version="1.0.0",
        provider_id=str(result.get("backend") or "grabcut.v1"),
        provider_version="1.0.0",
        parameters_hash="sha256:" + hashlib.sha256(f"{ts}:{subject_track_id}:{object_track_id}".encode("utf-8")).hexdigest(),
    )
    now = datetime.now(UTC)
    frames = list(result.get("frames") or ())
    obs = Observation(
        observation_id=obs_id,
        investigation_id=investigation_id,
        tenant_id=tenant_id,
        user_id=user_id,
        tool_invocation_id=call_id,
        source_id=source_id,
        timebase_id=timebase_id,
        window=win,
        timestamps=[ObservedInstant(t=ts, frame_no=0, observation_id=obs_id, source_frame=None)],
        roi=ROI(
            kind="full_frame",
            coordinate_space="not_applicable",
            target_tracklet_ids=[subject_track_id, object_track_id],
        ),
        modality="visual",
        observation_type="tool_output",
        method=method,
        payload=ObservationPayload(
            summary=Reason(
                code="mask_segmented" if succeeded else gap_code,
                text=LocalizedText(
                    zh=(
                        f"掩码分割产出 {len(frames)} 个实例轮廓，最小轮廓间距 {gap_px} px"
                        if succeeded
                        else f"掩码分割不可用或退化（{gap_code}）"
                    ),
                    en=(
                        f"Mask segmentation produced {len(frames)} instance contours, min contour gap {gap_px} px"
                        if succeeded
                        else f"Mask segmentation unavailable or degenerate ({gap_code})"
                    ),
                ),
            ),
            quotes=[],
            fields={
                "tool": "segment_mask",
                "frames": frames,
                "degenerate_ratio": result.get("degenerate_ratio"),
                "min_contour_gap_px": gap_px,
                "capability_gap": result.get("capability_gap"),
            },
        ),
        raw_artifact_refs=[],
        content_hash=hashlib.sha256(f"mask:{source_id}:{ts}:{len(frames)}:{gap_px}".encode("utf-8")).hexdigest(),
        validity=ObservationValidity(
            state="valid" if succeeded else "invalid",
            reason_code=None if succeeded else gap_code,
        ),
        semantic_status="not_applicable",
        created_at=now,
    )
    measurement = Measurement(
        measurement_id=mea_id,
        observation_id=obs_id,
        question_id=question_id if question_id.startswith("q_") else f"q_{question_id}",
        targets=[
            MeasurementTarget(role="subject", entity_id=f"ent_{subject_track_id}", tracklet_id=subject_track_id),
            MeasurementTarget(role="object", entity_id=f"ent_{object_track_id}", tracklet_id=object_track_id),
        ],
        quantity="gap",
        values=(
            [MeasurementValue(name="contour_gap", value=float(gap_px), unit="px", t_start=ts, t_end=ts + 0.25)]
            if valid_measurement
            else []
        ),
        unit="px",
        method=method,
        window=win,
        validity="valid" if valid_measurement else "invalid",
        invalid_reason_code=None if valid_measurement else gap_code,
        limitations=list(result.get("limitations") or MASK_LIMITATIONS),
        calibration_ref=None,
        evidence_ids=[obs_id],
        revision=1,
        as_of=now,
        supersedes=[],
    )
    return obs, measurement


__all__ = ["project_mask_evidence", "segment_mask"]
