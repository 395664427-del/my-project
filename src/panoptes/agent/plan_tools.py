"""工具计划（TAO 的 Think）：让模型按"提示词 + 场景 + 复杂度"选工具，而不是写死顺序。

这是平台的根：**用户说什么 + 这是什么场景 + 有多复杂 → 这一轮该用哪些工具、按什么顺序看**。
之前 controller 固定 zoom→dense_frames，等于没有"决策"；这里补上决策层，但保持两条纪律：

1. **模型只提计划，不直接执行**：计划要过白名单与预算校验，非法就回退到启发式；
2. **回退永远可用**：模型不可用/输出不合法时，用确定性规则（运动峰值→放大→逐帧），不空转。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

TOOL_NAMES = ("scan", "zoom", "dense_frames", "motion_map")
MAX_STEPS = 3

_SYSTEM = (
    "You plan how to inspect a surveillance video. Return ONE JSON object:\n"
    '{"complexity":"simple|medium|deep","reason":"<=30 chars",'
    '"steps":[{"tool":"motion_map|zoom|dense_frames|pose","t0":0,"t1":0,"why":"<=20 chars"}]}\n'
    "Rules: at most 3 steps. Use scan first when you do NOT know where/when something happened "
    "(uniform frames across the video). motion_map is free and tells you where motion peaks; "
    "zoom looks at one region closely; dense_frames steps through a short span frame by frame. "
    "Times are seconds from video start. Only output JSON."
)


@dataclass
class ToolPlan:
    complexity: str = "medium"
    reason: str = ""
    steps: list[dict[str, Any]] = field(default_factory=list)
    source: str = "heuristic"        # heuristic | model | fallback

    def as_dict(self) -> dict[str, Any]:
        return {"complexity": self.complexity, "reason": self.reason,
                "steps": self.steps, "source": self.source}


def heuristic_plan(duration: float, *, wants_detail: bool = False) -> ToolPlan:
    """确定性回退：先免费找运动，再放大，再逐帧。"""
    d = max(1.0, float(duration or 1.0))
    steps = [{"tool": "motion_map", "t0": 0.0, "t1": d, "why": "零 token 找运动"}]
    if wants_detail:
        steps.append({"tool": "zoom", "t0": 0.0, "t1": d, "why": "放大细节"})
    else:
        steps.append({"tool": "scan", "t0": 0.0, "t1": d, "why": "粗看全片"})
    steps.append({"tool": "dense_frames", "t0": 0.0, "t1": d, "why": "逐帧复核"})
    return ToolPlan(complexity="medium", reason="按运动峰值启发式", steps=steps, source="heuristic")


def _validate(data: Any, duration: float) -> list[dict[str, Any]]:
    if not isinstance(data, dict):
        return []
    raw = data.get("steps")
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    d = max(1.0, float(duration or 1.0))
    for item in raw[:MAX_STEPS]:
        if not isinstance(item, dict):
            continue
        tool = str(item.get("tool") or "")
        if tool not in TOOL_NAMES:
            continue
        try:
            t0 = max(0.0, min(d, float(item.get("t0") or 0.0)))
            t1 = max(0.0, min(d, float(item.get("t1") or d)))
        except (TypeError, ValueError):
            continue
        if t1 <= t0:
            t0, t1 = 0.0, d
        out.append({"tool": tool, "t0": round(t0, 2), "t1": round(t1, 2),
                    "why": str(item.get("why") or "")[:40]})
    return out


def parse_plan(text: str, duration: float) -> ToolPlan | None:
    """解析模型输出；不合法返回 None（调用方回退启发式）。"""
    body = str(text or "").strip()
    start, end = body.find("{"), body.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(body[start:end + 1])
    except ValueError:
        return None
    steps = _validate(data, duration)
    if not steps:
        return None
    complexity = str(data.get("complexity") or "medium")
    if complexity not in ("simple", "medium", "deep"):
        complexity = "medium"
    return ToolPlan(complexity=complexity, reason=str(data.get("reason") or "")[:60],
                    steps=steps, source="model")


def build_prompt(question: str, *, scene: str, duration: float, detail_wanted: bool,
                 evidence: str = "", memory_note: str = "") -> str:
    extra = ""
    if evidence:
        extra += f"上一轮已经看到的证据（据此调整计划，别重复看）：{evidence[:600]}\n"
    if memory_note:
        extra += f"已有记忆/已看窗口：{memory_note[:300]}\n"
    return (
        f"视频时长 {duration:.1f}s，场景判定：{scene or '未知'}，"
        f"用户是否要求看细节：{'是' if detail_wanted else '否'}。\n"
        f"用户问题：{question[:400]}\n{extra}"
        "请给出这一轮要用的工具与时间范围。"
    )
