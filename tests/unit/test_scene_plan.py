"""spec 026：场景贯通、计划窗口执行、负记忆丢弃。"""

from __future__ import annotations

from types import SimpleNamespace

import cv2
import numpy as np

from panoptes.agent import eyes_tools
from panoptes.agent.harness import ROLE_TOOLS, TOOL_SPECS
from panoptes.agent.reasoning.adapters import LLMVisionAdapter
from panoptes.agent.reasoning.controller import ReasoningController
from panoptes.agent.reasoning.question import build_question_plan


def _video(tmp_path, frames: int = 100):
    path = tmp_path / "walk.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (320, 180))
    for i in range(frames):
        img = np.full((180, 320, 3), 35, dtype=np.uint8)
        img[60:150, 20 + (i * 3) % 240: 60 + (i * 3) % 240] = 220
        writer.write(img)
    writer.release()
    return path


class FakeMemory:
    def __init__(self, negatives):
        self.negatives = negatives

    def recall(self, **kwargs):
        return []

    def negative_findings(self, **kwargs):
        return list(self.negatives)

    def record(self, records):
        return None


def _controller(tmp_path, memory) -> ReasoningController:
    plan = build_question_plan("这段视频里发生了什么？", question_type="T8", deep=True)
    return ReasoningController(
        db=None, tenant_id="t", user_id="u",
        video={"id": "v1", "duration_s": 10.0}, question="这段视频里发生了什么？",
        plan=plan, run_id="run-x", memory=memory)


def test_planned_window_is_executed_instead_of_peak(tmp_path) -> None:
    path = _video(tmp_path)
    adapter = LLMVisionAdapter(
        resolved=SimpleNamespace(fast_model="m"), settings=None,
        video={"id": "v1", "duration_s": 10.0}, run_id="run-x", video_path=path)
    ev = adapter.tool_evidence(
        video_id="v1", t_start=3.0, t_end=5.0, kind="dense_frames",
        scene="road_traffic", honor_window=True)
    assert ev.ok and ev.meta["window_mode"] == "planned"
    assert all(2.9 <= t <= 5.2 for t in ev.timestamps)


def test_scene_policy_clamps_deep_window(tmp_path) -> None:
    path = _video(tmp_path)
    adapter = LLMVisionAdapter(
        resolved=SimpleNamespace(fast_model="m"), settings=None,
        video={"id": "v1", "duration_s": 10.0}, run_id="run-x", video_path=path)
    ev = adapter.tool_evidence(
        video_id="v1", t_start=0.0, t_end=20.0, kind="dense_frames",
        scene="rail_transit", honor_window=True)
    assert ev.ok and ev.timestamps[-1] <= 8.1


def test_negative_memory_drops_covered_windows_and_checks_version() -> None:
    scope = {"time": {"start_s": 0.0, "end_s": 4.0},
             "tenant_id": "t", "user_id": "u", "video_id": "v1"}
    fresh = {
        "record_id": "neg_fresh",
        "kind": "negative",
        "status": "active",
        "validity": "active",
        "scope": scope,
        "index_generation": "v1",
        "coverage": {"index_version": "v1"},
        "evidence_ids": ["obs_1"],
        "provenance": {"evidence_ids": ["obs_1"], "version": "v1"},
        "approval_status": "approved",
        "approved_by": "reviewer_a",
        "approved_at": "2026-11-16T00:00:00Z",
        "approval_scope": scope,
    }
    stale = {**fresh, "record_id": "neg_stale", "index_generation": "v0",
             "coverage": {"index_version": "v0"},
             "scope": {**scope, "time": {"start_s": 10.0, "end_s": 12.0}},
             "approval_scope": {**scope, "time": {"start_s": 10.0, "end_s": 12.0}}}
    controller = _controller(None, FakeMemory([fresh, stale]))
    controller._index_version = "v1"
    controller._load_memory()
    assert len(controller._negatives) == 1
    windows = [{"start_s": 0.0, "end_s": 5.0}, {"start_s": 10.0, "end_s": 12.0}]
    kept = controller._drop_negative_windows(windows)
    assert [w["start_s"] for w in kept] == [10.0]


def test_probe_scene_is_declared_read_only_and_role_bound() -> None:
    spec = TOOL_SPECS["probe_scene"]
    assert spec.write is False
    assert "probe_scene" in ROLE_TOOLS["assistant"]
    assert "unknown" in spec.boundary


def test_scene_policy_exposes_scan_and_posture_for_rail() -> None:
    policy = eyes_tools.scene_policy("rail_transit")
    assert "scan" in policy.tools
    assert "posture" in policy.tools
    assert policy.prefer == "dense_frames"


def _intent(query: str, *, intent="analyze", general=False):
    return SimpleNamespace(
        intent=intent,
        slots=SimpleNamespace(query=query, targets=[], general_question=general,
                              video_ids=["v1"], question_type="T5"))


def test_open_exploration_detects_yes_no_event_questions() -> None:
    from panoptes.agent.core import _open_exploration

    assert _open_exploration("这个视频里到底有没有发生交通事故？", _intent("这个视频里到底有没有发生交通事故？"))
    assert _open_exploration("有没有人进入轨道？", _intent("有没有人进入轨道？", intent="observe"))
    assert not _open_exploration("画面里有哪些人？", _intent("画面里有哪些人？", intent="observe"))
    assert not _open_exploration("这个视频多长？", _intent("这个视频多长？", intent="observe"))


def test_open_exploration_requires_single_video_and_auto() -> None:
    from panoptes.agent.core import _should_react_observe

    intent = _intent("到底有没有发生交通事故？")
    assert _should_react_observe("到底有没有发生交通事故？", intent, vision_ok=True,
                                 context={"reasoning": "auto"}, video_count=1)
    assert not _should_react_observe("到底有没有发生交通事故？", intent, vision_ok=True,
                                     context={"reasoning": "off"}, video_count=1)
    assert not _should_react_observe("到底有没有发生交通事故？", intent, vision_ok=True,
                                     context={"reasoning": "auto"}, video_count=2)


def test_prompt_tells_agent_not_to_ask_for_seconds() -> None:
    from panoptes.agent.agent_runtime import _system_prompt

    prompt = _system_prompt(SimpleNamespace(context={}), "zh", None, eyes_available=True)
    assert "不要向用户要秒数" in prompt
    assert "inspect_video_window" in prompt
