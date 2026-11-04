"""029 US5：安装门禁（FR-009/010/011/028）。"""

from __future__ import annotations

import pytest

from panoptes.packs import loader
from panoptes.platform.db import Database


def write_pack(root, *, version="0.1.0", requires="", maturity="draft", baseline="",
               uses_free=True, pack_id="gate_pack"):
    root.mkdir(parents=True, exist_ok=True)
    eval_block = ""
    if baseline:
        eval_block = f"evaluation:\n  baseline: {{set: {baseline}}}\n"
    (root / "manifest.yaml").write_text(
        f"""
manifest_version: '2'
pack_id: {pack_id}
kind: execution
name: {{zh: 门禁包, en: Gate pack}}
description: {{zh: 门禁, en: Gate}}
version: {version}
maturity: {maturity}
requires_platform: '{requires}'
uses_free_signals: {str(uses_free).lower()}
free_signal_stages: [l0_motion]
tools: [{{name: scan, layer: measurement}}]
event_types:
  - id: collision
    name: {{zh: 碰撞, en: Collision}}
    severity: high
    guidance: {{zh: 复核, en: review}}
{eval_block}""",
        encoding="utf-8",
    )
    (root / "rules.yaml").write_text("thresholds: {a: 1}\n", encoding="utf-8")
    return root


@pytest.fixture()
def env(tmp_path):
    return Database(tmp_path / "t.db"), tmp_path / "packs"


def test_incompatible_platform_is_rejected(env, tmp_path):
    db, packs = env
    src = write_pack(tmp_path / "src", requires=">=9.0.0")
    with pytest.raises(loader.PackError) as exc:
        loader.install_pack(src, tenant_id="t1", db=db, root=packs)
    assert "9.0.0" in str(exc.value)


def test_undeclared_platform_warns(env, tmp_path):
    db, packs = env
    src = write_pack(tmp_path / "src")
    result = loader.install_pack(src, tenant_id="t1", db=db, root=packs)
    assert "requires_platform_undeclared" in result["warnings"]


def test_free_signal_false_warns(env, tmp_path):
    db, packs = env
    src = write_pack(tmp_path / "src", uses_free=False)
    result = loader.install_pack(src, tenant_id="t1", db=db, root=packs)
    assert "free_signal_undeclared" in result["warnings"]


def test_auto_without_baseline_is_rejected(env, tmp_path):
    db, packs = env
    src = write_pack(tmp_path / "src", maturity="auto")
    with pytest.raises(loader.PackError) as exc:
        loader.install_pack(src, tenant_id="t1", db=db, root=packs)
    assert "baseline" in str(exc.value)


def test_hash_conflict_without_version_bump(env, tmp_path):
    db, packs = env
    src = write_pack(tmp_path / "src")
    loader.install_pack(src, tenant_id="t1", db=db, root=packs)
    (src / "rules.yaml").write_text("thresholds: {a: 2}\n", encoding="utf-8")
    with pytest.raises(loader.PackError) as exc:
        loader.install_pack(src, tenant_id="t1", db=db, root=packs)
    assert "版本号" in str(exc.value)


def test_version_bump_is_accepted(env, tmp_path):
    db, packs = env
    loader.install_pack(write_pack(tmp_path / "src"), tenant_id="t1", db=db, root=packs)
    bumped = write_pack(tmp_path / "src2", version="0.2.0")
    result = loader.install_pack(bumped, tenant_id="t1", db=db, root=packs)
    assert result["version"] == "0.2.0"
