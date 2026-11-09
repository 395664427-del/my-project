# API Contract: 勘查作业（Investigation）

**Date**: 2026-11-09 | **Spec**: [../spec.md](specs/032-analyst-agent-core/spec.md) | **Data model**: [../data-model.md](specs/032-analyst-agent-core/data-model.md) | **Schemas**: 同目录 `*.schema.json`

本文件只定义**客户端需要的新端点**。既有 P0–P6、场景包、检索、报告、`/api/agent/*` 语义一律不变（FR-065/066/068）；本规格是增量路径，不给既有端点加语义。所有新端点都挂在既有 FastAPI 应用下、走 `/api` 前缀，因此 `/api/v1/...` 别名自动生效。

---

## 0. 通用约定

| 项 | 约定 | 依据 |
|---|---|---|
| 鉴权 | 会话 Cookie / Bearer JWT（与 003 一致）；未登录 401 | 003 |
| 租户隔离 | 所有读写同时带 `tenant_id + user_id`；跨租户 / 跨用户与不存在**同形 404**，不泄露存在性 | AGENTS.md 硬约束 |
| 语言 | `Accept-Language` 或 `?lang=zh|en`；文案字段成对出现（`_zh` / `_en`）。**引文例外**：模型原话单语 + `lang` 标记，不做机器翻译 | FR-064 / 宪法 IV |
| 幂等 | 受理端点支持 `Idempotency-Key` 头：同键同体 → 同一 `investigation_id`；同键异体 → 409 | FR-056 |
| 不自动提交 | 勘查端点**永不**自动创建 P0–P6 任务；转正式分析必须经 `POST .../convert` 且带 `confirm=true` | FR-071 |
| 时间 | 秒用浮点，半开区间 `[t_start, t_end)`；时间戳 ISO-8601 UTC（`Z`） | FR-058 |
| 错误形状 | 与平台既有契约一致：`{"error": {"code", "message_zh", "message_en", "request_id", "details"}}` | 003 |
| 禁用缓存 | 运行中详情的 `Cache-Control: no-store` | 016 同款 |

### 0.1 与 011「多视频调查」的并存

仓库已有 `src/panoptes/agent/investigation.py`（011 的多视频 dossier），它**没有**同名 HTTP 资源，只经由 `/api/agent/chat` 返回。本文的 `Investigation` 是新资源：标识前缀 `inv_`，路径 `/api/investigations`。两者不共享表、不共享 id、不互相降级。

### 0.2 SSE 的一条硬规则

`GET /api/investigations/{id}/events` **只有**客户端显式发送 `Accept: text/event-stream` 时才开流；其它情况（含浏览器 `fetch` 默认的 `Accept: */*`）一律回 JSON 快照。这条规则沿用 2026-11-01 的既有修复——否则前端会挂在一个永不结束的流上，表现为「进度面板空白」。

---

## 1. POST /api/investigations/estimate — 预估与配额预览

选择 `unlimited` 或手动调高预算**之前**必须先看到本次预估消耗与租户剩余额度（FR-045、SC-015）。**不产生任何作业，不计费，不需要幂等键。**

**请求**

```json
{
  "video_id": "vid_...",
  "question": "有没有值得看的事",
  "question_lang": "zh",
  "role_id": "investigator",
  "time_range": {"t_start": 0, "t_end": 1200},
  "budget_preset": "standard",
  "index_policy": "auto"
}
```

| 字段 | 必填 | 校验与说明 |
|---|---|---|
| `video_id` | ✓ | 当前用户可读；否则 404（同形） |
| `question` | ✓ | 1–2,000 字符 |
| `question_lang` | — | `zh` / `en`，默认跟随 `Accept-Language` |
| `role_id` | — | `investigator`（默认）/ `verifier` / `examiner`；未实现的角色 422（FR-003） |
| `time_range` | — | `0 ≤ t_start < t_end ≤ 实测时长`；超出 422 `time_range_invalid` |
| `budget_preset` | — | `fast` / `standard` / `thorough` / `unlimited`；默认 `standard` |
| `index_policy` | — | `auto` / `direct` / `index_first`；`auto` 表示按时长分流（FR-069） |

**响应 200**

```json
{
  "estimate": {"tokens": 210000, "wall_s": 300, "cpu_s": 120, "frames": 400},
  "basis": {"duration_s": 1200.0, "preset": "standard", "index_policy": "auto", "catalog_state": "missing"},
  "quota": {"remaining_tokens": 900000, "remaining_wall_s": 3600, "snapshot_at": "2026-11-09T00:00:00Z"},
  "index_plan": {"will_index_first": true, "threshold_s": 300, "estimated_index_wall_s": 95},
  "degradations": ["catalog_missing"]
}
```

| 返回字段 | 说明 | 依据 |
|---|---|---|
| `estimate` | 四维预估，与 `budget.dims` 同单位；界面必须展示 | FR-045 |
| `quota` | 租户剩余额度快照；`unlimited` 的知情确认里要原样存这份快照 | FR-045 / V-31 |
| `index_plan` | 是否会先建档（超阈值时）；`estimated_index_wall_s` 用于等待期进度说明 | FR-069 / SC-014 |
| `degradations` | 预知降级（无视觉档案、未建档等），如实告知，不含惊喜 | FR-067 |

**错误**：400 `bad_request`；401 未登录；404 视频不可读；422 `role_unavailable` / `time_range_invalid` / `question_too_long`。

---

## 2. POST /api/investigations — 受理一次勘查

**异步受理**：返回 202 + `investigation_id`，不在请求内执行。客户端断开不终止作业（FR-053）。

**请求**

```json
{
  "video_id": "vid_...",
  "question": "有没有值得看的事",
  "question_lang": "zh",
  "role_id": "investigator",
  "time_range": {"t_start": 0, "t_end": 1200},
  "budget": {"preset": "standard"},
  "index_policy": "auto",
  "index_threshold_s": 300,
  "acknowledgement": null
}
```

| 字段 | 必填 | 校验与说明 |
|---|---|---|
| `video_id` | ✓ | 同上 |
| `question` | ✓ | 同上 |
| `role_id` | — | 角色必须六段齐备；缺段 → 422 `role_prompt_incomplete` 并指出缺哪一段（FR-004） |
| `budget` | ✓ | `{"preset": ...}`，或 `{"dims": {tokens, wall_s, cpu_s, frames}}` 显式四维（FR-044） |
| `budget.preset = "unlimited"` | — | **必须**带 `acknowledgement`，否则 422 `quota_preview_required`（见下） | 
| `index_policy` | — | 单次请求覆盖分流结果（FR-070）：`direct` 强制直接勘查，`index_first` 强制先建档 |
| `index_threshold_s` | — | 覆盖平台默认阈值（默认 300s） |
| `acknowledgement` | 条件 | `{estimate, quota, accepted_at, accepted_by}`，取自第 1 节的响应体；缺失即拒 |

**`quota_preview_required` 的两步契约（FR-045）**

```json
{
  "error": {
    "code": "quota_preview_required",
    "message_zh": "选择「不限」前必须确认本次预估消耗与剩余额度",
    "message_en": "Confirm the estimate and remaining quota before choosing unlimited",
    "request_id": "req_...",
    "details": {
      "preview_url": "/api/investigations/estimate",
      "estimate": {"tokens": 210000, "wall_s": 300, "cpu_s": 120, "frames": 400},
      "quota": {"remaining_tokens": 900000, "remaining_wall_s": 3600}
    }
  }
}
```

`details` 里直接带预估与额度，是为了让客户端**不必**先猜一次再重试：拿到 422 就能就地弹出确认框，确认后带 `acknowledgement` 重提。

**响应 202**

```json
{
  "investigation_id": "inv_...",
  "job_id": "run_...",
  "status": "created",
  "role": {"role_id": "investigator", "prompt_ref": {"name": "investigator", "version": "1.0"}},
  "budget": {"preset": "standard", "dims": {"tokens": {"total": 200000, "used": 0}, "wall_s": {"total": 300, "used": 0}, "cpu_s": {"total": 120, "used": 0}, "frames": {"total": 400, "used": 0}}},
  "index_plan": {"will_index_first": true, "threshold_s": 300},
  "estimated": {"tokens": 210000, "wall_s": 300, "cpu_s": 120, "frames": 400},
  "degradations": [],
  "links": {
    "self": "/api/investigations/inv_...",
    "events": "/api/investigations/inv_.../events",
    "answer": "/api/investigations/inv_.../answer",
    "trace": "/api/investigations/inv_.../trace"
  }
}
```

**错误**：400；401；403 `quota_exceeded`（租户额度不足，注明剩余）/ `capability_gap`（无视觉档案且被要求只看画面）；404；409 `idempotency_conflict`；422 `role_prompt_incomplete` / `quota_preview_required` / `budget_invalid`；429 超提交速率。

> 同一 `Idempotency-Key` 重复提交只产生一份结论（FR-056）：第二次返回**同一** `investigation_id` 与 `202`，`status` 为当前真实状态（可能是 `running` 甚至 `answered`）。

---

## 3. GET /api/investigations/{id} — 状态快照（轮询）

返回**投影后的状态视图**（不是完整 state）。完整 state 在 trace 与快照表里，见第 6 节。

**查询参数**：`view=overview|full`（默认 `overview`；`full` 仅限同租户管理员与调试），`?lang=zh|en`。

**响应 200**

```json
{
  "investigation_id": "inv_...",
  "status": "running",
  "state_version": 7,
  "role": {"role_id": "investigator", "name_zh": "勘查员", "name_en": "Investigator", "prompt_version": "1.0"},
  "question": {"text": "有没有值得看的事", "lang": "zh", "sub_questions": [{"sub_question_id": "Q1a", "question_zh": "是否发生接触", "question_en": "Was there contact", "status": "open"}]},
  "coverage": {
    "duration_s": 1200.0,
    "accounted_s": 1200.0,
    "counts": {"inspected": 1, "indexed": 2, "unknown": 0, "failed": 0},
    "seconds": {"inspected": 6.0, "indexed": 1194.0, "unknown": 0.0, "failed": 0.0}
  },
  "budget": {"preset": "standard", "used_ratio": 0.12, "used": {"tokens": 9000, "wall_s": 42, "cpu_s": 3, "frames": 49}, "extension_locked": false},
  "findings": [{"claim_id": "fnd_1", "statement_zh": "12:41.6 一人倒地", "statement_en": "One person fell at 12:41.6", "status": "suspected", "t_start": 761.0, "t_end": 767.0}],
  "projection": {"declared": true, "est_tokens": 3800, "dropped": {"findings": 0, "observations": 0, "visited": 0, "falsified": 0, "steps": 2}},
  "progress": {"step": 8, "op": "focus", "last_event_seq": 12},
  "links": {"events": "...", "answer": "...", "trace": "..."}
}
```

| 关键点 | 说明 | 依据 |
|---|---|---|
| `coverage` 用**摘要 + 平账数** | 界面据此显示「已看 6s / 仅索引 1194s / 未看 0s / 失败 0s」；`accounted_s` 必须等于 `duration_s` | FR-038 / I1 |
| `projection.declared` | 出现即为投影视图，界面与答案都必须这么写 | FR-015 |
| `findings[].status` | 三态之一；`suspected` 不得显示成「已确认」 | FR-029 |
| `progress` | 供轮询客户端跳过「猜现在跑到哪」 | FR-054 |

**错误**：401；404（同形）；410 `archived`（超出保留期，已归档）。

---

## 4. GET /api/investigations/{id}/events — 订阅进度

两种返回，由 `Accept` 决定（§0.2）。

**SSE 模式**：`Accept: text/event-stream`

```text
event: progress
id: 12
data: {"investigation_id":"inv_...","seq":12,"step":8,"op":"focus","budget_used":{"tokens":9000,"wall_s":42,"cpu_s":3,"frames":49},"coverage_delta":{"inspected":[{"t_start":761,"t_end":767,"precision":"fine"}],"indexed":[],"failed":[]},"ts":"2026-11-09T00:00:00Z","phase":"execute"}

event: status
id: 13
data: {"investigation_id":"inv_...","seq":13,"step":9,"op":null,"status":"awaiting_extension","budget_used":{...},"coverage_delta":{"inspected":[],"indexed":[],"failed":[]},"ts":"...","note_zh":"预算用到 80%，模型申请再看两个窗口","note_en":"Budget at 80%; the model asks for two more windows"}
```

- 每帧 `data` 必须能通过 [progress-event.schema.json](specs/032-analyst-agent-core/contracts/progress-event.schema.json) 校验（FR-054）。
- 支持 `Last-Event-ID` / `?after_seq=` 断线重放；重放按 `seq` 去重（客户端断开不终止作业，FR-053）。
- 终态帧之后服务端关闭流：`status` ∈ `answered` / `failed` / `terminated` / `cancelled`。
- `status=awaiting_extension` 时必须给出可操作的扩张说明（见第 7 节），否则客户端无法推进。

**JSON 模式**（默认）：`{"items": [...], "terminal": false, "next_cursor": 13}`，元素同 SSE 的 `data`。没有持久事件时返回 `{"items": [], "terminal": true}`，**不得**挂起。

**错误**：401；404；422 `sse_not_supported_on_proxy`。

---

## 5. GET /api/investigations/{id}/answer — 取答案

响应体必须能通过 [answer.schema.json](specs/032-analyst-agent-core/contracts/answer.schema.json) 校验。

**查询参数**：`version`（默认最新，只增不改，可回看旧版）、`?lang=`。

**响应 200（节选）**

```json
{
  "investigation_id": "inv_...",
  "answer_version": 2,
  "role_id": "investigator",
  "prompt_version": "1.0",
  "claims": [
    {
      "claim_id": "fnd_1",
      "kind": "conclusion",
      "statement_zh": "12:41.6 一人倒地，伴随一辆车经过；1.75s 内接触点为零像素间隙。",
      "statement_en": "One person fell at 12:41.6 as a vehicle passed; zero-pixel contact gap within 1.75 s.",
      "t_start": 761.0, "t_end": 767.0,
      "status": "confirmed",
      "evidence": [{"t_start": 761.0, "t_end": 767.0, "observation_id": "obs_O4", "source": {"kind": "vision", "ref": "call_11"}, "frame_range": {"start": 19025, "end": 19175}, "time_base_version": "tb_1"}],
      "review": {"verdict": "supported", "attempts": 2, "reviewer_role_id": "verifier", "prompt_version": "1.0", "quote": {"text": "右前方一人膝关节着地", "lang": "zh"}, "at": "2026-11-09T00:03:10Z", "evidence_ids": ["obs_O1", "obs_O4"]},
      "promotable": true
    },
    {
      "claim_id": "fnd_2",
      "kind": "unobserved_candidate",
      "statement_zh": "03:10 的候选只读过分段索引，未看画面。",
      "statement_en": "The 03:10 candidate was only read from the segment index; never watched.",
      "t_start": 190.0, "t_end": 200.0,
      "status": "unreviewed",
      "evidence": [{"t_start": 190.0, "t_end": 200.0, "observation_id": "obs_O0", "source": {"kind": "retrieval", "ref": "seg_41"}, "frame_range": {"start": 4750, "end": 4760}}]
    }
  ],
  "gaps": [
    {"kind": "unknown", "t_start": 0.0, "t_end": 190.0},
    {"kind": "unknown", "t_start": 200.0, "t_end": 761.0},
    {"kind": "unknown", "t_start": 767.0, "t_end": 1075.0},
    {"kind": "failed", "t_start": 1075.0, "t_end": 1080.0, "reason_code": "timeout", "reason_zh": "网关超时，该段结论不成立", "reason_en": "Gateway timeout; no conclusion for this span"},
    {"kind": "unknown", "t_start": 1080.0, "t_end": 1200.0}
  ],
  "gaps_total_s": 1184.0,
  "corrections": [{"correction_id": "cor_1", "at": "2026-11-09T00:02:40Z", "from_claim_ids": ["fnd_0"], "to_claim_id": "fnd_1", "reason_zh": "测量口径无效，视觉两轮一致，改判为疑似接触", "reason_en": "Measurement was invalid and two visual passes agreed; reclassified as suspected contact", "basis_evidence": [{"t_start": 759.0, "t_end": 764.0, "observation_id": "obs_O2", "source": {"kind": "measure", "ref": "meas_4"}, "frame_range": {"start": 18975, "end": 19100}}]}],
  "coverage": {
    "duration_s": 1200.0,
    "accounted_s": 1200.0,
    "inspected": [{"t_start": 761.0, "t_end": 767.0, "precision": "fine", "fps": 12}],
    "indexed": [{"t_start": 190.0, "t_end": 200.0, "source": "segments"}],
    "unknown": [{"t_start": 0.0, "t_end": 190.0}, {"t_start": 200.0, "t_end": 761.0}, {"t_start": 767.0, "t_end": 1075.0}, {"t_start": 1080.0, "t_end": 1200.0}],
    "failed": [{"t_start": 1075.0, "t_end": 1080.0, "reason_code": "timeout"}]
  },
  "limitations_zh": ["03:10 的候选只读过分段索引，未看画面。", "17:55–18:00 取证失败（网关超时），该段结论不成立。", "12:41–12:47 之外的时段未细看。"],
  "limitations_en": ["The 03:10 candidate was read from the segment index only; never watched.", "17:55–18:00 failed (gateway timeout); no conclusion for this span.", "Spans outside 12:41–12:47 were not inspected closely."],
  "budget_summary": {"preset": "standard", "used": {"tokens": 62000, "wall_s": 210, "cpu_s": 44, "frames": 178}, "ratio": 0.71, "expansions": [{"expansion_id": "exp_1", "why_zh": "因果不明，需要两个窗口", "why_en": "Cause unclear; two more windows needed", "delta": {"tokens": 40000, "wall_s": 60, "cpu_s": 0, "frames": 120}, "approval_source": "user", "status": "approved", "at": "2026-11-09T00:02:00Z"}], "stopped_by_budget": false},
  "degradations": [],
  "convert_card": {"card_id": "card_1", "suggested_pack": "traffic", "estimated_wall_s": 420.0, "estimated_cost": {"tokens": 120000, "wall_s": 420, "cpu_s": 90, "frames": 400}, "requires_confirmation": true, "reason_zh": "结论为已确认，可转正式分析。", "reason_en": "Confirmed finding; can be escalated to formal analysis."}
}
```

| 界面必须呈现 | 依据 |
|---|---|
| 每条结论的**时间点 + 证据指针**（可点开看帧） | FR-041 / SC-001 |
| `gaps[]` 逐段列出（未看 / 取证失败分开） | FR-039 |
| `corrections[]` 逐条列出（改判了什么、凭什么） | FR-054 / US1 验收 4 |
| `budget_summary.expansions[]` 的理由与批准来源 | FR-047 / SC-008 |
| `limitations_*`（含「因预算收尾」「未建档」） | FR-048 / FR-067 / SC-015 |
| `convert_card`（若存在） | FR-071 |

**错误**：404（同形）/ 409 `answer_not_ready`（作业未到 `answered`，`details` 给当前状态与 `events` 链接）。

---

## 6. GET /api/investigations/{id}/trace — 可回放轨迹

**查询参数**：`?from_step=&limit=（默认 200，上限 1000）`、`?state_version=`（取某版本的 state 快照）、`?format=json|jsonl`。

**响应 200**

```json
{
  "investigation_id": "inv_...",
  "role": {"role_id": "investigator", "prompt_version": "1.0"},
  "state_version": 7,
  "steps": [
    {"step_seq": 5, "phase": "decide", "at": "...", "op": "focus", "decision": "accepted", "why": {"text": "第一个候选只有一句字幕，需要画面", "lang": "zh"}, "cost": {"tokens": 0, "wall_ms": 380, "cpu_s": 0, "frames": 0}, "budget_after": {"tokens": 60000, "wall_s": 270, "cpu_s": 120, "frames": 400}, "coverage_after": {"duration_s": 1200.0, "accounted_s": 1200.0}},
    {"step_seq": 6, "phase": "execute", "at": "...", "op": "focus", "observation_id": "obs_O1", "decision": "accepted", "cost": {"tokens": 9000, "wall_ms": 4200, "cpu_s": 0, "frames": 49}, "budget_after": {"tokens": 51000, "wall_s": 240, "cpu_s": 120, "frames": 351}, "coverage_after": {"duration_s": 1200.0, "accounted_s": 1200.0}, "invariant_check": {"ok": true, "violations": []}},
    {"step_seq": 7, "phase": "decide", "at": "...", "op": "measure", "decision": "rejected", "rejection_code": "already_looked", "cost": {"tokens": 0, "wall_ms": 0, "cpu_s": 0, "frames": 0}, "budget_after": {"tokens": 51000, "wall_s": 240, "cpu_s": 120, "frames": 351}, "coverage_after": {"duration_s": 1200.0, "accounted_s": 1200.0}}
  ],
  "invariants": {"I1": true, "I2": true, "I3": true, "I4": true, "I5": true, "I6": true},
  "coverage_ledger": [{"t_start": 0.0, "t_end": 761.0, "partition": "indexed"}, {"t_start": 761.0, "t_end": 767.0, "partition": "inspected", "precision": "fine"}]
}
```

| 关键点 | 说明 | 依据 |
|---|---|---|
| 每步都有 `cost` 与 `budget_after` | 运营能逐笔对账 | FR-063 / US4 |
| `decision=rejected` 带原因码 | 「第 5 步被拒：同区间已看过」在轨迹里可见 | FR-013 / SC-004 |
| `coverage_ledger` | 四分区摊平成的**单一有序账本**，可直接验证 I1（连续覆盖、无重叠） | data-model §3.6 |
| `invariants` | 六条不变量的最终结果；任一为 false 时 `status` 必须是 `terminated` | FR-061 / SC-010 / SC-016 |
| `format=jsonl` | 一键导出给回归与评测（字段索取路径稳定） | FR-072 |

**错误**：401；404；422 `snapshot_not_found`（`state_version` 不在保留窗口内）。

---

## 7. POST /api/investigations/{id}/extension — 批准 / 拒绝预算扩张

预算到阈值时模型必须在「收尾」与「申请扩张」之间显式选择（FR-046），扩张必须带理由与增量，且**在界面可见**（FR-047）。用户可拒绝（RUNTIME-MODEL §8）。

**请求**

```json
{"expansion_id": "exp_1", "approve": true, "expected_why_zh": "因果不明，需要两个窗口"}
```

| 字段 | 必填 | 说明 |
|---|---|---|
| `expansion_id` | ✓ | 来自 `status=awaiting_extension` 的进度事件或状态快照 |
| `approve` | ✓ | `true` 批准 / `false` 拒绝 |
| `expected_why_zh` | — | 可选乐观锁：与申请原文不一致则 409 `expansion_mismatch`，防止界面过期误批 |

**响应 200**

```json
{"investigation_id": "inv_...", "status": "running", "expansion": {"expansion_id": "exp_1", "status": "approved", "approval_source": "user", "delta": {"tokens": 40000, "wall_s": 60, "cpu_s": 0, "frames": 120}}, "budget": {"dims": {"tokens": {"total": 240000, "used": 62000}, "...": {}}}}
```

拒绝时 `status` 仍为 `running` 但 **`extension_locked=true`**，此后模型只允许 `answer(decision=finish)`，且答案局限章节必须写明「因预算收尾」（FR-048、T-05）。

**错误**：400 `not_awaiting_extension`；404；409 `expansion_mismatch` / `expansion_already_decided`；422 `quota_exceeded`（增量超出租户剩余额度，`details` 给剩余值，不得静默拒绝）。

---

## 8. POST /api/investigations/{id}/cancel — 取消

**请求**：`{"reason_zh": "换成更短的片段", "reason_en": "Switching to a shorter clip"}`（可选，双语成对）。

**响应 202**：`{"investigation_id": "inv_...", "status": "cancelled", "kept": {"observations": 12, "findings": 3, "coverage_accounted_s": 380.0}}`

规则：已发出的外部调用不回收（钱已花），但不再发起新调用；已完成状态与覆盖**保留**，不整份丢弃（FR-057 的语义同样适用于取消）。取消是终态，不可回到 `running`。

**错误**：404；409 `already_terminal`（`details.state` 给当前终态）。

---

## 9. POST /api/investigations/{id}/retry — 从最后一致状态续跑

用于两类场景：作业 `failed` 后继续（FR-055）；不变量违反已回滚一次仍不一致时的显式重来（FR-061，行为上等价「从上一个一致快照再试一次」）。

**请求**：`{"from_state_version": 7}`（可选；缺省取 `last_consistent_version`）

**响应 202**：`{"investigation_id": "inv_...", "status": "running", "from_state_version": 7, "resume_count": 1, "reused_results": 12}`

`reused_results` 是**已完成的同参数外部调用被复用**的条数（FR-055、SC-007 的「重复计费 0 次」的可观测证据）。

**错误**：400；404；409 `not_retryable`（`answered` / `terminated` / `cancelled` 不可续跑，`details.state` 说明原因）；429 `resume_limit_reached`（`resume_count ≥ 3`）。

---

## 10. POST /api/investigations/{id}/convert — 转正式分析（**绝不自动提交**）

FR-071 的落点：勘查**不**自动提交 P0–P6。结论为「已确认」或「疑似」时，答案里给一张 `convert_card`（建议场景包 + 预估耗时 + 预估费用）；用户显式确认后，本端点才创建正式分析任务，且**两次花费分开记账**。

**请求**

```json
{
  "card_id": "card_1",
  "confirm": true,
  "pack": "traffic",
  "acknowledged_estimate": {"tokens": 120000, "wall_s": 420, "cpu_s": 90, "frames": 400}
}
```

| 字段 | 必填 | 校验与说明 |
|---|---|---|
| `card_id` | ✓ | 必须来自该勘查当前 `answer_version` 的 `convert_card`；过期 409 `card_expired` |
| `confirm` | ✓ | 必须为 `true`；缺失或 `false` → 422 `explicit_confirmation_required` |
| `pack` | — | 覆盖建议场景包；必须是已安装包，否则 422 `capability_gap` |
| `acknowledged_estimate` | — | 与卡片预估不一致则 409 `estimate_changed`（费用变了要重新确认，不能拿旧价批准新单） |

**响应 202**

```json
{
  "investigation_id": "inv_...",
  "task_id": "task_...",
  "mode": "analyze",
  "pack": "traffic",
  "billing": {"investigation": {"tokens": 62000, "wall_s": 210, "cpu_s": 44, "frames": 178}, "formal_task": {"status": "pending"}},
  "links": {"task": "/api/media/task_...", "investigation": "/api/investigations/inv_..."}
}
```

| 规则 | 说明 | 依据 |
|---|---|---|
| 不带 `confirm=true` 一律 422 | 包括前端误触、批处理脚本、SDK 默认值 | FR-071 |
| 无 `convert_card` 的答案不得转接 | `unreviewed` / `unobserved_candidate` 类结论不构成转接理由；422 `no_convert_card` | FR-071 |
| 费用分账 | `billing` 同时给勘查已用与正式任务待计，两条链各自可查 | FR-071 |
| 幂等 | 支持 `Idempotency-Key`；同键同体返回同一 `task_id` | FR-056 同款 |

**错误**：400；401；404；409 `card_expired` / `estimate_changed`；422 `explicit_confirmation_required` / `no_convert_card` / `capability_gap`；403 `quota_exceeded`。

---

## 11. PATCH /api/investigations/{id} — 运行期可改的两项

只允许白名单字段，其余 422 `field_not_patchable`。这是 FR-070「建档等待期间可中途改为直接勘查」的唯一入口。

**请求**

```json
{"index_policy": "direct"}
```

| 字段 | 允许值 | 生效条件 |
|---|---|---|
| `index_policy` | `direct` / `index_first` | 作业处于 `created` / `running` 且仍在建档阶段；否则 409 `policy_too_late` |
| `question_lang` | `zh` / `en` | 仅影响后续文案语言，不重跑 |

**响应 200**：返回第 3 节的状态快照，并附 `{"applied": ["index_policy"], "index_plan": {"will_index_first": false}}`。

**错误**：401；404；409 `policy_too_late`；422 `field_not_patchable`。

---

## 12. 错误码总表

| HTTP | code | 触发 | 依据 |
|---|---|---|---|
| 400 | `bad_request` | 参数形状错误 | — |
| 401 | `unauthenticated` | 未登录 / 会话过期 | 003 |
| 403 | `quota_exceeded` | 租户额度不足（`details.remaining`） | FR-045/048 |
| 403 | `capability_gap` | 缺视觉档案 / 缺包且无法降级（`details.alternatives`） | FR-067 / 011 门禁 |
| 404 | `not_found` | 不存在、跨租户、跨用户（**同形**） | 003 |
| 409 | `idempotency_conflict` | 同键异体 | FR-056 |
| 409 | `answer_not_ready` | 作业未到 `answered` | FR-054 |
| 409 | `not_retryable` / `resume_limit_reached` | 终态或续跑超限 | FR-055 |
| 409 | `card_expired` / `estimate_changed` / `expansion_mismatch` | 卡片或扩张申请已变 | FR-071/047 |
| 409 | `already_terminal` / `policy_too_late` | 状态不允许 | FR-053/070 |
| 410 | `archived` | 超出保留期 | — |
| 422 | `role_prompt_incomplete` | 角色缺段（`details.missing_sections`） | FR-004 |
| 422 | `role_unavailable` | 角色未实现却出现在可选列表 | FR-003 |
| 422 | `quota_preview_required` | 选「不限」前未确认预估 | FR-045 |
| 422 | `explicit_confirmation_required` | 转正式分析未显式确认 | FR-071 |
| 422 | `no_convert_card` | 该答案没有转接卡片 | FR-071 |
| 429 | `rate_limited` | 超提交速率 | 003 |

---

## 13. 本规格**不**新增的端点（显式声明）

| 不新增 | 原因 |
|---|---|
| 任何建库 / 分镜 / 字幕 / ASR 端点 | 离线证据基座出范围（spec「范围与边界」）；目录缺失按 FR-017 降级 |
| 任何事件写入端点 | 事件只能由结论晋升产生，不对模型与客户端开放写入口（FR-030） |
| 报告渲染 / 版式端点 | 单独立项（033）；本规格只保证 `answer` 的可报告字段（FR-072） |
| P0–P6 管线端点改造 | 既有路径必须可独立调用且语义不变（FR-065/066/068） |
