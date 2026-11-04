"""覆盖账本：逐片段 / 逐窗口 / 逐 tile / 逐机位。

代数与 012 `coverage_v2` 一致（时间取并集、等级取最弱），本模块只加维度，不改代数：
- 等级 `fine` > `index_only` > `unscanned`；合并后取**最弱**；
- `camera_id` 不跨机位合并——一个总百分比会掩盖"另一路根本没看"；
- 帧数取**真实帧时刻的并集大小**，不是配置目标值；没有帧时刻时保守取覆盖条目里的最大值；
- 未覆盖区间必须显式产出，界面与报告不得把"未覆盖"写成"没有事件"。
"""

from __future__ import annotations

from dataclasses import dataclass, field

LEVEL_RANK = {"unscanned": 0, "index_only": 1, "fine": 2}
LEVELS = ("fine", "index_only", "unscanned")


def weakest(*levels: str) -> str:
    if not levels:
        return "unscanned"
    return min(levels, key=lambda level: LEVEL_RANK.get(level, 0))


def strongest(*levels: str) -> str:
    if not levels:
        return "unscanned"
    return max(levels, key=lambda level: LEVEL_RANK.get(level, 0))


@dataclass
class _Entry:
    scope_kind: str
    scope_id: str
    t0: float | None
    t1: float | None
    level: str
    camera_id: str = "default"
    tile_id: str | None = None
    frames: set[float] = field(default_factory=set)
    frames_seen_hint: int = 0
    sources: set[str] = field(default_factory=set)
    negative_finding_id: str | None = None


def _clamp(value: float, duration: float) -> float:
    return max(0.0, min(float(duration), float(value)))


class CoverageBook:
    """一次运行的覆盖录入与合并。"""

    def __init__(self, run_id: str, duration_s: float | None, *, tile_total: int = 0) -> None:
        self.run_id = run_id
        self.duration_s = None if duration_s is None else max(0.0, float(duration_s))
        self.tile_total = max(0, int(tile_total))
        self._entries: list[_Entry] = []

    # -- 录入 -------------------------------------------------------------
    def add(self, *, scope_kind: str, scope_id: str, level: str, t0: float | None = None,
            t1: float | None = None, camera_id: str = "default", tile_id: str | None = None,
            frame_times: list[float] | None = None, frames_seen: int | None = None,
            sources: list[str] | None = None, negative_finding_id: str | None = None) -> _Entry:
        if level not in LEVEL_RANK:
            raise ValueError(f"unknown coverage level: {level}")
        if t0 is not None and t1 is not None and t1 < t0:
            raise ValueError("t1 must be >= t0")
        if self.duration_s is not None and t0 is not None and t1 is not None:
            t0, t1 = _clamp(t0, self.duration_s), _clamp(t1, self.duration_s)
        seen = {round(float(t), 3) for t in (frame_times or [])}
        hint = int(frames_seen if frames_seen is not None else len(seen))
        if level == "fine" and hint < 1:
            raise ValueError("level=fine requires at least one observed frame")
        if level == "unscanned" and hint != 0:
            raise ValueError("level=unscanned cannot claim observed frames")
        entry = _Entry(
            scope_kind=scope_kind, scope_id=scope_id, t0=t0, t1=t1, level=level,
            camera_id=camera_id or "default", tile_id=tile_id, frames=seen,
            frames_seen_hint=hint, sources=set(sources or []),
            negative_finding_id=negative_finding_id,
        )
        self._entries.append(entry)
        return entry

    def add_result(self, result: dict, *, scope_kind: str, scope_id: str,
                   level: str, camera_id: str = "default", tile_id: str | None = None) -> _Entry:
        """按 WorkerResult 落一条覆盖；失败态一律降级为缺口，绝不写成 fine。"""
        scope = result.get("scope") or {}
        frames = list(result.get("source_frames") or [])
        if result.get("status") != "ok" and level == "fine":
            level = "unscanned"
            frames = []
        return self.add(
            scope_kind=scope_kind, scope_id=scope_id, level=level, t0=scope.get("t0"),
            t1=scope.get("t1"), camera_id=camera_id or result.get("camera_id") or "default",
            tile_id=tile_id or scope.get("tile_id"), frame_times=frames,
            sources=[result.get("result_id", "")] if result.get("result_id") else [],
        )

    # -- 合并 -------------------------------------------------------------
    def _time_segments(self, camera_id: str, scope_kind: str) -> list[dict]:
        rows = [e for e in self._entries
                if e.camera_id == camera_id and e.scope_kind == scope_kind
                and e.t0 is not None and e.t1 is not None]
        duration = self.duration_s or 0.0
        if not rows or duration <= 0:
            return []
        points = sorted({0.0, duration, *(_clamp(e.t0, duration) for e in rows),
                         *(_clamp(e.t1, duration) for e in rows)})
        out: list[dict] = []
        for a, b in zip(points, points[1:], strict=False):
            if b - a <= 1e-9:
                continue
            covering = [e for e in rows
                        if _clamp(e.t0, duration) <= a + 1e-9 and _clamp(e.t1, duration) >= b - 1e-9]
            if not covering:
                out.append({
                    "scope_kind": scope_kind, "scope_id": f"{scope_kind}:gap:{a:.3f}-{b:.3f}",
                    "t0": round(a, 3), "t1": round(b, 3), "tile_id": None,
                    "camera_id": camera_id, "level": "unscanned",
                    "frames_seen": 0, "frames_dedup": 0, "max_gap_s": 0.0,
                    "negative_finding_id": None, "sources": [],
                })
                continue
            level = weakest(*(e.level for e in covering))
            frames = sorted({t for e in covering for t in e.frames if a - 1e-6 <= t <= b + 1e-6})
            gaps = [y - x for x, y in zip(frames, frames[1:], strict=False)]
            hint = max((e.frames_seen_hint for e in covering), default=0)
            out.append({
                "scope_kind": scope_kind,
                "scope_id": (covering[0].scope_id if len(covering) == 1
                             else f"{scope_kind}:{a:.3f}-{b:.3f}"),
                "t0": round(a, 3), "t1": round(b, 3), "tile_id": None,
                "camera_id": camera_id, "level": level,
                "frames_seen": len(frames) if frames else (hint if level != "unscanned" else 0),
                "frames_dedup": len(frames) if frames else (hint if level != "unscanned" else 0),
                "max_gap_s": round(max(gaps), 3) if gaps else 0.0,
                "negative_finding_id": next(
                    (e.negative_finding_id for e in covering if e.negative_finding_id), None),
                "sources": sorted({s for e in covering for s in e.sources if s}),
            })
        return out

    def _tile_segments(self, camera_id: str) -> list[dict]:
        rows = [e for e in self._entries if e.camera_id == camera_id and e.scope_kind == "tile"]
        sees: dict[str, str] = {}
        for e in rows:
            key = e.tile_id or e.scope_id
            sees[key] = strongest(sees.get(key, "unscanned"), e.level)
        out = []
        for tile_id, level in sorted(sees.items()):
            tile_rows = [e for e in rows if (e.tile_id or e.scope_id) == tile_id]
            # 同一 tile 可能先有检测结果（unavailable，0 帧）再有视觉观察（ok，1 帧）；
            # 合并后的 level 取最强，frames_seen 也必须取这批记录的最大值，否则
            # 会出现 "fine 但 0 帧" 的非法账本。
            frames_seen = max((e.frames_seen_hint for e in tile_rows), default=0)
            out.append({
                "scope_kind": "tile", "scope_id": tile_id, "t0": None, "t1": None,
                "tile_id": tile_id, "camera_id": camera_id, "level": level,
                "frames_seen": frames_seen, "frames_dedup": frames_seen, "max_gap_s": 0.0,
                "negative_finding_id": next(
                    (e.negative_finding_id for e in tile_rows if e.negative_finding_id), None),
                "sources": sorted({s for e in tile_rows for s in e.sources if s}),
            })
        return out

    def entries(self) -> list[dict]:
        cameras = sorted({e.camera_id for e in self._entries}) or ["default"]
        kinds = sorted({e.scope_kind for e in self._entries})
        out: list[dict] = []
        for camera in cameras:
            for kind in kinds:
                if kind == "tile":
                    out.extend(self._tile_segments(camera))
                else:
                    out.extend(self._time_segments(camera, kind))
        return out

    # -- 汇总 -------------------------------------------------------------
    def by_camera(self) -> dict[str, dict]:
        """逐机位：不同 scope_kind 不能相加（L0 覆盖全片 + L1 也覆盖全片会变成 200%）。

        取最保守口径：`fine` 取各 scope_kind 的最小值、`unscanned` 取最大值，
        `index_only` 用剩余量补齐，三者之和为 100。
        """
        cameras = sorted({e.camera_id for e in self._entries}) or ["default"]
        duration = self.duration_s or 0.0
        out: dict[str, dict] = {}
        for camera in cameras:
            kinds = sorted({e.scope_kind for e in self._entries if e.camera_id == camera})
            per_kind: list[dict] = []
            for kind in kinds:
                if kind == "tile":
                    rows = self._tile_segments(camera)
                    if not rows:
                        continue
                    total = max(self.tile_total or len(rows), 1)
                    counts = {"fine": 0, "index_only": 0, "unscanned": 0}
                    for row in rows:
                        counts[row["level"]] += 1
                    counts["unscanned"] += max(0, total - sum(counts.values()))
                    per_kind.append({f"{level}_pct": 100.0 * count / total
                                     for level, count in counts.items()})
                    continue
                if duration <= 0:
                    continue
                seconds = {"fine": 0.0, "index_only": 0.0, "unscanned": 0.0}
                for row in self._time_segments(camera, kind):
                    seconds[row["level"]] += max(0.0, (row["t1"] or 0) - (row["t0"] or 0))
                if sum(seconds.values()) <= 0:
                    continue
                per_kind.append({f"{level}_pct": 100.0 * value / duration
                                 for level, value in seconds.items()})
            if not per_kind:
                out[camera] = {"fine_pct": 0.0, "index_only_pct": 0.0, "unscanned_pct": 100.0}
                continue
            fine = min(row["fine_pct"] for row in per_kind)
            unscanned = max(row["unscanned_pct"] for row in per_kind)
            index_only = max(0.0, 100.0 - fine - unscanned)
            out[camera] = {"fine_pct": round(fine, 3),
                           "index_only_pct": round(index_only, 3),
                           "unscanned_pct": round(unscanned, 3)}
        return out

    def by_scope(self) -> dict[str, dict]:
        """按 scope_kind 汇总：时间类跨机位取**每个机位的最弱**，不用最乐观的那一路。"""
        out: dict[str, dict] = {}
        cameras = sorted({e.camera_id for e in self._entries}) or ["default"]
        for kind in sorted({e.scope_kind for e in self._entries}):
            if kind == "tile":
                merged = {"fine": 100.0, "index_only": 0.0, "unscanned": 0.0}
                seen_any = False
                for camera in cameras:
                    rows = self._tile_segments(camera)
                    if not rows:
                        continue
                    seen_any = True
                    total = max(self.tile_total or len(rows), 1)
                    counts = {"fine": 0, "index_only": 0, "unscanned": 0}
                    for row in rows:
                        counts[row["level"]] += 1
                    counts["unscanned"] += max(0, total - sum(counts.values()))
                    merged = {
                        "fine": min(merged["fine"], 100.0 * counts["fine"] / total),
                        "index_only": max(merged["index_only"], 100.0 * counts["index_only"] / total),
                        "unscanned": max(merged["unscanned"], 100.0 * counts["unscanned"] / total),
                    }
                if seen_any:
                    out[kind] = {"fine_pct": round(merged["fine"], 3),
                                 "index_only_pct": round(merged["index_only"], 3),
                                 "unscanned_pct": round(merged["unscanned"], 3)}
                continue
            duration = self.duration_s or 0.0
            if duration <= 0:
                continue
            per_camera = []
            for camera in cameras:
                seconds = {"fine": 0.0, "index_only": 0.0, "unscanned": 0.0}
                for row in self._time_segments(camera, kind):
                    seconds[row["level"]] += max(0.0, (row["t1"] or 0) - (row["t0"] or 0))
                if sum(seconds.values()) <= 0:
                    continue
                per_camera.append({k: 100.0 * v / duration for k, v in seconds.items()})
            if not per_camera:
                continue
            out[kind] = {
                "fine_pct": round(min(r["fine"] for r in per_camera), 3),
                "index_only_pct": round(max(r["index_only"] for r in per_camera), 3),
                "unscanned_pct": round(max(r["unscanned"] for r in per_camera), 3),
            }
        return out

    def gaps(self) -> list[dict]:
        return [{"camera_id": row["camera_id"], "scope_kind": row["scope_kind"],
                 "t0": row["t0"], "t1": row["t1"], "tile_id": row["tile_id"],
                 "reason": "not_observed"}
                for row in self.entries() if row["level"] == "unscanned"]

    def summary(self) -> dict:
        return {"by_scope": self.by_scope(), "by_camera": self.by_camera(),
                "unscanned": self.gaps()}

    # -- 否定资格 ---------------------------------------------------------
    def evaluate_negation(self, *, has_negative_finding: bool, required: str = "index_only",
                          max_gap_limit: float = 2.0) -> tuple[bool, str]:
        rows = self.entries()
        if not rows:
            return False, "not_applicable"
        if any(row["level"] == "unscanned" for row in rows):
            return False, ("insufficient_fine_coverage" if required == "fine" else "sampling_gap")
        if required == "fine" and any(row["level"] != "fine" for row in rows):
            return False, "insufficient_fine_coverage"
        if any((row.get("max_gap_s") or 0) > max_gap_limit for row in rows
               if row["level"] == "fine"):
            return False, "sampling_gap"
        if not has_negative_finding:
            return False, "no_negative_finding"
        return True, "eligible"

    def ledger(self, *, evidence_status: str = "sufficient", negative_finding: dict | None = None,
               negation_reason: str | None = None, notes_zh: str = "", notes_en: str = "",
               created_at: str | None = None) -> dict:
        rows = self.entries()
        has_negative = negative_finding is not None
        eligible, reason = self.evaluate_negation(has_negative_finding=has_negative)
        if negation_reason:
            eligible = negation_reason == "eligible" and has_negative
            reason = negation_reason
        return {
            "schema_version": 1,
            "run_id": self.run_id,
            "duration_s": self.duration_s,
            "entries": rows,
            "evidence_status": evidence_status,
            "negation_eligible": eligible,
            "negation_reason": reason,
            "negative_findings": [negative_finding] if negative_finding else [],
            "by_camera": self.by_camera(),
            "notes_zh": notes_zh or "覆盖率由真实读取的帧/切片计算；未覆盖区间不等于“没有事件”。",
            "notes_en": notes_en or ("Coverage is computed from actually read frames/tiles; "
                                     "unscanned intervals do not mean “nothing happened”."),
            "created_at": created_at,
        }
