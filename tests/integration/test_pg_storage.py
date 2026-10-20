"""PostgreSQL + MinIO 集成（未配置时 skip）：迁移、仓储、对象 Range。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.platform.db import Database  # noqa: E402
from panoptes.platform.storage import S3Storage  # noqa: E402

pytestmark = pytest.mark.integration


@pytest.mark.integration_pg
def test_postgres_migrations_and_repo(monkeypatch):
    url = os.environ.get("PANOPTES_TEST_PG_URL", "")
    if not url:
        pytest.skip("PANOPTES_TEST_PG_URL 未设置")
    from panoptes.platform import repo

    db = Database(url)
    assert db.dialect == "postgresql" and db.schema["to"] >= 2
    tenant = repo.create_tenant(db, "pg 集成")
    user = repo.create_user(db, tenant_id=tenant["id"], username=f"pg_{os.getpid()}",
                            password="Passw0rd-123")
    video = repo.create_video(db, tenant_id=tenant["id"], user_id=user["id"], name="a.mp4",
                              rel_path="uploads/a.mp4", size_bytes=1, probe={})
    task = repo.create_task(db, tenant_id=tenant["id"], user_id=user["id"], video_id=video["id"],
                            mode="scan", concern="", pack="traffic", strictness="normal",
                            lang="zh", model_source="none", model_label="", model_fast="",
                            model_strong="")
    claimed = repo.claim_next_task(db, worker_id="pg-worker", lease_seconds=60)
    assert claimed and claimed["id"] == task["id"]
    assert repo.finish_task_if_owner(db, task["id"], "pg-worker", status="succeeded",
                                     ended_at="now")


@pytest.mark.integration_s3
def test_minio_put_range_delete():
    endpoint = os.environ.get("PANOPTES_TEST_S3_ENDPOINT", "")
    access = os.environ.get("PANOPTES_TEST_S3_ACCESS_KEY", "")
    secret = os.environ.get("PANOPTES_TEST_S3_SECRET_KEY", "")
    if not (endpoint and access and secret):
        pytest.skip("MinIO 测试环境变量未设置")
    bucket = os.environ.get("PANOPTES_TEST_S3_BUCKET", "panoptes-test")
    s = S3Storage(endpoint=endpoint, bucket=bucket, access_key=access, secret_key=secret,
                  secure=False, path_style=True)
    s.ensure_bucket()
    key = "tasks/t_s3/u_s3/task_s3/events.json"
    info = s.put(key, b"0123456789", scope=("t_s3", "u_s3"))
    assert info["size_bytes"] == 10
    assert s.head(key, scope=("t_s3", "u_s3"))["size_bytes"] == 10
    assert b"".join(s.open_range(key, 2, 5, scope=("t_s3", "u_s3"))) == b"2345"
    assert s.delete(key, scope=("t_s3", "u_s3")) is True
