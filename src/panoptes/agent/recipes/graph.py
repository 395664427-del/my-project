"""Recipe ↔ 流程图：把 DAG 投影成"节点 + 边 + 层级"，供前端画布渲染。

前端不自己算拓扑：分层（depth）在这里算好，画布只负责摆位置。
这样"图长什么样"只有一个来源，改布局不用碰后端，改语义不用碰前端。
"""

from __future__ import annotations

from typing import Any

from .schema import RecipeSpec

_ACTION_LABEL = {
    "retry": "失败重试", "degrade": "失败降级", "stop": "失败终止",
    "replan": "失败重规划", "ask_user": "失败转人工",
}


def _depth_of(step_id: str, steps: dict[str, Any], memo: dict[str, int]) -> int:
    """最长路径深度：同一层的节点语义上可以并行。"""
    if step_id in memo:
        return memo[step_id]
    step = steps.get(step_id)
    if step is None or not step.needs:
        memo[step_id] = 0
        return 0
    depth = 1 + max(_depth_of(dep, steps, memo) for dep in step.needs if dep in steps)
    memo[step_id] = depth
    return depth


def to_graph(recipe: RecipeSpec, *, pack_id: str = "", overridden: bool = False) -> dict[str, Any]:
    """把 Recipe 变成画布数据（纯函数，无 IO）。"""
    steps = {step.id: step for step in recipe.steps}
    memo: dict[str, int] = {}
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    for step in recipe.steps:
        label = step.use
        if step.params.get("label_zh"):
            label = str(step.params["label_zh"])
        nodes.append({
            "id": step.id,
            "use": step.use,
            "label": label,
            "when": step.when or "",
            "checkpoint": bool(step.checkpoint),
            "on_failure": (step.on_failure.action if step.on_failure else ""),
            "on_failure_label": _ACTION_LABEL.get(
                step.on_failure.action if step.on_failure else "", ""),
            "depth": _depth_of(step.id, steps, memo),
        })
        for dep in step.needs:
            edges.append({"from": dep, "to": step.id,
                          "label": step.when or ""})
    return {
        "recipe_id": recipe.recipe_id,
        "pack_id": pack_id or recipe.pack_id,
        "title": recipe.display_name.model_dump(),
        "maturity": recipe.maturity,
        "inputs": [item.model_dump() for item in recipe.inputs],
        "budgets": recipe.budgets.model_dump(),
        "nodes": nodes,
        "edges": edges,
        "meta": {
            "node_count": len(nodes),
            "edge_count": len(edges),
            "max_depth": max((n["depth"] for n in nodes), default=0),
            "overridden": overridden,
        },
    }


def list_recipes(recipes: list[RecipeSpec]) -> list[dict[str, Any]]:
    """画布左栏用的清单（不返回全部步骤，减少载荷）。"""
    out = []
    for recipe in recipes:
        out.append({
            "recipe_id": recipe.recipe_id,
            "pack_id": recipe.pack_id,
            "title": recipe.display_name.model_dump(),
            "maturity": recipe.maturity,
            "step_count": len(recipe.steps),
        })
    return out
