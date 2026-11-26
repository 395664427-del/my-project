"""时间区间代数（F0）。

**为什么要一个库**：时序推理散落在"手写 `t1 < t2` 组合"里时，同一段是否重叠、
两段谁先谁后、覆盖补集是否平账，每个调用点都会给出略微不同的答案。这里把
Allen 的 13 种区间关系与集合运算实现一次，全仓库复用。

约定：

- 区间是**半开** `[start, end)`，单位为整数微秒；
- 任何运算都先 `normalize`（排序 + 合并重叠/相邻），保证结果规范；
- 非法区间（`end <= start`）在构造期拒绝。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Literal

Relation = Literal[
    "before", "meets", "overlaps", "starts", "during", "finishes", "equals",
    "finished_by", "contains", "started_by", "overlapped_by", "met_by", "after",
]


@dataclass(frozen=True, order=True)
class Interval:
    """半开区间 ``[start_us, end_us)``，微秒整数。"""

    start_us: int
    end_us: int

    def __post_init__(self) -> None:
        if self.start_us < 0:
            raise ValueError("start_us must be >= 0")
        if self.end_us <= self.start_us:
            raise ValueError("end_us must be > start_us")

    @property
    def duration_us(self) -> int:
        return self.end_us - self.start_us

    @property
    def duration_s(self) -> float:
        return self.duration_us / 1_000_000

    def to_seconds(self) -> dict[str, float]:
        return {"t_start": self.start_us / 1_000_000, "t_end": self.end_us / 1_000_000}


def normalize(intervals: Iterable[Interval]) -> list[Interval]:
    """排序并合并重叠/相邻区间（相邻即合并，避免账本碎片化）。"""
    items = sorted(intervals)
    out: list[Interval] = []
    for item in items:
        if out and item.start_us <= out[-1].end_us:
            last = out[-1]
            out[-1] = Interval(last.start_us, max(last.end_us, item.end_us))
        else:
            out.append(item)
    return out


def relation(a: Interval, b: Interval) -> Relation:
    """Allen 区间关系（13 种，互斥且完备）。"""
    if a.start_us == b.start_us and a.end_us == b.end_us:
        return "equals"
    if a.end_us < b.start_us:
        return "before"
    if a.end_us == b.start_us:
        return "meets"
    if a.start_us > b.end_us:
        return "after"
    if a.start_us == b.end_us:
        return "met_by"
    if a.start_us == b.start_us:
        return "starts" if a.end_us < b.end_us else "started_by"
    if a.end_us == b.end_us:
        return "finishes" if a.start_us > b.start_us else "finished_by"
    if a.start_us > b.start_us and a.end_us < b.end_us:
        return "during"
    if a.start_us < b.start_us and a.end_us > b.end_us:
        return "contains"
    if a.start_us < b.start_us < a.end_us < b.end_us:
        return "overlaps"
    return "overlapped_by"


def intersect(a: Interval, b: Interval) -> Interval | None:
    start, end = max(a.start_us, b.start_us), min(a.end_us, b.end_us)
    return Interval(start, end) if end > start else None


def contains(outer: Interval, inner: Interval) -> bool:
    return outer.start_us <= inner.start_us and inner.end_us <= outer.end_us


def subtract(a: Interval, b: Interval) -> list[Interval]:
    """``a - b``，按需切成 0/1/2 段。"""
    cut = intersect(a, b)
    if cut is None:
        return [a]
    out: list[Interval] = []
    if cut.start_us > a.start_us:
        out.append(Interval(a.start_us, cut.start_us))
    if cut.end_us < a.end_us:
        out.append(Interval(cut.end_us, a.end_us))
    return out


def subtract_all(intervals: Iterable[Interval], remove: Iterable[Interval]) -> list[Interval]:
    """集合差：先规范化被减集合，再逐段切分。"""
    keep = normalize(intervals)
    cut = normalize(remove)
    out: list[Interval] = []
    for item in keep:
        pieces = [item]
        for r in cut:
            next_pieces: list[Interval] = []
            for piece in pieces:
                next_pieces.extend(subtract(piece, r))
            pieces = next_pieces
            if not pieces:
                break
        out.extend(pieces)
    return normalize(out)


def union(intervals: Iterable[Interval]) -> list[Interval]:
    return normalize(intervals)


def partition(intervals: Iterable[Interval], *, start_us: int, end_us: int) -> list[Interval]:
    """窗口内补集：``[start_us, end_us) - intervals``。"""
    window = Interval(start_us, end_us)
    return subtract_all([window], intervals)


def total_us(intervals: Iterable[Interval]) -> int:
    return sum(i.duration_us for i in normalize(intervals))


def is_disjoint(intervals: Iterable[Interval]) -> bool:
    items = sorted(intervals)
    return all(a.end_us <= b.start_us for a, b in zip(items, items[1:], strict=False))


__all__ = [
    "Interval",
    "Relation",
    "contains",
    "intersect",
    "is_disjoint",
    "normalize",
    "partition",
    "relation",
    "subtract",
    "subtract_all",
    "total_us",
    "union",
]
