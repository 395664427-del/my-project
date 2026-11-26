# Investigation Session API（加法式契约）

**Status**: Phase 1 设计稿，未实现。  
**Schema dialect**: JSON Schema 2020-12。  
**范围**: 只新增 `/api/investigation-sessions*`、`/api/evaluation-*` 与只读 Provider manifest 投影；不改变既有上传、聊天、任务、报告、播放、索引、Pack 安装或 Artifact 下载端点。

## 1. 边界与兼容原则

1. 既有 `/api/agent/chat` 等入口可在迁移期通过 adapter 创建/接续 InvestigationSession，但不得因此保留另一套生产执行器、计划器、状态账或 Trace。
2. 新 API 不提供“按题型选择执行器”“直接执行固定工具序列”或 `level/A0–A4` 参数。NLU 只形成 TaskContract；实际工具计划由同一模型主导循环产生。
3. 预算预设只接受 `fast/standard/thorough`，只投影预算上限、可用工具集合和收敛严格度；没有 `unlimited`。预算扩张只能通过用户或已审批租户策略的确认记录。
4. 041 是 TraceEvent、Trace API 和 writer 的权威边界。本文件**不新增** `/trace`、`/events`、run event schema、事件表或备用账本。响应中的 `trace_ref` 只指向 041。
5. 若 041 最小契约与权威 writer 尚未可用，创建/执行/恢复/确认接口返回 `503 trace_upstream_unavailable`，不得写入 `investigation_steps`、`agent_run_events` 或新表冒充统一 Trace。
6. 现有 029 Pack/Extension 安装接口继续负责安装；043 只新增 Provider manifest 的只读投影，不建立第二注册表。

## 2. 通用约定

### 2.1 Headers

| Header | 规则 |
|---|---|
| `Authorization` | 沿用平台既有鉴权；本文不定义、不接收也不展示任何密钥 |
| `Idempotency-Key` | 所有创建、turn、确认、改判、取消、恢复和评测运行写请求必填，至少 8 个字符 |
| `If-Match` | 修订敏感写请求必填，值为预期 `working_set_revision` 整数或既有 ETag |
| `Accept-Language` | `zh` / `en`，默认跟随用户/租户设置；错误与理由始终同时返回 `message.zh/message.en` |
| `Content-Type` | JSON 写请求为 `application/json` |
| `Accept` | 本文件没有 SSE 端点；041 Trace 的流式读取由其自身契约决定 |

### 2.2 标识、时间和空值

- 路径中的 `inv_id`、`call_id`、`case_id` 分别对应 `investigation_id`、`invocation_id`、`case_id`。
- 时间区间使用秒：`t_start/t_end/timestamps/max_gap_s`；系统可见时间使用 RFC 3339 `as_of`。
- `null` 表示未知、未采集或不适用；`0` 只表示真实测得/真实发生的零。
- `root_investigation_id` 永远非空，根会话自指；只有 `parent_investigation_id` 和 `conversation_id` 可为 null。
- 所有 schema 响应保留 `schema_version`；新增字段只能加法式发生，旧字段不得改变含义。

### 2.3 幂等与并发

- 同 `Idempotency-Key` + 同规范化请求体：返回首次请求的状态码与资源 id，不重复执行媒体计算、模型调用、写 Artifact 或外部副作用。
- 同 key + 不同请求体：`409 idempotency_conflict`。
- `If-Match` 与当前 `working_set_revision` 不一致：`409 revision_conflict`，返回 `expected_revision/actual_revision`，不执行请求。
- 迟到的 invocation 结果绑定原 `run_id + working_set_revision + idempotency_key`；已取消/被取代时只可记录 041 迟到拒绝事实和实际成本，不得 merge 到新 WorkingSet。

## 3. 租户、用户与可读性语义

### 3.1 两类隔离

| 资源 | 强制收窄 |
|---|---|
| Session、WorkingSet、QuestionGraph、EntityGraph、HypothesisSet、EvidenceGraph、Coverage、Budget、Delivery、EvaluationRun/Outcome、HistoryManifest | `tenant_id + user_id` 或经授权的数据集属主规则；历史/派生产物不得跨属主注入 |
| Provider manifest、安装配置、租户预算政策 | `tenant_id` + 既有配置权限 |
| Artifact、媒体、EvidenceUnit、Memory、Cache | 沿用 `tenant_id + user_id`，不得因 Provider 或评测调用绕过 |
| 独立 EvaluationCase | 数据管理权限 + 数据集属主规则；执行时不能借 case gold 向被测 Agent 泄漏答案 |

服务端从鉴权上下文派生 tenant/user。存储记录中的 `tenant_id/user_id` 用于校验，不接受客户端用它们切换到其他属主。

### 3.2 同形 404

跨用户、跨租户与资源不存在统一返回：

```json
{
  "error": {
    "code": "not_found",
    "message": {"zh": "资源不存在", "en": "Resource not found"},
    "request_id": "req_example",
    "retryable": false,
    "details": {
      "field_errors": [],
      "question_ids": [],
      "capability_gaps": [],
      "alternatives": [],
      "expected_revision": null,
      "actual_revision": null
    },
    "trace_ref": null
  }
}
```

不得通过错误码、响应大小、时延意图、资源标题或 `details` 泄露资源是否存在。该规则同样适用于证据、媒体、Artifact、记忆、缓存、Provider 调用结果和评测 outcome。经过鉴权但同一属主缺少 reviewer/config 角色时，才可返回 `403 permission_denied`。

### 3.3 撤回与历史

- 默认当前读排除 withdrawn/stale 记忆和不可复用 EvidenceUnit；历史图可读不可变修订以解释当时回答。
- `as_of` 查询只取该时刻可见版本，再排除被这些版本的 `supersedes[]` 指向的旧记录。
- 撤回不能硬删审计历史；当前检索、规划、追问、报告和缓存必须使用同一撤回判定。

## 4. Session 与调查执行端点

### 4.1 创建会话

`POST /api/investigation-sessions`

请求：

| 字段 | 必填 | 说明 |
|---|---|---|
| `goal` | 是 | `{original_text,lang,zh,en}`，只含目标，不含固定工具序列 |
| `source_refs` | 是 | 至少一项；内容 hash、timebase 与独立性组 |
| `conversation_id,parent_investigation_id` | 否 | 可空；根会话的 root id 由服务端自指 |
| `preferences` | 是 | 语言、真实 `model_profile_id`、`fast/standard/thorough` |
| `evidence_policy` | 是 | 版本化证据与否定政策 |
| `delivery_requirements` | 是 | 无交付要求时显式 `[]` |
| `budget_limits` | 是 | 未设置的维度为 null，不接受 unlimited |

响应：`201 Created`，返回符合 [investigation-session.schema.json](./investigation-session.schema.json) 的 `status=created` 会话。非空 QuestionGraph 由**同一 ReAct 的初始 assess** 生成，平台仅做 schema、依赖与环校验；空图或非法图返回 `422 question_graph_invalid`。不启用第二 Planner，也不创建“先跑起来再说”的会话。

### 4.2 查询会话

- `GET /api/investigation-sessions?conversation_id=&status=&limit=&cursor=`
- `GET /api/investigation-sessions/{inv_id}`
- `GET /api/investigation-sessions/{inv_id}/working-set?revision=&as_of=`

均返回 `200`。列表只返回当前 tenant+user 的资源；`revision` 与 `as_of` 不得用于读取其他属主历史。

### 4.3 发起一轮或追问

`POST /api/investigation-sessions/{inv_id}/turns`

请求：`{task_contract,expected_working_set_revision}`。追问使用新 `turn_id/run_id` 和新 TaskContract revision，可复用相同 InvestigationSession。

响应：`202 Accepted`：

```text
investigation_id, run_id, turn_id, status,
working_set_revision, trace_ref,
preprocessing{status,stage,reason,coverage_observation_ids}
```

- 无需新媒体计算时仍经过同一循环与停止门，可复用 V29 EvidenceUnit。
- 需要目录但目录缺失/过期时，`preprocessing.status=queued/building/partial/failed` 必须反映真实 BUILD；不得静默改成 direct 后声称预处理完成。
- 停止门未闭合的最终状态只能是 `partial/failed/cancelled`，不得返回 `answered`。

### 4.4 工具确认与预算扩张

`POST /api/investigation-sessions/{inv_id}/confirmations`

请求：`{subject_kind,subject_id,decision,reason,expected_working_set_revision}`。

- `subject_kind=tool_invocation`：确认对象是一次具体 ToolInvocation，不是档位或预先固定计划。
- `subject_kind=budget_expansion`：必须引用 expansion id；服务端记录已鉴权批准人或已审批租户策略，系统不得自我审批。
- `decision=approved/rejected`；成功后 `200`，返回更新后的 ToolInvocation 或 BudgetLedger。
- write/外部副作用工具未获批准不得执行；低成本只读工具不得无故打断用户。

### 4.5 取消与恢复

- `POST /api/investigation-sessions/{inv_id}/cancel` → `202`，状态 `cancelling`；停止发起新调用，保留已完成证据与成本。
- `POST /api/investigation-sessions/{inv_id}/resume` → `202`，从最后一致 WorkingSet + 041 后续事件恢复；不重复已完成的写副作用。
- `GET /api/investigation-sessions/{inv_id}/tool-invocations/{call_id}` → `200`，返回计划、拒绝、实际执行、成本/覆盖引用与迟到状态，符合 [tool-invocation.schema.json](./tool-invocation.schema.json)。

不提供客户端直接调用任意 Provider 的写接口；模型提出计划，统一 invocation wrapper 执行。

## 5. 证据、覆盖、预算与交付端点

| 方法与路径 | 成功响应 | 关键语义 |
|---|---|---|
| `GET /api/investigation-sessions/{inv_id}/evidence-graph?as_of=` | `200` EvidenceGraph | Observation→Measurement→Relation→Claim→Citation；Claim 按修订恢复 |
| `POST /api/investigation-sessions/{inv_id}/claim-revisions` | `201` 新 Claim revision | 人工复核改判；必须给双语理由、basis evidence、前后 revision 与 reviewer |
| `GET /api/investigation-sessions/{inv_id}/coverage?question_id=&partition=` | `200` `{items,coverage_cube}` | items 符合 CoverageObservation；六分区不能新增第七类 |
| `GET /api/investigation-sessions/{inv_id}/budget` | `200` BudgetLedger | 直接/间接模型、本地计算、解码、存储；未知用量为 null |
| `GET /api/investigation-sessions/{inv_id}/deliveries` | `200` DeliveryState | required 交付必须真实 Artifact 且验证通过 |

Claim 改判请求：`{claim_key,expected_claim_revision,statement,status,lifecycle_state,basis_evidence_ids,reason,reviewer}`。`basis_evidence_ids=[]` 返回 `422 correction_evidence_required`；unsupported/withdrawn Claim 不进入正文，并触发相关子问题重开。时间定位 Claim 还必须能解析 SourceFrameLocator、边界复核/不确定区间和动作/结果状态；`completed` 不自动意味着 `confirmed`，outcome 未观察不得由动作发生补写。

Coverage 响应总是包含实际 `timestamps/max_gap_s/roi/modality/question_id/semantic_status/measurement_validity`，以及源帧定位、解码/模型输入/语义成功计数；`source_frame=null` 只表示 legacy/unverified，不能通过新精确边界或强否定门。视觉语义或必需后处理失败后，读取到的是 compensation failed 投影，而不是陈旧 inspected/measured 成功投影。

Artifact 下载继续使用既有受权端点；043 只返回 `download_ref`，不创建公开媒体 URL、不内嵌真实媒体。

## 6. 独立评测端点

### 6.1 校验 Case

`POST /api/evaluation-cases:validate`

请求体符合 [evaluation-case.schema.json](./evaluation-case.schema.json)。`200` 返回 `{valid,issues[],normalized_content_hash}`，只执行确定性 schema/协议校验，不调用模型、不读取平台答案。

除 Schema 外，服务端必须检查：

- dev/test 的 source group、内容 hash 与人工近重复没有交叉；bootstrap 与 split 都使用同一 `source_group_id`；
- v2 的原 50 例双标范围不变，额外 4 个 dev 多段案例也必须双标并 adjudicate，共 54 个唯一案例；
- `split=test OR task_family=adversarial` 的原并集均有两份独立原始标注和 `adjudication.status=complete`；
- dev 通用任务有不同人员的 reviewer；
- 独立 case 为 `gold_origin=human_raw_media` 且 witness/platform task/report 引用为空；
- `answerability/expected_resolution` 不把正确否定混成 abstain；
- `freeze`、time tolerance、expected_answer、required_subgoals、review 与 block/frozen 状态完整。

### 6.2 启动与读取评测

`POST /api/evaluation-runs`

请求：`{dataset_id,dataset_version,freeze_manifest_hash,arm_ids,model_profile_id,budget_policy_ref,attempt_count,comparison_group_id,paraphrase_policy_ref,execution_protocol,generic_asset_manifest_ref,history_manifest_ref,history_manifest_sha256,cost_estimate,cost_approval_ref}`。

- `execution_protocol={mode,protocol_version}`；`mode` 只允许 `fresh_independent/longitudinal_memory/non_independent_regression`。
- fresh 运行不得传 history manifest，服务端必须拒绝任何预存案例级派生产物与答案型/gold 同源历史；当前 attempt 派生产物必须带原始媒体与当前 run/attempt provenance。
- longitudinal 必须传符合 [evaluation-history-manifest.schema.json](./evaluation-history-manifest.schema.json) 的冻结 manifest；记忆臂真实历史非空，无记忆臂跨轮历史为空。longitudinal 与 regression 永远 `independent_run=false`，不得进入 fresh 认证。
- arm id 只允许 `unified/single_frame/uniform_frames/fixed_window_pipeline/dense_full_clip/no_memory/no_index/no_verifier/mutation`；运行时必须按当前 protocol profile 校验有效臂，`no_memory` 只能用于 longitudinal，真实 Provider 另组且不得进入受控最强简单基线。
- `202` 返回 run id、执行协议与配置 hash；模型快照、预算策略、题面与配对任务必须一致。`dense_full_clip` 必须附逐调用真实源帧清单、max gap、分辨率和载荷，标准/叙事上限分别为 45/90 帧；完整范围不等于全部源帧输入。
- `cost_estimate` 必须包含开跑前冻结的 attempts、模型输入/输出 token、CPU/decode/wall/storage 上限，以及 `amount/currency`；价格或币种未知时对应字段为 `null`，不得写 0。`cost_approval_ref` 必须指向用户或已审批租户策略对**该配置 hash** 的明确批准；缺少批准、批准不匹配或预算余额 `unknown` 时，任何会产生非必要支出的运行返回 `422 cost_approval_required`，不得先跑后补。仅零外部支出的离线校验可走免确认路径。
- 禁止自动绑定同源历史 task/report/witness；发现泄漏或未声明访问使整个运行失去 independent 标记并 fail closed，不得只删除泄漏题。
- `GET /api/evaluation-runs/{run_id}` 返回配置、状态、协议、history/generic asset manifest 引用、planned/recorded attempt 数和 BLOCKED/INCOMPLETE 原因。
- `GET /api/evaluation-runs/{run_id}/outcomes` 返回逐例 [evaluation-outcome.schema.json](./evaluation-outcome.schema.json)，每条包含实际 `execution_protocol`、访问类别和违规记录。
- 所有已启动 attempts 保留分母；`failed/timed_out/cancelled/invalid_output/routing_error/missing_artifact` 不得剔除或写成“未检出”。

`strict_success` 仅由逐题答案、证据、轨迹、子目标与交付定义，不要求 `independent_run=true`。`certification_eligible` 才要求 `strict_success AND independent_run AND heldout_test AND certification_population=test_general_30 AND dataset/protocol/threshold profile 属于同一个 v2`；独立回归集和 longitudinal 也可逐案 strict success，但不能进入 fresh 认证总体，v1/v2 不得混报。

本 API 不直接返回“准确率已达标”结论；聚合报告必须另行链接冻结数据、基线、预算、逐例结果与统计区间。CLI 的 `gt lint/gt freeze/history lint` 与上述端点复用同一确定性校验器，不另写一套协议规则。

## 7. Provider manifest 只读投影

`GET /api/capability-providers/{capability_id}/manifest`

返回 `200` [provider-manifest.schema.json](./provider-manifest.schema.json)。配置按 tenant 收窄；manifest 的输入输出 Schema 决定 `{}` 是否合法：只有 input schema 没有必填参数时才允许无参调用，需要参数的工具由 typed schema/runtime 拒绝空占位。

安装、签名验证、禁用、撤回仍走既有扩展管理边界。`evaluation_only` 只允许安全门已通过、质量门 pending 的沙箱对照，不能提供生产 active 能力；`active` 不等于“准确率认证”，只表示许可、签名、沙箱和独立质量门记录已通过。`withdrawn` Provider 不得接受新调用，历史 invocation 仍可审计。

## 8. 错误模型

### 8.1 Envelope

所有 4xx/5xx 使用 §3.2 同形 envelope。`details` 只允许：

- `field_errors[]`: `{path,code}`，不返回敏感原值；
- `question_ids[]`: 受影响子问题；
- `capability_gaps[]`: `{capability_id,reason_code}`；
- `alternatives[]`: `{capability_id,description{zh,en}}`，必须可执行；
- `expected_revision/actual_revision`: 并发冲突信息，可为 null；
- `trace_ref`: 041 引用或 null，不附带原始思维链、凭证、签名 URL、媒体或完整不可信工具输出。

### 8.2 错误码

| HTTP | code | 语义 |
|---|---|---|
| 400 | `invalid_json` | JSON 无法解析 |
| 401 | `unauthenticated` | 未鉴权 |
| 403 | `permission_denied` | 同一属主缺少 reviewer/config 角色；不得用于跨租户探测 |
| 404 | `not_found` | 不存在、跨用户或跨租户，同形响应 |
| 409 | `idempotency_conflict` | 同 key 不同请求体 |
| 409 | `revision_conflict` | If-Match / WorkingSet / Claim revision 已变化 |
| 409 | `superseded` | 当前动作已被新修订替代 |
| 422 | `schema_validation_failed` | 不符合 2020-12 Schema |
| 422 | `question_graph_invalid` | 空图、悬空依赖、环或非法完整终态 |
| 422 | `invalid_roi` | ROI 缺失、坐标基准不明或目标未定位；不得默认裁中央 |
| 422 | `measurement_target_required` | 缺明确实体/tracklet 对，不能对任意检测对取极值 |
| 422 | `mechanism_binding_incomplete` | 主体/客体/时序/机制证据/替代解释评估不完整 |
| 422 | `negative_coverage_insufficient` | 时间、空间、对象、模态、密度或对照不满足否定门 |
| 422 | `source_timing_invalid` | 缺实测源帧/PTS、timebase 不符或把未验证序号/fps 当精确边界 |
| 422 | `seek_measurement_required` | 定位依赖 seek 但未记录实际落点与 signed/absolute error |
| 422 | `boundary_review_required` | 缺前/中/后实际帧复核、不确定区间或复核已失败 |
| 422 | `invalid_action_state_evidence` | ongoing/completed/interrupted/outcome 缺相应过程、结束、后态或反证 |
| 422 | `invalid_resolution_confidence` | other/content unknown/unavailable 混用，或模型自报置信度绕过政策 |
| 422 | `verification_unsupported` | 内容/推理复核不支持；相关子问题应重开 |
| 422 | `delivery_incomplete` | required 交付不存在或校验失败 |
| 422 | `capability_gap` | 缺真实 Provider/判据；返回具体缺口和替代路径 |
| 422 | `provider_gate_failed` | 许可、签名、沙箱或质量门未通过，只能 draft/disabled |
| 422 | `cost_approval_required` | 高成本调用或评测缺少与配置 hash 匹配的用户/租户批准；价格、币种或余额 unknown 不得按 0 放行 |
| 422 | `independence_violation` | gold/witness/切分泄漏；独立运行 fail closed |
| 422 | `correction_evidence_required` | 改判没有 basis evidence |
| 429 | `budget_exceeded` | 预算触顶；保留部分结果、未闭合子目标与成本，不标记 answered |
| 503 | `trace_upstream_unavailable` | 041 最小契约/writer 未就绪；禁止本地备用 Trace |
| 503 | `provider_unavailable` | Provider 不可用；覆盖落 failed，不写成未检出 |
| 504 | `provider_timeout` | 调用超时；保留成本与失败覆盖 |

所有用户可见 message、gap、alternative 和 failure detail 均同批提供 zh/en。错误响应不包含模型密钥、内部提示词、原始思维链或真实媒体。

## 9. 状态与验收不变量

- ToolInvocation：`plan_status=proposed → approved/rejected/superseded`；`execution_status=not_executed → executing → succeeded/failed/cancelled/late_rejected`。计划 approved 不代表执行 succeeded。
- Session 完整停止门：required 子问题允许终态 + Claim 证据政策 + 否定覆盖 + required 交付 + 冲突处理 + 合法停止理由。
- 复核拒绝、证据撤回和关键假设否证必须重开子问题；预算耗尽不得改成完整成功。
- 机制边的替代解释评估允许 `none_identified`，但必须有实际 query 和证据/未知记录；不得为通过 API 校验硬造第二解释。
- 合理拒答不计 strict success；`correct_negative/refute_premise` 是 answered/confirmed 的答案路径，不必然是 abstain。
