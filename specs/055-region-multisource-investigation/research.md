# Phase 0 Research: 055 区域多路视频联合勘查

**Date**: 2026-11-23 | **Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md)
**方法**: 三路只读代码核实（会话内核 / 平台入口存储 / 投入度拓扑测量轨），全部结论带 `文件:行号`。未修改代码、未读取密钥。本研究消解 plan Technical Context 的全部未知项——**零 NEEDS CLARIFICATION 残留**。

> 关键修正（相对 spec §0 与初版 plan 的假设）：① chat API **本就接受 `video_ids[]`**（`agent_api.py:1121-1124`），入口缺口在继承函数/三个显式分支/前端，不在请求 schema；② effort 预算表是 **054 收敛后口径**（high×long_30m=192/48/1080s），非 050 翻倍值；③ 会话路径**两阶段并行已启用**（`session/runtime.py:2498-2547`），plain ReAct 仍串行；④ A4 现有真实子执行器走 **plain ReAct（绕过 InvestigationSession）**，055 必须改走会话内核；⑤ `MultiSourceCoordinator` 无 `run()/merge()`，且 typed `NextSourceRequest` 与生产扁平工具 schema **不匹配**（最高接线风险）。

---

## R1 · 多视频入口：复用既有 `video_ids[]`，补继承/分发/前端

**Decision**: 不新增请求 schema 字段。`/api/agent/chat` 已以 `video_ids: list[str]` 为主字段、`video_id` 为兼容别名（`agent_api.py:1121-1128`，逐个 `repo.get_video` 双收窄 404）。055 补三处：
- **跨轮继承集合化**：`_last_conversation_video_id`（`agent_api.py:165-186`）今天只返回最近 50 条 user 消息里第一个 video 附件（单值）；扩展为返回**有序集合**，加法字段 `context_video_ids`（保留 `context_video_id` 单值兼容旧读取方 `platform/app.py:1008-1009`）。继承视频不进 attachments（沿用 `1225-1230`）。
- **三个显式分支逐源分发**：superpod/statistics/monitoring 今天硬取 `video_ids[0]`（`agent_api.py:1248/1325/1386`），多余 id **静默忽略**。改为逐源 fan-out（每源独立任务、本路 zones/参数）或对缺参数源返回明确 `capability_gap`；**禁止隐式取首段**。`_record_flow_run` 的 `plan.scope` 也只写首段（`agent_api.py:127`），须逐源。
- **前端多附件**：`chat.js:388` fileInput 无 `multiple`、`649` `files[0]`、`1577-1581` `targetVideoIds≤1`；改三处为多选数组。会话视频下拉 `conversationVideos` 已是多视频列表，可复用为区域选择器底座。

**Rationale**: 入口割裂的真实断点是继承/分支/前端，而非 API 字段；复用既有数组最小改动、零第二入口。异步受理 `_accept_async_chat_run`（`agent_api.py:849-882`）天然接受多 `video_ids`（`plan.video_ids` 全量、`execution="investigation_session"`），是区域异步勘查最省事的底座；但 T098 长视频延迟分支 `_maybe_defer_chat_investigation`（`436-477`）**硬性 `len(video_ids)==1`**（`449`），多视频不进——须扩展为按源集合判定。

**Alternatives considered**: 新增 `region_id` 请求字段走独立区域分支——否决，违反宪法 IX 统一入口、制造第二模式；隐式 fan-out 复用三分支——否决，会产「只查一路」的假完整结论（平台风险清单 #1）。

**Evidence**: `agent_api.py:1121-1128,165-186,1177-1186,1225-1230,1248,1325,1386,849-882,449`；`chat.js:388,649,1577-1581,1583-1596`；`app.py:1008-1009`。

---

## R2 · 真实子执行器：走 InvestigationSession 子会话，统一工具参数形

**Decision**: 子勘查**必须复用同一会话内核**，不得复用 A4 现有 `multi_video.runtime_child_runner`（它调 `PanoptesAgentRuntime.run` plain ReAct，`multi_video.py:252-257`，**绕过 WorkingSet/041/统一账本**，违反「同一内核」红线）。接线：
- **子会话工厂**：`service.create(parent_investigation_id=父)`（`service.py:860-876`；`store.create_session` 父级同属主 404 + root 继承，`store.py:197-206`）——机制已存在但**生产从未传 parent**（`core.py:3517-3522` 省略）。子会话 id 须符合 `inv_` 正则（`store.py:190-196`），自生成合法 id 并显式传父链接。子运行复用同一 `build_session_turn_runner` 工厂（`agent_runtime.py:934-1060`）→ `SessionRuntimeAdapter.run`（`runtime.py:3070-3091`）。
- **去桩位置**：`agent_runtime.py:5115-5120` 的 `subagent_runner=lambda _lease: {"evidence_graph": None,…}` 换成真实 runner，返回 `{evidence_graph, failed_ranges, cost_entries}`；**`parent_graph` 必须传父图**（桩传 None → `merge_source_graph` 从不执行，`subagent_rail.py:162-172`）。`execute_and_merge` 已强制 `confirmed→suspected / body_eligible=False`（`144-152`），沿用。
- **参数形统一（最高风险）**：生产工具是扁平签名 `investigate_source(source_id, question_zh/en, start_s, end_s, depends_on_evidence_ids, modality)`（`agent_runtime.py:5012-5022`），而 `MultiSourceCoordinator._run_child` 要求 `arguments == NextSourceRequest.arguments()`（`multisource.py:789-791,255-267`）。**在工具入口做扁平→`NextSourceRequest` 适配**（补全 `question_id/window/why/estimated_usage/idempotency_key`），保留模型面扁平 schema 不变。Coordinator 须在**轮 setup 时**实例化（`service.multisource(context, sources, topology=…)`，`service.py:2194-2218`，今天零生产调用方），使其 handler 替换（`multisource.py:617`）在 `adapter.run` 构建 ReAct 工具目录（`runtime.py:3128,2347`）**之前**生效。
- **multi_reply 通电**：`SessionRuntimeResult`（`runtime.py:357-375`）**无 multi_reply 字段**，`service._coerce_turn_result`（`1601-1619`）丢弃它；生产零赋值（读点 `core.py:2612-2614`）。加法补字段 + 透传 + coordinator 路径生产者。

**Rationale**: 046 FR-017 已规定「移除 `core._default_runner` 的 `len(videos)>1` 旁路，挂 SubagentRail + MultiSourceCoordinator」——055 US2 正是落地该冻结契约。子会话独立 investigation_id 天然独立账本/轨迹/上下文（R6/R12），满足宪法 X/XI/XII。

**Alternatives considered**: 直接复用 `multi_video.runtime_child_runner`——否决（绕过会话内核）；仅换 lambda 不传 parent_graph——否决（合并空转，平台风险 #2）；改模型面工具为 typed schema——否决（破坏既有 ReAct 调用与分发指纹面）。

**Evidence**: `agent_runtime.py:5012-5022,5099,5115-5120,5121-5138,934-1060`；`subagent_rail.py:61-119,121-195`；`multisource.py:590-664,788-818,1064-1157,255-267`；`service.py:860-876,2194-2218,1601-1619,157`；`store.py:170-248`；`runtime.py:357-375,3070-3091`；`core.py:2612-2614,3517-3522`；`multi_video.py:222-274`；046 spec FR-017。

---

## R3 · 有界并行：复用会话两阶段 dispatch + effort 投影子并发

**Decision**:
- **子勘查并发**新增 effort 投影维度 `max_parallel_children`（EffortProfile 加法字段，`effort.py:126-155`）：medium=1（串行，诚实）、high=2、max=4；**不是** `max_parallel_windows`（后者是单轮只读窗口工具上限，medium=2/3、high/max=4/6，`effort.py:283/312/341`，语义不同不得混用）。A4 串行 for-each（`investigation.py:382-394`）替换为 `asyncio.Semaphore(max_parallel_children)` 下的有界 gather；保留 `MAX_CHILDREN=8`（`loop/multisource.py:53`）与 skipped 显式声明（`investigation.py:396-401`）。
- **窗口级并行**沿用会话两阶段 dispatch：白名单 `_PARALLEL_READ_TOOLS`（`runtime.py:84-89`）+ `_wrap_parallel_local_function`（`1541-1593`）+ `_dispatch_parallel`（Phase A `asyncio.to_thread` 在 `Semaphore(max_parallel_windows)` 下并发，Phase B 原子提交 041/WorkingSet，失败只记一次防双重计费，`2498-2547`）。子勘查走会话路径即继承此能力；plain ReAct 路径仍串行（`050/validation.md:86`），不作为子执行路径。
- **平台任务 fan-out 排队**：监测/统计逐源任务受 `task_concurrency=1`（`config.py:211`）、`tenant_concurrency=2`（`config.py:91`，`repo.py:924-956`）约束，默认串行排队。区域墙钟投影**必须计入排队**，不得把「并行」说成默认行为；基线实跑可显式调 env（文档化，非静默）。

**Rationale**: 宪法 X 并发边界是 effort 四维投影之一；复用既有两阶段并行 + 051 成本隔离范式，零第二执行器。054 实测模型倾向每轮 1 窗（`capability-analysis.md:89/117`），并行收益不能按 6× 外推；103.21s 是**单视频**成绩（`054/validation.md:69`），N×30min 无基线——SC-003 必须实跑。

**Alternatives considered**: 复用 `max_parallel_windows` 当子并发——否决（语义混淆，窗口≠子勘查）；硬编码并发数——否决（违反 X 投影）；假设平台任务默认并行——否决（worker=1）。

**Evidence**: `effort.py:126-155,180-200,283,312,341`；`runtime.py:84-89,1541-1593,2498-2547,2521-2524`；`investigation.py:382-394,396-401`；`loop/multisource.py:53`；`config.py:91,211`；`repo.py:924-956`；`050/validation.md:86`；`054/capability-analysis.md:89,117`、`validation.md:69`。

---

## R4 · 时钟对齐与拓扑：复用 camera_topology 契约 + V35 持久化 + 真实 SourceSpec

**Decision**:
- **复用原语**（语义不改）：`ClockOffset`（`camera_topology.py:68-125`，`offset_ms/confidence/source/window_ms/unknown/basis`；未知强制 confidence=0，`89-93`；裸数值拒绝，`178-180`）、`measured_offset`/`unknown_offset`（`128-152`，±60s 默认 `DEFAULT_UNKNOWN_OFFSET_WINDOW_MS=60_000`，`29`）、`CameraEdge`（`184-222`，min/max_pass_s，禁自环）、`reachability`（`286-390`，possible/rejected/unknown + trace；**无边→unknown 非 rejected**，`331-341`）、`reid_candidates`（`521-642`）。
- **对齐三态**在 `SourceSpec.to_shared_window`（`multisource.py:158-219`）：`time_semantics="shared"`→shared；offset/uncertainty 缺失→unknown（`t_start/t_end=None`，**绝不写 0**，`185-204`）；齐全→measured。`SharedWindow.alignment: Literal["shared","measured","unknown"]`（`94`）。
- **V35 持久化**：区域相机组、拓扑通行边、时钟标定记录落 V35 新表（data-model.md）；`camera_topology` 今天**无表**（纯代码契约），055 补注册表。墙钟时间线按各源唯一 TimeBase 投影（FR-017），禁跨源混用时基（`to_shared_window` 时基不符→`source_timebase_mismatch`，`159-164`）。
- **真实 SourceSpec 元数据**：`SourceSpec` 要求非空 `camera_id/timebase_id/timebase_version`（`multisource.py:110-115`），而 `core._session_sources` 今天伪造 `tb_{video_id}/legacy-unverified`（`core.py:1464-1465`）→ coordinator `_normalize_sources` 会校验失败。055 补：`camera_id` 读 `videos.camera_id`（缺则 video_id 兜底并声明）、`timebase` 读媒体实测 TimeBase（三源校准，宪法附加约束）、`clock_offset` 读 V35 标定。未知时钟源对用 `max(uncertainty or 60.0)` 扩窗（`multisource.py:533-540`）。

**Rationale**: 拓扑/时钟登记是融合的**前置依赖**而非可选装饰（effort 风险 #7）；未知≠0、缺拓扑→unknown 是宪法 V 诚实降级。复用既有原语避免第二套时钟逻辑。

**Alternatives considered**: 自动偏移估计（同步事件检测）——否决（spec 明确不在 v1）；未知偏移当 0——否决（宪法 V，注册表反模式）；另造时钟契约——否决（camera_topology 已冻结）。

**Evidence**: `camera_topology.py:29,33,68-152,184-222,286-390,521-642`；`multisource.py:83-102,110-115,158-219,533-540`；`core.py:1464-1465`；`migrations.py:961-966`（V8 四列 TEXT）。

---

## R5 · 区域融合归约器：确定性两轨 + 去重键可比性分类 + 独立性计数

**Decision**: 新增 `agent/session/region_fusion.py`——**纯函数确定性归约器，零模型调用**（与 `session/reducer.py` WorkingSetReducer 同范式，`reducer.py:115-120`）。
- **两轨输入**：① 测量轨——逐源 artifact JSON：zone `ledger.json`（tracks/events/train_intervals/signal_curve，`zone_pipeline.py:532-539`；事件行 `event_id=f"{zone}_{track}_{k}"` **无源前缀**，`469-473`）、station `station.json`（bins/windows/percentiles/level_share，`station_pipeline.py:591-616,775-776`）、`run_log.json` summary；② 语义轨——子勘查**有界** claim 视图（`build_dossier_view`，R12）。DB 侧测量事件经 `task_binding.bind_task_events` 已成 Claim+Observation（`tasks.py:496-515`，`evidence/task_binding.py:198-237`）；**无独立领域 events 表**（`investigation_events` 无 camera_id/zone，`migrations.py:1779-1794`）。
- **去重键可比性分类**（注册表键 `(camera_id, subject_key, event_type)` 的落地语义）：
  - **机位内去重**（017 FR-017）：同 `(camera_id, subject_key, event_type)` + 活动窗重叠 → 1 个源事件，不逐帧重复。
  - **跨机位融合**：按 `(subject_key, event_type)` 分组，合并需 **墙钟重叠（对齐感知）+ reachability ∈ {possible, unknown-带声明}**；`camera_id` 标识佐证来源。`subject_key` 跨源可比性分三类：`track_local`（仅机位内可比，跨源需外观候选链接）、`zone_region`（共享 zone/站点键，需 zone 注册映射）、`appearance_candidate`（reid 候选链接，恒 candidate_only）。reachability=rejected → 不合并（独立事件）；alignment=unknown → 仅「区间可能重叠」候选陈述，**禁判同一事件 confirmed**（effort 风险 #7）。
- **独立性计数**：`content_hash/independence_group`（`SourceSpec.duplicate_of/independence_group_id`，`multisource.py:105-137`；`anonymous_associations` 非独立佐证逻辑 `554-571`）；副本/同独立组只作非独立佐证，独立佐证计数=独立组数。
- **confirmed 门**（FR-023/宪法 I）：（测量 OR ≥2 独立证据）+ 模型原话 + 证据三元组；缺任一 → suspected/unreviewed，缺三元组只进局限不进正文。
- **测量轨口径红线**：station 整帧 `tile_grid=1` vs zone/rail 6×6（`station_congestion.py:51-64`）；分级是**本机位分位数**（p40/p85/p97，`68-89`），**跨机位绝对阈值无效、不得把各源 occupancy 求和当精确人数、不得跨机位比较 level**（effort 风险 #9）；区域融合输出逐源 basis 声明的状态时间线。
- **输出**：`FusedRegionEvent`（V35 表）+ `RegionDossier`（只读投影 + artifact）。Event v4 加法扩展 `camera_id/zone/region_group`（`event_v4.py:160-181`，`to_v4` **未接生产**，生产 events.json 仍 v3 `orchestrator.py:948-959`——055 不改 v3 写路径，融合走自有 artifact+V35）；新区域 run 事件须登记 `EVENT_TYPES`（`run_events.py:18-37`，未知类型 ValueError→500）+ `SAFE_PAYLOAD_KEYS`（`49-74`，未登记键静默丢）。

**Rationale**: 融合是「区域级异常」的最终交付；确定性归约器零 token、可审计、不产身份（FR-025）。两轨分离落实宪法 II/III（测量全程覆盖为主判据，VLM 抽样只候选定位）。

**Alternatives considered**: 融合调模型产事件——否决（宪法 X/注册表反模式）；各源 occupancy 求和——否决（估计值非精确人数）；改 investigation_events 表承载 camera/zone——否决（改既有语义，加法新表更稳）。

**Evidence**: `reducer.py:115-120`；`zone_pipeline.py:41-54,469-473,532-539`；`station_pipeline.py:67-123,591-616,775-776`；`station_congestion.py:51-89`；`tasks.py:496-515`；`task_binding.py:198-237`；`migrations.py:1779-1794`；`multisource.py:105-137,554-571`；`event_v4.py:160-181`；`orchestrator.py:948-959`；`run_events.py:18-37,49-74`；017 spec FR-017。

---

## R6 · 成本隔离与父子账本：子会话独立账本 + 051 contextvar

**Decision**: 每个子勘查用**独立 investigation_id/ledger**（子会话天然独立，`service._new_ledger`，`service.py:628-635`）；逐调用成本经 `_COST_COLLECTOR` contextvar 隔离（`agent_runtime.py:175-182`，handler 入口 set/reset `740-761`，append+drain 同 handler）。子成本经 `ExecutionOutcome.cost_entries`（`invocation.py:163`）上报，父账本经 041 **一次性消费**；迟到成本 audit-only（`invocation.py:1388-1417`）。**禁止并行子勘查共享 `scope.cost_entries`**（050 T018 串账→unknown→StopPolicy 锁死重入的前科，051 L0.1 修复）。
- **租约≠账本预留**：`create_lease` 只切配额不扣父账本（`subagent_rail.py:83-93`），**token 上限原样透传不缩放**（`91-92`）可能超父剩余 token——055 须按租约比缩放 token 或显式声明；父剩余≤0 → `subagent_budget_exhausted` 429（`85-86`）。
- **未知维度保持 null**：无条目时按工具类别落「显式零/未知」兜底（`agent_runtime.py:624-659`，未知绝不写 0）；`BudgetLedger` 任一维未知→`balance_state="unknown"`（`budget.py:347-349`）。
- **双账**：模型调用（calls/in/out token）+ 本地计算（cpu_s/wall_s/decoded_frames/storage_bytes），`cost_entry` 字段 `agent_runtime.py:185-219`。

**Rationale**: 宪法 X 成本双记 + 051 隔离范式；子会话独立账本避免串账复发。050 T015 ledger 墙钟记账缺口仍未验证——055 基线须补墙钟实测对账。

**Evidence**: `agent_runtime.py:175-182,185-219,471-483,526,536-540,610-659,740-761`；`subagent_rail.py:83-93`；`service.py:628-664`；`budget.py:244-274,347-349`；`invocation.py:163,1388-1417`；`050/validation.md:120-124`。

---

## R7 · 轨迹父子链接与 fencing：复用既有列 + 租约 payload

**Decision**: 子轨迹链接优先用既有 `parent_invocation_id` 列（`run_events.py:798`）+ 子会话 `parent_investigation_id/root_investigation_id`（V30，`migrations.py:2217-2218`；`store.create_session:197-206`）。`parent_run_id` 放租约/事件 payload（`subagent_rail.py:96-97`，**无需迁移**）；工作台若按父 run 聚合子 run 需查询桥或 V35 列（041 无 parent_run_id 列，`run_record.write` 无父字段）。
- **迟到写回隔离已完备**（沿用，不新建）：`invocation._late_reason`（`1349-1364`）→ `_append_late`（`1366-1428`，`rejection_kind="late_result"`、`state_effect="audit_only"`、`quarantined_evidence_refs`、幂等后缀 `.late_rejected.`）；`store.append_working_set` `LateResultRejected`（`561-568`）；`state.merge_invocation` revision fencing（`717-733`）；`_TERMINAL_STATES` 含 `late_rejected`（`invocation.py:39`）。
- **planned≠executed**：041 append-only 唯一事实源；案卷是只读投影（宪法 XII）。

**Rationale**: 机制已就绪，055 只需通电（传 parent 链接），零新 fencing 逻辑。

**Evidence**: `run_events.py:795-810`；`migrations.py:2217-2218,2258-2259`；`store.py:197-206,561-568`；`subagent_rail.py:96-97,107-118,182-194`；`invocation.py:39,1349-1428`；`state.py:717-733`。

---

## R8 · 场景策略与句柄隔离：逐源 scene_policy + expected_source_id

**Decision**: 子工具集按源 `scene_policy(domain)` 收窄（`eyes_tools.py:45-53`，声明式 `_scene_policies.BASE`，`_scene_policies.py:4-35`：rail/road 8s、indoor 12s、other/unknown 6s；scan/motion_map 采样器不受窗口上限，`eyes_tools.py:121-127`）。新场景策略以**声明式条目**加进 BASE，不在 eyes_tools/runtime 写场景分支（宪法 X）。
- **跨源借框结构拒绝**：`handle_source_mismatch`（`session/handles.py:102-103`，`resolve_target_handle` 中 `expected_source_id != source_id` 抛错；双语 `i18n/strings.py:1355`）。区域级 ROI/测量工具解析句柄**必须逐源传 `expected_source_id`**；任何「拿 A 源框看 B 源」直接抛错（effort 风险 #10）。

**Rationale**: 046 边界已冻结；逐源收窄保证子勘查工具合法、跨源借框不可达。

**Evidence**: `eyes_tools.py:45-53,121-127,140-146`；`_scene_policies.py:4-35`；`_scene_policy_types.py:7-28`；`handles.py:102-103`；`strings.py:1355`。

---

## R9 · 缓存复用：七项指纹显式携带 + 命中声明落轨迹

**Decision**: 子勘查调 `frame_cache.make_key` **必须显式带** `timebase_version/model_profile_id/criteria_version/prompt_version`（七项指纹，`loop/fingerprint.py:33-41`），否则 unknown 维度永不命中、N 源=N 倍解码/检测成本（effort 风险 #11）。复用命中唯一判据 `CacheLookup{status="match", reason_code="fingerprint_match", changed_items=[]}`（`frame_cache.py:264-282,317-353`）；`to_dict()` 写进 041 trace 供审计（FR-013/US3-AS4）。`file_fingerprint` 流式 SHA-256（`74-105`，读不到→`hash_status="unknown"` 不伪造）。
- **边界**：跨问题零重算冷建档复用属 **047**（软依赖），055 只宣称同指纹帧缓存/分段索引复用命中，不宣称冷建档复用（spec 红线）。

**Rationale**: 宪法 XI 继承固化缓存必须校验指纹；显式携带避免 N 源成本全额发生。

**Evidence**: `frame_cache.py:38-52,74-105,194-238,264-282,317-353`；`fingerprint.py:33-41`。

---

## R10 · 检索与记忆：写侧填充 + 过滤加法 + 会话工具代际门

**Decision**:
- **检索过滤**：`SearchFilters`（`retrieval/models.py:24-34`，**`extra="forbid"`**）加法 `camera_ids/site_ids`；`retrieval/repo.py:437-445` `list_records` key→column 循环加两映射（`index_records.camera_id/site_id` 列 **V1 基线已存在**，`migrations.py:317-319`，无需迁移）；`search.py` 透传（结果侧 `282` 已投影 camera_id）；契约 schema/测试同批。
- **写侧填充（比 spec 描述更严重）**：`indexer.py:310-312/588-590` 硬编码空；`174-176/238-240` 从 `PackageVideo` 传播，但 `PackageVideo`（`player_package.py:77-98`，`extra="forbid"`）**根本无 camera_id/site_id 字段**→事件/帧记录恒空；唯一真填充 `segment_service.py:197-198`。修法：给 PackageVideo 加法字段并在管线注入 videos 行元数据，**或** indexer 直接查 videos 行；**必须回填旧代际**（`indexer.backfill_missing:736`、`scripts/reindex_library.py`），否则区域过滤对历史数据全空、「未命中≠不存在」。
- **记忆会话工具**：`memory_recall` 今天仅 GET API（`agent_api.py:2390-2408` `/api/agent/memory/search`），未进会话。注册为会话工具，携带**真实 index_version**（代际门 `_stale_generation` **fail-closed**，`memory_recall.py:85-116`；`_INVALID_GENERATIONS:32`）+ 撤回过滤（`not_withdrawn_sql`，`evidence/memory.py:96-128`）+ 租户/属主双收窄。撤回端点 `POST /api/agent/memory/withdraw`（`agent_api.py:2410-2437`）→ `withdraw_and_propagate`（传播扫描 events.json/player_package.json，`memory_withdraw.py:56`）；055 撤回传播到区域融合结论 stale（FR-019/028）。

**Rationale**: 区域过滤/记忆是融合与协同配套；写侧不修则过滤系统性漏召回。代际门是设计约束非 bug（换编码器后区域记忆整体失效须如实声明）。

**Evidence**: `models.py:24-34`；`retrieval/repo.py:437-445`；`migrations.py:317-319`；`search.py:282`；`indexer.py:174-176,238-240,310-312,588-590,736`；`player_package.py:77-98`；`segment_service.py:197-198`；`memory_recall.py:32,85-116,216-306`；`evidence/memory.py:96-128,675`；`agent_api.py:2390-2437`；`memory_withdraw.py:56`。

---

## R11 · 门禁合规：避开冻结符号 + 无第二 Writer/RunStore + 四门全绿

**Decision**:
- **分发指纹**：新代码避开 `dispatch_fingerprint.py:33-47` TARGETS 冻结符号（`core.handle_turn/_should_react_observe/_open_exploration/_explicit_seconds/_scene_domain/_LOOK_QUESTION_RE`、`intent_rules.*`、`loop.dispatch.*`）。新能力以工具/策略/知识进入；`python scripts/dispatch_fingerprint.py --check` 退出 0（`163-189`，基线 `033/contracts/dispatch-baseline.json`）。
- **架构门禁**：`python scripts/check_session_architecture.py --check`（`15-18`，**无 --write**）；禁止模式含第二 Planner/RunStore/权威 Writer/成本 writer（`66-80`）。**融合归约器是纯函数 + 经既有 repo 模式写 V35，不声明新权威 Writer/RunStore**；子会话用既有 store，非第二 RunStore。基线 `043/contracts/architecture-baseline.json` + `legacy-execution-baseline.json`（`41-43`）；`count_growth=0`，baseline 更新须显式评审。
- **i18n**：后端 `i18n/strings.py` `STRINGS: dict[str, tuple[str,str]]`（`224-226`，key:(zh,en)）+ 成对 `*_ZH/*_EN` 表；前端 `web/app/i18n.js` + 视图 `registerDict({zh,en})`（`581-583`）；`.venv/bin/python scripts/check_i18n.py --check`（missing=0，`18-31`）。
- **密钥**：`bash scripts/check-secrets.sh`（`31-37,57-60`）+ `tests/unit/test_no_secrets.py`；0 命中。
- **冒烟**：`python web/tools/smoke.py`（改平台/任务/存储后）。

**Rationale**: 宪法 X 验收门以指纹为证；FR-031/SC-009 四门全绿是硬约束。

**Evidence**: `dispatch_fingerprint.py:27,33-47,163-189`；`check_session_architecture.py:4-18,41-80`；`strings.py:224-226,1364-1372`；`web/app/i18n.js:581-583,627-637`；`check_i18n.py:18-31`；`check-secrets.sh:31-37`。

---

## R12 · 父上下文有界 + GT 评测闭环

**Decision（父上下文）**: 子勘查获**独立 VWM processor** + 按租约缩小的 `token_budget_target`（`visual_working_memory.py:166-197`，默认 3200；effort `context_token_budget` medium=36000/high=40000/max=48000，`effort.py:268`；`keep_recent` 6/8/10，`295/353/324`；动态折叠 `630-700`，`FoldingDeclaration`）。父侧**只消费子的 `build_dossier_view` 投影**（`runtime.py:1245-1499`，条目上限：开放问题≤6/假设≤6/否证≤8/实体句柄≤6+轨迹≤12/被拒命题≤6/proposed_claims≤12/覆盖缺口≤8；契约 `046/contracts/dossier-view.schema.json` maxItems 同），**绝不把子原始 ToolMessage/帧灌进父上下文**（宪法 XI，FR-026/SC-007）。注意 `build_dossier_view` 今天仅挂 unknown-ID 错误响应（`runtime.py:2343-2344,2460-2461`）+ PlanningRail（`planning_rail.py:206-259`），成功路径不附带——055 父侧注入子案卷走 PlanningRail 或显式挂载（session 风险 #9）。子运行不得复用父 history/记忆（污染父 token，session 风险 #12）。

**Decision（GT/评测）**: 多机位区域级**独立双标 GT** 协议 + 登记表（blocked 槽位诚实）；评测跑者复用 `eval/investigation/` 骨架（run/score/metrics/independence/cost_report）+ 新区域 GT；产出「区域融合 vs 逐源独立 vs 无融合基线」对照表。**T096 不是脚本而是真实对话验收证据**（`033/tasks.md:97`；`docs/upgrade-v2/evidence/acceptance/README.md:8-15` 多视频不通过；`T-20261110-03/receipt.json:160` road+rail 未重跑）——055 用真实混合源重跑并留 receipt（FR-030）。GT 前所有准确率指标 `provisional`，gold 必须独立（自产只作回归，宪法 VI）。`scripts/eval_region_baseline.py`/`region_fusion.py` 今天**零命中**（均未实现）。
- **ReID 空间警示**：平台现用 `omni_v1` **不是 re-ID 空间**（040 实测余弦中位 0.887–0.919 高于 0.6 阈值），跨源外观候选在换专用权重（045 Wing A）前不可靠；缺向量只能 `skipped/embedding_unusable` 不能判「不像」（`camera_topology.py:563-570`）；恒 `candidate_only=True/identity_claim=False`（`641-642`）。

**Rationale**: 宪法 XI 热上下文硬控 + VI 独立 GT；SC-007 父载荷不随源数×时长线性膨胀；SC-008 评测闭环。

**Evidence**: `visual_working_memory.py:166-197,630-700,118-136`；`effort.py:268,295,324,353`；`runtime.py:1245-1499,2343-2344,3146-3165`；`planning_rail.py:206-259`；`046/contracts/dossier-view.schema.json:98-139`；`eval/investigation/`；`033/tasks.md:97`；`acceptance/README.md:8-15`；`receipt.json:160`；`camera_topology.py:563-570,641-642`。

---

## 未决项处置

plan Technical Context 无 NEEDS CLARIFICATION。spec Assumptions 默认（N≤8、并发 2–4、离线批处理、047 软依赖、SigLIP2 候选、人工/锚点时钟、V35）经研究核实**全部可行**，其中：
- 「并发 2–4」落地为 `max_parallel_children` high=2/max=4（R3），medium=1 串行诚实。
- 「047 软依赖」确认：055 实现父侧有界子案卷视图（R12）+ 每源隔离（R6），跨问题零重算冷建档复用待 047，不阻塞。
- 「V35」确认迁移框架惯例（`migrations.py` `_needs` 逐版本判定，V34 最新，V35 按 V30/V34 模板，data-model.md）。
- 真实网关基线（SC-003）与 T096 重跑（FR-030）是**实跑任务**，离线实现完成后按 quickstart.md 执行，blocked 诚实。