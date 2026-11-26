# Data Model: 014 高价值区域闯入监测场景包

> 实体、字段、校验规则与状态迁移。与 013 的 data-model 同风格；字段名即台账/JSON 键名（snake_case）。

## 实体总览

```text
ZonePreset ──引用──▶ ZoneSpec(参数)          1:N
Task(monitoring) ──携带──▶ zones: ZoneSpec[]  1:N
Task ──产出──▶ PatrolRecord 1:1
PatrolRecord ──含──▶ IntrusionEvent 1:N
PatrolRecord ──含──▶ TrainInterval 0:N
IntrusionEvent ──引用──▶ TrainInterval(风险) N:M（按区间相交推导，不落外键）
ZoneIntrusionGT ──评测──▶ PatrolRecord 指标
```

## ZoneSpec（区域定义，包 schema + 任务参数）

| 字段 | 类型 | 默认 | 校验/说明 |
|---|---|---|---|
| `name` | str | `"zone_1"` | 非空；事件按 name 归属 |
| `polygon` | list[(x,y)] | 必填 | ≥3 顶点；坐标为 1280×720 归一化后像素（渲染时按源分辨率等比换算） |
| `min_hits` | int | 2 | 迟滞命中门槛；≥1 |
| `min_dwell_s` | float | 3.0 | 滞留成立时长；>0 |
| `merge_gap_samples` | int | 2 | 区间合并间隔；≥0 |
| `min_bbox_h` | int | 6 | 噪声过滤（px）；≥1 |
| `risk_tolerance_s` | float | 1.0 | 事件↔列车区间相交容差；≥0 |

包级 `ZoneIntrusionSpec`（`scenario/schema.py`，检测/跟踪/信号参数）：

| 字段 | 默认 | 说明 |
|---|---|---|
| `sample_fps` | 2.0 | 采样率（升级位：4.0） |
| `tile_grid` | 6 | 切片密度（远场行人实测下限；升级位：8） |
| `tile_overlap` | 0.2 | 切片重叠 |
| `conf_threshold` | 0.15 | 检测置信下限 |
| `track_high_conf` | 0.2 | 建轨门槛（远场低分建轨，靠 min_hits 过滤——原型实测） |
| `person_classes` | ["person"] | 计事件类别 |
| `train_fg_frac` | 0.08 | 列车信号：前景占比阈值 |
| `train_blob_w_frac` | 0.35 | 列车信号：最大块宽比阈值 |
| `train_min_s` | 2.0 | 列车区间最短时长 |
| `train_warmup_s` | 2.0 | MOG2 预热跳过 |
| `max_duration_min` | 30.0 | 输入上限（超限诚实失败） |
| `max_adjudication_intervals` | 3 | 每任务裁决区间上限 |

## ZonePreset（区域预设，平台持久实体）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | uuid | 主键 |
| `tenant_id` / `user_id` | str | 隔离键（FR-015） |
| `video_id` | str | 机位（视频源）维度复用 |
| `name` | str | 预设名，同 video_id 内唯一 |
| `polygon` | json | 顶点序列 |
| `params` | json | ZoneSpec 可选覆盖 |
| `created_at` | ts | |

状态迁移：无（CRUD）；同 `(tenant, user, video, name)` 重复创建 → 409。

## IntrusionEvent（闯入事件）

| 字段 | 类型 | 说明 |
|---|---|---|
| `event_id` | str | `{zone}_{track_id}_{seq}` |
| `zone` | str | 所属区域 name |
| `track_id` | int | 源轨迹 |
| `t_enter_s` / `t_exit_s` | float | 进入/离开（采样网格上） |
| `dwell_s` | float | = t_exit − t_enter ≥ min_dwell_s |
| `train_state` | enum | `confirmed` / `suspected` / `""`（由区间相交推导） |
| `max_conf` / `max_h_px` | float | 证据强度与最小可检高度边界记录 |
| `crop` / `context_frame` | path | 入区帧裁剪 + 全景帧（FR-006 成对） |
| `train_crop` | path? | 仅 `train_state != ""` 时存在 |

状态迁移：`candidate`（区间合并后）→ `event`（dwell 达标）→ 风险标注（裁决后）。

## TrainInterval（列车区间）

| 字段 | 类型 | 说明 |
|---|---|---|
| `start_s` / `end_s` | float | 信号区间 |
| `peak_fg` / `peak_t` / `peak_frame_idx` | float/int | 峰值证据（送审帧） |
| `state` | enum | `confirmed` / `rejected` / `unreviewed` |
| `model_quote` | str | 裁决原始回答全文（审计） |
| `model` / `calls` | str/int | 裁决模型标识与调用计量（无凭证） |

状态迁移：`proposed`（免费信号）→ `confirmed | rejected`（裁决）或 `unreviewed`（网关不可用/响应空/截断）。
**不变量**：`rejected` 区间不给任何事件挂列车状态；`unreviewed` → 相交事件 `suspected`；事件风险在裁决完成后**统一重算**（原型踩坑：先算后裁会留下过期状态）。

## PatrolRecord（巡检记录 = 任务产物集合）

| 产物 | 说明 |
|---|---|
| `report.zh.md` / `report.en.md` / `report.md` | 巡检结论、事件时间线表、证据引用、口径、局限（FR-010） |
| `run_log.json` | 参数、耗时、区域定义、采样数、裁决留痕、信号曲线（FR-011 可复算） |
| `ledger.json` | 事件 + 轨迹 + 区间 + 信号曲线全量（评测/审计输入） |
| `video_annotated.mp4` | 区域 HUD（白名单复用，R8） |
| `frames/` | 事件截图（裁剪+全景对） |
| `player_package.json` | 最小诚实包（复用 013 模式，驱动报告页） |

## ZoneIntrusionGT（评测基准，gt_v1）

```json
{
  "version": "zone_intrusion_gt_v1",
  "video_sha256": "…",
  "zones": [{"name": "track_corridor", "polygon": [[x, y], ...]}],
  "intrusions": [{"zone": "track_corridor", "person_id": "p1",
                   "interval_s": [12.0, 25.5], "note": "蓝衣儿童"}],
  "trains": [{"interval_s": [2.5, 15.0], "present": true}],
  "notes": ["固定机位", "标注口径：脚点入区即算进入"]
}
```

- 版本守卫：评测命令拒绝未知 `version`。
- 事件对齐容差 ±1s；`trains.present` 驱动裁决正确率（SC-008）。
- 纯标签入库（`specs/014-zone-intrusion/gt/`），媒体不入 Git（与 013 同纪律）。
