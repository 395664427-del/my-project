# Research · 030 场景 Playbook 与动态工作流

**Feature**: `030-scenario-playbook` | **Date**: 2026-11-04 | **Spec**: [spec.md](./spec.md)

本文件只记录**已定稿的工程决策**：每条给「决定 / 理由 / 备选为什么不行」。事实基线以当前仓库代码为准；
未落地的部分在每条里显式标 **未实现**，不把计划写成现状。

---

## R1 · IR 用哪一套：015 PackFlow 裁剪，还是扩 023 Recipe？

**决定**：新建 `packflow@1`。字段集固定为
`schema_version / flow_id / version / pack_id / display_name / description / applicable_scenes /
inputs / outputs / evidence_contract / budgets / claim_ceiling / nodes / monitoring / provenance`；
节点用 `needs` 表达 DAG（不是自由边表）；`extra="forbid"`；`semantic_hash()` 对 `model_dump(mode="json")`
排序后 SHA-256，不含布局/创建时间。

**理由**：029 manifest 只有声明，没有「先做什么、做完的标准、失败怎么办」；023 Recipe 没有类型化端口、
证据契约、预算、失败语义。IR 要同时被 lint、编译器、解释器、agent 绑定、自然语言讲解消费，
必须是唯一语义源，且**同内容同哈希**（SC-011）。

**已实现**：`src/panoptes/scenario/playbooks/schema.py`、6 份 `builtin/*.yaml`、`loader.py`。
**未实现**：`ui.layout`（布局不进 IR，前端按 DAG 深度算）、无界循环/递归（FR-017 明确禁止）。

**备选**：
- 扩 023 Recipe：Recipe 是对话配方，缺端口类型/证据/预算，扩到最后等于重写一套 IR，还会污染对话执行。
- 直接上 015 全量：包含编辑器布局、未定的分支语法；先裁剪出可执行子集，015 仍是上位需求。

---

## R2 · `skill.*` 不透明节点的边界

**决定**：6 个内置包各注册一个 `skill.<pack_id>` 节点：
`inputs={video, window?}`，`outputs={events, coverage, report}`；`cost=compute`、`l_tier=L1`、
`deterministic=true`、`failures=[unavailable, timeout, budget_exceeded]`。内部仍调用现有管线，
IR 不暴露 P0–P6 细节；handler 缺失时返回 `handler_missing` 并按 `on_failure` 处置，不静默成功。

**理由**：SC-001 要求 6 个包逐字段等价，先包住才能证明「Playbook 不是第二份文档」；同时避免把领域逻辑
写进平台层（宪法 VII）。**未实现**：真实 handler 仍未接（`capabilities/node_adapters.py` 只有 registry 骨架），
当前 6 份 YAML 可加载/校验，但不能真跑视频。

**备选**：
- 一次把 6 个包拆成原子节点：工期与回归风险不可控，且会把领域阈值写进平台。
- 每个包写一份独立执行器：与现有 `scenario/packs` 重复，双份真相。

---

## R3 · Claim 上限怎么真正生效

**决定**：三层同时收口：
1. **schema**：`claim_ceiling=confirmed` 必须 `fine_coverage_for_confirmed=true`、`measurement` 在
   `required_evidence`、且至少一个 `measurement` 节点，否则构造即失败。
2. **validate/lint**：发布前检查证据契约、覆盖下限、否定结论的负发现要求。
3. **运行时**：`claim.emit` 节点输出里出现 `confirmed` 而 flow 上限不是 `confirmed` → 抛
   `ClaimCeilingExceeded`，节点记 `failed`，事件落 trace。

**理由**：只靠 lint 可被绕过；只在报告后处理会把证据丢掉。agent 面最高 `suspected` 是产品安全边界
（FR-011/SC-003/SC-011）。**已实现**：schema + `execute.py` 的运行时拦截。**未实现**：与真实
`claim.emit`/报告管线联通。

**备选**：
- 只在发布时检查：运行期 agent 仍可能越级。
- 只在运行时拦：作者写 IR 时没有即时反馈。

---

## R4 · Agent 绑定是「建议」还是「硬约束」

**决定**：硬约束。IR 决定可用节点、工具白名单、窗口上限、调用/帧/成本预算、`claim_ceiling`；
agent 只允许在**窗口 / 工具 / 顺序**上偏离，且每次偏离写 `deviation` 事件；新增节点或工具直接拒绝并记事件。
重规划有上限（默认 2 次）与触发类型（覆盖不足/冲突/失败/预算）。

**理由**：用户要「动态意图理解/规划/执行/监控」，但审计要能回答「为什么它看了这里」。硬约束 + 有界偏离
是同时满足动态性与可追责的最小方案（FR-023–FR-026、SC-005）。

**备选**：
- 软建议：agent 可无限加工具，成本与结论都不可控。
- 完全固定流程：失去开放问题/未知视频的探索能力。

---

## R5 · 运行记录：复用 `recipe_runs` 还是新建 `playbook_runs`

**决定**：复用 `recipe_runs` / `recipe_steps`，V21 增列
`flow_id / flow_version / ir_hash / claim_ceiling / deviations_json / face / eval_run_id`；
逐节点状态继续写 `run_events`，前端 `reasoning-workbench` 直接消费。**不建第二套观测。**

**理由**：报告页、任务页、Agent 轨迹、审计已经围绕 `recipe_runs + run_events` 建好；新表会分裂视图，
也会让“同一运行两个状态”成为常态（AGENTS.md 已记录过类似口径问题）。

**备选**：新建 `playbook_runs` 表（查询简单但双份真相，前端要写两套适配）。

---

## R6 · `playbook_ref` 怎么挂到 029 契约

**决定**：在 `PackManifestV2` 增**可选** `playbook_ref: str = ""` / `agent_policy_ref: str = ""`；
`kind=workflow|hybrid` 且 `playbook_ref=""` → 安装/加载失败；内置包用 `builtin:<pack_id>`，
外部包用包内相对路径（拒绝 `..`、绝对路径、符号链接逃逸）；旧 manifest（无这两个字段）继续合法。
**不**在 030 升级 `kind` 或引入 `faces`（那是 029 v3 提案）。

**理由**：029 刚落地 `kind/analysis_mode/pack_installations`，030 只做增量最稳；`faces` 会与 029 并行
收口冲突（spec Clarifications、FR-043/044）。

**备选**：
- 立即上 `(namespace, pack_id)` + `faces`：与 029 现有实现/测试冲突，且 030 不需要。
- 单独建 pack→playbook 映射表：多一套真相，安装/卸载要双写。

---

## R7 · 合成（“让 agent 自己造 workflow”）的范围

**决定**：三模式分权：
- **文本/文档 → 草稿 IR**：租户作者可用；节点只能来自注册表；无法实现返回 `capability_gap`。
- **现有包 + 新描述 → 变体**：只改参数/阈值/负条件，输出与基准 diff。
- **示例视频 → 候选 IR**：**仅内部作者化助手**，不暴露租户 API/UI；必须在留出视频 dry-run，标「候选/未验证」。
三类产物都**不能自动发布**，必须人审 + dry-run + shadow。

**理由**：文本/文档是低风险编排；视频归纳会引入检测器/阈值猜测，必须内部兜底（spec Clarifications、
FR-028–FR-033、SC-006/007）。**未实现**：`synthesis.py` 尚不存在。

**备选**：全开放给租户（注入与误发布风险）；完全不做（用户明确提出要造 workflow）。

---

## R8 · 版本、发布指针与任务 pin

**决定**：版本行**不可变**（整份 IR JSON 落库 + `semantic_hash`）；发布只移动 `playbook_live` 指针；
任务提交时 pin `(flow_id, version, semantic_hash)`，运行中不换版本；回滚只影响新任务。
只改布局不产生新语义版本（布局本就不进 IR）。

**理由**：改一个阈值不能变成生产事故（FR-035、SC-012）。整份 IR 落库让历史可重放，不依赖代码分支。

**备选**：可变草稿（不可审计）；git 式分支（对值班/作者过重，且要处理合并）。

---

## R9 · API 归属：新命名空间还是复用 `/api/recipes`

**决定**：新命名空间 **`/api/playbooks`**；读写都走它。**读 trace** 复用
`GET /api/agent/runs/{id}/events` 与 `run_events`；**不**复用 `/api/recipes` 的写接口。

**理由**：Recipe 是「对话里怎么编排工具」，Playbook 是「一个场景的可发布 SOP」；两者生命周期、权限、
版本语义不同。混用会让 023 的 override 与 030 的版本互相踩。015 的 `/api/agent/flows` 只是设计稿，
未实现，且与 011 的 agent 命名空间重叠，故不采用。

**备选**：扩 `/api/recipes/{id}/graph`（省事但语义污染）；用 `/api/agent/flows`（与 011 冲突）。

---

## R10 · 聊天输入坞的执行模型：同步请求还是异步作业

**决定**：**异步作业**。`POST /api/playbooks/{flow_id}/harness/instructions` 返回 `job_id`；
前端 1s→3s 退避轮询 `GET .../harness/jobs/{job_id}`；阶段固定为
`read_ir → generate_patch → validate → dry_run → diff → proposed_version`；
`POST .../apply` 才落草稿/新版本，必须带 `expected_semantic_hash` 乐观锁；高风险参数需显式确认。
不执行任意代码、不直接改仓库文件。

**理由**：模型产补丁是秒级到十秒级，同步 HTTP 会超时；作业化让用户可以切版本/看节点而不阻塞（design §3.9）。
补丁先预览后应用，避免“一句话改坏生产”。

**备选**：
- 同步：前端超时、重试会重复计费。
- 直接改草稿：不可审，且失败会留下半应用状态。

---

## R11 · 补丁操作集与 diff 粒度

**决定**：只允许 5 类操作：`rename / set / add / remove / reorder`；`set` 只能改白名单字段
（label、rationale、acceptance、on_failure、checkpoint、params、when、order、model 档位等），
**不能**改 `flow_id/version/schema_version`，也不能新增节点类型；整包一次性校验，失败**不半应用**；
diff 以节点/边/字段为单位，前端展示「语义 diff」而不是文本 diff。

**理由**：023 已验证这套操作能覆盖「改名/加检查点/调阈值/换顺序」；有限操作可枚举、可校验、可审计。
高风险字段（确认门槛/区域/模型档位）单独要求确认与留痕（FR-033）。

**备选**：自由 JSON Patch（可改任意字段，等于执行任意语义）；整份替换（diff 不可读）。

---

## R12 · dry-run 与数据集评测的边界

**决定**：
- **dry-run**：只做加载 → schema/端口/能力/证据/预算校验 → 编译 → 预算与调用估算；**零模型调用、零 token**；
  P95 ≤ 200 ms。
- **评测**：数据集（正/负/边界 + holdout）批量跑真实/回放；输出准确率/召回/覆盖/成本/时延 + 逐样本 trace +
  版本对比；无 GT 的数据集必须显式 `gt_status=missing`，不得显示「通过」。

**理由**：dry-run 必须便宜到可以每次保存都跑；评测必须能回答“这个版本到底行不行”，而不是“跑通一条视频”。

**备选**：dry-run 调模型（贵且不稳定）；只做单视频试跑（不可比、不可回归）。

---

## R13 · 前端形态：零构建还是引入框架

**决定**：沿用**零构建 ES module**：`web/playbook.html` + `web/app/views/playbook.js` + `web/app/playbook.css`，
通过 `shell.js` 挂载；颜色/圆角/阴影只走 `tokens.css / harmony.css`；SVG 手绘分层图。
页面状态集中在一个 `state` 对象，URL query（`pack/flow/version/mode/tab/node/run`）同步，刷新可恢复。

**理由**：全站 21 个页面都是零构建；引入 React/Vite 会改变部署与缓存策略，收益不抵成本。图规模
≤60 节点，SVG 足够。

**备选**：React/Vite（新构建链）；服务端渲染（改架构）。

---

## R14 · 实时更新：SSE、WebSocket 还是轮询

**决定**：
- 首屏用并行 `GET`。
- 运行/harness 作业用**退避轮询**（1s → 2s → 3s，上限 30s；页面隐藏时暂停）。
- `GET /api/playbooks/{flow_id}/runs/{run_id}/events` **只有显式 `Accept: text/event-stream` 才返回 SSE**，
  其它一律 JSON 快照（含空 `items` + `terminal:true`）。

**理由**：AGENTS.md 已记录过「浏览器默认 `Accept: */*` 落进 SSE、请求永不结束、工作台空白」的真实故障；
默认 JSON 快照是防回归的硬约束。轮询足够覆盖作业状态，且断线可恢复。

**备选**：WebSocket（运维与鉴权成本）；纯 SSE（代理/浏览器兼容与上述故障）。

---

## R15 · 错误信封与双语

**决定**：沿用平台**嵌套**错误信封 `{error:{code, message, request_id, lang, detail_zh, detail_en, details}}`
（`app.py::_error_response` 实测形态；新增 code 必须补 `messages.ERRORS`）；HTTP 状态由 `code` 映射
（`invalid_input=422`、`not_found=404`、`playbook_stale_draft=409`、`forbidden=403`、`rate_limited=429`）；
跨租户与不存在**同形 404**；前端按 `code` 渲染可操作建议，不解析 `detail` 字符串。
新增用户可见字符串同批 zh/en，缺翻阻止发布。

**理由**：既有 `api_error` / `lang_response` 已是全站模式；前端要能分支处理（重试/去授权/改输入）。
宪法 IV 要求双语完备。

**备选**：只返回一条 `detail` 字符串（前端无法分支，中英混排）。

---

## R16 · 流程图布局与可读性

**决定**：按 `needs` 深度分列的分层 DAG；同层可并行；**层数 ≥6 自动竖排**；单图 ≤60 节点；
边用贝塞尔曲线，分支/异步/影子用虚线；节点卡只放「标题 / 类型 / 关键 badge」，细节进右栏检查器；
节点/边不交叉优先于紧凑。

**理由**：用户要「清晰展示识别处理逻辑」；密集大图会退化成蜘蛛网。现有 023 `flow.js` 与 030 演示页
已验证分层 SVG 可行。

**备选**：自由拖拽（要持久化布局、多人冲突）；自动布局库（新依赖、不可控）。

---

## R17 · 缓存、幂等与乐观锁

**决定**：
- 确定性节点内容寻址缓存：`key = sha256(ir_hash + node_type + params_hash + input_hash + tool_version)`；
  模型节点标 `non_deterministic`，记录 model / prompt_version / seed，不参与“重放一致”声明。
- 写接口支持 `Idempotency-Key`（24h 去重）。
- 草稿保存/补丁应用/发布用 `If-Match: <semantic_hash>` 乐观锁，冲突 409 并返回当前哈希。

**理由**：SC-008 要求确定性节点重放一致；防止双击/重试造成重复版本或重复计费。

**备选**：不缓存（成本/时延）；全局缓存（跨 IR 污染）。

---

## R18 · 权限、租户与审计

**决定**：角色四类：`author`（写草稿/发指令）、`reviewer`（校验/评审/发布）、`admin`（回滚/删除/权限）、
`operator`（运行/查看 trace）。读操作收窄 `tenant_id`，写收窄 `tenant_id + user_id`；
跨租户/不存在同形 404。发布、回滚、高风险参数确认写 `playbook_audit`。

**理由**：宪法租户隔离；发布是治理动作，不能作者自审自发。审计要能回答「谁在什么时候把阈值从 A 改成 B」。

**备选**：登录即可发布（越权与误发布风险）。

---

## R19 · trace 事件与三视图

**决定**：事件序列固定为
`plan_recorded → node.started* → node.finished* → (node.degraded | deviation | plan_revised)* →
plan_executed → flow.finished`；payload 带 `node_id / status / cost / frames / evidence_refs / coverage`；
作者视图（IR + SOP 文本）、值班视图（逐节点状态/成本/覆盖）、审计视图（plan vs actual + 未看区间 + 版本）
共享同一份 trace；报告中每条 Claim 可跳到帧区间 / 测量值 / 模型原话。

**理由**：SC-004 要求 trace 100% 可回放、三态 100% 可见；共用一份 trace 避免“报告说一套、trace 说一套”。

**备选**：每个视图单独埋点（数据漂移）。

---

## R20 · 数据集与 GT 的诚实口径

**决定**：数据集由 `playbook_datasets` + `playbook_dataset_samples` 管理，样本带
`group=positive|negative|boundary`、`expected`、`holdout`；无 GT 时 `gt_status=missing`；
评测指标只在有 GT 的样本上算准确率/召回，其余只报覆盖/成本/时延，并显式列出未标注数。
版本对比必须同数据集、同阈值、同样本集。

**理由**：AGENTS.md 反复强调“不得把 fixture 当真实召回”；用户要数据集孵化，就必须让“没标注”可见。

**备选**：把无 GT 样本也计入准确率（虚假指标）。

---

## R21 · CLI 与 CI

**决定**：`panoptes playbook list|show|validate|dry-run|run|publish|rollback` 与 HTTP 共用 service 层；
CI 跑 `validate` + `sop_lint` + contract schema 漂移 + import 方向检查。发布门禁与 API 一致。

**理由**：无 UI 也能治理；评审可在 CI 看到具体节点/字段错误。

**备选**：只做 UI（不可脚本化、不可 CI）。

---

## R22 · 分期与演示策略

**决定**：
- **M0（已部分落地）**：IR + 节点注册表 + 6 份 YAML + validate/lint/compile/最小执行器 + 契约导出。
- **M1**：真实 `skill.*` handler + 6 段 golden 等价；`playbook_ref` + V21。
- **M2**：`/api/playbooks` 读接口 + 页面真实 IR（只读）+ trace 叠加。
- **M3**：harness 作业（指令→补丁→校验→dry-run→diff→apply）+ 版本切换/历史。
- **M4**：数据集评测 + 版本对比。
- **M5**：发布/回滚/影子 + 权限/审计。
前端在 M2 前用 `?demo=1` 演示数据并显式徽章；**禁止**用假数据冒充已接后端。

**理由**：用户要先看到闭环，但后端未就绪；分期让每一步都可验证、可回退。

**备选**：等后端全好再上前端（不可见、反馈慢）；假数据当真实（违反诚实降级）。

---

## 未决 / 需在实现前确认

| 编号 | 问题 | 默认处置 |
|---|---|---|
| O1 | 租户作者能否保存文本合成草稿（不是视频） | 允许，但只能 `draft`，发布仍需 reviewer |
| O2 | 数据集样本是否允许租户上传视频 | v1 只允许选择已有 `videos`，不新增上传通道 |
| O3 | 影子执行是否计入成本预算 | 单列 `shadow_cost`，不占生产预算，但计入租户配额 |
| O4 | `playbook_ref` 指向外部包时如何做内容哈希 | 规则文件按路径前缀参与 canonical 哈希（沿用 029 `hash_util.py`） |
| O5 | 是否允许一个 pack 多份 Playbook | v1 一包一主 Playbook；变体用 `variant_of` 字段另存 |
