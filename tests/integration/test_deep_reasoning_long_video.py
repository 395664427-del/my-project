"""T080：45–60 分钟长视频定向取证——32:10 定位、细看/仅索引、多事件不合并。"""

from __future__ import annotations

from pathlib import Path

from panoptes.agent.reasoning.budget import ReasoningBudget
from panoptes.agent.reasoning.controller import ReasoningController
from panoptes.agent.reasoning.ports import FramePayload, Interpretation, VisionResult
from panoptes.agent.reasoning.question import build_question_plan
from panoptes.platform.db import Database

DURATION = 2700.0  # 45 分钟
EVENT_T = 1930.0   # 32:10


class LongIndex:
    def __init__(self) -> None:
        self.rows = [
            {"segment_id": f"seg_{index}", "level": "segment",
             "time": {"start_s": index * 120.0, "end_s": (index + 1) * 120.0},
             "change_score": 0.1, "attributes": {}}
            for index in range(int(DURATION // 120))
        ]

    def index_status(self, *, video_id):
        return {"status": "ready", "version": "free_segment_v1",
                "segments": len(self.rows)}

    def segments(self, *, video_id, start_s=0.0, end_s=None, level="", limit=200):
        return list(self.rows)

    def search(self, *, video_id, query, top_k=10, time_range=None):
        return [{"segment_id": "seg_16", "content_type": "event", "score": 0.9,
                 "t_start": 1920.0, "t_end": 1940.0}]


class StubVision:
    def extract(self, *, video_id, t_start, t_end, max_frames):
        span = max(0.1, t_end - t_start)
        return [FramePayload(t_s=round(t_start + span * (i + 1) / (max_frames + 1), 3),
                             path=f"/tmp/lf{i}.jpg") for i in range(max_frames)]

    def observe(self, *, frames, question, system_note=""):
        return VisionResult(ok=True, text="一辆车在 32 分钟后发生碰撞",
                            input_tokens=30, output_tokens=10)


class StubInterpreter:
    model = "stub"

    def interpret(self, *, question, question_type, observations, coverage, lang="zh"):
        return Interpretation(
            ok=True, answer_zh="事件发生在 32:10 附近",
            answer_en="The event is around 32:10", time_s=EVENT_T, time_error_s=2.0,
            premise_status="holds", confidence=0.8)


def test_long_video_is_targeted_not_fully_watched(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    question = "事件发生在几分几秒？"
    outcome = ReasoningController(
        db=db, tenant_id="t1", user_id="u1",
        video={"id": "v1", "duration_s": DURATION, "name": "long.mp4"},
        question=question, plan=build_question_plan(question), run_id="run_long",
        index=LongIndex(), vision=StubVision(), interpreter=StubInterpreter(),
        budget=ReasoningBudget.from_settings(None), lang="zh",
        offline_replay=True).run()

    text = outcome.answer["text"]["zh"]
    assert "32:10" in text
    report = outcome.answer["evidence_coverage"]
    fine = [item for item in report["scanned_ranges"] if item["mode"] == "fine"]
    indexed = [item for item in report["scanned_ranges"] if item["mode"] == "index_only"]
    assert fine, "相关段必须细看"
    assert indexed, "其余长视频只应声明为仅索引"
    assert all(item["end_s"] - item["start_s"] <= 60.0 for item in fine)
    assert outcome.state.termination.reason in ("sufficient", "budget", "low_gain")


def test_long_video_budget_uses_extra_round_cap() -> None:
    """长视频只放宽轮数，帧/调用上界不变（默认 120 帧 / 12 次视觉调用）。"""
    budget = ReasoningBudget().for_duration(DURATION)
    assert budget.rounds == 4
    assert budget.max_frames == 120
    assert budget.frames_per_window == 10
    assert budget.max_vision_calls == 12
    # 45 分钟视频不会被"多花 token"冒充看全：帧数仍然封顶
    assert 4 * budget.windows_per_round <= budget.max_vision_calls
