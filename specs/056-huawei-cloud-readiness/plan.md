# Implementation Plan: 华为云部署就绪整改（`056-huawei-cloud-readiness`）

**Branch**: `056-huawei-cloud-readiness`（规格分支名；沿仓库单工作树惯例，当前 git 工作分支 `kimi/agentic-video-deep-reasoning`，不另建分支） | **Date**: 2026-11-24 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/056-huawei-cloud-readiness/spec.md`（6 US / 32 FR / 8 SC；2026-11-24 `/speckit-analyze` 28 项发现驱动）

## Summary

把平台从"本机开发态"整改为"华为云 ECS + docker compose 可实证部署态"，补齐用户五项硬性要求的真实缺口（前提纠偏：模型档案 CRUD/多用户隔离/单机 compose 全栈**已实现**，本 plan 不重建）。技术路线（全部复用既有机制，零第二执行循环）：

1. **格式上传与归一化**（US1，承接 047 US1 T005–T012）：归一化插入 probe 之后/storage.put 之前（R1）；`media/normalize.py` 新增（真实容器识别 + cv2 实测 1 帧经验门 + remux faststart/转码分析副本 + provenance）；probe 拆快探+后台 count_frames/PTS 三源校准（`TimeoutExpired`→结构化错误，修 C2 裸 500）；MIME 从 format_name 派生替换三处 video/mp4 写死；**rel_path swap** 使 35 处解码消费点零改动（R2）；前端门禁移除 + accept 显式列表；格式矩阵 ≥20 容器合成夹具 + 22 段真实 MPEG-PS 验收（R11）。
2. **华为云部署实证**（US2）：OBS 经 S3Storage env 切换零代码改动（R10a，CRC32/桶预创建注意）；RDS 经 DB_URL sslmode=require 今天即可用；ELB TLS + TRUST_PROXY_HEADERS，Caddy 可选；权重 `PANOPTES_SMALLMODEL_URL` 覆盖 + 同一 sha256 门；Dockerfile 补 perception/retrieval extras（排除 torch 级 embeddinggemma）；compose digest 固定/资源 limits/worker 心跳 healthcheck/GC cron；华为 env 模板 + 双语指引；smoke_compose ×3 重验偿还验证债（R10h）。
3. **模型接入补口**（US3）：白名单进 settings KV + validate_endpoint 每调用读 DB（免重启传播 worker/ReAct，R3）；huawei-maas 预设（base_url/模型 ID 待真实文档核实）；import-local 网关无关（未知→custom+空模型名不猜）；`capabilities_json` 档案列 + probe 时持久化 thinking 协商（不入测试指纹，R4）；兜底模型名收敛单一事实源；gt_v2 网关切换回归门（宪法 VI）。
4. **多用户加固**（US4）：注册限流复用登录模式（register:ip 桶 + audit 窗口计数，**不建新表**，R5）；`invite_credentials` 新表（guest_tokens 语义分离，原子兑换照抄）；每用户配额（users 加法列 ×2，0=不限，用量实时 SUM 无计数器，R6）；自助改密 `POST /api/account/password`（epoch 自动失效旧会话 + 调用者重发，R7）；档案 user/system scope 文档化。
5. **多副本与密钥治理**（US5）：三钥 env>file 注入（编码差异：jwt/media base64、secret Fernet）+ env 钥物化 0600 保 vault 成对还原；`PANOPTES_REPLICAS` 提示生产>1 禁自动生成 fail-fast；v1 = ELB sticky + SFS 共享 /data（持久 run SSE 已 DB 流式跨副本安全，legacy 总线边界如实声明）；`PANOPTES_RESUME_LEADER` 门控防双副本重复恢复（R9）；2 副本 provisional 基线。
6. **演进**（US6，P3）：断点续传/向量扩展评估/GC 定时。
7. **跨平台一键安装**（US7，P2，依赖 US2 资产）：Linux 在线 `install.sh`（预检→随机口令/三钥→串行构建→等 ready→打印一次性口令，复用 up_stack/smoke/health）+ 离线一键包（扩展 build_offline_bundle.py：docker save 镜像+compose+权重 sha256+签名清单，权重内嵌须许可审查）；macOS 复用（Colima/Rancher 开源引导）；Windows WSL2 引导；幂等/升级/回滚/卸载安全。**封装 compose 合规；原生 pkg/msi/Windows 服务不在 v1。** **分发细化（FR-041/042）**：多源渠道（GitHub/Gitee 源码脚本 + GHCR/SWR 镜像 + OBS 大二进制），**重包不入 git Release**（Gitee ≤100MB/GitHub ≤2GB）；私有 token 经 env 不落日志；发布流水线（release_publish.py + CI）digest 推镜像 + OBS 离线包 + 双仓库轻量 Release 同步。

详细决策见 [research.md](research.md)（R1–R13，四路只读研究核实接线点）；实体与迁移见 [data-model.md](data-model.md)（V36）；接口契约见 [contracts/](contracts/)（4 schema + 4 API/部署契约）；验证指引见 [quickstart.md](quickstart.md)。

## Technical Context

**Language/Version**: Python 3.11+（引擎与后端；镜像 python:3.12-slim）；前端零构建原生 JS（宪法技术栈约束）

**Primary Dependencies**: FastAPI；ffmpeg/ffprobe 8.x（系统，归一化/探测/矩阵合成）；opencv-python>=4.9（wheel videoio，经验门对象）；boto3>=1.34（S3/OBS）；psycopg[binary]（PG/RDS）；openjiuwen SDK（不变）；Redis 可选（共享限流）；**不新增依赖**（perception/retrieval extras 进镜像，embeddinggemma/torch 排除）

**Storage**: PostgreSQL 16（RDS）/ SQLite WAL（开发）双方言；S3 兼容对象存储（OBS）/ Local（开发）；**V36 加法迁移**（users 配额 ×2 / invite_credentials / videos 溯源 ×7 / timebases ×3 / model_profiles.capabilities_json / idx_storage_user）；V25 timebases 复用；格式矩阵台账文件态（var/format_matrix/，不入 Git/DB）

**Testing**: pytest（tests/unit + contract + integration，integration_pg/integration_s3 marker + skip-if-unset）；scripts/smoke_compose.sh ×3；web/tools/smoke.py（Playwright 19 页双语）；门禁：dispatch_fingerprint --check / check_session_architecture --check / check_i18n --check / check-secrets.sh / test_migrations_version_ledger

**Target Platform**: 华为云 ECS + docker compose（SWR 镜像 / RDS / OBS / ELB / SFS / DCS 可选）；本机 macOS 开发；**CCE/K8s 不在 v1**（宪法 compose 约束，须先修宪）

**Project Type**: web-service（FastAPI + 零构建多页前端）+ CLI + 部署资产（deploy/huawei/）

**Performance Goals**: 上传快探 ≤60s 返回（512MB/30min 级，provisional）；三口径时基误差 <0.1s（22 段真实语料）；归一化零模型 token（本地 CPU 成本入 provenance）；2 副本一致性基线 provisional；镜像体积增量真实构建测量

**Constraints**: 分发冻结符号零编辑（agent.core 6 / intent_rules 22 / loop.dispatch 5；**不编辑 platform/agent_api.py**——mount_agent_api 冻结，R13a）；架构门禁扫描权威外新增（platform/media/llm/web）；加法迁移不回填；原件媒体不可变（sha256 恒原件）；双语同批；密钥永不落日志（env 钥物化 0600）；生产 fail-fast 纪律不放宽；512MB 默认上限延续

**Scale/Scope**: 格式矩阵 ≥20 容器/编码 + 22 段真实 MPEG-PS + 4K VFR；**7 US / 42 FR / 10 SC**；预计新增/修改 ~14 个后端模块 + 6 前端视图 + deploy/huawei 与 deploy/installer 资产 + install.sh/离线包扩展/release_publish.py + 4 组测试 + 4 脚本；V36 单迁移块（安装器/分发无新 DB 迁移，文件态清单）

**Unknowns**: **无 NEEDS CLARIFICATION**——全部接线点经 R1–R13 核实；8 项真实环境验证项（U1–U8：MaaS 端点/OBS 行为/RDS TLS/ELB sticky/SFS 语义/cv2 wheel 覆盖/SWR 构建/gt_v2 回归）标 ⚠ BLOCKED 诚实，不阻塞离线实现（research.md 未决项表）

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

依据 [Constitution v1.6.0](../../.specify/memory/constitution.md) 逐条评估：

| 原则 | 门禁要求 | 056 满足方式（FR/SC 证据） | 判定 |
|------|----------|---------------------------|------|
| I 证据链优先 | 结论必附三元组 | 056 不产事件结论（平台层整改）；归一化 provenance 保原件哈希/帧对齐/时基版本，证据完整性不降（FR-003/008）；分析副本与原件关系可追溯 | PASS |
| II 免费信号先行 | L0 零 token 先于模型 | 探测/归一化/cv2 经验门/格式矩阵全本地计算零模型调用（FR-001–008）；入库不触发任何网关请求 | PASS |
| III 测量/语义分层 | 判别式测量、通用语义；禁生物特征 | 不新增模型路径/权重；MaaS 协商是传输兼容非新语义模型；YOLOX 权重仅分发渠道变更（OBS+sha256），许可审查（FR-012） | PASS |
| IV 双语完备 | 所有可见字符串 zh/en 同批 | FR-032；新错误码/配额/邀请/改密/白名单提示/预设 label 全成对；check_i18n missing=0（SC-007） | PASS |
| V 诚实降级 | 失败/跳过/未知留痕 | capability_gap 诚实终态（FR-004）；容器降级 100% 能力声明（FR-013/SC-006）；后台计数失败留痕不伪造；华为/网关缺失 BLOCKED 诚实（SC-002/003）；legacy SSE 多副本边界如实声明 | PASS |
| VI 对照组与回归纪律 | 模型变更跑 gt_v2；独立 GT 前不宣称 | FR-020 网关切换回归对比表（SC-003）；格式矩阵 provisional 标记（合成≠真实验收）；无准确率宣称（SC-001 实测台账非硬编码） | PASS |
| VII 场景包边界 | 领域差异只在包参数 | 格式矩阵/归一化是平台媒体层领域中立组件；无领域词汇进管线；场景包零改动 | PASS |
| VIII 凭证纪律 | 密钥仅运行时内存/加密库；扫描 0 | env 钥注入不落日志、物化 0600（FR-027）；模型 Key Fernet+掩码不变；审计无口令物质；secrets 0 新增命中（SC-007） | PASS |
| IX 不以阶段拒绝任务 | 统一 Agent Harness；effort 只投影 | 上传 accept-any **移除**闸门（FR-001，与 IX 同向）；模型 UI 不引入模式闸门；聊天/effort 零改动 | PASS |
| X 唯一执行循环 | 新能力以工具/策略/知识进入；循环零改动 | **056 全部编辑面在冻结基线外**（R13a 逐符号核实）；不编辑 agent_api.py/agent 分发三模块；无新执行器/RunStore/Planner；分发指纹不变（FR-032/SC-007，实现后 --check 复核） | PASS |
| XI 记忆与时间线一等产物 | 指纹校验；时基唯一 | 三源 TimeBase 强化（FR-008）；timebase_version 口径不变 → 帧缓存七项指纹自然失效旧缓存（R12）；provenance 带版本出处 | PASS |
| XII 轨迹单一事实源 | append-only；不建第二账本 | 审计复用既有 append-only audit（新 action 值不建新表）；配额用量 SUM 无计数器；DeploymentEvidence 文档态不进 DB；ingest_status 是状态投影非第二事实源 | PASS |
| 附加·技术栈 | 不擅自替换栈 | Python/FastAPI/零构建/ffmpeg/compose/PG+S3 全不变；CCE 显式排除（须先修宪）；TimeBase 三源校准强化；**US7 安装器封装 compose 合规，原生 pkg/msi/Windows 服务排除（须先修宪，FR-035/037）** | PASS |
| 附加·性能成本 | 载荷 ≤7MB；成本双记 | 网关载荷机制不变；归一化本地 CPU 成本入 provenance（零 token）；快探限时防代理超时（FR-006） | PASS |
| 附加·评测契约 | 指标真实解析不硬编码 | 格式矩阵逐格式实测台账（schema 约束，provisional 纪律）；gt_v2 对比真实跑者；无同义反复指标 | PASS |
| Governance·注册表 | 编号/术语/迁移槽先登记 | 056 已登记、V36 已分配（下一 V37）、「格式接收矩阵」术语入表、047 US1 承接关系登记（2026-11-24 变更日志） | PASS |

**Gate 结论**: 全部 PASS，无违反项 → Complexity Tracking 为空。三处落地纪律（非违反）：
- **不编辑 platform/agent_api.py**（mount_agent_api 冻结）：上传/注册/设置/播放/改密全在 app.py 普通闭包；validate_endpoint 穿 db 经 tasks.py/modelconfig/agent_runtime 调用点（agent_runtime 非冻结符号，仅 call-site kwarg，无新模式）。
- **架构门禁命名纪律**：新增模块避免 `*Writer`/`*Planner` 类名与通用 writer 动词（normalize/quota/invite 助手均平台层，扫描权威外，仍守命名）。
- **cv2 经验门是实测不是推断**：wheel 编码覆盖未验证（U6），矩阵逐格式 1 帧解码在 US1 任务内本地实测，不宣称静态白名单充分。

### Post-Design Constitution Re-check（Phase 1 设计完成后复评）

设计产物（research.md R1–R13 / data-model.md V36 / contracts/ 4 schema+4 契约 / quickstart.md）落定后逐条复评，**16 项仍全 PASS**，无新增违反项：

- **X 零改动可判定**：data-model 全部 DDL 在 platform/migrations.py；契约端点全在 app.py/modelconfig.py/repo.py（非冻结）；llm/client.py 能力协商经 R13a 确认不在 dispatch TARGETS；`dispatch_fingerprint.py --check` + `check_session_architecture.py --check` 为验收证据（SC-007）。
- **VIII 密钥**：deployment-contract §1 明确 env 编码差异/物化 0600/日志只记来源；REPLICAS>1 fail-fast 进既有生产检查块；vault 成对还原不变。
- **V 诚实**：ingest_status 状态机 capability_gap/failed 终态留痕；后台计数失败不伪造；U1–U8 BLOCKED 表 + quickstart 逐节"不冒充"声明。
- **VI 回归**：model-access-api §6 gt_v2 对比表门 + provisional；format-matrix schema provisional 字段强制。
- **XI 指纹**：timebase_version 口径不变 → 055 七项帧缓存指纹自然失效；provenance.timebase_id 出处可查。
- **XII 单一事实**：audit 新 action 不建新表；配额 SUM 无第二计数器；台账文件态非 DB 权威。
- **IV/VIII 门禁**：新字符串 STRINGS/registerDict 成对（check_i18n）；测试钥 fake/example 同行（check-secrets，topk_ 预存误报不计新增）。

**新增设计约束（落地纪律）**：① rel_path swap 后 videos.sha256 语义=原件（grep 确认无调用方假设 rel_path 哈希，R12）；② 配额软执行并发竞态如实声明（user-quota schema enforcement=soft）；③ legacy run SSE 无 sticky 边界必须文档+测试（不宣称多副本 SSE 已实现）；④ OBS 桶预创建 + CRC32 备选 env（U2 实测决定）；⑤ MaaS 预设 base_url/模型 ID 待核实前附验证提示（预设≠可用性承诺）；⑥ **US7 安装器封装 compose（宪法合规），权重内嵌离线包以许可审查为前置（D-5/D-7），Docker Desktop 企业许可默认引导开源 Colima/Rancher，真机安装验证缺测试机 BLOCKED 诚实**。

## Project Structure

### Documentation (this feature)

```text
specs/056-huawei-cloud-readiness/
├── spec.md              # 规格（6 US / 32 FR / 8 SC，已完成）
├── plan.md              # 本文件
├── research.md          # Phase 0：R1–R13 接线点核实 + U1–U8 未决项
├── data-model.md        # Phase 1：V36 实体/DDL/状态机
├── quickstart.md        # Phase 1：逐 US 验证指引（BLOCKED 诚实）
├── contracts/           # Phase 1：4 schema + 4 API/部署契约
│   ├── format-matrix.schema.json
│   ├── media-provenance.schema.json
│   ├── invite-credential.schema.json
│   ├── user-quota.schema.json
│   ├── upload-api.md
│   ├── account-hardening-api.md
│   ├── model-access-api.md
│   ├── deployment-contract.md
│   ├── installer-contract.md
│   └── distribution-contract.md
├── checklists/requirements.md
└── tasks.md             # Phase 2（$speckit-tasks 生成，本命令不创建）
```

### Source Code (repository root)

```text
src/panoptes/
├── media/
│   ├── normalize.py            # 新增：真实容器识别/cv2 经验门/remux faststart/转码分析副本/provenance（047 T007 承接）
│   ├── probe.py                # 修改：format_name/codec_name 表面化、TimeoutExpired→VideoProbeError、快探/count 拆分、三源 PTS（047 T008）
│   └── frames.py               # 修改：decode subprocess timeout 守卫（预存缺陷）
├── models/profile.py           # 修改：VideoProfile 加法 container/codec 字段（extra=forbid 扩展）
├── platform/
│   ├── app.py                  # 修改：上传归一化+真实 MIME+配额预检+快探；注册限流；邀请兑换；POST /api/account/password；admin settings allowlist+用户配额键；播放 MIME；RESUME_LEADER 门控
│   ├── modelconfig.py          # 修改：validate_endpoint db 覆盖；PRESETS huawei-maas；probe 能力持久化
│   ├── config.py               # 修改：三钥 env/*_KEY_FILE 覆盖 + REPLICAS/RESUME_LEADER + 兜底模型名常量源
│   ├── secrets.py              # 修改：SecretBox env/keyfile 加载（Fernet 编码）
│   ├── repo.py                 # 修改：invite CRUD+原子兑换、count_recent_register_failures、配额 SUM、update_user 白名单、update_video_ingest、claim 每用户谓词
│   ├── migrations.py           # 修改：V36 单块（users×2/invite_credentials/videos×7/timebases×3/capabilities_json/idx_storage_user）
│   ├── tasks.py                # 修改：validate_endpoint 穿 db（334/340）
│   └── worker.py / health.py   # 修改：compose healthcheck 心跳新鲜度（服务端机制已在）
├── llm/
│   ├── client.py               # 修改：capabilities 映射协商（no/yes/auto）、降级不追加 reasoning_effort
│   └── credentials.py          # 修改：网关无关识别、多候选列表
├── i18n/strings.py             # 修改：新双语键成对
web/app/views/{welcome,chat,submit,models,admin,settings}.js + web/app/i18n.js
                                # 修改：格式门禁移除/accept 列表/白名单 UI/配额 UI/改密表单/预设
deploy/
├── compose.yaml / Dockerfile   # 修改：digest/limits/extras/PIP_INDEX_URL/worker healthcheck
├── huawei/                     # 新增：compose.huawei.yaml override + .env.huawei.example + 双语 README
└── .env.example                # 修改：新 env 占位（REPLICAS/RESUME_LEADER/三钥/SMALLMODEL_URL）
scripts/
├── fetch_smallmodel.sh         # 修改：PANOPTES_SMALLMODEL_URL 覆盖 + 同一 sha256
├── format_matrix.py            # 新增：合成夹具+真实语料实测+台账
├── install.sh                  # 新增：Linux 在线一键（预检/随机 .env/串行构建/等 ready/打印口令；--upgrade/--rollback/--uninstall/--purge；macOS 分支）
├── build_offline_bundle.py     # 扩展：docker save 镜像+compose+.env 模板+权重(sha256,许可门)+install.sh+manifest 签名
├── release_publish.py          # 新增：build→push SWR/GHCR(digest)→OBS 离线包→GitHub/Gitee 轻量 Release+manifest+sha256→双仓库同步（重包大小门）
└── smoke_compose.sh            # 复用：×3 重验（BASE_URL 参数化已在）
deploy/installer/               # 新增：离线包布局说明 + macos.md + windows-wsl2.md + distribution.md（渠道矩阵/私有鉴权）+ 双语安装指引
.github/workflows/quality.yml   # 扩展：tag 触发 build→push→publish（私有账号经 CI secrets）
tests/
├── unit/test_media_normalize.py / test_user_quota.py / test_invites.py / test_key_injection_env.py
├── contract/test_upload_format.py / test_account_hardening.py / test_model_access.py
├── integration/test_obs_rds.py / test_compose_reverify.py / test_two_replica.py（marker+env 守卫）
└── unit/test_migrations_version_ledger.py（V36 断言扩展）
```

**Structure Decision**: 沿仓库单项目布局。归一化放 `media/normalize.py`（与 probe/frames 同层，047 T007 指定路径）；**全部新增在架构门禁扫描权威外**（platform/media/llm/web，R13b）；不编辑 agent_api.py 与 agent 分发三模块（X 零改动可判定）；邀请/配额/改密走 app.py 普通路由闭包 + repo 助手（007 先例）；华为部署资产独立 `deploy/huawei/`（override 范式，不破坏既有单机 compose）；格式矩阵台账文件态（demo_corpus 先例，媒体不入 Git）。

## Complexity Tracking

> 无宪法违反项，本表为空。

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| （无） | — | — |