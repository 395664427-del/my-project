"""关系库访问层（003：SQLite 开发/测试，PostgreSQL compose/生产）。

**为什么保留双后端**：开发与单测需要"零依赖、一条命令跑起来"，SQLite（WAL）最合适；
compose 与生产要求独立关系库服务、API/worker 分进程，SQLite 共享卷的锁与恢复不可靠。
所有 SQL 仍收拢在 `repo.py`，以 `?` 书写，由本模块的 PG 适配器统一转成 `%s`；
方言差异（`INSERT OR REPLACE`、`PRAGMA`、`rowid`、`LIMIT -1`）在收口时已逐一消除。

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

-- 007：一作用域一份的旧表保留为迁移来源；新代码读写 model_profiles。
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

-- 007：多模型档案。一个用户/系统可以有任意多份，但同一作用域只有一份 is_default=1。
CREATE TABLE IF NOT EXISTS model_profiles (
  id                TEXT PRIMARY KEY,
  scope             TEXT NOT NULL,            -- system | user
  owner_id          TEXT NOT NULL DEFAULT '', -- user_id（system 为空串）
  name              TEXT NOT NULL DEFAULT '',
  preset            TEXT NOT NULL DEFAULT 'custom',
  label             TEXT NOT NULL DEFAULT '',
  kind              TEXT NOT NULL DEFAULT 'openai',
  base_url          TEXT NOT NULL DEFAULT '',
  api_key_enc       TEXT NOT NULL DEFAULT '',
  api_key_hint      TEXT NOT NULL DEFAULT '',
  models_json       TEXT NOT NULL DEFAULT '[]',
  fast_model        TEXT NOT NULL DEFAULT '',
  strong_model      TEXT NOT NULL DEFAULT '',
  vision            INTEGER NOT NULL DEFAULT 1,
  vision_ok         INTEGER NOT NULL DEFAULT 0,
  tested_at         TEXT NOT NULL DEFAULT '',
  tested_models_json TEXT NOT NULL DEFAULT '[]',
  tested_fingerprint TEXT NOT NULL DEFAULT '',
  enabled           INTEGER NOT NULL DEFAULT 1,
  is_default        INTEGER NOT NULL DEFAULT 0,
  created_at        TEXT NOT NULL,
  updated_at        TEXT NOT NULL,
  updated_by        TEXT NOT NULL DEFAULT ''
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_mp_default
  ON model_profiles(scope, owner_id) WHERE is_default = 1;
CREATE INDEX IF NOT EXISTS idx_mp_owner ON model_profiles(scope, owner_id, created_at DESC);

-- 007：游客一次性令牌（只存哈希，不存明文）。
CREATE TABLE IF NOT EXISTS guest_tokens (
  id           TEXT PRIMARY KEY,
  token_hash   TEXT NOT NULL UNIQUE,
  label        TEXT NOT NULL DEFAULT '',
  tenant_id    TEXT NOT NULL REFERENCES tenants(id),
  user_id      TEXT NOT NULL REFERENCES users(id),
  created_by   TEXT NOT NULL DEFAULT '',
  created_at   TEXT NOT NULL,
  expires_at   TEXT NOT NULL,
  used_at      TEXT,
  revoked_at   TEXT
);

CREATE INDEX IF NOT EXISTS idx_guest_created ON guest_tokens(created_at DESC);

-- 007：逐笔模型调用台账（平台从引擎的 llm_calls.jsonl 读入）。
CREATE TABLE IF NOT EXISTS llm_calls (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  task_id       TEXT NOT NULL,
  tenant_id     TEXT NOT NULL,
  user_id       TEXT NOT NULL,
  seq           INTEGER NOT NULL DEFAULT 0,
  ts            TEXT NOT NULL DEFAULT '',
  stage         TEXT NOT NULL DEFAULT '',
  model         TEXT NOT NULL DEFAULT '',
  prompt_version TEXT NOT NULL DEFAULT '',
  window_start  REAL NOT NULL DEFAULT 0,
  window_end    REAL NOT NULL DEFAULT 0,
  fps           INTEGER NOT NULL DEFAULT 0,
  frames        INTEGER NOT NULL DEFAULT 0,
  cached        INTEGER NOT NULL DEFAULT 0,
  input_tokens  INTEGER NOT NULL DEFAULT 0,
  output_tokens INTEGER NOT NULL DEFAULT 0,
  latency_s     REAL NOT NULL DEFAULT 0,
  ok            INTEGER NOT NULL DEFAULT 1,
  error         TEXT NOT NULL DEFAULT '',
  parse_failed  INTEGER NOT NULL DEFAULT 0,
  raw_json      TEXT NOT NULL DEFAULT '{}',
  UNIQUE (task_id, seq)
);

CREATE INDEX IF NOT EXISTS idx_llm_calls_task ON llm_calls(task_id, seq);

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
  model_profile_id TEXT NOT NULL DEFAULT '',
  model_fast   TEXT NOT NULL DEFAULT '',
  model_strong TEXT NOT NULL DEFAULT '',
  cancel_requested INTEGER NOT NULL DEFAULT 0,
  calls        INTEGER NOT NULL DEFAULT 0,
  input_tokens INTEGER NOT NULL DEFAULT 0,
  output_tokens INTEGER NOT NULL DEFAULT 0,
  created_at   TEXT NOT NULL,
  started_at   TEXT,
  ended_at     TEXT,
  deleted_at   TEXT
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

-- ==========================================================================
-- 对话式主控台（005 原型 S2/S3）：会话与消息
--
-- 为什么消息要落库而不是"前端自己拼"：原型要求切换历史会话、多轮追问、
-- 刷新后产出卡仍在。**产出卡不存快照**：assistant 轮次只存 task_id，
-- 读取时按任务当前产物展开（管线/事件/表格卡），避免"任务跑完了但对话里
-- 还停在排队中"这种两个界面各说各话的情况。
-- ==========================================================================
CREATE TABLE IF NOT EXISTS conversations (
  id         TEXT PRIMARY KEY,
  tenant_id  TEXT NOT NULL REFERENCES tenants(id),
  user_id    TEXT NOT NULL REFERENCES users(id),
  title      TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  archived   INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS messages (
  id              TEXT PRIMARY KEY,
  conversation_id TEXT NOT NULL REFERENCES conversations(id),
  tenant_id       TEXT NOT NULL REFERENCES tenants(id),
  user_id         TEXT NOT NULL REFERENCES users(id),
  role            TEXT NOT NULL,                  -- user | assistant
  kind            TEXT NOT NULL DEFAULT 'text',   -- text | turn（turn 读取时按任务产物展开）
  text            TEXT NOT NULL DEFAULT '',
  payload_json    TEXT NOT NULL DEFAULT '{}',
  task_id         TEXT NOT NULL DEFAULT '',
  created_at      TEXT NOT NULL
);

-- 事件处置回写（S4 一键处置）：一个任务内一个事件只有一条当前结论，
-- 但**每次变更都写审计**，所以"谁在什么时候改过什么"仍可追溯。
CREATE TABLE IF NOT EXISTS event_dispositions (
  id         TEXT PRIMARY KEY,
  tenant_id  TEXT NOT NULL REFERENCES tenants(id),
  task_id    TEXT NOT NULL,
  event_id   TEXT NOT NULL,
  action     TEXT NOT NULL,                       -- review | false_positive | reviewed
  note       TEXT NOT NULL DEFAULT '',
  actor      TEXT NOT NULL DEFAULT '',
  user_id    TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE (task_id, event_id)
);

-- 场景包事件类型启停（租户级）。引擎侧通过 --pack-overrides 生效；
-- 参数不在本表：原型里参数是只读展示，可变的只有"哪些事件类型纳入分析"。
CREATE TABLE IF NOT EXISTS pack_overrides (
  tenant_id     TEXT NOT NULL REFERENCES tenants(id),
  pack          TEXT NOT NULL,
  enabled_types TEXT NOT NULL DEFAULT '[]',
  updated_at    TEXT NOT NULL,
  updated_by    TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (tenant_id, pack)
);

-- 对话产出卡"并入报告"的追加块（不修改引擎原始 report.md，报告页并列呈现）
CREATE TABLE IF NOT EXISTS report_appends (
  id           TEXT PRIMARY KEY,
  tenant_id    TEXT NOT NULL REFERENCES tenants(id),
  task_id      TEXT NOT NULL,
  kind         TEXT NOT NULL DEFAULT 'table',
  title        TEXT NOT NULL DEFAULT '',
  payload_json TEXT NOT NULL DEFAULT '{}',
  created_at   TEXT NOT NULL,
  created_by   TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_tasks_tenant ON tasks(tenant_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_conv_owner ON conversations(tenant_id, user_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_msg_conv ON messages(conversation_id, created_at);
CREATE INDEX IF NOT EXISTS idx_disp_task ON event_dispositions(tenant_id, task_id);
CREATE INDEX IF NOT EXISTS idx_append_task ON report_appends(tenant_id, task_id, created_at);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
CREATE INDEX IF NOT EXISTS idx_videos_tenant ON videos(tenant_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit(ts DESC);
CREATE INDEX IF NOT EXISTS idx_keys_tenant ON api_keys(tenant_id);
"""


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    try:
        return {str(r[1]) for r in conn.execute(f"PRAGMA table_info({table})")}
    except sqlite3.DatabaseError:
        return set()


def _migrate(conn: sqlite3.Connection) -> None:
    """旧库幂等升级（007）。

    必须可重复执行：补 `tasks.model_profile_id` / `tasks.deleted_at`、把旧
    `model_configs` 复制成默认档案、确保默认档案唯一索引存在。复制只做一次
    （按旧 id 去重），不会覆盖用户之后在档案页新加的配置。
    """
    cols = _table_columns(conn, "tasks")
    if cols and "model_profile_id" not in cols:
        conn.execute("ALTER TABLE tasks ADD COLUMN model_profile_id TEXT NOT NULL DEFAULT ''")
    # 手动删除历史任务：行保留为墓碑（隔离/审计可追溯），但对所有读接口不可见。
    if cols and "deleted_at" not in cols:
        conn.execute("ALTER TABLE tasks ADD COLUMN deleted_at TEXT")

    # 旧表 → 新表：旧 id 加 `mp_` 前缀，作为迁移后的稳定 id。
    try:
        old_rows = [dict(r) for r in conn.execute("SELECT * FROM model_configs")]
    except sqlite3.DatabaseError:
        old_rows = []
    for row in old_rows:
        old_id = str(row.get("id") or "")
        if not old_id:
            continue
        pid = old_id if old_id.startswith("mp_") else f"mp_{old_id}"
        exists = conn.execute("SELECT 1 FROM model_profiles WHERE id = ?", (pid,)).fetchone()
        if exists:
            continue
        has_default = conn.execute(
            "SELECT 1 FROM model_profiles WHERE scope = ? AND owner_id = ? AND is_default = 1",
            (row.get("scope") or "user", row.get("owner_id") or ""),
        ).fetchone()
        is_default = 0 if has_default else 1
        now = row.get("updated_at") or now_iso()
        conn.execute(
            "INSERT INTO model_profiles (id, scope, owner_id, name, preset, label, kind, base_url,"
            " api_key_enc, api_key_hint, models_json, fast_model, strong_model, vision, vision_ok,"
            " enabled, is_default, created_at, updated_at, updated_by)"
             " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,?,?,?,?,?)",
            (pid, row.get("scope") or "user", row.get("owner_id") or "",
             row.get("label") or "默认", row.get("preset") or "custom", row.get("label") or "",
             row.get("kind") or "openai", row.get("base_url") or "",
             row.get("api_key_enc") or "", row.get("api_key_hint") or "",
             row.get("models_json") or "[]", row.get("fast_model") or "",
             row.get("strong_model") or "", int(row.get("vision", 1) or 1),
             int(row.get("enabled", 1) or 1), is_default, now, now,
             row.get("updated_by") or ""),
        )


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def now_iso_us() -> str:
    """微秒精度时间戳（消息排序用）。

    消息表没有 `rowid`（PostgreSQL 也没有），同一秒内插入的用户消息与 assistant 回复
    若只按秒级 `created_at` 排序，会出现"回复排到用户消息前面"的偶发错序。
    用微秒时间戳 + id 兜底，两种方言都能稳定保持插入顺序。
    """
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="microseconds")


class Database:
    """薄封装：每次调用借一条连接。

    `target` 可以是 `Path`（SQLite 文件）或 `postgresql://…` URL；方言由 URL 决定。
    SQLite 连接不可跨线程复用，PG 连接也按请求/事务借用，避免长事务拖住 VACUUM/DDL。
    """

    def __init__(self, target: Path | str, *, migrate: bool = True):
        raw = str(target)
        self.url = raw
        self.dialect = "postgresql" if raw.startswith(("postgresql://", "postgres://")) else "sqlite"
        self.path: Path | None = None
        if self.dialect == "sqlite":
            self.path = Path(raw)
            self.path.parent.mkdir(parents=True, exist_ok=True)
        if migrate:
            self._init()

    def connect(self):
        if self.dialect == "postgresql":
            try:
                import psycopg
                from psycopg.rows import dict_row
            except ImportError as exc:  # pragma: no cover - 依赖缺失时明确报错，不静默回落 SQLite
                raise RuntimeError(
                    "PANOPTES_DB_URL 指向 PostgreSQL，但未安装 psycopg（pip install 'panoptes'）"
                ) from exc
            return _PgConnection(psycopg.connect(self.url, row_factory=dict_row, autocommit=True))

        assert self.path is not None
        conn = sqlite3.connect(str(self.path), timeout=15.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def _init(self) -> None:
        from . import migrations

        with _LOCK:
            info = migrations.apply(self)
            if self.dialect == "sqlite":
                conn = self.connect()
                try:
                    # 旧库的兼容迁移（007 之前的列/表）；新库执行也是幂等的空操作。
                    _migrate(conn)
                finally:
                    conn.close()
            self.schema = info

    # -- 便捷查询（写操作走 `tx()` 以便原子）------------------------------
    def query(self, sql: str, params: tuple = ()) -> list[Any]:
        conn = self.connect()
        try:
            return conn.execute(sql, params).fetchall()
        finally:
            conn.close()

    def one(self, sql: str, params: tuple = ()) -> Any | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def tx(self):
        return _Tx(self)


class _PgConnection:
    """psycopg 连接的极小适配：把 `?` 占位符转成 `%s`。

    只暴露仓储层实际用到的方法；不做"通用 DB-API 兼容层"——那会制造一种
    "两端行为完全一致"的错觉，而方言差异必须显式处理。
    """

    def __init__(self, conn):
        self._conn = conn

    def execute(self, sql: str, params: tuple = ()):
        return self._conn.execute(sql.replace("?", "%s"), tuple(params))

    def cursor(self):
        return _PgCursor(self._conn.cursor())

    def close(self) -> None:
        self._conn.close()


class _PgCursor:
    """事务内的游标：同样做占位符转换（`claim_next_task` 需要 fetchone）。"""

    def __init__(self, cur):
        self._cur = cur

    def execute(self, sql: str, params: tuple = ()):
        self._cur.execute(sql.replace("?", "%s"), tuple(params))
        return self

    def fetchone(self):
        return self._cur.fetchone()

    def fetchall(self):
        return self._cur.fetchall()

    @property
    def rowcount(self) -> int:
        return self._cur.rowcount

    def __getattr__(self, name):
        return getattr(self._cur, name)


class _Tx:
    """一次性写事务（`with db.tx() as cur:`）。

    SQLite 用 `BEGIN IMMEDIATE`：队列领取/幂等写入必须在拿到写锁后读，否则两个 worker
    会同时读到同一个 `queued` 任务。PG 的领取走 `FOR UPDATE SKIP LOCKED`，用默认事务。
    """

    def __init__(self, db: Database):
        self.db = db
        self.conn: Any = None

    def __enter__(self):
        self.conn = self.db.connect()
        self.conn.execute("BEGIN IMMEDIATE" if self.db.dialect == "sqlite" else "BEGIN")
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
