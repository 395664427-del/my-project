# API Contract: 检索空间视图

Base: `/api`，认证与其他检索接口一致（会话 Cookie / API Key）。所有响应按 `Accept-Language` 协商错误文案。

## 0 · 离线构建契约（脚本 → 表）

`scripts/build_space_projection.py` 是唯一的写入方，接口只读。写入的一行必须满足：

| 约束 | 说明 |
|---|---|
| 唯一键 | `(tenant_id, user_id, profile_id)`；重建在同一事务里先删后插 |
| 代际绑定 | `generation_id` 必须是写入时的 active 代际 |
| 点数 | `point_count == len(payload.points)`，且每条记录属该属主、有该 profile 的向量 |
| 抽样 | `source_count >= point_count`；`sampled=1` 时严格大于 |
| 坐标 | 有限值，保留 4 位小数；NaN/Inf 视为构建失败 |
| 算法标识 | `pca64_tsne2_v1`，sklearn 缺失降级为 `pca2_v1`，不得混标 |

构建失败（记录不足 4 条、无 active 代际）不写库，脚本以非零码退出并给出原因。

## GET /api/index/space

返回当前账号可见内容的二维投影。**只读**：不触发回填、不写库、不编码。

### 200 · status=ok

```json
{
  "status": "ok",
  "projection": {
    "id": "proj_9b0b22_omni_v1_2ffc8ed2",
    "algo": "pca64_tsne2_v1",
    "profile_id": "omni_v1",
    "generation_id": "gen_3932174e2ffc8ed2",
    "created_at": "2026-10-23T13:52:10+07:00",
    "point_count": 4916,
    "sampled": false,
    "source_count": 4916,
    "params": {"seed": 7, "max_points": 20000, "clusters": 12}
  },
  "points": [
    [274, -41.2631, 12.8804, 0, 0.5, 17, 23]
  ],
  "titles": ["东京街头 · Tokyo street", "…"],
  "videos": ["v_a54ea960e092f820", "…"],
  "clusters": [{"x": -12.4, "y": 30.1, "label": "东京街头 · Tokyo street", "n": 496, "share": 0.05}]
}
```

`points` 每项：`[record_id, x, y, content_type, t_start, video_index, title_index]`。
`content_type`：`0` 视频帧、`1` 分析关键帧、`2` 事件、`3` 报告段落、`4` 其他/语音（当前恒为 0 条）。
`titles` 保留「中文 · English」完整形式，由前端按界面语言取一段。

### 200 · status=missing / stale

```json
{
  "status": "missing",
  "reason": "projection_missing",
  "profile_id": "omni_v1",
  "generation_id": "gen_3932174e2ffc8ed2",
  "remediation": "运行 scripts/build_space_projection.py 生成投影"
}
```

`status=stale` 额外带 `projection_generation_id`。**不返回任何旧坐标**。

### 错误

| 状态 | code | 场景 |
|---|---|---|
| 401 | `unauthorized` | 未登录 |
| 503 | `retrieval_unavailable` | 编码器不可用（投影代际无法确定） |

## POST /api/search/space

请求体与 `POST /api/search` 完全一致（`SearchRequest`）。`tenant_id`/`user_id` 出现在正文一律 400 `tenant_in_body`。

### 200 · 检索结果 + space 块

```json
{
  "hits": [ ... 与 /api/search 完全相同的命中 ... ],
  "groups": [ ... ],
  "capabilities": { ... },
  "degraded": false,
  "no_hit_reason": null,
  "space": {
    "projection_id": "proj_…",
    "algo": "pca64_tsne2_v1",
    "scores": [[274, 58], [275, 57]],
    "anchor": [-41.02, 12.31],
    "stats": {"max": 0.58, "p90": 0.45, "margin": 0.13, "count": 4916},
    "degraded": false,
    "degraded_reason": ""
  }
}
```

- `scores`：`[record_id, round(cos*100)]`，覆盖该账号可见且在当前 profile 下有向量的记录。
- `anchor`：前 30 名相似度加权质心；为空表示无法落位。
- `stats`：原始余弦的 `max / p90 / margin`，供界面如实展示（不得换算成概率）。
- `space.degraded=true`：当前 profile 没有这批记录的向量（例如刚换型未重建），
  此时 `scores` 为空，界面不得退化为"按二维距离找最近点"。

### 200 · 投影缺失/过期

与 `GET /api/index/space` 相同的 `status` 结构，**不含** `hits`。前端按状态渲染提示。

## 不变式

1. 本接口不改变 `hits` 的内容与顺序；`space` 块是纯增量字段。
2. 投影坐标在任何代码路径上都不得进入打分、排序、去重或阈值判定。
3. 两个接口都只返回请求者可见的记录；越权与不存在同形。
