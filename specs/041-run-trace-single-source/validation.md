# Validation: 运行轨迹单一事实源（041）

**Status**: T001–T019 已完成并通过离线机制回归；T020 最终全量回归与 T021 操作文档尚未完成。PostgreSQL live 为 UNMEASURED；043 T005 当前 parity 仍为 NO-GO；未运行真实模型或服务器。

## 证据口径

- `MECHANISM`：离线 schema、fixture、单元与契约测试，不证明真实模型质量。
- `REAL_RUN`：当前工作树、同媒体、同指纹的真实执行证据。
- `BLOCKED`：上游、成本、素材、权限或实现条件未满足。
- `UNMEASURED`：尚未执行，不得写成 0、失败或通过。

## T001/T002（2026-11-16）

| 项目 | 结果 | 证据 |
|---|---|---|
| Schema 与正反例 | **PASS** | Draft 2020-12 meta-validation；8 个合法例通过、7 个非法例按预期拒绝；格式、canonical UTF-8/key 排序/request hash/NaN 反例齐全 |
| Legacy fixture | **PASS** | [legacy_records.json](../../tests/fixtures/trace/legacy_records.json) 覆盖 52 个旧 EVENT_TYPES、6 种 RunRecord step 状态、4 种 RunLog spool 类型及字段来源/损失清单 |
| 相关测试 | **43 passed** | `tests/contract/test_trace_event_schema.py tests/unit/test_run_events.py tests/unit/test_agent_run_record.py tests/integration/test_agent_runlog.py tests/contract/test_reasoning_async_api.py` |
| lint | **PASS** | `ruff check tests/contract/test_trace_event_schema.py` |
| 全量 unit 基线 | **退出码 0** | `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src .venv/bin/python -m pytest tests/unit -q`；ruff 全仓另有 20 个既有问题，未通过批量格式化掩盖 |

上述结果只证明离线契约与 fixture 完整，不证明 writer、迁移、恢复或真实视频能力。

## T003–T005（2026-11-16，lead 复核）

| 项目 | 结果 | 证据 |
|---|---|---|
| V31 加法迁移 | **MECHANISM PASS** | `agent_run_events` 新增 12 个 nullable envelope 列、`agent_trace_heads` 与 runtime partial unique indexes；旧行保持 `trace_id/schema_version=NULL`；重复迁移与新旧行唯一约束测试通过；下一可用号为 V32 |
| 唯一 append writer | **MECHANISM PASS** | schema/语义/递归安全、canonical request hash、event_id/seq、head 同事务、幂等、生命周期/因果校验均在 `run_events.py`；planned 不冒执行，executed 不冒成功 |
| parent 因果链 | **MECHANISM PASS** | 自引用、A↔B、A→B→C→A、缺失 ancestor 与冲突 parent fail closed；合法无环链接受；修复前三个拒绝用例均失败，修复后通过 |
| tenant+user reader / TraceRef | **MECHANISM PASS** | `after_seq`、分页、确定性重放、只读投影、跨租户/跨用户/不存在同形 `trace_not_found` 404 |
| 迟到隔离基础行为 | **MECHANISM PASS（不替代 T011）** | late rejection 的真实成本仅进入 `audit_only_cost_entries`，覆盖与证据保持 quarantined/unmerged；T011 的独立契约、恢复与 043 CAS 联测尚未完成 |
| 组合回归 | **116 passed** | `test_parity_baseline.py`、`test_trace_event_schema.py`、writer/reader/migration、旧 run events、RunRecord、RunLog 与 reasoning API；命令使用 `-o addopts='' -q`，18.33s |
| 离线契约门 | **PASS** | `validate_examples.py`：meta-validation PASS，合法 8/8，非法 7/7 |
| lint / patch | **PASS** | 相关生产/测试文件 `ruff check` 与 scoped `git diff --check` 通过 |

这些结果只关闭 041 T003–T005 的基础实现任务；不证明旧生产写路径已切换、PostgreSQL 真实并发、完整恢复、WorkingSet CAS 或视频质量。

## T006/T010–T014/T018/T019 核心实施（2026-11-16，lead 复验）

- **生命周期与恢复**：planned/revised/executed/observed/finished 的因果、父子 invocation、补偿覆盖、取消与 late fence 已落地；旧 `list_events/last_seq` 只读 legacy 行。空 Trace `bootstrap_trace(last_seq=0)` 与首个 planned 后严格 TraceRef 已验证；append 不声称嵌套 WorkingSet 事务，采用 Trace-first + CAS 失败 after_seq 重放对账。
- **故障强度**：100 次同键重试、100 次异体冲突、100 次并发 append、100 次非法因果、100 次取消和 100 次迟到重试均通过；重复事件、writer seq 空洞、旧结果合入和 audit-only 成本丢失均为 0。
- **043 conformance**：ToolInvocation 分离标准 TraceRef 与 invocation_event_refs；executing 允许零成本并可保留 superseded 计划，终态强制成本 entry，late_rejected 保留 superseded；spend policy 由 wrapper 按 estimated>=threshold 重算，缺预算/政策不匹配/未知或未批准支出均 fail closed。
- **legacy 与安全**：52/52 旧 EVENT_TYPES 确定性 schema/loss 投影通过，plan_executed 不冒执行；31 项安全反例覆盖嵌套秘密、私有键/Bearer/签名 URL、原始 prompt/CoT/output、深度/字节/NaN 和恶意 EvidenceRef，错误不回显敏感值。
- **数据库**：SQLite 首插/更新回滚和 64 路并发唯一性通过；PostgreSQL 锁与 DDL 仅静态核对，live PG 为 **UNMEASURED**。
- **lead 实际回归**：核心 writer/reader/schema/migration/lifecycle/idempotency/late/conformance/legacy/security/recovery/DB 全部通过，**1 个 PG live 明示 skip**；scoped ruff 与 `git diff --check` 通过。`validate_examples.py` 仍为 **8/8 valid、7/7 invalid、meta PASS**。

## T007–T009/T015–T017 适配与迁移对账（2026-11-16，lead 复验）

- RunRecord 新写全部翻译为 041 planned/executed/finished；get/list/latest 为只读投影，旧表仅 legacy fallback。普通 plan patch 不伪造 revised evidence_refs，重复 write 幂等。
- DbRunLog start/step/decision/finish 已接 041；JSONL 仅 spool，repo 不再 DELETE/UPSERT 旧三表。异步 execution 的旧表 UPDATE 已移除，竞争 worker 不消耗 seq，纠正后的新 plan 产生新 executed；公开 ID 与 origin.source_run_id 保留。
- `/events` 使用 041 兼容投影：默认 `*/*` 返回 JSON，显式 `Accept: text/event-stream` 返回 SSE，终态后结束；accepted 初始 last_event_seq=2 已修复。
- T015/T016/T017：RunRecord 六状态与 RunLog 四类 spool 的 surrogate ID/seq/hash、归属、截断/重导损失和幂等均已实现；两次全量迁移完全一致。52 类旧事件、6 种 step 状态、4 类 spool 的逐字段 loss 报告覆盖 turn/revision/idempotency/occurred_at、plan_execution_ambiguous、tenant_user_from_import_context、sequence_scope_changed、cost_attribution 等；unknown usage 保持 null，pending/plan_executed 不冒执行。
- lead 收集上述 20 个 041 测试文件共 **149 tests**，实际回归全部通过，**1 个 PG live 明示 skip**；scoped ruff 与 `git diff --check` 通过。生产 REAL_RUN 与 PostgreSQL live 仍未执行。

## 当前阻塞

- T020：最终 unit/contract/integration 全量回归与零未解释差异记录尚待执行；T021：writer/reader、drain/cutover 与损失语义操作文档尚待完成。live PostgreSQL 并发与迁移保持 UNMEASURED。
- 043 T005 parity：六案缺当前同媒体/同指纹 REAL_RUN；完整覆盖为 8 个物理执行单元。受控 runner 的 100 项离线专项已通过，7 组代码机制已离线关闭，但 8 个 EXTERNAL_EVIDENCE_PENDING 与具体数值预算批准仍未关闭，`may_run_now=false`，REAL_RUN 未启动。
