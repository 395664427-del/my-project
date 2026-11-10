"""账本指纹（033 · FR-054/055/056 · T097）。

七项指纹：内容哈希、时基、索引版本、判据版本、模型档位、工具版本、提示词版本。
用途只有一个：**接续前先证明"还是同一段素材、同一套判据"**，不匹配就不许
把旧覆盖/旧结论当成新轮次的既成事实。

判定分两档（与 FR-056 对齐）：

- **失效**（内容哈希、时基、索引、判据、工具）：不得继承，必须重看或重建；
- **降级**（模型档位、提示词）：可以继承，但回答里要标"旧档位/旧表述"。

这里只做**判定**，不做区间级失效；区间失效要等 P3 的时间线/台账投影
（T058）落地，当前调用方按"有失效项就整份不继承"处理——宁可重看，
不可把旧覆盖冒充新覆盖。
"""

from __future__ import annotations

from typing import Any

#: 判据/工具/提示词的版本号。改判据或提示词时必须同步加一，否则指纹不生效。
CRITERIA_VERSION = "033-criteria@1"
TOOLS_VERSION = "033-tools@1"
PROMPT_VERSION = "synthesize@1"

#: 变化后**必须重看**的项。
INVALIDATING = ("index", "criteria", "tools")
#: 变化后**可以继承但需声明**的项。
DEGRADING = ("model", "prompt")


def build(*, video: dict[str, Any], has_index: bool, model: str,
          criteria: str = CRITERIA_VERSION, tools: str = TOOLS_VERSION,
          prompt: str = PROMPT_VERSION) -> dict[str, Any]:
    """按当前素材与运行环境生成七项指纹（缺项如实留空，不编造）。"""
    duration = float(video.get("duration_s") or 0.0)
    fps = float(video.get("fps") or 0.0)
    return {
        "content_sha256": str(video.get("sha256") or ""),
        # 时基用"时长@帧率"表达；整数微秒表的接入在 V25，聊天层只需能发现变化。
        "timebase": f"{duration:.3f}@{fps:.3f}",
        "index": "ready" if has_index else "missing",
        "criteria": str(criteria),
        "model": str(model or ""),
        "tools": str(tools),
        "prompt": str(prompt),
    }


def _result(ok: bool, code: str, invalidated: list[str], degraded: list[str]) -> dict[str, Any]:
    zh = {
        "match": "账本指纹一致，可接续上一轮。",
        "no_fingerprint": "上一轮账本没有指纹，无法校验，按新勘查处理。",
        "content_changed": "视频内容哈希变化，旧账本全部作废。",
        "content_unknown": "视频内容哈希缺失，未能校验是否为同一素材。",
    }.get(code, "")
    if code.startswith("invalidated:"):
        zh = f"账本指纹失效（{code.split(':', 1)[1]}），旧覆盖不得继承。"
    if not zh and code.startswith("degraded:"):
        zh = f"账本指纹降级（{code.split(':', 1)[1]}），可继承但需声明旧档位。"
    en = {
        "match": "Ledger fingerprint matches; the previous round can be resumed.",
        "no_fingerprint": "The previous ledger has no fingerprint; treating this as a new run.",
        "content_changed": "The video content hash changed; the old ledger is void.",
        "content_unknown": "The video content hash is missing; sameness could not be verified.",
    }.get(code, "")
    return {
        "ok": bool(ok), "reason_code": code,
        "invalidated": list(invalidated), "degraded": list(degraded),
        "reason_zh": zh, "reason_en": en,
    }


def compare(prev: dict[str, Any] | None, cur: dict[str, Any]) -> dict[str, Any]:
    """比较上一轮与当前的指纹，返回是否可继承以及原因码。"""
    if not isinstance(prev, dict) or not prev:
        return _result(False, "no_fingerprint", [], [])

    prev_sha = str(prev.get("content_sha256") or "")
    cur_sha = str(cur.get("content_sha256") or "")
    if prev_sha and cur_sha:
        if prev_sha != cur_sha:
            return _result(False, "content_changed", ["content"], [])
    elif not cur_sha:
        # 内容哈希缺失：不能断言"同一素材"，但也没有证据说换了；降级处理，
        # 由回答声明"未能校验"，而不是假装一致。
        return _result(True, "content_unknown", [], ["content"])

    invalidated = [key for key in INVALIDATING if prev.get(key) != cur.get(key)]
    if str(prev.get("timebase") or "") != str(cur.get("timebase") or ""):
        invalidated.append("timebase")
    degraded = [key for key in DEGRADING if prev.get(key) != cur.get(key)]

    if invalidated:
        return _result(False, "invalidated:" + ",".join(sorted(set(invalidated))),
                       invalidated, degraded)
    if degraded:
        return _result(True, "degraded:" + ",".join(sorted(set(degraded))), [], degraded)
    return _result(True, "match", [], [])


__all__ = [
    "CRITERIA_VERSION", "DEGRADING", "INVALIDATING", "PROMPT_VERSION",
    "TOOLS_VERSION", "build", "compare",
]
