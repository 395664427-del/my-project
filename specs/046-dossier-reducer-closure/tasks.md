---

description: "Task list for 046 dynamic dossier reducer & generic video reasoning closure"
---

# Tasks: 动态案卷状态归约与通用视频推理闭环（`046-dossier-reducer-closure`）

**Input**: Design documents from `specs/046-dossier-reducer-closure/`  
**Prerequisites**: [spec.md](./spec.md), [plan.md](./plan.md), [research.md](./research.md), [data-model.md](./data-model.md), [contracts/](./contracts/), [quickstart.md](./quickstart.md)  
**Status**: 共 **48** 项任务，当前 **47 项完成 / 1 项待真实网关（T033 `pending_real_gateway`）**（2026-11-18 全量闭环验证与 live 前端接入完成；详见 `validation.md`）  
**Tests**: 本规格遵循测试先行（Tests-First）：每个故事先写会失败的契约/单测/反事实集成测试，再实施代码与同步架构基线评审。

## Format: `[ID] [P?] [Story] Description`

- **[P]**: 可并行任务（不同文件、无未完成阻塞）
- **[Story]**: `US1`..`US6` 对应 `spec.md` 的六个独立故事

---

## Phase 1: Setup（规格契约校验与架构门禁准备）

**Purpose**: 在修改任何业务源码之前冻结 046 契约并核验当前基线门禁全部为绿。

- [X] T001 [P] 校验 `specs/046-dossier-reducer-closure/contracts/*.schema.json` 合法性并补充契约正反例验证于 `tests/contract/test_046_dossier_contracts.py`（FR-008, FR-009, FR-014）
- [X] T002 运行 SpecKit 预检及既有 043/045 门禁快照（`check-prerequisites.sh`、`dispatch_fingerprint.py --check`、`check_session_architecture.py --check --tree WORKTREE`）于 `specs/046-dossier-reducer-closure/validation.md`（FR-019）

---

## Phase 2: Foundational（共享纯函数、双语词条与投影底座）

**Purpose**: 所有故事共享的案卷视图拼装、权威覆盖地图投影与双语错误码底座（严格避开禁用命名及域词汇）。

**⚠️ CRITICAL**: Must finish before US1–US6 source changes.

- [X] T003 [P] 新增 `session.error.unknown_question_id`、`session.error.unknown_hypothesis_id`、`session.error.unknown_target_handle`、`session.error.handle_source_mismatch`、`session.error.crop_unavailable` 中英双语条目于 `src/panoptes/i18n/strings.py`（FR-002, FR-007, FR-011, FR-019）
- [X] T004 [P] 实现权威 `WorkingSet.coverage_cube` → 用户侧 `coverage` / `watched_frames` / `observed_windows` / `unseen` 纯投影函数于 `src/panoptes/agent/core.py`（FR-004，SC-002）
- [X] T005 实现有界 `DossierView` 构造辅助函数（`build_dossier_view`，受 `dossier-view.schema.json` 条目数上限约束）于 `src/panoptes/agent/session/runtime.py`（FR-008，SC-003）

**Checkpoint**: 基础投影与双语词条就绪，可展开 Phase A（US1 & US2）。

---

## Phase 3: User Story 1 - 在线工具装配修复与用户覆盖真相（Priority: P1 · Phase A1）🎯 MVP-1

**Goal**: 让已写的 Wing A 四大原语、ReID 实帧裁剪以及跨模态/语音/证据检索工具在唯一在线 `assistant` 会话里真实可调，并让回复中的已看帧与未看区间与 `WorkingSet` 一致。

**Independent Test**: `pytest tests/unit/session/test_online_tool_wiring_and_coverage.py`（先红后绿）

### Tests for US1 ⚠️

- [X] T006 [P] [US1] 先行编写在线工具暴露、ReID 真实帧裁剪及覆盖投影测试（断言 `refer_window`/`reid_compare`/`interact_attribute`/`segment_mask` 真实进 `_make_tools` 返回字典、非 `(None, None)` 调用、`search_*`/`get_evidence`/`get_claims` 在线注册、已看帧投影不为全片未看）于 `tests/unit/session/test_online_tool_wiring_and_coverage.py`（FR-001, FR-002, FR-003, FR-004，SC-001, SC-002）

### Implementation for US1

- [X] T007 [US1] 在 `PanoptesAgentRuntime._make_tools` 将 `refer_window`、`reid_compare`、`interact_attribute`、`segment_mask` 正式写入 `tools` 字典，并实现 `reid_compare` 基于轨迹框/时间窗的真实图像裁片抽帧与缺失降级于 `src/panoptes/agent/agent_runtime.py`（FR-001, FR-002）
- [X] T008 [US1] 为 `interact_attribute` 与 `segment_mask` 补齐 `_note_tool_coverage` 及 `WorkingSet` 覆盖 delta 上报于 `src/panoptes/agent/agent_runtime.py`（FR-002, FR-004）
- [X] T009 [P] [US1] 在 `TOOL_SPECS` / `ROLE_TOOLS["assistant"]` 与 `_make_tools` 开放 `tenant_id + user_id` 隔离的 `search_videos_by_text`、`search_videos_by_image`、`search_videos_by_video`、`search_task_artifacts`、`search_speech`、`get_evidence`、`get_claims` 只读包装（无索引/无 ASR 明确报不可用）于 `src/panoptes/agent/harness/specs.py`、`src/panoptes/agent/agent_runtime.py`（FR-003）
- [X] T010 [US1] 修复 `core._reply_from_runtime` 与 `core._a2_answer_from_react`，使用 T004 投影填充 `Reply.coverage`、`Reply.unseen`、`Reply.evidence_budget` 并保留权威 `watched_frames`于 `src/panoptes/agent/core.py`（FR-004，SC-002）

**Checkpoint**: US1 全部红测变绿，线上工具带齐备且不再虚报全片未看。

---

## Phase 4: User Story 2 - 案卷身份、问题政策路由、严格 ID 与 `dossier_view`（Priority: P1 · Phase A2）🎯 MVP-2

**Goal**: 同片新问不毁旧题，追问正确挂 `parent_id`，换片更新 `scope` 与政策，传错 `question_id` / `hypothesis_id` 明确拒答并指明合法 ID，每一步工具响应都自带紧凑 `dossier_view`。

**Independent Test**: `pytest tests/unit/session/test_dossier_identity_and_view.py tests/unit/session/test_real_model_tool_contract.py tests/integration/test_session_single_loop.py`

### Tests for US2 ⚠️

- [X] T011 [P] [US2] 先行编写多轮不覆写原问、追问父子挂接、换视频更新 scope、全量 `ClaimType` 推断、显式错误 ID 拒答及 `_tool_response["dossier_view"]` 单测于 `tests/unit/session/test_dossier_identity_and_view.py`（FR-005, FR-006, FR-007, FR-008，SC-003）
- [X] T012 [P] [US2] 更新并补充 `test_real_model_tool_contract.py`：明确区分省略 `question_id`（默认绑定主问题）与显式传入未知 ID（抛绑定错误并附合法 ID 提示）于 `tests/unit/session/test_real_model_tool_contract.py`（FR-007）

### Implementation for US2

- [X] T013 [US2] 扩展 `_infer_session_claim_types` 对接 `temporal_localization`、`unique_entity_count`、`action_count_attribution`、`holding_handover`、`negative`、`mechanism`、`cross_source_association`、`scene_attribute` 并按轮生成独立 `evidence_policy` 于 `src/panoptes/agent/core.py`（FR-005）
- [X] T014 [US2] 修复 `_session_contract` 与 `_session_graph`：换附片源更新 `scope.source_ids` 并置无效覆盖标记；区分 Turn 1 双调用/追问子问题(`parent_id`)/新独立目标(保留原问并归档旧未闭合根为 `cancelled`)；隔离一次性交付需求不粘连后续轮次于 `src/panoptes/agent/core.py`（FR-006）
- [X] T015 [US2] 修改 `SessionRuntimeAdapter._question_id` 与 `_request`：省略 `question_id` 自动绑定活动必需问题，显式未知 `question_id`/`hypothesis_id` 抛出 `InvocationError` 返回合法 ID；更新 `_tool_response` 附带 `dossier_view`（依赖 T005）于 `src/panoptes/agent/session/runtime.py`（FR-007, FR-008）
- [X] T016 [US2] 将 `open_required_questions`、`active_hypotheses` 与实体摘要接入 `TaskPlanningRail.render_prompt_section`，保持与 `dossier_view` 同源投影于 `src/panoptes/agent/harness/rails/planning_rail.py`（FR-008）

**Checkpoint**: Phase A（US1 + US2）端到端闭环，同步更新 `architecture-baseline.json`（仅审核过的指纹变动）并验证全量门禁与单测/集成通过。

---

## Phase 5: User Story 3 - 确定性归约器、`EntityRegistry`（`043 T186`）、轻量句柄与反事实门（Priority: P1 · Phase B）

**Goal**: 观察结果自动沉淀为可寻址轨迹与实体账本（关闭 `043 T186`），工具可凭句柄扩框裁图，预处理缓存与知识卡接入热路径，并以 4 条反事实 `ReActAgent` 实验验证动态工作流。

**Independent Test**: `pytest tests/unit/session/test_working_set_reducer.py tests/unit/session/test_target_handles.py tests/integration/test_counterfactual_dynamic_workflow.py` + `check_session_architecture.py --wiring-only` 达到 `8/8`

### Tests for US3 ⚠️

- [X] T017 [P] [US3] 编写 `WorkingSetReducer` 归约及 `EntityRegistry` 四口径计数分离单测（严禁无框实体）于 `tests/unit/session/test_working_set_reducer.py`（FR-009, FR-010，SC-001）
- [X] T018 [P] [US3] 编写轻量句柄（`track_id`/`entity_id`/`frame_ref`）解析、跨源拒答与 `xywh->xyxy` 自动扩框单测于 `tests/unit/session/test_target_handles.py`（FR-011）
- [X] T019 [P] [US3] 编写 4 项 `openjiuwen.ReActAgent` 本地 HTTP 反事实机制集成测试（观测分叉、假说证伪切窗转向、复核拒绝精准补证、后端缺失切换与诚实降级）于 `tests/integration/test_counterfactual_dynamic_workflow.py`（FR-013，SC-004）

### Implementation for US3

- [X] T020 [US3] 实现 `reduce_observations_to_entity_graph` 与 `EntityRegistry` 桥接（纯函数、几何仅源感知、`xywh->pixel_xyxy`）于 `src/panoptes/agent/session/reducer.py`（FR-009, FR-010）
- [X] T021 [US3] 将 `reducer.py` 接入 `ToolObservationHook.observe`（接受观测即同步更新 `WorkingSet.entity_graph` 与实体摘要）于 `src/panoptes/agent/session/runtime.py`（FR-009, FR-010）
- [X] T022 [US3] 实现 `resolve_target_handle` 于 `src/panoptes/agent/session/handles.py`，并在 `inspect_video_window(zoom)`、`segment_mask`、`interact_attribute`、`reid_compare` 中支持直接传 `target_handle`/`target_handles` 于 `src/panoptes/agent/agent_runtime.py`（FR-011）
- [X] T023 [P] [US3] 在在线探测/观察链路接入 `SessionCatalog.ready_for` 与 `ArtifactStore` 缓存检索复用，避免同片同参数窗口重复重算于 `src/panoptes/agent/agent_runtime.py`（FR-012）
- [X] T024 [P] [US3] 在 `build_session_turn_runner` 为适配当前对话/场景 packs 的 `SkillCard` 构造声明列表传给 `adapter.run(..., skill_cards=...)`（严格经 `SkillUseRail` 不可信隔离）于 `src/panoptes/agent/agent_runtime.py`（FR-012）
- [X] T025 [US3] 审核同步 `043 T186` 状态与接线门禁（`check_session_architecture.py --wiring-only --tree WORKTREE` 验证 `8/8` 通过）于 `specs/043-unified-investigation-session/tasks.md`、`specs/046-dossier-reducer-closure/validation.md`（SC-001）

**Checkpoint**: 观察自动演化案卷且可按句柄操作，4 条反事实实验全部通过。

---

## Phase 6: User Story 4 - 环内 `propose_claim`、去偏复核、记忆门与 `042` 跑者对照（Priority: P1 · Phase C）

**Goal**: 把语义命题提取前移到侦查过程，去掉复核预设乐观分数，堵住未复核长期记忆自批漏洞，并用统一 `042` 跑者跑通 MINERVA 12 题真实对比脚手架。

### Tests for US4 ⚠️

- [X] T026 [P] [US4] 先行编写环内 `propose_claim` 校验证据存在与未复核态单测于 `tests/unit/session/test_claim_proposal.py`（FR-014，SC-005）
- [X] T027 [P] [US4] 先行编写复核去偏（无预设 `semantic_correct=True`）、`gap_scan.v1` 统一、事前预算检查与 `EvidenceUnit` 延迟晋升拦截测试于 `tests/unit/session/test_verification_debias_and_memory_gate.py`（FR-015，SC-005）
- [X] T028 [P] [US4] 先行编写 `scripts/eval_anchor.py` 四臂隔离、统一 `core.handle_turn` 路由与不调用退役 `run_once` 护卫集成测试于 `tests/integration/test_eval_anchor_runner.py`（FR-016，SC-007）

### Implementation for US4

- [X] T029 [US4] 在 `object_tools.py`、`harness/specs.py` 与 `agent_runtime.py` 实现并注册零模型工具 `propose_claim`，在 `graph_builder.py` 中优先消耗已提议 `ClaimProposal` 于 `src/panoptes/agent/session/object_tools.py`、`src/panoptes/agent/session/graph_builder.py`、`src/panoptes/agent/agent_runtime.py`（FR-014）
- [X] T030 [US4] 移除 `review_turn_evidence_graph` 中预设 `answer_correctness="correct"` 与 `semantic_correct=True`；将外层规划/辅助 VLM 接入 `BudgetLedger` 事前限额于 `src/panoptes/agent/session/graph_builder.py`、`src/panoptes/agent/session/runtime.py`（FR-015）
- [X] T031 [US4] 统一在线 `measure_gap_window` 到 `gap_scan.v1` 口径；修改 `core._remember_evidence_unit` 默认落 `pending_review`，仅在全部头命题通过四层内容与引用核验后晋升 `approved`于 `src/panoptes/agent/agent_runtime.py`、`src/panoptes/agent/core.py`（FR-015，SC-005）
- [X] T032 [US4] 实现 `scripts/eval_anchor.py`（基于 `core.handle_turn` → `InvestigationSession` 驱动 MINERVA `agent` / `single_frame` / `uniform` / `dense` 四臂并落盘 041 全轨迹与对比指标）于 `scripts/eval_anchor.py`（FR-016，SC-007）
- [ ] T033 [US4] 在具备网关配置环境后实跑 MINERVA 12 题对照并落盘真实对比与失败清单（无真实模型档案时在 `validation.md` 标为 `pending_real_gateway`：`var/panoptes.db model_profiles=0`；`var/platform.db` 专属网关 DNS 解析为 `198.18.81.127` 且需 `PANOPTES_MODEL_URL_ALLOWED_HOSTS`）于 `specs/042-eval-external-anchor/validation.md`、`specs/046-dossier-reducer-closure/validation.md`（SC-007）

**Checkpoint**: 命题过程化 + 复核去偏 + 记忆防自批完成；`042` 跑者代码与离线四臂校验绿。

---

## Phase 7: User Story 5 - 多机位动态协同（`SubagentRail`）与长视频增量 Trace（Priority: P2 · Phase D1）

**Goal**: 移除多视频 `observe_agent` 旁路，让多摄像头协作由同一父会话动态派遣，并让长视频 041 Trace 消费不再 $O(N^2)$ 退化。

### Tests & Implementation for US5

- [X] T034 [P] [US5] 编写多摄像头证据触发 `SubagentRail` 动态查另一授权片源与跨租户 404 隔离集成测试于 `tests/integration/test_multisource_subagent_coordination.py`（FR-017，SC-009）
- [X] T035 [P] [US5] 编写 1K/10K `TraceEvent` 增量游标消费回归压测于 `tests/unit/session/test_incremental_trace_scaling.py`（FR-018，SC-006）
- [X] T036 [US5] 将 `SubagentRail` + `MultiSourceCoordinator` 与多源切换句柄接入 `SessionRuntimeAdapter` / `_make_tools`，拆除 `core._default_runner` 中 `len(videos) > 1` 遗留旁路于 `src/panoptes/agent/core.py`、`src/panoptes/agent/session/runtime.py`、`src/panoptes/agent/agent_runtime.py`（FR-017，SC-009）
- [X] T037 [US5] 改造 `ToolObservationHook._events` / `projection` 为基于 `last_seq` 的增量游标消费者于 `src/panoptes/agent/session/runtime.py`（FR-018，SC-006）

**Checkpoint**: 多机位动态调度进入统一 Session；万级事件不再二次方变慢。

---

## Phase 8: User Story 6 - 本地开放权重激活、双标数据集与跨领域证明（Priority: P3 · Phase D2）

**Goal**: 激活本地 SigLIP2 ReID 并明确无校准边界、推进独立双标基准与 `T177` 统计口径、不改内核完成跨两领域验证。

- [X] T038 [P] [US6] 补全基于真实磁盘 `var/models/siglip2-base-patch16-224` 对真实视频裁剪图像块的 `reid_compare` 端到端集成测试（明确标注 `calibrated=False` 边界，并修复 `reid.py` enum 为 `rejected`）于 `tests/integration/test_local_siglip2_reid_e2e.py`（FR-002）
- [X] T039 [P] [US6] 推进 `043` 首批 20 例独立双标试点与 `T177` 统计样本量口径更新于 `specs/043-unified-investigation-session/eval/`、`specs/043-unified-investigation-session/tasks.md`（SC-008）
- [X] T040 [US6] 通过新增 `ScenarioPack + SkillCard`（如体育/教学动作分析与通用场所安全）在零修改核心代码前提下通过多领域测试与 `check_session_architecture.py` 域边界检查于 `tests/integration/test_cross_domain_skill_pack_zero_core_change.py`（SC-010）

---

## Phase 9: Polish, Architecture Baseline Sync & Final Verification

**Purpose**: 在各递增里程碑合入时同步 `architecture-baseline.json`、`specs/_registry/README.md` 与 `032` 吸收台账，跑完所有静检与全测试。

- [X] T041 清理 `specs/032-analyst-agent-core/tasks.md` 中被 `043`/`046` 吸收或退役的旧项标记（不重造第二循环）于 `specs/032-analyst-agent-core/tasks.md`
- [X] T042 审核并原子化更新 `specs/043-unified-investigation-session/contracts/architecture-baseline.json`（匹配修改后符号 AST 与 `combined_fingerprint`）于 `specs/043-unified-investigation-session/contracts/architecture-baseline.json`（FR-019）
- [X] T043 运行全量门禁：`ruff check`、`check-secrets.sh`、`check_i18n.py --check`、`dispatch_fingerprint.py --check`、`check_session_architecture.py --check --tree WORKTREE`、`check_session_status.py --check`、`check_session_traceability.py --check` 与分层 `pytest`（FR-019）
- [X] T044 更新 `specs/046-dossier-reducer-closure/validation.md` 与 `specs/_registry/README.md`（诚实区分已测机制/真实待跑，绝不越权宣称未经评测的精度指标）

---

## Phase 10: Live 运行时错误透明与前端案卷工作台接线（`T045–T048`）

- [X] T045 [FR-023] 修复 `core.handle_turn` `_default_runner`：透传 `context["session_runtime_error"]`（如 `model_url_blocked` / `no_model` / `sdk_unavailable`）与双语排查提示，不再吞并为泛化 `capability_gap`；同步修复 `agent_runtime.py` `measure_gap_window` 持久 tracker `frame_index_offset` 对齐
- [X] T046 [FR-023] `agent_api.py` 为 `/api/agent/chat` 持久化顶层 `investigation_id` / `session_run_id` / 只读有界 `dossier_summary`，并修复 `GET /api/agent/runs/{run_id}/trace` 对 `plan.session_trace_id` 的 041 轨迹投影
- [X] T047 [FR-023] 前端接入 `web/app/session.js`（补齐 `budget.limits` 与 `working_set` 案卷概要）→ `web/app/views/chat.js`（案卷工作台按钮+侧边抽屉）与 `web/app/views/investigations.js`（并列展示 `/api/investigation-sessions`），更新 `chat.html` / `investigations.html` 缓存版本 `?v=20261118a`
- [X] T048 [FR-023] 先写先验并全绿通过 `tests/contract/test_046_live_frontend_wiring.py`、`node --check`、`check_session_workbench.py --skip-browser` 与全部既有 `chat` / `routing_v2` / `cutover` 门禁
