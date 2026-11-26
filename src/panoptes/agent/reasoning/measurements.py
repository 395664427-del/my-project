"""Deterministic track, dwell and ROI measurements shared by every scenario pack."""
from __future__ import annotations

import math

from .task_contract import evaluate_rule


def unique_track_count(tracks: list[dict], *, class_name: str = "") -> int:
    return len({str(track.get("track_id")) for track in tracks
                if track.get("track_id") and (not class_name or track.get("class") == class_name)})


def _point(track: dict, index: int) -> dict:
    return track["points"][index]


def dwell_intervals(tracks: list[dict], *, threshold_s: float, operator: str = "gt",
                    max_displacement: float = 1.0, class_name: str = "") -> list[dict]:
    rule = {"operator": operator, "threshold_s": threshold_s}
    output = []
    for track in tracks:
        if class_name and track.get("class") != class_name:
            continue
        points = sorted(track.get("points") or [], key=lambda item: float(item["t_s"]))
        if len(points) < 2:
            continue
        start = 0
        for end in range(1, len(points) + 1):
            current = points[end - 1]
            anchor = points[start]
            displacement = math.hypot(float(current["x"]) - float(anchor["x"]),
                                      float(current["y"]) - float(anchor["y"]))
            if end < len(points) and displacement <= max_displacement:
                continue
            duration = float(current["t_s"]) - float(anchor["t_s"])
            if evaluate_rule(rule, duration):
                output.append({"track_id": track["track_id"], "start_s": float(anchor["t_s"]),
                               "end_s": float(current["t_s"]), "duration_s": duration,
                               "operator": operator, "threshold_s": threshold_s,
                               "evidence_kind": "tracking"})
            start = max(start, end - 1)
    return output


def point_in_polygon(x: float, y: float, polygon: list[list[float]]) -> bool:
    if len(polygon) < 3:
        raise ValueError("ROI polygon needs at least three points")
    inside = False
    previous = polygon[-1]
    for current in polygon:
        x1, y1 = float(previous[0]), float(previous[1])
        x2, y2 = float(current[0]), float(current[1])
        if ((y1 > y) != (y2 > y)) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
        previous = current
    return inside


def intrusion_intervals(tracks: list[dict], *, polygon: list[list[float]],
                        class_name: str = "") -> list[dict]:
    output = []
    for track in tracks:
        if class_name and track.get("class") != class_name:
            continue
        points = sorted(track.get("points") or [], key=lambda item: float(item["t_s"]))
        active_start: float | None = None
        last_t: float | None = None
        for point in points + [None]:
            inside = bool(point and point_in_polygon(float(point["x"]), float(point["y"]), polygon))
            if inside and active_start is None:
                active_start = float(point["t_s"])
            if not inside and active_start is not None:
                output.append({"track_id": track["track_id"], "start_s": active_start,
                               "end_s": last_t, "evidence_kind": "roi_geometry"})
                active_start = None
            if point:
                last_t = float(point["t_s"])
    return output
