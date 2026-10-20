"""Opsis P2 阶段内裁决：经 harness 的 ReAct 循环，失败回退确定性规则。

为什么只接 P2：P2 的三选一（升级复核 / 判险情 / 否决）是**有界、可验证**的决策点，
候选证据已在内存里，适合让模型在工具返回的事实上裁决；P0/P3/P4/P5 的决策仍由
确定性规则承担。这个边界如实写在 spec 002 的状态里，不能把"接了一个阶段"说成
"P0–P6 全链路 agent 化"。

关键约束：
- 模型只拿到候选证据摘要，不拿视频、不拿凭证、不拿 DB；
- 允许的裁决集合由 `p2_focus.allowed_decisions` 先算好，模型越界即回退；
- 调用计入 `BudgetLedger`；预算不足时不发起；
- 运行记录写 `agent_run.jsonl`，由平台在任务结束时导入 DB。
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..config import RunConfig
from ..llm.calllog import log_call
from ..llm.credentials import CredentialError, get_gateway, redact
from ..models.budget import BudgetLedger
from ..scenario.schema import ScenarioPack
from ..platform.harness import (HarnessBudget, HarnessRequest, HarnessRuntime,
                                JsonlRunLog, PolicyContext, RunRecord,
                                new_run_id, now_iso)
from ..platform.harness.specs import TOOL_SPECS


@dataclass
class StageDecision:
    """P2 agent 裁决结果；`decisions` 按 candidate_id 索引。"""

    decisions: dict[str, dict] = field(default_factory=dict)
    engine_path: str = "deterministic"
    run_id: str = ""
    error: str = ""
    notes: list[str] = field(default_factory=list)

    def payload(self) -> dict:
        return {
            "decisions": self.decisions,
            "engine_path": self.engine_path,
            "run_id": self.run_id,
            "error": self.error,
        }


@dataclass
class _EngineSettings:
    """引擎侧的最小设置面：不引入 FastAPI 的 PlatformSettings。"""

    agent_runtime: str
    agent_verify_ssl: bool
    agent_concurrency: int
    agent_max_iterations: int
    agent_timeout_s: float


def _settings(cfg: RunConfig) -> _EngineSettings:
    mode = (os.environ.get("PANOPTES_AGENT_RUNTIME", "auto") or "auto").lower()
    verify = (os.environ.get("PANOPTES_AGENT_VERIFY_SSL", "1") or "1").lower()
    return _EngineSettings(
        agent_runtime=mode,
        agent_verify_ssl=verify not in ("0", "false", "no", "off"),
        agent_concurrency=max(1, int(cfg.concurrency or 1)),
        agent_max_iterations=max(2, int(os.environ.get("PANOPTES_AGENT_MAX_ITERATIONS", "4"))),
        agent_timeout_s=max(10.0, float(os.environ.get("PANOPTES_AGENT_TIMEOUT_S", "45"))),
    )


_RUNTIME: HarnessRuntime | None = None


def _runtime(settings: _EngineSettings) -> HarnessRuntime:
    """引擎进程内复用同一个事件循环；不要每次 P2 都重启 Runner。"""
    global _RUNTIME
    if _RUNTIME is None:
        _RUNTIME = HarnessRuntime(settings)
    return _RUNTIME


def _scope() -> tuple[str, str, str]:
    # 平台在子进程 env 里显式注入非敏感的任务归属；本地 CLI 用 engine 作为占位。
    return (
        os.environ.get("PANOPTES_TASK_TENANT_ID", "engine") or "engine",
        os.environ.get("PANOPTES_TASK_USER_ID", "engine") or "engine",
        os.environ.get("PANOPTES_TASK_ID", "") or "",
    )


def _strip_json(text: str) -> dict:
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = raw.split("\n", 1)[-1]
        if raw.rstrip().endswith("```"):
            raw = raw.rstrip()[:-3]
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("模型回答里没有 JSON 对象")
    data = json.loads(raw[start:end + 1])
    if not isinstance(data, dict):
        raise ValueError("模型回答不是 JSON 对象")
    return data


def _normalise(raw: Any) -> dict[str, dict]:
    if isinstance(raw, dict):
        return {str(k): v for k, v in raw.items() if isinstance(v, dict)}
    if isinstance(raw, list):
        out: dict[str, dict] = {}
        for item in raw:
            if isinstance(item, dict) and item.get("candidate_id"):
                out[str(item["candidate_id"])] = item
        return out
    return {}


def _fallback(reason: str, items: list[dict], log: JsonlRunLog | None,
              cfg: RunConfig, run_id: str, *, engine_path: str = "deterministic_fallback",
              model: str = "", started: bool = False) -> StageDecision:
    """未发起或发起失败的 agent 运行：逐候选回退，并把原因写进运行记录。

    `started=True` 表示 harness 已经写过同一个 run_id 的 run_start；此时只补
    run_end（失败原因），不重复 start，避免把已发生的工具轨迹冲掉。
    """
    tenant_id, user_id, task_id = _scope()
    if log is not None:
        try:
            if not started:
                log.start(RunRecord(
                    id=run_id, role="opsis", engine_path=engine_path,
                    tenant_id=tenant_id, user_id=user_id, task_id=task_id,
                    model=model, prompt_version="v-gap", pack=cfg.pack,
                    status="running", started_at=now_iso(), failure_reason=reason,
                ))
            log.finish(run_id, "failed", failure_reason=reason)
        except Exception:
            pass
    decisions = {}
    for item in items:
        decisions[item["candidate_id"]] = {
            "decision": item["default_decision"],
            "reason": item.get("default_reason") or reason,
        }
        if log is not None:
            try:
                log.decision(
                    run_id, stage="P2", subject=item["candidate_id"],
                    decision=item["default_decision"],
                    reason=f"deterministic fallback: {reason}"[:500],
                    triggers=item.get("triggers") or [],
                    from_tier="L2", to_tier=item.get("target_level") or "",
                    evidence={"window": item.get("window"),
                              "confidence": item.get("confidence")},
                )
            except Exception:
                pass
    return StageDecision(decisions=decisions, engine_path=engine_path,
                         run_id=run_id, error=reason)


def decide_p2(items: list[dict], *, cfg: RunConfig, pack: ScenarioPack,
              ledger: BudgetLedger, run_dir: Path | None = None,
              l0_summary: dict | None = None) -> StageDecision:
    """让 Opsis 对全部 P2 候选做一次批量裁决。

    `items` 由 `p2_focus.run` 提供，包含候选证据、触发器、默认裁决与允许集合。
    任何失败都返回 `default_decision`，绝不阻断分析交付。
    """
    if not items:
        return StageDecision(engine_path="deterministic", error="no candidates")
    if (getattr(cfg, "agent_decisions", "auto") or "auto").lower() == "off":
        return StageDecision(engine_path="deterministic", error="disabled")

    log_path = getattr(cfg, "agent_log_path", None)
    log = JsonlRunLog(log_path) if log_path else None
    run_id = new_run_id("opsis-p2")
    tenant_id, user_id, task_id = _scope()

    settings = _settings(cfg)
    if settings.agent_runtime == "off":
        return _fallback("agent runtime disabled", items, log, cfg, run_id)
    runtime = _runtime(settings)
    if not runtime.ensure_sdk():
        return _fallback(f"sdk unavailable: {runtime.import_error}", items, log, cfg, run_id)
    try:
        gateway = get_gateway()
    except CredentialError as exc:
        return _fallback(f"no model credentials: {redact(str(exc))[:160]}",
                         items, log, cfg, run_id)

    if ledger.calls_left < 1 or not ledger.can_afford(calls=1, tokens=1200):
        return _fallback("budget exhausted before P2 decision", items, log, cfg, run_id,
                         model=cfg.fast_model)

    try:
        from openjiuwen.core.foundation.tool.tool import tool
    except Exception as exc:
        return _fallback(f"sdk tool API unavailable: {type(exc).__name__}",
                         items, log, cfg, run_id)

    evidence_payload = {
        "stage": "P2",
        "pack": {"id": pack.id, "version": pack.version},
        "strictness": cfg.strictness,
        "candidates": items,
        "l0": l0_summary or {},
        "rule": (
            "Decide only within each candidate's allowed_decisions. parse_failed, "
            "contact and suspected candidates must be escalated. Overlap is not contact; "
            "L4 measurement is the only way to confirm a collision."
        ),
    }
    policy_payload = {
        "pack": pack.id,
        "version": pack.version,
        "strictness": cfg.strictness,
        "thresholds": pack.thresholds,
        "enabled_types": list(pack.event_types),
    }
    budget_payload = {
        "calls": ledger.calls, "call_budget": ledger.call_budget,
        "input_tokens": ledger.input_tokens, "token_budget": ledger.token_budget,
        "degradation_chain": ["reduce_fps", "grow_window", "drop_continuity"],
    }

    @tool(name="get_p2_evidence", description=TOOL_SPECS["get_p2_evidence"].description)
    def get_p2_evidence() -> str:
        return json.dumps(evidence_payload, ensure_ascii=False)

    @tool(name="get_l0_signals", description=TOOL_SPECS["get_l0_signals"].description)
    def get_l0_signals() -> str:
        return json.dumps({"stage": "P1", "l0": l0_summary or {},
                           "note": "Free signal only; not an event classification."},
                          ensure_ascii=False, default=str)

    @tool(name="get_pack_policy", description=TOOL_SPECS["get_pack_policy"].description)
    def get_pack_policy() -> str:
        return json.dumps(policy_payload, ensure_ascii=False, default=str)

    @tool(name="get_budget_state", description=TOOL_SPECS["get_budget_state"].description)
    def get_budget_state() -> str:
        return json.dumps(budget_payload, ensure_ascii=False, default=str)

    tools = {
        "get_p2_evidence": get_p2_evidence,
        "get_l0_signals": get_l0_signals,
        "get_pack_policy": get_pack_policy,
        "get_budget_state": get_budget_state,
    }
    for name, fn in tools.items():
        fn.card.id = f"panoptes.{run_id}.{name}"

    system_prompt = (
        "You are Opsis, the deep-analysis agent of the Panoptes video-anomaly platform.\n"
        "Your only task is the P2 triage of candidate windows. Call get_p2_evidence first; "
        "you may also call get_l0_signals, get_pack_policy and get_budget_state. Base every decision on the "
        "returned facts and cite the window, confidence or trigger you used.\n"
        "Allowed decisions per candidate are given in allowed_decisions. Never choose a "
        "decision outside that set. A parse failure, a contact claim or a 'suspected' verdict "
        "must be escalated to L4; overlap is not contact and only L4 measurement can confirm "
        "a collision. Do not invent events, measurements or timestamps.\n"
        "Return ONE JSON object and no prose:\n"
        '{"decisions":[{"candidate_id":"c0","decision":"escalate|near_miss|reject",'
        '"reason":"...","evidence":["window=...","confidence=...","trigger=..."]}]}'
    )
    budget = HarnessBudget(
        max_iterations=settings.agent_max_iterations,
        max_tool_calls=6,
        timeout_s=settings.agent_timeout_s,
    )
    req = HarnessRequest(
        role="opsis",
        query=("Review every candidate in get_p2_evidence and return the JSON decisions "
               "object. Call get_p2_evidence before deciding."),
        system_prompt=system_prompt,
        tools=tools,
        policy_context=PolicyContext(
            tenant_id=tenant_id, user_id=user_id, task_id=task_id),
        model=cfg.fast_model,
        resolved=gateway,
        budget=budget,
        run_id=run_id,
        run_log=log,
        task_id=task_id,
        prompt_version="v-gap",
        pack=pack.id,
        agent_name="Opsis P2",
        agent_description="P2 candidate triage over harness tools",
    )
    t0 = time.time()
    result = runtime.run(req)
    elapsed = round(time.time() - t0, 2)

    notes = [f"P2 agent 裁决耗时 {elapsed}s"]
    usage = result.usage or {}
    if result.ok:
        ledger.record_call(int(usage.get("input_tokens") or 0),
                           int(usage.get("output_tokens") or 0))
        if not usage.get("usage_available", False):
            notes.append("模型未返回用量；本次调用已计数但 token 归属不可得（未以 0 冒充）")
    elif result.engine_path == "openjiuwen.ReActAgent":
        # 已经越过 SDK 检查、但运行失败：可能已经产生模型调用。宁可多记 1 次，
        # 也不能让失败路径变成预算暗账；token 仍标记为不可得。
        ledger.record_call(0, 0)
        notes.append("agent 失败前可能已产生模型调用：已计 1 次，token 不可得")
    if not result.ok:
        log_call(cfg.call_log_path, {
            "stage": "P2_AGENT", "model": cfg.fast_model, "prompt_version": "agent-p2",
            "input_tokens": int(usage.get("input_tokens") or 0),
            "output_tokens": int(usage.get("output_tokens") or 0),
            "latency_s": elapsed, "ok": False,
            "error": (result.error or result.reason or "")[:500],
            "parse_failed": False,
            "raw_json": {"engine_path": result.engine_path,
                         "usage_available": usage.get("usage_available", False)},
        })
        return _fallback(f"agent failed: {result.error or result.reason}",
                         items, log, cfg, run_id, engine_path=result.engine_path,
                         model=cfg.fast_model, started=True)
    if not any(step.get("tool") == "get_p2_evidence" for step in result.tool_trace):
        # SC-015：不允许“没调工具却引用候选事实”。
        return _fallback("agent answered without calling get_p2_evidence",
                         items, log, cfg, run_id, engine_path=result.engine_path,
                         model=cfg.fast_model, started=True)

    try:
        data = _strip_json(result.text)
    except (ValueError, json.JSONDecodeError) as exc:
        log_call(cfg.call_log_path, {
            "stage": "P2_AGENT", "model": cfg.fast_model, "prompt_version": "agent-p2",
            "input_tokens": int(usage.get("input_tokens") or 0),
            "output_tokens": int(usage.get("output_tokens") or 0),
            "latency_s": elapsed, "ok": True, "error": "", "parse_failed": True,
            "raw_json": {"engine_path": result.engine_path,
                         "usage_available": usage.get("usage_available", False)},
        })
        return _fallback(f"decision parse failed: {exc}", items, log, cfg, run_id,
                         engine_path=result.engine_path, model=cfg.fast_model,
                         started=True)

    overrides = _normalise(data.get("decisions"))
    valid: dict[str, dict] = {}
    invalid_notes: list[str] = []
    for item in items:
        cid = item["candidate_id"]
        got = overrides.get(cid)
        if not got:
            valid[cid] = {"decision": item["default_decision"],
                          "reason": "agent omitted this candidate; deterministic fallback"}
            note = f"{cid}: omitted by agent"
        elif got.get("decision") not in (item.get("allowed_decisions") or []):
            valid[cid] = {"decision": item["default_decision"],
                          "reason": "agent decision outside allowed set; deterministic fallback"}
            note = f"{cid}: decision {got.get('decision')!r} not allowed"
        elif not str(got.get("reason") or "").strip():
            valid[cid] = {"decision": item["default_decision"],
                          "reason": "agent gave no reason; deterministic fallback"}
            note = f"{cid}: missing reason"
        elif not isinstance(got.get("evidence"), list) or not got["evidence"]:
            valid[cid] = {"decision": item["default_decision"],
                          "reason": "agent gave no evidence; deterministic fallback"}
            note = f"{cid}: missing evidence"
        else:
            valid[cid] = {"decision": got["decision"],
                          "reason": str(got["reason"])[:500],
                          "evidence": [str(x)[:200] for x in got["evidence"]][:6]}
            note = ""
        if note:
            notes.append(note)
            invalid_notes.append(note)
        if log is not None:
            try:
                log.decision(
                    run_id, stage="P2", subject=cid,
                    decision=valid[cid]["decision"],
                    reason=valid[cid]["reason"],
                    triggers=item.get("triggers") or [],
                    from_tier="L2", to_tier=item.get("target_level") or "",
                    evidence={
                        "window": item.get("window"),
                        "confidence": item.get("confidence"),
                        "agent_evidence": valid[cid].get("evidence") or [],
                    },
                )
            except Exception:
                pass
    log_call(cfg.call_log_path, {
        "stage": "P2_AGENT", "model": cfg.fast_model, "prompt_version": "agent-p2",
        "input_tokens": int(usage.get("input_tokens") or 0),
        "output_tokens": int(usage.get("output_tokens") or 0),
        "latency_s": elapsed, "ok": True, "error": "", "parse_failed": False,
        "raw_json": {"engine_path": result.engine_path,
                     "usage_available": usage.get("usage_available", False),
                     "decisions": len(valid)},
    })
    if log is not None:
        try:
            log.step(run_id, kind="decision", name="p2_validate", status="ok",
                     summary=f"{len(valid)} candidates", payload={"notes": notes[:8]})
        except Exception:
            pass
    return StageDecision(decisions=valid, engine_path=result.engine_path,
                         run_id=run_id, notes=notes,
                         error="; ".join(invalid_notes)[:500])
