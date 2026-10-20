"""数据库版本化迁移（003 收口）。

**为什么需要它**：基线是"启动时 `CREATE TABLE IF NOT EXISTS` + 手工 `_migrate`"。
这在单机 SQLite 上够用，但收口后有两个新事实：

1. compose 用 PostgreSQL，不能再靠 SQLite 的 `PRAGMA`/`AUTOINCREMENT` 方言；
2. 要能回答"这个库现在是哪一版、跑过哪些迁移"——`schema_meta` 是运维与回滚的依据。

设计取舍：
- **迁移按版本顺序执行，且幂等**：每条只做加法（建表/加列/建索引），重复执行无副作用；
- **SQLite 与 PostgreSQL 分开建表**：类型与自增语义不同，强行用一套 DDL 会在某一端埋雷；
- **失败即停**：迁移是启动前置，半迁移的库比"版本低"更难诊断。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .db import SCHEMA, now_iso

if TYPE_CHECKING:  # pragma: no cover
    from .db import Database

SCHEMA_META_SQL = """
CREATE TABLE IF NOT EXISTS schema_meta (
  version    INTEGER PRIMARY KEY,
  applied_at TEXT NOT NULL,
  dialect    TEXT NOT NULL,
  note       TEXT NOT NULL DEFAULT ''
)
"""

#: 版本 2：存储对象、幂等键、worker 心跳，以及 tasks/videos/tenants/api_keys 的加法列。
#: 约束与默认值必须与 `specs/003-platform-backend/data-model.md` 逐字一致。
V2_TABLES = {
    "sqlite": [
        """CREATE TABLE IF NOT EXISTS storage_objects (
  id           TEXT PRIMARY KEY,
  tenant_id    TEXT NOT NULL,
  user_id      TEXT NOT NULL,
  task_id      TEXT NOT NULL DEFAULT '',
  video_id     TEXT NOT NULL DEFAULT '',
  kind         TEXT NOT NULL DEFAULT 'other',
  object_key   TEXT NOT NULL UNIQUE,
  size_bytes   INTEGER NOT NULL DEFAULT 0,
  sha256       TEXT NOT NULL DEFAULT '',
  content_type TEXT NOT NULL DEFAULT '',
  created_at   TEXT NOT NULL,
  deleted_at   TEXT
)""",
        """CREATE TABLE IF NOT EXISTS idempotency_keys (
  id           TEXT PRIMARY KEY,
  tenant_id    TEXT NOT NULL,
  user_id      TEXT NOT NULL,
  key          TEXT NOT NULL,
  request_hash TEXT NOT NULL,
  task_id      TEXT NOT NULL DEFAULT '',
  created_at   TEXT NOT NULL,
  expires_at   TEXT NOT NULL,
  UNIQUE (tenant_id, user_id, key)
)""",
        """CREATE TABLE IF NOT EXISTS worker_heartbeats (
  id           TEXT PRIMARY KEY,
  kind         TEXT NOT NULL DEFAULT 'worker',
  started_at   TEXT NOT NULL,
  heartbeat_at TEXT NOT NULL,
  meta_json    TEXT NOT NULL DEFAULT '{}'
)""",
    ],
    "postgresql": [
        """CREATE TABLE IF NOT EXISTS storage_objects (
  id           TEXT PRIMARY KEY,
  tenant_id    TEXT NOT NULL,
  user_id      TEXT NOT NULL,
  task_id      TEXT NOT NULL DEFAULT '',
  video_id     TEXT NOT NULL DEFAULT '',
  kind         TEXT NOT NULL DEFAULT 'other',
  object_key   TEXT NOT NULL UNIQUE,
  size_bytes   INTEGER NOT NULL DEFAULT 0,
  sha256       TEXT NOT NULL DEFAULT '',
  content_type TEXT NOT NULL DEFAULT '',
  created_at   TEXT NOT NULL,
  deleted_at   TEXT
)""",
        """CREATE TABLE IF NOT EXISTS idempotency_keys (
  id           TEXT PRIMARY KEY,
  tenant_id    TEXT NOT NULL,
  user_id      TEXT NOT NULL,
  key          TEXT NOT NULL,
  request_hash TEXT NOT NULL,
  task_id      TEXT NOT NULL DEFAULT '',
  created_at   TEXT NOT NULL,
  expires_at   TEXT NOT NULL,
  UNIQUE (tenant_id, user_id, key)
)""",
        """CREATE TABLE IF NOT EXISTS worker_heartbeats (
  id           TEXT PRIMARY KEY,
  kind         TEXT NOT NULL DEFAULT 'worker',
  started_at   TEXT NOT NULL,
  heartbeat_at TEXT NOT NULL,
  meta_json    TEXT NOT NULL DEFAULT '{}'
)""",
    ],
}

V2_COLUMNS = [
    ("tenants", "max_running_tasks", "INTEGER NOT NULL DEFAULT 2"),
    ("tenants", "retention_days", "INTEGER NOT NULL DEFAULT 0"),
    ("tenants", "video_retention_days", "INTEGER NOT NULL DEFAULT 0"),
    ("api_keys", "rate_limit_per_min", "INTEGER NOT NULL DEFAULT 0"),
    ("videos", "storage_key", "TEXT NOT NULL DEFAULT ''"),
    ("videos", "sha256", "TEXT NOT NULL DEFAULT ''"),
    ("tasks", "storage_prefix", "TEXT NOT NULL DEFAULT ''"),
    ("tasks", "artifacts_manifest_json", "TEXT NOT NULL DEFAULT '{}'"),
    ("tasks", "quota_overrun", "INTEGER NOT NULL DEFAULT 0"),
    ("tasks", "idempotency_key", "TEXT NOT NULL DEFAULT ''"),
    ("tasks", "dedupe_hash", "TEXT NOT NULL DEFAULT ''"),
    ("tasks", "attempts", "INTEGER NOT NULL DEFAULT 0"),
    ("tasks", "lease_owner", "TEXT NOT NULL DEFAULT ''"),
    ("tasks", "lease_until", "TEXT"),
    ("tasks", "heartbeat_at", "TEXT"),
]

V2_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_tasks_queue ON tasks(status, created_at)",
    "CREATE INDEX IF NOT EXISTS idx_tasks_owner ON tasks(tenant_id, user_id, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_tasks_lease ON tasks(lease_until)",
    "CREATE INDEX IF NOT EXISTS idx_tasks_dedupe ON tasks(dedupe_hash, created_at)",
    "CREATE INDEX IF NOT EXISTS idx_tasks_tenant_status ON tasks(tenant_id, status)",
    "CREATE INDEX IF NOT EXISTS idx_videos_owner ON videos(tenant_id, user_id, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_keys_owner ON api_keys(tenant_id, user_id)",
    "CREATE INDEX IF NOT EXISTS idx_storage_task ON storage_objects(tenant_id, task_id)",
    "CREATE INDEX IF NOT EXISTS idx_storage_video ON storage_objects(tenant_id, video_id)",
    "CREATE INDEX IF NOT EXISTS idx_heartbeat_kind ON worker_heartbeats(kind, heartbeat_at DESC)",
]


def _pg_schema() -> str:
    """由 SQLite 基线 DDL 派生 PostgreSQL 基线。

    只做两件确定性替换：去掉 `PRAGMA`、把 `INTEGER PRIMARY KEY AUTOINCREMENT` 换成
    `BIGSERIAL PRIMARY KEY`。其余类型（TEXT/INTEGER/REAL）在两端语义一致。
    这样做是为了避免维护两份 300 行 DDL 时出现"新增表只改了一边"的漂移。
    """
    lines = []
    for line in SCHEMA.splitlines():
        if line.strip().upper().startswith("PRAGMA"):
            continue
        lines.append(line.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "BIGSERIAL PRIMARY KEY"))
    return "\n".join(lines)


def _split_statements(script: str) -> list[str]:
    """按语句切分，保留"前置注释 + DDL"里的 DDL。

    不能因为一个语句块以 `--` 开头就整块丢弃：基线 schema 里多数建表语句上方
    都有中文注释，整块丢弃会让 PostgreSQL 少建表，随后索引报 relation 不存在。
    """
    statements: list[str] = []
    for chunk in script.split(";\n"):
        lines = [line for line in chunk.splitlines() if not line.strip().startswith("--")]
        stmt = "\n".join(lines).strip()
        if stmt:
            statements.append(stmt)
    return statements


def _columns(db: "Database", table: str) -> set[str]:
    if db.dialect == "sqlite":
        rows = db.query(f"PRAGMA table_info({table})")
        return {str(dict(r).get("name")) for r in rows}
    rows = db.query(
        "SELECT column_name AS name FROM information_schema.columns WHERE table_name = ?",
        (table,),
    )
    return {str(dict(r).get("name")) for r in rows}


def _version(db: "Database") -> int:
    row = db.one("SELECT MAX(version) AS v FROM schema_meta")
    try:
        return int((dict(row) if row else {}).get("v") or 0)
    except (TypeError, ValueError):
        return 0


def _record(db: "Database", version: int, note: str) -> None:
    exists = db.one("SELECT 1 AS x FROM schema_meta WHERE version = ?", (version,))
    if exists:
        return
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO schema_meta (version, applied_at, dialect, note) VALUES (?,?,?,?)",
            (version, now_iso(), db.dialect, note),
        )


def apply(db: "Database") -> dict:
    """把库升到当前版本；返回 `{from, to, dialect, applied}`。"""
    started = _version(db) if _table_exists(db, "schema_meta") else 0
    with db.tx() as cur:
        cur.execute(SCHEMA_META_SQL)
    applied: list[int] = []

    if _version(db) < 1:
        # 基线：SQLite 直接 executescript（PRAGMA 不能在事务里执行）；PG 执行派生 DDL。
        if db.dialect == "sqlite":
            conn = db.connect()
            try:
                conn.executescript(SCHEMA)
            finally:
                conn.close()
        else:
            for stmt in _split_statements(_pg_schema()):
                with db.tx() as cur:
                    cur.execute(stmt)
        _record(db, 1, "baseline")
        applied.append(1)

    if _version(db) < 2:
        for stmt in V2_TABLES[db.dialect]:
            with db.tx() as cur:
                cur.execute(stmt)
        for table, column, ddl in V2_COLUMNS:
            if column not in _columns(db, table):
                with db.tx() as cur:
                    cur.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
        for stmt in V2_INDEXES:
            with db.tx() as cur:
                cur.execute(stmt)
        _record(db, 2, "storage objects / idempotency / worker leases")
        applied.append(2)

    return {
        "from": started or 1,
        "to": _version(db),
        "dialect": db.dialect,
        "applied": applied,
    }


def _table_exists(db: "Database", table: str) -> bool:
    try:
        if db.dialect == "sqlite":
            row = db.one("SELECT name FROM sqlite_master WHERE type='table' AND name = ?", (table,))
        else:
            row = db.one(
                "SELECT table_name AS name FROM information_schema.tables WHERE table_name = ?",
                (table,),
            )
        return bool(row)
    except Exception:
        return False
