"""迁移守卫语义：逐版本判定，而不是"水位线"。

为什么要这一组测试
------------------
2026-11-10 之前 20 个迁移块都写成 `if _version(db) < N:`，其中 `_version` 是
`MAX(schema_meta.version)`。这要求版本号**严格按发布顺序分配**。本仓的现实是
规格先占号后实现（017 占 V23、040 占 V24），谁先 ship 谁把水位顶高，
后写的低号块从此永不执行——表悄悄缺失，而迁移日志说"已是最新"。

`_needs(db, n)` 改成"这一版的行存在与否"后，版本号之间不再有隐性顺序依赖。
这组断言钉住三点：晚到的低号会补跑、重复 apply 仍幂等、`applied` 如实列出。
"""

from __future__ import annotations

from panoptes.platform import migrations
from panoptes.platform.db import Database


def test_fresh_db_reaches_current_version(tmp_path):
    """`Database(...)` 构造时就会跑迁移，所以这里断言的是"已升到当前版本"。"""
    db = Database(tmp_path / "fresh.db")
    info = migrations.apply(db)
    assert info["to"] >= 22
    assert info["applied"] == []  # 构造期已应用完毕，再 apply 是空操作


def test_repeat_apply_is_idempotent(tmp_path):
    db = Database(tmp_path / "again.db")
    first = migrations.apply(db)
    second = migrations.apply(db)
    assert second["applied"] == []
    assert second["to"] == first["to"]


def test_late_lower_version_still_applies(tmp_path):
    """模拟"先 ship 高号、后补低号"：低号块必须还能跑。"""
    db = Database(tmp_path / "gap.db")
    migrations.apply(db)

    # 造一个真实的空洞：删掉某个低版本的行，并把高版本留在库里。
    # 必须挑一个**真有迁移块**的低版本（21 = 030 playbook），
    # 而不是 highest-1：V23 尚只有号、没有块，删它不会触发任何东西。
    highest = migrations._version(db)  # noqa: SLF001 - 测试就是要验证这套语义
    victim = 21
    with db.tx() as cur:
        cur.execute("DELETE FROM schema_meta WHERE version = ?", (victim,))
    assert migrations._needs(db, victim) is True  # noqa: SLF001
    assert migrations._needs(db, highest) is False  # noqa: SLF001

    info = migrations.apply(db)
    assert victim in info["applied"], "低于水位线的缺失版本也必须补跑"
    assert info["to"] >= highest


def test_guards_are_not_watermark_based():
    """防止有人把 `_needs` 又改回 `_version(db) < N`。"""
    import inspect

    source = inspect.getsource(migrations.apply)
    assert "_needs(db," in source
    assert "_version(db) <" not in source


# ---------------------------------------------------------------------------
# V36（056 华为云就绪）：配额/邀请/媒体溯源/时基口径/网关能力
# ---------------------------------------------------------------------------


def test_v36_guard_present_and_additive():
    """V36 必须走 `_needs(db, 36)` 逐版本守卫，且双方言 DDL 一致。"""
    import inspect

    source = inspect.getsource(migrations.apply)
    assert "_needs(db, 36)" in source
    # invite_credentials DDL 对 sqlite/postgresql 同形（无 BLOB/AUTOINCREMENT 差异）
    assert migrations.V36_TABLES["sqlite"] == migrations.V36_TABLES["postgresql"]
    # 加法列清单覆盖 data-model §2 的全部目标表
    tables = {t for t, _c, _d in migrations.V36_COLUMNS}
    assert tables == {"users", "videos", "timebases", "model_profiles"}


def test_v36_schema_and_defaults(tmp_path):
    """新表/新列落地；旧行语义=默认值（配额 0=不限、ingest_status=ready，不回填）。"""
    db = Database(tmp_path / "v36.db")
    assert migrations._version(db) >= 36  # noqa: SLF001
    assert migrations._table_exists(db, "invite_credentials")  # noqa: SLF001
    for table, column in [
        ("users", "storage_quota_bytes"), ("users", "max_running_tasks"),
        ("videos", "source_container"), ("videos", "content_type"),
        ("videos", "ingest_status"), ("videos", "normalized_key"),
        ("videos", "analysis_key"), ("videos", "audio_status"), ("videos", "timebase_id"),
        ("timebases", "timebase_source"), ("timebases", "stream_duration_s"),
        ("timebases", "container_duration_s"),
        ("model_profiles", "capabilities_json"),
    ]:
        assert column in migrations._columns(db, table), (table, column)  # noqa: SLF001

    # 插一条最小 tenant/user/video，验证加法列默认值（0=不限 / ready / '' / '{}'）
    with db.tx() as cur:
        cur.execute("INSERT INTO tenants (id,name,created_at) VALUES ('t1','T','2026-11-24T00:00:00')")
        cur.execute(
            "INSERT INTO users (id,tenant_id,username,password_hash,created_at)"
            " VALUES ('u1','t1','u','x','2026-11-24T00:00:00')")
        cur.execute(
            "INSERT INTO videos (id,tenant_id,user_id,name,rel_path,created_at)"
            " VALUES ('v1','t1','u1','n','uploads/n.mp4','2026-11-24T00:00:00')")
    u = dict(db.one("SELECT storage_quota_bytes,max_running_tasks FROM users WHERE id='u1'"))
    assert u["storage_quota_bytes"] == 0 and u["max_running_tasks"] == 0
    v = dict(db.one("SELECT ingest_status,content_type,source_container FROM videos WHERE id='v1'"))
    assert v["ingest_status"] == "ready" and v["content_type"] == "" and v["source_container"] == ""


def test_v36_idempotent_and_late_reapply(tmp_path):
    """re-apply applied==[]；删掉 V36 行后晚到仍补跑（不依赖水位线）。"""
    db = Database(tmp_path / "v36idem.db")
    assert migrations.apply(db)["applied"] == []
    with db.tx() as cur:
        cur.execute("DELETE FROM schema_meta WHERE version = 36")
    assert migrations._needs(db, 36) is True  # noqa: SLF001
    info = migrations.apply(db)
    assert 36 in info["applied"]
    assert migrations.apply(db)["applied"] == []
