"""T071：状态/计数端到端——数字必须带方法，歧义时只给范围。"""

from __future__ import annotations

from pathlib import Path

from panoptes.agent.reasoning.budget import ReasoningBudget
from panoptes.agent.reasoning.controller import ReasoningController
from panoptes.agent.reasoning.ports import FramePayload, Interpretation, VisionResult
from panoptes.agent.reasoning.question import build_question_plan
from panoptes.platform.db import Database


class StubIndex:
    def index_status(self, *, video_id):
        return {"status": "ready", "version": "free_segment_v1", "segments": 1}

    def segments(self, *, video_id, start_s=0.0, end_s=None, level="", limit=200):
        return [{"segment_id": "seg_a", "level": "segment",
                 "time": {"start_s": 0.0, "end_s": 60.0},
                 "change_score": 0.3, "attributes": {}}]

    def search(self, *, video_id, query, top_k=10, time_range=None):
        return []


class StubVision:
    def extract(self, *, video_id, t_start, t_end, max_frames):
        span = max(0.1, t_end - t_start)
        return [FramePayload(t_s=round(t_start + span * (i + 1) / (max_frames + 1), 3),
                             path=f"/tmp/f{i}.jpg") for i in range(max_frames)]

    def observe(self, *, frames, question, system_note=""):
        return VisionResult(ok=True, text="画面里有 3 辆车", input_tokens=10,
                            output_tokens=5)


class StubInterpreter:
    model = "stub"

    def __init__(self, *, count_value=3, reason="") -> None:
        self.count_value = count_value
        self.reason = reason

    def interpret(self, *, question, question_type, observations, coverage, lang="zh"):
        return Interpretation(
            ok=True, answer_zh="画面中有若干车辆", answer_en="Several vehicles are visible",
            count_value=self.count_value, count_unit_zh="辆", count_unit_en="vehicles",
            insufficient_reason_zh=self.reason, insufficient_reason_en=self.reason,
            premise_status="holds", confidence=0.7)


def _run(tmp_path: Path, question: str, *, interpreter=None) -> object:
    db = Database(tmp_path / "t.db")
    outcome = ReasoningController(
        db=db, tenant_id="t1", user_id="u1",
        video={"id": "v1", "duration_s": 60.0, "name": "clip.mp4"},
        question=question, plan=build_question_plan(question), run_id="run_count",
        index=StubIndex(), vision=StubVision(),
        interpreter=interpreter or StubInterpreter(),
        budget=ReasoningBudget(rounds=2, max_frames=30, max_vision_calls=4),
        lang="zh", offline_replay=True).run()
    outcome._db = db  # type: ignore[attr-defined]
    return outcome


def test_count_question_includes_method(tmp_path: Path) -> None:
    outcome = _run(tmp_path, "路口一共有几辆车？")
    text = outcome.answer["text"]["zh"]
    assert "确认 3" in text
    assert "方法" in text
    assert outcome.answer["count"]["method"]
    assert outcome.answer["count"]["occlusions"] == 0


def test_occlusion_prevents_exact_count(tmp_path: Path) -> None:
    outcome = _run(
        tmp_path, "路口一共有几辆车？",
        interpreter=StubInterpreter(count_value=5, reason="部分车辆被遮挡"))
    text = outcome.answer["text"]["zh"]
    assert "无法确定" in text
    assert "确认 5" not in text


def test_state_change_question_returns_time(tmp_path: Path) -> None:
    class StateInterpreter(StubInterpreter):
        def interpret(self, **kwargs):
            result = super().interpret(**kwargs)
            result.count_value = None
            result.time_s = 22.0
            result.time_error_s = 0.5
            result.answer_zh = "信号灯由绿变红"
            return result

    outcome = _run(tmp_path, "信号灯什么时候变红？", interpreter=StateInterpreter())
    text = outcome.answer["text"]["zh"]
    assert "22" in text
    assert "时刻" in text


def test_controller_wires_deterministic_tracks_dwell_roi_and_state_series(tmp_path: Path) -> None:
    db = Database(tmp_path / "det.db")
    video = {
        "id": "v_det",
        "duration_s": 60.0,
        "name": "det.mp4",
        "state_series": [(0.0, (40, 210, 60)), (10.0, (40, 210, 60)), (20.0, (220, 40, 40))],
        "tracks": [
            {"track_id": "tr_1", "class": "vehicle", "points": [
                {"t_s": 0.0, "x": 5.0, "y": 5.0},
                {"t_s": 2.0, "x": 5.1, "y": 5.1},
                {"t_s": 3.5, "x": 5.2, "y": 5.0},
            ]},
            {"track_id": "tr_2", "class": "vehicle", "points": [
                {"t_s": 0.0, "x": 30.0, "y": 30.0},
                {"t_s": 3.0, "x": 30.1, "y": 30.1},
            ]},
        ],
        "roi_polygon": [[0.0, 0.0], [10.0, 0.0], [10.0, 10.0], [0.0, 10.0]],
    }
    question = "统计车辆数量，停留超过3秒算临时停车"
    outcome = ReasoningController(
        db=db, tenant_id="t1", user_id="u1", video=video, question=question,
        plan=build_question_plan(question), run_id="run_det",
        index=StubIndex(), vision=StubVision(), interpreter=StubInterpreter(count_value=99),
        budget=ReasoningBudget(rounds=1, max_frames=6, max_vision_calls=1), lang="zh",
        offline_replay=True).run()
    assert outcome.answer["count"]["method"] == "track_dedup_v1"
    assert outcome.answer["count"]["confirmed"] == 2
    cap_ids = {obs.method.capability_id for obs in outcome.observations}
    assert "measurement.state_change@1" in cap_ids
    assert "measurement.dwell@1" in cap_ids
    assert "measurement.roi_intrusion@1" in cap_ids
