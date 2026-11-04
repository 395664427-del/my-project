"""029 US1：外部包安装契约（FR-003/004/005/019）。"""

from __future__ import annotations

import pytest

from panoptes.packs import loader
from panoptes.platform.db import Database


def write_pack(root, *, pack_id="demo_pack", extra=""):
    root.mkdir(parents=True, exist_ok=True)
    (root / "manifest.yaml").write_text(
        f"""
manifest_version: '2'
pack_id: {pack_id}
kind: execution
name: {{zh: 演示包, en: Demo pack}}
description: {{zh: 演示, en: Demo}}
version: 0.1.0
maturity: draft
uses_free_signals: true
free_signal_stages: [l0_motion]
tools: [{{name: scan, layer: measurement}}]
event_types:
  - id: collision
    name: {{zh: 碰撞, en: Collision}}
    severity: high
    guidance: {{zh: 复核接触, en: review contact}}
{extra}
""",
        encoding="utf-8",
    )
    (root / "rules.yaml").write_text("thresholds: {min_gap_px: 3}\n", encoding="utf-8")
    return root


@pytest.fixture()
def env(tmp_path):
    return Database(tmp_path / "t.db"), tmp_path / "packs"


def test_install_from_outside_directory(env, tmp_path):
    db, packs = env
    src = write_pack(tmp_path / "outside" / "demo_pack")
    result = loader.install_pack(src, tenant_id="t1", db=db, root=packs)
    assert result["ok"] and result["version"] == "0.1.0"
    assert len(result["content_hash"]) == 64
    installed = loader.list_installed(tenant_id="t1", db=db)
    assert [item["pack_id"] for item in installed] == ["demo_pack"]
    manifest = loader.load_pack("demo_pack", tenant_id="t1", db=db, root=packs)
    assert manifest.event_ids() == ["collision"]


def test_install_is_idempotent(env, tmp_path):
    db, packs = env
    src = write_pack(tmp_path / "outside" / "demo_pack")
    first = loader.install_pack(src, tenant_id="t1", db=db, root=packs)
    second = loader.install_pack(src, tenant_id="t1", db=db, root=packs)
    assert first["content_hash"] == second["content_hash"]


def test_external_entrypoint_is_rejected(env, tmp_path):
    db, packs = env
    src = write_pack(tmp_path / "outside" / "demo_pack",
                     extra="entrypoint: panoptes.scenario.packs.traffic")
    with pytest.raises(loader.PackError) as exc:
        loader.install_pack(src, tenant_id="t1", db=db, root=packs)
    assert "entrypoint" in str(exc.value)


def test_missing_capability_is_rejected(env, tmp_path):
    db, packs = env
    src = write_pack(tmp_path / "outside" / "demo_pack",
                     extra="requires_capabilities: [asr.not.configured]")
    with pytest.raises(loader.PackError) as exc:
        loader.install_pack(src, tenant_id="t1", db=db, root=packs)
    assert "asr.not.configured" in str(exc.value)


def test_tenant_isolation(env, tmp_path):
    db, packs = env
    loader.install_pack(write_pack(tmp_path / "outside" / "demo_pack"),
                        tenant_id="t1", db=db, root=packs)
    assert loader.list_installed(tenant_id="t2", db=db) == []
    with pytest.raises(loader.PackError):
        loader.load_pack("demo_pack", tenant_id="t2", db=db, root=packs)
