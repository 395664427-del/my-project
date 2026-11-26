# Research · Agentic Video Platform（011）

> Phase 0 决策记录。目标是把 spec 011 的 87 条 FR 落成可执行的架构选择，并明确
> “为什么不用更简单的方案”。所有决策与 [architecture.md](../../docs/agentic-video-platform/architecture.md)
> 一致；实现形状见 [data-model.md](data-model.md) 与 [contracts/](contracts/)。

## 方法与边界

- 以上下文工程/Agent 方法（三层意图、Slot Filling、G4C、Plan+TAO、Answer Ladder、
  Agentic RAG、上下文分层）为主，外部协议（MCP/A2A/AG-UI/A2UI、OpenTelemetry GenAI）只作为
  接口与可观测性参考，不把核心绑到某个 SDK。
- 以现有仓库能力为基线：001 P0–P6、002 harness、003 平台、004 检索、005 前台、006 评测/包、
  007 账号、008 感知、009 召回、010 空间视图。
- 不做“全链路 agent 化”的过度承诺：确定性管线保留，Agent 负责理解、计划、编排、合成与证据判定；
  测量/规则/权限/预算仍由代码执行。

---

## D1 · 一个 Agent Core，而不是多个角色入口

**Decision**：Web/CLI/REST/MCP/A2A 共享一个 Agent Core；Skopos/Opsis/Aletheia/Noesis 作为内部角色
或 Recipe 步骤，不再各自暴露聊天入口。

**Rationale**：
- 用户问题天然跨能力（“找白色面包车，再看有没有事故，最后出报告”），多个入口会迫使模型/用户
  在入口间搬运上下文。
- 一个 Core 才能保证同一套意图、计划、证据、权限、预算与审计；接口只做协议转换。
- 现有 002 的 harness 已经提供角色/工具/策略/预算/会话抽象，适合做 Core 的底座。

**Alternatives considered**：
- 每个角色一个 Agent：接口简单，但上下文/权限/证据四套语义会分叉；跨角色任务需要额外编排层。
- 全部塞进一个 ReAct 循环：实现快，但计划不可检查、预算不可控、失败不可复现。

**Consequences**：需要 `agent/intent.py`、`agent/planning.py`、`agent/composer.py` 与
`interfaces/` 适配层；002 的角色定义保留为内部能力，不再作为用户入口。

---

## D2 · 三层意图识别 + Slot Filling

**Decision**：L1 规则（按钮/显式 id/“继续”/时间/点位/包）→ L2 小模型（分类 + 槽位 + 置信度）→
L3 强模型（复杂/多意图/上下文依赖）逐层升级；输出 `intent`、`slots`、`missing_slots`、
`hard_constraints`、`soft_constraints`、`need_clarification`、`unsupported_reason`、`confidence`。

**Rationale**：
- 高频输入用规则最快最稳；“推荐/查询/分析”等语义用轻量模型足够；只有复杂表达才需要强模型。
- 意图决定加载哪套提示词、上下文、工具与流程；不做独立识别会让 ReAct 在错误方向上浪费预算。
- 槽位/约束必须结构化，否则“不要夜间片段”“只看 12–14 秒”这类约束会在多轮中丢失。

**Thresholds（初值，plan 阶段用自有测试集标定）**：
- L2 置信度 ≥0.85 直接接受；0.60–0.85 进入澄清/仲裁；<0.60 交 L3。
- `unsupported` 与 `unclear` 分开：前者拒识，后者澄清。
- 硬约束不可被后续轮次静默修改；软约束未满足必须在回答中披露。

**Alternatives considered**：
- 只调一次大模型：简单，但无法解释/评估，成本高，槽位不稳定。
- 只写规则：覆盖不了口语/多意图/跨轮。
- 直接在 ReAct 循环里判断意图：灵活但不可评估、难调试；本 plan 采用“进入循环前识别 + 循环内可修正”。

**Consequences**：新增意图/槽位测试集；按意图统计 Top1、拒识、澄清、槽位/约束准确率；
所有入口共用同一意图 schema。

---

## D3 · Answer Ladder A0–A4

**Decision**：

| 档位 | 触发 | 执行 | 证据要求 |
|---|---|---|---|
| A0 | 平台知识/概念/无需视频 | 仅 LLM | 回答声明“未查看视频” |
| A1 | 库内查找/已有事件/报告 | 检索 | 命中来源、时刻、分档、依据 |
| A2 | 指定帧/短片段观察 | 抽帧 + OCR/VQA | 列出实际观察帧/片段，不做事件定性 |
| A3 | 事件级/需要测量与报告 | Recipe DAG（含 L0） | 多帧/模型/测量/复核 |
| A4 | 多视频/时间线/调查 | 多视频检索 + 时间线 + 假设检验 | 每条结论带视频/时刻/点位；不做身份确认 |

**Rationale**：
- 用户要的是“先回答问题”，不是“每个问题都跑 5 分钟管线”。
- 档位把“需要多少证据”显式化，便于成本预估、用户确认与评估。
- A2 是受控边界：只回答指定帧的观察，不替代 L0/测量；事件级问题默认 A3/A4，但用户显式选 A2
  时如实标为观察，不静默升档；显式升档也不按意图类型拒绝（宪法 IX）。

**Upgrade rules**：结果不足时系统可建议升级，但必须用户确认；用户可主动选快速/深度。
成本/时长超过配置阈值 → 先计划预览。

**Alternatives considered**：
- 固定全管线：质量高但慢/贵，简单问题体验差。
- 纯检索 + 聊天：无法处理需要测量/多帧的问题。
- 让模型自由决定：不可预算、不可评估；本 plan 把档位作为显式策略。

**Consequences**：`agent/planning.py` 需要档位守卫与成本估算；测试必须覆盖“简单问题不建深析任务”。

---

## D4 · 显式计划 DAG + 内层受控 ReAct

**Decision**：外层用声明式 Recipe DAG（步骤、依赖、条件、预算、检查点、失败策略）；内层步骤可调用
受控 ReAct/工具循环处理开放子问题。计划可检查、可确认、可重放；重规划分层并记录 diff。

**Rationale**：
- 纯 ReAct 无法保证预算/证据/可复现；纯硬编码管线无法扩展领域。
- 声明式 DAG 让 pack owner 能写流程，平台负责执行、预算、检查点与审计。
- 内层 ReAct 保留处理开放语义的能力（如“这段画面里发生了什么”），但受工具白名单/预算/超时约束。

**Replan hierarchy**：步骤重试 → 能力替换 → 局部重规划 → 全局重规划（重新确认）→ 终止/澄清。
所有层级有上限；振荡检测；可信中间结果复用。

**Alternatives considered**：
- 只做 ReAct：不可复现、成本不可控、无法保证证据链。
- 只做固定 DAG：领域扩展需要改核心，违背 pack 边界。
- 用通用工作流引擎：引入新运行时与依赖，超出宪法技术栈；当前 Python DAG 足够。

**Consequences**：`agent/recipes/runtime.py` 需要 DAG 执行、并行、checkpoint、retry、budget、
replan diff；`RecipeSpec` 成为 pack 的契约。

---

## D5 · Observation / Claim 两层证据，Event v3 适配

**Decision**：所有模型/算法/检索/工具输出先记录为 **Observation**；**Claim** 是经过证据判定、
引用绑定与状态机的结论。Event v3 保留为传输/兼容格式，通过适配器映射到 Observation/Claim；
Event v4 作为加法版本，逐步扩展 `type: str`、`primitive`、`measurements[]`。

**Rationale**：
- 现有 Event 模型把“事实”和“结论”混在一起，跨检索/分析/报告复用困难。
- Observation 可承载多模态/多方法/多版本；Claim 可表达 confirmed/suspected/unverified/refuted，
  并支持 counter-evidence 与人工复核。
- 一次性替换 Event v3 会破坏历史产物/回归；适配器是低风险路径。

**Rules**：
- confirmed 至少两个独立 Observation（领域包可声明单证据例外并说明理由）。
- 测量与模型口供冲突 → 测量优先并并列呈现。
- 引用必须可解析、受权；断链阻止发布。
- `confidence` 未校准必须标 `calibrated:false`。

**Alternatives considered**：
- 只扩展 Event：无法表达跨视频/检索/传感器证据，且历史 schema 会不断膨胀。
- 立即废弃 Event v3：破坏现有产物/测试/报告，风险高。

**Consequences**：新增 `evidence/` 包、`observations`/`claims`/`claim_evidence` 表；
Event v3 适配器与 v4 契约测试；报告/UI 逐步切到 Claim。

---

## D6 · PackManifest + RecipeSpec + 成熟度

**Decision**：领域包声明本体、实体、事件、测量、严重度、提示词、报告模板、评测、成熟度、合规；
Recipe 声明步骤 DAG、能力引用、输入输出、预算、检查点、失败策略、版本。包/recipe 支持版本化、
租户覆盖、灰度、回滚；成熟度 `draft → shadow → assisted → auto`，不得跳级。

**Rationale**：
- 011 要覆盖安防/教育/体育/制造/巡检/水利/内涝/人流；不能靠复制管线或写死分支。
- 声明式包让 pack owner 独立发布/评测/回滚，平台核心稳定。
- 成熟度分级避免“未评测的包直接自动结论”。

**Alternatives considered**：
- 继续用 `scenario/packs/*.py`：可读但不可租户覆盖/灰度/独立评测；先保留为兼容层。
- 把领域逻辑写成插件代码：灵活但难以审计/评测，容易绕过证据链。

**Consequences**：新增 `packs/` schema/loader；traffic 先迁移；第二个领域（crowd 或 water_level）
验证零核心改动；006 的 eval 体系补 per-pack 门禁。

---

## D7 · Capability Registry + Router + 降级链

**Decision**：所有能力用 CapabilityDescriptor 描述（id/kind/modalities/tasks/deployment/resources/
cost/latency/quality/constraints/version/health/fallback）；Router 做硬过滤（租户策略、数据驻留、
模态、许可证、健康、部署位置）→ 排序（质量/成本/延迟/新鲜度/历史成功率）→ 执行 → 降级 →
失败。每次路由记录候选/选择/降级/原因/版本。

**Rationale**：
- 平台有大模型、小模型、CV、自研算法、检索、传感器、动作；没有统一描述就无法路由/降级/审计。
- `harness.TOOL_SPECS` 只解决“模型能看到什么工具”，不解决“平台如何在中心/边缘选择能力”。
- 质量声明必须来自评测；未评测标 `unknown`，避免“能力清单吹牛”。

**Alternatives considered**：
- 硬编码模型选择：新能力/边缘部署要改代码，无法租户策略。
- 只用工具目录：缺少资源/部署/质量/降级信息。

**Consequences**：`capabilities/` 包；能力清单 API/MCP；路由记录表；降级链测试；
004 的检索能力声明接入。

---

## D8 · 检索：现有词法+稠密+RRF，Agentic RAG 按需迭代

**Decision**：继续使用 004 的 `lexical_v1`、`clip_cosine_v1`、`rrf_fused_v2`、`lexical_label_v1`；
Agent 通过工具做查询理解/分解/过滤/充分性评估/精炼；原生视频整段向量、音频、语义去重、
误报记忆仍按 004 现状如实声明未实现。

**Rationale**：
- 现有检索已能支撑 A1/A2/A4 的第一版；不要在 011 里重写检索数据面。
- Agentic RAG 的价值在“查询理解 + 充分性判断 + 多轮检索”，不是再堆一个向量库。
- `vector_json` 在 PG/SQLite 中可工作；pgvector 是容量优化，不是 011 的前置条件。

**Alternatives considered**：
- 在 011 内引入 pgvector/新向量库：增加迁移/运维/依赖，收益不确定；放到 004 后续。
- 只做 top-k 塞 prompt：无法处理时间/点位/多实体查询，也无法判断证据是否足够。

**Consequences**：检索工具契约、范围过滤、capability 声明；A1/A2/A4 测试；
未实现模态必须在 `/api/search/capabilities` 与 Agent 回答中如实说明。

---

## D9 · MCP / A2A / AG-UI / A2UI 作为适配层

**Decision**：
- MCP：暴露 `search_videos`、`get_video`、`get_task`、`get_report`、`start_analysis`（确认）、
  `list_packs`、`get_capabilities`、`get_evidence`；工具固定版本/哈希、allowlist、schema 校验。
- A2A：Agent Card + 任务生命周期 + SSE；写操作返回 `input-required`/确认。
- AG-UI：运行生命周期、工具调用、状态增量、中断/确认事件。
- A2UI：声明式组件 envelope（答案卡/证据卡/表格/时间线/确认卡），前端组件注册表安全渲染。
- 实现为 `interfaces/` 的 `interop` extra；**默认 cloud/on-prem 镜像安装**，最小边缘/气隙可按
  profile 裁剪；官方 SDK 缺失时返回 `capability_unavailable`，不得假装可用。

**Rationale**：
- 011 要求开放接口，但核心不能被某个协议 SDK 绑死；本地/气密部署可能不需要 MCP/A2A。
- 外部内容/工具输出视为不可信；写操作必须用户确认，不能由模型直接触发。
- A2UI 只接受 schema 约束的组件与数据引用，禁止 HTML/JS 注入。

**Alternatives considered**：
- 只做 REST：不满足 MCP/A2A 需求。
- 强制安装官方 SDK：增加基础镜像/供应链风险，且不是所有部署需要。
- 让模型返回 HTML：XSS/注入风险，违反安全边界。

**Consequences**：`interfaces/mcp`、`interfaces/a2a`、`ui-spec.schema.json`；
能力对等矩阵由真实状态生成；MCP/A2A 红队测试。

---

## D10 · 部署 profile：同一包，多种放置

**Decision**：定义 cloud/on-prem/hybrid/edge/air-gapped profile；同一 Pack/Recipe 复用，
能力差异在 CapabilityDescriptor 与界面声明。中心负责深析/检索/大模型；边缘负责低延迟检测/
跟踪/脱敏/缓存；断网可继续本地分析，恢复后同步，冲突保留两份 Observation。

**Rationale**：
- 客户数据主权/带宽/延迟差异大；不能部署的平台不通用。
- 原始视频不出边缘是隐私与带宽的关键；只传裁片/特征/证据。
- 同步冲突不能覆盖证据；保留两份供人工复核。

**Alternatives considered**：
- 只做云端：不满足本地/气隙需求。
- 边缘跑全量：资源/模型/成本不可行。
- 中心全收原始视频：带宽/隐私/合规风险。

**Consequences**：`deploy/profiles/`、edge worker、同步/冲突协议；Phase 5 交付；
核心契约不因部署形态分叉。

---

## D11 · 安全：OWASP LLM Top 10 + MCP 工具治理

**Decision**：威胁模型覆盖提示词注入、工具滥用/投毒、过度代理、敏感信息泄露、记忆/上下文注入、
供应链、无界消耗；外部视频/OCR/ASR/网页/工具输出/MCP/A2A 内容一律视为不可信数据；
工具固定版本/哈希、allowlist、schema 校验；写操作确认、审计、撤销、紧急停止；
租户/用户隔离与最小权限由代码执行。

**Rationale**：
- Agent 的攻击面从“模型输出”扩展到“工具/协议/记忆/外部内容”。
- MCP 工具投毒/rug pull 是真实风险；不能动态信任工具描述。
- 高风险领域需要人工复核，不能把自动结论当责任认定。

**References**：OWASP LLM Top 10 2025、MCP Security Best Practices、NIST AI RMF、
ISO/IEC 42001、EU AI Act、PIPL（见文末）。

**Alternatives considered**：
- 只靠提示词防护：不是安全边界。
- 只做 API 鉴权：不覆盖工具/内容注入/过度代理。

**Consequences**：`contracts/error-taxonomy.md`、工具策略、MCP/A2A 红队、审计字段；
`tests/contract/test_product_redlines.py`。

---

## D12 · 评测：per-pack golden set + trajectory + pass^k

**Decision**：每个 pack/recipe 有 golden set、指标、基线、发布门禁、benchmark card；
评测覆盖任务成功、证据可追溯、工具选择、安全、延迟、成本；Agent 轨迹评估（工具序列/计划/
重规划）与 pass^k；LLM-as-judge 只做辅助，关键结论需专家/规则复核；Bad case 回流但自动优化
必须人工审批。

**Rationale**：
- 只测最终答案会掩盖“计划错/工具错/证据断链”；trajectory 能定位失败层。
- pass^k 衡量稳定性，避免一次偶然成功。
- 包级评测让新领域独立发布/回滚。

**Alternatives considered**：
- 只看端到端准确率：无法区分意图/计划/工具/证据哪层失败。
- 只看 LLM-as-judge：偏差/不可复现；需要规则+人工。

**Consequences**：006 的 eval harness 扩展；Phase 0 冻结基线；Phase 5 红队/压测；
每个 pack 的 benchmark card。

---

## D13 · 存储与迁移：加法优先，不引入 pgvector

**Decision**：关系库继续 PG/SQLite；新增表/字段只做加法；Event v3 适配器；`scenario/` loader
兼容；向量继续 `index_vectors.vector_json`；对象存储沿用 Local/S3。迁移必须可回滚，历史运行
保留实际版本。

**Rationale**：
- 现有 003/004 已实现多租户/任务/存储/检索；011 不应重写数据面。
- 加法迁移降低对历史产物/测试/部署的风险。
- pgvector 是容量/性能优化，不是 011 的功能前提；未评测前不引入。

**Alternatives considered**：
- 一次性换库/换向量库：风险高、收益不确定、违反“最小变更”。
- 把新表放内存/JSON 文件：无法多租户/审计/恢复。

**Consequences**：`platform/migrations.py` 加法迁移；repo 查询带租户/用户；备份/恢复测试；
`capabilities` 如实声明 `vector_json`。

---

## D14 · 双语、可访问性与“答案先行”

**Decision**：新增用户可见字符串全部 `LocalizedText {zh,en}`；缺翻在 schema/加载期失败；
UI 支持键盘、读屏、语言切换；答案先给结论/档位/证据覆盖，再展开细节；证据卡可点；
错误/空/加载/降级都有下一步。A2UI 组件只接受 schema 数据，禁止 HTML/JS。

**Rationale**：
- 宪法 IV 是硬约束；缺翻不是“以后再补”。
- 用户要的是可行动答案，不是文字墙；证据可核是信任基础。
- 可访问性是产品要求（FR-073），不是附加项。

**Alternatives considered**：
- 只做中文/英文其一：违反宪法。
- 让模型直接生成 HTML：注入/不可控；A2UI 组件注册表更安全。

**Consequences**：`LocalizedText` 契约、i18n 检查、Web 组件、可访问性测试。

---

## D15 · 性能与成本预算

**Decision**：A0/A1 p95 ≤10s；A2 p95 ≤30s；计划预览 p95 ≤5s；A3/A4 沿用 001/008 的深析预算；
意图/计划/合成调用计入同一预算断路器；A0–A2 不建深析任务；每次运行记录成本/降级。
默认预算沿用宪法：≤40 次调用、≤400K 输入 token/分钟视频；新增调用不得突破。

**Rationale**：
- Answer Ladder 的经济性必须可测；否则“先回答”会变成“多调几次模型”。
- 现有预算断路器是平台纪律；新增 agent 调用不能绕过。
- 成本归属到租户/任务/模型/包/能力，才能运营。

**Alternatives considered**：
- 不设时延目标：简单问题退化；无法验收 SC-001。
- 不把 agent 调用计入预算：成本失控，违反宪法 V/附加约束。

**Consequences**：`agent/planning.py` 成本估算；`platform/repo.py` 成本归属；
`tests/integration/test_budget_gate.py`；SC-014/SC-018 验收。

---

## 外部参考

- MCP Specification：https://modelcontextprotocol.io/specification
- A2A Protocol：https://a2a-protocol.org/
- AG-UI：https://docs.ag-ui.com/
- OpenTelemetry GenAI Semantic Conventions：https://opentelemetry.io/docs/specs/semconv/gen-ai/
- OWASP LLM Top 10：https://genai.owasp.org/llm-top-10/
- NIST AI Risk Management Framework：https://www.nist.gov/itl/ai-risk-management-framework
- ISO/IEC 42001：https://www.iso.org/standard/42001
- EU AI Act：https://eur-lex.europa.eu/eli/reg/2024/1689/oj
- Microsoft HAX Toolkit：https://www.microsoft.com/en-us/haxtoolkit/
- Google PAIR：https://pair.withgoogle.com/

> 这些参考只约束接口/治理/可观测性；具体实现仍以本仓库宪法与技术栈为准。
