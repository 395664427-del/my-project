"""Cross-chunk anonymous tracklet/entity stitching for 043 T097.

This stage consumes ``detect_stage`` artifacts.  It never turns chunk-local IDs,
appearance embeddings or generic ReID scores into a unique identity.  An accepted
link is still a continuity *candidate*: it needs compatible source/content/timebase,
measured source-frame timing, temporal geometry and a motion-consistent transition.
Scene cuts, ID switches, explicit identity conflicts and duplicate media fail closed.

The T076 ``EntityRegistry`` remains the raw detection/tracklet/candidate ledger and
``EntityTimeline`` owns inferred occlusion/off-screen/reappearance transitions and
before/after merge evidence.  The stitched entities in this artifact are anonymous
candidate groups, not confirmed unique entities (``unique_entity_count=None``).

Synthetic fixtures can exercise these rules, but only independent real-media
validation can establish stitching or ReID quality.
"""
from __future__ import annotations

import bisect
import hashlib
import json
import math
import statistics
from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from ..agent.loop.timeline import EntityTimeline
from ..agent.session.entities import EntityRegistry
from ..media.source_frames import SourceFrameLocator
from . import quality as quality_mod
from .artifacts import ArtifactStore
from .stages import StageRun, stage_key
from .store import CatalogStore

STAGE_NAME = "stitch"
STAGE_VERSION = "1"
ARTIFACT = "entity_stitching"

DEFAULT_MAX_GAP_S = 2.0
DEFAULT_MAX_SIZE_RATIO = 1.8
DEFAULT_MAX_PREDICTION_ERROR_RATIO = 1.25
DEFAULT_MAX_TRAVEL_RATIO_PER_S = 4.0
DEFAULT_MIN_CONTINUITY_SCORE = 0.55
MAX_RIGHT_CANDIDATES = 8


class StitchUnavailable(RuntimeError):
    """Missing/invalid stitch input, with a bilingual machine-readable reason."""

    def __init__(self, code: str, zh: str, en: str) -> None:
        super().__init__(f"{code}: {zh} | {en}")
        self.code = code
        self.zh = zh
        self.en = en


def params_hash(
    *,
    max_gap_s: float = DEFAULT_MAX_GAP_S,
    max_size_ratio: float = DEFAULT_MAX_SIZE_RATIO,
    max_prediction_error_ratio: float = DEFAULT_MAX_PREDICTION_ERROR_RATIO,
    max_travel_ratio_per_s: float = DEFAULT_MAX_TRAVEL_RATIO_PER_S,
    min_continuity_score: float = DEFAULT_MIN_CONTINUITY_SCORE,
) -> str:
    """Return the complete deterministic association-parameter fingerprint."""
    return (
        f"max_gap_s={float(max_gap_s):g};max_size_ratio={float(max_size_ratio):g};"
        f"max_prediction_error_ratio={float(max_prediction_error_ratio):g};"
        f"max_travel_ratio_per_s={float(max_travel_ratio_per_s):g};"
        f"min_continuity_score={float(min_continuity_score):g}"
    )


def _reason(code: str) -> dict[str, str]:
    reasons = {
        "stitched_candidate": (
            "真实源帧时间、几何与运动一致；仅接受为匿名连续性候选",
            "Measured source timing, geometry and motion agree; accepted only as an "
            "anonymous continuity candidate",
        ),
        "source_frame_unverified": (
            "端点缺少可验证源帧/PTS/timebase，不能精确拼接",
            "An endpoint lacks verified source-frame/PTS/timebase evidence; precise "
            "stitching is forbidden",
        ),
        "duplicate_content": (
            "两个来源的内容哈希相同，是副本而非独立证据，不得拼接或增加独立计数",
            "The sources have the same content hash: they are copies, not independent "
            "evidence, and cannot be stitched or increase the independent count",
        ),
        "source_mismatch": (
            "来源或内容哈希不同，不能按同一连续实体拼接",
            "Source identity or content hash differs; continuous-entity stitching is forbidden",
        ),
        "timebase_mismatch": (
            "两段轨迹的 timebase 不同，不能直接比较运动与时间",
            "The tracklets use different timebases; motion and time cannot be compared directly",
        ),
        "id_switch": (
            "存在显式 ID switch，必须断裂，禁止合并",
            "An explicit ID switch requires a break; merging is forbidden",
        ),
        "identity_conflict": (
            "已有实体归属冲突，不能合并成同一匿名实体",
            "Existing entity assignments conflict; the tracklets cannot be merged",
        ),
        "scene_cut": (
            "两段之间存在场景切换，禁止跨切关联",
            "A scene cut lies between the segments; cross-cut association is forbidden",
        ),
        "gap_too_long": (
            "断档超过允许范围，保留断裂而不是强行恢复",
            "The temporal gap exceeds the configured limit; preserve the break",
        ),
        "overlap_requires_dedupe": (
            "跨块轨迹时间重叠，需先去重审查，不能当作前后连续段",
            "Cross-chunk tracklets overlap in time; review deduplication instead of "
            "treating them as consecutive segments",
        ),
        "scale_jump": (
            "目标尺度突变，存在身份切换风险，拒绝拼接",
            "The scale jump is an identity-switch risk; reject the stitch",
        ),
        "geometry_rejected": (
            "几何位置或运动预测不连续；外观/ReID 不能独立推翻该反证",
            "Geometry or motion prediction is discontinuous; appearance/ReID cannot "
            "independently override that counter-evidence",
        ),
        "motion_unavailable": (
            "轨迹点不足，无法估计运动；只保留候选，不自动拼接",
            "There are too few points to estimate motion; retain a candidate without stitching",
        ),
        "low_confidence": (
            "几何/运动/时间综合置信不足，只保留竞争候选",
            "Combined geometry/motion/temporal confidence is insufficient; retain a candidate",
        ),
        "competing_candidate": (
            "存在更强或一对多竞争关联，保留该候选但不自动拼接",
            "A stronger or one-to-many competing link exists; retain this candidate unstitched",
        ),
        "appearance_not_independent": (
            "只有外观/ReID 候选，没有独立几何运动证据，不能拼接",
            "Appearance/ReID alone has no independent geometric-motion support and cannot stitch",
        ),
    }
    zh, en = reasons.get(code, reasons["geometry_rejected"])
    return {"code": code, "zh": zh, "en": en}


def _locator(raw: Any) -> dict[str, Any] | None:
    if raw is None:
        return None
    try:
        model = raw if isinstance(raw, SourceFrameLocator) else SourceFrameLocator.model_validate(raw)
    except Exception:  # noqa: BLE001 - malformed timing is unverified, never guessed
        return None
    return model.model_dump(mode="json")


def _verified_locator(raw: Any) -> bool:
    return bool(
        isinstance(raw, Mapping)
        and raw.get("decode_status") == "decoded"
        and raw.get("clock_source") in {"decoded_pts", "packet_pts", "verified_cfr"}
        and raw.get("normalized_t_s") is not None
        and raw.get("source_id")
        and raw.get("timebase_id")
        and raw.get("timebase_version")
        and raw.get("boundary_eligible") is True
    )


def _number(value: Any, label: str) -> float:
    if isinstance(value, bool) or value is None:
        raise StitchUnavailable(
            "invalid_tracklet",
            f"{label} 必须是数值，收到 {value!r}",
            f"{label} must be numeric, got {value!r}",
        )
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise StitchUnavailable(
            "invalid_tracklet",
            f"{label} 必须是数值，收到 {value!r}",
            f"{label} must be numeric, got {value!r}",
        ) from exc
    if not math.isfinite(result):
        raise StitchUnavailable(
            "invalid_tracklet",
            f"{label} 必须是有限数值",
            f"{label} must be finite",
        )
    return result


@dataclass(frozen=True)
class _Point:
    t: float
    frame_no: int | None
    bbox: tuple[float, float, float, float]
    coordinate_space: str
    score: float
    observation_id: str
    detection_id: str
    source_frame: dict[str, Any] | None
    timing_verified: bool

    @property
    def center(self) -> tuple[float, float]:
        x1, y1, x2, y2 = self.bbox
        return (x1 + x2) / 2.0, (y1 + y2) / 2.0

    @property
    def diagonal(self) -> float:
        x1, y1, x2, y2 = self.bbox
        return math.hypot(x2 - x1, y2 - y1)


@dataclass(frozen=True)
class _Track:
    track_id: str
    chunk_index: int
    class_name: str
    points: tuple[_Point, ...]
    breaks: tuple[dict[str, Any], ...]
    source_id: str
    content_hash: str
    timebase_id: str
    timebase_version: str
    entity_id: str | None
    id_switch: bool

    @property
    def start(self) -> float:
        return self.points[0].t

    @property
    def end(self) -> float:
        return self.points[-1].t


def _point(raw: Mapping[str, Any], *, track_seq: int, point_seq: int) -> _Point:
    source_frame = _locator(raw.get("source_frame"))
    verified = _verified_locator(source_frame)
    raw_t = raw.get("t")
    if verified:
        t = _number(source_frame["normalized_t_s"], "source_frame.normalized_t_s")
        if raw_t is not None and abs(_number(raw_t, "box.t") - t) > 1e-3:
            verified = False
    elif raw_t is not None:
        t = _number(raw_t, "box.t")
    elif source_frame and source_frame.get("normalized_t_s") is not None:
        t = _number(source_frame["normalized_t_s"], "source_frame.normalized_t_s")
    else:
        raise StitchUnavailable(
            "source_frame_unverified",
            "检测框没有可用时间，且未提供可验证源帧",
            "The box has no usable time and no verified source frame",
        )
    if t < 0:
        raise StitchUnavailable(
            "invalid_tracklet", "轨迹时间不能为负", "Tracklet time cannot be negative",
        )
    try:
        bbox = (
            _number(raw["x1"], "box.x1"),
            _number(raw["y1"], "box.y1"),
            _number(raw["x2"], "box.x2"),
            _number(raw["y2"], "box.y2"),
        )
    except KeyError as exc:
        raise StitchUnavailable(
            "invalid_tracklet",
            f"检测框缺少坐标 {exc.args[0]}",
            f"The detection box lacks coordinate {exc.args[0]}",
        ) from exc
    if bbox[2] <= bbox[0] or bbox[3] <= bbox[1]:
        raise StitchUnavailable(
            "invalid_tracklet", "检测框坐标必须为正面积", "The detection box must have positive area",
        )
    frame_no: int | None = None
    if source_frame is not None:
        frame_no = int(source_frame["presentation_index"])
    elif isinstance(raw.get("frame_index"), int) and not isinstance(raw.get("frame_index"), bool):
        frame_no = int(raw["frame_index"])
    score = min(1.0, max(0.0, _number(raw.get("score", 0.5), "box.score")))
    coordinate_space = str(raw.get("coordinate_space") or "pixel_xyxy")
    if coordinate_space not in {"pixel_xyxy", "normalized_xyxy"}:
        raise StitchUnavailable(
            "invalid_tracklet",
            f"未知坐标系 {coordinate_space!r}",
            f"Unknown coordinate space {coordinate_space!r}",
        )
    return _Point(
        t=round(t, 6),
        frame_no=frame_no,
        bbox=bbox,
        coordinate_space=coordinate_space,
        score=score,
        observation_id=f"obs_trk{track_seq:04d}_pt{point_seq:04d}",
        detection_id=f"det_trk{track_seq:04d}_pt{point_seq:04d}",
        source_frame=source_frame,
        timing_verified=verified,
    )


def _flatten_tracks(payload: Mapping[str, Any]) -> tuple[list[_Track], list[dict[str, Any]]]:
    tracks: list[_Track] = []
    original_breaks: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for chunk_seq, raw_chunk in enumerate(payload.get("chunks") or []):
        if not isinstance(raw_chunk, Mapping):
            raise StitchUnavailable(
                "invalid_tracklet", "chunk 必须是对象", "Each chunk must be an object",
            )
        chunk_index = int(raw_chunk.get("index", chunk_seq))
        for raw_break in raw_chunk.get("breaks") or []:
            if isinstance(raw_break, Mapping):
                original_breaks.append({
                    **deepcopy(dict(raw_break)),
                    "reason_code": str(raw_break.get("reason_code") or raw_break.get("reason") or "break"),
                    "chunk_index": chunk_index,
                    "origin": "detect",
                })
        for raw_track in raw_chunk.get("tracks") or []:
            if not isinstance(raw_track, Mapping):
                continue
            track_id = str(raw_track.get("track_id") or "").strip()
            if not track_id or track_id in seen_ids:
                raise StitchUnavailable(
                    "invalid_tracklet",
                    f"tracklet ID 为空或重复：{track_id!r}",
                    f"Tracklet ID is empty or duplicated: {track_id!r}",
                )
            seen_ids.add(track_id)
            track_seq = len(tracks) + 1
            points = tuple(
                _point(box, track_seq=track_seq, point_seq=point_seq)
                for point_seq, box in enumerate(raw_track.get("boxes") or [], start=1)
                if isinstance(box, Mapping)
            )
            if not points:
                raise StitchUnavailable(
                    "invalid_tracklet",
                    f"轨迹 {track_id} 没有检测点",
                    f"Tracklet {track_id} has no detection points",
                )
            points = tuple(sorted(points, key=lambda item: (item.t, item.observation_id)))
            if len({point.t for point in points}) != len(points):
                raise StitchUnavailable(
                    "invalid_tracklet",
                    f"轨迹 {track_id} 同一时刻有重复点，需先去重",
                    f"Tracklet {track_id} has duplicate points at one instant; deduplicate first",
                )
            track_breaks = tuple(
                deepcopy(dict(item)) for item in (raw_track.get("breaks") or [])
                if isinstance(item, Mapping)
            )
            for raw_break in track_breaks:
                original_breaks.append({
                    **deepcopy(raw_break),
                    "reason_code": str(raw_break.get("reason_code") or raw_break.get("reason") or "break"),
                    "track_id": track_id,
                    "chunk_index": chunk_index,
                    "origin": "detect",
                })
            first_frame = points[0].source_frame or {}
            source_id = str(
                raw_track.get("source_id")
                or payload.get("source_id")
                or first_frame.get("source_id")
                or ""
            )
            content_hash = str(raw_track.get("content_hash") or payload.get("content_hash") or "")
            timebase_id = str(
                raw_track.get("timebase_id")
                or payload.get("timebase_id")
                or first_frame.get("timebase_id")
                or ""
            )
            timebase_version = str(
                raw_track.get("timebase_version")
                or payload.get("timebase_version")
                or first_frame.get("timebase_version")
                or ""
            )
            reasons = {
                str(item.get("reason") or "") for item in track_breaks
            }
            id_switch = bool(raw_track.get("id_switch")) or "id_switch" in reasons
            id_switch = id_switch or str(raw_track.get("status") or "") == "id_switch"
            tracks.append(_Track(
                track_id=track_id,
                chunk_index=chunk_index,
                class_name=str(raw_track.get("class_name") or raw_track.get("cls") or "object"),
                points=points,
                breaks=track_breaks,
                source_id=source_id,
                content_hash=content_hash,
                timebase_id=timebase_id,
                timebase_version=timebase_version,
                entity_id=(str(raw_track["entity_id"]) if raw_track.get("entity_id") else None),
                id_switch=id_switch,
            ))
    tracks.sort(key=lambda item: (item.start, item.track_id))
    return tracks, original_breaks


def _appearance_map(
    rows: Sequence[Mapping[str, Any]],
) -> dict[frozenset[str], dict[str, Any]]:
    result: dict[frozenset[str], dict[str, Any]] = {}
    for raw in rows:
        if not isinstance(raw, Mapping):
            continue
        left = str(raw.get("left_tracklet_id") or raw.get("a") or "")
        right = str(raw.get("right_tracklet_id") or raw.get("b") or "")
        if not left or not right or left == right:
            continue
        method = str(raw.get("method") or "appearance")
        if method not in {"appearance", "reid"}:
            method = "appearance"
        score = raw.get("score")
        result[frozenset({left, right})] = {
            "method": method,
            "score": None if score is None else min(1.0, max(0.0, float(score))),
            "evidence_ids": [str(item) for item in (raw.get("evidence_ids") or [])],
            "independent": False,
            "independent_evidence_count": 0,
            "role": "candidate_only",
        }
    return result


def _base_candidate(
    left: _Track,
    right: _Track,
    *,
    sequence: int,
    appearance: dict[str, Any] | None,
) -> dict[str, Any]:
    left_point = left.points[-1]
    right_point = right.points[0]
    evidence_ids = [left_point.observation_id, right_point.observation_id]
    if appearance:
        evidence_ids.extend(appearance["evidence_ids"])
    evidence_ids = list(dict.fromkeys(item for item in evidence_ids if item))
    return {
        "candidate_id": f"stc_{sequence:06d}",
        "left_tracklet_id": left.track_id,
        "right_tracklet_id": right.track_id,
        "method": "cross_chunk_geometry_motion.v1",
        "status": "candidate",
        "reason_code": "low_confidence",
        "reason": _reason("low_confidence"),
        "confidence": None,
        "evidence_ids": evidence_ids,
        "identity_assertion": False,
        "independent": False,
        "independent_evidence_count": 0,
        "basis": {
            "content_hash": {
                "left": left.content_hash,
                "right": right.content_hash,
            },
            "source_ids": [left.source_id, right.source_id],
            "timebase": {
                "left": [left.timebase_id, left.timebase_version],
                "right": [right.timebase_id, right.timebase_version],
            },
            "source_frames": [left_point.source_frame, right_point.source_frame],
            "appearance": appearance,
        },
    }


def _reject(candidate: dict[str, Any], code: str) -> dict[str, Any]:
    candidate["status"] = "rejected"
    candidate["reason_code"] = code
    candidate["reason"] = _reason(code)
    candidate["confidence"] = 0.0
    return candidate


def _velocity(track: _Track) -> tuple[float, float] | None:
    points = track.points[-4:]
    if len(points) < 2:
        return None
    xs: list[float] = []
    ys: list[float] = []
    for left, right in zip(points, points[1:], strict=False):
        elapsed = right.t - left.t
        if elapsed <= 0:
            continue
        lx, ly = left.center
        rx, ry = right.center
        xs.append((rx - lx) / elapsed)
        ys.append((ry - ly) / elapsed)
    if not xs:
        return None
    return float(statistics.median(xs)), float(statistics.median(ys))


def _evaluate_pair(
    left: _Track,
    right: _Track,
    *,
    sequence: int,
    appearance: dict[str, Any] | None,
    scene_cuts: Sequence[float],
    max_gap_s: float,
    max_size_ratio: float,
    max_prediction_error_ratio: float,
    max_travel_ratio_per_s: float,
    min_continuity_score: float,
) -> dict[str, Any]:
    candidate = _base_candidate(left, right, sequence=sequence, appearance=appearance)
    if left.id_switch or right.id_switch:
        return _reject(candidate, "id_switch")
    if left.entity_id and right.entity_id and left.entity_id != right.entity_id:
        return _reject(candidate, "identity_conflict")
    if left.source_id != right.source_id or left.content_hash != right.content_hash:
        if left.content_hash and left.content_hash == right.content_hash:
            return _reject(candidate, "duplicate_content")
        return _reject(candidate, "source_mismatch")
    if (
        left.timebase_id != right.timebase_id
        or left.timebase_version != right.timebase_version
    ):
        return _reject(candidate, "timebase_mismatch")
    left_point = left.points[-1]
    right_point = right.points[0]
    if not left_point.timing_verified or not right_point.timing_verified:
        return _reject(candidate, "source_frame_unverified")
    if any(left.end - 1e-6 <= cut <= right.start + 1e-6 for cut in scene_cuts):
        return _reject(candidate, "scene_cut")
    gap = right.start - left.end
    if gap < -1e-6:
        return _reject(candidate, "overlap_requires_dedupe")
    if gap > max_gap_s + 1e-9:
        return _reject(candidate, "gap_too_long")
    if left.class_name != right.class_name:
        candidate["reason_code"] = "class_mismatch"
        candidate["reason"] = {
            "code": "class_mismatch",
            "zh": "检测类别不同，不能仅凭外观合并",
            "en": "Detection classes differ; appearance alone cannot merge them",
        }
        candidate["status"] = "rejected"
        candidate["confidence"] = 0.0
        return candidate
    if left_point.coordinate_space != right_point.coordinate_space:
        return _reject(candidate, "geometry_rejected")

    scale = max((left_point.diagonal + right_point.diagonal) / 2.0, 1e-9)
    size_ratio = max(left_point.diagonal, right_point.diagonal) / max(
        min(left_point.diagonal, right_point.diagonal), 1e-9,
    )
    if size_ratio > max_size_ratio:
        return _reject(candidate, "scale_jump")
    lx, ly = left_point.center
    rx, ry = right_point.center
    direct_distance = math.hypot(rx - lx, ry - ly)
    velocity = _velocity(left)
    if velocity is None:
        candidate["reason_code"] = "motion_unavailable"
        candidate["reason"] = _reason("motion_unavailable")
        candidate["basis"]["motion"] = {"velocity_px_s": None, "status": "unavailable"}
        return candidate
    vx, vy = velocity
    predicted_x = lx + vx * gap
    predicted_y = ly + vy * gap
    prediction_error = math.hypot(rx - predicted_x, ry - predicted_y)
    candidate["basis"]["geometry"] = {
        "coordinate_space": left_point.coordinate_space,
        "distance": round(direct_distance, 6),
        "prediction_error": round(prediction_error, 6),
        "size_ratio": round(size_ratio, 6),
        "scale": round(scale, 6),
        "max_prediction_error": round(scale * max_prediction_error_ratio, 6),
        "max_travel": round(scale * (1.0 + max_travel_ratio_per_s * gap), 6),
    }
    candidate["basis"]["motion"] = {
        "velocity_px_s": [round(vx, 6), round(vy, 6)],
        "predicted_center": [round(predicted_x, 6), round(predicted_y, 6)],
        "actual_center": [round(rx, 6), round(ry, 6)],
        "gap_s": round(gap, 6),
        "status": "measured_from_source_frames",
    }
    if (
        prediction_error > scale * max_prediction_error_ratio
        or direct_distance > scale * (1.0 + max_travel_ratio_per_s * gap)
    ):
        return _reject(candidate, "geometry_rejected")

    geometry_score = 1.0 / (1.0 + prediction_error / scale)
    motion_score = 1.0 / (1.0 + abs(direct_distance - math.hypot(vx, vy) * gap) / scale)
    temporal_score = max(0.0, 1.0 - gap / max(max_gap_s, 1e-9))
    confidence = round(min(1.0, max(
        0.0, 0.6 * geometry_score + 0.25 * motion_score + 0.15 * temporal_score,
    )), 6)
    candidate["confidence"] = confidence
    candidate["basis"]["score_components"] = {
        "geometry": round(geometry_score, 6),
        "motion": round(motion_score, 6),
        "temporal": round(temporal_score, 6),
        "appearance_independent_weight": 0.0,
    }
    if confidence < min_continuity_score:
        return candidate
    candidate["status"] = "accepted"
    candidate["reason_code"] = "stitched_candidate"
    candidate["reason"] = _reason("stitched_candidate")
    return candidate


def _candidate_pairs(tracks: Sequence[_Track]) -> list[tuple[_Track, _Track]]:
    """Bound association work per left track while retaining the nearest long gap."""
    ordered = sorted(tracks, key=lambda item: (item.start, item.track_id))
    starts = [item.start for item in ordered]
    pairs: dict[tuple[str, str], tuple[_Track, _Track]] = {}
    for left in ordered:
        position = bisect.bisect_left(starts, left.end)
        begin = max(0, position - 1)
        end = min(len(ordered), position + MAX_RIGHT_CANDIDATES)
        for right in ordered[begin:end]:
            if right is left or right.chunk_index == left.chunk_index:
                continue
            if (right.start, right.track_id) < (left.start, left.track_id):
                continue
            key = (left.track_id, right.track_id)
            pairs[key] = (left, right)
    return [pairs[key] for key in sorted(pairs)]


def _resolve_competition(candidates: list[dict[str, Any]]) -> None:
    provisional = [item for item in candidates if item["status"] == "accepted"]
    best_left: dict[str, dict[str, Any]] = {}
    best_right: dict[str, dict[str, Any]] = {}
    for item in provisional:
        for target, key in (
            (best_left, item["left_tracklet_id"]),
            (best_right, item["right_tracklet_id"]),
        ):
            current = target.get(key)
            if current is None or (
                float(item["confidence"]), item["candidate_id"]
            ) > (float(current["confidence"]), current["candidate_id"]):
                target[key] = item
    for item in provisional:
        if (
            best_left[item["left_tracklet_id"]] is not item
            or best_right[item["right_tracklet_id"]] is not item
        ):
            item["status"] = "candidate"
            item["reason_code"] = "competing_candidate"
            item["reason"] = _reason("competing_candidate")


def _groups(tracks: Sequence[_Track], candidates: Sequence[dict[str, Any]]) -> list[list[_Track]]:
    by_id = {track.track_id: track for track in tracks}
    parent = {track.track_id: track.track_id for track in tracks}

    def find(track_id: str) -> str:
        while parent[track_id] != track_id:
            parent[track_id] = parent[parent[track_id]]
            track_id = parent[track_id]
        return track_id

    def union(left: str, right: str) -> None:
        left_root, right_root = find(left), find(right)
        if left_root == right_root:
            return
        first, second = sorted((left_root, right_root))
        parent[second] = first

    for item in candidates:
        if item["status"] == "accepted":
            union(item["left_tracklet_id"], item["right_tracklet_id"])
    grouped: dict[str, list[_Track]] = {}
    for track in tracks:
        grouped.setdefault(find(track.track_id), []).append(track)
    result = list(grouped.values())
    for members in result:
        members.sort(key=lambda item: (item.start, item.track_id))
        for member in members:
            assert member.track_id in by_id
    result.sort(key=lambda members: (members[0].start, members[0].track_id))
    return result


def _recovery_state(track: _Track, from_s: float, to_s: float) -> str:
    for item in track.breaks:
        reason = str(item.get("reason") or "").lower()
        try:
            start = float(item.get("from_s", item.get("at_s", from_s)))
            end = float(item.get("to_s", to_s))
        except (TypeError, ValueError):
            start, end = from_s, to_s
        if start <= from_s + 1e-3 and end >= to_s - 1e-3 and "offscreen" in reason:
            return "offscreen"
    return "occluded"


def _base_timeline(track: _Track, entity_id: str) -> EntityTimeline:
    timeline = EntityTimeline(entity_id, track_ids=[track.track_id])
    first = track.points[0]
    timeline.add(
        "appearing", t=first.t, confidence=first.score, evidence=[first.observation_id],
        source="observed", track_id=track.track_id,
        note_zh="真实检测点上的匿名轨迹出现",
        note_en="Anonymous tracklet appearance at an actual detection point",
    )
    deltas = [
        right.t - left.t for left, right in zip(track.points, track.points[1:], strict=False)
        if right.t > left.t
    ]
    ordinary_delta = statistics.median(deltas) if deltas else 0.0
    previous = first
    for index, point in enumerate(track.points[1:], start=1):
        gap = point.t - previous.t
        is_gap = bool(deltas and gap > max(0.25, 2.0 * ordinary_delta))
        if is_gap:
            state = _recovery_state(track, previous.t, point.t)
            timeline.add(
                state,
                t=(previous.t + point.t) / 2.0,
                confidence=min(previous.score, point.score),
                evidence=[previous.observation_id, point.observation_id],
                source="inferred",
                note_zh="同轨内部断档，遮挡/离画状态为推断，不是连续可见",
                note_en="Internal track gap: occlusion/off-screen state is inferred, not continuously visible",
            )
            timeline.add(
                "reappeared",
                t=point.t,
                confidence=min(previous.score, point.score),
                evidence=[point.observation_id],
                source="inferred",
                note_zh="断档后的恢复为候选推断",
                note_en="Recovery after the gap is an inferred candidate",
            )
        elif index == 1 or timeline.current_state in {"appearing", "reappeared"}:
            timeline.add(
                "visible", t=point.t, confidence=point.score, evidence=[point.observation_id],
                source="observed", track_id=track.track_id,
                note_zh="连续检测支持可见状态",
                note_en="Consecutive detections support the visible state",
            )
        previous = point
    return timeline


def _timelines(
    groups: Sequence[Sequence[_Track]],
    entity_ids: Mapping[str, str],
    candidates: Sequence[dict[str, Any]],
) -> list[dict[str, Any]]:
    accepted = {
        (item["left_tracklet_id"], item["right_tracklet_id"]): item
        for item in candidates if item["status"] == "accepted"
    }
    result: list[dict[str, Any]] = []
    for members in groups:
        entity_id = entity_ids[members[0].track_id]
        base = {track.track_id: _base_timeline(track, entity_id) for track in members}
        current = base[members[0].track_id]
        consumed = {members[0].track_id}
        while True:
            following = next(
                (
                    (left, right) for (left, right) in accepted
                    if left == current.track_ids[-1] or (
                        left in consumed and right not in consumed
                    )
                ),
                None,
            )
            if following is None:
                break
            left_id, right_id = following
            if right_id in consumed:
                break
            link = accepted[(left_id, right_id)]
            left_track = next(track for track in members if track.track_id == left_id)
            right_track = next(track for track in members if track.track_id == right_id)
            left_point = left_track.points[-1]
            right_point = right_track.points[0]
            state = _recovery_state(left_track, left_point.t, right_point.t)
            current.add(
                state,
                t=(left_point.t + right_point.t) / 2.0,
                confidence=min(left_point.score, right_point.score),
                evidence=[left_point.observation_id, right_point.observation_id],
                source="inferred",
                note_zh=f"跨块断档按 {state} 推断，不能写成连续可见",
                note_en=f"The cross-chunk gap is inferred as {state}, not continuous visibility",
            )
            current.merge(
                base[right_id],
                rule="cross_chunk_geometry_motion.v1",
                merge_score=float(link["confidence"]),
                evidence=[left_point.observation_id, right_point.observation_id],
                track_ids=[right_id],
                cross_shot=False,
                note_zh="跨块几何/运动候选拼接；不是唯一身份确认",
                note_en="Cross-chunk geometry/motion candidate stitch; not a unique identity confirmation",
            )
            consumed.add(right_id)
        result.append(current.to_versioned_dict())
    return result


def _snapshot(
    *,
    label: str,
    revision: int,
    entities: Sequence[Mapping[str, Any]],
    candidates: Sequence[Mapping[str, Any]],
    breaks: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    return {
        "label": label,
        "revision": int(revision),
        "entities": deepcopy(list(entities)),
        "continuity_candidates": deepcopy(list(candidates)),
        "breaks": deepcopy(list(breaks)),
    }


def _method_ref(parameters: str) -> dict[str, Any]:
    return {
        "capability_id": "catalog.stitch",
        "capability_version": STAGE_VERSION,
        "provider_id": "panoptes.catalog",
        "provider_version": STAGE_VERSION,
        "parameters_hash": parameters,
    }


def build_artifact(
    tracks: Mapping[str, Any],
    *,
    max_gap_s: float = DEFAULT_MAX_GAP_S,
    max_size_ratio: float = DEFAULT_MAX_SIZE_RATIO,
    max_prediction_error_ratio: float = DEFAULT_MAX_PREDICTION_ERROR_RATIO,
    max_travel_ratio_per_s: float = DEFAULT_MAX_TRAVEL_RATIO_PER_S,
    min_continuity_score: float = DEFAULT_MIN_CONTINUITY_SCORE,
    appearance_candidates: Sequence[Mapping[str, Any]] = (),
    previous: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build an auditable candidate-entity graph from a detect/tracks artifact."""
    if not isinstance(tracks, Mapping):
        raise StitchUnavailable(
            "tracks_required", "tracks 产物必须是对象", "The tracks artifact must be an object",
        )
    numeric = [max_gap_s, max_size_ratio, max_prediction_error_ratio, max_travel_ratio_per_s]
    if any(not math.isfinite(float(value)) or float(value) <= 0 for value in numeric):
        raise ValueError("stitch thresholds must be finite and positive")
    if not 0.0 <= float(min_continuity_score) <= 1.0:
        raise ValueError("min_continuity_score must be in [0, 1]")
    parameters = params_hash(
        max_gap_s=max_gap_s,
        max_size_ratio=max_size_ratio,
        max_prediction_error_ratio=max_prediction_error_ratio,
        max_travel_ratio_per_s=max_travel_ratio_per_s,
        min_continuity_score=min_continuity_score,
    )
    track_rows, original_breaks = _flatten_tracks(tracks)
    appearances = _appearance_map(appearance_candidates)
    scene_cuts = sorted({
        float(item["at_s"]) for item in original_breaks
        if item.get("reason") == "scene_cut" and item.get("at_s") is not None
    })
    candidates: list[dict[str, Any]] = []
    for sequence, (left, right) in enumerate(_candidate_pairs(track_rows), start=1):
        candidates.append(_evaluate_pair(
            left,
            right,
            sequence=sequence,
            appearance=appearances.get(frozenset({left.track_id, right.track_id})),
            scene_cuts=scene_cuts,
            max_gap_s=float(max_gap_s),
            max_size_ratio=float(max_size_ratio),
            max_prediction_error_ratio=float(max_prediction_error_ratio),
            max_travel_ratio_per_s=float(max_travel_ratio_per_s),
            min_continuity_score=float(min_continuity_score),
        ))
    _resolve_competition(candidates)

    breaks = deepcopy(original_breaks)
    for item in candidates:
        if item["status"] != "rejected":
            continue
        left = next(track for track in track_rows if track.track_id == item["left_tracklet_id"])
        right = next(track for track in track_rows if track.track_id == item["right_tracklet_id"])
        breaks.append({
            **deepcopy(item),
            "break_id": f"brk_{item['candidate_id']}",
            "scope": "cross_chunk",
            "at_s": round((left.end + right.start) / 2.0, 6),
            "from_s": left.end,
            "to_s": right.start,
        })

    registry = EntityRegistry()
    for track in track_rows:
        registry.register_tracklet(
            track.track_id,
            evidence_ids=tuple(point.observation_id for point in track.points),
            status="id_switch" if track.id_switch else "candidate",
        )
        for point in track.points:
            registry.register_detection(
                point.detection_id,
                tracklet_id=track.track_id,
                evidence_id=point.observation_id,
                t=point.t,
            )
    for item in candidates:
        appearance = item["basis"].get("appearance")
        if item["status"] == "rejected" and not appearance:
            continue
        method = "tracking"
        if item["status"] == "rejected" and appearance:
            method = appearance["method"]
        registry.propose_continuity(
            item["left_tracklet_id"],
            item["right_tracklet_id"],
            method=method,
            evidence_ids=tuple(item["evidence_ids"]),
            score=item["confidence"],
            id_switch=item["reason_code"] == "id_switch",
        )

    grouped = _groups(track_rows, candidates)
    entity_ids = {
        members[0].track_id: f"ent_cand_{index:04d}"
        for index, members in enumerate(grouped, start=1)
    }
    track_entity = {
        track.track_id: entity_ids[members[0].track_id]
        for members in grouped for track in members
    }
    rejected_by_track: dict[str, set[str]] = {track.track_id: set() for track in track_rows}
    for item in candidates:
        if item["status"] == "rejected":
            rejected_by_track[item["left_tracklet_id"]].add(item["reason_code"])
            rejected_by_track[item["right_tracklet_id"]].add(item["reason_code"])

    entities: list[dict[str, Any]] = []
    before_entities: list[dict[str, Any]] = []
    tracklet_rows: list[dict[str, Any]] = []
    for index, members in enumerate(grouped, start=1):
        entity_id = entity_ids[members[0].track_id]
        points = [point for track in members for point in track.points]
        evidence_ids = [point.observation_id for point in points]
        appearance_ids = [
            item["candidate_id"] for item in candidates
            if item["basis"].get("appearance")
            and {item["left_tracklet_id"], item["right_tracklet_id"]}.issubset(
                {track.track_id for track in members}
            )
        ]
        continuity = "continuous"
        if len(members) > 1:
            continuity = "candidate"
        elif any(track.id_switch for track in members):
            continuity = "broken"
        elif rejected_by_track[members[0].track_id]:
            continuity = "broken"
        elif members[0].breaks or len(track_rows) > 1:
            continuity = "unknown"
        entity = {
            "entity_id": entity_id,
            "video_id": members[0].source_id,
            "cls": members[0].class_name,
            "anonymous_label": {
                "zh": f"匿名候选实体 {index}",
                "en": f"Anonymous candidate entity {index}",
            },
            "first_t": min(point.t for point in points),
            "last_t": max(point.t for point in points),
            "tracklet_ids": [track.track_id for track in members],
            "appearance_candidate_ids": appearance_ids,
            "merged_into": None,
            "continuity": continuity,
            "evidence_ids": evidence_ids,
            "identity_claim_prohibited": True,
        }
        entities.append(entity)
    for index, track in enumerate(track_rows, start=1):
        before_entities.append({
            "entity_id": f"ent_before_{index:04d}",
            "video_id": track.source_id,
            "cls": track.class_name,
            "anonymous_label": {
                "zh": f"拼接前匿名轨迹 {index}",
                "en": f"Anonymous pre-stitch tracklet {index}",
            },
            "first_t": track.start,
            "last_t": track.end,
            "tracklet_ids": [track.track_id],
            "appearance_candidate_ids": [],
            "merged_into": None,
            "continuity": "unknown",
            "evidence_ids": [point.observation_id for point in track.points],
            "identity_claim_prohibited": True,
        })
    for track in track_rows:
        related = [
            item for item in candidates
            if track.track_id in {item["left_tracklet_id"], item["right_tracklet_id"]}
        ]
        status = "candidate"
        if track.id_switch or rejected_by_track[track.track_id] & {
            "id_switch", "identity_conflict", "scene_cut", "source_mismatch",
        }:
            status = "broken"
        elif any(item["status"] == "accepted" for item in related):
            status = "merged"
        tracklet_rows.append({
            "tracklet_id": track.track_id,
            "entity_id": track_entity[track.track_id],
            "video_id": track.source_id,
            "points": [{
                "t": point.t,
                "frame_no": point.frame_no,
                "bbox": list(point.bbox),
                "coordinate_space": point.coordinate_space,
            } for point in track.points],
            "observation_ids": [point.observation_id for point in track.points],
            "status": status,
            "continuity_candidates": [{
                "to_tracklet_id": (
                    item["right_tracklet_id"]
                    if item["left_tracklet_id"] == track.track_id
                    else item["left_tracklet_id"]
                ),
                "method": _method_ref(parameters),
                "evidence_ids": list(item["evidence_ids"]),
                "confidence": item["confidence"],
                "status": item["status"],
                "cross_shot": False,
                "cross_source": track.source_id != next(
                    other.source_id for other in track_rows
                    if other.track_id in {item["left_tracklet_id"], item["right_tracklet_id"]}
                    and other.track_id != track.track_id
                ),
                "identity_assertion": False,
            } for item in related],
        })

    timelines = _timelines(grouped, entity_ids, candidates)
    graph_timelines = []
    for timeline in timelines:
        for transition in timeline["transitions"]:
            graph_timelines.append({
                "entity_id": timeline["entity_id"],
                "state": transition["state"],
                "t": transition["t"],
                "evidence_ids": list(transition["evidence"]),
                "confidence": transition["confidence"],
                "base_confidence": transition["base_confidence"],
                "source": transition["source"],
                "cross_shot": transition["cross_shot"],
                "note": {
                    "code": "timeline_transition",
                    "text": {
                        "zh": transition["note_zh"] or "匿名实体时间线迁移",
                        "en": transition["note_en"] or "Anonymous entity timeline transition",
                    },
                    "evidence_ids": list(transition["evidence"]),
                },
            })

    source_ids = sorted({track.source_id for track in track_rows if track.source_id})
    content_hashes = sorted({track.content_hash for track in track_rows if track.content_hash})
    independent_source_count = len(content_hashes)
    source_independence = {
        "source_count": len(source_ids),
        "independent_source_count": independent_source_count,
        "duplicate_source_count": max(0, len(source_ids) - independent_source_count),
        "content_hashes": content_hashes,
    }
    all_points = [point for track in track_rows for point in track.points]
    located = sum(point.source_frame is not None for point in all_points)
    verified = sum(point.timing_verified for point in all_points)
    timebases = {
        (track.timebase_id, track.timebase_version) for track in track_rows
        if track.timebase_id and track.timebase_version
    }
    timing_status = "unverified"
    if all_points and verified == len(all_points) and len(source_ids) == 1 and len(timebases) == 1:
        timing_status = "verified"
    elif verified:
        timing_status = "partial"
    source_timing = {
        "source_id": source_ids[0] if len(source_ids) == 1 else "",
        "timebase_id": next(iter(timebases))[0] if len(timebases) == 1 else "",
        "timebase_version": next(iter(timebases))[1] if len(timebases) == 1 else "",
        "located_frames": located,
        "verified_frames": verified,
        "status": timing_status,
    }

    previous_revision = int(previous.get("revision") or 0) if previous else 0
    revision = previous_revision + 1
    before = _snapshot(
        label="before", revision=0, entities=before_entities,
        candidates=[], breaks=original_breaks,
    )
    if previous and previous.get("versions"):
        versions = deepcopy(list(previous["versions"]))
        before = deepcopy(versions[-1])
    else:
        versions = [before]
    accepted_count = sum(item["status"] == "accepted" for item in candidates)
    artifact: dict[str, Any] = {
        "method": "catalog.cross_chunk_stitch.v1",
        "revision": revision,
        "supersedes": [previous_revision] if previous_revision else [],
        "parameters": parameters,
        "content_hash": str(tracks.get("content_hash") or ""),
        "source_timing": source_timing,
        "source_independence": source_independence,
        "tracks_count": len(track_rows),
        "candidate_entity_count": len(entities),
        "accepted_links_count": accepted_count,
        "breaks_count": len(breaks),
        "entities": entities,
        "tracklets": tracklet_rows,
        "continuity_candidates": candidates,
        "breaks": breaks,
        "timelines": timelines,
        "entity_registry": registry.to_dict(),
        "count_semantics": {
            "detection_count": len(all_points),
            "unique_tracklet_count": len(track_rows),
            "candidate_entity_count": len(entities),
            "dedupe_policy": "verified_geometry_motion_candidates.v1",
            "fragmentation_policy": "hard_conflicts_and_unresolved_links_stay_broken.v1",
        },
        "note_zh": (
            "跨块结果仅为匿名连续性候选；接受链接需要真实源帧/timebase、几何与运动，"
            "外观/ReID 不是独立证据；ID switch、场景切换、身份冲突和副本不得合并"
        ),
        "note_en": (
            "Cross-chunk outputs are anonymous continuity candidates only. Accepted links "
            "require measured source timing, geometry and motion. Appearance/ReID is not "
            "independent evidence. ID switches, scene cuts, identity conflicts and copies "
            "are never merged"
        ),
    }
    artifact["entity_graph"] = {
        "entity_graph_id": "eg_catalog_cross_chunk",
        "investigation_id": "inv_catalog_build",
        "revision": revision,
        "as_of": quality_mod.utc_now(),
        "status": "active",
        "entities": deepcopy(entities),
        "tracklets": deepcopy(tracklet_rows),
        "regions": [],
        "timelines": graph_timelines,
        "instances": [],
        "relation_ids": [],
        "count_semantics": deepcopy(artifact["count_semantics"]),
    }
    after = _snapshot(
        label="after", revision=revision, entities=entities,
        candidates=candidates, breaks=breaks,
    )
    versions.append(after)
    artifact["versions"] = versions
    artifact["before"] = before
    artifact["after"] = after
    return artifact


def quality_checks(artifact: Mapping[str, Any]) -> list[quality_mod.QualityCheck]:
    """Fail if accounting or accepted-link evidence is incomplete, not merely uncertain."""
    candidates = list(artifact.get("continuity_candidates") or [])
    accepted = [item for item in candidates if item.get("status") == "accepted"]
    evidence_ok = all(
        item.get("identity_assertion") is False
        and item.get("independent_evidence_count") == 0
        and len((item.get("basis") or {}).get("source_frames") or []) == 2
        and all(_verified_locator(frame) for frame in item["basis"]["source_frames"])
        and (item.get("basis") or {}).get("motion", {}).get("status") == "measured_from_source_frames"
        for item in accepted
    )
    assigned = sum(len(item.get("tracklet_ids") or []) for item in artifact.get("entities") or [])
    tracks_count = int(artifact.get("tracks_count") or 0)
    versions = list(artifact.get("versions") or [])
    return [
        quality_mod.QualityCheck(
            name="stitch_nonempty",
            ok=tracks_count > 0,
            value=float(tracks_count),
            threshold=1.0,
            unit="tracklets",
            note_zh="没有轨迹时不能宣称 stitching 已完成",
            note_en="No tracklets cannot be reported as completed stitching",
        ),
        quality_mod.QualityCheck(
            name="stitch_accepted_evidence",
            ok=evidence_ok,
            value=float(len(accepted)),
            threshold=None,
            unit="links",
            note_zh="每条接受链接必须有双侧真实源帧、运动与匿名候选声明",
            note_en="Every accepted link needs two verified source frames, motion and anonymous-candidate semantics",
        ),
        quality_mod.QualityCheck(
            name="stitch_tracklet_accounting",
            ok=tracks_count > 0 and assigned == tracks_count,
            value=float(assigned),
            threshold=float(tracks_count),
            unit="tracklets",
            note_zh="每条原始 tracklet 必须且只能归属一个候选组",
            note_en="Every source tracklet must belong to exactly one candidate group",
        ),
        quality_mod.QualityCheck(
            name="stitch_version_audit",
            ok=bool(versions) and versions[0].get("label") == "before"
            and versions[-1].get("label") == "after"
            and bool(artifact.get("before")) and bool(artifact.get("after")),
            value=float(len(versions)),
            threshold=2.0,
            unit="versions",
            note_zh="拼接前后版本与合并证据必须保留",
            note_en="Before/after versions and merge evidence must be retained",
        ),
    ]


def run_stitch(
    store: CatalogStore,
    artifacts: ArtifactStore,
    *,
    content_hash: str = "",
    tracks_payload: Mapping[str, Any] | None = None,
    max_gap_s: float = DEFAULT_MAX_GAP_S,
    max_size_ratio: float = DEFAULT_MAX_SIZE_RATIO,
    max_prediction_error_ratio: float = DEFAULT_MAX_PREDICTION_ERROR_RATIO,
    max_travel_ratio_per_s: float = DEFAULT_MAX_TRAVEL_RATIO_PER_S,
    min_continuity_score: float = DEFAULT_MIN_CONTINUITY_SCORE,
    appearance_candidates: Sequence[Mapping[str, Any]] = (),
) -> StageRun:
    """Run/resume the stitch stage, retaining the prior artifact on a new revision."""
    payload = tracks_payload if tracks_payload is not None else artifacts.payload("tracks")
    if payload is None:
        raise StitchUnavailable(
            "tracks_required",
            "缺少 detect/tracks 产物，不能执行跨块拼接",
            "The detect/tracks artifact is missing; cross-chunk stitching cannot run",
        )
    detect_record = store.stage("detect")
    if tracks_payload is None and detect_record is not None and not detect_record.ok:
        raise StitchUnavailable(
            "detect_not_ready",
            "detect stage 未 ready，不能消费其轨迹",
            "The detect stage is not ready; its tracklets cannot be consumed",
        )
    sha = str(content_hash or payload.get("content_hash") or "")
    payload_sha = str(payload.get("content_hash") or "")
    if content_hash and payload_sha and str(content_hash) != payload_sha:
        raise StitchUnavailable(
            "content_hash_mismatch",
            "调用参数与 tracks 产物的内容哈希不一致，拒绝跨来源拼接",
            "The call argument and tracks artifact content hashes differ; refuse cross-source stitching",
        )
    if not sha:
        raise StitchUnavailable(
            "content_hash_required",
            "跨块拼接需要内容哈希，不能用文件名代替",
            "Cross-chunk stitching requires a content hash; a filename is not a substitute",
        )
    parameters = params_hash(
        max_gap_s=max_gap_s,
        max_size_ratio=max_size_ratio,
        max_prediction_error_ratio=max_prediction_error_ratio,
        max_travel_ratio_per_s=max_travel_ratio_per_s,
        min_continuity_score=min_continuity_score,
    )
    appearance_raw = json.dumps(list(appearance_candidates), ensure_ascii=False, sort_keys=True, default=str)
    appearance_hash = hashlib.sha256(appearance_raw.encode("utf-8")).hexdigest()[:16]
    upstream = ";".join(filter(None, [
        detect_record.key if detect_record is not None else "",
        (store.stage("timebase").key if store.stage("timebase") is not None else ""),
    ]))
    key = stage_key(
        sha,
        STAGE_NAME,
        STAGE_VERSION,
        params_hash=f"{parameters};appearance={appearance_hash}",
        upstream_hash=upstream,
    )

    def _build() -> dict[str, Any]:
        previous = artifacts.payload(ARTIFACT)
        artifact = build_artifact(
            payload,
            max_gap_s=max_gap_s,
            max_size_ratio=max_size_ratio,
            max_prediction_error_ratio=max_prediction_error_ratio,
            max_travel_ratio_per_s=max_travel_ratio_per_s,
            min_continuity_score=min_continuity_score,
            appearance_candidates=appearance_candidates,
            previous=previous,
        )
        artifacts.write(ARTIFACT, artifact)
        return artifact

    return store.run_stage(STAGE_NAME, key, _build, version=STAGE_VERSION, gate=quality_checks)


__all__ = [
    "ARTIFACT",
    "DEFAULT_MAX_GAP_S",
    "DEFAULT_MAX_PREDICTION_ERROR_RATIO",
    "DEFAULT_MAX_SIZE_RATIO",
    "DEFAULT_MAX_TRAVEL_RATIO_PER_S",
    "DEFAULT_MIN_CONTINUITY_SCORE",
    "STAGE_NAME",
    "STAGE_VERSION",
    "StitchUnavailable",
    "build_artifact",
    "params_hash",
    "quality_checks",
    "run_stitch",
]
