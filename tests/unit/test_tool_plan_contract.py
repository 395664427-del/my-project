"""033 v3 / L1：`RunPlan` 携带工具计划（tools）与交付物（outputs）。

L1 是**行为等价**迁移：`tools` 与旧 `ops` 一一对应（name = op id），
不在本轮改变执行；`outputs` 只做"用户显式要求"的安全网，真正清单由模型追加。
"""

from __future__ import annotations

from panoptes.agent.loop.dispatch import Projection, RunPlan, TurnContext, dispatch


def _plan(question: str, *, videos: int = 1) -> RunPlan:
    return dispatch(TurnContext(question=question, video_count=videos))


def test_tools_are_one_to_one_with_ops() -> None:
    plan = _plan("第 1 秒画面里有几辆车？")
    assert plan.ops, plan
    assert [item["name"] for item in plan.tools] == list(plan.ops)
    for item in plan.tools:
        assert item["args"] == {}
        assert item["why"]["zh"] and item["why"]["en"], item


def test_outputs_are_detected_from_the_request() -> None:
    assert "screenshots" in _plan("给我几张截图并说明车况").outputs
    assert "report" in _plan("生成一份完整报告").outputs
    assert _plan("你好", videos=0).outputs == ("answer",)


def test_outputs_and_tools_are_serialised() -> None:
    data = _plan("给我截图").to_dict()
    assert data["outputs"] == ["answer", "screenshots"]
    assert len(data["tools"]) == len(data["ops"])
    assert data["skills"] == []


def test_runplan_rejects_invalid_level_but_accepts_empty_tools() -> None:
    plan = RunPlan(level="A2")
    assert plan.tools == () and plan.outputs == ()
    try:
        RunPlan(level="A9")
    except ValueError:
        pass
    else:  # pragma: no cover
        raise AssertionError("非法 level 必须拒绝")


def test_projection_does_not_change_outputs_or_tools_identity() -> None:
    context = TurnContext(question="给我截图", video_count=1)
    ready = dispatch(context, Projection(coverage_level="indexed",
                                         capacities=("vision", "index")))
    gap = dispatch(context, Projection(coverage_level="none",
                                       capacities=("index",),
                                       recipe_available=False))
    assert ready.outputs == gap.outputs == ("answer", "screenshots")
    assert [item["name"] for item in ready.tools] != [] 
