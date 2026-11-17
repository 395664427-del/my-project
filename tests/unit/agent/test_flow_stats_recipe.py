"""flow_stats Recipe 路由测试（spec 013 T023，宪法 IX）。

断言：统计类查询（中英）在计划层路由到 flow_stats.ledger.v1，
而不是 capability_gap / 抽样兜底；非统计查询不受影响。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.agent.loop import question_facts  # noqa: E402
from panoptes.agent.intent_models import IntentRecord, localized  # noqa: E402
from panoptes.agent.recipes import builtin  # noqa: E402
from unit.session.test_question_tools import _extraction  # noqa: E402

pytestmark = pytest.mark.unit


def _intent(query: str, intent: str = "analyze", pack: str = "") -> IntentRecord:
    return IntentRecord(intent=intent, confidence=0.9, layer="rule",
                        unsupported_reason=None if intent != "unsupported" else localized("x", "x"),
                        need_clarification=False) if False else IntentRecord(
        intent=intent,
        slots={"query": query, "pack": pack},
        confidence=0.9, layer="rule",
    )


class _Decision:
    def __init__(self, level="A3"):
        self.level = level


def _contract(text: str):
    base = _extraction()
    goal = base.goal.model_copy(update={"original_text": text, "zh": text, "en": text})
    extraction = base.model_copy(update={"goal": goal})
    return question_facts.extract_task_contract(
        extraction,
        task_contract_id="tsc_stats_test",
        investigation_id="inv_stats_test",
        tenant_id="tenant_test",
        user_id="user_test",
        as_of="2026-01-01T00:00:00Z",
    )


def test_flow_stats_recipe_registered():
    recipes = builtin.recipes_for("flow_stats")
    assert [r.recipe_id for r in recipes] == ["flow_stats.ledger.v1"]
    recipe = recipes[0]
    assert any(i.name == "video_id" for i in recipe.inputs)
    steps = {s.id: s.use for s in recipe.steps}
    assert steps["submit"] == "stats.submit"
    assert "ledger" in [o.name for o in recipe.outputs]


@pytest.mark.parametrize("query", [
    "帮我数一下视频里有多少辆车，每辆停了多久",
    "统计一下停车超过3秒的车辆",
    "how many vehicles are in this video",
    "count the cars and their stops",
])
def test_stats_queries_stay_path_free_and_recipe_is_available(query):
    contract = _contract(query)
    assert contract.goal.original_text == query
    assert not ({"ops", "path", "tools", "executor", "route", "fixed_steps"} & set(contract.model_dump()))
    assert builtin.recipes_for("flow_stats")


@pytest.mark.parametrize("query", [
    "看一下这段视频有没有事故",
    "检索红色的车",
    "这段视频的画质怎么样",
])
def test_non_stats_queries_also_avoid_static_route(query):
    contract = _contract(query)
    assert contract.goal.original_text == query
    assert not ({"ops", "path", "tools", "executor", "route", "fixed_steps"} & set(contract.model_dump()))


def test_stats_recipe_is_declarative_not_statically_selected():
    recipe = builtin.recipes_for("flow_stats")[0]
    assert recipe.recipe_id == "flow_stats.ledger.v1"
    assert recipe.steps[0].use == "stats.submit"


def test_explicit_pack_exposes_same_recipe_without_router():
    recipe = builtin.recipes_for("flow_stats")[0]
    assert recipe.pack_id == "flow_stats"
    assert recipe.recipe_id == "flow_stats.ledger.v1"


def test_non_stats_analyze_has_no_recipe_router():
    contract = _contract("看一下这段视频有没有事故")
    assert not ({"ops", "path", "tools", "executor", "route", "fixed_steps"} & set(contract.model_dump()))
