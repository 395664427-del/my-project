"""043 T050: no pre-ReAct planning call or fixed tool sequence."""
from __future__ import annotations

import inspect

from panoptes.agent import agent_runtime


def test_pre_react_planner_symbols_are_removed() -> None:
    assert not hasattr(agent_runtime, "_plan_block")
    assert not hasattr(agent_runtime, "_evidence_plan_hint")
    source = inspect.getsource(agent_runtime)
    assert "plan_tools.heuristic_plan(" not in source
    assert "plan_tools.parse_plan(" not in source


def test_prompt_does_not_hardcode_a_tool_sequence() -> None:
    source = inspect.getsource(agent_runtime)
    assert "motion_map → scan → dense_frames/zoom" not in source
    assert "motion_map first, then scan" not in source
    assert "先查任务事件，再看画面" not in source


def test_reply_meta_still_preserves_actual_dynamic_plan() -> None:
    """A plan produced by the current ReAct remains auditable; no second planner exists."""
    from panoptes.agent.assistant import Reply

    meta = Reply(ok=True, text="x", plan={"complexity": "deep", "steps": [], "source": "react"}).meta()
    assert meta["plan"]["complexity"] == "deep"
    assert meta["plan"]["source"] == "react"
    assert Reply(ok=True).meta()["plan"] == {}
