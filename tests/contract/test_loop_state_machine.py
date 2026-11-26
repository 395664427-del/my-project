"""032 契约：状态机与 `investigation-state.schema.json` 一致（T029）。

三条线：
1. **每一步都合法**：created → running → 并入观测 → answered，每一步都过 schema；
2. **状态机不被掰弯**：终态不可回退，非法迁移必须抛错；
3. **关键约束在契约层生效**：running 缺免费信号留痕即非法；拒绝要留 rejection_code。
"""

from __future__ import annotations

import pytest

from panoptes.agent.loop import execute as execute_mod
from panoptes.agent.loop import schema as contract
from panoptes.agent.loop import transitions as tr
from panoptes.agent.loop.ports import NullPorts
from panoptes.agent.loop.state import InvestigationState, can_transition

pytestmark = pytest.mark.contract

DURATION = 60.0


def _new() -> InvestigationState:
    return InvestigationState.new(question="有没有值得看的事", lang="zh", video_id="v1",
                                  duration_s=DURATION, fps_measured=10.0)


def test_every_stage_of_the_lifecycle_is_schema_valid() -> None:
    state = _new()
    contract.validate(state.to_dict(), "investigation-state")

    state = state.start(first_op="catalog", coverage_ratio=1.0)
    contract.validate(state.to_dict(), "investigation-state")

    action = {"op": "catalog", "args": {"span": {"t_start": 0.0, "t_end": DURATION}},
              "why": {"text": "先建目录", "lang": "zh"},
              "expect": {"text": "得到目录", "lang": "zh"}, "purpose": "explore"}
    decision = tr.decide(state, action)
    executed = execute_mod.execute(decision.action, decision.state, NullPorts())
    state = execute_mod.merge_observation(decision.state, executed, decision.action)
    contract.validate(state.to_dict(), "investigation-state")

    state = state.transition("answered")
    contract.validate(state.to_dict(), "investigation-state")
    assert state.status == "answered"


def test_running_requires_free_signal_trace() -> None:
    """宪法 II 的机械落法：没有零 token 留痕的 running 状态非法。"""
    data = _new().to_dict()
    data["status"] = "running"
    with pytest.raises(contract.ContractError):
        contract.validate(data, "investigation-state")


def test_start_refuses_zero_coverage_sweep() -> None:
    with pytest.raises(ValueError, match="free_signal_required"):
        _new().start(first_op="catalog", coverage_ratio=0.0)


@pytest.mark.parametrize("current,target", [
    ("answered", "running"), ("failed", "running"), ("cancelled", "running"),
    ("created", "answered"), ("answered", "verifying"),
])
def test_illegal_transitions_are_rejected(current: str, target: str) -> None:
    assert not can_transition(current, target)
    state = InvestigationState({**_new().to_dict(), "status": current})
    with pytest.raises(ValueError, match="illegal_transition"):
        state.transition(target)


@pytest.mark.parametrize("current,target", [
    ("created", "running"), ("running", "verifying"), ("running", "answered"),
    ("running", "awaiting_extension"), ("awaiting_extension", "running"),
])
def test_legal_transitions_are_accepted(current: str, target: str) -> None:
    assert can_transition(current, target)


def test_rejected_action_is_recorded_with_rejection_code() -> None:
    state = _new()
    decision = tr.decide(state, {"op": "focus", "args": {"span": {"t_start": 0.0, "t_end": 3.0}},
                                 "why": {"text": "想看", "lang": "zh"},
                                 "expect": {"text": "看到", "lang": "zh"}})
    assert decision.rejection == "tool_not_allowed"
    step = decision.state.steps[-1]
    assert step["decision"] == "rejected" and step["rejection_code"] == "tool_not_allowed"
    contract.validate(decision.state.to_dict(), "investigation-state")


def test_answer_from_a_real_run_validates() -> None:
    state = _new().start(first_op="catalog", coverage_ratio=1.0)
    action = {"op": "catalog", "args": {"span": {"t_start": 0.0, "t_end": DURATION}},
              "why": {"text": "先建目录", "lang": "zh"},
              "expect": {"text": "得到目录", "lang": "zh"}, "purpose": "explore"}
    decision = tr.decide(state, action)
    state = execute_mod.merge_observation(
        decision.state, execute_mod.execute(decision.action, decision.state, NullPorts()),
        decision.action)
    obs = state.observations[0]
    claim = tr.build_claim(statement_zh="该段取证不可用", statement_en="evidence unavailable",
                           t_start=0.0, t_end=DURATION,
                           evidence=[{"t_start": 0.0, "t_end": DURATION,
                                      "observation_id": obs["observation_id"],
                                      "source": {"kind": "catalog", "ref": "catalog"},
                                      "frame_range": {"start": 0, "end": 0}}],
                           kind="unobserved_candidate", status="unreviewed", confidence="low")
    payload = tr.answer(state, claims=[claim], decision="finish")
    contract.validate(payload, "answer")
