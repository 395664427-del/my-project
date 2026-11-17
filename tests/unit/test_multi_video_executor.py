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
