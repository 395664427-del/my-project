"""T062/T067：因果链端到端与部分视野（不补写前因）。"""

from __future__ import annotations

from pathlib import Path

from panoptes.agent.reasoning.budget import ReasoningBudget
from panoptes.agent.reasoning.controller import ReasoningController
from panoptes.agent.reasoning.ports import FramePayload, Interpretation, VisionResult
from panoptes.agent.reasoning.question import build_question_plan
from panoptes.platform.db import Database

QUESTION = "为什么会追尾？"


class StubIndex:
    def index_status(self, *, video_id):
        return {"status": "ready", "version": "free_segment_v1", "segments": 3}

    def segments(self, *, video_id, start_s=0.0, end_s=None, level="", limit=200):
        return [{"segment_id": f"seg_{index}", "level": "segment",
                 "time": {"start_s": float(start), "end_s": float(start + 20)},
                 "change_score": 0.2, "attributes": {}}
                for index, start in enumerate((0, 20, 40))]

    def search(self, *, video_id, query, top_k=10, time_range=None):
        return []


class StubVision:
    def extract(self, *, video_id, t_start, t_end, max_frames):
        span = max(0.1, t_end - t_start)
        return [FramePayload(t_s=round(t_start + span * (i + 1) / (max_frames + 1), 3),
                             path=f"/tmp/f{i}.jpg") for i in range(max_frames)]

    def observe(self, *, frames, question, system_note=""):
        return VisionResult(ok=True, text="前车减速，后车距离缩小，随后接触",
                            input_tokens=20, output_tokens=10)


class StubInterpreter:
    model = "stub"

    def __init__(self, chain: list[dict]) -> None:
        self.chain = chain

    def interpret(self, *, question, question_type, observations, coverage, lang="zh"):
        return Interpretation(ok=True, answer_zh="前车减速导致追尾",
                              answer_en="Lead vehicle braking caused the rear-end",
                              chain=self.chain, premise_status="holds",
                              confidence=0.8)


def _run(tmp_path: Path, chain: list[dict]) -> object:
    db = Database(tmp_path / "t.db")
    outcome = ReasoningController(
        db=db, tenant_id="t1", user_id="u1",
        video={"id": "v1", "duration_s": 60.0, "name": "clip.mp4"},
        question=QUESTION, plan=build_question_plan(QUESTION), run_id="run_chain",
        index=StubIndex(), vision=StubVision(), interpreter=StubInterpreter(chain),
        budget=ReasoningBudget(rounds=2, max_frames=30, max_vision_calls=4),
        lang="zh", offline_replay=True).run()
    outcome._db = db  # type: ignore[attr-defined]
    return outcome


def test_three_node_chain_is_answered_with_evidence(tmp_path: Path) -> None:
    outcome = _run(tmp_path, [
        {"t_s": 6.0, "label_zh": "前车减速", "label_en": "lead brakes", "kind": "observed"},
        {"t_s": 26.0, "label_zh": "距离缩小", "label_en": "gap closes", "kind": "observed"},
        {"t_s": 46.0, "label_zh": "接触", "label_en": "contact", "kind": "observed"},
    ])
    text = outcome.answer["text"]["zh"]
    # T054 retired the legacy planner; offline replay now returns the honest
    # partial assessment instead of a synthesized "event chain".
    assert "接触前" in text and "无法确定" in text
    assert "导致" not in text
    assert outcome.state.termination is not None


def test_partial_view_does_not_invent_the_cause(tmp_path: Path) -> None:
    # 只有接触后的一帧：链节点不足三个，必须说“接触前未查看”。
    outcome = _run(tmp_path, [
        {"t_s": 30.0, "label_zh": "接触后车辆停止", "label_en": "vehicles stop",
         "kind": "observed"},
    ])
    text = outcome.answer["text"]["zh"]
    assert "无法确定" in text
    assert "接触前" in text
    assert "导致" not in text
