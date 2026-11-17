# Phase 1 Data Model: 统一调查会话（可信单循环视频深度推理）

**Feature**: `043-unified-investigation-session`  
**Date**: 2026-11-16  
**Status**: Phase 1 设计稿；未实现、未迁移、未运行真实模型或媒体验收  
**Spec**: [spec.md](./spec.md)  
**Contracts**: [contracts/](./contracts/)  
**上游边界**: 041 `TraceEvent` 是唯一的追加式执行事实源；043 只保存 `TraceRef` 与可恢复投影，不定义第二套 Trace。

## 0. 设计结论与不变量

1. **一个会话、一个工作状态、一个执行循环**：`InvestigationSession` 复用 V22 `investigations.investigation_id`；每轮仍由同一模型主导循环产生工具计划，平台只执行白名单工具、记账并执行确定性证据/停止门。
2. **计划与执行分离**：`ToolInvocation.plan_status` 与 `execution_status` 是两个正交维度；只有实际执行记录能产生 Observation、CoverageObservation 与成本。
3. **状态可恢复，事实不可覆盖**：`WorkingSet` 是可序列化、可重放的快照投影；每个 revision 指向 041 trace cursor。迟到结果只能追加拒绝事实，不能覆盖新 revision。
4. **证据不朽，Claim 追加修订**：Observation/原始产物不可变；Claim 的每次改判创建新 `claim_id + revision + as_of + supersedes[]`，旧版本不原地改写。
5. **六分区不扩张**：只允许 `inspected / measured / sampled / indexed / failed / unknown`。`unknown` 是补集投影，其余五区由实际 CoverageObservation 提交；不允许第七种覆盖类型。
6. **覆盖不是窗口秒数**：每条非 unknown 覆盖必须有实际 `timestamps`、`max_gap_s`、显式 `roi`、单值 `modality`、`method`、`question_id`、`semantic_status`、`measurement_validity` 和证据指针。视觉语义失败必须追加 failed 覆盖并取代此前的成功投影。
7. **对象级正确性优先**：检测次数、唯一 tracklet 数、候选实体数分开；反转/重复动作只在单 tracklet 内计算；对象关系测量绑定明确实体/tracklet 对。
8. **机制邻接不等于因果**：机制边必须同时绑定主体、客体、作用关系、主体先于客体的时序、同主体/客体的机制证据和替代解释；缺一只能保留 temporal relation 或 Hypothesis。
9. **未知不等于零**：成本、用量、测量值、实体计数、独立性和验证状态不可用时使用 `null` 或显式状态，不以 `0`、空字符串或“未检出”替代。
10. **不制造形式证据**：高风险事件仍遵守“帧区间 + 测量 + 模型原话”；其他 Claim 按类型政策执行，`measurement_requirement=not_applicable` 必须有双语理由。
11. **扩展不制造算法幻觉**：Knowledge Pack 只组合既有工具；新算法必须来自真实 Capability Provider。一个 `capability_id` 关联实现、typed schema、工具卡和接口投影。
12. **不新增用户可见单语字段**：面向用户的说明、理由、限制和错误均使用 `{zh,en}` 或 `_zh/_en` 双语结构；模型引文保留原语言并附 `lang`。
13. **源帧时间不可估算冒充实测**：用于定位/边界/否定的新视觉证据必须能回到 SourceFrameLocator；raw PTS 与规范化媒体时间双轨保存，容器 fps/duration 只是提示。解码、模型实际输入和语义成功分别计数。
14. **动作、结束与结果正交**：InstanceLedger 的动作生命周期不复用 Claim 三态；ongoing/completed/interrupted 与 outcome_observed/outcome_status 分开，前态/过程/后态/反证分别引用。候选边界必须经实际前/中/后帧复核，失败保留未知和非对称不确定区间。
15. **分类、不可判定与不可用分离**：TemporalSegmentationResult 的 `other/content_undeterminable/observation_unavailable` 不互相吸收；置信度由政策计算，旧裸 confidence 只是 uncalibrated producer score，不能跳证据门。

### 0.1 规范引用与兼容边界

- V22：`investigations`、`investigation_states`、`investigation_findings`、`investigation_entities`、`investigation_events`、`investigation_jobs` 与 `observations` 是既有资产，不重新造同名或同义表。
- V25：`timebases` 与 `spatial_assertions` 是时基和空间断言事实源；所有对外时间使用秒，内部可用整数微秒，但必须带 `timebase_id/timebase_version`。
- V26/V27：作业租约、取消、恢复与 `conversation_id` 接续继续复用。
- V28：`memory_withdrawals` 是撤回事实源；所有记忆、图和交付读路径共用同一撤回过滤。
- V29：`evidence_units` 是问题级复用单元；043 不建第二张 evidence unit 表。命中 `match` 且七项指纹与验收政策一致时必须短路对应媒体计算和模型判读。
- 033 `timeline-ledger.json`：EntityTimeline 六态、Holding/Handover、InstanceLedger 继续沿用；043 只补对象归因、版本与 EvidenceGraph 引用。
- 041：最小独立 SDD、TraceEvent Schema、V31 与基础 writer/reader 已就位；T011 迟到隔离及 T012/T013 conformance 是后续直接依赖。043 T009 及后续实现必须消费 [041 契约](../041-run-trace-single-source/contracts/trace-event.schema.json)，不得定义其事件类型、表名或第二套 API。
- 042：只作外部锚点，不替代本特性的独立 EvaluationCase/EvaluationOutcome。

## 1. 标识、公共值对象与总关系

### 1.1 标识和时间

| 项 | 约定 |
|---|---|
| 会话 | `inv_<ulid>`，直接复用 `investigations.investigation_id` |
| 工作状态 | `wrk_<ulid>`；`revision` 在会话内严格递增 |
| 问题 / 假设 | `q_<ulid>` / `hyp_<ulid>` |
| 实体 / tracklet | 既有 `entity_id` / `trk_<ulid>`；实体是匿名对象，不是自然人身份 |
| 证据 | `obs_<ulid>` / `mea_<ulid>` / `rel_<ulid>` / `cit_<ulid>` |
| Claim | `claim_key` 标识逻辑结论序列；`claim_id` 标识不可变修订；`revision >= 1` |
| 覆盖 | `cov_<ulid>`；`supersedes[]` 指向被取代的覆盖记录 |
| 工具调用 | `call_<ulid>`；计划、拒绝、执行、迟到拒绝共享该 id，事件由 041 保存 |
| 交付 | `del_<ulid>`；真实文件只保存既有 artifact 引用与哈希 |
| 时间 | 对外 `t/t_start/t_end/timestamps/max_gap_s` 均为秒；区间半开 `[t_start,t_end)`；`as_of` 为知识系统可见时间，不是媒体发生时间 |
| 空值 | `null` = 未知/未采集；`0` 只能表示真实测得或真实发生的零 |

### 1.2 公共值对象

- `LocalizedText`: `{zh,en}`，两者均非空；机器/模型生成也须标记来源方法，不允许缺翻后静默上线。
- `Window`: `{t_start,t_end,timebase_id,timebase_version}`，要求 `0 <= t_start < t_end`；点观测可落在窗口内，不通过 `t_start=t_end` 伪造窗口。它表示每来源规范化媒体时间，不保存 raw PTS。
- `SourceFrameLocator`: `{source_id,stream_index,timebase_id,timebase_version,presentation_index,decode_index,pts_ticks,codec_time_base,source_start_pts_ticks,pts_time_s,normalized_t_s,frame_artifact_ref,decode_status,seek_measurement_id,clock_source,estimated,estimation_reason,boundary_eligible}`。raw PTS 可为负或非零；`normalized_t_s = pts_time_s - source_start_time_s`，只能由实际 PTS/锚点政策得出。`clock_source=decoded_pts/packet_pts/verified_cfr/synthesized_unverified`；最后一类 `estimated=true,boundary_eligible=false`，只能支持旧观察投影，不能作为精确边界或强否定依据。
- `SourceTimingEvidence`: `{timing_id,source_id,timebase_id,timebase_version,fps_mode,first_pts_ticks,last_pts_ticks,source_start_time_s,decoded_frame_count,measured_duration_s,frame_interval_stats,duplicate_or_nonmonotonic_pts,frame_manifest_ref,method,validity}`；`fps_mode=cfr/vfr/unknown` 必须来自独立解码 manifest，不由容器标称 fps 推断。
- `SeekMeasurement`: `{seek_measurement_id,requested_t_s,landed_frame,seek_mode,signed_error_s,abs_error_s,tolerance_ref,validity,unknown_reason}`。`signed_error_s=landed_normalized_t_s-requested_t_s`，`abs_error_s=|signed_error_s|`；失败/未知均为 null，不填 0。
- `BoundaryUncertainty`: `{lower_s,upper_s,lower_frame,upper_frame,review_id,unknown_reason}`，是包含端点的可能区间，可非对称；无依据不得 `lower_s=upper_s`。旧 `t_*_uncertainty_s` 仅作兼容投影。
- `EvidenceConfidence`: `{level,policy_ref,basis,limiting_factors,content_verification_status,calibration_ref,producer_score,producer_score_semantics}`。`level=high/medium/low/not_applicable` 由政策计算；`producer_score` 可为 null，且必须标 `uncalibrated`，不得被当作概率或单独提升动作/Claim 状态。
- `BoundaryRefinement`: `{review_id,candidate_boundary,candidate_neighborhood,execution_status,decision,before_frame,center_frame,after_frame,observation_ids,refined_boundary,uncertainty,iterations,stop_reason}`；三帧按 presentation order，localized 必须有实际 Observation 和区间，not_performed/failed 不得伪装已复核。
- `ROI`: `{kind,coordinate_space,bbox,polygon,frame_width,frame_height,srid,target_entity_ids,target_tracklet_ids}`。`kind=full_frame` 明确全图；`bounding_box/polygon` 必须有坐标和基准；音频等无空间对象使用 `kind=not_applicable`，禁止默认中央裁切。
- `MethodRef`: `{capability_id,capability_version,provider_id,provider_version,parameters_hash}`；不是自由文本“AI”。
- `TraceRef`: `{trace_id,run_id,contract_version,last_event_id,last_seq}`，只引用 041；`last_*` 是 WorkingSet 重放游标，不是新事件。
- `Fingerprint`: 七项且仅七项：`content_hash/timebase_version/index_version/criteria_version/model_profile_id/tool_versions/prompt_version`。`source_id` 是指纹归属键，不是第八项。索引无记录用 `index_version="none"`，不得用 `ready/missing` 代替真实代际。
- `EvidenceRef`: `{kind,id}`，`kind ∈ observation/measurement/relation/coverage/artifact/human_review`；运行期校验同一 `tenant_id+user_id`、时间基准和可访问性。

### 1.3 关系总图

```text
InvestigationSession 1──1 TaskContract（当前修订）
                     1──N WorkingSet（追加快照）
                     1──N InvestigationSession（parent/children，可选）
                     1──1 TraceRef（041 上游）

WorkingSet ── QuestionGraph ── QuestionNode
           ── EntityGraph ── Entity/Tracklet/EntityTimeline/InstanceLedger
           ── HypothesisSet ── Hypothesis
           ── EvidenceGraphRef ── Observation → Measurement → Relation → Claim → Citation
           ── CoverageCube ── CoverageObservation
           ── BudgetLedger ── CostEntry
           ── DeliveryState ── DeliveryItem → existing Artifact

ToolInvocation（planned/executed）──N Observation
                                ──N CoverageObservation
                                ──N CostEntry
                                ── TraceRef（041）

EvaluationCase 1──N EvaluationOutcome N──1 TraceRef
ProviderManifest 1──1 capability_id 1──N ToolInvocation
```

## 2. InvestigationSession

### 2.1 字段

| 字段 | 类型/必填 | 语义 |
|---|---|---|
| `schema_version` | string，必填 | 会话契约版本，当前设计 `1.1.0`；`1.0.0` 仅作未实现旧稿/legacy 投影 |
| `investigation_id` | id，必填 | 复用 V22 主键 |
| `tenant_id,user_id` | string，必填 | 内容隔离边界；从鉴权上下文派生 |
| `conversation_id,parent_investigation_id` | string/null | 对话接续与可选父会话；根会话的 parent 为 null |
| `root_investigation_id` | InvestigationId，必填、非空 | 根会话 id；根会话自指，子会话指向根会话，不允许 null |
| `source_refs[]` | array，必填，≥1 | `{source_id,content_hash,timebase_id,media_kind,duplicate_of,independence_group_id}`；相同内容哈希标非独立 |
| `task_contract` | TaskContract | 当前不可变任务约定修订 |
| `working_set` | WorkingSet | 当前可恢复快照 |
| `trace_ref` | TraceRef | 041 单一事实轨迹游标 |
| `status` | enum | 见状态机 |
| `run_id,turn_id` | string | 当前轮标识；追问使用新 turn/run，但保留会话 id |
| `revision` | int，≥1 | 会话头修订；不代表全部图内容，图各自有 revision |
| `terminal_reason` | object/null | `{code,zh,en,evidence_ids}`；预算/能力/取消/停止理由 |
| `created_at,updated_at,as_of` | date-time | 创建、投影更新与知识可见时间 |

### 2.2 关系与校验

- `working_set.investigation_id == investigation_id`；TaskContract、QuestionGraph、CoverageCube、BudgetLedger、DeliveryState 的会话 id 必须一致。
- `root_investigation_id` 永远非空：`parent_investigation_id=null` 时必须等于 `investigation_id`；子会话指向同一根会话。子会话的父级持有全局 QuestionGraph/HypothesisSet，子证据不得固定写成 unknown。
- `source_refs` 中相同 `content_hash` 必须共享 `independence_group_id` 或填写 `duplicate_of`，不得增加独立证据计数。
- 当前所有查询按 `tenant_id+user_id` 收窄；跨用户、跨租户和不存在使用同形 404。
- `trace_ref` 缺失时实现处于上游阻塞，不能创建另一事件表顶替；设计/离线 schema 验证可使用合成引用。

### 2.3 状态机

```text
created → queued → running ⇄ preprocessing
                     │  ├⇄ awaiting_confirmation
                     │  ├⇄ verifying（复核拒绝 → running）
                     │  ├→ answered
                     │  ├→ partial
                     │  ├→ failed
                     │  └→ cancelling → cancelled
created/queued/preprocessing/awaiting_confirmation → cancelling
failed → queued（显式 retry/resume；沿用已用预算与证据）
answered/partial/failed/cancelled → queued（新追问 = 新 turn/run，旧迟到结果隔离）
任意非 archived → archived（禁止新执行，历史仍可读）
```

- `answered` 仅表示当前 turn 完整回答，不关闭可持续会话。
- `partial` 用于预算耗尽、能力阻塞、未解决子问题或缺失必需交付物；不得改写成 answered。
- `cancelling` 之后不再发起新调用；已发出调用产生的费用仍入账，迟到结果标 `late_rejected`。
- `archived` 是唯一禁止新追问的会话终态。

## 3. TaskContract

### 3.1 字段

| 字段 | 语义 |
|---|---|
| `task_contract_id,revision,supersedes[],as_of` | 不可变任务约定版本与修订链 |
| `investigation_id,tenant_id,user_id` | 所属会话和隔离边界 |
| `goal` | `{original_text,lang,zh,en}`；只描述用户目标，不含固定工具序列 |
| `scope` | 来源、Window、ROI、包含/排除模态、对象引用和来源约束 |
| `hard_constraints[]` | `{constraint_id,kind,value,text}`；例如 observation_only、no_external_side_effect、指定时间/ROI/对象 |
| `preferences` | 语言、真实模型档案、预算预设；仅 `fast/standard/thorough`，只投影上限/工具集合/严格度；043 不提供 unlimited 预设 |
| `evidence_policy` | `{policy_id,version,strictness,negative_policy_ref,claim_policies[]}` |
| `delivery_requirements[]` | 用户要求的截图/片段/清单/报告/标注/卷宗及验收政策 |
| `budget_limits` | 模型调用、token、CPU、墙钟、解码帧、存储的上限；未设置/未知不用零冒充 |
| `status` | `draft/active/superseded/fulfilled/blocked/cancelled` |
| `created_by,created_at` | 创建者类型与时间；不保存密钥或内部思维链 |

### 3.2 校验与关系

- 至少一个目标、一个来源、一个根问题映射；空目标或空来源不能进入 active。
- `delivery_requirements` 必须映射到 DeliveryState 同 id 项；required 交付未完成时不得 fulfilled/answered。
- `scope` 的 ROI 与对象引用不明确时，只能产生定位缺口，不允许补中央 ROI。
- 不得出现 `executor`、`route`、`level`、`fixed_steps` 或按题型预排的 `tools[]`；工具选择属于循环。
- 每次追问/用户修改硬约束产生新 revision；旧 revision 仍可回放。

### 3.3 状态机

```text
draft → active → fulfilled
  │       │  ├→ blocked（具体 capability/scope 缺口）
  │       │  └→ cancelled
  │       └→ superseded（新任务约定修订）
active → superseded；blocked → active（缺口解除）；cancelled/superseded 不可复活
```

`fulfilled` 只由停止门在子问题、Claim、交付与停止理由全部满足后设置，模型文本不得直接赋值。

## 4. QuestionGraph

### 4.1 字段

- 图头：`question_graph_id,investigation_id,revision,as_of,supersedes_graph_id,root_question_ids,questions[],status`。
- `QuestionNode`：`question_id,parent_id,text,requirement,dependencies[],acceptance_criteria[],required_evidence,delivery_ids[],allowed_terminal_states[],status,status_reason,reopened_from_question_id,evidence_ids[]`。
- `acceptance_criteria[]`：`criterion_id,kind,description,evidence_policy_ref,expression_ref`；表达式只能是版本化、确定性判据引用，不执行任意代码。
- `required_evidence`：`claim_types[],observation_kinds[],measurement_requirement,measurement_not_applicable_reason,control_policy_ref,min_independent_sources`。
- 图状态：`open/closed/blocked/cancelled`；节点状态如下。

### 4.2 校验

1. 非空 `questions[]` 与 `root_question_ids[]`；id 唯一、依赖存在、依赖图无环、根节点可达所有必需节点。
2. required 节点默认只允许 `satisfied/falsified` 作为完整回答终态；若把 `undeterminable` 列为完整终态，验收判据必须明确“证明不可判定”本身就是目标并附证据。
3. `capability_blocked/cancelled/pending/investigating` 永远不能通过完整停止门；预算耗尽不能将 undeterminable 提升为完整成功。
4. 每个 status_reason 都有封闭 `code + zh + en`；falsified/undeterminable 必须有证据或明确缺失证据列表。
5. 复核拒绝、证据撤回或关键 Hypothesis 被否证时，相关节点追加新图 revision 并回到 investigating；不得只改正文。
6. optional 节点可放弃但须记录原因；required 节点不可被静默删除。

### 4.3 节点状态机

```text
pending → investigating → satisfied
   │          │  ├→ falsified
   │          │  ├→ undeterminable
   │          │  └→ capability_blocked
   │          └→ cancelled
pending/investigating → cancelled
capability_blocked → investigating（新 Provider/替代路径可执行）
satisfied/falsified/undeterminable → investigating（复核拒绝、撤回、反证）
```

允许的后退边必须创建新 revision，并记录触发证据和原状态；图不原地覆盖历史。

## 5. WorkingSet

### 5.1 字段

| 字段 | 语义 |
|---|---|
| `working_set_id,investigation_id,tenant_id,user_id` | 快照身份与隔离边界 |
| `revision,parent_revision,as_of,created_at` | 严格递增快照与知识时间 |
| `trace_cursor` | 导致本快照的 041 TraceRef；可从该游标前快照 + 后续事件重放 |
| `task_contract_ref` | `{task_contract_id,revision}`，不复制第二份任务约定 |
| `question_graph` | 当前子问题图快照 |
| `entity_graph` | 匿名实体、tracklet、时间线与实例台账 |
| `hypothesis_set` | 当前候选解释与证伪计划 |
| `evidence_graph_ref` | `{graph_id,revision,head_claim_ids}`；完整图由 EvidenceGraph 契约恢复 |
| `coverage_cube` | 六分区投影 + CoverageObservation 引用 |
| `budget_ledger` | 统一预算余额与逐笔成本 |
| `delivery_state` | 真实交付物状态 |
| `source_joint_state` | 多来源局部会话、时钟/拓扑、下一步选择依据与失败来源 |
| `evidence_unit_refs[]` | 复用的 V29 unit id、lookup 状态和原因 |
| `fingerprints[]` | 每个来源一份七项指纹 |
| `invalidations[]` | 指纹变化、撤回、工具/判据失效的范围与原因 |
| `compression` | `{applied,dropped_counts,declaration,recovery_refs[]}`；压缩不可静默 |
| `status` | `current/superseded/invalidated/restoring` |

### 5.2 校验

- `revision = parent_revision + 1`；同一 `(investigation_id,revision)` 唯一；`trace_cursor.last_seq` 单调不减。
- 当前会话只能有一个 `status=current` 快照；旧快照通过新快照的 parent 关系成为 superseded，不原地 UPDATE 旧 JSON。
- `open_question_ids`、覆盖投影和预算余额均为派生量，保存时必须由本体重算一致；不得独立维护第二份计数。
- 内容哈希变化使对应来源全部工作失效；其余六项按依赖边局部失效。模型档案/提示词变化的处理必须遵循已登记政策，不得一律重用或一律全删。
- 未经批准的负记忆只可出现在待审信息，不得进入 evidence_unit_refs、跳过决策或工具选择上下文。
- 恢复时先验证不变量；迟到 invocation 的 `working_set_revision` 不等于当前有效输入 revision 时不得 merge。

### 5.3 状态机

```text
restoring → current → superseded（下一 revision）
    │        │  └→ invalidated（指纹/撤回；产生替代 current 快照）
    │        └→ restoring（崩溃后从本快照重放）
    └→ invalidated（快照自身校验失败）
```

`superseded/invalidated` 是历史可见性状态，不删除；任何时刻不得有两个 current。

## 6. EntityGraph

### 6.1 字段与既有资产映射

- 图头：`entity_graph_id,investigation_id,revision,as_of,status,entities[],tracklets[],regions[],timelines[],instances[],relation_ids[],count_semantics`。
- `Entity`：`entity_id,video_id,cls,anonymous_label,first_t,last_t,tracklet_ids,appearance_candidate_ids,merged_into,continuity,evidence_ids,identity_claim_prohibited=true`。
- `Tracklet`：`tracklet_id,entity_id,video_id,points[],observation_ids,status,continuity_candidates[]`；每个 point 有 `t,frame_no,bbox,coordinate_space`。
- `EntityTimeline`：`entity_id,state,t,evidence_ids,confidence,base_confidence,source,cross_shot,note`；状态沿用 `appearing/visible/occluded/offscreen/reappeared/lost`，source 为 `observed/inferred`。
- `InstanceLedger`：`instance_id,kind,t_start,t_end,actor_entity_id,actor_candidate_ids,action_criteria_ref,measurement_id,evidence_ids,alternative_hypothesis_ids,merged_from,split_reason,boundary,ordinal_map,activity_status,activity_observed,outcome_observed,outcome_status,end_visibility,phase_evidence,state_confidence,boundary_refinement_ids,unknowns`。动作候选和行为者归因可分别处于未知；`activity_status=candidate/ongoing/completed/interrupted/undeterminable`，与 Claim 三态正交。
- `phase_evidence`：`{before_state[],process[],after_state[],counter_evidence[]}`，每项至少含 `evidence_ids,source_frames,observation_status,unknown_reason`；`activity_observed/outcome_observed=true|false|null`，false 只有在相应范围与对照有效时才表示有证据的否定观察，null 表示未观察/不可知。
- `outcome_status=not_assessed/succeeded/failed/undeterminable` 描述结果命题，不从 activity_status 推导；`end_visibility=visible/occluded/outside_clip/cut/unknown` 只描述动作结束是否直接可见。
- `count_semantics`：`detection_count,unique_tracklet_count,candidate_entity_count,dedupe_policy,fragmentation_policy`；三个计数各自可为 null，绝不同义。

### 6.2 校验

1. 所有实体匿名；不得保存或推断真实姓名、人脸身份或跨库身份。跨源只能输出关联候选和非身份声明。
2. tracklet 合并保留 before/after、源 tracklet、方法、证据与置信；断裂、跨镜头、跨块不得静默拼接。
3. `occluded/offscreen/reappeared` 的推断恢复必须有 `source=inferred`，且与连续可见段区分。
4. 方向反转、重复动作和停留时长只在单 `tracklet_id` 内计算；ID switch/shot boundary 必须切段或显式候选关联。
5. `InstanceLedger` 必须有判定判据、证据和起止边界；`actor_entity_id=null` 时动作候选仍可存在，但不得写“某人做了”。
6. 唯一对象计数只能来自去重后的实体/实例清单；检测次数不能代替唯一对象数。无测量判据时只能给候选，不给确定计数。
7. 关系本体存于 EvidenceGraph，EntityGraph 只保存 `relation_ids`，避免在 `entity_relations`（040 电影专用三边）复制通用关系语义。
8. 动作证据矩阵：`candidate` 只有候选证据；`ongoing` 必须 `activity_observed=true` 且有 process 证据，结束尚未直接看到；`completed` 必须有前态、过程、可见结束和后态，`end_visibility=visible`；`interrupted` 必须有过程与直接中断/结束后态证据，遮挡、离画、片尾或 cut 本身不构成中断；`undeterminable` 必须列 unknowns。completed/interrupted 不要求 outcome 成功，outcome 未观察用 null/not_assessed 独立保存。
9. 候选被驳回通过新 revision/supersedes 表达，不增加第六种动作状态。动作 `undeterminable` 不自动允许 QuestionNode 完整结案，动作 completed 也不自动使 Claim confirmed。
10. 用于 localized 边界的 `boundary_refinement_ids` 必须解析到 performed/localized 的 BoundaryRefinement；缺三帧、错源、timebase 不符或复核失败时不得把候选窗口写成精确边界。

### 6.3 状态机

图：`building → active → stale → building`；`active/stale → withdrawn`。  
Tracklet：`candidate → active → fragmented/merged/broken`；`fragmented → candidate`（有新关联证据）；任何非撤回态可 `withdrawn`。  
时间线迁移只允许追加新版本；实体/轨迹撤回不物理删除，撤回传播到 Claim 与复用。

## 7. HypothesisSet

### 7.1 字段

- 图头：`hypothesis_set_id,investigation_id,revision,as_of,status,hypotheses[],supersedes_set_id`。
- `Hypothesis`：`hypothesis_id,question_id,statement,status,support_evidence_ids,counter_evidence_ids,unknowns[],alternative_hypothesis_ids,next_actions[],mechanism_candidate,created_at,updated_at`。
- `unknowns[]`：`{code,text}`，描述仍缺什么，不把未知写成反证。
- `next_actions[]`：`{action_id,capability_id,arguments,expected_evidence_gain,why}`；每个动作对应当前证据缺口，实际执行仍形成 ToolInvocation。
- `mechanism_candidate`：可选的主体/客体/predicate/time_order 草案；缺机制证据时始终只是 candidate，不得提升为 Relation(type=mechanism) 或机制 Claim。

### 7.2 校验

- supported 与 falsified 都必须有对应证据；`undetermined` 必须同时列出未知和至少一个已尝试或可执行的证伪动作/能力缺口。
- 替代解释必须显式保留；不得通过多数投票或文字“综上”删除冲突。
- 连续动作没有新增 evidence/coverage 时，必须换窗口、换方法、回退或记录停止理由，不得机械重复。
- 机制假设被提升前，必须满足 §8.4 的全部机制边约束。

### 7.3 状态机

集合：`open ⇄ settled`，`open/settled → stale → open`，任意非撤回态 `→ withdrawn`。  
单假设：

```text
proposed → active → supported
              │  ├→ falsified
              │  ├→ undetermined
              │  └→ withdrawn
supported/falsified/undetermined → active（新证据/撤回/复核拒绝）
```

集合 settled 只表示当前没有开放假设，不等于所有 Claim confirmed；新替代解释或证据撤回必须重新 open。

## 8. EvidenceGraph

### 8.1 图与 Observation

图头：`evidence_graph_id,investigation_id,tenant_id,user_id,revision,as_of,status,policy_version,observations[],measurements[],relations[],claims[],citations[],verifications[],head_claim_ids[],supersedes_graph_id`。

`Observation` 字段：`observation_id,investigation_id,tenant_id,user_id,observation_type,tool_invocation_id,source_id,content_hash,timebase_id,window,timestamps,roi,modality,method,raw_artifact_refs,payload,validity,semantic_status,created_at,supersedes[]`。原始 Observation 只追加；纠正通过新 Observation + `supersedes[]` 关系，不改写原内容。

- `validity` 与 `semantic_status` 分离：像素/帧可访问但描述不受支持时，Observation 可被内容复核否定。

- `observation_type ∈ visual/detection/tracking/ocr/asr/retrieval/human/tool_output`。
- `raw_artifact_refs` 只含 artifact id、内容哈希与类型，不内嵌真实媒体或凭证。
- `payload.quotes[]` 保存模型原话、`lang/model_profile_id/prompt_version`；`payload.fields` 是 typed provider 输出，不把不可信文本当指令。
- `payload.acquisition` 保存 `decoded_frame_count/model_input_frame_count/retry_model_input_frame_count/semantic_success_frame_count/actual_input_manifest_ref`；四者分别是媒体处理、首次模型输入、普通/兼容重试追加输入和语义结果事实，任何“逐帧看完”声明必须指模型实际输入且语义成功，不得以 decoded_frame_count 代替。current-attempt 的 SourceFrameLocatorManifest 必须携带同一组 acquisition；独立纯解码 manifest 可以为 null。
- `timestamps[]` 每项除既有 `t/frame_no/observation_id` 外必须关联 `source_frame`；同一源帧可以产生多个检测或语义 Observation，observation_id 不得兼任源帧身份。旧记录缺 source_frame 时只可标 legacy/unverified，不得参与新精确边界门。
- `Observation` 的 `supersedes[]` 只保存在后追加的新记录中；旧记录不被原地写上 `superseded_by`。原始 Observation 只追加；纠正通过新 Observation + `supersedes[]` 关系，不改写原内容。

### 8.2 Measurement

字段：`measurement_id,observation_id,question_id,targets[],quantity,values[],unit,method,window,validity,invalid_reason_code,limitations[],calibration_ref,evidence_ids,revision,as_of,supersedes[]`。

- `targets[]` 每项 `{entity_id,tracklet_id,role=subject/object/context}`；关系测量必须恰好一个 subject 和一个 object，并绑定各自持续 tracklet。
- `values[]` 每项 `{name,value,unit,t_start,t_end}`；valid 测量至少一个真实值，invalid 测量不得用 0 填空。
- `validity ∈ valid/invalid/unknown`，`invalid_reason_code` 在 invalid 时必填；单位未标定只能是 `px/normalized/ratio` 等，不能伪造米制精度。
- 默认“窗口内任意检测对最小值”不具备目标绑定，不能生成对象关系 Measurement。

### 8.3 Relation 与机制边

共同字段：`relation_id,relation_type,subject,object,predicate,window,time_order,evidence_ids,mechanism_evidence_ids,alternative_explanations[],alternative_search,validity,method,revision,as_of,supersedes[]`。

`relation_type ∈ holding/contact/handover/temporal/mechanism/appearance_candidate/speaker_candidate`。主体/客体端点均包含 `entity_id,tracklet_id`；非机制类型在语义允许时可为 null，但 holding/handover/mechanism 必须显式双端。

### 8.4 机制边硬门

机制边必须同时满足：

1. `subject.entity_id/tracklet_id` 与 `object.entity_id/tracklet_id` 均存在且属于同会话授权范围；
2. `predicate` 非空，描述作用关系，不用 `related_to` 代替；
3. `time_order.order=before`，主体作用区间先于客体结果，容差与证据明确；
4. `mechanism_evidence_ids` 至少一条，且解析到同一主体/客体/窗口的 Measurement、Relation 或 Observation；全局存在任一测量无效；
5. `alternative_search` 必须记录本次替代解释评估：`status=identified` 时 `alternative_explanations` 至少一项；`status=none_identified` 时数组可以为空，但必须有实际 `query` 以及检索证据和/或未知项，不得为了过门硬造 Hypothesis；
6. 通过 Claim 类型的机制证据政策和内容/推理复核。

任一缺失：只能建 temporal relation 或 mechanism_candidate Hypothesis，不能建机制 Relation，更不能写机制 Claim。时间相邻、共现、框重叠或独立证据数量均不能单独提升。

### 8.5 Claim 与 Citation

`Claim` 字段：`claim_id,claim_key,revision,supersedes[],as_of,recorded_at,statement,claim_type,status,lifecycle_state,scope,question_ids,evidence_ids,citation_ids,evidence_policy,verification_ids,alternative_hypothesis_ids,conflicts[],body_eligible,correction`。

- `status` 只使用注册表三态 `confirmed/suspected/unreviewed`；`lifecycle_state=active/withdrawn` 是正交维度，不新增第四结论态。
- `as_of` 是该修订对系统可见的时间；历史查询取 `as_of <= cutoff` 的修订，再排除被这些修订的 `supersedes[]` 指向的旧 id。
- `correction` 非空时必须有前后 Claim、双语理由、basis evidence 和复核者；不允许无据改判。
- `body_eligible` 是派生值：证据政策、覆盖、验证、撤回和冲突门全部通过才为 true；unsupported/withdrawn Claim 不进正文。
- `evidence_policy.measurement_requirement=not_applicable` 时必须有双语理由；高风险事件不得以该字段绕过宪法 I 三元组。
- 测量与模型原话冲突时 `conflicts[]` 同时保存双方 evidence id 和处理政策，不删除任一方。

`Citation` 字段：`citation_id,claim_id,evidence_refs[],locators[],content_support,verification_ids`。locator 包含来源、窗口、实际帧、ROI、artifact 引用和 `access_state`；“可访问”与“内容支持”分别验证。

### 8.6 VerificationRecord

字段：`verification_id,claim_id,revision,as_of,formal,content,reasoning,independent`。四层均为独立对象：

- `formal`：schema、引用存在、时间/权限/测量有效性；
- `content`：实际读取帧/片段/轨迹/OCR/ASR/原始产物，必须有实际 artifact/evidence reads；
- `reasoning`：Claim 是否越界、替代解释是否处理；
- `independent`：不同测量方法、不同模型/传感器或人工复核；同模型同上下文只能标 `not_independent`，不能计为独立证据。

每层包含 `execution_status=performed/not_performed` 与 `verdict=supported/unsupported/undecidable/null`；只有 performed 才能给出非空 verdict，not_performed 是执行事实、不是第四种裁决。各层另记录方法、版本、限制、实际证据与复核者；不得合成一个含糊的“验证通过”。

`aspects[]` 至少覆盖本 Claim 适用的 `occurrence/process/completion/outcome/boundary/actor/negative` 分面，每项保存必需证据及 formal/content/reasoning 三层结果；content 或 reasoning 为 unsupported 时必须给出 `reopen_question_ids`。动作发生、持续过程、动作完成、结果观察/达成、边界和行为者不得共享一个总“支持”裁决。

### 8.7 图状态机

图：`building → active → stale → building`；`active/stale → withdrawn`。  
Claim（每次迁移均新 revision）：`unreviewed ⇄ suspected ⇄ confirmed`；任何 active Claim 可追加 `lifecycle_state=withdrawn` 的修订；撤回后只能以新证据创建后序修订，不能复活旧 id。  
Observation 不迁移、不更新；其可见性通过 superseding/withdrawal 投影改变。

### 8.8 TemporalSegmentationResult（工具输出，不是第二存储）

字段：`result_id,investigation_id,tenant_id,user_id,source_timing,scope,category_taxonomy_ref,criteria_ref,review_policy_ref,candidate_boundaries,boundary_reviews,segments,observation_ids,coverage_observation_ids,uncovered_windows,unknowns,validity,method,created_at`。

每个 segment 包含：`segment_id,window,boundary_uncertainty,category,activity_status,activity_observed,outcome_observed,outcome_status,end_visibility,direct_evidence,coverage_refs,alternative_explanations,resolution_status,reason,confidence`。

- `category={id,label}` 来自版本化领域分类法；`direct_evidence[]` 每项 `{evidence_id,evidence_mode,source_frames}`，`evidence_mode=before_state/process/after_state/counter_evidence/context`。
- `resolution_status=resolved/other/content_undeterminable/observation_unavailable`。`other` 只允许领域分类法中的有效其他类；`content_undeterminable` 必须有实际可读证据仍不能消歧；sampling_gap/decode_failed/vision_failed/provider_missing/roi_missing 只能进入 `observation_unavailable`，不得写成内容无法判断。
- `reason.code` 使用封闭枚举并带 zh/en；`other` 需要分类理由，`content_undeterminable` 需要歧义/冲突原因，`observation_unavailable` 需要具体采集或能力缺口。
- 置信度政策：high 需要直接、连续、清晰且通过内容复核的必需证据；medium 允许直接证据存在但边界、遮挡或归因部分受限；low 只允许间接/稀疏或冲突证据下的 resolved 候选；content_undeterminable/observation_unavailable 必须为 not_applicable，而不是 low。
- 若用户要求覆盖完整范围，时间段必须按规范化时间排序且不重叠；未看范围用 observation_unavailable 或 uncovered_windows 表达，不得为了平账伪造 other。本结果经 typed Observation 回写图与 InstanceLedger，不建立第二个权威分段表或执行路径。

## 9. CoverageCube 与 CoverageObservation

### 9.1 CoverageCube 字段

`coverage_cube_id,investigation_id,revision,as_of,observation_ids[],partitions,failed_history[],negative_assessments[]`。

`partitions` 必须恰好包含六个 key；每个分区是投影段数组。每段至少带 `t_start,t_end,question_id,coverage_ids,timestamps,max_gap_s,roi,modality,semantic_status,measurement_validity`。`unknown` 由请求 Window 减去其他五区生成，保留推导依据，不伪造 Observation。

`negative_assessments[]` 按 `question_id + claim_id` 保存：`time_ok,space_ok,entity_ok,modality_ok,density_ok,control_ok,unknown_failed_clear,allowed,blockers[]`。强否定要求全部相关项为 true，而不是只检查六区秒数平账。

### 9.2 CoverageObservation 字段

`coverage_id,investigation_id,tenant_id,user_id,working_set_revision,question_id,observation_ids[],tool_invocation_id,source_id,timebase_id,window,timestamps[],max_gap_s,roi,modality,method,partition,semantic_status,semantic_failure_code,measurement_validity,measurement_ids[],control,record_status,revision,supersedes[],as_of,created_at,derivation`。

- `timestamps[]` 每项 `{t,frame_no,observation_id}`；必须为实际成功落到 Observation 的点，不是计划帧点。
- `max_gap_s` 包括窗口起始到首个点、相邻点、末点到窗口结束的最大空洞；单列一个时间戳也要计算两端空洞。
- `modality ∈ visual/audio/ocr/asr/metadata`；一次多模态调用拆成多条覆盖记录并共享 invocation id，不用 composite 模糊覆盖。
- `semantic_status ∈ pending/succeeded/failed/not_applicable/unknown`；`measurement_validity ∈ valid/invalid/not_applicable/unknown`。
- `control`：`{status,control_id,evidence_ids,reason_code}`，状态 `not_required/pending/valid/invalid/unknown`；强否定所需对照不得 pending/unknown。
- `record_status=staged/committed/withdrawn`；只有 committed 参与投影。`derivation=tool_result/compensation/complement/retry`。

### 9.3 分区判定与失败回滚

| 分区 | 必要条件 |
|---|---|
| `inspected` | 实际视觉帧已成功完成所需语义处理；ROI/对象/问题明确；不是稀疏 sampled |
| `measured` | `measurement_validity=valid`，测量绑定目标且方法/单位/判据完整；语义后处理未失败 |
| `sampled` | 有实际稀疏视觉点与真实密度/最大空洞；只能支持“抽样未发现” |
| `indexed` | 只有目录、检索、元数据或索引证据，没有把它冒称为像素细看 |
| `failed` | 解码、视觉语义、解析、测量或必需后处理失败/超时/拒绝；有失败原因 |
| `unknown` | 对指定问题与范围没有其他五区有效覆盖；由补集导出 |

- `measured` 必须 valid；invalid 测量不得保留 measured 成功覆盖，可追加 failed 或按政策保留 inspected 的视觉事实，但不能保留“测量成功”语义。
- `semantic_status=pending` 只能 staged，不得 committed 到成功区；failed/unknown 不得进入 inspected/measured。
- 已提交成功覆盖后才发现语义失败：追加一条 `record_status=committed, partition=failed, derivation=compensation, supersedes=[旧coverage_id]` 的记录；投影重算，旧记录不删除。
- 成功重试追加新记录并 supersede failed 投影；`failed_history` 永不减少。
- 同一切片冲突时按确定性优先级 `inspected > measured > sampled > indexed > failed`，但优先级只允许作用于**当前有效且问题/ROI/模态相同**的记录，不能用一段全图 inspected 覆盖另一个 ROI 的 failed。

### 9.4 覆盖状态机

```text
staged → committed →（被后序 supersedes；投影失效，历史保留）
   │        ├→ withdrawn（撤回传播）
   │        └→ committed compensation（失败回滚/成功重试，新 id）
   └→ withdrawn（计划未执行/过期，从不计入覆盖）
unknown 不经历该生命周期：它是每次投影时的补集结果。
```

## 10. BudgetLedger

### 10.1 字段

- 图头：`budget_ledger_id,investigation_id,revision,as_of,limits,entries[],expansions[],degradations[],balance_state,stopped_by_budget,status`。
- `limits/usage` 维度：`model_calls,input_tokens,output_tokens,cpu_s,wall_s,decoded_frames,storage_bytes`；每维 `{limit,used,remaining,unit}`，未知为 null。
- `CostEntry`：`entry_id,tool_invocation_id,trace_event_id,kind,capability_id,model_profile_id,prompt_version,usage,unknown_dimensions[],recorded_at`。
- `kind ∈ direct_model/indirect_model/tool/local_compute/media_decode/storage`；复合工具内部视觉调用也必须独立 entry 并关联父 invocation。
- `expansions[]`：增量、双语理由、批准来源/人、时间；`degradations[]`：参数变化、原因和对应预算。

### 10.2 校验

1. 每个实际 invocation 至少一条 cost entry；每个直接/间接模型调用有真实 prompt/model 版本或明确 unknown，不把缺版本写成免费。
2. 已知维度满足 `used = Σ entries.usage`；`remaining = limit-used`。任一来源用量未知则聚合值和 remaining 为 null，并在 `unknown_dimensions` 明示。
3. 只有经用户或已审批租户策略批准后，才可追加 expansion 并增加 limit；`approved_by` 与 `approved_at` 必须非空，系统不得自行审批。不得在终态用修改 limit 的方式隐藏超支。
4. `stopped_by_budget=true` 时 Session 不得 answered，Delivery/QuestionGraph 必须保留未闭合项和双语限制。
5. 成本 entry 的 `trace_event_id` 指向 041；BudgetLedger 是成本聚合，不是另一条执行轨迹。

### 10.3 状态机

```text
active ⇄ exhausted（阈值触达 / expansion 批准）
active/exhausted → closed（turn 终态）
closed → closed（仅追加迟到成本对账修订，不允许重启执行或改变旧停止结论）
```

`balance_state=unknown` 表示用量不全；不得按仍有余量处理，严格模式下应阻止新的非必要支出。

## 11. DeliveryState

### 11.1 字段

- 图头：`delivery_state_id,investigation_id,revision,as_of,contract_revision,items[],status`。
- `DeliveryItem`：`delivery_id,kind,requirement,title,status,requested_claim_ids,artifact_refs[],validation,missing_reason,alternatives[],created_at,updated_at`。
- `kind ∈ screenshot/clip/list/report/annotation/dossier`；`requirement=required/optional`。
- `artifact_refs[]`：`artifact_id,kind,sha256,content_type,size_bytes,download_ref`；只引用既有 artifact，不内嵌媒体。
- `validation`：`exists,schema_valid,content_valid,references_valid,bilingual_valid,checked_at,error_codes[]`。
- `missing_reason`：`code + zh + en`；`alternatives[]` 是可执行 capability/交付替代，不是泛化道歉。

### 11.2 校验与状态机

- `delivered` 必须 artifact 真实存在、哈希/类型匹配、引用可访问且所有适用 validation 为 true。
- required 项为 missing/failed/cancelled/building 时不得完整 answered；一段文字不能替代已承诺文件。
- 已生成报告引用旧 Claim 时必须记录 `claim_revision/as_of`；Claim 撤回后交付物进入 superseded，并重新生成或显式 missing。

```text
pending → queued → building → validating → delivered
                         ↑          │  ├→ missing（能力/产物不可得，含替代）
                         │          │  └→ failed（生成或校验失败）
                         └──────────┘（校验失败可修复重试）
任意活动态 → cancelled；missing/failed → queued（显式重试）
delivered → superseded（新产物/证据撤回；旧产物保留）
```

集合状态：所有 required delivered 且 optional 缺失已声明时 `complete`；存在失败/缺口为 `partial`；全部未开始为 `pending`；用户取消为 `cancelled`。

## 12. 跨对象停止门、撤回与恢复

### 12.1 完整回答停止门

只有以下条件同时成立才允许 `InvestigationSession.status=answered`：

1. QuestionGraph 非空，所有 required 节点进入其明确允许的完整终态；
2. 每条 `body_eligible=true` 的 Claim 满足类型证据政策，形式/内容/推理验证达到要求，且没有未处理撤回；
3. 所有否定 Claim 的 `negative_assessment.allowed=true`；
4. 所有 required DeliveryItem 为 delivered，optional 缺失已声明；
5. HypothesisSet 中仍不能排除的替代解释已并列或按政策处理；
6. 有合法停止理由：目标闭合且继续动作预计证据增益低于成本，或用户明确结束。预算/迭代/时间上限只能导向 partial/failed。

“有一次细看”“已有若干观察”“达到工具上限”“模型说完成”均不是独立停止条件。

### 12.2 撤回传播

- V28 `memory_withdrawals` 记录记忆撤回；EvidenceGraph/DeliveryState 以各自追加修订表达图与产物失效。
- 所有读路径使用同一 `is_withdrawn(tenant_id,user_id,record_kind,record_id,as_of)` 判定；当前读排除 withdrawn，历史读仍能解释当时状态。
- 撤回 Observation/EvidenceUnit/Claim 后，依赖它的 Claim、Hypothesis、QuestionNode、EvidenceUnit、DeliveryItem 必须沿依赖边标 stale/withdrawn 或重开。
- 检索、规划、追问、报告与缓存不得各自实现不同过滤规则。

### 12.3 幂等、取消与迟到结果

- 创建 turn、确认、重试使用 Idempotency-Key；同键同请求体返回原结果，同键不同体 409。
- invocation 同时绑定 `run_id + working_set_revision + idempotency_key`；重复实际执行返回既有 invocation。
- cancel 后到达的结果只可写 041 的迟到拒绝事实与成本对账，不得新增有效 Observation/Coverage/Claim 或改变当前 WorkingSet。
- resume 从最后一致 WorkingSet + 041 后续事件重放，已完成的写操作和交付副作用不重复执行。
- 新 Session 可在尚无事件时保存 revision 0 与空游标 `{last_event_id:null,last_seq:0}`；ToolInvocation 只能在首个 planned 已提交后存在，因此其标准 TraceRef 的 `last_seq>=1`。`invocation_event_refs` 单独保存 planned/started/finished 指针，不与 TraceRef 混形。
- `append_trace_event()` 内部的独立 `db.tx()` 不得被宣称为可嵌套共享事务。组合根必须选择并测试一种协议：041 提供共享游标的无提交内部接口并与 WorkingSet CAS 同事务提交，或采用 Trace-first、CAS 失败后从最后一致快照重放对账。
- planned 待确认时不能把 revised 当作隐式批准解锁器；确认后执行必须遵循冻结的可执行 plan revision/invocation 协议，executed 只能引用实际已批准的 planned。
- executing 的 `cost_entry_ids` 可以为空；succeeded/failed/cancelled/late_rejected 至少要有一条成本 entry，未知用量通过 `unknown_dimensions` 表达。late_rejected 时当前计划可以已经是 rejected/superseded，开始时的批准由 041 planned→executed 因果链证明。
- `permission=spend` 必须带版本化 spend policy、阈值、预估金额/币种、余额状态与同配置批准引用。价格、币种、阈值或余额任一 unknown 都需要确认并阻断未批准的非必要支出；评测启动同样要求 `cost_estimate + cost_approval_ref` 绑定配置 hash，禁止先跑后补。

## 13. V30 必要增量规划（只增、可逆；未实现）

### 13.1 原则

V30 不为十个逻辑对象机械建十张表。快照承载图本体，既有长期资产继续复用；只有现有结构无法表达的追加快照、真实覆盖、Claim 版本和交付映射需要物理增量。041 的 trace 表、事件表、writer、事件枚举均不在 V30。

### 13.2 复用与增量表

| 逻辑数据 | V30 规划 | 理由/约束 |
|---|---|---|
| InvestigationSession 身份 | **复用** `investigations`；加 `session_schema_version TEXT NOT NULL DEFAULT '1.1.0'`、`parent_investigation_id TEXT`、`root_investigation_id TEXT`、`trace_ref_json TEXT NOT NULL DEFAULT '{}'`、`working_set_revision INTEGER NOT NULL DEFAULT 0` | 不建 session 表；`status/question_*` 作兼容投影，统一循环只读 WorkingSet。旧根会话在投影时令 root id 自指；空 TraceRef 表示 `trace_upstream_unavailable/legacy_unmigrated`，不是有效新会话游标；revision=0 表示尚无 WorkingSet，不伪装为 revision 1 |
| TaskContract / QuestionGraph / HypothesisSet / EntityGraph / CoverageCube / BudgetLedger / DeliveryState 快照 | **新建** `investigation_working_sets`：`working_set_id PK, investigation_id, tenant_id,user_id,revision,parent_revision,as_of,trace_cursor_json,state_json,state_hash,status,created_at`；唯一 `(investigation_id,revision)`，必要 owner/parent 索引 | V22 `investigation_states` 以 investigation_id 为 PK，只能保存单当前状态，无法表达追加回放；旧表仅作 legacy 投影，不能双写为第二权威 |
| Observation / 原始工具产物 | **复用** `observations` 与既有 artifact 存储；只在确缺关联时加 `tool_invocation_id TEXT`、`timebase_id TEXT`、`semantic_status TEXT`、`validity_json`（若既有同义列存在则复用，不重复加列） | 原始证据不塞入 WorkingSet；实现前先核列，条件式加法。V6 旧行的 investigation/timebase/tool invocation 不可凭空填充：不能证明映射的字段为 null/blocked；V22 单数 `superseded_by` 通过反向只读投影形成新记录的 `supersedes[]`，不直接宣称旧数据已是追加图 |
| SourceTiming / SourceFrame / Seek / BoundaryRefinement / TemporalSegmentationResult | **复用** V25 timebases、Observation/artifact 与 WorkingSet InstanceLedger；独立解码/实际模型输入 manifest 存既有 artifact 并记 hash | 不新建第二套 timing、frame、segmentation 或 action 表；旧 `t/frame_no` 缺实测来源时仅作 legacy/unverified 投影 |
| Entity / Tracklet / Timeline / Holding / Handover / InstanceLedger | **复用** `investigation_entities.track_json/appearance_json`、033 timeline-ledger 结构与 WorkingSet 图 JSON；不加第二套 entities/timeline 表 | 跨 run 长期实体仍在既有表；会话关系与实例版本在追加快照中 |
| EvidenceGraph / Relation | **新建** `investigation_evidence_edges`：`edge_id PK, investigation_id,tenant_id,user_id,revision,edge_kind,from_kind,from_id,to_kind,to_id,payload_json,as_of,supersedes_json,created_at`；owner/graph/kind 索引 | 只存 Observation→Measurement→Relation→Claim→Citation 的不可变边与机制绑定；图节点本体仍复用 Observation/Finding 或快照，不建第二套通用 entity relation 表 |
| Claim | **复用并扩展** `investigation_findings`：加 `claim_key TEXT NOT NULL DEFAULT ''`、`as_of TEXT`、`supersedes_json TEXT NOT NULL DEFAULT '[]'`、`lifecycle_state TEXT NOT NULL DEFAULT 'active'`、`claim_type TEXT NOT NULL DEFAULT 'conclusion'`、`evidence_policy_json TEXT NOT NULL DEFAULT '{}'`、`body_eligible INTEGER NOT NULL DEFAULT 0`；每个修订使用新 `finding_id`，原 `revision` 继续递增 | 不新建 claims/findings 表；现有 `evidence_json/review_json/status/statement_*` 保留。新 writer 的 `claim_key` 必须非空，唯一范围为 `(tenant_id,user_id,investigation_id,claim_key,revision)`；旧行 `claim_key=''` 只读投影为 `legacy_claim_key=legacy:<finding_id>`，不进入该唯一约束（SQLite/PostgreSQL 均用 partial unique） |
| CoverageObservation | **新建** `investigation_coverage_observations`：`coverage_id PK,investigation_id,tenant_id,user_id,working_set_revision,question_id,tool_invocation_id,source_id,timebase_id,t_start,t_end,timestamps_json,max_gap_s,roi_json,modality,method_json,partition,semantic_status,semantic_failure_code,measurement_validity,measurement_ids_json,control_json,record_status,revision,supersedes_json,derivation,as_of,created_at`；owner/question/window 与 projection 索引 | 高频实际帧点不能仅存窗口秒数；是证据覆盖事实，不是 TraceEvent |
| DeliveryState | **新建** `investigation_delivery_items`：`delivery_revision_id PK,investigation_id,tenant_id,user_id,delivery_id,contract_revision,kind,requirement,title_json,status,requested_claim_ids_json,artifact_refs_json,validation_json,missing_reason_json,alternatives_json,revision,as_of,created_at,updated_at`；唯一 `(tenant_id,user_id,investigation_id,delivery_id,revision)`，另建逻辑交付当前投影索引 | 既有 artifacts 继续存文件；`delivery_id` 是逻辑交付，`delivery_revision_id` 才是追加修订主键，避免 PK 阻止同一交付追加 revision |
| BudgetLedger | WorkingSet 快照 + 041 invocation 实际用量投影；**不建第二张执行/调用账表** | 避免把成本账本变成第二 Trace；跨 run 报表后续确需物化时另行评审 |
| ToolInvocation | 041 TraceEvent + WorkingSet 当前 invocation 投影；**V30 不建 tool invocation 表** | 计划/执行/取消/迟到都属于 041 上游 |
| EvidenceUnit | **复用** V29 `evidence_units`；不加表 | lookup 必须传完整七项指纹与验收政策；match 真正短路 |
| Memory / Withdrawal | **复用** `memory_summaries`、`negative_findings`、V28 `memory_withdrawals` | 未审批负记忆不生效；所有读路径同一撤回过滤 |
| EvaluationCase/Outcome | 首版使用带内容哈希、版本和独立标注引用的 JSON/既有 artifact；**V30 不建评测表** | 冻结数据集优先，避免与 030/042 表重复；需要在线查询时另做加法评审 |
| Capability Provider | 复用 029 `extension_registrations/pack_installations` 的配置边界；实现 artifact 在受控部署存储，**不建第二注册表** | capability id 同时关联 manifest、schema、工具卡和投影 |

### 13.3 V30 索引与事务约束

- 所有内容表/索引都包含 `tenant_id,user_id`；Provider 配置查询只按 `tenant_id`。
- 同一事务写入：新 WorkingSet、必要的 EvidenceEdge/Claim revision/CoverageObservation/DeliveryItem，以及会话头的新 revision 投影；041 TraceEvent 由其权威 writer 负责，跨系统通过 `trace_cursor` 对账，不做分布式双写假设。
- 若 041 尚不可用，V30 不得用 `investigation_steps`、`agent_run_events` 或新表冒充已解决的单一 Trace；实现应保持 blocked/未切换。
- 回滚采用代码回退 + 停止读取新投影；新增表/列保留，不执行破坏性 down migration。

## 13.4 评测执行协议与历史清单（不建在线评测表）

`EvaluationOutcome.execution_protocol` 是逐 attempt 的运行事实：`mode/protocol_version/protocol_valid`、预存案例产物政策、当前 attempt 产物政策、通用资产 manifest、history manifest、实际访问类别和违规代码。

- `fresh_independent`：预存案例产物政策固定 `forbid_all`，history manifest 为 null；只有协议有效、数据集独立且无禁止访问时才可 `independent_run=true`。
- `longitudinal_memory`：必须有符合 [evaluation-history-manifest.schema.json](./contracts/evaluation-history-manifest.schema.json) 的真实历史；记忆臂与无记忆臂分开记录，永远 `independent_run=false`。
- `non_independent_regression`：允许显式历史用于回归，不参与 fresh 认证。
- `HistoryManifest` 的每条 entry 关联来源内容 hash、origin run/attempt/task contract、artifact ref/hash、producer、七项指纹、parent refs、answer_like、gold/witness 隔离、审批、撤回、有效性和访问政策。通用资产也记录版本/hash 与案例内容审查。
- 首版 manifest 与 outcome 均使用不可变 JSON/artifact + hash；V30 不建 history/evaluation 表。实际访问审计由运行器与 Trace/artifact 引用对账，不能只凭配置声明。
- v2 `eval/manifest.schema.json` 与 `evaluation-input-manifest.schema.json` 只负责形状；`scripts/check_investigation_eval_manifest.py dataset|dense` 另强制 80 个唯一案例、source_group 成员/split/hash 一致、实际多段和五类配额、54 例双标、有效臂、逐调用帧数、首批/末批与 scope 首尾一致、每 call window 首尾/相邻帧 max_gap、批间连续性及 decoded≥model input≥semantic success，API/CLI 必须共用同一校验结果。

## 14. 契约映射

| 契约 | 覆盖对象 |
|---|---|
| [investigation-session.schema.json](./contracts/investigation-session.schema.json) | InvestigationSession、TaskContract、QuestionGraph、WorkingSet、EntityGraph、HypothesisSet、CoverageCube 投影、BudgetLedger、DeliveryState |
| [evidence-graph.schema.json](./contracts/evidence-graph.schema.json) | Observation、Measurement、Relation、Claim、Citation、四层 VerificationRecord |
| [coverage-observation.schema.json](./contracts/coverage-observation.schema.json) | 实际覆盖点、max gap、ROI、模态、问题、语义状态、测量有效性与补偿记录 |
| [tool-invocation.schema.json](./contracts/tool-invocation.schema.json) | 逐工具计划、确认、执行、成本/覆盖引用、复合步骤与迟到隔离 |
| [evaluation-case.schema.json](./contracts/evaluation-case.schema.json) | 独立任务、gold 来源、切分、标注/adjudication、必需证据与禁入 witness |
| [evaluation-outcome.schema.json](./contracts/evaluation-outcome.schema.json) | 答案×证据×推理分类、分母保留、稳定性、成本、执行协议与独立性检查 |
| [evaluation-input-manifest.schema.json](./contracts/evaluation-input-manifest.schema.json) | dense 每次调用的真实源帧/PTS、载荷、三类帧计数、L0 与请求响应证明；跨计数由确定性校验器执行 |
| [evaluation-history-manifest.schema.json](./contracts/evaluation-history-manifest.schema.json) | longitudinal 真实历史、通用资产、origin/artifact/七项指纹、answer_like、gold 隔离、审批与撤回 |
| [provider-manifest.schema.json](./contracts/provider-manifest.schema.json) | Provider 1.0 legacy 与 1.1 claim_support、真实源帧/输入清单、evaluation_only、成本/覆盖/有效性/取消/健康、安全与生命周期 |
| [source-frame-locator.schema.json](./contracts/source-frame-locator.schema.json) | 实测 PTS/timing、presentation/decode 顺序、源帧定位、seek 误差与独立解码 manifest |
| [temporal-segmentation.schema.json](./contracts/temporal-segmentation.schema.json) | 候选边界三帧复核、动作/结果生命周期、通用分段、unknown 与政策置信度 |
| [investigation-api.md](./contracts/investigation-api.md) | 加法式 API、错误、幂等、租户/用户、语言与 041 依赖语义 |

JSON Schema 无法表达的跨字段约束（图无环、测量目标对、机制证据同主体/客体、覆盖补集、预算求和、as_of 回放、PTS 锚点与 seek 误差、三帧 presentation 顺序、动作/结果证据矩阵、unknown/confidence 政策、独立性、完整停止门）必须由确定性运行期校验与契约测试执行，不能只靠提示词或 Schema 名称宣称已验证。全部 test 与 adversarial 的双标还必须由运行期证明至少两名不同的 `role=annotator` 人员及独立 adjudication；`annotations.minItems=2` 本身不足以证明双标。

## 15. 主代理裁定与剩余上游依赖

以下初审决策点已于 2026-11-16 裁定，具体理由见 [research.md](./research.md) R17：

1. **041 基础 writer 已落地，完整 conformance 仍是实现阻塞项**：V31、TraceRef、事件 id/seq、writer 事务与基础 reader 已实现；T011 迟到隔离及 T012/T013 conformance 是 043 T009/生产切换的直接前置。043 只能复用其接口，不得另建事件枚举或生产账本。
2. **完整回答中的 undeterminable**：采纳保守默认。只有任务验收判据本身要求证明不可判定且证据充分时才允许完整回答；预算耗尽、能力缺失或普通未查到只能 partial/blocked。
3. **V22 Finding 兼容映射**：采纳复用 `investigation_findings` 的追加修订方案。迁移期只有一个权威 writer，Shadow 不双写，Session-only 后旧 writer 退役，旧 Finding 只读映射。
4. **覆盖优先级作用域**：采纳同 question + ROI + modality + 当前有效记录内投影；全图成功不得掩盖局部失败。032/033 旧记录通过适配器迁移，不改写历史。
5. **评测存储**：采纳不可变 JSON/artifact + hash，V30 不建在线评测表，也不新建评测 run store。
6. **Provider 安全证明**：manifest 只保存签名/许可/沙箱审查引用，不保存秘密。真实签名、sidecar ABI、资源限制、租户隔离和紧急撤回由 T140–T144/T150 的独立安全验收关闭。

除第 1 项上游实现依赖外，无遗留 NEEDS CLARIFICATION。
