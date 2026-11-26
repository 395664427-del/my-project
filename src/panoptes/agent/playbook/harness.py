"""一句话改 IR：规则解析 + 五阶段作业（030 T075 / 契约 §7.0.1–§7.0.4）。

边界（先读这一段）
------------------
- **规则解析，不调用模型**：`engine="rule_based"`、`model_name=""`、tokens 恒为 0。
  响应里不得出现"模型已生成"之类的话；`model.used_model` 永远是 `False`。
- 只产出 **ops（数据）**：不执行任意代码、不发 HTTP、不读写仓库文件（FR-031 / SC-009）。
  instruction 是不可信输入，只当匹配素材，不参与 SQL/路径/命令拼接。
- **不发布、不移 live 指针**（FR-032）：本模块只做到"补丁可应用"（`succeeded`），
  apply 与版本落库在 `platform/playbooks_api.py`。
- 规则覆盖（中英）：
  `rename`（改标题）、`set acceptance/rationale`、`set checkpoint`（人工确认）、
  `remove`（删叶子）、`add`（新增节点，id=`<最后终端>_confirm` 等）、`reorder`（只动展示顺序）。
  认不出来的指令返回 `status="unsupported"`，**不返回空 ops 当成功**。

五阶段（`steps[]`，与 plan §12 逐字一致）：
`read_ir → generate_patch → validate → dry_run → diff`。
`succeeded` 只表示"补丁可应用"，不表示已应用、也不表示已发布。
"""

from __future__ import annotations

import re
import time
import uuid
from datetime import datetime, timedelta
from typing import Any

from pydantic import ValidationError

from ...capabilities import nodes as node_registry
from ...scenario.playbooks.schema import PackFlow, topological_order
from . import compile as playbook_compile
from . import lint as playbook_lint
from . import patch as patch_ops
from . import store as playbook_store
from . import validate as playbook_validate

ENGINE = "rule_based"
PROMPT_VERSION = "playbook-harness@1"
STAGES = ("read_ir", "generate_patch", "validate", "dry_run", "diff")
JOB_TTL_HOURS = 24
DEFAULT_MAX_OPS = 8
MAX_OPS_HARD = 16

#: 给前端的"能听懂什么"（双语，unsupported 时原样返回）。
SUPPORTED_INSTRUCTIONS: tuple[dict[str, str], ...] = (
    {"zh": "把最后的报告步骤改成需要人工确认",
     "en": "Require human confirmation on the final report step"},
    {"zh": "把 report 标题改成出报告",
     "en": "Rename report to a new label"},
    {"zh": "把 report 的 acceptance 改成必须人工复核",
     "en": "Set the acceptance text of report"},
    {"zh": "删除 X 节点",
     "en": "Remove a leaf node X"},
    {"zh": "增加一个 human.confirm 节点",
     "en": "Add a human.confirm node"},
    {"zh": "把 X 放到 Y 后面",
     "en": "Move X after Y (display order only)"},
)

#: 中文/英文词 → 注册表节点类型（"缺 type 映射返回 unsupported"）。
_NODE_TYPE_ALIASES: tuple[tuple[str, str], ...] = (
    ("人工确认", "human.confirm"),
    ("人工复核", "human.confirm"),
    ("人工审核", "human.confirm"),
    ("human confirm", "human.confirm"),
    ("human.checkpoint", "human.confirm"),
    ("目标检测", "detect.objects"),
    ("检测", "detect.objects"),
    ("detect", "detect.objects"),
    ("运动", "l0.motion"),
    ("motion", "l0.motion"),
    ("间隙", "measure.gap"),
    ("gap", "measure.gap"),
    ("测量", "measure.gap"),
    ("时间范围", "time.scope"),
    ("窗口", "time.scope"),
    ("time scope", "time.scope"),
    ("视频输入", "video.input"),
    ("video input", "video.input"),
    ("证据绑定", "evidence.bind"),
    ("证据", "evidence.bind"),
    ("evidence", "evidence.bind"),
    ("claim", "claim.emit"),
    ("结论", "claim.emit"),
    ("报告", "report.compose"),
    ("report", "report.compose"),
    ("取证", "agent.inspect_window"),
    ("inspect", "agent.inspect_window"),
)

_CLAUSE_SPLIT = re.compile(r"[，,；;。\n]|并(?=[把将改加删移标设做])|然后|再把|并且|(?:\band\b)|(?:\bthen\b)")
_CJK = re.compile(r"[\u4e00-\u9fff]")
_TARGET_TRIM = (
    (re.compile(r"^[把将给]\s*"), ""),
    (re.compile(r"^(?:the|a|an)\s+", re.I), ""),
    (re.compile(r"^(?:最后一个|最后一步|最后的|最后|末尾的|末尾|final\s+|last\s+)", re.I), ""),
    (re.compile(r"(?:这?一个|这?一步|那?一个|那?一步)?(?:的)?(?:节点|步骤|环节|那步|node|step)$", re.I), ""),
)


class _StageError(Exception):
    """五阶段中的一次失败（写进 job.steps[].error 与 error_code）。"""

    def __init__(self, code: str, detail_zh: str, detail_en: str = "",
                 details: dict[str, Any] | None = None) -> None:
        self.code = code
        self.detail_zh = detail_zh or code
        self.detail_en = detail_en or self.detail_zh
        self.details = dict(details or {})
        super().__init__(self.detail_zh)


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------
def _now() -> str:
    """平台统一时间戳（惰性导入，避免 `agent → platform` 的模块级依赖）。"""
    from ...platform.db import now_iso  # noqa: PLC0415 （见 store 同款说明）

    return now_iso()


def _expires_at(created_at: str) -> str:
    try:
        created = datetime.fromisoformat(created_at)
    except ValueError:  # pragma: no cover - now_iso 永远可解析
        return created_at
    return (created + timedelta(hours=JOB_TTL_HOURS)).isoformat(timespec="seconds")


def expired(row: dict[str, Any], *, now: datetime | None = None) -> bool:
    """作业是否过期（`expires_at` 缺失视为不过期——不编造）。"""
    raw = str((row or {}).get("expires_at") or "").strip()
    if not raw:
        return False
    try:
        deadline = datetime.fromisoformat(raw)
    except ValueError:
        return False
    return deadline <= (now or datetime.now().astimezone())


def _has_cjk(text: str) -> bool:
    return bool(_CJK.search(text or ""))


def _clauses(text: str) -> list[str]:
    parts = [part.strip() for part in _CLAUSE_SPLIT.split(text) if part and part.strip()]
    return parts or [text.strip()]


def _norm(text: str) -> str:
    return re.sub(r"[\u3000\t]+", " ", str(text or "")).strip()


def _catalog_names(node_type: str) -> tuple[str, str]:
    node_registry.register_builtin_nodes()
    descriptor = node_registry.get(node_type)
    if descriptor is None:
        return ("", "")
    return (descriptor.display_name.zh, descriptor.display_name.en)


def _last_node(flow: PackFlow) -> Any:
    order = topological_order(flow)
    return order[-1]


def _last_terminal(flow: PackFlow) -> Any:
    for node in reversed(topological_order(flow)):
        if node.type in patch_ops.PROTECTED_TERMINALS:
            return node
    return _last_node(flow)


def _node_names(node: Any) -> list[str]:
    names = [node.id, node.type, node.type.split(".")[-1]]
    if node.label is not None:
        names += [node.label.zh, node.label.en]
    zh, en = _catalog_names(node.type)
    names += [zh, en]
    return [name.lower() for name in names if name]


def _clean_target(token: str) -> str:
    text = str(token or "").strip().strip("“”\"'「」").strip()
    for pattern, replacement in _TARGET_TRIM:
        text = pattern.sub(replacement, text).strip()
    return text.strip().strip("的").strip()


def _match_target(flow: PackFlow, token: str) -> Any | None:
    """把"人话里的对象"映射到节点：id → 类型 → label → 注册表显示名 → 子串。"""
    raw = _clean_target(token)
    if not raw:
        return None
    low = raw.lower()
    by_id = {node.id: node for node in flow.nodes}
    if low in by_id:
        return by_id[low]
    exact = [node for node in flow.nodes if low in _node_names(node)]
    candidates = exact or [
        node for node in flow.nodes
        if len(low) >= 2 and any(low in name for name in _node_names(node))
    ]
    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0]
    terminals = [node for node in candidates if node.type in patch_ops.PROTECTED_TERMINALS]
    return (terminals or candidates)[0]


def _split_bilingual(text: str) -> tuple[str, str] | None:
    """`出报告 / Compose report` → (zh, en)；没有显式双语对返回 None。"""
    raw = str(text or "").strip()
    for separator in (" / ", "／", "｜", " | ", "/", "|"):
        if separator not in raw:
            continue
        left, right = (part.strip() for part in raw.split(separator, 1))
        if not left or not right:
            continue
        if _has_cjk(left) and not _has_cjk(right):
            return left, right
        if _has_cjk(right) and not _has_cjk(left):
            return right, left
    return None


def _bilingual(text: str, node: Any, field: str,
               warnings: list[dict[str, str]]) -> dict[str, str]:
    """生成 `{zh,en}`：显式双语对直接用；否则英文沿用原值（规则引擎不翻译，必须如实标注）。"""
    split = _split_bilingual(text)
    if split is not None:
        zh, en = split
        return {"zh": zh[:200], "en": en[:200]}
    zh = str(text or "").strip()
    existing = getattr(node, field, None)
    fallback_en = str(getattr(existing, "en", "") or "").strip()
    if not fallback_en:
        fallback_en = _catalog_names(node.type)[1] or node.type
    warnings.append({
        "code": "translation_missing",
        "node_id": node.id,
        "field": field,
        "zh": f"{node.id}.{field} 只给了中文；英文沿用原值（规则引擎不做翻译），需要的话请补英文。",
        "en": f"{node.id}.{field} was given in Chinese only; the English text is the previous value "
              "(the rule engine does not translate).",
    })
    return {"zh": zh[:200], "en": fallback_en[:200]}


def _label_for(node: Any, text: str, warnings: list[dict[str, str]]) -> dict[str, str]:
    split = _split_bilingual(text)
    if split is not None:
        return {"zh": split[0][:patch_ops.MAX_LABEL_CHARS], "en": split[1][:patch_ops.MAX_LABEL_CHARS]}
    name = str(text or "").strip()
    existing = node.label
    fallback_en = str(getattr(existing, "en", "") or "").strip() or _catalog_names(node.type)[1] or node.type
    warnings.append({
        "code": "translation_missing",
        "node_id": node.id,
        "field": "label",
        "zh": f"{node.id} 标题只给了中文；英文沿用现有名字 {fallback_en!r}（规则引擎不做翻译）。",
        "en": f"Only the Chinese label was provided for {node.id}; the English label stays {fallback_en!r} "
              "(the rule engine does not translate).",
    })
    return {"zh": name[:patch_ops.MAX_LABEL_CHARS], "en": fallback_en[:patch_ops.MAX_LABEL_CHARS]}


def _node_type_of(token: str) -> str | None:
    node_registry.register_builtin_nodes()
    raw = str(token or "").strip().strip("“”\"'「」").strip().lower()
    if not raw:
        return None
    if node_registry.get(raw) is not None:
        return raw
    for alias, node_type in _NODE_TYPE_ALIASES:
        if alias in raw:
            return node_type
    for descriptor in node_registry.list_nodes():
        names = (descriptor.display_name.zh.lower(), descriptor.display_name.en.lower())
        if raw in names or any(len(raw) >= 2 and raw in name for name in names):
            return descriptor.type
    return None


def _add_node_type(descriptor: Any) -> tuple[str, str]:
    """按节点所属组给出保守的 operator/layer（不猜模型档位）。"""
    group = str(getattr(descriptor, "group", ""))
    if group == "human":
        operator = "human"
    elif getattr(descriptor, "deterministic", True) is False:
        operator = "model"
    else:
        operator = "tool"
    layer = {
        "perception": "measurement",
        "measurement": "measurement",
        "skill": "measurement",
        "agent": "semantics",
    }.get(group, "free")
    return operator, layer


def _unique_id(flow: PackFlow, base: str) -> str:
    ids = {node.id for node in flow.nodes}
    candidate = base
    index = 2
    while candidate in ids:
        candidate = f"{base}_{index}"
        index += 1
    return candidate


# ---------------------------------------------------------------------------
# 规则
# ---------------------------------------------------------------------------
def _rule_remove(flow: PackFlow, clause: str) -> dict[str, Any] | None:
    low = clause.lower()
    if not any(word in low for word in ("删除", "删掉", "移除", "去掉", "remove", "delete")):
        return None
    match = re.search(
        r"(?:删除|删掉|移除|去掉|remove|delete)\s*(?:掉)?\s*(?:the\s+)?(?P<t>[^，,；;。\s]+)", clause, re.I)
    if match is None:
        return None
    node = _match_target(flow, match.group("t"))
    return {"op": "remove", "node_id": node.id} if node is not None else None


def _rule_add(flow: PackFlow, clause: str, warnings: list[dict[str, str]]) -> dict[str, Any] | None:
    low = clause.lower()
    if not any(word in low for word in ("增加", "新增", "添加", "插入", "加一个", "add", "insert")):
        return None
    match = re.search(
        r"(?:增加|新增|添加|插入|加)\s*(?:一个|一步|个)?\s*(?P<t>[a-zA-Z][\w.]*|[\u4e00-\u9fff]{2,12}?)"
        r"\s*(?:节点|步骤|node|step)", clause)
    if match is None:
        match = re.search(r"(?:add|insert)\s+(?:a|an|the)?\s*(?P<t>[\w.]+)\s*(?:node|step)?", clause, re.I)
    if match is None:
        return None
    token = match.group("t").strip()
    node_type = _node_type_of(token)
    if node_type is None:
        return None
    descriptor = node_registry.get(node_type)
    if descriptor is None:  # pragma: no cover - _node_type_of 已过滤
        return None
    operator, layer = _add_node_type(descriptor)
    anchor = _last_terminal(flow)
    suffix = "confirm" if node_type == "human.confirm" else node_type.split(".")[-1]
    node_id = _unique_id(flow, f"{anchor.id}_{suffix}")
    return {
        "op": "add",
        "node": {
            "id": node_id,
            "type": node_type,
            "operator": operator,
            "layer": layer,
            "needs": [anchor.id],
            "inputs": {},
            "params": {},
            "rationale": {
                "zh": f"在 {anchor.id} 之后插入 {node_type}：这一步是规则引擎按指令新增的，"
                      "用来补上「改完没人确认就结束」的口子。",
                "en": f"Insert {node_type} after {anchor.id}: the rule engine added this step from the "
                      "instruction so the flow does not end on the previous step alone.",
            },
            "acceptance": {
                "zh": f"{node_id} 产出的结果已记录，并与 {anchor.id} 的输出对齐。",
                "en": f"{node_id} records its result and stays aligned with the output of {anchor.id}.",
            },
        },
    }


def _rule_move(flow: PackFlow, clause: str) -> dict[str, Any] | None:
    low = clause.lower()
    if not any(word in low for word in ("放到", "移到", "排在", "挪到", "move", "after", "before")):
        return None
    match = re.search(
        r"(?:把|将)\s*(?P<a>[^，,；;。\s]+?)\s*(?:的)?\s*(?:节点|步骤)?\s*(?:放到|移到|排在|挪到)\s*"
        r"(?P<b>[^，,；;。\s]+?)\s*(?:的)?\s*(?:节点|步骤)?\s*(?:后面|之后|后|下面)", clause)
    if match is None:
        match = re.search(r"(?:move|put)\s+(?P<a>[\w.]+)\s+(?:to\s+)?(?:the\s+)?after\s+(?P<b>[\w.]+)",
                          clause, re.I)
    if match is None:
        # "把 X 放到最后 / 最前"（没有参照节点）
        single = re.search(r"(?:把|将)\s*(?P<a>[^，,；;。\s]+?)\s*(?:的)?\s*(?:节点|步骤)?\s*"
                           r"(?:放到|移到|排在|挪到)\s*(?:最)?(?P<where>后|前)", clause)
        if single is None:
            return None
        target = _match_target(flow, single.group("a"))
        if target is None:
            return None
        order = [node.id for node in topological_order(flow) if node.id != target.id]
        position = len(order) if single.group("where") == "后" else 0
        order.insert(position, target.id)
        return {"op": "reorder", "order": order}
    first = _match_target(flow, match.group("a"))
    second = _match_target(flow, match.group("b"))
    if first is None or second is None or first.id == second.id:
        return None
    order = [node.id for node in topological_order(flow) if node.id != first.id]
    order.insert(order.index(second.id) + 1, first.id)
    return {"op": "reorder", "order": order}


def _rule_rename(flow: PackFlow, clause: str, warnings: list[dict[str, str]]) -> dict[str, Any] | None:
    low = clause.lower()
    if not any(word in low for word in ("改名", "重命名", "标题", "名字", "名称", "标签", "rename", "label")):
        return None
    match = re.search(
        r"(?:把|将)\s*(?P<t>[^，,；;。]{0,40}?)\s*(?:的)?\s*(?:标题|名字|名称|标签|显示名)\s*"
        r"(?:改成|改为|设为|换成|变成|叫)\s*(?P<n>.+)", clause)
    if match is None:
        match = re.search(
            r"(?:把|将)\s*(?P<t>[^，,；;。]{0,40}?)\s*(?:改名|重命名|命名为|改名成|改名为)\s*"
            r"(?:成|为|叫)?\s*(?P<n>.+)", clause)
    if match is None:
        match = re.search(r"rename\s+(?P<t>[\w.]+)\s+(?:to|as)\s+(?P<n>.+)", clause, re.I)
    if match is None:
        return None
    token = match.group("t").strip()
    node = _match_target(flow, token) if token else _last_terminal(flow)
    if node is None:
        return None
    label_text = match.group("n").strip()
    if not label_text:
        return None
    return {"op": "rename", "node_id": node.id, "label": _label_for(node, label_text, warnings)}


def _rule_acceptance(flow: PackFlow, clause: str,
                     warnings: list[dict[str, str]]) -> dict[str, Any] | None:
    low = clause.lower()
    keywords = ("acceptance", "验收", "完成标准", "接受标准", "判据", "rationale", "理由")
    if not any(word in low for word in keywords):
        return None
    field = "rationale" if any(word in low for word in ("rationale", "理由", "动机")) else "acceptance"
    field_word = (r"rationale|理由|动机" if field == "rationale"
                  else r"acceptance|验收标准|验收|完成标准|接受标准|判据")
    match = re.search(
        rf"(?:把|将)\s*(?P<t>[^，,；;。]{{0,40}}?)\s*(?:的)?\s*(?:{field_word})\s*"
        r"(?:改成|改为|设为|换成|变成|写为)\s*(?P<v>.+)", clause, re.I)
    if match is None:
        match = re.search(rf"(?:set|update)?\s*(?P<t>[\w.]+)\s*(?:{field_word})\s*(?:to\s+)?[:：]\s*(?P<v>.+)",
                          clause, re.I)
    if match is None:
        match = re.search(rf"(?:set|update)\s+(?P<t>[\w.]+)\s*(?:{field_word})\s+to\s+(?P<v>.+)",
                          clause, re.I)
    if match is None:
        return None
    token = match.group("t").strip()
    node = _match_target(flow, token) if token else _last_terminal(flow)
    if node is None:
        return None
    value = match.group("v").strip()
    if not value:
        return None
    return {"op": "set", "node_id": node.id, "field": field,
            "value": _bilingual(value, node, field, warnings)}


def _rule_checkpoint(flow: PackFlow, clause: str) -> dict[str, Any] | None:
    low = clause.lower()
    keywords = ("人工确认", "人工审核", "人工复核", "人工介入", "需要确认", "需人工", "checkpoint",
                "human confirm", "human confirmation", "needs human", "require human")
    if not any(word in low for word in keywords):
        return None
    node = None
    match = re.search(r"(?:把|将|给)\s*(?P<t>[^，,；;。]{1,60}?)\s*(?:的)?\s*"
                      r"(?:改|设|加|标|做|变|弄|当)(?:成|为|上)?", clause)
    if match is not None:
        node = _match_target(flow, match.group("t"))
    if node is None:
        english = re.search(
            r"(?:add|set|mark|put)\s+(?:a\s+)?(?:human\s+confirmation|human\s+checkpoint|checkpoint)\s+"
            r"(?:to|on|for)\s+(?P<t>[\w.]+)", clause, re.I)
        if english is not None:
            node = _match_target(flow, english.group("t"))
    if node is None:
        english = re.search(r"(?:set|mark)\s+(?P<t>[\w.]+)\s+(?:to\s+)?(?:require|needs?)\s+human", clause,
                            re.I)
        if english is not None:
            node = _match_target(flow, english.group("t"))
    if node is None:
        node = _last_terminal(flow)
    return {"op": "set", "node_id": node.id, "field": "checkpoint", "value": True}


_RULES = (_rule_remove, _rule_add, _rule_move, _rule_rename, _rule_acceptance, _rule_checkpoint)


# ---------------------------------------------------------------------------
# 指令 → ops
# ---------------------------------------------------------------------------
def _scope_tree(flow: PackFlow, scope: str) -> tuple[set[str] | None, str]:
    """`scope=node:<id>` → 子树 id 集合；非法返回空集 + 原因。"""
    raw = str(scope or "flow").strip()
    if raw in ("", "flow"):
        return None, ""
    if not raw.startswith("node:"):
        return set(), "scope 只接受 `flow` 或 `node:<id>`"
    node_id = raw[len("node:"):].strip()
    if not node_id:
        return set(), "scope=node: 缺少节点 id"
    by_id = {node.id: node for node in flow.nodes}
    if node_id not in by_id:
        return set(), f"scope 指向的节点 {node_id!r} 不存在"
    allowed = {node_id}
    changed = True
    while changed:
        changed = False
        for node in flow.nodes:
            if node.id in allowed:
                continue
            if any(need in allowed for need in node.needs):
                allowed.add(node.id)
                changed = True
    return allowed, ""


def _unsupported(code: str, zh: str, en: str, **details: Any) -> dict[str, Any]:
    return {
        "status": "unsupported",
        "code": code,
        "detail_zh": zh,
        "detail_en": en,
        "supported": [dict(item) for item in SUPPORTED_INSTRUCTIONS],
        "ops": [],
        "warnings": [],
        "engine": ENGINE,
        "model": _model_block(),
        **details,
    }


def _model_block() -> dict[str, Any]:
    return {
        "model_name": "",
        "prompt_version": PROMPT_VERSION,
        "tokens_in": 0,
        "tokens_out": 0,
        "cost_usd": 0.0,
        "used_model": False,
    }


def _summary(ops: list[dict[str, Any]]) -> dict[str, str]:
    zh_parts: list[str] = []
    en_parts: list[str] = []
    for op in ops:
        name = str(op.get("op") or "")
        node_id = str(op.get("node_id") or (op.get("node") or {}).get("id") or "")
        if name == "rename":
            label = op.get("label") or {}
            zh_parts.append(f"把 {node_id} 的标题改成 {label.get('zh') or ''}")
            en_parts.append(f"rename {node_id} to {label.get('en') or ''}")
        elif name == "set":
            field = str(op.get("field") or "")
            if field == "checkpoint":
                zh_parts.append(f"给 {node_id} 加人工确认")
                en_parts.append(f"add a human checkpoint to {node_id}")
            elif field in ("acceptance", "rationale"):
                zh_parts.append(f"改 {node_id} 的 {field}")
                en_parts.append(f"update {field} of {node_id}")
            else:
                zh_parts.append(f"改 {node_id} 的 {field}")
                en_parts.append(f"set {field} of {node_id}")
        elif name == "add":
            node = op.get("node") or {}
            zh_parts.append(f"新增节点 {node.get('id')}（{node.get('type')}）")
            en_parts.append(f"add node {node.get('id')} ({node.get('type')})")
        elif name == "remove":
            zh_parts.append(f"删除节点 {node_id}")
            en_parts.append(f"remove node {node_id}")
        elif name == "reorder":
            zh_parts.append("调整展示顺序（不改 DAG）")
            en_parts.append("reorder display (DAG unchanged)")
    return {"zh": "；".join(zh_parts) or "没有可执行的补丁操作",
            "en": "; ".join(en_parts) or "No applicable patch operation"}


def propose(flow: PackFlow, instruction: str, *, scope: str = "flow",
            max_ops: int = DEFAULT_MAX_OPS) -> dict[str, Any]:
    """规则解析一句人话 → `{ops, summary, engine, model}`；认不出就明确 unsupported。"""
    if not isinstance(flow, PackFlow):
        raise TypeError("propose 需要 PackFlow")
    text = _norm(instruction)
    if not text:
        return _unsupported("empty_instruction", "指令为空：至少说清改哪个节点、改成什么",
                            "The instruction is empty; say which node to change and how")
    if len(text) > 800:
        return _unsupported("instruction_too_long", "指令最长 800 字符",
                            "The instruction is limited to 800 characters")
    try:
        limit = int(max_ops)
    except (TypeError, ValueError):
        limit = DEFAULT_MAX_OPS
    limit = max(1, min(limit, MAX_OPS_HARD))

    allowed, scope_error = _scope_tree(flow, scope)
    warnings: list[dict[str, str]] = []
    ops: list[dict[str, Any]] = []
    seen: set[str] = set()
    for clause in _clauses(text):
        for rule in _RULES:
            if rule in (_rule_rename, _rule_acceptance):
                op = rule(flow, clause, warnings)  # type: ignore[operator]
            elif rule is _rule_add:
                op = rule(flow, clause, warnings)  # type: ignore[operator]
            else:
                op = rule(flow, clause)  # type: ignore[operator]
            if op is None:
                continue
            marker = repr(sorted(op.items(), key=lambda item: item[0]))
            if marker in seen:
                continue
            seen.add(marker)
            ops.append(op)
            break

    if not ops:
        return _unsupported(
            "unsupported_instruction",
            f"这条指令没听懂：{text[:80]!r}。当前规则引擎只支持改名/改验收标准/加人工确认/"
            "删叶子节点/新增节点/调展示顺序这几类。",
            "The instruction was not understood. The rule engine currently supports rename, "
            "acceptance/rationale edits, human checkpoints, removing leaf nodes, adding nodes and "
            "display reordering.",
            instruction=text[:200],
        )

    if allowed is not None:
        out_of_scope = [
            op for op in ops
            if not _op_in_scope(op, allowed)
        ]
        if out_of_scope:
            return _unsupported(
                "scope_violation",
                f"补丁越出了 scope={scope} 的子树；越界操作 {[_op_node_id(op) for op in out_of_scope]} 已被拒绝。",
                "The patch steps outside the scoped subtree; out-of-scope operations were rejected.",
                scope=scope,
                ops=[],
            )

    if len(ops) > limit:
        return _unsupported(
            "too_many_ops",
            f"这条指令要产生 {len(ops)} 个操作，超过 max_ops={limit}；请拆成几条或显式放宽上限。",
            f"The instruction produces {len(ops)} operations, over max_ops={limit}.",
            count=len(ops),
            max_ops=limit,
        )

    return {
        "status": "ok",
        "engine": ENGINE,
        "model": _model_block(),
        "ops": ops,
        "summary": _summary(ops),
        "warnings": warnings,
        "scope": str(scope or "flow"),
    }


def _op_node_id(op: dict[str, Any]) -> str:
    return str(op.get("node_id") or (op.get("node") or {}).get("id") or "")


def _op_in_scope(op: dict[str, Any], allowed: set[str]) -> bool:
    name = str(op.get("op") or "")
    if name == "reorder":
        # reorder 必须给出全部节点，天然覆盖整张图 → 子树 scope 下不允许。
        return False
    node_id = _op_node_id(op)
    if node_id not in allowed:
        return False
    if name == "add":
        needs = (op.get("node") or {}).get("needs") or []
        return all(need in allowed for need in needs)
    return True


# ---------------------------------------------------------------------------
# 五阶段作业
# ---------------------------------------------------------------------------
def _step_begin(steps: list[dict[str, Any]], name: str) -> float:
    for step in steps:
        if step["name"] == name:
            step["status"] = "running"
            break
    return time.perf_counter()


def _step_finish(steps: list[dict[str, Any]], name: str, status: str,
                 started: float, error_code: str = "") -> None:
    for step in steps:
        if step["name"] != name:
            continue
        step["status"] = status
        step["latency_ms"] = max(0, int((time.perf_counter() - started) * 1000))
        if error_code:
            step["error"] = error_code
        break


def _pydantic_issues(exc: ValidationError) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []
    for item in exc.errors()[:50]:
        loc = [str(part) for part in (item.get("loc") or ())]
        path = ".".join(loc)
        message = str(item.get("msg") or item.get("type") or "")
        issues.append({
            "code": "ir_invalid",
            "severity": "error",
            "node_id": "",
            "port": "",
            "zh": f"IR 字段 {path} 不合法：{message}",
            "en": f"IR field {path} is invalid: {message}",
            "fix_hint": "",
        })
    return issues


def _flow_issues(flow: PackFlow) -> list[dict[str, Any]]:
    """`validate_flow` + `sop_lint` 的合并视图（同 code/node/port 去重）。"""
    merged: dict[tuple[str, str, str], dict[str, Any]] = {}
    for issue in [*playbook_validate.validate_flow(flow), *playbook_lint.sop_lint(flow)]:
        item = issue.as_dict()
        merged.setdefault((item["code"], item["node_id"], item["port"]), item)
    return sorted(merged.values(),
                  key=lambda item: (item["severity"] != "error", item["node_id"], item["code"]))


def _dry_block(flow: PackFlow) -> dict[str, Any]:
    preview = playbook_compile.dry_run(flow)
    return {
        "structure_only": True,
        "zero_token": True,
        "model_calls": 0,
        "tokens": {"in": 0, "out": 0},
        "order": preview["order"],
        "levels": preview["levels"],
        "ir_hash": preview["ir_hash"],
        "estimated": preview["estimated"],
        "blocked_by_missing_handler": preview["blocked_by_missing_handler"],
    }


def run_job(db, *, tenant_id: str, user_id: str, flow: PackFlow, instruction: str,
            base_version: str = "", base_semantic_hash: str = "", scope: str = "flow",
            max_ops: int = DEFAULT_MAX_OPS) -> dict[str, Any]:
    """跑完五阶段并把作业写进 `playbook_harness_jobs`；返回作业视图。

    同步执行（规则引擎是纯函数），但状态机与异步版本一致：`steps[]` 逐阶段写
    `pending/running/succeeded/failed`，失败停在对应阶段并带 `error_code`。
    `succeeded` 只表示"补丁可应用"，**不发布**。
    """
    if not isinstance(flow, PackFlow):
        raise TypeError("run_job 需要 PackFlow")
    steps: list[dict[str, Any]] = [
        {"name": name, "status": "pending", "latency_ms": 0} for name in STAGES
    ]
    job_id = f"hjb_{uuid.uuid4().hex}"
    created_at = _now()
    expires_at = _expires_at(created_at)
    status = "running"
    stage = "queued"
    model = _model_block()
    patch_payload: dict[str, Any] = {"ops": [], "summary": {"zh": "", "en": ""},
                                     "engine": ENGINE, "warnings": []}
    diff_payload: dict[str, Any] = {"base": {}, "candidate": {}, "entries": [],
                                    "high_risk": [], "ui": {}, "dry_run": {}}
    issues: list[dict[str, Any]] = []
    proposed_version = ""
    error_code = error_detail_zh = error_detail_en = ""
    current_hash = flow.semantic_hash()
    current_ir = flow.model_dump(mode="json")

    stage = STAGES[0]
    started = _step_begin(steps, stage)
    try:
        if base_version and str(base_version) != flow.version:
            raise _StageError(
                "stale_base",
                f"base_version={base_version!r} 不是当前草稿版本 {flow.version!r}",
                f"base_version={base_version!r} is not the current draft version {flow.version!r}",
                details={"current_version": flow.version},
            )
        if base_semantic_hash and str(base_semantic_hash) != current_hash:
            raise _StageError(
                "stale_base",
                "base_semantic_hash 与当前草稿语义哈希不一致（看着旧稿说新话）",
                "base_semantic_hash does not match the current draft; reload before retrying",
                details={"current_semantic_hash": current_hash},
            )
        _step_finish(steps, stage, "succeeded", started)

        stage = "generate_patch"
        started = _step_begin(steps, stage)
        proposal = propose(flow, instruction, scope=scope, max_ops=max_ops)
        if proposal.get("status") != "ok":
            raise _StageError(
                str(proposal.get("code") or "unsupported_instruction"),
                str(proposal.get("detail_zh") or ""),
                str(proposal.get("detail_en") or ""),
                details={"supported": proposal.get("supported") or []},
            )
        ops = list(proposal.get("ops") or [])
        model = dict(proposal.get("model") or model)
        patch_payload = {
            "ops": ops,
            "summary": proposal.get("summary") or {"zh": "", "en": ""},
            "engine": str(proposal.get("engine") or ENGINE),
            "warnings": list(proposal.get("warnings") or []),
            "scope": str(proposal.get("scope") or scope or "flow"),
        }
        _step_finish(steps, stage, "succeeded", started)

        stage = "validate"
        started = _step_begin(steps, stage)
        try:
            candidate_ir, ui = patch_ops.apply_ops_with_ui(current_ir, ops)
        except patch_ops.PatchError as exc:
            raise _StageError(exc.code, exc.detail_zh, exc.detail_en, details=exc.details) from exc
        try:
            candidate = PackFlow.model_validate(candidate_ir)
        except ValidationError as exc:
            issues = _pydantic_issues(exc)
            raise _StageError(
                "invalid_patch",
                f"补丁后 IR 不合法（{len(issues)} 项），见 issues",
                f"The patched IR is invalid ({len(issues)} issues); see issues",
                details={"issues": issues},
            ) from exc
        issues = [*_flow_issues(candidate), *patch_payload.get("warnings", [])]
        blocking = [item for item in issues if item.get("severity") == "error"]
        if blocking:
            raise _StageError(
                "validation_failed",
                f"补丁后校验有 {len(blocking)} 个阻断问题（见 issues）",
                f"The patched IR has {len(blocking)} blocking validation issues (see issues)",
                details={"issues": issues},
            )
        _step_finish(steps, stage, "succeeded", started)

        stage = "dry_run"
        started = _step_begin(steps, stage)
        dry_block = _dry_block(candidate)
        _step_finish(steps, stage, "succeeded", started)

        stage = "diff"
        started = _step_begin(steps, stage)
        entries = patch_ops.diff({**current_ir}, {**candidate_ir, "ui": ui})
        risks = patch_ops.high_risk(ops)
        try:
            proposed_version = patch_ops.bump_version(flow.version)
        except patch_ops.PatchError as exc:
            raise _StageError(exc.code, exc.detail_zh, exc.detail_en) from exc
        diff_payload = {
            "base": {"version": flow.version, "semantic_hash": current_hash},
            "candidate": {"version": proposed_version,
                          "semantic_hash": candidate.semantic_hash()},
            "entries": entries,
            "high_risk": risks,
            "ui": ui,
            "dry_run": dry_block,
        }
        _step_finish(steps, stage, "succeeded", started)
        status = "succeeded"
        stage = "done"
    except _StageError as exc:
        status = "failed"
        error_code = exc.code
        error_detail_zh = exc.detail_zh
        error_detail_en = exc.detail_en
        if exc.details.get("issues"):
            issues = exc.details["issues"]
        _step_finish(steps, stage, "failed", started, error_code=exc.code)
    except Exception as exc:  # noqa: BLE001 - 作业必须留痕，不能把内部错误变成 500
        status = "failed"
        error_code = "internal_error"
        error_detail_zh = f"harness 内部错误：{type(exc).__name__}"
        error_detail_en = f"Harness internal error: {type(exc).__name__}"
        _step_finish(steps, stage, "failed", started, error_code=error_code)

    row = playbook_store.save_job(
        db,
        job_id=job_id,
        tenant_id=tenant_id,
        user_id=user_id,
        flow_id=flow.flow_id,
        base_version=flow.version,
        base_semantic_hash=current_hash,
        instruction=str(instruction or ""),
        scope=str(scope or "flow"),
        status=status,
        stage=stage,
        steps=steps,
        patch=patch_payload,
        diff=diff_payload,
        issues=issues,
        summary_zh=str((patch_payload.get("summary") or {}).get("zh") or ""),
        summary_en=str((patch_payload.get("summary") or {}).get("en") or ""),
        proposed_version=proposed_version,
        model_name=str(model.get("model_name") or ""),
        prompt_version=str(model.get("prompt_version") or PROMPT_VERSION),
        error_code=error_code,
        error_detail_zh=error_detail_zh,
        error_detail_en=error_detail_en,
        expires_at=expires_at,
    )
    return job_view(row)


def job_view(row: dict[str, Any]) -> dict[str, Any]:
    """DB 行 → 对外的作业视图（`steps/patch/diff/issues` 已解析为结构）。"""
    row = dict(row or {})
    diff = row.get("diff") if isinstance(row.get("diff"), dict) else {}
    patch_payload = row.get("patch") if isinstance(row.get("patch"), dict) else {}
    error = None
    if row.get("error_code"):
        error = {
            "code": str(row.get("error_code") or ""),
            "detail_zh": str(row.get("error_detail_zh") or ""),
            "detail_en": str(row.get("error_detail_en") or ""),
        }
    return {
        "job_id": str(row.get("job_id") or ""),
        "flow_id": str(row.get("flow_id") or ""),
        "base_version": str(row.get("base_version") or ""),
        "base_semantic_hash": str(row.get("base_semantic_hash") or ""),
        "instruction": str(row.get("instruction") or ""),
        "scope": str(row.get("scope") or "flow"),
        "status": str(row.get("status") or ""),
        "stage": str(row.get("stage") or ""),
        "steps": row.get("steps") if isinstance(row.get("steps"), list) else [],
        "patch": patch_payload,
        "diff": diff,
        "issues": row.get("issues") if isinstance(row.get("issues"), list) else [],
        "summary": {"zh": str(row.get("summary_zh") or ""), "en": str(row.get("summary_en") or "")},
        "proposed_version": str(row.get("proposed_version") or ""),
        "applied_version": str(row.get("applied_version") or ""),
        "high_risk": diff.get("high_risk") if isinstance(diff.get("high_risk"), list) else [],
        "dry_run": diff.get("dry_run") if isinstance(diff.get("dry_run"), dict) else {},
        "model": {
            "model_name": str(row.get("model_name") or ""),
            "prompt_version": str(row.get("prompt_version") or PROMPT_VERSION),
            "tokens_in": int(row.get("tokens_in") or 0),
            "tokens_out": int(row.get("tokens_out") or 0),
            "cost_usd": float(row.get("cost_usd") or 0.0),
            "used_model": False,
        },
        "engine": str(patch_payload.get("engine") or ENGINE),
        "error": error,
        "created_at": str(row.get("created_at") or ""),
        "expires_at": str(row.get("expires_at") or ""),
        "applied_at": row.get("applied_at"),
        "cancel_reason": str(row.get("cancel_reason") or ""),
    }


__all__ = [
    "DEFAULT_MAX_OPS",
    "ENGINE",
    "JOB_TTL_HOURS",
    "MAX_OPS_HARD",
    "PROMPT_VERSION",
    "STAGES",
    "SUPPORTED_INSTRUCTIONS",
    "expired",
    "job_view",
    "propose",
    "run_job",
]
