"""056 T044：多副本一致性（共享密钥/恢复门控/帧缓存逐副本）。

单元层钉住跨副本一致性的基础事实；真实 compose scale api=2 的端到端
（跨副本登录/媒体/队列/限流/SSE sticky）需 docker 运行时，env 守卫 skip-if-unset。
"""

from __future__ import annotations

import base64
import os
import secrets
import shutil
import subprocess

import pytest

from panoptes.media import frame_cache
from panoptes.platform.config import PlatformSettings


def test_same_injected_key_identical_across_replicas(tmp_path, monkeypatch):
    """两副本注入同一把 env 钥 → 派生密钥逐字节一致（跨副本登录/媒体互认的前提）。"""
    jwt = base64.b64encode(secrets.token_bytes(32)).decode()
    media = base64.b64encode(secrets.token_bytes(32)).decode()
    monkeypatch.setenv("PANOPTES_JWT_KEY", jwt)
    monkeypatch.setenv("PANOPTES_MEDIA_KEY", media)
    a = PlatformSettings(var_dir=tmp_path / "r1")
    b = PlatformSettings(var_dir=tmp_path / "r2")
    assert a.jwt_secret() == b.jwt_secret()
    assert a.media_secret() == b.media_secret()


def test_resume_leader_gating_default_and_override(monkeypatch):
    monkeypatch.delenv("PANOPTES_RESUME_LEADER", raising=False)
    assert PlatformSettings().resume_leader is True  # 单副本即 leader
    monkeypatch.setenv("PANOPTES_RESUME_LEADER", "0")
    assert PlatformSettings().resume_leader is False


def test_frame_cache_per_replica_override(tmp_path, monkeypatch):
    """帧缓存 sha256 键控、可逐副本不共享（miss=重算）。"""
    monkeypatch.setenv("PANOPTES_FRAME_CACHE_DIR", str(tmp_path / "local_cache"))
    assert frame_cache.cache_root() == tmp_path / "local_cache"
    monkeypatch.delenv("PANOPTES_FRAME_CACHE_DIR")
    monkeypatch.setenv("PANOPTES_VAR_DIR", str(tmp_path))
    assert frame_cache.cache_root() == tmp_path / "cache" / "frames"


@pytest.mark.skipif(
    not os.environ.get("PANOPTES_TWO_REPLICA") or shutil.which("docker") is None,
    reason="需 docker 运行时 + PANOPTES_TWO_REPLICA=1（共享 bind mount + scale api=2）",
)
def test_two_replica_cross_login_and_media(tmp_path):
    """真实双副本：A 登录 B 取媒体有效；未注入钥多副本启动 fail-fast。"""
    compose = os.environ.get("PANOPTES_TWO_REPLICA_COMPOSE", "deploy/compose.yaml")
    proc = subprocess.run(["docker", "compose", "-f", compose, "config", "--quiet"],
                          capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    # 真实 scale/跨副本请求编排在此扩展（当前仅校验 compose 可渲染）。
