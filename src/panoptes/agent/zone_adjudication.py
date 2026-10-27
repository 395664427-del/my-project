"""列车区间大模型裁决（spec 014，US4）。

免费信号提议的候选区间，逐区间送峰值帧给大模型做**有界**裁决（宪法 III：
不扫全片、不计数）；产出三态：confirmed（确认在场）/ rejected（否决，误报）/
unreviewed（网关不可用、响应为空或**截断**——截断必须识别为失败，宪法 V）。

视觉调用一律走 `RunConfig.fast_model`（research R5：strong 模型为纯文本，
收 image_url 会 400——013"VLM 裁决未跑真实网关"旧账同源于此）。
留痕结构不含任何凭证（宪法 VIII）。
"""

from __future__ import annotations

import base64

TRAIN_PROMPT = (
    "这张铁路监控画面里是否有一列火车/列车在场（正在轨道上行驶或停靠的列车）？"
    "只回答 JSON：{\"train_present\": true/false, \"confidence\": \"high|medium|low\", "
    "\"note\": \"一句话\"}"
)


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


def _parse_bool(raw: str) -> bool | None:
    low = (raw or "").lower()
    if '"train_present": true' in low or "'train_present': true" in low:
        return True
    if '"train_present": false' in low or "'train_present': false" in low:
        return False
    return None


def adjudicate_intervals(
    intervals: list[dict],
    *,
    video_path: str,
    fps: float,
    lang: str = "zh",
    model_fn=None,
    max_intervals: int = 3,
) -> dict:
    """对候选列车区间逐个裁决（就地修改 intervals 的 confirmed/model_quote/model/calls）。

    `model_fn(b64: str, prompt: str) -> str` 由调用方注入（含模型路由）；
    为 None 时全部标 unreviewed（诚实降级，任务不失败）。
    返回 `{"calls": int, "notes": list[str]}`。
    """
    notes: list[str] = []
    calls = 0
    targets = intervals[:max_intervals]
    if len(intervals) > max_intervals:
        notes.append(
            f"候选区间 {len(intervals)} 个超过裁决上限 {max_intervals}，"
            f"仅裁决前 {max_intervals} 个，其余按未复核处理")
        for r in intervals[max_intervals:]:
            r["confirmed"] = None
    if model_fn is None:
        notes.append("大模型网关不可用：列车区间未复核，事件仅标注'疑似'")
        return {"calls": 0, "notes": notes}

    for r in targets:
        if r.get("confirmed") is True:
            continue  # 已确认（如测试预置）不重复调用
        frame_idx = r.get("peak_frame_idx")
        if frame_idx is None:
            frame_idx = int(round(r["peak_t"] * fps))
        b64 = _frame_b64(video_path, int(frame_idx))
        if b64 is None:
            r["confirmed"] = None
            notes.append(f"t≈{r['peak_t']}s 峰值帧读取失败——按未确认处理")
            continue
        try:
            res = model_fn(b64, TRAIN_PROMPT)
            calls += 1
            raw = getattr(res, "text", None)
            truncated = bool(getattr(res, "truncated", False))
            if truncated:
                r["confirmed"] = None
                notes.append(f"t≈{r['peak_t']}s 列车确认被截断——按未确认处理（诚实降级）")
                continue
            verdict = _parse_bool(raw or "")
            if verdict is None:
                r["confirmed"] = None
                notes.append(f"t≈{r['peak_t']}s 列车确认返回无法解析——按未确认处理")
                r["model_quote"] = (raw or "")[:200]
                continue
            r["confirmed"] = verdict
            r["model_quote"] = (raw or "")[:300]
        except Exception as exc:  # noqa: BLE001 —— 诚实降级留痕
            r["confirmed"] = None
            notes.append(f"t≈{r['peak_t']}s 列车确认调用失败 {type(exc).__name__}: {exc}")
    return {"calls": calls, "notes": notes}


def summarize(intervals: list[dict], lang: str = "zh") -> str:
    """报告用区间摘要（双语标签）。"""
    from ..i18n import strings as i18n

    if not intervals:
        return i18n.t("zone.train.note_none", lang)
    parts = []
    for r in intervals:
        key = {True: "zone.train.confirmed", False: "zone.train.rejected",
               None: "zone.train.unreviewed"}[r.get("confirmed")]
        label = i18n.t(key, lang)
        parts.append(f"{r['start']}–{r['end']}s（{label}）" if lang == "zh"
                     else f"{r['start']}-{r['end']}s ({label})")
    return "；".join(parts)
