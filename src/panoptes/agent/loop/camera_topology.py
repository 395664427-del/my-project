"""跨源时钟偏移 + 相机拓扑门控 + 跨源 ReID 候选（033 · T070/T071 · design §11.2）。

多机位把"同一件事"拼起来之前，先得回答两个物理问题：**两路钟差多少**、
**这两台相机在通行时间上可不可能接力**。本模块只做这两件事和由此派生的候选：

1. **时钟偏移**（`ClockOffset`）：`offset_ms` 是 `clock_to - clock_from`
   （同一事件在 to 机位钟面上比 from 机位大多少毫秒），必须带 `confidence`。
   **未知偏移不是偏移 0**：`unknown=True` 时把允许窗口按 `window_ms` 扩大，
   只在"即使按最宽窗口也物理不可能"时才拒绝；不确定一律 `verdict="unknown"`。
2. **相机拓扑/通行时间门控**（`CameraEdge` + `CameraTopology.reachability`）：
   给定 A 离开时刻与 B 出现时刻，判断"能不能在通行时间内接力"。输出含
   `offset/edge/elapsed/window` 的 `trace`，任何拒绝都能追溯。
3. **跨源 ReID 候选**（`reid_candidates`）：外观余弦相似 + 时空可达 → **只输出候选**
   （`candidate_only=True`、`identity_claim=False`）；相似度是余弦，不是概率；不做
   身份确认。缺外观向量/维度不符 → 逐对进 `skipped`，不当成"不像"。

**边界**：本模块不检测/不跟踪、不读视频、不调模型；没有真实多机位素材与 GT。
偏移除"锚点实测"外不做自动估计（自动估偏移需要同步事件，属后续任务）；
通行时间来自调用方登记的拓扑，本模块不猜地理/路网。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

#: 未知偏移的默认窗口（毫秒）：±60s，足够盖住常见的手动校时误差，但仍要求复核。
DEFAULT_UNKNOWN_OFFSET_WINDOW_MS = 60_000.0
#: 通行时间门控的默认容差（秒）：边界附近不硬断，进 `unknown`。
DEFAULT_PASS_TIME_TOLERANCE_S = 2.0
#: ReID 候选的最低余弦相似度（仅排序门槛，不是身份概率）。
DEFAULT_MIN_SIMILARITY = 0.6

METHOD = "camera_topology.v1"
OFFSET_SOURCES: tuple[str, ...] = ("measured", "anchor", "topology", "unknown")
VERDICTS: tuple[str, ...] = ("possible", "rejected", "unknown")

_EPS = 1e-9


def _num(value: Any, label: str) -> float:
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{label} 必须是数值，收到 {value!r}")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} 必须是数值，收到 {value!r}") from exc
    if not math.isfinite(number):
        raise ValueError(f"{label} 必须是有限数值，收到 {value!r}")
    return number


def _confidence(value: Any, label: str = "confidence") -> float:
    number = _num(value, label)
    if not 0.0 <= number <= 1.0:
        raise ValueError(f"{label} 必须在 0–1，收到 {number!r}")
    return round(number, 4)


def _text(value: Any, label: str, *, required: bool = True) -> str:
    text = str(value or "").strip()
    if required and not text:
        raise ValueError(f"{label} 不能为空")
    return text


@dataclass(frozen=True)
class ClockOffset:
    """两路时钟的偏移/不确定度。`offset_ms = clock_to - clock_from`。"""

    offset_ms: float | None
    confidence: float
    source: str = "unknown"
    window_ms: float = DEFAULT_UNKNOWN_OFFSET_WINDOW_MS
    unknown: bool = False
    basis: tuple[str, ...] = ()
    note_zh: str = ""
    note_en: str = ""

    def __post_init__(self) -> None:
        source = _text(self.source, "source")
        if source not in OFFSET_SOURCES:
            raise ValueError(f"source 必须是 {'/'.join(OFFSET_SOURCES)}，收到 {source!r}")
        confidence = _confidence(self.confidence)
        window = _num(self.window_ms, "window_ms")
        if window < 0:
            raise ValueError(f"window_ms 不能为负，收到 {window!r}")
        if self.unknown or self.offset_ms is None:
            offset = None
            unknown = True
            if confidence > 0:
                raise ValueError("未知偏移的 confidence 必须为 0（不能拿猜测的置信）")
        else:
            offset = round(_num(self.offset_ms, "offset_ms"), 3)
            unknown = False
        object.__setattr__(self, "source", source)
        object.__setattr__(self, "confidence", confidence)
        object.__setattr__(self, "window_ms", round(window, 3))
        object.__setattr__(self, "offset_ms", offset)
        object.__setattr__(self, "unknown", unknown)
        object.__setattr__(self, "basis", tuple(str(item) for item in self.basis))

    @property
    def offset_s(self) -> float:
        """标称偏移（秒）；未知偏移按 0 参与窗口计算，但 `unknown=True` 必须被看到。"""
        return 0.0 if self.offset_ms is None else self.offset_ms / 1000.0

    @property
    def uncertainty_s(self) -> float:
        return round(self.window_ms / 1000.0, 6)

    def to_dict(self) -> dict[str, Any]:
        return {
            "offset_ms": self.offset_ms,
            "offset_s": round(self.offset_s, 6),
            "confidence": self.confidence,
            "source": self.source,
            "window_ms": self.window_ms,
            "uncertainty_s": self.uncertainty_s,
            "unknown": self.unknown,
            "basis": list(self.basis),
            "note_zh": self.note_zh,
            "note_en": self.note_en,
        }


def measured_offset(anchor_from_ms: Any, anchor_to_ms: Any, *, confidence: Any = 0.8,
                    window_ms: Any = 500.0, basis: Sequence[str] = (),
                    note_zh: str = "", note_en: str = "") -> ClockOffset:
    """从同一事件的锚点实测偏移：`offset_ms = to - from`；必须给置信与误差窗口。"""
    delta = round((_num(anchor_to_ms, "anchor_to_ms")
                   - _num(anchor_from_ms, "anchor_from_ms")), 3)
    return ClockOffset(offset_ms=delta, confidence=_confidence(confidence),
                       source="measured", window_ms=_num(window_ms, "window_ms"),
                       unknown=False, basis=tuple(basis) or ("anchor_pair",),
                       note_zh=note_zh or f"锚点实测偏移 {delta:.0f}ms",
                       note_en=note_en or f"offset measured from an anchor pair: {delta:.0f}ms")


def unknown_offset(*, window_ms: Any = DEFAULT_UNKNOWN_OFFSET_WINDOW_MS,
                   basis: Sequence[str] = (), note_zh: str = "",
                   note_en: str = "") -> ClockOffset:
    """未知偏移：偏移记 None、置信 0，**扩大窗口**；不得当成"偏移 0、完全对齐"。"""
    return ClockOffset(
        offset_ms=None, confidence=0.0, source="unknown",
        window_ms=_num(window_ms, "window_ms"), unknown=True,
        basis=tuple(basis) or ("offset_unknown",),
        note_zh=note_zh or ("两路时钟偏移未知：按最宽窗口处理并标不确定，"
                            "不能当成已对齐"),
        note_en=note_en or ("clock offset between the sources is unknown: treat the widest "
                            "window as uncertain; it is not 'aligned'"))


def offset_from(raw: Any) -> ClockOffset:
    """把 ClockOffset / 映射（offset_ms/confidence/window_ms/unknown）归一。"""
    if isinstance(raw, ClockOffset):
        return raw
    if raw is None:
        return unknown_offset()
    if isinstance(raw, Mapping):
        window = raw.get("window_ms", DEFAULT_UNKNOWN_OFFSET_WINDOW_MS)
        unknown = bool(raw.get("unknown", raw.get("offset_ms") is None))
        if unknown or raw.get("offset_ms") is None:
            return unknown_offset(window_ms=window,
                                  basis=tuple(raw.get("basis") or ()),
                                  note_zh=str(raw.get("note_zh") or ""),
                                  note_en=str(raw.get("note_en") or ""))
        return ClockOffset(
            offset_ms=raw.get("offset_ms"),
            confidence=raw.get("confidence", 0.0),
            source=str(raw.get("source") or "measured"),
            window_ms=window, unknown=False,
            basis=tuple(raw.get("basis") or ()),
            note_zh=str(raw.get("note_zh") or ""),
            note_en=str(raw.get("note_en") or ""),
        )
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        # 只给数值时按"实测偏移"处理，但没有误差窗口 → 用 0 窗口会过度自信，拒绝。
        raise ValueError("offset 只给数值不够：需要带 confidence 与 window_ms 的 ClockOffset/映射")
    raise ValueError(f"offset 类型不支持：{type(raw).__name__}")


@dataclass(frozen=True)
class CameraEdge:
    """A→B 的通行时间窗口（秒）。太快 = 物理不可能；超过 max = 也可能但需解释。"""

    from_camera: str
    to_camera: str
    min_pass_s: float
    max_pass_s: float | None = None
    confidence: float = 0.8
    note_zh: str = ""
    note_en: str = ""

    def __post_init__(self) -> None:
        from_camera = _text(self.from_camera, "from_camera")
        to_camera = _text(self.to_camera, "to_camera")
        if from_camera == to_camera:
            raise ValueError("相机拓扑边不能自环")
        min_pass = _num(self.min_pass_s, "min_pass_s")
        if min_pass < 0:
            raise ValueError("min_pass_s 不能为负")
        max_pass = None if self.max_pass_s is None else _num(self.max_pass_s, "max_pass_s")
        if max_pass is not None and max_pass < min_pass:
            raise ValueError("max_pass_s 不能小于 min_pass_s")
        object.__setattr__(self, "from_camera", from_camera)
        object.__setattr__(self, "to_camera", to_camera)
        object.__setattr__(self, "min_pass_s", round(min_pass, 6))
        object.__setattr__(self, "max_pass_s", None if max_pass is None else round(max_pass, 6))
        object.__setattr__(self, "confidence", _confidence(self.confidence))

    def to_dict(self) -> dict[str, Any]:
        return {
            "from_camera": self.from_camera,
            "to_camera": self.to_camera,
            "min_pass_s": self.min_pass_s,
            "max_pass_s": self.max_pass_s,
            "confidence": self.confidence,
            "note_zh": self.note_zh,
            "note_en": self.note_en,
        }


def _camera_id(raw: Any, index: int) -> str:
    if isinstance(raw, Mapping):
        return _text(raw.get("camera_id") or raw.get("id"), f"cameras[{index}].camera_id")
    return _text(raw, f"cameras[{index}]")


def _edge(raw: Any, index: int) -> CameraEdge:
    if isinstance(raw, CameraEdge):
        return raw
    if not isinstance(raw, Mapping):
        raise ValueError(f"edges[{index}] 必须是 CameraEdge 或对象")
    return CameraEdge(
        from_camera=raw.get("from_camera") or raw.get("from"),
        to_camera=raw.get("to_camera") or raw.get("to"),
        min_pass_s=raw.get("min_pass_s", raw.get("min_pass_time_s")),
        max_pass_s=raw.get("max_pass_s", raw.get("max_pass_time_s")),
        confidence=raw.get("confidence", 0.8),
        note_zh=str(raw.get("note_zh") or ""), note_en=str(raw.get("note_en") or ""),
    )


class CameraTopology:
    """相机集合 + 通行时间边。门控结论带 `trace`（偏移/边/窗口），可追溯。"""

    def __init__(self, cameras: Sequence[Any] = (), edges: Sequence[Any] = ()) -> None:
        self._cameras: list[str] = []
        for index, raw in enumerate(cameras):
            self._cameras.append(_camera_id(raw, index))
        self._edges: dict[tuple[str, str], CameraEdge] = {}
        for index, raw in enumerate(edges):
            self.add_edge(_edge(raw, index))

    @property
    def cameras(self) -> tuple[str, ...]:
        return tuple(self._cameras)

    @property
    def edges(self) -> tuple[CameraEdge, ...]:
        return tuple(self._edges[key] for key in sorted(self._edges))

    def add_camera(self, camera_id: str) -> None:
        camera = _text(camera_id, "camera_id")
        if camera not in self._cameras:
            self._cameras.append(camera)

    def add_edge(self, edge: CameraEdge | Mapping[str, Any]) -> CameraEdge:
        normalized = _edge(edge, 0)
        self._edges[(normalized.from_camera, normalized.to_camera)] = normalized
        for camera in (normalized.from_camera, normalized.to_camera):
            if camera not in self._cameras:
                self._cameras.append(camera)
        return normalized

    def edge(self, from_camera: str, to_camera: str) -> CameraEdge | None:
        return self._edges.get((str(from_camera or ""), str(to_camera or "")))

    def to_dict(self) -> dict[str, Any]:
        return {"method": METHOD, "cameras": list(self._cameras),
                "edges": [edge.to_dict() for edge in self.edges]}

    # -- 门控 -----------------------------------------------------------
    def reachability(self, from_camera: str, to_camera: str, *,
                     t_from_s: Any = None, t_to_s: Any = None,
                     elapsed_s: Any = None, offset: Any = None,
                     tolerance_s: Any = DEFAULT_PASS_TIME_TOLERANCE_S) -> dict[str, Any]:
        """判断 from→to 能否在通行时间内接力。

        三种 verdict：`possible` / `rejected`（带 `reason_code`）/ `unknown`
        （无拓扑边、或偏移窗口盖住通行窗口边界——不确定不写成不可能）。
        """
        from_camera = _text(from_camera, "from_camera")
        to_camera = _text(to_camera, "to_camera")
        tolerance = _num(tolerance_s, "tolerance_s")
        if tolerance < 0:
            raise ValueError("tolerance_s 不能为负")
        clock = offset_from(offset)
        if elapsed_s is None:
            if t_from_s is None or t_to_s is None:
                raise ValueError("reachability 需要 elapsed_s 或同时给 t_from_s/t_to_s")
            raw_elapsed = _num(t_to_s, "t_to_s") - _num(t_from_s, "t_from_s")
        else:
            raw_elapsed = _num(elapsed_s, "elapsed_s")
        aligned = round(raw_elapsed - clock.offset_s, 6)
        uncertainty = clock.uncertainty_s
        low, high = round(aligned - uncertainty, 6), round(aligned + uncertainty, 6)
        edge = self.edge(from_camera, to_camera)
        trace: list[str] = []
        if clock.unknown:
            trace.append(f"offset:unknown±{uncertainty:.1f}s")
        else:
            trace.append(f"offset:measured{clock.offset_ms:.0f}ms±{uncertainty:.1f}s")
        trace.append(f"elapsed:{raw_elapsed:.3f}s→aligned:{aligned:.3f}s")
        result: dict[str, Any] = {
            "method": METHOD,
            "from_camera": from_camera,
            "to_camera": to_camera,
            "elapsed_s": round(raw_elapsed, 6),
            "elapsed_aligned_s": aligned,
            "uncertainty_s": uncertainty,
            "window_s": {"low": low, "high": high},
            "pass_time_s": None,
            "offset": clock.to_dict(),
            "edge": None,
            "confidence": 0.0,
            "trace": trace,
        }
        if edge is None:
            result.update(verdict="unknown", reason_code="no_topology_edge")
            result.update(
                reason_zh=f"没有 {from_camera}→{to_camera} 的通行时间拓扑：不能判定接力",
                reason_en=(f"no travel-time edge for {from_camera}->{to_camera}: "
                           "relay cannot be judged"),
                note_zh="缺拓扑不等于不可能；需要补登记或人工复核",
                note_en="missing topology is not impossibility; register it or review manually",
            )
            trace.append("edge:none")
            return result
        max_allowed = None if edge.max_pass_s is None else edge.max_pass_s + tolerance
        min_allowed = max(0.0, edge.min_pass_s - tolerance)
        result["edge"] = edge.to_dict()
        result["pass_time_s"] = {
            "min": edge.min_pass_s, "max": edge.max_pass_s,
            "tolerance_s": round(tolerance, 3),
            "allowed_min": round(min_allowed, 6),
            "allowed_max": None if max_allowed is None else round(max_allowed, 6),
        }
        trace.append(f"edge:{from_camera}->{to_camera}:"
                     f"{edge.min_pass_s:.1f}–{edge.max_pass_s if edge.max_pass_s is not None else '∞'}s")
        trace.append(f"allowed:[{min_allowed:.1f},{max_allowed if max_allowed is not None else '∞'}]s")
        if high < min_allowed:
            result.update(
                verdict="rejected", reason_code="too_fast",
                reason_zh=(f"即使按最宽时钟窗口也只用了 {high:.1f}s，短于最短通行 "
                           f"{edge.min_pass_s:.1f}s：物理上不可能，不能是同一目标"),
                reason_en=(f"even with the widest clock window only {high:.1f}s elapsed, "
                           f"shorter than the {edge.min_pass_s:.1f}s minimum: physically "
                           "impossible, so it cannot be the same target"),
                confidence=round(edge.confidence, 4),
            )
        elif max_allowed is not None and low > max_allowed:
            result.update(
                verdict="rejected", reason_code="too_slow",
                reason_zh=(f"按最窄窗口也已用 {low:.1f}s，超过最长通行 "
                           f"{edge.max_pass_s:.1f}s：超出通行窗口"),
                reason_en=(f"even with the narrowest window {low:.1f}s elapsed, beyond the "
                           f"{edge.max_pass_s:.1f}s maximum travel time"),
                confidence=round(edge.confidence, 4),
            )
        elif low >= min_allowed and (max_allowed is None or high <= max_allowed):
            result.update(
                verdict="possible", reason_code="within_pass_time",
                reason_zh=(f"落在通行时间窗口内（{low:.1f}–{high:.1f}s）；"
                           "只表示物理可达，不表示同一目标"),
                reason_en=(f"inside the travel-time window ({low:.1f}-{high:.1f}s); this only "
                           "means physically reachable, not the same target"),
                confidence=round(min(edge.confidence, clock.confidence), 4),
            )
        else:
            result.update(
                verdict="unknown", reason_code="boundary_uncertain",
                reason_zh=(f"时钟不确定性使窗口 [{max(0.0, low):.1f},{high:.1f}] 跨越通行"
                           "边界：不确定，按需要复核处理"),
                reason_en=(f"clock uncertainty makes [{max(0.0, low):.1f},{high:.1f}] straddle "
                           "the travel-time boundary: uncertain, needs review"),
                confidence=0.0,
            )
        return result

    def relay_window(self, from_camera: str, to_camera: str, *, t_from_s: Any,
                     offset: Any = None,
                     tolerance_s: Any = DEFAULT_PASS_TIME_TOLERANCE_S) -> dict[str, Any]:
        """给定 A 的时刻，给出 B 上允许的出现窗口（未知偏移时自动扩大）。"""
        from_camera = _text(from_camera, "from_camera")
        to_camera = _text(to_camera, "to_camera")
        moment = _num(t_from_s, "t_from_s")
        tolerance = _num(tolerance_s, "tolerance_s")
        clock = offset_from(offset)
        edge = self.edge(from_camera, to_camera)
        uncertainty = clock.uncertainty_s
        if edge is None:
            return {
                "available": False, "from_camera": from_camera, "to_camera": to_camera,
                "reason_code": "no_topology_edge", "window": None,
                "offset": clock.to_dict(),
                "reason_zh": f"没有 {from_camera}→{to_camera} 的拓扑边：给不出接力窗口",
                "reason_en": (f"no topology edge {from_camera}->{to_camera}: "
                              "a relay window cannot be given"),
                "note_zh": "缺拓扑不等于不可能", "note_en": "missing topology is not impossibility",
            }
        start = max(0.0, moment + clock.offset_s
                    + max(0.0, edge.min_pass_s - tolerance) - uncertainty)
        end = (None if edge.max_pass_s is None else
               moment + clock.offset_s + edge.max_pass_s + tolerance + uncertainty)
        return {
            "available": True, "from_camera": from_camera, "to_camera": to_camera,
            "reason_code": "ok",
            "window": {"t_start": round(start, 6),
                       "t_end": None if end is None else round(end, 6)},
            "offset": clock.to_dict(), "edge": edge.to_dict(),
            "uncertainty_s": uncertainty,
            "reason_zh": "接力窗口按通行时间与时钟不确定度放大；窗口内只是物理可达",
            "reason_en": ("the relay window is widened by travel time and clock uncertainty; "
                          "inside it is only physically reachable"),
        }


# -- 跨源 ReID 候选（T071） ---------------------------------------------

def _cosine(a: Any, b: Any) -> float | None:
    if (not isinstance(a, Sequence) or isinstance(a, (str, bytes))
            or not isinstance(b, Sequence) or isinstance(b, (str, bytes))):
        return None
    try:
        left = [float(item) for item in a]
        right = [float(item) for item in b]
    except (TypeError, ValueError):
        return None
    if not left or len(left) != len(right):
        return None
    if any(not math.isfinite(item) for item in left + right):
        return None
    norm_left = math.sqrt(sum(item * item for item in left))
    norm_right = math.sqrt(sum(item * item for item in right))
    if norm_left <= _EPS or norm_right <= _EPS:
        return None
    dot = sum(x * y for x, y in zip(left, right, strict=False))
    return round(max(-1.0, min(1.0, dot / (norm_left * norm_right))), 6)


def _appearance(raw: Any, index: int) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise ValueError(f"appearances[{index}] 必须是对象")
    camera_id = _text(raw.get("camera_id") or raw.get("camera"), f"appearances[{index}].camera_id")
    start = _num(raw.get("t_start"), f"appearances[{index}].t_start")
    end = _num(raw.get("t_end"), f"appearances[{index}].t_end")
    if end < start:
        start, end = end, start
    embedding = raw.get("embedding")
    if embedding is not None and (not isinstance(embedding, Sequence)
                                  or isinstance(embedding, (str, bytes))):
        raise ValueError(f"appearances[{index}].embedding 必须是数值序列或 None")
    return {
        "camera_id": camera_id,
        "track_id": str(raw.get("track_id") or raw.get("entity_id") or f"appearance_{index}"),
        "entity_id": str(raw.get("entity_id") or ""),
        "t_start": round(start, 6),
        "t_end": round(end, 6),
        "embedding": embedding,
        "evidence": [str(item) for item in (raw.get("evidence") or ()) if str(item)],
        "label_zh": str(raw.get("label_zh") or ""),
        "label_en": str(raw.get("label_en") or ""),
    }


def _offset_lookup(offsets: Any, from_camera: str, to_camera: str) -> ClockOffset:
    """查 from→to 的偏移；只登记了反向时用 `-offset`，并声明是反向推导。"""
    if offsets is None:
        return unknown_offset()
    if not isinstance(offsets, Mapping):
        raise ValueError("offsets 必须是映射（键：(from,to) / 'A->B' / 嵌套 / default）")
    for key in ((from_camera, to_camera), f"{from_camera}->{to_camera}",
                f"{from_camera}→{to_camera}"):
        if key in offsets:
            return offset_from(offsets[key])
    nested = offsets.get(from_camera)
    if isinstance(nested, Mapping) and to_camera in nested:
        return offset_from(nested[to_camera])
    for key in ((to_camera, from_camera), f"{to_camera}->{from_camera}",
                f"{to_camera}→{from_camera}"):
        if key in offsets:
            forward = offset_from(offsets[key])
            if forward.unknown:
                return forward
            return ClockOffset(
                offset_ms=round(-(forward.offset_ms or 0.0), 3),
                confidence=forward.confidence, source=forward.source,
                window_ms=forward.window_ms, unknown=False,
                basis=tuple(forward.basis) + ("reversed",),
                note_zh=f"反向推导：{to_camera}→{from_camera} 的偏移取负",
                note_en=f"derived by negation from the {to_camera}->{from_camera} offset")
    return offset_from(offsets.get("default"))


def _ref(appearance: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "camera_id": appearance["camera_id"],
        "track_id": appearance["track_id"],
        "entity_id": appearance["entity_id"],
        "t_start": appearance["t_start"],
        "t_end": appearance["t_end"],
        "evidence": list(appearance["evidence"]),
        "label_zh": appearance["label_zh"],
        "label_en": appearance["label_en"],
    }


def reid_candidates(appearances: Sequence[Mapping[str, Any]], *,
                    topology: CameraTopology | None = None, offsets: Any = None,
                    min_similarity: Any = DEFAULT_MIN_SIMILARITY,
                    top_k: Any = 5) -> dict[str, Any]:
    """外观相似 + 时空可达 → **候选**（不做身份确认）。

    输入每条 appearance：`{camera_id, track_id?, t_start, t_end, embedding?, evidence?}`。
    输出 `{available, candidate_only: True, identity_claim: False, candidates, excluded,
    skipped, ...}`；`score` 是余弦相似度、不是概率；被拓扑/通行时间排除的进 `excluded`
    并带原因，缺外观向量/维度不符的进 `skipped`（不得当成"不像"）。
    """
    floor = _num(min_similarity, "min_similarity")
    if not -1.0 <= floor <= 1.0:
        raise ValueError("min_similarity 必须在 -1–1")
    limit = int(_num(top_k, "top_k"))
    if limit < 1:
        raise ValueError("top_k 必须 ≥1")
    rows = [_appearance(raw, index) for index, raw in enumerate(appearances or ())]
    with_embedding = [row for row in rows if isinstance(row["embedding"], Sequence)]
    if len(with_embedding) < 2:
        return {
            "available": False, "method": METHOD, "candidate_only": True,
            "identity_claim": False, "count": 0, "candidates": [], "excluded": [],
            "skipped": [{"ref": _ref(row), "reason_code": "missing_embedding",
                         "reason_zh": "缺外观向量，不能算相似度",
                         "reason_en": "no appearance embedding; similarity cannot be computed"}
                        for row in rows],
            "reason_code": "no_appearance_embeddings",
            "reason_zh": ("少于 2 条带外观向量的 appearance：无法产生跨源候选；"
                          "这不等于没有关联"),
            "reason_en": ("fewer than 2 appearances with embeddings: no cross-source "
                          "candidate can be produced; that is not evidence of no link"),
        }
    candidates: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for left_index in range(len(rows)):
        for right_index in range(left_index + 1, len(rows)):
            left, right = rows[left_index], rows[right_index]
            if left["camera_id"] == right["camera_id"]:
                continue  # 跨源候选：同机位交给单路跟踪
            similarity = _cosine(left["embedding"], right["embedding"])
            if similarity is None:
                skipped.append({
                    "pair": [_ref(left), _ref(right)],
                    "reason_code": "embedding_unusable",
                    "reason_zh": "外观向量缺失/维度不符/无效：不能算相似度（不是“不像”）",
                    "reason_en": ("embedding missing/dimension mismatch/invalid: similarity "
                                  "cannot be computed (this is not 'dissimilar')"),
                })
                continue
            clock = _offset_lookup(offsets, left["camera_id"], right["camera_id"])
            forward_gap = (right["t_start"] - clock.offset_s) - left["t_end"]
            backward_gap = (left["t_start"] + clock.offset_s) - right["t_end"]
            if forward_gap >= -_EPS and forward_gap >= backward_gap:
                source, target, gap = left, right, forward_gap
            else:
                source, target, gap = right, left, backward_gap
            direction_offset = (_offset_lookup(offsets, source["camera_id"],
                                               target["camera_id"])
                                if source is right else clock)
            relation = "after" if gap > _EPS else ("touching" if abs(gap) <= _EPS else "overlap")
            reachability = None
            if topology is not None:
                reachability = topology.reachability(
                    source["camera_id"], target["camera_id"],
                    t_from_s=source["t_end"], t_to_s=target["t_start"],
                    offset=direction_offset)
                if reachability["verdict"] == "rejected":
                    excluded.append({
                        "pair": [_ref(source), _ref(target)],
                        "similarity": similarity,
                        "time_gap_s": round(gap, 6),
                        "reason_code": reachability["reason_code"],
                        "reason_zh": reachability["reason_zh"],
                        "reason_en": reachability["reason_en"],
                        "reachability": reachability,
                    })
                    continue
            if similarity < floor:
                skipped.append({
                    "pair": [_ref(source), _ref(target)], "similarity": similarity,
                    "reason_code": "below_similarity_floor",
                    "reason_zh": f"余弦 {similarity:.3f} < 门槛 {floor:.3f}：不作候选（不是“不像”）",
                    "reason_en": (f"cosine {similarity:.3f} < floor {floor:.3f}: not a "
                                  "candidate (this is not 'dissimilar')"),
                })
                continue
            gate_note_zh = "未提供相机拓扑" if reachability is None else reachability["reason_zh"]
            gate_note_en = ("no camera topology provided" if reachability is None
                            else reachability["reason_en"])
            candidates.append({
                "from": _ref(source),
                "to": _ref(target),
                "similarity": similarity,
                "score": similarity,
                "score_kind": "cosine_similarity",
                "time_gap_s": round(gap, 6),
                "temporal_relation": relation,
                "offset": direction_offset.to_dict(),
                "reachability": reachability,
                "candidate_only": True,
                "identity_claim": False,
                "requires_human_review": True,
                "evidence": list(dict.fromkeys([*source["evidence"], *target["evidence"]])),
                "reason_zh": (f"外观余弦 {similarity:.3f}；时间关系 {relation}"
                              f"（间隔 {gap:.1f}s）；时空门控：{gate_note_zh}；"
                              "仅候选，不确认身份"),
                "reason_en": (f"appearance cosine {similarity:.3f}; temporal relation {relation} "
                              f"(gap {gap:.1f}s); spatio-temporal gate: {gate_note_en}; "
                              "candidate only, identity is not confirmed"),
                "label_zh": source["label_zh"] or "跨源外观相似候选（非身份结论）",
                "label_en": source["label_en"] or "Cross-source appearance candidate (not identity)",
            })
    candidates.sort(key=lambda row: (-row["similarity"], row["time_gap_s"],
                                     row["from"]["camera_id"], row["to"]["camera_id"]))
    truncated = candidates[limit:]
    return {
        "available": True,
        "method": METHOD,
        "candidate_only": True,
        "identity_claim": False,
        "count": len(candidates),
        "candidates": candidates[:limit],
        "truncated": bool(truncated),
        "excluded": excluded,
        "skipped": skipped,
        "reason_zh": (f"给出 {len(candidates)} 条跨源外观+时空候选；"
                      "只作线索，需人工复核，不作身份确认"),
        "reason_en": (f"{len(candidates)} cross-source appearance/spatio-temporal candidate(s); "
                      "leads only, require human review, no identity confirmation"),
    }


def cross_camera_kernel_alpha(
    *,
    alignment: str,
    dt_s: float = 0.0,
    tau_s: float = 12.0,
    base_alpha: float = 0.35,
) -> float:
    """059 T027: Cross-camera spatial-temporal coupling kernel weight ``alpha_cc'``.

    When ``alignment == "unknown"``, forces ``alpha_cc_prime = 0.0`` so
    uncalibrated / un-synchronized camera clocks NEVER propagate spurious belief.
    """
    if str(alignment or "unknown").strip().lower() == "unknown":
        return 0.0
    scale = max(0.5, float(tau_s or 12.0))
    return round(float(base_alpha) * math.exp(-abs(float(dt_s)) / scale), 6)


__all__ = [
    "CameraEdge",
    "CameraTopology",
    "ClockOffset",
    "DEFAULT_MIN_SIMILARITY",
    "DEFAULT_PASS_TIME_TOLERANCE_S",
    "DEFAULT_UNKNOWN_OFFSET_WINDOW_MS",
    "METHOD",
    "OFFSET_SOURCES",
    "VERDICTS",
    "cross_camera_kernel_alpha",
    "measured_offset",
    "offset_from",
    "reid_candidates",
    "unknown_offset",
]
