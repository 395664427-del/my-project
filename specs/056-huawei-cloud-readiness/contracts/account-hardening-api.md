# Contract: 账号加固 API（056 US4）

**Spec**: FR-022–026 / SC-004 | **Research**: R5/R6/R7 | **Data Model**: §2.1/2.2/3.2/4
既有认证/隔离纪律全部延续：scrypt、JWT+epoch、HttpOnly/SameSite/Secure cookie、`X-Panoptes-Client: web` 写头、双收窄同形 404。

## 1. POST /api/auth/register（变更：限流）

- 新 `register:ip:{ip}` 令牌桶（同一 RateLimiter，Redis 共享、内存回退诚实）+ audit `register/rejected` 窗口计数（`count_recent_register_failures`，克隆登录锁定模式）。
- 超限 → 429 + `Retry-After`，双语 `register_rate_limited`；窗口锁定 → 429 `register_locked`（不泄露计数细节）。
- **邀请码字段语义变更**：`invite` 不再接受裸 tenant id；接受邀请凭证令牌（`inv_…` 完整令牌）→ 原子兑换 → 以凭证 role 加入目标租户；无效/已用/过期/吊销 → 统一 401 `invite_invalid`（同形）。
- 无邀请 → 自助新租户（007 FR-015 保留）；成功审计既有。
- 响应形状不变（会话 token + cookie + 用户视图）。

## 2. 邀请凭证管理（platform_admin，镜像游客令牌）

| 端点 | 行为 |
|---|---|
| `POST /api/admin/invites` | 签发：`{tenant_id, role?, label?, expires_hours?}`（role ∈ member/tenant_admin，默认 member；expires 1–168h 默认 24）；完整令牌**仅响应一次**；哈希入库；audit `invite_issue` |
| `GET /api/admin/invites` | 列表：掩码/状态（active/used/revoked/expired）/签发人/时间；不回哈希 |
| `POST /api/admin/invites/{id}/revoke` | 吊销；audit `invite_revoke`；已用凭证吊销无效（终态） |

原子兑换守卫：条件 UPDATE + rowcount==1（data-model §3.2）；并发仅一次成功；兑换创建用户 + 铸会话 + audit `invite_redeem`。

## 3. POST /api/account/password（新：自助改密）

**请求**（登录态 + 写头）：`{ "old_password": "…", "new_password": "…" }`

**处理**：
1. `password:user:{id}` 桶限流（防旧口令爆破）→ 超限 429。
2. verify_password(old) 失败 → 401 `bad_credentials` + audit rejected（**永不记口令**）。
3. password_problem(new)（min 8）→ 422 `password_too_short` 双语。
4. `repo.update_user(password=new)` → **token_epoch 自动 +1**（所有旧 JWT 失效）。
5. audit `password_change/ok`；为调用者重发会话（register/login 模式）→ 响应新 token + cookie。

**响应 200**：`{ "ok": true, "session": { … } }`；UI 文案必须说明"其他设备已退出"（双语）。
**前端**：settings.js gAccount 卡改密表单，替换"自助修改未接入"注记。
**密码找回**：保持管理员中介（admin PATCH password / CLI reset-password），界面如实声明无邮件服务（007 FR-016 延续）。

## 4. 用户配额管理（platform_admin，加法）

- `PATCH /api/admin/users/{id}` 键集加 `storage_quota_bytes`、`max_running_tasks`（非负整数校验，0=不限）；`repo.update_user` 白名单同步；audit 既有 user 更新。
- `GET /api/admin/users` 视图加配额列 + 实时用量（SUM storage_objects）。
- 用户侧：会话/settings 载荷加 `quota: { storage_quota_bytes, storage_used_bytes, max_running_tasks }`（settings.js 展示，镜像租户 calls 显示）。
- 执行点：上传预检（upload-api §1.2）+ 任务 claim 每用户 running-count 谓词（双方言，repo.py:937-956 扩展）；超额任务排队不静默丢弃。

## 5. 模型档案隔离口径文档化（FR-026）

- 管理台模型页 + 部署文档显式声明：`model_profiles` scope=user（owner_id）/system（全局），**无 tenant_id 是显式设计**；系统默认跨租户共享由 platform_admin 治理；用户档案属主校验同形 404 既有。
- 不改 schema（加 tenant_id 会破坏 007 已交付语义）；文档 + UI 说明即满足 FR-026。

## 6. 错误码汇总（双语，新增）

`register_rate_limited` / `register_locked` / `invite_invalid` / `storage_quota_exceeded` / `password_too_short`（既有复用）/ `bad_credentials`（既有复用）/ `quota_reject`（审计 action）。