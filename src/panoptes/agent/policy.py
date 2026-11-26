"""Playbook agent policy（030 / 029 `agent_policy_ref`）。

这份模型是 `contracts/agent-policy.schema.json` 的唯一来源：
`scripts/export_playbook_contracts.py` 由模型导出 schema，不要手改 schema。

边界（与 plan R4 / spec FR-023–FR-026 一致）：
- agent 面永远不能声明 `claim_ceiling=confirmed`；
- 工具/窗口/预算/重规划都是硬约束；
- 新增节点/工具/代码/HTTP/文件写一律禁止。
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ClaimCeiling = Literal["suspected", "observation"]
SceneDomain = Literal["road_traffic", "rail_transit", "indoor", "other", "unknown"]
ReplanTrigger = Literal[
    "insufficient_coverage", "conflict", "tool_failure", "budget", "new_evidence"
]
DeviationKind = Literal["window", "tool", "order"]


class LocalizedText(BaseModel):
    model_config = ConfigDict(extra="forbid")

    zh: str = Field(min_length=1)
    en: str = Field(min_length=1)


class ToolGrant(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*$")
    max_calls: int = Field(ge=1, le=6)
    max_frames: int = Field(default=12, ge=1, le=24)
    window_max_s: float = Field(default=30.0, ge=1.0, le=120.0)
    required: bool = False
    when: str = ""


class Windows(BaseModel):
    model_config = ConfigDict(extra="forbid")

    min_s: float = Field(ge=0.5, le=30.0)
    default_s: float = Field(ge=1.0, le=60.0)
    max_s: float = Field(ge=1.0, le=120.0)

    @model_validator(mode="after")
    def _ordered(self) -> "Windows":
        if not (self.min_s <= self.default_s <= self.max_s):
            raise ValueError("窗口必须满足 min_s <= default_s <= max_s")
        return self


class Budgets(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_calls: int = Field(ge=1, le=24)
    max_frames: int = Field(ge=1, le=240)
    max_wall_s: float = Field(ge=5.0, le=3600.0)
    max_cost_usd: float = Field(ge=0.0, le=20.0)


class Replan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_rounds: int = Field(ge=0, le=3)
    triggers: list[ReplanTrigger] = Field(min_length=1)
    require_event: Literal[True] = True


class Deviations(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allowed: list[DeviationKind] = Field(min_length=1)
    require_event: Literal[True] = True
    reject_new_nodes: Literal[True] = True
    reject_new_tools: Literal[True] = True


class AnswerPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    coverage_required: Literal[True] = True
    list_unwatched: Literal[True] = True
    cite_evidence: Literal[True] = True
    no_full_video_claim: Literal[True] = True
    max_claims: int | None = Field(default=None, ge=1, le=20)
    language: Literal["zh", "en", "auto"] = "auto"


class Forbidden(BaseModel):
    model_config = ConfigDict(extra="forbid")

    new_nodes: Literal[True] = True
    new_tools: Literal[True] = True
    code_exec: Literal[True] = True
    http: Literal[True] = True
    file_write: Literal[True] = True


class ContextPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    frames: int = Field(default=12, ge=0, le=64)
    metadata: bool = True
    memory: bool = False
    retrieval_top_k: int = Field(default=0, ge=0, le=20)


class ModelSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tier_allowlist: list[Literal["none", "fast", "strong"]] = Field(default_factory=list)
    temperature: float | None = Field(default=None, ge=0.0, le=1.0)
    seed: int | None = Field(default=None, ge=0)
    context: ContextPolicy = Field(default_factory=ContextPolicy)


class Provenance(BaseModel):
    model_config = ConfigDict(extra="forbid")

    author: str = ""
    source: str = ""
    gt_ref: str = ""
    known_limits: list[LocalizedText] = Field(default_factory=list)


class PlaybookAgentPolicy(BaseModel):
    """一份 Playbook 的 agent 面策略。"""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["agent-policy@1"] = "agent-policy@1"
    policy_id: str = Field(pattern=r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")
    display_name: LocalizedText
    description: LocalizedText | None = None
    claim_ceiling: ClaimCeiling = "suspected"
    scenes: list[SceneDomain] = Field(min_length=1)
    tools: list[ToolGrant] = Field(min_length=1)
    windows: Windows
    budgets: Budgets
    replan: Replan
    deviations: Deviations
    answer: AnswerPolicy = Field(default_factory=AnswerPolicy)
    forbidden: Forbidden = Field(default_factory=Forbidden)
    model: ModelSettings | None = None
    provenance: Provenance | None = None

    @model_validator(mode="after")
    def _check(self) -> "PlaybookAgentPolicy":
        if len(set(self.scenes)) != len(self.scenes):
            raise ValueError("scenes 不允许重复")
        names = [tool.name for tool in self.tools]
        if len(set(names)) != len(names):
            raise ValueError(f"tools 名称重复：{sorted({n for n in names if names.count(n) > 1})}")
        for tool in self.tools:
            if tool.window_max_s > self.windows.max_s:
                raise ValueError(
                    f"工具 {tool.name} 的 window_max_s 超过策略 windows.max_s"
                )
            if tool.max_calls > self.budgets.max_calls:
                raise ValueError(f"工具 {tool.name} 的 max_calls 超过策略 budgets.max_calls")
        if sum(tool.max_calls for tool in self.tools) > self.budgets.max_calls:
            raise ValueError("工具 max_calls 之和超过策略 budgets.max_calls")
        if sum(tool.max_frames for tool in self.tools) > self.budgets.max_frames:
            raise ValueError("工具 max_frames 之和超过策略 budgets.max_frames")
        return self


__all__ = [
    "AnswerPolicy",
    "Budgets",
    "ContextPolicy",
    "Deviations",
    "Forbidden",
    "LocalizedText",
    "ModelSettings",
    "PlaybookAgentPolicy",
    "Provenance",
    "Replan",
    "ToolGrant",
    "Windows",
]
