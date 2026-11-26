"""模型清单：哈希、许可白名单、缺失降级。"""

from __future__ import annotations

import hashlib

import yaml

from panoptes.perception import manifest as manifest_mod
from panoptes.perception.types import ModelStatus


def _entry(path: str, sha: str = "", license: str = "Apache-2.0") -> dict:
    return {
        "model_id": "m1",
        "version": "1.0.0",
        "task": "detection",
        "path": path,
        "sha256": sha,
        "license": license,
        "source": "unit-test",
        "input_size": [640, 640],
        "class_map": {"0": "person"},
        "status": "missing",
    }


def _write_manifest(tmp_path, entries):
    p = tmp_path / "manifest.yaml"
    p.write_text(yaml.safe_dump({"schema_version": "1.0", "models": entries}), encoding="utf-8")
    return p


def test_missing_weight_reports_missing_not_available(tmp_path, monkeypatch):
    monkeypatch.setattr(manifest_mod, "repo_root", lambda: tmp_path)
    p = _write_manifest(tmp_path, [_entry("var/models/nope.onnx")])
    m = manifest_mod.load_manifest(p)
    assert m.models[0].status is ModelStatus.MISSING
    assert "权重缺失" in m.models[0].notes[0]
    assert "/" not in m.models[0].notes[0].split("：", 1)[-1] or m.models[0].notes[0].endswith(
        "var/models/nope.onnx"
    )


def test_hash_mismatch_blocks_model(tmp_path, monkeypatch):
    monkeypatch.setattr(manifest_mod, "repo_root", lambda: tmp_path)
    weight = tmp_path / "var" / "models" / "w.onnx"
    weight.parent.mkdir(parents=True)
    weight.write_bytes(b"abc")
    good = hashlib.sha256(b"abc").hexdigest()
    p = _write_manifest(tmp_path, [_entry("var/models/w.onnx", sha=good)])
    m = manifest_mod.load_manifest(p)
    assert m.models[0].status is ModelStatus.AVAILABLE
    p2 = _write_manifest(tmp_path, [_entry("var/models/w.onnx", sha="0" * 64)])
    m2 = manifest_mod.load_manifest(p2)
    assert m2.models[0].status is ModelStatus.HASH_MISMATCH


def test_agpl_license_blocked_even_if_weight_exists(tmp_path, monkeypatch):
    monkeypatch.setattr(manifest_mod, "repo_root", lambda: tmp_path)
    weight = tmp_path / "var" / "models" / "y.onnx"
    weight.parent.mkdir(parents=True)
    weight.write_bytes(b"x")
    p = _write_manifest(tmp_path, [_entry("var/models/y.onnx", license="AGPL-3.0")])
    m = manifest_mod.load_manifest(p)
    assert m.models[0].status is ModelStatus.LICENSE_BLOCKED
    assert manifest_mod.find_available(m) is None


def test_empty_manifest_is_not_an_exception(tmp_path):
    m = manifest_mod.load_manifest(tmp_path / "absent.yaml")
    assert m.models == []
