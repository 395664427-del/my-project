"""P7 T078–T081：三队列只产候选 / 出处必填 / 启停回滚 / 不改写历史 Claim。"""

from __future__ import annotations

import copy

import pytest

from panoptes.agent.loop import learning

_PROV = {"run_id": "inv_1", "investigation_id": "inv_1",
         "evidence_ids": ["obs_1"], "version": "v1"}


def _case(kind: str = "negative_memory") -> dict:
    return learning.propose(
        kind, payload={"t_start": 1.0, "t_end": 2.0},
        provenance=_PROV, scope={"video_id": "v1", "camera_id": "cam_1"},
        reason_zh="标注为误报", reason_en="annotated as false positive",
        index_generation="gen_test_v1")


def test_three_queues_are_separate_and_pending() -> None:
    store = learning.LearningStore()
    for kind in learning.KINDS:
        store.add(_case(kind))
    assert store.active() == []  # 未审批不生效
    pending = [case for case in store.all() if case["status"] == "pending_review"]
    assert {case["kind"] for case in pending} == set(learning.KINDS)


def test_provenance_required() -> None:
    for field in learning.REQUIRED_PROVENANCE:
        bad = dict(_PROV)
        bad.pop(field)
        with pytest.raises(learning.LearningError):
            learning.propose("negative_memory", payload={}, provenance=bad,
                             scope={}, reason_zh="理由", reason_en="reason")


def test_approve_then_disable_then_rollback() -> None:
    store = learning.LearningStore()
    case = store.add(_case("negative_memory"))
    approved = store.approve(
        case["case_id"], reviewer="alice", note="成立",
        approval_scope={"video_id": "v1", "camera_id": "cam_1"})
    assert approved["status"] == "approved" and approved["version"] == 2
    assert store.active("negative_memory") == []
    active = store.activate(
        case["case_id"], current_index_generation="gen_test_v1", actor="alice")
    assert active["status"] == "active" and active["validity"] == "active"
    assert [item["case_id"] for item in store.active(
        "negative_memory", current_index_generation="gen_test_v1")] == [case["case_id"]]

    disabled = store.disable(case["case_id"], reviewer="alice")
    assert disabled["status"] == "disabled"
    assert store.active() == []  # 停用即回出厂判据
    assert disabled["rollback_pointer"].startswith(case["case_id"])

    rolled = store.rollback(case["case_id"], reviewer="bob")
    assert rolled["status"] == "pending_review" and rolled["version"] == 5
    assert store.active() == []  # 回滚后仍需重新审批


def test_approval_records_versions_and_history() -> None:
    store = learning.LearningStore()
    case = store.add(_case())
    store.approve(case["case_id"], reviewer="alice",
                  approval_scope={"video_id": "v1", "camera_id": "cam_1"})
    store.activate(case["case_id"], current_index_generation="gen_test_v1", actor="alice")
    store.disable(case["case_id"], reviewer="alice")
    row = store.get(case["case_id"])
    assert row["version"] == 4
    assert [entry["status"] for entry in row["history"]] == [
        "pending_review", "approved", "active"]


def test_history_claims_are_not_rewritten() -> None:
    claims = [{"claim_id": "fnd_1", "status": "suspected", "statement_zh": "原有结论"}]
    snapshot = copy.deepcopy(claims)
    store = learning.LearningStore()
    case = store.add(learning.propose("conflict", payload={"claim_ids": ["fnd_1"]},
                                      provenance=_PROV, scope={},
                                      reason_zh="与旧结论冲突", reason_en="conflicts",
                                      claims=claims))
    store.approve(case["case_id"], reviewer="alice")
    store.disable(case["case_id"], reviewer="alice")
    assert claims == snapshot  # 学习闭环不改写历史 Claim


def test_disable_requires_reviewer_and_unknown_kind_rejected() -> None:
    store = learning.LearningStore()
    case = store.add(_case())
    with pytest.raises(learning.LearningError):
        store.disable(case["case_id"], reviewer="")
    with pytest.raises(learning.LearningError):
        learning.propose("bogus", payload={}, provenance=_PROV, scope={},
                         reason_zh="r", reason_en="r")
