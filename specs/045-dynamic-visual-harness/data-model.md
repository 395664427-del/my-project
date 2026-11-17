# Data Model: 动态视觉推理 Harness 与开放视觉感知原语（`045-dynamic-visual-harness`）

**Date**: 2026-11-17  
**Branch**: `045-dynamic-visual-harness`  
**Upstream Specs**: [spec.md](file:///Users/jameswang/Desktop/AIVideoPlatform/specs/045-dynamic-visual-harness/spec.md)、[research.md](file:///Users/jameswang/Desktop/AIVideoPlatform/specs/045-dynamic-visual-harness/research.md)、[043 data-model](file:///Users/jameswang/Desktop/AIVideoPlatform/specs/043-unified-investigation-session/data-model.md)

> **单一真相原则（Constitution XI / XII）**：本特征**不新增**第二份 `RunStore`、第二份 `EvidenceGraph` 或独立数据库写主路径。Wing A 的四项原语产出统一映射为 `043 Observation`（带 `SourceFrameLocator`、`ArtifactRef`、`CoverageObservation` 与 `041 TraceEvent`）；Wing B 的 Rails 与 `VisualWorkingMemory` 作为 `WorkingSet` + `EvidenceGraph` 的确定性视图与 `openjiuwen.core.context_engine` 运行态存在。预留迁移槽位 **`V32`** 仅在阶段二证实需索引化检索指针时按租户/用户双键启用。

---

## 1. Wing A · 开放视觉感知原语模型（只读感知 / 候选取证）

### 1.1 `ReferringTargetResult`（开放词汇 / 参考图指称结果 · FR-001 / FR-002）
产出写入 `Observation`（`observation_type="detection"`，`semantic_status="not_applicable"`），载荷字段：
- `capability_id`: `"refer_window"`（或工具别名 `"refer_object"`）
- `query_mode`: `"text_phrase" | "reference_crop"`
- `text_query`: `str | null`（规范化非空短语）
- `reference_crop`: `{source_id, frame_t_s, source_frame, bbox_xywh, artifact_ref} | null`（强校验与当前 `tenant_id + user_id + conversation_id` 同源）
- `provider_identity`: `{provider_id, model_name, weight_version, artifact_sha256, open_vocabulary: true}`
- `status`: `"matched" | "no_confident_match" | "capability_gap"`
- `capability_gap`: `{code, zh, en} | null`（缺失开放指称模型/权重时恒为 `"referring_expression_unavailable"`；**严禁**写入闭集 COCO-80 类别作近似替身）
- `candidates`: `list[ReferringCandidate]`（可空）
  - `candidate_id`: `str` (`refc_*`)
  - `t_s`: `float >= 0`
  - `source_frame`: `SourceFrameLocator`（与 `ArtifactRef` 一一对齐）
  - `bbox_pixel_xywh`: `[x, y, w, h]` (`w > 0, h > 0`)
  - `bbox_norm_xyxy`: `[x1, y1, x2, y2]` (`0 <= x1 < x2 <= 1, 0 <= y1 < y2 <= 1`)
  - `confidence`: `float` (`0.0 <= c <= 1.0`, `calibrated: bool`)
  - `matched_phrase`: `str`

### 1.2 `AppearanceReIDResult`（外观 ReID 提取与跨窗/跨源候选 · FR-003）
产出写入 `Observation`（`observation_type="tracking"` 或 `"detection"`，`semantic_status="not_applicable"`），严格保持 `candidate_only = true`、`identity_claim = false`：
- `capability_id`: `"reid_compare"`（含特征提取子步 `"reid_extract"`）
- `feature_space`: `{model_id, feature_space_version, embedding_dim, metric: "cosine", calibrated: bool}`
- `min_similarity_threshold`: `float`（继承 [`DEFAULT_MIN_SIMILARITY`](file:///Users/jameswang/Desktop/AIVideoPlatform/src/panoptes/agent/loop/camera_topology.py#L33) 或显式口径说明：余弦 ≠ 概率）
- `disambiguation_margin`: `float >= 0`（Top-1 与 Top-2 相似度差小于该阈值则标 `ambiguous`）
- `status`: `"ok" | "capability_gap"`
- `pairs`: `list[ReIDCandidatePair]`
  - `pair_id`: `str` (`reidp_*`)
  - `probe`: `{source_id, tracklet_id, t_s, crop_artifact_ref, source_frame}`
  - `gallery`: `{source_id, tracklet_id, t_s, crop_artifact_ref, source_frame}`
  - `cosine_similarity`: `float` (`-1.0 <= sim <= 1.0`)
  - `temporal_reachability`: `{verdict: "possible" | "rejected" | "unknown", offset_source, trace}`（跨源必走 [`CameraTopology`](file:///Users/jameswang/Desktop/AIVideoPlatform/src/panoptes/agent/loop/camera_topology.py#L10)）
  - `candidate_state`: `"candidate" | "ambiguous" | "rejected"`（**禁止**出现 `"confirmed"`）
  - `competing_pair_ids`: `list[str]`（冲突双方显式保留，不隐式丢弃或合并 ID）
- `skipped_items`: `list[{target_ref, reason_code}]`（缺向量/特征空间版本不匹配显式记入跳过原因）

### 1.3 `InteractionAttributionResult`（行为者—客体交互归因 · FR-004）
产出写入 `Observation`（`observation_type="tool_output"`，`semantic_status="not_applicable"`）：
- `capability_id`: `"interact_attribute"`
- `object_ref`: `{target_kind: "tracklet" | "referring_candidate", target_id, source_id, window}`
- `candidate_actor_ids`: `list[str]`（当场景可见人物轨迹）
- `status`: `"attributed_candidate" | "direction_only_no_actor" | "association_undeterminable" | "capability_gap"`
- `candidates`: `list[InteractionCandidate]`
  - `interaction_id`: `str` (`intc_*`)
  - `relation_state`: `"carrying" | "handover" | "picking_up" | "putting_down" | "co_moving" | "undeterminable"`
  - `direction`: `"acquired" | "released" | "transferred" | "unknown" | null`
  - `actor_candidate_ids`: `list[str]`（重遮挡/多人交错且 `status == "direction_only_no_actor"` 时 **MUST 为空 `[]`**）
  - `competing_actor_ids`: `list[str]`
  - `window`: `{t_start, t_end, timebase_id, timebase_version}`
  - `support_frames`: `list[{t_s, source_frame, actor_bbox_xywh, object_bbox_xywh, pair_gap_px}]`
  - `confidence`: `{score: float, calibrated: bool, reason_code}`

### 1.4 `InstanceMaskResult`（轻量实例/接触掩码 · FR-005）
产出写入 `Observation`（`observation_type="tool_output"`，`semantic_status="not_applicable"`），同时作为可选上游几何传入 `measure_gap_window` / `gap_scan.v1`：
- `capability_id`: `"segment_mask"`
- `backend`: `"grabcut.v1" | "sam2.sidecar" | string`
- `frames`: `list[FrameMaskEntry]`
  - `t_s`: `float >= 0`
  - `source_frame`: `SourceFrameLocator`
  - `target_id`: `str`
  - `prompt`: `{kind: "bbox_xywh" | "point_xy" | "referring_candidate", value}`
  - `mask_artifact_ref`: `ArtifactRef`（`kind="mask_png"` 或紧凑多边形/RLE JSON 产物哈希）
  - `polygon_norm`: `list[list[list[float]]] | null`
  - `area_ratio`: `float` (`0.0 <= a <= 1.0`)
  - `degenerate`: `bool`
- `degenerate_ratio`: `float`（与 [`contact.MAX_DEGENERATE_RATIO`](file:///Users/jameswang/Desktop/AIVideoPlatform/src/panoptes/perception/contact.py#L29) `0.50` 口径一致）
- `validity`: `"valid" | "invalid" | "unknown"`（退化率超限或侧车失败时标 `invalid` + `invalid_reason_code`）
- `limitations`: `list[LocalizedText]`（中英双语边界声明，例如“2D 像素掩码不等价于物理碰撞接触”）

---

## 2. Wing B · Rails 状态投影与 `VisualWorkingMemory` 模型

### 2.1 `VisualWorkingMemory`（托管于 `openjiuwen.core.context_engine` + 绑定 `WorkingSet` · FR-012）
在单次会话（跨轮次接续时序列化写入 `ContextProcessor.save_state` / 投影至 `WorkingSet` 既有引用）维护四组严格同步的数据槽，全部携带出处指针：
- `memory_schema_version`: `"045.visual-working-memory@1"`
- `investigation_id`: `str` (`inv_*`)
- `working_set_revision`: `int >= 0`（随每次 `BEFORE_MODEL_CALL` 与权威 `WorkingSet.revision` 对账）
- `pinned_evidence`: `list[PinnedVisualCard]`
  - 必填键：`observation_id`, `coverage_id | null`, `source_id`, `window`, `artifact_ref (ArtifactRef)`, `source_frame (SourceFrameLocator)`, `roi (ROI)`, `summary_zh`, `summary_en`, `pinned_reason` (`"high_evidence" | "active_hypothesis" | "boundary_anchor" | "user_referenced"`), `pinned_at_revision`
- `entity_cards`: `list[WorkingEntityCard]`
  - 直接投影自 `WorkingSet.entity_graph.entities` + `tracklets` + `reid_candidates`：携带 `entity_id`, `label_zh/en`, `appearance_tags`, `latest_window`, `tracklet_refs`, `evidence_ids`, `identity_state` (`"candidate" | "ambiguous" | "suspected" | "confirmed"`)
- `pinned_negative_spans`: `list[NegativeMemorySpan]`
  - **折叠强豁免区**：直接投影自 `WorkingSet.coverage_cube.negative_assessments` 与强覆盖分区（`partition == "inspected"` 且 `semantic_status == "succeeded"` 且 `not legacy_unverified`），含 `question_id`, `source_id`, `window`, `roi`, `coverage_id`, `max_gap_s`, `negative_ready`
- `retracted_items`: `list[RetractedMemoryRef]`
  - 直接读取 `WorkingSet.invalidations` 与 `EvidenceGraph` 中被 `supersedes` / `falsified` 的 ID 集合（`claim_id`, `hypothesis_id`, `superseded_by_id`, `reason_code`）。`BEFORE_MODEL_CALL` 与 `ContextProcessor.on_get_context_window` 强制从 `pinned_evidence` / 上下文注入区剔除任何已撤回条目，防止错误先验延续。
- `folding_declaration`: `{applied: bool, folded_observation_ids: list[str], preserved_pointer_count: int, pinned_negative_count: int, retracted_evicted_count: int, token_budget_target: int, token_estimate_before: int, token_estimate_after: int, declared_at}`（与 `WorkingSet.compression` 一致，满足 Constitution XI "压缩必须声明"）。

### 2.2 `PlanningHintPacket`（`TaskPlanningRail` 只读建议载荷 · FR-008）
由 `TaskPlanningRail` 根据当前 `WorkingSet` 计算并在 `BEFORE_MODEL_CALL` 注入 `prompt_builder`（**非指令剧本，不绑定执行器顺序**）：
- `working_set_revision`: `int`
- `open_required_questions`: `list[{question_id, text_zh, text_en, blocked_by}]`
- `active_hypotheses`: `list[{hypothesis_id, statement_zh, statement_en, missing_evidence_kinds}]`
- `coverage_gaps`: `list[{source_id, gap_window, gap_kind: "unseen" | "coarse_only" | "failed_retryable" | "unmeasured"}]`
- `suggested_graph_deltas`: `list[{target_tool: "update_question_graph" | "update_hypotheses", trigger_code, rationale_zh, rationale_en}]`

### 2.3 `CompletionGateDirective`（`TaskCompletionRail` 拦截指令 · FR-009）
在 `AFTER_MODEL_CALL` 检测 `not ai_message.tool_calls` 时评估；仅作为 **`ctx.push_steering(...)`** 载荷退回循环继续取证或如实降级（绝不伪造 `answered`）：
- `blocked_stop`: `bool`
- `stop_candidate_status`: `"answered" | "partial" | "unknown" | "blocked"`
- `blocking_reasons`: `list[{code, text_zh, text_en, evidence_ids}]`（直接透传 `043 StopPolicy` + `review_turn_evidence_graph` 原因码：`required_questions_open`、`body_claim_missing`、`verification_not_performed`、`verification_rejected`、`negative_coverage_missing`、`budget_balance_unknown` 等）
- `next_remediation_hints`: `list[{action_kind, target_ids, hint_zh, hint_en}]`

### 2.4 `SubagentTaskLease` & `SkillCardInjection`（`SubagentRail` · FR-010 & `SkillUseRail` · FR-011）
- **`SubagentTaskLease`**：
  - `subagent_invocation_id`: `str` (`subinv_*`), `parent_investigation_id`: `str`, `parent_run_id`: `str`
  - `tenant_id`, `user_id`（必须与父完全一致）
  - `authorized_source_ids`: `list[str]`（父 `TaskContract.scope.source_ids` 的子集）
  - `allocated_budget`: `{max_model_calls, max_wall_s, max_input_tokens, max_output_tokens}`（<= 父 `BudgetLedger` 当前剩余）
  - `objective_zh / objective_en`: `str`
  - `merge_result`: `{child_investigation_id, merged_observation_ids, merged_claim_ids (always suspected/body_eligible=False), conflict_ids, failed_ranges, cost_entries}` -> 全量经 `043 merge_source_graph` 与 `041 TraceEvent` 对账。
- **`SkillCardInjection`**：
  - 投影自 [`panoptes/agent/skills.py`](file:///Users/jameswang/Desktop/AIVideoPlatform/src/panoptes/agent/skills.py#L176) 与 [`panoptes/knowledge/packs.py`](file:///Users/jameswang/Desktop/AIVideoPlatform/src/panoptes/knowledge/packs.py)
  - `skill_name`, `skill_version`, `pack_id | null`, `allowed_registered_tools`: `list[str]`（只列真实注册能力，过滤未知工具），`untrusted_source_notice`: `str`（显式隔离声明：技能卡片不可覆盖系统边界与权限）。

---

## 3. 迁移槽位 **`V32`** 判定

- **Phase 1 决策**：保持 `V32` 为**按需预留，不在首阶段提交空表迁移**。
  - 原因：`043 V30`（`agent_investigations` / `agent_working_sets` / `evidence_*`）与 `041 V31`（`agent_run_events`）已完整持久化 `WorkingSet` 快照（含 `working_set_json`、`compression`、`invalidations`）与 `Observation` / `CoverageObservation` / `TraceEvent`。
  - **V32 触发条件**（若阶段二验证确需 SQLite/PG 索引加速）：仅当多万级跨轮长视频调查出现以下两点之一时启用 `V32`：
    1. 需要按 `(tenant_id, user_id, source_id, feature_space_version)` 对 ReID 外观特征向量做增量落盘去重；
    2. `VisualWorkingMemory` 检查点需独立于 `working_set_json` 按 `pinned_evidence` 与 `retracted_items` 建立快速索引查询。
  - 若启用 `V32`，MUST 带 `(tenant_id, user_id, investigation_id)` 复合索引并在 `specs/_registry/README.md` 升级登记状态。
