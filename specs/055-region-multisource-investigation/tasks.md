---
description: "Task list for 055 region multisource investigation implementation"
---

# Tasks: 区域多路视频联合勘查与异常融合（055-region-multisource-investigation）

**Input**: Design documents from `/specs/055-region-multisource-investigation/`
**Prerequisites**: [plan.md](plan.md)、[spec.md](spec.md)（7 US / 32 FR / 9 SC）、[research.md](research.md)（R1–R12）、[data-model.md](data-model.md)（V35）、[contracts/](contracts/)、[quickstart.md](quickstart.md)
**Tests**: 包含——规格明确要求契约测试（SC-001）、fixture 门（SC-005）、门禁（FR-031/SC-009）；沿仓库 pytest 分层惯例。
**Organization**: 按用户故事分组，每故事可独立实现/测试/交付。

## Format: `[ID] [P?] [Story] Description`

- **[P]**: 可并行（不同文件、无未完成依赖）
- **[Story]**: 所属用户故事（US1–US7）；Setup/Foundational/Polish 无故事标签
- 每个任务含确切文件路径

## Path Conventions

单项目：`src/panoptes/`（后端）、`web/`（零构建前端）、`tests/`（unit/contract/integration/regression）、`scripts/`（门禁/评测）于仓库根。迁移框架 `src/panoptes/platform/migrations.py`（`_needs` 逐版本判定，V35 按 V30/V34 模板）。

---

## Phase 1: Setup（共享基础设施）

**Purpose**: V35 迁移、双语术语、effort 投影维度、事件模型加法——多故事共享前置。

- [X] T001 [P] V35 迁移：新增 6 表 DDL + apply 块（region_groups / region_group_cameras / region_topology_edges / camera_clock_calibrations / region_fused_events / region_event_corroborations，两端 sqlite/postgresql，字段/索引见 data-model.md §1/§6）in src/panoptes/platform/migrations.py
- [X] T002 [P] 区域/机位/时钟/融合/案卷双语术语成对新增（STRINGS key:(zh,en) + 前端 registerDict）in src/panoptes/i18n/strings.py + web/app/i18n.js
- [X] T003 [P] EffortProfile 加法投影维度 max_parallel_children（medium=1/high=2/max=4，仅投影非执行分支，R3）in src/panoptes/agent/effort.py
- [X] T004 [P] Event v4 to_v4 加法 camera_id/zone/region_group（旧消费者降级）+ 新区域事件类型登记 EVENT_TYPES 与 SAFE_PAYLOAD_KEYS（R5）in src/panoptes/models/event_v4.py + src/panoptes/agent/run_events.py

---

## Phase 2: Foundational（阻塞前置）

**Purpose**: 区域存储访问、真实 SourceSpec 元数据、架构守卫——US2–US7 的前置（US1 仅需 Setup 即可开始）。

**⚠️ CRITICAL**: US2–US7 须待本阶段完成；US1 可在 Setup 后独立开始。

- [X] T005 区域 repo CRUD 助手（region_groups/edges/calibrations/fused_events/corroborations，tenant_id+user_id 双收窄、跨用户/不存在同形 404、软删）in src/panoptes/platform/repo.py（依赖 T001）
- [X] T006 SourceSpec 真实元数据填充：camera_id 读 videos 行、timebase 读媒体实测 TimeBase（替换 core.py:1464-1465 伪造 tb_{video_id}/legacy-unverified）、clock_offset 读 V35 标定；未知 offset_s=null（R4）in src/panoptes/agent/core.py + src/panoptes/agent/session/multisource.py（依赖 T001/T005）
- [X] T007 [P] 架构守卫单测：断言 region_fusion/子会话接线不声明第二权威 Writer/RunStore/Planner、不触碰 dispatch 冻结符号（check_session_architecture.py:66-80）in tests/unit/session/test_region_architecture_guard.py

**Checkpoint**: 基础就绪——US1 可独立交付；US2–US7 可开始。

---

## Phase 3: User Story 1 - 多视频统一入口与会话继承 (Priority: P1) 🎯 MVP

**Goal**: 聊天一次附 ≤8 路同区域视频进同一会话；追问继承集合；缩窄/换片正确更新；监测/统计逐源分发不取首段。

**Independent Test**: 附 4 路（2 短+2 长）问区域问题 → scope 含 4 源、逐源覆盖声明；追问继承 4 路；缩到 2 路同会话更新；换无交集新集清空失效覆盖；10 路显式声明未提交；monitoring 逐源 fan-out；他人/不存在 ID 同形 404（quickstart §2）。

### Tests for User Story 1

- [X] T008 [P] [US1] 契约测试：多视频入口/继承集合/缩窄/换片/N>8 声明/monitoring 逐源分发/同形 404 in tests/contract/test_chat_multisource.py

### Implementation for User Story 1

- [X] T009 [US1] 跨轮继承集合化：_last_conversation_video_id 返回有序集合 + 加法 context_video_ids（保留 context_video_id 单值兼容 app.py:1008-1009）in src/panoptes/platform/agent_api.py（依赖 T008）
- [ ] T010 [US1] superpod/statistics/monitoring 三分支逐源 fan-out（每源本路 zones/参数、独立任务、_record_flow_run plan.scope 逐源）或缺参数源 capability_gap；移除 video_ids[0] 静默取首段（agent_api.py:1248/1325/1386）in src/panoptes/platform/agent_api.py（依赖 T008）
  - **058 P0-E 诚实修正**：实际仅实现「多视频→capability_gap 拒绝 + 移除静默取首段」（agent_api.py:1395），**逐源 fan-out 未实现**，原 [X] 夸大。多视频联合分析统一走 A4 investigate 合规会话路径（058 P0-D）。fan-out 留后续。
- [X] T011 [US1] 异步延迟分支多视频支持：_maybe_defer_chat_investigation 的 len(video_ids)==1 限制（agent_api.py:449）扩展为按源集合判定；_accept_async_chat_run 落 running 记录沿用 in src/panoptes/platform/agent_api.py
- [X] T012 [US1] 会话范围随视频集合变化更新 scope.source_ids+evidence_policy + 根问题归档 + 失效帧覆盖清空（046 FR-006，service.py:909-910 create 校验）；SubagentRail.authorized_source_ids 随 scope 更新 in src/panoptes/agent/core.py + src/panoptes/agent/session/service.py（依赖 T006）
- [X] T013 [P] [US1] 前端多附件：fileInput 加 multiple（chat.js:388）、attach 数组（649 files[0]）、targetVideoIds 多 id 构造（1577-1581）；复用 conversationVideos 作区域选择器 in web/app/views/chat.js
- [X] T014 [US1] 逐源覆盖渲染 + N>8 未提交声明 UI（双语，unsubmitted_sources）in web/app/views/chat.js（依赖 T013）
- [X] T015 [US1] 集成测试：多视频会话继承/缩窄/换片端到端（本地会话 4 路）in tests/integration/test_chat_multisource_session.py（依赖 T009-T012）

**Checkpoint**: US1 独立可用——聊天多路入口 + 会话继承交付（MVP 第一增量）。

---

## Phase 4: User Story 2 - 真实跨源子勘查（去桩）与线索驱动协同 (Priority: P1) 🎯 MVP

**Goal**: investigate_source 真实子调查（同一会话内核 + 租约 + 父子轨迹）；子结论 suspected 合入经复核晋升；越权/预算不足/失败诚实拦截。

**Independent Test**: 父观察 A 路线索 → investigate_source(B,窗口,子问题) → 真实工具轨迹 + 覆盖增量 + 父子链接；子结论初始 suspected/body_eligible=False；越权 404；子预算≤父剩余×0.5；子失败进覆盖缺口；跨源借框拒绝（quickstart §3）。

### Tests for User Story 2

- [X] T016 [P] [US2] 契约测试：investigate_source 真实执行/租约预算/合并三态/越权 404/预算耗尽 429/handle_source_mismatch in tests/contract/test_investigate_source_real.py

### Implementation for User Story 2

- [X] T017 [US2] 扁平工具 args → NextSourceRequest 入口适配（补全 question_id/window/why/estimated_usage/idempotency_key，模型面扁平 schema 不变保指纹，R2 最高风险）in src/panoptes/agent/agent_runtime.py（依赖 T006/T016）
- [X] T018 [US2] 真实子执行器替换 4 帧空图桩（agent_runtime.py:5115-5120）：构造子 InvestigationSession（service.create parent_investigation_id + 同一 build_session_turn_runner），返回 {evidence_graph,failed_ranges,cost_entries}；禁复用 multi_video plain ReAct runner in src/panoptes/agent/agent_runtime.py + src/panoptes/agent/session/service.py（依赖 T017）
- [X] T019 [US2] parent_graph 传父图使 merge_source_graph 真实执行（桩传 None 空转）；沿用 execute_and_merge 强制 confirmed→suspected/body_eligible=False；冲突双方保留 in src/panoptes/agent/harness/rails/subagent_rail.py + src/panoptes/agent/agent_runtime.py（依赖 T018）
- [X] T020 [US2] MultiSourceCoordinator 轮 setup 实例化（service.multisource，今天零生产调用）使 handler 替换在 adapter.run 构建工具目录前生效；select_next 依赖链 in src/panoptes/agent/session/multisource.py + src/panoptes/agent/session/runtime.py（依赖 T017）
- [X] T021 [US2] multi_reply 通电：SessionRuntimeResult 加法字段 + _coerce_turn_result 透传（service.py:1601-1619 今天丢弃）+ coordinator 路径生产者（core.py:2612-2614 读点）in src/panoptes/agent/session/runtime.py + src/panoptes/agent/session/service.py + src/panoptes/agent/core.py（依赖 T020）
- [X] T022 [US2] 子成本隔离：独立 investigation_id/ledger + _COST_COLLECTOR contextvar（禁共享 scope.cost_entries）；租约 token 上限按 budget_fraction 缩放（subagent_rail.py:91-92 今天透传）；cost_entries 经 ExecutionOutcome 上报父账本 041 一次性消费；未知维度 null in src/panoptes/agent/agent_runtime.py + src/panoptes/agent/harness/rails/subagent_rail.py（依赖 T018）
- [X] T023 [US2] 子工具集按源 scene_policy 收窄 + 句柄解析逐源传 expected_source_id（handle_source_mismatch 拒绝跨源借框，handles.py:102-103）in src/panoptes/agent/eyes_tools.py + src/panoptes/agent/session/handles.py
- [X] T024 [P] [US2] 集成测试：跨源子勘查（本地 HTTP 模拟模型 + 2 路真实视频，真实工具轨迹/租约/合并/404/成本隔离）in tests/integration/test_cross_source_child.py（依赖 T018-T023）

**Checkpoint**: US1+US2 交付——真实联合勘查（线索驱动跨源核查）通电，MVP 核心完成。

---

## Phase 5: User Story 3 - 有界并行执行与 N×30min 真实基线 (Priority: P1)

**Goal**: N 路子勘查有界并发（effort 投影）；每源预算隔离合计不超父；短/长分桶独立投影；建立 4×30min 真实网关基线 + 串行对照。

**Independent Test**: 4 路含 long_30m high 实跑 → 实际并发≤投影上限、排队可审计；逐源六分区覆盖完整；父+子成本双账无串账；墙钟≤投影预算；对串行提速≥1.5×（provisional）；同指纹缓存复用命中声明（quickstart §4）。

### Tests for User Story 3

- [X] T025 [P] [US3] 单测：max_parallel_children 投影（medium=1/high=2/max=4）+ 实际并发≤上限 + 并行成本无串账（051 隔离回归）in tests/unit/test_region_parallel_budget.py

### Implementation for User Story 3

- [X] T026 [US3] A4 串行 for-each（investigation.py:382-394）替换为 asyncio.Semaphore(max_parallel_children) 下有界 gather；保留 MAX_CHILDREN=8 + skipped 显式声明；窗口级并行复用会话两阶段 _dispatch_parallel in src/panoptes/agent/investigation.py + src/panoptes/agent/session/multisource.py（依赖 T003/T018/T025）
- [X] T027 [US3] 每源 effort 分桶独立投影（各源 duration 各调 project_effort_profile）+ 区域墙钟=逐源投影之和/并行折减 + 成本双账（模型+本地，未知 null）in src/panoptes/agent/effort.py + src/panoptes/agent/core.py（依赖 T026）
- [X] T028 [US3] 子勘查 frame_cache.make_key 显式携带七项指纹（timebase_version/model_profile_id/criteria_version/prompt_version）+ CacheLookup 命中声明落 041 trace；不宣称冷建档复用（047）in src/panoptes/agent/agent_runtime.py + src/panoptes/media/frame_cache.py
- [X] T029 [US3] 平台任务 fan-out 排队投影：task_concurrency=1/tenant=2 默认计入区域墙钟；基线调参文档化（非静默）in src/panoptes/platform/config.py + src/panoptes/platform/agent_api.py
- [X] T030 [P] [US3] 基线脚本：N×30min（≥4 路≥1 路≥1800s）墙钟/调用/token/CPU 秒/覆盖分项建账 + 串行对照 + provisional 标记 in scripts/eval_region_baseline.py（依赖 T026/T027）
- [ ] T031 [US3] 真实网关基线实跑（effort=high，异构双档案）+ 串行对照 + 覆盖分项落 validation（缺网关/素材标 BLOCKED 诚实）in specs/055/validation.md（依赖 T030） **【BLOCKED：需≥4路≥1800s本人素材+真实网关；脚本就绪 exit 2 无伪造】**

**Checkpoint**: US3 交付——有界并行可审计 + N×30min 真实基线（provisional）。

---

## Phase 6: User Story 4 - 区域元数据登记与时钟对齐 (Priority: P2)

**Goal**: N 路登记为区域（相机组）；时钟偏移人工/锚点登记；拓扑通行边登记；墙钟对齐时间线三态；未知≠0；修正触发 stale 零重解码。

**Independent Test**: 4 路带 capture_time → 墙钟三口径误差<0.1s；1 路缺元数据 → unknown±窗口显式声明；A→B 通行 8s 边 → reachability possible/rejected/unknown+trace；修正偏移 → 时间线/候选零重解码重算 + 版本更新（quickstart §5）。

### Tests for User Story 4

- [X] T032 [P] [US4] 单测：对齐三态/未知 offset_s=null≠0/拓扑门控（无边 unknown 非 rejected）/修正 stale 传播 in tests/unit/test_region_clock.py
- [X] T033 [P] [US4] 契约测试：regions API 组/边/标定 CRUD/时间线/reachability/双收窄 404/unknown 标定 422 in tests/contract/test_regions_api.py

### Implementation for User Story 4

- [X] T034 [US4] regions_api 区域相机组 CRUD（name 双语成对、成员 video_id 本人 404 校验、软删）in src/panoptes/platform/regions_api.py（依赖 T005/T033）
- [X] T035 [US4] 时钟标定登记（manual/anchor 来源、ClockOffset 复用、unknown⇒offset_s null 422 校验、measured 锚点可追溯、supersedes 链）in src/panoptes/platform/regions_api.py + src/panoptes/agent/loop/camera_topology.py（依赖 T034）
- [X] T036 [US4] 拓扑通行边登记 + reachability 门控端点（CameraEdge 复用、禁自环 422、未登记边 unknown）in src/panoptes/platform/regions_api.py（依赖 T034）
- [X] T037 [US4] 墙钟时间线投影：逐源唯一 TimeBase（三源校准）+ 对齐三态 + 缺 capture_time 显式「未做墙钟对齐」声明；禁跨源混用时基 in src/panoptes/agent/session/region_timeline.py（依赖 T006/T035）
- [X] T038 [US4] 时钟/拓扑修正 → 依赖 FusedRegionEvent stale=true/version+1 + 零重解码重算（已固化轨迹产物上重算，不改写历史审计）in src/panoptes/agent/session/region_fusion.py + src/panoptes/evidence/memory.py（依赖 T035/T036）
- [X] T039 [US4] videos 相机元数据 ingest 写入打通（PATCH 既有；indexer 不再写空，R10 写侧）in src/panoptes/platform/agent_api.py + src/panoptes/retrieval/indexer.py
- [X] T040 [P] [US4] 前端区域登记页（组/机位/拓扑边/时钟标定表单，零构建，双语，导航入口）in web/region.html + web/app/views/region.js

**Checkpoint**: US4 交付——区域元数据 + 墙钟对齐地基（融合前置）。

---

## Phase 7: User Story 5 - 区域事件融合与区域案卷输出 (Priority: P2)

**Goal**: 确定性归约器消费两轨输入，按去重键+墙钟重叠+拓扑可达判定合并/独立，按独立性计佐证，输出双语区域案卷。

**Independent Test**: 合成双路同事件 → 1 融合事件+2 独立佐证；独立事件不合并；副本 → 佐证计数 1+非独立声明；缺三元组 → 只进局限；案卷含逐源覆盖/区域缺口/成本双账双语（quickstart §6）。

### Tests for User Story 5

- [X] T041 [P] [US5] 单测（确定性 fixture 门）：同事件去重/独立不合并/副本非独立/缺三元组只进局限/未知对齐禁 confirmed/跨机位 occupancy 不求和/level 不跨机位比较/model_calls=0 in tests/unit/test_region_fusion.py

### Implementation for User Story 5

- [X] T042 [US5] 融合归约器两轨输入（测量轨 ledger.json/station.json + 语义轨有界子案卷）+ 去重键 (camera_id,subject_key,event_type) + 墙钟重叠（对齐感知）+ 拓扑可达门（rejected 不合并、unknown 带声明）；零模型调用 in src/panoptes/agent/session/region_fusion.py（依赖 T007/T037/T041）
- [X] T043 [US5] subject_key 跨源可比性分类（track_local/zone_region/appearance_candidate）+ 独立性计数（content_hash/independence_group 去重，副本非独立声明）in src/panoptes/agent/session/region_fusion.py（依赖 T042）
- [X] T044 [US5] confirmed 证据门（测量 OR ≥2 独立佐证 + 模型原话 + 三元组）+ 结论三态 + 缺三元组 body_eligible=false 只进局限 + 禁身份结论（candidate_only）in src/panoptes/agent/session/region_fusion.py（依赖 T043）
- [X] T045 [US5] 融合事件 V35 落库（region_fused_events + region_event_corroborations，双收窄）in src/panoptes/platform/repo.py + src/panoptes/agent/session/region_fusion.py（依赖 T005/T044）
- [X] T046 [US5] RegionDossier 只读投影（墙钟时间线+融合事件+跨源候选+逐源六分区覆盖+区域缺口/未解释时段+局限+成本双账，双语；artifact JSON + working_sets V30，不建第二事实源）in src/panoptes/agent/session/region_fusion.py + src/panoptes/agent/investigation.py（依赖 T045）
- [X] T047 [US5] dossier_summary 加法区域计数 + investigate/A4 dossier 加法字段（不新造第二套 dossier 存储）in src/panoptes/platform/agent_api.py + src/panoptes/agent/investigation.py（依赖 T046）
- [X] T048 [P] [US5] 前端区域案卷视图（墙钟时间线/融合事件/覆盖/成本双账渲染；investigate 改 202+轮询替代 120s 同步；dossier.html 升格进 WORKSPACE_NAV）in web/app/views/dossier.js + web/dossier.html + web/app/shell.js
- [X] T049 [US5] 集成测试：合成双路融合端到端（同事件/独立/副本/缺三元组 → 案卷正确性 + 可追溯率 100%）in tests/integration/test_region_fusion_e2e.py（依赖 T042-T047）

**Checkpoint**: US5 交付——区域级异常分析最终交付物（区域案卷）。

---

## Phase 8: User Story 6 - 跨源候选关联与区域检索/记忆 (Priority: P3)

**Goal**: 跨源外观候选（恒候选非身份）；检索 camera/site 过滤 + ingest 元数据写入；memory_recall 会话工具（代际门+撤回过滤）；撤回传播。

**Independent Test**: 双路外观+向量 → 余弦≥0.6 且拓扑可达 → 候选（非身份），缺向量 skipped；按 site_id 检索只返回本区域（双收窄）；撤回跨源结论 → 后续检索/勘查标 stale（quickstart §7）。

### Tests for User Story 6

- [X] T050 [P] [US6] 单测：reid 候选 candidate_only/identity_claim=False/calibrated=False、缺向量 skipped/embedding_unusable、拓扑 rejected excluded、低于 0.6 skipped in tests/unit/test_reid_candidate.py
- [X] T056 [P] [US6] 契约测试：检索 camera_ids/site_ids 过滤（SearchFilters extra=forbid 加法）+ memory_recall 会话工具代际门/撤回过滤/双收窄 in tests/contract/test_retrieval_region_filter.py

### Implementation for User Story 6

- [X] T051 [US6] reid_compare 会话工具注册（复用 camera_topology.reid_candidates，多视频会话 keep，恒候选非身份）in src/panoptes/agent/agent_runtime.py（依赖 T050）
- [X] T052 [US6] SearchFilters 加法 camera_ids/site_ids + list_records key→column 循环映射（列 V1 已存在）+ search.py 透传 + 区域分组 in src/panoptes/retrieval/models.py + src/panoptes/retrieval/repo.py + src/panoptes/retrieval/search.py（依赖 T056）
- [X] T053 [US6] indexer 写侧相机元数据修复（PackageVideo 加法 camera_id/site_id 或直查 videos 行；修 310/588 硬编码空 + 174/238 传播）+ 历史回填（backfill_missing/reindex_library）in src/panoptes/retrieval/indexer.py + src/panoptes/models/player_package.py（依赖 T039/T052）
- [X] T054 [US6] memory_recall 注册为会话工具（携带真实 index_version 代际门 fail-closed + not_withdrawn_sql 撤回过滤 + 租户/属主双收窄 + 记忆出处）in src/panoptes/agent/agent_runtime.py + src/panoptes/agent/memory_recall.py（依赖 T056）
- [X] T055 [US6] 撤回传播到区域融合结论 stale（withdraw_and_propagate 扫描区域案卷/融合事件，不改写历史审计）in src/panoptes/evidence/memory_withdraw.py + src/panoptes/agent/session/region_fusion.py（依赖 T045/T054）

**Checkpoint**: US6 交付——跨源候选 + 区域检索/记忆配套。

---

## Phase 9: User Story 7 - 多机位独立 GT 与评测闭环 (Priority: P3)

**Goal**: 多机位区域级独立双标 GT 协议 + 登记表；融合 vs 逐源 vs 无融合对照评测；T096 混合源重跑；GT 前质量指标 provisional。

**Independent Test**: GT 登记表 blocked 槽位诚实；评测跑者产出三组对照表；T096 road+rail 重跑通过（公路子事件存在、铁路不重复、合并态正确）（quickstart §8）。

### Implementation for User Story 7

- [X] T057 [P] [US7] 多机位独立双标 GT 协议 + 登记表（事件 P/R、每分钟误报、时间对齐误差、去重正确率、跨源关联命中；blocked 槽位诚实；gold 独立）in specs/055/gt/protocol.md + src/panoptes/eval/region/gt_registry.py
- [X] T058 [US7] 评测跑者：区域融合 vs 逐源独立 vs 无融合基线对照表（复用 eval/investigation 骨架，指标真实解析非硬编码，并列成本）in scripts/eval_region_baseline.py + src/panoptes/eval/region/score.py（依赖 T030/T046/T057）
- [ ] T059 [US7] T096 混合源（road+rail）真实重跑 + receipt（公路子事件存在、铁路事件不重复、合并态正确；替换 acceptance/README.md:15 不通过记录）in docs/upgrade-v2/evidence/acceptance/（依赖 T046/T058） **【BLOCKED：需真实网关+road&rail混合素材；离线fixture只验机制】**
- [X] T060 [US7] provisional 纪律门禁：GT 采标完成前所有准确率指标标 provisional、无达标宣称；自产 gold 只作回归 in src/panoptes/eval/region/score.py（依赖 T057/T058）

**Checkpoint**: US7 交付——评测闭环 + 验收债偿还（质量认证待独立 GT）。

---

## Phase 10: Polish & Cross-Cutting Concerns

- [X] T061 [P] 全门禁跑：dispatch_fingerprint --check / check_session_architecture --check（count_growth=0）/ check_i18n --check（missing=0）/ check-secrets.sh（0 命中）/ web/tools/smoke.py in scripts/
- [X] T062 [P] 文档更新：AGENTS.md 055 真实状态节（不夸大、provisional 纪律）+ docs/architecture.md 区域融合数据流 in AGENTS.md + docs/architecture.md
- [X] T063 注册表状态更新：055 规格完成→实现状态 + V35 已应用 + 变更日志 in specs/_registry/README.md
- [X] T064 quickstart.md 全场景验证跑（§1–§10）+ validation.md 收口（真实基线/T096/门禁证据，blocked 诚实）in specs/055/quickstart.md + specs/055/validation.md
- [X] T065 [P] 父上下文有界回归（SC-007）：N=8×30min 连续≥5 轮追问，父载荷固定上限内、原始帧残留 0、子独立 VWM processor、父只消费 build_dossier_view in tests/integration/test_region_context_bounded.py

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: 无依赖，立即开始（T001–T004 全 [P]）。
- **Foundational (Phase 2)**: 依赖 Setup（T005←T001；T006←T001/T005；T007 [P]）。**阻塞 US2–US7**；US1 仅需 Setup。
- **US1 (Phase 3, P1)**: 依赖 Setup；T012 依赖 T006。可独立交付（MVP 第一增量）。
- **US2 (Phase 4, P1)**: 依赖 Foundational + US1（T012 会话范围/authorized_source_ids）。
- **US3 (Phase 5, P1)**: 依赖 US2（T018 子执行）+ T003。
- **US4 (Phase 6, P2)**: 依赖 Foundational（T005/T006）+ Setup T001。**可与 US2/US3 并行**（regions_api 独立文件）。
- **US5 (Phase 7, P2)**: 依赖 US4（T037 时间线/拓扑）+ US2（语义轨子案卷）+ T007。
- **US6 (Phase 8, P3)**: 依赖 US5（T045 融合事件供撤回传播）+ Foundational。
- **US7 (Phase 9, P3)**: 依赖 US5（T046 融合）+ US3（T030 基线脚本）。
- **Polish (Phase 10)**: 依赖所有目标故事完成。

### User Story Dependencies（独立可测性）

```
Setup ─┬─▶ US1 (P1·MVP) ─▶ US2 (P1·MVP) ─▶ US3 (P1)
       │                        │
       └─▶ Foundational ─▶ US4 (P2) ─┴─▶ US5 (P2) ─▶ US6 (P3)
                                  └──────────────▶ US7 (P3)
```
- US1 独立（入口）；US2 需 US1 多视频会话；US4 与 US2/US3 并行（元数据独立）；US5 需 US2+US4；US6/US7 需 US5。

### Within Each User Story

- 测试先写并 FAIL → 模型/迁移 → 服务/归约器 → 端点 → 前端 → 集成。
- 核心实现先于集成；故事完成再进下一优先级（或并行 US4）。

### Parallel Opportunities

- Setup T001–T004 全并行（不同文件）。
- US1：T008 契约测试 [P]、T013 前端 [P] 与后端 T009–T012 并行。
- **US4 整条与 US2/US3 并行**（platform/regions_api.py + region_timeline.py vs agent_runtime.py，无文件冲突）。
- US5：T041 单测 [P]、T048 前端 [P]。
- US6：T050/T056 测试 [P]。
- Polish：T061/T062/T065 [P]。

---

## Parallel Example: User Story 1

```bash
# 契约测试与前端并行（不同文件）：
Task: "T008 契约测试 tests/contract/test_chat_multisource.py"
Task: "T013 前端多附件 web/app/views/chat.js"
# 后端继承/分发/异步（同文件 agent_api.py 须串行）：
Task: "T009 继承集合化 → T010 三分支 fan-out → T011 异步延迟"
```

## Parallel Example: 跨故事（US2/US3 与 US4）

```bash
# 开发者 A（会话内核）：US2 T017-T024 → US3 T026-T031
# 开发者 B（区域元数据，独立文件）：US4 T034-T040
# 汇合：US5 T042 融合（需 A 的子案卷 + B 的时间线/拓扑）
```

---

## Implementation Strategy

### MVP First（US1 + US2，均 P1）

1. Phase 1 Setup（T001–T004）
2. Phase 2 Foundational（T005–T007）
3. Phase 3 US1（入口）→ **STOP & VALIDATE**（quickstart §2）
4. Phase 4 US2（真实子勘查）→ **STOP & VALIDATE**（quickstart §3）
5. MVP 交付：聊天多路统一入口 + 真实线索驱动跨源核查（去桩）。

### Incremental Delivery

1. Setup + Foundational → 基础就绪
2. US1 → 独立测试 → 交付（多路入口）
3. US2 → 独立测试 → 交付（真实联合勘查，MVP 核心）
4. US3 → 基线实跑 → 交付（有界并行 + N×30min provisional 基线）
5. US4（可与 US2/US3 并行）→ 交付（区域元数据 + 时钟对齐）
6. US5 → 交付（区域融合案卷，最终价值）
7. US6 → 交付（候选 + 检索/记忆）
8. US7 → 交付（GT 闭环 + T096 偿还）
9. 每增量不破坏前序故事；质量指标 GT 前 provisional。

### Parallel Team Strategy

- 团队共同完成 Setup + Foundational。
- 开发者 A：US1→US2→US3（会话内核链）。
- 开发者 B：US4（区域元数据，独立文件，与 A 并行）。
- 汇合 US5（融合）→ US6/US7。

---

## Notes

- [P] = 不同文件、无未完成依赖；同文件任务串行（如 agent_api.py 的 T009/T010/T011）。
- [Story] 标签映射 spec.md US1–US7 供追溯；32 FR 全覆盖（FR-001–005→US1；006–010→US2；011–014→US3；015–019→US4；020–026→US5；027–028→US6；029–032→US7+Polish）。
- 每故事独立可完成/测试；测试先 FAIL 再实现；每任务或逻辑组后提交。
- **宪法红线**：零第二执行循环（子勘查走 InvestigationSession）；融合零模型调用；跨源恒候选非身份；未知时钟≠0；GT 前不宣称准确率；分发指纹/架构/双语/密钥四门全绿。
- **实跑任务**（T031 基线 / T059 T096 / T064 验证）需真实网关与素材，blocked 诚实，不伪造数字。
- 在任何 checkpoint 停下独立验证故事。
---

## 真实测试修复轮（2026-11-24，用户授权「4 项全修」）

真实 4 路 HGN 地铁站 30min 测试（validation.md §7）暴露：聊天异步 N>1 无区域投影、子勘查 2/4 因 wrap-up 终答合成失败、聊天会话综合观察收集为空、融合事件缺测量三元组、失败子勘查 token 记 0。逐项修复（受指纹符号变更须显式评审 baseline；不放宽诚实门）：

- [X] T066 [US1] 聊天异步 N>1 payload 补区域投影接线 in src/panoptes/platform/agent_api.py（`_apply_region_summary` 同步/异步同口径；回归 tests/contract/test_chat_multisource.py::test_async_multi_video_writeback_has_region_summary）
- [X] T067 [US2] 子勘查 wrap-up 终答合成可靠性 in src/panoptes/agent/agent_runtime.py + src/panoptes/agent/wrapup_synthesis.py（runtime.run 截断且有真实观察时证据驱动综合兜底，修复 ok=reply.ok and text 导致的子勘查 failed；fork fix-wrapup-coverage）
- [X] T068 [US1] 聊天会话综合观察收集缺口 in src/panoptes/agent/session/runtime.py（_collect_observations_for_wrapup 兼读 harness result.tool_trace 真实观察，使无锚点前导语触发综合；fork fix-chat-synthesis）
- [X] T069 [US5] 子勘查判别式测量搬进 claim.measurement in src/panoptes/agent/multi_video.py（_detector_measurement 提取 detect_window/count_instances/measure_gap 真实成功调用；融合三元组可核验，confirmed 门不放宽；回归 tests/unit/test_region_measurement_carry_055.py 5 绿）
- [X] T070 [US3] 多视频会话逐源覆盖分账 in src/panoptes/agent/agent_runtime.py（Reply.per_source_coverage 多视频逐源，单视频形状不变；fork fix-wrapup-coverage）
- [X] T071 [US3] 失败 Reply token 记账 in src/panoptes/agent/agent_runtime.py（失败分支 Reply 携带 usage，修复 failed child 0 token；fork fix-wrapup-coverage）
- [X] T072 [Polish] 修复轮四门全绿（dispatch dbc4c5f9/架构 163 wiring 8/8/i18n 0/密钥 0）+ 055 测试集 101 绿 + runtime.run 指纹显式评审 + 同 4 路 HGN 真实复跑 in specs/055/validation.md §8。**诚实达成度**：investigate 子勘查 3/4 完成（1 路瞬时失败）、token 记账修复、融合 3 事件、异步区域投影生效；案卷正文空（视觉-only 证据缺测量，诚实门阻挡）；聊天结论仍 degraded（会话 rail 拒绝 inspect_video_window，独立深层 bug 待另查）。未达 4/4 与正文非空，不宣称完成质量验收
