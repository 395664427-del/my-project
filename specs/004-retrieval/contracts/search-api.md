# Contract: 检索与索引 API（v1 草案，EmbeddingGemma 2 修订版）

**Feature**: 004-retrieval | **Status**: Draft（HTTP 落地归 003；本文定义语义与字段）

本契约只定义检索子系统的能力面。网关鉴权、限流、错误外壳、媒体签名沿用 003；冲突时以 003 为准，但字段语义以本文为准。

主编码器目标为 `google/embeddinggemma-2`：文本/图片/视频/音频在同一 768 维空间。**2026-10-23 的实际实现**是 SigLIP 2 base 224（int8 ONNX）：文本/图片/视频帧共享 768 维空间，音频未接入；`score_kind=clip_cosine_v1` 表示视觉余弦，`rrf_fused_v2` 表示词法+视觉融合，`lexical_label_v1` 是库视频场景标签的精确词法命中（如「火车站」），`lexical_v1` 是未加载视觉编码器时的诚实降级（关键词检索，不是语义相似度），并由 `degraded=true` 与 `/capabilities` 声明。
>
> **Lean P2/P3 差异**：图片查询直接传 `image_base64`（不落资产库）；视频查询的 `asset_id` 是 `/api/videos` 返回的已上传视频 id（不是 `/search/assets`）；`video_mode=native` 未实现，收到时应返回 400 `unsupported_modality`。

---

## 0. 通用约定

| 项 | 约定 |
|---|---|
| Base path | `/api/v1` |
| 认证 | JWT Cookie 或 API Key（003）；`tenant_id`/`user_id` 只从认证上下文取 |
| 语言 | `Accept-Language` 或 `?lang=zh|en`；默认跟随用户/租户 |
| 内容类型 | 请求 `application/json`；资产上传 `multipart/form-data` |
| 幂等 | `POST /search` 无副作用；`POST /assets` 可用 `Idempotency-Key`；`POST /index/reindex` 用 `(tenant, generation)` 幂等 |
| 分页 | 不透明 `cursor`；`top_k` 1–100，默认 20 |
| 超时 | 文本/图片 5 s；视频 15 s；音频 10 s；服务端硬超时 20 s |
| 错误外壳 | `{"error":{"code":"...","message":{"zh":"...","en":"..."},"details":{...},"request_id":"..."}}` |
| 越权 | 404（不泄漏存在性） |
| 审计 | 每次查询写 `search_audit`；不记录原图/原视频/原音频 |

错误码：

| HTTP | code | 含义 |
|---|---|---|
| 400 | `invalid_query` | 模态/字段组合非法 |
| 400 | `tenant_in_body` | 正文携带 `tenant_id`（禁止） |
| 400 | `unsupported_modality` | 当前部署未加载该模态编码器（如纯文本档收到图片查询） |
| 404 | `asset_not_found` | 查询资产不存在或越权 |
| 413 | `asset_too_large` | 图片 >10 MB、视频 >200 MB、音频 >50 MB |
| 422 | `query_video_undecodable` | 视频无有效帧/解码失败 |
| 422 | `query_video_too_long` | 超过 5 min 且 `truncate=false` |
| 429 | `rate_limited` | 003 限流 |
| 503 | `retrieval_unavailable` | 所有必需召回空间不可用 |
| 503 | `embedding_unavailable` | 查询编码器不可用 |
| 500 | `retrieval_internal` | 未分类错误（不得伪装为空结果） |

---

## 1. POST /api/v1/search

### 1.1 请求

```json
{
  "modality": "text",
  "text": "白色面包车在路口倒车",
  "lang": "zh",
  "targets": ["frame", "clip", "event"],
  "filters": {
    "video_ids": [],
    "task_ids": [],
    "scenario_packs": ["traffic"],
    "content_types": [],
    "time_range": {"start": "2026-10-01T00:00:00Z", "end": "2026-10-22T23:59:59Z"},
    "attributes": {"color": ["white"], "class": ["van"]},
    "source_types": ["ingest", "analysis"],
    "languages": ["zh", "en"]
  },
  "top_k": 20,
  "cursor": null,
  "explain": true,
  "diversity": "on"
}
```

字段：

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `modality` | `text\|image\|video\|audio` | 是 | `audio` 未加载 → 400 `unsupported_modality` |
| `text` | string(1–512) | `modality=text` 必填 | 自由文本；中/英 |
| `image_base64` | string | `modality=image` 必填 | 原始 base64 或 data URL；默认 ≤10 MB；只在本次查询内存编码，不落库 |
| `asset_id` | string | `modality=video` 必填 | `/api/videos` 返回的视频 id；租户内有效，越权与不存在同形 404 |
| `lang` | `zh\|en\|und` | 否 | 默认 `und`（自动检测）；非中英 → 503 `unsupported_language`（v1） |
| `targets` | array | 否 | 允许 `frame,clip,event,report_chunk,summary,track,image,video,audio_chunk`；视觉目标需视觉编码器 |
| `video_mode` | `frames\|native` | 否 | 仅 `frames` 已实现；`native` → 400 `unsupported_modality` |
| `filters` | object | 否 | 见下 |
| `top_k` | int 1–100 | 否 | 默认 20 |
| `cursor` | string | 否 | 上一页返回的 `next_cursor` |
| `explain` | bool | 否 | 默认 true；返回 `space_scores`/`basis` |
| `diversity` | `on\|off` | 否 | 默认 `on`（MMR λ=0.7） |
| `truncate` | bool | 否 | 视频查询默认 true；false 时超限返回 422 |

过滤字段：

| 字段 | 类型 | 说明 |
|---|---|---|
| `video_ids` | string[] | 限定视频；空 = 全部 |
| `task_ids` | string[] | 任务内检索；与 `source_types` 交集 |
| `scenario_packs` | string[] | 场景包 |
| `content_types` | string[] | 覆盖 `targets`（为空时用 targets） |
| `time_range` | `{start,end}` | ISO-8601；按记录 `t_start/t_end` 交集 |
| `attributes` | `{key: string[]}` | chips；AND across keys, OR within values |
| `source_types` | string[] | `ingest\|analysis\|upload\|corpus` |
| `languages` | `["zh","en"]` | 结果文本语言偏好；不影响召回语言 |

组合规则：
- `task_ids` 非空 → 只返回该任务产物；不满足则 404（任务不存在/越权）。
- `video_ids` 与 `task_ids` 同时存在 → AND。
- `attributes` 只做硬过滤；未识别的键 → 400 `invalid_filter`。
- `tenant_id`/`user_id` 出现在正文 → 400 `tenant_in_body`。

### 1.2 响应 200

```json
{
  "query_id": "6c1c2b7e-5a1d-4b7a-9d0e-2b6a8f0c9e11",
  "hits": [
    {
      "record_id": 918273,
      "content_type": "event",
      "video_id": "vid_01H...",
      "task_id": "task_01H...",
      "event_id": "evt_003",
      "report_id": "rep_01H...",
      "t_start": 12.4,
      "t_end": 16.8,
      "thumb_url": "/api/v1/media/thumb/...?token=...",
      "title": {"zh": "白色面包车倒车碰撞", "en": "White van reversing collision"},
      "snippet": {"zh": "画面左上的白色 MPV 在倒车时与后方车辆接触", "en": "The white MPV at upper-left made contact while reversing"},
      "score": 0.8123,
      "score_kind": "rrf_fused_v2",
      "score_scope": "within_query",
      "band": "strong",
      "basis": ["omni", "lexical"],
      "space_scores": {"omni": 0.71, "lexical": 0.55},
      "attributes": {"class": "van", "color": "white", "direction": "reversing"},
      "degraded": false,
      "memory_penalty": null,
      "actions": [
        {"type": "seek", "target": {"video_id": "vid_01H...", "t": 12.4}},
        {"type": "create_task", "target": {"video_id": "vid_01H...", "t_start": 12.4, "t_end": 16.8}}
      ]
    }
  ],
  "groups": [
    {
      "video_id": "vid_01H...",
      "name": {"zh": "东京街头.mp4", "en": "Tokyo street.mp4"},
      "task_id": null,
      "thumb_url": "/api/videos/vid_01H.../frames/f_000012.jpg",
      "score": 0.41,
      "score_kind": "clip_cosine_v1",
      "best_t_start": 11.0,
      "best_t_end": 15.0,
      "hit_count": 2,
      "library": true
    }
  ],
  "spaces": [
    {"space": "omni", "status": "ok", "took_ms": 42, "candidates": 100},
    {"space": "lexical", "status": "ok", "took_ms": 7, "candidates": 12},
    {"space": "attribute", "status": "ok", "took_ms": 3, "candidates": 31}
  ],
  "degraded": false,
  "freshness": {
    "indexed_at": "2026-10-22T09:31:00Z",
    "lag_s": 2.1,
    "pending_count": 0,
    "generation": 7,
    "rebuilding": false
  },
  "no_hit_reason": null,
  "suggestions": [],
  "next_cursor": "eyJzIjowLjgxMjMsInIiOjkxODI3M30"
}
```

字段语义：

| 字段 | 说明 |
|---|---|
| `score` | 融合分或 omni cosine；**不是概率**，只在本次查询内可比 |
| `score_kind` | `omni_cosine_v1`（目标统一空间）、`clip_cosine_v1`（SigLIP 2 视觉余弦）、`rrf_fused_v2`（词法+视觉融合）、`lexical_label_v1`（库视频场景标签精确命中），或 `lexical_v1`（降级：仅关键词，不是语义相似度） |
| `score_scope` | 固定 `within_query`；界面必须标注 |
| `band` | `strong/weak/below_threshold`；`below_threshold` 默认不返回 |
| `basis` | 实际贡献的空间：`omni`/`lexical`/`attribute`（legacy 代际为 `legacy_text`/`legacy_visual`） |
| `space_scores` | 各空间原始分；`omni` 为 cosine，`lexical` 为 `ts_rank_cd` |
| `memory_penalty` | 命中误报记忆时的降权信息，见 §5 |
| `actions` | `seek` / `create_task`；权限由 003/005 校验 |
| `freshness` | 索引新鲜度；`pending_count>0` 时 `degraded=true` |
| `no_hit_reason` | `no_match` / `all_below_threshold` / `filters_excluded_all` |
| `suggestions` | 放宽建议（换措辞/换模态/去 chips/扩大时间） |

### 1.3 未命中 200

```json
{
  "query_id": "...",
  "hits": [],
  "spaces": [{"space": "omni", "status": "ok", "took_ms": 35, "candidates": 0}],
  "degraded": false,
  "freshness": {"indexed_at": "...", "lag_s": 1.0, "pending_count": 0, "generation": 7, "rebuilding": false},
  "no_hit_reason": "all_below_threshold",
  "suggestions": ["尝试更通用的描述", "去掉颜色/车型条件", "改用图片或视频检索"],
  "next_cursor": null
}
```

**未命中与不可用严格区分**：不可用返回 503，不返回 200 空列表。

### 1.4 以图检索

```json
{
  "modality": "image",
  "asset_id": "asset_01H...",
  "targets": ["frame", "clip", "event"],
  "top_k": 20
}
```

- 先 `POST /search/assets` 上传图片 → 返回 `asset_id`（TTL 24 h）。
- 图片直接进入 omni 空间，与文本/视频帧同空间；`basis` 含 `omni`。
- 查询图不进入公共索引；需要「入库」时走独立接口（v2）。

### 1.5 以视频检索

```json
{
  "modality": "video",
  "asset_id": "asset_01H...",
  "video_mode": "frames",
  "targets": ["clip", "event"],
  "top_k": 20,
  "truncate": true
}
```

响应新增：

```json
{
  "query_truncation": {
    "duration_s": 312.0,
    "decoded_frames": 9360,
    "sampled_frames": 300,
    "strategy": "scene_change+uniform",
    "frame_batch_size": 32,
    "truncated": true,
    "note": {"zh": "查询视频超过 5 分钟，已按场景切分+均匀采样 300 帧，分批编码", "en": "Query video exceeded 5 minutes; sampled 300 frames and encoded in batches"}
  },
  "layers": [
    {"layer": "frames", "status": "ok", "hits": 12},
    {"layer": "native_video", "status": "skipped", "reason": "video_mode=frames", "hits": 0},
    {"layer": "event", "status": "unavailable", "reason": "query_video_not_analyzed", "hits": 0}
  ]
}
```

- `video_mode=frames`（默认）：每帧一个 omni 向量，集合相似度支持时刻定位。
- `video_mode=native`：整段向量（1 fps、≤32 帧/次），只做整段相似度。
- 事件层在查询视频未分析时不可用，不得伪造；视觉层照常返回。

### 1.6 以音频检索（P5）

```json
{
  "modality": "audio",
  "asset_id": "asset_01H...",
  "targets": ["audio_chunk", "event"],
  "top_k": 20
}
```

- 需要部署加载音频编码器；未加载 → 400 `unsupported_modality`。
- 音频 16 kHz 单声道；默认单条 ≤280 token（≈11.2 s），长音频分块。

---

## 2. POST /api/v1/search/assets

> **未实现（2026-10-23）**：Lean P2/P3 不引入查询资产库。图片用 `POST /search` 的 `image_base64`（请求内编码、不落库）；视频复用 `POST /api/videos` 上传并以 `asset_id=video_id` 查询。下列接口保留为目标契约，落地前不得对外声明可用。

`multipart/form-data`：

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `file` | binary | 是 | 图片（jpg/png/webp ≤10 MB）、视频（mp4/mov ≤200 MB）、音频（wav/mp3 ≤50 MB） |
| `kind` | `image\|video\|audio` | 是 | 与文件类型一致 |
| `ttl_s` | int | 否 | 默认 86400；最大 604800 |

响应 201：

```json
{
  "asset_id": "asset_01H...",
  "kind": "image",
  "sha256": "...",
  "width": 1280,
  "height": 720,
  "expires_at": "2026-10-23T09:00:00Z"
}
```

- 资产落租户前缀；`asset_id` 不可跨租户使用（404）。
- 视频上传时做轻量探测：无有效帧 → 422 `query_video_undecodable`。
- 音频探测：非 16 kHz/多声道 → 服务端转码或 422（策略由 003 媒体层决定）；v1 不静默重采样。

---

## 3. GET /api/v1/search/capabilities

返回当前部署的能力矩阵与空间状态；005 用它渲染入口可用性/降级提示。

```json
{
  "profiles": {
    "omni": {
      "id": "siglip2_base_patch16_224_int8_v1",
      "family": "siglip2",
      "model_id": "onnx-community/siglip2-base-patch16-224-ONNX",
      "revision": "main",
      "dimension": 768,
      "mrl_dims": [512, 256, 128],
      "modalities": ["text", "image", "video"],
      "dtype": "int8",
      "quantization": "int8",
      "semantic": true,
      "status": "ok",
      "reason": null
    }
  },
  "multi_space": false,
  "cross_modal_scores_comparable": true,
  "spaces": [
    {"space": "omni", "status": "ok", "reason": null},
    {"space": "lexical", "status": "ok", "reason": null},
    {"space": "attribute", "status": "ok", "reason": null}
  ],
  "matrix": {
    "text":  {"frame": "ok", "clip": "ok", "event": "ok", "report_chunk": "ok", "summary": "unavailable", "image": "unavailable", "video": "unavailable", "track": "unavailable", "audio_chunk": "unavailable"},
    "image": {"frame": "ok", "clip": "ok", "event": "unavailable", "report_chunk": "unavailable", "summary": "unavailable", "image": "unavailable", "video": "unavailable", "track": "unavailable", "audio_chunk": "unavailable"},
    "video": {"frame": "ok", "clip": "ok", "event": "unavailable", "report_chunk": "unavailable", "summary": "unavailable", "image": "unavailable", "video": "unavailable", "track": "unavailable", "audio_chunk": "unavailable"},
    "audio": {"frame": "unavailable", "clip": "unavailable", "event": "unavailable", "report_chunk": "unavailable", "summary": "unavailable", "image": "unavailable", "video": "unavailable", "track": "unavailable", "audio_chunk": "unavailable"}
  },
  "modes": {"text": "ok", "image": "ok", "video": "ok", "intask": "ok"},
  "freshness": {"generation": 7, "indexed_at": "...", "pending_count": 0},
  "limits": {"top_k_max": 100, "query_text_max": 512, "image_max_mb": 10, "video_max_mb": 200, "audio_max_mb": 50, "video_max_s": 300, "video_frame_batch": 16, "index_frames_max": 300}
}
```

- 未加载视觉编码器时 `omni.status=degraded`、`modes.image/video=unavailable`、`matrix.*.frame/clip=unavailable`；请求图片/视频查询返回 400 `unsupported_modality`。
- 当前实现不使用 EmbeddingGemma 2；接口必须返回真实 `model_id` 与 `quantization`，不得把 SigLIP 2 写成 `omni_v1`。
- 原生视频层、音频层未加载：`layers.native_video=unavailable`、`audio` 全 `unavailable`。
- 状态：`ok | degraded | unavailable`；`degraded` 必须带 `reason`。
- 能力矩阵是**声明**，必须与真实后端一致；契约测试比对。

---

## 4. GET /api/v1/index/status

查询参数：`task_id` / `video_id` / `tenant`（仅管理员）。

```json
{
  "task_id": "task_01H...",
  "generation": 7,
  "expected": {"events": 3, "frames": 42, "report_chunks": 8, "summaries": 1},
  "indexed": {"events": 3, "frames": 40, "report_chunks": 8, "summaries": 1},
  "pending": {"events": 0, "frames": 2, "report_chunks": 0, "summaries": 0},
  "failed": {"events": 0, "frames": 0, "report_chunks": 0, "summaries": 0},
  "last_error": null,
  "indexed_at": "2026-10-22T09:31:00Z",
  "lag_s": 2.1,
  "complete": false
}
```

- `complete = pending 全 0 AND failed 全 0`；SC-002 用它判定「零遗漏」。
- 失败必须带 `last_error`；不得把失败计为已索引。

### 4.1 任意视频入库与受权播放（2026-10-23 实现）

普通视频（街头/医院/学校/考场/工厂/影院等）不需要先跑事故分析，直接入库后即可检索：

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/v1/videos/{video_id}/index` | 入队后台抽帧+SigLIP 编码；202 `{status:"pending", outbox_id}`；需 `X-Panoptes-Client` |
| GET | `/api/v1/videos/{video_id}/index` | 返回 `expected/indexed/pending/failed/status/complete/sample_fps/embedder/semantic/last_error` |
| GET | `/api/v1/videos/{video_id}/stream` | 受权读取原视频（Range） |
| GET | `/api/v1/videos/{video_id}/frames/{name}` | 受权读取索引帧缩略图（`private, max-age=3600`） |

约束：

- 视频必须已通过 `POST /api/videos` 上传，且属于当前 `tenant_id + user_id`；越权与不存在同形 404。
- 抽帧默认 1 fps、最多 `retrieval_index_max_frames`（300）帧；长视频按 `max_frames / duration` 均匀降采样。
- 视觉编码器未加载时 `POST .../index` 返回 400 `unsupported_modality`，不得静默创建一个永远 pending 的任务。
- 删除视频时同时清理 `var/library/<tenant>/<user>/<video_id>/` 与索引记录（tombstone）。

---

## 5. 误报记忆

### 5.1 POST /api/v1/memory/false-alarms

```json
{
  "sample": {"record_id": 918273},
  "alarm_type": "artifact_reflection",
  "note": "紫色挡风玻璃反光",
  "scope": "tenant"
}
```

响应 201：

```json
{
  "id": 42,
  "status": "active",
  "scope": "tenant",
  "affected_queries": "next_query",
  "confirmed_by": "user_01H...",
  "confirmed_at": "2026-10-22T09:40:00Z"
}
```

- `scope=global` 仅平台管理员；否则 403。
- 写入后下一次查询立即生效；无需重建索引。
- `sample.record_id` 必须属于当前租户且 `content_type in (frame, clip, event)`。
- 记忆向量复用 omni 空间；legacy 代际下按 legacy 空间分别存储。

### 5.2 DELETE /api/v1/memory/false-alarms/{id}

- 软撤销；返回 204。
- 撤销后下一次查询不再降权。
- 不存在/越权 → 404。

命中响应中的 `memory_penalty`：

```json
{
  "memory_id": 42,
  "similarity": 0.91,
  "reason": {"zh": "与已确认误报相似（紫色挡风玻璃反光）", "en": "Similar to a confirmed false alarm (purple windshield reflection)"},
  "rank_penalty": 0.35,
  "does_not_hide": true
}
```

- `does_not_hide=true` 固定；降权只影响排序与提示。
- 正常事件不得被标为「非事件」（宪法 I/V）。

---

## 6. POST /api/v1/index/reindex

管理员接口；创建新代际并后台重建。

```json
{
  "profile_id": "omni_v1",
  "scope": {"tenant_id": "acme", "video_ids": []},
  "reason": "upgrade to embeddinggemma-2",
  "dry_run": false
}
```

响应 202：

```json
{
  "generation_id": 8,
  "status": "building",
  "expected_records": 104322,
  "estimated_seconds": 5400
}
```

- 幂等：同 `(profile, encoder_config, scope, reason)` 已有 `building` 代 → 返回该代，不重复建。
- `dry_run=true` 只估算，不写向量。
- 切换由后台完成；查询始终读 active，不中断。
- 失败 → `failed` + `last_error`；旧代继续服务。

---

## 7. 契约测试清单

| # | 用例 | 期望 |
|---|---|---|
| C1 | 文本查询、omni 可用 | 200，`hits` 每条有 `basis`/`space_scores`/双语 title |
| C2 | 无命中 | 200，`hits=[]`、`no_hit_reason`、`suggestions`；不是 503 |
| C3 | omni 编码器 down | 503 `retrieval_unavailable`；`spaces` 标 `unavailable`；不是空列表 |
| C4 | 视频无有效帧 | 422 `query_video_undecodable` |
| C5 | 视频超 5 min，`truncate=true` | 200 + `query_truncation.truncated=true` |
| C6 | 视频未分析 | 200 + `layers.event.status=unavailable` |
| C7 | 越权 asset | 404，不泄漏存在性 |
| C8 | 正文带 `tenant_id` | 400 `tenant_in_body` |
| C9 | 删除视频后查询 | 0 命中；缩略图 URL 失效 |
| C10 | 误报记忆生效/撤销 | 下一次查询排序变化；撤销后恢复；`does_not_hide=true` |
| C11 | 重建中查询 | 200；`freshness.rebuilding=true`；旧代结果 |
| C12 | 同一事件 ingest+analysis 两条来源 | 只出现一条（`doc_group_id` 去重） |
| C13 | 双语 title 缺失 | 契约失败（回归） |
| C14 | 索引 pending | 200 + `degraded=true` + `pending_count>0`；不是「无命中」 |
| C15 | 纯文本档（`omni_text_v1`）收到图片查询 | 400 `unsupported_modality`，不是空结果 |
| C16 | `video_mode=native` | 200 + `layers.native_video.status=ok`；`basis=["omni"]` |
| C17 | MRL dim 不一致 | 服务端拒绝（`profile_mismatch`），不得静默比较 |
| C18 | legacy 代际 | `multi_space=true`、`cross_modal_scores_comparable=false` |

---

## 8. 与 003/005/002 的边界

| 能力 | 归属 |
|---|---|
| 认证、租户、限流、错误外壳、媒体 token | 003 |
| 检索语义、空间、融合、索引、记忆 | 004 |
| 首屏/结果卡/地图/时间轴/一键转任务 | 005 |
| Skopos 工具装配与 ReAct 调用 | 002 |
| 评测 harness 与对比表 | 006 |
| 分析产物结构 | 001 |

本契约不定义前端字段映射；005 只能消费这里声明的字段，缺失能力必须显示降级，不得前端补算（005 FR-058）。
