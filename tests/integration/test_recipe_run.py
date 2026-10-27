"""011 集成：Recipe 执行、检查点、预算与运行记录持久化。"""

from __future__ import annotations

import pytest

from panoptes.agent.recipes.runtime import execute, persist
from panoptes.agent.recipes.schema import (
    IOSpec,
    LocalizedText,
    RecipeBudgets,
    RecipeSpec,
    RecipeStep,
)
from panoptes.platform.db import Database

pytestmark = pytest.mark.integration


def _recipe(*steps: RecipeStep, max_calls: int = 10) -> RecipeSpec:
    return RecipeSpec(
        recipe_id="test.integration.v1", version="1.0.0", pack_id="traffic",
        display_name=LocalizedText(zh="集成测试", en="Integration test"),
        inputs=[IOSpec(name="video_id", type="string")],
        outputs=[IOSpec(name="report", type="report")],
        steps=list(steps),
        budgets=RecipeBudgets(max_cost_usd=1.0, max_wall_s=30.0,
                              max_frames=100, max_calls=max_calls),
        checkpoints=["after:l0"],
        maturity="draft",
    )


def test_recipe_run_persists_steps_and_emits_lifecycle(tmp_path) -> None:
    db = Database(tmp_path / "recipe.db")
    emitted: list[tuple[str, dict]] = []
    recipe = _recipe(
        RecipeStep(id="l0", use="signal.free.l0", checkpoint=True),
        RecipeStep(id="report", use="report.compose", needs=["l0"],
                   on_failure=None),
    )

    def l0(step, context, results):
        return {"summary": "L0 covered 100%", "calls": 0, "frames": 12}

    def report(step, context, results):
        assert results["l0"]["frames"] == 12
        return {"summary": "report ready", "calls": 2, "cost_usd": 0.02}

    run = execute(recipe, {"video_ids": ["v1"]},
                  handlers={"signal.free.l0": l0, "report.compose": report},
                  emit=lambda kind, payload: emitted.append((kind, payload)),
                  run_id="run_integration1")
    assert run["status"] == "succeeded"
    assert run["checkpoints"] == ["after:l0"]
    persist(db, run, tenant_id="t1", user_id="u1", task_id="task_1")
    row = db.one("SELECT status, recipe_id FROM recipe_runs WHERE run_id = ?",
                 ("run_integration1",))
    assert dict(row)["status"] == "succeeded"
    steps = db.query("SELECT step_id, status FROM recipe_steps WHERE run_id = ? ORDER BY seq",
                     ("run_integration1",))
    assert [dict(s)["step_id"] for s in steps] == ["l0", "report"]
    kinds = [kind for kind, _ in emitted]
    assert "step.started" in kinds
    assert "step.checkpoint" in kinds
    assert "step.finished" in kinds


def test_recipe_budget_stop_records_partial_completion(tmp_path) -> None:
    recipe = _recipe(RecipeStep(id="l0", use="signal.free.l0"),
                     RecipeStep(id="report", use="report.compose", needs=["l0"]),
                     max_calls=1)
    run = execute(recipe, {}, handlers={
        "signal.free.l0": lambda s, c, r: {"summary": "l0", "calls": 2},
        "report.compose": lambda s, c, r: {"summary": "report", "calls": 2},
    }, run_id="run_budget1")
    assert run["status"] == "degraded"
    assert run["failure_reason"] == "calls"
    assert run["steps"][0]["status"] == "failed"
    assert run["steps"][0]["error_code"] == "calls"
