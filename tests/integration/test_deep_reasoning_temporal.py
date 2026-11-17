"""T037：时序定位端到端（桩索引/桩视觉/桩解读，零真实调用）。

验证：秒级时刻进入回答、引用可解析、覆盖声明完整、没有 Claim 就不算成功。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from panoptes.agent.reasoning.budget import ReasoningBudget
from panoptes.agent.reasoning.controller import ReasoningController
from panoptes.agent.reasoning.ports import (
    FramePayload,
    Interpretation,
    VisionResult,
)
from panoptes.agent.reasoning.question import build_question_plan
from panoptes.evidence import store as evidence_store
from panoptes.platform.db import Database

VIDEO = {"id": "v1", "duration_s": 30.0, "name": "clip.mp4"}


class StubIndex:
    def __init__(self, segments=None) -> None:
        self.rows = segments if segments is not None else [
            {"segment_id": "seg_a", "level": "segment",
             "time": {"start_s": 0.0, "end_s": 30.0},
             "change_score": 0.2, "attributes": {}},
        ]

    def index_status(self, *, video_id):
        return {"status": "ready", "version": "free_segment_v1", "segments": len(self.rows)}

    def segments(self, *, video_id, start_s=0.0, end_s=None, level="", limit=200):
        return list(self.rows)

    def search(self, *, video_id, query, top_k=10, time_range=None):
        return [{"segment_id": "seg_a", "content_type": "frame", "score": 0.7,
                 "t_start": 0.0, "t_end": 30.0}]


class StubVision:
    def __init__(self, texts=None) -> None:
        self.calls = 0
        self.texts = texts or ["第 12 秒有一辆白色 MPV 进入画面"]

    def extract(self, *, video_id, t_start, t_end, max_frames):
        span = max(0.1, (t_end - t_start))
        return [FramePayload(t_s=round(t_start + span * (index + 1) / (max_frames + 1), 3),
                             path=f"/tmp/frame_{index}.jpg")
                for index in range(max(1, max_frames))]

    def observe(self, *, frames, question, system_note=""):
        self.calls += 1
        return VisionResult(ok=True, text=self.texts[min(self.calls - 1, len(self.texts) - 1)],
                            input_tokens=100, output_tokens=50)


class StubInterpreter:
    model = "stub"

    def __init__(self, *, time_s=12.0, premise="unknown", answer="白色 MPV 在第 12 秒进入画面",
                 insufficient=False) -> None:
        self.time_s = time_s
        self.premise = premise
        self.answer = answer
        self.insufficient = insufficient
        self.calls = 0

    def interpret(self, *, question, question_type, observations, coverage, lang="zh"):
        self.calls += 1
        if self.insufficient:
            return Interpretation(ok=True, answer_zh="", answer_en="",
                                  premise_status="unknown", confidence=0.1,
                                  insufficient_reason_zh="画面不足以判断",
                                  insufficient_reason_en="frames are insufficient")
        return Interpretation(
            ok=True, answer_zh=self.answer, answer_en=self.answer,
            time_s=self.time_s, time_error_s=0.5, chain=[
                {"t_s": 11.5, "label_zh": "开始接近", "label_en": "approaches",
                 "kind": "observed", "evidence_ids": []},
                {"t_s": 12.0, "label_zh": "进入画面", "label_en": "enters",
                 "kind": "observed", "evidence_ids": []},
                {"t_s": 12.4, "label_zh": "完全进入", "label_en": "fully inside",
                 "kind": "inferred", "evidence_ids": []},
            ],
            premise_status=self.premise, refutation_zh="画面中没有出现该对象",
            refutation_en="the object does not appear", confidence=0.8,
            input_tokens=200, output_tokens=80)


def _run(tmp_path: Path, *, plan=None, interpreter=None, vision=None, budget=None,
         index=None, question="第一次出现是几分几秒？", offline_replay=True) -> object:
    db = Database(tmp_path / "t.db")
    controller = ReasoningController(
        db=db, tenant_id="t1", user_id="u1", video=VIDEO, question=question,
        plan=plan or build_question_plan(question), run_id="run_test",
        index=index or StubIndex(), vision=vision or StubVision(),
        interpreter=interpreter or StubInterpreter(),
        budget=budget or ReasoningBudget(rounds=2, max_frames=30, max_vision_calls=4),
        lang="zh", offline_replay=offline_replay)
    outcome = controller.run()
    outcome._db = db  # type: ignore[attr-defined]
    return outcome


def test_temporal_answer_has_time_evidence_and_coverage(tmp_path: Path) -> None:
    outcome = _run(tmp_path)
    answer = outcome.answer
    assert answer["level"] == "A2"
    assert "12" in answer["text"]["zh"]
    assert answer["citations"], "回答必须有引用条目"
    # P1-B：accessible 以证据帧文件是否存在为准。本 fixture 没有真实帧文件，
    # 因此 False 是正确结果（恒为 True 才是同义反复）；True 分支由单测覆盖。
    assert all(isinstance(item["accessible"], bool) for item in answer["citations"])
    assert all(item["accessible"] is False for item in answer["citations"])
    coverage = answer["evidence_coverage"]
    assert coverage["scanned_ranges"]
    assert coverage["unscanned_ranges"] or coverage["sufficient"] is not None
    assert outcome.state.termination.reason == "sufficient"
    assert outcome.state.slot_progress()[0] == outcome.state.slot_progress()[1]
    # Claim 落库且证据可解析。
    assert outcome.claim_id
    claim = evidence_store.get_claim(outcome._db, "t1", "u1", outcome.claim_id)
    assert claim is not None
    for obs_id in claim["evidence_ids"]:
        assert evidence_store.get_observation(outcome._db, "t1", "u1", obs_id)


def test_observations_carry_real_timestamps(tmp_path: Path) -> None:
    outcome = _run(tmp_path)
    times = [obs.time.start_s for obs in outcome.observations]
    assert times and all(t > 0 for t in times)
    assert len(set(times)) == len(times)


def test_missing_interpreter_degrades_honestly(tmp_path: Path) -> None:
    from panoptes.agent.reasoning.ports import NullInterpreter

    outcome = _run(tmp_path, interpreter=NullInterpreter())
    text = outcome.answer["text"]["zh"]
    assert "未形成事件判定" in text
    assert "interpreter_unavailable" in outcome.answer["limitations"]
    assert outcome.state.termination.reason in ("low_gain", "budget", "failed")


def test_insufficient_evidence_says_cannot_determine(tmp_path: Path) -> None:
    outcome = _run(tmp_path, interpreter=StubInterpreter(insufficient=True))
    text = outcome.answer["text"]["zh"]
    assert "无法确定" in text
    # 没有足够证据时不得给出时刻结论。
    assert outcome.state.termination.reason != "sufficient"


def test_budget_stops_the_loop(tmp_path: Path) -> None:
    outcome = _run(
        tmp_path, interpreter=StubInterpreter(insufficient=True),
        budget=ReasoningBudget(rounds=1, max_frames=2, max_vision_calls=1))
    assert outcome.state.termination.reason in ("budget", "low_gain", "sufficient")
    assert outcome.state.cost["calls"] >= 1


def test_t6_retired_controller_does_not_auto_write_negative_finding(tmp_path: Path) -> None:
    question = "警察开了几枪？"
    outcome = _run(
        tmp_path, question=question,
        plan=build_question_plan(question),
        index=StubIndex([
            {"segment_id": "seg_a", "level": "segment",
             "time": {"start_s": 0.0, "end_s": 30.0},
             "change_score": 0.2, "attributes": {}},
        ]),
        interpreter=StubInterpreter(
            time_s=None, premise="refuted", answer="画面中没有警车，也没有开枪"),
        offline_replay=False)
    assert outcome.answer["status"] == "capability_gap"
    assert outcome.answer["execution_status"] == "not_executed"
    rows = outcome._db.query(
        "SELECT subject FROM negative_findings WHERE tenant_id = 't1'")
    assert not rows, "未审批的旧控制器不得自动写入负记忆；需唯一Session审批流程"
