# Data Model: 视频深度侦查原语、分层视觉记忆与数学调度引擎（`059`）

**Date**: 2026-11-25 | **Spec**: [spec.md](spec.md) | **Research**: [research.md](research.md)
**Migration Slot**: **零新 DB 迁移槽（保留 `V38` 空闲）** —— 复用既有 `V22`/`V25`/`V29`/`V30`/`V31`/`V35`/`V36`/`V37` 表结构（`investigation_working_sets`、`observations`、`agent_run_events`、`storage_objects`、`timebases`、`index_vectors`），通过向后兼容的 Pydantic 字段加法、缓存家族扩展与双后端检索适配器完成持久化，避免 DDL 迁移锁表与历史快照不兼容。

---

## 1. 会话层与工作集扩展实体（向后兼容 `WorkingSet`）

### 1.1 `VisualBookmark` & `WorkingSet.bookmarks`
落点：[src/panoptes/agent/session/state.py](../../src/panoptes/agent/session/state.py)

```text
VisualBookmark (SessionContractModel: extra="forbid", frozen=True)
  bookmark_id: NonEmptyStr              # e.g. "bm_01"
  source_id: NonEmptyStr                # 视频 source_id / video_id（租户属主隔离）
  t_start: float >= 0                   # 基于唯一 TimeBase 的规范化秒数
  t_end: float > t_start
  roi: dict[str, Any] | None = None     # 可选归一化/像素区域
  target_handle: str | None = None      # 可选 tracklet_id / entity_id
  priority: "high" | "medium" | "low" = "high"
  status: "open" | "resolved" | "dismissed" = "open"
  reason_code: str = "suspect_anomaly"
  note: NonEmptyStr                     # 疑点备注
  source_observation_id: str | None = None
  resolved_observation_ids: tuple[str, ...] = ()
  created_revision: int >= 1
  resolved_revision: int | None = None

WorkingSet 新增字段：
  bookmarks: tuple[VisualBookmark, ...] = ()   # 默认空元组，100% 兼容不含该键的 V30 历史快照！
```

**状态迁移**：
```
open ──[inspect_video_window(bookmark_id=...) 成功 + 写 refines 边]──▶ resolved
open ──[明确排除/用户或核验否决]───────────────────────────────────▶ dismissed
```

### 1.2 `SegmentContextMount`（按需段挂载指针）
在内存活跃挂载区及工作集投影中记录当前已注入上下文的消息段落：

```text
SegmentContextMount
  segment_id: str                       # 对应 L2 MacroSpine 段落 ID 或 temporal_segments ID
  video_id: str
  t_start: float
  t_end: float
  token_estimate: int >= 0
  state: "mounted" | "unmounted"
  mounted_turn: int
  unmounted_turn: int | None = None
  archive_observation_id: str | None    # 卸载前写回 CaseBoard/observations 指针，保证 041 零丢失
```

---

## 2. 侦查工具返回值与证据阶梯契约

### 2.1 `GeometryMeasurementResult`（[src/panoptes/agent/tools/geometry_tool.py](../../src/panoptes/agent/tools/geometry_tool.py)）

| 字段 | 类型 | 说明 |
|---|---|---|
| `metric` | `"ground_plane" \| "ttc" \| "velocity" \| "distance"` | 请求测量的几何指标 |
| `metric_valid` | `bool` | 仅在具备可靠单应（`>=4` 点、`reproj <= 5.0px` 且 `2σ_d / d <= 0.35`）时为 `True` |
| `calibration_mode` | `"ground_homography" \| "local_reference_prior" \| "uncalibrated"` | 权威标定来源声明 |
| `value` | `float \| None` | 测量主值（像素、秒或米）；未标定时不伪造米制 |
| `uncertainty_2sigma` | `float \| None` | 一阶 Jacobian 传递 `±2σ_d` 置信区间 |
| `unit` | `"px" \| "s_relative" \| "m" \| "mps" \| "m_estimated" \| "ratio"` | 严格区分真实米制与局部参考估计 |
| `same_depth_plane` | `bool \| None` | 同纵深校验结果（`ground_plane_diff_ratio <= 0.30`） |
| `ground_plane_diff_ratio` | `float \| None` | 接地点底边 y 高度差比 |
| `reason_code` | `str` | `""` / `"metric_uncalibrated"` / `"high_perspective_uncertainty"` / `"target_pair_required"` |

### 2.2 `DarkroomArtifact` & 证据阶梯映射（[src/panoptes/darkroom/](../../src/panoptes/darkroom/) & [effort.py](../../src/panoptes/agent/effort.py)）

| 输入组合 | `evidence_role` | `classify_evidence_tier` 等级 | 允许覆写原生 `l2_dense`? | 允许进测量/掩码/ReID? |
|---|---|---|---|---|
| `measure_gap_window` / `measure_geometry_window` | `deterministic_measurement` | `l4_measure` | 是（优先级最高） | 是 |
| `zoom` + `enhance="none"` | `raw_primary` | `l3_zoom` | 是 | 是 |
| `zoom` + `enhance="physical"` | `physical_visual_aid` | `l3_physical_aid` | 仅作为细节线索并须对照 `raw_frames` | **否**（测量/ReID 读原图） |
| `zoom` + `enhance="neural"` | `neural_visual_aid` | **`visual_aid`**（低于原生） | **严禁（NO）** | **严禁（NO）** |
| `dense_frames`（`>=1fps` 或 `frame_step>=1`） | `raw_primary` | `l2_dense` | 覆写 `l1_coarse` | 是 |
| `scan` / `motion_map` | `coarse_locator` | `l1_coarse` | 否 | — |

### 2.3 `AudioAvailabilityState` & `BeliefCell`
- **`AudioAvailabilityState`**：`"audio_present" | "audio_absent" | "asr_unavailable"`（写入 L0 信号摘要、L2 `MacroSpine` 及 `coverage.limitations`）。
- **`BeliefCell`**（运行时计算态）：`(source_id, bucket_idx) -> {p_anomaly, entropy, last_update_rev, last_tool_tier, invalidated_by_withdrawal}`；跨机位 `SharedWindow.alignment == "unknown"` 时核函数参数 `alpha_cc_prime = 0.0`。

---

## 3. 单视频工具白名单预算与并行分类账

> 054 FR-010 为锁网关 KV Cache 前缀与防选工具误触，单视频活跃基础工具池上限严格控制 **≤ 15 个**（既有 13 项基础见 [agent_runtime.py:2187-2201](../../src/panoptes/agent/agent_runtime.py#L2187-L2201)）：

| 序号 | 工具名 | 并发分类（`_PARALLEL_READ_TOOLS`） | 在单视频基础集内？ | 说明 |
|---|---|---|---|---|
| 1 | `get_current_time` | —（只读元信息） | 是 | 既有 |
| 2 | `calculate` | — | 是 | 既有 |
| 3 | `inspect_video_window` | **是（只读并发）** | 是 | **整合** `dense_frames`/`scan`/`zoom`/`motion_map`/`posture` + **`bookmark_id` 回看** + `frame_step` + `order` + `enhance` + `target_handle`/`roi_keyframes` |
| 4 | `probe_scene` | 只读 | 条件/让渡槽（未探测时暴露，已缓存 `scene_probe` 后释放 1 槽） | 既有 |
| 5 | `detect_window` | **是** | 是 | 既有（双写 `bbox_xywh` + `bbox_xyxy`） |
| 6 | `count_instances` | 只读 | 是 | 既有 |
| 7 | `measure_gap_window` | **是** | 是 | 既有（修复 `video_id` 与 >=2fps） |
| 8 | `measure_geometry_window` | **是** | 是 | **新增 #1**（同纵深 / Scale-TTC / 标定单应 + Jacobian 误差门） |
| 9 | `read_frame_text` | **是** | 是 | 既有 |
| 10 | `mark_moment` | **严禁并发（写 WorkingSet，串行优先提交）** | 是 | **新增 #2**（零模型开销钉书签） |
| 11 | `update_question_graph` | 写图（串行） | 是 | 既有 |
| 12 | `update_hypotheses` | 写图（串行） | 是 | 既有 |
| 13 | `propose_claim` | 写图（串行） | 是 | 既有 |
| 14 | `recall_observation` | 只读（含 DB 回查） | 是 | 既有（扩展跨轮 DB 唤醒） |
| 15* | `scan_video_segments` | 只读并发 | 条件（`dur>=120s` 激活） | 长片按需纳入（短片为 `get_conversation_context`） |
| 16* | `segment_context` | 挂载/卸载（改热上下文） | 条件（`dur>=180s 且有 L2` 时置换 `get_conversation_context`/`probe_scene`） | **合并 #3**（`mount`+`unmount` 合一，启用时释放无须再查的 `get_conversation_context` 或已缓存 `probe_scene`，保证全片各长度下单轮活跃集合 **严格 ≤ 15 个**） |

*注*：`get_conversation_context` 仅在无长片 L2 挂载或未完整注入上下文时占槽；一旦启用长片工具（`scan_video_segments` / `segment_context`），优先释放 `get_conversation_context`（视频与上下文已附着在 `UserMessage`）及已缓存 `scene_probe` 后的 `probe_scene`，从而**数学上严格保证任意时长下的单视频单轮活跃工具总量 ≤ 15 个**；`reverse_clip` 归媒体导出意图（仅用户明确要求导出倒放视频片段时才开放）。

---

## 4. 存储层持久化与缓存键隔离（SQLite + PostgreSQL 双后端适配）

### 4.1 检索向量双后端抽象（[src/panoptes/retrieval/vector_backend.py](../../src/panoptes/retrieval/vector_backend.py)）
- 复用既有 `index_vectors` 归属关系与 `tenant_id + user_id` 窄过滤（不在业务层跨属主读表）：
  - **SQLite 后端**：`faiss`（Flat/HNSW 内积余弦索引按需内存+磁盘缓存分片，或 `sqlite-vec`）→ 自动降级分批流式余弦（移除 20K `scan_limit` 静默截断，显式报告 `ann_backend`）。
  - **PostgreSQL 后端（`056` 生产多副本）**：优先 `pgvector`（`vector(768)` + HNSW / IVFFlat 与属主索引，无本地多副本索引分裂问题），结合 `OBS` 只读向量分片；缺 `vector` 扩展时诚实标注并回退服务端分批计算。

### 4.2 `frame-cache@2` 与 `storage_objects` 归档策略
- `media/frame_cache.py` 扩展参数哈希入参，必含：
  - `source_sha256`、`timebase_version`、`order`（`forward|reverse`）、`frame_step`、`adaptive_dedup`、`target_handle` / smoothed box hash、`enhance`、`darkroom_version`；
  - `darkroom` 产物独立注册缓存族 `"darkroom"`（绝不复用或污染 `"frames"` 族）。
- **关键帧进 `storage_objects` 的去重与配额规则**：
  1. **只存三类关键帧**：被 `VisualBookmark`、`PinnedVisualCard` 或已落盘 `Claim` 引用的帧；
  2. **SHA-256 幂等去重**：写入前查询 `(tenant_id, user_id, sha256, deleted_at IS NULL)`，命中则直接复用 `object_key`，不重复占盘与重复扣配额；
  3. **TTL 与配额联动**：写入受 `056` 每用户 `storage_quota_bytes` 预检保护；默认标记 `kind="evidence_keyframe"` / `"darkroom_aid"` 供周期 GC 按 TTL 与任务关联清理，压制 3.9GB 存储膨胀趋势。
