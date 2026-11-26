# Feature Specification: 技能包流程画布（可编辑 + 自然语言改流程）

**Feature Branch**: `023-flow-canvas`

**Created**: 2026-11-01

**Status**: Draft

**Input**: 「我们的技能包流程和模板不是已经生成了么？流程和模板能否像 Dify 那样，
把决策树/业务流按精美的流程图、可编辑地生成出来，用户可以编辑，或者在此基础上通过自然语言修改。」

## 背景与定位

技能包（Recipe）已经是**结构化 DAG**：`RecipeStep{id, use, needs, when, checkpoint, on_failure}`。
但用户只能看到文字步骤列表，看不到"这些步骤怎么串起来、哪里会分叉、哪里要人工确认"。

本规格给技能包加一层**可视化 + 可编辑**的执行面：

- **看得见**：每个 Recipe 渲染成流程图（节点=步骤，边=deps，徽章=checkpoint/失败策略/条件）；
- **改得动**：拖拽/表单修改节点属性，加删步骤，保存为**租户级覆盖**（不改内置包）；
- **说得清**：用自然语言说"把取证放到放大之后""删掉复核这步"，系统产出**结构化补丁**，
  预览 diff 后由用户点"应用"。

**边界（写死）**：

- 覆盖只作用于**本租户**，内置包永不改写（宪法 VII 场景包边界）；
- 任何补丁都必须过 `RecipeSpec` DAG 校验（无环、needs 存在、id 合法），否则拒绝；
- 自然语言只产**补丁**，不直接落库；应用是显式动作。

## 范围

| 能力 | v1 支持 |
|---|---|
| 流程图渲染（分层布局、条件分支标签、checkpoint 徽章） | ✅ |
| 节点属性编辑（标题/条件/是否 checkpoint/失败策略） | ✅ |
| 增删步骤（保持 DAG 合法） | ✅ |
| 自然语言 → 补丁（预览 diff → 应用） | ✅ |
| 拖拽自由布局 | ❌（v2，先保 DAG 语义） |
| 多版本/回滚 | ❌（v2） |

## 功能需求

- **FR-001 图接口**：`GET /api/recipes/{recipe_id}/graph` 返回
  `{nodes:[{id,use,label,when,checkpoint,on_failure,depth}], edges:[{from,to,label}], meta}`；
  分层 `depth` 由 needs 拓扑决定，前端按 depth 排布，不自己算 DAG。
- **FR-002 覆盖存储**：`var/recipe_overrides/<tenant>/<recipe_id>.json`，加载时**浅合并**
  到内置 Recipe（步骤替换、inputs/budgets 保留），合并结果必须过 `RecipeSpec` 校验。
- **FR-003 补丁应用**：`POST /api/recipes/{recipe_id}/graph/apply` 接受
  `{ops:[{op:"rename|set|add|remove|reorder", ...}]}`，校验后落盘并返回新图。
- **FR-004 自然语言**：`POST /api/recipes/{recipe_id}/graph/ask` 接受 `{text}`，
  用 fast 模型产出同名 `ops`，返回 `{ops, summary}`，**不落盘**。
- **FR-005 拒绝即说明**：校验失败返回 422，`detail_zh` 指出哪条不合法（缺依赖/成环/id 非法）。
- **FR-006 只读降级**：无模型时 `ask` 返回 503 并说明；图接口与编辑不受影响。

## 验收标准

- **SC-001**：6 个内置 Recipe 都能渲染出可读流程图（节点数=步骤数，边数=依赖数）。
- **SC-002**：`ask`「把复核拆成两步」类指令能产出合法补丁并在应用后反映到图上。
- **SC-003**：非法补丁（删除被依赖的步骤 / 造环）必须 422，且磁盘文件不被修改。
- **SC-004**：覆盖文件损坏或校验不过时，加载回退到内置包并**在接口里报告**（不静默）。

## 非目标

- 不做 Dify 式的全量工作流引擎（我们复用既有 Recipe 执行面）；
- 不做多人协同编辑/版本树；
- 不改 Recipe 的执行语义（只在结构层面编辑）。
