# Data Model：003 平台后端

**Feature**: 003-platform-backend | **Date**: 2026-10-20 | **Plan**: [plan.md](plan.md) | **Research**: [research.md](research.md)

本文件描述 003 的持久化模型：现有表、本计划新增的表/列、状态机、关系与迁移映射。**所有 SQL 仍收拢在 `src/panoptes/platform/repo.py`**；本文件不替代迁移代码。

## 0. 约定

- **主键**：业务表使用带前缀的字符串 ID（`t_…`/`u_…`/`v_…`/`task_…`/`pk_…`/`c_…`/`evt_…`），便于日志与审计可读；`llm_calls` 使用自增整数。
- **时间**：ISO-8601 带时区字符串（`now_iso()`）；视频内时刻用秒（float）。
- **软删除**：`videos.deleted_at`、`tasks.deleted_at` 为墓碑；读接口一律过滤。对象存储的删除是独立幂等操作。
- **隔离**：所有内容查询必须同时带 `tenant_id` 与 `user_id`（007 起用户级隔离）；配置/审计按 `tenant_id` 收窄。跨用户/跨租户返回 404，不可区分。
- **审计**：`audit` 只有 INSERT；平台管理员 GC 也不删除审计（默认长期保留）。
- **凭证**：`api_keys.key_hash` 只存 SHA-256；`model_profiles.api_key_enc`/`model_config_history.api_key_enc` 只存 Fernet 密文；明文永不入库/入日志。

## 1. 实体总览

```text
Tenant 1─N User 1─N Video 1─N Task 1─N LlmCall
  │            │           │        ├─N StorageObject
  │            │           │        ├─N EventDisposition
  │            │           │        └─N ReportAppend
  │            ├─N ApiKey   │
  │            ├─N Conversation 1─N Message ──0..1 Task
  │            └─N ModelProfile 1─N ModelConfigHistory
  ├─N PackOverride
  ├─N Audit
  └─N WorkerHeartbeat（逻辑归属，非 FK）
```

## 2. 现有实体（保留，做加法）

### Tenant

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| id | TEXT PK | `t_…` |
| name | TEXT | 显示名 |
| created_at | TEXT | ISO-8601 |
| default_lang | TEXT | `zh`/`en` |
| call_quota | INTEGER | 0 = 不限 |
| calls_used | INTEGER | 快速计数器；与 `llm_calls` 对账 |
| enabled | INTEGER | 0/1 |
| **max_running_tasks** | INTEGER | 新增；默认 2；0 = 不限 |
| **retention_days** | INTEGER | 新增；任务/产物保留天数；0 = 不自动清理 |
| **video_retention_days** | INTEGER | 新增；源视频保留天数；0 = 保留至用户删除 |

### User

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| id | TEXT PK | `u_…` |
| tenant_id | TEXT FK → tenants | 必填 |
| username | TEXT UNIQUE | 3–32，`[A-Za-z0-9_.-]` |
| display_name | TEXT | 可空 |
| password_hash | TEXT | scrypt |
| role | TEXT | `platform_admin` / `tenant_admin` / `member` |
| lang | TEXT | 空 = 跟随租户/默认 |
| enabled | INTEGER | 0/1 |
| created_at / last_login_at | TEXT | ISO-8601 |
| token_epoch | INTEGER | 改密/停用后 +1，旧 JWT 立即失效 |

### ApiKey

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| id | TEXT PK | `pk_…`（内部 id） |
| tenant_id / user_id | TEXT FK | 归属用户，带租户 |
| label | TEXT | 可空 |
| prefix | TEXT | 前 8 位，仅展示 |
| key_hash | TEXT UNIQUE | SHA-256；完整 Key 只签发时展示一次 |
| created_at / last_used_at / revoked_at | TEXT | ISO-8601 |
| calls | INTEGER | 使用计数 |
| **rate_limit_per_min** | INTEGER | 新增；0/NULL = 继承全局 |

### Video

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| id | TEXT PK | `v_…` |
| tenant_id / user_id | TEXT FK | 归属 |
| name | TEXT | 原始文件名（清洗后） |
| rel_path | TEXT | **兼容字段**；本地开发/迁移期使用 |
| **storage_key** | TEXT | 新增；对象键，S3 模式必填 |
| **sha256** | TEXT | 新增；上传内容哈希，用于去重/迁移校验 |
| size_bytes | INTEGER | 实测大小 |
| duration_s / fps / width / height / n_frames | REAL/INTEGER | ffprobe 解码实测 |
| notes_json | TEXT | 体检备注（JSON 数组） |
| created_at | TEXT | ISO-8601 |
| deleted_at | TEXT | 软删除；删除后媒体/列表/详情 404 |

### Task

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| id | TEXT PK | `task_…` |
| tenant_id / user_id / video_id | TEXT FK | 提交者与视频归属必须一致 |
| mode | TEXT | `scan` / `analyze` |
| concern / pack / strictness / lang | TEXT | 提交参数 |
| status | TEXT | `queued/running/succeeded/failed/canceled` |
| error | TEXT | 可读失败原因；不得为空字符串伪装成功 |
| exit_code | INTEGER | 引擎退出码 |
| run_dir | TEXT | **兼容字段**；本地运行目录 |
| **storage_prefix** | TEXT | 新增；任务产物对象前缀 |
| **artifacts_manifest_json** | TEXT | 新增；产物名 → 对象键/大小/sha256 |
| model_source / model_label / model_profile_id / model_fast / model_strong | TEXT | 模型归因 |
| cancel_requested | INTEGER | 0/1 |
| **quota_overrun** | INTEGER | 新增；运行中超额标记 |
| **idempotency_key** | TEXT | 新增；最近一次客户端 Key（可空） |
| **dedupe_hash** | TEXT | 新增；服务端指纹 |
| **attempts** | INTEGER | 新增；租约重排次数，默认 0 |
| **lease_owner** | TEXT | 新增；worker id（fencing） |
| **lease_until / heartbeat_at** | TEXT | 新增；租约/心跳 |
| calls / input_tokens / output_tokens | INTEGER | 用量汇总（以 `llm_calls` 对账） |
| created_at / started_at / ended_at | TEXT | ISO-8601 |
| deleted_at | TEXT | 软删除；仅终态可删 |

### LlmCall（007 已落地，003 复用）

| 字段 | 类型 | 说明 |
|---|---|---|
| id | INTEGER PK AUTOINCREMENT | 逐笔序号 |
| task_id / tenant_id / user_id | TEXT | 归属 |
| seq | INTEGER | 任务内序号；`UNIQUE(task_id, seq)` |
| ts / stage / model / prompt_version | TEXT | 时间、阶段、模型、提示词版本 |
| window_start / window_end / fps / frames | REAL/INTEGER | 窗口与载荷 |
| cached | INTEGER | 缓存命中 |
| input_tokens / output_tokens / latency_s | INTEGER/REAL | 用量与时延 |
| ok / error / parse_failed | INTEGER/TEXT | 失败与解析失败 |
| raw_json | TEXT | 原始记录（不含凭证） |

### Audit

`id, ts, tenant_id, user_id, actor, action, target, result, detail, request_id, ip`。只 INSERT；`request_id` 贯穿日志/任务/审计。

### 会话与事件闭环（005 已落地，保留）

- `conversations(id, tenant_id, user_id, title, created_at, updated_at, archived)`
- `messages(id, conversation_id, tenant_id, user_id, role, kind, text, payload_json, task_id, created_at)`
- `event_dispositions(id, tenant_id, task_id, event_id, action, note, actor, user_id, created_at, updated_at)`；`UNIQUE(task_id,event_id)`
- `pack_overrides(tenant_id, pack, enabled_types, updated_at, updated_by)`；PK `(tenant_id, pack)`
- `report_appends(id, tenant_id, task_id, kind, title, payload_json, created_at, created_by)`

### 模型档案（007 已落地，保留）

- `model_profiles`：多档案、单默认；`api_key_enc` 只存密文；`vision_ok/tested_fingerprint` 控制 analyze 门禁。
- `model_configs`：旧表，仅迁移来源。
- `model_config_history`：密文历史版本，每作用域 10 份。
- `guest_tokens`：只存 SHA-256；一次性兑换。

## 3. 新增实体

### StorageObject

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| id | TEXT PK | `so_…` |
| tenant_id / user_id | TEXT | 归属；对象键前缀必须匹配 |
| task_id / video_id | TEXT | 可空；关联资源 |
| kind | TEXT | `original_video` / `annotated_video` / `frame` / `contact_sheet` / `report` / `events` / `package` / `run_log` / `other` |
| object_key | TEXT UNIQUE | `videos/...` 或 `tasks/...`；不含绝对路径 |
| size_bytes | INTEGER | 对象大小 |
| sha256 | TEXT | 内容哈希；迁移/恢复校验 |
| content_type | TEXT | MIME |
| created_at | TEXT | ISO-8601 |
| deleted_at | TEXT | 软删除；对象实际删除幂等 |

索引：`(tenant_id, task_id)`、`(tenant_id, video_id)`、`(object_key)`。

### IdempotencyKey

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| id | TEXT PK | `idem_…` |
| tenant_id / user_id | TEXT | 归属 |
| key | TEXT | 客户端 `Idempotency-Key` |
| request_hash | TEXT | 规范化请求的 SHA-256 |
| task_id | TEXT | 首次创建的任务 |
| created_at / expires_at | TEXT | 默认 24h |
| UNIQUE (tenant_id, user_id, key) | | 重放/冲突判定 |

### WorkerHeartbeat

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| id | TEXT PK | `worker_…` |
| kind | TEXT | `worker` / `gc` |
| started_at / heartbeat_at | TEXT | ISO-8601；ready 以 heartbeat_at 判断 |
| meta_json | TEXT | 并发数、版本等（不含凭证） |

索引：`(kind, heartbeat_at DESC)`。心跳超过 30s 视为 stale；ready 返回 503。

### SchemaMeta

| 字段 | 类型 | 说明 |
|---|---|---|
| version | INTEGER PK | 迁移版本 |
| applied_at | TEXT | 应用时间 |
| dialect | TEXT | `sqlite` / `postgresql` |
| note | TEXT | 迁移说明 |

## 4. 状态机

### Task

```text
queued ──claim──> running ──exit 0──> succeeded
   │                 │  ├─exit≠0────> failed
   │                 │  ├─cancel────> canceled
   │                 │  ├─timeout───> failed
   │                 │  └─lease expiry
   │                 │       ├─attempts < max → queued（重排）
   │                 │       └─attempts ≥ max → failed(lease_expired)
   └─cancel────────> canceled

terminal (succeeded/failed/canceled) ──delete──> deleted（墓碑，内容清理）
```

约束：
- 只有 `queued` 可被 worker 领取；领取必须原子（`FOR UPDATE SKIP LOCKED` 或 SQLite `BEGIN IMMEDIATE`）。
- `running` 必须有 `lease_owner + lease_until + heartbeat_at`；续租失败的任务不得写终态（fencing）。
- `delete` 仅允许终态；`queued/running` 返回 409 `task_active`。
- 取消：`queued` 立即 canceled；`running` 置 `cancel_requested=1`，worker 在阶段边界终止并置 canceled。

### Video

```text
active ──delete──> deleted
active ──task references──> active（可多任务）
```
删除后：列表/详情/媒体/产物引用一律 404；对象删除幂等；审计保留。

### ApiKey

```text
active ──revoke──> revoked
```
吊销后认证立即失败；失败尝试也写审计（不泄露 Key 是否存在）。

### StorageObject

```text
stored ──delete──> deleted
stored ──gc/orphan──> deleted
```
删除顺序：先删对象（幂等重试），再标 DB 墓碑；恢复时按清单校验对象存在性。

### IdempotencyKey

```text
active ──expires_at 到达──> expired（GC 删除）
```
重放同 `request_hash` 返回原任务；不同哈希 409。

### WorkerHeartbeat

```text
alive ──30s 无心跳──> stale
```
stale 不阻止新 worker 领取过期租约任务；ready 端点报告降级。

## 5. 关系与不变量

1. `Task.video_id` 必须属于同一 `tenant_id + user_id`；否则 404（不泄露存在性）。
2. `Task.user_id` 必须属于 `Task.tenant_id`；API Key 请求的 `user_id` 来自 Key 行。
3. `StorageObject.object_key` 必须以 `videos/<tenant>/<user>/` 或 `tasks/<tenant>/<user>/` 开头；跨租户键一律拒绝。
4. `ApiKey.key_hash` 唯一；同一完整 Key 不可能对应两行。
5. `ModelProfile` 每 `(scope, owner_id)` 至多一个 `is_default=1`（部分唯一索引）。
6. `EventDisposition` 每 `(task_id,event_id)` 一条当前结论；每次变更写审计。
7. `ReportAppend` 同内容幂等（按 `task_id + kind + title + payload` 判重）。
8. `PackOverride.enabled_types` 必须是该包已注册的事件类型；空/未知 400。
9. `LlmCall` 只追加；任务失败/重启也不能清零已发生用量。
10. `Audit` 只追加；租户不可修改/删除。

## 6. 索引（新增/保留）

| 表 | 索引 | 用途 |
|---|---|---|
| tasks | `(status, created_at)` | worker 领取 |
| tasks | `(tenant_id, user_id, created_at DESC)` | 列表 |
| tasks | `(lease_until)` | 过期租约扫描 |
| tasks | `(dedupe_hash, created_at)` | 指纹去重 |
| tasks | `(tenant_id, status)` | 租户并发计数 |
| videos | `(tenant_id, user_id, created_at DESC)` | 资料库 |
| api_keys | `(tenant_id, user_id)` | Key 列表/认证 |
| llm_calls | `(task_id, seq)` | 台账 |
| storage_objects | `(tenant_id, task_id)`、`(object_key)` | 媒体/GC |
| idempotency_keys | `(tenant_id,user_id,key)` UNIQUE | 幂等 |
| worker_heartbeats | `(kind, heartbeat_at DESC)` | ready |
| audit | `(ts DESC)` | 审计查询 |
| conversations | `(tenant_id,user_id,updated_at DESC)` | 会话 |
| messages | `(conversation_id,created_at)` | 展开 |
| event_dispositions | `(tenant_id,task_id)` | 事件页 |

## 7. 迁移映射（基线 → 本计划）

### 7.1 版本 1（当前基线）

- 现有 `SCHEMA` + `_migrate`：`tasks.model_profile_id`、`tasks.deleted_at`、旧 `model_configs` → `model_profiles`。
- SQLite 启动即执行；PG 由 `migrations.py` 执行等价 DDL。
- `schema_meta` 插入 `version=1, dialect=…, note='baseline'`。

### 7.2 版本 2（本计划）

| 变更 | SQLite | PostgreSQL |
|---|---|---|
| `tenants` 加法列 | `ALTER TABLE … ADD COLUMN` | 同 |
| `api_keys.rate_limit_per_min` | `ALTER TABLE … ADD COLUMN … DEFAULT 0` | 同 |
| `videos.storage_key/sha256` | 加法列；旧行 `storage_key=''`，迁移命令回填 | 同 |
| `tasks` 租约/幂等/overrun/存储列 | 加法列；旧行默认 0/空 | 同 |
| `storage_objects` | `CREATE TABLE IF NOT EXISTS` | 同 |
| `idempotency_keys` | `CREATE TABLE IF NOT EXISTS` | 同 |
| `worker_heartbeats` | `CREATE TABLE IF NOT EXISTS` | 同 |
| `schema_meta` | `CREATE TABLE IF NOT EXISTS` | 同 |
| `llm_calls` 自增 | `INTEGER PRIMARY KEY AUTOINCREMENT` | `BIGSERIAL PRIMARY KEY` |
| 布尔/整数 | `INTEGER` 0/1 | `INTEGER`（不用 BOOLEAN，减少方言分支） |

### 7.3 数据迁移

1. **视频**：`migrate-storage` 读 `videos.rel_path` → 校验文件存在 → 计算 sha256 → `put_object` 到 `videos/{tenant}/{user}/{video_id}/{name}` → 插入 `storage_objects` → 更新 `videos.storage_key/sha256`。旧 `rel_path` 保留到 `--purge-local`。
2. **任务产物**：扫描 `tasks.run_dir`，按白名单上传到 `tasks/{tenant}/{user}/{task_id}/...` → 写 `artifacts_manifest_json` + `storage_objects` → 更新 `storage_prefix`。
3. **模型配置**：沿用 007 的 `model_configs → model_profiles` 迁移；不复制明文。
4. **审计/会话/处置**：原样保留，不做跨租户合并。
5. **回滚**：迁移命令保留本地文件；对象写入是幂等；失败时 DB 不更新；可在验证前 `--dry-run`。

### 7.4 双后端差异

- 占位符：仓储层以 `?` 书写，PG 适配器统一转换为 `%s`；禁止在 SQL 字面量中使用 `?` 运算符。
- `INSERT OR REPLACE`：改为 `INSERT … ON CONFLICT (...) DO UPDATE`（SQLite 3.24+ 与 PG 均支持）。
- `AUTOINCREMENT`：仅 `llm_calls`；PG 用 `BIGSERIAL`。
- `PRAGMA`：仅 SQLite 连接初始化；PG 用 `SET`/连接参数。
- 事务：SQLite `BEGIN IMMEDIATE`；PG `SELECT ... FOR UPDATE SKIP LOCKED`。

## 8. 校验规则（落到 repo/service）

- 提交任务：视频归属、模式、场景包、严格度、模型门禁、配额、幂等/指纹、租户并发。
- 上传：文件名清洗、大小上限、扩展名不信任、ffprobe 实测、零字节拒绝、临时文件清理。
- 媒体：任务归属、视频未删、对象存在、签名 token（tenant/user/task/purpose/exp）校验。
- 删除：仅终态任务；视频删除不级联删除任务（保留审计/任务墓碑）或按策略处理；对象删除幂等。
- GC：只处理终态；dry-run 不写库；对象清单与 DB 双向核对。
- 审计：所有敏感动作写 `action/target/result/request_id`；不含密钥/完整 Key。
