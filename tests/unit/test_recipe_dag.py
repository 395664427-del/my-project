"""011 单元：Recipe DAG 校验、执行、预算、检查点与持久化。"""

from __future__ import annotations

import pytest

from panoptes.agent.recipes.runtime import RecipeBudgetExceeded, execute, persist
from panoptes.agent.recipes.schema import (
    FailurePolicy,
    IOSpec,
    LocalizedText,
    RecipeBudgets,
    RecipeSpec,
    RecipeStep,
    topological_order,
    validate_dag,
)
from panoptes.platform.db import Database

pytestmark = pytest.mark.unit


def _recipe(*steps: RecipeStep, max_calls: int = 10, max_cost: float = 1.0,
            max_frames: int = 50, max_wall: float = 30.0) -> RecipeSpec:
    return RecipeSpec(
        recipe_id="test.pipeline.v1", version="1.0.0", pack_id="traffic",
        display_name=LocalizedText(zh="测试技能", en="Test recipe"),
        inputs=[IOSpec(name="video_id", type="string")],
        outputs=[IOSpec(name="report", type="report")],
        steps=list(steps),
        budgets=RecipeBudgets(max_cost_usd=max_cost, max_wall_s=max_wall,
                              max_frames=max_frames, max_calls=max_calls),
        maturity="draft",
    )


def test_topological_order_respects_dependencies() -> None:
    recipe = _recipe(
        RecipeStep(id="report", use="report.compose", needs=["measure"]),
        RecipeStep(id="l0", use="signal.free.l0"),
        RecipeStep(id="measure", use="cv.measure", needs=["l0"]),
    )
    assert validate_dag(recipe) == ["l0", "measure", "report"]
    assert [s.id for s in topological_order(recipe)] == ["l0", "measure", "report"]


def test_duplicate_missing_and_cycle_are_rejected() -> None:
    with pytest.raises(ValueError):
        _recipe(RecipeStep(id="a", use="x"), RecipeStep(id="a", use="y"))
    with pytest.raises(ValueError):
        _recipe(RecipeStep(id="a", use="x", needs=["missing"]))
    a = RecipeStep(id="a", use="x", needs=["b"])
    b = RecipeStep(id="b", use="y", needs=["a"])
    with pytest.raises(ValueError):
        _recipe(a, b)


def test_execute_runs_handlers_and_records_checkpoint() -> None:
    recipe = _recipe(
        RecipeStep(id="l0", use="signal.free.l0", checkpoint=True),
        RecipeStep(id="report", use="report.compose", needs=["l0"]),
    )
    seen: list[tuple[str, dict]] = []

    def l0(step, context, results):
        return {"summary": "l0 done", "calls": 0, "frames": 5}

    def report(step, context, results):
        assert results["l0"]["summary"] == "l0 done"
        return {"summary": "report done", "calls": 1, "cost_usd": 0.01}

    run = execute(recipe, {"video_ids": ["v1"]},
                  handlers={"signal.free.l0": l0, "report.compose": report},
                  emit=lambda kind, payload: seen.append((kind, payload)))
    assert run["status"] == "succeeded"
    assert [s["status"] for s in run["steps"]] == ["succeeded", "succeeded"]
    assert run["checkpoints"] == ["after:l0"]
    assert run["budget"]["calls"] == 1
    assert run["budget"]["harness"]["max_tool_calls"] == 10
    assert run["budget"]["harness"]["tool_calls"] == 1
    assert any(kind == "step.checkpoint" for kind, _ in seen)


def test_missing_handler_degrades_and_records() -> None:
    recipe = _recipe(RecipeStep(
        id="a", use="not.registered",
        on_failure=FailurePolicy(action="degrade")))
    run = execute(recipe, {}, handlers={})
    assert run["status"] == "degraded"
    assert run["degradations"][0]["code"] == "handler_unavailable"


def test_budget_is_a_hard_boundary() -> None:
    recipe = _recipe(RecipeStep(id="a", use="x"), max_calls=1)
    run = execute(recipe, {"video_ids": ["v1"]},
                  handlers={"x": lambda s, c, r: {"summary": "ok", "calls": 2}})
    assert run["status"] == "degraded"
    assert run["degradations"][0]["code"] == "budget_exceeded"
    assert run["failure_reason"] == "calls"


def test_condition_false_skips_step() -> None:
    recipe = _recipe(
        RecipeStep(id="a", use="x"),
        RecipeStep(id="b", use="y", needs=["a"], when="has_candidates"),
    )
    run = execute(recipe, {}, handlers={
        "x": lambda s, c, r: {"summary": "x"},
        "y": lambda s, c, r: {"summary": "y"},
    })
    assert run["steps"][1]["status"] == "skipped"
    assert run["steps"][1]["error_code"] == "condition_false"


def test_persist_recipe_run(tmp_path) -> None:
    db = Database(tmp_path / "recipe.db")
    recipe = _recipe(RecipeStep(id="a", use="x"))
    run = execute(recipe, {}, handlers={"x": lambda s, c, r: {"summary": "ok"}},
                  run_id="run_test0001")
    persist(db, run, tenant_id="t1", user_id="u1")
    row = db.one("SELECT status FROM recipe_runs WHERE run_id = ?", ("run_test0001",))
    assert dict(row)["status"] == "succeeded"
    steps = db.query("SELECT step_id, status FROM recipe_steps WHERE run_id = ?",
                     ("run_test0001",))
    assert [dict(s)["step_id"] for s in steps] == ["a"]
