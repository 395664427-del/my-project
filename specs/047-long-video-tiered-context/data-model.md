# Data Model: `047-long-video-tiered-context`

> 本特性沿用并增强 `V25` `timebases`（启用 `vfr_json` 实测 PTS 存储）、`V13`（`temporal_segments`, `memory_summaries`, `negative_findings`）、`V28`（`memory_withdrawals`）、`V30`（`WorkingSet`）与 `V31`（`agent_run_events`），并新增 **迁移槽 `V33`**（`V32` 继续预留给 `045` 按需使用）。所有表强制包含 `tenant_id + user_id`（除平台共享只读策略明确标注作用域外）且只增可逆。

---

## 1. L0–L4 分层上下文实体

### 1.1 `CanonicalTimeBase`（L0 · 增强 `V25 timebases`）
- **定位**：[`src/panoptes/timebase.py`](../../src/panoptes/timebase.py) 与 [`src/panoptes/media/probe.py`](../../src/panoptes/media/probe.py) 输出，持久化于 `timebases` 与 `videos.notes_json / media_meta_json`。
- **核心字段**：
  - `timebase_id`: `tb_<16hex>`
  - `source_id` / `content_hash`: 原片唯一标识与内容指纹
  - `timebase_version`: 含 `n_frames | fps_num/fps_den | pts_us` 哈希
  - `timebase_source`: `"measured_packet_pts" | "decoded_pts" | "verified_cfr" | "synthesized_fallback"`
  - `fps_num / fps_den / n_frames / stream_duration_s / container_duration_s / drift_ms`
  - `vfr`: `bool`（`pts_deltas` 变异或 `abs(eff_fps - header_fps)/eff_fps > 0.02` 时为 `true`）
  - `pts_us`: `list[int]`（当 VFR 为 `true` 时持久化，供二分精确查找）
  - `ingest_provenance`: `{source_container, remuxed, remux_mode, audio_status, dropped_reason}`

### 1.2 `MacroSpineNode`（L2 · 新表 `V33: long_video_spine_nodes`）
- **职责**：对长视频 L1 台账按天然波次或时间桶压缩出的常驻宏观索引行。
- **表结构（V33）**：
  - `spine_node_id TEXT PRIMARY KEY`
  - `tenant_id TEXT NOT NULL`, `user_id TEXT NOT NULL`, `video_id TEXT NOT NULL`
  - `timebase_version TEXT NOT NULL`, `ledger_fingerprint TEXT NOT NULL`
  - `node_kind TEXT NOT NULL CHECK (node_kind IN ('time_bucket', 'activity_wave', 'chunk_summary'))`
  - `t_start_us INTEGER NOT NULL`, `t_end_us INTEGER NOT NULL`
  - `metrics_json TEXT NOT NULL`（L1 冻结的定量指标快照 + 截尾计数 + `undeterminable` 占比）
  - `quality_flags_json TEXT NOT NULL`（如 `low_resolution`, `heavy_occlusion`, `gap_discontinuity`）
  - `artifact_refs_json TEXT NOT NULL`（下钻到 L1 轨迹集 / 关键帧的路径与哈希）
  - `created_at TEXT NOT NULL`

### 1.3 `VisualContextEvictionRecord`（L4 · 运行时 & 041 Trace 投影）
- **职责**：`ContextEngine` / 会话消息装配器在构建下一轮多模态历史消息时，将已持久化进 `EvidenceGraph` 的旧轮图像数组逐出，并在消息占位文本及 `041` 轨迹写入结构化逐出记账。
- **字段**：`evicted_turn_id`, `observation_ids[]`, `retained_frame_urls[]`, `evicted_image_count`, `saved_estimated_tokens`。

### 1.4 `CorrectionInvalidation`（`V33: correction_invalidations`）
- **职责**：记录用户反馈/纠错后的撤回边界、重算粒度（`rule_recompute` vs `semantic_reprobe`）与前后快照关联。
- **表结构（V33）**：
  - `invalidation_id TEXT PRIMARY KEY`
  - `tenant_id TEXT NOT NULL`, `user_id TEXT NOT NULL`
  - `investigation_id TEXT NOT NULL`, `video_id TEXT NOT NULL`
  - `target_kind TEXT NOT NULL CHECK (target_kind IN ('claim', 'observation', 'wave', 'zone_rule', 'metric_policy'))`
  - `target_id TEXT NOT NULL`
  - `recompute_mode TEXT NOT NULL CHECK (recompute_mode IN ('rule_only_from_l1', 'partial_window_recheck', 'full_rebuild'))`
  - `reason_text TEXT NOT NULL`, `diff_summary_json TEXT NOT NULL`
  - `prior_revision INTEGER`, `new_revision INTEGER`
  - `created_by TEXT NOT NULL`, `created_at TEXT NOT NULL`

### 1.5 `LearningCandidate` & `SceneSkillBinding`（`V33: learning_candidates`, `scene_skill_bindings`）
- **职责**：把 `agent/loop/learning.py` 从纯内存升级为持久化审批队列，并与脱敏场景背景视觉指纹（Embedding）绑定实现跨相似视频受控推荐。
- **`learning_candidates`（V33）**：
  - `candidate_id TEXT PRIMARY KEY`
  - `tenant_id TEXT NOT NULL`, `user_id TEXT NOT NULL`
  - `kind TEXT NOT NULL CHECK (kind IN ('negative_memory', 'conflict', 'criterion_suggestion', 'skill_card_draft'))`
  - `status TEXT NOT NULL CHECK (status IN ('pending_review', 'approved', 'active', 'rejected', 'withdrawn', 'stale', 'disabled'))`
  - `scope_json TEXT NOT NULL`（限定 `pack_id`, `camera_pattern`, `scene_signature_id` 等作用域）
  - `provenance_json TEXT NOT NULL`（强制含 `run_id`, `investigation_id`, `evidence_ids`, `index_version`）
  - `payload_json TEXT NOT NULL`（仅声明式建议/约束或参数模板，经禁止可执行字段校验）
  - `approved_by TEXT`, `approved_at TEXT`, `disabled_at TEXT`, `created_at TEXT NOT NULL`, `updated_at TEXT NOT NULL`
- **`scene_skill_bindings`（V33）**：
  - `binding_id TEXT PRIMARY KEY`
  - `tenant_id TEXT NOT NULL`, `user_id TEXT NOT NULL`
  - `video_id TEXT NOT NULL`, `signature_version TEXT NOT NULL`, `signature_vec_json TEXT NOT NULL`
  - `candidate_id TEXT NOT NULL`, `similarity_threshold REAL NOT NULL`, `active INTEGER NOT NULL CHECK (active IN (0, 1))`
  - `created_at TEXT NOT NULL`

---

## 2. 跨实体不变量
1. **租户与属主隔离**：`long_video_spine_nodes`、`correction_invalidations`、`learning_candidates` 与 `scene_skill_bindings` 所有查询必须同时带 `tenant_id` 与 `user_id`（跨租户/属主统一返回 404）；即使批准为多摄像头共享规则，也严格限定在同一个 `tenant_id` 作用域内。
2. **L1 数值单向流入 L2/L3**：`MacroSpineNode.metrics_json` 只能由 L1 确定性归约器写入或由 `CorrectionInvalidation` 的 `rule_only_from_l1` 重新计算覆盖，严禁模型总结直接修改数值字段。
3. **非活跃候选零外泄**：在线调查拉取 `scene_skill_bindings` 时，SQL 必须显式限定 `learning_candidates.status = 'active'` 与 `scene_skill_bindings.active = 1`。
