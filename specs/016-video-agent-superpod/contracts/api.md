# API Contract: Superpod 运行与查询

**Date**: 2026-10-29 | **Spec**: [../spec.md](../spec.md) | **Schemas**: 同目录 `*.schema.json`

所有端点都挂在既有 FastAPI 应用（`src/panoptes/platform/app.py`）下，路径带 `/api` 前缀，
因此 `/api/v1/...` 别名自动生效。响应为 JSON；错误形状与平台既有契约一致
（`{error: {code, message_zh, message_en, request_id}}`）。

## 0. 通用约定

| 项 | 约定 |
|---|---|
| 鉴权 | 会话 Cookie / Bearer JWT（与 003 一致）；未登录 401 |
| 租户隔离 | 所有读写同时带 `tenant_id + user_id`；跨租户/跨用户与不存在**同形 404**，不泄露存在性 |
| 语言 | `Accept-Language` 或 `?lang=zh|en`；文案字段成对出现（`_zh` / `_en`） |
| 幂等 | `POST /runs` 支持 `Idempotency-Key` 头；同键同体返回同一 `run_id`，同键异体 409 |
| 限流 | 认证用户的媒体/产物只读 GET 豁免会话限流（既有规则）；写入按租户配额 |
| 时间 | ISO-8601 UTC（`Z`）；秒数用浮点 |
| 分页 | `?limit=&cursor=`；`limit` 默认 100、上限 500；`next_cursor` 为不透明串 |
| 禁用缓存 | 运行中详情的 `Cache-Control: no-store` |

## 1. POST /api/superpod/runs

受理一次运行。**不在请求内同步执行**；返回 202 + `run_id`，后续轮询或 SSE。

```json
{
  "media_id": "vid_...",
  "media_kind": "video",
  "mode": "scan",
  "question": "找出值得细看的时间段",
  "time_range": {"t0": 0, "t1": 3600},
  "granularity": "segment",
  "budget": {"max_calls": 400, "max_input_tokens": 2000000, "max_usd": 2.0, "deadline_s": 300},
  "index_reuse": "reuse",
  "pack": "traffic"
}
```

| 字段 | 必填 | 校验 |
|---|---|---|
| `media_id` / `video_id` | ✓ | 当前用户可读的视频或影像；否则 404（同形）。`video_id` 是兼容别名 |
| `media_kind` | ✓ | `video` / `image`；必须与媒体登记类型一致，否则 422 `media_kind_mismatch` |
| `mode` | 视频 ✓ / 图像 — | 视频：`scan` / `focus`；图像固定按 `satellite` 执行（`granularity=tile`） |
| `question` | ✓ | 1–2,000 字符 |
| `time_range` | — | `0 ≤ t0 < t1 ≤ 解码实测时长`；`image` 忽略 |
| `granularity` | — | 视频默认 `segment`；`frame` 必须带 `frame_justification`（否则 422 + 具体字段）。图像固定 `tile` |
| `detector` | — | 图像：`none` / `yolox`；YOLOX 权重缺失时 422 `capability_gap`。视频忽略 |
| `detector_conf` | — | 图像检测阈值，默认 `0.15`，范围 `0.01–1.0` |
| `vision` | — | 默认 `true`。图像 `detector=none` 且 `vision=false` 时 422（等于不扫描）；`vision=true` 但没有可用多模态档案时 422 |
| `budget` | ✓ | `max_calls ≥1`、`deadline_s ≥1`；超平台上限 422 |
| `index_reuse` | — | 默认 `reuse`；`off` 时响应带 `degradations` 预告（FR-064） |
| `pack` | — | 场景包 id；缺省用租户默认。领域判据只能来自 pack（FR-063） |

**响应 202**

```json
{"run_id": "spr_...", "task_id": "task_...", "status": "queued",
 "media_kind": "image", "media_id": "img_...", "detector": "yolox", "vision": false,
 "granularity": "tile",
 "estimated": {"calls": 0, "tiles": 320, "wall_s": null, "coverage_pct": 100},
 "possible_degradations": ["detector_unverified", "unavailable"],
 "degradations": [], "links": {"self": "/api/superpod/runs/spr_..."}}
```

**错误**：400 参数非法；401 未登录；403 配额/能力禁用；404 媒体不可读；409 幂等键冲突；
422 schema 校验失败（返回字段路径）；429 超出提交速率。

## 1a. POST /api/superpod/images

上传卫星/航拍栅格。与 `/api/videos` 分开：对象键走 `images/` 前缀，`GET /api/videos`
默认不返回图像，避免被当成视频播放。请求为 `multipart/form-data`，字段名 `file`。

| 项 | 约定 |
|---|---|
| 格式 | `.tif` / `.tiff` / `.png` / `.jpg` / `.jpeg` / `.webp` / `.bmp`；其它 422 `unsupported_image` |
| 尺寸 | 由 `PANOPTES_SUPERPOD_MAX_MEDIA_MP` 限制（默认 200MP）；超限 413 / 422 `image_unreadable` |
| 元数据 | 读取宽高/波段/仿射/CRS；只存可公开元数据，不存绝对路径与凭证 |
| 返回 | `201 {"media": {id, media_kind:"image", width, height, media_meta:{crs, affine, geo_reference, ...}}, "notes":[...]}` |

图像运行仍需调用 `POST /api/superpod/runs`（`media_kind=image`）。上传只登记资产，
不触发生成；只有受理后才创建任务与运行索引。

## 2. GET /api/superpod/runs/{run_id}

返回 [superpod-run.schema.json](./superpod-run.schema.json)。运行中 `finished_at=null`；
`index_stale=true` 表示 DB 投影落后于产物（以产物为准）。

## 3. GET /api/superpod/runs/{run_id}/tasks

分页返回 [analysis-task.schema.json](./analysis-task.schema.json) 的节点列表。

```json
{"items": [ ... ], "next_cursor": null,
 "summary": {"total": 246, "done": 240, "failed": 2, "skipped": 4, "running": 0},
 "pool": {"perception": {"size": 8, "busy": 0}, "vision": {"size": 4, "busy": 0},
          "queue_depth": 0, "stragglers": 0}}
```

`pool` 是 SC-021 的可观测面：队列深度、在飞任务、worker 利用率、straggler 比例。
运行已收尾时 `pool` 可省略。

## 4. GET /api/superpod/runs/{run_id}/coverage

返回 [coverage-ledger.schema.json](./coverage-ledger.schema.json)。`?group_by=scope|camera|tile`
只改变聚合视图，不改变条目真值；缺少某个机位时**不得**用其他机位补齐。

## 5. GET /api/superpod/runs/{run_id}/baseline

返回同预算基线对比：

```json
{"run_id": "spr_...", "baseline_kind": "serial_012",
 "metrics": {"recall_at_k": 0.72, "time_error_s": 1.8, "p50_s": 95, "p95_s": 140,
             "first_evidence_s": 40, "cost_usd": 0.83, "coverage_honesty": 1.0},
 "note_zh": "基线为同一视频、同一预算的串行路径", "note_en": "..."}
```

没有基线时 **404**，`error.code=baseline_missing`，并给出缺失的是哪一种基线（不得返回空对象冒充）。

## 6. POST /api/superpod/runs/{run_id}/cancel

幂等。已完成后调用返回 200 + 当前状态（不报错），取消中返回 202。

```json
{"run_id": "spr_...", "status": "cancelled", "kept_results": 240, "not_started": 6}
```

取消语义：停止派发新节点；在飞调用记录结果与费用；运行**不得**显示为 `succeeded`
（SC-007 / FR-034）。

## 7. GET /api/superpod/capabilities

```json
{"batching": "gateway", "pools": {"perception": 8, "vision": 4},
 "workers": [{"worker_id": "perception.segment_scan", "version": "1.0.0",
              "deterministic": true, "health": "ok", "p95_ms": 850}],
 "limits": {"max_media_mp": 200, "max_duration_s": 3600,
            "granularities": ["segment", "3s", "1s", "frame"]},
 "degraded": [{"capability": "perception.detect", "reason_zh": "...", "reason_en": "..."}]}
```

`batching` 必须如实反映实际部署（`gateway` / `adapter` / `off`），不得把未启用写成已支持
（research §4）。`workers[].health=unavailable` 时，对应能力必须在 `degraded` 里说明原因。

## 8. 对话入口

`POST /api/agent/chat` 的 `mode` 白名单增加 `superpod`。行为与 013/014 的桥一致：
先写 RunRecord（Recipe 步骤 + `task_id`），再提交队列；任务终态由 `tasks._finish` 同步。
缺 `pack`/`media_id` 时返回具体缺口与可选路径，不返回泛化拒绝（宪法 IX）。

## 9. 产物读取（复用既有路径）

- 帧/裁片/tile 图：`GET /api/artifacts/...` 受权读取；响应必须是短期地址或受权代理，
  **不得**出现本地绝对路径或永久签名 URL。
- 报告：沿用 `links.reports` 机制；superpod 只提供 `summary.json` 与引用，不新建报告栈。

## 10. 前端契约

- 阶段顺序唯一来源：`platform/derive.py` 的 `FLOW_STAGE_ORDER["superpod"]`
  （建议值：`("l0", "scan", "focus", "verify", "merge", "report")`）。前端**不得**复制一份。
- 运行中"进行中"必须对应真实在飞节点；已收尾时没有记录的阶段标 `skipped`，不是 `pending`
  （与 013/014 的解析纪律一致）。
- 缺口/降级/成本必须同屏可见，不得折叠进"详情"。
