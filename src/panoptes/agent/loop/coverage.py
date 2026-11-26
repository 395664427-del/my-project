"""覆盖六分区（032 · T041；033 §判据 D8/FI-023；P0-3）。

时间轴被切成六个互斥集合：

| 区 | 含义 | 能支撑什么结论 |
|---|---|---|
| `inspected` | 真的逐帧看过画面（precision=coarse/fine/frame） | 观察级结论 |
| `measured` | 有**有效**测量值（数值+方法+有效性） | 定量结论（接触/间隙/停留） |
| `sampled` | 稀疏抽样（必须带密度 count/fps） | 只能说"抽样未发现"，不能说"没有" |
| `indexed` | 只读过目录/字幕/检索，没看画面 | 只能说"索引显示…" |
| `failed` | 试过，工具失败/超时 | **不能当"没有"**（宪法 V） |
| `unknown` | 什么都没做（由其余五区补集导出） | **不能有任何结论** |

两条不变量：

1. **平账**：五区 + unknown 的并集 = `[0, duration]`，且两两不相交；
2. **失败不朽**：成功重试可以把 `failed` 投影掉，但 `failed_history` 只增不减，
   审计时仍能看到"这段曾经失败过"。

优先级（同一段被多次覆盖时保留最高档）：
`inspected > measured > sampled > indexed > failed`。
"""

from __future__ import annotations

from typing import Any, Iterable

Span = tuple[float, float]

#: 浮点比较容差（秒）。时间戳保留三位小数。
EPS = 1e-6
#: 小于这个宽度的"缺口"是浮点边界/取整噪声（24fps 一帧约 0.042s），
#: 不应作为「未看区间」展示——否则会出现 42.583–42.583 的假缺口。
MIN_SPAN_S = 0.05

#: **六分区规范名**（T134 / FR-102）：`unknown` = 未看（导出量，不可直接写）。
PARTITIONS: tuple[str, ...] = ("inspected", "measured", "sampled", "indexed",
                               "failed", "unknown")
#: 旧文案/别名 → 规范名（对外只暴露规范名；别名只用于兼容旧产物）。
PARTITION_ALIASES: dict[str, str] = {
    "unseen": "unknown",
    "not_watched": "unknown",
    "not_seen": "unknown",
    "viewed": "inspected",
    "measured_valid": "measured",
}
#: 五个可写分区（unknown 是导出量，不可直接写）。
LANES: tuple[str, ...] = tuple(name for name in PARTITIONS if name != "unknown")

#: 每个分区保留的条目字段（其余字段丢弃，避免把任意 payload 带进账本）。
_LANE_FIELDS: dict[str, tuple[str, ...]] = {
    "inspected": ("precision", "fps"),
    "measured": ("metric", "method", "validity"),
    "sampled": ("density", "tool"),
    "indexed": ("source",),
    "failed": ("reason_code",),
}


def _clip(spans: Iterable[Span], duration: float) -> list[Span]:
    out: list[Span] = []
    for t0, t1 in spans:
        a, b = max(0.0, float(t0)), min(float(duration), float(t1))
        if b - a > EPS:
            out.append((a, b))
    return out


def normalize(spans: Iterable[Span], duration: float) -> list[Span]:
    """裁剪到 `[0, duration]`、排序并合并重叠区间。"""
    items = sorted(_clip(spans, duration))
    merged: list[Span] = []
    for t0, t1 in items:
        if merged and t0 <= merged[-1][1] + EPS:
            merged[-1] = (merged[-1][0], max(merged[-1][1], t1))
        else:
            merged.append((t0, t1))
    return merged


def total_seconds(spans: Iterable[Span]) -> float:
    return round(sum(b - a for a, b in spans), 6)


def subtract(spans: Iterable[Span], remove: Iterable[Span], duration: float) -> list[Span]:
    """`spans - remove`，按区间切分。"""
    keep = normalize(spans, duration)
    cut = normalize(remove, duration)
    out: list[Span] = []
    for t0, t1 in keep:
        cursor = t0
        for r0, r1 in cut:
            if r1 <= cursor or r0 >= t1:
                continue
            if r0 > cursor:
                out.append((cursor, min(r0, t1)))
            cursor = max(cursor, r1)
            if cursor >= t1:
                break
        if cursor < t1:
            out.append((cursor, t1))
    return [(a, b) for a, b in out if b - a > EPS]


def complement(spans: Iterable[Span], duration: float) -> list[Span]:
    """`[0, duration]` 减去已覆盖集合。"""
    covered = normalize(spans, duration)
    out: list[Span] = []
    cursor = 0.0
    for t0, t1 in covered:
        if t0 - cursor > EPS:
            out.append((cursor, t0))
        cursor = max(cursor, t1)
    if duration - cursor > EPS:
        out.append((cursor, duration))
    return out


def empty(duration: float) -> dict[str, Any]:
    """初始覆盖：全片未知。"""
    d = round(max(0.0, float(duration)), 6)
    return {
        "duration_s": d,
        "accounted_s": 0.0,
        "inspected": [],
        "measured": [],
        "sampled": [],
        "indexed": [],
        "unknown": [{"t_start": 0.0, "t_end": d}] if d > EPS else [],
        "failed": [],
        "failed_history": [],
    }


def _bucket_spans(cov: dict[str, Any], key: str) -> list[Span]:
    out: list[Span] = []
    for item in cov.get(key) or []:
        if isinstance(item, dict):
            out.append((float(item.get("t_start", 0.0)), float(item.get("t_end", 0.0))))
    return out


def _normalize_entry(lane: str, item: dict[str, Any], duration: float) -> dict[str, Any] | None:
    t0 = max(0.0, float(item.get("t_start", 0.0)))
    t1 = min(duration, float(item.get("t_end", 0.0)))
    if t1 - t0 <= EPS:
        return None
    entry: dict[str, Any] = {"t_start": round(t0, 6), "t_end": round(t1, 6)}
    for field in _LANE_FIELDS.get(lane, ()):
        if field not in item:
            continue
        value = item[field]
        if field == "density":
            try:
                count = int((value or {}).get("count") or 0)
                fps = float((value or {}).get("fps") or 0.0)
            except (TypeError, ValueError, AttributeError):
                continue
            if count > 0:
                entry["density"] = {"count": count, "fps": round(max(0.0, fps), 6)}
        elif field == "fps":
            try:
                entry["fps"] = float(value)  # type: ignore[arg-type]
            except (TypeError, ValueError):
                continue
        elif field == "precision":
            precision = str(value or "coarse")
            entry["precision"] = precision if precision in ("coarse", "fine", "frame") else "coarse"
        else:
            entry[field] = str(value)
    # 分区必填字段的兜底（schema 要求 required；缺了会让契约测试失败）。
    if lane == "inspected" and "precision" not in entry:
        entry["precision"] = "coarse"
    if lane == "measured":
        entry.setdefault("metric", "gap")
        entry.setdefault("method", "unknown")
        entry.setdefault("validity", "unknown")
    if lane == "sampled" and "density" not in entry:
        entry["density"] = {"count": 1, "fps": 0.0}
    if lane == "indexed":
        entry.setdefault("source", "catalog")
    if lane == "failed":
        entry.setdefault("reason_code", "unavailable")
    return entry


def _rebuild_lane(entries: list[dict[str, Any]], spans: list[Span], lane: str) -> list[dict[str, Any]]:
    """按切分后的区间重建条目，尽量沿用原条目的分区字段。"""
    out: list[dict[str, Any]] = []
    for t0, t1 in spans:
        item: dict[str, Any] = {"t_start": round(t0, 6), "t_end": round(t1, 6)}
        for entry in entries:
            e0, e1 = float(entry.get("t_start", 0.0)), float(entry.get("t_end", 0.0))
            if e1 > t0 + EPS and e0 < t1 - EPS:
                for field in _LANE_FIELDS.get(lane, ()):
                    if field in entry:
                        item[field] = entry[field]
                break
        # 兜底同 `_normalize_entry`
        if lane == "inspected" and "precision" not in item:
            item["precision"] = "coarse"
        if lane == "measured":
            item.setdefault("metric", "gap")
            item.setdefault("method", "unknown")
            item.setdefault("validity", "unknown")
        if lane == "sampled" and "density" not in item:
            item["density"] = {"count": 1, "fps": 0.0}
        if lane == "indexed":
            item.setdefault("source", "catalog")
        if lane == "failed":
            item.setdefault("reason_code", "unavailable")
        out.append(item)
    return out


def merge(cov: dict[str, Any], delta: dict[str, Any] | None) -> dict[str, Any]:
    """把一步的 `coverage_delta` 并入覆盖。返回新对象（不就地修改）。"""
    delta = delta or {}
    duration = float(cov.get("duration_s") or 0.0)
    lanes: dict[str, list[dict[str, Any]]] = {
        lane: list(cov.get(lane) or []) for lane in LANES
    }
    history: list[dict[str, Any]] = list(cov.get("failed_history") or [])
    for lane in LANES:
        for item in delta.get(lane) or []:
            if not isinstance(item, dict):
                continue
            entry = _normalize_entry(lane, item, duration)
            if entry is None:
                continue
            lanes[lane].append(entry)
            if lane == "failed":
                history.append(dict(entry))

    # 优先级：inspected > measured > sampled > indexed > failed。
    inspected = normalize(_bucket_spans({"inspected": lanes["inspected"]}, "inspected"), duration)
    measured = subtract(
        normalize(_bucket_spans({"measured": lanes["measured"]}, "measured"), duration),
        inspected, duration)
    sampled = subtract(
        normalize(_bucket_spans({"sampled": lanes["sampled"]}, "sampled"), duration),
        [*inspected, *measured], duration)
    indexed = subtract(
        normalize(_bucket_spans({"indexed": lanes["indexed"]}, "indexed"), duration),
        [*inspected, *measured, *sampled], duration)
    failed = subtract(
        normalize(_bucket_spans({"failed": lanes["failed"]}, "failed"), duration),
        [*inspected, *measured, *sampled, *indexed], duration)

    lanes["inspected"] = _rebuild_lane(lanes["inspected"], inspected, "inspected")
    lanes["measured"] = _rebuild_lane(lanes["measured"], measured, "measured")
    lanes["sampled"] = _rebuild_lane(lanes["sampled"], sampled, "sampled")
    lanes["indexed"] = _rebuild_lane(lanes["indexed"], indexed, "indexed")
    lanes["failed"] = _rebuild_lane(lanes["failed"], failed, "failed")

    unknown = complement(
        [*inspected, *measured, *sampled, *indexed, *failed], duration)
    accounted = round(duration - total_seconds(unknown), 6)
    return {
        "duration_s": round(duration, 6),
        "accounted_s": accounted,
        "inspected": lanes["inspected"],
        "measured": lanes["measured"],
        "sampled": lanes["sampled"],
        "indexed": lanes["indexed"],
        "unknown": [{"t_start": round(a, 6), "t_end": round(b, 6)} for a, b in unknown],
        "failed": lanes["failed"],
        "failed_history": history,
    }


def gaps(cov: dict[str, Any]) -> list[dict[str, Any]]:
    """答案里的 `gaps`：**未看 ∪ 取证失败**，按时间排序。"""
    out: list[dict[str, Any]] = []
    for item in cov.get("unknown") or []:
        t0 = float(item.get("t_start", 0.0)) if isinstance(item, dict) else float(item[0])
        t1 = float(item.get("t_end", 0.0)) if isinstance(item, dict) else float(item[1])
        if t1 - t0 <= MIN_SPAN_S:
            # 浮点边界（duration=42.583333 等）不能变成一条 42.583–42.583 的假缺口。
            continue
        out.append({"t_start": round(t0, 3), "t_end": round(t1, 3),
                    "kind": "unknown", "reason_zh": "未看", "reason_en": "not watched"})
    duration = float(cov.get("duration_s") or 0.0)
    failed_spans: list[Span] = []
    reasons: dict[tuple[float, float], str] = {}
    for item in cov.get("failed") or []:
        t0 = float(item.get("t_start", 0.0))
        t1 = float(item.get("t_end", 0.0))
        code = str(item.get("reason_code") or "unavailable")
        if t1 - t0 <= EPS:
            continue
        reasons[(t0, t1)] = code
        failed_spans.append((t0, t1))
    for t0, t1 in normalize(failed_spans, duration):
        code = reasons.get((t0, t1)) or next(iter(reasons.values()), "unavailable")
        out.append({"t_start": round(t0, 3), "t_end": round(t1, 3),
                    "kind": "failed", "reason_code": code,
                    "reason_zh": f"取证失败（{code}）",
                    "reason_en": f"evidence collection failed ({code})"})
    out.sort(key=lambda x: (x["t_start"], x["t_end"]))
    return out


def gaps_total_seconds(cov: dict[str, Any]) -> float:
    return round(sum(g["t_end"] - g["t_start"] for g in gaps(cov)), 3)


def is_full(cov: dict[str, Any]) -> bool:
    """分区平账（没有 unknown / failed）——不等于"可以否定"，见 `is_negative_ready`。"""
    return not (cov.get("unknown") or cov.get("failed"))


def is_negative_ready(cov: dict[str, Any]) -> bool:
    """**否定性结论（没有/未发现）的准入条件**（P0-3）。

    只有全片都达到"已细看/已测量"，才允许说"没有"；只有索引或抽样时，
    最多只能说"抽样未发现 / 索引未见"。
    """
    if not is_full(cov):
        return False
    duration = float(cov.get("duration_s") or 0.0)
    for lane in ("sampled", "indexed"):
        if _lane_seconds(cov, lane, duration) > EPS:
            return False
    return True


def ratio(cov: dict[str, Any]) -> float:
    duration = float(cov.get("duration_s") or 0.0)
    if duration <= EPS:
        return 0.0
    return round(min(1.0, float(cov.get("accounted_s") or 0.0) / duration), 6)


def evidence_ratio(cov: dict[str, Any]) -> float:
    """已细看 + 已测量的占比；用于"还能不能继续推进"的判断，不用于否定。"""
    duration = float(cov.get("duration_s") or 0.0)
    if duration <= EPS:
        return 0.0
    value = _lane_seconds(cov, "inspected", duration) + _lane_seconds(cov, "measured", duration)
    return round(min(1.0, value / duration), 6)


def _lane_seconds(cov: dict[str, Any], key: str, duration: float) -> float:
    """分区时长必须**先合并再求和**，否则同一段被多个原语覆盖时会被重复计数。"""
    return total_seconds(normalize(_bucket_spans(cov, key), duration))


def partition(cov: dict[str, Any]) -> dict[str, float]:
    """六分区秒数（含 unknown），用于属性测试与账本展示。"""
    duration = float(cov.get("duration_s") or 0.0)
    out = {lane: _lane_seconds(cov, lane, duration) for lane in LANES}
    out["unknown"] = _lane_seconds(cov, "unknown", duration)
    return out


def sampled_density(cov: dict[str, Any]) -> dict[str, Any]:
    """抽样分区的**总帧数 / 覆盖秒数 / 实际 fps**（FR-103/106）。

    同一段被多次 scan 时按条目累加；没有抽样条目返回 `{frames:0, span_s:0, fps:None}`。
    fps 为 None 表示"密度未知"，不得当成 0 或达标。
    """
    frames = 0
    seconds = 0.0
    for entry in cov.get("sampled") or []:
        density = dict(entry.get("density") or {})
        frames += int(density.get("count") or density.get("frames") or 0)
        seconds += max(0.0, float(entry.get("t_end") or 0.0)
                       - float(entry.get("t_start") or 0.0))
    fps = round(frames / seconds, 6) if seconds > 0 else None
    return {"frames": frames, "span_s": round(seconds, 6), "fps": fps}


def describe(cov: dict[str, Any], lang: str = "zh") -> str:
    """一句话覆盖声明（进提示词与答案）。抽样段必须带帧数/秒数/密度（FR-106）。"""
    zh = lang != "en"
    s = partition(cov)
    density = sampled_density(cov)
    sampled_zh = (f"抽样 {s['sampled']:.1f}s"
                  + (f"（{density['frames']} 帧 / {density['span_s']:.1f}s / "
                     f"{density['fps']:.2f}fps）" if density["frames"] else ""))
    sampled_en = (f"sampled {s['sampled']:.1f}s"
                  + (f" ({density['frames']} frames / {density['span_s']:.1f}s / "
                     f"{density['fps']:.2f}fps)" if density["frames"] else ""))
    if zh:
        return (f"覆盖 {ratio(cov) * 100:.0f}%：细看 {s['inspected']:.1f}s，"
                f"测量 {s['measured']:.1f}s，{sampled_zh}，"
                f"仅索引 {s['indexed']:.1f}s，未看 {s['unknown']:.1f}s，"
                f"失败 {s['failed']:.1f}s")
    return (f"coverage {ratio(cov) * 100:.0f}%: fine {s['inspected']:.1f}s, "
            f"measured {s['measured']:.1f}s, {sampled_en}, "
            f"indexed {s['indexed']:.1f}s, unwatched {s['unknown']:.1f}s, "
            f"failed {s['failed']:.1f}s")


__all__ = [
    "EPS",
    "MIN_SPAN_S",
    "LANES",
    "PARTITIONS",
    "PARTITION_ALIASES",
    "complement",
    "describe",
    "evidence_ratio",
    "_lane_seconds",
    "empty",
    "gaps",
    "gaps_total_seconds",
    "is_full",
    "is_negative_ready",
    "merge",
    "normalize",
    "partition",
    "ratio",
    "sampled_density",
    "subtract",
    "total_seconds",
]
