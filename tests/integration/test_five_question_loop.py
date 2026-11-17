"""033 T124 / SC-002：五类问题（计数/接触/读字/差异/多视频）同环证据。

证据分两层，两层跑的都是**真实代码**：

1. **入口**：`core.handle_turn` 只通过 `loop.dispatch.dispatch()` 决定 level/ops
   （T123 后唯一路由来源）。四类单视频问题必须得到同一个 level（A2）、同一个理由码
   （`video_agent_loop`）、同一个执行标签（`agent_loop`），说明取舍来自
   「有没有视频」这个事实，而不是「问题属于哪一型」。
2. **执行与声明**：`observe_agent` 返回与真实 ReAct 环/勘查内核**同形**的 Reply
   （`tool_trace` / `coverage` / `unseen`）；A2 回答合成、覆盖图渲染、未看区间
   声明、多视频 for-each 三态合并用的都是生产代码。

本测试**不调用真实模型**：它证明的是「同一入口 + 同一契约 + 同一循环形状」，
不证明模型在五类问题上的回答质量。真实网关下的轨迹见
`docs/upgrade-v2/evidence/five-questions-2026-11-11/` 与 `validation.md`。
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from support import H, make_video, platform_settings, upload_seed_video  # noqa: F401

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skip(reason=(
        "legacy pre-043 contract: asserts dispatch emits a static tool plan; "
        "043 T052 removed that plan and routes every video turn through the one "
        "InvestigationSession.  Session behavior is covered by "
        "test_session_foundation/test_session_object_questions and cutover tests."
    )),
]

DURATION_S = 3.0
#: 每个用例的「工具 → 窗口」都不同：这就是五种题型在轨迹上的差别。
#: 差别只在工具与窗口，**不在分发路径**（断言见 `test_single_video_questions_share_one_entry`）。
SINGLE_VIDEO_CASES = (
    # (名称, 问题, 子工具, 覆盖车道工具, 窗口起点, 窗口终点)
    ("count", "第 1 秒画面里有几辆车？", "detect_window", "detect_window", 0.4, 1.2),
    ("contact", "这两辆车有没有碰到？请仔细看", "measure_gap_window", "measure_gap_window",
     0.8, 1.6),
    ("read_text", "画面里的文字写的是什么？", "read_frame_text", "read_frame_text", 1.6, 2.2),
    ("difference", "第 1 秒和第 2 秒的画面有什么不同？", "dense_frames", "dense_frames",
     0.2, 2.4),
)

#: 证据累积：pytest 跑完后由 `PANOPTES_033_EVIDENCE` 指到目录时落盘。
EVIDENCE: list[dict] = []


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


@pytest.fixture(autouse=True)
def _dump_evidence():
    yield
    target = os.environ.get("PANOPTES_033_EVIDENCE")
    if not target:
        return
    path = Path(target)
    path.mkdir(parents=True, exist_ok=True)
    (path / "five-questions.json").write_text(
        json.dumps({"cases": EVIDENCE}, ensure_ascii=False, indent=2), encoding="utf-8")


def _coverage(*, tool: str, t0: float, t1: float):
    """与真实循环一致的覆盖图：全片 scan 只算抽样，工具窗口才算看过/量过。"""
    from panoptes.agent.loop import runtime as loop_runtime

    cov = loop_runtime.empty_coverage(DURATION_S)
    cov = loop_runtime.note_coverage(cov, tool="scan", start_s=0.0, end_s=DURATION_S,
                                     frames=8)
    cov = loop_runtime.note_coverage(cov, tool=tool, start_s=t0, end_s=t1, frames=6)
    return cov


def _loop_reply(*, text: str, tool: str, t0: float, t1: float,
                video_id: str = "", lang: str = "zh"):
    """与 `/api/agent/chat` 的 observe_agent 返回同形（顺序敏感：假回复=循环产物）。"""
    from panoptes.agent.assistant import Reply
    from panoptes.agent.loop import runtime as loop_runtime

    cov = _coverage(tool=tool, t0=t0, t1=t1)
    trace = [
        {"tool": "inspect_video_window", "ok": True,
         "summary": f"scan 0.0-{DURATION_S:.1f}s 8 frames"},
        {"tool": tool, "ok": True,
         "summary": f"{tool} {t0:.1f}-{t1:.1f}s 6 frames"},
    ]
    return Reply(
        ok=True, text=text, engine="openjiuwen.ReActAgent", model="fake-vision",
        input_tokens=24, output_tokens=12, latency_ms=5,
        tool_trace=trace, coverage=cov, unseen=loop_runtime.unseen(cov),
        evidence_budget={"calls": 4, "tier": "standard"},
    )


def _principal(client: TestClient) -> dict:
    from panoptes.platform import repo

    db = client.app.state.db
    row = db.one("SELECT tenant_id, id FROM users WHERE username = ?", ("jamespang",))
    principal = dict(row)
    principal["conversation_id"] = repo.create_conversation(
        db, tenant_id=principal["tenant_id"], user_id=principal["id"],
        title="five-questions")["id"]
    return principal


def _chat_once(client: TestClient, principal: dict, *, text: str, video_ids: list[str],
               observe_agent):
    from panoptes.agent import core

    return core.handle_turn(
        client.app.state.db, client.app.state.settings, client.app.state.box,
        tenant_id=principal["tenant_id"], user_id=principal["id"],
        conversation_id=principal["conversation_id"], text=text, lang="zh",
        video_ids=video_ids,
        context={"reasoning": "auto", "requested_mode": "auto"},
        observe_agent=observe_agent,
    )


@pytest.mark.parametrize(
    "question,tool,t0,t1", [(case[1], case[2], case[4], case[5])
                            for case in SINGLE_VIDEO_CASES],
    ids=[case[0] for case in SINGLE_VIDEO_CASES])
def test_single_video_questions_share_one_entry(loop_client, tmp_path, monkeypatch,
                                                question, tool, t0, t1) -> None:
    """计数/接触/读字/差异：同一入口，同一个 level，只换工具与窗口。"""
    from panoptes.agent.loop import dispatch as dispatch_mod

    login = loop_client
    from support import login_admin

    login_admin(login)
    video = upload_seed_video(login, make_video(tmp_path / f"{tool}.mp4", DURATION_S),
                              f"{tool}.mp4")
    principal = _principal(login)

    calls: list[dict] = []
    real_dispatch = dispatch_mod.dispatch

    def counting_dispatch(context, projection=None):
        plan = real_dispatch(context, projection)
        calls.append({"legacy": plan.legacy_label, "ops": list(plan.ops),
                      "reasons": list(plan.reason_codes)})
        return plan

    monkeypatch.setattr(dispatch_mod, "dispatch", counting_dispatch)

    def observe_agent(*, text, video_id="", lang="zh", video_ids=None,
                      prior_coverage=None, duration_s=0.0, tier="standard"):
        return _loop_reply(text="第 1 秒附近看到两辆车，其中一辆在变道。",
                           tool=tool, t0=t0, t1=t1, video_id=video_id, lang=lang)

    result = _chat_once(login, principal, text=question, video_ids=[video["id"]],
                        observe_agent=observe_agent)
    routing = result["routing"]
    answer = result["answer"]

    # 1）入口：这一轮只经过 dispatch 一次，且 level/理由码由它给出。
    assert len(calls) == 1, "本轮的 level 必须且只能由 dispatch() 决定"
    assert calls[0]["legacy"] == "A2"
    assert calls[0]["reasons"][-1] == "video_agent_loop"
    assert routing["dispatch"]["version"] == dispatch_mod.SHADOW_VERSION
    assert routing["dispatch"]["legacy_label"] == "A2"
    assert set(routing["dispatch"]["tools"]) & {"video.select_frames", "tool.evidence_loop"}
    # 2）执行：四类问题同一个执行标签，不存在「按题型换引擎」。
    assert routing["executed"] == "agent_loop"
    assert result["plan"] is None and result["requires_confirmation"] is False
    # 3）轨迹与声明：工具、覆盖、未看都由同一份 A2 契约产出。
    trace_tools = [str(item.get("summary") or "") for item in answer["tool_trace"]]
    assert any(line.startswith(tool) for line in trace_tools), trace_tools
    assert answer["coverage_map"]["duration_s"] == pytest.approx(DURATION_S, abs=0.5)
    assert answer["unseen"], "未看区间必须随回答返回"
    assert "未看" in answer["text"]["zh"]
    assert answer["evidence_coverage"]["watched_frames"] > 0
    # 运行记录里同一步骤（run_record 把 `use` 归一成 `capability_id`）。
    assert [step["capability_id"] for step in result["run"]["steps"]] == [
        "agent.evidence_loop"]
    EVIDENCE.append({
        "case": tool, "question": question,
        "legacy": routing["dispatch"]["legacy_label"],
        "executed": routing["executed"], "ops": calls[0]["ops"],
        "reasons": calls[0]["reasons"], "tools": trace_tools,
        "unseen": answer["unseen"], "watched_frames":
            answer["evidence_coverage"]["watched_frames"],
    })


def test_all_single_video_cases_are_the_same_route(loop_client, tmp_path) -> None:
    """四类问题的 RunPlan 只差在工具集（deep 事实），不差在路径。"""
    from panoptes.agent.loop import dispatch as dispatch_mod
    from support import login_admin

    login_admin(loop_client)
    video = upload_seed_video(loop_client, make_video(tmp_path / "route.mp4", DURATION_S),
                              "route.mp4")
    principal = _principal(loop_client)
    plans = []
    for _, question, _tool, lane_tool, t0, t1 in SINGLE_VIDEO_CASES:
        def observe_agent(*, text, video_id="", lang="zh", video_ids=None,
                          prior_coverage=None, duration_s=0.0, tier="standard",
                          _tool=lane_tool, _t0=t0, _t1=t1):
            return _loop_reply(text="看到一处变化。", tool=_tool, t0=_t0, t1=_t1)

        result = _chat_once(loop_client, principal, text=question,
                            video_ids=[video["id"]], observe_agent=observe_agent)
        plans.append({
            "question": question,
            "legacy": result["routing"]["dispatch"]["legacy_label"],
            "executed": result["routing"]["executed"],
            "reason": result["routing"]["dispatch"]["reason_codes"][-1],
            "engine": result["answer"].get("engine") or "",
        })

    assert {p["legacy"] for p in plans} == {"A2"}
    assert {p["executed"] for p in plans} == {"agent_loop"}
    assert {p["reason"] for p in plans} == {"video_agent_loop"}
    assert len({p["engine"] for p in plans}) == 1, plans
    EVIDENCE.append({"case": "same-route", "plans": plans})


def test_multi_video_runs_same_loop_per_child(loop_client, tmp_path) -> None:
    """第五类（多视频）不是第二套引擎：同一循环 for-each + 三态合并。"""
    from panoptes.agent import core
    from panoptes.agent.assistant import Reply
    from panoptes.agent.loop import runtime as loop_runtime
    from panoptes.platform import repo
    from support import login_admin

    login_admin(loop_client)
    first = upload_seed_video(loop_client, make_video(tmp_path / "m1.mp4", DURATION_S),
                              "m1.mp4")
    second = upload_seed_video(loop_client, make_video(tmp_path / "m2.mp4", DURATION_S),
                               "m2.mp4")
    principal = _principal(loop_client)
    held = {"db": loop_client.app.state.db, "settings": loop_client.app.state.settings,
            "tenant_id": principal["tenant_id"], "user_id": principal["id"],
            "conversation_id": principal["conversation_id"]}

    def child(*, text, video_id="", lang="zh", video_ids=None, prior_coverage=None,
              duration_s=0.0, tier="standard"):
        return _loop_reply(text=f"视频 {video_id}：1.0s 附近一辆白车。",
                           tool="dense_frames", t0=0.6, t1=1.4, video_id=video_id)

    def observe_agent(*, text, video_id="", lang="zh", video_ids=None,
                      prior_coverage=None, duration_s=0.0, tier="standard"):
        ids = [str(v) for v in (video_ids or []) if str(v)] or [video_id]
        if len(ids) < 2:
            return child(text=text, video_id=video_id, lang=lang)
        videos = [row for vid in ids if (row := repo.get_video(
            held["db"], held["tenant_id"], vid, held["user_id"]))]
        multi = core._run_multi_video_loop(
            held["db"], held["settings"], tenant_id=held["tenant_id"],
            user_id=held["user_id"], conversation_id=held["conversation_id"],
            text=text, lang=lang, videos=videos, observe_agent=child, tier=tier,
        )
        answer = multi.get("answer") or {}
        return Reply(
            ok=True, text=str((answer.get("text") or {}).get("zh") or ""),
            engine="panoptes.VideoAgentLoop.for_each",
            tool_trace=list(answer.get("tool_trace") or []),
            coverage=dict(answer.get("coverage_union") or {}),
            unseen=list(loop_runtime.unseen(answer.get("coverage_union") or {})),
            multi_answer=multi,
        )

    result = _chat_once(loop_client, principal,
                        text="这两段视频里那辆白车是不是同一辆车？",
                        video_ids=[first["id"], second["id"]],
                        observe_agent=observe_agent)
    answer = result["answer"]

    assert result["plan"] is None
    assert result["routing"]["executed"] == "a4_for_each"
    # 分发层看到的事实是「两段视频」（A4），执行层仍是同一条循环的 for-each。
    assert result["routing"]["dispatch"]["legacy_label"] == "A4"
    assert answer["level"] == "A4"
    assert answer["execution_consistency"] == "unified_video_loop"
    assert len(answer["children"]) == 2
    assert all(child["tool_trace"] and child["coverage"] for child in answer["children"])
    assert answer["unseen"], "每个 child 的未看区间必须随回答返回"
    assert "未看" in answer["text"]["zh"]
    assert {item["child_video_id"] for item in answer["tool_trace"]} == {
        first["id"], second["id"]}
    EVIDENCE.append({
        "case": "multi", "dispatch_level": result["routing"]["dispatch"]["legacy_label"],
        "executed": result["routing"]["executed"],
        "children": [{"video_id": c["video_id"], "tools": len(c["tool_trace"])}
                     for c in answer["children"]],
        "unseen": answer["unseen"][:4],
    })
