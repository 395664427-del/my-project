"""030 T062：Playbook Store 的持久化契约。

覆盖：版本写入/冲突、live 指针、租户隔离、跨租户不可见、审计哈希、
`list_flows` 聚合（不合并内置行）、V21 未迁移时的 `StoreUnavailable`。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from panoptes.agent.playbook import store
from panoptes.platform.db import Database

FLOW_ID = "demo.flow"
PACK_ID = "demo_pack"


def ir(version: str = "1.0.0", **overrides) -> dict:
    payload = {
        "schema_version": "packflow@1",
        "flow_id": FLOW_ID,
        "version": version,
        "pack_id": PACK_ID,
        "display_name": {"zh": "演示流程", "en": "Demo flow"},
        "description": {"zh": "演示", "en": "Demo"},
        "claim_ceiling": "suspected",
        "nodes": [{"id": "input", "type": "video.input"}],
    }
    payload.update(overrides)
    return payload


def save(db: Database, version: str = "1.0.0", *, tenant_id: str = "t1",
         **overrides) -> dict:
    payload = ir(version)
    return store.save_version(
        db,
        tenant_id=tenant_id,
        flow_id=payload["flow_id"],
        pack_id=payload["pack_id"],
        ir_json=payload,
        semantic_hash=overrides.pop("semantic_hash", f"hash-{version}"),
        created_by=overrides.pop("created_by", "alice"),
        **overrides,
    )


@pytest.fixture()
def db(tmp_path: Path) -> Database:
    return Database(tmp_path / "store.db")


# ---------------------------------------------------------------------------
# 就绪探测
# ---------------------------------------------------------------------------


def test_available_true_after_migration(db: Database):
    assert store.available(db) is True
    tables = {
        str(dict(row)["name"])
        for row in db.query("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    assert set(store.SCHEMA_TABLES) <= tables


def test_available_false_before_v21_and_functions_raise_store_unavailable(tmp_path: Path):
    raw = Database(tmp_path / "unmigrated.db", migrate=False)
    assert store.available(raw) is False
    with pytest.raises(store.StoreUnavailable) as exc:
        store.list_versions(raw, "t1", FLOW_ID)
    assert exc.value.code == "db_unavailable"
    with pytest.raises(store.StoreUnavailable):
        store.save_version(raw, tenant_id="t1", flow_id=FLOW_ID, pack_id=PACK_ID,
                           ir_json=ir(), semantic_hash="h")


# ---------------------------------------------------------------------------
# 版本
# ---------------------------------------------------------------------------


def test_save_version_roundtrip(db: Database):
    saved = save(db)
    assert saved["tenant_id"] == "t1"
    assert saved["flow_id"] == FLOW_ID
    assert saved["version"] == "1.0.0"
    assert saved["status"] == "draft"
    assert saved["maturity"] == "draft"
    assert saved["claim_ceiling"] == "suspected"
    assert saved["semantic_hash"] == "hash-1.0.0"
    assert saved["ir"]["flow_id"] == FLOW_ID          # ir 已解析
    assert json.loads(saved["ir_json"])["version"] == "1.0.0"  # 原始串同时保留
    assert saved["changelog"] == {}
    assert saved["published_at"] is None

    fetched = store.get_version(db, "t1", FLOW_ID, "1.0.0")
    assert fetched is not None
    assert fetched["id"] == saved["id"]
    assert fetched["ir"] == saved["ir"]

    listed = store.list_versions(db, "t1", FLOW_ID)
    assert [item["version"] for item in listed] == ["1.0.0"]
    assert "ir_json" not in listed[0]  # 列表不搬整份 IR


def test_save_version_conflict_is_rolled_back(db: Database):
    first = save(db)
    with pytest.raises(store.StoreConflict) as exc:
        save(db, semantic_hash="other")
    assert exc.value.code == "version_exists"
    assert exc.value.details.get("version") == "1.0.0"
    rows = db.query(
        "SELECT id FROM playbook_versions WHERE tenant_id = ? AND flow_id = ?",
        ("t1", FLOW_ID),
    )
    assert [dict(row)["id"] for row in rows] == [first["id"]]


def test_save_version_from_json_string(db: Database):
    text = json.dumps(ir("1.0.2"))
    saved = store.save_version(db, tenant_id="t1", flow_id=FLOW_ID, pack_id=PACK_ID,
                               ir_json=text, semantic_hash="h2",
                               changelog='{"zh": "改", "en": "changed"}')
    assert saved["version"] == "1.0.2"
    assert saved["changelog"] == {"zh": "改", "en": "changed"}


def test_save_version_rejects_inconsistent_ir(db: Database):
    cases = [
        ({"flow_id": "other.flow"}, "flow_id_mismatch"),
        ({"pack_id": "other_pack"}, "pack_id_mismatch"),
        ({"claim_ceiling": "certain"}, "invalid_claim_ceiling"),
        ({"version": "1.0"}, "invalid_ir"),
    ]
    for overrides, code in cases:
        with pytest.raises(store.StoreConflict) as err:
            store.save_version(db, tenant_id="t1", flow_id=FLOW_ID, pack_id=PACK_ID,
                               ir_json=ir(**overrides), semantic_hash="h")
        assert err.value.code == code
    with pytest.raises(store.StoreConflict) as err:
        store.save_version(db, tenant_id="t1", flow_id=FLOW_ID, pack_id=PACK_ID,
                           ir_json=ir(), semantic_hash="")
    assert err.value.code == "invalid_semantic_hash"


def test_tenant_isolation_and_cross_tenant_invisible(db: Database):
    mine = save(db, tenant_id="t1")
    assert store.get_version(db, "t2", FLOW_ID, "1.0.0") is None
    assert store.get_version(db, "t2", FLOW_ID) is None
    assert store.list_versions(db, "t2", FLOW_ID) == []
    assert store.list_flows(db, "t2") == []
    # 同一版本号可属于另一个租户（唯一键含 tenant_id）。
    other = save(db, tenant_id="t2")
    assert other["id"] != mine["id"]
    assert [item["version"] for item in store.list_versions(db, "t2", FLOW_ID)] == ["1.0.0"]


# ---------------------------------------------------------------------------
# live 指针
# ---------------------------------------------------------------------------


def test_get_version_default_follows_live_then_latest(db: Database):
    save(db, "1.0.0")
    save(db, "1.0.1")
    # 无 live：最新一行
    assert store.get_version(db, "t1", FLOW_ID)["version"] == "1.0.1"
    store.set_live(db, tenant_id="t1", flow_id=FLOW_ID, version="1.0.0", actor="admin")
    # 有 live：指向已发布版本，即使它不是最新
    assert store.get_version(db, "t1", FLOW_ID)["version"] == "1.0.0"


def test_set_live_moves_pointer_and_marks_published(db: Database):
    save(db, "1.0.0")
    save(db, "1.0.1")
    store.set_live(db, tenant_id="t1", flow_id=FLOW_ID, version="1.0.0", actor="admin")
    live = store.get_live(db, "t1", FLOW_ID)
    assert live["published_version"] == "1.0.0"
    assert live["published_hash"] == "hash-1.0.0"
    assert live["published_by"] == "admin"
    assert live["previous_version"] == ""
    version_row = store.get_version(db, "t1", FLOW_ID, "1.0.0")
    assert version_row["status"] == "published"
    assert version_row["published_at"]

    store.set_live(db, tenant_id="t1", flow_id=FLOW_ID, version="1.0.1", actor="reviewer")
    live = store.get_live(db, "t1", FLOW_ID)
    assert live["published_version"] == "1.0.1"
    assert live["published_hash"] == "hash-1.0.1"
    assert live["previous_version"] == "1.0.0"
    assert live["updated_at"]


def test_set_live_missing_version_raises(db: Database):
    with pytest.raises(store.StoreConflict) as exc:
        store.set_live(db, tenant_id="t1", flow_id=FLOW_ID, version="9.9.9", actor="admin")
    assert exc.value.code == "version_not_found"
    assert store.get_live(db, "t1", FLOW_ID) is None


def test_set_live_clears_matching_shadow(db: Database):
    save(db, "1.0.0")
    with db.tx() as cur:
        cur.execute(
            "UPDATE playbook_versions SET status = 'shadow'"
            " WHERE tenant_id = 't1' AND flow_id = ?",
            (FLOW_ID,),
        )
        cur.execute(
            "INSERT INTO playbook_live (tenant_id, flow_id, published_version, published_hash,"
            " published_at, published_by, previous_version, shadow_version, shadow_started_at,"
            " updated_at) VALUES ('t1', ?, '', '', NULL, '', '', '1.0.0', NULL, 'now')",
            (FLOW_ID,),
        )
    store.set_live(db, tenant_id="t1", flow_id=FLOW_ID, version="1.0.0", actor="admin")
    assert store.get_live(db, "t1", FLOW_ID)["shadow_version"] == ""


# ---------------------------------------------------------------------------
# 审计
# ---------------------------------------------------------------------------


def test_write_audit_stores_values_and_stable_hashes(db: Database):
    before = {"status": "draft", "version": "1.0.0"}
    after = {"status": "published", "version": "1.0.0"}
    store.write_audit(db, tenant_id="t1", flow_id=FLOW_ID, action="publish",
                      actor="admin", version="1.0.0", before=before, after=after,
                      detail={"reason": "reviewed"})
    row = dict(db.one("SELECT * FROM playbook_audit WHERE tenant_id = 't1'"))
    assert row["action"] == "publish"
    assert row["actor"] == "admin"
    assert row["version"] == "1.0.0"
    assert json.loads(row["before_json"]) == before
    assert json.loads(row["after_json"]) == after
    assert json.loads(row["detail_json"]) == {"reason": "reviewed"}
    # 同一内容同哈希；且与 JSON 键顺序无关（规范化后比对）。
    same = store._hash_json({"version": "1.0.0", "status": "draft"})
    assert row["before_hash"] == same
    assert store._hash_json({"status": "draft", "version": "1.0.0"}) == same
    assert row["before_hash"] != row["after_hash"]


def test_write_audit_without_values_has_empty_hashes(db: Database):
    store.write_audit(db, tenant_id="t1", flow_id=FLOW_ID, action="archive", actor="admin")
    row = dict(db.one("SELECT * FROM playbook_audit WHERE tenant_id = 't1'"))
    assert row["before_hash"] == ""
    assert row["after_hash"] == ""
    assert json.loads(row["before_json"]) == {}


# ---------------------------------------------------------------------------
# 流程聚合与布局
# ---------------------------------------------------------------------------


def test_list_flows_aggregates_live_and_latest(db: Database):
    save(db, "1.0.0")
    save(db, "1.0.1")
    store.set_live(db, tenant_id="t1", flow_id=FLOW_ID, version="1.0.0", actor="admin")
    flows = store.list_flows(db, "t1")
    assert len(flows) == 1
    item = flows[0]
    assert item["flow_id"] == FLOW_ID
    assert item["pack_id"] == PACK_ID
    assert item["latest_version"] == "1.0.1"
    assert item["version_count"] == 2
    assert item["published_version"] == "1.0.0"
    assert item["published_hash"] == "hash-1.0.0"
    assert item["persisted"] is True


def test_list_flows_does_not_merge_builtin_rows(db: Database):
    save(db, tenant_id="")  # 内置/全局行
    save(db, tenant_id="t1")
    assert [item["flow_id"] for item in store.list_flows(db, "t1")] == [FLOW_ID]
    assert store.list_flows(db, "t2") == []
    # 内置行必须显式用 tenant_id='' 读取，不能悄悄混进租户列表。
    assert [item["flow_id"] for item in store.list_flows(db, "")] == [FLOW_ID]


def test_update_layout_changes_ui_only(db: Database):
    saved = save(db)
    updated = store.update_layout(
        db, tenant_id="t1", flow_id=FLOW_ID, version="1.0.0",
        ui={"input": {"x": 10, "y": 20}},
    )
    assert updated["ui"] == {"input": {"x": 10, "y": 20}}
    assert updated["layout_hash"]
    assert updated["semantic_hash"] == saved["semantic_hash"]
    assert updated["ir"] == saved["ir"]
    with pytest.raises(store.StoreConflict) as exc:
        store.update_layout(db, tenant_id="t1", flow_id=FLOW_ID, version="1.0.1",
                            ui={})
    assert exc.value.code == "version_not_found"
