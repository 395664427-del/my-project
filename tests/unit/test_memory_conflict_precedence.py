"""T121 / FR-070：负记忆与本次提问冲突时，本轮证据优先并候选入队（待复核）。"""

from __future__ import annotations

from types import SimpleNamespace

from panoptes.agent.reasoning.controller import ReasoningController


def _controller(*, time_hint, negatives, observations=None):
    controller = ReasoningController.__new__(ReasoningController)
    controller.plan = SimpleNamespace(time_hint=time_hint)
    controller._negatives = list(negatives)
    controller._negative_skips = []
    controller._conflicts = []
    controller._memory_disabled = False
    controller._index_version = "gen_test_v1"
    controller.lang = "zh"
    controller.run_id = "run_conflict1"
    controller.video_id = "v1"
    controller.tenant_id = "t1"
    controller.observations = list(observations or [])
    controller._events = []
    controller._event = lambda *args, **kwargs: controller._events.append(
        {"args": args, "kwargs": kwargs})
    return controller


def _active_negative(record_id: str, start: float, end: float) -> dict:
    scope = {
        "time": {"start_s": start, "end_s": end},
        "tenant_id": "t1", "user_id": "u1", "video_id": "v1",
    }
    return {
        "record_id": record_id,
        "kind": "negative",
        "status": "active",
        "validity": "active",
        "scope": scope,
        "index_generation": "gen_test_v1",
        "coverage": {"index_version": "gen_test_v1"},
        "evidence_ids": ["obs_1"],
        "provenance": {"evidence_ids": ["obs_1"], "version": "v1"},
        "approval_status": "approved",
        "approved_by": "reviewer_a",
        "approved_at": "2026-11-16T00:00:00Z",
        "approval_scope": scope,
    }


NEGATIVE = [_active_negative("neg_009", 5, 8)]


def test_user_named_window_beats_negative_memory() -> None:
    controller = _controller(time_hint={"start_s": 5, "end_s": 8},
                             negatives=NEGATIVE)
    kept = controller._drop_negative_windows([{"start_s": 5, "end_s": 8}])
    assert kept == [{"start_s": 5, "end_s": 8}]
    assert controller._negative_skips == []
    assert controller._conflicts and controller._conflicts[0]["reason"] == \
        "user_asked_about_negative_window"


def test_conflict_is_queued_as_a_case_not_auto_applied() -> None:
    controller = _controller(time_hint={"start_s": 5, "end_s": 8},
                             negatives=NEGATIVE,
                             observations=[SimpleNamespace(observation_id="obs_1")])
    controller._drop_negative_windows([{"start_s": 5, "end_s": 8}])
    controller._queue_conflicts("claim_1")
    queued = [event for event in controller._events
              if event["args"] and event["args"][0] == "learning_conflict_queued"]
    assert queued, controller._events
    assert queued[0]["args"][1]["window"] == {"start_s": 5.0, "end_s": 8.0}


def test_conflict_without_evidence_is_not_fabricated() -> None:
    controller = _controller(time_hint={"start_s": 5, "end_s": 8},
                             negatives=NEGATIVE, observations=[])
    controller._drop_negative_windows([{"start_s": 5, "end_s": 8}])
    controller._queue_conflicts("")
    kinds = [event["args"][0] for event in controller._events if event["args"]]
    assert "learning_conflict_unproven" in kinds
    assert "learning_conflict_queued" not in kinds
