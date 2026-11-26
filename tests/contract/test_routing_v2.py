"""T146 / FR-110/114：routing@2 对外契约（engine/tools/budget/confirmation/reason）。

前端不再需要读档位：`level` 只是 `legacy_label` 的迁移期别名，确认要求只由工具成本决定。
"""

from __future__ import annotations

from pathlib import Path

from panoptes.agent import routing

REPO = Path(__file__).resolve().parents[2]


def _record(**overrides):
    base = dict(requested="auto", level="A2", executed="agent_loop",
                reason_code="agent_loop", intent="observe", video_count=1,
                tools=["video.select_frames", "vlm.frame_qa"],
                budget={"calls": 4, "watched_frames": 24, "shape": "loop"},
                confirmation=False, engine="agent_loop", skills=["sports_count@1.0.0"],
                legacy_label="A2")
    base.update(overrides)
    return routing.record(**base)


def test_routing_v2_has_the_required_fields() -> None:
    got = _record()
    assert got["schema_version"] == "routing@2"
    for key in ("engine", "tools", "budget", "confirmation", "reason", "legacy_label"):
        assert key in got, key
    assert got["engine"] == "agent_loop"
    assert got["tools"] == ["video.select_frames", "vlm.frame_qa"]
    assert got["budget"]["calls"] == 4
    assert got["confirmation"] == {"required": False, "by": "tool_cost",
                                   "threshold_calls": 20}
    assert got["reason"]["zh"] and got["reason"]["en"]
    assert got["skills"] == ["sports_count@1.0.0"]


def test_level_is_only_a_legacy_alias() -> None:
    got = _record(level="A3", legacy_label="A3")
    assert got["legacy_label"] == "A3" and got["level"] == "A3"
    # 旧字段存在只是为了不打断旧记录；新字段才是界面应该读的。
    assert got["schema_version"] == "routing@2"


def test_confirmation_comes_from_tool_cost_not_from_the_label() -> None:
    cheap = _record(level="A3", legacy_label="A3", confirmation=False,
                    tools=["retrieval.search"])
    expensive = _record(level="A2", legacy_label="A2", confirmation=True,
                        tools=["analysis.deep"], budget={"calls": 40})
    assert cheap["confirmation"]["required"] is False
    assert expensive["confirmation"]["required"] is True
    assert expensive["confirmation"]["by"] == "tool_cost"


def test_unknown_reason_code_echoes_instead_of_inventing() -> None:
    got = _record(reason_code="some_new_code")
    assert got["reason"]["zh"] == "some_new_code"
    assert got["reason"]["en"] == "some_new_code"


def test_core_and_frontend_use_the_plan_not_the_ladder() -> None:
    core = (REPO / "src/panoptes/agent/core.py").read_text(encoding="utf-8")
    assert "InvestigationSession" in core
    assert "session_result = service.turn(" in core
    assert "tools=list(run_plan.ops)" not in core
    chat = (REPO / "web/app/views/chat.js").read_text(encoding="utf-8")
    assert "chat.chain.plan" in chat
    assert "chat.chain.ladder" not in chat
    assert "routing.tools" in chat
    assert "answerPayload.level" not in chat
