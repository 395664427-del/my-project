"""Playbook 补丁：5 类 op + 语义 diff + 高风险识别（030 T074 / 契约 §7.0.3）。

定位
----
"人话"或画布操作 → 结构化 ops → 安全地落在 **IR 数据** 上。补丁不生成/执行代码、
不发 HTTP、不读写仓库文件（FR-031 / SC-009）：它只改内存里的 IR dict。

约定
----
- `apply_ops(ir, ops)` 在 **deepcopy** 上按顺序应用；任一 op 非法 → `PatchError`，
  调用方手里的原 dict 不变（绝不半应用）。返回的 IR **不含** `ui`（PackFlow@1 是
  `extra="forbid"`，把布局塞进 IR 会直接校验失败）。
- `reorder` **只改展示顺序**（`ui.nodes.<id>.order`），不改 `nodes` 数组、不改 DAG。
  需要落布局时用 `apply_ops_with_ui()` 取 `(ir, ui)`，再交给 `store.update_layout`。
- `diff(before, after)` 识别两类 reorder：`nodes` 数组顺序变化；以及两个 dict 带
  `ui` 键时 `ui.nodes.<id>.order` 的变化（harness 用后者表达"只动顺序"的补丁）。
- `high_risk(ops)` 命中 `checkpoint` / `model.tier` / `params` 里的区域与阈值键
  （契约 §7.0.7）——它只**报告**风险，是否放行由 API 层决定。
- 结构性变更（`id`/`type`/`needs`）一律走 `add` + `remove`，**不用** `set`（契约 §7.0.3）。

与 023 `agent/recipes/patch.py` 的差别（同名不同物）：
- 目标从 `RecipeSpec.steps` 换成 `PackFlow.nodes`；
- `rename` 写 `PlaybookNode.label`（双语），不再借道 `params.label_zh`；
- `set` 有字段白名单 + `params.<key>` 只能改已存在的键 + 4KB 上限；
- `reorder` 不重排 DAG，只产出 `ui`。
"""

from __future__ import annotations

import copy
import json
import re
from typing import Any

from ...capabilities import nodes as node_registry

MAX_OPS = 16
MAX_PARAMS_BYTES = 4096
MAX_LABEL_CHARS = 80
MAX_TEXT_CHARS = 200

NODE_ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")
NODE_TYPE_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")

LAYERS = ("free", "measurement", "semantics")
OPERATORS = ("tool", "model", "agent", "human")
MODEL_TIERS = ("none", "fast", "strong")
FAILURE_ACTIONS = ("retry", "degrade", "stop", "ask_user", "replan")
ORDERS = ("hard", "soft")

#: 契约 §7.0.3 的 `set` 白名单（`params.<existing_key>` 单独处理）。
ALLOWED_SET_FIELDS = (
    "checkpoint",
    "when",
    "order",
    "layer",
    "operator",
    "acceptance",
    "rationale",
    "model.tier",
    "model.max_calls",
    "model.max_frames",
    "model.tool_allowlist",
    "on_failure.action",
    "on_failure.fallback",
    "on_failure.report_to",
)

#: 结构性字段：只能整体 `add`/`remove`，不能用 `set` 打补丁。
STRUCTURAL_FIELDS = ("id", "type", "needs", "inputs", "params", "model", "on_failure")

#: 终端节点：删掉它们等于让流程"没有结论/没有报告"，一律拒绝。
PROTECTED_TERMINALS = ("claim.emit", "report.compose")

#: 契约 §7.0.7 的高风险参数键（区域 / 阈值）；按子串命中（如 `min_dwell_s`）。
HIGH_RISK_PARAM_KEYS = ("zones", "threshold", "min_dwell", "confidence", "gap_zero_tol")


class PatchError(ValueError):
    """补丁被拒绝（code 供 API 映射 422 `invalid_patch`）。"""

    def __init__(self, code: str, detail_zh: str, detail_en: str = "",
                 details: dict[str, Any] | None = None) -> None:
        self.code = code
        self.detail_zh = detail_zh
        self.detail_en = detail_en or detail_zh
        self.details = dict(details or {})
        super().__init__(self.detail_zh)


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------
def bump_version(version: str) -> str:
    """同 major/minor，patch + 1（`1.0.0 → 1.0.1`）；非法版本抛 PatchError。"""
    parts = str(version or "").split(".")
    if len(parts) != 3 or not all(part.isdigit() for part in parts):
        raise PatchError("invalid_version", f"版本号 {version!r} 不是 x.y.z",
                         f"Version {version!r} is not x.y.z")
    major, minor, patch = (int(part) for part in parts)
    return f"{major}.{minor}.{patch + 1}"


def version_tuple(version: str) -> tuple[int, int, int]:
    """版本比较键；非法版本抛 PatchError（不要用字符串比 `1.0.10 < 1.0.9`）。"""
    parts = str(version or "").split(".")
    if len(parts) != 3 or not all(part.isdigit() for part in parts):
        raise PatchError("invalid_version", f"版本号 {version!r} 不是 x.y.z",
                         f"Version {version!r} is not x.y.z")
    return (int(parts[0]), int(parts[1]), int(parts[2]))


def _nodes(ir: dict[str, Any]) -> list[dict[str, Any]]:
    nodes = ir.get("nodes")
    if not isinstance(nodes, list) or not nodes:
        raise PatchError("invalid_ir", "IR 没有 nodes 数组，无法应用补丁",
                         "The IR has no nodes array; the patch cannot be applied")
    out: list[dict[str, Any]] = []
    for item in nodes:
        if not isinstance(item, dict):
            raise PatchError("invalid_ir", "IR.nodes 里有非对象条目",
                             "An entry in IR.nodes is not an object")
        out.append(item)
    return out


def _by_id(nodes: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {str(node.get("id") or ""): node for node in nodes}


def _node(by_id: dict[str, dict[str, Any]], op: dict[str, Any], index: int) -> dict[str, Any]:
    node_id = str(op.get("node_id") or "").strip()
    if not node_id:
        raise PatchError("missing_node_id", f"第 {index} 个操作缺少 node_id",
                         f"Operation #{index} has no node_id")
    node = by_id.get(node_id)
    if node is None:
        raise PatchError("unknown_node", f"第 {index} 个操作：没有节点 {node_id!r}",
                         f"Operation #{index}: there is no node {node_id!r}",
                         details={"node_id": node_id, "known_nodes": sorted(by_id)})
    return node


def _localized(value: Any, field: str, index: int) -> dict[str, str]:
    """`{zh,en}` 两种语言都必须非空（宪法原则 IV：双语同批）。"""
    if not isinstance(value, dict):
        raise PatchError("invalid_localized",
                         f"第 {index} 个操作：{field} 必须是 {{zh,en}} 对象",
                         f"Operation #{index}: {field} must be a {{zh,en}} object")
    zh = str(value.get("zh") or "").strip()
    en = str(value.get("en") or "").strip()
    if not zh or not en:
        raise PatchError(
            "label_incomplete",
            f"第 {index} 个操作：{field} 必须同时给出 zh 与 en（不许只写一种语言）",
            f"Operation #{index}: {field} must provide both zh and en",
            details={"missing": [key for key, text in (("zh", zh), ("en", en)) if not text]},
        )
    if len(zh) > MAX_LABEL_CHARS or len(en) > MAX_LABEL_CHARS:
        raise PatchError("label_too_long",
                         f"第 {index} 个操作：{field} 每种语言最多 {MAX_LABEL_CHARS} 字符",
                         f"Operation #{index}: {field} is limited to {MAX_LABEL_CHARS} chars per language")
    return {"zh": zh, "en": en}


def _json_size(value: Any) -> int:
    try:
        payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    except (TypeError, ValueError) as exc:
        raise PatchError("invalid_value", f"值不是合法 JSON：{exc}",
                         "The value is not valid JSON") from exc
    return len(payload.encode("utf-8"))


def _scalar_str(value: Any, field: str, index: int, limit: int = MAX_TEXT_CHARS) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise PatchError("invalid_value", f"第 {index} 个操作：{field} 必须是字符串或 null",
                         f"Operation #{index}: {field} must be a string or null",
                         details={"field": field})
    text = value.strip()
    if len(text) > limit:
        raise PatchError("invalid_value", f"第 {index} 个操作：{field} 最多 {limit} 字符",
                         f"Operation #{index}: {field} is limited to {limit} chars",
                         details={"field": field})
    return text or None


def _int_in(value: Any, field: str, index: int, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise PatchError("invalid_value", f"第 {index} 个操作：{field} 必须是整数",
                         f"Operation #{index}: {field} must be an integer",
                         details={"field": field})
    if not low <= value <= high:
        raise PatchError("invalid_value", f"第 {index} 个操作：{field} 必须在 {low}..{high}",
                         f"Operation #{index}: {field} must be within {low}..{high}",
                         details={"field": field, "min": low, "max": high})
    return value


def _has_cycle(by_id: dict[str, dict[str, Any]]) -> list[str] | None:
    """返回一条环路径；无环返回 None。"""
    state: dict[str, int] = {}

    def visit(node_id: str, path: list[str]) -> list[str] | None:
        if state.get(node_id) == 1:
            return [*path[path.index(node_id):], node_id]
        if state.get(node_id) == 2:
            return None
        state[node_id] = 1
        node = by_id.get(node_id) or {}
        for need in node.get("needs") or []:
            if need in by_id:
                found = visit(str(need), [*path, node_id])
                if found:
                    return found
        state[node_id] = 2
        return None

    for node_id in by_id:
        found = visit(node_id, [])
        if found:
            return found
    return None


def _member_of(value: Any, allowed: tuple[str, ...], field: str, index: int) -> str:
    text = str(value or "").strip()
    if text not in allowed:
        raise PatchError("invalid_value", f"第 {index} 个操作：{field} 只接受 {', '.join(allowed)}",
                         f"Operation #{index}: {field} accepts only {', '.join(allowed)}",
                         details={"field": field, "allowed": list(allowed)})
    return text


# ---------------------------------------------------------------------------
# set 的逐字段落点
# ---------------------------------------------------------------------------
def _apply_set(node: dict[str, Any], field: str, value: Any, index: int) -> None:
    if field == "checkpoint":
        if not isinstance(value, bool):
            raise PatchError("invalid_value", f"第 {index} 个操作：checkpoint 必须是布尔值",
                             f"Operation #{index}: checkpoint must be a boolean",
                             details={"field": "checkpoint"})
        node["checkpoint"] = value
        return
    if field == "when":
        node["when"] = _scalar_str(value, "when", index, limit=300)
        return
    if field == "order":
        node["order"] = _member_of(value, ORDERS, "order", index)
        return
    if field == "layer":
        node["layer"] = _member_of(value, LAYERS, "layer", index)
        return
    if field == "operator":
        node["operator"] = _member_of(value, OPERATORS, "operator", index)
        return
    if field in ("acceptance", "rationale"):
        node[field] = _localized(value, field, index)
        return
    if field == "model.tier":
        model = node.setdefault("model", {})
        model["tier"] = _member_of(value, MODEL_TIERS, "model.tier", index)
        return
    if field == "model.max_calls":
        model = node.setdefault("model", {})
        model["max_calls"] = _int_in(value, "model.max_calls", index, 0, 12)
        return
    if field == "model.max_frames":
        model = node.setdefault("model", {})
        model["max_frames"] = _int_in(value, "model.max_frames", index, 0, 64)
        return
    if field == "model.tool_allowlist":
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise PatchError("invalid_value",
                             f"第 {index} 个操作：model.tool_allowlist 必须是字符串数组",
                             f"Operation #{index}: model.tool_allowlist must be a list of strings")
        if len(value) > 32 or any(len(item) > 64 for item in value):
            raise PatchError("invalid_value",
                             f"第 {index} 个操作：model.tool_allowlist 最多 32 项、每项 ≤64 字符",
                             f"Operation #{index}: model.tool_allowlist allows at most 32 items of ≤64 chars")
        model = node.setdefault("model", {})
        model["tool_allowlist"] = list(value)
        return
    if field == "on_failure.action":
        policy = node.setdefault("on_failure", {})
        policy["action"] = _member_of(value, FAILURE_ACTIONS, "on_failure.action", index)
        return
    if field in ("on_failure.fallback", "on_failure.report_to"):
        policy = node.setdefault("on_failure", {})
        key = field.split(".", 1)[1]
        text = _scalar_str(value, field, index)
        if text is None:
            raise PatchError("invalid_value",
                             f"第 {index} 个操作：{field} 不能为空（要撤销就改 on_failure.action）",
                             f"Operation #{index}: {field} cannot be empty",
                             details={"field": field})
        policy[key] = text
        return
    if field.startswith("params."):
        key = field.split(".", 1)[1].strip()
        if not key:
            raise PatchError("invalid_value", f"第 {index} 个操作：params.<key> 缺少 key",
                             f"Operation #{index}: params.<key> is missing the key")
        params = node.setdefault("params", {})
        if not isinstance(params, dict):
            raise PatchError("invalid_ir", f"节点 {node.get('id')} 的 params 不是对象",
                             f"Node {node.get('id')} has no params object")
        if key not in params:
            raise PatchError(
                "params_key_unknown",
                f"第 {index} 个操作：节点 {node.get('id')} 没有参数 {key!r}；"
                "补丁不允许新增参数键（防止 harness 偷偷塞影子参数）",
                f"Operation #{index}: node {node.get('id')} has no param {key!r}; "
                "patches may not add new param keys",
                details={"node_id": node.get("id"), "param": key, "known_params": sorted(params)},
            )
        if value is None or isinstance(value, (str, int, float, bool, list, dict)):
            size = _json_size(value)
            if size > MAX_PARAMS_BYTES:
                raise PatchError(
                    "params_too_large",
                    f"第 {index} 个操作：params.{key} 序列化后 {size} 字节，超过 {MAX_PARAMS_BYTES} 上限",
                    f"Operation #{index}: params.{key} serializes to {size} bytes, over the {MAX_PARAMS_BYTES} limit",
                    details={"param": key, "bytes": size, "limit": MAX_PARAMS_BYTES},
                )
            params[key] = copy.deepcopy(value)
            return
        raise PatchError("invalid_value",
                         f"第 {index} 个操作：params.{key} 只接受标量/数组/对象",
                         f"Operation #{index}: params.{key} accepts scalars, arrays or objects only")
    raise PatchError("unsupported_field",
                     f"第 {index} 个操作：字段 {field!r} 不在 set 白名单里",
                     f"Operation #{index}: field {field!r} is not in the set allowlist",
                     details={"field": field, "allowed_fields": list(ALLOWED_SET_FIELDS)})


# ---------------------------------------------------------------------------
# apply
# ---------------------------------------------------------------------------
def _apply(ir: dict[str, Any], ops: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]]:
    if not isinstance(ir, dict):
        raise PatchError("invalid_ir", "IR 必须是对象", "The IR must be an object")
    items = list(ops or [])
    if len(items) > MAX_OPS:
        raise PatchError("too_many_ops", f"补丁最多 {MAX_OPS} 个操作，收到 {len(items)} 个",
                         f"A patch may carry at most {MAX_OPS} operations; got {len(items)}",
                         details={"max_ops": MAX_OPS, "count": len(items)})
    data = copy.deepcopy(ir)
    raw_ui = data.pop("ui", None)
    ui: dict[str, Any] = copy.deepcopy(raw_ui) if isinstance(raw_ui, dict) else {}
    nodes = _nodes(data)
    by_id = _by_id(nodes)

    for index, op in enumerate(items, start=1):
        if not isinstance(op, dict):
            raise PatchError("invalid_op", f"第 {index} 个操作不是对象",
                             f"Operation #{index} is not an object")
        name = str(op.get("op") or "").strip()
        if name == "rename":
            node = _node(by_id, op, index)
            node["label"] = _localized(op.get("label"), "label", index)
        elif name == "set":
            field = str(op.get("field") or "").strip()
            if field in STRUCTURAL_FIELDS:
                raise PatchError(
                    "structurally_forbidden",
                    f"第 {index} 个操作：{field!r} 是结构性字段，不能用 set 改；"
                    "请用 add + remove 组合（并且会产生新版本号）",
                    f"Operation #{index}: {field!r} is structural; use add + remove instead",
                    details={"field": field, "allowed_fields": list(ALLOWED_SET_FIELDS)},
                )
            if field not in ALLOWED_SET_FIELDS and not field.startswith("params."):
                raise PatchError(
                    "unsupported_field",
                    f"第 {index} 个操作：字段 {field!r} 不在 set 白名单里",
                    f"Operation #{index}: field {field!r} is not in the set allowlist",
                    details={"field": field, "allowed_fields": list(ALLOWED_SET_FIELDS)},
                )
            node = _node(by_id, op, index)
            _apply_set(node, field, op.get("value"), index)
        elif name == "add":
            raw = op.get("node")
            if not isinstance(raw, dict):
                raise PatchError("invalid_node", f"第 {index} 个操作：add 必须带完整 node 对象",
                                 f"Operation #{index}: add requires a full node object")
            node = copy.deepcopy(raw)
            node_id = str(node.get("id") or "").strip()
            if not NODE_ID_RE.match(node_id):
                raise PatchError("invalid_node_id",
                                 f"第 {index} 个操作：节点 id {node_id!r} 必须是小写字母/数字/下划线",
                                 f"Operation #{index}: node id {node_id!r} must be lowercase letters/digits/underscores")
            if node_id in by_id:
                raise PatchError("duplicate_node", f"第 {index} 个操作：节点 {node_id!r} 已存在",
                                 f"Operation #{index}: node {node_id!r} already exists",
                                 details={"node_id": node_id})
            node_type = str(node.get("type") or "").strip()
            if not NODE_TYPE_RE.match(node_type):
                raise PatchError("invalid_node_type",
                                 f"第 {index} 个操作：节点类型 {node_type!r} 不合法（形如 `group.name`）",
                                 f"Operation #{index}: node type {node_type!r} is invalid (expect `group.name`)")
            node_registry.register_builtin_nodes()
            if node_registry.get(node_type) is None:
                raise PatchError(
                    "unknown_node_type",
                    f"第 {index} 个操作：节点类型 {node_type!r} 不在能力注册表里",
                    f"Operation #{index}: node type {node_type!r} is not in the capability registry",
                    details={"type": node_type,
                             "registered": [item.type for item in node_registry.list_nodes()]},
                )
            needs = node.get("needs") or []
            if not isinstance(needs, list) or not all(isinstance(item, str) for item in needs):
                raise PatchError("invalid_node", f"第 {index} 个操作：add.node.needs 必须是字符串数组",
                                 f"Operation #{index}: add.node.needs must be a list of node ids")
            if node_id in needs:
                raise PatchError("cycle", f"第 {index} 个操作：新节点 {node_id} 不能依赖自身",
                                 f"Operation #{index}: node {node_id} cannot depend on itself")
            missing = [need for need in needs if need not in by_id]
            if missing:
                raise PatchError("missing_dependency",
                                 f"第 {index} 个操作：新节点依赖不存在的节点 {missing}",
                                 f"Operation #{index}: the new node depends on missing nodes {missing}",
                                 details={"missing": missing})
            node.setdefault("operator", "tool")
            node.setdefault("layer", "measurement")
            node.setdefault("inputs", {})
            node.setdefault("params", {})
            node.setdefault("needs", [])
            _member_of(node["operator"], OPERATORS, "operator", index)
            _member_of(node["layer"], LAYERS, "layer", index)
            if node.get("label") is not None:
                node["label"] = _localized(node["label"], "label", index)
            by_id[node_id] = node
            cycle = _has_cycle(by_id)
            if cycle:
                raise PatchError("cycle", f"第 {index} 个操作：补丁后依赖形成环 {' -> '.join(cycle)}",
                                 f"Operation #{index}: the patch introduces a cycle {' -> '.join(cycle)}",
                                 details={"cycle": cycle})
            nodes.append(node)
        elif name == "remove":
            node = _node(by_id, op, index)
            node_id = str(node.get("id") or "")
            if str(node.get("type") or "") in PROTECTED_TERMINALS:
                raise PatchError(
                    "terminal_protected",
                    f"第 {index} 个操作：{node_id}（{node.get('type')}）是终端节点，不能删；"
                    "要改结论口径请改 acceptance/checkpoint，而不是删掉它",
                    f"Operation #{index}: {node_id} ({node.get('type')}) is a terminal node and cannot be removed",
                    details={"node_id": node_id, "type": node.get("type")},
                )
            dependents = sorted(
                str(other.get("id")) for other in nodes
                if node_id in (other.get("needs") or []) and other.get("id") != node_id
            )
            if dependents:
                raise PatchError(
                    "node_in_use",
                    f"第 {index} 个操作：还有节点依赖 {node_id}：{dependents}，只能删叶子节点",
                    f"Operation #{index}: other nodes still depend on {node_id}: {dependents}; only leaves can be removed",
                    details={"node_id": node_id, "dependents": dependents},
                )
            nodes = [item for item in nodes if item.get("id") != node_id]
            by_id.pop(node_id, None)
            ui_nodes = ui.get("nodes")
            if isinstance(ui_nodes, dict):
                ui_nodes.pop(node_id, None)
        elif name == "reorder":
            order = [str(item) for item in (op.get("order") or [])]
            ids = [str(node.get("id")) for node in nodes]
            if len(order) != len(ids) or sorted(order) != sorted(ids):
                raise PatchError(
                    "invalid_order",
                    f"第 {index} 个操作：reorder 必须给出全部 {len(ids)} 个节点且不重不漏",
                    f"Operation #{index}: reorder must list every node exactly once",
                    details={"expected": sorted(ids), "got": order},
                )
            ui_nodes = ui.get("nodes")
            if not isinstance(ui_nodes, dict):
                ui_nodes = {}
                ui["nodes"] = ui_nodes
            for position, node_id in enumerate(order):
                entry = ui_nodes.get(node_id)
                if not isinstance(entry, dict):
                    entry = {}
                entry["order"] = position
                ui_nodes[node_id] = entry
        else:
            raise PatchError("unknown_op", f"第 {index} 个操作：不认识的 op {name!r}",
                             f"Operation #{index}: unknown op {name!r}",
                             details={"op": name,
                                      "allowed_ops": ["rename", "set", "add", "remove", "reorder"]})

    data["nodes"] = nodes
    return data, ui


def apply_ops(ir: dict[str, Any], ops: list[dict[str, Any]]) -> dict[str, Any]:
    """返回应用补丁后的 IR（deepcopy；reorder 只校验，不改 DAG）。"""
    data, _ui = _apply(ir, ops)
    return data


def apply_ops_with_ui(ir: dict[str, Any], ops: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]]:
    """同 `apply_ops`，并返回要写进 `ui_json` 的布局（reorder 的产物）。"""
    return _apply(ir, ops)


# ---------------------------------------------------------------------------
# diff
# ---------------------------------------------------------------------------
_FLOW_FIELDS = (
    "display_name",
    "description",
    "applicable_scenes",
    "inputs",
    "outputs",
    "evidence_contract",
    "budgets",
    "claim_ceiling",
    "monitoring",
    "provenance",
)
_GROUP_FIELDS = ("model", "on_failure", "inputs", "params")
_NODE_FIELDS = ("checkpoint", "when", "order", "layer", "operator", "acceptance",
                "rationale", "monitoring")


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _same(left: Any, right: Any) -> bool:
    return _canonical(left) == _canonical(right)


def _text(value: Any, lang: str) -> str:
    """把任意 IR 值压成一行可读文本（双语字段取对应语言）。"""
    if value is None:
        return "—"
    if isinstance(value, bool):
        return ("是" if value else "否") if lang == "zh" else ("yes" if value else "no")
    if isinstance(value, dict):
        if "zh" in value or "en" in value:
            text = str(value.get(lang) or value.get("zh") or value.get("en") or "")
            if text:
                return text
        return _canonical(value)[:80]
    if isinstance(value, list):
        return _canonical(value)[:80]
    text = str(value)
    return text if len(text) <= 80 else text[:77] + "…"


def _entry(kind: str, node_id: str, field: str, before: Any, after: Any,
           zh: str, en: str) -> dict[str, Any]:
    return {
        "kind": kind,
        "node_id": node_id,
        "field": field,
        "before": before,
        "after": after,
        "text_zh": zh,
        "text_en": en,
    }


def _safe_nodes(ir: dict[str, Any]) -> list[dict[str, Any]]:
    """diff 用：IR 不完整时返回空表，不抛错（diff 是呈现，不是校验）。"""
    nodes = ir.get("nodes") if isinstance(ir, dict) else None
    if not isinstance(nodes, list):
        return []
    return [item for item in nodes if isinstance(item, dict)]


def _order_of(nodes: list[dict[str, Any]], ui: Any) -> list[str]:
    if isinstance(ui, dict):
        entries = ui.get("nodes")
        if isinstance(entries, dict) and entries:
            ordered = []
            for node_id, entry in entries.items():
                if isinstance(entry, dict) and isinstance(entry.get("order"), int):
                    ordered.append((int(entry["order"]), str(node_id)))
            if ordered:
                return [node_id for _position, node_id in sorted(ordered)]
    return [str(node.get("id")) for node in nodes]


def diff(before: dict[str, Any], after: dict[str, Any]) -> list[dict[str, Any]]:
    """语义 diff：`rename / set / add / remove / reorder` 五类，每条双语。

    `before`/`after` 可以带 `ui` 键；带的话用 `ui.nodes.<id>.order` 判断展示顺序
    （harness 的 reorder 只改 ui），否则退化为 `nodes` 数组顺序。
    """
    before = before if isinstance(before, dict) else {}
    after = after if isinstance(after, dict) else {}
    before_nodes = _safe_nodes(before)
    after_nodes = _safe_nodes(after)
    before_by_id = _by_id(before_nodes)
    after_by_id = _by_id(after_nodes)
    entries: list[dict[str, Any]] = []

    for node_id, node in after_by_id.items():
        old = before_by_id.get(node_id)
        if old is None:
            entries.append(_entry(
                "add", node_id, "", None, node,
                f"新增节点 {node_id}（{node.get('type')}）",
                f"Add node {node_id} ({node.get('type')})",
            ))
            continue
        old_label = old.get("label")
        new_label = node.get("label")
        if not _same(old_label, new_label):
            entries.append(_entry(
                "rename", node_id, "label", old_label, new_label,
                f"{node_id} 标题：{_text(old_label, 'zh')} → {_text(new_label, 'zh')}",
                f"{node_id} label: {_text(old_label, 'en')} → {_text(new_label, 'en')}",
            ))
        for field in _NODE_FIELDS:
            if not _same(old.get(field), node.get(field)):
                entries.append(_entry(
                    "set", node_id, field, old.get(field), node.get(field),
                    f"{node_id} {field}：{_text(old.get(field), 'zh')} → {_text(node.get(field), 'zh')}",
                    f"{node_id} {field}: {_text(old.get(field), 'en')} → {_text(node.get(field), 'en')}",
                ))
        for group in _GROUP_FIELDS:
            old_group = old.get(group) if isinstance(old.get(group), dict) else {}
            new_group = node.get(group) if isinstance(node.get(group), dict) else {}
            for key in sorted(set(old_group) | set(new_group)):
                if _same(old_group.get(key), new_group.get(key)):
                    continue
                path = f"{group}.{key}"
                entries.append(_entry(
                    "set", node_id, path, old_group.get(key), new_group.get(key),
                    f"{node_id} {path}：{_text(old_group.get(key), 'zh')} → {_text(new_group.get(key), 'zh')}",
                    f"{node_id} {path}: {_text(old_group.get(key), 'en')} → {_text(new_group.get(key), 'en')}",
                ))

    for node_id in before_by_id:
        if node_id in after_by_id:
            continue
        node = before_by_id[node_id]
        entries.append(_entry(
            "remove", node_id, "", node, None,
            f"删除节点 {node_id}（{node.get('type')}）",
            f"Remove node {node_id} ({node.get('type')})",
        ))

    ids_before = _order_of(before_nodes, before.get("ui"))
    ids_after = _order_of(after_nodes, after.get("ui"))
    if ids_before != ids_after and sorted(ids_before) == sorted(ids_after):
        entries.append(_entry(
            "reorder", "", "display_order", ids_before, ids_after,
            f"调整展示顺序：{' → '.join(ids_before)} ⇒ {' → '.join(ids_after)}",
            f"Reorder display: {' → '.join(ids_before)} ⇒ {' → '.join(ids_after)}",
        ))

    for field in _FLOW_FIELDS:
        if _same(before.get(field), after.get(field)):
            continue
        entries.append(_entry(
            "set", "", f"flow.{field}", before.get(field), after.get(field),
            f"流程 {field}：{_text(before.get(field), 'zh')} → {_text(after.get(field), 'zh')}",
            f"Flow {field}: {_text(before.get(field), 'en')} → {_text(after.get(field), 'en')}",
        ))
    return entries


# ---------------------------------------------------------------------------
# 高风险
# ---------------------------------------------------------------------------
def _param_is_high_risk(key: str) -> bool:
    lowered = str(key or "").lower()
    return any(name in lowered for name in HIGH_RISK_PARAM_KEYS)


def _risk(node_id: str, field: str, value: Any, zh: str, en: str) -> dict[str, Any]:
    return {
        "node_id": node_id,
        "field": field,
        "path": f"nodes[{node_id}].{field}" if node_id else f"flow.{field}",
        "value": value,
        "zh": zh,
        "en": en,
    }


def high_risk(ops: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """契约 §7.0.7：`checkpoint` / `model.tier` / 区域与阈值参数属高风险。"""
    risks: list[dict[str, Any]] = []
    for op in ops or []:
        if not isinstance(op, dict) or str(op.get("op") or "") != "set":
            continue
        node_id = str(op.get("node_id") or "")
        field = str(op.get("field") or "")
        value = op.get("value")
        if field == "checkpoint":
            risks.append(_risk(
                node_id, field, value,
                "改动人工确认开关：流程能否无人值守继续会被改变，需要作者显式确认。",
                "Changing the human-checkpoint flag changes whether the flow can continue unattended; "
                "the author must confirm explicitly.",
            ))
        elif field == "model.tier":
            risks.append(_risk(
                node_id, field, value,
                "改动模型档位：会改变成本与「能不能 confirmed」的口径。",
                "Changing the model tier changes both cost and the claim ceiling.",
            ))
        elif field.startswith("params."):
            key = field.split(".", 1)[1]
            if _param_is_high_risk(key):
                risks.append(_risk(
                    node_id, field, value,
                    f"改动区域/阈值参数 {key}：检测口径与误报率会变，且没有 GT 复验。",
                    f"Changing the region/threshold parameter {key} alters detection behaviour "
                    "and has no ground-truth re-validation.",
                ))
    return risks


def high_risk_of_diff(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """把 diff 条目投影成高风险清单（带 before/after，供 `confirmations[]`）。"""
    risks: list[dict[str, Any]] = []
    for item in entries or []:
        if not isinstance(item, dict) or str(item.get("kind")) != "set":
            continue
        node_id = str(item.get("node_id") or "")
        field = str(item.get("field") or "")
        if node_id and (field in ("checkpoint", "model.tier")
                        or (field.startswith("params.") and _param_is_high_risk(field.split(".", 1)[1]))):
            risks.append({
                "node_id": node_id,
                "field": field,
                "path": f"nodes[{node_id}].{field}",
                "before": item.get("before"),
                "after": item.get("after"),
                "zh": "该改动命中高风险参数，应用前请显式确认。",
                "en": "This change touches a high-risk parameter; confirm explicitly before applying.",
            })
    return risks


__all__ = [
    "ALLOWED_SET_FIELDS",
    "HIGH_RISK_PARAM_KEYS",
    "MAX_OPS",
    "MAX_PARAMS_BYTES",
    "PROTECTED_TERMINALS",
    "PatchError",
    "apply_ops",
    "apply_ops_with_ui",
    "bump_version",
    "diff",
    "high_risk",
    "high_risk_of_diff",
    "version_tuple",
]
