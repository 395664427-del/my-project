# 安全策略 · Security Policy

## 报告漏洞

**不要开公开 issue。** 请在 GitHub 仓库的 **Security → Advisories → Report a vulnerability**
提交私密报告，并附：影响版本、复现步骤、影响面、是否已在真实环境利用。

我们会在 3 个工作日内确认，修复后在本文件记录披露窗口。请勿对生产环境做破坏性验证。

## 支持范围

| 版本 | 支持 |
|---|---|
| `main` 当前分支 | ✅ |
| 已发布 tag | 仅最近一个 minor |

## 安全模型（摘要）

- **认证**：本地账号 + scrypt 口令 + HS256 JWT（默认 72h）；API Key 只存 SHA-256。
- **授权**：内容查询同时带 `tenant_id + user_id`；跨用户/跨租户与不存在同形 404。
- **会话**：HttpOnly + SameSite=Lax + HTTPS 下 `Secure`；写操作另有 `X-Panoptes-Client: web` 头。
- **登录防爆破**：IP 令牌桶 + 账号/IP 失败窗口锁定（审计表计数，跨 worker 有效）。
- **凭证**：模型 Key Fernet 加密入库；`secret.key` / `jwt.key` / `media.key` 三钥分离。
- **模型端点**：SSRF 校验（HTTPS、拒绝私网/环回/链路本地/保留地址、禁用重定向）。
- **子进程**：引擎只继承最小环境变量白名单，不继承 DB/S3/管理员口令。
- **媒体**：短时 HMAC token，绑定 tenant/user/task/kind/name；对象存储无公共路径。
- **部署**：容器非 root、`no-new-privileges`、`cap_drop: ALL`、只读根文件系统（API/worker/migrate/gc）。
- **限流**：API Key/租户/登录三套桶；配置 `PANOPTES_REDIS_URL` 时多副本共享。
- **备份**：生产要求 `PANOPTES_BACKUP_PASSPHRASE`，三把密钥以 PBKDF2+Fernet 加密写入 `*.key.enc`。

## 生产部署清单

1. `PANOPTES_ENV=production`（启动时会拒绝不安全配置）。
2. 必填且不复用：`POSTGRES_PASSWORD`、`MINIO_ROOT_PASSWORD`、`PANOPTES_S3_SECRET_KEY`、
   `PANOPTES_ADMIN_PASSWORD`、`PANOPTES_BACKUP_PASSPHRASE`。
3. `PANOPTES_COOKIE_SECURE=auto`（默认）并让所有外部流量经 Caddy/反代 HTTPS。
4. `PANOPTES_ALLOW_INSECURE_MODEL_URLS=0`、`PANOPTES_ALLOW_LOCAL_MODEL_URLS=0`；
   如需域名白名单，设 `PANOPTES_MODEL_URL_ALLOWED_HOSTS`。
5. `PANOPTES_TRUST_PROXY_HEADERS=1` 仅在请求确实经过可信反代时使用；直连暴露时必须为 0。
6. `PANOPTES_BIND_ADDR=127.0.0.1`（默认）；`MINIO_CONSOLE_BIND=127.0.0.1`（默认）。
7. 镜像固定到 digest；定期跑 `pip-audit` 与 Trivy（CI 已配置）。
8. `PANOPTES_EXPOSE_INTERNAL_DOCS=0`（默认）；`/web` 静态挂载已按扩展名白名单收口。
9. 备份目录加密并离线保管；恢复时数据库与 `secret.key.enc` 必须成对还原。
10. 设置监控：`/api/health/live`、`/api/health/ready`、队列积压、模型调用失败率。

## 密钥注入与多副本（056 US5）

- **三钥来源优先级**：`env > *_KEY_FILE > 预存文件`。`PANOPTES_JWT_KEY`/`PANOPTES_MEDIA_KEY` 为
  base64(32 字节)（与文件内容同编码）；`PANOPTES_SECRET_KEY` 为 Fernet key 字符串（`secret.key` 是 raw
  Fernet 字节，编码不同，勿混用）。可选 `*_KEY_FILE` 供 KMS/secret 挂载。
- **物化**：env/KEY_FILE 注入的钥启动时物化到 `var/*.key`（0600），保持 vault 备份/成对还原口径不变。
- **日志纪律**：只记密钥**来源**（env/key_file/file），绝不记密钥值。
- **多副本 fail-fast**：生产 AND `PANOPTES_REPLICAS>1` ⇒ 三钥必须 env/预存注入，**禁止自动生成**
  （副本间无法互相发现，启动即拒绝）。单副本开发保留自动生成（不破坏升级路径）。
- **恢复门控**：`PANOPTES_RESUME_LEADER` 仅 leader 副本恢复 pending run，防双副本重复恢复。
- 非法注入值（错误 base64/非 32 字节/非法 Fernet）诚实报错，不静默生成。

## 已知残余风险（如实列出）

- **DNS rebinding**：请求前会解析并拒绝私网地址，但解析与连接之间仍有极短窗口；
  高安全部署应配合出口代理/域名白名单（`PANOPTES_MODEL_URL_ALLOWED_HOSTS`）。
- **单节点**：未接 Redis 时限流是进程内内存；多副本会漂移。compose 默认已接 Redis。
- **无 MFA/SSO/密码找回**：M3 范围外；高安全租户应放在企业 SSO 网关后。
- **JWT 72h 无刷新**：改密/停用通过 `token_epoch` 立即失效；缩短 TTL 需评估轮询体验。
- **前端 `innerHTML`**：已有 `esc()` 转义与 CSP 兜底，但并非所有路径都做过 DOM XSS 形式化审计。
- **默认管理员引导**：生产已 fail-fast 拒绝默认口令；本地开发仍保留默认值。
