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

from panoptes.agent import planning  # noqa: E402
from panoptes.agent.intent_models import IntentRecord, localized  # noqa: E402
from panoptes.agent.recipes import builtin  # noqa: E402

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
def test_stats_queries_route_to_flow_stats(query):
    assert planning._is_stats_query(_intent(query)) is True


@pytest.mark.parametrize("query", [
    "看一下这段视频有没有事故",
    "检索红色的车",
    "这段视频的画质怎么样",
])
def test_non_stats_queries_do_not_route(query):
    assert planning._is_stats_query(_intent(query)) is False


def test_stats_query_gets_recipe_plan_not_capability_gap():
    # 宪法 IX：显式统计请求 → flow_stats Recipe 计划，而不是空 Recipe + capability_gap
    recipe_id, _version, steps = planning._recipe_for(
        _intent("数一下有多少辆车停了多久"), _Decision("A3"))
    assert recipe_id == "flow_stats.ledger.v1"
    assert steps and steps[0]["use"] == "stats.submit"


def test_explicit_pack_also_routes():
    recipe_id, _, _ = planning._recipe_for(
        _intent("分析这段视频", pack="flow_stats"), _Decision("A3"))
    assert recipe_id == "flow_stats.ledger.v1"


def test_non_stats_analyze_unaffected():
    recipe_id, _, _ = planning._recipe_for(
        _intent("看一下这段视频有没有事故"), _Decision("A3"), pack_id="traffic")
    assert recipe_id in ("", "traffic.deep_anomaly.v1")
    assert recipe_id != "flow_stats.ledger.v1"
