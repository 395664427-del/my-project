# Tasks: 运行轨迹单一事实源

**Input**: [spec.md](./spec.md), [plan.md](./plan.md), [contracts/trace-event.schema.json](./contracts/trace-event.schema.json)  
**Current baseline**: T001–T019 已完成并通过离线机制验证，包括 SDD/schema、V31、writer/reader、生命周期、幂等/迟到/恢复、RunRecord/RunLog/API adapter、52 类旧事件与两类旧运行记录的双次对账、安全和 SQLite 并发。剩余 T020 最终回归与 T021 操作文档。PostgreSQL live 为 UNMEASURED，未调用真实模型或服务器。  
**Coordination**: 043 T003 是本规格的上游文档任务；043 T009 消费本契约实现统一 adapter，不得在 043 建第二账本。

## Phase 1: Setup

- [X] T001 [P] 将本目录 schema 与 `contracts/examples/{valid,invalid}` 接入离线契约测试，覆盖 meta-validation、格式、canonical hash 和预期正反例于 `tests/contract/test_trace_event_schema.py`
- [X] T002 [P] 建立旧 run_events、RunRecord、RunLog 的匿名合成 fixture 与字段来源清单，覆盖全部旧 EVENT_TYPES/step 状态/spool 类型于 `tests/fixtures/trace/legacy_records.json`

## Phase 2: Foundational (BLOCKS all user stories)

- [X] T003 实现时先核对并登记下一迁移号（当前候选 V31），再对 `agent_run_events` 加法扩列并增加 `agent_trace_heads`/唯一索引，保留旧行于 `src/panoptes/platform/migrations.py`、`specs/_registry/README.md`，配 `tests/contract/test_trace_event_migration.py`
- [X] T004 在 `src/panoptes/agent/run_events.py` 实现唯一 append writer：schema/语义/安全校验、event_id/seq、trace head 同事务、canonical request 幂等与状态机，配 `tests/unit/test_trace_event_writer.py`
- [X] T005 在 `src/panoptes/agent/run_events.py` 实现 tenant+user reader、after_seq、TraceRef 与只读投影，越权/不存在同形，配 `tests/contract/test_trace_event_reader.py`

**Checkpoint**: 只能经 `run_events.py` 追加/读取新 TraceEvent；无第二事件表、无调用方 seq、无 UPDATE/DELETE 事实 API。

## Phase 3: User Story 1 — 只凭轨迹还原实际执行 (Priority: P1) 🎯 MVP

**Goal**: planned、实际开始、观察、修订和终态可区分，实际参数/成本/覆盖/证据可回放。  
**Independent Test**: planned-only 不算执行；executed 不算成功；observed 必须引用 accepted executed；finished 成本可对账。

- [X] T006 [P] [US1] 写六类事件全生命周期、planned-only、pre-rejected、父子 invocation 和非法因果反例于 `tests/contract/test_trace_event_lifecycle.py`
- [X] T007 [US1] 将 RunRecord 的 build/get/list/latest_for_task 改为 041 只读投影，兼容写入口只翻译为 041 命令且不再 UPDATE 旧权威记录于 `src/panoptes/agent/run_record.py`，配 `tests/unit/test_agent_run_record.py`
- [X] T008 [US1] 将 DbRunLog/JsonlRunLog 的 start/step/decision/finish 收敛为 041 命令 adapter，JSONL 仅作 spool 且禁止 DELETE 重导于 `src/panoptes/agent/harness/runlog.py`、`src/panoptes/platform/repo.py`，配 `tests/integration/test_agent_runlog.py`
- [X] T009 [US1] 让既有 run events JSON/SSE 与 RunRecord API 读取 041 投影并保持显式 Accept 语义于 `src/panoptes/platform/agent_api.py`，配 `tests/contract/test_reasoning_async_api.py`

## Phase 4: User Story 2 — 幂等、恢复与迟到隔离 (Priority: P1)

**Goal**: 重试不重复事实/副作用，取消和 revision fencing 不允许旧结果覆盖新状态。  
**Independent Test**: 同键同体返回原事件，同键异体无 seq 消耗；revision 7 结果在 revision 8 只追加 audit-only late_rejected。

- [X] T010 [P] [US2] 写同键同体/异体、并发 append、提交点回滚和 seq 连续性的至少各 100 次故障注入于 `tests/contract/test_trace_event_idempotency.py`
- [X] T011 [US2] 实现 rejected/late_result、当前 revision 校验、未合并覆盖/隔离证据和迟到成本对账于 `src/panoptes/agent/run_events.py`，配 `tests/contract/test_trace_event_late_rejected.py`
- [X] T012 [US2] 为 043 T009 提供 ToolInvocation/TraceRef conformance：started/finished 映射、WorkingSet CAS 失败只写 late_rejected、043 无 seq/事件表/旁路于 `tests/contract/test_session_trace.py`
- [X] T013 [US2] 实现 executed 未 finished、重复完成、取消、最后一致 WorkingSet+after_seq 重放与副作用去重联合测试于 `tests/integration/test_trace_event_recovery.py`；取消与迟到故障注入各至少 100 次，断言旧结果合入为 0、已发生真实成本丢失为 0

## Phase 5: User Story 3 — 旧记录单向有损迁移 (Priority: P2)

**Goal**: 旧数据只读纳入统一投影，所有不可恢复信息显式标注，绝不猜成高保真执行。  
**Independent Test**: 全量旧 fixture 重复迁移结果确定，pending/plan_executed 不冒执行，损失报告完整。

- [X] T014 [P] [US3] 在 `src/panoptes/agent/run_events.py` 实现旧 `reasoning.run_event@1` 只读投影、origin/losses 和稳定 seq，重点保守处理 `plan_executed` 于 `tests/contract/test_trace_legacy_run_events.py`
- [X] T015 [P] [US3] 实现 RunRecord 当前快照、pending/skipped/terminal step 和不可恢复覆盖历史的有损迁移于 `src/panoptes/agent/run_record.py`，配 `tests/contract/test_trace_legacy_run_record.py`
- [X] T016 [P] [US3] 实现 JSONL/DbRunLog 的任务归属校验、截断/重导损失和幂等导入于 `src/panoptes/agent/harness/runlog.py`、`src/panoptes/platform/repo.py`，配 `tests/contract/test_trace_legacy_runlog.py`
- [X] T017 [US3] 对全部旧事件类型、step 状态与 spool 类型执行两次迁移对账并输出逐字段损失覆盖率报告于 `tests/contract/test_trace_legacy_migration.py`、`specs/041-run-trace-single-source/validation.md`

## Phase 6: Polish & Cross-Cutting Concerns

- [X] T018 [P] 增加嵌套秘密、签名 URL、原始 prompt/CoT、深度/字节超限、NaN、恶意证据引用和不可信 payload 的 fail-closed 反例于 `tests/contract/test_trace_event_security.py`
- [X] T019 [P] 验证 SQLite/PostgreSQL 加法迁移、trace head 锁、唯一约束与回滚代码路径，未具备 PG 环境时如实标 unmeasured 于 `tests/integration/test_trace_db_concurrency.py`
- [ ] T020 运行相关旧测试与可用 unit/contract/integration 回归并记录零未解释差异，不调用真实模型或服务器于 `specs/041-run-trace-single-source/validation.md`
- [X] T021 更新 writer/reader、043 adapter、旧系统停写/drain/切换和损失语义的操作说明与验证命令于 `specs/041-run-trace-single-source/contracts/examples/README.md`

## Dependencies

```text
Setup: T001, T002（可并行）
Foundational: T003 → T004 → T005
US1: T006 可与 T007/T008 并行准备；T009 依赖 T005/T007
US2: T010 依赖 T004；T011 依赖 T004；T012 依赖 T005/T011；T013 依赖 T011/T012
US3: T014/T015/T016 可并行；T017 依赖三者
Polish: T018/T019 可并行；T020/T021 依赖对应实现与测试
```

043 边界：041 T004/T005/T011 是 043 T009 的直接契约输入；完整 WorkingSet CAS 与执行租约联测还依赖 043 对应 foundational 实现。041 不替 043 实现 WorkingSet、BudgetLedger 或 EvidenceGraph。

## Parallel Execution Examples

- 契约与 fixture：T001 与 T002。
- US1：T006 的 lifecycle 反例与 T007/T008 的 adapter 改造可在 writer 接口冻结后并行。
- US3：T014、T015、T016 三类 legacy adapter 可按 fixture 分文件并行，T017 统一对账。
- 安全与数据库：T018 与 T019 无共享文件，可并行。

## Implementation Strategy

1. **MVP = US1**：先完成唯一 writer/reader 和真实执行投影，证明 planned 不再冒执行。
2. **随后 US2**：在唯一写入点补幂等/迟到 fencing，再接 043 conformance；不先建第二恢复账。
3. **最后 US3**：旧记录只读迁移，信息不足就保留缺口；不得为追求“全字段”伪造历史。
4. 每个阶段先让反例失败，再实现至通过；不得通过删除反例、静默过滤或放宽状态语义完成勾选。
