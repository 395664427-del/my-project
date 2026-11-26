# 041 TraceEvent 离线契约示例

本目录只含合成数据与确定性验证，不导入产品代码，不读取凭证，不访问网络，不调用模型，不启动服务器。

## 运行

从仓库根目录执行：

```bash
PYTHONDONTWRITEBYTECODE=1 python3 specs/041-run-trace-single-source/contracts/validate_examples.py
```

依赖：Python 3.11+ 与已安装的 `jsonschema`（本次实测 4.26.0）。脚本不安装依赖，不写入验证结果文件。

本次结果：

```text
PASS meta-validation: Draft 2020-12 schema
PASS valid/001-planned.json
PASS valid/002-executed.json
PASS valid/003-observed.json
PASS valid/004-finished-invocation.json
PASS valid/005-revised.json
PASS valid/006-rejected-pre-execution.json
PASS valid/007-late-rejected.json
PASS valid/008-legacy-finished.json
PASS invalid/executed-missing-actual-args.json: rejected as expected (jsonschema rejection)
PASS invalid/late-rejected-merge-policy.json: rejected as expected (jsonschema rejection)
PASS invalid/late-rejected-revision-regression.json: rejected as expected (revision_regression)
PASS invalid/missing-tenant.json: rejected as expected (jsonschema rejection)
PASS invalid/planned-masquerading-as-executed.json: rejected as expected (jsonschema rejection)
PASS invalid/unknown-cost-zero.json: rejected as expected (usage_unknown_not_zero)
PASS invalid/unsafe-nested-secret.json: rejected as expected (jsonschema rejection)
SUMMARY meta=PASS valid=8/8 invalid=7/7
```

## 合法例覆盖

| 文件 | 证明点 |
|---|---|
| `valid/001-planned.json` | approved planned 仍只有计划参数、估计成本与覆盖意图，不是执行事实 |
| `valid/002-executed.json` | 真实开始带 attempt、engine、实际参数/hash，尚未宣称成功 |
| `valid/003-observed.json` | 实际观察、帧点/max_gap/ROI/方法/语义状态和证据引用关联 executed |
| `valid/004-finished-invocation.json` | invocation 终态、成本 entry/totals/budget、覆盖和证据引用 |
| `valid/005-revised.json` | 追加 from→from+1 的计划修订、supersedes、双语理由与证据；同一事件类型也可承载 Claim 等受支持 subject |
| `valid/006-rejected-pre-execution.json` | 写操作在执行前被拒绝，state_effect=not_executed |
| `valid/007-late-rejected.json` | 原 revision 7、当前 revision 8；真实成本保留，但覆盖/证据只隔离审计，不 merge |
| `valid/008-legacy-finished.json` | 旧 run event 的有损只读投影；turn/revision/cost/coverage 不可知不补造 |

## 非法例覆盖

| 文件 | 预期拒绝 |
|---|---|
| `invalid/planned-masquerading-as-executed.json` | event_type=planned 却使用实际执行 payload |
| `invalid/executed-missing-actual-args.json` | runtime executed 缺实际参数 |
| `invalid/unsafe-nested-secret.json` | 任意深度的敏感 key fail closed；示例值是合成非凭证 |
| `invalid/late-rejected-merge-policy.json` | 迟到结果试图 merge_into_current |
| `invalid/late-rejected-revision-regression.json` | 当前 revision 小于原 revision；由确定性语义校验拒绝 |
| `invalid/unknown-cost-zero.json` | input_tokens 声明 unknown 却写数值 0；由语义校验拒绝 |
| `invalid/missing-tenant.json` | 缺 tenant_id，不能形成内容事实 |

## 验证层级

1. `Draft202012Validator.check_schema`：schema 自身 meta-validation。
2. `Draft202012Validator(..., FormatChecker())`：实例形状、枚举、必填、ID、日期时间与递归 SafeObject。
3. `semantic_errors`：canonical request/args hash、Usage 未知维度与求和、Window/帧点/max_gap、覆盖语义、revised +1、late revision 不倒退。
4. 非法例先把 request_hash 规范化，确保它们因标明的缺陷失败，而不是偶然因 hash 错误失败。

跨事件存在性、并发 seq、幂等写入、数据库事务、真实 tenant 归属、WorkingSet CAS 与执行副作用去重无法由单实例 JSON Schema 证明，必须由 [tasks.md](../../tasks.md) 中后续 writer/contract/integration 测试关闭。当前 8/8 + 7/7 只证明离线契约可执行，不代表产品 writer、迁移或 043 切换已完成。

---

# 041 writer/reader、adapter 与迁移操作说明（T021）

> 当前状态：T001–T019 已完成离线实现与回归；以下是操作边界，不表示 REAL_RUN、PostgreSQL live 或生产 session-only 已完成。

## 1. 唯一写读入口

- `append_trace_event(db, tenant_id=…, user_id=…, event=…)`：唯一 runtime append writer。调用方不提供 `event_id/seq/recorded_at`；writer 负责 canonical request hash、schema/语义/安全、因果/状态机、幂等、事件和 trace head 原子提交。
- `read_trace(..., after_seq=…)` / `trace_ref(...)` / `trace_projection(...)`：按 tenant+user 读取、分页游标和只读投影。跨用户、跨租户与不存在统一 `trace_not_found`，不泄露其他属主是否存在。
- `bootstrap_trace(...)`：新会话可返回 `{last_event_id:null,last_seq:0}`；首个 planned 后必须为严格事件游标。ToolInvocation 另用 `invocation_event_refs` 保存 planned/started/finished，不把两种引用混成一个字段。
- `tool_invocation_projection(...)`：生成 043 兼容投影。executing 可有零成本 entry，终态必须有成本 entry；late 与 executing 可保留 superseded 当前计划。spend policy 由 wrapper 按金额、阈值、币种、余额和批准重算，未批准或 unknown 支出 fail closed。

**唯一事实源原则**：`run_record.py`、`harness/runlog.py`、`reasoning/execution.py`、API/UI 只能翻译命令或读取投影，不得另建事件表、调用方 seq、UPDATE/DELETE 事实或双写权威记录。

## 2. 计划、执行、终态与迟到

1. `planned` 只表示计划；`executed` 只表示实际开始；`finished(scope=invocation)` 才表示调用终态。
2. `observed` 必须引用同一次 accepted executed；planned-only 不形成成本、覆盖或有效 Observation。
3. `rejected(pre_execution)` 后不得开始同 attempt；真正重试使用新 attempt。
4. revision 前进、取消或计划被取代后，迟到结果只能 `rejected/late_result + audit_only`：真实成本进入 audit-only 对账，覆盖和证据保持 unmerged/quarantined，绝不写回新 WorkingSet。
5. executing 尚无成本 entry 是正常状态；终态即使 usage 未知，也必须有带 `unknown_dimensions` 的成本 entry，禁止写 0 冒充。
6. append 与 WorkingSet CAS 不得被描述为天然嵌套事务。当前实现采用 **Trace-first + CAS 失败后从最后一致快照和 after_seq 重放对账**；执行租约与 provider idempotency 负责防实际副作用重复，事件去重本身并不足够。

## 3. 旧记录只读迁移

- `project_legacy_run_events` / `read_legacy_trace`：旧 `agent_run_events` 的 52 类事件只读投影。
- `run_record.project_legacy_record`：RunRecord 当前快照的六类 step 状态有损投影。
- `harness.runlog.project_legacy_runlog`：run_start/step/decision/run_end 四类 spool 与 DB 再导入投影；父任务鉴权行才是 tenant/user/task 权威，不能信文件内归属。

所有 surrogate ID/seq/request hash 均由原记录确定；重复迁移结果一致。`origin.kind=legacy_migration` 和 `origin.losses` 必填。常见损失包括：

| loss | 必须行为 |
|---|---|
| `turn_id_unavailable` / `working_set_revision_unavailable` | 保持 null，不补 turn 或 revision 1 |
| `plan_execution_ambiguous` | `plan_executed` 名称和 planned/actual 摘要不得猜成 executed |
| `actual_arguments_unavailable` | 不把窗口摘要当真实调用参数 |
| `occurred_at_approximated` | 可保留旧 created_at，但不反推精确 started_at |
| `prompt_or_raw_payload_already_dropped` | 只保留安全摘要，不重建 prompt、原始输出或凭证 |
| `tenant_user_from_import_context` | 记录归属来自鉴权导入上下文，不信 spool 自称 |
| `sequence_scope_changed` | 标记 DB 重导或 trace 合并造成的顺序口径变化 |
| `cost_attribution_unavailable` | 成本保持 run 级或 unknown，不复制到每个 step，也不写 0 |

## 4. 停写、drain、切换与回退

1. **冻结旧写入**：停止 RunRecord/DbRunLog/旧 execution 的权威写入入口；保留旧表和 JSONL 只读。
2. **drain**：等待在飞运行结束；executed 未 finished 的历史只能显示“已开始、终态未知”，不得补 succeeded。
3. **单向投影**：对旧事件、RunRecord、RunLog 做两次迁移，确认 ID/seq/hash 一致、字段 loss 完整、schema 全过。
4. **对账**：核对事件数、run/turn/invocation、成本与 audit-only 成本、覆盖/quarantine、损失清单；未知不得写 0。
5. **切换读取**：API/UI 改读 041 投影；新写仅走 041 命令 adapter，不设置 shadow 双写期。
6. **回退**：用代码回退恢复旧读取，不删除新事件、不回滚已产生证据、不把旧表重新变成双写目标。session-only 还必须另过 043 parity、B0 与独立质量门。

## 5. 验证命令

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:src .venv/bin/python \
  specs/041-run-trace-single-source/contracts/validate_examples.py

PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:src .venv/bin/pytest -p no:cacheprovider \
  tests/unit/test_trace_event_writer.py \
  tests/unit/test_run_events.py \
  tests/unit/test_agent_run_record.py \
  tests/contract/test_run_events_playbook.py \
  tests/contract/test_trace_event_schema.py \
  tests/contract/test_trace_event_migration.py \
  tests/contract/test_trace_event_reader.py \
  tests/contract/test_trace_event_lifecycle.py \
  tests/contract/test_trace_event_idempotency.py \
  tests/contract/test_trace_event_late_rejected.py \
  tests/contract/test_session_trace.py \
  tests/contract/test_trace_legacy_run_events.py \
  tests/contract/test_trace_event_security.py \
  tests/contract/test_trace_legacy_run_record.py \
  tests/contract/test_trace_legacy_runlog.py \
  tests/contract/test_trace_legacy_migration.py \
  tests/contract/test_reasoning_async_api.py \
  tests/integration/test_trace_event_recovery.py \
  tests/integration/test_trace_db_concurrency.py \
  tests/integration/test_agent_runlog.py -q
```

当前上述 20 个文件共 **149 tests**，实际回归全部通过，**1 个 PostgreSQL live 明示 skip**。`validate_examples.py` 为 **8/8 valid、7/7 invalid、meta PASS**。PostgreSQL live、REAL_RUN、生产 session-only 与模型质量均未由此证明。

## 6. English operational note

Use only the 041 append writer and tenant+user readers for new runtime facts. Planned is not executed, executing is not finished, and late results are audit-only. Legacy migration is deterministic and loss-aware: unknown turn/revision/arguments/usage remain null, pending and `plan_executed` are never promoted to execution, and no secret, raw prompt, raw output, signed URL or chain of thought is restored. Cutover is freeze → drain → project → reconcile → switch reads; never dual-write or delete evidence. PostgreSQL live and production REAL_RUN remain unmeasured.

