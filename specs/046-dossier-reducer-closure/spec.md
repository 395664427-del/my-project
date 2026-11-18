# Feature Specification: 动态案卷状态归约与通用视频推理闭环（`046-dossier-reducer-closure`）

**Feature Branch**: `046-dossier-reducer-closure`（实际开发基于 `kimi/agentic-video-deep-reasoning`）  
**Created**: 2026-11-18  
**Status**: Ready for Plan  
**Migration Slot**: 不新增数据库迁移（继续复用 `043 V30` `agent_investigations` / `agent_working_sets` / `evidence_*` 与 `041 V31` `agent_run_events`；`V32` 保持留空给 `045` 按需使用）  
**Upstream Contracts**: [Constitution v1.4.0](../../.specify/memory/constitution.md)、[043 unified-investigation-session](../043-unified-investigation-session/spec.md)、[045 dynamic-visual-harness](../045-dynamic-visual-harness/spec.md)、[042 eval-external-anchor](../042-eval-external-anchor/spec.md)、[specs/_registry/README.md](../_registry/README.md)

## 0. 问题陈述与范围边界

对标软件工程领域的 **Claude Code**：通用视频推理不应是一次性特征值匹配或固定顺序管线，而应由单一 `openjiuwen.ReActAgent` + `InvestigationSession` 内核主导，在每次工具观察之后，通过确定性平台归约（Deterministic Reducer）更新持久化案卷（问题图、竞争假设、实体台账、轨迹句柄、覆盖热图与负面记忆），把紧凑有界的案卷视图立刻送回模型，驱动非线性的“粗看 → 发现反常 → 倒回 → 放大/抠图 → 比对外观/跨路协同 → 证伪转向 → 环内提案 → 独立四层复核 → 合法结案”动态工作流。

截至 `HEAD f84c583`，控制面外壳、Rails、命题切分、四层复核和正文隔离已经接入主链，但逐行核查暴露出阻断“动态案卷驱动推理 + 诚实基准评测”的四个结构性断层：
1. **在线工具链断裂与覆盖失真**：Wing A 四项原语（`refer_window` / `reid_compare` / `interact_attribute` / `segment_mask`）在 [`PanoptesAgentRuntime._make_tools`](../../src/panoptes/agent/agent_runtime.py#L2267-L2418) 已定义却未注册进在线 `tools` 字典（`L3271-L3309`），且 `reid_compare` 硬传 `(None, None)`；检索/语音/证据读取工具仍被锁在 `assembly_only` 角色里，未对 `assistant` 开放；[`_reply_from_runtime`](../../src/panoptes/agent/core.py#L1763-L1785) → [`_a2_answer_from_react`](../../src/panoptes/agent/core.py#L715-L756) 未从 `WorkingSet.coverage_cube` 还原真实覆盖，仍可能向用户报告“全片未看”。
2. **案卷身份与政策错位**：[`_infer_session_claim_types`](../../src/panoptes/agent/core.py#L1400-L1411) 将绝大多数问题硬编码为 `scene_attribute`；[`_session_contract`](../../src/panoptes/agent/core.py#L1447-L1450) 换视频时保留旧 `scope` 与一次性交付粘连；[`_session_graph`](../../src/panoptes/agent/core.py#L1553-L1579) 会覆盖未闭合 `required` 问题原文；[`_question_id`](../../src/panoptes/agent/session/runtime.py#L972-L995) 对显式错 ID 静默落回第一个问题；[`_tool_response`](../../src/panoptes/agent/session/runtime.py#L1126-L1173) 不返回当前案卷视图。
3. **缺少观测归约、实体台账（`043 T186`）、环内命题与经济预处理**：普通观测后模型必须手动调用状态工具才改工作集；`EntityRegistry` 仍未接入 `WorkingSet` 产出可寻址句柄；`claim` 在收尾才拆句并由复核预填 `semantic_correct=True`；`EvidenceUnit` 在 `answered` 后仍直接写 `approval_status="approved"`；`SessionCatalog` / `ArtifactStore` 与 `SkillUseRail` 知识卡尚未接进在线循环。
4. **缺外部客观准星与多机位/长时闭环**：`scripts/eval_anchor.py` 尚未落地（MINERVA 已备本地数据）；`len(videos) > 1` 仍走 legacy `observe_agent` 旁路而非 `SubagentRail`；`_events()` 从 `after_seq=0` 全表扫描存在 $O(N^2)$ 退化。

> **架构红线（非目标声明）**：
> - **禁止**新建第二套执行器、第二份 `RunStore`、静态剧本调度器或领域专用 `if domain ==` 执行分支（Constitution X / VII）。
> - **禁止**让模型直接编造检测框/轨迹/计数/覆盖点；几何与计数真相严格归属感知与确定性 Reducer。
> - **禁止**在真实网关与外部基线跑分前宣称准确率或收敛指标达标（所有质量与延迟 SC 在跑出真实对照前保持 `[provisional]`）。

---

## User Scenarios & Testing *(mandatory)*

### User Story 1 - 修复在线工具带装配与用户覆盖真相投影（Priority: P1 · Phase A1）

用户在对话中附加视频后，唯一在线 `openjiuwen.ReActAgent` 不仅能真正看见并调用已声明的 Wing A 原语（`refer_window`、`reid_compare` 附带真实轨迹/窗口裁片、`interact_attribute`、`segment_mask`）及只读检索/证据工具（按 `tenant_id + user_id` 隔离的片段/报告检索、语音 ASR 检索、`get_evidence`、`get_claims`），而且每次观察形成的真实帧覆盖都能从权威 `WorkingSet.coverage_cube` 精确投影到最终答案的 `observed_windows`、`watched_frames`、`unseen` 与 `limitations` 中。

**Why this priority**: 如果已宣称注册的工具根本不在 `_make_tools` 返回的 `tools` 字典里、且用户看到的覆盖报告与实际已看帧相反，系统在线上就是“假手假脚 + 报假盲区”，后续一切动态规划都失去现实基础。

**Independent Test**: 构造本地视频 + SQLite 会话，直接调用 `build_session_turn_runner` 产出的在线工具集合与 `core.handle_turn`：① 验证 `ROLE_TOOLS["assistant"]` 中所有适配可用工具真实出现在 `tools` 键中（缺失外部权重时诚实返回 `capability_gap`，`reid_compare` 从视频帧实际裁剪 crop 而非传 `None`）；② 验证调用 `inspect_video_window` / `segment_mask` / `interact_attribute` 后，`answer["evidence_coverage"]["watched_frames"]` 与 `answer["unseen"]` 精确反映已观察区间，不再出现“看过片段却声明 0 帧全片未看”。

**Acceptance Scenarios**:

1. **Given** 会话已绑定当前用户的视频且具备视觉模型配置，**When** `build_session_turn_runner` 装配工具目录，**Then** `refer_window`、`reid_compare`、`interact_attribute`、`segment_mask` 与跨模态只读检索/语音检索/`get_evidence`/`get_claims` 均出现在 `assistant` 可调用工具中（受各自前提/开关控制，缺失权重返回 `capability_gap`，检索无索引返回 `service_unavailable`/`unavailable`）。
2. **Given** 用户调用 `reid_compare(subject_track_id, object_track_id, start_s, end_s)` 且开启本地 `siglip2` 或可注入 embedder，**When** 视频帧存在对应时刻与轨迹框，**Then** 工具从视频帧真实裁切对应目标图像块交由 `OpenReIDProvider` 比对，而非传入 `(None, None)`；若不存在真实框则明确返回 `crop_unavailable` / `reid_provider_unavailable`。
3. **Given** 一轮对话中 `SessionRuntimeAdapter` 成功观察了 `[2.0, 6.0]s` 共 8 帧（总长 20s），**When** `core.handle_turn` 返回用户响应，**Then** `answer["evidence_coverage"]["watched_frames"] >= 8`、`observed_windows` 包含 `[2.0, 6.0]`，且 `answer["unseen"]` 仅列出 `[0.0, 2.0]` 与 `[6.0, 20.0]`。

---

### User Story 2 - 案卷身份、问题类型路由、严格 ID 绑定与有界案卷视图回传（Priority: P1 · Phase A2）

同一调查会话内的多轮提问不再互毁历史：新独立目标会建立新根问题（显式追问则挂载 `parent_id`），绝不覆写未闭合旧问题的原文；切换视频附件会更新 `TaskContract.scope` 与 `evidence_policy`；不同题型（时间定位、唯一实体计数、动作次数归因、持有交接、强否定、机制因果、跨源关联）会路由到对应的 `evidence/policies.py` 政策；每次工具执行完立刻在 `_tool_response` 返回紧凑有界的 `dossier_view`（开放子问题、活跃/否证假设、实体摘要、被拒命题、覆盖缺口、预算余额）；若模型显式传了不存在的 `question_id` 或 `hypothesis_id`，会话返回明确绑定错误，不再静默挂错节点。

**Why this priority**: 没有正确的案卷身份和同步反馈视图，动态 `QuestionGraph` 就只剩一个被反复改名的占位节点，模型无法知道案卷已经发生变化，也就无法根据案卷修改下一步动作。

**Independent Test**: 使用 `core.handle_turn` 在同一 `conversation_id` 下连续运行：① 第 1 轮问“谁拿了包”（附 `video_a`）→ 第 2 轮新问“包是在第几秒消失的”（同视频）→ 第 3 轮明确追问“再放大看一下”→ 第 4 轮换附 `video_b`；断言旧问题原文不被改写、第 2 轮生成 `temporal_localization` 政策、第 3 轮挂在父问题下、第 4 轮 `contract.scope.source_ids == [video_b.id]`；并用单元/集成测试验证显式错误 `question_id` 触发 `unknown_question_id` 及 `_tool_response["dossier_view"]` 随工具推进反映修订号与状态迁移。

**Acceptance Scenarios**:

1. **Given** 会话第 1 轮已产生 `q_turn_1`（“谁拿了包”），**When** 第 2 轮用户提出新独立问题（“包是第几秒消失的”），**Then** `q_turn_1` 的 `text` 保持原样并被收敛归档（如 `cancelled` 附 `superseded_by_new_goal`），同时新增 `q_turn_2`（`parent_id=None`, `claim_types=("temporal_localization",)`），且前轮一次性交付需求不阻塞第 2 轮。
2. **Given** 模型调用工具时未提供 `question_id`，**When** `SessionRuntimeAdapter._request` 构造请求，**Then** 自动绑定到当前唯一活动 `required` 问题；**When** 模型显式传入不在活图中的 `question_id` 或不在当前假设集中的 `hypothesis_id`，**Then** 立即拒绝该调用并返回包含合法 ID 候选的双语 `unknown_question_id` / `unknown_hypothesis_id` 错误。
3. **Given** 工具执行成功并合入 `WorkingSet` revision `k`，**When** `_tool_response` 序列化返回给 `ReActAgent`，**Then** 响应顶层携带固定受限体积的 `dossier_view`（含 `working_set_revision`、`open_required_questions`、`active_hypotheses`、`falsified_hypotheses`、`entity_summary`、`rejected_claims`、`coverage_gaps`、`budget`）。

---

### User Story 3 - 确定性案卷归约器（Reducer）、`EntityRegistry` 接线（`043 T186`）与可寻址轻量句柄（Priority: P1 · Phase B）

每当感知工具（检测、跟踪、开放指称、外观 ReID、交互归因、掩码、几何测量）产生已接受的观测或测量，确定性平台归约器（`WorkingSetReducer`）自动将轨迹与实体记录归约进 `WorkingSet.entity_graph`（接通 `EntityRegistry`，关闭 `043 T186`：`detection_count` / `unique_tracklet_count` / `candidate_entity_count` / `unique_entity_count` 四口径严格分离，实体边界框只来自感知产出，严禁模型编造无框实体），同时更新覆盖立方体与缺口摘要。后续调用 `zoom`、`segment_mask`、`interact_attribute`、`reid_compare` 可直接传入上轮产出的轻量句柄（如 `track_id` / `entity_id` / `frame_ref`），由工具自动完成 `xywh → xyxy` 转换与 ROI 扩框裁图。同时，经济预处理门面（`SessionCatalog.ready_for` + `ArtifactStore`）与声明式知识卡（`SkillUseRail`）进入热路径。四条反事实机制测试证明：不同观察确实改变了后续工具窗口、假设分叉与补证行为。

**Why this priority**: 这是“静态问答/机械重放”跨越到“像 Claude Code 一样基于工作区状态演化而改变行动（D2–D6）”的架构中枢——只有状态自动落盘成实体与句柄，模型才不需要在上下文里背坐标。

**Independent Test**: ① 用夹具构造“目标消失 → 倒回接触前 → 主假设被几何间隙反证 → 转追备选假设”的本地 HTTP `ReActAgent` 多步实验；② 四条反事实测试断言不同观察产生不同后续窗口/假设、复核失败只重查缺失区间、后端不可用切换方法；③ 验证 `check_session_architecture.py --wiring-only` 达成 `8/8` 全关键能力接线（`EntityRegistry` 缺口清零）。

**Acceptance Scenarios**:

1. **Given** `detect_window` 在 `[4.0, 8.0]s` 检出 2 条轨迹 `trk_001`、`trk_002`，**When** 观测被 `ToolObservationHook` 接受，**Then** Reducer 自动将轨迹与候选实体登记入 `WorkingSet.entity_graph`（含 `CountSemantics` 分离计数），并在下一次工具返回的 `dossier_view` 中露出这些句柄，无需模型调用额外记账工具。
2. **Given** 上轮 `WorkingSet.entity_graph` 已存在感知轨迹 `trk_001`（带 `xywh` 框），**When** 模型调用 `inspect_video_window(tool="zoom", target_handle="trk_001", ...)` 或 `segment_mask(target_handles=["trk_001", "trk_002"], ...)`，**Then** 平台自动解析句柄对应最近帧位置并转为合法 ROI 裁切（若句柄不存在则返回 `unknown_target_handle` 而不猜帧）。
3. **Given** 视频已存在由 `SessionBuild` 产出的 `ready` 目录 stage 与有效 `ArtifactStore` 指纹，**When** 在线工具检测/查找该窗口特征或字幕/语音时，**Then** 优先复用已校验的缓存产物（记录零重算），若指纹陈旧/缺失则诚实标注并按需触发增量计算。
4. **Given** `build_session_turn_runner` 启动且场景/领域存在已校验声明式 `SkillCard`，**When** 进入 `SessionRuntimeAdapter.run`，**Then** `SkillUseRail` 接收该领域知识卡（附带 `untrusted_source_notice` 与工具白名单过滤），在推理过程而非仅在结束标签中提供方法引导。

---

### User Story 4 - 环内命题提案（`claim.propose`）、去偏复核、记忆门槛与 `042` 真实基线对照（Priority: P1 · Phase C）

废除仅在回合结束时按句号拆分自由文本再猜引用的构造方式：模型在取证过程里通过 `propose_claim` 工具提出受控语义命题（绑定已接受的 `observation_id` / `measurement_id` / `tracklet_id` 与模型原话），轮末四层复核直接对命题池与未归类补充结论进行裁决；同时清除 `review_turn_evidence_graph` 中预设的 `answer_correctness="correct"`、`semantic_correct=True` 乐观先验，并统一 `bbox_gap` 与 `gap_scan.v1` 口径、将外层 ReAct/VLM 调用纳入 041 事前预算闸、将 `EvidenceUnit` 默认写入改为 `pending_review`（仅四层内容复核通过方才晋升 `approved`）。在工作树上实现 `scripts/eval_anchor.py`，复用统一 `handle_turn` → `InvestigationSession` 跑通 **MINERVA 12 题多维试点对照**（Agent vs 单帧 / 均匀抽帧 / 固定密帧基线，同模型同预算）。

**Why this priority**: 没有环内真实命题提案和去偏复核，“结构化推理”仍退化为事后包装；没有 `042` 同预算同模型对照，无法判断 Agent 循环比固定密帧到底带来了正收益还是负收益（G3 = UNMEASURED）。

**Independent Test**: ① 验证 `propose_claim` 拒绝引用未观测 ID，且复核在无模型或反对证据下不再受预设 `semantic_correct=True` 抬分；② 验证 `EvidenceUnit` 在任意命题被拒或未复核时严禁落为 `approved`；③ 用本地 HTTP stub / dry-run 对 `scripts/eval_anchor.py` 跑通主臂 + 三基线臂完整输出格式与护栏断言；并在配置好模型网关的环境实跑 MINERVA 12 题输出含全量失败与轨迹的对比报告。

**Acceptance Scenarios**:

1. **Given** 模型在调查中途调用 `propose_claim(statement_zh, statement_en, claim_type, evidence_ids, ...)`，**When** 所有 `evidence_ids` 属于本会话已接受观测/测量，**Then** 命题立即登记为未复核 `Claim`（`body_eligible=False`）并在 `dossier_view` 可见；轮末 `build_turn_evidence_graph` 优先消费这些结构化命题进入 `review_turn_evidence_graph`。
2. **Given** `review_turn_evidence_graph` 构造复核候选，**When** 内容复核器尚未执行或同模型同上下文运行，**Then** `ScoreInput` 中的待裁决先验保持中性未预判（禁止预写 `semantic_correct=True`），且 `independent` 层保持 `unsupported`。
3. **Given** 同一视频问题通过 `scripts/eval_anchor.py` 分别运行 `agent`、`single_frame`、`uniform`、`dense` 四臂，**When** 任务完成，**Then** 报告输出逐题准确度、拒答率、证据覆盖、Token 消耗与耗时对比，保留全部原始 041 轨迹与失败记录。

---

### User Story 5 - 多摄像头动态协同（`SubagentRail` 并入主链）与长时 Trace 增量归约（Priority: P2 · Phase D1）

消除 `core.py` 中 `len(videos) > 1` 回退旧 `_default_runner` `for-each` 旁路，并将 `SubagentRail` + `MultiSourceCoordinator` 与多源视频上下文装配进统一 `SessionRuntimeAdapter` / `PanoptesAgentRuntime`：父级调查在一号摄像头观察到线索（例如嫌疑人跨边界离场）后，能由同一 `ReActAgent` 动态签发受租户与父预算隔离的 `Subagent` 子调查请求去核查邻接摄像头对应时段，并安全合并未确认子图（`merge_source_graph`）；同时将 `ToolObservationHook._events()` 从 `after_seq=0` 全量扫描改为增量游标消费，消除长视频下的 $O(N^2)$ 退化。

**Why this priority**: 对标真实多机位侦查与 30–60 分钟长视频，不能停留在外层硬写 `for each` 各自跑完再合并，也不能让状态回放先于模型崩溃。

**Independent Test**: ① 多机位联动夹具测试：A 源观测产出方向线索 → 父 ReAct 调 `delegate_source_check` 经 `SubagentRail` 查 B 源窗口 → 子图作为 `suspected / body_eligible=False` 合入父图且共享唯一 `BudgetLedger`；② 越权请求未绑定租户的视频返回 404 语义隔离错误；③ 1K/10K 级 `TraceEvent` 增量消费压测验证单步耗时保持 $O(\Delta N)$ 有界。

---

### User Story 6 - 开放权重激活标定、独立双标数据集采标与跨领域验证（Priority: P3 · Phase D2）

在可选环境启用本地 `var/models/siglip2-base-patch16-224` ReID 后端并完善相似度校准说明（以及可选开放指称 sidecar）；完成 `043` 独立双标样本 `20 → 80` 例采集与 `T177` 统计样本量口径对齐；最终在不修改核心调查引擎代码的前提下，仅通过 `ScenarioPack + SkillCard` 在至少两个非交通领域（如体育/教学动作纠错与通用公共场所异常溯源）完成端到端通用性验证。

**Why this priority**: 先靠 Phase A–C 把内核逻辑与基线测准，再投入标注与重型感知权重扩展，避免在漏洞未堵之前把错误基准放大。

**Independent Test**: ① 启用本地 `PANOPTES_REID_BACKEND=siglip2` 验证真实图像 crop 向量比对端到端跑通；② `test_check_session_architecture.py` 守卫证明新增非交通领域 `SkillCard` + `ScenarioPack` 零改动核心源码即可运行通用调查与复核。

---

### Edge Cases

- **历史长会话兼容（Turn 1 两次入图 + 既有 `test_session_single_loop.py`）**：`core.handle_turn` 首次建库会连续调 `service.create` 与 `service.turn`。仅当上轮已存在有效会话且新轮目标文本或视频集合确实变更时，才新建根/子问题并归档被取代的旧 root；首轮双段初始化或完全相同的幂等重试保持 `q_turn_1` 身份连续。
- **跨摄像头同一对话缩窄 vs 完全换片**：对话从 `[cam_a, cam_b]` 缩小到 `[cam_a]` 时，允许保留同 `investigation_id` 并更新 `TaskContract.scope` 到 `[cam_a]`；切换至完全无交集的视频 `[cam_c]` 时，必须在 `TaskContract.scope` 中切换新源，使旧视频绑定问题的阻塞解除并清空失效帧覆盖，防止把旧片当新片证据。
- **未知 `question_id` 与真实模型容错**：工具 schema/提示明确说明“省略 `question_id` 默认绑定当前主问题”；一旦模型显式传入不认识的字符串（如自造 `"q_fake_1"`），必须拒绝该单次调用并返回当前允许的真实 ID 清单，以便同一 `ReActAgent` 下一轮自动纠正。
- **句柄越界或跨视频借框**：模型尝试用 `track_id="trk_from_video_a"` 去裁切 `video_b`，或句柄尚未经过感知落地时，立即返回 `unknown_target_handle` / `handle_source_mismatch`。
- **并发与超限**：`WorkingSetReducer` 只写当前 `expected_working_set_revision` 且经同一 `WorkingSet` CAS 链，迟到并发工具回调沿 `late_rejected` 隔离审计，绝不污染活图实体账本。

---

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001 (Wing A 在线装配)**: `PanoptesAgentRuntime._make_tools` MUST 将 `refer_window`、`reid_compare`、`interact_attribute`、`segment_mask` 正式注册入可执行 `tools` 字典（按视觉/视频前置启用），保持缺失外部模型时明确 `capability_gap`。
- **FR-002 (真实 ReID 裁片与覆盖同步)**: `reid_compare` MUST 从真实视频帧及轨迹/检测框抽取图像 crop 送入 `OpenReIDProvider`（禁止再传 `(None, None)`）；`interact_attribute` 与 `segment_mask` MUST 同步更新 `WorkingSet` 覆盖 delta。
- **FR-003 (只读检索与会话证据开放)**: `ROLE_TOOLS["assistant"]` 与 `_make_tools` MUST 暴露租户隔离的跨模态/文档/ASR 只读检索与会话证据查询能力（`search_videos_by_text`、`search_videos_by_image`、`search_task_artifacts`、`search_speech`、`get_evidence`、`get_claims`），无索引或无 ASR 产物时明确报 `service_unavailable` / `unavailable`。
- **FR-004 (用户侧覆盖真相一致性)**: `core._reply_from_runtime` 与 `core._a2_answer_from_react` MUST 从 `WorkingSet.coverage_cube`（`records` / `partitions` / `timestamps`）精确计算用户可见的 `watched_frames`、`observed_windows`、`unseen` 与 `not_fine`，禁止用空地图覆盖或仅凭摘要正则反推已看帧数。
- **FR-005 (案卷多目标与问题政策路由)**: `_infer_session_claim_types` MUST 映射 `temporal_localization`、`unique_entity_count`、`action_count_attribution`、`holding_handover`、`negative`、`mechanism`、`cross_source_association`、`scene_attribute` 至 `evidence/policies.py` 规范策略，不再默认锁死 `scene_attribute`。
- **FR-006 (不覆写问题身份与换片 scope 更新)**: `_session_graph` MUST NEVER 改写已有 `QuestionNode.text`；明确追问挂载新子节点（带 `parent_id`），独立新目标新建根问题并显式归档被取代的前序未闭合根问题。`_session_contract` 在附件 `videos` 集合变化时 MUST 更新 `scope.source_ids` 与 `evidence_policy`，并隔离一次性交付需求不阻塞后续轮次。
- **FR-007 (严格 ID 绑定)**: `SessionRuntimeAdapter._question_id` 与 `_request` 对省略 `question_id` 绑定当前活动必需子问题，对显式传入的未知 `question_id` 或 `hypothesis_id` MUST 拒绝并返回含合法 ID 清单的 `InvocationError`（禁止静默猜成第一个问题）。
- **FR-008 (工具返回有界案卷视图)**: `SessionRuntimeAdapter._tool_response` MUST 附带紧凑有界的 `dossier_view`（含 `working_set_revision`、开放/已闭子问题、假设与否证状态、实体摘要、被拒 Claim、覆盖缺口摘要与预算余量），严格受大小限制。
- **FR-009 (确定性状态归约器 Reducer)**: 每次接受的感知观测/测量经同一 `ToolObservationHook` 必须由确定性 `WorkingSetReducer` 自动同步更新 `WorkingSet` 中的 `entity_graph` / 覆盖与缺口摘要，不依赖模型手工调用更新工具。
- **FR-010 (实体台账接入 `043 T186`)**: `EntityRegistry` MUST 接入 `WorkingSet.entity_graph`，保持 `detection_count`、`unique_tracklet_count`、`candidate_entity_count` 与 `unique_entity_count` 分离；实体边界框只能源自感知观测，严禁模型直接断言无几何实体或直接输出未派生计数。
- **FR-011 (可寻址轻量句柄)**: 工具层 MUST 支持通过感知产生的 `track_id` / `entity_id` / `frame_ref` 作为轻量目标句柄执行 `zoom`、`segment_mask`、`interact_attribute` 与 `reid_compare`，由平台负责跨坐标系（`xywh → xyxy`）转换与 ROI 扩框裁图。
- **FR-012 (经济预处理与知识先验入环)**: 在线观察/检测热点 MUST 查询 `SessionCatalog.ready_for` 与 `ArtifactStore` 复用有效衍生产物；`build_session_turn_runner` MUST 将适用的声明式 `SkillCard` 注入 `SkillUseRail` 供推理全过程使用（同时保持 `untrusted_source_notice` 边界）。
- **FR-013 (反事实动态工作流验收)**: 系统 MUST 通过四条确定性反事实集成验证：① 不同中间观测引起不同下一窗口/假设路径；② 假设被证伪引起完成轨拦停与预算转向；③ 部分命题复核拒绝引起靶向 `[VERIFICATION_REOPEN]`；④ 权重/工具不可用引起安全方法替换与诚实降级。
- **FR-014 (环内命题提案 `propose_claim`)**: 提供受控会话工具 `propose_claim`，允许模型在侦查途中提交绑定已接受观测/测量/句柄与原话的候选 Claim；`build_turn_evidence_graph` 优先消耗已提出命题再补全未覆盖结论，减少事后拆句猜测。
- **FR-015 (复核去偏、口径统一、事前预算与记忆门)**:
  - `review_turn_evidence_graph` MUST NOT 预设 `answer_correctness="correct"` 或 `semantic_correct=True`；同模型同上下文严格维持非独立；
  - 统一在线 `measure_gap_window` 与 `tools/measure.py` 的 `gap_scan.v1` 口径；
  - 将外层 ReAct 模型调用与工具内 VLM 调用统一纳入 `041` 预算控制；
  - `EvidenceUnit` 默认写为 `pending_review`，仅在全部主命题四层内容复核通过且引用可达后才允许晋升 `approved`。
- **FR-016 (`042` 统一锚点基准跑者)**: 在工作区实现 `scripts/eval_anchor.py`，复用唯一入口 `core.handle_turn` → `InvestigationSession`（绝不走退役 `run_once`），支持同一模型/预算下执行 `agent`、`single_frame`、`uniform`、`dense` 对照臂并保存全量原始 041 轨迹与失败记录。
- **FR-017 (多摄像头动态父子协同)**: 移除 `core._default_runner` 中 `len(videos) > 1` 旁路，并在 `SessionRuntimeAdapter` 与 `PanoptesAgentRuntime` 挂载 `SubagentRail` + `MultiSourceCoordinator`，使单次父会话可根据一线索动态切分预算查另一 authorized 摄像头，合入未确认子图并严格隔离越权访问。
- **FR-018 (增量 Trace 消费)**: `ToolObservationHook._events` MUST 以持久化/内存游标仅消费 `after_seq > last_seq` 的新增事件并维护增量投影缓存，满足长视频 1K–100K 事件集 $O(\Delta N)$ 增长上限。
- **FR-019 (架构、分发与安全门保持全绿)**: 所有重构与新增工具 MUST 不改变 `core.handle_turn` 分发结构（`dispatch_fingerprint.py --check` 通过）、不新增静态 Planner / 第二 Write Store / 核心领域词硬编码（`check_session_architecture.py --check --tree WORKTREE` 通过）、保持双语完整（`check_i18n.py --check`）与零凭证泄露（`check-secrets.sh`）。

### Key Entities

- **`DossierView`（有界案卷视图）**: 每次工具返回及 `TaskPlanningRail` 共享的轻量投影，包含当前 `working_set_revision`、当前源列表、开放 `required` 问题、活跃/已否决假设、已登记实体/轨迹句柄摘要、被拒或待补证 Claim 列表、粗糙/失败/未看覆盖空洞与剩余预算。
- **`WorkingSetReducerDelta`（确定性归约增量）**: 平台根据 `Observation` / `Measurement` / `CoverageDelta` 自动产出的实体、轨迹、计数口径（`CountSemantics`）与句柄映射更新，经 CAS 写入同一 `WorkingSet`。
- **`TargetHandle`（可寻址轻量视觉句柄）**: 由感知观测生成的跨轮可引用标识（`handle_id` = `tracklet_id` / `entity_id` / `observation_frame_ref`、`source_id`、`t`、`bbox_xywh`、`label`、`method`），供后续放大、分割、交叉比对与提案绑定复用。
- **`ClaimProposal`（环内语义提案）**: 模型在侦查进行中提出的原子化陈述与支持/反对引用，在进入正文前必须经历四层无偏复核。

---

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001 (在线工具带零悬空)**: `ROLE_TOOLS["assistant"]` 声明的所有视频调查工具 100% 在 `_make_tools` 注册并可经 `SessionRuntimeAdapter` 执行（或返回结构化 `capability_gap`）；`check_session_architecture.py --wiring-only` 达到 `8/8`（含 `043 T186` `EntityRegistry`）。
- **SC-002 (覆盖真相零倒挂)**: 在观测过至少 1 个合法视频帧窗口的多轮集成测试中，用户返回 `answer["evidence_coverage"]["watched_frames"]` 与 `WorkingSet.coverage_cube` 实际已观测帧数完全一致，不得出现已看帧后仍报全片未看。
- **SC-003 (多轮案卷身份完整度 100%)**: 跨目标问答（不覆盖前序 `QuestionNode.text`）、明示追问（准确挂载 `parent_id`）、视频切换（`TaskContract.scope.source_ids` 同步新片源）与错 ID 拒答测试 100% 通过。
- **SC-004 (4 项反事实动态工作流门通过)**: 4 个反事实集成实验（观测分叉、假说证伪转向、复核打回定点补证、缺失后端替代降级）在真实 `openjiuwen.ReActAgent` 本地 HTTP 闭环下 100% 通过。
- **SC-005 (增量语义提案与记忆门防穿透)**: 未经过四层内容复核与可达引用校验的 `EvidenceUnit` 被复用门拦截率为 100%；`review_turn_evidence_graph` 默认不再向评判传预填 `semantic_correct=True`。
- **SC-006 (长时状态消费线性化)**: 在 `1,000` 与 `10,000` 条 041 TraceEvent 压力测试下，`ToolObservationHook` 单次增量投影不随总事件数呈二次增长。
- **SC-007 (`042` MINERVA 12 题真实对照 `[provisional]`)**: 使用统一 `handle_turn` 完成 `agent` vs `single_frame` / `uniform` / `dense` 四臂对照并留存全量 041 轨迹、媒体哈希与失败案例（当前无配置模型网关，保持 `[provisional]` 待实网跑出）。
- **SC-008 (`043` 独立双标 GT 质量 `[provisional]`)**: 先完成 20 例独立双标再扩至 80 例并收敛 `T177` 统计学样本量门禁后，再评估 `SC-008/009`（当前保持 `[provisional]`）。
- **SC-009 (多机位动态协调)**: 父会话跨授权视频调度 `SubagentRail` 并隔离未授权访问 100% 通过。
- **SC-010 (跨领域零内核改动)**: 在不改动核心循环与工具注册框架的条件下，通过新增 `ScenarioPack + SkillCard` 跑通至少 2 个非交通领域的端到端演示或回归用例。

---

## Assumptions

- 默认本地开发/测试环境可能未配置外部大模型网关或重型开放词汇 sidecar 权重（`var/panoptes.db` 当前为空档案），因此所有机制与反事实测试均首先在无伪造、可离线/本地 HTTP 运行的集成测试下通过；真实云端准确率结论必须在另行配置模型档案的验收环境中补齐实测产物后再申报。
- 所有新增或变更代码严守核心安全与架构约束（密钥不落盘、租户/用户双键隔离、中英双语同期补全、`check_session_architecture.py` + `dispatch_fingerprint.py` 无违规漂移）。
- **FR-023 (在线错误透明与前端案卷工作台 Live 接线)**: 当 `session_turn_runner` 装配失败且 `context["session_runtime_error"]` 非空时，`core.handle_turn` MUST 保留真实原因码（如 `model_url_blocked` / `no_model` / `sdk_unavailable`）并输出双语排查说明，禁止覆写为泛化 `capability_gap`；`/api/agent/chat` MUST 在返回与持久化载荷保留 `investigation_id` / `session_run_id` / 有界 `dossier_summary`；`GET /api/agent/runs/{run_id}/trace` MUST 支持由 `plan.session_trace_id` 投影 041 只读轨迹；前端对话页（`web/app/views/chat.js`）与勘查页（`web/app/views/investigations.js`）MUST 只读挂载 `createSessionWorkbench`（`/api/investigation-sessions/*`），不在前端重算覆盖、预算或实体台账。
