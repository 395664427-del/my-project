# Phase 0 Research: 在线视频运行时

**Date**: 2026-10-31 | **Spec**: [spec.md](./spec.md) | **Plan**: [plan.md](./plan.md)

> 每条给出 **Decision / Rationale / Alternatives considered**。
> 所有数字标注口径：**[实测]** 本机或本仓验证；**[官方]** 官方文档/基准；**[估算]** 未验证。
> 依据来源：`docs/research/01–06*.md`（六份带 URL 的原始调研）与 `docs/general-video-agent/00–11`。

---

## R1 · 流接入协议：RTSP 为主、HLS 为辅，不引入 gRPC/proto

**Decision**：`live/stream.py` 支持 RTSP（主）与 HLS（辅，用于公开流与回放验证）；GB28181 通过外部
WVP-PRO + ZLMediaKit 网关转 RTSP，不自研 SIP。进程内与中心之间用 HTTP/JSON + SSE，不用 proto/gRPC。

**Rationale**：
- 单仓、单语言、单团队，gRPC 的跨语言编码收益为 0，反而多一套代码生成与版本兼容负担；
- 公开可用的真实流（Caltrans 等）**绝大多数是 HLS**，只做 RTSP 连验证都跑不起来；
- 仓库已有 pydantic + JSON Schema 契约与契约测试（`contracts.py`、`tests/contract/`），沿用即可。

**Alternatives**：proto/gRPC（多语言边缘时再上）；纯 RTSP（无法接公开流）；自研 GB28181（工程量与风险不成比例）。

---

## R2 · 解码：PyAV/ffmpeg 子进程 + 硬解优先，不用 DeepStream

**Decision**：PyAV 或 ffmpeg 子进程解码，优先 NVDEC/MPP 硬解；解码输出经 `sampler` 降采样后进入感知。

**Rationale**：
- DeepStream 的 **Python 绑定已废弃**（官方推荐 `pyservicemaker`），与 Python 团队摩擦大；
- DeepStream 的收益主要在"单机 16 路以上 + 愿意写 C/GStreamer"，我们首发 4–8 路，收益不足以抵消复杂度；
- PyAV 在 Python 栈内可控、可测、可复现。

**Alternatives**：DeepStream（>16 路时再评估）；GStreamer 自拼管线（调试成本高）；OpenCV `VideoCapture`（重连与时钟控制弱）。

---

## R3 · 环形缓冲：包级、GOP 对齐、可回捞

**Decision**：内存中保存**编码包**（默认 60 s，可配 30–120 s），按 GOP 对齐；触发时回捞"前 10–30 s + 后 10 s"，
优先流拷贝重封装，必要时硬解后重编码并记录参数。

**Rationale**（[实测] 计算）：
- 1080p **解码帧** 60 s ≈ **9–12 GB/路**（RGBA/BGR × 25 fps × 60 s），不可能常驻；
- **编码包** 60 s 在 4 Mbps 下仅 **30 MB/路**，8 Mbps 也才 60 MB；
- GOP 不对齐会导致回捞首帧花屏，证据不可用（FR-011）。

**Alternatives**：只存关键帧（信息不足）；依赖 NVR 回放（引入外部依赖、延迟不可控）；磁盘环形（慢且磨损）。

---

## R4 · 观测：1 Hz、tracklet 汇总、**不按秒传 ReID 向量**

**Decision**：观测流为 1 Hz 结构化事实（bbox/速度/朝向/区域/原语/质量分）；ReID 特征按 **tracklet** 粒度
（每 5–10 s 一次，随裁片上传）而非逐帧；常规观测流**不携带 512 维向量**。

**Rationale**（[实测] JSON 长度）：
- 无向量报文 **283 B**；加 512 维 float32 base64 后 **2 732 B**（约 10 倍）；
- 5 个目标 × 1 Hz ⇒ 1.4 KB/s（可接受） vs **13.7 KB/s**（超 2 KB/s 口径 6 倍）；
- 逐秒上传生物特征还撞 L2 合规（特征应随裁片、按 tracklet、可审计地上传）。

**Alternatives**：128 维 int8（0.85 KB/s，精度掉）；全部在边缘算完只传结果（跨镜失效）；逐帧特征（带宽与合规双输）。

---

## R5 · 事件模型：v5（开放类型 + 原语引用 + coverage）

**Decision**：新增 `models/event_v5.py`：`event_type: str`（注册表校验）+ `primitives[]` + `capability_tier`
+ `subjects[]` + `scene` + `evidence` + `coverage` + `state ∈ {suspected, confirmed, refuted, verification-failed}`。
v3 读取走 adapter，旧产物不重写。

**Rationale**：
- 现行 `EventType` 仅 4 值（collision/scratch/near_miss/abnormal_stop），抛洒物/逆行被硬映射成 `near_miss`；
- 全仓存在 3 套并行事件结构（Event v3 / 区域事件 dict / 统计台账 dict），下游要写三套适配；
- `primitives[]` 让结论可分解、可回放、可单独评测（对齐 NVIDIA VSS 的 violation→incident 分层）。

**Alternatives**：继续扩 `core_type`（每加场景改 schema）；统一到纯文本事件（失去可测量性）。

---

## R6 · VLM 裁决：走**裁片**（≈60–90 KB），切片异步

**Decision**：裁决路径 = 6 张中央凹裁片 + 结构化上下文（原语测量/区域/时段/相机状态）；证据切片
（15–30 s）**异步**上传，供人工复核与报告。

**Rationale**（[实测] 带宽计算）：
- 15 s @4 Mbps = **7.5 MB**；10 Mbps 上行需 **6.0 s**，加上推理与排队必然突破 3.5 s；
- 6 张 256×128 JPEG(q80) ≈ 60–90 KB，上行 <0.1 s，裁决 p95 可控在 2 s 内（裁片路径）。

**Alternatives**：只发切片（延迟与成本双高）；只发 1 张全帧（远距小目标看不清）；先裁决后传切片（人审无证据）。

---

## R7 · 检测器：RF-DETR（N/S/M/L），不用 YOLOv10/11

**Decision**：新增 RF-DETR 适配（N/S/M/L 四个尺寸，Apache-2.0），保留 YOLOX/D-FINE 兜底。

**Rationale**：
- RF-DETR-L COCO **56.5 AP**、T4+TensorRT FP16 单帧 **6.8 ms**；N 版 48.4 AP / 2.3 ms（[官方] 基准）；
- 现用 YOLOX-S 约 COCO 40 AP 量级，小目标召回明显吃亏；
- **许可**：Ultralytics 系（YOLOv8/v10/v11、YOLO-World）为 **AGPL-3.0**，仓库白名单禁止；RF-DETR 的
  Atto/Femto/Pico/XL/2XL 为 PML 1.0，**只能用 N/S/M/L**。

**Alternatives**：YOLOX（现用，精度低）；D-FINE（已接，11 类未验证）；RT-DETR（生态重，导出麻烦）。

---

## R8 · 姿态：RTMPose（ONNX），填补 `pose.py` 空壳

**Decision**：接入 RTMPose（Apache-2.0）做 COCO-17 关键点；先用于"翻越/坐栏/跌倒/持械手臂朝向"四类判据。

**Rationale**：
- 现 `perception/pose.py` 的 `estimate()` 直接 `return None`，等于没有姿态；
- 目标场景里"翻越护栏 / 坐护栏 / 跌倒 / 持械"都强依赖关键点；没有姿态只能靠框线索，误报高。

**Alternatives**：MMPose 全家桶（依赖重）；自研关键点（不现实）；只靠 VLM 看（远距不可靠且贵）。

---

## R9 · 传输与总线：进程内队列 + HTTP/SSE；Redis Streams 可选

**Decision**：边缘内部用进程内队列；边缘→中心用 HTTP 批量 + SSE 推送；跨机/多站点时再加 Redis Streams，
Kafka 留给多机房与 7 天以上回放。

**Rationale**：
- 4–16 路量级，DB 租约 + 进程内队列足够；每加一个中间件就多一个故障面与运维成本；
- 仓库已有 `redis` 可选依赖，升级路径平滑。

**Alternatives**：NATS/Kafka（首发过重）；纯轮询（延迟与负载都差）；WebSocket（SSE 足够，且更易穿透代理）。

---

## R10 · 存储：tracklet 而非逐帧；片段按事件落盘

**Decision**：`tracklets` 表按轨迹片段存（含 polyline/attrs/crops 引用/可选 512 维 BLOB）；不建逐帧观测表；
证据片段只在事件触发时写入对象存储。

**Rationale**（[估算] 容量）：
- 逐帧：1 路 × 10 目标 × 86 400 s = **86 万行/天/路**，100 路 = 8 600 万行/天；
- tracklet：1k–3k 条/路/天，100 路 ≈ 20 万行/天，PG 可承受；
- 片段：20 s × 2 Mbps ≈ 5 MB/事件，100 路 × 20 事件/天 ≈ 10 GB/天，需保留期策略。

**Alternatives**：时序数据库（InfluxDB 等，增加依赖）；只存事件不存轨迹（无法回溯）；全量视频上云（65 TB/月，不可行）。

---

## R11 · 前端：零构建三页；播放 MJPEG → LL-HLS → WebRTC

**Decision**：`web/duty.html`（值班台）、`web/studio.html`（Zone Studio）、`web/trajectory.html`（轨迹沙盘）均为
零构建静态页；实时预览用 **MJPEG over HTTP**（2–5 fps），回放用 **LL-HLS**；WebRTC 仅在客户要求超低延迟时引入外部 ZLMediaKit。

**Rationale**：
- 宪法硬约束：前端零构建（单文件 HTML/JS，多页化仍零构建）；
- MJPEG 20 行代码即可，适合首版验证；WebRTC 需要信令与流媒体集群，首发不划算。

**Alternatives**：Vue3/TS（违反宪法）；WebRTC 直连（复杂度高）；纯轮询截图（体验差）。

---

## R12 · 部署：同一镜像、两 profile

**Decision**：`panoptes live --profile edge|central`；edge 启本地缓存与本地告警，central 直接多路拉流写中心库；
compose 提供 `edge` / `central` 两个 profile。

**Rationale**：客户现场形态差异大（小站点盒子 vs 大站点机房），两套代码意味着两套 bug；同镜像便于压测对比。

**Alternatives**：两套代码（维护双倍）；只做边缘（大站点无法集中解码）；只做中心（小站点带宽不够）。

---

## R13 · 明确不采用（含理由）

| 不采用 | 理由 |
|---|---|
| 每路常驻 VLM | 单张 H100 上 72B 级 VLM 约 51 路（10 s 切片）[官方]；100 路全量 ≈ 20 张 H100，商业不成立 |
| proto/gRPC、Kafka、NATS | 单仓单语言、4–16 路，收益不足以抵消运维成本 |
| Qdrant / PostGIS | 现有 `index_vectors.vector_json` 足够到十万级；换库要重跑索引与评测 |
| Vue3 / TS 构建链 | 宪法禁止零构建以外的前端形态 |
| 每路 25 fps 检测 | 100 路 = 2 500 inf/s，AGX Orin 端到端 ~96 fps ⇒ 26 台盒；3–5 fps + 门控 ⇒ 1–2 台 |
| 逐秒上传 ReID 向量 | 带宽超口径 6 倍 + L2 合规风险 |
| 安全联锁（GPIO 急停） | 功能安全范畴（IEC 61508/ISO 13849），软件不能替代认证安全回路 |

---

## 未决澄清的处理（对应 spec §Clarifications）

| 问题 | 本计划的默认处理 | 何时转正 |
|---|---|---|
| Q1 硬件基线 | 先 x86 8 核功能基线，Orin NX 作第二平台；SC-010 分列阈值 | E1 实测后 |
| Q2 首发规模 | 4 路验收、8 路上限实测；100 路只作容量外推 | E1 后 |
| Q3 值班台形态 | 桌面 Web + SSE；大屏/移动后置 | 产品确认 |
| Q4 HLS | SHOULD（接公开流验证） | E1 时确认 |
| Q5 SC 阈值转正 | 全部标 `provisional`，E1/E2 回填后转正 | E2 后 |
