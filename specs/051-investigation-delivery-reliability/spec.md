# Feature Specification: 勘查交付可靠性（Investigation Delivery Reliability）

**Feature Branch**: `051-investigation-delivery-reliability`

**Created**: 2026-11-20

**Status**: Implementing（第一波 L0.1/L1.1/L5.1 + 第二波 L3.1/L2.1/L2.2/L0.2/T022 离线完成 21/22；SC-006 真实回归已跑——结构修复确证生效、内容质量待 L4；仅 T019/L4 原建议延期开放）

**Input**: User description: "当前跑任务基本都会降级（Completed with degradation），看今早历史任务为什么降级，很多分析结果不理想，审核到底是什么问题，是方案有问题么" → 审计后 "系统思考如何解决" → "按建议来"。

**修订关系**: 本特性修复 [`043-unified-investigation-session`](../043-unified-investigation-session/spec.md) 停止门所消费的事实层（记账/证据传输/落库），使 `answered` 可达。
设计依据：[`050/design-degradation-resolution.md`](../050-budget-uplift-honest-delivery/design-degradation-resolution.md)；审计证据：[`050/validation.md §5`](../050-budget-uplift-honest-delivery/validation.md)。
**不放宽任何诚实门**（宪法 V）；不新建第二执行器；不新增 DB 迁移槽（复用 V30 `investigation_evidence_edges`/`investigation_findings` 与 V31 `agent_run_events`）。

## 问题陈述（审计结论）

2026-11-20 上午三条 run（暴力 331s / 地铁 1248s / 交通 278s）均**非预算触顶**（« 1800s/3000s），
而是模型主动停止后被 StopPolicy 打回。降级来自三类：① 门消费坏事实（并行成本竞态 → 余额 unknown；
trace 数组限值杀死密集检测证据；证据图不落库）；② 不可履行的通用交付/问题占位；③ 真实内容错误被复核正确拦截。
恶性循环：成本竞态 → `budget_balance_unknown` → `can_continue=False` → **已建好的定向补证重入被锁死**。
本特性第一波修事实层（①），断开恶性循环、通电重入、恢复覆盖与可审计性。②③ 属后续波次（L2/L3/L4）。

## User Scenarios & Testing *(mandatory)*

### User Story 1 - 并行取证的成本不再串账，余额可知，补证重入通电 (Priority: P0)

模型单轮发多个窗口调用并发执行时，每个调用的成本必须归属其自身；账本余额必须是已知态，
使复核拒绝后的定向补证重入能够真正执行，而不是被 `budget_balance_unknown` 永久锁死。

**Why this priority**: 审计实证（trc_3b54 seq14 一个 scan 挂 6 条含邻窗成本；seq18/134 只有 unknown 回退条；
ledger `model_calls.used=None`）。这是"基本都降级且无法自愈"的最高杠杆根因。

**Independent Test**: 离线并发单元测试——并发 N 个 mock 工具调用各自产生成本，断言每个 invocation 的条目数/归属正确、
无 unknown 回退条、ledger 各维度 used 非 None、限额内 `balance_state=within_limit`；并断言余额已知时
`StopDecision.continue_investigation` 在有 reopen 指令 + 可执行动作时为 True。

**Acceptance Scenarios**:
1. **Given** 5 个并发 scan 各产生 1 decode + 1 vision 成本，**When** 各自提交，**Then** 每个 invocation 恰挂自己的 2 条，无串账、无 unknown 回退条。
2. **Given** 一轮取证结束且未触顶，**When** 投影 ledger，**Then** `model_calls.used`/`wall_s.used` 非 None，`balance_state ∈ {within_limit, near_limit}`。
3. **Given** 复核拒绝某 claim 且生成了带 next_actions 的 reopen 假设、余额已知、未触顶，**When** 驱动停止判定，**Then** `continue_investigation=True`，重入实际执行。

---

### User Story 2 - 主循环模型时间入账，墙钟不再失真 (Priority: P0)

ReAct 主循环的模型调用（非工具内视觉调用）必须计入账本墙钟/调用数，使 ledger 墙钟≈实际墙钟，
消除"只记工具墙钟"造成的余额未知与审计失真。

**Why this priority**: 实测 ledger wall 199s vs 实际 331s（暴力 run）；主循环模型时间未入账是 `budget_balance_unknown` 的第二来源。

**Independent Test**: 离线——模拟主循环 N 次模型调用经 `after_model_call` 钩子，断言 ledger 增加 N 次 direct_model 条目、
wall/call_count 累计正确；usage 不可得时 tokens 显式 unknown（不写 0）。

**Acceptance Scenarios**:
1. **Given** 主循环 20 次模型调用，**When** 每次 after_model_call 触发，**Then** ledger model_calls.used 增加 20、wall 累计接近实际。
2. **Given** 模型响应无 usage 字段，**When** 入账，**Then** tokens 维度显式 unknown，call_count/wall 仍记录，不伪造 0 token。

---

### User Story 3 - 密集检测证据不再被 trace 安全限值杀死 (Priority: P0)

拥挤场景的高密度检测（数百条 detections）必须能成功写入 trace（以有界摘要 + 全量证据存储引用），
视觉/检测工具不再中途集体失效；secrets/敏感键仍 fail-closed；拒绝必须落日志可审计。

**Why this priority**: 地铁拥挤窗口 detections 304/614 > 256 数组上限 → `unsafe_trace_payload` → 工具中途失效 →
47% 时长（945–1800s）未细看。这是覆盖率塌陷的直接原因。

**Independent Test**: 离线——构造 614 条 detections 的测量载荷，断言 trace 写入成功（摘要化）、全量可在证据存储读回、
secrets 载荷仍被拒、拒绝事件含 code/path/limit 日志。

**Acceptance Scenarios**:
1. **Given** 614 条 detections 的窗口，**When** 写 trace，**Then** 成功（摘要 + artifact ref），不再 `unsafe_trace_payload`。
2. **Given** 含敏感键的载荷，**When** 写 trace，**Then** 仍 fail-closed 拒绝（安全边界不放宽）。
3. **Given** 任一拒绝，**When** 发生，**Then** 日志含拒绝 code 与触发 path/limit。

---

### User Story 4 - 证据图与复核记录落库，降级可事后审计 (Priority: P1)

会话路径产生的 claim 与四层复核记录必须持久化到证据存储，run 结束后可查回；降级码能溯源到具体复核原文。

**Why this priority**: 三条上午 investigation 的 `investigation_evidence_edges`/`investigation_findings` 均 0 行；
复核原文进程后不可恢复（宪法 XII 审计缺口）。

**Independent Test**: 离线/集成——跑一个产生 claim + 复核的会话，断言 DB 可查回 claim 与逐层 verdict/原文，
且与 041 trace 对账一致。

**Acceptance Scenarios**:
1. **Given** 一个产生 1 claim + 四层复核的会话，**When** turn 结束，**Then** `investigation_findings` ≥1 行、`investigation_evidence_edges` 含 verification 节点。
2. **Given** run 结束进程退出，**When** 重新读 DB，**Then** 复核 verdict 与原文可恢复。

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: 系统 MUST 将每个工具调用的成本条目隔离归属其 invocation，并发执行不得串账（L0.1）。
- **FR-002**: 系统 MUST 在成本归属正确后使 ledger 各受限维度 used 非 None，限额内余额为已知态（L0.1）。
- **FR-003**: 系统 MUST 在余额已知 + 有 reopen 指令 + 有可执行动作 + 未触顶时允许定向补证重入实际执行（L0.1 通电既有机制）。
- **FR-004**: 系统 MUST 将主循环模型调用计入 ledger（wall/call_count；tokens 可得则记、不可得显式 unknown）（L0.2）。
- **FR-005**: 系统 MUST 使超 trace 限值的类型化测量载荷（数百~上千条 detections）成功写入 trace，不得整条拒绝合法证据。实现：第一波放宽运行时数组上限（256→4096）；**T022 摘要化**（SC-006 地铁证实必修——冻结 041 schema maxItems=256 + canonical_bytes 1MiB 双关）在信封→trace 边界对超阈值载荷投影为有界摘要（保留 counts/track_ids 等关键量+样本+全量 ref），全量**先持久化**入证据存储再摘要（宪法 I 不丢全量），存储不可用 fail-closed 不摘要；小载荷逐字节不动；secrets/canonical 1MiB 封顶仍 fail-closed。
- **FR-006**: 系统 MUST 对 secrets/敏感键/超限 canonical bytes 仍 fail-closed；安全边界不因摘要化放宽（L1.1）。
- **FR-007**: 系统 MUST 将 trace 拒绝的 code 与触发 path/limit 落日志（L1.1）。
- **FR-008**: 系统 MUST 将会话路径 claim 与四层复核记录持久化到证据存储，run 后可查回并与 041 对账（L5.1）。
- **FR-009**: 系统 MUST NOT 放宽 StopPolicy 诚实门换取 `answered`；降级率下降只能来自消除 bug/结构性降级（宪法 V）。
- **FR-010**: 系统 MUST 保持 041 为唯一执行 trace、不新建第二执行器/第二账本（宪法 XII）。
- **FR-011**: 新增用户可见字符串 MUST 双语对等（宪法 IV）；本波以前端无新增字符串为目标（仅后端事实层）。
- **FR-012**: 系统 MUST 在存在已验证命题子集且至少一条命题复核失败时输出 `partial_verified` 停止态（镜像答案 verified/[Unverified·Reopened] 并列），并在前端以明确非成功的徽章呈现；`answered` 仍要求零 findings，`partial_verified` 仍归降级（L3.1，宪法 V 不放宽诚实门）。仅交付/开放问题/假设/撤回缺口（无命题复核失败）或单命题被拒无已验证剩余 MUST 保持 `partial`。
- **FR-013**: 系统 MUST 把结构化提示词解析为具体可履行交付项（具名 Table 1/2→具体 list 项），并在 turn 末对 required 内联 list/report 交付真实履行：答案含良构表格/报告时物化为真实 scoped 产物并经 `DeliveryValidator` 真实文件校验后置 delivered；履行不了 MUST 显式双语 `missing_reason`+alternative，绝不静默 pending 或空 artifact_refs 置 delivered（L2.1，宪法 V/XII，冻结契约 delivered=真实已校验产物）。弱匹配（裸"列表/逐条"）MUST NOT 造不可履行 required 义务（P3 退回 answer-only）。
- **FR-014**: 系统 MUST 在 propose_stop 工具 schema 暴露合法 stop_reason 枚举（goal_closed_low_gain/user_requested_stop/capability_blocked）并附双语说明（"answered" 是 StopPolicy 裁决结果非 stop_reason、资源触顶由系统检测）；StopPolicy MUST 仍诚实拒绝非法 stop_reason（L2.2，宪法 V 不放宽）。
- **FR-015**: 系统 MUST 在答案为空、或循环被资源截断（timeout/budget/iterations，即使文本非空也重综合以杜绝工具前导语成答案）、或正常结束但答案无观察引用时，从已采观察全文 bounded digest + 重入 prior graph 已验证 claim 统一综合最终答案，逐命题引用具体 t=X.Xs 窗口/观察；正常完成且有引用的答案不强制重综合（全量口径留消融开关）；综合调用成本 MUST 经 041 synthetic invocation 入账（tokens 不可得诚实留痕不伪造）（L4.1/T019）。
- **FR-016**: 系统 MUST 按部署能力诚实设定独立复核要求：同模型部署（fast==strong 且无第二复核档案）对描述类 claim_type 设 independent_verification_required=False（契约可审计），三层(formal/content/reasoning) supported 命题可 body_eligible（status=suspected 非 confirmed）；但 MUST 保持 independent 层 unsupported/not_independent 事实、强制双语显眼披露"复核与作答同模型不构成独立背书"、stop 加 independent_review_unavailable finding 保持 partial/partial_verified（**绝不允许 answered**，answered 仍须独立 supported）；content/reasoning unsupported 命题 MUST 照旧拒绝；异模型部署行为 MUST 完全不变（仍要求独立）（L4/A1，宪法 V 不放宽独立层事实，不宣称独立背书）。

### Key Entities

- **InvocationCostCollector**: 逐调用成本收集器（contextvar 持有），隔离并发 append/drain。
- **BudgetLedger**: 043 账本；维度 used/remaining/balance_state（既有，修复输入）。
- **MeasurementTraceProjection**: 测量载荷→有界摘要 + 全量 artifact ref 的投影（新增）。
- **EvidenceGraphStore**: V30 证据图仓储（既有，会话路径接线）。

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: 并发成本隔离单元测试通过：N 并发调用各自条目归属正确、0 unknown 回退条、ledger 受限维度 used 非 None。（离线）
- **SC-002**: 余额已知 + reopen 场景 `continue_investigation=True` 且重入执行的端到端用例通过。（离线）
- **SC-003**: 主循环入账后 ledger wall 与实际墙钟误差 < 工具并发重叠量；model_calls.used 非 None。（离线）
- **SC-004**: 614 条 detections 载荷 trace 写入成功且全量可回读；secrets 仍被拒；拒绝有日志。（离线）
- **SC-005**: 会话结束后 DB 可查回 claim + 逐层复核 verdict/原文。（离线/集成）
- **SC-006**: 真实网关回归——同样 3 条上午视频 + 同样提示词重跑，`budget_balance_unknown` 消失、视觉工具不再中途失效、
  覆盖率上升、重入实际执行、降级码集合收窄。**`pending_real_gateway`**；无 GT 不得宣称准确率提升。

## Assumptions

- 第一波只修事实层（L0/L1/L5）；L2 交付履行/问题分解、L3 部分可信状态、L4 证据驱动综合属后续波次，不在本期宣称。
- `asyncio.to_thread` 复制 contextvars（标准库行为）；SDK 内部若再开线程需验证传播，回退 scope 路径兜底兼容 plain ReAct。
- 主循环 usage 可得性需 spike；不可得则 tokens 显式 unknown，不写 0。
- 测量摘要化只针对已类型化测量数组；全量留证据存储，符合 XII（trace=指针/事实，存储=全文）。
- 复用 V30/V31，零新迁移槽。
- 折叠→矛盾因果未消融证实，L4 前不得宣称。