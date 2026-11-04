# Feature Specification: 统一扩展契约与能力目录

**Feature Branch**: `029-extension-contract`

**Created**: 2026-11-04

**Status**: Draft

**Revised**: 2026-11-04 · v2 — 依据 `/speckit-analyze` 首轮结论修订（C1/C2 为 CRITICAL，H1–H5 为 HIGH）。变更见文末「修订记录」。

**Input**: 产品化讨论结论——「通用平台」的通用性必须由**一份**扩展契约承载，而不是由场景包数量承载；能力目录与能力边界是制品软件的对外商品面。当前仓库存在三套并行扩展机制，且承载质量/成本的 schema 已建未填。

## 术语（本特性固定用词）

| 词 | 含义 |
|---|---|
| **制品 / artifact** | 一份可重复产出同一行为的东西（含 manifest + 规则数据 + 提示词引用 + 评测基线） |
| **pack（包）** | 统一的扩展单元；`kind` 区分执行口径与流程编排 |
| **execution pack（执行口径包）** | 决定"怎么分析一段视频"：采样、切片、事件类型、阈值 |
| **workflow pack（流程包）** | 决定"分析的步骤编排"：工具序列、确认点 |
| **extension（扩展）** | ③ 注册表中的算法/规则/报告片段/UI 组件，**不是** pack |
| **capability（能力）** | 平台可对外声明的商品单元，来自能力注册表 |

> 此前 ① 场景包 / ② 领域包 / ③ 扩展注册 三个叫法统一收敛为：`execution pack` / `workflow pack` / `extension`。

## 背景与问题

平台现有三套互不知晓的扩展机制，导致「新增一个行业」无法作为制品交付外部：

| # | 机制 | 位置 | 规模 | 状态 |
|---|---|---|---|---|
| ① | 执行口径包 | `src/panoptes/scenario/packs/` + `loader.py` | 6 个 Python `PACK` 模块 | 在用；新增必须改 `_BUILTIN` 常量 |
| ② | 流程包（011 FR-059） | `src/panoptes/packs/` | 2 个 manifest（`water_level` 仍 draft） | 停滞 |
| ③ | 扩展注册（算法/规则/报告片段/UI） | `src/panoptes/capabilities/extensions.py` | 表 + API + `pack_eval_required` 门禁 | 零条目 |

同时，能力层已具备商品化所需的结构但基本为空：

- `CapabilityQuality` 在 `status == "measured"` 时**强制**要求 benchmark / metric / value / sample_size（否则 raise），但注册表中能力几乎全为 `unknown`。
- `CapabilityConstraints`（`max_resolution` / `min_object_px` / `night` / `occlusion`）字段齐全，多数为空。
- `CapabilityCost(kind, unit, estimate, currency)` 已存在，但无对外目录视图，`estimate` 未与实际用量对账。
- 平台大量诚实边界（不得宣称实时告警、`pose` 不可用、夜间结论只能"疑似"、口径冲突须并列）只存在于代码注释、校验器与 `AGENTS.md`，**没有一个字进入对外材料**。

**本特性的目标**：让"通用"变成可验证的契约，让"能力"与"边界"变成可对外验收的商品面。**不新增任何视频理解能力**。

## User Scenarios & Testing *(mandatory)*

### User Story 1 - 用声明式包制品装入新行业，不改平台代码 (Priority: P1)

作为集成方/伙伴工程师，我要写一份声明式包制品（manifest + 规则数据 + 提示词引用 + 评测基线），通过安装路径装入平台后即可跑通一次分析，**不修改平台仓库任何源码**。

**Why this priority**：这是"通用平台"的物理证据。当前每个新行业都是一次代码分叉，等于把产品退回项目制；不解决它，后续所有复制性商务动作都不成立。

**Independent Test**：在干净工作区外新建一个目录，只写 manifest + 规则数据，通过安装入口装入后对一个样例视频跑通一次分析并产出双语结果；平台源码零改动。

**Acceptance Scenarios**：

1. **Given** 平台处于未改动的基线状态，**When** 提供一份合法 manifest 与规则数据并通过安装入口加载，**Then** 该包出现在包清单中，可被显式选择并跑通一次分析。
2. **Given** 同一份包制品，**When** 在另一台干净机器上安装同一版本，**Then** 加载结果与首次安装一致（包 id、版本、内容哈希一致）。
3. **Given** manifest 缺少必填字段、双语缺一、或引用平台不存在的能力，**When** 安装，**Then** 明确失败并给出字段级原因，不得降级为"用默认包继续跑"（FR-004）。
4. **Given** 包声明 `maturity=auto`，**When** 未提供评测基线，**Then** 安装被拒绝（FR-009）。
5. **Given** 外部包（非内置），**When** manifest 声明 `entrypoint`，**Then** 安装被拒绝——外部包只允许声明式内容，不引入 Python 入口（FR-004、H3）。

### User Story 2 - 三套机制收敛为一份契约，旧路径有明确迁移 (Priority: P1)

作为平台维护者，我要扩展机制只有**一份**权威契约与**一条**加载路径，另外两套进入显式 deprecated 状态并提供迁移说明，避免"新行业该按哪套接"无人能答。

**Why this priority**：契约不唯一，则版本锁定、回归矩阵、能力 SKU 都没有唯一挂载点；这是唯一"做错了后面全部白做"的决定。

**Independent Test**：遍历所有已安装包，加载均经由同一入口函数；调用旧接口返回带 `deprecated` 标记与替代说明的结构化响应。

**Acceptance Scenarios**：

1. **Given** 6 个内置包，**When** 全部经由新入口加载，**Then** 包清单中每个包的数据与迁移前逐字段等价（含事件类型、阈值、双语名称）。
2. **Given** 旧注册表常量仍被遗留代码引用，**When** 调用旧入口，**Then** 返回 `deprecated` 与替代入口，且不静默改变行为（FR-006）。
3. **Given** 同一 `pack_id` 同时存在于两处来源，**When** 加载，**Then** 明确失败并指出冲突来源，不按优先级静默择一（FR-005）。
4. **Given** 某包被软移除，**When** 租户配置仍引用它，**Then** 加载给出结构化警告并保留可用，直到显式硬清除（FR-012、FR-030）。

### User Story 3 - 客户版能力目录：能买什么、什么条件下不行 (Priority: P2)

作为产品/售前，我要一份对外的能力目录——每个能力的适用条件、时延、成本、质量基线、降级链；**未实测的能力必须显式标 `unknown` 并给原因**，不得留空、不得冒充 ready。

**Why this priority**：通用平台最自然的商品单元是能力而不是盒子。`CapabilityDescriptor` 已经是完整商品描述对象，缺的是填满与对外视图。

**Independent Test**：请求客户版目录接口，返回全部能力；`measured` 项携带 benchmark/metric/value/sample_size/version 五字段；`unknown` 项携带原因码；响应中不含密钥、路由内部评分与租户数据。

**Acceptance Scenarios**：

1. **Given** 任一能力声明 `status=measured`，**When** 输出客户版目录，**Then** 五要素齐全，否则该能力整体不得以 measured 出现在目录中（FR-015）。
2. **Given** 能力质量未实测，**When** 输出目录，**Then** 显示为 `unknown` 并附原因，不得显示为空值或 `ready`（FR-016）。
3. **Given** 目录包含成本与约束，**When** 客户阅读，**Then** 每一项均为双语，且成本单位、币种、时延口径明确可引用（FR-017）。
4. **Given** 某能力在边缘部署不可用，**When** 按 `deployment=edge` 请求目录，**Then** 该项标为不可用，并给出不可用原因与替代/降级候选（FR-018）。

### User Story 4 - 《能力边界与降级说明》可从代码约束生成并逐条溯源 (Priority: P2)

作为售前/法务，我要一份对外说明书，写明"什么条件下平台会说不知道"，且**每条条款都能追溯到宪法原则、校验器或验证记录**，避免手写宣传语与代码行为脱节。

**Why this priority**：制品软件必须写明边界；对该品类，主动声明边界是采购加分项，也是"可复核"品牌的物理载体。

**Independent Test**：运行生成器产出双语边界文档；每条款带来源引用；**文档正文逐字节稳定**（同输入两次运行哈希相同）；未溯源条款数为 0。

**Acceptance Scenarios**：

1. **Given** 存在宪法原则与 `AGENTS.md` 中的"不得宣称"条目，**When** 运行生成器，**Then** 每条约束产出至少一条条款，且条款带来源引用（FR-021、FR-022）。
2. **Given** 某条款无法溯源，**When** 生成，**Then** 该条款被拒绝输出并进入单独"未溯源"清单，不得混入正式文档（FR-022）。
3. **Given** 生成的文档，**When** 与 `CapabilityConstraints` 对照，**Then** 夜间/遮挡/最小目标/分辨率四类约束均有对应表述（FR-023）。
4. **Given** 文档为中英双语，**When** 切换语言，**Then** 条款集合完全一致（FR-024）。
5. **Given** 连续两次运行生成器，**When** 比对正文，**Then** 哈希相同；生成时间只出现在独立元数据文件中，不进入正文（FR-025、SC-007）。

### User Story 5 - 包安装门禁：版本兼容与评测基线 (Priority: P3)

作为运维，我要在安装期就知道"这个包能不能在当前平台版本上跑、有没有评测基线"，而不是等客户现场报错。

**Why this priority**：制品需要可升级性；版本不兼容必须在安装期失败，不能延迟到运行期。

**Independent Test**：构造三种包（兼容、要求更高平台版本、声明 auto 但无基线），安装结果分别为成功、明确拒绝（含所需版本）、明确拒绝（含缺失基线字段）。

**Acceptance Scenarios**：

1. **Given** 包声明 `requires_platform: ">=0.2.0"` 而平台为 `0.1.0`，**When** 安装，**Then** 拒绝并给出双方版本（FR-010）。
2. **Given** 包未声明平台版本要求，**When** 安装，**Then** 接受但记录"未声明兼容范围"的结构化警告（FR-010）。
3. **Given** 包内容哈希与已安装版本不同且版本号相同，**When** 安装，**Then** 拒绝覆盖并提示版本号需变更（FR-011）。
4. **Given** 包在当前场景不适配，**When** 请求执行，**Then** 返回 `capability_gap` 并附替代建议，且不消耗计划确认令牌（FR-029）。

### Edge Cases

- 包声明的工具缺少 `layer`（测量/语义）：安装失败（FR-027）。
- 包声明 `uses_free_signals=true` 但缺 `free_signal_stages`：安装失败（FR-028）。
- 包声明平台不具备的能力（如 `asr`），安装期失败而非运行期空结果。
- 外部包声明 `entrypoint`：拒绝安装（外部包只允许声明式内容）。
- 包的内置事件类型被租户 `apply_overrides` 指向已删除项：明确失败（沿用现有语义），不得静默忽略。
- 同一 `pack_id` 跨来源冲突；同一来源内重复注册：均明确失败。
- manifest 双语缺一：拒绝（宪法 IV），不得回退到另一语言填充。
- `maturity=auto` 但 `evaluation.baseline` 为空：拒绝（FR-009）。
- 能力 `status=measured` 但 `sample_size=0`：视为无效证据，拒绝进入目录（FR-015）。
- 平台在 `edge` 部署且包要求 `central` 能力：安装成功但目录标不可用，运行期不得静默改用云端。
- 客户版目录请求来自无权租户：与不存在同形 404（FR-019）。
- 包制品路径穿越（`../`）或绝对路径、符号链接逃逸：拒绝。
- 旧 YAML 包文件在新入口下仍须可用，否则给出明确迁移错误。
- 软移除后再次安装同 id：允许（视为重新安装）；硬清除后制品目录被删除，重装等于全新安装。

## Requirements *(mandatory)*

### Functional Requirements

**契约与加载（US1/US2）**

- **FR-001** 系统 MUST 定义唯一的声明式包契约（manifest + 规则数据 + 提示词引用 + 评测基线），并导出为 JSON Schema 制品。
- **FR-002** 系统 MUST 提供唯一加载入口；所有包（内置与外部）MUST 经由该入口加载。
- **FR-003** 系统 MUST 支持从仓库外目录安装包，且安装过程 MUST NOT 修改平台源码。
- **FR-004** 系统 MUST 在安装期校验：manifest 必填字段、双语完整性、被引用能力是否存在、路径合法性（禁止 `..`、绝对路径、符号链接逃逸）、以及**外部包不得声明 `entrypoint`**。
- **FR-005** 系统 MUST 拒绝同一 `pack_id` 的跨来源冲突，并在错误中列出冲突来源。
- **FR-006** 系统 MUST 为旧的两套机制返回结构化 `deprecated` 响应，包含替代入口与迁移说明，且 MUST NOT 静默改变行为。
- **FR-007** 系统 MUST 保持 6 个内置包的加载结果与迁移前逐字段等价。
- **FR-008** 系统 MUST 记录每个已安装包的内容哈希、版本、来源、成熟度与安装期警告，并可查询。
- **FR-009** 系统 MUST 在 `maturity=auto` 且缺失评测基线时拒绝安装。
- **FR-010** 系统 MUST 在包声明 `requires_platform` 与当前版本不兼容时拒绝安装并给出双方版本；未声明时接受但记结构化警告。
- **FR-011** 系统 MUST 在包内容哈希变化但版本号未变时拒绝覆盖安装。
- **FR-012** 系统 MUST 支持**软移除**：记录置 `deprecated=true`，包仍可被已引用它的租户加载，且每次加载给出结构化警告，直到执行硬清除。
- **FR-030** 系统 MUST 支持**硬清除**：删除包记录与制品目录，并使后续对它的引用明确失败（不得静默回退到默认包）。

**契约的宪法载体（原 C1 缺口）**

- **FR-027** 包声明的每个工具 MUST 标注 `layer: measurement | semantics`；缺失或不合法时安装 MUST 失败。该字段是宪法原则 III（判别式做测量、通用模型做语义）在扩展面的唯一载体。
- **FR-028** manifest MUST 声明 `uses_free_signals`；为 `true` 时 MUST 同时声明 `free_signal_stages`，否则安装失败。声明为 `false` 时安装 MUST 成功，但必须产出结构化警告 `free_signal_undeclared` 并计入覆盖度报表。该字段是宪法原则 II（免费信号先行）在扩展面的唯一载体。

**能力目录（US3）**

- **FR-013** 系统 MUST 提供客户版能力目录视图，包含 id、双语名、模态、任务、部署位置、成本、时延、质量、约束、降级链、许可。
- **FR-014** 客户版目录 MUST NOT 输出密钥、内部路由评分、权重路径、其他租户数据。
- **FR-015** 质量 `measured` 的能力 MUST 同时具备 benchmark / metric / value / sample_size / version；缺任一项则该能力 MUST NOT 以 measured 出现在目录中。
- **FR-016** 质量未实测的能力 MUST 显示 `unknown` 并附原因码，MUST NOT 显示为空值或 `ready`。
- **FR-017** 目录项 MUST 双语；成本 MUST 带单位与币种；时延 MUST 标明 p50/p95 口径。
- **FR-018** 目录 MUST 支持按 `deployment`（central/edge）过滤；不适用项 MUST 标为不可用，并 MUST 同时给出**不可用原因**与**替代或降级候选**（两者均须可被程序读取）。
- **FR-019** 目录访问 MUST 走既有租户隔离与鉴权；越权与不存在 MUST 同形 404。
- **FR-020** 系统 MUST 提供覆盖度自检，输出结构化结果（全部能力的质量状态计数、原因分布、免费信号声明缺失计数），且 MUST 可在无界面环境下由运维获取。

**边界说明书（US4）**

- **FR-021** 系统 MUST 提供生成器，从宪法原则、校验器约束与"不得宣称"条目生成双语《能力边界与降级说明》。
- **FR-022** 每条款 MUST 携带来源引用；无法溯源的条款 MUST 被拒绝输出并进入独立清单。
- **FR-023** 生成结果 MUST 覆盖夜间/遮挡/最小目标/分辨率四类 `CapabilityConstraints`。
- **FR-024** 生成结果 MUST 中英双语，且两语言条款集合一致。
- **FR-025** 生成器 MUST 幂等：**文档正文**不含时间戳等易变字段，同输入两次运行的正文哈希相同；生成时间只写入独立元数据文件。

**门禁与回归（US5）**

- **FR-026** 系统 MUST 保持既有 `tests/unit`、`tests/integration`、`tests/contract` 全绿；MUST 新增契约测试覆盖 FR-001/004/005/009/010/011/014/019/027/028。
- **FR-029** 包在当前场景不适配时，系统 MUST 返回既有 `capability_gap` 结构（含双语说明与替代建议），且 MUST NOT 消耗计划确认令牌。该条落实宪法原则 IX（不以内部档位拒绝用户）。

### Key Entities

- **PackManifest**：包的唯一声明（id、双语名/描述、版本、成熟度、`requires_platform`、所需能力、工具及其 `layer`、事件类型、阈值、提示词引用、`uses_free_signals` 与阶段、评测基线、来源、内容哈希；`entrypoint` 仅内置包可声明）。
- **PackRegistration**：已安装记录（id、版本、哈希、来源、成熟度、安装期警告、`deprecated` 标记、安装时间）。
- **CapabilityCatalogEntry**：能力的对外视图（由 `CapabilityDescriptor` 白名单投影，含 `unknown_reason` / `unavailable_reason` / `alternatives`）。
- **BoundaryClause**：一条边界条款（id、双语正文、来源引用、约束类别）。

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001** 新增一个行业包并跑通一次分析，平台源码改动行数为 **0**。
- **SC-002** 6 个内置包经新入口加载后的**可观测数据字段**（事件类型、阈值、测量口径、双语名称、采样参数）与迁移前**逐字段等价率 100%**；v2 新增的契约字段（`uses_free_signals`、`tools[].layer` 等）不计入该等价口径。
- **SC-003** 在 `deployment=central` 的全量视图下，`measured` 项具备五要素的比例 **100%**，`unknown` 项带原因码的比例 **100%**，两项合计覆盖全部注册能力。
- **SC-004** 边界说明书条款的**可溯源率 100%**（无来源条款为 0）；双语条款集合差异为 **0**。
- **SC-005** 包解析调用点唯一：代码库中**绕过唯一入口直接解析包**的调用点为 **0**；以显式白名单断言，白名单仅允许 `packs.loader` 的 `install/load/purge` 解析包。
- **SC-006** 非法包（缺双语/缺基线/缺工具 layer/缺免费信号声明阶段/版本不兼容/哈希冲突/路径穿越/外部包带 entrypoint）安装拒绝率 **100%**，且每条拒绝含字段级原因。
- **SC-007** 生成器幂等：连续两次运行产出的**文档正文**哈希相同（时间戳等易变字段不入正文）。
- **SC-008** 边界说明书覆盖 `CapabilityConstraints` 四类约束，覆盖率 **100%**。
- **SC-009** 包不适配时返回 `capability_gap` 的比例 **100%**，且确认令牌消耗次数为 **0**。

## Assumptions

- 不新增视频理解能力，不改动引擎 P0–P6 行为；本特性只动加载、目录与文档生成三处。
- 不引入动态执行用户提交代码：`extensions.py` 的既有安全边界（"可注册 ≠ 可执行任意代码"）继续成立。
- **外部包只声明式**：`entrypoint`（`panoptes.*` 点分路径）仅内置包可用；外部包通过 manifest + 规则数据表达行为，其 Python 扩展仍须部署方安装进镜像——这条同时保证 SC-001（平台源码零改动）与安全边界不冲突。
- 沿用现有 pydantic v2 + YAML 依赖，不引入新第三方库。
- 能力目录的"成本"仅表达估算口径，实际对账属后续特性，不在本特性范围。
- 定价与 SKU 属商业决策，不在本特性范围；本特性只提供可被定价引用的能力面。
- 6 个内置包继续以 Python 模块提供实现，但**对外声明与加载**统一走新契约；"声明式"指包的声明与规则数据，不强制要求规则全部数据化。

## 修订记录

| 版本 | 变更 | 依据 |
|---|---|---|
| v1 | 初稿（26 FR / 8 SC） | — |
| v2 | 新增 FR-027/028/029/030；拆分软移除与硬清除；FR-004 增外部包 `entrypoint` 约束；FR-018 增不可用原因与替代候选；FR-020 明确结构化输出；FR-025/SC-007 幂等限定为正文；SC-003 限定 central 全量视图；SC-005 改为可断言的调用点口径；新增 SC-009；新增术语表 | `/speckit-analyze` 首轮：C1（原则 II/III 未进 spec）、C2（SC-007 与 schema 必需字段矛盾）、H1–H5 |
