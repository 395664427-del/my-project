# Implementation Plan: 053 勘查运行时止血、预算单源闭环与业务优先交付

**Branch**: `053-investigation-runtime-ergonomics` | **Date**: 2026-11-20 | **Spec**: [spec.md](spec.md)

## Summary

围绕 `051/052` 之后仍暴露在真实运行与 UI 呈现中的四组缺陷（`E1` Rail-Policy 死锁与内部报错直出、`E2` `[Review provenance]` 前置与单模型误报降级 / `Insufficient evidence`、`E3` `[:12]` 步数假显示 + KV Cache 抖动 + VWM `[PIN]` 挤占尾部、`E4` `get_evidence` 毒化账本与超时丢主循环用量），在统一 `InvestigationSession` 链路内实施**零迁移、零第二执行器、零改 `handle_turn`** 的精确工程修复，并更新对应单元/契约测试与门禁基准。

## Technical Context

- **Language/Runtime**: Python 3.11+（`src/panoptes/`）+ 原生 ES6 前端（`web/app/cards.js`、`web/app/views/chat.js`）
- **Storage**: 复用 `V30/V31`，无 DB DDL 迁移
- **Dispatch & Architecture Guardrails**:
  - 严禁修改 [`handle_turn`](file:///Users/jameswang/Desktop/AIVideoPlatform/src/panoptes/agent/core.py#L3230) 与 `loop/dispatch.py`，保证 `scripts/dispatch_fingerprint.py --check` 零漂移（宪法 X）。
  - 优先修改非受指纹辅助函数（`_annotate_answer_stop_status`、`reconcile_verified_answer_body`、`build_session_turn_runner`、`ToolPolicy`、`TaskCompletionRail`、`TaskPlanningRail`、`VisualWorkingMemoryProcessor`、`_build_chat_payload`、`unseen`）；若修改受 `043` 指纹保护的 `HarnessRuntime.run` 以在超时分支保留 `usage_sink`，须同步按 `043` 流程在 `specs/043-unified-investigation-session/contracts/architecture-baseline.json` 提交 `reviewed_fingerprint_changes` 评审记录并跑通 `check_session_architecture.py --check --tree WORKTREE`。
  - 明确修订 `051 T019` 两个契约断言（`tests/unit/session/test_evidence_synthesis_051.py` 中 `.startswith("[Review provenance]")` 改为业务结论前置 + 文末/结构化自审披露），满足用户“先答业务结论”指令且继续严守宪法 V。

## Constitution Check

| 原则 | 状态 | 说明 |
|---|---|---|
| I 证据链优先 | ✅ | 不放宽三元组与观测锚点要求；死锁兜底重综合严格基于真实已采观测 |
| III 分层模型 | ✅ | 不引入新专用模型或绕过边界；为后续 `047/048` 留出干净执行核 |
| IV 双语完备 | ✅ | 新增 `cards.js`/`strings.py` 徽章文案成对提供 zh/en；`check_i18n.py` 必须 `missing=0` |
| V 诚实降级 | ✅ | 保留 `StopPolicy` 单模型 `independent_review_unavailable` 审计态与 `independent_endorsement=False` 显式披露，仅把披露移至正文末尾/结构化卡并将 UI 运行状态与“故障降级”解耦；`sampled` 不再假装细看，仍保留 `not_fine` 声明 |
| VII 场景包边界 | ✅ | 全部改动通用且领域无关 |
| X 决策权归属 | ✅ | `handle_turn` 与 `loop/dispatch.py` 零改动；`dispatch_fingerprint` 保持不变 |
| XI 记忆与时间线 | ✅ | 修复 VWM 截断丢尾部/阴性区间，保护时间线工作记忆与 KV 前缀 |
| XII 轨迹单一事实源 | ✅ | 步数统计对齐真实 `tool_trace` 全量，移除 `[:12]` 裁剪假象；超时保留主循环实测用量 |

## Target Files & Design Changes

1. **E1 预算单源 & 死锁清除**:
   - `src/panoptes/agent/harness/budget.py`: 完善 `HarnessBudget.can_afford()` 检查 `max_tool_calls`、`max_iterations` 与 `_tool_budget_exhausted`。
   - `src/panoptes/agent/harness/policy.py`: 对控制/记忆回溯工具 `{"propose_stop", "recall_observation", "get_conversation_context"}` 在 `check()` 之后跳过 `before_tool()`；拦截 `BudgetExceeded` 时记录 `policy.budget._tool_budget_exhausted = True`。
   - `src/panoptes/agent/agent_runtime.py`: `build_session_turn_runner` 在 `reentry > 0` 时读取 `turn_context.ledger` 剩余 `model_calls` 为重入留足 `max_tool_calls`（不再夹死成 `3`）。
   - `src/panoptes/agent/session/runtime.py`:
     - `_seed_zoom_call_count`：重入开机从 `prior_projection` 统计已成功 `zoom` 次数，避免误报 `ambiguity_needs_zoom`；
     - `TaskCompletionRail` `budget_remaining_fn` 联合校验 `active_budget.can_afford(calls=1)`；
     - `_synthesis_trigger_reason` 识别内部死锁吐槽/拒单特征或 `_tool_budget_exhausted`，在有观察时触发证据驱动重综合。
2. **E2 业务优先 & 口径解耦**:
   - `src/panoptes/agent/core.py`:
     - `_apply_independence_disclosure`：业务正文保持首段，`review_provenance` 结构化对象与末尾双语注记落盘，`limitations` 原样保留；
     - `_annotate_answer_stop_status`：基于 `stop_decision.reason_codes`、`reply.ok`、verified/unverified 命题及覆盖真相设置 `execution_degraded`、`self_reviewed_only`、`evidence_status` 并校准 `evidence_coverage.sufficient`。
   - `src/panoptes/agent/loop/runtime.py`: `unseen()` 分段标注精确边界，不让相邻微短 `unknown` 把整段 `sampled` 改写为 `kind="unknown"`。
   - `src/panoptes/platform/agent_api.py`: `_build_chat_payload` 对 `execution_degraded is False` 的单模型完结响应保持 `execution_status="completed"`。
   - `web/app/cards.js`: 更新 `.ans-head` 判定优先尊重 `full.execution_degraded === false` 与 `full.evidence_status`，展示温和 `Self-reviewed` / `单模型自审` 标签而非误报红/黄降级。
3. **E3/E4 长片可观测性、KV 缓存与成本**:
   - `src/panoptes/agent/assistant.py` & `web/app/views/chat.js`: `Reply.meta()` 附 `tool_trace_total` 且不再把 100+ 步强制裁剪成 12（保留完整计数并将明细放宽至 200 条）。
   - `src/panoptes/agent/harness/rails/planning_rail.py` & `skill_rail.py`: `SkillUseRail` `priority=30` 先于 `TaskPlanningRail` `priority=90`，规划注入按语义内容去抖，移除前缀易变 `r{rev}`。
   - `src/panoptes/agent/harness/visual_working_memory.py`: 渲染预算优先分配给 `[NEG]`、最新 `active_notes` 与近期 `[FOLDED]`，历史 `[PIN]` 让位截断。
   - `src/panoptes/agent/agent_runtime.py`: `_NON_MEDIA_ZERO_TOKEN_TOOLS` 补齐 `"get_evidence"`。
   - `src/panoptes/agent/harness/runtime.py`: `TimeoutError` 分支在 `usage_sink["available"]` 为真时回传已累计主循环用量（并按流程评审 `architecture-baseline.json`）。
