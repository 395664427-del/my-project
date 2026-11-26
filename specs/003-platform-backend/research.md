# Phase 0 Research：003 平台后端收口

**Feature**: 003-platform-backend | **Date**: 2026-10-20 | **Plan**: [plan.md](plan.md)

本文件收敛 spec 中全部 `[NEEDS CLARIFICATION]`，并记录实现期已经做出、但尚未写回规格的取舍。格式固定为 **Decision / Rationale / Alternatives considered**；每项决策都对应 plan.md 的 Phase 或契约，不引入“以后再说”的空白。

---

## R1. 关系库：PostgreSQL（compose） + SQLite（开发/测试）

**Decision**: compose 栈使用 PostgreSQL 16；本地开发与 pytest 默认 SQLite（WAL）。`repo.py` 继续是唯一 SQL 出口，新增方言适配层；生产/容器路径不再使用 SQLite。

**Rationale**: FR-044 要求 compose 含独立“关系库”服务；API 与 worker 分进程后，SQLite 文件放在共享卷上会引入跨容器锁、WAL 恢复与备份不一致的问题。PostgreSQL 还提供 `FOR UPDATE SKIP LOCKED`，是 worker 原子领取任务的基础。SQLite 保留是为了让本地测试零依赖、快。

**Alternatives considered**:
- 仅 SQLite：部署最简单，但不满足“关系库服务”的 compose 形态，且多进程/重启恢复不可靠。
- 仅 PostgreSQL：本地测试需要额外服务，拖慢开发；对当前 206 项测试不友好。
- SQLAlchemy/Alembic：能统一方言，但要重写全部仓储 SQL；当前 SQL 已收拢，轻量适配更小。

---

## R2. 对象存储：S3 兼容（MinIO/S3/OSS） + LocalStorage（开发/测试）

**Decision**: 定义 `StorageBackend` 协议；`S3Storage` 用 boto3 访问 S3 兼容端点（compose 用 MinIO，生产可换 AWS S3/火山 TOS）；`LocalStorage` 映射到 `var/objects/`，仅开发/单测。对象桶默认私有，启动时 `ensure_bucket`，失败即 ready 不就绪。

**Rationale**: FR-036 明确要求对象存储且无公共访问路径。S3 兼容 API 是事实标准，MinIO 让 compose 在干净机器上可一键起栈；LocalStorage 让现有测试与离线开发不必起 MinIO。

**Alternatives considered**:
- 仅本地文件系统：实现最省事，但直接违反 FR-036 与宪法技术栈。
- 预签名 URL 直出对象存储：实现简单，但 URL 是 bearer capability，无法满足 FR-037 的“绑定租户、不可跨租户复用、即时失效”；见 R3。
- 直接依赖某云 SDK（OSS/TOS）：锁定供应商；S3 兼容层可替换。

---

## R3. 媒体访问：平台受权代理 + 短时签名 token，不用预签名 URL

**Decision**: 对象桶不公开。媒体 URL 统一走 `/api/media/...`：浏览器用会话 Cookie；外部/无 Cookie 场景用 `POST /api/v1/tasks/{id}/media-token` 换取短时签名 URL（默认 10 分钟）。签名绑定 `tenant_id + user_id + task_id + purpose(original|annotated|frame|contact_sheet) + exp`，用独立的 `var/media.key` HMAC-SHA256。每次请求仍校验任务/视频归属；过期、跨租户、篡改一律 404/403 不可区分。

**Rationale**: FR-037 要求“地址有时效、绑定租户、不可跨租户复用”。平台代理可以在每次请求做归属检查，并在删除后立即失效；预签名 URL 在有效期内无法撤销，也无法绑定“谁”在用。独立密钥避免轮换会话密钥把媒体链接一起作废。

**Alternatives considered**:
- 预签名 S3 URL：少一次代理，但无法撤销/租户绑定；否决。
- 复用 JWT 密钥签名媒体 token：少一个密钥文件，但会话密钥轮换会同时影响媒体，且扩大泄露面；否决。
- 只靠 Cookie：外部 API 与 `<video>` 元素不方便；保留 Cookie 作为 web 路径，token 作为可选路径。

---

## R4. 任务执行：独立 worker + 原子领取 + 租约/心跳

**Decision**: compose 中 `worker` 是独立进程（`python -m panoptes.platform worker`）。用 PG `SELECT ... FOR UPDATE SKIP LOCKED` 原子领取 `queued` 任务；领取时写 `lease_owner`、`lease_until`（默认 60s）、`heartbeat_at`，执行中每 10s 续租。取消/超时沿用现有子进程语义。开发模式 `PANOPTES_EMBEDDED_WORKER=1` 保留进程内线程池。

**Rationale**: FR-044 要求“任务执行”作为 compose 组件；FR-022 要求重启后不出现幽灵运行。租约让 worker 崩溃后任务可被重排或明确失败，而不是永久 `running`。fencing（`lease_owner`）防止旧 worker 在租约过期后继续写终态。

**Alternatives considered**:
- 保留进程内 ThreadPoolExecutor：改动最小，但无法独立伸缩/重启，且 compose 里没有“任务执行”服务。
- 外部队列（Redis/RQ/Celery）：引入新中间件；当前规模不值得，DB 队列足够。
- 无租约、启动时把 running 全部置失败：现状；可用但会牺牲可恢复性，且多 worker 会重复领取。

---

## R5. 幂等与重复提交（FR-021）

**Decision**: `POST /api/tasks` 与对话创建任务的入口支持可选 `Idempotency-Key`。有 Key：按 `(tenant_id,user_id,key)` 存请求哈希，重放同哈希返回原任务（200，`Idempotency-Replayed: true`），哈希不同返回 409 `idempotency_conflict`。无 Key：按 `(tenant_id,user_id,video_id,mode,concern,pack,strictness,lang,model_profile_id)` 计算 `dedupe_hash`；10 分钟窗口内已有 `queued/running/succeeded` 任务则返回它并标记 `deduplicated: true`。记录 24h 后清理。

**Rationale**: 浏览器双点/网络重试不应产生两份计费任务；仅靠前端禁用按钮不可靠。Key 是集成方标准做法，指纹兜底覆盖现有 web 客户端（它不发 Key）。

**Alternatives considered**:
- 只做客户端 Key：web 端不发，双点仍会重复；否决。
- 只做服务端指纹：集成方无法表达“这是同一次请求”的意图，也无法在参数变化时区分；保留两者。
- 永久去重：会阻止用户有意重跑；用 10 分钟窗口 + 显式 `rerun`。

---

## R6. 配额与用量（FR-006/FR-008）

**Decision**: 配额仍是租户级 `call_quota`（模型调用次数，0=不限），提交时闸门；运行中超额**不中止**，任务继续跑完，记 `quota_overrun=1` 并写审计，报告/台账展示实际用量。新增 `GET /api/v1/usage` 按时间范围返回任务数、视频秒数、调用数、输入/输出 token、失败任务数、平均时延；以 `llm_calls` 逐笔台账为准，`tenants.calls_used` 作为快速计数器并对账。

**Rationale**: 现有实现只汇总任务产物预算，且没有用量查询端点；007 已落 `llm_calls`，应成为唯一事实源。运行中不中止是现有取舍：避免“花了一半还没结论”，超额在提交侧挡住，事后可见。

**Alternatives considered**:
- 运行中强制中止：配额更严格，但会产生半成品和用户困惑；spec 未强制。
- 只保留 `tenants.calls_used` 计数器：无法按时间/任务下钻；否决。
- 按 token 配额：更贴近成本，但现有产品口径是调用次数；先保留调用次数，token 只计量。

---

## R7. 上传限制与长视频（FR-013）

**Decision**: 单文件上限 512 MB（`PANOPTES_MAX_UPLOAD_MB` 可调）；无分片上传；上传先落临时文件，ffprobe 解码实测通过后才登记资产。>300s 视频接受但不承诺时延，并在 UI/任务说明中明确“分段分析与时间线合并未实现”；不静默截断。上传失败/中断的临时文件清理。

**Rationale**: 与 001 的 M1 边界一致；平台不能假装支持长视频分段。接受但不保证比拒绝更符合试点场景（用户可能上传 5–10 分钟监控），但必须如实告知。

**Alternatives considered**:
- 直接拒绝 >300s：实现简单，但会让真实监控素材无法入库；spec 允许“接受但不保证时延”。
- 立即实现分段：属于 001/后续里程碑，超出 003。
- 分片上传：需要前端/协议改造；512 MB 单文件对试点够用。

---

## R8. 进度获取：轮询 + 紧凑进度端点（FR-018）

**Decision**: M3 只做轮询。新增 `GET /api/v1/tasks/{id}/progress` 返回 `{task_id,status,stage,stages,percent,queue_position,updated_at,note,eta:null}`；运行中响应带 `Retry-After: 2`。不提供伪造 ETA。SSE/webhook 留给 008/后续。

**Rationale**: spec 明确“轮询为默认，推送另行评估”；现有前端已按 JSONL 轮询。紧凑端点让外部集成方不必拉整个任务详情，也为 008 的进度展示打基础。

**Alternatives considered**:
- SSE：实时性好，但需要长连接、代理超时与前端改造；M3 不做。
- Webhook：需要回调地址、签名、重试与 SSRF 防护；属于 008。
- 只在任务详情里给进度：现状；对外集成方要拉大对象，效率低。

---

## R9. 单租户并发与运行中配额（FR-023）

**Decision**: `tenants.max_running_tasks` 默认 2（可配）；超出时任务保持 `queued`，`queue_position` 可见，不拒绝提交。运行中配额耗尽不中止（见 R6）。全局 worker 并发由 `PANOPTES_TASK_CONCURRENCY` 控制。

**Rationale**: 排队比拒绝更可预期；单租户上限防止一个租户占满所有执行位。默认 2 适合单节点试点；可通过租户配置调整。

**Alternatives considered**:
- 只做全局并发：现状；大租户会饿死小租户。
- 超限直接 429：用户会丢失提交意图；排队更好。
- 运行中中止：见 R6。

---

## R10. 保留与删除（FR-039）

**Decision**: 默认**不自动清理**（`retention_days=0`），避免上线即删除历史；运维可为租户设置正数天数（示例 30）。GC 只处理终态任务：软删任务、删对象、清进度/运行目录/台账/处置/报告追加；源视频默认保留至用户删除（`video_retention_days=0`），审计默认长期保留。`platform gc --dry-run` 先报告将删内容，再实删。删除后所有读接口/媒体/导出 404。

**Rationale**: 保留策略是业务决策；默认 0 最安全，且不改变现有行为。spec 要求“策略可规定”，不是要求默认 30 天。dry-run 让运维在真实删除前核对。

**Alternatives considered**:
- 默认 30 天：磁盘友好，但可能删除用户仍在用的历史；不适合作为默认。
- 立即硬删：不可恢复、审计断链；否决。
- 只删 DB 不删对象：会留下孤儿对象与“已删但地址仍可用”的风险；否决。

---

## R11. 认证：本地账号 + 72h JWT；SSO/OIDC 不在 M3（FR-001）

**Decision**: 保留账号 + 口令（scrypt）与 72h JWT（`PANOPTES_TOKEN_TTL_HOURS` 可调）；无刷新令牌，过期重新登录；改密/停用通过 `token_epoch` 立即失效。SSO/OIDC 明确不在 M3，UI 禁用按钮并说明。

**Rationale**: spec 的澄清项允许本地账号；试点不需要组织级 SSO。无刷新令牌减少令牌轮换与撤销面，72h 对演示/试点够用。

**Alternatives considered**:
- 加刷新令牌：体验更好，但需要轮换/撤销/重放防护；M3 不做。
- 立即接 OIDC：需要 IdP、回调、账号映射；超出范围。
- 更短 TTL：安全更好，但演示中频繁重登；72h 是现有默认。

---

## R12. 开户与角色（FR-003）

**Decision**: 保留自助注册：无邀请码 → 新建租户（注册人为 `tenant_admin`）；有邀请码（租户 id）→ 加入为 `member`。角色三种：`platform_admin` / `tenant_admin` / `member`。不发送邮件，注册只要求用户名 + 口令。

**Rationale**: 试点/演示无需人工开户；邀请码复用租户 id，避免额外管理面。与 007 的注册简化一致。

**Alternatives considered**:
- 仅管理员开户：更可控，但演示摩擦大；现有实现已自助。
- 邮件邀请：需要邮件服务；M3 不做。
- 更多角色/细粒度权限：当前 API Key/管理面已按角色区分，足够试点。

---

## R13. 隔离单元：用户级（007 优先于 003 的租户级措辞）（FR-004）

**Decision**: 内容隔离按 `tenant_id + user_id`；同租户成员也互不可见；跨用户/跨租户一律 404（与不存在不可区分）。租户保留配额、默认语言、场景包启停等配置归属。003 spec 中“同一租户内可见”的旧措辞由 007 取代，tasks 阶段回写 spec。

**Rationale**: 用户明确要求“一个用户上传的视频，另一个用户不能看到”；007 已实现并用测试证明。平台不能同时存在两套隔离口径。

**Alternatives considered**:
- 租户级共享：团队协作方便，但与用户明确要求冲突。
- 项目级/文件夹级 ACL：更灵活，但需要新的权限模型；超出 M3。
- 同时支持共享开关：增加复杂度且容易误配；暂不做。

---

## R14. API Key 归属与权限范围（FR-009）

**Decision**: API Key 归属**用户**（同时带 `tenant_id`），不是租户公共资产；M3 不做 scope（只读/提交）细分，Key 与用户令牌拥有同一套内容权限。签发时完整值只展示一次；存储只留 SHA-256 + 前缀。新增 `rate_limit_per_min`（空=继承全局）。吊销立即失效，使用/吊销写审计。

**Rationale**: 007 的隔离单元是用户；若 Key 归租户，无法表达“哪个成员签的”。scope 细分需要一套权限矩阵与前端，当前试点不需要；先保证可吊销、可限流、可审计。

**Alternatives considered**:
- Key 归租户：团队共享方便，但破坏用户级隔离；否决。
- 立即做 read/write scope：更安全，但需要端点分类与测试矩阵；延后。
- 每 Key 独立配额：与租户配额叠加会难以解释；先做限流，配额仍按租户。

---

## R15. 平台管理员跨租户视图（FR-043）

**Decision**: 保留 `/api/admin/*` 的账号、租户、审计、模型配置、备份视图；**不开放跨租户任务产物内容浏览**。管理员可看元数据（任务数、用量、状态）用于排障，但不能下载他人视频/报告；如未来需要，必须新增明确的“运维访问”授权与审计。

**Rationale**: 运维需要账号/审计/配额视图；产物内容属于用户资产，跨用户读取会破坏 007 的隔离承诺。元数据足够定位“哪个租户/任务出问题”。

**Alternatives considered**:
- 管理员可读全部产物：排障方便，但违反用户隔离预期；否决。
- 完全无管理视图：无法运维；现有 `/api/admin/*` 保留。
- 临时授权 + 审计：更灵活，但需要审批流；M3 不做。

---

## R16. TLS 终止（FR-047）

**Decision**: compose 提供可选 `caddy` profile：设置 `PANOPTES_DOMAIN` 时 Caddy 自动申请/续期证书并反代 `api:8080`；未设置时只监听本机 HTTP（开发）。也支持部署在既有 HTTPS 反向代理之后（文档写明必需头与超时）。平台进程本身不管理证书。

**Rationale**: SC-003 要求干净机器一键起栈；Caddy 是最小依赖的自动 HTTPS 方案。默认不强制 TLS，避免本地开发被证书阻塞；生产通过 profile/反代满足 HTTPS。

**Alternatives considered**:
- 平台内建证书管理：复杂且容易出错；否决。
- 仅依赖外部反代：干净机器无法一键 HTTPS；作为支持路径保留。
- Nginx + certbot：配置更重；Caddy 更简单。

---

## R17. API 版本化与 v1 冻结（FR-041/FR-042）

**Decision**: `/api/v1` 是稳定对外面；`/api` 是 web 别名（同一处理器）。所有响应带 `X-Panoptes-Api-Version: 1`。v1 只做加法：新增可选字段、枚举值需客户端容忍；不删除/改名/改类型。破坏性变更走 `/api/v2`，v1 至少保留 6 个月并带 `Deprecation`/`Sunset` 头。字段级冻结以 `contracts/api-v1.md` + JSON Schema 契约测试为准；OpenAPI 同时列出两个 server。

**Rationale**: 集成方需要稳定路径与字段承诺；当前 `/api` 没有版本前缀，直接改名会破坏 web。别名 + 版本头是低风险过渡。冻结必须有可执行测试，不能只写文档。

**Alternatives considered**:
- 直接把 `/api` 改成 `/api/v1`：破坏现有前端与已发布客户端；否决。
- 只加版本头不改路径：集成方仍无法在 URL 上区分版本；否决。
- 立即上 v2 机制：没有 v2 需求；先冻结 v1。

---

## R18. 中英双版本报告（FR-030）

**Decision**: 001 的 P6 在同一次运行、同一份 `Report` 上渲染 zh/en 两份 Markdown/HTML；写 `report.zh.md`、`report.en.md`、`report.zh.html`、`report.en.html`，并保留 `report.md/html` 为**请求语言**版本以兼容现有页面/下载。平台产物白名单、详情、导出包与 v1 契约同时暴露这些文件名。两版事实字段必须逐项一致（同一 events/measurement/cost）。

**Rationale**: 003 FR-030 要求同一任务可出中英两版且不重跑；005 也要求报告语言可独立切换。当前只产一份，是明确缺口。P6 已有 `render_markdown(lang=...)`，只需多渲染一次，成本可忽略。

**Alternatives considered**:
- 平台保存结构化 Report 后按需渲染：需要持久化 Report 或调用引擎，链路复杂；否决。
- 提交两次任务（zh/en）：重复计费与分析；否决。
- 只保留请求语言：违反 FR-030/005 FR-030；否决。

---

## R19. 限流：内存双桶（租户 + API Key），单 API 副本

**Decision**: 保留内存令牌桶；API Key 请求同时检查 `key:<api_key_id>` 与 `tenant:<tenant_id>` 两个桶；用户令牌检查 `user:<user_id>` 与租户桶。默认 60 次/分钟、burst 10（可配）；每 Key 可用 `rate_limit_per_min` 覆盖。超限 429 + `Retry-After`。M3 单 API 副本；多副本共享限流需 Redis，明确延后。

**Rationale**: FR-007 要求租户与 API Key 都受限；现有只按主体，Key 轮换可绕过单 Key 限额。内存实现零依赖，单节点足够；多副本限制写入文档，避免误以为已支持。

**Alternatives considered**:
- 只按租户：一把 Key 被滥用会拖垮整个租户；否决。
- Redis 共享桶：多副本正确，但引入新中间件；M3 不做。
- DB 计数：慢且增加写压力；不适合每请求限流。

---

## R20. 备份与恢复（US6/FR-044）

**Decision**: `platform backup` 在 SQLite 模式沿用现有“DB + secret.key 成对快照”；在 PG 模式执行 `pg_dump`、复制 `secret.key`、导出对象清单（key/size/sha256）与 manifest（含密钥指纹）。恢复顺序：停 api/worker → 恢复 PG → 放回 secret.key → 启动 → `doctor` 校验。对象存储按清单校验存在性；缺失对象在报告中列出，不假装恢复成功。

**Rationale**: 对象存储与 PG 后，单快照 DB 不再足够；密钥与密文必须成对，否则所有用户模型 Key 不可解密。清单让恢复可核对。

**Alternatives considered**:
- 只备份 DB：对象丢失后报告/视频不可用；否决。
- 只备份对象：关系与任务状态丢失；否决。
- 自动清理旧备份：删除不可逆；保留人工管理。

---

## R21. 测试与 CI

**Decision**: 保留 pytest 的 `unit`/`integration` 标记；新增 `contract`（v1 schema/OpenAPI/幂等）与 `integration_s3`（MinIO）、`integration_pg`（PostgreSQL）。CI 跑单元/集成/契约 + SQLite；PG/MinIO 用 service container 跑可选 job；真实模型 `analyze` 不进 CI（费用），用 `scan` 零 token 冒烟。新增 `scripts/check-secrets.sh` 与双语审计。

**Rationale**: 现有 206 项测试是行为基线；新基础设施必须有可重复验证，否则“compose 能起”只是口头。真实模型回归属于 006/人工费用确认，不应阻塞每次提交。

**Alternatives considered**:
- 所有测试都起 compose：慢且脆弱；分层更好。
- 不测 PG/MinIO：方言/对象存储问题会在部署时才暴露；否决。
- 把真实模型跑进 CI：费用不可控、外部依赖不稳定；否决。

---

## R22. 用户模型 Key 的边界与回归纪律

**Decision**: 用户/系统自配模型 Key 继续按 007 的 Fernet 加密入库、读接口只回掩码、日志脱敏；这是对 Principle VIII 的**有界例外**。系统默认模型/提示词/管线参数变更仍必须走 006 的 `gt_v2` 对比表；用户自选模型的运行在任务与报告中记录 `model_source/model/model_profile_id`，平台不宣称该组合已通过种子回归。平台只对“已配置且通过多模态测试”的模型放行 analyze。

**Rationale**: 多用户各自保存 Key 是硬需求，不能只靠环境变量；但“用户自选模型”不等于“平台已验证的默认配置”。把两者分开，既满足凭证可用性，也不违反回归纪律。

**Alternatives considered**:
- 所有模型 Key 只放环境变量：无法多用户；否决。
- 每次用户换模型都跑 GT 回归：成本/时延不可行；改为显式归因 + 默认配置回归。
- 不存 Key、每次请求重填：体验差且易丢；007 已否决。

---

## 决议与 spec 澄清项对照

| spec 澄清项 | 决议 |
|---|---|
| FR-001 SSO/OIDC、令牌有效期/刷新 | R11：本地账号，72h JWT，无刷新，SSO 不做 |
| FR-003 开户方式/角色 | R12：自助注册 + 邀请码；三角色 |
| FR-004 同租户用户可见性 | R13：用户级隔离（007 优先） |
| FR-006 配额单位/默认额度 | R6：租户调用次数，0=不限；用量按 `llm_calls` |
| FR-009 API Key 归属/scope | R14：归用户、租户内；M3 无 scope；可限流 |
| FR-013 上传限制/长视频 | R7：512MB、无分片、>300s 接受但不保证、不分段 |
| FR-018 轮询 vs 推送 | R8：轮询 + 紧凑进度端点；无 ETA |
| FR-023 单租户并发/运行中配额 | R9 + R6：默认 2 并发、排队；超额不中止、记 overrun |
| FR-039 保留期限 | R10：默认 0（保留）、可配正数；GC dry-run |
| FR-043 管理员跨租户视图 | R15：元数据/审计可看，产物内容不开放 |
| FR-047 TLS 终止 | R16：Caddy 可选 profile；也支持外部反代 |
| FR-021 重复提交保护 | R5：Idempotency-Key + 指纹窗口 |
| FR-030 双语报告 | R18：P6 同源双版本 |
| FR-036/037 对象存储/媒体时效 | R2 + R3：S3/Local，代理 + 媒体 token |
| FR-041 v1 冻结 | R17：`/api/v1` + 版本头 + 契约测试 |
| FR-044 compose | R1/R2/R4/R16：PG + S3 + worker + Caddy |

## 未决项

无。所有 spec 中的 `[NEEDS CLARIFICATION]` 已在上表收敛；若实现中发现新歧义，必须先更新本文件与 spec，再进入 tasks/实现。
