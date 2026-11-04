"""029 research R4：包内容哈希必须稳定且能感知规则数据变化。"""

from __future__ import annotations

from panoptes.packs.hash_util import canonical_json, collect_rule_files, content_hash


def test_canonical_json_is_key_order_independent():
    assert canonical_json({"b": 1, "a": 2}) == canonical_json({"a": 2, "b": 1})


def test_canonical_json_keeps_chinese_readable():
    assert "碰撞" in canonical_json({"zh": "碰撞"})


def test_same_content_same_hash():
    manifest = {"pack_id": "demo_pack", "version": "0.1.0"}
    rules = {"rules.yaml": b"a: 1\n"}
    assert content_hash(manifest, rules) == content_hash(dict(manifest), dict(rules))


def test_content_hash_ignores_its_own_field():
    manifest = {"pack_id": "demo_pack", "content_hash": "deadbeef"}
    assert content_hash(manifest) == content_hash({"pack_id": "demo_pack"})


def test_rule_change_changes_hash():
    manifest = {"pack_id": "demo_pack"}
    assert content_hash(manifest, {"rules.yaml": b"a: 1\n"}) != content_hash(
        manifest, {"rules.yaml": b"a: 2\n"}
    )


def test_file_rename_changes_hash():
    manifest = {"pack_id": "demo_pack"}
    payload = b"a: 1\n"
    assert content_hash(manifest, {"rules.yaml": payload}) != content_hash(
        manifest, {"rules2.yaml": payload}
    )


def test_collect_rule_files_skips_manifest(tmp_path):
    (tmp_path / "manifest.yaml").write_text("a: 1\n", encoding="utf-8")
    (tmp_path / "rules.yaml").write_text("b: 2\n", encoding="utf-8")
    files = collect_rule_files(tmp_path)
    assert list(files) == ["rules.yaml"]
