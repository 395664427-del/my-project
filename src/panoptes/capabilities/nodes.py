"""节点注册表：Playbook 的节点类型唯一来源（030 FR-014）。

约束：
- 本模块**不 import `agent/`**（FR-045），只提供描述符与健康状态。
- 节点实现（handler）在 `agent/playbook/` 或 `capabilities/node_adapters.py`；
  本模块只回答“这个节点类型存在吗、端口/参数/成本/失败语义是什么”。
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class LocalizedText(BaseModel):
    """节点描述符自己的双语文本；不依赖 packs，避免能力面反向依赖数据层。"""

    model_config = ConfigDict(extra="forbid")

    zh: str = Field(min_length=1)
    en: str = Field(min_length=1)

    def for_lang(self, lang: str) -> str:
        return self.en if str(lang).lower().startswith("en") else self.zh

CostTier = Literal["zero", "compute", "token"]
LTier = Literal["L0", "L1", "L2", "L3a", "L4"]
Health = Literal["ready", "degraded", "unavailable", "unknown"]
FailureSemantics = Literal[
    "unavailable", "not_found", "invalid_input", "timeout",
    "budget_exceeded", "parse_error", "cancelled",
]
EvidenceBehavior = Literal["none", "emits_measurement", "emits_evidence", "emits_claim"]


class PortSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str = Field(min_length=1)
    required: bool = True
    description: str = ""


class NodeDescriptor(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str = Field(pattern=r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")
    version: str = Field(default="1.0.0", pattern=r"^\d+\.\d+\.\d+$")
    display_name: LocalizedText
    description: LocalizedText | None = None
    group: str = Field(min_length=1)
    inputs: dict[str, PortSpec] = Field(default_factory=dict)
    outputs: dict[str, PortSpec] = Field(default_factory=dict)
    params_schema: dict[str, Any] = Field(default_factory=dict)
    cost_tier: CostTier = "zero"
    l_tier: LTier = "L0"
    deterministic: bool = True
    failure_semantics: list[FailureSemantics] = Field(default_factory=list)
    evidence_behavior: EvidenceBehavior = "none"
    health: Health = "unknown"


_REGISTRY: dict[str, NodeDescriptor] = {}


def register(descriptor: NodeDescriptor) -> NodeDescriptor:
    existing = _REGISTRY.get(descriptor.type)
    if existing is not None and existing.version != descriptor.version:
        raise ValueError(
            f"节点 {descriptor.type} 已注册版本 {existing.version}，"
            f"不能静默覆盖为 {descriptor.version}"
        )
    _REGISTRY[descriptor.type] = descriptor
    return descriptor


def get(node_type: str) -> NodeDescriptor | None:
    return _REGISTRY.get(str(node_type or ""))


def list_nodes() -> list[NodeDescriptor]:
    return [_REGISTRY[key] for key in sorted(_REGISTRY)]


def set_health(node_type: str, health: Health) -> NodeDescriptor:
    descriptor = _REGISTRY.get(node_type)
    if descriptor is None:
        raise KeyError(node_type)
    updated = descriptor.model_copy(update={"health": health})
    _REGISTRY[node_type] = updated
    return updated


def _text(zh: str, en: str) -> LocalizedText:
    return LocalizedText(zh=zh, en=en)


def _port(type_: str, *, required: bool = True, desc: str = "") -> PortSpec:
    return PortSpec(type=type_, required=required, description=desc)


def _descriptor(
    type_: str,
    *,
    group: str,
    zh: str,
    en: str,
    inputs: dict[str, PortSpec] | None = None,
    outputs: dict[str, PortSpec] | None = None,
    cost: CostTier = "zero",
    l_tier: LTier = "L0",
    deterministic: bool = True,
    failures: list[FailureSemantics] | None = None,
    evidence: EvidenceBehavior = "none",
    health: Health = "unknown",
    params_schema: dict[str, Any] | None = None,
) -> NodeDescriptor:
    return NodeDescriptor(
        type=type_,
        display_name=_text(zh, en),
        group=group,
        inputs=inputs or {},
        outputs=outputs or {},
        params_schema=params_schema or {},
        cost_tier=cost,
        l_tier=l_tier,
        deterministic=deterministic,
        failure_semantics=failures or [],
        evidence_behavior=evidence,
        health=health,
    )


def register_builtin_nodes() -> list[NodeDescriptor]:
    """注册首批节点；重复调用幂等（按 type+version 覆盖同版本）。"""
    video = _port("VideoRef", desc="视频引用（id/时长/时基）")
    window = _port("TimeWindow", required=False, desc="时间窗口")
    events = _port("EventSet", desc="事件/台账集合")
    coverage = _port("Coverage", desc="覆盖记录")
    claims = _port("ClaimSet", desc="Claim 集合")
    report = _port("Report", desc="双语报告")
    measurement = _port("Measurement", required=False, desc="测量值")
    evidence = _port("Evidence", required=False, desc="证据三元组")
    decision = _port("Decision", required=False, desc="人工确认结果")

    register(_descriptor(
        "video.input", group="input", zh="视频输入", en="Video input",
        outputs={"video": video}, health="ready",
    ))
    register(_descriptor(
        "time.scope", group="input", zh="时间范围", en="Time scope",
        inputs={"video": video}, outputs={"video": video, "window": window},
        health="ready",
    ))
    register(_descriptor(
        "l0.motion", group="free_signal", zh="L0 运动信号", en="L0 motion signal",
        inputs={"video": video}, outputs={"activity": _port("MotionMap")},
        l_tier="L0", evidence="emits_measurement", health="ready",
    ))
    register(_descriptor(
        "detect.objects", group="perception", zh="目标检测", en="Object detection",
        inputs={"video": video, "window": window},
        outputs={"tracks": _port("TrackSet")},
        cost="compute", l_tier="L1", evidence="emits_measurement", health="unknown",
        failures=["unavailable", "timeout", "budget_exceeded"],
    ))
    register(_descriptor(
        "measure.gap", group="measurement", zh="间隙测量", en="Gap measurement",
        inputs={"tracks": _port("TrackSet")}, outputs={"measurement": measurement},
        cost="zero", l_tier="L4", evidence="emits_measurement", health="ready",
        failures=["invalid_input"],
    ))
    register(_descriptor(
        "agent.inspect_window", group="agent", zh="Agent 窗口取证", en="Agent window inspection",
        inputs={"video": video, "window": window},
        outputs={"evidence": evidence},
        cost="token", l_tier="L2", deterministic=False,
        evidence="emits_evidence", health="unknown",
        failures=["unavailable", "timeout", "budget_exceeded", "parse_error"],
    ))

    for pack_id, zh, en in (
        ("traffic", "交通碰撞技能", "Traffic collision skill"),
        ("road_debris", "公路抛洒物技能", "Road debris skill"),
        ("wrong_way", "逆行技能", "Wrong-way skill"),
        ("flow_stats", "交通流统计技能", "Flow stats skill"),
        ("zone_intrusion", "区域闯入技能", "Zone intrusion skill"),
        ("rail_intrusion", "铁路侵入技能", "Rail intrusion skill"),
    ):
        register(_descriptor(
            f"skill.{pack_id}", group="skill", zh=zh, en=en,
            inputs={"video": video, "window": window},
            outputs={"events": events, "coverage": coverage, "report": report},
            cost="compute", l_tier="L1", deterministic=True,
            evidence="emits_measurement", health="unknown",
            failures=["unavailable", "timeout", "budget_exceeded"],
        ))

    register(_descriptor(
        "evidence.bind", group="evidence", zh="证据绑定", en="Evidence binding",
        inputs={"events": events}, outputs={"evidence": evidence},
        cost="zero", l_tier="L0", evidence="emits_evidence", health="ready",
        failures=["invalid_input"],
    ))
    register(_descriptor(
        "claim.emit", group="output", zh="Claim 输出", en="Claim emit",
        inputs={"events": events, "evidence": evidence},
        outputs={"claims": claims},
        cost="zero", l_tier="L0", evidence="emits_claim", health="ready",
        failures=["invalid_input"],
    ))
    register(_descriptor(
        "report.compose", group="output", zh="报告生成", en="Report compose",
        inputs={"claims": claims, "coverage": coverage},
        outputs={"report": report},
        cost="zero", l_tier="L0", health="ready",
        failures=["invalid_input", "budget_exceeded"],
    ))
    register(_descriptor(
        "human.confirm", group="human", zh="人工确认", en="Human confirmation",
        inputs={"plan": _port("Plan", required=False)},
        outputs={"decision": decision},
        cost="zero", l_tier="L0", deterministic=True, health="ready",
        failures=["timeout", "cancelled"],
    ))
    return list_nodes()


__all__ = [
    "CostTier",
    "NodeDescriptor",
    "PortSpec",
    "get",
    "list_nodes",
    "register",
    "register_builtin_nodes",
    "set_health",
]
