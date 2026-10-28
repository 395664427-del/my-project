"""从用户指令文本判断报告语言（zh / en）。

规则刻意简单可解释：统计汉字与英文单词，混合文本按“汉字数 × 2 ≥ 英文单词数”
判为中文。它只决定**产物语言**，不翻译、不改写用户指令；无法判断时返回 None，
由调用方回退到请求语言/平台默认。
"""

from __future__ import annotations

import re

_CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
_LATIN_WORD = re.compile(r"[A-Za-z]+")


def detect_language(text: str) -> str | None:
    """返回 "zh" / "en" / None。空文本或纯数字/符号返回 None。"""
    raw = str(text or "").strip()
    if not raw:
        return None
    cjk = len(_CJK.findall(raw))
    words = len(_LATIN_WORD.findall(raw))
    if cjk == 0 and words == 0:
        return None
    if cjk and not words:
        return "zh"
    if words and not cjk:
        return "en"
    return "zh" if cjk * 2 >= words else "en"


def report_language(instruction: str, fallback: str = "zh") -> str:
    """报告语言：指令可判定时以指令为准，否则回退到请求/平台语言。"""
    return detect_language(instruction) or (fallback if fallback in ("zh", "en") else "zh")
