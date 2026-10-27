"""011 单元：离线包构建、签名与敏感路径拒绝。"""

from __future__ import annotations

import json
import tarfile
from pathlib import Path

from scripts.build_offline_bundle import build, verify


def test_signed_bundle_roundtrip_and_sensitive_paths_excluded(tmp_path) -> None:
    source = tmp_path / "payload"
    source.mkdir()
    (source / "pack.yaml").write_text("pack_id: traffic\n", encoding="utf-8")
    (source / ".env").write_text("SECRET=1\n", encoding="utf-8")
    (source / "var").mkdir()
    (source / "var" / "secret.key").write_text("k", encoding="utf-8")
    key = tmp_path / "signing.key"
    key.write_bytes(b"test-signing-key")
    out = tmp_path / "bundle.tar.gz"
    result = build([str(source)], str(out), signing_key=key.read_bytes())
    assert result["signed"] is True
    assert result["files"] == 1
    with tarfile.open(out) as archive:
        names = set(archive.getnames())
        manifest = json.loads(archive.extractfile("manifest.json").read())
    assert "payload/pack.yaml" in names
    assert "payload/.env" not in names
    assert not any("secret.key" in name for name in names)
    assert manifest["files"][0]["sha256"]
    check = verify(str(out), signing_key=key.read_bytes())
    assert check["ok"] is True, check


def test_wrong_signing_key_is_rejected(tmp_path) -> None:
    source = tmp_path / "payload"
    source.mkdir()
    (source / "a.txt").write_text("a", encoding="utf-8")
    out = tmp_path / "bundle.tar.gz"
    build([str(source)], str(out), signing_key=b"key-one")
    check = verify(str(out), signing_key=b"key-two")
    assert check["ok"] is False
    assert "signature mismatch" in check["errors"]


def test_unsigned_bundle_is_not_accepted_as_signed(tmp_path) -> None:
    source = tmp_path / "payload"
    source.mkdir()
    (source / "a.txt").write_text("a", encoding="utf-8")
    out = tmp_path / "bundle.tar.gz"
    build([str(source)], str(out), signing_key=None)
    check = verify(str(out), signing_key=b"any")
    assert check["ok"] is False
    assert "archive is unsigned" in check["errors"]
