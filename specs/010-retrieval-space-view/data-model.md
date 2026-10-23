# Data Model: 检索空间视图

Phase 1 产物。本特性只新增一份派生物（投影快照），不改动 004 的索引与向量结构。

## 1. SpaceProjection（投影快照）

一份与「属主 + 编码器代际 + 索引代际」绑定的二维坐标集合。**整份可用或整份不可用**，
没有增量更新。

### 持久化（`space_projections`，migrations V5）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | TEXT PK | `proj_<tenant 尾 6>_<profile 前 8>_<generation 尾 8>`，可读优先于随机 |
| `tenant_id` | TEXT | 属主租户；与 `user_id` 一起决定可见性 |
| `user_id` | TEXT | 属主用户 |
| `profile_id` | TEXT | 编码器代际（如 `omni_v1`）；换型即失效 |
| `generation_id` | TEXT | 索引代际；重建索引即失效 |
| `algo` | TEXT | `pca64_tsne2_v1` 或 `pca2_v1`（降级） |
| `point_count` | INTEGER | 载荷里的点数 |
| `sampled` | INTEGER | 0/1；> 20,000 条时为 1 |
| `payload_json` | TEXT | 点、簇、参数、时间，见下 |
| `created_at` | TEXT | ISO 8601（本地时区带偏移） |

**唯一约束**：`(tenant_id, user_id, profile_id)`。重建是"删旧行 + 插新行"（同一事务），
不做版本累积——历史投影没有业务含义。

### 载荷（`payload_json`）

```jsonc
{
  "profile_id": "omni_v1",
  "generation_id": "gen_3932174e2ffc8ed2",
  "algo": "pca64_tsne2_v1",
  "params": {"seed": 7, "max_points": 20000, "clusters": 12},
  "point_count": 5157,
  "source_count": 5157,
  "sampled": false,
  "created_at": "2026-10-23T13:52:10+07:00",
  "clusters": [{"x": -12.4, "y": 30.1, "label": "东京街头 · Tokyo street", "n": 496, "share": 0.05}],
  "points": [
    {"record_id": 274, "x": -41.2631, "y": 12.8804, "content_type": "frame",
     "t_start": 0.5, "video_id": "v_a54ea960e092f820", "title": "东京街头 · Tokyo street",
     "content_type_code": 0}
  ]
}
```

`source_count` 与 `point_count` 不等时表示发生了抽样。`content_type_code` 在构建时按
`(source_type, content_type)` 落码：`0` 视频帧、`1` 分析关键帧、`2` 事件、`3` 报告段落、`4` 语音
（当前恒为 0 条）。只存 `content_type` 会把"分析关键帧"混进"视频帧"，图例计数就会串位。

## 2. SpacePoint（空间点）

| 字段 | 说明 |
|---|---|
| `record_id` | 指向 `index_records.id`；点击跳转与标注一致性的唯一键 |
| `x`, `y` | t-SNE 坐标，保留 4 位小数；**只用于展示** |
| `content_type` | `frame` / `event` / `report_chunk`；决定颜色与图例计数 |
| `t_start` | 来源时刻（秒）；无时刻的记录为 `null` / 0 |
| `video_id` | 来源视频；跳播放器用 |
| `title` | 「中文 · English」完整标题；前端按界面语言取一段 |

### 传输形态（`GET /api/index/space`）

点以紧凑数组下发，避免每点一个对象的键名开销：

```
[record_id, x, y, content_type_code, t_start, video_index, title_index]
```

`content_type_code`：`0` 视频帧、`1` 分析关键帧、`2` 事件、`3` 报告段落、`4` 其他/语音（当前恒为 0 条）。
`video_index` 与 `title_index` 指向响应里的 `videos[]` 与 `titles[]` 数组（字典池化）。

## 3. ClusterLabel（簇标签）

| 字段 | 规则 |
|---|---|
| `x`, `y` | 该簇坐标的**中位数**（比均值抗离群） |
| `label` | 簇内出现最多的 `title`（截断 48 字符）；取不到时为空 |
| `n` | 簇内点数 |
| `share` | 最常见标题在该簇内的占比，保留 2 位 |

簇数 `k = min(12, max(2, n // 40))`；点数不足 `k × 4` 时不产出簇标签（避免小库硬分簇）。
标签只做方向感，不是分类结果，也不参与检索。

## 4. QueryAnchor（查询落位，瞬态）

不落库、不缓存，随每次查询响应返回。

| 字段 | 规则 |
|---|---|
| `anchor` | `[x, y]`；前 30 名相似度加权质心，权重 `(cos − 0.35)³`；权重和为 0 时为 `null` |
| 语义 | **近似落位**：t-SNE 没有 out-of-sample transform，界面必须标注 |

## 5. LightingReadout（点亮读数，瞬态）

| 字段 | 规则 |
|---|---|
| `scores` | `[[record_id, round(cos × 100)], …]`，覆盖该属主在当前 profile 下有向量的全部记录 |
| `stats.max` | 最高余弦；由整数化分数（`cos × 100`）派生，故精度为 0.01 |
| `stats.p90` | 90 分位，同样由整数化分数派生 |
| `stats.margin` | `max − p90`，≥ 0 |
| `stats.count` | 参与统计的记录数 |
| `degraded` | 当前 profile 没有这批记录的向量时为 true，此时 `scores` 为空 |

亮度是**显示用派生量**，不进入本模型：`v = ((cos − p90) / max(0.06, max − p90))^1.6`。
界面必须同时展示 `stats` 的原始数值，且不得把 `v` 表述为概率或置信度。

## 6. 状态机

```
             build_space_projection.py
  (无行) ───────────────────────────────▶ ok
    │                                     │
    │ index_generation_missing             │ 索引重建 / 换编码器
    ▼                                     ▼
 missing(索引未就绪)                   stale(代际不匹配)
                                          │ 重新构建
                                          └──────────▶ ok
```

| 状态 | 触发条件 | 响应 | 界面 |
|---|---|---|---|
| `missing` · `index_generation_missing` | 租户还没有 active 代际 | 200 + 状态体 | 空态 + "先入库并建立索引" |
| `missing` · `projection_missing` | 有代际但没有快照 | 200 + 状态体 + 重建命令 | 空态 + 命令 |
| `stale` · `projection_stale` | `generation_id` 不一致 | 200 + 状态体，**不含 points** | 警告 + 命令 |
| `ok` | 三者一致 | 200 + 点云 | 渲染 |

`missing` / `stale` 一律**不返回坐标**：宁可让页面空着，也不让旧图被当成现状。

## 7. 不变量与校验

1. `point_count == len(points)`，且每个 `record_id` 在该属主的 active 记录内且已有该 profile 的向量。
2. 坐标必须有限（`isfinite`）；NaN/Inf 直接构建失败，不允许写库。
3. `source_count >= point_count`；`sampled` 为真时必须 `source_count > point_count`。
4. `stats.max >= stats.p90`，`margin = max − p90`（差 1e-4 内）。
5. `scores` 里的分数是 `[0, 100]` 整数；同一 `record_id` 只出现一次。
6. 响应**不得**包含 `vector_json`、任何密钥或可反推向量的原始分量。
7. 投影坐标不得出现在任何打分、排序、去重、阈值判定路径上（守卫测试固化）。
