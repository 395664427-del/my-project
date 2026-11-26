"""OBS/RDS 集成（056 T022；未配置时 skip，不伪造）。
OBS/RDS integration (056 T022; skip when unconfigured — never fake success).

镜像 tests/integration/test_pg_storage.py 范式：integration_s3 / integration_pg marker +
skip-if-unset env 守卫。同一套 S3 测试经 env 即可对 MinIO（path-style=1）或华为 OBS
（path-style=0、secure=1）运行——零代码改动（research R10a）。
Mirrors the test_pg_storage.py paradigm. The same S3 tests run against MinIO (path-style=1)
or Huawei OBS (path-style=0, secure=1) purely via env — zero code changes (R10a).

S3 env: PANOPTES_TEST_S3_ENDPOINT / _ACCESS_KEY / _SECRET_KEY（必填）,
        _BUCKET（默认 panoptes-test，OBS 必须预创建）, _REGION, _SECURE, _PATH_STYLE
PG env: PANOPTES_TEST_PG_URL（RDS 契约项带 ?sslmode=require）

诚实边界 / Honest boundary: 真实华为环境演练属 T029（BLOCKED）；本文件在无环境时全部 skip。
Real Huawei rehearsal is T029 (BLOCKED); without env everything here skips.
凭证纪律 / Credential discipline: 证据输出只含主机名/版本/行为，绝不打印 AK/SK/口令/完整 URL。
Evidence output carries hostnames/versions/behavior only — never keys, passwords or full URLs.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
import urllib.parse
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.platform.db import Database  # noqa: E402
from panoptes.platform.storage import S3Storage  # noqa: E402

pytestmark = pytest.mark.integration

_SCOPE = ("t_obs", "u_obs")


def _s3_from_env() -> S3Storage | None:
    endpoint = os.environ.get("PANOPTES_TEST_S3_ENDPOINT", "")
    access = os.environ.get("PANOPTES_TEST_S3_ACCESS_KEY", "")
    secret = os.environ.get("PANOPTES_TEST_S3_SECRET_KEY", "")
    if not (endpoint and access and secret):
        return None
    secure_env = os.environ.get("PANOPTES_TEST_S3_SECURE", "")
    secure = secure_env == "1" if secure_env else endpoint.startswith("https://")
    return S3Storage(
        endpoint=endpoint,
        bucket=os.environ.get("PANOPTES_TEST_S3_BUCKET", "panoptes-test"),
        access_key=access,
        secret_key=secret,
        region=os.environ.get("PANOPTES_TEST_S3_REGION", "us-east-1"),
        secure=secure,
        path_style=os.environ.get("PANOPTES_TEST_S3_PATH_STYLE", "1") == "1",
    )


def _s3_or_skip() -> S3Storage:
    s = _s3_from_env()
    if s is None:
        pytest.skip("S3 测试环境变量未设置 / PANOPTES_TEST_S3_ENDPOINT/_ACCESS_KEY/_SECRET_KEY not set")
    return s


def _pg_url_or_skip() -> str:
    url = os.environ.get("PANOPTES_TEST_PG_URL", "")
    if not url:
        pytest.skip("PANOPTES_TEST_PG_URL 未设置 / not set")
    return url


def _unique_key(prefix: str) -> str:
    return f"tasks/{_SCOPE[0]}/{_SCOPE[1]}/{prefix}_{os.getpid()}_{int(time.time())}.bin"


@pytest.mark.integration_s3
def test_obs_bucket_precreated():
    """桶必须预创建：head_bucket 直接成功，不依赖 create_bucket。
    The bucket must be pre-created: head_bucket succeeds without create_bucket.
    ensure_bucket 的 create_bucket 无 LocationConstraint，OBS 自动建桶会落错区域（R10a）。
    """
    s = _s3_or_skip()
    try:
        s.client.head_bucket(Bucket=s.bucket)
    except Exception as exc:  # noqa: BLE001 - 配置错误要给出可读失败，不是裸异常
        pytest.fail(
            f"桶必须预创建 / bucket must be pre-created: {s.bucket} ({type(exc).__name__}). "
            "ensure_bucket 不带 LocationConstraint，OBS 自动建桶会落错区域 / "
            "auto-create without LocationConstraint lands in the wrong region."
        )
    print("OBS_BUCKET_EVIDENCE " + json.dumps({
        "bucket": s.bucket, "region": s.region,
        "endpoint_host": urllib.parse.urlsplit(s.endpoint).hostname,
        "path_style": s.path_style, "secure": s.secure, "precreated": True,
    }, ensure_ascii=False))


@pytest.mark.integration_s3
def test_obs_put_head_range_delete():
    """小对象 put/head/Range/delete；sha256 本地计算，不信任 ETag。
    Small-object lifecycle; sha256 computed locally, ETag untrusted."""
    s = _s3_or_skip()
    key = _unique_key("small")
    data = b"0123456789"
    info = s.put(key, data, scope=_SCOPE)
    assert info["size_bytes"] == 10
    assert info["sha256"] == hashlib.sha256(data).hexdigest()
    assert s.head(key, scope=_SCOPE)["size_bytes"] == 10
    assert b"".join(s.open_range(key, 2, 5, scope=_SCOPE)) == b"2345"
    assert b"".join(s.open_range(key, scope=_SCOPE)) == data
    assert s.delete(key, scope=_SCOPE) is True
    assert s.head(key, scope=_SCOPE) is None


@pytest.mark.integration_s3
def test_obs_checksum_behavior_record():
    """记录 boto3/botocore 校验和行为（U2）：默认 CRC32 若被拒，回退
    AWS_REQUEST_CHECKSUM_CALCULATION=when_required 重试并如实记录 fallback_used。
    Records checksum behavior (U2): if default CRC32 is rejected, retry with the
    when_required fallback and record fallback_used honestly."""
    s = _s3_or_skip()
    try:
        import botocore
        botocore_version = botocore.__version__
    except ImportError:
        botocore_version = "unknown"
    key = _unique_key("checksum")
    data = b"checksum-probe" * 64
    original = os.environ.get("AWS_REQUEST_CHECKSUM_CALCULATION")
    fallback_used = False
    try:
        try:
            info = s.put(key, data, scope=_SCOPE)
        except Exception as exc:  # noqa: BLE001 - 只识别校验和类拒绝，其它错误原样抛出
            text = f"{type(exc).__name__}: {exc}".lower()
            if not any(t in text for t in ("checksum", "x-amz-checksum", "invalidrequest", "notimplemented")):
                raise
            os.environ["AWS_REQUEST_CHECKSUM_CALCULATION"] = "when_required"
            s = _s3_from_env()  # 新实例 = 新 client，读取更新后的 env / fresh client picks up env
            fallback_used = True
            info = s.put(key, data, scope=_SCOPE)
        assert info["sha256"] == hashlib.sha256(data).hexdigest()
        print("OBS_CHECKSUM_EVIDENCE " + json.dumps({
            "botocore_version": botocore_version,
            "endpoint_host": urllib.parse.urlsplit(s.endpoint).hostname,
            "path_style": s.path_style, "secure": s.secure,
            "request_checksum_env": os.environ.get("AWS_REQUEST_CHECKSUM_CALCULATION", "<unset>"),
            "fallback_when_required_used": fallback_used,
            "put_ok": True,
        }, ensure_ascii=False))
    finally:
        if original is None:
            os.environ.pop("AWS_REQUEST_CHECKSUM_CALCULATION", None)
        else:
            os.environ["AWS_REQUEST_CHECKSUM_CALCULATION"] = original
        try:
            s.delete(key, scope=_SCOPE)
        except Exception:  # noqa: BLE001 - 清理失败不掩盖主断言
            pass


@pytest.mark.integration_s3
def test_obs_multipart_and_range(tmp_path):
    """9MiB（> boto3 默认 8MB 分片阈值）走 upload_file multipart；中段/尾部 Range 与本地字节一致。
    9MiB (> boto3 default 8MB threshold) goes through upload_file multipart; mid/tail Range
    reads must match local bytes."""
    s = _s3_or_skip()
    size = 9 * 1024 * 1024
    block = bytes(range(256)) * 4  # 1KiB 确定性图案 / deterministic 1KiB pattern
    payload = (block * (size // len(block) + 1))[:size]
    f = tmp_path / "multipart.bin"
    f.write_bytes(payload)
    key = _unique_key("multipart")
    try:
        info = s.put(key, f, scope=_SCOPE)  # Path → upload_file（multipart）
        assert info["size_bytes"] == size
        assert info["sha256"] == hashlib.sha256(payload).hexdigest()
        assert s.head(key, scope=_SCOPE)["size_bytes"] == size
        mid = 4 * 1024 * 1024
        got = b"".join(s.open_range(key, mid, mid + 1023, scope=_SCOPE))
        assert got == payload[mid:mid + 1024]
        tail = b"".join(s.open_range(key, size - 100, None, scope=_SCOPE))
        assert tail == payload[-100:]
    finally:
        try:
            s.delete(key, scope=_SCOPE)
        except Exception:  # noqa: BLE001
            pass


@pytest.mark.integration_pg
def test_rds_sslmode_require_connect():
    """RDS 契约：sslmode=require URL 连接成功且连接确实走 SSL。
    verify-full + RDS CA 未实测（U3）——证据里如实标 verify_full_tested=False。
    RDS contract: sslmode=require connects and the connection is actually SSL.
    verify-full + RDS CA is unverified (U3) — evidence says verify_full_tested=False."""
    url = _pg_url_or_skip()
    if "sslmode=require" not in url:
        pytest.skip("URL 未带 sslmode=require（RDS TLS 契约项）/ URL lacks sslmode=require (RDS TLS contract)")
    db = Database(url)  # migrate=True：连接即跑迁移 / connecting also runs migrations
    assert db.dialect == "postgresql"
    row = db.one("SELECT ssl FROM pg_stat_ssl WHERE pid = pg_backend_pid()")
    assert row and row["ssl"] is True
    ver = db.one("SHOW server_version")
    print("RDS_SSL_EVIDENCE " + json.dumps({
        "ssl": True, "sslmode": "require",
        "server_version": (ver or {}).get("server_version", ""),
        "verify_full_tested": False,
    }, ensure_ascii=False))


@pytest.mark.integration_pg
def test_rds_migrations_queue_lease_heartbeat():
    """RDS 迁移 + 队列租约（互斥/fencing/过期重排）+ worker 心跳新鲜度
    （compose worker healthcheck 复用同一 health.py 机制）。
    RDS migrations + queue leases (exclusivity/fencing/expiry) + heartbeat freshness
    (the compose worker healthcheck reuses this same health.py mechanism)."""
    url = _pg_url_or_skip()
    from panoptes.platform import health, repo

    db = Database(url)
    assert db.dialect == "postgresql" and db.schema["to"] >= 2
    suffix = f"{os.getpid()}_{int(time.time())}"
    tenant = repo.create_tenant(db, "obs_rds 集成")
    # 测试夹具口令，非真实凭证 / test-fixture password, not a real credential
    user = repo.create_user(db, tenant_id=tenant["id"], username=f"obsrds_{suffix}",
                            password="Passw0rd-123")
    video = repo.create_video(db, tenant_id=tenant["id"], user_id=user["id"], name="a.mp4",
                              rel_path="uploads/a.mp4", size_bytes=1, probe={})

    def mk_task() -> dict:
        return repo.create_task(db, tenant_id=tenant["id"], user_id=user["id"], video_id=video["id"],
                                mode="scan", concern="", pack="traffic", strictness="normal",
                                lang="zh", model_source="none", model_label="", model_fast="",
                                model_strong="")

    wa, wb, wc = f"wA_{suffix}", f"wB_{suffix}", f"wC_{suffix}"
    t1 = mk_task()
    claimed = repo.claim_next_task(db, worker_id=wa, lease_seconds=60)
    assert claimed and claimed["id"] == t1["id"]
    # 唯一 queued 任务已被租约持有：第二个 worker 领不到 / second worker gets nothing
    assert repo.claim_next_task(db, worker_id=wb, lease_seconds=60) is None
    # fencing：非租约持有者不得写终态 / non-owner cannot write terminal state
    assert repo.finish_task_if_owner(db, t1["id"], wb, status="succeeded", ended_at="now") is False
    assert repo.finish_task_if_owner(db, t1["id"], wa, status="succeeded", ended_at="now") is True

    # 过期租约重排 + 幽灵运行拒绝 / expired lease requeues; ghost finish rejected
    t2 = mk_task()
    expired = repo.claim_next_task(db, worker_id=wc, lease_seconds=-60)
    assert expired and expired["id"] == t2["id"]
    released = repo.release_expired_leases(db)
    assert t2["id"] in released["requeued"]
    assert repo.finish_task_if_owner(db, t2["id"], wc, status="succeeded", ended_at="now") is False

    # 心跳新鲜度：与 compose worker healthcheck 同一机制 / same mechanism as the healthcheck
    repo.upsert_worker_heartbeat(db, worker_id=f"hb_{suffix}",
                                 meta={"workers": 1, "pid": os.getpid()})
    beat = repo.latest_worker_heartbeat(db, "worker")
    assert beat and health.is_fresh(beat)
    assert health.is_fresh({"heartbeat_at": "2000-01-01T00:00:00+00:00"}) is False
    assert health.is_fresh(None) is False
