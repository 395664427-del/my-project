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

#: 056 M5 运营默认配额（spec 056「每用户配额默认值」）；062 上调存储默认 20→100 GiB
#: （16 路 × 4 GB = 64 GB 必须可用；V38 仅回填仍等于旧默认 20 GiB 的行，自定义/0=不限不动）。
#: **只影响新行**：既有 0=不限 的行不回填（加法迁移纪律）；管理员仍可显式置 0=不限。
#: 与 platform/config.py 的运营默认口径一致。
LEGACY_STORAGE_QUOTA_BYTES = 20 * 1024**3  # 056 旧默认（V38 回填判定锚点）
DEFAULT_STORAGE_QUOTA_BYTES = 100 * 1024**3  # 107374182400（062）
DEFAULT_MAX_RUNNING_TASKS = 2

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

#: 版本 3：agent 运行记录（002 FR-039/045）。引擎子进程写 JSONL，主进程导入这三张表。
#: 只存摘要；完整 prompt / 工具原文 / 凭证不入库（宪法 Principle VIII）。
V3_TABLES = {
    "sqlite": [
        """CREATE TABLE IF NOT EXISTS agent_runs (
  id              TEXT PRIMARY KEY,
  tenant_id       TEXT NOT NULL,
  user_id         TEXT NOT NULL,
  task_id         TEXT NOT NULL DEFAULT '',
  conversation_id TEXT NOT NULL DEFAULT '',
  role            TEXT NOT NULL,
  engine_path     TEXT NOT NULL,
  sdk_version     TEXT NOT NULL DEFAULT '',
  model           TEXT NOT NULL DEFAULT '',
  model_tier      TEXT NOT NULL DEFAULT 'fast',
  prompt_version  TEXT NOT NULL DEFAULT '',
  pack            TEXT NOT NULL DEFAULT '',
  status          TEXT NOT NULL DEFAULT 'running',
  failure_reason  TEXT NOT NULL DEFAULT '',
  usage_json      TEXT NOT NULL DEFAULT '{}',
  started_at      TEXT NOT NULL,
  ended_at        TEXT
)""",
        """CREATE TABLE IF NOT EXISTS agent_steps (
  id          TEXT PRIMARY KEY,
  run_id      TEXT NOT NULL,
  seq         INTEGER NOT NULL,
  kind        TEXT NOT NULL DEFAULT 'tool',
  name        TEXT NOT NULL DEFAULT '',
  stage       TEXT NOT NULL DEFAULT '',
  status      TEXT NOT NULL DEFAULT 'ok',
  latency_ms  REAL NOT NULL DEFAULT 0,
  cost_tokens INTEGER NOT NULL DEFAULT 0,
  cost_kind   TEXT NOT NULL DEFAULT 'zero_token',
  summary     TEXT NOT NULL DEFAULT '',
  error       TEXT NOT NULL DEFAULT '',
  payload_json TEXT NOT NULL DEFAULT '{}',
  created_at  TEXT NOT NULL,
  UNIQUE (run_id, seq)
)""",
        """CREATE TABLE IF NOT EXISTS agent_decisions (
  id            TEXT PRIMARY KEY,
  run_id        TEXT NOT NULL,
  seq           INTEGER NOT NULL,
  stage         TEXT NOT NULL DEFAULT '',
  subject       TEXT NOT NULL DEFAULT '',
  decision      TEXT NOT NULL DEFAULT '',
  reason        TEXT NOT NULL DEFAULT '',
  triggers_json TEXT NOT NULL DEFAULT '[]',
  from_tier     TEXT NOT NULL DEFAULT '',
  to_tier       TEXT NOT NULL DEFAULT '',
  evidence_json TEXT NOT NULL DEFAULT '{}',
  created_at    TEXT NOT NULL,
  UNIQUE (run_id, seq)
)""",
    ],
    "postgresql": [
        """CREATE TABLE IF NOT EXISTS agent_runs (
  id              TEXT PRIMARY KEY,
  tenant_id       TEXT NOT NULL,
  user_id         TEXT NOT NULL,
  task_id         TEXT NOT NULL DEFAULT '',
  conversation_id TEXT NOT NULL DEFAULT '',
  role            TEXT NOT NULL,
  engine_path     TEXT NOT NULL,
  sdk_version     TEXT NOT NULL DEFAULT '',
  model           TEXT NOT NULL DEFAULT '',
  model_tier      TEXT NOT NULL DEFAULT 'fast',
  prompt_version  TEXT NOT NULL DEFAULT '',
  pack            TEXT NOT NULL DEFAULT '',
  status          TEXT NOT NULL DEFAULT 'running',
  failure_reason  TEXT NOT NULL DEFAULT '',
  usage_json      TEXT NOT NULL DEFAULT '{}',
  started_at      TEXT NOT NULL,
  ended_at        TEXT
)""",
        """CREATE TABLE IF NOT EXISTS agent_steps (
  id          TEXT PRIMARY KEY,
  run_id      TEXT NOT NULL,
  seq         INTEGER NOT NULL,
  kind        TEXT NOT NULL DEFAULT 'tool',
  name        TEXT NOT NULL DEFAULT '',
  stage       TEXT NOT NULL DEFAULT '',
  status      TEXT NOT NULL DEFAULT 'ok',
  latency_ms  REAL NOT NULL DEFAULT 0,
  cost_tokens INTEGER NOT NULL DEFAULT 0,
  cost_kind   TEXT NOT NULL DEFAULT 'zero_token',
  summary     TEXT NOT NULL DEFAULT '',
  error       TEXT NOT NULL DEFAULT '',
  payload_json TEXT NOT NULL DEFAULT '{}',
  created_at  TEXT NOT NULL,
  UNIQUE (run_id, seq)
)""",
        """CREATE TABLE IF NOT EXISTS agent_decisions (
  id            TEXT PRIMARY KEY,
  run_id        TEXT NOT NULL,
  seq           INTEGER NOT NULL,
  stage         TEXT NOT NULL DEFAULT '',
  subject       TEXT NOT NULL DEFAULT '',
  decision      TEXT NOT NULL DEFAULT '',
  reason        TEXT NOT NULL DEFAULT '',
  triggers_json TEXT NOT NULL DEFAULT '[]',
  from_tier     TEXT NOT NULL DEFAULT '',
  to_tier       TEXT NOT NULL DEFAULT '',
  evidence_json TEXT NOT NULL DEFAULT '{}',
  created_at    TEXT NOT NULL,
  UNIQUE (run_id, seq)
)""",
    ],
}

V3_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_agent_runs_owner"
    " ON agent_runs(tenant_id, user_id, started_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_agent_runs_task ON agent_runs(task_id, started_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_agent_runs_role ON agent_runs(role, status)",
    "CREATE INDEX IF NOT EXISTS idx_agent_steps_run ON agent_steps(run_id, seq)",
    "CREATE INDEX IF NOT EXISTS idx_agent_decisions_run ON agent_decisions(run_id, seq)",
]

#: 版本 4：跨模态检索（004）的索引元数据、向量、outbox 与检索审计。
#: P0/P1 只用文本记录；向量列以 JSON 存储，避免在 pgvector 未安装时让迁移失败。
#: 真实 EmbeddingGemma 接入后，可在 V5 增加 `halfvec(768)` 列并回填，不改变记录表。
_V4_SQLITE = [
    """CREATE TABLE IF NOT EXISTS embedding_profiles (
  id                    TEXT PRIMARY KEY,
  family                TEXT NOT NULL DEFAULT '',
  model_id              TEXT NOT NULL DEFAULT '',
  revision              TEXT NOT NULL DEFAULT '',
  modalities_json       TEXT NOT NULL DEFAULT '[]',
  encoder_config_json   TEXT NOT NULL DEFAULT '{}',
  dimension             INTEGER NOT NULL DEFAULT 768,
  mrl_dims_json         TEXT NOT NULL DEFAULT '[512,256,128]',
  max_tokens            INTEGER NOT NULL DEFAULT 8192,
  normalize             INTEGER NOT NULL DEFAULT 1,
  distance              TEXT NOT NULL DEFAULT 'cosine',
  dtype                 TEXT NOT NULL DEFAULT 'bf16',
  quantization          TEXT NOT NULL DEFAULT 'none',
  prompt_version        TEXT NOT NULL DEFAULT '',
  license               TEXT NOT NULL DEFAULT '',
  semantic              INTEGER NOT NULL DEFAULT 0,
  fingerprint           TEXT NOT NULL UNIQUE,
  status                TEXT NOT NULL DEFAULT 'active',
  created_at            TEXT NOT NULL
)""",
    """CREATE TABLE IF NOT EXISTS index_generations (
  id            TEXT PRIMARY KEY,
  tenant_id     TEXT NOT NULL,
  user_id       TEXT NOT NULL DEFAULT '',
  profile_id    TEXT NOT NULL DEFAULT '',
  generation_no INTEGER NOT NULL DEFAULT 1,
  status        TEXT NOT NULL DEFAULT 'active',
  created_at    TEXT NOT NULL,
  activated_at  TEXT,
  retired_at    TEXT,
  UNIQUE (tenant_id, generation_no)
)""",
    """CREATE TABLE IF NOT EXISTS index_records (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  generation_id   TEXT NOT NULL,
  tenant_id       TEXT NOT NULL,
  user_id         TEXT NOT NULL,
  video_id        TEXT NOT NULL DEFAULT '',
  task_id         TEXT NOT NULL DEFAULT '',
  event_id        TEXT NOT NULL DEFAULT '',
  report_id       TEXT NOT NULL DEFAULT '',
  source_id       TEXT NOT NULL,
  content_type    TEXT NOT NULL,
  source_type     TEXT NOT NULL DEFAULT 'analysis',
  doc_group_id    TEXT NOT NULL DEFAULT '',
  scenario_pack   TEXT NOT NULL DEFAULT '',
  language        TEXT NOT NULL DEFAULT '',
  title_zh        TEXT NOT NULL DEFAULT '',
  title_en        TEXT NOT NULL DEFAULT '',
  snippet_zh      TEXT NOT NULL DEFAULT '',
  snippet_en      TEXT NOT NULL DEFAULT '',
  text_norm       TEXT NOT NULL DEFAULT '',
  t_start         REAL,
  t_end           REAL,
  thumb_key       TEXT NOT NULL DEFAULT '',
  camera_id       TEXT NOT NULL DEFAULT '',
  site_id         TEXT NOT NULL DEFAULT '',
  geo_json        TEXT NOT NULL DEFAULT '{}',
  confidence      REAL,
  status          TEXT NOT NULL DEFAULT 'active',
  attributes_json TEXT NOT NULL DEFAULT '{}',
  evidence_json   TEXT NOT NULL DEFAULT '{}',
  created_at      TEXT NOT NULL,
  updated_at      TEXT NOT NULL,
  UNIQUE (generation_id, tenant_id, source_type, content_type, source_id)
)""",
    """CREATE TABLE IF NOT EXISTS index_vectors (
  record_id   BIGINT NOT NULL,
  profile_id  TEXT NOT NULL,
  vector_json TEXT NOT NULL DEFAULT '[]',
  norm        REAL NOT NULL DEFAULT 0,
  created_at  TEXT NOT NULL,
  PRIMARY KEY (record_id, profile_id)
)""",
    """CREATE TABLE IF NOT EXISTS index_outbox (
  id           TEXT PRIMARY KEY,
  tenant_id    TEXT NOT NULL,
  user_id      TEXT NOT NULL DEFAULT '',
  task_id      TEXT NOT NULL DEFAULT '',
  video_id     TEXT NOT NULL DEFAULT '',
  kind         TEXT NOT NULL DEFAULT 'task',
  status       TEXT NOT NULL DEFAULT 'pending',
  attempts     INTEGER NOT NULL DEFAULT 0,
  last_error   TEXT NOT NULL DEFAULT '',
  payload_json TEXT NOT NULL DEFAULT '{}',
  created_at   TEXT NOT NULL,
  updated_at   TEXT NOT NULL,
  UNIQUE (tenant_id, task_id, kind)
)""",
    """CREATE TABLE IF NOT EXISTS search_audit (
  id              TEXT PRIMARY KEY,
  tenant_id       TEXT NOT NULL,
  user_id         TEXT NOT NULL DEFAULT '',
  modality        TEXT NOT NULL DEFAULT 'text',
  query_len       INTEGER NOT NULL DEFAULT 0,
  filters_json    TEXT NOT NULL DEFAULT '{}',
  hits            INTEGER NOT NULL DEFAULT 0,
  took_ms         REAL NOT NULL DEFAULT 0,
  degraded        INTEGER NOT NULL DEFAULT 0,
  degraded_reason TEXT NOT NULL DEFAULT '',
  created_at      TEXT NOT NULL
)""",
]

V5_TABLES = {
    "sqlite": [
        """CREATE TABLE IF NOT EXISTS space_projections (
  id            TEXT PRIMARY KEY,
  tenant_id     TEXT NOT NULL,
  user_id       TEXT NOT NULL,
  profile_id    TEXT NOT NULL,
  generation_id TEXT NOT NULL,
  algo          TEXT NOT NULL,
  point_count   INTEGER NOT NULL DEFAULT 0,
  sampled       INTEGER NOT NULL DEFAULT 0,
  payload_json  TEXT NOT NULL DEFAULT '{}',
  created_at    TEXT NOT NULL,
  UNIQUE (tenant_id, user_id, profile_id)
)"""
    ],
}
V5_TABLES["postgresql"] = [stmt for stmt in V5_TABLES["sqlite"]]

V5_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_space_projections_owner"
    " ON space_projections(tenant_id, user_id)",
]


V4_TABLES = {
    "sqlite": _V4_SQLITE,
    "postgresql": [
        stmt.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "BIGSERIAL PRIMARY KEY")
        for stmt in _V4_SQLITE
    ],
}

V4_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_index_records_owner"
    " ON index_records(tenant_id, user_id, status, content_type)",
    "CREATE INDEX IF NOT EXISTS idx_index_records_task"
    " ON index_records(tenant_id, task_id, status)",
    "CREATE INDEX IF NOT EXISTS idx_index_records_video"
    " ON index_records(tenant_id, video_id, status)",
    "CREATE INDEX IF NOT EXISTS idx_index_outbox_status ON index_outbox(status, created_at)",
    "CREATE INDEX IF NOT EXISTS idx_index_vectors_profile ON index_vectors(profile_id)",
    "CREATE INDEX IF NOT EXISTS idx_search_audit_tenant ON search_audit(tenant_id, created_at DESC)",
]



#: 版本 6：011 的 Agent 核心（计划/证据/路由/包版本/Recipe/运行记录/预警/动作）。
#: 全部是加法；不修改既有 tasks/videos/conversations 的语义。
_V6_SQLITE = [
    """CREATE TABLE IF NOT EXISTS agent_plans (
  plan_id             TEXT PRIMARY KEY,
  tenant_id           TEXT NOT NULL,
  user_id             TEXT NOT NULL,
  run_id              TEXT NOT NULL DEFAULT '',
  conversation_id     TEXT NOT NULL DEFAULT '',
  level               TEXT NOT NULL DEFAULT 'A3',
  status              TEXT NOT NULL DEFAULT 'draft',
  version             INTEGER NOT NULL DEFAULT 1,
  plan_json           TEXT NOT NULL DEFAULT '{}',
  confirmation_hash   TEXT NOT NULL DEFAULT '',
  confirmation_expires_at TEXT,
  created_at          TEXT NOT NULL,
  updated_at          TEXT NOT NULL
)""",
    """CREATE TABLE IF NOT EXISTS observations (
  observation_id   TEXT PRIMARY KEY,
  tenant_id        TEXT NOT NULL,
  user_id          TEXT NOT NULL,
  run_id           TEXT NOT NULL DEFAULT '',
  task_id          TEXT NOT NULL DEFAULT '',
  video_id         TEXT NOT NULL DEFAULT '',
  source_type      TEXT NOT NULL DEFAULT '',
  source_id        TEXT NOT NULL DEFAULT '',
  t_start          REAL NOT NULL DEFAULT 0,
  t_end            REAL NOT NULL DEFAULT 0,
  modality         TEXT NOT NULL DEFAULT 'visual',
  content_json     TEXT NOT NULL DEFAULT '{}',
  method_json      TEXT NOT NULL DEFAULT '{}',
  confidence_json  TEXT NOT NULL DEFAULT '{}',
  evidence_ref_json TEXT NOT NULL DEFAULT '{}',
  region_json      TEXT NOT NULL DEFAULT '{}',
  created_at       TEXT NOT NULL
)""",
    """CREATE TABLE IF NOT EXISTS claims (
  claim_id         TEXT PRIMARY KEY,
  tenant_id        TEXT NOT NULL,
  user_id          TEXT NOT NULL,
  run_id           TEXT NOT NULL DEFAULT '',
  task_id          TEXT NOT NULL DEFAULT '',
  pack_id          TEXT NOT NULL DEFAULT '',
  statement_zh     TEXT NOT NULL DEFAULT '',
  statement_en     TEXT NOT NULL DEFAULT '',
  subject_type     TEXT NOT NULL DEFAULT 'event',
  subject_id       TEXT NOT NULL DEFAULT '',
  predicate        TEXT NOT NULL DEFAULT '',
  value_json       TEXT NOT NULL DEFAULT 'null',
  state            TEXT NOT NULL DEFAULT 'unverified',
  confidence_json  TEXT NOT NULL DEFAULT '{}',
  method_json      TEXT NOT NULL DEFAULT '{}',
  review_json      TEXT,
  citations_json   TEXT NOT NULL DEFAULT '[]',
  high_risk        INTEGER NOT NULL DEFAULT 0,
  created_at       TEXT NOT NULL,
  updated_at       TEXT NOT NULL
)""",
    """CREATE TABLE IF NOT EXISTS claim_evidence (
  claim_id        TEXT NOT NULL,
  observation_id  TEXT NOT NULL,
  role            TEXT NOT NULL DEFAULT 'support',
  weight          REAL NOT NULL DEFAULT 1.0,
  note            TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (claim_id, observation_id, role)
)""",
    """CREATE TABLE IF NOT EXISTS routing_decisions (
  routing_id      TEXT PRIMARY KEY,
  tenant_id       TEXT NOT NULL,
  user_id         TEXT NOT NULL,
  run_id          TEXT NOT NULL DEFAULT '',
  step_run_id     TEXT NOT NULL DEFAULT '',
  request_json    TEXT NOT NULL DEFAULT '{}',
  candidates_json TEXT NOT NULL DEFAULT '[]',
  selected        TEXT NOT NULL DEFAULT '',
  fallback_json   TEXT NOT NULL DEFAULT '[]',
  failure_reason  TEXT NOT NULL DEFAULT '',
  versions_json   TEXT NOT NULL DEFAULT '{}',
  created_at      TEXT NOT NULL
)""",
    """CREATE TABLE IF NOT EXISTS pack_versions (
  pack_id        TEXT NOT NULL,
  version        TEXT NOT NULL,
  tenant_id      TEXT NOT NULL DEFAULT '',
  status         TEXT NOT NULL DEFAULT 'published',
  maturity       TEXT NOT NULL DEFAULT 'draft',
  manifest_json  TEXT NOT NULL DEFAULT '{}',
  created_by     TEXT NOT NULL DEFAULT '',
  created_at     TEXT NOT NULL,
  PRIMARY KEY (pack_id, version, tenant_id)
)""",
    """CREATE TABLE IF NOT EXISTS recipe_runs (
  run_id           TEXT PRIMARY KEY,
  tenant_id        TEXT NOT NULL,
  user_id          TEXT NOT NULL,
  task_id          TEXT NOT NULL DEFAULT '',
  conversation_id  TEXT NOT NULL DEFAULT '',
  recipe_id        TEXT NOT NULL,
  recipe_version   TEXT NOT NULL,
  pack_id          TEXT NOT NULL DEFAULT '',
  status           TEXT NOT NULL DEFAULT 'running',
  failure_reason   TEXT NOT NULL DEFAULT '',
  budget_json      TEXT NOT NULL DEFAULT '{}',
  degradations_json TEXT NOT NULL DEFAULT '[]',
  versions_json    TEXT NOT NULL DEFAULT '{}',
  started_at       TEXT NOT NULL,
  ended_at         TEXT
)""",
    """CREATE TABLE IF NOT EXISTS recipe_steps (
  id                   INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id               TEXT NOT NULL,
  seq                  INTEGER NOT NULL,
  step_id              TEXT NOT NULL,
  use_id               TEXT NOT NULL DEFAULT '',
  status               TEXT NOT NULL DEFAULT 'pending',
  latency_ms           REAL NOT NULL DEFAULT 0,
  observation_ids_json TEXT NOT NULL DEFAULT '[]',
  error_code           TEXT NOT NULL DEFAULT '',
  degraded             INTEGER NOT NULL DEFAULT 0,
  attempt              INTEGER NOT NULL DEFAULT 1,
  output_summary       TEXT NOT NULL DEFAULT '',
  UNIQUE (run_id, seq)
)""",
    """CREATE TABLE IF NOT EXISTS benchmark_cards (
  card_id                 TEXT PRIMARY KEY,
  pack_id                 TEXT NOT NULL,
  version                 TEXT NOT NULL,
  dataset                 TEXT NOT NULL DEFAULT '',
  sample_size             INTEGER NOT NULL DEFAULT 0,
  metrics_json            TEXT NOT NULL DEFAULT '{}',
  known_limitations_json  TEXT NOT NULL DEFAULT '[]',
  maturity                TEXT NOT NULL DEFAULT 'draft',
  published_at            TEXT,
  created_at              TEXT NOT NULL
)""",
    """CREATE TABLE IF NOT EXISTS agent_run_records (
  run_id           TEXT PRIMARY KEY,
  tenant_id        TEXT NOT NULL,
  user_id          TEXT NOT NULL,
  conversation_id  TEXT NOT NULL DEFAULT '',
  task_id          TEXT NOT NULL DEFAULT '',
  status           TEXT NOT NULL DEFAULT 'completed',
  record_json      TEXT NOT NULL DEFAULT '{}',
  created_at       TEXT NOT NULL
)""",
    """CREATE TABLE IF NOT EXISTS alerts (
  alert_id           TEXT PRIMARY KEY,
  tenant_id          TEXT NOT NULL,
  user_id            TEXT NOT NULL,
  pack_id            TEXT NOT NULL DEFAULT '',
  task_id            TEXT NOT NULL DEFAULT '',
  event_id           TEXT NOT NULL DEFAULT '',
  risk_type          TEXT NOT NULL DEFAULT '',
  severity           TEXT NOT NULL DEFAULT 'medium',
  claim_ids_json     TEXT NOT NULL DEFAULT '[]',
  citation_ids_json  TEXT NOT NULL DEFAULT '[]',
  recommendation_zh  TEXT NOT NULL DEFAULT '',
  recommendation_en  TEXT NOT NULL DEFAULT '',
  assignee           TEXT NOT NULL DEFAULT '',
  queue              TEXT NOT NULL DEFAULT '',
  status             TEXT NOT NULL DEFAULT 'open',
  review_json        TEXT NOT NULL DEFAULT '{}',
  created_at         TEXT NOT NULL,
  updated_at         TEXT NOT NULL
)""",
    """CREATE TABLE IF NOT EXISTS alert_transitions (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  alert_id     TEXT NOT NULL,
  tenant_id    TEXT NOT NULL,
  from_status  TEXT NOT NULL DEFAULT '',
  to_status    TEXT NOT NULL,
  actor        TEXT NOT NULL DEFAULT '',
  user_id      TEXT NOT NULL DEFAULT '',
  note         TEXT NOT NULL DEFAULT '',
  created_at   TEXT NOT NULL
)""",
    """CREATE TABLE IF NOT EXISTS action_requests (
  request_id       TEXT PRIMARY KEY,
  tenant_id        TEXT NOT NULL,
  user_id          TEXT NOT NULL,
  action           TEXT NOT NULL,
  payload_json     TEXT NOT NULL DEFAULT '{}',
  status           TEXT NOT NULL DEFAULT 'proposed',
  confirmation_hash TEXT NOT NULL DEFAULT '',
  expires_at       TEXT,
  result_json      TEXT NOT NULL DEFAULT '{}',
  created_at       TEXT NOT NULL,
  updated_at       TEXT NOT NULL
)""",
]

_V6_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_agent_plans_owner ON agent_plans(tenant_id, user_id, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_agent_plans_run ON agent_plans(run_id)",
    "CREATE INDEX IF NOT EXISTS idx_observations_owner ON observations(tenant_id, user_id, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_observations_video ON observations(tenant_id, video_id, t_start)",
    "CREATE INDEX IF NOT EXISTS idx_observations_task ON observations(tenant_id, task_id)",
    "CREATE INDEX IF NOT EXISTS idx_claims_owner ON claims(tenant_id, user_id, state, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_claims_task ON claims(tenant_id, task_id)",
    "CREATE INDEX IF NOT EXISTS idx_claim_evidence_obs ON claim_evidence(observation_id)",
    "CREATE INDEX IF NOT EXISTS idx_routing_owner ON routing_decisions(tenant_id, user_id, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_routing_run ON routing_decisions(run_id)",
    "CREATE INDEX IF NOT EXISTS idx_recipe_runs_owner ON recipe_runs(tenant_id, user_id, started_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_recipe_steps_run ON recipe_steps(run_id, seq)",
    "CREATE INDEX IF NOT EXISTS idx_benchmark_pack ON benchmark_cards(pack_id, version)",
    "CREATE INDEX IF NOT EXISTS idx_agent_run_records_owner ON agent_run_records(tenant_id, user_id, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_alerts_owner ON alerts(tenant_id, user_id, status, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_alerts_task ON alerts(tenant_id, task_id)",
    "CREATE INDEX IF NOT EXISTS idx_alert_transitions_alert ON alert_transitions(alert_id, created_at)",
    "CREATE INDEX IF NOT EXISTS idx_action_requests_owner ON action_requests(tenant_id, user_id, created_at DESC)",
]

V6_TABLES = {
    "sqlite": _V6_SQLITE,
    "postgresql": [
        stmt.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "BIGSERIAL PRIMARY KEY")
        for stmt in _V6_SQLITE
    ],
}

#: 版本 7：预警反馈（US4）。独立成版，保证已经升到 v6 的库也能补表。
_V7_SQLITE = [
    """CREATE TABLE IF NOT EXISTS alert_feedback (
  feedback_id  TEXT PRIMARY KEY,
  tenant_id    TEXT NOT NULL,
  user_id      TEXT NOT NULL,
  alert_id     TEXT NOT NULL,
  verdict      TEXT NOT NULL DEFAULT '',
  note         TEXT NOT NULL DEFAULT '',
  eval_hint    TEXT NOT NULL DEFAULT '',
  created_at   TEXT NOT NULL
)""",
]
V7_TABLES = {
    "sqlite": _V7_SQLITE,
    "postgresql": [stmt for stmt in _V7_SQLITE],
}
V7_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_alert_feedback_owner"
    " ON alert_feedback(tenant_id, user_id, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_alert_feedback_alert"
    " ON alert_feedback(alert_id, created_at)",
]


#: 版本 12：领域包灰度发布（canary 百分比，按租户稳定分桶）。
V12_COLUMNS = [
    ("pack_versions", "channel", "TEXT NOT NULL DEFAULT 'stable'"),
    ("pack_versions", "rollout_percent", "INTEGER NOT NULL DEFAULT 100"),
]


#: 版本 13：012 深推理的分层时间索引与证据记忆（全部加法，不改既有表语义）。
#: 约束只做数据库能可靠保证的部分（时间有序）；“同层不重叠”“window 覆盖 100%”
#: 这类跨行不变量由 `retrieval/segments.py` 与 `segment_repo.py` 写入前后校验。
_V13_SQLITE = [
    """CREATE TABLE IF NOT EXISTS temporal_segments (
  segment_id      TEXT PRIMARY KEY,
  tenant_id       TEXT NOT NULL,
  user_id         TEXT NOT NULL,
  video_id        TEXT NOT NULL,
  task_id         TEXT NOT NULL DEFAULT '',
  parent_id       TEXT NOT NULL DEFAULT '',
  level           TEXT NOT NULL,
  t_start         REAL NOT NULL,
  t_end           REAL NOT NULL,
  method          TEXT NOT NULL,
  version         TEXT NOT NULL,
  change_score    REAL NOT NULL DEFAULT 0,
  keyframe_count  INTEGER NOT NULL DEFAULT 0,
  attributes_json TEXT NOT NULL DEFAULT '{}',
  created_at      TEXT NOT NULL,
  CHECK (t_end > t_start)
)""",
    """CREATE TABLE IF NOT EXISTS memory_summaries (
  summary_id       TEXT PRIMARY KEY,
  tenant_id        TEXT NOT NULL,
  user_id          TEXT NOT NULL,
  video_id         TEXT NOT NULL DEFAULT '',
  task_id          TEXT NOT NULL DEFAULT '',
  kind             TEXT NOT NULL,
  t_start          REAL NOT NULL DEFAULT 0,
  t_end            REAL NOT NULL DEFAULT 0,
  content_zh       TEXT NOT NULL DEFAULT '',
  content_en       TEXT NOT NULL DEFAULT '',
  evidence_ids_json TEXT NOT NULL DEFAULT '[]',
  method_json      TEXT NOT NULL DEFAULT '{}',
  version          TEXT NOT NULL,
  created_at       TEXT NOT NULL,
  CHECK (t_end >= t_start),
  CHECK (length(content_zh) > 0 AND length(content_en) > 0)
)""",
    """CREATE TABLE IF NOT EXISTS negative_findings (
  finding_id      TEXT PRIMARY KEY,
  tenant_id       TEXT NOT NULL,
  user_id         TEXT NOT NULL,
  video_id        TEXT NOT NULL DEFAULT '',
  task_id         TEXT NOT NULL DEFAULT '',
  subject         TEXT NOT NULL,
  t_start         REAL NOT NULL DEFAULT 0,
  t_end           REAL NOT NULL DEFAULT 0,
  method          TEXT NOT NULL,
  coverage_json   TEXT NOT NULL DEFAULT '{}',
  index_version   TEXT NOT NULL DEFAULT '',
  reason          TEXT NOT NULL,
  created_at      TEXT NOT NULL,
  CHECK (t_end >= t_start)
)""",
]
V13_TABLES = {"sqlite": _V13_SQLITE, "postgresql": [stmt for stmt in _V13_SQLITE]}
V13_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_segments_owner_video"
    " ON temporal_segments(tenant_id, user_id, video_id, level, t_start)",
    "CREATE INDEX IF NOT EXISTS idx_segments_version"
    " ON temporal_segments(tenant_id, user_id, video_id, version)",
    "CREATE INDEX IF NOT EXISTS idx_memory_summaries_owner"
    " ON memory_summaries(tenant_id, user_id, video_id, kind, t_start)",
    "CREATE INDEX IF NOT EXISTS idx_negative_findings_owner"
    " ON negative_findings(tenant_id, user_id, video_id, t_start)",
]
#: `index_records.segment_id`：旧记录保持 ''，深推理走固定窗回退并声明 `index_stale`。
V13_COLUMNS = [
    ("index_records", "segment_id", "TEXT NOT NULL DEFAULT ''"),
]


#: 版本 14：012 可恢复运行事件与不可变回答/报告/反馈事实源。
_V14_SQLITE = [
    """CREATE TABLE IF NOT EXISTS agent_run_events (
  event_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, tenant_id TEXT NOT NULL,
  user_id TEXT NOT NULL, seq INTEGER NOT NULL, type TEXT NOT NULL,
  round_index INTEGER, payload_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL,
  UNIQUE (run_id, seq)
)""",
    """CREATE TABLE IF NOT EXISTS reasoning_answer_snapshots (
  snapshot_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, tenant_id TEXT NOT NULL,
  user_id TEXT NOT NULL, answer_version INTEGER NOT NULL, answer_json TEXT NOT NULL,
  trace_json TEXT NOT NULL, source_snapshot_id TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL,
  UNIQUE (run_id, answer_version)
)""",
    """CREATE TABLE IF NOT EXISTS reasoning_corrections (
  correction_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, tenant_id TEXT NOT NULL,
  user_id TEXT NOT NULL, source_answer_version INTEGER NOT NULL, target_run_id TEXT NOT NULL DEFAULT '',
  target_answer_version INTEGER, expected_plan_version TEXT NOT NULL DEFAULT '',
  correction_json TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL
)""",
    """CREATE TABLE IF NOT EXISTS evidence_artifacts (
  artifact_id TEXT NOT NULL, artifact_version INTEGER NOT NULL,
  run_id TEXT NOT NULL, tenant_id TEXT NOT NULL,
  user_id TEXT NOT NULL, answer_version INTEGER NOT NULL, observation_id TEXT NOT NULL,
  kind TEXT NOT NULL, source_hash TEXT NOT NULL, overlay_json TEXT NOT NULL DEFAULT '{}',
  object_key TEXT NOT NULL, created_at TEXT NOT NULL,
  PRIMARY KEY (artifact_id, artifact_version)
)""",
    """CREATE TABLE IF NOT EXISTS reasoning_reports (
  report_id TEXT NOT NULL, report_version INTEGER NOT NULL, report_run_id TEXT NOT NULL,
  run_id TEXT NOT NULL, tenant_id TEXT NOT NULL,
  user_id TEXT NOT NULL, answer_version INTEGER NOT NULL, snapshot_id TEXT NOT NULL,
  template_id TEXT NOT NULL, report_json TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'ready',
  created_at TEXT NOT NULL, PRIMARY KEY (report_id, report_version)
)""",
    """CREATE TABLE IF NOT EXISTS reasoning_feedback (
  feedback_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, tenant_id TEXT NOT NULL,
  user_id TEXT NOT NULL, answer_version INTEGER NOT NULL, claim_id TEXT NOT NULL DEFAULT '',
  rating TEXT NOT NULL, comment TEXT NOT NULL DEFAULT '', feedback_json TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'recorded', created_at TEXT NOT NULL
)""",
    """CREATE TABLE IF NOT EXISTS improvement_releases (
  release_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, user_id TEXT NOT NULL,
  kind TEXT NOT NULL, version TEXT NOT NULL, status TEXT NOT NULL, rollout_percent INTEGER NOT NULL DEFAULT 0,
  evaluation_json TEXT NOT NULL DEFAULT '{}', asset_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL
)""",
]
V14_TABLES = {"sqlite": _V14_SQLITE, "postgresql": [stmt for stmt in _V14_SQLITE]}
V14_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_run_events_owner ON agent_run_events(tenant_id, user_id, run_id, seq)",
    "CREATE INDEX IF NOT EXISTS idx_answer_snapshots_owner ON reasoning_answer_snapshots(tenant_id, user_id, run_id, answer_version)",
    "CREATE INDEX IF NOT EXISTS idx_artifacts_owner ON evidence_artifacts(tenant_id, user_id, run_id, answer_version)",
    "CREATE INDEX IF NOT EXISTS idx_feedback_owner ON reasoning_feedback(tenant_id, user_id, run_id, created_at)",
]


#: 版本 15：区域闯入监测（014）——区域预设表 + 任务参数列。
_V15_SQLITE = [
    """CREATE TABLE IF NOT EXISTS zone_presets (
  id         TEXT PRIMARY KEY,
  tenant_id  TEXT NOT NULL,
  user_id    TEXT NOT NULL,
  video_id   TEXT NOT NULL,
  name       TEXT NOT NULL,
  polygon    TEXT NOT NULL,
  params     TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  deleted_at TEXT
)""",
]
V15_TABLES = {"sqlite": _V15_SQLITE, "postgresql": [stmt for stmt in _V15_SQLITE]}
V15_COLUMNS = [
    ("tasks", "params", "TEXT NOT NULL DEFAULT ''"),
]
V15_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_zone_presets_owner"
    " ON zone_presets(tenant_id, user_id, video_id, name)",
]


#: 版本 16：视频/大图并行分析（016）——只加运行索引与基线对比，不存任务明细。
#: 明细的事实源是产物目录（引擎子进程没有 DB 凭证）；这里只是可重建的投影。
_V16_SQLITE = [
    """CREATE TABLE IF NOT EXISTS superpod_runs (
  run_id            TEXT PRIMARY KEY,
  tenant_id         TEXT NOT NULL,
  user_id           TEXT NOT NULL,
  task_id           TEXT,
  media_kind        TEXT NOT NULL,
  media_id          TEXT NOT NULL,
  mode              TEXT NOT NULL,
  status            TEXT NOT NULL,
  plan_hash         TEXT NOT NULL,
  budget_json       TEXT NOT NULL DEFAULT '{}',
  started_at        TEXT,
  finished_at       TEXT,
  cost_total        REAL,
  cost_status       TEXT NOT NULL DEFAULT 'unavailable',
  coverage_json     TEXT NOT NULL DEFAULT '{}',
  degradations_json TEXT NOT NULL DEFAULT '[]',
  first_evidence_at TEXT,
  error_json        TEXT,
  created_at        TEXT NOT NULL
)""",
    """CREATE TABLE IF NOT EXISTS superpod_workers (
  worker_id     TEXT NOT NULL,
  version       TEXT NOT NULL,
  kind          TEXT NOT NULL,
  deterministic INTEGER NOT NULL,
  cost_tier     TEXT NOT NULL,
  p50_ms        INTEGER,
  p95_ms        INTEGER,
  health        TEXT NOT NULL,
  enabled       INTEGER NOT NULL,
  updated_at    TEXT NOT NULL,
  PRIMARY KEY (worker_id, version)
)""",
    """CREATE TABLE IF NOT EXISTS superpod_baselines (
  comparison_id TEXT PRIMARY KEY,
  run_id        TEXT NOT NULL,
  baseline_kind TEXT NOT NULL,
  metrics_json  TEXT NOT NULL,
  created_at    TEXT NOT NULL
)""",
]
V16_TABLES = {"sqlite": _V16_SQLITE, "postgresql": [stmt for stmt in _V16_SQLITE]}
V16_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_superpod_runs_owner"
    " ON superpod_runs(tenant_id, user_id, created_at)",
    "CREATE INDEX IF NOT EXISTS idx_superpod_baselines_run ON superpod_baselines(run_id)",
]


#: 版本 17：媒体类型与栅格元数据（016 平台图像入口）。
#: `videos` 表继续承载"一次分析对应的一份媒体"；`media_kind` 区分视频与栅格，
#: `media_meta_json` 只存可公开的尺寸/CRS/仿射，不存绝对路径与凭证。
V17_COLUMNS = [
    ("videos", "media_kind", "TEXT NOT NULL DEFAULT 'video'"),
    ("videos", "media_meta_json", "TEXT NOT NULL DEFAULT '{}'"),
]
V17_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_videos_kind"
    " ON videos(tenant_id, user_id, media_kind, created_at DESC)",
]


#: 版本 11：边缘离线缓存（断网时先入 outbox，恢复后显式同步）。
_V11_SQLITE = [
    """CREATE TABLE IF NOT EXISTS edge_sync_outbox (
  id           TEXT PRIMARY KEY,
  tenant_id    TEXT NOT NULL,
  user_id      TEXT NOT NULL,
  payload_json TEXT NOT NULL DEFAULT '[]',
  status       TEXT NOT NULL DEFAULT 'pending',
  attempts     INTEGER NOT NULL DEFAULT 0,
  last_error   TEXT NOT NULL DEFAULT '',
  created_at   TEXT NOT NULL,
  updated_at   TEXT NOT NULL
)""",
]
V11_TABLES = {"sqlite": _V11_SQLITE, "postgresql": [stmt for stmt in _V11_SQLITE]}
V11_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_edge_outbox_owner"
    " ON edge_sync_outbox(tenant_id, user_id, status, created_at)",
]


#: 版本 10：扩展注册（算法/规则/报告片段/UI 组件），只做元数据登记，不动态执行。
_V10_SQLITE = [
    """CREATE TABLE IF NOT EXISTS extension_registrations (
  extension_id     TEXT PRIMARY KEY,
  tenant_id        TEXT NOT NULL DEFAULT '',
  kind             TEXT NOT NULL,
  name_zh          TEXT NOT NULL,
  name_en          TEXT NOT NULL,
  version          TEXT NOT NULL,
  entrypoint       TEXT NOT NULL,
  enabled          INTEGER NOT NULL DEFAULT 1,
  maturity         TEXT NOT NULL DEFAULT 'draft',
  evaluation_json  TEXT NOT NULL DEFAULT '{}',
  created_at       TEXT NOT NULL
)""",
]
V10_TABLES = {
    "sqlite": _V10_SQLITE,
    "postgresql": [stmt for stmt in _V10_SQLITE],
}
V10_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_extension_owner"
    " ON extension_registrations(tenant_id, kind, enabled)",
]


#: 版本 9：边缘同步冲突（保留双方证据，不静默覆盖）。
_V9_SQLITE = [
    """CREATE TABLE IF NOT EXISTS edge_sync_conflicts (
  id              TEXT PRIMARY KEY,
  tenant_id       TEXT NOT NULL,
  user_id         TEXT NOT NULL,
  observation_id  TEXT NOT NULL,
  reason          TEXT NOT NULL DEFAULT '',
  local_json      TEXT NOT NULL DEFAULT '{}',
  remote_json     TEXT NOT NULL DEFAULT '{}',
  resolved        INTEGER NOT NULL DEFAULT 0,
  created_at      TEXT NOT NULL
)""",
]
V9_TABLES = {
    "sqlite": _V9_SQLITE,
    "postgresql": [stmt for stmt in _V9_SQLITE],
}
V9_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_edge_conflicts_owner"
    " ON edge_sync_conflicts(tenant_id, user_id, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_edge_conflicts_obs"
    " ON edge_sync_conflicts(tenant_id, observation_id)",
]


#: 版本 8：视频点位/拍摄时间元数据（US5 多视频时间线）；加法列。
V8_COLUMNS = [
    ("videos", "camera_id", "TEXT NOT NULL DEFAULT ''"),
    ("videos", "site_id", "TEXT NOT NULL DEFAULT ''"),
    ("videos", "capture_time", "TEXT NOT NULL DEFAULT ''"),
    ("videos", "timezone", "TEXT NOT NULL DEFAULT ''"),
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


def _needs(db: "Database", version: int) -> bool:
    """该版本是否**尚未**应用（逐版本判定，不依赖 MAX(version)）。

    为什么不用 `_version(db) < N`：那是"水位线"语义，要求版本号必须严格按
    发布顺序分配。设计期先给后实现的规格占号（017 占 V23、040 占 V24）时，
    先 ship 的那个会把水位顶到 24，后写的 V23 块从此永远不会执行——
    表悄悄缺失，而迁移日志显示"已是最新版本"。2026-11-10 之前 20 个块
    全是水位线写法，属于同一颗地雷。
    改成"该 version 行存在与否"后，版本号之间不再有隐性顺序依赖：
    晚到的 V23 会照常补跑，`applied` 如实列出真正执行过的版本。
    """
    row = db.one("SELECT 1 AS x FROM schema_meta WHERE version = ?", (version,))
    return row is None


def apply(db: "Database") -> dict:
    """把库升到当前版本；返回 `{from, to, dialect, applied}`。"""
    started = _version(db) if _table_exists(db, "schema_meta") else 0
    with db.tx() as cur:
        cur.execute(SCHEMA_META_SQL)
    applied: list[int] = []

    if _needs(db, 1):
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

    if _needs(db, 2):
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

    if _needs(db, 3):
        for stmt in V3_TABLES[db.dialect]:
            with db.tx() as cur:
                cur.execute(stmt)
        for stmt in V3_INDEXES:
            with db.tx() as cur:
                cur.execute(stmt)
        _record(db, 3, "agent runs / steps / decisions")
        applied.append(3)

    if _needs(db, 4):
        for stmt in V4_TABLES[db.dialect]:
            with db.tx() as cur:
                cur.execute(stmt)
        for stmt in V4_INDEXES:
            with db.tx() as cur:
                cur.execute(stmt)
        _record(db, 4, "retrieval index records / vectors / outbox / audit")
        applied.append(4)

    if _needs(db, 5):
        for stmt in V5_TABLES[db.dialect]:
            with db.tx() as cur:
                cur.execute(stmt)
        for stmt in V5_INDEXES:
            with db.tx() as cur:
                cur.execute(stmt)
        _record(db, 5, "retrieval space projections")
        applied.append(5)

    if _needs(db, 6):
        for stmt in V6_TABLES[db.dialect]:
            with db.tx() as cur:
                cur.execute(stmt)
        for stmt in _V6_INDEXES:
            with db.tx() as cur:
                cur.execute(stmt)
        _record(db, 6, "agent core: plans/evidence/claims/routing/packs/recipes/runs/alerts")
        applied.append(6)

    if _needs(db, 7):
        for stmt in V7_TABLES[db.dialect]:
            with db.tx() as cur:
                cur.execute(stmt)
        for stmt in V7_INDEXES:
            with db.tx() as cur:
                cur.execute(stmt)
        _record(db, 7, "alert feedback (eval loop, no historical rewrite)")
        applied.append(7)

    if _needs(db, 8):
        for table, column, ddl in V8_COLUMNS:
            if column not in _columns(db, table):
                with db.tx() as cur:
                    cur.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
        _record(db, 8, "video camera/site/capture-time metadata")
        applied.append(8)

    if _needs(db, 9):
        for stmt in V9_TABLES[db.dialect]:
            with db.tx() as cur:
                cur.execute(stmt)
        for stmt in V9_INDEXES:
            with db.tx() as cur:
                cur.execute(stmt)
        _record(db, 9, "edge sync conflicts (preserve both observations)")
        applied.append(9)

    if _needs(db, 10):
        for stmt in V10_TABLES[db.dialect]:
            with db.tx() as cur:
                cur.execute(stmt)
        for stmt in V10_INDEXES:
            with db.tx() as cur:
                cur.execute(stmt)
        _record(db, 10, "extension registrations (metadata only)")
        applied.append(10)

    if _needs(db, 11):
        for stmt in V11_TABLES[db.dialect]:
            with db.tx() as cur:
                cur.execute(stmt)
        for stmt in V11_INDEXES:
            with db.tx() as cur:
                cur.execute(stmt)
        _record(db, 11, "edge offline sync outbox")
        applied.append(11)

    if _needs(db, 12):
        for table, column, ddl in V12_COLUMNS:
            if column not in _columns(db, table):
                with db.tx() as cur:
                    cur.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
        _record(db, 12, "pack canary channel and rollout percent")
        applied.append(12)

    if _needs(db, 13):
        for stmt in V13_TABLES[db.dialect]:
            with db.tx() as cur:
                cur.execute(stmt)
        for table, column, ddl in V13_COLUMNS:
            if column not in _columns(db, table):
                with db.tx() as cur:
                    cur.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
        for stmt in V13_INDEXES:
            with db.tx() as cur:
                cur.execute(stmt)
        _record(db, 13, "deep reasoning: temporal segments / memory summaries / negative findings")
        applied.append(13)

    if _needs(db, 14):
        for stmt in V14_TABLES[db.dialect]:
            with db.tx() as cur:
                cur.execute(stmt)
        for stmt in V14_INDEXES:
            with db.tx() as cur:
                cur.execute(stmt)
        _record(db, 14, "recoverable reasoning events, answer snapshots, artifacts and feedback")
        applied.append(14)

    if _needs(db, 15):
        for stmt in V15_TABLES[db.dialect]:
            with db.tx() as cur:
                cur.execute(stmt)
        for table, column, ddl in V15_COLUMNS:
            if column not in _columns(db, table):
                with db.tx() as cur:
                    cur.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
        for stmt in V15_INDEXES:
            with db.tx() as cur:
                cur.execute(stmt)
        _record(db, 15, "zone intrusion monitoring: zone presets + task params")
        applied.append(15)

    if _needs(db, 16):
        for stmt in V16_TABLES[db.dialect]:
            with db.tx() as cur:
                cur.execute(stmt)
        for stmt in V16_INDEXES:
            with db.tx() as cur:
                cur.execute(stmt)
        _record(db, 16, "video agent superpod: run index, worker registry, baselines")
        applied.append(16)

    if _needs(db, 17):
        for table, column, ddl in V17_COLUMNS:
            if column not in _columns(db, table):
                with db.tx() as cur:
                    cur.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
        for stmt in V17_INDEXES:
            with db.tx() as cur:
                cur.execute(stmt)
        _record(db, 17, "media kind and raster metadata for image analysis")
        applied.append(17)

    if _needs(db, 20):
        for stmt in V20_TABLES[db.dialect]:
            with db.tx() as cur:
                cur.execute(stmt)
        for stmt in V20_INDEXES:
            with db.tx() as cur:
                cur.execute(stmt)
        if _table_exists(db, "extension_registrations") and \
                "superseded_by" not in _columns(db, "extension_registrations"):
            with db.tx() as cur:
                cur.execute("ALTER TABLE extension_registrations ADD COLUMN superseded_by TEXT")
        _record(db, 20, "unified pack contract: pack_installations, extension superseded_by")
        applied.append(20)

    if _needs(db, 21):
        # 030：Playbook 版本 / 发布指针 / harness 作业 / 数据集 / 评测 / 域内审计，
        # 以及 recipe_runs 的 7 个 pin 列。只做加法，不迁移旧数据（data-model §4.1/§4.3/§4.5）。
        for stmt in V21_TABLES[db.dialect]:
            with db.tx() as cur:
                cur.execute(stmt)
        for table, column, ddl in V21_COLUMNS:
            if column not in _columns(db, table):
                with db.tx() as cur:
                    cur.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
        for stmt in V21_INDEXES:
            with db.tx() as cur:
                cur.execute(stmt)
        _record(
            db,
            21,
            "playbook: versions/live/harness/datasets/evals/audit + recipe_runs pin columns",
        )
        applied.append(21)

    if _needs(db, 22):
        # 032：勘查循环七张表 + 观测的 thought/action/superseded_by。
        # 纯加法；不改既有表语义，不迁移旧数据。
        for stmt in V22_TABLES[db.dialect]:
            with db.tx() as cur:
                cur.execute(stmt)
        for table, column, ddl in V22_COLUMNS:
            if _table_exists(db, table) and column not in _columns(db, table):
                with db.tx() as cur:
                    cur.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
        for stmt in V22_INDEXES:
            with db.tx() as cur:
                cur.execute(stmt)
        _record(db, 22, "investigation loop: 7 tables + observations thought/action/superseded_by")
        applied.append(22)

    if _needs(db, 24):
        # 040：电影叙事索引六表 + 8 索引。纯加法，不迁移旧数据。
        for stmt in V24_TABLES[db.dialect]:
            with db.tx() as cur:
                cur.execute(stmt)
        for stmt in V24_INDEXES:
            with db.tx() as cur:
                cur.execute(stmt)
        _record(db, 24, "film narrative index: shots/scenes/characters/appearances/relations/indexes")
        applied.append(24)

    if _needs(db, 25):
        # 032/033 F0：唯一时基与空间断言基座。纯加法；旧状态不受影响。
        for stmt in V25_TABLES[db.dialect]:
            with db.tx() as cur:
                cur.execute(stmt)
        for stmt in V25_INDEXES:
            with db.tx() as cur:
                cur.execute(stmt)
        _record(db, 25, "timebase + spatial assertions: integer micros, SRID required, CHECK constraints")
        applied.append(25)

    if _needs(db, 26):
        # 033 P0-7：investigation_jobs 作业化（参数、快照、租约、取消、错误）。
        for table, column, ddl in V26_COLUMNS:
            if _table_exists(db, table) and column not in _columns(db, table):
                with db.tx() as cur:
                    cur.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
        _record(db, 26, "investigation jobs: params/state snapshots, lease, cancel, error")
        applied.append(26)

    if _needs(db, 28):
        # 033 T105：记忆撤回留痕（只增不改；检索侧用 NOT EXISTS 过滤）。
        for stmt in V28_TABLES[db.dialect]:
            with db.tx() as cur:
                cur.execute(stmt)
        for stmt in V28_INDEXES:
            with db.tx() as cur:
                cur.execute(stmt)
        _record(db, 28, "memory withdrawals: append-only withdrawal ledger")
        applied.append(28)

    if _needs(db, 29):
        # 033 T151：问题级证据单元（同题先查、写入幂等、缺出处不落库）。
        for stmt in V29_TABLES[db.dialect]:
            with db.tx() as cur:
                cur.execute(stmt)
        for stmt in V29_INDEXES:
            with db.tx() as cur:
                cur.execute(stmt)
        _record(db, 29, "evidence units: question-level reusable evidence (tenant+user scoped)")
        applied.append(29)

    if _needs(db, 27):
        # 033 P1（T097）：聊天层接续必须能按"视频 + 会话"找到上一轮账本，
        # 只按 video_id 查会把同一视频的两个会话串味。
        for table, column, ddl in V27_COLUMNS:
            if _table_exists(db, table) and column not in _columns(db, table):
                with db.tx() as cur:
                    cur.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
        for stmt in V27_INDEXES:
            with db.tx() as cur:
                cur.execute(stmt)
        _record(db, 27, "investigations: conversation_id + conversation resume index")
        applied.append(27)

    if _needs(db, 30):
        # 043：WorkingSet 追加快照、证据边、真实覆盖与交付修订。只做加法；
        # 不回填旧 root/Trace/revision，也不在这里创建或改写 041 的 Trace 存储。
        for stmt in V30_TABLES[db.dialect]:
            with db.tx() as cur:
                cur.execute(stmt)
        for table, column, ddl in V30_COLUMNS:
            if _table_exists(db, table) and column not in _columns(db, table):
                with db.tx() as cur:
                    cur.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
        for stmt in V30_INDEXES:
            with db.tx() as cur:
                cur.execute(stmt)
        _record(db, 30, "investigation sessions: working sets/evidence edges/coverage/delivery/claims")
        applied.append(30)

    if _needs(db, 31):
        # 041：复用旧事件表，旧行继续保持 trace_id=NULL；只新增 Trace envelope
        # 与单 trace 游标，绝不原地回填或猜测旧记录的 turn/revision/因果关系。
        for stmt in V31_TABLES[db.dialect]:
            with db.tx() as cur:
                cur.execute(stmt)
        for table, column, ddl in V31_COLUMNS:
            if _table_exists(db, table) and column not in _columns(db, table):
                with db.tx() as cur:
                    cur.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
        for stmt in V31_INDEXES:
            with db.tx() as cur:
                cur.execute(stmt)
        _record(db, 31, "trace events: additive envelope + atomic per-trace heads")
        applied.append(31)

    if _needs(db, 34):
        # 运行时翻译缓存：只存译文 + 原文哈希键，不存原文；租户 + 用户隔离。
        for stmt in V34_TABLES[db.dialect]:
            with db.tx() as cur:
                cur.execute(stmt)
        for stmt in V34_INDEXES:
            with db.tx() as cur:
                cur.execute(stmt)
        _record(db, 34, "runtime translation cache (hash key + translated text, no source)")
        applied.append(34)

    if _needs(db, 35):
        # 055：区域相机组/拓扑边/时钟标定/融合事件/来源佐证。只做加法；
        # 相机/时钟元数据复用 V8 videos 列，不回填旧区域数据。
        for stmt in V35_TABLES[db.dialect]:
            with db.tx() as cur:
                cur.execute(stmt)
        for stmt in V35_INDEXES:
            with db.tx() as cur:
                cur.execute(stmt)
        _record(db, 35, "region multisource investigation: groups/topology/clock/fused events/corroborations")
        applied.append(35)

    if _needs(db, 36):
        # 056：华为云就绪——用户配额、邀请凭证、媒体溯源、时基口径、网关能力。
        # 只做加法不回填：旧 videos 行 ingest_status=ready；配额新行默认=运营值
        # （20GB/2，M5），旧库已存在的 0=不限 行保持不动。
        for stmt in V36_TABLES[db.dialect]:
            with db.tx() as cur:
                cur.execute(stmt)
        for table, column, ddl in V36_COLUMNS:
            if _table_exists(db, table) and column not in _columns(db, table):
                with db.tx() as cur:
                    cur.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
        for stmt in V36_INDEXES:
            with db.tx() as cur:
                cur.execute(stmt)
        _record(db, 36, "huawei cloud readiness: user quotas/invite credentials/media provenance/timebase source/gateway capabilities")
        applied.append(36)

    if _needs(db, 37):
        # 056 M5：把已有库的 users 配额**新行默认**升到运营值（20GB/2）。
        # 加法不回填：SET DEFAULT 只影响未来 INSERT，既有 0=不限 行原样保留。
        # - PostgreSQL：ALTER COLUMN SET DEFAULT（元数据操作，无表重写）；
        # - SQLite：列默认值无法在不重建表的前提下修改（重建违反加法纪律），
        #   新行默认由 repo.create_user 显式写列保证（双方言新注册同口径）；
        #   新库的列默认已在 V36 DDL 中即为运营值。
        if db.dialect == "postgresql":
            with db.tx() as cur:
                cur.execute(
                    "ALTER TABLE users ALTER COLUMN storage_quota_bytes"
                    f" SET DEFAULT {DEFAULT_STORAGE_QUOTA_BYTES}")
                cur.execute(
                    "ALTER TABLE users ALTER COLUMN max_running_tasks"
                    f" SET DEFAULT {DEFAULT_MAX_RUNNING_TASKS}")
        _record(db, 37, "operational default quotas for new user rows (20GB storage / 2 running tasks); no backfill of existing 0=unlimited rows")
        applied.append(37)

    if _needs(db, 38):
        # 062：分片上传会话表 + 存储配额默认 20→100 GiB。
        # 配额回填**只动仍等于旧默认 20GiB 的行**（0=不限与自定义值是运营决定，不覆盖）。
        for stmt in V38_TABLES[db.dialect]:
            with db.tx() as cur:
                cur.execute(stmt)
        for stmt in V38_INDEXES:
            with db.tx() as cur:
                cur.execute(stmt)
        if db.dialect == "postgresql":
            with db.tx() as cur:
                cur.execute(
                    "ALTER TABLE users ALTER COLUMN storage_quota_bytes"
                    f" SET DEFAULT {DEFAULT_STORAGE_QUOTA_BYTES}")
        with db.tx() as cur:
            cur.execute(
                "UPDATE users SET storage_quota_bytes = ? WHERE storage_quota_bytes = ?",
                (DEFAULT_STORAGE_QUOTA_BYTES, LEGACY_STORAGE_QUOTA_BYTES))
        _record(db, 38, "chunked upload sessions (062) + storage quota default 20->100GiB (backfill only rows at legacy default)")
        applied.append(38)

    if _needs(db, 39):
        # 062 4GB 实跑修复：videos/storage_objects.size_bytes 是 PG INTEGER（32 位），
        # >2GiB 文件入库 NumericValueOutOfRange（与 056 T028 配额列同类）。加宽为 BIGINT。
        # SQLite INTEGER 亲和即 64 位，无需改列（新库 DDL 文本保持历史原样）。
        if db.dialect == "postgresql":
            for table in ("videos", "storage_objects"):
                with db.tx() as cur:
                    cur.execute(f"ALTER TABLE {table} ALTER COLUMN size_bytes TYPE BIGINT")
        _record(db, 39, "widen videos/storage_objects.size_bytes to BIGINT for >2GiB uploads (062 4GB live-run fix)")
        applied.append(39)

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


# ---------------------------------------------------------------------------
# V20（029）：统一扩展契约的安装登记表
# ---------------------------------------------------------------------------

V20_TABLES = {
    "sqlite": [
        """CREATE TABLE IF NOT EXISTS pack_installations (
  id                TEXT PRIMARY KEY,
  tenant_id         TEXT NOT NULL,
  pack_id           TEXT NOT NULL,
  version           TEXT NOT NULL,
  content_hash      TEXT NOT NULL,
  source            TEXT NOT NULL,
  maturity          TEXT NOT NULL,
  kind              TEXT NOT NULL,
  requires_platform TEXT NOT NULL DEFAULT '',
  deprecated        INTEGER NOT NULL DEFAULT 0,
  warnings_json     TEXT NOT NULL DEFAULT '[]',
  installed_at      TEXT NOT NULL,
  updated_at        TEXT NOT NULL,
  UNIQUE (tenant_id, pack_id)
)"""
    ],
    "postgresql": [
        """CREATE TABLE IF NOT EXISTS pack_installations (
  id                TEXT PRIMARY KEY,
  tenant_id         TEXT NOT NULL,
  pack_id           TEXT NOT NULL,
  version           TEXT NOT NULL,
  content_hash      TEXT NOT NULL,
  source            TEXT NOT NULL,
  maturity          TEXT NOT NULL,
  kind              TEXT NOT NULL,
  requires_platform TEXT NOT NULL DEFAULT '',
  deprecated        INTEGER NOT NULL DEFAULT 0,
  warnings_json     TEXT NOT NULL DEFAULT '[]',
  installed_at      TEXT NOT NULL,
  updated_at        TEXT NOT NULL,
  UNIQUE (tenant_id, pack_id)
)"""
    ],
}

V20_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_pack_installations_tenant"
    " ON pack_installations(tenant_id, kind, deprecated)",
]


# ---------------------------------------------------------------------------
# V21（030）：场景 Playbook 的版本 / 发布指针 / harness / 数据集 / 评测 / 审计
#
# 与 data-model.md §4.1 逐字对齐。全部主键是 TEXT（ID 由调用方生成），
# 不使用 AUTOINCREMENT，因此 SQLite 与 PostgreSQL 是同构 DDL（§4.1 说明）。
# 只做加法：不改既有列语义、不迁移旧数据、不写 down 迁移（§4.5）。
# ---------------------------------------------------------------------------

_V21_SQLITE = [
    # 1) 版本（不可变内容 + 可变生命周期元数据）
    """CREATE TABLE IF NOT EXISTS playbook_versions (
  id                TEXT PRIMARY KEY,
  tenant_id         TEXT NOT NULL DEFAULT '',
  flow_id           TEXT NOT NULL,
  version           TEXT NOT NULL,
  pack_id           TEXT NOT NULL,
  pack_version      TEXT NOT NULL DEFAULT '',
  semantic_hash     TEXT NOT NULL,
  layout_hash       TEXT NOT NULL DEFAULT '',
  status            TEXT NOT NULL DEFAULT 'draft',
  maturity          TEXT NOT NULL DEFAULT 'draft',
  claim_ceiling     TEXT NOT NULL DEFAULT 'suspected',
  ir_json           TEXT NOT NULL,
  ui_json           TEXT NOT NULL DEFAULT '{}',
  changelog_json    TEXT NOT NULL DEFAULT '{}',
  review_json       TEXT NOT NULL DEFAULT '{}',
  based_on_version  TEXT NOT NULL DEFAULT '',
  created_by        TEXT NOT NULL DEFAULT '',
  created_at        TEXT NOT NULL,
  published_at      TEXT,
  archived_at       TEXT,
  UNIQUE (tenant_id, flow_id, version),
  CHECK (status   IN ('draft','shadow','published','rolled_back','archived')),
  CHECK (maturity IN ('draft','shadow','assisted','auto')),
  CHECK (claim_ceiling IN ('confirmed','suspected','observation'))
)""",
    # 2) 发布指针（每个 flow 一行；影子版本同时挂在这里）
    """CREATE TABLE IF NOT EXISTS playbook_live (
  tenant_id         TEXT NOT NULL DEFAULT '',
  flow_id           TEXT NOT NULL,
  published_version TEXT NOT NULL DEFAULT '',
  published_hash    TEXT NOT NULL DEFAULT '',
  published_at      TEXT,
  published_by      TEXT NOT NULL DEFAULT '',
  previous_version  TEXT NOT NULL DEFAULT '',
  shadow_version    TEXT NOT NULL DEFAULT '',
  shadow_started_at TEXT,
  updated_at        TEXT NOT NULL,
  PRIMARY KEY (tenant_id, flow_id)
)""",
    # 3) harness 后台作业（一句话改 IR）
    """CREATE TABLE IF NOT EXISTS playbook_harness_jobs (
  job_id             TEXT PRIMARY KEY,
  tenant_id          TEXT NOT NULL,
  user_id            TEXT NOT NULL,
  flow_id            TEXT NOT NULL,
  base_version       TEXT NOT NULL,
  base_semantic_hash TEXT NOT NULL,
  instruction        TEXT NOT NULL,
  scope              TEXT NOT NULL DEFAULT 'flow',
  status             TEXT NOT NULL DEFAULT 'queued',
  stage              TEXT NOT NULL DEFAULT 'queued',
  steps_json         TEXT NOT NULL DEFAULT '[]',
  patch_json         TEXT NOT NULL DEFAULT '{"ops":[]}',
  diff_json          TEXT NOT NULL DEFAULT '{}',
  issues_json        TEXT NOT NULL DEFAULT '[]',
  summary_zh         TEXT NOT NULL DEFAULT '',
  summary_en         TEXT NOT NULL DEFAULT '',
  proposed_version   TEXT NOT NULL DEFAULT '',
  applied_version    TEXT NOT NULL DEFAULT '',
  model_profile_id   TEXT NOT NULL DEFAULT '',
  model_name         TEXT NOT NULL DEFAULT '',
  prompt_version     TEXT NOT NULL DEFAULT '',
  tokens_in          INTEGER NOT NULL DEFAULT 0,
  tokens_out         INTEGER NOT NULL DEFAULT 0,
  cost_usd           REAL NOT NULL DEFAULT 0,
  error_code         TEXT NOT NULL DEFAULT '',
  error_detail_zh    TEXT NOT NULL DEFAULT '',
  error_detail_en    TEXT NOT NULL DEFAULT '',
  cancel_reason      TEXT NOT NULL DEFAULT '',
  applied_at         TEXT,
  created_at         TEXT NOT NULL,
  started_at         TEXT,
  ended_at           TEXT,
  expires_at         TEXT NOT NULL,
  CHECK (status IN ('queued','running','succeeded','failed','canceled','expired','applied')),
  CHECK (stage  IN ('queued','read_ir','generate_patch','validate','dry_run','diff','done','failed'))
)""",
    # 4) 数据集（样本集 = 正 / 硬负 / 边界）
    """CREATE TABLE IF NOT EXISTS playbook_datasets (
  dataset_id     TEXT PRIMARY KEY,
  tenant_id      TEXT NOT NULL,
  pack_id        TEXT NOT NULL DEFAULT '',
  flow_id        TEXT NOT NULL DEFAULT '',
  name           TEXT NOT NULL,
  description_zh TEXT NOT NULL DEFAULT '',
  description_en TEXT NOT NULL DEFAULT '',
  gt_ref         TEXT NOT NULL DEFAULT '',
  gt_status      TEXT NOT NULL DEFAULT 'missing',
  holdout        INTEGER NOT NULL DEFAULT 0,
  status         TEXT NOT NULL DEFAULT 'draft',
  sample_count   INTEGER NOT NULL DEFAULT 0,
  created_by     TEXT NOT NULL DEFAULT '',
  created_at     TEXT NOT NULL,
  updated_at     TEXT NOT NULL,
  archived_at    TEXT,
  UNIQUE (tenant_id, name),
  CHECK (status IN ('draft','ready','archived')),
  CHECK (gt_status IN ('missing','partial','complete'))
)""",
    # 5) 数据集样本
    """CREATE TABLE IF NOT EXISTS playbook_dataset_samples (
  sample_id       TEXT PRIMARY KEY,
  dataset_id      TEXT NOT NULL,
  tenant_id       TEXT NOT NULL,
  video_id        TEXT NOT NULL,
  time_range_json TEXT NOT NULL DEFAULT '{}',
  group_kind      TEXT NOT NULL DEFAULT 'positive',
  expected_json   TEXT NOT NULL DEFAULT '{}',
  label_source    TEXT NOT NULL DEFAULT 'manual',
  content_hash    TEXT NOT NULL DEFAULT '',
  notes           TEXT NOT NULL DEFAULT '',
  created_at      TEXT NOT NULL,
  UNIQUE (dataset_id, video_id, content_hash),
  CHECK (group_kind IN ('positive','hard_negative','boundary')),
  CHECK (label_source IN ('manual','report','pack_baseline'))
)""",
    # 6) 评测运行
    """CREATE TABLE IF NOT EXISTS playbook_eval_runs (
  eval_id       TEXT PRIMARY KEY,
  tenant_id     TEXT NOT NULL,
  user_id       TEXT NOT NULL,
  dataset_id    TEXT NOT NULL,
  flow_id       TEXT NOT NULL,
  version       TEXT NOT NULL,
  ir_hash       TEXT NOT NULL,
  status        TEXT NOT NULL DEFAULT 'queued',
  gt_status     TEXT NOT NULL DEFAULT 'missing',
  metrics_json  TEXT NOT NULL DEFAULT '{}',
  unverified    INTEGER NOT NULL DEFAULT 0,
  sample_total  INTEGER NOT NULL DEFAULT 0,
  sample_done   INTEGER NOT NULL DEFAULT 0,
  error_code    TEXT NOT NULL DEFAULT '',
  created_at    TEXT NOT NULL,
  started_at    TEXT,
  ended_at      TEXT,
  CHECK (status IN ('queued','running','succeeded','failed','canceled')),
  CHECK (gt_status IN ('missing','partial','complete'))
)""",
    # 7) 评测逐样本结果
    """CREATE TABLE IF NOT EXISTS playbook_eval_samples (
  result_id    TEXT PRIMARY KEY,
  eval_id      TEXT NOT NULL,
  tenant_id    TEXT NOT NULL,
  sample_id    TEXT NOT NULL,
  run_id       TEXT NOT NULL DEFAULT '',
  status       TEXT NOT NULL DEFAULT 'pending',
  claim_level  TEXT NOT NULL DEFAULT '',
  metrics_json TEXT NOT NULL DEFAULT '{}',
  error_code   TEXT NOT NULL DEFAULT '',
  degraded     INTEGER NOT NULL DEFAULT 0,
  latency_ms   REAL NOT NULL DEFAULT 0,
  cost_usd     REAL NOT NULL DEFAULT 0,
  created_at   TEXT NOT NULL,
  UNIQUE (eval_id, sample_id),
  CHECK (status IN ('pending','running','ok','degraded','failed','skipped')),
  CHECK (claim_level IN ('','confirmed','suspected','observation'))
)""",
    # 8) Playbook 域内审计（before/after 哈希 + 高风险确认）
    """CREATE TABLE IF NOT EXISTS playbook_audit (
  audit_id    TEXT PRIMARY KEY,
  tenant_id   TEXT NOT NULL DEFAULT '',
  flow_id     TEXT NOT NULL,
  version     TEXT NOT NULL DEFAULT '',
  action      TEXT NOT NULL,
  actor_id    TEXT NOT NULL DEFAULT '',
  actor       TEXT NOT NULL DEFAULT '',
  before_hash TEXT NOT NULL DEFAULT '',
  after_hash  TEXT NOT NULL DEFAULT '',
  before_json TEXT NOT NULL DEFAULT '{}',
  after_json  TEXT NOT NULL DEFAULT '{}',
  detail_json TEXT NOT NULL DEFAULT '{}',
  request_id  TEXT NOT NULL DEFAULT '',
  created_at  TEXT NOT NULL
)""",
]

#: SQLite 与 PG 同构（data-model §4.1：全部 TEXT 主键，无 AUTOINCREMENT）。
#: 键名必须是 `Database.dialect` 的真实取值 `"postgresql"`（T103）。
V21_TABLES = {"sqlite": _V21_SQLITE, "postgresql": [stmt for stmt in _V21_SQLITE]}

#: `recipe_runs` 7 个 pin 列（data-model §4.3）。
V21_COLUMNS = [
    ("recipe_runs", "flow_id", "TEXT NOT NULL DEFAULT ''"),
    ("recipe_runs", "flow_version", "TEXT NOT NULL DEFAULT ''"),
    ("recipe_runs", "ir_hash", "TEXT NOT NULL DEFAULT ''"),
    ("recipe_runs", "claim_ceiling", "TEXT NOT NULL DEFAULT ''"),
    ("recipe_runs", "deviations_json", "TEXT NOT NULL DEFAULT '[]'"),
    ("recipe_runs", "face", "TEXT NOT NULL DEFAULT ''"),
    ("recipe_runs", "eval_run_id", "TEXT NOT NULL DEFAULT ''"),
]

V21_INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_playbook_versions_flow"
    " ON playbook_versions(tenant_id, flow_id, status)",
    "CREATE INDEX IF NOT EXISTS idx_playbook_versions_hash"
    " ON playbook_versions(tenant_id, flow_id, semantic_hash)",
    "CREATE INDEX IF NOT EXISTS idx_playbook_versions_created"
    " ON playbook_versions(created_at)",
    "CREATE INDEX IF NOT EXISTS idx_playbook_harness_jobs_owner"
    " ON playbook_harness_jobs(tenant_id, user_id, flow_id, created_at)",
    "CREATE INDEX IF NOT EXISTS idx_playbook_harness_jobs_status"
    " ON playbook_harness_jobs(status, expires_at)",
    "CREATE INDEX IF NOT EXISTS idx_playbook_datasets_tenant"
    " ON playbook_datasets(tenant_id, pack_id, status)",
    "CREATE INDEX IF NOT EXISTS idx_playbook_dataset_samples_set"
    " ON playbook_dataset_samples(dataset_id, group_kind)",
    "CREATE INDEX IF NOT EXISTS idx_playbook_dataset_samples_hash"
    " ON playbook_dataset_samples(tenant_id, content_hash)",
    "CREATE INDEX IF NOT EXISTS idx_playbook_eval_runs_flow"
    " ON playbook_eval_runs(tenant_id, flow_id, created_at)",
    "CREATE INDEX IF NOT EXISTS idx_playbook_eval_runs_status"
    " ON playbook_eval_runs(status)",
    "CREATE INDEX IF NOT EXISTS idx_playbook_eval_samples_eval"
    " ON playbook_eval_samples(eval_id, status)",
    "CREATE INDEX IF NOT EXISTS idx_playbook_audit_flow"
    " ON playbook_audit(tenant_id, flow_id, created_at)",
    "CREATE INDEX IF NOT EXISTS idx_playbook_audit_action"
    " ON playbook_audit(action, created_at)",
    "CREATE INDEX IF NOT EXISTS idx_recipe_runs_flow"
    " ON recipe_runs(tenant_id, flow_id, started_at)",
    "CREATE INDEX IF NOT EXISTS idx_recipe_runs_eval"
    " ON recipe_runs(eval_run_id)",
]

# ---------------------------------------------------------------------------
# V22（032）：勘查循环的表结构
#
# **本块故意留空，且不接进迁移器**：真正的建表在 T027 一次落齐。若现在就把
# `_record(db, 22, ...)` 写进去，库会被标成"已是 22 版"，之后补表的那次迁移
# 就再也不会执行——这是版本化迁移最典型的一种不可逆错误。
#
# 命名与字段以 `specs/032-analyst-agent-core/data-model.md` §7 为准；只做加法，
# 不改既有表语义（宪法 VI 回归纪律）。
# ---------------------------------------------------------------------------

_V22_SQLITE: list[str] = [
    """CREATE TABLE IF NOT EXISTS investigations (
  investigation_id TEXT PRIMARY KEY,
  tenant_id        TEXT NOT NULL,
  user_id          TEXT NOT NULL,
  video_id         TEXT NOT NULL DEFAULT '',
  role_id          TEXT NOT NULL DEFAULT 'investigator',
  status           TEXT NOT NULL DEFAULT 'created',
  preset           TEXT NOT NULL DEFAULT 'standard',
  question_zh      TEXT NOT NULL DEFAULT '',
  question_en      TEXT NOT NULL DEFAULT '',
  state_version    INTEGER NOT NULL DEFAULT 1,
  job_id           TEXT NOT NULL DEFAULT '',
  created_at       TEXT NOT NULL,
  updated_at       TEXT NOT NULL
)""",
    """CREATE TABLE IF NOT EXISTS investigation_states (
  investigation_id TEXT PRIMARY KEY,
  tenant_id        TEXT NOT NULL,
  user_id          TEXT NOT NULL,
  state_version    INTEGER NOT NULL,
  status           TEXT NOT NULL,
  state_json       TEXT NOT NULL,
  updated_at       TEXT NOT NULL
)""",
    """CREATE TABLE IF NOT EXISTS investigation_steps (
  step_id          TEXT PRIMARY KEY,
  investigation_id TEXT NOT NULL,
  tenant_id        TEXT NOT NULL,
  user_id          TEXT NOT NULL,
  step_seq         INTEGER NOT NULL,
  phase            TEXT NOT NULL,
  op               TEXT,
  decision         TEXT NOT NULL,
  rejection_code   TEXT,
  cost_json        TEXT NOT NULL DEFAULT '{}',
  coverage_json    TEXT NOT NULL DEFAULT '{}',
  at               TEXT NOT NULL
)""",
    """CREATE TABLE IF NOT EXISTS investigation_findings (
  finding_id       TEXT PRIMARY KEY,
  investigation_id TEXT NOT NULL,
  tenant_id        TEXT NOT NULL,
  user_id          TEXT NOT NULL,
  status           TEXT NOT NULL,
  kind             TEXT NOT NULL DEFAULT 'conclusion',
  t_start          REAL NOT NULL DEFAULT 0,
  t_end            REAL NOT NULL DEFAULT 0,
  statement_zh     TEXT NOT NULL DEFAULT '',
  statement_en     TEXT NOT NULL DEFAULT '',
  evidence_json    TEXT NOT NULL DEFAULT '[]',
  review_json      TEXT NOT NULL DEFAULT '{}',
  revision         INTEGER NOT NULL DEFAULT 1,
  deleted_at       TEXT,
  created_at       TEXT NOT NULL
)""",
    """CREATE TABLE IF NOT EXISTS investigation_entities (
  entity_id        TEXT PRIMARY KEY,
  video_id         TEXT NOT NULL,
  tenant_id        TEXT NOT NULL,
  user_id          TEXT NOT NULL,
  cls              TEXT NOT NULL DEFAULT '',
  first_t          REAL NOT NULL DEFAULT 0,
  track_json       TEXT NOT NULL DEFAULT '[]',
  appearance_json  TEXT NOT NULL DEFAULT '[]',
  merged_into      TEXT,
  created_at       TEXT NOT NULL
)""",
    """CREATE TABLE IF NOT EXISTS investigation_events (
  event_id         TEXT PRIMARY KEY,
  video_id         TEXT NOT NULL,
  tenant_id        TEXT NOT NULL,
  user_id          TEXT NOT NULL,
  investigation_id TEXT NOT NULL DEFAULT '',
  t_start          REAL NOT NULL DEFAULT 0,
  t_end            REAL NOT NULL DEFAULT 0,
  action           TEXT NOT NULL DEFAULT '',
  confidence       TEXT NOT NULL DEFAULT 'low',
  evidence_json    TEXT NOT NULL DEFAULT '[]',
  status           TEXT NOT NULL DEFAULT 'promoted',
  index_version    TEXT NOT NULL DEFAULT '',
  retracted_at     TEXT,
  created_at       TEXT NOT NULL
)""",
    """CREATE TABLE IF NOT EXISTS investigation_jobs (
  job_id           TEXT PRIMARY KEY,
  investigation_id TEXT NOT NULL,
  tenant_id        TEXT NOT NULL,
  user_id          TEXT NOT NULL,
  status           TEXT NOT NULL DEFAULT 'pending',
  resume_count     INTEGER NOT NULL DEFAULT 0,
  rollback_count   INTEGER NOT NULL DEFAULT 0,
  last_consistent_version INTEGER NOT NULL DEFAULT 0,
  idempotency_key  TEXT NOT NULL DEFAULT '',
  updated_at       TEXT NOT NULL,
  created_at       TEXT NOT NULL
)""",
]

V22_TABLES: dict[str, list[str]] = {"sqlite": _V22_SQLITE, "postgresql": list(_V22_SQLITE)}

#: 既有表的加法列：观测补 thought/action/superseded_by（只存引用，不存提示词原文）。
V22_COLUMNS: list[tuple[str, str, str]] = [
    ("observations", "thought", "TEXT"),
    ("observations", "action", "TEXT"),
    ("observations", "superseded_by", "TEXT"),
]

V22_INDEXES: list[str] = [
    "CREATE INDEX IF NOT EXISTS idx_investigations_owner ON investigations(tenant_id, user_id, created_at)",
    "CREATE INDEX IF NOT EXISTS idx_investigations_video ON investigations(tenant_id, video_id, created_at)",
    "CREATE INDEX IF NOT EXISTS idx_investigation_steps_run ON investigation_steps(investigation_id, step_seq)",
    "CREATE INDEX IF NOT EXISTS idx_investigation_findings_run ON investigation_findings(investigation_id, created_at)",
    "CREATE INDEX IF NOT EXISTS idx_investigation_entities_video ON investigation_entities(video_id, cls)",
    "CREATE INDEX IF NOT EXISTS idx_investigation_events_video ON investigation_events(video_id, t_start)",
    "CREATE INDEX IF NOT EXISTS idx_investigation_jobs_status ON investigation_jobs(status, updated_at)",
]

# ---------------------------------------------------------------------------
# V24（040）：电影叙事索引六表
#
# 与既有表的关系：镜头/场景/幕同时映射到 `temporal_segments`（V13）的
# `level/parent_id` 物理树，本组表只存叙事侧属性（谁在场、在做什么、
# 关系强度），不复制时段——时段唯一事实源仍是 `temporal_segments`。
#
# 纪律：
# - **纯加法**，不改既有表语义（宪法 VI）。
# - 六表全部带 `tenant_id` + `user_id` 物理列，隔离靠列与组合索引，
#   不靠"查询时再拼"（FR-045 / SC-014）。
# - 关系只许三类（`CO_OCCURS` / `SAME_SHOT` / `ADJACENT`）：凡涉及
#   亲缘、动机、身份的边一律不建（FR-025，身份认定红线）。
# - `entity_relations.id` 用 AUTOINCREMENT，PG 侧由 `_pg_ddl()` 换成 BIGSERIAL。
# ---------------------------------------------------------------------------

_V24_SQLITE: list[str] = [
    """CREATE TABLE IF NOT EXISTS film_shots (
  shot_id     TEXT PRIMARY KEY,
  tenant_id   TEXT NOT NULL,
  user_id     TEXT NOT NULL,
  video_id    TEXT NOT NULL,
  t_start     REAL NOT NULL,
  t_end       REAL NOT NULL,
  keyframe    TEXT,
  method      TEXT,
  confidence  REAL,
  scene_id    TEXT NOT NULL DEFAULT '',
  segment_id  TEXT NOT NULL DEFAULT '',
  CHECK (t_end > t_start)
)""",
    """CREATE TABLE IF NOT EXISTS film_scenes (
  scene_id        TEXT PRIMARY KEY,
  tenant_id       TEXT NOT NULL,
  user_id         TEXT NOT NULL,
  video_id        TEXT NOT NULL,
  act_id          TEXT NOT NULL DEFAULT '',
  t_start         REAL NOT NULL,
  t_end           REAL NOT NULL,
  place_text_zh   TEXT NOT NULL DEFAULT '',
  place_text_en   TEXT NOT NULL DEFAULT '',
  place_inferred  INTEGER NOT NULL DEFAULT 1,
  action_zh       TEXT NOT NULL DEFAULT '',
  action_en       TEXT NOT NULL DEFAULT '',
  card_status     TEXT NOT NULL
    CHECK (card_status IN ('ok','parse_failed','unreviewed','low_evidence','degraded_skipped')),
  confidence      REAL,
  evidence_frames TEXT NOT NULL DEFAULT '[]',
  merge_reasons   TEXT NOT NULL DEFAULT '[]',
  segment_id      TEXT NOT NULL DEFAULT '',
  CHECK (t_end > t_start)
)""",
    """CREATE TABLE IF NOT EXISTS film_characters (
  character_id         TEXT PRIMARY KEY,
  tenant_id            TEXT NOT NULL,
  user_id              TEXT NOT NULL,
  video_id             TEXT NOT NULL,
  label_zh             TEXT NOT NULL,
  label_en             TEXT NOT NULL,
  ordinal_label        TEXT NOT NULL DEFAULT '',
  appearance_desc      TEXT NOT NULL DEFAULT '{}',
  first_seen_t         REAL,
  total_duration_s     REAL,
  scene_count          INTEGER,
  naming_source        TEXT NOT NULL
    CHECK (naming_source IN ('descriptive','inferred')),
  centroid             TEXT NOT NULL DEFAULT '[]',
  possible_same_person TEXT NOT NULL DEFAULT '[]'
)""",
    """CREATE TABLE IF NOT EXISTS film_appearances (
  appearance_id  TEXT PRIMARY KEY,
  tenant_id      TEXT NOT NULL,
  user_id        TEXT NOT NULL,
  video_id       TEXT NOT NULL,
  scene_id       TEXT NOT NULL,
  character_id   TEXT NOT NULL DEFAULT '',
  t_start        REAL NOT NULL,
  t_end          REAL NOT NULL,
  visibility     TEXT NOT NULL
    CHECK (visibility IN ('visible','occluded','unrecognized')),
  confidence     REAL NOT NULL,
  candidate_ids  TEXT NOT NULL DEFAULT '[]',
  evidence_frames TEXT NOT NULL DEFAULT '[]',
  CHECK (t_end >= t_start)
)""",
    """CREATE TABLE IF NOT EXISTS entity_relations (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  tenant_id      TEXT NOT NULL,
  user_id        TEXT NOT NULL,
  video_id       TEXT NOT NULL,
  scene_id       TEXT NOT NULL DEFAULT '',
  start_t        REAL,
  end_t          REAL,
  source_id      TEXT,
  source_type    TEXT,
  target_id      TEXT,
  target_type    TEXT,
  rel_type       TEXT NOT NULL
    CHECK (rel_type IN ('CO_OCCURS','SAME_SHOT','ADJACENT')),
  weight         REAL NOT NULL DEFAULT 0,
  evidence_frames TEXT NOT NULL DEFAULT '[]',
  confidence     REAL
)""",
    """CREATE TABLE IF NOT EXISTS film_indexes (
  index_id      TEXT PRIMARY KEY,
  tenant_id     TEXT NOT NULL,
  user_id       TEXT NOT NULL,
  video_id      TEXT NOT NULL,
  fingerprint   TEXT NOT NULL,
  status        TEXT NOT NULL
    CHECK (status IN ('building','ready','failed','stale')),
  coverage_json TEXT NOT NULL DEFAULT '{}',
  cost_json     TEXT NOT NULL DEFAULT '{}',
  created_at    TEXT NOT NULL,
  updated_at    TEXT NOT NULL
)""",
]

#: PostgreSQL 只做两处确定性替换（与 V4/V8 同一口径），其余类型两端语义一致。
V24_TABLES: dict[str, list[str]] = {
    "sqlite": list(_V24_SQLITE),
    "postgresql": [
        stmt.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "BIGSERIAL PRIMARY KEY")
        for stmt in _V24_SQLITE
    ],
}

V24_INDEXES: list[str] = [
    "CREATE INDEX IF NOT EXISTS idx_film_shots_owner_video"
    " ON film_shots(tenant_id, user_id, video_id, t_start)",
    "CREATE INDEX IF NOT EXISTS idx_film_scenes_owner_video"
    " ON film_scenes(tenant_id, user_id, video_id, t_start)",
    "CREATE INDEX IF NOT EXISTS idx_film_app_owner_char"
    " ON film_appearances(tenant_id, user_id, character_id, t_start)",
    "CREATE INDEX IF NOT EXISTS idx_rel_owner_video_time"
    " ON entity_relations(tenant_id, user_id, video_id, start_t)",
    "CREATE INDEX IF NOT EXISTS idx_rel_source"
    " ON entity_relations(tenant_id, user_id, source_id)",
    "CREATE INDEX IF NOT EXISTS idx_rel_target"
    " ON entity_relations(tenant_id, user_id, target_id)",
    "CREATE INDEX IF NOT EXISTS idx_rel_type"
    " ON entity_relations(tenant_id, user_id, rel_type)",
    "CREATE INDEX IF NOT EXISTS idx_film_indexes_owner"
    " ON film_indexes(tenant_id, user_id, video_id)",
]
#: PostgreSQL 只做两处确定性替换（与 V4/V8 同一口径），其余类型两端语义一致。
_V25_SQLITE: list[str] = [
    """CREATE TABLE IF NOT EXISTS timebases (
  timebase_id      TEXT PRIMARY KEY,
  tenant_id        TEXT NOT NULL,
  user_id          TEXT NOT NULL,
  video_id         TEXT NOT NULL,
  content_hash     TEXT NOT NULL,
  timebase_version TEXT NOT NULL,
  n_frames         INTEGER NOT NULL CHECK (n_frames > 0),
  fps_num          INTEGER NOT NULL CHECK (fps_num > 0),
  fps_den          INTEGER NOT NULL CHECK (fps_den > 0),
  vfr_json         TEXT NOT NULL DEFAULT '[]',
  drift_ms         REAL NOT NULL DEFAULT 0,
  created_at       TEXT NOT NULL,
  UNIQUE (tenant_id, user_id, video_id, content_hash, timebase_version)
)""",
    """CREATE TABLE IF NOT EXISTS spatial_assertions (
  assertion_id TEXT PRIMARY KEY,
  tenant_id    TEXT NOT NULL,
  user_id      TEXT NOT NULL,
  video_id     TEXT NOT NULL,
  t_start_us   INTEGER NOT NULL CHECK (t_start_us >= 0),
  t_end_us     INTEGER NOT NULL CHECK (t_end_us >= t_start_us),
  srid         INTEGER NOT NULL CHECK (srid > 0),
  geometry_wkb BLOB,
  accuracy_m   REAL CHECK (accuracy_m IS NULL OR accuracy_m >= 0),
  source       TEXT NOT NULL CHECK (source IN ('exif','telemetry','manual','calibration','inferred')),
  created_at   TEXT NOT NULL
)""",
]

V25_TABLES: dict[str, list[str]] = {
    "sqlite": list(_V25_SQLITE),
    "postgresql": [
        stmt.replace("BLOB", "BYTEA")
        for stmt in _V25_SQLITE
    ],
}

V25_INDEXES: list[str] = [
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_timebase_owner_video"
    " ON timebases(tenant_id, user_id, video_id, timebase_version)",
    "CREATE INDEX IF NOT EXISTS idx_spatial_owner_video_time"
    " ON spatial_assertions(tenant_id, user_id, video_id, t_start_us)",
]
# ---------------------------------------------------------------------------
# V26（033 P0-7）：调查作业可恢复/可取消所需列
# ---------------------------------------------------------------------------
V26_COLUMNS: list[tuple[str, str, str]] = [
    ("investigation_jobs", "params_json", "TEXT NOT NULL DEFAULT '{}'"),
    ("investigation_jobs", "state_json", "TEXT NOT NULL DEFAULT ''"),
    ("investigation_jobs", "error", "TEXT NOT NULL DEFAULT ''"),
    ("investigation_jobs", "lease_owner", "TEXT NOT NULL DEFAULT ''"),
    ("investigation_jobs", "lease_until", "TEXT NOT NULL DEFAULT ''"),
    ("investigation_jobs", "cancel_requested_at", "TEXT NOT NULL DEFAULT ''"),
]

# ---------------------------------------------------------------------------
# V27（033 P1 / T097）：聊天层按"视频 + 会话"接续上一轮账本
# ---------------------------------------------------------------------------
V27_COLUMNS: list[tuple[str, str, str]] = [
    ("investigations", "conversation_id", "TEXT NOT NULL DEFAULT ''"),
]

V27_INDEXES: list[str] = [
    "CREATE INDEX IF NOT EXISTS idx_investigations_conversation"
    " ON investigations(tenant_id, user_id, video_id, conversation_id, updated_at)",
]

# ---------------------------------------------------------------------------
# V28（033 T105）：记忆撤回表——撤回必须留痕、可传播、可审计
# ---------------------------------------------------------------------------
_V28_SQLITE: list[str] = [
    """CREATE TABLE IF NOT EXISTS memory_withdrawals (
  withdrawal_id TEXT PRIMARY KEY,
  tenant_id     TEXT NOT NULL,
  user_id       TEXT NOT NULL,
  record_kind   TEXT NOT NULL,
  record_id     TEXT NOT NULL,
  reason        TEXT NOT NULL DEFAULT '',
  withdrawn_at  TEXT NOT NULL,
  UNIQUE (tenant_id, user_id, record_kind, record_id)
)""",
]
V28_TABLES: dict[str, list[str]] = {
    "sqlite": list(_V28_SQLITE),
    "postgresql": [stmt.replace("TEXT", "TEXT") for stmt in _V28_SQLITE],
}
V28_INDEXES: list[str] = [
    "CREATE INDEX IF NOT EXISTS idx_memory_withdrawals_lookup"
    " ON memory_withdrawals(tenant_id, user_id, record_kind, record_id)",
]

_V29_SQLITE: list[str] = [
    """CREATE TABLE IF NOT EXISTS evidence_units (
  unit_id          TEXT PRIMARY KEY,
  tenant_id        TEXT NOT NULL,
  user_id          TEXT NOT NULL,
  video_id         TEXT NOT NULL,
  question_hash    TEXT NOT NULL,
  question_text    TEXT NOT NULL,
  lang             TEXT NOT NULL,
  t_start          REAL NOT NULL,
  t_end            REAL NOT NULL,
  parent_segment_id TEXT NOT NULL,
  method           TEXT NOT NULL,
  validity_json    TEXT NOT NULL DEFAULT '{}',
  status           TEXT NOT NULL,
  evidence_json    TEXT NOT NULL DEFAULT '[]',
  answer_json      TEXT NOT NULL DEFAULT '{}',
  idempotency_key  TEXT NOT NULL,
  version          TEXT NOT NULL,
  provenance_json  TEXT NOT NULL DEFAULT '{}',
  fingerprint_json TEXT NOT NULL DEFAULT '{}',
  created_at       TEXT NOT NULL,
  updated_at       TEXT NOT NULL,
  UNIQUE (tenant_id, user_id, idempotency_key)
)""",
]
V29_TABLES: dict[str, list[str]] = {
    "sqlite": list(_V29_SQLITE),
    "postgresql": [stmt.replace("TEXT", "TEXT") for stmt in _V29_SQLITE],
}
V29_INDEXES: list[str] = [
    "CREATE INDEX IF NOT EXISTS idx_evidence_units_lookup"
    " ON evidence_units(tenant_id, user_id, video_id, question_hash, status)",
    "CREATE INDEX IF NOT EXISTS idx_evidence_units_window"
    " ON evidence_units(tenant_id, user_id, video_id, t_start, t_end)",
]

# ---------------------------------------------------------------------------
# V30（043 T012）：可恢复 WorkingSet 与证据/覆盖/交付增量
#
# 041 的 agent_run_events/agent_trace_heads 不属于本版本。查询索引带
# tenant_id + user_id；WorkingSet 的 revision/current 唯一性同时按全局 investigation_id
# 锁定（与 041 trace_id+seq 同理），防止任何旁路写出同会话双 current。
# 旧 investigations/observations/findings 行只获得默认值或 NULL，不做猜测性回填。
# ---------------------------------------------------------------------------
_V30_SQLITE: list[str] = [
    """CREATE TABLE IF NOT EXISTS investigation_working_sets (
  working_set_id   TEXT PRIMARY KEY,
  investigation_id TEXT NOT NULL,
  tenant_id        TEXT NOT NULL,
  user_id          TEXT NOT NULL,
  revision         INTEGER NOT NULL CHECK (revision >= 1),
  parent_revision  INTEGER,
  as_of            TEXT NOT NULL,
  trace_cursor_json TEXT NOT NULL,
  state_json       TEXT NOT NULL,
  state_hash       TEXT NOT NULL,
  status           TEXT NOT NULL
    CHECK (status IN ('current','superseded','invalidated','restoring')),
  created_at       TEXT NOT NULL,
  CHECK (
    (revision = 1 AND (parent_revision = 0 OR parent_revision IS NULL))
    OR (revision > 1 AND parent_revision = revision - 1)
  )
)""",
    """CREATE TABLE IF NOT EXISTS investigation_evidence_edges (
  edge_id         TEXT PRIMARY KEY,
  investigation_id TEXT NOT NULL,
  tenant_id       TEXT NOT NULL,
  user_id         TEXT NOT NULL,
  revision        INTEGER NOT NULL CHECK (revision >= 1),
  edge_kind       TEXT NOT NULL,
  from_kind       TEXT NOT NULL,
  from_id         TEXT NOT NULL,
  to_kind         TEXT NOT NULL,
  to_id           TEXT NOT NULL,
  payload_json    TEXT NOT NULL DEFAULT '{}',
  as_of           TEXT NOT NULL,
  supersedes_json TEXT NOT NULL DEFAULT '[]',
  created_at      TEXT NOT NULL
)""",
    """CREATE TABLE IF NOT EXISTS investigation_coverage_observations (
  coverage_id          TEXT PRIMARY KEY,
  investigation_id     TEXT NOT NULL,
  tenant_id            TEXT NOT NULL,
  user_id              TEXT NOT NULL,
  working_set_revision INTEGER NOT NULL CHECK (working_set_revision >= 0),
  question_id          TEXT NOT NULL,
  observation_ids_json TEXT NOT NULL DEFAULT '[]',
  tool_invocation_id   TEXT,
  source_id            TEXT NOT NULL,
  timebase_id          TEXT,
  t_start              REAL NOT NULL,
  t_end                REAL NOT NULL CHECK (t_end > t_start),
  timestamps_json      TEXT NOT NULL DEFAULT '[]',
  max_gap_s            REAL NOT NULL CHECK (max_gap_s >= 0),
  roi_json             TEXT NOT NULL DEFAULT '{}',
  modality             TEXT NOT NULL
    CHECK (modality IN ('visual','audio','ocr','asr','metadata')),
  method_json          TEXT NOT NULL DEFAULT '{}',
  partition            TEXT NOT NULL
    CHECK (partition IN ('inspected','measured','sampled','indexed','failed','unknown')),
  semantic_status      TEXT NOT NULL DEFAULT 'unknown'
    CHECK (semantic_status IN ('pending','succeeded','failed','not_applicable','unknown')),
  semantic_failure_code TEXT,
  measurement_validity TEXT NOT NULL DEFAULT 'unknown'
    CHECK (measurement_validity IN ('valid','invalid','not_applicable','unknown')),
  measurement_ids_json TEXT NOT NULL DEFAULT '[]',
  control_json         TEXT NOT NULL DEFAULT '{}',
  record_status        TEXT NOT NULL
    CHECK (record_status IN ('staged','committed','withdrawn')),
  revision             INTEGER NOT NULL CHECK (revision >= 1),
  supersedes_json      TEXT NOT NULL DEFAULT '[]',
  derivation           TEXT NOT NULL
    CHECK (derivation IN ('tool_result','compensation','complement','retry')),
  as_of                TEXT NOT NULL,
  created_at           TEXT NOT NULL
)""",
    """CREATE TABLE IF NOT EXISTS investigation_delivery_items (
  delivery_revision_id   TEXT PRIMARY KEY,
  investigation_id       TEXT NOT NULL,
  tenant_id              TEXT NOT NULL,
  user_id                TEXT NOT NULL,
  delivery_id            TEXT NOT NULL,
  contract_revision      INTEGER NOT NULL CHECK (contract_revision >= 1),
  kind                   TEXT NOT NULL
    CHECK (kind IN ('screenshot','clip','list','report','annotation','dossier')),
  requirement            TEXT NOT NULL CHECK (requirement IN ('required','optional')),
  title_json             TEXT NOT NULL,
  status                 TEXT NOT NULL
    CHECK (status IN ('pending','queued','building','validating','delivered','missing',
                      'failed','cancelled','superseded')),
  requested_claim_ids_json TEXT NOT NULL DEFAULT '[]',
  artifact_refs_json       TEXT NOT NULL DEFAULT '[]',
  validation_json          TEXT NOT NULL DEFAULT '{}',
  missing_reason_json      TEXT,
  alternatives_json        TEXT NOT NULL DEFAULT '[]',
  revision                 INTEGER NOT NULL CHECK (revision >= 1),
  as_of                    TEXT NOT NULL,
  created_at               TEXT NOT NULL,
  updated_at               TEXT NOT NULL
)""",
]
V30_TABLES: dict[str, list[str]] = {
    "sqlite": list(_V30_SQLITE),
    "postgresql": list(_V30_SQLITE),
}
V30_COLUMNS: list[tuple[str, str, str]] = [
    ("investigations", "session_schema_version", "TEXT NOT NULL DEFAULT '1.1.0'"),
    ("investigations", "parent_investigation_id", "TEXT"),
    ("investigations", "root_investigation_id", "TEXT"),
    ("investigations", "trace_ref_json", "TEXT NOT NULL DEFAULT '{}'"),
    ("investigations", "working_set_revision", "INTEGER NOT NULL DEFAULT 0"),
    ("observations", "tool_invocation_id", "TEXT"),
    ("observations", "timebase_id", "TEXT"),
    ("observations", "semantic_status", "TEXT"),
    ("observations", "validity_json", "TEXT"),
    ("investigation_findings", "claim_key", "TEXT NOT NULL DEFAULT ''"),
    ("investigation_findings", "as_of", "TEXT"),
    ("investigation_findings", "supersedes_json", "TEXT NOT NULL DEFAULT '[]'"),
    ("investigation_findings", "lifecycle_state", "TEXT NOT NULL DEFAULT 'active'"),
    ("investigation_findings", "claim_type", "TEXT NOT NULL DEFAULT 'conclusion'"),
    ("investigation_findings", "evidence_policy_json", "TEXT NOT NULL DEFAULT '{}'"),
    ("investigation_findings", "body_eligible", "INTEGER NOT NULL DEFAULT 0"),
]
V30_INDEXES: list[str] = [
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_working_sets_revision"
    " ON investigation_working_sets(investigation_id, revision)",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_working_sets_single_current"
    " ON investigation_working_sets(investigation_id) WHERE status = 'current'",
    "CREATE INDEX IF NOT EXISTS idx_working_sets_owner_parent"
    " ON investigation_working_sets(tenant_id, user_id, investigation_id, parent_revision)",
    "CREATE INDEX IF NOT EXISTS idx_evidence_edges_owner_graph"
    " ON investigation_evidence_edges(tenant_id, user_id, investigation_id, revision, edge_kind)",
    "CREATE INDEX IF NOT EXISTS idx_evidence_edges_owner_from"
    " ON investigation_evidence_edges(tenant_id, user_id, from_kind, from_id)",
    "CREATE INDEX IF NOT EXISTS idx_evidence_edges_owner_to"
    " ON investigation_evidence_edges(tenant_id, user_id, to_kind, to_id)",
    "CREATE INDEX IF NOT EXISTS idx_coverage_owner_question_window"
    " ON investigation_coverage_observations"
    "(tenant_id, user_id, investigation_id, question_id, t_start, t_end)",
    "CREATE INDEX IF NOT EXISTS idx_coverage_owner_projection"
    " ON investigation_coverage_observations"
    "(tenant_id, user_id, investigation_id, working_set_revision, record_status, partition)",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_delivery_owner_revision"
    " ON investigation_delivery_items"
    "(tenant_id, user_id, investigation_id, delivery_id, revision)",
    "CREATE INDEX IF NOT EXISTS idx_delivery_owner_current"
    " ON investigation_delivery_items"
    "(tenant_id, user_id, investigation_id, delivery_id, revision DESC)",
    "CREATE INDEX IF NOT EXISTS idx_investigations_owner_root"
    " ON investigations(tenant_id, user_id, root_investigation_id, parent_investigation_id)",
    "CREATE INDEX IF NOT EXISTS idx_observations_owner_invocation"
    " ON observations(tenant_id, user_id, tool_invocation_id, timebase_id)",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_findings_claim_revision"
    " ON investigation_findings(tenant_id, user_id, investigation_id, claim_key, revision)"
    " WHERE claim_key <> ''",
    "CREATE INDEX IF NOT EXISTS idx_findings_owner_claim"
    " ON investigation_findings(tenant_id, user_id, investigation_id, claim_key, as_of)",
]

# ---------------------------------------------------------------------------
# V31（041 T003）：TraceEvent envelope 与每 trace 原子游标
#
# `agent_run_events` 仍是唯一物理事件表。V14 行的新增列全部为 NULL，既不回填
# surrogate turn/revision，也不改变旧 `UNIQUE(run_id, seq)`。两个新唯一索引只
# 约束 runtime TraceEvent；trace_id 的全局归属由 agent_trace_heads 主键锁定。
# ---------------------------------------------------------------------------
_V31_SQLITE: list[str] = [
    """CREATE TABLE IF NOT EXISTS agent_trace_heads (
  trace_id   TEXT PRIMARY KEY,
  tenant_id  TEXT NOT NULL,
  user_id    TEXT NOT NULL,
  last_seq   INTEGER NOT NULL CHECK (last_seq >= 0),
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
)""",
]
V31_TABLES: dict[str, list[str]] = {
    "sqlite": list(_V31_SQLITE),
    "postgresql": list(_V31_SQLITE),
}
V31_COLUMNS: list[tuple[str, str, str]] = [
    ("agent_run_events", "schema_version", "TEXT"),
    ("agent_run_events", "trace_id", "TEXT"),
    ("agent_run_events", "turn_id", "TEXT"),
    ("agent_run_events", "invocation_id", "TEXT"),
    ("agent_run_events", "parent_invocation_id", "TEXT"),
    ("agent_run_events", "working_set_revision", "INTEGER"),
    ("agent_run_events", "idempotency_key", "TEXT"),
    ("agent_run_events", "request_hash", "TEXT"),
    ("agent_run_events", "occurred_at", "TEXT"),
    ("agent_run_events", "caused_by_event_id", "TEXT"),
    ("agent_run_events", "producer_json", "TEXT"),
    ("agent_run_events", "origin_json", "TEXT"),
]
V31_INDEXES: list[str] = [
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_trace_events_trace_seq"
    " ON agent_run_events(trace_id, seq) WHERE trace_id IS NOT NULL",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_trace_events_idempotency"
    " ON agent_run_events(tenant_id, user_id, trace_id, idempotency_key)"
    " WHERE trace_id IS NOT NULL",
    "CREATE INDEX IF NOT EXISTS idx_trace_events_run"
    " ON agent_run_events(tenant_id, user_id, run_id, trace_id, seq)"
    " WHERE trace_id IS NOT NULL",
    "CREATE INDEX IF NOT EXISTS idx_trace_heads_owner"
    " ON agent_trace_heads(tenant_id, user_id, trace_id)",
]


# ---------------------------------------------------------------------------
# V34：运行时翻译缓存（对齐 DSH 的 translator 持久结果复用）
#
# 只存**译文 + 哈希键**，**不存原文**：缓存键是原文的 sha256，
# 平台侧因此不持有原文副本（原文始终由调用方/前端保留）。
# 租户 + 用户隔离：跨用户不共享译文（对齐仓库「新增查询必须带 tenant_id + user_id」）。
# ---------------------------------------------------------------------------
_V34_SQLITE = [
    """CREATE TABLE IF NOT EXISTS translation_cache (
  tenant_id       TEXT NOT NULL,
  user_id         TEXT NOT NULL,
  cache_key       TEXT NOT NULL,
  provider        TEXT NOT NULL,
  source_language TEXT NOT NULL DEFAULT 'auto',
  target_language TEXT NOT NULL,
  translated_text TEXT NOT NULL,
  created_at      TEXT NOT NULL,
  PRIMARY KEY (tenant_id, user_id, cache_key)
)""",
]
V34_TABLES: dict[str, list[str]] = {
    "sqlite": list(_V34_SQLITE),
    "postgresql": list(_V34_SQLITE),
}
V34_INDEXES: list[str] = [
    "CREATE INDEX IF NOT EXISTS idx_translation_cache_ts"
    " ON translation_cache(created_at)",
]


# ---------------------------------------------------------------------------
# V35：区域多路视频联合勘查（055 region-multisource-investigation）
#
# 只做加法：区域相机组 / 拓扑通行边 / 时钟标定 / 融合区域事件 / 来源佐证。
# 相机/时钟元数据复用 V8 videos.camera_id/site_id/capture_time/timezone，不重复建列。
# 内容表一律 tenant_id + user_id 双收窄（跨用户/不存在同形 404）。
# 未知时钟偏移 offset_s 为 NULL（绝不写 0）；对齐三态 shared/measured/unknown。
# 融合事件由确定性归约器产出（零模型调用），结论三态 confirmed/suspected/unreviewed。
# ---------------------------------------------------------------------------
_V35_SQLITE = [
    """CREATE TABLE IF NOT EXISTS region_groups (
  group_id           TEXT NOT NULL PRIMARY KEY,
  tenant_id          TEXT NOT NULL,
  user_id            TEXT NOT NULL,
  name_zh            TEXT NOT NULL,
  name_en            TEXT NOT NULL,
  site_id            TEXT NOT NULL DEFAULT '',
  shared_timebase_id TEXT NOT NULL DEFAULT '',
  created_at         TEXT NOT NULL,
  updated_at         TEXT NOT NULL,
  deleted_at         TEXT
)""",
    """CREATE TABLE IF NOT EXISTS region_group_cameras (
  group_id        TEXT NOT NULL,
  camera_id       TEXT NOT NULL,
  video_id        TEXT NOT NULL DEFAULT '',
  display_name_zh TEXT NOT NULL DEFAULT '',
  display_name_en TEXT NOT NULL DEFAULT '',
  tenant_id       TEXT NOT NULL,
  user_id         TEXT NOT NULL,
  PRIMARY KEY (group_id, camera_id)
)""",
    """CREATE TABLE IF NOT EXISTS region_topology_edges (
  edge_id     TEXT NOT NULL PRIMARY KEY,
  group_id    TEXT NOT NULL,
  from_camera TEXT NOT NULL,
  to_camera   TEXT NOT NULL,
  min_pass_s  REAL NOT NULL,
  max_pass_s  REAL,
  confidence  REAL NOT NULL DEFAULT 0.8,
  source      TEXT NOT NULL DEFAULT 'manual',
  version     INTEGER NOT NULL DEFAULT 1,
  tenant_id   TEXT NOT NULL,
  user_id     TEXT NOT NULL,
  created_at  TEXT NOT NULL,
  updated_at  TEXT NOT NULL
)""",
    """CREATE TABLE IF NOT EXISTS camera_clock_calibrations (
  calibration_id TEXT NOT NULL PRIMARY KEY,
  video_id       TEXT NOT NULL,
  camera_id      TEXT NOT NULL DEFAULT '',
  offset_s       REAL,
  uncertainty_s  REAL NOT NULL DEFAULT 60.0,
  offset_source  TEXT NOT NULL DEFAULT 'unknown',
  alignment      TEXT NOT NULL DEFAULT 'unknown',
  basis_zh       TEXT NOT NULL DEFAULT '',
  basis_en       TEXT NOT NULL DEFAULT '',
  anchor_from_ms REAL,
  anchor_to_ms   REAL,
  version        INTEGER NOT NULL DEFAULT 1,
  supersedes     TEXT,
  tenant_id      TEXT NOT NULL,
  user_id        TEXT NOT NULL,
  created_at     TEXT NOT NULL,
  updated_at     TEXT NOT NULL
)""",
    """CREATE TABLE IF NOT EXISTS region_fused_events (
  fused_event_id                  TEXT NOT NULL PRIMARY KEY,
  investigation_id                TEXT NOT NULL,
  group_id                        TEXT NOT NULL DEFAULT '',
  subject_key                     TEXT NOT NULL,
  subject_key_kind                TEXT NOT NULL,
  event_type                      TEXT NOT NULL,
  camera_ids_json                 TEXT NOT NULL DEFAULT '[]',
  wall_start                      TEXT,
  wall_end                        TEXT,
  alignment                       TEXT NOT NULL DEFAULT 'unknown',
  uncertainty_s                   REAL NOT NULL DEFAULT 0,
  status                          TEXT NOT NULL DEFAULT 'suspected',
  body_eligible                   INTEGER NOT NULL DEFAULT 0,
  evidence_frames_json            TEXT NOT NULL DEFAULT '[]',
  evidence_measurement_json       TEXT NOT NULL DEFAULT '{}',
  evidence_quotes_json            TEXT NOT NULL DEFAULT '[]',
  independent_corroboration_count INTEGER NOT NULL DEFAULT 0,
  reachability_verdict            TEXT NOT NULL DEFAULT 'unknown',
  name_zh                         TEXT NOT NULL,
  name_en                         TEXT NOT NULL,
  limitations_zh                  TEXT NOT NULL DEFAULT '',
  limitations_en                  TEXT NOT NULL DEFAULT '',
  version                         INTEGER NOT NULL DEFAULT 1,
  stale                           INTEGER NOT NULL DEFAULT 0,
  tenant_id                       TEXT NOT NULL,
  user_id                         TEXT NOT NULL,
  created_at                      TEXT NOT NULL,
  updated_at                      TEXT NOT NULL
)""",
    """CREATE TABLE IF NOT EXISTS region_event_corroborations (
  fused_event_id         TEXT NOT NULL,
  source_video_id        TEXT NOT NULL,
  source_camera_id       TEXT NOT NULL DEFAULT '',
  source_event_ref       TEXT NOT NULL,
  track                  TEXT NOT NULL,
  independent            INTEGER NOT NULL DEFAULT 1,
  independence_group_id  TEXT NOT NULL DEFAULT '',
  content_hash           TEXT NOT NULL DEFAULT '',
  non_independent_reason TEXT,
  tenant_id              TEXT NOT NULL,
  user_id                TEXT NOT NULL,
  PRIMARY KEY (fused_event_id, source_video_id, source_event_ref)
)""",
]
V35_TABLES: dict[str, list[str]] = {
    "sqlite": list(_V35_SQLITE),
    "postgresql": list(_V35_SQLITE),
}
V35_INDEXES: list[str] = [
    "CREATE INDEX IF NOT EXISTS idx_region_groups_owner"
    " ON region_groups(tenant_id, user_id, deleted_at)",
    "CREATE INDEX IF NOT EXISTS idx_region_group_cameras_owner"
    " ON region_group_cameras(tenant_id, user_id)",
    "CREATE INDEX IF NOT EXISTS idx_region_topology_edges_group"
    " ON region_topology_edges(group_id)",
    "CREATE INDEX IF NOT EXISTS idx_region_topology_edges_pair"
    " ON region_topology_edges(from_camera, to_camera)",
    "CREATE INDEX IF NOT EXISTS idx_camera_clock_calibrations_video"
    " ON camera_clock_calibrations(video_id, tenant_id, user_id)",
    "CREATE INDEX IF NOT EXISTS idx_camera_clock_calibrations_camera"
    " ON camera_clock_calibrations(camera_id)",
    "CREATE INDEX IF NOT EXISTS idx_region_fused_events_investigation"
    " ON region_fused_events(investigation_id, tenant_id, user_id)",
    "CREATE INDEX IF NOT EXISTS idx_region_fused_events_group"
    " ON region_fused_events(group_id)",
    "CREATE INDEX IF NOT EXISTS idx_region_fused_events_status"
    " ON region_fused_events(status, stale)",
    "CREATE INDEX IF NOT EXISTS idx_region_event_corroborations_event"
    " ON region_event_corroborations(fused_event_id)",
    "CREATE INDEX IF NOT EXISTS idx_region_event_corroborations_video"
    " ON region_event_corroborations(source_video_id)",
]

# ---------------------------------------------------------------------------
# V36（056）：华为云就绪——配额/邀请凭证/媒体溯源/时基口径/网关能力（只增不改不回填）
# ---------------------------------------------------------------------------
_V36_SQLITE = [
    """CREATE TABLE IF NOT EXISTS invite_credentials (
  id               TEXT PRIMARY KEY,
  token_hash       TEXT NOT NULL UNIQUE,
  tenant_id        TEXT NOT NULL REFERENCES tenants(id),
  role             TEXT NOT NULL DEFAULT 'member',
  label            TEXT NOT NULL DEFAULT '',
  created_by       TEXT NOT NULL,
  created_at       TEXT NOT NULL,
  expires_at       TEXT,
  used_at          TEXT,
  revoked_at       TEXT,
  redeemed_user_id TEXT
)""",
]
V36_TABLES: dict[str, list[str]] = {
    "sqlite": list(_V36_SQLITE),
    "postgresql": list(_V36_SQLITE),
}
V36_COLUMNS: list[tuple[str, str, str]] = [
    # 056 M5：新行默认=运营配额（20GB/2）。旧库已加列（DEFAULT 0）的不回填，
    # 由 V37（PG SET DEFAULT）+ repo.create_user 显式写列保证新注册同口径。
    # T028 实跑修复（2026-11-25）：PG INTEGER 是 32 位，20GiB 默认值溢出
    # （NumericValueOutOfRange）；BIGINT 双方言兼容（SQLite 整型亲和即 64 位）。
    ("users", "storage_quota_bytes", f"BIGINT NOT NULL DEFAULT {DEFAULT_STORAGE_QUOTA_BYTES}"),
    ("users", "max_running_tasks", f"INTEGER NOT NULL DEFAULT {DEFAULT_MAX_RUNNING_TASKS}"),
    ("videos", "source_container", "TEXT NOT NULL DEFAULT ''"),
    ("videos", "content_type", "TEXT NOT NULL DEFAULT ''"),
    ("videos", "ingest_status", "TEXT NOT NULL DEFAULT 'ready'"),
    ("videos", "normalized_key", "TEXT NOT NULL DEFAULT ''"),
    ("videos", "analysis_key", "TEXT NOT NULL DEFAULT ''"),
    ("videos", "audio_status", "TEXT NOT NULL DEFAULT ''"),
    ("videos", "timebase_id", "TEXT NOT NULL DEFAULT ''"),
    ("timebases", "timebase_source", "TEXT NOT NULL DEFAULT 'synthesized_fallback'"),
    ("timebases", "stream_duration_s", "REAL"),
    ("timebases", "container_duration_s", "REAL"),
    ("model_profiles", "capabilities_json", "TEXT NOT NULL DEFAULT '{}'"),
]
V36_INDEXES: list[str] = [
    "CREATE INDEX IF NOT EXISTS idx_invite_tenant ON invite_credentials(tenant_id)",
    "CREATE INDEX IF NOT EXISTS idx_storage_user ON storage_objects(user_id)",
]

# ---------------------------------------------------------------------------
# V38（062）：分片上传会话（大文件 ≥4GB；状态单一权威，分片文件在磁盘卷）
# ---------------------------------------------------------------------------

_V38_SQLITE = [
    """CREATE TABLE IF NOT EXISTS upload_sessions (
  id              TEXT PRIMARY KEY,
  tenant_id       TEXT NOT NULL,
  user_id         TEXT NOT NULL,
  filename        TEXT NOT NULL,
  total_size      BIGINT NOT NULL,
  chunk_size      INTEGER NOT NULL,
  received_chunks TEXT NOT NULL DEFAULT '[]',
  received_bytes  BIGINT NOT NULL DEFAULT 0,
  status          TEXT NOT NULL DEFAULT 'uploading',
  video_id        TEXT NOT NULL DEFAULT '',
  created_at      TEXT NOT NULL,
  updated_at      TEXT NOT NULL
)""",
]
V38_TABLES: dict[str, list[str]] = {
    "sqlite": list(_V38_SQLITE),
    "postgresql": list(_V38_SQLITE),
}
V38_INDEXES: list[str] = [
    "CREATE INDEX IF NOT EXISTS idx_upload_sessions_owner ON upload_sessions(tenant_id, user_id, status)",
    "CREATE INDEX IF NOT EXISTS idx_upload_sessions_sweep ON upload_sessions(status, updated_at)",
]
