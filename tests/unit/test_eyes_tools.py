"""统一 ReAct 取证环（spec 024）：场景策略、窗口钳制、注册门槛与预算。

这里测的是运行时真正会走的那条路径：
`_make_tools` 注册的 `inspect_video_window` 闭包 → `eyes_tools.inspect_window`
→ `agent/eyes.py`。不 mock 解码与帧差，只 mock"视频属于谁"和"场景是什么"。
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from panoptes.agent import agent_runtime, eyes_tools
from panoptes.agent.harness import ROLE_TOOLS, TOOL_SPECS


def _video(tmp_path, frames: int = 60, w: int = 320, h: int = 180):
    path = tmp_path / "walk.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (w, h))
    for i in range(frames):
        img = np.full((h, w, 3), 35, dtype=np.uint8)
        img[60:150, 20 + (i * 4) % 240: 60 + (i * 4) % 240] = 225
        writer.write(img)
    writer.release()
    return path


def _resolved(**overrides):
    values = {
        "api_key": "test-key", "base_url": "http://127.0.0.1:9/v1", "source": "",
        "fast_model": "vision-model", "strong_model": "vision-model", "vision": True,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _scope(tmp_path, *, video_id: str = "v1", **settings_overrides):
    values = {"var_dir": str(tmp_path), "agent_timeout_s": 40}
    values.update(settings_overrides)
    settings = SimpleNamespace(**values)
    return agent_runtime._Scope(
        db=object(), settings=settings, tenant_id="t", user_id="u", lang="zh",
        context={"video_ids": [video_id]} if video_id else {}, conversation_id="c",
    )


@pytest.fixture()
def video_env(tmp_path, monkeypatch):
    path = _video(tmp_path)
    video = {"id": "v1", "rel_path": path.name, "duration_s": 6.0}
    monkeypatch.setattr(agent_runtime.repo, "get_video",
                        lambda *a, **k: dict(video))
    from panoptes.agent import scene_guard
    monkeypatch.setattr(scene_guard, "cached", lambda *a, **k: {"domain": "rail_transit"})
    return tmp_path


def _invoke(tools, **args) -> dict:
    out = asyncio.run(tools["inspect_video_window"].invoke(args))
    return json.loads(out)


def test_scene_policy_prefers_frames_for_rail_and_is_conservative_when_unknown() -> None:
    rail = eyes_tools.scene_policy("rail_transit")
    assert rail.prefer == "dense_frames"
    assert rail.max_window_s == 8.0
    assert "pose" not in rail.tools
    assert rail.pose_reason

    unknown = eyes_tools.scene_policy("")
    assert unknown.domain == "unknown"
    assert unknown.prefer == "motion_map"
    assert unknown.max_window_s == 6.0


def test_clamp_window_handles_overflow_reverse_and_empty() -> None:
    policy = eyes_tools.scene_policy("road_traffic")
    start, end, note = eyes_tools.clamp_window(42.58, 21, 99, policy)
    assert (start, end) == (21.0, 29.0)
    assert "clamped_to_scene_window" in note

    start, end, _ = eyes_tools.clamp_window(42.58, 40, 45, policy)
    assert end == 42.58 and start == 40.0

    start, end, _ = eyes_tools.clamp_window(42.58, 5, 3, policy)
    assert end > start

    assert eyes_tools.clamp_window(42.58, None, None, policy)[:2] == (0.0, 4.0)
    # 零 token 的 motion_map 是定位/采样，不是"盯着一段看"：必须能扫全片，
    # 否则预算里的"1 次全片 motion_map"在道路/铁路场景里物理上不存在。
    start, end, note = eyes_tools.clamp_window(
        42.58, 21, 99, policy, tool="motion_map")
    assert (start, end) == (21.0, 42.58)
    assert eyes_tools.clamp_window(
        42.58, None, None, policy, tool="motion_map")[:2] == (0.0, 42.58)


def test_resolve_tool_aliases_and_rejects_pose() -> None:
    policy = eyes_tools.scene_policy("rail_transit")
    assert eyes_tools.resolve_tool("", policy) == ("dense_frames", "")
    assert eyes_tools.resolve_tool("dense", policy) == ("dense_frames", "")
    assert eyes_tools.resolve_tool("motion", policy) == ("motion_map", "")
    assert eyes_tools.resolve_tool("pose", policy) == ("", "pose_unavailable")
    assert eyes_tools.resolve_tool("nope", policy)[1].startswith("tool_not_allowed")


def test_inspect_window_returns_window_scoped_payload(tmp_path) -> None:
    video = _video(tmp_path)
    policy = eyes_tools.scene_policy("road_traffic")
    payload, evidence = eyes_tools.inspect_window(
        video, tool="dense_frames", start_s=0.5, end_s=2.0,
        duration_s=6.0, policy=policy, lang="zh",
    )
    assert evidence.ok and payload["tool"] == "dense_frames"
    assert payload["coverage"]["scope"] == "window_only"
    assert payload["coverage"]["full_video_observed"] is False
    assert payload["frames"] >= 1
    assert all(0.4 <= t <= 2.1 for t in payload["timestamps"])
    assert "observation" in payload
    assert "error" not in payload


def test_motion_map_payload_has_curve_and_zero_frames(tmp_path) -> None:
    video = _video(tmp_path)
    policy = eyes_tools.scene_policy("unknown")
    payload, evidence = eyes_tools.inspect_window(
        video, tool="motion_map", start_s=0.0, end_s=4.0,
        duration_s=6.0, policy=policy, lang="zh",
    )
    assert payload["frames"] == 0
    assert payload["motion"]["curve"]
    assert payload["observation"]


def test_missing_media_is_unavailable_not_an_exception(tmp_path) -> None:
    policy = eyes_tools.scene_policy("rail_transit")
    payload, evidence = eyes_tools.inspect_window(
        tmp_path / "nope.mp4", tool="zoom", start_s=0.0, end_s=1.0,
        duration_s=6.0, policy=policy, lang="zh",
    )
    assert not evidence.ok
    assert payload["error"] == "tool_unavailable"
    assert payload["reason"]


def test_eyes_tool_is_declared_read_only_and_role_bound() -> None:
    spec = TOOL_SPECS["inspect_video_window"]
    assert spec.write is False
    assert "inspect_video_window" in ROLE_TOOLS["assistant"]
    assert "window_only" in spec.boundary
    # 032：次数不再写死，改为"可见预算 + 配置项"，所以断言的是机制而非数字。
    assert "budget" in spec.boundary
    assert "PANOPTES_AGENT_MAX_EVIDENCE_CALLS" in spec.boundary
    assert "max 3 calls" not in spec.description


def test_tool_is_not_registered_without_video_context(video_env) -> None:
    tools = agent_runtime._make_tools(
        _scope(video_env, video_id=""), "run-a", resolved=_resolved(), model="vision-model")
    assert "inspect_video_window" not in tools


def test_tool_is_not_registered_for_text_only_profile(video_env) -> None:
    tools = agent_runtime._make_tools(
        _scope(video_env), "run-b", resolved=_resolved(vision=False), model="text-model")
    assert "inspect_video_window" not in tools


def test_tool_runs_motion_map_through_the_real_eyes_path(video_env) -> None:
    tools = agent_runtime._make_tools(
        _scope(video_env), "run-c", resolved=_resolved(), model="vision-model")
    payload = _invoke(tools, tool="motion_map", start_s=0, end_s=2)
    assert payload["tool"] == "motion_map"
    assert payload["video_id"] == "v1"
    assert payload["scene"] == "rail_transit"
    assert payload["coverage"]["scope"] == "window_only"
    assert payload["window"] == [0.0, 2.0]


def test_fourth_evidence_call_is_rejected_without_decoding(video_env) -> None:
    # 032：取证次数由软预算决定（默认 12）。这里显式降到 3，测的是"上限真的会拦"，
    # 而不是某个写死的数字。
    tools = agent_runtime._make_tools(
        _scope(video_env, agent_max_evidence_calls=3), "run-d",
        resolved=_resolved(), model="vision-model")
    for _ in range(3):
        assert "error" not in _invoke(tools, tool="motion_map", start_s=0, end_s=1)
    blocked = _invoke(tools, tool="motion_map", start_s=0, end_s=1)
    assert blocked["error"] == "budget_exceeded"
    assert blocked["calls"] == 3 and blocked["limit"] == 3
    # 拒绝时必须带剩余预算，让模型知道"没得看了"而不是"出错了"。
    assert blocked["budget"]["dims"]["calls"]["remaining"] == 0


def test_prompt_tells_the_model_to_look_before_answering() -> None:
    scope = SimpleNamespace(context={})
    on = agent_runtime._system_prompt(scope, "zh", None, eyes_available=True)
    off = agent_runtime._system_prompt(scope, "zh", None, eyes_available=False)
    assert "inspect_video_window" in on and "先调用" in on
    assert "本轮没有" in off


def test_policy_hint_tells_the_model_the_scene_limits() -> None:
    hint = eyes_tools.policy_hint(eyes_tools.scene_policy("rail_transit"), "zh")
    assert "rail_transit" in hint
    assert "dense_frames" in hint
    assert "8" in hint
    assert "pose" not in hint.split("可用工具：", 1)[1].split("；", 1)[0]


def test_harness_trace_summary_carries_the_evidence_window() -> None:
    from panoptes.agent.harness.policy import _summary

    payload = {"tool": "dense_frames", "window": [19.0, 22.8], "frames": 12,
               "coverage": {"scope": "window_only"}}
    assert _summary(payload, "inspect_video_window") == "dense_frames 19.0-22.8s 12 frames"


def test_foreign_or_missing_video_is_not_registered(video_env, monkeypatch) -> None:
    """归属校验失败与"没有视频"同形：工具不注册，不泄露视频是否存在。"""
    monkeypatch.setattr(agent_runtime.repo, "get_video", lambda *a, **k: None)
    tools = agent_runtime._make_tools(
        _scope(video_env), "run-e", resolved=_resolved(), model="vision-model")
    assert "inspect_video_window" not in tools


def test_scan_is_a_selectable_tool_with_a_window(tmp_path) -> None:
    video = _video(tmp_path)
    policy = eyes_tools.scene_policy("unknown")
    assert "scan" in policy.tools
    payload, evidence = eyes_tools.inspect_window(
        video, tool="scan", start_s=0.0, end_s=4.0, duration_s=6.0,
        policy=policy, lang="zh")
    assert evidence.tool == "scan" and payload["frames"] >= 2
    assert payload["coverage"]["scope"] == "window_only"
    assert payload["window"] == [0.0, 4.0]


def test_composer_declares_observed_windows() -> None:
    from panoptes.agent import composer

    cov = composer.coverage(level="A2", watched_frames=12,
                            observed_windows=[{"start_s": 3.0, "end_s": 5.0}])
    assert cov["observed_windows"][0]["start_s"] == 3.0
    assert "3.0–5.0s" in cov["statement"]["zh"]


def test_p2_window_tools_are_registered_with_video(video_env) -> None:
    tools = agent_runtime._make_tools(
        _scope(video_env), "run-p2", resolved=_resolved(), model="vision-model")
    for name in ("detect_window", "measure_gap_window", "read_frame_text"):
        assert name in tools


def test_detect_window_returns_a_deterministic_payload(video_env) -> None:
    tools = agent_runtime._make_tools(
        _scope(video_env), "run-p2b", resolved=_resolved(), model="vision-model")
    out = asyncio.run(tools["detect_window"].invoke({"start_s": 0, "end_s": 2}))
    payload = json.loads(out)
    if payload.get("error"):
        assert payload["error"] == "detector_unavailable"
    else:
        assert payload["method"] == "yolox_s_coco_640"
        assert payload["coverage"]["scope"] == "window_only"
        assert isinstance(payload["counts"], dict)


def test_measure_gap_window_degrades_without_pairs(video_env) -> None:
    tools = agent_runtime._make_tools(
        _scope(video_env), "run-p2c", resolved=_resolved(), model="vision-model")
    out = asyncio.run(tools["measure_gap_window"].invoke(
        {"start_s": 0, "end_s": 2}))
    payload = json.loads(out)
    assert payload.get("error") in ("detector_unavailable", "no_pairs") or \
        payload.get("method") == "bbox_gap_pixel_heuristic"


# ── ROI 坐标契约（T183 之后的真实缺陷：模型传 dict roi → tool_unavailable）────
#
# 模型侧的 `roi` 参数是 JSON object（{"type":"object"}），会传
# {"bbox": [...]} / {"x","y","w","h"} 这类形状；后端必须认这些形状，
# 认不得时必须给**可判定的原因码** + 中英双语说明，而不是无信息的 unavailable。


def _zoom(tmp_path, roi, coordinate_space="pixel_xywh", lang="zh"):
    video = _video(tmp_path)
    return eyes_tools.inspect_window(
        video, tool="zoom", start_s=0.0, end_s=1.0, duration_s=6.0,
        policy=eyes_tools.scene_policy("road_traffic"), lang=lang,
        roi=roi, coordinate_space=coordinate_space)


def test_roi_dict_with_bbox_is_accepted_as_xyxy(tmp_path) -> None:
    """模型最常传的形状：{"bbox": [x1, y1, x2, y2]}（左上、右下）。"""
    payload, evidence = _zoom(tmp_path, {"bbox": [10, 20, 100, 120]})
    assert evidence.ok, payload
    assert payload["frames"] >= 1
    assert payload["region"] == [10, 20, 90, 100]
    assert payload["coordinate_space"] == "pixel_xyxy"
    assert payload["roi"]["layout"] == "xyxy"
    assert payload["roi"]["frame_size"] == [320, 180]


def test_roi_dict_with_xywh_keys_is_accepted(tmp_path) -> None:
    payload, evidence = _zoom(tmp_path, {"x": 10, "y": 20, "w": 90, "h": 100})
    assert evidence.ok, payload
    assert payload["region"] == [10, 20, 90, 100]
    assert payload["coordinate_space"] == "pixel_xywh"


def test_roi_normalized_bbox_is_converted_with_the_declared_space(tmp_path) -> None:
    """coordinate_space='normalized'（0–1）：与缩略图基准无关，最稳。"""
    payload, evidence = _zoom(tmp_path, {"bbox": [0.1, 0.1, 0.5, 0.6]},
                              coordinate_space="normalized")
    assert evidence.ok, payload
    assert payload["region"] == [32, 18, 128, 90]
    assert payload["coordinate_space"] == "normalized_xyxy"


def test_roi_coordinate_space_inside_the_dict_wins(tmp_path) -> None:
    payload, evidence = _zoom(
        tmp_path, {"bbox": [0.1, 0.1, 0.5, 0.6], "coordinate_space": "normalized"})
    assert evidence.ok, payload
    assert payload["region"] == [32, 18, 128, 90]
    assert payload["roi"]["requested_coordinate_space"] == "pixel_xywh"
    assert payload["roi"]["resolved_coordinate_space"] == "normalized_xyxy"


def test_roi_percent_space_is_supported(tmp_path) -> None:
    payload, evidence = _zoom(tmp_path, {"bbox": [10, 20, 90, 100]},
                              coordinate_space="percent")
    assert evidence.ok, payload
    assert payload["region"] == [32, 36, 256, 144]
    assert payload["coordinate_space"] == "percent_xyxy"


def test_roi_format_key_overrides_the_layout(tmp_path) -> None:
    payload, evidence = _zoom(tmp_path, {"bbox": [10, 20, 90, 100], "format": "xywh"})
    assert evidence.ok, payload
    assert payload["region"] == [10, 20, 90, 100]
    assert payload["coordinate_space"] == "pixel_xywh"


def test_roi_list_input_keeps_the_legacy_layout_convention(tmp_path) -> None:
    payload, evidence = _zoom(tmp_path, [0.1, 0.1, 0.5, 0.6],
                              coordinate_space="normalized_xyxy")
    assert evidence.ok, payload
    assert payload["region"] == [32, 18, 128, 90]
    assert payload["coordinate_space"] == "normalized_xyxy"


@pytest.mark.parametrize(
    ("roi", "space", "code"),
    [
        ({"foo": 1}, "pixel_xywh", "roi_shape_unsupported"),
        ({"bbox": [1, 2, 3]}, "pixel_xywh", "roi_shape_unsupported"),
        ({"bbox": [1, 2, 3, "x"]}, "pixel_xywh", "roi_value_invalid"),
        ({"bbox": [1, 2, 3, None]}, "pixel_xywh", "roi_value_invalid"),
        ({"bbox": [10, 20, 100, 120]}, "unknown_space", "roi_coordinate_space_invalid"),
        ({"bbox": [10, 20, 100, 120]}, "normalized_xyxy", "roi_out_of_bounds"),
        ({"bbox": [-50, 20, 100, 120]}, "pixel_xywh", "roi_partially_out_of_bounds"),
        ({"bbox": [10, 20, 0, 120]}, "pixel_xywh", "roi_empty"),
        ({"bbox": [10, 20, 90, 100], "coordinate_space": "pixel_xywh"},
         "pixel_xywh", "roi_layout_conflict"),
    ],
)
def test_invalid_roi_returns_a_decidable_reason_code(tmp_path, roi, space, code) -> None:
    """非法 ROI 必须明确失败：可判定原因码 + 中英双语 detail，不得静默裁错位置。"""
    payload, evidence = _zoom(tmp_path, roi, coordinate_space=space)
    assert not evidence.ok
    assert evidence.frames_b64 == []
    assert payload["error"] == "tool_unavailable"
    assert payload["reason_code"] == code
    assert payload["reason"] == code
    assert payload["reason_zh"] and payload["reason_en"]
    assert payload["region"] is None
    assert payload.get("roi_retryable") is True


def test_roi_missing_is_reported_with_the_contract(tmp_path) -> None:
    payload, evidence = _zoom(tmp_path, None)
    assert not evidence.ok
    assert payload["reason_code"] == "roi_required"
    assert "normalized" in payload["reason_zh"]
    assert "normalized" in payload["reason_en"]


def test_roi_failure_detail_is_bilingual(tmp_path) -> None:
    """失败载荷同时带中英双语说明（宪法 IV），与请求语言无关。"""
    zh, _ = _zoom(tmp_path, {"bbox": [10, 20, 100, 120]},
                  coordinate_space="unknown_space", lang="zh")
    en, _ = _zoom(tmp_path, {"bbox": [10, 20, 100, 120]},
                  coordinate_space="unknown_space", lang="en")
    assert zh["reason_code"] == en["reason_code"] == "roi_coordinate_space_invalid"
    assert zh["reason_zh"] and zh["reason_en"]
    assert zh["reason_zh"] != zh["reason_en"]
    assert "coordinate_space" in zh["reason_zh"]
    assert "coordinate_space" in zh["reason_en"]


def test_roi_hint_tells_the_model_the_legal_shapes() -> None:
    hint = eyes_tools.roi_hint("zh")
    assert "bbox" in hint and "normalized" in hint and "percent" in hint
    assert "roi_" in hint
    en = eyes_tools.roi_hint("en")
    assert "bbox" in en and "normalized" in en and "percent" in en


def test_zoom_through_the_runtime_tool_accepts_a_dict_roi(video_env) -> None:
    """端到端（真实注册路径）：模型传 dict roi 时必须真的裁出画面。"""
    tools = agent_runtime._make_tools(
        _scope(video_env), "run-roi-dict", resolved=_resolved(), model="vision-model")
    payload = _invoke(tools, tool="zoom", start_s=0.0, end_s=1.0,
                      roi={"bbox": [10, 20, 100, 120]}, coordinate_space="pixel_xywh")
    # 真实运行时会继续做视觉调用；这里只断言 ROI 这一层已经通了
    # （没有 roi_* 原因码，且裁切区被回显）。
    assert not str(payload.get("reason_code", "")).startswith("roi_")
    assert payload.get("region") == [10, 20, 90, 100]


def test_prepare_scales_short_clip_turn_timeout_and_prompts_sequential_coverage(
    video_env, monkeypatch,
) -> None:
    scope = _scope(video_env, agent_timeout_s=40, agent_max_turn_timeout_s=600)
    res = _resolved(configured=True, profile_id="mp_1")
    monkeypatch.setattr(agent_runtime.modelconfig, "resolve", lambda *_a, **_k: res)
    monkeypatch.setattr(agent_runtime.modelconfig, "validate_endpoint", lambda *_a, **_k: "")
    monkeypatch.setattr(agent_runtime.assistant, "pick_model", lambda *_a, **_k: "vision-model")
    rt = agent_runtime.PanoptesAgentRuntime(scope.settings)
    prepared = rt._prepare(
        object(), scope.settings, object(),
        tenant_id="t", user_id="u", profile_id="", lang="zh", text="分析",
        context={"video_id": "v1", "video_ids": ["v1"], "video_duration_s": 30.97},
        conversation_id="c", timeout_s=None,
    )
    assert not any(prepared.failure)
    assert prepared.budget.timeout_s >= 260.0
    assert "短视频完整覆盖说明" in prepared.system_prompt
    assert "max_frames=12" in prepared.system_prompt
    assert "0–6s" in prepared.system_prompt
    # 049 FR-012/FR-013: 通用提示词不应被硬塞碰撞专属 pair_events，仅碰撞语境按需加载
    assert "pair_events" not in prepared.system_prompt

    prepared_collision = rt._prepare(
        object(), scope.settings, object(),
        tenant_id="t", user_id="u", profile_id="", lang="zh", text="检查这段视频是否发生车辆碰撞事故",
        context={"video_id": "v1", "video_ids": ["v1"], "video_duration_s": 30.97},
        conversation_id="c", timeout_s=None,
    )
    assert "pair_events" in prepared_collision.system_prompt

    monkeypatch.setattr(
        agent_runtime.repo,
        "get_video",
        lambda *a, **k: {"id": "v1", "rel_path": "walk.mp4", "duration_s": 30.97},
    )
    prepared_31 = rt._prepare(
        object(), scope.settings, object(),
        tenant_id="t", user_id="u", profile_id="", lang="zh", text="分析",
        context={"video_id": "v1", "video_ids": ["v1"], "video_duration_s": 30.97},
        conversation_id="c", timeout_s=None,
    )
    assert "4–10s" in prepared_31.system_prompt
    assert "8–14s" in prepared_31.system_prompt


def test_platform_settings_preserve_large_context_memory_defaults(monkeypatch) -> None:
    from panoptes.platform.config import PlatformSettings

    monkeypatch.delenv("PANOPTES_INVESTIGATION_PROJECTION_MAX_TOKENS", raising=False)
    cfg = PlatformSettings()
    assert cfg.investigation_projection_max_tokens >= 100000
