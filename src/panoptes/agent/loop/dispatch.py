"""043 T052: path-free budget and legacy response projections.

``dispatch`` is retained only as a source-compatible name for callers that used to
request a static tool plan.  It no longer classifies intent and never emits tools,
operations, shapes, recipe steps or confirmation requirements.  The authoritative
InvestigationSession/ReAct chooses each concrete tool invocation after observation.

The remaining projection is limited to budget limits, convergence strictness and
user-requested delivery declarations.  ``RunPlan``/``TurnContext`` stay as read-only
compatibility envelopes for old API consumers; empty ``tools``/``ops`` is deliberate
and must not be interpreted as an executable plan.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping

from . import deliverables as deliverables_mod

SHADOW_VERSION = "session.budget_projection@1"

#: Source compatibility only.  There is no static operation catalogue in this module.
OPS: tuple[str, ...] = ()
SPEND_OPS: frozenset[str] = frozenset()
CONFIRM_CALL_THRESHOLD = 20

_BUDGETS: dict[str, dict[str, Any]] = {
    "fast": {
        "max_calls": 4,
        "max_iterations": 4,
        "wall_s": 70.0,
        "strictness": "observation",
        "calls": 4,
        "cost_usd": None,
        "duration_s": 70.0,
        "watched_frames": None,
    },
    "standard": {
        "max_calls": 8,
        "max_iterations": 8,
        "wall_s": 140.0,
        "strictness": "standard",
        "calls": 8,
        "cost_usd": None,
        "duration_s": 140.0,
        "watched_frames": None,
    },
    "thorough": {
        "max_calls": 16,
        "max_iterations": 16,
        "wall_s": 300.0,
        "strictness": "strict",
        "calls": 16,
        "cost_usd": None,
        "duration_s": 300.0,
        "watched_frames": None,
    },
}


def _reason(code: str, zh: str, en: str) -> dict[str, str]:
    return {"reason_code": code, "zh": zh, "en": en}


@dataclass(frozen=True)
class TurnContext:
    """Compatibility input envelope; only explicit budget facts affect projection."""

    question: str = ""
    video_count: int = 0
    requested: str = ""
    reasoning: str = "auto"
    force_deep: bool = False
    observe_agent: bool = False
    open_exploration: bool = True
    task_id: str = ""
    lang: str = "zh"
    has_index: bool | None = None
    question_type: str = ""
    agent_loop_candidate: bool | None = None
    explicit_pipeline: bool = field(init=False, default=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "question", str(self.question or "")[:4000])
        object.__setattr__(self, "video_count", max(0, int(self.video_count)))
        object.__setattr__(self, "requested", str(self.requested or "").strip().upper())
        object.__setattr__(self, "reasoning", str(self.reasoning or "auto").lower())
        object.__setattr__(self, "task_id", str(self.task_id or ""))
        if self.has_index is not None:
            object.__setattr__(self, "has_index", bool(self.has_index))
        object.__setattr__(self, "question_type", str(self.question_type or "").strip().upper())
        if self.agent_loop_candidate is not None:
            object.__setattr__(self, "agent_loop_candidate", bool(self.agent_loop_candidate))
        # Legacy selectors are deliberately not interpreted as execution requests.
        object.__setattr__(self, "explicit_pipeline", False)


@dataclass(frozen=True)
class Projection:
    """Capability/readiness facts exposed for audit, never converted into a path."""

    capacities: tuple[str, ...] = ()
    coverage_level: str = ""
    recipe_available: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "capacities",
            tuple(dict.fromkeys(str(item) for item in self.capacities if str(item))),
        )
        object.__setattr__(self, "coverage_level", str(self.coverage_level or "").lower())


@dataclass(frozen=True)
class RunPlan:
    """Legacy read projection; an empty tool tuple is not an executable plan."""

    tools: tuple[Mapping[str, Any], ...] = ()
    outputs: tuple[str, ...] = ()
    skills: tuple[str, ...] = ()
    cost_hint: Mapping[str, Any] = field(default_factory=dict)
    reasons: tuple[Mapping[str, str], ...] = ()
    requires_confirmation: bool = False
    version: str = SHADOW_VERSION

    def __post_init__(self) -> None:
        object.__setattr__(self, "tools", tuple(dict(item) for item in self.tools))
        object.__setattr__(
            self,
            "outputs",
            tuple(dict.fromkeys(str(item) for item in self.outputs)),
        )
        object.__setattr__(
            self,
            "skills",
            tuple(dict.fromkeys(str(item) for item in self.skills)),
        )

    @property
    def ops(self) -> tuple[str, ...]:
        """Project explicitly supplied legacy rows; ``dispatch`` supplies none."""

        return tuple(str(item.get("name") or "") for item in self.tools)

    @property
    def shape(self) -> str:
        """Old readers may inspect this label; it has no execution semantics."""

        return str((self.cost_hint or {}).get("shape") or "")

    @property
    def legacy_label(self) -> str:
        """Old A0–A4 response label, never an execution or confirmation input."""

        return str((self.cost_hint or {}).get("legacy_label") or "A2")

    @property
    def reason_codes(self) -> tuple[str, ...]:
        return tuple(str(item.get("reason_code") or "") for item in self.reasons)

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "tools": [dict(item) for item in self.tools],
            "ops": list(self.ops),
            "outputs": list(self.outputs),
            "skills": list(self.skills),
            "cost_hint": dict(self.cost_hint),
            "reasons": [dict(item) for item in self.reasons],
            "reason_codes": list(self.reason_codes),
            "requires_confirmation": self.requires_confirmation,
            "legacy_label": self.legacy_label,
        }


def budget_projection(context: TurnContext, projection: Projection | None = None) -> dict[str, Any]:
    """Project explicit depth preferences into limits only, never into an op list."""

    del projection  # Capability facts do not select or suppress an execution route.
    reasoning = str(context.reasoning or "auto").lower()
    preset = "thorough" if context.force_deep or reasoning in {"deep", "thorough"} else (
        "fast" if reasoning in {"off", "analysis", "fast"} else "standard"
    )
    result = dict(_BUDGETS[preset])
    result.update({
        "budget_preset": preset,
        "confirmation_scope": "tool_invocation",
        "legacy_label": "A4" if context.video_count > 1 else "A2",
    })
    return result


def dispatch(context: TurnContext, projection: Projection | None = None) -> RunPlan:
    """Return only budget/delivery metadata; concrete confirmation is per invocation."""

    reasons = (
        _reason(
            "session_facade",
            "工具与下一动作由同一 InvestigationSession/ReAct 在观察后决定。",
            "The same InvestigationSession/ReAct chooses tools after actual observations.",
        ),
        _reason(
            "confirmation_per_invocation",
            "确认只针对具体工具调用，不由预算或旧档位预先推导。",
            "Confirmation belongs to a concrete tool invocation, not a budget or legacy level.",
        ),
    )
    return RunPlan(
        tools=(),
        outputs=deliverables_mod.requested(context.question),
        cost_hint=budget_projection(context, projection),
        reasons=reasons,
        requires_confirmation=False,
    )


def legacy_label_for_shape(shape: str) -> str:
    """Read an old persisted label; this helper is not called for execution."""

    labels = {
        "answer": "A0",
        "clarify": "A0",
        "search": "A1",
        "observe": "A2",
        "observe_deep": "A2",
        "loop": "A2",
        "multi_loop": "A4",
        "pipeline": "A3",
        "multi": "A4",
    }
    return labels.get(str(shape), "A2")


#: Old offline comparison helpers remain importable; they are not execution policy.
from .legacy_compare import MISMATCH_CATEGORIES, classify_mismatch  # noqa: E402


__all__ = [
    "CONFIRM_CALL_THRESHOLD",
    "MISMATCH_CATEGORIES",
    "OPS",
    "Projection",
    "RunPlan",
    "SHADOW_VERSION",
    "SPEND_OPS",
    "TurnContext",
    "budget_projection",
    "classify_mismatch",
    "dispatch",
    "legacy_label_for_shape",
]
