# 实现记录：BS 平台后端与 API 网关（003）

**Feature Branch**: `003-platform-backend`　**状态**: 首轮实现完成（26 项集成测试 + 端到端浏览器自检）
**入口**: `src/panoptes/platform/`　**接口契约**: [`contracts/api.md`](contracts/api.md)（冻结，前后端以此为准）

本文件记录**实际做了什么、做到什么程度、哪些还没做**——它不替代 `spec.md`（那是需求），
也不替代 `contracts/api.md`（那是接口真值）。所有"没做"的条目都写了原因与归属，不留空白。

## 1. 落点：文件与职责

| 文件 | 职责 | 关键取舍 |
|---|---|---|
| `platform/app.py` | FastAPI 网关：认证、租户作用域、语言协商、错误形状、路由 | 跨租户一律 404（与不存在不可区分）；错误码与文案分离 |
| `platform/config.py` | 全部运行参数（环境变量 → 默认值） | 凭证类只从环境变量来；JWT 密钥由 `var/secret.key` 派生（base64 存储，避免 strip 改变字节） |
| `platform/db.py` | SQLite（WAL）schema 与连接 | 审计表只提供 INSERT 入口；007 起模型配置改为可并存的多档案 + 单一默认（旧 `model_configs` 自动迁移） |
| `platform/repo.py` | 全部 SQL（业务层不写 SQL） | 租户过滤写在 WHERE 里，不在 Python 里判断 |
| `platform/security.py` | 口令（scrypt）、JWT、API Key | API Key 只存 sha256 + 前缀；`token_epoch` 让改密/停用后的旧令牌立即失效 |
| `platform/secrets.py` | 自配密钥的静态加密（Fernet） | 见 §5 凭证纪律；密钥文件 0600 |
| `platform/messages.py` | 平台双语文案 + 语言协商 | `audit()` 缺翻数必须为 0（测试断言） |
| `platform/modelconfig.py` | 模型预设目录、有效配置解析、连通性自测、可用模型拉取 | 解析优先级由服务端唯一实现 |
| `platform/tasks.py` | 队列、子进程执行、取消、超时、重启恢复 | 凭证经环境变量进子进程；**任何异常都必须落到明确终态** |
| `platform/artifacts.py` | 产物解读（任务摘要/详情/可观测） | 形状与预览数据面一致；本机网关不回显任何密钥字符 |
| `platform/derive.py` | 阶段与状态推导（**纯标准库**） | 平台与 `web/server.py` 共用同一份，杜绝两处漂移 |
| `platform/media.py` | 单段 Range（206 / 416） | 逐帧与跳时刻的硬前提；授权在接口层做 |
| `platform/server.py`、`__main__.py` | 启动与运维子命令（serve / doctor / create-user / reset-password / list-users） | 一条命令起栈 |

引擎侧的配合改动（都很小、且对 CLI 反向有益）：
- `pipeline/progress.py`（新）：阶段进度落点（JSONL），`orchestrator` 与 `scan` 共用；
- `cli.py`：新增 `--fast-model` / `--strong-model` / `--progress-file`；
- `config.py`：`RunConfig.progress_path`。

## 2. 需求覆盖（对照 spec 的 FR 分组）

| 分组 | 覆盖情况 | 证据 |
|---|---|---|
| 认证与租户 FR-001…005 | ✅ 账号口令 + JWT（Cookie/Bearer）+ 三角色；跨租户隔离不可区分 | `test_tenant_isolation_is_total_and_indistinguishable`、`test_password_change_invalidates_old_token` |
| 配额与限流 FR-006…008 | ⚠️ 部分：租户级调用额度 + 令牌桶限流（429 + `Retry-After`）已实现；用量按**任务产物里的预算账簿**汇总，非逐次实时计量；不做结算 | `test_quota_blocks_submission_without_calls` |
| API Key FR-009…012 | ✅ 签发（完整值仅一次）/ 吊销 / 用量 / 审计；与用户令牌同享隔离、配额、限流 | `test_api_key_lifecycle_and_audit` |
| 上传与视频 FR-013…015 | ✅ ffprobe 解码实测体检；不可解析不登记为资产；同租户可多任务复用 | `test_scan_task_end_to_end`、`test_upload_rejects_unreadable_and_does_not_register` |
| 任务队列 FR-016…023 | ✅ 异步提交、生命周期五态、阶段进度、取消、超时、重启恢复；`analyze`/`scan` 双模式 | `test_scan_task_end_to_end`、`test_restart_marks_orphan_tasks_failed` |
| 产物与报告 FR-024…031 | ✅ 三类产物 + 下载白名单（报告/事件/观影包/标注视频/contact sheet/运行日志）；报告结构与措辞由引擎负责，平台不再渲染 | `test_scan_task_end_to_end` |
| 语言协商 FR-032…035 | ✅ `?lang=` > `Accept-Language` > 用户 > 租户 > 默认；不支持的语种回落并明示；平台文案与错误消息缺翻 0 | `test_language_negotiation`、`test_messages_bilingual_complete`、`test_task_lifecycle_note_is_bilingual` |
| 媒体服务 FR-036…039 | ✅ 无公共路径、按租户授权、单段 Range、删除即失效 | `test_media_range_and_frames`、`test_tenant_isolation_…` |
| API 契约 FR-040…043 | ⚠️ OpenAPI 自动生成并覆盖全部端点（`test_openapi_documents_public_endpoints`）；**字段级 v1 冻结与版本化迁移说明未写** | — |
| 部署与凭证 FR-044…047 | ⚠️ **无 docker compose**：本机形态是"一条命令 + SQLite + 文件系统"；凭证纪律见 §5；TLS 由上游反代负责（未内建） | `panoptes.platform doctor` |

## 3. 实现期解决的澄清项（spec 里标 `[NEEDS CLARIFICATION]` 的）

| 澄清项 | 本轮取值 | 理由 |
|---|---|---|
| 开户方式 / 角色（FR-003） | **自助注册**：不带邀请码 → 新建租户（注册人为 `tenant_admin`）；带邀请码（= 租户 id）→ 加入该租户为 `member` | 演示与试点无需人工开户流程；邀请码无需额外管理界面 |
| 同租户内用户是否互相可见（FR-004） | **007 修订为不可见**：隔离单元是用户，同租户成员也看不到彼此的视频/任务/产物；租户只保留配额、场景包启停等配置归属 | 用户明确要求"一个用户上传的视频，另一个用户不能看到"；共享记录改为用户级私有 |
| 配额计量单位（FR-006） | 租户级**模型调用次数**上限（`call_quota`，0 = 不限），用量取产物预算账簿 | 调用次数是最接近成本的单一指标，且引擎已经记账 |
| 上传限制（FR-013） | 单文件上限 `PANOPTES_MAX_UPLOAD_MB`（默认 512）；无分片上传；>10min 长视频按"接受但不保证时延"处理（分段策略仍是 M5 后） | 与"分段合并未实现"的现状一致，不假装支持 |
| 进度获取方式（FR-018） | **轮询**（推送/回调未做，spec 已把通知列为 M5 之后） | 保持前端简单；进度来源是引擎写的 JSONL，平台不推断 |
| 任务取消语义（FR-019） | 排队中 → 立即取消；运行中 → 打标记并在阶段边界 `SIGTERM` 引擎；已产生产物保留 | 强行杀掉会让产物半成品难以解释；保留现场更诚实 |
| 运行中任务遇额度耗尽（FR-023） | **不中止**：额度只在提交时闸门；已启动的任务跑完，避免"花了一半还没结论" | 交付更可预期；超额在提交侧被挡住 |
| 单租户并发（FR-023） | 未做租户级并发上限；执行位由 `PANOPTES_TASK_CONCURRENCY` 全局控制 | 单机试点规模够用，登记为边界 |
| 保留与删除（FR-039） | 视频删除 → 资产软删 + 文件即删（媒体地址随即可失效）；任务与产物**不自动清理**（无 TTL） | 删除策略需业务决策；先保证"删了立刻不可访问"这一条成立 |
| 平台管理员跨租户视图（FR-043） | 有：`/api/admin/*` 可跨租户看用户/租户/审计；**浏览他人任务产物未开放** | 运维需要账号与审计视图；产物内容属于租户资产，跨租户读取需要更明确的授权模型 |
| TLS 终止（FR-047） | 平台不内建证书管理，交由上游反向代理 | 本地/内网演示形态；容器化时随 compose 一起定 |

## 4. 实现期发现并修掉的缺陷（都是真踩到的）

1. **JWT 密钥读回时被 strip**：随机 32 字节若尾部恰是空白字节，生成时返回的密钥与读回的不一致 → "登录成功、下一个请求 401"。改为 base64 文本存储。
2. **`Path.relative_to` 在数据目录位于仓库外时抛异常**：异常发生在任务的收尾路径上，导致任务永远停在"运行中"。修了路径处理，并把 `_run` 包成"任何异常都落到明确失败"。
3. **语言协商漏了 `Accept-Language`**：只看了 `?lang=` 与用户偏好，导致英文浏览器拿到中文错误消息。
4. **本机网关回显了密钥后 4 位**：普通成员也能读到这个接口 → 那是宿主凭证的线索。改为一个字符都不回。
5. **平台自有的状态说明是中文硬编码**：英文语境下会看到中文解释。改为双语（`derive.py` 的 `_STATUS_TEXT`）。
6. **会话 Cookie 少了一道 CSRF 面**：写操作现在必须带 `X-Panoptes-Client: web`；注册后直接落 Cookie（省一次登录往返）。
7. **强模型被自己的"思考开关"打成 400**（真实调用打出来的，不是推演）：系统默认的强模型 `glm-5.3-flash`
   对 `thinking:{"type":"disabled"}` 直接返回 400（错误码 1210「该模型始终思考，不支持关闭思考」）。
   引擎原本的注释写着"不支持的模型会忽略该字段"——**这条假设是错的**。若不修，P3 连续校验（唯一用强模型的阶段）
   会全线失败。现在：识别到这类 400 就去掉字段立即重试一次，并把该模型记在客户端里（后续调用不再白试）；
   4xx 一律不再重试（确定性错误重试只会把同一个错再犯两遍并白等退避）。
8. **连通性自测的输出预算太小**：同一个"始终思考"的模型会把 `max_tokens: 16` 全花在 reasoning 上、
   正文为空——那是预算问题不是故障，原实现会把它报成"测试失败"，**把可用模型说成不可用**。
   现在预算 512，且"正文为空但 reasoning 非空"如实标为 `thinking_only` 而不是失败。

## 4bis. 多用户凭证保障（用户明确要求：加密保存 / 不丢失 / 说得清）

| 要求 | 实现 | 可验证证据 |
|---|---|---|
| **每个用户各自加密保存** | `model_configs` 一用户一行（`UNIQUE(scope, owner_id)`），密钥 Fernet 加密 | `test_each_user_has_own_encrypted_config_and_they_do_not_interfere` |
| **跨重启不丢** | 密钥文件 + 数据库双持久化；重启后仍可解密 | `test_user_model_config_survives_restart` |
| **误改可撤销** | 每次实质变更把上一版（密文）留档，每作用域 10 份，可一键恢复 | `test_config_history_lets_you_undo_a_mistake` |
| **可备份、可核对** | `panoptes.platform backup` / `POST /api/admin/vault/backup`：库 + 密钥**成对**快照（SQLite 在线备份 API，密钥 0600）＋密钥指纹写进 manifest | `test_vault_backup_includes_key_and_manifest` |
| **丢失可见** | `vault.readable` / `doctor` / 管理页把"哪条配置解不开了"列出来——丢失无法挽回，但必须**可见** | `test_config_becomes_unreadable_only_if_key_file_changes` |
| **接口只回掩码** | 读接口永不回密钥（含历史版本）；审计与日志不含密钥 | 上述各测试均含"明文不得出现"断言 |

**多用户下的共享边界（明确写清，避免"以为隔离了但其实共享"）**
- **按用户隔离**：模型配置（含密钥）、API Key、提交的任务与上传的视频归属关系；
- **按租户共享**：租户内的视频资产与任务产物（团队成员共享一套分析记录）；引擎结果缓存按租户分目录；
- **缓存不会串模型**：缓存键 = 视频 + 窗 + fps + 宽度 + 提示词版本 + **模型 + 网关身份**。
  早先只带模型名——两个用户都写 `glm-5.3-flash`（一个走火山、一个走智谱）时会互相命中，
  且运行记录把结论记在另一个网关的模型名下，**归因错且看不出来**。网关身份是 base_url 的短哈希，不含密钥。

**密钥分离**（实现期修正）：会话签名密钥改为 `var/jwt.key`，与凭证加密密钥 `var/secret.key` 分开。
混用的后果是"轮换凭证密钥会把所有人踢下线、会话密钥泄露等于凭证泄露"——分离后各自轮换互不影响。

## 5. 凭证纪律：对 Principle VIII 的有界例外

- **平台网关凭证**（`PANOPTES_GATEWAY_BASE_URL` / `_API_KEY`）：仅从环境变量注入内存，不落库、不进日志、不进产物。
- **用户/系统自配的模型 API Key**：跨重启可用是硬需求，故 **Fernet 加密入库**；
  - 密钥文件 `var/secret.key`（0600，`var/` 已 gitignore）；
  - 任何读接口只回掩码（`••••` + 后 4 位）；**本机/环境网关连掩码也不回**；
  - 错误信息过 `redact()`；**审计条目永不包含密钥**；
  - 任务执行时凭证只进子进程环境变量，进程结束即消失。
- 不接受这条例外的部署可以关掉：`PANOPTES_ALLOW_USER_CONFIG=0` 且不配系统模型，即回到"仅环境变量"形态。

## 6. 自检与验收

```bash
.venv/bin/python -m pytest tests -q                    # 155 项（含平台 26 项、LLM 客户端 6 项）
.venv/bin/python -m panoptes.platform doctor           # 环境/账号/双语/ffprobe/网关自检
.venv/bin/python web/tools/smoke_platform.py           # 真平台端到端：真登录 / 真上传 / 真任务 / 15 页 / 出图
```

浏览器自检覆盖：未登录访问控制台被转登录页、表单真登录、登出、13 个应用页 + 2 个鉴权页渲染、
**零非预期控制台报错**、界面无未翻译 key、字典缺翻与重复定义数均为 0。

## 7. 明确未做（不掩饰）

- ~~对象存储与 docker compose 编排~~（2026-10-20 收口已完成，见文末「M3 收口」）
- 通知/推送、webhook 回调
- SSO / OIDC、邮件邀请与密码找回
- 多租户的计费、结算与发票
- 检索索引（004）、处置回写（004/005 闭环）、报告 PDF
- 字段级 wire format v1 冻结文档与迁移说明（FR-041）
- 真实模型的种子集回归（需费用确认）

## 8. 对话式主控台后端（005 S2–S8，2026-10-20 补）

原型从"菜单驱动"改为"首屏即对话"后，平台补了一组后端能力（契约见 `contracts/api.md` §9）：

| 能力 | 实现 | 关键决策 |
|---|---|---|
| 会话/消息 | `db.py` 新表 `conversations / messages`；`repo.py` 增删查 | 会话按 `tenant_id + user_id` 收窄：个人工作台，同租户同事之间不可见 |
| 对话编排 | `platform/conversations.py` | **导出/处置/候选事件表等写操作或确定性卡片不经过模型**；`turn` 消息只存 `task_id`，读取时按任务当前产物展开为管线/事件/表格卡 |
| 自由对话 | `platform/agent_runtime.py` | **openjiuwen `ReActAgent`（Reason→Act→Observe）**：模型自行调用 `get_task_status / get_task_events / get_task_report / list_my_videos / list_my_tasks / list_scenario_packs`；工具按 tenant+user 收窄、只读；回复 `payload.chat` 带 `engine / tool_trace / latency_ms` |
| 诚实降级 | `platform/assistant.py` | SDK 不可用/运行失败/超时 → 回退单次模型回答，`fallback_reason` 如实标注；无模型 → `chat_no_model`；绝不冒充 agent 成功 |
| 多轮追问 | 同上 | 缺视频 → 上传引导；带任务上下文 → 摘要 / 导出 / 处置选项；其余问题由 ReAct 助手结合工具事实回答 |
| 事件处置 | `event_dispositions` 表 + 路由 | 每任务每事件一条当前结论；每次变更写审计；不覆盖原始分析 |
| 跨任务事件 | `GET /api/events` | 最多 80 个任务，逐任务读观影包；带处置状态 |
| 报告追加 | `report_appends` 表 + 路由 | 对话表格卡"并入报告"；同内容重复并入**幂等** |
| 证据导出 | `GET /api/tasks/{id}/export/evidence` | zip 白名单产物；临时文件 + BackgroundTask 清理 |
| 重新分析 | `POST /api/tasks/{id}/rerun` | 原任务不变，新任务独立产物 |
| 场景包启停 | `pack_overrides` 表 + `PATCH /api/packs/{pack}` | 租户级；仅管理员；空/未知类型 400；写 `pack_overrides.json` 经 CLI 注入引擎 |
| 语言协商修正 | `messages.negotiate_lang` | 改为 `?lang=` > 用户 > 租户 > 浏览器头 > 默认（FR-048 原意；此前浏览器头排得过高） |

**验证**：`tests/integration/test_platform_api.py` 新增 5 个用例（会话追问/归属、回合展开、事件处置+报告追加+导出、
场景包权限与审计、重新分析），`tests/unit/test_scenario_overrides.py` 覆盖引擎覆盖与语言优先级；
前端 `smoke.py`（14 页）与 `smoke_platform.py`（真登录/上传/任务/对话链路）均通过。

**仍然明确未做**：通知/推送、SSO/密码找回、计费、对象存储与 compose、004 语义检索与"误报回写降权"。

## 007 增量（账号、模型档案、用户隔离、逐笔台账）

- **用户级隔离**：内容查询在 SQL 中同时带 `tenant_id` 与 `user_id`；跨用户与不存在同样 404。管理面只保留账号/租户/审计元数据，不穿透用户内容。
- **游客一次性令牌**：`guest_tokens` 只存 SHA-256；兑换是原子单次操作，失败统一 `guest_token_invalid`；每枚令牌创建独立游客租户与账号。
- **多模型档案**：`model_profiles` 取代"一作用域一份"；旧 `model_configs` 在启动时幂等迁移为默认档案（`vision_ok=0`）。任务保存 `model_profile_id`，对话消息可按次选择。
- **多模态门禁**：`POST /api/model/profiles/{id}/test` 对快/强模型分别发起带图调用；验证指纹包含端点、模型与密钥密文，配置改动即失效；analyze 提交前强制校验，不通过返回 422 `model_not_verified`。
- **逐笔台账**：引擎唯一调用入口 `window_call.run_window` 追加 `llm_calls.jsonl`（含失败与缓存命中）；平台在成功、失败、崩溃、重启恢复时都读入 `llm_calls` 表并更新任务用量。`GET /api/tasks/{id}/calls` 返回逐笔记录与汇总；任务运行中直接读引擎正在追加的台账（条目带 `live: true`），不把"尚未入库"显示成"没有调用"。
- **执行过程可见**：引擎进度 JSONL 的阶段事件（`facts` 产出计数、`decision` 预算降档）原样进入 `progress_from_jsonl` 与 `/api/tasks/{id}/progress`（`events`，加法字段）；任务页据此渲染「执行过程」时间线，运行中每 2 秒更新。台账/阶段说明不含提示词、密钥或用户原文。
- **注册简化**：前端只要求用户名+密码，姓名/组织/邀请码可选；平台明确声明 `email: false`，不假装发送邮件。

详细契约见 [`../007-accounts-and-model-profiles/contracts/api.md`](../007-accounts-and-model-profiles/contracts/api.md)。

## M3 收口（2026-10-20，对照 plan.md / tasks.md 的 Phase A–F）

本轮把 003 从"单机 SQLite + 本地文件系统 + 进程内线程池"补齐为可部署形态。
**不重写既有端点语义**；唯一有意的行为收紧是重复提交保护（FR-021）。

### 新增落点

| 文件 | 职责 |
|---|---|
| `platform/migrations.py` | 版本化迁移 + `schema_meta`；SQLite/PG 双后端，幂等 |
| `platform/storage.py` | `LocalStorage`（开发/测试）与 `S3Storage`（MinIO/S3/OSS）；对象键即租户边界 |
| `platform/worker.py` | 独立 worker：原子领取、60 s 租约、10 s 心跳、过期重排（最多 2 次） |
| `platform/idempotency.py` | `Idempotency-Key`（24 h）+ 服务端指纹去重（10 min） |
| `platform/health.py` | `/api/health/live`、`/api/health/ready`（DB/存储/worker 心跳） |
| `platform/retention.py` | 按租户保留期清理；默认 0 = 不清理；dry-run 不写库 |
| `deploy/Dockerfile`、`compose.yaml`、`Caddyfile`、`.env.example` | 一键栈（PostgreSQL 16 + MinIO + migrate + api + worker + 可选 Caddy/GC） |
| `scripts/check-secrets.sh` | 密钥字面量扫描（CI 与本地） |
| `tests/support.py` | 新测试共用的真平台夹具 |

### 能力对照

| 能力 | 状态 | 证据 |
|---|---|---|
| `/api/v1` 稳定别名 + `X-Panoptes-Api-Version: 1` | ✅ | `tests/contract/test_openapi_v1.py` |
| 幂等重放（200）/ 冲突（409）/ 指纹去重（200 + `X-Panoptes-Deduplicated`） | ✅ | `tests/integration/test_task_idempotency.py` |
| 紧凑进度（`eta` 恒 null；运行中 `Retry-After: 2`） | ✅ | `tests/contract/test_tasks_v1.py` |
| 用量查询（`llm_calls` 台账为准；最大 90 天） | ✅ | `tests/contract/test_tasks_v1.py` |
| 对象存储上传/产物同步/清单（sha256） | ✅ | `tests/unit/test_artifact_sync.py`、`tests/integration/test_task_journey.py` |
| 媒体短时 token（独立 `var/media.key`）与对象存储 Range | ✅ | `tests/unit/test_media_token.py`、`tests/integration/test_media_storage.py` |
| PostgreSQL 迁移与任务租约 | ✅（有 PG 时运行） | `tests/unit/test_db_dialect.py`、`tests/integration/test_pg_storage.py` |
| 租户/用户双桶限流（429 + `Retry-After`） | ✅ | `tests/contract/test_api_keys_v1.py` |
| API Key 每次调用审计（只记 id/哈希指纹，不记 Key 文本） | ✅ | `tests/integration/test_api_key_flow.py` |
| 中英双版本报告（`report.zh.*` / `report.en.*`） | ✅ | `tests/integration/test_report_langs.py` |
| live/ready 健康探针 | ✅ | `tests/unit/test_health.py` |
| GC / migrate-storage / verify-objects / backup（PG dump + 三把密钥 + 对象清单） | ✅ | 命令行子命令；`tests/unit/test_retention.py` |
| compose 一键栈 | ✅ 本机完成 `up --build`：migrate（PG v1→v2）、api/worker/db/minio 全 healthy；3 轮上传→scan→产物 + worker 重启 + 整栈 `down/up` 后产物哈希一致 | `deploy/`、`scripts/smoke_compose.sh` |

### 验收命令

```bash
.venv/bin/python -m pytest tests -q                 # 单元/集成/契约（SQLite，零真实模型调用）
.venv/bin/python -m pytest tests -q -m integration_pg   # 需 PANOPTES_TEST_PG_URL
.venv/bin/python -m pytest tests -q -m integration_s3   # 需 PANOPTES_TEST_S3_*
./scripts/check-secrets.sh                          # 0 命中
./scripts/smoke_compose.sh                          # 需先 ./scripts/up_stack.sh + deploy/.env
```

### 关键实现取舍（与 research.md 一致）

- **默认不自动清理**：`retention_days=0`；GC 的 `--apply` 才删，且先删对象再标墓碑。
- **媒体不走预签名 URL**：平台代理 + HMAC token；删除任务/视频后旧 token 立即失效。
- **独立 worker 使用 fencing**：租约被接管后旧 worker 的终态写入会被拒绝，不会出现"双写终态"。
- **产物同步失败不伪造成功**：任务仍可 `succeeded`，但清单里没有的对象不会被列为可取回；详情 `storage_synced` 如实为 false。
- **开发模式保留进程内 worker**（`PANOPTES_EMBEDDED_WORKER=1`）；compose 设为 0。
- **S3 兼容镜像可替换**：官方 `minio/minio` 已于 2026-09-11 从 Docker Hub 下架，compose 默认用兼容分支 `pgsty/silo`（S3 API/`MINIO_ROOT_*`/控制台一致），并保留 `MINIO_IMAGE` 覆盖口。
- **构建期 apt 源可配置**：`APT_MIRROR` 默认官方源，国内可设 `mirrors.aliyun.com`；Docker VM 建议 ≥12 GB（本机 8 GB 时 apt 阶段被 OOM 杀掉，16 GB 通过）。首次构建用 `scripts/up_stack.sh` 串行执行，避免 4 个相同 Dockerfile 并行 apt。

### 仍然明确未做（不变）

- 002 agent 运行时；004 检索；006 评测 harness 与真实种子回归（费用确认后手动）。
- 008 客户自带模型 URL/Key 的外部 API（`/api/v1`、幂等、进度、媒体 token 已为它留好基础）。
- SSO/OIDC、邮件/密码找回、计费、PDF、长视频分段、多 API 副本共享限流（需 Redis）。

### 验收记录（2026-10-20 本机）

| 项 | 结果 |
|---|---|
| 全量测试 | `pytest tests -q`：**277 passed, 3 skipped**（跳过的是未配置 PG/MinIO 的集成用例） |
| 契约测试 | `tests/contract/`：22 项通过（v1 别名/OpenAPI/幂等/进度/用量/Key/语言/媒体 token/对象边界） |
| 浏览器端到端 | `web/tools/smoke_platform.py`：真登录 → 真上传 → 真 scan → v1 进度/用量/媒体 token/Range → 17 个页面/流程零控制台报错、双语缺翻 0 |
| 独立 worker | `tests/integration/test_worker_process.py`：API 只入队，独立 worker 领取执行；杀 worker 后任务停在 queued，重启后完成 |
| 零 token 性能 | 5 段 2 s 种子视频 scan：0.60 / 0.60 / 1.11 / 0.60 / 0.60 s，中位数 **0.60 s**（不含 analyze） |
| 密钥扫描 | `./scripts/check-secrets.sh`：**0 命中** |
| compose 配置 | `docker compose -f deploy/compose.yaml config` 通过（db/minio/migrate/api/worker 解析正确） |
| compose 起栈 | ✅ 本机 `up -d --build` 成功；`/api/health/ready` 三项 `ok:true`；`migrate` 在 PostgreSQL 上从版本 1 升到 2 |
| compose 冒烟 | ✅ `scripts/smoke_compose.sh --rounds 3`：3 轮上传→scan→产物（每轮 2–3 s）+ 跨租户 404 + 媒体 Range 206 + worker 重启后继续通过 |
| 整栈持久性 | ✅ `docker compose down` → `up -d` 后，已完成任务的 `player_package.json` SHA-256 与重启前一致 |
| 部署期修复 | ① 本机 Docker 代理指向未运行的 `127.0.0.1:10809` → 切回 system；② 官方 MinIO 镜像下架 → `pgsty/silo`；③ 8 GB Docker VM 在 apt 阶段 OOM → 16 GB；④ PG 迁移丢弃“注释+DDL”块导致 `model_profiles` 漏建 → 修复切分并补单测 |

### SC-001…SC-014 对应

| SC | 状态 | 证据 |
|---|---|---|
| SC-001 两租户隔离 | ✅ | `test_isolation_v2.py`、`test_tenant_isolation_is_total_and_indistinguishable` |
| SC-002 上传→任务→产物 ≤15 min | ✅（scan） | `test_task_journey.py`；analyze 真实模型需费用确认后手动跑 |
| SC-003 干净机器一键起栈 ×3 | ✅ | `scripts/smoke_compose.sh --rounds 3` + 整栈 `down/up` 产物哈希一致（本机 Docker VM 16 GB） |
| SC-004 双语完备 | ✅ | `test_messages_bilingual_complete`、`test_report_langs.py`、浏览器 smoke |
| SC-005 语言协商 | ✅ | `test_language_v1.py`、`test_language_negotiation` |
| SC-006 鉴权与防越权 | ✅ | `test_api_keys_v1.py`、`test_media_v1.py`、隔离用例 |
| SC-007 配额与限流 | ✅ | 双桶 429 + `Retry-After`；配额耗尽零调用（既有用例） |
| SC-008 审计可还原 | ✅ | `api_key_use` / `api_key_auth` / `task_*` / `artifact_sync` / `quota_overrun` |
| SC-009 诚实降级留痕 | ✅ | 取消/超时/租约过期/素材丢失均带可读原因；`test_task_lifecycle.py` |
| SC-010 产品红线 | ✅ | 001 报告措辞测试 + 双语言报告同源渲染 |
| SC-011 密钥纪律 | ✅ | `scripts/check-secrets.sh` 0 命中；审计不含完整 Key（只记哈希指纹） |
| SC-012 队列健壮性 | ✅ | 租约单测 + 独立 worker 重启用例；任务不会永久 running |
| SC-013 媒体受权 | ✅ | `test_media_storage.py`：未认证/跨租户/删除后 404；Range 206/416 |
| SC-014 OpenAPI 一致性 | ✅ | `test_openapi_v1.py`；`/api` 与 `/api/v1` 同一处理器、版本头一致 |

### 顺带修复（前端，非 003 功能）

- 同一模块被两种 URL 导入（`cards.js` 与 `cards.js?v=…`、`shell.js` 与 `shell.js?v=…`），
  导致 `registerDict()` 执行两次、字典出现"重复定义"。统一 query 串后浏览器自检的
  `duplicates` 归零。
- 消息排序从 `created_at, rowid`（SQLite 专有）改为 `created_at, id` 后，秒级时间戳会让
  同一秒内的消息偶发错序；消息时间戳改为微秒精度，PostgreSQL 与 SQLite 行为一致。

## 2026-10-20 云部署安全加固（P0/P1）

面向"云上多租户 + 同事二次开发"的审计修复，均补了测试或门禁：

| 项 | 实现 | 验证 |
|---|---|---|
| 登录防爆破 | IP 令牌桶 + 审计表失败窗口锁定（账号/IP 双阈值，跨 worker 有效） | `test_login_attempts_are_rate_limited_per_ip`、`test_account_locks_after_repeated_failures` |
| 会话 Cookie | HTTPS（含可信反代 `X-Forwarded-Proto`）自动加 `Secure`；生产禁止 `never` | `test_https_session_cookie_is_secure` |
| 模型 URL SSRF | 只允许 http(s)；生产只允许 HTTPS；拒绝私网/环回/链路本地/保留地址与 URL 内嵌凭证；禁用重定向；可选域名白名单 | `tests/unit/test_model_url_guard.py` |
| ReAct TLS | `PANOPTES_AGENT_VERIFY_SSL=1` 默认开启；显式 CA bundle（certifi）并满足 SDK 的 `SAFE_CERT_DIR` 约束 | ReAct/vision 集成测试在 verify=true 下通过 |
| 子进程凭证隔离 | `tasks.child_env()` 最小 allowlist；不再 `dict(os.environ)` | `tests/unit/test_child_env.py` |
| 共享限流 | 可选 Redis 原子令牌桶；compose 默认接 Redis，未配置时诚实退回内存 | `RateLimiter` 单测 + compose 配置 |
| Compose 收口 | API/MinIO 控制台默认只绑 `127.0.0.1`；应用独立 S3 用户（`minio-init`）；只读根文件系统、`cap_drop: ALL`、`no-new-privileges` | `docker compose config`（需在 Docker 环境执行） |
| 安全头 | 应用层 + Caddy 双份：CSP、HSTS（仅 HTTPS）、nosniff、Frame-Options、Referrer-Policy | 浏览器 smoke；响应头断言 |
| 备份加密 | 生产强制 `PANOPTES_BACKUP_PASSPHRASE`，三把密钥写为 `*.key.enc`（PBKDF2+Fernet） | `vault.backup` 既有测试 + 新增加密路径 |
| 静态暴露面 | `/web` 扩展名白名单，拒绝 `server.py`/README/tools/package.json；`/docs` 默认不挂载 | `test_internal_sources_are_not_served_as_static` |
| CI 门禁 | 安装 `.[dev,storage,agent,redis]`（agent 测试不再 skip）、ruff、coverage≥55%、gitleaks 全历史、pip-audit、Docker build + Trivy | `.github/workflows/quality.yml` |

**仍属计划外/未做**：SSO/MFA、JWT 刷新、多副本队列、`app.py` 路由拆分、前端 ESLint 强制门禁。
