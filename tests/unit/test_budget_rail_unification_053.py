"""053 T006 (US1): Budget single-source unification, control-tool exemption & deadlock recovery."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from panoptes.agent import agent_runtime
from panoptes.agent.harness.budget import HarnessBudget
from panoptes.agent.harness.policy import PolicyContext, ToolPolicy
from panoptes.agent.harness.rails import RailTraceEmitter
from panoptes.agent.harness.rails.completion_rail import TaskCompletionRail
from panoptes.agent.harness.registry import REGISTRY
from panoptes.agent.session.budget import BudgetLedger
from panoptes.agent.session.runtime import (
    SessionRuntimeAdapter,
    _budget_allows_model_calls,
    _SessionRoleRegistry,
)

pytestmark = pytest.mark.unit


def test_harness_budget_can_afford_enforces_tool_calls_iterations_and_latch() -> None:
    b_calls = HarnessBudget(max_tool_calls=2, max_iterations=4)
    assert b_calls.can_afford(1) is True
    b_calls.before_tool()
    assert b_calls.can_afford(1) is True
    assert b_calls.can_afford(2) is False
    b_calls.before_tool()
    assert b_calls.can_afford(1) is False

    b_iter = HarnessBudget(max_tool_calls=10, max_iterations=2)
    b_iter.begin_iteration()
    assert b_iter.can_afford(1) is True
    b_iter.begin_iteration()
    assert b_iter.can_afford(1) is False

    b_latch = HarnessBudget(max_tool_calls=10, max_iterations=10)
    b_latch._tool_budget_exhausted = True  # noqa: SLF001
    assert b_latch.can_afford(1) is False


def test_tool_policy_exempts_control_tools_after_budget_exhaustion_and_latches() -> None:
    registry = _SessionRoleRegistry(REGISTRY, include_stop=True, include_recall=True)
    budget = HarnessBudget(max_tool_calls=1, max_iterations=6)
    denied: list[dict] = []
    policy = ToolPolicy(registry, on_denied=denied.append, budget=budget)
    ctx = PolicyContext(tenant_id="t_demo", user_id="u_demo")

    inspect_wrapped = policy.wrap(
        "assistant",
        "inspect_video_window",
        ctx,
        lambda start_s=0.0, end_s=2.0: json.dumps({"ok": True, "window": [start_s, end_s]}),
    )
    stop_wrapped = policy.wrap(
        "assistant",
        "propose_stop",
        ctx,
        lambda stop_reason="goal_closed_low_gain": json.dumps({"status": "partial", "stop_reason": stop_reason}),
    )
    recall_wrapped = policy.wrap(
        "assistant",
        "recall_observation",
        ctx,
        lambda observation_id="o1": json.dumps({"found": True, "observation_id": observation_id}),
    )
    conv_wrapped = policy.wrap(
        "assistant",
        "get_conversation_context",
        ctx,
        lambda: json.dumps({"messages": []}),
    )

    first = json.loads(inspect_wrapped())
    assert first["ok"] is True
    assert budget.tool_calls == 1

    # Next non-exempt tool exhausts budget and sets _tool_budget_exhausted latch
    second = json.loads(inspect_wrapped())
    assert second["error"] == "budget_exceeded"
    assert second["code"] == "budget_exceeded:tool_calls"
    assert getattr(budget, "_tool_budget_exhausted", False) is True
    assert getattr(budget, "_last_budget_exceeded_code", "") == "tool_calls"
    assert len(denied) == 1

    # Control/closure tools MUST still pass after budget exhaustion without incrementing tool_calls
    stop_out = json.loads(stop_wrapped())
    assert stop_out["status"] == "partial"
    recall_out = json.loads(recall_wrapped())
    assert recall_out["found"] is True
    conv_out = json.loads(conv_wrapped())
    assert conv_out == {"messages": []}
    assert budget.tool_calls == 2  # only non-exempt inspect_video_window attempts counted

    # Tenant/role security boundary must remain enforced for exempt tools
    bad_ctx = PolicyContext(tenant_id="", user_id="u_demo")
    bad_stop = policy.wrap("assistant", "propose_stop", bad_ctx, lambda: "{}")
    bad_out = json.loads(bad_stop())
    assert bad_out["error"] == "tool_not_allowed"


def test_completion_rail_releases_stop_when_shared_harness_budget_exhausted() -> None:
    ledger = BudgetLedger("inv_rail_053", limits={"model_calls": 40})
    ws = SimpleNamespace(
        revision=4,
        question_graph=SimpleNamespace(required_open_question_ids=("q_turn_1",)),
        budget_ledger=ledger,
    )
    stop_dec = SimpleNamespace(
        status="unknown",
        reasons=[
            SimpleNamespace(
                code="required_questions_open",
                text=SimpleNamespace(zh="必需子问题未闭合", en="Required subquestions open"),
                evidence_ids=("q_turn_1",),
            )
        ],
    )
    active_budget = HarnessBudget(max_tool_calls=1, max_iterations=6)
    rail = TaskCompletionRail(
        working_set_provider=lambda: ws,
        stop_evaluator=lambda: stop_dec,
        budget_remaining_fn=lambda: bool(
            _budget_allows_model_calls(ledger)
            and _budget_allows_model_calls(ws.budget_ledger)
            and active_budget.can_afford(calls=1)
        ),
        no_progress_fn=lambda: False,
        max_steering_interceptions=3,
        trace_emitter=RailTraceEmitter(),
        lang="en",
    )

    steered: list[str] = []
    ctx = SimpleNamespace(
        ai_message=SimpleNamespace(tool_calls=[]),
        push_steering=lambda msg: steered.append(msg),
    )

    # First stop attempt with budget remaining -> steers once
    asyncio.run(rail.after_model_call(ctx))
    assert len(steered) == 1
    assert rail.last_directive is not None
    assert rail.last_directive["blocked_stop"] is True

    # Simulate ToolPolicy hitting max_tool_calls even though BudgetLedger still shows 40 model calls left
    registry = _SessionRoleRegistry(REGISTRY, include_stop=True, include_recall=True)
    policy = ToolPolicy(registry, budget=active_budget)
    wrapped = policy.wrap("assistant", "inspect_video_window", PolicyContext(tenant_id="t1", user_id="u1"), lambda: "{}")
    wrapped()
    denied = json.loads(wrapped())
    assert denied["error"] == "budget_exceeded"
    assert ledger.can_afford_model_call(1) is True

    # CompletionRail sees active_budget.can_afford(1) == False -> stops blocking (breaks deadlock!)
    asyncio.run(rail.after_model_call(ctx))
    assert len(steered) == 1
    assert rail.last_directive["blocked_stop"] is False


def test_reentry_harness_budget_scales_with_unified_ledger_and_reopen_items() -> None:
    ledger = BudgetLedger("inv_scale_053", limits={"model_calls": 32})
    reopen = (
        {"question_id": "q1", "reason_code": "independent_review_unavailable"},
        {"question_id": "q2", "reason_code": "temporal_gap"},
        {"question_id": "q3", "reason_code": "claim_needs_support"},
    )
    tc = SimpleNamespace(ledger=ledger, reopen_feedback=reopen)
    base_budget = HarnessBudget(
        max_iterations=24,
        max_tool_calls=60,
        max_input_tokens=100000,
        max_output_tokens=10000,
        timeout_s=600.0,
    )
    scaled = agent_runtime._reentry_harness_budget(base_budget, tc)  # noqa: SLF001
    # Previously clamped to 3; now uses remaining ledger budget (32 >= floor 15) and keeps timeout/iterations healthy
    assert scaled.max_tool_calls == 32
    assert scaled.max_iterations == 24
    assert scaled.timeout_s >= 300.0

    # When ledger limit is small (e.g. 4 calls left), grant at least bounded reopen floor (3*3+6=15)
    small_ledger = BudgetLedger("inv_floor_053", limits={"model_calls": 4})
    scaled_floor = agent_runtime._reentry_harness_budget(
        HarnessBudget(max_iterations=10, max_tool_calls=60, timeout_s=100.0),
        SimpleNamespace(ledger=small_ledger, reopen_feedback=reopen),
    )  # noqa: SLF001
    assert scaled_floor.max_tool_calls == 15
    assert scaled_floor.timeout_s == 120.0


def test_session_adapter_seeds_zoom_count_across_reentry() -> None:
    projection = {
        "invocations": {
            "inv_1": {
                "execution_status": "succeeded",
                "finished": {"payload": {"result": {"tool": "zoom", "window": [10.0, 20.0]}}},
            },
            "inv_2": {
                "execution_status": "succeeded",
                "planned": {"payload": {"requested_args": {"tool": "zoom"}}},
                "finished": {"payload": {"result": {"frames": 8}}},
            },
            "inv_3": {
                "execution_status": "failed",
                "planned": {"payload": {"requested_args": {"tool": "zoom"}}},
                "finished": {"payload": {"result": {"tool": "zoom", "error": "timeout"}}},
            },
            "inv_4": {
                "execution_status": "succeeded",
                "finished": {"payload": {"result": {"tool": "overview", "window": [0.0, 60.0]}}},
            },
        }
    }
    assert SessionRuntimeAdapter._seed_zoom_call_count(projection) == 2  # noqa: SLF001


def test_synthesis_trigger_reason_intercepts_budget_deadlock_self_talk() -> None:
    adapter = SessionRuntimeAdapter.__new__(SessionRuntimeAdapter)
    adapter._collect_observations_for_wrapup = lambda: [{"id": "o1", "text": "Observed event @ 10.0-14.0s"}]  # noqa: SLF001
    adapter._active_harness_budget = None  # noqa: SLF001

    deadlock_prose = (
        "#### Final status: the gate cannot be closed in this run\n\n"
        "The steering message says budget remains; the tool backend disagrees.\n"
        "`budget_exceeded:tool_calls` — \"The run budget is exhausted; do not call more tools.\""
    )
    res_deadlock = SimpleNamespace(ok=True, text=deadlock_prose, reason="", error="")
    assert adapter._synthesis_trigger_reason(res_deadlock) == "budget_deadlock_recovery"  # noqa: SLF001

    exhausted = HarnessBudget(max_tool_calls=1)
    exhausted._tool_budget_exhausted = True  # noqa: SLF001
    exhausted._last_budget_exceeded_code = "tool_calls"  # noqa: SLF001
    adapter._active_harness_budget = exhausted  # noqa: SLF001
    res_first_line = SimpleNamespace(
        ok=True,
        text="Budget notice: steering says tools remain at 10.0-14.0s",
        reason="",
        error="",
    )
    assert adapter._synthesis_trigger_reason(res_first_line) == "budget_exceeded:tool_calls"  # noqa: SLF001
