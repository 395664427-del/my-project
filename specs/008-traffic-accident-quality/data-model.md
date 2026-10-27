# Data Model: 交通事故端到端识别质量提升

**Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) | **Research**: [research.md](research.md)

所有模型以 pydantic 实现。归属：`SceneProfile` 在 `src/panoptes/models/scene.py`（被 `AnalysisPlan` 引用）；轨迹/标定/测量/有效性在 `src/panoptes/perception/types.py`；事件与证据扩展在 `src/panoptes/models/evidence.py`、`src/panoptes/models/event.py`。
落盘格式：事件摘要进 `events.json`；完整轨迹/标定/测量序列进 `perception.json`；播放器所需的时间轴证据进 `player_package.json` 的 `perception` 层。JSON Schema 见 [contracts/](contracts/)。

---

## 1. 枚举与状态

### 1.1 CameraMode

| 值 | 含义 | 默认几何 |
|---|---|---|
| `fixed` | 固定机位（路口/高速/隧道/停车场） | 地平面单应 |
| `dashcam` | 车载/行车记录仪 | 尺度-TTC + GMC |
| `ptz` | 云台/可变视角 | 相对运动；单应随时间估计，默认无米制 |
| `drone` | 无人机 | 相对运动；无稳定地面平面 |
| `handheld` | 手持/移动 | 相对运动；无米制 |
| `unknown` | 无法判定 | 通用路由 + `degraded=true` |

### 1.2 SceneType

`intersection | highway | tunnel | parking | other | unknown`

### 1.3 LensType

`pinhole | fisheye | unknown`

### 1.4 CalibrationStatus

`uncalibrated | valid | invalid`

### 1.5 RoadUserClass

`person | rider | bicycle | e_bike | tricycle | motorcycle | car | van | truck | bus | fallen_person`

### 1.6 TrackState

`tentative | confirmed | lost | removed`

状态转换：

```text
tentative --N 次命中--> confirmed
confirmed --连续丢失 > lost_buffer--> lost
lost --重识别成功--> confirmed
lost --超过 max_lost_frames--> removed
任意 --场景切换--> removed（不跨切关联）
```

### 1.7 MeasurementValidity

`valid | invalid | unknown`

- `valid`：身份可分、跟踪充分、间隙扫描非退化；若 `metric_valid=false`，仍是有效**像素**测量，但报告标"无米制"。
- `invalid`：任一必要条件失败；必须带 `invalid_reason`。
- `unknown`：感知未运行/模型不可用/尚未计算；不得 confirmed。

### 1.8 InvalidReason

`identity_not_distinct | scale_jump | insufficient_track_coverage | gap_scan_degenerate | calibration_missing | camera_motion_uncompensated | model_unavailable | budget_skipped`

### 1.9 MeasurementVerdict（扩展 001）

`collision | near_miss | normal | invalid`

- `invalid` 是新增值；旧事件不含该值。
- `invalid` 不得 confirmed；`normal` 只表示"测量有效且未发现接触/接近"，不得与 `invalid` 混用。

### 1.10 EventDecisionState

`no_event | near_miss | suspected_collision | confirmed_collision | measurement_invalid`

映射到既有 `Event`：

| EventDecisionState | Event.type | Event.state | Event.label |
|---|---|---|---|
| `confirmed_collision` | `collision`/`scratch` | `confirmed` | `event` |
| `suspected_collision` | `collision`/`scratch` | `suspected` | `event` |
| `near_miss` | `near_miss` | `confirmed`（仅当测量有效）或 `suspected` | `near_miss` |
| `measurement_invalid` | 由候选类型决定，通常 `collision` | `suspected` | `event` 或 `near_miss` |
| `no_event` | 不生成事件 | — | — |

### 1.11 ModelStatus

`available | missing | hash_mismatch | license_blocked | load_failed`

### 1.12 PerceptionDevice

`gpu | cpu | unknown`

---

## 2. 场景与标定

### 2.1 SceneProfile

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `route_id` | string | 是 | 场景包路由 id，如 `fixed_intersection` |
| `camera_mode` | CameraMode | 是 | 相机模式 |
| `scene_type` | SceneType | 是 | 场景类型 |
| `day_night` | `day \| night \| dusk \| unknown` | 是 | 光照 |
| `lens` | LensType | 是 | 镜头类型 |
| `width` / `height` | int >0 | 是 | 源视频分辨率 |
| `calibration_status` | CalibrationStatus | 是 | 标定状态 |
| `confidence` | 0..1 | 是 | 路由置信度 |
| `degraded` | bool | 是 | 是否因未知/低置信度降级 |
| `notes` | string[] | 否 | 路由依据与降级原因 |
| `source` | `auto \| cli \| pack_default` | 是 | 路由来源 |

校验：

- `camera_mode=unknown` ⇒ `degraded=true`，且 `notes` 非空。
- `calibration_status=valid` ⇒ 必须存在匹配的 `CalibrationProfile`（同 run）。
- `scene_type=unknown` 不阻断分析，但报告必须写"场景类型未识别"。

### 2.2 CalibrationProfile

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `method` | `ground_homography \| scale_ttc \| none` | 是 | 几何方法 |
| `control_points` | array[4+] | 条件 | `ground_homography` 必填；每项 `{image_xy:[x,y], world_xy:[X,Y]}` |
| `homography` | 3×3 number | 条件 | `ground_homography` 必填 |
| `reprojection_error_px` | float ≥0 | 条件 | `ground_homography` 必填 |
| `metric_valid` | bool | 是 | 是否可输出米制量 |
| `notes` | string[] | 否 | 来源/误差/降级 |

校验：

- `method=ground_homography` ⇒ `control_points≥4`、`homography` 为 3×3、`reprojection_error_px≤5.0`；否则 `metric_valid=false`。
- `method=scale_ttc` ⇒ `metric_valid=false`（只输出相对 TTC/接近速度）。
- `method=none` ⇒ `metric_valid=false`，报告写"无度量"。

---

## 3. 轨迹与质量

### 3.1 RoadUserTrack

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `track_id` | int | 是 | 视频内唯一；跨窗口保持 |
| `class` | RoadUserClass | 是 | 类别 |
| `t_start` / `t_end` | float | 是 | 出现区间（秒） |
| `frames` | RoadUserFrame[] | 是 | 逐采样帧 |
| `quality` | TrackQuality | 是 | 质量指标 |
| `state` | TrackState | 是 | 状态 |
| `source_model` | string | 是 | 检测模型 id/version |
| `scene_route_id` | string | 是 | 所属场景路由 |
| `reid_count` | int ≥0 | 是 | 重识别成功次数 |
| `previous_track_id` | int\|null | 否 | 超过 lost_buffer 后新建 ID 时，指向前一段轨迹 |
| `notes` | string[] | 否 | 断轨/遮挡说明 |

### 3.2 RoadUserFrame

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `t_s` | float ≥0 | 是 | 绝对秒 |
| `frame_index` | int ≥0 | 是 | 解码帧号 |
| `bbox` | [x,y,w,h] | 是 | 源视频像素；w/h>0 |
| `score` | 0..1 | 是 | 检测置信度 |
| `mask_ref` | string\|null | 否 | 掩码文件引用（相对产物目录） |
| `on_ground_xy` | [X,Y]\|null | 否 | 标定后的地面坐标（米） |
| `speed_mps` | float\|null | 否 | 米制速度 |
| `ttc_s` | float\|null | 否 | 该帧 TTC |

校验：`frames` 按 `t_s` 升序；同一 `track_id` 不得有重复 `frame_index`；`bbox` 不得越界超过源画面 5%（允许检测框轻微越界，超出则裁剪并记 note）。

### 3.3 TrackQuality

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `detection_support` | 0..1 | 是 | 有检测的帧 / 轨迹跨度帧 |
| `lost_frames` | int ≥0 | 是 | 丢失帧数 |
| `identity_stability` | 0..1 | 是 | 1 − 身份跳变惩罚 |
| `scale_jump_count` | int ≥0 | 是 | 面积单帧跳变 >3× 的次数 |
| `id_switch_suspects` | int ≥0 | 是 | 与其它 track 的 IoU>0.5 且持续≥2帧的次数 |

校验：`detection_support ≥ 0.70` 才允许 valid；否则 `insufficient_track_coverage`。

### 3.4 MetricTrackPoint

| 字段 | 类型 | 说明 |
|---|---|---|
| `t_s` | float | 绝对秒 |
| `ground_x` / `ground_y` | float | 米 |
| `speed_mps` | float | 米/秒 |
| `accel_mps2` | float | 米/秒² |
| `ttc_s` | float\|null | 与配对的 TTC |
| `pet_s` | float\|null | 与配对的 PET |

只有 `calibration.metric_valid=true` 才产出；否则整个序列为空，`metric_valid=false`。

---

## 4. 测量与判定

### 4.1 MeasurementEvidence

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `pair_track_ids` | [int,int] | 是 | 两个 track，顺序不影响语义 |
| `pair_labels` | [string,string] | 否 | 测量轨迹对类别，与 `pair_track_ids` 同序；当事方分类的第一来源 |
| `track_motion` | [string,string] | 否 | 接触前运动状态，与 `pair_labels` 同序：`moving \| stationary \| unknown` |
| `method` | `ground_homography \| scale_ttc \| pixel_scan \| template_fallback` | 是 | 测量方法 |
| `gap_series_px` | float[] | 是 | 逐帧像素间隙；空数组表示未取得 |
| `gap_series_m` | float[] | 否 | 米制间隙；仅 metric_valid |
| `gap_min_px` / `gap_end_px` | float\|null | 否 | 窗口最小/结束间隙 |
| `gap_min_m` / `gap_end_m` | float\|null | 否 | 米制；仅 metric_valid |
| `ttc_min_s` | float\|null | 否 | 最小 TTC |
| `pet_s` | float\|null | 否 | PET |
| `impact_detected` | bool | 是 | 冲击型转折 |
| `post_impact_cue` | string[] | 是 | `deceleration \| yaw_change \| fall_aspect \| stop \| debris \| sustained_contact \| loss_of_control`；空数组表示无 |
| `impact_kind` | string | 否 | 确定性形态：`rear_end \| vehicle_vehicle \| barrier \| rollover \| single_vehicle`；空=未判定。taxonomy 优先据此写形态/当事方 |
| `identity_distinct` | bool | 是 | 两 track 是否可分 |
| `track_coverage` | float 0..1 | 是 | 两条 track 的较低检测支持率 |
| `metric_valid` | bool | 是 | 是否有米制几何 |
| `validity` | MeasurementValidity | 是 | 测量有效性 |
| `invalid_reason` | InvalidReason\|null | 条件 | `validity=invalid` 必填 |
| `confidence` | 0..1 | 是 | 测量置信度（由覆盖/稳定性/证据数决定） |
| `notes` | string[] | 否 | 退化标记/冲突 |

校验：

- `validity=valid` ⇒ `gap_series_px` 非空、`identity_distinct=true`、`track_coverage≥0.70`。例外：单方确定性冲击（`impact_kind ∈ barrier/rollover/single_vehicle`，`track_ids` 长度 1）允许空 `gap_series`，但必须有 `impact_detected=true`、强 cue 与覆盖 ≥0.70。
- `pair_labels` 非空时长度必须等于 `pair_track_ids`（双车=2；单方 Measurement 可为 1），且与 `track_ids` 同序；`track_motion` 同理。
- `sustained_contact` 只有在 `impact_kind=rear_end`（同车道前后车几何）时计为强碰撞后证据；并排挤压/正常超车只可 near_miss（FR-049）。
- 单方 `barrier/rollover` 由单轨迹运动学给出，必须有 `t_contact_est` 与 `limitations` 的人工复核声明；不得把 VLM 原话缺失写成“无事故”。
- `track_motion=unknown` ⇒ 不得生成“行驶/静止”运动关系，也不得据此推断责任。
- 当事方分类以 `pair_labels` 为第一来源；模型文本/实体只在无测量或类别未知时回退，且不得覆盖已知轨迹对（FR-041）。
- `validity=invalid` ⇒ `invalid_reason` 必填；`gap_min_px` 不得被解释为 0 接触。
- `method=ground_homography` ⇒ `metric_valid=true` 才可填 `gap_*_m`/`ttc_min_s`；否则这些字段为 null。
- `post_impact_cue` 为空 ⇒ 不得 `confirmed_collision`；最多 `suspected_collision`。
- `gap_min_px > gap_zero_tol_px` 且 `ttc_min_s` 未低阈值 ⇒ 不得 `near_miss`。

### 4.2 EventCandidate

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `candidate_id` | string | 是 | 稳定 id |
| `t_start` / `t_end` | float | 是 | 候选区间 |
| `track_ids` | int[] | 是 | 相关轨迹（≥1；碰撞需≥2） |
| `scene_route_id` | string | 是 | 场景路由 |
| `source` | `l0_spike \| p1_window \| p2_focus \| second_pass` | 是 | 候选来源 |
| `score` | 0..1 | 是 | 候选分数 |
| `notes` | string[] | 否 | 合并/收窄说明 |

校验：碰撞候选必须 ≥2 个不同 track；同一候选不得重复 track_id。

### 4.3 EventDecision

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `state` | EventDecisionState | 是 | 决策状态 |
| `event_type_id` | string | 是 | 场景包事件类型 id |
| `primitive` | EventPrimitive | 是 | 006 原语（碰撞为 `contact`） |
| `party_track_ids` | int[] | 是 | 涉事轨迹 |
| `t_start` / `t_end` / `t_contact_est` | float\|null | 是 | 时间 |
| `confidence` | 0..1 | 是 | 决策置信度 |
| `measurement` | MeasurementEvidence | 是 | 测量证据 |
| `limitations` | string[] | 是 | 无效原因/降级/冲突 |
| `reason_codes` | string[] | 是 | 可审计的判定理由码 |
| `vlm_ref` | string\|null | 否 | VLM 裁决记录引用 |
| `human_review` | bool | 是 | 产品红线：默认 true |

校验：

- `state=confirmed_collision` ⇒ `measurement.validity=valid`、`measurement.impact_detected=true`、`post_impact_cue` 非空、`party_track_ids` ≥2、证据三元组齐全。
- `state=near_miss` ⇒ `measurement.validity=valid` 且 `gap_min` 未归零；`t_contact_est=null`。
- `state=measurement_invalid` ⇒ `measurement.validity=invalid`、`invalid_reason` 非空、`human_review=true`。
- `state=suspected_collision` ⇒ 允许测量不完整，但必须写 `limitations`，且不得进入 confirmed 结论。

### 4.4 PerceptionSummary（写入事件）

| 字段 | 类型 | 说明 |
|---|---|---|
| `scene_route_id` | string | 路由 |
| `camera_mode` | CameraMode | 相机模式 |
| `scene_type` | SceneType | 场景类型 |
| `calibration_status` | CalibrationStatus | 标定状态 |
| `measurement_validity` | MeasurementValidity | 测量有效性 |
| `invalid_reason` | InvalidReason\|null | 无效原因 |
| `track_ids` | int[] | 涉事轨迹 |
| `gap_min_px` / `gap_min_m` | float\|null | 最小间隙 |
| `ttc_min_s` | float\|null | 最小 TTC |
| `post_impact_cue` | string[] | 碰撞后证据 |
| `perception_ref` | string | 指向 `perception.json` 的记录 id |

事件 JSON 里只放摘要；完整轨迹/序列在 `perception.json`，避免事件文件膨胀。

### 4.5 SweepAudit（run_log.l0.spike_audit）

| 字段 | 类型 | 说明 |
|---|---|---|
| `strong_spikes` | int | 强度 ≥ `motion_escalate_min` 的 L0 突变数 |
| `uncovered_before_repair` | int | 合并后未被任何候选覆盖的强突变数 |
| `uncovered_times` | float[] | 未覆盖突变时刻（秒） |
| `repaired` | int | 自动补窗数 |
| `coverage_before_repair` | 0..1 | 修复前覆盖率 |
| `coverage_after_repair` | 0..1 | 修复后覆盖率；必须为 1.0 |

校验：`coverage_after_repair=1.0`；`uncovered_times` 长度 = `uncovered_before_repair`；`repaired` 只在去重后补窗时小于未覆盖数。该审计写入 `run_log.l0.spike_audit`，报告在降级/未检出章节引用。

### 4.6 EventCategory（结论分类来源）

`category_zh` / `category_en` / `category_code` 由场景包 taxonomy 生成，码形如 `<event_type>:<form>:<party>`。来源优先级：

1. `measurement.pair_labels` → 当事方（car/car → `vehicle_vehicle`；car/person → `pedestrian`；car/bicycle|rider → `nonmotor`；car/motorcycle → `motorcycle`）。
2. `measurement.track_motion` → 运动关系（双方均为机动车且一方 moving、一方 stationary 时写“行驶车辆 × 静止/停放车辆”）。
3. 模型文本/实体 → 只在无测量或轨迹类别未知时回退；实体描述按轨迹类别过滤，旁观行人不进入当事方。
4. 仍无法判定 → `party=unknown`，报告写“待定”，不得猜具体当事方。

校验：已确认车—车事件不得输出“机动车—行人”；`track_motion=unknown` 不得生成运动关系；分类词表全部来自场景包，不得在 P0–P6 写死交通词汇（宪法 VII）。

---

## 5. 模型与评测

### 5.1 ModelEntry

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `model_id` | string | 是 | 如 `road_user_dfine_s` |
| `version` | string | 是 | 语义版本 |
| `path` | string | 是 | 相对 `var/models/` 的路径 |
| `sha256` | string | 是 | 权重哈希 |
| `license` | string | 是 | SPDX 标识，如 `Apache-2.0` |
| `source` | string | 是 | 上游仓库/训练来源 |
| `input_size` | [int,int] | 是 | 宽高 |
| `class_map` | object | 是 | 模型输出索引 → RoadUserClass |
| `status` | ModelStatus | 是 | 加载状态 |
| `notes` | string[] | 否 | 缺失/哈希不符/许可原因 |

校验：

- `license` 必须在允许清单（Apache-2.0/MIT/BSD-3-Clause 等）；AGPL/CC-BY-NC 默认拒绝。
- `status=available` ⇒ 文件存在且 sha256 匹配；否则按不可用降级。
- 报告只写 `model_id/version/sha256/license`，不写绝对路径/凭证。

### 5.2 BenchmarkCase

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `case_id` | string | 是 | 稳定 id |
| `video_uri` | string | 是 | 对象存储 URI 或相对路径 |
| `video_sha256` | string | 是 | 内容哈希 |
| `scene_type` | SceneType | 是 | 场景分层 |
| `camera_mode` | CameraMode | 是 | 相机分层 |
| `visibility` | `clear \| night \| rain \| fog \| glare \| occlusion \| low_res` | 是 | 可见度 |
| `hard_negative` | bool | 是 | 是否硬负样本 |
| `gt_ref` | string | 是 | `gt_v3.yaml` 条目 id |
| `notes` | string[] | 否 | 来源/授权/伪影 |

校验：

- 清单中 `hard_negative=true` 的比例 ≥50%。
- 每个 `case_id` 唯一；`gt_ref` 必须存在。
- 视频不提交仓库；清单只记录 URI/hash。

### 5.3 SceneMetric

| 字段 | 类型 | 说明 |
|---|---|---|
| `scene_type` | SceneType | 分组键 |
| `camera_mode` | CameraMode | 分组键 |
| `cases` | int | 样本数 |
| `event_recall` | float\|null | 事件级召回；零事件为 null |
| `false_events_per_minute` | float | 误报率 |
| `localization_hit_rate` | float | ±1s 命中 |
| `type_accuracy` | float | 类型正确率 |
| `measurement_validity_rate` | float | 有效测量比例 |
| `id_switch_count` | int | ID 切换计数 |
| `confirmed_with_invalid_measurement` | int | 必须为 0 |
| `hard_negative_confirmed` | int | 必须为 0 |

### 5.4 QualityReport

| 字段 | 类型 | 说明 |
|---|---|---|
| `benchmark_id` | string | `traffic_quality_v1` |
| `gt_version` | string | `gt_v3` |
| `perception_model` | string | 模型 id/version |
| `scene_metrics` | SceneMetric[] | 分场景 |
| `overall` | SceneMetric | 总体 |
| `hard_negative_cases` | string[] | 硬负样本清单 |
| `regressions` | string[] | 回归项 |
| `generated_at` | ISO datetime | 生成时间 |

---

## 6. 关系

```text
VideoProfile 1 ── 1 SceneProfile
SceneProfile 1 ── 0..1 CalibrationProfile
SceneProfile 1 ── * RoadUserTrack
RoadUserTrack 1 ── * RoadUserFrame
RoadUserTrack 1 ── 1 TrackQuality
RoadUserTrack 2 ── 1 MeasurementEvidence（pair）
MeasurementEvidence 1 ── 1 EventDecision
EventDecision 1 ── 1 Event（events.json）
Event 1 ── 1 PerceptionSummary
PerceptionSummary * ── 1 PerceptionRecord（perception.json）
ModelEntry * ── 1 ModelManifest
BenchmarkCase * ── 1 BenchmarkManifest
BenchmarkCase * ── 1 GTEntry（gt_v3）
QualityReport 1 ── * SceneMetric
```

---

## 7. 持久化与兼容

| 产物 | 内容 | 兼容 |
|---|---|---|
| `events.json` | 事件 + `PerceptionSummary` 摘要 | v3 加法；v1/v2 可读；缺字段为 null/空 |
| `perception.json` | 场景、标定、轨迹、测量序列、模型引用 | 新文件；旧运行没有它，报告写"未提供" |
| `player_package.json` | `perception` 层、track_id/class/quality/box tracks | 包 1.1；旧包无层时界面显示"待执行" |
| `run_log.json` | 场景路由、感知设备/模型/降级、第二遍记录 | 加法字段；旧运行缺字段标 unknown |
| `report.md/html` | 场景/标定/有效性/冲突/局限 | 旧事件缺字段时省略或写"未提供" |

**禁止**：

- 把 `invalid` 写成 `normal`；
- 把"标定缺失"写成"未接触"；
- 把"模型不可用"写成"未检出"；
- 在报告/日志/评测产物中写密钥、base_url 凭证或绝对路径。
