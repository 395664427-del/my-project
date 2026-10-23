"""Outbox 状态机与幂等（004 US2）。"""

from __future__ import annotations

from pathlib import Path

from panoptes.platform.db import Database
from panoptes.retrieval import repo


def _db(tmp_path: Path) -> Database:
    return Database(tmp_path / "platform.db")


def test_enqueue_is_idempotent_and_claim_transitions(tmp_path: Path):
    db = _db(tmp_path)
    first = repo.enqueue_outbox(
        db, tenant_id="t_1", user_id="u_1", task_id="task_1", video_id="v_1",
        payload={"task_id": "task_1"},
    )
    second = repo.enqueue_outbox(
        db, tenant_id="t_1", user_id="u_1", task_id="task_1", video_id="v_1",
        payload={"task_id": "task_1"},
    )
    assert first == second
    rows = db.query("SELECT * FROM index_outbox WHERE task_id = 'task_1'")
    assert len(rows) == 1
    assert dict(rows[0])["status"] == "pending"

    claimed = repo.claim_outbox(db, limit=5)
    assert len(claimed) == 1
    assert claimed[0]["status"] == "pending"  # 返回的是领取前的行；数据库里已是 running
    row = db.one("SELECT * FROM index_outbox WHERE id = ?", (first,))
    assert dict(row)["status"] == "running"
    assert dict(row)["attempts"] == 1

    repo.finish_outbox(db, first, status="done")
    row = db.one("SELECT * FROM index_outbox WHERE id = ?", (first,))
    assert dict(row)["status"] == "done"

    # 重新入队必须回到 pending 并清空重试计数/错误。
    repo.enqueue_outbox(db, tenant_id="t_1", user_id="u_1", task_id="task_1",
                        video_id="v_1", payload={})
    row = db.one("SELECT * FROM index_outbox WHERE id = ?", (first,))
    assert dict(row)["status"] == "pending"
    assert dict(row)["attempts"] == 0
