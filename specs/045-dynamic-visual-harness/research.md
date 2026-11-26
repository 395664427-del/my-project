# Phase 0 Research: 动态视觉推理 Harness 与开放视觉感知原语（`045-dynamic-visual-harness`）

**Date**: 2026-11-17  
**Branch**: `045-dynamic-visual-harness` (planned on `kimi/agentic-video-deep-reasoning`)  
**SDK Baseline**: `openjiuwen==0.1.11` (`pyproject.toml`)  
**Upstream Spec**: [`specs/045-dynamic-visual-harness/spec.md`](file:///Users/jameswang/Desktop/AIVideoPlatform/specs/045-dynamic-visual-harness/spec.md)

---

## R1. Wing B 运行时宿主选择：`ReActAgent` `AgentRail` + `ContextProcessor` vs `DeepAgent`

### Decision
- 在 `SessionRuntimeAdapter` 与 `HarnessRuntime` 现有 [`ReActAgent`](file:///Users/jameswang/Desktop/AIVideoPlatform/.venv/lib/python3.13/site-packages/openjiuwen/core/single_agent/agents/react_agent.py#L412) 宿主上，直接集成 `openjiuwen` 原生 **`AgentRail`**（`BaseAgent.register_rail`）与 **`ContextProcessor`**（`ContextEngine.register_processor` + `ReActAgentConfig.context_processors`），作为 Wing B 四大动态工作流 Rails（`TaskPlanningRail`、`TaskCompletionRail`、`SubagentRail`、`SkillUseRail`）与 `VisualWorkingMemory` 的执行载体。
- **不引入** `DeepAgent` 的 `TaskLoopController` 作为第二主执行循环。

### Rationale（基于实读 `openjiuwen==0.1.11` 源码）
1. `BaseAgent`（由 [`ReActAgent`](file:///Users/jameswang/Desktop/AIVideoPlatform/.venv/lib/python3.13/site-packages/openjiuwen/core/single_agent/base.py#L188-L212) 继承）原生提供 `await register_rail(rail: AgentRail)` / `unregister_rail(rail)`，覆盖 8 个生命周期 Hook：`BEFORE_INVOKE`、`AFTER_INVOKE`、`BEFORE_MODEL_CALL`、`AFTER_MODEL_CALL`、`ON_MODEL_EXCEPTION`、`BEFORE_TOOL_CALL`、`AFTER_TOOL_CALL`、`ON_TOOL_EXCEPTION`。
2. [`ReActAgent._railed_model_call`](file:///Users/jameswang/Desktop/AIVideoPlatform/.venv/lib/python3.13/site-packages/openjiuwen/core/single_agent/agents/react_agent.py#L647-L685) 在 `BEFORE_MODEL_CALL` 之后才调用 `self.prompt_builder.build()` 和 `context_engine.get_context_window(...)`，允许 Rails 在每一步模型决策前动态注入更新后的 `QuestionGraph` / `HypothesisSet` / `Skill` 片段。
3. [`ReActAgent._inner_invoke`](file:///Users/jameswang/Desktop/AIVideoPlatform/.venv/lib/python3.13/site-packages/openjiuwen/core/single_agent/agents/react_agent.py#L1294-L1304) 原生检查 `if not ai_message.tool_calls: if ctx.has_pending_steering(): continue`：当模型试图提前结束时，`TaskCompletionRail.after_model_call` 可通过 `ctx.push_steering(...)` 返回结构化缺口指引并继续同一 `ReActAgent` 循环，无需另起外循环或重构 `DeepAgent`。
4. `DeepAgent` 自带独立 `TaskLoopController` 与 `BEFORE_TASK_ITERATION` / `TaskMemoryRail` 状态存储；若直接替换会与 `043` `InvestigationSessionService._drive` CAS 租约及 Constitution X（「唯一执行循环」）冲突。

### Alternatives Rejected
- 自建 Python while-loop 重规划器：违反 Constitution X，会新增第二个计划/执行分发点并触发 `scripts/check_session_architecture.py` 阻断。
- 直接迁移到 `DeepAgent`：会旁路 `043` `SessionRuntimeAdapter` + `041` 不可变 Trace 唯一事实现实源。

---

## R2. `ContextEngine` 与可控 `VisualWorkingMemory` 对接策略

### Decision
- 复用 `openjiuwen.core.context_engine.ContextEngine`（[`config.py`](file:///Users/jameswang/Desktop/AIVideoPlatform/.venv/lib/python3.13/site-packages/openjiuwen/core/context_engine/schema/config.py#L8-L55)）及自定义 [`ContextProcessor`](file:///Users/jameswang/Desktop/AIVideoPlatform/.venv/lib/python3.13/site-packages/openjiuwen/core/context_engine/processor/base.py#L35-L85) 子类 `VisualWorkingMemoryProcessor`，与 `WorkingSet`（`EntityGraph` / `CoverageCube` / `QuestionGraph` / `HypothesisSet` / `EvidenceGraph`）双向投影、单一事实源。
- 压缩 / 折叠时遵循四级保留优先级（Constitution XI）：
  1. **强豁免层（Pinned, never folded out）**：① 已提交的强否定区间与 `negative_ready` / 失败缺口（来自 `CoverageCube`）；② 活跃未闭合 `QuestionGraph` 必答节点与竞争假说（来自 `HypothesisSet`）；③ 带 `ArtifactRef` + `SourceFrameLocator` 指针的高证据帧/ROI 引用。
  2. **结构化外观/时间线层**：来自 `WorkingSet.entity_graph` 与事件时间线摘要。
  3. **可卸载观测正文**：冗长 VLM 描述正文交由 `ContextEngine` 摘要/卸载，同时始终保留 `(observation_id, coverage_id, artifact_id, source_frame)` 可追回句柄。
  4. **撤回即失效**：每轮 `BEFORE_MODEL_CALL` 读取 `WorkingSet.invalidations` 与 `EvidenceGraph` 中被 `supersedes` / `retracted` / `falsified` 的 `claim_id` / `hypothesis_id`，从工作记忆活跃区剔除并标记 `status="retracted"`，避免后续轮次继承已证伪先验。

### Alternatives Rejected
- 纯文本摘要替换上下文：违反 FR-012 / Constitution XI，丢失 `ArtifactRef` 与 `SourceFrameLocator`，导致跨轮 `resolve_citation` 失效或强否定记忆遗忘（重复扫描已确认无异常时段）。
- 新增独立向量表或平行记忆 SQLite 表：仅当阶段二证实 `working_set_json` 快照投影确实无法承接多轮指针检索时才启用预留槽位 **`V32`**；首期不另设平行真相库。

---

## R3. `TaskPlanningRail` 与 Constitution X（禁止固定剧本 / 指纹门禁）

### Decision
- `TaskPlanningRail` 不预设工具执行顺序，仅在 `AFTER_TOOL_CALL` / `BEFORE_MODEL_CALL` 边界基于最新 `WorkingSet` 观测与工具返回增量：
  - 将“当前线索与未看/未测量缺口 → 候选题图/假说变更建议”格式化注入 `prompt_builder`（仅作为工具状态视图与 `update_question_graph` / `update_hypotheses` 参数提示）；
  - 当模型调用 `update_question_graph` / `update_hypotheses` / 勘查工具时，全部经过 `SessionRuntimeAdapter` 与 [`object_tools.py`](file:///Users/jameswang/Desktop/AIVideoPlatform/src/panoptes/agent/session/object_tools.py) 验证后写入 `041 TraceEvent` 与 `WorkingSet`。
- 所有 Rail **只做观测投影、缺口提示与完成拦截**，不替模型硬编码选工具，严格满足 `scripts/check_session_architecture.py` 的 `fixed_prompt_tool_sequence` 与 `plan/dispatch` 指纹零未评审漂移约束。

---

## R4. `SubagentRail` 隔离、配额与回流口径

### Decision
- `SubagentRail` 不得自建线程池绕过会配，而是经 `043` 现有 [`Subagent`/`MultiSourceCoordinator`](file:///Users/jameswang/Desktop/AIVideoPlatform/src/panoptes/agent/session/multisource.py#L1-L20) 与同一 `SessionRuntimeAdapter` Runner 执行轻量隔离视觉/线索分支（如另一机位时窗对照或长视频某可疑片段复核）。
- 强制契约：
  1. 继承父会话 `tenant_id`、`user_id` 与授权 `source_ids` 白名单；越权请求直接 `scope_denied`（同形 404）。
  2. 从父 `BudgetLedger` 剩余预算（`model_calls` / `wall_s` / `input_tokens` / `output_tokens`）切分子配额上限 `SubagentBudgetLease`，超时或耗尽保留已完成 `Observation` 与 `failed` 覆盖，并全部回写父 `041 TraceEvent`。
  3. 结构化产出只经 `merge_source_graph` 口径回流父 `WorkingSet` / `EvidenceGraph`：冲突双方并列保留，产物初始状态恒为 `suspected` / `body_eligible=False`，须经 `adjudicate_candidate` 四层复核后方能入正文（FR-010）。

---

## R5. `SkillUseRail` 领域技能装配（Constitution VII 边界）

### Decision
- 复用 [`panoptes/agent/skills.py`](file:///Users/jameswang/Desktop/AIVideoPlatform/src/panoptes/agent/skills.py#L121-L181)（`SKILL.md` + `manifest.json` 校验，强制 `tools` 全为已注册工具）与 [`panoptes/knowledge/packs.py`](file:///Users/jameswang/Desktop/AIVideoPlatform/src/panoptes/knowledge/packs.py#L1-L58)（声明式 `KnowledgePack`），通过 `SkillUseRail` 在 `BEFORE_MODEL_CALL` 按当前 `TaskContract` 与观测关键词匹配声明式技能卡片与工具使用规范。
- 严格遵守 `packs.py` 的 `_IMPLEMENTATION_KEYS` 与 `_PROMPT_RULE_KEYS` 防火墙：Skill 只提供领域词汇、参数注意与证据规格说明，禁止含可执行代码入口或跨租户提示词注入（FR-013）。

---

## R6. Wing A · 开放视觉感知原语（Provider ABI、现有模块复用与零误降级边界）

### Decision
Wing A 四个原语统一作为 `panoptes/providers` Provider ABI 适配器 + `043` 唯一工具目录（`panoptes/agent/tools/` + `agent/harness/specs.py` + `Session` `ToolDescriptor`）注册，各自复用现有算子并严格对齐 **Constitution III（判别式只做测量/候选，不输出语义结论）** 与 **FR-001~FR-006**：

| 原语 Capability ID | 现有复用基础 | 输入/输出与物理口径 | 缺失/失败时 Fail-Closed 行为 |
|---|---|---|---|
| **`refer_window`** (`refer_object` 别名/子能力) | [`tools/detect.py`](file:///Users/jameswang/Desktop/AIVideoPlatform/src/panoptes/agent/tools/detect.py#L53-L74) 已预留 `referring_expression_unavailable` 缺口语义 | 输入：`text_query` 或本会话授权 `ref_frame_ref` + `ref_bbox_xywh` + 窗口 `[start_s, end_s]`；输出：候选 `bbox`（明确 `pixel_xywh` + `norm_xyxy`）、score、`SourceFrameLocator`、`ArtifactRef`、权重指纹 | 无开放指称 Provider 或权重缺失时显式返回 `capability_gap (referring_expression_unavailable)`；**严禁**回退到 `CLOSED_CLASSES`（COCO-80）近似替猜（FR-002 / SC-001） |
| **`reid_extract` / `reid_compare`** | [`perception/mot.py`](file:///Users/jameswang/Desktop/AIVideoPlatform/src/panoptes/perception/mot.py) tracklet + [`loop/camera_topology.py`](file:///Users/jameswang/Desktop/AIVideoPlatform/src/panoptes/agent/loop/camera_topology.py#L13-L35) `reid_candidates` 余弦门控（`DEFAULT_MIN_SIMILARITY=0.6`）+ [`retrieval/embeddings.py`](file:///Users/jameswang/Desktop/AIVideoPlatform/src/panoptes/retrieval/embeddings.py) 图像表征 | 输出带 `feature_space_version`、原始余弦相似度、时空可达 `trace` 与竞争排序的候选表；同 similarity margin 不足时显式标 `ambiguous` 并保留双方竞争记录 | 外观特征提取器不可用 → 返回 `capability_gap`；**严禁**把跨中断或跨源高余弦匹配自动写成 `confirmed` 实体同一（FR-003 / SC-002） |
| **`interact_attribute`** | [`agent/tools/track.py`](file:///Users/jameswang/Desktop/AIVideoPlatform/src/panoptes/agent/tools/track.py#L504-L537) `aligned_track_pair_boxes` + 人/物轨迹时空包络 | 基于行为者轨迹候选、客体轨迹/指称框与空间接近/携带共动统计，输出 `InteractionCandidate`（状态：`carrying`/`handover`/`picking_up`/`putting_down`/`co_moving`/`undeterminable`）与可空 `actor_candidate_ids` | 多人重度遮挡或姿态/交互证据不足 → **必须**返回 `direction_only_no_actor` 或 `association_undeterminable`，保留变化区间与区域，禁止强行点名唯一行为者（FR-004 / SC-003） |
| **`segment_mask`** | [`perception/contact.py`](file:///Users/jameswang/Desktop/AIVideoPlatform/src/panoptes/perception/contact.py#L84-L89) `segment_track`（GrabCut）+ 外部可选 SAM2/轻量化掩码 sidecar Provider | 对指定 `bbox` / 点提示产出紧凑多边形 / RLE 掩码 `ArtifactRef`、退化率 `degenerate_ratio` 与边界测量对齐接口（供 `gap_scan.v1` / `PixelReviewReader` 消费） | 侧车模型缺失或 GrabCut 退化率 `> MAX_DEGENERATE_RATIO` → 标明退化并诚实报告 `validity="invalid"` / `capability_gap`，不拿粗 bbox overlap 冒充掩码接触（FR-005 / Constitution I） |

### Open Model / Weight Licensing & Deployment Constraints
- 所有本地与 sidecar 模型权重**严禁入 Git 仓库**，均走运行期权重加载与指纹校验（Constitution III & Technical Stack）。
- 许可审计沿用 `src/panoptes/agent/session/extensions.py` 与 `src/panoptes/providers/security.py` 既定 `license_denied` / 签名审查机制。
- 本地 CPU/GPU 与可选 ONNX Runtime / Torch sidecar 均需在 `requirements` / `pyproject.toml` extras 维持可选：未装权重或 sidecar 时平台与对话核心 100% 启动可用，只返回结构化 `capability_gap` 并由 `agent_runtime` 用现有 VLM `inspect_video_window(zoom/dense_frames)` 保底（FR-013 / Constitution IX）。

---

## R7. 评测对齐与基线治理（FR-015）

### Decision
- 利用已落盘的 `042` Benchmark 执行与审计骨架 [`src/panoptes/eval/benchmark/runner.py`](file:///Users/jameswang/Desktop/AIVideoPlatform/src/panoptes/eval/benchmark/runner.py) 与 [`harness_audit.py`](file:///Users/jameswang/Desktop/AIVideoPlatform/src/panoptes/eval/benchmark/harness_audit.py) 为 `045` 建立三组离线 + 实网关消融对比臂：
  1. `baseline_no_rails`：关闭 `045` Wing A 原语与 Wing B Rails（当前 `043` 基准）。
  2. `wing_b_rails_only`：仅启用 `TaskPlanningRail` / `TaskCompletionRail` / `SkillUseRail` / `VisualWorkingMemoryProcessor`。
  3. `wing_ab_full`：启用 Wing A 开放视觉原语 + Wing B Rails。
- 全部 SC（SC-001~SC-005）继续保持 `[provisional]` 标记，待 `042` 外部锚点（TempCompass / MINERVA）与 `043` 独立人工 GT 出数后再锁定最终阈值。
