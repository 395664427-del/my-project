"""备份密钥加密：生产不再把 secret.key / jwt.key / media.key 明文放进备份目录。"""

from __future__ import annotations

from pathlib import Path

import pytest
from cryptography.fernet import InvalidToken

from panoptes.platform import vault
from panoptes.platform.config import PlatformSettings


def test_key_backup_roundtrip(tmp_path: Path):
    src = tmp_path / "secret.key"
    src.write_bytes(b"super-secret-key-material" * 2)
    enc = tmp_path / "secret.key.enc"

    vault._encrypt_key_file(src, enc, "correct horse battery staple")

    assert b"super-secret-key-material" not in enc.read_bytes()
    assert enc.read_text(encoding="ascii").startswith("PANOPTES-BACKUP-V1\n")
    assert vault.decrypt_key_file(enc, "correct horse battery staple") == src.read_bytes()


def test_wrong_passphrase_fails(tmp_path: Path):
    src = tmp_path / "jwt.key"
    src.write_bytes(b"jwt-key")
    enc = tmp_path / "jwt.key.enc"
    vault._encrypt_key_file(src, enc, "right")

    with pytest.raises(InvalidToken):
        vault.decrypt_key_file(enc, "wrong")


def test_production_backup_requires_passphrase(tmp_path: Path):
    settings = PlatformSettings(var_dir=tmp_path / "var", environment="production")
    with pytest.raises(OSError, match="PANOPTES_BACKUP_PASSPHRASE"):
        vault.backup(settings, db=None, box=None, passphrase="")
