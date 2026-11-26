"""043 T052: a RunPlan is a delivery/budget envelope, not a static tool plan."""
from __future__ import annotations

from panoptes.agent.loop.dispatch import Projection, RunPlan, TurnContext, dispatch


def _plan(question: str, *, videos: int = 1) -> RunPlan:
    return dispatch(TurnContext(question=question, video_count=videos))


def test_dispatch_emits_no_static_tools_or_ops() -> None:
    plan = _plan("第 1 秒画面里有几辆车？")
    assert plan.tools == () and plan.ops == ()
    assert plan.shape == ""
    assert plan.cost_hint["calls"] == 8


def test_outputs_are_detected_from_the_request() -> None:
    assert "screenshots" in _plan("给我几张截图并说明车况").outputs
    assert "report" in _plan("生成一份完整报告").outputs
    assert _plan("你好", videos=0).outputs == ("answer",)


def test_outputs_and_tools_are_serialised() -> None:
    data = _plan("给我截图").to_dict()
    assert data["outputs"] == ["answer", "screenshots"]
    assert data["tools"] == [] and data["ops"] == []
    assert data["skills"] == []


def test_runplan_accepts_empty_tools_and_derives_a_legacy_label() -> None:
    plan = RunPlan()
    assert plan.tools == () and plan.outputs == () and plan.ops == ()
    assert plan.legacy_label == "A2"
    assert "level" not in plan.to_dict()


def test_projection_does_not_change_outputs_or_tools_identity() -> None:
    context = TurnContext(question="给我截图", video_count=1)
    ready = dispatch(context, Projection(coverage_level="indexed",
                                         capacities=("vision", "index")))
    gap = dispatch(context, Projection(coverage_level="none",
                                       capacities=("index",),
                                       recipe_available=False))
    assert ready.outputs == gap.outputs == ("answer", "screenshots")
    assert ready.tools == gap.tools == ()
