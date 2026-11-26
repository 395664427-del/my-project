"""Playbook 编译器：IR → 有界执行计划（030 T030 / FR-016）。

本模块只做**纯函数**转换，不执行 handler、不读视频、不发模型调用：
- `compile_flow`：拓扑序 + 依赖分层 + 预算 + 语义哈希；
- `evaluate_when`：`when` 分支求值（执行器与 dry-run 共用同一份逻辑，避免两份真相）；
- `content_key`：内容寻址缓存键（T033）；
- `dry_run`：零 token 的计划预演（T069 的引擎侧辅助，不依赖 API 层）。

能力边界（不要夸大）：`PackFlow@1` 只有 `when` 一个条件字段，**没有** loop / 枚举分支 /
子流程 / 汇合等待字段。本模块不发明这些语法；需要它们时必须先做 IR 增量（schema + 校验 +
lint + 前端）。`dry_run` 因此只回答“这张 DAG 会怎么跑”，不承诺“支持循环”。

缓存键（T033）：
`sha256(ir_hash + node.type + canonical(params) + canonical(inputs) + tool_version)`。
`tool_version` 优先取 handler 实现版本，其次取节点描述符版本（见
`capabilities/node_adapters.tool_version`）；模型节点不参与缓存（见 `agent/playbook/execute`）。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field, is_dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Mapping

from ...capabilities import node_adapters
from ...scenario.playbooks.schema import PackFlow, PlaybookNode, topological_order


@dataclass(frozen=True)
class ExecutionPlan:
    flow_id: str
    version: str
    ir_hash: str
    order: list[str]
    levels: list[list[str]]
    max_cost_usd: float
    max_wall_s: float
    max_frames: int
    max_calls: int
    claim_ceiling: str
    metadata: dict[str, str] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "flow_id": self.flow_id,
            "version": self.version,
            "ir_hash": self.ir_hash,
            "order": list(self.order),
            "levels": [list(level) for level in self.levels],
            "budgets": {
                "max_cost_usd": self.max_cost_usd,
                "max_wall_s": self.max_wall_s,
                "max_frames": self.max_frames,
                "max_calls": self.max_calls,
            },
            "claim_ceiling": self.claim_ceiling,
        }


def compile_flow(flow: PackFlow) -> ExecutionPlan:
    """拓扑排序 + 依赖分层；同层节点可并行。"""
    order = [node.id for node in topological_order(flow)]
    by_id = {node.id: node for node in flow.nodes}
    depth: dict[str, int] = {}
    for node_id in order:
        node = by_id[node_id]
        depth[node_id] = 0 if not node.needs else 1 + max(depth[need] for need in node.needs)
    levels: list[list[str]] = []
    for node_id in order:
        level = depth[node_id]
        while len(levels) <= level:
            levels.append([])
        levels[level].append(node_id)
    return ExecutionPlan(
        flow_id=flow.flow_id,
        version=flow.version,
        ir_hash=flow.semantic_hash(),
        order=order,
        levels=levels,
        max_cost_usd=flow.budgets.max_cost_usd,
        max_wall_s=flow.budgets.max_wall_s,
        max_frames=flow.budgets.max_frames,
        max_calls=flow.budgets.max_calls,
        claim_ceiling=flow.claim_ceiling,
        metadata={"pack_id": flow.pack_id},
    )


# ---------------------------------------------------------------------------
# when 分支
# ---------------------------------------------------------------------------


def evaluate_when(when: str | None, context: Mapping[str, Any] | None = None) -> tuple[bool, bool]:
    """求值 `when` 条件，返回 `(enabled, resolved)`。

    - 空条件 → `(True, True)`（无分支，必然执行）。
    - 前置 `!` 表示取反：`flag` 与 `!flag` 两个节点即成对表达一条二分支
      （IR 只有 `when` 字段，没有 if/else 节点）。
    - 查找顺序：`context["vars"][name]` → `context[name]` → 点号路径（如 `vars.flag`）。
    - 找不到变量 → `(True, False)`：**默认放行**并让 trace 记 `when_unknown`，
      绝不静默跳过（静默跳过会变成“执行器偷偷改了流程”）。
    """
    text = str(when or "").strip()
    if not text:
        return True, True
    negate = text.startswith("!")
    name = text[1:].strip() if negate else text
    if not name:
        return True, False
    ctx: Mapping[str, Any] = context or {}
    variables = ctx.get("vars") if isinstance(ctx.get("vars"), Mapping) else {}
    value: Any
    resolved = True
    if name in variables:
        value = variables[name]
    elif name in ctx:
        value = ctx[name]
    elif "." in name:
        cursor: Any = ctx
        for part in name.split("."):
            if isinstance(cursor, Mapping) and part in cursor:
                cursor = cursor[part]
            else:
                resolved = False
                break
        value = cursor
    else:
        resolved = False
        value = None
    if not resolved:
        return True, False
    enabled = bool(value)
    return (not enabled if negate else enabled), True


# ---------------------------------------------------------------------------
# 内容寻址缓存键（T033）
# ---------------------------------------------------------------------------


def _canonical(value: Any) -> Any:
    """把任意输入归一成**确定性**可 JSON 序列化的结构（不改变语义顺序）。"""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value
    if isinstance(value, Enum):
        return _canonical(value.value)
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, Mapping):
        return {
            str(key): _canonical(item)
            for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))
        }
    if isinstance(value, (list, tuple)):
        return [_canonical(item) for item in value]
    if isinstance(value, (set, frozenset)):
        items = [_canonical(item) for item in value]
        return sorted(
            items,
            key=lambda item: json.dumps(item, sort_keys=True, ensure_ascii=False, default=str),
        )
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        try:
            return _canonical(dump(mode="json"))
        except TypeError:
            return _canonical(dump())
    if is_dataclass(value) and not isinstance(value, type):
        return _canonical(asdict(value))
    return str(value)


def canonical_text(value: Any) -> str:
    """规范化 JSON 文本（缓存键/语义比较共用）。"""
    return json.dumps(_canonical(value), sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def content_key(flow: PackFlow, node: PlaybookNode, inputs: Mapping[str, Any] | None = None) -> str:
    """确定性节点的内容寻址缓存键（T033 / SC-008）。

    `sha256(ir_hash + node.type + canonical(params) + canonical(inputs) + tool_version)`。
    同一 IR + 同一输入 + 同一工具版本 ⇒ 同一个键；任一变化都会换键（缓存自动失效）。
    """
    payload = {
        "ir_hash": flow.semantic_hash(),
        "node_type": str(node.type),
        "params": _canonical(dict(node.params or {})),
        "inputs": _canonical(dict(inputs or {})),
        "tool_version": node_adapters.tool_version(node.type),
    }
    text = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# dry-run（零 token 计划预演）
# ---------------------------------------------------------------------------


def dry_run(
    flow: PackFlow,
    *,
    context: Mapping[str, Any] | None = None,
    handlers: Mapping[str, Any] | None = None,
    cache: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """预演这张 DAG：分层、分支取舍、handler 可用性、缓存键与预算上限。

    **零 token**：只做静态判断，不调用任何 handler、不读视频、不发模型请求。
    它回答“会怎么跑”，不回答“结果对不对”；参数合法性要在真正执行时才知道
    （因此 `params_validated=False` 是显式的，避免把预演当成验证）。
    没有实现循环/子流程：IR 没有这些字段，`dry_run` 不会假装支持。
    """
    plan = compile_flow(flow)
    plan_data = plan.as_dict()
    ctx = dict(context or {})
    provided = dict(handlers or {})
    nodes: list[dict[str, Any]] = []
    warnings: list[str] = []
    blocked: list[str] = []
    estimated_calls = 0
    estimated_frames = 0
    model_nodes = 0
    for node in topological_order(flow):
        enabled, resolved = evaluate_when(node.when, ctx)
        if not resolved:
            warnings.append(f"when_unknown:{node.when}")
        handler = provided.get(node.type) or node_adapters.get_handler(node.type)
        deterministic = bool(node.model.deterministic) and node.operator not in ("model", "agent")
        key = content_key(flow, node, {}) if deterministic else ""
        hit = bool(cache is not None and key and key in cache)
        if not enabled:
            warnings.append(f"when_false:{node.id}:{node.when}")
        if enabled and handler is None:
            blocked.append(node.id)
        if enabled and not deterministic:
            model_nodes += 1
            estimated_calls += int(getattr(node.model, "max_calls", 0) or 0)
            estimated_frames += int(getattr(node.model, "max_frames", 0) or 0)
        nodes.append({
            "node_id": node.id,
            "type": node.type,
            "operator": node.operator,
            "layer": node.layer,
            "needs": list(node.needs),
            "when": node.when,
            "would_run": enabled,
            "when_resolved": resolved,
            "checkpoint": bool(node.checkpoint),
            "handler": "registered" if handler is not None else "missing",
            "deterministic": deterministic,
            "cache_key": key,
            "cache_hit": hit,
            "model": (
                {
                    "tier": node.model.tier,
                    "max_calls": node.model.max_calls,
                    "max_frames": node.model.max_frames,
                }
                if not deterministic
                else None
            ),
        })
    return {
        "flow_id": flow.flow_id,
        "version": flow.version,
        "pack_id": flow.pack_id,
        "ir_hash": plan.ir_hash,
        "claim_ceiling": flow.claim_ceiling,
        "plan": plan_data,
        "order": list(plan.order),
        "levels": [list(level) for level in plan.levels],
        "nodes": nodes,
        "would_run": [item["node_id"] for item in nodes if item["would_run"]],
        "skipped_by_when": [item["node_id"] for item in nodes if not item["would_run"]],
        "blocked_by_missing_handler": blocked,
        "warnings": warnings,
        "estimated": {
            "model_nodes": model_nodes,
            "model_calls_upper_bound": estimated_calls,
            "model_frames_upper_bound": estimated_frames,
            "budgets": plan_data["budgets"],
            "cache_hits": sum(1 for item in nodes if item["cache_hit"]),
        },
        "zero_token": True,
        "params_validated": False,
        "control_flow_note_zh": (
            "PackFlow@1 只有 when 分支与 checkpoint；有界循环/枚举分支/子流程需要 IR 增量，"
            "本预演不包含也不假装包含"
        ),
        "control_flow_note_en": (
            "PackFlow@1 only has when-branches and checkpoints; bounded loops, enum branches and "
            "subflows require an IR increment and are neither included nor pretended here"
        ),
    }


__all__ = [
    "ExecutionPlan",
    "canonical_text",
    "compile_flow",
    "content_key",
    "dry_run",
    "evaluate_when",
]
