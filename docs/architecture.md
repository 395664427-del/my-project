# 架构入口 · Architecture

> 10 分钟看懂系统：组件、数据流、边界、安全与当前完成度。
> 不可协商条款见 [项目宪法](../.specify/memory/constitution.md)；逐项需求见 `specs/`。
> 目标架构（011）见 [可交互架构图](agentic-video-platform/architecture.html) 与
> [详细设计](agentic-video-platform/architecture.md)；本文描述当前已实现形态。
> 011 统一 Agent 入口已落地（A0–A4、证据链、Pack/Recipe、预警、多视频、部署 profile、MCP/A2A 最小适配器）；
> A3 仍提交既有 P0–P6，真实网关/100 查询集/边缘节点未验证。见
> [validation.md](../specs/011-agentic-video-platform/validation.md)。

## 1. 一张图

```
浏览器（零构建静态站点 /web）
        │  JWT Cookie 或 API Key
        ▼
FastAPI 网关（platform/app.py）
  ├─ 认证 / 租户+用户作用域 / 语言协商 / 错误形状 / 限流
  ├─ 模型档案（platform/modelconfig.py）── SSRF 校验 ──> OpenAI 兼容网关
  ├─ 任务队列（platform/tasks.py / worker.py）── 子进程 ──> P0–P6 引擎（pipeline/）
  ├─ 对象存储（platform/storage.py）── Local / S3(MinIO)
  └─ 对话 ReAct（agent/agent_runtime.py）── 只读平台工具
        │
        ├── PostgreSQL（生产）/ SQLite（开发测试）
        └── Redis（可选，多副本共享限流）
```

## 2. 组件职责

| 组件 | 入口 | 职责 |
|---|---|---|
| 网关 | `platform/app.py` | HTTP 语义、认证、授权、语言协商、错误形状、静态站点 |
| 认证与密钥 | `platform/security.py` | scrypt 口令、JWT、API Key 哈希、媒体 HMAC token |
| 仓储 | `platform/repo.py` | 所有 SQL；租户/用户过滤；审计、任务、用量、模型档案 |
| 任务执行 | `platform/tasks.py`、`worker.py` | DB 租约队列、子进程执行、取消/超时/恢复、租约 fencing |
| 模型配置 | `platform/modelconfig.py` | 预设、解析优先级、连通性/多模态测试、SSRF 防护 |
| 对话 Agent | `agent/agent_runtime.py` | openjiuwen `ReActAgent`；平台只读工具 + 通用只读工具（时间/计算/搜索/受控抓取/能力清单，`agent/general_tools.py`）；证据帧 OCR/VQA；诚实回退 |
| 引擎 | `pipeline/` | P0 素材体检 → P1 广域初筛 → P2 聚焦 → P3/P4 → P5 定型/渲染 → P6 报告 |
| 场景包 | `scenario/` | 事件类型、严重度、阈值、提示词、双语字段；`extend, never rename` |
| 存储 | `platform/storage.py` | Local/S3 双后端；对象键带租户/用户前缀；Range |
| 运维 | `platform/health.py`、`retention.py`、`vault.py`、`__main__.py` | live/ready、GC、备份、迁移、doctor |

## 3. 任务生命周期

```
POST /api/v1/tasks
  → 幂等/指纹去重 + 配额闸门 + 模型多模态门禁
  → tasks(status=queued)
  → worker/内嵌执行器原子领取（租约 60s，心跳 10s）
  → 子进程 panoptes.cli analyze|scan
      → progress JSONL（阶段事实/预算决策）
      → llm_calls.jsonl（逐笔调用台账）
  → 终态 succeeded|failed|canceled
  → 产物清单同步对象存储（失败不伪造可取回）
```

**诚实降级**：任何异常、超时、租约过期、解析失败都落到明确终态并带可读原因；
任务页的“执行过程”来自引擎进度文件与台账，不是前端估算。

### 3.1 媒体入库归一化（056 US1）

```
POST /api/videos（任意扩展名/MIME，服务端解码为唯一受理权威）
  → 配额预检（users.storage_quota_bytes，0=不限）
  → ffprobe 快探真实容器/编码（container_mime 派生真实 MIME，禁写死 video/mp4）
  → 原件入对象存储（不可变，sha256 恒原件）
  → normalize 决策树：cv2 实测 1 帧经验门
      asis（faststart mp4）/ remux（-c:v copy +faststart，损坏音轨 -an）
      / 不兼容→H.264 yuv420p 分析副本 / capability_gap / rejected
  → 分析副本登记 storage_objects(kind=normalized_video|analysis_video)
  → videos 溯源列（source_container/content_type/ingest_status/…）+ provenance blob
  → rel_path 指向分析就绪文件；GET /api/videos/{id}/ingest 读取状态/溯源
```

原件从不被修改；归一化是确定性 ffmpeg/cv2，零模型调用；时基以实测 PTS 为准（VFR>2% 禁线性估算）。

## 4. Agent 运行时（当前真实状态）

已实现：

- **Harness 层** `src/panoptes/agent/harness/`：`ToolSpec` 目录、`ROLE_TOOLS`、`RoleRegistry`、
  `ToolPolicy`（角色×租户/用户、写操作拒绝）、`HarnessBudget`（迭代/工具/墙钟/token）、
  `SessionKey/ContextWindow`、`DbRunLog`/`JsonlRunLog`、通用 `HarnessRuntime`。
- 对话助手：8 个只读平台工具（含证据帧 OCR/VQA）；工具 vs 写操作边界由策略层执行，
  不再只靠提示词。
- **Opsis P2**：每任务一次批量 ReAct 裁决（`get_p2_evidence` / `get_l0_signals` /
  `get_pack_policy` / `get_budget_state`），模型只能在 `allowed_decisions` 内选择；
  越界/缺证据/解析失败逐候选回退 `_decide` 规则。
- 运行记录：`agent_runs / agent_steps / agent_decisions`（DB v3）；引擎写
  `agent_run.jsonl`，平台在成功/失败/取消路径导入。
- 回退：SDK 不可用/失败/超时/空回答 → 确定性裁决或单次回答，带 `engine_path` 与原因。
- 上限：`agent_max_iterations`、工具调用数、墙钟、并发信号量；模型未返回用量时
  `usage_available=false`，不以 0 冒充。

**未实现（仍属 M2 主体）**：

- P0/P1/P3/P4/P5 的阶段内 agent 裁决（当前仍为确定性规则）。
- Skopos 检索数据面（spec 004）：HTTP `/api/search` 已落地 P0/P1 文本与 P2/P3 视觉
  （默认 EmbeddingGemma 2：文本/图像/视频帧共享 768 维空间，文本走 query/document 非对称 prompt；
  任意视频入库抽帧、视频级 `groups` + 片段级 `clip`、`clip_cosine_v1`/`rrf_fused_v2`；
  SigLIP 2 int8 ONNX 保留为 legacy 代际可回滚）。原生视频整段向量、音频塔、误报记忆与
  语义去重仍未实现。agent 内的检索工具装配仍未接入，当前工具契约返回 `service_unavailable`。
- Aletheia/Noesis 的复核执行（只装配只读证据/报告工具）。
- 跨轮上下文引擎、任务规划（`TaskPlanningRail` / 长任务 loop）、场景包作为 agent 技能包动态加载。

因此：**不能说“视频分析已由 agent 全链路调度”**；可以说“对话与 P2 裁决由 agent 执行，
其余阶段是确定性管线，且决策/运行记录可审计”。

### 4.1 043 统一 InvestigationSession（离线机制状态）

当前工作树已实现统一调查会话的离线机制：`TaskContract → QuestionGraph → 同一 ReAct →
ToolInvocation → typed Observation/Measurement → Claim → Verification → Delivery`。
五类请求共享一个 Session ID、WorkingSet、EvidenceGraph、工具目录和 041 append-only Trace；
停止、重开、取消、恢复、迟到隔离、预算与交付都由该会话裁决。旧 `InvestigationLoop`、
`ReasoningController`、静态 dispatch/Recipe 路由默认 fail-closed，仅保留显式离线回放或
唯一 Session 委托。

`agent/session/runtime.py` 是唯一 ReAct 适配器；`session/service.py` 负责 CAS、停止与恢复；
`platform/investigations_api.py` 提供 Session、工具确认、证据图、覆盖、预算与交付投影。
复合 P0–P6、统计、监测、superpod 与电影索引通过同一 ToolInvocation 分解回写，不再另建 Planner、
Run Store 或回答执行面。

**发布边界**：043 的单元/契约/集成/反例通过不等于真实模型质量；T005 同指纹 REAL_RUN 仍阻塞，
canary/cutover 未批准。独立 GT、真实长视频、多机位、ASR、Provider、PostgreSQL live 与真实浏览器
仍需分别验收。Knowledge Pack 只含声明式知识/SOP/判据/模板/评测引用；新算法必须有真实 Provider、
沙箱与独立证据，不能用包装或安装元数据冒充新能力。

**2026-11-17 收口补充**：`core.handle_turn` 的视频路径已统一到同一 `InvestigationSession`；
默认聊天与后台作业使用同一确定性 Session ID，终态回写覆盖成功/失败/取消。`loop.dispatch`
只输出预算/交付投影，`tools/ops/shape` 为空是刻意契约，不再是工具计划；场景探测只返回
`capability_gap` + 工具上下文，固定 `generic scan` 执行回退已删除。新增
`eval/investigation/cost_report.py` 只做录制尝试的成本/复用/记忆/直接 VLM/预算投影，未知维度
保持 `null`。电影 BUILD 零裁片与 `eval/gt_compare.py` 空根目录误报已修复并回归。以上均为
离线/机制证据，不替代 T005、T064、T158–T165 的真实素材、独立 GT、生产 canary 与发布裁决。

### 4.2 044 后台竞争结果对比与 Harness 成熟度评估

`src/panoptes/eval/benchmark/` 是独立的**后台评测外挂**，通过 `scripts/eval_benchmark.py` 使用；不是生产 Provider，也不进入聊天、Agent 工具目录、模型档案或第二执行路径。没有新增前端、数据库迁移或生产 API。

```text
录制答案 / 模拟 SSE / 经批准的真实外部调用
                   │
                   ▼
        配对、出处、分母与双方成本
                   │
       ┌───────────┼────────────┬──────────────┐
       ▼           ▼            ▼              ▼
   相似度      043 质量评分   Harness 审计   报告盲评
 （像不像）   （谁更可靠）   （机制是否成熟） （是否专业/遵从）
       └───────────┴────────────┴──────────────┘
                   │
                   ▼
       JSONL + 中英双语报告（仅评测产物）
```

外部 VLX-VR 调用使用专用 SSE 客户端：只累积 `delta.content`，丢弃并计数 `reasoning_content`，必须获得 `[DONE]`；支持公开请求 ID 和远程 stop，取消、重启、修订后的迟到内容不生效。每次运行最多一次付费流请求，不自动重试。

私有媒体不直接公开。真实模式在批准后才创建临时 S3 副本和限时 URL，结束或取消后删除并验证；持久 quarantine 与启动/外发前孤儿清理阻止未闭环的新外发。真实视觉调用还必须有 L0 全时覆盖证明，L0 内容不传给竞品。

**当前边界（2026-11-17）**：离线实现与 152 项测试通过；真实 VLX-VR 未运行。新凭证、实际 endpoint、hash 绑定成本、逐案媒体批准、公网临时存储和 L0 attestation 任一缺失都保持 `BLOCKED`。离线测试通过不构成双方质量优势、真实接入成功或 Harness 成熟认证。

## 5. 多租户与安全边界

- 认证主体 = 用户令牌、Cookie 或 API Key；三者共享同一套隔离/配额/审计语义。
- 内容查询 SQL 同时带 `tenant_id + user_id`；管理员只看账号/租户/审计元数据，不看他人内容。
- 对象键 `videos/{tenant}/{user}/...`、`tasks/{tenant}/{user}/...`；存储层二次校验前缀。
- 媒体访问经短时 HMAC token，绑定 tenant/user/task/kind/name；对象存储无公共路径。
- 模型端点：用户可控 URL 必须过 SSRF 校验；生产只允许 HTTPS 且拒绝私网/环回/链路本地。
- 引擎子进程只继承最小环境变量白名单；平台 DB/S3/管理员口令不进入子进程。
- 生产 fail-fast：默认管理员口令、`COOKIE_SECURE=never`、允许 HTTP/私网模型端点 → 拒绝启动。

## 6. 部署拓扑

```
Caddy（TLS/安全头）── api ── db(PostgreSQL)
                       ├── redis（限流）
                       ├── minio（对象存储，控制台仅 127.0.0.1）
                       └── worker ── 引擎子进程
```

- `api` 默认只绑 `127.0.0.1:8080`；对外一律经 Caddy。
- `minio` 的 S3 API 不发布到宿主机；应用使用 `minio-init` 创建的桶级用户，不用 root 凭证。
- 容器：非 root、`no-new-privileges`、`cap_drop: ALL`、只读根文件系统（API/worker/migrate/gc）。
- 小模型权重不进镜像也不进仓库：`scripts/fetch_smallmodel.sh` 按固定 SHA256 拉取到宿主 `var/models/`；
  compose 把 `var` 挂载为 `/data`，引擎把默认的 `var/models/...` 解析为 `/data/models/...`（`PANOPTES_VAR_DIR`）。
  权重缺失时 hazard 包如实降级为 `available=False`，不会把"没跑模型"写成"没检出"。
- 备份：生产要求 `PANOPTES_BACKUP_PASSPHRASE`，密钥文件加密为 `*.key.enc`。

## 7. 扩展指南

### 新增场景包

1. 在 `src/panoptes/scenario/packs/` 新增 `ScenarioPack`，事件类型必须带 zh/en。
2. 在 `scenario/loader.py` 的 `_BUILTIN` 注册（只增不改名）。
3. 补 L0/L4 判据的确定性单测；用 `gt_v2` 跑回归对比表。
4. 平台层不新增领域词汇；如需新 UI 字段，走结构化 facts。
5. 报告结论分类放在包的 `taxonomy`（事故形态 + 当事方 + 关键词），由
   `scenario/taxonomy.py` 统一生成；不要把交通词汇写进 P6。后果等级
   （财产损失/伤人/死亡）视频无法判定，报告固定写“待现场核实”，且不做责任认定。

### 统计型场景包（013 flow_stats，analysis_mode="statistics"）

与事件检测包并列的统计型档位：无事件清单/P1P2 提示词/taxonomy，改声明
`stats: StatisticsSpec`（采样率、切片网格、停走阈值、确认门槛、计数口径）。
编排走 `pipeline/stats_pipeline.py`（确定性台账 + 双语报告 + 截图 + HUD 标注视频），
平台 `mode="statistics"` 分发；聊天经 `flow_stats.ledger.v1` Recipe 路由（宪法 IX）。
台账数字只来自确定性计算；大模型仅做有界轨迹裁决并留痕（`agent/stats_adjudication.py`）。

### 监测型场景包（014 zone_intrusion，analysis_mode="monitoring"）

与统计型并列的监测型档位：声明 `zone: ZoneIntrusionSpec`（切片网格/建轨门槛/滞留
阈值/列车信号判据/裁决上限），任务参数携带区域多边形（1280×720 标准系，预设存
`zone_presets` 表）。编排走 `pipeline/zone_pipeline.py`（区域脚点包含状态机
`perception/zone.py` + 滞留事件化 + 逐事件截图对 + 双语巡检记录 + 区域 HUD）。
列车在场两级判定：`signals/train_presence.py` 免费信号提议 →
`agent/zone_adjudication.py` 大模型逐区间三态裁决（confirmed/rejected/unreviewed，
事件风险按时间区间相交、遮挡不丢标记）。平台 `mode="monitoring"` 分发（zones 必填）；
聊天经 `zone_intrusion.watch.v1` Recipe + mode="monitoring" 桥路由（缺区域明示默认
示例区域，宪法 IX）。事件数字只来自确定性管线；大模型不生成事件、不计数。

### 新增平台工具（对话 Agent）

1. 在 `TOOL_SPECS` 声明名称、面向模型的描述、边界、是否只读。
2. 在 `_make_tools` 中实现，并强制 tenant/user 收窄与输入白名单。
3. 仅加入 `ROLE_TOOLS["assistant"]`；写操作必须返回待确认卡片，不得直接执行。
4. 通用只读工具（时间/计算/搜索/抓取）也走同一 `TOOL_SPECS`；联网工具必须在实现层做
   SSRF/端口/重定向/体积收口，外部内容标注为不可信，不能只靠提示词约束。
5. 补“无工具调用却引用事实”的反例测试。

### 新增 API 端点

1. `principal_of` / 租户作用域；跨用户统一 404。
2. 错误码加 zh/en；响应带 `lang`。
3. 补契约测试（形状/状态码/隔离）与 OpenAPI 覆盖。
4. 写操作审计；涉及 URL 的过 SSRF；涉及文件的过路径白名单。

## 8. 已知结构债

- `app.py` 仍是路由 + 业务辅助的混合体，后续按 `routers/` + `services/` 拆分。
- 前端零构建、无 ESLint/Prettier 门禁；CSP 已兜底但未做完整 DOM XSS 审计。
- 无 MFA/SSO/密码找回；JWT 72h 无刷新。
- 多副本限流依赖 Redis；未配置时退回进程内。

---

## 008 感知层（P0/P4/P5 的加法）

```
P0 场景路由（零 token）
  └─ perception/scene.py：中位光流 + 单应内点率 + 抖动 → 相机模式/场景类型
       └─ models/scene.py::SceneProfile → AnalysisPlan.scene_profile

P4 感知测量（零 token，优先于旧模板链路）
  ├─ perception/detector.py：D-FINE ONNX（11 类）→ 不可用回退 YOLOX COCO（6 类）
  ├─ perception/mot.py：两阶段关联 + 丢失缓冲 + 重识别 + 场景切换重置 + TrackStore
  ├─ perception/geometry.py：地平面单应 / 尺度-TTC / 速度/TTC/PET
  ├─ perception/contact.py：逐 track GrabCut → 掩码间隙 + 身份可分 + 覆盖 + 碰撞后证据
  ├─ perception/features.py → perception/decision.py：逐对特征 → invalid/collision/near-miss/normal
  └─ pipeline/perception_artifact.py：perception.json（场景/标定/轨迹/测量）

P5 定型与裁决
  ├─ p5_annotate.py：v3 confirmed 门禁（有效测量 + 冲击 + 碰撞后证据 + 身份可分 + 证据三元组）
  └─ pipeline/adjudicate.py：top-K 候选的原生像素 ROI 三连帧 + 测量表 → VLM 语义裁决
       └─ 只补模型原话/实体/冲突，不覆盖测量
```

边界：

- 感知权重是运行时资产，清单 `var/models/manifest.yaml` 进仓库，`*.onnx` 不进；
- 许可白名单在 `perception/manifest.py`；AGPL/CC-BY-NC 直接 `license_blocked`；
- 模型缺失/标定失败/掩码退化 → `validity=invalid + invalid_reason`，报告写“无法判定”，
  绝不写“未接触/无事故”；
- 事件 JSON v3 与观影包 1.1 全部为加法字段；旧消费者按“未知枚举→疑似”降级。
