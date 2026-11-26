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


def _point_to_seg_dist(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    vx, vy = bx - ax, by - ay
    wx, wy = px - ax, py - ay
    seg_len_sq = vx * vx + vy * vy
    if seg_len_sq <= 1e-12:
        return math.hypot(wx, wy)
    t = max(0.0, min(1.0, (wx * vx + wy * vy) / seg_len_sq))
    proj_x = ax + t * vx
    proj_y = ay + t * vy
    return math.hypot(px - proj_x, py - proj_y)


def _point_in_poly(px: float, py: float, poly: Sequence[tuple[float, float]]) -> bool:
    inside = False
    n = len(poly)
    if n < 3:
        return False
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > py) != (yj > py)) and (px < (xj - xi) * (py - yi) / ((yj - yi) or 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def _polygon_gap_px(
    poly_a: Sequence[Sequence[float]],
    poly_b: Sequence[Sequence[float]],
    *,
    w: float = 640.0,
    h: float = 360.0,
) -> float:
    def _to_px(poly: Sequence[Sequence[float]]) -> list[tuple[float, float]]:
        pts: list[tuple[float, float]] = []
        for pt in poly:
            x, y = float(pt[0]), float(pt[1])
            pts.append((x * w if abs(x) <= 1.0 else x, y * h if abs(y) <= 1.0 else y))
        return pts

    pts_a = _to_px(poly_a)
    pts_b = _to_px(poly_b)
    if not pts_a or not pts_b:
        return 0.0
    for px, py in pts_a:
        if _point_in_poly(px, py, pts_b):
            return 0.0
    for px, py in pts_b:
        if _point_in_poly(px, py, pts_a):
            return 0.0

    best = float("inf")
    na, nb = len(pts_a), len(pts_b)
    for i in range(na):
        ax, ay = pts_a[i]
        for j in range(nb):
            bx, by = pts_b[j]
            bx2, by2 = pts_b[(j + 1) % nb]
            best = min(best, _point_to_seg_dist(ax, ay, bx, by, bx2, by2))
    for j in range(nb):
        bx, by = pts_b[j]
        for i in range(na):
            ax, ay = pts_a[i]
            ax2, ay2 = pts_a[(i + 1) % na]
            best = min(best, _point_to_seg_dist(bx, by, ax, ay, ax2, ay2))
    return round(best, 2) if math.isfinite(best) else 0.0


def segment_mask(
    frame: Any,
    *,
    timestamp_s: float = 0.0,
    prompts: Sequence[Mapping[str, Any]] | None = None,
    source_id: str = "v_1",
    artifact_meta: Any = None,
    provider: OpenMaskProvider | None = None,
) -> dict[str, Any]:
    """Segment prompted regions/tracklets and return schema-valid `InstanceMaskResult`."""
    from .geometry_tool import reject_enhanced_aid_input

    rejected = reject_enhanced_aid_input(artifact_meta)
    if rejected is not None:
        return {
            "capability_id": "segment_mask",
            "backend": "rejected_enhanced_aid",
            "frames": [],
            "degenerate_ratio": 1.0,
            "validity": "invalid",
            "invalid_reason_code": "enhanced_aid_measurement_rejected",
            "limitations": list(MASK_LIMITATIONS),
            "available": False,
            "status": "rejected",
            "error": "enhanced_aid_measurement_rejected",
            "reason_code": "enhanced_aid_measurement_rejected",
            "capability_gap": {
                "code": "enhanced_aid_measurement_rejected",
                "zh": rejected["hint_zh"],
                "en": rejected["hint_en"],
            },
            "timestamp_s": round(float(timestamp_s), 3),
            "min_contour_gap_px": None,
        }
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
    any_bbox_proxy = False
    resolved_backend = active_provider.backend
    frame_wh: tuple[float, float] = (640.0, 360.0)
    if hasattr(frame, "shape") and getattr(frame, "ndim", 0) >= 2:
        frame_wh = (float(frame.shape[1]), float(frame.shape[0]))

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
        if seg_res.get("is_bbox_proxy"):
            any_bbox_proxy = True
            resolved_backend = str(seg_res.get("backend") or "bbox_proxy.v1")
        for entry in seg_res.get("frames") or ():
            if entry.get("is_bbox_proxy"):
                any_bbox_proxy = True
                resolved_backend = str(entry.get("backend") or "bbox_proxy.v1")
            if isinstance(entry.get("frame_wh"), list) and len(entry["frame_wh"]) >= 2:
                frame_wh = (float(entry["frame_wh"][0]), float(entry["frame_wh"][1]))
            # `prompt` matches 041 Trace SensitivePropertyName; store geometric ROI prompt as `mask_prompt`.
            clean_entry = dict(entry)
            if "prompt" in clean_entry:
                clean_entry["mask_prompt"] = clean_entry.pop("prompt")
            all_frames.append(clean_entry)
            if clean_entry.get("degenerate"):
                deg_count += 1

    total = max(1, len(all_frames))
    deg_ratio = round(deg_count / total, 6)
    invalid = deg_ratio > 0.50 or not all_frames or any_bbox_proxy
    min_gap: float | None = None
    if len(all_frames) >= 2 and not invalid:
        p0 = (all_frames[0].get("polygon_norm") or [[]])[0]
        p1 = (all_frames[1].get("polygon_norm") or [[]])[0]
        if p0 and p1:
            min_gap = _polygon_gap_px(p0, p1, w=frame_wh[0], h=frame_wh[1])

    if any_bbox_proxy:
        reason_code: str | None = "bbox_proxy_not_pixel_mask"
        cap_gap: dict[str, str] | None = {
            "code": "bbox_proxy_not_pixel_mask",
            "zh": "掩码分割退化为边界框矩形代理（未获得像素前景轮廓），不能用于确认物理接触。",
            "en": "Mask segmentation fell back to a rectangular bbox proxy without pixel contour separation; contact cannot be confirmed.",
        }
    elif invalid:
        reason_code = "mask_degenerate_ratio_exceeded"
        cap_gap = {
            "code": "mask_degenerate_ratio_exceeded",
            "zh": "实例掩码退化率超过 0.50 阈值，当前掩码不可用于确认物理接触。",
            "en": "Instance mask degenerate ratio exceeded 0.50; masks cannot support contact confirmation.",
        }
    else:
        reason_code = None
        cap_gap = None

    return {
        "capability_id": "segment_mask",
        "backend": resolved_backend,
        "frames": all_frames,
        "degenerate_ratio": deg_ratio,
        "validity": "invalid" if invalid else "valid",
        "invalid_reason_code": reason_code,
        "limitations": list(MASK_LIMITATIONS),
        "is_bbox_proxy": any_bbox_proxy,
        "available": not invalid,
        "status": "failed" if invalid else "succeeded",
        "error": reason_code,
        "reason_code": reason_code,
        "timestamp_s": round(float(timestamp_s), 3),
        "min_contour_gap_px": min_gap,
        "capability_gap": cap_gap,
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
        provider_id=str(result.get("backend") or "bbox_proxy.v1"),
        provider_version="1.0.0",
        parameters_hash="sha256:" + hashlib.sha256(f"{ts}:{subject_track_id}:{object_track_id}".encode("utf-8")).hexdigest(),
    )
    now = datetime.now(UTC)
    frames = []
    for raw_frame in (result.get("frames") or ()):
        if isinstance(raw_frame, Mapping):
            clean_frame = dict(raw_frame)
            if "prompt" in clean_frame:
                clean_frame["mask_prompt"] = clean_frame.pop("prompt")
            frames.append(clean_frame)
        else:
            frames.append(raw_frame)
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
