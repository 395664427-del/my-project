"""051 L0.1: per-invocation cost isolation under concurrent tool handlers.

Regression for the morning-run degradation root cause: 049 two-phase parallel runs
each tool handler in its own ``asyncio.to_thread`` worker, but all handlers shared
``scope.cost_entries``. The first ``_session_outcome`` drained everyone's entries,
leaving later invocations an empty list -> a spurious ``kind="tool"`` entry with
``model_calls/input_tokens/output_tokens=None`` -> ``BudgetLedger.balance_state``
"unknown" -> StopPolicy ``budget_balance_unknown`` fail-closed -> reentry locked.

The fix sets a fresh contextvar collector per handler; append (``_record_*``) and
drain (``_session_outcome`` -> ``_take_cost_entries``) both run inside that handler,
so isolation holds for sync and parallel paths. These tests drive the same
``_record_model_call`` / ``_session_outcome`` calls the real handler makes.
"""
from __future__ import annotations

import concurrent.futures
import time
from types import SimpleNamespace

import pytest

from panoptes.agent import agent_runtime
from panoptes.agent.agent_runtime import _COST_COLLECTOR, _Scope
from panoptes.agent.session.budget import DIMENSIONS, BudgetLedger


def _scope() -> _Scope:
    return _Scope(
        db=None, settings=None, tenant_id="t", user_id="u",
        lang="en", context={}, conversation_id="c",
    )


def _result(i: int, j: int) -> SimpleNamespace:
    return SimpleNamespace(
        usage_available=True, attempts=1,
        input_tokens=100 + i, output_tokens=20 + j,
        prompt_tokens=100 + i, completion_tokens=20 + j,
    )


def _charge(scope: _Scope, cap: str, n: int) -> None:
    for j in range(n):
        agent_runtime._record_model_call(
            scope, capability_id=cap, result=_result(0, j),
            cpu_started=time.process_time(), wall_started=time.monotonic(),
            model_profile_id="m", prompt_version="p@1",
        )


def test_fallback_to_scope_without_collector():
    scope = _scope()
    assert _COST_COLLECTOR.get() is None
    _charge(scope, "inspect_video_window", 2)
    assert len(scope.cost_entries) == 2
    taken = agent_runtime._take_cost_entries(scope)
    assert len(taken) == 2 and scope.cost_entries == []


def test_collector_isolates_from_scope():
    scope = _scope()
    collector: list[dict] = []
    token = _COST_COLLECTOR.set(collector)
    try:
        _charge(scope, "inspect_video_window", 3)
        assert scope.cost_entries == []          # nothing leaked to shared scope
        assert len(collector) == 3
        taken = agent_runtime._take_cost_entries(scope)
        assert len(taken) == 3 and collector == []
    finally:
        _COST_COLLECTOR.reset(token)


def test_concurrent_handlers_do_not_steal_costs():
    scope = _scope()
    n_workers, per_worker = 8, 4

    def worker(i: int):
        collector: list[dict] = []
        token = _COST_COLLECTOR.set(collector)
        try:
            cap = f"tool_{i}"
            _charge(scope, cap, per_worker)
            outcome, _code = agent_runtime._session_outcome(
                scope, cap, {"ok": True, "observation": "x"},
                cpu_started=time.process_time(), wall_started=time.monotonic(),
            )
            return i, list(outcome.cost_entries)
        finally:
            _COST_COLLECTOR.reset(token)

    with concurrent.futures.ThreadPoolExecutor(max_workers=n_workers) as pool:
        results = list(pool.map(worker, range(n_workers)))

    assert scope.cost_entries == [], "shared scope must stay empty under isolation"
    for i, entries in results:
        assert len(entries) == per_worker, f"worker {i} lost/gained entries: {len(entries)}"
        assert all(e["capability_id"] == f"tool_{i}" for e in entries), \
            f"worker {i} got foreign cost entries"
        # No spurious unknown-dimension fallback: every entry is a real model call.
        assert all(e["kind"] == "direct_model" for e in entries)
        assert all(e["usage"]["model_calls"] == 1 for e in entries)
        assert all(not e["usage"]["unknown_dimensions"] for e in entries)


def test_isolated_costs_keep_ledger_balance_known():
    """The downstream consequence: correctly attributed costs -> balance known."""
    from datetime import datetime, timezone

    scope = _scope()
    ledger = BudgetLedger(
        "inv_test", budget_ledger_id="bl_test",
        limits={"model_calls": 100.0, "wall_s": 1000.0},
    )

    def worker(i: int):
        collector: list[dict] = []
        token = _COST_COLLECTOR.set(collector)
        try:
            _charge(scope, f"tool_{i}", 3)
            outcome, _code = agent_runtime._session_outcome(
                scope, f"tool_{i}", {"ok": True},
                cpu_started=time.process_time(), wall_started=time.monotonic(),
            )
            return i, list(outcome.cost_entries)
        finally:
            _COST_COLLECTOR.reset(token)

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        batches = list(pool.map(worker, range(6)))
    now = datetime.now(timezone.utc).isoformat()
    for i, batch in batches:
        ledger.consume_trace_event({
            "schema_version": "panoptes.trace_event@1",
            "event_id": f"evt_{i}",
            "invocation_id": f"call_{i}",
            "event_type": "finished",
            "recorded_at": now,
            "payload": {"scope": "invocation", "actual_cost": {"entries": batch}},
        })
    snap = ledger.snapshot()
    assert snap["balance_state"] in {"within_limit", "near_limit"}
    assert snap["limits"]["model_calls"]["used"] == 18
