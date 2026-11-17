"""043 T094: approval-gated negative-memory writes, activation and reads."""
from __future__ import annotations

import copy
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from panoptes.agent.loop import learning
from panoptes.agent.reasoning import controller as controller_mod
from panoptes.agent.reasoning.question import build_question_plan

_APPROVED_AT = "2026-11-16T12:00:00Z"


@pytest.fixture(autouse=True)
def _learning_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PANOPTES_LEARNING_OFF", raising=False)


def _scope(subject: str = "entity_a") -> dict:
    return {
        "tenant_id": "tenant_a",
        "user_id": "user_a",
        "video_id": "video_a",
        "subject": subject,
        "time": {"start_s": 0.0, "end_s": 5.0},
    }


def _provenance(generation: str = "idx_v1") -> dict:
    return {
        "run_id": "run_origin",
        "investigation_id": "inv_origin",
        "evidence_ids": ["obs_origin"],
        "version": "memory@1",
        "index_generation": generation,
    }


def _pending(store: learning.LearningStore, *, subject: str = "entity_a") -> dict:
    return store.add(learning.propose(
        "negative_memory",
        payload={"coverage": {"index_version": "idx_v1"}},
        provenance=_provenance(),
        scope=_scope(subject),
        reason_zh="经覆盖确认的负记忆候选",
        reason_en="Coverage-backed negative-memory candidate",
    ))


def _approve(
    store: learning.LearningStore, case_id: str, *, subject: str = "entity_a",
    reviewer: str = "reviewer_a", note: str = "approved exact scope",
    idempotency_key: str = "approval-key-0001",
) -> dict:
    return store.approve(
        case_id,
        reviewer=reviewer,
        note=note,
        approval_scope=_scope(subject),
        approved_at=_APPROVED_AT,
        idempotency_key=idempotency_key,
    )


def _active(store: learning.LearningStore, *, subject: str = "entity_a") -> dict:
    case = _pending(store, subject=subject)
    _approve(store, case["case_id"], subject=subject)
    return store.activate(
        case["case_id"], current_index_generation="idx_v1",
        idempotency_key="activation-key-0001",
    )


class _Memory:
    def __init__(self, records: list[dict]) -> None:
        self.records = records

    def recall(self, **_kwargs) -> list[dict]:
        return copy.deepcopy(self.records)

    def negative_findings(self, **_kwargs) -> list[dict]:
        return copy.deepcopy(self.records)


def _controller(records: list[dict], *, current: str = "idx_v1"):
    plan = build_question_plan("What happened?", question_type="T8", deep=True)
    plan = SimpleNamespace(question_type=plan.question_type, slots=plan.slots, time_hint=None)
    controller = controller_mod.ReasoningController(
        db=None,
        tenant_id="tenant_a",
        user_id="user_a",
        video={"id": "video_a", "duration_s": 30.0},
        question="What happened?",
        plan=plan,
        run_id="run_memory_approval",
        memory=_Memory(records),
        offline_replay=True,
    )
    controller._index_version = current
    return controller


def _windows() -> list[dict]:
    return [
        {"start_s": 0.0, "end_s": 5.0, "subject": "entity_a"},
        {"start_s": 0.0, "end_s": 5.0, "subject": "entity_b"},
        {"start_s": 10.0, "end_s": 15.0, "subject": "entity_a"},
    ]


def test_pending_approved_active_is_the_only_write_to_read_path() -> None:
    store = learning.LearningStore()
    case = _pending(store)
    assert case["status"] == "pending_review"
    assert case["record_id"]
    assert case["evidence_ids"] == ["obs_origin"]
    assert case["index_generation"] == "idx_v1"
    assert store.active() == []

    approved = _approve(store, case["case_id"])
    assert approved["status"] == "approved"
    assert approved["approval_status"] == "approved"
    assert approved["approved_by"] == "reviewer_a"
    assert approved["approved_at"] == _APPROVED_AT
    assert approved["approval_scope"] == _scope()
    assert store.active() == []
    assert not learning.negative_memory_active(approved)

    active = store.activate(case["case_id"], current_index_generation="idx_v1")
    assert active["status"] == "active"
    assert active["version"] == 3
    assert [row["case_id"] for row in store.active("negative_memory")] == [case["case_id"]]
    assert learning.negative_memory_active(
        active, current_index_generation="idx_v1", context=_scope(),
    )


def test_direct_active_write_is_forced_back_to_pending() -> None:
    source = learning.LearningStore()
    forged = _active(source)
    store = learning.LearningStore()
    imported = store.add(forged)
    assert imported["status"] == "pending_review"
    assert imported["approval_status"] == "pending_review"
    assert store.active() == []


def test_negative_candidate_requires_evidence_scope_and_index_generation() -> None:
    with pytest.raises(learning.LearningError) as missing_generation:
        learning.propose(
            "negative_memory", payload={}, provenance={
                key: value for key, value in _provenance().items() if key != "index_generation"
            }, scope=_scope(), reason_zh="理由", reason_en="reason",
        )
    assert missing_generation.value.code == "index_generation_required"

    with pytest.raises(learning.LearningError) as missing_scope:
        learning.propose(
            "negative_memory", payload={}, provenance=_provenance(), scope={},
            reason_zh="理由", reason_en="reason",
        )
    assert missing_scope.value.code == "scope_required"

    with pytest.raises(learning.LearningError) as missing_evidence:
        learning.propose(
            "negative_memory", payload={},
            provenance={**_provenance(), "evidence_ids": []}, scope=_scope(),
            reason_zh="理由", reason_en="reason",
        )
    assert missing_evidence.value.code == "provenance_required"


def test_concurrent_same_body_approval_and_activation_are_idempotent() -> None:
    store = learning.LearningStore()
    case = _pending(store)

    def approve(_: int) -> dict:
        return _approve(store, case["case_id"])

    with ThreadPoolExecutor(max_workers=12) as pool:
        approvals = list(pool.map(approve, range(24)))
    assert all(row == approvals[0] for row in approvals)
    assert approvals[0]["version"] == 2
    assert len(store.get(case["case_id"])["history"]) == 1

    def activate(_: int) -> dict:
        return store.activate(
            case["case_id"], current_index_generation="idx_v1",
            idempotency_key="activation-key-0001",
        )

    with ThreadPoolExecutor(max_workers=12) as pool:
        activations = list(pool.map(activate, range(24)))
    assert all(row == activations[0] for row in activations)
    assert activations[0]["status"] == "active"
    assert activations[0]["version"] == 3
    assert len(store.get(case["case_id"])["history"]) == 2
    assert len(store.active()) == 1


def test_concurrent_same_key_different_body_conflicts_without_double_approval() -> None:
    store = learning.LearningStore()
    case = _pending(store)

    def approve(reviewer: str) -> dict:
        return _approve(store, case["case_id"], reviewer=reviewer)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(approve, reviewer) for reviewer in ("reviewer_a", "reviewer_b")]
    outcomes: list[dict | learning.LearningError] = []
    for future in futures:
        try:
            outcomes.append(future.result())
        except learning.LearningError as exc:
            outcomes.append(exc)
    assert sum(isinstance(item, dict) for item in outcomes) == 1
    conflicts = [item for item in outcomes if isinstance(item, learning.LearningError)]
    assert len(conflicts) == 1
    assert conflicts[0].code == "idempotency_conflict"
    assert store.get(case["case_id"])["version"] == 2
    assert len(store.get(case["case_id"])["history"]) == 1
    assert store.active() == []

    with pytest.raises(learning.LearningError) as conflict:
        _approve(store, case["case_id"], note="different body")
    assert conflict.value.code == "idempotency_conflict"


@pytest.mark.parametrize("missing", [
    "record_id", "evidence", "index_generation", "reviewer", "approved_at", "approval_scope",
])
def test_every_active_read_field_is_mandatory(missing: str) -> None:
    store = learning.LearningStore()
    record = _active(store)
    if missing == "record_id":
        record.pop("record_id")
        record.pop("case_id")
    elif missing == "evidence":
        record["evidence_ids"] = []
        record["provenance"]["evidence_ids"] = []
    elif missing == "index_generation":
        record.pop("index_generation")
        record["coverage"].pop("index_version", None)
        record["provenance"].pop("index_generation", None)
    elif missing == "reviewer":
        record.pop("approved_by")
        record.pop("reviewer")
        record["approval"].pop("approved_by")
    elif missing == "approved_at":
        record.pop("approved_at")
        record["approval"].pop("approved_at")
    elif missing == "approval_scope":
        record.pop("approval_scope")
        record["approval"].pop("scope")
    assert not learning.negative_memory_active(
        record, current_index_generation="idx_v1", context=_scope(),
    )


@pytest.mark.parametrize("terminal", [
    "pending_review", "approved", "rejected", "withdrawn", "stale", "disabled",
])
def test_inactive_states_cannot_change_skip_tool_context_or_answer(terminal: str) -> None:
    store = learning.LearningStore()
    record = _active(store)
    record["status"] = terminal
    if terminal in {"pending_review", "rejected"}:
        record["approval_status"] = terminal
    if terminal == "withdrawn":
        record.update({"withdrawn": True, "withdrawn_at": _APPROVED_AT, "validity": "withdrawn"})
    if terminal == "stale":
        record.update({"stale": True, "validity": "stale"})

    controller = _controller([record])
    controller._load_memory()
    before = _windows()
    assert controller._drop_negative_windows(copy.deepcopy(before)) == before
    assert controller._negatives == []
    assert controller._negative_skips == []
    assert controller.memory_records == []
    assert controller._memory_note() == ""
    assert controller._memory_limitations() == []


def test_same_subject_skips_but_different_or_unknown_subject_does_not() -> None:
    store = learning.LearningStore()
    record = _active(store, subject="entity_a")
    controller = _controller([record])
    controller._load_memory()
    same, different, outside = _windows()
    unknown = {"start_s": 0.0, "end_s": 5.0}

    kept = controller._drop_negative_windows([same, different, outside, unknown])

    assert kept == [different, outside, unknown]
    assert controller._negative_skips == [
        {"record_id": record["record_id"], "start_s": 0.0, "end_s": 5.0},
    ]
    assert controller.memory_records == []


def test_withdrawal_blocks_reads_and_old_replays_do_not_resurrect() -> None:
    store = learning.LearningStore()
    record = _active(store)
    withdrawn = store.withdraw(
        record["case_id"], reviewer="reviewer_b", note="evidence withdrawn",
        withdrawn_at="2026-11-16T13:00:00Z", idempotency_key="withdraw-key-0001",
    )
    assert withdrawn["status"] == "withdrawn"
    assert withdrawn["withdrawn"] is True
    assert store.active() == []

    # Exact replay returns the historical response but cannot mutate the withdrawn head.
    replay = store.activate(
        record["case_id"], current_index_generation="idx_v1",
        idempotency_key="activation-key-0001",
    )
    assert replay["status"] == "active"
    assert store.get(record["case_id"])["status"] == "withdrawn"
    with pytest.raises(learning.LearningError):
        store.disable(record["case_id"], reviewer="reviewer_b")
    with pytest.raises(learning.LearningError):
        store.rollback(record["case_id"], reviewer="reviewer_b")

    controller = _controller([store.get(record["case_id"])])
    controller._load_memory()
    windows = _windows()
    assert controller._drop_negative_windows(copy.deepcopy(windows)) == windows
    assert controller._memory_limitations() == []


def test_old_index_generation_cannot_activate_or_skip() -> None:
    store = learning.LearningStore()
    case = _pending(store)
    _approve(store, case["case_id"])
    with pytest.raises(learning.LearningError) as unknown_current:
        store.activate(case["case_id"])
    assert unknown_current.value.code == "current_index_generation_required"
    with pytest.raises(learning.LearningError) as stale:
        store.activate(case["case_id"], current_index_generation="idx_v2")
    assert stale.value.code == "stale_index_generation"
    assert store.get(case["case_id"])["status"] == "approved"
    assert store.active() == []

    active = store.activate(case["case_id"], current_index_generation="idx_v1")
    assert store.active(current_index_generation="idx_v2") == []
    conflicting = copy.deepcopy(active)
    conflicting["coverage"]["index_version"] = "idx_v0"
    assert not learning.negative_memory_active(
        conflicting, current_index_generation="idx_v1", context=_scope(),
    )
    controller = _controller([active], current="idx_v2")
    controller._load_memory()
    windows = _windows()
    assert controller._drop_negative_windows(copy.deepcopy(windows)) == windows
    assert controller._negatives == []
    assert controller._memory_note() == ""


def test_legacy_controller_stays_retired_except_explicit_offline_replay(monkeypatch) -> None:
    class Forbidden:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def __getattr__(self, name: str):
            def forbidden(**_kwargs):
                self.calls.append(name)
                raise AssertionError(f"retired path touched {name}")
            return forbidden

    ports = Forbidden()
    plan = build_question_plan("What happened?", question_type="T8", deep=True)
    controller = controller_mod.ReasoningController(
        db=ports, tenant_id="tenant_a", user_id="user_a",
        video={"id": "video_a", "duration_s": 30.0}, question="What happened?",
        plan=plan, run_id="run_retired", index=ports, vision=ports,
        memory=ports, interpreter=ports,
    )
    outcome = controller.run()
    assert outcome.answer["status"] == "capability_gap"
    assert outcome.answer["execution_status"] == "not_executed"
    assert outcome.answer["planned_actions"] == []
    assert outcome.answer["executed_actions"] == []
    assert ports.calls == []
    assert not hasattr(controller_mod.ReasoningController, "_write_memory")

    sentinel = object()
    monkeypatch.setattr(
        controller_mod.ReasoningController, "_replay_legacy", lambda self: sentinel,
    )
    controller.offline_replay = True
    assert controller.run() is sentinel
