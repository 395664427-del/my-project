"""流程补丁：把"人话"或画布操作变成结构化 ops，再安全地落到 Recipe 上（spec 023）。

支持的 op：

| op | 参数 | 说明 |
|---|---|---|
| `rename` | `step_id`, `label` | 只改人类可读标题（写 params.label_zh） |
| `set` | `step_id`, `field`, `value` | 改 `when` / `checkpoint` / `use` |
| `add` | `step`（完整步骤对象） | 新增一步，`needs` 必须指向已存在步骤 |
| `remove` | `step_id` | 删除一步；有下游依赖时**拒绝** |
| `reorder` | `order: [step_id...]` | 只调整展示顺序，DAG 语义不变 |

所有 op 应用后都要过 `RecipeSpec` 校验（DAG 无环、id 合法、依赖存在）。
校验失败抛 `PatchError`，调用方返回 422 并带中文原因——绝不半应用。
"""

from __future__ import annotations

from typing import Any

from .schema import RecipeSpec

ALLOWED_FIELDS = {"when", "checkpoint", "use"}


class PatchError(ValueError):
    def __init__(self, code: str, detail_zh: str, detail_en: str = "") -> None:
        self.code = code
        self.detail_zh = detail_zh
        self.detail_en = detail_en or detail_zh
        super().__init__(detail_zh)


def _steps(data: dict[str, Any]) -> list[dict[str, Any]]:
    return [dict(step) for step in data.get("steps") or []]


def apply_ops(recipe: RecipeSpec, ops: list[dict[str, Any]]) -> RecipeSpec:
    """按顺序应用补丁；任一 op 非法则整体失败（不半应用）。"""
    data = recipe.model_dump()
    steps = _steps(data)
    by_id = {step["id"]: step for step in steps}

    for index, op in enumerate(ops or []):
        name = str((op or {}).get("op") or "")
        if name == "rename":
            step = by_id.get(str(op.get("step_id") or ""))
            if step is None:
                raise PatchError("unknown_step", f"第 {index + 1} 个操作：没有这一步 "
                                                 f"{op.get('step_id')!r}")
            params = dict(step.get("params") or {})
            params["label_zh"] = str(op.get("label") or "")[:80]
            step["params"] = params
        elif name == "set":
            field = str(op.get("field") or "")
            if field not in ALLOWED_FIELDS:
                raise PatchError("unsupported_field",
                                 f"只能改 {sorted(ALLOWED_FIELDS)}，不支持 {field!r}")
            step = by_id.get(str(op.get("step_id") or ""))
            if step is None:
                raise PatchError("unknown_step", f"没有这一步 {op.get('step_id')!r}")
            value = op.get("value")
            step[field] = bool(value) if field == "checkpoint" else (
                str(value) if value not in (None, "") else None)
        elif name == "add":
            step = dict(op.get("step") or {})
            step_id = str(step.get("id") or "")
            if not step_id:
                raise PatchError("invalid_step", "新增步骤必须有 id")
            if step_id in by_id:
                raise PatchError("duplicate_step", f"步骤 {step_id} 已存在")
            missing = [dep for dep in (step.get("needs") or []) if dep not in by_id]
            if missing:
                raise PatchError("missing_dependency",
                                 f"新步骤依赖不存在的步骤：{missing}")
            step.setdefault("use", "report.compose")
            step.setdefault("needs", [])
            step.setdefault("checkpoint", False)
            step.setdefault("params", {})
            steps.append(step)
            by_id[step_id] = step
        elif name == "remove":
            step_id = str(op.get("step_id") or "")
            step = by_id.get(step_id)
            if step is None:
                raise PatchError("unknown_step", f"没有这一步 {step_id!r}")
            dependents = [other["id"] for other in steps
                          if step_id in (other.get("needs") or [])]
            if dependents:
                raise PatchError("step_in_use",
                                 f"还有步骤依赖 {step_id}：{dependents}，不能直接删")
            steps = [other for other in steps if other["id"] != step_id]
            by_id.pop(step_id, None)
        elif name == "reorder":
            order = [str(item) for item in (op.get("order") or [])]
            if sorted(order) != sorted(by_id):
                raise PatchError("invalid_order", "reorder 必须给出全部步骤且不重不漏")
            position = {step_id: i for i, step_id in enumerate(order)}
            steps.sort(key=lambda item: position.get(item["id"], 0))
        else:
            raise PatchError("unknown_op", f"不认识的补丁操作 {name!r}")

    data["steps"] = steps
    data["checkpoints"] = [f"after:{step['id']}" for step in steps
                           if step.get("checkpoint")]
    try:
        return RecipeSpec.model_validate(data)
    except Exception as exc:  # noqa: BLE001 - 校验失败要转成可读 422
        raise PatchError("invalid_recipe", f"补丁后流程不合法：{str(exc)[:200]}") from exc


def preview(recipe: RecipeSpec, patched: RecipeSpec) -> list[dict[str, str]]:
    """给人看的 diff（只列变化，不重排整张图）。"""
    before = {step.id: step for step in recipe.steps}
    after = {step.id: step for step in patched.steps}
    diff: list[dict[str, str]] = []
    for step_id, step in after.items():
        old = before.get(step_id)
        if old is None:
            diff.append({"kind": "add", "step_id": step_id,
                         "text": f"新增步骤 {step_id}（{step.use}）"})
            continue
        if old.when != step.when:
            diff.append({"kind": "set", "step_id": step_id,
                         "text": f"{step_id} 条件：{old.when or '—'} → {step.when or '—'}"})
        if bool(old.checkpoint) != bool(step.checkpoint):
            diff.append({"kind": "set", "step_id": step_id,
                         "text": f"{step_id} 人工确认：{old.checkpoint} → {step.checkpoint}"})
        old_label = (old.params or {}).get("label_zh")
        new_label = (step.params or {}).get("label_zh")
        if old_label != new_label:
            diff.append({"kind": "rename", "step_id": step_id,
                         "text": f"{step_id} 标题：{old_label or step.use} → {new_label}"})
    for step_id in before:
        if step_id not in after:
            diff.append({"kind": "remove", "step_id": step_id, "text": f"删除步骤 {step_id}"})
    return diff
