"""执行器（032 · T022/T023）。

`execute` 是整个内核**唯一的 I/O 点**：模型决定动作，这里把它变成一次外部调用，
并把结果整理成可以直接落库、可以直接进覆盖账本的观察记录。

三条纪律：

1. **失败即 `degraded`**：端口抛异常、超时、能力缺失，一律转成
   `PortResult.unavailable`，并同时记进 `coverage.failed` —— 不允许"什么都没返回"
   被理解成"什么都没发生"；
2. **契约先行**：动作在执行前先过 `action.schema.json`；不合法的动作直接拒绝，
   不靠下游各自校验；
3. **记账完整**：每次执行都产出四维成本；`budget_left` 必须带出去，模型才能规划。
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from . import schema as contract
from .normalize import normalize_args
from .ports import PortResult, Ports, elapsed_ms
from .state import InvestigationState, budget_remaining


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _obs_id() -> str:
    return f"obs_{uuid.uuid4().hex[:16]}"


@dataclass
class Executed:
    """一次执行的全部产物。`observation` 可直接落 `investigation-state.observations`。"""

    observation: dict[str, Any]
    coverage_delta: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    cost: dict[str, float] = field(default_factory=dict)

    @property
    def failed(self) -> bool:
        return bool(self.observation.get("degraded"))


def normalize_action(action: dict[str, Any]) -> dict[str, Any]:
    """补默认值并过契约。非法动作抛 `ContractError`，由调用方转成拒绝码。"""
    data = dict(action or {})
    data.setdefault("purpose", "explore")
    if not isinstance(data.get("why"), dict):
        text = str(data.get("why") or "").strip() or "(no reason given)"
        lang = str(data.get("lang") or "zh")
        data["why"] = {"text": text, "lang": "en" if lang.startswith("en") else "zh"}
    if not isinstance(data.get("expect"), dict):
        text = str(data.get("expect") or "").strip() or "(no expectation given)"
        data["expect"] = {"text": text, "lang": data["why"]["lang"]}
    data.setdefault("args", {})
    contract.validate(data, "action")
    return data


def _span(args: dict[str, Any], state: InvestigationState) -> dict[str, float]:
    # ascend 的形状是 from_span/parent_span；其它原语是 span（P0-1）。
    span = args.get("span") or args.get("from_span") or {}
    t0 = float(span.get("t_start", 0.0) or 0.0)
    t1 = float(span.get("t_end", state.duration_s) or state.duration_s)
    scope = state.raw.get("scope") or {}
    lo = max(float(scope.get("t_start", 0.0) or 0.0), 0.0)
    hi = min(float(scope.get("t_end", state.duration_s) or state.duration_s), state.duration_s)
    t0, t1 = max(lo, min(t0, hi)), max(lo, min(t1, hi))
    if t1 <= t0:
        t1 = min(hi, t0 + 0.5)
    return {"t_start": round(t0, 6), "t_end": round(t1, 6)}


def _call(ports: Ports, op: str, args: dict[str, Any], span: dict[str, float],
          state: InvestigationState, lang: str) -> PortResult:
    """按原语分发到端口。任何异常都转成 unavailable（不在内核里冒泡）。"""
    started = time.perf_counter()
    try:
        if op == "catalog":
            return ports.catalog(span=span, lang=lang)
        if op == "skim":
            cue = args.get("cue")
            cue_text = str(cue.get("text") or "") if isinstance(cue, dict) else str(cue or "")
            return ports.skim(span=span, cue=cue_text,
                              max_candidates=int(args.get("max_candidates") or 5), lang=lang)
        if op == "scan":
            return ports.scan(span=span, frames=0, fps=0.0, lang=lang)
        if op == "focus":
            return ports.focus(span=span, frames=int(args.get("frames") or 0),
                               fps=float(args.get("fps") or 0.0),
                               roi=args.get("roi"), question=str(args.get("question") or ""),
                               lang=lang)
        if op == "track":
            return ports.track(span=span, entity_id=str(args.get("entity_id") or ""),
                               classes=list(args.get("classes") or []), lang=lang)
        if op == "measure":
            return ports.measure(span=span, metric=str(args.get("metric") or "gap"),
                                 entities=list(args.get("entities") or []), lang=lang)
        if op == "read_text":
            return ports.read_text(span=span, frames=list(args.get("frames") or []),
                                   roi=args.get("roi"), lang=lang)
        if op == "trace":
            from ..tools import trace as trace_tool

            cue = args.get("cue")
            cue_text = str(cue.get("text") or "") if isinstance(cue, dict) else str(cue or "")
            return trace_tool.run_trace(
                ports, span=span, cue=cue_text,
                classes=list(args.get("classes") or []),
                metric=str(args.get("metric") or "gap"),
                entities=list(args.get("entities") or []),
                max_candidates=int(args.get("max_candidates") or 5), lang=lang)
        if op == "search_speech":
            return ports.search_speech(span=span, query=str(args.get("query") or ""),
                                       max_hits=int(args.get("max_hits") or 5), lang=lang)
        if op == "revisit":
            return ports.revisit(span=span, note=str(args.get("note") or ""),
                                 previous_observation_id=str(
                                     args.get("previous_observation_id") or ""), lang=lang)
        if op == "ascend":
            parent = args.get("parent_span") or span
            from_span = args.get("from_span") or span
            return ports.ascend(from_span=from_span,
                                parent_span={"t_start": float(parent.get("t_start", 0.0)),
                                             "t_end": float(parent.get("t_end", state.duration_s))},
                                reason_code=str(args.get("reason_code") or "no_new_evidence"),
                                lang=lang)
        if op == "review":
            return ports.review(finding_id=str(args.get("finding_id") or ""),
                                evidence_ids=list(args.get("evidence_ids") or []),
                                question=str(args.get("question") or ""), lang=lang)
        return PortResult.unavailable(
            "tool_denied", zh=f"未注册的原语 {op}", en=f"unregistered primitive {op}", lang=lang)
    except Exception as exc:  # noqa: BLE001 - 任何端口异常都必须是可归因的失败
        return PortResult.unavailable(
            "model_error" if "timeout" in type(exc).__name__.lower() else "unavailable",
            zh=f"{op} 执行失败：{type(exc).__name__}",
            en=f"{op} failed: {type(exc).__name__}", lang=lang)
    finally:
        _call.last_ms = elapsed_ms(started)  # 便于排查慢原语；不参与状态


def build_observation(*, state: InvestigationState, action: dict[str, Any],
                      span: dict[str, float], result: PortResult,
                      observation_id: str = "") -> dict[str, Any]:
    """把端口结果整理成 `observation.schema.json` 要求的形状。"""
    lang = result.lang or str((state.raw.get("question") or {}).get("lang") or "zh")
    lang = "en" if str(lang).startswith("en") else "zh"
    delta = {
        "inspected": list((result.coverage_delta or {}).get("inspected") or []),
        "measured": list((result.coverage_delta or {}).get("measured") or []),
        "sampled": list((result.coverage_delta or {}).get("sampled") or []),
        "indexed": list((result.coverage_delta or {}).get("indexed") or []),
        "failed": list((result.coverage_delta or {}).get("failed") or []),
    }
    if result.failed and not delta["failed"]:
        # 失败必须自己落一段 failed：否则覆盖账本会把它算成"没看过"，
        # 而"试过但失败"与"没看过"在答案里的含义不同（FR-043）。
        delta["failed"].append({"t_start": span["t_start"], "t_end": span["t_end"],
                                "reason_code": (result.degraded or {}).get("reason_code", "unavailable")})
    fps_hint = float(((state.raw.get("scope") or {}).get("time_base") or {}).get("fps_measured") or 25.0)
    summary = result.summary or (
        (result.degraded or {}).get("message_zh", "") if result.failed else "")
    return {
        "observation_id": observation_id or _obs_id(),
        "investigation_id": state.investigation_id,
        "op": str(action.get("op") or ""),
        "tool": str(action.get("tool") or action.get("op") or ""),
        "span": {"t_start": span["t_start"], "t_end": span["t_end"]},
        "frames": {
            "start": int(round(span["t_start"] * fps_hint)),
            "end": int(round(span["t_end"] * fps_hint)),
            "count": int(result.frames or 0),
            **({"fps": round(float((result.fields or {}).get("fps") or 0.0), 3)}
               if (result.fields or {}).get("fps") else {}),
        },
        "source": {"kind": result.source_kind if result.source_kind in
                   ("vision", "sensor", "measure", "ocr", "speech", "catalog", "retrieval", "artifact")
                   else "vision",
                   "ref": str(result.source_ref or action.get("op") or "")},
        "payload": {
            "summary": {"text": str(summary or ""), "lang": lang},
            "quotes": [{"text": str(q), "lang": lang} for q in (result.quotes or [])][:20],
            "fields": dict(result.fields or {}),
        },
        "cost": {"tokens": int((result.cost or {}).get("tokens") or 0),
                 "wall_ms": float((result.cost or {}).get("wall_ms") or 0.0),
                 "cpu_s": float((result.cost or {}).get("cpu_s") or 0.0),
                 "frames": int((result.cost or {}).get("frames") or result.frames or 0)},
        "budget_left": budget_remaining(state.budget),
        "coverage_delta": delta,
        "purpose": str(action.get("purpose") or "explore"),
        "degraded": (dict(result.degraded) if result.failed else None),
        "ts": _now(),
    }


def execute(action: dict[str, Any], state: InvestigationState, ports: Ports) -> Executed:
    """执行一个已通过契约的动作。**不修改传入状态**，返回观察与成本。"""
    lang = str((state.raw.get("question") or {}).get("lang") or "zh")
    op = str(action.get("op") or "")
    # 轨迹里保留 schema 形态；只有真正下发端口时转成端口形态（P0-1）。
    args = normalize_args(op, action.get("args") or {})
    span = _span(args, state)
    result = _call(ports, op, args, span, state, lang)
    if not result.cost:
        result.cost = {"tokens": 0, "wall_ms": float(getattr(_call, "last_ms", 0.0) or 0.0),
                       "cpu_s": 0.0, "frames": int(result.frames or 0)}
    else:
        result.cost.setdefault("wall_ms", float(getattr(_call, "last_ms", 0.0) or 0.0))
        result.cost.setdefault("tokens", 0)
        result.cost.setdefault("cpu_s", 0.0)
        result.cost.setdefault("frames", int(result.frames or 0))
    observation = build_observation(state=state, action=action, span=span, result=result)
    return Executed(observation=observation,
                    coverage_delta=observation["coverage_delta"],
                    cost=observation["cost"])


def merge_observation(state: InvestigationState, executed: Executed,
                      action: dict[str, Any]) -> InvestigationState:
    """把执行结果并入状态（唯一的写入路径是 `state.add_observation`）。"""
    obs = executed.observation
    span = obs.get("span") or {}
    return state.add_observation(
        obs, delta=executed.coverage_delta, op=str(obs.get("op") or ""),
        purpose=str(obs.get("purpose") or "explore"),
        t_start=float(span.get("t_start") or 0.0), t_end=float(span.get("t_end") or 0.0),
        cost=executed.cost,
        why=action.get("why") if isinstance(action.get("why"), dict) else None,
    )


__all__ = ["Executed", "build_observation", "execute", "merge_observation", "normalize_action"]
