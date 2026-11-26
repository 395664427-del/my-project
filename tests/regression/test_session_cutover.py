"""043 T064/T162 offline cutover guards.

These checks are mechanism guards.  They do not claim that a production canary,
real traffic parity, a code revert or a PostgreSQL live rollback was performed.
"""
from __future__ import annotations

from pathlib import Path

from panoptes.agent import core, scene_guard
from panoptes.platform import migrations

ROOT = Path(__file__).resolve().parents[2]


def test_session_id_is_stable_across_turns_and_isolated_by_owner() -> None:
    first = core._session_id_for("tenant_a", "user_a", "conv_1", "run_1")
    later_turn = core._session_id_for("tenant_a", "user_a", "conv_1", "run_999")
    assert first == later_turn
    assert first != core._session_id_for("tenant_b", "user_a", "conv_1", "run_1")
    assert first != core._session_id_for("tenant_a", "user_b", "conv_1", "run_1")
    assert first != core._session_id_for("tenant_a", "user_a", "conv_2", "run_1")
    assert first.startswith("inv_") and len(first) > 12


def test_chat_async_uses_the_same_deterministic_session_id() -> None:
    source = (ROOT / "src/panoptes/platform/agent_api.py").read_text(encoding="utf-8")
    assert "core._session_id_for(" in source
    assert "investigation_id=session_id" in source
    assert '"investigation_id": job["investigation_id"]' in source


def test_scene_probe_cannot_select_an_executor() -> None:
    assert not hasattr(scene_guard, "generic_fallback")
    context = scene_guard.scene_context(
        {"domain": "indoor_public", "evidence": "C"}, pack_id="traffic")
    assert "task" not in context and "mode" not in context and "pack" not in context
    assert context["capability_gap"]["kind"] == "scene_pack_mismatch"
    assert context["tool_context"]["executor_mapping"] is None
    assert context["tool_context"]["selection"] == "same_react_decides"


def test_core_routes_video_turns_through_one_investigation_session() -> None:
    source = (ROOT / "src/panoptes/agent/core.py").read_text(encoding="utf-8")
    assert "from .session.service import InvestigationSession, SessionTurnResult" in source
    assert "service = InvestigationSession(" in source
    assert "session_result = service.turn(" in source
    assert "static_ops" not in source


def test_workbench_trace_projection_is_read_only() -> None:
    source = (ROOT / "web/app/reasoning-workbench.js").read_text(encoding="utf-8")
    for forbidden in ('method: "POST"', "method: 'POST'", 'method: "PATCH"',
                      "method: 'PATCH'", 'method: "DELETE"', "method: 'DELETE'"):
        assert forbidden not in source
    assert "EventSource(`/api/agent/runs/${encodeURIComponent(runId)}/events`)" in source
    assert "EventSource 按规范自动带 Accept: text/event-stream" in source


def test_v30_rollback_is_additive_and_old_schema_stays_readable() -> None:
    ddl = "\n".join(migrations.V30_TABLES["sqlite"])
    assert "DROP TABLE" not in ddl.upper()
    assert "DELETE FROM" not in ddl.upper()
    for table in migrations.V30_TABLES["sqlite"]:
        assert table.lstrip().upper().startswith("CREATE TABLE IF NOT EXISTS")
    assert migrations.V30_INDEXES
