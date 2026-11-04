"""工具计划（TAO 的 Think）：模型选工具 + 启发式回退。"""

from __future__ import annotations

from panoptes.agent import plan_tools


def test_heuristic_plan_always_contains_free_tool_first() -> None:
    plan = plan_tools.heuristic_plan(42.6)
    assert plan.source == "heuristic"
    assert plan.steps[0]["tool"] == "motion_map", "先跑零 token 的运动分析"
    assert plan.steps[-1]["tool"] == "dense_frames"
    assert all(step["t0"] <= step["t1"] for step in plan.steps)


def test_heuristic_plan_adds_zoom_when_detail_wanted() -> None:
    plan = plan_tools.heuristic_plan(19.3, wants_detail=True)
    assert [s["tool"] for s in plan.steps] == ["motion_map", "zoom", "dense_frames"]


def test_parse_valid_plan_from_model() -> None:
    text = ('{"complexity":"deep","reason":"需要逐帧确认","steps":['
            '{"tool":"motion_map","t0":0,"t1":42,"why":"找峰值"},'
            '{"tool":"zoom","t0":21,"t1":24,"why":"看清碰撞"}]}')
    plan = plan_tools.parse_plan(text, 42.58)
    assert plan is not None and plan.source == "model"
    assert plan.complexity == "deep"
    assert [s["tool"] for s in plan.steps] == ["motion_map", "zoom"]
    assert plan.steps[1]["t0"] == 21.0


def test_parse_rejects_unknown_tool_or_empty_steps() -> None:
    assert plan_tools.parse_plan('{"steps":[{"tool":"rm_rf","t0":0,"t1":5}]}', 10) is None
    assert plan_tools.parse_plan('{"steps":[]}', 10) is None
    assert plan_tools.parse_plan("not json", 10) is None


def test_parse_clamps_times_into_duration() -> None:
    plan = plan_tools.parse_plan(
        '{"steps":[{"tool":"zoom","t0":-5,"t1":999,"why":"x"}]}', 30)
    assert plan is not None
    assert plan.steps[0]["t0"] == 0.0 and plan.steps[0]["t1"] == 30.0


def test_parse_limits_steps() -> None:
    steps = ",".join(f'{{"tool":"zoom","t0":0,"t1":5,"why":"{i}"}}' for i in range(6))
    plan = plan_tools.parse_plan('{"steps":[' + steps + ']}', 30)
    assert plan is not None and len(plan.steps) == plan_tools.MAX_STEPS


def test_parse_falls_back_when_inverted_range() -> None:
    plan = plan_tools.parse_plan('{"steps":[{"tool":"zoom","t0":9,"t1":3,"why":"x"}]}', 30)
    assert plan is not None
    assert plan.steps[0]["t0"] == 0.0 and plan.steps[0]["t1"] == 30.0


def test_build_prompt_mentions_scene_and_question() -> None:
    text = plan_tools.build_prompt("有没有人摔倒", scene="indoor_public",
                                   duration=42.5, detail_wanted=True)
    assert "indoor_public" in text and "有没有人摔倒" in text and "42.5" in text
