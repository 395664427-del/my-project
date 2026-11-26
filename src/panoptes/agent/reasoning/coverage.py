"""覆盖计算与校验（012 FR-006/013；data-model §6.1）。

**“没看到”不是“没有”**：回答必须同时给出看过/仅索引/未看三种区间。这里的
不变量是可执行校验：

1. `scanned` 与 `unscanned` 不相交；
2. 二者并集等于 scope（默认 `[0, duration]`）；
3. 时间有序、无重叠；`fine` 优先于 `index_only`（同一段不重复计数）。

任何一条不成立都抛 `CoverageError`；构造“看起来完整”的报告不是这里的职责。
"""

from __future__ import annotations

from .models import CoverageReport, localized, range_dict

_EPS = 1e-6
#: 与 `range_dict` 的输出精度一致。视频时长常是 `12.733333...`，如果 scope 用
#: 全精度而区间按 3 位小数发布，最后 0.3ms 会被误判成 `coverage_ends_early`。
_TIME_DECIMALS = 3


def _round_t(value: float) -> float:
    return round(float(value), _TIME_DECIMALS)


class CoverageError(ValueError):
    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        self.detail = detail
        super().__init__(detail or code)


def _mode_rank(mode: str) -> int:
    return 0 if mode == "fine" else 1


def normalize_ranges(ranges: list[dict], *, duration_s: float | None = None) -> list[dict]:
    """裁剪到 `[0, duration]`，按“基本区间”重建并合并同模式相邻段。

    不能简单地把重叠区间并成一个大区间：细看 `[10,20]` 与仅索引 `[0,30]` 的重叠
    只说明 `[10,20]` 是细看，`[0,10]`/`[20,30]` 仍只是索引。这里用端点扫描，
    逐段判定模式（fine 优先），再合并相邻同模式段。
    """
    cleaned: list[tuple[float, float, str]] = []
    for item in ranges or []:
        try:
            start = max(0.0, float(item.get("start_s")))
            end = float(item.get("end_s"))
        except (TypeError, ValueError):
            raise CoverageError("invalid_range", str(item)) from None
        if duration_s is not None:
            start = min(start, float(duration_s))
            end = min(end, float(duration_s))
        if end <= start:
            continue
        mode = "index_only" if str(item.get("mode") or "") == "index_only" else "fine"
        cleaned.append((start, end, mode))
    if not cleaned:
        return []
    points = sorted({point for start, end, _mode in cleaned for point in (start, end)})
    pieces: list[tuple[float, float, str]] = []
    for start, end in zip(points, points[1:], strict=False):
        if end - start <= _EPS:
            continue
        modes = {mode for r_start, r_end, mode in cleaned
                 if r_start <= start + _EPS and r_end >= end - _EPS}
        if not modes:
            continue
        mode = "fine" if "fine" in modes else "index_only"
        if pieces and pieces[-1][2] == mode and abs(pieces[-1][1] - start) <= _EPS:
            pieces[-1] = (pieces[-1][0], end, mode)
        else:
            pieces.append((start, end, mode))
    return [range_dict(start, end, mode)  # type: ignore[arg-type]
            for start, end, mode in pieces]


def gaps(scope_start: float, scope_end: float, ranges: list[dict]) -> list[dict]:
    """返回 `[scope_start, scope_end]` 内未被覆盖的区间（fine/index_only 都算看过）。"""
    scope_start = _round_t(scope_start)
    scope_end = _round_t(scope_end)
    normalized = normalize_ranges(ranges, duration_s=scope_end)
    out: list[dict] = []
    cursor = float(scope_start)
    for item in normalized:
        start = max(float(scope_start), float(item["start_s"]))
        end = min(float(scope_end), float(item["end_s"]))
        if end <= start:
            continue
        if start > cursor + _EPS:
            out.append(range_dict(cursor, start))
        cursor = max(cursor, end)
    if cursor < float(scope_end) - _EPS:
        out.append(range_dict(cursor, scope_end))
    return out


def build_coverage(*, level: str, video_ids: list[str], duration_s: float,
                   fine_ranges: list[dict] | None = None,
                   index_ranges: list[dict] | None = None,
                   watched_frames: int = 0,
                   sampling: dict | None = None,
                   index_version: str = "none",
                   sufficient: bool = False,
                   notes: dict | None = None,
                   scope_start: float = 0.0, scope_end: float | None = None,
                   created_at: str = "") -> CoverageReport:
    end = _round_t(scope_end if scope_end is not None else duration_s)
    scope_start = _round_t(scope_start)
    fine = normalize_ranges(list(fine_ranges or []), duration_s=end)
    index = normalize_ranges(
        [dict(item, mode="index_only") for item in (index_ranges or [])],
        duration_s=end)
    scanned = normalize_ranges(fine + index, duration_s=end)
    # 未看 = scope 减去看过的并集；fine 与 index_only 都算“看过（粒度不同）”。
    unscanned = gaps(scope_start, end, scanned)
    report = CoverageReport(
        level=level,
        scope={"video_ids": video_ids, "time": {
            "start_s": float(scope_start), "end_s": end}},
        watched_frames=max(0, int(watched_frames or 0)),
        scanned_ranges=scanned,
        unscanned_ranges=unscanned,
        sampling=sampling or {"method": "unknown", "fps": 0.0, "max_frames": 0},
        index_version=index_version or "none",
        sufficient=bool(sufficient),
        notes=notes or localized("", ""),
        created_at=created_at,
    )
    validate(report.as_dict())
    return report


def validate(report: dict, *, scope_start: float = 0.0,
             scope_end: float | None = None) -> None:
    """校验 scanned/unscanned 不相交且并集等于 scope。"""
    scanned = normalize_ranges(report.get("scanned_ranges") or [])
    unscanned = normalize_ranges(report.get("unscanned_ranges") or [])
    for left, right in zip(scanned, scanned[1:], strict=False):
        if float(left["end_s"]) > float(right["start_s"]) + _EPS:
            raise CoverageError("scanned_overlap", f"{left} vs {right}")
    for left, right in zip(unscanned, unscanned[1:], strict=False):
        if float(left["end_s"]) > float(right["start_s"]) + _EPS:
            raise CoverageError("unscanned_overlap", f"{left} vs {right}")
    for scan in scanned:
        for miss in unscanned:
            start = max(float(scan["start_s"]), float(miss["start_s"]))
            end = min(float(scan["end_s"]), float(miss["end_s"]))
            if end - start > _EPS:
                raise CoverageError("scanned_unscanned_overlap", f"{scan} vs {miss}")
    time = (report.get("scope") or {}).get("time") or {}
    start = _round_t(time.get("start_s", scope_start))
    end = _round_t(time.get("end_s", scope_end if scope_end is not None else 0.0))
    if end > start:
        union = normalize_ranges(scanned + unscanned, duration_s=end)
        if not union:
            raise CoverageError("empty_coverage", "no scanned or unscanned range")
        if float(union[0]["start_s"]) > start + _EPS:
            raise CoverageError("coverage_starts_late", str(union[0]))
        if float(union[-1]["end_s"]) < end - _EPS:
            raise CoverageError("coverage_ends_early", str(union[-1]))
        for left, right in zip(union, union[1:], strict=False):
            if float(left["end_s"]) < float(right["start_s"]) - _EPS:
                raise CoverageError("coverage_gap", f"{left} vs {right}")


def increment_ranges(previous: list[dict], *, start_s: float,
                     end_s: float) -> list[dict]:
    """已有覆盖之外、仍需补看的新区间（US6 追问增量）。"""
    return gaps(start_s, end_s, previous)


def counts(report: dict) -> dict:
    """细看/仅索引/未看的段数与秒数，用于回答里的覆盖声明。"""
    def _sum(ranges: list[dict], mode: str | None = None) -> tuple[int, float]:
        picked = [row for row in ranges
                  if mode is None or str(row.get("mode")) == mode]
        return len(picked), round(sum(
            max(0.0, float(row["end_s"]) - float(row["start_s"])) for row in picked), 3)

    scanned = list(report.get("scanned_ranges") or [])
    fine_count, fine_s = _sum(scanned, "fine")
    index_count, index_s = _sum(scanned, "index_only")
    missed_count, missed_s = _sum(list(report.get("unscanned_ranges") or []))
    return {
        "fine": {"ranges": fine_count, "seconds": fine_s},
        "index_only": {"ranges": index_count, "seconds": index_s},
        "unscanned": {"ranges": missed_count, "seconds": missed_s},
    }


def statement(report: dict, lang: str = "zh") -> str:
    """双语覆盖声明；数字来自报告本身，不另算。"""
    data = counts(report)
    if lang == "en":
        return (f"Watched {data['fine']['ranges']} ranges, indexed "
                f"{data['index_only']['ranges']} ranges, and left "
                f"{data['unscanned']['ranges']} ranges unviewed; unviewed ranges are "
                "never treated as 'did not happen'.")
    return (f"细看 {data['fine']['ranges']} 段、仅索引 {data['index_only']['ranges']} 段、"
            f"未查看 {data['unscanned']['ranges']} 段；未查看区间不会被当作“没有发生”。")
