# Contract: 区域元数据 API（`platform/regions_api.py`，新增）

**Feature**: 055 | **US**: US4（P2）/US5（P2） | **FR**: 015/016/017/018/019/024
**风格**: 沿 `investigations_api.py` 同级；FastAPI 路由前缀 `/api/regions`；所有查询 `tenant_id + user_id` 双收窄（内容表），跨用户/不存在**同形 404**（宪法租户隔离）。双语错误 `detail_zh/detail_en`。

## 端点

### 区域相机组
| 方法 | 路径 | 说明 | FR |
|---|---|---|---|
| POST | `/api/regions/groups` | 创建区域组（name_zh/en 必填，site_id 可选） | 015 |
| GET | `/api/regions/groups` | 列本人区域组（分页） | 015 |
| GET | `/api/regions/groups/{group_id}` | 读组 + 成员机位 | 015 |
| PATCH | `/api/regions/groups/{group_id}` | 改名/改 site_id（双语成对） | 015 |
| DELETE | `/api/regions/groups/{group_id}` | 软删（deleted_at） | 015 |
| POST | `/api/regions/groups/{group_id}/cameras` | 登记机位成员（camera_id + video_id 可选，video_id 须本人 404 校验） | 015 |
| DELETE | `/api/regions/groups/{group_id}/cameras/{camera_id}` | 移除成员 | 015 |

### 拓扑通行边
| 方法 | 路径 | 说明 | FR |
|---|---|---|---|
| POST | `/api/regions/groups/{group_id}/edges` | 登记边（from/to_camera, min_pass_s, max_pass_s 可选, confidence）；禁自环 422 | 018 |
| GET | `/api/regions/groups/{group_id}/edges` | 列边 | 018 |
| PATCH | `/api/regions/edges/{edge_id}` | 修正（version+1）→ 依赖结论 stale | 018/019 |
| DELETE | `/api/regions/edges/{edge_id}` | 删边 → reachability 退 unknown | 018 |
| POST | `/api/regions/reachability` | 判定跨源接力（from/to_camera, t_from_s/t_to_s/elapsed_s, group_id）→ possible/rejected/unknown + trace；复用 `camera_topology.reachability` | 018 |

### 时钟标定
| 方法 | 路径 | 说明 | FR |
|---|---|---|---|
| POST | `/api/regions/calibrations` | 登记标定（video_id, offset_source=manual/anchor, offset_s/uncertainty_s, alignment, basis_zh/en, anchor_from_ms/to_ms）；unknown⇒offset_s null 422 校验 | 016 |
| GET | `/api/regions/calibrations?video_id=` | 读标定（含 supersedes 链） | 016 |
| PATCH | `/api/regions/calibrations/{calibration_id}` | 修正（version+1, supersedes）→ 时间线/候选零重解码重算 + 依赖结论 stale | 016/019 |

### 墙钟时间线与案卷
| 方法 | 路径 | 说明 | FR |
|---|---|---|---|
| POST | `/api/regions/timeline` | 构建墙钟时间线（source_ids/group_id）→ 逐源 alignment 三态 + wall_start/end；缺 capture_time 显式 unknown 声明；经各源唯一 TimeBase | 017 |
| GET | `/api/regions/dossier/{investigation_id}` | 读区域案卷（只读投影，[region-dossier.schema.json](region-dossier.schema.json)）；双收窄 404 | 024 |
| POST | `/api/regions/fuse` | 触发确定性融合归约（investigation_id/group_id）→ 写 V35 融合事件 + 案卷 artifact；**零模型调用** | 020/021 |

## 请求/响应约束

- **创建组**：`{name_zh, name_en, site_id?, shared_timebase_id?}` → 201 `{group_id, ...}`；name 双语缺一 422。
- **登记边**：`{from_camera, to_camera, min_pass_s, max_pass_s?, confidence?}`；`min_pass_s > max_pass_s` 或自环 → 422 `invalid_topology_edge`。
- **登记标定**：`alignment="unknown"` 且 `offset_s != null` → 422 `unknown_offset_must_be_null`（未知≠0）；`measured` 缺 offset_s/uncertainty_s → 422。
- **reachability 响应**：`{verdict: possible|rejected|unknown, reason_code, trace: {offset_s, elapsed_s, edge, allowed_window}, confidence}`；未登记边 → `unknown/no_topology_edge`（非 rejected）。
- **timeline 响应**：`{items: [{source_camera_id, local_t_start/end, wall_start/end, alignment, uncertainty_s, declaration_zh/en}], unaligned_sources: [...]}`。
- **fuse 响应**：`{fused_events: [...], independent_events_kept: [...], candidates: [...], dossier_ref}`；融合事件 schema 见 [region-fusion.schema.json](region-fusion.schema.json)。
- **修正传播**：PATCH 边/标定 → 依赖 FusedRegionEvent `stale=true, version+1`（不改写历史审计，宪法 XI/XII）；零重解码（在已固化轨迹产物上重算）。

## 视频元数据（复用既有端点，不新建）

- `PATCH /api/videos/{video_id}/metadata`（`agent_api.py:2826-2841`，白名单 camera_id/site_id/capture_time/timezone）——055 打通 ingest 路径写入（R10），不再写空。
- 四列均 `TEXT NOT NULL DEFAULT ''`（V8，`migrations.py:961-966`）；capture_time 是 TEXT（ISO8601），非时间戳类型。

## 门禁

- 双收窄 404 同形（跨用户/不存在不可区分）；双语 `check_i18n.py --check` missing=0；密钥扫描 0 命中；架构门禁不得声明第二权威 Writer（经既有 repo 模式写 V35）。