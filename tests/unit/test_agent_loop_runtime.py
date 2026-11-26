"""T-20261110-02：单一 Video Agent Loop 的判定、预算与覆盖图契约。

这里只测纯逻辑（不碰 DB/网络/模型）：

1. 有视频默认进 agent_loop；多视频走 A4 外层 for-each；无视频/纯检索/元数据/显式报告仍留在 A0/A1/A3。
2. 取证预算按「视频时长比例 × 档位」，下限保证 1 次全片 motion_map + 若干次 scan。
3. 每次工具调用写 coverage；未看区间必须能进回答，且“没看”不得当“没有”。
"""

from __future__ import annotations

from types import SimpleNamespace

from panoptes.agent.loop import governor, runtime


def _settings(**overrides):
    values = {
        "agent_loop_enabled": True,
        "agent_evidence_calls_per_minute": 6.0,
        "agent_evidence_calls_floor": 4,
        "agent_evidence_calls_cap": 24,
        "agent_evidence_frames": 12,
        "agent_evidence_frames_max": 48,
        "agent_max_evidence_calls": 12,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


# -- 判定：有视频默认 agent_loop -------------------------------------------


def test_video_question_defaults_to_single_agent_loop() -> None:
    ok, reason = runtime.should_use_agent_loop(
        intent="analyze", query="到底有没有碰", video_ids=["v_road"],
        settings=_settings(), open_question=False)
    assert ok and reason == "agent_loop"
    # 开放问法保留 agent_explore 理由码（行为同一条循环）
    ok, reason = runtime.should_use_agent_loop(
        intent="analyze", query="到底有没有发生交通事故", video_ids=["v_road"],
        settings=_settings(), open_question=True)
    assert ok and reason == "agent_explore"


def test_no_video_and_pure_retrieval_stay_out_of_loop() -> None:
    for kwargs, expected in (
        (dict(intent="analyze", video_ids=[]), "no_single_video"),
        (dict(intent="search", video_ids=["v1"]), "pure_retrieval"),
        (dict(intent="act", video_ids=["v1", "v2"]), "intent_act"),
        (dict(intent="analyze", video_ids=["v1"], metadata_question=True),
         "no_frames_needed"),
        (dict(intent="analyze", video_ids=["v1"], general_question=True),
         "no_frames_needed"),
        (dict(intent="analyze", video_ids=["v1"], explicit_report=True),
         "explicit_report"),
        (dict(intent="unsupported", video_ids=["v1"]), "intent_unsupported"),
        (dict(intent="analyze", video_ids=["v1"], requested_ladder="A3"),
         "explicit_ladder"),
    ):
        ok, reason = runtime.should_use_agent_loop(query="q", settings=_settings(),
                                                   **kwargs)
        assert not ok, kwargs
        assert reason == expected, (kwargs, reason)


def test_loop_can_be_disabled_and_needs_an_observer() -> None:
    assert runtime.should_use_agent_loop(
        intent="analyze", query="q", video_ids=["v1"],
        settings=_settings(agent_loop_enabled=False)) == (False, "agent_loop_disabled")
    assert runtime.should_use_agent_loop(
        intent="analyze", query="q", video_ids=["v1"], settings=_settings(),
        observe_available=False) == (False, "observe_unavailable")


# -- 预算：时长比例 × 档位，且有下限 ----------------------------------------


def test_budget_scales_with_duration_and_tier() -> None:
    short = runtime.for_video(19.29, settings=_settings())
    road = runtime.for_video(42.58, settings=_settings())
    long = runtime.for_video(3600.0, settings=_settings())
    assert short.calls == 4, "19s 必须落到下限：1 次 motion_map + 3 次视觉取证"
    assert road.calls == 5
    assert long.calls == 24, "长视频按比例增长但受硬顶约束"
    assert short.calls <= road.calls <= long.calls
    # 档位只改预算，不改引擎
    fast = runtime.for_video(3600.0, tier="fast", settings=_settings())
    thorough = runtime.for_video(3600.0, tier="thorough", settings=_settings())
    assert fast.calls <= thorough.calls
    assert runtime.clamp_tier("unknown") == "standard"


def test_budget_floor_guarantees_whole_video_motion_map_plus_scans() -> None:
    for duration in (5.0, 19.29, 42.58, 60.0):
        b = runtime.for_video(duration, settings=_settings())
        assert b.calls >= b.floor_calls >= 4
        assert b.motion_map_covered
        assert b.scans_after_map >= 3, (duration, b.as_dict())
        # 帧预算 = 次数 × 每次帧数（受物理上限约束）
        assert b.frames >= b.calls


def test_governor_evidence_uses_duration_budget_not_fixed_three() -> None:
    g = governor.Governor.for_evidence(_settings(), duration_s=42.58, tier="standard")
    assert g.dims["calls"].total == 5
    assert g.evidence_budget["duration_s"] == 42.58
    assert g.dims["calls"].total != 3


# -- 覆盖图：每次调用即时写入，未看可声明 ----------------------------------


def test_each_tool_call_updates_coverage_and_unseen() -> None:
    cov = runtime.empty_coverage(10.0)
    cov = runtime.note_coverage(cov, tool="motion_map", start_s=0, end_s=10)
    # motion_map 只是免费运动索引，不是「看过」；全片未看仍然存在
    assert runtime.summary(cov)["partition_s"]["indexed"] == 10.0
    # motion_map 是零 token 索引，不等于「看过」：用户视角的 unseen 仍覆盖全片。
    assert runtime.unseen(cov) and runtime.unseen(cov)[0]["t_end"] == 10.0
    assert runtime.not_fine(cov) and runtime.not_fine(cov)[0]["t_end"] == 10.0
    assert "未看/未细看区间：" in runtime.answer_footer(cov, lang="zh")

    cov = runtime.note_coverage(cov, tool="scan", start_s=0, end_s=4,
                                frames=8, fps=2.0)
    cov = runtime.note_coverage(cov, tool="zoom", start_s=2, end_s=3,
                                frames=12, fps=12.0)
    parts = runtime.summary(cov)["partition_s"]
    assert parts["inspected"] == 1.0
    assert parts["sampled"] == 3.0
    assert parts["indexed"] == 6.0
    assert parts["unknown"] == 0.0
    # 未细看区间覆盖抽样/仅索引；不能把“抽样过”说成全片确认
    assert runtime.not_fine(cov)
    footer = runtime.answer_footer(cov, lang="zh")
    assert "未看/未细看区间：" in footer
    assert "不能当作“没有”" in footer


def test_failed_tool_call_is_failed_lane_never_absence() -> None:
    cov = runtime.empty_coverage(8.0)
    cov = runtime.note_coverage(cov, tool="scan", start_s=0, end_s=8,
                                frames=8, fps=1.0)
    # 失败不经过 note_coverage；覆盖图本身只声明未看/抽样。
    assert runtime.summary(cov)["partition_s"]["sampled"] == 8.0
    assert runtime.summary(cov)["partition_s"]["inspected"] == 0.0
    assert not _can_deny(cov)


def _can_deny(cov: dict) -> bool:
    from panoptes.agent.loop import coverage

    return coverage.is_negative_ready(cov)


def test_working_set_prompt_has_map_and_goal_but_no_pixels() -> None:
    cov = runtime.empty_coverage(20.0)
    cov = runtime.note_coverage(cov, tool="scan", start_s=0, end_s=5, frames=6, fps=1.2)
    block = runtime.coverage_block(cov, lang="zh", goal="有没有人上轨")
    assert "当前工作集" in block
    assert "有没有人上轨" in block
    assert "未看/失败区间" in block
    assert "不要复述上一轮的画面描述" in block
    assert "data:image" not in block


def test_memory_state_round_trips_coverage_for_next_turn() -> None:
    cov = runtime.empty_coverage(12.0)
    cov = runtime.note_coverage(cov, tool="dense_frames", start_s=3, end_s=5,
                                frames=12, fps=6.0)
    state = runtime.memory_state(cov, video_id="v1")
    assert state["coverage"]["duration_s"] == 12.0
    assert state["scanned_ranges"]
    assert state["unseen"]
    # 从状态重建提示词：只带 map + 目标
    block = runtime.coverage_block(state["coverage"], goal="继续看")
    assert "继续看" in block


def test_motion_map_alone_cannot_support_a_negative_claim() -> None:
    cov = runtime.empty_coverage(30.0)
    cov = runtime.note_coverage(cov, tool="motion_map", start_s=0, end_s=30)
    assert not _can_deny(cov)
    cov = runtime.note_coverage(cov, tool="dense_frames", start_s=0, end_s=30,
                                frames=240, fps=8.0)
    assert _can_deny(cov), "全片逐帧细看后才允许否定性结论"


# -- 多视频：A4 外层 for-each（T-20261110-03） -----------------------------


def test_multi_video_defaults_to_for_each_and_keeps_explicit_report_out() -> None:
    ok, reason = runtime.should_use_agent_loop(
        intent="compare", query="两段里那辆白车是不是同一线索",
        video_ids=["v1", "v2"], settings=_settings())
    assert ok and reason == "multi_video_for_each"

    for kwargs, expected in (
        (dict(video_ids=[], intent="compare"), "no_single_video"),
        (dict(video_ids=["v1", "v2"], intent="search"), "pure_retrieval"),
        (dict(video_ids=["v1", "v2"], requested_ladder="A3"), "explicit_ladder"),
        (dict(video_ids=["v1", "v2"], explicit_report=True), "explicit_report"),
        (dict(video_ids=["v1", "v2"], metadata_question=True), "no_frames_needed"),
        (dict(video_ids=["v1", "v2"], intent="act"), "intent_act"),
    ):
        values = {"intent": "compare", "video_ids": ["v1", "v2"]}
        values.update(kwargs)
        ok, reason = runtime.should_use_agent_loop(
            query="q", settings=_settings(), **values)
        assert not ok, values
        assert reason == expected, (values, reason)


def test_multi_video_can_be_disabled_or_lack_observer() -> None:
    assert runtime.should_use_agent_loop(
        intent="compare", query="q", video_ids=["v1", "v2"],
        settings=_settings(agent_loop_enabled=False)) == (
            False, "agent_loop_disabled")
    assert runtime.should_use_agent_loop(
        intent="compare", query="q", video_ids=["v1", "v2"],
        settings=_settings(), observe_available=False) == (
            False, "observe_unavailable")


def test_platform_default_settings_cover_30s_multi_window_plus_refinement(monkeypatch) -> None:
    from panoptes.platform.config import PlatformSettings

    for name in (
        "PANOPTES_AGENT_EVIDENCE_CALLS_PER_MINUTE",
        "PANOPTES_AGENT_EVIDENCE_CALLS_FLOOR",
        "PANOPTES_AGENT_EVIDENCE_FRAMES",
    ):
        monkeypatch.delenv(name, raising=False)
    cfg = PlatformSettings()
    budget = runtime.for_video(30.97, settings=cfg)
    assert budget.calls >= 7, budget.as_dict()
    assert cfg.agent_evidence_frames >= 20
