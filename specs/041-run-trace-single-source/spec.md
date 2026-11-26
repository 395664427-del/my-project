# Feature Specification: 运行轨迹单一事实源

**Feature**: `041-run-trace-single-source`  
**Date**: 2026-11-16  
**Status**: T001–T019 已完成，覆盖 SDD/schema、V31、writer/reader、生命周期、幂等/迟到/恢复、RunRecord/RunLog/API adapter、52 类旧事件及旧记录双次对账与安全反例；剩余最终全量回归和操作文档，生产 REAL_RUN 与 PostgreSQL live 未验证  
**Contract**: [trace-event.schema.json](./contracts/trace-event.schema.json)  
**Downstream**: 043 FR-020/FR-021/FR-022/FR-023；本规格不替代 043 的 WorkingSet、证据图或预算投影

## User Scenarios & Testing *(mandatory)*

### User Story 1 - 审计员只凭一条轨迹还原“计划、实做、观察、成本与结论” (Priority: P1)

审计员打开一次调查及其子调查，能按统一顺序看到每次工具计划、拒绝、实际开始、真实观察、追加修订和终态。计划中的窗口、参数、预算不得显示为已经执行；实际成本、覆盖和证据必须能回到具体执行与证据引用。

**Why this priority**: 宪法 XII 要求唯一追加式事实源。当前 `run_record.steps` 可由调用方写入 pending/succeeded，旧 UI 容易把计划当成实做；不先统一事实源，043 的恢复、审计和评测都不可信。

**Independent Test**: 只使用合成事件，不启动模型或服务。重放 planned → executed → observed → finished，并插入 planned-only、执行前拒绝和追加 revised；检查只有 executed/finished 能形成执行投影，只有 observed 能形成有效观察与覆盖。

**Acceptance Scenarios**:

1. **Given** 只有 planned，**When** 工作台或审计投影状态，**Then** 状态是“未执行/待执行”，不得出现实际参数、实际成本、有效覆盖或已完成步骤。
2. **Given** planned 后发生 executed，**When** 读取调用，**Then** executed 只表示实际调用已开始；只有 invocation 级 finished 才表示该次调用已结束。
3. **Given** 一次真实观察，**When** 读取证据和覆盖，**Then** 能定位 executed 事件、实际帧点、最大空洞、ROI、模态、方法、语义状态、测量有效性和证据引用。
4. **Given** 一次改判，**When** 查看历史，**Then** revised 指向被超越的事件并形成新 revision，旧事件不被更新或删除。
5. **Given** 直接/间接模型调用、本地计算与媒体处理，**When** 调用结束，**Then** 成本条目、总量、预算余额和未知维度可核对，未知不得写成 0。

---

### User Story 2 - 恢复负责人可以安全重试、取消并隔离迟到结果 (Priority: P1)

恢复负责人在进程重启、重复提交、取消或 WorkingSet 已前进后重放请求。相同请求不得重复记账或重复执行副作用；旧调用的迟到结果可以保留审计和真实成本，但绝不能合并进新 WorkingSet revision。

**Why this priority**: 幂等、恢复与迟到 fencing 是单一事实源能否用于生产恢复的硬门，而不是附加功能。

**Independent Test**: 以并发 writer、相同/不同请求体和故障注入测试事件提交；模拟 revision 7 的调用在 revision 8 才返回。无需真实模型或媒体。

**Acceptance Scenarios**:

1. **Given** 同 tenant+user+trace+idempotency_key 且 request_hash 相同，**When** 重试追加，**Then** 返回原 event_id/seq，不新增事件。
2. **Given** 相同幂等键但 request_hash 不同，**When** 追加，**Then** 返回冲突且不消耗 seq。
3. **Given** revision 7 的调用在 revision 8 迟到，**When** 记录结果，**Then** 只追加 `rejected + rejection_kind=late_result + state_effect=audit_only`，保留实际参数、成本和隔离证据引用，`merge_policy=audit_only_no_working_set_merge`。
4. **Given** 迟到拒绝中含覆盖或证据，**When** 构建新 WorkingSet，**Then** `unmerged_coverage` 与 quarantined evidence 不得生成有效 Observation/Coverage/Claim，也不得倒写 revision 7 或覆盖 revision 8。
5. **Given** 并发追加，**When** 任一校验或写入失败，**Then** 成功事件的 seq 在单 trace 内严格递增且无 writer 造成的空洞；失败请求不留半条事件或半次游标更新。

---

### User Story 3 - 迁移负责人能收敛旧记录而不伪造历史 (Priority: P2)

迁移负责人把旧 `agent_run_events`、RunRecord 与 harness JSONL/DB 记录纳入统一读取。旧表和旧文件停止作为新事实写入目标；无法恢复的 turn、invocation、WorkingSet revision、实际参数、成本归因和覆盖必须显式标为未知或有损。

**Why this priority**: 直接改字段或按事件名猜测会把历史“洗成”高保真执行事实，比保留缺口更危险。

**Independent Test**: 对每类旧事件与每类 RunRecord/RunLog 记录做固定 fixture 迁移，检查原标识可追踪、迁移顺序确定、损失清单完整，重复迁移结果一致。

**Acceptance Scenarios**:

1. **Given** 旧 run event 没有 turn/WorkingSet revision，**When** 投影到 041，**Then** 对应字段为 null，`origin.kind=legacy_migration`，并列出损失；不得补成 revision 1。
2. **Given** 旧 `plan_executed` 只有 planned/actual 摘要，**When** 无法证明实际开始，**Then** 不得仅凭名称迁移成 executed；保留计划/修订事实并记录 `plan_execution_ambiguous`。
3. **Given** RunRecord 的 pending step 或被覆盖的旧快照，**When** 迁移，**Then** pending 不得成为执行事实，已被覆盖的历史不得声称可恢复。
4. **Given** 旧 payload 已被白名单过滤或截断，**When** 迁移，**Then** 保留现存安全摘要并记录不可恢复损失，不得重建 prompt、原始输出或凭证。
5. **Given** 旧 JSONL 的 tenant/user 与任务归属不同，**When** 导入，**Then** 只信鉴权任务行的 tenant+user，并记录归属来源；跨属主写入被拒绝。

---

### Edge Cases

- planned 被拒绝、过期或被新计划修订后，不能再出现同 attempt 的正常 executed。
- executed 尚未 finished 时崩溃：恢复投影为“已开始、终态未知”，不得自动补 succeeded；后续补偿必须追加 finished 或 late_rejected。
- observed 的 executed 引用不存在、属于其他 tenant/user/run、revision 不匹配或 seq 更晚：拒绝追加。
- 同一复合调用有子 invocation：父子必须在同一 trace 中关联，不得各自形成无关联账本；父完成不得掩盖子失败。
- run 已 finished 后只允许该 run 的迟到审计/成本对账；新的工作必须使用新 turn/run，并沿用同 trace。
- 用量未知、提示词版本未知、成本归因未知分别以 null/unknown_dimensions/losses 表达；0 仅表示真实测得的零。
- 视觉或解析失败不得保留 inspected/measured 成功覆盖；补偿以新的 coverage delta supersede 旧投影，历史不删除。
- 任意嵌套参数携带密钥、Bearer、签名 URL、原始 prompt、原始思维链或不可信原始输出：整个新事件拒绝，不采用静默丢字段后“成功”。

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: 系统 MUST 以 `TraceEvent` 作为唯一追加式执行事实源。RunRecord、agent_runs/steps/decisions、investigation_steps、chat payload、SSE/UI、预算与报告只能是它的只读投影或迁移输入；禁止第二权威账本和双写。
- **FR-002**: 每条事件 MUST 携带 `schema_version/trace_id/event_id/seq/event_type/tenant_id/user_id/run_id/turn_id/invocation_id/parent_invocation_id/working_set_revision/idempotency_key/request_hash/occurred_at/recorded_at/caused_by_event_id/producer/origin/payload`。旧数据无法提供的可空字段必须走 legacy 损失分支。
- **FR-003**: `event_id` MUST 全局唯一；`seq` MUST 在同一 trace 内从 1 开始连续递增，跨 turn/run/子调查共用顺序。所有内容读写 MUST 同时按 tenant+user 收窄，越权与不存在同形。
- **FR-004**: 事件类型 MUST 限定为 `planned/rejected/executed/observed/revised/finished`，不得新增第二套同义事件。`executed` 表示实际调用开始，调用完成由 `finished(scope=invocation)` 表示；run/turn 终态由相应 scope 表示。
- **FR-005**: planned MUST 记录能力/版本、计划参数及哈希、双语 why、预期证据增益、估计成本/预算、覆盖意图、权限/确认和 plan revision。planned MUST NOT 含实际执行字段，也不得独立产生执行、观察、覆盖或成本事实。
- **FR-006**: executed MUST 关联既有 planned，记录 attempt、engine、实际开始时间与实际安全参数及哈希。实际参数必须与本次真实调用一致，不得复制计划参数冒充实际值。
- **FR-007**: observed MUST 关联同一次实际 executed，记录 typed Observation 与覆盖增量；覆盖 MUST 包含实际帧点/时间戳、max_gap、Window、ROI、模态、MethodRef、问题、语义状态、测量有效性和证据引用。`unknown` 覆盖只能是补集投影，不能伪装成实际观察。
- **FR-008**: invocation finished MUST 记录终态、结束时间、实际成本/预算余额、覆盖与证据引用和降级；即使成本未知也必须有带 unknown_dimensions 的成本 entry，invocation 终态只用 succeeded/failed/cancelled，partial 仅用于 turn/run。revised MUST 记录 subject、from/to revision、supersedes、双语理由、证据、as_of 和安全变化摘要，且 `to_revision=from_revision+1`。
- **FR-009**: writer MUST 以 tenant+user+trace+idempotency_key 幂等：同键同 canonical request 返回原事件，同键不同 request 冲突；事件写入与 trace head 更新 MUST 原子完成。调用执行的去重还需 043 的执行租约/副作用幂等，不能宣称事件去重本身足以阻止外部副作用。
- **FR-010**: 迟到结果 MUST 使用 rejected/late_result 追加，保留原 working_set_revision、当前 revision、实际参数、真实成本、未合并覆盖和隔离证据；当前 revision 不得倒退，`rejected_revision` 时必须严格大于原 revision。迟到事实 MUST NOT 改变 WorkingSet 或生成有效证据/覆盖。
- **FR-011**: payload MUST 默认拒绝而非静默清洗：递归拒绝凭证、私钥、Bearer/Cookie、签名 URL、原始 prompt、原始思维链和原始模型/工具输出；限制字符串、数组、对象、深度和总字节。只保存 typed 安全参数、摘要、哈希和证据/产物引用，外部内容永远视为不可信数据。
- **FR-012**: 041 writer MUST 独占 event_id/seq 分配、schema/语义校验、幂等、因果/状态机检查和 trace head 提交；reader MUST 支持 after_seq 重放与 TraceRef `{trace_id,run_id,contract_version,last_event_id,last_seq}`。
- **FR-013**: 043 adapter MUST 只把 ToolInvocation/WorkingSet 命令翻译为 041 writer 调用并消费事件投影；不得自增 seq、增加事件类型/表、绕过安全校验或直接修改事件。WorkingSet 仍是 043 的可恢复快照，不是第二事件账。
- **FR-014**: 041 MUST 复用并改造 `run_events.py` 为唯一 writer/reader；`run_record.py` 与 `harness/runlog.py` 只能成为 writer/reader adapter 或只读投影，禁止新增 `harness/trace.py` 旁路。JSONL 在子进程侧仅是待导入 spool，不是权威账本。
- **FR-015**: 旧 run events、RunRecord 与 RunLog 的迁移 MUST 单向、确定、幂等并记录 origin/source/losses；无法证明的信息 MUST 为 null/unknown，禁止按名称猜测执行、补 revision 1、把缺用量写 0 或恢复已过滤/截断内容。有损 legacy 事件只供历史审计，不得冒充满足 043 新 ToolInvocation/WorkingSet 的完整输入。
- **FR-016**: 契约 MUST 有 Draft 2020-12 meta-validation、全部事件类型与 legacy 合法例，以及计划冒充执行、缺实际参数、嵌套密钥、迟到合并、revision 倒退、未知成本填零和缺 tenant 非法例；跨事件/并发/恢复约束 MUST 由实现后的确定性测试补足。

### Key Entities *(include if feature involves data)*

- **TraceEvent**: 不可变执行事实；envelope 标识身份、顺序、归属、因果、幂等与来源，payload 表达六类事实。
- **TraceRef**: WorkingSet/ToolInvocation 保存的重放游标，不是新事件。
- **ToolInvocation projection**: 由 planned/rejected/executed/observed/finished 归并的当前调用视图，不拥有独立事实。
- **WorkingSet (043-owned)**: 可恢复快照；每个 revision 保存 TraceRef。041 不定义其内部图或停止政策。
- **Observation/Coverage/CostEntry references**: 实际观察、覆盖和成本的类型化引用；预算与覆盖聚合是投影，未知维度不可填零。
- **Origin/Loss**: runtime 或 legacy_migration 的来源与信息损失，防止有损历史被误读为完整事实。

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: 本目录离线门达到 schema meta-validation 100% 通过、合法实例 8/8 通过、非法实例 7/7 按预期拒绝；命令与结果可重复。
- **SC-002**: 实现后的契约测试中，planned-only 被计为 executed/已完成的比例为 0；observed 引用不存在或不匹配 executed 的接受率为 0；run/turn/invocation 的 TraceRef 还原率为 100%。
- **SC-003**: 并发追加、同键重试、取消与迟到故障注入各至少 100 次：同键同体重复事件为 0，同键异体接受为 0，writer 造成的 seq 空洞为 0，旧结果合并新 revision 为 0，已发生真实成本丢失为 0。
- **SC-004**: 旧 `run_events.EVENT_TYPES`、RunRecord step 状态和 RunLog 四类记录的迁移 fixture 覆盖率为 100%；每个无法映射字段都有 loss 或有保真来源，未知写 0、pending 当 executed、按 `plan_executed` 名称猜执行的次数均为 0。
- **SC-005**: 安全反例中嵌套凭证/私钥/签名 URL/原始 prompt/原始思维链进入持久事件的数量为 0；跨用户/跨租户读取与不存在同形率 100%。
- **SC-006**: 041 的唯一 writer 结构检查中，043 自建事件表/事件枚举/seq 分配为 0，`harness/trace.py` 旁路为 0，新路径对 RunRecord/RunLog 旧表的权威双写为 0。

## Assumptions

- 本次交付覆盖最小独立 SDD、JSON Schema、合成实例、V31 加法迁移、基础 writer/reader 及后续离线 adapter/迁移/恢复实现；不调用真实模型或服务器，不把离线验证冒充生产切换或 043 质量验收。
- 041 拥有 TraceEvent、writer/reader、Trace 物理增量和旧轨迹迁移；043 拥有 InvestigationSession、WorkingSet、证据/覆盖/预算领域模型及执行租约。
- V31 已按注册表分配并实现；后续迁移号须重新核对注册表，不修改旧迁移，也不挤入 043 的 V30。
- 旧记录允许通过只读适配器有损投影，不要求破坏性回填；任何物理迁移都保留原行/原文件，先停止旧写入，再切换，无双写期。
- 规格中的合成 id、时间、用量、证据和哈希只用于契约验证，不代表真实运行、模型质量、成本基线或准确率结论。
