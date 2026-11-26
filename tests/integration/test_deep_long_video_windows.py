"""深推理长视频修复（B）：候选池 + 跨轮不重复看同一段 + 自动建索引判定。

2026-11-02 实测 455.6s 视频：无索引时 locate 退回 3 个固定窗（每窗 152s、10 帧），
29 帧看完整片；有索引后仍只取 3 个候选，而 locate 是确定性的——第 2/3 轮会把
同一段再看一遍。这里把三件事固定下来：
1. 候选池按"轮数 × 每轮窗口"取（受视觉调用上限约束）；
2. 每轮只看新窗口，且按定位打分顺序选、按时间顺序执行；
3. 长视频没有索引时深推理前先补建索引。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from panoptes.agent import core
from panoptes.agent.reasoning.budget import ReasoningBudget
from panoptes.agent.reasoning.controller import ReasoningController
from panoptes.agent.reasoning.ports import FramePayload, Interpretation, VisionResult
from panoptes.agent.reasoning.question import build_question_plan
from panoptes.platform.db import Database

pytestmark = pytest.mark.integration

QUESTION = "这段视频里到底有没有发生交通事故？"
SEGMENT_S = 30.0


class ManySegmentIndex:
    """12 段 × 30s：足够撑满候选池。"""

    def index_status(self, *, video_id):
        return {"status": "ready", "version": "free_segment_v1", "segments": 12}

    def segments(self, *, video_id, start_s=0.0, end_s=None, level="", limit=200):
        return [
            {"segment_id": f"seg_{i}", "level": "segment",
             "time": {"start_s": i * SEGMENT_S, "end_s": (i + 1) * SEGMENT_S},
             "change_score": round(0.10 + 0.02 * i, 3), "attributes": {}}
            for i in range(12)
        ]

    def search(self, *, video_id, query, top_k=10, time_range=None):
        return []


class RecordingVision:
    def __init__(self) -> None:
        self.calls: list[tuple[float, float]] = []

    def extract(self, *, video_id, t_start, t_end, max_frames):
        self.calls.append((round(float(t_start), 1), round(float(t_end), 1)))
        span = max(0.1, float(t_end) - float(t_start))
        return [FramePayload(t_s=round(float(t_start) + span * (i + 1) / (max_frames + 1), 3),
                             path=f"/tmp/f{i}.jpg") for i in range(max_frames)]

    def observe(self, *, frames, question, system_note=""):
        return VisionResult(ok=True, text="画面里有多辆车在正常行驶",
                            input_tokens=8, output_tokens=4)


class NeutralInterpreter:
    model = "stub"

    def interpret(self, *, question, question_type, observations, coverage, lang="zh"):
        return Interpretation(ok=True, answer_zh="未能确认事故", answer_en="No event confirmed",
                              chain=[], premise_status="unknown", confidence=0.5)


def _controller(tmp_path, *, rounds: int, per_round: int, calls: int):
    db = Database(tmp_path / "t.db")
    return ReasoningController(
        db=db, tenant_id="t1", user_id="u1",
        video={"id": "v_long", "duration_s": 12 * SEGMENT_S, "name": "long.mp4"},
        question=QUESTION, plan=build_question_plan(QUESTION), run_id="run_long",
        index=ManySegmentIndex(), vision=RecordingVision(),
        interpreter=NeutralInterpreter(),
        budget=ReasoningBudget(rounds=rounds, windows_per_round=per_round,
                               max_frames=40, frames_per_window=4,
                               max_vision_calls=calls),
        lang="zh", offline_replay=True,
    )


def test_candidate_pool_covers_all_rounds_and_stays_within_calls(tmp_path) -> None:
    # 池子 = 轮数 × 每轮窗口（受视觉调用上限约束）
    assert _controller(tmp_path, rounds=3, per_round=2, calls=6)._candidate_pool_size() == 6
    assert _controller(tmp_path, rounds=4, per_round=3, calls=12)._candidate_pool_size() == 12
    # 每轮额度大于调用上限时，池子不能超过调用上限——否则预算会被一次吃光
    assert _controller(tmp_path, rounds=6, per_round=3, calls=8)._candidate_pool_size() == 8


def test_rounds_take_ranked_windows_and_never_repeat(tmp_path) -> None:
    controller = _controller(tmp_path, rounds=3, per_round=2, calls=6)
    # 定位结果是打分序（高分在后段），不是时间序
    ranked_pool = [
        {"start_s": 300.0, "end_s": 310.0, "mode": "fine", "candidate_id": "c300"},
        {"start_s": 0.0, "end_s": 10.0, "mode": "fine", "candidate_id": "c0"},
        {"start_s": 200.0, "end_s": 210.0, "mode": "fine", "candidate_id": "c200"},
        {"start_s": 30.0, "end_s": 40.0, "mode": "fine", "candidate_id": "c30"},
    ]
    first = controller._windows_for_round(ranked_pool, 0)
    # 第一轮按打分顺序取前两个（300、0），执行时按时间排序
    assert [w["start_s"] for w in first] == [0.0, 300.0]
    controller._remember_windows(first)

    second = controller._windows_for_round(ranked_pool, 1)
    assert [w["start_s"] for w in second] == [30.0, 200.0]
    # 两轮之间没有重复窗口
    assert not any(controller._window_seen(w) for w in second)


def test_all_windows_seen_falls_back_instead_of_spinning(tmp_path) -> None:
    controller = _controller(tmp_path, rounds=3, per_round=2, calls=6)
    pool = [{"start_s": float(i * SEGMENT_S), "end_s": float(i * SEGMENT_S + 10),
             "mode": "fine"} for i in range(2)]
    controller._remember_windows(pool)
    # 全看过时不能返回空（否则一轮空转），退回原窗口
    assert controller._windows_for_round(pool, 1)


def test_run_stops_repeating_windows(tmp_path) -> None:
    controller = _controller(tmp_path, rounds=3, per_round=2, calls=6)
    outcome = controller.run()
    calls = controller.vision.calls
    assert calls, "至少要看一轮"
    for left in range(len(calls)):
        for right in range(left + 1, len(calls)):
            a_start, a_end = calls[left]
            b_start, b_end = calls[right]
            assert min(a_end, b_end) - max(a_start, b_start) <= 0.5, calls
    assert outcome.state.termination is not None


def test_should_build_deep_index_only_for_long_videos_without_index() -> None:
    settings = SimpleNamespace(agent_deep_auto_index=True, agent_deep_auto_index_min_s=60.0)
    long_video = {"id": "v1", "duration_s": 455.6}
    short_video = {"id": "v2", "duration_s": 42.6}
    assert core._should_build_deep_index(long_video, status={"status": "missing"},
                                         settings=settings)
    assert core._should_build_deep_index(long_video, status=None, settings=settings)
    # 已有索引 / 正在建 / 短视频 / 开关关闭：都不建
    assert not core._should_build_deep_index(long_video, status={"status": "ready"},
                                             settings=settings)
    assert not core._should_build_deep_index(long_video, status={"status": "building"},
                                             settings=settings)
    assert not core._should_build_deep_index(short_video, status={"status": "missing"},
                                             settings=settings)
    assert not core._should_build_deep_index(
        long_video, status={"status": "missing"},
        settings=SimpleNamespace(agent_deep_auto_index=False,
                                 agent_deep_auto_index_min_s=60.0))
