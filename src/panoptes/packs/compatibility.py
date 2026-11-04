"""包与平台版本的兼容判定（029 FR-010 / research R8）。

只支持两种表达式，避免引入 `packaging` 依赖：
    ">=0.2.0"           平台 >= 0.2.0
    ">=0.2.0,<1.0.0"    区间

返回结构（PackCompatibility）：status / required / current / 双语原因。
"""

from __future__ import annotations

import re

_SPEC_RE = re.compile(r"^>=(\d+)\.(\d+)\.(\d+)(?:,<(\d+)\.(\d+)\.(\d+))?$")


def parse_version(text: str) -> tuple[int, int, int]:
    parts = str(text).strip().split(".")
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        raise ValueError(f"版本必须是 x.y.z：{text!r}")
    return int(parts[0]), int(parts[1]), int(parts[2])


def parse_spec(spec: str) -> tuple[tuple[int, int, int], tuple[int, int, int] | None]:
    match = _SPEC_RE.match(str(spec or "").strip())
    if not match:
        raise ValueError(f"不支持的版本表达式：{spec!r}（只允许 '>=x.y.z' 或 '>=x.y.z,<a.b.c'）")
    lo = (int(match.group(1)), int(match.group(2)), int(match.group(3)))
    hi = None
    if match.group(4):
        hi = (int(match.group(4)), int(match.group(5)), int(match.group(6)))
    return lo, hi


def check(required: str, current: str) -> dict:
    current_v = parse_version(current)
    if not str(required or "").strip():
        return {
            "status": "undeclared",
            "required": None,
            "current": current,
            "reason_zh": "包未声明 requires_platform，兼容范围未知",
            "reason_en": "Pack does not declare requires_platform; compatibility range is unknown",
        }
    lo, hi = parse_spec(required)
    ok = current_v >= lo and (hi is None or current_v < hi)
    if ok:
        return {
            "status": "compatible",
            "required": required,
            "current": current,
            "reason_zh": f"平台 {current} 满足 {required}",
            "reason_en": f"Platform {current} satisfies {required}",
        }
    return {
        "status": "incompatible",
        "required": required,
        "current": current,
        "reason_zh": f"包要求 {required}，当前平台为 {current}",
        "reason_en": f"Pack requires {required} but platform is {current}",
    }
