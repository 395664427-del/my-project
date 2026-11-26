# 契约：报告新增字段与展示规则

**Feature**: 008-traffic-accident-quality | **Spec**: [../spec.md](../spec.md) | **Plan**: [../plan.md](../plan.md)
**基线**：[001 报告契约](../../001-pipeline-engine/contracts/report.md) 的六章固定结构不变；本文件只定义**章内新增子块**与双语标签。

---

## 1. 六章结构不变

报告仍为六章：执行摘要 / 事件时间线 / 逐事件证据链 / 已知局限 / 参数与成本 / 人工复核建议。
008 只增加子块，不新增顶级章节，避免破坏 001/005 的目录与导航。

## 2. 执行摘要新增

在"明确结论"下方增加一行**场景与测量状态**：

```text
场景：固定机位 · 路口 · 白天 · 标定有效（米制可用）
测量：有效 · 最小间隙 0.00 m · TTC 0.42 s · 碰撞后证据：急减速、停止
```

或：

```text
场景：车载 · 高速 · 夜间 · 无固定标定（相对测量）
测量：无效（身份不可分）· 事件保持疑似 · 建议人工复核
```

规则：

- `camera_mode=unknown` 或 `degraded=true` 时，必须显示"路由降级"及原因。
- `metric_valid=false` 时必须写"相对测量/无米制距离"，不得显示 `0.00 m`。
- `measurement_validity=invalid` 时，摘要不得出现"未接触/无事故"；应写"测量无效，无法判定"。

## 3. 逐事件证据链新增子块

每个事件在既有"定性/定量/模型原话"之外，增加：

### 3.1 场景与标定

| 字段 | 中文标签 | 英文标签 |
|---|---|---|
| `scene_route_id` | 场景路由 | Scene route |
| `camera_mode` | 相机模式 | Camera mode |
| `scene_type` | 场景类型 | Scene type |
| `day_night` | 光照 | Lighting |
| `calibration_status` | 标定状态 | Calibration |
| `metric_valid` | 米制几何 | Metric geometry |
| `model_id@version` | 感知模型 | Perception model |

### 3.2 测量有效性

| 字段 | 中文标签 | 英文标签 |
|---|---|---|
| `validity` | 测量有效性 | Measurement validity |
| `invalid_reason` | 无效原因 | Invalid reason |
| `track_ids` | 涉事轨迹 | Track IDs |
| `track_coverage` | 跟踪覆盖 | Track coverage |
| `identity_distinct` | 身份可分 | Tracks distinct |
| `gap_min_px` / `gap_min_m` | 最小间隙（像素/米） | Minimum gap (px/m) |
| `ttc_min_s` / `pet_s` | 最小 TTC / PET | Minimum TTC / PET |
| `post_impact_cue` | 碰撞后证据 | Post-impact cue |

### 3.3 模型 vs 测量

- 并列展示：模型原话（含模型名/提示词版本）+ 测量值 + 判定。
- 冲突时：以测量为准，但**保留模型原话**并标"冲突"；不得删掉冲突项。
- 原因码可展开：`identity_not_distinct` 等必须映射为可读双语，不得只显示英文枚举。

### 3.4 关键帧

- confirmed collision：至少 3 帧（接触前/接触时/接触后），并标 `t_s` 与来源（原生 ROI/广角）。
- measurement-invalid：至少 1 帧 + 无效原因；不得用无关帧凑数。
- 旧事件无 `perception`：显示"旧版证据，未提供场景/标定/有效性"，不得推断。

## 4. 已知局限新增

以下内容必须进入"已知局限"，不得静默：

- `measurement_validity=invalid` 及具体原因；
- `perception_degraded=true`（模型缺失/GPU 不可用/标定失败/预算跳过）；
- `second_pass_skipped`、`roi_adjudication_skipped`；
- 旧事件缺 `perception`/`validity`；
- 模型与测量冲突；
- 相机模式/场景类型未知；
- 低置信度、夜间/雨雾/低分辨率导致的可见度限制；
- 任何 `legacy_evidence` 标记。

措辞固定为"初步线索/建议人工复核"，不做责任认定。

## 5. 参数与成本新增

- 感知模型清单：`model_id@version`、`license`、`sha256` 前 12 位（不写路径/凭证）；
- 推理设备：GPU/CPU、是否降级；
- 检测采样 fps、输入尺寸、是否 tiling；
- 二遍回扫：执行/跳过及原因；
- ROI 裁决：调用次数、top-K、是否跳过；
- 标定来源：包默认/CLI/无；
- 预算断路器与降级链保持既有展示。

## 6. 排序与状态词

事件排序固定为：

```text
confirmed collision
→ suspected collision
→ near-miss
→ measurement-invalid（只在"已知局限"或独立"无法判定"分组）
```

状态词（必须双语、稳定）：

| 内部值 | 中文 | 英文 |
|---|---|---|
| `confirmed` + collision | 已确认碰撞 | Confirmed collision |
| `suspected` + collision | 疑似碰撞 | Suspected collision |
| `near_miss` + confirmed | 已确认险情（未接触） | Confirmed near-miss (no contact) |
| `measurement-invalid` | 测量无效，无法判定 | Measurement invalid, undetermined |
| `perception_degraded` | 感知降级 | Perception degraded |

不得使用"P3 险情""T2 轨迹"这类内部阶段/编号作为用户可见结论。

## 7. 双语标签表

| 中文 | 英文 |
|---|---|
| 固定机位 | Fixed camera |
| 车载 | Dashcam |
| 云台 | PTZ |
| 无人机 | Drone |
| 手持 | Handheld |
| 路口 | Intersection |
| 高速 | Highway |
| 隧道 | Tunnel |
| 停车场 | Parking lot |
| 白天 / 夜间 / 黄昏 | Day / Night / Dusk |
| 标定有效 / 未标定 / 标定无效 | Calibrated / Uncalibrated / Invalid calibration |
| 米制几何可用 / 无度量 | Metric geometry available / No metric geometry |
| 测量有效 / 测量无效 / 未测量 | Measurement valid / Measurement invalid / Not measured |
| 身份不可分 | Tracks not distinct |
| 跟踪覆盖不足 | Insufficient track coverage |
| 间隙扫描退化 | Gap scan degraded |
| 标定缺失 | Calibration missing |
| 相机运动未补偿 | Camera motion uncompensated |
| 尺度跳变 | Scale jump |
| 模型不可用 | Model unavailable |
| 预算不足跳过 | Skipped due to budget |
| 急减速 | Deceleration |
| 航向变化 | Yaw change |
| 倒地 | Fall |
| 停止 | Stopped |
| 抛洒物 | Debris |
| 最小间隙 | Minimum gap |
| 最小 TTC | Minimum TTC |
| 涉事轨迹 | Track IDs |

## 8. 禁止

- 把 `invalid` 写成 `normal`/“未接触”；
- 把"无标定"写成"未检测到碰撞"；
- 把"模型不可用/预算跳过"写成"无事故"；
- 在报告中写绝对路径、base_url、密钥；
- 用内部阶段名（P3/P4/T1/T2）作为用户可见结论；
- 无证据时给出责任认定或"已避免事故"等越界结论。
