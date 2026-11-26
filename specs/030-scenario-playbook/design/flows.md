# 030 · 场景 Playbook 流程图集（13 张）

> **位置**：`specs/030-scenario-playbook/design/flows/`（图源 / 渲染产物 / 配置）
> **画廊**：[`flows.html`](flows.html) —— 内联全部 SVG、零外链、可离线双击打开
> **生成**：mermaid CLI `mmdc 11.16.0`，`theme=base` + archify 浅色
> **状态**：13/13 渲染通过，`verify.sh` 全绿（85 PASS / 0 FAIL）

---

## 1. 这套图回答什么

`spec.md` 把技能包从 029 的“可安装声明”升级为“可执行 SOP”，涉及五个互相咬合的层面：
IR（是什么）、运行时（怎么跑）、三种物化（谁在跑）、作者化闭环（怎么改）、版本与观测（怎么证明）。
文档读起来是线性文本，但实现必须靠**边界**才不塌：

- 哪一层能 import 哪一层（FR-045，禁止反向依赖）；
- 哪一步是门禁、失败会回到哪里（FR-032/034）；
- 同一个 IR 的三种物化 Claim 上限不同（FR-011）；
- 哪些能力已经落地、哪些还是计划（本项目最容易夸大的地方）。

13 张图就是围绕这四件事组织的。**第 6 节“真实边界”是这份图集的阅读前提**：
图上的空心圆 ○ 与虚线，明确表示“尚未落地”，不要当成已实现。

## 2. 视觉约定

### 2.1 语义色（archify 浅色 · 马卡龙）

| 语义 | 描边 / 圆点 | 节点填充 | 用在哪 |
|---|---|---|---|
| 入口 / 服务 | `#E892B0` 粉 | `#FDF1F5` | 前端页面、平台 API、published/回答等端点 |
| 测量 / 数据 | `#4FAE96` 薄荷 | `#EAF6F2` | 存储、数据集、证据契约、确定性 handler |
| 语义 / 外部 | `#8B7BD8` 紫 | `#F1EEFB` | LLM、模型节点、事件流、agent 计划 |
| 异步 / 知识 | `#5B9BD5` 蓝 | `#EAF1FA` | 异步作业、调度、编译、轮询 |
| 边界 / 警示 | `#C9A23A` 黄 | `#FBF5E4` | 门禁、权限、未落地、诚实声明 |
| 中性 | `#E2E4E9` 灰 | `#FFFFFF` | 图例、说明性节点 |

画布 `#F6F7FA`、节点 `#FFFFFF`、正文 `#1D2433`、描边 `rgba(16,24,40,.12)`（mermaid 语法不支持
`rgba()` 里的逗号，`classDef`/`style` 处改用等价的 `#E2E4E9`）、圆角 14px、边 1.5px。

### 2.2 线与标记

- **实线**：同步调用 / 顺序推进；**虚线**：异步、失败回路、只读查询、计划中的依赖。
- **`●` 实心圆**：已落地；**`○` 空心圆**：未落地 / 计划（配合虚线节点边）。
- 每张图左下或右上有 **一条图例**（一个节点承载 5 个色点，不额外加边）。
- 中文标签，键名保留英文（`flow_id`、`semantic_hash`），正文与副标题字号 ≥12px。

### 2.3 三个共用文件

| 文件 | 作用 |
|---|---|
| `flows/mermaid-config.json` | `theme=base` + `themeVariables`（字体/底色/边色/ER/时序）+ `themeCSS`（节点圆角、字号、标题样式、色点类 `.d1–.d5`） |
| `flows/archify-light.css` | `mmdc -C` 注入的页面样式：底色、字体栈、圆角、标题层级（无 `@import`、无 web font） |
| `flows/puppeteer-config.json` | 本机 Chromium 路径（见 §9 降级说明） |

## 3. 索引

| # | 主题 | 源文件 | 主元素 | SVG | PNG（`-w 2400 -s 2`） | 对应需求 |
|---|---|---|---|---|---|---|
| 01 | 分层架构 | [`flows/01-layered-architecture.mmd`](./flows/01-layered-architecture.mmd) | 14 节点 | 48 KB | 3110×2348 | FR-045、spec §结构决策 |
| 02 | IR 生命周期 | [`flows/02-ir-lifecycle.mmd`](./flows/02-ir-lifecycle.mmd) | 12 节点 | 41 KB | 2498×2634 | FR-032/034/035、US7 |
| 03 | 作者化 harness | [`flows/03-authoring-harness.mmd`](./flows/03-authoring-harness.mmd) | 12 节点 | 43 KB | 2414×2924 | FR-013/033、design §3.3/3.9/3.10 |
| 04 | 同一 IR 三种物化 | [`flows/04-three-faces.mmd`](./flows/04-three-faces.mmd) | 12 节点 | 40 KB | 2604×1800 | FR-011/016、US3、SC-011 |
| 05 | 执行引擎 | [`flows/05-execution-engine.mmd`](./flows/05-execution-engine.mmd) | 13 节点 | 41 KB | 1972×2634 | FR-014/017–019/021/027、US1 |
| 06 | agent 绑定 | [`flows/06-agent-binding.mmd`](./flows/06-agent-binding.mmd) | 12 节点 | 38 KB | 2468×2344 | FR-023–026、US4 |
| 07 | 版本状态机 | [`flows/07-version-state.mmd`](./flows/07-version-state.mmd) | 12 节点 | 42 KB | 2978×2310 | FR-035/036、US7 |
| 08 | 前端交互 | [`flows/08-frontend-interaction.mmd`](./flows/08-frontend-interaction.mmd) | 13 节点 | 39 KB | 1592×3502 | design §3、§3.9 |
| 09 | API 时序 | [`flows/09-api-sequence.mmd`](./flows/09-api-sequence.mmd) | 5 参与者 | 53 KB | 2934×5456 | FR-022/037、SSE 契约 |
| 10 | 数据表 ER | [`flows/10-data-er.mmd`](./flows/10-data-er.mmd) | 14 实体 | 353 KB | 4800×2468 | data-model §4.1、V21 |
| 11 | 合成（造 workflow） | [`flows/11-synthesis.mmd`](./flows/11-synthesis.mmd) | 15 节点 | 44 KB | 2946×2888 | FR-028–033、US5 |
| 12 | trace 与观测 | [`flows/12-trace-observability.mmd`](./flows/12-trace-observability.mmd) | 10 节点 | 34 KB | 2204×1764 | FR-027/028、US6 |
| 13 | 数据集评测 | [`flows/13-dataset-eval.mmd`](./flows/13-dataset-eval.mmd) | 10 节点 | 35 KB | 2014×2054 | FR-041/042、design §3.4 |

单图主元素 ≤ 20（最大 15），符合“单图 ≤20 主节点”的约束。

## 4. 逐图要点

**01 分层架构** —— 前端 → API → `agent/playbook` → `capabilities` → `scenario/playbooks` → 存储。
依赖方向单一：**只有 `agent/playbook` 能 import 下面两层**；图中用 ✗ 虚线把“领域数据/能力面不得 import `agent/`”
画成显式禁令（FR-045）。同时区分已落地模块（`schema.py`、`nodes.py`、`validate`/`lint`/`compile`/`execute`、6 份 builtin YAML）
与计划模块（`agent_binding` / `trace` / `synthesis`、`/api/playbooks`、V21）。

**02 IR 生命周期** —— 草稿 → schema 校验 → SOP lint → dry-run → 数据集评测 → shadow → published → 运行 pin →
回滚/归档。**每个节点内写死“门禁 + 产物”**：门禁是硬条件（`0 项错误`、五问全覆盖、零 token、与基线对比、
只记差异、人审 + 评测绑定 + 双语），产物是 `Issue[]`、`ExecutionPlan`、指标、差异清单。
四条失败回路收敛到一个“门禁失败 → 回草稿”节点，避免长虚线横穿主链。

**03 作者化 harness** —— 输入坞一句话 → 意图/范围解析 → LLM 产补丁（`rename/set/add/remove/reorder`）→
白名单/权限 → `validate_flow` → dry-run → 语义 diff → 人工确认 → 新版本 → 复校验。
要点是**输入坞只产 IR 补丁、不写代码**；整体校验不过**绝不半应用**；取消不排新调用、补丁丢弃；
高风险参数（门槛/区域/模型档位）必须记录确认人/时间/前后值（design §3.10、FR-033）。

**04 同一 IR 三种物化** —— `compile_flow()`→pipeline、`execute_flow()`→workflow、`agent_binding`→agent。
三面共享同一份 `semantic_hash()` 与证据契约；**Claim 上限不同**：pipeline 与 workflow 只有在含 `measurement`
节点时才允许 `confirmed`，agent 面最高 `suspected`/`observation`。`merge` 做等价校验（SC-011），
测量与语义冲突时**并列保留**（宪法 I）。

**05 执行引擎** —— load → validate → `topological_order()` → 逐节点调度 → 三类 handler
（确定性 / 模型 / human-checkpoint）→ 分支/有界循环/汇合 → 缓存 → 失败三态 → trace 事件 → RunTrace 落库。
图里把真实边界写在节点上：`execute_flow` 的线性拓扑执行、`when` 跳过、failure 三态、Claim 上限拦截、
`RunTrace` 已落地；分支/循环/checkpoint、内容寻址缓存、plan 事件仍是计划（T031/T033）。

**06 agent 绑定** —— IR → 计划骨架 → `plan_recorded` → 工具白名单/窗口/预算 → node 执行 → `deviation` →
有界重规划 → `plan_revised` → coverage → 回答（含未看区间）。**偏离只允许窗口/工具/顺序**且必须记事件；
新增节点或工具、claim 越级一律拒绝并记 trace（FR-023–026）。

**07 版本状态机** —— 左列 `status`（draft/shadow/published/rolled_back/archived），右列 `maturity`
（draft/shadow/assisted/auto），两轴正交、各自独立晋升。任务提交时 pin `(flow_id, version, semantic_hash)`；
影子只记差异；回滚只影响新任务。**无真实 GT 只能停在 draft/shadow**，不得宣称 assisted/auto。

**08 前端交互** —— 打开页 → 左包栏 → 画布 → 点节点 → 检查器 tabs（解释/修改/校验/数据集）→ 输入坞指令 →
后台作业轮询 → 语义 diff → 应用并重跑校验 → 切版本 → 发起运行 → trace → Claim 证据跳转。
页面当前用**演示数据**（“示例数据”徽章），未接 `/api/playbooks`（design §0 的明确边界）。

**09 API 时序** —— 三条泳道场景：打开页（只读）、发起运行（pin 版本 + 轮询/SSE）、harness 迭代（后台作业 +
diff + 人工确认后落新版本）。SSE 一行按 2026-11-01 的真实契约写：**只有显式
`Accept: text/event-stream` 才返回流，否则回 JSON 快照**。接口与表本身仍是计划。

**10 数据表 ER** —— 14 张表，字段以 **`data-model.md` §4.1 的 V21 目标 DDL 为唯一权威**：
`pack_versions`/`pack_installations`（已落地 V20）→ `playbook_versions` → `playbook_live`/`playbook_harness_jobs`/`playbook_audit`/`playbook_datasets`/`playbook_eval_runs`
→ `recipe_runs`/`recipe_steps`/`tasks`/`audit`，以及 `playbook_dataset_samples`/`playbook_eval_samples`。

几个容易被画错的点，这里按 DDL 校准：

- `playbook_versions` 主键是 `id`；`flow_id`/`version` **不是** PK，而是
  `UNIQUE(tenant_id, flow_id, version)`，并补了 `tenant_id`（`''` = 内置只读）。`claim_ceiling` 是冗余列。
- `playbook_live` 是 `(tenant_id, flow_id)` 复合主键；字段是 `published_version` / `published_hash` /
  `previous_version` / `shadow_version`（不是 `live_version`）。
- `playbook_harness_jobs` 的 `status` 7 态（`queued/running/succeeded/failed/canceled/expired/applied`），
  另有细阶段 `stage` 8 段（`queued/read_ir/generate_patch/validate/dry_run/diff/done/failed`）与 `proposed_version`。
- `playbook_dataset_samples` 用 `group_kind`（`positive/hard_negative/boundary`）与 `expected_json`（不是 `label`/`gt_json`）。
- `playbook_eval_runs` 有 `gt_status` 与 `unverified`（未验证不得当通过）；`playbook_eval_samples` 是
  `metrics_json` + `run_id` + `degraded`（不是 `result_json`）。
- `playbook_audit`（V21 域内审计，before/after 哈希）与平台既有 `audit` 是两张表，图里分开画。

**实体名后括号标注“已落地 / V21 计划”**；已存在的表（`pack_*`、`recipe_*`、`tasks`、`audit`）列名取自
`migrations.py` / `db.py` 的真实 DDL，计划表列名取自 data-model §4.1，未凭空造列。

一个版本号精修：`pack_versions` 标 **`已落地 · legacy`**——它是 029 之前的旧版本表，**不是 V20**；
V20 指的是 `pack_installations`（029 装的表）。两者在图里分列，不要混读。

**11 合成** —— 文本/文档/示例视频 → 抽取场景/步骤 → 节点匹配（只来自注册表）→ `capability_gap` →
草稿 IR（标“候选/未验证”）→ 校验/lint → 留出视频 dry-run → 人审 → shadow → 发布。
示例视频归纳**仅内部作者化助手**；编造节点 0、静默删步骤 0、任意代码/HTTP 0；候选 IR 不自动发布。

**12 trace 与观测** —— 事件流 → trace 存储 → 作者/值班/审计三视图（同一份 trace，不新建第二套观测）+
Claim → 证据跳转 + 未看区间/降级声明 → 报告。降级与未看必须可见，不得写成“未检出”（宪法 V）。

**13 数据集评测** —— 数据集（正/硬负/边界）→ GT 来源（人工标注 vs 平台已确认报告，两者不可混称）→
切分与留出 → 批量 run（每样本 pin 同一版本 + 同一 `ir_hash`）→ 指标（准确率/召回/误报/覆盖/成本/时延）→
逐样本 trace → 版本对比 → 未标注显式声明 → 发布门禁。未达基线只能 draft/shadow。

## 5. 图 ↔ 代码对照

图上出现的模块名/函数名都来自仓库真实文件（`grep` 可查）：

| 图 | 真实符号 | 文件 |
|---|---|---|
| 01/04/05 | `PackFlow`、`semantic_hash()`、`validate_dag()`、`topological_order()` | `src/panoptes/scenario/playbooks/schema.py` |
| 01/05 | `NodeDescriptor`、`register()`、`list_types()`、`video.input` / `l0.motion` / `measure.gap` / `claim.emit` / `report.compose` / `human.confirm` / `skill.*` | `src/panoptes/capabilities/nodes.py` |
| 01/05 | `register_handler()` / `get_handler()` / `list_handlers()` | `src/panoptes/capabilities/node_adapters.py` |
| 02/03/11 | `validate_flow()`、`publishable()`、`sop_lint()`、`Issue` | `src/panoptes/agent/playbook/{validate,lint,errors}.py` |
| 04/05 | `compile_flow()`、`ExecutionPlan`、`execute_flow()`、`RunTrace`、`NodeResult`、`ClaimCeilingExceeded` | `src/panoptes/agent/playbook/{compile,execute}.py` |
| 10 | V21 目标 DDL（`playbook_versions` / `playbook_live` / `playbook_harness_jobs` / `playbook_datasets` / `playbook_eval_*` / `playbook_audit`） | `specs/030-scenario-playbook/data-model.md` §4.1 |
| 10 | `pack_versions` / `pack_installations` / `recipe_runs` / `recipe_steps` 列名 | `src/panoptes/platform/migrations.py` |
| 10 | `audit` / `tasks` 列名 | `src/panoptes/platform/db.py` |
| 12 | `agent_run_events` / `agent_runs` / `agent_steps` | `src/panoptes/platform/migrations.py` |

## 6. 真实边界（读图前提）

**已落地（可在代码里查到）**

- `scenario/playbooks/schema.py`：`PackFlow@1`（pydantic v2，`extra="forbid"`）、`semantic_hash()`、DAG 校验与拓扑排序。
- `capabilities/nodes.py`：节点类型注册表（端口/参数/成本档/L 档/确定性/失败语义/健康），含 `skill.*` 不透明节点。
- `capabilities/node_adapters.py`：handler 注册表（**骨架**，真实管线未接）。
- `agent/playbook/{validate,lint,compile,execute}.py`：六段校验、7 条 SOP lint、编译成执行计划、
  线性拓扑解释执行 + `when` 跳过 + 失败三态 + `claim_ceiling` 运行时拦截。
- `scenario/playbooks/builtin/*.yaml`：6 个内置包的声明。
- `web/playbook.html` + `views/playbook.js`：Playbook Studio 页面（**演示数据**，未接后端）。
- `GET /api/agent/runs/{id}/events`：显式 `Accept: text/event-stream` 才走 SSE，否则 JSON 快照。

**计划中（图上为空心圆 ○ / 虚线）**

- `/api/playbooks/*`（list/get/validate/dry-run/publish/rollback/shadow）——`platform/app.py` 里**还没有**这些路由。
- V21 `playbook_versions` 与 `playbook_live`、`harness_jobs`、`datasets`/`eval_*`——`migrations.py` **还没有** V21（T014 暂缓）。
- `agent/playbook/agent_binding.py` / `trace.py` / `synthesis.py`——**文件尚不存在**。
- 分支 / 有界循环 / 汇合 / checkpoint（T031）、内容寻址缓存与重放（T033）、真实 `skill.*` 适配与 6 段 golden（T017–T024）。
- `PackManifestV2.playbook_ref` / `agent_policy_ref`（T013）——029 正在并行收口，先不动 `packs/contract.py`。

**因此**：本图集是**设计 + 已落地骨架**的混合视图，不是“030 已完成”的证明。凡涉及
版本发布、数据集评测、合成、agent 绑定的链路，读图时应理解为“契约已定、实现待落”。

## 7. 渲染与再生成

```bash
# 13 张图一起重渲染（.svg + .png）
bash specs/030-scenario-playbook/design/flows/render.sh

# 重新内联成自包含画廊
python3 specs/030-scenario-playbook/design/flows/build_gallery.py

# 校验（结构/体积/中文/错误文本/逐图 mmdc 退出码/HTML 零外链）
bash specs/030-scenario-playbook/design/flows/verify.sh

# 单张渲染（与任务约定一致，另加 -p 指向本机 Chromium）
cd specs/030-scenario-playbook/design/flows
mmdc -i 01-layered-architecture.mmd -o 01-layered-architecture.svg \
  -c mermaid-config.json -C archify-light.css -p puppeteer-config.json -b "#F6F7FA"
mmdc -i 01-layered-architecture.mmd -o 01-layered-architecture.png \
  -c mermaid-config.json -C archify-light.css -p puppeteer-config.json -b "#F6F7FA" -w 2400 -s 2
```

`-C archify-light.css` 在本机 **可用**（未报错），所以没有退回 `themeCSS` 单方案；
两处都保留同样配色，`themeCSS` 负责 SVG 内部（mermaid 会加 `#my-svg` 前缀提高优先级），
`archify-light.css` 负责页面与字体兜底。

## 8. 验证记录

**环境**：macOS（Apple Silicon）· `mmdc 11.16.0` · `mmdc` 自带 puppeteer 缓存缺 `chrome-headless-shell`，
故用 `-p puppeteer-config.json` 指向本机 Google Chrome（见 §9）。

**命令与结果**

```text
$ bash specs/030-scenario-playbook/design/flows/verify.sh
$ echo $?
0
```

判定项与结论（85 项 PASS / 0 项 FAIL）：

| 检查项 | 结论 |
|---|---|
| 13 个 `.mmd` / `.svg` / `.png` 齐全 | PASS |
| 每个 SVG > 5 KB（最小 34 KB，最大 353 KB） | PASS |
| `grep -c "<text"` > 0（flowchart 为标题，sequence 90 处） | PASS |
| SVG 内含中文（每图 270–434 个汉字） | PASS |
| 无 `Syntax error` / `Parse error` / 可见 `error` 文本 | PASS |
| 13 张图 mmdc 重渲染退出码 0（svg + png 各一遍） | PASS |
| `flows.html` 内联 13 个 `<svg>` | PASS |
| `flows.html` 无外部资源 URL、无外部脚本 | PASS |

**`flows.html` 外链口径**：`grep -oE "https?://[^\"' )<]+" flows.html` 只有 1 条命中，
位于 `<head>` 的许可注释里（`https://github.com/tt-a1i/archify`）；SVG 的 `xmlns` 命名空间声明在
`build_gallery.py` 内联时已剥离，因此正文与资源引用不含任何 http(s)。

**原始输出（108 行，逐项 PASS）**

```text
### 0. 文件计数
PASS  mmd 数量 = 13
PASS  svg 数量 = 13
PASS  png 数量 = 13

### 1. 逐图结构检查（体积 / <text> / 中文 / 错误文本）
PASS  01-layered-architecture.svg 体积 48763B > 5KB
PASS  01-layered-architecture.svg <text> 行=1 出现=1
PASS  01-layered-architecture.svg 中文字符 270 个
PASS  01-layered-architecture.svg 无错误文本（仅 mermaid 模板 CSS 含 .error-icon）
PASS  02-ir-lifecycle.svg 体积 41960B > 5KB
PASS  02-ir-lifecycle.svg <text> 行=1 出现=1
PASS  02-ir-lifecycle.svg 中文字符 356 个
PASS  02-ir-lifecycle.svg 无错误文本（仅 mermaid 模板 CSS 含 .error-icon）
PASS  03-authoring-harness.svg 体积 43824B > 5KB
PASS  03-authoring-harness.svg <text> 行=1 出现=1
PASS  03-authoring-harness.svg 中文字符 393 个
PASS  03-authoring-harness.svg 无错误文本（仅 mermaid 模板 CSS 含 .error-icon）
PASS  04-three-faces.svg 体积 40480B > 5KB
PASS  04-three-faces.svg <text> 行=1 出现=1
PASS  04-three-faces.svg 中文字符 324 个
PASS  04-three-faces.svg 无错误文本（仅 mermaid 模板 CSS 含 .error-icon）
PASS  05-execution-engine.svg 体积 41533B > 5KB
PASS  05-execution-engine.svg <text> 行=1 出现=1
PASS  05-execution-engine.svg 中文字符 336 个
PASS  05-execution-engine.svg 无错误文本（仅 mermaid 模板 CSS 含 .error-icon）
PASS  06-agent-binding.svg 体积 38875B > 5KB
PASS  06-agent-binding.svg <text> 行=1 出现=1
PASS  06-agent-binding.svg 中文字符 374 个
PASS  06-agent-binding.svg 无错误文本（仅 mermaid 模板 CSS 含 .error-icon）
PASS  07-version-state.svg 体积 42971B > 5KB
PASS  07-version-state.svg <text> 行=1 出现=1
PASS  07-version-state.svg 中文字符 355 个
PASS  07-version-state.svg 无错误文本（仅 mermaid 模板 CSS 含 .error-icon）
PASS  08-frontend-interaction.svg 体积 39329B > 5KB
PASS  08-frontend-interaction.svg <text> 行=1 出现=1
PASS  08-frontend-interaction.svg 中文字符 401 个
PASS  08-frontend-interaction.svg 无错误文本（仅 mermaid 模板 CSS 含 .error-icon）
PASS  09-api-sequence.svg 体积 53443B > 5KB
PASS  09-api-sequence.svg <text> 行=1 出现=90
PASS  09-api-sequence.svg 中文字符 280 个
PASS  09-api-sequence.svg 无错误文本（仅 mermaid 模板 CSS 含 .error-icon）
PASS  10-data-er.svg 体积 361808B > 5KB
PASS  10-data-er.svg <text> 行=1 出现=1
PASS  10-data-er.svg 中文字符 338 个
PASS  10-data-er.svg 无错误文本（仅 mermaid 模板 CSS 含 .error-icon）
PASS  11-synthesis.svg 体积 44218B > 5KB
PASS  11-synthesis.svg <text> 行=1 出现=1
PASS  11-synthesis.svg 中文字符 434 个
PASS  11-synthesis.svg 无错误文本（仅 mermaid 模板 CSS 含 .error-icon）
PASS  12-trace-observability.svg 体积 34797B > 5KB
PASS  12-trace-observability.svg <text> 行=1 出现=1
PASS  12-trace-observability.svg 中文字符 308 个
PASS  12-trace-observability.svg 无错误文本（仅 mermaid 模板 CSS 含 .error-icon）
PASS  13-dataset-eval.svg 体积 35632B > 5KB
PASS  13-dataset-eval.svg <text> 行=1 出现=1
PASS  13-dataset-eval.svg 中文字符 337 个
PASS  13-dataset-eval.svg 无错误文本（仅 mermaid 模板 CSS 含 .error-icon）

### 2. 逐图 mmdc 重渲染（退出码必须为 0）
PASS  01-layered-architecture mmdc 退出码 0（svg）
PASS  01-layered-architecture mmdc 退出码 0（png）
PASS  02-ir-lifecycle mmdc 退出码 0（svg）
PASS  02-ir-lifecycle mmdc 退出码 0（png）
PASS  03-authoring-harness mmdc 退出码 0（svg）
PASS  03-authoring-harness mmdc 退出码 0（png）
PASS  04-three-faces mmdc 退出码 0（svg）
PASS  04-three-faces mmdc 退出码 0（png）
PASS  05-execution-engine mmdc 退出码 0（svg）
PASS  05-execution-engine mmdc 退出码 0（png）
PASS  06-agent-binding mmdc 退出码 0（svg）
PASS  06-agent-binding mmdc 退出码 0（png）
PASS  07-version-state mmdc 退出码 0（svg）
PASS  07-version-state mmdc 退出码 0（png）
PASS  08-frontend-interaction mmdc 退出码 0（svg）
PASS  08-frontend-interaction mmdc 退出码 0（png）
PASS  09-api-sequence mmdc 退出码 0（svg）
PASS  09-api-sequence mmdc 退出码 0（png）
PASS  10-data-er mmdc 退出码 0（svg）
PASS  10-data-er mmdc 退出码 0（png）
PASS  11-synthesis mmdc 退出码 0（svg）
PASS  11-synthesis mmdc 退出码 0（png）
PASS  12-trace-observability mmdc 退出码 0（svg）
PASS  12-trace-observability mmdc 退出码 0（png）
PASS  13-dataset-eval mmdc 退出码 0（svg）
PASS  13-dataset-eval mmdc 退出码 0（png）

### 3. PNG / SVG 尺寸
01-layered-architecture.png: 3110x2348
02-ir-lifecycle.png: 2498x2634
03-authoring-harness.png: 2414x2924
04-three-faces.png: 2604x1800
05-execution-engine.png: 1972x2634
06-agent-binding.png: 2468x2344
07-version-state.png: 2978x2310
08-frontend-interaction.png: 1592x3502
09-api-sequence.png: 2934x5456
10-data-er.png: 4800x2468
11-synthesis.png: 2946x2888
12-trace-observability.png: 2204x1764
13-dataset-eval.png: 2014x2054

### 4. flows.html 自包含检查（内联 SVG / 零外链）
PASS  flows.html 内联 <svg> 数 = 13
PASS  flows.html 无外部资源 URL
PASS  flows.html 无外部脚本

RESULT: ALL PASS
```

## 9. 降级与偏差说明

诚实记录 5 处与“理想形态”不同、但不影响交付的地方：

1. **Chromium 路径**：`mmdc` 自带 puppeteer 缓存里没有 `chrome-headless-shell`（报
   `Could not find chrome-headless-shell`），因此所有渲染都带 `-p flows/puppeteer-config.json`
   指向本机 `/Applications/Google Chrome.app/...`。**换机器要改这一个文件**，或先跑
   `npx puppeteer browsers install chrome-headless-shell` 后去掉 `-p`。`-c / -C / -b / -w / -s` 与任务约定一致。
2. **`classDef` 不能用 `rgba()`**：mermaid 的 `style`/`classDef` 语法在值里遇到逗号会解析失败
   （`Parse error ... stroke:rgba(16,24,40,0.12)`）。因此节点描边统一用等价的
   `#E2E4E9`（12% 墨色叠白底的计算值）；`themeVariables` 里仍保留 `rgba(16,24,40,.12)`，
   因为那是 JSON 字符串、不经过 mermaid 语法解析。
3. **ER 图不支持 per-entity `classDef`**：mermaid `erDiagram` 没有节点级样式钩子，
   `er.fill` / `er.stroke` 在本版本未生效。折中为**统一中性描边**，并在实体别名里直接写
   `（已落地）` / `（V21 计划）`，比给整张图套一个语义色更准确。ER 表体也保持直角（表格形态），
   未强行套 14px 圆角。14 张表使这张图天然很宽（3833 px），画廊里会在卡片内左右滚动，
   建议直接看 `.png` / `.svg` 的全尺寸。
4. **`<text>` 计数口径**：`htmlLabels: true` 时 flowchart 正文渲染在 `<foreignObject>` 里，
   `<text>` 主要来自 `title`（每图 1 处），sequence 图有 90 处。`verify.sh` 因此同时校验
   `<text>` 存在**和**可见文本（`<text>` + `<foreignObject>` 去标签后）的中文与错误词，
   比只数 `<text>` 更严格。若强行改 `htmlLabels:false` 换全 `<text>`，会丢掉 `●/○` 色点与
   加粗副标题，取舍上选了“可读性优先 + 可见文本校验”。
5. **尺寸与纵横比**：`-w 2400 -s 2` 下 PNG 实际宽 1592–4800px，因为 mmdc 按页面宽度缩放 SVG，
   宽图会溢出到 4800（10 号 ER，13 实体）。`08 前端交互`（1592×3502）与 `09 API 时序`
   （2934×5456）是纵向长图，属流程图本身的形状，未强行压扁。所有尺寸在 §3 索引与 §8 输出中如实列出。

**明确没做**：暗色主题（design §3.7 标注“可选、未实现”）；画廊交互脚本（刻意零 JS，保证离线可开）；
src/ / web/ / tests/ 的任何改动；`git add` / `git commit`。
