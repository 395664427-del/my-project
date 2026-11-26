# Implementation Plan: 030 场景 Playbook 与动态工作流（SOP 执行层）

**Branch**: `030-scenario-playbook` | **Date**: 2026-11-04 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `/specs/030-scenario-playbook/spec.md`

**Companion artifacts**:
[research.md](./research.md) · [data-model.md](./data-model.md) · [contracts/](./contracts/) ·
[quickstart.md](./quickstart.md) · [design/design.md](./design/design.md) ·
[design/frontend-spec.md](./design/frontend-spec.md) · [design/flows.md](./design/flows.md) ·
[design/flows.html](./design/flows.html) · [tasks.md](./tasks.md)

---

## 1. 交付物总览

| 类别 | 产物 | 说明 |
|---|---|---|
| 语义源 | `scenario/playbooks/schema.py` + 6 份 `builtin/*.yaml` | `PackFlow@1`，唯一可执行语义源 |
| 能力面 | `capabilities/nodes.py` + `node_adapters.py` | 16 个节点描述符；handler 注册 |
| 运行时 | `agent/playbook/*` | 校验 / lint / 编译 / 解释 / agent 绑定 / trace / 合成 / harness |
| 平台面 | `platform/playbooks_api.py` + V21 迁移 | 30 个 `/api/playbooks/*` 端点 |
| 包契约 | `packs/contract.py` 增量 | `playbook_ref` / `agent_policy_ref`（可选） |
| 前端 | `web/playbook.html` + `views/playbook.js` + `playbook.css` | 流程 / 讲解 / 校验 / 数据集 / 版本 / 运行 |
| 契约 | `contracts/*.json` + `contracts/playbook-api.md` | IR / 节点 / agent policy / HTTP |
| 图 | `design/flows/*.mmd|.svg|.png` + `flows.html` | 13 张流程图，archify 浅色 |
| 验证 | `quickstart.md` + `tests/**` + `docs/playbook/` | 可复现的验收路径与评测记录 |

---

## 2. Summary

把「技能包」从 029 的**可安装声明**升级为**可执行、可解释、可监控、可发布的 SOP**：一份 `PackFlow@1`
IR（场景/步骤/顺序理由/验收/失败处置/监控），三种执行物化（`pipeline` / `workflow` / `agent`），
统一的证据契约与 **Claim 上限**（`confirmed` 只能来自测量/确定性路径，agent 最高 `suspected`），
以及「文本 / 文档 / 示例视频 → 草稿 IR」的作者化闭环和「聊天指令 → IR 补丁 → 校验 → dry-run → 版本」
的 harness。

技术路径六步：

1. **立 IR**（已落地）：`schema.py` 定义 `PackFlow@1`，`extra="forbid"`，导出 JSON Schema；6 份内置 YAML。
2. **立节点**（已落地）：`capabilities/nodes.py` 注册 16 个节点（类型化端口、成本档、L 档、确定性、失败语义、健康）。
3. **包住现有技能**（部分）：6 个 `skill.<pack_id>` 不透明节点；真实 handler + 6 段 golden 等价未接。
4. **立运行时**（部分）：校验 / lint / 编译 / 最小解释器 / Claim 上限已落地；分支 / 循环 / checkpoint / 缓存未做。
5. **接平台与前端**（未落地）：`/api/playbooks`、V21、harness 作业、版本 / 发布 / 影子、数据集评测；页面目前是演示数据。
6. **开作者化**（未落地）：文本 / 文档 / 视频合成、人审 + dry-run + shadow 门禁。

**不做**：不新增视频理解能力；不重写 P0–P6；不执行任意代码 / HTTP / 文件写；不自动发布候选 IR；
不把开放式 agent 调查做成可编辑流程（只读回放）。

---

## 3. 技术上下文

**Language / Version**：Python 3.11；前端零构建 ES module（无框架、无打包）。

**Primary Dependencies**：pydantic v2、PyYAML、FastAPI、SQLite（生产可换 Postgres）；
复用 029 `PackManifestV2` / `pack_installations`、023 Recipe 图补丁、022/024/026/027/028 agent 工具。
**不新增第三方依赖**（mermaid CLI 只用于文档出图，不进运行时）。

**Storage**：
- V21 新表：`playbook_versions`、`playbook_live`、`playbook_harness_jobs`、`playbook_datasets`、
  `playbook_dataset_samples`、`playbook_eval_runs`、`playbook_eval_samples`、`playbook_audit`。
- `recipe_runs` 增列：`flow_id / flow_version / ir_hash / claim_ceiling / deviations_json / face / eval_run_id`。
- 内置 IR 落 `scenario/playbooks/builtin/`；外部包 `playbook.yaml` 随包制品落 `var/packs/<tenant>/<pack_id>/<version>/`。

**Testing**：pytest（unit / contract / integration）；mmdc 校验图；`python web/tools/smoke.py`。

**Target Platform**：5 个部署 profile 一致；edge 下测量节点本地跑，语义节点可缺席（`unavailable`，不得改用云）。

**Project Type**：单仓库多模块（引擎 + 平台后端 + Web）。

**Performance Goals**：IR 校验 P95 ≤ 50 ms（≤60 节点）；dry-run（零模型调用）P95 ≤ 200 ms；
图布局 ≤ 16 ms（60 节点）；harness 作业首阶段（read_ir）≤ 300 ms；单页首屏 ≤ 1.2 s（本地）。

**Constraints**：IR 确定性加载（同文件同语义哈希）；`confirmed` 只能来自测量/确定性路径；
agent 不得新增节点/工具；预算硬上限；文本视图由 IR 生成；跨租户同形 404；双语完备。

**Scale / Scope**：6 个内置包 + 外部包（按租户）；单 Playbook ≤ 60 节点、≤ 3 层子流程；
单次运行 ≤ 声明预算；数据集 ≤ 500 样本 / 评测。

---

## 4. Constitution Check

*GATE：Phase 0 前已通过；Phase 1 设计后复检。*

| 原则 | 本特性的落实 | 结论 |
|---|---|---|
| **I 证据链优先** | 证据契约 / `claim_ceiling` / confirmed 精看覆盖 / 测量与语义冲突并列 | ✅ 强化 |
| **II 免费信号先行** | IR lint 强制 L0 先于模型节点；`skill.*` 内部保留既有 L0；`uses_free_signals` 由 029 携带 | ✅ 强化 |
| **III 测量/语义分离** | 节点 `layer` 必填；测量层只出数值，语义层只出判断；`confirmed` 只走测量/确定性路径 | ✅ 强化 |
| **IV 双语完备** | IR 名称/场景/步骤/验收/失败/报告与全部新增 UI 字符串 zh/en；缺翻阻止发布 | ✅ 强化 |
| **V 诚实降级** | `unavailable / not_found / degraded / budget_exceeded` 四态分离；降级写报告与 trace | ✅ 强化 |
| **VI 对照组与回归** | 6 段 golden diff；合成候选留出视频 dry-run；提示词/模型/参数变更附 GT 对比 | ✅ 强化 |
| **VII 场景包边界** | IR 在 `scenario/playbooks/`；节点在 `capabilities/`；运行时在 `agent/playbook/`；不改 P0–P6 | ✅ 一致 |
| **VIII 凭证纪律** | 节点参数只引用凭证别名；IR / trace / 日志不出现明文；dry-run 不读密钥 | ✅ 强化 |
| **IX 不以档位拒绝** | 显式更深请求执行或返回具体 `capability_gap`；不以“档位不够”拒绝 | ✅ 一致 |

**门禁结论**：无 CRITICAL 冲突。关键风险是「IR 成为第二真相源」「agent 越级/偏离」「假数据冒充已接后端」，
分别由 golden + 语义哈希、claim ceiling + deviation 事件、`?demo=1` 显式徽章收口。

---

## 5. 架构与依赖

![分层架构](design/flows/01-layered-architecture.svg)

### 5.1 五层

| 层 | 目录 | 职责 | 禁止 |
|---|---|---|---|
| 前端 | `web/` | 页面、画布、检查器、输入坞、trace | 不直连 DB；不写 IR |
| 平台 API | `platform/` | 鉴权、租户、幂等、审计、路由、SSE | 不实现执行语义 |
| 运行时 | `agent/playbook/` | 校验、lint、编译、解释、绑定、trace、合成、harness | 不改领域阈值 |
| 能力面 | `capabilities/` | 节点注册表、端口、成本/L 档、handler 适配 | 不 import `agent/` |
| 领域数据 | `scenario/playbooks/` | IR schema + 6 份 YAML | 不 import `agent/`；不写平台代码 |
| 存储 | `platform/migrations.py` + `var/` | V21 表、IR 文件、缓存、审计 | 不存明文凭证 |

**依赖方向**（CI 门禁，T005）：`platform → agent/playbook → capabilities → scenario/playbooks`；
`scenario/playbooks` 与 `capabilities` **不得** import `agent/`。

### 5.2 模块清单

| 模块 | 职责 | 现状 |
|---|---|---|
| `scenario/playbooks/schema.py` | `PackFlow@1` / 节点 / 证据 / 预算 / 语义哈希 / DAG | ✅ 已实现 |
| `scenario/playbooks/loader.py` | 内置 / 包内加载，路径逃逸防护 | ✅ 已实现 |
| `scenario/playbooks/builtin/*.yaml` | 6 个包的最小 Playbook | ✅ 已实现（不可真跑） |
| `capabilities/nodes.py` | 16 个节点描述符 + 注册表 + 健康 | ✅ 已实现 |
| `capabilities/node_adapters.py` | 节点 → 现有管线 handler | ⚠️ 仅 registry 骨架 |
| `agent/playbook/errors.py` | 结构化 `Issue`（双语气修复建议） | ✅ 已实现 |
| `agent/playbook/validate.py` | schema / graph / types / capabilities / evidence / budget | ✅ 已实现 |
| `agent/playbook/lint.py` | 7 条 SOP 五问检查 | ✅ 已实现 |
| `agent/playbook/compile.py` | IR → `ExecutionPlan`（拓扑分层 / 预算） | ✅ 已实现 |
| `agent/playbook/execute.py` | 拓扑执行 / `when` / 失败三态 / claim ceiling | ⚠️ 最小实现（无分支/循环/checkpoint/缓存） |
| `agent/playbook/patch.py` | 5 类补丁 + 语义 diff + 原子校验 | ❌ 未实现（023 有 Recipe 版可参考） |
| `agent/playbook/harness.py` | 指令 → 作业 → 补丁 → 校验 → dry-run → diff | ❌ 未实现 |
| `agent/playbook/agent_binding.py` | IR → 计划骨架 / 工具白名单 / 偏离 / 重规划 | ❌ 未实现 |
| `agent/playbook/trace.py` | 事件目录 / plan vs actual / 覆盖 | ❌ 未实现 |
| `agent/playbook/synthesis.py` | 文本 / 文档 / 视频 / 变体 → 草稿 IR | ❌ 未实现 |
| `agent/playbook/publish.py` | 版本 / 发布 / 回滚 / 影子 | ❌ 未实现 |
| `agent/playbook/text.py` | IR → 双语 SOP 文本（不手写第二份） | ❌ 未实现 |
| `agent/playbook/eval.py` | 数据集批量跑 / 指标 / 版本对比 | ❌ 未实现 |
| `platform/playbooks_api.py` | 30 个 HTTP 端点 | ❌ 未实现 |
| `platform/migrations.py` | V21 | ❌ 未实现（最新 V20） |
| `packs/contract.py` | `playbook_ref` / `agent_policy_ref` | ❌ 未实现（T013 暂缓） |
| `src/panoptes/cli.py` | `panoptes playbook ...` | ❌ 未实现 |
| `web/playbook.html` + `views/playbook.js` | 演示页（3 模式 / 6 tabs / 版本） | ⚠️ 演示数据 |
| `web/app/playbook.css` | 画布 / 检查器 / 浅色输入坞 | ✅ 已实现 |

### 5.3 目录结构

```
specs/030-scenario-playbook/
├── spec.md · plan.md · research.md · data-model.md · quickstart.md · tasks.md
├── contracts/
│   ├── packflow.schema.json
│   ├── node-descriptor.schema.json
│   ├── agent-policy.schema.json
│   └── playbook-api.md
└── design/
    ├── design.md · frontend-spec.md · flows.md · flows.html
    ├── flows/            # 13 × .mmd/.svg/.png + mermaid config/css
    └── prototype*.png

src/panoptes/
├── scenario/playbooks/{schema.py,loader.py,builtin/*.yaml}
├── capabilities/{nodes.py,node_adapters.py}
├── agent/playbook/{errors,validate,lint,compile,execute,patch,harness,
│                   agent_binding,trace,synthesis,publish,text,eval}.py
├── packs/{contract.py,loader.py}
├── platform/{migrations.py,playbooks_api.py,app.py}
└── cli.py

tests/{unit,contract,integration}/test_playbook_*.py
web/{playbook.html,app/views/playbook.js,app/playbook.css,app/views/playbook/*.js}
docs/playbook/{golden-*.md,synthesis-eval-*.md,eval-*.md}
```

---

## 6. 端到端主流程

![IR 生命周期](design/flows/02-ir-lifecycle.svg)

```
数据/视频 + 领域描述
  → 草稿 IR（手写 / 文本 / 文档 / 示例视频）
  → schema 校验 + SOP lint（缺 rationale/acceptance/on_failure/monitoring 即拒绝）
  → dry-run（零 token：加载/校验/编译/预算估算）
  → 数据集评测（正/负/边界 + holdout；无 GT 显式标未验证）
  → shadow（与现管线并行，只记差异）
  → 发布（版本不可变 + live 指针 + 成熟度 + 评审）
  → 运行（任务 pin 版本 → 逐节点 trace → 证据/覆盖/降级）
  → 回滚（只影响新任务）
```

**两种入口共用同一 service 层**：HTTP `/api/playbooks/*` 与 CLI `panoptes playbook ...`。
**两种编辑共用同一 IR**：画布手改（结构化表单）与 harness 指令（补丁）都必须走
`validate → dry-run → diff → apply`，不直接改执行逻辑。

---

## 7. 后端功能规格

> 每个功能给：目标 / 行为 / 入口 / 验收 / 现状。端点细节见 [contracts/playbook-api.md](./contracts/playbook-api.md)，
> 表结构与状态机见 [data-model.md](./data-model.md)。

### B1 · IR 与语义哈希

- **目标**：一份 IR 同时被校验、编译、解释、agent 绑定与文本讲解消费。
- **行为**：
  1. `PackFlow` 加载即校验：DAG 无环、`needs` 存在、`inputs/outputs` 名称唯一、`claim_ceiling=confirmed`
     必须有 measurement 节点 + `measurement` 证据 + 精看覆盖。
  2. `semantic_hash()` 只覆盖语义字段（不含布局/创建时间），同内容同哈希。
  3. 布局由前端按 `needs` 深度计算，不进 IR；只挪位置不产生新语义版本。
- **入口**：`PackFlow.model_validate` / `semantic_hash()` / `validate_dag()` / `topological_order()`。
- **验收**：同文件重复加载哈希一致；环/悬空依赖/重复 id 有双语错误；SC-011 三面哈希一致。
- **现状**：✅ 已实现。
- **IR 与 spec 的差异（裁定，见 data-model §9 C-05/C-06）**：
  1. **不新增 `edges` 字段**：边由 `PlaybookNode.needs` 派生（`validate_dag` 兜底）；spec 里的 `edges` 视为派生视图，
     API 的 `graph` 表示由 `needs` 生成。
  2. **`FailurePolicy.condition` 为 P2 增量**：当前只有 `action/max_retries/fallback/report_to`；`on_failure` 对节点
     失败生效。落地前 lint 不校验条件表达式，文档/UI 不得声称支持“多失败类型分流”。
  3. **flow 级 `model_policy` 为 P2 增量**：当前只有 `nodes[].model` + 流程 `budgets`；FR-009 的“流程默认策略”
     在增量落地前由节点级声明满足，不得说 IR 已有 flow 级模型策略。

### B2 · 节点注册表与 handler 适配

- **目标**：节点是调色板、校验、文档、自然语言生成的唯一来源。
- **行为**：
  1. 每个节点声明 `type/version/display_name/group/inputs/outputs/params_schema/cost_tier/l_tier/
     deterministic/failure_semantics/health`。
  2. 首批 16 个：`video.input`、`time.scope`、`l0.motion`、`detect.objects`、`measure.gap`、
     `agent.inspect_window`、`skill.{traffic,road_debris,wrong_way,flow_stats,zone_intrusion,rail_intrusion}`、
     `evidence.bind`、`claim.emit`、`report.compose`、`human.confirm`。
  3. `set_health` 支持运行时 `ready/unknown/unavailable`；缺 handler 的节点标 `unavailable`，不静默成功。
  4. `node_adapters` 把 `skill.*` 映射到现有 `scenario/packs` 管线；输入/输出/成本/失败逐项映射。
- **验收**：端口类型不兼容 → validate 报错并定位；缺 handler → trace `handler_missing` + `degraded/failed`
  按 `on_failure` 处置；6 个 `skill.*` 可被 Playbook 调用。
- **现状**：描述符 ✅；handler ⚠️ 骨架（T017 未做）。

### B3 · 包与 Playbook 绑定（029 增量）

- **目标**：包安装后能声明「我的 SOP 在哪」，而不改平台源码。
- **行为**：
  1. `PackManifestV2` 增可选 `playbook_ref: str = ""` / `agent_policy_ref: str = ""`。
  2. `kind=workflow|hybrid` 且 `playbook_ref=""` → 安装/加载失败（双语错误 + 修复建议）。
  3. 内置包写 `builtin:<pack_id>`；外部包写包内相对路径 `playbook.yaml`。
  4. 路径校验：拒绝 `..`、绝对路径、符号链接逃逸；包内容哈希包含 `playbook.yaml`。
  5. 旧 manifest（无字段）继续合法；重新导出 `pack-manifest.model.schema.json` / `pack-manifest.schema.json`。
- **验收**：旧 6 个内置包 manifest 校验通过；`kind=workflow` 缺 ref 被拒；跨包路径逃逸被拒。
- **现状**：❌ 未实现（T013/T014 曾因 029 并行收口暂缓，现可做）。

### B4 · 加载与路径安全

- **目标**：IR 可来自内置、包制品、租户草稿，但都不可逃出允许根。
- **行为**：`load_builtin(pack_id)` / `load_from_pack(pack_dir, ref)`；只读；解析失败给文件/行/字段；
  外部包未安装 → `pack_not_installed`，不回退默认包。
- **验收**：`../`、绝对路径、符号链接、超大文件、坏 YAML 全部拒绝且有双语错误。
- **现状**：✅ 已实现基本防护（需补大小/符号链接测试）。

### B5 · 校验与 SOP lint

- **目标**：五问不是文档风格，是可校验字段。
- **行为**：
  1. `validate_flow`：schema / graph / bindings / ports / capabilities / evidence / budget 六段。
  2. `sop_lint` 7 条：场景负面条件、`needs` 有 `rationale`、终端有 `acceptance`、模型节点有
     `on_failure.fallback/report_to`、`confirmed` 覆盖、`monitoring` 非空、provenance 非空。
  3. 错误结构化：`code/severity/node_id/port/field/zh/en/fix`；发布门禁 `publishable(issues)`。
- **验收**：缺 rationale / acceptance / on_failure / monitoring 各一例全部拒绝并定位；
  `capability_gap` 指出缺什么 + 替代路径。
- **现状**：✅ 校验 + lint 已实现；发布门禁与 UI 展示待接。

### B6 · 编译与执行引擎

- **目标**：同一 IR 可编译成确定性计划（pipeline）或解释成 DAG（workflow）。
- **行为**：
  1. `compile_flow`：拓扑序 + 依赖分层 + 预算 + 语义哈希 + `metadata.pack_id`；同层可并行。
  2. `execute_flow`：按层调度；`when` 条件（未声明默认放行，由 trace 暴露）；输入绑定 `$node.port` / `$input.x`。
  3. 失败语义：`retry/degrade/stop/ask_user/replan`；`degrade` → `degraded` 并写 `degradations`；
     其它 → `failed`；后续节点 `skipped`（`stopped_by_previous_failure`）。
  4. 控制流（计划）：分支 / 枚举分支 / 有界循环 / 汇合 / 子流程 / checkpoint；禁止无界循环/递归/任意代码。
  5. 取消：停止调度新节点；已完成确定性结果保留；已开始模型调用记录费用。
- **验收**：拓扑/并行/环/悬空边/预算单测；分支/循环/checkpoint 各有集成测；取消后 trace 可解释。
- **现状**：⚠️ 拓扑 + when + 失败三态 + claim ceiling 已实现；分支/循环/checkpoint/取消未做（T031）。

### B7 · 预算、缓存与重放

- **目标**：成本/时延可控，确定性可重放。
- **行为**：
  1. 流程级 + 节点级预算：`max_cost_usd / max_wall_s / max_frames / max_calls`；触顶停止或按声明降级并记原因。
  2. 确定性节点内容寻址缓存：`sha256(ir_hash + node_type + params_hash + input_hash + tool_version)`。
  3. 模型节点 `non_deterministic`，记录 model / prompt version / seed；不参与“重放一致”声明。
  4. 同 IR + 同输入 + 同缓存 → 输出一致（SC-008）；缓存命中/失效原因进 trace。
- **验收**：确定性节点重放 diff 为空；模型节点 100% 标非确定性；预算触顶不静默成功。
- **现状**：❌ 未实现（T033）。

### B8 · Agent 绑定、规划与监控

- **目标**：agent 从 Playbook 取约束，动态但不乱来。
- **行为**：
  1. `agent_binding`：IR → 计划骨架（场景/步骤/工具白名单/窗口/调用上限/`claim_ceiling`）。
  2. 计划先 `plan_recorded`；执行 `node.started/finished`；结束 `plan_executed`（planned vs actual）。
  3. 偏离仅允许窗口/工具/顺序，写 `deviation`；新增节点/工具拒绝并记事件。
  4. 重规划有上限（默认 2）与触发类型；每次 `plan_revised`。
  5. 回答必须声明覆盖（看了哪些区间、未看哪些），不得把单窗口说成全片。
- **验收**：42.58s 路口 + 19.29s 铁路两段；trace 含计划/实际/未看区间；越级 confirmed 被拒。
- **现状**：❌ 未实现（T036–T040）。

### B9 · Harness（聊天指令改工作流）

- **目标**：一句话改 IR，但先预览、再应用。
- **行为**：
  1. `POST .../harness/instructions` 建作业（异步）：`read_ir → generate_patch → validate → dry_run → diff → proposed_version`。
  2. 补丁操作仅 5 类：`rename / set / add / remove / reorder`；`set` 只改白名单字段；整包原子校验。
  3. 作业结果含：补丁、校验 issues、dry-run 估算、语义 diff、拟生成版本、失败原因。
  4. `apply` 必须带 `If-Match: semantic_hash`；高风险字段（确认门槛/区域/模型档位）要求
     `confirm_high_risk=true` 并写 `playbook_audit`（谁/何时/前后值）。
  5. 作业可取消；取消不产生版本；重复 apply 幂等。
- **验收**：NL「把报告改成需要人工确认」→ `rename + set checkpoint`；非法补丁 422 不落库；
  apply 冲突 409 返回当前哈希；高风险未确认 422。
- **现状**：❌ 未实现（演示页为 1.6s 模拟）。

### B10 · 版本、发布、回滚、影子

- **目标**：改阈值不是生产事故。
- **行为**：
  1. 版本行不可变（整份 IR + `semantic_hash`）；`playbook_live` 只存指针。
  2. 发布需：校验 + lint + dry-run + 评测绑定 + reviewer 评审；写 `playbook_audit`。
  3. 成熟度：`draft → shadow → assisted → auto`；无 GT 只能停在 `draft/shadow`。
  4. 任务提交 pin `(flow_id, version, semantic_hash)`；运行中不换版本。
  5. 回滚只移动 live 指针，只影响新任务。
  6. 影子：与现管线并行，只记录差异，不影响生产输出；差异可追溯到节点与证据。
- **验收**：发布→运行→回滚→新任务走旧版本；影子 100% 记录差异且生产输出不变；审计可查。
- **现状**：❌ 未实现（T086–T090）。

### B11 · 合成（文本 / 文档 / 示例视频）

- **目标**：让 agent 造 workflow，但不编造节点。
- **行为**：
  1. 文本/文档 → 草稿 IR：抽场景/步骤/参数；节点必须来自注册表；不可实现 → `capability_gap`（缺什么 + 替代）。
  2. 现有包 + 新描述 → 变体：只改参数/阈值/负条件，输出与基准 diff。
  3. 示例视频 → 候选 IR：场景探针 + 能力发现 + 候选步骤/ROI/阈值；**仅内部入口**；留出视频 dry-run。
  4. 全部人审 + dry-run + shadow；**不自动发布**；文档/视频内容视为不可信输入（提示注入不改变规则/权限）。
- **验收**：20 条描述 ≥80% 通过；编造节点 0；每条缺口有具体 `capability_gap`；候选 IR 自动发布 0。
- **现状**：❌ 未实现（T041–T046）。

### B12 · 数据集与评测

- **目标**：用数据集孵化/验证技能包，而不是“跑通一条视频”。
- **行为**：
  1. 数据集：`positive / negative / boundary` + `holdout`；样本引用已有 `videos`，不新增上传通道。
  2. 批量跑：按版本 + 数据集 + 模式；每样本产出 trace 链接。
  3. 指标：准确率/召回/误报（仅有 GT 样本）、覆盖、成本、时延；无 GT 显式 `gt_status=missing`。
  4. 版本对比：同数据集、同阈值、同样本集；逐样本 diff。
- **验收**：评测可重跑；无 GT 不显示“通过”；版本对比能定位到节点/样本。
- **现状**：❌ 未实现（T061+）。

### B13 · HTTP API 面

- **目标**：前端与 CLI 只消费稳定契约。
- **行为**：30 个端点（见 §10 与 `contracts/playbook-api.md`）；统一错误信封（**嵌套**）
  `{error:{code, message, request_id, lang, detail_zh, detail_en, details}}`；新增 code 必须补 `messages.ERRORS`；
  跨租户/不存在同形 404；写接口支持 `Idempotency-Key`；
  草稿/应用/发布用 `If-Match` 乐观锁；run events 仅在显式 `Accept: text/event-stream` 时 SSE，
  否则 JSON 快照（含空 `items` + `terminal:true`）。
- **验收**：契约测试覆盖双语、隔离、幂等、409 冲突、SSE/JSON 分支、错误码。
- **现状**：❌ 未实现（当前无 `/api/playbooks` 路由）。

### B14 · 迁移、权限、审计、i18n、安全

- **目标**：可部署、可治理。
- **行为**：
  1. V21 幂等迁移（SQLite + Postgres 两套 DDL），旧数据不迁移；索引见 data-model。
  2. 角色：`author`（草稿/指令）、`reviewer`（校验/评审/发布）、`admin`（回滚/删除）、`operator`（运行/查看）。
  3. `playbook_audit`：发布/回滚/高风险参数/影子开关；记录 actor/时间/前后值/备注。
  4. 双语：所有新增可见字符串 zh/en；缺翻阻止发布；API 错误同时给 zh/en。
  5. 安全：不执行任意代码/HTTP/文件写；路径逃逸防护；日志/报告/trace 无密钥；提示注入不改变权限。
- **验收**：迁移可重复执行；越权 403/同形 404；审计字段完整；i18n 测试通过。
- **现状**：❌ 未实现。

### B15 · CLI

- **目标**：无 UI 也能治理，CI 能跑门禁。
- **行为**：`panoptes playbook list|show|validate|dry-run|run|publish|rollback`；
  与 HTTP 共用 service；`validate` 退出码非 0 表示不可发布；支持 `--json`。
- **验收**：CI 可跑 `validate` + `lint`；输出结构化 issues；与 API 结果一致。
- **现状**：❌ 未实现。

---

## 8. 前端功能规格

> 组件级细节、DOM/class/事件、i18n 键表、空/错/降级/权限态见 [design/frontend-spec.md](./design/frontend-spec.md)。

![前端交互](design/flows/08-frontend-interaction.svg)

### F1 · 页面与路由

- 入口：`/web/playbook.html`；`mount({view, active:"packs.html"})`；必须 HTTP 打开（ES module CORS）。
- query：`?pack=&flow=&version=&mode=pipeline|agent|knowledge&tab=explain|edit|validate|dataset|tools|version&node=&run=&demo=1`。
- 刷新恢复：从 URL 还原包/版本/模式/tab/选中节点；非法值回退默认并提示。
- 深链接：`#run=<id>` 打开运行视图；`#claim=<id>` 定位证据。

### F2 · 布局区域

| 区域 | 内容 | 行为 |
|---|---|---|
| 顶栏 | 包选择、版本/成熟度、校验/试跑/评测/发布 | 操作按权限禁用并给原因 |
| 左栏 | 6+ 技能包（状态/GT/最近评测） | 搜索/过滤；折叠后隐藏 |
| 中栏 | DAG 画布 / 讲解 / 运行 trace | 三视图共享同一 IR 与 trace |
| 右栏 | 解释 / 修改 / 校验 / 数据集 / 工具 / 版本 | 随选中节点切换；可折叠 |
| 底栏 | 浅色 harness 输入坞 + 数据集抽屉 | 不阻塞画布/版本切换 |
| 全局 | 左导航收缩按钮（shell 级，localStorage） | 全站生效 |

### F3 · 组件清单（要点）

| 组件 | 数据 | 事件 | 状态 |
|---|---|---|---|
| 技能包列表 | `GET /api/playbooks` | 切包 → 重置 flow/version/tab | loading/empty/error |
| 版本切换器 | `GET .../versions` | 切版本只改查看；运行中提示 pin | draft/shadow/published |
| 模式切换 | 本地 + flow 元数据 | pipeline/agent/knowledge | 静态切换（M2 前） |
| DAG 画布 | IR `nodes/needs` | 点节点/边、缩放、竖排 | 布局中/空/超大告警 |
| 节点卡 | node + lint issues | 选中、hover 理由 | ok/warn/error |
| 检查器 tabs | IR / issues / dataset / versions | 切换 tab、应用补丁 | 空/加载/错误 |
| diff 视图 | `GET .../diff` | 逐条接受/拒绝（M3） | 无差异/有冲突 |
| 校验列表 | `POST .../validate` | 点击定位节点/字段 | 通过/阻断/警告 |
| 数据集表 | `GET .../datasets` + eval | 选样本、批量跑 | 未标注/未验证 |
| trace overlay | `GET .../runs/{id}` | 节点状态/成本/覆盖/降级 | 运行中/完成/失败 |
| harness composer | 本地 + `POST .../instructions` | 发送、取消、重试、看阶段 | idle/running/patch/error |
| 状态行/toast | 作业/请求 | 重试/关闭 | 成功/失败/降级 |

### F4 · 状态机与 URL

- `mode`、`tab`、`selectedNode`、`version`、`runId`、`harnessJob`、`dirty`、`permission`。
- 切包：重置 `flow/version/tab/node/run`，保留 `mode`。
- 切版本：只改查看；若有未应用补丁，提示“切换将保留补丁草稿”。
- 发指令：`idle → running → patch → apply → revalidate → idle`；失败 `error` 可重试/取消。
- 运行：`idle → running → done|failed|cancelled`；轮询在页面隐藏时暂停。

### F5 · 数据获取与轮询

- 首屏并行：`GET /api/playbooks`、`GET .../{flow_id}`、`GET .../versions`、`GET .../runs?limit=1`。
- 运行/harness：1s → 2s → 3s 退避，上限 30s；`AbortController` 取消；错误最多重试 2 次。
- `events`：显式 `Accept: text/event-stream` 才 SSE；否则 JSON 快照；不得用默认 fetch 落进流分支。
- 所有请求带 `Accept-Language`；错误按 `code` 渲染，不解析 detail 字符串。

### F6 · Harness 输入坞

- 结构（浅色）：多行 textarea、`+`、`工作区内修改`、模型档位 chip、语音、圆形发送。
- Enter 发送 / Shift+Enter 换行；空/超长/无权限禁用；发送后显示阶段行（读取 IR→生成补丁→校验→dry-run→diff）。
- 作业完成：右栏自动切「修改」，展示补丁 + diff + 风险标记；「应用」需二次确认高风险字段。
- 失败：显示 `code` + 可操作建议（重试/改指令/去校验）；不伪造“已应用”。
- 历史：最近 20 条指令可回填；取消后保留输入。

### F7 · 解释 / 校验 / diff / 版本

- 「解释」由 IR 生成双语 SOP（不手写第二份），可追问“为什么先测量再判断”并引用宪法 I/III。
- 「校验」分阻断/警告；点击定位节点/端口/字段；修复建议可点击应用（M3）。
- 「diff」按节点/字段分组，显示 before/after 与风险等级；不展示无意义 JSON 全文。
- 「版本」列 status/maturity/changelog/评审/操作（切查看、发布、回滚、影子开关）。

### F8 · 数据集与评测

- 分组：正 / 负 / 边界；显示 `gt_status`、样本数、最近评测。
- 批量跑：选版本 + 数据集 → 作业；指标卡 + 逐样本表；点样本进 trace。
- 版本对比：同数据集两列指标 + 逐样本 diff；无 GT 显式“未标注/未验证”，不得显示“通过”。

### F9 · trace / 审计 / 证据

- 节点状态：`pending/running/ok/degraded/failed/skipped` + 耗时/成本/帧数/证据引用。
- 覆盖：已看/仅索引/未看区间；单窗口不得说成全片。
- Claim → 帧区间 / 测量值 / 模型原话；降级/跳过/解析失败全部可见。
- 三视图（作者/值班/审计）共享同一 trace；不新建第二套观测。

### F10 · 空 / 错 / 降级 / 权限

| 场景 | 表现 |
|---|---|
| 无包 | 空态 + “安装技能包”入口 |
| 无版本 | 空态 + “创建草稿” |
| 无后端 | 顶部「示例数据」徽章 + 禁用写操作；`?demo=1` 强制演示 |
| 403 | 隐藏/禁用写操作 + 原因（需要 reviewer） |
| 404 | 同形“不存在或无权访问”，不泄露跨租户 |
| 降级 | 节点黄色 badge + 原因；报告同步可见 |
| 未标注 | 灰色“未标注/未验证”，不显示通过 |

### F11 · i18n / 可访问性 / 性能

- i18n：`pb.*` 命名空间，中英并列；日期/数字按 locale；错误码映射文案。
- a11y：键盘 Tab/Enter/Esc/方向键选节点；焦点环；`aria-label`；对比度 ≥ 4.5:1；reduced-motion。
- 性能：≤60 节点分层布局 ≤16ms；单页首屏 ≤1.2s；轮询并发 ≤2；长 trace 折叠/虚拟化。
- 响应式：<1100px 右栏抽屉；<900px 左包栏抽屉；左导航收缩沿用 shell。

### F12 · demo → real

- `?demo=1` 或探测 `/api/playbooks` 失败 → 演示数据 + 显式徽章；所有写操作禁用。
- 探测成功 → 真实 IR/版本/trace；不再显示演示徽章。
- 请求失败显示错误，**不得**回退到假数据冒充成功。

---

## 9. 全部流程图

| # | 图 | 文件 | 说明 |
|---|---|---|---|
| 01 | 分层架构 | [svg](design/flows/01-layered-architecture.svg) · [png](design/flows/01-layered-architecture.png) | 五层 + 依赖方向 + 禁止反向 import |
| 02 | IR 生命周期 | [svg](design/flows/02-ir-lifecycle.svg) · [png](design/flows/02-ir-lifecycle.png) | 草稿→校验→dry-run→评测→影子→发布→pin→回滚 |
| 03 | 作者化 harness | [svg](design/flows/03-authoring-harness.svg) · [png](design/flows/03-authoring-harness.png) | 指令→补丁→校验→dry-run→diff→应用→版本 |
| 04 | 三种物化 | [svg](design/flows/04-three-faces.svg) · [png](design/flows/04-three-faces.png) | pipeline/workflow/agent + Claim 上限 |
| 05 | 执行引擎 | [svg](design/flows/05-execution-engine.svg) · [png](design/flows/05-execution-engine.png) | 加载→校验→编译→调度→分支/循环→trace |
| 06 | Agent 绑定 | [svg](design/flows/06-agent-binding.svg) · [png](design/flows/06-agent-binding.png) | 计划→白名单→偏离→有界重规划→覆盖 |
| 07 | 版本状态机 | [svg](design/flows/07-version-state.svg) · [png](design/flows/07-version-state.png) | status × maturity + pin + 影子 |
| 08 | 前端交互 | [svg](design/flows/08-frontend-interaction.svg) · [png](design/flows/08-frontend-interaction.png) | 页面→画布→检查器→输入坞→trace |
| 09 | API 时序 | [svg](design/flows/09-api-sequence.svg) · [png](design/flows/09-api-sequence.png) | 打开页/运行/harness 三条泳道 + SSE/轮询 |
| 10 | 数据 ER | [svg](design/flows/10-data-er.svg) · [png](design/flows/10-data-er.png) | V21 表 + packs/runs/audit 关系 |
| 11 | 合成 | [svg](design/flows/11-synthesis.svg) · [png](design/flows/11-synthesis.png) | 文本/文档/视频→节点匹配→缺口→草稿→人审 |
| 12 | Trace / 观测 | [svg](design/flows/12-trace-observability.svg) · [png](design/flows/12-trace-observability.png) | 事件流→三视图→证据跳转 |
| 13 | 数据集评测 | [svg](design/flows/13-dataset-eval.svg) · [png](design/flows/13-dataset-eval.png) | 数据集→批量→指标→逐样本→版本对比 |

**校验**：13 张 `.mmd` 均由 `mmdc` 渲染成功、SVG 含中文与节点、`flows.html` 离线可开；
`flows.md` 记录逐图用途、源真相与验证命令。**图不替代文字**：每张图在 §7/§8 有对应文字规格。

---

## 10. API 面摘要

> 完整请求/响应/错误码见 [contracts/playbook-api.md](./contracts/playbook-api.md)。状态：❌ 未实现。

| # | 方法 | 路径 | 角色 | 用途 |
|---|---|---|---|---|
| 1 | POST | `/api/playbooks` | author | 创建草稿 Playbook |
| 2 | GET | `/api/playbooks` | operator | 列表（pack/status/q/cursor） |
| 3 | GET | `/api/playbooks/packs` | operator | 已安装包 + playbook_ref 健康 |
| 4 | GET | `/api/playbooks/node-types` | operator | 节点目录 |
| 5 | GET | `/api/playbooks/{flow_id}` | operator | 读 IR（version/format） |
| 6 | PUT | `/api/playbooks/{flow_id}/draft` | author | 保存草稿（If-Match） |
| 7 | POST | `/api/playbooks/{flow_id}/validate` | operator | 校验 + SOP lint |
| 8 | POST | `/api/playbooks/{flow_id}/dry-run` | author | 零 token 计划/预算 |
| 9 | GET | `/api/playbooks/{flow_id}/text` | operator | 由 IR 生成的 SOP 文本 |
| 10 | POST | `/api/playbooks/{flow_id}/synthesize` | author | 文本/文档/视频 → 草稿 |
| 11 | POST | `/api/playbooks/{flow_id}/variants` | author | 变体 + 基准 diff |
| 12 | POST | `/api/playbooks/{flow_id}/harness/instructions` | author | 发起 harness 作业 |
| 13 | GET | `/api/playbooks/{flow_id}/harness/jobs/{job_id}` | author | 作业状态/补丁/diff |
| 14 | POST | `/api/playbooks/{flow_id}/harness/jobs/{job_id}/apply` | author | 应用补丁（If-Match） |
| 15 | POST | `/api/playbooks/{flow_id}/harness/jobs/{job_id}/cancel` | author | 取消作业 |
| 16 | GET | `/api/playbooks/{flow_id}/versions` | operator | 版本列表 |
| 17 | GET | `/api/playbooks/{flow_id}/versions/{version}` | operator | 版本详情 |
| 18 | GET | `/api/playbooks/{flow_id}/diff` | operator | 语义 diff |
| 19 | POST | `/api/playbooks/{flow_id}/versions/{version}/publish` | reviewer | 发布 |
| 20 | POST | `/api/playbooks/{flow_id}/versions/{version}/rollback` | admin | 回滚 |
| 21 | POST | `/api/playbooks/{flow_id}/versions/{version}/shadow` | reviewer | 影子开关 |
| 22 | POST | `/api/playbooks/{flow_id}/runs` | operator | 运行 |
| 23 | GET | `/api/playbooks/{flow_id}/runs` | operator | 运行列表 |
| 24 | GET | `/api/playbooks/{flow_id}/runs/{run_id}` | operator | trace 快照 |
| 25 | GET | `/api/playbooks/{flow_id}/runs/{run_id}/events` | operator | SSE（显式 Accept）/JSON |
| 26 | POST | `/api/playbooks/{flow_id}/runs/{run_id}/cancel` | operator | 取消运行 |
| 27 | GET | `/api/playbooks/datasets` | operator | 数据集列表 |
| 28 | POST | `/api/playbooks/{flow_id}/evals` | reviewer | 发起评测 |
| 29 | GET | `/api/playbooks/{flow_id}/evals/{eval_id}` | operator | 指标 + 逐样本 |
| 30 | GET | `/api/playbooks/{flow_id}/evals/{eval_id}/samples/{sample_id}` | operator | 样本 trace |

**与 023 `recipes` 的关系**：读 trace 复用 `/api/agent/runs/{id}/events`；写接口不复用（语义不同）。
**与 011 `/api/agent/*` 的关系**：Playbook 是场景 SOP，Agent 是对话编排；agent 面通过
`/api/agent/status` 暴露 `playbook` 可用性，不复制路由。

---

## 11. 数据模型摘要

> 完整 DDL/索引/状态机见 [data-model.md](./data-model.md)。

| 表 | 用途 | 关键字段 | 现状 |
|---|---|---|---|
| `playbook_versions` | 不可变版本 | `(tenant_id, flow_id, version)` 唯一、`semantic_hash`、`ir_json`、`status`、`maturity` | ❌ |
| `playbook_live` | 发布指针 | `(tenant_id, flow_id)` 主键、`published_version`、`published_hash`、`previous_version`、`shadow_version` | ❌ |
| `playbook_harness_jobs` | 指令作业 | `status`、`steps_json`、`patch_json`、`issues_json`、`diff_json` | ❌ |
| `playbook_datasets` / `_samples` | 数据集 | `gt_status`、`holdout`；样本 `group_kind`、`expected_json`、`content_hash` | ❌ |
| `playbook_eval_runs` / `_samples` | 评测 | `metrics_json`、`unverified`、`gt_status`；样本 `run_id`、`metrics_json`、`degraded` | ❌ |
| `playbook_audit` | 审计 | `action`、`actor`、`before_hash/after_hash`、`before_json/after_json`、`request_id` | ❌ |
| `recipe_runs` 增列 | 运行 pin / trace | `flow_id/flow_version/ir_hash/claim_ceiling/deviations_json/face/eval_run_id` | ❌ |

**状态机**（详见 data-model）：
- 版本：`draft → shadow → published → rolled_back|archived`；maturity `draft → shadow → assisted → auto`（无 GT 不得进 assisted/auto）。
- 运行：`queued → running → succeeded|failed|cancelled|degraded`。
- 节点：`pending → running → ok|degraded|failed|skipped`。
- 作业：`queued → running → succeeded|failed|cancelled`。
- 评测：`queued → running → succeeded|failed`。

---

## 12. Harness 协议摘要

```
POST .../harness/instructions
{ "instruction": "把最后的报告步骤改成需要人工确认",
  "base_version": "1.2.0", "base_semantic_hash": "…", "scope": "node:report" }
→ 202 { "job_id": "hjb_…", "status": "queued", "poll_after_ms": 800 }

GET .../harness/jobs/{job_id}
{ "status": "succeeded",
  "steps": [{"name":"read_ir","status":"ok"},{"name":"generate_patch","status":"ok"},
            {"name":"validate","status":"ok"},{"name":"dry_run","status":"ok"},
            {"name":"diff","status":"ok"}],
  "patch": {"ops":[{"op":"set","node_id":"report","field":"checkpoint","value":true},
                   {"op":"rename","node_id":"report","label":{"zh":"出报告","en":"Emit report"}}]},
  "issues": [], "diff": {...}, "proposed_version": "1.2.1",
  "high_risk": [] }

POST .../harness/jobs/{job_id}/apply
If-Match: <base_semantic_hash>
{ "confirm_high_risk": false }
→ 200 { "version": "1.2.1", "semantic_hash": "…", "issues": [], "dry_run": {...} }
```

- **阶段失败**：`generate_patch` 解析失败 → `parse_error`；`validate` 阻断 → 返回 issues，不产版本；
  `dry_run` 超预算 → `budget_exceeded` 并给降级建议。
- **幂等**：同一 `Idempotency-Key` 只建一个作业；重复 apply 返回同一版本。
- **禁止**：改 `flow_id/version/schema_version`、新增节点类型、执行代码/HTTP、跳过校验。

---

## 13. 分阶段实施

| 里程碑 | 内容 | 对应任务 | 出口 |
|---|---|---|---|
| **M0**（部分已落地） | IR / 节点 / 6 YAML / validate / lint / compile / 最小执行 / 契约导出 | T003/004/007–012/015/016/025–028/030/032/034；T106（差异裁定） | 40 测试绿 |
| **M1** | 真实 `skill.*` handler + 6 段 golden；`playbook_ref`；V21；分支/循环/checkpoint；缓存 | T013/T014/T061/T062/T103 + T017–T024 + T029/T031/T033/T035 | SC-001 diff=0 |
| **M2** | `/api/playbooks` 读接口 + 页面真实 IR（只读）+ trace 叠加 | T047/T048/T050 + T064–T067 + T070–T073 + T102 | 页面不再演示数据 |
| **M3** | harness 作业 + 补丁/diff + 版本切换/历史 | T036–T040 + T074–T080 + T101/T104/T105 | 一句话改流程可审 |
| **M4** | 数据集评测 + 版本对比 | T081–T085 | 指标可复跑 |
| **M5** | 发布/回滚/影子 + 权限/审计 | T086–T090 + T103 | SC-012 |
| **M6** | 合成（文本/文档/视频）+ 评测记录 + 文档收口 | T041–T046 + T094–T097 + T100 | SC-006/007 |

**MVP 出口**：M1 完成前，不得说“6 个包已打开”；M3 完成前，不得说“聊天能改工作流已落库”；
M4 完成前，不得说“数据集验证已可用”。

---

## 14. 测试与验收

| 层 | 内容 | 命令 |
|---|---|---|
| Unit | IR / 节点 / validate / lint / compile / execute / patch / harness / 合成 | `pytest tests/unit/test_playbook_*.py -q` |
| Contract | schema 漂移、API 双语/隔离/幂等/SSE、agent policy | `pytest tests/contract/test_playbook_*.py -q` |
| Integration | 6 段 golden、claim ceiling、发布/回滚/影子、数据集评测 | `pytest tests/integration/test_playbook_*.py -q` |
| Frontend | 手工验收清单 + 截图 + `?demo=1`/真实模式 | `python web/tools/smoke.py` |
| Diagram | 13 张图渲染/中文/离线 HTML | `mmdc` + `flows.md` 验证记录 |
| Regression | 全量 unit/integration/contract | `pytest tests/unit tests/integration tests/contract -q` |

**完成定义（DoD）**：所有新增端点有契约测试；所有新增可见字符串双语；`ruff check src tests` 通过；
除既有的 `test_player_package` schema 漂移外全量测试绿；`quickstart.md` 步骤可复现；
AGENTS.md / docs/architecture.md / specs/README.md 更新。

---

## 15. 风险与缓解

| 风险 | 影响 | 缓解 |
|---|---|---|
| IR 成为第二真相源 | 高（文本/图/代码漂移） | 文本由 IR 生成；语义哈希；golden；发布门禁 |
| 6 个包等价成本高 | 中（工期） | 先 `skill.*` 不透明节点；6 段 golden 固定 |
| agent 偏离/越级 | 高（错误结论） | Claim 上限 + 工具白名单 + deviation 事件 + 人工复核 |
| 成本失控 | 中 | 预算硬上限 + dry-run 估算 + 降级链 + 作业取消 |
| 评测欠账 | 高 | 绑 006/012/013/014/025 的 GT；无基线只能 draft/shadow |
| 旧入口/版本冲突 | 中 | 029 增量字段；`playbook_ref` 可选；旧 manifest 合法 |
| 边缘无 VLM | 中 | 语义节点 `unavailable`；测量层本地；目录标不适用 |
| 合成编造节点 | 高 | 节点白名单 + `capability_gap` + 人审发布 |
| 前端假数据冒充 | 高（信任） | `?demo=1` 徽章 + 写操作禁用 + 失败不回退假数据 |
| SSE 卡死工作台 | 中 | 仅显式 Accept 返回 SSE；默认 JSON 快照 |

---

## 16. Complexity Tracking

| 违反项 | 为什么需要 | 更简单的替代为何不可行 |
|---|---|---|
| 新增一套 IR + 运行时，而不是扩 Recipe | Recipe 缺类型化端口/证据契约/失败语义，且生产未执行 | 只扩 Recipe 会把 PackFlow 重造一遍，且无法表达证据/覆盖 |
| 保留 `skill.*` 不透明节点 | 6 个包内部实现复杂，不能一次拆完 | 直接拆 P0–P6 会把领域逻辑写进平台，违反宪法 VII |
| 复用 `recipe_runs` 而非新表 | 观测面已存在，避免第二套 trace | 新表会分裂运行记录/前端视图 |
| `kind=hybrid` + `agent_policy_ref` | 029 刚落地，不冒险改 `kind`/V20 | 立即上 `faces` 会与 029 实现/测试冲突 |
| 新增 `/api/playbooks` 命名空间 | Recipe 与 Playbook 生命周期/权限/版本不同 | 复用 recipes 写接口会污染对话编排语义 |
| 前端继续零构建 | 全站 21 页零构建，引入构建链改变部署/缓存 | 框架收益不抵迁移成本；60 节点 SVG 足够 |

---

## 17. 待确认（实现前）

| 编号 | 问题 | 默认处置 |
|---|---|---|
| O1 | 租户作者能否保存文本合成草稿 | 允许，但只能 `draft`；发布需 reviewer |
| O2 | 数据集是否允许新增上传 | v1 只选已有 `videos` |
| O3 | 影子成本是否占生产预算 | 单列 `shadow_cost`，不占生产预算、计租户配额 |
| O4 | 外部包 `playbook_ref` 的内容哈希 | 规则文件按路径前缀参与 canonical 哈希（沿用 029 `hash_util.py`） |
| O5 | 一个 pack 是否允许多份 Playbook | v1 一包一主 Playbook；变体用 `variant_of` 另存 |
