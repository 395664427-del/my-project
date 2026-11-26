"""分层时间索引的仓储（012 T018；data-model §3.1/§6.4）。

约束分两层：
- 数据库保证时间有序（`CHECK t_end > t_start`）与作用域列存在；
- 这里保证跨行不变量：同 `video_id+level+version` 的段互不重叠；`level=window`
  必须覆盖整段（或显式声明缺口）。

**所有查询都带 `tenant_id + user_id`**；跨租户与不存在同形返回空/None。
"""

from __future__ import annotations

import json
from typing import Any

from ..platform.db import Database, now_iso

#: 040 电影叙事索引追加 `scene` / `act` 两层：物理树仍是 `temporal_segments`，
#: 只是多两种层级名。**纯加法**——既有代码按 `level in (...)`, 显式列举，不会误收。
LEVELS = ("video", "chapter", "segment", "window", "scene", "act")
_SEGMENT_COLUMNS = (
    "segment_id, tenant_id, user_id, video_id, task_id, parent_id, level,"
    " t_start, t_end, method, version, change_score, keyframe_count,"
    " attributes_json, created_at"
)


class SegmentError(ValueError):
    """分段写入被拒绝；`code` 是稳定原因，调用方必须如实降级。"""

    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        self.detail = detail
        super().__init__(detail or code)


def _as_segment(row: Any) -> dict:
    data = dict(row)
    try:
        attributes = json.loads(data.get("attributes_json") or "{}")
    except (TypeError, ValueError):
        attributes = {}
    return {
        "segment_id": data["segment_id"],
        "tenant_id": data["tenant_id"],
        "user_id": data["user_id"],
        "video_id": data["video_id"],
        "task_id": data.get("task_id", ""),
        "parent_id": data.get("parent_id", ""),
        "level": data["level"],
        "time": {
            "start_s": float(data.get("t_start") or 0.0),
            "end_s": float(data.get("t_end") or 0.0),
            "alignment": "exact",
        },
        "method": data.get("method", ""),
        "version": data.get("version", ""),
        "change_score": float(data.get("change_score") or 0.0),
        "keyframe_count": int(data.get("keyframe_count") or 0),
        "attributes": attributes if isinstance(attributes, dict) else {},
        "created_at": data.get("created_at", ""),
    }


def normalize_intervals(segments: list[dict]) -> list[dict]:
    """校验并返回按时间排序的段；拒绝倒序、零长与重叠。"""
    ordered = sorted(segments, key=lambda s: (float(s["t_start"]), float(s["t_end"])))
    previous_end: float | None = None
    for segment in ordered:
        start, end = float(segment["t_start"]), float(segment["t_end"])
        if not (end > start):
            raise SegmentError("invalid_segment", f"t_end <= t_start: {start}..{end}")
        if previous_end is not None and start < previous_end - 1e-6:
            raise SegmentError(
                "overlapping_segments",
                f"segment {segment.get('segment_id')} starts at {start:.3f} "
                f"before previous end {previous_end:.3f}")
        previous_end = end
    return ordered


def coverage_gaps(segments: list[dict], *, start_s: float, end_s: float) -> list[dict]:
    """返回 `[start_s, end_s]` 内未被覆盖的区间（用于 `level=window` 覆盖检查）。"""
    gaps: list[dict] = []
    cursor = float(start_s)
    for segment in sorted(segments, key=lambda s: float(s["t_start"])):
        seg_start = max(float(start_s), float(segment["t_start"]))
        seg_end = min(float(end_s), float(segment["t_end"]))
        if seg_end <= seg_start:
            continue
        if seg_start > cursor + 1e-6:
            gaps.append({"start_s": round(cursor, 3), "end_s": round(seg_start, 3)})
        cursor = max(cursor, seg_end)
    if cursor < float(end_s) - 1e-6:
        gaps.append({"start_s": round(cursor, 3), "end_s": round(float(end_s), 3)})
    return gaps


def validate_window_coverage(segments: list[dict], *, duration_s: float | None,
                             allow_gaps: bool = False) -> list[dict]:
    """`level=window` 必须覆盖全长，除非调用方显式允许缺口（并自行记录）。"""
    windows = [s for s in segments if str(s.get("level")) == "window"]
    if not windows or duration_s is None:
        return []
    gaps = coverage_gaps(windows, start_s=0.0, end_s=float(duration_s))
    if gaps and not allow_gaps:
        raise SegmentError(
            "window_coverage_gap",
            f"window segments leave {len(gaps)} gap(s): {gaps[:3]}")
    return gaps


def create_segments(db: Database, *, tenant_id: str, user_id: str, video_id: str,
                    segments: list[dict], duration_s: float | None = None,
                    allow_gaps: bool = False) -> list[dict]:
    """写入一段版本的全部分段；同层重叠/覆盖缺口会被拒绝。"""
    if not segments:
        return []
    normalized = normalize_intervals(segments)
    levels = {str(s.get("level")) for s in normalized}
    for level in levels:
        if level not in LEVELS:
            raise SegmentError("invalid_level", level)
        subset = [s for s in normalized if str(s.get("level")) == level]
        normalize_intervals(subset)
    validate_window_coverage(normalized, duration_s=duration_s, allow_gaps=allow_gaps)
    now = now_iso()
    rows: list[dict] = []
    with db.tx() as cur:
        for segment in normalized:
            attributes = segment.get("attributes") or {}
            cur.execute(
                f"INSERT INTO temporal_segments ({_SEGMENT_COLUMNS})"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    segment["segment_id"], tenant_id, user_id, video_id,
                    str(segment.get("task_id") or ""), str(segment.get("parent_id") or ""),
                    str(segment["level"]), float(segment["t_start"]),
                    float(segment["t_end"]), str(segment.get("method") or ""),
                    str(segment.get("version") or ""),
                    max(0.0, min(1.0, float(segment.get("change_score") or 0.0))),
                    max(0, int(segment.get("keyframe_count") or 0)),
                    json.dumps(attributes, ensure_ascii=False),
                    str(segment.get("created_at") or now),
                ),
            )
            rows.append({**segment, "tenant_id": tenant_id, "user_id": user_id,
                         "video_id": video_id, "attributes": attributes})
    return rows


def delete_version(db: Database, tenant_id: str, user_id: str, video_id: str,
                   version: str) -> int:
    """删除某视频某版本的分段（重建前调用）；只影响当前账号。"""
    with db.tx() as cur:
        cur.execute(
            "DELETE FROM temporal_segments WHERE tenant_id = ? AND user_id = ?"
            " AND video_id = ? AND version = ?",
            (tenant_id, user_id, video_id, version),
        )
        return int(cur.rowcount or 0)


def delete_level(db: Database, tenant_id: str, user_id: str, video_id: str,
                 level: str) -> int:
    """删除某视频某一层的**全部**分段（重建前调用）。

    为什么不是 `delete_version`：场景段 `segment_id` 就是 `scene_id`（跨版本稳定），
    而 `temporal_segments.segment_id` 是全局主键——同一部片重建时，新版本号也挡不住
    主键冲突（UNIQUE constraint failed）。要么把版本编进 id（会改所有下游引用），
    要么重建前清掉这一层；本函数选后者，并在 validation 里写明"历史版本不保留"。
    """
    with db.tx() as cur:
        cur.execute(
            "DELETE FROM temporal_segments WHERE tenant_id = ? AND user_id = ?"
            " AND video_id = ? AND level = ?",
            (tenant_id, user_id, video_id, str(level)),
        )
        return int(cur.rowcount or 0)


def list_segments(db: Database, tenant_id: str, user_id: str, video_id: str, *,
                  start_s: float = 0.0, end_s: float | None = None, level: str = "",
                  version: str = "", limit: int = 500) -> list[dict]:
    clauses = ["tenant_id = ?", "user_id = ?", "video_id = ?", "t_end > ?"]
    params: list[Any] = [tenant_id, user_id, video_id, float(start_s)]
    if end_s is not None:
        clauses.append("t_start < ?")
        params.append(float(end_s))
    if level:
        clauses.append("level = ?")
        params.append(level)
    if version:
        clauses.append("version = ?")
        params.append(version)
    params.append(max(1, min(int(limit or 500), 5000)))
    rows = db.query(
        f"SELECT * FROM temporal_segments WHERE {' AND '.join(clauses)}"
        " ORDER BY t_start, t_end LIMIT ?",
        tuple(params),
    )
    return [_as_segment(row) for row in rows]


def get_segment(db: Database, tenant_id: str, user_id: str, segment_id: str) -> dict | None:
    row = db.one(
        "SELECT * FROM temporal_segments WHERE segment_id = ?"
        " AND tenant_id = ? AND user_id = ?",
        (segment_id, tenant_id, user_id),
    )
    return _as_segment(row) if row else None


def latest_version(db: Database, tenant_id: str, user_id: str, video_id: str) -> str:
    row = db.one(
        "SELECT version, MAX(created_at) AS created FROM temporal_segments"
        " WHERE tenant_id = ? AND user_id = ? AND video_id = ?"
        " GROUP BY version ORDER BY created DESC LIMIT 1",
        (tenant_id, user_id, video_id),
    )
    return str(dict(row).get("version") or "") if row else ""


def index_status(db: Database, tenant_id: str, user_id: str, video_id: str) -> dict:
    """索引状态：没有分段时是 `missing`，不是“没有事件”。"""
    rows = db.query(
        "SELECT version, COUNT(*) AS n, MIN(t_start) AS first_t, MAX(t_end) AS last_t"
        " FROM temporal_segments WHERE tenant_id = ? AND user_id = ? AND video_id = ?"
        " GROUP BY version ORDER BY MAX(created_at) DESC",
        (tenant_id, user_id, video_id),
    )
    if not rows:
        return {"status": "missing", "version": "none", "segments": 0,
                "note": "index_not_built"}
    latest = dict(rows[0])
    return {
        "status": "ready",
        "version": str(latest.get("version") or ""),
        "segments": int(latest.get("n") or 0),
        "first_t": float(latest.get("first_t") or 0.0),
        "last_t": float(latest.get("last_t") or 0.0),
    }
