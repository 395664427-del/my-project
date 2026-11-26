"""T069：父取消传播 / 恢复只跑未完成 / 子失败进父覆盖（033 FR-081/083）。

机制级验收：

1. 取消传播到 pending/running 的 child；已完成/已失败的 child 保留自己的状态与原因；
2. 恢复只重排未完成（非 completed）的 child，已完成 child 不重跑；
   失败/取消的 child 重试时，旧失败原因留在 `previous_failures` 可审计；
3. 失败 child 的未看部分计入父覆盖 `failed`，且**不抵消**其它 child 的已看覆盖；
4. 终止原因必须双语留下（FR-083），缺原因直接拒绝。
"""

from __future__ import annotations

import pytest

from panoptes.agent.loop import coverage as coverage_mod
from panoptes.agent.loop import multisource as ms

DURATION = 10.0


def make_coverage(covered_s: float = 0.0, duration: float = DURATION) -> dict:
    delta = {}
    if covered_s > 0:
        delta = {"inspected": [{"t_start": 0.0, "t_end": covered_s, "precision": "fine"}]}
    return coverage_mod.merge(coverage_mod.empty(duration), delta)


def make_child(video_id: str, *, status: str = "pending", duration: float = DURATION,
               covered_s: float = 0.0, **overrides) -> ms.ChildRun:
    data = {
        "video_id": video_id,
        "duration_s": duration,
        "budget": {"dims": {"tokens": {"total": 100.0, "used": 0.0}}},
        "coverage": make_coverage(covered_s, duration),
        "verifier_ref": f"verifier:{video_id}",
        "status": status,
    }
    data.update(overrides)
    return ms.ChildRun(**data)


def make_parent(children, *, status: str = "running") -> ms.ParentRun:
    return ms.ParentRun(run_id="run_cancel", children=tuple(children), status=status,
                        merge_cost={"tokens": 1.0}, review_cost={"tokens": 1.0})


# ---------------------------------------------------------------------------
# 取消
# ---------------------------------------------------------------------------
def test_cancel_propagates_only_to_unfinished_children() -> None:
    parent = make_parent([
        make_child("vA", status="pending"),
        make_child("vB", status="running", covered_s=2.0),
        make_child("vC", status="completed", covered_s=5.0),
        make_child("vD", status="failed", error_zh="视频不可读", error_en="video unreadable"),
    ])
    result = ms.cancel_parent(parent, reason_zh="用户取消本次勘查", reason_en="user cancelled the run")

    assert result["applied"] is True
    assert result["cancelled"] == ["vA", "vB"]
    updated = result["parent"]
    assert updated.status == "cancelled"
    assert updated.cancelled_at
    for video_id in ("vA", "vB"):
        child = updated.child(video_id)
        assert child.status == "cancelled"
        assert "用户取消本次勘查" in child.termination_reason_zh
        assert "传播" in child.termination_reason_zh
        assert "user cancelled the run" in child.termination_reason_en
        assert "propagated" in child.termination_reason_en
    # 已完成/已失败的 child：状态与原因都保留
    assert updated.child("vC").status == "completed"
    assert updated.child("vD").status == "failed"
    assert updated.child("vD").error_zh == "视频不可读"
    preserved = {row["video_id"]: row["status"] for row in result["preserved"]}
    assert preserved == {"vC": "completed", "vD": "failed"}
    assert any("2 个未完成子勘查" in item for item in result["declarations_zh"])
    assert any("FR-083" in item for item in result["declarations_zh"])


def test_cancel_is_noop_on_terminal_parent() -> None:
    parent = make_parent([make_child("vA", status="completed")], status="completed")
    result = ms.cancel_parent(parent, reason_zh="取消", reason_en="cancel")
    assert result["applied"] is False
    assert result["cancelled"] == []
    assert result["parent"] is parent
    assert "不生效" in result["declarations_zh"][0]


def test_cancel_requires_bilingual_reason() -> None:
    parent = make_parent([make_child("vA")])
    with pytest.raises(ms.MultisourceError, match="双语|不能为空"):
        ms.cancel_parent(parent, reason_zh="取消", reason_en="")
    with pytest.raises(ms.MultisourceError, match="双语|不能为空"):
        ms.cancel_parent(parent, reason_zh="", reason_en="cancel")


def test_cancelled_child_keeps_reason_through_resume_and_recancel() -> None:
    parent = make_parent([make_child("vA"), make_child("vB", status="completed")])
    cancelled = ms.cancel_parent(parent, reason_zh="停止", reason_en="stop")["parent"]
    reason = cancelled.child("vA").termination_reason_zh
    assert "停止" in reason
    resumed = ms.resume_parent(cancelled)["parent"]
    assert resumed.child("vA").termination_reason_zh == "", "重跑时清掉旧终止原因（旧原因进审计）"
    again = ms.cancel_parent(resumed, reason_zh="再停", reason_en="stop again")["parent"]
    assert "再停" in again.child("vA").termination_reason_zh


# ---------------------------------------------------------------------------
# 恢复
# ---------------------------------------------------------------------------
def test_resume_only_requeues_unfinished_children() -> None:
    parent = make_parent([
        make_child("vA", status="completed", covered_s=5.0),
        make_child("vB", status="cancelled", termination_reason_zh="父取消",
                   termination_reason_en="parent cancelled"),
        make_child("vC", status="failed", error_zh="超时", error_en="timeout"),
    ], status="cancelled")
    result = ms.resume_parent(parent)

    assert result["applied"] is True
    assert result["run"] == ["vB", "vC"], "未完成的（含失败/取消）重排队"
    assert result["skipped_completed"] == ["vA"]
    updated = result["parent"]
    assert updated.status == "running"
    assert updated.child("vA").status == "completed", "已完成的 child 不重跑"
    for video_id in ("vB", "vC"):
        child = updated.child(video_id)
        assert child.status == "pending"
        assert child.error_zh == "" and child.termination_reason_zh == ""
    assert any("跳过 1 个已完成" in item for item in result["declarations_zh"])
    assert any("never re-run" in item for item in result["declarations_en"])


def test_resume_does_not_touch_completed_child_ledger() -> None:
    completed = make_child("vA", status="completed", covered_s=5.0,
                           claims=({"claim_id": "a1", "claim_key": "k", "state": "unknown"},),
                           cost={"tokens": 7.0})
    parent = make_parent([completed, make_child("vB", status="cancelled",
                                                termination_reason_zh="父取消",
                                                termination_reason_en="parent cancelled")],
                         status="cancelled")
    updated = ms.resume_parent(parent)["parent"]
    child = updated.child("vA")

    assert child.status == "completed"
    assert child.attempts == completed.attempts
    assert child.claims == completed.claims
    assert child.cost == completed.cost
    assert child.coverage == completed.coverage
    assert child.finished_at == completed.finished_at


def test_resume_records_previous_failure_for_retry_audit() -> None:
    parent = make_parent([
        make_child("vA", status="failed", error_zh="网关超时", error_en="gateway timeout",
                   attempts=2, finished_at="2026-11-10T00:00:00Z"),
    ], status="failed")
    updated = ms.resume_parent(parent)["parent"]
    child = updated.child("vA")

    assert child.status == "pending"
    assert child.attempts == 3
    assert child.error_zh == "" and child.error_en == ""
    assert len(child.previous_failures) == 1
    previous = child.previous_failures[0]
    assert previous["attempt"] == 2
    assert previous["status"] == "failed"
    assert previous["error_zh"] == "网关超时"
    assert previous["error_en"] == "gateway timeout"


def test_resume_is_noop_unless_cancelled_or_failed() -> None:
    parent = make_parent([make_child("vA")], status="running")
    result = ms.resume_parent(parent)
    assert result["applied"] is False
    assert result["run"] == []
    assert "只有 cancelled/failed" in result["declarations_zh"][0]


# ---------------------------------------------------------------------------
# 子失败入父覆盖
# ---------------------------------------------------------------------------
def test_failed_child_marks_parent_coverage_failed_without_offsetting() -> None:
    parent = make_parent([
        make_child("vA", status="completed", covered_s=5.0),   # 看了一半
        make_child("vB", status="pending"),
    ])
    updated = ms.mark_child_failed(
        parent, "vB", error_zh="视频不可读", error_en="video unreadable",
        cost={"tokens": 0.0})
    coverage = updated.coverage()

    assert coverage["duration_s"] == pytest.approx(20.0)
    assert coverage["inspected_s"] == pytest.approx(5.0)
    assert coverage["failed_s"] == pytest.approx(10.0), "失败子的未看部分计入 failed"
    assert coverage["unwatched_s"] == pytest.approx(5.0), "只算其它子的未看"
    assert coverage["balanced"] is True
    failed_row = [row for row in coverage["videos"] if row["video_id"] == "vB"][0]
    assert failed_row["status"] == "failed"
    assert failed_row["failure_reason_zh"] == "视频不可读"
    assert any("vB" in item and "视频不可读" in item for item in coverage["declarations_zh"])
    # 其它子完全不受影响
    child_a = updated.child("vA")
    assert child_a.status == "completed"
    assert child_a.coverage == parent.child("vA").coverage
    # 父级仍可列出每个子的状态（FR-078）
    assert [(child.video_id, child.status) for child in updated.children] == [
        ("vA", "completed"), ("vB", "failed")]


def test_mark_child_failed_requires_bilingual_reason_and_known_child() -> None:
    parent = make_parent([make_child("vA")])
    with pytest.raises(ms.MultisourceError, match="双语原因"):
        ms.mark_child_failed(parent, "vA", error_zh="失败", error_en="")
    with pytest.raises(ms.MultisourceError, match="没有该 video"):
        ms.mark_child_failed(parent, "nope", error_zh="失败", error_en="failed")


def test_mark_child_completed_updates_ledger() -> None:
    parent = make_parent([make_child("vA")])
    claim = {"claim_id": "a1", "claim_key": "k", "state": "confirmed",
             "statement_zh": "是", "statement_en": "yes",
             "evidence": [{"kind": "frame", "ref": "frame_0001"}],
             "t_start": 0.0, "t_end": 1.0}
    updated = ms.mark_child(
        parent, "vA", status="completed", claims=(claim,), cost={"tokens": 4.0},
        coverage=make_coverage(4.0))
    child = updated.child("vA")

    assert child.status == "completed"
    assert child.finished_at
    assert child.claims[0]["claim_id"] == "a1"
    assert child.cost["tokens"] == pytest.approx(4.0)
    assert child.coverage["accounted_s"] == pytest.approx(4.0)
    assert updated.status == "running", "mark_child 不改父状态"


def test_cancel_resume_roundtrip_is_deterministic() -> None:
    parent = make_parent([
        make_child("vA", status="pending"),
        make_child("vB", status="completed", covered_s=5.0),
        make_child("vC", status="failed", error_zh="读不到", error_en="unreadable"),
    ], status="running")
    cancelled = ms.cancel_parent(parent, reason_zh="用户停止", reason_en="user stop")["parent"]
    first = ms.resume_parent(cancelled)
    second = ms.resume_parent(cancelled)

    assert first["run"] == second["run"] == ["vA", "vC"]
    assert first["skipped_completed"] == second["skipped_completed"] == ["vB"]
    assert [child.status for child in first["parent"].children] == ["pending", "completed", "pending"]
    # 取消→恢复后，失败子原来的失败原因仍在审计里
    assert first["parent"].child("vC").previous_failures[0]["error_zh"] == "读不到"
