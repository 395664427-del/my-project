# Data Model: 后台竞争结果对比与 Harness 成熟度评估

**Date**: 2026-11-17  
**Storage**: 不可变 JSON/JSONL + 双语 Markdown；无数据库迁移。

## 1. 总体原则

1. **双方分账**：我方与外部竞品各自有 attempt、答案、成本、状态和评分，不能共享一个含糊的“执行成功”。
2. **相似与正确分离**：SimilarityResult 不得包含 accuracy、winner 或 maturity 结论。
3. **事实与评分分离**：原始 AnswerArtifact/ExternalCall 不可变；评分和盲评通过新 revision 追加。
4. **未知不填零**：任何未返回用量、不可比较维度、缺失时间或不可信证据均为 null + 原因。
5. **秘密不落盘**：禁止保存 Authorization、API key、完整签名 URL、原始 `reasoning_content` 或任何等价思维链文本。
6. **复用既有权威**：043 Scorecard、attempt JSONL 和 honest_cost 是唯一评分/成本语义；044 不建立第二产品 Trace。

## 2. BenchmarkRun

一次冻结对照运行。

| 字段 | 语义 |
|---|---|
| `schema_version` | `044-benchmark-run@1` |
| `run_id` | 本次运行标识 |
| `dataset_id/dataset_version` | 数据集身份与代际 |
| `protocol_mode` | `fresh_independent` 或 `non_independent_regression`；本特性不产生 longitudinal 对照 |
| `case_refs[]` | 冻结案例引用与媒体内容哈希 |
| `our_arm` | 我方模型/工具/提示词/判据/配置指纹 |
| `external_arm` | `vlx-vr`、endpoint 指纹、温度、推理强度与供应商版本信息 |
| `scoring_version` | 相似度、043 评分、Harness 审计和报告 rubric 版本 |
| `budget_ref/cost_approval_ref` | 调用与额度批准；离线运行为 null |
| `status` | `draft/ready/running/completed/partial/blocked/cancelled` |
| `created_at/started_at/ended_at` | 真实时间；未结束为 null |

### 校验

- fresh 运行不得引用预存案例级答案、平台报告、索引、记忆或 witness。
- `completed` 要求所有已启动双方 attempt 均有终态和分母记录；否则只能 `partial`。
- 预检失败发生在任何已启动 attempt 前时为 `blocked`，不得写成 0 分运行。

## 3. PairedAttempt

同一案例、同一 attempt 序号下双方记录。

| 字段 | 语义 |
|---|---|
| `pair_id/run_id/case_id/attempt_index` | 配对主键 |
| `source_content_sha256/question_hash` | 同一原始媒体和题面证明 |
| `our_attempt_id/external_attempt_id` | 双方各自幂等身份 |
| `our_answer_ref/external_answer_ref` | 双方 AnswerArtifact 引用；失败可为 null |
| `our_status/external_status` | `planned/running/completed/partial/failed/timed_out/cancelled/invalid_output/blocked` |
| `our_denominator_included/external_denominator_included` | 已启动后必须 true |
| `our_cost_ref/external_cost_ref` | 双方独立成本 |
| `our_failure/external_failure` | 类型化失败原因与双语说明 |
| `created_at/completed_at` | 配对生命周期 |

### 校验

- 已启动任一侧失败后不得删除配对或把另一侧从分母移除。
- 一侧失败不自动改变另一侧语义成绩。
- 相同 `(run_id,case_id,attempt_index)` 不得重复写入。

## 4. AnswerArtifact

| 字段 | 语义 |
|---|---|
| `artifact_id/attempt_id/side` | `our` 或 `external` |
| `kind` | `answer` 或 `report` |
| `text` | 净化后的最终答案/报告正文 |
| `content_sha256` | 不可变内容哈希 |
| `structured_facets` | 可选的结论、实体、数量、状态、动作/结果和时间窗口；未提供则为 null |
| `source_refs[]` | 我方可访问证据或外部公开请求/响应净化引用 |
| `provenance` | 产生者、版本、配置指纹、创建时间 |
| `sanitization` | 移除鉴权、签名 URL 和推理文本的证明 |
| `supersedes[]` | 仅在新 revision 中指向旧 artifact，不改写原文 |

### 校验

- `side=external` 的 source_refs 不能被我方当成可访问像素证据。
- 外部 artifact 不得包含原始推理增量；只允许答案增量拼接结果。
- 结构化字段缺失不得从自由文本强行猜测；词法相似必须另标非语义指标。

## 5. SimilarityResult

| 字段 | 语义 |
|---|---|
| `similarity_id/pair_id/rules_version` | 结果身份与规则版本 |
| `conclusion/entities/detection_count/unique_tracklet_count/candidate_entity_count/state/action_outcome` | 各维度的 `agree/conflict/unknown`、可选分数、机器原因码和中英双语说明及双方原话引用；计数另带去重/断裂口径 |
| `text_similarity` | 可选 `lexical_similarity_not_semantic`，含算法、分数和限制 |
| `time_comparison` | 半开区间一对一窗口 IoU、中心 MAE、边界 MAE、对齐依据与匹配规则；点事件单列，不可比较为 null |
| `differences[]` | 类型、双方引用、机器原因码、中英双语差异说明和是否需人工裁决 |
| `disclaimer` | 固定“相似不代表正确 / Similarity is not correctness” |

### 校验

- 不包含 accuracy、winner、certification_eligible 或 maturity 字段。
- 三类计数不得互相替代；供应商无法提供对应口径时只能 `unknown/not_comparable`。
- 时间窗口统一 `[start_s,end_s)` 且 `end_s > start_s`；点事件使用独立 point 字段，不得以零长度区间参与 IoU。窗口匹配采用冻结的一对一规则，未匹配误差为 null。
- 单侧缺失时间、时间基准不一致或时间不可信时，所有对应数值为 null；`verdict=unknown` 时对应分数也必须为 null。
- 系统生成的 `reason`、`limitations` 不保存为单语自由文本，统一使用 `{reason_code,detail_zh,detail_en}`。

## 6. QualityOutcome

| 字段 | 语义 |
|---|---|
| `quality_id/pair_id/protocol_mode` | 质量结果与独立协议 |
| `our_scorecard/external_scorecard` | 复用 043 的语义×证据×路径 Scorecard |
| `semantic/time/measurement/evidence` | 双方分维度结果 |
| `comparison` | `our_win/external_win/tie/both_correct/both_wrong/undecidable` |
| `difference_kind` | 共同正确、共同错误、语义/证据/测量/覆盖/遵从分歧、运行失败等 |
| `adjudication_refs[]` | 独立 GT 或人工裁决依据 |
| `independent_quality_claim` | 只有满足独立 GT、评分和冻结协议才为 true |
| `limitations[]` | 小样本、区间跨零、缺失证据或不可比维度 |

### 校验

- `non_independent_regression` 下 `independent_quality_claim=false`。
- 双方各自严格成功仍由 043 必需门决定，不得由相似度或胜负覆盖。

## 7. HarnessAudit

| 字段 | 语义 |
|---|---|
| `audit_id/our_attempt_id/rules_version` | 审计身份 |
| `items[]` | 各必需审计项 |
| `maturity_decision` | `mechanism_pass/real_run_pass/independent_quality_pass/blocked/not_run` |
| `overall_limitations[]` | 任何未验证与不可推断范围 |

每个 item：

```text
dimension =
  planning | execution | tool_invocation | evidence | coverage |
  measurement | lifecycle | stop_delivery | report_compliance
status = pass | fail | not_run
required = true | false
evidence_refs[] = 真实轨迹、产物或复核记录
violation_codes[] = 机器可读失败原因
detail_zh/detail_en = 双语说明
```

### 校验

- `not_run` 不等于 pass，也不能自动成为数值 0。
- 任一必需项 fail/not_run 时，不得输出整体成熟。
- 报告声称执行的工具必须能在实际执行轨迹中找到，否则 execution=fail。

## 8. ReportReview

| 字段 | 语义 |
|---|---|
| `review_set_id/rubric_version` | 评审集与标尺版本 |
| `blind_items[]` | 来源隐藏的报告包、原 artifact 哈希、独立去标识视图哈希、来源标识扫描结果和映射密封引用；原报告不改写 |
| `reviews[]` | 每位复核员独立评分 |
| `adjudications[]` | 追加式分歧裁决与理由 |
| `source_reveal` | 裁决完成后才允许揭示的来源映射 |
| `formal_conclusion_allowed` | 两名独立复核员和必需裁决完成后才为 true |

评分维度固定为：

- `completeness`：问题与交付是否完整；
- `evidence`：引用、测量与内容支持；
- `clarity`：结构与可读性；
- `limitations`：未看、失败、冲突和未知；
- `delivery`：实际文件与交付状态；
- `bilingual`：中英完备；
- `compliance`：范围、用户指令和诚实边界。

每项使用 `pass/fail/not_run` 或冻结的整数等级；不允许仅用文风/长度推导专业。

## 9. ComparisonCost

| 字段 | 语义 |
|---|---|
| `our_cost/external_cost` | 双方 honest_cost envelope |
| `not_comparable_dimensions[]` | 供应商内部工具、解码、隐藏 token 等 |
| `wall_clock_comparison` | 可得的公开墙钟对比 |
| `failure_costs[]` | 失败、取消和停止失败相关已知成本 |

任一用量缺失必须为 null，并列入 `unknown_dimensions` 或 `not_comparable_dimensions`。

## 10. ExternalCall 与 MediaEgressGrant

### ExternalCall

| 字段 | 语义 |
|---|---|
| `external_attempt_id/public_request_id` | 本地幂等身份与供应商公开 ID |
| `endpoint_fingerprint/model/parameters_hash` | 不含凭证的配置身份 |
| `egress_grant_ref` | 外发批准的哈希引用，不是 URL |
| `status` | `prepared/streaming/content_finished/completed/failed/timed_out/cancel_requested/stop_sent/stop_failed/cancelled/invalid_output` |
| `answer_artifact_ref` | 净化后的答案 artifact |
| `sse_stats` | 累计响应字节、事件数、答案字符数、累计丢弃推理字节/字符数、是否收到空 choices 与 DONE；不保存推理正文 |
| `stop_status/stop_error` | `not_requested/requested/succeeded/failed` 与带原因码的中英双语净化说明 |
| `late_result_status` | `none/rejected_cancelled/rejected_superseded/rejected_revision` |
| `usage` | 可得的公开用量；未知为 null |

### MediaEgressGrant

| 字段 | 语义 |
|---|---|
| `grant_id/tenant_id/user_id/case_id/attempt_id` | 外发作用域 |
| `approval_ref` | 用户/策略批准 |
| `storage_key` | `tasks/{tenant}/{user}/{task}/` 下一次性副本键 |
| `url_sha256/expires_at` | 完整 URL 的哈希与到期时间；不保存 URL |
| `status` | `created/active/deleted/delete_failed/expired`；`delete_failed` 即进入持久 quarantine |
| `quarantine_ref` | 共享评测目录中跨进程阻塞记录；确认删除前不得为 null，清除后保留历史引用 |
| `deleted_at/deletion_error` | 清理事实；失败必须以带原因码的中英双语说明显式保留 |

### 状态机

```text
ExternalCall:
prepared → streaming → content_finished → completed
   │          │             │
   │          ├─────────────┴→ failed / timed_out / invalid_output
   └──────────┴→ cancel_requested → stop_sent → cancelled
                                  └→ stop_failed → cancelled + 停止风险

任何非终态 + 新 revision/取消 → late_result_status=rejected_*，不得覆盖新状态

MediaEgressGrant:
created → active → deleted
   │         ├→ delete_failed（写入跨进程 quarantine，禁止继续新的外发；启动/外发前重试清理）
   │         └→ expired（仍需删除临时副本；到期本身不等于完成清理）
   └→ expired
```

## 11. 不变量与禁止字段

所有 JSON Schema 使用字段白名单。以下内容一律禁止：

- `api_key`、`authorization`、`token`、`secret`、`password` 及其等价明文；
- 完整签名媒体 URL、URL query 中的签名材料；
- `reasoning_content` 原文或任何原始思维链；
- 将 null 用量自动改写成 0 的归一化；
- 外部答案被标为我方可访问证据或 gold；
- 只有计划记录的工具被标为 executed；
- `not_run` 被折算为 pass 或整体成熟。

## 12. 契约映射

| 契约 | 覆盖对象 |
|---|---|
| [benchmark-run.schema.json](./contracts/benchmark-run.schema.json) | BenchmarkRun、PairedAttempt、AnswerArtifact、ComparisonCost |
| [similarity-result.schema.json](./contracts/similarity-result.schema.json) | 分维度相似、时间比较、固定免责声明 |
| [quality-outcome.schema.json](./contracts/quality-outcome.schema.json) | 双方 043 评分、逐案胜负与独立声明边界 |
| [harness-audit.schema.json](./contracts/harness-audit.schema.json) | 逐项 pass/fail/not_run 与成熟度限制 |
| [report-review.schema.json](./contracts/report-review.schema.json) | 盲评、双人独立评分与追加裁决 |
| [external-call-manifest.schema.json](./contracts/external-call-manifest.schema.json) | ExternalCall、MediaEgressGrant、SSE/stop/清理事实 |
| [cli.md](./contracts/cli.md) | 后台命令、离线/真实门、退出码和输出位置 |
