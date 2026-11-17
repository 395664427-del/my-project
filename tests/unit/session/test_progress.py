"""043 T058: evidence gain and deterministic no-progress recovery.

These are offline mechanism tests.  Recovery is only an advisory category for the
existing ReAct loop; these tests never execute a tool or create another planner.
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from panoptes.agent.session.budget import BudgetLedger
from panoptes.agent.session.progress import (
    ActionEvidenceUpdate,
    EvidenceSnapshot,
    ProgressError,
    ProgressTracker,
    compute_evidence_gain,
)
from panoptes.agent.session.stop import StopPolicy
from panoptes.evidence.coverage import CoverageObservation
from panoptes.evidence.graph import Measurement, Observation

pytestmark = pytest.mark.unit


def _window(start: float = 0.0, end: float = 4.0) -> dict:
    return {
        "t_start": start,
        "t_end": end,
        "timebase_id": "tb_video",
        "timebase_version": "1",
    }


def _method(capability_id: str = "vision.inspect") -> dict:
    return {
        "capability_id": capability_id,
        "capability_version": "1",
        "provider_id": "offline-fixture",
        "provider_version": "1",
        "parameters_hash": "abcdef123456",
    }


def _observation(
    observation_id: str,
    *,
    start: float = 0.0,
    end: float = 4.0,
    summary: str = "same result",
    validity: str = "valid",
    semantic_status: str = "succeeded",
    created_at: str = "2026-11-16T12:00:00Z",
) -> dict:
    return {
        "observation_id": observation_id,
        "investigation_id": "inv_case",
        "tenant_id": "tenant",
        "user_id": "user",
        "observation_type": "visual",
        "tool_invocation_id": f"call_{observation_id.removeprefix('obs_')}",
        "source_id": "video",
        "content_hash": "content-hash",
        "timebase_id": "tb_video",
        "window": _window(start, end),
        "timestamps": [{
            "t": start,
            "frame_no": int(start),
            "observation_id": observation_id,
            "source_frame": None,
        }],
        "roi": {"kind": "full_frame", "coordinate_space": "not_applicable"},
        "modality": "visual",
        "method": _method(),
        "raw_artifact_refs": [],
        "payload": {"summary": None, "quotes": [], "fields": {"summary": summary}},
        "validity": {
            "state": validity,
            "reason_code": "vision_failed" if validity == "invalid" else None,
        },
        "semantic_status": semantic_status,
        "created_at": created_at,
        "supersedes": [],
    }


def _coverage(
    coverage_id: str,
    observation_id: str,
    *,
    start: float = 0.0,
    end: float = 4.0,
    partition: str = "inspected",
    semantic_status: str = "succeeded",
    record_status: str = "committed",
) -> dict:
    return {
        "coverage_id": coverage_id,
        "investigation_id": "inv_case",
        "tenant_id": "tenant",
        "user_id": "user",
        "working_set_revision": 1,
        "question_id": "q_root",
        "observation_ids": [observation_id],
        "tool_invocation_id": "call_1",
        "source_id": "video",
        "timebase_id": "tb_video",
        "window": _window(start, end),
        "timestamps": [{
            "t": start,
            "frame_no": int(start),
            "observation_id": observation_id,
            "source_frame": None,
        }],
        "max_gap_s": end - start,
        "roi": {"kind": "full_frame", "coordinate_space": "not_applicable"},
        "modality": "visual",
        "method": _method(),
        "partition": partition,
        "semantic_status": semantic_status,
        "semantic_failure_code": "vision_failed" if partition == "failed" else None,
        "measurement_validity": "unknown" if partition == "failed" else "not_applicable",
        "measurement_ids": [],
        "control": {
            "status": "not_required",
            "control_id": None,
            "evidence_ids": [],
            "reason_code": None,
        },
        "record_status": record_status,
        "revision": 1,
        "supersedes": [],
        "as_of": "2026-11-16T12:00:00Z",
        "created_at": "2026-11-16T12:00:00Z",
        "derivation": "tool_result",
    }


def _measurement(
    measurement_id: str,
    observation_id: str,
    *,
    start: float = 0.0,
    end: float = 4.0,
    value: float = 1.0,
    validity: str = "valid",
) -> dict:
    return {
        "measurement_id": measurement_id,
        "observation_id": observation_id,
        "question_id": "q_root",
        "targets": [{"entity_id": "ent_1", "tracklet_id": "trk_1", "role": "subject"}],
        "quantity": "count",
        "values": [] if validity != "valid" else [{
            "name": "count",
            "value": value,
            "unit": "count",
            "t_start": start,
            "t_end": min(start + 1.0, end),
        }],
        "unit": "count",
        "method": _method("detect.count"),
        "window": _window(start, end),
        "validity": validity,
        "invalid_reason_code": "measurement_failed" if validity == "invalid" else None,
        "limitations": [],
        "calibration_ref": None,
        "evidence_ids": [observation_id],
        "revision": 1,
        "as_of": "2026-11-16T12:00:00Z",
        "supersedes": [],
    }


def _independent(evidence_id: str, content_hash: str = "independent-content") -> dict:
    return {
        "evidence_id": evidence_id,
        "content_hash": content_hash,
        "method": {"kind": "sensor", "id": "sensor_1", "version": "1"},
        "independence": {"status": "independent"},
        "validity": "valid",
        "created_at": "2026-11-16T12:00:00Z",
    }


def _snapshot(
    *,
    observations=(),
    coverage=(),
    measurements=(),
    independent=(),
    closed=(),
) -> EvidenceSnapshot:
    return EvidenceSnapshot(
        observations=tuple(observations),
        coverage=tuple(coverage),
        measurements=tuple(measurements),
        independent_evidence=tuple(independent),
        closed_question_ids=tuple(closed),
    )


def _observed_snapshot(
    observation_id: str,
    *,
    start: float = 0.0,
    end: float = 4.0,
    summary: str = "same result",
    created_at: str = "2026-11-16T12:00:00Z",
) -> EvidenceSnapshot:
    return _snapshot(observations=[_observation(
        observation_id,
        start=start,
        end=end,
        summary=summary,
        created_at=created_at,
    )])


def _update(
    invocation_id: str,
    before: EvidenceSnapshot,
    after: EvidenceSnapshot,
    *,
    parameters: dict | None = None,
    status: str = "succeeded",
    revision: int = 1,
    current_revision: int | None = None,
) -> ActionEvidenceUpdate:
    return ActionEvidenceUpdate(
        invocation_id=invocation_id,
        question_id="q_root",
        capability_id="vision.inspect",
        parameters={"window": [0.0, 4.0]} if parameters is None else parameters,
        execution_status=status,
        before=before,
        after=after,
        working_set_revision=revision,
        current_working_set_revision=revision if current_revision is None else current_revision,
    )


def test_gain_compares_observation_coverage_measurement_independence_and_closure() -> None:
    before = _snapshot(
        observations=[_observation("obs_1")],
        coverage=[_coverage("cov_1", "obs_1")],
        measurements=[_measurement("mea_1", "obs_1")],
        independent=[_independent("evd_1")],
        closed=["q_root"],
    )
    after = _snapshot(
        observations=[_observation("obs_1"), _observation("obs_2", start=4.0, end=8.0)],
        coverage=[
            _coverage("cov_1", "obs_1"),
            _coverage("cov_2", "obs_2", start=4.0, end=8.0),
        ],
        measurements=[
            _measurement("mea_1", "obs_1"),
            _measurement("mea_2", "obs_2", start=4.0, end=8.0, value=2.0),
        ],
        independent=[_independent("evd_1"), _independent("evd_2", "other-sensor-content")],
        closed=["q_root", "q_child"],
    )

    gain = compute_evidence_gain(before, after)

    assert gain.new_observation_ids == ("obs_2",)
    assert gain.new_coverage_ids == ("cov_2",)
    assert gain.new_measurement_ids == ("mea_2",)
    assert gain.new_independent_evidence_ids == ("evd_2",)
    assert gain.newly_closed_question_ids == ("q_child",)
    assert gain.has_gain is True
    assert compute_evidence_gain(after, before).has_gain is False


def test_typed_evidence_models_are_accepted_without_adapters() -> None:
    observation = Observation.model_validate(_observation("obs_typed"))
    coverage = CoverageObservation.model_validate(_coverage("cov_typed", "obs_typed"))
    measurement = Measurement.model_validate(_measurement("mea_typed", "obs_typed"))

    gain = compute_evidence_gain(
        _snapshot(),
        _snapshot(observations=[observation], coverage=[coverage], measurements=[measurement]),
    )

    assert gain.new_observation_ids == ("obs_typed",)
    assert gain.new_coverage_ids == ("cov_typed",)
    assert gain.new_measurement_ids == ("mea_typed",)


def test_same_parameters_and_semantic_result_with_new_ids_is_not_new_evidence() -> None:
    tracker = ProgressTracker()
    first_after = _observed_snapshot("obs_1")
    first = tracker.record(_update("call_1", _snapshot(), first_after))
    assert first.has_gain is True

    second_after = _observed_snapshot("obs_2", created_at="2026-11-16T12:01:00Z")
    second = tracker.record(_update("call_2", first_after, second_after))
    assert second.has_gain is False
    assert second.duplicate_result is True
    assert second.consecutive_no_gain == 1
    assert second.recovery_recommended is None

    third_after = _observed_snapshot("obs_3", created_at="2026-11-16T12:02:00Z")
    third = tracker.record(_update("call_3", second_after, third_after))
    assert third.has_gain is False
    assert third.duplicate_result is True
    assert third.consecutive_no_gain == 2
    assert third.recovery_recommended == "change_window"


def test_exact_invocation_replay_is_idempotent_but_conflicting_replay_fails() -> None:
    tracker = ProgressTracker()
    update = _update("call_repeat", _snapshot(), _snapshot())
    first = tracker.record(update)
    replay = tracker.record(deepcopy(update))

    assert first.consecutive_no_gain == 1
    assert replay.consecutive_no_gain == 1
    assert replay.idempotent_replay is True
    assert replay.gain == first.gain

    conflicting = update.model_copy(update={"capability_id": "vision.other"})
    with pytest.raises(ProgressError, match="invocation_replay_conflict"):
        tracker.record(conflicting)


def test_new_window_is_real_gain_and_resets_no_progress_streak() -> None:
    tracker = ProgressTracker()
    tracker.record(_update("call_1", _snapshot(), _snapshot()))
    stalled = tracker.record(_update("call_2", _snapshot(), _snapshot()))
    assert stalled.recovery_recommended == "change_window"

    old = _observed_snapshot("obs_old")
    with_new_window = _snapshot(observations=[
        _observation("obs_old"),
        _observation("obs_new", start=4.0, end=8.0, summary="new window"),
    ])
    gained = tracker.record(_update(
        "call_3",
        old,
        with_new_window,
        parameters={"window": [4.0, 8.0]},
    ))

    assert gained.gain.new_observation_ids == ("obs_new",)
    assert gained.consecutive_no_gain == 0
    assert gained.recovery_recommended is None
    assert gained.no_progress.recovery_recommended is None


def test_failed_action_and_invalid_or_failed_records_never_gain() -> None:
    tracker = ProgressTracker()
    failed = tracker.record(_update(
        "call_failed",
        _snapshot(),
        _observed_snapshot("obs_should_not_count"),
        status="failed",
    ))
    assert failed.accepted is True
    assert failed.has_gain is False
    assert failed.consecutive_no_gain == 1
    assert failed.reason.code == "action_failed_no_gain"

    gain = compute_evidence_gain(
        _snapshot(),
        _snapshot(
            observations=[_observation("obs_invalid", validity="invalid", semantic_status="failed")],
            coverage=[_coverage(
                "cov_failed",
                "obs_invalid",
                partition="failed",
                semantic_status="failed",
            )],
            measurements=[_measurement("mea_invalid", "obs_invalid", validity="invalid")],
        ),
    )
    assert gain.has_gain is False
    assert gain == compute_evidence_gain(_snapshot(), _snapshot())


def test_late_result_does_not_gain_or_advance_streak() -> None:
    tracker = ProgressTracker()
    tracker.record(_update("call_1", _snapshot(), _snapshot()))
    before = tracker.consecutive_no_gain

    late = tracker.record(_update(
        "call_late",
        _snapshot(),
        _observed_snapshot("obs_late", start=4.0, end=8.0),
        parameters={"window": [4.0, 8.0]},
        revision=1,
        current_revision=2,
    ))

    assert late.accepted is False
    assert late.has_gain is False
    assert late.reason.code == "late_result_ignored"
    assert late.consecutive_no_gain == before
    assert late.recovery_recommended is None
    assert tracker.consecutive_no_gain == before


def test_recovery_sequence_is_deterministic_bilingual_and_stop_signal_compatible() -> None:
    tracker = ProgressTracker()
    expected = [
        (1, None),
        (2, "change_window"),
        (3, "change_method"),
        (4, "backtrack"),
        (5, "stop"),
    ]
    for index, (streak, recovery) in enumerate(expected, start=1):
        assessment = tracker.record(_update(f"call_{index}", _snapshot(), _snapshot()))
        assert assessment.consecutive_no_gain == streak
        assert assessment.recovery_recommended == recovery
        assert assessment.no_progress.recovery_recommended == recovery
        assert assessment.no_progress_signal == assessment.no_progress
        if recovery is not None:
            assert assessment.reason.code == f"no_gain_{recovery}"
            assert assessment.reason.text.zh
            assert assessment.reason.text.en
            assert assessment.no_progress.reason == assessment.reason


def test_budget_decisions_stay_with_stop_policy_and_budget_balance_is_not_gain() -> None:
    tracker = ProgressTracker()
    ledger = BudgetLedger("inv_case", limits={"model_calls": 100})
    assessments = [
        tracker.record(_update(f"call_{index}", _snapshot(), _snapshot()))
        for index in range(1, 6)
    ]
    assert ledger.snapshot()["balance_state"] == "within_limit"
    assert assessments[1].recovery_recommended == "change_window"
    assert assessments[-1].recovery_recommended == "stop"

    # A no-progress stop with ample budget is not a budget stop and never answered.
    decision = StopPolicy().evaluate(
        question_graph=None,
        evidence_graph=None,
        hypothesis_set=None,
        delivery_state=None,
        budget_ledger=ledger.snapshot(),
        no_progress=assessments[-1].no_progress,
    )
    assert decision.answered is False
    assert decision.no_progress == assessments[-1].no_progress
    assert "no_progress_stop" in decision.reason_codes
    assert "budget_limit_reached" not in decision.reason_codes

    # Conversely, an earlier recovery hint cannot hide an actual budget stop.
    exhausted = ledger.snapshot()
    exhausted.update(status="exhausted", balance_state="exhausted", stopped_by_budget=True)
    budget_decision = StopPolicy().evaluate(
        question_graph=None,
        evidence_graph=None,
        hypothesis_set=None,
        delivery_state=None,
        budget_ledger=exhausted,
        stop_reason="budget_exhausted",
        no_progress=assessments[1].no_progress,
    )
    assert budget_decision.status == "partial"
    assert "budget_limit_reached" in budget_decision.reason_codes
    assert "no_progress_stop" not in budget_decision.reason_codes


def test_only_closure_addition_counts_and_failed_closure_does_not_reset_streak() -> None:
    tracker = ProgressTracker()
    tracker.record(_update("call_1", _snapshot(), _snapshot()))
    closed = _snapshot(closed=["q_root", "q_child"])

    failed = tracker.record(_update(
        "call_2",
        _snapshot(closed=["q_root"]),
        closed,
        status="failed",
    ))
    assert failed.gain.newly_closed_question_ids == ()
    assert failed.consecutive_no_gain == 2

    succeeded = tracker.record(_update(
        "call_3",
        _snapshot(closed=["q_root"]),
        closed,
    ))
    assert succeeded.gain.newly_closed_question_ids == ("q_child",)
    assert succeeded.consecutive_no_gain == 0
