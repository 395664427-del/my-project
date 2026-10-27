# Data Model · Agentic Video Platform（011）

> Phase 1 数据模型。字段是契约级（Pydantic/JSON Schema 可校验），不是数据库 DDL；
> 具体表/索引在 `tasks.md` 的迁移任务中落地。所有实体默认带 `tenant_id`；内容实体另带
> `user_id`；配置/包实体只带 `tenant_id`。

## 0. 约定

- **ID**：`<prefix>_<ulid>`，如 `obs_01J...`、`claim_01J...`、`run_01J...`；全局唯一、不可重用。
- **时间**：UTC ISO-8601；视频内时间用秒（`t_start/t_end`）并附 `time_base`。
- **LocalizedText**：`{"zh": "...", "en": "..."}`，两者非空；所有用户可见文本必须使用。
- **版本**：语义版本 `major.minor.patch`；历史运行绑定实际版本，不随最新版漂移。
- **扩展**：只允许显式 `extensions` 对象；主体字段 `additionalProperties:false`。
- **删除**：软删除用于审计；内容删除必须级联派生产物/索引/缓存；审计元数据保留。
- **隔离**：内容查询 `tenant_id + user_id`；配置/包查询 `tenant_id`；越权与不存在同形 404。

## 1. 实体总览

```text
Tenant 1─* User 1─* Conversation 1─* Message
  │                 │
  │                 └─* AgentRun 1─* StepRun
  │                        │
  │                        ├─* Observation ─* Claim
  │                        ├─* RoutingDecision
  │                        └─* CostRecord
  ├─* VideoAsset 1─* Camera/Site
  ├─* PackVersion 1─* RecipeVersion
  ├─* Capability
  ├─* EvaluationSet 1─* EvaluationRun
  ├─* Alert 1─* Disposition
  └─* DeploymentProfile / EdgeNode
```

## 2. 身份、租户与对话

### Tenant

| 字段 | 类型 | 说明 |
|---|---|---|
| `tenant_id` | string | 主键 |
| `name` | LocalizedText | 租户显示名 |
| `plan` | enum | `cloud / on_prem / hybrid / edge / air_gapped` |
| `data_residency` | string | 区域/驻留策略 |
| `quota` | object | 任务/并发/token/成本上限 |
| `retention` | object | 视频/证据/报告/审计保留天数 |
| `created_at` | datetime | |

### User / Role

| 字段 | 类型 | 说明 |
|---|---|---|
| `user_id` | string | 主键 |
| `tenant_id` | string | 外键 |
| `username` | string | 唯一（租户内） |
| `roles` | array<enum> | `viewer / analyst / operator / admin / developer / auditor` |
| `locale` | enum | `zh / en` |
| `status` | enum | `active / disabled / guest` |

校验：至少一个角色；管理员内容访问仍受用户隔离约束；游客令牌一次性、可吊销、有过期。

### Conversation / Message

| 实体 | 关键字段 | 说明 |
|---|---|---|
| Conversation | `conversation_id`, `tenant_id`, `user_id`, `title`, `created_at`, `deleted_at` | 会话 |
| Message | `message_id`, `conversation_id`, `role` (`user/assistant/tool/system`), `content`, `attachments[]`, `intent_id?`, `run_id?`, `created_at` | 消息；附件引用 VideoAsset/ImageAsset |

`attachments[]`：`{kind: video|image|clip|task|event, id, scope}`；附件必须在同一 `tenant_id+user_id`。

## 3. 媒体、点位与时间

### VideoAsset

| 字段 | 类型 | 说明 |
|---|---|---|
| `video_id` | string | 主键 |
| `tenant_id` / `user_id` | string | 作用域 |
| `source` | object | `upload / camera / url / object_key` |
| `path` / `object_key` | string | 存储位置 |
| `sha256` | string | 内容哈希；去重/复现 |
| `duration_s` | number | 以解码实测为准 |
| `fps` / `width` / `height` | number | 元数据 |
| `time_base` | object | 时区、墙钟起点、时钟偏差、对齐置信度 |
| `camera_id?` / `site_id?` | string | 点位 |
| `retention` | object | 保留策略 |
| `created_at` / `deleted_at` | datetime | |

### Camera / Site

| 字段 | 类型 | 说明 |
|---|---|---|
| `camera_id` / `site_id` | string | 主键 |
| `tenant_id` | string | 作用域 |
| `name` | LocalizedText | 显示名 |
| `location` | object | 经纬度/坐标系/区域 |
| `heading_deg` / `coverage` | number/object | 朝向/覆盖范围 |
| `timezone` | string | IANA |
| `status` | enum | `online / offline / unknown` |

无位置元数据时：结果必须说明“无位置元数据”，不得显示空白地图（FR-047）。

### TimeRange

| 字段 | 类型 | 说明 |
|---|---|---|
| `start_s` / `end_s` | number | 视频内秒 |
| `wall_clock` | datetime? | 墙钟时间 |
| `timezone` | string | |
| `alignment` | enum | `exact / estimated / unknown` |
| `error_s` | number? | 对齐误差 |

## 4. Agent：意图、计划、运行

### IntentRecord

| 字段 | 类型 | 说明 |
|---|---|---|
| `intent_id` | string | 主键 |
| `tenant_id` / `user_id` / `conversation_id` | string | 作用域 |
| `intent` | enum | `search / observe / analyze / compare / report / act / clarify / unsupported` |
| `slots` | object | scope/target/output/hard_constraints/soft_constraints |
| `missing_slots` | array<string> | |
| `confidence` | number | 0–1；非校准 |
| `layer` | enum | `rule / small_model / strong_model` |
| `need_clarification` | boolean | |
| `unsupported_reason` | LocalizedText? | |
| `created_at` | datetime | |

### Plan / PlanStep

| 字段 | 类型 | 说明 |
|---|---|---|
| `plan_id` | string | 主键 |
| `run_id` / `intent_id` | string | |
| `goal` | LocalizedText | 目标 |
| `success_criteria` | array<LocalizedText> | |
| `scope` | object | videos/time/cameras/library/tasks |
| `level` | enum | `A0 / A1 / A2 / A3 / A4` |
| `steps` | array<PlanStep> | 见下 |
| `estimated_cost` / `estimated_duration_s` | object/number | |
| `data_boundary` | object | 哪些数据离开边缘/租户/区域 |
| `degradation_risks` | array<LocalizedText> | |
| `status` | enum | `draft / awaiting_confirmation / approved / running / completed / failed / canceled / replanned` |
| `version` | int | 重规划递增 |
| `diff_from_previous` | object? | 重规划 diff |

**PlanStep**：`step_id`, `use` (capability/recipe id), `needs[]`, `when?`, `params`, `budget`,
`checkpoint`, `on_failure`, `status` (`pending/running/succeeded/failed/skipped/degraded`).

### PlanConfirmation

| 字段 | 类型 | 说明 |
|---|---|---|
| `confirmation_id` | string | 主键 |
| `plan_id` / `run_id` | string | |
| `token_hash` | string | 确认令牌哈希；一次性 |
| `scope_hash` | string | 计划范围/成本哈希；计划变更即失效 |
| `confirmed_by` / `confirmed_at` | string/datetime | |
| `expires_at` | datetime | |

### AgentRun / StepRun

| 字段 | 类型 | 说明 |
|---|---|---|
| `run_id` | string | 主键 |
| `tenant_id` / `user_id` / `conversation_id` / `task_id?` | string | 作用域 |
| `intent_id` / `plan_id` | string | |
| `level` | enum | A0–A4 |
| `status` | enum | `queued / planning / awaiting_confirmation / running / succeeded / degraded / failed / canceled` |
| `engine_path` | string | `openjiuwen.ReActAgent / deterministic / hybrid` |
| `degradations[]` | array<object> | `{code, reason, step, capability, impact}` |
| `cost` | object | tokens/calls/currency |
| `versions` | object | pack/recipe/model/prompt versions |
| `started_at` / `ended_at` | datetime | |

**StepRun**：`step_run_id`, `run_id`, `step_id`, `capability_id`, `status`, `latency_ms`,
`input_summary`, `output_summary`, `observation_ids[]`, `error_code`, `degraded`, `attempt`.

### RoutingDecision

| 字段 | 类型 | 说明 |
|---|---|---|
| `routing_id` | string | 主键 |
| `run_id` / `step_run_id` | string | |
| `request` | object | modality/task/constraints/location |
| `candidates[]` | array<{capability_id, score, reason}> | |
| `selected` | string | |
| `fallback_chain[]` | array<string> | |
| `failure_reason` | string? | |
| `versions` | object | |
| `created_at` | datetime | |

## 5. 能力、领域包与 Recipe

### CapabilityDescriptor

| 字段 | 类型 | 说明 |
|---|---|---|
| `capability_id` | string | 如 `perception.detect.yolox_s` |
| `kind` | enum | `llm / vlm / embedding / detector / tracker / cv / retrieval / ocr / asr / sensor / action` |
| `display_name` | LocalizedText | |
| `modalities` | object | input/output |
| `tasks` | array<string> | 适用任务 |
| `deployment` | array<enum> | `central / edge` |
| `resources` | object | gpu/cpu/memory |
| `cost` | object | kind/unit/estimate |
| `latency` | object | p50/p95 |
| `quality` | object | benchmark/metric/value/sample_size/version；未评测 `unknown` |
| `constraints` | object | max_resolution/min_object_px/night/occlusion 等 |
| `version` | string | |
| `health` | enum | `ready / degraded / unavailable / unknown` |
| `fallback` | array<string> | |
| `license` | string? | 模型/算法许可 |

### PackManifest / PackVersion

| 字段 | 类型 | 说明 |
|---|---|---|
| `pack_id` | string | 如 `traffic_accident` |
| `version` | string | 语义版本 |
| `display_name` | LocalizedText | |
| `ontology` | object | entities/events/primitives/relations |
| `measurements[]` | array<object> | id/unit/method |
| `severity` | object | levels |
| `prompts` | object | system/review/… |
| `report_templates` | object | brief/full |
| `evaluation` | object | set/metrics/baseline |
| `maturity` | enum | `draft / shadow / assisted / auto` |
| `compliance` | object | retention/human_review/data_residency |
| `compatible_event_schema` | string | `3.x` / `4.x` |
| `tenant_overrides` | object? | 租户级覆盖 |
| `created_at` / `published_at` | datetime | |

### RecipeSpec / RecipeVersion

| 字段 | 类型 | 说明 |
|---|---|---|
| `recipe_id` / `version` | string | |
| `pack_id` | string | |
| `display_name` | LocalizedText | |
| `inputs` / `outputs` | object | 声明式 |
| `steps[]` | array<StepSpec> | `id/use/needs/when/params` |
| `budgets` | object | max_cost/max_wall_s/max_frames/max_calls |
| `checkpoints[]` | array<string> | `after:<step>` |
| `on_failure` | object | 每步失败策略 |
| `maturity` | enum | 同 Pack |
| `compatible_pack_versions` | string | 范围 |

## 6. 证据与结论

### Observation

| 字段 | 类型 | 说明 |
|---|---|---|
| `observation_id` | string | 主键 |
| `tenant_id` / `user_id` | string | 作用域 |
| `source` | object | video/frame/clip/task/sensor/web/manual |
| `time` | TimeRange | |
| `region` | object | bbox/polygon/full_frame |
| `modality` | enum | `visual / audio / text / sensor / structured / human` |
| `content` | object | `summary`（LocalizedText）、`label`、`attributes`、`value`；`summary` 是用户可见摘要，双语必填 |
| `method` | object | capability_id/version/params_hash |
| `confidence` | object | score/calibrated/source |
| `evidence_ref` | object | frame/clip/raw path |
| `created_at` | datetime | |
| `extensions` | object? | |

### Claim / ClaimEvidence

| 字段 | 类型 | 说明 |
|---|---|---|
| `claim_id` | string | 主键 |
| `tenant_id` / `user_id` | string | |
| `statement` | LocalizedText | 用户可见结论 |
| `subject` | object | event/video/entity |
| `predicate` | string | 如 `collision_occurred` |
| `value` | JSON | bool/number/string/object |
| `time` | TimeRange? | |
| `state` | enum | `unverified / suspected / confirmed / refuted` |
| `confidence` | object | score/calibrated |
| `evidence_ids[]` / `counter_evidence_ids[]` | array<string> | |
| `method` | object | fusion/version |
| `review` | object | required/reviewer/reviewed_at/decision |
| `citations[]` | array<Citation> | |
| `created_at` / `updated_at` | datetime | |

**ClaimEvidence**：`claim_id`, `observation_id`, `role` (`support/counter`), `weight`, `note`.

### Citation

`citation_id`, `claim_id`, `observation_id`, `locator` (`frame_path/clip_path/time/measurement`),
`label` (LocalizedText), `accessible` (bool), `checked_at`.

校验：
- `state=confirmed` ⇒ `evidence_ids.length >= 2`，除非 pack 声明单证据例外并写理由。
- 高风险谓词 ⇒ `review.required=true`。
- 每条 citation 必须解析到存在且受权的 Observation；否则阻止发布。
- `confidence.calibrated=false` 时不得在 UI 显示为概率。

## 7. 输出：Answer / Report / Dossier / Alert

### Answer / Report / Dossier

| 实体 | 关键字段 | 说明 |
|---|---|---|
| Answer | `answer_id`, `run_id`, `level` (A0–A4), `text` LocalizedText, `claims[]`, `citations[]`, `evidence_coverage`, `limitations[]`, `suggested_next[]` | Chat 回答 |
| Report | `report_id`, `run_id`, `scope`, `method`, `claims[]`, `citations[]`, `limitations[]`, `cost`, `review_recommendation`, `lang` | 完整报告 |
| Dossier | `dossier_id`, `run_id`, `timeline[]`, `candidate_links[]`, `coverage_gaps[]`, `unexplained_periods[]`, `next_steps[]` | 多视频调查 |

`evidence_coverage`：`{level, scope, watched_frames, searched_scope, not_analyzed[]}`；
A0 必须 `watched_frames=0` 且声明未看视频；A2 必须列实际观察帧/片段。

### Alert / Recommendation / Disposition

| 字段 | 类型 | 说明 |
|---|---|---|
| `alert_id` | string | |
| `tenant_id` / `user_id` | string | |
| `risk_type` | string | pack 定义 |
| `severity` | enum | pack 定义 |
| `claim_ids[]` / `citation_ids[]` | array<string> | |
| `recommendation` | LocalizedText | 建议动作 |
| `assignee` / `queue` | string? | |
| `status` | enum | `open / acknowledged / dispatched / reviewing / false_positive / resolved / escalated` |
| `review` | object | 人工复核记录 |
| `created_at` / `updated_at` | datetime | |

状态转换只允许白名单；每次转换写 AuditEvent；反馈进入评测，不改写历史 Claim。

## 8. 评测、运行记录与运维

### EvaluationSet / EvaluationRun / BenchmarkCard

- EvaluationSet：`eval_id`, `pack_id`, `version`, `cases[]`（正/负/边界），`metrics[]`。
- EvaluationRun：`eval_run_id`, `pack_id`, `recipe_id`, `versions`, `metrics`, `baseline_diff`,
  `status`, `created_at`。
- BenchmarkCard：`pack_id`, `version`, `dataset`, `sample_size`, `metrics`, `known_limitations`,
  `maturity`, `published_at`。

### RunRecord / ReplayBundle

| 字段 | 类型 | 说明 |
|---|---|---|
| `run_id` | string | |
| `tenant_id` / `user_id` | string | |
| `intent` / `plan` / `steps[]` | object | |
| `versions` | object | pack/recipe/model/prompt/capability |
| `evidence_ids[]` / `claim_ids[]` | array<string> | |
| `cost` / `degradations[]` | object/array | |
| `input_hashes[]` | array<string> | |
| `replay` | object | 命令/参数/所需版本 |
| `created_at` | datetime | |

### AuditEvent / CostRecord

- AuditEvent：`audit_id`, `tenant_id`, `user_id`, `action`, `resource`, `result`, `request_id`,
  `ip?`, `created_at`；追加式，不可修改。
- CostRecord：`cost_id`, `tenant_id`, `run_id`, `task_id`, `capability_id`, `model`, `pack_id`,
  `input_tokens`, `output_tokens`, `currency`, `amount`, `cached`, `created_at`。

### DeploymentProfile / EdgeNode / InterfaceContract

- DeploymentProfile：`profile_id`, `kind` (`cloud/on_prem/hybrid/edge/air_gapped`),
  `capabilities[]`, `data_residency`, `model_placement`, `offline`, `sync_policy`。
- EdgeNode：`node_id`, `tenant_id`, `site_id`, `status`, `last_seen`, `capabilities[]`,
  `buffer_stats`, `sync_cursor`。
- InterfaceContract：`interface` (`web/cli/rest/mcp/a2a`), `operation`, `available`,
  `limitations`, `confirmation`, `version`。

## 9. 状态机

### Plan / Run

```text
draft → awaiting_confirmation → approved → running → succeeded
                                     │         ├→ degraded
                                     │         └→ failed
                                     └→ canceled
running → replanned → awaiting_confirmation → ...
```

### Claim

```text
unverified → suspected → confirmed
     │           ├→ refuted
     └───────────┘
confirmed → refuted（新反证；保留历史）
```

### Alert

```text
open → acknowledged → dispatched → reviewing → resolved
  │         │              │           └→ escalated
  └→ false_positive ←──────┘
```

### Pack / Recipe Maturity

```text
draft → shadow → assisted → auto
```
不得跳级；降级可随时回退；`auto` 需评测/抽检/漂移监控。

## 10. Event v3 → v4 映射

| Event v3 | v4 / Observation/Claim | 规则 |
|---|---|---|
| `type` enum（4 类） | `event_type_id: string` + `primitive` | v3 读取时映射为 `core_type`；v4 允许 pack 扩展 |
| `evidence.frames[]` | Observation(visual, frame) | 每帧一个 Observation，保留路径/时间 |
| `evidence.measurement` | Observation(structured, measurement) | 测量值与有效性进入 content |
| `evidence.model_quotes[]` | Observation(text, model_quote) | 模型/提示词版本进 method |
| `suspected` | Claim.state `suspected/confirmed` | confirmed 仍需证据门槛 |
| `severity` | Claim/Alert severity | 由 pack 定义 |
| `name_zh/name_en` | LocalizedText / pack label | 缺翻阻止发布 |
| `limitations[]` | Answer/Report limitations | 不得丢弃 |

兼容规则：v3 事件必须能转成 v4 读取视图；v4 新增字段不要求 v3 写入；旧报告仍可打开。

## 11. 存储映射（增量）

| 表 | 关键列/索引 | 说明 |
|---|---|---|
| `agent_plans` | `plan_id PK`, `run_id`, `tenant_id`, `user_id`, `status`, `version` | 计划/确认 |
| `observations` | `observation_id PK`, `tenant_id`, `user_id`, `video_id`, `modality`, `created_at` | 证据 |
| `claims` | `claim_id PK`, `tenant_id`, `user_id`, `state`, `predicate` | 结论 |
| `claim_evidence` | `claim_id`, `observation_id`, `role` | 多对多 |
| `routing_decisions` | `routing_id PK`, `run_id`, `selected` | 能力路由 |
| `pack_versions` | `pack_id`, `version`, `maturity` | 包版本 |
| `recipe_runs` / `recipe_steps` | `run_id`, `recipe_id`, `status` | 执行 |
| `benchmark_cards` | `pack_id`, `version` | 评测卡 |
| `edge_nodes` | `node_id PK`, `tenant_id`, `status` | 边缘 |

索引：所有内容表 `(tenant_id, user_id, created_at)`；证据按 `(video_id, t_start)`；
Claim 按 `(tenant_id, state)`；路由按 `(run_id)`。

## 12. 验证规则（契约测试）

1. 每个内容实体必须有 `tenant_id`；用户内容必须有 `user_id`。
2. `LocalizedText.zh/en` 非空；缺一即失败。
3. Observation 的 `source/time/method/confidence` 必填；缺一不得作为 confirmed 独立证据。
4. Claim confirmed ≥2 独立 Observation（或 pack 例外 + 理由）；高风险必须 review。
5. Citation 必须解析到存在且受权的 Observation；断链/越权阻止发布。
6. 版本字段不可为空；历史运行不得被最新版本覆盖。
7. 删除级联派生产物/索引；审计保留。
8. Event v3/v4 双向兼容测试；旧报告可打开。
