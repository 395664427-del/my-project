"""感知测量引擎：把一个候选窗跑成"轨迹 + 测量 + 判定"。

这是 P4 的新主路径（旧模板匹配保留为显式 fallback）。流程：

    decode → detect → track → pair rank → mask contact → features → decide

零 token、确定性；同一输入同一输出。所有失败都变成 `invalid + invalid_reason`
或 `available=false`，不写"未检出"。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np

from ..models.evidence import (
    InvalidReason,
    Measurement,
    MeasurementVerdict,
)
from ..models.profile import VideoProfile
from ..models.scene import SceneProfile
from .contact import ContactResult, analyze_pair
from .decision import DecisionThresholds, decide, unavailable_decision
from .detector import DetectorStatus, RoadUserDetector, build_detector
from .features import PairFeatures, extract_pair_features, rank_pairs
from .geometry import annotate_track, pair_geometry
from .mot import MultiObjectTracker, TrackStore, tracks_to_models
from .types import (
    CalibrationProfile,
    EventDecision,
    EventDecisionState,
    MeasurementEvidence,
    ModelManifest,
    RoadUserTrack,
)


@dataclass
class PerceptionOutcome:
    candidate: object
    t0: float
    decision: EventDecision
    measurement: Measurement | None
    boxes: list = field(default_factory=list)
    tracks: list[RoadUserTrack] = field(default_factory=list)
    all_tracks: list[RoadUserTrack] = field(default_factory=list)
    pair_features: PairFeatures | None = None
    contact: ContactResult | None = None
    sample_fps: float = 0.0
    scene_cuts: int = 0
    notes: list[str] = field(default_factory=list)


@dataclass
class PerceptionRun:
    available: bool = True
    status: DetectorStatus | None = None
    scene: SceneProfile | None = None
    calibration: CalibrationProfile | None = None
    tracks: list[RoadUserTrack] = field(default_factory=list)
    outcomes: list[PerceptionOutcome] = field(default_factory=list)
    model_refs: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    elapsed_s: float = 0.0
    frames_analyzed: int = 0
    scene_cuts: int = 0


def analyze_candidates(
    video_path: str,
    profile: VideoProfile,
    candidates: list,
    pack,
    *,
    scene: SceneProfile | None = None,
    calibration: CalibrationProfile | None = None,
    manifest: ModelManifest | None = None,
    device: str = "auto",
) -> PerceptionRun:
    """对所有候选执行感知测量；模型不可用时仍返回可解释的 invalid 结果。"""
    from ..models.scene import CameraMode
    from .geometry import default_calibration

    t_all = time.perf_counter()
    spec = getattr(pack, "perception", None)
    route_spec = _route_spec(pack, scene)
    run = PerceptionRun(scene=scene, calibration=calibration)
    if calibration is None:
        mode = scene.camera_mode if scene else CameraMode.UNKNOWN
        calibration = default_calibration(mode)
        run.calibration = calibration

    detector, status = build_detector(
        pack,
        manifest,
        device=device,
        conf_threshold=getattr(spec, "conf_threshold", 0.25) if spec else 0.25,
    )
    run.status = status
    if detector is None:
        run.available = False
        run.notes.extend(status.notes or ["无可用感知模型"])
        for cand in candidates:
            dec = unavailable_decision(
                reason=InvalidReason.MODEL_UNAVAILABLE,
                notes=list(status.notes),
                t_start=float(cand.t_start),
                t_end=float(cand.t_end),
            )
            run.outcomes.append(
                PerceptionOutcome(
                    candidate=cand,
                    t0=float(cand.t_start),
                    decision=dec,
                    measurement=_to_measurement(dec),
                    notes=list(status.notes),
                )
            )
        run.elapsed_s = round(time.perf_counter() - t_all, 3)
        return run

    det_fps = float(getattr(route_spec, "detection_fps", None) or getattr(spec, "detection_fps", 12.0))
    det_width = int(getattr(route_spec, "detection_width", None) or getattr(spec, "detection_width", 960))
    det_width = max(320, min(det_width, profile.width))
    if status.engine == "yolox":
        # YOLOX 输入固定 640；解码到 960 只会多花 CPU，不会多保留有效像素。
        det_width = min(det_width, 640)
    tiling = bool(getattr(route_spec, "tiling", False))
    top_k = int(getattr(spec, "top_k_pairs", 3) if spec else 3)
    thresholds = DecisionThresholds(
        gap_zero_tol_px=float(getattr(spec, "gap_zero_tol_px", 2.0) if spec else 2.0),
        min_track_coverage=float(getattr(spec, "min_track_coverage", 0.70) if spec else 0.70),
        shrink_ratio=float(getattr(spec, "shrink_ratio", 0.5) if spec else 0.5),
        min_ttc_s=float(getattr(spec, "min_ttc_s", 1.5) if spec else 1.5),
    )
    store = TrackStore()
    route_id = scene.route_id if scene else "auto_unknown"
    model_ref = (
        f"{status.model_id}@{status.version}" if status.model_id else status.engine
    )

    from ..media.frames import decode_frames

    for cand in candidates:
        outcome = _analyze_one(
            video_path, profile, cand, pack,
            detector=detector,
            store=store,
            scene=scene,
            calibration=calibration,
            det_fps=det_fps,
            det_width=det_width,
            tiling=tiling,
            top_k=top_k,
            thresholds=thresholds,
            route_id=route_id,
            model_ref=model_ref,
            decode_frames=decode_frames,
        )
        run.outcomes.append(outcome)
        run.scene_cuts += outcome.scene_cuts
        for trk in outcome.all_tracks or outcome.tracks:
            if all(t.track_id != trk.track_id for t in run.tracks):
                run.tracks.append(trk)
        run.frames_analyzed += len(outcome.tracks[0].frames) if outcome.tracks else 0

    run.model_refs = [
        {
            "model_id": status.model_id or status.engine,
            "version": status.version or "0",
            "sha256": _entry_sha(manifest),
            "license": _entry_license(manifest),
            "status": "available",
        }
    ]
    run.notes.extend(status.notes or [])
    run.elapsed_s = round(time.perf_counter() - t_all, 3)
    if not run.tracks:
        run.notes.append(
            "候选窗内没有形成任何稳定轨迹：无法做接触测量（这不是“未接触”结论）"
        )
    return run


def _analyze_one(
    video_path,
    profile,
    cand,
    pack,
    *,
    detector: RoadUserDetector,
    store: TrackStore,
    scene,
    calibration,
    det_fps,
    det_width,
    tiling,
    top_k,
    thresholds,
    route_id,
    model_ref,
    decode_frames,
) -> PerceptionOutcome:
    t_a = max(0.0, round(float(cand.t_start), 3))
    span = max(0.5, float(cand.t_end) - t_a)
    notes: list[str] = []
    try:
        frames = decode_frames(
            video_path, t_a, span, fps=det_fps, width=det_width, gray=False
        )
    except Exception as exc:  # noqa: BLE001
        dec = unavailable_decision(
            reason=InvalidReason.MODEL_UNAVAILABLE,
            notes=[f"候选窗解码失败：{type(exc).__name__}"],
            t_start=t_a, t_end=float(cand.t_end),
        )
        return PerceptionOutcome(
            candidate=cand, t0=t_a, decision=dec, measurement=_to_measurement(dec),
            all_tracks=[], notes=list(dec.limitations),
        )
    if len(frames) < 3:
        dec = unavailable_decision(
            reason=InvalidReason.MODEL_UNAVAILABLE,
            notes=["候选窗可用帧不足 3：无法跟踪"],
            t_start=t_a, t_end=float(cand.t_end),
        )
        return PerceptionOutcome(
            candidate=cand, t0=t_a, decision=dec, measurement=_to_measurement(dec),
            all_tracks=[], notes=list(dec.limitations),
        )

    tracker = MultiObjectTracker(
        high_conf=float(getattr(getattr(pack, "perception", None), "high_conf", 0.5)),
        low_conf=float(getattr(getattr(pack, "perception", None), "low_conf", 0.12)),
        gmc=(scene is not None and scene.camera_mode.value in ("dashcam", "handheld", "ptz")),
    )
    tracker.store = store
    frame_indices: list[int] = []
    for i, frame in enumerate(frames):
        t_s = t_a + i / det_fps
        fidx = int(round(t_s * profile.fps))
        frame_indices.append(fidx)
        dets = (
            detector.detect_tiled(frame, t_s=t_s, frame_index=fidx, grid=2)
            if tiling else detector.detect(frame, t_s=t_s, frame_index=fidx)
        )
        tracker.step(frame, dets, t_s=t_s, frame_index=fidx)
    tracker.finish()
    notes.extend(tracker.notes)
    src_h, src_w = frames[0].shape[:2]
    models = tracks_to_models(
        list(tracker.store.tracks),
        fps=det_fps,
        source_model=model_ref,
        scene_route_id=route_id,
        scale_x=profile.width / max(1, src_w),
        scale_y=profile.height / max(1, src_h),
    )
    # 只保留与当前候选窗重叠的轨迹，避免把其他窗的轨迹重复带进结果
    models = [
        t for t in models
        if t.t_end >= t_a - 0.5 and t.t_start <= float(cand.t_end) + 0.5
    ]
    for trk in models:
        annotate_track(trk, calibration, fps=det_fps)

    ranked = rank_pairs(models)[: max(1, top_k)]
    if not ranked:
        dec = unavailable_decision(
            reason=InvalidReason.INSUFFICIENT_TRACK_COVERAGE,
            notes=["候选窗内没有可配对的两条轨迹"],
            t_start=t_a, t_end=float(cand.t_end),
            track_ids=[t.track_id for t in models[:2]],
        )
        return PerceptionOutcome(
            candidate=cand, t0=t_a, decision=dec, measurement=_to_measurement(dec),
            tracks=models, all_tracks=models, notes=notes + list(dec.limitations),
        )

    best: tuple[int, PerceptionOutcome] | None = None
    for a, b, _score in ranked:
        features = extract_pair_features(a, b, calibration, fps=det_fps)
        if features is None:
            continue
        height, width = frames[0].shape[:2]
        contact = analyze_pair(
            np.asarray(frames), frame_indices, a, b,
            scale_x=width / max(1, profile.width),
            scale_y=height / max(1, profile.height),
            sample_fps=det_fps,
        )
        dec = decide(
            features, contact, calibration,
            thresholds=thresholds,
            scene_route_id=route_id,
            event_type_id=_event_type_for(dec_state=None, classes=(a.class_name, b.class_name)),
        )
        if contact.impact_time_s is not None and (
            contact.impact_detected or dec.t_contact_est is not None
        ):
            dec.t_contact_est = round(contact.impact_time_s, 3)
        elif dec.t_contact_est is not None and contact.sample_times:
            dec.t_contact_est = round(contact.sample_times[contact.contact_index or 0], 3)
        _apply_visibility_penalty(dec, scene, profile, pack)
        measurement = _to_measurement(dec)
        boxes = _boxes_from_tracks([a, b])
        outcome = PerceptionOutcome(
            candidate=cand, t0=t_a, decision=dec, measurement=measurement,
            boxes=boxes, tracks=[a, b], all_tracks=models,
            pair_features=features, contact=contact,
            sample_fps=det_fps, scene_cuts=tracker.scene_cuts,
            notes=notes + contact.notes,
        )
        priority = _priority(dec)
        if best is None or priority > best[0]:
            best = (priority, outcome)
    if best is None:
        dec = unavailable_decision(
            reason=InvalidReason.INSUFFICIENT_TRACK_COVERAGE,
            notes=["轨迹对都无法计算时序特征"],
            t_start=t_a, t_end=float(cand.t_end),
        )
        return PerceptionOutcome(
            candidate=cand, t0=t_a, decision=dec, measurement=_to_measurement(dec),
            tracks=models, all_tracks=models, notes=notes,
        )
    return best[1]


def _apply_visibility_penalty(dec: EventDecision, scene, profile, pack) -> None:
    """夜间/低分辨率下调置信度，并写明原因；不把降级写成“无事故”。"""
    spec = getattr(pack, "perception", None)
    if spec is None:
        return
    penalty = 0.0
    reasons: list[str] = []
    if scene is not None and getattr(scene.day_night, "value", "") == "night":
        penalty += float(getattr(spec, "night_confidence_penalty", 0.15))
        reasons.append("夜间/低照度")
    if profile.is_below_720p:
        penalty += 0.10
        reasons.append(f"低分辨率 {profile.width}x{profile.height}")
    if penalty <= 0:
        return
    dec.confidence = round(max(0.0, dec.confidence - penalty), 3)
    dec.measurement.confidence = dec.confidence
    dec.limitations.append(
        "；".join(reasons) + f"：感知置信度下调 {penalty:.2f}，结论需人工复核"
    )


def _priority(dec: EventDecision) -> int:
    return {
        EventDecisionState.CONFIRMED_COLLISION: 5,
        EventDecisionState.SUSPECTED_COLLISION: 4,
        EventDecisionState.NEAR_MISS: 3,
        EventDecisionState.MEASUREMENT_INVALID: 2,
        EventDecisionState.NO_EVENT: 1,
    }[dec.state]


def _event_type_for(*, dec_state, classes: tuple[str, str]) -> str:
    # 类别只用于报告措辞；事件类型仍由测量状态决定。接触/接近按 collision 登记，
    # 未接触才按 near_miss；真正的 confirmed 由 P5 的测量门禁收口。
    if dec_state is EventDecisionState.NEAR_MISS:
        return "near_miss"
    return "collision"


def _to_measurement(dec: EventDecision) -> Measurement:
    ev: MeasurementEvidence = dec.measurement
    verdict = MeasurementVerdict.INVALID
    if dec.state in (
        EventDecisionState.CONFIRMED_COLLISION,
        EventDecisionState.SUSPECTED_COLLISION,
    ):
        verdict = MeasurementVerdict.COLLISION
    elif dec.state is EventDecisionState.NEAR_MISS:
        verdict = MeasurementVerdict.NEAR_MISS
    elif dec.state is EventDecisionState.NO_EVENT:
        verdict = MeasurementVerdict.NORMAL
    return Measurement(
        method=ev.method,
        verdict=verdict,
        dx_series=[],
        gap_series=list(ev.gap_series_px),
        gap_px_end=ev.gap_end_px,
        gap_px_min=ev.gap_min_px,
        impact_detected=ev.impact_detected,
        confidence=ev.confidence,
        notes="；".join(ev.notes + dec.limitations),
        engine="perception",
        validity=ev.validity,
        invalid_reason=ev.invalid_reason,
        track_ids=list(ev.pair_track_ids),
        metric_gap_min_m=ev.gap_min_m,
        metric_gap_end_m=ev.gap_end_m,
        ttc_min_s=ev.ttc_min_s,
        pet_s=ev.pet_s,
        metric_valid=ev.metric_valid,
        track_coverage=ev.track_coverage,
        identity_distinct=ev.identity_distinct,
        post_impact_cue=list(ev.post_impact_cue),
        impact_kind=ev.impact_kind,
    )


def _boxes_from_tracks(tracks: list[RoadUserTrack]) -> list:
    from ..pipeline.p5_annotate import BoxTrack

    out = []
    for trk in tracks:
        frames = trk.frames
        out.append(
            BoxTrack(
                role=f"目标{trk.track_id}",
                t0=frames[0].t_s,
                fps=_infer_fps(frames),
                boxes=[tuple(f.bbox) for f in frames],
                track_id=trk.track_id,
                class_name=trk.class_name,
                source="detector",
                quality=trk.quality.detection_support,
            )
        )
    return out


def _infer_fps(frames) -> float:
    if len(frames) < 2:
        return 10.0
    dt = np.median([b.t_s - a.t_s for a, b in zip(frames, frames[1:], strict=False)])
    return float(1.0 / dt) if dt > 1e-6 else 10.0


def _route_spec(pack, scene):
    if scene is None:
        return None
    for route in getattr(pack, "scene_routes", None) or []:
        if route.id == scene.route_id:
            return route
    return None


def _entry_sha(manifest) -> str:
    if manifest is None:
        return "0" * 64
    for e in manifest.models:
        if e.sha256:
            return e.sha256
    return "0" * 64


def _entry_license(manifest) -> str:
    if manifest is None:
        return "unknown"
    for e in manifest.models:
        if e.license:
            return e.license
    return "unknown"


# ---------------------------------------------------------------------------
def record_measurement(
    run: PerceptionRun,
    *,
    scene: SceneProfile,
    calibration: CalibrationProfile | None,
    run_id: str,
    video_id: str,
    generated_at: str,
) -> "object":
    """构造 `perception.json` 根对象（供 pipeline/perception_artifact 落盘）。"""
    from .geometry import default_calibration
    from .types import PerceptionRecord

    if calibration is None:
        calibration = default_calibration(scene.camera_mode)
    return PerceptionRecord(
        run_id=run_id,
        video_id=video_id,
        generated_at=generated_at,
        degraded=bool(scene.degraded),
        scene=scene,
        calibration=calibration,
        tracks=run.tracks,
        # 没有真实 track 对的 invalid 记录（模型不可用/无轨迹）不写入 perception.json：
        # 契约要求 pair_track_ids 是两条真实轨迹，填 0 占位等于伪造证据。
        measurements=[
            o.decision.measurement
            for o in run.outcomes
            if len(o.decision.measurement.pair_track_ids) == 2
            and all(i >= 1 for i in o.decision.measurement.pair_track_ids)
        ],
        model_refs=run.model_refs,
        notes=run.notes,
    )


def pair_geometry_for(a, b, calibration, *, fps: float):
    return pair_geometry(a, b, calibration, fps=fps)
