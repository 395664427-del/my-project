# Contract: 上传与媒体入库 API（056 US1）

**Spec**: FR-001–008 / SC-001 | **Research**: R1/R2/R11/R12 | **Data Model**: §2.3/2.4/3.1/3.3
**既有端点行为变更均为加法**；跨用户/不存在同形 404、租户+用户双收窄、媒体 HMAC token 口径不变。

## 1. POST /api/videos（变更）

**请求**：multipart `file`；**任意扩展名/ MIME**（服务端解码验证为唯一受理权威，FR-001）；大小 ≤ `max_upload_mb`（默认 512，管理员可调）。

**处理序（确定性，零模型调用）**：
1. 流式落 staging（1MiB 块）；超限 → 413；空文件 → 400。
2. **存储配额预检**（FR-024）：`SUM(storage_objects.size_bytes) + 本次大小 > users.storage_quota_bytes(>0)` → 413 `storage_quota_exceeded` + `quota_reject` 审计。
3. **快探**（`count_frames=False`，≤180s）：解析真实 `format_name`/`codec_name`/dims/时长回退链；`TimeoutExpired`/依赖缺失 MUST 包成结构化错误（不得裸 500）。
4. **归一化决策**（data-model §3.3）：cv2 实测 1 帧经验门 → asis / remux（`-c:v copy -movflags +faststart`，损坏音轨 `-an`）/ 转码分析副本（H.264 yuv420p）/ capability_gap / rejected。remux 后**重探**。
5. 持久化：原件对象（不可变，sha256=原件）+ 归一化/分析副本对象（kind=normalized_video|analysis_video）；`rel_path`/`storage_key` 指向分析就绪文件；**真实 MIME** 登记（禁 video/mp4 写死）。
6. 响应 201；**后台**精确 count_frames + PTS 三源校准 → 更新 n_frames/duration_s/timebases（V25）→ ingest_status=ready。

**响应 201**（公共视频视图加法字段）：
```json
{
  "id": "v_…", "name": "…", "size_bytes": 0, "sha256": "<原件哈希>",
  "content_type": "video/x-matroska",
  "source_container": "matroska,webm",
  "ingest_status": "counting",
  "audio_status": "ok",
  "provenance": { "…": "见 media-provenance.schema.json" }
}
```

**错误表（双语 i18n key，全部诚实归因）**：

| HTTP | code | 触发 |
|---|---|---|
| 400 | `upload_missing` | 空文件（既有） |
| 413 | `upload_too_large` | 超 max_upload_mb（既有） |
| 413 | `storage_quota_exceeded` | 用户存储配额（新，FR-024） |
| 422 | `video_unreadable` | 解码失败/无视频流/探测超时（既有 code，原因类别细化：undecodable/no_video_stream/probe_timeout） |
| 503 | `probe_dependency_missing` | ffprobe/ffmpeg 缺失（新，替代裸 500，C2） |

**不变量**：原件对象永不覆盖；capability_gap 是诚实终态（可播放、分析受限声明）；后台计数失败留痕不伪造；旧行 content_type='' 播放回退既有路径直至重探。

## 2. GET /api/videos（列表，加法字段）

公共视图加 `content_type/source_container/ingest_status/audio_status`；空值如实显示"未探测"（不回填）。

## 3. GET /api/videos/{id}/ingest（新，可选实现）

镜像任务 progress 模式（jsonl/轮询）；响应：
```json
{ "status": "counting|ready|capability_gap|failed",
  "provenance": { "…": "schema" },
  "n_frames": 0, "duration_s": 0.0,
  "timebase": { "timebase_id": "tb_…", "timebase_source": "measured_packet_pts", "vfr": true },
  "error": null }
```
双收窄 + 同形 404。未实现时前端经列表 ingest_status 轮询（契约允许二选一，tasks 定）。

## 4. 播放（变更）

`GET /api/videos/{id}/stream`（既有 Range 端点）：Content-Type 用登记的真实 MIME（归一化产物 video/mp4）；本地回退不再按扩展名 guess_type 误标。Range/206/HMAC token 语义不变。

## 5. 前端契约（FR-001/007）

- welcome.js/chat.js：**移除** MIME+6 扩展名门禁；拖拽与选择同口径；服务端错误双语展示。
- 全部上传入口 `accept` 显式扩展名列表（≥20 容器）+ "全部文件"提示；submit/search 已无门禁保持。
- 上传进度：既有 XHR progress 事件；大文件快探返回后显示"入库处理中"（ingest_status 轮询），不阻塞用户。
- 聊天附件上限 8 路（055 口径）不变。

## 6. 格式矩阵台账（FR-002）

`var/format_matrix/ledger.jsonl`，逐行遵 [format-matrix.schema.json](format-matrix.schema.json)；合成夹具（eval/videos 种子 × ≥20 容器/编码）+ 真实语料（videoTest 22 段 MPEG-PS + 4K VFR）；`provisional` 标记纪律；媒体不入 Git。生成脚本 `scripts/format_matrix.py`（合成+实测+台账）。