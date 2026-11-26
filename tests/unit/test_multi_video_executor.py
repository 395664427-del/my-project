"""T-20261110-03：A4 真实子执行器的 child view / 迁移标注 / 重复媒体声明。"""

from __future__ import annotations

from types import SimpleNamespace

from panoptes.agent import investigation, multi_video
from panoptes.agent.assistant import Reply
from panoptes.agent.loop import runtime as loop_runtime


def _reply(*, video_id: str, duration: float = 10.0, ok: bool = True) -> Reply:
    cov = loop_runtime.empty_coverage(duration)
    cov = loop_runtime.note_coverage(cov, tool="motion_map", start_s=0.0, end_s=duration)
    cov = loop_runtime.note_coverage(cov, tool="scan", start_s=0.0, end_s=duration,
                                     frames=8)
    cov = loop_runtime.note_coverage(cov, tool="dense_frames", start_s=3.0, end_s=5.0,
                                     frames=12, fps=6.0)
    return Reply(
        ok=ok, text=(f"视频 {video_id}：3.0–5.0s 看到一辆白色轿车。" if ok else ""),
        reason="" if ok else "timeout",
        engine="openjiuwen.ReActAgent", model="fake",
        input_tokens=10, output_tokens=4, latency_ms=12,
        tool_trace=([
            {"tool": "inspect_video_window", "ok": True,
             "summary": f"motion_map 0.0-{duration:.1f}s 0 frames"},
            {"tool": "inspect_video_window", "ok": True,
             "summary": "dense_frames 3.0-5.0s 12 frames"},
        ] if ok else []),
        coverage=cov, unseen=loop_runtime.unseen(cov),
        evidence_budget={"calls": 4},
    )


def test_child_view_keeps_coverage_trace_unseen_and_unknown_claim() -> None:
    video = {"id": "vA", "name": "camA", "duration_s": 10.0}
    view = multi_video.child_view_from_reply(
        _reply(video_id="vA"), video, goal="白车是不是同一线索")
    assert view["status"] == "completed"
    assert view["coverage"]["duration_s"] == 10.0
    assert view["fine_windows"] == [{"t_start": 3.0, "t_end": 5.0}]
    assert view["unseen"], "未细看区间必须随 child 返回"
    assert len(view["tool_trace"]) == 2
    assert view["events"], "实际取证窗口要进联合时间线"
    assert view["claims"][0]["state"] == "suspected", "实际观察可形成疑似 Claim，但不能确认身份"
    assert view["claims"][0]["claim_key"] == multi_video.CLAIM_KEY
    assert view["claims"][0]["evidence"][0]["t_start"] == 3.0
    assert view["error_zh"] == "" and view["error_en"] == ""


def test_child_failure_is_bilingual_and_has_no_fake_claim() -> None:
    video = {"id": "vB", "name": "camB", "duration_s": 10.0}
    view = multi_video.child_view_from_reply(
        _reply(video_id="vB", ok=False), video, goal="q")
    assert view["status"] == "failed"
    assert view["claims"] == []
    assert "超时" in view["error_zh"]
    assert "timed out" in view["error_en"]
    assert view["coverage"]["duration_s"] == 10.0


def _videos() -> list[dict]:
    return [
        {"id": "vA", "name": "camA", "duration_s": 10.0, "sha256": "same"},
        {"id": "vB", "name": "camB", "duration_s": 10.0, "sha256": "same"},
    ]


def _investigate(real: bool) -> dict:
    def run_child(video, tasks):
        return multi_video.child_view_from_reply(
            _reply(video_id=str(video["id"])), video, goal="白车")

    return investigation.investigate(
        None, SimpleNamespace(var_dir="/tmp"), tenant_id="t1", user_id="u1",
        video_ids=[v["id"] for v in _videos()], videos=_videos(),
        run_child=run_child,
        executor_name=(investigation.EXECUTOR_AGENT_LOOP if real else ""),
    )


def test_real_executor_unifies_label_and_returns_child_views() -> None:
    result = _investigate(real=True)
    assert result["status"] == "ok"
    assert result["execution_consistency"] == "unified_video_loop"
    assert result["migration"]["status"] == "for_each_loop_wired"
    assert result["migration"]["real_executor_wired"] is True
    assert len(result["child_views"]) == 2
    assert all(view["tool_trace"] for view in result["child_views"])
    assert result["merge"]["overall_state"] == "insufficient_evidence"
    assert result["dossier"]["media_duplicates"]["independent_evidence"] is False
    assert "独立" in result["dossier"]["media_duplicates"]["declarations_zh"][0]
    assert result["dossier"]["execution_consistency"] == "unified_video_loop"


def test_injected_synthetic_executor_keeps_bypass_label() -> None:
    result = _investigate(real=False)
    assert result["execution_consistency"] == "bypass_pending_migration"
    assert result["migration"]["status"] == "for_each_skeleton"
    assert result["migration"]["executor"] == investigation.EXECUTOR_INJECTED
    assert any("真实子执行器未接" in item
               for item in result["migration"]["pending_zh"])


def test_artifact_fallback_still_declares_no_real_executor() -> None:
    result = investigation.investigate(
        None, SimpleNamespace(var_dir="/tmp"), tenant_id="t1", user_id="u1",
        video_ids=["vA", "vB"], videos=_videos())
    assert result["migration"]["executor"] == investigation.EXECUTOR_ARTIFACTS
    assert result["migration"]["real_executor_wired"] is False
    assert result["execution_consistency"] == "bypass_pending_migration"
    assert "没有已分析产物" in " ".join(result["dossier"]["limitations"])


# --- 回归：suspected 无证据 claim 不得让整轮 investigate 500（容器多视频实测缺陷） ---

def _sampled_only_reply(video_id: str, duration: float = 14.0) -> Reply:
    """有答文、但只有抽样覆盖（无 inspected/measured 细看窗口）的子勘查。"""
    cov = loop_runtime.empty_coverage(duration)
    cov = loop_runtime.note_coverage(cov, tool="scan", start_s=0.0, end_s=duration, frames=12)
    return Reply(
        ok=True, text=f"视频 {video_id}：全程为站台，列车驶过，未见异常。",
        engine="panoptes.InvestigationSession.child", model="fake",
        input_tokens=10, output_tokens=4, latency_ms=12,
        tool_trace=[{"tool": "inspect_video_window", "ok": True,
                     "summary": f"scan 0.0-{duration:.1f}s 12 frames"}],
        coverage=cov, unseen=loop_runtime.unseen(cov), evidence_budget={"calls": 2},
    )


def test_sampled_only_child_claim_cites_sampled_evidence_not_500() -> None:
    video = {"id": "vS", "name": "subway", "duration_s": 14.0}
    view = multi_video.child_view_from_reply(_sampled_only_reply("vS"), video, goal="列车")
    claim = view["claims"][0]
    # 没有细看窗口时退回真实抽样窗口作证据（kind 如实标 sampled_window）。
    # 状态由 claim_state_for_reply 决定（无细看 → unreviewed），但必须带证据，
    # 否则库层 normalize_claim 拒收 → 整轮 500。
    assert claim["state"] in ("suspected", "unreviewed")
    assert claim["evidence"], "需证据态必须带证据引用，否则库层拒收 → 500"
    assert claim["evidence"][0]["kind"] == "sampled_window"
    # 库层门必须能规整这条 claim（不抛 MultisourceError）。
    from panoptes.agent.loop import multisource as ms
    ms.normalize_claim(claim)


def test_text_only_child_without_windows_downgrades_to_unknown() -> None:
    video = {"id": "vT", "name": "subway", "duration_s": 14.0}
    reply = Reply(ok=True, text="一段没有取证窗口的文字回答。",
                  engine="panoptes.InvestigationSession.child", model="fake",
                  coverage=loop_runtime.empty_coverage(14.0), tool_trace=[])
    view = multi_video.child_view_from_reply(reply, video, goal="q")
    claim = view["claims"][0]
    assert claim["state"] == "unknown", "无证据窗口不得保留 suspected/confirmed"
    assert claim["evidence"] == []
    assert claim.get("downgrade_reason_zh"), "降级必须留双语原因"
    from panoptes.agent.loop import multisource as ms
    ms.normalize_claim(claim)  # unknown 允许空证据，不抛


def test_investigate_survives_sampled_only_children() -> None:
    videos = [{"id": "vS1", "duration_s": 14.0}, {"id": "vS2", "duration_s": 14.0}]

    def run_child(video, tasks):
        return multi_video.child_view_from_reply(
            _sampled_only_reply(str(video["id"])), video, goal="列车")

    result = investigation.investigate(
        None, SimpleNamespace(var_dir="/tmp"), tenant_id="t1", user_id="u1",
        video_ids=[v["id"] for v in videos], videos=videos,
        run_child=run_child, executor_name=investigation.EXECUTOR_AGENT_LOOP)
    assert result["status"] == "ok"
    assert len(result["child_views"]) == 2


def test_session_result_child_with_inspect_window_keeps_evidence() -> None:
    """复刻容器真实 500：session 子结果只有 inspect_video_window 信封（无细看工具）。"""
    video = {"id": "v_2e50", "duration_s": 14.0}
    result = {
        "child_status": "completed",
        "answer_text": "站台列车驶过，未见越线。",
        "child_investigation_id": "inv_child",
        "observation_envelopes": [{
            "typed_payload": {
                "tool": "inspect_video_window",
                "observation": "0.0–14.0s 站台，列车驶过。",
                "window": {"t_start": 0.0, "t_end": 14.0},
                "timestamps": [0.0, 2.0, 4.0, 6.0],
            },
        }],
        "usage": {"input_tokens": 100, "output_tokens": 20},
    }
    view = multi_video.child_view_from_session_result(result, video, goal="列车")
    claim = view["claims"][0]
    assert claim["evidence"], "真实取证窗口必须成为证据，不得为空（否则 500）"
    from panoptes.agent.loop import multisource as ms
    ms.normalize_claim(claim)


def test_investigate_sanitizes_invalid_injected_claim_instead_of_500() -> None:
    videos = [{"id": "vX", "duration_s": 14.0}, {"id": "vY", "duration_s": 14.0}]

    def run_child(video, tasks):
        # 注入一个"需证据态却无证据"的非法 claim（模拟旧执行器/异常路径）。
        return {
            "video_id": str(video["id"]), "status": "completed",
            "duration_s": 14.0, "coverage": loop_runtime.empty_coverage(14.0),
            "events": [], "claims": [{
                "claim_id": f"claim_{video['id']}_obs", "claim_key": "cross_video_observation",
                "state": "suspected", "statement_zh": "疑似", "statement_en": "suspected",
                "evidence": [],
            }],
        }

    result = investigation.investigate(
        None, SimpleNamespace(var_dir="/tmp"), tenant_id="t1", user_id="u1",
        video_ids=[v["id"] for v in videos], videos=videos, run_child=run_child)
    assert result["status"] == "ok"
    for view in result["child_views"]:
        assert view["claims"][0]["state"] == "unknown"
        assert view["claim_downgrades"], "降级必须可审计"


# --- 回归：段号按附件顺序稳定绑定（容器多视频"第N段"错绑缺陷） ---

def test_investigate_orders_by_request_and_assigns_stable_ordinals() -> None:
    # videos 按 DB/字母序给出；请求（附件）顺序与之不同。
    videos = [
        {"id": "v_c6f5", "duration_s": 14.0},
        {"id": "v_2e50", "duration_s": 14.0},
        {"id": "v_df15", "duration_s": 14.0},
    ]
    request = ["v_df15", "v_2e50", "v_c6f5"]

    def run_child(video, tasks):
        return multi_video.child_view_from_reply(
            _sampled_only_reply(str(video["id"])), video, goal="q")

    result = investigation.investigate(
        None, SimpleNamespace(var_dir="/tmp"), tenant_id="t1", user_id="u1",
        video_ids=request, videos=videos, run_child=run_child,
        executor_name=investigation.EXECUTOR_AGENT_LOOP)
    assert [v["video_id"] for v in result["dossier"]["videos"]] == request
    assert [v["source_ordinal"] for v in result["dossier"]["videos"]] == [1, 2, 3]
    assert [v["video_id"] for v in result["child_views"]] == request
    assert [v["source_ordinal"] for v in result["child_views"]] == [1, 2, 3]
    # 合并/覆盖行也带段号，消费方可稳定呈现。
    assert all("source_ordinal" in row for row in result["merge"]["children"])


def test_child_goal_carries_attachment_ordinal() -> None:
    goal = multi_video.child_goal("q", {"id": "v_2e50", "duration_s": 14.0, "source_ordinal": 2})
    assert "第 2 段" in goal
    goal_en = multi_video.child_goal("q", {"id": "v_2e50", "duration_s": 14.0, "source_ordinal": 2}, lang="en")
    assert "segment 2" in goal_en
