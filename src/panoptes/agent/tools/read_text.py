"""`read_text` 原语（033 · T037 · FR-019/020）· 批量窗口 OCR。

三条纪律：

1. **批量不等于整批成败**（FR-020）。每个窗口单独 try/except：一个窗口失败只影响
   它自己，其余结果照常返回——取证循环最怕"一处超时，整批作废"。
2. **不可读要如实说**（FR-019）。三档可读性：`readable`（读出文字且置信度达标）/
   `blurry`（跑了但没读出可辨认文字，或置信度低于门槛）/ `unavailable`（这次根本没
   能跑：没有 OCR 后端、调用异常、返回不可解析）。**`blurry` 不是"没有文字"**：
   没读到文字与画面里没有文字是两件事。
3. **OCR 后端可注入**。既有单帧能力在 `agent/agent_runtime.py` 的 `read_frame_text`
   闭包里（需要视觉档案 + run 目录 + 模型网关），无法直接当纯函数复用，所以本模块
   不复制那段实现，而是接受注入的 `ocr_fn`。没有后端时返回
   `available=False` + 原因，绝不返回空串冒充"画面没字"。

`ocr_fn` 契约（最小）：

```
ocr_fn({"t0": float, "t1": float}) -> dict | str | None
    dict: {"text"/"answer": str, "confidence": float, "readability":
           "readable"|"blurry"|"unavailable", "ok": bool, "error": str}
    str : 直接当文本（置信度未知）
    None: 无法判定（视为 unavailable，不视为"没有文字"）
    抛异常: 该窗口记 unavailable，其余窗口继续
```

返回：

```
{available, method: "ocr.batch.v1", results: [{window:{t0,t1}, text, confidence,
 readability, reason, reason_code, reason_en, method}], counts, text}
```
"""

from __future__ import annotations

from typing import Any, Callable, Mapping, Sequence

#: 方法标识（批量窗口适配层）。
METHOD = "ocr.batch.v1"

READABILITY = ("readable", "blurry", "unavailable")

#: 低于这个置信度的文本只算 `blurry`（读到了但不敢当准话）。
MIN_CONFIDENCE = 0.5

_REASONS: dict[str, tuple[str, str]] = {
    "readable": ("读出了文字（置信度 {confidence:.2f}）",
                 "text was read (confidence {confidence:.2f})"),
    "readable_no_confidence": ("读出了文字（后端未给置信度）",
                               "text was read (the backend reported no confidence)"),
    "no_legible_text": ("OCR 跑了但没有读出可辨认文字：不等于画面里没有文字",
                        "OCR ran but returned no legible text; that does not mean the "
                        "frame contains no text"),
    "low_confidence": ("读到了文字但置信度 {confidence:.2f} < {min_confidence:.2f}：不可当准话",
                       "text was read at confidence {confidence:.2f} < "
                       "{min_confidence:.2f}: not reliable enough"),
    "backend_blurry": ("OCR 后端判定该窗口画面模糊/不可辨认",
                       "the OCR backend judged this window blurry / illegible"),
    "no_ocr_backend": ("没有可用的 OCR 后端（需要注入 ocr_fn 或视觉档案）：本次未读字",
                       "no OCR backend is available (an injected ocr_fn or a vision "
                       "profile is required): nothing was read"),
    "ocr_returned_none": ("OCR 返回 None：无法判定是「没文字」还是「读取失败」",
                          "OCR returned None: cannot tell 'no text' from 'read failed'"),
    "unsupported_ocr_result": ("OCR 返回了不支持的类型（{kind}）：无法解析",
                               "OCR returned an unsupported type ({kind}): cannot parse"),
    "ocr_failed": ("OCR 调用失败（{detail}）：该窗口没有结果，其它窗口不受影响",
                   "the OCR call failed ({detail}): no result for this window; other "
                   "windows are unaffected"),
    "invalid_window": ("窗口格式非法（需要 t0/t1 或 t_start/t_end）：无法 OCR",
                       "invalid window (t0/t1 or t_start/t_end required): cannot OCR"),
    "no_windows": ("没有请求任何窗口", "no windows were requested"),
}


def _reason(code: str, **kwargs: Any) -> tuple[str, str, str]:
    zh_tpl, en_tpl = _REASONS.get(code, ("", ""))
    try:
        return code, zh_tpl.format(**kwargs), en_tpl.format(**kwargs)
    except (KeyError, IndexError, ValueError):
        return code, f"{code}: {zh_tpl}", f"{code}: {en_tpl}"


def _window(value: Any) -> dict[str, float] | None:
    """规范成 `{t0,t1}`；兼容 `{t_start,t_end}` 与嵌套 `{"window": {...}}`。"""
    if value is None:
        return None
    if isinstance(value, Mapping) and isinstance(value.get("window"), Mapping):
        value = value["window"]
    try:
        if isinstance(value, Mapping):
            if not any(k in value for k in ("t0", "t1", "t_start", "t_end")):
                return None
            raw_0 = value.get("t0", value.get("t_start"))
            raw_1 = value.get("t1", value.get("t_end"))
            if raw_0 is None or raw_1 is None:
                return None
            t0, t1 = float(raw_0), float(raw_1)
        else:
            t0, t1 = float(value[0]), float(value[1])
    except (TypeError, ValueError, IndexError, KeyError):
        return None
    if t1 < t0:
        t0, t1 = t1, t0
    return {"t0": round(t0, 6), "t1": round(t1, 6)}


def _result(window: Mapping[str, float] | None, *, readability: str,
            text: str = "", confidence: float | None = None,
            reason_code: str = "", reason_args: Mapping[str, Any] | None = None,
            raw_window: Any = None) -> dict[str, Any]:
    code, zh, en = _reason(reason_code, **(dict(reason_args or {})))
    out_window: Any = (
        dict(window) if window is not None
        else ({"raw": str(raw_window)} if raw_window is not None else None)
    )
    return {
        "window": out_window,
        "text": text,
        "confidence": None if confidence is None else round(float(confidence), 4),
        "readability": readability,
        "reason": zh,
        "reason_en": en,
        "reason_code": code,
        "method": METHOD,
    }


def _as_confidence(value: Any) -> float | None:
    try:
        if value is None:
            return None
        return max(0.0, min(1.0, float(value)))
    except (TypeError, ValueError):
        return None


def _interpret(window: Mapping[str, float], payload: Any, *,
               min_confidence: float) -> dict[str, Any]:
    """把一次 OCR 返回翻成三档可读性（不抛异常）。"""
    if payload is None:
        return _result(window, readability="unavailable",
                       reason_code="ocr_returned_none")
    if isinstance(payload, str):
        text = payload.strip()
        if text:
            return _result(window, readability="readable", text=text,
                           reason_code="readable_no_confidence")
        return _result(window, readability="blurry", reason_code="no_legible_text")
    if not isinstance(payload, Mapping):
        return _result(window, readability="unavailable",
                       reason_code="unsupported_ocr_result",
                       reason_args={"kind": type(payload).__name__})

    if payload.get("ok") is False or payload.get("error"):
        detail = str(payload.get("error") or payload.get("reason") or "unknown")
        return _result(window, readability="unavailable", reason_code="ocr_failed",
                       reason_args={"detail": f"backend:{detail}"[:180]})

    hint = str(payload.get("readability") or "").strip().lower()
    if hint == "unavailable":
        return _result(window, readability="unavailable", reason_code="ocr_failed",
                       reason_args={"detail": "backend:readability=unavailable"})
    text = str(payload.get("text") or payload.get("answer") or "").strip()
    confidence = _as_confidence(payload.get("confidence"))
    if not text:
        return _result(window, readability="blurry", reason_code="no_legible_text")
    if hint == "blurry":
        return _result(window, readability="blurry", text=text,
                       confidence=confidence, reason_code="backend_blurry")
    if confidence is not None and confidence < float(min_confidence):
        return _result(window, readability="blurry", text=text,
                       confidence=confidence, reason_code="low_confidence",
                       reason_args={"confidence": confidence,
                                    "min_confidence": min_confidence})
    if confidence is None:
        return _result(window, readability="readable", text=text,
                       reason_code="readable_no_confidence")
    return _result(window, readability="readable", text=text, confidence=confidence,
                   reason_code="readable", reason_args={"confidence": confidence})


def _resolve_ocr(ocr_fn: Any) -> tuple[Callable[..., Any] | None, str, str, str]:
    """返回 (callable, code, zh, en)。后端不可用时不假装能读。"""
    if ocr_fn is None:
        return None, *_reason("no_ocr_backend")
    available = getattr(ocr_fn, "available", None)
    if available is False:
        detail = str(getattr(ocr_fn, "reason", "") or "")
        code, zh, en = _reason("no_ocr_backend")
        return None, code, (f"{zh}（{detail}）" if detail else zh), (
            f"{en} ({detail})" if detail else en)
    if not callable(ocr_fn):
        code, zh, en = _reason("no_ocr_backend")
        return None, code, f"{zh}（不可调用）", f"{en} (not callable)"
    return ocr_fn, "", "", ""


def read_text_batch(
    windows: Sequence[Any] | None,
    ocr_fn: Any = None,
    *,
    min_confidence: float = MIN_CONFIDENCE,
) -> dict[str, Any]:
    """批量窗口 OCR：单窗失败不影响其它窗（FR-019/020）。

    Args:
        windows: 窗口序列；每项 `{"t0","t1"}` / `{"t_start","t_end"}` /
            `{"window": {...}}` / `(t0, t1)`。
        ocr_fn: 注入的 OCR 后端（见模块文档）；也可传带 `available=False` 的对象。
        min_confidence: 文本置信度门槛；低于它记 `blurry`（读到了但不敢当准话）。

    Returns:
        见模块文档。永远返回 dict，不抛异常。
    """
    items = list(windows or [])
    fn, code, zh, en = _resolve_ocr(ocr_fn)
    results: list[dict[str, Any]] = []
    if not items:
        code, zh, en = _reason("no_windows")
        return {
            "available": fn is not None,
            "method": METHOD,
            "results": [],
            "counts": {level: 0 for level in READABILITY},
            "text": "",
            "reason": zh,
            "reason_en": en,
            "reason_code": code,
            "note_zh": "没有请求任何窗口",
            "note_en": "no windows were requested",
        }

    for raw in items:
        window = _window(raw)
        if window is None:
            results.append(_result(None, readability="unavailable",
                                   reason_code="invalid_window",
                                   raw_window=str(raw)))
            continue
        if fn is None:
            item = _result(window, readability="unavailable",
                           reason_code="no_ocr_backend")
            # 覆盖原因文案：_resolve_ocr 可能带上了后端自述
            item["reason"], item["reason_en"] = zh, en
            results.append(item)
            continue
        try:
            payload = fn(dict(window))
        except Exception as exc:  # noqa: BLE001 - 单窗失败不得影响其它窗
            results.append(_result(
                window, readability="unavailable", reason_code="ocr_failed",
                reason_args={"detail": f"{type(exc).__name__}: {exc}"[:180]}))
            continue
        results.append(_interpret(window, payload, min_confidence=min_confidence))

    counts = {level: 0 for level in READABILITY}
    for item in results:
        counts[str(item["readability"])] = counts.get(str(item["readability"]), 0) + 1
    readable_text = "\n".join(
        f"[{float(item['window']['t0']):.1f}-{float(item['window']['t1']):.1f}s] "
        f"{item['text']}"
        for item in results
        if item["readability"] == "readable" and item["text"]
    )
    available = fn is not None
    if available:
        reason_code, reason_zh, reason_en = "ocr_batch_done", "", ""
        reason_zh = (f"批量 OCR 完成：可读 {counts['readable']} / 模糊 "
                     f"{counts['blurry']} / 不可用 {counts['unavailable']}")
        reason_en = (f"batch OCR done: readable {counts['readable']} / blurry "
                     f"{counts['blurry']} / unavailable {counts['unavailable']}")
    else:
        reason_code, reason_zh, reason_en = code, zh, en
    return {
        "available": available,
        "method": METHOD,
        "results": results,
        "counts": counts,
        "text": readable_text,
        "reason": reason_zh,
        "reason_en": reason_en,
        "reason_code": reason_code,
        "note_zh": "blurry/unavailable 都不等于「画面没有文字」；单窗失败不影响其它窗",
        "note_en": ("blurry/unavailable never mean 'the frame has no text'; one failed "
                    "window does not discard the others"),
    }


__all__ = [
    "METHOD",
    "MIN_CONFIDENCE",
    "READABILITY",
    "read_text_batch",
]
