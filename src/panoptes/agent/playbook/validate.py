"""Playbook 校验：schema/graph/types/capabilities/evidence/budget（030 FR-025）。"""

from __future__ import annotations

from typing import Any

from ...capabilities import nodes as node_registry
from ...scenario.playbooks.schema import PackFlow, PlaybookNode, validate_dag
from .errors import Issue


def _binding_source(value: str) -> tuple[str, str] | None:
    """解析 `$input.video` / `$scope.video`；非法返回 None。"""
    text = str(value or "").strip()
    if not text.startswith("$"):
        return None
    body = text[1:]
    if body.startswith("input."):
        return ("input", body[len("input."):])
    if "." not in body:
        return None
    node_id, port = body.rsplit(".", 1)
    return (node_id, port)


def _check_bindings(flow: PackFlow, node: PlaybookNode, issues: list[Issue]) -> None:
    descriptor = node_registry.get(node.type)
    if descriptor is None:
        return
    for port_name, spec in descriptor.inputs.items():
        if spec.required and port_name not in node.inputs:
            issues.append(Issue(
                code="input_not_bound",
                severity="error",
                node_id=node.id,
                port=port_name,
                zh=f"节点 {node.id} 的必填输入 {port_name} 未绑定",
                en=f"Node {node.id} required input {port_name} is not bound",
                fix_hint=f'inputs: {{"{port_name}": "$<node>.<port>"}}',
            ))

    for port_name, binding in node.inputs.items():
        target = descriptor.inputs.get(port_name)
        if target is None:
            issues.append(Issue(
                code="input_port_unknown",
                severity="error",
                node_id=node.id,
                port=port_name,
                zh=f"节点 {node.id} 没有输入端口 {port_name}",
                en=f"Node {node.id} has no input port {port_name}",
            ))
            continue
        parsed = _binding_source(binding)
        if parsed is None:
            issues.append(Issue(
                code="binding_invalid",
                severity="error",
                node_id=node.id,
                port=port_name,
                zh=f"输入 {port_name} 的绑定 {binding!r} 不合法",
                en=f"Input {port_name} binding {binding!r} is invalid",
                fix_hint='使用 "$input.<name>" 或 "$<node>.<port>"',
            ))
            continue
        source_kind, source_name = parsed
        if source_kind == "input":
            spec = next((item for item in flow.inputs if item.name == source_name), None)
            if spec is None:
                issues.append(Issue(
                    code="binding_input_missing",
                    severity="error",
                    node_id=node.id,
                    port=port_name,
                    zh=f"绑定引用了不存在的 flow 输入 {source_name}",
                    en=f"Binding references missing flow input {source_name}",
                ))
                continue
            source_type = spec.type
        else:
            source_node_id, source_port_name = parsed
            source_node = flow.node(source_node_id)
            if source_node is None:
                issues.append(Issue(
                    code="binding_node_missing",
                    severity="error",
                    node_id=node.id,
                    port=port_name,
                    zh=f"绑定引用了不存在的节点 {source_node_id}",
                    en=f"Binding references missing node {source_node_id}",
                ))
                continue
            source_desc = node_registry.get(source_node.type)
            source_port = source_desc.outputs.get(source_port_name) if source_desc else None
            if source_port is None:
                issues.append(Issue(
                    code="binding_port_missing",
                    severity="error",
                    node_id=node.id,
                    port=port_name,
                    zh=f"绑定来源 {source_node_id} 没有输出端口 {source_port_name}",
                    en=f"Binding source {source_node_id} has no output port {source_port_name}",
                ))
                continue
            source_type = source_port.type
        if target.type != "Any" and source_type != "Any" and target.type != source_type:
            issues.append(Issue(
                code="port_type_mismatch",
                severity="error",
                node_id=node.id,
                port=port_name,
                zh=f"{port_name} 需要 {target.type}，实际绑定 {source_type}",
                en=f"{port_name} expects {target.type}, bound {source_type}",
                fix_hint="插入显式转换节点，或改绑定",
            ))


def validate_flow(flow: PackFlow, *, registry: Any | None = None) -> list[Issue]:
    """返回结构化问题；不抛异常，供 API/CLI 复用。"""
    if registry is None:
        node_registry.register_builtin_nodes()
    issues: list[Issue] = []
    try:
        validate_dag(flow)
    except ValueError as exc:
        issues.append(Issue(
            code="graph_invalid",
            severity="error",
            zh=f"图结构不合法：{exc}",
            en=f"Invalid graph: {exc}",
        ))

    if not flow.monitoring.progress:
        issues.append(Issue(
            code="monitoring_missing",
            severity="warning",
            zh="Playbook 没有声明进度监控信号",
            en="Playbook declares no progress monitoring signals",
        ))
    if not flow.monitoring.stop_conditions:
        issues.append(Issue(
            code="stop_conditions_missing",
            severity="warning",
            zh="Playbook 没有声明停止条件",
            en="Playbook declares no stop conditions",
        ))

    for node in flow.nodes:
        descriptor = node_registry.get(node.type)
        if descriptor is None:
            issues.append(Issue(
                code="node_type_unknown",
                severity="error",
                node_id=node.id,
                zh=f"节点类型 {node.type} 不在注册表中",
                en=f"Node type {node.type} is not registered",
                fix_hint="在 capabilities/nodes.py 注册，或改用已注册节点",
            ))
            continue
        if descriptor.health == "unavailable":
            issues.append(Issue(
                code="node_unavailable",
                severity="error",
                node_id=node.id,
                zh=f"节点类型 {node.type} 当前不可用",
                en=f"Node type {node.type} is currently unavailable",
            ))
        _check_bindings(flow, node, issues)

    if flow.claim_ceiling == "confirmed":
        if not any(node.layer == "measurement" for node in flow.nodes):
            issues.append(Issue(
                code="confirmed_without_measurement",
                severity="error",
                zh="confirmed 需要至少一个 measurement 节点",
                en="confirmed requires at least one measurement node",
            ))
        if not flow.evidence_contract.fine_coverage_for_confirmed:
            issues.append(Issue(
                code="confirmed_without_fine_coverage",
                severity="error",
                zh="confirmed 需要精看覆盖（fine_coverage_for_confirmed）",
                en="confirmed requires fine coverage",
            ))
    return issues


def publishable(issues: list[Issue]) -> bool:
    return not any(issue.severity == "error" for issue in issues)


__all__ = ["Issue", "publishable", "validate_flow"]
