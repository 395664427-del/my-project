"""011 集成：Recipe 预算止损与运行记录成本归属。"""

from __future__ import annotations

import json

import pytest

from panoptes.agent import run_record
from panoptes.agent.recipes.runtime import execute, persist
from panoptes.agent.recipes.schema import IOSpec, LocalizedText, RecipeBudgets, RecipeSpec, RecipeStep
from panoptes.platform.db import Database

pytestmark = pytest.mark.integration


def _recipe() -> RecipeSpec:
    return RecipeSpec(
        recipe_id="test.budget.v1", version="1.0.0", pack_id="traffic",
        display_name=LocalizedText(zh="预算测试", en="Budget test"),
        inputs=[IOSpec(name="video_id", type="string")],
        outputs=[IOSpec(name="report", type="report")],
        steps=[RecipeStep(id="l0", use="signal.free.l0")],
        budgets=RecipeBudgets(max_cost_usd=0.01, max_wall_s=10.0,
                              max_frames=1, max_calls=1),
        maturity="draft",
    )


def test_budget_stop_is_recorded_not_reported_as_success(tmp_path) -> None:
    db = Database(tmp_path / "budget.db")
    run = execute(_recipe(), {"video_ids": ["v1"]}, handlers={
        "signal.free.l0": lambda step, ctx, results: {
            "summary": "too expensive", "calls": 2, "cost_usd": 0.02, "frames": 2},
    }, run_id="run_budget")
    assert run["status"] == "degraded"
    assert run["degradations"][0]["code"] == "budget_exceeded"
    persist(db, run, tenant_id="t1", user_id="u1")
    row = db.one("SELECT budget_json, degradations_json FROM recipe_runs WHERE run_id = ?",
                 ("run_budget",))
    data = dict(row)
    budget = json.loads(data["budget_json"])
    assert budget["limits"]["max_calls"] == 1
    assert json.loads(data["degradations_json"])[0]["code"] == "budget_exceeded"

    record = run_record.build_record(
        run_id="run_budget", tenant_id="t1", user_id="u1",
        intent={"intent": "analyze", "slots": {}},
        plan={"plan_id": "p1", "level": "A3", "status": "degraded"},
        steps=run["steps"], versions={"pack": "traffic@1.0.0", "recipe": "test@1",
                                      "model": "none", "prompt": "x", "capability": "registry@1"},
        cost={"calls": 2, "amount": 0.02}, degradations=run["degradations"],
        input_hashes=[])
    assert record["cost"]["calls"] == 2
    assert record["cost"]["amount"] == 0.02
    assert record["degradations"][0]["code"] == "budget_exceeded"
