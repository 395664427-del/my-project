# 部署与运维契约（003）

**Feature**: 003-platform-backend | **Date**: 2026-10-20 | **Plan**: [plan.md](../plan.md) | **Storage**: [storage.md](storage.md)

本文件规定 docker compose 栈的服务、端口、卷、环境变量、健康检查、启动顺序、TLS、备份/恢复与单节点边界。目标是 SC-003：干净机器一键起栈，连续 3 次冒烟通过。

## 1. 服务拓扑

```text
browser / integrator
        │
   ┌────▼────┐        ┌──────────┐
   │ caddy   │───────▶│ api      │
   │ (可选)  │        │ FastAPI  │
   └─────────┘        └──┬───┬───┘
                         │   │
             ┌───────────▼┐ ┌▼──────────┐
             │ postgres   │ │ minio     │
             │ 关系库      │ │ 对象存储   │
             └─────┬──────┘ └─────┬─────┘
                   │              │
             ┌─────▼──────────────▼─────┐
             │ worker（独立任务执行）     │
             └──────────────────────────┘
```

| 服务 | 镜像/命令 | 作用 |
|---|---|---|
| `migrate` | 同 api 镜像；`python -m panoptes.platform migrate` | 一次性迁移；成功后退出 |
| `db` | `postgres:16-alpine` | 关系库 |
| `minio` | `pgsty/silo:latest server /data --console-address ":9001"`（`MINIO_IMAGE` 可覆盖） | S3 兼容对象存储；官方 `minio/minio` 镜像已下架 |
| `api` | `python -m panoptes.platform serve --host 0.0.0.0 --port 8080` | 网关、静态站点、OpenAPI |
| `worker` | `python -m panoptes.platform worker --workers 2` | 领取并执行任务 |
| `caddy` | `caddy:2-alpine`（profile `tls`） | HTTPS 终止/反代 |
| `gc` | `python -m panoptes.platform gc --apply`（profile `ops`） | 手动/定时清理 |

## 2. 端口

| 服务 | 宿主端口 | 说明 |
|---|---|---|
| api | `8080` | HTTP；生产由 caddy/外部反代暴露 443 |
| caddy | `80`, `443` | 可选 TLS profile |
| minio | `9000`（API）、`9001`（Console） | 仅开发暴露；生产不暴露 Console |
| db | 不暴露 | 排障时用 `--profile debug` 临时映射 5432 |

## 3. 卷

| 卷 | 挂载 | 内容 |
|---|---|---|
| `pgdata` | `db:/var/lib/postgresql/data` | 关系库 |
| `miniodata` | `minio:/data` | 对象 |
| `panoptes_data` | `api`/`worker:/data` | `secret.key`/`jwt.key`/`media.key`、`progress/`、本地 scratch、`backups/` |
| `caddy_data` | `caddy:/data` | 证书/ACME |
| `caddy_config` | `caddy:/config` | Caddy 配置缓存 |

`panoptes_data` 必须由 api 与 worker **共享**：进度 JSONL、密钥、本地 scratch 都在这里；对象存储负责持久产物。

## 4. 环境变量

### 4.1 平台

| 变量 | 默认 | 说明 |
|---|---|---|
| `PANOPTES_VAR_DIR` | `/data` | 密钥/进度/备份/本地 scratch |
| `PANOPTES_DB_URL` | 空 | `postgresql://user:pass@db:5432/panoptes`；空 = SQLite |
| `PANOPTES_STORAGE` | `local` | `local` / `s3` |
| `PANOPTES_HOST` / `PANOPTES_PORT` | `0.0.0.0` / `8080` | 容器内监听 |
| `PANOPTES_TOKEN_TTL_HOURS` | `72` | JWT 有效期 |
| `PANOPTES_MAX_UPLOAD_MB` | `512` | 单文件上限 |
| `PANOPTES_TASK_CONCURRENCY` | `4` | 每 worker 进程的引擎并发 |
| `PANOPTES_TENANT_CONCURRENCY` | `2` | 单租户运行中任务上限 |
| `PANOPTES_ENGINE_TIMEOUT_S` | `3600` | 单任务超时 |
| `PANOPTES_RETENTION_DAYS` | `0` | 默认保留；示例 30 |
| `PANOPTES_VIDEO_RETENTION_DAYS` | `0` | 默认保留至用户删除 |
| `PANOPTES_RATE_LIMIT_PER_MIN` | `60` | 租户/用户/Key 默认速率 |
| `PANOPTES_RATE_LIMIT_BURST` | `10` | 令牌桶容量 |
| `PANOPTES_EMBEDDED_WORKER` | `1`（本地）/`0`（compose） | 是否在 API 进程内跑 worker |
| `PANOPTES_KEEP_LOCAL_ARTIFACTS` | `0` | 同步后是否保留本地产物 |
| `PANOPTES_DEFAULT_LANG` | `zh` | 平台默认语言 |
| `PANOPTES_ALLOW_USER_CONFIG` | `1` | 是否允许用户自配模型 |
| `PANOPTES_ALLOW_SYSTEM_MODELS` | `1` | 是否允许系统默认模型 |
| `PANOPTES_ALLOW_LOCAL_GATEWAY` | `0`（compose） | 是否允许读本机 CLI 网关 |
| `PANOPTES_ADMIN_USER` / `PANOPTES_ADMIN_PASSWORD` | `jamespang` / 内置 | 首次引导；生产必须覆盖 |
| `PANOPTES_DOMAIN` | 空 | caddy 自动 HTTPS 域名；空则 HTTP |
| `PANOPTES_LOG_LEVEL` | `info` | `debug` 不含凭证 |

### 4.2 基础设施

| 变量 | 说明 |
|---|---|
| `POSTGRES_DB` / `POSTGRES_USER` / `POSTGRES_PASSWORD` | db 初始化 |
| `MINIO_ROOT_USER` / `MINIO_ROOT_PASSWORD` | MinIO 管理员；应用用独立最小权限账号更佳 |
| `PANOPTES_S3_ENDPOINT` / `_REGION` / `_BUCKET` / `_ACCESS_KEY` / `_SECRET_KEY` / `_USE_SSL` / `_PATH_STYLE` | 见 [storage.md](storage.md) §1 |

`.env.example` 只含占位符；`.env` 必须 `.gitignore`。生产建议用 Docker secrets/外部 secret manager 注入，而不是把真实值写进 compose。

## 5. 健康检查与启动顺序

```text
db healthy ─┐
minio healthy ─┼─▶ migrate（成功退出）─▶ api healthy ─▶ caddy
               └─▶ worker（依赖 migrate/db/minio）
```

| 服务 | 健康检查 |
|---|---|
| db | `pg_isready -U $POSTGRES_USER -d $POSTGRES_DB` |
| minio | `curl -f http://localhost:9000/minio/health/live`（镜像无 curl 时用 `mc ready local`） |
| api | `python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/api/health/ready').status==200 else 1)"` |
| worker | `pgrep -f 'panoptes.platform worker'`（进程存活）；业务就绪由 api 的 `ready` 检查心跳 |
| caddy | 可选 `caddy validate --config /etc/caddy/Caddyfile` |

- `api` 的 `/api/health/ready` 检查 DB、对象存储、worker 心跳（30s 内）。
- worker 心跳写 `worker_heartbeats`；租约时间用 **DB `now()`**，不依赖容器时钟。
- 迁移失败 → `migrate` 非 0 → api/worker 不启动；错误日志不含凭证。

## 6. TLS（FR-047）

- 默认：仅 HTTP，供本地/内网。
- 一键 HTTPS：`docker compose --profile tls up -d`，设置 `PANOPTES_DOMAIN`；Caddy 自动申请/续期。
- 既有反代：把 `api:8080` 暴露给上游，转发 `Host`、`X-Forwarded-Proto`、`X-Forwarded-For`；uvicorn 需 `--proxy-headers --forwarded-allow-ips=<proxy>`（compose 命令中设置）。
- 安全头（Caddy）：HSTS（仅 HTTPS）、`X-Content-Type-Options: nosniff`、`Referrer-Policy`；不添加会破坏 Range 的压缩（视频不压缩）。

## 7. 备份与恢复

```bash
# 备份（api 容器内）
docker compose exec api python -m panoptes.platform backup --note "release-2026-10-20"

# 备份产物在 panoptes_data/backups/<ts>/
# platform.sql / platform.db + secret.key + jwt.key + media.key + objects.jsonl + manifest.json
```

恢复：
1. `docker compose stop api worker`
2. 恢复 DB（`psql < platform.sql`；SQLite 模式替换 `platform.db`）
3. 放回 `secret.key`（必需）、`jwt.key`/`media.key`（可选）
4. `docker compose start api worker`
5. `docker compose exec api python -m panoptes.platform doctor`
6. `python -m panoptes.platform verify-objects --manifest ...`（按清单校验对象存在/哈希）
7. 冒烟：登录、任务、产物、跨租户 404

## 8. 日常运维

```bash
# 环境自检（DB/存储/密钥/双语/ffprobe/模型）
docker compose exec api python -m panoptes.platform doctor

# 清理预演（不删）
docker compose run --rm api python -m panoptes.platform gc --dry-run

# 清理（先确认 dry-run）
docker compose run --rm api python -m panoptes.platform gc --apply

# 迁移本地文件到对象存储（先 dry-run）
docker compose run --rm api python -m panoptes.platform migrate-storage --dry-run
```

- GC 建议每日一次（compose `ops` profile + 宿主 cron/systemd timer）。
- 备份建议每日一次；保留份数由运维决定，平台不自动删备份。
- 日志：容器 stdout/stderr；平台不写含凭证的日志；`engine.out` 在任务 scratch，同步后可按保留策略清理。

## 9. 单节点边界（明确不承诺）

- **单 API 副本**：内存限流器不跨副本；扩容 API 前必须引入 Redis/共享桶，否则限额会翻倍。
- **无 HA**：DB/MinIO/worker 都是单点；主机故障需从备份恢复。
- **无自动扩缩容**：worker 并发固定；任务排队而非动态扩容。
- **无跨主机共享 scratch**：`panoptes_data` 是本地卷；API/worker 必须同主机。跨主机部署需要把进度/scratch 也对象化。
- **时钟**：租约用 DB 时间；容器时钟漂移不影响领取，但日志时间仍取应用时钟。
- **对象存储故障**：上传/产物同步 503；已存在产物仍可按对象键读取（若对象存储可达）。ready 会失败，编排应告警。

## 10. 安全清单（部署前）

- [ ] `.env` 不在版本库；镜像不含 `.env`/密钥/备份。
- [ ] `secret.key`/`jwt.key`/`media.key` 权限 0600，仅在 `panoptes_data`。
- [ ] MinIO/S3 桶私有；应用账号最小权限（Get/Put/Delete/ListBucket 限定前缀）。
- [ ] DB 不暴露公网；强口令；仅 api/worker 可连。
- [ ] `PANOPTES_ADMIN_PASSWORD` 已改；默认引导口令不再使用。
- [ ] `scripts/check-secrets.sh` 0 命中；日志抽查无 `pk_`/`sk-`/AK/SK。
- [ ] `PANOPTES_ALLOW_LOCAL_GATEWAY=0`（容器内不应读宿主 CLI 凭证）。
- [ ] TLS 已启用或明确由上游反代终止。
