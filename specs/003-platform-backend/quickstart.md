# Quickstart：003 平台后端验收

**Feature**: 003-platform-backend | **Date**: 2026-10-20 | **Plan**: [plan.md](plan.md)

本文件是**可执行验收指南**：本地零依赖、容器一键栈、隔离/幂等/Range/重启/TTL/密钥扫描。实现细节见 [plan.md](plan.md)、[data-model.md](data-model.md) 与 [contracts/](contracts/)。

## 0. 前置

- Python 3.11+；`ffmpeg`/`ffprobe` 在 PATH。
- Docker + Docker Compose（仅容器验收需要）。
- 仓库根目录执行；本地开发使用 `.venv`。

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev,agent]'   # agent = openjiuwen ReAct 运行时；不装则对话回退单次回答
.venv/bin/python -c "import cv2, fastapi, jwt; print('deps ok')"
ffprobe -version | head -1
```

## 1. 本地开发（SQLite + LocalStorage）

```bash
# 启动平台（默认 127.0.0.1:18898；数据在 var/）
.venv/bin/python -m panoptes.platform serve

# 另一个终端：健康与文档
curl -s http://127.0.0.1:18898/api/health | python -m json.tool
curl -s http://127.0.0.1:18898/api/health/ready | python -m json.tool   # Phase D 后
python -m webbrowser http://127.0.0.1:18898/web/index.html
```

默认引导管理员：`jamespang` / 环境变量 `PANOPTES_ADMIN_PASSWORD`（未设置时使用内置默认，仅本机；生产必须覆盖）。

### 1.1 零 token 冒烟（scan）

`scan` 只跑 P0+L0，不调用模型，适合 CI/本地验证。

```bash
BASE=http://127.0.0.1:18898

# 登录拿 token（也可用 Cookie）；口令从环境变量注入，不写进命令历史/文档
TOKEN=$(curl -s -X POST "$BASE/api/auth/login" \
  -H 'Content-Type: application/json' \
  -d "{\"username\":\"${PANOPTES_ADMIN_USER:-jamespang}\",\"password\":\"${PANOPTES_ADMIN_PASSWORD:?set PANOPTES_ADMIN_PASSWORD}\"}" \
  | python -c 'import sys,json;print(json.load(sys.stdin)["token"])')

# 上传
VID=$(curl -s -X POST "$BASE/api/videos" \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@eval/videos/jilin_tonghua_rear_end.mp4" \
  | python -c 'import sys,json;print(json.load(sys.stdin)["video"]["id"])')

# 提交 scan
TASK=$(curl -s -X POST "$BASE/api/tasks" \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d "{\"video_id\":\"$VID\",\"concern\":\"检查追尾\",\"mode\":\"scan\"}" \
  | python -c 'import sys,json;print(json.load(sys.stdin)["task"]["id"])')

# 轮询（Phase A 后可用 /api/v1/tasks/{id}/progress）
curl -s "$BASE/api/tasks/$TASK" -H "Authorization: Bearer $TOKEN" | python -m json.tool

# 产物
curl -s -o /tmp/report.md "$BASE/api/tasks/$TASK/artifact/report.md" -H "Authorization: Bearer $TOKEN"
head -40 /tmp/report.md
```

期望：任务进入 `succeeded`；`report.md` 有完整正文；`events.json` 与 `player_package.json` 可取回；失败时 `error` 可读，不显示“未检出”。

### 1.2 全流程 analyze（真实模型，产生费用）

先在页面“模型与接入”配置并跑多模态测试，或设置平台网关环境变量；然后：

```bash
curl -s -X POST "$BASE/api/tasks" \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d "{\"video_id\":\"$VID\",\"concern\":\"检查有没有交通事故\",\"mode\":\"analyze\"}"
```

只有 `can_submit_analyze=true` 的账号可用；未配置/未通过多模态测试返回 422，不静默降级。

## 2. 测试与自检

```bash
# 全量（当前 277 项；PG/MinIO 环境变量未设时 3 项 skip）
.venv/bin/python -m pytest tests -q

# 分组
.venv/bin/python -m pytest tests/unit -q
.venv/bin/python -m pytest tests/integration -q
.venv/bin/python -m pytest tests/contract -q            # v1 别名/幂等/进度/用量/Key/语言/媒体

# 需要真实 PostgreSQL / MinIO 时（否则 skip）
PANOPTES_TEST_PG_URL=postgresql://user:pass@127.0.0.1:5432/db \
  .venv/bin/python -m pytest tests -q -m integration_pg
PANOPTES_TEST_S3_ENDPOINT=http://127.0.0.1:9000 \
PANOPTES_TEST_S3_ACCESS_KEY=... PANOPTES_TEST_S3_SECRET_KEY=... \
  .venv/bin/python -m pytest tests -q -m integration_s3

# 密钥字面量扫描（CI 同一脚本）
./scripts/check-secrets.sh

# 平台自检（环境/账号/双语/ffprobe/网关）
.venv/bin/python -m panoptes.platform doctor

# 前端预览 + 真平台 smoke（含 v1 进度/用量/媒体 token/Range）
python3 web/tools/smoke.py
.venv/bin/python web/tools/smoke_platform.py --port 8161
```

## 3. 容器一键栈（PostgreSQL + S3 兼容存储 + worker）

> 官方 `minio/minio` 镜像已于 2026-09-11 从 Docker Hub 下架，Quay 也停止匿名拉取。
> compose 默认改用兼容分支 `pgsty/silo`（S3 API、`MINIO_ROOT_*` 环境变量、9001 控制台一致），
> 可用 `MINIO_IMAGE` 覆盖为 MinIO AIStor 或其他兼容实现，不需要改 compose 其他部分。
>
> 构建镜像建议 Docker VM 内存 **≥12 GB**（apt 安装阶段峰值可达 7 GB；8 GB 会被 OOM 杀掉）；
> 国内网络可设 `APT_MIRROR=mirrors.aliyun.com` 加速构建。

```bash
cp deploy/.env.example deploy/.env
# 编辑 deploy/.env：POSTGRES_PASSWORD、MINIO_ROOT_PASSWORD、PANOPTES_ADMIN_PASSWORD
# 不要把真实 .env 提交到仓库

# 首次构建+启动：脚本按服务串行构建，避免并行 apt 把 Docker VM 打爆
./scripts/up_stack.sh
# 之后只重启/更新容器可直接：
# docker compose -f deploy/compose.yaml up -d

# 就绪（DB + 对象存储 + worker 心跳）
curl -s http://127.0.0.1:8080/api/health/ready | python -m json.tool

# 迁移/自检
docker compose -f deploy/compose.yaml exec api python -m panoptes.platform doctor

# 冒烟：3 轮上传→scan→产物 + 跨租户 404 + 媒体 Range + worker 重启
PANOPTES_ADMIN_PASSWORD='（与 deploy/.env 一致）' ./scripts/smoke_compose.sh --rounds 3
```

期望：
- `migrate` 成功退出，`db`/`minio` healthy，`api` ready，`worker` 运行。
- `/api/health/ready` 三项 `ok:true`。
- S3 控制台 `http://127.0.0.1:9001` 可登录（仅开发暴露）。

### 3.1 HTTPS（可选）

```bash
# deploy/.env 设置 PANOPTES_SITE_ADDRESS=panoptes.example.com
docker compose -f deploy/compose.yaml --profile tls up -d
curl -I https://panoptes.example.com/api/health/live
```

无域名时默认 HTTP；也可放在既有反代后（见 [contracts/deployment.md](contracts/deployment.md) §6）。

## 4. 验收场景

### 4.1 两租户/两用户隔离（SC-001/SC-006）

```bash
# 用两个浏览器会话或两套 token 创建 A/B 用户
# A 上传/提交后，用 B 的 token 访问 A 的 task/video/artifact/media
curl -s -o /dev/null -w '%{http_code}\n' \
  "$BASE/api/tasks/$TASK" -H "Authorization: Bearer $TOKEN_B"
# 期望 404（与不存在不可区分）
```

自动化：`tests/integration/test_platform_api.py` 的隔离用例（扩展为两租户 × 两用户 × 两 Key）。列表中不得出现对方数据。

### 4.2 幂等（FR-021）

```bash
KEY=$(python -c 'import uuid;print(uuid.uuid4())')
BODY="{\"video_id\":\"$VID\",\"concern\":\"检查追尾\",\"mode\":\"scan\"}"

curl -s -D /tmp/h1 -X POST "$BASE/api/v1/tasks" \
  -H "Authorization: Bearer $TOKEN" -H "Idempotency-Key: $KEY" \
  -H 'Content-Type: application/json' -d "$BODY"

curl -s -D /tmp/h2 -X POST "$BASE/api/v1/tasks" \
  -H "Authorization: Bearer $TOKEN" -H "Idempotency-Key: $KEY" \
  -H 'Content-Type: application/json' -d "$BODY"

grep -i 'idempotency-replayed' /tmp/h2   # 期望 true；返回同一 task_id
```

同 Key 改 `concern` → 409 `idempotency_conflict`。

### 4.3 媒体 Range（SC-013）

```bash
curl -s -D - -o /dev/null -H "Range: bytes=0-1023" \
  "$BASE/api/media/$TASK" -H "Authorization: Bearer $TOKEN"
# 期望 206 + Content-Range: bytes 0-1023/<size> + Accept-Ranges: bytes

curl -s -o /dev/null -w '%{http_code}\n' \
  "$BASE/api/media/$TASK" -H "Authorization: Bearer $TOKEN_B"
# 期望 404
```

短时 token：

```bash
curl -s -X POST "$BASE/api/v1/tasks/$TASK/media-token" \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"kind":"annotated"}'
# 用返回 url 直接 curl -I；过期/篡改 404
```

### 4.4 worker 重启/租约（SC-012）

```bash
# 提交一个较长任务后重启 worker
docker compose -f deploy/compose.yaml restart worker

# 等租约过期（默认 60s）后查询
curl -s "$BASE/api/v1/tasks/$TASK/progress" -H "Authorization: Bearer $TOKEN"
# 期望：任务被重排（attempts < max）或 failed(lease_expired)，绝不永久 running
```

### 4.5 保留/GC（FR-039）

```bash
# 预演：只报告，不删
docker compose -f deploy/compose.yaml run --rm api \
  python -m panoptes.platform gc --dry-run

# 设置 tenants.retention_days=30 后，apply 才实际清理
docker compose -f deploy/compose.yaml run --rm api \
  python -m panoptes.platform gc --apply
```

验证：过期任务列表/详情/产物/媒体 404；源视频默认保留；审计保留；dry-run 前后 DB 行数不变。

### 4.6 双语与密钥扫描（SC-004/SC-011）

```bash
.venv/bin/python -m pytest tests -q -k 'bilingual or language'
python3 web/tools/smoke.py                  # 枚举可见字符串，缺翻 0
scripts/check-secrets.sh                    # 仓库/镜像/日志/产物 0 命中
```

### 4.7 OpenAPI 一致性（SC-014）

```bash
curl -s "$BASE/api/openapi.json" | python -m json.tool > /tmp/openapi.json
# 契约测试：所有对外路由都出现；/api 与 /api/v1 两个 server；错误模型齐全
.venv/bin/python -m pytest tests/contract -q
```

### 4.8 备份/恢复（US6）

```bash
docker compose -f deploy/compose.yaml exec api \
  python -m panoptes.platform backup --note "acceptance"

# 产物在 panoptes_data/backups/<ts>/：
# platform.sql + secret.key + jwt.key + media.key + objects.jsonl + manifest.json
```

恢复演练：停 api/worker → 恢复 `platform.sql` → 放回密钥 → 启动 → `doctor` → `verify-objects` → 冒烟。

### 4.9 性能（SC-002，真实模型，费用确认后）

```bash
# 5 段种子视频，逐条 analyze，记录上传→任务→三类产物取回
# 目标：≤15 min/条；启用 SSIM/三元组后中位数 ≤6 min/条；P1 ≤3 min
```

CI 只跑 `scan` 零 token 冒烟；`analyze` 手动执行并记录环境/模型/并发。

## 5. 常见问题

| 现象 | 检查 |
|---|---|
| `ready` 503 `storage_unavailable` | MinIO 是否 healthy；`PANOPTES_S3_*` 是否正确；桶是否已创建 |
| `ready` 503 `worker` stale | worker 是否启动；`panoptes_data` 是否共享；心跳是否写库 |
| 上传 503 | 对象存储不可达；临时目录权限；`PANOPTES_MAX_UPLOAD_MB` |
| 任务永久 `queued` | 租户并发上限；worker 是否领取；`queue_position` |
| 任务 `failed(lease_expired)` | worker 崩溃/心跳超时；查看 `engine.out` 与审计 |
| 媒体 404 | 任务/视频已删；token 过期；对象缺失（`storage_object_missing`） |
| 迁移后旧任务打不开 | 是否执行 `migrate-storage --apply`；`storage_prefix` 是否回填 |
| 中文/英文缺翻 | `messages.py` 新增 code 是否同批补齐；跑双语审计 |

## 6. 完成判据

- 本地全量测试通过；契约/存储/执行器/隔离新增测试通过。
- compose 连续 3 次一键起栈 + 冒烟通过；`ready` 全绿。
- SC-001…SC-014 验证记录齐全；SC-002 真实模型在费用确认后补跑。
- `scripts/check-secrets.sh` 0 命中；双语缺翻 0。
