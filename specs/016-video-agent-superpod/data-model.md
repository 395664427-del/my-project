# Data Model: 视频/大图并行分析（Video Agent Superpod）

**Date**: 2026-10-29 | **Spec**: [spec.md](./spec.md) | **Plan**: [plan.md](./plan.md)

## 0. 事实源与存储分层

| 层 | 内容 | 位置 | 是否事实源 |
|---|---|---|---|
| 运行产物 | 计划、任务、事件、结果、覆盖、成本、汇总、裁片/tile | `var/runs/<task_id>/superpod/` | **是** |
| 关系库 | 运行索引、worker 注册、基线对比 | V16（3 张表） | 否（索引，可重建） |
| 对象存储 | 裁片、tile 图、报告 | 既有 `storage/` + 受权读取 | 否（引用产物） |

引擎子进程拿不到 DB/对象存储凭证（`_ENV_PASSTHROUGH`），因此**运行时只写产物**；平台在任务
收尾时解析 `summary.json` 回填索引。索引与产物不一致时以产物为准，API 返回 `index_stale=true`。

## 1. 实体总览

```text
SuperpodRun 1 ── N AnalysisTask ── N WorkerResult ── N CostEntry
     │                │                   │
     │                └── 0..1 ConflictRecord
     ├── 1 CoverageLedger ── N CoverageEntry ── 0..1 NegativeFindingRef
     ├── 0..1 SuperpodPlan（plan_hash 固化）
     ├── 0..N TileSpec（仅 satellite）
     └── 0..1 BaselineComparison
```

## 2. SuperpodRun

一次并行分析运行。

| 字段 | 类型 | 必填 | 说明 / 校验 |
|---|---|---|---|
| `run_id` | str | ✓ | `spr_` 前缀；全局唯一 |
| `tenant_id` / `user_id` | str | ✓ | 所有查询必须同时带两者（内容） |
| `task_id` | str | — | 平台任务 ID；CLI 直跑时为空 |
| `media_kind` | enum | ✓ | `video` / `image` |
| `media_id` | str | ✓ | 当前用户可读的媒体 ID；无权限与不存在同形 404 |
| `media_path_digest` | str | — | 内容摘要；本地路径本身不入库 |
| `mode` | enum | ✓ | `scan`（粗扫）/ `focus`（细看）/ `satellite` |
| `question` | str | ✓ | 用户原话（长度上限 2,000） |
| `plan_hash` | str | ✓ | 计划内容哈希（不含布局/时间戳） |
| `granularity` | enum | ✓ | `segment` / `3s` / `1s` / `frame`；`frame` 必须带 `frame_justification` |
| `budget` | object | ✓ | `max_calls` / `max_input_tokens` / `max_usd` / `deadline_s` |
| `status` | enum | ✓ | 见 §7.1 |
| `started_at` / `finished_at` | iso8601 | — | 未结束为 null |
| `cost_total` / `cost_status` | number/null / enum | ✓ | `exact` / `estimated` / `unavailable` |
| `coverage_summary` | object | ✓ | 逐 scope_kind 的百分比 + 关键缺口（不得只有总百分比） |
| `degradations` | array | ✓ | `{code, detail_zh, detail_en, at}`；空数组表示无降级 |
| `versions` | object | ✓ | `{workers, models, prompts, seed}`；可复现所需版本三元组（FR-013/FR-059） |
| `pack` | object | ✓ | `{id, version}`；领域词汇/阈值的来源场景包（FR-063） |
| `index_reuse` | enum | ✓ | `reuse` / `partial` / `off`；`off` 必须带 `index_reuse_reason`（FR-064） |
| `estimated` / `actual` | object | ✓ / — | 受理预估与收尾实测并列，不用实测覆盖预估（FR-032） |
| `first_evidence_at` | iso8601 | — | 首条可行动证据时间（SC-021） |
| `error` | object | — | `{code, message_zh, message_en}`；无错误为 null |
| `index_stale` | bool | — | 仅 API 响应；产物与索引不一致时为 true |

**校验**：`finished_at ≥ started_at`；`status ∈ {succeeded, partial, failed, cancelled}` 时
`finished_at` 必填；`succeeded` 要求 `degradations=[]` 且无 `failed`/`skipped` 节点。

## 3. SuperpodPlan（不可变）

| 字段 | 类型 | 说明 |
|---|---|---|
| `plan_id` / `plan_hash` | str | hash 覆盖节点、范围、预算、worker 版本；不覆盖时间戳/UI 布局 |
| `question_contract` | object | `scope{t0,t1}`, `question_type`, `negation_eligible`, `required_coverage` |
| `nodes` | array | 见 §4；拓扑有序 |
| `pools` | object | `perception_workers`, `vision_workers`, `queue_limit` |
| `index_reuse` | enum | `reuse` / `partial` / `off`（FR-064） |
| `estimated` | object | `calls`, `input_tokens`, `usd`, `wall_s`, `coverage_pct` |
| `created_at` | iso8601 | 计划生成时间（不入 hash） |

**校验**：`nodes` 必须包含且仅包含一个 `L0.scan` 根节点，且它是所有 L1 节点的祖先
（FR-061 的结构化保证）。缺 `frame_justification` 时 `granularity=frame` 非法（FR-065）。

## 4. AnalysisTask（任务图节点）

| 字段 | 类型 | 说明 / 校验 |
|---|---|---|
| `node_id` | str | 运行内唯一；`<kind>:<scope_id>` |
| `parent_id` | str/null | 根为 null |
| `kind` | enum | 见下表 |
| `scope_kind` | enum | `video` / `segment` / `window` / `frame` / `tile` |
| `scope` | object | 时间 `{t0,t1}` 或空间 `{tile_id,x,y,w,h}`；二者按 kind 二选一 |
| `camera_id` / `tile_id` | str/null | 逐机位/逐 tile 覆盖的前提 |
| `state` | enum | 见 §7.2 |
| `attempts` | int | ≥0；重试上限 2 |
| `worker_id` / `worker_version` | str | 实际执行的 worker |
| `deadline_at` | iso8601 | 单节点 deadline |
| `budget` | object | 节点级上限（调用/帧/token） |
| `input_digest` | str | 输入内容哈希（缓存/去重/回放） |
| `output_ref` | str | 指向 `results.jsonl` 的记录 ID |
| `cost` | object | 见 §6；未执行则为 null |
| `error` | object | `{code, detail_zh, detail_en}` |
| `started_at` / `finished_at` | iso8601 | 实测；未结束为 null |

**节点类型与必填约束**：

| kind | 必填 | 禁止 |
|---|---|---|
| `L0.scan` | 全片范围、`frames_seen` 统计 | 调用任何模型 |
| `index_reuse` | `source_index_version` | 重解码（除声明理由） |
| `L1.segment` | 片段范围、`fps ≤2`、`frames ≤30`/次 | 帧级 fan-out |
| `L2.window` | 窗口 3–5s、`frames_per_call 8–16` | 无子问题的"描述一下" |
| `L3.frame_verify` | `sub_question` + `roi` + `trigger` | 缺任一字段即校验失败 |
| `measure` | `method` + 输入证据 ID | 输出自由文本 |
| `tile.scan` / `tile.detect` | `tile_id` + 父图原点 | 丢失全局坐标 |
| `merge` | 输入节点列表 | 直接改写上游结果 |

## 5. WorkerRegistration / WorkerResult

### 5.1 WorkerRegistration

| 字段 | 类型 | 说明 |
|---|---|---|
| `worker_id` | str | 稳定 ID，如 `perception.segment_scan` |
| `version` | str | 语义版本；变更即新版本 |
| `kind` | enum | `perception` / `vision` / `measure` / `merge` / `index` |
| `deterministic` | bool | true 才允许缓存命中不出现在新证据里 |
| `inputs` / `outputs` | array | 类型名（typed ports） |
| `cost_tier` | enum | `free` / `cheap` / `standard` / `expensive` |
| `latency_p50_ms` / `latency_p95_ms` | int | 来自最近 N 次实测；缺失为 null |
| `health` | enum | `ok` / `degraded` / `unavailable` |
| `enabled` | bool | 弃用即 false（FR-019） |

### 5.2 WorkerResult

| 字段 | 类型 | 说明 / 校验 |
|---|---|---|
| `result_id` | str | 内容寻址可选；运行内唯一 |
| `node_id` / `worker_id` / `worker_version` | str | 必填 |
| `status` | enum | `ok` / `unavailable` / `not_found` / `parse_error` / `timeout` / `budget_exceeded` / `cancelled` / `rate_limited` |
| `scope` | object | 本结果**实际覆盖**的范围（不得写父/邻居范围） |
| `entities` | array | `{track_id, class, bbox, first_seen, last_seen}`；禁止裸指代 |
| `measurement` | object/null | `{name, value, unit, method, uncertainty}` |
| `model_quotes` | array | 模型型 worker **必填非空**（宪法 I / FR-066）：`{text, lang, model, version}` |
| `confidence` | object | `{value 0–1, basis, calibrated: bool}`；未校准不得显示为概率 |
| `claims` | array | 可选；终端 Claim 的 `status` 见 §7.3 |
| `cache` | object | `{hit: bool, key, source_run_id}`；命中必须可审计（SC-020） |
| `cost` | object | 见 §6 |
| `started_at` / `finished_at` | iso8601 | 实测起止；用于首证据时间与尾延迟（FR-016/FR-037） |
| `deterministic` | bool | 来自注册表；确定性 worker 的缓存命中不得计为新证据（FR-013） |
| `prompt_version` | str/null | 模型型 worker 必填（FR-013/FR-059） |
| `source_frames` | array | 实际读取的帧时刻（秒）；不得把计划帧数当实测（FR-016） |
| `notes_zh` / `notes_en` | str | 缺口/局限的双语说明 |

**校验**：`status=ok` 且 `worker.kind=vision` 时 `model_quotes` 非空且 `prompt_version` 非空；
`status≠ok` 时 `claims` 必须为空且 `scope` 仍需填写（用于覆盖/缺口）；`started_at`/`finished_at`/
`deterministic` 恒为必填；`not_found` 必须同时给出覆盖达到 `index_only` 的证明，否则降级为 `unavailable`。

## 6. CostEntry / CostLedger

| 字段 | 类型 | 说明 |
|---|---|---|
| `entry_id` / `run_id` / `node_id` / `worker_id` | str | 必填 |
| `kind` | enum | `model` / `perception` / `retrieval` / `memory` |
| `calls` | int | 调用次数（感知按推理次数） |
| `input_tokens` / `output_tokens` | int/null | 未知为 null |
| `frames` | int/null | 视觉帧数 |
| `duration_ms` | int | 墙钟 |
| `amount` / `currency` | number/null / str | 未知为 null（**不得写 0**） |
| `amount_status` | enum | `exact` / `estimated` / `unavailable` |
| `at` | iso8601 | 发生时间 |

**不变量**：`ledger.total == Σ entry.amount`（`null` 不参与求和但计入 `unavailable_count`）；
收尾不等即运行 `failed`（内部一致性）。`amount_status=unavailable` 由 `cost_status` 与
`unavailable_count` 一等公民字段声明——**不**塞进 `degradations`：价格表缺失是成本口径的
已知局限，不是分析路径失败；否则任何未配置价目表的运行都只能是 `partial`，会让
`succeeded` 永远不可达。运行内真正的操作失败（限流/超时/解析失败）才进 `degradations`。

**检测器域不匹配**（`detector_unverified`）是质量降级而非成本口径：批量检测器不是卫星/俯视模型时，
“0 命中”不能作为无目标结论；运行时把该配置标为 `partial` 并写入双语降级原因，同时把
`versions.models.detector` 记入产物。它不改变成本账本。

## 7. 状态机

### 7.1 运行

```text
queued → planning → running → merging → succeeded
                    │           ├──────→ partial
                    ├──────────→ failed
                    └──────────→ cancelled
```

- `partial`：至少一个节点 `failed/skipped`，但有可用 Claim 或覆盖声明。
- `failed`：无可用结果，或成本/覆盖内部不一致。
- `cancelled`：用户取消；在飞结果保留，未派发节点标 `cancelled`。
- **禁止**：`succeeded` 且有未完成节点（SC-007）。

### 7.2 任务节点

```text
pending → ready → running → done
                    ├──────→ failed（重试耗尽）
                    ├──────→ skipped（预算/上游失败/unavailable/cancelled）
                    └──────→ cancelled
```

`skipped` 必须带 `reason ∈ {budget_exceeded, upstream_failed, unavailable, cancelled_by_user}`；
`skipped` 的范围在覆盖账本里必须落到 `index_only` 或 `unscanned`，不得当作 `fine`。

### 7.3 Claim 状态（与 012 对齐）

`unverified` / `suspected` / `confirmed` / `refuted`。

- `confirmed`：`level=fine` 覆盖 + （测量 或 ≥2 条独立证据）+ `model_quotes` 非空。
- `refuted`：必须有负发现，且 `negation_eligible=true`。
- 冲突未消解：保留两条 Claim，状态最高 `suspected`，并写 `ConflictRecord`。

## 8. 覆盖账本

| 字段 | 类型 | 说明 |
|---|---|---|
| `scope_kind` | enum | `video` / `segment` / `window` / `frame` / `tile` |
| `scope_id` | str | 与节点 scope 对应 |
| `t0` / `t1` | number/null | 时间范围（tile 为 null） |
| `tile_id` | str/null | 空间范围 |
| `camera_id` | str | 默认 `"default"`；逐机位必须分开 |
| `level` | enum | `fine` / `index_only` / `unscanned` |
| `frames_seen` / `frames_dedup` | int | 真值，不得填配置目标值 |
| `max_gap_s` | number | 最大采样间隔（实测） |
| `negative_finding_id` | str/null | 否定结论的负发现引用 |
| `sources` | array | 贡献该条目的 result_id |

**合并规则**（与 012 `coverage_v2` 一致）：时间取并集；`level` 取最弱；`camera_id` 不跨机位合并。
逐机位覆盖必须能在 `coverage.json` 独立读出。

**否定字段**（与 012 `coverage-report-v2` 同名同义）：`evidence_status`（槽位是否充分）、
`negation_eligible`、`negation_reason`（枚举与 012 一致，另加 `no_negative_finding`）、
`negative_findings`。`negation_eligible=true` 当且仅当 `negation_reason=eligible` 且至少一条负发现；
`false` 时负发现必须为空（不允许"声称不可否定却挂着负发现"）。

## 9. TileSpec（satellite）

| 字段 | 类型 | 校验 |
|---|---|---|
| `tile_id` | str | 运行内唯一 |
| `x` / `y` / `w` / `h` | int | 在父图边界内；`w,h ≤1024` |
| `overlap_px` | int | 默认 `round(0.2 × min(w,h))` |
| `parent_width` / `parent_height` | int | 必填 |
| `affine` | array[6]/null | `[a,b,c,d,e,f]`；缺失则 `geo` 必须为 null |
| `crs` | str/null | EPSG 等；缺失则 `geo` 必须为 null |
| `state` | enum | `pending` / `done` / `failed` / `skipped` |

**校验**：`geo = affine.apply(pixel)`；`affine` 或 `crs` 任一缺失时 `geo` 必须为 null（FR-067）。
跨 tile 合并后目标坐标以父图像素为基准，误差目标 ≤1 tile px。

## 10. ConflictRecord / BaselineComparison

**ConflictRecord**：`conflict_id`, `run_id`, `a_result_id`, `b_result_id`, `axis`
（`time`/`entity`/`verdict`/`measurement`）, `resolution ∈ {unresolved, measurement_wins,
human_review, dropped}`, `review_status`, `notes_zh/en`。
合并平均或静默择一视为违规（FR-022）。

**BaselineComparison**：`comparison_id`, `run_id`, `baseline_kind ∈ {serial_012, single_pass_12f,
serial_no_index}`, `metrics{recall_at_k, time_error_s, acceptable_rate, coverage_honesty,
dup_rate, conflict_rate, p50_s, p95_s, first_evidence_s, cost_usd}`, `created_at`。
缺同预算基线时该实体不存在，API 返回 404 + 具体缺口（SC-011）。

## 11. 关系库 V16

```sql
-- 运行索引（事实源的投影）
CREATE TABLE superpod_runs (
  run_id            TEXT PRIMARY KEY,
  tenant_id         TEXT NOT NULL,
  user_id           TEXT NOT NULL,
  task_id           TEXT,
  media_kind        TEXT NOT NULL,
  media_id          TEXT NOT NULL,
  mode              TEXT NOT NULL,
  status            TEXT NOT NULL,
  plan_hash         TEXT NOT NULL,
  budget_json       TEXT NOT NULL,
  started_at        TEXT,
  finished_at       TEXT,
  cost_total        REAL,
  cost_status       TEXT NOT NULL,
  coverage_json     TEXT NOT NULL,
  degradations_json TEXT NOT NULL,
  first_evidence_at TEXT,
  error_json        TEXT,
  created_at        TEXT NOT NULL
);
CREATE INDEX ix_superpod_runs_owner ON superpod_runs(tenant_id, user_id, created_at DESC);

CREATE TABLE superpod_workers (
  worker_id     TEXT NOT NULL,
  version       TEXT NOT NULL,
  kind          TEXT NOT NULL,
  deterministic INTEGER NOT NULL,
  cost_tier     TEXT NOT NULL,
  p50_ms        INTEGER,
  p95_ms        INTEGER,
  health        TEXT NOT NULL,
  enabled       INTEGER NOT NULL,
  updated_at    TEXT NOT NULL,
  PRIMARY KEY (worker_id, version)
);

CREATE TABLE superpod_baselines (
  comparison_id TEXT PRIMARY KEY,
  run_id        TEXT NOT NULL,
  baseline_kind TEXT NOT NULL,
  metrics_json  TEXT NOT NULL,
  created_at    TEXT NOT NULL
);
CREATE INDEX ix_superpod_baselines_run ON superpod_baselines(run_id);
```

## 11a. 关系库 V17（平台图像入口）

平台把视频与栅格都登记为"一份媒体"，但用 `media_kind` 区分，避免影像混进视频选择器：

```sql
ALTER TABLE videos ADD COLUMN media_kind TEXT NOT NULL DEFAULT 'video';
ALTER TABLE videos ADD COLUMN media_meta_json TEXT NOT NULL DEFAULT '{}';
CREATE INDEX ix_videos_kind ON videos(tenant_id, user_id, media_kind, created_at DESC);
```

`media_meta_json` 只保存可公开字段：`width` / `height` / `bands` / `mode` /
`affine` / `crs` / `megapixels` / `geo_reference`。不保存本地绝对路径、对象存储签名或凭证。
`GET /api/videos` 默认只列 `media_kind=video`；图像通过 `GET /api/videos?media_kind=image`
或 `POST /api/superpod/images` 返回。

**迁移纪律**：V16 只增表；V17 只给 `videos` 加列与索引，不改既有列语义；
回滚 = `PANOPTES_SUPERPOD=0` + 保留表/列（图像数据不参与视频链路）。
PostgreSQL 与 SQLite 同一份语句（与既有迁移一致，不写方言专属类型）。

## 12. 与既有实体的映射

| 本规格 | 既有实体 | 关系 |
|---|---|---|
| WorkerResult.claims | `evidence.Claim` | 同一模型；016 只补 `node_id`/`worker_id` 溯源 |
| WorkerResult.scope | `evidence.TimeRange` | 复用 |
| CoverageEntry | `contracts/coverage-report-v2.schema.json` | 复用代数，加 `camera_id`/`tile_id` |
| CostEntry | `reasoning.costs.ModelCallRecord` | 复用字段，加 `kind`/`worker_id` |
| SuperpodRun | `RunRecord`（运行记录） | 可关联（`task_id`），不互相覆盖 |
| TileSpec.geo | 无 | 新增；缺 CRS 即为 null |

## 13. 双语与脱敏

- 所有面向用户的字段（`degradations.detail`、`error.message`、`notes`、覆盖率文案、状态名）
  必须 `zh`/`en` 双份；缺一视为回归（宪法 IV / SC-015）。
- `media_path_digest` 只存摘要；不得出现本地绝对路径、永久签名 URL、密钥、完整 prompt
  （宪法 VIII；012 FR-059 同口径）。
- 帧/裁片引用必须是受权 API 地址，不是存储直链（SC-010 / 012 SC-027）。
