"""Controlled REAL_RUN tool policy and crop deadline tests (043 T005 preflight)."""
from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from panoptes.agent import agent_runtime, scene_guard
from panoptes.agent.loop import governor
from panoptes.platform.config import PlatformSettings

TOOLS = ["inspect_video_window", "detect_window", "measure_gap_window", "crop_window"]
POLICY = {
    "allowed_tool_ids": TOOLS,
    "required_tool_call_counts": {name: 1 for name in TOOLS},
}


class _FakeEvidenceBudget:
    evidence_budget = {"calls": 1}
    dims = {"calls": SimpleNamespace(total=1)}

    def can_afford(self, **kwargs):
        return True, None

    def charge(self, **kwargs):
        return None

    def used(self, _name):
        return 0

    def snapshot(self):
        return dict(self.evidence_budget)

    def hint(self, _lang):
        return "synthetic-budget"


def _scope(tmp_path: Path) -> agent_runtime._Scope:
    settings = PlatformSettings(var_dir=tmp_path)
    settings.agent_general_tools = False
    settings.agent_web_search = False
    settings.agent_web_fetch = False
    return agent_runtime._Scope(
        db=object(), settings=settings, tenant_id="t1", user_id="u1", lang="zh",
        context={"video_id": "v_demo", "video_ids": ["v_demo"]}, conversation_id="c_demo",
        deadline_monotonic=time.monotonic() + 100.0,
        tool_execution_policy=dict(POLICY),
    )


def _tools(monkeypatch: pytest.MonkeyPatch, scope: agent_runtime._Scope):
    pytest.importorskip("openjiuwen.core.foundation.tool.tool")
    video = {"id": "v_demo", "rel_path": "synthetic.mp4", "duration_s": 42.583}
    monkeypatch.setattr(agent_runtime.repo, "get_video", lambda *args: dict(video))
    monkeypatch.setattr(scene_guard, "cached", lambda *args, **kwargs: None)
    monkeypatch.setattr(governor.Governor, "for_evidence", lambda *args, **kwargs: _FakeEvidenceBudget())
    monkeypatch.setattr(agent_runtime.platform_tools, "media_path", lambda settings, video: Path("synthetic.mp4"))
    resolved = SimpleNamespace(
        vision=True, api_key="synthetic-not-a-secret", fast_model="synthetic-model",
        strong_model="synthetic-model", base_url="https://example.invalid/v1", source="synthetic",
    )
    return agent_runtime._make_tools(scope, "run_demo", resolved=resolved, model="synthetic-model")


def test_tool_catalog_is_filtered_before_react_and_repeat_is_denied(monkeypatch, tmp_path) -> None:
    scope = _scope(tmp_path)
    tools = _tools(monkeypatch, scope)
    assert set(tools) == set(TOOLS)
    calls = []

    def fake_crop(*args, **kwargs):
        calls.append(kwargs)
        return {"ok": True, "path": "synthetic.mp4"}

    monkeypatch.setattr(agent_runtime.media_tools, "crop_window", fake_crop)
    first = json.loads(tools["crop_window"]._func(start_s=20, end_s=22))
    assert first["ok"] is True
    assert 0 < calls[-1]["timeout_s"] <= 100
    assert scope.tool_success_counts["crop_window"] == 1

    second = json.loads(tools["crop_window"]._func(start_s=20, end_s=22))
    assert second["error"] == "tool_policy_violation"
    assert len(calls) == 1
    assert any("repeat call" in reason for reason in scope.tool_policy_violations)


def test_expired_crop_is_not_started(monkeypatch, tmp_path) -> None:
    scope = _scope(tmp_path)
    tools = _tools(monkeypatch, scope)
    scope.deadline_monotonic = time.monotonic() - 1.0

    def must_not_run(*args, **kwargs):
        raise AssertionError("ffmpeg/crop must not start after the absolute deadline")

    monkeypatch.setattr(agent_runtime.media_tools, "crop_window", must_not_run)
    payload = json.loads(tools["crop_window"]._func(start_s=20, end_s=22))
    assert payload["error"] == "timeout"
    assert scope.tool_success_counts.get("crop_window", 0) == 0


def test_required_success_counts_cannot_be_inferred_from_answer_text(tmp_path) -> None:
    scope = _scope(tmp_path)
    errors = agent_runtime._tool_policy_errors(scope)
    assert "detect_window: required successful calls 0/1" in errors
    assert "crop_window: required successful calls 0/1" in errors
    scope.tool_success_counts = {name: 1 for name in TOOLS}
    assert agent_runtime._tool_policy_errors(scope) == []


def test_disallowed_tools_never_touch_runner_registry(monkeypatch, tmp_path) -> None:
    from openjiuwen.core.runner import Runner

    def forbidden_registration(_fn):
        raise AssertionError("tool registration happened before the whitelist was applied")

    monkeypatch.setattr(Runner.resource_mgr, "add_tool", forbidden_registration)
    scope = _scope(tmp_path)
    tools = _tools(monkeypatch, scope)
    assert set(tools) == set(TOOLS)


def test_inspect_requires_real_visual_observation_and_usage(tmp_path) -> None:
    scope = _scope(tmp_path)
    scope.tool_execution_policy["require_direct_visual"] = True
    local_only = agent_runtime._limited_tool(
        scope, "inspect_video_window", lambda: json.dumps({"observation": "motion curve"}), 1)
    assert json.loads(local_only())["observation"] == "motion curve"
    assert scope.tool_success_counts.get("inspect_video_window", 0) == 0

    scope = _scope(tmp_path)
    scope.tool_execution_policy["require_direct_visual"] = True
    visual_payload = {
        "observation": "two vehicles visible",
        "direct_visual": {
            "call_count": 1, "frame_count": 12,
            "usage_available": True, "truncated": False,
        },
    }
    visual = agent_runtime._limited_tool(
        scope, "inspect_video_window", lambda: json.dumps(visual_payload), 1)
    assert json.loads(visual())["observation"] == "two vehicles visible"
    assert scope.tool_success_counts["inspect_video_window"] == 1
