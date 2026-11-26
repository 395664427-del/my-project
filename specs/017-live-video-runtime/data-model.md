# Phase 1 Data Model: 在线视频运行时

**Date**: 2026-10-31 | **Spec**: [spec.md](./spec.md) | **Plan**: [plan.md](./plan.md)

> 纪律：**全部是加法**（V18/V19，以及 2026-11-09 补充的 **V23** 四表），不改既有 `videos`/`tasks`/`alerts` 语义；
> **V23 四表**（`live_candidates` / `live_verifications` / **`live_alert_state`** / `live_runtime_metrics`；告警状态表叫 `live_alert_state`，**不得叫 `live_alerts`**——平台已有一张 `alerts` 表（V6），语义完全不同）的 DDL 目前在
> [`revisions/2026-11-09-online-execution-and-vss-three-stage.md`](./revisions/2026-11-09-online-execution-and-vss-three-stage.md) §F，
> 由任务 T123/T139 回写到本文件并与实现逐字段对账（V20=029、V21=030、V22=032 已占用）；
> 观测不落逐帧；特征按 tracklet；片段走既有 `storage_objects`。

---

## 1. 实体关系

```
Site 1───n Camera 1───1 CameraConfig（版本化：zone/line/direction/calibration）
                │ 1───1 CameraState（健康/时钟/帧率/丢帧）
                │ 1───n Tracklet ──n Crop(对象存储引用)
                │ 1───n WatchRule（常驻规则，版本化）
                └───n LiveEvent ──1 Alert ──n AlertTransition
                          │ 1───1 EvidenceClip
                          └───n CostLedger(按天/相机聚合)
```

---

## 2. 实体与字段

### 2.1 Site（站点）

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | TEXT PK | `st_<ulid>` | |
| tenant_id | TEXT FK | NOT NULL | 隔离 |
| name | TEXT | NOT NULL | 双语展示由 name_zh/name_en 扩展（可选） |
| timezone | TEXT | 默认 `Asia/Shanghai` | 事件时间展示 |
| geo_json | TEXT | `{}` | 经纬度/边界（可选） |
| created_at | TEXT | NOT NULL | ISO-8601 |

### 2.2 Camera（相机）

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | TEXT PK | `cam_<ulid>` | |
| tenant_id / site_id | TEXT | NOT NULL | 隔离 + 归属 |
| name | TEXT | NOT NULL | |
| stream_ref | TEXT | NOT NULL | **只存引用**（如 `vault://cam/xxx`），不存明文口令 |
| stream_kind | TEXT | `rtsp|hls` | |
| profile_json | TEXT | `{width,height,fps,codec,bitrate}` | 登记值，运行实测可覆盖 |
| config_version | INTEGER | 默认 1 | 每次标定变更 +1 |
| state | TEXT | `online|offline|degraded|frozen|occluded|blurred|shifted` | 冗余自 CameraState |
| last_seen_at | TEXT | | |
| created_at | TEXT | NOT NULL | |

**唯一性**：`(tenant_id, stream_ref)` 唯一——防重复登记（FR-005）。

### 2.3 CameraConfig（标定与规则参数，版本化）

| 字段 | 类型 | 说明 |
|---|---|---|
| camera_id / version | TEXT / INTEGER | 复合主键 |
| zones_json | TEXT | `[{id,name_zh,name_en,polygon[[x,y]],allowed_heading_deg?,tol_deg?}]` |
| lines_json | TEXT | `[{id,name_zh,name_en,p1,p2,allowed_dir}]`（绊线/计数线） |
| calibration_json | TEXT | `{kind:"homography|none", H:[[..]], scale_known_m?, note}` |
| thresholds_json | TEXT | 每原语阈值（`dwell.min_s` 等） |
| updated_by / updated_at | TEXT | 审计 |
| needs_recalibration | INTEGER | 镜头/位置/分辨率变化时置 1（FR-049） |

### 2.4 CameraState（运行状态，高频轻量）

| 字段 | 类型 | 说明 |
|---|---|---|
| camera_id | TEXT PK | |
| health | TEXT | 7 态之一：`online|offline|degraded|frozen|occluded|blurred|shifted`（FR-035；不含 `error`，异常归 `offline` + 原因） |
| reason_zh / reason_en | TEXT | 降级原因（双语） |
| last_frame_at | TEXT | 最后成功解码帧的墙钟 |
| clock_offset_ms | INTEGER | PTS→墙钟映射偏差；>200 告警、>1000 标"时间不可信" |
| fps_actual / drop_ratio | REAL | 实际采样率、丢帧比例 |
| decode_errors | INTEGER | 累计解码错误 |
| updated_at | TEXT | |

### 2.5 Tracklet（轨迹片段）

| 字段 | 类型 | 说明 |
|---|---|---|
| id | TEXT PK | `trk_<ulid>` |
| tenant_id / site_id / camera_id | TEXT | 隔离与归属 |
| t_start / t_end | REAL | 秒（相机时间轴） |
| class | TEXT | person/vehicle/... |
| polyline_json | TEXT | `[[t,x,y,w,h,score]]` 抽稀后（≤200 点） |
| attrs_json | TEXT | 颜色/朝向/是否携带物等（可选） |
| crops_json | TEXT | 3–5 张裁片的对象存储引用 |
| reid_vec | BLOB | 可选 512×f32；**每 tracklet 一条**，不逐帧 |
| quality | REAL | 质量分（模糊/遮挡/过小） |
| created_at | TEXT | |

索引：`(tenant_id, camera_id, t_start)`；`(tenant_id, t_end)`。

### 2.6 LiveEvent（在线事件，v5 骨架）

| 字段 | 类型 | 说明 |
|---|---|---|
| id | TEXT PK | `evt_<ulid>` |
| tenant_id / site_id / camera_id | TEXT | |
| event_type | TEXT | **开放字符串**，注册表校验 |
| capability_tier | TEXT | `auto|review|hint`（A/B/C 档） |
| label | TEXT | `event|near_miss|observation` |
| severity | TEXT | `high|medium|low` |
| t_start / t_end | REAL | |
| **evidence_state** | TEXT | **证据可信度**：`suspected|confirmed|refuted|verification-failed`（与处置生命周期**正交**，见 §3.2） |
| dedup_key | TEXT | `sha1(camera|subject_key|event_type)` |
| primitives_json | TEXT | `[{id,t_start,t_end,confidence,measurements}]` |
| subjects_json | TEXT | `[{subject_key,kind,desc_zh,desc_en,tracklet_id}]` |
| scene_json | TEXT | `{zone_id,camera_state,hour_bucket}` |
| evidence_json | TEXT | `{frames[],clip,measurements[],quotes[]}` |
| coverage_json | TEXT | `{observed_s,sampling,gaps[],unobserved[]}` |
| rule_version / model_version | TEXT | 归因 |
| timing_json | TEXT | `{t_primitive_ms,t_alert_ms,t_verify_ms}`（FR-046） |
| alert_id / claim_id | TEXT | 关联既有表（**派单唯一性落在 alerts**，见 §3.3） |
| created_at / updated_at | TEXT | |

索引：`(tenant_id, site_id, t_start DESC)`；`(tenant_id, camera_id, t_start DESC)`；`(dedup_key, t_start DESC)`。

### 2.7 Alert（告警，复用既有状态机）

| 字段 | 类型 | 说明 |
|---|---|---|
| id | TEXT PK | 既有 `alerts` 表扩展 `live_event_id` |
| severity / status | TEXT | `open|acknowledged|dispatched|reviewing|resolved|false_positive`（**6 值；`escalated` 不入枚举**，见下） |
| assignee / acked_at / resolved_at | TEXT | |
| dispatched_at / dispatched_to | TEXT | **同一 live_event 只允许一行 `dispatched`**（唯一索引，FR-026；并发以先到为准） |
| false_positive_reason | TEXT | `same_shape|legit_semantics|unclear|other`（FR-025） |
| escalated / escalation_json | INTEGER / TEXT | **升级是标记不是状态**：可与任一未结案状态并存（`{reason,count,at}`） |
| display_state | TEXT | **只读派生列**（展示/报表用），由两个转换函数同事务写；权威是 `evidence_state + status`（§3.4） |

### 2.8 EvidenceClip（证据片段）

| 字段 | 类型 | 说明 |
|---|---|---|
| id | TEXT PK | |
| event_id | TEXT FK | |
| uri | TEXT | 对象存储键（`clips/{tenant}/{camera}/{date}/{id}.mp4`） |
| sha256 | TEXT | 防篡改（FR-010） |
| t_start / t_end / fps / codec | | |
| transcode | INTEGER | 0=流拷贝，1=转码（记录参数） |
| bytes | INTEGER | 成本台账 |

### 2.9 WatchRule（常驻规则）

| 字段 | 类型 | 说明 |
|---|---|---|
| id | TEXT PK | |
| camera_id | TEXT | |
| primitive_ids_json | TEXT | 如 `["P02","P04"]` |
| params_json | TEXT | 阈值 |
| enabled | INTEGER | |
| version | INTEGER | 热更新与回滚（FR-050） |
| created_at / updated_at | TEXT | |

### 2.10 CostLedger（成本台账）

| 字段 | 类型 | 说明 |
|---|---|---|
| day / camera_id | TEXT | 复合主键 |
| observation_bytes / clip_bytes | INTEGER | 带宽与存储 |
| vlm_calls / tokens_in / tokens_out | INTEGER | 模型成本 |
| alerts / events | INTEGER | 业务量 |

### 2.11 SyncQueue（断网补传队列，边缘本地）

| 字段 | 类型 | 说明 |
|---|---|---|
| id | TEXT PK | 幂等键 = `event_id` |
| payload_json | TEXT | 事件 + 片段引用 |
| attempts | INTEGER | 退避重试 |
| next_attempt_at | TEXT | |
| state | TEXT | `pending|sent|conflict` |

---

## 3. 状态机

### 3.1 相机健康

```
offline ──(帧到达)──► online ──(遮挡>30s)──► occluded ──(恢复)──► online
                        │  ├──(冻结>60s)──► frozen ──► online
                        │  ├──(失焦)─────► blurred ──► online
                        │  ├──(偏移)─────► shifted ──► online
                        │  └──(时钟偏差>1s)─► degraded(时间不可信)
                        └──(流中断)──────► offline
```
**规则**：任何非 `online` 状态，都**抑制**该相机的"未检出"结论，并写入覆盖缺口（FR-035/047）。

### 3.2 证据状态（live_events.evidence_state）——"这条结论有多可信"

```
suspected ──(测量收口/独立证据≥2)──► confirmed
    │
    ├──(VLM 超时/失败/无证据)──────► verification-failed（进人工队列，可重试）
    └──(人审/复核判定不成立)───────► refuted（不再推送，只入库；静默期内同 dedup_key 不重复弹窗）
```
**只有 `confirmed` 可以进报告正文**；`suspected|verification-failed` 只能进"已知局限/待复核"（宪法 I）。

### 3.3 处置生命周期（alerts.status）——"人走到哪一步了"

```
open ──(值班员确认)──► acknowledged ──(派单)──► dispatched ──► reviewing ──► resolved
  │
  └──(误报)──► false_positive（必须带 reason_code：same_shape|legit_semantics|unclear|other）
```

**`escalated` 是标记不是状态**：`alerts.escalated = 1` + `escalation_json{reason,count,at}`，
可与任一**未结案**状态并存（`open|acknowledged|dispatched|reviewing`）。把它做成状态会出现
"open 和 escalated 谁覆盖谁"的伪问题。

**不变量**：`dispatched` 对同一 `live_event` **至多一行**（FR-026，唯一索引兜底，并发先到为准）。

### 3.4 两者正交 + 对外只暴露一个状态

**存储上正交**（§3.2 与 §3.3 两个字段），**读侧统一**成一个用户态短语。下表是唯一权威矩阵
（`display_state(evidence, lifecycle)`，实现见 `src/panoptes/live/states.py`）：

| 证据 \ 处置 | `open` | `acknowledged` | `dispatched` | `reviewing` | `resolved` | `false_positive` |
|---|---|---|---|---|---|---|
| `confirmed` | 已确认 · 待派单 | 已确认 · 已接单 | 已确认 · 已派单 | 已确认 · 复核中 | 已确认 · 已结案 | 已确认 · 人判误报 ⚠ |
| `suspected` | 疑似 · 待复核 | 疑似 · 已接单 | 疑似 · 已派单（未测量） | 疑似 · 复核中 | 疑似 · 已结案 | 疑似 · 误报 |
| `verification-failed` | 未复核 · 待复核 | 未复核 · 已接单 | 未复核 · 已派单（需补测） | 未复核 · 重试中 | 未复核 · 已结案（存疑） | 未复核 · 误报 |
| `refuted` | 已推翻 · 待清理 | ⛔ 不变量违例 | ⛔ 不变量违例 | ⛔ 不变量违例 | 已推翻 · 已结案 | 已推翻 · 误报 |

> **⚠ = 冲突态**：`confirmed + false_positive` 表示"测量说有接触、人判误报"。这种组合**合法但要留痕**——
> 必须写 `false_positive_reason` 并进"证据与人判冲突"审计队列，供回看与规则校准；不得静默改证据状态。

英文短语同批补（`i18n` 词条），例：`confirmed+open = "Confirmed · to dispatch"`、
`suspected+dispatched = "Suspected · dispatched (unmeasured)"`、
`verification-failed+resolved = "Unverified · closed (in doubt)"`。

**三条硬规则**：

1. **唯一写入入口**：证据状态只能经 `live/events.py::transition_evidence()` 改（仅引擎侧调用）；
   处置状态只能经 `platform/live_api.py::transition_lifecycle()` 改（仅人工动作调用）。
   其它任何位置出现 `UPDATE live_events SET evidence_state` / `UPDATE alerts SET status`，
   由 `tests/unit/test_state_write_path.py` 扫描源码直接判失败。
2. **不变量违例要炸不要吞**：`refuted` 只允许 `open|resolved|false_positive`；其余组合拒绝转换、
   写审计（`result=rejected`）并计入"状态漂移"指标，不得静默纠正。
3. **`display_state` 只读**：允许物化成列做展示/报表，但必须由上面两个转换函数**同事务**写入；
   权威永远是两字段。`scripts/recompute_display_state.py` 必须能从两字段全量重算出同一结果（幂等）。

> 判据：**证据状态回答"能不能下结论"，处置状态回答"人做到哪一步"**。
> 任何把二者合成**一个可写字段**的实现都视为不合规；合并**读**、合并**表**都可以，合并**写**不行。

### 3.5 补传

```
pending ──(成功)──► sent
   │  └──(中心已有同 ID 不同内容)──► conflict（双方保留，写 edge_sync_conflicts）
   └──(失败)──► 退避重试（指数，上限 1h），超过 7 天转 dead-letter 并上报
```

---

## 4. DDL（V18 / V19，SQLite 兼容）

```sql
-- V18 站点与相机
CREATE TABLE IF NOT EXISTS sites (
  id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, name TEXT NOT NULL,
  timezone TEXT NOT NULL DEFAULT 'Asia/Shanghai', geo_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sites_owner ON sites(tenant_id, created_at DESC);

CREATE TABLE IF NOT EXISTS cameras (
  id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, site_id TEXT NOT NULL,
  name TEXT NOT NULL, stream_ref TEXT NOT NULL, stream_kind TEXT NOT NULL DEFAULT 'rtsp',
  profile_json TEXT NOT NULL DEFAULT '{}', config_version INTEGER NOT NULL DEFAULT 1,
  state TEXT NOT NULL DEFAULT 'offline', last_seen_at TEXT, created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_cameras_stream ON cameras(tenant_id, stream_ref);
CREATE INDEX IF NOT EXISTS idx_cameras_site ON cameras(tenant_id, site_id);

CREATE TABLE IF NOT EXISTS camera_configs (
  camera_id TEXT NOT NULL, version INTEGER NOT NULL,
  zones_json TEXT NOT NULL DEFAULT '[]', lines_json TEXT NOT NULL DEFAULT '[]',
  calibration_json TEXT NOT NULL DEFAULT '{}', thresholds_json TEXT NOT NULL DEFAULT '{}',
  needs_recalibration INTEGER NOT NULL DEFAULT 0,
  updated_by TEXT NOT NULL, updated_at TEXT NOT NULL,
  PRIMARY KEY (camera_id, version)
);

CREATE TABLE IF NOT EXISTS camera_states (
  camera_id TEXT PRIMARY KEY, health TEXT NOT NULL DEFAULT 'offline',
  reason_zh TEXT NOT NULL DEFAULT '', reason_en TEXT NOT NULL DEFAULT '',
  last_frame_at TEXT, clock_offset_ms INTEGER NOT NULL DEFAULT 0,
  fps_actual REAL NOT NULL DEFAULT 0, drop_ratio REAL NOT NULL DEFAULT 0,
  decode_errors INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL
);

-- V19 轨迹、事件、规则、成本
CREATE TABLE IF NOT EXISTS tracklets (
  id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, site_id TEXT NOT NULL, camera_id TEXT NOT NULL,
  t_start REAL NOT NULL, t_end REAL NOT NULL, class TEXT NOT NULL,
  polyline_json TEXT NOT NULL DEFAULT '[]', attrs_json TEXT NOT NULL DEFAULT '{}',
  crops_json TEXT NOT NULL DEFAULT '[]', reid_vec BLOB, quality REAL NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tracklets_cam ON tracklets(tenant_id, camera_id, t_start);

CREATE TABLE IF NOT EXISTS live_events (
  id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, site_id TEXT NOT NULL, camera_id TEXT NOT NULL,
  event_type TEXT NOT NULL, capability_tier TEXT NOT NULL DEFAULT 'review',
  label TEXT NOT NULL DEFAULT 'event', severity TEXT NOT NULL DEFAULT 'medium',
  t_start REAL NOT NULL, t_end REAL NOT NULL, evidence_state TEXT NOT NULL DEFAULT 'suspected',
  dedup_key TEXT NOT NULL,
  timing_json TEXT NOT NULL DEFAULT '{}', escalation_json TEXT NOT NULL DEFAULT '{}',
  primitives_json TEXT NOT NULL DEFAULT '[]', subjects_json TEXT NOT NULL DEFAULT '[]',
  scene_json TEXT NOT NULL DEFAULT '{}', evidence_json TEXT NOT NULL DEFAULT '{}',
  coverage_json TEXT NOT NULL DEFAULT '{}',
  rule_version TEXT NOT NULL DEFAULT '', model_version TEXT NOT NULL DEFAULT '',
  alert_id TEXT, claim_id TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_owner_time ON live_events(tenant_id, site_id, t_start DESC);
CREATE INDEX IF NOT EXISTS idx_events_cam_time ON live_events(tenant_id, camera_id, t_start DESC);
CREATE INDEX IF NOT EXISTS idx_events_dedup ON live_events(dedup_key, t_start DESC);

CREATE TABLE IF NOT EXISTS evidence_clips (
  id TEXT PRIMARY KEY, event_id TEXT NOT NULL, uri TEXT NOT NULL, sha256 TEXT NOT NULL,
  t_start REAL NOT NULL, t_end REAL NOT NULL, fps REAL NOT NULL DEFAULT 0,
  codec TEXT NOT NULL DEFAULT '', transcode INTEGER NOT NULL DEFAULT 0, bytes INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_clips_event ON evidence_clips(event_id);

CREATE TABLE IF NOT EXISTS watch_rules (
  id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, camera_id TEXT NOT NULL,
  primitive_ids_json TEXT NOT NULL DEFAULT '[]', params_json TEXT NOT NULL DEFAULT '{}',
  enabled INTEGER NOT NULL DEFAULT 1, version INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cost_ledger (
  day TEXT NOT NULL, camera_id TEXT NOT NULL,
  observation_bytes INTEGER NOT NULL DEFAULT 0, clip_bytes INTEGER NOT NULL DEFAULT 0,
  vlm_calls INTEGER NOT NULL DEFAULT 0, tokens_in INTEGER NOT NULL DEFAULT 0,
  tokens_out INTEGER NOT NULL DEFAULT 0, alerts INTEGER NOT NULL DEFAULT 0,
  events INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (day, camera_id)
);

CREATE TABLE IF NOT EXISTS sync_queue (
  id TEXT PRIMARY KEY, payload_json TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
  next_attempt_at TEXT, state TEXT NOT NULL DEFAULT 'pending', created_at TEXT NOT NULL
);

-- ---------------------------------------------------------------------------
-- ---------------------------------------------------------------------------
-- V19 补口表（2026-11-09 /speckit-analyze 交叉核对后补齐：tasks 引用了但 DDL 从未定义的两张表）
-- ---------------------------------------------------------------------------

-- FR-013 1 Hz 结构化观测：每秒一行，**不存 ReID 向量**（容量纪律，FR-014）
-- 与 tracklets 的区别：tracklets 是"一段轨迹的汇总"，这里是"每秒的观测点"，供回放与对账
CREATE TABLE IF NOT EXISTS live_observations (
  observation_id     TEXT PRIMARY KEY,
  tenant_id          TEXT NOT NULL,
  user_id            TEXT NOT NULL,
  camera_id          TEXT NOT NULL,
  t_s                REAL NOT NULL,            -- 相对流起始秒
  subject_key        TEXT NOT NULL,            -- 目标键（tracklet 段内稳定，不跨相机）
  class              TEXT NOT NULL,
  bbox_json          TEXT NOT NULL,            -- [x1,y1,x2,y2]（归一化）
  velocity_json      TEXT,                     -- {vx,vy}（像素/秒，可空）
  zone_id            TEXT,
  active_primitives  TEXT NOT NULL DEFAULT '[]',
  quality            REAL NOT NULL DEFAULT 1.0,
  created_at         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_live_obs_cam_t     ON live_observations(tenant_id, user_id, camera_id, t_s);
CREATE INDEX IF NOT EXISTS idx_live_obs_subject   ON live_observations(tenant_id, camera_id, subject_key, t_s);

-- FR-019 / FR-047 覆盖缺口：断流 / 丢帧 / 未采样 / 降级抑制，**这是"没看到"的唯一合法出口**
CREATE TABLE IF NOT EXISTS coverage_gaps (
  gap_id        TEXT PRIMARY KEY,
  tenant_id     TEXT NOT NULL,
  user_id       TEXT NOT NULL,
  camera_id     TEXT NOT NULL,
  t_start_s     REAL NOT NULL,
  t_end_s       REAL NOT NULL,
  kind          TEXT NOT NULL CHECK (kind IN ('stream_down','frame_drop','not_sampled','degraded_suppressed','clock_untrusted')),
  detail_json   TEXT NOT NULL DEFAULT '{}',     -- dropout_ratio / health 状态 / 恢复时刻等
  created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_coverage_cam_t ON coverage_gaps(tenant_id, user_id, camera_id, t_start_s);

-- V19 补口表（2026-11-01 /speckit-analyze 后补齐：每条对应一个零覆盖的 MUST）
-- ---------------------------------------------------------------------------

-- FR-031 相机级权限：谁能看哪几路。camera_id='*' 表示站点内全部
CREATE TABLE IF NOT EXISTS camera_acl (
  id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, camera_id TEXT NOT NULL,
  subject_type TEXT NOT NULL DEFAULT 'user', subject_id TEXT NOT NULL,
  can_view INTEGER NOT NULL DEFAULT 1, can_configure INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_camera_acl ON camera_acl(tenant_id, camera_id, subject_type, subject_id);

-- FR-032 / SC-016 片段访问审计：谁在何时看了哪段
CREATE TABLE IF NOT EXISTS clip_access_audit (
  id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, user_id TEXT NOT NULL,
  camera_id TEXT NOT NULL DEFAULT '', event_id TEXT NOT NULL DEFAULT '', clip_id TEXT NOT NULL DEFAULT '',
  action TEXT NOT NULL DEFAULT 'view', ip TEXT NOT NULL DEFAULT '', at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_clip_audit_user ON clip_access_audit(tenant_id, user_id, at DESC);
CREATE INDEX IF NOT EXISTS idx_clip_audit_cam ON clip_access_audit(tenant_id, camera_id, at DESC);

-- FR-048 配置变更审计：操作者 / 时间 / 差异
CREATE TABLE IF NOT EXISTS config_audit (
  id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, camera_id TEXT NOT NULL,
  config_version INTEGER NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL DEFAULT 'update',
  diff_json TEXT NOT NULL DEFAULT '{}', at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_config_audit_cam ON config_audit(tenant_id, camera_id, at DESC);

-- FR-026 派单唯一性：同一 live_event 至多一行 dispatched（并发先到为准）
CREATE UNIQUE INDEX IF NOT EXISTS uq_alert_dispatch
  ON alerts(live_event_id) WHERE status = 'dispatched';

-- FR-040 崩溃恢复：进程重启后靠它恢复订阅（不要靠内存）
CREATE TABLE IF NOT EXISTS camera_subs (
  camera_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, profile TEXT NOT NULL DEFAULT 'edge',
  pid INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL DEFAULT 'subscribed',
  started_at TEXT NOT NULL, heartbeat_at TEXT NOT NULL
);

-- FR-012 磁盘水位与淘汰：静默停止写入是禁止的，所以每次淘汰都要留痕
CREATE TABLE IF NOT EXISTS disk_watermark (
  day TEXT NOT NULL, camera_id TEXT NOT NULL,
  bytes_used INTEGER NOT NULL DEFAULT 0, evicted_bytes INTEGER NOT NULL DEFAULT 0,
  evicted_clips INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL DEFAULT 'ok',
  updated_at TEXT NOT NULL, PRIMARY KEY (day, camera_id)
);

-- FR-058 数据保留期（按租户）与删除回执
CREATE TABLE IF NOT EXISTS retention_policy (
  tenant_id TEXT PRIMARY KEY, observations_days INTEGER NOT NULL DEFAULT 30,
  clips_days INTEGER NOT NULL DEFAULT 14, audit_days INTEGER NOT NULL DEFAULT 180,
  updated_by TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS deletion_receipt (
  id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, camera_id TEXT NOT NULL,
  scope TEXT NOT NULL DEFAULT 'all', rows_json TEXT NOT NULL DEFAULT '{}',
  actor TEXT NOT NULL, at TEXT NOT NULL
);
```

---

## 5. 校验规则（与 FR 对应）

| 规则 | 来源 |
|---|---|
| `stream_ref` 不得为明文口令；同租户内唯一 | FR-005/033 |
| 事件必须有 `evidence` 或 `state=verification-failed` + 原因 | FR-016 |
| `coverage_json` 必须包含 `observed_s/sampling/gaps` | FR-019 |
| `dedup_key` 必填；同键活动窗口内合并 | FR-017 |
| `config_version` 变更必须写 `updated_by/at` | FR-048 |
| 镜头/位置/分辨率变化 → `needs_recalibration=1` 并暂停自动事件 | FR-049 |
| 跨租户查询必须 404 同形 | FR-030 |
| 片段访问必须带短时令牌 | FR-033 |

---

## 6. 保留期与容量

| 数据 | 默认保留 | 依据 |
|---|---|---|
| 观测（tracklet） | 30 天（可配 7–90） | 追溯与评测 |
| 事件/告警 | 180 天 | 审计 |
| 证据片段 | 30 天（可配 7–90） | 存储成本 |
| 成本台账 | 730 天 | 对账 |
| 审计日志 | 不自动清理 | 合规 |

**容量估算**（[估算]，100 路）：tracklet ≈20 万行/天；片段 ≈10 GB/天（20 事件/路/天 × 5 MB）；
观测带宽 ≤2 KB/s/路、含裁片 ≤30 KB/s/路。
