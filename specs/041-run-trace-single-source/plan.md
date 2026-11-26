# Implementation Plan: 运行轨迹单一事实源

**Feature**: `041-run-trace-single-source`  
**Spec**: [spec.md](./spec.md)  
**Contract**: [contracts/trace-event.schema.json](./contracts/trace-event.schema.json)  
**Date**: 2026-11-16  
**Status**: Phase 0/1 最小设计完成；仅离线契约已验证，未实施产品代码

## Technical Context

**Language/Runtime**: Python 3.11+，沿用现有平台与 agent 运行时。  
**Storage**: 现有 SQLite/PostgreSQL `Database` 事务与加法迁移；对象/证据本体继续归既有存储。  
**Primary integration**: 改造 `src/panoptes/agent/run_events.py`；收敛 `run_record.py`、`agent/harness/runlog.py` 及旧导入路径。  
**Contract validation**: JSON Schema Draft 2020-12 + `jsonschema.FormatChecker` + 确定性语义校验；当前环境 jsonschema 4.26.0。  
**Testing**: 离线合法/非法实例、单元、契约、SQLite 并发与恢复测试；PostgreSQL 测试按可用环境执行，未跑不得标通过。  
**Constraints**: 无第二 writer/账本、无真实模型或服务器依赖、无凭证/原始思维链、内容查询 tenant+user、迁移只增可逆。  
**Migration number**: V31 已按注册表分配并实现，043 V30 不含 Trace；后续新增迁移须重新核对注册表。

## Constitution Check

| 原则 | 设计结论 | 可判定验收 |
|---|---|---|
| I 证据链优先 | Trace 只保存证据引用与真实观察/覆盖，不从计划制造结论；高风险证据政策仍由 043 EvidenceGraph 执行。 | observed 必须关联 executed；无证据的 revised 理由按领域门拒绝。 |
| II 免费信号先行 | 不新增模型路径；本地计算与模型调用分别入账，计划/实际成本不混淆。 | CostEntry kind 分 direct/indirect/tool/local/media/storage；预算投影可回放。 |
| III 测量与语义分层 | MethodRef 指向真实 capability/provider，041 不把测量或语义文本升级为结论。 | provider/version/parameters_hash 完整；结论证据由 043 校验。 |
| IV 双语完备 | why、拒绝/修订/终态理由使用 `{zh,en}`；id、状态码为机器字段。 | schema 拒绝缺任一语言；无新增单语 UI 文案。 |
| V 诚实降级 | executed 不等于 succeeded；失败、取消、迟到、未知成本和有损迁移均显式保留。 | pending 不冒执行；unknown 不填 0；late 不合并；失败不改成无观察。 |
| VI 对照与回归 | 以固定正反例和旧记录 fixture 做确定门，不改模型/提示词，不声称质量提升。 | 离线门全绿；相关旧测试零未解释回归。 |
| VII 场景包边界 | 六类通用事件不含领域词、阈值或固定工具序列；领域语义留在 043/包。 | 事件类型封闭，capability 仅引用目录。 |
| VIII 凭证纪律 | 递归拒绝秘密、签名 URL、原始 prompt/CoT/输出；只存安全参数、摘要、哈希、引用。 | 嵌套反例 fail closed；安全扫描零命中。 |
| IX 不按内部阶段拒绝 | Trace 不决定工具路径或权限，只记录事实与拒绝原因。 | 无 intent/level→执行路径表。 |
| X 决策权归属 | planned 来自模型主导循环，writer 只校验/记账，不选择下一工具。 | writer 无规划分支；复合调用以 parent/child 关联。 |
| XI 记忆与时间线 | WorkingSet revision 与 TraceRef 支持恢复，041 不把摘要当证据。 | 快照可从游标重放；旧摘要只作 legacy payload。 |
| XII 单一事实轨迹 | 一个追加 TraceEvent，执行层写入，其他记录全部为 adapter/projection。 | planned/executed 分离，why/budget/coverage 可查，多 writer/双写为 0。 |

**Gate result**: 设计无豁免项。实现前状态为 CONDITION：下列 writer、物理迁移、并发/迟到测试尚未落地；不得把当前文档验证说成生产切换完成。

## Phase 0 — 现状裁定与设计决策

### D1. 一个 trace 跨 turn/run，而不是每个子 run 各排一套 seq

`trace_id` 对应调查级事实序列；每次追问可有新 `turn_id/run_id`，复合调用通过 `parent_invocation_id` 关联。`seq` 只按 trace 分配，因此 043 `TraceRef.last_seq` 能跨子 run 重放。旧 run 默认投影为独立 `trc_legacy_<hash>`；只有存在可信 investigation 关联时才合并旧 run，并重排 seq、保留 source_seq 和 `sequence_scope_changed` 损失。

### D2. 六类事件，executed 是“实际开始”，finished 是“终态”

这直接对应 043 ToolInvocation 的 `started_event_id/finished_event_id`：

```text
planned ──→ rejected(pre_execution)                 [not_executed]
   │
   └────→ executed ──→ observed* ──→ finished(invocation)
              │                            │
              │                            └→ finished(turn) → finished(run)
              │
              └─ 取消/修订后迟到 → rejected(late_result) [audit_only]

任意可修订对象：revised(from → from+1)，旧事件永不 UPDATE
```

- planned 可以有 `plan_status=approved`，仍然不是执行。
- executed 只记录真实开始与安全实际参数；它自身不宣称成功，也不产生成本/覆盖完成量。
- observed 只能在 accepted executed 后产生；一个 executed 可有多个 observed。
- invocation finished 记录该 attempt 的终态与实际成本；turn/run finished 是聚合投影事实，不新增第二套成本条目。
- 正常 executed/observed/finished 不得出现在 pre_execution rejected 或 late_rejected 之后。新 attempt 必须显式递增 attempt。

### D3. 复用旧表模块与物理表，旧行只读，不新建第二事件表

实现时在 `agent_run_events` 做加法，而不是另建 `agent_trace_events`：

- 复用 `event_id/run_id/tenant_id/user_id/seq/type/payload_json/created_at`；新增 `schema_version/trace_id/turn_id/invocation_id/parent_invocation_id/working_set_revision/idempotency_key/request_hash/occurred_at/caused_by_event_id/producer_json/origin_json` 及必要投影列。
- 新事件的 `type=event_type`、`created_at=recorded_at`、`round_index=NULL`；`payload_json` 只存 payload，envelope 由列重建。
- 保留旧 `UNIQUE(run_id,seq)`，新增新行范围的 `UNIQUE(trace_id,seq)` 与 `UNIQUE(tenant_id,user_id,trace_id,idempotency_key)`。新 seq 在单 run 内也唯一，因此旧约束不冲突。
- 新增 `agent_trace_heads(trace_id PK,tenant_id,user_id,last_seq,created_at,updated_at)`。它只是可变游标/序号锁，不含另一份事件或 WorkingSet，不是第二账本。
- 旧行 `trace_id=NULL`，保持原样并由 legacy reader 投影；运行时新事件不得追加到 legacy run。先停止旧入口并 drain，再切换，无双写。
- 迁移号实现前登记。保留旧表/行和新增列，回滚采用代码回退 + 停止读新投影，不执行破坏性 down migration。

**Alternatives rejected**:

- 新建另一张权威 trace 表：会延长两表并存和误写面，且不必要。
- 原地回填所有旧行：会伪装 turn/revision/因果，违反诚实迁移。
- 新建 `harness/trace.py`：043 T009 明确禁止旁路，继续改 `run_events.py`。

### D4. JSON Schema 是形状门，writer 的确定性语义门不可省略

[validate_examples.py](./contracts/validate_examples.py) 已给出最小语义门样例。生产 writer 必须同构实现并测试：

1. canonical request/args hash、时间和 ID；
2. seq/cause/parent/状态机/attempt/revision；
3. Usage 未知维度和求和；
4. Window、帧点、max_gap、覆盖语义；
5. payload 深度、总字节与安全；
6. tenant+user 归属和跨事件一致性。

`null` 表示未知/未采集，`unknown_dimensions` 标出未知用量；已知维度必须是数值，真实 0 才写 0。`actual_cost.entries` 是成本事实，finished 的 totals 必须逐维等于 entries 求和；任一条目未知则总量该维也未知。

### D5. 041 与 043 通过命令和游标协作，不共享内部状态所有权

**041 owns**: TraceEvent schema、事件枚举、物理增量、event_id/seq、append/read/replay、安全/幂等/因果校验、legacy trace adapter、RunRecord/RunLog 兼容投影。

**043 owns**: InvestigationSession、ToolInvocation 领域校验、WorkingSet revision/current CAS、执行租约与副作用去重、Observation/Coverage/EvidenceGraph/BudgetLedger/DeliveryState 本体、停止/合并策略。

**043 adapter may**: 把合法 ToolInvocation 命令提交给 041；在实际执行前检查租约和 revision；根据事件重建 ToolInvocation；把 TraceRef 写入 WorkingSet。

**043 adapter must not**: 直接 INSERT/UPDATE 事件、分配 seq、添加事件类型/表、把 planned 当 executed、把 late coverage/evidence merge、绕过 writer 安全门，或在 043 重建一套 run store。`origin=legacy_migration` 的有损事件只供历史审计，不能满足 043 新 ToolInvocation 的必填字段，也不得直接作为新 WorkingSet 的完整恢复事实；缺失关键字段时保持 `legacy_unmigrated/blocked`。

共享同一 DB 时，composition root 可在同一事务中调用 041 的无独立提交写入接口与 043 WorkingSet CAS；041 仍独占事件和 head。无法共享事务时采用：

1. 043 guard/lease 通过后，041 先提交事实并返回 seq；
2. 043 以该 TraceRef 提交 WorkingSet CAS；
3. 041 失败则不提交 WorkingSet；043 失败则保留事实，之后从最后一致快照 + 后续事件重放对账；
4. guard/CAS 发现已取消或 revision 已前进时，不得先写正常 executed/observed/finished，只能写 late_rejected；不假设分布式双写事务。

## Phase 1 — Contract 与数据语义

### 1. Envelope 与 TraceRef

| 字段组 | 规则 |
|---|---|
| `trace_id,event_id,seq` | event_id 全局唯一；`(trace_id,seq)` 唯一且连续；新行 seq 由 writer 分配，调用方不得指定。 |
| `tenant_id,user_id` | 从鉴权 trace/run 绑定派生并逐事件一致；body 不可改变归属。读取跨属主与不存在同形 404。 |
| `run_id,turn_id` | runtime 必填；追问可换 run/turn，同 trace 接续。 |
| `invocation_id,parent_invocation_id` | 工具事件 runtime 必填 invocation；run/turn finished 为 null；parent 必须先前存在、同 trace/owner 且无环。 |
| `working_set_revision` | runtime ≥1，表示接受该事实的输入/目标修订；legacy 不可知为 null 并列 loss。041 不拿它自行修改 WorkingSet。 |
| `caused_by_event_id` | executed/rejected 指向 planned；observed 指向 executed 且与 payload.executed_event_id 相同；revised/finished 指向直接原因，原因 seq 必须更小。 |
| `idempotency_key,request_hash` | key 为事件级稳定键；hash 覆盖除 event_id/seq/recorded_at/request_hash 外的完整规范事件。 |
| `occurred_at,recorded_at` | 事实发生与 writer 记录时间分开；迟到可 occurred < recorded。旧近似时间列 loss。 |
| `producer,origin` | 记录产生组件/版本和 runtime/legacy 来源；origin.losses 是有损迁移必填清单。 |

TraceRef 固定为：

```json
{"trace_id":"trc_…","run_id":"run_…","contract_version":"panoptes.trace_event@1","last_event_id":"evt_…","last_seq":42}
```

WorkingSet 的 `trace_cursor.last_seq` 单调不减。Reader 以 `tenant_id,user_id,trace_id,after_seq,limit` 读取并按 seq 升序；兼容旧 `/api/agent/runs/{id}/events` 时先解析 run→trace，JSON/SSE 内容协商行为保持既有契约，不在 043 新增 `/trace`。

### 2. 六类 payload 与 043 ToolInvocation 投影

| 041 事实 | 必要内容 | 043 投影 |
|---|---|---|
| planned | MethodRef、requested_args/hash、双语 why/expected gain、估计 Usage/预算、CoverageIntent、permission/confirmation、plan_status/revision | `plan_status=proposed/approved`，`execution_status=not_executed`，`planned_event_id`；actual 字段仍为空 |
| rejected(pre_execution) | 双语 reason、not_executed | `plan_status=rejected`，无 started/finished，无有效成本/覆盖 |
| executed | attempt、engine、started_at、actual_args/hash、status=started | `execution_status=executing`，`started_event_id`；尚不是 succeeded |
| observed | executed_event_id、typed Observation、CoverageDelta | 仅 accepted 的 Observation/Coverage 进入 WorkingSet/EvidenceGraph；保留证据引用 |
| revised | subject、from/to、supersedes_event_ids、双语 reason/evidence、changes、as_of | 新 Claim/Plan/WorkingSet revision；旧 revision 可回放，绝不原地覆盖 |
| finished(invocation) | attempt、terminal status、started/ended、ActualCost（未知维度也必须有 entry）、coverage/evidence refs、degradations/result | `execution_status=succeeded/failed/cancelled`，`finished_event_id`；invocation 不使用 partial，partial 仅用于 turn/run |
| rejected(late_result) | 原/当前 revision、actual_args/hash、ActualCost、unmerged_coverage、quarantined refs、merge_policy | `execution_status=late_rejected`；只追加迟到成本对账，WorkingSet/有效证据/覆盖不变 |
| finished(turn/run) | scope、终态、聚合成本/覆盖/证据、reason | 轮次/运行终态投影；turn/run 不复制新的成本事实 |

一个 attempt 只能有一个正常 executed 和一个 invocation finished。重复完成返回既有投影；真正重试使用新 attempt 和独立成本。事件幂等防止重复 append，043 的执行租约与 provider idempotency 防止重复副作用，两者缺一不可。

### 3. 实际参数、成本、覆盖与证据

- `requested_args` 与 `actual_args` 使用递归 SafeObject；hash 是同一 canonical JSON profile 的 SHA-256。实际执行发生参数钳制/默认填充时，executed 必须写最终真实值，不能只复制 requested_args。
- Usage 七维固定为 `model_calls/input_tokens/output_tokens/cpu_s/wall_s/decoded_frames/storage_bytes`。money 与币种另记；金额未知为 null。
- direct/indirect model entry 必须带真实 `model_profile_id/prompt_version` 或 null=unknown；缺版本不得写成免费或 zero token。复合工具内部模型调用独立 entry 并关联父 invocation。
- CoverageDelta 只允许 `inspected/measured/sampled/indexed/failed`；`unknown` 由 043 补集导出。成功覆盖必须有实际点；inspected 要 semantic succeeded，measured 要 measurement valid，失败用 compensation supersede 旧覆盖。
- EvidenceRef 是 typed pointer，不内嵌媒体、签名 URL、原始模型/工具文本。运行期还要验证引用同 tenant+user、可访问、时间基准一致；schema 的 id 形态通过不代表内容支持结论。

### 4. Canonical hash 与 payload 安全限值

041 canonical JSON profile 为 UTF-8、`ensure_ascii=false`、key 排序、无空白分隔、禁止 NaN/Infinity；它是仓库内确定性格式，不宣称完整 RFC 8785。request hash 排除 `event_id/seq/recorded_at/request_hash`，其余 envelope+payload 全部参与。

writer 在 schema 前后均执行安全门：

- 递归 key denylist 与值扫描：API key、secret、password、credentials、authorization/cookie/token、private key、Bearer、URL userinfo、签名 URL、原始 prompt、CoT/raw output；`prompt_version/input_tokens` 等明确安全字段不受误伤。
- 字符串 ≤4096 字符；普通对象 ≤128 keys、普通数组 ≤256 项、嵌套深度 ≤12；timestamps 可至 10000 但受总字节限制；canonical request ≤1 MiB。
- 所有 envelope/payload 固定对象 `additionalProperties=false`。超出限值或发现违禁内容时整个追加失败，不得静默丢键、截断或写“已脱敏成功”。
- 错误响应只回安全 code 与双语说明，不回显秘密值或原始 payload。

## 旧记录迁移与信息损失

### 1. 总体策略

1. **冻结旧写入 → drain 旧运行 → 单向适配 → 对账 → 切换**。没有 shadow 双写；旧表/JSONL 保留为只读证据。
2. 默认只读逻辑投影，不强制物理 backfill。重复投影以 origin source id + migration_id 幂等；原 event/run/step/decision id 保存在 origin。
3. surrogate `trc_legacy_* / run_legacy_* / call_legacy_*` 只是确定性的兼容标识，不宣称旧系统原本拥有这些关系；相应 loss 不可省略。
4. 旧行只有 `created_at` 时可用于 occurred_at，但必须标 `occurred_at_approximated`（若语义是完成时间而非开始时间，started_at 仍 null）。
5. 任何未知枚举/无法映射记录进入迁移错误清单，不静默丢弃，也不强行映射成 executed。

### 2. `agent_run_events` 映射

| 旧记录 | 041 投影 | 必记损失/禁止事项 |
|---|---|---|
| run_accepted、waiting_index、confirmation_required、run_confirmed、plan_created、plan_recorded | planned（legacy capability/args/why 可 null） | turn/invocation/WorkingSet 不可知；确认通过仍不是执行 |
| plan_updated、plan_revised、routing_decided、hypothesis_updated、user_correction_recorded、feedback_recorded、memory_reuse | revised 或带安全摘要的观察事实，按实际 subject | revision/supersedes 不可凭空降为 1→2；无链则 null + loss |
| **plan_executed** | 只有 payload 能证明真实开始时才可 executed；否则 planned/revised | **不得按名称猜执行**；记 `plan_execution_ambiguous`，planned/actual 摘要不等于实际参数 |
| task_started、node.started、investigation_started/resumed、eval.started、round_started | legacy executed（仅确有实际开始语义） | capability/args 不可知；没有真实 invocation id 时用 surrogate + loss |
| observation_recorded、investigation_coverage_updated、investigation_verified | observed | 只有现存 observation/coverage/evidence ids 可引用；缺帧点/ROI/max gap 不可补造 |
| model_call_completed、task_completed、node.finished、node.degraded、investigation_step_completed、eval.sample.finished | finished(invocation)，有明确证据时另投 observed | 完成记录不反推精确 started_at；usage 不全则 unknown；attempt 不可知需 loss/保守兼容投影 |
| node.skipped、claim.ceiling_rejected | rejected(pre_execution) | 不得写实际成本/覆盖；跳过原因保留双语安全摘要 |
| cost_updated、investigation_budget_warning/extended | 可关联时归并 invocation finished 成本，否则 revised(budget) 或 run 级聚合 | 关联不到 invocation 时记 `cost_attribution_unavailable`，不得复制成新实际成本 |
| run_completed/degraded/failed/cancelled、flow.finished、investigation_terminated、eval.finished | finished(turn/run) | 终态映射 succeeded/partial/failed/cancelled；degraded 不自动等于完整成功 |
| cancellation_requested/run_cancelled | revised/run finished；真正迟到的外部结果由新 adapter 写 late_rejected | 旧取消之后的新结果不得正常 merge |
| artifact/report/answer/snapshot 等 ready 事件 | 按关联 scope 投 finished 或 revised(delivery) | ready 只证明产物事实，不把之前 planned 自动升级为 executed |

`_safe_payload` 已删除未登记 key、单值超过 12000 字符的内容，旧 `created_at` 只有发生时间，`append()` 无幂等且以 `SELECT MAX(seq)` 分配；这些缺口必须在迁移报告中显式列出。已丢失内容无法恢复，过滤掉的可疑秘密也不得重新引入。

### 3. RunRecord 映射与损失

- `plan` → planned；`steps[]` 按每个最终快照投影。`pending` 只能 planned；`skipped` 只能 rejected；`succeeded/failed/degraded` 只能得到有损 finished，不能从最终状态反推每次状态迁移。
- `step_id/use` 可形成 deterministic surrogate invocation；observation_ids/error_code/attempt/latency 能保留则保留。没有真实参数、turn、parent、WorkingSet revision、CPU/token/帧数时分别 null/unknown。
- `cost` 的 calls/tokens/amount 可保留为 run 级聚合；无法分配到具体 invocation 时标 `cost_attribution_unavailable`，不得复制到每个 step 造成重复成本。
- `write/patch/sync_task_status` 会覆盖 record_json 和步骤状态，因此被覆盖的旧版本不可恢复；只能迁移当前快照并列 `plan_execution_ambiguous/occurred_at_approximated` 等损失。
- 新路径中 `build_record/get/list_runs/latest_for_task` 从 041 计算；兼容 `write/patch` 只能翻译为 041 命令，禁止继续 UPDATE `agent_run_records` 作为新事实。

### 4. Harness RunLog/JSONL 映射与损失

- `run_start/step/decision/run_end` 分别按 planned 或有损 execution/revised/finished 映射；step 的完成时间不得当作精确 started_at。
- JSONL 只是子进程 spool。父进程必须以任务行的 tenant+user 导入并记 `tenant_user_from_import_context`，不信任文件内归属。
- `_clip/_json_dict` 已截断字符串/payload，保留现存摘要并列 `summary_only` 或 `prompt_or_raw_payload_already_dropped`；不可恢复。
- `repo.import_agent_run` 会 DELETE 再插 steps/decisions，旧 DB 只能代表最近一次导入投影，无法声称保留全部历史。新导入必须改为 041 幂等 append，禁止删除事实。
- `DbRunLog.start/step/decision/finish` 与 `JsonlRunLog` 同名方法成为 041 命令 adapter；`get/counts/read_agent_run` 只读。缺 run_end 的旧记录维持 failed/crashed 语义，不补成功。

## Writer / Reader 事务伪流程

```text
append(command, authenticated_owner, optional_shared_tx):
  assert owner == trace/run owner
  canonicalize + schema + semantic + payload safety
  begin atomic event+head unit of work (or join supplied shared tx)
    lock/create trace head for owner
    if idempotency key exists:
      same request_hash → return stored event, no seq change
      different hash       → idempotency_conflict, no seq change
    validate cause/parent/state/attempt/revision fence
    seq = head.last_seq + 1
    event_id = server-generated evt_…
    insert immutable event; update head to seq
  commit
  return full TraceEvent

read(owner, trace, after_seq):
  assert owner; return events ordered by seq
```

所有失败都回滚事件与 head。PostgreSQL 锁 trace head 行，SQLite 使用写事务/相应锁；不得继续依赖无锁 `MAX(seq)`。事件一旦提交没有 update/delete API。修订、撤回和补偿都追加新事件。

## Test Strategy

1. **当前离线门**：schema meta-validation、8 合法例、7 非法例、canonical hash、用量/覆盖/revision 语义；见 [examples/README.md](./contracts/examples/README.md)。
2. **单元**：每类 payload、安全递归、canonical hash、Usage 求和、状态机、legacy 映射、TraceRef。
3. **契约**：同键同体/异体、并发 seq、tenant/user 同形 404、planned≠executed、late 不 merge、旧 API JSON/SSE 兼容。
4. **恢复/故障**：writer 各提交点故障、重复完成、崩溃时 executed 未 finished、取消/迟到、043 CAS 失败；副作用去重由 043 联合测试验证。
5. **迁移**：旧 EVENT_TYPES 全量 fixture、RunRecord 全 step 状态、RunLog 四类记录、重复迁移确定性与损失报告。
6. **回归**：相关 `test_run_events*`、`test_agent_run_record*`、`test_agent_runlog*`、`test_reasoning_async_api*`；再跑仓库 unit/contract/integration 可用子集。真实模型、网关和媒体不是本特性验证前置。

## Complexity Tracking

无宪法偏离或新增技术栈。选择“旧表加法 + 旧行只读投影 + head 游标”是为避免第二权威表和有损回填，不是额外复杂度豁免。

## 后续实现阻塞与不得夸大的边界

- **043 T009/统一切换的上游状态**：V31、基础 writer/reader 已落地，但 041 T011 迟到隔离及 T012/T013 conformance 仍是直接依赖；adapter、旧记录迁移和生产切换尚未完成。不得另建账本或宣称端到端恢复通过。
- **迁移号需实现时登记**：V31 是当前可见下一号，若并发占用必须重新核对，不得改旧迁移或挤入 V30。
- **完整 043 CAS/副作用联测依赖 WorkingSet/租约接口**：在 043 对应状态与 store 未落地前，只能先完成 041 writer 和合成 conformance，不能宣称端到端恢复通过。
- **旧数据映射需 fixture 评审**：尤其 `plan_executed`、cost_updated 和覆盖/答案 ready 类；无法证明的字段必须保留 unknown，不能为通过测试补全。
- **PostgreSQL 与真实部署未验证**：离线 SQLite/JSON 结果不代表 PG 并发或生产切换已验证；未跑项标 unmeasured/blocked。
