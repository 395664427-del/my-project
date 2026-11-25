"""055 T069（项4a）：子勘查判别式测量搬进 claim → 区域融合证据三元组可核验。

只搬真实成功检测调用（宪法 III），无测量诚实返回 None；融合 confirmed 门不放宽。
"""
from __future__ import annotations

from types import SimpleNamespace

from panoptes.agent.multi_video import _claim, _detector_measurement
from panoptes.agent.investigation import _semantic_track_from_views
from panoptes.agent.session.region_fusion import fuse_region_events

TENANT, USER = "t_region", "u_region"
WALL = "2026-07-29T07:00:00+00:00"


def _reply(tool_trace=None, text="站台稀疏，无人越线。", ok=True):
    return SimpleNamespace(
        ok=ok, text=text, tool_trace=tool_trace or [],
        coverage={"inspected": [{"t_start": 10.0, "t_end": 20.0}]},
        input_tokens=100, output_tokens=20,
    )


def test_detector_measurement_extracted_from_real_calls():
    reply = _reply(tool_trace=[
        {"tool": "detect_window", "ok": True, "summary": "12 car + 3 person @21.4s",
         "cost_kind": "zero_token"},
        {"tool": "count_instances", "ok": True, "summary": "person criterion=dwell n=4",
         "cost_kind": "zero_token"},
        {"tool": "inspect_video_window", "ok": True, "summary": "visual"},  # 非测量工具
    ])
    m = _detector_measurement(reply)
    assert m is not None
    assert m["kind"] == "detector_window"
    assert m["tool_count"] == 2  # 只计判别式测量工具
    assert m["aggregation"] == "none_cross_camera"
    assert {t["tool"] for t in m["tools"]} == {"detect_window", "count_instances"}


def test_detector_measurement_none_without_real_measurement():
    assert _detector_measurement(_reply(tool_trace=[])) is None
    # 失败调用不计入
    assert _detector_measurement(_reply(tool_trace=[
        {"tool": "detect_window", "ok": False, "summary": "x"}])) is None
    # 仅视觉观察（无判别式测量）→ None
    assert _detector_measurement(_reply(tool_trace=[
        {"tool": "inspect_video_window", "ok": True, "summary": "visual"}])) is None


def test_claim_carries_measurement_when_detector_ran():
    reply = _reply(tool_trace=[
        {"tool": "detect_window", "ok": True, "summary": "3 person @15s", "cost_kind": "zero_token"}])
    fine = [{"t_start": 10.0, "t_end": 20.0}]
    claim = _claim({"id": "v_a"}, reply, goal="区域异常", fine_spans=fine, lang="zh")
    assert "measurement" in claim
    assert claim["measurement"]["kind"] == "detector_window"
    # 无测量时 claim 不带 measurement（诚实）
    claim2 = _claim({"id": "v_a"}, _reply(tool_trace=[]), goal="q", fine_spans=fine, lang="zh")
    assert "measurement" not in claim2


def _source(source_id, camera_id, content_hash):
    return {
        "source_id": source_id, "camera_id": camera_id, "content_hash": content_hash,
        "independence_group_id": source_id, "duplicate_of": None,
        "timebase_id": f"tb_{source_id}", "timebase_version": "v1", "media_kind": "video",
        "time_semantics": "camera_relative", "clock_offset_s": 0.0,
        "clock_uncertainty_s": 0.5, "media_start_wall_time": WALL,
    }


def test_semantic_measurement_enables_body_eligible_confirmed():
    """语义轨携带真实测量 + 原话 + 帧窗 + shared 对齐 → confirmed 进正文（门不放宽）。"""
    reply = _reply(tool_trace=[
        {"tool": "detect_window", "ok": True, "summary": "3 person dwell @15s",
         "cost_kind": "zero_token"}])
    fine = [{"t_start": 10.0, "t_end": 20.0}]
    claim = _claim({"id": "v_a"}, reply, goal="区域异常", fine_spans=fine, lang="zh")
    claim["event_type"] = "zone_intrusion"
    claim["subject_key"] = "zone1"
    claim["subject_key_kind"] = "zone_region"
    view = {"video_id": "v_a", "child_investigation_id": "inv_child_a", "claims": [claim]}
    semantic = _semantic_track_from_views([view])
    assert semantic[0]["claims"][0]["measurement"] is not None
    inputs = {
        "investigation_id": "inv_region_069", "group_id": "rg_fixture",
        "sources": [_source("v_a", "camA", "hash_aaaa1111")],
        "measurement_track": [],  # 无平台任务测量轨，纯语义轨测量
        "semantic_track": semantic,
    }
    fusion = fuse_region_events(inputs, tenant_id=TENANT, user_id=USER)
    assert fusion["model_calls"] == 0
    fused = fusion["fused_events"]
    assert len(fused) == 1
    ev = fused[0]
    assert ev["status"] == "confirmed", ev
    assert ev["body_eligible"] is True
    assert ev["evidence"]["measurement"] is not None
    assert ev["evidence"]["model_quotes"]
    assert ev["evidence"]["frames"]


def test_semantic_without_measurement_stays_out_of_body():
    """无测量 → 三元组缺 → 诚实进局限，body_eligible=False（不绕过门）。"""
    reply = _reply(tool_trace=[])  # 仅视觉，无判别式测量
    fine = [{"t_start": 10.0, "t_end": 20.0}]
    claim = _claim({"id": "v_a"}, reply, goal="q", fine_spans=fine, lang="zh")
    claim["event_type"] = "zone_intrusion"
    claim["subject_key"] = "zone1"
    claim["subject_key_kind"] = "zone_region"
    view = {"video_id": "v_a", "child_investigation_id": "inv_child_a", "claims": [claim]}
    inputs = {
        "investigation_id": "inv_region_069b", "group_id": "rg_fixture",
        "sources": [_source("v_a", "camA", "hash_aaaa1111")],
        "measurement_track": [], "semantic_track": _semantic_track_from_views([view]),
    }
    fusion = fuse_region_events(inputs, tenant_id=TENANT, user_id=USER)
    ev = fusion["fused_events"][0]
    assert ev["body_eligible"] is False
    assert ev["status"] != "confirmed"
