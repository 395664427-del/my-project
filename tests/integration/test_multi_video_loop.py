"""多视频 A4 外层 for-each（T-20261110-03 / 033 FR-076a）。

确定性测试：不调真实模型；用假 `observe_agent` 返回与单视频循环同形的覆盖图/
工具轨迹/未看区间，验证 `core.handle_turn` 的多视频路径真的执行了两个 child、
做了三态合并与统一时间线，并且不再停在“A4 计划待确认”。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from support import H, client, login_admin, make_video, platform_settings, upload_seed_video  # noqa: F401

pytestmark = pytest.mark.integration


@pytest.fixture()
def loop_settings(tmp_path):
    return platform_settings(tmp_path, agent_loop_enabled=True, agent_open_exploration=True)


@pytest.fixture()
def loop_client(loop_settings):
    from panoptes.platform.app import create_app

    app = create_app(loop_settings)
    with TestClient(app, raise_server_exceptions=False) as c:
        c.app = app
        yield c
    app.state.runner.shutdown()


def _fake_observe(*, text: str, video_id: str, lang: str, tier: str = "standard",
                  prior_coverage: dict | None = None, duration_s: float = 0.0):
    from panoptes.agent.assistant import Reply
    from panoptes.agent.loop import runtime as loop_runtime

    duration = float(duration_s or 1.0)
    cov = loop_runtime.empty_coverage(duration)
    cov = loop_runtime.note_coverage(cov, tool="motion_map", start_s=0.0,
                                     end_s=duration)
    cov = loop_runtime.note_coverage(cov, tool="scan", start_s=0.0,
                                     end_s=duration, frames=8)
    mid = duration / 2.0
    cov = loop_runtime.note_coverage(cov, tool="dense_frames",
                                     start_s=max(0.0, mid - 0.2),
                                     end_s=min(duration, mid + 0.2),
                                     frames=8, fps=8.0)
    trace = [
        {"tool": "inspect_video_window", "ok": True,
         "summary": f"motion_map 0.0-{duration:.1f}s 0 frames"},
        {"tool": "inspect_video_window", "ok": True,
         "summary": f"scan 0.0-{duration:.1f}s 8 frames"},
        {"tool": "inspect_video_window", "ok": True,
         "summary": f"zoom {mid:.1f}-{mid:.1f}s 8 frames"},
    ]
    return Reply(
        ok=True,
        text=f"视频 {video_id}：{mid:.1f}s 附近看到一辆白色轿车；其它时段没有细看。",
        engine="openjiuwen.ReActAgent", model="fake-vision",
        input_tokens=12, output_tokens=6, latency_ms=5,
        tool_trace=trace, coverage=cov, unseen=loop_runtime.unseen(cov),
        evidence_budget={"calls": 4, "tier": tier},
    )


def _multi_observe(*, text: str, video_id: str, lang: str, tier: str = "standard",
                   video_ids: list[str] | None = None,
                   prior_coverage: dict | None = None, duration_s: float = 0.0):
    """模拟 HTTP observe_agent：多视频时走同一个 core for-each，child 递归。"""
    from panoptes.agent import core as core_mod
    from panoptes.agent.assistant import Reply
    from panoptes.platform import repo

    ids = [str(v) for v in (video_ids or []) if str(v)] or [video_id]
    if len(ids) > 1:
        db = _CLIENT_DB.get("db")
        settings = _CLIENT_DB.get("settings")
        tenant_id = _CLIENT_DB.get("tenant_id")
        user_id = _CLIENT_DB.get("user_id")
        videos = [row for vid in ids
                  if (row := repo.get_video(db, tenant_id, vid, user_id))]
        multi = core_mod._run_multi_video_loop(
            db, settings, tenant_id=tenant_id, user_id=user_id,
            conversation_id="conv-test", text=text, lang=lang,
            videos=videos, observe_agent=_multi_observe, tier=tier,
        )
        answer = multi.get("answer") or {}
        return Reply(
            ok=True, text=str((answer.get("text") or {}).get("zh") or ""),
            engine="panoptes.VideoAgentLoop.for_each",
            tool_trace=list(answer.get("tool_trace") or []),
            coverage=dict(answer.get("coverage_union") or {}),
            unseen=list(answer.get("unseen") or []),
            multi_answer=multi,
        )
    return _fake_observe(text=text, video_id=video_id, lang=lang, tier=tier,
                         prior_coverage=prior_coverage, duration_s=duration_s)


def _multi_session_runner(observe_fn):
    """T170/046 T036 adapter: wrap legacy Reply multi_answer test double into SessionTurnResult."""
    from panoptes.agent.harness import HarnessResult
    from panoptes.agent.session.service import SessionTurnResult

    def run(turn_context):
        reply = observe_fn(
            text=turn_context.task_contract.scope.model_dump(mode="json").get("query") or "",
            video_id=turn_context.working_set.fingerprints[0].source_id,
            video_ids=[fp.source_id for fp in turn_context.working_set.fingerprints],
            lang="zh",
            duration_s=2.0,
        )
        ws = turn_context.working_set
        updates = {}
        if getattr(reply, "multi_answer", None):
            from panoptes.agent.core import _legacy_runner_updates

            updates = _legacy_runner_updates(ws, reply)
        harness = HarnessResult(
            ok=bool(reply.ok),
            text=str(reply.text or ""),
            reason=str(reply.reason or ""),
            error=str(reply.error or ""),
            engine_path=str(reply.engine or "panoptes.VideoAgentLoop.for_each"),
            tool_trace=list(reply.tool_trace or []),
            run_id=turn_context.run_id,
            usage={"input_tokens": reply.input_tokens, "output_tokens": reply.output_tokens},
        )
        return SessionTurnResult(
            working_set=ws,
            harness=harness,
            updates=updates,
            stop_kwargs={} if reply.ok else {"stop_reason": "capability_blocked"},
            multi_reply=reply,
        )

    return run


_CLIENT_DB: dict = {}


def test_multi_video_runs_real_for_each_not_plan_pending(loop_client, tmp_path) -> None:
    from panoptes.agent import core
    from panoptes.platform import repo

    login_admin(loop_client)
    first = upload_seed_video(loop_client, make_video(tmp_path / "m1.mp4", 2.0), "m1.mp4")
    second = upload_seed_video(loop_client, make_video(tmp_path / "m2.mp4", 2.0), "m2.mp4")
    row = loop_client.app.state.db.one(
        "SELECT tenant_id, id FROM users WHERE username = ?", ("jamespang",))
    principal = dict(row)
    conv = repo.create_conversation(
        loop_client.app.state.db, tenant_id=principal["tenant_id"],
        user_id=principal["id"], title="multi")
    settings = loop_client.app.state.settings
    box = loop_client.app.state.box
    _CLIENT_DB.update({"db": loop_client.app.state.db, "settings": settings,
                       "tenant_id": principal["tenant_id"],
                       "user_id": principal["id"]})
    result = core.handle_turn(
        loop_client.app.state.db, settings, box,
        tenant_id=principal["tenant_id"], user_id=principal["id"],
        conversation_id=conv["id"],
        text="这两段视频里那辆白车是不是同一线索？",
        lang="zh", video_ids=[first["id"], second["id"]],
        context={"reasoning": "auto", "requested_mode": "auto"},
        session_turn_runner=_multi_session_runner(_multi_observe),
    )
    assert result["status"] in ("answered", "degraded")
    assert result["requires_confirmation"] is False
    assert result["plan"] is None
    assert result["routing"]["executed"] == "investigation_session"
    assert {item["source_id"] for item in result["session"]["session"]["source_refs"]} == {
        first["id"], second["id"],
    }
    answer = result["answer"]
    assert answer["level"] == "A4"
    assert answer["execution_consistency"] == "unified_video_loop"
    assert answer["migration"]["status"] == "for_each_loop_wired"
    assert answer["migration"]["real_executor_wired"] is True
    assert len(answer["children"]) == 2
    assert all(child["tool_trace"] for child in answer["children"])
    assert all(child["coverage"] for child in answer["children"])
    assert answer["merge"]["overall_state"] == "insufficient_evidence"
    assert answer["timeline"]["entries"], "联合时间线必须来自实际取证窗口"
    assert answer["unseen"], "每个 child 的未看区间必须随回答返回"
    assert "未看" in answer["text"]["zh"]
    assert "同一辆车" in answer["text"]["zh"]
    assert "same vehicle" in answer["text"]["en"]
    # 两个 child 都调用了一次，不是“确认后再说”。
    tool_names = [item["tool"] for item in answer["tool_trace"]]
    assert tool_names.count("inspect_video_window") == 6
    assert {item["child_video_id"] for item in answer["tool_trace"]} == {
        first["id"], second["id"]}


def test_multi_video_child_failure_is_named_and_does_not_hide_other(
    loop_client, tmp_path,
) -> None:
    from panoptes.agent import core
    from panoptes.platform import repo

    login_admin(loop_client)
    first = upload_seed_video(loop_client, make_video(tmp_path / "ok.mp4", 2.0), "ok.mp4")
    second = upload_seed_video(loop_client, make_video(tmp_path / "bad.mp4", 2.0), "bad.mp4")
    row = loop_client.app.state.db.one(
        "SELECT tenant_id, id FROM users WHERE username = ?", ("jamespang",))
    principal = dict(row)
    conv = repo.create_conversation(
        loop_client.app.state.db, tenant_id=principal["tenant_id"],
        user_id=principal["id"], title="multi-fail")

    _CLIENT_DB.update({"db": loop_client.app.state.db,
                       "settings": loop_client.app.state.settings,
                       "tenant_id": principal["tenant_id"],
                       "user_id": principal["id"]})

    def observe(*, text, video_id, lang, tier="standard",
                video_ids=None, prior_coverage=None, duration_s=0.0):
        from panoptes.agent.assistant import Reply

        ids = [str(v) for v in (video_ids or []) if str(v)] or [video_id]
        if len(ids) > 1:
            videos = [row for vid in ids
                      if (row := repo.get_video(
                          _CLIENT_DB["db"], _CLIENT_DB["tenant_id"], vid,
                          _CLIENT_DB["user_id"]))]
            multi = core._run_multi_video_loop(
                _CLIENT_DB["db"], _CLIENT_DB["settings"],
                tenant_id=_CLIENT_DB["tenant_id"], user_id=_CLIENT_DB["user_id"],
                conversation_id="conv-test", text=text, lang=lang,
                videos=videos, observe_agent=observe, tier=tier,
            )
            answer = multi.get("answer") or {}
            return Reply(
                ok=True, text=str((answer.get("text") or {}).get("zh") or ""),
                engine="panoptes.VideoAgentLoop.for_each",
                tool_trace=list(answer.get("tool_trace") or []),
                coverage=dict(answer.get("coverage_union") or {}),
                unseen=list(answer.get("unseen") or []),
                multi_answer=multi,
            )
        if video_id == second["id"]:
            return Reply(ok=False, reason="timeout", error="timed out",
                         engine="openjiuwen.ReActAgent")
        return _fake_observe(text=text, video_id=video_id, lang=lang, tier=tier,
                             prior_coverage=prior_coverage, duration_s=duration_s)

    result = core.handle_turn(
        loop_client.app.state.db, loop_client.app.state.settings,
        loop_client.app.state.box,
        tenant_id=principal["tenant_id"], user_id=principal["id"],
        conversation_id=conv["id"],
        text="这两段视频里那辆白车是不是同一线索？",
        lang="zh", video_ids=[first["id"], second["id"]],
        context={"reasoning": "auto", "requested_mode": "auto"},
        session_turn_runner=_multi_session_runner(observe),
    )
    assert result["status"] == "degraded"
    children = {child["video_id"]: child for child in result["answer"]["children"]}
    assert children[second["id"]]["status"] == "failed"
    assert children[second["id"]]["error_zh"]
    assert children[second["id"]]["error_en"]
    limitations = " ".join(result["answer"]["limitations"])
    assert second["id"] in limitations or second["id"] in result["answer"]["text"]["zh"]
    assert result["degradations"]
