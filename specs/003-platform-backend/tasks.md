# Tasks: 平台后端与 API 网关（003 · M3 收口）

**Input**: Design documents from `specs/003-platform-backend/`

**Prerequisites**: [plan.md](plan.md)（必需）、[spec.md](spec.md)（用户故事）、[research.md](research.md)、[data-model.md](data-model.md)、[contracts/](contracts/)、[quickstart.md](quickstart.md)

**Tests**: 本 feature 的 spec 明确给出每个 User Story 的 Independent Test 与 SC-001…SC-014，plan Phase E 也要求契约/集成测试，因此下列任务包含测试；每个测试任务先写失败用例，再实现。

**Organization**: 按 spec 的 6 个 User Story 分组；Setup/Foundational 是所有故事的前置，Polish 收尾。当前代码已是可运行基线，任务以“收口/补齐”为主，不是从零重写。

## Format: `[ID] [P?] [Story] Description`

- **[P]**: 可并行（不同文件、不依赖未完成任务）
- **[Story]**: 所属用户故事（US1…US6）；Setup/Foundational/Polish 不带
- 每条任务都带精确文件路径

## Path Conventions

- 后端：`src/panoptes/platform/`；引擎：`src/panoptes/pipeline/`
- 测试：`tests/unit/`、`tests/integration/`、`tests/contract/`
- 部署：`deploy/`；脚本：`scripts/`
- 静态前端：`web/`（本 feature 不新增构建步骤）

---

## Phase 1: Setup（共享基础设施）

**Purpose**: 依赖、配置、测试骨架与安全脚本；不改变现有行为。

- [X] T001 [P] 更新 `pyproject.toml`：加入 `psycopg[binary]>=3.1`；新增 optional extra `storage = ["boto3>=1.34"]`；在 `[tool.pytest.ini_options].markers` 增加 `contract`、`integration_s3`、`integration_pg`；保持 Python `>=3.11`。
- [X] T002 [P] 在 `src/panoptes/platform/config.py` 增加平台配置项与默认值：`db_url`（空=SQLite）、`storage_backend=local|s3`、`PANOPTES_S3_*`、`media_key_path=var/media.key`、`rate_limit_per_min=60`、`rate_limit_burst=10`、`tenant_concurrency=2`、`retention_days=0`、`video_retention_days=0`、`embedded_worker=1`、`keep_local_artifacts=0`；所有可调项走环境变量（FR-046）。
- [X] T003 [P] 更新 `.gitignore`：忽略 `deploy/.env`、`var/objects/`、`var/backups/`、`tests/.tmp/`、`*.sqlite` 临时库；创建 `tests/contract/` 目录（无需占位文件）。
- [X] T004 [P] 新建 `scripts/check-secrets.sh`：扫描仓库中的 `pk_`、`sk-`、`AKIA`、`BEGIN PRIVATE KEY`、`secret_key` 字面量；跳过 `.env.example` 与测试 fixture 中明确标注的假值；发现命中返回非 0。
- [X] T005 [P] 新建 `tests/support.py`：提供 `platform_settings(tmp_path)`、`client`、`login_admin`、`register_user`、`upload_seed_video`、`submit_task` 共享夹具；保持 `tests/integration/test_platform_api.py` 现有用例可独立运行（不强行迁移其本地夹具）。

**Checkpoint**: 依赖/配置/测试骨架就绪；现有 206 项测试仍应通过。

---

## Phase 2: Foundational（阻塞性前置）

**Purpose**: 数据库、存储、worker、v1 契约、幂等、保留、双语文案等所有故事共用的底座。

**⚠️ CRITICAL**: 本阶段完成前，任何 User Story 的新能力都不得宣称可验收。

- [X] T006 [P] 新建 `src/panoptes/platform/migrations.py`：实现 `schema_meta(version, applied_at, dialect, note)` 与顺序迁移运行器；支持 SQLite 与 PostgreSQL；`Database._init()` 调用它；迁移必须幂等、可在空库与旧库上重复执行。
- [X] T007 在 `src/panoptes/platform/migrations.py` 与 `src/panoptes/platform/db.py` 增加 schema v2：新表 `storage_objects`、`idempotency_keys`、`worker_heartbeats`；`tenants` 增加 `max_running_tasks INTEGER NOT NULL DEFAULT 2`、`retention_days INTEGER NOT NULL DEFAULT 0`、`video_retention_days INTEGER NOT NULL DEFAULT 0`；`api_keys` 增加 `rate_limit_per_min INTEGER NOT NULL DEFAULT 0`；`videos` 增加 `storage_key TEXT NOT NULL DEFAULT ''`、`sha256 TEXT NOT NULL DEFAULT ''`；`tasks` 增加 `storage_prefix`、`artifacts_manifest_json`、`quota_overrun INTEGER NOT NULL DEFAULT 0`、`attempts INTEGER NOT NULL DEFAULT 0`、`idempotency_key`、`dedupe_hash`、`lease_owner`、`lease_until`、`heartbeat_at`；按 data-model §6 建索引。约束与默认值必须与 data-model 逐字一致。
- [X] T008 在 `src/panoptes/platform/db.py` 与 `src/panoptes/platform/repo.py` 实现方言适配：`PANOPTES_DB_URL` 非空时用 psycopg 连接 PostgreSQL；仓储 SQL 保持 `?` 书写并在 PG 侧统一转 `%s`；把 `INSERT OR REPLACE` 改为标准 `ON CONFLICT`；SQLite 事务用 `BEGIN IMMEDIATE`，PG 用默认事务；新增 `tests/unit/test_db_dialect.py` 覆盖占位符、冲突更新与事务。
- [X] T009 [P] 新建 `src/panoptes/platform/storage.py`：定义 `StorageBackend` 协议与 `LocalStorage`（根 `var/objects/`），实现 `ensure_bucket/put/head/open_range/delete/list_prefix`；所有方法线程安全；新增 `tests/unit/test_storage_local.py` 覆盖 put/head/Range/delete/list。
- [X] T010 在同一 `src/panoptes/platform/storage.py` 增加 `S3Storage`：boto3 延迟导入、`PANOPTES_S3_*` 配置、`PATH_STYLE/USE_SSL`、启动 `ensure_bucket`、`head_object`/`get_object(Range=...)`；新增 mock 单测与 `tests/integration/test_storage_s3.py`（`integration_s3`，MinIO 未启动时 skip）。
- [X] T011 [P] 在 `src/panoptes/platform/security.py` 与 `src/panoptes/platform/media.py` 增加媒体签名：HMAC-SHA256(`var/media.key`, `tenant_id|user_id|task_id|kind|name|exp`)；默认 TTL 600s、最大 3600s；提供签发/验签函数；新增 `tests/unit/test_media_token.py`（过期、篡改、跨租户、用途不符）。
- [X] T012 [P] 在 `src/panoptes/platform/app.py` 增加 `/api/v1` 别名中间件（内部重写到 `/api`）与 `X-Panoptes-Api-Version: 1` 响应头；自定义 OpenAPI 暴露 `/api` 与 `/api/v1` 两个 server；新增 `tests/contract/test_openapi_v1.py` 断言路由覆盖与版本头。
- [X] T013 [P] 新建 `src/panoptes/platform/idempotency.py`：规范化请求哈希（video_id/mode/concern/pack/strictness/lang/model_profile_id）、Key 长度 1..128、24h 过期、唯一 `(tenant_id,user_id,key)`；提供 `lookup/store/conflict`；新增 `tests/unit/test_idempotency.py`。
- [X] T014 [P] 新建 `src/panoptes/platform/health.py`：`live`（进程存活）与 `ready`（DB `SELECT 1`、对象存储 `ensure/head`、worker 心跳 <30s）检查；worker 心跳写 `worker_heartbeats`；失败返回 503 与 `storage_unavailable`/`worker_unavailable`；新增 `tests/unit/test_health.py`。
- [X] T015 [P] 在 `src/panoptes/platform/repo.py` 增加任务租约仓储：`claim_next_task`（PG `FOR UPDATE SKIP LOCKED`，SQLite `BEGIN IMMEDIATE`）、`renew_lease`、`release_expired_leases`、`attempts` 上限 2；领取必须原子且带 `lease_owner` fencing；新增 `tests/unit/test_worker_lease.py`。
- [X] T016 [P] 新建 `src/panoptes/platform/retention.py`：选择“终态且 `ended_at + retention_days < now`”的任务；`retention_days=0` 永不选择；提供 dry-run 统计（任务数/对象数/字节数）；新增 `tests/unit/test_retention.py`（不实际删数据）。
- [X] T017 [P] 在 `src/panoptes/platform/messages.py` 增加新错误码的 zh/en 文案：`idempotency_conflict`、`idempotency_key_invalid`、`rate_limited`、`quota_exceeded`、`storage_unavailable`、`storage_object_missing`、`media_token_invalid`、`task_active`、`lease_expired`、`retention_expired`、`worker_unavailable`；新增 `tests/unit/test_messages_v1.py` 断言缺翻数为 0。
- [X] T018 [P] 在 `src/panoptes/platform/artifacts.py` 增加对象清单/同步辅助：白名单含 `report.md/html`、`report.zh.md/html`、`report.en.md/html`、`events.json`、`player_package.json`、`video_annotated.mp4`、`contact_sheet.jpg`、`run_log.json`；`storage_prefix`、`manifest`（key/size/sha256）、`sync_to_storage`（幂等、失败不伪造成功）；新增 `tests/unit/test_artifact_sync.py`。

**Checkpoint**: schema/storage/worker/v1/idempotency/health/retention/messages/artifacts 底座可用；现有测试仍通过。

---

## Phase 3: User Story 1 - 上传视频提交分析任务并取回产物 (Priority: P1) 🎯 MVP

**Goal**: 登录 → 上传 → 异步任务 → 轮询进度 → 取回事件 JSON/标注视频/报告；失败必须可读，不得伪装“未检出”。

**Independent Test**: 用 ≤60s 种子视频走完“登录 → 上传 → 提交 scan → 轮询 → 取回三类产物”，断言终态、产物齐备、失败可读；端到端 ≤15 min（SC-002）。

### Tests for User Story 1

- [X] T019 [P] [US1] 新建 `tests/contract/test_tasks_v1.py`：覆盖 `POST /api/v1/tasks`（202/200）、`GET /api/v1/tasks/{id}/progress`（stage/stages/percent/eta=null/Retry-After）、`GET /api/v1/usage`（7d 默认/90d 上限/无数据不编造）。
- [X] T020 [P] [US1] 新建 `tests/integration/test_task_journey.py`：真实 scan 子进程，覆盖上传→提交→轮询→三类产物→报告正文；失败用例覆盖不可解析视频（422/失败原因，不显示“未检出”）。
- [X] T021 [P] [US1] 新建 `tests/integration/test_task_idempotency.py`：同 Key 同体重放返回原 task（200 + `Idempotency-Replayed: true`）、同 Key 异体 409、无 Key 10 分钟指纹去重、失败/取消后可重提。
- [X] T022 [P] [US1] 新建 `tests/integration/test_task_lifecycle.py`：模拟 worker 崩溃/租约过期/取消/超时，断言任务到达 `succeeded/failed/canceled` 之一，绝不永久 `running`；`lease_expired` 可读。

### Implementation for User Story 1

- [X] T023 [US1] 改造 `src/panoptes/platform/app.py` 上传链路：流式临时文件 → ffprobe → `storage.put` → DB 写 `videos.storage_key/sha256` + `storage_objects(kind=original_video)`；失败清理临时文件与对象；保持 512MB 上限与不可解析 422。
- [X] T024 [US1] 在 `src/panoptes/platform/app.py` 的 `_submit_task_core` 与 `src/panoptes/platform/conversations.py` 接入幂等：读 `Idempotency-Key`、计算指纹、重放/冲突/去重；新任务 202，重放 200；审计记录 `replayed/deduplicated`。
- [X] T025 [US1] 在 `src/panoptes/platform/app.py` 增加 `GET /api/v1/tasks/{id}/progress`：复用 `artifacts.progress_of`；`eta` 恒 null；运行中 `Retry-After: 2`；跨用户/跨租户 404；`queue_position` 来自租户并发计数。
- [X] T026 [US1] 在 `src/panoptes/platform/app.py` 与 `src/panoptes/platform/repo.py` 增加 `GET /api/v1/usage`：按 `llm_calls` 聚合 calls/tokens/failed/latency，任务表聚合任务数与视频秒数；默认 7 天、最大 90 天；返回 quota 与 `notes`（计数器不一致时以台账为准）。
- [X] T027 [US1] 在 `src/panoptes/platform/tasks.py` 任务终态后调用 `artifacts.sync_to_storage`：上传白名单产物/帧/台账/进度，写 `storage_prefix` 与 `artifacts_manifest_json`；同步失败时任务仍可 `succeeded`，但 `has` 标记缺失并写审计，不伪造产物可取回。
- [X] T028 [US1] 在 `src/panoptes/platform/app.py` 产物下载 `/api/tasks/{id}/artifact/{name}` 改为优先按 manifest 从存储读取，LocalStorage/本地 scratch 作为回退；白名单外 404；对象缺失 404 `storage_object_missing`。
- [X] T029 [US1] 在 `src/panoptes/platform/artifacts.py` 与 `src/panoptes/platform/app.py` 更新任务摘要/详情：`has` 依据 manifest + 实际对象；新增 `report_langs`、`storage_synced`、`queue_position`、`attempts`（不暴露 `lease_owner`）；不改变现有字段名。
- [X] T030 [US1] 在 `src/panoptes/platform/tasks.py` 与 `src/panoptes/platform/repo.py` 完成用量对账：以 `llm_calls` 汇总覆盖 `tasks.calls/input_tokens/output_tokens`，同步 `tenants.calls_used`；运行中超额置 `quota_overrun=1`、写审计，但不中止任务。
- [X] T031 [US1] 在 `src/panoptes/platform/app.py` 与 `src/panoptes/platform/repo.py` 的 `audit()` 增加审计：上传、提交、幂等重放/去重、产物同步失败、配额超额；字段含 `request_id`，不含密钥/完整 Key。
- [X] T032 [US1] 在 `src/panoptes/platform/artifacts.py`/`app.py` 暴露 `queue_position`（同租户更早的 queued 任务数）与 `attempts`；租户无运行中任务时为 0；不返回 worker id/租约时间。

**Checkpoint**: US1 可独立验收（LocalStorage + SQLite 即可）；生产形态仍需 US5/US6。

---

## Phase 4: User Story 2 - 两租户数据严格隔离 (Priority: P1)

**Goal**: 两租户/两用户/两把 Key 对彼此的视频、任务、产物、进度、用量、媒体一律 404，且不泄露存在性。

**Independent Test**: A/B 各一名用户与 Key，交叉遍历所有资源标识；100% 404；列表/用量/产物清单不出现对方数据。

### Tests for User Story 2

- [X] T033 [P] [US2] 新建 `tests/contract/test_storage_isolation.py`：对象键必须以 `videos/{tenant}/{user}/` 或 `tasks/{tenant}/{user}/` 开头；跨前缀 `put/head/open_range/delete` 一律拒绝；断言错误不泄露键/桶。
- [X] T034 [P] [US2] 新建 `tests/integration/test_isolation_v2.py`：两租户 × 两用户 × 两 Key 交叉访问 task/video/artifact/progress/usage/media，全部 404；列表与用量不泄漏；删除后仍然 404。

### Implementation for User Story 2

- [X] T035 [US2] 在 `src/panoptes/platform/repo.py` 为新查询补租户/用户过滤：`storage_objects`、`idempotency_keys`、`llm_calls` 聚合、usage、租约/队列计数；所有 WHERE 同时带 `tenant_id` 与 `user_id`（内容）或 `tenant_id`（配置）。
- [X] T036 [US2] 在 `src/panoptes/platform/storage.py` 与 `repo.py` 强制对象键前缀校验：写入/读取/删除前解析 `tenant_id/user_id`，不匹配抛不可区分 404；禁止 `..`、绝对路径、空名。
- [X] T037 [US2] 在 `src/panoptes/platform/app.py` 统一新处理器作用域：progress/usage/artifact/media-token 均先查 `get_task(tenant,id,user)`；跨用户/跨租户与不存在同形；不返回对方名称/模型/用量。
- [X] T038 [US2] 在 `src/panoptes/platform/app.py`/`repo.py` 收紧管理面：`/api/admin/*` 只暴露账号/租户/审计/用量元数据，不提供任务产物/媒体内容下载；新增测试断言管理员也无法读取他人产物内容。

**Checkpoint**: US1 + US2 可独立验收；隔离测试覆盖新增的存储/进度/用量面。

---

## Phase 5: User Story 3 - 以 API Key 对外提供分析能力 (Priority: P2)

**Goal**: 集成方用 `pk_…` 完成提交→轮询→取回产物；Key 可吊销、使用可审计、受租户配额与租户/Key 双桶限流约束。

**Independent Test**: 签发 Key → 完整分析冒烟 → 审计还原 → 吊销后 401；429 带 `Retry-After`；配额耗尽零模型调用。

### Tests for User Story 3

- [X] T039 [P] [US3] 新建 `tests/contract/test_api_keys_v1.py`：Key 签发只回一次完整值、列表只回前缀、吊销幂等、`rate_limit_per_min` 字段、401 不泄露 Key 是否存在。
- [X] T040 [P] [US3] 新建 `tests/integration/test_api_key_flow.py`：Key 提交/轮询/产物/用量/审计；吊销后全部 401；配额耗尽 429 且 `llm_calls` 增量为 0；Key 桶与租户桶分别触发。

### Implementation for User Story 3

- [X] T041 [US3] 在 `src/panoptes/platform/app.py`/`security.py`/`config.py` 实现租户 + API Key 双桶令牌限流：`key:<id>` 与 `tenant:<id>` 同时检查；默认 60/min、burst 10；`api_keys.rate_limit_per_min` 覆盖；429 + `Retry-After`；单 API 副本限制写入文档。
- [X] T042 [US3] 在 `src/panoptes/platform/app.py` 与 `src/panoptes/platform/repo.py` 为每次 API Key 调用写审计：时间、Key id/prefix（非完整值）、租户、端点、结果、用量；吊销/失败尝试同样留痕。
- [X] T043 [US3] 在 `src/panoptes/platform/app.py` 统一 Key 认证失败：不存在/已吊销/用户停用/租户停用一律 401 `unauthenticated`，响应不可区分；失败审计不写完整 Key。
- [X] T044 [US3] 在 `src/panoptes/platform/app.py`/`repo.py` 暴露 Key 元数据：`GET /api/keys` 增加 `rate_limit_per_min`、`last_used_at`、`revoked_at`、`calls`；管理员设置增加默认 rate/burst；不改变现有字段名。

**Checkpoint**: US3 可独立验收；API Key 与用户令牌共享同一套隔离/配额/产物语义。

---

## Phase 6: User Story 4 - 双语 API 响应与双语报告 (Priority: P2)

**Goal**: API 错误/状态/进度/用量按语言协商返回；同一任务产出中英两份报告，事实字段逐项一致，无需重跑分析。

**Independent Test**: 同一完成任务分别 `?lang=zh`/`?lang=en` 取报告与错误，结构与数字一致；`report.zh.*` 与 `report.en.*` 均存在；不支持语种回落并明示。

### Tests for User Story 4

- [X] T045 [P] [US4] 新建 `tests/contract/test_language_v1.py`：`?lang=` > 用户 > 租户 > `Accept-Language` > 默认；不支持语种回落；新错误码 zh/en 齐全；响应带 `lang`。
- [X] T046 [P] [US4] 新建 `tests/integration/test_report_langs.py`：同一任务存在 `report.zh.md/html` 与 `report.en.md/html`；事件、时刻、测量、成本逐字段一致；`report.md` 等于请求语言版本。

### Implementation for User Story 4

- [X] T047 [US4] 在 `src/panoptes/pipeline/p6_report.py` 与 `src/panoptes/pipeline/orchestrator.py` 同时渲染 zh/en 两份 Markdown/HTML（001 的加法改动；同一 `Report`、同一 `cfg` 事实）：写 `report.zh.*`、`report.en.*`，并保留 `report.md/html` 为请求语言；不重跑分析、不新增模型调用。
- [X] T048 [US4] 在 `src/panoptes/platform/artifacts.py`/`app.py` 把双语言报告加入下载白名单、证据导出 zip、任务详情 `report_langs`；缺失某语言时如实标注，不回退冒充。
- [X] T049 [US4] 在 `src/panoptes/platform/artifacts.py` 任务详情增加 `report_langs`（实际存在的语言列表）与 `text_lang`（请求语言）；不改变 `report.md` 旧字段语义。
- [X] T050 [US4] 在 `src/panoptes/platform/messages.py`/`app.py` 为 progress/usage/media-token/health 的新说明补齐 zh/en，并在响应中带 `lang`；审计 detail 不写单语硬编码。
- [X] T051 [US4] 扩展 `tests/unit/test_language_negotiation.py`：覆盖 `/api/v1` 新端点、错误码、`Accept-Language` 与 `?lang=` 冲突、用户/租户默认；断言缺翻 0。

**Checkpoint**: US4 可独立验收；005 报告页可在后续消费 `report.zh/en`，本 feature 不改 UI。

---

## Phase 7: User Story 5 - 产物的受权媒体访问 (Priority: P3)

**Goal**: 媒体无公共路径；原始视频/标注视频/contact sheet/证据帧经平台授权访问，支持 Range；token 短时、绑定租户/用户/任务；删除即失效。

**Independent Test**: 未认证/跨用户/跨租户/过期/篡改/直连对象存储 100% 拒绝；授权后 206/416 正确；删除任务/视频后旧 token 失效。

### Tests for User Story 5

- [X] T052 [P] [US5] 新建 `tests/contract/test_media_v1.py`：`media-token` 的 kind/name 白名单、TTL 600/最大 3600、跨租户/篡改/过期 404、token 不能换对象。
- [X] T053 [P] [US5] 新建 `tests/integration/test_media_storage.py`：原始/标注/contact sheet/帧 Range 206/416；未认证/跨租户 404；删除任务/视频后媒体与旧 token 404；对象缺失 404 `storage_object_missing`。

### Implementation for User Story 5

- [X] T054 [US5] 在 `src/panoptes/platform/app.py` 增加 `POST /api/v1/tasks/{id}/media-token`：校验任务归属/未删；按 kind 解析对象键；默认 TTL 600、最大 3600；返回 `url/kind/expires_at/ttl_s`；审计不含 token。
- [X] T055 [US5] 在 `src/panoptes/platform/media.py` 实现存储后端 Range：`head` 取大小/content-type，`open_range` 流式返回；单段 200/206/416；`Accept-Ranges`/`Content-Range` 正确；LocalStorage 与 S3Storage 同一路径。
- [X] T056 [US5] 在 `src/panoptes/platform/app.py` 增加 `GET /api/media/{task_id}/artifact/{name}`，白名单仅 `video_annotated.mp4`/`contact_sheet.jpg`；与原始/帧路由共用授权与 Range。
- [X] T057 [US5] 在 `src/panoptes/platform/app.py`/`repo.py`/`storage.py` 改造删除：任务删除清 `tasks/{tenant}/{user}/{task_id}/` 前缀、`storage_objects`、台账/处置/追加；视频删除清原始对象；删除幂等；审计/源视频按策略保留。
- [X] T058 [US5] 在 `src/panoptes/platform/artifacts.py`/`repo.py` 增加按 manifest 解析对象键：`frame` 名只允许 frames 白名单；缺失/歧义 404；不拼接用户输入到键路径。

**Checkpoint**: US5 可独立验收；媒体不再依赖本地文件系统。

---

## Phase 8: User Story 6 - 一键起栈与运行健康 (Priority: P3)

**Goal**: 干净机器 compose 一键起 PostgreSQL/MinIO/API/worker；健康可探测；重启不丢终态；备份/恢复可核对；TLS 可选。

**Independent Test**: `docker compose up -d --build` 连续 3 次；`/api/health/ready` 全绿；跑一次上传→任务→产物；重启 worker/栈后任务终态明确；备份恢复后产物可取回。

### Tests for User Story 6

- [X] T059 [P] [US6] 新建 `scripts/smoke_compose.sh`：等待 ready → 登录/上传/scan/产物/跨租户 404 → 重启 worker → 断言终态；可重复执行 3 次；输出每步耗时。
- [X] T060 [P] [US6] 新建 `tests/integration/test_pg_storage.py`：标记 `integration_pg`/`integration_s3`；覆盖 PostgreSQL 迁移、仓储读写、MinIO put/head/Range/delete；未设环境变量时 skip。

### Implementation for User Story 6

- [X] T061 [US6] 新建 `deploy/Dockerfile`：Python 3.12-slim + ffmpeg/libgl + `postgresql-client` + `procps`；非 root；`pip install .[storage,agent]`；入口可被 compose 覆盖；不拷贝 `.env`/密钥/备份。
- [X] T062 [US6] 新建 `deploy/compose.yaml`：`db`（postgres:16-alpine）、`minio`、`migrate`、`api`、`worker`、可选 `caddy`；健康检查、`depends_on` 条件、`pgdata/miniodata/panoptes_data` 卷；api/worker 共享 `/data`；端口/环境按 deployment.md。
- [X] T063 [US6] 新建 `deploy/Caddyfile`：反向代理 `api:8080`；`PANOPTES_DOMAIN` 设置时自动 HTTPS；安全头；不压缩视频；保留 Range 头。
- [X] T064 [US6] 新建 `deploy/.env.example`：全部环境变量占位（DB/MinIO/S3/管理员/域名/限流/保留）；不含真实值；确认 `.gitignore` 覆盖 `deploy/.env`。
- [X] T065 [US6] 在 `src/panoptes/platform/__main__.py` 增加 `migrate` 子命令：调用 `migrations.py`，输出 dialect/版本/应用条数；compose `migrate` 服务使用它；失败非 0。
- [X] T066 [US6] 新建 `src/panoptes/platform/worker.py`：worker 主循环、原子领取、租约续期、心跳、优雅退出；在 `__main__.py` 增加 `worker --workers N`；与 `tasks.py` 的执行核心复用，不复制判断逻辑。
- [X] T067 [US6] 在 `src/panoptes/platform/__main__.py`/`retention.py` 增加 `gc --dry-run|--apply`：选择过期终态任务、删对象/内容/墓碑；dry-run 不写库；apply 幂等、失败继续并记录；源视频/审计按策略保留。
- [X] T068 [US6] 在 `src/panoptes/platform/__main__.py`/`storage.py` 增加 `migrate-storage --dry-run|--apply|--verify|--purge-local`：本地 `videos.rel_path`/`tasks.run_dir` → 对象键；sha256 校验；幂等；verify 不过禁止 purge。
- [X] T069 [US6] 在 `src/panoptes/platform/__main__.py` 扩展 `backup`：PG 模式 `pg_dump` + `secret.key` + `jwt.key`/`media.key` + `objects.jsonl` + `manifest.json`；SQLite 模式保留现有快照；新增 `verify-objects` 按清单校验存在/哈希。
- [X] T070 [US6] 在 `src/panoptes/platform/health.py`/`app.py` 完成 live/ready 路由：DB/storage/worker 三项；503 带可读 checks；`doctor` 同步检查 DB/存储/worker/密钥/双语；不泄露桶名以外的内部路径。
- [X] T071 [US6] 在 `src/panoptes/platform/repo.py`/`worker.py` 实现租户级并发：`tenants.max_running_tasks` 默认 2；领取时仅选该租户运行中 < 上限的任务；`queue_position` 可见；超限排队而非拒绝。
- [X] T072 [US6] 在 `src/panoptes/platform/worker.py`/`repo.py` 实现租约恢复：心跳 10s、租约 60s；过期任务 `attempts < 2` 重排，否则 `failed(lease_expired)`；旧 worker 不得在租约过期后写终态（fencing）。
- [X] T073 [US6] 在 `src/panoptes/platform/server.py`/`config.py` 支持 `PANOPTES_EMBEDDED_WORKER`：开发默认 1（现有进程内线程池），compose 设 0；两种模式共享同一执行核心与审计。
- [X] T074 [US6] 校验 compose：`docker compose -f deploy/compose.yaml config` 无密钥警告；`up -d --build` 后 `migrate` 成功、`api` ready、`worker` 心跳；`docker compose down/up` 后已完成任务与产物仍可取回；记录到 `specs/003-platform-backend/quickstart.md`。（2026-10-20 本机验证：3 轮 + worker 重启冒烟通过，整栈 down/up 后产物 SHA-256 一致；镜像改为 `pgsty/silo`，构建需 Docker VM ≥12 GB，国内可设 `APT_MIRROR`）

**Checkpoint**: US6 可独立验收；M3 的一键栈/健康/重启/备份闭环。

---

## Phase 9: Polish & Cross-Cutting Concerns

**Purpose**: CI、文档回写、全量验收与清理；不新增功能。

- [X] T075 [P] 新建 `.github/workflows/quality.yml`：Python 3.11/3.12；`pytest tests/unit tests/integration tests/contract`（SQLite）；可选 PG/MinIO service job（`integration_pg`/`integration_s3`）；不跑真实模型。
- [X] T076 [P] 更新 `specs/003-platform-backend/spec.md`：把 11 个 `[NEEDS CLARIFICATION]` 替换为 research.md 的决议（含用户级隔离、保留默认 0、TLS、SSO 不做等）；更新 Status 为“Implemented (M3 closure pending verification)”或等价。
- [X] T077 更新 `specs/003-platform-backend/implementation.md` 与 `specs/README.md`：反映对象存储/PG/worker/compose/v1/幂等/用量/双报告的实际状态；删除已过时的“未做”条目；保留未做项（002/004/006/008）。
- [X] T078 [P] 更新 `specs/003-platform-backend/contracts/api.md` 与 `api-v1.md`：在 api.md 顶部标注 v1 稳定面与 `/api/v1` 别名；api-v1 状态改为 frozen（契约测试通过后）；补 `report.zh/en` 产物名。
- [X] T079 运行 `scripts/check-secrets.sh` 并接入 CI；扫描仓库/镜像/日志/产物，0 命中；把结果写入 `specs/003-platform-backend/implementation.md`。
- [X] T080 运行全量 `pytest tests -q` + `web/tools/smoke_platform.py` + `scripts/smoke_compose.sh`；按 SC-001…SC-014 在 `specs/003-platform-backend/implementation.md` 填验收记录（真实模型 SC-002 标注“费用确认后手动”）。
- [X] T081 性能/成本冒烟：5 段种子视频 `scan` 零 token 跑通并记录耗时；`analyze` 手动执行清单写入 `specs/003-platform-backend/quickstart.md` 与 `implementation.md`，不在 CI 跑。
- [X] T082 清理：把 `src/panoptes/platform/app.py` 中剩余直连 SQL 移到 `repo.py`；`rg "execute\\(" src/panoptes/platform/app.py` 应为 0（除事务/迁移专用）；保持现有测试通过。
- [X] T083 [P] 更新 `web/tools/smoke_platform.py`：覆盖 `/api/v1` 别名、progress、usage、media-token、双语言报告产物；不改变现有页面行为；报告页 UI 切换留给 005。

## Phase 10: 云部署安全门（2026-10-20 审计修复）

**Purpose**: 关闭面向云上多租户/二次开发的 P0/P1 安全与工程门禁；不改变产品语义。

- [X] T084 [P] 登录防爆破：IP 令牌桶 + `audit` 失败窗口锁定（账号/IP 双阈值）；新增 `test_login_attempts_are_rate_limited_per_ip`、`test_account_locks_after_repeated_failures`。
- [X] T085 [P] 会话 Cookie：`PANOPTES_COOKIE_SECURE=auto|always|never`，HTTPS（含可信反代 `X-Forwarded-Proto`）加 `Secure`；生产禁止 `never`；新增 `test_https_session_cookie_is_secure`。
- [X] T086 [P] 模型端点 SSRF：`modelconfig.validate_endpoint()`（HTTPS/私网拒绝/禁重定向/可选域名白名单）；接入 probe/list/probe_profile/tasks/agent；新增 `tests/unit/test_model_url_guard.py` 与 `model_url_blocked` 双语。
- [X] T087 [P] ReAct TLS：`PANOPTES_AGENT_VERIFY_SSL` 默认 true；显式 CA bundle 与 `SAFE_CERT_DIR`；ReAct/vision 集成测试在 verify=true 下通过。
- [X] T088 [P] 引擎子进程环境最小化：`tasks.child_env()` allowlist；新增 `tests/unit/test_child_env.py`。
- [X] T089 [P] 多副本共享限流：可选 Redis 原子令牌桶（`panoptes[redis]`）；compose 增 `redis` 服务并默认注入 `PANOPTES_REDIS_URL`。
- [X] T090 [P] Compose 收口：API/MinIO 控制台默认绑 `127.0.0.1`；`minio-init` 建独立 S3 用户与桶级策略；只读根文件系统、`cap_drop: ALL`、`no-new-privileges`；`deploy/.env.example` 增安全变量。
- [X] T091 [P] 安全头：应用中间件 + Caddy 双份 CSP/HSTS/nosniff/Frame/Referrer；`/web` 扩展名白名单，`/docs` 默认关闭；新增静态暴露测试。
- [X] T092 [P] 备份加密：生产强制 `PANOPTES_BACKUP_PASSPHRASE`，密钥写 `*.key.enc`（PBKDF2+Fernet）；`vault.decrypt_key_file()` 供恢复。
- [X] T093 [P] CI 门禁：安装 agent/redis extras（禁止 agent 测试静默 skip）、ruff、coverage≥55%、gitleaks 全历史、pip-audit、Docker build + Trivy。
- [X] T094 [P] 工程规范：`CONTRIBUTING.md`、`SECURITY.md`、`AGENTS.md`、`CODEOWNERS`、PR 模板、`.editorconfig`、`.pre-commit-config.yaml`、`docs/architecture.md`、前端 ESLint/Prettier 配置。
- [X] T095 [P] 生产 fail-fast：默认管理员口令 / `COOKIE_SECURE=never` / 允许 HTTP 或私网模型端点 → 拒绝启动。

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: 无依赖，可立即开始。
- **Foundational (Phase 2)**: 依赖 Setup；**阻塞所有 User Story**。
- **US1 (Phase 3, P1)**: 依赖 Foundational；MVP。
- **US2 (Phase 4, P1)**: 依赖 Foundational；与 US1 共享 `app.py`/`repo.py`，建议在 US1 的提交/产物形状稳定后并行收口。
- **US3 (Phase 5, P2)**: 依赖 Foundational + US1（任务提交/产物）；与 US2 可并行。
- **US4 (Phase 6, P2)**: 依赖 Foundational + US1（报告产物）；与 US3 可并行。
- **US5 (Phase 7, P3)**: 依赖 Foundational + US1（产物清单）；与 US4 可并行。
- **US6 (Phase 8, P3)**: 依赖 Foundational + US1 + US5（存储/媒体）；是 M3 部署闭环。
- **Polish (Phase 9)**: 依赖所有目标故事完成。

### User Story Dependencies

- **US1 (P1)**: 无其他故事依赖；提供任务/产物/进度/用量基础。
- **US2 (P1)**: 独立可测，但需要 US1 创建资源；不得依赖 US3/US4/US5。
- **US3 (P2)**: 复用 US1 的提交/轮询/产物；Key 认证与限流独立。
- **US4 (P2)**: 报告双版本独立；语言协商覆盖 US1/US3 的新端点。
- **US5 (P3)**: 媒体存储独立；删除依赖 US1 的任务生命周期。
- **US6 (P3)**: 编排依赖 US1/US5；不得把未完成的存储/worker 说成“一键栈可用”。

### Within Each User Story

- 测试先写并确认失败 → 模型/仓储 → 服务/路由 → 集成 → 审计/双语。
- 同一文件的任务不要并行；`app.py`/`repo.py`/`tasks.py` 是热点文件，按顺序做。
- 每个 Checkpoint 必须能独立跑该故事的测试。

### Parallel Opportunities

- Phase 1 的 T001–T005 全部可并行（不同文件）。
- Phase 2 的 T006/T007/T008 有迁移依赖，按顺序；T009/T010 同文件，按顺序；其余 T011–T018 可并行（不同文件）。
- US1 的测试 T019–T022 可并行（不同文件）；实现 T023–T032 多数改 `app.py`/`tasks.py`，按顺序。
- US2 的测试 T033/T034 可并行；实现 T035–T038 按 `repo.py`→`storage.py`→`app.py` 顺序。
- US3 测试 T039/T040 可并行；实现 T041–T044 按限流→审计→认证→元数据顺序。
- US4 测试 T045/T046 可并行；T047（001 P6）与 T048（平台白名单）可分线，T049–T051 收口。
- US5 测试 T052/T053 可并行；T054/T056 同 `app.py` 顺序，T055 `media.py` 可并行，T057/T058 收口。
- US6 测试 T059/T060 可并行；T061–T064 部署文件可并行；T065–T073 按 migrate→worker→gc→migration→backup→health→并发→租约→embedded 顺序。

---

## Parallel Example: User Story 1

```bash
# 先并行写四个失败测试：
Task: "tests/contract/test_tasks_v1.py"
Task: "tests/integration/test_task_journey.py"
Task: "tests/integration/test_task_idempotency.py"
Task: "tests/integration/test_task_lifecycle.py"

# 底座已完成后，按文件串行实现：
Task: "上传链路 storage.put（app.py）"
Task: "幂等提交（app.py + conversations.py）"
Task: "进度/用量端点（app.py + repo.py）"
Task: "产物同步（tasks.py + artifacts.py）"
```

## Parallel Example: User Story 2

```bash
Task: "tests/contract/test_storage_isolation.py"
Task: "tests/integration/test_isolation_v2.py"
# 实现按 repo.py → storage.py → app.py 顺序，避免同文件冲突
```

## Parallel Example: User Story 6

```bash
Task: "deploy/Dockerfile"
Task: "deploy/compose.yaml"
Task: "deploy/Caddyfile"
Task: "deploy/.env.example"
# 之后：migrate → worker → gc → migrate-storage → backup → health
```

## Implementation Strategy

### MVP First（US1 + US2）

1. 完成 Phase 1 Setup。
2. 完成 Phase 2 Foundational（数据库/存储/worker/v1/幂等/健康/文案）。
3. 完成 US1：上传→任务→产物闭环。
4. **STOP and VALIDATE**：US1 独立测试通过；用 scan 零 token 跑种子视频。
5. 完成 US2：隔离测试全绿；这是 M3 第一条 P1 验收线。

### Incremental Delivery

1. Setup + Foundational → 底座就绪。
2. US1 → 可分析、可取产物（LocalStorage/SQLite 也可验收）。
3. US2 → 多租户/多用户隔离达标。
4. US3 → API Key 对外集成可用。
5. US4 → 双语 API + 双版本报告。
6. US5 → 对象存储媒体/受权 Range。
7. US6 → compose 一键栈/健康/重启/备份。
8. Polish → CI/文档/全量 SC 验收。

### Parallel Team Strategy

- 底座（Phase 1–2）集中完成，避免多人同时改 `db.py`/`repo.py`/`storage.py`。
- 底座完成后：
  - 开发者 A：US1（`app.py`/`tasks.py`/`artifacts.py`）
  - 开发者 B：US2（`repo.py` 隔离 + 测试；等 A 的提交形状稳定）
  - 开发者 C：US3（`app.py` 限流/审计；与 A 协调同文件）
  - 开发者 D：US4（`p6_report.py` + 文案；独立文件多）
- US5/US6 在 US1 产物形状稳定后开始；US6 的部署文件与 US5 的媒体实现可并行。

---

## Notes

- [P] 只表示“不同文件且无未完成依赖”；同一文件（尤其 `app.py`/`repo.py`/`tasks.py`）不要并行改。
- 测试任务先写失败用例；每个 Checkpoint 跑该故事测试 + 现有 206 项回归。
- 任何失败/降级/同步失败都必须可读、可审计；不得把“失败”显示为“未检出”（宪法 V）。
- 新增任何用户可见字符串，同批补 zh/en；缺翻即回归（宪法 IV）。
- 任何密钥/token 不得出现在日志、审计、产物、测试快照；`scripts/check-secrets.sh` 必须 0 命中（宪法 VIII）。
- 每个任务完成后可提交；提交信息写“做了什么 + 为什么”；涉及模型/提示词的变更仍需 006 回归（本 feature 不修改提示词）。
- 真实 `analyze` 测试需要费用确认；CI 只跑 `scan`/fixture。
