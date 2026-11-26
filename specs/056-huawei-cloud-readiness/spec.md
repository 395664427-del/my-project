# Feature Specification: 华为云部署就绪整改（`056-huawei-cloud-readiness`）

**Feature Branch**: `056-huawei-cloud-readiness`（规格分支名；沿仓库单工作树惯例，当前 git 工作分支 `kimi/agentic-video-deep-reasoning`，不另建分支）
**Created**: 2026-11-24
**Status**: Spec Complete · Ready for Plan
**Migration Slot**: `V36`（每用户配额列 / 邀请凭证与注册限流审计 / 媒体归一化 provenance 加法列；时基复用 V25 `timebases`，不重复建表。`V33` 归 `047`，`V35` 归 `055`，不占用）
**Upstream Contracts**: [Constitution v1.6.0](../../.specify/memory/constitution.md)、[003 platform-backend](../003-platform-backend/spec.md)（compose 全栈/云安全门）、[007 accounts-and-model-profiles](../007-accounts-and-model-profiles/spec.md)（账号/模型档案/台账）、[047 long-video-tiered-context](../047-long-video-tiered-context/spec.md) **US1**（入库归一化与三源时基，本 spec 承接实施）、[deployment.md](../../docs/agentic-video-platform/deployment.md)、[SECURITY.md](../../SECURITY.md)、[specs/_registry/README.md](../_registry/README.md)
**Input**: 用户描述："我们这个项目准备华为云了，当前项目需要做哪些整改；模型配置要在界面可以配置（目前后台写死的，前台必须要能配置）；必须支持多用户；必须支持容器化；各种视频格式都能传。" 评估依据：2026-11-24 `/speckit-analyze` 华为云就绪度审计（四路只读代码审计 + 宪法/注册表交叉核对，**28 项发现：1 CRITICAL / 12 HIGH / 13 MEDIUM / 2 LOW**，发现编号 D/E/F/C/B 在下文引用）。

## 0. 问题陈述与范围边界

**前提纠偏（审计结论，必须如实传达）**：用户诉求中的三项"必须"在平台层**已有相当实现**，本 spec 不是从零重建，而是补齐真实缺口并完成华为云实证：

- **模型配置前台可配——已实现**（007 FR-006–011，18/18 任务）：`web/models.html` 对所有登录用户开放档案增删改/带图测试/激活/设默认，Key Fernet 加密入库、API 只回掩码，聊天/提交页按档案切换（`web/app/views/models.js:683-725`、`platform/app.py:2904-3127`）。"写死"的只是**预设默认值与兜底模型名**（`platform/modelconfig.py:128-235`、`config.py:41-42`），不是运行时配置本身。若界面呈现"不可配"，先查管理台策略开关 `allow_user_config`（关闭时表单只读，`models.js:918-925`）。
- **多用户——核心已实现**（007 FR-001–005/015）：用户级隔离 + 同形 404、scrypt 口令、JWT+epoch 吊销、登录限流与锁定、三级角色、管理台、游客一次性令牌、租户配额、逐笔 token 台账。
- **容器化——单机 compose 全栈已落地**（003 T059–T090，95 项）：PG16 + MinIO(S3) + Redis + migrate + 独立 worker + 可选 Caddy TLS + GC；非 root/只读根文件系统/cap_drop/no-new-privileges；生产 fail-fast。**但整栈验证停在 2026-10-20**（003 T074），早于 040/043/055 的全部新状态。

**真实缺口（六组，审计证据锚点）**：

1. **格式上传割裂与归一化缺失**：后端 `/api/videos` 已无扩展名白名单（ffprobe 解码验证即收，`app.py:759-786`），但首页/聊天前端门禁只放行 6 扩展名（`welcome.js:210-213`、`chat.js:719-722`）；content_type 写死 `video/mp4`（`app.py:792,817,2644`）；**宪法 v1.5.0 媒体归一化 MUST 零实现**（D1 CRITICAL：047 0/39，`media/normalize.py` 不存在，未登记技术债）；入库只验 ffprobe 而分析管线走 cv2（wheel FFmpeg 解码能力不同）， exotic 编码可能"入库通过、任务才失败"（E9）；上传请求内同步全解码 count_frames 最长 900s（`probe.py:93`）；ffprobe 缺失逃逸为裸 500（`app.py:785`，C2）。
2. **华为云零适配零实证**：src/deploy/scripts 无任何华为适配代码；OBS（S3 兼容）/RDS（PG 双方言迁移至 V35）原理可接但**从未实测**；权重部署期从 GitHub 拉取（`fetch_smallmodel.sh:13`，国内出口/气隙风险）；镜像只装 [storage,agent,redis]，无 onnxruntime/torch（`Dockerfile:26`）→ 容器内检测/嵌入降级；compose 无资源 limits、镜像未 digest 固定、worker 健康检查仅 pgrep（E13）；**055 实现 72 个文件未提交**，从 HEAD 构建镜像会丢功能（E6）。
3. **模型接入缺口**：SSRF 域名白名单仅 env（`PANOPTES_MODEL_URL_ALLOWED_HOSTS`），不在管理台可改集合（`modelconfig.py:78-84`、`app.py:3416-3419`）——沿用火山白名单会拒华为域名且 UI 无法加白（E2）；预设目录 7 项无华为（E15）；import-local 写死火山模型名（`app.py:3198-3204`）、CLI 网关识别只认火山特征（`llm/credentials.py:27`）；客户端默认发 `thinking={"type":"disabled"}` 仅窄文案 400 才重试（`llm/client.py:161-203`），MaaS 兼容性未实测（E16）；兜底模型名散布约 10 处（F6）；网关切换无 gt_v2 回归任务（D2，宪法 VI）。
4. **多用户运营级缺口**：注册端点无限流（`app.py:589-620`）；邀请码=可复用、无过期的裸 tenant id（`app.py:600-605`）（E3）；无每用户存储/任务配额（E11）；无自助改密/密码找回（007 明示范围外，E12）；model_profiles 无 tenant_id 的隔离口径未文档化（F3）。
5. **多副本阻塞**：jwt/media/secret 三钥仅文件、缺失即逐实例自动生成、无 env/KMS 注入口（`config.py:529-558`）→ 跨副本令牌失效（E5）；SSE 进程内总线（`events.py:20-45`）、reasoning jobs 内存集合（`app.py:3530`）、单一共享 /data 卷（`compose.yaml:8-9`）；文档自认"无多副本 SSE"（`deployment.md:82`）（E4）。
6. **大文件与扩展演进**：无分片/断点续传、Caddy 无 body/超时配置、无磁盘检查（E10）；向量存 TEXT 无 pgvector（`migrations.py:328-331`，E14）；GC 默认不启用。

> **架构红线（非目标声明）**：
> - **部署形态 v1 = 华为云 ECS + docker compose**（宪法技术栈约束"全栈 docker compose 编排"合规路径）。**CCE/K8s 编排不在本 spec**：属更换编排形态，须先按宪法 Governance 显式修宪；多副本就绪（US5）是 compose scale/双 ECS 的有界准备，不是 K8s 实现。
> - **零执行循环改动**（宪法 X）：本 spec 全部是平台层/入口层/部署层整改，不触碰 `core.handle_turn`/`loop.dispatch` 冻结符号，**分发指纹必须不变**；不新增第二执行器/RunStore。
> - **不重建模型档案 CRUD**（007 已交付）；模型配置 UI 不得引入模式闸门或割裂流程（宪法 IX：聊天保持 视频+提示词+模型档案+effort）。
> - **不做邮件服务/SSO/MFA/计费**（007 边界延续）；密码找回保持管理员中介并如实声明，不得暗示已发邮件。
> - **只承接 047 US1**（T005–T012 入库归一化与三源时基）；047 US2+ 五级上下文/冷建档/进化底座不在本 spec，047 其余故事不受影响（注册表已登记承接关系）。
> - **不做在线 RTSP 实时链路**（017 territory）；不引入新模型权重/标定；GT 与真实网关回归完成前**一切质量指标 provisional**，不得宣称准确率（宪法 VI）。
> - **凭证纪律**（宪法 VIII）：三钥与模型 Key 的任何注入/轮换路径不得明文落日志、报告、测试快照；模型 Key 保持加密入库 + API 掩码。
> - **安装器形态红线**：一键包 MUST 封装 docker compose（宪法合规）；原生裸机 pkg/msi、原生 Windows 服务不在 v1（须先修宪）；权重内嵌离线包须先过许可审查（D-5/D-7）。
> - **分发红线**：重包（镜像 tar/权重）MUST NOT 入 git Release（Gitee ≤100MB/GitHub ≤2GB）；镜像走 registry（SWR/GHCR）、大二进制走 OBS；私有 token/签名密钥 MUST NOT 入仓库或落日志（宪法 VIII）。

---

## User Scenarios & Testing *(mandatory)*

### User Story 1 - 通用视频格式上传与入库归一化 (Priority: P1 · MVP)

用户从任意入口（首页/聊天/提交页/检索页）上传任意常见格式的监控录像（mp4/mov/mkv/avi/flv/wmv/webm/ts/m2ts/m4v/3gp/mpg/mpeg/mts/vob/rm/rmvb/asf/f4v/ogv 等），不再被前端扩展名门禁拦截；平台按**真实容器**（而非扩展名）识别，非标准容器/损坏音轨无损归一化为可拖拽点播的 faststart MP4 并记录来源 provenance，原件保留；分析管线与浏览器播放共享同一三源时基；无法解码的文件得到双语诚实拒绝而不是裸 500 或"入库通过、任务才失败"。

**Why this priority**: "各种视频格式都能传"是用户显式 MUST；其中归一化是**宪法 v1.5.0 MUST 且零实现（D1 CRITICAL）**，是当前唯一 CRITICAL 债。前端门禁与 content_type 误标是用户可直接感知的阻断。047 US1 规格现成，承接实施收益最大。

**Independent Test**: 格式矩阵语料（≥20 种容器 + 22 段 MPEG-PS/VFR 真实素材）逐格式上传：受理/归一化/拒绝逐条落台账；MPEG-PS 伪装 .mp4 + 损坏 mp2 音轨样本归一化后浏览器可播、三口径时基误差 <0.1s；mkv/webm 入库 MIME 真实；损坏文件/缺 ffprobe 得 422/503 双语错误。

**Acceptance Scenarios**:

1. **Given** 一个 .flv/.wmv/.mkv 文件，**When** 从聊天入口上传，**Then** 前端不拦截、服务端解码验证受理、登记与播放使用真实 MIME，浏览器可播。
2. **Given** 实为 MPEG-PS 且携带损坏 mp2 音轨的 .mp4 文件，**When** 入库，**Then** 无损 remux 为 faststart MP4、安全弃音轨、记录 `source_container`/`audio_status`/原件内容哈希，界面可拖拽播放任意时刻（047 US1 口径）。
3. **Given** ffprobe 可解但分析解码器（cv2 路径）不兼容的编码，**When** 入库，**Then** 生成兼容分析副本（转码）或在入库时显式声明能力缺口；不得无声明地"入库通过、任务失败"。
4. **Given** 无法解码的文件或 ffprobe 缺失，**When** 上传，**Then** 422/503 双语诚实错误（含原因类别），零裸 500。
5. **Given** 30 分钟级大文件，**When** 上传，**Then** 快探在请求内限时返回（count_frames 后台化、进度可查），不因同步全解码触发代理超时。
6. **Given** 格式矩阵语料，**When** 受理实测，**Then** 逐格式台账（受理/归一化方式/分析兼容/拒绝原因）100% 落记录，未实测格式不得宣称支持。

---

### User Story 2 - 华为云容器化部署实证 (Priority: P1)

运维按双语部署指引在华为云 ECS 一键起全栈（SWR 镜像 + RDS PostgreSQL + OBS 对象存储 + ELB HTTPS + Redis），上传→任务→产物端到端可用；重启 worker/整栈 down-up 不丢终态、产物可取回；权重从部署侧受控源（OBS/内网）获取并校验；容器内能力降级（无检测/嵌入权重）在能力接口与界面如实声明。

**Why this priority**: "必须支持容器化 + 上华为云"的主干。单机 compose 路径已存在但验证过时（E6），华为托管服务零实测（E1）；不实证就不能说"支持华为云"。

**Independent Test**: 华为云真实环境按模板 compose up 连续 3 轮：ready 全绿 → 登录/上传/任务/产物 → 重启 worker 与整栈 down-up 后终态明确、产物 SHA-256 一致；OBS/RDS 真实读写证据落 validation；无华为环境时本地 compose 3 轮必须先过，华为项 BLOCKED 诚实。

**Acceptance Scenarios**:

1. **Given** 华为云环境（RDS/OBS/SWR/ELB），**When** 按环境模板 compose up，**Then** `/api/health/ready` 全绿，上传→任务→产物可取回（真实证据，非投影）。
2. **Given** 全栈运行中，**When** 重启 worker 或整栈 down/up，**Then** 任务终态明确、已完成产物 SHA-256 一致、存储对象可重新解析。
3. **Given** 镜像未含检测/嵌入权重，**When** 查询能力接口与界面，**Then** 降级项 100% 显式声明（含原因），不伪造"未检出"。
4. **Given** 权重托管于 OBS，**When** 部署期获取，**Then** sha256 校验通过、不依赖公网 GitHub 出口；许可审查有记录。
5. **Given** 生产配置含不安全项（默认口令/明文模型 URL/Cookie never），**When** 启动，**Then** fail-fast 拒绝（既有纪律延续，华为模板必须全项通过 SECURITY.md 生产清单）。
6. **Given** 当前 HEAD（含已提交的 055），**When** 本地 compose 冒烟 3 轮，**Then** 全过并记录 validation，偿还 2026-10-20 之后的验证债。

---

### User Story 3 - 模型接入华为兼容与前台配置补口 (Priority: P1)

管理员/用户在模型页配置华为 MaaS 或任意 OpenAI 兼容网关（新增华为预设或 custom），带图测试通过后激活并在聊天/任务使用；域名白名单可在管理台界面修改、免重启生效、变更留审计；客户端与网关能力协商（thinking 等可选参数）；网关切换附种子回归对比表。

**Why this priority**: 用户"前台必须能配置"的真实剩余缺口（E2/E15/E16）；白名单不可 UI 配会直接卡死华为网关接入；宪法 VI 要求模型变更回归（D2）。

**Independent Test**: 用真实 MaaS 端点建档案→带图测试→激活→聊天可用；管理台把白名单从火山域改为含华为域→新端点免重启通过；不支持 thinking 的网关返回 400 时兼容协商或诚实归因；gt_v2 回归对比表产出（provisional）。

**Acceptance Scenarios**:

1. **Given** MaaS 端点与 Key，**When** 创建档案并测试，**Then** 快/强模型带图测试通过、可激活、聊天/任务可选用（未通过不得激活，既有门禁延续）。
2. **Given** 白名单已含火山域名，**When** 管理员在 UI 增加华为域名，**Then** 新端点免重启通过 SSRF 校验，变更入审计；生产 https/私网拒绝纪律不放宽。
3. **Given** 网关不支持 thinking 参数，**When** 调用返回 400，**Then** 按网关能力协商降级或诚实归因 `model_error`，不盲重试、不静默吞错。
4. **Given** 网关/模型切换完成，**When** 跑回归，**Then** gt_v2 种子对比表产出并落 validation；真实网关缺失时 BLOCKED 诚实，质量指标 provisional。
5. **Given** 本机配置导入，**When** import-local，**Then** 不写入厂商专属模型名；兜底模型名单一事实源。

---

### User Story 4 - 多用户生产加固 (Priority: P1)

公网开放注册被限流且可审计；邀请凭证一次性/可过期可吊销（不再是可复用裸 tenant id）；每个用户有存储与并发任务配额（管理员可配）；登录用户可自助改密（验旧口令），旧会话立即失效；密码找回保持管理员中介并如实声明。

**Why this priority**: "必须支持多用户"在公网云环境的运营级前提（E3/E11/E12）；注册无限流+可复用邀请码是直接的滥用面。

**Independent Test**: 注册突发超阈值→429+审计；邀请凭证二次兑换失败（同形错误）；超配额上传被双语拒绝；自助改密后旧 JWT 立即失效、新口令可登录；无邮件服务时界面不暗示已发邮件。

**Acceptance Scenarios**:

1. **Given** 注册请求突发，**When** 超过 IP 桶/失败窗口阈值，**Then** 429 + Retry-After 双语，审计计数可查。
2. **Given** 一枚邀请凭证，**When** 第二次兑换，**Then** 失败且与过期/吊销同形（不泄露原因）。
3. **Given** 用户存储配额已满，**When** 上传，**Then** 双语诚实拒绝（含配额信息），不静默截断、不影响既有数据。
4. **Given** 登录用户，**When** 自助改密（旧口令验证通过），**Then** 旧会话立即失效（token_epoch），新口令可登录；弱口令双语拒绝。
5. **Given** 平台无邮件服务，**When** 用户请求找回密码，**Then** 如实声明管理员中介路径，不暗示已发送验证邮件。

---

### User Story 5 - 多副本与密钥治理 (Priority: P2)

运维把 API 扩到 2 副本（compose scale 或双 ECS + ELB）：三钥（会话/媒体/加密）经环境变量或密钥管理服务统一注入，缺失时 fail-fast 或显式声明单副本约束；跨副本登录与媒体令牌有效；SSE 有明确的 sticky session 或跨副本扇出口径并实测；共享状态走共享卷或对象化；限流/锁定/队列领取跨副本无漂移。

**Why this priority**: 多副本是云上可用性的自然需求，但当前有三个硬阻塞（E4/E5）；先治密钥与共享状态，SSE 口径显式化，负载基线 provisional。CCE/K8s 不在 v1（红线）。

**Independent Test**: 双副本注入同一组钥→A 副本登录、B 副本取媒体均有效；未注入钥多副本启动被拒或显式降级声明；SSE 经负载均衡按声明口径不断流；双副本下队列领取/限流/登录锁定一致性实测记录。

**Acceptance Scenarios**:

1. **Given** 2 副本注入相同三钥，**When** 用户在 A 登录、向 B 请求媒体，**Then** 会话与媒体令牌均有效。
2. **Given** 未注入钥，**When** 多副本启动，**Then** fail-fast 或显式单副本约束声明，不静默逐副本自生成不同钥。
3. **Given** SSE 经负载均衡，**When** 按 sticky/扇出口径运行，**Then** 事件流不断（实测记录，provisional）；口径写入部署文档。
4. **Given** 双副本负载，**When** 队列领取/限流/登录锁定，**Then** 跨副本无漂移（DB/Redis 口径），实测基线落 validation。

---

### User Story 6 - 大文件与扩展演进 (Priority: P3)

大文件上传支持分片/断点续传（实现前如实声明单请求限制）；向量索引扩展（pgvector/外置）产出评估报告与口径对照，不静默替换既有索引；GC/保留策略定时化、清理可审计。

**Why this priority**: 体验与规模化演进项，不阻塞上线；宪法允许向量索引形态演进但须口径对照（E10/E14）。

**Independent Test**: 中断上传恢复后已完成分片不重传（若实现）；向量评估报告含检索口径对照与成本；GC 定时清理过期产物且审计可查。

**Acceptance Scenarios**:

1. **Given** 上传中断，**When** 恢复，**Then** 已完成分片不重传（若实现）；未实现时界面如实声明单请求大小限制。
2. **Given** 向量扩展评估，**When** 报告产出，**Then** 含既有口径对照与成本，不静默替换索引代际。
3. **Given** GC 定时启用，**When** 产物超过保留期，**Then** 按策略清理且审计可查，未到期产物不受影响。

---

### User Story 7 - 跨平台一键安装包 (Priority: P2)

运维/用户在 Linux（优先）、macOS、Windows 上以一键方式部署平台：Linux 在线 `install.sh`（预检→生成随机口令与三钥→串行构建/拉取→等就绪→打印访问 URL 与一次性管理员口令）或离线一键包（镜像 tar+compose+权重+签名清单，无公网出口可装）；macOS 复用同一脚本（检测 Colima/Docker Desktop/OrbStack，默认引导开源运行时避 Docker Desktop 企业许可）；Windows 经 WSL2 引导后跑 Linux 脚本。安装器幂等（重跑不毁数据）、可升级（新 digest+加法迁移）、可回滚（上一镜像）、可卸载（默认保留数据卷）。**安装器封装 docker compose（宪法合规）；原生裸机 pkg/msi 与原生 Windows 服务不在 v1。**

**Why this priority**: 用户显式诉求"降低部署难度、搞一键安装包"，Linux 最优先。核心编排资产已在（compose/up_stack/smoke/签名离线包原语），安装器是把这些手工动作脚本化+随机化+离线化，复用度高；但依赖 US2 的 compose 加固/权重受控分发/三钥注入/国内源资产，故列 P2  sequenced after US2。

**Independent Test**: 干净 Linux 机（预检通过）跑 install.sh → ready 全绿 + 上传→任务→产物冒烟过 + 打印一次性口令；离线包在无公网机 docker load+install 成功；重跑幂等不丢数据；macOS/WSL2 引导路径文档化（无真实测试机标 BLOCKED，quickstart §7）。

**Acceptance Scenarios**:

1. **Given** 干净 Linux 机（Docker 已装/可装、资源达标），**When** 跑 install.sh，**Then** 自动生成随机口令与三钥 .env、串行构建/拉取、等 ready、打印 URL+一次性管理员口令；冒烟上传→任务→产物通过。
2. **Given** 无公网出口的目标机，**When** 用离线一键包（镜像 tar+compose+权重+签名清单），**Then** docker load+install 成功达 ready；权重内嵌须先过许可审查，否则只打运行时受控拉取。
3. **Given** 已安装实例，**When** 重跑 install.sh，**Then** 幂等不毁数据卷；`--upgrade` 拉新 digest+加法迁移；`--rollback` 回上一镜像；`--uninstall` 默认保留数据（`--purge` 显式才删）。
4. **Given** macOS/Windows 用户，**When** 按平台引导，**Then** macOS 检测/引导开源 Colima/Rancher 后复用脚本；Windows 经 WSL2+Docker Desktop/Rancher 跑 Linux 脚本；原生 Windows 服务如实声明"不在 v1，经 WSL2 支持"。
5. **Given** 低配机/端口冲突/架构不符，**When** 预检，**Then** 明确双语拦截原因（构建 Docker VM ≥12GB、运行最低内存/磁盘、x86_64/arm64），不静默失败。

---

### Edge Cases

- **exotic 容器（rmvb/vob/asf）依赖 FFmpeg 构建**：以实测台账为准；不可解码诚实拒绝，不计为失败，不宣称支持。
- **VFR/容器时长≠视频流时长**：三源时基（实测 PTS 表 + 流时长 + 解码帧数），禁用"帧号/声明 fps"线性估算（宪法媒体条款、047 口径）。
- **上传中断/磁盘满**：诚实错误 + 临时文件清理，不留半入库记录；磁盘空间不足提前双语告警。
- **同内容哈希重复上传**：沿用既有去重/独立性口径（043 T124），不产生重复计数。
- **MaaS 网关非标准错误/鉴权形态差异**：诚实归因 `model_error` 并保留原话类别，不伪造"未检出"；Bearer+OpenAI 路径不被接受时明确 capability_gap。
- **白名单清空**：语义=任意公网域名放行（既有），UI 修改时必须双语提示安全影响。
- **配额收缩**：管理员下调配额不删除既有数据，只限制新增；超额现状如实显示。
- **密钥轮换/恢复**：旧钥加密备份与数据库成对还原（SECURITY.md 口径）；轮换期媒体令牌失效必须诚实提示。
- **ELB 超时 < 探测时长**：快探+后台化避免 504；代理超时配置写入华为模板。
- **多副本无 Redis**：限流退化为进程内会漂移——compose 默认注入 Redis；自定义部署缺失时如实声明。
- **邀请凭证与游客令牌并存**：两套一次性凭证口径一致（哈希入库/单次/可吊销），不得互相降级复用。
- **安装器低配/端口冲突/Docker 缺失**：预检双语拦截（构建 VM ≥12GB、运行最低内存/磁盘、端口占用、Docker 未装/无权限），不静默失败；国内出口失败引导离线包。
- **权重许可未清**：离线包不得内嵌未审查权重（D-5/D-7），降级为运行时受控拉取并声明。
- **安装器重跑/升级中断**：幂等保留数据卷；升级中断回滚上一镜像；迁移加法不回填。
- **Docker Desktop 企业许可**：macOS/Windows 默认引导开源 Colima/Rancher，避免许可风险。
- **WSL2 未启用/Apple Silicon 架构**：引导启用 WSL2；多架构镜像（x86_64/arm64）按 arch 拉取。
- **私有 token 过期/无效**：诚实 401 + 双语引导重新配置，不静默失败、不落日志明文。
- **GitHub 国内不可达**：回退 Gitee 镜像（源码/脚本）/SWR（镜像）/OBS（大文件）；离线包不依赖在线 git。
- **Gitee 附件超 100MB / GitHub 超 2GB**：发布流水线拒绝上传重包到 git Release，引导 OBS/registry；双仓库不同步→manifest 校验失败。

## Requirements *(mandatory)*

### Functional Requirements

#### 格式上传与归一化（US1）
- **FR-001**: 所有上传入口（首页/聊天/提交/检索）MUST 口径一致：不得以客户端扩展名/MIME 白名单拒绝；受理以服务端解码验证为准。
- **FR-002**: MUST 建立格式接收矩阵（≥20 种常见容器枚举）并逐格式实测落台账（受理/归一化方式/分析兼容/拒绝原因）；矩阵外格式按同一解码验证口径处理；未实测格式不得宣称支持。
- **FR-003**: 入库 MUST 识别真实容器（非扩展名）；非标准容器（MPEG-PS 等）/损坏音轨 MUST 无损归一化为 faststart MP4 并记录 provenance（source_container/audio_status/原件哈希），原件保留（承接 047 US1 T007/T012）。
- **FR-004**: 归一化 MUST 覆盖分析解码兼容性：stream-copy 不兼容分析路径时 MUST 转码分析副本或入库时显式 capability_gap；不得无声明地"入库通过、任务失败"。
- **FR-005**: 媒体登记与播放 MUST 使用真实探测 MIME；不得写死 video/mp4。
- **FR-006**: 上传 MUST 快探限时返回（count_frames 后台化、进度可查）；解码失败/依赖缺失 MUST 双语诚实错误（422/503），零裸 500。
- **FR-007**: 文件选择器 MUST 显式扩展名列表 + 全部文件提示；拖拽与选择同口径。
- **FR-008**: 入库/点播/分析三口径时基 MUST 经三源交叉校准（误差 <0.1s）；VFR MUST 用实测 PTS 表（承接 047 US1 T008/T009）。

#### 华为云部署（US2）
- **FR-009**: MUST 提供华为云环境模板（OBS/RDS/SWR/ELB HTTPS+可信代理/密钥注入/MaaS 网关）与双语部署指引；模板 MUST 通过 SECURITY.md 生产清单全项。
- **FR-010**: 对象存储 MUST 经 OBS 真实集成验证（上传/Range 播放/产物同步/重启重解析）；关系库 MUST 经 RDS PostgreSQL 真实验证（迁移/队列租约/重启恢复）。
- **FR-011**: compose 全栈 MUST 在当前 HEAD 重新验证（3 轮 + worker 重启 + down/up 产物 SHA-256 一致），记录落 validation；055 工作树 MUST 先提交。
- **FR-012**: 模型权重 MUST 可从部署侧受控源（OBS/内网）获取并 sha256 校验；不得依赖公网 GitHub 出口；许可审查有记录。
- **FR-013**: 容器能力降级（无检测/嵌入权重等）MUST 在能力接口与界面如实声明（含原因），不伪造"未检出"。
- **FR-014**: 镜像 MUST 可 digest 固定；服务 MUST 配资源 limits；worker MUST 有就绪探针；GC/保留 MUST 可定时启用。
- **FR-015**: 生产启动 MUST 保持不安全配置 fail-fast；华为模板不得引入绕过项。

#### 模型接入（US3）
- **FR-016**: 预设目录 MUST 新增华为 MaaS（OpenAI 兼容）预设；custom 预设 MUST 覆盖任意网关。
- **FR-017**: SSRF 域名白名单 MUST 可在管理台 UI 配置、免重启生效、变更留审计；生产 https/私网/环回拒绝纪律不得放宽。
- **FR-018**: 本机配置导入 MUST 网关无关（不得写厂商专属模型名）；CLI 网关识别不得厂商专属。
- **FR-019**: 模型客户端 MUST 与网关能力协商可选参数（thinking 等）；4xx 不得盲重试；失败诚实归因并保留错误类别。
- **FR-020**: 网关/模型切换 MUST 产出 gt_v2 种子回归对比表（宪法 VI）；真实网关缺失 BLOCKED 诚实；质量指标 provisional。
- **FR-021**: 兜底模型名 MUST 单一事实源；档案字段为空时按文档化默认链解析。

#### 多用户加固（US4）
- **FR-022**: 注册 MUST 限流（IP 桶 + 失败窗口，复用登录限流机制）；突发注册 MUST 可审计。
- **FR-023**: 邀请机制 MUST 一次性或可过期可吊销（哈希入库，同游客令牌口径）；不得以可复用裸 tenant id 作邀请码。
- **FR-024**: MUST 支持每用户存储配额与并发任务上限（管理员可配，默认值文档化）；超额 MUST 双语诚实拒绝，不静默截断、不删除既有数据。
- **FR-025**: 登录用户 MUST 可自助改密（旧口令验证）；改密 MUST 立即失效旧会话（token_epoch）；密码找回保持管理员中介并如实声明（无邮件服务）。
- **FR-026**: 模型档案隔离口径（user/system scope、无 tenant_id）MUST 文档化为显式设计并在管理台说明；不得让"租户隔离"表述与实现长期不一致。

#### 多副本与密钥（US5）
- **FR-027**: 三钥（会话/媒体/加密）MUST 支持环境变量/密钥管理服务统一注入；多副本缺失统一注入 MUST fail-fast 或显式单副本约束声明；注入过程不得明文落日志（宪法 VIII）。
- **FR-028**: 多副本部署 MUST 明确共享状态路径（共享卷/对象化）或显式单副本约束；SSE MUST 有 sticky session 或跨副本扇出口径，文档化并实测。
- **FR-029**: 2 副本负载 MUST 产出 provisional 基线（跨副本登录/媒体/队列领取/限流/锁定一致性）。

#### 演进与门禁（US6 + 跨故事）
- **FR-030**: 大文件上传 SHOULD 支持分片/断点续传（P3）；实现前 MUST 如实声明单请求限制与代理超时配置。
- **FR-031**: 向量索引扩展 MUST 先出评估报告（口径对照+成本），不得静默替换既有索引代际。
- **FR-032**: 所有新增用户可见字符串 MUST 同批 zh/en（宪法 IV）；分发指纹不变、架构 count_growth=0、双语 missing=0、密钥扫描 0 新增命中（宪法 X/IV/VIII）。

#### 跨平台一键安装（US7）
- **FR-033**: Linux 一键安装脚本 MUST 预检（OS/arch/内存/端口/Docker）→ 生成随机口令与三钥 .env → 串行构建/拉取（复用 up_stack.sh 防 OOM）→ 等 `/api/health/ready` → 打印 URL+一次性管理员口令；幂等重跑 MUST 不毁数据卷。
- **FR-034**: 离线一键包 MUST 含镜像 tar+compose+.env 模板+安装脚本+manifest 签名（扩展 build_offline_bundle.py）；目标机 docker load+install 无公网出口可装；权重内嵌 MUST 先过许可审查（D-5/D-7），否则只打运行时受控拉取并声明。
- **FR-035**: 安装器 MUST 封装 docker compose（宪法技术栈约束合规）；原生裸机 pkg/msi 不在 v1（须先修宪）。
- **FR-036**: macOS MUST 复用同一脚本（检测 Colima/Docker Desktop/OrbStack，默认引导开源 Colima/Rancher 避 Docker Desktop 企业许可）。
- **FR-037**: Windows MUST 经 WSL2 引导（wsl --install + Docker Desktop/Rancher → Linux 脚本）；原生 Windows 服务不在 v1，如实声明"经 WSL2 支持"。
- **FR-038**: 升级/回滚/卸载 MUST 安全：升级=新 digest+up（加法迁移自动）；回滚=上一镜像；卸载默认保留数据卷（`--purge` 显式才删）。
- **FR-039**: 安装器 MUST 资源预检（构建 Docker VM ≥12GB、运行最低内存/磁盘）+ 多架构（x86_64/arm64）；国内镜像源（SWR/pip/apt）可配。
- **FR-040**: 首启管理员口令 MUST 随机生成一次性展示（生产 fail-fast 禁默认）；三钥生成/注入与 US5 口径一致；安装日志不落明文口令/密钥（宪法 VIII）。
- **FR-041**: 安装器/发布 MUST 支持多源分发渠道（GitHub/Gitee 源码与脚本、GHCR/SWR 镜像、OBS/S3 大二进制）；私有渠道下载 token MUST 经 env 注入不落日志（宪法 VIII）；下载 MUST sha256 + manifest 签名校验；国内渠道不可达时 MUST 有回退（Gitee/OBS）。
- **FR-042**: 发布流水线 MUST 镜像 digest 固定推 SWR/GHCR + 离线包上传 OBS + GitHub/Gitee Release 附轻量安装器/manifest/sha256 + 双仓库同步；**重包（镜像 tar/权重）MUST NOT 托管于 git Release**（Gitee 单附件 ≤100MB/仓库 ≤1GB、GitHub 单文件 ≤2GB 限制）；权重内嵌须许可审查（D-5/D-7）。

### Key Entities

- **FormatMatrix（格式接收矩阵）**: 逐容器/编码的受理实测台账（受理状态/归一化方式/分析兼容性/拒绝原因/实测日期/FFmpeg 构建指纹）；服务端解码验证为唯一受理权威。
- **MediaProvenance（媒体来源溯源）**: 真实容器/归一化状态/弃音轨标记/原件哈希/时基版本（承接 047 US1，复用 V25 timebases，加法列落 V36）。
- **UserQuota（用户配额）**: 存储上限/已用/并发任务上限；管理员可配；超额拒绝留审计。
- **InviteCredential（邀请凭证）**: 哈希入库/单次或可过期/可吊销/签发人；与 guest_tokens 同口径。
- **DeploymentEvidence（部署实证记录）**: 环境（本地/华为云）/轮次/ready 状态/产物哈希/重启恢复/OBS/RDS 读写证据；BLOCKED 槽位诚实。
- **KeyInjectionPolicy（密钥注入策略）**: 三钥来源（文件/env/KMS）/多副本一致性校验/轮换与备份配对；不落明文。
- **InstallManifest（安装清单）**: 版本/镜像 digest/架构/权重 sha256/许可状态/签名（离线包 manifest 扩展）；安装态文件记录已装版本/卷/口令已展示标记；文件态非 DB 权威。
- **DistributionChannel（分发渠道）**: 类型（git/registry/object-store）/base URL/私有鉴权方式（PAT/私人令牌/docker login/签名 URL）/区域（国际/国内）；重包宿主规则（镜像→registry、大二进制→OBS、轻量→git Release）；token 不落日志。

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001（格式受理）**: 格式矩阵 ≥20 种容器逐格式台账 100% 落记录；可解码格式受理率 100%；归一化产物浏览器可播率 100%（22 段 MPEG-PS/VFR 语料，047 SC-001 口径）；三口径时基误差 <0.1s；不可解码 100% 双语诚实拒绝，裸 500 计数 0。
- **SC-002（部署实证）**: 本地 compose 当前 HEAD 3 轮全绿 + 重启/down-up 产物 SHA-256 一致；华为云真实环境 ready 全绿 + 上传→任务→产物 + OBS/RDS 真实读写证据落 validation；无华为环境时对应项 BLOCKED 诚实，不得以本地结果冒充华为云实证。
- **SC-003（模型接入）**: 真实 MaaS 档案带图测试通过并可激活使用；白名单 UI 修改免重启生效（契约测试）；gt_v2 回归对比表产出（provisional，无准确率宣称）。
- **SC-004（账号加固）**: 注册限流/邀请一次性/配额强制/自助改密旧会话失效 100% 契约测试通过；弱口令与超额拒绝双语齐备。
- **SC-005（多副本，provisional）**: 2 副本跨登录/媒体/队列/限流一致性实测记录；SSE 口径文档化 + 实测；未实测项不得宣称"支持多副本"。
- **SC-006（能力诚实）**: 容器降级项 100% 在能力接口与界面声明（含原因）；伪造"未检出"计数 0。
- **SC-007（门禁）**: 分发指纹不变（`dispatch_fingerprint.py --check`）、架构 count_growth=0、双语 missing=0、密钥扫描 0 新增命中、ruff 与 scoped 测试全绿。
- **SC-008（演进，P3 provisional）**: 断点续传实现或如实限制声明；向量扩展评估报告产出（口径对照+成本）；GC 定时清理审计可查。
- **SC-009（一键安装，provisional）**: 干净 Linux 机（预检通过）一键安装达 ready + 上传→任务→产物冒烟过；离线包无公网装成功；重跑幂等不丢数据；macOS/WSL2 引导路径文档化+实测；无真实测试机对应项 BLOCKED 诚实，不得以脚本干跑冒充真机安装。
- **SC-010（分发渠道，provisional）**: 发布流水线产出 digest 固定镜像（SWR/GHCR）+ OBS 离线包 + GitHub/Gitee Release 轻量附件 + 统一 sha256/签名；私有渠道 token 鉴权下载成功且日志无明文；国内渠道（Gitee/SWR/OBS）可达；重包不入 git Release（契约校验）；无真实发布账号对应项 BLOCKED 诚实。

## Assumptions

- **部署形态默认 ECS + docker compose**（宪法技术栈约束合规、单机路径已验证、整改量最小）；CCE/K8s 须先显式修宪，不在 v1。用户可在 `/speckit-clarify` 推翻此默认。
- **格式口径="可解码即受理"**：矩阵枚举 ≥20 种常见容器；exotic 格式（rmvb/vob 等）依赖 FFmpeg 构建，以实测台账为准，不可解码诚实拒绝不计失败。
- **512MB 默认上传上限延续**（管理员可调）；断点续传列 P3，不阻塞上线。
- **自助改密默认纳入**（登录态+旧口令验证）；密码找回保持管理员中介（无邮件服务，007 边界）；SSO/MFA 不在 v1。
- **每用户配额默认值**：存储 20GB/用户、并发任务 2/用户（管理员可配；此为运营默认非质量声明）。
- **华为真实环境与 MaaS 网关由用户提供**；缺失时对应实证/回归任务 BLOCKED 诚实，离线可验证项（本地 compose/契约测试/格式矩阵本地语料）先行。
- **047 US1（T005–T012）由 056 承接实施**，注册表已登记；047 其余故事（US2+ 五级上下文/冷建档）不受影响、不被本 spec 阻塞。
- **三钥注入支持 env/文件/KMS sidecar 三形态**；明文永不落日志（宪法 VIII）；模型 Key 加密入库+掩码机制不变。
- **055 工作树（72 文件）先提交并过门禁**，本 spec 实现基于提交后 HEAD（E6 前置）。
- **迁移槽 V36**（配额/邀请/注册审计/媒体 provenance 加法列）；时基复用 V25，不重复建表；具体 DDL 以 plan/data-model 为准。
- **gt_v2 回归与一切质量指标 provisional 纪律延续**（宪法 VI）；本 spec 不产生准确率宣称。
- **一键安装器封装 compose（宪法合规）**；原生裸机 pkg/msi 与原生 Windows 服务不在 v1（须先修宪/独立移植 spec）；Linux 优先、macOS 复用、Windows 经 WSL2。
- **权重内嵌离线包以许可审查为前置**（D-5/D-7）；未清则运行时受控拉取。Docker Desktop 企业许可默认引导开源 Colima/Rancher。
- **安装器依赖 US2 资产**（compose 加固/权重 OBS/三钥注入/国内源/digest）；真机安装验证需干净 Linux/macOS/WSL2 测试机，缺失 BLOCKED 诚实。
- **分发渠道默认 GitHub 主 + Gitee 国内私有镜像 + SWR/GHCR 镜像 + OBS 大二进制**；重包不入 git Release（平台大小限制）；私有 token 经 env、签名密钥不入仓库；真实发布账号（GitHub/Gitee/SWR/OBS）由用户提供，缺失 BLOCKED 诚实。