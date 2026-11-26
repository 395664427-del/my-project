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
    "track": "degraded",        # T113 已接 RealPorts；运行时需要检测器
    "measure": "degraded",      # T113 已接 RealPorts（口径 gap_scan）；运行时需要检测器
    "read_text": "degraded",    # T113 已接 RealPorts；运行时需要视觉档案
    "search_speech": "degraded", # 生产目录只读检索已接；需 ready 的完整 ASR 产物
    "revisit": "ready",         # 复用 scan
    "ascend": "ready",          # 纯记账，不产生证据
    "review": "degraded",       # T172 已接 Session 四层复核；运行时需独立复核模型与可读原始证据
    "answer": "ready",
    "trace": "degraded",       # 复合原语：依赖 skim/track/measure/focus 的运行时条件
}

#: 未接线原语的**具体原因**（双语）。缺能力时必须说得出来（宪法 IX 的精神）。
MISSING_REASON: dict[str, tuple[str, str]] = {
    "track": (
        "已接执行路径（tools/track.py，复用 perception/mot）；运行时需要检测权重，"
        "缺权重时返回 unavailable（不等于没有目标）",
        "wired into the loop (tools/track.py over perception/mot); needs detector "
        "weights at runtime and returns unavailable when missing",
    ),
    "measure": (
        "已接执行路径（tools/measure.py，唯一口径 gap_scan）；运行时需要检测权重，"
        "缺权重时返回 unavailable（不等于没有接触）",
        "wired into the loop (tools/measure.py, canonical gap_scan); needs detector "
        "weights at runtime and returns unavailable when missing",
    ),
    "read_text": (
        "已接执行路径（tools/read_text.py）；运行时需要视觉档案，缺档案时返回 unavailable"
        "（不等于画面没有文字）",
        "wired into the loop (tools/read_text.py); needs a vision profile at runtime and "
        "returns unavailable when missing",
    ),
    "search_speech": (
        "已接生产只读目录检索（loop/speech.py）；需先建成 ready 的完整词级 ASR 产物，"
        "未配置目录后端或目录缺失时返回结构化 unavailable，空命中不等于没有相关语音",
        "wired to read-only production catalog search (loop/speech.py); it requires a ready "
        "complete word-timed ASR artifact, returns structured unavailable when the catalog backend "
        "or artifact is missing, and never treats no hit as evidence of absent speech",
    ),
    "review": (
        "已接调查会话四层复核（adjudicate_candidate + verifier_judge）；运行时需要独立"
        "多模态复核模型与可读像素/产物，缺失或同模型同上下文时不得放行正文",
        "wired into InvestigationSession four-layer adjudication; requires an independent "
        "multimodal reviewer model and readable raw evidence at runtime, blocking body eligibility otherwise",
    ),
    "trace": (
        "复合原语（skim→track→measure→focus）；任一步缺依赖会如实标 partial，"
        "不代表目标不存在",
        "composite primitive (skim→track→measure→focus); missing dependencies surface "
        "as partial, never as absence"),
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
            # 未就绪就说明原因：missing 与 degraded 都不能让前端猜（宪法 V/IX）。
            "note": (reason_zh if zh else reason_en) if status != "ready" else "",
        })
    return out


__all__ = ["MISSING_REASON", "STATUS", "describe", "is_ready", "is_registered"]
