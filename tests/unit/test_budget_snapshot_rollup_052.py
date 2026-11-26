"""052 D9: budget_ledger.entries roll-up at the snapshot boundary.

SC-006 metro 1800s regression (2026-11-20): the turn_completed service command
embeds the full ledger snapshot into the 041 trace payload
(``changes.session_service.budget_ledger.entries``); a ~40-min max-effort session
exceeded the generic 256-item array guard, the append failed closed
(``unsafe_trace_payload:array_items``), and the whole turn was lost at wrap-up.

Snapshots now roll the oldest entries into sum-invariant per-kind aggregates and
keep the most recent detail; full per-call fidelity stays in the 041
invocation-finished events (the ledger only consumes them).
"""
from __future__ import annotations

import pytest

from panoptes.agent import run_events
from panoptes.agent.session.budget import DIMENSIONS, BudgetLedger

pytestmark = pytest.mark.unit

_TRACE_PAYLOAD_PATH = {"changes": {"session_service": {"budget_ledger": None}}}


def _usage(**overrides) -> dict:
    values = {
        "model_calls": 1, "input_tokens": 100, "output_tokens": 40,
        "cpu_s": 0.1, "wall_s": 1.0, "decoded_frames": 8, "storage_bytes": 0,
    }
    values.update(overrides)
    payload: dict = {}
    unknown: list[str] = []
    for dimension in DIMENSIONS:
        value = values.get(dimension, 0)
        payload[dimension] = value
        if value is None:
            unknown.append(dimension)
    payload["unknown_dimensions"] = unknown
    return payload


def _event(idx: int, *, kind: str = "direct_model", usage: dict | None = None) -> dict:
    return {
        "schema_version": "panoptes.trace_event@1",
        "event_type": "finished",
        "event_id": f"evt_{idx:06d}",
        "invocation_id": f"call_{idx:06d}",
        "recorded_at": f"2026-11-20T12:{idx // 60:02d}:{idx % 60:02d}Z",
        "payload": {
            "scope": "invocation",
            "actual_cost": {
                "entries": [{
                    "entry_id": f"cost_{idx:06d}",
                    "kind": kind,
                    "capability_id": "vlm.gateway.window",
                    "model_profile_id": "profile_a",
                    "prompt_version": "v1",
                    "usage": usage or _usage(),
                }],
            },
        },
    }


def _ledger_with(n: int, *, kind: str = "direct_model",
                 usage_factory=None) -> BudgetLedger:
    ledger = BudgetLedger("inv_rollup_052", limits={"model_calls": 100000})
    for i in range(n):
        usage = usage_factory(i) if usage_factory else None
        assert ledger.consume_trace_event(_event(i, kind=kind, usage=usage))
    return ledger


def _trace_safe(snapshot: dict) -> None:
    payload = {"changes": {"session_service": {"budget_ledger": snapshot}}}
    run_events._assert_safe_trace_value(payload)  # must not raise


def _used(snapshot: dict) -> dict:
    return {d: snapshot["limits"][d]["used"] for d in DIMENSIONS}


def test_small_ledger_snapshot_keeps_full_entries():
    ledger = _ledger_with(10)
    snap = ledger.snapshot()
    assert len(snap["entries"]) == 10
    assert [e["entry_id"] for e in snap["entries"]] == [f"cost_{i:06d}" for i in range(10)]
    _trace_safe(snap)


def test_large_ledger_snapshot_bounded_and_trace_safe():
    # The exact metro crash shape: >256 entries embedded in a session_service
    # change previously raised unsafe_trace_payload:array_items.
    ledger = _ledger_with(300)
    snap = ledger.snapshot()
    assert len(snap["entries"]) <= 200 + len({e["kind"] for e in ledger.entries})
    _trace_safe(snap)


def test_rollup_is_sum_invariant_across_restore():
    from panoptes.agent.session.service import InvestigationSession

    ledger = _ledger_with(300)
    snap = ledger.snapshot()
    restored = InvestigationSession._restore_ledger(snap)
    assert _used(restored.snapshot()) == _used(snap)
    assert isinstance(_used(snap)["model_calls"], int)
    assert _used(snap)["model_calls"] == 300
    assert _used(snap)["input_tokens"] == 300 * 100
    # Balance conclusions survive the bounded view.
    assert restored.snapshot()["balance_state"] == snap["balance_state"]
    assert restored.can_afford_model_call(1) is True


def test_unknown_in_head_poisons_dimension():
    from panoptes.agent.session.service import InvestigationSession

    def factory(i: int) -> dict:
        return _usage(input_tokens=None) if i == 0 else _usage()

    ledger = _ledger_with(300, usage_factory=factory)
    snap = ledger.snapshot()
    assert _used(snap)["input_tokens"] is None       # full aggregate is poisoned
    rollups = [e for e in snap["entries"] if e["entry_id"].startswith("cost_rollup_")]
    assert rollups and "input_tokens" in rollups[0]["unknown_dimensions"]
    restored = InvestigationSession._restore_ledger(snap)
    assert _used(restored.snapshot())["input_tokens"] is None
    # Known dimensions keep exact sums despite the poisoned one.
    assert _used(snap)["model_calls"] == 300


def test_rollup_deterministic_and_live_dedup_intact():
    ledger = _ledger_with(300)
    first = ledger.snapshot()
    second = ledger.snapshot()
    ids_a = [e["entry_id"] for e in first["entries"] if e["entry_id"].startswith("cost_rollup_")]
    ids_b = [e["entry_id"] for e in second["entries"] if e["entry_id"].startswith("cost_rollup_")]
    assert ids_a == ids_b and ids_a
    # In-memory entries untouched: exact event replay is still detected, not double-counted.
    assert ledger.consume_trace_event(_event(0)) is False


def test_mixed_kinds_roll_up_separately():
    # 交错 kind，保证被折叠的 head（最旧 100 条）同时含两种 kind。
    ledger = BudgetLedger("inv_rollup_052", limits={"model_calls": 100000})
    for i in range(300):
        kind = "direct_model" if i % 2 == 0 else "tool"
        assert ledger.consume_trace_event(_event(i, kind=kind))
    snap = ledger.snapshot()
    rollups = {e["kind"]: e for e in snap["entries"] if e["entry_id"].startswith("cost_rollup_")}
    assert set(rollups) == {"direct_model", "tool"}
    assert rollups["direct_model"]["usage"]["input_tokens"] == 50 * 100
    assert rollups["tool"]["usage"]["input_tokens"] == 50 * 100
    assert rollups["direct_model"]["rolled_up_count"] == 50
    assert rollups["tool"]["rolled_up_count"] == 50
    # 总量与内存全量一致：150/150。
    assert _used(snap)["input_tokens"] == 300 * 100
    _trace_safe(snap)
