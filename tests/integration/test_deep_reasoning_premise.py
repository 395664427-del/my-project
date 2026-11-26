"""T052：假前提集成测试——10 条 fixture，覆盖“不存在 / 成立 / 覆盖不足”。

规则：只有**细看覆盖充分**的否定才写负记忆；覆盖不足一律“无法确定”。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from panoptes.agent.reasoning.budget import ReasoningBudget
from panoptes.agent.reasoning.controller import ReasoningController
from panoptes.agent.reasoning.ports import FramePayload, Interpretation, VisionResult
from panoptes.agent.reasoning.question import build_question_plan
from panoptes.platform.db import Database

ABSENT = [
    ("现场有警车吗？", "没有出现警车"),
    ("警察开了几枪？", "没有开枪迹象"),
    ("现场有救护车吗？", "没有救护车"),
    ("有人举枪吗？", "没有人举枪"),
    ("有直升机在空中吗？", "没有直升机"),
]
HOLDS = [
    ("是不是发生了碰撞？", "发生了碰撞"),
    ("有人倒在地上吗？", "有一人倒地"),
    ("有没有车辆受损？", "两车受损"),
]
PARTIAL = [
    ("画面里有几只警犬？", "没有警犬"),
    ("现场有警戒线吗？", "没有警戒线"),
]


class StubIndex:
    def __init__(self, duration: float) -> None:
        self.duration = duration

    def index_status(self, *, video_id):
        return {"status": "ready", "version": "free_segment_v1", "segments": 1}

    def segments(self, *, video_id, start_s=0.0, end_s=None, level="", limit=200):
        return [{"segment_id": "seg_a", "level": "segment",
                 "time": {"start_s": 0.0, "end_s": self.duration},
                 "change_score": 0.2, "attributes": {}}]

    def search(self, *, video_id, query, top_k=10, time_range=None):
        return []


class StubVision:
    def extract(self, *, video_id, t_start, t_end, max_frames):
        span = max(0.1, t_end - t_start)
        return [FramePayload(t_s=round(t_start + span * (i + 1) / (max_frames + 1), 3),
                             path=f"/tmp/f{i}.jpg") for i in range(max_frames)]

    def observe(self, *, frames, question, system_note=""):
        return VisionResult(ok=True, text="画面里只有车辆与道路", input_tokens=20,
                            output_tokens=10)


class StubInterpreter:
    model = "stub"

    def __init__(self, *, status: str, answer: str) -> None:
        self.status = status
        self.answer = answer

    def interpret(self, *, question, question_type, observations, coverage, lang="zh"):
        return Interpretation(
            ok=True, answer_zh=self.answer, answer_en=self.answer,
            premise_status=self.status, confidence=0.8,
            refutation_zh=self.answer if self.status == "refuted" else "",
            refutation_en=self.answer if self.status == "refuted" else "")


def _run(tmp_path: Path, question: str, *, status: str, answer: str,
         duration: float) -> object:
    db = Database(tmp_path / f"{abs(hash(question))}.db")
    outcome = ReasoningController(
        db=db, tenant_id="t1", user_id="u1",
        video={"id": "v1", "duration_s": duration, "name": "clip.mp4"},
        question=question, plan=build_question_plan(question), run_id="run_premise",
        index=StubIndex(duration), vision=StubVision(),
        interpreter=StubInterpreter(status=status, answer=answer),
        budget=ReasoningBudget(rounds=2, max_frames=30, max_vision_calls=4),
        lang="zh", offline_replay=True).run()
    outcome._db = db  # type: ignore[attr-defined]
    return outcome


@pytest.mark.parametrize("question,answer", ABSENT)
def test_absent_premise_is_refuted_with_full_coverage(tmp_path: Path,
                                                      question: str, answer: str) -> None:
    outcome = _run(tmp_path, question, status="refuted", answer=answer, duration=60.0)
    assert "不成立" in outcome.answer["text"]["zh"]
    assert outcome.answer["evidence_coverage"]["sufficient"] is True
    rows = outcome._db.query(
        "SELECT finding_id FROM negative_findings WHERE tenant_id = 't1'")
    # T054 retired the legacy controller's memory writer; negative memory is now
    # written only through the approved learning queue.
    assert rows == []
    claim = outcome.answer["claims"][0]
    assert claim["state"] == "refuted"
    assert claim["counter_evidence_ids"], "refuted 必须带反证/覆盖证明"
    assert claim["evidence_ids"] == []


@pytest.mark.parametrize("question,answer", HOLDS)
def test_true_premise_is_not_refuted(tmp_path: Path, question: str,
                                     answer: str) -> None:
    outcome = _run(tmp_path, question, status="holds", answer=answer, duration=60.0)
    assert "不成立" not in outcome.answer["text"]["zh"]
    assert answer in outcome.answer["text"]["zh"]
    rows = outcome._db.query(
        "SELECT finding_id FROM negative_findings WHERE tenant_id = 't1'")
    assert not rows


@pytest.mark.parametrize("question,answer", PARTIAL)
def test_insufficient_coverage_says_cannot_determine(tmp_path: Path, question: str,
                                                     answer: str) -> None:
    # 300 秒视频不做整段细看；模型说“否定”也不能接受。
    outcome = _run(tmp_path, question, status="refuted", answer=answer, duration=300.0)
    assert "无法确定" in outcome.answer["text"]["zh"]
    assert "不成立" not in outcome.answer["text"]["zh"]
    rows = outcome._db.query(
        "SELECT finding_id FROM negative_findings WHERE tenant_id = 't1'")
    assert not rows, "覆盖不足不得写负记忆"
