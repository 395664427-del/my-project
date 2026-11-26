# Phase 0 Research: 056 华为云部署就绪整改

**Date**: 2026-11-24 | **Plan**: [plan.md](plan.md) | **Spec**: [spec.md](spec.md)
**方法**: 四路只读研究代理（upload / account-model / deploy / gates）核实接线点，全部静态检查，未运行服务、未构建镜像、未读取密钥。⚠ = 需真实环境验证项（华为环境/MaaS 网关未提供，BLOCKED 诚实）。

---

## R1 上传管线接线（US1 / FR-001/003/005/006）

**Decision**: 归一化插入 `POST /api/videos` 的 probe 之后、`storage.put` 之前（[app.py:786→791](../../src/panoptes/platform/app.py)）；MIME 从 ffprobe `format_name` 派生（数据已在现有 `-show_format` 输出中，今天被丢弃）；probe 拆快探（`count_frames=False`，180s 上限）+ 后台精确 count_frames/PTS；入库状态经 `media_meta_json.ingest_status` + `_public_video`（app.py:3710-3729）暴露，可选 `GET /api/videos/{id}/ingest` 镜像任务 progress 模式。

**Rationale**:
- 处理器地图：763-778 流式落 staging（1MiB 块 + `max_upload_mb` 门）→ 784 `probe(tmp, count_frames=True)`（**900s 全解码在请求内**）→ 788-789 video_id/key → 792/817 写死 `content_type="video/mp4"` → 播放 2644 同样写死；本地回退 `guess_type` 按扩展名（media.py:25-27）对伪装容器同样错误。
- `probe()`（[probe.py:51](../../src/panoptes/media/probe.py)）快探回退链 `nb_frames`→`duration×fps`，两者皆缺才报错；`_run`（23-29）**不捕获 `subprocess.TimeoutExpired`** → 裸 500（spec C2），必须包成 `VideoProbeError`。
- 今天**没有** `GET /api/videos/{id}` 详情路由；progress 机制是任务级 jsonl（tasks.py:166）——视频级入库状态走 media_meta_json 最省。
- 前端门禁确认：welcome.js:210 / chat.js:719（`video/*` MIME 或 6 扩展名）；全部视频入口共享同一上传处理器（仅两个 UploadFile 端点：视频 754 / superpod 图像 1574）。
- **047 复用（不重新发明）**：[047/data-model.md:11-19](../047-long-video-tiered-context/data-model.md) 已定义 `timebase_id tb_<16hex>`、`timebase_version=hash(n_frames|fps有理|pts_us)`、`timebase_source ∈ {measured_packet_pts, decoded_pts, verified_cfr, synthesized_fallback}`、VFR 判据（PTS 方差或 `|eff_fps-header_fps|/eff_fps>0.02`）、`ingest_provenance{source_container, remuxed, remux_mode, audio_status, dropped_reason}`；[047/research.md:10-11](../047-long-video-tiered-context/research.md)：非 mp4/mov 且编码兼容 → `-c:v copy -movflags +faststart`；损坏音轨 → `-an`+provenance；remux 后 `avg_frame_rate` 会变 → **必须重探**（047 实测）。`TimeBase.from_pts_us` 已存在（timebase.py:68）；V25 `vfr_json` 已预留（今天恒 `[]`）。

**Alternatives considered**: 归一化放 storage.put 之后（拒绝：先持久化再改写耐久原件键）；信任客户端 MIME（拒绝：FR-005）；上传进度 websocket（拒绝：jsonl+轮询先例已在）。

## R2 解码兼容性与分析副本（US1 / FR-004/008）

**Decision**: 管线指向归一化/分析副本用 **`videos.rel_path`/`storage_key` swap**（原件另存独立对象）；上传门 = `codec_name`/`format_name` 解析 + **cv2 实测 1 帧解码**（经验门，非静态白名单）；不兼容 → H.264 yuv420p 转码分析副本或显式 `capability_gap`。

**Rationale**:
- 全部解码消费点收敛于 `var_dir/rel_path`：任务经 `_materialize_video`（tasks.py:530-558，本地缺失从 S3 重落盘），agent/API 直读 rel_path（agent_runtime.py:2881-2887、app.py:896）。**swap rel_path = 零解码调用点改动**（35 处 cv2.VideoCapture 不动）。
- `opencv-python>=4.9`（full，非 headless，pyproject:9）wheel 自带 FFmpeg videoio 插件，编码集与系统 ffmpeg 不同——⚠ 具体覆盖未实测，**这正是经验门存在的理由**（047 R1 已证 MPEG-PS H.264 过 ffprobe 却坏 cv2/`_parse_fps`）。
- 今天 `codec_name` 在 src 零匹配；`VideoProfile` extra="forbid" 无容器/编码字段（models/profile.py:10-33）→ 加法扩展。
- 顺手修预存缺陷：`media/frames.py:146` `subprocess.run` **无 timeout**（挂死风险）。

**Alternatives considered**: `media_meta_json.analysis_key` 在 `_materialize_video` 内解析（拒绝：所有直读 rel_path 的 agent/API 路径都要改）；静态编码白名单 {h264,mpeg4,vp8,vp9}（拒绝：wheel 构建差异 + MPEG-PS 反例）。

## R3 SSRF 白名单 UI 化 + 华为预设 + 网关无关导入（US3 / FR-016/017/018）

**Decision**:
1. `model_url_allowed_hosts` 加入 `PATCH /api/admin/settings` 允许键集（app.py:3416-3419）；`validate_endpoint` 增可选 `db` 参数，DB `settings` 表值覆盖 env 引导默认（**每次调用读 DB**——唯一能免重启传播到独立 worker 进程与 ReAct 运行时的方案）；审计复用既有 `admin_settings_update`（app.py:3438，append-only，hosts 非密钥）。
2. `PRESETS` 加 `huawei-maas` 条目（kind=openai、双语 label/note、fast/strong 默认经 `_m`）；`_save_profile` 经 `PRESET_BY_ID` 自动拾取，**零处理器改动**。⚠ MaaS 精确 base_url 与在售模型 ID 须对照华为文档核实——预设是"默认值非可用性承诺"（modelconfig.py:10-12），附"拉取可用模型"验证提示。
3. import-local：按 host 匹配预设 base_url；无匹配 → `custom` + **空 fast/strong**，要求管理员拉取/测试，不为未知网关猜模型名（诚实降级）。credentials.py：接受任何含 https base_url+api_key 的 provider section；多匹配返回列表供显式选择；env 优先与不回显纪律不变。

**Rationale**: `validate_endpoint(base_url, settings)` 每次调用读 `settings.model_url_allowed_hosts`（modelconfig.py:79-84），但 `PlatformSettings` 是进程级单例、启动时从 env 构建（config.py:199-200,595-603）；DB 覆盖今天只经 `modelconfig.policy()`（265-275），validate_endpoint 从不查。白名单非空=后缀匹配且命中即跳过私网 IP 检查（85-89，代理 fake-IP 先例）；空=任意公网放行。调用点穿 db：tasks.py:334/340（有 self.db）、agent_runtime.py:6068、modelconfig._post_chat/probe/list_models（512/569/604）。import-local 今天写死 `preset="huoshan"` + 火山模型名（app.py:3197-3204）；CLI 识别只认 `("volceapi","ark.cn-","volces.com")`（credentials.py:27,81,96）。

**Alternatives considered**: PATCH 时改内存 settings 对象（拒绝：worker/其他副本永不见）；`get_settings(refresh=True)`（拒绝：只重读 env）；host→preset 提示表扩火山特征（拒绝：重新引入厂商耦合）。

## R4 客户端能力协商（US3 / FR-019）

**Decision**: `model_profiles` 加法列 `capabilities_json TEXT DEFAULT '{}'`（V36），如 `{"supports_thinking":"auto|yes|no"}`；**不入 models_json/profile_fingerprint**（学习不使视觉测试失效）。`LLMClient.__init__` 接受能力映射：no→永不发 thinking；yes→恒发；auto→现状探测。平台 probe（`_post_chat`）测试时把学习结果持久化到档案 → 子进程启动即预协商。学习降级时**只丢 thinking，不追加 reasoning_effort**（除非能力声明支持）。

**Rationale**: 今天 thinking 注入除非模型在实例级 `_thinking_unsupported` 集合（client.py:66-68,161-166）；400 重试启发式要求 body 含 thinking **且**文案提及思考/thinking/reasoning_effort（183-192）；学习回退还注入 `reasoning_effort:"low"`（166,189）——本身是厂商可选参数，双探测可在拒绝两者的网关上产生第二个 400 被误归因。学习是**每客户端实例内存态**，每个引擎子进程重新探测；`max_retries=0` 路径把探测 400 当 model_error 暴露。probe 路径有重复逻辑（modelconfig.py:522-540 `_REJECTS_THINKING_RE`）。**llm/client.py 不在分发冻结基线**（R13a 确认）。⚠ MaaS 真实 400 文案未验证——兼容宣称前必须真实网关核对。

**Alternatives considered**: 按 gateway_id 缓存能力（拒绝：同 host 异构模型）；纯内存现状（拒绝：每任务重探测）。

## R5 注册限流 + 邀请凭证（US4 / FR-022/023）

**Decision**:
1. 注册限流复用登录模式：`register:ip:{ip}` 令牌桶（同一 RateLimiter，Redis 共享）+ `audit("register", result="rejected")` + `count_recent_register_failures`（克隆 repo.py:1173-1188 的 audit 窗口计数）——**新 action 值，不建新表**（repo 注释明确拒绝"两套事实"）。
2. **新表 `invite_credentials`**（token_hash UNIQUE、tenant_id、role、created_by、expires_at、used_at、revoked_at、redeemed_user_id），不扩展 guest_tokens；原子兑换照抄条件 UPDATE+rowcount 模式（repo.py:1495-1501）；哈希入库、一次性展示、统一 401。注册带有效邀请 → 以 member 加入目标租户；无邀请 → 自助新租户（限流）。

**Rationale**: 注册今天无限流（app.py:589-620），邀请码=裸 tenant id（600-604，可复用可枚举无过期）。**login_attempts 表不存在**——锁定计数走 append-only `audit`（repo.py:1180-1188）+ 内存 IP 桶。guest_tokens.user_id `NOT NULL REFERENCES users`（db.py:125）且读取全 JOIN users（repo.py:1449-1451）；游客兑换返回既有用户铸会话，邀请兑换必须**创建**用户—— nullable user_id + kind 分支会分裂原子性代码与管理台列表助手。开放注册保留（007 FR-015 已交付能力，限流是控制手段不是关闭）。

**Alternatives considered**: guest_tokens 加 kind='invite'（拒绝：schema/语义污染）；新注册计数表（拒绝：audit 先例与"两套事实"禁令）。

## R6 每用户配额（US4 / FR-024）

**Decision**: V36 加法列 `users.storage_quota_bytes INTEGER NOT NULL DEFAULT 0`、`users.max_running_tasks INTEGER NOT NULL DEFAULT 0`（**0=不限**，沿 call_quota 惯例）。用量 = `SELECT COALESCE(SUM(size_bytes),0) FROM storage_objects WHERE user_id=? AND deleted_at IS NULL`（**今天可算，无需计数器**）。上传处理器流式循环内预检 `usage+ projected size`，超额 413 `storage_quota_exceeded` + `quota_reject` 审计。每用户任务上限：claim 查询 JOIN users + 第二个相关 running-count 谓词（双方言）。管理面：user PATCH 键集 + repo.update_user 白名单扩展（非负整数校验镜像租户 PATCH）。V36 补 `idx_storage_user ON storage_objects(user_id)`（今天只有 tenant+task / tenant+video 索引，migrations.py:132-133）。

**Rationale**: users 无配额列（db.py:40-52）；租户配额执行点 submit 门（app.py:1363-1367）+ 子进程前门（tasks.py:169-175）+ 超限标记不中止（454-464）；租户并发在原子 claim 内（repo.py:937-956，PG FOR UPDATE SKIP LOCKED）。storage_objects 带 user_id/size_bytes/deleted_at，上传/产物/会话交付均登记。⚠ 并发上传可越过软 SUM 检查（可接受软执行；严格需事务内预留——v1 软执行+审计，文档声明）。配额展示进 settings 页（今天显示租户 calls，settings.js:117-118）。

**Alternatives considered**: 增量计数器+定期对账（拒绝：两套事实，对照 reconcile_tenant_calls 的复杂度）；租户级存储配额（拒绝：不满足每用户要求）。

## R7 自助改密（US4 / FR-025）

**Decision**: 新 `POST /api/account/password {old_password,new_password}`：principal → verify_password（失败 401 `bad_credentials` 审计 rejected）→ password_problem（min 8）→ `repo.update_user(...,{"password":new})`（**epoch 自动 +1**，repo.py:145-150）→ audit `password_change`（无密钥物质）→ 按 register/login 模式为调用者重发会话（其他设备全部失效，UI 文案必须说明）。加 `password:user:{id}` 桶防旧口令爆破。前端：settings.js gAccount 卡（160-177），替换 `#editProfile` 的"自助修改未接入"注记（settings.editNote:43）为改密表单 + 双语键。

**Rationale**: 今天无 `/api/account/*`；自助仅 `PATCH /api/auth/prefs`（lang）。scrypt hash/verify + password_problem 原语齐备（security.py:33-64）；审计从不记口令（app.py:3275-3277）。密码找回保持管理员中介（007 边界，无邮件服务）。

**Alternatives considered**: `/api/auth/password` 前缀（均可，选 /api/account 与 prefs 语义分组）；复用管理员 PATCH（拒绝：无旧口令验证）。

## R8 三钥注入（US5 / FR-027）

**Decision**: env > file 优先：`PANOPTES_JWT_KEY`/`PANOPTES_MEDIA_KEY` = base64(32 bytes)（与文件内容同编码）、`PANOPTES_SECRET_KEY` = Fernet key 字符串（**注意 secret.key 是 raw Fernet 字节，编码不同**，secrets.py:35-46）；可选 `*_KEY_FILE` 变体供 KMS/secret 挂载。实现于 jwt_secret()/media_secret()（config.py:549-558）与 SecretBox 加载；env 存在即跳过自动生成；日志只记来源（env/file）不记值。**多副本一致性最简诚实规则**：显式 `PANOPTES_REPLICAS` 提示（默认 1）；生产 AND 提示>1 ⇒ 三钥必须来自 env 或预存文件，**禁止自动生成（fail-fast）**——副本间无法互相发现（grep REPLICAS 零命中），不做 scale 自动探测。**env 钥启动时物化到 var/*.key（0600）**，保持 vault 备份/成对还原不变（vault.py:150-164 快照三钥文件；SECURITY.md:43 DB+secret.key 成对还原）。新检查进既有生产 fail-fast 块（app.py:236-250）。

**Rationale**: 今天 `_load_or_create_key`（config.py:529-546）缺失即生成，`O_CREAT|O_TRUNC` 非 compare-and-set——共享卷并发首启有竞态；env 注入消除竞态且适配只读根文件系统。错误 secret.key 已诚实失败（secrets.py:80-83）。

**Alternatives considered**: KMS sidecar 解密器（新运动部件；*_KEY_FILE 已覆盖挂载场景）；DB 钥指纹互检（schema+启动序复杂）；生产恒要求 env（拒绝：破坏单副本升级路径）。

## R9 SSE 与共享状态（US5 / FR-028/029）

**Decision**: v1 = **ELB sticky session + 共享 /data（华为 SFS/Turbo）**，2 副本 provisional 基线。**必须共享**：三钥、progress/、tasks/ run 目录、recipe_overrides/、上传 staging——全部已在 `PANOPTES_VAR_DIR=/data` 下，一个共享挂载即可；DB+OBS 本就是共享真相。**可逐副本**：帧缓存（纯 sha256 键控，miss=重算）经 `PANOPTES_FRAME_CACHE_DIR`。**reasoning 启动恢复必须门控到单副本**（app.py:3520-3531 今天两副本会重复恢复同一 pending run）——`PANOPTES_RESUME_LEADER` 提示或 DB 租约，二选一在 plan 定（选 env 提示：与 REPLICAS 同范式，零 schema）。

**Rationale**: **唯一 SSE 端点** `GET /api/agent/runs/{id}/events`（agent_api.py:2216-2273，显式 Accept 门、Last-Event-ID/after_seq  honored）；**持久 run 已从 DB 流式读**（run_record.compat_events 轮询，2250-2264）——天然跨副本安全；仅 legacy run 走进程内总线（2266）。前端原生 EventSource 自动重连（reasoning-workbench.js:298,315）+ JSON after_seq 轮询回退（api.js:562）。无 sticky 时 legacy run SSE 重连落到空总线副本→只收心跳、事件静默丢——**文档+测试如实声明此边界**。限流已 Redis 共享+诚实内存回退（app.py:119-163）。deployment.md:82 自认"无多副本 SSE"。⚠ ELB 空闲超时须大于 SSE 心跳（总线 15s/持久 5s）；SFS 并发写语义需实测。

**Alternatives considered**: Redis pubsub 扇出（events.py:3-5 已 anticipated，v2 正解，中工作量/风险）；Caddy ip_hash（ELB 在前时应在 ELB 做 sticky）；总线全持久化（最大改动，v1 拒绝）。

## R10 Compose / 华为托管服务（US2 / FR-009–015）

**Decision**:
- **(a) OBS**：`S3Storage` 零代码改动，env 切换：`PANOPTES_S3_ENDPOINT=https://obs.<region>.myhuaweicloud.com`、`SECURE=1`、`REGION=<region>`、`PATH_STYLE=0`（virtual-hosted，代码双支持 storage.py:246）；sha256 本地计算不信任 ETag、无 ACL 调用。⚠ boto3≥1.34 新版 botocore 默认 CRC32 校验和可能被拒（备 `AWS_REQUEST_CHECKSUM_CALCULATION=when_required`）；`ensure_bucket` 的 create_bucket 无 LocationConstraint（251-258）⇒ **桶预创建**；multipart upload_file（275）与 Range GET（298-318）真实 OBS 集成测试。
- **(b) RDS**：移除 db 服务+pgdata；`PANOPTES_DB_URL=postgresql://…?sslmode=require` **今天即可用**（psycopg.connect 原样传 URL，db.py:429，libpq 解析 sslmode）；migrate 的 depends_on db healthy 改可达性等待；pg_dump 同 URL（vault.py:130），postgresql-client 已在镜像。⚠ verify-full+RDS CA 未测。
- **(c) ELB**：L7 终结 TLS；`PANOPTES_TRUST_PROXY_HEADERS=1`（首个 XFF 客户端 IP app.py:3591-3594；cookie auto-Secure 经 X-Forwarded-Proto 3598-3626）；应用自注入安全头（340-346）⇒ **Caddy 可选**；去掉 Caddy 时 api bind 移离 127.0.0.1 到 ECS 私有接口+安全组，ELB 不得剥 XFF/proto。⚠ ELB 空闲超时 > SSE 心跳。
- **(d) 权重**：`URL="${PANOPTES_SMALLMODEL_URL:-<github>}"` 覆盖（env 今天不存在），**同一 sha256 门**（OBS 同字节）；落 /data/models 共享卷；应用解析 var/models/yolox_s.onnx（app.py:3687-3688）。⚠ OBS 对象公读或预签名（curl 过期）；真实下载哈希核对。许可审查记录（YOLOX 许可仓库未载明，关联债 D-5/D-7）。
- **(e) extras**：`.[storage,agent,redis,perception,retrieval]`——perception=onnxruntime>=1.18（YOLOX 快路径）、retrieval=onnxruntime+tokenizers+jieba；**排除 embeddinggemma**（torch/torchvision/sentence-transformers GB 级）；语义检索经能力目录诚实降级，词法/legacy-ONNX 路径保留。⚠ 镜像体积增量真实构建测量。
- **(f) worker 就绪**：**已有 DB 心跳机制**（health.py:19,41-83：ready=DB+存储+心跳≤30s；worker.py:40-48 每 10s 写心跳）——无需新端点；compose worker healthcheck 从 pgrep 升级为心跳新鲜度。⚠ 聚合心跳一个新鲜掩盖第二个死亡（逐 worker 检查=v2）。
- **(g) compose 编辑清单**：digest 固定 postgres/redis/caddy/MINIO_IMAGE/MC_IMAGE 与 Dockerfile 基础镜像；api/worker/migrate/gc 加 deploy.resources.limits；华为 profile 去 db/minio/minio-init、留 redis（或 DCS）、SFS  backed panoptes_data；**GC 定时**：gc 命令默认 dry-run（__main__.py:174-176）+profile ops+restart:no ⇒ 宿主 cron/systemd timer 跑 `docker compose run --rm gc … gc --apply`（RETENTION_DAYS>0），dry-run 默认诚实保留；SWR：构建上下文仓库根、`APT_MIRROR=mirrors.huaweicloud.com`、**新增 PIP_INDEX_URL build arg**（今天 pip index 未参数化）、tag/push swr.<region>.myhuaweicloud.com。
- **(h) 重验**：`scripts/smoke_compose.sh` 已在（107 行：ready→登录→第二租户→ffmpeg 切片→上传→scan→progress→产物 200→跨租户 404→Range 206，×3 轮+worker 重启租约恢复，零模型 token）——对 ELB HTTPS BASE_URL 复用；运行器需 ffmpeg+compose 权限。

**Alternatives considered**: 原生 OBS SDK（新依赖，拒绝）；ECS 自建 MinIO（失去托管耐久性，拒绝）；全量镜像（多 GB，拒绝）；双镜像变体（推迟）。

## R11 格式矩阵语料（US1 / FR-002 / SC-001）

**Decision**: 契约矩阵 = 仓库内种子（eval/videos/ 5 段真实 mp4）经 ffmpeg 合成 ≥20 容器/编码组合（2-5s 夹具，确定性、许可干净、CI 友好）；US1 真实验收 = videoTest 22 段 MPEG-PS（16 HGN+6 KVN，704×576，标称 25fps 实测≈8.5fps VFR，6 段损坏 mp2）+ 15min 4K VFR 样本（**目录已确认存在**，ls-only）。台账 `var/format_matrix/ledger.jsonl`（gitignore，媒体不入 Git，demo_corpus 先例）。

**Rationale**: 本机 ffmpeg 8.1（homebrew）解码器覆盖全 exotic 矩阵：h264/hevc/vp9/av1/mpeg2/mpeg4/msmpeg4/flv1/theora/vc1/wmv1-3/**rv10-40/cook/real_144-288**——系统 ffmpeg 不是瓶颈，**cv2 wheel 才是**（R2 经验门）。var/demo_corpus 273 clips 可作补充真实语料。⚠ ffmpeg 编码器列表未查（合成夹具任务时核实）；mp4_normalized/ 27 文件是既往 remux 实验（ls-only）。

**Alternatives considered**: 下载 exotic 格式数据集（许可门/体积/非确定性，拒绝）；只用 22 段真实素材（拒绝：单一容器家族，无编码广度）。

## R12 V36 溯源 DDL（US1 / data-model 输入）

**Decision**: videos 加法列（可查询）+ timebases V25 加法列 + media_meta_json.provenance（叙事 blob，scene_guard 先例）；原件哈希复用 videos.sha256（**rel_path swap 后恒为原件哈希**；归一化/分析副本哈希在各自 storage_objects 行 kind=normalized_video|analysis_video）。grep 确认无调用方假设 sha256=rel_path 内容哈希。

**Rationale**: 已存在避免重复：media_meta_json（V17，已载 image geo/scene_probe）、sha256/storage_key（V2）、storage_objects.kind/content_type/sha256（repo.py:797-818，上传已登记原件 app.py:814-818）。写入落点：create_video 已接受 media_meta dict（repo.py:470-488）、set_video_path（552-558）、update_video_storage（561-564）；update_video_metadata 白名单仅相机字段 → 新增 update_video_ingest。V25 timebases 缺 timebase_source/stream_duration_s/container_duration_s（047 data-model 已定义）；PTS 复用现有 vfr_json，不建新表。

**Alternatives considered**: 全 JSON 溯源（拒绝：status/MIME 需过滤与列表暴露）；独立 media_provenance 表（拒绝：与 videos 1:1，加法列足够，V33 归 047）。

## R13 门禁与迁移框架（跨故事 / FR-032 / SC-007）

**Decision**: 056 全部编辑面在两个冻结基线之外——**只要不编辑 platform/agent_api.py 与三个 agent 分发模块，无需 baseline 评审**。所有新增放 platform/、media/、llm/、web/；避免 `*Writer`/`*Planner` 类名与通用 writer 动词靠近 agent 目录。V36 单 `if _needs(db,36):` 块 + 双方言 DDL + 守卫 ALTER + `_record`。

**Rationale**:
- **分发冻结符号恰好 3 模块/33 符号**（dispatch-baseline.json，combined dbc4c5f95a060fe5，AST 规范化 sha256-16）：agent.core 6（handle_turn/_should_react_observe/_open_exploration/_explicit_seconds/_scene_domain/_LOOK_QUESTION_RE）、agent.intent_rules 全 22、agent.loop.dispatch 5（dispatch/legacy_label_for_shape/OPS/SPEND_OPS/CONFIRM_CALL_THRESHOLD）。056 编辑面（app.py/modelconfig/config/security/repo/migrations/db/media/*/llm/*/web/*）**全部不在 TARGETS**。
- **mount_agent_api 在 agent_api.py（不在 app.py）**，被 043 架构基线冻结（055 曾显式评审）；app.py 只 import+调用（44,3444-3448）。056 的上传/注册/设置/播放处理器是 app.py 普通闭包，未冻结。
- 架构门禁扫描权威 = 24 个 source_scope 文件（agent/* + models/budget.py + platform/agent_api.py）+ discovery roots agent/{session,loop,reasoning,harness}/evidence；**app.py/repo.py/migrations.py/media/* 不被扫描**，无 wiring 义务。指纹对**已提交 HEAD**计算（--tree HEAD），模式扫描对工作树——未提交编辑可触模式规则但不触指纹漂移。
- 迁移：`_needs(db,N)`=schema_meta 行存在（非水位线，V23/V24 地雷先例）；V34 加法范例（双方言共享 DDL 列表）；列加法走 V30/V31_COLUMNS 守卫 ALTER 模式；**login_attempts 不存在**（R5）；users/guest_tokens/storage_objects 现 schema 已核（R6/R12）；ledger 测试期望幂等/晚到低号仍跑/源码含 `_needs(db,`。
- 测试布局：tests/{unit,contract,integration,regression,...}；integration_pg/integration_s3 marker + skip-if-unset（test_pg_storage.py:20-50 范式）；i18n=STRINGS tuple + registerDict 成对（check_i18n --check）；secrets 扫描已知 topk_ 误报（055 validation:15 预存），056 测试钥带 fake/example 同行；web/tools/smoke.py=Playwright 19 页双语冒烟。
- 056 测试落点：contract→test_upload_format/test_account_hardening/test_model_access；unit→test_media_normalize/test_user_quota/test_invites/test_key_injection_env（+ledger V36 断言）；integration→test_obs_rds/test_compose_reverify/test_two_replica（marker+env 守卫）。

**Alternatives considered**: 编辑 agent_api.py 接配额/邀请进聊天（拒绝：强制基线评审）；归一化逻辑放 agent/（拒绝：进入 discovery 权威）；新顶层测试目录/无 marker 云测试（拒绝：破坏离线 CI）。

---

## 未决项汇总（全部 ⚠ 真实环境验证，BLOCKED 诚实，不阻塞离线实现）

| # | 项 | 阻塞条件 | 离线替代 |
|---|---|---|---|
| U1 | MaaS base_url/模型 ID/400 文案 | 真实 MaaS 网关+Key | 预设附"拉取验证"提示；协商逻辑 mock 契约测试 |
| U2 | OBS CRC32 校验和/multipart/Range | 真实 OBS 桶 | MinIO integration_s3 既有路径 + env 切换契约 |
| U3 | RDS sslmode verify-full + CA | 真实 RDS 实例 | 本地 PG integration_pg + sslmode=require URL 契约 |
| U4 | ELB sticky/空闲超时/XFF 保真 | 真实 ELB | 文档化配置契约 + 本地双副本 nginx 模拟（可选） |
| U5 | SFS 并发写语义 | 真实 SFS | 共享卷契约测试（本地 bind mount） |
| U6 | cv2 wheel 编码覆盖 | 经验门实测（本地可做） | **US1 任务内实测**（合成矩阵逐格式 1 帧解码） |
| U7 | SWR 构建/拉取 + 镜像体积 | 真实 SWR + 构建 | Dockerfile 编辑 + 本地构建测量 |
| U8 | gt_v2 网关切换回归 | 真实网关 | 脚本就绪（scripts/eval_033_gt.py + eval/seed/gt_v2.yaml），BLOCKED exit 诚实 |