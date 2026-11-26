# Contract: 部署与密钥治理（056 US2/US5）

**Spec**: FR-009–015 / FR-027–029 / SC-002/005/006 | **Research**: R8/R9/R10
形态：**华为云 ECS + docker compose**（宪法合规）；CCE/K8s 不在 v1（须先修宪）。本契约是部署侧配置/行为约定，非代码 API。

## 1. 三钥注入（FR-027）

| env | 编码 | 对应文件 | 说明 |
|---|---|---|---|
| `PANOPTES_JWT_KEY` | base64(32 bytes) | var/jwt.key | 与文件内容同编码 |
| `PANOPTES_MEDIA_KEY` | base64(32 bytes) | var/media.key | 同上 |
| `PANOPTES_SECRET_KEY` | Fernet key 字符串 | var/secret.key | **raw Fernet 字节，编码不同**（secrets.py:35-46） |
| `PANOPTES_*_KEY_FILE` | 路径 | — | KMS/secret 挂载变体（可选） |

- 优先级 **env > *_KEY_FILE > 文件**；env 存在即跳过自动生成；日志只记来源（env/file）不记值（宪法 VIII）。
- **env 钥启动时物化到 var/*.key（0600）**：保持 vault 备份快照三钥文件与 DB+secret.key 成对还原（SECURITY.md:43）不变。
- `PANOPTES_REPLICAS`（默认 1）：**生产 AND >1 ⇒ 三钥必须来自 env 或预存文件，自动生成 fail-fast**（进既有生产 fail-fast 块 app.py:236-250）；不做 scale 自动探测。
- 单副本开发路径零回归（缺失自动生成保留）。

## 2. 华为云环境模板（FR-009，deploy/huawei/）

`deploy/huawei/.env.huawei.example`（占位符，无真实值）+ 双语部署指引 `deploy/huawei/README.md`：

```bash
# 数据面（托管服务替换自建）
PANOPTES_DB_URL=postgresql://<user>:<pwd>@<rds-host>:5432/<db>?sslmode=require
PANOPTES_S3_ENDPOINT=https://obs.<region>.myhuaweicloud.com
PANOPTES_S3_SECURE=1
PANOPTES_S3_REGION=<region>
PANOPTES_S3_PATH_STYLE=0            # virtual-hosted
PANOPTES_S3_BUCKET=<预创建桶>        # ensure_bucket 无 LocationConstraint，桶必须预创建
PANOPTES_S3_ACCESS_KEY=…  PANOPTES_S3_SECRET_KEY=…
# AWS_REQUEST_CHECKSUM_CALCULATION=when_required   # boto3 CRC32 兼容备选（U2 实测决定）
PANOPTES_REDIS_URL=redis://<dcs-or-ecs-redis>:6379/0
# 入口（ELB L7 终结 TLS）
PANOPTES_TRUST_PROXY_HEADERS=1      # 仅当确实经可信 ELB；ELB 不得剥 XFF/X-Forwarded-Proto
PANOPTES_COOKIE_SECURE=auto
PANOPTES_BIND_ADDR=<ECS 私有接口>    # 去 Caddy 时移离 127.0.0.1 + 安全组收口
# 生产纪律（SECURITY.md 清单全项）
PANOPTES_ENV=production
PANOPTES_ADMIN_PASSWORD=…  PANOPTES_BACKUP_PASSPHRASE=…
PANOPTES_ALLOW_INSECURE_MODEL_URLS=0  PANOPTES_ALLOW_LOCAL_MODEL_URLS=0
PANOPTES_MODEL_URL_ALLOWED_HOSTS=<MaaS 域名,…>   # 引导默认；运行时经管理台 UI 改
# 多副本（US5）
PANOPTES_REPLICAS=2
PANOPTES_JWT_KEY=…  PANOPTES_MEDIA_KEY=…  PANOPTES_SECRET_KEY=…   # 统一注入（CSMS/K8s Secret 挂载 *_KEY_FILE）
PANOPTES_RESUME_LEADER=1            # 仅一个副本置 1：reasoning 启动恢复门控（防双副本重复恢复）
PANOPTES_FRAME_CACHE_DIR=/data/cache/frames   # 可逐副本（sha256 键控，miss=重算）
# 权重受控分发
PANOPTES_SMALLMODEL_URL=https://<obs-bucket>.obs.<region>.myhuaweicloud.com/yolox_s.onnx   # 同一 sha256 门
# 构建（SWR）
APT_MIRROR=mirrors.huaweicloud.com
PIP_INDEX_URL=<国内 pip 镜像>        # Dockerfile 新 build arg
```

compose 华为 profile（`deploy/huawei/compose.huawei.yaml` override）：去 db/minio/minio-init；`panoptes_data` 用 SFS/Turbo 共享卷（RWX）；redis 保留或 DCS；api/worker/migrate/gc 加 `deploy.resources.limits`；全部镜像 digest 固定；worker healthcheck 升级心跳新鲜度（health.py 既有 DB 心跳，无需新端点）。

## 3. 多副本语义（FR-028/029）

- **必须共享**（SFS /data）：三钥（或统一 env）、progress/、tasks/ run 目录、recipe_overrides/、上传 staging。DB+OBS 本就共享真相。
- **可逐副本**：帧缓存（PANOPTES_FRAME_CACHE_DIR）。
- **SSE**：唯一端点 `/api/agent/runs/{id}/events`；持久 run 已 DB 流式（跨副本安全）；legacy run 进程内总线 → **ELB sticky session（cookie/source-IP）必须**；无 sticky 时 legacy SSE 重连只收心跳、事件静默丢——文档+测试如实声明此边界（不宣称"多副本 SSE 已实现"）。
- **启动恢复**：`PANOPTES_RESUME_LEADER` 门控（仅 leader 副本恢复 pending reasoning run）；worker 队列领取 DB 租约本就跨副本安全（FOR UPDATE SKIP LOCKED）。
- **限流/锁定**：Redis 共享（compose 默认注入）；缺失退化进程内会漂移——如实声明。
- ⚠ ELB 空闲超时 > SSE 心跳（总线 15s/持久 5s）；SFS 并发写语义、ELB persistence 真实验证（U4/U5）。
- 2 副本基线（provisional）：跨副本登录/媒体 token/队列领取/限流/锁定一致性 + SSE sticky 重连实测，落 validation。

## 4. 镜像与权重（FR-012/013/014）

- Dockerfile extras：`.[storage,agent,redis,perception,retrieval]`（onnxruntime 进镜像，YOLOX 快路径可用）；**排除 embeddinggemma/torch**（GB 级）；语义检索经能力目录诚实降级（FR-013），词法/legacy-ONNX 保留。
- 权重：`fetch_smallmodel.sh` URL env 覆盖 + **同一 sha256 门** + 原子 mv；OBS 托管（公读或预签名）；许可审查记录（YOLOX 许可未载明 → 部署前审，关联债 D-5/D-7）。
- 能力声明：容器内降级项（无嵌入权重/无检测权重时）100% 经 `/api/agent/capabilities` + 界面声明含原因（SC-006）。
- GC：宿主 cron/systemd timer `docker compose run --rm gc … gc --apply`（RETENTION_DAYS>0）；dry-run 默认保留。
- 重验（FR-011）：`scripts/smoke_compose.sh` ×3 轮 + worker 重启 + down/up 产物 SHA-256 一致，对当前 HEAD（055 已提交）；华为真实环境同脚本对 ELB HTTPS BASE_URL 重跑（U2–U7 BLOCKED 诚实）。

## 5. 健康与探针

- `/api/health/live` / `/api/health/ready`（既有）映射 ELB 健康检查；ready=DB+存储+worker 心跳≤30s（health.py:41-83）。
- ⚠ 聚合心跳一个新鲜掩盖第二个死亡 worker（逐 worker 检查=v2，文档声明）。