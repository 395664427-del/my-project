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
| `platform/db.py` | SQLite（WAL）schema 与连接 | 审计表只提供 INSERT 入口；`UNIQUE(scope, owner_id)` 消除"哪份配置在用"的歧义 |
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
| 同租户内用户是否互相可见（FR-004） | **可见**：隔离单元是租户，成员共享租户内的视频/任务/产物 | 与"团队共用一套分析记录"的直觉一致；用户级私有不在本轮 |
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

- 对象存储与 docker compose 编排（当前：SQLite + 本地文件系统）
- 通知/推送、webhook 回调
- SSO / OIDC、邮件邀请与密码找回
- 多租户的计费、结算与发票
- 检索索引（004）、处置回写（004/005 闭环）、报告 PDF
- 字段级 wire format v1 冻结文档与迁移说明（FR-041）
- 真实模型的种子集回归（需费用确认）
