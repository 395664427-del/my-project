"""候选定位与打分（012 T042；research.md D5）。

顺序固定：**先 L0/分段，再检索，最后才看画面**。定位不是“找到答案”，只是给出
下一轮该看哪几个窗口；因此：

- 打分公式固定为 `0.45 semantic + 0.25 event_hit + 0.20 motion + 0.10 prior`，
  权重可解释、可单测；
- 没有分段索引时退回固定窗，并标记 `index_missing`（不冒充“已建索引”）；
- 用户给出的显式时刻只作为 `prior` 加分，不覆盖其它候选（避免“问到哪儿只看哪儿”）。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .models import localized, range_dict
from .ports import IndexPort, SegmentHit

WEIGHTS = {
    "semantic": 0.45,
    "event_hit": 0.25,
    "motion": 0.20,
    "prior": 0.10,
}


class LocateError(ValueError):
    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        self.detail = detail
        super().__init__(detail or code)


@dataclass
class Candidate:
    hit: SegmentHit
    semantic: float = 0.0
    event_hit: float = 0.0
    motion: float = 0.0
    prior: float = 0.0

    @property
    def score(self) -> float:
        return (WEIGHTS["semantic"] * _clamp(self.semantic)
                + WEIGHTS["event_hit"] * _clamp(self.event_hit)
                + WEIGHTS["motion"] * _clamp(self.motion)
                + WEIGHTS["prior"] * _clamp(self.prior))

    def as_dict(self) -> dict:
        return {
            **self.hit.as_dict(),
            "score": round(self.score, 4),
            "parts": {
                "semantic": round(_clamp(self.semantic), 4),
                "event_hit": round(_clamp(self.event_hit), 4),
                "motion": round(_clamp(self.motion), 4),
                "prior": round(_clamp(self.prior), 4),
            },
        }


@dataclass
class LocateResult:
    windows: list[dict] = field(default_factory=list)
    candidates: list[Candidate] = field(default_factory=list)
    index_status: dict = field(default_factory=lambda: {"status": "missing"})
    degraded: str = ""
    notes: list[dict] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "windows": self.windows,
            "candidates": [candidate.as_dict() for candidate in self.candidates],
            "index_status": self.index_status,
            "degraded": self.degraded,
            "notes": self.notes,
        }


def _clamp(value: float) -> float:
    try:
        return min(1.0, max(0.0, float(value)))
    except (TypeError, ValueError):
        return 0.0


def score_candidate(*, semantic: float = 0.0, event_hit: float = 0.0,
                    motion: float = 0.0, prior: float = 0.0) -> float:
    return (_clamp(semantic) * WEIGHTS["semantic"]
            + _clamp(event_hit) * WEIGHTS["event_hit"]
            + _clamp(motion) * WEIGHTS["motion"]
            + _clamp(prior) * WEIGHTS["prior"])


def prior_for(hit_time: tuple[float, float], hint: dict | None) -> float:
    """显式时刻提示只加分，不排除其它候选。"""
    if not hint:
        return 0.0
    start = float(hint.get("start_s") or 0.0)
    end = float(hint.get("end_s") or start)
    overlap = min(float(hit_time[1]), end) - max(float(hit_time[0]), start)
    if overlap <= 0:
        return 0.0
    span = max(1e-6, float(hit_time[1]) - float(hit_time[0]))
    return min(1.0, overlap / min(span, max(1.0, end - start)))


def event_hit_for(hit: SegmentHit, retrieval: list[dict]) -> float:
    """段与检索命中重叠、且命中是事件/测量时给分。"""
    if (hit.attributes.get("event_id") or hit.attributes.get("event_type")
            or hit.attributes.get("roi_change") or hit.attributes.get("state_change")
            or hit.attributes.get("track_count")
            or hit.attributes.get("source") in ("measurement", "track")):
        return 1.0
    best = 0.0
    for item in retrieval:
        if str(item.get("content_type") or "") not in ("event", "frame", "clip"):
            continue
        try:
            start = float(item.get("t_start"))
            end = float(item.get("t_end"))
        except (TypeError, ValueError):
            continue
        overlap = min(hit.t_end, max(end, start)) - max(hit.t_start, min(start, end))
        if overlap <= 0 and not (hit.t_start <= start <= hit.t_end):
            continue
        weight = 1.0 if str(item.get("content_type")) == "event" else 0.6
        best = max(best, weight)
    return best


def rank_candidates(hits: list[SegmentHit], *, retrieval: list[dict] | None = None,
                    hint: dict | None = None, top_k: int = 3) -> list[Candidate]:
    retrieval = retrieval or []
    candidates: list[Candidate] = []
    for hit in hits:
        candidate = Candidate(
            hit=hit,
            semantic=max(0.0, float(hit.semantic or 0.0)),
            event_hit=event_hit_for(hit, retrieval),
            motion=max(0.0, min(1.0, float(hit.change_score or 0.0) / 0.18)),
            prior=prior_for((hit.t_start, hit.t_end), hint),
        )
        candidates.append(candidate)
    candidates.sort(key=lambda item: (-item.score, -item.hit.change_score,
                                      item.hit.t_start))
    deduped: list[Candidate] = []
    for candidate in candidates:
        if any(_overlaps(candidate.hit, existing.hit) for existing in deduped):
            continue
        deduped.append(candidate)
        if len(deduped) >= max(1, int(top_k or 3)):
            break
    return deduped


def _overlaps(left: SegmentHit, right: SegmentHit) -> bool:
    return min(left.t_end, right.t_end) - max(left.t_start, right.t_start) > 0.5


def candidate_window(candidate: Candidate, *, video_id: str, duration_s: float,
                     radius_s: float = 5.0) -> dict:
    """Expand around the actual hit anchor; the anchor must remain inside the window."""
    hit = candidate.hit
    midpoint = (hit.t_start + hit.t_end) / 2.0
    anchor_start = float(hit.attributes.get("anchor_start_s", midpoint))
    anchor_end = float(hit.attributes.get("anchor_end_s", midpoint))
    anchor_start = max(hit.t_start, min(hit.t_end, anchor_start))
    anchor_end = max(anchor_start, min(hit.t_end, anchor_end))
    if hit.t_end - hit.t_start <= max(2.0, radius_s * 2):
        start, end = hit.t_start, hit.t_end
    else:
        center = (anchor_start + anchor_end) / 2.0
        start, end = center - radius_s, center + radius_s
        start = min(start, anchor_start)
        end = max(end, anchor_end)
    duration = max(0.0, float(duration_s))
    start = max(0.0, min(duration, start))
    end = max(start, min(duration, end))
    source_map = {"user": "user_time", "event": "event", "track": "track",
                  "measurement": "measurement", "retrieval": "retrieval"}
    source = source_map.get(str(hit.attributes.get("source") or hit.method), "index")
    return {
        **range_dict(start, end, "fine"),
        "candidate_id": "cand_" + (hit.segment_id or "fixed"),
        "video_id": video_id, "slot_id": str(hit.attributes.get("slot_id") or "slot_event1"),
        "anchor_start_s": anchor_start, "anchor_end_s": anchor_end,
        "source": source, "score": candidate.score,
        "score_parts": candidate.as_dict()["parts"],
        "selection_reason": "weighted_candidate",
        "dedup_key": f"{video_id}:{hit.segment_id or f'{start:.3f}-{end:.3f}'}",
        "index_version": str(hit.attributes.get("index_version") or "none"),
        "revisit_reason": None,
    }


def candidate_windows_for(candidates: list[Candidate], *, video_id: str, duration_s: float,
                          radius_s: float = 5.0) -> list[dict]:
    """Build auditable windows without normalizing away their provenance fields."""
    windows: list[dict] = []
    seen: set[str] = set()
    for candidate in candidates:
        window = candidate_window(candidate, video_id=video_id, duration_s=duration_s,
                                  radius_s=radius_s)
        if window["end_s"] <= window["start_s"] or window["dedup_key"] in seen:
            continue
        seen.add(window["dedup_key"])
        windows.append(window)
    return windows


def windows_for(candidates: list[Candidate], *, video_id: str, duration_s: float,
                radius_s: float = 5.0) -> list[dict]:
    """Legacy range-only view used by the v1 controller and integrations."""
    return [{"start_s": item["start_s"], "end_s": item["end_s"], "mode": "fine"}
            for item in candidate_windows_for(
                candidates, video_id=video_id, duration_s=duration_s, radius_s=radius_s)]


def fixed_windows(duration_s: float, *, top_k: int = 3, window_s: float = 20.0) -> list[dict]:
    """没有索引时的固定窗回退：均匀切分，不声称“已定位”。"""
    duration = max(0.5, float(duration_s))
    count = max(1, min(int(top_k or 3), 12))
    step = duration / count
    # 固定窗是并列候选，不能像覆盖区间那样把相邻窗口合并成一个大窗。
    return [range_dict(index * step, (index + 1) * step)
            for index in range(count)]


def hits_from_segments(segments: list[dict], *, video_id: str,
                       level: str = "segment") -> list[SegmentHit]:
    out: list[SegmentHit] = []
    for row in segments:
        if level and str(row.get("level")) != level:
            continue
        time = row.get("time") or {}
        out.append(SegmentHit(
            segment_id=str(row.get("segment_id") or ""),
            t_start=float(time.get("start_s") or row.get("t_start") or 0.0),
            t_end=float(time.get("end_s") or row.get("t_end") or 0.0),
            level=str(row.get("level") or ""),
            method=str(row.get("method") or ""),
            change_score=float(row.get("change_score") or 0.0),
            video_id=video_id,
            attributes=row.get("attributes") or {},
        ))
    return out


def locate(index: IndexPort, *, video_id: str, duration_s: float,
           question: str, hint: dict | None = None, top_k: int = 3,
           radius_s: float = 5.0) -> LocateResult:
    """执行一次定位；索引缺失/为旧版本时如实降级。"""
    status = index.index_status(video_id=video_id)
    notes: list[dict] = []
    if not status or status.get("status") in ("missing", "none", "failed"):
        return LocateResult(
            windows=fixed_windows(duration_s, top_k=top_k),
            index_status=status or {"status": "missing"},
            degraded="index_missing",
            notes=[localized("没有分段索引，按固定窗取证；未定位到具体片段。",
                             "No segment index; using fixed windows, not a localized clip.")],
        )
    segments = index.segments(video_id=video_id, limit=2000)
    hits = hits_from_segments(segments, video_id=video_id)
    if not hits:
        return LocateResult(
            windows=fixed_windows(duration_s, top_k=top_k),
            index_status=status, degraded="index_empty",
            notes=[localized("索引存在但没有可用分段，按固定窗取证。",
                             "The index has no usable segments; using fixed windows.")],
        )
    retrieval: list[dict] = []
    if question:
        try:
            retrieval = index.search(video_id=video_id, query=question, top_k=10)
        except Exception as exc:  # noqa: BLE001 - 检索失败不能阻断定位
            notes.append(localized(f"检索不可用（{type(exc).__name__}），仅用分段与变化分定位。",
                                   f"Retrieval unavailable ({type(exc).__name__}); localizing "
                                   "with segments and motion only."))
    semantic_by_segment: dict[str, float] = {}
    for item in retrieval:
        segment_id = str(item.get("segment_id") or "")
        if segment_id:
            semantic_by_segment[segment_id] = max(
                semantic_by_segment.get(segment_id, 0.0),
                min(1.0, max(0.0, float(item.get("score") or 0.0))))
    for hit in hits:
        hit.semantic = semantic_by_segment.get(hit.segment_id, 0.0)
        for item in retrieval:
            if str(item.get("segment_id") or "") != hit.segment_id:
                continue
            try:
                hit.attributes["anchor_start_s"] = max(hit.t_start, float(item.get("t_start")))
                hit.attributes["anchor_end_s"] = min(hit.t_end, float(item.get("t_end")))
                hit.attributes["source"] = "retrieval" if item.get("content_type") != "event" else "event"
            except (TypeError, ValueError):
                pass
            break
        if hit.semantic <= 0 and retrieval:
            # 检索命中没有 segment_id（旧记录）：用时间重叠给一个弱语义分。
            for item in retrieval:
                try:
                    start = float(item.get("t_start"))
                    end = float(item.get("t_end"))
                except (TypeError, ValueError):
                    continue
                if min(hit.t_end, end) - max(hit.t_start, start) > 0:
                    hit.semantic = max(hit.semantic,
                                       min(1.0, max(0.0, float(item.get("score") or 0.0))) * 0.5)
    candidates = rank_candidates(hits, retrieval=retrieval, hint=hint, top_k=top_k)
    windows = windows_for(candidates, video_id=video_id, duration_s=duration_s,
                          radius_s=radius_s)
    return LocateResult(windows=windows, candidates=candidates,
                        index_status=status, notes=notes)
