"""zone Recipe 与意图路由单测（spec 014 T022，US3，宪法 IX）。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

import pytest  # noqa: E402

from panoptes.agent.loop import question_facts  # noqa: E402
from panoptes.agent.recipes import builtin  # noqa: E402
from panoptes.scenario.loader import load  # noqa: E402
from unit.session.test_question_tools import _extraction  # noqa: E402

pytestmark = pytest.mark.unit


class _Slots:
    def __init__(self, query: str, pack: str = ""):
        self.query = query
        self.pack = pack


class _Intent:
    def __init__(self, query: str, pack: str = ""):
        self.slots = _Slots(query, pack)
        self.intent = "analyze"


def _contract(text: str):
    base = _extraction()
    goal = base.goal.model_copy(update={"original_text": text, "zh": text, "en": text})
    extraction = base.model_copy(update={"goal": goal})
    return question_facts.extract_task_contract(
        extraction,
        task_contract_id="tsc_zone_test",
        investigation_id="inv_zone_test",
        tenant_id="tenant_test",
        user_id="user_test",
        as_of="2026-01-01T00:00:00Z",
    )


@pytest.mark.parametrize("text", [
    "看下有没有人闯入铁路区域",
    "围栏内有人滞留吗",
    "帮我监测这个敏感区域",
    "check for intrusion in the restricted area",
    "someone near the fence?",
])
def test_zone_queries_stay_path_free_and_recipe_is_available(text: str):
    contract = _contract(text)
    assert contract.goal.original_text == text
    assert not ({"ops", "path", "tools", "executor", "route", "fixed_steps"} & set(contract.model_dump()))
    assert builtin.recipes_for("zone_intrusion")


@pytest.mark.parametrize("text", ["统计一下有多少辆车", "这起事故怎么认定的", "你好"])
def test_non_zone_queries_also_avoid_static_route(text: str):
    contract = _contract(text)
    assert contract.goal.original_text == text
    assert not ({"ops", "path", "tools", "executor", "route", "fixed_steps"} & set(contract.model_dump()))


def test_zone_recipe_registered_and_declares_monitoring():
    recipes = builtin.recipes_for("zone_intrusion")
    assert [r.recipe_id for r in recipes] == ["zone_intrusion.watch.v1"]
    r = recipes[0]
    names = [i.name for i in r.inputs]
    assert "video_id" in names and "zones" in names
    out_names = [o.name for o in r.outputs]
    assert "report" in out_names and "annotated_video" in out_names


def test_zone_pack_loads_with_monitoring_mode():
    pack = load("zone_intrusion")
    assert pack.analysis_mode == "monitoring"
    assert pack.zone is not None and pack.zone.min_dwell_s == 3.0
    assert pack.gt_ref.endswith("zone_intrusion_gt_v1.json")


def test_zone_recipe_bounded_calls():
    r = builtin.recipes_for("zone_intrusion")[0]
    assert r.budgets.max_calls == 3  # 有界裁决：≤3 区间（宪法 III）
    assert r.budgets.max_cost_usd == 0.0  # 主线零 token
