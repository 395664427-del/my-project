# 华为云部署指引 / Huawei Cloud Deployment Guide

**056 US2 · T026** | 形态 / Topology: **ECS + docker compose**（宪法技术栈合规；CCE/K8s 不在 v1，须先修宪）
契约 / Contract: [`specs/056-huawei-cloud-readiness/contracts/deployment-contract.md`](../../specs/056-huawei-cloud-readiness/contracts/deployment-contract.md)

> **诚实状态 / Honest status**：本目录是**模板与指引**，尚未在真实华为环境演练。
> T029（SWR 构建/推送、compose.huawei up、ELB/OBS/RDS 实证）**BLOCKED**——缺真实 RDS/OBS/SWR/ELB 环境。
> 未实测项：U2（OBS CRC32/multipart/Range）、U3（RDS verify-full+CA）、U4（ELB sticky/空闲超时/XFF 保真）、
> U5（SFS 并发写语义）、U7（SWR 构建/拉取与镜像体积）。本地 compose 重验（T028）由 lead 在 docker 运行时执行。
> **不得以本地结果冒充华为云实证。**
> This directory ships **templates and guidance only**; no real Huawei Cloud rehearsal has happened.
> T029 is **BLOCKED** on real RDS/OBS/SWR/ELB. Unverified: U2 (OBS CRC32/multipart/Range),
> U3 (RDS verify-full+CA), U4 (ELB sticky/idle-timeout/XFF fidelity), U5 (SFS concurrent writes),
> U7 (SWR build/pull + image size). Local compose re-verification (T028) is run by the lead.
> **Local results must never be passed off as Huawei Cloud evidence.**

---

## 1. 架构映射 / Architecture mapping

| 自建（基础 compose）/ Self-hosted | 华为托管 / Huawei managed | 切换方式 / Switch |
|---|---|---|
| db（PostgreSQL 16） | RDS PostgreSQL 16 | `PANOPTES_DB_URL=postgresql://…?sslmode=require`；db 服务 profile 关闭 |
| minio + minio-init | OBS（S3 兼容） | `PANOPTES_S3_ENDPOINT/REGION/BUCKET`，`PATH_STYLE=0`、`SECURE=1`；**桶预创建** |
| redis | DCS（可选）或 ECS 自建 | `PANOPTES_REDIS_URL`；自建加 `--profile local-redis` |
| caddy（TLS） | ELB L7 终结 TLS | 不启用 tls profile；`PANOPTES_TRUST_PROXY_HEADERS=1` |
| panoptes_data 本地卷 | SFS / SFS Turbo（NFSv3, RWX） | override 的 `volumes.panoptes_data.driver_opts` |
| 本地构建镜像 | SWR digest 固定镜像 | `PANOPTES_IMAGE=swr.…@sha256:…`（override 必填） |

零代码改动：`S3Storage` 与 `Database` 按 env 切换（research R10a/R10b）。
Zero code changes: `S3Storage` and `Database` switch purely by env (research R10a/R10b).

## 2. 前置准备 / Prerequisites

1. **OBS 桶预创建 / Pre-create the OBS bucket**（控制台或 obsutil，区域与 `PANOPTES_S3_REGION` 一致）。
   原因：`ensure_bucket` 的 `create_bucket` **不带 LocationConstraint**，自动建桶会落到默认区域。
   建议独立子用户 AK/SK，仅授本桶 `GetBucketLocation/ListBucket/GetObject/PutObject/DeleteObject`。
   Why: `ensure_bucket` sends no LocationConstraint; auto-create lands in the wrong region.
   Use a dedicated sub-user AK/SK scoped to this bucket.
2. **RDS PostgreSQL 16**：与 ECS 同 VPC；安全组放行 ECS → 5432；连接串带 `sslmode=require`。
   `verify-full` + RDS CA 证书**未实测**（U3）——需要时自行挂载 CA 并验证，不要宣称已支持。
   Same VPC as ECS; SG allows ECS → 5432; URL carries `sslmode=require`.
   `verify-full` + RDS CA is **unverified** (U3).
3. **SFS / SFS Turbo**：与 ECS 同 VPC，记录 NFS 挂载地址（`SFS_ADDR`）。多副本 MUST 共享 `/data`
   （三钥文件、progress/、tasks run 目录、recipe_overrides/、上传 staging）。并发写语义未实测（U5）。
   Same VPC; record the NFS mount address. Replicas MUST share /data (keys, progress, run dirs,
   recipe overrides, staging). Concurrent-write semantics unverified (U5).
4. **ELB**：L7 HTTPS 监听器（证书托管），后端指向 ECS 私有 IP:8080。配置契约见 §6。
   L7 HTTPS listener (managed cert), backend = ECS private IP:8080. Config contract in §6.
5. **SWR**：创建组织（如 `panoptes`），构建机 `docker login swr.<region>.myhuaweicloud.com`
   （临时登录指令经控制台获取；**token 不落日志/仓库**）。
   Create an org; `docker login` on the build machine (token never logged/committed).
6. **ECS**：docker engine + **Docker Compose ≥ 2.24.4**（override 用 `!reset`/`!override` 标签）；
   安全组：8080 只放行 ELB 网段，不对公网开放。
   Docker Compose ≥ 2.24.4 required; SG: 8080 only from the ELB subnet, never public.

## 3. 配置 / Configure

```bash
cp deploy/huawei/.env.huawei.example deploy/huawei/.env.huawei
# 编辑填入真实值（占位符全部替换）。.env.huawei 绝不提交。
# Edit and fill real values (replace every placeholder). NEVER commit .env.huawei.
```

变量全集与编码说明见 [`.env.huawei.example`](.env.huawei.example)（deployment-contract §2 全变量）。
三钥生成（多副本 MUST 统一注入；`PANOPTES_SECRET_KEY` 是 **Fernet 字符串**，与 JWT/MEDIA 的
base64(32 bytes) **编码不同**）：
Full variable set in `.env.huawei.example`. Three-key generation (multi-replica MUST inject the
same values; SECRET is a **Fernet string**, different encoding from JWT/MEDIA base64(32 bytes)):

```bash
python3 -c 'import secrets; print(secrets.token_urlsafe(32))'                          # 口令/passwords
python3 -c 'import secrets,base64; print(base64.b64encode(secrets.token_bytes(32)).decode())'  # JWT/MEDIA
python3 -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'     # SECRET
```

## 4. 构建与推送（SWR）/ Build & push (SWR)

在**构建机**（非 ECS）执行；国内源经 build arg 注入（056 T023）：
Run on the **build machine** (not ECS); China mirrors via build args (056 T023):

```bash
docker build -f deploy/Dockerfile \
  --build-arg APT_MIRROR=mirrors.huaweicloud.com \
  --build-arg PIP_INDEX_URL=https://mirrors.huaweicloud.com/repository/pypi/simple \
  -t swr.<region>.myhuaweicloud.com/<org>/panoptes:<version-tag> .
docker push swr.<region>.myhuaweicloud.com/<org>/panoptes:<version-tag>
# 读取 digest 并填入 .env.huawei 的 PANOPTES_IMAGE（FR-014 digest 固定）：
# Read the digest and set PANOPTES_IMAGE (FR-014 digest pinning):
docker buildx imagetools inspect swr.<region>.myhuaweicloud.com/<org>/panoptes:<version-tag>
# PANOPTES_IMAGE=swr.<region>.myhuaweicloud.com/<org>/panoptes@sha256:<digest>
```

镜像 extras = `.[storage,agent,redis,perception,retrieval]`：onnxruntime 进镜像（YOLOX 快路径可用），
**embeddinggemma/torch 排除**（GB 级）；语义检索经能力目录诚实降级（FR-013，T027 审计）。
镜像体积增量须真实构建测量（U7，未测）。
Extras include onnxruntime (YOLOX fast path); embeddinggemma/torch excluded (GB-scale); semantic
retrieval degrades honestly via the capability catalog. Image-size delta must be measured (U7, pending).

## 5. 启动与冒烟 / Launch & smoke

```bash
# 自建 redis（ECS 单机）/ self-hosted redis:
docker compose --env-file deploy/huawei/.env.huawei \
  -f deploy/compose.yaml -f deploy/huawei/compose.huawei.yaml \
  --profile local-redis up -d
# DCS：去掉 --profile local-redis，PANOPTES_REDIS_URL 指向 DCS。
# DCS: drop --profile local-redis and point PANOPTES_REDIS_URL at DCS.

# 就绪 / readiness:
curl -fsS http://<ecs-private-ip>:8080/api/health/ready

# 冒烟（对 ELB HTTPS 域名；需 ffmpeg；零模型 token）/ smoke via ELB HTTPS (needs ffmpeg, zero tokens):
BASE_URL=https://<your-domain> PANOPTES_ADMIN_PASSWORD=<同 .env.huawei> \
  COMPOSE_FILE=deploy/compose.yaml ./scripts/smoke_compose.sh --rounds 3
```

`smoke_compose.sh` 覆盖 ready→登录→第二租户→上传→scan→进度→产物 200→跨租户 404→Range 206
+ worker 重启租约恢复。华为真实环境重跑属 T029（BLOCKED）。
Covers ready → login → 2nd tenant → upload → scan → progress → artifact 200 → cross-tenant 404 →
Range 206 + worker-restart lease recovery. The real-Huawei rerun is T029 (BLOCKED).

## 6. ELB 配置契约 / ELB configuration contract

- **TLS**：L7 监听器终结 HTTPS；后端 HTTP 到 ECS:8080。应用自注入安全头，Caddy 不需要。
  L7 terminates HTTPS; backend HTTP to ECS:8080. The app injects security headers; no Caddy needed.
- **XFF 保真**：ELB **不得剥离/覆盖** `X-Forwarded-For` 与 `X-Forwarded-Proto`；
  `PANOPTES_TRUST_PROXY_HEADERS=1` 仅在确实经可信 ELB 时设置（直连暴露必须 0）。
  登录限流/审计取首个 XFF 客户端 IP，Cookie `Secure=auto` 依赖 X-Forwarded-Proto。
  ELB must preserve XFF/X-Forwarded-Proto; trust headers only behind the trusted ELB.
- **空闲超时 / Idle timeout**：MUST 大于 SSE 心跳间隔（legacy 总线 15s / 持久 run 5s）——建议 ≥60s。
  超时小于心跳会静默断流。⚠ 真实 ELB 行为未实测（U4）。
  MUST exceed SSE heartbeats (legacy bus 15s / persistent 5s) — recommend ≥60s. Unverified (U4).
- **健康检查 / Health checks**：`/api/health/ready`（200=可接活；DB+存储+worker 心跳≤30s）；
  `/api/health/live` 只答进程存活。
- **sticky session（多副本 MUST）**：legacy run 的 SSE 走进程内总线，重连落到另一副本只收心跳、
  事件静默丢——ELB 必须开 cookie/source-IP 会话保持；持久 run 已 DB 流式，跨副本安全。
  **不宣称"多副本 SSE 已实现"**（契约 §3；实测属 T048）。
  Legacy-run SSE needs ELB sticky sessions; persistent runs stream from DB (cross-replica safe).

## 7. OBS 注意 / OBS notes

- **桶预创建**（§2.1）；`PATH_STYLE=0` virtual-hosted；`SECURE=1`。
- **CRC32**：boto3≥1.34 默认新增请求校验和（CRC32）可能被 OBS 拒绝。模板默认
  `AWS_REQUEST_CHECKSUM_CALCULATION=when_required` 兼容备选；**真实行为以 U2 实测为准**，
  实测后可调整。`tests/integration/test_obs_rds.py` 会记录 botocore 版本与实际校验行为。
  boto3≥1.34 CRC32 checksums may be rejected; the template defaults to the `when_required`
  fallback; real behavior is decided by U2 testing and recorded by the integration test.
- **multipart/Range**：大文件 `upload_file`（multipart）与 Range GET（播放）由集成测试覆盖（§10）。
- sha256 本地计算，不信任 ETag；无 ACL 调用（对象不公开，媒体经短时 HMAC token）。
  sha256 computed locally (ETag untrusted); no ACL calls; media served via short-lived HMAC tokens.

## 8. RDS 注意 / RDS notes

- `sslmode=require` 今天即可用（psycopg 原样传 URL，libpq 解析）。`verify-full`+CA 未测（U3）。
- migrate 服务改为**可达性等待**（≤300s，SELECT 1 每 5s）后执行迁移；迁移幂等加法。
  migrate waits for RDS reachability (≤300s) then runs idempotent additive migrations.
- 队列租约 `FOR UPDATE SKIP LOCKED` 跨副本安全；worker 重启/租约过期自动重排（≤2 次）或如实失败。
  Queue leases are cross-replica safe; expired leases requeue (≤2 attempts) or fail honestly.
- 备份：`pg_dump` 走同一 URL（postgresql-client 已在镜像）；vault 快照三钥文件与 DB **成对还原**。
  pg_dump uses the same URL; vault key files and DB must be restored as a pair.

## 9. 权重受控获取 / Controlled weight fetch

```bash
# 在 ECS 上执行；PANOPTES_VAR_DIR=/data → 落 /data/models 共享卷（应用按 var_dir/models 解析）。
# On ECS; PANOPTES_VAR_DIR=/data lands in the /data/models share (the app resolves var_dir/models).
PANOPTES_VAR_DIR=/data \
PANOPTES_SMALLMODEL_URL=https://<bucket>.obs.<region>.myhuaweicloud.com/yolox_s.onnx \
  bash scripts/fetch_smallmodel.sh
```

- **同一 sha256 门**：OBS 副本必须与 GitHub 原件字节一致（脚本内置 SHA 校验，先 .tmp 后原子 mv）。
  Same sha256 gate: the OBS copy must be byte-identical (built-in SHA check, atomic mv).
- OBS 对象公读或预签名 URL；预签名会过期，**脚本日志只打印去 query 的来源**（签名不落日志）。
  Public-read or presigned URL; logs show only the query-stripped source (signatures never logged).
- **许可审查=待审查（D-5/D-7）**：YOLOX 上游仓库未载明该权重许可；生产部署/离线内嵌前 MUST 完成
  审查（`python scripts/audit_model_licenses.py`）。未审查不得内嵌离线包（US7 许可门）。
  License review is **pending** (debt D-5/D-7): upstream does not state the weight license;
  review before production/offline embedding; unreviewed weights must not enter offline bundles.
- 权重缺失时引擎如实降级（能力接口声明原因），不伪造"未检出"。
  Missing weights degrade honestly with reasons in the capability API.

## 10. 集成测试（OBS/RDS）/ Integration tests

`tests/integration/test_obs_rds.py`（056 T022）：`integration_s3`/`integration_pg` marker +
skip-if-unset env 守卫（镜像 `test_pg_storage.py` 范式）。**无环境时 skip，不伪造**。
同一套 S3 测试经 env 即可对 MinIO（path-style=1）或 OBS（path-style=0, secure=1）运行：

```bash
# OBS（真实桶；测试会写入并清理测试对象）/ OBS (real bucket; tests write+clean test objects):
PANOPTES_TEST_S3_ENDPOINT=https://obs.<region>.myhuaweicloud.com \
PANOPTES_TEST_S3_ACCESS_KEY=<ak> PANOPTES_TEST_S3_SECRET_KEY=<sk> \
PANOPTES_TEST_S3_BUCKET=<pre-created-test-bucket> PANOPTES_TEST_S3_REGION=<region> \
PANOPTES_TEST_S3_SECURE=1 PANOPTES_TEST_S3_PATH_STYLE=0 \
.venv/bin/python -m pytest tests/integration/test_obs_rds.py -q -s
# RDS / RDS:
PANOPTES_TEST_PG_URL='postgresql://<user>:<pwd>@<rds-host>:5432/<test-db>?sslmode=require' \
.venv/bin/python -m pytest tests/integration/test_obs_rds.py -q -s
```

覆盖：桶预创建检查、put/head/Range/delete、CRC32 行为记录（含 when_required 回退）、
multipart（9MiB）+ 中段/尾部 Range、RDS sslmode=require 连接+SSL 状态、迁移、队列租约
互斥/fencing/过期重排、worker 心跳新鲜度（compose healthcheck 同机制）。
Covers bucket pre-creation, put/head/Range/delete, CRC32 behavior recording (incl. fallback),
multipart + mid/tail Range, RDS sslmode=require + SSL status, migrations, lease
exclusivity/fencing/expiry, heartbeat freshness (same mechanism as the compose healthcheck).

## 11. GC 定时 / GC scheduling

默认 dry-run（不删数据）；宿主 cron/systemd timer 显式调度（不在 compose 内偷偷定时）：
Default dry-run; schedule explicitly via host cron/systemd (no silent in-compose timer):

```bash
# 先 dry-run 核对 / dry-run first:
docker compose --env-file deploy/huawei/.env.huawei \
  -f deploy/compose.yaml -f deploy/huawei/compose.huawei.yaml run --rm gc
# 每天 03:30 清理（RETENTION_DAYS>0 才有效；crontab -e）/ daily 03:30 (needs RETENTION_DAYS>0):
30 3 * * * cd /path/to/repo && docker compose --env-file deploy/huawei/.env.huawei \
  -f deploy/compose.yaml -f deploy/huawei/compose.huawei.yaml \
  run --rm gc python -m panoptes.platform gc --apply >> var/log/gc-cron.log 2>&1
```

## 12. 多副本（US5 预览）/ Multi-replica (US5 preview)

详细文档与基线属 T047/T048（后续任务）；本模板已预留：
Detailed docs/baseline belong to T047/T048; this template already provides:

- `PANOPTES_REPLICAS=2` + 三钥统一注入（缺失时生产 fail-fast，禁止逐副本自生成）。
  Uniform three-key injection (production fail-fast otherwise).
- `PANOPTES_RESUME_LEADER`：**仅一个**副本置 1（reasoning 启动恢复门控）。
  Exactly one replica sets 1 (startup-resume gate).
- SFS 共享 `/data`（必须共享清单见契约 §3）；帧缓存可逐副本。
  SFS-shared /data (mandatory-share list in contract §3); frame cache may be per-replica.
- ELB sticky session MUST（legacy SSE 边界见 §6）；Redis/DCS MUST（限流共享）。
  ELB sticky required (legacy SSE boundary in §6); Redis/DCS required.
- ⚠ 2 副本一致性基线 provisional，未实测不得宣称"支持多副本"。
  The 2-replica baseline is provisional; no "multi-replica supported" claim before real testing.

## 13. SECURITY.md 生产清单映射 / Production checklist mapping

| # | SECURITY.md 清单项 / item | 华为模板落点 / where satisfied |
|---|---|---|
| 1 | `PANOPTES_ENV=production` | `.env.huawei.example` 固定 production；fail-fast 纪律不放宽 |
| 2 | 必填且不复用口令 | RDS 口令/OBS SK/管理员口令/备份 passphrase 各自独立 `<占位符>`；db/minio 占位不复用 |
| 3 | Cookie Secure=auto + 全流量 HTTPS | ELB L7 终结 TLS；`PANOPTES_COOKIE_SECURE=auto` + XFF/proto 保真（§6） |
| 4 | 模型 URL 纪律 | `ALLOW_INSECURE/LOCAL_MODEL_URLS=0`；`MODEL_URL_ALLOWED_HOSTS` 引导+管理台 UI |
| 5 | TRUST_PROXY_HEADERS 仅可信代理 | =1 仅当经可信 ELB；直连暴露必须 0（§6） |
| 6 | 绑定收口 | `PANOPTES_BIND_ADDR=<ECS 私有 IP>` + 安全组只放行 ELB；无 MinIO 控制台 |
| 7 | 镜像 digest 固定 | 基础镜像/postgres/redis/caddy/silo 已 digest；`PANOPTES_IMAGE` SWR digest 必填 |
| 8 | EXPOSE_INTERNAL_DOCS=0 | 模板固定 0 |
| 9 | 备份加密+成对还原 | `PANOPTES_BACKUP_PASSPHRASE` 必填；RDS 快照/vault 三钥成对（§8） |
| 10 | 监控 | ELB 健康检查 ready/live；worker DB 心跳 healthcheck；队列积压/模型失败率接 CES（运维侧） |

## 14. 监控与已知边界 / Monitoring & known boundaries

- `/api/health/ready` = DB + 存储 + worker 心跳 ≤30s；任一失败 503 并在 `checks` 写明原因。
- worker healthcheck（056 T024）= DB 心跳新鲜度（复用 health.py，探针不跑迁移）。
  **聚合口径边界**：取最新一拍——一个新鲜 worker 会掩盖第二个死亡 worker；逐 worker 检查=v2。
  Aggregate-bbeat boundary: one fresh worker can mask a second dead one; per-worker checks = v2.
- SFS 并发写语义（U5）、ELB sticky/空闲超时（U4）、OBS CRC32（U2）、RDS verify-full（U3）、
  SWR 体积（U7）均未实测——演练（T029）时逐项记录，缺环境 BLOCKED 诚实。

## 15. 文件清单 / Files

- [`compose.huawei.yaml`](compose.huawei.yaml) — override（去 db/minio/minio-init、SFS 卷、limits、SWR 镜像、DCS/redis profile）
- [`.env.huawei.example`](.env.huawei.example) — 占位符模板（deployment-contract §2 全变量）
- 本 README — 双语指引（T047 将追加多副本详细文档；同文件串行）