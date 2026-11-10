"""原语注册表（032 · T039）。

**一处声明、三处消费**：角色子集（`roles/catalog`）、执行分发（`loop/execute`）、
能力目录（`capabilities/registry`）都从这张表读，避免"声明了但跑不了"或反过来。

**状态口径（033 T035–T037 核对后的真实含义）**：

- `ready`：从执行路径（`loop/execute` → `loop/adapters.RealPorts`）**真的能调到**；
- `degraded`：能跑，但依赖外部条件（索引/模型/视觉档案）；
- `missing`：执行路径未接，调用会如实返回 `unavailable`。

注意 `degraded` 会被 `loop/planner` 当成"可以派给模型"的原语，而 `describe()` 只为
`missing` 输出原因。所以**"纯适配函数已实现、端口还没接"仍记 `missing`**——
T035–T037 的 `tools/{measure,track,read_text}.py` 正是这个状态：适配与口径已落地、
有单测，但 `loop/adapters.RealPorts.{measure,track,read_text}` 依旧返回
`unavailable`。此时记 `degraded` 会让模型被派去调用必然失败的工具，且让平台 API
把"缺什么"的说明抹掉——那是另一种虚报。

**接线后要改哪里**：`loop/adapters.RealPorts` 三个端口改成调用 `tools/*` 之后，
把这里的 `track` / `measure` / `read_text` 改为 `degraded`（仍受检测器/视觉档案
约束），并同步 `loop/adapters` 里的运行时原因文案与
`tests/integration/test_investigations_api.py::test_capabilities_are_honest`
（它目前把 `measure` 钉在 `missing`）。
"""

from __future__ import annotations

from typing import Any

from . import PRIMITIVES

#: 每个原语当前的真实接线状态。`ready` 表示有实现；`degraded` 表示能跑但依赖
#: 外部条件（索引/模型）；`missing` 表示尚未接线，调用会如实返回 unavailable。
STATUS: dict[str, str] = {
    "catalog": "degraded",      # 依赖分段索引
    "skim": "degraded",         # 依赖检索索引
    "scan": "ready",
    "focus": "ready",
    "track": "missing",         # 适配已落地（tools/track.py），端口未接
    "measure": "missing",       # 适配已落地（tools/measure.py，口径 gap_scan），端口未接
    "read_text": "missing",     # 适配已落地（tools/read_text.py），端口未接
    "search_speech": "missing", # 无音频管线
    "revisit": "ready",         # 复用 scan
    "ascend": "ready",          # 纯记账，不产生证据
    "review": "missing",        # 需要模型
    "answer": "ready",
}

#: 未接线原语的**具体原因**（双语）。缺能力时必须说得出来（宪法 IX 的精神）。
MISSING_REASON: dict[str, tuple[str, str]] = {
    "track": (
        "窗口跟踪适配已实现（tools/track.py，复用 perception/mot），"
        "但未接入勘查循环执行路径；运行时还需要检测器",
        "the window tracking adapter exists (tools/track.py over perception/mot) "
        "but is not wired into the investigation loop, and it needs a detector at runtime",
    ),
    "measure": (
        "窗口测量适配已实现（tools/measure.py，唯一口径 gap_scan），"
        "但未接入勘查循环执行路径",
        "the window measurement adapter exists (tools/measure.py, canonical gap_scan) "
        "but is not wired into the investigation loop",
    ),
    "read_text": (
        "批量 OCR 适配已实现（tools/read_text.py），但未接入勘查循环执行路径；"
        "运行时需要 OCR 后端或视觉档案",
        "the batch OCR adapter exists (tools/read_text.py) but is not wired into the "
        "investigation loop, and it needs an OCR backend or a vision profile at runtime",
    ),
    "search_speech": ("本版本没有音频管线", "no audio pipeline in this version"),
    "review": ("复核员角色尚未接入模型", "the verifier role is not wired to a model"),
}


def is_registered(op: str) -> bool:
    return str(op) in PRIMITIVES


def is_ready(op: str) -> bool:
    return STATUS.get(str(op)) == "ready"


def describe(lang: str = "zh") -> list[dict[str, Any]]:
    """能力目录可消费的清单。health 不撒谎：missing 就是 missing。"""
    zh = lang != "en"
    out: list[dict[str, Any]] = []
    for op in PRIMITIVES:
        status = STATUS.get(op, "missing")
        reason_zh, reason_en = MISSING_REASON.get(op, ("", ""))
        out.append({
            "op": op,
            "status": status,
            "ready": status == "ready",
            "note": (reason_zh if zh else reason_en) if status == "missing" else "",
        })
    return out


__all__ = ["MISSING_REASON", "STATUS", "describe", "is_ready", "is_registered"]
