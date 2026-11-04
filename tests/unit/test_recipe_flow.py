"""技能包流程画布（spec 023）：图投影、补丁校验、租户覆盖。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from panoptes.agent.recipes import builtin, overrides, patch
from panoptes.agent.recipes.graph import list_recipes, to_graph
from panoptes.agent.recipes.schema import RecipeSpec


def _recipe() -> RecipeSpec:
    return builtin.all_recipes()[0]


def test_graph_has_one_node_per_step_and_edges_per_dependency() -> None:
    recipe = _recipe()
    graph = to_graph(recipe)
    assert graph["meta"]["node_count"] == len(recipe.steps)
    expected_edges = sum(len(step.needs) for step in recipe.steps)
    assert graph["meta"]["edge_count"] == expected_edges
    assert graph["meta"]["overridden"] is False


def test_depth_is_topological() -> None:
    graph = to_graph(_recipe())
    depth = {n["id"]: n["depth"] for n in graph["nodes"]}
    for edge in graph["edges"]:
        assert depth[edge["to"]] > depth[edge["from"]], "下游必须比上游深"


def test_list_recipes_reports_step_counts() -> None:
    items = list_recipes(builtin.all_recipes())
    assert len(items) == len(builtin.all_recipes())
    assert all(item["step_count"] >= 1 for item in items)


def test_rename_writes_human_label_only() -> None:
    recipe = _recipe()
    step_id = recipe.steps[0].id
    patched = patch.apply_ops(recipe, [{"op": "rename", "step_id": step_id, "label": "全片扫描"}])
    step = next(s for s in patched.steps if s.id == step_id)
    assert (step.params or {}).get("label_zh") == "全片扫描"
    assert step.use == recipe.steps[0].use, "rename 不得改执行语义"
    diff = patch.preview(recipe, patched)
    assert diff and diff[0]["kind"] == "rename"


def test_set_checkpoint_updates_checkpoints_list() -> None:
    recipe = _recipe()
    step_id = recipe.steps[-1].id
    patched = patch.apply_ops(
        recipe, [{"op": "set", "step_id": step_id, "field": "checkpoint", "value": True}])
    assert f"after:{step_id}" in patched.checkpoints


def test_remove_step_with_dependents_is_rejected() -> None:
    recipe = _recipe()
    first = recipe.steps[0].id
    with pytest.raises(patch.PatchError) as err:
        patch.apply_ops(recipe, [{"op": "remove", "step_id": first}])
    assert err.value.code == "step_in_use"


def test_add_step_with_unknown_dependency_is_rejected() -> None:
    with pytest.raises(patch.PatchError) as err:
        patch.apply_ops(_recipe(), [{"op": "add", "step": {
            "id": "new_step", "use": "report.compose", "needs": ["nope"]}}])
    assert err.value.code == "missing_dependency"


def test_unknown_field_and_op_are_rejected() -> None:
    recipe = _recipe()
    step_id = recipe.steps[0].id
    with pytest.raises(patch.PatchError):
        patch.apply_ops(recipe, [{"op": "set", "step_id": step_id, "field": "id", "value": "x"}])
    with pytest.raises(patch.PatchError):
        patch.apply_ops(recipe, [{"op": "explode", "step_id": step_id}])


def test_override_roundtrip_and_corruption_fallback(tmp_path: Path) -> None:
    recipe = _recipe()
    patched = patch.apply_ops(recipe, [{"op": "rename", "step_id": recipe.steps[0].id,
                                        "label": "第一步"}])
    overrides.save(tmp_path, "t_test", patched)
    loaded, status = overrides.load(tmp_path, "t_test", recipe)
    assert status == "applied"
    assert (loaded.steps[0].params or {}).get("label_zh") == "第一步"

    # 覆盖文件坏了：回退内置并报告，不静默
    path = overrides._path(tmp_path, "t_test", recipe.recipe_id)
    path.write_text("{ this is not json", encoding="utf-8")
    loaded2, status2 = overrides.load(tmp_path, "t_test", recipe)
    assert status2.startswith("invalid:")
    assert loaded2 == recipe


def test_clear_override(tmp_path: Path) -> None:
    recipe = _recipe()
    overrides.save(tmp_path, "t_test", recipe)
    assert overrides.clear(tmp_path, "t_test", recipe.recipe_id) is True
    assert overrides.clear(tmp_path, "t_test", recipe.recipe_id) is False
    assert json.loads(json.dumps({"ok": True}))["ok"] is True
