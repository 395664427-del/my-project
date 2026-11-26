"""T150 第二批：平台生产工具（索引 / 单阶段 / 整段管线确认闸门）。

这些用例**不建真实任务、不调模型**：`submit_task` 被替换成桩，只验证闸门与
理由码；真实提交由集成测试/手工验证覆盖。
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from panoptes.agent.loop import platform_tools as p
from panoptes.platform import tasks


def _settings(tmp_path):
    var = tmp_path / "var"
    var.mkdir()
    return SimpleNamespace(var_dir=str(var), default_lang="zh",
                           investigation_enabled=True,
                           investigation_budget_tokens="", investigation_budget_wall_s=600,
                           investigation_budget_cpu_s=300, investigation_budget_frames=400)


def _video(settings, *, duration=42.6, rel="videos/v1.mp4"):
    path = Path(settings.var_dir) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"not-a-real-video")  # 只校验"文件存在"，不在这里解码
    return {"id": "v1", "duration_s": duration, "fps": 25.0, "rel_path": rel,
            "name": "test.mp4", "width": 1280, "height": 720}


def _plan(settings, video, *, question="路口有没有发生碰撞？"):
    got = p.plan_run(None, settings, tenant_id="t1", user_id="u1", video=video,
                     question=question, pack="traffic", preset="fast")
    assert got["ok"] is True, got
    return got["plan"]


def test_plan_run_requires_media_file(tmp_path) -> None:
    settings = _settings(tmp_path)
    video = {"id": "v1", "duration_s": 42.0, "rel_path": "videos/missing.mp4"}
    got = p.plan_run(None, settings, tenant_id="t1", user_id="u1", video=video,
                     question="有没有碰撞", pack="traffic")
    assert got["ok"] is False and got["reason"] == "media_missing"
    assert got["message"]["zh"] and got["message"]["en"]


def test_plan_run_returns_plan_and_confirmation_requirement(tmp_path) -> None:
    settings = _settings(tmp_path)
    video = _video(settings)
    got = p.plan_run(None, settings, tenant_id="t1", user_id="u1", video=video,
                     question="路口有没有发生碰撞？", pack="traffic", preset="fast")
    assert got["ok"] is True, got
    plan = got["plan"]
    assert plan["plan_id"].startswith("pl_")
    assert plan["requires_confirmation"] is True
    assert plan["task_spec"]["video_id"] == "v1"
    assert plan["task_spec"]["mode"] == "analyze"
    assert plan["next_action"]["args_hint"]["confirm"] is True
    assert plan["cost_estimate"]["is_estimate"] is True


def test_plan_is_saved_and_reloadable(tmp_path) -> None:
    settings = _settings(tmp_path)
    plan = _plan(settings, _video(settings))
    plan_id = p.save_plan(settings, plan, tenant_id="t1", user_id="u1",
                          conversation_id="c1", user_text="帮我分析这条视频")
    record = p.load_plan(settings, plan_id)
    assert record["status"] == "pending"
    assert record["conversation_id"] == "c1"
    assert p.load_plan(settings, "../../etc/passwd") is None


def test_confirm_without_user_confirmation_is_refused(tmp_path) -> None:
    settings = _settings(tmp_path)
    plan = _plan(settings, _video(settings))
    plan_id = p.save_plan(settings, plan, tenant_id="t1", user_id="u1",
                          conversation_id="c1", user_text="帮我分析这条视频")
    got = p.confirm_run(None, settings, tenant_id="t1", user_id="u1", plan_id=plan_id,
                        user_text="这个视频里有什么？", conversation_id="c1")
    assert got["ok"] is False and got["reason"] == "confirmation_missing"


def test_confirm_cannot_reuse_the_planning_turn(tmp_path) -> None:
    settings = _settings(tmp_path)
    plan = _plan(settings, _video(settings))
    plan_id = p.save_plan(settings, plan, tenant_id="t1", user_id="u1",
                          conversation_id="c1", user_text="确认跑一下这条视频")
    got = p.confirm_run(None, settings, tenant_id="t1", user_id="u1", plan_id=plan_id,
                        user_text="确认跑一下这条视频", conversation_id="c1")
    assert got["ok"] is False and got["reason"] == "confirmation_same_turn"


def test_confirm_is_tenant_scoped(tmp_path) -> None:
    settings = _settings(tmp_path)
    plan = _plan(settings, _video(settings))
    plan_id = p.save_plan(settings, plan, tenant_id="t1", user_id="u1",
                          conversation_id="c1", user_text="分析")
    got = p.confirm_run(None, settings, tenant_id="t2", user_id="u1", plan_id=plan_id,
                        user_text="确认执行", conversation_id="c1")
    assert got["ok"] is False and got["reason"] == "plan_not_found"


def test_confirm_rejects_expired_plan(tmp_path) -> None:
    settings = _settings(tmp_path)
    plan = _plan(settings, _video(settings))
    plan_id = p.save_plan(settings, plan, tenant_id="t1", user_id="u1",
                          conversation_id="c1", user_text="分析")
    path = Path(settings.var_dir) / "agent_plans" / f"{plan_id}.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    record["expires_at"] = 1.0
    path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    got = p.confirm_run(None, settings, tenant_id="t1", user_id="u1", plan_id=plan_id,
                        user_text="确认执行", conversation_id="c1")
    assert got["ok"] is False and got["reason"] == "plan_expired"


def test_confirm_submits_once_when_the_gate_passes(tmp_path, monkeypatch) -> None:
    settings = _settings(tmp_path)
    plan = _plan(settings, _video(settings))
    plan_id = p.save_plan(settings, plan, tenant_id="t1", user_id="u1",
                          conversation_id="c1", user_text="帮我分析这条视频")
    submitted: list[dict] = []

    def fake_submit(db, settings_, box, *, tenant_id, user_id, video, task_spec, lang="zh"):
        submitted.append(dict(task_spec))
        return {"ok": True, "task_id": "task_1", "status": "queued"}

    monkeypatch.setattr(p, "submit_task", fake_submit)
    monkeypatch.setattr(p.repo, "get_video",
                        lambda db, tenant, video_id, user_id=None: {"id": video_id})
    got = p.confirm_run(None, settings, tenant_id="t1", user_id="u1", plan_id=plan_id,
                        user_text="确认执行", conversation_id="c1")
    assert got["ok"] is True and got["task_id"] == "task_1"
    assert got["confirmed_by_user"] is True
    assert len(submitted) == 1

    again = p.confirm_run(None, settings, tenant_id="t1", user_id="u1", plan_id=plan_id,
                          user_text="确认执行", conversation_id="c1")
    assert again["ok"] is True and again["already_submitted"] is True
    assert len(submitted) == 1  # 不会重复提交


def test_run_stage_rejects_unknown_stage(tmp_path) -> None:
    settings = _settings(tmp_path)
    got = p.run_stage(None, settings, tenant_id="t1", user_id="u1",
                      video=_video(settings), stage="magic")
    assert got["ok"] is False and got["reason"] == "unknown_stage"
    assert "timebase" in got["stages"]


def test_run_stage_heavy_needs_opt_in(tmp_path) -> None:
    settings = _settings(tmp_path)
    got = p.run_stage(None, settings, tenant_id="t1", user_id="u1",
                      video=_video(settings, duration=42.0), stage="detect")
    assert got["ok"] is False and got["reason"] == "heavy_opt_in_required"
    assert got["stage"] == "detect"


def test_run_stage_heavy_is_bounded_by_duration(tmp_path) -> None:
    settings = _settings(tmp_path)
    got = p.run_stage(None, settings, tenant_id="t1", user_id="u1",
                      video=_video(settings, duration=3600.0), stage="detect", heavy=True)
    assert got["ok"] is False and got["reason"] == "too_long_for_tool"


def test_build_index_honest_without_media(tmp_path) -> None:
    settings = _settings(tmp_path)
    got = p.build_index(None, settings, tenant_id="t1", user_id="u1",
                        video={"id": "v1", "duration_s": 10.0, "rel_path": "videos/nope.mp4"})
    assert got["ok"] is False and got["reason"] == "media_missing"


def test_runner_registry_roundtrip() -> None:
    class Dummy:
        pass

    dummy = Dummy()
    tasks.clear_runner()
    assert tasks.get_runner() is None
    tasks.register_runner(dummy)  # type: ignore[arg-type]
    assert tasks.get_runner() is dummy
    tasks.clear_runner()
    assert tasks.get_runner() is None


def test_submit_without_runner_is_not_a_silent_orphan(tmp_path) -> None:
    settings = _settings(tmp_path)
    tasks.clear_runner()
    got = p.submit_task(None, settings, None, tenant_id="t1", user_id="u1",
                        video=_video(settings),
                        task_spec={"mode": "analyze", "concern": "x", "pack": "traffic"})
    assert got["ok"] is False and got["reason"] == "queue_unavailable"
    assert got["message"]["zh"] and got["message"]["en"]
