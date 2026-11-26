"""051 L0.2/T021：主循环模型调用入活账本的离线机制测试。

根因（050/validation.md §5、051 spike §2.4）：ReAct 主循环的模型调用非工具
invocation，其实测成本不入 043 BudgetLedger → ledger 墙钟低报（199s/204s/250s
vs 实际 331s/436s/638s），model_calls/tokens 只含工具调用。

修复：主循环成本作为 synthetic 041 invocation-finished 事件（call_mainloop_*，
kind=direct_model）经既有摄入路径入账；仅 usage_available=True 时发射全 7 维
已知 entry（unknown 毒化陷阱：任一 entry 某维 unknown → 聚合 None →
balance_state=unknown → 回退 L0.1、锁死重入）。tokens 不可得不发射、留痕、
余额保持已知（诚实低报，绝不伪造 0）。

全部离线：真实 SQLite + 041 writer + BudgetLedger + StopPolicy，不调模型/网关。
"""
from __future__ import annotations

import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from panoptes.agent import run_events
from panoptes.agent.session.budget import DIMENSIONS, BudgetLedger
from panoptes.agent.session.invocation import (
    ExecutionOutcome,
    PlanRequest,
    ToolDescriptor,
    ToolInvocationWrapper,
)
from panoptes.agent.session.main_loop_accounting import (
    MAIN_LOOP_CAPABILITY_ID,
    build_main_loop_cost_entry,
    emit_main_loop_cost_event,
    main_loop_tokens_available,
)
from panoptes.agent.session.runtime import SessionRuntimeAdapter
from panoptes.agent.session.stop import StopPolicy
from panoptes.platform.db import Database

from tests.unit.session import test_stop_policy as stop_fixtures
from tests.unit.session.test_delivery_fulfillment_051 import _state, _working_set

T = "tenant_051"
U = "user_051"
INV = "inv_051"
TURN = "turn_051_main_loop"
TRACE = "trc_051_main_loop"
RUN = "run_051_main_loop"
CFG = "cfg_051_main_loop"
_LOGGER = "panoptes.agent.session.main_loop_accounting"


def _limits(**changes: float) -> dict[str, float]:
    values = {dimension: 100_000.0 for dimension in DIMENSIONS}
    values.update(changes)
    return values


def _ledger(**changes: float) -> BudgetLedger:
    return BudgetLedger(
        INV, budget_ledger_id="bl_051_main_loop",
        limits=_limits(**changes), as_of="2026-11-20T03:00:00Z",
    )


def _wrapper(db: Database, ledger: BudgetLedger, *, tools: tuple = ()) -> ToolInvocationWrapper:
    return ToolInvocationWrapper(
        db, tenant_id=T, user_id=U, trace_id=TRACE, run_id=RUN, turn_id=TURN,
        investigation_id=INV, tools=tools, config_hash=CFG, ledger=ledger,
    )


def _usage(n_calls: int = 5, *, available: bool = True) -> dict[str, Any]:
    return {
        "input_tokens": 1200,
        "output_tokens": 340,
        "usage_available": available,
        "model_calls": n_calls,
    }


def _emit(wrapper: ToolInvocationWrapper, ledger: BudgetLedger, *,
          revision: int = 1, reentry: int = 0, usage: dict | None = None,
          latency_ms: int = 331_000) -> dict | None:
    return emit_main_loop_cost_event(
        invocations=wrapper, ledger=ledger, working_set_revision=revision,
        question_id="q_root", reentry=reentry,
        usage=_usage() if usage is None else usage,
        latency_ms=latency_ms, model_profile_id="profile_051",
        prompt_version="session.react@1", main_loop_run_id=RUN,
    )


def _tool_cost_event(event_id: str, invocation_id: str, *, wall_s: float = 100.0) -> dict:
    """One known tool-side finished cost, mirroring the L0.1 isolated entries."""
    return {
        "schema_version": "panoptes.trace_event@1",
        "event_id": event_id,
        "invocation_id": invocation_id,
        "event_type": "finished",
        "recorded_at": "2026-11-20T04:00:00Z",
        "payload": {
            "scope": "invocation",
            "actual_cost": {"entries": [{
                "entry_id": f"cost_{invocation_id}",
                "kind": "direct_model",
                "capability_id": "inspect_video_window",
                "model_profile_id": "profile_051",
                "prompt_version": "zoom@1",
                "usage": {
                    "model_calls": 2, "input_tokens": 500, "output_tokens": 60,
                    "cpu_s": 0.4, "wall_s": wall_s, "decoded_frames": 12,
                    "storage_bytes": 0, "unknown_dimensions": [],
                },
            }]},
        },
    }


# --------------------------------------------------------------------- entry


def test_cost_entry_is_fully_known_direct_model() -> None:
    entry = build_main_loop_cost_entry(
        entry_id="cost_mainloop_x_0", model_calls=5,
        input_tokens=1200, output_tokens=340, wall_s=331.0,
        model_profile_id="profile_051", prompt_version="session.react@1",
    )
    assert entry["kind"] == "direct_model"
    assert entry["capability_id"] == MAIN_LOOP_CAPABILITY_ID
    usage = entry["usage"]
    assert usage["unknown_dimensions"] == []
    assert all(usage[dimension] is not None for dimension in DIMENSIONS)
    assert usage["model_calls"] == 5
    assert usage["input_tokens"] == 1200 and usage["output_tokens"] == 340
    assert usage["wall_s"] == 331.0
    # Non-consumed dimensions are explicit known zeros, never unknown.
    assert usage["cpu_s"] == 0 and usage["decoded_frames"] == 0 and usage["storage_bytes"] == 0


@pytest.mark.parametrize("changes", [
    {"model_calls": 0}, {"model_calls": -1}, {"model_calls": True},
    {"input_tokens": -1}, {"output_tokens": None}, {"wall_s": -0.5},
])
def test_builder_refuses_invalid_measurements(changes: dict) -> None:
    kwargs: dict[str, Any] = dict(
        entry_id="cost_mainloop_x_0", model_calls=5,
        input_tokens=1200, output_tokens=340, wall_s=331.0,
    )
    kwargs.update(changes)
    with pytest.raises(ValueError):
        build_main_loop_cost_entry(**kwargs)


@pytest.mark.parametrize("usage,expected", [
    (None, False),
    ({}, False),
    ({"input_tokens": 0, "output_tokens": 0, "usage_available": False}, False),
    ({"input_tokens": 10, "output_tokens": 5}, False),  # no availability flag
    ({"input_tokens": -1, "output_tokens": 5, "usage_available": True}, False),
    ({"input_tokens": True, "output_tokens": 5, "usage_available": True}, False),
    ({"input_tokens": 10, "output_tokens": 5, "usage_available": True}, True),
    ({"input_tokens": 0, "output_tokens": 0, "usage_available": True}, True),
])
def test_tokens_available_gate_is_strict(usage: Any, expected: bool) -> None:
    assert main_loop_tokens_available(usage) is expected


# ------------------------------------------------------------------- ledger


def test_n_main_loop_calls_enter_ledger_and_balance_stays_known(tmp_path: Path) -> None:
    db = Database(tmp_path / "n_calls.db")
    ledger = _ledger()
    wrapper = _wrapper(db, ledger)
    # L0.1 tool-side costs already make every dimension known.
    assert ledger.consume_trace_event(_tool_cost_event("evt_tool_1", "call_tool_1"))
    before = ledger.snapshot()

    finished = _emit(wrapper, ledger, usage=_usage(5), latency_ms=331_000)
    assert finished is not None
    assert ledger.consume_trace_event(finished) is True

    snap = ledger.snapshot()
    assert snap["balance_state"] in {"within_limit", "near_limit"}
    assert snap["limits"]["model_calls"]["used"] == before["limits"]["model_calls"]["used"] + 5
    assert snap["limits"]["wall_s"]["used"] == pytest.approx(100.0 + 331.0)
    assert snap["limits"]["input_tokens"]["used"] == 500 + 1200
    assert snap["limits"]["output_tokens"]["used"] == 60 + 340
    # No dimension may regress to unknown because of the main-loop entry.
    assert all(snap["limits"][dimension]["used"] is not None for dimension in DIMENSIONS)
    entry = snap["entries"][-1]
    assert entry["kind"] == "direct_model"
    assert entry["tool_invocation_id"].startswith("call_mainloop_")
    assert entry["unknown_dimensions"] == []


def test_unavailable_tokens_emit_nothing_and_keep_balance_known(
    tmp_path: Path, caplog: pytest.LogCaptureFixture,
) -> None:
    db = Database(tmp_path / "unavailable.db")
    ledger = _ledger()
    wrapper = _wrapper(db, ledger)
    ledger.consume_trace_event(_tool_cost_event("evt_tool_1", "call_tool_1"))
    before = ledger.snapshot()

    with caplog.at_level(logging.INFO, logger=_LOGGER):
        finished = _emit(
            wrapper, ledger,
            usage={"input_tokens": 0, "output_tokens": 0, "usage_available": False},
        )
    assert finished is None
    after = ledger.snapshot()
    # No fabricated zero-token entry, no unknown poisoning: ledger untouched.
    assert after["entries"] == before["entries"]
    assert after["balance_state"] in {"within_limit", "near_limit"}
    assert after["limits"]["input_tokens"]["used"] == 500
    assert "under-reports" in caplog.text
    # Nothing was appended to the 041 trace either.
    assert run_events.read_trace(db, T, U, TRACE) == []


def test_reentry_entries_accumulate_without_conflict(tmp_path: Path) -> None:
    db = Database(tmp_path / "reentry.db")
    ledger = _ledger()
    wrapper = _wrapper(db, ledger)
    first = _emit(wrapper, ledger, revision=1, reentry=0, latency_ms=331_000)
    second = _emit(wrapper, ledger, revision=2, reentry=1, latency_ms=105_000)
    assert first is not None and second is not None
    assert first["invocation_id"] != second["invocation_id"]
    assert ledger.consume_trace_event(first) is True
    assert ledger.consume_trace_event(second) is True
    snap = ledger.snapshot()
    assert snap["limits"]["model_calls"]["used"] == 10
    assert snap["limits"]["wall_s"]["used"] == pytest.approx(436.0)
    assert snap["limits"]["input_tokens"]["used"] == 2400
    assert snap["balance_state"] in {"within_limit", "near_limit"}


def test_idempotent_replay_does_not_double_count(tmp_path: Path) -> None:
    db = Database(tmp_path / "replay.db")
    ledger = _ledger()
    wrapper = _wrapper(db, ledger)
    first = _emit(wrapper, ledger, revision=1, reentry=0)
    assert first is not None
    assert ledger.consume_trace_event(first) is True
    replay = _emit(wrapper, ledger, revision=1, reentry=0)
    assert replay is not None and replay["event_id"] == first["event_id"]
    assert ledger.consume_trace_event(replay) is False  # exact replay
    snap = ledger.snapshot()
    assert len(snap["entries"]) == 1
    assert snap["limits"]["model_calls"]["used"] == 5


def test_synthetic_chain_satisfies_041_and_does_not_lock_reentry(tmp_path: Path) -> None:
    db = Database(tmp_path / "chain.db")
    ledger = _ledger()
    wrapper = _wrapper(db, ledger)
    finished = _emit(wrapper, ledger, revision=1, reentry=0)
    assert finished is not None
    events = run_events.read_trace(db, T, U, TRACE)
    chain = [event["event_type"] for event in events]
    assert chain == ["planned", "executed", "finished"]
    assert all(event["invocation_id"] == finished["invocation_id"] for event in events)
    assert events[1]["caused_by_event_id"] == events[0]["event_id"]
    assert events[2]["caused_by_event_id"] == events[1]["event_id"]
    assert finished["payload"]["scope"] == "invocation"
    assert finished["payload"]["actual_cost"]["entries"][0]["kind"] == "direct_model"
    projection = run_events.project_trace(events)
    view = projection["invocations"][finished["invocation_id"]]
    assert view["execution_status"] == "succeeded"
    # No turn/run finished was emitted: later tool invocations in the same turn
    # must remain possible (a turn finished would lock reentry transitions).
    assert not projection["turn_status"] and not projection["run_status"]

    def handler(_arguments: dict) -> dict:
        return {"cost_entries": [{
            "entry_id": "cost_followup_tool",
            "kind": "tool", "capability_id": "inspect_video_window",
            "model_profile_id": None, "prompt_version": None,
            "usage": {
                "model_calls": 0, "input_tokens": 0, "output_tokens": 0,
                "cpu_s": 0.1, "wall_s": 2.0, "decoded_frames": 4,
                "storage_bytes": 0, "unknown_dimensions": [],
            },
        }], "result": {"ok": True}}

    tool = ToolDescriptor(
        capability_id="inspect_video_window", capability_version="1.0.0",
        provider_id="builtin.test", provider_version="1.0.0",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        handler=handler,
    )
    followup_wrapper = _wrapper(db, ledger, tools=(tool,))
    planned = followup_wrapper.plan(PlanRequest(
        working_set_revision=2, question_id="q_root",
        capability_id="inspect_video_window", arguments={},
        why={"zh": "重入补证。", "en": "Reentry follow-up evidence."},
        expected_evidence_gain={"zh": "补齐缺口。", "en": "Close the gap."},
        gap_kind="time",
        estimated_usage={**{d: 0 for d in DIMENSIONS}, "unknown_dimensions": []},
        coverage_intent={
            "question_id": "q_root", "partition": "sampled",
            "window": {"t_start": 0.0, "t_end": 1.0,
                       "timebase_id": "tb_cost", "timebase_version": "decoded-v1"},
            "roi": {"kind": "full_frame", "coordinate_space": "not_applicable",
                    "bbox": None, "polygon": None, "frame_width": 1280,
                    "frame_height": 720, "srid": None,
                    "target_entity_ids": [], "target_tracklet_ids": []},
            "modality": "visual", "max_gap_target_s": 1.0,
            "semantic_required": True, "measurement_required": False,
        },
        idempotency_key="followup.tool.0",
    ))
    terminal = followup_wrapper.execute(planned["invocation_id"], current_working_set_revision=2)
    assert terminal["execution_status"] == "succeeded"


def test_main_loop_cost_honestly_exposes_budget_exhaustion(tmp_path: Path) -> None:
    # Accounting must not hide real consumption: a tight model_calls limit is
    # honestly exhausted by the main-loop entry (050 design: 诚实，不是退步).
    db = Database(tmp_path / "exhaust.db")
    ledger = _ledger(model_calls=6)
    wrapper = _wrapper(db, ledger)
    ledger.consume_trace_event(_tool_cost_event("evt_tool_1", "call_tool_1"))  # 2 calls
    finished = _emit(wrapper, ledger, usage=_usage(5))
    assert finished is not None
    assert ledger.consume_trace_event(finished) is True
    snap = ledger.snapshot()
    assert snap["limits"]["model_calls"]["used"] == 7
    assert snap["balance_state"] == "exhausted"
    assert snap["stopped_by_budget"] is True
    assert ledger.can_answer() is False


# ------------------------------------------------------------- runtime hook


def _adapter(wrapper: ToolInvocationWrapper, ledger: BudgetLedger) -> SessionRuntimeAdapter:
    adapter = object.__new__(SessionRuntimeAdapter)
    adapter._runtime_updates = {}
    adapter.invocations = wrapper
    adapter.observations = SimpleNamespace(
        working_set=_working_set(_state()), writer=None, ledger=ledger,
    )
    return adapter


def _result(usage: dict | None, *, latency_ms: int = 331_000) -> SimpleNamespace:
    return SimpleNamespace(usage=usage, latency_ms=latency_ms, run_id=RUN)


def test_runtime_hook_publishes_ledger_update_before_stop(tmp_path: Path) -> None:
    db = Database(tmp_path / "hook.db")
    ledger = _ledger()
    wrapper = _wrapper(db, ledger)
    ledger.consume_trace_event(_tool_cost_event("evt_tool_1", "call_tool_1"))
    adapter = _adapter(wrapper, ledger)

    adapter._account_main_loop_cost(
        _result(_usage(5)), model_profile_id="profile_051",
        prompt_version="session.react@1", reentry=0,
    )
    update = adapter._runtime_updates.get("budget_ledger")
    assert update is not None
    assert update["balance_state"] in {"within_limit", "near_limit"}
    assert update["limits"]["model_calls"]["used"] == 7
    # 053 wall-time dedup: the harness latency (331s) already contains the tool
    # wall (100s), so the main-loop entry records only the exclusive 231s.
    # The ledger total is the honest wall clock (100 + 231 = 331s), not the
    # double-counted 431s.
    assert update["limits"]["wall_s"]["used"] == pytest.approx(331.0)
    # The effective working set the stop policy would read already carries it.
    effective = adapter._effective_working_set()
    assert effective.budget_ledger["limits"]["model_calls"]["used"] == 7
    decision = StopPolicy().evaluate_working_set(effective, evidence_graph=None)
    assert "budget_balance_unknown" not in decision.reason_codes


def test_runtime_hook_unavailable_usage_keeps_legacy_behavior(tmp_path: Path) -> None:
    db = Database(tmp_path / "hook_unavailable.db")
    ledger = _ledger()
    wrapper = _wrapper(db, ledger)
    ledger.consume_trace_event(_tool_cost_event("evt_tool_1", "call_tool_1"))
    adapter = _adapter(wrapper, ledger)
    adapter._account_main_loop_cost(
        _result({"input_tokens": 0, "output_tokens": 0, "usage_available": False}),
    )
    assert "budget_ledger" not in adapter._runtime_updates
    assert ledger.snapshot()["balance_state"] in {"within_limit", "near_limit"}
    assert run_events.read_trace(db, T, U, TRACE) == []


def test_runtime_hook_failure_never_blocks_answer(tmp_path: Path) -> None:
    db = Database(tmp_path / "hook_closed.db")
    ledger = _ledger()
    wrapper = _wrapper(db, ledger)
    ledger.close("partial", at="2026-11-20T05:00:00Z")
    adapter = _adapter(wrapper, ledger)
    # Closed ledger rejects late working-set cost; the hook must swallow it.
    adapter._account_main_loop_cost(_result(_usage(5)))
    assert "budget_ledger" not in adapter._runtime_updates


def test_runtime_hook_without_ledger_is_a_noop() -> None:
    adapter = object.__new__(SessionRuntimeAdapter)
    adapter._runtime_updates = {}
    adapter.invocations = SimpleNamespace(investigation_id=INV)
    adapter.observations = SimpleNamespace(
        working_set=_working_set(_state()), writer=None, ledger=None,
    )
    adapter._account_main_loop_cost(_result(_usage(5)))
    assert adapter._runtime_updates == {}


# --------------------------------------------------------------- stop policy


def test_stop_policy_balance_known_with_main_loop_cost_reentry_unlocks(
    tmp_path: Path,
) -> None:
    db = Database(tmp_path / "stop.db")
    ledger = _ledger()
    wrapper = _wrapper(db, ledger)
    ledger.consume_trace_event(_tool_cost_event("evt_tool_1", "call_tool_1"))
    finished = _emit(wrapper, ledger, usage=_usage(5))
    assert finished is not None and ledger.consume_trace_event(finished) is True

    inputs = stop_fixtures._inputs()
    inputs["budget_ledger"] = ledger.snapshot()
    inputs["evidence_graph"] = stop_fixtures._evidence_graph(
        verifications=stop_fixtures._verification(unsupported_layer="content"))
    inputs["hypothesis_set"] = stop_fixtures._hypothesis_set(
        stop_fixtures._hypothesis(status="active", with_action=True), status="open")
    decision = StopPolicy().evaluate(**inputs)
    # L0.1 unlock preserved with the main-loop cost included: balance known,
    # rejected claim opens a reopen directive, reentry may continue.
    assert "budget_balance_unknown" not in decision.reason_codes
    assert "verification_rejected" in decision.reason_codes
    assert decision.continue_investigation is True


def test_stop_policy_still_fail_closed_on_unknown_balance(tmp_path: Path) -> None:
    # Contrast: the honesty gate is unchanged — an unknown balance still locks.
    db = Database(tmp_path / "stop_unknown.db")
    ledger = _ledger()
    wrapper = _wrapper(db, ledger)
    finished = _emit(wrapper, ledger, usage=_usage(5))
    assert finished is not None and ledger.consume_trace_event(finished) is True
    inputs = stop_fixtures._inputs()
    inputs["budget_ledger"] = {**ledger.snapshot(), "balance_state": "unknown"}
    inputs["evidence_graph"] = stop_fixtures._evidence_graph(
        verifications=stop_fixtures._verification(unsupported_layer="content"))
    inputs["hypothesis_set"] = stop_fixtures._hypothesis_set(
        stop_fixtures._hypothesis(status="active", with_action=True), status="open")
    decision = StopPolicy().evaluate(**inputs)
    assert "budget_balance_unknown" in decision.reason_codes
    assert decision.continue_investigation is False
