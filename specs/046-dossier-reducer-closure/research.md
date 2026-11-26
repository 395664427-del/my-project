# Phase 0 Architecture Research: `046-dossier-reducer-closure`

**Date**: 2026-11-18 | **Baseline**: `HEAD f84c583` (`kimi/agentic-video-deep-reasoning`)

## R1. 在线工具装配断裂与真实 ReID / 检索接通

- **事实核对**: 在 [`agent_runtime.py`](../../src/panoptes/agent/agent_runtime.py#L2267-L2418) 中定义了 `refer_window`、`reid_compare`、`interact_attribute`、`segment_mask`，但在 `_make_tools` 结尾的 `tools = {...}`（`L3271-L3309`）并未填入这 4 项，导致在线 `ReActAgent` 与 `build_session_turn_runner` 均无法调用它们，与 [`specs.py#L840-L843`](../../src/panoptes/agent/harness/specs.py#L840-L843) 的 `ROLE_TOOLS["assistant"]` 声明自相矛盾。此外，`reid_compare` 第 2321 行直接传入 `(None, None)` 作为裁剪图，使拥有本地 `var/models/siglip2-base-patch16-224` 或可注入后端的比对能力永远空转。
- **决定**:
  1. 在 `eyes_video is not None and eyes_policy is not None` 作用域内将 4 项 Wing A 原语正式装入 `tools`；
  2. 为 `reid_compare` 实现真实目标裁片抽帧（按 `subject_track_id` / `object_track_id` 从 `scope.visual_track_results` 或 `WorkingSet.entity_graph` 查找最近帧时间戳与框坐标并从媒体流抽取 RGB BGR crop，若无真实轨迹框或裁片失败则返回结构化 `crop_unavailable` / `reid_provider_unavailable`，禁止传 `None` 伪装输入）；
  3. 为 `interact_attribute` 和 `segment_mask` 补齐 `_note_tool_coverage`，避免只产 `Observation` 不记录窗口覆盖；
  4. 将 `search_videos_by_text`、`search_videos_by_image`、`search_videos_by_video`、`search_task_artifacts`、`search_speech`、`get_evidence`、`get_claims`、`get_event_evidence`、`get_report_facts` 统一接入 `ROLE_TOOLS["assistant"]` 与 `_make_tools`（严格保留 `tenant_id + user_id` 作用域校验）。

## R2. 用户侧覆盖投影倒挂根因与修复方案

- **事实核对**: [`_reply_from_runtime`](../../src/panoptes/agent/core.py#L1763-L1785) 将 `raw.working_set` 放入 `Reply.working_set`，却留空 `Reply.coverage = {}`；随后 [`_a2_answer_from_react`](../../src/panoptes/agent/core.py#L715-L756) 读不到 `reply.coverage` 时构造 `empty_coverage(duration)`，并在 `watched_frames` 上依赖对文本摘要跑 `_TRACE_WINDOW_RE` 正则，最终导致看过片段却报“全片未看 / 0 帧”。
- **决定**: 在 `_reply_from_runtime` 中新增纯投影助手 `_coverage_map_from_working_set(working_set, duration_s)`，遍历权威 `WorkingSet.coverage_cube` 的 `partitions`（`inspected`、`measured`、`sampled`、`indexed`、`failed`）和 `records` 填充 `Reply.coverage`、`Reply.unseen` 与 `Reply.evidence_budget`。`_a2_answer_from_react` 优先按权威覆盖生成 `watched_frames`（`sum(frame_count)` 来自已提交实测/视觉分区帧点，不依赖摘要字符串猜词）、`observed_windows` 与 `unseen`。

## R3. 多轮案卷身份、`QuestionGraph` 与历史回归兼容性

- **事实核对**:
  1. [`core.py#L2348-L2385`](../../src/panoptes/agent/core.py#L2348-L2385) 在首次创建调查时连续调用 `service.create` 与 `service.turn`，两者属于同一个 Turn 1。
  2. [`tests/integration/test_session_single_loop.py`](../../tests/integration/test_session_single_loop.py#L483-L520) 在同一 `conversation_id` 上先后发起 `multi_source`（2 段视频）与 `video_qa`（1 段视频），并断言 `len({r["investigation_id"] for r in results.values()}) == 1` 且 `questions[-1].question_id` 为当前活动问题。
  3. [`core.py#L1553-L1579`](../../src/panoptes/agent/core.py#L1553-L1579) 目前直接找未闭合 `required` 节点并覆盖其 `text`，同时 `_session_contract` 在 `if previous:` 时冻结旧 `scope` 与 `evidence_policy` 并不断累加所有历史 `delivery_requirements`。
- **决定**:
  - 保留对话级单一 `investigation_id` 不破已有单测不变量，但修复 `_session_contract` 与 `_session_graph` 的身份语义：
    1. **Scope 与政策刷新**：当传入 `videos` 集合与 `previous["scope"]` 不一致时，`_session_contract` 必须以当前 `videos` 重新生成 `scope` 并按本轮目标推断 `evidence_policy`；若新旧视频完全无交集，清空无效先验覆盖缓存并令前片残留未闭合问题退场。
    2. **一次性交付隔离**：`delivery_requirements` 仅纳入本轮请求的交付与未完成显式持久化要求，不再把历史轮次已经触发过/无关目标的交付粘入新问题。
    3. **绝不覆盖 `QuestionNode.text`**：如果上一轮节点文意与本轮完全一致（Turn 1 双段初始化或同题重试），直接沿用；如果属于明确追问（带延续指代词或显式上下文承接），保留父节点原文与状态不变，新增子节点（`parent_id=parent_qid`）；如果是同片下的独立新目标，保留历史原节点原文并将其状态从 `investigating` 合法流转为 `cancelled`（附 `superseded_by_new_goal` 原因，既留痕又防止卡死新问题的 `StopPolicy`），再新建新根 `q_turn_<rev>`。
    4. **全量 ClaimType 路由**：`_infer_session_claim_types` 按通用语义线索分派 `temporal_localization`、`unique_entity_count`、`action_count_attribution`、`holding_handover`、`negative`、`mechanism`、`cross_source_association` 与 `scene_attribute`，零引入领域专用分支。

## R4. 严格 ID 绑定与 `test_real_model_tool_contract.py` 边界统一

- **事实核对**: 过去为救火 T182 真实模型乱猜 `q_fastbreak_team_001` 的现象，`_question_id` 对任意不存在 ID 均静默回退到第一个 `required` 节点。但只要 `TaskPlanningRail` 与 `_tool_response["dossier_view"]` 显式列出当前合法 `open_required_questions`，模型就没理由乱猜；对显式错误 ID 静默放行反而会把新问题证据污染到旧节点上。
- **决定**: 区分“**省略**（`None`/空串 → 自动归属当前唯一活动 `required` 问题）”与“**显式错传**（非空字符串不在 `known` 中 → 抛 `InvocationError("unknown_question_id")`，错误载荷明确列出现有合法 ID）”；`hypothesis_id` 若显式非空且不在当前 `hypothesis_set` 中同样抛出 `InvocationError("unknown_hypothesis_id")`。同步更新 `test_real_model_tool_contract.py` 校验该严格契约。

## R5. 确定性归约器（Reducer）、`EntityRegistry`（`T186`）与轻量句柄

- **事实核对**: [`EntityGraph`](../../src/panoptes/agent/session/state.py#L202-L242) 已存在于 `WorkingSet` 中，要求 `TrackletPoint.bbox` 采用 `pixel_xyxy` 或 `normalized_xyxy` 正面积框，且保持 `CountSemantics` 四数分离；而 [`entity_tools.py`](../../src/panoptes/agent/session/entity_tools.py) 的 `EntityRegistry` 尚未接入会话热路径，被 [`check_session_architecture.py`](../../scripts/check_session_architecture.py) `--wiring-only` 记作最后 1 个未接通能力（7/8）。
- **决定**:
  1. 在 `src/panoptes/agent/session/reducer.py` 新增纯函数归约模块（绝不声明 `*Writer`/`Planner`/`persist_state` 违反架构棘轮），由 `ToolObservationHook.observe` 在接受观测/测量并校验 CAS 前触发 `WorkingSetReducerDelta` 合并；
  2. 所有来自感知的 `xywh` 框在 Reducer 内确定性换算为 `pixel_xyxy` 构造 `Tracklet` 与匿名 `Entity`，绑定到 `EntityRegistry` 并更新 `WorkingSet.entity_graph` 与 `CountSemantics`；
  3. 模型可在 `inspect_video_window(tool="zoom")`、`segment_mask`、`interact_attribute`、`reid_compare` 传 `target_handle`（如 `"trk_..."` 或 `"ent_..."`），平台按同一 `EntityGraph` 解析最新框并转成工具合法参数（如 `xyxy` 扩框 `roi`）。

## R6. 环内 `propose_claim`、复核去偏、预算统一、`042` 跑者与 `O(N)` Trace

- **决定**:
  1. 新增 `propose_claim` 零模型开销会话工具（归属 `object_tools` 频道），要求全部 `evidence_ids` 必须已在会话中接受；轮末 `build_turn_evidence_graph` 优先消耗已提出命题，不再仅靠句末标点切文本猜测。
  2. 删除 `review_turn_evidence_graph` 中硬编码的 `answer_correctness="correct"`、`semantic_correct=True`；新增中性默认 `ScoreInput` 构造规则；将 `measure_gap_window` 统一到底层 `gap_scan.v1` 口径；把外层 `ReActAgent` 与辅助 VLM 调用纳入统一 `041` `BudgetLedger` 事前检查；将 `_remember_evidence_unit` 默认 `approval_status` 降为 `pending_review`，仅在所有对应 Claim 的四层复核全数通过且引用可达时晋升 `approved`。
  3. 在 `scripts/eval_anchor.py` 实现 `042` 外部锚点跑者，严禁调用退役 `run_once`，统一通过 `core.handle_turn` + 临时隔离 DB 执行 `agent` / `single_frame` / `uniform` / `dense` 四臂对照。
  4. 为 `ToolObservationHook` 添加增量事件缓存游标（只拉取 `after_seq > last_seq` 新事件增量归并到 `views`），把长视频整轮回放开销从 $O(N^2)$ 降到 $O(\Delta N)$。

## R7. 宪法与静态门禁防御策略

- 修改 `src/panoptes/agent/core.py` 时，**零改动 `handle_turn` 内的 `ast.If` 与 `DISPATCH_CALLS`**，保持 [`dispatch_fingerprint.py --check`](../../scripts/dispatch_fingerprint.py) 通过；
- 所有新增逻辑放在 `_session_contract`、`_session_graph`、`_infer_session_claim_types`、`_reply_from_runtime`、`_a2_answer_from_react`、`_remember_evidence_unit` 及独立 `reducer.py` 等函数，确保符号指纹修改与 `architecture-baseline.json` 评审变更同批原子提交；
- 严格遵守 `DOMAIN_TERMS`、`STATE_WRITER_SYMBOLS`、`COST_WRITER_SYMBOLS` 与双语字符串清单检查。
