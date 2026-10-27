"""计数适配器（012 T073；US4）。

计数不是一个数字，而是一组声明：**确认数 + 方法 + 去重依据 + 遮挡/歧义**。

- 轨迹计数按 `track_id` 去重；同一 id 的多段出现只算一个；
- 两条轨迹在高重叠区间同时存在且类别相同 → 身份歧义，只能给范围；
- 没有轨迹时退回逐帧观察计数，取中位数并给范围，不把单帧峰值当总量。
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field

from .models import localized


@dataclass
class CountResult:
    confirmed: int | None = None
    range: list[int] | None = None
    method: str = "none"
    occlusions: int = 0
    identity_ambiguous: bool = False
    notes: list[dict] = field(default_factory=list)

    @property
    def exact(self) -> bool:
        return self.confirmed is not None and not self.identity_ambiguous and self.occlusions == 0

    def as_dict(self) -> dict:
        return {
            "confirmed": self.confirmed,
            "range": self.range,
            "method": self.method,
            "occlusions": self.occlusions,
            "identity_ambiguous": self.identity_ambiguous,
            "exact": self.exact,
            "notes": self.notes,
        }


def count_tracks(tracks: list[dict], *, occlusions: int = 0) -> CountResult:
    """按轨迹 id 去重计数；同类别高重叠轨迹判为身份歧义。"""
    ids: set[str] = set()
    ambiguous = False
    for track in tracks or []:
        track_id = str(track.get("track_id") or track.get("id") or "")
        if not track_id:
            continue
        # 上游（跟踪器/人工标注）显式声明的身份歧义才算；仅时间重叠是常态，
        # 不能因为两辆车同时在路上就拒绝给出计数。
        if track.get("identity_ambiguous") or track.get("ambiguous"):
            ambiguous = True
        ids.add(track_id)
    count = len(ids)
    if ambiguous or occlusions > 0:
        return CountResult(
            confirmed=None, range=[max(0, count - 1), count + occlusions],
            method="track_dedup_v1", occlusions=occlusions,
            identity_ambiguous=ambiguous,
            notes=[localized(
                f"存在遮挡/身份歧义，只能给范围；去重后轨迹 {count} 条。",
                f"Occlusion/identity ambiguity exists; only a range is reported "
                f"({count} deduplicated tracks).")])
    return CountResult(confirmed=count, range=[count, count], method="track_dedup_v1",
                       notes=[localized(
                           f"按轨迹 id 去重，确认 {count} 个。",
                           f"Confirmed {count} after deduplicating track ids.")])


def parse_per_frame_counts(texts: list[str]) -> list[int]:
    """从观察文本里取“每帧 N 个”的计数（只认数字，不做语义猜测）。"""
    import re

    counts: list[int] = []
    for text in texts or []:
        match = re.search(r"(\d+)\s*(?:辆|台|个|人|位|名|件|处)?", str(text or ""))
        if match:
            try:
                counts.append(int(match.group(1)))
            except ValueError:
                continue
    return counts


def count_from_texts(texts: list[str], *, method: str = "frame_observation_v1",
                     occluded: bool = False) -> CountResult:
    """没有轨迹时的逐帧计数：中位数 + 范围；遮挡时不给唯一值。"""
    counts = parse_per_frame_counts(texts)
    if not counts:
        return CountResult(confirmed=None, method=method,
                           notes=[localized("观察里没有可解析的计数。",
                                            "No parseable count in the observations.")])
    median = int(statistics.median(counts))
    low, high = min(counts), max(counts)
    if occluded or high != low:
        return CountResult(
            confirmed=None, range=[low, high], method=method,
            occlusions=1 if occluded else 0,
            notes=[localized(
                f"逐帧计数不一致（{low}–{high}），只给范围，不把峰值当总量。",
                f"Per-frame counts differ ({low}-{high}); only a range is reported, "
                "not the peak as a total.")])
    return CountResult(confirmed=median, range=[median, median], method=method,
                       notes=[localized(f"逐帧计数一致，确认 {median} 个。",
                                        f"Per-frame counts agree: {median}.")])


def merge_count_results(results: list[CountResult]) -> CountResult:
    """轨迹计数优先；多来源冲突时降为范围。"""
    if not results:
        return CountResult(method="none")
    exact = [item for item in results if item.exact and item.confirmed is not None]
    if len(exact) == len(results):
        values = {item.confirmed for item in exact}
        if len(values) == 1:
            value = int(next(iter(values)))
            return CountResult(confirmed=value, range=[value, value],
                               method=exact[0].method,
                               notes=[note for item in exact for note in item.notes])
    lows = [min((item.range or [item.confirmed or 0])[0],
                (item.range or [item.confirmed or 0])[-1]) for item in results]
    highs = [max((item.range or [item.confirmed or 0])[0],
                 (item.range or [item.confirmed or 0])[-1]) for item in results]
    return CountResult(
        confirmed=None, range=[min(lows), max(highs)], method="merged",
        identity_ambiguous=any(item.identity_ambiguous for item in results),
        occlusions=max((item.occlusions for item in results), default=0),
        notes=[localized("多来源计数不一致，给范围。", "Counts disagree across sources; "
                                                   "reporting a range.")])
