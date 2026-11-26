"""P0-6：成本账本——每次调用可归因、可对账、未知不写 0。"""

from __future__ import annotations

import json
from pathlib import Path

from panoptes.agent.loop import cost as cost_mod
from panoptes.agent.loop.service import budget_dims
from panoptes.agent.loop.state import InvestigationState
from panoptes.llm.client import LLMResult

EVIDENCE = Path(__file__).resolve().parents[2] / "docs" / "upgrade-v2" / "evidence" / "90s"


def _state() -> InvestigationState:
    return InvestigationState.new(
        question="q", lang="zh", video_id="v1", duration_s=60.0,
        fps_measured=25.0, preset="standard", budget_dims=budget_dims(None, "standard"),
        threshold=0.8,
    )


def test_unknown_usage_is_none_not_zero() -> None:
    entry = cost_mod.new_entry(role="next_action", status="timeout")
    assert entry["input_tokens"] is None and entry["output_tokens"] is None
    summary = cost_mod.totals([entry])
    assert summary["unknown_entries"] == 1
    assert summary["input_tokens"] == 0.0


def test_entry_from_llm_records_success_and_failure() -> None:
    ok = LLMResult(text="{}", latency_s=0.25, input_tokens=120, output_tokens=30,
                   model="m1")
    good = cost_mod.entry_from_llm(role="make_plan", result=ok, prompt_version="p@1")
    assert good["status"] == "ok" and good["input_tokens"] == 120
    assert good["wall_ms"] == 250.0
    bad = LLMResult(text="", latency_s=1.0, input_tokens=0, output_tokens=0,
                    model="m1", error="gateway timeout")
    entry = cost_mod.entry_from_llm(role="next_action", result=bad)
    assert entry["status"] == "timeout" and entry["error_type"]


def test_state_record_cost_charges_budget_and_totals() -> None:
    state = _state()
    entry = cost_mod.new_entry(role="next_action", input_tokens=1000, output_tokens=200,
                               wall_ms=500.0)
    state = state.record_cost(entry)
    assert len(state.cost_entries) == 1
    total = state.cost_total()
    assert total["input_tokens"] == 1000.0
    assert total["output_tokens"] == 200.0
    assert state.budget["dims"]["tokens"]["used"] == 1200.0
    assert state.budget["dims"]["wall_s"]["used"] == 0.5


def test_run_used_equals_sum_of_entries() -> None:
    state = _state()
    for tokens in (100, 250):
        state = state.record_cost(cost_mod.new_entry(
            role="vision", input_tokens=tokens, output_tokens=0))
    assert state.cost_total()["input_tokens"] == sum(e["input_tokens"] for e in state.cost_entries)
    assert state.budget["dims"]["tokens"]["used"] == 350.0


def test_reconcile_with_90s_calls_fixture() -> None:
    """与真实 90 秒运行的 calls.jsonl 对账：57 条、133,777 输入 token。"""
    rows = [json.loads(x) for x in (EVIDENCE / "calls.jsonl").read_text(
        encoding="utf-8").splitlines() if x.strip()]
    entries = [
        cost_mod.new_entry(role="vision", input_tokens=int(r["input_tokens"]),
                           output_tokens=int(r["output_tokens"]),
                           wall_ms=float(r.get("latency_s") or 0) * 1000.0)
        for r in rows
    ]
    summary = cost_mod.reconcile(entries)
    assert summary["entries"] == 57
    assert summary["input_tokens"] == 133_777
    assert summary["output_tokens"] == 3_349
    assert summary["by_role"]["vision"] == 57
