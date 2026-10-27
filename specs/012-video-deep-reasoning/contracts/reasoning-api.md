# 深推理 API 契约（012）

**Version**: 2026-10-24 · **Base**: 沿用 003 的鉴权、语言协商、错误封装与 `Idempotency-Key` 约定。

**Tenant**: 所有接口从认证主体取 `tenant_id + user_id`；请求体不得携带这两个字段。越权与不存在同形 404。

**Compatibility**: 不新增第二个 chat 入口，不修改现有 v1 `reasoning-trace.schema.json` 与 `coverage-report.schema.json`。新执行使用 `reasoning.question@2`、`reasoning.run@2`、`reasoning.trace@2`、`reasoning.coverage@2`。

## 1. 发起深推理

```http
POST /api/agent/chat
Content-Type: application/json
Authorization: Bearer <token>
Idempotency-Key: <uuid>
Prefer: respond-async
```

`Prefer: respond-async` 是深推理新前端的默认请求；不带该头的既有客户端保持同步行为。服务端不得仅因客户端同步就改变预算、证据或状态规则。

### 1.1 请求体

| 字段 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `text` | string | 必填 | 开放自然语言目标，1–4000 字符；不要求匹配预置题型 |
| `video_ids` | string[] | `[]` | 深推理至少 1 个；跨视频目标绑定 ≥2 个；具体数量由 TaskContract 表达 |
| `conversation_id` | string | 空 | 沿用会话；追问复用视频、覆盖、实体与已确认结论 |
| `context.reasoning` | enum | `auto` | `auto/off/deep` |
| `context.evaluation_tags` | string[] | `[]` | 可选 T1–T8 评测标签；不是意图路由，也不限制开放问题 |
| `context.max_cost_usd` | number/null | 配置 | 硬费用上限；金额不可核验时不得按 0 成本放行 |
| `context.deadline_s` | number/null | 配置 | 可选用户期限；用于 any-horizon 计划和时效评价 |
| `context.time_range` | object/null | 无 | `{start_s,end_s}`；作为定位约束，不是事件已发生的证据 |
| `model_profile_id` | string | 默认档案 | 沿用 007；用户不选择内部 A/P/L 档位，Planner 可按节点路由其他已授权档案 |

行为：
- `off`：走既有 A0–A4，不进入深推理。
- `auto`：能形成可执行 TaskContract 时进入；T1–T8 仅作评测标签，事件定性仍遵循既有 A3/P0–P6。
- `deep`：显式进入当前可用最深路径；缺少 Recipe/能力时返回具体 `capability_gap` 与可执行替代，不以内部档位或“没有主题型”拒绝。
- 段索引缺失/过期时，异步 run 进入 `waiting_index` 并返回建索引入口；同步请求按既有等待/降级策略处理，不能假装已查看。
- 任何新增付费调用前执行预算与价格核验。超过确认阈值时，同一 run 进入 `awaiting_confirmation`；计划范围或成本变化产生新 plan version。

### 1.2 异步受理响应

```http
HTTP/1.1 202 Accepted
Preference-Applied: respond-async
```

```json
{
  "run_id": "run_01JEXAMPLE",
  "answer": {
    "message_id": "msg_01JEXAMPLE",
    "status": "pending",
    "text": {"zh": "已开始取证。", "en": "Evidence collection has started."}
  },
  "reasoning": {
    "schema_version": "reasoning.run@2",
    "run_id": "run_01JEXAMPLE",
    "conversation_id": "conv_01JEXAMPLE",
    "assistant_message_id": "msg_01JEXAMPLE",
    "question_contract": "reasoning.question@2",
    "question_type": "T2",
    "evaluation_tags": ["T2", "T5"],
    "plan_version": "plan_sha256_initial",
    "current_task_id": null,
    "current_answer_version": 0,
    "execution_status": "queued",
    "evidence_status": "pending",
    "premise_status": "not_applicable",
    "current_round": 0,
    "last_event_seq": 1,
    "cost": {
      "call_count": 0,
      "vision_call_count": 0,
      "input_tokens": 0,
      "output_tokens": 0,
      "amount": 0,
      "amount_status": "exact",
      "currency": "USD"
    },
    "links": {
      "self": "/api/agent/runs/run_01JEXAMPLE",
      "events": "/api/agent/runs/run_01JEXAMPLE/events",
      "trace": "/api/agent/runs/run_01JEXAMPLE/trace?version=2",
      "plan": "/api/agent/runs/run_01JEXAMPLE/plan",
      "corrections": "/api/agent/runs/run_01JEXAMPLE/corrections",
      "artifacts": "/api/agent/runs/run_01JEXAMPLE/artifacts",
      "reports": "/api/agent/runs/run_01JEXAMPLE/reports",
      "feedback": "/api/agent/runs/run_01JEXAMPLE/feedback",
      "confirm": "/api/agent/runs/run_01JEXAMPLE/confirm",
      "cancel": "/api/agent/runs/run_01JEXAMPLE/cancel"
    },
    "created_at": "2026-10-24T01:00:00Z",
    "updated_at": "2026-10-24T01:00:00Z"
  }
}
```

`reasoning` 符合 `reasoning-run.schema.json`。顶层 `run_id` 与 `reasoning.run_id` 必须相同，`answer.message_id` 与 `assistant_message_id` 必须相同。`run_accepted` 事件必须先持久化，再返回 202。

### 1.3 同步完成响应

既有 `answer/ladder/plan/run_id/cards` 字段保持。`answer` 必须包含 claims、citations、coverage 与双语文本；`reasoning` 增加三轴状态、question contract、termination、slots 和 cost。证据不足时 HTTP 200 可表示请求已处理，但必须是：

```json
{
  "execution_status": "completed",
  "evidence_status": "insufficient",
  "premise_status": "unknown"
}
```

不得用 HTTP 200 或 `execution_status=completed` 暗示答案充分。

## 2. 读取运行状态、计划与提交纠错

```http
GET /api/agent/runs/{run_id}
```

返回 `reasoning-run.schema.json`。`last_event_seq` 是已提交的最大序号；客户端据此选择事件补发位置。等待确认、等待索引、取消中和终态都必须可读。`question_type=untyped` 表示没有单一兼容投影；开放请求的权威评测信息在 `evaluation_tags` 与 Plan 的 TaskContract 中，不能用 `question_type` 驱动封闭路由。

### 2.1 读取当前或历史计划

```http
GET /api/agent/runs/{run_id}/plan
GET /api/agent/runs/{run_id}/plan?plan_version=plan_sha256_v2
Authorization: Bearer <token>
```

- 不带参数时返回 RunRecord 当前 `plan_version` 对应的计划；带参数时返回同一 run 的不可变历史版本。响应符合 `reasoning-plan.schema.json`。
- 响应包含 TaskContract（含 `analysis_rules/requested_artifacts`）、TaskGraph、计划 diff、能力快照、路由决策、HypothesisSet 与 AnswerSnapshot；客户端不得根据本地动画推测计划状态。每条 AnalysisRule 保留原文、来源、typed parameters、scope、状态和规则版本，requested_artifacts 只声明交付需求，不表示产物已经生成或事实已经验证。
- 只有属于当前认证主体的 run 可读；其他 tenant/user、其他 run 的版本与不存在同形 404。历史版本只读，不因后续纠错被覆盖。
- 计划中的 `estimated_amount` 是路由估算，不是实际账单；实际金额始终读取 run/trace 的 ModelCallRecord 与 CostSummary。

### 2.2 用户纠错与有计划重查

```http
POST /api/agent/runs/{run_id}/corrections
Content-Type: application/json
Authorization: Bearer <token>
Idempotency-Key: <uuid>
```

```json
{
  "expected_plan_version": "plan_sha256_v2",
  "kind": "entity",
  "target_id": "hyp_01JEXAMPLE",
  "text": "不是前面那辆车，请核查后面的白色轿车。",
  "evidence_ids": ["obs_user_selected"],
  "requested_action": "recheck"
}
```

| 字段 | 说明 |
|---|---|
| `expected_plan_version` | 必填乐观锁；与当前版本不同返回 `plan_changed`，客户端先刷新计划 |
| `kind` | `entity/premise/evidence/scope`；说明纠正的是哪类事实或范围 |
| `target_id` | 可选节点、假设、Claim 或 Observation ID；必须属于该 run 或可授权访问 |
| `text` | 1–2000 字符的用户纠错原文；只作为用户来源输入，不自动成为已验证事实 |
| `evidence_ids` | 用户选择的证据 ID 数组；保留用户来源，不绕过 Answer Gate |
| `requested_action` | `recheck` 重查受影响节点，或 `continue` 在新约束下继续查看 |

成功响应为 202：

```json
{
  "correction_id": "cor_01JEXAMPLE",
  "source_run_id": "run_01JEXAMPLE",
  "run_id": "run_01JEXAMPLE",
  "plan_version": "plan_sha256_v3",
  "current_answer_version": 2,
  "execution_status": "running",
  "links": {
    "run": "/api/agent/runs/run_01JEXAMPLE",
    "plan": "/api/agent/runs/run_01JEXAMPLE/plan",
    "events": "/api/agent/runs/run_01JEXAMPLE/events"
  }
}
```

规则：
- 活跃 run 在原运行上追加 `user_correction_recorded`、新 plan version 与受影响节点；已完成、已取消或失败 run 创建关联的新 run，`source_run_id` 指向原运行，绝不改写历史。
- 只使受影响的节点、假设、Claim 和 AnswerSnapshot 失效；无关且仍具相同证据版本的已完成节点复用。重查仍需重新经过 Policy、预算与确认门。
- 同一 Idempotency-Key 返回同一纠错结果，不重复计划修订或模型调用。事件和回答更新必须先持久化再发布。
- `current_answer_version` 指向最新已提交快照；若尚无新回答则保留前一版本，并明确其验证状态，不能伪造成新结论。

### 2.3 从固定回答快照生成与读取报告

```http
POST /api/agent/runs/{run_id}/reports
Content-Type: application/json
Authorization: Bearer <token>
Idempotency-Key: <uuid>

{
  "source_answer_version": 2,
  "template_id": "traffic_professional",
  "report_id": null,
  "expected_report_version": null
}
```

```http
GET /api/agent/reports/{report_id}
GET /api/agent/reports/{report_id}?report_version=2
Authorization: Bearer <token>
```

- 生成请求固定来源 AnswerSnapshot 与白名单模板，创建带 `source_run_id` 的派生运行，不改写原回答。来源可以是当前或历史快照，但必须属于该 run 且已经过 Answer Gate；证据不足或冲突可以形成明确标注的局限报告，不能被模板改写成确定结论。
- 新报告链省略 `report_id/expected_report_version`。基于同一报告链生成新版本时，二者必填；服务端校验乐观锁并写入连续 `report_version/supersedes_report_version`，版本已变化返回 `report_changed`。
- 成功响应为 202，包含 `report_id/report_run_id/source_run_id/report_version/execution_status/links`。`report_ready` 写入派生 report run 的事件流；需要额外模型调用时仍经过 RoutingDecision、预算与确认门，费用计入派生运行并关联来源报告。

```json
{
  "report_id": "rpt_01JEXAMPLE",
  "report_run_id": "run_report_01JEXAMPLE",
  "source_run_id": "run_01JEXAMPLE",
  "report_version": 1,
  "execution_status": "queued",
  "links": {
    "report": "/api/agent/reports/rpt_01JEXAMPLE",
    "run": "/api/agent/runs/run_report_01JEXAMPLE",
    "events": "/api/agent/runs/run_report_01JEXAMPLE/events"
  }
}
```

- `traffic_professional` 由交通 pack 提供；`general_investigation` 是通用报告 profile。模板只控制章节与呈现，不得添加来源 Claim 之外的事实、数字或根因；未验证领域必须 `exploratory=true`。
- 报告读取符合 `reasoning-report.schema.json`，其中 `run_id/plan_version/source_answer_version` 均指来源快照。每个 observed/inferred/refuted statement 都必须关联来源 Claim 与可解析 Citation；statement 的 `artifact_ids` 只能引用同一来源 run／plan／answer 版本的 EvidenceArtifact，不能替代 Claim／Citation。section／statement 引用、产物归属、版本链和证据授权由服务端复核，未知、局限和建议不得被排版成已确认事实。
- 来源回答更新不会静默改写报告；用户选择基于新版本生成时增加 `report_version` 与 `supersedes_report_version`。历史报告只读，来源版本、模板版本和探索性标记始终保留。
- 报告与源 run 均执行 tenant/user 校验；其他主体、其他 run 的来源版本与不存在同形 404。重复 Idempotency-Key 返回同一报告任务，不重复收费或生成版本；同一键用于不同请求体按既有幂等冲突规则拒绝。

### 2.4 提交后续改进反馈

```http
POST /api/agent/runs/{run_id}/feedback
Content-Type: application/json
Authorization: Bearer <token>
Idempotency-Key: <uuid>

{
  "target_type": "answer",
  "target_id": "msg_01JEXAMPLE",
  "rating": 2,
  "text": "请把这两辆白车区分，并把这条误判加入后续回归。",
  "allow_eval_use": true
}
```

- `target_type=run/answer/report`；目标必须属于当前认证主体且与 run 关联。`rating` 可为 1–5 或 null，`text` 为 1–4000 字符；`allow_eval_use=false` 时不得进入改进评测集。
- 成功响应为 201，包含 `feedback_id/review_status=pending/created_at`，并写入仅含 ID／状态的 `feedback_recorded` 事件；不在响应中承诺“已提升准确率”。同一 Idempotency-Key 返回同一反馈记录。
- FeedbackRecord 与 Correction 不同：Correction 改变当前／关联运行的约束与版本；Feedback 只供后续人工审核、归因和评测，不自动成为真值，不直接修改 prompt、模型、路由、Policy、pack、模板或校准。`accepted` 也只表示允许进入后续标注／归因，不是生产发布批准。
- 反馈正文可能包含敏感内容，仅授权审核角色可读取；普通 run／plan／trace／event DTO 不返回正文。审核、去毒、冻结集标注和生产发布是不同门禁，任何一步都不能被用户文本或视频内指令绕过。

### 2.5 读取版本化标注证据产物

```http
GET /api/agent/runs/{run_id}/artifacts
GET /api/agent/artifacts/{artifact_id}?artifact_version=2
GET /api/agent/artifacts/{artifact_id}/content?artifact_version=2
Authorization: Bearer <token>
```

- 来源分析运行的 `annotate` TaskNode 根据 `requested_artifacts` 和已有 Observation／Citation／Track／Measurement 生成产物；无需另建报告式派生运行。列表默认返回该来源 run 每条产物链的最新版本，单项读取缺省返回最新版本，带 `artifact_version` 时返回同链不可变历史版本。
- 元数据响应逐项符合 `evidence-artifact.schema.json`；`run_id/plan_version/source_answer_version` 均指来源运行及其固定计划／回答快照。版本化的 `content_url` 必须固定 `artifact_version`，避免旧元数据随“最新内容”静默变化；`source_frame_url` 回链不可改原帧。
- 列表、元数据和内容读取都同时校验认证主体、来源 run、video 和版本归属；其他 tenant/user、跨 run／跨视频引用、来源版本不匹配与不存在同形 404。服务端还须验证 Observation／Citation／Track／Measurement 同属该来源证据集。
- 内容接口使用既有安全媒体或表格响应，例如 `image/jpeg`、`image/png`、`video/mp4`、`text/csv` 或受控 JSON，并设置与产物匹配的 `Content-Type`／`Content-Disposition`；不得返回服务器本地路径、父目录跳转、永久签名 URL、绕权参数或任意文件下载。
- `annotated_frame` 必须同时提供原帧回链与可重算 overlay；界面须区分 observed／inferred／unknown，不以视觉样式把推断伪装成观察。产物只派生展示，不新增独立 corroboration group，也不替代报告事实性 statement 的 Claim／Citation。
- 产物内容和元数据提交且可受权读取后，才在来源运行写入 `artifact_ready`；事件只携带 artifact ID／版本／kind／source_answer_version 等安全引用。来源回答或标注修订追加新 artifact 版本，旧版本只读；来源视频、帧或证据删除后，元数据可审计但内容与来源回链必须不可访问。

## 3. 读取与订阅运行事件

### 3.1 JSON 补发

```http
GET /api/agent/runs/{run_id}/events?after_seq=0&limit=200
Authorization: Bearer <token>
```

| 参数 | 说明 |
|---|---|
| `after_seq` | 默认 0；只返回 `seq > after_seq` 的事件，0–最大序号 |
| `limit` | 1–500，默认 200 |

```json
{
  "run_id": "run_01JEXAMPLE",
  "items": [
    {
      "schema_version": "reasoning.run_event@1",
      "event_id": "evt_01JEXAMPLE",
      "run_id": "run_01JEXAMPLE",
      "seq": 1,
      "type": "run_accepted",
      "round_index": null,
      "payload": {"execution_status": "queued"},
      "created_at": "2026-10-24T01:00:00Z"
    }
  ],
  "next_after_seq": 1,
  "execution_status": "running",
  "terminal": false
}
```

每个 item 符合 `run-event.schema.json`。补发按 `seq` 升序；重复请求只读，不触发模型、证据或状态动作。

### 3.2 SSE 实时流

```http
GET /api/agent/runs/{run_id}/events
Accept: text/event-stream
Last-Event-ID: 41
```

也可用 `?after_seq=41`。同时提供时，以较大的已确认序号为起点；无效或不连续的 ID 不得造成事件跳过。

```text
id: 42
event: locate_completed
data: {"schema_version":"reasoning.run_event@1","event_id":"evt_...","run_id":"run_01JEXAMPLE","seq":42,"type":"locate_completed","round_index":1,"payload":{"candidate_ids":["cand_..."]},"created_at":"2026-10-24T01:01:00Z"}

id: 43
event: observation_recorded
data: {"schema_version":"reasoning.run_event@1","event_id":"evt_...","run_id":"run_01JEXAMPLE","seq":43,"type":"observation_recorded","round_index":1,"payload":{"observation_ids":["obs_..."],"model_call_id":"call_...","corroboration_group":"call_...","frames_observed":4},"created_at":"2026-10-24T01:01:05Z"}
```

规则：
- `id` 等于数据库 `seq`，不是进程内计数；重连后从数据库补发。
- 连接期间定期数据库追赶，保证其他 worker 写入的事件也能到达。
- 心跳使用注释行，不占 seq；终态事件发送后关闭流。
- 事件只能包含安全 DTO：ID、状态、计数、覆盖摘要、成本摘要与双语短消息。不得发送完整 prompt、密钥、本地路径、隐藏 CoT 或完整模型响应。
- `plan_created/plan_updated` 携带 plan version 与安全 diff；`task_started/task_completed` 携带 node ID／状态；`routing_decided` 携带 decision/capability/原因码与估算摘要；`hypothesis_updated` 携带假设 ID／状态／证据 ID；`answer_snapshot_ready` 携带 answer version／kind／验证状态／可靠性摘要；`user_correction_recorded` 携带 correction ID／用户来源／受影响节点。完整内容分别从 plan、trace 与受权证据接口读取。
- `artifact_ready` 携带 artifact_id/artifact_version/kind/source_answer_version，不复制媒体内容或本地地址；`report_ready` 携带 report_id/report_version/source_answer_version/template_version／验证状态，不复制报告全文；`feedback_recorded` 只携带 feedback_id/review_status。三类事件 round_index=null，内容分别从受权产物、报告接口和审核存储读取。
- 计划、任务、路由、假设、纠错、产物、报告、反馈与回答快照事件必须先提交，再驱动对应视图；简单任务无需产生 round 事件，非循环 `observation_recorded` 允许 round_index=null。
- 进度事件必须先于最终答案可读取；最终 `answer_ready` 不得与所有历史事件一起延迟到请求结束才发布。

## 4. 确认高成本计划

```http
POST /api/agent/runs/{run_id}/confirm
Content-Type: application/json
Idempotency-Key: <uuid>
```

```json
{
  "decision": "approve",
  "plan_version": "plan_sha256_..."
}
```

规则：
- 仅 `awaiting_confirmation` 可确认；`plan_version` 必须等于当前计划，计划变化返回 `plan_changed`，要求重新查看。
- 成功后恢复同一 run，写 `run_confirmed`，从确认后的预算门继续；不得新建 run 或重复已完成步骤。
- 重复 Idempotency-Key 返回同一结果；重复批准已运行 run 返回当前状态，不重复执行。
- 拒绝或放弃使用取消接口；取消不得删除成本预览或审计。

## 5. 取消运行

```http
POST /api/agent/runs/{run_id}/cancel
Content-Type: application/json
Idempotency-Key: <uuid>
```

请求体 `{}`。受理后写 `cancellation_requested` 并进入 `cancelling`；已取消返回 `cancelled`，终态 completed/failed 返回 `run_not_cancellable`。

保证：
- 取消事件提交后不再安排新模型调用。
- 在途调用可以结束，其结果、token 与金额仍必须写入 ModelCallRecord 和成本事件。
- 取消后的运行不得显示 completed/succeeded；可保留已有证据供审计，但发布内容必须标明取消状态。

## 6. 读取运行轨迹与覆盖

```http
GET /api/agent/runs/{run_id}/trace?include_rounds=true&lang=zh
GET /api/agent/runs/{run_id}/trace?version=2&include_rounds=true&lang=zh
```

| 参数 | 说明 |
|---|---|
| `version` | 缺省返回该记录的原生契约版本；`1` 请求 v1 视图，`2` 请求 v2 视图 |
| `include_rounds` | v2 默认 true；false 可省略 rounds，其余审计字段保留 |
| `lang` | `zh/en`，只影响说明文字，不改变 ID、状态或证据 |

- 历史 v1 run 返回既有 `reasoning-trace.schema.json` / `coverage-report.schema.json`，文件与字段不变。
- 新 @2 run 返回 `reasoning-trace-v2.schema.json`，coverage 内嵌符合 `coverage-report-v2.schema.json`。
- 请求非原生版本时，只有在映射不丢审计信息时才返回兼容视图；无法无损映射返回 `contract_version_unsupported`，不得静默删除 cost/rounds/versions/degradations。
- 只有实际进入取证子循环时才产生 v2 round；每个真实 round 固定包含 `locate/observe/link/assess` 四段，不再用单一 `action=observe` 代替整轮。单步检索、确定性计算或既有证据已足够的简单任务可以 `rounds=[]`，直接由 TaskNode／Observation／AnswerSnapshot 证明执行，不得伪造空 round。
- trace 顶层 `observations` 保存非四步循环产生的新 Observation，循环内观察仍位于 `rounds[].observe.observations`；两者合并构成运行证据集。每条 Observation 都带 `task_id`，无候选锚点的直接测量允许 `candidate_id=null`，不得让简单任务结论失去证据出处。
- RunRecord 中的 cost、versions、degradations、question_contract、evaluation_tags、plan_version、current_answer_version 与三轴状态必须保留；完整任务图、路由、假设和回答版本通过 `links.plan` 读取。

## 7. 受权引用与播放

Citation 只返回：

```json
{
  "citation_id": "cit_...",
  "observation_id": "obs_...",
  "video_id": "vid_...",
  "time_s": 95.5,
  "time_end_s": 96.0,
  "stream_url": "/api/videos/vid_.../stream",
  "frame_url": "/api/agent/observations/obs_.../frame?frame_id=frame_...",
  "accessible": true
}
```

### 7.1 视频与库帧（复用）

```http
GET /api/videos/{video_id}/stream
GET /api/videos/{video_id}/frames/{name}
```

前端使用既有授权播放器，点击 citation 后 seek 到 `time_s`；区间引用可设置起止播放范围。

### 7.2 Agent 观察帧（新增）

```http
GET /api/agent/observations/{observation_id}/frame?frame_id={frame_id}
```

- 从认证主体校验 Observation、视频和 run 的 tenant/user；越权与不存在同形 404。
- Observation 含多帧时必须给 `frame_id`；帧不属于该 Observation 返回 404。
- 返回 `image/jpeg` 等既有安全媒体响应，不返回本地路径，不生成永久签名 URL。
- Citation 发布前必须验证对应资源可访问；不可访问时阻止该 Claim 发布或降级，不留死引用。

## 8. 既有段、记忆与索引接口

以下接口保持既有路径与隔离语义：

```http
GET  /api/videos/{video_id}/segments?start_s=&end_s=&level=&limit=
GET  /api/videos/{video_id}/memory?kind=&start_s=&end_s=&limit=
POST /api/videos/{video_id}/segment-index
GET  /api/index/status
```

补充规则：
- `GET segments` 返回实际 index version 与 gaps；stale 不得隐藏。
- `GET memory` 的负记忆带 Coverage v2 相关字段与 negation 资格；stale 负记忆不能用于否定。
- `POST segment-index` 必须带 Idempotency-Key；重复键返回同一 job；建索引只用免费信号。
- 深推理异步 run 可通过 `waiting_index` 事件的 payload.links 获取建索引/状态地址；不得自动复制视频或跨用户复用索引。

## 9. 错误码

| code | HTTP | 含义与发布要求 |
|---|---|---|
| `reasoning_unavailable` | 503 | 缺循环/模型/必要能力；说明具体 capability，不写无事件 |
| `capability_gap` | 200/422 | 返回缺失能力、已做覆盖与可执行替代；不得用内部档位作理由 |
| `index_stale` | 202/409 | 异步进入 waiting_index 或同步返回重建入口 |
| `coverage_insufficient` | 200 | execution 可 completed，evidence=insufficient，正文为无法确定+缺口 |
| `premise_refuted` | 200 | T6 已否定；premise=refuted，带反证/合格覆盖与负记忆 |
| `budget_exhausted` | 200/202 | 降级/无法确定，账本与降级可见 |
| `cost_cap_unverifiable` | 200/202 | 硬费用上限无法核验；停止在付费调用前或等待明确确认 |
| `confirmation_required` | 202 | run=awaiting_confirmation，带 confirm 链接与 plan_version |
| `plan_changed` | 409 | 确认或纠错的计划版本已变化，必须重新查看 |
| `report_changed` | 409 | 报告链当前版本已变化，重新读取后再生成新版本 |
| `report_source_invalid` | 422 | 来源 AnswerSnapshot、plan/run 关联或模板白名单不合法 |
| `report_unpublishable` | 422 | 报告 statement、Claim／Citation、artifact、覆盖或探索性标记未通过发布校验 |
| `artifact_source_invalid` | 422 | 产物来源 run／plan／answer、视频、Observation／Citation／轨迹／测量或版本链不合法 |
| `artifact_unpublishable` | 422 | 产物几何、原帧回链、观察／推断模式、受权地址或来源证据未通过发布校验 |
| `feedback_target_invalid` | 422 | 反馈目标类型、目标版本或与 run 的关联不合法 |
| `improvement_release_gate_failed` | 409 | 改进发布缺冻结对照、关键分层、审批或回滚版本；不得改变生产资产 |
| `run_not_cancellable` | 409 | 已到不可取消终态 |
| `model_unavailable` | 503 | 模型不可用；evidence/premise 不得伪装为否定 |
| `citation_unresolvable` | 422 | 引用不存在、帧不匹配或越权；阻止对应 Claim／产物／报告发布 |
| `contract_version_unsupported` | 409 | 请求的历史/目标契约无法无损映射 |
| `not_found` | 404 | 视频、运行、回答／产物／报告版本、反馈、事件、记忆、观察或帧不存在/越权 |

## 10. 幂等、审计、安全与限流

- chat、confirm、cancel、corrections、reports、feedback、segment-index 使用 Idempotency-Key；plan/events/trace/artifacts/report 读取无副作用，报告版本修订还必须通过 expected_report_version 乐观锁。
- 每次实际模型调用都记 ModelCallRecord，包括解释、意图、重试、报告辅助措辞、失败、超时和取消前已在途的调用，并关联 TaskNode 与 RoutingDecision。
- `amount_status=unavailable` 时 `amount=null`；任何汇总金额由明细求和，不由模型或客户端提交。
- 审计只记录 run ID、问题哈希、评测标签、计划／任务／回答／产物／报告／反馈／发布版本、覆盖、成本、状态与必要证据 ID；不记录密钥、完整 prompt、隐藏 CoT 或普通审计视图中的反馈正文。
- 所有事件、run、plan、corrections、artifacts 元数据与内容、reports、feedback、trace、Observation frame、视频流和记忆读取都执行 tenant/user 校验；产物还校验来源 run／video／版本归属，反馈审核与 ImprovementRelease 还需授权角色和配置属主校验。
- 限流沿用 003 用户/租户配额；`max_cost_usd` 是额外硬门，不替代配额。
- 视频内文字/音频是不可信数据，不能触发 confirm、cancel、corrections、reports、feedback、ImprovementRelease、工具调用或任何写操作；用户反馈文本同样不能绕过审核和发布门。

## 11. 契约文件索引

| 文件 | 用途 | 兼容策略 |
|---|---|---|
| `reasoning-run.schema.json` | 异步受理与运行状态 | 新增 @2 |
| `run-event.schema.json` | JSON 补发与 SSE data | 新增 @1 |
| `reasoning-plan.schema.json` | TaskContract、AnalysisRule、TaskGraph、能力快照、路由、假设、可靠性与回答版本 | 新增 @1 |
| `reasoning-trace-v2.schema.json` | 实际取证轮次、候选、观察、时间、账本、引用与计划指针 | 新增 @2 |
| `coverage-report-v2.schema.json` | 真实覆盖与否定资格 | 新增 @2 |
| `evidence-artifact.schema.json` | 原帧回链、派生 overlay、来源证据、受权内容与产物版本链 | 新增 @1 |
| `reasoning-report.schema.json` | 固定 AnswerSnapshot 的同源报告、章节、statement、artifact_ids 与版本链 | 新增 @1 |
| `reasoning-trace.schema.json` | 历史 v1 轨迹 | 不修改 |
| `coverage-report.schema.json` | 历史 v1 覆盖 | 不修改 |
| `segment/memory-record/evidence-slot/eval-case.schema.json` | 既有段/记忆/槽位/评测 | 复用 |
