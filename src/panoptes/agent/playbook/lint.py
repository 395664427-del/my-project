"""SOP 五问 lint（030 FR-034 / FR-005–FR-008）。

五问 → 字段：
- 什么场景：`applicable_scenes.scene_types/negatives/example_questions`
- 怎么做：`nodes[].type/operator/layer/inputs/params`
- 为什么先做：`nodes[].needs + rationale + order`
- 做完的标准：`nodes[].acceptance + flow.evidence_contract`
- 出问题怎么办：`nodes[].on_failure + monitoring`
"""

from __future__ import annotations

from ...scenario.playbooks.schema import PackFlow, PlaybookNode
from .errors import Issue


def _terminal_node(node: PlaybookNode) -> bool:
    return node.type in ("claim.emit", "report.compose")


def _model_like(node: PlaybookNode) -> bool:
    return node.operator in ("model", "agent") or node.model.tier != "none"


def sop_lint(flow: PackFlow) -> list[Issue]:
    issues: list[Issue] = []

    scenes = flow.applicable_scenes
    if not scenes.negatives:
        issues.append(Issue(
            code="scene_negatives_missing",
            severity="warning",
            zh="场景没有声明不适用条件（negatives）",
            en="Scene declares no negatives (non-applicable conditions)",
            fix_hint="补 negatives，避免包被误用",
        ))
    if not scenes.example_questions:
        issues.append(Issue(
            code="scene_examples_missing",
            severity="warning",
            zh="场景没有示例问法，技能匹配会变弱",
            en="Scene has no example questions; skill matching will be weaker",
        ))

    for node in flow.nodes:
        if node.needs and not node.rationale:
            issues.append(Issue(
                code="rationale_missing",
                severity="error",
                node_id=node.id,
                zh=f"节点 {node.id} 有依赖但没有说明“为什么在这个依赖之后执行”",
                en=f"Node {node.id} has dependencies but no rationale for why it runs after them",
                fix_hint="补 rationale（为什么先做这一步）",
            ))
        if _terminal_node(node) and not node.acceptance:
            issues.append(Issue(
                code="acceptance_missing",
                severity="error",
                node_id=node.id,
                zh=f"终端节点 {node.id} 没有可观察的完成标准（acceptance）",
                en=f"Terminal node {node.id} has no observable acceptance criteria",
                fix_hint="写“做完的标准”，如证据三元组/覆盖/双语报告",
            ))
        if _model_like(node):
            if node.on_failure is None:
                issues.append(Issue(
                    code="failure_policy_missing",
                    severity="error",
                    node_id=node.id,
                    zh=f"模型/agent 节点 {node.id} 没有失败处置",
                    en=f"Model/agent node {node.id} has no failure policy",
                    fix_hint="补 on_failure：retry/degrade/stop/ask_user/replan + report_to",
                ))
            else:
                policy = node.on_failure
                if not policy.fallback and policy.action not in ("stop", "ask_user"):
                    issues.append(Issue(
                        code="failure_fallback_missing",
                        severity="error",
                        node_id=node.id,
                        zh=f"节点 {node.id} 的失败处置缺 fallback",
                        en=f"Node {node.id} failure policy lacks a fallback",
                    ))
                if not policy.report_to:
                    issues.append(Issue(
                        code="failure_report_missing",
                        severity="error",
                        node_id=node.id,
                        zh=f"节点 {node.id} 的失败处置缺 report_to（上报/落报告）",
                        en=f"Node {node.id} failure policy lacks report_to",
                    ))

    if flow.claim_ceiling == "confirmed":
        if not flow.evidence_contract.fine_coverage_for_confirmed:
            issues.append(Issue(
                code="confirmed_fine_coverage_missing",
                severity="error",
                zh="confirmed 必须要求精看覆盖",
                en="confirmed requires fine coverage",
            ))
        if flow.evidence_contract.min_coverage not in ("fine", "full"):
            issues.append(Issue(
                code="confirmed_coverage_too_low",
                severity="error",
                zh=f"confirmed 的覆盖下限是 {flow.evidence_contract.min_coverage}，至少应为 fine",
                en=f"confirmed min_coverage is {flow.evidence_contract.min_coverage}, expected fine/full",
            ))

    if not flow.monitoring.progress and not flow.monitoring.coverage:
        issues.append(Issue(
            code="monitoring_missing",
            severity="error",
            zh="Playbook 没有声明监控信号（进度/覆盖）",
            en="Playbook declares no monitoring signals (progress/coverage)",
        ))
    if not flow.monitoring.stop_conditions:
        issues.append(Issue(
            code="stop_conditions_missing",
            severity="warning",
            zh="Playbook 没有声明停止条件",
            en="Playbook declares no stop conditions",
        ))
    if flow.provenance.confidence == "unknown":
        issues.append(Issue(
            code="provenance_unknown",
            severity="warning",
            zh="Playbook 的出处置信度为 unknown",
            en="Playbook provenance confidence is unknown",
        ))
    return issues


__all__ = ["sop_lint"]
