"""V15 迁移：zone_presets 表 + tasks.params 列（spec 014）。"""

from pathlib import Path

from panoptes.platform.db import Database


def test_v15_zone_tables_exist(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    assert db.one("SELECT MAX(version) AS v FROM schema_meta")["v"] == 15
    assert db.one("SELECT name FROM sqlite_master WHERE type='table' AND name=?",
                  ("zone_presets",))
    cols = {r["name"] for r in db.query("PRAGMA table_info(tasks)")}
    assert "params" in cols


def test_zone_preset_crud_roundtrip(tmp_path: Path) -> None:
    from panoptes.platform import repo

    db = Database(tmp_path / "t.db")
    created = repo.create_zone_preset(db, tenant_id="t1", user_id="u1",
                                      video_id="v1", name="corridor",
                                      polygon=[[940, 480], [1160, 480], [1160, 220]])
    assert created["id"] and created["polygon"] == [[940, 480], [1160, 480], [1160, 220]]
    # 同名重复 → 空字典（上层转 409）
    assert repo.create_zone_preset(db, tenant_id="t1", user_id="u1", video_id="v1",
                                   name="corridor", polygon=[[0, 0]]) == {}
    # 其他用户不可见（租户/用户隔离）
    assert repo.list_zone_presets(db, tenant_id="t1", user_id="u2", video_id="v1") == []
    assert len(repo.list_zone_presets(db, tenant_id="t1", user_id="u1", video_id="v1")) == 1
    assert repo.delete_zone_preset(db, tenant_id="t1", user_id="u1",
                                   preset_id=created["id"]) is True
    assert repo.list_zone_presets(db, tenant_id="t1", user_id="u1", video_id="v1") == []
    assert repo.delete_zone_preset(db, tenant_id="t1", user_id="u1",
                                   preset_id=created["id"]) is False


def test_create_task_carries_params(tmp_path: Path) -> None:
    from panoptes.platform import repo

    db = Database(tmp_path / "t.db")
    tenant = repo.create_tenant(db, "014 迁移")
    user = repo.create_user(db, tenant_id=tenant["id"], username="u15",
                            password="Passw0rd-123")
    video = repo.create_video(db, tenant_id=tenant["id"], user_id=user["id"],
                              name="a.mp4", rel_path="uploads/a.mp4",
                              size_bytes=1, probe={})
    task = repo.create_task(db, tenant_id=tenant["id"], user_id=user["id"],
                            video_id=video["id"], mode="monitoring", concern="",
                            pack="zone_intrusion", strictness="normal", lang="zh",
                            model_source="none", model_label="", model_fast="",
                            model_strong="",
                            params='{"zones": [{"name": "z"}]}')
    assert task["params"] == '{"zones": [{"name": "z"}]}'
