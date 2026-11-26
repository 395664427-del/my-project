"""T119 / FR-068：负记忆跳过区间必须声明（记录 id + 区间），不能静默跳过。"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from panoptes.agent.reasoning.controller import ReasoningController


def _controller(*, time_hint=None, negatives=None):
    controller = ReasoningController.__new__(ReasoningController)
    controller.plan = SimpleNamespace(time_hint=time_hint)
    controller._negatives = list(negatives or [])
    controller._negative_skips = []
    controller._conflicts = []
    controller._memory_disabled = False
    controller._index_version = "gen_test_v1"
    controller.lang = "zh"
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



def test_skipped_window_is_declared_with_record_id() -> None:
    controller = _controller(negatives=[_active_negative("neg_001", 5, 8)])
    kept = controller._drop_negative_windows([
        {"start_s": 5, "end_s": 8},
        {"start_s": 20, "end_s": 22},
    ])
    assert [row["start_s"] for row in kept] == [20]
    assert controller._negative_skips == [
        {"record_id": "neg_001", "start_s": 5.0, "end_s": 8.0}]
    text = "\n".join(controller._memory_limitations())
    assert "neg_001" in text and "跳过" in text and "5.0–8.0s" in text


def test_all_windows_covered_does_not_run_empty() -> None:
    controller = _controller(negatives=[_active_negative("neg_002", 0, 30)])
    windows = [{"start_s": 0, "end_s": 10}, {"start_s": 10, "end_s": 20}]
    kept = controller._drop_negative_windows(windows)
    assert kept == windows  # 不能空转；仍如实记录“想跳过但全被覆盖”


def test_disabled_learning_is_declared() -> None:
    controller = _controller()
    controller._memory_disabled = True
    text = "\n".join(controller._memory_limitations())
    assert "未使用历史记忆" in text and "PANOPTES_LEARNING_OFF" in text


def test_no_negative_memory_means_no_extra_limitation() -> None:
    assert _controller()._memory_limitations() == []
