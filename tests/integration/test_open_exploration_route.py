"""028 补口集成：穿透 handle_turn 的档位路由断言。

三件事必须在真实调用链上成立，而不是只测谓词：
1. 显式更深的请求（API ladder / 「深度分析」）**不**被开放探索降档（G6，宪法 IX）；
2. 没有显式信号的开放问题仍然降档，并且**提议**（不是执行）升到 A3；
3. 上一轮提议过、这一轮真走到 A3 时，路由记 `accepted=True`。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from panoptes.agent import core, planning
from panoptes.platform import repo
from panoptes.platform.config import PlatformSettings
from panoptes.platform.db import Database

pytestmark = pytest.mark.integration


def _platform(tmp_path):
    settings = PlatformSettings(var_dir=tmp_path / "var", repo_root=tmp_path,
                                embedded_worker=False, agent_runtime="off",
                                agent_open_exploration=True)
    db = Database(settings.db_path)
    repo.bootstrap_admin(db, username="jamespang", password="Nimei1234", tenant_name="九问百目")
    user = repo.get_user_by_username(db, "jamespang")
    tenant = repo.get_tenant(db, user["tenant_id"])
    return settings, db, user, tenant


def _video(db, user, tenant):
    return repo.create_video(
        db, tenant_id=tenant["id"], user_id=user["id"], name="road.mp4",
        rel_path="uploads/road.mp4", size_bytes=1024,
        probe={"duration_s": 42.58, "fps": 24, "width": 1280, "height": 720,
               "n_frames": 1022},
    )


def _fake_vision_profile(monkeypatch) -> None:
    """让 A2 判定为"视觉可用"，从而真的进 ReAct 取证环（不发网络请求）。"""
    resolved = SimpleNamespace(
        configured=True, vision=True, vision_ok=True,
        fast_model="fake-vision", strong_model="fake-vision",
        source="test", base_url="http://127.0.0.1:9/v1", api_key="test-key",
    )
    monkeypatch.setattr(core, "_resolve_model", lambda *a, **k: (resolved, ""))


def _fake_reply(text: str = "看到了疑似接触，但没有测量收口。"):
    return SimpleNamespace(
        ok=True,
        text=text,
        tool_trace=[{"tool": "inspect_video_window", "ok": True,
                     "summary": "scan 2.0-6.0s 8 frames"}],
        engine="openjiuwen.ReActAgent", model="fake-vision",
        input_tokens=10, output_tokens=5, latency_ms=100,
        meta=lambda: {"engine": "openjiuwen.ReActAgent"},
    )


def _patch_plan(monkeypatch, seen: dict):
    """绕开真实 Recipe/确认令牌，只验证档位与路由。"""

    def fake_plan_for(intent, decision, **kwargs):
        seen["level"] = decision.level
        return {
            "plan_id": "plan_gate", "run_id": "run_gate", "level": decision.level,
            "steps": [{"step_id": "s1", "use": "pipeline.analyze", "status": "pending"}],
            "scope": {"video_ids": list(intent.slots.video_ids)},
            "recipe_id": "traffic.quick.v1", "recipe_version": "1",
            "degradation_risks": [],
        }

    monkeypatch.setattr(planning, "plan_for", fake_plan_for)
    monkeypatch.setattr(planning, "persist_plan", lambda *a, **k: {"plan_id": "plan_gate"})
    monkeypatch.setattr(planning, "issue_confirmation", lambda *a, **k: {"token": "tok"})


def test_explicit_ladder_survives_open_exploration(tmp_path, monkeypatch) -> None:
    """G6：请求里显式 A3 时，同一句开放问题不能被降成 A2。"""
    settings, db, user, tenant = _platform(tmp_path)
    video = _video(db, user, tenant)
    seen: dict = {}
    _patch_plan(monkeypatch, seen)

    result = core.handle_turn(
        db, settings, None, tenant_id=tenant["id"], user_id=user["id"],
        conversation_id="conv_gate", text="到底有没有发生交通事故？深度分析",
        lang="zh", video_ids=[video["id"]], requested_ladder="A3",
        run_id="run_gate", observe_agent=lambda **kwargs: None,
    )

    assert result["ladder"]["level"] == "A3"
    assert result["requires_confirmation"] is True
    assert result["routing"]["reason_code"] != "agent_explore"
    assert seen["level"] == "A3"


def test_open_exploration_downgrades_and_proposes_a3(tmp_path, monkeypatch) -> None:
    settings, db, user, tenant = _platform(tmp_path)
    video = _video(db, user, tenant)
    _fake_vision_profile(monkeypatch)

    result = core.handle_turn(
        db, settings, None, tenant_id=tenant["id"], user_id=user["id"],
        conversation_id="conv_open", text="这个视频里到底有没有发生交通事故？",
        lang="zh", video_ids=[video["id"]], run_id="run_open",
        observe_agent=lambda **kwargs: _fake_reply(),
    )

    assert result["ladder"]["level"] == "A2"
    assert result["routing"]["reason_code"] == "agent_explore"
    assert result["routing"]["executed"] == "observe"
    # 观察档回答带工具轨迹，且只声明看过的窗口
    assert result["answer"]["tool_trace"]
    assert result["answer"]["evidence_coverage"]["observed_windows"]
    # 提议（不执行）升到 A3
    hint = (result["answer"].get("suggested_next") or [])[0]
    assert hint["level"] == "A3" and hint["action"] == "submit_full_analysis"
    esc = result["routing"]["escalation"]
    assert esc["proposed_level"] == "A3" and esc["accepted"] is None
    assert esc["reason"]["zh"] and esc["reason"]["en"]
    # 宪法 VI：提示词版本可追溯（011 run-record schema 不含该键，走 replay）
    assert (result["run"]["replay"]["requires_versions"]
            ["assistant_prompt"] == "assistant@1.1")


def test_accepted_escalation_is_recorded_when_a3_follows(tmp_path, monkeypatch) -> None:
    settings, db, user, tenant = _platform(tmp_path)
    video = _video(db, user, tenant)
    seen: dict = {}
    _patch_plan(monkeypatch, seen)
    conv = repo.create_conversation(db, tenant_id=tenant["id"], user_id=user["id"],
                                    title="开放问题")
    # 上一轮助手确实提议过 A3（消息 payload 由 agent_api 落库，这里模拟）
    repo.add_message(
        db, conversation_id=conv["id"], tenant_id=tenant["id"], user_id=user["id"],
        role="assistant", kind="text", text="这是观察档结论……",
        payload={"suggested_next": [{
            "level": "A3", "reason_code": "observation_only",
            "zh": "要事件级判断请提交全流程分析。", "en": "Submit the full analysis."}]},
    )

    result = core.handle_turn(
        db, settings, None, tenant_id=tenant["id"], user_id=user["id"],
        conversation_id=conv["id"], text="那就提交分析，全流程",
        lang="zh", video_ids=[video["id"]], requested_ladder="A3",
        run_id="run_accept", observe_agent=lambda **kwargs: None,
    )

    assert result["ladder"]["level"] == "A3"
    assert result["routing"]["escalation"]["accepted"] is True
    assert result["routing"]["escalation"]["reason_code"] == "escalation_accepted"
