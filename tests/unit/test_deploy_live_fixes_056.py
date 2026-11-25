"""056 T028/T048 实跑修复回归（2026-11-25，干净 Docker 全栈首跑抓出的三个部署 bug）。

1. PG INTEGER 32 位：users.storage_quota_bytes 默认 20GiB 溢出 → 必须 BIGINT（双方言）。
2. redis-alpine 入口 root 下 setpriv 降权需要 CAP_SETUID；cap_drop ALL 抽掉它 →
   崩溃循环。修复=直接以 redis 用户（999:1000）启动，保留 cap_drop ALL/read_only。
3. 镜像漏 COPY specs/（.dockerignore 排除）→ 运行时读契约 schema FileNotFoundError 500。
"""

from __future__ import annotations

from pathlib import Path

import yaml

from panoptes.platform import migrations

ROOT = Path(__file__).resolve().parents[2]


def test_quota_column_bigint_for_pg_32bit_overflow():
    assert migrations.DEFAULT_STORAGE_QUOTA_BYTES > 2**31 - 1  # 20GiB 超 int32
    ddl = next(d for t, c, d in migrations.V36_COLUMNS
               if t == "users" and c == "storage_quota_bytes")
    assert ddl.startswith("BIGINT"), "PG INTEGER 是 32 位，20GiB 默认值会 NumericValueOutOfRange"


def test_redis_nonroot_keeps_cap_drop_all():
    compose = yaml.safe_load((ROOT / "deploy" / "compose.yaml").read_text())
    redis = compose["services"]["redis"]
    assert str(redis.get("user")) == "999:1000", "root+cap_drop ALL 会让 setpriv 降权 EPERM"
    assert redis.get("cap_drop") == ["ALL"]
    assert redis.get("read_only") is True


def test_image_ships_runtime_contract_schemas():
    dockerfile = (ROOT / "deploy" / "Dockerfile").read_text()
    assert "COPY specs ./specs" in dockerfile
    ignore = (ROOT / ".dockerignore").read_text().splitlines()
    assert "specs" not in [ln.strip() for ln in ignore], "specs 契约是运行时依赖，不得排除"
    # 运行时真实引用的 schema 必须在仓库里（REPO_ROOT/specs/...）
    for rel in (
        "specs/041-run-trace-single-source/contracts/trace-event.schema.json",
        "specs/043-unified-investigation-session/contracts/tool-invocation.schema.json",
        "specs/043-unified-investigation-session/contracts/evaluation-case.schema.json",
    ):
        assert (ROOT / rel).is_file(), rel


def test_trace_schema_path_resolves_from_source_tree():
    from panoptes.agent import run_events
    assert run_events._TRACE_SCHEMA_PATH.is_file()


def test_image_ships_deployment_profiles():
    dockerfile = (ROOT / "deploy" / "Dockerfile").read_text()
    assert "COPY deploy/profiles ./deploy/profiles" in dockerfile
    assert (ROOT / "deploy" / "profiles" / "on_prem.yml").is_file()


def test_profiles_active_degrades_when_dir_missing(tmp_path):
    from panoptes.platform import profiles

    class _S:
        repo_root = tmp_path
        deployment_profile = "cloud"

    out = profiles.active(_S())
    assert out["degraded"] is True
    assert "profile_not_found" in out["degraded_reason"]


def test_compose_sdk_log_tmpfs_on_api_and_worker():
    compose = yaml.safe_load((ROOT / "deploy" / "compose.yaml").read_text())
    for svc in ("api", "worker"):
        tmpfs = compose["services"][svc].get("tmpfs") or []
        assert any(str(t).startswith("/app/logs") for t in tmpfs), svc
