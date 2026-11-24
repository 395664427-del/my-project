"""056 T005：三钥 env/*_KEY_FILE 注入契约（R8）。

钉住六点：
1. 优先级 env > *_KEY_FILE > 预存文件/自动生成；
2. jwt/media = base64(32B)，secret = raw Fernet key（编码不同，不可混用）；
3. env/key_file 命中即物化到 var/*.key（0600），保持 vault 成对还原口径；
4. 生产 AND PANOPTES_REPLICAS>1 ⇒ 三钥必须注入/预存，禁自动生成（fail-fast）；
5. 日志只记来源（env/key_file/file），绝不记密钥值；
6. 单副本开发自动生成保留（不破坏升级路径）。
"""

from __future__ import annotations

import base64
import secrets
import stat

import pytest
from cryptography.fernet import Fernet

from panoptes.platform import config as config_mod
from panoptes.platform.config import PlatformSettings, key_source
from panoptes.platform.secrets import SecretBox, SecretBoxError, secret_key_source

_KEY_ENVS = (
    "PANOPTES_JWT_KEY", "PANOPTES_JWT_KEY_FILE",
    "PANOPTES_MEDIA_KEY", "PANOPTES_MEDIA_KEY_FILE",
    "PANOPTES_SECRET_KEY", "PANOPTES_SECRET_KEY_FILE",
)


@pytest.fixture()
def clean_env(monkeypatch):
    for name in _KEY_ENVS:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def _b64_32() -> str:
    return base64.b64encode(secrets.token_bytes(32)).decode("ascii")


def test_jwt_env_injection_materializes_0600(tmp_path, clean_env):
    clean_env.setenv("PANOPTES_JWT_KEY", _b64_32())
    s = PlatformSettings(var_dir=tmp_path)
    raw = s.jwt_secret()
    assert len(raw) == 32
    # 物化到 var/jwt.key：base64 文本、0600，且与注入值一致
    assert s.jwt_key_path.exists()
    assert stat.S_IMODE(s.jwt_key_path.stat().st_mode) == 0o600
    assert base64.b64decode(s.jwt_key_path.read_text().strip()) == raw


def test_media_env_injection_and_secret_fernet_encoding(tmp_path, clean_env):
    clean_env.setenv("PANOPTES_MEDIA_KEY", _b64_32())
    fernet_key = Fernet.generate_key().decode("ascii")
    clean_env.setenv("PANOPTES_SECRET_KEY", fernet_key)
    s = PlatformSettings(var_dir=tmp_path)
    assert len(s.media_secret()) == 32
    box = SecretBox(s.secret_key_path)
    token = box.encrypt("hello")
    assert box.decrypt(token) == "hello"
    # secret.key 是 raw Fernet 字节（非 base64 文本），与 jwt/media 编码不同
    assert s.secret_key_path.read_bytes().strip() == fernet_key.encode("ascii")
    assert stat.S_IMODE(s.secret_key_path.stat().st_mode) == 0o600


def test_priority_env_over_keyfile_over_file(tmp_path, clean_env):
    # 预存文件一把钥
    s = PlatformSettings(var_dir=tmp_path)
    file_raw = s.jwt_secret()  # 自动生成落盘
    # key_file 另一把
    kf = tmp_path / "mounted_jwt.key"
    kf_raw = secrets.token_bytes(32)
    kf.write_text(base64.b64encode(kf_raw).decode("ascii"))
    clean_env.setenv("PANOPTES_JWT_KEY_FILE", str(kf))
    assert s.jwt_secret() == kf_raw  # key_file 覆盖预存文件
    # env 再一把 → 最高优先
    env_raw = secrets.token_bytes(32)
    clean_env.setenv("PANOPTES_JWT_KEY", base64.b64encode(env_raw).decode("ascii"))
    assert s.jwt_secret() == env_raw
    assert s.jwt_secret() != file_raw


def test_key_source_reports_without_generating(tmp_path, clean_env):
    s = PlatformSettings(var_dir=tmp_path)
    assert key_source(s.jwt_key_path, "PANOPTES_JWT_KEY", "PANOPTES_JWT_KEY_FILE") is None
    assert not s.jwt_key_path.exists()  # 只读来源，绝不生成
    clean_env.setenv("PANOPTES_JWT_KEY", _b64_32())
    assert key_source(s.jwt_key_path, "PANOPTES_JWT_KEY", "PANOPTES_JWT_KEY_FILE") == "env"
    clean_env.delenv("PANOPTES_JWT_KEY")
    s.jwt_secret()  # 落盘
    assert key_source(s.jwt_key_path, "PANOPTES_JWT_KEY", "PANOPTES_JWT_KEY_FILE") == "file"
    assert secret_key_source(s.secret_key_path) is None
    clean_env.setenv("PANOPTES_SECRET_KEY", Fernet.generate_key().decode())
    assert secret_key_source(s.secret_key_path) == "env"


def test_invalid_env_value_fails_honestly_not_silent_gen(tmp_path, clean_env):
    s = PlatformSettings(var_dir=tmp_path)
    clean_env.setenv("PANOPTES_JWT_KEY", base64.b64encode(b"too-short").decode())
    with pytest.raises(ValueError):
        s.jwt_secret()
    clean_env.setenv("PANOPTES_SECRET_KEY", "not-a-fernet-key")
    with pytest.raises(SecretBoxError):
        SecretBox(s.secret_key_path).encrypt("x")


def test_single_replica_dev_autogen_preserved(tmp_path, clean_env):
    s = PlatformSettings(var_dir=tmp_path)  # development 默认
    assert len(s.jwt_secret()) == 32
    assert len(s.media_secret()) == 32
    assert s.jwt_key_path.exists() and s.media_key_path.exists()
    assert SecretBox(s.secret_key_path).available()


def test_multi_replica_production_forbids_autogen(tmp_path, clean_env):
    from panoptes.platform.app import create_app
    clean_env.setenv("PANOPTES_ADMIN_PASSWORD", "RbqgUgqj975&")
    s = PlatformSettings(var_dir=tmp_path, environment="production", replicas=2)
    with pytest.raises(RuntimeError, match="auto-generation forbidden"):
        create_app(s)


def test_multi_replica_production_all_keys_injected_no_key_problem(tmp_path, clean_env):
    clean_env.setenv("PANOPTES_JWT_KEY", _b64_32())
    clean_env.setenv("PANOPTES_MEDIA_KEY", _b64_32())
    clean_env.setenv("PANOPTES_SECRET_KEY", Fernet.generate_key().decode())
    s = PlatformSettings(var_dir=tmp_path, environment="production", replicas=2)
    assert key_source(s.jwt_key_path, "PANOPTES_JWT_KEY", "PANOPTES_JWT_KEY_FILE") == "env"
    assert key_source(s.media_key_path, "PANOPTES_MEDIA_KEY", "PANOPTES_MEDIA_KEY_FILE") == "env"
    assert secret_key_source(s.secret_key_path) == "env"


def test_logs_record_source_not_value(tmp_path, clean_env, caplog):
    secret_value = _b64_32()
    clean_env.setenv("PANOPTES_JWT_KEY", secret_value)
    s = PlatformSettings(var_dir=tmp_path)
    with caplog.at_level("INFO", logger="panoptes.platform.config"):
        s.jwt_secret()
    assert any("source=env" in r.message for r in caplog.records)
    # 密钥值本身绝不出现在日志
    assert all(secret_value not in r.getMessage() for r in caplog.records)


def test_replicas_and_resume_leader_config_defaults(clean_env):
    s = PlatformSettings()
    assert s.replicas == 1 and s.resume_leader is True
    clean_env.setenv("PANOPTES_REPLICAS", "3")
    clean_env.setenv("PANOPTES_RESUME_LEADER", "0")
    s2 = PlatformSettings()
    assert s2.replicas == 3 and s2.resume_leader is False
