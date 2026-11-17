"""`measure` 原语（033 · T035/T039 · FR-014/015/016）· 窗口测量适配层。

**唯一口径 = `signals.gap_scan.scan_gap`**（`# method-owner: gap_scan`）。

三条纪律：

1. **本模块不拥有几何**。它只做"逐帧取参 → 调 `scan_gap` → 汇总成窗口量值"。
   框间距（`gap_between_boxes` / `perception.geometry.bbox_gap`）**只作 cross_check
   参考值**出现在 `cross_check` 字段里，永远不是接触判据——仓库已经因为"两套测量各说
   各话"付出过代价（033 planning C6）。
2. **框重叠的 0 ≠ 真实接触**（FR-016）。`scan_gap` 是像素边界扫描：它只看内容边界，
   不因框重叠就返回 0；但**退化时它也返回 0**（`notes` 带 `gap_scan:*` 标记）。因此：
   - 像素扫描在有效帧上判归零 → 真实接触（若框也重叠，记 `contact_boxes_agree`；
     若框分离而像素连成一片，记 `contact_pixel_only`，以像素为准）；
   - 像素扫描退化、只有框重叠 → **无法区分**，`validity="invalid"` + 具体原因，
     绝不把框重叠说成接触。
3. **失败必须可归因**。所有可预期的输入问题（帧/框数量不符、帧不可解、metric 不归本
   口径）都返回 `validity="invalid"` + `reason_code`，不抛异常——调用方在循环里，
   一次抛错会打断整轮取证。

返回值（FR-014 要求的四件套齐全）：

```
{value, unit: "px"|"s"|"count", method: "gap_scan.v1",
 validity: "valid"|"invalid", reason, reason_code, reason_en,
 cross_check: {...}, per_frame: [...], metric, span, fps, density, ...}
```

**覆盖语义（T039）**：只有 `validity="valid"` **且** 采样密度 ≥ `MIN_MEASURE_FPS`
（2 fps，FR-102 的"已测量"门槛）才写 `measured` 分区；否则写 `failed` 并带原因。
`coverage_partition()` / `coverage_delta()` 就是这条规则的唯一实现。
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from ...signals import gap_scan as gap_scan_mod

#: # method-owner: gap_scan —— 窗口适配层，几何口径归 `signals/gap_scan.py`。
METHOD_OWNER = gap_scan_mod.METHOD_OWNER
METHOD = gap_scan_mod.METHOD

#: FR-102：低于这个密度只能算"抽样"，不得写 `measured`。
MIN_MEASURE_FPS = 2.0

#: `coverage_partition` 的"未提供密度"哨兵：与"密度未知（None）"区分开。
_FPS_UNSET: Any = object()

#: metric → 返回单位（契约只允许 px / s / count）。
METRIC_UNITS: dict[str, str] = {
    "gap": "px",
    "contact": "s",
    "dwell": "s",
    "count": "count",
}

#: 本适配层能给出的量值。speed/area_ratio 需要标定或掩码，不归 gap_scan 口径，
#: 明确拒绝（`metric_not_owned`），不编数字。
SUPPORTED_METRICS = frozenset({"gap", "contact", "dwell", "count"})

_REASONS: dict[str, tuple[str, str]] = {
    "gap_valid": (
        "像素边界扫描在 {k} 个有效帧上取得最小间隙 {v:.1f}px",
        "pixel boundary scan measured a minimum gap of {v:.1f}px over {k} valid frames",
    ),
    "gap_zero_boxes_agree": (
        "像素扫描与框几何都判归零：两目标内容在扫描带上连成一片，且框也重叠——"
        "按真实接触记；这仍不是碰撞结论",
        "pixel scan and box geometry both read zero: the two targets' content is "
        "contiguous across the scan band and the boxes overlap (real contact, still "
        "not a collision conclusion)",
    ),
    "gap_zero_pixel_only": (
        "框虽分离，但像素边界已连成一片：以像素扫描为准记 0（框是模型粗框）",
        "boxes are separated but the pixel boundary is continuous: the pixel scan "
        "wins and reports 0 (boxes are coarse model output)",
    ),
    "contact_valid": (
        "窗口内接触 {v:.2f}s（{n} 个采样帧归零；按采样间隔计，是持续时长的下界）",
        "contact for {v:.2f}s in the window ({n} zero-gap samples; a lower bound given "
        "the sampling interval)",
    ),
    "contact_none": (
        "{k} 个有效帧全部有间隙：窗口内未出现接触",
        "all {k} valid frames show a positive gap: no contact in the window",
    ),
    "count_valid": (
        "窗口内接触段数 {v}（是接触次数，不是目标计数）",
        "number of contact episodes in the window: {v} (contact episodes, not target count)",
    ),
    "metric_not_owned": (
        "metric={m} 不归 gap_scan 口径（需要标定/掩码/检测器），本工具不伪造该量",
        "metric={m} is not owned by gap_scan (it needs calibration/masks/a detector); "
        "this tool does not fabricate it",
    ),
    "no_frames": (
        "没有可测量的帧（调用方未提供解码后的帧序列）",
        "no measurable frames (the caller supplied no decoded frame sequence)",
    ),
    "frame_count_mismatch": (
        "帧数 {n} 与两条框序列 {a}/{b} 不一致：无法逐帧配对",
        "frame count {n} does not match the two box sequences {a}/{b}: cannot pair frames",
    ),
    "invalid_boxes": (
        "框格式非法（需要 (x,y,w,h) 且宽高为正）：{detail}",
        "invalid box format (expected (x,y,w,h) with positive w/h): {detail}",
    ),
    "no_target_boxes": (
        "窗口内没有可用的目标框（两个目标都未被检出）：无测量，不代表没有接触",
        "no usable target boxes in the window (neither target was detected): no "
        "measurement, which does not mean there was no contact",
    ),
    "gap_scan_degenerate": (
        "gap_scan 在全部 {n} 帧退化（{codes}）：返回的 0 是「没看清」而不是「贴合」",
        "gap_scan was degenerate on all {n} frames ({codes}): the returned 0 means "
        "'could not see', not 'in contact'",
    ),
    "box_overlap_unverified": (
        "框已重叠且像素扫描退化，无法区分「框重叠导致的 0」与真实接触（FR-016）",
        "boxes overlap and the pixel scan is degenerate: cannot distinguish a "
        "box-overlap zero from real contact (FR-016)",
    ),
    "scan_error": (
        "gap_scan 调用失败（{detail}）：本帧无测量，不是 0 间隙",
        "gap_scan failed ({detail}): no measurement for this frame, not a zero gap",
    ),
    "no_timebase": (
        "contact/dwell 需要时间基准（fps 或 timestamps），本次没有",
        "contact/dwell needs a timebase (fps or timestamps) and none was given",
    ),
    "contact_duration_single_frame": (
        "接触只落在单个采样帧上：持续时长不可测（接触发生本身见 contact_frames）",
        "contact appears on a single sampled frame only: the duration is not "
        "measurable (see contact_frames for the occurrence itself)",
    ),
    "degraded_frames_incomplete": (
        "{m} 帧退化未计入：接触时长/段数只是下界，不能据此断言窗口内无接触",
        "{m} degraded frames were not counted: contact duration/episodes are only a "
        "lower bound and cannot support a 'no contact' claim for the window",
    ),
    "missing_frames_incomplete": (
        "{m} 帧没有可用目标框：无法断言窗口内无接触（没框 ≠ 没接触）",
        "{m} frames had no usable target boxes: a 'no contact' claim for the window "
        "is not supported (no box is not no contact)",
    ),
    "partial_frames": (
        "这一段没有取得有效测量值（目标框缺失或像素扫描退化）",
        "no valid measurement for this part (target box missing or pixel scan degenerate)",
    ),
}


def _reason(code: str, **kwargs: Any) -> tuple[str, str, str]:
    """返回 (code, zh, en)。模板缺参时退化为 code 原文，不抛异常。"""
    zh_tpl, en_tpl = _REASONS.get(code, ("", ""))
    try:
        return code, zh_tpl.format(**kwargs), en_tpl.format(**kwargs)
    except (KeyError, IndexError, ValueError):
        return code, f"{code}: {zh_tpl}", f"{code}: {en_tpl}"


def _span_dict(span: Any) -> dict[str, float] | None:
    if span is None:
        return None
    try:
        if isinstance(span, Mapping):
            t0 = float(span.get("t_start", span.get("t0", 0.0)) or 0.0)
            t1 = float(span.get("t_end", span.get("t1", 0.0)) or 0.0)
        else:
            t0, t1 = float(span[0]), float(span[1])
    except (TypeError, ValueError, IndexError, KeyError):
        return None
    if t1 < t0:
        t0, t1 = t1, t0
    return {"t_start": round(t0, 6), "t_end": round(t1, 6)}


def _box(value: Any) -> tuple[float, float, float, float] | None:
    """规范成 (x,y,w,h)；缺失/非法返回 None（该帧记 missing，不参与测量）。"""
    if value is None:
        return None
    try:
        x, y, w, h = (float(v) for v in value)
    except (TypeError, ValueError):
        return None
    if w <= 0 or h <= 0:
        return None
    return (x, y, w, h)


def _resolve_frames(frames: Any) -> list[Any]:
    """支持帧序列或惰性取帧函数（解码成本高，调用方可延后到真正需要时）。"""
    data = frames() if callable(frames) else frames
    try:
        return list(data or [])
    except TypeError:
        return []


def _frame_times(
    n: int,
    *,
    span: Mapping[str, float] | None,
    fps: float | None,
    timestamps: Sequence[float] | None,
) -> list[float | None]:
    if timestamps is not None:
        times = [round(float(t), 6) for t in list(timestamps)[:n]]
        return times + [None] * (n - len(times))
    if fps is not None and float(fps) > 0:
        t0 = float((span or {}).get("t_start") or 0.0)
        step = 1.0 / float(fps)
        return [round(t0 + i * step, 6) for i in range(n)]
    return [None] * n


def _density_fps(times: list[float | None], fps: float | None) -> float | None:
    if fps is not None and float(fps) > 0:
        return round(float(fps), 6)
    known = [float(t) for t in times if t is not None]
    if len(known) < 2:
        return None
    deltas = sorted(b - a for a, b in zip(known, known[1:], strict=False) if b > a)
    if not deltas:
        return None
    return round(1.0 / deltas[len(deltas) // 2], 6)


def _geometry_bbox_gap(box_a, box_b) -> float | None:
    """`perception.geometry.bbox_gap` 的参考值（cross_check 专用，不是主子）。"""
    try:
        from ...perception.geometry import bbox_gap

        return float(bbox_gap(box_a, box_b))
    except Exception:  # noqa: BLE001 - 参考值拿不到就置 None，不影响主子
        return None


def measure_window(
    frames: Any,
    *,
    boxes_a: Sequence[Any],
    boxes_b: Sequence[Any],
    span: Mapping[str, float] | Sequence[float] | None = None,
    metric: str = "gap",
    axis: str = "x",
    polarity: str = "dark",
    fps: float | None = None,
    timestamps: Sequence[float] | None = None,
    entities: Sequence[str] = (),
    cross_check: bool = True,
) -> dict[str, Any]:
    """在一个窗口内测量两个目标之间的量值（口径：`gap_scan.v1`）。

    Args:
        frames: 帧序列 `(H,W)` / `(H,W,3)`，或返回该序列的零参函数。
        boxes_a / boxes_b: 逐帧框 `(x,y,w,h)`；`None` 表示该帧该目标未检出。
        span: 窗口 `{t_start,t_end}`（或 `(t0,t1)`），用于时间轴与覆盖声明。
        metric: `gap`(px) / `contact`(s) / `dwell`(s) / `count`(接触段数)。
        axis / polarity: 透传 `scan_gap`（左右分开用 x，上下分开用 y）。
        fps / timestamps: 时间基准；contact/dwell 必需，gap 只用于密度声明。
        entities: 参与测量的实体标识（只做留痕，不参与计算）。
        cross_check: 是否额外取 `perception.geometry.bbox_gap` 的第二份参考值
            （框间距本身总要算：FR-016 的判据依赖它；参考值只进 `cross_check`）。

    Returns:
        见模块文档。任何可预期问题都返回 `validity="invalid"`，不抛异常。
    """
    span_d = _span_dict(span)
    unit = METRIC_UNITS.get(str(metric), "px")
    out: dict[str, Any] = {
        "value": None,
        "unit": unit,
        "method": METHOD,
        "method_owner": METHOD_OWNER,
        "validity": "invalid",
        "reason": "",
        "reason_en": "",
        "reason_code": "",
        "metric": str(metric),
        "span": span_d,
        "fps": None,
        "density": {"frames": 0, "span_s": 0.0, "fps": None},
        "frames": 0,
        "measured_frames": 0,
        "degraded_frames": 0,
        "missing_frames": 0,
        "contact_frames": 0,
        "zero_kind": None,
        "partial": False,
        "entities": [str(e) for e in entities],
        "cross_check": {},
        "per_frame": [],
        "limitations": [
            "像素间隙是二维框/内容边界读数，不是米制距离；无标定时不得换算成米",
            "两轨迹落在同一物体上时像素也会判归零（身份不可分），需由 track 的"
            "身份连续性另行排除",
        ],
    }

    def _invalid(code: str, **kwargs: Any) -> dict[str, Any]:
        _, zh, en = _reason(code, **kwargs)
        out["validity"] = "invalid"
        out["reason_code"], out["reason"], out["reason_en"] = code, zh, en
        return out

    if str(metric) not in SUPPORTED_METRICS:
        return _invalid("metric_not_owned", m=str(metric))

    frame_list = _resolve_frames(frames)
    n = len(frame_list)
    out["frames"] = n
    if n == 0:
        return _invalid("no_frames")

    list_a, list_b = list(boxes_a or []), list(boxes_b or [])
    if len(list_a) != n or len(list_b) != n:
        return _invalid("frame_count_mismatch", n=n, a=len(list_a), b=len(list_b))

    times = _frame_times(n, span=span_d, fps=fps, timestamps=timestamps)
    density_fps = _density_fps(times, fps)
    out["fps"] = density_fps
    out["density"] = {
        "frames": n,
        "span_s": (
            round(float(span_d["t_end"]) - float(span_d["t_start"]), 6) if span_d else 0.0
        ),
        "fps": density_fps,
    }

    per_frame: list[dict[str, Any]] = []
    for i in range(n):
        item: dict[str, Any] = {
            "frame_index": i,
            "t": times[i],
            "status": "missing",
            "gap_px": None,
            "degraded": False,
            "notes": [],
            "box_gap_px": None,
            "geometry_box_gap_px": None,
        }
        box_a, box_b = _box(list_a[i]), _box(list_b[i])
        if box_a is None or box_b is None:
            item["notes"] = ["no_target_box"]
            per_frame.append(item)
            continue
        # 框间距**总要**算：FR-016 的"框重叠 0 vs 真实接触"判据依赖它。
        # `cross_check` 只控制是否再取 `perception.geometry` 的第二份参考值。
        try:
            item["box_gap_px"] = round(
                float(gap_scan_mod.gap_between_boxes(box_a, box_b)), 6)
        except (TypeError, ValueError):
            item["box_gap_px"] = None
        if cross_check:
            geo = _geometry_bbox_gap(box_a, box_b)
            if geo is not None:
                item["geometry_box_gap_px"] = round(geo, 6)

        frame = frame_list[i]
        if frame is None:
            item["notes"] = ["frame_unavailable"]
            per_frame.append(item)
            continue

        frame_notes: list[str] = []
        try:
            gap_px = gap_scan_mod.scan_gap(
                frame, box_a, box_b, axis=axis, polarity=polarity, notes=frame_notes)
        except Exception as exc:  # noqa: BLE001 - 单帧失败只影响该帧，不打断窗口
            code, zh, en = _reason("scan_error", detail=f"{type(exc).__name__}: {exc}")
            frame_notes = [f"{code}: {zh} / {en}"]
            item.update({
                "status": "degraded", "degraded": True,
                "notes": frame_notes, "gap_px": None,
            })
            per_frame.append(item)
            continue

        notes = [str(m) for m in frame_notes]
        if notes:
            item.update({
                "status": "degraded",
                "degraded": True,
                "notes": notes,
                "gap_px": None,
            })
        else:
            item.update({
                "status": "measured",
                "gap_px": round(float(gap_px), 6),
                "notes": [],
            })
        per_frame.append(item)

    out["per_frame"] = per_frame
    measured = [p for p in per_frame if p["status"] == "measured"]
    degraded = [p for p in per_frame if p["status"] == "degraded"]
    missing = [p for p in per_frame if p["status"] == "missing"]
    out["measured_frames"] = len(measured)
    out["degraded_frames"] = len(degraded)
    out["missing_frames"] = len(missing)

    # -- 框间距参考值（cross_check：只参考，不参与判据） ---------------------
    box_pairs = [p["box_gap_px"] for p in per_frame if p["box_gap_px"] is not None]
    geo_pairs = [
        p["geometry_box_gap_px"] for p in per_frame
        if p["geometry_box_gap_px"] is not None
    ]
    out["cross_check"] = {
        "role": "cross_check",
        "owner": METHOD_OWNER,
        "method": "bbox_gap",
        "per_frame_px": box_pairs,
        "min_px": round(min(box_pairs), 6) if box_pairs else None,
        "geometry_min_px": round(min(geo_pairs), 6) if geo_pairs else None,
        "agrees_on_zero": None,
        "delta_px": None,
        "note_zh": "框间距只作参考：框是模型粗框，判「归零」以像素扫描为准",
        "note_en": "box gap is a reference only: it uses coarse model boxes, and "
                   "the pixel scan owns the zero verdict",
    }

    if not measured:
        codes = sorted({note for p in degraded for note in p["notes"]})
        if degraded and any(
            p["box_gap_px"] == 0.0 for p in degraded if p["box_gap_px"] is not None
        ):
            return _invalid("box_overlap_unverified")
        if degraded:
            return _invalid(
                "gap_scan_degenerate",
                n=len(degraded),
                codes=", ".join(codes)[:200],
            )
        return _invalid("no_target_boxes")

    # -- 全窗口通用的归零类型（FR-016：框重叠 0 vs 真实接触） ----------------
    zero_frames = [p for p in measured if (p["gap_px"] or 0.0) == 0.0]
    out["contact_frames"] = len(zero_frames)
    if zero_frames:
        out["zero_kind"] = (
            "contact_boxes_agree"
            if any(p["box_gap_px"] == 0.0 for p in zero_frames)
            else "contact_pixel_only"
        )
    elif box_pairs and min(box_pairs) == 0.0:
        # 框重叠但像素在**每一个**有效帧上都看到间隙：记录冲突，以像素为准。
        out["zero_kind"] = None

    out["cross_check"]["agrees_on_zero"] = (
        (out["contact_frames"] > 0) == (min(box_pairs) == 0.0)
        if box_pairs else None
    )

    if metric == "gap":
        values = [float(p["gap_px"] or 0.0) for p in measured]
        value = min(values)
        out["value"] = round(value, 6)
        out["partial"] = bool(degraded or missing)
        if value > 0:
            if box_pairs:
                # 框重叠但像素仍分离时 delta 为正：像素判据推翻了框判据（框是粗框）。
                out["cross_check"]["delta_px"] = round(value - min(box_pairs), 6)
            code, zh, en = _reason("gap_valid", k=len(measured), v=value)
            out["validity"], out["reason_code"] = "valid", code
            out["reason"], out["reason_en"] = zh, en
            if box_pairs and min(box_pairs) == 0.0:
                # 框重叠但像素在有效帧上仍看到间隙：以像素为准（框是粗框）。
                out["reason"] += "；框重叠但像素边界仍分离，以像素扫描为准"
                out["reason_en"] += (
                    "; boxes overlap but the pixel boundary is still separated, so the "
                    "pixel scan wins")
            if degraded:
                out["reason"] += (
                    f"；另有 {len(degraded)} 帧退化未计入（不是全窗口下界）")
                out["reason_en"] += (
                    f"; {len(degraded)} degraded frames are excluded (not a whole-window bound)")
            return out
        code = (
            "gap_zero_boxes_agree"
            if out["zero_kind"] == "contact_boxes_agree"
            else "gap_zero_pixel_only"
        )
        _, zh, en = _reason(code)
        out["validity"], out["reason_code"] = "valid", code
        out["reason"], out["reason_en"] = zh, en
        out["cross_check"]["delta_px"] = (
            None if not box_pairs else round(min(box_pairs) - 0.0, 6))
        return out

    # contact / dwell / count：整窗口聚合量，退化帧会让结论变成下界。
    if all(t is None for t in times):
        return _invalid("no_timebase")

    if degraded:
        return _invalid("degraded_frames_incomplete", m=len(degraded))

    runs: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    for pf in per_frame:
        if pf["status"] != "measured":
            if current:
                runs.append(current)
                current = []
            continue
        if (pf["gap_px"] or 0.0) == 0.0:
            current.append(pf)
        elif current:
            runs.append(current)
            current = []
    if current:
        runs.append(current)

    if metric == "count":
        if not runs and missing:
            return _invalid("missing_frames_incomplete", m=len(missing))
        out["value"] = len(runs)
        out["partial"] = bool(missing)
        code, zh, en = _reason("count_valid", v=len(runs))
        out["validity"], out["reason_code"] = "valid", code
        out["reason"], out["reason_en"] = zh, en
        return out

    if not runs:
        if missing:
            return _invalid("missing_frames_incomplete", m=len(missing))
        out["value"] = 0.0
        code, zh, en = _reason("contact_none", k=len(measured))
        out["validity"], out["reason_code"] = "valid", code
        out["reason"], out["reason_en"] = zh, en
        return out

    out["partial"] = bool(missing)

    durations: list[float] = []
    for run in runs:
        t0, t1 = run[0]["t"], run[-1]["t"]
        if t0 is None or t1 is None:
            return _invalid("no_timebase")
        durations.append(max(0.0, float(t1) - float(t0)))
    total = round(sum(durations), 6)
    if all(len(run) < 2 for run in runs):
        return _invalid("contact_duration_single_frame")
    out["value"] = total
    code, zh, en = _reason("contact_valid", v=total, n=len(zero_frames))
    out["validity"], out["reason_code"] = "valid", code
    out["reason"], out["reason_en"] = zh, en
    return out


# ---------------------------------------------------------------------------
# T039：覆盖语义（valid + 密度 ≥2fps 才写 measured，否则 failed 带原因）
# ---------------------------------------------------------------------------
def coverage_partition(
    validity: str,
    *,
    fps: Any = _FPS_UNSET,
    min_fps: float = MIN_MEASURE_FPS,
) -> str:
    """`validity` → `"measured"` / `"failed"`（tasks.md T039 / FR-102）。

    - `coverage_partition("valid")` → `"measured"`，`coverage_partition("invalid")`
      → `"failed"`：纯语义映射（调用方自己负责密度）；
    - 传了 `fps` 就再加上密度门槛：只有 `valid` **且** `fps >= min_fps`（默认 2fps）
      才写 `measured`；`fps=None`（密度未知）也不能写 `measured`，因为无从证明达到门槛。
    """
    if str(validity) != "valid":
        return "failed"
    if fps is _FPS_UNSET:
        return "measured"
    try:
        value = float(fps) if fps is not None else 0.0
    except (TypeError, ValueError):
        return "failed"
    return "measured" if value >= float(min_fps) else "failed"


def coverage_failure_reason(result: Mapping[str, Any]) -> str:
    """`coverage_partition` 判 failed 时的 reason_code（供 failed 分区落账）。"""
    validity = str(result.get("validity") or "invalid")
    if validity != "valid":
        return str(result.get("reason_code") or "invalid")
    return "low_density"


def _segments_by_sample(
    result: Mapping[str, Any],
    span_d: Mapping[str, float],
) -> list[tuple[float, float, str]]:
    """按采样时刻把窗口切成 `(t0, t1, lane)` 段（相邻同档合并）。

    一个采样点的覆盖区间取两侧中点（首末点贴窗口边界）；`measured` 的帧进
    `measured`，其余（框缺失/扫描退化）进 `failed`。这样 `partial` 窗口不会被
    整段升级成"已测量"（FR-102/104 + T039）。
    """
    samples = [
        (float(p["t"]), str(p.get("status") or ""))
        for p in (result.get("per_frame") or [])
        if p.get("t") is not None
    ]
    if len(samples) < 2:
        return [(span_d["t_start"], span_d["t_end"],
                 "measured" if result.get("validity") == "valid" else "failed")]
    samples.sort(key=lambda item: item[0])
    times = [t for t, _ in samples]
    segments: list[tuple[float, float, str]] = []
    for i, (t, status) in enumerate(samples):
        lo = span_d["t_start"] if i == 0 else (times[i - 1] + t) / 2.0
        hi = span_d["t_end"] if i == len(samples) - 1 else (t + times[i + 1]) / 2.0
        lo = max(float(span_d["t_start"]), lo)
        hi = min(float(span_d["t_end"]), hi)
        if hi - lo <= 0:
            continue
        lane = "measured" if status == "measured" else "failed"
        if segments and segments[-1][2] == lane:
            segments[-1] = (segments[-1][0], hi, lane)
        else:
            segments.append((lo, hi, lane))
    return segments


def coverage_delta(
    result: Mapping[str, Any],
    *,
    span: Mapping[str, float] | None = None,
    metric: str | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """把一次测量翻成循环的 `coverage_delta`（T039 的唯一实现）。

    - `validity != "valid"` 或密度 < 2fps → 整段 `failed`，带 `reason_code`；
    - 有效且密度达标 → 按采样点切段：测到的段进 `measured`（带
      `metric/method/validity`，`loop/coverage` 的必填字段），没测到的段进
      `failed`，避免把半覆盖窗口整段升级成"已测量"。
    """
    span_d = _span_dict(span if span is not None else result.get("span"))
    if span_d is None:
        return {}
    metric_name = str(metric or result.get("metric") or "gap")
    lane = coverage_partition(result.get("validity"), fps=result.get("fps"))
    if lane != "measured":
        return {
            "failed": [{
                "t_start": span_d["t_start"],
                "t_end": span_d["t_end"],
                "reason_code": coverage_failure_reason(result),
            }]
        }
    out: dict[str, list[dict[str, Any]]] = {"measured": [], "failed": []}
    for t0, t1, seg_lane in _segments_by_sample(result, span_d):
        if seg_lane == "measured":
            out["measured"].append({
                "t_start": round(t0, 6),
                "t_end": round(t1, 6),
                "metric": metric_name,
                "method": str(result.get("method") or METHOD),
                "validity": "valid",
            })
        else:
            out["failed"].append({
                "t_start": round(t0, 6),
                "t_end": round(t1, 6),
                "reason_code": "partial_frames",
            })
    return {key: items for key, items in out.items() if items}


__all__ = [
    "METHOD",
    "METHOD_OWNER",
    "MIN_MEASURE_FPS",
    "METRIC_UNITS",
    "SUPPORTED_METRICS",
    "coverage_delta",
    "coverage_failure_reason",
    "coverage_partition",
    "measure_window",
]
