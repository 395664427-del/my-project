"""Relative physics/geometry window tool (059 US2 / T017).

Canonical geometry authority lives in :mod:`panoptes.perception.geometry`.
Enforces honest metric boundaries:
- Refuses enhanced visual-aid artifacts (`physical_visual_aid` / `neural_visual_aid`);
- Computes same-depth ground-plane checks (`GROUND_PLANE_TOL=0.30`), scale-TTC, velocity;
- Propagates 1st-order homography Jacobian uncertainty (`2σ_d`) and rejects fake metric
  precision when `2σ_d / d > 0.35` or when calibration is absent (`metric_uncalibrated`).
"""
from __future__ import annotations

import math
from typing import Any, Mapping, Sequence

from ...perception import geometry as geom_mod
from ...perception.types import RoadUserFrame, RoadUserTrack, TrackQuality

_FORBIDDEN_AID_ROLES = frozenset({"physical_visual_aid", "neural_visual_aid"})


def reject_enhanced_aid_input(artifact_or_role: Any) -> dict[str, Any] | None:
    """059 FR-023 / §3.3：测距、分割与 ReID 严禁消费暗房增强产物。"""
    role = ""
    if isinstance(artifact_or_role, str):
        role = artifact_or_role.strip().lower()
    elif isinstance(artifact_or_role, Mapping):
        role = str(artifact_or_role.get("evidence_role") or artifact_or_role.get("role") or "").strip().lower()
        if not role and bool(artifact_or_role.get("enhanced")):
            method = str(artifact_or_role.get("method") or "").lower()
            role = "neural_visual_aid" if "neural" in method else "physical_visual_aid"
    if role in _FORBIDDEN_AID_ROLES:
        return {
            "ok": False,
            "error": "enhanced_aid_measurement_rejected",
            "reason_code": "enhanced_aid_measurement_rejected",
            "metric_valid": False,
            "evidence_role": role,
            "hint_zh": "增强视觉辅助产物（physical_visual_aid / neural_visual_aid）严禁输入物理测距，请回到原始帧或 target_handle 重算。",
            "hint_en": "Enhanced visual-aid images cannot enter physical geometry measurement; recompute on raw native frames.",
        }
    return None


def _tracklet_to_road_user_track(track: Mapping[str, Any], tid_num: int) -> tuple[RoadUserTrack, list[int]]:
    raw_boxes = list(track.get("window_boxes") or track.get("boxes") or ())
    frames: list[RoadUserFrame] = []
    frame_indices: list[int] = []
    for pos, box in enumerate(raw_boxes):
        if not isinstance(box, Mapping):
            continue
        if isinstance(box.get("bbox_xywh"), (list, tuple)) and len(box["bbox_xywh"]) == 4:
            x, y, bw, bh = (float(v) for v in box["bbox_xywh"])
        elif all(k in box for k in ("x1", "y1", "x2", "y2")):
            x1, y1, x2, y2 = float(box["x1"]), float(box["y1"]), float(box["x2"]), float(box["y2"])
            x, y, bw, bh = x1, y1, max(1.0, x2 - x1), max(1.0, y2 - y1)
        elif isinstance(box.get("bbox_xyxy"), (list, tuple)) and len(box["bbox_xyxy"]) == 4:
            x1, y1, x2, y2 = (float(v) for v in box["bbox_xyxy"])
            x, y, bw, bh = x1, y1, max(1.0, x2 - x1), max(1.0, y2 - y1)
        else:
            continue
        fidx = int(box.get("frame_index") if box.get("frame_index") is not None else pos)
        t_s = float(box.get("t") if box.get("t") is not None else pos * 0.25)
        frames.append(
            RoadUserFrame(
                frame_index=max(0, fidx),
                t_s=max(0.0, t_s),
                bbox=[x, y, max(1.0, bw), max(1.0, bh)],
                score=min(1.0, max(0.0, float(box.get("confidence", box.get("score", 0.5))))),
            )
        )
        frame_indices.append(max(0, fidx))
    frames.sort(key=lambda f: f.t_s)
    rut = RoadUserTrack(
        track_id=max(1, tid_num),
        class_name=str(track.get("class_name") or "object"),
        t_start=frames[0].t_s if frames else 0.0,
        t_end=frames[-1].t_s if frames else 0.0,
        frames=frames,
        quality=TrackQuality(detection_support=1.0),
        source_model="agent_geometry_window",
        scene_route_id="generic",
    )
    return rut, frame_indices


def _bottom_center_px(bbox_xywh: Sequence[float]) -> tuple[float, float]:
    return float(bbox_xywh[0]) + 0.5 * float(bbox_xywh[2]), float(bbox_xywh[1]) + float(bbox_xywh[3])


def measure_geometry_window(
    *,
    metric: str = "ground_plane",
    tracks: Sequence[Mapping[str, Any]] = (),
    track_pair: Sequence[str | int] | None = None,
    entity_pair: Sequence[str] | None = None,
    target_handle: str = "",
    calibration: Any = None,
    reference_scale: Mapping[str, Any] | None = None,
    artifact_meta: Any = None,
    fps: float = 4.0,
) -> dict[str, Any]:
    """Evaluate relative / calibrated geometry over candidate tracks."""
    rejected = reject_enhanced_aid_input(artifact_meta)
    if rejected is not None:
        return rejected

    norm_metric = str(metric or "ground_plane").strip().lower()
    if norm_metric not in {"ground_plane", "ttc", "velocity", "distance"}:
        norm_metric = "ground_plane"

    by_id: dict[str, Mapping[str, Any]] = {}
    for item in tracks or ():
        if not isinstance(item, Mapping):
            continue
        for k in (item.get("track_id"), item.get("tracklet_id"), item.get("candidate_entity_id")):
            if k is not None and str(k).strip():
                by_id[str(k).strip()] = item

    def _pick(key: Any) -> Mapping[str, Any] | None:
        s = str(key or "").strip()
        if not s:
            return None
        if s in by_id:
            return by_id[s]
        stripped = s.removeprefix("trk_")
        return by_id.get(stripped)

    req_pair = list(track_pair or entity_pair or ())
    if norm_metric in {"ground_plane", "ttc", "distance"}:
        if len(req_pair) != 2:
            return {
                "ok": False,
                "metric": norm_metric,
                "metric_valid": False,
                "calibration_mode": "uncalibrated",
                "value": None,
                "uncertainty_2sigma": None,
                "unit": "px",
                "same_depth_plane": None,
                "ground_plane_diff_ratio": None,
                "reason_code": "target_pair_required",
                "error": "target_pair_required",
            }
        ta, tb = _pick(req_pair[0]), _pick(req_pair[1])
        if ta is None or tb is None:
            return {
                "ok": False,
                "metric": norm_metric,
                "metric_valid": False,
                "calibration_mode": "uncalibrated",
                "value": None,
                "uncertainty_2sigma": None,
                "unit": "px",
                "same_depth_plane": None,
                "ground_plane_diff_ratio": None,
                "reason_code": "target_pair_required",
                "error": "track_not_found_in_window",
            }
        rut_a, idx_a = _tracklet_to_road_user_track(ta, 1)
        rut_b, idx_b = _tracklet_to_road_user_track(tb, 2)
        common_indices = sorted(set(idx_a) & set(idx_b))
        gp = geom_mod.ground_plane_consistency(rut_a, rut_b, common_indices)
        cal = calibration if calibration is not None else geom_mod.default_calibration("unknown")

        if norm_metric == "ground_plane":
            return {
                "ok": True,
                "metric": "ground_plane",
                "metric_valid": False,
                "calibration_mode": "ground_homography" if getattr(cal, "metric_valid", False) else "uncalibrated",
                "value": gp.get("ratio"),
                "uncertainty_2sigma": None,
                "unit": "ratio",
                "same_depth_plane": gp.get("consistent"),
                "ground_plane_diff_ratio": gp.get("ratio"),
                "tolerance": geom_mod.GROUND_PLANE_TOL,
                "reason_code": "",
            }

        pair_geom = geom_mod.pair_geometry(rut_a, rut_b, cal, fps=max(1.0, float(fps or 4.0)))
        if norm_metric == "ttc":
            return {
                "ok": True,
                "metric": "ttc",
                "metric_valid": False,
                "calibration_mode": "ground_homography" if getattr(cal, "metric_valid", False) else "uncalibrated",
                "value": pair_geom.ttc_min_s,
                "uncertainty_2sigma": None,
                "unit": "s_relative",
                "same_depth_plane": gp.get("consistent"),
                "ground_plane_diff_ratio": gp.get("ratio"),
                "gap_min_px": pair_geom.gap_min_px,
                "reason_code": "" if pair_geom.ttc_min_s is not None else "ttc_not_converging",
            }

        # metric == "distance": check nearest common frame bottom centers
        if not common_indices:
            return {
                "ok": False,
                "metric": "distance",
                "metric_valid": False,
                "calibration_mode": "uncalibrated",
                "value": None,
                "uncertainty_2sigma": None,
                "unit": "px",
                "same_depth_plane": gp.get("consistent"),
                "ground_plane_diff_ratio": gp.get("ratio"),
                "reason_code": "no_overlapping_frames",
            }
        fa = {f.frame_index: f for f in rut_a.frames}
        fb = {f.frame_index: f for f in rut_b.frames}
        best_idx = min(common_indices, key=lambda idx: geom_mod.bbox_gap(fa[idx].bbox, fb[idx].bbox))
        uva = _bottom_center_px(fa[best_idx].bbox)
        uvb = _bottom_center_px(fb[best_idx].bbox)
        px_dist = round(float(math.dist(uva, uvb)), 3)

        if getattr(cal, "metric_valid", False) and getattr(cal, "homography", None):
            jres = geom_mod.measure_distance_with_uncertainty(cal.homography, uva, uvb)
            if jres["metric_valid"]:
                return {
                    "ok": True,
                    "metric": "distance",
                    "metric_valid": True,
                    "calibration_mode": "ground_homography",
                    "value": jres["distance_m"],
                    "uncertainty_2sigma": jres["uncertainty_2sigma"],
                    "relative_error_2sigma": jres["relative_error_2sigma"],
                    "unit": "m",
                    "pixel_distance": px_dist,
                    "same_depth_plane": gp.get("consistent"),
                    "ground_plane_diff_ratio": gp.get("ratio"),
                    "reason_code": "",
                }
            return {
                "ok": True,
                "metric": "distance",
                "metric_valid": False,
                "calibration_mode": "ground_homography",
                "value": px_dist,
                "uncertainty_2sigma": jres.get("uncertainty_2sigma"),
                "relative_error_2sigma": jres.get("relative_error_2sigma"),
                "unit": "px",
                "same_depth_plane": gp.get("consistent"),
                "ground_plane_diff_ratio": gp.get("ratio"),
                "reason_code": "high_perspective_uncertainty",
            }

        if isinstance(reference_scale, Mapping):
            ref_px = float(reference_scale.get("px") or 0.0)
            ref_m = float(reference_scale.get("meters") or 0.0)
            if ref_px > 0 and ref_m > 0:
                est_m = round(px_dist * (ref_m / ref_px), 3)
                return {
                    "ok": True,
                    "metric": "distance",
                    "metric_valid": False,
                    "calibration_mode": "local_reference_prior",
                    "value": est_m,
                    "uncertainty_2sigma": None,
                    "unit": "m_estimated",
                    "pixel_distance": px_dist,
                    "reference_kind": str(reference_scale.get("kind") or "local_reference"),
                    "same_depth_plane": gp.get("consistent"),
                    "ground_plane_diff_ratio": gp.get("ratio"),
                    "reason_code": "",
                }

        return {
            "ok": True,
            "metric": "distance",
            "metric_valid": False,
            "calibration_mode": "uncalibrated",
            "value": px_dist,
            "uncertainty_2sigma": None,
            "unit": "px",
            "same_depth_plane": gp.get("consistent"),
            "ground_plane_diff_ratio": gp.get("ratio"),
            "reason_code": "metric_uncalibrated",
        }

    # metric == "velocity"
    target_key = target_handle or (req_pair[0] if req_pair else "")
    t_row = _pick(target_key)
    if t_row is None:
        return {
            "ok": False,
            "metric": "velocity",
            "metric_valid": False,
            "calibration_mode": "uncalibrated",
            "value": None,
            "uncertainty_2sigma": None,
            "unit": "px",
            "same_depth_plane": None,
            "ground_plane_diff_ratio": None,
            "reason_code": "target_handle_required",
        }
    rut, _ = _tracklet_to_road_user_track(t_row, 1)
    cal = calibration if calibration is not None else geom_mod.default_calibration("unknown")
    speed_px = geom_mod._speed_px_s(rut)  # noqa: SLF001
    if getattr(cal, "metric_valid", False) and getattr(cal, "homography", None) and len(rut.frames) >= 2:
        dt = float(rut.frames[-1].t_s) - float(rut.frames[0].t_s)
        if dt > 1e-6:
            jres = geom_mod.measure_distance_with_uncertainty(
                cal.homography,
                _bottom_center_px(rut.frames[0].bbox),
                _bottom_center_px(rut.frames[-1].bbox),
            )
            if jres["metric_valid"] and jres["distance_m"] is not None:
                return {
                    "ok": True,
                    "metric": "velocity",
                    "metric_valid": True,
                    "calibration_mode": "ground_homography",
                    "value": round(float(jres["distance_m"]) / dt, 3),
                    "uncertainty_2sigma": round(float(jres["uncertainty_2sigma"] or 0.0) / dt, 3),
                    "unit": "mps",
                    "same_depth_plane": None,
                    "ground_plane_diff_ratio": None,
                    "reason_code": "",
                }
            return {
                "ok": True,
                "metric": "velocity",
                "metric_valid": False,
                "calibration_mode": "ground_homography",
                "value": round(float(speed_px), 3) if speed_px is not None else None,
                "uncertainty_2sigma": None,
                "unit": "px",
                "same_depth_plane": None,
                "ground_plane_diff_ratio": None,
                "reason_code": "high_perspective_uncertainty",
            }
    return {
        "ok": True,
        "metric": "velocity",
        "metric_valid": False,
        "calibration_mode": "uncalibrated",
        "value": round(float(speed_px), 3) if speed_px is not None else None,
        "uncertainty_2sigma": None,
        "unit": "px",
        "same_depth_plane": None,
        "ground_plane_diff_ratio": None,
        "reason_code": "metric_uncalibrated",
    }


__all__ = ["measure_geometry_window", "reject_enhanced_aid_input"]
