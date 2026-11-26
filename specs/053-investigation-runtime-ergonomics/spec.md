# Feature Specification: 勘查运行时止血、预算单源闭环与业务优先交付（`053-investigation-runtime-ergonomics`）

**Feature Branch**: `053-investigation-runtime-ergonomics`  
**Created**: 2026-11-20  
**Status**: Active / Implementing  
**Migration Slot**: 无新增（复用 `043 V30` / `041 V31`）  
**Upstream Contracts**: [Constitution v1.6.0](../../.specify/memory/constitution.md)、[051 investigation-delivery-reliability](../051-investigation-delivery-reliability/spec.md)、[052 investigation-tool-reliability](../052-investigation-tool-reliability/spec.md)、[specs/_registry/README.md](../_registry/README.md)

---

## 0. 背景与现场实证（2026-11-20 深夜，051/052 之后）

在 `051/052` 解决轨迹 `ArtifactRef` 去重、`coverage_cube` 投影、账本 entries 256 滚动聚合与复核容错之后，2026-11-20 晚间对 `var/platform.db` 最新实跑记录复盘，锁定 **4 组仍在阻断业务体验与稳定性的直接缺陷**：

| # | 现场现象 | 代码根因实证 | 影响 |
|---|---|---|---|
| **E1** | `## Final status: the gate cannot be closed in this run` / `The steering message says budget remains; the tool backend disagrees... budget_exceeded:tool_calls`（`m_9563fcd2a71bd329`、`m_852189571a593756`、`m_bd392fae9c24867d`） | ① `agent_runtime.py` `reentry > 0` 把工具额度硬压成 `rem_tools = max(3, ...)`；② `SessionRuntimeAdapter` 重入未继承先前的 `_zoom_call_count` 导致误触发 `ambiguity_needs_zoom`；③ `TaskCompletionRail` 只查 `BudgetLedger`（还剩 40 次）持续注入 `"budget remains"` steering，而 `ToolPolicy` 拦截 `HarnessBudget` 拒绝所有工具（连 `propose_stop` 本身也被拒）；④ `ToolPolicy` 吞掉异常且 `_synthesis_trigger_reason` 看到模型抱怨文里的时间戳就不重综合，把内部死锁吐槽直出为业务答案 | 短中长片重入时频繁死锁吐内部报错文本 |
| **E2** | 上来就是 `AnswerInsufficient evidence` + 260 字 `[Review provenance]`，且交通 16.6s / 铁路 19.3s / 篮球 82.5s / 内镜 15s / 地铁 30m **全部显示** `Completed with degradation` | ① `core.py` `_apply_independence_disclosure` 强行将非独立声明前置到 `answer["text"]` 第 1 行（压过业务结论）；② `core.py` 把单模型 `independent_review_unavailable` 的 `partial` 与真实故障混标为 `execution_status="degraded"`；③ `core.py` `cov_sufficient` + `loop/runtime.py:unseen()` 把长片 `sampled` (`not_fine`) 并入 `unseen`，且 `0.94s` 未知尾部把整段 `130s` `sampled` 改写成 `unknown`，导致 `cards.js` 紧邻 `Answer` 亮红牌 `Insufficient evidence` | 正常完结与单模型部署也被当成故障，用户第一眼看不到业务结论 |
| **E3** | 长视频显示 `12 evidence step(s) · 2999.7s` 且 `2,053.7s` 花在 LLM 思考上、后半段仍有遗漏与超时降级（30m 地铁 `run_1fb49614b8b71d0f53a94c50`、`run_d0b3d89332100cba605091ef`） | ① `assistant.py:Reply.meta` 硬截断 `tool_trace[:12]`（实际执行 119 步只显示 12 步）；② `TaskPlanningRail` 将每步变化的 `r{rev}` 注入系统 `prompt_builder`（`priority=40` 位于 `SkillUseRail` `priority=45` 之前），每步打破 Prefix KV Cache；③ `VisualWorkingMemoryProcessor` 将全部 `[PIN]` 拼在头部后执行 `[:6000]` 截断，挤掉 `[NEG]` 与近期详情 | 真实步数被隐藏、KV Cache 频繁失效拖慢长片至 3000s 超时 |
| **E4** | 地铁 30m 尾部出现 `budget_balance_unknown` | ① `_NON_MEDIA_ZERO_TOKEN_TOOLS` 漏掉 `get_evidence` 等零代价非媒体读取工具，写入 `decoded_frames=None, storage_bytes=None` 毒化 `BudgetLedger`；② `HarnessRuntime.run` 捕获 `TimeoutError` 时丢弃 `usage_sink` 已累加的真实主循环 token/call 用量 | 可用余额与已耗成本被 `None` 毒化 |

> **与后续规格边界**：本 spec 负责上述 **运行时止血、预算单源对齐、业务优先交付、KV 前缀稳定与诚实账本补全**（不改 `handle_turn`、零 DB 迁移）。跨片冷建档/三源唯一时基与五级上下文归 [`047`](../047-long-video-tiered-context/spec.md)，站台客流统计台账归 [`048`](../048-station-passenger-analytics/spec.md)。

---

## User Scenarios & Testing *(mandatory)*

### User Story 1 - 重入与预算收敛不再发生 Rail/ToolPolicy 死锁与内部报错泄漏 (Priority: P1) 🎯 MVP

当调查进入重入核查或任意工具达到 `HarnessBudget` / `BudgetLedger` 上限时，完成门与工具策略读同一份预算状态；控制类/只读记忆工具（`propose_stop`、`recall_observation`、`get_conversation_context`）永远不被 `before_tool()` 卡死；若仍出现预算耗尽或控制死锁文本，系统自动转为基于已采集真实观测的证据驱动业务综合回答。

**Independent Test**:
- 单测复现 `HarnessBudget.tool_calls` 耗尽场景：`propose_stop`/`recall_observation` 仍可调用、`HarnessBudget.can_afford()` 返回 `False`、`TaskCompletionRail.after_model_call()` `blocked_stop=False` 并放行停止、绝不发出 `"budget remains"`。
- 单测验证 `reentry > 0` 配额继承 `BudgetLedger` 剩余额度与已有 `_zoom_call_count`，不会压成 `3` 次或误报 `ambiguity_needs_zoom`。
- 单测验证包含 `"budget_exceeded:tool_calls"` / `"gate cannot be closed"` + 时间戳的模型吐槽文本会触发 `_synthesis_trigger_reason` 重综合，不会直出给用户。

### User Story 2 - 永远先回答业务结论，诚实区别“单模型自审”与“运行降级/证据不足” (Priority: P1) 🎯 MVP

用户看到的第一行永远是直接针对业务问题的结论（`## 核心结论` / `## Direct Answer`、时间线与结果表格）；非独立双模型口径声明作为结构化元数据与末尾注记保留（满足宪法 V）；仅缺第二独立模型的单模型全量通过运行不再误报 `Completed with degradation`，`sampled` 粗扫覆盖的长片不再因为尚未逐帧细看非热点空窗而被错误标记 `Insufficient evidence`，前端如实展示完整工具步数而非硬截为 `12`。

**Independent Test**:
- 单测验证单模型下 `reconcile_verified_answer_body` 后，`answer["text"]` 以业务结论开头，不再以 `【复核口径声明】`/`[Review provenance]` 开头；`answer["review_provenance"]`、`answer["independent_endorsement"] == False`、`answer["limitations"]` 与文末披露完整保留（宪法 IV/V）。
- 单测验证 `_annotate_answer_stop_status` + `agent_api._build_chat_payload` 在 `stop_reason == ["independent_review_unavailable"]` 且无实测故障时：`execution_status == "completed"`、`answer["self_reviewed_only"] == True`、`answer["execution_degraded"] == False`；存在 `timeout`/`verification_rejected`/`budget_limit_reached` 时仍严格保留 `execution_status == "degraded"`。
- 单测验证 `loop/runtime.py:unseen()` 不再把 adjacent `0.9s` `unknown` 污染到整段 `130s` `sampled`；长片 `sampled + inspected >= 95%` 且 `unknown` 极短时不把 `evidence_coverage.sufficient` 与 `cards.js` 徽章错标为 `Insufficient evidence`。
- 单测验证 `Reply.meta()["tool_trace_total"]` 保留真实总步数且取消 `tool_trace[:12]` 在计数口径上的误导。

### User Story 3 - 冻结 KV 前缀、保护工作记忆尾部，消除零代价工具成本毒化 (Priority: P2)

`TaskPlanningRail` 不在静态系统前缀中随每步变更 `r{rev}`；`VisualWorkingMemoryProcessor` 在 6000 字符截断预算内优先保护 `[NEG]`、`active_notes` 与最近 `[FOLDED]` 指针不被全量 `[PIN]` 挤掉；`get_evidence` 等非媒体读取工具记零而非 `None`，`HarnessRuntime.run` 超时仍回传 `usage_sink` 已采集主循环成本。

**Independent Test**:
- 单测验证多轮 `working_set_revision` 推进而开环/缺口语义不变时，`TaskPlanningRail` 不重写系统提示词前缀，且 `SkillUseRail` 优先于动态规划提示；
- 单测验证 80+ 条 `[PIN]` 下 `VisualWorkingMemoryProcessor` 输出仍完整保留 `[NEG]` 与最新 `active_notes`；
- 单测验证 `get_evidence` `_session_outcome` 不产出 `None` 维度；超时分支保留已收集 `usage_sink` 供主循环入账。

---

## Functional Requirements

- **FR-001 (预算单源对齐)**: `HarnessBudget.can_afford()` 必须同时检查 `max_tool_calls`、`max_iterations`、`max_input_tokens`、`timeout_s` 与工具拒单标记；`SessionRuntimeAdapter` 将 active `HarnessBudget` 传入 `TaskCompletionRail.budget_remaining_fn`。
- **FR-002 (控制工具豁免)**: `ToolPolicy` 对纯收口/记忆回溯工具（`propose_stop`、`recall_observation`、`get_conversation_context`）在合法角色校验通过后豁免 `before_tool()` 次数扣减；`list_my_capabilities` / `get_evidence` 不得写 `decoded_frames=None, storage_bytes=None`。
- **FR-003 (重入状态与额度继承)**: `agent_runtime.build_session_turn_runner` 在 `reentry > 0` 时结合 `BudgetLedger.remaining("model_calls")` 与 `reopen_feedback` 计算合理 `max_tool_calls`（不再压成 `3`）；`SessionRuntimeAdapter.run` 播种历史已执行的 `zoom` 计数到 `_zoom_call_count`。
- **FR-004 (死锁文本兜底综合)**: `SessionRuntimeAdapter._synthesis_trigger_reason` 检测内部预算死锁/拒单特征文本（如 `budget_exceeded:tool_calls`、`gate cannot be closed`、`steering message says budget remains`）或 `tool_budget_exhausted` 标志，在已采观察非空时触发证据驱动业务重综合。
- **FR-005 (业务结论优先与结构化自审)**: 废止 `051 T019` 的“前置置顶”排版要求；`reconcile_verified_answer_body` + `_apply_independence_disclosure` 必须保证 `answer["text"]` 首页/首段即业务结论，非独立口径写入 `answer["review_provenance"]`、`answer["limitations"]` 与文末注记（宪法 IV/V）。
- **FR-006 (区分单模型自审与真实执行降级)**: `_annotate_answer_stop_status` 区分 `self_reviewed_only` 与 `execution_degraded`；`agent_api._build_chat_payload` 与 `web/app/cards.js` 对“无运行/核验故障、仅无独立第二模型”的回合显示已完成 + 温和自审标签，真实 `timeout/budget/rejected/open` 仍严格显示 `Completed with degradation`。
- **FR-007 (长视频覆盖真相与步数诚实)**: `loop/runtime.py:unseen()` 按真实区间边界切分 `unknown` 与 `not_fine`，禁止微小尾差污染大段 `sampled`；`_annotate_answer_stop_status` / `cards.js` 不因长视频含 `not_fine` 空窗把全过复核结论误判为 `Insufficient evidence`；`Reply.meta()` 与 `chat.js` 如实显示完整证据步数（取消 `12` 步假封顶）。
- **FR-008 (KV 稳定、VWM 尾保护与超时成本保留)**: `SkillUseRail` `priority=30` 先于 `TaskPlanningRail` `priority=90`，`TaskPlanningRail` 按语义摘要去抖并取消头部高频 `r{rev}`；`VisualWorkingMemoryProcessor` 按配额优先级拼装（`[NEG]` + 最新明细 + 近期折叠指针优先于早期全量 `[PIN]`）；`HarnessRuntime.run` 超时保留已采集 `usage_sink`。

## Success Criteria

- **SC-001**: 死锁与内部吐槽拦截全单测通过（3 个新增 053 测试文件 + 更新后的 `051` 契约测试全绿），`propose_stop` 在 `tool_calls == max_tool_calls` 时不再被拒。
- **SC-002**: 所有已验证单模型回答均以实质业务结论（非 `[Review provenance]`）起头；无运行故障的单模型回合 UI `execution_status == "completed"`；长片 99%+ 覆盖且无 `verification_rejected` 时不误亮 `Insufficient evidence`。
- **SC-003**: `scripts/dispatch_fingerprint.py --check` 输出与改造前完全一致（`handle_turn` 零改动）；`scripts/check_i18n.py --check` `missing=0`；`scripts/check_session_architecture.py --check --tree WORKTREE` 通过（若有受指纹变化须完成显式 baseline 评审）。
- **SC-004**: 真实网关复测（暴力 162s / 交通 16.6s / 地铁 1800s）无 `steering vs tool_calls` 死锁、业务结论位于第一段、展示真实证据步数而非 `12`。
