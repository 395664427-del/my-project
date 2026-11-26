"""动作参数归一化（P0-1）。

**为什么需要**：``action.schema.json`` 是模型侧契约，端口是代码侧契约；两者对
同一个字段的形态约定不同（例如 ``focus.roi`` 在 schema 里是 ``[x,y,w,h]``，
端口要 ``{x,y,w,h}``；``question``/``note``/``query`` 在 schema 里是
``{text,lang}``，端口要字符串）。此前由 ``execute`` 各自 ``str()``/``int()``，
导致**合法动作在适配器里失败**，再被伪装成 ``unavailable``。

本模块是两者之间唯一转换点：只做形态转换，不做语义判断；无法转换时抛
``ContractError``，由 ``decide`` 记为拒绝（可见），而不是执行期异常。
"""

from __future__ import annotations

from typing import Any

from .schema import ContractError


def _fail(op: str, field: str, detail: str) -> None:
    raise ContractError("action", f"{op}.{field}: {detail}", f"args.{field}")


def _text(value: Any, *, op: str, field: str) -> str:
    """``{text, lang}`` 或字符串 → 字符串。"""
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        for key in ("text", "zh", "en"):
            text = value.get(key)
            if isinstance(text, str) and text.strip():
                return text.strip()
        _fail(op, field, "object 缺少 text/zh/en")
    _fail(op, field, f"不支持的形态 {type(value).__name__}")


def _roi(value: Any, *, op: str) -> dict[str, float] | None:
    """``[x,y,w,h]`` / ``{x,y,w,h}`` / ``{x1,y1,x2,y2}`` → ``{x,y,w,h}``。"""
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        if len(value) != 4:
            _fail(op, "roi", "需要 4 个数字")
        try:
            x, y, w, h = (float(v) for v in value)
        except (TypeError, ValueError):
            _fail(op, "roi", "需要 4 个数字")
        return {"x": x, "y": y, "w": w, "h": h}
    if isinstance(value, dict):
        if {"x", "y", "w", "h"} <= set(value):
            return {k: float(value[k]) for k in ("x", "y", "w", "h")}
        if {"x1", "y1", "x2", "y2"} <= set(value):
            x1, y1 = float(value["x1"]), float(value["y1"])
            x2, y2 = float(value["x2"]), float(value["y2"])
            return {"x": min(x1, x2), "y": min(y1, y2),
                    "w": abs(x2 - x1), "h": abs(y2 - y1)}
        _fail(op, "roi", "object 需要 x/y/w/h 或 x1/y1/x2/y2")
    _fail(op, "roi", f"不支持的形态 {type(value).__name__}")


def _frames(value: Any, *, op: str) -> list[int] | None:
    """整数数组 → ``list[int]``；单个整数兼容为单元素数组。"""
    if value is None:
        return None
    if isinstance(value, int) and not isinstance(value, bool):
        return [value]
    if isinstance(value, (list, tuple)):
        try:
            return [int(v) for v in value]
        except (TypeError, ValueError):
            _fail(op, "frames", "需要整数数组")
    _fail(op, "frames", f"不支持的形态 {type(value).__name__}")


#: 需要把 ``{text,lang}`` 归一成字符串的字段。
_TEXT_FIELDS: dict[str, tuple[str, ...]] = {
    "focus": ("question",),
    "search_speech": ("query",),
    "revisit": ("note",),
    "review": ("question",),
}

#: 需要把数组归一成 ``{x,y,w,h}`` 的字段。
_ROI_FIELDS: dict[str, tuple[str, ...]] = {
    "focus": ("roi",),
    "read_text": ("roi",),
}


def normalize_args(op: str, args: Any) -> dict[str, Any]:
    """把 schema 形态的 args 转成端口形态；无法转换抛 ``ContractError``。"""
    data = dict(args or {})
    for field in _TEXT_FIELDS.get(op, ()):
        if field in data:
            data[field] = _text(data[field], op=op, field=field)
    for field in _ROI_FIELDS.get(op, ()):
        if field in data:
            data[field] = _roi(data[field], op=op)
    if op == "read_text" and "frames" in data:
        data["frames"] = _frames(data["frames"], op=op)
    if op == "ascend" and "from_span" in data:
        # 端口与 `_span()` 统一读 `span`；保留原键便于轨迹审计。
        data.setdefault("span", data["from_span"])
    return data


__all__ = ["normalize_args"]
