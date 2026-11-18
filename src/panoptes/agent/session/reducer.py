"""046 US3 (T020): Deterministic observation-to-EntityGraph reducer bridging EntityRegistry (043 T186).

Pure deterministic projection:
- Separates raw frame detections, tracklets, candidate entities, and explicitly confirmed unique entities.
- Preserves source-aware geometry and deterministically converts explicit `xywh` -> `pixel_xyxy`.
- Rejects boxless entities and never auto-merges cross-track or cross-source identities.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from .entity_tools import EntityRegistry
from .state import CountSemantics, EntityGraph, Tracklet, TrackletPoint

_OBS_ID_RE = re.compile(r"^obs_[A-Za-z0-9_-]+$")


def _attr_or_key(obj: Any, name: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _norm_obs_id(raw: str) -> str:
    text = str(raw or "").strip()
    if _OBS_ID_RE.match(text):
        return text
    cleaned = re.sub(r"[^A-Za-z0-9_-]", "_", text) or "unknown"
    return cleaned if cleaned.startswith("obs_") else f"obs_{cleaned}"


def _extract_bbox_xyxy(
    entry: Mapping[str, Any],
    *,
    prefer_xywh: bool = False,
) -> tuple[tuple[float, float, float, float], str] | None:
    if all(k in entry for k in ("x1", "y1", "x2", "y2")):
        try:
            x1, y1, x2, y2 = (float(entry["x1"]), float(entry["y1"]), float(entry["x2"]), float(entry["y2"]))
            if x2 > x1 and y2 > y1:
                coord = str(entry.get("coordinate_space") or "pixel_xyxy")
                if coord not in {"pixel_xyxy", "normalized_xyxy"}:
                    coord = "pixel_xyxy"
                return (round(x1, 3), round(y1, 3), round(x2, 3), round(y2, 3)), coord
        except (TypeError, ValueError):
            return None

    for key in ("bbox_pixel_xywh", "bbox_xywh"):
        raw = entry.get(key)
        if isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)) and len(raw) == 4:
            try:
                x, y, w, h = (float(v) for v in raw)
                if w > 0.0 and h > 0.0:
                    return (round(x, 3), round(y, 3), round(x + w, 3), round(y + h, 3)), "pixel_xyxy"
            except (TypeError, ValueError):
                return None

    raw_xyxy = entry.get("bbox_xyxy")
    if isinstance(raw_xyxy, Sequence) and not isinstance(raw_xyxy, (str, bytes)) and len(raw_xyxy) == 4:
        try:
            x1, y1, x2, y2 = (float(v) for v in raw_xyxy)
            if x2 > x1 and y2 > y1:
                return (round(x1, 3), round(y1, 3), round(x2, 3), round(y2, 3)), "pixel_xyxy"
        except (TypeError, ValueError):
            return None

    raw_norm = entry.get("bbox_norm_xyxy")
    if isinstance(raw_norm, Sequence) and not isinstance(raw_norm, (str, bytes)) and len(raw_norm) == 4:
        try:
            x1, y1, x2, y2 = (float(v) for v in raw_norm)
            if x2 > x1 and y2 > y1:
                return (round(x1, 4), round(y1, 4), round(x2, 4), round(y2, 4)), "normalized_xyxy"
        except (TypeError, ValueError):
            return None

    raw_bbox = entry.get("bbox")
    if isinstance(raw_bbox, Sequence) and not isinstance(raw_bbox, (str, bytes)) and len(raw_bbox) == 4:
        try:
            a, b, c, d = (float(v) for v in raw_bbox)
            coord = str(entry.get("coordinate_space") or ("pixel_xywh" if prefer_xywh else "pixel_xyxy"))
            if "xywh" in coord or prefer_xywh:
                if c > 0.0 and d > 0.0:
                    return (round(a, 3), round(b, 3), round(a + c, 3), round(b + d, 3)), "pixel_xyxy"
            elif c > a and d > b:
                space = "normalized_xyxy" if coord == "normalized_xyxy" else "pixel_xyxy"
                return (round(a, 3), round(b, 3), round(c, 3), round(d, 3)), space
        except (TypeError, ValueError):
            return None
    return None


def _observation_payload_dicts(obs: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    candidates: list[Mapping[str, Any]] = []
    typed = obs.get("typed_payload")
    if isinstance(typed, Mapping):
        candidates.append(typed)
    payload = obs.get("payload")
    if isinstance(payload, Mapping):
        fields = payload.get("fields")
        if isinstance(fields, Mapping):
            candidates.append(fields)
        elif payload:
            candidates.append(payload)
    if not candidates:
        candidates.append(obs)
    return candidates


def reduce_observations_to_entity_graph(
    working_set: Any,
    observations: Sequence[Mapping[str, Any]],
    *,
    as_of: datetime | None = None,
) -> tuple[EntityGraph, dict[str, Any]]:
    """Reduce accepted tool observations into an updated ``EntityGraph`` and ``ReducerDelta``."""
    now = as_of or datetime.now(UTC)
    existing_eg = _attr_or_key(working_set, "entity_graph")
    if existing_eg is None:
        raise ValueError("working_set.entity_graph is required")
    eg = existing_eg if isinstance(existing_eg, EntityGraph) else EntityGraph.model_validate(existing_eg)

    fps = _attr_or_key(working_set, "fingerprints", ()) or ()
    default_source = next(
        (str(_attr_or_key(fp, "source_id", "") or "") for fp in fps if str(_attr_or_key(fp, "source_id", "") or "")),
        "primary",
    )

    registry = EntityRegistry()
    tracks_by_id: dict[str, dict[str, Any]] = {}
    existing_track_ids: set[str] = set()
    existing_entity_ids: set[str] = {ent.entity_id for ent in eg.entities}

    for trk in eg.tracklets:
        existing_track_ids.add(trk.tracklet_id)
        tracks_by_id[trk.tracklet_id] = {
            "tracklet_id": trk.tracklet_id,
            "entity_id": trk.entity_id,
            "video_id": trk.video_id,
            "points": {
                (round(pt.t, 4), pt.bbox, pt.coordinate_space): pt
                for pt in trk.points
            },
            "observation_ids": list(trk.observation_ids),
            "status": trk.status,
            "label": trk.entity_id or trk.tracklet_id,
        }
        reg_status = "candidate" if trk.status not in {"broken", "withdrawn"} else trk.status
        registry.register_tracklet(
            trk.tracklet_id,
            evidence_ids=tuple(trk.observation_ids),
            status=reg_status,
        )

    for ent in eg.entities:
        if len(ent.tracklet_ids) == 1 and ent.tracklet_ids[0] in tracks_by_id:
            registry.confirm_unique(
                ent.tracklet_ids[0],
                entity_id=ent.entity_id,
                evidence_ids=tuple(ent.evidence_ids),
            )

    added_detections = 0
    det_seq = 0
    added_tracklet_ids: list[str] = []

    def _upsert_tracklet_point(
        tid: str,
        *,
        video_id: str,
        t_s: float,
        bbox: tuple[float, float, float, float],
        coordinate_space: str,
        obs_id: str,
        label: str = "",
    ) -> None:
        nonlocal added_tracklet_ids
        if not tid or not obs_id:
            return
        pt = TrackletPoint(
            t=max(0.0, float(t_s)),
            bbox=bbox,
            coordinate_space=coordinate_space,  # type: ignore[arg-type]
        )
        slot = tracks_by_id.get(tid)
        if slot is None:
            tracks_by_id[tid] = {
                "tracklet_id": tid,
                "entity_id": None,
                "video_id": video_id,
                "points": {(round(pt.t, 4), pt.bbox, pt.coordinate_space): pt},
                "observation_ids": [obs_id],
                "status": "active",
                "label": label or tid,
            }
            if tid not in existing_track_ids and tid not in added_tracklet_ids:
                added_tracklet_ids.append(tid)
        else:
            # Never silently merge two distinct video sources under the same tracklet_id.
            if slot["video_id"] != video_id:
                return
            slot["points"][(round(pt.t, 4), pt.bbox, pt.coordinate_space)] = pt
            if obs_id not in slot["observation_ids"]:
                slot["observation_ids"].append(obs_id)
            if label and slot["label"] == tid:
                slot["label"] = label
        if registry._tracklets.get(tid) is None:  # noqa: SLF001 - safe registry init sync
            registry.register_tracklet(
                tid,
                evidence_ids=tuple(tracks_by_id[tid]["observation_ids"]),
                status="active",
            )

    for obs in observations or ():
        if not isinstance(obs, Mapping):
            continue
        raw_obs_id = str(
            _attr_or_key(obs.get("evidence"), "id", "")
            or obs.get("observation_id")
            or ""
        ).strip()
        if not raw_obs_id:
            continue
        source_id = str(obs.get("source_id") or default_source)
        win = obs.get("window") if isinstance(obs.get("window"), Mapping) else {}
        default_t = max(0.0, float(win.get("t_start") or 0.0))

        for block in _observation_payload_dicts(obs):
            raw_tracks = block.get("tracks") if isinstance(block.get("tracks"), Sequence) else ()
            raw_dets = block.get("detections") if isinstance(block.get("detections"), Sequence) else ()
            raw_cands = block.get("candidates") if isinstance(block.get("candidates"), Sequence) else ()
            raw_pairs = block.get("pairs") if isinstance(block.get("pairs"), Sequence) else ()

            obs_det_counted = False
            for idx, trk in enumerate(raw_tracks):
                if not isinstance(trk, Mapping):
                    continue
                tid = str(trk.get("track_id") or "").strip()
                if not tid:
                    continue
                t_label = str(trk.get("class_name") or trk.get("label") or tid)
                boxes = trk.get("boxes") or trk.get("window_boxes") or ()
                valid_pts = 0
                for box in boxes:
                    if not isinstance(box, Mapping):
                        continue
                    extracted = _extract_bbox_xyxy(box, prefer_xywh=False)
                    if extracted is None:
                        continue
                    bbox_xyxy, coord = extracted
                    t_pt = max(0.0, float(box.get("t") or box.get("t_s") or default_t))
                    _upsert_tracklet_point(
                        tid,
                        video_id=source_id,
                        t_s=t_pt,
                        bbox=bbox_xyxy,
                        coordinate_space=coord,
                        obs_id=raw_obs_id,
                        label=t_label,
                    )
                    valid_pts += 1
                    if not raw_dets:
                        det_seq += 1
                        added_detections += 1
                        registry.register_detection(
                            f"det_{raw_obs_id}_{tid}_{idx}_{det_seq}",
                            tracklet_id=tid,
                            evidence_id=raw_obs_id,
                            t=t_pt,
                        )
                        obs_det_counted = True

            for idx, det in enumerate(raw_dets):
                if not isinstance(det, Mapping):
                    continue
                extracted = _extract_bbox_xyxy(det, prefer_xywh=True)
                if extracted is None:
                    continue
                bbox_xyxy, coord = extracted
                t_pt = max(0.0, float(det.get("t") or det.get("t_s") or default_t))
                tid = str(det.get("track_id") or "").strip()
                added_detections += 1
                obs_det_counted = True
                if tid and tid in tracks_by_id:
                    det_seq += 1
                    registry.register_detection(
                        f"det_{raw_obs_id}_{tid}_{idx}_{det_seq}",
                        tracklet_id=tid,
                        evidence_id=raw_obs_id,
                        t=t_pt,
                    )

            for idx, cand in enumerate(raw_cands):
                if not isinstance(cand, Mapping):
                    continue
                extracted = _extract_bbox_xyxy(cand, prefer_xywh=True)
                if extracted is None:
                    continue
                bbox_xyxy, coord = extracted
                tid = str(cand.get("track_id") or f"trk_ref_{raw_obs_id}_{idx}").strip()
                t_pt = max(0.0, float(cand.get("t_s") or cand.get("t") or default_t))
                phrase = str(cand.get("matched_phrase") or cand.get("label") or tid)
                _upsert_tracklet_point(
                    tid,
                    video_id=source_id,
                    t_s=t_pt,
                    bbox=bbox_xyxy,
                    coordinate_space=coord,
                    obs_id=raw_obs_id,
                    label=phrase,
                )
                if not obs_det_counted:
                    det_seq += 1
                    added_detections += 1
                    registry.register_detection(
                        f"det_{raw_obs_id}_{tid}_{idx}_{det_seq}",
                        tracklet_id=tid,
                        evidence_id=raw_obs_id,
                        t=t_pt,
                    )

            for pair in raw_pairs:
                if not isinstance(pair, Mapping):
                    continue
                if str(pair.get("candidate_state") or "") != "candidate":
                    continue
                probe = pair.get("probe") if isinstance(pair.get("probe"), Mapping) else {}
                gallery = pair.get("gallery") if isinstance(pair.get("gallery"), Mapping) else {}
                left_id = str(probe.get("tracklet_id") or "").strip()
                right_id = str(gallery.get("tracklet_id") or "").strip()
                sim = pair.get("cosine_similarity")
                if left_id in tracks_by_id and right_id in tracks_by_id and left_id != right_id:
                    registry.propose_continuity(
                        left_id,
                        right_id,
                        method="reid_cosine",
                        evidence_ids=(raw_obs_id,),
                        score=float(sim) if sim is not None else None,
                    )

    merged_tracklets: list[Tracklet] = []
    for tid in sorted(tracks_by_id):
        slot = tracks_by_id[tid]
        pts = tuple(sorted(slot["points"].values(), key=lambda p: p.t))
        if not pts:
            continue
        merged_tracklets.append(
            Tracklet(
                tracklet_id=tid,
                entity_id=slot["entity_id"],
                video_id=slot["video_id"],
                points=pts,
                observation_ids=tuple(dict.fromkeys(slot["observation_ids"])),
                status=slot["status"],
            ),
        )

    valid_track_ids = {trk.tracklet_id for trk in merged_tracklets}
    # Reject boxless entities: every Entity must bind at least one Tracklet with positive bbox points.
    merged_entities = tuple(
        ent
        for ent in eg.entities
        if ent.tracklet_ids and all(tid in valid_track_ids for tid in ent.tracklet_ids)
    )
    added_entity_ids = [ent.entity_id for ent in merged_entities if ent.entity_id not in existing_entity_ids]

    prev_det = eg.count_semantics.detection_count
    reg_counts = registry.counts()
    total_det = (prev_det or 0) + added_detections if (prev_det is not None or added_detections > 0) else None
    unique_trk_count = len(merged_tracklets) if (merged_tracklets or eg.count_semantics.unique_tracklet_count is not None) else None
    cand_count = unique_trk_count

    count_sem = CountSemantics(
        detection_count=total_det,
        unique_tracklet_count=unique_trk_count,
        candidate_entity_count=cand_count,
        dedupe_policy=reg_counts.dedupe_policy,
        fragmentation_policy=reg_counts.fragmentation_policy,
    )

    next_rev = eg.revision + (1 if (observations or added_tracklet_ids or added_detections > 0) else 0)
    updated_eg = EntityGraph(
        entity_graph_id=eg.entity_graph_id,
        investigation_id=eg.investigation_id,
        revision=max(1, next_rev),
        as_of=now,
        status="active" if merged_tracklets else eg.status,
        entities=merged_entities,
        tracklets=tuple(merged_tracklets),
        regions=eg.regions,
        timelines=tuple(
            tl for tl in eg.timelines if any(e.entity_id == tl.entity_id for e in merged_entities)
        ),
        instances=eg.instances,
        relation_ids=eg.relation_ids,
        count_semantics=count_sem,
    )

    tracks_by_id_final = {t.tracklet_id: t for t in merged_tracklets}
    handles: list[dict[str, Any]] = []
    for ent in merged_entities:
        pts = [
            pt
            for tid in ent.tracklet_ids
            if tid in tracks_by_id_final
            for pt in tracks_by_id_final[tid].points
        ]
        if not pts:
            continue
        latest = max(pts, key=lambda p: p.t)
        handles.append({
            "handle_id": ent.entity_id,
            "handle_kind": "entity",
            "source_id": ent.video_id,
            "t_s": round(float(latest.t), 4),
            "bbox_xyxy": [float(v) for v in latest.bbox],
            "coordinate_space": latest.coordinate_space,
            "label": ent.anonymous_label.zh or ent.cls,
            "observation_id": _norm_obs_id(ent.evidence_ids[0]),
        })
    for trk in merged_tracklets:
        if trk.status in {"withdrawn", "merged"}:
            continue
        latest = trk.points[-1]
        slot_label = str((tracks_by_id.get(trk.tracklet_id) or {}).get("label") or trk.tracklet_id)
        handles.append({
            "handle_id": trk.tracklet_id,
            "handle_kind": "tracklet",
            "source_id": trk.video_id,
            "t_s": round(float(latest.t), 4),
            "bbox_xyxy": [float(v) for v in latest.bbox],
            "coordinate_space": latest.coordinate_space,
            "label": slot_label,
            "observation_id": _norm_obs_id(trk.observation_ids[0]),
        })

    delta = {
        "entity_graph_revision": updated_eg.revision,
        "count_semantics": {
            "detection_count": count_sem.detection_count,
            "unique_tracklet_count": count_sem.unique_tracklet_count,
            "candidate_entity_count": count_sem.candidate_entity_count,
            "unique_entity_count": len(merged_entities) if merged_entities else reg_counts.unique_entity_count,
            "dedupe_policy": count_sem.dedupe_policy,
            "fragmentation_policy": count_sem.fragmentation_policy,
        },
        "added_tracklet_ids": added_tracklet_ids,
        "added_entity_ids": added_entity_ids,
        "handles": handles[:24],
    }
    return updated_eg, delta


__all__ = ["reduce_observations_to_entity_graph"]
