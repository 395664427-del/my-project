"""Legacy model Planner retained as an explicit offline-replay library (043 T053).

This module is not a production planning entry.  The only Session-facing factory,
:func:`panoptes.agent.loop.service.build_planner`, fails closed unless its caller
has selected ``offline_replay=True``.  Keeping this single class and its parsers
allows historical plan/cost regression tests without introducing a second Planner,
execution loop or authoritative cost/state writer beside InvestigationSession.

``next_action()`` only proposes a historical contract action; the old replay loop
still applies the transition gates.  Direct unit tests of this library are offline
uses, not permission for production core/API code to import and execute it.
"""

from __future__ import annotations

import json
import re
from typing import Any

from . import cost as cost_mod

from ..tools import registry as tools_registry
from .state import InvestigationState, budget_remaining

#: 模型一次最多能吐多少 token；动作 JSON 很短，给多了纯浪费。
MAX_TOKENS = 400

_OPS_HELP: dict[str, str] = {
    "catalog": 'args: {"span":{"t_start":0,"t_end":600}} —— 读全片目录（零 token）',
    "skim": 'args: {"span":{"t_start":0,"t_end":600},"cue":{"text":"找黑色的包","lang":"zh"},"max_candidates":3} —— 找候选窗口（零 token）',
    "scan": 'args: {"span":{"t_start":0,"t_end":600}} —— 粗看一段（可覆盖全片）',
    "focus": 'args: {"span":{"t_start":10,"t_end":16},"fps":8,"roi":[x,y,w,h],"question":{"text":"他在做什么","lang":"zh"}} —— 高帧率细看短区间',
    "revisit": 'args: {"span":{"t_start":10,"t_end":16},"note":{"text":"复核接触瞬间","lang":"zh"}} —— 回到某段复核',
    "ascend": 'args: {"from_span":{"t_start":10,"t_end":16},"parent_span":{"t_start":0,"t_end":60},"reason_code":"insufficient"} —— 由细回粗',
    "measure": 'args: {"span":{"t_start":10,"t_end":16},"metric":"gap","entities":["car"]} —— 确定性测量',
    "track": 'args: {"span":{"t_start":0,"t_end":60},"entity_id":"ent_1","classes":["person"]} —— 实体轨迹',
    "read_text": 'args: {"span":{"t_start":10,"t_end":16},"frames":[10,12,14]} —— 读画面文字（帧号数组）',
    "answer": 'args: {"decision":"finish"} 或 {"decision":"request_extension","requested":{"tokens":50000,"wall_s":120,"cpu_s":30,"frames":100},"why_zh":"还需补看交接瞬间","why_en":"need the handover moment"} —— 证据够了收尾，或申请扩张',
}


def _system_prompt(lang: str) -> str:
    zh = lang != "en"
    if zh:
        return (
            "你是视频勘查的调度者。你只能输出**一个** JSON 动作，不能输出解释。\n"
            "工作流（按这个顺序推进，不要跳步也不要空转）：\n"
            "1) 先勘查：catalog 或 scan 建立全片印象，回答“这段大概是什么场景、哪里有动静”；\n"
            "2) 围绕问题定位：skim 找候选窗口，或用已有观察判断该看哪一段；\n"
            "3) 粗看→细看：先 scan 看一段，再对可疑处 focus（可提高 fps）；\n"
            "4) 看不清就换看法，不要重复同一种看：放大抠细节、换更高帧率、或 revisit 回看；\n"
            "5) 仍然解释不通就 ascend 退到更粗的一层重新选路；\n"
            "6) 证据够了就 answer，不要为了多看而多看。\n"
            "硬规则：同一区间同一原语不得重复（要复核请把 purpose 设为 verify）；"
            "回答不了就诚实收尾，不要编。\n"
            '输出格式：{"op":"<原语>","args":{...},"why":{"text":"一句话理由","lang":"zh"},'
            '"expect":{"text":"预期看到什么","lang":"zh"},"purpose":"explore"}'
        )
    return (
        "You are the dispatcher of a video investigation. Output exactly ONE JSON action "
        "and nothing else.\n"
        "Principles: coarse before fine; never repeat the same primitive on the same span; "
        "if unclear, switch tools instead of looking again; answer once evidence suffices.\n"
        'Format: {"op":"<primitive>","args":{...},"why":{"text":"one-line reason","lang":"en"},'
        '"expect":{"text":"what you expect","lang":"en"},"purpose":"explore"}'
    )


def _tool_lines(ops: tuple[str, ...], lang: str) -> str:
    lines = []
    for op in ops:
        if op not in _OPS_HELP:
            continue
        status = tools_registry.STATUS.get(op, "missing")
        if status == "missing":
            continue
        lines.append(f"- {op}: {_OPS_HELP[op]}")
    return "\n".join(lines)


def build_prompt(*, question: str, view_text: str, state: InvestigationState,
                 lang: str = "zh", focus_goal: str = "") -> str:
    zh = lang != "en"
    ready = tuple(op for op in state.ops_available()
                  if tools_registry.STATUS.get(op, "missing") != "missing")
    budget = budget_remaining(state.budget)
    left = ", ".join(f"{k}={v}" for k, v in budget.items() if isinstance(v, (int, float)) and v >= 0)
    head = ("可用原语：\n" if zh else "Available primitives:\n") + _tool_lines(ready, lang)
    body = ("\n\n当前账本：\n" if zh else "\n\nCurrent ledger:\n") + view_text
    cov = state.coverage
    gaps = cov.get("unknown") or []
    gap_txt = ""
    if gaps:
        sample = "、".join(f"{float(g['t_start']):.0f}-{float(g['t_end']):.0f}s"
                          for g in gaps[:4])
        gap_txt = (f"\n未看区间（可优先补）：{sample}" if zh
                   else f"\nUnwatched spans (consider covering): {sample}")
    goal = (f"\n本轮子目标：{focus_goal}" if (zh and focus_goal) else
            (f"\nCurrent sub-goal: {focus_goal}" if focus_goal else ""))
    tail = (
        f"{gap_txt}{goal}\n\n剩余预算：{left or '不跟踪'}\n问题：{question}\n只输出 JSON。"
        if zh else
        f"{gap_txt}{goal}\n\nBudget left: {left or 'untracked'}\nQuestion: {question}\nJSON only."
    )
    return head + body + tail


def parse_action(raw: str) -> dict[str, Any] | None:
    """从模型输出里抠出第一个 JSON 对象；失败返回 None（由调用方降级）。"""
    text = str(raw or "").strip()
    if not text:
        return None
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if fenced:
        text = fenced.group(1)
    start = text.find("{")
    while start >= 0:
        depth = 0
        for i in range(start, len(text)):
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start:i + 1])
                    except json.JSONDecodeError:
                        break
        start = text.find("{", start + 1)
    return None


PLAN_RULES_ZH = (
    "你是视频勘查的任务规划者。根据用户目标与视频信息，把任务拆成 **2–5 个可验证的子目标**。"
    "要求：\n"
    "1) 每个子目标是一个能用一次或几次观察回答的具体问题（不要写“分析视频”这种空话）；\n"
    "2) 子目标要覆盖用户问题，从粗到细：先建立场景印象，再验证具体事件，最后核对细节；\n"
    "3) 只写问题，不要写用什么工具（工具由后续步骤决定）。\n"
    '输出 JSON：{"subgoals":[{"question_zh":"...","question_en":"..."}]}，不要输出别的。'
)

REVISE_RULES_ZH = (
    "你是视频勘查的复核者。下面给你：当前子目标、刚刚看到的内容、以及全部子目标。\n"
    "请判断：\n"
    "1) 当前子目标是否已被回答（answered）或被证伪（falsified）；\n"
    "2) 新观察是否暴露了必须补看的内容——如果是，追加 1 个新子目标（不要重复已有的）；\n"
    "3) 是否需要放弃某个已无意义的子目标。\n"
    '输出 JSON：{"status":"answered|falsified|open","add":[{"question_zh":"...","question_en":"..."}],'
    '"drop":[<子目标序号，从1开始>]}，不要输出别的。'
)


def parse_plan(raw: str) -> list[dict[str, str]]:
    """从模型输出里取子目标列表；非法返回空列表（调用方退回单问题模式）。"""
    data = parse_action(raw)
    if not isinstance(data, dict):
        return []
    items = data.get("subgoals") or data.get("sub_goals") or []
    out: list[dict[str, str]] = []
    for item in items[:5]:
        if not isinstance(item, dict):
            continue
        zh = str(item.get("question_zh") or item.get("question") or "").strip()
        en = str(item.get("question_en") or zh).strip()
        if zh:
            out.append({"question_zh": zh, "question_en": en})
    return out


def parse_revision(raw: str) -> dict[str, Any] | None:
    data = parse_action(raw)
    if not isinstance(data, dict):
        return None
    status = str(data.get("status") or "open")
    if status not in ("answered", "falsified", "open"):
        status = "open"
    add = []
    for item in (data.get("add") or [])[:2]:
        if isinstance(item, dict) and str(item.get("question_zh") or "").strip():
            add.append({"question_zh": str(item["question_zh"]).strip(),
                        "question_en": str(item.get("question_en") or item["question_zh"]).strip()})
    drop = [int(x) for x in (data.get("drop") or []) if str(x).isdigit()]
    return {"status": status, "add": add, "drop": drop}


class Planner:
    """Single legacy decision library, callable only in tests/offline replay."""

    def __init__(self, client: Any, model: str, *, lang: str = "zh",
                 timeout_s: float = 45.0) -> None:
        self.client = client
        self.model = str(model or "")
        self.lang = "en" if str(lang).lower().startswith("en") else "zh"
        self.timeout_s = float(timeout_s)
        self.usage: list[dict] = []

    def _record(self, result: Any, role: str) -> None:
        """把一次调用记入 usage（含失败）；未知用量保留 None。"""
        try:
            self.usage.append(cost_mod.entry_from_llm(
                role=role, result=result, model=self.model,
                prompt_version=f"planner.{role}@1"))
        except Exception:  # noqa: BLE001 - 记账失败不应中断决策
            self.usage.append(cost_mod.new_entry(role=role, status="unknown", model=self.model))

    @property
    def available(self) -> bool:
        return bool(self.client and self.model)

    def make_plan(self, *, question: str, view_text: str,
                  duration_s: float) -> list[dict[str, str]]:
        """第一轮：把任务拆成可验证的子目标。失败返回空（退回单问题模式）。"""
        if not self.available:
            return []
        prompt = (f"用户目标：{question}\n视频时长：{duration_s:.0f}s\n\n"
                  f"当前已知（目录/场景）：\n{view_text[:1200]}\n\n{PLAN_RULES_ZH}")
        messages = [{"role": "system", "content": "你只输出 JSON。"},
                    {"role": "user", "content": prompt}]
        try:
            result = self.client.call_text(messages, model=self.model, max_tokens=500,
                                           timeout=self.timeout_s, temperature=0.2)
        except Exception:  # noqa: BLE001
            self.usage.append(cost_mod.new_entry(role="make_plan", status="error",
                                                 model=self.model))
            return []
        self._record(result, "make_plan")
        if not getattr(result, "ok", False):
            return []
        return parse_plan(str(getattr(result, "text", "") or ""))

    def revise(self, *, current: str, observation: str, subgoals: list[str]) -> dict[str, Any] | None:
        """每看到一段就问一次：这个子目标完了没？要不要加/减？"""
        if not self.available:
            return None
        listed = "\n".join(f"{i}. {q}" for i, q in enumerate(subgoals, 1))
        prompt = (f"当前子目标：{current}\n\n刚看到：\n{observation[:1200]}\n\n"
                  f"全部子目标：\n{listed}\n\n{REVISE_RULES_ZH}")
        messages = [{"role": "system", "content": "你只输出 JSON。"},
                    {"role": "user", "content": prompt}]
        try:
            result = self.client.call_text(messages, model=self.model, max_tokens=300,
                                           timeout=self.timeout_s, temperature=0.2)
        except Exception:  # noqa: BLE001
            self.usage.append(cost_mod.new_entry(role="revise", status="error",
                                                 model=self.model))
            return None
        self._record(result, "revise")
        if not getattr(result, "ok", False):
            return None
        return parse_revision(str(getattr(result, "text", "") or ""))

    def next_action(self, *, question: str, view_text: str,
                    state: InvestigationState,
                    focus_goal: str = "") -> dict[str, Any] | None:
        if not self.available:
            return None
        prompt = build_prompt(question=question, view_text=view_text, state=state,
                              lang=self.lang, focus_goal=focus_goal)
        messages = [{"role": "system", "content": _system_prompt(self.lang)},
                    {"role": "user", "content": prompt}]
        try:
            result = self.client.call_text(messages, model=self.model,
                                           max_tokens=MAX_TOKENS,
                                           timeout=self.timeout_s, temperature=0.2)
        except Exception:  # noqa: BLE001 - 决策失败应降级而非中断
            self.usage.append(cost_mod.new_entry(role="next_action", status="error",
                                                 model=self.model))
            return None
        self._record(result, "next_action")
        if not getattr(result, "ok", False):
            return None
        action = parse_action(str(getattr(result, "text", "") or ""))
        if not isinstance(action, dict) or not action.get("op"):
            return None
        action.setdefault("purpose", "explore")
        return action


__all__ = ["MAX_TOKENS", "PLAN_RULES_ZH", "REVISE_RULES_ZH", "Planner", "build_prompt",
           "parse_action", "parse_plan", "parse_revision"]
