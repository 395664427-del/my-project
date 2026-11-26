"""RecipeSpec 契约模型与 DAG 校验（011 FR-060/083；contracts/recipe.schema.json）。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Maturity = Literal["draft", "shadow", "assisted", "auto"]
FailureAction = Literal["retry", "degrade", "stop", "replan", "ask_user"]


class LocalizedText(BaseModel):
    model_config = ConfigDict(extra="forbid")
    zh: str = Field(min_length=1)
    en: str = Field(min_length=1)


class FailurePolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: FailureAction
    max_retries: int = Field(default=0, ge=0)
    fallback: str = ""
    label: LocalizedText | None = None


class IOSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    type: str = Field(min_length=1)
    required: bool = True
    default: Any = None


class RecipeStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    use: str = Field(min_length=1)
    needs: list[str] = Field(default_factory=list)
    when: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    budget: dict[str, Any] = Field(default_factory=dict)
    checkpoint: bool = False
    on_failure: FailurePolicy | None = None


class RecipeBudgets(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_cost_usd: float = Field(ge=0.0)
    max_wall_s: float = Field(ge=1.0)
    max_frames: int = Field(ge=1)
    max_calls: int = Field(ge=1)


class RecipeSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recipe_id: str = Field(pattern=r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*\.[a-z0-9]+$")
    version: str = Field(pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$")
    pack_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    display_name: LocalizedText
    inputs: list[IOSpec] = Field(min_length=1)
    outputs: list[IOSpec] = Field(min_length=1)
    steps: list[RecipeStep] = Field(min_length=1)
    budgets: RecipeBudgets
    checkpoints: list[str] = Field(default_factory=list)
    on_failure: dict[str, FailurePolicy] = Field(default_factory=dict)
    maturity: Maturity = "draft"
    compatible_pack_versions: str = ""

    @model_validator(mode="after")
    def _dag(self) -> "RecipeSpec":
        validate_dag(self)
        for checkpoint in self.checkpoints:
            if not checkpoint.startswith("after:"):
                raise ValueError(f"checkpoint 必须写成 after:<step>：{checkpoint}")
            step_id = checkpoint.split(":", 1)[1]
            if step_id not in {s.id for s in self.steps}:
                raise ValueError(f"checkpoint 指向不存在的步骤：{checkpoint}")
        return self


def validate_dag(recipe: RecipeSpec) -> list[str]:
    """返回拓扑序；发现重复/缺失依赖/环时抛 ValueError。"""
    ids = [s.id for s in recipe.steps]
    dup = sorted({i for i in ids if ids.count(i) > 1})
    if dup:
        raise ValueError(f"步骤 id 重复：{dup}")
    by_id = {s.id: s for s in recipe.steps}
    for step in recipe.steps:
        for need in step.needs:
            if need not in by_id:
                raise ValueError(f"步骤 {step.id} 依赖不存在的步骤：{need}")
            if need == step.id:
                raise ValueError(f"步骤 {step.id} 不能依赖自身")
    order: list[str] = []
    state: dict[str, int] = {}

    def visit(node: str, stack: list[str]) -> None:
        if state.get(node) == 1:
            raise ValueError("Recipe DAG 存在环：" + " -> ".join(stack + [node]))
        if state.get(node) == 2:
            return
        state[node] = 1
        for need in by_id[node].needs:
            visit(need, stack + [node])
        state[node] = 2
        order.append(node)

    for step_id in ids:
        visit(step_id, [])
    return order


def topological_order(recipe: RecipeSpec) -> list[RecipeStep]:
    by_id = {s.id: s for s in recipe.steps}
    return [by_id[step_id] for step_id in validate_dag(recipe)]


def recipe_contract(recipe: RecipeSpec) -> dict:
    return recipe.model_dump(mode="json", exclude_none=True)
