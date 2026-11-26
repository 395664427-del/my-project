"""046 US3 (T022): Lightweight target-handle resolution with source isolation and box expansion."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


class HandleResolutionError(KeyError):
    """Explicit rejection when a target handle is missing or crosses source scope."""

    def __init__(self, code: str, *, handle_id: str, valid_handles: tuple[str, ...] = ()) -> None:
        self.code = code
        self.handle_id = str(handle_id or "")
        self.valid_handles = tuple(valid_handles)
        super().__init__(f"{code}: handle_id={self.handle_id!r}, valid_handles={list(self.valid_handles)}")


def _pick_point(points: tuple[Any, ...], t_s: float | None) -> Any:
    if t_s is None:
        return points[-1]
    target_t = float(t_s)
    return min(points, key=lambda pt: abs(float(pt.get("t") if isinstance(pt, Mapping) else pt.t) - target_t))


def resolve_target_handle(
    working_set: Any,
    handle_id: str,
    *,
    expected_source_id: str = "",
    t_s: float | None = None,
    frame_width: int | float | None = None,
    frame_height: int | float | None = None,
) -> dict[str, Any]:
    """Resolve one tracklet or entity handle from ``WorkingSet.entity_graph`` into bbox coordinates."""
    wanted = str(handle_id or "").strip()
    eg = working_set.get("entity_graph") if isinstance(working_set, Mapping) else getattr(working_set, "entity_graph", None)
    entities = () if eg is None else (eg.get("entities", ()) if isinstance(eg, Mapping) else getattr(eg, "entities", ()))
    tracklets = () if eg is None else (eg.get("tracklets", ()) if isinstance(eg, Mapping) else getattr(eg, "tracklets", ()))

    tracks_by_id: dict[str, Any] = {}
    valid_ids: list[str] = []
    for trk in tracklets or ():
        tid = str(trk.get("tracklet_id") if isinstance(trk, Mapping) else getattr(trk, "tracklet_id", "") or "")
        status = str(trk.get("status") if isinstance(trk, Mapping) else getattr(trk, "status", "") or "")
        if tid and status != "withdrawn":
            tracks_by_id[tid] = trk
            valid_ids.append(tid)
    entities_by_id: dict[str, Any] = {}
    for ent in entities or ():
        eid = str(ent.get("entity_id") if isinstance(ent, Mapping) else getattr(ent, "entity_id", "") or "")
        merged = ent.get("merged_into") if isinstance(ent, Mapping) else getattr(ent, "merged_into", None)
        if eid and not merged:
            entities_by_id[eid] = ent
            valid_ids.append(eid)

    if not wanted:
        raise HandleResolutionError("unknown_target_handle", handle_id=wanted, valid_handles=tuple(valid_ids[:12]))

    entity_id: str | None = None
    tracklet_id = ""
    source_id = ""
    point: Any = None
    handle_kind = "tracklet"

    if wanted in entities_by_id:
        ent = entities_by_id[wanted]
        handle_kind = "entity"
        entity_id = wanted
        source_id = str(ent.get("video_id") if isinstance(ent, Mapping) else getattr(ent, "video_id", "") or "")
        tids = tuple(ent.get("tracklet_ids") if isinstance(ent, Mapping) else getattr(ent, "tracklet_ids", ()) or ())
        pts: list[tuple[str, Any]] = []
        for tid in tids:
            trk = tracks_by_id.get(str(tid))
            if trk is None:
                continue
            raw_pts = tuple(trk.get("points") if isinstance(trk, Mapping) else getattr(trk, "points", ()) or ())
            for p in raw_pts:
                pts.append((str(tid), p))
        if not pts:
            raise HandleResolutionError("unknown_target_handle", handle_id=wanted, valid_handles=tuple(valid_ids[:12]))
        if t_s is None:
            tracklet_id, point = max(pts, key=lambda pair: float(pair[1].get("t") if isinstance(pair[1], Mapping) else pair[1].t))
        else:
            target_t = float(t_s)
            tracklet_id, point = min(
                pts,
                key=lambda pair: abs(float(pair[1].get("t") if isinstance(pair[1], Mapping) else pair[1].t) - target_t),
            )
    elif wanted in tracks_by_id:
        trk = tracks_by_id[wanted]
        tracklet_id = wanted
        entity_id = trk.get("entity_id") if isinstance(trk, Mapping) else getattr(trk, "entity_id", None)
        source_id = str(trk.get("video_id") if isinstance(trk, Mapping) else getattr(trk, "video_id", "") or "")
        raw_pts = tuple(trk.get("points") if isinstance(trk, Mapping) else getattr(trk, "points", ()) or ())
        if not raw_pts:
            raise HandleResolutionError("unknown_target_handle", handle_id=wanted, valid_handles=tuple(valid_ids[:12]))
        point = _pick_point(raw_pts, t_s)
    else:
        raise HandleResolutionError("unknown_target_handle", handle_id=wanted, valid_handles=tuple(valid_ids[:12]))

    if expected_source_id and source_id != expected_source_id:
        raise HandleResolutionError("handle_source_mismatch", handle_id=wanted, valid_handles=tuple(valid_ids[:12]))

    raw_bbox = point.get("bbox") if isinstance(point, Mapping) else point.bbox
    coord = str(point.get("coordinate_space") if isinstance(point, Mapping) else point.coordinate_space)
    pt_t = float(point.get("t") if isinstance(point, Mapping) else point.t)
    x1, y1, x2, y2 = (float(v) for v in raw_bbox)

    if coord == "normalized_xyxy" and frame_width and frame_height and float(frame_width) > 0 and float(frame_height) > 0:
        w_scale = float(frame_width)
        h_scale = float(frame_height)
        x1, y1, x2, y2 = round(x1 * w_scale, 2), round(y1 * h_scale, 2), round(x2 * w_scale, 2), round(y2 * h_scale, 2)
        coord = "pixel_xyxy"

    return {
        "handle_id": wanted,
        "handle_kind": handle_kind,
        "tracklet_id": tracklet_id,
        "entity_id": entity_id,
        "source_id": source_id,
        "t_s": round(pt_t, 4),
        "bbox_xyxy": [round(x1, 3), round(y1, 3), round(x2, 3), round(y2, 3)],
        "bbox_xywh": [round(x1, 3), round(y1, 3), round(max(0.0, x2 - x1), 3), round(max(0.0, y2 - y1), 3)],
        "coordinate_space": coord,
    }


def resolve_handle_keyframes(
    working_set: Any,
    handle_id: str,
    *,
    expected_source_id: str = "",
    start_s: float = 0.0,
    end_s: float = 0.0,
    pad_s: float = 0.5,
    frame_width: int | float | None = None,
    frame_height: int | float | None = None,
) -> list[dict[str, Any]]:
    """Extract sorted pixel `[{t, bbox}]` keyframes in `[start_s - pad_s, end_s + pad_s]` for dynamic zoom."""
    anchor = resolve_target_handle(
        working_set,
        handle_id,
        expected_source_id=expected_source_id,
        t_s=(float(start_s) + float(end_s)) * 0.5 if float(end_s) > float(start_s) else None,
        frame_width=frame_width,
        frame_height=frame_height,
    )
    eg = working_set.get("entity_graph") if isinstance(working_set, Mapping) else getattr(working_set, "entity_graph", None)
    tracklets = () if eg is None else (eg.get("tracklets", ()) if isinstance(eg, Mapping) else getattr(eg, "tracklets", ()))
    wanted_tid = str(anchor.get("tracklet_id") or "")
    pts: list[Any] = []
    for trk in tracklets or ():
        tid = str(trk.get("tracklet_id") if isinstance(trk, Mapping) else getattr(trk, "tracklet_id", "") or "")
        if tid == wanted_tid:
            pts = list(trk.get("points") if isinstance(trk, Mapping) else getattr(trk, "points", ()) or ())
            break
    if not pts:
        return [{"t": float(anchor.get("t_s") or start_s), "bbox": list(anchor["bbox_xyxy"])}]
    lo = max(0.0, float(start_s) - float(pad_s))
    hi = float(end_s) + float(pad_s) if float(end_s) > float(start_s) else lo + 10.0
    out: list[dict[str, Any]] = []
    for pt in pts:
        t_val = float(pt.get("t") if isinstance(pt, Mapping) else pt.t)
        if not (lo <= t_val <= hi):
            continue
        raw_box = pt.get("bbox") if isinstance(pt, Mapping) else pt.bbox
        coord = str(pt.get("coordinate_space") if isinstance(pt, Mapping) else pt.coordinate_space)
        x1, y1, x2, y2 = (float(v) for v in raw_box)
        if coord == "normalized_xyxy" and frame_width and frame_height and float(frame_width) > 0 and float(frame_height) > 0:
            x1, y1, x2, y2 = x1 * float(frame_width), y1 * float(frame_height), x2 * float(frame_width), y2 * float(frame_height)
        out.append({"t": round(t_val, 4), "bbox": [round(x1, 2), round(y1, 2), round(x2, 2), round(y2, 2)]})
    if not out:
        return [{"t": float(anchor.get("t_s") or start_s), "bbox": list(anchor["bbox_xyxy"])}]
    out.sort(key=lambda item: float(item["t"]))
    return out


__all__ = ["HandleResolutionError", "resolve_handle_keyframes", "resolve_target_handle"]
