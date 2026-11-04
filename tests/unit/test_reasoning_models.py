"""T021：推理模型、预算账本与空端口的诚实语义。"""

from __future__ import annotations

import time

import pytest

from panoptes.agent.reasoning.budget import BudgetLedger, ReasoningBudget
from panoptes.agent.reasoning.models import (
    CoverageReport,
    EvidenceSlot,
    ReasoningState,
    Termination,
    localized,
    range_dict,
)
from panoptes.agent.reasoning.ports import NullIndex, NullMemory, NullVision


def test_budget_for_long_video_adds_rounds_but_not_frames() -> None:
    budget = ReasoningBudget()
    short = budget.for_duration(600)
    long = budget.for_duration(3600)
    assert short.rounds == budget.rounds == 3
    assert long.rounds == 4
    assert long.max_frames == budget.max_frames >= 45   # 上限只增不减


def test_ledger_stops_at_first_exhausted_limit() -> None:
    ledger = BudgetLedger(budget=ReasoningBudget(max_frames=2, max_vision_calls=5))
    ledger.start(time.monotonic())
    ledger.record_round()
    assert ledger.can_observe(frames=2, calls=1)
    ledger.record_observe(frames=2, calls=1)
    assert not ledger.can_observe(frames=1, calls=1)
    assert ledger.exhausted(time.monotonic()) == "frames"


def test_state_aggregates_slots_and_serializes_for_trace() -> None:
    state = ReasoningState(
        run_id="run_x", tenant_id="t1", user_id="u1", question="第一次出现？",
        question_type="T2",
        slots=[
            EvidenceSlot(slot_id="slot_time1", type="time",
                         target=localized("时刻", "time"), status="filled",
                         evidence_ids=["obs_abc"]),
            EvidenceSlot(slot_id="slot_event1", type="event",
                         target=localized("事件", "event"), status="open"),
        ],
        coverage=CoverageReport(
            level="A2", scope={"video_ids": ["v1"]},
            scanned_ranges=[range_dict(0, 10)],
            unscanned_ranges=[range_dict(10, 30)],
            sampling={"method": "segment_keyframes_v1", "fps": 1.0, "max_frames": 45},
            index_version="free_segment_v1", sufficient=False,
            notes=localized("未看完整段", "Not fully viewed"), created_at="now"),
        termination=Termination(reason="budget", round=1, note=localized("触顶", "Exhausted")),
    )
    assert state.evidence_ids() == ["obs_abc"]
    assert state.slot_progress() == (1, 2)
    trace = state.as_trace()
    assert trace["question_type"] == "T2"
    assert trace["termination"]["reason"] == "budget"
    assert "created_at" not in trace["slots"][0]
    assert "scope" not in trace["coverage"]


def test_slot_rules_reject_unfilled_filled_slot() -> None:
    with pytest.raises(ValueError):
        EvidenceSlot(slot_id="slot_a", type="event",
                     target=localized("事件", "event"), status="filled")
    with pytest.raises(ValueError):
        EvidenceSlot(slot_id="slot_a", type="event",
                     target=localized("事件", "event"), status="contradicted")


def test_null_ports_state_absence_of_capability() -> None:
    assert NullIndex().index_status(video_id="v1")["status"] == "missing"
    assert NullVision().observe(frames=[], question="").error == "vision_unavailable"
    assert NullMemory().recall(video_id="v1", question="") == []
