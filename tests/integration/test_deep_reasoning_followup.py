"""T090/T095：追问只补看未看区间，记忆/Claim 跨租户不可见。"""

from __future__ import annotations

from pathlib import Path

from panoptes.agent.reasoning.budget import ReasoningBudget
from panoptes.agent.reasoning.controller import ReasoningController
from panoptes.agent.reasoning.ports import FramePayload, Interpretation, VisionResult
from panoptes.agent.reasoning.question import build_question_plan
from panoptes.evidence import memory
from panoptes.evidence import store as evidence_store
from panoptes.platform.db import Database


class StubIndex:
    def index_status(self, *, video_id):
        return {"status": "ready", "version": "free_segment_v1", "segments": 1}

    def segments(self, *, video_id, start_s=0.0, end_s=None, level="", limit=200):
        return [{"segment_id": "seg_a", "level": "segment",
                 "time": {"start_s": 0.0, "end_s": 60.0},
                 "change_score": 0.2, "attributes": {}}]

    def search(self, *, video_id, query, top_k=10, time_range=None):
        return []


class StubVision:
    def __init__(self) -> None:
        self.windows: list[tuple[float, float]] = []

    def extract(self, *, video_id, t_start, t_end, max_frames):
        self.windows.append((t_start, t_end))
        span = max(0.1, t_end - t_start)
        return [FramePayload(t_s=round(t_start + span * (i + 1) / (max_frames + 1), 3),
                             path=f"/tmp/q{i}.jpg") for i in range(max_frames)]

    def observe(self, *, frames, question, system_note=""):
        return VisionResult(ok=True, text="画面里有一辆车", input_tokens=10,
                            output_tokens=5)


class StubInterpreter:
    model = "stub"

    def interpret(self, *, question, question_type, observations, coverage, lang="zh"):
        return Interpretation(ok=True, answer_zh="白色车辆经过",
                              answer_en="A white vehicle passes", time_s=5.0,
                              premise_status="holds", confidence=0.8)


def _controller(db: Database, vision: StubVision, *, prior=None,
                prior_claim="", run_id="run_follow") -> ReasoningController:
    question = "3:30 之前第一次出现是几秒？"
    return ReasoningController(
        db=db, tenant_id="t1", user_id="u1",
        video={"id": "v1", "duration_s": 60.0, "name": "clip.mp4"},
        question=question, plan=build_question_plan(question), run_id=run_id,
        index=StubIndex(), vision=vision, interpreter=StubInterpreter(),
        budget=ReasoningBudget(rounds=2, max_frames=30, max_vision_calls=4),
        prior_scanned=prior, prior_claim_id=prior_claim, lang="zh",
        offline_replay=True)


def test_followup_does_not_rescan_covered_ranges(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    first_vision = StubVision()
    first = _controller(db, first_vision, run_id="run_first").run()
    covered = first.answer["evidence_coverage"]["scanned_ranges"]
    prior = [item for item in covered if item["mode"] == "fine"]
    assert prior

    second_vision = StubVision()
    _controller(db, second_vision, prior=prior, run_id="run_second").run()
    assert second_vision.windows, "追问仍应补看未覆盖区间"
    for start, end in second_vision.windows:
        for item in prior:
            assert not (start >= item["start_s"] and end <= item["end_s"]), \
                "同一区间不应重复扫描"


def test_followup_marks_prior_coverage_and_keeps_old_claim(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    first_vision = StubVision()
    first = _controller(db, first_vision, run_id="run_first").run()
    assert first.claim_id
    prior = [item for item in first.answer["evidence_coverage"]["scanned_ranges"]
             if item["mode"] == "fine"]

    second = _controller(db, StubVision(), prior=prior,
                         prior_claim=first.claim_id, run_id="run_second").run()
    assert "只补看" in second.answer["text"]["zh"]
    assert second.claim_id and second.claim_id != first.claim_id
    new_claim = evidence_store.get_claim(db, "t1", "u1", second.claim_id)
    assert new_claim["value"]["supersedes_claim_id"] == first.claim_id
    assert evidence_store.get_claim(db, "t1", "u1", first.claim_id) is not None


def test_repeated_false_premise_gets_one_repeat_correction(tmp_path: Path) -> None:
    class RefuteInterpreter(StubInterpreter):
        def interpret(self, **kwargs):
            return Interpretation(
                ok=True, answer_zh="没有警车", answer_en="No police vehicle",
                premise_status="refuted", refutation_zh="全段没有出现警车",
                refutation_en="No police vehicle appears", confidence=0.9)

    db = Database(tmp_path / "t.db")
    first_vision = StubVision()
    question = "现场有警车吗？"
    controller = ReasoningController(
        db=db, tenant_id="t1", user_id="u1",
        video={"id": "v1", "duration_s": 60.0, "name": "clip.mp4"},
        question=question, plan=build_question_plan(question), run_id="run_refute",
        index=StubIndex(), vision=first_vision, interpreter=RefuteInterpreter(),
        budget=ReasoningBudget(rounds=2, max_frames=30, max_vision_calls=4),
        lang="zh", offline_replay=True)
    controller.run()
    # 用户坚持：带上“此前已否定”的工作记忆再问一次。
    repeat = ReasoningController(
        db=db, tenant_id="t1", user_id="u1",
        video={"id": "v1", "duration_s": 60.0, "name": "clip.mp4"},
        question=question, plan=build_question_plan(question), run_id="run_refute2",
        index=StubIndex(), vision=StubVision(), interpreter=RefuteInterpreter(),
        budget=ReasoningBudget(rounds=2, max_frames=30, max_vision_calls=4),
        prior_refuted=[{"zh": "没有警车", "en": "no police vehicle"}],
        lang="zh", offline_replay=True).run()
    assert "此前已说明" in repeat.answer["text"]["zh"]


def test_memory_and_claims_are_tenant_isolated(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    outcome = _controller(db, StubVision(), run_id="run_iso").run()
    assert outcome.claim_id
    assert evidence_store.get_claim(db, "t2", "u1", outcome.claim_id) is None
    assert evidence_store.get_claim(db, "t1", "u2", outcome.claim_id) is None
    assert memory.recall(db, "t2", "u1", video_id="v1", question="白色车辆") == []
    # T054: the retired controller must not write semantic memory.
    assert memory.list_summaries(db, "t1", "u1", video_id="v1") == []
