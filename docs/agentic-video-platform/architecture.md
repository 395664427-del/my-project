# Agentic Video Platform 目标架构

> **状态**：设计基线（2026-10-23），对应 `specs/011-agentic-video-platform/spec.md`。
> **可视化**：[architecture.html](./architecture.html)（分层架构、用户旅程、交互模型、Spec 地图、代码结构、证据与部署）。
> **目录结构**：[structure.md](./structure.md) · [deployment](./deployment.md) · [packs](./packs.md) · [validation](../../specs/011-agentic-video-platform/validation.md)。
> **当前实现**：[docs/architecture.md](../architecture.md)；本文描述目标形态，不把未实现能力写成现状。

## 0. 一句话与四个关键决定

一句话：**一个 Agent Core，一套能力契约，一层领域包，一条证据链，多种部署形态，对等开放接口。**

四个关键决定：

1. **一个用户可见 Agent**。Web、CLI、API、MCP、A2A 是同一个 Agent Core 的不同壳；Skopos / Opsis /
   Aletheia / Noesis 是内部角色，不是多个聊天入口。
2. **Answer Ladder**。先判断问题需要多深的证据：能直接回答就回答，能检索就检索，需要看画面就看帧，
   只有复杂问题才进入 recipe 深度分析。不再“有视频就跑固定管线”。
3. **领域在 pack，方法在 recipe，能力在 tool，事实在 Observation**。新增领域只装包、写 recipe、
   补评测，不改平台核心。
4. **证据先于结论**。模型输出只是 Observation；结论必须经过 Claim 判定，带引用、置信状态与局限。
   没有证据就 abstain，不用常识补画面。

## 1. 定位与边界

### 1.1 是什么

一个可云端或本地 Linux 部署的通用 Agentic Video Platform：

- 用户登录后，用自然语言、视频、图片提问；平台理解意图、选择能力、执行分析、给出带证据的回答/报告。
- 统一接入大模型、VLM、小模型、经典 CV、YOLO、自研算法、检索、传感器与业务动作。
- 算法可部署在中心或边缘；同一领域包在云端、本地、混合边缘、气隙环境复用。
- 支持 Web、CLI、API、MCP；目标支持 A2A 与 UI 事件/声明式 UI。
- 对风险内容预警、给建议、走人工确认与处置闭环；不做责任最终认定。

### 1.2 不是什么

- 不是 VMS 替代品；它接在摄像头、视频库、业务系统之上，提供智能体层。
- 不是“通用聊天机器人”；每个结论要落到视频/帧/测量/检索/传感器证据。
- 不做人脸/车牌身份确认，不做跨摄像头身份追踪；只做外观相似线索与人工复核。
- 不是模型训练平台；训练/精调是外部能力，平台消费模型与算法。
- 不是“模型说什么就是什么”；权限、预算、校验、确认由代码执行。

### 1.3 不可协商约束

来自 `.specify/memory/constitution.md`：

- 租户隔离：内容查询必须同时带 `tenant_id + user_id`；配置查询带 `tenant_id`；越权与不存在同形 404。
- 凭证纪律：模型 Key 只经运行时内存/加密库；日志、审计、报告、测试快照不得出现明文。
- 诚实降级：失败不得写成“未检出/成功”；agent 回退必须带 `engine` 与原因。
- 双语：新增用户可见字符串同批补 zh/en。
- 场景包边界：领域词汇/阈值/提示词放 `scenario/packs/`，不写进 P0–P6 或平台层。
- 证据优先：没有证据的结论必须标为推测、放进局限或不输出。

## 2. 架构原则

1. **一个入口，一个 Agent Core**：接口只做协议转换、鉴权、流式输出；意图、计划、能力选择、证据判定只有一份。
2. **先回答后深析**：Answer Ladder 先估算“回答需要多少证据”，再决定是否值得跑 recipe；成本/时长前置展示。
3. **能力即契约**：模型、算法、检索、传感器、动作都通过 CapabilityDescriptor 声明输入输出、成本、延迟、
   版本、限制、健康与降级链；路由不靠硬编码 if。
4. **领域知识进包**：本体、事件、判据、阈值、提示词、报告模板、评测、成熟度都在 pack；核心不出现领域词。
5. **证据先于结论**：Observation → Claim → Answer/Report；每个 Claim 可点击回到帧、片段、测量或原始记录。
6. **确定性优先**：能用规则/几何/测量解决的，不烧 token；模型用于开放语义、跨模态理解与表达；
   测量与模型口供冲突时，确定性测量优先并并列呈现。
7. **诚实降级**：不可用 ≠ 未检出；无结果 ≠ 否定；低置信 ≠ 确认；回退记录 `engine` 与原因；
   超时、跳过、解析失败在界面和运行记录可见。
8. **权限与确认是代码，不是提示词**：工具白名单、租户/用户作用域、写操作确认、预算与并发上限由策略层执行。
9. **可复现**：每次运行记录意图、计划、工具、证据、模型/提示词/包版本与成本；可按同一输入重放。
10. **接口对等**：同一能力在 Web/CLI/API/MCP/A2A 的语义、权限、证据和审计一致；差异必须如实声明。

## 3. 系统上下文

见可视化「整体架构」页签。外部角色与系统：

| 角色/系统 | 关系 | 说明 |
|---|---|---|
| 安全运营 / 校园 / 工业 / 巡检用户 | 使用平台 | 用自然语言、视频、图片提问；确认高成本分析；复核结论 |
| 集成方：业务系统 / 第三方 Agent | 使用 API/MCP/A2A | 把视频分析作为服务调用；不直接接触平台内部 |
| 平台管理员 / 审计员 | 管理平台 | 租户、配额、模型、包、审计；不查看他人内容 |
| 摄像头 / RTSP / ONVIF / 视频文件 | 视频源 | 实时流、录像、上传文件；点位与时间元数据 |
| 业务数据 / GIS / 传感器 | 上下文 | 水位、IoT、MES、地图、工单；用于时空对齐与风险判据 |
| LLM / VLM 网关 | 能力 | 意图、规划、表达、视觉复核；可中心或客户自建 |
| 小模型 / CV / YOLO 运行时 | 能力 | 检测、跟踪、分割、OCR；可中心或边缘 |
| Embedding / 检索服务 | 能力 | 文本/图像/视频帧向量与词法检索 |
| 身份提供方 OIDC/LDAP | 身份 | 登录、角色、租户映射 |
| 业务系统：告警/工单/地图 | 动作 | 预警、派发、处置；必须人工确认 |

## 4. 分层容器

### 4.1 六层

| 层 | 职责 | 关键组件 | 当前状态 |
|---|---|---|---|
| 1. 体验与接口层 | 协议转换、鉴权、流式、UI | Web Chat + Canvas、CLI、REST/OpenAPI、MCP、A2A | Web/API/CLI 部分可用；MCP/A2A 未实现 |
| 2. Agent 核心 | 理解、计划、编排、合成 | 意图与槽位、规划器/Answer Ladder、Recipe 编排器、上下文/记忆、能力路由、策略/预算、回答/报告合成 | 对话 ReAct + Opsis P2 裁决；缺意图/规划/recipe/合成 |
| 3. 能力层 | 执行具体能力 | LLM/VLM、感知/跟踪/几何、经典 CV/自研算法、检索、OCR/ASR、传感器/GIS、动作适配器 | LLM/VLM、感知、检索、OCR/VQA 已有；ASR/传感器/动作未落地 |
| 4. 领域资产 | 领域知识与方法 | Domain Packs、Recipe Registry、Capability Registry、Prompt/Model Registry | 场景包与提示词已有；缺 manifest/recipe/capability registry |
| 5. 证据与数据面 | 事实、结论、引用、存储 | Observation、Claim、Provenance/Citation、PostgreSQL、对象存储、向量索引（当前为 PG/SQLite 中的 `vector_json`）、Redis | 事件证据/测量已有；缺通用 Observation/Claim |
| 6. 平台底座 | 身份、任务、审计、运维 | 身份/租户、任务队列/Worker、审计/配额、密钥/配置、指标/日志/Trace | 003/007 已实现；缺统一 trace 与成本归属到包/能力 |

### 4.2 为什么 Agent Core 要单独一层

当前的 `platform/` 同时承担 API、认证、仓储、存储、任务和 agent 运行时。011 引入意图、规划、
recipe、能力路由、合成、记忆后，如果继续留在 `platform/`，会出现三个问题：

- **边界靠自觉**：HTTP 代码可以直接调模型/工具，绕过策略与证据。
- **测试难切**：无法只测“意图→计划→能力选择”而不启动 FastAPI/DB。
- **多接口不一致**：Web/CLI/MCP 各自接线，权限与确认语义容易分叉。

因此 2026-10-23 已把 `harness`、`agent_runtime.py`、`assistant.py`、`general_tools.py` 提取到
`src/panoptes/agent/`；后续 intent/planning/recipes/composer/memory 都落在这里。详细目录与依赖规则
见 [structure.md](./structure.md)。

### 4.3 依赖规则（摘要）

```text
interfaces → agent → capabilities / evidence / packs
                    → analysis / perception / retrieval → platform core
```

- `analysis` 不得 import `agent`；当前 `pipeline/agent_stage.py` 是唯一例外，recipe runtime 落地后移走。
- `packs` 只放声明与数据，不 import 平台/agent。
- `platform` 不 import `analysis`；引擎继续通过子进程调用，保持凭证与崩溃隔离。
- `interfaces` 不绕过 agent 直接写库或调模型。

## 5. 一次请求的完整生命周期

见可视化「用户旅程」与「整体架构」页签。

### 5.1 输入规范化

输入可以是：一句文本、一个/多个视频、一张/多张图片、当前页面上下文（视频、任务、事件、时间范围、
摄像头/点位）、上一轮对话。规范化负责：

- 指代消解（“这个视频”“刚才那个任务”“上面第二段”）；
- 时间/范围解析（绝对时间、相对时间、时区、视频内相对时刻）；
- 附件识别（视频、图片、片段、任务产物）；
- 口语/缩写/错别字纠正；
- 不确定时要求确认，而不是猜。

### 5.2 三层意图识别 + Slot Filling

意图不是“调一次大模型分类”，而是决定后续加载哪套提示词、上下文、工具和流程。采用三层：

| 层 | 触发 | 成本 | 作用 |
|---|---|---|---|
| L1 规则 | 按钮、显式 video_id/task_id、`继续`、`下一步`、明确包/时间/点位 | 零 | 快、准、稳定；覆盖高频确定性输入 |
| L2 小模型 | 不适合写死规则、但不需要深度推理 | 低 | 输出 intent + slots + confidence；阈值以上直接接受 |
| L3 强模型 | 表达复杂、强依赖上下文、多轮切换、多意图、隐含信息 | 高 | 兜底；输出完整结构化意图与约束 |

输出结构（示意）：

```json
{
  "intent": "analyze | search | observe | compare | report | act | clarify | unsupported",
  "slots": {
    "scope": {"videos": [], "tasks": [], "library": false, "time_range": null, "cameras": []},
    "target": "collision",
    "output": "answer | search_results | brief | report | dossier",
    "hard_constraints": ["不要分析夜间片段"],
    "soft_preferences": ["优先用已有事件"]
  },
  "missing_slots": [],
  "need_clarification": false,
  "clarification_question": "",
  "unsupported_reason": "",
  "confidence": 0.87
}
```

关键规则：

- **unsupported vs unclear**：完全超出能力 → 拒识并说明边界；意图/槽位不足 → 澄清。不要强行归类。
- **硬约束贯穿一轮对话**：用户说“不要改某个文件/不要分析夜间”，后续不得自行更改；软约束尽量满足，
  未满足必须告知。
- **多意图**：拆成有序子任务，先确认再执行；不要只执行第一个。
- **意图切换**：检测到切换时保留旧任务状态，不要静默丢弃。
- **能力自描述**：用户问“你能做什么”时，基于真实能力清单回答，未实现的能力明确说不可用。

评估：Top1/Top3 意图准确率、分意图准确率、拒识准确率/误拒率/漏拒率、澄清触发准确率、澄清后收敛率、
槽位准确率/召回率/必填完整率/更新准确率、约束识别准确率。专属领域目标 ≥99%，通用目标 80–90%，
但必须以自有测试集为准，不引用行业数字当承诺。

### 5.3 Answer Ladder

| 档位 | 典型问题 | 执行方式 | 成本/时延 | 证据要求 | 用户确认 |
|---|---|---|---|---|---|
| **A0 直接回答** | “平台怎么用”“什么是误报”“这份报告怎么看” | 仅 LLM + 平台知识 | 低 | 无需视频证据；必须声明“未看视频” | 否 |
| **A1 检索回答** | “有没有白色面包车”“上周有哪些事故”“找类似画面” | 检索索引/事件/报告/任务产物 | 低–中 | 命中来源、时刻、分档、依据 | 否（只读） |
| **A2 轻量观察** | “这个视频里有几个人”“画面里写的什么”“大概什么时候拍的” | 抽帧 + OCR/VQA/EXIF/画面线索 | 低–中 | 单帧/短片段 Observation + 方法 | 否（低于成本阈值） |
| **A3 深度分析** | “有没有交通事故”“水位是否超警戒”“有没有未戴安全帽” | Recipe DAG + 小模型 + VLM + 测量 + 报告 | 中–高 | 多帧/多模型/测量/复核 | 是（计划 + 预算） |
| **A4 多视频调查** | “追踪嫌疑人”“哪些摄像头何时能看到”“跨视频找同一事件” | 多视频检索 + 时间线 + 地图 + 假设检验 | 高 | 每条结论带视频/时刻/摄像头/证据；不做身份确认 | 是 |

升级规则：

- A0/A1/A2 结果不足时，系统可以**建议**升级到 A3/A4，但必须用户确认。
- 用户也可以主动说“快速回答”或“深度分析”，覆盖系统建议。
- 任何档位都不能把“没查”说成“没有”；A0 必须声明未看视频，A1 必须声明检索范围，A2 必须声明只看了
  哪些帧/片段。
- 成本/时长超过配置阈值时，先给计划预览，再执行。

### 5.4 计划预览与确认

A3/A4、写操作、高风险结论、低置信结果必须先暂停。计划预览至少包含：

- 目标与成功标准；
- 范围：视频、时间范围、摄像头/点位、任务/库；
- 方法与步骤：recipe、能力、并行/条件分支；
- 预计成本、时长、排队位置；
- 数据边界：哪些数据离开边缘/租户/区域；
- 主要局限与可能的降级；
- 输出形态：回答/简报/报告/Dossier。

确认后才产生外部副作用。确认令牌绑定计划版本；计划变更必须重新确认。

### 5.5 执行循环

外层是**显式计划**（DAG/步骤），内层是**受控 ReAct/TAO**：

- **Goal**：本步要证明/产出什么。
- **Context**：已有 Observation、约束、预算、可用能力。
- **Choice**：选择能力/参数/是否升级；只能选已声明、已授权、当前可用的能力。
- **Checkpoint**：每步后校验 schema、证据充分性、预算、时间、安全；不通过则纠正。
- **Correction**：重试、换能力、调参数、缩范围、问用户、诚实失败。

执行约束：

- 工具调用、token、墙钟、并发、成本都有上限；达到上限停止或按声明链降级，并记录。
- 重试/重规划有上限；检测振荡与重复无效动作；复用仍然可信的中间结果。
- 写操作只提议，不直接执行；确认前不产生外部副作用。
- 运行状态持久化；页面关闭/进程重启/网络中断后可恢复；恢复不重复执行已完成的副作用。

### 5.6 重规划层级

| 层级 | 触发 | 动作 | 是否改范围 |
|---|---|---|---|
| 步骤重试 | 瞬时失败/超时 | 同能力重试，退避 | 否 |
| 能力替换 | 能力不可用/质量不达标 | 降级链：边缘→中心、小模型→大模型、算法→VLM 复核 | 否 |
| 局部重规划 | 关键假设不成立/证据不足 | 调整子图、补采样、换 recipe 分支 | 可能缩小 |
| 全局重规划 | 目标/约束变化/预算不足 | 换 recipe 或建议升级档位 | 必须重新确认 |
| 终止/澄清 | 无法满足硬约束/能力缺失 | 诚实失败或问用户 | — |

任何重规划都要记录 diff：改了什么、为什么、对成本和证据的影响。

### 5.7 合成与引用

输出形态由意图、复杂度和用户选择共同决定：

| 形态 | 用途 | 必含 |
|---|---|---|
| 直接回答 | 简单问题、平台知识 | 结论、置信/局限、是否看视频 |
| 检索结果 | 找视频/片段/相似画面 | 来源、时刻、缩略图/片段、分档、依据、动作 |
| 结构化简报 | 单视频/单事件的快速结论 | 结论、证据、状态、局限、建议 |
| 完整报告 | 深度分析、对外交付 | 范围、方法、证据、结论状态、局限、成本/参数、人工复核建议 |
| 多视频调查简报 | 跨视频/时间线/地图 | 时间线、候选关联、证据、覆盖缺口、未解释时段、下一步 |

每条结论必须能回到证据；每个数字/结论带 citation。没有 citation 的句子不能作为 Claim 输出。

## 6. 能力层

### 6.1 CapabilityDescriptor

每项能力必须可查询、可版本化、可评测、可降级。字段示意：

```json
{
  "id": "perception.detect.yolox_s",
  "kind": "detector",
  "modalities": {"input": ["video_frame"], "output": ["bbox", "class", "score"]},
  "tasks": ["vehicle_detection", "person_detection"],
  "deployment": ["central", "edge"],
  "resources": {"gpu": false, "cpu_cores": 2, "memory_mb": 512},
  "cost": {"kind": "compute", "unit": "frame", "estimate": 0.0001},
  "latency": {"p50_ms": 18, "p95_ms": 45},
  "quality": {"benchmark": "traffic_v1", "metric": "mAP50", "value": 0.72, "sample_size": 1200},
  "constraints": {"max_resolution": "4k", "min_object_px": 24, "night": "degraded"},
  "version": "1.3.0",
  "health": "ready",
  "fallback": ["perception.detect.dfine_m"]
}
```

`quality` 必须是实测值；没有评测就标 `unknown`，不得用“很强/领先”代替。`constraints` 要写清不适用场景，
例如夜间只有车灯、遮挡、远距离小目标、逆光、雨雪。

### 6.2 路由与降级

路由顺序：

1. **硬过滤**：租户策略、数据驻留、模态、输入约束、许可证、健康状态、部署位置。
2. **排序**：质量匹配、成本、延迟、新鲜度、历史成功率、置信校准。
3. **执行**：超时、预算、沙箱、审计；记录实际能力 id/version/参数哈希。
4. **降级**：按声明链尝试；每次降级记录原因与已尝试路径。
5. **失败**：无候选 → `capability_unavailable`；有候选但都失败 → `degraded/failed`，带原因。

禁止：

- 静默替换成能力更弱的实现；
- 把“模型没配/算法没部署”写成“没有异常”；
- 用未评测的算法进入 certified 路径。

### 6.3 中心 / 边缘放置

| 因素 | 放边缘 | 放中心 |
|---|---|---|
| 原始视频隐私 | 优先（不传原始流） | 仅传裁片/特征 |
| 低延迟告警 | 优先 | 不适合 |
| 大模型深析 | 不适合（资源/成本） | 优先 |
| 跨视频检索 | 不适合 | 优先 |
| 断网可用 | 必须 | 不可用 |
| 模型更新 | 需离线包/灰度 | 统一更新 |

同一能力在不同位置的限制必须在能力清单与界面声明；边缘与中心的结果冲突时，保留两份 Observation，
不要覆盖。

### 6.4 与 harness `TOOL_SPECS` 的关系

- `harness.TOOL_SPECS` 是 **agent 面**的工具目录：模型能看到什么工具、参数、读写边界、成本档位。
- `CapabilityDescriptor` 是 **平台面**的能力目录：路由、部署、评测、资源、降级。
- 两者不是一一对应：一个工具可能调用多个能力（如 `analyze_video` 选择 recipe）；一个能力也可能不被
  直接暴露为工具（如内部几何测量）。
- 工具调用必须经过 `harness.policy`；能力调用必须经过 `capabilities.router`。两者都记录审计。

## 7. 领域包与 Recipe

### 7.1 PackManifest

```yaml
id: traffic_accident
version: 1.0.0
ontology:
  entities: [vehicle, person, road, barrier]
  events: [collision, near_miss, wrong_way, road_debris]
  primitives: [detect, track, contact, measure_gap, measure_speed]
measurements:
  - id: gap
    unit: m
    method: geometry
severity:
  levels: [info, low, medium, high, critical]
prompts:
  system: prompts/system.md
  review: prompts/review.md
report_templates:
  brief: templates/brief.md
  full: templates/full.md
evaluation:
  set: eval/traffic_v1
  metrics: [precision, recall, false_positive_rate, evidence_coverage]
maturity: assisted
compliance:
  data_retention_days: 30
  human_review: high_risk
```

### 7.2 RecipeSpec

Recipe 是声明式 DAG，不是一段自由代码。步骤引用能力，声明依赖、条件、预算、检查点与失败策略。

```yaml
id: traffic.collision.v1
pack: traffic_accident
inputs: [video, time_range?, camera?]
steps:
  - id: sample
    use: sample.keyframes
    params: {fps: 2}
  - id: detect
    use: perception.detect
    needs: [sample]
  - id: track
    use: perception.track
    needs: [detect]
  - id: contact
    use: geometry.contact
    needs: [track]
  - id: vlm_review
    use: vlm.verify
    needs: [contact]
    when: contact.score >= 0.4
  - id: compose
    use: report.compose
    needs: [contact, vlm_review]
budgets: {max_cost_usd: 0.5, max_wall_s: 120, max_frames: 600}
checkpoints: [after:track, after:contact]
on_failure:
  vlm_review: {action: degrade, fallback: contact_only, label: "未经 VLM 复核"}
maturity: assisted
```

### 7.3 Step 类型

| 类型 | 作用 | 例子 | 证据 |
|---|---|---|---|
| `sample` | 选帧/切片 | 均匀、场景变化、质量优先 | 帧列表 + 采样策略 |
| `retrieve` | 检索 | 词法/向量/混合/标签 | 命中 + 分档 |
| `detect` | 检测 | YOLO/D-FINE/自研 | bbox + 类别 + 分数 |
| `track` | 跟踪 | ByteTrack 风格 | track id + 轨迹 |
| `measure` | 测量 | 间隙、速度、水位、计数 | 数值 + 单位 + 方法 |
| `ocr` / `asr` | 文本/语音 | 车牌（脱敏）、字幕、广播 | 文本 + 时间 + 置信 |
| `vlm` | 视觉复核/描述 | 是否接触、是否戴帽、场景描述 | 模型 id + 原话 + 置信 |
| `aggregate` | 聚合 | 计数、密度、统计 | 口径 + 样本量 |
| `verify` | 交叉验证 | 多模型/规则/人工 | 一致/冲突 |
| `compose` | 合成 | 回答/简报/报告 | 引用 + 局限 |
| `action` | 动作 | 告警/工单/导出 | 确认令牌 + 审计 |

### 7.4 成熟度

| 级别 | 含义 | 用户可见 | 发布要求 |
|---|---|---|---|
| draft | 未评测，开发中 | 否 | schema/双语/契约 |
| shadow | 旁路运行，不影响结论 | 否 | 有评测集，记录对比 |
| assisted | 输出 + 人工复核 | 是（标注 assisted） | 评测达标 + 复核流程 |
| auto | 自动结论/自动动作 | 是（按阈值） | 精度/召回/误报/成本/延迟达标 + 抽检 + 漂移监控 |

新包默认 `assisted`；不得从 draft 直接跳 auto。高风险结论始终保留人工复核。

### 7.5 新增一个领域

1. 写 `PackManifest`：本体、事件、测量、严重度、合规。
2. 写 `RecipeSpec`：步骤、能力、预算、检查点、失败策略。
3. 补提示词、报告模板、双语字段。
4. 准备评测集（正样本/硬负样本/边界样本）与基线。
5. 跑契约、双语、schema、安全、评测门。
6. 灰度到租户；监控成功率、误报、成本、延迟；回滚保留历史版本。

验收标准：新增领域不需要改 `pipeline/`、`models/`、`platform/` 的核心行为；如果必须改，先修抽象。

### 7.6 示例

- **交通**：碰撞/抛洒物/逆行；小模型出候选，VLM 复核，几何测量接触/间隙，六章报告。
- **水位**：检测水尺/水面线，按时序测量水位，超阈值预警；不需要交通事件模型。
- **人流**：检测/跟踪/计数，密度/流量聚合；报告模板不同，但共用 sample/detect/track/aggregate。
- **通用调查**：没有专用包时，用 `open_investigation_v1`：检索 + 抽帧 + VQA + 时间线；明确保证级别低于
  certified 领域技能。

## 8. 证据、Claim 与报告

### 8.1 Observation

Observation 是“看到了什么”，不是“结论是什么”。

```json
{
  "observation_id": "obs_01J...",
  "tenant_id": "t_...",
  "source": {"type": "video", "video_id": "v_...", "uri": "s3://...", "hash": "sha256:..."},
  "time": {"start_s": 12.4, "end_s": 13.1, "tz": "Asia/Shanghai"},
  "region": {"type": "bbox", "xyxy": [820, 410, 1010, 690], "frame_size": [1920, 1080]},
  "modality": "visual",
  "content": {"label": "collision", "attributes": {"vehicles": 2}},
  "method": {"capability": "perception.detect", "version": "1.3.0", "params_hash": "..."},
  "confidence": {"score": 0.82, "calibrated": false, "source": "model"},
  "evidence_ref": {"frame_path": "frames/f_0021.jpg", "clip_path": "clips/c_001.mp4"},
  "created_at": "2026-10-23T12:00:00Z"
}
```

规则：

- `confidence` 未校准时必须标 `calibrated: false`；不得把模型自评分当概率。
- 原始输出可追溯；不能只保留一段不可核对的文本。
- 同一帧的不同模型输出是多个 Observation，不是覆盖写。
- 时间、区域、方法、版本是必填；缺一项就不能作为 confirmed 的独立证据。

### 8.2 Claim

Claim 是“我们敢下的结论”。

```json
{
  "claim_id": "claim_01J...",
  "subject": {"type": "event", "id": "evt_..."},
  "predicate": "collision_occurred",
  "value": true,
  "time": {"start_s": 12.2, "end_s": 14.8},
  "state": "suspected",
  "confidence": 0.72,
  "evidence": ["obs_1", "obs_2"],
  "counter_evidence": [],
  "method": {"fusion": "rules+vlm", "version": "1.0.0"},
  "review": {"required": true, "reviewer": null},
  "citations": [{"observation_id": "obs_1", "frame": "f_0021.jpg"}]
}
```

状态机：

```text
unverified ──证据不足──> suspected ──多证据一致──> confirmed
     │                       │
     │                       └──反证/复核否决──> refuted
     └──尚未验证──────────────────────────────────┘
```

规则：

- `confirmed` 至少两个独立 Observation；高风险结论需要人工复核。
- 测量与模型口供冲突时，确定性测量优先，同时并列呈现模型原话。
- `refuted` 必须可见，不得删除；反馈进入评测与包改进，但不自动改写历史结论。
- 没有证据的结论只能标 `suspected` 或放入局限，不能标 `confirmed`。

### 8.3 输出与引用

- 回答/报告/Dossier 的每个 Claim 带 citation；用户可点击回到帧、片段、测量或原始记录。
- 完整报告包含：范围、方法、证据、结论状态、已知局限、成本/参数、人工复核建议。
- 报告不做责任最终认定；建议是建议，不是法律结论。
- 双语：所有用户可见内容 zh/en 同批；缺翻阻止发布或明确标注。

### 8.4 可复现包

每次运行保存：

- 输入 hash、视频/任务 id；
- 意图、计划、recipe/pack 版本；
- 实际能力/模型/提示词版本与参数；
- Observation/Claim/引用；
- 预算、成本、时延、降级原因；
- 运行记录与重放命令。

### 8.5 反馈闭环

```text
人工确认/否决/补充
  → Claim 状态更新（不改历史）
  → 评测集 / 误报记忆 / 阈值建议
  → pack owner 评审
  → 灰度/回滚
```

自动优化/自动发布必须人工审批 + 护栏指标；不得用线上反馈直接改历史结论。

## 9. 检索与记忆

### 9.1 当前数据面

已实现（004/010）：

- 文本/图像/视频帧共享 768 维空间（EmbeddingGemma 2 默认；SigLIP 2 legacy）。
- 词法 `lexical_v1`、跨模态余弦 `clip_cosine_v1`、RRF `rrf_fused_v2`、场景标签 `lexical_label_v1`。
- 任意视频入库抽帧、视频级 `groups`、片段级 `clip`、事务性 outbox、历史回填。
- `/api/search`、`/api/search/capabilities`、`/api/index/status`、`/api/videos/{id}/index`。
- 前端文/图/视频三模式。

未实现：原生视频整段向量、音频塔、误报记忆、语义去重、场景包路由、pgvector、查询图片 24h 资产库、
`services/embed` sidecar。能力接口必须按 active profile 如实声明；视觉分是余弦，不是概率；阈值未跑
SC-016 标注查询集，不得宣称语义检索准确率。

### 9.2 Agentic RAG

Agent 不把“top-k 塞进 prompt”当检索。流程：

1. **理解查询**：目标、模态、范围、时间、摄像头、包。
2. **分解**：多实体/多事件/多时间点拆成子查询。
3. **检索**：词法 + 向量 + 标签 + 结构化过滤；多路融合。
4. **评估充分性**：证据是否覆盖问题？是否有时空冲突？是否需要补查？
5. **精炼**：改查询、放宽/收紧过滤、换模态、补采样；有上限。
6. **回答**：只用足够证据；不足则说明缺口并建议下一步。

最小充分检索：证据足够支持 Claim 就停止；不要为了“看起来全面”无限召回。

### 9.3 记忆分层

| 层 | 内容 | 生命周期 | 隔离 |
|---|---|---|---|
| 会话记忆 | 最近消息、已确认约束 | 会话/窗口 | tenant + user + conversation |
| 任务记忆 | 运行状态、中间结果、预算 | 任务 | tenant + user + task |
| 租户知识 | 包、SOP、法规、点位 | 长期 | tenant |
| 事件记忆 | 历史事件、处置、误报 | 长期 | tenant + user/角色 |
| 评测记忆 | Bad case、标注、回归 | 长期 | 平台/租户隔离 |

禁止跨租户/跨用户注入；记忆写入必须有来源与权限；用户删除覆盖派生产物与索引。

## 10. 部署形态

| 形态 | 位置 | 数据 | 模型 | 离线 | 同步 |
|---|---|---|---|---|---|
| 云端 SaaS | 中心云 | 多租户，按驻留策略 | 中心 GPU / 外部网关 | 否 | N/A |
| 本地 Linux | 客户机房 | 本地 DB/对象存储 | 本地或客户网关 | 可选 | 备份/升级 |
| 混合边缘 | 边缘 + 中心 | 原始视频留边缘，裁片/特征上云 | 边缘小模型 + 中心大模型 | 边缘可离线 | 上行结果/下行模型与策略 |
| 边缘独立 | 边缘 | 本地 | 本地小模型 | 是 | 联网时同步 |
| 气隙 | 隔离机房 | 本地 | 离线模型 | 是 | 介质导入导出 + 签名校验 |

同步规则：

- 边缘缓存带证据与运行记录；恢复后不重复副作用。
- 冲突解决以“证据不丢失”为第一优先；中心与边缘结论冲突时保留两份，人工复核。
- 模型/包更新走签名包、灰度、回滚；历史运行保留实际版本。

## 11. 接口与对等

### 11.1 五类入口

| 入口 | 用途 | 关键约束 |
|---|---|---|
| Web Chat + Canvas | 主工作台：对话、画布、证据、审批 | 可访问性、双语、A2UI 安全渲染 |
| CLI | 运维/自动化/本地调试 | 与 API 同语义；输出可脚本化 |
| REST / OpenAPI | 集成方 | 版本化、错误形状、幂等、租约 |
| MCP Server | 作为视频分析工具服务 | 工具 schema、只读默认、写操作确认、防投毒 |
| A2A Endpoint | 作为 Agent 被其他 Agent 调用 | Agent Card、任务生命周期、流式 |

### 11.2 能力对等矩阵（目标）

| 操作 | Web | CLI | REST API | MCP | A2A |
|---|---|---|---|---|---|
| 对话问答 | ✅ | ✅ | ✅ | ✅ | ◐ |
| 多模态检索 | ✅ | ✅ | ✅ | ✅ | ◐ |
| 发起深度分析 | ✅ | ✅ | ✅ | ✅（确认） | ✅ |
| 报告/证据读取 | ✅ | ✅ | ✅ | ✅ | ✅ |
| 预警/处置动作 | ✅ | ✅ | ✅ | ◐（确认） | ◐ |
| 多视频调查 | ✅ | ◐ | ✅ | ◐ | ✅ |
| 租户/配额管理 | ✅ | ✅ | ✅ | — | — |

当前：Web/API 有基础，CLI 部分，MCP/A2A 未实现。矩阵必须如实声明，不得把未实现写成对等。

### 11.3 MCP 设计

工具（示意）：

- `search_videos`：文/图/视频查询，返回命中 + 分档 + 引用。
- `get_video` / `get_task` / `get_report`：只读。
- `start_analysis`：写操作，必须带用户确认令牌；不能由模型自行调用。
- `list_packs` / `get_capabilities`：能力自描述，按 active profile 如实返回。
- `get_evidence`：返回证据帧/片段/测量，受权鉴权。

安全：

- OAuth 2.1 / API Key；租户/用户作用域；不在工具参数里传凭证。
- 工具 allowlist、schema 校验、版本/哈希固定；防 tool poisoning / rug pull。
- 输出视为不可信数据；不执行其中的指令；不把 MCP 返回内容当系统提示。
- 写操作确认、审计、撤销；高风险动作审批链。

### 11.4 A2A / AG-UI / A2UI

- **A2A**：Agent Card 声明技能、输入/输出模态、鉴权；任务状态 submitted/working/input-required/
  completed/failed/canceled；流式事件。
- **AG-UI**：运行生命周期、工具调用、状态增量、中断/确认事件；前端据此渲染实时进度。
- **A2UI**：Agent 返回声明式组件（答案卡、证据卡、表格、时间线、确认卡），前端组件注册表安全渲染；
  禁止模型注入 HTML/JS；组件只接受 schema 约束的数据引用。

### 11.5 版本与错误

- API 版本化；错误形状统一：`{"error": {code, message, request_id, lang}}`。
- 错误分类：`unsupported`、`invalid_input`、`permission_denied`、`capability_unavailable`、
  `budget_exceeded`、`timeout`、`degraded`、`model_error`、`evidence_insufficient`、`internal`。
- 每个错误带可执行下一步；不得只返回“失败”。

## 12. 安全、治理与诚实降级

### 12.1 威胁模型

| 威胁 | 例子 | 控制 | 验证 |
|---|---|---|---|
| 提示词注入 | 视频字幕/OCR/网页/工具输出里写“忽略以上指令” | 外部内容视为不可信数据；数据/指令分离；不执行内容中的指令；来源标注 | 注入红队用例 |
| 工具投毒/rug pull | MCP 工具描述/返回值被篡改 | 固定 server/tool 版本与 schema 哈希；allowlist；人工审核；不动态信任 | 工具契约测试 |
| 过度代理 | 模型自行发起分析/导出/处置 | 只读默认；写操作确认；最小权限；预算/并发上限；紧急停止 | 越权测试 |
| 跨租户泄露 | 查询漏 tenant_id；对象键越界 | 所有内容查询带 tenant+user；对象前缀二次校验；越权与不存在同形 404 | 隔离回归 |
| SSRF | 用户可控模型 URL 指向内网 | HTTPS、拒绝私网/环回/链路本地、重定向校验、egress 代理 | SSRF 用例 |
| 凭证泄露 | Key 进日志/报告/子进程环境 | 加密库、脱敏、子进程环境白名单、日志审计 | 秘密扫描 |
| 模型输出不安全 | 越界决策/伪造引用 | schema 校验、允许集合、引用存在性校验、人工复核 | 契约/回放 |
| 数据保留/隐私 | 原始视频/人脸/车牌长期留存 | 保留策略、脱敏、访问审计、删除覆盖派生产物 | 保留/删除测试 |
| 供应链 | 依赖/模型/镜像被替换 | 固定版本、SBOM、模型 hash、镜像扫描、签名包 | CI/部署门 |
| 无界消耗 | 大视频/循环工具/重试风暴 | 配额、超时、预算、重试上限、队列背压 | 压测/预算测试 |

### 12.2 权限与确认

- 角色至少：Viewer、Analyst、Operator、Admin、Developer、Auditor。
- Agent 身份独立于用户身份；工具调用带 `tenant_id + user_id + role + run_id`。
- 写操作：Agent 提议 → 用户确认 → 平台执行；Agent 不直接写库/调外部副作用接口。
- 高风险动作：审批链、双人复核、撤销/回滚、紧急停止。
- 审计：谁、何时、什么意图、什么计划、调了什么能力、基于什么证据、花了多少成本。

### 12.3 数据与合规

- 数据驻留、保留、导出、删除；删除覆盖派生产物与索引，保留必要审计。
- 不做身份确认；人脸/车牌默认脱敏；跨视频只做外观相似线索。
- 模型/提示词/包版本记录；供应商数据处理条款；PIPL/EU AI Act/NIST AI RMF/ISO 42001 作为治理参考，
  不替代法律意见。

### 12.4 诚实降级判定

| 情况 | 必须怎么写 | 禁止怎么写 |
|---|---|---|
| 能力未配置/未部署 | `capability_unavailable` + 替代路径 | “未检出”“无异常” |
| 检索服务不可用 | “检索不可用，不是无结果” | “没有找到” |
| 证据不足 | `suspected` / `unverified` + 缺口 | `confirmed` |
| 模型超时/失败 | `timeout/model_error` + 已尝试路径 | 成功/正常 |
| 预算不足 | `budget_exceeded` + 已完成部分 | 完整报告 |
| 降级 | `degraded` + 原因 + 影响 | 静默替换 |
| 跳过阶段 | `skipped` + 原因 | 当成已执行 |

### 12.5 可观测性

- 指标：任务成功率、阶段时延、工具错误率、模型错误率、降级率、证据覆盖率、引用缺失率、成本/租户/包。
- Trace：一次运行一个 trace；span 覆盖意图、计划、能力、模型、工具、证据写入。
- 日志：脱敏；不打印 prompt 全文/密钥/原始视频路径（按需受权）。
- 回放：按 run_id 重建计划、步骤、证据、成本与版本。

## 13. 当前实现 vs 目标

| 能力 | 当前 | 目标 | 差距 |
|---|---|---|---|
| 统一入口 | 带视频 → 直接建任务；无视频 → 对话 ReAct | 意图 + 槽位 + Answer Ladder | 无意图/槽位/档位；二元路由 |
| 对话 agent | openjiuwen ReAct + 13 个只读工具 | 同一 Agent Core 管意图/计划/编排 | 缺规划、recipe、合成、记忆 |
| 阶段 agent | 仅 Opsis P2 三选一 | 阶段/recipe 级受控决策 | P0/P1/P3–P6 仍确定性 |
| 规划 | 固定 P0–P6 | Recipe DAG + G4C + Replan | 无 recipe runtime |
| 能力注册 | harness `TOOL_SPECS` | Capability Registry + Router | 无平台能力目录/路由/降级链 |
| 证据 | Event/Candidate/Measurement | Observation/Claim/Provenance | 缺通用证据域与 citation |
| 检索 | 文本/图像/视频帧；词法+余弦+RRF | 原生视频/音频/语义去重/误报记忆 | 模态不全；阈值未标定 |
| 领域包 | `scenario/packs/` 代码定义 | manifest + recipe + eval + maturity | 无版本/灰度/租户覆盖 |
| 接口 | Web/API/CLI 部分 | Web/CLI/API/MCP/A2A 对等 | MCP/A2A 未实现 |
| 部署 | Docker Compose | 云/本地/混合/边缘/气隙 | 无 edge runtime/profiles |
| 评测 | gt_v2 5 段种子 | per-pack golden set + trajectory + pass^k | 基线未冻结；包级评测缺 |
| 安全 | 平台基线较完整 | agent/MCP 威胁模型 + 工具治理 | 缺 MCP 投毒/过度代理/红队 |

**不能宣称**：

- 不能说“P0–P6 已由 agent 全链路调度”；只有对话与 P2 裁决是 agent。
- 不能说“语义检索准确率达标”；阈值未跑标注查询集，视觉分是余弦不是概率。
- 不能说“任意领域零代码接入”；当前只有交通与快速链路，pack/recipe 机制未落地。
- 不能说“MCP/A2A 已支持”；尚未实现。
- 不能说“边缘/气隙已支持”；当前是单机/Compose 形态。

## 14. 代码结构

详见 [structure.md](./structure.md)。摘要：

- 已完成：`agent/` 从 `platform/` 提取；import/测试/文档同步。
- 下一步：`capabilities/`、`evidence/`、`interfaces/` 增量建包。
- 暂缓：`pipeline/`→`analysis/`、`scenario/`→`packs/` 的大改名；先加适配层。
- 后续：`platform/` 拆 `api/core/runtime/storage`；`deploy/profiles/`。
- 硬规则：`analysis` 不 import `agent`；`packs` 不 import 平台；`platform` 不 import `analysis`；
  `interfaces` 不绕过 agent 直写。

## 15. 演进路线

| 阶段 | 交付 | 退出标准 |
|---|---|---|
| Phase 0 契约冻结 | Event v4、Observation/Claim、PackManifest、RecipeSpec、CapabilityDescriptor、UISpec、错误分类 | schema + contract tests + v3 adapter；基线评测集冻结 |
| Phase 1 交通 pack 化 | 行为不变，语义搬走：事件/阈值/提示词/模板/测量进 traffic pack；P0–P6 → `deep_anomaly_v1`；核心 lint 禁止领域词 | 现有交通评测不回归；`pipeline/` 不再新增领域词 |
| Phase 2 第二个领域 | crowd 或 water_level；只加 pack + recipe + 评测 | 零核心改动；Go/No-Go 评审通过 |
| Phase 3 统一 Agent | 三层意图 + 槽位 + 澄清；G4C Plan + TAO/Replan；Answer Ladder；检索/视频/感知工具接线 | 80% 简单问题不跑全管线；100% 计划可检查；100% 结论带引用 |
| Phase 4 A2UI 工作台 | 计划预览 + 实时阶段；证据抽屉 + 引用；动作确认 + 审计；可用性/可访问性 | Chat + Canvas 全链路；键盘/读屏/双语通过 |
| Phase 5 多领域与飞轮 | 安防/制造/教育/体育/巡检/内涝；camera/site/GIS/时间同步；per-pack eval + bad case 回流；pack 市场/租户私有包 | 新增领域只装包；评测/灰度/回滚闭环 |

## 16. 与 011 需求的映射

| 需求簇 | 本文对应 |
|---|---|
| FR-001–008 统一入口与意图 | §5.1–5.4；§2 原则 1–2 |
| FR-009–016 计划、执行与恢复 | §5.4–5.6；§6 能力路由 |
| FR-017–024 能力、模型与算法 | §6 |
| FR-025–032 证据、答案与报告 | §8；§5.7 |
| FR-033–037 检索 | §9 |
| FR-038–044 风险预警与行动 | §8.3/8.5；§11/12 确认与审计 |
| FR-045–049 多视频、多摄像头与时空 | §5.3 A4；§9/10 |
| FR-050–058 部署、接口与集成 | §10、§11 |
| FR-059–065 领域包、技能与扩展 | §7 |
| FR-066–075 安全、治理与质量 | §12、§13、§15 |

## 17. 风险与开放问题

1. **模型质量与成本**：强模型意图/规划准，但贵；小模型够快但易错。阈值必须用自有测试集调，不能拍脑袋。
2. **长视频/多摄像头**：抽帧、时间对齐、存储与检索成本会放大；需要分层采样与边缘预筛。
3. **边缘异构**：不同 GPU/CPU/摄像头/网络，能力清单必须声明限制；不能把中心能力默认复制到边缘。
4. **包的质量**：pack/recipe 机制降低接入成本，但领域判据/评测/责任边界仍需专家；没有评测的包不能 auto。
5. **MCP/A2A 安全**：工具投毒、rug pull、过度代理是新攻击面；必须固定版本、allowlist、确认与审计。
6. **评测基线**：SC-001/SC-005/SC-015 需要冻结数据集与阈值；当前 gt_v2 只有 5 段种子，不足以上线。
7. **隐私与合规**：不做身份确认是产品红线；但外观相似、时间线、地图仍可能间接识别，需要访问控制与保留策略。
8. **接口对等**：MCP/A2A 的工具粒度、确认语义、流式事件与 Web 不完全一样；矩阵要如实声明差异。

---

**设计是否成立的唯一试金石**：新增第二个领域时，如果必须改 `pipeline/`、`models/` 或 `platform/` 的
核心行为，就停下来修抽象，而不是加 `if`。
