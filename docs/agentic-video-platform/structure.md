# 代码结构：现状评估、目标分层与迁移

> 状态：2026-10-23。本文回答两个问题：当前目录是否合理、需要怎么调。
> 配套可视化：[architecture.html](./architecture.html) 的「代码结构」页签。
> 需求基线：`specs/011-agentic-video-platform/spec.md`。

## 1. 结论

整体布局是合理的：`src/` 布局、`tests/{unit,integration,contract}` 分层、`web/` 零构建静态站、
`deploy/`、`scripts/`、`specs/` 各自独立，不需要推倒重来。

真正的问题是**一个包承担了太多角色**：`src/panoptes/platform/` 同时放 API、认证、仓储、存储、
任务队列、模型档案、对话运行时和 agent harness。随着 011 引入意图、规划、recipe、能力路由、
证据与多接口，如果继续往 `platform/` 里加，会变成不可维护的上帝包。

因此做了一次低风险、可回滚的结构调整：

- 把 `harness`、`agent_runtime.py`、`assistant.py`、`general_tools.py` 从 `platform/` 提取到
  新的 `src/panoptes/agent/`（行为不变，import/测试/文档同步更新）。
- 不重命名 `pipeline/`、`scenario/`、`models/`；它们的历史包袱重，先加适配层，避免大面积破坏
  import、测试与历史 spec。
- 后续按 011 增量建 `capabilities/`、`evidence/`、`interfaces/`，再拆 `platform/`。

## 2. 现状目录（2026-10-23）

```text
AIVideoPlatform/
├── src/panoptes/
│   ├── agent/                 # 2026-10-23 新提取：对话 ReAct、harness、通用只读工具
│   │   ├── agent_runtime.py
│   │   ├── assistant.py
│   │   ├── general_tools.py
│   │   └── harness/           # 角色/工具规格/策略/预算/会话/运行记录
│   ├── platform/              # 网关、认证、仓储、存储、任务、模型档案、迁移、运维
│   ├── pipeline/              # P0–P6 确定性管线 + 交通专用分支 + P2 agent 适配
│   ├── perception/            # 场景路由、检测适配、跟踪、几何、接触、单方事故
│   ├── retrieval/             # 文本/图像/视频帧检索、索引、outbox、检索空间
│   ├── models/                # 领域模型：Event/Candidate/Evidence/Report/Budget/Profile
│   ├── scenario/              # 场景包 schema、loader、packs
│   ├── llm/                   # 网关客户端、凭证、调用台账、缓存、提示词 registry
│   ├── smallmodel/            # YOLOX-S ONNX、MOG2/亮斑等小模型
│   ├── signals/               # L0 免费信号
│   ├── media/                 # 视频探测、帧、缩略图、媒体工具
│   ├── eval/                  # 评测 harness / 指标
│   ├── i18n/                  # 中英文案、语言协商
│   ├── prompts/               # 提示词与版本
│   ├── cli.py                 # CLI 入口
│   ├── config.py              # RunConfig
│   └── contracts.py
├── web/                       # 零构建静态站点（对话/画布/检索/任务/报告）
├── tests/                     # unit / integration / contract / fixtures
├── deploy/                    # Dockerfile、compose、Caddy、部署脚本
├── scripts/                   # 模型拉取、语料、索引重建、评测、冒烟
├── eval/                      # gt_v2 种子、基准、评测缓存
├── specs/                     # 001–011 规格库
├── docs/                      # 当前架构、目标架构、设计、图示
├── prototypes/                # 历史视觉稿（档案）
├── prototypes-backup-blue-20261020/  # 蓝色 v3 快照（档案）
├── .creative-design/          # Logo / 品牌设计源文件（档案）
├── legacy/                    # 冻结的方法论原型脚本（档案）
└── var/                       # 运行数据/模型/密钥（gitignore）
```

规模参考（文件数量，不含测试）：`platform` 约 23 个 Python 模块，`pipeline` 22，`perception` 15，
`retrieval` 12，`models` 10，`agent` 13（含 harness 9 个）。`tests` 97 个测试文件。

## 3. 哪些是合理的

1. **`src/` 布局 + 独立 `tests/`**：打包、导入和测试路径清晰，没有把测试混进产品包。
2. **引擎与平台分离**：`pipeline/` 是分析内核，`platform/` 通过子进程调用 `panoptes.cli`，
   凭证隔离、崩溃隔离、取消/超时都成立。这是 003 的关键设计，不应被 011 破坏。
3. **能力包按模态/职责拆分**：`perception/`、`retrieval/`、`llm/`、`smallmodel/`、`signals/`
   边界清楚，新增能力有地方放。
4. **领域包单独一层**：`scenario/` 已经是“领域可变物”的落点，方向正确；只是还缺 manifest、
   recipe、成熟度和租户覆盖。
5. **前端零构建**：`web/` 不引入 Node 工具链，适合本地/私有化交付；与 FastAPI 静态托管一致。
6. **规格库独立**：`specs/` 按 feature 分目录，plan/tasks/contracts 与代码解耦，适合 SDD。

## 4. 结构问题与调整

| 结构问题 | 影响 | 调整 | 优先级 |
|---|---|---|---|
| `platform/` 过大，混入 API、仓储、存储、任务、模型档案、agent | 新能力继续塞会形成上帝包；模块边界靠自觉，测试也难按层切 | 先提取 `agent/`（已完成）；后续拆 `platform/api`、`platform/core`、`platform/runtime`、`platform/storage` | P0 |
| `pipeline/` 混入交通专用逻辑（`collision_evidence.py`、`hazard_*`、`report_narrative.py`、`p6_report.py` 的固定六章） | 新领域必须改核心；报告模板无法按 pack 覆盖 | 通用阶段保留；领域词/阈值/模板迁到 pack；recipe runtime 落地后再评估是否改名 `analysis/` | P1 |
| `scenario/` 只有代码定义的包，缺 manifest / recipe / eval / maturity | 包无法独立版本化、灰度、回滚；租户无法覆盖 | 增加 `PackManifest`、`RecipeSpec`、评测与成熟度；现有 `loader` 作为兼容适配层 | P1 |
| 缺少 `capabilities/` | 模型、算法、检索、传感器的能力描述分散；无法统一路由、降级、中心/边缘放置 | 新增能力注册表 + 路由器 + 适配器；`harness.TOOL_SPECS` 继续作为 agent 面工具目录 | P1 |
| 缺少 `evidence/` | Observation/Claim 现在散在 `models/evidence.py` 与事件模型里，跨检索/分析/报告复用困难 | 新增证据域：Observation、Claim、Provenance、Citation；先兼容现有事件 v3 | P0 |
| 缺少 `interfaces/` | Web/API/CLI 各自接线；MCP/A2A 没有共同适配层，容易出现能力不对等 | 新增接口适配层，所有入口共享同一 Agent Core、策略、证据与审计 | P2 |
| 根目录档案与数据目录多（`prototypes*`、`.creative-design`、`legacy`、`H3_corpus`） | 认知负担；容易误把档案/语料当产品代码提交 | 档案保留但明确标注；`H3_corpus/` 已加入 `.gitignore`；不把档案混入 `src/` | P3 |
| `models/` 名称同时像“领域模型”和“机器学习模型” | 新人容易误解；与 `smallmodel/`、`perception/` 的模型概念混淆 | 暂不改名；文档统一称“领域模型”；等 011 的 `evidence/` 落地后再评估 | P3 |

## 5. 已完成的调整（2026-10-23）

### 5.1 提取 `agent/`

移动（`git mv`，保留历史）：

```text
src/panoptes/platform/harness/          -> src/panoptes/agent/harness/
src/panoptes/platform/agent_runtime.py  -> src/panoptes/agent/agent_runtime.py
src/panoptes/platform/assistant.py      -> src/panoptes/agent/assistant.py
src/panoptes/platform/general_tools.py  -> src/panoptes/agent/general_tools.py
```

新增 `src/panoptes/agent/__init__.py`，写清边界：agent 层依赖 platform 的仓储/密钥/模型档案，
但 HTTP 层只能通过 agent 层暴露对话与编排能力；工具白名单、租户隔离、写操作确认由
`harness.policy` 执行，不靠提示词。

同步修改：

- `platform/app.py`、`platform/conversations.py`、`platform/tasks.py`、`pipeline/agent_stage.py`
  的 import。
- 6 个测试文件的 import。
- `AGENTS.md`、`CONTRIBUTING.md`、`docs/architecture.md`、`web/README.md`、
  `specs/002-agent-runtime/{spec,plan,tasks,validation}.md`、`specs/003-platform-backend/implementation.md`、
  `specs/005-command-center/design/design.md` 中的路径引用。
- 在 002 spec 增加目录调整说明：行为不变，011 的编排在该层继续扩展。

### 5.2 为什么先做这一步

- **收益明确**：`platform` 不再包含 agent 运行时；011 的 intent/planner/recipe 有明确的落点。
- **风险可控**：只移动文件 + 改 import，不改变运行逻辑；单元测试与集成测试可验证。
- **不阻塞后续**：`pipeline/agent_stage.py` 仍可继续用 `agent.harness`，不需要等 recipe runtime。

### 5.3 没有做的事

- 没有把 `pipeline/` 改名 `analysis/`：22 个模块、大量 import 和历史 spec 都会受影响。
- 没有把 `scenario/` 改名 `packs/`：`scenario` 已是公开概念（scenario pack），改名收益低。
- 没有拆 `platform/`：23 个模块的拆分需要独立 PR 和完整回归，放在 011 Phase 1 之后。
- 没有移动 `prototypes/`、`legacy/`、`.creative-design/`：它们是历史档案，移动会破坏文档链接；
  先在结构文档中标注。

## 6. 目标目录

```text
src/panoptes/
├── agent/                 # 已有：runtime / assistant / general_tools / harness
│   ├── intent/            # 目标：三层意图 + Slot Filling + 约束
│   ├── planning/          # 目标：G4C 计划、Answer Ladder、Replan
│   ├── recipes/           # 目标：Recipe runtime、checkpoint、correction
│   ├── composer/          # 目标：Answer / Report / Dossier 合成
│   ├── memory/            # 目标：会话/任务/租户记忆（不含跨租户）
│   └── harness/           # 已有：角色/工具/策略/预算/会话/运行记录
├── capabilities/          # 目标：Capability Registry + Router + adapters
│   ├── registry.py
│   ├── router.py
│   └── adapters/          # llm / vision / cv / retrieval / sensor / action
├── evidence/              # 目标：Observation / Claim / Provenance / Citation
├── interfaces/            # 目标：MCP / A2A / CLI 适配层
├── packs/                 # 目标：manifest + recipes + prompts + eval（兼容 scenario/）
├── analysis/              # 目标：通用 P0–P6 阶段（由 pipeline/ 平滑迁移）
├── perception/            # 保留：CV 原子能力
├── retrieval/             # 保留：检索数据面
├── llm/                   # 保留：底层模型客户端/凭证/台账
├── models/                # 保留：领域模型
├── platform/              # 保留，后续拆分：
│   ├── api/               # app / routes / messages / media / artifacts
│   ├── core/              # config / db / repo / migrations / security / secrets / vault
│   ├── runtime/           # tasks / worker / retention / health
│   └── storage/           # storage / artifacts
├── cli.py
├── config.py
└── contracts.py

web/                       # 保留：零构建静态站
deploy/                    # 目标：profiles/（cloud / on-prem / hybrid / air-gapped）
tests/                     # 保留：unit / integration / contract / fixtures
specs/                     # 保留
docs/                      # 保留
```

目标树里带“目标”的目录不要求一次建完；新代码按目标位置落，旧代码留在原处直到有独立迁移 PR。

## 7. 依赖规则

```text
interfaces
   ↓
agent
   ↓
capabilities / evidence / packs
   ↓
analysis / perception / retrieval
   ↓
platform core（config / db / repo / secrets）
```

硬规则：

1. **`analysis` 不得 import `agent`**。分析内核不知道 agent 的存在，只接受参数、返回事实。
   当前 `pipeline/agent_stage.py` 是唯一例外：它是 P2 的 agent 适配器，recipe runtime 落地后
   应迁到 `agent/recipes/` 或通过回调注入。
2. **`packs` 不得 import `platform`/`agent`**。领域包是数据与声明（manifest/recipe/prompt/eval），
   不是可执行平台代码；需要执行的能力通过 recipe 的 `use` 引用。
3. **`capabilities` 可以 import `analysis`/`perception`/`retrieval`/`llm`**，但不得 import `agent`。
   能力层是“能做什么”，agent 层是“决定做什么”。
4. **`platform` 不得 import `analysis`**。平台通过子进程调用引擎的边界继续保持；这是凭证与崩溃
   隔离的基础。
5. **`interfaces` 可以 import `agent`**，但不得绕过 agent 直接写库或调用模型。MCP/A2A/CLI 的
   权限、确认、审计必须与 Web 一致。
6. **没有反向依赖**。如果新代码需要反向 import，先改接口/事件，不要加临时 import。

## 8. 迁移批次

代码迁移与产品验证可以并行，不要求同序；原则是**每个批次只动一个边界，测试随代码走**。

### 批次 0：契约 + agent 层（部分完成）

- Event v4 / Observation / Claim / PackManifest / RecipeSpec / CapabilityDescriptor / UISpec。
- 错误分类与诚实降级规则；用 `gt_v2` 建立基线。
- `agent/` 提取（已完成）；后续 intent/planning/composer 在 `agent/` 内增量添加。

### 批次 1：交通 pack 化（行为不变）

- 把事件类型、阈值、提示词、报告模板、测量口径从 `pipeline/`/`models/` 迁到 traffic pack。
- P0–P6 收敛为 `deep_anomaly_v1` recipe；核心 lint 禁止新增领域词。
- 现有交通评测不回归；`pipeline/agent_stage.py` 暂时保留，作为 P2 适配器。

### 批次 2：证据 + 能力 + recipe runtime

- `evidence/`：Observation/Claim/Provenance 模型与存储；兼容 Event v3。
- `capabilities/`：注册表、路由、降级链、中心/边缘放置。
- `packs/`：manifest/recipe/eval/maturity；用第二个领域（crowd 或 water_level）验证零核心改动。
- 把 `pipeline/agent_stage.py` 迁到 `agent/recipes/` 或改成回调，消除分析层对 agent 的反向依赖。

### 批次 3：统一 Agent + 接口

- `agent/intent/`、`agent/planning/`、`agent/composer/`：三层意图、Answer Ladder、G4C、合成。
- `interfaces/mcp/`、`interfaces/a2a/`、`interfaces/cli/`；能力对等矩阵。
- `platform/api|core|runtime|storage` 拆分；每次拆一个边界。
- `deploy/profiles/`：cloud / on-prem / hybrid / air-gapped。

### 批次 4：质量与安全收口

- per-pack eval、trajectory、pass^k、红队、压测。
- 发布门禁、漂移监控、回滚演练、数据保留/删除验证。

## 9. 根目录与数据目录

- `prototypes/`、`prototypes-backup-blue-20261020/`、`.creative-design/`：历史视觉稿/品牌源文件，
  保留为档案；不要在其中新增产品代码。
- `legacy/`：冻结的方法论原型脚本，只读参考；不要作为运行时依赖。
- `H3_corpus/`：本地评测/演示语料，约 62MB，已加入 `.gitignore`；正式语料走 `eval/` 与 Git LFS。
- `var/`、`runs/`、`logs/`、`.eval-cache*/`：运行产物，已忽略；不要提交。
- `notes/`：会议/命名记录，保留；不属于运行时。

## 10. 验证

结构调整后至少跑：

```bash
.venv/bin/pytest tests/unit -q
.venv/bin/pytest tests/integration tests/contract -q
.venv/bin/python web/tools/smoke.py
ruff check src tests
```

本次 `agent/` 提取已完成 import 冒烟与相关单测；全量回归结果见本轮交付说明。
