# Implementation Plan: Agentic Video Platform（统一入口与 Agent 编排）

**Branch**: `011-agentic-video-platform` | **Date**: 2026-10-23 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/011-agentic-video-platform/spec.md`；设计基线见
[architecture.md](../../docs/agentic-video-platform/architecture.md) 与
[structure.md](../../docs/agentic-video-platform/structure.md)。

## Summary

把当前“带视频就走固定 P0–P6、无视频才走只读 ReAct”的二元路径，升级为**一个 Agent Core**：

1. **意图与槽位**：L1 规则 + L2 小模型 + L3 强模型的三层识别，输出意图、范围、硬/软约束与
   `missing_slots`；超出能力拒识，信息不足澄清。
2. **Answer Ladder**：A0 直接回答 → A1 检索回答 → A2 轻量观察 → A3 Recipe 深度分析 →
   A4 多视频调查；先估算所需证据与成本，再决定是否进入深度管线。
3. **计划与执行**：A3/A4 先给计划预览（范围、步骤、成本、时长、数据边界、降级风险），
   用户确认后执行声明式 Recipe DAG；执行受预算、超时、重试、并发与检查点约束，
   支持局部重规划并记录 diff。
4. **证据与合成**：模型/算法输出先落 Observation；Claim 经过证据判定、引用绑定与状态机；
   Answer/Report/Dossier 的每条结论带 citation，A0/A1/A2 必须声明证据覆盖范围。
5. **能力与领域包**：Capability Registry 统一描述大模型、小模型、CV、检索、传感器与动作；
   Domain Pack 声明本体/事件/判据/提示词/模板/评测/成熟度；Recipe 引用能力，核心不写领域词。
6. **接口与部署**：Web/CLI/REST/MCP/A2A 共享同一 Agent Core 语义；云端/本地/混合边缘/气隙
   共用同一套包与 Recipe，能力差异如实声明。

实现策略是**先契约、再 pack/recipe 化、再统一 Agent、最后接口与部署**。不一次性重写 001–010；
通过 Event v3→v4 适配、`scenario/`→`packs/` 兼容层和增量建包落地，保证现有交通链路可回滚。

## Technical Context

**Language/Version**: Python 3.11+（本机 3.13 可用）；前端保持零构建 ES-module。

**Primary Dependencies**:
- 现有：`fastapi`、`pydantic>=2.6`、`jsonschema`、`requests`、`PyYAML`、`numpy`、`opencv-python`、
  `Pillow`；可选 `openjiuwen==0.1.11`（agent extra）、`onnxruntime`（perception/retrieval）、
  `boto3`（storage）、`redis`。
- 新增（可选，不进入基础镜像强制依赖）：
  - `interop` extra：官方 MCP Python SDK 与 A2A 客户端/服务端依赖；**默认 cloud/on-prem 镜像安装**，
    最小边缘/开发镜像可按 profile 裁剪；缺失时 MCP/A2A 端点返回 `capability_unavailable`，
    不得假装可用。
  - 不新增 web 框架、ORM、消息队列或前端构建链；继续使用 FastAPI、现有 repo/DB 与零构建前端。
- 新增代码只依赖标准库 + 现有依赖 + 可选 interop extra；不在 Agent Core 内引入框架级 agent 库。

**Storage**:
- 关系库继续使用 PostgreSQL（生产）/ SQLite（开发测试），迁移只做加法。
- 新增表/字段：`agent_runs`（复用并扩展）、`agent_steps`、`agent_decisions`（已有）、
  `agent_plans`、`observations`、`claims`、`claim_evidence`、`capability_health`、`pack_versions`、
  `recipe_runs`、`recipe_steps`、`ui_specs`（可选缓存）。
- 对象存储继续使用 Local/S3；证据帧/片段沿用现有 `runs/` 与对象键前缀。
- 向量检索不引入 pgvector：继续使用 `index_vectors.vector_json` 与现有检索服务；
  `capabilities` 必须如实声明“向量索引为 JSON 列，非专用向量库”。
- 所有内容查询带 `tenant_id + user_id`；配置/包查询带 `tenant_id`；跨租户与不存在同形 404。

**Testing**:
- 契约测试：JSON Schema + `jsonschema`；Agent API/MCP tool schema；Event v3→v4 兼容。
- 单元测试：意图/槽位、Answer Ladder、计划 DAG、证据状态机、引用绑定、降级分类、预算、
  租户隔离；全部确定性、零 token。
- 集成测试：mock 模型网关 + mock 检索；A0–A4 五条路径；计划确认/拒绝；重规划 diff；
  证据引用；MCP/A2A 协议形状；SSE 事件。
- 回归：`gt_v2` 五段种子（001/006/008 既有门禁）；新增 traffic pack/recipe 不得让既有指标劣化。
- 真实模型/真实语料评测显式 `--allow-cost`，不进入默认 CI。

**Target Platform**: Linux 服务器（云/本地/边缘）；macOS 开发机；Docker Compose 单机为默认部署；
边缘独立/气隙为后续 profile，不改变核心契约。

**Project Type**: 单仓库 Web 服务 + CLI + 库（`src/panoptes/`）；零构建前端 `web/`。

**Performance Goals**:
- A0/A1：p95 ≤10s（含一次模型调用；无模型时如实降级）。
- A2：p95 ≤30s（限定帧/短片段；不承诺全片理解）。
- A3/A4 计划预览：p95 ≤5s；确认后沿用 001/008 的深析时延（60s 视频约 5–6 min，优化后）。
- 80% 的“简单视频问题”不启动完整深度分析（SC-001）。
- 每次运行受既有预算断路器约束：≤40 次模型调用、≤400K 输入 token/分钟视频（可配置）；
  新增的意图/计划/合成调用计入同一预算。

**Constraints**:
- 不替换宪法规定的技术栈；MCP/A2A 只作为可选 interop adapter。
- 证据三元组、双语、诚实降级、场景包边界、凭证纪律不可协商。
- A2 只回答“指定帧/片段的观察”，不得做事件定性；事件级问题必须走 A3/A4 并先跑 L0。
- 不做人脸/车牌身份确认、跨摄像头身份追踪、责任最终认定。
- 计划预览必须包含数据边界与降级风险；高成本/高风险动作必须确认。
- 新增用户可见字符串同批 zh/en；缺翻阻止发布。
- 不把“未实现/不可用/未评测”写成“没有/未检出/准确率达标”。

**Scale/Scope**:
- 复用 003/004 的多租户、任务队列、对象存储与检索容量；本 plan 不承诺新的容量数字。
- 首批实现范围：交通 pack 的 A0–A3 统一入口 + 证据/报告 + 能力清单；A4 多视频调查在 Phase 3，
  MCP/A2A 在 Phase 4。
- 初始代码范围：`agent/`、`capabilities/`、`evidence/`、`interfaces/`、`packs/` 增量建包；
  `pipeline/` 与 `scenario/` 保留并加适配层。

**Unresolved clarifications**: 无。技术选型、阈值与迁移策略见 [research.md](research.md)；
数据形状见 [data-model.md](data-model.md)；接口见 [contracts/](contracts/)；验收命令见
[quickstart.md](quickstart.md)。

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| 原则 | 本 plan 如何满足 | 门禁证据 |
|---|---|---|
| **I. 证据链优先** (NON-NEGOTIABLE) | 模型/算法输出先落 Observation；Claim 必须绑定证据并经过状态机；confirmed 至少两个独立 Observation，高风险进人工复核；测量与模型冲突时测量优先并并列呈现；Answer/Report 每条结论带 citation | `contracts/observation.schema.json`、`claim.schema.json`；`tests/contract/test_evidence_contract.py`；A0/A1/A2 证据覆盖声明测试 |
| **II. 免费信号先行** | A0/A1 不做视频分析；A2 只做指定帧/片段的观察，不做事件定性；任何事件级问题（A3/A4）在执行模型调用前必须先跑 L0 免费信号；Recipe 的 `sample`/`detect` 步骤不得跳过 L0 直接定性 | `tests/integration/test_answer_ladder.py` 断言事件级请求触发 L0；`agent/planning.py` 的档位守卫；`packs/traffic` recipe 的 L0 前置步骤 |
| **III. 通用模型优先** | 011 不新增专用感知模型；Capability Registry 只包装既有大模型/小模型/CV；任何 pack 新增专用模型必须沿用 008/006 的受控例外与 Complexity Tracking | `capabilities/registry.py` 的能力来源白名单；`research.md` D7；无新增模型权重 |
| **IV. 双语完备** (NON-NEGOTIABLE) | `LocalizedText {zh,en}` 在 PackManifest、CapabilityDescriptor、Claim/Answer/UI 中强制；缺失即 schema/加载期失败；新增 UI/API 字符串同批补 en | `contracts/*.schema.json` 的 `localizedText`；`tests/contract/test_bilingual_contract.py`；`web/` 双语枚举 |
| **V. 诚实降级** | 统一错误分类（`capability_unavailable`/`timeout`/`budget_exceeded`/`degraded`/`evidence_insufficient` 等）；Agent 回退带 `engine`/`reason`；失败/降级/跳过在 UI 与 run record 可见；不可用≠未检出 | `contracts/error-taxonomy.md`；`tests/unit/test_degradation_taxonomy.py`；`tests/integration/test_honest_degradation.py` |
| **VI. 对照组与回归纪律** | 先冻结 `gt_v2` 基线与 traffic pack 指标；prompt/model/param 变更必须出对比表；新 pack 必须带评测集与 maturity；Recipe 变更走同一门禁 | Phase 0 基线冻结；`eval/seed/gt_v2.yaml`；`tests/contract/test_pack_eval_gate.py` |
| **VII. 场景包边界** | 领域词/阈值/提示词/模板只进 `packs/`；`agent/`、`evidence/`、`platform/` 不出现交通/水位等领域词；一致性测试证明新增第二个领域零核心改动 | `tests/contract/test_pack_boundary.py`（核心目录领域词 lint + 第二个 pack 冒烟）；`packs/traffic` 迁移清单 |
| **VIII. 凭证与密钥纪律** | 继续使用 `platform.secrets.SecretBox` 与运行时环境白名单；Agent/Capability 不接触明文 key；MCP/A2A 认证走平台令牌；日志/报告/评测脱敏 | `tests/unit/test_credential_boundary.py`；`platform/secrets.py` 复用；MCP auth 契约 |
| **附加：技术栈** | 不替换 Python/FastAPI/对象存储/关系库/OpenAI 兼容网关；MCP/A2A 计划在 Phase 4 加入 `interop` extra，默认 cloud/on-prem 镜像安装，最小边缘可裁剪并如实声明不可用 | Phase 4 的 `pyproject.toml` optional extra；`deploy/` profile；无强制新框架 |
| **附加：性能/成本** | 意图/计划/合成调用计入既有预算；A0–A2 有独立时延目标；A3/A4 沿用 001/008 的帧数与预算上限 | `research.md` D15；`tests/integration/test_budget_gate.py` |
| **附加：产品红线** | 不输出身份确认、跨摄像头追踪、责任认定；A4 只给外观相似线索与人工复核 | `data-model.md` §12 规则 8；`tests/contract/test_product_redlines.py` |

**结论：Phase 0 前通过；无不可接受的宪法违反。** A2 的“定向观察”是受控边界：它不做事件定性，
不替代 L0，也不把单帧观察写成结论；事件级请求强制走 A3/A4。若后续要在 A2 内做事件判断，
必须回到本 plan 重新评审并登记 Complexity Tracking。

**Post-design re-check（Phase 1 后）**：新增契约均为加法；Event v3 读取通过适配器保留；旧
`scenario/` 包继续可加载；`pipeline/` 不新增领域词；MCP/A2A 为可选依赖；证据/Claim 的 confirmed
门槛与 001/008 的测量优先不冲突。结论不变。

## Project Structure

### Documentation (this feature)

```text
specs/011-agentic-video-platform/
├── plan.md              # 本文件
├── research.md          # Phase 0：架构/意图/计划/证据/能力/接口/安全/评测决策
├── data-model.md        # Phase 1：实体、字段、关系、状态机、校验规则
├── quickstart.md        # Phase 1：A0–A4、证据、降级、pack/recipe、MCP 的验收命令
├── contracts/
│   ├── observation.schema.json
│   ├── claim.schema.json
│   ├── capability.schema.json
│   ├── pack-manifest.schema.json
│   ├── recipe.schema.json
│   ├── run-record.schema.json
│   ├── ui-spec.schema.json
│   ├── event-v4.md
│   ├── error-taxonomy.md
│   └── agent-api.md
└── tasks.md             # Phase 2（$speckit-tasks 产出）
```

### Source Code (repository root)

```text
src/panoptes/
├── agent/                       # 已有：agent_runtime/assistant/general_tools/harness
│   ├── intent.py                # 新增：三层意图 + Slot Filling + 约束
│   ├── planning.py              # 新增：Answer Ladder、G4C 计划、确认策略
│   ├── composer.py              # 新增：Answer/Report/Dossier 合成与 citation 绑定
│   ├── memory.py                # 新增：会话/任务记忆窗口（不跨租户）
│   ├── recipes/                 # 新增：Recipe runtime
│   │   ├── schema.py            # RecipeSpec 的 Pydantic 模型
│   │   ├── runtime.py           # DAG 执行、并行、checkpoint、retry、replan
│   │   └── builtin.py           # 内置 recipe 注册（traffic.deep_anomaly_v1 等）
│   ├── agent_runtime.py         # 已有：openjiuwen ReAct（保留）
│   ├── assistant.py             # 已有：单次回答兜底
│   ├── general_tools.py         # 已有：通用只读工具
│   └── harness/                 # 已有：角色/工具/策略/预算/会话/运行记录
├── capabilities/                # 新增：能力注册与路由
│   ├── registry.py              # CapabilityDescriptor 加载/校验/健康
│   ├── router.py                # 过滤、排序、降级链、路由记录
│   └── adapters/                # llm/vision/cv/retrieval/sensor/action 适配器
├── evidence/                    # 新增：证据与结论
│   ├── models.py                # Observation/Claim/Provenance/Citation（Pydantic）
│   ├── store.py                 # 仓储（tenant/user 作用域）
│   └── binder.py                # Claim 证据绑定与状态机
├── packs/                       # 新增：领域包/技能
│   ├── schema.py                # PackManifest/RecipeSpec 的加载模型
│   ├── loader.py                # 内置包 + 租户覆盖 + 版本/成熟度
│   └── builtin/                 # 首批 traffic；后续 crowd/water_level
├── interfaces/                  # 新增：多入口适配
│   ├── mcp/                     # MCP server（tools/resources/prompts）
│   ├── a2a/                     # A2A agent card/task adapter
│   └── cli/                     # CLI 子命令适配
├── platform/                    # 已有：API/DB/存储/任务/模型档案
│   ├── app.py                   # 增加 agent/evidence/capability 路由
│   ├── repo.py                  # 增加 observation/claim/plan/route 查询
│   ├── migrations.py            # 加法迁移
│   └── agent_*（已有，不改包边界）
├── pipeline/                    # 已有：P0–P6 + 交通专用逻辑；本 plan 只加适配器
├── scenario/                    # 已有：场景包；作为 packs/ 兼容层保留
├── retrieval/                   # 已有：检索数据面；加 capability 声明
├── models/                      # 已有：领域模型；Event v4 适配器
├── llm/                         # 已有：模型客户端/凭证/台账
├── perception/                  # 已有：感知；不在本 plan 新增模型
├── i18n/                        # 已有：双语
└── cli.py                       # 增加 agent/plan/evidence/pack 子命令

tests/
├── contract/                    # 新增 schema/API/MCP/event-v4/pack-boundary
├── integration/                 # 新增 A0–A4、证据、降级、MCP/A2A、SSE
└── unit/                        # 新增 intent/planning/recipe/evidence/router
```

**Structure Decision**: 采用现有单项目结构，增量建包，不重命名 `pipeline/`/`scenario/`/`models/`。
`agent/` 已在 2026-10-23 从 `platform/` 提取；本 plan 继续在 `agent/` 内增加意图、计划、recipe、
合成与记忆。`packs/` 是 `scenario/` 的演进目标，但通过 loader 适配保留旧包；`platform/` 只加
路由/仓储/迁移，不复制 Agent 逻辑。依赖方向见 [structure.md](../../docs/agentic-video-platform/structure.md)：
`interfaces → agent → capabilities/evidence/packs → pipeline/perception/retrieval → platform core`。

## Phased Delivery

> 这些是交付顺序与退出标准，不是工期承诺；`tasks.md` 会按用户故事拆成可执行任务。

### Phase 0 · 契约与基线（先冻结形状）

- 产出 `contracts/` 全部 schema 与 `event-v4.md`/`error-taxonomy.md`/`agent-api.md`。
- 冻结 `gt_v2` 基线、traffic pack 指标、Answer Ladder 成本/时延阈值与评测口径。
- 补建 SC-005 的 100 条多模态查询集、SC-015 黄金路径任务集、SC-016 证据覆盖判定口径；
  现有 `gt_v2` 5 段只作交通回归基线，不能单独支撑这三项 SC。
- 加 Event v3 读取适配器、`scenario/` 兼容层、`jsonschema` 契约测试。
- 退出：契约测试全绿；旧事件/旧包仍可读；无用户可见行为变化。

### Phase 1 · Pack/Recipe 化（行为不变，语义搬走）

- 新增 `packs/` schema/loader；把交通事件、阈值、提示词、模板、测量口径从 `pipeline/`/`models/`
  声明到 traffic pack。
- 新增 `agent/recipes/` 最小 DAG 执行器；`deep_anomaly_v1` 包装现有 P0–P6，不改变判定逻辑。
- 领域词 lint：`agent/`、`evidence/`、`platform/` 不出现交通/水位等领域词。
- 退出：交通评测不回归；P0–P6 行为等价；`pipeline/` 不再新增领域词。

### Phase 2 · 统一 Agent 入口（A0–A3）

- `agent/intent.py`：L1/L2/L3 + Slot Filling + unsupported/unclear。
- `agent/planning.py`：Answer Ladder、计划预览、确认令牌、重规划层级。
- `agent/composer.py`：Answer/Report/Dossier 合成，citation 绑定，证据覆盖声明。
- `agent/memory.py`：会话/任务窗口；不跨租户。
- `platform/app.py`：扩展 `POST /api/v1/chat` 与新增 agent run/confirm 端点；SSE 进度。
- 退出：A0/A1/A2/A3 五条路径可演示；80% 简单问题不跑全管线；100% 结论带引用或声明无证据；
  计划预览包含成本/时长/数据边界。

### Phase 3 · 能力、检索与 A4 调查

- `capabilities/`：registry/router/adapters；能力清单覆盖 LLM/VLM/小模型/CV/检索/传感器/动作。
- 路由记录候选/选择/降级链；不可用与无结果严格区分；质量声明必须来自评测。
- `retrieval/` 补能力声明、范围过滤与 agent 工具装配；原生视频/音频仍按现状如实声明未实现。
- A4：多视频检索、统一时间线、候选关联、摄像头覆盖缺口；只做外观相似线索，不做身份确认。
- 退出：能力清单可查询；降级链可回放；检索 Top-5 达冻结基线；无静默替换；A4 能输出 Dossier 雏形。

### Phase 4 · 接口与 UI

- `interfaces/mcp/`、`interfaces/a2a/`、`interfaces/cli/`；能力对等矩阵由真实状态生成。
- Web Chat + Canvas：计划预览、实时阶段、证据抽屉、动作确认；A2UI 组件注册表与安全渲染。
- 写操作：Agent 提议 + 用户确认 + 平台执行；MCP/A2A 写操作返回 `input-required`/确认令牌。
- 退出：Web/CLI/API/MCP 核心操作对等；未实现能力如实标不可用；键盘/读屏/双语通过。

### Phase 5 · 部署、评测与安全收口

- `deploy/profiles/`：cloud/on-prem/hybrid/edge/air-gapped；边缘缓存/恢复/冲突处理。
- per-pack eval、trajectory、pass^k、红队、压测、成本归属。
- 退出：SC-001/004/007/008/010/016–021 达标；无高危未缓解项。

## Phase 0：研究结论

见 [research.md](research.md)。关键决策：

- 一个 Agent Core + 五个接口 adapter；不把每个角色做成独立聊天入口。
- 意图三层，确定性规则先行；A0–A4 档位由所需证据与成本决定。
- 计划是“显式 DAG + 内层受控 ReAct”，不是自由循环；重规划分层并记录 diff。
- 证据用 Observation/Claim 两层，Event v3 通过适配器兼容。
- PackManifest/RecipeSpec 声明式、版本化、成熟度分级；`scenario/` 作为兼容层。
- Capability Registry 统一描述能力，路由带过滤、排序、降级与质量声明。
- MCP/A2A 走可选 interop adapter；缺失时如实 `capability_unavailable`。
- 部署以同一包与 Recipe 复用为原则；边缘允许能力裁剪但必须声明。

## Phase 1：数据模型与契约

- [data-model.md](data-model.md)：Tenant/User/Video/Camera/Site/Conversation/Intent/Plan/
  Capability/Pack/Recipe/RecipeRun/Observation/Claim/Answer/Report/Dossier/Alert/Evaluation/
  RunRecord/DeploymentProfile/InterfaceContract 的字段、关系、校验与状态机。
- [contracts/](contracts/)：Observation、Claim、Capability、PackManifest、Recipe、RunRecord、
  UISpec、Event v4、错误分类、Agent API/MCP/A2A 形状。
- [quickstart.md](quickstart.md)：A0–A4、证据引用、降级、pack/recipe、MCP 的可执行验收。

## Dependencies & Migration

| 依赖 | 现状 | 本 plan 的处理 |
|---|---|---|
| 001 引擎/Event v3 | 已实现，交通专用字段 | 加 Event v4 适配器；v3 继续可读；不重写 P0–P6 |
| 002 harness/agent | 部分实现，P2 裁决 | 复用 harness；统一入口替换“视频即建任务”的二元路由；修正 002 的过度表述（tasks 阶段） |
| 003 平台 API/DB | 已实现 M3 | 加 agent/evidence/capability 路由与加法迁移；租户隔离沿用 |
| 004 检索 | 文本/图像/视频帧已实现 | 加 capability 声明与 agent 工具装配；未实现模态如实声明 |
| 005 前台 | 设计/静态站 | 加 Chat+Canvas/A2UI/计划预览/证据抽屉；作为 Phase 4 |
| 006 评测/包 | spec+plan，未实现 | 用其 gt_v2/评测口径；PackManifest/RecipeSpec 先落契约，tasks 阶段补 006 的 pack eval |
| 007 账号/模型档案 | 已实现 | 复用模型档案与台账；成本归属增加 capability/pack 维度 |
| 008 感知 | 骨架已实现 | 作为 traffic recipe 的能力；不新增模型 |
| 009 召回 | spec only | 与 A4 的边界在 tasks 阶段定；本 plan 只定义 Agent/证据接口 |
| 010 检索空间 | 已实现 | 作为检索能力的一个视图；不改 011 契约 |

迁移纪律：

1. 所有新字段/表为加法；Event v3 与旧 `scenario/` 包在适配层保留至少一个发布周期。
2. 新代码只进目标包；旧 import 不强制搬迁；`pipeline/agent_stage.py` 的 P2 适配器在 Phase 2 迁到
   `agent/recipes/` 或改为回调，消除分析层对 agent 的反向依赖。
3. 领域词只进 `packs/`；发现核心包新增领域词即回退重构。
4. 任何提示词/模型/参数变更必须附 `gt_v2` 对比表；任何 pack/recipe 变更必须过 pack eval 门。

## Risks & Mitigations

| 风险 | 影响 | 缓解 |
|---|---|---|
| 意图/槽位准确率不足 | 走错档位、成本浪费 | L1 规则覆盖高频；L2/L3 阈值用自有测试集标定；低置信澄清而非硬猜；按意图/档位评估 |
| Answer Ladder 被绕过 | 又回到“所有问题跑全管线” | planning 只给默认路径与成本；显式档位不被拒绝（宪法 IX）；A3/A4 必须计划确认；缺 Recipe 返回具体 gap 并用 A2 替代；测试断言简单问题默认不建深析任务 |
| Pack 迁移导致交通回归 | 现有质量下降 | 行为不变迁移；`gt_v2` 门禁；新旧 pack 双读；回滚开关 |
| 证据模型与 Event v3 冲突 | 旧产物不可读/报告缺证据 | Observation/Claim 为加法；Event v3 适配器；测量优先规则映射到 Claim |
| A2 被误用为事件定性 | 违反宪法 II/证据链 | A2 仅回答指定帧观察；事件级问题默认 A3/A4；显式浅档如实标注、不静默升档；显式深档不被意图拒绝（宪法 IX） |
| MCP/A2A 工具投毒/过度代理 | 越权/外部副作用 | 固定版本/哈希、allowlist、schema 校验、写操作确认、审计、红队 |
| 向量索引能力被夸大 | 检索质量/容量误判 | capability 声明如实写 `vector_json`；未评测标 unknown；Top-5 基线冻结 |
| 边缘/气隙范围膨胀 | 交付失控 | Phase 5 才做 profile；核心契约先行；边缘能力裁剪如实声明 |
| 评测基线不足 | SC 无法验收 | Phase 0 冻结数据集/口径；真实语料回归不通过不宣称达标 |

## Acceptance & Verification

- **契约**：`pytest tests/contract -q`；JSON Schema 校验 + Event v3/v4 互读 + 双语 + pack boundary。
- **单元**：`pytest tests/unit -q`；意图/档位/DAG/证据状态机/降级/预算/租户隔离。
- **集成**：`pytest tests/integration -q`；mock 模型的 A0–A4、确认/拒绝、重规划、SSE、MCP/A2A。
- **回归**：`gt_v2` 五段种子对比表；交通 pack 迁移前后指标不劣化。
- **Web**：`python web/tools/smoke.py`；中英双语、零控制台报错、证据/计划卡可渲染。
- **手动/演示**：`quickstart.md` 的 7 个场景；特别是 A0 声明未看视频、A2 声明观察帧、
  A3 计划含数据边界、证据 citation 可点、无模型/无索引时诚实降级。

## Requirement Coverage

| Spec 簇 | 主要落点 | 验收 |
|---|---|---|
| A. FR-001–008 统一入口与意图 | `agent/intent.py`、`agent/planning.py`、`POST /api/v1/chat` | 三层意图/槽位、A0–A4 选择、澄清/拒识、计划预览 |
| B. FR-009–016 计划、执行与恢复 | `agent/recipes/runtime.py`、`agent/planning.py`、run/confirm/SSE | DAG/并行/检查点、重试上限、确认令牌、恢复、预算 |
| C. FR-017–024 能力、模型与算法 | `capabilities/`、`/api/v1/agent/capabilities` | 能力清单、路由/降级、中心/边缘、质量声明、版本记录 |
| D. FR-025–032 证据、答案与报告 | `evidence/`、`agent/composer.py`、证据/Claim API | Observation/Claim、citation、五种输出、双语、复现 |
| E. FR-033–037 检索 | `retrieval/` capability 声明、`search_videos` 工具 | 文/图/视频检索、范围过滤、相似≠同一、不可用≠无结果 |
| F. FR-038–044 风险预警与行动 | alerts/actions API、`AgentRun` 审计、人工复核 | 预警字段、通知、确认/派发/误报、写操作确认 |
| G. FR-045–049 多视频/时空 | `agent/recipes/` A4、timeline/dossier、Camera/Site | 统一时间线、候选关联、覆盖缺口、红线 |
| H. FR-050–058 部署、接口与集成 | `interfaces/`、`deploy/profiles/`、parity API | 五入口对等、边缘同步、租户/配额/成本、保留/删除 |
| I. FR-059–065 领域包与扩展 | `packs/`、`packs/builtin/`、pack eval | manifest/recipe/maturity、零核心改动、灰度/回滚 |
| J. FR-066–075 安全、治理与质量 | `interfaces/mcp`、策略/审计、eval harness | 威胁模型、工具治理、可回放、per-pack eval、双语/可访问性 |
| K. FR-076–087 统一 Agent 核心、证据覆盖与可复现 | `agent/`、`evidence/`、`RunRecord` | 同 Core、A0–A4 证据覆盖、双证据、路由记录、replan diff、复现包、citation、MCP/A2A 安全 |

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|---|---|---|
| 新增 `agent/intent`、`agent/planning`、`agent/recipes`、`capabilities/`、`evidence/`、`interfaces/` 多个包 | 011 需要统一入口、能力路由、证据与多接口；继续塞进 `platform/` 会形成上帝包，接口语义会分叉 | 只加一个 `agent/orchestrator.py`：无法分离意图/计划/证据/接口，测试与权限边界会混在一起；后续拆包成本更高 |
| A2 定向观察不跑完整 L0 | 用户要快速回答“画面里有什么/写的什么”，全量 L0 会让简单问题变慢变贵，违背 Answer Ladder 目标 | 所有问题都跑 L0/P0–P6：成本与延迟不可接受，且 80% 简单问题直答目标无法达成；边界是 A2 不做事件定性、不替代证据链 |
| MCP/A2A 作为可选 interop extra | 011 要求开放接口，但不能让基础镜像被协议 SDK 绑死；无 SDK 时仍要诚实可用/不可用 | 只做 REST：不满足 MCP/A2A 需求；强制安装 SDK：增加基础镜像与供应链风险，且本地/气隙部署不需要 |
| 声明式 Recipe DAG + 受控 ReAct | Pack 需要可检查的步骤、预算、检查点与失败策略；纯自由 ReAct 无法审计/复现，纯硬编码管线又无法扩展 | 继续写 `if type_id == ...`：违反场景包边界；纯自由 agent：不可复现、预算不可控、难以评测 |
| Event v3 适配器与 `scenario/` 兼容层 | 现有交通链路、历史运行、旧包必须可读；一次性迁移风险高 | 直接改成 Event v4/新 packs：破坏历史产物与现有回归，无法回滚 |

## Phase 2 Handoff

`tasks.md` 尚未生成。生成时应按用户故事与 Phase 0–5 分组，至少包含：

- 契约/迁移：schema、Event v3 适配器、DB 迁移、兼容测试。
- Agent Core：intent/planning/composer/memory/recipes。
- Evidence：Observation/Claim store、binder、citation。
- Capability：registry/router/adapters、降级与质量声明。
- Interfaces：REST/CLI/MCP/A2A、SSE、confirm token。
- UI：Chat+Canvas、计划预览、证据抽屉、动作确认、A2UI 安全渲染。
- Eval/Security：gt_v2、pack eval、红队、预算/隔离/双语门禁。
