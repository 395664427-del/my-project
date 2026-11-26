# Implementation Plan: 动态视觉推理 Harness 与开放视觉感知原语（`045-dynamic-visual-harness`）

**Branch**: `045-dynamic-visual-harness` (planned from `kimi/agentic-video-deep-reasoning`) | **Date**: 2026-11-17 | **Spec**: [spec.md](file:///Users/jameswang/Desktop/AIVideoPlatform/specs/045-dynamic-visual-harness/spec.md)  
**Input**: Feature specification from [`specs/045-dynamic-visual-harness/spec.md`](file:///Users/jameswang/Desktop/AIVideoPlatform/specs/045-dynamic-visual-harness/spec.md)

---

## Summary

在 [`043 unified-investigation-session`](file:///Users/jameswang/Desktop/AIVideoPlatform/specs/043-unified-investigation-session/spec.md) 已经落地的统一会话组合根（`core.handle_turn` → `InvestigationSessionService._drive` → `SessionRuntimeAdapter` → `HarnessRuntime` (`openjiuwen.ReActAgent`) → `review_turn_evidence_graph` + `StopPolicy` + `041 TraceEvent`）之上，补齐实现“视频分析领域 Claude Code”的双翼核心：

1. **Wing A · 开放视觉感知原语**：通过 `panoptes/providers` Provider ABI 与 `043` 唯一工具目录新增四项只读、结构化、无语义自批的原语工具：`refer_window`（开放词汇/参考图指称，缺失模型明确 `capability_gap`，禁止 COCO-80 近似替换）、`reid_extract` / `reid_compare`（外观 ReID 候选与跨窗/跨源关联，严格 `candidate_only=true`）、`interact_attribute`（行为者—客体交互归因，遮挡严格返回 `direction_only_no_actor`）、`segment_mask`（轻量实例/接触掩码并对齐 `gap_scan.v1`）。
2. **Wing B · `openjiuwen` 动态工作流 Rails & Visual Working Memory**：以 `openjiuwen==0.1.11` 原生 `AgentRail` + `ContextProcessor` 直接接入 [`HarnessRuntime`](file:///Users/jameswang/Desktop/AIVideoPlatform/src/panoptes/agent/harness/runtime.py) 持有的 `ReActAgent` 实例（不引入 `DeepAgent` 第二主循环与第二份 `RunStore`），实现 `TaskPlanningRail`、`TaskCompletionRail`（经 `ctx.push_steering` 与 `StopPolicy` 联动拦停）、`SubagentRail`（复用 `MultiSourceCoordinator` 与父 `BudgetLedger`）、`SkillUseRail`（复用声明式 `SKILL.md` + `KnowledgePack`）与 `VisualWorkingMemoryProcessor`（固定强否定/关键 `ArtifactRef`/`SourceFrameLocator` 指针，即时清理 `retracted`/`superseded` Claim）。

---

## Technical Context

- **Language / Runtime**: Python 3.11+（本机验证环境 `.venv` Python 3.13 + `openjiuwen==0.1.11`），零构建静态前端（如需展示只读 Trace 增量）。
- **Core Dependencies**: `openjiuwen==0.1.11` (`AgentRail`, `BaseAgent.register_rail`, `ReActAgent`, `ContextEngine`, `ContextProcessor`, `SystemPromptBuilder`)、`pydantic>=2.6`、`jsonschema>=4.21`、`opencv-python>=4.9`、`numpy>=1.26`。Wing A 外部开放模型（如 GroundingDINO / Florence-2 / OSNet / SAM2 sidecar）均为可选外部 Provider / `extra`，缺省权重不阻断平台启动。
- **Storage & Tracing**: SQLite（开发/回归）/ PostgreSQL（生产），复用 `043 V30`（`agent_investigations`, `agent_working_sets`, `evidence_*`）与 `041 V31`（`agent_run_events`）。预留迁移槽位 **`V32`** 首期不建新表，仅当阶段二实测多万级长视频确需独立 ReID 特征/记忆索引表时启用（参见 [`data-model.md` §3](file:///Users/jameswang/Desktop/AIVideoPlatform/specs/045-dynamic-visual-harness/data-model.md#L102-L110)）。
- **Testing & Gates**: `ruff check`、`scripts/check-secrets.sh`、`scripts/check_i18n.py --check`、`scripts/dispatch_fingerprint.py --check`、`scripts/check_session_architecture.py --check --tree WORKTREE`、`pytest`（unit / contract / integration / property / falsification）；真实准确率/消融评测走 `042` Benchmark Runner（`specs/042` 外部锚点 + `043` 独立 GT）。
- **Constraints & Non-Goals**:
  - 禁止新增第二套执行循环、静态剧本生成器、第二份 `RunStore` 或平行 `EntityRegistry`。
  - 所有 Wing A 原语在模型未启用或无权重时返回显式 `capability_gap`，禁止静默回落 COCO-80 或编造实体。
  - 所有效果 SC（SC-001~SC-005）保持 `[provisional]`，待 `042` + `043` 外部标注 GT 消融出数。

---

## Constitution Check

*GATE: Must pass before Phase 0 research and re-checked post-design.*

| 原则 | 检查项 | `045` 方案对照结果 |
|---|---|---|
| **I. 证据链优先** | 所有新结论是否落到帧区间 + 测量 + 引用/原话；是否严禁 2D 掩码直接写 Confirmed？ | **PASS**：Wing A 只产结构化观测/测量，经 `review_turn_evidence_graph` 四层复核；`segment_mask` 显式附带“像素掩码 ≠ 物理接触”局限声明；实测已闭合多窗 `presentation_index` 冲突、无效中间观测不污染 Citation 门禁。 |
| **II. 免费信号先行** | 动态工作流与指称是否优先利用已有 L0 / `motion_map` / 已有索引，而不盲目调大模型？ | **PASS**：`TaskPlanningRail` 将 `CoverageCube` 未看/粗看分布直接喂给决策提示；局部 `interact_attribute` 与 GrabCut `segment_mask` 默认走本地零 token 计算，仅语义裁决调用 VLM。 |
| **III. 分层模型：判别式做测量，通用模型做语义** | 开放指称/ReID/掩码是否只产出 bbox/向量/掩码；交互归因是否严禁无依据点名？ | **PASS**：Wing A 全部标为判别式测量/候选感知层（`semantic_status="not_applicable"`、`candidate_only=true`、`identity_claim=false`），语义定性仍归通用 VLM + `verifier`。 |
| **IV. 双语完备** | 新工具描述、能力缺口提示、Rails 拦截原因是否同步中英双份并过 `check_i18n.py`？ | **PASS**：合同与 `LocalizedText` 强制 `zh/en` 双字段，纳入 `scripts/check_i18n.py --check`。 |
| **V. 诚实降级** | 缺开放权重、ReID 冲突、多人遮挡、子代理超时如何降级？ | **PASS**：缺权重返回 `referring_expression_unavailable` / `capability_gap`；ReID 相似冲突标 `ambiguous` 保留双边；遮挡归因输出 `direction_only_no_actor` 且 `actor_candidate_ids=[]`。 |
| **VI. 对照组与回归纪律** | 是否避免无 GT 宣称精度；是否有三臂消融方案？ | **PASS**：SC-001~005 全标 `[provisional]`；`plan.md` 与 `research.md §R7` 定义 `baseline_no_rails` / `wing_b_rails_only` / `wing_ab_full` 三臂消融与 `gt_v2`/042 锚点门禁。 |
| **VII. 场景包边界** | 行业/领域推理规范是否全放在 `SkillUseRail` + `scenario/packs/`，零核心硬编码？ | **PASS**：无新增行业管线与 `if domain ==` 硬分支；`SkillUseRail` 通过声明式 `SKILL.md` + `KnowledgePack` 装配。 |
| **VIII. 凭证与密钥纪律** | 外部 sidecar 或 VLM 凭据是否只驻留内存与受控 `Provider`？ | **PASS**：沿用 `ProviderSecurity` 与 `SecretBox` 运行时内存注入，`check-secrets.sh` 全量扫描。 |
| **IX. 不以内部阶段/档位拒绝任务** | 用户显式深度勘查请求若缺开放权重，是否明示缺口并给替代能力？ | **PASS**：缺失时给出 `capability_gap` 并由 `agent_runtime` 提供 `inspect_video_window(zoom/dense_frames)` 替代方案，不拒绝用户意图。 |
| **X. 决策权归属（Unique Loop）** | Rails 是否保持工具选择由模型主控，零新增调度器 / 零预先静态剧本？ | **PASS（关键评审点）**：不迁 `DeepAgent.TaskLoopController`；`TaskPlanningRail` 只投影状态与缺口，`TaskCompletionRail` 只通过 `ctx.push_steering` 执行 `StopPolicy` 拦截，`SessionRuntimeAdapter` 与 `loop/dispatch.py` 维持唯一循环。任何对 `HarnessRuntime` / `agent_runtime.py` 的改动提交前均需显式更新并复审 `architecture-baseline.json`。 |
| **XI. 记忆与时间线是一等产物** | `VisualWorkingMemory` 是否绑定 `EntityGraph`/`CoverageCube`、保留指针并立即清理撤回 Claim？ | **PASS**：`PinnedVisualCard` 与 `NegativeMemorySpan` 强依赖 `observation_id` / `ArtifactRef` / `SourceFrameLocator`；`retracted_items` 每步与 `WorkingSet.invalidations` 对账剔除。 |
| **XII. 轨迹单一事实源** | Rails 干预、子代理派发与折叠声明是否全入 `041 TraceEvent`？ | **PASS**：经 `RailTracePayload` 映射进现有 `agent_run_events`，绝不另建第二套日志或状态库。 |

---

## Project Structure

### Documentation (this feature)

```text
specs/045-dynamic-visual-harness/
├── spec.md                              # 双翼功能规格（已有）
├── plan.md                              # 本实施计划（/speckit-plan 产出）
├── research.md                          # Phase 0 架构与 SDK 调研决策
├── data-model.md                        # Wing A + Wing B 数据模型与 V32 触发条款
├── quickstart.md                        # 开发/验证快速指引与门禁清单
└── contracts/
    ├── wing-a-primitives.schema.json    # Wing A 开放视觉原语输入/输出契约
    └── wing-b-rails.schema.json         # Wing B Rails / WorkingMemory / Trace 契约
```

### Source Code (repository root)

> 以下规划文件路径遵循仓库现有包边界（`panoptes/agent/`、`panoptes/perception/`、`panoptes/providers/`、`panoptes/evidence/`）：

```text
src/panoptes/
├── providers/
│   ├── open_referring.py            # [Wing A] 开放词汇/参考图指称 Provider 适配器与 fail-closed 护栏
│   ├── open_reid.py                 # [Wing A] 外观 ReID 特征提取与 sidecar/embeddinggemma 适配器
│   └── open_mask.py                 # [Wing A] 轻量实例掩码 sidecar + perception.contact GrabCut 回退
├── agent/tools/
│   ├── refer.py                     # [Wing A] refer_window / refer_object（校验同源权限、严禁 COCO 替猜）
│   ├── reid.py                      # [Wing A] reid_extract / reid_compare（联动 camera_topology，恒定 candidate）
│   ├── interaction.py               # [Wing A] interact_attribute（track.aligned_track_pair_boxes + 遮挡拒答）
│   └── mask.py                      # [Wing A] segment_mask（掩码产物落盘 ArtifactRef + 退化度度量）
├── agent/harness/
│   ├── rails/
│   │   ├── __init__.py              # [Wing B] Panoptes AgentRail 统一导出
│   │   ├── planning_rail.py         # [Wing B] TaskPlanningRail（QuestionGraph/HypothesisSet 缺口投影）
│   │   ├── completion_rail.py       # [Wing B] TaskCompletionRail（AFTER_MODEL_CALL + StopPolicy steering 拦停）
│   │   ├── subagent_rail.py         # [Wing B] SubagentRail（复用 MultiSourceCoordinator + BudgetLedger 切分）
│   │   └── skill_rail.py            # [Wing B] SkillUseRail（复用 agent/skills.py + knowledge/packs.py）
│   ├── context/
│   │   └── visual_working_memory.py # [Wing B] VisualWorkingMemory + openjiuwen ContextProcessor 折叠/撤回清除
│   └── specs.py                     # [目录] 新增 Wing A 4 组 ToolSpec（含 boundary/zero_token 或 model 口径）
├── agent/session/
│   ├── extensions.py                # [接线] 注册 Wing A Provider 扩展能力与 schema 校验
│   └── runtime.py                   # [接线] SessionRuntimeAdapter 装配 Wing B Rails + ContextProcessor 到 HarnessRuntime
└── agent/agent_runtime.py           # [目录投影] 将新只读 Wing A 工具经 _make_tools / session_tool_descriptors 暴露

tests/
├── contract/
│   ├── test_wing_a_schemas.py       # 验证 wing-a-primitives.schema.json 正反例与禁用字段
│   └── test_wing_b_rails_schema.py  # 验证 wing-b-rails.schema.json 正反例与 Trace payload
├── unit/session/
│   ├── test_refer_tool.py           # 开放指称正常命中 / 未配置 capability_gap / 禁止 COCO 替猜 / 跨租户 404
│   ├── test_reid_tool.py            # 跨窗/跨源 ReID 候选、冲突 ambiguous、严禁 confirmed、skip 诚实性
│   ├── test_interaction_tool.py     # 拿取/交接正样本 + 重遮挡 direction_only_no_actor
│   ├── test_segment_mask_tool.py    # GrabCut / mock sidecar + 退化率 > 0.50 invalid 门禁
│   ├── test_visual_working_memory.py# 折叠保指针、负发现豁免、Claim 撤回即时驱逐
│   └── test_harness_rails.py        # TaskPlanningRail / TaskCompletionRail steering / SkillUseRail 防越权
└── integration/
    ├── test_dynamic_workflow_backtrack.py # 非线性倒追/死路 ascendant 回粗/早停拦截端到端确定性回归
    ├── test_subagent_rail_isolation.py    # 子代理配额切分、跨源 merge_source_graph、权限拒绝
    └── test_045_ablation_harness.py       # 042 Benchmark 三臂离线消融对照骨架（含 043 architecture 门禁）
```

---

## Phased Delivery Plan

### Phase 0: 基线闭环收口与架构对齐（前置依赖 · 本轮已完成）
- **实网关闭合基线修补**（前置实跑暴露的 043 闭环断点）：
  1. `src/panoptes/agent/loop/runtime.py` 抽取 `synthesized_source_frames`，消除多时窗 `legacy_unverified_frame` 默认 `presentation_index=0..N` 造成的 `_TurnScopedEvidenceResolver` `frame_time_mismatch`；
  2. `src/panoptes/agent/agent_runtime.py` 让 `_perception_session_observations` 与 `_measurement_session_evidence` 输出完整 `SourceFrameLocator`、`acquisition`、`partition="indexed"` 类型化覆盖 delta，并让无帧图状态/预校验工具诚实落实 `decoded_frames=0, storage_bytes=0`；
  3. `src/panoptes/agent/session/graph_builder.py` 保留失败观测审计轨迹的同时，仅以 `valid` 且非 `failed` 观测构建 Claim Citation，防止单次中间尝试失败阻塞多模态复核；
  4. `src/panoptes/agent/session/verify.py` 允许解析器剥离 LLM 输出的 markdown 代码围栏并保持非 JSON fail-closed。
- **043 T175 / T173 对账前置**：后续任何触及 `agent_runtime.py:_make_tools`、`core.py:handle_turn` 或 `HarnessRuntime` 指纹节点的改动，提交前 MUST 运行 `check_session_architecture.py --check --tree WORKTREE` 并对变更节点做显式评审更新。

### Phase 1: Wing A 开放视觉感知原语（US1 / US2 / US3 · FR-001~FR-006）
1. **契约与 Provider ABI（Step 1.1）**：建立 `contracts/wing-a-primitives.schema.json` 校验测试；在 `src/panoptes/providers/` 实现 `open_referring.py`、`open_reid.py`、`open_mask.py` 抽象协议与沙箱/进程安全适配器（遵循 `extensions.py` 签名/许可/配额规则，缺模型返回 `capability_gap`）。
2. **工具实现（Step 1.2）**：落地 `agent/tools/{refer,reid,interaction,mask}.py` 与 `agent/harness/specs.py` 新目录条目（全部明确 `cost`、`boundary` 与租户+用户同源检查；复用 `perception/mot.py`、`agent/loop/camera_topology.py`、`agent/tools/track.py` 与 `perception/contact.py`）。
3. **Session/Trace 对账（Step 1.3）**：所有新工具统一经 `_perception_session_observations` / `adapt_tool_result` 生成 `Observation` + `SourceFrameLocator` + `CoverageObservation` + `041 TraceEvent`，并接入 `agent_runtime.py` `session_tool_descriptors`（若涉及 `_make_tools` 指纹，同步显式评审更新 `architecture-baseline.json`）。

### Phase 2: Wing B `openjiuwen` Rails 与 Visual Working Memory（US4 / US5 · FR-007~FR-014）
1. **VisualWorkingMemory & ContextProcessor（Step 2.1）**：实现 [`visual_working_memory.py`](file:///Users/jameswang/Desktop/AIVideoPlatform/src/panoptes/agent/harness/context/visual_working_memory.py)，继承 `openjiuwen.core.context_engine.processor.base.ContextProcessor`；实现 `on_add_messages` 与 `on_get_context_window`：强钉扎高证据帧 `ArtifactRef`、`SourceFrameLocator` 与 `CoverageCube` 强否定区间；扫描 `WorkingSet.invalidations` 与被 `supersedes` Claim 立即驱逐撤回记忆；压缩产出结构化 `FoldingDeclaration`。
2. **`TaskPlanningRail` & `TaskCompletionRail`（Step 2.2）**：
   - `TaskPlanningRail`（`BEFORE_MODEL_CALL` / `AFTER_TOOL_CALL`）：根据 `WorkingSet` 已接受观测与缺失覆盖向 `prompt_builder` 注入动态探索缺口视图（支持正/倒序跳窗建议、假设对照与 `ascend` 回粗信号）；不预先固定工具顺序。
   - `TaskCompletionRail`（`AFTER_MODEL_CALL`）：当模型拟终止（`not ai_message.tool_calls`）时联动 `StopPolicy` 与四层复核预检，存在可补救的必需子问题/覆盖空洞且预算允许时通过 `ctx.push_steering(...)` 退回同一 `ReActAgent` 继续调查，否则放行以交由 `StopPolicy` 如实输出 `partial` / `unknown`。
3. **`SubagentRail` & `SkillUseRail`（Step 2.3）**：
   - `SubagentRail`：对接 `SessionRuntimeAdapter` 与 [`MultiSourceCoordinator`](file:///Users/jameswang/Desktop/AIVideoPlatform/src/panoptes/agent/session/multisource.py)，签发受父 `BudgetLedger` 与 `source_ids` 约束的 `SubagentTaskLease`，只经 `merge_source_graph` 回流未确认增量。
   - `SkillUseRail`：对接 `agent/skills.py` 与 `knowledge/packs.py`，按问题类型与中间观测检索挂载声明式技能卡，附加不可信外部输入边界声明（FR-013）。
4. **Harness 装配与特性开关（Step 2.4）**：在 `HarnessRuntime._build_agent` 按请求装配 `AgentRail`s 与 `ContextProcessor`（支持开关参数方便三臂消融：`baseline_no_rails` / `wing_b_rails_only` / `wing_ab_full`，保持 `SessionRuntimeAdapter` 为唯一执行路径）。

### Phase 3: 跨翼集成、安全/门禁审计与 042/043 消融评估（FR-014 / FR-015 / SC-001~006）
1. 运行非线性倒追（丢包后正序转倒序）、死路回粗 `ascend`、早停 steering 拦截、15 步长程记忆折叠 + Claim 撤回驱逐集成测试。
2. 全量门禁：`check_session_architecture.py --check --tree WORKTREE`、`dispatch_fingerprint.py --check`、`check_i18n.py --check`、`check-secrets.sh`、`pytest tests/unit tests/contract tests/integration`。
3. 建立三臂离线+受控网关消融评估脚本（接入 `src/panoptes/eval/benchmark/runner.py` 与 `harness_audit.py`），并将真实无 GT 数据下的实验结果标记为仅定性/消融观察，待 042 外部锚点与 043 独立 GT 就位后定稿 `SC-001~SC-005`。

---

## Risks and Mitigations

| 风险 | 影响 | 缓解措施 |
|---|---|---|
| 开放模型（指称/ReID/SAM）推理重、部署端缺权重/缺 GPU | 工具频繁失败或阻塞平台启动 | 设为可选 sidecar Provider；缺权重秒级返回结构化 `capability_gap`，主环由 VLM `inspect_video_window` 接续，平台零强依赖。 |
| `TaskCompletionRail` 过度拦截导致无效空转烧预算 | 模型死循环直到超时 | 拦截必须检查 `BudgetLedger` 剩余配额与 `NoProgressSignal`（连续 2 轮无新有效证据/无新覆盖净增则立即放行至 `partial`/`unknown` 诚实收束）。 |
| `_make_tools` / `HarnessRuntime` 改动破坏 043 T175 指纹门禁 | CI 阻断 | 所有新逻辑隔离在 `agent/harness/rails/`、`agent/harness/context/` 与 `agent/tools/` 独立模块；入口接线变动前先跑 `check_session_architecture.py --check` 并显式评审记录到 `architecture-baseline.json`。 |
| 记忆折叠误丢“某窗已精细核验无异常” | 重复调工具看同一段 | `NegativeMemorySpan` 进入 `VisualWorkingMemory` 强豁免集合，与 `WorkingSet.invalidations` 联动校验，且写入 `FoldingDeclaration`。 |

---

## Post-Design Constitution Re-check

- 经 Phase 0 对 `openjiuwen==0.1.11` 实包代码、`043` 会话存储与 `panoptes/perception` / `panoptes/providers` 核实，本计划 **0 项违反宪法原则 I–XII**。
- 无第二执行循环、无静态剧本、无第二份数据库真相源、`V32` 保持按需预留；可安全进入 `/speckit-tasks` 拆解任务并按 Phase 1 → Phase 3 实施。
