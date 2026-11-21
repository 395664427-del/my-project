---
description: "Task list for 053 investigation-runtime-ergonomics"
---

# Tasks: 053 勘查运行时止血、预算单源闭环与业务优先交付

**Prerequisites**: [spec.md](spec.md), [plan.md](plan.md), [specs/_registry/README.md](../_registry/README.md)

## Phase 1: Baseline & Setup

- [x] T001 检查工作区并发进程、`git status` 与三大门禁现状（`dispatch_fingerprint` / `check_i18n` / `check_session_architecture`）
- [x] T002 登记 `specs/_registry/README.md` 并产出 `053` `spec.md`、`plan.md`、`tasks.md`

## Phase 2: US1 预算单源与 Rail-Policy 死锁治理 (P1)

- [x] T003 [P] [US1] `src/panoptes/agent/harness/budget.py` & `src/panoptes/agent/harness/policy.py`：`HarnessBudget.can_afford` 纳入 `max_tool_calls`/`max_iterations`/`_tool_budget_exhausted`；`ToolPolicy` 对 `propose_stop`/`recall_observation`/`get_conversation_context` 在角色权限检查后跳过 `before_tool()` 计数并在 `BudgetExceeded` 时标记 `_tool_budget_exhausted`
- [x] T004 [P] [US1] `src/panoptes/agent/agent_runtime.py`：`build_session_turn_runner` 在 `reentry > 0` 时结合 `turn_context.ledger` 剩余额度动态扩展 `max_tool_calls` 与 `max_iterations`
- [x] T005 [US1] `src/panoptes/agent/session/runtime.py`：重入从 `prior_projection` 恢复 `_zoom_call_count`；`TaskCompletionRail` 接入 `active_budget.can_afford(1)`；`_synthesis_trigger_reason` 拦截预算死锁自述吐槽并强制重综合
- [x] T006 [US1] 新增单测 `tests/unit/test_budget_rail_unification_053.py` 覆盖死锁解除、控制工具豁免、重入额度与 zoom 计数继承、吐槽文本拦截重综合

## Phase 3: US2 业务结论优先与假降级/假不足消除 (P1)

- [x] T007 [US2] `src/panoptes/agent/core.py`：重构 `_apply_independence_disclosure` 保留结构化 `review_provenance`、文末自审注记与 `limitations`，禁止置顶覆盖业务结论；同步更新 `tests/unit/session/test_evidence_synthesis_051.py` 对应契约
- [x] T008 [US2] `src/panoptes/agent/core.py` & `src/panoptes/agent/loop/runtime.py`：`unseen()` 分段切分边界避免微小 `unknown` 污染整段 `sampled`；`_annotate_answer_stop_status` 计算 `self_reviewed_only` / `execution_degraded` / `evidence_status` 与长片覆盖充分性校准
- [x] T009 [P] [US2] `src/panoptes/platform/agent_api.py` & `web/app/cards.js` & `web/app/views/chat.js`：区分单模型自审与真实运行降级，修复 `AnswerInsufficient evidence` 误报、增温和自审标签并展示真实步数
- [x] T010 [US2] 新增/扩展单测与契约测试 `tests/unit/test_business_first_delivery_053.py` 覆盖业务优先排序、自审不标降级、长片 `sampled` 覆盖不误标不足、`unseen()` 边界保护

## Phase 4: US3 可观测、KV Cache 稳定、VWM 尾保护与成本防毒化 (P2)

- [x] T011 [P] [US3] `src/panoptes/agent/assistant.py`：取消 `Reply.meta()` `tool_trace[:12]` 截断假显示并附 `tool_trace_total`
- [x] T012 [P] [US3] `src/panoptes/agent/harness/rails/skill_rail.py` & `planning_rail.py`：`SkillUseRail` 调前优先于 `TaskPlanningRail`，规划注入按语义去抖并去除高频前缀 `r{rev}`
- [x] T013 [P] [US3] `src/panoptes/agent/harness/visual_working_memory.py`：调整截断优先级，确保 `[NEG]`、最新 `active_notes` 与近期 `[FOLDED]` 先于历史 `[PIN]` 保留
- [x] T014 [P] [US3] `src/panoptes/agent/agent_runtime.py` & `src/panoptes/agent/harness/runtime.py`：`_NON_MEDIA_ZERO_TOKEN_TOOLS` 增补 `get_evidence`；`HarnessRuntime.run` 超时保留 `usage_sink` 并按流程登记 043 baseline 评审
- [x] T015 [US3] 新增单测 `tests/unit/test_runtime_ergonomics_053.py` 覆盖步数全量、KV 去抖、VWM 尾保护、`get_evidence` 成本、`TimeoutError` 用量保留

## Phase 5: Gates & Validation

- [~] T016 运行全量 `.venv/bin/python -m pytest tests/unit tests/contract -q`、`web/tools/smoke.py` 与真实网关回归（已完成 166 条 post-edit 定向单测/离线闭环集成、scoped ruff、`check_i18n`、`dispatch_fingerprint`、`check_session_architecture` 全绿，以及 `chat/a2ui/frontend` 67/68 契约快跑；全量单元/契约与 Chromium 冒烟因缺 `chrome-headless-shell` 交由下一测试轮执行）
- [x] T017 编写 `specs/053-investigation-runtime-ergonomics/validation.md` 并更新 `specs/_registry/README.md` 状态
