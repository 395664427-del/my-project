"""045 T020: Fine-grained interaction/attribute primitive (`interact_attribute`).

Produces schema-valid `InteractionAttributionResult` (`specs/045-dynamic-visual-harness/contracts/wing-a-primitives.schema.json`)
and projects `Observation` + `Measurement` + `Relation`.
Enforces Constitution Principle III, FR-004, FR-005, and SC-002:
- Requires an explicit `(subject_track_id, object_track_id)` pair; never guesses or takes window-wide min gap.
- When `status=="direction_only_no_actor"`, `actor_candidate_ids` is strictly `[]`.
- 2D bounding-box overlap (`bbox_iou > 0`) NEVER implies physical contact (`physical_contact_confirmed=False`).
- `physical_contact_confirmed` requires `mask_gap_px <= 0.0` AND `directional_impulse_present=True`.
"""
from __future__ import annotations

import hashlib
import math
import uuid
from datetime import UTC, datetime
from typing import Any, Literal, Mapping, Sequence

from panoptes.evidence.graph import (
    EntityEndpoint,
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
    Relation,
    ROI,
    TimeOrder,
    Window,
)
from panoptes.perception.geometry import bbox_gap

PredicateKind = Literal["contact", "holding", "handover", "state", "motion"]
VALID_PREDICATES: set[str] = {"contact", "holding", "handover", "state", "motion"}


def _bbox_iou_xywh(box_a: Sequence[float], box_b: Sequence[float]) -> float:
    ax, ay, aw, ah = [float(v) for v in box_a[:4]]
    bx, by, bw, bh = [float(v) for v in box_b[:4]]
    ax2, ay2 = ax + max(0.0, aw), ay + max(0.0, ah)
    bx2, by2 = bx + max(0.0, bw), by + max(0.0, bh)
    ix1, iy1 = max(ax, bx), max(ay, by)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0.0:
        return 0.0
    union = max(0.0, aw * ah) + max(0.0, bw * bh) - inter
    if union <= 1e-9:
        return 0.0
    return round(min(1.0, max(0.0, inter / union)), 4)


def _extract_xywh(box_entry: Mapping[str, Any]) -> tuple[float, float, float, float] | None:
    if "bbox_xywh" in box_entry and isinstance(box_entry["bbox_xywh"], Sequence) and len(box_entry["bbox_xywh"]) == 4:
        x, y, w, h = [float(v) for v in box_entry["bbox_xywh"]]
        return (x, y, max(0.0, w), max(0.0, h))
    if "bbox" in box_entry and isinstance(box_entry["bbox"], Sequence) and len(box_entry["bbox"]) == 4:
        x, y, w, h = [float(v) for v in box_entry["bbox"]]
        return (x, y, max(0.0, w), max(0.0, h))
    if all(k in box_entry for k in ("x1", "y1", "x2", "y2")):
        x1, y1, x2, y2 = float(box_entry["x1"]), float(box_entry["y1"]), float(box_entry["x2"]), float(box_entry["y2"])
        return (x1, y1, max(0.0, x2 - x1), max(0.0, y2 - y1))
    return None


def interact_attribute(
    tracks: Sequence[Mapping[str, Any]],
    *,
    subject_track_id: str,
    object_track_id: str,
    predicate: str = "contact",
    window: Mapping[str, float] | Sequence[float] | None = None,
    mask_gap_px: float | None = None,
    directional_impulse_present: bool = False,
    require_mask_contour: bool = False,
    competing_actor_ids: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Evaluate a subject-object interaction/attribute over an explicit tracklet pair."""
    subj_id = str(subject_track_id or "").strip()
    obj_id = str(object_track_id or "").strip()
    pred = str(predicate or "contact").strip().lower()
    if pred not in VALID_PREDICATES:
        pred = "contact"

    if isinstance(window, Mapping):
        t_start = float(window.get("t_start", 0.0))
        t_end = float(window.get("t_end", max(1.0, t_start + 1.0)))
    elif isinstance(window, Sequence) and len(window) >= 2:
        t_start = float(window[0])
        t_end = float(window[-1])
    else:
        t_start, t_end = 0.0, 1.0
    if t_end <= t_start:
        t_end = t_start + 0.25

    competing = [str(a) for a in (competing_actor_ids or ()) if str(a).strip()]
    base_schema = {
        "capability_id": "interact_attribute",
        "object_ref": {"target_kind": "tracklet", "target_id": obj_id or "missing_object"},
        "candidate_actor_ids": [subj_id] if subj_id else [],
        "capability_gap": None,
        "candidates": [],
    }

    if not subj_id or not obj_id or subj_id == obj_id:
        return {
            **base_schema,
            "status": "association_undeterminable",
            "available": False,
            "validity": "invalid",
            "error": "target_pair_required",
            "reason_code": "target_pair_required",
            "subject_track_id": subj_id or "missing_subject",
            "object_track_id": obj_id or "missing_object",
            "predicate": pred,
            "window": {"t_start": round(t_start, 3), "t_end": round(t_end, 3)},
            "bbox_iou": 0.0,
            "gap_px": None,
            "mask_gap_px": None,
            "physical_contact_confirmed": False,
            "limitations": [
                "必须显式提供两个不同的真实 tracklet ID（subject_track_id, object_track_id）。",
                "Explicit and distinct subject_track_id and object_track_id are required.",
            ],
        }

    if require_mask_contour and mask_gap_px is None:
        gap_info = {
            "code": "mask_provider_unavailable",
            "zh": "精细掩码分割 Provider 不可用；仅靠 2D 矩形框重叠不能判定物理接触。",
            "en": "Fine mask segmentation provider is unavailable; 2D bbox overlap cannot confirm physical contact.",
        }
        return {
            **base_schema,
            "status": "capability_gap",
            "capability_gap": gap_info,
            "available": False,
            "validity": "invalid",
            "error": "mask_provider_unavailable",
            "reason_code": "mask_provider_unavailable",
            "subject_track_id": subj_id,
            "object_track_id": obj_id,
            "predicate": pred,
            "window": {"t_start": round(t_start, 3), "t_end": round(t_end, 3)},
            "bbox_iou": 0.0,
            "gap_px": None,
            "mask_gap_px": None,
            "physical_contact_confirmed": False,
            "limitations": [gap_info["zh"], gap_info["en"]],
        }

    subj_track = next((t for t in tracks if str(t.get("track_id")) == subj_id), None)
    obj_track = next((t for t in tracks if str(t.get("track_id")) == obj_id), None)
    if subj_track is None or obj_track is None:
        return {
            **base_schema,
            "status": "association_undeterminable",
            "available": False,
            "validity": "invalid",
            "error": "target_pair_not_found",
            "reason_code": "target_pair_not_co_visible",
            "subject_track_id": subj_id,
            "object_track_id": obj_id,
            "predicate": pred,
            "window": {"t_start": round(t_start, 3), "t_end": round(t_end, 3)},
            "bbox_iou": 0.0,
            "gap_px": None,
            "mask_gap_px": None,
            "physical_contact_confirmed": False,
            "limitations": [
                "指定 tracklet 对在当前窗口内未同时出现。",
                "Specified tracklet pair is not co-visible in this window.",
            ],
        }

    subj_boxes = {round(float(b.get("t", 0.0)), 3): b for b in (subj_track.get("boxes") or ())}
    obj_boxes = {round(float(b.get("t", 0.0)), 3): b for b in (obj_track.get("boxes") or ())}
    common_times = sorted(set(subj_boxes).intersection(obj_boxes))
    if not common_times:
        return {
            **base_schema,
            "status": "association_undeterminable",
            "available": False,
            "validity": "invalid",
            "error": "target_pair_not_co_visible",
            "reason_code": "target_pair_not_co_visible",
            "subject_track_id": subj_id,
            "object_track_id": obj_id,
            "predicate": pred,
            "window": {"t_start": round(t_start, 3), "t_end": round(t_end, 3)},
            "bbox_iou": 0.0,
            "gap_px": None,
            "mask_gap_px": None,
            "physical_contact_confirmed": False,
            "limitations": [
                "指定 tracklet 对没有共同可见时间戳。",
                "Specified tracklet pair shares no co-visible timestamp.",
            ],
        }

    best_gap: float | None = None
    max_iou = 0.0
    for t in common_times:
        ba = _extract_xywh(subj_boxes[t])
        bb = _extract_xywh(obj_boxes[t])
        if ba is None or bb is None:
            continue
        iou = _bbox_iou_xywh(ba, bb)
        if iou > max_iou:
            max_iou = iou
        gap = float(bbox_gap(ba, bb))
        if math.isfinite(gap) and (best_gap is None or gap < best_gap):
            best_gap = round(max(0.0, gap), 2)

    if best_gap is None:
        return {
            **base_schema,
            "status": "association_undeterminable",
            "available": False,
            "validity": "invalid",
            "error": "measurement_invalid",
            "reason_code": "measurement_invalid",
            "subject_track_id": subj_id,
            "object_track_id": obj_id,
            "predicate": pred,
            "window": {"t_start": round(t_start, 3), "t_end": round(t_end, 3)},
            "bbox_iou": 0.0,
            "gap_px": None,
            "mask_gap_px": None,
            "physical_contact_confirmed": False,
            "limitations": ["几何框计算无效。", "Geometry box calculation invalid."],
        }

    norm_mask_gap = round(max(0.0, float(mask_gap_px)), 2) if mask_gap_px is not None else None
    confirmed_contact = bool(
        norm_mask_gap is not None
        and norm_mask_gap <= 0.0
        and directional_impulse_present is True
    )
    direction_only = len(competing) > 1
    schema_status = "direction_only_no_actor" if direction_only else "attributed_candidate"
    rel_state_map = {
        "contact": "co_moving",
        "holding": "carrying",
        "handover": "handover",
        "state": "undeterminable",
        "motion": "co_moving",
    }
    rel_state = rel_state_map.get(pred, "co_moving")

    candidate_entry = {
        "interaction_id": f"intc_{subj_id}_{obj_id}",
        "relation_state": rel_state,
        "direction": "acquired" if pred in {"holding", "handover"} else "unknown",
        "actor_candidate_ids": [] if direction_only else [subj_id],
        "competing_actor_ids": competing if direction_only else [subj_id],
        "window": {
            "t_start": round(min(common_times), 3),
            "t_end": round(max(common_times) + 1e-3, 3),
            "timebase_id": "tb_1",
            "timebase_version": "v1",
        },
        "support_frames": [{"t_s": float(t)} for t in common_times],
        "confidence": {
            "score": 0.45 if direction_only else 0.78,
            "calibrated": False,
            "reason_code": "heavy_occlusion" if direction_only else "bbox_geometry",
        },
    }
    limitations = [
        "2D 像素框重叠（bbox_iou > 0）不等于真实三维物理接触或碰撞。",
        "2D bounding-box overlap (bbox_iou > 0) does not prove 3D physical contact or collision.",
    ]
    if norm_mask_gap is None:
        limitations.append("未提供掩码轮廓最小间距（mask_gap_px=null），物理接触保持未确认。")

    return {
        "capability_id": "interact_attribute",
        "object_ref": {"target_kind": "tracklet", "target_id": obj_id},
        "candidate_actor_ids": competing if direction_only else [subj_id],
        "status": schema_status,
        "capability_gap": None,
        "candidates": [candidate_entry],
        "available": True,
        "validity": "valid",
        "reason_code": None,
        "subject_track_id": subj_id,
        "object_track_id": obj_id,
        "predicate": pred,
        "window": {"t_start": round(min(common_times), 3), "t_end": round(max(common_times) + 1e-3, 3)},
        "bbox_iou": round(max_iou, 4),
        "gap_px": best_gap,
        "mask_gap_px": norm_mask_gap,
        "physical_contact_confirmed": confirmed_contact,
        "limitations": limitations,
    }


def project_interaction_evidence(
    result: Mapping[str, Any],
    *,
    investigation_id: str,
    tenant_id: str,
    user_id: str,
    source_id: str,
    question_id: str = "q_turn_1",
    timebase_id: str = "tb_legacy_video",
    timebase_version: str = "legacy",
    observation_id: str = "",
    measurement_id: str = "",
    relation_id: str = "",
    tool_invocation_id: str = "",
) -> tuple[Observation, Measurement, Relation | None]:
    """Project an InteractionAttributionResult into Observation + Measurement + Relation."""
    obs_id = observation_id or f"obs_int_{uuid.uuid4().hex[:16]}"
    mea_id = measurement_id or f"mea_int_{uuid.uuid4().hex[:16]}"
    rel_id = relation_id or f"rel_int_{uuid.uuid4().hex[:16]}"
    call_id = tool_invocation_id or f"call_int_{uuid.uuid4().hex[:16]}"
    raw_win = result.get("window") or {"t_start": 0.0, "t_end": 1.0}
    t_start = max(0.0, float(raw_win.get("t_start", 0.0)))
    t_end = max(t_start + 0.25, float(raw_win.get("t_end", t_start + 1.0)))
    win = Window(
        t_start=t_start,
        t_end=t_end,
        timebase_id=timebase_id,
        timebase_version=timebase_version,
    )
    subj_tid = str(result.get("subject_track_id") or "missing_subject")
    obj_tid = str(result.get("object_track_id") or "missing_object")
    pred = str(result.get("predicate") or "contact")
    valid = bool(result.get("available")) and result.get("gap_px") is not None
    reason_code = str(result.get("reason_code") or "measurement_invalid") if not valid else None
    method = MethodRef(
        capability_id="interact_attribute",
        capability_version="1.0.0",
        provider_id="panoptes.interaction",
        provider_version="1.0.0",
        parameters_hash="sha256:" + hashlib.sha256(f"{subj_tid}:{obj_tid}:{pred}".encode("utf-8")).hexdigest(),
    )
    now = datetime.now(UTC)
    obs = Observation(
        observation_id=obs_id,
        investigation_id=investigation_id,
        tenant_id=tenant_id,
        user_id=user_id,
        tool_invocation_id=call_id,
        source_id=source_id,
        timebase_id=timebase_id,
        window=win,
        timestamps=[ObservedInstant(t=t_start, frame_no=0, observation_id=obs_id, source_frame=None)],
        roi=ROI(
            kind="full_frame",
            coordinate_space="not_applicable",
            target_tracklet_ids=[subj_tid, obj_tid],
        ),
        modality="visual",
        observation_type="tool_output",
        method=method,
        payload=ObservationPayload(
            summary=Reason(
                code="interaction_evaluated" if valid else (reason_code or "measurement_invalid"),
                text=LocalizedText(
                    zh=(
                        f"交互属性 {pred}（{subj_tid} -> {obj_tid}）：gap_px={result.get('gap_px')}, "
                        f"bbox_iou={result.get('bbox_iou')}, 物理接触确认={result.get('physical_contact_confirmed')}"
                        if valid
                        else f"交互属性评估未完成（{reason_code}）"
                    ),
                    en=(
                        f"Interaction {pred} ({subj_tid} -> {obj_tid}): gap_px={result.get('gap_px')}, "
                        f"bbox_iou={result.get('bbox_iou')}, physical_contact_confirmed={result.get('physical_contact_confirmed')}"
                        if valid
                        else f"Interaction evaluation incomplete ({reason_code})"
                    ),
                ),
            ),
            quotes=[],
            fields={
                "tool": "interact_attribute",
                **dict(result),
            },
        ),
        raw_artifact_refs=[],
        content_hash=hashlib.sha256(f"interact:{source_id}:{subj_tid}:{obj_tid}:{pred}".encode("utf-8")).hexdigest(),
        validity=ObservationValidity(
            state="valid" if valid else "invalid",
            reason_code=None if valid else reason_code,
        ),
        semantic_status="not_applicable",
        created_at=now,
    )
    quantity_map: dict[str, Literal["contact", "holding", "state", "motion", "gap"]] = {
        "contact": "contact",
        "holding": "holding",
        "handover": "holding",
        "state": "state",
        "motion": "motion",
    }
    qty = quantity_map.get(pred, "contact")
    targets = [
        MeasurementTarget(role="subject", entity_id=f"ent_{subj_tid}", tracklet_id=subj_tid),
        MeasurementTarget(role="object", entity_id=f"ent_{obj_tid}", tracklet_id=obj_tid),
    ]
    if qty not in {"gap", "contact", "holding"}:
        targets = [targets[0]]
    measurement = Measurement(
        measurement_id=mea_id,
        observation_id=obs_id,
        question_id=question_id if question_id.startswith("q_") else f"q_{question_id}",
        targets=targets,
        quantity=qty,
        values=(
            [MeasurementValue(name="gap", value=float(result["gap_px"]), unit="px", t_start=t_start, t_end=t_end)]
            if valid
            else []
        ),
        unit="px",
        method=method,
        window=win,
        validity="valid" if valid else "invalid",
        invalid_reason_code=None if valid else (reason_code or "measurement_invalid"),
        limitations=[{"note": item} for item in (result.get("limitations") or ())],
        calibration_ref=None,
        evidence_ids=[obs_id],
        revision=1,
        as_of=now,
        supersedes=[],
    )
    relation: Relation | None = None
    if valid and subj_tid != obj_tid and pred in {"contact", "holding", "handover"}:
        relation = Relation(
            relation_id=rel_id,
            relation_type=pred,  # type: ignore[arg-type]
            subject=EntityEndpoint(entity_id=f"ent_{subj_tid}", tracklet_id=subj_tid),
            object=EntityEndpoint(entity_id=f"ent_{obj_tid}", tracklet_id=obj_tid),
            predicate=f"{pred}_candidate",
            window=win,
            time_order=TimeOrder(
                subject_window=win,
                object_window=win,
                order="overlap",
                tolerance_s=0.25,
                evidence_ids=[obs_id],
            ),
            evidence_ids=[obs_id, mea_id],
            mechanism_evidence_ids=[],
            alternative_explanations=[],
            alternative_search=None,
            validity="valid",
            method=method,
            revision=1,
            as_of=now,
            supersedes=[],
        )
    return obs, measurement, relation


__all__ = ["interact_attribute", "project_interaction_evidence"]
