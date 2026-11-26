"""T066 / FR-051：旧观察 + 失败动作不得修订当前目标（机制级合成）。

四条机制级断言（全部走仓库真实函数，不跑模型/视频）：

1. **失败动作没有可修订的观察**：`execute` 把端口失败转成 `degraded` 观察且
   `payload.fields` 为空；按 P0-8 的口径，此时传给 `_revise` 的 observation 必须是
   ``""``，旧观察摘要即使在状态里也不能被借用；
2. **旧窗重看不显式 verify 就拒绝**：`transitions.decide` 对同原语/同区间返回
   `already_looked`（拒绝留痕），只有 `purpose=verify` 的新动作放行；
3. **失败动作不产生新证据/不推进子目标**：覆盖记 `failed`、`check` 仍不足，
   findings / open_questions 不被改写；
4. **没有新证据的 claim 修订不得发布**：`transitions.answer` 拒绝无证据 claim，
   `claims.correction` 拒绝无 `basis_evidence` 的改判。

边界：合成状态与端口桩（`NullPorts`），失败是**注入**的；不代表真实端口的
失败分布，也不验证真实模型规划质量。
"""

from __future__ import annotations

from typing import Any

import pytest

from panoptes.agent.loop import claims as claims_mod
from panoptes.agent.loop import execute as execute_mod
from panoptes.agent.loop import service
from panoptes.agent.loop import transitions as transitions_mod
from panoptes.agent.loop.ports import NullPorts
from panoptes.agent.loop.state import InvestigationState

OLD_SPAN = (10.0, 12.0)
FAILED_SPAN = (20.0, 22.0)
OLD_SUMMARY = "旧观察：目标车辆已经停下"
NEW_SUMMARY = "刚看到：车辆重新起步"


def _pointer(observation_id: str, span: tuple[float, float]) -> dict[str, Any]:
    return {
        "t_start": span[0], "t_end": span[1], "observation_id": observation_id,
        "source": {"kind": "vision", "ref": "focus"},
        "frame_range": {"start": int(span[0] * 10), "end": int(span[1] * 10)},
    }


def _old_observation() -> dict[str, Any]:
    return {
        "observation_id": "obs_old",
        "op": "focus", "tool": "focus",
        "span": {"t_start": OLD_SPAN[0], "t_end": OLD_SPAN[1]},
        "frames": {"start": 100, "end": 120, "count": 20},
        "source": {"kind": "vision", "ref": "focus"},
        "payload": {
            "summary": {"text": OLD_SUMMARY, "lang": "zh"},
            "quotes": [],
            # 旧观察是"解释过的"，所以它是可修订的旧证据——恰恰不能被失败动作借用。
            "fields": {"interpreted": True, "summary_zh": OLD_SUMMARY},
        },
        "cost": {"tokens": 0, "wall_ms": 10.0, "cpu_s": 1.0, "frames": 20},
        "budget_left": {},
        "coverage_delta": {},
        "purpose": "explore",
        "degraded": None,
        "ts": "2026-11-10T00:00:00Z",
    }


def _state_with_old_observation() -> InvestigationState:
    state = InvestigationState.new(
        question="车辆是否停下后又起步", video_id="v1", duration_s=60.0,
    )
    state = state.evolve(
        open_questions=[InvestigationState.sub_question(
            "车辆是否停下", "Did the car stop?")])
    state = state.start()
    return state.add_observation(
        _old_observation(),
        delta={"inspected": [{"t_start": OLD_SPAN[0], "t_end": OLD_SPAN[1],
                              "precision": "coarse"}]},
        op="focus", purpose="explore", t_start=OLD_SPAN[0], t_end=OLD_SPAN[1],
        cost={"tokens": 0, "wall_ms": 10.0, "cpu_s": 1.0, "frames": 20},
    )


def _focus_action(span: tuple[float, float], *, purpose: str = "explore") -> dict[str, Any]:
    return {
        "op": "focus",
        "args": {"span": {"t_start": span[0], "t_end": span[1]},
                 "frames": 8, "fps": 4.0},
        "why": {"text": "回到旧窗口确认当前目标", "lang": "zh"},
        "expect": {"text": "看到车辆当前状态", "lang": "zh"},
        "purpose": purpose,
    }


class _RecordingPlanner:
    """记录 revise 收到的观察；默认不返回修订（合规的"没有当前观察就不改"）。"""

    def __init__(self, result: dict[str, Any] | None = None) -> None:
        self.result = result
        self.calls: list[dict[str, Any]] = []

    def revise(self, *, current: str, observation: str, subgoals: list[str]):
        self.calls.append({"current": current, "observation": observation,
                           "subgoals": list(subgoals)})
        return self.result


def _run_failed_action(state: InvestigationState, span: tuple[float, float],
                       *, purpose: str = "explore") -> tuple[InvestigationState, dict[str, Any]]:
    action = transitions_mod.contract_normalize(_focus_action(span, purpose=purpose))
    executed = execute_mod.execute(action, state, NullPorts())
    assert executed.failed is True, "NullPorts 必须把失败标成 degraded"
    merged = execute_mod.merge_observation(state, executed, action)
    return merged, executed.observation


# ---------------------------------------------------------------------------
# 1. 失败动作没有可修订的观察：旧观察不得被借用
# ---------------------------------------------------------------------------
def test_failed_action_yields_no_revisable_observation() -> None:
    state = _state_with_old_observation()
    merged, observation = _run_failed_action(state, FAILED_SPAN)

    assert observation["degraded"] is not None
    assert observation["payload"]["fields"] == {}
    assert observation["payload"]["summary"]["text"] != ""
    # 与 service.py 的 P0-8 口径一致：失败/非解释性动作不产生 revise observation。
    revise_observation = (
        "" if observation.get("degraded")
        else str((observation["payload"].get("fields") or {}).get("summary_zh") or ""))
    assert revise_observation == ""
    assert OLD_SUMMARY not in revise_observation

    planner = _RecordingPlanner(result=None)
    target = merged.raw["open_questions"][0]
    out = service._revise(merged, planner, target, observation=revise_observation)

    # 复核器确实被调用，但拿到的是空观察——不是旧观察，也不是失败摘要。
    assert len(planner.calls) == 1
    assert planner.calls[0]["observation"] == ""
    assert OLD_SUMMARY not in planner.calls[0]["observation"]
    assert [q["status"] for q in out.raw["open_questions"]] == ["open"]
    assert out.findings == []
    # revise 本身不产生观察。
    assert len(out.observations) == len(merged.observations)


def test_revise_with_current_observation_can_update_the_goal() -> None:
    """正样本：**本次**动作的观察可以修订子目标（证明绑定机制不是一律拒绝）。"""
    state = _state_with_old_observation()
    planner = _RecordingPlanner(result={"status": "answered", "add": [], "drop": []})
    target = state.raw["open_questions"][0]
    out = service._revise(state, planner, target, observation=NEW_SUMMARY)
    assert planner.calls[0]["observation"] == NEW_SUMMARY
    assert [q["status"] for q in out.raw["open_questions"]] == ["answered"]


# ---------------------------------------------------------------------------
# 2. 旧窗重看不显式 verify 就拒绝
# ---------------------------------------------------------------------------
def test_stale_relook_without_verify_is_rejected() -> None:
    state = _state_with_old_observation()
    decision = transitions_mod.decide(state, _focus_action(OLD_SPAN))
    assert decision.accepted is False
    assert decision.rejection == "already_looked"
    assert decision.action is None
    assert "已经用 focus 看过" in decision.detail_zh
    assert decision.detail_en
    # 拒绝也进轨迹：可复盘"为什么没有改"。
    assert decision.state.steps[-1]["decision"] == "rejected"
    assert decision.state.steps[-1]["rejection_code"] == "already_looked"
    # 旧足迹/旧观察不被失败动作或重看动作改写。
    assert decision.state.visited == state.visited
    assert decision.state.observations == state.observations
    assert decision.state.findings == []


def test_stale_relook_as_verify_is_accepted_but_still_produces_no_evidence() -> None:
    state = _state_with_old_observation()
    decision = transitions_mod.decide(
        state, _focus_action(OLD_SPAN, purpose="verify"))
    assert decision.accepted is True
    assert decision.action["purpose"] == "verify"

    merged, observation = _run_failed_action(decision.state, OLD_SPAN, purpose="verify")
    assert observation["degraded"] is not None
    # 失败动作：覆盖记 failed（含历史），但不产生 findings / 不推进目标。
    assert merged.coverage["failed_history"], "失败必须留 failed 记录"
    assert merged.findings == []
    assert [q["status"] for q in merged.raw["open_questions"]] == ["open"]
    assert transitions_mod.check(merged)["verdict"] == "insufficient"
    # 失败观察不是"解释过的观察"，不能被当作修订依据（P0-8）。
    assert merged.observations[-1]["degraded"] is not None
    assert merged.observations[-1]["payload"]["fields"] == {}
    assert service._interpreted(merged) == [
        item for item in merged.observations if not item.get("degraded")
        and (item.get("payload") or {}).get("fields", {}).get("interpreted")]


def test_failed_action_does_not_rewrite_findings_or_goal() -> None:
    state = _state_with_old_observation()
    before = state.to_dict()
    merged, _observation = _run_failed_action(state, FAILED_SPAN)
    assert merged.findings == before["findings"] == []
    assert merged.raw["open_questions"] == before["open_questions"]
    assert merged.raw["falsified"] == before["falsified"] == []
    # 旧观察原样保留（append-only），失败动作只追加自己的观察/足迹。
    assert merged.observations[0] == state.observations[0]
    assert merged.observations[0]["observation_id"] == "obs_old"
    assert merged.observations[0]["span"] == {"t_start": OLD_SPAN[0],
                                              "t_end": OLD_SPAN[1]}
    assert merged.observations[0]["payload"]["fields"]["summary_zh"] == OLD_SUMMARY
    assert len(merged.observations) == len(state.observations) + 1
    assert transitions_mod.check(merged)["verdict"] != "sufficient"


# ---------------------------------------------------------------------------
# 3. 没有新证据的 claim 修订不得发布
# ---------------------------------------------------------------------------
def _running_state_for_answer() -> InvestigationState:
    state = InvestigationState.new(
        question="车辆是否停下", video_id="v1", duration_s=60.0,
    ).start()
    return state.add_observation(
        _old_observation(),
        delta={"inspected": [{"t_start": OLD_SPAN[0], "t_end": OLD_SPAN[1],
                              "precision": "coarse"}]},
        op="focus", purpose="explore", t_start=OLD_SPAN[0], t_end=OLD_SPAN[1],
        cost={"tokens": 0, "wall_ms": 10.0, "cpu_s": 1.0, "frames": 20},
    )


def test_claim_revision_without_new_evidence_is_refused() -> None:
    state = _running_state_for_answer()
    old = transitions_mod.build_claim(
        statement_zh="车辆已经停下", statement_en="The vehicle stopped",
        t_start=OLD_SPAN[0], t_end=OLD_SPAN[1],
        evidence=[_pointer("obs_old", OLD_SPAN)],
    )
    # 失败动作没有新证据：旧 claim 的修订只能带空证据（借用旧证据不算"当前观察"）。
    revised = claims_mod.revise(
        old, statement_zh="车辆重新起步", statement_en="The vehicle moved again",
        t_start=FAILED_SPAN[0], t_end=FAILED_SPAN[1], evidence=[],
    )
    assert revised["claim"]["evidence"] == []
    with pytest.raises(ValueError) as excinfo:
        transitions_mod.answer(state, claims=[revised["claim"]], decision="finish")
    assert "evidence_required" in str(excinfo.value)

    # 改判（correction）必须有 basis_evidence，否则拒绝——失败的旧观察不是依据。
    with pytest.raises(claims_mod.ClaimError) as excinfo2:
        claims_mod.correction(
            old, revised["claim"], reason_zh="按失败动作改判",
            reason_en="revise from a failed action", basis_evidence=[])
    assert "basis_evidence" in str(excinfo2.value)
