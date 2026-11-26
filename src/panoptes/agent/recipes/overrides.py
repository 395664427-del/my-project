"""租户级 Recipe 覆盖：让用户能改流程，但不改写内置包（spec 023）。

存 `var/recipe_overrides/<tenant>/<recipe_id>.json`，内容是**补丁后的 steps/inputs**；
加载时与内置 Recipe 合并 → 过 `RecipeSpec` 校验。文件坏了就回退内置并**报告**，
不静默用半个流程跑分析。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .schema import RecipeSpec

OVERRIDE_DIR = "recipe_overrides"


def _path(var_dir: Path, tenant_id: str, recipe_id: str) -> Path:
    safe_tenant = "".join(ch for ch in str(tenant_id) if ch.isalnum() or ch in "_-") or "t"
    safe_recipe = "".join(ch for ch in str(recipe_id) if ch.isalnum() or ch in "_.-") or "r"
    return Path(var_dir) / OVERRIDE_DIR / safe_tenant / f"{safe_recipe}.json"


def load(var_dir: Path, tenant_id: str, recipe: RecipeSpec) -> tuple[RecipeSpec, str]:
    """返回 (生效 Recipe, 覆盖状态)。状态：`none` / `applied` / `invalid:<原因>`。"""
    path = _path(var_dir, tenant_id, recipe.recipe_id)
    if not path.is_file():
        return recipe, "none"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return recipe, f"invalid:{type(exc).__name__}"
    try:
        merged = recipe.model_dump()
        merged.update({key: data[key] for key in ("steps", "inputs") if key in data})
        merged["checkpoints"] = [
            c for c in data.get("checkpoints", merged.get("checkpoints", []))
            if isinstance(c, str) and c.startswith("after:")
        ]
        return RecipeSpec.model_validate(merged), "applied"
    except Exception as exc:  # noqa: BLE001 - 覆盖坏了必须回退并说明
        return recipe, f"invalid:{type(exc).__name__}"


def save(var_dir: Path, tenant_id: str, recipe: RecipeSpec) -> Path:
    """把（已校验的）Recipe 落盘为租户覆盖。"""
    path = _path(var_dir, tenant_id, recipe.recipe_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "recipe_id": recipe.recipe_id,
        "pack_id": recipe.pack_id,
        "inputs": [item.model_dump() for item in recipe.inputs],
        "steps": [step.model_dump() for step in recipe.steps],
        "checkpoints": list(recipe.checkpoints),
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def clear(var_dir: Path, tenant_id: str, recipe_id: str) -> bool:
    path = _path(var_dir, tenant_id, recipe_id)
    if path.is_file():
        path.unlink()
        return True
    return False


def apply_step_label(recipe: RecipeSpec, step_id: str, label: str) -> RecipeSpec:
    """把人类可读的标题写进 params.label_zh（不改 use 语义）。"""
    data: dict[str, Any] = recipe.model_dump()
    for step in data["steps"]:
        if step["id"] == step_id:
            params = dict(step.get("params") or {})
            params["label_zh"] = str(label)[:80]
            step["params"] = params
            break
    return RecipeSpec.model_validate(data)
