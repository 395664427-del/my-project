# Data Model: 评测回归体系与场景包扩展

**Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) | **Research**: [research.md](research.md)

所有模型以 pydantic 实现（`src/panoptes/eval/models.py`、`src/panoptes/scenario/schema.py`）。
文件格式以 JSON/YAML 落盘；JSON Schema 见 [contracts/](contracts/)。

---

## 1. 枚举与状态

### 1.1 EvalRunStatus

| 值 | 含义 | 是否可进入对比 |
|---|---|---|
| `running` | 已启动、未完成 | 否 |
| `complete` | 全部视频完成、指标齐全、对照有效 | 是 |
| `incomplete` | 预算耗尽 / 中断 / 部分视频失败 | 否（只能做诊断） |
| `config_failure` | 阳性对照未检出或 L0 未先行，结论不可采信 | 否 |

状态转换：

```text
running → complete
running → incomplete        （预算/中断/视频失败）
running → config_failure    （阳性对照未检出 / L0 顺序或覆盖不合规）
```

### 1.2 PackStatus

```text
draft → pilot → evaluated
draft/pilot → unevaluated（无 GT 冒烟）
unevaluated → evaluated（补齐 GT 并回归）
任意 → deprecated（只增不改名；不得删除）
```

### 1.3 EventPrimitive

`contact | fall | stationary | intrusion | direction | density | object_appearance | fire_water | occlusion_change`

### 1.4 MetricKey

```text
event_recall
false_events_per_minute
localization_hit_rate
type_accuracy
calls_per_minute
tokens_per_minute
end_to_end_latency_s
near_miss_recall              # 附加：险情检出（独立成行）
near_miss_false_per_minute    # 附加：险情假报（独立成行）
```

主表六类（成本拆 calls/tokens），险情指标作为独立行，不并入事件指标。

---

## 2. GT（真值）

### 2.1 GTEntry

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `gt_id` | string | 是 | 版本内稳定 id；不得重命名（extend, never rename） |
| `label` | `event \| near_miss` | 是 | 两级标签 |
| `event_type_id` | string | 否 | 包内事件类型 id（v3+；v2 可由 label 推导） |
| `primitive` | EventPrimitive | 否 | v3+ 推荐；用于类型分析 |
| `severity` | `high\|medium\|low` | 是 | 与包一致 |
| `t_start` | float ≥0 | 是 | 秒；解码实测帧数口径 |
| `t_end` | float > t_start | 是 | 秒 |
| `t_contact_est` | float\|null | 否（缺失=null） | 接触/险情锚点；无接触为 null |
| `note` | string | 否 | 证据、伪影警告、控制角色 |
| `revision_ref` | string | 否 | 指向 `GTVersion.revision_history` 的条目 id |

派生：`t_center = (t_start+t_end)/2`，`t_anchor = t_contact_est ?? t_center`。

### 2.2 GTVideo

| 字段 | 类型 | 说明 |
|---|---|---|
| `file` | string | 视频文件名（相对 `eval/videos/`） |
| `alias` | string | 稳定别名（报告/jilin 单列使用） |
| `frames` / `fps` / `duration_s` / `resolution` | number | 解码实测；duration = frames/fps |
| `events` | GTEntry[] | 事件级真值 |
| `near_misses` | GTEntry[] | 险情级真值 |
| `artifacts_warning` | string[] | 已知伪影 |
| `control_role` | string | 阳性/阴性对照说明 |
| `revision_history` | Revision[] | 该视频条目的修订史（如 jilin） |

### 2.3 GTVersion

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `gt_version` | string | 是 | `gt_vN`，与索引一致 |
| `supersedes` | string\|null | 是 | 上一版本；gt_v2 为 null |
| `ratified_at` | ISO date\|null | 是 | 批准日期；draft 为 null |
| `status` | `draft\|approved` | 是 | 只有 approved 可做基线 |
| `source` | string | 是 | 数据来源 |
| `revision_history` | Revision[] | 是 | v3+ 四要素：date/change/reason/evidence；gt_v2 历史条目允许缺 reason/evidence，加载标 `legacy_gap` |
| `videos` | GTVideo[] | 是 | 5 段种子 |
| `metrics` | MetricKey[] | 是 | 口径声明 |

### 2.4 GTIndex

`eval/seed/index.json`：

```json
{
  "schema_version": "1.0",
  "current": "gt_v2",
  "versions": [
    {"gt_version": "gt_v2", "file": "gt_v2.yaml", "status": "approved",
     "sha256": "…", "ratified_at": "2026-10-19", "approved_by": "…"}
  ]
}
```

校验：`gt_version` 唯一；approved 必须有 `ratified_at`；文件 sha256 必须匹配；current 必须 approved。

---

## 3. 预测与匹配

### 3.1 Prediction（归一化后）

| 字段 | 类型 | 说明 |
|---|---|---|
| `prediction_id` | string | 事件 id |
| `video_id` | string | 视频标识 |
| `event_type_id` | string | 包内类型 id |
| `primitive` | EventPrimitive\|null | 新包事件必有；旧事件按兼容表推导 |
| `label` | `event\|near_miss` | 来自事件 `label`（兼容 `level=event/hazard`） |
| `t_start` / `t_end` | float | 秒 |
| `t_contact_est` | float\|null | 锚点 |
| `confidence` | 0..1 | 原样保留 |
| `evidence_complete` | bool | 三元组齐备（宪法 I） |
| `valid` | bool | `evidence_complete`；主指标只使用 valid |
| `source_path` | string | 相对路径（events.json / player_package.json） |
| `limitations` | string[] | 原样保留，报告披露 |

### 3.2 MatchPair

| 字段 | 类型 | 说明 |
|---|---|---|
| `gt_id` | string | 匹配的 GT |
| `prediction_id` | string | 匹配的预测 |
| `dt_s` | float | anchor 差值绝对值 |
| `overlap` | bool | 区间是否相交 |
| `localization_hit` | bool | `dt_s <= 1.0` |
| `type_correct` | bool | label/二分类正确 |
| `confusion` | `none\|event_to_near_miss\|near_miss_to_event` | 双向混淆 |

### 3.3 Matching 结果

| 字段 | 说明 |
|---|---|
| `pairs` | MatchPair[] |
| `unmatched_gt` | GTEntry[]（漏检） |
| `unmatched_event_predictions` | Prediction[]（事件误报候选） |
| `unmatched_near_miss_predictions` | Prediction[]（险情误报候选） |
| `invalid_predictions` | 证据不完整预测（单列，不参与主指标） |
| `match_gate_s` | 本次使用的门限（写入指纹） |

匹配规则见 [research.md D3](research.md#d3-一对一匹配两套阈值匹配门限-5s--定位门限-1s)：
按 `(not overlap, dt, gt_index, pred_index)` 贪心一对一；每个 GT/预测至多一次。

---

## 4. 评测运行

### 4.1 ConfigFingerprint

```json
{
  "fingerprint": "a1b2c3d4e5f60718",
  "snapshot": {
    "pack": "traffic@1.0",
    "gt_version": "gt_v2",
    "plan": {"window_s": 5.0, "stride_s": 2.0, "fps": 10.0, "width": 640,
             "focus_fps": 13.0, "focus_width": 704,
             "continuity_fps": 8.0, "continuity_max_frames": 90},
    "models": {"fast": "deepseek-v4.1-flash", "strong": "deepseek-v4.1-flash"},
    "prompts": ["v-sweep@1.0", "v-gap@1.1", "v-track@1.0", "v-verify@1.0"],
    "concurrency": 3,
    "strictness": "normal",
    "repeats": 2,
    "match_gate_s": 5.0,
    "noise_policy": {"…": "…"},
    "environment": {"python": "3.13", "platform": "darwin-arm64",
                    "git_commit": "…", "host_hash": "…"}
  }
}
```

白名单字段见 [research.md D7](research.md#d7-配置指纹canonical-json--sha-256白名单字段)；
禁止写入 key、base_url 凭证、绝对路径。

### 4.2 MetricValue

| 字段 | 类型 | 说明 |
|---|---|---|
| `key` | MetricKey | 指标 |
| `value` | number\|null | null = N/A |
| `unit` | string | `ratio` / `per_min` / `count` / `seconds` |
| `numerator` / `denominator` | number\|null | 定义式可核对 |
| `status` | `ok\|na\|incomplete` | 不适用/残缺 |
| `repeats` | number[] | 每次运行的原始值 |
| `median` / `min` / `max` | number\|null | 重复聚合 |

### 4.3 VideoEval

| 字段 | 说明 |
|---|---|
| `video` | file/alias/frames/fps/duration_s/resolution |
| `run_dir` | 该视频产物目录（相对路径） |
| `predictions` | Prediction[] |
| `matches` | Matching 结果 |
| `metrics` | MetricValue[] |
| `control` | ControlCalibration |
| `status` | `complete\|failed\|skipped` |
| `repeats` | 每次运行的原始预测/指标摘要 |

### 4.4 EvalRun

`eval/runs/<run_id>/eval_run.json`：

| 字段 | 类型 | 说明 |
|---|---|---|
| `schema_version` | const `1.0` | |
| `run_id` | string | `eval_<timestamp>_<rand>` |
| `created_at` / `finished_at` | ISO | |
| `status` | EvalRunStatus | |
| `pack` | string | `id@version` |
| `pack_status` | PackStatus | `unevaluated` 冒烟运行没有指标结论 |
| `gt_version` | string\|null | 冒烟为 null |
| `config` | ConfigFingerprint | |
| `repeats` | int | |
| `videos` | VideoEval[] | 5 段 |
| `metrics` | MetricValue[] | 总体（逐视频在 videos[].metrics） |
| `invalid_predictions` | int | 证据不完整总数 |
| `control` | ControlCalibration | 总体对照 |
| `cost` | `{calls, cached, input_tokens, output_tokens, calls_per_minute, tokens_per_minute, source}` | |
| `latency_s` | number | 墙钟时间 |
| `warnings` / `errors` | string[] | |
| `artifacts` | `{comparison?: string, log?: string}` | |

### 4.5 Smoke 运行（无 GT）

- `status=complete`、`pack_status=unevaluated`、`gt_version=null`；
- `metrics=[]`（不得伪造指标）；
- 只允许一个 `--video`，`videos[].metrics` 为空；
- 产物仍需包含事件 JSON / 标注视频 / 报告，供人工抽查；
- 不得登记为 baseline，不得与任何运行做指标对比。

### 4.6 ControlCalibration

| 字段 | 说明 |
|---|---|
| `positive`: `{gt_id, video, expected_label, detected}` | 阳性对照（如 truck_hood 命中段） |
| `negative`: `{video, event_gt_count, detected_event_count}` | 阴性对照（highway 零事件） |
| `l0_first` | `{first_model_call_offset_s, l0_coverage_s, full_coverage}` |
| `config_failure` | bool + reasons[] |

阳性对照未检出、L0 未先行/未全覆盖 → `config_failure`。

---

## 5. 基线与对比

### 5.1 Baseline

`eval/baselines/index.json`：

```json
{
  "schema_version": "1.0",
  "baselines": [
    {"id": "bl_20261020_traffic_gtv2",
     "run_id": "eval_…", "pack": "traffic@1.0", "gt_version": "gt_v2",
     "fingerprint": "…", "metrics": {"event_recall": 0.75, "…": 0},
     "approved_by": "…", "approved_at": "…", "note": "…"}
  ]
}
```

校验：同一 `pack@version + gt_version` 只允许一个 `current` 基线；审批人/时间必填；
`run_id` 必须存在且 status=complete。

### 5.2 ComparisonReport

`eval/runs/<run_id>/comparison.json`：

| 字段 | 说明 |
|---|---|
| `schema_version` | const `1.0` |
| `baseline` / `candidate` | `{run_id, fingerprint, pack, gt_version}` |
| `comparable` | bool + `incomparable_reasons[]` |
| `metrics` | MetricComparison[] |
| `regressions` | RegressionItem[] |
| `improvements` | RegressionItem[] |
| `within_noise` | RegressionItem[] |
| `invalid_predictions` | `{baseline, candidate}` |
| `control` | `{baseline, candidate}` |
| `warnings` | string[] |

### 5.3 MetricComparison

| 字段 | 说明 |
|---|---|
| `key` / `label_zh` / `label_en` | 指标 |
| `overall` | `{baseline, candidate, delta, direction, status}` |
| `per_video` | `[{video, baseline, candidate, delta, status}]` |
| `noise_band` | `{baseline_min, baseline_max, candidate_min, candidate_max, min_effect}` |
| `regression` | bool |
| `reason` | 关键回归/噪声带/最小效应量说明 |

### 5.4 RegressionItem

`{key, video?, severity: critical|major|minor, baseline, candidate, delta, reason_zh, reason_en}`

关键回归（jilin 归零、已检出事件转漏检、事件召回 −1）severity=critical；
其余按最小效应量判 major/minor；噪声带内不进 regressions。

---

## 6. 场景包 v2

### 6.1 ScenarioPackV2

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | string | 是 | 稳定包 id |
| `version` | semver | 是 | 新版本只增不改名 |
| `status` | PackStatus | 是 | |
| `extends` | `id@version`\|null | 是 | 扩展基线；新包为 null |
| `name_zh` / `name_en` | string | 是 | 双语 |
| `description_zh` / `description_en` | string | 是 | 双语 |
| `event_types` | EventTypeSpecV2[] | 是 | 非空，id 唯一 |
| `primitives` | EventPrimitive[] | 是 | 必须来自注册表 |
| `free_signals` | FreeSignalSpec[] | 是 | L0/L4 |
| `prompts` | `{P1: PromptRef, P2: PromptRef, …}` | 是 | 至少 P1/P2；引用存在 |
| `measure_criteria` | MeasureCriteria | 是 | L4 收口 |
| `thresholds` | map<string, number> | 是 | 窗长/步长/阈值 |
| `gt_ref` | string\|null | 是 | 无 GT 为 null + status=unevaluated |
| `domain_terms_zh/en` | string[] | 是 | 提示词注入；不得写死进模板 |
| `anchor_terms` | map | 否 | 实体锚定扩展词表 |
| `changelog` | string | 否 | 人读变更说明 |

### 6.2 EventTypeSpecV2

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | string | 包内稳定 id；跨版本不得重命名 |
| `primitive` | EventPrimitive | 通用原语 |
| `name_zh` / `name_en` | string | 非空 |
| `guidance_zh` / `guidance_en` | string | 非空 |
| `label` | `event\|near_miss` | 两级标签 |
| `severity` | high/medium/low | |
| `l0_signals` | string[] | 引用 `free_signals[].id` |
| `l4_criteria` | string[] | 引用测量判据键或"待建" |
| `prompt_ref` | PromptRef | 专用提示词引用 |

### 6.3 PromptRef

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | string | `v-gap@1.1` |
| `primitive` | EventPrimitive | 模板所属原语 |
| `domain_injection` | bool | 是否注入领域名词 |

### 6.4 PackRegistryEntry

`var/packs/index.json`：

```json
{
  "id": "elevator", "version": "1.0", "file": "elevator@1.0.yaml",
  "sha256": "…", "base": null, "status": "pilot",
  "event_ids": ["child_unattended", "large_luggage", "wrong_way", "fall", "crowding"],
  "parameter_keys": ["window_s_short", "…"],
  "gt_ref": null, "registered_at": "…", "registered_by": "…"
}
```

### 6.5 扩展守卫

`extends` 非空时：

- 基包全部 `event_ids` 必须保留，且 primitive/label 不变；
- 基包全部 `parameter_keys` 必须保留（值可改）；
- 基包 `gt_ref` 若非空，候选不得改为 null；
- 违反 → 注册失败，提示 `breaking_change` 与迁移路径；
- 新增 id/参数允许；删除/重命名禁止。

---

## 7. 文件布局与关系

```text
eval/
├── seed/
│   ├── gt_v2.yaml                  # approved, immutable
│   ├── gt_v3.yaml                  # future
│   └── index.json                  # GTVersion index
├── baselines/index.json            # Baseline index
├── runs/<run_id>/
│   ├── eval_run.json               # EvalRun
│   ├── comparison.json             # ComparisonReport (when compared)
│   ├── comparison.md               # rendered
│   ├── videos/<alias>/<repeat>/    # engine output dirs
│   └── logs/
└── videos/                         # seed videos (existing)

var/packs/
├── index.json                      # PackRegistryEntry[]
├── elevator@1.0.yaml
└── gov@1.0.yaml
```

关系：

```text
GTVersion 1 ── * GTEntry
ScenarioPackV2 1 ── * EventTypeSpecV2
EvalRun * ── 1 GTVersion
EvalRun * ── 1 ScenarioPackV2
EvalRun 1 ── * VideoEval 1 ── * Prediction / MatchPair / MetricValue
Baseline * ── 1 EvalRun
ComparisonReport * ── 1 Baseline + 1 EvalRun(candidate)
```

---

## 8. 校验规则汇总

- GT：`gt_version` 与索引一致；approved 必须有批准信息；`t_end > t_start`；
  `label` 与 `primitive`/`event_type_id` 一致；零事件视频允许 events=[]；
  修订四要素齐全。
- 预测：`evidence.is_complete` 决定 valid；事件 `label` 与 type 一致；
  新包事件 `primitive` 必须在注册表。
- 匹配：一对一；候选对必须满足门限；排序键固定；结果确定性。
- 指标：分母为 0 → N/A；事件与险情分开；成本只计非缓存；逐视频与总体可对账。
- 运行：complete 才能做基线/对比；incomplete/config_failure 只能诊断；
  `fingerprint` 与 `snapshot` 必须可重算。
- 包：双语必填；id/version 唯一；extends 守卫；悬空引用拒绝；
  无 GT 必须 `unevaluated` 且不得产出指标。
- 安全：任何产物不得含 key/token/凭证；配置快照白名单。

---

## 008 追加：gt_v3 兼容

`eval/seed/gt_v3.yaml` 是 `gt_v2` 的加法升级，不改写 `gt_v2`：

- 新增视频级字段：`scene_type` / `camera_mode` / `visibility` / `hard_negative`；
- 事件新增 `type` / `measurement_contact`（可为空）；
- `gt_v2` 保持只读；评测器按 `gt_version` 选择文件，不自动迁移；
- 已知冲突：白车段（`van_lane_change_rear_end.mp4`）在 gt_v2 记碰撞、在 spec 008
  记硬负样本；gt_v3 暂按 008 处理并在 `notes` 记录，生产门禁前需人工裁决。

读取器必须容忍未知字段；不得把 `hard_negative=true` 的样本计入事件召回分母。
