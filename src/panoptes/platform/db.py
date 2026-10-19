"""SQLite 存储层（003：关系库）。

**为什么是 SQLite 而不是 PostgreSQL**：003 spec 把选型留给 plan 阶段，部署规模是"单节点全栈、
面向演示与试点"。SQLite（WAL）在这个规模上够用且零运维；所有 SQL 都走本模块，
换 PG 时只需替换 `connect()` 与少量方言（`INSERT OR IGNORE`、`?` 占位符）。

**Schema 里刻意留下的几处设计**：
- `users.token_epoch`：改密/停用后 +1，使已签发的 JWT 立即失效（JWT 本身不可撤销）；
- `audit` 表**只有 INSERT**，代码里不提供任何 update/delete 入口（FR-011 追加式）；
- `model_configs` 用 `UNIQUE(scope, owner_id)`：一个作用域只有一份生效配置，避免"哪份在用"的歧义；
- `tasks.status` 与产物的 `status` **不是一回事**（生命周期 vs 结论口径），两者都必须存在。
"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_LOCK = threading.Lock()

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS tenants (
  id           TEXT PRIMARY KEY,
  name         TEXT NOT NULL,
  created_at   TEXT NOT NULL,
  default_lang TEXT NOT NULL DEFAULT 'zh',
  call_quota   INTEGER NOT NULL DEFAULT 0,   -- 0 = 不限
  calls_used   INTEGER NOT NULL DEFAULT 0,
  enabled      INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS users (
  id            TEXT PRIMARY KEY,
  tenant_id     TEXT NOT NULL REFERENCES tenants(id),
  username      TEXT NOT NULL UNIQUE,
  display_name  TEXT NOT NULL DEFAULT '',
  password_hash TEXT NOT NULL,
  role          TEXT NOT NULL DEFAULT 'member',   -- platform_admin | tenant_admin | member
  lang          TEXT NOT NULL DEFAULT '',
  enabled       INTEGER NOT NULL DEFAULT 1,
  created_at    TEXT NOT NULL,
  last_login_at TEXT,
  token_epoch   INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS api_keys (
  id           TEXT PRIMARY KEY,
  tenant_id    TEXT NOT NULL REFERENCES tenants(id),
  user_id      TEXT NOT NULL REFERENCES users(id),
  label        TEXT NOT NULL DEFAULT '',
  prefix       TEXT NOT NULL,
  key_hash     TEXT NOT NULL UNIQUE,
  created_at   TEXT NOT NULL,
  last_used_at TEXT,
  revoked_at   TEXT,
  calls        INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS model_configs (
  id           TEXT PRIMARY KEY,
  scope        TEXT NOT NULL,            -- system | user
  owner_id     TEXT NOT NULL DEFAULT '', -- user_id（system 为空串）
  preset       TEXT NOT NULL DEFAULT 'custom',
  label        TEXT NOT NULL DEFAULT '',
  kind         TEXT NOT NULL DEFAULT 'openai',
  base_url     TEXT NOT NULL DEFAULT '',
  api_key_enc  TEXT NOT NULL DEFAULT '',
  api_key_hint TEXT NOT NULL DEFAULT '',
  models_json  TEXT NOT NULL DEFAULT '[]',
  fast_model   TEXT NOT NULL DEFAULT '',
  strong_model TEXT NOT NULL DEFAULT '',
  vision       INTEGER NOT NULL DEFAULT 1,
  enabled      INTEGER NOT NULL DEFAULT 1,
  updated_at   TEXT NOT NULL,
  updated_by   TEXT NOT NULL DEFAULT '',
  UNIQUE (scope, owner_id)
);

-- 配置的历史版本：只存**密文**与元数据，用于"误覆盖/误改还能退回去"。
-- 为什么值得留：密钥是"只回掩码"的，用户一旦把 Key 改错且没备份，原值就真没了。
CREATE TABLE IF NOT EXISTS model_config_history (
  id           TEXT PRIMARY KEY,
  scope        TEXT NOT NULL,
  owner_id     TEXT NOT NULL DEFAULT '',
  preset       TEXT NOT NULL DEFAULT '',
  label        TEXT NOT NULL DEFAULT '',
  kind         TEXT NOT NULL DEFAULT 'openai',
  base_url     TEXT NOT NULL DEFAULT '',
  api_key_enc  TEXT NOT NULL DEFAULT '',
  api_key_hint TEXT NOT NULL DEFAULT '',
  models_json  TEXT NOT NULL DEFAULT '[]',
  fast_model   TEXT NOT NULL DEFAULT '',
  strong_model TEXT NOT NULL DEFAULT '',
  saved_at     TEXT NOT NULL,
  saved_by     TEXT NOT NULL DEFAULT '',
  reason       TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_mch_owner ON model_config_history(scope, owner_id, saved_at DESC);

CREATE TABLE IF NOT EXISTS videos (
  id          TEXT PRIMARY KEY,
  tenant_id   TEXT NOT NULL REFERENCES tenants(id),
  user_id     TEXT NOT NULL REFERENCES users(id),
  name        TEXT NOT NULL,
  rel_path    TEXT NOT NULL,
  size_bytes  INTEGER NOT NULL DEFAULT 0,
  duration_s  REAL NOT NULL DEFAULT 0,
  fps         REAL NOT NULL DEFAULT 0,
  width       INTEGER NOT NULL DEFAULT 0,
  height      INTEGER NOT NULL DEFAULT 0,
  n_frames    INTEGER NOT NULL DEFAULT 0,
  notes_json  TEXT NOT NULL DEFAULT '[]',
  created_at  TEXT NOT NULL,
  deleted_at  TEXT
);

CREATE TABLE IF NOT EXISTS tasks (
  id           TEXT PRIMARY KEY,
  tenant_id    TEXT NOT NULL REFERENCES tenants(id),
  user_id      TEXT NOT NULL REFERENCES users(id),
  video_id     TEXT NOT NULL REFERENCES videos(id),
  mode         TEXT NOT NULL DEFAULT 'scan',   -- scan | analyze
  concern      TEXT NOT NULL DEFAULT '',
  pack         TEXT NOT NULL DEFAULT 'traffic',
  strictness   TEXT NOT NULL DEFAULT 'normal',
  lang         TEXT NOT NULL DEFAULT 'zh',
  status       TEXT NOT NULL DEFAULT 'queued', -- queued | running | succeeded | failed | canceled
  error        TEXT NOT NULL DEFAULT '',
  exit_code    INTEGER,
  run_dir      TEXT NOT NULL DEFAULT '',
  model_source TEXT NOT NULL DEFAULT '',
  model_label  TEXT NOT NULL DEFAULT '',
  model_fast   TEXT NOT NULL DEFAULT '',
  model_strong TEXT NOT NULL DEFAULT '',
  cancel_requested INTEGER NOT NULL DEFAULT 0,
  calls        INTEGER NOT NULL DEFAULT 0,
  input_tokens INTEGER NOT NULL DEFAULT 0,
  output_tokens INTEGER NOT NULL DEFAULT 0,
  created_at   TEXT NOT NULL,
  started_at   TEXT,
  ended_at     TEXT
);

CREATE TABLE IF NOT EXISTS audit (
  id         TEXT PRIMARY KEY,
  ts         TEXT NOT NULL,
  tenant_id  TEXT NOT NULL DEFAULT '',
  user_id    TEXT NOT NULL DEFAULT '',
  actor      TEXT NOT NULL DEFAULT '',
  action     TEXT NOT NULL,
  target     TEXT NOT NULL DEFAULT '',
  result     TEXT NOT NULL DEFAULT 'ok',
  detail     TEXT NOT NULL DEFAULT '',
  request_id TEXT NOT NULL DEFAULT '',
  ip         TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS settings (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_tasks_tenant ON tasks(tenant_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
CREATE INDEX IF NOT EXISTS idx_videos_tenant ON videos(tenant_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit(ts DESC);
CREATE INDEX IF NOT EXISTS idx_keys_tenant ON api_keys(tenant_id);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


class Database:
    """薄封装：每次调用借一条连接（SQLite 连接不可跨线程复用）。"""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), timeout=15.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def _init(self) -> None:
        with _LOCK:
            conn = self.connect()
            try:
                conn.executescript(SCHEMA)
            finally:
                conn.close()

    # -- 便捷查询（写操作走 `tx()` 以便原子）------------------------------
    def query(self, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        conn = self.connect()
        try:
            return conn.execute(sql, params).fetchall()
        finally:
            conn.close()

    def one(self, sql: str, params: tuple = ()) -> sqlite3.Row | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def tx(self):
        return _Tx(self)


class _Tx:
    """一次性写事务（`with db.tx() as cur:`）。"""

    def __init__(self, db: Database):
        self.db = db
        self.conn: sqlite3.Connection | None = None

    def __enter__(self) -> sqlite3.Cursor:
        self.conn = self.db.connect()
        self.conn.execute("BEGIN")
        return self.conn.cursor()

    def __exit__(self, exc_type, exc, tb) -> bool:
        assert self.conn is not None
        if exc_type is None:
            self.conn.execute("COMMIT")
        else:
            self.conn.execute("ROLLBACK")
        self.conn.close()
        return False


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any]:
    return dict(row) if row is not None else {}


def loads(raw: str, default: Any) -> Any:
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return default
