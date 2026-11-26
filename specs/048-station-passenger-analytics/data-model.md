# Data Model: `048-station-passenger-analytics`

> 本特性 **不新增数据库迁移（复用 `V15 zone_presets`、`V25 timebases`、`V30 WorkingSet`、`V33 long_video_spine_nodes / learning_candidates / scene_skill_bindings / correction_invalidations` 与 `ArtifactStore` 磁盘产物）**，完全贯彻宪法 VII 场景包边界原则。

---

## 1. `StationZoneConfig`（持久化于 `V15 zone_presets`）
- **定位**：每路站台机位的归一化几何标定集合，支持任意源分辨率自动缩放。
- **字段**：
  - `preset_id`, `video_id` / `scene_signature_id`
  - `coordinate_space`: `"normalized_0_1"` 或 `pixel_with_ref`（含 `ref_width`, `ref_height`）
  - `door_pairs`: `list[{pair_id, label_zh, label_en, platform_buffer_A: Polygon, train_door_B: Polygon}]`
  - `waiting_zones`: `list[{zone_id, label_zh, label_en, polygon: Polygon}]`
  - `ignore_masks`: `list[{mask_id, reason_kind: 'reflection'|'fixed_staff_desk'|'background_noise', polygon: Polygon}]`

## 2. `DoorWaveEpisode`（物化为 `V33 long_video_spine_nodes` 行）
- **定位**：车站波次型 `MacroSpineNode`（`node_kind="activity_wave"`），L1 状态机产出定量计数、大模型按需做门状态与滞留原因复核。
- **核心 `metrics_json` 结构**：
  - `wave_index`: `int >= 1`
  - `t_arrival_s` / `t_door_open_s` / `t_door_close_s` / `t_departure_s`
  - `door_state_verdict`: `"confirmed" | "rejected" | "unreviewed"`（附 `train_verdict` 依据指针）
  - `door_pair_breakdown`: `list[{pair_id, enter_A, boarded_A_to_B, alighted_B_to_A, left_behind}]`
  - `total_boarded`, `total_alighted`, `total_left_behind`
  - `stranded_attribution`: `{verdict: 'capacity_stranded'|'voluntary_wait'|'unsure'|'not_applicable', evidence_ids: [...]}`
  - `demographics_wave`: `{male, female, undeterminable, privacy_enabled}`

## 3. `PassengerWaitRecord`（驻留 `ArtifactStore` L1 确定性台账产物）
- **定位**：全片与分片缝合后的匿名个体候车与转移明细条目（严禁存储姓名或面部向量）。
- **字段**：
  - `entity_ledger_id`: 匿名 `stitched_group_id` 或单块 `tracklet_id`
  - `stitch_continuity_status`: `"single_chunk" | "stitched_candidate" | "uncertain_break"`
  - `t_enter_s`, `t_exit_s`, `wait_duration_s`
  - `exit_kind`: `"boarded" | "left_platform" | "censored_end" | "interrupted"`
  - `censoring`: `"complete" | "left_censored" | "right_censored" | "both_censored"`
  - `crossed_pair_id`: `str | null`
  - `gender_state`: `"male" | "female" | "undeterminable" | "privacy_disabled"`
  - `gender_vote_stats`: `{valid_crops, min_height_px, mean_margin, abstained_reason}`
  - `evidence_crop_ref`: `{frame_index, t_s, bbox_norm_xywh, frame_url}`

## 4. `StationAggregateSummary`（报告与前沿卡片唯一数值源）
- **契约**：[`contracts/station-analytics.schema.json`](./contracts/station-analytics.schema.json)
- **字段**：
  - `summary_fingerprint`: 绑定视频哈希 + 时基版本 + 区域预设哈希 + 场景包版本 + 学习卡片激活列表
  - `totals`: `{waves_count, boarded_total, alighted_total, left_behind_total}`
  - `wait_duration_stats`:
    - `complete`: `{count, mean_s, median_s, p90_s, max_s}`
    - `left_censored_count`, `right_censored_count`, `both_censored_count`, `interrupted_count`
    - `censored_min_observed_mean_s`（明确注明仅观测下界）
  - `demographics_stats`: `{privacy_enabled, male, female, undeterminable, model_status}`
  - `quality_notices`: 区域未标定、碎片提示、属性模型缺失与未复核阶段清单。
