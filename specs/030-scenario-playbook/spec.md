# Feature Specification: 场景 Playbook 与动态工作流（SOP 执行层）

**Feature Branch**: `030-scenario-playbook`

**Created**: 2026-11-04

**Status**: Draft（骨架，待 `/speckit-clarify` + `/speckit-plan`）

**Input**: 用户原话——「技能包是各个场景的逻辑跟平台解耦的，当前技能包还没有打开；技能包也是 agent 和 workflow。可以通过输入视频、文档、提示词，让 agent 自己创造一个 workflow（agent skill dynamic workflow 或 code-based pipeline），清晰展示识别过程中的处理逻辑。SOP 要像解放军步兵班作战手册：什么场景、怎么做步骤、为什么先做第一步、做好的标准、出了问题怎么办。视频分析也一样：大小模型、上下文、工具，如何针对不同场景做精细的动态意图理解、规划、执行、监控。」

---

## 背景与定位

**029 已落地**：统一 `PackManifestV2`（`kind` / `analysis_mode` / `tools[].layer` / `uses_free_signals`）、`pack_installations`（V20）、6 个内置包的声明映射、能力目录与边界说明书。它解决了“**装**”——包能被安装、列出、加载、声明能力与边界。

**029 没有解决“打开”**：manifest 只有参数与元数据，没有“先做什么、为什么先做、做完的标准、失败怎么办”的执行逻辑；`kind=workflow` 没有 `playbook_ref`；agent 的工具/规划/监控仍散在 `agent/eyes_tools.py`、`plan_tools.py`、`reasoning/` 里；6 个内置包的判断逻辑仍在 Python 管线中，外部只能看到“用了哪个包”。

**015 已有设计**：`PackFlow` IR（场景/节点/端口/证据契约/执行语义/校验/发布）与 Studio 设计，但只有 spec，没有 plan/tasks；**023** 已实现 Recipe 图的查看/编辑，但编辑的是 Recipe，不是 PackFlow；**022/024/026/027/028** 已实现 agent 取证工具、场景策略、计划与开放探索，但未绑定到可发布的 playbook。

**本特性要补的**：把技能包从“可安装的声明”升级为**可执行、可解释、可监控、可发布的 SOP**：
一份 Playbook IR，三种执行物化（确定性管线 / 动态 workflow / agent skill），统一的证据/覆盖/Claim 上限，以及“从文本、文档、示例视频生成草稿 IR”的作者化闭环。

**边界**：不新增视频理解能力；不改 P0–P6 引擎内部；不执行任意代码；开放式 agent 调查仍不可作者化，只读回放。6 个内置包先作为**不透明技能节点**接入，不要求一次性重写内部实现。

---

## 术语

| 词 | 含义 |
|---|---|
| **Playbook** | 一份可发布的 SOP IR：场景、步骤、端口、证据、预算、失败处置、监控 |
| **Node** | Playbook 的一步；来自节点注册表，有类型化输入/输出与执行语义 |
| **Face / 物化** | 同一 IR 的三种执行形态：`pipeline`（编译成确定性管线）、`workflow`（解释执行 DAG）、`agent`（作为 ReAct 策略） |
| **Claim 上限** | 该 Playbook 允许产出的最强结论：`confirmed` / `suspected` / `observation` |
| **SOP 五问** | 什么场景、怎么做、为什么先做、做完的标准、出问题怎么办 |
| **Opaque skill node** | 把现有确定性技能（统计/监测/碰撞）包成一个节点，内部不可见，输入输出/成本/失败语义可见 |

---

## Clarifications

### Session 2026-11-04

- Q: 030 的 `playbook_ref` 怎么挂到刚落地的 029 包契约上？ → A: 加到 029 的 `PackManifestV2`：新增可选 `playbook_ref` / `agent_policy_ref`，schema 增量，不改变现有 `kind` / `analysis_mode` / 6 个内置包映射。
- Q: 示例视频 → 候选 Playbook 的能力，v1 开放给谁？ → A: 仅内部作者化助手（平台/交付团队）；客户不可见，必须人审 + shadow，不自动发布。
- Q: 首批 golden 等价用哪三个场景？ → A: **6 个全做**，不设三场景捷径；第一轮就对齐 6 个内置包的 golden 输出。
- Q: Playbook IR 与节点注册表放哪一层？ → A: IR 数据放 `scenario/playbooks/`；运行时放 `agent/playbook/`；节点注册表放 `capabilities/nodes.py`；反向依赖禁止。
- Q: IR 的 `edges` / `FailurePolicy.condition` / flow 级 `model_policy` 与当前 schema 不一致，按哪边实现？ → A: **以 schema 为准**：`edges` 由 `needs` 派生，不新增字段；`FailurePolicy.condition` 与 flow 级 `model_policy` 是 P2 增量，v1 只支持节点级 `on_failure` / `nodes[].model`；文档与 UI 不得声称已支持。
- Q: HTTP 错误信封用扁平还是嵌套？ → A: 沿用平台实测的**嵌套** `{"error":{code,message,request_id,lang,detail_zh,detail_en,details}}`；前端按 `code` 渲染，不解析 `detail` 字符串。
- Q: 状态词与列名的拼写口径？ → A: 存库状态用 `canceled`（单 l）；数据集样本分组列用 `group_kind`（`GROUP` 是 SQL 关键字）；评测未验证用 `unverified`（0/1）+ `gt_status`。

---

## 结构决策（2026-11-04）

| 层 | 位置 | 内容 | 依赖方向 |
|---|---|---|---|
| 领域数据 | `scenario/playbooks/` | IR schema + 6 个内置 Playbook YAML/JSON；不 import agent | 只依赖 pydantic/标准库 |
| 能力面 | `capabilities/nodes.py` | 节点类型注册表（端口/参数/成本/L 档/失败语义/健康） | 不 import agent |
| 运行时 | `agent/playbook/` | 校验器、编译器、解释器、agent 绑定、trace | → `scenario/playbooks` + `capabilities/nodes` |
| 契约增量 | `packs/contract.py` | 新增可选 `playbook_ref` / `agent_policy_ref`（029 增量） | 不 import 以上三层 |

**禁令**：`scenario/playbooks/` 不得 import `agent/`；`capabilities/nodes.py` 不得 import `agent/`；`agent/playbook/` 可以 import 前两者。CI 增加 import 方向检查。

---

## User Scenarios & Testing *(mandatory)*

### User Story 1 - 6 个内置包变成可执行 Playbook，行为不变 (Priority: P1)

平台工程师把 6 个内置包的处理逻辑声明为 Playbook：`traffic` / `road_debris` / `wrong_way` / `flow_stats` / `zone_intrusion` / `rail_intrusion`。每个包先以 `skill.*` 不透明节点接入，Playbook 只声明输入、输出、预算、证据与失败语义；内部仍调用既有管线。同一视频、同一参数，输出与现管线一致。

**Why this priority**：这是“可执行”的物理证据；没有它，Playbook 只是第二份文档。

**Independent Test**：对 6 个包各选 1 段 fixture，分别走现管线与 Playbook；事件/台账/报告 diff 为空；`confirmed` 结论的证据三元组一致。

**Acceptance Scenarios**：

1. **Given** 一个已存在的确定性技能，**When** 注册为 `skill.*` 节点并写进 Playbook，**Then** 同一视频的输出与现管线一致，差异有明确解释（FR-037）。
2. **Given** Playbook 运行，**When** 记录逐节点状态，**Then** 每个节点有 `node_id/type/status/params_hash/input_hash/cost/evidence_refs`（FR-027）。
3. **Given** 某个内置包没有事件清单（`statistics`/`monitoring`），**When** 写 Playbook，**Then** 允许 `event_types=[]`，但必须有台账/巡检输出与覆盖声明。

---

### User Story 2 - SOP 五问成为可校验契约 (Priority: P1)

领域专家打开一个 Playbook，能看到并校验：场景与触发条件、步骤、每步的顺序理由、每步“做完的标准”、每步“出问题怎么办”、检查点/上报点。缺任何一项，发布被阻止。

**Why this priority**：用户明确要“像步兵班手册一样清晰”；清晰不是文档风格，是**可校验字段**。

**Independent Test**：构造一个缺 `rationale` 的步骤、一个缺 `acceptance` 的终端节点、一个缺 `on_failure` 的模型调用；三次发布均被拒绝并定位到节点/字段。

**Acceptance Scenarios**：

1. **Given** 一个步骤有 `needs`，**When** 没有 `rationale`，**Then** lint 失败，提示“说明为什么在这个依赖之后执行”。
2. **Given** 一个终端 Claim，**When** 缺 `evidence_contract` 或覆盖下限，**Then** 发布失败（FR-010）。
3. **Given** 一个模型调用节点，**When** `on_failure` 缺 `fallback` 或 `report_to`，**Then** 发布失败（FR-011）。
4. **Given** 一个 `confirmed` 路径，**When** 没有精看覆盖或测量/≥2 独立证据，**Then** 不允许 `claim_ceiling=confirmed`（FR-012）。

---

### User Story 3 - 同一 IR，三种执行，Claim 上限不同 (Priority: P1)

同一个 Playbook 可以被编译成确定性管线、解释成 DAG、或作为 agent 的策略骨架。但 `confirmed` 只能来自确定性/测量路径；agent 自由循环最高只到 `suspected`/`observation`。

**Why this priority**：这是“agent 和 workflow”能共存而不互相污染的边界；没有它，agent 会把“看起来像”写成“确认”。

**Independent Test**：同一 Playbook 分别以 `pipeline` 和 `agent` 执行；`agent` 路径即使看到接触，也只能输出 `suspected`；`pipeline` 路径在有测量时才能 `confirmed`。

**Acceptance Scenarios**：

1. **Given** Playbook 声明 `claim_ceiling=suspected`，**When** agent 执行并想输出 `confirmed`，**Then** 运行时拒绝（FR-015）。
2. **Given** 确定性测量节点产出有效间隙/接触，**When** 语义节点想覆盖它，**Then** 冲突双方保留，`confirmed` 仍以测量为准（宪法 I）。
3. **Given** agent 执行，**When** 它想新增一个未声明的节点/工具，**Then** 拒绝并记入 trace（FR-024）。

---

### User Story 4 - Agent 按 Playbook 规划、执行、监控 (Priority: P2)

Agent 不再自由发挥：它从 Playbook 取场景/步骤/预算/工具白名单，生成可检查的计划（看哪几段、用什么工具、几次调用），执行时记录 plan vs actual，监控覆盖/预算/冲突，必要时有界重规划。

**Why this priority**：这是“动态 workflow”与“乱看”的区别；也是成本/时延可控的前提。

**Independent Test**：给一个 42s 路口视频 + Playbook；trace 含 `plan_recorded`、逐节点执行、`plan_executed`（planned vs actual）、至少一次覆盖声明；未看区间出现在回答里。

**Acceptance Scenarios**：

1. **Given** Playbook 的 `agent` 面，**When** 生成计划，**Then** 计划的每个窗口/工具都在 `applicable_scenes` 与预算内（FR-023）。
2. **Given** 执行中覆盖不足，**When** 触发 replan，**Then** 重规划次数 ≤ 声明上限，且每次都有 `plan_revised` 事件（FR-025）。
3. **Given** 预算触顶，**When** 继续调用模型，**Then** 停止/降级，并在报告与 trace 写明（FR-019）。

---

### User Story 5 - 从文本/文档/示例视频生成草稿 Playbook (Priority: P2)

内部作者化助手（平台/交付团队）输入一段描述、一份 SOP 文档，或几段示例视频；系统产出**草稿 IR**：场景、候选步骤、节点映射、参数默认值、能力缺口、dry-run 计划。草稿不能自动发布，必须人审 + shadow。

**Why this priority**：这是用户说的“让 agent 自己创造 workflow”的可用形态；但必须受节点白名单与证据契约约束。

**Independent Test**：用一条 5–8 步的描述生成草稿；无法实现的步骤给具体 `capability_gap`；不改仓库文件；dry-run 零 token；人审后才可发布。

**Acceptance Scenarios**：

1. **Given** 描述包含当前节点库没有的步骤，**When** 生成草稿，**Then** 返回 `capability_gap`（缺什么 + 替代路径），不发明节点（FR-029）。
2. **Given** 示例视频 + 目标问题，**When** 生成候选 IR，**Then** 必须在留出视频上 dry-run，并标注“候选/未验证”，不得直接生产（FR-030）。
3. **Given** 草稿涉及高风险阈值，**When** 保存/发布，**Then** 要求显式确认并记录确认人/时间/前后值（FR-033）。

---

### User Story 6 - 运行可视化与审计 (Priority: P2)

作者看流程图+文本；值班看逐节点状态/窗口/成本/覆盖/降级；审计看 plan vs actual、每条 Claim 的证据、未看区间、版本。三视图共享同一份 trace。

**Why this priority**：“清晰展示处理逻辑”是产品承诺；没有 trace，Playbook 只是黑盒。

**Independent Test**：跑一次 Playbook，三个视图都能定位到同一 `node_id`；报告中的每条 Claim 可点到证据；未看区间可见。

**Acceptance Scenarios**：

1. **Given** 运行结束，**When** 打开 trace，**Then** 每个节点有状态、耗时、成本、证据引用、失败原因（FR-027）。
2. **Given** 报告中的 `confirmed` Claim，**When** 点击，**Then** 跳到对应帧区间、测量值、模型原话（FR-028）。
3. **Given** 降级/跳过/解析失败，**When** 看报告，**Then** 全部可见，不得写成“未检出”（宪法 V）。

---

### User Story 7 - 版本、发布、回滚、影子 (Priority: P3)

Playbook 有不可变版本；发布到 `assisted/auto` 需要校验、评测绑定、评审记录；影子模式与现管线并行只记录差异；回滚只影响新任务。

**Why this priority**：没有版本/回滚，改一个阈值就是生产事故。

**Independent Test**：发布 → 运行 → 回滚 → 新任务走旧版本、运行中任务不受影响；影子差异可追溯到节点。

**Acceptance Scenarios**：

1. **Given** 新版本发布，**When** 任务提交，**Then** 任务 pin 提交时版本（FR-035）。
2. **Given** 影子模式，**When** 生产运行，**Then** 影子只记录差异，不影响输出（FR-036）。
3. **Given** 回滚，**When** 新任务运行，**Then** 使用旧版本；运行中任务保持原 pin（FR-035）。

---

### Edge Cases

- 场景描述含糊/自相矛盾：要求澄清或返回 `capability_gap`，不得自行选一个解释。
- 文档/视频中的提示注入：视为不可信素材，不改变生成规则/权限。
- 节点不可用/模型超时/解析失败/预算触顶：分别记 `unavailable/timeout/parse_error/budget_exceeded`，不得写成“未检出”。
- 分支跳过的节点输出 `null`：下游必须显式处理（`coalesce`/可选绑定），否则 warning。
- 只移动节点位置：不产生新语义版本。
- 文本编辑与画布冲突：以语义 diff 呈现，作者确认后才替换。
- 跨租户读取/修改：同形 404。
- 边缘部署无 VLM：测量层可跑，语义节点标 `unavailable`，不得改用云端。
- `confirmed` 无精看覆盖、否定结论无负发现：发布阻止。

---

## Requirements *(mandatory)*

### A. Playbook IR 与 SOP 五问

- **FR-001** Playbook MUST 有唯一 `schema_version`（`packflow@1`）、`flow_id`、`version`、`pack_id`，并可由 JSON/YAML 序列化。
- **FR-002** Playbook MUST 声明 `applicable_scenes`（场景类型/机位/昼夜）、`negatives`（不适用条件）、`example_questions`；缺失 MUST 标“未声明”，不得默认适用。
- **FR-003** 每个场景 MUST 写成「阶段 × 可判读触发谓词」（如 `person_track in rail_band >= 1.0s`），不得只写标签。
- **FR-004** 每个步骤 MUST 有 `id`、`type`（节点注册表）、`inputs`、`params`、`operator`（tool/model/agent/human）、`layer`（measurement/semantics/free）。
- **FR-005** 有 `needs` 的步骤 MUST 有 `rationale`（为什么在这个依赖之后），且 `order` 标 `hard|soft`；可换序必须标 `soft`。
- **FR-006** 每个步骤 MUST 有 `acceptance`（可观察判据：计数/覆盖/测量有效/原话），不得只写“准确/清晰”。
- **FR-007** 每个步骤 MUST 有 `on_failure`：`condition → action(retry/degrade/stop/ask_user/replan) → fallback → report_to`；`report_to` 必填。
- **FR-008** Playbook MUST 声明 `monitoring`：进度、覆盖、成本、冲突、停止条件；不得只靠模型“自己记得”。
- **FR-009** Playbook MUST 声明 `model_policy`：每步 `model_tier`（none/fast/strong）、`deterministic`、上下文配额（frames/metadata/memory/retrieval）、工具白名单、调用/帧上限。
- **FR-010** 终端 Claim MUST 有 `evidence_contract`（claim kinds、必需证据、覆盖下限、confirmed 的精看要求、否定结论的负发现要求）。
- **FR-011** Playbook MUST 声明 `claim_ceiling`；`confirmed` 只允许测量/确定性路径，`agent` 面默认 `suspected`。
- **FR-012** Playbook MUST 声明 `budgets`（cost/wall/frames/calls）与版本级 `provenance`（作者、来源、GT、置信度、已知局限）。
- **FR-013** 文本视图 MUST 由 IR 生成，不得手写第二份逻辑；文本编辑 MUST 产出“建议变更 + 语义 diff”，确认前不改执行逻辑。

### B. 执行语义

- **FR-014** 节点注册表 MUST 是调色板、校验、文档、自然语言生成的唯一来源；节点 MUST 有类型化输入/输出、参数 schema、成本档、L 档、确定性、失败语义、健康状态。
- **FR-015** 运行时 MUST 按 `claim_ceiling` 强制结论等级；越级 MUST 拒绝并记事件。
- **FR-016** 执行 MUST 支持 `pipeline`（编译）、`workflow`（解释 DAG）、`agent`（策略骨架）三种物化；同一 IR 的语义哈希 MUST 一致。
- **FR-017** 控制流 MUST 支持分支/枚举分支/有界逐项循环/汇合/子流程/人工确认；MUST NOT 支持无界循环、递归、任意代码。
- **FR-018** 未知/不可用节点 MUST 返回 `unavailable`，不得写成 `not_found` 或“未检出”。
- **FR-019** 预算 MUST 在流程级与节点级生效；超限 MUST 停止或按声明降级，并记录原因。
- **FR-020** 取消 MUST 停止安排新调用；已完成确定性结果保留；已开始模型调用记录费用。
- **FR-021** 确定性节点 MUST 内容寻址缓存；模型节点 MUST 标记非确定性，并记录模型/提示词版本/seed。
- **FR-022** 运行记录 MUST 含 flow_id/version/语义哈希、逐节点状态/成本/证据/覆盖/降级/版本；任务 MUST pin 版本。

### C. Agent 绑定

- **FR-023** Agent MUST 从 Playbook 生成计划，不得自由发明步骤；计划 MUST 在 `applicable_scenes`、工具白名单、窗口/调用上限内。
- **FR-024** 偏离 MUST 只允许窗口/工具/顺序，且 MUST 记录 `deviation` 事件；新增节点/工具 MUST 拒绝。
- **FR-025** 重规划 MUST 有上限与类型（覆盖不足/冲突/失败/预算）；每次 MUST 记 `plan_revised`。
- **FR-026** 回答 MUST 声明覆盖（看了哪些区间、未看哪些），不得把单窗口说成全片。
- **FR-027** 逐节点 trace MUST 可回放：`plan_recorded / node.started / node.finished / node.degraded / plan_executed / flow.finished`。

### D. 合成（“造 workflow”）

- **FR-028** 系统 MUST 支持「文本/文档 → 草稿 IR」：抽取场景/步骤/参数；节点必须来自注册表；无法实现 MUST 返回 `capability_gap`。
- **FR-029** 系统 MUST 支持「示例视频 → 候选 IR」：场景探针、能力发现、候选步骤/ROI/阈值；MUST 在留出视频上 dry-run，且标“候选/未验证”。该能力 MUST 仅对内部作者化助手开放，MUST NOT 暴露租户级 API/UI。
- **FR-030** 系统 MUST 支持「现有包 + 新描述 → 变体」：只改参数/阈值/负条件，MUST 输出与基准的 diff。
- **FR-031** 生成器 MUST NOT 编造节点、静默删除步骤、执行任意代码或 HTTP；文档/视频内容 MUST 视为不可信输入。
- **FR-032** 草稿 MUST NOT 自动发布；发布 MUST 经过人审、dry-run、shadow、评测绑定。
- **FR-033** 高风险参数（确认门槛/区域/模型档位）MUST 显式确认并记录确认人/时间/前后值。

### E. 校验与治理

- **FR-034** 发布前 MUST 通过 SOP lint：五问字段、端口类型、证据/覆盖、预算、能力、双语、版本兼容。
- **FR-035** 发布/回滚 MUST 版本化：运行 pin 版本；回滚只影响新任务。
- **FR-036** 影子模式 MUST 与现管线并行、只记录差异、不影响生产输出。
- **FR-037** 租户隔离、权限（作者/评审者/管理员）、审计 MUST 沿用 015 的治理契约。
- **FR-038** 新增用户可见字符串 MUST 双语；缺翻 MUST 阻止发布。

### F. 迁移与评测

- **FR-039** 6 个内置包 MUST 全部以 `skill.*` 不透明节点接入（不设“先做三个”的捷径）；输入/输出/成本/失败语义可见，内部实现不改。
- **FR-040** 同一视频/参数下，Playbook 输出与现管线 MUST 一致；差异 MUST 有解释，不得用“fixture 通过”替代。
- **FR-041** 评测 MUST 覆盖：SOP 完整性、节点成功率、覆盖、成本/时延、Claim 证据率、误确认率、agent 计划遵守率。
- **FR-042** 提示词/模型/管线参数变更 MUST 附 `gt_v2` 或分场景 GT 对比表；不得把未评测说成已验证。
- **FR-043** 030 MUST 以增量方式扩展 029 的 `PackManifestV2`：新增可选 `playbook_ref` / `agent_policy_ref`；`kind=workflow|hybrid` 时 `playbook_ref` 必填；MUST NOT 改变现有 `kind` / `analysis_mode` / 6 个内置包映射。
- **FR-044** `PackManifestV2` 的 schema 变更 MUST 由 `contract.py` 重新导出 `pack-manifest.model.schema.json` / `pack-manifest.schema.json`，并由契约测试守卫；旧 manifest（无 `playbook_ref`）MUST 继续合法。
- **FR-045** 代码分层 MUST 遵守：IR 数据在 `scenario/playbooks/`、节点注册表在 `capabilities/nodes.py`、运行时在 `agent/playbook/`；`scenario/playbooks/` 与 `capabilities/nodes.py` MUST NOT import `agent/`，由 import 检查门禁。

---

## Key Entities

- **Playbook**：`flow_id/version/pack_id/display_name/description/applicable_scenes/negatives/example_questions/inputs/outputs/evidence_contract/budgets/nodes/edges/monitoring/model_policy/claim_ceiling/provenance`。
- **PlaybookStep**：`id/type/operator/layer/inputs/params/needs/rationale/order/acceptance/on_failure/checkpoint/monitoring`。
- **NodeType**：`type/version/display_name/group/inputs/outputs/params_schema/cost_tier/l_tier/deterministic/failure_semantics/health`。
- **EvidenceContract**：`claim_kinds/required_evidence/min_coverage/fine_coverage_for_confirmed/negative_findings`。
- **CoverageRecord**：`time_ranges/fine_ratio/index_only/unwatched/scope/source`。
- **PlaybookRun**：`flow_id/version/ir_hash/task_id/tenant/user/status/node_results/cost/coverage/claims/degradations/versions`。
- **PlaybookVersion**：`version/semantic_hash/layout_hash/status/maturity/changelog/review/audit`。
- **ClaimCeiling**：`confirmed|suspected|observation`，与执行面和证据绑定。

---

## Success Criteria *(mandatory)*

- **SC-001** 6 个内置包以 `skill.*` 节点接入后，在 6 段 golden 视频上的事件/台账/报告输出与现管线**逐字段 diff 为 0**（允许显式解释的差异）。
- **SC-002** 已发布 Playbook 的 SOP 五问字段覆盖率 **100%**；缺 `rationale/acceptance/on_failure/monitoring` 的发布数为 **0**。
- **SC-003** `confirmed` Claim 缺精看覆盖/测量（或 ≥2 独立证据）的案例数为 **0**；否定结论缺负发现的案例数为 **0**。
- **SC-004** 运行 trace 可回放率 **100%**；`unavailable/not_found/degraded` 在报告与 trace 可见率 **100%**。
- **SC-005** Agent 计划遵守率 **100%**（未声明节点/工具调用为 0）；偏离事件 **100%** 可追溯；重规划不超上限。
- **SC-006** 20 条真实领域描述中，≥80% 在 ≤2 次修复后生成通过校验的草稿；编造节点数为 **0**；每条不可实现步骤都有具体 `capability_gap`。
- **SC-007** 示例视频候选 IR 在留出视频上的 dry-run 通过率 ≥80%；**0** 个候选 IR 自动发布。
- **SC-008** 确定性节点同输入/版本/缓存重放一致率 **100%**；模型节点非确定性标注率 **100%**。
- **SC-009** 任意代码/HTTP/文件执行路径为 **0**；跨租户成功访问为 **0**；日志/报告密钥为 **0**。
- **SC-010** 用户可见字符串双语完备率 **100%**；缺翻发布数为 **0**。
- **SC-011** 同一 IR 的 `pipeline` / `workflow` / `agent` 三种物化语义哈希一致率 **100%**；`claim_ceiling` 越级拦截率 **100%**。
- **SC-012** 影子模式对 100% 对比运行记录差异；生产输出未被改变；差异可追溯到节点与证据。

---

## Assumptions

- 029 的 `PackManifestV2` / `pack_installations` 已实现；030 只加可选 `playbook_ref` / `agent_policy_ref`，不破坏现有 `kind` / `analysis_mode` / 6 个内置包映射。
- 015 的 `PackFlow` 设计（`docs/agentic-video-platform/skill-pack-studio.md`）作为 IR 起点；023 的图编辑/overrides 可复用。
- 6 个内置包先以不透明节点接入；不要求一次性把 P0–P6 拆成节点。
- 不新增视频理解能力；节点适配在 `capabilities/`，执行在 `agent/`，领域数据在 `scenario/packs/`（宪法 VII）。
- 无真实 GT 的场景只能停留在 `draft/shadow`，不得宣称 `assisted/auto`。
- 评测由 006/012/013/014/016/025 承接；本特性只补 SOP 级指标与 golden 等价。
- 边缘部署下测量层本地、语义层可缺席；缺席即 `unavailable`，不静默改用云端。
- 视频归纳只做内部作者化助手；对外发布必须人审 + shadow。

---

## Out of Scope

- 通用 SaaS 工作流（任意触发/HTTP/代码节点）。
- 编辑开放式 agent 调查的步骤；只读回放。
- 租户上传/执行任意 Python/脚本/容器。
- 租户自助上传示例视频归纳 Playbook（v1 仅内部作者化助手）。
- 人脸/车牌/步态识别、跨机位身份断言。
- 实时流分析与边缘调度（属 017）。
- 自动把候选 IR 发布到 `assisted/auto`。
- 重写 P0–P6 或新增视频理解模型。

---

## 与既有规格的关系

- **029**：本特性消费 `PackManifestV2`，新增可选 `playbook_ref` / `agent_policy_ref`；`kind=workflow|hybrid` 时引用 Playbook。
- **015**：本特性实现 015 的 IR/运行时/Studio 设计；015 的 FR-001–050 作为上位需求。
- **023**：复用 Recipe 图编辑/overrides 的交互；把编辑对象从 Recipe 泛化到 Playbook。
- **022/024/026/027/028**：agent 工具、场景策略、计划、开放探索作为 `agent` 面的执行基础；本特性加 Claim 上限与 trace 绑定。
- **006/012/013/014/016/025**：评测/GT/覆盖契约；本特性加 SOP lint 与 golden 等价。
- **008/013/014**：首批 `skill.*` 不透明节点。

---

## 待拍板（进入 `/speckit-clarify` 前）

1. ~~`playbook_ref` 现在加到 029 的 manifest（增量），还是等 029 契约 v3？~~ **已定：增量加到 `PackManifestV2`（可选字段），不改现有 `kind`。**
2. ~~029 的 `kind` 是否升级为 `faces`？~~ **已定：030 不升级 `kind`；`agent` 面用 `kind=hybrid` + `agent_policy_ref` 表达；`faces` 留作 029 v3。**
3. ~~示例视频归纳是否只做内部工具？是否允许客户自助？~~ **已定：仅内部作者化助手；v1 不客户自助。**
4. ~~首批 golden 三场景：`traffic` / `rail_intrusion` / `flow_stats`？~~ **已定：6 个全做，SC-001 覆盖 6 个包。**
5. ~~IR 与节点注册表的归属：`packs/`（数据）还是 `agent/`（运行时）？~~ **已定：`scenario/playbooks/`（IR 数据）+ `capabilities/nodes.py`（节点注册表）+ `agent/playbook/`（运行时）。**
