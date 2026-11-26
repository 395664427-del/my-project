"""011 集成：边缘同步不覆盖冲突，保留双方证据并受租户隔离。"""

from __future__ import annotations

import pytest

from fixtures.agent import observation
from panoptes.platform import edge
from panoptes.platform.db import Database

pytestmark = pytest.mark.integration


def _payload(summary_zh: str, observation_id: str = "obs_edge0001") -> dict:
    obs = observation(obs_id=observation_id, tenant_id="edge_t", user_id="edge_u",
                      zh=summary_zh, en="edge frame")
    return obs.model_dump(mode="json", exclude_none=True)


def test_duplicate_batch_is_idempotent(tmp_path) -> None:
    db = Database(tmp_path / "edge.db")
    first = edge.merge_batch(db, tenant_id="t1", user_id="u1",
                             observations=[_payload("边缘观察 A")])
    assert first["accepted"] == 1
    second = edge.merge_batch(db, tenant_id="t1", user_id="u1",
                              observations=[_payload("边缘观察 A")])
    assert second["accepted"] == 0
    assert second["duplicates"] == 1
    rows = db.query("SELECT observation_id FROM observations WHERE tenant_id = ?", ("t1",))
    assert len(rows) == 1


def test_conflict_preserves_both_observations(tmp_path) -> None:
    db = Database(tmp_path / "edge2.db")
    edge.merge_batch(db, tenant_id="t1", user_id="u1",
                     observations=[_payload("边缘观察 A")])
    conflict = edge.merge_batch(db, tenant_id="t1", user_id="u1",
                                observations=[_payload("中心观察 B")])
    assert conflict["conflicts"] == 1
    assert conflict["conflict_observations"][0]["preserved_as"].startswith("obs_")
    rows = db.query("SELECT observation_id FROM observations WHERE tenant_id = ?", ("t1",))
    assert len(rows) == 2  # 本地 + 冲突副本，均保留
    conflicts = edge.list_conflicts(db, "t1", "u1")
    assert len(conflicts) == 1
    assert conflicts[0]["resolved"] == 0
    assert edge.list_conflicts(db, "t2", "u2") == []


def test_invalid_remote_observation_is_rejected_not_fatal(tmp_path) -> None:
    db = Database(tmp_path / "edge3.db")
    result = edge.merge_batch(db, tenant_id="t1", user_id="u1", observations=[
        {"observation_id": "obs_bad", "tenant_id": "x", "user_id": "y"},
    ])
    assert result["accepted"] == 0
    assert result["rejected"][0]["reason"] == "invalid_observation"


def test_offline_batch_is_queued_then_synced(tmp_path) -> None:
    db = Database(tmp_path / "edge4.db")
    queued = edge.enqueue_offline(db, tenant_id="t1", user_id="u1",
                                  observations=[_payload("离线观察 A")])
    assert queued["status"] == "pending"
    assert edge.outbox_status(db, "t1", "u1")["pending"] == 1
    # 未同步前中心还没有证据
    assert not db.query("SELECT observation_id FROM observations WHERE tenant_id = ?", ("t1",))
    result = edge.sync_pending(db, tenant_id="t1", user_id="u1")
    assert result["synced"] == 1
    assert result["pending"] == 0
    assert db.query("SELECT observation_id FROM observations WHERE tenant_id = ?", ("t1",))


def test_sync_preserves_conflict_and_tenant_scope(tmp_path) -> None:
    db = Database(tmp_path / "edge5.db")
    edge.enqueue_offline(db, tenant_id="t1", user_id="u1",
                         observations=[_payload("离线观察 A")])
    edge.sync_pending(db, tenant_id="t1", user_id="u1")
    edge.enqueue_offline(db, tenant_id="t1", user_id="u1",
                         observations=[_payload("中心观察 B")])
    result = edge.sync_pending(db, tenant_id="t1", user_id="u1")
    assert result["synced"] == 1
    assert result["results"][0]["result"]["conflicts"] == 1
    assert edge.outbox_status(db, "t2", "u2")["pending"] == 0
