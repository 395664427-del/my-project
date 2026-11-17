---
description: "Tasks for 045 dynamic visual harness and open visual perception primitives"
---

# Tasks: 动态视觉推理 Harness 与开放视觉感知原语（`045-dynamic-visual-harness`）

**Input**: Design documents from [`specs/045-dynamic-visual-harness/`](file:///Users/jameswang/Desktop/AIVideoPlatform/specs/045-dynamic-visual-harness/)  
**Prerequisites**: [spec.md](./spec.md)、[plan.md](./plan.md)、[research.md](./research.md)、[data-model.md](./data-model.md)、[contracts/](./contracts/)、[quickstart.md](./quickstart.md)  
**Status**: 共 **45** 项任务，当前 **45 项完成、0 项未完成**（`V32` 保持预留未占用；离线契约/单测与本地 HTTP `ReActAgent` 闭环机制验证通过，真实开放世界权重、云端大模型对照消融与独立 GT 评测尚未运行，`SC-001`～`SC-006` 保持 `[provisional]`，见 [validation.md](./validation.md)）。

**Tests**: 遵循本仓 SDD 契约与宪法 I–XII 门禁，每个用户故事与原语/Rail 实现任务均先编写契约/反例测试（先红后绿）。所有效果指标（`SC-001`～`SC-005`）在 `042` 外部锚点与 `043` 独立人工 GT 出数前保持 `[provisional]`。

## Format: `[ID] [P?] [Story] Description`

- **`[P]`**: 不同文件、无未完成前置依赖，可并行执行。
- **`[US#]`**: 对应 [`spec.md`](./spec.md) 的 User Story（Setup、Foundational、Polish 阶段不带故事标签）。
- **红线约束**：
  - 严禁新建第二套 Agent 循环、独立 Planner、第二份 `RunStore` 或平行 `EntityRegistry`/`EvidenceGraph`（Constitution X / XI / XII）。
  - 严禁提交/读取/打印任何真实密钥或运行 `git add -A`（Constitution VIII）。
  - 凡触及 [`src/panoptes/agent/agent_runtime.py`](file:///Users/jameswang/Desktop/AIVideoPlatform/src/panoptes/agent/agent_runtime.py)（含 `_make_tools`）、[`src/panoptes/agent/core.py`](file:///Users/jameswang/Desktop/AIVideoPlatform/src/panoptes/agent/core.py) 或 [`src/panoptes/agent/harness/runtime.py`](file:///Users/jameswang/Desktop/AIVideoPlatform/src/panoptes/agent/harness/runtime.py) 指纹节点的改动，提交前 MUST 先跑 `scripts/check_session_architecture.py --check --tree WORKTREE` 并显式评审同步 [`specs/043-unified-investigation-session/contracts/architecture-baseline.json`](file:///Users/jameswang/Desktop/AIVideoPlatform/specs/043-unified-investigation-session/contracts/architecture-baseline.json)。

---

## Phase 1: Setup（契约冻结、包骨架与双语词条）

**Purpose**: 建立 `045` 双翼契约校验测试、包目录骨架与中英双语提示/能力缺口词条，不改动现有生产执行流。

- [X] T001 [P] 编写 Wing A JSON Schema 正反例契约测试于 `tests/contract/test_wing_a_schemas.py`，校验 `specs/045-dynamic-visual-harness/contracts/wing-a-primitives.schema.json` 对 `ReferringTargetResult`、`AppearanceReIDResult`（强制 `candidate_only=true, identity_claim=false` 且禁止 `confirmed`）、`InteractionAttributionResult`（强制 `direction_only_no_actor` 下 `actor_candidate_ids=[]`）及 `InstanceMaskResult` 的约束（FR-001, FR-002, FR-003, FR-004, FR-005，SC-001, SC-002, SC-003）
- [X] T002 [P] 编写 Wing B JSON Schema 正反例契约测试于 `tests/contract/test_wing_b_rails_schema.py`，校验 `specs/045-dynamic-visual-harness/contracts/wing-b-rails.schema.json` 对 `VisualWorkingMemory`、`PinnedVisualCard`、`NegativeMemorySpan`、`RetractedMemoryRef`、`FoldingDeclaration`、`PlanningHintPacket`、`CompletionGateDirective`、`SubagentTaskLease`、`SkillCardInjection` 与 `RailTracePayload` 的约束（FR-007, FR-008, FR-009, FR-010, FR-011, FR-012，SC-004, SC-005）
- [X] T003 [P] 创建 `src/panoptes/agent/harness/rails/__init__.py` 与 `src/panoptes/agent/harness/context/__init__.py` 模块骨架及文档说明，声明仅在 `SessionRuntimeAdapter` / `HarnessRuntime` 唯一 `ReActAgent` 循环内挂载，不引入 `DeepAgent` 第二循环（FR-007，SC-006）
- [X] T004 [P] 在 `src/panoptes/i18n/strings.py` 与 `src/panoptes/agent/session/errors.py` 中新增 `045` Wing A 能力缺口码（`referring_expression_unavailable`、`reid_extractor_unavailable`、`interaction_attribution_unavailable`、`instance_mask_unavailable`、`mask_degenerate_invalid`）与 Wing B Rails 状态/拦截说明的中英双语词条，并通过 `scripts/check_i18n.py --check`（FR-002, FR-005, FR-014，SC-001, SC-006）

---

## Phase 2: Foundational（Provider ABI、唯一工具目录规格与架构门禁护栏）

**Purpose**: 完成所有 User Stories 共享的 Provider 抽象协议、`ToolSpec` 登记、观测投影辅助函数及 `041 TraceEvent` Rail 事件映射。

**⚠️ CRITICAL**: 所有 Wing A / Wing B 用户故事实现均依赖本阶段完成。

- [X] T005 [P] 在 `src/panoptes/agent/session/extensions.py` 与 `src/panoptes/providers/` 中扩展只读感知 Provider 协议基类与许可/签名校验钩子（覆盖开放指称、外观 ReID、实例掩码三类可选 Provider 的健康检查、`artifact_sha256` 指纹登记与超时隔离，严禁模型权重入库）（FR-001, FR-002, FR-003, FR-005, FR-013）
- [X] T006 [P] 在 `src/panoptes/agent/harness/specs.py` 的 `TOOL_SPECS` 与 `ROLE_TOOLS["assistant"]` 中登记 `refer_window`、`reid_compare`、`interact_attribute`、`segment_mask` 四项只读 `ToolSpec`（含中英双语 `description`、明确“不能做什么”的 `boundary`、`cost` 类型与非可信输入防御声明）（FR-001, FR-003, FR-004, FR-005, FR-013, FR-014）
- [X] T007 在 `src/panoptes/agent/agent_runtime.py` 的 `_perception_session_observations` 与 `_session_outcome` 中补齐 Wing A 四项原语到 `043 Observation` + `SourceFrameLocator` + `CoverageObservation(partition="indexed"|"inspected")` + `BudgetLedger` 成本项的统一转换（不启用工具前保持零行为变化），配单测于 `tests/unit/session/test_wing_a_observation_projection.py`（FR-006，SC-006）
- [X] T008 [P] 在 `src/panoptes/agent/harness/rails/__init__.py` 实现 `RailTraceEmitter` 辅助器，将 `RailTracePayload`（`task_planning_rail` / `task_completion_rail` / `subagent_rail` / `skill_use_rail` / `visual_working_memory`）经 `041 append_trace_event` 写入 `agent_run_events`，绝不新建第二套日志或状态表（FR-007, FR-008, FR-012，SC-006）
- [X] T009 运行 Foundational 阶段契约与架构门禁自检（`scripts/check_session_architecture.py --check --tree WORKTREE`、`scripts/dispatch_fingerprint.py --check`、`scripts/check_i18n.py --check`），确认新增 `ToolSpec` 与观测投影零违规（FR-006, FR-007，SC-006）

**Checkpoint**: Provider ABI、工具规格与 Trace/Observation 投影就绪；Wing A（US1–US3）与 Wing B（US4–US5）可分头推进。

---

## Phase 3: User Story 1 - 开放词汇与参考图指称定位（Priority: P1 · Wing A）🎯 MVP-A1

**Goal**: 让调查 Agent 支持自然语言短语（如“深蓝色帆布双肩包”）或同会话授权参考图 crop 的开放指称定位；无开放模型或权重缺失时诚实返回 `capability_gap (referring_expression_unavailable)`，严禁回退到 COCO-80 闭集类别替猜。

**Independent Test**: 注入正常命中、无匹配、未配置权重及跨租户参考图四类场景，断言 `refer_window` 输出符合 `ReferringTargetResult` 契约且零闭集替猜。

### Tests for User Story 1 ⚠️

- [X] T010 [P] [US1] 在 `tests/unit/session/test_refer_tool.py` 编写开放指称单元测试与反例测试：① 文本指称与参考图 crop 命中返回 `bbox_pixel_xywh` + `bbox_norm_xyxy` + `SourceFrameLocator` + `ArtifactRef` + `provider_identity`；② 模型未启用/权重缺失返回 `status="capability_gap"` 且 `code="referring_expression_unavailable"`；③ 反例断言任何情况下不调用 `CLOSED_CLASSES`（COCO-80）近似类别顶替；④ 跨租户/跨用户 `reference_crop.source_id` 同形拒绝 `video_not_found`（FR-001, FR-002, FR-006, FR-014，SC-001）

### Implementation for User Story 1

- [X] T011 [P] [US1] 实现开放词汇与参考图指称 Provider 适配器于 `src/panoptes/providers/open_referring.py`（支持可选 GroundingDINO / Florence-2 / 外部受控 sidecar 及未配置态 `capability_gap` fail-closed 护栏，记录 `weight_version` 与 `artifact_sha256`）（FR-001, FR-002，SC-001）
- [X] T012 [US1] 实现 `refer_window`（含 `refer_object` 别名兼容）工具逻辑于 `src/panoptes/agent/tools/refer.py`，强制校验 `tenant_id + user_id` 视频与参考图同源权限、帧采样 `SourceFrameLocator` 绑定与落盘 `ArtifactRef`（depends on T010, T011）（FR-001, FR-002, FR-006，SC-001）
- [X] T013 [US1] 在 `src/panoptes/agent/agent_runtime.py` 的 `_make_tools` 与 `session_tool_descriptors` 中接入 `refer_window`，并在缺口返回时附上 `inspect_video_window(zoom/dense_frames)` 替代建议（对齐 Constitution IX）（depends on T007, T012）（FR-001, FR-002, FR-006, FR-014）
- [X] T014 [US1] 运行 `tests/unit/session/test_refer_tool.py` 与 `scripts/check_session_architecture.py --check --tree WORKTREE`，显式评审并同步 `specs/043-unified-investigation-session/contracts/architecture-baseline.json` 中因挂载 `refer_window` 变更的指纹（FR-001, FR-002，SC-001, SC-006）

**Checkpoint**: User Story 1 可独立运行与验收，开放指称零误降级率（SC-001 机制门）通过。

---

## Phase 4: User Story 2 - 外观 ReID 候选与跨时间窗/跨视角实体关联（Priority: P1 · Wing A）🎯 MVP-A2

**Goal**: 支持跨时间窗（遮挡/离开重入/倒追）与授权跨源的外观特征提取和余弦比对，联动 `CameraTopology` 时空可达性产出有序 `ReIDCandidatePair`，冲突标 `ambiguous` 并保留双方，永远维持 `candidate_only=true` / `identity_claim=false`（禁止 `confirmed`）。

**Independent Test**: 构造遮挡重入正样本与相似外观双人冲突夹具，验证 `reid_compare` 保留竞争对、拒绝 `confirmed`、跨源必走 `CameraTopology`。

### Tests for User Story 2 ⚠️

- [X] T015 [P] [US2] 在 `tests/unit/session/test_reid_tool.py` 编写外观 ReID 单元与反例测试：① 跨窗同一目标 tracklet 裁剪返回 `cosine_similarity`、`feature_space`、`temporal_reachability` 与 `candidate_state="candidate"`；② Top-1/Top-2 余弦差低于 `disambiguation_margin` 或时空不可达时标 `ambiguous`/`rejected` 且填充 `competing_pair_ids`；③ 反例断言输出永不含 `confirmed` 且不静默合并 `EntityGraph` ID；④ 跨租户源 ID 拒绝访问（FR-003, FR-006, FR-014，SC-002）

### Implementation for User Story 2

- [X] T016 [P] [US2] 实现外观 ReID 特征提取 Provider 适配器于 `src/panoptes/providers/open_reid.py`（支持复用 `embeddinggemma-2` 视觉表征或可选专用行人/物体 ReID ONNX/sidecar，显式输出 `feature_space_version`、`embedding_dim` 与 `calibrated=False` 余弦口径声明；缺模型返回 `reid_extractor_unavailable`）（FR-003, FR-014，SC-002）
- [X] T017 [US2] 实现 `reid_extract` / `reid_compare` 工具于 `src/panoptes/agent/tools/reid.py`，复用 `src/panoptes/perception/mot.py` tracklet 裁片与 `src/panoptes/agent/loop/camera_topology.py` 时空门控，产出 `AppearanceReIDResult` 并记录 `skipped_items`（depends on T015, T016）（FR-003, FR-006，SC-002）
- [X] T018 [US2] 在 `src/panoptes/agent/agent_runtime.py` 中注册 `reid_compare` 并将其候选关联投影至 `WorkingSet.entity_graph`（保持 `candidate` / `suspected` 状态，供后续 `verifier` 复核）（depends on T007, T017）（FR-003, FR-006）
- [X] T019 [US2] 运行 `tests/unit/session/test_reid_tool.py` 与架构门禁检查，显式评审同步 `specs/043-unified-investigation-session/contracts/architecture-baseline.json`（FR-003，SC-002, SC-006）

**Checkpoint**: User Story 2 可独立验收，跨窗/跨源 ReID 候选关联与冲突保留（SC-002 机制门）通过。

---

## Phase 5: User Story 3 - 行为者—客体交互归因与轻量实例/接触掩码（Priority: P2 · Wing A）

**Goal**: 提供行为者—客体（持握/拿取/放下/交接/共动）交互归因原语 `interact_attribute`（多人重遮挡无法分辨时必须返回 `direction_only_no_actor` 且 `actor_candidate_ids=[]`）以及轻量实例/接触掩码原语 `segment_mask`（GrabCut + 可选 SAM2 sidecar，退化率 `> 0.50` 标 `invalid`，对齐 `gap_scan.v1`）。

**Independent Test**: 分别用清晰持握/交接夹具、多人重遮挡夹具和退化掩码夹具验证 `interact_attribute` 与 `segment_mask` 的契约与安全拒答边界。

### Tests for User Story 3 ⚠️

- [X] T020 [P] [US3] 在 `tests/unit/session/test_interaction_tool.py` 编写交互归因单测与反例测试：① 清晰拿取/交接窗口输出 `attributed_candidate`、支撑帧 `pair_gap_px` 与 `SourceFrameLocator`；② 多人遮挡/交错不可分辨时输出 `status="direction_only_no_actor"` 且所有候选 `actor_candidate_ids == []`（零强行点名）；③ 客体或人员轨迹缺失时返回 `association_undeterminable`（FR-004, FR-006, FR-014，SC-003）
- [X] T021 [P] [US3] 在 `tests/unit/session/test_segment_mask_tool.py` 编写轻量掩码单测与反例测试：① `grabcut.v1` 及模拟 `sam2.sidecar` 正常产出 `mask_artifact_ref`、`polygon_norm`、`area_ratio` 与中英双语 `limitations`（“2D 像素掩码 ≠ 物理接触”）；② `degenerate_ratio > 0.50`（对齐 `contact.MAX_DEGENERATE_RATIO`）时强制 `validity="invalid"` 且附 `invalid_reason_code`（FR-005, FR-006, FR-014）

### Implementation for User Story 3

- [X] T022 [P] [US3] 实现 `interact_attribute` 工具于 `src/panoptes/agent/tools/interaction.py`，复用 `src/panoptes/agent/tools/track.py` 的 `aligned_track_pair_boxes` 与时空共动/分离包络计算，严格执行遮挡下 `direction_only_no_actor` 空行为者列表约束（depends on T020）（FR-004, FR-006，SC-003）
- [X] T023 [P] [US3] 实现掩码 Provider 适配器 `src/panoptes/providers/open_mask.py` 与 `segment_mask` 工具 `src/panoptes/agent/tools/mask.py`，复用 `src/panoptes/perception/contact.py` 的 `segment_track`（GrabCut）并支持可选 SAM2 sidecar，落盘 `ArtifactRef` 并供 `measure_gap_window` / `PixelReviewReader` 消费（depends on T021）（FR-005, FR-006）
- [X] T024 [US3] 在 `src/panoptes/agent/agent_runtime.py` 中注册 `interact_attribute` 与 `segment_mask`，打通 `Observation` / `CoverageObservation` 投影（depends on T007, T022, T023）（FR-004, FR-005, FR-006）
- [X] T025 [US3] 运行 `tests/unit/session/test_interaction_tool.py`、`tests/unit/session/test_segment_mask_tool.py` 与架构门禁检查，显式评审同步 `specs/043-unified-investigation-session/contracts/architecture-baseline.json`（FR-004, FR-005，SC-003, SC-006）

**Checkpoint**: Wing A 四大开放视觉感知原语全部就位并通过契约/反例门禁。

---

## Phase 6: User Story 5 - `ContextEngine` 与可控 Visual Working Memory（Priority: P1 · Wing B）🎯 MVP-B1

**Goal**: 在 `openjiuwen.core.context_engine` 上实现 `VisualWorkingMemoryProcessor`，与 `WorkingSet` 单一真相源双向绑定：钉扎高证据帧 `ArtifactRef`/`SourceFrameLocator` 与 `CoverageCube` 强否定区间（折叠豁免），在超预算时生成 `FoldingDeclaration`，并在每轮 `BEFORE_MODEL_CALL` / `on_get_context_window` 即时驱逐已被撤回（`retracted`/`superseded`/`falsified`）的 Claim 与假说。

**Why before US4**: `TaskPlanningRail` 与 `TaskCompletionRail` 在多步长程调查中依赖 `VisualWorkingMemory` 提供不爆窗、不残留撤回先验的上下文窗口。

**Independent Test**: 构造 15 步长程调查 + 中途 Claim 撤回测试，验证折叠后 Token 受控、`SourceFrameLocator`/`ArtifactRef` 100% 可解析、强否定区间不丢失、撤回 Claim 下一轮零残留。

### Tests for User Story 5 ⚠️

- [X] T026 [P] [US5] 在 `tests/unit/session/test_visual_working_memory.py` 编写视觉工作记忆单元与反例测试：① 15+ 步观测触发折叠后输出合法 `FoldingDeclaration`，`pinned_evidence` 的 `ArtifactRef`/`SourceFrameLocator` 100% 保留；② `pinned_negative_spans`（强否定已看区间）在折叠中豁免不被丢弃；③ 当 `WorkingSet.invalidations` 或 `EvidenceGraph` 将某 `claim_id`/`hypothesis_id` 标为 `retracted`/`superseded`/`falsified` 时，`on_get_context_window` 立即将其从活跃上下文剔除且写入 `retracted_items`（FR-012, FR-014，SC-005）

### Implementation for User Story 5

- [X] T027 [US5] 在 `src/panoptes/agent/harness/context/visual_working_memory.py` 实现 `VisualWorkingMemory` 数据投影与 `VisualWorkingMemoryProcessor`（继承 `openjiuwen.core.context_engine.processor.base.ContextProcessor`），实现与 `WorkingSet`（`EntityGraph` / `CoverageCube` / `invalidations` / `compression`）的同步对账、四级折叠保留策略与 `RailTraceEmitter` 记录（depends on T002, T008, T026）（FR-012，SC-005）
- [X] T028 [US5] 在 `src/panoptes/agent/harness/runtime.py` 与 `src/panoptes/agent/session/runtime.py` 中支持为 `ReActAgent` 注册 `VisualWorkingMemoryProcessor`，确保每次模型调用前与 `WorkingSet.revision` 对账（depends on T027）（FR-007, FR-012，SC-005, SC-006）
- [X] T029 [US5] 编写跨轮撤回与长程折叠集成测试于 `tests/integration/test_visual_working_memory_long_horizon.py`，验证 ≥15 步调查中上下文预算收敛、强否定记忆阻止重复扫描、撤回 Claim 零残留（depends on T028）（FR-012，SC-005）
- [X] T030 [US5] 运行 `tests/unit/session/test_visual_working_memory.py`、`tests/integration/test_visual_working_memory_long_horizon.py` 与架构门禁检查，按需评审同步 `specs/043-unified-investigation-session/contracts/architecture-baseline.json`（FR-012，SC-005, SC-006）

**Checkpoint**: User Story 5 可独立验收，长程视觉工作记忆与撤回即清理机制（SC-005 机制门）通过。

---

## Phase 7: User Story 4 - `openjiuwen` 动态工作流 Rails（自适应重规划、早停拦截、子代理与技能注入）（Priority: P1 · Wing B）🎯 MVP-B2

**Goal**: 在唯一 `SessionRuntimeAdapter` / `HarnessRuntime` `ReActAgent` 循环内挂载四大 `AgentRail`：
1. `TaskPlanningRail`：基于最新 `WorkingSet` 观测与覆盖缺口注入 `PlanningHintPacket`（支持倒序跳窗、假说裂变、死路 `ascend` 回粗，零预设固定工具序列）；
2. `TaskCompletionRail`：在 `AFTER_MODEL_CALL`（`not ai_message.tool_calls`）联动 `StopPolicy` 与四层复核预检，对未闭合必答问题/未核验 Claim 通过 `ctx.push_steering(...)` 退回继续取证，连续无进展或预算耗尽则放行由 `StopPolicy` 诚实降级 `partial`/`unknown`；
3. `SubagentRail`：复用 `MultiSourceCoordinator` 与父 `BudgetLedger` 派生受 `tenant_id + user_id + authorized_source_ids` 约束的轻量隔离视觉子调查，产物仅经 `merge_source_graph` 以非确认态回流；
4. `SkillUseRail`：复用 `agent/skills.py` 与 `knowledge/packs.py` 动态挂载声明式领域技能卡，零行业硬编码分支，强制外部文本不可信隔离。

**Independent Test**: 构造“丢包后正序转倒序追踪”、“死路回粗 `ascend`”、“未复核早停被 `push_steering` 拦回”及“子代理预算/权限隔离”四组测试，验证全程在单一 `ReActAgent` 内完成且 100% 写入 `041 TraceEvent`。

### Tests for User Story 4 ⚠️

- [X] T031 [P] [US4] 在 `tests/unit/session/test_harness_rails.py` 编写 `TaskPlanningRail`、`TaskCompletionRail` 与 `SkillUseRail` 单元及反例测试：① `TaskPlanningRail` 根据中间观测变化生成 `PlanningHintPacket`（倒序窗口/假说更新建议）且不含固定工具调用剧本；② `TaskCompletionRail` 在必答问题未闭合且预算充足时调用 `ctx.push_steering(...)` 阻止早停，在连续 2 轮无进展（`NoProgressSignal`）或预算耗尽时不死循环；③ `SkillUseRail` 仅暴露已注册工具并附 `untrusted_source_notice`，拒绝含 `_IMPLEMENTATION_KEYS` 的非法技能包（FR-007, FR-008, FR-009, FR-011, FR-013, FR-014，SC-004, SC-006）
- [X] T032 [P] [US4] 在 `tests/integration/test_subagent_rail_isolation.py` 编写 `SubagentRail` 隔离与回流集成测试：① 子代理强制继承 `tenant_id + user_id` 与父 `authorized_source_ids` 子集，越权源请求同形 404 / `scope_denied`；② 子代理共享父 `BudgetLedger` 剩余配额，超时保留已完成 `Observation` 与 `failed` 覆盖；③ 子代理 Claim 经 `merge_source_graph` 回流后恒为 `suspected` / `body_eligible=False` 且保留冲突（FR-010, FR-013，SC-004, SC-006）

### Implementation for User Story 4

- [X] T033 [P] [US4] 实现 `TaskPlanningRail`（继承 `openjiuwen.core.single_agent.rail.base.AgentRail`）于 `src/panoptes/agent/harness/rails/planning_rail.py`，在 `BEFORE_MODEL_CALL` / `AFTER_TOOL_CALL` 计算 `PlanningHintPacket` 并经 `RailTraceEmitter` 记录，严禁预排固定工具顺序（depends on T008, T031）（FR-007, FR-008，SC-004, SC-006）
- [X] T034 [P] [US4] 实现 `TaskCompletionRail` 于 `src/panoptes/agent/harness/rails/completion_rail.py`，在 `AFTER_MODEL_CALL` 检测 `not ai_message.tool_calls` 时评估 `StopPolicy` / 复核状态与 `BudgetLedger` / `NoProgressSignal`，必要时构造双语 `CompletionGateDirective` 调用 `ctx.push_steering(...)`（depends on T008, T031）（FR-007, FR-009, FR-014，SC-004）
- [X] T035 [P] [US4] 实现 `SubagentRail` 于 `src/panoptes/agent/harness/rails/subagent_rail.py`，对接 `src/panoptes/agent/session/multisource.py`（`MultiSourceCoordinator`）与 `EvidenceGraph.merge_source_graph` 执行受控子调查租约 `SubagentTaskLease`（depends on T008, T032）（FR-007, FR-010，SC-004）
- [X] T036 [P] [US4] 实现 `SkillUseRail` 于 `src/panoptes/agent/harness/rails/skill_rail.py`，对接 `src/panoptes/agent/skills.py` 与 `src/panoptes/knowledge/packs.py` 按当前任务语义挂载 `SkillCardInjection` 并注入非可信外部输入边界声明（depends on T008, T031）（FR-007, FR-011, FR-013, FR-014）
- [X] T037 [US4] 在 `src/panoptes/agent/harness/runtime.py`（`HarnessRequest` / `HarnessRuntime._build_agent`）与 `src/panoptes/agent/session/runtime.py`（`SessionRuntimeAdapter`）中装配四大 Rails 及三臂消融开关（`baseline_no_rails` / `wing_b_rails_only` / `wing_ab_full`）（depends on T028, T033, T034, T035, T036）（FR-007, FR-008, FR-009, FR-010, FR-011, FR-015）
- [X] T038 [US4] 编写非线性动态工作流端到端集成测试于 `tests/integration/test_dynamic_workflow_backtrack.py`，覆盖“正序发现目标消失 → `TaskPlanningRail` 触发倒序追查 → Wing A 指称/ReID/交互归因取证 → `TaskCompletionRail` 拦截未复核早停 → 四层复核通过收束”完整链路（depends on T013, T018, T024, T037）（FR-001~FR-012，SC-001~SC-006）
- [X] T039 [US4] 运行 `tests/unit/session/test_harness_rails.py`、`tests/integration/test_subagent_rail_isolation.py`、`tests/integration/test_dynamic_workflow_backtrack.py` 与 `scripts/check_session_architecture.py --check --tree WORKTREE`，显式评审并更新 `specs/043-unified-investigation-session/contracts/architecture-baseline.json`（FR-007~FR-011，SC-004, SC-006）

**Checkpoint**: Wing B 四大动态工作流 Rails 与 Wing A 原语在唯一 `SessionRuntimeAdapter` 循环内完整闭环。

---

## Phase 8: Polish, Three-Arm Ablation Harness & Governance Gates（跨切面消融评测与全门禁收口）

**Purpose**: 接入 `042` Benchmark Runner 三臂消融评测骨架，完成全量安全/双语/架构门禁与文档注册表对账。

- [X] T040 [P] 在 `tests/integration/test_045_ablation_harness.py` 与 `src/panoptes/eval/benchmark/` 适配层实现三臂消融对照执行器（`baseline_no_rails` vs `wing_b_rails_only` vs `wing_ab_full`），输出工具调用效率、无效帧扫描数、记忆折叠指针保持率、开放指称零误降级率与 `harness_audit` 报告，严格保持无外部 GT 时 `SC-001`～`SC-005` 为 `[provisional]`（FR-015，SC-001~SC-005）
- [X] T041 [P] 编写跨租户/跨用户与非可信输入红队反例测试于 `tests/unit/session/test_045_security_boundaries.py`（覆盖跨租户 `reference_crop`、跨租户 `reid_compare`、越权 `SubagentTaskLease`、恶意 `SKILL.md` 企图篡改工具白名单或泄露密钥四类攻击面）（FR-006, FR-010, FR-013，SC-006）
- [X] T042 评估阶段二长视频实测是否触发 `data-model.md §3` 的 `V32` 迁移条款：若无需新增 SQLite/PG 索引表则在 `specs/045-dynamic-visual-harness/validation.md` 正式记录“`V32` 保持预留未占用”；若确需启用则按 `(tenant_id, user_id, investigation_id)` 只增可逆原则实现并登记（FR-006, FR-012）
- [X] T043 运行全量静态、契约、单元与集成门禁：`ruff check src tests`、`./scripts/check-secrets.sh`、`scripts/check_i18n.py --check`、`scripts/dispatch_fingerprint.py --check`、`scripts/check_session_architecture.py --check --tree WORKTREE`、`pytest tests/unit tests/contract tests/integration -q`（FR-014, FR-015，SC-006）
- [X] T044 编写 `specs/045-dynamic-visual-harness/validation.md` 实测与消融验证报告（如实区分离线确定性机制验证、三臂消融对照与待 `042`/`043` 独立 GT 解锁的 `[provisional]` 指标）（FR-015，SC-001~SC-006）
- [X] T045 同步更新 `specs/_registry/README.md`、`AGENTS.md` 与 `docs/architecture.md` 中 `045-dynamic-visual-harness` 的任务计数与实现状态（SC-006）

---

## Requirements & Success Criteria Traceability Matrix

| Requirement / SC | 覆盖任务 ID | 验证测试文件 / 门禁 |
|---|---|---|
| **FR-001** (开放词汇与参考图指称原语) | T001, T005, T006, T010, T011, T012, T013, T014 | `tests/contract/test_wing_a_schemas.py`, `tests/unit/session/test_refer_tool.py` |
| **FR-002** (指称缺口 `capability_gap`，严禁退回 COCO-80) | T001, T004, T005, T010, T011, T012, T013, T014 | `tests/unit/session/test_refer_tool.py` |
| **FR-003** (外观 ReID 提取与跨窗/跨源候选，严禁 `confirmed`) | T001, T005, T006, T015, T016, T017, T018, T019 | `tests/contract/test_wing_a_schemas.py`, `tests/unit/session/test_reid_tool.py` |
| **FR-004** (交互归因与重遮挡 `direction_only_no_actor`) | T001, T006, T020, T022, T024, T025 | `tests/contract/test_wing_a_schemas.py`, `tests/unit/session/test_interaction_tool.py` |
| **FR-005** (轻量实例/接触掩码与退化失效门禁) | T001, T004, T005, T006, T021, T023, T024, T025 | `tests/unit/session/test_segment_mask_tool.py` |
| **FR-006** (`Observation` + `CoverageObservation` + `041 TraceEvent` + 租户隔离) | T007, T009, T012, T017, T022, T023, T041, T042 | `tests/unit/session/test_wing_a_observation_projection.py`, `tests/unit/session/test_045_security_boundaries.py` |
| **FR-007** (Rails 运行于唯一 `SessionRuntimeAdapter` `ReActAgent` 环内) | T002, T003, T008, T009, T028, T033~T037, T039 | `scripts/check_session_architecture.py --check --tree WORKTREE` |
| **FR-008** (`TaskPlanningRail` 动态更新 `QuestionGraph`/`HypothesisSet`，零固定剧本) | T002, T008, T031, T033, T037, T038, T039 | `tests/unit/session/test_harness_rails.py`, `tests/integration/test_dynamic_workflow_backtrack.py` |
| **FR-009** (`TaskCompletionRail` + `StopPolicy` + `push_steering` 早停拦截) | T002, T031, T034, T037, T038, T039 | `tests/unit/session/test_harness_rails.py`, `tests/integration/test_dynamic_workflow_backtrack.py` |
| **FR-010** (`SubagentRail` 租户/预算切分与 `merge_source_graph` 非确认回流) | T002, T032, T035, T037, T039, T041 | `tests/integration/test_subagent_rail_isolation.py` |
| **FR-011** (`SkillUseRail` 声明式技能装配，零领域硬编码分支) | T002, T031, T036, T037, T039 | `tests/unit/session/test_harness_rails.py` |
| **FR-012** (`ContextEngine` `VisualWorkingMemory` 折叠保指针与撤回即剔除) | T002, T008, T026, T027, T028, T029, T030, T042 | `tests/unit/session/test_visual_working_memory.py`, `tests/integration/test_visual_working_memory_long_horizon.py` |
| **FR-013** (凭证纪律与非可信外部输入防御) | T005, T006, T031, T032, T036, T041 | `tests/unit/session/test_045_security_boundaries.py`, `./scripts/check-secrets.sh` |
| **FR-014** (`zh`/`en` 双语完备) | T004, T006, T010, T015, T020, T021, T026, T031, T034, T036, T043 | `scripts/check_i18n.py --check` |
| **FR-015** (`042` 外部锚点 + `043` 独立 GT + 三臂消融评测) | T037, T040, T043, T044 | `tests/integration/test_045_ablation_harness.py` |
| **SC-001** `[provisional]` (开放指称零误降级率 = 100%) | T001, T004, T010~T014, T038, T040, T044 | `tests/unit/session/test_refer_tool.py`, `tests/integration/test_045_ablation_harness.py` |
| **SC-002** `[provisional]` (ReID 诚实关联与冲突保留) | T001, T015~T019, T038, T040, T044 | `tests/unit/session/test_reid_tool.py`, `tests/integration/test_045_ablation_harness.py` |
| **SC-003** `[provisional]` (交互归因重遮挡安全拒答 100%) | T001, T020, T022, T025, T038, T040, T044 | `tests/unit/session/test_interaction_tool.py` |
| **SC-004** `[provisional]` (动态重规划自适应性与 Trace 零漂移) | T002, T031~T039, T040, T044 | `tests/integration/test_dynamic_workflow_backtrack.py` |
| **SC-005** `[provisional]` (长程视觉工作记忆稳定性与撤回零残留) | T002, T026~T030, T040, T044 | `tests/integration/test_visual_working_memory_long_horizon.py` |
| **SC-006** (架构、指纹、双语与跨租户安全门禁 100% 零回归) | T003, T004, T007~T009, T014, T019, T025, T030, T039, T041, T043, T045 | `scripts/check_session_architecture.py`, `scripts/dispatch_fingerprint.py`, `scripts/check_i18n.py` |

---

## Dependencies & Execution Order

### 1. Phase Dependencies

- **Phase 1 (Setup, `T001`–`T004`)**: 无前置依赖，4 项 `[P]` 任务可立即并行启动。
- **Phase 2 (Foundational, `T005`–`T009`)**: 依赖 Phase 1 完成；阻塞所有 Wing A / Wing B 用户故事实现。
- **Wing A 用户故事 (`Phase 3 US1`、`Phase 4 US2`、`Phase 5 US3`)**:
  - 均只依赖 Phase 2 完成；
  - `US1`（开放指称）、`US2`（外观 ReID）、`US3`（交互归因与掩码）的 Provider 与工具模块彼此独立，可并行开发；仅在挂载 `src/panoptes/agent/agent_runtime.py`（`T013`、`T018`、`T024`）与更新 `architecture-baseline.json`（`T014`、`T019`、`T025`）时串行合入。
- **Wing B 用户故事 (`Phase 6 US5` → `Phase 7 US4`)**:
  - `Phase 6 (US5 VisualWorkingMemory)` 仅依赖 Phase 2，可与 Wing A (`Phase 3–5`) 完全并行开发；
  - `Phase 7 (US4 Dynamic Workflow Rails)` 的 `T031`–`T036` 可与 `Phase 6` 并行编写各 Rail 独立模块，而在 `T037`（统一装配到 `HarnessRuntime` / `SessionRuntimeAdapter`）与 `T038`（跨翼非线性倒追端到端集成测试）汇合。
- **Phase 8 (Polish & Three-Arm Ablation, `T040`–`T045`)**: 依赖 Phase 3–7 完成。

### 2. Recommended MVP Delivery Sequence（双翼增量交付路径）

1. **Increment 1（地基 + 视觉工作记忆 MVP）**：`Phase 1` → `Phase 2` → `Phase 6 (US5)` —— 先解决长程 ReAct 爆窗口、丢证据指针与撤回结论残留问题。
2. **Increment 2（动态控制流 Rails MVP）**：`Phase 7 (US4: T031–T037)` —— 在单一 `ReActAgent` 循环内打通 `TaskPlanningRail`、`TaskCompletionRail`（`push_steering` 早停拦截）、`SubagentRail` 与 `SkillUseRail`（此时即可跑通 `wing_b_rails_only` 消融臂）。
3. **Increment 3（开放感知原语 P1 MVP）**：`Phase 3 (US1: refer_window)` + `Phase 4 (US2: reid_compare)` —— 解锁无固定类别指称定位与跨中断/跨窗外观关联。
4. **Increment 4（交互归因、掩码与全翼消融闭环）**：`Phase 5 (US3: interact_attribute + segment_mask)` + `T038`–`T039` + `Phase 8 (T040–T045)` —— 打通 `wing_ab_full` 全翼动态勘查闭环与三臂消融评测。
