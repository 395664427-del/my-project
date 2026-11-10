"""覆盖四分区（032 · T041 提前落地，供内核与不变量共用）。

时间轴被切成四个互斥集合：

| 区 | 含义 | 能支撑什么结论 |
|---|---|---|
| `inspected` | 真的看过画面（附精度 coarse/fine/frame） | 可以下观察级结论 |
| `indexed` | 只读过目录/字幕，没看画面 | 只能说"索引显示…"，不能说"我看到…" |
| `unknown` | 什么都没做 | **不能有任何结论** |
| `failed` | 试过，工具失败/超时 | **不能当"没有"**（宪法 V） |

不变量：四者之和恒等于时长（`accounted_s + unknown == duration_s`）。
这条恒等式就是"诚实"的形式化——答案里的 `gaps` 必须等于 `unknown ∪ failed`。
"""

from __future__ import annotations

from typing import Any, Iterable

Span = tuple[float, float]

#: 浮点比较容差（秒）。取 1e-6 是因为时间戳保留三位小数。
EPS = 1e-6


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
    """`spans - remove`，按区间切分。

    为什么需要它：同一段可能先"取证失败"、后"真的看到了"。如果失败记录一直留着，
    答案会把已经看过的区间又报成缺口——那是比"漏报"更难解释的自相矛盾。
    视觉证据优先于失败记录。
    """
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
        "indexed": [],
        "unknown": [{"t_start": 0.0, "t_end": d}] if d > EPS else [],
        "failed": [],
    }


def _bucket_spans(cov: dict[str, Any], key: str) -> list[Span]:
    out: list[Span] = []
    for item in cov.get(key) or []:
        if isinstance(item, dict):
            out.append((float(item.get("t_start", 0.0)), float(item.get("t_end", 0.0))))
    return out


def _rebuild(entries: list[dict[str, Any]], spans: list[Span], key: str,
             default: str) -> list[dict[str, Any]]:
    """按切分后的区间重建条目，尽量沿用原条目的分类字段（source / reason_code）。"""
    out: list[dict[str, Any]] = []
    for t0, t1 in spans:
        value = default
        for entry in entries:
            e0, e1 = float(entry.get("t_start", 0.0)), float(entry.get("t_end", 0.0))
            if e1 > t0 + EPS and e0 < t1 - EPS:
                value = str(entry.get(key) or default)
                break
        item = {"t_start": round(t0, 6), "t_end": round(t1, 6)}
        item[key] = value
        out.append(item)
    return out


def merge(cov: dict[str, Any], delta: dict[str, Any] | None) -> dict[str, Any]:
    """把一步的 `coverage_delta` 并入覆盖。返回新对象（不就地修改）。

    `delta` 形如 `{"inspected": [{t_start,t_end,precision,fps?}], "indexed": [...],
    "failed": [...]}`；缺省键视为不变。
    """
    delta = delta or {}
    duration = float(cov.get("duration_s") or 0.0)
    lanes: dict[str, list[dict[str, Any]]] = {
        "inspected": list(cov.get("inspected") or []),
        "indexed": list(cov.get("indexed") or []),
        "failed": list(cov.get("failed") or []),
    }
    for key in lanes:
        for item in delta.get(key) or []:
            if not isinstance(item, dict):
                continue
            t0 = max(0.0, float(item.get("t_start", 0.0)))
            t1 = min(duration, float(item.get("t_end", 0.0)))
            if t1 - t0 <= EPS:
                continue
            entry = {"t_start": round(t0, 6), "t_end": round(t1, 6)}
            if key == "inspected":
                entry["precision"] = str(item.get("precision") or "coarse")
                if item.get("fps") is not None:
                    entry["fps"] = float(item["fps"])
            elif key == "indexed":
                entry["source"] = str(item.get("source") or "catalog")
            else:
                entry["reason_code"] = str(item.get("reason_code") or "unavailable")
            lanes[key].append(entry)

    # 细看优先：同一段既 inspected 又 indexed 时只保留 inspected（避免重复计数）。
    inspected_spans = normalize(_bucket_spans({"inspected": lanes["inspected"]}, "inspected"), duration)
    failed_spans = normalize(_bucket_spans({"failed": lanes["failed"]}, "failed"), duration)
    indexed_spans = normalize(_bucket_spans({"indexed": lanes["indexed"]}, "indexed"), duration)
    # 细看优先：同一段既"失败/仅索引"又"真的看过"时，以看过为准。
    # 注意：**必须用切分后的区间重建条目**，否则原始条目被整体丢弃后，
    # 剩下的部分既不进 failed 也不进 unknown，账本会静默少一段。
    indexed_spans = subtract(indexed_spans, inspected_spans, duration)
    failed_spans = subtract(failed_spans, inspected_spans, duration)
    lanes["indexed"] = _rebuild(lanes["indexed"], indexed_spans, "source", "catalog")
    lanes["failed"] = _rebuild(lanes["failed"], failed_spans, "reason_code", "unavailable")
    covered = normalize([*inspected_spans, *indexed_spans, *failed_spans], duration)
    unknown = complement(covered, duration)
    accounted = round(duration - total_seconds(unknown), 6)
    return {
        "duration_s": round(duration, 6),
        "accounted_s": accounted,
        "inspected": lanes["inspected"],
        "indexed": lanes["indexed"],
        "unknown": [{"t_start": round(a, 6), "t_end": round(b, 6)} for a, b in unknown],
        "failed": lanes["failed"],
    }


def gaps(cov: dict[str, Any]) -> list[dict[str, Any]]:
    """答案里的 `gaps`：**未看 ∪ 取证失败**，按时间排序。

    FR-039：这两类必须全部披露，不能只报"未看"而漏掉"失败"——后者更危险，
    因为它看起来像"看过但没问题"。
    """
    out: list[dict[str, Any]] = []
    for item in cov.get("unknown") or []:
        t0 = float(item.get("t_start", 0.0)) if isinstance(item, dict) else float(item[0])
        t1 = float(item.get("t_end", 0.0)) if isinstance(item, dict) else float(item[1])
        out.append({"t_start": round(t0, 3), "t_end": round(t1, 3),
                    "kind": "unknown", "reason_zh": "未看", "reason_en": "not watched"})
    # 失败段可能被多个原语重复覆盖（同一窗口先 catalog 失败、再 skim 失败），
    # 必须先合并再输出，否则答案里的"未覆盖秒数"会超过视频时长——那是最刺眼的
    # 一类自相矛盾。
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
    """`unknown` 与 `failed` 都为空 —— 只有这时才允许说"未发现异常"（FR-040）。"""
    return not (cov.get("unknown") or cov.get("failed"))


def ratio(cov: dict[str, Any]) -> float:
    duration = float(cov.get("duration_s") or 0.0)
    if duration <= EPS:
        return 0.0
    return round(min(1.0, float(cov.get("accounted_s") or 0.0) / duration), 6)


def _lane_seconds(cov: dict[str, Any], key: str, duration: float) -> float:
    """分区时长必须**先合并再求和**，否则同一段被两个原语覆盖时会被重复计数。"""
    return total_seconds(normalize(_bucket_spans(cov, key), duration))


def describe(cov: dict[str, Any], lang: str = "zh") -> str:
    """一句话覆盖声明（进提示词与答案）。"""
    zh = lang != "en"
    duration = float(cov.get("duration_s") or 0.0)
    unknown_s = _lane_seconds(cov, "unknown", duration)
    if zh:
        return (f"覆盖 {ratio(cov) * 100:.0f}%：细看 {_lane_seconds(cov, 'inspected', duration):.1f}s，"
                f"仅索引 {_lane_seconds(cov, 'indexed', duration):.1f}s，"
                f"未看 {unknown_s:.1f}s，失败 {_lane_seconds(cov, 'failed', duration):.1f}s")
    return (f"coverage {ratio(cov) * 100:.0f}%: fine {_lane_seconds(cov, 'inspected', duration):.1f}s, "
            f"indexed {_lane_seconds(cov, 'indexed', duration):.1f}s, "
            f"unwatched {unknown_s:.1f}s, failed {_lane_seconds(cov, 'failed', duration):.1f}s")


__all__ = [
    "EPS",
    "complement",
    "describe",
    "_lane_seconds",
    "empty",
    "gaps",
    "gaps_total_seconds",
    "is_full",
    "merge",
    "normalize",
    "subtract",
    "ratio",
    "total_seconds",
]
