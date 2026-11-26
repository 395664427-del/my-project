# 事件 JSON v3：感知摘要、测量有效性与 v1/v2 兼容

**适用**：`events.json` / `player_package.json` 中的事件对象。
**基线**：[001 event.schema.json](../../001-pipeline-engine/contracts/event.schema.json)（v1）+ [006 event-v2.md](../../006-eval-and-scenario-packs/contracts/event-v2.md)（v2）。

## 1. 为什么需要 v3

001 的 v1 只有 `Measurement.verdict`（collision/near_miss/normal），无法表达：

- 测量**无效**（身份落到同一辆车、跟踪覆盖不足、间隙扫描退化、标定缺失）；
- 场景路由/相机模式/标定状态；
- 测量是否来自米制几何，还是只有像素/相对值；
- 碰撞后证据（急减速/偏航/倒地/停止/抛洒物）。

把"无效"塞进 `normal` 会把"没测到"伪装成"没碰撞"（违反宪法 V）；把场景/标定塞进自由文本则报告无法结构化消费。因此 v3 做**加法升级**。

## 2. 新增字段（全部加法）

### 2.1 Event

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `perception` | `PerceptionSummary \| null` | 否 | 场景、标定、测量有效性、track 引用；旧事件为 null |
| `schema_version` | string | 是 | 升为 `3.0`；读取器同时接受 `1.x`/`2.x` |

`PerceptionSummary` 字段见 [perception-evidence.schema.json](perception-evidence.schema.json) 的摘要部分：

```json
{
  "scene_route_id": "fixed_intersection",
  "camera_mode": "fixed",
  "scene_type": "intersection",
  "calibration_status": "valid",
  "measurement_validity": "valid",
  "invalid_reason": null,
  "track_ids": [12, 18],
  "gap_min_px": 0.0,
  "gap_min_m": 0.0,
  "ttc_min_s": 0.42,
  "post_impact_cue": ["deceleration", "stop"],
  "perception_ref": "perception/rec_001"
}
```

### 2.2 Measurement

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `validity` | `valid \| invalid \| unknown` | 否（旧事件缺省 `unknown`） | 测量有效性 |
| `invalid_reason` | enum\|null | 条件 | `validity=invalid` 必填 |
| `track_ids` | int[] | 否 | 参与测量的全局轨迹 |
| `metric_gap_min_m` | float\|null | 否 | 米制最小间隙；仅 `metric_valid=true` |
| `metric_gap_end_m` | float\|null | 否 | 米制结束间隙 |
| `ttc_min_s` | float\|null | 否 | 最小 TTC |
| `pet_s` | float\|null | 否 | PET |
| `post_impact_cue` | string[] | 否 | `deceleration \| yaw_change \| fall_aspect \| stop \| debris` |
| `metric_valid` | bool | 否（旧事件缺省 false） | 是否有米制几何 |
| `track_coverage` | float 0..1 | 否 | 两条 track 的较低检测支持率 |
| `identity_distinct` | bool | 否 | 两 track 是否可分 |

### 2.3 MeasurementVerdict

新增 `invalid`：

```text
collision | near_miss | normal | invalid
```

- `invalid` 只表示"这次测量不能用于定性"，不表示"没有碰撞"。
- `normal` 只表示"测量有效且未发现接触/接近"。
- 旧事件不含 `invalid`；读取器按旧四值处理。

## 3. 定型规则（覆盖 v1/v2）

### 3.1 confirmed collision

必须同时满足：

1. `type ∈ {collision, scratch}`；
2. `state=confirmed`；
3. `evidence.measurement.verdict=collision`；
4. `evidence.measurement.validity=valid`；
5. `evidence.measurement.impact_detected=true`；
6. `evidence.measurement.post_impact_cue` 非空；
7. `evidence.measurement.identity_distinct=true`；
8. `evidence.frames`、`evidence.model_quotes` 非空；
9. `t_contact_est` 非空且在 `[t_start, t_end]` 内；
10. `perception.measurement_validity=valid`（若 `perception` 存在）。

任一不满足 → 最多 `suspected`，并在 `limitations` 写原因。

### 3.2 near-miss

- `type=near_miss`、`label=near_miss`、`t_contact_est=null`；
- 若测量存在：`verdict=near_miss` 且 `validity=valid`；或 `suspected=true`（测量未完成）；
- 不得用 `gap_min=0` 的无效测量确认 near-miss。

### 3.3 measurement-invalid

- `state=suspected`、`human_review=true`；
- `evidence.measurement.validity=invalid`；
- `evidence.measurement.invalid_reason` 非空；
- `limitations` 必须包含可读原因；
- 报告中不得写成"未接触/无事故"。

## 4. v1/v2 → v3 兼容读取

| 旧数据 | v3 读取 |
|---|---|
| 无 `perception` | `perception=null`；报告写"场景/标定未提供" |
| 无 `measurement.validity` | 按 `verdict` 推导：collision/near_miss/normal → `valid`？**不得**；旧事件无法证明身份可分/覆盖充分，统一记 `unknown`，只允许沿用旧 `state` 的展示，不得据此新增 confirmed |
| 无 `post_impact_cue` | 空数组；不得把旧 confirmed collision 自动升级/降级，保留原状态并标 `legacy_evidence` |
| 无 `track_ids` | 空数组；报告写"轨迹未提供" |
| 无 `metric_*` | null；报告只展示像素量 |

**读取原则**：未知字段保留在事件对象中（消费者容忍），不得静默丢弃；v3 写入时不得省略 `schema_version`。

## 5. 消费者迁移

| 消费者 | 迁移 |
|---|---|
| `p5_annotate.solidify` | 用 `measurement.validity` + `post_impact_cue` 决定 confirmed/suspected；无效测量不得 confirmed |
| `p6_report` | 新增"场景与标定""测量有效性"章节；无 `perception` 时写"未提供" |
| `web/app/views/report.js` | 显示 `measurement_validity`/`invalid_reason`/`metric_valid`；未知字段不渲染 |
| `web/app/player.js` | 用 `track_ids` 与 `perception` 层画框；无该层时回退旧测量框并标"旧版测量" |
| 006 评测 normalizer | `valid = evidence_complete && (measurement.validity != "invalid")`；`invalid` 预测单列，不参与 TP/FN/FP |
| 003 任务产物 | 事件 JSON 版本号透传；旧任务不受影响 |

## 6. 版本与拒绝规则

- `schema_version` 写 `3.0`；读取器接受 `1.x`、`2.x`、`3.x`。
- v3 写入时，若 `state=confirmed` 且 `type=collision`，必须满足 §3.1 全部条件；否则写入失败（pydantic validator）。
- `validity=invalid` 且 `invalid_reason` 为空 → 写入失败。
- `metric_valid=true` 但 `metric_gap_min_m=null` → 写入失败（不得声称有米制测量）。
- `perception` 存在但 `perception_ref` 指向不存在的记录 → 写入失败。
- 未知 `verdict`/`invalid_reason` → 读取器降级为 `unknown` 并告警，不得映射为 `normal`。
