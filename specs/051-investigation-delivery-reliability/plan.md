# Implementation Plan: 勘查交付可靠性（051）

**Branch**: `051-investigation-delivery-reliability` | **Date**: 2026-11-20 | **Spec**: [spec.md](./spec.md)

**Status**: Implementing（第一波）

## Summary

修复 043 停止门消费的事实层，使 `answered` 可达而非把降级藏起来。第一波四件：
**L0.1** 逐调用成本隔离（contextvar 收集器，修并行共享 `scope.cost_entries` 竞态）；
**L0.2** 主循环模型调用经 `after_model_call` 入账；
**L1.1** 测量载荷摘要入 trace、全量入证据存储（secrets 仍 fail-closed、拒绝落日志）；
**L5.1** 会话路径接 `EvidenceGraphStore.save_graph` 落库。
设计全文见 [`050/design-degradation-resolution.md`](../050-budget-uplift-honest-delivery/design-degradation-resolution.md)。

## Constitution Check（v1.6.0）

| 原则 | 对账 |
|---|---|
| I 证据链优先 | 强化：全量测量留证据存储，trace 摘要带 ref，结论仍可溯源全量。 |
| II 免费信号先行 | 不变：motion_map/检测零 token 路径不受影响。 |
| III 测量 vs 语义 | 不变：摘要化只动传输层，不改测量/语义分层。 |
| IV 双语完备 | 本波后端事实层，目标无新增用户可见字符串；日志/拒绝码用既有双语或英文 code。 |
| V 诚实降级 | **核心约束**：不放宽 StopPolicy；降级率下降只来自消除 bug/结构性降级；tokens 不可得显式 unknown 不写 0。 |
| VI 对照组与回归 | 离线 unit+contract；SC-006 真实网关回归显式 pending，不以离线断言宣称质量。 |
| VII 场景包边界 | 不变：记账/传输/落库是平台层，不进场景包。 |
| VIII 凭证纪律 | 不变：secrets fail-closed 不放宽；无新增凭证路径。 |
| IX 不以档位拒绝 | 不变：effort 仍是投影。 |
| X 决策权归属 | 不变：余额由确定性记账产生，模型不自行扩权。 |
| XI 记忆与时间线 | 强化：证据图落库使时间线/复核可恢复。 |
| XII 轨迹单一事实源 | **强化**：041 仍唯一执行 trace；claim/复核入 V30 证据存储并与 041 对账；不新建第二账本。 |

**结论**: 无违反；宪法不修订。

## 技术设计（第一波）

### L0.1 逐调用成本隔离（agent_runtime.py）
- 现状：`_record_model_call`/`_record_local_work` append 到共享 `scope.cost_entries`（:310）；
  `_take_cost_entries`（:353-356）清空整个列表。Phase A 多线程并发 → 串账 + unknown 回退条。
- 设计：新增模块级 `contextvars.ContextVar` 持有"当前调用成本收集器"（list）。
  - 工具调用入口（同步 `invoke` 与并行 Phase A worker）set 一个**全新 list**；`asyncio.to_thread` 复制 context，兄弟线程互不可见。
  - `_record_model_call`/`_record_local_work`：收集器存在则 append 到它，否则回退 `scope.cost_entries`（兼容未隔离路径）。
  - `_take_cost_entries`：优先 drain 当前收集器（取走并清空），否则 drain scope。
  - 并行 Phase B `_commit_with_precomputed` 在 worker 线程内 set 收集器后 commit，确保 drain 本调用条目。
- invocation 时间戳：`started_at` 取 Phase A 实际开始（并行路径在 to_thread 前记录），`ended_at` 取 commit 完成。
- 兼容：plain ReAct（无并行）走 scope 回退路径，行为不变。

### L0.2 主循环模型入账 — spike 完成，实现延期（T021）
- spike 结论：主循环 usage **已被捕获**（`HarnessRuntime._attach_usage_callback` 经 AFTER_MODEL_CALL 读 `usage_metadata` 累计到 sink，取不到保持 available=False）。
- **缺口与延期理由**：043 `BudgetLedger` 是"仅由 041 invocation 成本派生"的 append-only 账本；主循环 ReAct 调用非 invocation 级。
  注入需 turn 级 finished 事件 `actual_cost` 承载主循环 direct_model 条目 + `budget._cost_from_event` 扩展 scope=turn 摄入 +
  停止判定前消费（当前 turn finished 在 ledger.close 之后发射）。属 043 账本摄入契约实质改动，不宜 inline 硬改 → 延期专项 T021。
- **关键**：L0.1 消除虚假 unknown 回退条后，工具成本已使各维度 used 非 None → 余额已知 → 重入解锁。
  L0.2 是墙钟/token 记账精度精修（ledger wall 低报），非降级锁的功能阻塞；真实墙钟约束另由 HarnessBudget.timeout_s 独立强制。

### L1.1 测量载荷传输（run_events.py）— 第一波实现：按类型放宽有界上限
- 现状：`_assert_safe_trace_value`（:264-300）数组上限 256（timestamps 10000）；detections 304/614 → 拒绝。
- **第一波实现（已落地）**：对已类型化测量数组键（`_MEASUREMENT_ARRAY_KEYS`：detections/boxes/tracks/…）上限 256→4096；
  canonical_bytes 1MiB 封顶不变；secrets/敏感键/depth 仍 fail-closed；拒绝经 `_LOG.warning` 落 code+details。
- **为何不做摘要化（设计修正）**：`observation_envelope` 同时喂 trace 与证据图重建（`observation_from_envelope`），
  在信封处摘要会使图重建拿到摘要 → save_graph 落摘要 → 丢全量证据（违反宪法 I）。全量已由 L5.1 落库；
  摘要化+ref 须先确保图重建独立于 trace payload，留作后续精修（T022）。放宽有界上限是保守且不丢数据的第一波选择。
- 验收：614 detections 入 trace 成功；secrets 仍拒；拒绝有日志（test_trace_measurement_limit_051 6/6 + 安全 50/50）。

### L5.1 证据图落库（core.py 会话路径）
- 现状：`_graph_loader` 只读内存捕获（core.py:3095-3100）；`EvidenceGraphStore.save_graph` 仅 investigations_api 接线。
- 设计：会话 turn 结束、复核完成后，经 `EvidenceGraphStore(db, tenant, user).save_graph(graph)` 持久化
  （append-only，expected_revision CAS）；graph_loader 优先读存储、回退内存捕获。
- 对账：落库 graph_id/revision 与 working_set.evidence_graph_ref 一致；与 041 trace 同事务或紧随。

## 修订映射 / 架构门禁
- 触及 `agent_runtime.py`（成本/投影）、`completion_rail.py`（入账）、`run_events.py`（拒绝日志）、`core.py`（落库）。
- 若 `HarnessRuntime.run`/受指纹函数变化 → 按流程显式评审更新 043 architecture-baseline（before/after + 理由），count_growth 保持 0。
- 零新迁移槽（复用 V30/V31）。

## 验证策略
- 每层确定性 unit/contract 测试（见 tasks）；`pytest tests/unit tests/contract -q` 最小回归。
- SC-006 真实网关回归 pending（同样 3 视频 + 提示词前后对比降级码/覆盖/重入）。
- 无 GT 不宣称准确率；折叠→矛盾因果待 L4 消融。

## 第二波技术设计（L2/L3/L0.2，2026-11-20 续）

### L3.1 部分可信认知态（已实现，T018）
- `stop.py`：`SessionStopStatus` 增 `partial_verified`；`_FAILURE_CLAIM_CODES`（body_claim_policy_failed/verification_rejected/not_performed/undecidable/content_read_required/negative_coverage_*）标记失败命题；
  body-eligible 且未被失败码引用者为已验证子集。决策树：`findings` 非空时 `partial_verified iff (verified_claim_ids and failed_claim_ids)`，否则 partial。
  **混合态语义**：必须同时有已验证子集与失败命题（镜像答案 verified/[Unverified·Reopened]）；仅交付/开放问题/假设/撤回缺口或单命题被拒无剩余 → partial。
- `StopDecision.verified_claim_ids`（仅 partial_verified 填充）；`service.py` 两映射 partial_verified→partial；`completion_rail` 校验集补；`core.py::_annotate_answer_stop_status`（模块级，handle_turn if 数 20 不变）；`cards.js` 双语徽章。
- 不放宽诚实门：answered 仍零 findings；partial_verified 仍降级。粒度细化 ≠ 降级率下降。

### L2.1 交付履行（实现中，T016，子代理 l2-delivery）
- 根因：`_delivery_requirements` 把 table→required "list"，`_turn_deliveries` 建 pending，会话路径无履行 → `required_delivery_incomplete` 永久 partial。
- 冻结契约：`DeliveryItem` delivered 必须真实 artifact_refs + 全 validation True + checked_at + 无 error_codes（state.py:464-475）。
- 设计（targeted/additive，保 049 并发）：
  - 新 `session/fulfillment.py`：良构 markdown 表格/结构化报告纯解析 + `InlineDeliveryFulfiller`（物化→ArtifactRecord→validating+全True→`DeliveryValidator.validate_item`→delivered；无内容/无物化能力→`declare_missing` 双语）。
  - `session/runtime.py`：`__init__` 加可选 `delivery_fulfiller` + 新方法 `_fulfill_inline_deliveries`（条件全在方法内），run() 复核块后无条件调用一次，写 `_runtime_updates["delivery_state"]`（service._drive CAS 更新后重跑 StopPolicy）。不改 _adjudicate/_satisfy/_ensure_reopen。
  - 新 `platform/session_delivery.py`：`ScopedMaterializer`（storage.put 原子写 + repo.upsert_storage_object 持久注册，artifact_id=storage_objects.id，scoped 键 tasks/{t}/{u}/{inv}/deliveries/…，满足 storage.key_scoped 与 delivery._key_in_owner_scope）；`StorageObjectResolver` 按 id+tenant+user re-resolve。下载授权经 investigations_api 新增只读 GET（tenant+user 双收窄、同形 404、DeliveryValidator 重校验）。S3/缺 root→materialize=None→诚实 missing。
  - `core.py` 只改 `_delivery_requirements`（非指纹符号）：Table 1/2 具名表→具体交付项；弱匹配（裸"列表"/"逐条"）不再造 required 义务→answer-only。**handle_turn 零改动**。

### L2.2 问题分解 + 终态暴露（设计，T017）
- stop_reason 暴露：`_make_stop_tool` schema 的 stop_reason 当前是自由 string（无 enum）→ 模型传非法 "answered"（上午 ×2）。修：加合法 enum（goal_closed_low_gain/user_requested_stop/capability_blocked）+ `_STOP_TOOL_SPEC.description` 双语说明（"answered" 是 StopPolicy 结果非 stop_reason；资源触顶由系统检测）。
- 问题闭合：`_satisfy_questions_from_review` 现要求某问题全部命题通过才 satisfied；单一 q_turn_1 承载全部命题 → 一条被拒全盘 open。L0.1 通电重入 + L3.1 粒度已大幅缓解；完整子问题分解（结构化提示词→子问题，各自独立闭合）为可选精修，被拒命题单独跟踪接 L3。
- 双语 reason：缺中文 reason（上午 ×1）由 schema/提示词强制双语。

### L0.2 主循环入账（设计 + 陷阱，T021）
- usage 已被 `harness/runtime.py::_attach_usage_callback` 捕获到 usage_sink（input/output tokens, available），HarnessResult.usage 携带；service._drive 经 result.harness 在停止判定前可得。
- **陷阱（unknown 毒化）**：`budget._sum_dimension` 任一 entry 某维 unknown → 该维聚合 None → balance unknown。主循环 entry 若 tokens 不可得标 unknown，会**重新毒化** token 聚合（比不发射更糟，回退 L0.1 成果）。故仅当 tokens 可得时发射全已知 entry（非消耗维 cpu_s/decoded_frames/storage_bytes 标已知 0）；tokens 不可得时只记 wall/model_calls 而不毒化 token 维，或不发射该 entry。
- 契约改动：`budget._cost_from_event` 现仅认 finished scope=invocation（invocation_id 须 call_）+ late_result audit_only；turn/run 总量明确非条目源。扩展 scope=turn 摄入须处理 actual_cost=None（当前 turn finished actual_cost=None，若直接匹配会触发 terminal_cost_entries_required）+ turn 级 invocation_id（turn 事件无 call_ invocation_id）。
- 排序：turn finished 在 ledger.close 之后发射；主循环成本须在停止判定前消费 → 拟在 service._drive 取 result.harness.usage 后、_stop 前发射并消费。属 043 账本摄入契约实质改动，须专项测试（N 次累计、tokens 缺失不毒化、余额仍已知）。
- **非功能阻塞**：L0.1 已使余额已知/重入解锁；L0.2 是墙钟/token 记账精度精修（ledger wall 低报），真实墙钟另由 HarnessBudget.timeout_s 强制。

### L1.1 摘要化 / L4.1 综合（边界，T022/T019）
- L1.1 摘要化：信封同时喂 trace 与图重建（runtime 从 observations.projection() 取信封重建图），在信封处摘要会丢全量证据（宪法 I）。须先解耦图重建独立于 trace payload（图重建读内存全量信封/证据存储，trace 只存摘要+ref）。第一波放宽有界上限（4096）已覆盖现实场景（614 检测），L5.1 已落全量；摘要化留 T022 精修，不冒进。
- L4.1 综合：`_synthesize_partial_wrapup` 现为超时兜底独立综合调用；泛化为最终答案统一从证据图已验证 claim+引用观察全文综合（不论是否触顶），多一次有界调用。**折叠→矛盾因果未消融证实前不得宣称为定论**（当前仅相关）；消融需真实网关（同视频全文 vs 折叠指针对照被拒命题数），标记 pending_real_gateway。