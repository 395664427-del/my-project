# Implementation Plan: BS 平台后端与 API 网关（003 · M3 收口）

**Branch**: `003-platform-backend`（规格分支；当前 checkout 为 `main`） | **Date**: 2026-10-20 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/003-platform-backend/spec.md`，以及当前已落地的实现基线 [implementation.md](implementation.md)。

> **这是一份 brownfield 收口计划**：003 的代码已经存在且可运行，但对照 spec 仍有明确缺口（对象存储、docker compose、独立任务执行、API v1 冻结、幂等、用量、保留策略等）。本计划以**不破坏现有前端与既有端点语义**为前提（重复提交保护是唯一有意的行为收紧），补齐这些缺口，并把实现期已做出的取舍写回设计；它不是从零重写。
>
> **不在本计划范围**：002 Agent 运行时、004 检索索引、006 评测 harness、008 客户自带模型 URL/Key 的对外 API。它们各自有独立规格；本计划只为它们提供稳定的 `/api/v1`、对象存储与任务产物基础。

## Summary

**基线（已实现）**：FastAPI 网关、JWT 多用户、API Key 签发/吊销/审计、用户级内容隔离、SQLite（WAL）、本地文件系统媒体、进程内线程池 + 子进程执行引擎、任务取消/超时/重启恢复、场景包启停、对话式主控台、逐笔 token 台账、双语错误与报告。206 项测试通过，平台集成测试 26 项，平台文案缺翻 0。

**目标（本计划关闭）**：
1. **部署与存储符合宪法**：PostgreSQL 16 + S3 兼容对象存储 + 独立 worker + docker compose（API/worker/DB/MinIO/Caddy）。
2. **对外契约可冻结**：`/api/v1` 作为稳定对外面、`/api` 作为 web 别名；字段级 v1 冻结、弃用策略、OpenAPI 覆盖。
3. **提交与执行可重复**：`Idempotency-Key` + 服务端指纹去重；独立 worker 的原子领取、租约、心跳、崩溃恢复；租户级并发上限。
4. **产物可运营**：对象存储上传/下载/Range/删除/迁移；任务与产物 TTL；备份含 PG dump + `secret.key` + 对象清单。
5. **spec 已要求但未交付的能力**：媒体访问签名与时效、按 API Key 限流、用量查询、中英双版本报告产物、健康就绪探针。

**技术路线**：保留现有模块边界与仓储层；新增 `storage.py`（Local/S3 双后端）、`worker.py`（独立执行器）、`migrations.py`（双数据库迁移）、`retention.py`（TTL/GC）、`health.py`（live/ready）。所有 SQL 继续收拢在 `repo.py`；新增依赖只用于基础设施（`psycopg`、可选 `boto3`），不引入 Web 框架或前端构建。除“重复提交保护”（FR-021）这一有意的行为收紧外，现有 `/api` 端点语义保持不变。

## Technical Context

**Language/Version**: Python 3.11+（开发机实测 3.13；容器使用 3.12-slim）

**Primary Dependencies**: FastAPI、uvicorn、PyJWT、cryptography、python-multipart；新增 `psycopg[binary]>=3.1`（PostgreSQL）、可选 `boto3>=1.34`（S3 兼容对象存储，`panoptes[storage]`）。前端保持零构建。

**Storage**:
- **关系库**：PostgreSQL 16（compose/生产）；SQLite（WAL）仅用于本地开发与测试。`repo.py` 的 SQL 通过方言适配层兼容两者。
- **对象存储**：S3 兼容 API（compose 用 MinIO；生产可用 AWS S3 / 火山 TOS 等）；`LocalStorage` 仅用于开发/单测。
- **凭证**：平台/DB/对象存储凭证只经环境变量注入；用户模型 Key 按 007 的 Fernet 方案加密入库；媒体签名密钥 `var/media.key` 与会话密钥 `var/jwt.key`、凭证密钥 `var/secret.key` 三者分离。

**Testing**: pytest（`unit` / `integration` / 新增 `contract` / `integration_s3` 标记）；现有 206 项测试必须继续通过；新增 PostgreSQL 与 MinIO 的集成测试（可用 compose profile 启停）。

**Target Platform**: Linux 容器（单节点）；macOS 本地开发；浏览器零构建静态站点。

**Project Type**: Web service（FastAPI + 静态前端）。

**Performance Goals**:
- SC-002：60s 种子视频“上传 → 任务 → 三类产物可取回”端到端 ≤15 min/条；启用提速默认项时中位数目标 ≤6 min/条；P1 阶段 ≤3 min。
- 元数据 API（任务列表/详情/进度）p95 <300 ms（不含引擎执行）。
- 媒体首字节 <1 s（本地/同机房对象存储）；Range 206 正确。

**Constraints**:
- 单节点、个位数并发任务；不做集群/HA；限流默认进程内，配置 `PANOPTES_REDIS_URL` 后多副本共享（compose 默认启用）。
- 单文件上限 512 MB；无分片上传；>300s 长视频分段仍不在 003。
- JWT 有效期 72 h，无刷新令牌；SSO/OIDC 不在 M3。
- 无邮件/邀请/密码找回、无 webhook/SSE、无 PDF、无计费结算。
- 向量索引属 004；003 只保证产物与元数据可被索引消费。
- 002 未实现：平台不得把确定性管线宣称为 agent 调度。

**Scale/Scope**: 2–10 个租户、≤50 个用户、4 个并发任务、5 段种子视频；单租户默认最多 2 个运行中任务。

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| 原则 | 判定 | 依据 / 本计划如何满足 |
|---|---|---|
| I 证据链优先 | **PASS** | 平台不产出事件结论，只传输/展示引擎产物；`reportable` 与三元组由 001 保证。平台拒绝把无三元组事件写入报告正文（FR-025），报告页只渲染已有证据。 |
| II 免费信号先行 | **PASS** | 平台不调用 L0/L4；任务以子进程执行引擎，L0 先行由 001 保证；平台不提供绕过阶段顺序的入口。 |
| III 通用模型优先 | **PASS** | 平台只做 OpenAI 兼容路由与快/强档位选择；不引入任何视频专有模型。 |
| IV 双语完备 | **PASS（需补一项）** | 平台文案/错误/审计缺翻为 0；新增 v1 错误码、健康说明、媒体 token 错误同批补齐中英。报告目前每任务只产一份语言版本——本计划增加 `report.zh.*` / `report.en.*` 双版本（001 的加法改动）。 |
| V 诚实降级 | **PASS** | 任务任何异常落明确终态；租约过期不得留在“运行中”；失败原因可读；失败/解析失败不得显示为“未检出”。平台不推断引擎阶段。 |
| VI 对照组与回归 | **PASS（003 范围）** | 003 不修改提示词/管线参数；系统默认模型变更仍受 006 回归门约束。用户自选模型在任务与报告中带模型身份，不宣称“已验证性能”；真实种子回归由 006 提供。 |
| VII 场景包边界 | **PASS** | 平台不内联领域词；事件类型/严重度/指引来自场景包；`pack_overrides` 只传启用类型，不写领域逻辑。 |
| VIII 凭证与密钥纪律 | **PASS（有界例外）** | 用户/系统模型 Key 按 007 加密入库、只回掩码、错误脱敏；DB/对象存储凭证只经环境变量；新增媒体签名密钥独立。003 不新增任何“明文持久化凭证”路径。 |
| 技术栈与部署（不可替换） | **PASS（计划内关闭）** | 基线是 SQLite + 本地文件系统；本计划将 compose 栈切到 PostgreSQL + S3 兼容对象存储 + 独立 worker。SQLite/LocalStorage 只保留为开发/测试后端。向量索引由 004 提供，003 只保证产物可索引。 |
| 产品红线 | **PASS** | 报告由 001 渲染；平台不添加责任认定；导出/分享内容与报告同源。 |

**Gate result**: PASS with Complexity Tracking。基线当前的 SQLite/本地 FS/无 compose 是**已登记的技术债**；在本计划的 Phase C/D 完成前，不得宣称 M3 达标。

## Project Structure

### Documentation (this feature)

```text
specs/003-platform-backend/
├── spec.md                  # 需求（含待回写的澄清项）
├── plan.md                  # 本文件
├── research.md              # Phase 0：关键技术决策与被否决方案
├── data-model.md            # Phase 1：实体、状态机、迁移映射
├── quickstart.md            # Phase 1：本地/容器验收步骤
├── implementation.md        # 当前实现基线（保留为历史记录）
└── contracts/
    ├── api.md               # 现有接口真值（保留；web 与 /api 别名继续以此为准）
    ├── api-v1.md            # 新增：v1 冻结、版本化、幂等、进度、用量、媒体 token
    ├── storage.md           # 新增：对象键布局、生命周期、Range、迁移
    └── deployment.md        # 新增：compose 服务、环境变量、健康、备份/恢复
```

### Source Code (repository root)

```text
src/panoptes/
├── platform/
│   ├── app.py               # 路由；新增 /api/v1 别名、进度、用量、媒体 token、health
│   ├── config.py            # 新增 DB/存储/限流/并发/保留配置
│   ├── db.py                # 方言适配入口；SQLite 保留
│   ├── migrations.py        # 新增：双数据库版本化迁移
│   ├── repo.py              # 所有 SQL；新增租约/幂等/存储对象/用量查询
│   ├── storage.py           # 新增：StorageBackend / LocalStorage / S3Storage
│   ├── worker.py            # 新增：独立 worker、原子领取、租约、心跳
│   ├── tasks.py             # 保留子进程执行；拆出可被 worker 复用的执行核心
│   ├── retention.py         # 新增：TTL/GC/对象清理（支持 dry-run）
│   ├── health.py            # 新增：live/ready 检查
│   ├── media.py             # 扩展：本地/对象存储统一 Range；签名 token 校验
│   ├── artifacts.py         # 扩展：双语言报告、对象清单
│   ├── secrets.py           # 保留；新增媒体签名密钥读取（独立文件）
│   ├── security.py          # 保留；媒体 token 签名/验签
│   ├── messages.py          # 新增错误码双语
│   └── __main__.py          # 新增 worker / gc / migrate-storage / backup 子命令
├── pipeline/p6_report.py    # 001 加法改动：同时产出 zh/en 两份报告
└── ...

deploy/
├── Dockerfile
├── compose.yaml
├── Caddyfile
└── .env.example

tests/
├── contract/                # 新增：v1 形状、OpenAPI、幂等、错误码
├── integration/             # 现有 + PG/MinIO/compose 场景
└── unit/                    # 现有 + 存储/租约/保留/限流

scripts/
└── check-secrets.sh         # 新增：密钥字面量扫描（供 CI/本地）
```

**Structure Decision**: 单 Python 包 + 零构建静态前端；平台内部按“网关 / 仓储 / 执行 / 存储 / 运维”分模块。不引入第二个后端服务或前端构建链。

## Phase 0: Outline & Research

所有 spec 中的 `[NEEDS CLARIFICATION]` 均在 [research.md](research.md) 中以 Decision / Rationale / Alternatives 形式收敛。关键决策摘要：

1. **关系库**：compose 用 PostgreSQL 16；SQLite 仅开发/测试。理由：FR-044 要求独立关系库服务；API 与 worker 分进程后，SQLite 共享卷的锁与恢复不可靠。
2. **对象存储**：S3 兼容（MinIO compose；S3/OSS 生产）；`LocalStorage` 仅开发/测试。媒体**不走预签名 URL**，走平台受权代理 + 短时签名 token，保证租户绑定与即时失效。
3. **任务执行**：独立 `worker` 进程；PG `FOR UPDATE SKIP LOCKED` 原子领取；租约 + 心跳 + fencing；开发模式保留进程内 worker。
4. **API 版本**：`/api/v1` 为稳定对外面，`/api` 为 web 别名；只做加法；破坏性变更走 `/api/v2` 并保留至少 6 个月重叠。
5. **幂等**：`Idempotency-Key` 优先；无 Key 时用请求指纹在 10 分钟窗口内去重；返回已有任务并标记 `replayed`。
6. **配额与并发**：租户调用额度仍在提交时闸门；运行中超额**不中止**，记 `quota_overrun` 并在报告/台账可见；单租户默认 2 个运行中任务，超出排队。
7. **保留**：默认**不自动清理**（`retention_days=0`，保持现有行为）；运维可为租户设置正数天数（示例 30）。源视频默认保留至用户删除，审计默认长期保留；GC 支持 dry-run，先删对象再删墓碑内容。
8. **TLS**：compose 提供可选 Caddy profile；默认本机 HTTP；生产可放在既有反代后。
9. **双版本报告**：001 P6 在同一 `Report` 上渲染 zh/en 两份，平台产物白名单与 v1 契约同时暴露；不重跑分析。
10. **不做**：SSO/OIDC、邮件/密码找回、webhook/SSE、计费、PDF、向量索引、长视频分段、客户自带模型 Key（008）。

## Phase 1: Design & Contracts

**Prerequisites**: research.md complete.

1. **数据模型** → [data-model.md](data-model.md)：现有 12 张表 + 新增 `storage_objects`、`idempotency_keys`、`worker_heartbeats`、`schema_meta`；`tasks`/`videos`/`tenants`/`api_keys` 的加法列；任务/视频/对象/Key 状态机；租户/用户过滤与迁移映射。
2. **接口契约** → [contracts/api-v1.md](contracts/api-v1.md)、[contracts/storage.md](contracts/storage.md)、[contracts/deployment.md](contracts/deployment.md)。现有 [contracts/api.md](contracts/api.md) 继续作为 web/`/api` 的完整端点真值；`api-v1.md` 只增加版本化、幂等、进度、用量、媒体 token 与冻结规则，不复制全部端点。
3. **验收指南** → [quickstart.md](quickstart.md)：本地零依赖、compose 一键栈、跨租户/幂等/Range/重启/TTL/密钥扫描的可执行步骤。

**Post-design Constitution re-check**: 同表 PASS；技术栈项在 Phase C/D 交付前保持“计划内关闭”，不作为已完成声明。

## Implementation Phases（供 `$speckit-tasks` 拆分）

### Phase A — 契约与正确性（P1，可先做）

- A1. 落地 `/api/v1` 别名（路径重写中间件）+ `X-Panoptes-Api-Version: 1`；OpenAPI 暴露 `/api` 与 `/api/v1` 两个 server。
- A2. 字段级 v1 冻结：任务摘要/详情、事件、错误、进度、产物清单的 JSON Schema 与契约测试。
- A3. `Idempotency-Key` + 请求指纹去重；`idempotency_keys` 表；重放/冲突语义。
- A4. 按 API Key + 租户双桶限流；`api_keys.rate_limit_per_min`；429 + `Retry-After`。
- A5. 紧凑进度 `GET /api/v1/tasks/{id}/progress`（不编造 ETA；运行中带 `Retry-After`）。
- A6. 用量 `GET /api/v1/usage`：任务数、视频秒数、调用、token、失败数、时延；以 `llm_calls` + 任务/视频表为准。
- A7. 媒体签名 token：`POST /api/v1/tasks/{id}/media-token`；短时、绑定 tenant/user/task；独立 `var/media.key`。
- A8. 双版本报告：001 P6 写 `report.zh.md/html` 与 `report.en.md/html`；平台白名单、详情与导出同步。

### Phase B — 对象存储与媒体（P1）

- B1. `StorageBackend` 协议 + `LocalStorage`（开发/测试）。
- B2. `S3Storage`（boto3，S3 兼容；MinIO 集成测试；启动时 ensure bucket，失败明确报错）。
- B3. 上传链路：临时文件 → ffprobe 体检 → 对象存储 `put` → DB 提交；DB 失败时尽力删除对象。
- B4. 产物同步：任务结束后把 `run_dir` 白名单产物上传对象存储，写 `storage_objects` 清单；本地 scratch 可配置保留/清理。
- B5. 媒体代理统一 Range：原始视频、标注视频、contact sheet、证据帧；206/416；对象存储 `GetObject(Range=...)`。
- B6. 删除与 GC：删除任务/视频时对象与 DB 行同步失效；orphan 对象清理（dry-run + 实删）。
- B7. 迁移命令 `platform migrate-storage`：`var/uploads` / `var/tasks` → 对象键；sha256 校验；幂等；`--purge-local` 仅在验证后。

### Phase C — 数据库与执行器（P1）

- C1. `migrations.py` + `schema_meta`：SQLite/PG 双后端版本化迁移；现有 `_migrate` 收敛为一次基线。
- C2. `repo.py` 方言适配：保留 `?` 书写、PG 侧统一转换；处理 `INSERT OR REPLACE`；把 `app.py` 中剩余的直连 SQL 收拢到 `repo.py`；双后端跑仓储测试子集。
- C3. `worker.py`：原子领取、租约（默认 60s）、心跳（10s）、fencing（`lease_owner`）；取消/超时沿用现有语义。
- C4. 租户级并发：`tenants.max_running_tasks`（默认 2）；超出排队；`queue_position` 可见。
- C5. 重启恢复：租约过期的 `running` 任务按 `attempts` 重排或置 `failed(lease_expired)`；绝不幽灵运行。
- C6. 配额用量：以 `llm_calls` 对账 `tenants.calls_used`；运行中超额记 `quota_overrun`，不中止。
- C7. 开发模式：`PANOPTES_EMBEDDED_WORKER=1` 时保留进程内线程池；compose 设 0 并单独跑 worker。

### Phase D — 编排与运维（P1/P2）

- D1. `deploy/Dockerfile`：Python 3.12-slim + ffmpeg/libgl + `postgresql-client`（`pg_dump`/`psql`）+ `procps`（`pgrep`）；非 root；`pip install .[storage,agent]`。
- D2. `deploy/compose.yaml`：api、worker、postgres、minio、可选 caddy；healthcheck、依赖顺序、持久卷。
- D3. `deploy/.env.example`：全部环境变量占位；不含任何真实凭证；compose 不把密钥写进镜像。
- D4. 健康：`/api/health/live`、`/api/health/ready`（DB + 对象存储 + worker 心跳）；`doctor` 同步检查。
- D5. 备份：`platform backup` 支持 SQLite（现有）与 PG（`pg_dump`）+ `secret.key` + 对象清单 + manifest；恢复文档。
- D6. TLS：Caddy 可选 profile；`PANOPTES_DOMAIN` 设置时自动 HTTPS，否则本机 HTTP。
- D7. 保留：`tenants.retention_days`（默认 0 = 保留；示例 30）+ `platform gc`；每日 compose 维护任务或外部 cron。

### Phase E — 验证与 CI（P1）

- E1. 契约测试：v1 形状、OpenAPI 覆盖、错误码、幂等重放/冲突、进度/用量/媒体 token。
- E2. 隔离测试：两租户 × 两用户 × 两把 Key 交叉访问全部 404；列表不泄漏。
- E3. 存储测试：Local + MinIO；Range 206/416；跨租户拒绝；删除即失效；迁移 dry-run/校验。
- E4. 执行器测试：原子领取、租约过期、心跳、取消、超时、并发上限、重启恢复。
- E5. 保留测试：过期任务清理、源视频保留、审计保留、dry-run 不改数据。
- E6. compose 冒烟连续 3 次；密钥扫描 0 命中；双语缺翻 0。
- E7. CI：`.github/workflows/quality.yml` 跑单元/集成/契约 + 可选 PG/MinIO service；不跑真实模型（成本）。
- E8. 性能：用 `scan` 做零 token 冒烟；`analyze` 的 SC-002 在费用确认后手动跑 5 段种子集。

### Phase F — 文档与状态（收尾）

- F1. 更新 `implementation.md` 的“未做”清单与验收命令。
- F2. 更新 `specs/README.md` 的 003 状态；把 research 的澄清结论回写 `spec.md`。
- F3. 生成 `tasks.md`（`$speckit-tasks`），再跑 `$speckit-analyze`。

## Cross-Spec Changes（加法、保持兼容）

| 规格 | 改动 | 兼容性 |
|---|---|---|
| 001 | P6 同时写 `report.zh.md/html` 与 `report.en.md/html`；保留 `report.md/html` 为请求语言版本 | 纯加法；现有消费方继续读 `report.md` |
| 005 | 消费 `/api/v1`、紧凑进度、媒体 token、双语言报告；报告页可切换语言 | 现有 `/api` 与页面不破坏 |
| 004 | 索引消费 `storage_objects` / 任务产物；不直接读平台本地路径 | 003 只提供键与清单 |
| 006 | 评测消费 `run_log.json` / `llm_calls.jsonl`；对象存储保留这些产物 | 产物名不变 |
| 007 | 用户级隔离继续优先于 003 spec 的“租户级”措辞；003 文档回写 | 行为不变，仅措辞 |
| 008 | 外部 API 复用 `/api/v1`、幂等、进度、媒体 token；客户模型 Key 的临时凭证由 008 另做 | 003 不实现请求级模型 Key |

## Risks & Mitigations

| 风险 | 影响 | 缓解 |
|---|---|---|
| 本地文件 → 对象存储迁移丢数据/重复 | 产物不可读 | sha256 校验、幂等键、dry-run、保留本地副本直到验证、可回滚 |
| PG 方言与 SQLite 行为差异 | 任务/隔离回归 | 仓储 SQL 单点；双后端测试子集；`INSERT OR REPLACE` 改为标准 `ON CONFLICT` |
| worker 租约竞争/双跑 | 重复计费、产物串台 | 原子领取 + `lease_owner` fencing + 心跳；过期重排有 attempts 上限 |
| 对象存储 Range/首字节慢 | 播放器卡顿 | 代理流式 chunk；同机房 MinIO；首字节指标；超时可重试 |
| compose 复杂度导致“一键起栈”失败 | SC-003 不达标 | healthcheck + depends_on condition；冒烟脚本连续 3 次；失败给出可读日志 |
| 密钥进入镜像/日志/产物 | 宪法 VIII 事故 | 环境变量注入；`.env` 不入库；`redact()`；密钥扫描 CI；S3 凭证不回显 |
| 范围蔓延到 008/004/006 | 003 长期不闭环 | 明确 out of scope；v1 只做稳定面，不实现客户模型 Key/检索/评测 |
| 真实模型回归费用 | SC-002 无法自动验证 | scan 零 token 冒烟进 CI；analyze 手动、费用确认后跑 |

## Complexity Tracking

| 违反/复杂度 | 为什么需要 | 更简方案为何被否决 |
|---|---|---|
| PostgreSQL + SQLite 双后端 | compose 要求独立关系库；API/worker 分进程 | 仅 SQLite：共享卷 + 多进程 WAL 在容器/重启场景不可靠；无法满足 FR-044 的“关系库”组件 |
| S3 + Local 双存储后端 | FR-036 要求对象存储；开发/测试不能依赖 MinIO | 仅本地 FS：违反宪法技术栈与 FR-036/044；预签名 URL 无法满足租户绑定与即时失效 |
| 独立 worker 进程 | FR-044 要求任务执行组件；重启/并发/租约需要 | 仅进程内线程池：无法在 compose 中独立伸缩；崩溃恢复只能“全部置失败” |
| Caddy 反向代理 | FR-047 HTTPS 交付；SC-003 一键栈 | 仅外部反代：干净机器无法一键起栈；Caddy 作为可选 profile，不强制本地使用 |
| 用户模型 Key 加密入库 | 007 的跨重启硬需求；否则每次重启都要重填 | 仅环境变量：无法多用户各自保存；明文入库：违反 VIII |
| 媒体签名密钥独立 | 媒体 URL 需要短时授权，且不能与会话/凭证密钥耦合 | 复用 JWT 密钥：轮换会话密钥会同时使媒体链接失效/扩大泄露面 |
| 003 不做向量索引 | 004 的职责；M3 范围明确排除检索 | 在 003 内建索引：重复 004 规格，且没有检索 API 可验收 |

## Acceptance Mapping（SC-001…SC-014）

| SC | 验证方式 |
|---|---|
| SC-001 两租户隔离 | `tests/integration/test_platform_api.py` 扩展为两租户 × 两用户 × 两 Key 全资源交叉 404；compose 冒烟同用例 |
| SC-002 上传→任务→产物 ≤15 min | `scan` 零 token 冒烟进 CI；`analyze` 5 段种子集手动跑（费用确认），记录时延 |
| SC-003 干净机器一键起栈 ×3 | `deploy/compose.yaml` + `web/tools/smoke_platform.py` 连续 3 次；`/api/health/ready` 全绿 |
| SC-004 双语完备 | `messages.py` 缺翻断言 + 前端 `smoke.py` 枚举 + 报告 zh/en 逐字段对比 |
| SC-005 语言协商 | 现有 `test_language_negotiation` 扩展 `?lang=` / `Accept-Language` / 用户/租户/默认/不支持语种 |
| SC-006 鉴权与防越权 | 未认证/过期/吊销/跨租户/伪造 id 用例；媒体 token 过期/跨租户/篡改用例 |
| SC-007 配额与限流 | 配额耗尽零调用；按 Key/租户 429 + `Retry-After`；`llm_calls` 增量断言 |
| SC-008 审计可还原 | Key 生命周期、提交、配额拒绝、管理面访问的审计字段断言 |
| SC-009 诚实降级留痕 | 引擎降级用例透传；平台失败/取消/租约过期均带可读原因，不显示“未检出” |
| SC-010 产品红线 | 报告措辞测试 + 导出内容抽查；不出现责任认定 |
| SC-011 密钥纪律 | `scripts/check-secrets.sh` 扫描仓库/镜像/日志/产物；0 命中 |
| SC-012 队列健壮性 | 10 并发任务全部终态；worker 重启/租约过期无幽灵运行；队列位置可见 |
| SC-013 媒体受权 | 未认证/跨租户/过期/直连对象存储 100% 拒绝；Range 206/416 |
| SC-014 OpenAPI 一致性 | 契约测试枚举路由，断言 `/api` 与 `/api/v1` 覆盖、错误码与示例可跑通 |

## Out of Scope（明确不做）

- 002 Agent 运行时 / openjiuwen 装配；平台继续只调用确定性管线。
- 004 检索索引、语义检索、误报记忆降权。
- 006 评测 harness、新场景包、GT 对比表。
- 008 客户自带模型 URL/Key、临时凭证 TTL、webhook/SSE；**SSRF 端点校验已提前收回 003**（云部署安全门，见 implementation.md 2026-10-20 加固）。
- SSO/OIDC、邮件邀请、密码找回、计费/结算/发票、PDF、长视频分段、对象存储冷归档。
- 多 API 副本的共享限流（原计划单节点不做；2026-10-20 已补可选 Redis 共享桶，compose 默认启用）。

## Completion Criteria

1. `tasks.md` 生成并通过 `$speckit-analyze`（无 CRITICAL）。
2. Phase A–E 全部任务完成；现有 206 项测试 + 新增契约/存储/执行器/隔离测试通过。
3. `docker compose -f deploy/compose.yaml up -d --build` 在干净环境连续 3 次通过冒烟。
4. SC-001…SC-014 的验证记录齐全；真实模型 SC-002 在费用确认后补跑。
5. `implementation.md`、`specs/README.md`、`spec.md` 的澄清项与状态更新完毕；不再出现“已实现但规格说没有”的漂移。
