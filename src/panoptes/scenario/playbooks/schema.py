"""PackFlow@1：场景 Playbook 的唯一语义源（030 FR-001–FR-013）。

设计约束：
- 领域数据层：**不 import `agent/`**（030 FR-045）。
- `semantic_hash()` 只覆盖语义字段，不包含布局/创建时间；同内容同哈希。
- `claim_ceiling=confirmed` 在 schema 层就要求测量证据与精看覆盖，防止“看起来像”被定型。
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ClaimCeiling = Literal["confirmed", "suspected", "observation"]
NodeLayer = Literal["free", "measurement", "semantics"]
Operator = Literal["tool", "model", "agent", "human"]
CoverageLevel = Literal["none", "index_only", "fine", "full"]
FailureAction = Literal["retry", "degrade", "stop", "ask_user", "replan"]


class LocalizedText(BaseModel):
    model_config = ConfigDict(extra="forbid")

    zh: str = Field(min_length=1)
    en: str = Field(min_length=1)

    def for_lang(self, lang: str) -> str:
        return self.en if str(lang).lower().startswith("en") else self.zh


class IOSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    type: str = Field(min_length=1)
    required: bool = True
    default: Any = None


class SceneSpec(BaseModel):
    """场景 = 阶段 × 可判读触发条件（030 FR-002/FR-003）。"""

    model_config = ConfigDict(extra="forbid")

    scene_types: list[str] = Field(min_length=1)
    camera_modes: list[str] = Field(default_factory=list)
    day_night: list[Literal["day", "night", "any"]] = Field(default_factory=lambda: ["any"])
    negatives: list[LocalizedText] = Field(default_factory=list)
    example_questions: list[LocalizedText] = Field(default_factory=list)


class EvidenceContract(BaseModel):
    """终端 Claim 的证据契约（030 FR-010）。"""

    model_config = ConfigDict(extra="forbid")

    claim_kinds: list[str] = Field(min_length=1)
    required_evidence: list[Literal["frame", "measurement", "model_quote", "coverage"]] = Field(
        min_length=1
    )
    min_coverage: CoverageLevel = "index_only"
    fine_coverage_for_confirmed: bool = True
    negative_findings: Literal["required", "optional", "none"] = "required"


class Budget(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_cost_usd: float = Field(ge=0.0)
    max_wall_s: float = Field(ge=1.0)
    max_frames: int = Field(ge=1)
    max_calls: int = Field(ge=1)


class ContextPolicy(BaseModel):
    """每一步允许注入的上下文配额（030 FR-009）。"""

    model_config = ConfigDict(extra="forbid")

    frames: int = Field(default=12, ge=0, le=64)
    metadata: bool = True
    memory: bool = False
    retrieval_top_k: int = Field(default=0, ge=0, le=20)


class ModelPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tier: Literal["none", "fast", "strong"] = "none"
    deterministic: bool = True
    context: ContextPolicy = Field(default_factory=ContextPolicy)
    tool_allowlist: list[str] = Field(default_factory=list)
    max_calls: int = Field(default=1, ge=0, le=12)
    max_frames: int = Field(default=12, ge=0, le=64)


class FailurePolicy(BaseModel):
    """失败处置：condition → action → fallback → report_to（030 FR-007）。"""

    model_config = ConfigDict(extra="forbid")

    action: FailureAction
    max_retries: int = Field(default=0, ge=0, le=3)
    fallback: str = ""
    report_to: str = ""
    label: LocalizedText | None = None


class Substep(BaseModel):
    """Opaque `skill.*` 内部的一步（声明式，不是可执行节点）。

    用于把「这个包内部到底怎么处理」显式化：外层 DAG 仍是 input→skill→report，
    但每个包的内部阶段/理由/验收不同，不能只靠一个节点名。
    """

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    name: LocalizedText
    why: LocalizedText | None = None
    acceptance: LocalizedText | None = None


class PlaybookNode(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    type: str = Field(pattern=r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")
    #: 展示名（030 harness 的 `rename` 只改这一个字段）；缺省回退节点类型目录里的名字。
    label: LocalizedText | None = None
    operator: Operator = "tool"
    layer: NodeLayer = "measurement"
    inputs: dict[str, str] = Field(default_factory=dict)
    params: dict[str, Any] = Field(default_factory=dict)
    needs: list[str] = Field(default_factory=list)
    rationale: LocalizedText | None = None
    order: Literal["hard", "soft"] = "hard"
    acceptance: LocalizedText | None = None
    on_failure: FailurePolicy | None = None
    checkpoint: bool = False
    when: str | None = None
    model: ModelPolicy = Field(default_factory=ModelPolicy)
    monitoring: list[str] = Field(default_factory=list)
    #: 仅对 `skill.*` 等不透明节点有意义：声明内部阶段；执行器不把它当可执行节点。
    substeps: list[Substep] = Field(default_factory=list)

    @model_validator(mode="after")
    def _no_self_dependency(self) -> "PlaybookNode":
        if self.id in self.needs:
            raise ValueError(f"节点 {self.id} 不能依赖自身")
        return self


class Monitoring(BaseModel):
    model_config = ConfigDict(extra="forbid")

    progress: list[str] = Field(default_factory=list)
    coverage: list[str] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)
    stop_conditions: list[str] = Field(default_factory=list)


class Provenance(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str = ""
    confidence: Literal["high", "medium", "low", "unknown"] = "unknown"
    gt_ref: str = ""
    known_limits: list[LocalizedText] = Field(default_factory=list)


class PackFlow(BaseModel):
    """一份可发布的场景 SOP。"""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["packflow@1"] = "packflow@1"
    flow_id: str = Field(pattern=r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")
    version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    pack_id: str = Field(pattern=r"^[a-z][a-z0-9_]{2,31}$")
    display_name: LocalizedText
    description: LocalizedText
    applicable_scenes: SceneSpec
    inputs: list[IOSpec] = Field(min_length=1)
    outputs: list[IOSpec] = Field(min_length=1)
    evidence_contract: EvidenceContract
    budgets: Budget
    claim_ceiling: ClaimCeiling = "suspected"
    nodes: list[PlaybookNode] = Field(min_length=1)
    monitoring: Monitoring = Field(default_factory=Monitoring)
    provenance: Provenance = Field(default_factory=Provenance)

    @model_validator(mode="after")
    def _check(self) -> "PackFlow":
        for label, names in (
            ("input", [i.name for i in self.inputs]),
            ("output", [o.name for o in self.outputs]),
        ):
            dup = sorted({n for n in names if names.count(n) > 1})
            if dup:
                raise ValueError(f"{label} 名称重复：{dup}")
        validate_dag(self)
        if self.claim_ceiling == "confirmed":
            if not self.evidence_contract.fine_coverage_for_confirmed:
                raise ValueError("claim_ceiling=confirmed 必须要求精看覆盖（fine_coverage_for_confirmed）")
            if "measurement" not in self.evidence_contract.required_evidence:
                raise ValueError("claim_ceiling=confirmed 必须把 measurement 列入必需证据")
            if not any(node.layer == "measurement" for node in self.nodes):
                raise ValueError("claim_ceiling=confirmed 至少需要一个 measurement 节点")
        return self

    def semantic_hash(self) -> str:
        payload = json.dumps(
            self.model_dump(mode="json"),
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def node(self, node_id: str) -> PlaybookNode | None:
        for item in self.nodes:
            if item.id == node_id:
                return item
        return None


def validate_dag(flow: PackFlow) -> list[str]:
    """返回拓扑序；发现重复/缺失依赖/环时抛 ValueError。"""
    ids = [node.id for node in flow.nodes]
    dup = sorted({i for i in ids if ids.count(i) > 1})
    if dup:
        raise ValueError(f"节点 id 重复：{dup}")
    by_id = {node.id: node for node in flow.nodes}
    for node in flow.nodes:
        for need in node.needs:
            if need not in by_id:
                raise ValueError(f"节点 {node.id} 依赖不存在的节点：{need}")
    order: list[str] = []
    state: dict[str, int] = {}

    def visit(node_id: str, stack: list[str]) -> None:
        if state.get(node_id) == 1:
            raise ValueError("Playbook DAG 存在环：" + " -> ".join(stack + [node_id]))
        if state.get(node_id) == 2:
            return
        state[node_id] = 1
        for need in by_id[node_id].needs:
            visit(need, stack + [node_id])
        state[node_id] = 2
        order.append(node_id)

    for node_id in ids:
        visit(node_id, [])
    return order


def topological_order(flow: PackFlow) -> list[PlaybookNode]:
    by_id = {node.id: node for node in flow.nodes}
    return [by_id[node_id] for node_id in validate_dag(flow)]


__all__ = [
    "Budget",
    "ClaimCeiling",
    "ContextPolicy",
    "CoverageLevel",
    "EvidenceContract",
    "FailurePolicy",
    "IOSpec",
    "LocalizedText",
    "ModelPolicy",
    "Monitoring",
    "NodeLayer",
    "Operator",
    "PackFlow",
    "PlaybookNode",
    "Provenance",
    "SceneSpec",
    "Substep",
    "topological_order",
    "validate_dag",
]
