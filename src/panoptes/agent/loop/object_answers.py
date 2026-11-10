"""对象 → 答案的四个只读映射（033 · T047/T048/T049/T050 · FR-032..048）。

四个函数把"已有对象"变成"可进回答的结构"，**不产生观测、不调用模型、不碰视频**：

| 函数 | 输入 | 输出 | 诚实边界 |
|---|---|---|---|
| `object_state_transitions(tracks)` | 轨道帧序列（检测/轨迹） | 六态迁移扁平列表 | 遮挡/离画/重出现一律 `inferred` 并降置信；没有片尾时间不推断 `lost` |
| `transfer_events(holdings)` | 持有关系区间 | 交接事件列表 | 只看持有者变化；看不清（重叠/低置信/证据不足）→ `unknown_holder` + 候选，不硬断身份 |
| `count_answer(ledger, kind, lang)` | 实例台账 | 计数 + 候选 + 序号 + 双语措辞 | 只要有一个实例没有 valid measurement，就 **count=None**（I10） |
| `duration_answer(ledger, kind, instance_id, lang)` | 实例台账 | 至少/最多 ±3s + 分段 | 多段必须 `contiguous=False` 并声明"不连续"（FR-048） |

三条纪律：

1. **空输出不是否定结论**：`object_state_transitions([])` / `transfer_events([])` 返回 `[]`，
   只表示"没有输入"，**不等于"没有发生"**——覆盖范围由上层回答声明（FR-031/I6）。
2. **推断必须显式**：本模块派生出来的遮挡/离画/重出现都走 `EntityTimeline` 的 inferred 通道，
   用同一套固定系数降置信；不会把"没检测到"写成"不在场"。
3. **不确定就写看不清**：交接在持有区间时间重叠、置信低于门槛、或转移前后证据不足 2 帧时，
   一律 `unknown_holder=True` + 候选；不拿"看起来像某人"当身份。

**边界**：本模块不检测/不跟踪/不做 re-ID。`tracks` 必须是调用方已经建好的轨迹帧，
`holdings` 必须来自 `HoldingLedger`（或同形映射）。没有输入对象时给空列表而不是编造事件。
"""

from __future__ import annotations

import math
from typing import Any, Mapping, Sequence

from .ledger import Holding, Handover, InstanceLedger, handover_confidence
from .timeline import EntityTimeline

#: 两次检测之间超过这个秒数 → 推断"遮挡"（而不是当成连续可见）。
OCCLUDED_GAP_S = 2.0
#: 片尾距最后可见超过这个秒数 → 推断"丢失"（仅当调用方给了 `end_s`）。
LOST_GAP_S = 30.0
#: 交接置信低于这个门槛 → 不硬断，只给候选。
MIN_HANDOVER_CONFIDENCE = 0.5
#: 交接事件至少需要转移前后的证据帧数（设计 §6.5）。
MIN_HANDOVER_EVIDENCE = 2
#: 允许的输出语言。
LANGS: tuple[str, ...] = ("zh", "en")

_EPS = 1e-9


# -- 通用校验 ----------------------------------------------------------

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


def _lang(value: Any) -> str:
    lang = str(value or "zh").strip().lower()
    if lang not in LANGS:
        raise ValueError(f"lang 必须是 {'/'.join(LANGS)}，收到 {value!r}")
    return lang


def _frame(raw: Any, index: int) -> dict[str, Any]:
    """一帧轨道输入。可见帧必须有置信与证据；不可见帧必须说明 occluded/offscreen。"""
    if not isinstance(raw, Mapping):
        raise ValueError(f"frames[{index}] 必须是对象，收到 {type(raw).__name__}")
    t = _num(raw.get("t"), f"frames[{index}].t")
    if t < 0:
        raise ValueError(f"frames[{index}].t 不能为负")
    visible = bool(raw.get("visible", True))
    occluded = bool(raw.get("occluded", False))
    offscreen = bool(raw.get("offscreen", False))
    if occluded and offscreen:
        raise ValueError(f"frames[{index}] 不能同时标 occluded 与 offscreen（说不清就分开两次）")
    confidence_raw = raw.get("confidence")
    confidence = None if confidence_raw is None else _num(
        confidence_raw, f"frames[{index}].confidence")
    evidence = str(raw.get("evidence") or "").strip()
    shot_id = str(raw.get("shot_id") or "").strip()
    if visible:
        if occluded or offscreen:
            raise ValueError(f"frames[{index}] 可见却标了 occluded/offscreen（自相矛盾）")
        if confidence is None:
            raise ValueError(f"frames[{index}] 可见帧必须给 confidence")
        if not evidence:
            raise ValueError(f"frames[{index}] 可见帧必须给 evidence（证据帧）")
        if confidence < 0 or confidence > 1:
            raise ValueError(f"frames[{index}].confidence 必须在 0–1")
    else:
        if not occluded and not offscreen:
            raise ValueError(
                f"frames[{index}] 不可见但没说 occluded/offscreen：本函数不猜遮挡还是离画")
        if confidence is not None and not 0 <= confidence <= 1:
            raise ValueError(f"frames[{index}].confidence 必须在 0–1")
    return {"t": round(t, 6), "visible": visible, "occluded": occluded,
            "offscreen": offscreen, "confidence": confidence,
            "evidence": evidence, "shot_id": shot_id}


def _boxes_to_frames(boxes: Any, index: int) -> list[dict[str, Any]]:
    """兼容 `track` 原语的 `tracks[*].boxes` 形态（t/score/frame_index）。"""
    if not isinstance(boxes, Sequence) or isinstance(boxes, (str, bytes)):
        raise ValueError(f"tracks[{index}].boxes 必须是序列")
    frames: list[dict[str, Any]] = []
    for position, box in enumerate(boxes):
        if not isinstance(box, Mapping):
            raise ValueError(f"tracks[{index}].boxes[{position}] 必须是对象")
        t = _num(box.get("t"), f"tracks[{index}].boxes[{position}].t")
        score = box.get("confidence", box.get("score"))
        if score is None:
            raise ValueError(f"tracks[{index}].boxes[{position}] 需要 score/confidence")
        evidence = str(box.get("evidence") or "").strip()
        if not evidence:
            frame_index = box.get("frame_index")
            evidence = (f"frame:{int(frame_index)}" if frame_index is not None
                        else f"t:{round(t, 3)}")
        frames.append({"t": t, "visible": True, "occluded": False, "offscreen": False,
                       "confidence": _num(score, f"tracks[{index}].boxes[{position}].score"),
                       "evidence": evidence,
                       "shot_id": str(box.get("shot_id") or "").strip()})
    return frames


def _track(raw: Any, index: int) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise ValueError(f"tracks[{index}] 必须是对象，收到 {type(raw).__name__}")
    track_id = str(raw.get("track_id") or "").strip()
    if not track_id:
        raise ValueError(f"tracks[{index}] 需要 track_id")
    entity_id = str(raw.get("entity_id") or "").strip() or track_id
    frames_raw = raw.get("frames")
    if frames_raw is None and raw.get("boxes") is not None:
        frames = _boxes_to_frames(raw.get("boxes"), index)
    else:
        if not isinstance(frames_raw, Sequence) or isinstance(frames_raw, (str, bytes)):
            raise ValueError(f"tracks[{index}].frames 必须是序列")
        frames = [_frame(item, position) for position, item in enumerate(frames_raw)]
    breaks: list[dict[str, Any]] = []
    for position, brk in enumerate(raw.get("breaks") or ()):
        if not isinstance(brk, Mapping):
            raise ValueError(f"tracks[{index}].breaks[{position}] 必须是对象")
        breaks.append({
            "at_s": _num(brk.get("at_s"), f"tracks[{index}].breaks[{position}].at_s"),
            "reason": str(brk.get("reason") or "break"),
            "reason_zh": str(brk.get("reason_zh") or ""),
            "reason_en": str(brk.get("reason_en") or ""),
        })
    if not frames:
        raise ValueError(f"轨道 {track_id} 没有帧：不能派生态迁移")
    frames.sort(key=lambda item: item["t"])
    for before, after in zip(frames, frames[1:], strict=False):
        if after["t"] - before["t"] <= _EPS:
            raise ValueError(f"轨道 {track_id} 的帧时间必须严格递增（{before['t']} → {after['t']}）")
    if not frames[0]["visible"]:
        raise ValueError(f"轨道 {track_id} 的首帧必须可见（出现时刻未知就不假装知道）")
    return {"track_id": track_id, "entity_id": entity_id, "frames": frames,
            "breaks": breaks}


def _break_between(breaks: Sequence[Mapping[str, Any]], start: float,
                   end: float) -> Mapping[str, Any] | None:
    """两帧之间是否有 track 原语登记的断档（breaks.at_s 落在开区间内）。"""
    for brk in breaks:
        at = float(brk["at_s"])
        if start < at < end:
            return brk
    return None


# -- T047：对象可见性六态迁移 ------------------------------------------

def object_state_transitions(tracks: Sequence[Mapping[str, Any]], *,
                             end_s: Any = None,
                             occluded_gap_s: Any = OCCLUDED_GAP_S,
                             lost_gap_s: Any = LOST_GAP_S) -> list[dict[str, Any]]:
    """从轨道帧序列派生可见性六态迁移：`[{entity_id, track_id, state, t, evidence, source, ...}]`。

    输入（每轨）：

    ```python
    {"track_id": "trk_1", "entity_id": "ent_A", "frames": [
        {"t": 0.0, "confidence": 0.9, "evidence": "frame:0", "shot_id": "s1"},
        {"t": 2.0, "visible": False, "occluded": True},          # 显式不可见帧
        {"t": 6.0, "confidence": 0.8, "evidence": "frame:60", "shot_id": "s2"},
    ]}
    ```

    规则（固定、可审）：

    - 首帧可见 → `appearing(observed)`；第二次可见 → `visible(observed)`（确认可见）；
    - 显式不可见帧 → `occluded` / `offscreen(inferred)`；
    - 两次可见之间断档 > `occluded_gap_s` → `occluded(inferred)` + `reappeared(inferred)`；
    - 可见帧换了 `shot_id` → `offscreen(inferred)` + `reappeared(inferred, cross_shot=True)`；
    - 给了 `end_s` 且最后可见距今 > `lost_gap_s` → `lost(inferred)`；**不给就不推断 lost**。

    置信按 `timeline` 的同一套固定系数衰减（遮挡/离画 ×0.9、恢复 ×0.6、跨镜 ×0.5、lost ×0.8）。
    空 `tracks` 返回 `[]`——只说明没有输入，**不是"没有发生"**。
    """
    gap_limit = _num(occluded_gap_s, "occluded_gap_s")
    lost_limit = _num(lost_gap_s, "lost_gap_s")
    if gap_limit < 0 or lost_limit <= 0:
        raise ValueError("occluded_gap_s 必须 ≥0，lost_gap_s 必须 >0")
    if not tracks:
        return []
    end_value = None if end_s is None else _num(end_s, "end_s")

    rows: list[dict[str, Any]] = []
    for index, raw_track in enumerate(tracks):
        track = _track(raw_track, index)
        timeline = EntityTimeline(track["entity_id"])
        last_visible_t: float | None = None
        last_visible_shot = ""
        last_evidence = ""
        last_confidence = 0.0
        needs_visible = False

        for frame in track["frames"]:
            t = frame["t"]
            evidence = frame["evidence"]
            confidence = frame["confidence"]
            shot_id = frame["shot_id"]
            state = timeline.current_state
            if frame["visible"]:
                if confidence is None:  # _frame 已校验；这里防 -O 下断言被剥掉
                    raise ValueError(f"轨道 {track['track_id']} 的可见帧缺 confidence")
                if last_visible_t is None:
                    timeline.add("appearing", t=t, confidence=confidence,
                                 evidence=[evidence])
                    needs_visible = True
                else:
                    gap = round(t - last_visible_t, 3)
                    cross_shot = bool(shot_id and last_visible_shot
                                      and shot_id != last_visible_shot)
                    if cross_shot and state in ("appearing", "visible", "reappeared"):
                        midpoint = round((last_visible_t + t) / 2.0, 6)
                        timeline.add(
                            "offscreen", t=midpoint, confidence=confidence,
                            evidence=[last_evidence or evidence], source="inferred",
                            note_zh="镜头切换（跨镜推断）",
                            note_en="shot change (cross-shot inference)")
                        timeline.add(
                            "reappeared", t=t, confidence=confidence, evidence=[evidence],
                            source="inferred", cross_shot=True,
                            note_zh="跨镜头重新出现（推断，不是连续可见）",
                            note_en="cross-shot re-appearance (inferred, not continuous visibility)")
                        needs_visible = True
                    elif state in ("occluded", "offscreen"):
                        if cross_shot:
                            note_zh = "跨镜头重新出现（推断，不是连续可见）"
                            note_en = ("cross-shot re-appearance (inferred, "
                                       "not continuous visibility)")
                        else:
                            note_zh = "遮挡/离画后重新出现（推断）"
                            note_en = "re-appearance after occlusion/offscreen (inferred)"
                        timeline.add(
                            "reappeared", t=t, confidence=confidence, evidence=[evidence],
                            source="inferred", cross_shot=cross_shot,
                            note_zh=note_zh, note_en=note_en)
                        needs_visible = True
                    elif gap > gap_limit or _break_between(track["breaks"],
                                                           last_visible_t, t):
                        midpoint = round((last_visible_t + t) / 2.0, 6)
                        broken = _break_between(track["breaks"], last_visible_t, t)
                        if broken is not None and broken["reason_zh"]:
                            gap_note_zh = broken["reason_zh"]
                            gap_note_en = broken["reason_en"] or broken["reason"]
                        else:
                            gap_note_zh = f"检测断档 {gap:.1f}s（推断遮挡）"
                            gap_note_en = f"detection gap {gap:.1f}s (inferred occlusion)"
                        timeline.add(
                            "occluded", t=midpoint, confidence=confidence,
                            evidence=[last_evidence or evidence], source="inferred",
                            note_zh=gap_note_zh, note_en=gap_note_en)
                        timeline.add(
                            "reappeared", t=t, confidence=confidence, evidence=[evidence],
                            source="inferred",
                            note_zh="断档后重新出现（推断）",
                            note_en="re-appearance after a gap (inferred)")
                        needs_visible = True
                    elif needs_visible:
                        timeline.add("visible", t=t, confidence=confidence,
                                     evidence=[evidence])
                        needs_visible = False
                last_visible_t = t
                last_visible_shot = shot_id or last_visible_shot
                last_evidence = evidence
                last_confidence = confidence
            else:
                if state in ("appearing", "visible", "reappeared"):
                    flag = "offscreen" if frame["offscreen"] else "occluded"
                    marker_evidence = evidence or last_evidence
                    if not marker_evidence:
                        raise ValueError(
                            f"轨道 {track['track_id']} 的不可见帧没有可用证据帧")
                    marker_confidence = confidence if confidence is not None else last_confidence
                    if frame["offscreen"]:
                        note_zh, note_en = ("轨道帧标为离画（推断）",
                                            "track frame marked off-screen (inferred)")
                    else:
                        note_zh, note_en = ("轨道帧标为遮挡（推断）",
                                            "track frame marked occluded (inferred)")
                    timeline.add(flag, t=t, confidence=marker_confidence,
                                 evidence=[marker_evidence], source="inferred",
                                 note_zh=note_zh, note_en=note_en)
                    needs_visible = True
                # 已经是 occluded/offscreen 时不重复发迁移（避免同态刷屏）

        if end_value is not None:
            if last_visible_t is None:
                continue
            if end_value < last_visible_t:
                raise ValueError(
                    f"end_s({end_value}) 不能早于轨道 {track['track_id']} 的最后可见时刻")
            last_transition_t = timeline.transitions[-1].t if len(timeline) else last_visible_t
            lost_t = max(last_visible_t + lost_limit, last_transition_t + 0.001)
            if end_value - last_visible_t >= lost_limit and lost_t <= end_value:
                timeline.add(
                    "lost", t=round(lost_t, 6), confidence=last_confidence,
                    evidence=[last_evidence], source="inferred",
                    note_zh=f"超过 {lost_limit:.0f}s 无检测（推断丢失）",
                    note_en=f"no detection for over {lost_limit:.0f}s (inferred lost)")

        for transition in timeline.transitions:
            rows.append({
                "entity_id": track["entity_id"],
                "track_id": track["track_id"],
                "state": transition.state,
                "t": transition.t,
                "evidence": list(transition.evidence),
                "source": transition.source,
                "confidence": transition.confidence,
                "base_confidence": transition.base_confidence,
                "cross_shot": transition.cross_shot,
                "note_zh": transition.note_zh,
                "note_en": transition.note_en,
            })
    rows.sort(key=lambda row: (row["entity_id"], row["t"], row["track_id"]))
    return rows


# -- T048：持有关系变化 → 交接事件 --------------------------------------

def _as_holding(raw: Any, index: int) -> Holding:
    if isinstance(raw, Holding):
        return raw
    if not isinstance(raw, Mapping):
        raise ValueError(f"holdings[{index}] 必须是 Holding 或对象，收到 {type(raw).__name__}")
    holder_entity_id = str(raw.get("holder_entity_id") or "")
    region_id = str(raw.get("region_id") or "")
    if not holder_entity_id and not region_id:
        # 也接受更轻的 {holder_id, holder_kind} 形态（调用方不必先转 Holding）
        holder_id = str(raw.get("holder_id") or "")
        if holder_id:
            if str(raw.get("holder_kind") or "entity") == "region":
                region_id = holder_id
            else:
                holder_entity_id = holder_id
    return Holding(
        object_entity_id=raw.get("object_entity_id"),
        t_start=raw.get("t_start"),
        t_end=raw.get("t_end"),
        evidence=tuple(raw.get("evidence") or ()),
        confidence=raw.get("confidence"),
        holder_entity_id=holder_entity_id,
        region_id=region_id,
        holding_id=str(raw.get("holding_id") or ""),
        note_zh=str(raw.get("note_zh") or ""),
        note_en=str(raw.get("note_en") or ""),
    )


def _transfer_candidates(before: Holding, after: Holding) -> list[dict[str, Any]]:
    return [
        {"holder_id": before.holder_id, "kind": before.holder_kind,
         "confidence": before.confidence,
         "reason_zh": "前一个持有区间（时间更早）",
         "reason_en": "previous holding interval (earlier)"},
        {"holder_id": after.holder_id, "kind": after.holder_kind,
         "confidence": after.confidence,
         "reason_zh": "后一个持有区间（时间更晚）",
         "reason_en": "later holding interval (later)"},
    ]


def transfer_events(holdings: Sequence[Any], *,
                    min_confidence: Any = MIN_HANDOVER_CONFIDENCE) -> list[dict[str, Any]]:
    """持有者变化 → 交接事件：`[{from, to, t, holding_id, confidence, unknown_holder, candidates, ...}]`。

    - 同一物体的持有区间按时间排序；**持有者变化**才产生事件；
    - 时间重叠 / 交接置信 < `min_confidence` / 转移前后证据不足 2 帧 → `unknown_holder=True`
      + 候选（两个持有区间各自 id 与置信），**不硬断"就是某人"**；
    - 区间之间有断档时事件仍给出，但 `note_*` 明说"交接时刻按下段开始（上界）"。

    空 `holdings` 返回 `[]`——只说明没有持有记录，**不等于没有交接**。
    """
    floor = _num(min_confidence, "min_confidence")
    if not 0.0 <= floor <= 1.0:
        raise ValueError("min_confidence 必须在 0–1")
    if not holdings:
        return []
    parsed = [_as_holding(raw, index) for index, raw in enumerate(holdings)]
    by_object: dict[str, list[Holding]] = {}
    for holding in parsed:
        by_object.setdefault(holding.object_entity_id, []).append(holding)

    events: list[dict[str, Any]] = []
    for object_id, items in by_object.items():
        ordered = sorted(items, key=lambda item: (item.t_start, item.t_end, item.holding_id))
        for before, after in zip(ordered, ordered[1:], strict=False):
            if before.holder_id == after.holder_id:
                continue  # 同一持有者延续：不是交接
            overlap = after.t_start < before.t_end - _EPS
            union_evidence = list(dict.fromkeys([*before.evidence, *after.evidence]))
            confidence = handover_confidence(before.confidence, after.confidence)
            gap = round(after.t_start - before.t_end, 3)
            reasons: list[str] = []
            if overlap:
                reasons.append("holder_overlap")
            if confidence < floor:
                reasons.append("low_confidence")
            if len(union_evidence) < MIN_HANDOVER_EVIDENCE:
                reasons.append("evidence_insufficient")
            if reasons:
                if "holder_overlap" in reasons:
                    note_zh = ("看不清持有者：前后两个持有区间在时间上重叠，"
                               "候选见 candidates；不硬断身份")
                    note_en = ("holder unclear: the two holding intervals overlap in time; "
                               "see candidates; identity is not asserted")
                elif "low_confidence" in reasons:
                    note_zh = (f"看不清持有者：交接置信 {confidence:.2f} 低于门槛 {floor:.2f}，"
                               "候选见 candidates")
                    note_en = (f"holder unclear: handover confidence {confidence:.2f} is below "
                               f"the {floor:.2f} threshold; see candidates")
                else:
                    note_zh = (f"证据帧不足 {MIN_HANDOVER_EVIDENCE} 帧，交接不可确认；"
                               "候选见 candidates")
                    note_en = (f"fewer than {MIN_HANDOVER_EVIDENCE} evidence frames; "
                               "the handover cannot be confirmed; see candidates")
                if gap > 0:
                    note_zh += f"；区间断档 {gap:.1f}s，交接时刻按下段开始（上界）"
                    note_en += (f"; a {gap:.1f}s gap exists, so the handover time is the "
                                "start of the later interval (upper bound)")
                handover = Handover(
                    object_entity_id=object_id,
                    t=after.t_start,
                    evidence=tuple(union_evidence),
                    confidence=confidence,
                    holding_id=after.holding_id,
                    unknown_holder=True,
                    candidates=tuple(_transfer_candidates(before, after)),
                    note_zh=note_zh,
                    note_en=note_en,
                )
            else:
                note_zh = f"持有者从 {before.holder_id} 变为 {after.holder_id}（{after.t_start:.1f}s）"
                note_en = (f"holder changed from {before.holder_id} to {after.holder_id} "
                           f"at {after.t_start:.1f}s")
                if gap > 0:
                    note_zh += f"；区间断档 {gap:.1f}s，交接时刻按下段开始（上界）"
                    note_en += (f"; a {gap:.1f}s gap exists, so the handover time is the "
                                "start of the later interval (upper bound)")
                handover = Handover(
                    object_entity_id=object_id,
                    t=after.t_start,
                    evidence=tuple(union_evidence),
                    confidence=confidence,
                    from_holder_id=before.holder_id,
                    to_holder_id=after.holder_id,
                    holding_id=after.holding_id,
                    note_zh=note_zh,
                    note_en=note_en,
                )
            item = {
                # 契约要求的 from/to 简写 + Handover 对象字段别名（供 T052 引用/截图）
                "from": handover.from_holder_id,
                "to": handover.to_holder_id,
                "from_holder_id": handover.from_holder_id,
                "to_holder_id": handover.to_holder_id,
                "handover_id": handover.handover_id,
                "t": handover.t,
                "holding_id": handover.holding_id,
                "confidence": handover.confidence,
                "unknown_holder": handover.unknown_holder,
                "candidates": [dict(candidate) for candidate in handover.candidates],
                "object_entity_id": object_id,
                "evidence": list(handover.evidence),
                "gap_s": gap,
                "reason_code": ",".join(reasons) if reasons else "",
                "note_zh": handover.note_zh,
                "note_en": handover.note_en,
            }
            events.append(item)
    events.sort(key=lambda row: (row["object_entity_id"], row["t"]))
    return events


# -- T049/T050：台账 → 计数 / 时长回答 ----------------------------------

def count_answer(ledger: InstanceLedger, kind: str = "", lang: str = "zh") -> dict[str, Any]:
    """计数回答：仅当**全部**实例有 valid measurement 时给数字（FR-043/044 / I10）。

    否则 `count=None`，并给 `candidates`（候选实例数）、`missing_measurement`（缺判据的
    instance_id）、完整实例清单、`ordinal_map` 与双语措辞。
    """
    language = _lang(lang)
    raw = ledger.count(kind)
    wording_zh = str(raw["wording_zh"])
    wording_en = str(raw["wording_en"])
    count = raw["count"]
    instances = [dict(item) for item in raw["instances"]]
    return {
        "kind": raw["kind"],
        "lang": language,
        "count": count,
        "countable": bool(raw["countable"]),
        "candidates": int(raw["candidates"]),
        "missing_measurement": list(raw["missing_measurement"]),
        "methods": list(raw["methods"]),
        "ordinal_map": ledger.ordinal_map(kind),
        "instances": instances,
        # 无判据的实例清单（count=None 时就是"候选实例"，不是"发生次数"）
        "candidate_instances": [item for item in instances if not item["is_countable"]],
        "wording": wording_zh if language == "zh" else wording_en,
        "wording_zh": wording_zh,
        "wording_en": wording_en,
        "reason_code": "" if count is not None else "count_criteria_missing",
    }


def duration_answer(ledger: InstanceLedger, kind: str = "", instance_id: str = "",
                    lang: str = "zh") -> dict[str, Any]:
    """时长回答：`at_least/at_most ±3s`；多段 `contiguous=False` 并声明"不连续"（FR-047/048）。"""
    language = _lang(lang)
    bounds = ledger.duration(kind=kind, instance_id=instance_id)
    note_zh = str(bounds["note_zh"])
    note_en = str(bounds["note_en"])
    contiguous = bool(bounds["contiguous"])
    return {
        "kind": bounds["kind"],
        "instance_id": bounds["instance_id"],
        "lang": language,
        "at_least_s": float(bounds["at_least_s"]),
        "at_most_s": float(bounds["at_most_s"]),
        "uncertainty_s": float(bounds["uncertainty_s"]),
        "contiguous": contiguous,
        "segments": [dict(segment) for segment in bounds["segments"]],
        "gaps_s": list(bounds["gaps_s"]),
        "wording": note_zh if language == "zh" else note_en,
        "wording_zh": note_zh,
        "wording_en": note_en,
        "reason_code": "" if contiguous else "duration_discontinuous",
    }


# -- T047（FR-035/036）：物体交互状态迁移 --------------------------------

#: FR-035 的封闭状态枚举。
INTERACTION_STATES: tuple[str, ...] = (
    "static", "contacted", "held", "moved", "left", "unknown",
)


def _measurement(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, Mapping):
        return None
    validity = str(raw.get("validity") or "").strip()
    if validity not in ("valid", "invalid"):
        return None
    return {
        "value": raw.get("value"),
        "unit": str(raw.get("unit") or ""),
        "method": str(raw.get("method") or ""),
        "validity": validity,
        "reason": str(raw.get("reason") or ""),
    }


def object_interaction_states(
    object_entity_id: str,
    *,
    contacts: Sequence[Mapping[str, Any]] = (),
    holdings: Sequence[Mapping[str, Any]] = (),
    movements: Sequence[Mapping[str, Any]] = (),
    left: Mapping[str, Any] | None = None,
    start_t: float = 0.0,
    unknown: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """物体交互迁移：静止 / 被接触 / 被持有 / 被移动 / 离开 / 未知（FR-035）。

    **被接触必须有测量判据**（FR-036）：没有 `measurement.validity=="valid"` 时
    只能写 `contacted` + `candidate=True` + "候选接触（未测量）"，绝不能写
    "被拿起/被拿取"。被持有必须给 `holder_entity_id` 或 `region_id`（FR-037）。
    """
    object_id = str(object_entity_id or "").strip()
    if not object_id:
        raise ValueError("object_entity_id 不能为空")
    events: list[dict[str, Any]] = []

    def _evidence(raw: Any) -> list[str]:
        if isinstance(raw, str):
            return [raw] if raw else []
        if isinstance(raw, (list, tuple)):
            return [str(item) for item in raw if str(item)]
        return []

    def _emit(state: str, t: float, evidence: list[str], *,
              measurement: dict[str, Any] | None = None, candidate: bool = False,
              note_zh: str = "", note_en: str = "", source: str = "observed",
              extra: Mapping[str, Any] | None = None) -> None:
        if state not in INTERACTION_STATES:
            raise ValueError(f"未知交互状态：{state}")
        row = {
            "object_entity_id": object_id,
            "state": state,
            "t": round(float(t), 3),
            "evidence": evidence,
            "measurement": measurement,
            "candidate": bool(candidate),
            "source": "inferred" if candidate else source,
            "note_zh": note_zh,
            "note_en": note_en,
        }
        if extra:
            row.update(dict(extra))
        events.append(row)

    _emit("static", float(start_t), [], note_zh="初始：静止（尚无交互证据）",
          note_en="initial: static (no interaction evidence yet)")

    for raw in contacts:
        t = _num(raw.get("t"), "contacts.t")
        measurement = _measurement(raw.get("measurement"))
        valid = bool(measurement and measurement["validity"] == "valid")
        evidence = _evidence(raw.get("evidence"))
        if valid:
            _emit("contacted", t, evidence, measurement=measurement,
                  note_zh=f"被接触（测量：{measurement['method']}）",
                  note_en=f"contacted (measured by {measurement['method']})",
                  source="observed")
        else:
            _emit("contacted", t, evidence, measurement=measurement, candidate=True,
                  note_zh="候选接触（未测量）：不能写成被拿起/被拿取",
                  note_en="candidate contact (not measured): must not be phrased as picked up",
                  extra={"measurement_status": "missing" if measurement is None
                         else measurement["validity"]})

    for raw in holdings:
        holder = str(raw.get("holder_entity_id") or "").strip()
        region = str(raw.get("region_id") or "").strip()
        if not holder and not region:
            raise ValueError("持有关系必须给 holder_entity_id 或 region_id（FR-037）")
        _emit("held", _num(raw.get("t"), "holdings.t"), _evidence(raw.get("evidence")),
              note_zh=f"被持有（持有者：{holder or region}）",
              note_en=f"held (holder: {holder or region})",
              extra={"holder_entity_id": holder, "region_id": region,
                     "holding_id": str(raw.get("holding_id") or "")})

    for raw in movements:
        t = _num(raw.get("t"), "movements.t")
        measurement = _measurement(raw.get("measurement"))
        displacement = raw.get("displacement")
        valid = bool(measurement and measurement["validity"] == "valid") and \
            isinstance(displacement, (int, float))
        if valid:
            _emit("moved", t, _evidence(raw.get("evidence")), measurement=measurement,
                  note_zh=f"被移动（位移 {float(displacement):.1f}px，{measurement['method']}）",
                  note_en=f"moved ({float(displacement):.1f}px, {measurement['method']})")
        else:
            _emit("moved", t, _evidence(raw.get("evidence")), measurement=measurement,
                  candidate=True,
                  note_zh="候选移动（无有效测量）：不能据此说物体被搬走",
                  note_en="candidate movement (no valid measurement): cannot claim it was moved away")

    if left is not None:
        _emit("left", _num(left.get("t"), "left.t"), _evidence(left.get("evidence")),
              note_zh="离开画面/区域", note_en="left the frame/region")
    if unknown is not None:
        _emit("unknown", _num(unknown.get("t"), "unknown.t"),
              _evidence(unknown.get("evidence")),
              note_zh="状态未知（证据不足或遮挡）", note_en="state unknown (insufficient evidence/occlusion)",
              source="inferred")

    ordered = sorted(events, key=lambda row: row["t"])
    last = None
    for row in ordered:
        if last is not None and row["t"] < last:
            raise ValueError("交互事件时间必须非递减")
        last = row["t"]
    return ordered


__all__ = [
    "INTERACTION_STATES",
    "LANGS",
    "LOST_GAP_S",
    "MIN_HANDOVER_CONFIDENCE",
    "MIN_HANDOVER_EVIDENCE",
    "OCCLUDED_GAP_S",
    "count_answer",
    "duration_answer",
    "object_interaction_states",
    "object_state_transitions",
    "transfer_events",
]
