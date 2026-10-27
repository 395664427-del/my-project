"""zone Recipe 与意图路由单测（spec 014 T022，US3，宪法 IX）。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

import pytest  # noqa: E402

from panoptes.agent.planning import _is_zone_query  # noqa: E402
from panoptes.agent.recipes import builtin  # noqa: E402
from panoptes.scenario.loader import load  # noqa: E402

pytestmark = pytest.mark.unit


class _Slots:
    def __init__(self, query: str, pack: str = ""):
        self.query = query
        self.pack = pack


class _Intent:
    def __init__(self, query: str, pack: str = ""):
        self.slots = _Slots(query, pack)
        self.intent = "analyze"


@pytest.mark.parametrize("text", [
    "看下有没有人闯入铁路区域",
    "围栏内有人滞留吗",
    "帮我监测这个敏感区域",
    "check for intrusion in the restricted area",
    "someone near the fence?",
])
def test_zone_keywords_route(text: str):
    assert _is_zone_query(_Intent(text)) is True


@pytest.mark.parametrize("text", ["统计一下有多少辆车", "这起事故怎么认定的", "你好"])
def test_non_zone_queries_do_not_route(text: str):
    assert _is_zone_query(_Intent(text)) is False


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
