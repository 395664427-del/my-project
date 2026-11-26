# 数据模型 · 030 场景 Playbook（SOP 执行层）

**Feature**: `030-scenario-playbook` · **Date**: 2026-11-04 · **范围**: 后端数据面（IR / V21 迁移 / 状态机 / trace / 门禁）

> **本文件的状态**：**设计**，不是实现记录。
> 事实基线（2026-11-04 逐文件核对）：IR 与节点注册表已有代码；`playbook_versions` 等表**尚不存在**；
> HTTP 层 `/api/playbooks/*` **全部未实现**。任何标 `计划` 的行，当前仓库里都没有对应代码。

---

## 0. 阅读约定

### 0.1 状态标记

| 标记 | 含义 | 验证方式 |
|---|---|---|
| `已实现` | 该字段/函数在当前仓库可执行代码里存在 | 按「代码位置」列的符号可直接跳转 |
| `计划` | 本 plan 新增，**当前不存在** | 落地后需回填 tasks.md 与契约测试 |
| `规范差异` | spec/plan 写了，代码没有；且本设计**决定不改** | 差异原因写在行内 |

### 0.2 代码位置写法

`模块::符号` 表示 `src/panoptes/` 下的相对模块。例如 `scenario/playbooks/schema.py::PackFlow`
指 [schema.py](../../src/panoptes/scenario/playbooks/schema.py) 的 `PackFlow` 类。

### 0.3 分层（不可反向依赖，FR-045）

```
scenario/packs/            领域词汇 / 阈值 / 提示词（既有）
scenario/playbooks/        IR 数据 + 6 份内置 YAML      ← 只依赖 pydantic / 标准库
capabilities/nodes.py      节点注册表（描述符）          ← 不得 import agent/
agent/playbook/            校验 / 编译 / 执行 / trace    ← 可 import 上面两层
packs/contract.py          029 包契约（+ 计划中的 playbook_ref）
platform/                  鉴权 / 迁移 / HTTP / 审计
```

---

### 0.4 与 `plan.md` 的对齐（2026-11-04 13:00 修订后）

`plan.md` / `tasks.md` 在本文件写作期间被 Lead 扩写（新增 §10 API 摘要、§11 数据模型摘要、
§12 Harness 协议摘要、T061–T097）。本文件已按下列口径对齐，**其余细节仍以本文件为准**
（plan §11 自己写明「完整 DDL/索引/状态机见 data-model.md」）：

| 口径 | plan.md | 本文件 | 结论 |
|---|---|---|---|
| 端点数 | 30（含 `POST /api/playbooks`） | `contracts/playbook-api.md` 30 | 一致 |
| V21 表 | 8 张 + `recipe_runs` 7 列 | §4.1 同 | 一致 |
| `playbook_versions` 唯一键 | `(tenant_id, flow_id, version)` | 同 | 一致（plan 已补租户维度，C-09 已消解） |
| 作业阶段 | `read_ir → generate_patch → validate → dry_run → diff → proposed_version` | §5.6 / §4.2.3 同 | 一致（作业 `stage` + `steps_json`） |
| 高风险确认 | `confirm_high_risk=true` + 审计 | §7.8 以布尔确认为主，逐路径 token 为可选加强 | 见 §4.2.9 映射 |
| 运行/节点/评测状态词 | 见 plan §11 | §5.4/§5.5/§5.7 | 两处拼写差异见 §9 C-20/C-21 |
| 错误信封 | 摘要写成扁平 `{code, …}` | 按实现写嵌套 `{"error":{…}}` | 见 §9 C-22 |

---

## 1. IR 聚合关系

`PackFlow` 是**唯一语义源**；其余聚合都是它的子结构或运行时投影。

```
PackFlow (flow_id, version, pack_id, claim_ceiling)
├── applicable_scenes : SceneSpec（场景 + 不适用条件 + 示例问法）
├── inputs[]          : IOSpec
├── outputs[]         : IOSpec
├── evidence_contract : EvidenceContract（Claim 的证据门槛）
├── budgets           : Budget（流程级硬上限）
├── nodes[]           : PlaybookNode
│   ├── inputs{}      : port → "$input.<name>" | "$<node>.<port>"
│   ├── on_failure    : FailurePolicy
│   ├── model         : ModelPolicy → ContextPolicy
│   └── rationale / acceptance : LocalizedText
├── monitoring        : Monitoring（进度/覆盖/冲突/停止）
└── provenance        : Provenance（来源/置信度/GT/已知局限）

运行时投影（不进 IR，不进语义哈希）：
  ExecutionPlan（编译产物）          agent/playbook/compile.py
  RunTrace / NodeResult（执行记录）  agent/playbook/execute.py
  PlaybookVersion（版本元数据）      V21 表（计划）
```

**边从哪里来**：IR 没有 `edges` 字段，DAG 由 `PlaybookNode.needs` 派生
（`schema.py::validate_dag` / `compile.py::compile_flow` 的分层）。
spec §Key Entities 与 plan.md 都写了 `edges`，但代码里**没有**这个字段——见 §9 冲突 C-05。
本设计**不新增** `edges`：派生边不会与 `needs` 不一致，且有环检测兜底。

---

## 2. IR 聚合字段表

### 2.1 `PackFlow`（IR 根）

代码：[schema.py](../../src/panoptes/scenario/playbooks/schema.py) `::PackFlow`（第 156–209 行）

| 字段 | 类型 | 必填/默认 | 约束 | 状态 | 代码位置 |
|---|---|---|---|---|---|
| `schema_version` | `Literal["packflow@1"]` | 默认 `packflow@1` | 固定值，不认识即拒绝 | 已实现 | `schema.py::PackFlow.schema_version` |
| `flow_id` | `str` | 必填 | `^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$`（如 `traffic.collision`） | 已实现 | 同上 |
| `version` | `str` | 必填 | `^\d+\.\d+\.\d+$` | 已实现 | 同上 |
| `pack_id` | `str` | 必填 | `^[a-z][a-z0-9_]{2,31}$`，与文件名/包目录一致 | 已实现 | `schema.py::PackFlow.pack_id`；`loader.py::load_builtin` 校验一致性 |
| `display_name` | `LocalizedText` | 必填 | zh/en 均 `min_length=1` | 已实现 | `schema.py::PackFlow.display_name` |
| `description` | `LocalizedText` | 必填 | 同上 | 已实现 | 同上 |
| `applicable_scenes` | `SceneSpec` | 必填 | 见 §2.4 | 已实现 | `schema.py::PackFlow.applicable_scenes` |
| `inputs` | `list[IOSpec]` | 必填，`min_length=1` | 名称唯一（validator 检查） | 已实现 | `schema.py::PackFlow.inputs` + `_check` |
| `outputs` | `list[IOSpec]` | 必填，`min_length=1` | 名称唯一 | 已实现 | `schema.py::PackFlow.outputs` + `_check` |
| `evidence_contract` | `EvidenceContract` | 必填 | 见 §2.5 | 已实现 | `schema.py::PackFlow.evidence_contract` |
| `budgets` | `Budget` | 必填 | 见 §2.6 | 已实现 | `schema.py::PackFlow.budgets` |
| `claim_ceiling` | `confirmed\|suspected\|observation` | 默认 `suspected` | `confirmed` 时强制三条交叉校验（见 §2.1.1） | 已实现 | `schema.py::PackFlow.claim_ceiling` |
| `nodes` | `list[PlaybookNode]` | 必填，`min_length=1` | id 唯一、`needs` 存在、无环、无自依赖 | 已实现 | `schema.py::PackFlow.nodes`、`schema.py::validate_dag` |
| `monitoring` | `Monitoring` | 默认空对象 | 见 §2.7 | 已实现 | `schema.py::PackFlow.monitoring` |
| `provenance` | `Provenance` | 默认空对象 | 见 §2.10 | 已实现 | `schema.py::PackFlow.provenance` |
| `model_policy` | `ModelPolicy` | 无 | **flow 级默认模型策略**；节点未声明时继承 | 计划 | FR-009 要求 flow 级声明；当前只有 `PlaybookNode.model` |
| `edges` | `list[Edge]` | 无 | 不新增（由 `needs` 派生） | 规范差异 | 见 §0 与 §9 C-05 |
| `ui` | `dict` | 无 | 画布坐标；只影响 `layout_hash`，不影响 `semantic_hash` | 计划 | 015 §12.1 `ui_json`；对偶到 `playbook_versions.ui_json` |
| `faces` | `list[str]` | 无 | `pipeline\|workflow\|agent`；本 plan 用 029 `kind` + `agent_policy_ref` 表达 | 规范差异 | spec「待拍板 2」已定不升级 `kind` |
| `status` / `maturity` | — | — | **不进 IR**：属于版本元数据，写 `playbook_versions` | 计划 | 保证 `semantic_hash` 只由语义字段决定 |

**`PackFlow` 方法**

| 成员 | 行为 | 状态 |
|---|---|---|
| `semantic_hash()` | `sha256(canonical_json(model_dump))`：`sort_keys=True`、`ensure_ascii=False`、紧凑分隔符 | 已实现（`schema.py::PackFlow.semantic_hash`） |
| `node(node_id)` | 按 id 取节点，缺失返回 `None` | 已实现 |
| `validate_dag(flow)` | 返回拓扑序；重复/缺失依赖/环抛 `ValueError` | 已实现（`schema.py::validate_dag`） |
| `topological_order(flow)` | 拓扑序的节点对象列表 | 已实现 |
| `layout_hash()` | 只对 `ui` 计算哈希 | 计划（当前无 `ui` 字段） |

#### 2.1.1 `claim_ceiling=confirmed` 的 schema 层强制（已实现）

`PackFlow._check` 在**构造时**就拒绝下列三件事（`schema.py` 第 187–193 行）：

1. `evidence_contract.fine_coverage_for_confirmed == False`；
2. `"measurement"` 不在 `evidence_contract.required_evidence` 里；
3. `nodes` 里没有任何 `layer == "measurement"` 的节点。

运行时另有一道：`execute.py` 在 `claim.emit` 节点上拒绝 `status=confirmed` 的 Claim
（`execute.py::execute_flow`，抛 `ClaimCeilingExceeded`）。两条都在，SC-011 的拦截率才成立。

---

### 2.2 `PlaybookNode`（一步 SOP）

代码：`schema.py::PlaybookNode`（第 112–135 行）

| 字段 | 类型 | 必填/默认 | 约束 | 状态 | 代码位置 |
|---|---|---|---|---|---|
| `id` | `str` | 必填 | `^[a-z][a-z0-9_]*$`；全局唯一 | 已实现 | `schema.py::PlaybookNode.id` |
| `type` | `str` | 必填 | `group.name` 形式（`^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$`），必须命中注册表 | 已实现 | 同上；校验在 `validate.py::validate_flow`（`node_type_unknown`） |
| `operator` | `tool\|model\|agent\|human` | 默认 `tool` | 决定 lint 的 `_model_like` | 已实现 | `schema.py::PlaybookNode.operator` |
| `layer` | `free\|measurement\|semantics` | 默认 `measurement` | 宪法 III 的载体；`confirmed` 路径必需 `measurement` | 已实现 | `schema.py::PlaybookNode.layer` |
| `inputs` | `dict[str, str]` | 默认 `{}` | 值必须是 `$input.<name>` 或 `$<node>.<port>` | 已实现 | `schema.py`；解析在 `validate.py::_binding_source`、`execute.py::_resolve` |
| `params` | `dict[str, Any]` | 默认 `{}` | 任意 JSON（须可 canonical 哈希） | 已实现 | `schema.py::PlaybookNode.params` |
| `needs` | `list[str]` | 默认 `[]` | 必须指向存在的节点；不能含自身 | 已实现 | `schema.py::PlaybookNode.needs` + `_no_self_dependency` |
| `rationale` | `LocalizedText \| None` | `None` | `needs` 非空时 lint **error** | 已实现 | `schema.py::PlaybookNode.rationale`；`lint.py::sop_lint`（`rationale_missing`） |
| `order` | `hard\|soft` | 默认 `hard` | `soft` 表示可换序（重规划白名单） | 已实现 | `schema.py::PlaybookNode.order` |
| `acceptance` | `LocalizedText \| None` | `None` | 终端节点（`claim.emit`/`report.compose`）缺失即 lint error | 已实现 | `schema.py`；`lint.py::_terminal_node` |
| `on_failure` | `FailurePolicy \| None` | `None` | 模型/agent 节点缺失即 lint error | 已实现 | `schema.py`；`lint.py::_model_like` |
| `checkpoint` | `bool` | 默认 `false` | 人工确认点；执行器当前**不中断** | 已实现（字段）/ 计划（语义） | `schema.py::PlaybookNode.checkpoint`；`execute.py` 未消费 |
| `when` | `str \| None` | `None` | 条件名；未声明时**默认放行**（有意，见 `_when_enabled` 注释） | 已实现 | `execute.py::_when_enabled` |
| `model` | `ModelPolicy` | 默认空策略 | 见 §2.8 | 已实现 | `schema.py::PlaybookNode.model` |
| `monitoring` | `list[str]` | 默认 `[]` | 节点级监控信号名 | 已实现 | `schema.py::PlaybookNode.monitoring` |
| `label` | `LocalizedText \| None` | `None` | 人类可读标题；harness `rename` 的落点 | 计划 | 023 的 `rename` 写 `params.label_zh`；IR 需要一等字段 |
| `budgets` | `Budget \| None` | `None` | 节点级预算（FR-019） | 计划 | 当前节点级只有 `model.max_calls/max_frames` |
| `subflow_ref` | `str` | `""` | 子流程引用，`≤3` 层（plan §Scale） | 计划 | FR-017 子流程 |

**已实现的节点级 lint（`lint.py::sop_lint`，7 条）**

| code | severity | 触发 |
|---|---|---|
| `scene_negatives_missing` | warning | `applicable_scenes.negatives` 为空 |
| `scene_examples_missing` | warning | `example_questions` 为空 |
| `rationale_missing` | **error** | 有 `needs` 无 `rationale` |
| `acceptance_missing` | **error** | 终端节点无 `acceptance` |
| `failure_policy_missing` | **error** | 模型节点无 `on_failure` |
| `failure_fallback_missing` | **error** | `action` 非 `stop/ask_user` 且 `fallback` 为空 |
| `failure_report_missing` | **error** | `on_failure.report_to` 为空 |
| `confirmed_fine_coverage_missing` | **error** | `confirmed` 但 `fine_coverage_for_confirmed=False` |
| `confirmed_coverage_too_low` | **error** | `confirmed` 但 `min_coverage ∉ {fine, full}` |
| `monitoring_missing` | **error** | `monitoring.progress` 与 `coverage` 都为空 |
| `stop_conditions_missing` | warning | `stop_conditions` 为空 |
| `provenance_unknown` | warning | `provenance.confidence == unknown` |

> 注：上表 12 行，其中 8 条 error；`lint.py` 文档串写「7 条」是旧口径，**以代码为准**。

---

### 2.3 `IOSpec`（流程输入/输出）

代码：`schema.py::IOSpec`（第 34–40 行）

| 字段 | 类型 | 必填/默认 | 约束 | 状态 |
|---|---|---|---|---|
| `name` | `str` | 必填 | `^[a-z][a-z0-9_]*$`；同一 `inputs`/`outputs` 内唯一 | 已实现 |
| `type` | `str` | 必填 | 端口类型名（`VideoRef` / `EventSet` / `ClaimSet` / `Report` / `Coverage` / `Any`…） | 已实现 |
| `required` | `bool` | 默认 `true` | 提交运行时缺必填输入 → 422 | 已实现 |
| `default` | `Any` | `None` | 非必填时的默认值 | 已实现（字段）/ 计划（执行器消费） |

端口类型来自节点描述符（`capabilities/nodes.py::PortSpec.type`）；绑定类型不兼容由
`validate.py::_check_bindings` 报 `port_type_mismatch`（`Any` 双向放行）。

---

### 2.4 `SceneSpec`（场景 = 阶段 × 可判读触发）

代码：`schema.py::SceneSpec`（第 43–52 行）

| 字段 | 类型 | 必填/默认 | 约束 | 状态 |
|---|---|---|---|---|
| `scene_types` | `list[str]` | 必填，`min_length=1` | 领域场景标签（`road_traffic` / `rail_transit` / `indoor`…） | 已实现 |
| `camera_modes` | `list[str]` | 默认 `[]` | `fixed` / `handheld` / `ptz`… | 已实现 |
| `day_night` | `list[Literal["day","night","any"]]` | 默认 `["any"]` | 枚举 | 已实现 |
| `negatives` | `list[LocalizedText]` | 默认 `[]` | 不适用条件；为空 → lint warning | 已实现 |
| `example_questions` | `list[LocalizedText]` | 默认 `[]` | 技能匹配用问法；为空 → lint warning | 已实现 |
| `triggers` | `list[TriggerSpec]` | 默认 `[]` | 「阶段 × 可判读谓词」，如 `person_track in rail_band >= 1.0s` | 计划 |

**`TriggerSpec`（计划）**：`{stage: str, predicate: str, window_s: float, label: LocalizedText}`，
`predicate` 走白名单语法（节点注册表里的信号名 + 比较符 + 常量），**不求值任意表达式**。
FR-003 要求「MUST 写成阶段 × 可判读触发谓词」，当前 `SceneSpec` 只有标签，属实现缺口（§9 C-06）。

---

### 2.5 `EvidenceContract`（终端 Claim 的证据门槛）

代码：`schema.py::EvidenceContract`（第 55–66 行）

| 字段 | 类型 | 必填/默认 | 约束 | 状态 |
|---|---|---|---|---|
| `claim_kinds` | `list[str]` | 必填，`min_length=1` | 允许产出的结论类型（`collision` / `intrusion`…） | 已实现 |
| `required_evidence` | `list[Literal["frame","measurement","model_quote","coverage"]]` | 必填，`min_length=1` | `confirmed` 时 `measurement` 必须在列 | 已实现 |
| `min_coverage` | `none\|index_only\|fine\|full` | 默认 `index_only` | `confirmed` 时必须是 `fine`/`full`（lint） | 已实现 |
| `fine_coverage_for_confirmed` | `bool` | 默认 `true` | `confirmed` 时为 `false` → schema 直接拒绝 | 已实现 |
| `negative_findings` | `required\|optional\|none` | 默认 `required` | 否定结论的负发现要求；**当前只有枚举，未在运行时强制** | 已实现（字段）/ 计划（运行时） |

---

### 2.6 `Budget`（预算硬上限）

代码：`schema.py::Budget`（第 69–75 行）

| 字段 | 类型 | 约束 | 状态 |
|---|---|---|---|
| `max_cost_usd` | `float` | `ge=0.0` | 已实现 |
| `max_wall_s` | `float` | `ge=1.0` | 已实现 |
| `max_frames` | `int` | `ge=1` | 已实现 |
| `max_calls` | `int` | `ge=1` | 已实现 |

编译产物把它展开成 `ExecutionPlan.budgets`（`compile.py::ExecutionPlan.as_dict`）。
**当前执行器不读预算**——预算强制是计划项（`execute.py` 里没有 cost 累加/中断逻辑）。

---

### 2.7 `Monitoring`（监控声明）

代码：`schema.py::Monitoring`（第 138–144 行）

| 字段 | 类型 | 必填/默认 | 状态 |
|---|---|---|---|
| `progress` | `list[str]` | `[]` | 已实现 |
| `coverage` | `list[str]` | `[]` | 已实现 |
| `conflicts` | `list[str]` | `[]` | 已实现 |
| `stop_conditions` | `list[str]` | `[]` | 已实现 |

信号名是**开放词表**（`node.started` / `duration_ratio` / `fine_ratio` / `budget_exceeded`…），
执行器与 trace 只消费其中已实现的子集；未实现的名字必须原样透传、不得静默丢弃。

---

### 2.8 `ModelPolicy` / `ContextPolicy`

代码：`schema.py::ModelPolicy`（第 89–97 行）、`schema.py::ContextPolicy`（第 78–86 行）

| 字段（`ModelPolicy`） | 类型 | 必填/默认 | 约束 | 状态 |
|---|---|---|---|---|
| `tier` | `none\|fast\|strong` | 默认 `none` | `fast`/`strong` 需要 `deterministic=False`（计划：schema 交叉校验） | 已实现（字段）/ 计划（校验） |
| `deterministic` | `bool` | 默认 `true` | `true` 才允许内容缓存 | 已实现 |
| `context` | `ContextPolicy` | 默认 | 见下表 | 已实现 |
| `tool_allowlist` | `list[str]` | 默认 `[]` | agent 面工具白名单（FR-009/024） | 已实现（字段）/ 计划（运行时强制） |
| `max_calls` | `int` | 默认 `1`，`0..12` | 节点级调用上限 | 已实现（字段）/ 计划（强制） |
| `max_frames` | `int` | 默认 `12`，`0..64` | 节点级帧上限 | 已实现（字段）/ 计划（强制） |
| `model_name` / `prompt_version` / `seed` | `str` / `str` / `int` | — | FR-021 要求记录模型/提示词版本/seed | 计划 |

| 字段（`ContextPolicy`） | 类型 | 必填/默认 | 约束 | 状态 |
|---|---|---|---|---|
| `frames` | `int` | `12` | `0..64` | 已实现 |
| `metadata` | `bool` | `true` | 是否注入视频元数据 | 已实现 |
| `memory` | `bool` | `false` | 是否注入同视频摘要/负记忆 | 已实现 |
| `retrieval_top_k` | `int` | `0` | `0..20` | 已实现 |

---

### 2.9 `FailurePolicy`（失败处置）

代码：`schema.py::FailurePolicy`（第 100–109 行）

| 字段 | 类型 | 必填/默认 | 约束 | 状态 |
|---|---|---|---|---|
| `action` | `retry\|degrade\|stop\|ask_user\|replan` | 必填 | `degrade` → 节点 `degraded`；其余非 `retry` → `failed` | 已实现 |
| `max_retries` | `int` | `0`，`0..3` | `retry` 时有效（执行器当前不重试） | 已实现（字段）/ 计划（重试） |
| `fallback` | `str` | `""` | 非 `stop/ask_user` 时必填（lint error） | 已实现 |
| `report_to` | `str` | `""` | **必填**（lint error）；落到报告段落/节点 id | 已实现 |
| `label` | `LocalizedText \| None` | `None` | 双语展示名 | 已实现 |
| `condition` | `str` | `""` | FR-007 的 `condition → action`；当前只有 `action` | 计划 |

**已实现的失败三态映射**（`execute.py::_failure_status` + `execute_flow` 的异常分支）：

| 现场 | `action` | 节点状态 | trace 记录 |
|---|---|---|---|
| handler 缺失 | `degrade` | `degraded` | `error=handler_missing` + `degradations[]` |
| handler 缺失 | 其它 | `failed` | `error=handler_missing`；`stop` 则后续全 `skipped` |
| handler 抛异常 | `degrade` | `degraded` | `error=handler_error:<Type>:<msg>` |
| handler 抛异常 | 其它 | `failed` | 同上 |
| `claim.emit` 越级 | — | `failed` | `error=claim_ceiling_exceeded:…`，强制 `stop` |
| 上游失败后 | — | `skipped` | `error=stopped_by_previous_failure` |
| `when` 为假 | — | `skipped` | `error=when_false:<name>` |

---

### 2.10 `Provenance`（出处）

代码：`schema.py::Provenance`（第 147–153 行）

| 字段 | 类型 | 必填/默认 | 状态 |
|---|---|---|---|
| `source` | `str` | `""`（如 `builtin` / `tenant` / `synthesized`） | 已实现 |
| `confidence` | `high\|medium\|low\|unknown` | 默认 `unknown`；`unknown` → lint warning | 已实现 |
| `gt_ref` | `str` | `""` | 已实现 |
| `known_limits` | `list[LocalizedText]` | `[]` | 已实现 |
| `author` | `str` | — | 计划：改由 `playbook_versions.created_by` 承载，IR 不重复 |

---

### 2.11 `NodeDescriptor` / `PortSpec`（节点注册表）

代码：[nodes.py](../../src/panoptes/capabilities/nodes.py) `::NodeDescriptor`（第 45–61 行）

| 字段 | 类型 | 必填/默认 | 约束 | 状态 |
|---|---|---|---|---|
| `type` | `str` | 必填 | `^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$`（如 `skill.traffic`） | 已实现 |
| `version` | `str` | 默认 `1.0.0` | 语义版本；同 type 不同 version 不允许静默覆盖 | 已实现 |
| `display_name` | `LocalizedText` | 必填 | zh/en | 已实现 |
| `description` | `LocalizedText \| None` | `None` | — | 已实现 |
| `group` | `str` | 必填 | `input` / `free_signal` / `perception` / `measurement` / `skill` / `evidence` / `output` / `human` / `agent` | 已实现 |
| `inputs` | `dict[str, PortSpec]` | `{}` | 键 = 端口名 | 已实现 |
| `outputs` | `dict[str, PortSpec]` | `{}` | 同上 | 已实现 |
| `params_schema` | `dict` | `{}` | JSON Schema；当前注册项多数为空 | 已实现（字段）/ 计划（补全） |
| `cost_tier` | `zero\|compute\|token` | 默认 `zero` | dry-run 估成本用 | 已实现 |
| `l_tier` | `L0\|L1\|L2\|L3a\|L4` | 默认 `L0` | 宪法 II/III 的分层标记 | 已实现 |
| `deterministic` | `bool` | 默认 `true` | 决定能否内容缓存 | 已实现 |
| `failure_semantics` | `list[FailureSemantics]` | `[]` | `unavailable\|not_found\|invalid_input\|timeout\|budget_exceeded\|parse_error\|cancelled` | 已实现 |
| `evidence_behavior` | `none\|emits_measurement\|emits_evidence\|emits_claim` | 默认 `none` | 校验「终端节点必须发 Claim」的依据 | 已实现（字段）/ 计划（校验） |
| `health` | `ready\|degraded\|unavailable\|unknown` | 默认 `unknown` | **进程内内存态**，重启即回 `unknown` | 已实现 |
| `default_layer` / `allowed_layers` | `list[NodeLayer]` | — | 校验 `node.layer` 与节点语义一致（宪法 III） | 计划 |

**`PortSpec`**：`{type: str, required: bool = true, description: str = ""}`（第 37–42 行，已实现）。

**已注册节点（`register_builtin_nodes`，共 16 个）**

| type | group | cost | L 档 | deterministic | 失败语义 |
|---|---|---|---|---|---|
| `video.input` | input | zero | L0 | ✓ | — |
| `time.scope` | input | zero | L0 | ✓ | — |
| `l0.motion` | free_signal | zero | L0 | ✓ | — |
| `detect.objects` | perception | compute | L1 | ✓ | unavailable/timeout/budget_exceeded |
| `measure.gap` | measurement | zero | L4 | ✓ | invalid_input |
| `agent.inspect_window` | agent | token | L2 | ✗ | unavailable/timeout/budget_exceeded/parse_error |
| `skill.traffic` | skill | compute | L1 | ✓ | unavailable/timeout/budget_exceeded |
| `skill.road_debris` | skill | compute | L1 | ✓ | 同上 |
| `skill.wrong_way` | skill | compute | L1 | ✓ | 同上 |
| `skill.flow_stats` | skill | compute | L1 | ✓ | 同上 |
| `skill.zone_intrusion` | skill | compute | L1 | ✓ | 同上 |
| `skill.rail_intrusion` | skill | compute | L1 | ✓ | 同上 |
| `evidence.bind` | evidence | zero | L0 | ✓ | invalid_input |
| `claim.emit` | output | zero | L0 | ✓ | invalid_input |
| `report.compose` | output | zero | L0 | ✓ | invalid_input/budget_exceeded |
| `human.confirm` | human | zero | L0 | ✓ | timeout/cancelled |

> **`health` 的真实性**：除少数硬编码 `ready`（`video.input` / `time.scope` / `l0.motion` /
> `measure.gap` / `evidence.bind` / `claim.emit` / `report.compose` / `human.confirm`）外，
> 其余为 `unknown`。`skill.*` 的 handler 尚未注册（`node_adapters._HANDLERS` 为空），
> 执行时如实得到 `handler_missing`。**不得**把 `health=unknown` 说成「可用」。

---

### 2.12 校验输出：`Issue` / `LocalizedText`

代码：`agent/playbook/errors.py::Issue`（第 11–30 行）、`schema.py::LocalizedText`

| 字段 | 类型 | 说明 | 状态 |
|---|---|---|---|
| `code` | `str` | 机器码（见 §2.2 表 + `validate.py`） | 已实现 |
| `severity` | `error\|warning` | 只有 `error` 阻止发布 | 已实现 |
| `zh` / `en` | `str` | 双语，必须都非空 | 已实现 |
| `node_id` | `str` | 定位到节点（可为空） | 已实现 |
| `port` | `str` | 定位到端口（可为空） | 已实现 |
| `fix_hint` | `str` | 修复建议（可为空） | 已实现 |

`validate.py` 的错误码全集（已实现）：

| code | 触发 |
|---|---|
| `graph_invalid` | DAG 重复 id / 悬空依赖 / 有环 |
| `monitoring_missing` | （warning）`monitoring.progress` 为空 |
| `stop_conditions_missing` | （warning）停机条件为空 |
| `node_type_unknown` | `type` 不在注册表 |
| `node_unavailable` | 描述符 `health == unavailable` |
| `input_not_bound` | 描述符必填端口未绑定 |
| `input_port_unknown` | 绑定了描述符没有的端口 |
| `binding_invalid` | 绑定串不是 `$input.x` / `$node.port` |
| `binding_input_missing` | `$input.<name>` 指向不存在的流程输入 |
| `binding_node_missing` | `$<node>.<port>` 指向不存在的节点 |
| `binding_port_missing` | 来源节点没有该输出端口 |
| `port_type_mismatch` | 端口类型不一致且都不是 `Any` |
| `confirmed_without_measurement` | `confirmed` 无 measurement 节点 |
| `confirmed_without_fine_coverage` | `confirmed` 未要求精看覆盖 |

`publishable(issues)` = 无 `severity == "error"`（`validate.py::publishable`）。

---

### 2.13 运行时聚合（已实现）

**`ExecutionPlan`**（`compile.py`，第 10–38 行）

| 字段 | 类型 | 说明 |
|---|---|---|
| `flow_id` / `version` / `ir_hash` | `str` | `ir_hash` = `PackFlow.semantic_hash()` |
| `order` | `list[str]` | 拓扑序节点 id |
| `levels` | `list[list[str]]` | 依赖分层，同层可并行 |
| `max_cost_usd` / `max_wall_s` / `max_frames` / `max_calls` | 数值 | 从 `Budget` 展开 |
| `claim_ceiling` | `str` | 运行时强制上限 |
| `metadata` | `dict[str, str]` | 目前只有 `pack_id` |

**`RunTrace` / `NodeResult`**（`execute.py`，第 27–77 行）

| 字段 | 类型 | 说明 |
|---|---|---|
| `RunTrace.flow_id/version/ir_hash/claim_ceiling` | `str` | 运行身份 |
| `RunTrace.results` | `list[NodeResult]` | 逐节点 |
| `RunTrace.status` | `ok\|degraded\|failed` | 由 results 推导（任一 failed → failed；任一 degraded → degraded） |
| `RunTrace.claims` / `coverage` / `degradations` | 集合 | 从节点输出汇总 |
| `NodeResult.node_id/status/output/error/cost_usd/frames` | — | `as_dict()` 只暴露 `output_keys`，不回原始帧 |
| `NodeResult.status` | `ok\|degraded\|failed\|skipped` | 无 `pending`/`running`/`cancelled`（计划新增） |

**本计划新增的运行时字段**（不改变上面已有语义）：

| 字段 | 落点 | 用途 |
|---|---|---|
| `plan` / `planned` / `actual` / `honored` | `RunTrace` + trace 事件 | FR-023/025 计划遵守率 |
| `deviations[]` | `RunTrace` → `recipe_runs.deviations_json` | FR-024 偏离可追溯 |
| `face` | `RunTrace` → `recipe_runs.face` | 三种物化 |
| `eval_run_id` | `RunTrace` → `recipe_runs.eval_run_id` | 评测样本回链 |
| `node_events[]` | trace 事件（`node.started`/`node.finished`） | FR-027 可回放 |

---

## 3. 完整 IR 示例

### 3.1 YAML（**当前可直接加载**，等价于 `scenario/playbooks/builtin/traffic.yaml`）

```yaml
schema_version: packflow@1
flow_id: traffic.collision
version: 1.0.0
pack_id: traffic
display_name:
  zh: 交通事故分析
  en: Traffic collision analysis
description:
  zh: 对道路视频做碰撞候选、测量收口与双语报告；confirmed 必须有测量与精看覆盖。
  en: Collision candidates, measurement closure and a bilingual report; confirmed requires measurement and fine coverage.
applicable_scenes:
  scene_types:
  - road_traffic
  camera_modes:
  - fixed
  - handheld
  day_night:
  - day
  - night
  - any
  negatives:
  - zh: 非道路场景或无法建立轨迹时不适用
    en: Not applicable off-road or when tracks cannot be built
  example_questions:
  - zh: 有没有发生碰撞？
    en: Did a collision occur?
inputs:
- name: video
  type: VideoRef
  required: true
outputs:
- name: events
  type: EventSet
  required: true
- name: claims
  type: ClaimSet
  required: true
- name: report
  type: Report
  required: true
evidence_contract:
  claim_kinds:
  - collision
  required_evidence:
  - frame
  - measurement
  - model_quote
  min_coverage: fine
  fine_coverage_for_confirmed: true
  negative_findings: required
budgets:
  max_cost_usd: 1.0
  max_wall_s: 600
  max_frames: 200
  max_calls: 40
claim_ceiling: confirmed
nodes:
- id: input
  type: video.input
  operator: tool
  layer: free
  rationale:
    zh: 先确定视频输入与时长，后续步骤才能定窗口
    en: Resolve the video and duration first so later steps can scope windows
  acceptance:
    zh: 视频可解码且时长已知
    en: Video decodes and duration is known
- id: scope
  type: time.scope
  operator: tool
  layer: free
  needs:
  - input
  inputs:
    video: $input.video
  rationale:
    zh: 先缩时间范围，避免全片模型调用
    en: Scope time first to avoid full-video model calls
  acceptance:
    zh: 窗口在视频时长内
    en: Window is within the video duration
- id: skill
  type: skill.traffic
  operator: tool
  layer: measurement
  needs:
  - scope
  inputs:
    video: $scope.video
  rationale:
    zh: 用确定性管线做检测/跟踪/测量；测量是 confirmed 的唯一来源
    en: Run the deterministic pipeline; measurement is the only source of confirmed claims
  acceptance:
    zh: 每个事件/台账项有帧区间，并给出覆盖范围
    en: Every event/ledger item has a frame range and coverage
  on_failure:
    action: degrade
    fallback: mark suspected
    report_to: report
  model:
    tier: none
    deterministic: true
- id: evidence
  type: evidence.bind
  operator: tool
  layer: free
  needs:
  - skill
  inputs:
    events: $skill.events
  rationale:
    zh: 先绑定证据三元组，避免无证据结论进入报告
    en: Bind the evidence triple before any claim reaches the report
  acceptance:
    zh: 每个终端 Claim 都有帧/测量/原话，或显式标注缺失
    en: Every terminal claim has frame/measurement/quote, or an explicit gap
- id: claim
  type: claim.emit
  operator: tool
  layer: free
  needs:
  - evidence
  inputs:
    events: $skill.events
    evidence: $evidence.evidence
  rationale:
    zh: 证据绑定之后才发 Claim，保证结论可复核
    en: Emit claims only after evidence binding so conclusions are reviewable
  acceptance:
    zh: Claim 带证据引用；confirmed 不越级
    en: Claims carry evidence refs; confirmed is never exceeded
  on_failure:
    action: stop
    report_to: report
- id: report
  type: report.compose
  operator: tool
  layer: free
  needs:
  - claim
  inputs:
    claims: $claim.claims
    coverage: $skill.coverage
  rationale:
    zh: 报告只消费已绑定证据的 Claim，并写出覆盖与局限
    en: The report consumes only evidence-bound claims and states coverage and limits
  acceptance:
    zh: 双语报告含 Claim、覆盖与已知局限
    en: Bilingual report contains claims, coverage and known limits
  on_failure:
    action: degrade
    report_to: report
monitoring:
  progress:
  - node.started
  - node.finished
  coverage:
  - duration_ratio
  - fine_ratio
  conflicts:
  - measurement_vs_model
  stop_conditions:
  - budget_exceeded
provenance:
  source: builtin
  confidence: medium
  gt_ref: ''
  known_limits:
  - zh: 单段视频定性结果，不构成召回率/准确率结论
    en: Single-clip qualitative result, not a recall/accuracy claim
```

### 3.2 JSON 形态（`ir_json` 落库 / API 线格式）

`ir_json` 就是 `PackFlow.model_dump(mode="json")` 的紧凑 JSON，与 §3.1 **同构**、字段名相同
（YAML 只是作者源）。顶层形态：

```json
{
  "schema_version": "packflow@1",
  "flow_id": "traffic.collision",
  "version": "1.0.0",
  "pack_id": "traffic",
  "display_name": {"zh": "交通事故分析", "en": "Traffic collision analysis"},
  "description": {"zh": "……", "en": "……"},
  "applicable_scenes": {
    "scene_types": ["road_traffic"],
    "camera_modes": ["fixed", "handheld"],
    "day_night": ["day", "night", "any"],
    "negatives": [{"zh": "非道路场景或无法建立轨迹时不适用", "en": "Not applicable off-road or when tracks cannot be built"}],
    "example_questions": [{"zh": "有没有发生碰撞？", "en": "Did a collision occur?"}]
  },
  "inputs": [{"name": "video", "type": "VideoRef", "required": true, "default": null}],
  "outputs": [
    {"name": "events", "type": "EventSet", "required": true, "default": null},
    {"name": "claims", "type": "ClaimSet", "required": true, "default": null},
    {"name": "report", "type": "Report", "required": true, "default": null}
  ],
  "evidence_contract": {
    "claim_kinds": ["collision"],
    "required_evidence": ["frame", "measurement", "model_quote"],
    "min_coverage": "fine",
    "fine_coverage_for_confirmed": true,
    "negative_findings": "required"
  },
  "budgets": {"max_cost_usd": 1.0, "max_wall_s": 600.0, "max_frames": 200, "max_calls": 40},
  "claim_ceiling": "confirmed",
  "nodes": [
    {
      "id": "skill",
      "type": "skill.traffic",
      "operator": "tool",
      "layer": "measurement",
      "inputs": {"video": "$scope.video"},
      "params": {},
      "needs": ["scope"],
      "rationale": {"zh": "用确定性管线做检测/跟踪/测量；测量是 confirmed 的唯一来源",
                    "en": "Run the deterministic pipeline; measurement is the only source of confirmed claims"},
      "order": "hard",
      "acceptance": {"zh": "每个事件/台账项有帧区间，并给出覆盖范围",
                     "en": "Every event/ledger item has a frame range and coverage"},
      "on_failure": {"action": "degrade", "max_retries": 0,
                     "fallback": "mark suspected", "report_to": "report", "label": null},
      "checkpoint": false,
      "when": null,
      "model": {
        "tier": "none", "deterministic": true,
        "context": {"frames": 12, "metadata": true, "memory": false, "retrieval_top_k": 0},
        "tool_allowlist": [], "max_calls": 1, "max_frames": 12
      },
      "monitoring": []
    }
  ],
  "monitoring": {
    "progress": ["node.started", "node.finished"],
    "coverage": ["duration_ratio", "fine_ratio"],
    "conflicts": ["measurement_vs_model"],
    "stop_conditions": ["budget_exceeded"]
  },
  "provenance": {
    "source": "builtin", "confidence": "medium", "gt_ref": "",
    "known_limits": [{"zh": "单段视频定性结果，不构成召回率/准确率结论",
                      "en": "Single-clip qualitative result, not a recall/accuracy claim"}]
  }
}
```

> 其余 5 个节点的 JSON 形态与上面 `skill` 节点完全同形（同一 `PlaybookNode` 模型），
> 完整 6 节点即 §3.1 的 1:1 序列化，故不重复。

### 3.3 本计划新增字段的增量（`计划`，当前会被 `extra="forbid"` 拒绝）

```yaml
# 只有 V21 + schema 增量落地后才合法；现在加载会报 extra_forbidden
model_policy:            # flow 级默认（FR-009）
  tier: fast
  deterministic: false
  max_calls: 3
  max_frames: 24
  tool_allowlist: [inspect_video_window, measure_gap_window]
ui:                      # 只影响 layout_hash
  nodes:
    skill: {x: 320, y: 180}
    claim: {x: 720, y: 180}
applicable_scenes:
  triggers:              # FR-003 的「阶段 × 可判读谓词」
    - stage: prefilter
      predicate: "motion_area >= 0.005"
      window_s: 2.0
      label: {zh: 先看有没有运动，再决定要不要检测, en: Check motion before running detection}
nodes:
  - id: skill
    label: {zh: 交通碰撞测量, en: Traffic collision measurement}   # harness rename 的落点
    budgets: {max_cost_usd: 0.6, max_wall_s: 300, max_frames: 120, max_calls: 12}
    on_failure:
      condition: "timeout"   # FR-007 的 condition
      action: degrade
      fallback: mark suspected
      report_to: report
```

---

## 4. V21 迁移设计

### 4.0 版本号与事实

| 事实 | 值 | 证据 |
|---|---|---|
| 当前最新迁移版本 | **V20**（`pack_installations` + `extension_registrations.superseded_by`） | `platform/migrations.py:1220-1232`、`:1257-1301` |
| V21 是否存在 | **不存在** | 同上 |
| V18 / V19 | **空号**（017 在线视频运行时只有设计，未落迁移） | `migrations.py` 只有 V17 → V20 |
| 因此本特性版本号 | **V21** | 顺延，不复用空号（避免与将来的 017 实现冲突） |

### 4.1 DDL（SQLite；PostgreSQL 同构）

> SQLite 与 PG 在本 DDL 上**完全同构**：全部主键用 `TEXT`（`gen_id()` / `uuid` 生成），
> 不使用 `AUTOINCREMENT`，因此不需要 `_pg_schema()` 的 `BIGSERIAL` 替换。
> **注意**：`migrations.py:1279` 的 `V20_TABLES` 用的键是 `"postgres"`，而 `Database.dialect`
> 的取值是 `"postgresql"`（`platform/db.py:412`）——PG 分支会 `KeyError`。V21 必须用
> `"postgresql"`，并顺手修 V20（见 §9 C-03）。

```sql
-- ============================================================
-- V21（030）：Playbook 版本 / 发布指针 / harness 作业 /
--             数据集 / 评测 / 域内审计；并给 recipe_runs 增列
-- 只做加法：不改既有列语义，不迁移旧数据
-- ============================================================

-- 1) 版本（不可变内容 + 可变生命周期元数据）
CREATE TABLE IF NOT EXISTS playbook_versions (
  id                TEXT PRIMARY KEY,
  tenant_id         TEXT NOT NULL DEFAULT '',        -- '' = 内置（全局只读）
  flow_id           TEXT NOT NULL,
  version           TEXT NOT NULL,
  pack_id           TEXT NOT NULL,
  pack_version      TEXT NOT NULL DEFAULT '',
  semantic_hash     TEXT NOT NULL,
  layout_hash       TEXT NOT NULL DEFAULT '',
  status            TEXT NOT NULL DEFAULT 'draft',
  maturity          TEXT NOT NULL DEFAULT 'draft',
  claim_ceiling     TEXT NOT NULL DEFAULT 'suspected',
  ir_json           TEXT NOT NULL,
  ui_json           TEXT NOT NULL DEFAULT '{}',
  changelog_json    TEXT NOT NULL DEFAULT '{}',
  review_json       TEXT NOT NULL DEFAULT '{}',
  based_on_version  TEXT NOT NULL DEFAULT '',
  created_by        TEXT NOT NULL DEFAULT '',
  created_at        TEXT NOT NULL,
  published_at      TEXT,
  archived_at       TEXT,
  UNIQUE (tenant_id, flow_id, version),
  CHECK (status   IN ('draft','shadow','published','rolled_back','archived')),
  CHECK (maturity IN ('draft','shadow','assisted','auto')),
  CHECK (claim_ceiling IN ('confirmed','suspected','observation'))
);

-- 2) 发布指针（每个 flow 一行；影子版本同时挂在这里）
CREATE TABLE IF NOT EXISTS playbook_live (
  tenant_id         TEXT NOT NULL DEFAULT '',
  flow_id           TEXT NOT NULL,
  published_version TEXT NOT NULL DEFAULT '',
  published_hash    TEXT NOT NULL DEFAULT '',
  published_at      TEXT,
  published_by      TEXT NOT NULL DEFAULT '',
  previous_version  TEXT NOT NULL DEFAULT '',
  shadow_version    TEXT NOT NULL DEFAULT '',
  shadow_started_at TEXT,
  updated_at        TEXT NOT NULL,
  PRIMARY KEY (tenant_id, flow_id)
);

-- 3) harness 后台作业（一句话改 IR）
CREATE TABLE IF NOT EXISTS playbook_harness_jobs (
  job_id             TEXT PRIMARY KEY,
  tenant_id          TEXT NOT NULL,
  user_id            TEXT NOT NULL,
  flow_id            TEXT NOT NULL,
  base_version       TEXT NOT NULL,
  base_semantic_hash TEXT NOT NULL,
  instruction        TEXT NOT NULL,
  scope              TEXT NOT NULL DEFAULT 'flow',     -- flow | node:<id>
  status             TEXT NOT NULL DEFAULT 'queued',
  stage              TEXT NOT NULL DEFAULT 'queued',
  steps_json         TEXT NOT NULL DEFAULT '[]',       -- [{name,status,latency_ms,error}]
  patch_json         TEXT NOT NULL DEFAULT '{"ops":[]}',
  diff_json          TEXT NOT NULL DEFAULT '{}',
  issues_json        TEXT NOT NULL DEFAULT '[]',
  summary_zh         TEXT NOT NULL DEFAULT '',
  summary_en         TEXT NOT NULL DEFAULT '',
  proposed_version   TEXT NOT NULL DEFAULT '',
  applied_version    TEXT NOT NULL DEFAULT '',
  model_profile_id   TEXT NOT NULL DEFAULT '',
  model_name         TEXT NOT NULL DEFAULT '',
  prompt_version     TEXT NOT NULL DEFAULT '',
  tokens_in          INTEGER NOT NULL DEFAULT 0,
  tokens_out         INTEGER NOT NULL DEFAULT 0,
  cost_usd           REAL NOT NULL DEFAULT 0,
  error_code         TEXT NOT NULL DEFAULT '',
  error_detail_zh    TEXT NOT NULL DEFAULT '',
  error_detail_en    TEXT NOT NULL DEFAULT '',
  cancel_reason      TEXT NOT NULL DEFAULT '',
  applied_at         TEXT,
  created_at         TEXT NOT NULL,
  started_at         TEXT,
  ended_at           TEXT,
  expires_at         TEXT NOT NULL,
  CHECK (status IN ('queued','running','succeeded','failed','canceled','expired','applied')),
  CHECK (stage  IN ('queued','read_ir','generate_patch','validate','dry_run','diff','done','failed'))
);

-- 4) 数据集（样本集 = 正 / 硬负 / 边界）
CREATE TABLE IF NOT EXISTS playbook_datasets (
  dataset_id     TEXT PRIMARY KEY,
  tenant_id      TEXT NOT NULL,
  pack_id        TEXT NOT NULL DEFAULT '',
  flow_id        TEXT NOT NULL DEFAULT '',
  name           TEXT NOT NULL,
  description_zh TEXT NOT NULL DEFAULT '',
  description_en TEXT NOT NULL DEFAULT '',
  gt_ref         TEXT NOT NULL DEFAULT '',
  gt_status      TEXT NOT NULL DEFAULT 'missing',
  holdout        INTEGER NOT NULL DEFAULT 0,
  status         TEXT NOT NULL DEFAULT 'draft',
  sample_count   INTEGER NOT NULL DEFAULT 0,
  created_by     TEXT NOT NULL DEFAULT '',
  created_at     TEXT NOT NULL,
  updated_at     TEXT NOT NULL,
  archived_at    TEXT,
  UNIQUE (tenant_id, name),
  CHECK (status IN ('draft','ready','archived')),
  CHECK (gt_status IN ('missing','partial','complete'))
);

-- 5) 数据集样本
CREATE TABLE IF NOT EXISTS playbook_dataset_samples (
  sample_id       TEXT PRIMARY KEY,
  dataset_id      TEXT NOT NULL,
  tenant_id       TEXT NOT NULL,
  video_id        TEXT NOT NULL,
  time_range_json TEXT NOT NULL DEFAULT '{}',
  group_kind      TEXT NOT NULL DEFAULT 'positive',   -- GROUP 是 SQL 关键字，故加 _kind
  expected_json   TEXT NOT NULL DEFAULT '{}',
  label_source    TEXT NOT NULL DEFAULT 'manual',
  content_hash    TEXT NOT NULL DEFAULT '',
  notes           TEXT NOT NULL DEFAULT '',
  created_at      TEXT NOT NULL,
  UNIQUE (dataset_id, video_id, content_hash),
  CHECK (group_kind IN ('positive','hard_negative','boundary')),
  CHECK (label_source IN ('manual','report','pack_baseline'))
);

-- 6) 评测运行
CREATE TABLE IF NOT EXISTS playbook_eval_runs (
  eval_id       TEXT PRIMARY KEY,
  tenant_id     TEXT NOT NULL,
  user_id       TEXT NOT NULL,
  dataset_id    TEXT NOT NULL,
  flow_id       TEXT NOT NULL,
  version       TEXT NOT NULL,
  ir_hash       TEXT NOT NULL,
  status        TEXT NOT NULL DEFAULT 'queued',
  gt_status     TEXT NOT NULL DEFAULT 'missing',
  metrics_json  TEXT NOT NULL DEFAULT '{}',
  unverified    INTEGER NOT NULL DEFAULT 0,
  sample_total  INTEGER NOT NULL DEFAULT 0,
  sample_done   INTEGER NOT NULL DEFAULT 0,
  error_code    TEXT NOT NULL DEFAULT '',
  created_at    TEXT NOT NULL,
  started_at    TEXT,
  ended_at      TEXT,
  CHECK (status IN ('queued','running','succeeded','failed','canceled')),
  CHECK (gt_status IN ('missing','partial','complete'))
);

-- 7) 评测逐样本结果
CREATE TABLE IF NOT EXISTS playbook_eval_samples (
  result_id    TEXT PRIMARY KEY,
  eval_id      TEXT NOT NULL,
  tenant_id    TEXT NOT NULL,
  sample_id    TEXT NOT NULL,
  run_id       TEXT NOT NULL DEFAULT '',
  status       TEXT NOT NULL DEFAULT 'pending',
  claim_level  TEXT NOT NULL DEFAULT '',
  metrics_json TEXT NOT NULL DEFAULT '{}',
  error_code   TEXT NOT NULL DEFAULT '',
  degraded     INTEGER NOT NULL DEFAULT 0,
  latency_ms   REAL NOT NULL DEFAULT 0,
  cost_usd     REAL NOT NULL DEFAULT 0,
  created_at   TEXT NOT NULL,
  UNIQUE (eval_id, sample_id),
  CHECK (status IN ('pending','running','ok','degraded','failed','skipped')),
  CHECK (claim_level IN ('','confirmed','suspected','observation'))
);

-- 8) Playbook 域内审计（before/after 哈希 + 高风险确认）
CREATE TABLE IF NOT EXISTS playbook_audit (
  audit_id    TEXT PRIMARY KEY,
  tenant_id   TEXT NOT NULL DEFAULT '',
  flow_id     TEXT NOT NULL,
  version     TEXT NOT NULL DEFAULT '',
  action      TEXT NOT NULL,
  actor_id    TEXT NOT NULL DEFAULT '',
  actor       TEXT NOT NULL DEFAULT '',
  before_hash TEXT NOT NULL DEFAULT '',
  after_hash  TEXT NOT NULL DEFAULT '',
  before_json TEXT NOT NULL DEFAULT '{}',
  after_json  TEXT NOT NULL DEFAULT '{}',
  detail_json TEXT NOT NULL DEFAULT '{}',
  request_id  TEXT NOT NULL DEFAULT '',
  created_at  TEXT NOT NULL
);
```

**索引（`V21_INDEXES`）**

```sql
CREATE INDEX IF NOT EXISTS idx_playbook_versions_flow
  ON playbook_versions(tenant_id, flow_id, status);
CREATE INDEX IF NOT EXISTS idx_playbook_versions_hash
  ON playbook_versions(tenant_id, flow_id, semantic_hash);
CREATE INDEX IF NOT EXISTS idx_playbook_versions_created
  ON playbook_versions(created_at);

CREATE INDEX IF NOT EXISTS idx_playbook_harness_jobs_owner
  ON playbook_harness_jobs(tenant_id, user_id, flow_id, created_at);
CREATE INDEX IF NOT EXISTS idx_playbook_harness_jobs_status
  ON playbook_harness_jobs(status, expires_at);

CREATE INDEX IF NOT EXISTS idx_playbook_datasets_tenant
  ON playbook_datasets(tenant_id, pack_id, status);
CREATE INDEX IF NOT EXISTS idx_playbook_dataset_samples_set
  ON playbook_dataset_samples(dataset_id, group_kind);
CREATE INDEX IF NOT EXISTS idx_playbook_dataset_samples_hash
  ON playbook_dataset_samples(tenant_id, content_hash);

CREATE INDEX IF NOT EXISTS idx_playbook_eval_runs_flow
  ON playbook_eval_runs(tenant_id, flow_id, created_at);
CREATE INDEX IF NOT EXISTS idx_playbook_eval_runs_status
  ON playbook_eval_runs(status);
CREATE INDEX IF NOT EXISTS idx_playbook_eval_samples_eval
  ON playbook_eval_samples(eval_id, status);

CREATE INDEX IF NOT EXISTS idx_playbook_audit_flow
  ON playbook_audit(tenant_id, flow_id, created_at);
CREATE INDEX IF NOT EXISTS idx_playbook_audit_action
  ON playbook_audit(action, created_at);

CREATE INDEX IF NOT EXISTS idx_recipe_runs_flow
  ON recipe_runs(tenant_id, flow_id, started_at);
CREATE INDEX IF NOT EXISTS idx_recipe_runs_eval
  ON recipe_runs(eval_run_id);
```

### 4.2 逐表字段 / 约束 / 索引 / 保留策略

#### 4.2.1 `playbook_versions`

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| `id` | TEXT | PK | `gen_id("pbv_")` |
| `tenant_id` | TEXT | NOT NULL，`''` = 内置 | 唯一键第一段；`''` 行只读 |
| `flow_id` | TEXT | NOT NULL，`^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$` | IR `flow_id` |
| `version` | TEXT | NOT NULL，`\d+\.\d+\.\d+` | 语义版本 |
| `pack_id` | TEXT | NOT NULL | 所属包 |
| `pack_version` | TEXT | 默认 `''` | pin 包版本（返回 `capability_gap` 时用） |
| `semantic_hash` | TEXT | NOT NULL | `PackFlow.semantic_hash()`，乐观锁/缓存键 |
| `layout_hash` | TEXT | 默认 `''` | 只含 `ui`；布局变化不产生新语义版本 |
| `status` | TEXT | CHECK 5 值，默认 `draft` | §5.1 |
| `maturity` | TEXT | CHECK 4 值，默认 `draft` | §5.2 |
| `claim_ceiling` | TEXT | CHECK 3 值 | 冗余列（列表页不解析 `ir_json`） |
| `ir_json` | TEXT | NOT NULL | `PackFlow.model_dump(mode="json")` 紧凑 JSON |
| `ui_json` | TEXT | 默认 `{}` | 画布坐标 |
| `changelog_json` | TEXT | 默认 `{}` | `{zh, en, author, at, summary}` |
| `review_json` | TEXT | 默认 `{}` | 评审记录（reviewer/decision/comment/at） |
| `based_on_version` | TEXT | 默认 `''` | 派生关系（diff 默认基准） |
| `created_by` / `created_at` | TEXT | NOT NULL / NOT NULL | 作者与时间（IR 里不放 author） |
| `published_at` / `archived_at` | TEXT | 可空 | 生命周期时间 |

- **唯一键**：`UNIQUE (tenant_id, flow_id, version)`（与 plan §11 一致）。plan 早期草稿写的是
  `UNIQUE(flow_id, version)`、漏了租户维度（FR-037 要求隔离），2026-11-04 修订后已补齐（§9 C-09 已消解）。
  内置行用 `tenant_id=''`。
- **索引**：见 §4.1（flow+status、flow+hash 反查、created_at 供归档扫描）。
- **保留策略**：`ir_json` **永久保留**（历史运行要能回放）；`archived` 行同样保留。
  物理删除只允许 `platform_admin` 且必须写 `playbook_audit(action='purge_version')`。

#### 4.2.2 `playbook_live`（发布指针）

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| `tenant_id` + `flow_id` | TEXT | **复合 PK** | 一个 flow 一条 |
| `published_version` | TEXT | 默认 `''` | 空 = 未发布（只有 draft） |
| `published_hash` | TEXT | 默认 `''` | 必须等于该版本 `semantic_hash` |
| `published_at` / `published_by` | TEXT | 可空 / `''` | 发布审计 |
| `previous_version` | TEXT | 默认 `''` | 回滚目标（一层） |
| `shadow_version` | TEXT | 默认 `''` | 影子版本（与 published 并行只记差异） |
| `shadow_started_at` | TEXT | 可空 | 影子启动时间 |
| `updated_at` | TEXT | NOT NULL | CAS 依据（发布/回滚/影子都更新它） |

- **唯一键**：复合 PK 即唯一键。
- **索引**：无额外索引（按 PK 查）。
- **保留策略**：永不清理；`archive` 只把 `shadow_version` 置空。
- **一致性**：`published_version` 必须存在于 `playbook_versions` 且 `status='published'`；
  发布/回滚在**同一事务**里更新两张表，避免指针悬空。

#### 4.2.3 `playbook_harness_jobs`

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| `job_id` | TEXT | PK | `gen_id("hjb_")` |
| `tenant_id` / `user_id` | TEXT | NOT NULL | 内容级隔离（发起人可见） |
| `flow_id` | TEXT | NOT NULL | 目标流程 |
| `base_version` / `base_semantic_hash` | TEXT | NOT NULL | 生成补丁时的基准（应用时 CAS） |
| `instruction` | TEXT | NOT NULL，≤ 800 字符 | 用户原话（不可信输入，只做提示词素材） |
| `scope` | TEXT | 默认 `flow` | 补丁作用域：`flow` \| `node:<id>` |
| `status` | TEXT | CHECK 7 值，默认 `queued` | §5.6（`queued/running/succeeded/failed/canceled/expired/applied`） |
| `stage` | TEXT | 默认 `queued` | 细阶段：`queued/read_ir/generate_patch/validate/dry_run/diff/done/failed` |
| `steps_json` | TEXT | 默认 `[]` | `[{name,status,latency_ms,error}]`，5 个阶段逐条 |
| `patch_json` | TEXT | 默认 `{"ops":[]}` | 产物补丁信封（≤16 个 op；等价 plan §11 的 `patch`） |
| `diff_json` | TEXT | 默认 `{}` | 语义 diff（含 before/after 片段） |
| `issues_json` | TEXT | 默认 `[]` | 校验/lint 的 `Issue[]` |
| `summary_zh` / `summary_en` | TEXT | 默认 `''` | 模型给出的一句话说明（双语，缺 en 时前端回退 zh 并标未翻译） |
| `proposed_version` | TEXT | 默认 `''` | 作业拟生成的版本（`succeeded` 后填；应用前只是预览） |
| `applied_version` | TEXT | 默认 `''` | 实际应用后生成的版本（未应用为空） |
| `model_profile_id` / `model_name` / `prompt_version` | TEXT | 默认 `''` | 非确定性标注（FR-021 同理） |
| `tokens_in` / `tokens_out` / `cost_usd` | INTEGER/INTEGER/REAL | 默认 0 | 成本留痕 |
| `error_code` | TEXT | 默认 `''` | `model_not_configured` / `model_error` / `invalid_patch` / `validation_failed` / `budget_exceeded` |
| `error_detail_zh` / `error_detail_en` | TEXT | 默认 `''` | 双语失败原因 |
| `cancel_reason` | TEXT | 默认 `''` | 取消原因 |
| `applied_at` | TEXT | 可空 | 应用时间（status 转 `applied`） |
| `created_at` / `started_at` / `ended_at` | TEXT | NOT NULL / 可空 / 可空 | 时序 |
| `expires_at` | TEXT | NOT NULL | `created_at + 24h`；过期未应用 → `expired` |

- **唯一键**：PC 即 job_id；**无**额外唯一键（同一指令可重复发起，但受 `Idempotency-Key` 约束）。
- **索引**：`(tenant_id, user_id, flow_id, created_at)` 列表；`(status, expires_at)` 过期扫描。
- **保留策略**：行 **180 天**；`patch_json`/`diff_json`/`issues_json` **30 天**后置为
  `'{"ops":[]}'`/`'{}'`/`'[]'`（只留摘要与哈希）；`steps_json` 随行保留（体积小，排障要用）；
  `expires_at` 到期由后台把 `queued`/`running` 标 `expired`（不删行）。

#### 4.2.4 `playbook_datasets`

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| `dataset_id` | TEXT | PK | `gen_id("pbd_")` |
| `tenant_id` | TEXT | NOT NULL | 数据集按租户 |
| `pack_id` / `flow_id` | TEXT | 默认 `''` | 绑定包或流程（二者可只给一个） |
| `name` | TEXT | NOT NULL，`UNIQUE(tenant_id, name)` | 租户内唯一 |
| `description_zh` / `description_en` | TEXT | 默认 `''` | 双语说明（发布前要求都非空） |
| `gt_ref` | TEXT | 默认 `''` | GT 来源标识；空 → 只能 `gt_status='missing'` |
| `gt_status` | TEXT | CHECK 3 值，默认 `missing` | `missing/partial/complete`；`missing` 时评测必须 `unverified=1` |
| `holdout` | INTEGER | 默认 0 | 1 = 留出集（不参与调参；`POST /evals` 可用 `scope=holdout` 单跑） |
| `status` | TEXT | CHECK 3 值，默认 `draft` | `draft/ready/archived` |
| `sample_count` | INTEGER | 默认 0 | 冗余计数（增删样本同事务更新） |
| `created_by` / `created_at` / `updated_at` | TEXT | NOT NULL | — |
| `archived_at` | TEXT | 可空 | 软删除 |

- **唯一键**：`UNIQUE (tenant_id, name)`。
- **索引**：`(tenant_id, pack_id, status)`。
- **保留策略**：软删除（`archived`）；归档 **180 天**后可物理删除样本（不删 `videos` 与媒体）。

#### 4.2.5 `playbook_dataset_samples`

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| `sample_id` | TEXT | PK | `gen_id("pbs_")` |
| `dataset_id` / `tenant_id` | TEXT | NOT NULL | 归属 |
| `video_id` | TEXT | NOT NULL | 只引用本租户视频（写入时校验） |
| `time_range_json` | TEXT | 默认 `{}` | `{start_s, end_s}`；空 = 全片 |
| `group_kind` | TEXT | CHECK 3 值，默认 `positive` | `positive/hard_negative/boundary` |
| `expected_json` | TEXT | 默认 `{}` | GT：`{event_count, claim_level, required_terms[]}` |
| `label_source` | TEXT | CHECK 3 值，默认 `manual` | `manual/report/pack_baseline` |
| `content_hash` | TEXT | 默认 `''` | `sha256(video_id + time_range + expected)`，去重键 |
| `notes` | TEXT | 默认 `''` | 人类备注 |
| `created_at` | TEXT | NOT NULL | — |

- **唯一键**：`UNIQUE (dataset_id, video_id, content_hash)`（同一样本不重复入集）。
- **索引**：`(dataset_id, group_kind)`、`(tenant_id, content_hash)`。
- **保留策略**：随数据集；`label_source='report'` 的样本要写清来源报告 id（不得当人工 GT 宣称）。

#### 4.2.6 `playbook_eval_runs`

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| `eval_id` | TEXT | PK | `gen_id("pbe_")` |
| `tenant_id` / `user_id` | TEXT | NOT NULL | 内容级隔离 |
| `dataset_id` | TEXT | NOT NULL | 输入集 |
| `flow_id` / `version` / `ir_hash` | TEXT | NOT NULL | pin 的版本三元组 |
| `status` | TEXT | CHECK 6 值，默认 `queued` | §5.7 |
| `metrics_json` | TEXT | 默认 `{}` | `{accuracy, recall, false_positive, coverage, cost_usd, latency_s, by_group{}}` |
| `unverified` | INTEGER | 默认 0 | 1 = 数据集 `gt_ref=''`，**只能标未验证** |
| `sample_total` / `sample_done` | INTEGER | 默认 0 | 进度 |
| `error_code` | TEXT | 默认 `''` | 失败原因码 |
| `created_at` / `started_at` / `ended_at` | TEXT | NOT NULL / 可空 / 可空 | 时序 |

- **唯一键**：PK；同一 `(dataset_id, version, ir_hash)` 可重跑（不算冲突）。
- **索引**：`(tenant_id, flow_id, created_at)`、`(status)`。
- **保留策略**：`metrics_json` **永久**（体积小）；逐样本行见 4.2.7。

#### 4.2.7 `playbook_eval_samples`

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| `result_id` | TEXT | PK | `gen_id("pes_")` |
| `eval_id` / `tenant_id` / `sample_id` | TEXT | NOT NULL | 归属 |
| `run_id` | TEXT | 默认 `''` | 指向 `recipe_runs.run_id`（该样本的实跑） |
| `status` | TEXT | CHECK 6 值，默认 `pending` | 与 `recipe_runs` 词汇一致（`ok` 见 §5.8） |
| `claim_level` | TEXT | CHECK 4 值（含 `''`） | 该样本实际达到的最强结论 |
| `metrics_json` | TEXT | 默认 `{}` | 逐样本指标与 diff |
| `error_code` | TEXT | 默认 `''` | — |
| `degraded` | INTEGER | 默认 0 | 1 = 降级（不得计入通过） |
| `latency_ms` / `cost_usd` | REAL | 默认 0 | 成本/时延 |
| `created_at` | TEXT | NOT NULL | — |

- **唯一键**：`UNIQUE (eval_id, sample_id)`（一次评测每个样本一行）。
- **索引**：`(eval_id, status)`。
- **保留策略**：行 **365 天**；`metrics_json` 90 天后可清空（保留 `status`/`claim_level`/成本）。

#### 4.2.8 `playbook_audit`

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| `audit_id` | TEXT | PK | `gen_id("pba_")` |
| `tenant_id` | TEXT | 默认 `''` | `''` = 内置/平台级动作 |
| `flow_id` / `version` | TEXT | NOT NULL / `''` | 域内定位 |
| `action` | TEXT | NOT NULL | `draft_saved` / `validate_ok` / `dry_run` / `synthesized` / `harness_applied` / `published` / `rolled_back` / `shadow_started` / `high_risk_confirmed` / `purge_version` |
| `actor_id` / `actor` | TEXT | `''` | 用户 id / 用户名（用户名冗余，防用户改名后不可读） |
| `before_hash` / `after_hash` | TEXT | `''` | `semantic_hash`（整份 IR）或参数集哈希 |
| `before_json` / `after_json` | TEXT | 默认 `{}` | 变更的前后值（仅高风险参数与状态迁移的小对象，≤4KB） |
| `detail_json` | TEXT | 默认 `{}` | `{reason, paths[], confirm_high_risk, token_id, reviewer}` |
| `request_id` | TEXT | 默认 `''` | 关联 `X-Request-Id` |
| `created_at` | TEXT | NOT NULL | — |

- **唯一键**：PK。应用层**只 INSERT**，不 UPDATE / DELETE。
- **索引**：`(tenant_id, flow_id, created_at)`、`(action, created_at)`。
- **保留策略**：**730 天**（合规）。与通用 `audit` 表（`db.py:231-243`）**并存**：
  通用表记「谁在什么时候调了哪个端点/结果」，本表记「Playbook 域内 before/after 哈希与确认值」。
  同一动作**写两张表**，同一事务；不得互相替代（通用表没有 before/after 列）。

### 4.2.9 与 plan §11「数据模型摘要」的列名映射

plan §11 是**摘要**（它自己写明「完整 DDL 见 data-model.md」）。两者列名有 5 处差异，
实现时按本文件为准，但需在 PR 里说明，避免 code review 时误判：

| plan §11 摘要名 | 本文件实际列 | 为什么不同 |
|---|---|---|
| `playbook_live.version` | `published_version` | 指针表还要表达影子与回滚来源：`previous_version` / `shadow_version` |
| `playbook_datasets.group` | `group_kind` | `GROUP` 是 SQL 保留字；PG 下不加引号会语法错误 |
| `playbook_eval_runs.unverified_json` | `unverified`(0/1) + `gt_status` + `metrics_json.unverified_reason` | 「未验证」是布尔 + 原因，不是 JSON 结构；拆开后能索引/过滤 |
| `playbook_eval_samples.trace_run_id` | `run_id` | 值相同；API 响应字段也叫 `run_id`（少一层别名） |
| `playbook_audit.before_json/after_json` | 同名，另加 `before_hash`/`after_hash` | 哈希用于快速比对同一性，JSON 存前后值（plan 也要求"前后值"） |

一致的部分（无需映射）：`playbook_versions` 的 `(tenant_id, flow_id, version)` 唯一键、
`playbook_harness_jobs` 的 `steps_json/patch_json/issues_json/diff_json`、`recipe_runs` 的 7 个增列。

### 4.3 `recipe_runs` 增列（复用观测面，不建第二套运行表）

```sql
ALTER TABLE recipe_runs ADD COLUMN flow_id        TEXT NOT NULL DEFAULT '';
ALTER TABLE recipe_runs ADD COLUMN flow_version   TEXT NOT NULL DEFAULT '';
ALTER TABLE recipe_runs ADD COLUMN ir_hash        TEXT NOT NULL DEFAULT '';
ALTER TABLE recipe_runs ADD COLUMN claim_ceiling  TEXT NOT NULL DEFAULT '';
ALTER TABLE recipe_runs ADD COLUMN deviations_json TEXT NOT NULL DEFAULT '[]';
ALTER TABLE recipe_runs ADD COLUMN face           TEXT NOT NULL DEFAULT '';
ALTER TABLE recipe_runs ADD COLUMN eval_run_id    TEXT NOT NULL DEFAULT '';
```

| 新列 | 语义 | 与既有列的关系 |
|---|---|---|
| `flow_id` | 本次运行 pin 的 Playbook；空 = 纯 Recipe 运行（023 老路径） | 与 `recipe_id` 并存：Playbook 运行两者都写 |
| `flow_version` | pin 的 `version` | 与 `recipe_version` 同构 |
| `ir_hash` | pin 的 `semantic_hash` | 回放时校验 IR 未被换 |
| `claim_ceiling` | pin 时的上限 | **冗余**，防止发布后 IR 改动让历史运行"看起来"允许 confirmed |
| `deviations_json` | `[{node_id, action, reason, kept_windows, dropped_windows, at}]` | 与 `degradations_json` 分开：降级是失败，偏离是 agent 自由度 |
| `face` | `pipeline\|workflow\|agent` | 三种物化（FR-016） |
| `eval_run_id` | 该 run 属于哪次评测 | 空 = 生产运行 |

- **索引**：`idx_recipe_runs_flow(tenant_id, flow_id, started_at)`、`idx_recipe_runs_eval(eval_run_id)`。
- **兼容**：老行 `flow_id=''`、`face=''`，查询侧按「老 Recipe 运行」处理，不假装是 Playbook 运行。
- **不迁移旧数据**（plan §Phase 1「旧数据不迁移」）。

### 4.4 迁移执行片段（与现有 `apply()` 同形）

```python
if _version(db) < 21:
    for stmt in V21_TABLES[db.dialect]:          # db.dialect == "postgresql" | "sqlite"
        with db.tx() as cur:
            cur.execute(stmt)
    for table, column, ddl in V21_COLUMNS:       # 7 个 recipe_runs 增列
        if column not in _columns(db, table):
            with db.tx() as cur:
                cur.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
    for stmt in V21_INDEXES:
        with db.tx() as cur:
            cur.execute(stmt)
    _record(db, 21, "playbook: versions/live/harness/datasets/evals/audit + recipe_runs pin columns")
    applied.append(21)
```

```python
V21_TABLES = {"sqlite": _V21_SQLITE, "postgresql": [stmt for stmt in _V21_SQLITE]}
```

**幂等**：建表 `IF NOT EXISTS`、加列前查 `_columns`、索引 `IF NOT EXISTS`；重复执行无副作用。
**失败即停**：迁移在启动前置阶段执行，半迁移必须让启动失败（沿用现有约定）。

### 4.5 回滚与兼容

- **回滚**：不写 `down` 迁移（沿用现有约定）。回滚 = 代码层不再写新列/新表；
  旧代码读 `recipe_runs` 时新列不可见（SQL 显式列名，`SELECT *` 的调用方需检查）。
- **前向兼容**：`playbook_versions` 为空时，`GET /api/playbooks` 只返回 6 个内置 IR（文件系统），
  `versions` 列表返回 `[]` 并标 `persisted=false`——前端不得把它显示成「没有历史版本」以外的含义。

---

## 5. 状态机

### 5.1 版本 `status`

```
                ┌────────── archive ──────────┐
draft ──shadow──▶ shadow ──publish──▶ published ──rollback──▶ rolled_back
  │                 │                    │                        │
  │                 └──────archive───────┴────────archive─────────┘
  └────────────────────────archive───────────────────────────────▶ archived
```

| from → to | 动作 | 允许角色 | 前置门禁 |
|---|---|---|---|
| `draft → shadow` | `POST .../versions/{v}/shadow` | author | `validate` 无 error；`dry-run` 通过；无 `unavailable` 节点（或缺省可解释） |
| `shadow → published` | `POST .../versions/{v}/publish` | reviewer（租户 admin） | validate 无 error；评测绑定（`eval_id` 或显式 `unverified=true` 声明）；`changelog` 双语非空；高风险确认；`playbook_live.published_version != v` |
| `draft → published` | — | — | **禁止**（必须经 shadow；无 GT 时 maturity 只能是 `shadow`） |
| `published → rolled_back` | `POST .../versions/{v}/rollback` | admin | 目标版本存在且曾 `published`；`playbook_live.previous_version` 非空或显式指定 |
| `rolled_back → published` | 再次 `publish` | reviewer | `semantic_hash` 不变（同内容重发，不产生新版本） |
| `published → archived` | `POST .../versions/{v}/archive`（计划新增端点） | admin | `playbook_live.published_version != v` |
| `shadow → draft` | `DELETE .../shadow`（计划） | author | 退出影子，内容不变 |
| `* → archived` | archive | admin | 无 live 引用 |
| `archived → *` | — | — | **禁止**（不可复活；要改就新建版本） |

**两条硬规则**

1. **发布只改指针，不改内容**：`ir_json` 一旦写入，任何路径都不得 UPDATE（只能新增 version 行）。
2. **回滚只影响新任务**：已 pin 的运行继续用原 `ir_hash`；`rollback` 只移动 `playbook_live` 指针。

### 5.2 `maturity`

```
draft ──▶ shadow ──▶ assisted ──▶ auto
  ▲          │            │          │
  └──────────┴────────────┴──────────┘   （降级任意可回退）
```

| from → to | 条件 |
|---|---|
| `draft → shadow` | 与 `status: draft → shadow` 同步 |
| `shadow → assisted` | 有 `playbook_eval_runs.status='succeeded'` 且 `unverified=0`，且 ≥1 次影子对比运行有差异记录（SC-012） |
| `assisted → auto` | 评测样本 ≥ 30 且 `false_positive` 与 `confirmed` 证据率达标；有评审记录；029 manifest `evaluation.baseline` 存在（与 `PackManifestV2` 的 `maturity=auto` 门禁一致） |
| 任意 → 降级 | admin 可直接降级，必须写 `playbook_audit` |

**没有真实 GT 的场景**：`gt_ref=''` → 评测 `unverified=1` → `maturity` **不能**超过 `shadow`
（spec Assumptions；不得宣称 `assisted/auto`）。

### 5.3 `status` × `maturity` 合法组合

| status | 允许的 maturity | 说明 |
|---|---|---|
| `draft` | `draft` | 未进影子 |
| `shadow` | `draft`、`shadow` | 影子期不提升成熟度 |
| `published` | `shadow`、`assisted`、`auto` | 发布但成熟度可低（无 GT 只能 `shadow`） |
| `rolled_back` | 保持原值 | 指针已移开，成熟度不自动变 |
| `archived` | 冻结原值 | 不可再变 |

其余组合一律 409 `invalid_state_transition`。

### 5.4 run 状态（`recipe_runs.status`）

```
queued ──▶ running ──┬──▶ succeeded
                     ├──▶ degraded
                     ├──▶ failed
                     ├──▶ awaiting_confirmation ──▶ running | canceled
                     └──▶ canceled
```

| 值 | 终态 | 说明 |
|---|---|---|
| `queued` | 否 | 入库即写（**必须显式插入**：DDL 默认是 `running`） |
| `running` | 否 | 执行中 |
| `succeeded` | 是 | 全节点 ok |
| `degraded` | 是 | 有降级但无 fatal |
| `failed` | 是 | 有 fatal / claim 越级 / handler 缺失且 `action=stop` |
| `awaiting_confirmation` | 否 | 停在 `checkpoint`（计划：当前执行器**不中断**，`checkpoint` 字段未消费） |
| `canceled` | 是 | 用户取消 |

- `canceled` 是**计划值**：当前 `recipe_runs` 只有 `'running'` 默认值，取消态尚未写入。
- **拼写统一为 `canceled`（单 l）**：`recipe_runs` 与 `run_record._TASK_TO_RUN_STATUS` 都用这个
  拼写；plan §11 摘要写的是 `cancelled`（双 l），以本文件为准——见 §9 C-20。API/前端展示可以译成
  「已取消」，但**存库值只能是 `canceled`**。
- 取消语义（FR-020）：不再安排新调用；已完成的确定性结果保留；已开始的模型调用**计费并记录**。
- 与 agent run 记录（`run_record`）的词汇映射见 §5.8。

### 5.5 node 状态

```
pending ──▶ running ──┬──▶ ok
                      ├──▶ degraded
                      ├──▶ failed
                      ├──▶ skipped
                      └──▶ canceled
```

| 值 | 已实现？ | 说明 |
|---|---|---|
| `pending` | 计划 | 已排程未开始（`recipe_steps` 有该值） |
| `running` | 计划 | 开始（当前只写终态） |
| `ok` | **已实现** | `execute.py::NodeResult.status` |
| `degraded` | 已实现 | 按 `on_failure.action=degrade` |
| `failed` | 已实现 | 其它失败 + 越级 Claim |
| `skipped` | 已实现 | `when_false:<name>` / `stopped_by_previous_failure` |
| `canceled` | 计划 | 取消时未开始/未完成 |

**合法迁移**：`pending→running→{ok,degraded,failed,skipped}`；`pending→skipped`（`when` 假 / 上游失败）；
`pending|running→canceled`；终态不可再变（除 `degraded→failed` 由重试升级，计划）。

### 5.6 harness job 状态

**两层表达**（plan §11 的 5 值 `status` + §12 的 `steps[]`，合起来才够排障）：

```
status:  queued ──▶ running ──┬──▶ succeeded ──▶ applied
                              ├──▶ failed
                              └──▶ canceled
queued|running ──(expires_at 到期)──▶ expired
succeeded ──(expires_at 到期未 apply)──▶ expired

stage（running 时的游标）:
  queued → read_ir → generate_patch → validate → dry_run → diff → done
```

| `status` | 说明 | 允许的下一步 |
|---|---|---|
| `queued` | 已受理，后台线程未取 | `running`、`canceled`、`expired` |
| `running` | 正在跑阶段流水线；细看 `stage` + `steps[]` | `succeeded`、`failed`、`canceled` |
| `succeeded` | 补丁可应用；`proposed_version` 已填 | `applied`、`expired` |
| `failed` | 任一步失败；`error_code` 必填 | 终态 |
| `canceled` | 用户取消（仅未 apply 前） | 终态 |
| `expired` | 超 TTL（24h） | 终态 |
| `applied` | 已落成新版本（`applied_version` 非空） | 终态 |

| `stage` | 做什么 | 失败 → |
|---|---|---|
| `read_ir` | 读 `playbook_versions.ir_json` + 校验 `base_semantic_hash` | `failed` + `playbook_stale_draft` 语义的 `stale_base` |
| `generate_patch` | 模型只输出 JSON `{ops, summary}`；不接触文件系统 | `failed` + `model_error` / `invalid_patch` |
| `validate` | `apply_ops_in_memory` + `validate_flow` + `sop_lint` + 双语/高风险扫描 | `failed` + `invalid_patch` / `validation_failed` |
| `dry_run` | `compile_flow` + 成本/预算估算 + 节点 health（零 token） | `failed` + `budget_exceeded` / `capability_gap` |
| `diff` | 生成语义 diff + `high_risk[]` + `proposed_version` | `failed` + `internal_error` |
| `done` | 五步全过，`status=succeeded` | — |

**终态**：`failed`、`canceled`、`expired`、`applied`。
**plan 拼写差异**：plan §11 写 `queued → running → succeeded|failed|cancelled`；本设计用
`canceled`（单 l，与 `recipe_runs`/`run_record` 词表一致）、并把 `applied`/`expired` 作为
apply 与 TTL 的必然状态补上——见 §9 C-20。

### 5.7 eval 状态

```
queued ──▶ running ──┬──▶ succeeded        （含 unverified=1 的"跑完但无 GT"）
                     ├──▶ failed
                     └──▶ canceled
```

| 值 | 终态 | 说明 |
|---|---|---|
| `queued` / `running` | 否 | — |
| `succeeded` | 是 | 所有样本跑完（`ok`/`skipped`/`degraded`）；`skipped`/`degraded` 数要在 `metrics_json` 计数 |
| `failed` | 是 | 样本运行 fatal 数 > 0 且无兜底；或全部样本失败 |
| `canceled` | 是 | 用户取消 |

**「没有 GT」不是状态，是标注**（与 plan §11 的 4 值状态一致）：

| 表达 | 列 | 含义 |
|---|---|---|
| 数据集未标注 | `playbook_datasets.gt_status='missing'` | 入口门禁：`POST /evals` 未带 `allow_unverified` → 422 `insufficient_gt` |
| 本次评测未验证 | `playbook_eval_runs.unverified=1` | 响应必须给 `unverified:true` + `metrics.unverified_reason` |
| 指标不可给 | `metrics_json.accuracy=null` | **不得**用 recall 冒充 accuracy；不得显示"通过" |

> 早期草案把 `insufficient_gt` 当第 6 个状态；已按 plan §11 收敛为 4 值 + 标注位。
> 错误码 `insufficient_gt`（422）仍然保留——那是**入口拒绝**，不是运行状态。

### 5.8 跨表词汇映射（**必须统一**，否则前端两个视图各说各话）

| 概念 | `recipe_runs.status` | `execute.py::NodeResult.status` | `recipe_steps.status` | `run_record`（agent） |
|---|---|---|---|---|
| 完成 | `succeeded` | `ok` | `succeeded` | `completed` |
| 降级 | `degraded` | `degraded` | `degraded` | `degraded` |
| 失败 | `failed` | `failed` | `failed` | `failed` |
| 跳过 | —（不设 run 级） | `skipped` | `skipped` | — |
| 取消 | `canceled` | `canceled`（计划） | — | `canceled` |
| 待确认 | `awaiting_confirmation` | — | — | — |
| 重规划 | `replanned`（Recipe 既有） | —（记 `plan_revised` 事件） | — | — |

> 已知不一致：`ok` vs `succeeded`（execute.py vs recipe_steps）。**API 层统一输出
> `succeeded`**，在响应里把 `ok` 映射过去；`playbook_eval_samples.status` 因此也用
> `ok` 之外的词表——本设计选 `ok`（保留源语义）并在文档里注明映射，避免二义。

---

## 6. trace 事件目录

### 6.1 前置条件：事件类型白名单（**当前缺**）

`agent/run_events.py:10-19` 的 `EVENT_TYPES` 是**硬白名单**，不在表里的类型 `append()` 直接
`ValueError`（AGENTS.md 记录过：首次用自定义 `tool_evidence` 导致 500）。当前已含：

```
plan_recorded  plan_revised  plan_executed  memory_reuse
run_accepted  run_confirmed  run_completed  run_degraded  run_failed  run_cancelled  …
```

**缺**：`node.started`、`node.finished`、`node.degraded`、`deviation`、`flow.finished`、
`eval.started`、`eval.sample_finished`、`eval.finished`、`claim.ceiling_rejected`。
→ 必须在 `EVENT_TYPES` 补齐（代码改动，**不在本文件的两个交付里**），否则 FR-027 无法落地。

同样，`SAFE_PAYLOAD_KEYS`（`run_events.py:28-42`）会**静默丢弃**不在白名单的 payload 键。
需要补：`ir_hash`、`flow_id`、`flow_version`、`eval_id`、`sample_id`、`metrics`、`claim_level`、
`node_type`、`latency_ms`、`deviations`、`covered_ranges`、`unwatched_ranges`、`budget`。

### 6.2 事件表

| # | type | 触发点 | payload（键 → 语义） | 频率 | 状态 |
|---|---|---|---|---|---|
| 1 | `plan_recorded` | agent 面生成计划后 | `plan_version`、`scene`、`steps[]`、`planned`、`tool`、`source`、`honored`、`ir_hash` | 每 run ≥1（agent 面） | 类型已实现；`ir_hash` 键待加白名单 |
| 2 | `node.started` | 节点开始执行 | `node_id`、`node_type`、`status="running"`、`tool`、`reason` | 每节点 1 | **计划**（类型缺失） |
| 3 | `node.finished` | 节点结束（终态） | `node_id`、`status`（`ok/degraded/failed/skipped`）、`cost`、`frames_observed`、`progress`、`latency_ms`、`code` | 每节点 1 | **计划** |
| 4 | `node.degraded` | 三态降级（可伴随 #3） | `node_id`、`status="degraded"`、`code`∈`unavailable/not_found/timeout/parse_error/budget_exceeded/handler_missing`、`reason` | 0..n（每节点 ≤1） | **计划** |
| 5 | `plan_executed` | 计划执行完/偏离结算 | `planned`、`actual`、`honored`、`plan_version`、`affected_node_ids` | 每 run 1（agent 面） | 已实现（键已白名单） |
| 6 | `plan_revised` | 触发重规划 | `plan_version`、`reason`、`rounds`、`affected_node_ids`、`next_cursor` | 0..N（N ≤ 声明上限） | 已实现 |
| 7 | `deviation` | agent 偏离允许范围 | `node_id`、`action`（`window/tool/order`）、`reason`、`kept_windows`、`dropped_windows`、`honored` | 0..n | **计划** |
| 8 | `flow.finished` | 流程终态 | `status`、`cost`、`progress`、`execution_status`、`ir_hash`、`budget` | **每 run 恰好 1，必须是最后一个** | **计划** |
| 9 | `eval.started` | 评测开始 | `eval_id`、`sample_id`（空）、`status="running"`、`sample_total` | 每 eval 1 | **计划** |
| 10 | `eval.sample_finished` | 单样本结束 | `eval_id`、`sample_id`、`status`、`claim_level`、`latency_ms`、`cost`、`code` | 每样本 1 | **计划** |
| 11 | `eval.finished` | 评测结束 | `eval_id`、`status`、`metrics`、`unverified`、`sample_done` | 每 eval 1，最后 | **计划** |
| 12 | `claim.ceiling_rejected` | 越级 Claim | `node_id`、`claim_id`、`status`（原想写的级别）、`code="claim_ceiling_exceeded"`、`reason` | 0..n | **计划** |

### 6.3 顺序与完整性约束

1. `seq` 在 `run_id` 内单调递增，由 `SELECT MAX(seq)` 在同一事务内分配（既有实现）；
   **不允许**客户端指定 seq。
2. `plan_recorded` 必须早于任何 `node.started`；`plan_executed` 必须晚于最后一个 `node.finished`。
3. 每个 `node_id`：`node.started` 恰 1 次，且早于其 `node.finished`/`node.degraded`；
   终态事件（`node.finished`）每节点恰 1 次。
4. `plan_revised` 之后允许出现新的 `node.started`（重规划扩展窗口），但 `node_id` 不得新增
   （FR-024：新增节点/工具必须拒绝并记 `claim.ceiling_rejected` 或 `deviation` + 拒绝）。
5. `flow.finished` 恰好 1 次且是最后一个事件；`eval.finished` 同理。
6. 取消：`run_cancelled` 之后只允许 `flow.finished(status="canceled")`。
7. **pipeline 面**没有 `plan_recorded`：缺失表示「无计划」，不是「计划丢了」；
   前端必须按 `face` 区分（`recipe_runs.face`）。

### 6.4 可回放要求（SC-004：可回放率 100%）

- 只靠事件流即可重建：节点状态序列、计划 vs 实际、成本累计、覆盖区间、降级清单；
  **不依赖** `agent_run_records.record_json` 等快照。
- 首个事件（`plan_recorded` 或第一个 `node.started`）与 `flow.finished` 都必须带
  `ir_hash` + `flow_id` + `flow_version`；回放前先校验三元组一致，不一致明确报
  `ir_hash_mismatch`（不得静默重放）。
- 帧区间必须给**起止秒**（`covered_ranges`/`unwatched_ranges`），不得只给帧数。
- 事件 payload **不得**含：密钥、URL 里的 token、base64 图像、完整提示词原文
  （只允许提示词版本号）、`password`/`api_key` 字段。
- 回放必须能回答 `unwatched_ranges`：缺失即视为覆盖声明不完整（SC-004 计入失败）。

### 6.5 两种读取方式（与既有 `/api/agent/runs/{id}/events` 一致）

| 客户端 `Accept` | 返回 | 说明 |
|---|---|---|
| 显式 `text/event-stream` | SSE 流（`id: <seq>`、`event: <type>`、`data: <json>`） | 支持 `Last-Event-ID` / `after_seq` 续传；`Cache-Control: no-store`、`X-Accel-Buffering: no` |
| 其它（含 `*/*`） | JSON 快照 `{items[], next_after_seq, terminal}` | **默认分支**；避免浏览器 `fetch` 默认 `*/*` 落到永不结束的流（2026-11-01 已修的同类事故） |

---

## 7. 不变量与门禁

### 7.1 Claim 上限强制（FR-011/FR-015）

| 层 | 规则 | 状态 |
|---|---|---|
| schema | `claim_ceiling=confirmed` 必须有 measurement 节点 + `measurement` 在 required_evidence + `fine_coverage_for_confirmed` | 已实现 |
| 校验 | `validate.py` 双重检查 + `lint.py` 覆盖下限 | 已实现 |
| 运行时 | `claim.emit` 节点拒绝越级，抛 `ClaimCeilingExceeded`，节点 `failed` 且强制 stop | 已实现 |
| 运行时 | 越级要写 `claim.ceiling_rejected` 事件 | **计划** |
| agent 面 | `face=agent` 时上限强制降为 `suspected`（不信任 IR 声明的 `confirmed`） | **计划** |

**agent 面降级不是可选优化**：spec US3 明确「agent 自由循环最高只到 `suspected`/`observation`」。
实现方式：`agent_binding` 计算 `effective_ceiling = min(ir.claim_ceiling, "suspected")`，
并把 `effective_ceiling` 写进运行记录与事件 payload（不得只写 IR 原值）。

### 7.2 任务 pin（FR-022/FR-035）

- 提交时写死 `(flow_id, flow_version, ir_hash, claim_ceiling, face)` 到 `recipe_runs`。
- 执行**只读** `playbook_versions.ir_json WHERE semantic_hash = ir_hash`，不读最新草稿，不读 `playbook_live`。
- 运行中发布/回滚/影子**不影响**该 run；回滚只改 `playbook_live`。
- 找不到 pin 的 `ir_hash` → 失败码 `playbook_version_gone`（不是 `not_found`，不是「未检出」）。

### 7.3 租户隔离（FR-037 / 宪法「租户隔离」）

| 对象 | 作用域 | 查询条件 |
|---|---|---|
| `playbook_versions`（内置） | 全局只读 | `tenant_id = ''`，任何租户可读 |
| `playbook_versions`（租户） | 租户 | `tenant_id = <p.tenant_id>` |
| `playbook_live` | 租户 | `tenant_id = <p.tenant_id>`（内置行 `''`） |
| `playbook_harness_jobs` | **内容级**：租户 + 用户 | `tenant_id = ? AND user_id = ?` |
| `playbook_datasets` / `samples` | 租户（配置级） | `tenant_id = ?` |
| `playbook_eval_runs` | **内容级** | `tenant_id = ? AND user_id = ?` |
| `recipe_runs`（Playbook 运行） | **内容级** | `tenant_id = ? AND user_id = ?` |

- **跨租户或不存在的 404 同形**：一律 `{"error":{"code":"not_found",…}}`，
  **不**返回 403（403 只表示「同租户内角色不足」，会泄露对象存在性）。
- 内置 IR 的 404 也用同一形状（`playbook_not_found` 内部码，对外 `not_found`）。
- 数据集引用视频必须校验 `videos.tenant_id`；引用他人 `video_id` → 422 `invalid_input`（不提「存在」）。

### 7.4 幂等

| 场景 | 机制 | 冲突 |
|---|---|---|
| `POST /runs`、`POST /evals`、`POST /harness/instructions`、`POST /publish`、`POST /rollback` | `Idempotency-Key`（1–128 字符） | 同 Key 不同请求体 → 409 `idempotency_conflict` |
| 同 Key 同请求 | 返回首次结果 + `idempotent_replay: true` | — |
| 重复发布同一 `(flow_id, version)` | 天然幂等（指针已在位）→ 200 + `already_published: true` | — |
| 重复应用同一 job | `status='applied'` → 409 `job_already_applied` | — |

复用既有 `platform/idempotency.py`（`key_problem` / `lookup` / `remember`），不新建表。

### 7.5 乐观锁（`semantic_hash` / `layout_hash`）

- `GET /api/playbooks/{flow_id}` 返回 `ETag: "<semantic_hash>"`（draft 视角）。
- `PUT /draft` **必须**带 `If-Match`：
  - 缺失 → 428 `precondition_required`（**不**静默覆盖）；
  - 不匹配 → 409 `playbook_stale_draft`，`details.current_semantic_hash` 给当前值；
- 布局变化（只移动节点）→ 只改 `layout_hash`，`semantic_hash` 不变 → **不产生新版本**（spec Edge Cases）。
- 语义变化 → `semantic_hash` 变 → 必须落新 `playbook_versions` 行（`version` 由 author 给，
  服务端校验「新版本号 > 当前最大版本」，否则 409 `version_not_increasing`）。
- harness `apply` 用 `base_semantic_hash` 做同样的 CAS（见 `playbook-api.md` §12）。

### 7.6 缓存键（FR-021 / SC-008）

```
cache_key = sha256(
  "playbook-cache@1" | tenant_id | flow_id | flow_version | ir_hash
  | node_id | node_type + "@" + node_version | params_hash | input_hashes
)
params_hash  = sha256(canonical_json(node.params + node.model.model_dump()))
input_hashes = 有序 [(port, sha256(上游输出 canonical_json)), ...]
```

| 规则 | 说明 |
|---|---|
| 只在 `descriptor.deterministic == True` **且** `node.model.deterministic == True` 时写/读 | 模型节点**永不**复用 |
| 不跨租户、不跨 flow、不跨 `ir_hash` | `tenant_id` 与 `ir_hash` 都在键里 |
| 不缓存含绝对路径/时间戳的输出 | 输出进入 `input_hashes` 前先去这些字段 |
| 命中必须记 `node.finished.payload.reason="cache_hit"` | 可回放时能解释「为什么这么快」 |
| 模型节点必须记 `model_name` / `prompt_version` / `seed` | FR-021；缺一即视为未标注 |

### 7.7 双语（FR-038 / SC-010）

- IR 里所有用户可见文本都是 `LocalizedText`（zh/en 各自 `min_length=1`）。
- 发布门禁新增 lint error `i18n_missing`（计划）：`display_name`/`description`/`rationale`/
  `acceptance`/`on_failure.label`/`negatives`/`known_limits` 任一只有一种语言 → 阻止发布。
- 错误与提示：`ApiError` 的 `detail_zh` + `detail_en` 同批给；`messages.py` 的 `ERRORS` 缺新码
  必须补（否则界面显示裸码，`t_error` 只回退到码本身）。
- `changelog_json` 必须含 zh/en；`summary_zh/summary_en` 缺 en 时前端标「未翻译」，不得静默用 zh 冒充。

### 7.8 审计与高风险确认（FR-033）

**高风险参数清单**（改动必须显式确认并记 before/after）：

| 参数路径 | 为什么高风险 |
|---|---|
| `claim_ceiling` | 直接决定能不能说 `confirmed` |
| `evidence_contract.min_coverage` / `fine_coverage_for_confirmed` / `negative_findings` | 证据门槛 |
| `budgets.*`（放宽方向） | 成本/时延失控 |
| `model.tier`、`model.tool_allowlist` | 模型能力与工具边界 |
| `nodes[].params` 中的区域/阈值/采样率（`zone.*`、`thresholds.*`、`fps`、`min_dwell_s`） | 检出与误报 |

**确认流程**（与 plan §12 的 `confirm_high_risk` 对齐：**布尔确认是必需**，token 是可选加强）：

1. 预览（`POST /validate`、`POST …/variants`、`GET …/harness/jobs/{id}`）返回
   `confirmations: [{path, before, after}]`——把"会改什么"摊开，这就是确认的依据。
2. 写入时（`PUT /draft`、`…/harness/jobs/{id}/apply`、`…/publish`）必须显式
   `confirm_high_risk: true`（header `X-Playbook-Confirm: 1` 亦可）；服务端把提交的
   `confirmations[].path` 集合与**当前 diff** 逐路径比对，不一致 → 拒绝（防伪造）。
3. 缺确认 → `422 high_risk_confirmation_required`，`details.confirmations` 列出必须确认的路径。
4. 通过后写 `playbook_audit(action='high_risk_confirmed')`：
   `before_json/after_json` 存前后值，`before_hash/after_hash` 存语义哈希，
   `detail_json` 存 `{paths, reason, actor, at}`。
5. 同时写通用 `audit` 表（`action='playbook_high_risk_confirm'`），保证运维在既有审计页可见。

**可选加强**：逐路径 token（服务端临时表，TTL 10 min，绑定
`tenant_id + flow_id + version + semantic_hash + path`）。v1 不要求；上线前不得以"有 token"为由
放行未带布尔确认的请求。

**审计覆盖（必须写）**：draft 保存、校验通过/失败、dry-run、合成（文本/文档/视频）、变体、
harness 发起/应用/取消、发布/回滚/影子、数据集增删、评测发起/取消、版本 purge。

### 7.9 保留与清理（汇总）

| 表 | 行保留 | 大字段 | 物理删除 |
|---|---|---|---|
| `playbook_versions` | 永久 | `ir_json` 永久 | 仅 admin + 审计 |
| `playbook_live` | 永久 | — | 不删 |
| `playbook_harness_jobs` | 180 天 | `patch_json`/`diff_json`/`issues_json` 30 天清空 | 到期批删 |
| `playbook_datasets` | 软删除；归档 180 天 | — | 归档后可删 |
| `playbook_dataset_samples` | 随数据集 | `expected_json` 随行 | 随数据集 |
| `playbook_eval_runs` | 永久 | `metrics_json` 永久 | 不删 |
| `playbook_eval_samples` | 365 天 | `metrics_json` 90 天清空 | 到期批删 |
| `playbook_audit` | 730 天 | — | 到期批删（先归档） |
| `recipe_runs`（Playbook 运行） | 沿用现有租户保留策略（`tenants.retention_days`） | `deviations_json` 随行 | 沿用现有清理 |

清理器必须是**独立后台任务**（不在请求路径里），每批 ≤ 500 行，失败只记日志不回滚业务。

---

## 8. 已实现 / 计划 对照表

| 能力 | 当前状态 | 证据 / 缺口 |
|---|---|---|
| `PackFlow@1` IR 模型 + JSON Schema | **已实现** | `scenario/playbooks/schema.py`；`contracts/packflow.schema.json` |
| `semantic_hash()`（排序 + 紧凑 + 中文稳定） | **已实现** | `schema.py::PackFlow.semantic_hash`；`tests/unit/test_playbook_hash.py`（tasks T016） |
| `validate_dag` / 拓扑序 | **已实现** | `schema.py::validate_dag` |
| 6 份内置 IR（YAML） | **已实现** | `scenario/playbooks/builtin/*.yaml`（6 个文件） |
| Playbook loader（内置 + 包内相对路径 + 逃逸拒绝） | **已实现** | `scenario/playbooks/loader.py::load_builtin/load_from_pack` |
| 节点注册表 + 16 个内置节点 | **已实现** | `capabilities/nodes.py::register_builtin_nodes` |
| 节点 handler 注册表 | **骨架** | `capabilities/node_adapters.py`（`_HANDLERS` 为空，执行得 `handler_missing`） |
| `validate_flow` 六段校验 + 结构化 `Issue` | **已实现** | `agent/playbook/validate.py`、`errors.py` |
| SOP lint（12 条规则） | **已实现** | `agent/playbook/lint.py` |
| 编译器（拓扑/分层/预算展开） | **已实现** | `agent/playbook/compile.py` |
| 最小解释执行器（线性 + 失败三态 + `when` + Claim 上限） | **已实现** | `agent/playbook/execute.py` |
| 分支/枚举分支/有界循环/checkpoint/取消 | **未实现** | tasks T031 未勾 |
| 预算强制（cost/wall/frames/calls） | **未实现** | 执行器不读 `budgets` |
| 内容寻址缓存 / 重放 | **未实现** | tasks T033 未勾；§7.6 是设计 |
| `skill.*` 接真实管线 + golden 等价 | **未实现** | tasks T017–T024 未勾 |
| `PackManifestV2.playbook_ref` / `agent_policy_ref` | **未实现** | `packs/contract.py` 无该字段（§9 C-01） |
| V21 迁移（8 张表 + 7 个增列） | **未实现** | `migrations.py` 最高 V20 |
| `/api/playbooks/*`（30 个端点） | **未实现** | `platform/agent_api.py` / `app.py` 无该前缀 |
| 版本/发布/回滚/影子表与指针 | **未实现** | 无 `playbook_versions` / `playbook_live` |
| 数据集 / 评测表 | **未实现** | 无 `playbook_datasets` / `playbook_eval_*` |
| harness 作业（一句话改 IR） | **未实现** | 无 `playbook_harness_jobs`；023 的同类能力只作用于 Recipe |
| trace 事件（`node.*` / `flow.finished` / `deviation` / `eval.*`） | **未实现** | `run_events.EVENT_TYPES` 缺 6+ 类型（§9 C-08） |
| `plan_recorded` / `plan_revised` / `plan_executed` 事件 | **已实现**（026） | `run_events.EVENT_TYPES` 已含；`agent/reasoning` 已发 |
| 023 Recipe 图编辑（rename/set/add/remove/reorder） | **已实现** | `agent/recipes/patch.py`；`/api/recipes/{id}/graph/*` |
| 023 Recipe 版本 / 回滚 | **未实现** | 只有 overrides 覆盖文件，无版本表 |
| agent 侧 Playbook 绑定（计划/工具白名单/偏离） | **未实现** | tasks T036–T039 未勾 |
| 合成（文本/文档/示例视频 → 草稿 IR） | **未实现** | tasks T041–T046 未勾 |
| CLI `panoptes playbook *` | **未实现** | `src/panoptes/cli.py` 无 `playbook` 子命令 |
| Web `web/playbook.html` | **前端演示**（未接后端） | `specs/030-scenario-playbook/design/design.md` §0 |

---

## 9. 事实冲突清单（供 lead 汇总）

> 编号 `C-xx` 在 `contracts/playbook-api.md` 里会被引用；修改任一条前先确认不破坏既有契约。

| 编号 | 冲突 | 事实 | 本设计的处理 |
|---|---|---|---|
| **C-01** | 029 没有 `playbook_ref` / `agent_policy_ref` | `packs/contract.py::PackManifestV2` 字段表完整读过，无这两个字段；`packs/loader.py` 也无 playbook 感知。spec FR-043/FR-044 说「030 MUST 增」，是**计划**不是现状 | 标 `计划`；V21 不依赖它（内置用 `builtin:<pack_id>`，外部包用包内相对路径） |
| **C-02** | V21 不存在 | `migrations.py` 最高 **V20**（`pack_installations`），V18/V19 是空号（017 只有设计） | 本设计就是 V21；顺延不复用空号 |
| **C-03** | V20 的 PG 分支会 KeyError | `migrations.py:1279` 用 `"postgres"`，而 `db.py:412` 的 `dialect` 取值是 `"postgresql"`；`apply()` 里 `V20_TABLES[db.dialect]` | V21 用 `"postgresql"`；**顺手修 V20**（独立小修，需在 tasks 里加一条） |
| **C-04** | `/api/playbooks/*` 完全不存在 | `agent_api.py` / `app.py` 只有 `/api/recipes/*`、`/api/capabilities/*`、`/api/agent/*` | 30 个端点全部标「未实现（本 plan）」 |
| **C-05** | spec/plan 有 `edges`，IR 无 | `schema.py::PackFlow` 无 `edges`；边由 `needs` 派生（`validate_dag`） | 不新增字段；文档说明派生关系 |
| **C-06** | FR-003 触发谓词、FR-007 `condition`、flow 级 `model_policy` 缺失 | `SceneSpec` 只有标签；`FailurePolicy` 只有 `action`；`ModelPolicy` 只在节点级 | 标 `计划`（§2.4/§2.9/§2.1） |
| **C-07** | `agent-policy.schema.json` 的「模型是源」不成立 | 该文件**已存在**（2026-11-04 补口生成，`PlaybookAgentPolicy@1`）；但 `scripts/export_playbook_contracts.py` 只导出 `packflow.schema.json` + `node-descriptor.schema.json`，**没有** agent-policy；`src/` 里也搜不到对应 pydantic 模型 | 标「文件已存在 / 生成链未闭环」：要么补 `AgentPolicy` 模型 + 导出入口，要么在脚本注释写明它是手写契约；**不得**写「由模型导出」 |
| **C-08** | trace 事件类型白名单缺 6+ 项 | `run_events.EVENT_TYPES` 无 `node.*` / `flow.finished` / `deviation` / `eval.*` / `claim.ceiling_rejected`；`SAFE_PAYLOAD_KEYS` 还会静默丢 payload 键 | 标 `计划`；实现前必须先扩白名单，否则 500（有历史事故） |
| **C-09** | ~~plan.md `UNIQUE(flow_id, version)` 缺租户~~ | **已消解**：plan.md 2026-11-04 修订后 §11 写作 `(tenant_id, flow_id, version)` 唯一 | 本设计与 plan 一致：`UNIQUE(tenant_id, flow_id, version)`，内置行 `tenant_id=''` |
| **C-10** | 错误信封不是扁平 `{code, detail_zh, …}` | 实测 `_error_response`（`app.py:3261-3277`）输出 `{"error":{code,message,request_id,lang,detail_zh,detail_en,details}}` | API 契约按**实测嵌套**写；扁平写法只作字段映射说明 |
| **C-11** | node 状态词表不一致 | `execute.py` 用 `ok`；`recipe_steps` 用 `succeeded`；`run_record` 用 `completed` | §5.8 给映射表；API 统一输出 `succeeded` |
| **C-12** | tasks.md 的任务覆盖与本设计不是 1:1 | tasks.md 2026-11-04 已补 T061–T097；其中 T061 把 T014 的 V21 扩到全 8 表（与本文件一致）、T062 存储层、T074/T075 补丁与 harness、T081/T082 评测、T086/T087 发布回滚影子 | 本文件是 T061 的 DDL 依据；**仍缺**端点任务：`POST /api/playbooks`、`PUT …/draft`、`GET …/diff`、`synthesize`、`variants`、`runs` 读/取消、CLI |
| **C-13** | 用户角色词表两套 | `db.py:46` 注释是 `platform_admin｜tenant_admin｜member`；`agent_api.py:1335` 等路由却判断 `{platform_admin, admin, owner}`（实际只对 `platform_admin` 生效） | API 契约按**真实词表**写；author/reviewer 映射到 `tenant_admin`/`member` + 计划中的 `playbook_roles` 表 |
| **C-14** | `checkpoint` / `budgets` / `tool_allowlist` 是「有字段无行为」 | `execute.py` 不消费 `checkpoint`、不读 `budgets`、不校验 `tool_allowlist` | 表里逐项标「字段已实现 / 行为计划」，不写成已生效 |
| **C-20** | `canceled` vs `cancelled` 拼写 | plan §11 写 `cancelled`；`recipe_runs`/`run_record._TASK_TO_RUN_STATUS` 用 `canceled` | 存库统一 `canceled`（§5.4/§5.6 已注明）；界面可译「已取消」 |
| **C-21** | eval 状态值数量 | plan §11 = 4 值（`queued/running/succeeded/failed`）；本文件早期草案 6 值（多 `canceled`/`insufficient_gt`） | 已收敛：状态 4 值 + `canceled`（用户取消必然存在）；**无 GT 改为标注位** `gt_status='missing'` + `unverified=1`（§5.7） |
| **C-22** | 错误信封：plan 摘要写扁平、实现是嵌套 | plan §B13 写 `{code, detail_zh, detail_en, details}`；`app.py::_error_response` 实际输出 `{"error":{code,message,request_id,lang,detail_zh,detail_en,details}}` | 契约按**实现**写（`playbook-api.md` §1.5）；plan 的写法视为"字段清单"而非 JSON 形状。改实现会破坏 003 全部错误响应 |
| **C-23** | plan §11 数据模型摘要列名与本 DDL 有 5 处差异 | 见 §4.2.9 映射表（`live.version`、`datasets.group`、`unverified_json`、`trace_run_id`、`before_json/after_json`） | 以本文件为细节源；PR 中说明差异，不静默改名 |
| **C-24** | plan §12 的 harness 字段 vs 早期草案 | plan 用 `instruction` / `steps[]` / `proposed_version` / `confirm_high_risk` / `hjb_` 前缀；草案用 `text` / `stage` 多值 / `result_version` / token / `hbj_` | 已全部按 plan 对齐（§4.2.3/§5.6/§7 章）；`playbook-api.md` §7.0 记了差异 |

---

*下一份：`contracts/playbook-api.md`（30 个端点、错误信封、harness 补丁协议、CLI、与 023 的关系）。*
