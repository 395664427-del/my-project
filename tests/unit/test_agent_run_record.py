"""011 单元：确认计划后，运行记录必须能按 task_id 反查。"""

from __future__ import annotations

import pytest

from panoptes.agent import run_record
from panoptes.platform.db import Database

pytestmark = pytest.mark.unit


def _record() -> dict:
    return run_record.build_record(
        run_id="run_link_task_0001", tenant_id="t1", user_id="u1",
        intent={"intent": "analyze", "slots": {"video_ids": ["v1"]}},
        plan={"plan_id": "plan_1", "level": "A3", "status": "awaiting_confirmation"},
        steps=[{"step_id": "l0", "use": "signal.free.l0", "status": "pending"}],
        versions={"pack": "traffic@1.0.0", "recipe": "traffic.deep_anomaly.v1@1.0.0",
                  "model": "none", "prompt": "pack-default", "capability": "registry@1"},
        conversation_id="c1",
    )


def test_patch_moves_task_id_into_the_queryable_column(tmp_path) -> None:
    db = Database(tmp_path / "run.db")
    record = run_record.write(db, _record())
    assert run_record.latest_for_task(db, "t1", "u1", "task_new") is None

    plan = {**record["plan"], "status": "running", "task_id": "task_new"}
    updated = run_record.patch(
        db, "t1", "u1", record["run_id"], plan=plan, status="running",
        task_id="task_new", conversation_id="c1")
    assert updated and updated["task_id"] == "task_new"

    # The old mutable table is a read-only legacy fallback, never a new writer target.
    assert db.one("SELECT * FROM agent_run_records WHERE run_id = ?", (record["run_id"],)) is None
    projected = run_record.get(db, "t1", "u1", record["run_id"])
    assert projected["task_id"] == "task_new"
    assert projected["status"] == "running"
    events = run_record.compat_events(db, "t1", "u1", record["run_id"])
    assert [event["type"] for event in events] == ["run_accepted", "plan_created", "plan_updated"]

    found = run_record.latest_for_task(db, "t1", "u1", "task_new")
    assert found and found["run_id"] == record["run_id"]


def test_write_over_existing_record_does_not_collide_with_identity_kwargs(tmp_path) -> None:
    """异步深推理完成路径回归：202 受理先落 queued 记录，完成时 write() 走
    “已存在 → patch”分支。record 自带 run_id/tenant_id/user_id，若不剔除就以
    **record 展开传给 patch，会撞 "multiple values for argument 'run_id'"，
    整次运行在发布答案前崩溃（2026-10-25 真实网关实测踩中）。"""
    db = Database(tmp_path / "run.db")
    first = run_record.write(db, _record())
    assert first["run_id"] == "run_link_task_0001"

    done = run_record.build_record(
        run_id="run_link_task_0001", tenant_id="t1", user_id="u1",
        intent=first["intent"],
        plan={**first["plan"], "status": "completed"},
        steps=[{"step_id": "l0", "use": "signal.free.l0", "status": "succeeded"}],
        versions=first["versions"], conversation_id="c1",
    )
    merged = run_record.write(db, done)  # 修复前在此 TypeError
    assert merged["run_id"] == "run_link_task_0001"
    assert merged["plan"]["status"] == "completed"
    # 合并结果仍带三个身份键（来自既有记录），列同步不受影响
    assert merged["tenant_id"] == "t1" and merged["user_id"] == "u1"
    seq = run_record.last_event_seq(db, "t1", "u1", done["run_id"])
    run_record.write(db, done)
    assert run_record.last_event_seq(db, "t1", "u1", done["run_id"]) == seq


def test_task_terminal_status_syncs_into_the_run_record(tmp_path) -> None:
    """任务落终态必须同步到运行记录：否则报告页永远显示"执行中"。

    2026-10-26 用户实测：统计/监测任务已经"结束 完成"，报告页的
    Agent 执行轨迹却停在 running（这两条入口没有 A3 的计划确认路径去补终态）。
    """
    db = Database(tmp_path / "run.db")
    record = _record()
    plan = {**record["plan"], "status": "running", "task_id": "task_flow",
            "steps": [{"id": "submit", "use": "stats.submit", "status": "succeeded"},
                      {"id": "await", "use": "stats.await", "status": "pending"},
                      {"id": "answer", "use": "stats.answer", "status": "pending"}]}
    run_record.write(db, record)
    run_record.patch(db, "t1", "u1", record["run_id"], plan=plan, status="running",
                     task_id="task_flow")

    assert run_record.sync_task_status(
        db, tenant_id="t1", user_id="u1", task_id="task_flow", status="succeeded") == 1
    saved = run_record.get(db, "t1", "u1", record["run_id"])
    assert saved["plan"]["status"] == "completed"
    assert [st["status"] for st in saved["plan"]["steps"]] == [
        "succeeded", "succeeded", "succeeded"]
    assert db.one("SELECT * FROM agent_run_records WHERE run_id = ?", (record["run_id"],)) is None
    assert saved["status"] == "completed"
    assert run_record.compat_events(db, "t1", "u1", record["run_id"])[-1]["type"] == "run_completed"

    # 已到终态的记录不覆盖：A3 计划路径自己写过 completed，不能倒着改回 failed
    last_seq = run_record.last_event_seq(db, "t1", "u1", record["run_id"])
    assert run_record.sync_task_status(
        db, tenant_id="t1", user_id="u1", task_id="task_flow", status="failed") == 0
    assert run_record.get(db, "t1", "u1", record["run_id"])["plan"]["status"] == "completed"
    assert run_record.last_event_seq(db, "t1", "u1", record["run_id"]) == last_seq


def test_task_failure_closes_pending_steps_as_failed(tmp_path) -> None:
    db = Database(tmp_path / "run.db")
    record = _record()
    plan = {**record["plan"], "status": "running", "task_id": "task_fail",
            "steps": [{"id": "submit", "use": "stats.submit", "status": "succeeded"},
                      {"id": "await", "use": "stats.await", "status": "pending"}]}
    run_record.write(db, record)
    run_record.patch(db, "t1", "u1", record["run_id"], plan=plan, status="running",
                     task_id="task_fail")
    run_record.sync_task_status(db, tenant_id="t1", user_id="u1",
                                task_id="task_fail", status="failed")
    saved = run_record.get(db, "t1", "u1", record["run_id"])
    assert saved["plan"]["status"] == "failed"
    assert [st["status"] for st in saved["plan"]["steps"]] == ["succeeded", "failed"]


def test_pending_runs_only_resumes_async_deep_runs(tmp_path) -> None:
    """重启恢复只认异步深推理记录：A3/统计记录有自己的执行者（P0–P6 子进程）。

    回归背景：旧查询把 A3 计划记录也一起"恢复"，拿不到问题文本 →
    "question is required" 把成功的计划记录改写成 failed（2026-10-26 实测）。
    """
    from panoptes.agent.reasoning.execution import pending_runs

    db = Database(tmp_path / "run.db")
    # 异步深推理：有 async_context、没有 task_id
    async_rec = run_record.build_record(
        run_id="run_async_0001", tenant_id="t1", user_id="u1",
        intent={"intent": "observe", "slots": {"video_ids": ["v1"]}},
        plan={"plan_id": "plan_a", "level": "A2", "status": "queued"},
        steps=[], versions={}, conversation_id="c1")
    async_rec["async_context"] = {"text": "这个视频里发生了什么？", "lang": "zh",
                                  "video_ids": ["v1"], "profile_id": "",
                                  "assistant_message_id": "m1"}
    run_record.write(db, async_rec)
    # A3 计划记录：有 task_id，由管线子进程执行，不能被"恢复"
    a3 = run_record.build_record(
        run_id="run_plan_0002", tenant_id="t1", user_id="u1",
        intent={"intent": "analyze", "slots": {"video_ids": ["v1"]}},
        plan={"plan_id": "plan_b", "level": "A3", "status": "running"},
        steps=[], versions={}, conversation_id="c1", task_id="task_a3")
    run_record.write(db, a3)

    pending = pending_runs(db)
    assert [row["run_id"] for row in pending] == ["run_async_0001"]


def test_execution_lease_is_idempotent_and_start_is_a_real_041_event(tmp_path) -> None:
    db = Database(tmp_path / "lease.db")
    record = run_record.write(db, _record())

    leased = run_record.acquire_execution_lease(
        db, "t1", "u1", record["run_id"], worker_id="worker_a", lease_ttl_s=60)
    assert leased and leased["plan"]["execution_lease"]["owner"] == "worker_a"
    first_seq = run_record.last_event_seq(db, "t1", "u1", record["run_id"])
    assert run_record.acquire_execution_lease(
        db, "t1", "u1", record["run_id"], worker_id="worker_b", lease_ttl_s=60) is None
    assert run_record.last_event_seq(db, "t1", "u1", record["run_id"]) == first_seq
    assert run_record.acquire_execution_lease(
        db, "t1", "u1", record["run_id"], worker_id="worker_a", lease_ttl_s=60)
    assert run_record.last_event_seq(db, "t1", "u1", record["run_id"]) == first_seq

    started = run_record.mark_execution_started(db, "t1", "u1", record["run_id"])
    assert started and started["event_type"] == "executed"
    assert started["payload"]["status"] == "started"
    assert started["caused_by_event_id"]
    assert run_record.mark_execution_started(db, "t1", "u1", record["run_id"])["seq"] == started["seq"]


def test_corrected_plan_gets_a_new_execution_instead_of_reusing_old_start(tmp_path) -> None:
    db = Database(tmp_path / "corrected_lease.db")
    record = run_record.write(db, _record())
    run_record.acquire_execution_lease(
        db, "t1", "u1", record["run_id"], worker_id="worker_a", lease_ttl_s=60)
    first = run_record.mark_execution_started(db, "t1", "u1", record["run_id"])

    corrected = run_record.get(db, "t1", "u1", record["run_id"])
    corrected_plan = {**corrected["plan"], "status": "queued", "plan_version": "corrected_v2"}
    corrected_plan.pop("execution_lease", None)
    run_record.patch(db, "t1", "u1", record["run_id"], plan=corrected_plan, status="queued")
    run_record.acquire_execution_lease(
        db, "t1", "u1", record["run_id"], worker_id="worker_a", lease_ttl_s=60)
    second = run_record.mark_execution_started(db, "t1", "u1", record["run_id"])

    assert second["event_id"] != first["event_id"]
    assert second["invocation_id"] != first["invocation_id"]
    assert second["caused_by_event_id"] != first["caused_by_event_id"]
    assert second["payload"]["attempt"] == 1
    assert run_record.mark_execution_started(db, "t1", "u1", record["run_id"])["seq"] == second["seq"]
