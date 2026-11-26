"""P0-8：修订必须绑定本次观察；无有效观察时不得借用历史视觉内容。"""

from __future__ import annotations

from panoptes.agent.loop import service
from panoptes.agent.loop.service import budget_dims
from panoptes.agent.loop.state import InvestigationState


def _state_with_old_observation() -> InvestigationState:
    state = InvestigationState.new(
        question="包里是谁拿走的", lang="zh", video_id="v1", duration_s=60.0,
        fps_measured=25.0, preset="standard", budget_dims=budget_dims(None, "standard"),
        threshold=0.8,
    )
    state = state.start(first_op="focus", coverage_ratio=1.0)
    obs = {
        "observation_id": "obs_old",
        "op": "focus",
        "span": {"t_start": 10.0, "t_end": 16.0},
        "degraded": None,
        "payload": {"fields": {"interpreted": True, "summary_zh": "旧观察：有人经过"}},
    }
    return state.add_observation(
        obs, delta={}, op="focus", purpose="explore",
        t_start=10.0, t_end=16.0,
        cost={"tokens": 0.0, "wall_ms": 0.0, "cpu_s": 0.0, "frames": 1},
    )


class _RecordingPlanner:
    def __init__(self) -> None:
        self.seen: str | None = None

    def revise(self, *, current, observation, subgoals):
        self.seen = observation
        return {"status": "open"}


def test_revise_uses_current_observation_not_history() -> None:
    state = _state_with_old_observation()
    planner = _RecordingPlanner()
    service._revise(
        state, planner,
        {"sub_question_id": "q1", "question_zh": "谁拿走了包", "question_en": "who took it"},
        lang="zh", observation="本次观察：灰衣男子拎起黑包",
    )
    assert planner.seen == "本次观察：灰衣男子拎起黑包"


def test_revise_receives_empty_when_action_failed() -> None:
    state = _state_with_old_observation()
    planner = _RecordingPlanner()
    service._revise(
        state, planner,
        {"sub_question_id": "q1", "question_zh": "谁拿走了包", "question_en": "who took it"},
        lang="zh", observation="",
    )
    # 历史里明明有旧观察，但本次动作没有有效观察 → 必须传空，不得借用。
    assert planner.seen == ""
