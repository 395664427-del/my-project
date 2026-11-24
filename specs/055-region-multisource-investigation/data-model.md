# Phase 1 Data Model: 055 区域多路视频联合勘查

**Date**: 2026-11-23 | **Migration Slot**: `V35`（注册表 §4.1 已分配，下一可用 V36）
**依据**: [spec.md](spec.md) Key Entities + FR-015/016/018/021/022/024；[research.md](research.md) R4/R5/R6/R7/R10。
**迁移惯例**（research-platform §2）：框架在 `src/panoptes/platform/migrations.py`；`_needs(db, N)` 按「该 version 行是否存在」逐版本判定（非水位线，`1029-1041`）；V35 按 V30/V34 模板——模块级 `_V35_SQLITE` + `V35_TABLES: dict[str, list[str]]`（sqlite/postgresql 两端）+ 可选 `V35_COLUMNS`/`V35_INDEXES`；`apply()` 末尾 `if _needs(db, 35):` 块，列用 `_table_exists`+`_columns` 守卫，末 `_record(db, 35, "region multisource investigation")` + `applied.append(35)`。当前最新 V34 translation_cache（`1383-1392`）。

> **复用不重复建列**：相机/时钟元数据复用 V8 `videos.camera_id/site_id/capture_time/timezone`（四列均 `TEXT NOT NULL DEFAULT ''`，`migrations.py:961-966`；写入白名单 `repo.py:567-580`，`str(v or "")[:200]`；PATCH 端点 `agent_api.py:2826-2841`）。`index_records.camera_id/site_id/geo_json` V1 基线已存在（`migrations.py:317-319`）。区域组/拓扑/标定/融合事件是 055 真正新增存储（今天无 regions/sites/cameras 专表）。

---

## 1. 持久化实体（V35 新表）

### 1.1 RegionGroup（区域相机组）— `region_groups` + `region_group_cameras`

把 N 路登记为一个区域（站点/相机组）。**内容表 → `tenant_id + user_id` 双收窄**（宪法租户隔离；research-platform §2 惯例）。

`region_groups`:
| 字段 | 类型 | 约束/说明 |
|---|---|---|
| group_id | TEXT PK | `rg_<uuid16>` |
| tenant_id | TEXT NOT NULL | 双收窄 |
| user_id | TEXT NOT NULL | 双收窄 |
| name_zh / name_en | TEXT NOT NULL | 双语成对（宪法 IV） |
| site_id | TEXT NOT NULL DEFAULT '' | 关联 videos.site_id（自由文本，无外键） |
| shared_timebase_id | TEXT NOT NULL DEFAULT '' | 共享时基引用（可空=各源独立时基） |
| created_at / updated_at | TEXT | ISO8601 |
| deleted_at | TEXT NULL | 软删 |

`region_group_cameras`:
| 字段 | 类型 | 约束 |
|---|---|---|
| group_id | TEXT NOT NULL | FK→region_groups（逻辑） |
| camera_id | TEXT NOT NULL | 机位标识（videos.camera_id 或 video_id 兜底） |
| video_id | TEXT NOT NULL DEFAULT '' | 关联本人视频（可空=登记机位但未绑定媒体） |
| display_name_zh / en | TEXT | 双语 |
| tenant_id / user_id | TEXT NOT NULL | 双收窄 |
| PK | (group_id, camera_id) | |

**Validation**（FR-015）：group 属主校验；camera 成员 video_id 若非空须 `repo.get_video` 双收窄 404；name 双语非空；同 group 内 camera_id 唯一。

### 1.2 CameraTopologyEdge（拓扑通行边）— `region_topology_edges`

| 字段 | 类型 | 约束 |
|---|---|---|
| edge_id | TEXT PK | `edge_<uuid16>` |
| group_id | TEXT NOT NULL | 所属区域组 |
| from_camera / to_camera | TEXT NOT NULL | 禁自环（`camera_topology.py:199-200`） |
| min_pass_s | REAL NOT NULL | 通行时间下界（≥0） |
| max_pass_s | REAL NULL | 上界（NULL=∞） |
| confidence | REAL NOT NULL DEFAULT 0.8 | [0,1] |
| source | TEXT NOT NULL | `manual`/`measured`（登记来源） |
| version | INTEGER NOT NULL DEFAULT 1 | 修正递增 |
| tenant_id / user_id | TEXT NOT NULL | 双收窄 |
| created_at / updated_at | TEXT | |

**Validation**（FR-018）：`min_pass_s ≤ max_pass_s`（若后者非空）；禁自环；映射到 `CameraEdge`（`camera_topology.py:184-222`）供 `reachability` 消费。**未登记边 → reachability=unknown（非 rejected）**（`camera_topology.py:331-341`）。

### 1.3 CameraClockCalibration（时钟标定记录）— `camera_clock_calibrations`

| 字段 | 类型 | 约束 |
|---|---|---|
| calibration_id | TEXT PK | `cal_<uuid16>` |
| video_id | TEXT NOT NULL | 每段录像独立标定 |
| camera_id | TEXT NOT NULL DEFAULT '' | 冗余机位（分组用） |
| offset_s | REAL NULL | 偏移秒；**unknown 时 NULL，绝不写 0**（FR-016） |
| uncertainty_s | REAL NOT NULL DEFAULT 60.0 | 不确定度（未知默认 ±60s） |
| offset_source | TEXT NOT NULL | `manual`/`anchor`/`unknown` |
| alignment | TEXT NOT NULL | `shared`/`measured`/`unknown`（注册表三态，无第四态） |
| basis_zh / basis_en | TEXT | 标定依据双语（锚点描述/人工声明） |
| anchor_from_ms / anchor_to_ms | REAL NULL | 锚点实测原始值（measured 来源） |
| version | INTEGER NOT NULL DEFAULT 1 | 修正递增 |
| supersedes | TEXT NULL | 取代的 calibration_id（撤回传播） |
| tenant_id / user_id | TEXT NOT NULL | 双收窄 |
| created_at / updated_at | TEXT | |

**Validation**（FR-016/017）：`alignment="unknown"` ⇒ `offset_s IS NULL`（未知≠0）；`measured` ⇒ offset_s/uncertainty_s 非空且 anchor 值可追溯；`shared` ⇒ 声明共享时基（offset 按 0 但 alignment=shared 非 unknown）；映射到 `ClockOffset`（`camera_topology.py:68-125`，未知强制 confidence=0）。**修正 → version+1 + supersedes 链 + 依赖结论 stale**（FR-019，零重解码）。

### 1.4 FusedRegionEvent（融合区域事件）— `region_fused_events`

确定性归约器产出（FR-020/021/023/024）。**内容表双收窄**。

| 字段 | 类型 | 约束 |
|---|---|---|
| fused_event_id | TEXT PK | `fevt_<uuid16>` |
| investigation_id | TEXT NOT NULL | 父会话（关联 investigations V30） |
| group_id | TEXT NOT NULL DEFAULT '' | 区域组（可空=会话级临时融合） |
| subject_key | TEXT NOT NULL | 主体键（跨源可比性分类见 §3） |
| subject_key_kind | TEXT NOT NULL | `track_local`/`zone_region`/`appearance_candidate` |
| event_type | TEXT NOT NULL | 注册事件类型（i18n 成对 + EVENT_TYPES 登记） |
| camera_ids_json | TEXT NOT NULL | 佐证来源机位集合（JSON array） |
| wall_start / wall_end | TEXT NULL | 墙钟窗口（ISO8601 tz-aware）；alignment=unknown 时 NULL |
| alignment | TEXT NOT NULL | `shared`/`measured`/`unknown` |
| uncertainty_s | REAL NOT NULL DEFAULT 0 | 墙钟不确定度 |
| status | TEXT NOT NULL | `confirmed`/`suspected`/`unreviewed`（结论三态） |
| body_eligible | INTEGER NOT NULL DEFAULT 0 | confirmed 且三元组齐备才 1 |
| evidence_frames_json | TEXT NOT NULL DEFAULT '[]' | 帧区间引用（三元组①） |
| evidence_measurement_json | TEXT NOT NULL DEFAULT '{}' | 测量值（三元组②） |
| evidence_quotes_json | TEXT NOT NULL DEFAULT '[]' | 模型原话（三元组③） |
| independent_corroboration_count | INTEGER NOT NULL DEFAULT 0 | 独立佐证计数（按独立组） |
| reachability_verdict | TEXT NOT NULL DEFAULT 'unknown' | `possible`/`rejected`/`unknown` |
| name_zh / name_en | TEXT NOT NULL | 双语 |
| limitations_zh / limitations_en | TEXT | 局限双语 |
| version | INTEGER NOT NULL DEFAULT 1 | 元数据修正递增 |
| stale | INTEGER NOT NULL DEFAULT 0 | 撤回传播标记 |
| tenant_id / user_id | TEXT NOT NULL | 双收窄 |
| created_at / updated_at | TEXT | |

**Validation**（FR-021/022/023/宪法 I）：
- 合并前置：`subject_key`+`event_type` 匹配 **且** 墙钟重叠（对齐感知）**且** `reachability_verdict ∈ {possible, unknown}`；仅键匹配而时间/拓扑不可达 **禁合并**。
- `status="confirmed"` ⇒（`evidence_measurement_json` 非空 **OR** `independent_corroboration_count ≥ 2`）**AND** `evidence_quotes_json` 非空 **AND** 三元组齐备；否则 suspected/unreviewed。
- 三元组任一为空 ⇒ `body_eligible=0`，事件只进局限不进正文（FR-024/US5-AS4）。
- `alignment="unknown"` ⇒ `wall_start/wall_end IS NULL`，status 不得 confirmed（仅候选重叠陈述）。
- **禁身份结论**：`subject_key_kind="appearance_candidate"` 恒关联 `candidate_only=True/identity_claim=False`（FR-025）。

### 1.5 RegionEventCorroboration（来源佐证）— `region_event_corroborations`

| 字段 | 类型 | 约束 |
|---|---|---|
| fused_event_id | TEXT NOT NULL | FK→region_fused_events |
| source_video_id | TEXT NOT NULL | 佐证来源视频 |
| source_camera_id | TEXT NOT NULL DEFAULT '' | 来源机位 |
| source_event_ref | TEXT NOT NULL | 源事件引用（ledger event_id / claim_id / station bin） |
| track | TEXT NOT NULL | `measurement`/`semantic`（两轨） |
| independent | INTEGER NOT NULL DEFAULT 1 | 独立佐证=1；副本/同独立组=0 |
| independence_group_id | TEXT NOT NULL DEFAULT '' | 独立组（SourceSpec） |
| content_hash | TEXT NOT NULL DEFAULT '' | 媒体内容哈希（副本判定） |
| non_independent_reason | TEXT NULL | 非独立原因（duplicate_of/same_group） |
| tenant_id / user_id | TEXT NOT NULL | 双收窄 |
| PK | (fused_event_id, source_video_id, source_event_ref) | |

**Validation**（FR-022）：`independent=0` 当 `content_hash` 与另一佐证相同或 `independence_group_id` 相同；`independent_corroboration_count` = 独立组去重计数（非佐证行数）。副本声明落 `non_independent_reason`（043 T124）。

---

## 2. 会话/投影实体（不建表，复用既有存储）

### 2.1 RegionScope（区域范围）— 会话投影
父会话 `TaskContract.scope` 的投影（`core._session_scope`，`core.py:1473-1498`）：`source_ids`（有序）+ 每源 Window + `topology_ref`（group_id）+ `shared_timebase_id`。**不另建平行计数**（注册表反模式）；持久化经 `WorkingSet.fingerprints`（`state.py:603`）+ investigations V30。换片/缩窄 → `scope.source_ids` + `evidence_policy` 更新 + 根问题归档（046 FR-006，`service.py:909-910` create 强校验 source_refs==scope.source_ids）。

### 2.2 SourceSpec / SharedWindow — 复用 `session/multisource.py`
`SourceSpec`（`105-137`）：source_id/content_hash/timebase_id/timebase_version/media_kind/duplicate_of/independence_group_id/camera_id/timezone/time_semantics/clock_offset_s/clock_uncertainty_s/topology_ref/shared_timebase_id/media_start_wall_time。**055 补真实元数据**（R4）：camera_id 读 videos 行、timebase 读媒体实测 TimeBase（替换 `core.py:1464-1465` 伪造 `tb_{video_id}/legacy-unverified`）、clock_offset 读 V35 标定。`SharedWindow`（`83-102`）：alignment 三态 + wall_start/wall_end + uncertainty_s；`to_shared_window`（`158-219`）未知绝不写 0。

### 2.3 RegionDossier（区域案卷）— 只读投影 + artifact
**不建第二事实源**（注册表反模式）。结构：墙钟时间线 + 融合事件（§1.4）+ 跨源候选关联 + 逐源六分区覆盖 + 区域缺口/未解释时段 + 局限 + 成本双账，双语。持久化：融合事件落 V35 表；案卷整体落 artifact JSON（对象存储）+ `investigation_working_sets`（V30，`migrations.py:2114`）投影；聊天 `dossier_summary`（`agent_api.py:66-94`）加法区域计数。读取经 `investigations_api` answer（`353`）/ regions_api（新）。

### 2.4 ChildInvestigationLease（子调查租约）— 复用 SubagentRail
**不建表**（租约 dict 落 041 trace payload）。`subagent_rail.py:94-105`：subagent_invocation_id/parent_investigation_id/parent_run_id/tenant_id/user_id/authorized_source_ids/allocated_budget/objective_zh/en/merge_result。`create_lease` budget_fraction=0.5 钳制 [0.1,1.0]（`70,82`）；allocated max_model_calls/max_wall_s=父剩余×frac，**token 上限 055 须按 frac 缩放**（今天透传不缩放，`91-92`，R6）。子会话 `parent_investigation_id`（V30 列）+ `parent_invocation_id`（041 列）链接。

### 2.5 加法扩展（既有模型，不新建表）
- **Event v4**（`event_v4.py:160-181`）：`to_v4` 返回 dict 加法 `camera_id`/`zone`/`region_group`（旧消费者按未知枚举降级，先例 V17 media_kind `migrations.py:874-884`）。**生产 events.json 仍 v3**（`orchestrator.py:948-959`），055 不改 v3 写路径；融合事件走 V35 自有表+artifact。
- **run_events**：新区域事件类型登记 `EVENT_TYPES`（`run_events.py:18-37`）+ `SAFE_PAYLOAD_KEYS`（`49-74`），缺一即 500 或静默丢字段。
- **SearchFilters**（`retrieval/models.py:24-34`，extra="forbid"）：加法 `camera_ids: list[str]`/`site_ids: list[str]`；`list_records` key→column 循环加映射（`retrieval/repo.py:437-445`，列已存在）。
- **EffortProfile**（`effort.py:126-155`）：加法 `max_parallel_children: int`（medium=1/high=2/max=4，R3）；投影维度，非执行分支。
- **PackageVideo**（`player_package.py:77-98`，extra="forbid"）：加法 `camera_id`/`site_id`（或 indexer 直查 videos 行，R10），打通写侧元数据。
- **SessionRuntimeResult**（`runtime.py:357-375`）：加法 `multi_reply`；`_coerce_turn_result`（`service.py:1601-1619`）透传（R2）。

---

## 3. subject_key 跨源可比性分类（融合核心语义）

注册表去重键 `(camera_id, subject_key, event_type)` 的落地（R5）：

| kind | 含义 | 跨源可比性 | 合并条件 |
|---|---|---|---|
| `track_local` | 机位内跟踪键（track_id） | **仅机位内**；跨源不可直接比 | 跨源需 appearance_candidate 链接或共享 zone_region 键 |
| `zone_region` | 区域/zone 级状态键（拥堵/持续闯入命名 zone） | 共享 zone 注册映射的机位间可比 | 同 zone 键 + event_type + 墙钟重叠 + reachability |
| `appearance_candidate` | reid 外观候选链接 | 候选级（非身份） | 余弦≥0.6 + 拓扑可达 + 墙钟重叠；恒 candidate_only |

**机位内去重**（017 FR-017）：同 `(camera_id, subject_key, event_type)` + 活动窗重叠 → 1 源事件。
**跨机位融合**：按 `(subject_key, event_type)` 分组 + 墙钟重叠（对齐感知）+ reachability ∈ {possible, unknown-带声明} → 1 FusedRegionEvent；camera_id 标识佐证来源。rejected → 独立事件不合并；unknown alignment → 仅候选重叠，禁 confirmed。

---

## 4. 状态机

### 4.1 FusedRegionEvent.status
```
suspected ──(测量 OR ≥2独立佐证 + 原话 + 三元组 + 四层复核)──▶ confirmed (body_eligible=1)
    │                                                          │
    ├──(证据不足/复核失败)──▶ unreviewed (body_eligible=0)        │
    └──(元数据修正/撤回)──▶ stale=1 (version+1, 不改写历史审计)◀──┘
```
- 出生恒 `suspected/body_eligible=False`（子结论合入，`subagent_rail.py:144-152`）；confirmed 须证据门 + 复核（宪法 I/FR-023）。
- 冲突双方保留不投票（`loop/multisource.py:740-788`，confirmed+rejected→conflict）。
- **次序**（session 风险 #10）：子复核晋升 → 三态合并；未复核 suspected 喂 `merge_sources` 只得 insufficient_evidence（`760-768` 要求 confirmed/rejected）。

### 4.2 CameraClockCalibration.alignment
```
unknown ──(锚点实测)──▶ measured ──(修正)──▶ version+1 + supersedes + 依赖结论 stale
   │                      │
   └──(用户声明共享时基)──▶ shared
```
三态无第四态（注册表）；unknown ⇒ offset_s NULL；修正零重解码（FR-019）。

### 4.3 ChildInvestigationLease
```
issued ──▶ running ──┬──▶ merged (merge_result 写回, 子图合入父)
                     ├──▶ failed (failed_ranges 进区域覆盖缺口)
                     ├──▶ late_rejected (迟到写回隔离, audit_only)
                     └──▶ cancelled (已完成观测/覆盖/成本不丢, 宪法 XII)
```
fencing 复用 `invocation._late_reason/_append_late`（`1349-1428`）+ `LateResultRejected`（`store.py:561-568`）。

### 4.4 Session scope（046 FR-006）
```
inherit（追问无附件）──▶ 继承上轮 source_ids 集合
narrow（显式缩窄）──▶ 同会话更新 scope.source_ids + evidence_policy
replace（无交集新集）──▶ 解除旧源绑定 + 清空失效帧覆盖 + 根问题归档
```
`create` 强校验 source_refs==scope.source_ids（`service.py:909-910`）；SubagentRail.authorized_source_ids 随 scope 更新（否则新邻路租约 404，session 风险 #4）。

---

## 5. 关系图

```
RegionGroup 1──N RegionGroupCamera N──1 videos(V8 camera_id/site_id/capture_time/timezone)
     │ 1
     ├──N CameraTopologyEdge (from/to camera → CameraEdge → reachability)
     └──N FusedRegionEvent 1──N RegionEventCorroboration N──1 videos
              │                         (content_hash/independence_group → 独立性计数)
              ├── CameraClockCalibration (per video → ClockOffset → SharedWindow.alignment)
              └── investigation_id → investigations(V30, parent_investigation_id/root)
                       └── ChildInvestigationLease (SubagentRail, 041 trace payload)
RegionDossier = 只读投影(FusedRegionEvent + 时间线 + 候选 + 覆盖 + 成本) → artifact + working_sets(V30)
```

## 6. 索引与迁移注意

- `region_fused_events`: idx (investigation_id, tenant_id, user_id)、(group_id)、(status, stale)。
- `region_event_corroborations`: idx (fused_event_id)、(source_video_id)。
- `camera_clock_calibrations`: idx (video_id, tenant_id, user_id)、(camera_id)。
- `region_topology_edges`: idx (group_id)、(from_camera, to_camera)。
- `region_groups`/`region_group_cameras`: idx (tenant_id, user_id, deleted_at)。
- 两端 DDL（sqlite/postgresql）同文或派生（V34 模板 `migrations.py:2338-2344`）；`_needs` 逐版本判定保证乱序安全（缺号 18/19/23/32/33 制度性容忍）。
- **不占用** V33（归 047）、V32（预留 045）；V35 仅 055。