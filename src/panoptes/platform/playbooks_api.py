"""030 Playbook HTTP 适配器（T064/T066/T067/T068/T069 + 写接口 T074–T077/T098）。

只做协议转换、租户/角色收窄与呈现；IR 语义在 `scenario/playbooks/`，
校验在 `agent/playbook/{validate,lint}.py`，文本在 `agent/playbook/text.py`，
补丁/规则解析在 `agent/playbook/{patch,harness}.py`，
持久化在 `agent/playbook/store.py`（延迟导入，未迁移时降级为内置只读）。

本文件**实现了**写接口（创建草稿 / 保存草稿 / harness instructions / apply / cancel / diff），
但仍不执行真实视频：harness 的 `dry_run` 阶段只做 `compile_flow` + `compile.dry_run`，
零模型调用、零 token；`instruction` 是不可信输入，只当规则匹配素材。

与 `contracts/playbook-api.md` 的已知偏差（2026-11-05，见交付说明）：
- `GET /{flow_id}` 默认 `view=published`（契约 §4.5 写的是 draft；任务书要求 published）。
- 内置 flow 不在 `playbook_versions` 表内：`source=builtin`、`persisted=false`、
  `status=published`、`maturity=draft`（未评测，不冒充 shadow/assisted）。
- `validate` 的 `issues` 是 `validate_flow` + `sop_lint` 的合并视图（任务书要求
  “issues 有 node_id”），`lint` 仍单独返回 lint 部分。
- 错误信封的 `detail` 字段受既有 `_error_response` 限制无法携带（它会丢弃
  `ApiError.details["detail"]`）；用 `details.field` + `detail_zh/detail_en` 表达同形 404。
- 写接口（本次新增）与契约的差别：
  * `harness/instructions` 同步返回作业（201），不是 202 + 轮询；`status` 是真实终态。
  * 作业视图是**扁平**的（与 instructions 响应同形），不是契约的 `{"job": {...}}` 包装。
  * 读接口解析顺序改为**租户副本优先、内置只作 fallback**（2026-11-05 按前端联调结论调整）：
    否则 harness apply 出的新版本一刷新页面就被内置 IR 盖回去。显式读内置原版仍可
    `?view=version&version=<内置版本>`；纯内置（无租户副本）时行为与之前完全一致。
  * 内置 flow 首次 harness 会自动复制成 v<内置+1>；请求里的 `base_version`/`base_semantic_hash`
    若指向**本次复制的来源内置版本**，按基准接受（响应带 `auto_copied=true` 与作业新基准），
    不让前端只能靠 409 自愈。
  * `apply` 不做 `confirm_high_risk` 硬门（只回 `high_risk[]` 并在审计里记是否确认）。
"""

from __future__ import annotations

import base64
import binascii
import json
import re
from datetime import datetime
from typing import Any, Callable

from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse, Response
from pydantic import ValidationError

from ..agent.playbook import compile as playbook_compile
from ..agent.playbook import harness as playbook_harness
from ..agent.playbook import lint as playbook_lint
from ..agent.playbook import patch as playbook_patch
from ..agent.playbook import text as playbook_text
from ..agent.playbook import validate as playbook_validate
from ..capabilities import node_adapters, nodes as node_registry
from ..packs import loader as pack_loader
from ..scenario.playbooks import loader as playbook_loader
from ..scenario.playbooks.schema import PackFlow, topological_order
from . import repo
from .db import now_iso

#: 前缀内统一的分页/排序/视图词表（契约 §1.9 / §2）。
FLOW_ID_RE = re.compile(r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
VIEWS = ("draft", "published", "version")
STATUSES = ("draft", "shadow", "published", "rolled_back", "archived")
MATURITIES = ("draft", "shadow", "assisted", "auto")
FACES = ("pipeline", "workflow", "agent")
DEFAULT_LIMIT = 20
MAX_LIMIT = 100
MAX_BODY_BYTES = 1_000_000
MAX_Q_CHARS = 64
GENERATOR = playbook_text.GENERATOR

#: 角色投影（契约 §1.3）：平台真实角色 → Playbook 业务角色，不新增用户表。
_ROLE_RANK = {"operator": 0, "author": 1, "reviewer": 2, "admin": 3}

#: 只有本文件新增的可见文案；其它错误码复用 `messages.ERRORS`。
_EXTRA_ERRORS = {
    "builtin_readonly": {
        "zh": "内置 Playbook 只读：不能把修改后的 IR 写回内置 flow。请先创建租户副本。",
        "en": "Builtin Playbooks are read-only: a modified IR cannot be written to a builtin flow. Create a tenant copy first.",
    },
    "playbook_stale_draft": {
        "zh": "Playbook 已被他人修改，请重新读取后再操作。",
        "en": "The Playbook changed since you read it; reload before retrying.",
    },
    "playbook_exists": {
        "zh": "本租户已有这个 flow_id 的 Playbook；版本不会被覆盖，请换一个 flow_id 或继续编辑已有草稿。",
        "en": "This tenant already has a Playbook for that flow_id; versions are immutable. "
              "Use another flow_id or keep editing the existing draft.",
    },
    "precondition_required": {
        "zh": "该写操作必须带 If-Match（当前草稿的语义哈希），否则无法判断你改的是哪一版。",
        "en": "This write requires If-Match (the current draft semantic hash); otherwise the base version is unknown.",
    },
    "version_not_increasing": {
        "zh": "新版本号必须严格大于当前版本；版本不可覆盖。",
        "en": "The new version must be strictly greater than the current version; versions are immutable.",
    },
    "version_mismatch": {
        "zh": "请求里的 version 与作业算出的 proposed_version 不一致；请用 proposed_version 或不传。",
        "en": "The requested version does not match the job's proposed_version; use proposed_version or omit it.",
    },
    "invalid_patch": {
        "zh": "补丁不合法（某个 op 被拒绝），本次没有产生任何改动。",
        "en": "The patch is invalid (an operation was rejected); nothing was changed.",
    },
    "unsupported_instruction": {
        "zh": "这条指令当前规则引擎还不支持；请按 supported 里的写法换一句，或手工编辑 IR。",
        "en": "The rule engine does not support this instruction yet; rephrase per the supported list, "
              "or edit the IR by hand.",
    },
    "job_not_applicable": {
        "zh": "该作业当前不可应用（未成功、基准已过期或状态不对）；请重新发起一条指令。",
        "en": "This job cannot be applied now (not succeeded, stale base, or wrong status); start a new instruction.",
    },
    "job_expired": {
        "zh": "该作业已超过有效期（24 小时）；请重新发起一条指令。",
        "en": "This job has expired (24-hour TTL); start a new instruction.",
    },
    "job_already_applied": {
        "zh": "该作业已经应用过；想再改一版请发起新的指令（重复 apply 同版本是幂等的）。",
        "en": "This job has already been applied; start a new instruction to change another version.",
    },
    "invalid_state_transition": {
        "zh": "当前状态不允许这个操作（作业已到终态）。",
        "en": "The current state does not allow this operation (the job is already terminal).",
    },
}

_BUILTIN_CACHE: dict[str, Any] = {"stamps": None, "flows": {}, "errors": []}

# ---------------------------------------------------------------------------
# 模块级小工具
# ---------------------------------------------------------------------------
def _register_messages() -> None:
    """把本文件新增错误码补进平台文案表（幂等，zh/en 各一份）。"""
    from .messages import ERRORS

    for code, table in _EXTRA_ERRORS.items():
        ERRORS.setdefault(code, table)


def _store_module():
    """延迟导入 store：infra 未落地时 API 仍能只读内置 Playbook。"""
    try:
        from ..agent.playbook import store  # noqa: PLC0415

        return store
    except Exception:  # noqa: BLE001 - 过渡期允许只读内置
        return None


def _iso_mtime(ts: float) -> str:
    return datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")


def _builtin_snapshot() -> dict[str, Any]:
    """内置 Playbook 快照（按 YAML mtime 失效）；flow_id → (PackFlow, updated_at, pack_id)。"""
    try:
        paths = sorted(playbook_loader.BUILTIN_DIR.glob("*.yaml"))
    except OSError:
        paths = []
    stamps = tuple((path.name, path.stat().st_mtime_ns) for path in paths if path.is_file())
    if _BUILTIN_CACHE["stamps"] == stamps:
        return _BUILTIN_CACHE
    flows: dict[str, tuple[PackFlow, str, str]] = {}
    errors: list[dict[str, str]] = []
    for path in paths:
        pack_id = path.stem
        try:
            flow = playbook_loader.load_builtin(pack_id)
        except Exception as exc:  # noqa: BLE001 - 坏的内置文件要如实暴露，不静默隐藏
            errors.append({
                "pack_id": pack_id,
                "code": str(getattr(exc, "code", "playbook_invalid")),
                "detail": str(exc)[:200],
            })
            continue
        flows[flow.flow_id] = (flow, _iso_mtime(path.stat().st_mtime), pack_id)
    _BUILTIN_CACHE.update({"stamps": stamps, "flows": flows, "errors": errors})
    return _BUILTIN_CACHE


def _cursor_encode(offset: int) -> str:
    return base64.urlsafe_b64encode(json.dumps({"o": offset}).encode("utf-8")).decode("ascii")


def _cursor_decode(raw: str) -> int:
    data = json.loads(base64.urlsafe_b64decode(raw.encode("ascii")).decode("utf-8"))
    offset = int(data.get("o") or 0)
    if offset < 0:
        raise ValueError("negative cursor")
    return offset


def _graph_of(flow: PackFlow, lang: str) -> dict[str, Any]:
    """IR → 画布数据（与 023 `recipes/graph.py::to_graph` 同形，前端不改渲染器）。"""
    node_registry.register_builtin_nodes()
    by_id = {node.id: node for node in flow.nodes}
    memo: dict[str, int] = {}

    def depth_of(node_id: str) -> int:
        if node_id in memo:
            return memo[node_id]
        node = by_id.get(node_id)
        if node is None or not node.needs:
            memo[node_id] = 0
            return 0
        memo[node_id] = 1 + max(depth_of(need) for need in node.needs if need in by_id)
        return memo[node_id]

    labels = {
        "retry": {"zh": "失败重试", "en": "retry"},
        "degrade": {"zh": "失败降级", "en": "degrade"},
        "stop": {"zh": "失败终止", "en": "stop"},
        "replan": {"zh": "失败重规划", "en": "replan"},
        "ask_user": {"zh": "失败转人工", "en": "ask a human"},
    }
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    for node in flow.nodes:
        descriptor = node_registry.get(node.type)
        label = node.type
        if descriptor is not None:
            label = descriptor.display_name.for_lang(lang)
        action = node.on_failure.action if node.on_failure else ""
        nodes.append({
            "id": node.id,
            "use": node.type,
            "label": label,
            "when": node.when or "",
            "checkpoint": bool(node.checkpoint),
            "on_failure": action,
            "on_failure_label": labels.get(action, {}).get(lang if lang == "en" else "zh", action),
            "depth": depth_of(node.id),
        })
        for need in node.needs:
            edges.append({"from": need, "to": node.id, "label": node.when or ""})
    return {
        "nodes": nodes,
        "edges": edges,
        "meta": {
            "node_count": len(nodes),
            "edge_count": len(edges),
            "max_depth": max((item["depth"] for item in nodes), default=0),
            "overridden": False,
        },
    }


def _bilingual_missing(flow: PackFlow) -> list[str]:
    """扫描 `LocalizedText` 字段：只有一种语言的路径（供 validate 的 bilingual 块）。"""
    missing: list[str] = []

    def check(path: str, value: Any) -> None:
        if value is None:
            return
        if not str(getattr(value, "zh", "") or "").strip():
            missing.append(f"{path}.zh")
        if not str(getattr(value, "en", "") or "").strip():
            missing.append(f"{path}.en")

    check("display_name", flow.display_name)
    check("description", flow.description)
    for index, item in enumerate(flow.applicable_scenes.negatives):
        check(f"applicable_scenes.negatives[{index}]", item)
    for index, item in enumerate(flow.applicable_scenes.example_questions):
        check(f"applicable_scenes.example_questions[{index}]", item)
    for node in flow.nodes:
        check(f"nodes[{node.id}].rationale", node.rationale)
        check(f"nodes[{node.id}].acceptance", node.acceptance)
        if node.on_failure is not None:
            check(f"nodes[{node.id}].on_failure.label", node.on_failure.label)
    for index, item in enumerate(flow.provenance.known_limits):
        check(f"provenance.known_limits[{index}]", item)
    return missing


def _capability_summary(flow: PackFlow) -> dict[str, list[str]]:
    """节点能力现状：未知类型 / 明确不可用 / 没有 handler（必须如实）。"""
    node_registry.register_builtin_nodes()
    unknown: list[str] = []
    unavailable: list[str] = []
    handler_missing: list[str] = []
    for node in flow.nodes:
        descriptor = node_registry.get(node.type)
        if descriptor is None:
            unknown.append(node.type)
            continue
        if descriptor.health == "unavailable":
            unavailable.append(node.type)
        if node_adapters.get_handler(node.type) is None:
            handler_missing.append(node.type)
    return {
        "unknown_nodes": sorted(set(unknown)),
        "unavailable_nodes": sorted(set(unavailable)),
        "handler_missing": sorted(set(handler_missing)),
    }


def _merged_issues(flow: PackFlow, *, include_lint: bool = True) -> tuple[list[dict], list[dict]]:
    """`validate_flow` + `sop_lint` 的合并视图；返回 (issues, lint)。"""
    validation = [issue.as_dict() for issue in playbook_validate.validate_flow(flow)]
    lint = [issue.as_dict() for issue in playbook_lint.sop_lint(flow)] if include_lint else []
    merged: list[dict] = []
    seen: set[tuple[str, str, str]] = set()
    for issue in [*validation, *lint]:
        key = (str(issue.get("code")), str(issue.get("node_id")), str(issue.get("port")))
        if key in seen:
            continue
        seen.add(key)
        merged.append(issue)
    merged.sort(key=lambda item: (item.get("severity") != "error", item.get("node_id") or "", item.get("code") or ""))
    return merged, lint


def _counters(issues: list[dict]) -> dict[str, int]:
    return {
        "errors": sum(1 for item in issues if item.get("severity") == "error"),
        "warnings": sum(1 for item in issues if item.get("severity") == "warning"),
    }


def _publishable(issues: list[dict]) -> bool:
    return not any(item.get("severity") == "error" for item in issues)


def _estimate(flow: PackFlow) -> dict[str, Any]:
    """静态估算：calls/frames 来自节点 `model` 字段，wall 取 IR 预算上限；零模型调用。

    `cost_usd` 在零模型调用时是真实的 0；有模型调用但 IR 没有单价表，返回 None
    （不把“不知道”写成 0）。
    """
    model_nodes = [node for node in flow.nodes if node.model.tier != "none"]
    calls = sum(int(node.model.max_calls) for node in model_nodes)
    frames = sum(int(node.model.max_frames) for node in model_nodes)
    if not model_nodes:
        frames = int(flow.budgets.max_frames)
    return {
        "calls": calls,
        "frames": frames,
        "wall_s": float(flow.budgets.max_wall_s),
        "cost_usd": 0.0 if calls == 0 else None,
        "cost_known": calls == 0,
        "tokens_in": 0,
        "tokens_out": 0,
        "basis": ("ir_budgets+node_model_fields" if model_nodes else "ir_budget_upper_bound"),
    }


def _budget_check(flow: PackFlow, estimated: dict[str, Any]) -> dict[str, Any]:
    over: list[dict[str, Any]] = []
    if estimated["calls"] > int(flow.budgets.max_calls):
        over.append({"field": "calls", "estimated": estimated["calls"],
                     "budget": int(flow.budgets.max_calls)})
    if estimated["frames"] > int(flow.budgets.max_frames):
        over.append({"field": "frames", "estimated": estimated["frames"],
                     "budget": int(flow.budgets.max_frames)})
    if estimated["wall_s"] > float(flow.budgets.max_wall_s):
        over.append({"field": "wall_s", "estimated": estimated["wall_s"],
                     "budget": float(flow.budgets.max_wall_s)})
    return {"ok": not over, "over": over}


def _blocked_nodes(flow: PackFlow, lang: str) -> list[dict[str, str]]:
    """预演真正会卡住的节点（当前 registry 里所有 handler 都未注册，必须如实）。"""
    node_registry.register_builtin_nodes()
    blocked: list[dict[str, str]] = []
    for node in topological_order(flow):
        descriptor = node_registry.get(node.type)
        if descriptor is None:
            blocked.append({
                "node_id": node.id, "code": "node_type_unknown",
                "zh": f"节点类型 {node.type} 不在注册表中，预演不会执行。",
                "en": f"Node type {node.type} is not registered; dry-run will not execute it.",
            })
            continue
        if descriptor.health == "unavailable":
            blocked.append({
                "node_id": node.id, "code": "node_unavailable",
                "zh": f"节点类型 {node.type} 当前不可用，预演不会执行。",
                "en": f"Node type {node.type} is currently unavailable; dry-run will not execute it.",
            })
            continue
        if node_adapters.get_handler(node.type) is None:
            blocked.append({
                "node_id": node.id, "code": "handler_missing",
                "zh": "该节点还没有执行 handler，预演不会调用真实管线。",
                "en": "No handler is registered for this node; dry-run will not call the real pipeline.",
            })
    return blocked


def _dry_run_warnings(flow: PackFlow, estimated: dict[str, Any], budget: dict[str, Any],
                      blocked: list[dict[str, str]]) -> list[dict[str, Any]]:
    warnings: list[dict[str, Any]] = []
    for item in budget["over"]:
        warnings.append({
            "code": "budget_exceeded",
            "field": item["field"],
            "zh": f"静态估算 {item['field']}={item['estimated']} 超过预算上限 {item['budget']}；"
                  "预演只警告，不执行、也不截断。",
            "en": f"Static estimate {item['field']}={item['estimated']} exceeds the budget cap "
                  f"{item['budget']}; dry-run only warns, it does not execute or truncate.",
        })
    if estimated["cost_usd"] is None:
        warnings.append({
            "code": "cost_not_estimable",
            "zh": "IR 未携带模型单价，无法静态估算成本（cost_usd=null）；不要把它读成 0。",
            "en": "The IR carries no model price table, so cost cannot be estimated (cost_usd=null); "
                  "do not read it as 0.",
        })
    if blocked:
        warnings.append({
            "code": "handlers_missing",
            "zh": f"{len(blocked)} 个节点没有 handler；预演不会调用真实管线或模型。",
            "en": f"{len(blocked)} nodes have no handler; dry-run calls neither the pipeline nor a model.",
        })
    return warnings


def _flow_summary(flow: PackFlow, *, source: str, status: str, maturity: str,
                  latest_version: str, live_version: str, published_version: str,
                  shadow_version: str, persisted: bool, updated_at: str,
                  pack_version: str = "") -> dict[str, Any]:
    return {
        "flow_id": flow.flow_id,
        "pack_id": flow.pack_id,
        "pack_version": pack_version,
        "display_name": flow.display_name.model_dump(),
        "description_zh": flow.description.zh,
        "description_en": flow.description.en,
        "source": source,
        "latest_version": latest_version,
        "live_version": live_version,
        "published_version": published_version,
        "shadow_version": shadow_version,
        "status": status,
        "maturity": maturity,
        "claim_ceiling": flow.claim_ceiling,
        "node_count": len(flow.nodes),
        "semantic_hash": flow.semantic_hash(),
        "has_gt": bool(flow.provenance.gt_ref),
        "face_available": [],
        "last_eval": {"eval_id": "", "status": "", "accuracy": None, "unverified": True},
        "updated_at": updated_at,
        "persisted": persisted,
    }


def _version_row_item(row: dict[str, Any], live: dict[str, Any] | None, *,
                      source: str = "tenant") -> dict[str, Any]:
    live = live or {}
    version = str(row.get("version") or "")
    return {
        "version": version,
        "status": str(row.get("status") or ""),
        "maturity": str(row.get("maturity") or ""),
        "semantic_hash": str(row.get("semantic_hash") or ""),
        "layout_hash": str(row.get("layout_hash") or ""),
        "claim_ceiling": str(row.get("claim_ceiling") or ""),
        "based_on_version": str(row.get("based_on_version") or ""),
        "changelog": row.get("changelog") or {},
        "review": row.get("review") or {},
        "eval": {"eval_id": "", "status": "", "unverified": True, "accuracy": None},
        "is_published": version == str(live.get("published_version") or ""),
        "is_shadow": version == str(live.get("shadow_version") or ""),
        "created_by": str(row.get("created_by") or ""),
        "created_at": str(row.get("created_at") or ""),
        "published_at": row.get("published_at"),
        "archived_at": row.get("archived_at"),
        "persisted": source != "builtin",
        "source": source,
    }


def _builtin_version_item(flow: PackFlow, updated_at: str) -> dict[str, Any]:
    item = _version_row_item({
        "version": flow.version,
        "status": "published",
        "maturity": "draft",
        "semantic_hash": flow.semantic_hash(),
        "layout_hash": "",
        "claim_ceiling": flow.claim_ceiling,
        "based_on_version": "",
        "changelog": {
            "zh": "内置 Playbook（仓库文件，未持久化到 playbook_versions）",
            "en": "Builtin Playbook (repository file; not persisted in playbook_versions)",
        },
        "review": {"reviewer": "", "decision": "", "comment": "", "at": ""},
        "created_by": "builtin",
        "created_at": updated_at,
        "published_at": None,
        "archived_at": None,
    }, None, source="builtin")
    # 内置 IR 是该包的默认 SOP；它没有 playbook_live 指针，但读接口按 published 提供。
    item["is_published"] = True
    return item


def _validation_issues(exc: ValidationError) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []
    for item in exc.errors()[:50]:
        loc = [str(part) for part in (item.get("loc") or ())]
        node_id = ""
        if "nodes" in loc:
            index = loc.index("nodes")
            if index + 1 < len(loc):
                remainder = loc[index + 1:]
                # pydantic 的 loc 在节点 id 已知时是索引；node_id 只能留空（不猜）。
                node_id = "" if remainder and remainder[0].isdigit() else (remainder[0] if remainder else "")
        path = ".".join(loc)
        message = str(item.get("msg") or item.get("type") or "")
        issues.append({
            "code": "ir_invalid",
            "severity": "error",
            "node_id": node_id,
            "port": "",
            "zh": f"IR 字段 {path} 不合法：{message}",
            "en": f"IR field {path} is invalid: {message}",
            "fix_hint": "",
        })
    return issues


# ---------------------------------------------------------------------------
# 挂载
# ---------------------------------------------------------------------------
def mount_playbooks_api(
    app: FastAPI,
    *,
    settings,
    db,
    principal_of: Callable,
    lang_response: Callable,
    lang_of: Callable,
    audit: Callable,
    api_error,
) -> None:
    """把 `/api/playbooks/*` 挂到应用上（在 create_app 内调用一次）。"""
    _register_messages()

    # ---- 通用助手 ---------------------------------------------------------
    def _raise(code: str, status: int, lang: str, *, zh: str, en: str, **details) -> None:
        raise api_error(code, status, lang, detail_zh=zh, detail_en=en, **details)

    def _not_found(lang: str, field: str = "flow_id") -> None:
        _raise(
            "not_found", 404, lang,
            zh="找不到该资源（不存在、属于其它租户，或当前不可见）。",
            en="Resource not found (missing, owned by another tenant, or not visible).",
            field=field,
        )

    def _require_flow_id(flow_id: str, lang: str) -> None:
        if not FLOW_ID_RE.match(str(flow_id or "")):
            _raise(
                "validation_failed", 400, lang,
                zh="flow_id 必须是 `<pack>.<name>`（小写字母/数字/下划线）。",
                en="flow_id must look like `<pack>.<name>` (lowercase letters, digits, underscores).",
                field="flow_id",
            )

    def _limit(request: Request, lang: str) -> int:
        raw = request.query_params.get("limit")
        if raw in (None, ""):
            return DEFAULT_LIMIT
        try:
            value = int(raw)
        except (TypeError, ValueError):
            value = 0
        if not 1 <= value <= MAX_LIMIT:
            _raise(
                "validation_failed", 400, lang,
                zh=f"limit 必须是 1–{MAX_LIMIT} 的整数。",
                en=f"limit must be an integer between 1 and {MAX_LIMIT}.",
                field="limit",
            )
        return value

    def _offset(request: Request, lang: str) -> int:
        raw = str(request.query_params.get("cursor") or "").strip()
        if not raw:
            return 0
        try:
            return _cursor_decode(raw)
        except (ValueError, TypeError, binascii.Error, json.JSONDecodeError):
            _raise(
                "invalid_cursor", 400, lang,
                zh="分页游标无效，请从第一页重新获取。",
                en="Invalid pagination cursor; restart from the first page.",
                field="cursor",
            )

    def _bool_param(request: Request, name: str, default: bool, lang: str) -> bool:
        raw = request.query_params.get(name)
        if raw in (None, ""):
            return default
        value = str(raw).strip().lower()
        if value in ("true", "1", "yes"):
            return True
        if value in ("false", "0", "no"):
            return False
        _raise(
            "validation_failed", 400, lang,
            zh=f"{name} 只接受 true/false。",
            en=f"{name} accepts true/false only.",
            field=name,
        )

    def _enum_param(request: Request, name: str, allowed: tuple[str, ...],
                    default: str | None, lang: str) -> str | None:
        raw = request.query_params.get(name)
        if raw in (None, ""):
            return default
        value = str(raw).strip()
        if value not in allowed:
            _raise(
                "validation_failed", 400, lang,
                zh=f"{name} 只接受 {','.join(allowed)}。",
                en=f"{name} accepts only {','.join(allowed)}.",
                field=name,
            )
        return value

    def _role_of(p) -> str:
        if p.is_platform_admin:
            return "admin"
        if str(p.user.get("role") or "") == "tenant_admin":
            return "reviewer"
        return "operator"

    def _require_role(p, minimum: str, lang: str) -> str:
        role = _role_of(p)
        if _ROLE_RANK[role] < _ROLE_RANK[minimum]:
            _raise(
                "forbidden", 403, lang,
                zh=f"当前角色是 {role}，该操作需要 {minimum}。",
                en=f"Current role is {role}; this action requires {minimum}.",
                required_role=minimum, current_role=role,
            )
        return role

    async def _body(request: Request, lang: str) -> dict:
        raw = await request.body()
        if not raw or not raw.strip():
            return {}
        if len(raw) > MAX_BODY_BYTES:
            _raise(
                "invalid_input", 422, lang,
                zh=f"请求体超过 {MAX_BODY_BYTES} 字节上限。",
                en=f"The request body exceeds the {MAX_BODY_BYTES}-byte limit.",
            )
        try:
            payload = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            _raise(
                "invalid_input", 422, lang,
                zh="请求体不是合法 JSON。",
                en="The request body is not valid JSON.",
            )
        if not isinstance(payload, dict):
            _raise(
                "invalid_input", 422, lang,
                zh="请求体必须是 JSON 对象。",
                en="The request body must be a JSON object.",
            )
        return payload

    def _check_if_match(request: Request, semantic_hash: str, lang: str) -> None:
        raw = str(request.headers.get("If-Match") or "").strip()
        if not raw:
            return
        tokens = [token.strip().removeprefix("W/").strip('"') for token in raw.split(",")]
        if "*" in [token.strip() for token in raw.split(",")]:
            return
        if semantic_hash not in tokens:
            _raise(
                "playbook_stale_draft", 409, lang,
                zh="If-Match 与当前语义哈希不一致：内容已被修改，请重新读取。",
                en="If-Match does not match the current semantic hash; reload before retrying.",
                your_semantic_hash=tokens[0] if tokens else "",
                current_semantic_hash=semantic_hash,
            )

    def _etag_headers(flow: PackFlow, status: str = "", maturity: str = "") -> dict[str, str]:
        digest = flow.semantic_hash()
        headers = {"ETag": f'"{digest}"', "X-Playbook-Semantic-Hash": digest}
        if status:
            headers["X-Playbook-Status"] = status
        if maturity:
            headers["X-Playbook-Maturity"] = maturity
        return headers

    def _not_modified(request: Request, flow: PackFlow, headers: dict[str, str]) -> Response | None:
        raw = str(request.headers.get("If-None-Match") or "").strip()
        if not raw:
            return None
        tokens = [token.strip().removeprefix("W/").strip('"') for token in raw.split(",")]
        if "*" in [token.strip() for token in raw.split(",")] or flow.semantic_hash() in tokens:
            return Response(status_code=304, headers=headers)
        return None

    # ---- store 读桥 -------------------------------------------------------
    def _store(lang: str):
        """返回可用 store 模块；不可用返回 None（只读内置）。"""
        module = _store_module()
        if module is None:
            return None
        try:
            ready = bool(module.available(db))
        except Exception:  # noqa: BLE001 - 探测失败按不可用处理
            ready = False
        return module if ready else None

    def _store_status(module) -> dict[str, Any]:
        return {
            "available": module is not None,
            "reason": "" if module is not None else "playbook_store_unavailable",
        }

    def _store_read(module, name: str, *args, lang: str, default=None):
        try:
            return getattr(module, name)(*args)
        except module.StoreUnavailable:
            return default
        except module.StoreError as exc:
            # 读路径上的 StoreConflict 属于存储契约被破坏（不是客户端输入错误）。
            _raise(
                "internal_error", 500, lang,
                zh=str(exc.detail_zh or exc.code),
                en=str(exc.detail_en or exc.code),
                store_code=exc.code,
            )
        except Exception:  # noqa: BLE001 - 真实 DB 故障不得写成“空”
            _raise(
                "db_unavailable", 503, lang,
                zh="Playbook 存储读取失败（关系库不可用），这不是“没有数据”。",
                en="Reading Playbook storage failed (database unavailable); this is not “no data”.",
            )

    def _require_store(lang: str):
        module = _store(lang)
        if module is None:
            _raise(
                "db_unavailable", 503, lang,
                zh="Playbook 存储层尚未就绪（V21 未迁移或 store 模块不可用）；内置 Playbook 仍可只读。",
                en="Playbook storage is not ready (V21 not migrated or the store module is unavailable); "
                   "builtin Playbooks remain readable.",
            )
        return module

    def _flow_from_row(row: dict[str, Any], lang: str) -> PackFlow:
        ir = row.get("ir")
        if not isinstance(ir, dict):
            raw = row.get("ir_json")
            try:
                ir = json.loads(raw) if isinstance(raw, str) else None
            except (TypeError, ValueError):
                ir = None
        if not isinstance(ir, dict):
            _raise(
                "internal_error", 500, lang,
                zh="存储行里的 IR 无法解析；这是存储损坏，不是校验失败。",
                en="The stored IR cannot be parsed; this is storage corruption, not a validation failure.",
            )
        try:
            return PackFlow.model_validate(ir)
        except ValidationError as exc:
            _raise(
                "internal_error", 500, lang,
                zh=f"存储行里的 IR 不符合 PackFlow@1（{exc.error_count()} 项）。",
                en=f"The stored IR does not match PackFlow@1 ({exc.error_count()} issues).",
            )

    def _parse_ir(ir: dict[str, Any], expect_flow_id: str, lang: str) -> PackFlow:
        try:
            flow = PackFlow.model_validate(ir)
        except ValidationError as exc:
            _raise(
                "invalid_input", 422, lang,
                zh="临时 IR 不合法，见 details.issues。",
                en="The temporary IR is invalid; see details.issues.",
                issues=_validation_issues(exc),
            )
        if flow.flow_id != expect_flow_id:
            _raise(
                "invalid_input", 422, lang,
                zh=f"IR.flow_id={flow.flow_id!r} 与路径 {expect_flow_id!r} 不一致。",
                en="IR.flow_id does not match the path flow_id.",
                field="flow_id",
                ir_flow_id=flow.flow_id,
            )
        return flow

    # ---- 写接口专用助手（创建/保存/harness/apply） -------------------------
    def _optional_localized(body: dict[str, Any], field: str, lang: str,
                            limit: int = 200) -> dict[str, str] | None:
        """可选的双语字段：缺省返回 None；给了就必须 zh/en 都有。"""
        raw = body.get(field)
        if raw is None:
            return None
        if not isinstance(raw, dict):
            _raise(
                "invalid_input", 422, lang,
                zh=f"{field} 必须是 {{zh,en}} 对象。",
                en=f"{field} must be a {{zh,en}} object.",
                field=field,
            )
        zh = str(raw.get("zh") or "").strip()
        en = str(raw.get("en") or "").strip()
        if not zh or not en:
            _raise(
                "invalid_input", 422, lang,
                zh=f"{field} 必须同时给出 zh 与 en（不许只写一种语言）。",
                en=f"{field} must provide both zh and en.",
                field=field,
            )
        if len(zh) > limit or len(en) > limit:
            _raise(
                "invalid_input", 422, lang,
                zh=f"{field} 每种语言最多 {limit} 字符。",
                en=f"{field} allows at most {limit} characters per language.",
                field=field,
            )
        return {"zh": zh, "en": en}

    def _require_if_match(request: Request, semantic_hash: str, lang: str) -> str:
        """乐观锁**必填**版本（读端点用的是可选的 `_check_if_match`）。"""
        raw = str(request.headers.get("If-Match") or "").strip()
        if not raw:
            _raise(
                "precondition_required", 409, lang,
                zh="该写操作必须带 If-Match（当前草稿的语义哈希）。",
                en="This write requires If-Match (the current draft semantic hash).",
                field="If-Match",
            )
        tokens = [token.strip().removeprefix("W/").strip('"') for token in raw.split(",")]
        if "*" in [token.strip() for token in raw.split(",")]:
            return "*"
        if semantic_hash not in tokens:
            _raise(
                "playbook_stale_draft", 409, lang,
                zh="If-Match 与当前语义哈希不一致：内容已被修改，请重新读取。",
                en="If-Match does not match the current semantic hash; reload before retrying.",
                your_semantic_hash=tokens[0] if tokens else "",
                current_semantic_hash=semantic_hash,
            )
        return tokens[0] if tokens else ""

    def _require_version(value: str, field: str, lang: str) -> str:
        if value and not VERSION_RE.match(value):
            _raise(
                "validation_failed", 400, lang,
                zh=f"{field} 必须是 x.y.z。",
                en=f"{field} must look like x.y.z.",
                field=field,
            )
        return value

    def _next_patch_version(version: str, lang: str) -> str:
        try:
            return playbook_patch.bump_version(version)
        except playbook_patch.PatchError:
            # 内置版本号在 schema 层就是 x.y.z；走到这里说明仓库文件坏了，如实 500。
            _raise(
                "internal_error", 500, lang,
                zh=f"版本号 {version!r} 无法递增（内置仓库文件不合法）。",
                en=f"Cannot bump version {version!r} (the builtin repository file is invalid).",
            )

    def _version_key(version: str) -> tuple[int, int, int]:
        try:
            return playbook_patch.version_tuple(version)
        except playbook_patch.PatchError:
            return (0, 0, 0)

    def _tenant_versions(module, tenant_id: str, flow_id: str, lang: str) -> list[dict[str, Any]]:
        return _store_read(module, "list_versions", db, tenant_id, flow_id,
                           lang=lang, default=[]) or []

    def _tenant_draft(module, tenant_id: str, flow_id: str, lang: str) -> dict[str, Any] | None:
        """租户侧最新草稿（**不动内置**）；没有行返回 None。

        不用 `store.get_version(version="")`：它会先跟 `playbook_live` 发布指针，
        而这里要的是「最新草稿」。
        """
        rows = _tenant_versions(module, tenant_id, flow_id, lang)
        if not rows:
            return None
        version = str(rows[0].get("version") or "")
        row = _store_read(module, "get_version", db, tenant_id, flow_id, version,
                          lang=lang) if version else None
        if row is None:
            return None
        flow = _flow_from_row(row, lang)
        return {"flow": flow, "row": row, "version": flow.version,
                "hash": flow.semantic_hash()}

    def _save_version(module, p, *, flow: PackFlow, changelog: dict[str, str],
                      based_on_version: str, lang: str) -> dict[str, Any]:
        try:
            return module.save_version(
                db, tenant_id=p.tenant_id, flow_id=flow.flow_id, pack_id=flow.pack_id,
                ir_json=flow, semantic_hash=flow.semantic_hash(), status="draft",
                maturity="draft", changelog=changelog, created_by=p.user_id,
                based_on_version=based_on_version,
            )
        except module.StoreConflict as exc:
            if exc.code == "version_exists":
                _raise(
                    "version_not_increasing", 409, lang,
                    zh=f"{flow.flow_id}@{flow.version} 已存在；版本不可覆盖，请提升版本号。",
                    en=f"{flow.flow_id}@{flow.version} already exists; versions are immutable.",
                    version=flow.version,
                )
            _raise(
                "invalid_input", 422, lang,
                zh=str(exc.detail_zh or exc.code),
                en=str(exc.detail_en or exc.code),
                store_code=exc.code,
            )
        except module.StoreUnavailable:
            _raise(
                "db_unavailable", 503, lang,
                zh="Playbook 存储层不可用（V21 未迁移或关系库故障），本次没有写入。",
                en="Playbook storage is unavailable (V21 not migrated or database failure); nothing was written.",
            )

    def _copy_builtin(module, p, request: Request, builtin_flow: PackFlow, *,
                      flow_id: str, display_name: dict[str, str] | None,
                      description: dict[str, str] | None, reason: str,
                      lang: str) -> dict[str, Any]:
        """把内置 IR 复制成租户草稿（**不改内置**；版本 patch+1）。"""
        ir = builtin_flow.model_dump(mode="json")
        ir["flow_id"] = flow_id
        ir["version"] = _next_patch_version(builtin_flow.version, lang)
        if display_name:
            ir["display_name"] = display_name
        if description:
            ir["description"] = description
        try:
            flow = PackFlow.model_validate(ir)
        except ValidationError as exc:
            _raise(
                "invalid_input", 422, lang,
                zh="从内置包生成的租户 IR 不合法，见 details.issues。",
                en="The tenant IR generated from the builtin Playbook is invalid; see details.issues.",
                issues=_validation_issues(exc),
            )
        row = _save_version(
            module, p, flow=flow,
            changelog={
                "zh": f"从内置 Playbook {builtin_flow.flow_id}@{builtin_flow.version} 创建租户草稿",
                "en": f"Tenant draft created from builtin {builtin_flow.flow_id}@{builtin_flow.version}",
            },
            based_on_version=builtin_flow.version, lang=lang,
        )
        audit(request, "playbook_created", p=p, target=flow_id,
              detail=f"{reason}: from={builtin_flow.flow_id}@{builtin_flow.version} "
                     f"version={flow.version}")
        return {"flow": flow, "row": row}

    def _current_draft(module, p, request: Request, flow_id: str, lang: str, *,
                       auto_copy: bool) -> dict[str, Any]:
        """harness/apply 用的「当前草稿」：租户行优先；没有就把内置复制成草稿。

        自动复制时同时记下**来源内置版本**（`origin_version` / `origin_hash`）：
        内置换算成副本时版本号会 +1（1.0.0 → 1.0.1），请求里带的是用户看到的
        内置基准，不能因为这次自动复制就判成 stale（见 §7.0.4 `read_ir`）。
        """
        current = _tenant_draft(module, p.tenant_id, flow_id, lang)
        if current is not None:
            current["created"] = False
            return current
        entry = _builtin_snapshot()["flows"].get(flow_id)
        if entry is None or not auto_copy:
            _not_found(lang)
        builtin_flow: PackFlow = entry[0]
        created = _copy_builtin(module, p, request, builtin_flow, flow_id=flow_id,
                                display_name=None, description=None,
                                reason="harness_autocopy", lang=lang)
        flow: PackFlow = created["flow"]
        return {"flow": flow, "row": created["row"], "version": flow.version,
                "hash": flow.semantic_hash(), "created": True,
                "origin_version": builtin_flow.version,
                "origin_hash": builtin_flow.semantic_hash()}

    def _apply_blockers(job: dict[str, Any], module, p, lang: str) -> dict[str, Any]:
        blockers: list[dict[str, str]] = []
        if job.get("status") == "applied":
            blockers.append({"code": "already_applied",
                             "zh": "该作业已经应用过；重复 apply 会返回已应用版本。",
                             "en": "This job was already applied; replaying returns that version."})
        elif job.get("status") != "succeeded":
            blockers.append({"code": "invalid_status",
                             "zh": f"作业状态是 {job.get('status')}，只有 succeeded 才能应用。",
                             "en": f"Job status is {job.get('status')}; only succeeded can be applied."})
        if playbook_harness.expired(job):
            blockers.append({"code": "expired",
                             "zh": "作业已超过 24 小时有效期。",
                             "en": "The job is past its 24-hour TTL."})
        current = _tenant_draft(module, p.tenant_id, str(job.get("flow_id") or ""), lang)
        if current is None or current["hash"] != job.get("base_semantic_hash"):
            blockers.append({"code": "stale_base",
                             "zh": "当前草稿已不是作业的基准版本（内容被改过）。",
                             "en": "The current draft is no longer the job's base version."})
        return {
            "can_apply": not blockers,
            "apply_blockers": blockers,
            "confirmations": [
                {"path": item.get("path"), "before": item.get("before"), "after": item.get("after")}
                for item in playbook_patch.high_risk_of_diff(
                    (job.get("diff") or {}).get("entries") or [])
            ],
        }

    # ---- 解析一份 flow（**租户副本优先，内置只作 fallback**）-----------------
    def _resolve(flow_id: str, *, version: str, view: str, lang: str,
                 tenant_id: str) -> dict[str, Any]:
        """解析一份 flow：租户副本优先，内置只作 fallback。

        为什么不"内置优先"：harness apply 会把内置 flow 的租户副本推到新版本；
        若读接口继续返回内置 IR，页面一刷新就回退到旧版本（前端只能靠 apply 响应兜）。
        租户副本是同一 `flow_id` 的显式衍生版本，语义上应覆盖内置；
        想读内置原版仍可 `view=version&version=<内置版本>`（只读）。
        """
        snapshot = _builtin_snapshot()
        entry = snapshot["flows"].get(flow_id)

        def builtin_payload() -> dict[str, Any]:
            flow, updated_at, pack_id = entry  # type: ignore[misc]
            return {
                "flow": flow,
                "source": "builtin",
                "row": None,
                "live": None,
                "version": flow.version,
                "status": "published",
                "maturity": "draft",
                "persisted": False,
                "layout_hash": "",
                "updated_at": updated_at,
                "pack_version": "",
                "view": view,
                "resolved_view": view,
                "fallback_reason": "",
                "pack_id": pack_id,
            }

        module = _store(lang)
        tenant_rows: list[dict[str, Any]] = []
        if module is not None:
            tenant_rows = _store_read(module, "list_versions", db, tenant_id, flow_id,
                                      lang=lang, default=[]) or []
        if entry is not None and not tenant_rows:
            if version and version != entry[0].version:
                _not_found(lang, "version")
            return builtin_payload()

        if module is None:
            _require_store(lang)  # → 503（与旧行为一致：既无内置也无存储）
        live = _store_read(module, "get_live", db, tenant_id, flow_id, lang=lang)
        row: dict[str, Any] | None = None
        resolved_view = view
        fallback = ""

        if view == "version":
            if not version:
                _raise(
                    "invalid_input", 422, lang,
                    zh="view=version 时必须提供 version。",
                    en="view=version requires the version parameter.",
                    field="version",
                )
            row = _store_read(module, "get_version", db, tenant_id, flow_id,
                              version, lang=lang)
            if row is None and entry is not None and version == entry[0].version:
                # 租户副本存在时，显式点名内置版本仍可读内置原版（只读）。
                return builtin_payload()
        elif view == "published":
            published = str((live or {}).get("published_version") or "")
            if published:
                row = _store_read(module, "get_version", db, tenant_id, flow_id,
                                  published, lang=lang)
            if row is None:
                row = _store_read(module, "get_version", db, tenant_id, flow_id,
                                  "", lang=lang)
                resolved_view = "draft"
                fallback = ("published_version_missing" if published
                            else "no_published_version")
        else:  # draft
            pick = next((item for item in tenant_rows
                         if str(item.get("status")) == "draft"), None)
            if pick is None and tenant_rows:
                pick = tenant_rows[0]
                fallback = "no_draft_version"
            if pick is None:
                _not_found(lang)
            row = _store_read(module, "get_version", db, tenant_id, flow_id,
                              str(pick.get("version") or ""), lang=lang)
        if row is None:
            _not_found(lang)
        flow = _flow_from_row(row, lang)
        return {
            "flow": flow,
            "source": "tenant",
            "row": row,
            "live": live,
            "version": flow.version,
            "status": str(row.get("status") or "draft"),
            "maturity": str(row.get("maturity") or "draft"),
            "persisted": True,
            "layout_hash": str(row.get("layout_hash") or ""),
            "updated_at": str(row.get("created_at") or ""),
            "pack_version": str(row.get("pack_version") or ""),
            "view": view,
            "resolved_view": resolved_view,
            "fallback_reason": fallback,
            "pack_id": flow.pack_id,
        }

    def _versions_block(module, p, flow: PackFlow, resolved: dict[str, Any],
                        lang: str) -> dict[str, str]:
        if resolved["source"] == "builtin":
            return {"latest": flow.version, "published": "", "shadow": ""}
        if module is None:
            return {"latest": resolved["version"], "published": "", "shadow": ""}
        rows = _store_read(module, "list_versions", db, p.tenant_id, flow.flow_id,
                           lang=lang, default=[]) or []
        live = resolved.get("live") or {}
        return {
            "latest": str(rows[0].get("version") or "") if rows else resolved["version"],
            "published": str(live.get("published_version") or ""),
            "shadow": str(live.get("shadow_version") or ""),
        }

    # ===================================================================
    # 4.1 GET /api/playbooks —— 列表（内置 + 本租户）
    # ===================================================================
    @app.get("/api/playbooks")
    async def playbook_list(request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        # 契约参数名是 pack_id；任务书写的 `pack` 作为同义别名接受。
        pack_id = str(request.query_params.get("pack_id")
                      or request.query_params.get("pack") or "").strip()
        status_filter = _enum_param(request, "status", STATUSES, None, lang)
        maturity_filter = _enum_param(request, "maturity", MATURITIES, None, lang)
        sort = _enum_param(request, "sort", ("updated", "flow_id", "status"), "updated", lang)
        include_builtin = _bool_param(request, "include_builtin", True, lang)
        include_archived = _bool_param(request, "include_archived", False, lang)
        q = str(request.query_params.get("q") or "").strip()
        if len(q) > MAX_Q_CHARS:
            _raise(
                "invalid_input", 422, lang,
                zh=f"q 最长 {MAX_Q_CHARS} 个字符。",
                en=f"q must be at most {MAX_Q_CHARS} characters.",
                field="q",
            )
        limit = _limit(request, lang)
        offset = _offset(request, lang)

        snapshot = _builtin_snapshot()
        module = _store(lang)
        items: list[dict[str, Any]] = []
        store_errors: list[dict[str, str]] = []
        tenant_rows = (_store_read(module, "list_flows", db, p.tenant_id, lang=lang, default=[]) or []
                       if module is not None else [])
        # 租户副本优先：同名内置行不再重复列（否则列表里同一 flow_id 出现两张卡）；
        # 内置原版仍可在 `GET /{flow_id}/versions` 与 `?view=version&version=<内置>` 里读到。
        shadowed = {str(row.get("flow_id") or "") for row in tenant_rows}

        if include_builtin:
            for flow, updated_at, _pack in snapshot["flows"].values():
                if flow.flow_id in shadowed:
                    continue
                if status_filter and status_filter != "published":
                    continue
                if maturity_filter and maturity_filter != "draft":
                    continue
                items.append(_flow_summary(
                    flow, source="builtin", status="published", maturity="draft",
                    latest_version=flow.version, live_version=flow.version,
                    published_version="", shadow_version="", persisted=False,
                    updated_at=updated_at,
                ))

        if module is not None:
            for row in tenant_rows:
                flow_id = str(row.get("flow_id") or "")
                status = str(row.get("status") or "")
                maturity = str(row.get("maturity") or "")
                if not include_archived and status == "archived":
                    continue
                if status_filter and status != status_filter:
                    continue
                if maturity_filter and maturity != maturity_filter:
                    continue
                latest = str(row.get("latest_version") or "")
                version_row = _store_read(module, "get_version", db, p.tenant_id, flow_id,
                                          latest, lang=lang) if latest else None
                if version_row is None:
                    version_row = _store_read(module, "get_version", db, p.tenant_id, flow_id,
                                              "", lang=lang)
                if version_row is None:
                    continue
                try:
                    flow = _flow_from_row(version_row, lang)
                except api_error:
                    # 单行 IR 损坏不该让整个列表 500；如实列进 store_errors 再跳过。
                    store_errors.append({"flow_id": flow_id, "code": "stored_ir_invalid"})
                    continue
                published = str(row.get("published_version") or "")
                items.append(_flow_summary(
                    flow, source="tenant", status=status or "draft",
                    maturity=maturity or "draft", latest_version=latest or flow.version,
                    live_version=published or latest or flow.version,
                    published_version=published,
                    shadow_version=str(row.get("shadow_version") or ""),
                    persisted=True,
                    updated_at=str(row.get("updated_at") or version_row.get("created_at") or ""),
                    pack_version=str(row.get("pack_version") or ""),
                ))

        if pack_id:
            items = [item for item in items if item["pack_id"] == pack_id]
        if q:
            needle = q.lower()
            items = [
                item for item in items
                if needle in item["flow_id"].lower()
                or needle in item["display_name"]["zh"].lower()
                or needle in item["display_name"]["en"].lower()
                or needle in item["description_zh"].lower()
                or needle in item["description_en"].lower()
            ]
        if sort == "flow_id":
            items.sort(key=lambda item: item["flow_id"])
        elif sort == "status":
            items.sort(key=lambda item: (item["status"], item["flow_id"]))
        else:
            items.sort(key=lambda item: (item["updated_at"], item["flow_id"]), reverse=True)

        total = len(items)
        page = items[offset:offset + limit]
        next_cursor = _cursor_encode(offset + limit) if offset + limit < total else None
        return lang_response(request, {
            "items": page,
            "next_cursor": next_cursor,
            "total": total,
            "store": _store_status(module),
            "builtin_errors": list(snapshot["errors"]),
            "store_errors": store_errors,
        }, p)

    # ===================================================================
    # 4.2 GET /api/playbooks/packs —— 可承载 Playbook 的包
    # ===================================================================
    @app.get("/api/playbooks/packs")
    async def playbook_packs(request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        kind_filter = _enum_param(request, "kind", ("execution", "workflow", "hybrid"), None, lang)
        include_deprecated = _bool_param(request, "include_deprecated", True, lang)
        has_playbook_filter = _bool_param(request, "has_playbook", False, lang)
        only_has_playbook = request.query_params.get("has_playbook") not in (None, "")
        limit = _limit(request, lang)
        offset = _offset(request, lang)

        snapshot = _builtin_snapshot()
        items: list[dict[str, Any]] = []
        warnings: list[dict[str, str]] = []

        try:
            from ..packs.builtin import manifests as builtin_manifests  # noqa: PLC0415

            builtin_manifests_list, manifest_errors = builtin_manifests.build_all_report()
            for item in manifest_errors:
                # 单包声明失败要指名道姓地报出来，否则表现为"所有包都消失了"（040 T003）。
                warnings.append({
                    "code": "builtin_manifest_failed",
                    "zh": f"内置包 {item['pack_id']} 的声明读取失败：{item['error']}",
                    "en": f"Builtin pack {item['pack_id']} manifest failed: {item['error']}",
                })
        except Exception as exc:  # noqa: BLE001 - 包清单读不出来要如实说
            builtin_manifests_list = []
            warnings.append({
                "code": "builtin_manifests_unavailable",
                "zh": f"内置包清单读取失败：{type(exc).__name__}",
                "en": f"Reading builtin pack manifests failed: {type(exc).__name__}",
            })
        for manifest in builtin_manifests_list:
            data = manifest.model_dump(mode="json")
            pack_id = str(data.get("pack_id") or "")
            playbook_ref = str(data.get("playbook_ref") or "")
            matched = next(((flow_id, updated_at) for flow_id, (flow, updated_at, owner)
                            in snapshot["flows"].items() if owner == pack_id), None)
            has_playbook = matched is not None or bool(playbook_ref)
            items.append({
                "pack_id": pack_id,
                "version": str(data.get("version") or ""),
                "kind": str(data.get("kind") or ""),
                "analysis_mode": str(data.get("analysis_mode") or ""),
                "maturity": str(data.get("maturity") or ""),
                "source": "builtin",
                "deprecated": False,
                "warnings": [],
                "playbook_ref": playbook_ref,
                "agent_policy_ref": str(data.get("agent_policy_ref") or ""),
                "playbook_ref_ok": bool(playbook_ref),
                "has_playbook": has_playbook,
                "playbook_flow_id": matched[0] if matched else "",
                "playbook_source": "builtin" if matched else "",
            })

        installed: list[dict[str, Any]] = []
        try:
            installed = pack_loader.list_installed(
                tenant_id=p.tenant_id, db=db, include_deprecated=include_deprecated)
        except Exception as exc:  # noqa: BLE001 - 已安装包表读失败不得冒充“没装包”
            warnings.append({
                "code": "pack_installations_unavailable",
                "zh": f"已安装包清单读取失败（{type(exc).__name__}）；外部包未列出。",
                "en": f"Reading installed packs failed ({type(exc).__name__}); external packs are not listed.",
            })
        for row in installed:
            pack_id = str(row.get("pack_id") or "")
            version = str(row.get("version") or "")
            playbook_ref = ""
            playbook_flow_id = ""
            playbook_source = ""
            item_warnings: list[str] = []
            try:
                resolved = pack_loader.resolve_pack(pack_id, tenant_id=p.tenant_id, db=db)
                manifest = resolved["manifest"]
                item_warnings = list(resolved.get("warnings") or [])
                playbook_ref = str(getattr(manifest, "playbook_ref", "") or "")
                pack_dir = pack_loader.packs_root() / p.tenant_id / pack_id / version
                ref_payload = pack_loader.playbook_ref_payload(manifest, pack_dir)
                if not ref_payload.get("ok", True):
                    playbook_ref = str(ref_payload.get("ref") or playbook_ref)
                elif playbook_ref and ref_payload.get("exists"):
                    try:
                        installed_flow = playbook_loader.load_from_pack(pack_dir, playbook_ref)
                        playbook_flow_id = installed_flow.flow_id
                        playbook_source = "pack"
                    except playbook_loader.PlaybookError as exc:
                        item_warnings.append(f"playbook_invalid:{exc.code}")
            except Exception as exc:  # noqa: BLE001 - 坏包要显式警告，不当成没有
                item_warnings.append(f"pack_load_failed:{getattr(exc, 'code', type(exc).__name__)}")
            items.append({
                "pack_id": pack_id,
                "version": version,
                "kind": str(row.get("kind") or ""),
                "analysis_mode": "",
                "maturity": str(row.get("maturity") or ""),
                "source": "external",
                "deprecated": bool(row.get("deprecated")),
                "warnings": item_warnings,
                "playbook_ref": playbook_ref,
                "agent_policy_ref": "",
                "playbook_ref_ok": bool(playbook_ref),
                "has_playbook": bool(playbook_flow_id),
                "playbook_flow_id": playbook_flow_id,
                "playbook_source": playbook_source,
            })

        if kind_filter:
            items = [item for item in items if item["kind"] == kind_filter]
        if only_has_playbook:
            items = [item for item in items if bool(item["has_playbook"]) == has_playbook_filter]
        if not include_deprecated:
            items = [item for item in items if not item["deprecated"]]
        items.sort(key=lambda item: (item["source"] != "builtin", item["pack_id"]))
        total = len(items)
        page = items[offset:offset + limit]
        next_cursor = _cursor_encode(offset + limit) if offset + limit < total else None
        return lang_response(request, {
            "items": page,
            "next_cursor": next_cursor,
            "total": total,
            "warnings": warnings,
        }, p)

    # ===================================================================
    # 4.3 GET /api/playbooks/node-types —— 节点目录
    # ===================================================================
    @app.get("/api/playbooks/node-types")
    async def playbook_node_types(request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        group_filter = str(request.query_params.get("group") or "").strip()
        health_filter = _enum_param(
            request, "health", ("ready", "degraded", "unavailable", "unknown"), None, lang)
        l_filter = _enum_param(request, "l_tier", ("L0", "L1", "L2", "L3a", "L4"), None, lang)
        cost_filter = _enum_param(request, "cost_tier", ("zero", "compute", "token"), None, lang)
        q = str(request.query_params.get("q") or "").strip()
        if len(q) > MAX_Q_CHARS:
            _raise(
                "invalid_input", 422, lang,
                zh=f"q 最长 {MAX_Q_CHARS} 个字符。",
                en=f"q must be at most {MAX_Q_CHARS} characters.",
                field="q",
            )
        limit = _limit(request, lang)
        offset = _offset(request, lang)

        descriptors = node_registry.register_builtin_nodes()
        handlers = set(node_adapters.list_handlers())
        groups = sorted({item.group for item in descriptors})
        if group_filter and group_filter not in groups:
            _raise(
                "validation_failed", 400, lang,
                zh=f"group 只接受 {','.join(groups)}。",
                en=f"group accepts only {','.join(groups)}.",
                field="group",
            )
        items: list[dict[str, Any]] = []
        for descriptor in descriptors:
            if group_filter and descriptor.group != group_filter:
                continue
            if health_filter and descriptor.health != health_filter:
                continue
            if l_filter and descriptor.l_tier != l_filter:
                continue
            if cost_filter and descriptor.cost_tier != cost_filter:
                continue
            if q and q.lower() not in descriptor.type.lower() \
                    and q.lower() not in descriptor.display_name.zh.lower() \
                    and q.lower() not in descriptor.display_name.en.lower():
                continue
            items.append({
                **descriptor.model_dump(mode="json"),
                "handler_registered": descriptor.type in handlers,
            })
        items.sort(key=lambda item: item["type"])
        total = len(items)
        page = items[offset:offset + limit]
        next_cursor = _cursor_encode(offset + limit) if offset + limit < total else None
        return lang_response(request, {
            "registry_version": "nodes@1",
            "observed_at": now_iso(),
            "groups": groups,
            "items": page,
            "next_cursor": next_cursor,
            "total": total,
            "handlers_registered": sorted(handlers),
        }, p)

    # ===================================================================
    # 4.5 GET /api/playbooks/{flow_id} —— 读取一份 IR
    # ===================================================================
    @app.get("/api/playbooks/{flow_id}")
    async def playbook_detail(request: Request, flow_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        _require_flow_id(flow_id, lang)
        view = _enum_param(request, "view", VIEWS, "published", lang)
        version = str(request.query_params.get("version") or "").strip()
        if version and not VERSION_RE.match(version):
            _raise(
                "validation_failed", 400, lang,
                zh="version 必须是 x.y.z。",
                en="version must look like x.y.z.",
                field="version",
            )
        if view == "version" and not version:
            _raise(
                "invalid_input", 422, lang,
                zh="view=version 时必须提供 version。",
                en="view=version requires the version parameter.",
                field="version",
            )
        include_graph = _bool_param(request, "include_graph", True, lang)

        resolved = _resolve(flow_id, version=version, view=str(view), lang=lang,
                            tenant_id=p.tenant_id)
        flow: PackFlow = resolved["flow"]
        headers = _etag_headers(flow, resolved["status"], resolved["maturity"])
        cached = _not_modified(request, flow, headers)
        if cached is not None:
            return cached
        probe = _store(lang)
        module = probe if resolved["source"] == "tenant" else None
        payload = {
            "flow_id": flow.flow_id,
            "pack_id": flow.pack_id,
            "source": resolved["source"],
            "view": resolved["view"],
            "resolved_view": resolved["resolved_view"],
            "version": flow.version,
            "status": resolved["status"],
            "maturity": resolved["maturity"],
            "semantic_hash": flow.semantic_hash(),
            "layout_hash": resolved["layout_hash"],
            "claim_ceiling": flow.claim_ceiling,
            "persisted": resolved["persisted"],
            "pinned_hint": {
                "flow_id": flow.flow_id,
                "version": flow.version,
                "ir_hash": flow.semantic_hash(),
            },
            "versions": _versions_block(module, p, flow, resolved, lang),
            "ir": flow.model_dump(mode="json"),
        }
        if resolved["fallback_reason"]:
            payload["fallback_reason"] = resolved["fallback_reason"]
        if resolved["source"] == "builtin":
            payload["store"] = _store_status(probe)
        if include_graph:
            payload["graph"] = _graph_of(flow, lang)
        return lang_response(request, payload, p, headers=headers)

    # ===================================================================
    # 8.1 GET /api/playbooks/{flow_id}/versions —— 版本列表
    # ===================================================================
    @app.get("/api/playbooks/{flow_id}/versions")
    async def playbook_versions(request: Request, flow_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        _require_flow_id(flow_id, lang)
        status_filter = _enum_param(request, "status", STATUSES, None, lang)
        maturity_filter = _enum_param(request, "maturity", MATURITIES, None, lang)
        sort = _enum_param(request, "sort", ("created_desc", "version_desc"), "created_desc", lang)
        limit = _limit(request, lang)
        offset = _offset(request, lang)

        snapshot = _builtin_snapshot()
        entry = snapshot["flows"].get(flow_id)
        module = _store(lang) if entry is not None else _require_store(lang)
        tenant_rows = _store_read(module, "list_versions", db, p.tenant_id, flow_id,
                                  lang=lang, default=[]) if module is not None else []
        if entry is None and not tenant_rows:
            _not_found(lang)
        live = _store_read(module, "get_live", db, p.tenant_id, flow_id, lang=lang) \
            if module is not None else None

        items: list[dict[str, Any]] = []
        if entry is not None:
            flow, updated_at, _pack = entry
            items.append(_builtin_version_item(flow, updated_at))
        for row in tenant_rows:
            items.append(_version_row_item(row, live))
        if status_filter:
            items = [item for item in items if item["status"] == status_filter]
        if maturity_filter:
            items = [item for item in items if item["maturity"] == maturity_filter]
        if sort == "version_desc":
            items.sort(key=lambda item: [int(part) for part in item["version"].split(".")],
                       reverse=True)
        else:
            items.sort(key=lambda item: item["created_at"] or "", reverse=True)
        total = len(items)
        page = items[offset:offset + limit]
        next_cursor = _cursor_encode(offset + limit) if offset + limit < total else None
        return lang_response(request, {
            "flow_id": flow_id,
            "live": {
                "published_version": str((live or {}).get("published_version") or ""),
                "shadow_version": str((live or {}).get("shadow_version") or ""),
                "previous_version": str((live or {}).get("previous_version") or ""),
            },
            "items": page,
            "next_cursor": next_cursor,
            "total": total,
            "store": _store_status(module),
        }, p)

    # ===================================================================
    # 8.2 GET /api/playbooks/{flow_id}/versions/{version} —— 版本详情
    # ===================================================================
    @app.get("/api/playbooks/{flow_id}/versions/{version}")
    async def playbook_version_detail(request: Request, flow_id: str, version: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        _require_flow_id(flow_id, lang)
        if not VERSION_RE.match(str(version or "")):
            _raise(
                "validation_failed", 400, lang,
                zh="version 必须是 x.y.z。",
                en="version must look like x.y.z.",
                field="version",
            )
        include_ir = _bool_param(request, "include_ir", True, lang)
        include_graph = _bool_param(request, "include_graph", False, lang)

        snapshot = _builtin_snapshot()
        entry = snapshot["flows"].get(flow_id)
        module = _store(lang) if entry is not None else _require_store(lang)
        row: dict[str, Any] | None = None
        flow: PackFlow | None = None
        source = "builtin"
        updated_at = ""
        if entry is not None:
            builtin_flow, updated_at, _pack = entry
            if version == builtin_flow.version:
                flow = builtin_flow
                live = None
            else:
                if module is None:
                    _raise(
                        "db_unavailable", 503, lang,
                        zh="Playbook 存储层尚未就绪，无法读取租户版本。",
                        en="Playbook storage is not ready; tenant versions cannot be read.",
                    )
                row = _store_read(module, "get_version", db, p.tenant_id, flow_id, version,
                                  lang=lang)
                if row is None:
                    _not_found(lang, "version")
                source = "tenant"
        else:
            row = _store_read(module, "get_version", db, p.tenant_id, flow_id, version,
                              lang=lang)
            if row is None:
                _not_found(lang, "version")
            source = "tenant"
        if flow is None:
            flow = _flow_from_row(row, lang)  # type: ignore[arg-type]
        live = _store_read(module, "get_live", db, p.tenant_id, flow_id, lang=lang) \
            if (module is not None and source == "tenant") else None
        headers = _etag_headers(flow, str((row or {}).get("status") or "published"),
                                str((row or {}).get("maturity") or "draft"))
        cached = _not_modified(request, flow, headers)
        if cached is not None:
            return cached
        if row is not None:
            summary = _version_row_item(row, live)
        else:
            summary = _builtin_version_item(flow, updated_at)  # type: ignore[possibly-undefined]
        payload: dict[str, Any] = {
            "flow_id": flow.flow_id,
            "version": flow.version,
            "status": summary["status"],
            "maturity": summary["maturity"],
            "semantic_hash": flow.semantic_hash(),
            "layout_hash": summary["layout_hash"],
            "claim_ceiling": flow.claim_ceiling,
            "based_on_version": summary["based_on_version"],
            "changelog": summary["changelog"],
            "review": summary["review"],
            "eval": summary["eval"],
            "ir": flow.model_dump(mode="json") if include_ir else None,
            "graph": _graph_of(flow, lang) if include_graph else None,
            "immutable": True,
            "created_by": summary["created_by"],
            "created_at": summary["created_at"],
            "published_at": summary["published_at"],
            "archived_at": summary["archived_at"],
            "persisted": summary["persisted"],
            "source": source,
        }
        return lang_response(request, payload, p, headers=headers)

    # ===================================================================
    # 5.4 GET /api/playbooks/{flow_id}/text —— 由 IR 生成的 SOP 文本
    # ===================================================================
    @app.get("/api/playbooks/{flow_id}/text")
    async def playbook_text_endpoint(request: Request, flow_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        _require_flow_id(flow_id, lang)
        view = _enum_param(request, "view", VIEWS, "published", lang)
        version = str(request.query_params.get("version") or "").strip()
        if version and not VERSION_RE.match(version):
            _raise(
                "validation_failed", 400, lang,
                zh="version 必须是 x.y.z。",
                en="version must look like x.y.z.",
                field="version",
            )
        section = _enum_param(request, "section", playbook_text.SECTIONS, "all", lang)
        if view == "version" and not version:
            _raise(
                "invalid_input", 422, lang,
                zh="view=version 时必须提供 version。",
                en="view=version requires the version parameter.",
                field="version",
            )
        resolved = _resolve(flow_id, version=version, view=str(view), lang=lang,
                            tenant_id=p.tenant_id)
        flow: PackFlow = resolved["flow"]
        rendered = playbook_text.render_text(flow, lang, section or "all")
        headers = _etag_headers(flow, resolved["status"], resolved["maturity"])
        cached = _not_modified(request, flow, headers)
        if cached is not None:
            return cached
        accept = str(request.headers.get("Accept") or "")
        if "application/json" in accept:
            return lang_response(request, {
                "flow_id": flow.flow_id,
                "version": flow.version,
                "section": section,
                "generated_from": {
                    "semantic_hash": flow.semantic_hash(),
                    "generator": GENERATOR,
                },
                "source": resolved["source"],
                "persisted": resolved["persisted"],
                "text": rendered,
            }, p, headers=headers)
        return PlainTextResponse(rendered, headers=headers)

    # ===================================================================
    # 5.2 POST /api/playbooks/{flow_id}/validate —— 校验 + SOP lint
    # ===================================================================
    @app.post("/api/playbooks/{flow_id}/validate")
    async def playbook_validate_endpoint(request: Request, flow_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        _require_flow_id(flow_id, lang)
        body = await _body(request, lang)
        view = _enum_param(request, "view", ("draft", "published"), "draft", lang) or "draft"
        include_lint = _bool_param(request, "include_lint", True, lang)
        ir = body.get("ir")

        snapshot = _builtin_snapshot()
        entry = snapshot["flows"].get(flow_id)
        module = _store(lang)
        tenant_rows = ((_store_read(module, "list_versions", db, p.tenant_id, flow_id,
                                    lang=lang, default=[]) or [])
                       if module is not None else [])
        # 租户副本优先（与 `_resolve` 一致）：只有"纯内置"才走只读校验分支。
        builtin_only = entry is not None and not tenant_rows
        if builtin_only:
            if ir is not None:
                audit(request, "playbook_builtin_write", p=p, target=flow_id,
                      result="rejected", detail="builtin_readonly:validate_with_ir")
                _raise(
                    "builtin_readonly", 403, lang,
                    zh="内置 Playbook 只读：不能对内置 flow 提交修改后的 IR 做校验。"
                       "请先 POST /api/playbooks 创建租户副本。",
                    en="Builtin Playbooks are read-only: a modified IR cannot be validated "
                       "against a builtin flow. Create a tenant copy first.",
                    required_role="admin",
                )
            flow = entry[0]
        else:
            resolved = _resolve(flow_id, version="", view=str(view), lang=lang,
                                tenant_id=p.tenant_id)
            if ir is not None:
                if not isinstance(ir, dict):
                    _raise(
                        "invalid_input", 422, lang,
                        zh="body.ir 必须是完整 PackFlow 对象。",
                        en="body.ir must be a full PackFlow object.",
                        field="ir",
                    )
                flow = _parse_ir(ir, flow_id, lang)
            else:
                flow = resolved["flow"]

        semantic_hash = flow.semantic_hash()
        _check_if_match(request, semantic_hash, lang)
        issues, lint = _merged_issues(flow, include_lint=include_lint)
        missing = _bilingual_missing(flow)
        capabilities = _capability_summary(flow)
        headers = _etag_headers(flow)
        return lang_response(request, {
            "flow_id": flow.flow_id,
            "version": flow.version,
            "semantic_hash": semantic_hash,
            "publishable": _publishable(issues),
            "counters": _counters(issues),
            "issues": issues,
            "lint": lint,
            "bilingual": {"ok": not missing, "missing": missing},
            "capabilities": capabilities,
            # 本版本不做高风险参数扫描/二次确认（写接口未实现），字段留空不造假。
            "high_risk": [],
            "confirmations": [],
            "persisted": not builtin_only,
            "source": "builtin" if builtin_only else "tenant",
        }, p, headers=headers)

    # ===================================================================
    # 5.3 POST /api/playbooks/{flow_id}/dry-run —— 零 token 预演
    # ===================================================================
    @app.post("/api/playbooks/{flow_id}/dry-run")
    async def playbook_dry_run(request: Request, flow_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        _require_role(p, "author", lang)
        _require_flow_id(flow_id, lang)
        body = await _body(request, lang)
        version = str(body.get("version") or "").strip()
        if version and not VERSION_RE.match(version):
            _raise(
                "validation_failed", 400, lang,
                zh="version 必须是 x.y.z。",
                en="version must look like x.y.z.",
                field="version",
            )
        face = str(body.get("face") or "pipeline").strip()
        if face not in FACES:
            _raise(
                "validation_failed", 400, lang,
                zh=f"face 只接受 {','.join(FACES)}。",
                en=f"face accepts only {','.join(FACES)}.",
                field="face",
            )

        resolved = _resolve(
            flow_id, version=version,
            view="version" if version else "published", lang=lang, tenant_id=p.tenant_id)
        flow: PackFlow = resolved["flow"]

        video_id = str(body.get("sample_video_id") or body.get("video_id") or "").strip()
        video: dict[str, Any] | None = None
        if video_id:
            video = repo.get_video(db, p.tenant_id, video_id, p.user_id)
            if not video:
                _not_found(lang, "video_id")
        time_range = body.get("time_range") or {}
        if time_range and not isinstance(time_range, dict):
            _raise(
                "invalid_input", 422, lang,
                zh="time_range 必须是 {start_s, end_s} 对象。",
                en="time_range must be a {start_s, end_s} object.",
                field="time_range",
            )
        if isinstance(time_range, dict) and time_range:
            try:
                start_s = float(time_range.get("start_s"))
                end_s = float(time_range.get("end_s"))
            except (TypeError, ValueError):
                _raise(
                    "validation_failed", 400, lang,
                    zh="time_range.start_s / end_s 必须是数字。",
                    en="time_range.start_s / end_s must be numbers.",
                    field="time_range",
                )
            if start_s < 0 or end_s <= start_s:
                _raise(
                    "validation_failed", 400, lang,
                    zh="time_range 必须满足 0 ≤ start_s < end_s。",
                    en="time_range must satisfy 0 ≤ start_s < end_s.",
                    field="time_range",
                )
            duration = float((video or {}).get("duration_s") or 0)
            if duration and end_s > duration + 0.5:
                _raise(
                    "invalid_input", 422, lang,
                    zh=f"end_s={end_s} 超出视频时长 {duration}。",
                    en=f"end_s={end_s} exceeds the video duration {duration}.",
                    field="time_range",
                )

        plan = playbook_compile.compile_flow(flow)
        estimated = _estimate(flow)
        budget = _budget_check(flow, estimated)
        blocked = _blocked_nodes(flow, lang)
        model_node_ids = [node.id for node in flow.nodes
                          if node.model.tier != "none" or node.operator in ("model", "agent")]
        issues, _lint = _merged_issues(flow, include_lint=True)
        return lang_response(request, {
            "flow_id": flow.flow_id,
            "version": flow.version,
            "source": resolved["source"],
            "face": face,
            "structure_only": video_id == "",
            "plan": plan.as_dict(),
            "estimated": estimated,
            "budget_check": budget,
            # 超预算**不拒绝**：dry-run 不执行，只把超限如实列出来（选择 warn 语义）。
            "budget_policy": "warn",
            "budget_note": {
                "zh": "预算是硬上限；超预算时预演只警告（warn），不执行也不截断。",
                "en": "Budgets are hard caps; when exceeded, dry-run only warns and neither executes nor truncates.",
            },
            "cache": {
                "hits": [],
                "misses": [node.id for node in topological_order(flow)],
                "basis": "no_cache_index",
            },
            "blocked": blocked,
            "skipped_by_dry_run": model_node_ids,
            "warnings": _dry_run_warnings(flow, estimated, budget, blocked),
            # 零 token 的硬证据：预演不会调用模型，也不会开始真实视频分析。
            "zero_token": True,
            "model_calls": 0,
            "tokens": {"in": 0, "out": 0},
            "validation": {
                "publishable": _publishable(issues),
                "counters": _counters(issues),
            },
        }, p)

    # ===================================================================
    # 4.4 POST /api/playbooks —— 从内置包创建租户草稿副本
    # ===================================================================
    @app.post("/api/playbooks")
    async def playbook_create(request: Request):
        p = principal_of(request)
        lang = lang_of(request, p)
        _require_role(p, "author", lang)
        body = await _body(request, lang)
        pack_id = str(body.get("pack_id") or "").strip()
        if not re.match(r"^[a-z][a-z0-9_]{2,31}$", pack_id):
            _raise(
                "validation_failed", 400, lang,
                zh="pack_id 必须是 3–32 位小写字母/数字/下划线。",
                en="pack_id must be 3–32 lowercase letters, digits or underscores.",
                field="pack_id",
            )
        display_name = _optional_localized(body, "display_name", lang, limit=120)
        description = _optional_localized(body, "description", lang, limit=400)

        snapshot = _builtin_snapshot()
        matches = [entry for entry in snapshot["flows"].values() if entry[2] == pack_id]
        if not matches:
            # 不区分「别的租户的包」与「没有这个包」（同形 404）。
            _not_found(lang, "pack_id")
        builtin_flow = matches[0][0]
        flow_id = str(body.get("flow_id") or builtin_flow.flow_id).strip()
        _require_flow_id(flow_id, lang)

        module = _require_store(lang)
        existing = _tenant_versions(module, p.tenant_id, flow_id, lang)
        if existing:
            _raise(
                "playbook_exists", 409, lang,
                zh=f"本租户已有 {flow_id}（最新 {existing[0].get('version')}），版本不可覆盖。",
                en=f"This tenant already has {flow_id} (latest {existing[0].get('version')}); "
                   "versions are immutable.",
                existing_version=str(existing[0].get("version") or ""),
            )
        created = _copy_builtin(module, p, request, builtin_flow, flow_id=flow_id,
                                display_name=display_name, description=description,
                                reason="create", lang=lang)
        flow: PackFlow = created["flow"]
        issues, _lint = _merged_issues(flow)
        shadowed = flow_id == builtin_flow.flow_id
        payload: dict[str, Any] = {
            "flow_id": flow.flow_id,
            "pack_id": flow.pack_id,
            "version": flow.version,
            "status": "draft",
            "maturity": "draft",
            "semantic_hash": flow.semantic_hash(),
            "layout_hash": "",
            "claim_ceiling": flow.claim_ceiling,
            "based_on_version": builtin_flow.version,
            "created_at": str(created["row"].get("created_at") or ""),
            "created_by": p.user_id,
            "persisted": True,
            "source": "tenant",
            "shadowed_by_builtin": shadowed,
            "ir": flow.model_dump(mode="json"),
            "issues": issues,
            "publishable": _publishable(issues),
        }
        if shadowed:
            payload["notes"] = [{
                "code": "same_flow_id_as_builtin",
                "zh": f"该 flow_id 与内置 Playbook 同名：读接口现在优先返回本租户副本；"
                      f"内置原版（{builtin_flow.version}）仍可用 "
                      f"`?view=version&version={builtin_flow.version}` 只读对照。",
                "en": f"This flow_id equals a builtin Playbook. Reads now prefer this tenant copy; "
                      f"the builtin original ({builtin_flow.version}) stays readable via "
                      f"`?view=version&version={builtin_flow.version}`. ",
            }]
        return lang_response(request, payload, p, status=201,
                             headers=_etag_headers(flow, "draft", "draft"))

    # ===================================================================
    # 5.1 PUT /api/playbooks/{flow_id}/draft —— 保存草稿（If-Match 必填）
    # ===================================================================
    @app.put("/api/playbooks/{flow_id}/draft")
    async def playbook_save_draft(request: Request, flow_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        _require_role(p, "author", lang)
        _require_flow_id(flow_id, lang)
        module = _store(lang)
        if flow_id in _builtin_snapshot()["flows"]:
            # 内置文件本身永远不可写；但若本租户已有同名副本，写的是**租户行**（读接口也
            # 已经租户优先），否则这个 flow 会"读得到、改不了"。
            tenant_rows = (_tenant_versions(module, p.tenant_id, flow_id, lang)
                           if module is not None else [])
            if not tenant_rows:
                audit(request, "playbook_builtin_write", p=p, target=flow_id,
                      result="rejected", detail="builtin_readonly:save_draft")
                _raise(
                    "builtin_readonly", 403, lang,
                    zh="内置 Playbook 只读：不能把修改后的 IR 写回内置 flow。"
                       "请先 POST /api/playbooks 创建租户副本（或先用 harness 自动复制）。",
                    en="Builtin Playbooks are read-only: a modified IR cannot be written to a "
                       "builtin flow. Create a tenant copy first (harness auto-copies one).",
                    required_role="admin",
                )
        body = await _body(request, lang)
        ir = body.get("ir")
        if not isinstance(ir, dict):
            _raise(
                "invalid_input", 422, lang,
                zh="body.ir 必须是完整 PackFlow 对象（不是 patch）。",
                en="body.ir must be a full PackFlow object (not a patch).",
                field="ir",
            )
        if module is None:
            module = _require_store(lang)
        current = _tenant_draft(module, p.tenant_id, flow_id, lang)
        if current is None:
            _not_found(lang)
        current_flow: PackFlow = current["flow"]
        current_hash = current["hash"]
        _require_if_match(request, current_hash, lang)
        body_hash = str(body.get("base_semantic_hash") or "").strip()
        if body_hash and body_hash != current_hash:
            _raise(
                "playbook_stale_draft", 409, lang,
                zh="body.base_semantic_hash 与当前草稿不一致：草稿已被改过，请重新读取。",
                en="body.base_semantic_hash does not match the current draft; reload before retrying.",
                your_semantic_hash=body_hash,
                current_semantic_hash=current_hash,
            )
        try:
            flow = PackFlow.model_validate(ir)
        except ValidationError as exc:
            _raise(
                "invalid_input", 422, lang,
                zh="IR 不合法，见 details.issues。",
                en="The IR is invalid; see details.issues.",
                issues=_validation_issues(exc),
            )
        if flow.flow_id != flow_id:
            _raise(
                "invalid_patch", 422, lang,
                zh=f"IR.flow_id={flow.flow_id!r} 与路径 {flow_id!r} 不一致。",
                en="IR.flow_id does not match the path flow_id.",
                field="flow_id",
            )
        headers = _etag_headers(flow, "draft", "draft")
        old_ir = current_flow.model_dump(mode="json")
        new_ir = flow.model_dump(mode="json")
        if flow.semantic_hash() == current_hash:
            # 只有布局/无变化：不产生新语义版本（spec Edge Cases）。
            issues, _lint = _merged_issues(current_flow)
            return lang_response(request, {
                "flow_id": flow_id,
                "version": current["version"],
                "status": str(current["row"].get("status") or "draft"),
                "semantic_hash": current_hash,
                "layout_hash": str(current["row"].get("layout_hash") or ""),
                "version_created": False,
                "based_on_version": str(current["row"].get("based_on_version") or ""),
                "issues": issues,
                "publishable": _publishable(issues),
                "high_risk": [],
                "ir": new_ir,
            }, p, headers=_etag_headers(current_flow, "draft", "draft"))
        if _version_key(flow.version) <= _version_key(current["version"]):
            _raise(
                "version_not_increasing", 409, lang,
                zh=f"新版本号 {flow.version} 必须严格大于当前 {current['version']}。",
                en=f"The new version {flow.version} must be strictly greater than {current['version']}.",
                current_version=current["version"],
                requested_version=flow.version,
            )
        changelog = _optional_localized(body, "changelog", lang, limit=400) or {
            "zh": "手动保存草稿", "en": "Manual draft save"}
        issues, _lint = _merged_issues(flow)
        risks = playbook_patch.high_risk_of_diff(playbook_patch.diff(old_ir, new_ir))
        row = _save_version(module, p, flow=flow, changelog=changelog,
                            based_on_version=current["version"], lang=lang)
        audit(request, "playbook_draft_saved", p=p, target=flow_id,
              detail=f"{current['version']} -> {flow.version} (created_by={p.user_id})")
        return lang_response(request, {
            "flow_id": flow_id,
            "version": flow.version,
            "status": "draft",
            "semantic_hash": flow.semantic_hash(),
            "layout_hash": str(row.get("layout_hash") or ""),
            "version_created": True,
            "based_on_version": current["version"],
            "created_at": str(row.get("created_at") or ""),
            "issues": issues,
            "publishable": _publishable(issues),
            "high_risk": risks,
            "ir": new_ir,
        }, p, headers=headers)

    # ===================================================================
    # 7.1 POST /api/playbooks/{flow_id}/harness/instructions
    # ===================================================================
    @app.post("/api/playbooks/{flow_id}/harness/instructions")
    async def playbook_harness_instructions(request: Request, flow_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        _require_role(p, "author", lang)
        _require_flow_id(flow_id, lang)
        body = await _body(request, lang)
        instruction = str(body.get("instruction") if body.get("instruction") is not None
                          else (body.get("text") or "")).strip()
        if not instruction:
            _raise(
                "invalid_input", 422, lang,
                zh="instruction 不能为空：请说清改哪个节点、改成什么。",
                en="instruction must not be empty: say which node to change and how.",
                field="instruction",
            )
        if len(instruction) > 800:
            _raise(
                "invalid_input", 422, lang,
                zh="instruction 最长 800 字符。",
                en="instruction is limited to 800 characters.",
                field="instruction",
            )
        scope = str(body.get("scope") or "flow").strip()
        if scope != "flow" and not (scope.startswith("node:") and scope[len("node:"):].strip()):
            _raise(
                "validation_failed", 400, lang,
                zh="scope 只接受 `flow` 或 `node:<id>`。",
                en="scope accepts only `flow` or `node:<id>`.",
                field="scope",
            )
        max_ops = body.get("max_ops", 8)
        if isinstance(max_ops, bool) or not isinstance(max_ops, int) or not 1 <= max_ops <= 16:
            _raise(
                "invalid_input", 422, lang,
                zh="max_ops 必须是 1–16 的整数。",
                en="max_ops must be an integer between 1 and 16.",
                field="max_ops",
            )
        module = _require_store(lang)
        current = _current_draft(module, p, request, flow_id, lang, auto_copy=True)
        flow: PackFlow = current["flow"]
        current_hash = current["hash"]
        base_version = _require_version(str(body.get("base_version") or "").strip(),
                                        "base_version", lang)
        base_hash = str(body.get("base_semantic_hash") or "").strip()
        # 内置 flow 首次 harness：服务端刚把内置复制成 v<内置+1>，请求里的基准是
        # 用户看到的内置版本。副本就是从那份内置 IR 派生的，所以**接受来源内置为基准**
        # （只在这条"本次请求触发自动复制"的路径上），否则前端只能靠 409 自愈。
        accepted_version = flow.version
        accepted_hash = current_hash
        origin_version = str(current.get("origin_version") or "")
        origin_hash = str(current.get("origin_hash") or "")
        auto_copied = bool(current.get("created"))
        if base_version and base_version != accepted_version:
            if not (auto_copied and base_version == origin_version):
                _raise(
                    "playbook_stale_draft", 409, lang,
                    zh=f"base_version={base_version} 不是当前草稿 {flow.version}；请重新读取。",
                    en=f"base_version={base_version} is not the current draft {flow.version}; reload.",
                    current_version=flow.version,
                    current_semantic_hash=current_hash,
                )
        if base_hash and base_hash != accepted_hash:
            if not (auto_copied and base_hash == origin_hash):
                _raise(
                    "playbook_stale_draft", 409, lang,
                    zh="base_semantic_hash 与当前草稿不一致：草稿已被改过，请重新读取。",
                    en="base_semantic_hash does not match the current draft; reload before retrying.",
                    current_version=flow.version,
                    current_semantic_hash=current_hash,
                )
        if scope.startswith("node:"):
            scoped = scope[len("node:"):].strip()
            if flow.node(scoped) is None:
                _raise(
                    "validation_failed", 400, lang,
                    zh=f"scope 指向的节点 {scoped!r} 不存在。",
                    en=f"scope points at a missing node {scoped!r}.",
                    field="scope",
                    node_id=scoped,
                )
        job = playbook_harness.run_job(
            db, tenant_id=p.tenant_id, user_id=p.user_id, flow=flow,
            instruction=instruction, base_version=accepted_version,
            base_semantic_hash=accepted_hash, scope=scope, max_ops=int(max_ops),
        )
        audit(request, "playbook_harness_instruction", p=p, target=flow_id,
              result=str(job.get("status") or ""),
              detail=f"job={job.get('job_id')} engine={job.get('engine')} "
                     f"code={(job.get('error') or {}).get('code') or ''}")
        payload = {
            **job,
            "semantic_hash": current_hash,
            "draft_created": auto_copied,
            # 前端据此把基准同步到服务端草稿（version + semantic_hash），
            # 下一次指令/apply 就不会再撞 stale。
            "auto_copied": auto_copied,
            "origin_version": origin_version,
            "engine": str(job.get("engine") or playbook_harness.ENGINE),
        }
        return lang_response(request, payload, p, status=201)

    # ===================================================================
    # 7.2 GET /api/playbooks/{flow_id}/harness/jobs/{job_id}
    # ===================================================================
    @app.get("/api/playbooks/{flow_id}/harness/jobs/{job_id}")
    async def playbook_harness_job(request: Request, flow_id: str, job_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        _require_role(p, "author", lang)
        _require_flow_id(flow_id, lang)
        module = _require_store(lang)
        row = _store_read(module, "get_job", db, p.tenant_id, p.user_id, job_id, lang=lang)
        if row is None or str(row.get("flow_id") or "") != flow_id:
            # 别人的作业 / 不存在 / flow 不匹配：完全同形。
            _not_found(lang, "job_id")
        job = playbook_harness.job_view(row)
        return lang_response(request, {**job, **_apply_blockers(job, module, p, lang)}, p)

    # ===================================================================
    # 7.3 POST /api/playbooks/{flow_id}/harness/jobs/{job_id}/apply
    # ===================================================================
    @app.post("/api/playbooks/{flow_id}/harness/jobs/{job_id}/apply")
    async def playbook_harness_apply(request: Request, flow_id: str, job_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        _require_role(p, "author", lang)
        _require_flow_id(flow_id, lang)
        body = await _body(request, lang)
        module = _require_store(lang)
        row = _store_read(module, "get_job", db, p.tenant_id, p.user_id, job_id, lang=lang)
        if row is None or str(row.get("flow_id") or "") != flow_id:
            _not_found(lang, "job_id")
        job = playbook_harness.job_view(row)
        base_hash = str(job.get("base_semantic_hash") or "")
        _require_if_match(request, base_hash, lang)
        requested = _require_version(str(body.get("version") or "").strip(), "version", lang)
        changelog = _optional_localized(body, "changelog", lang, limit=400) or {
            "zh": str((job.get("summary") or {}).get("zh") or "应用 harness 补丁"),
            "en": str((job.get("summary") or {}).get("en") or "Apply harness patch"),
        }

        # 重复 apply = 幂等重放：先判「已应用」，否则当前哈希校验必然对不上。
        if job.get("status") == "applied":
            applied = str(job.get("applied_version") or "")
            if requested and requested != applied:
                _raise(
                    "job_already_applied", 409, lang,
                    zh=f"该作业已应用到 {applied}；请求的 {requested} 是另一版，请发起新指令。",
                    en=f"This job was applied as {applied}; requesting {requested} needs a new job.",
                    applied_version=applied, requested_version=requested,
                )
            version_row = _store_read(module, "get_version", db, p.tenant_id, flow_id,
                                      applied, lang=lang) if applied else None
            if version_row is None:
                _not_found(lang, "version")
            applied_flow = _flow_from_row(version_row, lang)
            replay_issues, _lint = _merged_issues(applied_flow)
            return lang_response(request, {
                "flow_id": flow_id,
                "version": applied,
                "status": str(version_row.get("status") or "draft"),
                "semantic_hash": applied_flow.semantic_hash(),
                "layout_hash": str(version_row.get("layout_hash") or ""),
                "based_on_version": str(version_row.get("based_on_version") or ""),
                "job_id": job_id,
                "job_status": "applied",
                "proposed_version": str(job.get("proposed_version") or ""),
                "applied_version": applied,
                "idempotent_replay": True,
                "issues": replay_issues,
                "publishable": _publishable(replay_issues),
                "high_risk": job.get("high_risk") or [],
                "diff": job.get("diff") or {},
                "dry_run": {"structure_only": True, "zero_token": True, "model_calls": 0,
                            "tokens": {"in": 0, "out": 0}},
                "ir": applied_flow.model_dump(mode="json"),
            }, p, headers=_etag_headers(applied_flow, "draft", "draft"))

        if job.get("status") != "succeeded":
            _raise(
                "job_not_applicable", 409, lang,
                zh=f"作业状态是 {job.get('status')}，只有 succeeded 才能应用。",
                en=f"Job status is {job.get('status')}; only succeeded can be applied.",
                job_status=str(job.get("status") or ""),
            )
        if playbook_harness.expired(job):
            _raise(
                "job_expired", 409, lang,
                zh=f"作业已过期（{job.get('expires_at')}），请重新发起指令。",
                en="The job has expired; start a new instruction.",
                expires_at=str(job.get("expires_at") or ""),
            )
        current = _tenant_draft(module, p.tenant_id, flow_id, lang)
        if current is None:
            _not_found(lang)
        current_hash = current["hash"]
        if current_hash != base_hash:
            _raise(
                "playbook_stale_draft", 409, lang,
                zh="当前草稿已不是该作业的基准版本：内容被改过，请重新发起指令。",
                en="The current draft is no longer the job's base version; start a new instruction.",
                your_semantic_hash=base_hash,
                current_semantic_hash=current_hash,
            )
        target = str(job.get("proposed_version") or "")
        if not target:
            _raise(
                "job_not_applicable", 409, lang,
                zh="作业没有算出 proposed_version，无法生成新版本。",
                en="The job has no proposed_version; no new version can be created.",
                job_status=str(job.get("status") or ""),
            )
        if requested and requested != target:
            _raise(
                "version_mismatch", 409, lang,
                zh=f"请求的 {requested} 与作业 proposed_version {target} 不一致。",
                en=f"Requested {requested} does not match the job's proposed_version {target}.",
                requested_version=requested, proposed_version=target,
            )
        if _version_key(target) <= _version_key(current["version"]):
            _raise(
                "version_not_increasing", 409, lang,
                zh=f"新版本 {target} 必须严格大于当前 {current['version']}。",
                en=f"The new version {target} must be strictly greater than {current['version']}.",
                current_version=current["version"], proposed_version=target,
            )
        current_flow: PackFlow = current["flow"]
        current_ir = current_flow.model_dump(mode="json")
        ops = list((job.get("patch") or {}).get("ops") or [])
        if not ops:
            _raise(
                "invalid_patch", 422, lang,
                zh="该作业没有可应用的 ops（补丁为空）。",
                en="The job carries no ops; there is nothing to apply.",
            )
        try:
            candidate_ir, ui = playbook_patch.apply_ops_with_ui(current_ir, ops)
        except playbook_patch.PatchError as exc:
            _raise(
                "invalid_patch", 422, lang,
                zh=exc.detail_zh, en=exc.detail_en,
                patch_code=exc.code, **exc.details,
            )
        candidate_ir["version"] = target
        try:
            candidate = PackFlow.model_validate(candidate_ir)
        except ValidationError as exc:
            _raise(
                "validation_failed", 422, lang,
                zh="应用补丁后的 IR 不合法，见 details.issues。",
                en="The IR after applying the patch is invalid; see details.issues.",
                issues=_validation_issues(exc),
            )
        issues, _lint = _merged_issues(candidate)
        issues = [*issues, *((job.get("patch") or {}).get("warnings") or [])]
        if not _publishable(issues):
            _raise(
                "validation_failed", 422, lang,
                zh="应用补丁后校验未通过（有阻断问题），本次没有生成版本。",
                en="Validation fails after applying the patch; no version was created.",
                issues=issues,
            )
        new_row = _save_version(module, p, flow=candidate, changelog=changelog,
                                based_on_version=str(job.get("base_version") or ""), lang=lang)
        module.update_job(db, job_id, tenant_id=p.tenant_id, user_id=p.user_id,
                          status="applied", applied_version=target,
                          applied_at=now_iso(), ended_at=now_iso())
        confirmed = bool(body.get("confirm_high_risk")) or bool(
            str(request.headers.get("X-Playbook-Confirm") or "").strip())
        module.write_audit(
            db, tenant_id=p.tenant_id, flow_id=flow_id, action="harness_applied",
            actor=str(p.user.get("username") or p.user_id), version=target,
            before={"version": job.get("base_version"), "semantic_hash": base_hash},
            after={"version": target, "semantic_hash": candidate.semantic_hash()},
            detail={"job_id": job_id, "ops": ops, "high_risk": job.get("high_risk") or [],
                    "confirm_high_risk": confirmed, "engine": job.get("engine")},
        )
        audit(request, "playbook_harness_applied", p=p, target=flow_id,
              detail=f"job={job_id} {job.get('base_version')} -> {target}")
        preview = playbook_compile.dry_run(candidate)
        return lang_response(request, {
            "flow_id": flow_id,
            "version": target,
            "status": "draft",
            "semantic_hash": candidate.semantic_hash(),
            "layout_hash": str(new_row.get("layout_hash") or ""),
            "based_on_version": str(job.get("base_version") or ""),
            "job_id": job_id,
            "job_status": "applied",
            "proposed_version": target,
            "applied_version": target,
            "idempotent_replay": False,
            "high_risk": job.get("high_risk") or [],
            "high_risk_confirmed": confirmed,
            "diff": job.get("diff") or {},
            "issues": issues,
            "publishable": _publishable(issues),
            "dry_run": {
                "structure_only": True,
                "zero_token": True,
                "model_calls": 0,
                "tokens": {"in": 0, "out": 0},
                "order": preview["order"],
                "levels": preview["levels"],
                "ir_hash": preview["ir_hash"],
            },
            "ui": ui,
            "ir": candidate.model_dump(mode="json"),
        }, p, headers=_etag_headers(candidate, "draft", "draft"))

    # ===================================================================
    # 7.4 POST /api/playbooks/{flow_id}/harness/jobs/{job_id}/cancel
    # ===================================================================
    @app.post("/api/playbooks/{flow_id}/harness/jobs/{job_id}/cancel")
    async def playbook_harness_cancel(request: Request, flow_id: str, job_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        _require_role(p, "author", lang)
        _require_flow_id(flow_id, lang)
        body = await _body(request, lang)
        reason = str(body.get("reason") or "").strip()
        if len(reason) > 200:
            _raise(
                "invalid_input", 422, lang,
                zh="reason 最长 200 字符。",
                en="reason is limited to 200 characters.",
                field="reason",
            )
        module = _require_store(lang)
        row = _store_read(module, "get_job", db, p.tenant_id, p.user_id, job_id, lang=lang)
        if row is None or str(row.get("flow_id") or "") != flow_id:
            _not_found(lang, "job_id")
        job = playbook_harness.job_view(row)
        if job.get("status") in ("applied", "canceled", "failed", "expired"):
            _raise(
                "invalid_state_transition", 409, lang,
                zh=f"作业已到终态（{job.get('status')}），不能再取消。",
                en=f"The job is already terminal ({job.get('status')}) and cannot be canceled.",
                job_status=str(job.get("status") or ""),
            )
        canceled_at = now_iso()
        updated = module.update_job(db, job_id, tenant_id=p.tenant_id, user_id=p.user_id,
                                    status="canceled", cancel_reason=reason,
                                    ended_at=canceled_at)
        if updated is None:  # pragma: no cover - 刚读到，理论上不会消失
            _not_found(lang, "job_id")
        audit(request, "playbook_harness_canceled", p=p, target=flow_id,
              detail=f"job={job_id} from={job.get('status')} reason={reason[:80]}")
        return lang_response(request, {
            "job": playbook_harness.job_view(updated),
            "canceled_at": canceled_at,
            "reason": reason,
        }, p)

    # ===================================================================
    # 8.3 GET /api/playbooks/{flow_id}/diff?from=&to= —— 版本语义 diff
    # ===================================================================
    @app.get("/api/playbooks/{flow_id}/diff")
    async def playbook_diff(request: Request, flow_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        _require_flow_id(flow_id, lang)
        from_version = _require_version(
            str(request.query_params.get("from") or "").strip(), "from", lang)
        to_version = _require_version(
            str(request.query_params.get("to") or "").strip(), "to", lang)
        if not from_version or not to_version:
            _raise(
                "validation_failed", 400, lang,
                zh="from 与 to 都必须给出（x.y.z）。",
                en="Both from and to are required (x.y.z).",
                field="from" if not from_version else "to",
            )
        module = _store(lang)
        snapshot = _builtin_snapshot()

        def load(version: str) -> tuple[PackFlow, dict[str, str]]:
            row = _store_read(module, "get_version", db, p.tenant_id, flow_id, version,
                              lang=lang) if module is not None else None
            if row is not None:
                flow = _flow_from_row(row, lang)
                return flow, {"version": flow.version,
                              "semantic_hash": flow.semantic_hash(), "source": "tenant"}
            entry = snapshot["flows"].get(flow_id)
            if entry is not None and version == entry[0].version:
                builtin = entry[0]
                return builtin, {"version": builtin.version,
                                 "semantic_hash": builtin.semantic_hash(), "source": "builtin"}
            _not_found(lang, "version")

        before, before_meta = load(from_version)
        after, after_meta = load(to_version)
        entries = playbook_patch.diff(before.model_dump(mode="json"),
                                      after.model_dump(mode="json"))
        risks = playbook_patch.high_risk_of_diff(entries)
        return lang_response(request, {
            "flow_id": flow_id,
            "from": before_meta,
            "to": after_meta,
            "diff": entries,
            "high_risk": risks,
        }, p)

    return None


__all__ = ["mount_playbooks_api"]
