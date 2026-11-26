# Data Model: `046-dossier-reducer-closure`

> 本特性复用 `043 V30`（`agent_investigations`, `agent_working_sets`, `evidence_*`）与 `041 V31`（`agent_run_events`），**不创建新数据库表、不触发 DB 迁移**，`V32` 保持预留给 `045` 按需使用。所有新增运行时投影均驻留或可重算自 `041 TraceEvent` 与 `WorkingSet` 快照。

---

## 1. DossierView（随每次 `_tool_response` 回传给模型的有界案卷视图）

- **定位**: `SessionRuntimeAdapter._tool_response` 输出字典的 `dossier_view` 键（受最大条目数与字符预算限制，严禁回灌原始像素数组或全量 Trace 事件）。
- **契约**: [`contracts/dossier-view.schema.json`](./contracts/dossier-view.schema.json)
- **字段说明**:
  - `working_set_revision`: `int >= 1`（本次归约落地后的会话修订号）
  - `active_source_ids`: `list[str]`（当前 `TaskContract.scope.source_ids`）
  - `open_required_questions`: `list[{question_id, parent_id, claim_types, status, text_zh, text_en}]`（最多 6 条）
  - `active_hypotheses`: `list[{hypothesis_id, question_id, status, statement_zh, statement_en, next_capability_id}]`（最多 6 条）
  - `falsified_hypothesis_ids`: `list[str]`（最多 8 条）
  - `entity_summary`: `{detection_count, unique_tracklet_count, candidate_entity_count, unique_entity_count, handles: list[TargetHandleSummary]}`（`handles` 最多 12 条轻量句柄）
  - `proposed_claim_ids`: `list[str]` / `rejected_claims`: `list[{claim_id, question_ids, reopen_code, missing_evidence_ids, reason_zh, reason_en}]`（最多 6 条）
  - `coverage_gaps`: `list[{source_id, window: [t0, t1], gap_kind}]`（来自 `CoverageCube` 未看/粗看/失败分区，最多 8 条）
  - `budget`: `{calls_used, calls_limit, frames_used, tokens_used, balance_state, stopped_by_budget}`

---

## 2. WorkingSetReducerDelta & TargetHandle（确定性实体台账归约与句柄寻址）

- **定位**: [`src/panoptes/agent/session/reducer.py`](../../src/panoptes/agent/session/reducer.py) 生成；由 `ToolObservationHook.observe` 在接受感知产物后自动归约进 `WorkingSet.entity_graph`（并与 `EntityRegistry` 统一）。
- **契约**: [`contracts/reducer-and-handles.schema.json`](./contracts/reducer-and-handles.schema.json)
- **核心不变量**:
  1. **四数分离**：`CountSemantics` 严格分列 `detection_count`、`unique_tracklet_count`、`candidate_entity_count`、`entity_count`（`unique_entity_count`），严禁将检测框次数写成唯一实体数。
  2. **几何权威**：每条 `Tracklet` 的 `points` 必须附带来自感知工具的 `t`、`bbox`（从 `xywh` 统一换算为 `pixel_xyxy`，面积严格 $> 0$）和 `observation_id`；模型不得无中生有写坐标。
  3. **句柄格式**：
     - 轨迹句柄：`track_id`（对应 `EntityGraph.tracklets[].tracklet_id`，如 `"trk_..."`）
     - 实体句柄：`entity_id`（对应 `EntityGraph.entities[].entity_id`，如 `"ent_..."`）
     - 帧句柄：`frame_ref`（对应已落盘 `ArtifactRef.artifact_id` 或 `obs_...@t=..s`）
  4. **跨源校验**：解析 `target_handle` 时校验 `tracklet.video_id == 当前调用目标 source_id`；跨源复用须经过显式 `reid_compare`，严禁张冠李戴。

---

## 3. ClaimProposal & VerificationPriorFix（环内命题与去偏复核）

- **定位**: `propose_claim` 工具产出并合入当前轮待裁决队列；`review_turn_evidence_graph` 优先消耗之。
- **契约**: [`contracts/claim-proposal.schema.json`](./contracts/claim-proposal.schema.json)
- **字段说明**:
  - `proposal_id`: `clmp_<12+hex>`（会话派生）
  - `question_id`: 活图 `QuestionNode.question_id`
  - `claim_type`: `evidence/policies.py` 中 10 类规范之一
  - `statement`: `{zh, en}`
  - `polarity`: `"affirmative" | "negative" | "uncertain"`
  - `evidence_ids`: 非空且必须全部存在于当前会话已接受 `observation_ids` / `measurement_ids`
  - `target_handles`: 可选的 `list[str]`（关联涉及的 `trk_*` / `ent_*`）
  - `status` & `body_eligible`: 提案阶段一律 `status="suspected"`、`body_eligible=False`
- **复核先验与记忆门**:
  - `review_turn_evidence_graph` 构造 `ScoreInput` 时将待评审字段置为中性未知而非预填 `semantic_correct=True`；
  - `EvidenceUnit` 默认写入 `approval_status="pending_review"`，仅在 `stop_status == "answered"` 且该轮所有头部 `Claim` 满足 `body_eligible=True` 且其引用的 `Citation` 均 `content_support="supported"` 时方可升级 `approval_status="approved"`。
