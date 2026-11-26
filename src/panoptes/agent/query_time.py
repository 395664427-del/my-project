"""从用户问句里解析「点名的秒数」（纯函数，核心与运行时共用）。

028 补口需要它做一件事：判断本轮**窗口是否已经确定**。点名「第 21 秒」的问题，
窗口已知，再让模型规划"先看哪一段"没有收益，只会多一次模型调用；反过来，
"到底有没有事故"这类开放问题才值得先出计划。

放在独立模块是为了让 `core` 与 `agent_runtime` 用同一份实现，避免两套正则漂移。
"""

from __future__ import annotations

import re

_EXPLICIT_SECONDS_RE = re.compile(
    r"第?\s*(\d{1,2}(?:\.\d+)?)\s*秒|(\d{1,2})\s*[:：]\s*(\d{2})")


def explicit_seconds(text: str) -> list[float]:
    """问句里出现的秒数（按出现顺序、去重）；没有则空列表。"""
    out: list[float] = []
    for match in _EXPLICIT_SECONDS_RE.finditer(str(text or "")):
        try:
            value = (float(match.group(1)) if match.group(1)
                     else float(int(match.group(2)) * 60 + int(match.group(3))))
        except (TypeError, ValueError):
            continue
        if value not in out:
            out.append(value)
    return out
