"""追溯回答合成（033 · T052 · FR-040/041/045/047 · SC-018）。

**为什么需要这一层**：`object_answers` 的输出是事实块（候选时段、交接事件、计数、时长、
未看区间），但"东西被谁拿走了"这类问题还必须按设计 §6.4 **并列 ≥2 条因果候选**，
每条带证据与置信，并且**禁止单因果硬断**。本模块只做"事实块 → 回答结构"的合成：

- 输入：`transfer_events()` / `count_answer()` / `duration_answer()` 的结果、时间线迁移、
  未看区间；
- 输出：候选时段、交接事件、因果候选（`causal_candidates`，至少 2 条）、证据帧引用、
  未看声明、双语措辞；
- 永远 `single_cause_claim=False`：本模块**不判断**"就是 H1"，只给并列候选与证据强度。

三条纪律：

1. **因果候选不是结论**：状态只有 `supported` / `not_excluded` / `refuted`；
   `supported` 必须**同时**有证据帧且置信 > 0，否则降为 `not_excluded`（FR-041）；
   "未排除"的 `confidence=0.0` 表示**没有测量判据**，不是"概率为 0"。
2. **未看必须声明**（FR-045/I6）：调用方给了未看区间就写清"这些时段不能作否定结论"；
   没给也写明"未声明未看区间，不能宣称覆盖全片"——不允许沉默地当成全片看过。
3. **不编造身份**（FR-038/042）：持有者"看不清"时，交接与因果都只带候选；本模块不做
   re-ID，所以"误认"候选永远存在且必须并列。

**边界**：纯函数，不调模型、不读视频、不落库。输入是上层产出的合成/真实事实块；
本模块只保证"并列、带证据、带置信、声明未看"，不保证事实块本身正确。
"""

from __future__ import annotations

import math
from typing import Any, Mapping, Sequence

from .object_answers import INTERACTION_STATES
from .timeline import TIMELINE_STATES

#: 输出语言。
LANGS: tuple[str, ...] = ("zh", "en")
#: 因果候选的最低条数（SC-018：单因果硬断为 0）。
MIN_CAUSAL_CANDIDATES = 2
#: 因果候选状态。
SUPPORT_LEVELS: tuple[str, ...] = ("supported", "not_excluded", "refuted")
#: 交接/可见事件周围默认取样窗口（秒）。
DEFAULT_WINDOW_S = 5.0
#: 可见迁移默认窗口（秒）。
VISIBLE_WINDOW_S = 2.0
#: "supported" 需要的最小交接置信。
MIN_SUPPORT_CONFIDENCE = 0.5

_EPS = 1e-9

#: 候选时段来源 → 双语理由。
_SPAN_REASONS: dict[str, tuple[str, str]] = {
    "handover": ("交接事件窗口", "handover window"),
    "visible": ("目标可见时段", "target visible window"),
    "gone": ("遮挡/离画/丢失前后", "before/after occlusion, off-screen or loss"),
    "instance": ("实例台账区间", "instance ledger interval"),
    "duration": ("时长分段", "duration segment"),
    "contacted": ("接触事件附近", "around the contact event"),
    "held": ("持有事件附近", "around the holding event"),
    "moved": ("移动事件附近", "around the movement event"),
    "left": ("离开事件附近", "around the leaving event"),
    "unknown": ("状态未知，需要补看", "state unknown, needs another look"),
}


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


def _rows(value: Any, label: str) -> list[dict[str, Any]]:
    if value is None:
        return []
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        raise ValueError(f"{label} 必须是序列")
    out: list[dict[str, Any]] = []
    for index, item in enumerate(value):
        if not isinstance(item, Mapping):
            raise ValueError(f"{label}[{index}] 必须是对象")
        out.append(dict(item))
    return out


def _frames(value: Any) -> list[str]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _confidence(value: Any) -> float:
    number = _num(value, "confidence")
    if not 0.0 <= number <= 1.0:
        raise ValueError(f"confidence 必须在 0–1，收到 {number!r}")
    return round(number, 4)


def _normalize_handovers(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """规整 `transfer_events()` 的行（同时兼容 Handover.to_dict 的字段名）。"""
    out: list[dict[str, Any]] = []
    for index, raw in enumerate(rows):
        t = _num(raw.get("t"), f"handovers[{index}].t")
        out.append({
            "handover_id": str(raw.get("handover_id") or ""),
            "t": round(t, 6),
            "from": str(raw.get("from") or raw.get("from_holder_id") or ""),
            "to": str(raw.get("to") or raw.get("to_holder_id") or ""),
            "holding_id": str(raw.get("holding_id") or ""),
            "confidence": _confidence(raw.get("confidence", 0.0)),
            "unknown_holder": bool(raw.get("unknown_holder", False)),
            "candidates": [dict(item) for item in (raw.get("candidates") or ())
                           if isinstance(item, Mapping)],
            "evidence": _frames(raw.get("evidence")),
            "note_zh": str(raw.get("note_zh") or ""),
            "note_en": str(raw.get("note_en") or ""),
        })
    out.sort(key=lambda row: row["t"])
    return out


#: 时间线输入允许的状态：可见性六态（timeline）或物体交互六态（object_answers）。
ALLOWED_STATES: tuple[str, ...] = tuple(TIMELINE_STATES) + tuple(INTERACTION_STATES)


def _normalize_timeline(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for index, raw in enumerate(rows):
        state = str(raw.get("state") or "")
        if state not in ALLOWED_STATES:
            raise ValueError(
                f"timeline[{index}].state 必须是可见性/交互状态之一"
                f"（{'/'.join(ALLOWED_STATES)}），收到 {state!r}")
        out.append({
            "entity_id": str(raw.get("entity_id") or raw.get("object_entity_id") or ""),
            "state": state,
            "t": round(_num(raw.get("t"), f"timeline[{index}].t"), 6),
            "source": str(raw.get("source") or "inferred"),
            "confidence": _confidence(raw.get("confidence", 0.0)),
            "evidence": _frames(raw.get("evidence")),
            "note_zh": str(raw.get("note_zh") or ""),
            "note_en": str(raw.get("note_en") or ""),
        })
    out.sort(key=lambda row: (row["entity_id"], row["t"]))
    return out


def _normalize_unseen(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for index, raw in enumerate(rows):
        start = _num(raw.get("t_start"), f"unseen[{index}].t_start")
        end = _num(raw.get("t_end"), f"unseen[{index}].t_end")
        if end < start:
            start, end = end, start
        out.append({
            "t_start": round(start, 6),
            "t_end": round(end, 6),
            "reason_zh": str(raw.get("reason_zh") or raw.get("reason") or "未看/未覆盖"),
            "reason_en": str(raw.get("reason_en") or raw.get("reason")
                             or "not watched / not covered"),
        })
    out.sort(key=lambda row: (row["t_start"], row["t_end"]))
    return out


def _merge_spans(spans: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """合并重叠/相接的候选时段，保留来源与证据。"""
    spans.sort(key=lambda row: (row["t_start"], row["t_end"]))
    merged: list[dict[str, Any]] = []
    for span in spans:
        if merged and span["t_start"] <= merged[-1]["t_end"] + _EPS:
            current = merged[-1]
            current["t_end"] = max(current["t_end"], span["t_end"])
            for key in span["reasons"]:
                if key not in current["reasons"]:
                    current["reasons"].append(key)
            current["evidence"] = list(dict.fromkeys([*current["evidence"],
                                                      *span["evidence"]]))
        else:
            merged.append({"t_start": span["t_start"], "t_end": span["t_end"],
                           "reasons": list(span["reasons"]),
                           "evidence": list(span["evidence"])})
    return merged


def _candidate_spans(handovers: list[dict[str, Any]], timeline: list[dict[str, Any]],
                     count: Mapping[str, Any] | None,
                     duration: Mapping[str, Any] | None,
                     *, window_s: float) -> list[dict[str, Any]]:
    spans: list[dict[str, Any]] = []

    def add(t_start: float, t_end: float, reason: str, evidence: list[str]) -> None:
        spans.append({"t_start": round(max(0.0, t_start), 6),
                      "t_end": round(max(0.0, t_end), 6),
                      "reasons": [reason], "evidence": list(evidence)})

    for handover in handovers:
        add(handover["t"] - window_s, handover["t"] + window_s, "handover",
            handover["evidence"])
    for row in timeline:
        state = row["state"]
        if state in ("appearing", "visible", "reappeared"):
            add(row["t"] - VISIBLE_WINDOW_S, row["t"] + VISIBLE_WINDOW_S, "visible",
                row["evidence"])
        elif state in ("occluded", "offscreen", "lost"):
            add(row["t"], row["t"] + VISIBLE_WINDOW_S, "gone", row["evidence"])
        elif state == "static":
            continue  # 初始基线，不是待复看的候选段
        elif state == "unknown":
            add(row["t"], row["t"] + window_s, "unknown", row["evidence"])
        elif state in ("contacted", "held", "moved", "left"):
            add(row["t"] - window_s, row["t"] + window_s, state, row["evidence"])
    if count:
        for instance in count.get("instances") or ():
            if not isinstance(instance, Mapping):
                continue
            add(_num(instance.get("t_start"), "count.instance.t_start"),
                _num(instance.get("t_end"), "count.instance.t_end"), "instance",
                _frames(instance.get("evidence")))
    if duration:
        for segment in duration.get("segments") or ():
            if not isinstance(segment, Mapping):
                continue
            add(_num(segment.get("t_start"), "duration.segment.t_start"),
                _num(segment.get("t_end"), "duration.segment.t_end"), "duration", [])
    merged = _merge_spans(spans)
    for row in merged:
        reasons_zh: list[str] = []
        reasons_en: list[str] = []
        for key in row["reasons"]:
            zh, en = _SPAN_REASONS.get(key, (key, key))
            reasons_zh.append(zh)
            reasons_en.append(en)
        row["reason_zh"] = "、".join(reasons_zh)
        row["reason_en"] = ", ".join(reasons_en)
    return merged


def _candidate(identifier: str, claim_zh: str, claim_en: str, *,
               support: str, evidence: list[str], confidence: float,
               basis_zh: str, basis_en: str,
               missing_zh: Sequence[str] = (), missing_en: Sequence[str] = (),
               note_zh: str = "", note_en: str = "") -> dict[str, Any]:
    if support not in SUPPORT_LEVELS:
        raise ValueError(f"未知 support 等级：{support!r}")
    confidence = round(max(0.0, min(1.0, float(confidence))), 4)
    evidence = list(dict.fromkeys(item for item in evidence if item))
    # FR-041：没有证据帧 / 置信为 0 的候选不得写成"有证据支持"
    if support == "supported" and (not evidence or confidence <= 0):
        support = "not_excluded"
    return {
        "id": identifier,
        "claim_zh": claim_zh,
        "claim_en": claim_en,
        "support": support,
        "evidence": evidence,
        "confidence": confidence,
        "confidence_basis_zh": basis_zh,
        "confidence_basis_en": basis_en,
        "missing_evidence_zh": [str(item) for item in missing_zh],
        "missing_evidence_en": [str(item) for item in missing_en],
        "note_zh": note_zh,
        "note_en": note_en,
    }


def _causal_candidates(handovers: list[dict[str, Any]], timeline: list[dict[str, Any]],
                       count: Mapping[str, Any] | None,
                       duration: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """并列因果候选（设计 §6.4）：H1 被带走 / H2 被移到别处 / H3 误认。"""
    known = [row for row in handovers
             if not row["unknown_holder"] and row["to"]]
    unclear = [row for row in handovers if row["unknown_holder"]]
    gone_rows = [row for row in timeline
                 if row["state"] in ("occluded", "offscreen", "lost", "reappeared")]
    visible_rows = [row for row in timeline if row["source"] == "observed"]

    candidates: list[dict[str, Any]] = []

    # H1：被持有者带走/转移（有交接事件优先；没有交接也要列，只是没有证据支持）
    if known:
        handover = known[0]
        missing_zh = []
        missing_en = []
        if len(handover["evidence"]) < 2:
            missing_zh.append("转移前后证据不足 2 帧")
            missing_en.append("fewer than 2 evidence frames around the transfer")
        candidates.append(_candidate(
            "H1",
            f"目标被 {handover['to']} 带走/转移（交接 {handover['handover_id'] or '未编号'}）",
            f"the target was taken/transferred by {handover['to']} "
            f"(handover {handover['handover_id'] or 'unnumbered'})",
            support=("supported" if (handover["confidence"] >= MIN_SUPPORT_CONFIDENCE
                                      and len(handover["evidence"]) >= 2)
                     else "not_excluded"),
            evidence=handover["evidence"], confidence=handover["confidence"],
            basis_zh="交接事件置信（min(前后持有区间)×0.8，来自对象层固定规则）",
            basis_en=("handover confidence (min of the two holding intervals ×0.8, "
                      "fixed rule from the object layer)"),
            missing_zh=missing_zh, missing_en=missing_en,
            note_zh="交接置信是最弱环，不因其它证据存在而提高",
            note_en="handover confidence is the weakest link; other evidence does not raise it",
        ))
    elif unclear:
        handover = unclear[0]
        names = "、".join(str(item.get("holder_id") or "")
                          for item in handover["candidates"]) or "候选未知"
        candidates.append(_candidate(
            "H1",
            f"目标被某持有者带走（看不清持有者：{names}）",
            f"the target was taken by some holder (holder unclear: {names})",
            support="not_excluded", evidence=handover["evidence"],
            confidence=handover["confidence"],
            basis_zh="持有者身份未确认，只给候选；不拿候选当身份",
            basis_en=("the holder identity is unconfirmed; candidates are not an identification"),
            missing_zh=["持有者身份未确认", "转移前后可能需要 ≥2 帧证据"],
            missing_en=["holder identity unconfirmed",
                        "≥2 evidence frames around the transfer may be required"],
        ))
    else:
        candidates.append(_candidate(
            "H1",
            "目标被携带/移动到画面外（没有观察到交接事件）",
            "the target was carried/moved out of view (no handover observed)",
            support="not_excluded",
            evidence=[frame for row in visible_rows for frame in row["evidence"]],
            confidence=0.0,
            basis_zh="没有交接记录：置信 0 表示没有测量判据，不是概率 0",
            basis_en=("no handover record: confidence 0 means no measurement criterion, "
                      "not probability 0"),
            missing_zh=["没有交接事件记录"], missing_en=["no handover record"],
        ))

    # H2：被移到别处（画面内遮挡/重新出现），不是被带走
    gone_confidence = min((row["confidence"] for row in gone_rows), default=0.0)
    candidates.append(_candidate(
        "H2",
        "目标被移到别处，之后在画面内重新出现（不是被带走）",
        "the target was moved elsewhere and reappeared on screen (not taken away)",
        support="not_excluded",
        evidence=[frame for row in gone_rows for frame in row["evidence"]],
        confidence=gone_confidence,
        basis_zh="遮挡/离画/重出现的推断置信（时间线固定系数；推断不等于观测）",
        basis_en=("inferred occlusion/off-screen/re-appearance confidence (fixed timeline "
                  "factors; inferred is not observed)"),
        missing_zh=["重出现与之前的同一性未确认"], missing_en=["re-appearance identity unconfirmed"],
    ))

    # H3：误认——没有 re-ID 就永远不能排除
    candidates.append(_candidate(
        "H3",
        "误认：跟踪到的不是同一目标",
        "mis-identification: the tracked object is not the same target",
        support="not_excluded", evidence=[],
        confidence=0.0,
        basis_zh="本层不做外观 re-ID：置信 0 表示没有判据，不是'不可能'",
        basis_en=("this layer does no appearance re-ID: confidence 0 means no criterion, "
                  "not impossibility"),
        missing_zh=["目标外观模板 / 跨遮挡同一性证据"],
        missing_en=["target appearance template / cross-occlusion identity evidence"],
        note_zh="只要没有 re-ID，就必须保留这条候选（宪法 V：不把'看不出来'写成'没有'）",
        note_en=("without re-ID this candidate must stay on the table "
                 "(Constitution V: do not turn 'cannot tell' into 'nothing happened')"),
    ))

    # H1/H2/H3 三条并列，天然满足"≥2 条因果候选"（SC-018 单因果硬断为 0）
    return candidates


def _build_screenshots(handovers: list[dict[str, Any]], timeline: list[dict[str, Any]],
                       count: Mapping[str, Any] | None,
                       duration: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    seen: dict[str, dict[str, Any]] = {}

    def add(frames: Sequence[str], *, t: Any, source: str) -> None:
        moment = None if t is None else round(_num(t, "screenshot.t"), 6)
        for frame in frames:
            if frame and frame not in seen:
                seen[frame] = {"frame_ref": frame, "t": moment, "source": source}

    for handover in handovers:
        add(handover["evidence"], t=handover["t"], source="handover")
    for row in timeline:
        add(row["evidence"], t=row["t"], source="timeline")
    if count:
        for instance in count.get("instances") or ():
            if isinstance(instance, Mapping):
                add(_frames(instance.get("evidence")), t=instance.get("t_start"),
                    source="instance")
    if duration:
        for segment in duration.get("segments") or ():
            if isinstance(segment, Mapping):
                add([], t=segment.get("t_start"), source="duration")
    return [seen[key] for key in sorted(seen)]


def _format_spans(spans: Sequence[Mapping[str, Any]], lang: str) -> str:
    if not spans:
        return "（无）" if lang == "zh" else "(none)"
    joiner = "、" if lang == "zh" else ", "
    return joiner.join(f"{row['t_start']:.1f}–{row['t_end']:.1f}s" for row in spans)


def _wording(*, lang: str, available: bool, spans: list[dict[str, Any]],
             handovers: list[dict[str, Any]], candidates: list[dict[str, Any]],
             frame_refs: list[str], unseen: list[dict[str, Any]],
             count: Mapping[str, Any] | None,
             duration: Mapping[str, Any] | None) -> tuple[str, str]:
    if not available:
        return ("没有对象证据（时间线/交接/台账均为空）：不能给出候选时段或因果候选；"
                "这不等于没有发生，需要先做候选定位与跟踪。",
                "no object evidence (timeline/handovers/ledger are all empty): candidate "
                "spans and causal candidates cannot be produced; that is not evidence of "
                "absence - localisation and tracking must run first")
    zh: list[str] = []
    en: list[str] = []
    zh.append(f"候选时段 {len(spans)} 段：{_format_spans(spans, 'zh')}")
    en.append(f"{len(spans)} candidate span(s): {_format_spans(spans, 'en')}")
    if handovers:
        unclear = sum(1 for row in handovers if row["unknown_holder"])
        zh.append(f"交接事件 {len(handovers)} 起" + (f"（其中 {unclear} 起看不清持有者）"
                                                    if unclear else ""))
        en.append(f"{len(handovers)} handover event(s)" + (f" ({unclear} with an unclear holder)"
                                                           if unclear else ""))
    else:
        zh.append("没有观察到交接事件（不等于没有交接）")
        en.append("no handover observed (which is not evidence that none happened)")
    if count is not None:
        zh.append(str(count.get("wording_zh") or ""))
        en.append(str(count.get("wording_en") or ""))
    if duration is not None:
        zh.append(str(duration.get("wording_zh") or ""))
        en.append(str(duration.get("wording_en") or ""))
    labelled = "；".join(f"{item['id']} {item['claim_zh']}（{item['support']}，"
                         f"置信 {item['confidence']:.2f}）" for item in candidates)
    labelled_en = "; ".join(f"{item['id']} {item['claim_en']} ({item['support']}, "
                            f"confidence {item['confidence']:.2f})" for item in candidates)
    zh.append(f"因果候选 {len(candidates)} 条并列：{labelled}；"
              "不构成单因结论，需人工/复核确认")
    en.append(f"{len(candidates)} causal candidates listed side by side: {labelled_en}; "
              "this is not a single-cause conclusion and needs human/verifier review")
    zh.append(f"证据帧 {len(frame_refs)} 个" if frame_refs else "没有证据帧：肯定性断言不可成立")
    en.append(f"{len(frame_refs)} evidence frame(s)" if frame_refs
              else "no evidence frame: positive claims cannot stand")
    if unseen:
        total = round(sum(row["t_end"] - row["t_start"] for row in unseen), 3)
        zh.append(f"未看/未覆盖 {len(unseen)} 段（共 {total:.1f}s）：{_format_spans(unseen, 'zh')}；"
                  "这些时段不能作否定结论")
        en.append(f"{len(unseen)} unseen/uncovered span(s) totalling {total:.1f}s: "
                  f"{_format_spans(unseen, 'en')}; no negative claim may cover them")
    else:
        zh.append("调用方未声明未看区间：本回答不能宣称覆盖全片")
        en.append("the caller declared no unseen spans: this answer cannot claim full coverage")
    return "；".join(item for item in zh if item), "; ".join(item for item in en if item)


def trace_answer(*, question: str = "", target: str = "",
                 timeline: Sequence[Mapping[str, Any]] | None = None,
                 handovers: Sequence[Mapping[str, Any]] | None = None,
                 count: Mapping[str, Any] | None = None,
                 duration: Mapping[str, Any] | None = None,
                 unseen: Sequence[Mapping[str, Any]] | None = None,
                 lang: str = "zh", window_s: Any = DEFAULT_WINDOW_S,
                 max_candidates: Any = 5) -> dict[str, Any]:
    """把对象事实块合成追溯回答（纯函数；不调模型/不读视频/不落库）。

    参数（全部只读）：
    - `timeline`：`object_state_transitions()` 的可见性六态行，或
      `object_interaction_states()` 的交互六态行（也接受 `{state,t,evidence,...}` 草稿）；
    - `handovers`：`transfer_events()` 的行（也接受 `Handover.to_dict()`）；
    - `count` / `duration`：`count_answer()` / `duration_answer()` 的结果；
    - `unseen`：`[{t_start,t_end,reason?}]` 未看区间；
    - `lang`：`zh`/`en`；`window_s`：候选时段半径；`max_candidates`：候选时段上限。

    返回：`candidate_spans` / `handovers` / `causal_candidates`（≥2，`single_cause_claim=False`）/
    `frame_refs` / `screenshots` / `unseen` + 未看声明 / `count` / `duration` /
    `limitations` / 双语 `wording`。
    """
    language = _lang(lang)
    window = _num(window_s, "window_s")
    if window <= 0:
        raise ValueError("window_s 必须 >0")
    limit = int(_num(max_candidates, "max_candidates"))
    if limit < 1:
        raise ValueError("max_candidates 必须 ≥1")
    if not isinstance(count, Mapping) and count is not None:
        raise ValueError("count 必须是 count_answer() 的结果对象或 None")
    if not isinstance(duration, Mapping) and duration is not None:
        raise ValueError("duration 必须是 duration_answer() 的结果对象或 None")

    handover_rows = _normalize_handovers(_rows(handovers, "handovers"))
    timeline_rows = _normalize_timeline(_rows(timeline, "timeline"))
    unseen_rows = _normalize_unseen(_rows(unseen, "unseen"))

    has_evidence = bool(handover_rows or timeline_rows
                        or (count is not None and (count.get("instances") or count.get("count")))
                        or (duration is not None and duration.get("segments")))
    if not has_evidence:
        wording_zh, wording_en = _wording(
            lang=language, available=False, spans=[], handovers=[], candidates=[],
            frame_refs=[], unseen=unseen_rows, count=None, duration=None)
        return {
            "available": False,
            "reason_code": "no_object_evidence",
            "question": str(question or ""),
            "target": str(target or ""),
            "lang": language,
            "candidate_spans": [],
            "handovers": [],
            "causal_candidates": [],
            "single_cause_claim": False,
            "frame_refs": [],
            "screenshots": [],
            "unseen": unseen_rows,
            "unseen_declared": bool(unseen_rows),
            "count": None,
            "duration": None,
            "confidence": 0.0,
            "limitations": [{"code": "no_object_evidence",
                             "note_zh": "没有时间线/交接/台账输入，不能合成追溯结论",
                             "note_en": "no timeline/handover/ledger input; no trace answer"}],
            "wording": wording_zh if language == "zh" else wording_en,
            "wording_zh": wording_zh,
            "wording_en": wording_en,
        }

    spans = _candidate_spans(handover_rows, timeline_rows, count, duration,
                             window_s=window)
    truncated_spans = spans[limit:]
    spans = spans[:limit]
    candidates = _causal_candidates(handover_rows, timeline_rows, count, duration)
    screenshots = _build_screenshots(handover_rows, timeline_rows, count, duration)
    frame_refs = [item["frame_ref"] for item in screenshots]
    confidences = [item["confidence"] for item in candidates
                   if item["support"] == "supported" and item["confidence"] > 0]
    overall_confidence = round(min(confidences), 4) if confidences else 0.0
    limitations: list[dict[str, str]] = [
        {"code": "deterministic_only",
         "note_zh": "回答来自确定性对象层（时间线/交接/台账/未看声明），不含模型复核",
         "note_en": ("the answer comes from the deterministic object layer (timeline/"
                     "handovers/ledger/unseen declaration); no model verification")},
        {"code": "no_reid",
         "note_zh": "无外观 re-ID：误认候选（H3）无法排除",
         "note_en": "no appearance re-ID: the mis-identification candidate (H3) cannot be ruled out"},
        {"code": "causal_not_single",
         "note_zh": "因果候选并列，不构成单因结论",
         "note_en": "causal candidates are listed side by side; not a single-cause conclusion"},
    ]
    if not unseen_rows:
        limitations.append({
            "code": "unseen_undeclared",
            "note_zh": "调用方未声明未看区间：本回答不能宣称覆盖全片",
            "note_en": ("the caller declared no unseen spans: this answer cannot claim "
                        "full coverage")})
    if not frame_refs:
        limitations.append({
            "code": "no_evidence_frames",
            "note_zh": "没有证据帧：肯定性断言不可成立",
            "note_en": "no evidence frames: positive claims cannot stand"})

    wording_zh, wording_en = _wording(
        lang=language, available=True, spans=spans, handovers=handover_rows,
        candidates=candidates, frame_refs=frame_refs, unseen=unseen_rows,
        count=count, duration=duration)
    return {
        "available": True,
        "reason_code": "",
        "question": str(question or ""),
        "target": str(target or ""),
        "lang": language,
        "candidate_spans": spans,
        "candidate_spans_truncated": bool(truncated_spans),
        "handovers": handover_rows,
        "causal_candidates": candidates,
        "single_cause_claim": False,
        "frame_refs": frame_refs,
        "screenshots": screenshots,
        "unseen": unseen_rows,
        "unseen_declared": bool(unseen_rows),
        "count": None if count is None else dict(count),
        "duration": None if duration is None else dict(duration),
        "confidence": overall_confidence,
        "limitations": limitations,
        "wording": wording_zh if language == "zh" else wording_en,
        "wording_zh": wording_zh,
        "wording_en": wording_en,
    }


__all__ = [
    "ALLOWED_STATES",
    "DEFAULT_WINDOW_S",
    "LANGS",
    "MIN_CAUSAL_CANDIDATES",
    "MIN_SUPPORT_CONFIDENCE",
    "SUPPORT_LEVELS",
    "VISIBLE_WINDOW_S",
    "trace_answer",
]
