"""列车区间大模型裁决（spec 014 US4 → 031 裁决契约的首个消费方）。

免费信号提议的候选区间，逐区间送峰值帧给大模型做**有界**裁决（宪法 III：
不扫全片、不计数）；产出三态：confirmed（确认在场）/ rejected（否决，误报）/
unreviewed（未复核：网关不可用、超时、空响应、截断、解析失败、判据冲突）。

判据不在本文件里：正例/反例/反事实声明在 `scenario/packs/train_verdict.py`
（宪法 VII 场景包边界），提示词由 `prompts/criteria.py` 渲染，解析由
`agent/verdict.py` 统一完成。本文件只负责取帧、调用、落记录。

视觉调用一律走 `RunConfig.fast_model`（research R5：strong 模型为纯文本，
收 image_url 会 400）。留痕结构不含任何凭证（宪法 VIII）。
"""

from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor, wait

from ..scenario.packs.train_verdict import TRAIN_CRITERIA, build_criteria_prompt
from .verdict import (
    REASON_LABELS,
    UNREVIEWED,
    Verdict,
    parse_verdict,
)

TRAIN_PROMPT_VERSION = "v-train@2.0"
"""提示词版本号（宪法 VI：报告引用版本号；判据版本随包资产走）。"""

_RENDERED = build_criteria_prompt(TRAIN_CRITERIA)
TRAIN_PROMPT = _RENDERED.text
TRAIN_CRITERIA_REF = _RENDERED.criteria_ref
TRAIN_PROMPT_REF = _RENDERED.prompt_ref


def _frame_b64(video_path: str, frame_idx: int) -> str | None:
    """取指定帧并编码 base64 JPEG；失败返回 None。"""
    import cv2

    cap = cv2.VideoCapture(video_path)
    try:
        cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
        ok, fr = cap.read()
        if not ok:
            return None
        ok, buf = cv2.imencode(".jpg", fr, [cv2.IMWRITE_JPEG_QUALITY, 88])
        return base64.b64encode(buf.tobytes()).decode() if ok else None
    finally:
        cap.release()


def _note_unreviewed(peak_t: float, verdict: Verdict) -> str:
    reason = REASON_LABELS.get(verdict.reason_code or "", verdict.reason_code or "未知")
    return f"t≈{peak_t}s 列车裁决未复核（{reason}）——不写成“无列车”"


def _record_attempt(r: dict, verdict: Verdict) -> dict:
    """追加一次尝试并重算一致性（FR-014：不一致不得只留最后一次）。"""
    attempts = list(r.get("verdict_attempts") or [])
    attempts.append(verdict.to_dict())
    states = [a["state"] for a in attempts]
    if len(states) == 1:
        consistency, final_state = "single", states[0]
    elif len(set(states)) == 1:
        consistency, final_state = "consistent", states[0]
    else:
        consistency, final_state = "inconsistent", None
    record = {
        "attempts": attempts,
        "consistency": consistency,
        "final_state": final_state,
        "evidence_complete": any(bool(a["evidence"]["quote"]) for a in attempts),
    }
    r["verdict_attempts"] = attempts
    r["verdict_record"] = record
    return record


def adjudicate_intervals(
    intervals: list[dict],
    *,
    video_path: str,
    fps: float,
    lang: str = "zh",
    model_fn=None,
    max_intervals: int = 3,
    recheck_confirmed: bool = False,
    tier: str = "verdict",
    timeout_s: float = 60.0,
) -> dict:
    """对候选列车区间逐个裁决（就地修改 intervals）。

    `model_fn(b64: str, prompt: str) -> res` 由调用方注入（含模型路由）；
    为 None 时全部标 unreviewed（诚实降级，任务不失败）。
    `recheck_confirmed=True` 时对已确认区间再判一次，用于暴露模型非确定性
    （结论不一致时 `verdict_record.final_state=None`，不替人决定）。
    `timeout_s` 是**显式预算**：超时一律落 `unreviewed(timeout)`，不抛异常、不写"无列车"
    （借 VSS 教训——它们默认 5s 超时，短 clip 常因此误判成 verification-failed）。

    返回 `{"calls": int, "notes": list[str]}`。
    """
    notes: list[str] = []
    calls = 0
    prompt = build_criteria_prompt(TRAIN_CRITERIA).text if tier == "verdict" \
        else build_criteria_prompt(_gate_criteria()).text
    targets = intervals[:max_intervals]
    if len(intervals) > max_intervals:
        notes.append(
            f"候选区间 {len(intervals)} 个超过裁决上限 {max_intervals}，"
            f"仅裁决前 {max_intervals} 个，其余按未复核处理")
        for r in intervals[max_intervals:]:
            r["confirmed"] = None
            r["verdict_how"] = "budget_exhausted"
    if model_fn is None:
        notes.append("大模型网关不可用：列车区间未复核，事件仅标注'疑似'")
        return {"calls": 0, "notes": notes}

    def _judge(r: dict) -> Verdict | None:
        frame_idx = r.get("peak_frame_idx")
        if frame_idx is None:
            frame_idx = int(round(r["peak_t"] * fps))
        b64 = _frame_b64(video_path, int(frame_idx))
        if b64 is None:
            notes.append(f"t≈{r['peak_t']}s 峰值帧读取失败——按未复核处理")
            return None
        try:
            future = pool.submit(model_fn, b64, prompt)
            done, _ = wait([future], timeout=timeout_s)
            if not done:
                calls[0] += 1
                notes.append(f"t≈{r['peak_t']}s 裁决超过 {timeout_s:g}s 预算——按未复核处理")
                return Verdict(UNREVIEWED, "none", reason_code="timeout",
                               tier=tier, time_span=(float(r["start"]), float(r["end"])))
            res = future.result()
            calls[0] += 1
            raw = getattr(res, "text", None)
            return parse_verdict(
                raw or "",
                key="train_present",
                truncated=bool(getattr(res, "truncated", False)),
                tier=tier,
                time_span=(float(r["start"]), float(r["end"])),
            )
        except Exception as exc:  # noqa: BLE001 —— 诚实降级留痕
            notes.append(f"t≈{r['peak_t']}s 列车确认调用失败 {type(exc).__name__}: {exc}")
            base = parse_verdict("", key="train_present", tier=tier,
                                 time_span=(float(r["start"]), float(r["end"])))
            return Verdict(**{**base.__dict__, "reason_code": "timeout"})

    def _apply(r: dict, verdict: Verdict) -> dict:
        record = _record_attempt(r, verdict)
        r["confirmed"] = True if record["final_state"] == "confirmed" else (
            False if record["final_state"] == "rejected" else None)
        r["model_quote"] = verdict.evidence_quote
        r["verdict_how"] = verdict.how
        r["tier"] = verdict.tier
        r["criteria_ref"] = dict(TRAIN_CRITERIA_REF)
        r["prompt_ref"] = dict(TRAIN_PROMPT_REF)
        if verdict.state == UNREVIEWED:
            notes.append(_note_unreviewed(r["peak_t"], verdict))
        elif record["consistency"] == "inconsistent":
            notes.append(f"t≈{r['peak_t']}s 两次裁决不一致——保留全部尝试，不替人决定")
        return record

    calls = [0]
    pool = ThreadPoolExecutor(max_workers=1)
    for r in targets:
        if r.get("confirmed") is True and not recheck_confirmed:
            continue  # 已确认（如测试预置）不重复调用
        verdict = _judge(r)
        if verdict is None:
            r["confirmed"] = None
            continue
        _apply(r, verdict)

    if recheck_confirmed:
        for r in targets:
            verdict = _judge(r)
            if verdict is not None:
                _apply(r, verdict)

    pool.shutdown(wait=False, cancel_futures=True)
    return {"calls": calls[0], "notes": notes}


def _gate_criteria():
    from ..scenario.packs.train_verdict import build_gate_criteria

    return build_gate_criteria()


def summarize(intervals: list[dict], lang: str = "zh") -> str:
    """报告用区间摘要（双语标签 + 未复核原因）。"""
    from ..i18n import strings as i18n

    if not intervals:
        return i18n.t("zone.train.note_none", lang)
    parts = []
    for r in intervals:
        key = {True: "zone.train.confirmed", False: "zone.train.rejected",
               None: "zone.train.unreviewed"}[r.get("confirmed")]
        label = i18n.t(key, lang)
        reason = r.get("verdict_how") if r.get("confirmed") is None else None
        detail = ""
        if reason in REASON_LABELS:
            detail = f"，{REASON_LABELS[reason]}" if lang == "zh" else f", {reason}"
        parts.append(f"{r['start']}–{r['end']}s（{label}{detail}）" if lang == "zh"
                     else f"{r['start']}-{r['end']}s ({label}{detail})")
    return "；".join(parts)
