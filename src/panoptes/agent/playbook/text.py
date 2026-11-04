"""SOP 五问文本：由 IR 生成，不手写第二份领域逻辑（030 T063 / FR-013）。

约束（与 spec/plan 对齐）：
- 所有事实都从 `PackFlow` 读；本模块不判断“对不对”（校验归 `validate.py` / `lint.py`），
  也不写任何领域结论（阈值/事件类型/处置建议只出现在 IR 里）。
- 双语取值走 `LocalizedText.for_lang`；标签文案同样 zh/en 双份。
- 缺字段时说“未声明”，不补默认值——这正是作者要看见的缺口。

生成器标识 `GENERATOR` 会随 API 响应返回（`generated_from.generator`），
用于证明文本来自 IR 而不是另一份手写 SOP。
"""

from __future__ import annotations

from ...scenario.playbooks.schema import PackFlow, PlaybookNode, topological_order

GENERATOR = "playbook-text@1"

#: `GET /text?section=` 支持的取值（`all` = 全部小节）。
SECTIONS = ("all", "scene", "steps", "evidence", "failure", "monitoring")

_CLAIM_CEILING = {
    "confirmed": {
        "zh": "confirmed（只允许测量/确定性路径给出确认结论）",
        "en": "confirmed (only measurement or deterministic paths may produce confirmed claims)",
    },
    "suspected": {
        "zh": "suspected（最多给出疑似结论）",
        "en": "suspected (claims stay at suspected at most)",
    },
    "observation": {
        "zh": "observation（只给观察描述）",
        "en": "observation (observation statements only)",
    },
}

_COVERAGE = {
    "none": {"zh": "无", "en": "none"},
    "index_only": {"zh": "仅索引", "en": "index only"},
    "fine": {"zh": "精看", "en": "fine"},
    "full": {"zh": "全量", "en": "full"},
}

_NEGATIVE_FINDINGS = {
    "required": {"zh": "必需", "en": "required"},
    "optional": {"zh": "可选", "en": "optional"},
    "none": {"zh": "不需要", "en": "not required"},
}

_FAILURE_ACTION = {
    "retry": {"zh": "重试", "en": "retry"},
    "degrade": {"zh": "降级", "en": "degrade"},
    "stop": {"zh": "终止", "en": "stop"},
    "ask_user": {"zh": "转人工", "en": "ask the operator"},
    "replan": {"zh": "重规划", "en": "replan"},
}

_HEADINGS = {
    "scene": {"zh": "什么场景", "en": "What scene"},
    "steps": {"zh": "怎么做（按依赖顺序）", "en": "How to run it (dependency order)"},
    "evidence": {"zh": "结论上限与证据", "en": "Claim ceiling and evidence"},
    "failure": {"zh": "出问题怎么办", "en": "What happens on failure"},
    "monitoring": {"zh": "监控与停机", "en": "Monitoring and stop conditions"},
    "limits": {"zh": "已知局限", "en": "Known limitations"},
}

#: `all` 输出的小节顺序（limits 只在 all 里出现，section 白名单不含它）。
_ORDER = ("scene", "steps", "evidence", "failure", "monitoring", "limits")


def _pick(table: dict[str, dict[str, str]], key: str, lang: str) -> str:
    item = table.get(str(key or ""))
    if not item:
        return str(key or "")
    return item["en" if lang == "en" else "zh"]


def _lang(lang: str) -> str:
    return "en" if str(lang or "").lower().startswith("en") else "zh"


def _join(items: list[str], lang: str) -> str:
    return (", " if lang == "en" else "、").join(items)


def _declared() -> dict[str, str]:
    return {"zh": "（未声明）", "en": "(not declared)"}


def _title(flow: PackFlow, lang: str) -> str:
    name = flow.display_name.for_lang(lang)
    return f"# {name}（{flow.flow_id}@{flow.version}）" if lang == "zh" \
        else f"# {name} ({flow.flow_id}@{flow.version})"


def _scene_body(flow: PackFlow, lang: str) -> list[str]:
    scenes = flow.applicable_scenes
    not_declared = _declared()[lang]
    lines: list[str] = []
    if lang == "zh":
        lines.append("场景类型：" + _join(scenes.scene_types, lang))
        lines.append("机位：" + (_join(scenes.camera_modes, lang) or not_declared))
        lines.append("昼夜：" + _join(scenes.day_night, lang))
        negatives = [item.for_lang(lang) for item in scenes.negatives]
        lines.append("不适用：" + ("；".join(negatives) if negatives else not_declared))
        examples = [item.for_lang(lang) for item in scenes.example_questions]
        lines.append("示例问法：" + ("；".join(examples) if examples else not_declared))
    else:
        lines.append("Scene types: " + _join(scenes.scene_types, lang))
        lines.append("Camera modes: " + (_join(scenes.camera_modes, lang) or not_declared))
        lines.append("Day/night: " + _join(scenes.day_night, lang))
        negatives = [item.for_lang(lang) for item in scenes.negatives]
        lines.append("Not applicable: " + ("; ".join(negatives) if negatives else not_declared))
        examples = [item.for_lang(lang) for item in scenes.example_questions]
        lines.append("Example questions: " + ("; ".join(examples) if examples else not_declared))
    return lines


def _node_model_line(node: PlaybookNode, lang: str) -> str:
    """只有声明了模型/agent 的节点才写这一行（事实来自 IR，不做 lint 判断）。"""
    if node.model.tier == "none" and node.operator not in ("model", "agent"):
        return ""
    if lang == "zh":
        return (f"   模型：档位 {node.model.tier}；最大调用 {node.model.max_calls}；"
                f"最大帧 {node.model.max_frames}；确定性：{'是' if node.model.deterministic else '否'}")
    return (f"   Model: tier {node.model.tier}; max calls {node.model.max_calls}; "
            f"max frames {node.model.max_frames}; deterministic: "
            f"{'yes' if node.model.deterministic else 'no'}")


def _steps_body(flow: PackFlow, lang: str) -> list[str]:
    not_declared = _declared()[lang]
    lines: list[str] = []
    for index, node in enumerate(topological_order(flow), start=1):
        lines.append(f"{index}. {node.id}（{node.type} / {node.operator} / {node.layer}）"
                     if lang == "zh"
                     else f"{index}. {node.id} ({node.type} / {node.operator} / {node.layer})")
        needs = _join(node.needs, lang) if node.needs else ("（起始步骤）" if lang == "zh" else "(starting step)")
        rationale = node.rationale.for_lang(lang) if node.rationale else not_declared
        acceptance = node.acceptance.for_lang(lang) if node.acceptance else not_declared
        if lang == "zh":
            lines.append(f"   依赖：{needs}（{node.order}）")
            lines.append(f"   为什么先做：{rationale}")
            lines.append(f"   做完的标准：{acceptance}")
            if node.checkpoint:
                lines.append("   人工确认：必须")
            if node.when:
                lines.append(f"   条件：{node.when}")
        else:
            lines.append(f"   Depends on: {needs} ({node.order})")
            lines.append(f"   Why here: {rationale}")
            lines.append(f"   Done when: {acceptance}")
            if node.checkpoint:
                lines.append("   Human confirmation: required")
            if node.when:
                lines.append(f"   Condition: {node.when}")
        model_line = _node_model_line(node, lang)
        if model_line:
            lines.append(model_line)
        if node.substeps:
            names = " → ".join(item.name.for_lang(lang) for item in node.substeps)
            lines.append(f"   内部步骤：{names}" if lang == "zh" else f"   Internal steps: {names}")
            for sub in node.substeps:
                why = sub.why.for_lang(lang) if sub.why else not_declared
                lines.append(f"     - {sub.id}：{sub.name.for_lang(lang)}（{why}）"
                             if lang == "zh"
                             else f"     - {sub.id}: {sub.name.for_lang(lang)} ({why})")
    return lines


def _evidence_body(flow: PackFlow, lang: str) -> list[str]:
    contract = flow.evidence_contract
    ceiling = _CLAIM_CEILING.get(flow.claim_ceiling, {"zh": flow.claim_ceiling, "en": flow.claim_ceiling})
    coverage = _pick(_COVERAGE, contract.min_coverage, lang)
    negative = _pick(_NEGATIVE_FINDINGS, contract.negative_findings, lang)
    fine = contract.fine_coverage_for_confirmed
    if lang == "zh":
        lines = [
            f"结论上限：{ceiling['zh']}",
            f"必需证据：{_join(contract.required_evidence, lang)}",
            f"覆盖下限：{coverage}；confirmed 精看覆盖：{'必须' if fine else '非必须'}",
            f"否定结论的负发现：{negative}",
            "输出：" + _join([f"{item.name}（{item.type}）" for item in flow.outputs], lang),
        ]
    else:
        lines = [
            f"Claim ceiling: {ceiling['en']}",
            f"Required evidence: {_join(contract.required_evidence, lang)}",
            f"Minimum coverage: {coverage}; fine coverage for confirmed: "
            f"{'required' if fine else 'not required'}",
            f"Negative findings for refutations: {negative}",
            "Outputs: " + _join([f"{item.name} ({item.type})" for item in flow.outputs], lang),
        ]
    return lines


def _failure_body(flow: PackFlow, lang: str) -> list[str]:
    lines: list[str] = []
    undeclared: list[str] = []
    for node in flow.nodes:
        policy = node.on_failure
        if policy is None:
            undeclared.append(node.id)
            continue
        action = f"{_pick(_FAILURE_ACTION, policy.action, lang)}（{policy.action}）" if lang == "zh" \
            else f"{_pick(_FAILURE_ACTION, policy.action, lang)} ({policy.action})"
        fallback = policy.fallback or ("（未声明）" if lang == "zh" else "(not declared)")
        report_to = policy.report_to or ("（未声明）" if lang == "zh" else "(not declared)")
        label = f"；标签：{policy.label.for_lang(lang)}" if policy.label and lang == "zh" else ""
        if policy.label and lang == "en":
            label = f"; label: {policy.label.for_lang(lang)}"
        if lang == "zh":
            lines.append(f"- {node.id}：失败 → {action}（重试上限 {policy.max_retries}；"
                         f"fallback：{fallback}；上报：{report_to}{label}）")
        else:
            lines.append(f"- {node.id}: failure -> {action} (max retries {policy.max_retries}; "
                         f"fallback: {fallback}; report to: {report_to}{label})")
    if undeclared:
        if lang == "zh":
            lines.append("- 未声明失败处置的节点：" + _join(undeclared, lang))
        else:
            lines.append("- Nodes with no failure policy: " + _join(undeclared, lang))
    return lines


def _monitoring_body(flow: PackFlow, lang: str) -> list[str]:
    not_declared = _declared()[lang]
    monitoring = flow.monitoring
    if lang == "zh":
        return [
            "进度：" + (_join(monitoring.progress, lang) or not_declared),
            "覆盖：" + (_join(monitoring.coverage, lang) or not_declared),
            "冲突：" + (_join(monitoring.conflicts, lang) or not_declared),
            "停机：" + (_join(monitoring.stop_conditions, lang) or not_declared),
        ]
    return [
        "Progress: " + (_join(monitoring.progress, lang) or not_declared),
        "Coverage: " + (_join(monitoring.coverage, lang) or not_declared),
        "Conflicts: " + (_join(monitoring.conflicts, lang) or not_declared),
        "Stop conditions: " + (_join(monitoring.stop_conditions, lang) or not_declared),
    ]


def _limits_body(flow: PackFlow, lang: str) -> list[str]:
    provenance = flow.provenance
    lines: list[str] = []
    if lang == "zh":
        lines.append(f"出处：{provenance.source or '未声明'}；置信度：{provenance.confidence}；"
                     f"GT 引用：{provenance.gt_ref or '未标注'}")
        if provenance.known_limits:
            lines.extend(f"- {item.for_lang(lang)}" for item in provenance.known_limits)
        else:
            lines.append("- （IR 未声明已知局限）")
        lines.append("- 本文本由 IR 自动生成（" + GENERATOR + "）；改 IR 后需重新生成。")
    else:
        lines.append(f"Provenance: {provenance.source or 'not declared'}; "
                     f"confidence: {provenance.confidence}; GT ref: {provenance.gt_ref or 'not labelled'}")
        if provenance.known_limits:
            lines.extend(f"- {item.for_lang(lang)}" for item in provenance.known_limits)
        else:
            lines.append("- (The IR declares no known limitations)")
        lines.append("- Generated from the IR (" + GENERATOR + "); regenerate after editing the IR.")
    return lines


def _sections(flow: PackFlow, lang: str) -> dict[str, list[str]]:
    return {
        "scene": _scene_body(flow, lang),
        "steps": _steps_body(flow, lang),
        "evidence": _evidence_body(flow, lang),
        "failure": _failure_body(flow, lang),
        "monitoring": _monitoring_body(flow, lang),
        "limits": _limits_body(flow, lang),
    }


def render_text(flow: PackFlow, lang: str = "zh", section: str = "all") -> str:
    """把 IR 渲染成 SOP 文本；`section` 见 `SECTIONS`（`all` 为全部小节）。"""
    lang = _lang(lang)
    section = str(section or "all").strip().lower()
    if section not in SECTIONS:
        raise ValueError(f"unsupported section: {section!r}; expected one of {SECTIONS}")
    blocks = _sections(flow, lang)
    order = _ORDER if section == "all" else (section,)
    parts: list[str] = []
    if section == "all":
        parts.append(_title(flow, lang))
        parts.append(flow.description.for_lang(lang))
    for key in order:
        heading = _HEADINGS[key]["en" if lang == "en" else "zh"]
        parts.append(f"## {heading}")
        parts.extend(blocks[key])
    return "\n\n".join(part for part in parts if part).strip() + "\n"


__all__ = ["GENERATOR", "SECTIONS", "render_text"]
