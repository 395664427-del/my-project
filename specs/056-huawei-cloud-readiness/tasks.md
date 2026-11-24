---
description: "Task list for 056 huawei-cloud-readiness implementation"
---

# Tasks: 华为云部署就绪整改（056-huawei-cloud-readiness）

**Input**: Design documents from `/specs/056-huawei-cloud-readiness/`
**Prerequisites**: [plan.md](plan.md)、[spec.md](spec.md)（7 US / 42 FR / 10 SC）、[research.md](research.md)（R1–R13 + U1–U8）、[data-model.md](data-model.md)（V36 + §7 安装器/分发资产）、[contracts/](contracts/)（4 schema + 6 契约）、[quickstart.md](quickstart.md)
**Tests**: 包含——规格明确要求契约测试（SC-001/004/007）与门禁；沿仓库 pytest 分层与测试先行惯例。
**Organization**: 按用户故事分组，每故事可独立实现/测试/交付。

## Format: `[ID] [P?] [Story] Description`

- **[P]**: 可并行（不同文件、无未完成依赖）
- **[Story]**: 所属用户故事（US1–US6）；Setup/Foundational/Polish 无故事标签
- 每个任务含确切文件路径

## Path Conventions

单项目：`src/panoptes/`（后端）、`web/`（零构建前端）、`tests/`（unit/contract/integration/regression）、`scripts/`、`deploy/` 于仓库根。迁移框架 `src/panoptes/platform/migrations.py`（`_needs` 逐版本判定，V36 按 V34/V35 模板）。**宪法 X 纪律：不编辑 `platform/agent_api.py` 与 agent 分发三模块（core/intent_rules/loop.dispatch）；新增避免 `*Writer`/`*Planner` 命名。**

---

## Phase 1: Setup（共享基础设施）

**Purpose**: 055 提交前置、V36 迁移、共享双语键——多故事共享前置。

- [X] T001 055 工作树收口提交（FR-011 前置/E6）：**scoped git add（禁 `git add -A`，AGENTS.md 纪律）** → `ruff check src tests` + `pytest tests/unit -q` + `dispatch_fingerprint.py --check` + `check_i18n.py --check` + `check-secrets.sh` 全过 → 提交（信息含 055 收口与 63/65 状态） in git worktree（specs/055 + src/panoptes/agent/session/region_* 等 055 编辑面）— 完成 2026-11-24 commit 36bd301：实际收口 240 文件（055 + Video Arts 品牌 + 056/057 规格；prototypes/品牌概念稿/test_dbg_055 草稿未入库）；架构台账显式评审 count_growth=0、wiring 8/8、dispatch dbc4c5f9 不变；unit 仅 2 项预存/环境性失败（053 roi_too_large、沙箱 memory_limit 计时）非本批引入，repository_baseline 提交后转绿
- [X] T002 [P] V36 迁移：单 `if _needs(db,36):` 块 + `_record`（users.storage_quota_bytes/max_running_tasks ×2、invite_credentials 新表、videos 溯源 ×7、timebases ×3、model_profiles.capabilities_json、idx_storage_user；双方言 DDL + 守卫 ALTER，字段/状态机见 data-model.md §2） in src/panoptes/platform/migrations.py
- [X] T003 [P] V36 schema/幂等测试：re-apply applied==[]、晚到低号仍跑、双方言一致、`_needs(db, 36)` 守卫、旧行默认值（ingest_status=ready/quota=0 不回填） in tests/unit/test_migrations_version_ledger.py（扩展）
- [X] T004 [P] 共享双语键成对新增（STRINGS key:(zh,en) + 前端 registerDict）：upload 错误细化（video_unreadable 原因类别/probe_dependency_missing）、storage_quota_exceeded、register_rate_limited/register_locked、invite_invalid、改密/其他设备退出文案、allowlist 安全提示、ingest_status 枚举、huawei-maas 预设 label/note（contracts 错误表全集） in src/panoptes/i18n/strings.py + web/app/i18n.js — 完成：API 错误码/通知落 platform/messages.py（ERRORS+NOTICES，audit 113 ok），UI 键落 strings.py _CLOUD_STRINGS（check_i18n 720 missing=0）+ i18n.js registerDict（node audit 346 ok 无重复）

---

## Phase 2: Foundational（阻塞前置）

**Purpose**: 三钥注入与密钥治理（US2 部署模板 + US5 多副本共享前置）；架构守卫。US1/US3/US4 仅需 Setup 即可开始。

**⚠️ CRITICAL**: US2/US5 须待本阶段完成；US1/US3/US4 可在 Setup 后独立开始。

- [X] T005 [P] 密钥注入契约/单元测试：env>*_KEY_FILE>file 优先、jwt/media base64(32B) vs secret Fernet 编码差异、env 钥物化 var/*.key 0600（vault 成对还原不变）、PANOPTES_REPLICAS>1 生产禁自动生成 fail-fast、日志只记来源不记值、单副本开发自动生成保留 in tests/unit/test_key_injection_env.py
- [X] T006 三钥 env/*_KEY_FILE 注入 + PANOPTES_REPLICAS/RESUME_LEADER 配置 + 生产 fail-fast 扩展（jwt_secret/media_secret/SecretBox 加载；env 存在跳过自动生成；物化 0600；新检查进既有 problems 块） in src/panoptes/platform/config.py + src/panoptes/platform/secrets.py + src/panoptes/platform/app.py:236-250（依赖 T005）
- [X] T007 [P] 架构守卫单测：断言 056 新增模块（normalize/quota/invite 助手）不声明第二权威 Writer/RunStore/Planner、不触碰分发冻结符号、命名纪律（无 *Writer/*Planner）；platform/media/llm 在扫描权威外仍守约 in tests/unit/test_056_architecture_guard.py

**Checkpoint**: 基础就绪——US1/US3/US4 可独立交付；US2/US5 可开始。

---

## Phase 3: User Story 1 - 通用视频格式上传与入库归一化 (Priority: P1) 🎯 MVP

**Goal**: 任意入口上传任意常见格式不再被前端门禁拦截；真实容器识别 + 无损归一化 faststart + provenance；cv2 经验门 + 分析副本；真实 MIME；快探 + 后台计数；三源时基 <0.1s；不可解码双语诚实拒绝零裸 500。**承接 047 US1 T005–T012，偿还宪法 CRITICAL 债（D1）。**

**Independent Test**: 格式矩阵语料（≥20 容器合成 + 22 段真实 MPEG-PS + 4K VFR）逐格式上传：台账 100% 落记录；MPEG-PS 伪装 .mp4 + 损坏 mp2 归一化后可播、三口径 <0.1s；mkv/webm 真实 MIME；损坏/缺 ffprobe → 422/503 双语（quickstart §1）。

### Tests for User Story 1

- [X] T008 [P] [US1] 归一化单测（确定性 fixture 门）：决策树 asis/remux/transcode/capability_gap/rejected 五分支、provenance 合 media-provenance.schema.json、损坏音轨 -an + dropped_reason、原件哈希不变、remux 后重探、cv2 经验门 mock、本地 CPU 成本记录 in tests/unit/test_media_normalize.py
- [ ] T009 [P] [US1] 上传格式契约测试：accept-any（无扩展名白名单）、真实 MIME 登记/播放（禁 video/mp4 写死）、422 原因类别/503 依赖缺失/413 超限、ingest_status 状态机、后台 count 进度、Range 206 真实 MIME、跨用户/不存在同形 404 不变 in tests/contract/test_upload_format.py

### Implementation for User Story 1

- [X] T010 [US1] probe 升级（047 T008 承接）：format_name/codec_name 表面化（现有 ffprobe 输出零额外子进程）、`_run` TimeoutExpired→VideoProbeError（修 C2 裸 500）、快探 count_frames=False 回退链/后台精确 count 拆分、三源 PTS 交叉校准 + TimeBase.from_pts_us（VFR>2% 禁线性估算）；VideoProfile 加法 container/codec 字段 in src/panoptes/media/probe.py + src/panoptes/models/profile.py（依赖 T008/T009 先 FAIL）
- [X] T011 [US1] 归一化器新增（047 T007 承接）：真实容器识别、cv2 实测 1 帧经验门（非静态白名单）、`-c:v copy -movflags +faststart` remux、损坏音轨 `-an`、不兼容→H.264 yuv420p 分析副本或 capability_gap、provenance blob（047 ingest_provenance 扩展）、原件保留 in src/panoptes/media/normalize.py（新文件；依赖 T010）
- [X] T012 [P] [US1] 解码超时守卫（预存缺陷）：decode_frames subprocess.run 加 timeout + 诚实错误归因 in src/panoptes/media/frames.py:141-148
- [ ] T013 [US1] repo 入库助手：update_video_ingest（溯源列写入）、后台 count n_frames/duration_s 更新助手、create_video provenance 透传、storage_objects kind=normalized_video/analysis_video 登记助手 in src/panoptes/platform/repo.py（依赖 T002）
- [ ] T014 [US1] 上传处理器接线：归一化插入 probe 后/storage.put 前（786→791）、真实 MIME 替换 792/817/2644 三处写死 + media.py guess_type 回退修正、快探限时 + 后台 count 作业、ingest_status 落 media_meta_json、rel_path/storage_key swap 指向分析就绪文件（原件对象不可变 sha256 恒原件）、503 probe_dependency_missing in src/panoptes/platform/app.py:753-835 + src/panoptes/platform/media.py（依赖 T011/T013）
- [ ] T015 [US1] 入库读取面：GET /api/videos/{id}/ingest（status/provenance/timebase/error，双收窄同形 404）+ 列表加法字段 content_type/source_container/ingest_status/audio_status（空值如实"未探测"不回填） in src/panoptes/platform/app.py（同 T014 文件串行）
- [ ] T016 [P] [US1] 前端门禁移除 + accept 显式列表：welcome.js:210-213 / chat.js:719-722 删除 MIME+6 扩展名门禁（拖拽同口径）、全部入口 accept ≥20 扩展名 + 全部文件提示、服务端错误双语展示、ingest_status 轮询"入库处理中"UI in web/app/views/welcome.js + web/app/views/chat.js + web/app/views/submit.js
- [X] T017 [P] [US1] 格式矩阵跑者：合成夹具（eval/videos 种子 × ≥20 容器/编码，ffmpeg 确定性生成）+ 真实语料模式 + 逐格式 cv2 经验门实测 + 台账 JSONL 合 format-matrix.schema.json + provisional 标记（媒体不入 Git） in scripts/format_matrix.py（新文件）
- [X] T018 [US1] 时基持久化（047 T009 承接）：V25 加法列写入 timebase_source/stream_duration_s/container_duration_s、vfr_json PTS 表、timebase_version 口径不变（帧缓存七项指纹自然失效） in src/panoptes/catalog/timebase_stage.py（依赖 T010）
- [X] T019 [US1] 管线时基消费（047 T010/T011 承接）：移除 cv2.CAP_PROP_FPS/FRAME_COUNT 时长计算，消费统一 VideoProfile/TimeBase in src/panoptes/pipeline/stats_pipeline.py:247-254 + src/panoptes/pipeline/zone_pipeline.py:315（依赖 T010/T018）
- [ ] T020 [US1] 入库归一化集成测试（047 T006 承接）：MPEG-PS 伪装 .mp4 + 损坏 mp2 + VFR 合成夹具端到端（remux provenance/Range 可播代理断言/三口径 <0.1s/cv2 不兼容→分析副本或 capability_gap/原件哈希不变） in tests/integration/test_ingest_normalization.py（依赖 T014）
- [ ] T021 [US1] 真实语料验收实跑：videoTest 22 段 MPEG-PS + 15min 4K VFR（本机已有）经 format_matrix --real → 逐格式台账 + 浏览器可播率 22/22 + 三口径误差证据落 validation（SC-001；本地素材可用非 BLOCKED） in specs/056-huawei-cloud-readiness/validation.md（依赖 T017/T020）

**Checkpoint**: US1 独立可用——任意格式上传 + 归一化交付（MVP，宪法 CRITICAL 债偿还）。

---

## Phase 4: User Story 2 - 华为云容器化部署实证 (Priority: P1)

**Goal**: 华为云 ECS + compose 一键起全栈（SWR/RDS/OBS/ELB）；上传→任务→产物端到端；重启不丢终态；权重受控分发 + sha256；能力降级诚实声明；本地重验偿还验证债。

**Independent Test**: 本地 smoke_compose ×3 + worker 重启 + down/up 产物 SHA-256 一致（当前 HEAD）；华为真实环境 ready 全绿 + OBS/RDS 读写证据（无环境 BLOCKED 诚实，quickstart §2）。

### Tests for User Story 2

- [X] T022 [P] [US2] OBS/RDS 集成测试（integration_s3/integration_pg marker + skip-if-unset env 守卫，镜像 test_pg_storage.py 范式）：OBS endpoint/path-style=0/CRC32 校验和行为记录（AWS_REQUEST_CHECKSUM_CALCULATION 备选）、桶预创建检查、multipart/Range；RDS sslmode=require URL 连接/迁移/队列租约 in tests/integration/test_obs_rds.py

### Implementation for User Story 2

- [X] T023 [P] [US2] Dockerfile 升级：extras `.[storage,agent,redis,perception,retrieval]`（排除 embeddinggemma/torch）、PIP_INDEX_URL build arg（国内 pip）、基础镜像 digest 固定、APT_MIRROR 华为源 in deploy/Dockerfile
- [X] T024 [P] [US2] compose 加固：postgres/redis/caddy/MINIO_IMAGE/MC_IMAGE digest 固定、api/worker/migrate/gc deploy.resources.limits、worker healthcheck 从 pgrep 升级 DB 心跳新鲜度（health.py 机制已在）、gc profile 定时说明 in deploy/compose.yaml
- [X] T025 [P] [US2] 权重受控获取：`URL="${PANOPTES_SMALLMODEL_URL:-<github>}"` 覆盖 + 同一 sha256 门 + 原子 mv + /data/models 共享卷；许可审查记录（YOLOX 许可未载明→部署前审，关联债 D-5/D-7） in scripts/fetch_smallmodel.sh
- [X] T026 [US2] 华为部署资产：compose.huawei.yaml override（去 db/minio/minio-init、SFS backed panoptes_data、limits、redis/DCS）+ .env.huawei.example（占位符无真实值，deployment-contract §2 全变量）+ 双语 README 指引（SECURITY.md 生产清单映射、ELB XFF/空闲超时、桶预创建） in deploy/huawei/（新目录；依赖 T006/T023/T024/T025）
- [ ] T027 [US2] 能力降级声明审计（SC-006）：容器降级项（无嵌入/检测权重）100% 经能力目录 + 界面声明含原因、不伪造"未检出"；缺口修复 in src/panoptes/capabilities/catalog.py + web/app/views/（相关视图）
- [ ] T028 [US2] 本地 compose 重验实跑：smoke_compose.sh ×3 轮 + worker 重启租约恢复 + 整栈 down/up 产物 SHA-256 一致（当前 HEAD，偿还 2026-10-20 后验证债）→ 证据落 validation in scripts/smoke_compose.sh（运行）+ specs/056-huawei-cloud-readiness/validation.md（依赖 T001/T023/T024）
- [ ] T029 [US2] 华为真实环境演练 **【BLOCKED：需用户提供 RDS/OBS/SWR/ELB 环境】**：SWR 构建/推送 + 镜像体积测量、compose.huawei up、smoke 对 ELB HTTPS BASE_URL、OBS/RDS 真实读写证据、权重 OBS 下载 sha256、ELB XFF 保真/空闲超时记录 → validation（缺环境 real_run=false 诚实，不以本地冒充） in specs/056-huawei-cloud-readiness/validation.md（依赖 T026/T028）

**Checkpoint**: US2 交付——本地重验通过 + 华为模板就绪；真实实证待环境（BLOCKED 诚实）。

---

## Phase 5: User Story 3 - 模型接入华为兼容与前台配置补口 (Priority: P1)

**Goal**: 白名单管理台 UI 可配免重启生效（API+worker 一致）；huawei-maas 预设；import-local 网关无关；thinking 能力协商持久化；兜底模型名单一源；网关切换 gt_v2 回归门。

**Independent Test**: 契约测试白名单 DB 覆盖/非法 422/预设/协商三分支/4xx 不盲重试；真实 MaaS 建档案→带图测试→激活→聊天可用 + gt_v2 对比表（无网关 BLOCKED，quickstart §3）。

### Tests for User Story 3

- [ ] T030 [P] [US3] 模型接入契约测试：白名单 DB 覆盖免重启（API+worker 进程一致）、非法主机 422、空值安全提示、huawei-maas 预设可选、import-local 未知网关→custom+空模型名、capabilities no/yes/auto 三分支、4xx 不盲重试诚实归因、capabilities 不入 profile_fingerprint in tests/contract/test_model_access.py

### Implementation for User Story 3

- [ ] T031 [US3] modelconfig 升级：validate_endpoint 可选 db 参数（repo.get_settings_map 覆盖 env 引导默认，每调用读 DB）、PRESETS huawei-maas 条目（双语 label/note + base_url/模型 ID 待核实附"拉取验证"提示）、probe _post_chat 学习结果持久化 capabilities_json in src/panoptes/platform/modelconfig.py（依赖 T002/T030）
- [ ] T032 [US3] app.py 模型接入接线：PATCH /api/admin/settings 加 model_url_allowed_hosts 键（主机名校验：小写无 scheme/path/端口/通配，非法 422）+ 既有审计；import-local host→预设匹配否则 custom+空 fast/strong（移除写死火山模型名 3197-3204）；validate_endpoint 调用点穿 db（tasks.py:334/340 经 self.db） in src/panoptes/platform/app.py + src/panoptes/platform/tasks.py（依赖 T031）
- [ ] T033 [P] [US3] 网关无关凭证识别：接受任何含 https base_url+api_key 的 provider section、多匹配返回候选列表供显式选择（不再首匹配）、env 优先与不回显纪律不变 in src/panoptes/llm/credentials.py
- [ ] T034 [P] [US3] 客户端能力协商：capabilities 映射 no→永不发 thinking/yes→恒发/auto→现状探测；学习降级只丢 thinking 不追加 reasoning_effort（除非声明支持）；仅实际发送 thinking 且文案匹配才分类能力拒绝，其余 4xx 保持不重试+脱敏归因 in src/panoptes/llm/client.py（契约 schema 已定，可与 T031 并行）
- [ ] T035 [P] [US3] 模型管理 UI：admin.js 白名单文本域 + 双语安全提示（空值=任意公网放行警告）、models.js 预设展示/capabilities 状态/import-local 候选选择 in web/app/views/admin.js + web/app/views/models.js
- [ ] T036 [US3] 兜底模型名单一事实源：config.py:41-42 唯一常量源，app.py/tasks.py/__main__.py 散布约 10 处改导入（纯重构零行为变更） in src/panoptes/config.py + src/panoptes/platform/app.py + src/panoptes/platform/tasks.py + src/panoptes/platform/__main__.py（app.py 串行于 T032 后）
- [ ] T037 [US3] gt_v2 网关切换回归实跑 **【BLOCKED：需真实 MaaS 网关+Key】**：scripts/eval_033_gt.py + eval/seed/gt_v2.yaml 切换前后对比表（5 段 × 事件产出/确认态/调用/token/墙钟，提示词版本落盘）→ validation；缺网关 real_model_run=false exit 诚实，质量指标 provisional（宪法 VI/FR-020） in specs/056-huawei-cloud-readiness/validation.md（依赖 T031-T034）

**Checkpoint**: US3 交付——白名单 UI 化 + 预设 + 协商离线可用；MaaS 实证待网关（BLOCKED 诚实）。

---

## Phase 6: User Story 4 - 多用户生产加固 (Priority: P1)

**Goal**: 注册限流可审计；邀请凭证一次性/可过期可吊销（替代裸 tenant id）；每用户存储/任务配额；自助改密旧会话立即失效；档案 scope 口径文档化。

**Independent Test**: 注册突发 429+审计；邀请二次兑换统一 401（并发仅一次成功）；配额超额 413 双语既有数据不删；改密后旧 JWT 失效、调用者会话重发（quickstart §4）。

### Tests for User Story 4

- [X] T038 [P] [US4] 账号加固契约测试：注册突发 429+Retry-After+audit register/rejected、邀请二次兑换统一 invite_invalid 401 + 并发原子（rowcount 守卫）、裸 tenant id 作邀请码被拒、配额超额 413 storage_quota_exceeded + quota_reject 审计 + 既有数据不删、改密旧 JWT 立即失效 + 调用者重发会话 + 审计无口令物质、弱口令 422 in tests/contract/test_account_hardening.py
- [X] T039 [P] [US4] 配额/邀请单测：SUM 用量（含全 kind 未软删）、0=不限、软执行并发竞态如实声明、邀请生命周期 active→used/revoked/expired 终态、哈希入库明文仅一次 in tests/unit/test_user_quota.py + tests/unit/test_invites.py

### Implementation for User Story 4

- [X] T040 [US4] repo 账号助手：invite CRUD + 原子兑换（条件 UPDATE+rowcount==1，照抄 guest_tokens 模式）、count_recent_register_failures（克隆登录 audit 窗口计数，不建新表）、配额 SUM 助手、update_user 白名单加 storage_quota_bytes/max_running_tasks（非负校验）、claim 查询每用户 running-count 谓词（双方言，JOIN users） in src/panoptes/platform/repo.py（依赖 T002/T038/T039）
- [X] T041 [US4] app.py 账号端点：register:ip:{ip} 桶 + 窗口锁定 + audit；注册邀请兑换（有效→member 加入租户，无效统一 401）；POST /api/account/password（verify→password_problem→update_user epoch→audit→调用者重发会话 + password:user:{id} 桶）；admin invites 签发/列表/吊销（镜像游客令牌）；user PATCH 配额键；会话/settings 载荷 quota 字段 in src/panoptes/platform/app.py（依赖 T040）
- [ ] T042 [P] [US4] 账号前端：settings.js gAccount 改密表单（替换"自助修改未接入"注记 + "其他设备已退出"双语文案）+ 配额展示（镜像租户 calls）；admin.js 邀请管理 UI + 用户配额字段；auth.js 邀请字段语义（凭证令牌非裸 tenant id） in web/app/views/settings.js + web/app/views/admin.js + web/app/views/auth.js
- [ ] T043 [P] [US4] 档案隔离口径文档化（FR-026）：model_profiles scope=user/system、无 tenant_id 显式设计声明 + 系统默认跨租户由 platform_admin 治理 in docs/agentic-video-platform/deployment.md + web/app/views/models.js（说明注记）

**Checkpoint**: US4 交付——公网多用户运营级加固可用。

---

## Phase 7: User Story 5 - 多副本与密钥治理 (Priority: P2)

**Goal**: 2 副本（compose scale/双 ECS+ELB）跨副本登录/媒体/队列/限流一致；RESUME_LEADER 防双恢复；SSE sticky 口径文档化 + 实测；legacy 总线边界如实声明；provisional 基线。

**Independent Test**: 双副本注入同钥 A 登录 B 取媒体有效；未注入钥多副本启动 fail-fast；RESUME_LEADER 单副本恢复；SSE sticky 重连实测（quickstart §5；ELB/SFS 真实语义 BLOCKED）。

### Tests for User Story 5

- [ ] T044 [P] [US5] 双副本集成测试（共享 bind mount + scale api=2，env 守卫 skip-if-unset）：跨副本登录/媒体 token/队列领取/限流/登录锁定一致性、SSE sticky 重连（持久 run DB 流式跨副本安全 + legacy 总线无 sticky 边界断言）、RESUME_LEADER 单副本恢复不重复 in tests/integration/test_two_replica.py

### Implementation for User Story 5

- [ ] T045 [US5] 启动恢复门控：PANOPTES_RESUME_LEADER 门控 reasoning pending run 启动恢复（仅 leader 副本执行，非 leader 诚实跳过；防双副本重复恢复 app.py:3520-3531） in src/panoptes/platform/app.py（依赖 T006）
- [ ] T046 [P] [US5] 逐副本帧缓存：PANOPTES_FRAME_CACHE_DIR 覆盖（sha256 键控 miss=重算，可逐副本不共享） in src/panoptes/media/frame_cache.py + src/panoptes/platform/config.py
- [ ] T047 [US5] 多副本部署文档：必须共享清单（三钥/progress/run 目录/recipe_overrides/staging → SFS /data）、可逐副本（帧缓存）、ELB sticky 必须 + 空闲超时>心跳（15s/5s）、legacy SSE 无 sticky 边界如实声明、Redis 必须、deployment.md:82 已知限制更新 in deploy/huawei/README.md + docs/agentic-video-platform/deployment.md（依赖 T026；同文件串行）
- [ ] T048 [US5] 2 副本本地基线实跑：compose scale api=2 + T044 套件 + 跨副本一致性/SSE 重连证据 → validation（provisional；ELB/SFS 真实语义 U4/U5 BLOCKED 诚实，不宣称"支持多副本生产"） in specs/056-huawei-cloud-readiness/validation.md（依赖 T044-T047）

**Checkpoint**: US5 交付——多副本有界就绪 + provisional 基线；生产多副本待真实 ELB/SFS 验证。

---

## Phase 8: User Story 6 - 大文件与扩展演进 (Priority: P3)

**Goal**: 断点续传（或如实限制声明）；向量扩展评估报告（不静默替换）；GC 定时化审计可查。

**Independent Test**: 中断恢复不重传（若实现）/限制声明检查；评估报告含口径对照+成本；GC 清理过期产物审计可查未到期不受影响（quickstart §6）。

- [ ] T049 [P] [US6] 断点续传：分片上传端点 + 客户端 resume（已完成分片不重传）；若推迟则界面如实声明单请求限制 + 代理超时配置（spec SHOULD，二选一诚实） in src/panoptes/platform/app.py + web/app/api.js
- [ ] T050 [P] [US6] 向量索引扩展评估报告：pgvector vs TEXT vector_json 余弦扫描基准 + 迁移成本 + 检索口径对照（不静默替换索引代际，FR-031） in docs/research/06-vector-index-scale.md（新文件）
- [ ] T051 [US6] GC 定时化：宿主 cron/systemd timer 单元示例（docker compose run --rm gc … gc --apply，RETENTION_DAYS>0）+ dry-run 默认保留 + 清理审计验证 in deploy/huawei/（gc 定时资产）+ docs/agentic-video-platform/deployment.md

---

## Phase 9: User Story 7 - 跨平台一键安装包 (Priority: P2)

**Goal**: Linux 在线/离线一键安装（预检→随机口令/三钥→串行构建→等 ready→打印一次性口令）；macOS 复用（开源 Colima/Rancher 引导）；Windows WSL2 引导；幂等/升级/回滚/卸载安全；封装 compose 合规；权重内嵌须许可审查。

**Independent Test**: 干净 Linux 机一键达 ready + 上传→任务→产物冒烟过 + 打印一次性口令；离线包无公网装成功；重跑幂等不丢数据；macOS/WSL2 引导文档化（无真机 BLOCKED，quickstart §7）。

### Tests for User Story 7

- [ ] T052 [P] [US7] 安装器契约/单测（mock 无真机 docker）：预检逻辑（OS/arch/内存/端口）、.env 随机生成（已存在不覆盖）、幂等重跑、离线 manifest 合 schema、权重许可门（license_cleared=false 不内嵌）、子命令 upgrade/rollback/uninstall/purge、日志脱敏 in tests/unit/test_installer.py

### Implementation for User Story 7

- [ ] T053 [US7] Linux 在线 install.sh：预检（OS/arch/内存/端口/Docker/Compose v2，双语拦截）→ 可选装 Docker → openssl 随机 .env（口令+三钥，已存在不覆盖）→ 复用 up_stack.sh 串行构建/拉取 → 等 /api/health/ready → 打印 URL+一次性管理员口令（日志脱敏）；macOS 平台分支（Colima/Docker Desktop/OrbStack 检测，默认开源） in scripts/install.sh（新文件；依赖 T052）
- [ ] T054 [US7] 离线一键包扩展：docker save 镜像 tar + compose + .env 模板 + 权重（sha256，许可门 license_cleared）+ install.sh + manifest 签名（沿用既有 HMAC 原语）；--offline load+install 路径；拒绝清单沿用（.env/var/密钥不入包） in scripts/build_offline_bundle.py（依赖 T025/T053）
- [ ] T055 [P] [US7] macOS 引导文档：Colima/Docker Desktop/OrbStack 检测与开源引导（避 Docker Desktop 企业许可）、Apple Silicon arm64、复用 install.sh 说明 in deploy/installer/macos.md（新文件）
- [ ] T056 [P] [US7] Windows WSL2 引导文档 + 脚本：wsl --install + Docker Desktop/Rancher（WSL2 后端）→ WSL 内跑 install.sh；原生 Windows 服务如实声明不在 v1（SIGTERM/bash/子进程/0600 需独立移植审计） in deploy/installer/windows-wsl2.md（新文件）
- [ ] T057 [US7] 升级/回滚/卸载安全：--upgrade（新 digest+up，加法迁移自动）/--rollback（上一镜像，DB 向前兼容）/--uninstall（默认保留数据卷）/--purge（显式删卷+二次确认）；幂等重跑不毁卷 in scripts/install.sh（同 T053 文件串行）
- [ ] T058 [US7] 资源/架构预检 + 国内源：构建 Docker VM ≥12GB（OOM 先例）/运行最低内存磁盘预检、x86_64/arm64 多架构镜像拉取、SWR/pip/apt 国内镜像源可配 in scripts/install.sh（同文件串行）
- [ ] T059 [US7] 真机安装验证跑 **【BLOCKED：需干净 Linux/macOS/WSL2 测试机】**：干净机一键达 ready + 冒烟过 + 离线无公网装成功 + 重跑幂等 + 一次性口令（日志无明文）→ validation（installer_real_run=false 诚实，脚本干跑/单测独立成节不冒充真机） in specs/056-huawei-cloud-readiness/validation.md（依赖 T053-T058）

- [ ] T060 [P] [US7] 分发契约测试：多源 URL 解析（GitHub/Gitee/OBS/registry）、私有 token env 注入不落日志、sha256+manifest 签名校验、重包大小门（Gitee ≤100MB/GitHub ≤2GB 拒入 git Release）、国内渠道回退 in tests/contract/test_distribution.py
- [ ] T061 [US7] install.sh 多源下载 + 私有鉴权：base URL 可配（PANOPTES_DIST_GITHUB/GITEE/OBS/REGISTRY）+ token env（GitHub PAT/Gitee 令牌/registry docker login/OBS 签名）+ sha256/签名校验 + 国内回退（Gitee/SWR/OBS）+ 渠道记入 InstallManifest in scripts/install.sh（同 T053/T057/T058 文件串行；依赖 T060）
- [ ] T062 [US7] 发布流水线脚本：build→push SWR/GHCR（digest 固定）→离线包上传 OBS→GitHub/Gitee Release 附 install.sh+manifest+sha256（轻量）→双仓库同步；重包大小门（超限拒入 git Release 引导 OBS/registry）；权重许可门 in scripts/release_publish.py（新文件；依赖 T054）
- [ ] T063 [US7] 分发渠道文档 + CI：渠道矩阵/私有鉴权/许可门/重包宿主规则 + tag 触发 build→push→publish（私有账号经 CI secrets 不入仓库） in deploy/installer/distribution.md + .github/workflows/quality.yml（依赖 T062）

**Checkpoint**: US7 交付——Linux 一键在线/离线安装 + macOS/WSL2 引导 + 多源分发流水线；真机/真实账号验证待提供（BLOCKED 诚实）。

---

## Phase 10: Polish & Cross-Cutting Concerns

- [ ] T064 [P] 全门禁跑：ruff check src tests / pytest tests/unit tests/contract -q / dispatch_fingerprint.py --check（dbc4c5f9 不变）/ check_session_architecture.py --check --tree WORKTREE（count_growth=0）/ check_i18n.py --check（missing=0）/ check-secrets.sh（0 新增，topk_ 预存误报除外）/ web/tools/smoke.py / test_migrations_version_ledger.py in scripts/
- [ ] T065 [P] 文档更新：AGENTS.md 056 真实状态节（不夸大、BLOCKED/provisional 纪律）+ docs/architecture.md 上传归一化数据流 + SECURITY.md 密钥注入节（env 编码/物化/REPLICAS fail-fast）+ 安装器形态红线（封装 compose/原生排除）+ 分发红线（重包不入 git/token 不落日志） in AGENTS.md + docs/architecture.md + SECURITY.md
- [ ] T066 注册表状态更新：056 实现状态 + V36 已应用 + 变更日志（047 US1 承接对账：047 tasks T005–T012 由 056 实施记录） in specs/_registry/README.md
- [ ] T067 quickstart 全场景验证跑（§0–§8）+ validation.md 收口（逐 US 证据、U1–U8 BLOCKED 槽位诚实、provisional 纪律、华为/网关/测试机/发布账号缺失不冒充） in specs/056-huawei-cloud-readiness/quickstart.md + specs/056-huawei-cloud-readiness/validation.md

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: 无依赖立即开始（T001 提交前置；T002–T004 全 [P]）。
- **Foundational (Phase 2)**: 依赖 Setup（T006←T005；T007 [P]）。**阻塞 US2/US5**；US1/US3/US4 仅需 Setup。
- **US1 (Phase 3, P1·MVP)**: 依赖 Setup；T010←T008/T009；T011←T010；T014←T011/T013；T019←T010/T018；T021←T017/T020。可独立交付。
- **US2 (Phase 4, P1)**: 依赖 Setup + Foundational（T026←T006/T023/T024/T025）；T028←T001/T023/T024；T029←T026/T028（BLOCKED 待环境）。
- **US3 (Phase 5, P1)**: 依赖 Setup（V36 capabilities 列）；T031←T002/T030；T032←T031；T036←T032（app.py 串行）；T037 BLOCKED 待网关。**与 US1/US2/US4 并行**（modelconfig/llm 独立文件）。
- **US4 (Phase 6, P1)**: 依赖 Setup（V36 users/invite）；T040←T002/T038/T039；T041←T040。**与 US1/US2/US3 并行**（repo/app 账号面与 US1 上传面同 app.py 文件须串行协调）。
- **US5 (Phase 7, P2)**: 依赖 Foundational + US2（T047←T026 同文件）；T045←T006；T048←T044-T047。
- **US6 (Phase 8, P3)**: 依赖 Setup；独立演进。
- **US7 (Phase 9, P2)**: 依赖 Setup + Foundational（三钥）+ **US2 资产**（T054←T025 权重；compose 加固/国内源）；T053←T052；T057/T058/T061←T053（install.sh 同文件串行）；T062←T054；T063←T062；T059←T053-T058（BLOCKED 待测试机）；分发真实发布 BLOCKED 待账号。
- **Polish (Phase 10)**: 依赖所有目标故事完成（含 US7）。

### User Story Dependencies（独立可测性）

```
Setup ─┬─▶ US1 (P1·MVP) ──────────────────────────┐
       ├─▶ US3 (P1) ──────────────────────────────┤
       ├─▶ US4 (P1) ──────────────────────────────┤
       ├─▶ US6 (P3) ──────────────────────────────┼─▶ Polish
       └─▶ Foundational ─▶ US2 (P1) ─┬─▶ US5 (P2) ─┤
                                     └─▶ US7 (P2) ─┘
```
- US1 独立（格式上传）；US3/US4 与 US1 并行（不同模块，app.py 编辑面串行协调）；US2 需 Foundational（密钥）；US5 需 US2 资产；**US7 需 US2 资产（compose/权重/国内源）**；US6 独立。

### Within Each User Story

- 测试先写并 FAIL → 探测/归一化 → repo 助手 → 端点接线 → 前端 → 集成/实跑。
- 核心实现先于集成；故事完成再进下一优先级（或并行）。
- **同文件串行**：app.py（US1 T014/T015 → US3 T032/T036 → US4 T041 → US5 T045 → US6 T049）；repo.py（T013 → T040）；config.py（T006 → T036 → T046）；deploy/huawei/README（T026 → T047 → T051）；**install.sh（T053 → T057 → T058 → T061）**。

### Parallel Opportunities

- Setup T002–T004 全并行；Foundational T005/T007 并行。
- US1：T008/T009 测试 [P]、T012 frames [P]、T016 前端 [P]、T017 矩阵脚本 [P]。
- US2：T022 测试 [P]、T023/T024/T025 部署资产 [P]（不同文件）。
- US3：T030 测试 [P]、T033/T034/T035 [P]（llm/web 独立文件）。
- US4：T038/T039 测试 [P]、T042/T043 前端/文档 [P]。
- US5：T044 测试 [P]、T046 帧缓存 [P]。
- US7：T052/T060 测试 [P]、T055/T056 平台引导文档 [P]（install.sh 面 T053/T057/T058/T061 串行；T062 流水线/T063 CI 独立文件）。
- **跨故事**：US1/US3/US4 整条可并行（不同开发者，app.py 编辑面按 §Within 串行协调）。

---

## Parallel Example: User Story 1

```bash
# 测试并行（不同文件）：
Task: "T008 归一化单测 tests/unit/test_media_normalize.py"
Task: "T009 上传契约 tests/contract/test_upload_format.py"
# 探测/归一化串行链：T010 probe → T011 normalize → T014 app 接线
# 独立并行：T012 frames 超时 / T016 前端门禁 / T017 矩阵脚本
```

## Parallel Example: 跨故事（US1/US3/US4）

```bash
# 开发者 A（媒体层）：US1 T010-T021
# 开发者 B（模型接入）：US3 T031/T033/T034/T035（app.py 面 T032/T036 与 A 协调串行）
# 开发者 C（账号）：US4 T040/T042/T043（app.py 面 T041 与 A/B 协调串行）
# 汇合：Polish T064 全门禁
```

---

## Implementation Strategy

### MVP First（US1，P1）

1. Phase 1 Setup（T001 提交前置 + T002–T004）
2. Phase 2 Foundational（T005–T007；US1 仅需 Setup 可提前开始）
3. Phase 3 US1（格式上传 + 归一化）→ **STOP & VALIDATE**（quickstart §1，真实语料 22/22）
4. MVP 交付：任意格式上传 + 宪法 CRITICAL 债（D1）偿还。

### Incremental Delivery

1. Setup + Foundational → 基础就绪
2. US1 → 独立测试 → 交付（格式上传 MVP）
3. US2 → 本地重验 → 交付（华为模板就绪；真实实证 BLOCKED 待环境）
4. US3 → 离线契约 → 交付（白名单 UI + 预设 + 协商；MaaS 实证 BLOCKED 待网关）
5. US4 → 契约 → 交付（多用户加固）
6. US5 → 双副本基线 → 交付（provisional）
7. US7 → 一键安装器 + 多源分发 → 交付（Linux 在线/离线 + macOS/WSL2 引导 + GitHub/Gitee/SWR/OBS 发布流水线；真机/真实账号 BLOCKED 待提供）
8. US6 → 演进项
9. 每增量不破坏前序故事；质量指标 provisional；BLOCKED 诚实。

### Parallel Team Strategy

- 团队共同完成 Setup + Foundational。
- 开发者 A：US1（媒体层）；开发者 B：US3（模型）+ US2（部署）；开发者 C：US4（账号）+ US5（多副本）。
- app.py 编辑面按依赖节串行协调；汇合 Polish 全门禁。

---

## Notes

- [P] = 不同文件、无未完成依赖；同文件任务串行（app.py/repo.py/config.py/deploy README 见 §Within）。
- [Story] 标签映射 spec.md US1–US7；**42 FR 全覆盖**（FR-001–008→US1；009–015→US2；016–021→US3；022–026→US4；027–029→US5+Foundational；030–031→US6；032→Setup T004+Polish T064+各任务双语；**033–042→US7**）。
- **10 SC 映射**：SC-001→T021；SC-002→T028/T029；SC-003→T037；SC-004→T038；SC-005→T048；SC-006→T027；SC-007→T064；SC-008→T049/T050/T051；**SC-009→T059；SC-010→T062/T063**。
- 每故事独立可完成/测试；测试先 FAIL 再实现；每任务或逻辑组后提交（scoped add，禁 -A）。
- **宪法红线**：零冻结符号编辑（不触碰 agent_api.py/core/intent_rules/loop.dispatch）；原件媒体不可变；密钥不落日志；双语同批；GT/真实网关前 provisional；BLOCKED 诚实不伪造。
- **实跑任务**（T029 华为演练 / T037 gt_v2 回归 / T048 双副本基线 / T059 真机安装 / T062-T063 真实发布）需真实环境/网关/测试机/发布账号，BLOCKED 诚实；T021/T028 本地素材/栈可用必须先跑。
- 在任何 checkpoint 停下独立验证故事。