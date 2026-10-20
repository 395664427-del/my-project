"""幂等键与指纹去重。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.platform import idempotency, repo  # noqa: E402
from panoptes.platform.db import Database  # noqa: E402

pytestmark = pytest.mark.unit


def test_key_validation():
    assert idempotency.key_problem(None) == ""
    assert idempotency.key_problem("") == "idempotency_key_invalid"
    assert idempotency.key_problem("   ") == "idempotency_key_invalid"
    assert idempotency.key_problem("k" * 128) == ""
    assert idempotency.key_problem("k" * 129) == "idempotency_key_invalid"


def test_fingerprint_is_canonical_and_field_scoped():
    a = {"video_id": "v1", "mode": "scan", "concern": "", "pack": "traffic"}
    b = {"pack": "traffic", "concern": "", "mode": "scan", "video_id": "v1"}
    assert idempotency.fingerprint(a) == idempotency.fingerprint(b)
    assert idempotency.fingerprint(a) != idempotency.fingerprint({**a, "strictness": "strict"})


def test_remember_lookup_and_expiry(tmp_path: Path):
    db = Database(tmp_path / "t.db")
    tenant = repo.create_tenant(db, "甲")
    user = repo.create_user(db, tenant_id=tenant["id"], username="u1", password="Passw0rd-123")
    rec = idempotency.remember(db, tenant_id=tenant["id"], user_id=user["id"],
                               key="abc", request_hash="h1", task_id="task_1")
    assert rec["key"] == "abc" and rec["task_id"] == "task_1"
    assert idempotency.lookup(db, tenant_id=tenant["id"], user_id=user["id"], key="abc")
    # 过期即不再命中，且惰性删除
    with db.tx() as cur:
        cur.execute("UPDATE idempotency_keys SET expires_at = ? WHERE key = ?",
                    ("2000-01-01T00:00:00+00:00", "abc"))
    assert idempotency.lookup(db, tenant_id=tenant["id"], user_id=user["id"], key="abc") is None


def test_dedupe_only_matches_live_tasks(tmp_path: Path):
    db = Database(tmp_path / "t.db")
    tenant = repo.create_tenant(db, "甲")
    user = repo.create_user(db, tenant_id=tenant["id"], username="u1", password="Passw0rd-123")
    video = repo.create_video(db, tenant_id=tenant["id"], user_id=user["id"], name="a.mp4",
                              rel_path="uploads/a.mp4", size_bytes=1, probe={})
    task = repo.create_task(db, tenant_id=tenant["id"], user_id=user["id"], video_id=video["id"],
                            mode="scan", concern="", pack="traffic", strictness="normal",
                            lang="zh", model_source="none", model_label="", model_fast="",
                            model_strong="", dedupe_hash="h1")
    assert idempotency.find_dedupe(db, tenant_id=tenant["id"], user_id=user["id"],
                                   request_hash="h1")["id"] == task["id"]
    repo.update_task(db, task["id"], status="failed", ended_at="now", error="x")
    assert idempotency.find_dedupe(db, tenant_id=tenant["id"], user_id=user["id"],
                                   request_hash="h1") is None
