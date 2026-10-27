# Data Model: 视频深度推理（012）

**Date**: 2026-10-24 · **Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md)

## 1. 设计原则

1. **证据不复制**：Observation / Claim / Citation 继续使用 011 的表与模型；记忆层只读取、派生与索引。
2. **追加与版本化**：证据、摘要、负记忆、运行事件只追加；纠错产生新版本，不改写历史。
3. **派生值可重算**：时间结论来自证据，覆盖来自真实帧时间，成本总额来自调用明细。
4. **命中不可丢**：候选的最终观察窗口必须包含原始命中区间。
5. **独立性与可引用性分离**：一帧可以独立引用，不代表它来自一个独立证据组。
6. **执行与证据分离**：运行完成不等于证据充分；答案充分也不等于具备否定资格。
7. **数据库可恢复**：持久事件是进度事实源，进程内通知只是低延迟优化。
8. **租户隔离**：内容查询强制 `tenant_id + user_id`，配置查询强制 `tenant_id`；越权与不存在同形 404。
9. **历史不改写**：新契约带版本；v1 schema 和历史 RunRecord 保留，由读取适配层处理。
10. **目标先于题型**：TaskContract 表达开放用户目标；T1–T8 仅是评测标签，不是封闭路由枚举。
11. **计划可改但不越权**：TaskGraph 可版本化修订，执行前由确定性 Policy 校验依赖、预算、权限与能力前提。
12. **模型按子任务路由**：CapabilityDescriptor 描述能做什么，RoutingDecision 记录为何选它；快／强不是固定整 run 标签。
13. **初步不等于已验证**：AnswerSnapshot 版本化保存部分结果与最终结论，任何变化都可比较证据差异。
14. **界面与运行同源**：前端任务图、时间轴、证据矩阵与渐进回答均由 RunRecord／Plan／Event 投影，不维护本地假状态。
15. **否定分层**：video_grounding、问题相关范围与否定资格共同决定“无关／不可核实／无法确认／没有”，任何单一路由或模型否定都不能绕过 Answer Gate。
16. **可靠性有适用域**：ReliabilityAssessment 是回答版本的一部分；档位必须能追溯到适用校准与风险码，域外和无校准保持 unassessed。
17. **报告不另起事实源**：ReportContract 只投影固定 AnswerSnapshot 与已授权 Claim/Citation；报告改版或来源更新产生新报告版本。
18. **改进不自我改写**：Correction 只影响当前／关联运行；FeedbackRecord 经审核后才可进入评测；生产资产只能由 ImprovementRelease 受控变更并保留回滚版本。
19. **规则原文与执行语义分离**：AnalysisRule 保留用户原文、来源、typed 参数、范围、状态和版本；只有 accepted 规则可执行，确定性工具不得静默改写阈值或操作符。
20. **产物不是新事实源**：EvidenceArtifact 是不可改原帧上的派生标注层；overlay 可重算，来源 Observation／Citation／轨迹／测量与回答版本必须闭合，产物不产生独立 corroboration group。

## 2. 存储总览

| 数据 | 存储 | 目标状态 |
|---|---|---|
| 视频资产 | `videos`（既有） | 复用 |
| 关键帧/段向量 | `index_records` / `index_vectors`（既有） | 复用 V13 `segment_id` |
| 观察 | `observations`（既有 V6） | 复用，扩展 `extensions` |
| 结论 | `claims` + `claim_evidence`（既有 V6） | 复用 |
| 事件 | Event v4 JSON + 任务产物 | 复用 |
| 轨迹/测量 | `perception.json` 任务产物 | 复用，经记忆适配读取 |
| 运行记录/轨迹/账本 | `agent_run_records`（既有 V6） | 扩展 v2 JSON，不改写历史 |
| 派生证据产物 | 来源 ReasoningRun 关联的不可变 EvidenceArtifact JSON＋既有受权对象内容 | 新增；原帧不改写，由 annotate 节点追加版本 |
| 报告 | 派生 ReasoningRun 的不可变 ReportContract JSON | 新增；源运行只存受权链接 |
| 改进反馈 | 既有受权审计存储中的 FeedbackRecord | 新增；普通 run／trace 不返回正文 |
| 改进发布 | 配置版本清单＋审批／灰度／回滚审计记录 | 新增 ImprovementRelease，不直接改历史版本 |
| 分层段 | `temporal_segments` | 复用 V13 |
| 语义摘要 | `memory_summaries` | 复用 V13 |
| 负记忆 | `negative_findings` | 复用 V13，增加发布资格校验 |
| 运行事件 | `agent_run_events` | **新增 V14** |
| 评测题 | `eval/dr_v1.yaml` | 文件，不入库 |

V14 关系迁移只新增事件表；CandidateWindow、TimeAssertion、Coverage v2、ModelCallRecord 与 v2 rounds 存在 RunRecord JSON，不另建重复证据表。EvidenceArtifact 使用来源运行关联的不可变 JSON 和既有受权对象内容；报告使用派生运行的不可变 JSON；反馈使用受权审计记录，发布使用配置版本与审计记录。四者的仓储必须支持按 ID、版本和属主定位，不得只存在浏览器、事件 payload 或临时日志中。产物内容可重算，但删除来源视频／证据后必须不可访问；本设计不引入 V15。

## 3. 关系库迁移

### 3.1 V13 既有资产（保留）

#### `temporal_segments`

关键字段：`segment_id/tenant_id/user_id/video_id/task_id/parent_id/level/t_start/t_end/method/version/change_score/keyframe_count/attributes_json/created_at`。

约束：
- `t_start < t_end`，且落在解码实测时长内；
- 同一 `video_id + level + version` 下段互不重叠；
- `window → segment → chapter → video` 的父级必须属于同一视频；
- 索引覆盖 100% 时长，或所有缺口进入 Coverage/负记忆；
- 编码器或构建版本变化后，旧版本标 stale，不得用于新否定结论。

#### `memory_summaries`

关键字段：`summary_id/tenant_id/user_id/video_id/task_id/kind/t_start/t_end/content_zh/content_en/evidence_ids_json/method_json/version/created_at`。

约束：双语非空；至少一条可解析 Observation；摘要不得进入 `claim_evidence`，也不得作为独立证据。

#### `negative_findings`

关键字段：`finding_id/tenant_id/user_id/video_id/task_id/subject/t_start/t_end/method/coverage_json/index_version/reason/created_at`。

约束：
- coverage 使用 Coverage v2 的相关范围、真实采样、索引版本与否定资格；
- `index_version` 必须与当前版本一致；
- `model_unavailable/not_indexed/decode_failed/budget_exhausted` 不得升级为“未发生”；
- 只有 `negation_eligible=true` 且 Answer Gate 通过时，才可支持 `refuted`。

#### `index_records.segment_id`

旧记录允许 `segment_id=''` 并继续普通检索；深推理要求有效段映射，或使用明确声明的固定窗回退。固定窗回退不能伪造锚点，也不能宣称精确时刻。

### 3.2 V14 `agent_run_events`

```sql
CREATE TABLE IF NOT EXISTS agent_run_events (
  event_id      TEXT PRIMARY KEY,
  tenant_id     TEXT NOT NULL,
  user_id       TEXT NOT NULL,
  run_id        TEXT NOT NULL,
  seq           INTEGER NOT NULL,
  type          TEXT NOT NULL,
  round_index   INTEGER,
  payload_json  TEXT NOT NULL DEFAULT '{}',
  created_at    TEXT NOT NULL,
  UNIQUE (run_id, seq)
);

CREATE INDEX IF NOT EXISTS idx_agent_run_events_owner_seq
  ON agent_run_events (tenant_id, user_id, run_id, seq);

CREATE INDEX IF NOT EXISTS idx_agent_run_events_run_seq
  ON agent_run_events (run_id, seq);
```

约束：
- `seq >= 1`，在同一 run 内严格递增；`round_index` 仅轮次事件非空且从 1 开始。
- `run_id` 必须属于同一 `tenant_id + user_id`；所有读取同时带这三个键。
- `(run_id, seq)` 唯一是最终幂等约束；事件业务内容不可更新。
- `payload_json` 必须符合 `run-event.schema.json` 的白名单与大小限制，不保存 prompt 原文、密钥、本地路径或完整模型响应。
- 事件不是证据；模型原话与证据仍写 Observation，事件只保存其 ID、状态和安全摘要。

**顺序分配**：PostgreSQL 在短事务中锁定对应 run 行后取 `MAX(seq)+1`；SQLite 使用 `BEGIN IMMEDIATE` 短事务实现同等串行化。唯一冲突只重试序号分配，不重放模型调用或证据动作。模型调用永远不在该事务内。

**写入时机**：每个动作前后分别提交，例如 `round_started → locate_completed → observation_recorded → model_call_completed → cost_updated → assess_completed → answer_ready/run_completed`。最终答案事件必须先持久化，再向客户端发布最终消息。

**恢复**：读接口按 `after_seq` 或 `Last-Event-ID` 从数据库查询 `seq > after_seq`；进程内 bus 只负责即时唤醒。连接存续期间也定期查询数据库，以接收其他 worker 写入的事件。重放事件不触发任何业务执行。

## 4. 核心证据实体

### 4.1 VideoAsset（复用）

| 字段 | 说明 |
|---|---|
| `id`, `tenant_id`, `user_id` | 视频身份与隔离键 |
| `duration_s` | 解码实测时长，不信容器 duration |
| `camera_id`, `site_id`, `capture_time` | 跨视频时间/空间对齐输入，可为空 |
| `index_status`, `index_version` | 当前索引状态与版本 |

### 4.2 TemporalSegment / Keyframe（复用 V13）

TemporalSegment 使用 `segment_id/parent_id/level/time/method/version/change_score/keyframe_count/attributes`。Keyframe 复用 `index_records`，必须保留真实 `t_start/t_end`、`segment_id` 和受权帧引用。

### 4.3 CandidateWindow（RunRecord JSON，新增）

| 字段 | 类型 | 说明 |
|---|---|---|
| `candidate_id` | string | 本 run 内唯一 |
| `video_id` | string | 候选视频 |
| `slot_id` | string | 服务的证据槽位 |
| `anchor_start_s`, `anchor_end_s` | number | 原始命中区间，不由长段中心重算 |
| `start_s`, `end_s` | number | 最终观察窗口 |
| `source` | enum | `user_time/event/track/measurement/l0/index/retrieval/followup` |
| `score` | number | 候选分数，仅用于排序 |
| `score_parts` | object | semantic/event/motion/prior 等组成，可空 |
| `selection_reason` | string | 可审计选择原因，不含领域硬编码 |
| `dedup_key` | string | 视频、槽位、规范化区间与索引版本的去重键 |
| `index_version` | string | 候选依据版本 |
| `revisit_reason` | string/null | 重看原因；首次为 null |

不变量：
- `0 <= anchor_start_s < anchor_end_s <= duration_s`；
- `0 <= start_s <= anchor_start_s < anchor_end_s <= end_s <= duration_s`；
- `score` 不得直接变成时间结论；
- 同 run 相同 `dedup_key` 默认不重复观察；`revisit_reason` 只允许 `new_index/new_entity/user_correction/new_slot/previous_decode_failure` 等明确原因；
- 预算降级调整窗口时仍必须满足锚点包含。

### 4.4 Track / Measurement（复用）

Track 使用现有轨迹 ID、类别、起止、逐帧框、质量和中断原因；Measurement 使用现有间距、TTC/PET、接触、有效性、误差和 `impact_kind`。二者经记忆适配进入推理，不由 VLM 文本替代。

### 4.5 Observation（复用表，扩展 `extensions`）

既有字段保持：`observation_id/tenant_id/user_id/source/time/region/modality/content/method/confidence/evidence_ref/created_at`。

深推理新增扩展键：

| 扩展键 | 说明 |
|---|---|
| `run_id`, `task_id`, `round_index`, `candidate_id` | 产生观察的运行、任务节点、可选循环与候选；非循环观察 round_index=null，直接测量可无 candidate_id |
| `model_call_id` | 模型来源必填；测量/检测/跟踪来源为 null |
| `corroboration_group` | 独立证据组标识 |
| `observation_kind` | `frame_observation/clip_observation/window_summary/measurement` |
| `frame_refs` | 真实帧 ID、时刻与受权相对地址 |
| `source_type` | `model/measurement/detection/tracking/free_signal` |
| `contract_version` | `reasoning.observation@2` |

规则：
- 每条新 Observation 必须关联 TaskNode；四步循环观察放在对应 round，其他新观察放在 trace 顶层 observations，二者按 observation_id 去重合并。
- 每次模型调用有唯一 `model_call_id`；同次调用的所有观察默认同组。
- 不同帧可以分别引用，但只有内容确实逐帧独立返回时才能使用 `frame_observation`。
- 一次整体描述只能形成 `clip_observation` 或 `window_summary`，不得复制成多条逐帧观察。
- 不同模型调用不自动等于独立信息；Answer Gate 还需检查来源、时间、内容和测量有效性。
- 同一模型同帧的重复输出、重试和文本复制不得增加独立证据组数。

### 4.6 TimeAssertion（RunRecord JSON，新增）

| 字段 | 类型 | 说明 |
|---|---|---|
| `assertion_id` | string | 唯一 ID |
| `video_id` | string | 所属视频 |
| `value_s` | number/null | 点值；与 range 二选一 |
| `range` | object/null | `{start_s,end_s}`；与 value 二选一 |
| `granularity` | enum | `frame/second/interval/segment/shot` |
| `error_s` | number/null | 可核验误差；区间不能据此伪装点值 |
| `binding_method` | enum | `measurement_boundary/observed_frame/bracketed_frames/user_supplied/index_interval` |
| `evidence_ids` | string[] | 至少一条支持证据 |
| `notes` | object | `{zh,en}` 可视说明 |

校验：
- 点值只能由有效测量边界、实际观察帧或用户明确时刻支持；`user_supplied` 是定位约束，不是事件已发生的证据。
- `bracketed_frames` 必须输出前后帧夹出的区间，不能取中点充当实测时刻。
- `index_interval` 只能给索引粒度区间，不能给秒级点值。
- 解释模型的时间文本可留作原始观察，但不能单独满足 TimeAssertion。
- Claim 引用的时刻必须与 TimeAssertion 的值/区间和证据范围一致。

### 4.7 Event / Claim / ReviewDecision（复用）

Event 仍由 A3/P0–P6 权威生成；深推理不绕开事件管线自行定性。

Claim 保持 `unverified/suspected/confirmed/refuted`：
- confirmed：满足题型证据槽位与至少两个独立证据组；事件级还需三元组，高风险需复核。
- refuted：有有效反证，或具有 `negation_eligible=true` 的覆盖证明；必须同时通过 Answer Gate。
- 测量无效、证据冲突未解决、覆盖不足或模型不可用时，不得 confirmed/refuted。
- 复核推翻产生新版本，旧 Claim 和引用不覆盖。

### 4.8 Citation（复用并收紧 locator）

| 字段 | 说明 |
|---|---|
| `observation_id` | 证据 ID |
| `video_id` | 授权视频 |
| `time_s`, `time_end_s` | 帧或区间 |
| `stream_url` | 相对地址 `/api/videos/{video_id}/stream` |
| `frame_url` | 库帧相对地址，或受权 observation frame 地址 |
| `accessible` | 服务端按当前主体计算，不由客户端提交 |

禁止 `frame_path/clip_path` 等服务器本地路径、对象存储密钥、永久签名 URL。发布前逐条解析；不可访问则阻止对应 Claim 发布，而不是留下死链接。

## 5. 推理读模型

### 5.1 EvidenceSlot（JSON）

字段：`slot_id/type/target/status/evidence_ids/note_zh/note_en`。

状态：`open/filled/insufficient/contradicted`。`filled` 必须有可解析证据；`insufficient/contradicted` 必须有双语缺口说明。

### 5.2 MemoryRecord（读取模型）

字段：`record_id/kind/scope/content_zh/content_en/evidence_ids/method/version/created_at`。

`kind=working/episodic/semantic/negative`。MemoryPort 同时提供：
- `recall`：按视频、时间、实体、类型、索引版本和证据状态检索；
- `record`：追加观察、摘要、负记忆、用户纠错与新版本；
- `coverage_before`：返回本 run/会话已验证覆盖，供 locate 去重；
- `invalidate`：只标 stale，不物理改写历史证据。

### 5.3 CoverageReport v2（JSON）

| 字段 | 说明 |
|---|---|
| `schema_version` | `reasoning.coverage@2` |
| `scope` | 视频集合与问题时间范围 |
| `ranges` | 规范化后的 `fine/index_only/unscanned` 区间 |
| `gaps` | `not_indexed/decode_failed/not_observed/stale_index/budget/cancelled` 缺口 |
| `index_versions` | 实际使用的索引版本 |
| `evidence_status` | `pending/sufficient/insufficient/contradicted` |
| `negation_eligible` | 是否具备否定资格，独立于答案充分性 |
| `negation_reason` | 资格结论原因 |
| `notes` | `{zh,en}` 双语说明 |

每个 range：

| 字段 | 说明 |
|---|---|
| `video_id/start_s/end_s/mode` | 范围与观察方式 |
| `frame_count` | 实际提交/处理帧数，含重复 |
| `unique_frame_count` | 按帧 ID 与真实时间去重后的数量 |
| `effective_fps` | `unique_frame_count / (end_s-start_s)`，由实际值计算 |
| `max_gap_s` | 相邻真实帧时间最大间隔；少于两帧为 null |
| `method` | 实际采样/索引方法 |
| `index_version` | 对应索引版本 |

规则：
- 范围规范化后互不重叠，并集等于 scope；同时有索引和细看时必须拆分为不重叠区间。
- `fine` 必须有真实帧；`index_only/unscanned` 的帧数和 fps 为 0。
- 不得把配置值（如 1 fps）直接写成实际有效密度。
- `evidence_status=sufficient` 只表示答案槽位充分，不自动使 `negation_eligible=true`。
- 否定资格至少要求：问题相关范围细看覆盖、采样间隔满足 pack、索引新鲜、无相关解码缺口、方法对照有效；模型/预算失败时不得默认具备资格。

### 5.4 ModelCallRecord（RunRecord JSON，新增）

| 字段 | 说明 |
|---|---|
| `model_call_id` | 每次实际调用唯一 ID |
| `run_id`, `round_index` | 所属运行／实际取证轮次；非循环节点 round_index=null |
| `task_id`, `routing_decision_id` | 必填的 TaskNode 与路由关联；初始 TaskContract 先由确定性请求适配生成，后续模型细化也归属显式节点，不允许无归属调用 |
| `purpose` | `vision/interpretation/intent/other` |
| `model`, `model_profile_id`, `prompt_version` | 可回放版本 |
| `status` | `started/succeeded/failed/timed_out/cancelled` |
| `frame_ids` | 实际输入帧 |
| `input_tokens`, `output_tokens` | 实际或估算 token，未知为 null |
| `amount`, `amount_status`, `currency` | 金额与 `exact/estimated/unavailable` |
| `started_at`, `ended_at` | 调用时间；结束可为空 |
| `error_code`, `cancel_requested` | 失败与取消信息 |

每次视觉、解释、意图、重试和其他模型调用都必须有记录；开始在调用前提交，结束在成功/失败/超时后追加更新 RunRecord 账本与事件。事件表不更新原事件，账本在 RunRecord 中按 call ID 幂等更新。

### 5.5 CostSummary（派生值）

字段：`call_count/vision_call_count/input_tokens/output_tokens/amount/amount_status/currency`。

求和规则：
- `call_count = len(ModelCallRecord)`，视觉与解释不能漏计；总额不得手工指定。
- 所有金额均精确：金额为精确和，状态 `exact`。
- 无未知但至少一个估算：金额为已知金额之和，状态 `estimated`。
- 任一金额未知或币种不可统一：`amount=null`，状态 `unavailable`；可另展示 known subtotal，但不得冒充总额。
- 真实免费调用的精确 0 合法；未知不等于 0。
- 硬费用上限在每次付费调用前检查；无法核验时返回 `cost_cap_unverifiable`，不得先调用后补票。
- 取消前已开始的调用，即使在取消后结束，也必须入账。

### 5.6 ReasoningRun v2（复用 `agent_run_records`）

| 字段 | 说明 |
|---|---|
| `schema_version` | `reasoning.run@2` 或 `reasoning.trace@2` 视图 |
| `run_id`, `conversation_id`, `assistant_message_id` | 运行与消息身份 |
| `question_contract` | 新执行为 `reasoning.question@2` |
| `question_type` | 历史兼容投影；开放问题可为 `untyped`，不是权威路由 |
| `evaluation_tags` | 零个或多个 T1–T8 评测标签，与 TaskContract 一致 |
| `plan_version`, `current_task_id`, `current_answer_version` | 当前不可变计划、执行节点与回答快照指针 |
| `execution_status` | 执行状态 |
| `evidence_status` | 证据状态 |
| `premise_status` | 前提状态 |
| `slots`, `observations`, `rounds`, `time_assertions` | 证据槽位、非循环 Observation、实际发生的取证子循环与时间结论；简单任务 rounds 可为空，但新观察仍须带 task_id 保存在顶层 observations |
| `coverage` | CoverageReport v2 |
| `model_calls`, `cost` | 调用明细与派生汇总；每次调用关联 TaskNode 与 RoutingDecision |
| `versions`, `degradations`, `termination` | 回放、降级与终止 |
| `links` | run/events/trace/plan/corrections/artifacts/reports/feedback 及可选 confirm/cancel 相对地址 |
| `created_at`, `updated_at` | 持久时间戳 |

RunRecord 读取白名单必须保留 rounds/observations/cost/versions/degradations/coverage/status/question_contract/evaluation_tags/plan_version/current_task_id/current_answer_version，不得因新增字段被静默过滤。未知字段按契约版本处理，不能悄悄丢弃审计信息。计划、能力快照、路由、假设与回答版本通过 `reasoning-plan.schema.json` 读取；RunRecord 只保存当前指针，历史 Plan 不覆盖。报告经 `links.reports` 创建并由派生运行读取；反馈经 `links.feedback` 提交，普通 RunRecord 只暴露安全链接，不回传受限制的反馈正文。

### 5.7 RunEvent（V14）

字段：`event_id/run_id/seq/type/round_index/payload/created_at`；读取时额外经过 tenant/user 授权。

事件类型至少覆盖：
`run_accepted/waiting_index/confirmation_required/run_confirmed/plan_created/plan_updated/task_started/task_completed/routing_decided/hypothesis_updated/answer_snapshot_ready/artifact_ready/report_ready/user_correction_recorded/feedback_recorded/round_started/locate_completed/observation_recorded/link_completed/assess_completed/model_call_completed/cost_updated/cancellation_requested/run_cancelled/answer_ready/run_completed/run_degraded/run_failed`。

`round_index` 只对实际取证子循环及其中任务必填；计划、纠错、产物、报告、反馈与运行级事件为 null。`observation_recorded` 可属于循环，也可在非循环任务中以 round_index=null 记录；简单任务可以直接产生任务、路由、证据与回答事件，不得为符合展示格式而伪造空 round。`artifact_ready` 只带产物 ID／版本／kind 与来源回答版本等安全引用；报告事件只带 report／来源版本安全引用，反馈事件只带 feedback ID 与审核状态，不带完整正文。

## 6. 状态机与 Answer Gate

### 6.1 三轴枚举

```text
execution_status:
  queued | awaiting_confirmation | waiting_index | running | cancelling |
  completed | degraded | failed | cancelled

evidence_status:
  pending | sufficient | insufficient | contradicted

premise_status:
  not_applicable | holds | refuted | unknown
```

`completed + insufficient` 是合法且常见的诚实结果；`completed` 不代表 confirmed。`degraded` 是执行终止状态，可带 sufficient 的部分可证结论，但必须展示降级。

### 6.2 执行状态转换

```text
queued → waiting_index → queued → running
queued/running → awaiting_confirmation → running
queued/waiting_index/awaiting_confirmation/running → cancelling → cancelled
running → completed | degraded | failed
awaiting_confirmation → cancelled
```

规则：
- 高成本确认不新建 run；确认后从 `awaiting_confirmation` 恢复。
- 取消后不再安排新模型调用；在途调用可结束并入账，但运行仍进入 cancelled。
- worker 重启后从数据库读取最后已提交步骤；只重放事件流，不重复已完成业务动作。
- 最终执行状态只能在所需证据、账本和最终事件提交后写入。

### 6.3 Answer Gate 校验矩阵

| 条件 | execution | evidence | premise | 发布行为 |
|---|---|---|---|---|
| 非 T6，槽位充分且无冲突 | completed/degraded | sufficient | not_applicable | 可发布有引用结论 |
| 任意题型，证据不足 | completed/degraded | insufficient | T6=unknown，其余=N/A | 只发布“无法确定”+缺口 |
| 测量/观察冲突未解决 | completed/degraded | contradicted | T6=unknown，其余=N/A | 并列冲突，不确认/否定 |
| T6 有有效反证或合格覆盖证明 | completed | sufficient | refuted | 发布 refuted Claim、纠正正文与负记忆 |
| T6 模型称 refuted，但否定资格不足 | completed/degraded | insufficient | unknown | 不得发布否定正文或 refuted Claim |
| 模型/索引失败 | degraded/failed | insufficient/pending | unknown/N/A | 明确降级，不写“无事件” |
| 用户取消 | cancelled | 保持可证部分状态 | 按证据计算 | 不伪装成功；已入账部分可审计 |

Answer Gate 同时校验解释器结果、正文、Claims、Citations、Coverage、负记忆与三轴状态。任何后处理只产生一份统一判定，不能分别覆盖不同字段。

### 6.4 Claim 与 EvidenceSlot

```text
Claim: unverified → suspected → confirmed
             │            └──────→ refuted
             └───────────────────→ refuted
confirmed → 复核推翻 → refuted（新版本）

EvidenceSlot: open → filled
                ├──→ insufficient
                └──→ contradicted → filled / insufficient
```

## 7. 评测标签、兼容投影与历史版本

T1 事实、T2 时序/片内先后、T3 计数、T4 状态变化、T5 因果过程、T6 假前提、T7 跨视频、T8 总结的**标签语义**固定，但不再充当封闭路由。新请求的 TaskContract 可携带零个或多个 `evaluation_tags`；`question_type` 只是给旧客户端的单值兼容投影，无法无损投影时为 `untyped`。

| 输入版本 | 新读取语义 |
|---|---|
| `reasoning.question@2` | evaluation_tags 直接使用；不强造单一主类型，必要时 question_type=untyped |
| legacy T1/T2/T5/T6/T8 | 标签语义不变，同时保留原记录 |
| legacy T3 | 映射为 T4 状态变化 |
| legacy T4 | 映射为 T3 计数 |
| legacy T7 + 多视频 | 映射为 T7 跨视频 |
| legacy T7 + 单视频片内时序关系 | 映射为 T2 |
| legacy T7 无法判断 | 标记 `question_type_reclassification_required`，重新分类，不强塞 |

规则：
- 新执行只写 `reasoning.question@2`；规划读取 TaskContract 与 evaluation_tags，不读取 question_type 决定工作流。
- 历史 RunRecord 不改写；映射发生在读取 DTO，并保留 `source_question_type` 与 `question_contract` 供审计。
- v1 `reasoning-trace.schema.json` 和 `coverage-report.schema.json` 不改；历史 v1 记录按 v1 读取。
- 新 trace/coverage 写 v2；旧客户端使用 v1 兼容视图，深推理新 UI 显式请求 v2。多标签或 untyped 无法无损转成单值 v1 时返回 `contract_version_unsupported`，不得任选一类。
- v1 `sufficient` 是历史粗粒度字段；从 v2 投影时只由 `evidence_status==sufficient` 推导，不能使用 `negation_eligible` 替代。

## 8. 关系

```text
VideoAsset 1─N TemporalSegment 1─N Keyframe
VideoAsset 1─N Observation 1─N Citation（逻辑）
VideoAsset 1─N Event 1─1 Claim
Claim N─M Observation（support / counter）
TemporalSegment 1─N MemorySummary N─M Observation
VideoAsset 1─N NegativeFinding
ReasoningRun 1─N RunEvent（run_id+seq）
ReasoningRun 1─N CandidateWindow（JSON）
ReasoningRun 1─N ReasoningRound（locate/observe/link/assess）
ReasoningRound 1─N Observation
ModelCallRecord 1─N Observation（同次调用默认同 corroboration group）
ReasoningRun 1─N TimeAssertion N─M Observation
ReasoningRun 1─N ModelCallRecord → 1 CostSummary（派生）
ReasoningRun 1─1 CoverageReport v2
```

## 9. 保留、重建与隐私

- 段、摘要、负记忆随视频/任务保留策略删除；删除后引用必须变为不可访问。
- RunRecord 与 V14 事件按同一审计保留策略处理；保留删除不等于允许业务更新事件。
- 分段、覆盖和成本汇总能从原始帧时间/调用明细重建；重建产生新版本，不改历史证据。
- 记忆压缩只删除工作记忆与可重建摘要，不删除 Observation/Claim。
- 事件 payload、trace 和导出报告不保存密钥、完整 prompt、本地路径或绕权 URL。
- 跨视频只保存相似线索与对齐假设，不生成身份标识或人脸/车牌特征模板。

## 10. FR 映射

| 数据模型 | 覆盖需求 |
|---|---|
| TemporalSegment / Keyframe / CandidateWindow | FR-008–014、FR-023–024、FR-063–064 |
| Observation / TimeAssertion / Claim / Citation | FR-015–018、FR-030–042、FR-065–066、FR-070 |
| MemoryRecord / NegativeFinding | FR-015–022、FR-038、FR-067 |
| CoverageReport v2 | FR-003、FR-029、FR-038、FR-062、FR-067 |
| ReasoningRun / 三轴 / Answer Gate | FR-025–032、FR-038、FR-045–049、FR-059–062 |
| RunEvent V14 | FR-049、FR-059–061 |
| ModelCallRecord / CostSummary | FR-025、FR-028、FR-045、FR-048、FR-061、FR-068 |
| question contract / v1-v2 适配 | FR-048、FR-069 |
| EvalCase | FR-050–053 |
| 租户字段与受权 locator | FR-019、FR-055–058、FR-070 |

## 11. 迁移与回滚

1. V14 只增表，不改 V13/V6 列；旧客户端和普通检索不受影响。
2. 迁移先部署表与只读兼容层，再开启事件写入和异步入口；关闭异步开关后可回退同步执行，事件表保留。
3. 历史 RunRecord 不批量改写；读取适配懒执行，无法判断的 legacy 类型显式要求重新分类。
4. 回滚不得删除事件、证据或账本；新 UI 在 v2 不可用时显示具体能力缺口，而不是伪造空进度。
5. schema 版本与 `question_contract` 必须进入 RunRecord `versions`，保证回放和评测可区分。

## 12. 系统推理计划、路由与渐进回答

### 12.1 ReasoningPlan v1（RunRecord JSON + 版本化读取）

`reasoning-plan.schema.json` 定义开放推理计划；不新增证据表，不改写历史 plan。每个计划包含 `plan_id/run_id/plan_version/supersedes_plan_version/change_reason/change_diff/task/nodes/capabilities/hypotheses/routing_decisions/answer_snapshots/created_at/updated_at`。首版的 `supersedes_plan_version/change_reason/change_diff` 为 null；修订版三者必填，diff 分别列出节点、任务字段、能力描述、路由、假设和回答版本变化，应用层必须校验 diff 与两版内容一致。

Plan 是某时刻的完整只读快照；节点状态、实际路由、假设或回答变化也可产生新版本，因此前端始终按 RunRecord 当前指针读取，不能把旧快照当实时状态。只有目标范围、风险、能力或预估成本等语义变化才重新过确认门，普通状态推进不重复确认。

**TaskContract**：

| 字段 | 说明 |
|---|---|
| `goal`, `output_kind` | 用户目标与 `answer/timeline/count/comparison/summary/investigation/report/other` 输出形态 |
| `video_grounding` | `video_only/video_with_context/not_video_grounded/unknown`；决定视频证据边界，不作为存在性否定证据 |
| `evaluation_tags` | 零个或多个 T1–T8，仅用于评测切片，不驱动封闭路由 |
| `video_ids`, `time_scope` | 授权视频与可选时间约束；约束本身不是事件证据 |
| `assumptions`, `risk` | 对用户可见的假设与 `low/medium/high` 风险 |
| `analysis_rules` | 版本化 AnalysisRule 数组；保存原始文本、来源、开放 kind、typed parameters、scope 与状态，只有 accepted 可执行 |
| `requested_artifacts` | `annotated_frame/annotated_clip/timeline/data_table/report/other`；只声明交付需求，不替代证据槽位 |
| `deadline_s`, `max_cost_usd` | 可选期限与费用硬门；无法核验费用时沿用 `cost_cap_unverifiable` |

**TaskNode**：`node_id/kind/status/depends_on/slot_ids/capability_id/routing_decision_ids/skip_reason`。`kind=retrieve/locate/observe/measure/compare/count/link/verify/annotate/synthesize/clarify`；`status=pending/ready/running/completed/skipped/failed/cancelled`。

不变量：
- node ID 唯一，依赖必须存在且无环，不得依赖自身；只有依赖完成或合法跳过后才可 ready。
- 每次计划变化新增 plan version、双语原因与 diff；确认后的范围／成本变化重新过预算门。
- AnalysisRule 的 scope 必须是 TaskContract 视频／时间范围的子集；parameters 由目标 CapabilityDescriptor typed schema 再校验，proposed/rejected/unsupported 不得执行。用户修改规则写入 `changed_task_fields`，不覆盖历史。
- `skipped` 必须有原因；简单问题可以只含必要节点，不得伪造空调用凑四步。
- Planner 提议节点与依赖，Policy 校验权限、能力前提、预算、期限与终止条件后才执行。
- `annotate` 只从已有证据产生派生artifact，不得凭标注动作新增独立观察或提高 Claim 状态。
- 每个 Plan 固化本版使用的 CapabilityDescriptor 快照；跨版本路由回放不依赖注册表后续变化。

### 12.2 CapabilityDescriptor（注册配置，不存敏感凭证）

字段：`capability_id/version/kind/node_kinds/input_schema/output_schema/modalities/evidence_class/preconditions/model_profile_id/cost_profile/latency_profile/pack_id/enabled`。

- `kind=free_signal/index/retrieval/perception/deterministic_tool/fast_vlm/strong_vlm/llm`；`node_kinds` 声明一个或多个适用 TaskNode kind。
- 输入输出必须有 typed schema；`evidence_class=candidate/observation/measurement/suggestion` 决定能否产生 Candidate、Observation、Measurement 或仅建议，不允许模型建议直接进入 Claim。
- 成本／时延画像只是路由估计，实际值仍由 ModelCallRecord 与事件时间计算。
- 场景包只能注册白名单能力和配置；核心控制器不得出现领域 if/else。凭证仍由既有模型网关注入，Descriptor 不存 API Key。

### 12.3 RoutingDecision（Plan JSON）

字段：`decision_id/node_id/capability_id/model_profile_id/reason_codes/estimated_input_tokens/estimated_latency_ms/estimated_amount/amount_status/currency/actual_call_ids/created_at`。

规则：
- 每个模型调用必须关联一个 TaskNode 与 RoutingDecision；无模型的确定性节点也记录能力选择，但不伪造 model call。
- `reason_codes` 至少一项，如 `cheap_sufficient/ambiguity/conflict/high_risk/fusion_required/deadline/budget/user_correction`。
- 升级强模型后若无新增证据、未消除冲突且未改善可验证槽位，评测记为无效升级，不得只记“质量可能更好”。
- `amount_status=unavailable` 时 `estimated_amount=null`；估计金额不能替代实际账本。

### 12.4 Hypothesis（Plan JSON）

字段：`hypothesis_id/statement/origin/status/evidence_ids/counter_evidence_ids`；`origin=user/model/derived`，`status=open/supported/refuted/unknown`。

- Hypothesis 是待验证命题，不是 Claim；模型提出假设不产生事实。
- 歧义、因果、假前提与开放调查至少保留当前假设及可区分的备选，或记录为何没有可构造备选。
- `supported/refuted` 必须有对应证据；覆盖不足时为 `unknown`。Answer Gate 发布前把适用 Hypothesis 映射为统一 Claim／三轴结论。

### 12.5 AnswerSnapshot 与 ReliabilityAssessment（Plan JSON + 既有助手消息）

AnswerSnapshot 字段：`answer_version/message_id/kind/verification_status/evidence_status/reliability/claim_ids/supersedes_version/created_at`。

ReliabilityAssessment 字段：

| 字段 | 说明 |
|---|---|
| `band` | `unassessed/low/medium/high`；表示经适用校准后的可靠性档，不是单次答案正确概率 |
| `applicability` | `in_domain/out_of_domain/unknown`；由视频、任务、场景、模型与证据状态共同判定 |
| `calibration_profile_id` | 适用 CalibrationProfile 的精确版本 ID；无适用校准时为 null |
| `risk_codes` | 覆盖、采样、索引、解码、冲突、测量、身份、模型、场景适用性等具体风险码，可为空数组但不能省略 |

不变量：
- `kind=interim/final`；`verification_status=unverified/partially_verified/verified/insufficient/contradicted`。
- 版本从 1 递增且唯一；除首版外 `supersedes_version` 指向前一版。正文仍由既有消息系统保存，Snapshot 只保存可审计引用与状态。
- 每个初步和最终 Snapshot 都必须有 ReliabilityAssessment；`band=unassessed` 时 `calibration_profile_id=null`，低／中／高档必须绑定精确校准版本且 `applicability=in_domain`。
- 域外、适用性未知或校准过期不得显示低／中／高可靠性；自报 confidence 不得改写成可靠性或正确概率。
- 预警只用于继续取证、选择性回答、降级或人工复核；其有效性由冻结留出集上的人工失败标签、召回、误报和 risk–coverage 评价。
- interim 可以包含已验证的小结论，但未知项和未验证内容必须分开展示；final 也必须通过 Answer Gate。
- 用户纠错使受影响 Claim／Plan／Answer／Reliability 产生新版本；历史消息、事件和证据不覆盖。

### 12.6 CalibrationProfile（评测／场景包配置）

字段：`profile_id/version/scope/model_profile_id/task_tags/dataset_version/method/bands/valid_from/valid_until/sample_size`。

- 概率或可靠性档位只能来自冻结留出集；记录样本数、适用域、校准方法与有效期。
- 原始模型 confidence 不作为校准概率；无适用 Profile 时 `reliability.band=unassessed` 且 `calibration_profile_id=null`，界面只展示证据状态、具体风险与“未校准”。
- 报告同时给出回答覆盖率、已回答错误率、高置信错误率、失效预警召回／误报和 risk–coverage 曲线，禁止只报选择性回答后的准确率。

### 12.7 ReasoningView（派生投影，不另存事实）

前端由 `ReasoningRun + ReasoningPlan + Trace + RunEvent + Observation/Claim/Citation + EvidenceArtifact + ReportContract` 派生主旅程和四视图：对话、任务图、视频时间轴、证据矩阵，以及原帧对照、标注证据和同源报告预览。默认路径是“提问 → 查看计划／证据 → 纠错／继续 → 生成报告”，成本、版本和技术细节按需展开。投影只含安全 DTO，不含隐藏 CoT、完整 prompt、密钥、本地路径或受限反馈正文；刷新后重新从事实源构建，浏览器本地状态不是事实源。

### 12.8 AnalysisRule 与 EvidenceArtifact

**AnalysisRule（Plan JSON）**：

| 字段 | 说明 |
|---|---|
| `rule_id`, `rule_version` | 规则身份与递增版本；Plan 另保存完整快照和 diff |
| `source` | `user/pack/derived`；用户、场景包与派生规则不得混源 |
| `kind`, `text` | 开放规则类型与原始文本；kind 不做封闭场景枚举，text 不用模型改写替代 |
| `parameters` | 由 CapabilityDescriptor typed schema 校验的执行参数 |
| `scope` | 明确的 video_ids 与可选 time_scope，必须是任务授权范围的子集 |
| `status` | `proposed/accepted/rejected/unsupported`；仅 accepted 可进入执行 |

“停留超过 3 秒”执行参数为 `operator=gt/threshold_s=3`，不得变成 `gte`。2.9 与 3.0 秒在有效确定性测量下不满足，3.1 秒满足；若真实采样误差跨过阈值，测量必须带边界不确定风险，不能通过改操作符或四舍五入制造确定结论。规则变化只产生新 Plan／rule 版本；安全、权限和证据门不能被用户规则关闭。

**EvidenceArtifact（来源运行关联的不可变 JSON＋受权对象内容）**：

`evidence-artifact.schema.json` 定义 `artifact_id/artifact_version/supersedes_artifact_version/run_id/plan_version/source_answer_version/kind/video_id/source_frame_id/time_s/time_end_s/source_observation_ids/citation_ids/track_ids/measurement_ids/content_url/source_frame_url/overlays/created_at`。kind 为 `annotated_frame/annotated_clip/timeline/data_table/other`；报告本身继续使用 ReportContract，不复制成第二种报告。

- 原帧和 Observation／Track／Measurement 不可由产物生成过程改写。标注图只保存派生内容，overlay 可由同一来源版本重算；首版 `supersedes_artifact_version=null`，后续版本连续并指向前一版。
- 每个 overlay 有 `overlay_id/target_id/label/mode/geometry/source_observation_ids/claim_ids`；label 双语，mode 为 `observed/inferred/unknown`。observed 至少一条来源 Observation，inferred 至少一条来源 Claim；推断与观察必须在图像和文本上可区分。
- geometry 使用归一化 bbox／point／polyline／polygon 坐标。Schema 限制单值在 0–1，应用层另检 bbox 的 x+width／y+height、点列长度、多边形面积、视频时间与坐标对应关系。
- artifact 至少关联一条来源 Observation 和一个 Citation，适用时关联轨迹与测量；应用层校验它们属于同一 tenant/user、视频与来源证据版本。派生图与来源观察同属原 corroboration group，不得再次增加独立证据数。
- `content_url/source_frame_url` 只存受权相对地址。读取元数据和内容都执行 tenant/user 校验；禁止本地路径、父目录、绕权参数与永久签名 URL。来源删除后产物不可访问。
- 报告 statement 只保存同源 `artifact_ids`；artifact 不能代替事实性 statement 所需的 Claim/Citation。来源回答或标注修订产生新 artifact／report 版本，旧版本不静默变化。

### 12.9 新实体关系与 FR 映射

```text
ReasoningRun 1─N ReasoningPlan（plan_version 追加）
ReasoningPlan 1─N TaskNode 1─N RoutingDecision
TaskNode N─M EvidenceSlot；CapabilityDescriptor 1─N RoutingDecision
RoutingDecision 1─N ModelCallRecord（actual_call_ids）
ReasoningPlan 1─N Hypothesis N─M Observation（support / counter）
ReasoningRun 1─N AnswerSnapshot 1─1 ReliabilityAssessment
AnswerSnapshot 1─N Claim（逻辑）
TaskContract 1─N AnalysisRule；TaskNode（annotate）1─N EvidenceArtifact
AnswerSnapshot 1─N EvidenceArtifact N─M Observation / Citation / Track / Measurement（只读派生）
AnswerSnapshot 1─N ReportContract N─M Claim / Citation / EvidenceArtifact（只读投影）
ReasoningRun 1─N FeedbackRecord N─M ImprovementRelease（审核后仅作来源）
ImprovementRelease N─M EvalDataset / Baseline / Approval / RollbackVersion
CalibrationProfile N─M ModelProfile / ScenarioPack / EvalDataset
```

| 数据模型 | 覆盖需求 |
|---|---|
| TaskContract / TaskGraph / CapabilityDescriptor | FR-001–004、FR-023–028、FR-071–074、FR-087、FR-093、FR-097 |
| AnalysisRule / Track / Measurement | FR-035、FR-076、FR-093–094、FR-097–098 |
| RoutingDecision / ModelCallRecord | FR-025、FR-028、FR-045、FR-068、FR-075–076、FR-086 |
| Hypothesis / Answer Gate | FR-029–032、FR-038、FR-077、FR-081–083、FR-087、FR-089、FR-096 |
| AnswerSnapshot / ReliabilityAssessment / ReasoningView / RunEvent | FR-049、FR-059–062、FR-078–080、FR-085、FR-088、FR-092 |
| EvidenceArtifact / ReportContract | FR-070、FR-089、FR-095、FR-098 |
| FeedbackRecord / ImprovementRelease | FR-090–092 |
| CalibrationProfile / EvalCase | FR-050–053、FR-081–086、FR-088、FR-091、FR-098 |

## 13. 同源报告、反馈与受控改进

### 13.1 ReportContract（派生运行中的不可变 JSON）

`reasoning-report.schema.json` 定义公共报告契约。字段：`schema_version/report_id/report_version/supersedes_report_version/run_id/plan_version/source_answer_version/template_id/template_version/pack_id/verification_status/exploratory/title/sections/statements/coverage_notes/limitations/created_at`。

- `run_id/plan_version/source_answer_version` 指向来源运行、计划和固定 AnswerSnapshot；`report_id/report_version` 标识报告自身的版本链。生成时的派生 `report_run_id` 由运行仓储关联，但不冒充来源 run。
- 每个 section 有唯一 `section_id/kind/title/statement_ids`；每个 statement 有唯一 `statement_id/section_id/text/mode/claim_ids/citation_ids/artifact_ids`。应用层必须校验 section 与 statement 双向引用、ID 唯一、章节无孤儿，以及 artifact 的来源运行、计划与回答版本一致。
- `mode=observed/inferred/refuted` 的 statement 至少关联一个来源 AnswerSnapshot 中的 Claim 和一个可授权解析的 Citation；Claim 与 Citation 必须属于同一来源证据集，不能只检查字符串非空。`artifact_ids` 只增加同源派生展示，不替代 Claim/Citation，也不增加独立证据组。
- `unknown/recommendation` 不得引入新的事实、数字或根因；覆盖、局限、反证、验证状态和探索性标记必须与来源一致。未验证领域 `exploratory=true`，不能用专业排版掩盖证据缺口。
- 首版 `report_version=1/supersedes_report_version=null`；后续版本连续递增并指向前一版。来源回答更新不修改旧报告，只能基于新 Snapshot 生成新版本。
- Report Composer 不重新决定事实。若使用模型辅助措辞，派生运行仍记录 RoutingDecision／ModelCallRecord，输出必须重新过 Answer Gate 与逐 statement 引用校验；任何无来源内容都阻止报告发布。

### 13.2 FeedbackRecord（受权审计记录）

| 字段 | 说明 |
|---|---|
| `feedback_id`, `tenant_id`, `user_id`, `run_id` | 反馈身份、内容属主与关联运行 |
| `target_type`, `target_id` | `run/answer/report` 及同运行内的精确目标版本 |
| `rating`, `text` | 1–5 或 null；1–4000 字符的用户原文，不自动成为事实 |
| `allow_eval_use` | 用户是否允许用于后续改进评测；false 时禁止进入评测集 |
| `review_status` | `pending/accepted/rejected/duplicate`；初始 pending |
| `reviewer_id`, `reviewed_at`, `review_reason` | 授权审核人、时间与原因；未审核时可为空 |
| `created_at` | 创建时间；Idempotency-Key 映射由既有幂等机制保存 |

规则：
- 反馈原文和审核历史只可被授权审核角色读取；普通 run／plan／trace／event DTO 不含正文。`feedback_recorded` 只携带 feedback ID 与 review_status。
- `accepted` 仅表示可进入后续归因／标注流程，不等于真值，也不直接成为训练样本或生产规则；进入冻结评测集还需单独标注、去毒、授权与版本记录。
- Correction 改变当前／关联运行的约束与证据版本；FeedbackRecord 不改变当前回答。用户同时要求重查与后续改进时，系统分别创建 Correction 和 FeedbackRecord，不混用状态。
- 所有目标与读取同时校验 tenant/user；越权与不存在同形 404。反馈内容按不可信输入处理，不能触发工具或生产配置写入。

### 13.3 ImprovementRelease（配置版本＋发布审计）

| 字段 | 说明 |
|---|---|
| `release_id`, `tenant_id` | 发布身份与配置属主 |
| `asset_kind`, `asset_id` | `prompt/model_profile/router/policy/pack/report_template/calibration` 与具体资产 |
| `from_version`, `to_version`, `rollback_version` | 不可变资产版本与可执行回滚目标 |
| `source_feedback_ids` | 经审核且允许使用的反馈来源；只作溯源，不作通过依据 |
| `dataset_version`, `baseline_ref`, `evaluation_ref` | 冻结评测集、基线与完整对照报告引用 |
| `critical_slices` | 关键场景、未见组合、否定、预警、报告、安全等分层结果与门槛 |
| `approval_status`, `approver_ids` | `draft/pending/approved/rejected` 与授权审批人 |
| `rollout_status` | `not_started/canary/active/rolled_back/blocked` |
| `created_at`, `approved_at`, `rolled_out_at`, `rolled_back_at` | 发布审计时间 |

状态机与不变量：

```text
draft → pending → approved → canary → active
                  └→ rejected
pending → rejected
canary/active → rolled_back
approved/canary → blocked
```

- 没有冻结对照、关键分层达标、授权审批和有效 rollback_version，不得进入 canary/active；rejected 或 blocked 不得修改生产资产。
- 灰度异常必须能复现地切回 rollback_version，并保留新旧版本、异常指标与审计；回滚不改写历史 RunRecord、报告、反馈或评测结果。
- 生产运行固化实际使用的资产版本；后续发布不影响历史回放。任何未经该状态机的在线自学习、prompt 自修改或反馈直接生效都视为发布门失败。

### 13.4 保留与隐私补充

- 产物元数据、内容和报告都随来源运行执行 tenant/user 授权与相同保留策略；视频、帧或证据删除后，产物内容、原帧回链和报告引用必须变为不可访问，并停止发布对应事实。历史产物／报告版本保持只读，不因新回答、新 overlay 或权限变化被静默改写。
- 反馈正文按敏感用户内容处理，不进入公开评测产物；评测使用须遵守 allow_eval_use、审核与去毒结果。
- ImprovementRelease 只保存资产版本和必要评测／审批引用，不保存凭证、完整 prompt 内容或用户反馈原文；具体提示词仍由受控配置版本管理。
