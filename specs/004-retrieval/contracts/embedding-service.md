# Contract: Embedding Sidecar（内部服务）

**Feature**: 004-retrieval | **Status**: Draft（v2，EmbeddingGemma 2）| **Audience**: 部署/索引 worker

`services/embed/` 是**可选**的内部服务，负责加载 `google/embeddinggemma-2`（或选择性加载的子配置）并把文本/图片/视频帧/音频转成归一化向量。它不是公网 API；只允许 API/worker 通过内网访问。没有 sidecar 时可用 `PANOPTES_EMBED_BACKEND=onnx` 在进程内加载 ONNX 导出；两者必须产出同一 profile 的等价向量（同一 revision/prompt/归一化/维度）。

---

## 0. 通用

| 项 | 约定 |
|---|---|
| Base URL | `http://embed:8080`（compose 内部） |
| 认证 | `Authorization: Bearer $PANOPTES_EMBED_TOKEN`；token 只从环境注入 |
| 内容类型 | `application/json`；媒体用 base64 或对象存储引用（不传外链 URL） |
| 超时 | 单批 ≤2 s（P95）；客户端硬超时 5 s |
| 批量 | 文本 ≤64/批；图片 ≤32/批；视频帧 ≤32/批（默认 token 预算）；音频 ≤8/批 |
| 重试 | 5xx/超时可重试 1 次；4xx 不重试 |
| 日志 | 不记录原文、图片/音频字节、token；只记 profile、批大小、耗时、错误码 |
| 版本 | 响应携带 `profile_id`、`revision`、`dim`、`normalized=true`、`modalities` |
| 精度 | bf16（GPU）/ f32（CPU）；**禁 fp16** |

---

## 1. GET /health/live

```json
{"status": "ok"}
```

进程存活即可；不检查模型。

## 2. GET /health/ready

模型已加载且已启用模态 warmup 成功才 200：

```json
{
  "status": "ready",
  "profiles": [
    {
      "profile_id": "omni_v1",
      "model": "google/embeddinggemma-2",
      "revision": "…",
      "dim": 768,
      "modalities": ["text", "image", "video", "audio"],
      "encoder_config": {},
      "dtype": "bf16",
      "quantization": "none",
      "device": "cuda:0"
    }
  ]
}
```

未 ready → 503：

```json
{"error": {"code": "model_not_ready", "message": {"zh": "模型未加载", "en": "Model not loaded"}, "details": {"profile_id": "omni_v1"}}}
```

## 3. GET /capabilities

返回可用 profile、已加载模态与限制，供网关生成能力矩阵：

```json
{
  "profiles": [
    {
      "profile_id": "omni_v1",
      "model": "google/embeddinggemma-2",
      "revision": "…",
      "dim": 768,
      "mrl_dims": [512, 256, 128],
      "modalities": ["text", "image", "video", "audio"],
      "max_tokens": 8192,
      "image_tokens": 280,
      "video_frame_tokens": 140,
      "video_max_frames_per_call": 32,
      "audio_tokens_per_second": 25,
      "status": "ok"
    }
  ],
  "limits": {"text_batch": 64, "image_batch": 32, "video_frame_batch": 32, "audio_batch": 8, "max_image_bytes": 10485760}
}
```

- `modalities` 是**实际加载**的模态；未加载的模态必须从能力矩阵里标 `unavailable`，请求时返回 400 `unsupported_modality`。
- 选择性加载配置（`encoder_config`）：`omni_text_v1` = `{"vision_config": null, "audio_config": null}`（270M）；`omni_vi_v1` = `{"audio_config": null}`（440M）；`omni_v1` = `{}`（740M）。

## 4. POST /embed/text

### 请求

```json
{
  "profile_id": "omni_v1",
  "role": "query",
  "texts": ["白色面包车在路口倒车", "white van reversing at an intersection"],
  "mrl_dim": 768
}
```

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `profile_id` | string | 是 | 必须支持 text 模态 |
| `role` | `query\|document\|pattern\|report` | 是 | 决定 prompt 模板；服务端拼接，客户端不传 prompt |
| `texts` | string[] | 是 | 1–64 条；默认前缀由服务端按 role 加；单条 ≤8192 token |
| `mrl_dim` | int | 否 | 默认全维 768；必须是 profile 声明的 MRL 维度 |

### 响应

```json
{
  "profile_id": "omni_v1",
  "revision": "…",
  "dim": 768,
  "normalized": true,
  "vectors": [[0.0123, -0.0456, "…"], [0.0789, "…"]],
  "usage": {"texts": 2, "tokens": 37}
}
```

## 5. POST /embed/images

### 请求

```json
{
  "profile_id": "omni_v1",
  "images": [
    {"id": "frame_001", "b64": "/9j/4AAQSkZJRg…"},
    {"id": "frame_002", "object_key": "tenant/acme/task_01H/frames/002.jpg"}
  ],
  "soft_tokens": 280
}
```

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `images[].id` | string | 是 | 调用方记录 ID，原样返回 |
| `images[].b64` | string | 二选一 | JPEG/PNG/WebP；≤10 MB/张 |
| `images[].object_key` | string | 二选一 | 仅允许挂载根内；禁止任意 URL |
| `soft_tokens` | int | 否 | 70–1120，默认 280；降低可放入更多帧 |

### 响应

```json
{
  "profile_id": "omni_v1",
  "revision": "…",
  "dim": 768,
  "normalized": true,
  "vectors": [{"id": "frame_001", "vector": [0.01, "…"]}],
  "usage": {"images": 2, "tokens": 560}
}
```

约束：
- 图像先转 sRGB、EXIF 旋转、按处理器尺寸缩放；同一图片字节 + 同一 profile/soft_tokens → 同一向量。
- **每张图单独编码**才能得到逐帧向量；不要把多张图塞进一个输入再指望拿到多向量（一次调用返回一个向量）。
- 不落盘保存查询图片；除非显式缓存（内存/TTL）。

## 6. POST /embed/video

### 请求

```json
{
  "profile_id": "omni_v1",
  "video": {"id": "query_001", "object_key": "tenant/acme/assets/query_001.mp4"},
  "mode": "frames",
  "fps": 1,
  "max_frames": 32,
  "soft_tokens": 140
}
```

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `mode` | `frames\|native` | 是 | `frames` 返回逐帧向量（时间轴）；`native` 返回整段一个向量 |
| `fps` | number | 否 | 默认 1；`frames` 模式由调用方采样后逐帧走 `/embed/images` |
| `max_frames` | int | 否 | `native` 模式默认 32，上限受 8192 上下文约束（约 58 帧 @140 token） |
| `soft_tokens` | int | 否 | 每帧 70–1120，默认 140 |

### 响应（native）

```json
{
  "profile_id": "omni_v1",
  "revision": "…",
  "dim": 768,
  "normalized": true,
  "vectors": [{"id": "query_001", "vector": ["…"]}],
  "usage": {"frames": 32, "tokens": 4480}
}
```

### 响应（frames）

```json
{
  "profile_id": "omni_v1",
  "revision": "…",
  "dim": 768,
  "normalized": true,
  "vectors": [{"id": "query_001@t=0.0", "ts": 0.0, "vector": ["…"]}],
  "usage": {"frames": 300, "batches": 10}
}
```

- 长视频由调用方分段；`frames` 模式每帧一个向量，用于集合相似度与时刻定位。
- 视频超过单批上限由客户端分批（默认 32 帧/批）。

## 7. POST /embed/audio（P5）

### 请求

```json
{
  "profile_id": "omni_v1",
  "audios": [{"id": "clip_001", "object_key": "tenant/acme/assets/clip_001.wav"}],
  "max_tokens": 280
}
```

- 16 kHz 单声道；25 token/s；默认单条 ≤280 token（≈11.2 s），长音频由调用方分块。
- 未加载音频编码器 → 400 `unsupported_modality`。

### 响应

```json
{
  "profile_id": "omni_v1",
  "revision": "…",
  "dim": 768,
  "normalized": true,
  "vectors": [{"id": "clip_001", "vector": ["…"]}],
  "usage": {"audios": 1, "tokens": 280}
}
```

## 8. POST /embed/interleaved（可选）

支持单输入内混合文本/图片/视频/音频，返回一个联合向量（用于「带图/带音频的复合查询」或多媒体文档索引）：

```json
{
  "profile_id": "omni_v1",
  "inputs": [
    {
      "id": "doc_001",
      "text": "白色面包车倒车。<|image|> 同一车辆的近景。",
      "images": [{"b64": "…"}],
      "videos": [],
      "audios": []
    }
  ]
}
```

- 占位符顺序与媒体数组顺序一一对应；服务端校验数量匹配，不匹配 → 400 `placeholder_mismatch`。
- 交错输入共享 8192 上下文；媒体越多，能放下的文本/帧越少。

## 9. 失败与熔断

- 客户端（worker/查询层）连续 3 次 5xx/超时 → 熔断 30 s；期间能力状态 `unavailable`，不得返回随机/零向量。
- sidecar 自身模型 OOM → 降级到 CPU（若配置）或 503 `model_oom`；必须记录，不得静默。
- 批次部分失败：整批失败（不返回半批），客户端重试；避免向量与记录错位。
- NaN/Inf 向量 → 500 `invalid_vector`；不得写库。

## 10. 安全

- 只监听内网/Unix socket；compose 不暴露宿主端口。
- Bearer token 每次启动从环境读取；不写日志、不落盘。
- 模型权重只读挂载；容器 `no-new-privileges`、非 root。
- 对象存储引用只允许 `PANOPTES_EMBED_OBJECT_ROOT` 下；拒绝 `../`、绝对路径、URL。
- 请求体大小限制：文本 1 MB、图片 64 MB/批、音频 64 MB/批；超过 413。

## 11. 版本与兼容

- 响应必须带 `revision`、`dim`、`modalities`、`quantization`；客户端校验与 `embedding_profiles` 一致，不一致 → 503 `profile_mismatch`。
- 升级模型/加载档位/量化 = 新 profile + 新代际；不允许同 profile 原地换 revision。
- 回滚：切回旧 profile/代际；sidecar 可同时加载两个 profile（内存允许时），否则滚动重启。
- legacy 模式（`legacy_text_v1` + `legacy_visual_v1`）由 sidecar 暴露两个 profile；网关必须声明 `multi_space=true`，且不得把两空间分数直接比较。
