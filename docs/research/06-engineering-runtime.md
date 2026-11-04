# 06 · 实时视频分析与视频推理 Agent：工程架构与成本/延迟现实

> 调研日期：2026-10-31。面向「Python + FastAPI + 对象存储 + 关系库 + OpenAI 兼容网关 + docker compose + 有限边缘算力」的现有系统，
> 回答一个问题：**从「上传视频文件 → 离线批处理」演进到「RTSP 多路实时流 + 云端 VLM 复核」，工程上到底要改什么、每层代价是多少、钱花在哪。**
>
> 全文数字都带来源标记，请先读下面这张图例，否则会把厂商口径当成实测。
>
> 交叉引用：`01-industry-platforms.md`（厂商与平台能力边界）、`05-prediction.md`（预测/预判的能力红线）。本篇为系列 06，只谈**运行时架构、工程取舍、成本与延迟**，不重复产品能力评测。

## 0. 结论先行（TL;DR）

1. **不要做「全量视频上云 + 全帧 VLM」。** 100 路 1080p、2 Mbps、30 天留存 ≈ **65 TB/月**、持续 **200 Mbps** 上行；把 1 fps 的全部帧送 Qwen2.5-VL-72B，仅 token 费就约 **24.8 万美元/月**（§8 测算）。这条路在成本和带宽上都不成立。
2. **唯一在成本上成立的主干是「边缘规则初筛 + 云端 VLM 复核」两级架构。** 同样 100 路，若每天只有 300 个候选事件触发 VLM，Qwen2.5-VL-72B 的月成本约 **74 美元**（不计缓存；计 20% 缓存约 60 美元），GPT-4o 约 **251 美元**（计缓存约 201 美元）——VLM 费用从「主要成本」降为「零头」，成本重心转移到**边缘盒子、上行带宽、存储与工程人力**。
3. **边缘侧的关键不是「跑多大模型」，而是「跑多低的分辨率/帧率」。** Frigate 的默认值是极好的工程锚点：检测流 5 fps、320×320 输入、录像是流拷贝不解码；官方明确写「5 fps 对绝大多数相机足够，10 fps 是推荐上限」，并给出 `detect.fps ≈ 10 ÷ 目标在画面中的秒数`。按 5 fps 规划，100 路只需约 **500 次推理/秒**，一台 AGX Orin 的 DeepStream 端到端就能跑 **96 FPS**（RT-DETR 640，官方基准），即 **约 19 路/台**。
4. **Python 团队要警惕 DeepStream 的 Python 绑定已废弃**（官方原文：Python bindings is deprecated，推荐 `pyservicemaker`）。若团队是 Python/FastAPI 主力，更现实的边缘栈是 `ffmpeg/PyAV 解码 + ONNX Runtime/TensorRT/OpenVINO/RKNN 推理 + 自己的跟踪与状态机`，DeepStream 只在「单机 16 路以上、且愿意写 C/GStreamer」时引入。
5. **国内安防项目 GB28181 是硬门槛，且它不是「另一个 RTSP」**：它是 SIP 信令 + RTP/PS 媒体的国标联网协议，涉及设备注册、目录查询、INVITE 取流、级联、NAT 穿透。工程上不要自研，直接用 **WVP-PRO + ZLMediaKit** 这类成熟组合做接入网关，把 RTSP/WebRTC 吐给分析侧。
6. **24×7 的「记忆」不能靠 VLM 逐段总结**，必须分层：L0 边缘结构化事件（全量、免费）→ L1 关键帧 + 向量索引（便宜）→ L2 小时/天级滚动摘要（文本 LLM，极便宜）→ L3 按需 VLM 深挖（贵，触发式）。学术界 2025–2026 的方向也一致：事件驱动记忆、常数内存帧打包、记忆压缩/敏感度管理（§6）。
7. **编排上，100 路量级 Redis Streams 足够，Kafka 是「多站点、跨机房回放、7 天以上保留」才需要。** NVIDIA 自己的 VSS 蓝图两者都用（Redis Streams + Kafka + Elasticsearch），可作为「大厂也这么堆」的参考。
8. **延迟现实**：边缘 5 fps 栅格（≤200 ms）+ 推理 3–15 ms + 状态机确认 0.5–3 s + 事件后录 5–10 s + 上传 1–3 s + VLM 5–15 s ⇒ **端到端 p50 约 12–30 s，p95 约 60 s**。这适合「复核/告警/报告」，不适合「防撞/急停」类硬实时。

### 图例（全文通用）

| 标记 | 含义 |
|---|---|
| 【官方】 | 厂商/项目官方文档或官方基准页面的原话或原数 |
| 【实测】 | 第三方或社区在真实硬件上测得的数字（本文档引用时注明来源） |
| 【测算】 | 本报告按公式推算，公式与假设写在正文 |
| 【假设】 | 没有公开数据、为建模必须设定的参数，明确标注供替换 |
| 【未复核】 | 广为流传但本次未能取得官方页面验证，使用时需谨慎 |

---

## 1. 现状与目标：差的不是模型，是「运行时」

当前系统是「上传文件 → 离线 P0–P6 批处理」：任务队列（DB 租约）、子进程引擎、对象存储产物、逐笔 LLM 台账都已具备（`platform/tasks.py`、`platform/storage.py`、`llm_calls.jsonl`）。这套东西的价值在于**可审计、可重跑、可计费**，演进到实时流时**不应该丢掉**，而应该把它下沉为「事件级任务」。

实时化真正新增的是四件事：

1. **常驻接入进程**（7×24 拉流、断线重连、时间戳归一），它和「一次性任务」的生命周期模型完全不同；
2. **边缘侧推理与规则**（不能每帧都上云）；
3. **事件对象**（有开始/结束、有证据帧、有轨迹、有去重键），替代「一个视频文件 = 一个任务」；
4. **成本与限流的常驻约束**（VLM 调用是运营成本，不是一次性任务成本）。

一个可以直接落地的目标形态（本文后续逐层展开）：

```
┌────────────────────────── 站点 / 边缘（docker compose, profile=edge）──────────────────────────┐
│                                                                                              │
│  [相机/ NVR] --RTSP/GB28181--> [接入网关 go2rtc | MediaMTX | ZLMediaKit+WVP]                  │
│         │                              │  (单连接复用、转封装、WebRTC 预览)                   │
│         │                              ▼                                                     │
│         │                     [帧源: ffmpeg/PyAV 子进程, 子码流 640×360 @5fps]                 │
│         │                              ▼                                                     │
│         │                     [L1 感知: YOLO(ONNX/TensorRT/OpenVINO/RKNN) + 跟踪 + 规则状态机] │
│         │                              ▼                                                     │
│         │                     [事件封装: 证据帧 + 前/后 5–10s 短片 + 结构化 JSON + 去重键]      │
│         │                              ▼                                                     │
│         └───────────────────> [边缘 Agent: FastAPI(同仓库) + 本地队列 + store-and-forward]      │
│                                        │  MQTT/HTTPS(断网缓存, 恢复重放, 幂等)                 │
└────────────────────────────────────────┼─────────────────────────────────────────────────────┘
                                         ▼
┌────────────────────────────── 云端（docker compose, profile=cloud）───────────────────────────┐
│  [FastAPI 控制面] ── 鉴权/租户/配额/限流 ── [事件入库 Postgres] ── [对象存储: 证据帧/短片]        │
│         │                                        │                                            │
│         ▼                                        ▼                                            │
│  [编排: Redis Streams(v1) / Kafka(多站点)] --> [L4 复核 Worker: 选帧 → VLM 结构化裁决]          │
│         │                                        │   OpenAI 兼容网关（多模型分级/重试/计费）    │
│         ▼                                        ▼                                            │
│  [L5 记忆: 事件索引 + 关键帧向量(pgvector) + 滚动摘要] <── [L6 Agent 深挖/报告/证据链]           │
│         │                                                                                     │
│         └──> [可观测: 每阶段耗时/成本/确认率/误报率/回放/灰度]                                  │
└───────────────────────────────────────────────────────────────────────────────────────────────┘
```

**文字版数据流**：相机 → 接入网关（协议归一为本地 RTSP/WebRTC）→ 低分辨率子码流解码（5 fps）→ 边缘检测/跟踪/规则 → 事件（含证据）→ 边缘 Agent 缓冲与上送 → 云端事件库 + 对象存储 → 复核队列 → VLM 结构化裁决 → 记忆/索引/报告 → 人工复核与运营指标回灌。

---

## 2. 实时视频接入层

### 2.1 协议矩阵（选型先看这张表）

| 协议 | 典型用途 | 延迟量级 | 工程要点 | 本项目建议 |
|---|---|---|---|---|
| **RTSP**（RFC 2326 / 7826） | 绝大多数 IPC/NVR 的取流事实标准 | 0.5–3 s（受缓冲影响） | 只是**控制协议**，媒体走 RTP；TCP interleaved 可穿 NAT；`DESCRIBE/SETUP/PLAY` 后需处理 `OPTIONS` 心跳与 `TEARDOWN` | **主接入方式**，优先 TCP |
| **RTMP** | 推流（OBS/编码器）、部分旧设备 | 1–5 s | 基于 TCP，包内时间戳；浏览器已不支持 Flash，但服务端仍常用 | 仅用于「推流接入」，不做设备侧主通道 |
| **GB/T 28181** | 中国安防联网、公安/政府项目强制项 | 1–3 s（PS 封装 + 抖动缓冲） | SIP 信令（注册/目录/INVITE/PTZ）+ RTP 承载 **MPEG-PS**；涉及设备编码、域/子域、级联、NAT | **必须支持**，用 WVP + ZLMediaKit，不自研 |
| **ONVIF** | 设备发现/能力查询/配置/PTZ，Profile S/T 取流 | 取决于底层 RTSP | WS-Discovery 发现；Profile S = 基础视频流 + PTZ；Profile T = 高级流；**Profile M = 元数据/分析事件**（可走 MQTT） | 用于**设备管理与元数据**，不替代 RTSP |
| **WebRTC** | 浏览器低延迟预览、值班坐席 | 0.2–1 s | SRTP/UDP，NACK/FEC；需要 STUN/TURN；服务端常用 WHEP | **只用于人看**，不作为分析取流主通道 |
| **SRT** | 弱网/跨公网回传（多站点汇聚） | 默认缓冲 **120 ms**（`SRTO_LATENCY` 默认值）【官方】 | ARQ 重传、AES 加密、可配置 latency；适合「站点→云」的稳定回传 | 跨公网回传可选，站内不用 |

**几个必须写进设计文档的细节：**

- **RTSP 的 TCP/UDP 取舍**：UDP 丢包会导致解码花屏与 PTS 跳变；TCP interleaved 更稳但增加延迟。边缘分析场景优先 TCP，并在 `ffmpeg` 侧显式指定 `-rtsp_transport tcp`。FFmpeg 协议文档里与断流相关的是 `rw_timeout`（读写超时，微秒）与 `timeout`（套接字 I/O 超时）【官方】。
- **GB28181 的「PS 封装」是最大的工程坑**：RTP 负载是 MPEG-PS，需要先解 PS 再解 H.264/H.265；时间戳来自 PS 的 PTS/DTS，和 SIP 会话时间不是一回事。自研 PS 解析器是纯粹的负收益，直接用 ZLMediaKit（README 明确列出支持 `GB28181`，并与 RTSP/RTMP/WebRTC 互转）【官方】。
- **GB28181 生态**：WVP-PRO 的定位是「基于 GB28181-2016、部标 808/1078 的开箱即用网络视频平台，支持 NAT 穿透、海康/大华/宇视接入、国标级联」【官方】。这基本覆盖了国内项目 80% 的接入需求；剩下 20% 是厂商私有扩展（预置位、报警订阅、设备目录变更），需要按项目补。注意版本：**2016 版仍是大量在网设备的口径，2022 版逐步替换**，接入层要同时兼容。SIP 默认 5060 是行业惯例，**媒体端口段由平台配置**（常见 30000–30500），防火墙必须按实际配置放行，否则表现为「注册成功但无画面」【工程惯例】。
- **ONVIF Profile M 值得单独利用**：它定义了「分析配置 + 元数据查询 + 元数据流（含 MQTT 事件）」【官方】。如果相机本身带人形/车辆检测，直接订阅它的元数据，可以让边缘盒子**少跑一遍检测**——这是最便宜的算力节省。
- **SRT 的 120 ms 是「最小接收缓冲」，不是端到端延迟**；实际端到端 = 编码 + 网络 + 缓冲 + 解码，跨公网一般 0.3–1 s【假设/经验】。SRT 的价值在弱网抗丢包，不在于低延迟。

### 2.2 媒体栈：GStreamer vs ffmpeg vs PyAV

| 维度 | GStreamer | ffmpeg（CLI/子进程） | PyAV |
|---|---|---|---|
| 定位 | 插件化**图**框架，可零拷贝、可硬件加速 | 全能瑞士军刀，转封装/转码/协议最全 | FFmpeg 的 Python 绑定，直接拿 `Frame`（NumPy） |
| 延迟/吞吐 | 最好（NVMM 零拷贝、`nvstreammux` 批处理） | 好（C 实现，进程内无 Python 开销） | 中（每帧 Python 对象/拷贝开销） |
| 开发效率（Python 团队） | 低（Gst-Python 学习曲线陡） | 高（命令行 + 解析 stderr/进度） | 高（帧级 API 自然） |
| 故障隔离 | 差（一个 pipeline 崩了整进程） | **好**（每路一个子进程，崩了只影响一路） | 差（同进程） |
| 适用 | 边缘高密度、DeepStream | 接入/转封装/录制/低帧率抽帧 | 需要逐帧算法、控制面 |
| 备注 | DeepStream 就是 GStreamer 图 | PyAV 官方直言：「如果 ffmpeg 命令能搞定，PyAV 更可能是障碍而不是帮助」【官方】 | 适合 5 fps 级抽帧，不适合 30 fps 全量 |

**推荐组合（贴合本仓库约束）：**

- **接入与转封装**：`go2rtc`/`MediaMTX` 或 `ZLMediaKit` 做「一相机一连接」的复用与协议互转；分析侧从本地 RTSP 拉子码流，避免每个消费者直连相机（多数 IPC 只允许 2–6 个并发 RTSP 会话，这是现场最常见的「第 5 路黑屏」原因，属工程经验值）。
- **解码**：每路一个 **ffmpeg 子进程**（或一个进程内 PyAV，但要有崩溃重启），输出 `rawvideo` 到管道或按 5 fps 抽帧后交给推理；**只解子码流**，主码流只做录制的流拷贝（`-c copy`）。
- **高密度场景**（单机 >16 路或需要 batch 推理）：再引入 DeepStream（§3.3）。

### 2.3 断流重连、时间戳/PTS、多路复用

**断流重连（必须有状态机，不能靠 `while True: restart()`）：**

```
CONNECTING --ok--> STREAMING --no frame > 3s--> DEGRADED --retry--> CONNECTING
     ^                                              |
     +----------- backoff 1,2,4,8,16,30s + jitter ---+
```

- 判定「断流」不要只看进程退出：RTSP 可能「连接还在但没帧」。用**最后一帧的接收墙钟时间**做 watchdog（>3 s 无帧 → 重启）。
- 重连必须带**指数退避 + 抖动**，否则 100 路同时断网会把接入网关打爆（惊群）。
- 重连失败要落「相机不可用」的**明确状态**，绝不能在报告里写成「未检出事件」——这与本仓库「诚实降级」的宪法条款一致。
- 记录**重连次数/累计不可用时长**，作为数据质量指标进入可观测性（§9）。

**PTS/时间戳：**

- 媒体时间轴（PTS，90 kHz）与墙钟时间必须**双写**：`media_pts`、`ingest_wall_clock`、`camera_clock_offset`。
- 处理三类异常：① PTS 回绕（33 bit 约 26.5 小时）；② 相机重启导致 PTS 归零（用「PTS 跳变 > 5 s 且伴随关键帧」判定）；③ 长期漂移（每小时比对墙钟，>2 s 记 drift 告警）。
- 事件时间以**墙钟**为准（人要看「几点几分」），检索/回放以**媒体时间**为准（帧定位）。两者映射关系存事件表。
- 抽帧不要用「每 N 帧取一帧」（变帧率下会漂），用 `fps` 滤镜或按 PTS 取「每 200 ms 最近帧」。

**多路复用：**

- 一路相机 = 一个 decoder + 一个 ring buffer（保留最近 10–15 s），事件触发时从 ring buffer 取「事件前 5 s」——这是「事前证据」的唯一低成本做法。
- 多路共享一个推理进程时用**批处理**（batch=4–8）提升吞吐，但 batch 会引入额外延迟（等齐批次）；5 fps 场景下 batch=4 的等待上限 200 ms，可接受。
- 对外只暴露一个本地 RTSP/HTTP-FLV 地址给 Web 预览，避免前端直连相机（鉴权、跨域、并发都会炸）。

---

## 3. 边缘推理层

### 3.1 算力平台对比（先看「能跑多少路」，而不是 TOPS）

| 平台 | 官方算力口径 | 实测/公开推理时延 | 功耗 | 适合 |
|---|---|---|---|---|
| **Jetson AGX Orin 64GB** | 275 TOPS【官方】 | YOLO26n 640：TensorRT FP16 **2.62 ms**、INT8 **2.30 ms**；DeepStream 端到端 RT-DETR 640 **96 FPS**、Peoplenet **147 FPS**【实测/官方基准】 | 15–60 W | 15–25 路/台（5 fps 检测） |
| **Jetson Orin NX 16GB** | 最高 157 TOPS【官方】 | YOLO26n 640：FP16 **4.13 ms**、INT8 **3.49 ms**【实测】 | 10–25 W | 8–16 路/台 |
| **Jetson Orin Nano Super 8GB** | 67 TOPS【官方】 | YOLO26n 640：FP16 **4.57 ms**、INT8 **3.80 ms**；NVDEC 约 **11×1080p30** 解码（Orin NX/Nano 档）【官方】 | 7–25 W | 6–12 路/台（子码流） |
| **Intel OpenVINO**（N100/iGPU/Arc） | 无统一 TOPS 口径 | Frigate 实测：N100 YOLOv9s-320 **30 ms**；Arc A310 YOLOv9t-320 **7 ms**、s-320 **8 ms**【实测】 | 6–75 W | 4–12 路/台（N100 级） |
| **RK3588** | NPU 6 TOPS（3 核，INT8）【未复核】 | Frigate 实测（3 NPU 核）：yolox_nano **14 ms**、yolox_tiny **18 ms**、yolov9-t **35 ms**【实测】 | 5–15 W | 4–8 路/台 |
| **Hailo-8 / 8L** | 26 / 13 TOPS【未复核】 | Frigate 实测：YOLOv6n **6–7 ms** / **10–11 ms**；SSD-MobileNetV1 **~6 ms** / **~10 ms**【实测】 | ~2.5 W（模组）【未复核】 | 8–20 路/台（配 x86 主机） |

> 读表注意：Ultralytics 的 ms 是**单图、640 输入、不含前后处理**【官方注明】；DeepStream 的 FPS 是**端到端**（含解码/批处理/跟踪，关闭 OSD）【官方】。两者不能直接相除。

### 3.2 换算成「100 路 1080p 需要几台盒子」

【测算】假设检测 5 fps/路（Frigate 默认值），100 路 = **500 次推理/秒**：

| 平台 | 裸推理上限（1/ms） | 端到端折损【假设 3–5×】 | 可支撑路数（5 fps） | 100 路需要 |
|---|---|---|---|---|
| AGX Orin（YOLO26n FP16） | 382 FPS | 76–127 FPS | 15–25 路 | 4–7 台 |
| AGX Orin（DeepStream RT-DETR 实测 96 FPS） | — | 96 FPS | **19 路** | **5–6 台** |
| Orin NX 16GB | 242 FPS | 48–80 FPS | 10–16 路 | 7–10 台 |
| Orin Nano Super | 219 FPS | 44–73 FPS | 9–15 路（受 NVDEC 11 路上限约束取 9–11） | 9–12 台 |
| RK3588（yolox_nano 14 ms） | 71 FPS | 24–36 FPS | 5–7 路 | 15–20 台 |
| x86 + Hailo-8（6.5 ms） | 154 FPS | 50–77 FPS | 10–15 路 | 7–10 台 |

**结论**：100 路 1080p、5 fps 检测，**8–12 台 Orin Nano/NX 级盒子**是合理起点；若只做「人形/车辆」这类轻模型，RK3588 也能到 15–20 台但单台路数低、运维点位多。**不要按 TOPS 采购**，按「目标模型的实测 ms × 目标 fps × 路数」倒推。

> **如果预算只允许 1 fps 检测**：算力需求直接降到 1/5（100 路 = 100 次推理/秒，2–3 台盒子即可），但代价是「横穿画面 <2 秒的目标」会漏——Frigate 的原话是「1 秒内横穿全画面的目标，在任何可实践帧率下都追不稳，应该改机位而不是提帧率」【官方】。**1 fps 适合「停留/徘徊/区域闯入」类场景，不适合「快速横穿/抛物」类场景。**

### 3.3 DeepStream + Triton：能力很强，但和 Python 团队有摩擦

DeepStream 的本质是 **GStreamer 图 + 硬件插件**：`nvvideo4linux2`（NVDEC 解码）→ `nvstreammux`（批处理）→ `nvinfer`（TensorRT）/`nvinferserver`（Triton）→ `nvtracker` → `nvmsgconv`/`nvmsgbroker`（Kafka/MQTT/AMQP）【官方】。官方称有 20+ 硬件加速插件、插件间零拷贝【官方】。

优点：
- 单机高密度（AGX Orin 上 RT-DETR 640 端到端 96 FPS）；
- 元数据直接进 Kafka/MQTT，天然适配「边缘→云」；
- 支持多路 RTSP 输入、动态增删流、RTSP out。

坑：
- **Python 绑定已废弃**（官方原文：`DeepStream Python bindings is deprecated. Usage of pyservicemaker instead of python bindings is recommended.`）【官方】。用 Python 写 DeepStream 应用等于逆着官方路线走。
- 排障难：GStreamer 的 `GST_DEBUG` 日志 + 插件状态机，和 FastAPI 的调试体验是两个世界。
- 与「子进程任务模型」不兼容：DeepStream 是常驻 pipeline，不是「跑一次退出」。

**给本仓库的建议**：
- **P0（现在）**：不引入 DeepStream。用 `ffmpeg 子进程抽帧 + ONNX Runtime/TensorRT Python API`，每路一个 worker 进程，复用现有子进程隔离与任务台账。
- **P1（单站 >16 路或客户指定 NVIDIA）**：用 `deepstream-app` 的 **YAML 配置**跑检测，元数据走 `nvmsgbroker` 到 MQTT/Kafka，Python 侧只消费元数据 + 按需取帧。这样既拿到性能，又不碰废弃的 Python 绑定。
- **Triton 的定位**：多模型/多版本/动态 batching 的**服务化**方案，适合云端或「一台盒子跑多种模型」；单模型边缘场景直接用 TensorRT runtime 更简单。

### 3.4 量化：FP16 几乎免费，INT8 要按场景验

Ultralytics 官方在 Jetson 上的 YOLO26n 基准（640 输入，mAP50-95）【实测】：

| 平台 | FP32 | FP16 | INT8 | INT8 相对 FP16 精度 |
|---|---|---|---|---|
| AGX Orin 64GB | 4.18 ms / 0.477 | **2.62 ms / 0.479** | **2.30 ms / 0.464** | **−3.1%** |
| Orin NX 16GB | 7.01 ms / 0.477 | 4.13 ms / 0.479 | 3.49 ms / 0.449 | **−6.3%** |
| Orin Nano Super | 7.53 ms / 0.477 | 4.57 ms / 0.480 | 3.80 ms / 0.449 | **−6.5%** |

结论：
- **FP16 是默认选项**：速度 1.4–1.7×，精度基本不掉（甚至略高，属噪声）。
- **INT8 只在「召回优先且可接受漏检」的场景用**：小目标（远处行人、车牌）掉点更明显；必须用**目标场景的校准集**（不是 COCO）做 PTQ，并在验收集上比对召回而不是只看 mAP。
- **不要用「INT8 提速 2×」做容量规划**：真实端到端受解码/前后处理/跟踪限制，INT8 带来的整体提升通常只有 10–30%【测算】。

### 3.5 边缘-云分工原则

| 放在边缘 | 放在云端 |
|---|---|
| 解码、抽帧、运动检测 | VLM 语义复核/描述/报告 |
| 目标检测/跟踪/规则状态机 | 跨相机/跨时间的关联与检索 |
| 事件切片、证据帧、去重 | 长时记忆、向量索引、摘要 |
| 本地录像（NVR 保留 7–30 天） | 事件级证据留存（30–180 天） |
| 断网缓冲、恢复重放 | 模型灰度、A/B、计费 |

**判据**：**每秒钟都要做的事放边缘，每个事件只做一次的事放云端。** 视频帧是「每秒」的，VLM 是「每事件」的。

---

## 4. 视频分析框架与开源边界

### 4.1 NVIDIA Metropolis / VSS blueprint：官方给的「标准答案」

VSS（Video Search and Summarization）是 NVIDIA 的参考架构，仓库自述为「GPU 加速的视频分析 agent 参考架构，支持实时告警复核、视觉问答、自动报告」，使用 Cosmos/Nemotron 类 VLM/LLM + RAG + NIM 微服务【官方】。

其分层（官方 README）：
1. **Real-time video intelligence**：`rt-cv`（2D 检测+跟踪）、`rt-cv-3d`（RT-DETR + 多视角 3D 跟踪）、`rt-vlm`（直播流密集描述/事件）、`rt-embed`（视频/图/文向量），结果发到 **message broker**；
2. **Downstream analytics**：把检测元数据加工成轨迹、incident、**verified alerts**（VLM 复核告警，明确以「降低误报」为目标）；
3. **Agent / offline**：MCP 工具化的搜索、问答、长视频摘要（LVS）、片段检索；
4. 数据面用 **Redis Streams + Kafka + Elasticsearch**，模型服务用 **NIM**，部署用 Docker Compose/Helm【官方】。

**硬件门槛（这是最值得引用的现实）**：官方列出的「已验证/已测试」平台是 **H100、GB300、RTX PRO 6000 Blackwell、L40S、RTX PRO 4500、DGX Spark、IGX Thor、AGX Thor**；未验证的 GPU 走「OTHER」实验配置【官方】。开发档位从 1 张到 4 张 GPU 不等（告警档需要额外 GPU 跑 VLM，搜索档至少要 2 张）【官方】。这不是「一个普通边缘盒子顺手就能跑」的东西。

**对我们的启示**（而不是照抄）：
- 分层（CV 元数据 → 事件 → VLM 复核 → agent）是对的，和本文推荐一致；
- 它把「VLM 复核告警」做成独立微服务，说明**复核是独立可替换的一层**，不该和检测耦合；
- 它的 GPU 需求说明：**云端 VLM 用 API 比自建 NIM 更现实**，除非日均调用量足够大（§8.4 盈亏平衡）。

### 4.2 DeepStream reference apps 与 Video Analytics Serving

- **deepstream-app**：官方端到端参考应用，YAML 配置源数量/模型/跟踪器/输出（屏幕、文件、RTSP），性能基准就是用它跑的【官方】。
- **deepstream-test1–test5**：test1 单路检测，test2 级联二级分类，test3 多路，test4 IoT（msgbroker），test5 更完整的消息与云端联动【官方】。学习路径清晰。
- **Intel Video Analytics Serving（VAS）**：曾经是「GStreamer + OpenVINO Model Server」的容器化分析服务；本次抓取其 GitHub 仓库返回 **404**（仓库不可达，可能是迁移或归档）【实测/2026-10-31】。无论原因如何，**新项目不应把它作为起点**；OpenVINO 直接用 `openvino` Python API 或 Frigate 的 OpenVINO detector 更稳、资料更新。

### 4.3 Frigate：轻量边缘 NVR + 分析的最佳参考

Frigate 的架构值得逐层拆（官方文档）：

1. **输入**：每相机可配多个 stream，用 `detect`/`record` 角色区分——**子码流做检测、主码流做录制**，官方明确建议这样省资源【官方】。
2. **运动检测**：先做低成本像素差分，只有「有运动」的区域才送检测器（并裁剪/放大该区域）。
3. **检测器**：Coral/Hailo/OpenVINO/TensorRT/RKNN 等；官方给了大量**实测推理时延**（Coral ~10 ms、Hailo-8 6–7 ms、RK3588 14–35 ms、Intel N100 30 ms）【实测】。
4. **跟踪与规则**：跨帧匹配（IoU/外观），zones/masks/filters（最小面积、置信度、停留时间）压误报。
5. **事件模型**：`review items`（alerts/detections）+ 快照 + 前/后录像（`pre_capture`/`post_capture` 秒级配置）【官方】。
6. **录像**：默认**流拷贝**（不解码），按「全部/仅运动/仅事件」分级保留【官方】。
7. **出口**：MQTT `frigate/events`、HTTP API、Home Assistant 集成【官方】。
8. **语义检索**：本地跑 Jina CLIP 类嵌入模型，对 tracked object 的图/文做向量检索；官方要求 ≥8 GB RAM、CPU 支持 AVX/AVX2【官方】。
9. **重流**：内置 go2rtc，Frigate 与实时预览共享**一条**相机连接【官方】。

**可直接借用的五个设计**：
- 检测只在子码流、5 fps、320×320（配 ROI 裁剪补偿小目标）；
- 录像流拷贝 + 分级保留；
- 事件 = 轨迹 + 前/后片段 + 快照，而不是「一段视频」；
- 所有下游通过 MQTT/HTTP 解耦（我们的版本是 Redis Streams/HTTPS）；
- 「检测器可插拔」——同一套业务逻辑换 Coral/Hailo/RKNN/GPU 只改配置。

**Frigate 不做的**（正是我们要补的）：跨相机关联、VLM 复核、自然语言报告、长时记忆、多租户。

### 4.4 Viseron / ZoneMinder / Shinobi

| 项目 | 定位 | 能力边界 | 参考价值 |
|---|---|---|---|
| **Frigate** | 本地 NVR + 实时目标检测 | 单站、单租户、无 VLM、无跨相机 | ★★★★★ 边缘形态 |
| **Viseron** | 「自托管、纯本地」NVR + CV（目标/运动/人脸） | 组件化配置，Docker 单容器；生态小于 Frigate | ★★★ 组件化思路 |
| **ZoneMinder** | 老牌开源视频监控（V4L2、运动检测、录像） | 偏「监控录像」，AI 能力弱、架构老 | ★★ 事件/录像管理 |
| **Shinobi** | Node.js 开源 VMS，偏「多路监控 + 直播」 | 分析能力靠插件，工程质量参差 | ★★ 多路管理 UI |

**能力边界总结**：开源 NVR 解决的是「接入 + 录像 + 简单检测 + 通知」，**没有一家解决「语义复核 + 长时记忆 + 多租户 SaaS」**。我们要做的是：拿 Frigate 的边缘形态，接上 VSS 式的云端 VLM 层，再补本仓库已有的多租户/审计/报告能力。

---

## 5. 云端 VLM 视频推理

### 5.1 帧采样策略：五种，按成本从低到高

| 策略 | 做法 | 成本 | 适用 | 风险 |
|---|---|---|---|---|
| **事件触发**（默认） | 边缘规则命中后，取事件前 2 s + 事件 + 后 3–5 s，**8–16 帧** | 极低 | 告警复核、报告 | 依赖边缘召回；漏检则永不复核 |
| **场景变化** | 帧差/直方图/SSIM 超阈值才取帧 | 低 | 长视频摘要 | 光照突变会误触发 |
| **关键帧** | 只取 I 帧（`-skip_frame nokey`） | 低 | 快速预览 | I 帧间隔可能 1–2 s，漏短事件 |
| **均匀采样** | 固定 1 fps / 0.2 fps | 中–高 | 离线巡检、无边缘能力的存量视频 | 成本随路数线性爆炸 |
| **自适应/分层** | 先低分辨率低帧率粗看，命中再高分辨率细看 | 中 | 长视频深挖 | 工程复杂，需要两阶段预算 |

**决策树（建议直接实现成配置）**：

```
有边缘事件? ──是──> 事件触发(8–16帧, 720p, ROI裁剪)
     │否
     ├─ 是"巡检/摘要"任务? ──是──> 场景变化抽帧(1–2 fps) + 分层细看
     │否
     └─ 是"找东西/问答"任务? ──是──> 检索优先(向量/文本) → 命中片段才送 VLM
```

**关键细节**：帧数不是越多越好。8 帧 × 720p（Qwen 约 9.6k token）已能覆盖 5–10 s 事件；加到 32 帧只会线性涨钱，对「有没有人摔倒」这类判断提升有限【假设，需用自有验收集验证】。**先用 8 帧跑基线，再按误判类型加帧**。

### 5.2 Token 计算：三家公式不一样，差 4 倍

**(a) Qwen2.5-VL：28×28 像素 = 1 token**【官方，来自 HF `preprocessor_config.json`：`patch_size=14`、`merge_size=2`、`min_pixels=3136`、`max_pixels=12845056`】

```
tokens_per_frame = ceil(W/28) × ceil(H/28)
```

| 分辨率 | 每帧 token | 8 帧 | 16 帧 |
|---|---|---|---|
| 1920×1080 | 2,691 | 21,528 | 43,056 |
| 1280×720 | 1,196 | 9,568 | 19,136 |
| 960×540 | 700 | 5,600 | 11,200 |
| 640×360 | 299 | 2,392 | 4,784 |

> 视频输入还有时间维合并（`temporal_patch_size=2`），实际 token 可能低于逐帧之和；本报告按逐帧计算，属**保守高估**【官方配置 + 测算】。

**(b) Gemini：1 fps 默认，258 token/帧**【官方】

- 默认（`media_resolution` 高）：**258 token/帧**，约 **300 token/秒**视频；
- 低分辨率：**66 token/帧**，约 **100 token/秒**；
- 音频：**32 token/秒**；
- 官方还提供 **agentic 模式**（模型按需在时间轴上取帧），声称长视频可省最多 **88%** token【官方宣称】。

**(c) GPT-4o 类：按 512px tile 计费**【历史官方口径，现文档已改为 patch-based，公式可能变化】

```
tokens = 85 + 170 × tiles,  tiles = ceil(W/512) × ceil(H/512)（缩放到最短边 768）
```

1280×720 → 6 tiles → **1,105 token/帧**；8 帧 ≈ 8,840。

**同一段 8 帧 720p 视频，三家输入 token：Qwen 9,568 / GPT-4o 8,840 / Gemini 2,064**。Gemini 便宜是因为它按「秒 × 固定 token/帧」计价、与分辨率解耦——**长视频场景这是数量级差异**。

**「每段视频」的换算示例**（720p）：

| 素材 | Qwen 帧/token | 说明 |
|---|---|---|
| 8 s 事件（1 fps，8 帧） | 9,568 | 推荐默认 |
| 30 s 事件（1 fps，30 帧） | 35,880 | 只在「事件演化」需要时用 |
| 5 min 片段（0.2 fps，60 帧） | 71,760 | 需两阶段：先 8 帧定位，再细看 |
| 1 h 视频（1 fps，3,600 帧） | **4,305,600** | **不可直接送**；必须分段/索引/记忆 |

### 5.3 延迟分解与并发/限流

【测算】以「8 帧 720p + 400 token 提示 + 300 token 输出」为例：

| 阶段 | 典型耗时 | 说明 |
|---|---|---|
| 边缘确认（5 fps + 连续 N 帧） | 0.6–3 s | N=3–5，取决于规则 |
| 事件后录 + 切片 | 3–10 s | 后录 5 s 是主要项 |
| 上传（8 帧 JPEG + 10 s 片段 ≈ 4 MB） | 1–5 s | 4G/园区网上行 |
| 网关排队 | 0–2 s | 并发高时排队 |
| VLM 预填充（~10k token） | 1–4 s | 7B–72B，单卡 |
| VLM 解码（300 token） | 3–10 s | 30–80 tok/s |
| 结构化解析 + 落库 | <0.5 s | |
| **合计 p50** | **12–30 s** | |
| **合计 p95** | **~60 s** | 含重试 |

**不同粒度的延迟现实**：
- **秒级**（单事件 8–16 帧）：12–30 s，适合告警复核；
- **分钟级**（5–15 分钟片段，两阶段 20–40 帧）：30–90 s，适合「再仔细看看这段」；
- **小时级**（24×7 或 1 小时视频）：**不要一次送**，必须走 §6 的检索 + 记忆，响应时间由「检索命中」决定，通常 1–5 分钟；
- **报告级**（多事件汇总 + 结构化输出）：2–10 分钟，应异步任务化，前端给进度而不是转圈。

**并发与限流**：
- 按「事件/分钟」而不是「请求/秒」设计；100 路 × 3 事件/天 ≈ 0.2 事件/分钟，**并发 2–4 就够**；
- 网关侧做**令牌桶 + 优先级队列**（告警优先于报告）；
- 模型 API 的限流是 **RPM + TPM 双约束**，必须按 token 预估排队，否则大批量报告会把告警挤掉；
- 失败重试要**指数退避 + 幂等键**，禁止重复计费（缓存命中直接返回，§7.2）。

### 5.4 「事件触发才调用 VLM」的成本模型（核心公式）

```
日成本 = N_event × [ (T_in × P_in + T_out × P_out) / 1e6 ] × (1 − 缓存命中率) + 固定调用费
```

- `N_event`：日候选事件数（不是相机数）；
- `T_in = frames × tokens_per_frame + prompt_tokens`；
- `T_out`：结构化输出（建议 ≤300 token，用 JSON schema 压缩）；
- 缓存命中率：同一事件重放/重试/多租户重复查询可命中（§7.2）。

**两级架构的经济学本质**：把「每帧都要算」变成「每事件算一次」，事件率比帧率低 **3–4 个数量级**，所以 VLM 成本从「不可承受」变成「可忽略」。

### 5.5 OpenAI 兼容网关要承担的六件事

现有系统已有「模型档案 + SSRF 校验 + 多模态探测」（`platform/modelconfig.py`），实时化后网关要再加六项职责：

1. **模型分级路由**：`fast`（小模型/低分辨率，做「有没有事」）/ `strong`（大模型/多帧，做「是什么事」）/ `report`（长上下文，出报告）。同一事件可按预算升档。
2. **预算与配额**：每租户每日 token/金额上限，超限降级到小模型或排队，**不是直接失败**。
3. **重试与熔断**：按错误类型区分（429 限流退避、5xx 重试、4xx 不重试），熔断后切备用模型档案。
4. **缓存**：`request_hash` 命中直接返回（§6.2），重放/重试不重复计费。
5. **台账**：每次调用记录 model、prompt_version、tokens、latency、cost、request_hash，供 §9 的回放与成本分析。
6. **结构化输出约束**：JSON schema + 解析失败重试一次 + 仍失败则落「未复核」，**不允许把解析失败写成「未发现异常」**。

---

## 6. 24×7 视频的「记忆」

### 6.1 分层记忆（L0–L3）

| 层 | 内容 | 存储 | 写入成本 | 查询方式 |
|---|---|---|---|---|
| **L0 结构化事件** | 相机、时间、类别、轨迹、置信度、规则、证据指针 | Postgres（按天分区） | 零模型调用 | SQL/时间范围 |
| **L1 视觉索引** | 关键帧 + CLIP/SigLIP 向量 + 缩略图 | 对象存储 + pgvector | 一次编码/帧 | 以图搜图/以文搜图 |
| **L2 滚动摘要** | 分钟 → 小时 → 天 的文本摘要（含事件计数） | Postgres/对象存储 | 文本 LLM，token 极少 | 时间线浏览/问答前置 |
| **L3 深度推理** | 按需 VLM 看片段、回答、出报告 | 不落原始推理，只落结论+引用 | 高，触发式 | Agent 工具调用 |

**滚动摘要的写法**（避免「摘要的摘要」失真）：
- 分钟级摘要**只从 L0 事件聚合**（模板化，不调模型）：「14:03–14:04，3 人进入 A 区，1 车停留 42 s」；
- 小时级摘要用**文本 LLM** 把 60 条分钟摘要压成 200 字（成本可忽略：60×50 token ≈ 3k token/小时/相机）；
- 天级摘要引用小时摘要 + Top-K 事件，**保留原始事件 ID**，随时可下钻；
- 摘要必须带「覆盖率」声明（看了多少分钟/多少事件），这与本仓库 012 的 `coverage` 设计一致。

### 6.2 事件索引与「避免重复推理」

- **事件指纹**：`hash(camera_id | track_id | start_ts_bucket | class | zone)`；同一轨迹的多次触发合并为一个事件。
- **帧指纹**：pHash/ahash（对转码鲁棒），用于「同一帧被多个任务请求」时命中缓存。
- **推理缓存键**：`hash(model_id | prompt_version | sorted(frame_hashes) | roi)`；命中直接复用结论（含原始响应），**计费为 0**。
- **幂等**：事件 ID 作为消费者去重键；VLM 响应落 `vlm_calls` 表（含 token、耗时、成本、模型版本），重放不重复调用。
- **断点续算**：以「(camera_id, 5 分钟段)」为最小单元记录处理状态（pending/running/done/failed），重启从第一个非 done 段继续；段内失败重试 3 次后降级为「未复核」而不是「无事件」——这是**诚实降级**的硬要求。

### 6.3 参考系统与论文（2025–2026 的方向）

- **VideoLLM-online**（arXiv:2406.11816）：流式视频的在线 LLM，核心是「有限记忆 + 增量处理」，不是把整段塞进上下文。
- **Video-MemComp**（arXiv:2610.32784）：流式视频理解的记忆管理，按敏感度压缩/淘汰历史 token，解决「内存瓶颈」。
- **EMMA**（arXiv:2610.23892）：**事件驱动**的多模态记忆 + 多 agent 检索；明确指出「把视频切成固定长度片段会把事件切碎、把无关内容合并」，与本文「事件为第一公民」的判断一致。
- **Constant-Memory Frame Packing**（arXiv:2610.16118）：小时级视频的常数内存帧打包，针对「逐帧编码导致序列线性增长」。
- **Memory as Weights**（arXiv:2610.22070）：把长期历史内化进权重，减少「反复把历史塞回上下文」。
- **评测基准**：Video-MME（arXiv:2405.21075）、MLVU（arXiv:2406.04264）——注意这些基准的视频长度、题型与「24×7 监控」差异很大，**不能直接拿榜单分数当产品指标**。

**工程结论**：学术界的「记忆压缩」解决的是「模型上下文装不下」，我们的「分层记忆」解决的是「成本装不下」。两者可以叠加：L2 摘要进上下文，L1 向量做检索，L3 才让 VLM 看帧。

---

## 7. 任务编排

### 7.1 Kafka vs Redis Streams vs RabbitMQ

| 维度 | Redis Streams | Kafka | RabbitMQ |
|---|---|---|---|
| 定位 | 轻量日志 + 消费组（`XADD/XREADGROUP/XACK/XAUTOCLAIM`）【官方】 | 分布式提交日志，分区/副本/长期保留 | 传统消息队列，路由灵活 |
| 吞吐 | 单节点十万级 msg/s【未复核】 | 百万级/集群 | 万级 |
| 保留/回放 | 内存为主，`MAXLEN`/`XTRIM` 截断【官方】 | 磁盘保留，可回放任意 offset | 消费即删（除非持久化配置） |
| 运维 | 极简（已有 Redis 就能用） | 重（ZK/KRaft、分区规划、监控） | 中 |
| 适用 | **单站点/100 路/事件级** | 多站点、跨机房、7 天+ 回放、审计 | 任务分发、RPC 式 |

**建议**：
- **v1（现在）**：Redis Streams + Postgres outbox。理由：本仓库已有 Redis（限流用）与 outbox 模式，100 路事件率极低（<1 msg/s 稳态，峰值 <50 msg/s），Redis 绰绰有余。
- **v2（多站点/多租户）**：Kafka，按 `tenant_id` 分区，保留 7 天，供回放与审计。
- **不要**为了「看起来架构先进」上 Kafka：分区、副本、消费者组 rebalance 的运维成本，会吃掉小团队全部余量。

### 7.2 幂等、断点续跑、多租户

- **幂等三层**：① 事件 ID 唯一索引（DB 层）；② 消费去重表（`processed_event_ids`，TTL 7 天）；③ VLM 调用缓存（frame hash）。三层都命中才算「重复」，缺一层就可能重复计费。
- **断点续跑**：offset/游标持久化 + 段级状态机；消费者崩溃后 `XAUTOCLAIM`（Redis）或 `commit offset`（Kafka）恢复；**处理中的消息必须有超时回收**，否则会永久卡住。
- **多租户**：
  - 消息 key 带 `tenant_id`，消费组按租户隔离（避免大租户饿死小租户）；
  - 配额：每租户「事件/天」「VLM token/天」「并发数」三档；
  - 数据：对象键前缀 `tenant/user/`，DB 查询强制 `tenant_id`（与仓库宪法一致）；
  - 模型路由：租户可指定模型档案（成本/合规不同）。

### 7.3 为什么最终都是「边缘初筛 + 云端复核」：三组数字

| 对比项 | 全量上云 + 全帧 VLM | 边缘初筛 + 事件触发 VLM |
|---|---|---|
| 上行带宽（100 路 2 Mbps） | 200 Mbps 恒定 | 事件证据 ≈ 1.2 GB/天 ≈ 0.11 Mbps 均值 |
| 存储（30 天） | 65 TB ≈ $1,500/月（S3 $0.023/GB）【测算】 | 证据 <100 GB ≈ $2/月【测算】 |
| VLM token/天 | 10.3 B（1 fps 720p） | 3 M（300 事件 × 10k） |
| VLM 月成本（Qwen2.5-VL-72B @ $0.8/M） | **≈ $248,000** | **≈ $74** |
| 端到端延迟 | 上传全量后才有结果 | 12–30 s |
| 断网可用性 | 完全不可用 | 边缘继续检测，恢复补传 |

VSS 蓝图把「alert verification with VLM」做成独立档位（官方档位表中告警档比 base 档多占 GPU）【官方】，Frigate 把「motion → detector → tracker → review」做成默认管线【官方】——两个完全独立的项目，收敛到同一个形态，说明这不是偏好，而是**物理约束下的唯一解**。

---

## 8. 成本模型

### 8.1 可计算的公式

**（A）VLM 成本**

```
C_vlm(月) = 30 × N_event × [ (F × T_frame + T_prompt) × P_in + T_out × P_out ] / 1e6 × (1 − h)
```

- `N_event` 日事件数；`F` 每次帧数；`T_frame` 每帧 token；`h` 缓存命中率；`P_in/P_out` 每百万 token 单价。

**（B）边缘算力**

```
N_box = ceil( N_cam × fps_detect / FPS_box ) × (1 + 冗余系数)
```

**（C）存储**

```
S(GB/月) = N_cam × bitrate(Mbps) × 86400 / 8 / 1024 × 保留天数
```

**（D）带宽**

```
B(Mbps) = N_cam × bitrate(Mbps)   （全量上云）
```

### 8.2 100 路 1080p 算例（可复算）

**输入假设**【假设，可替换】：100 路；主码流 1080p@2 Mbps；检测子码流 640×360 @5 fps；每天每路 3 个候选事件（`N_event=300`）；每次 8 帧 720p；输出 300 token；缓存命中 20%；边缘用 Orin Nano/NX 级盒子（$250–$1,000/台，按 $500 估）；云 GPU 用 API 不自建。

| 项目 | 计算 | 月成本 |
|---|---|---|
| 边缘盒子 | 10 台 × $500（一次性，按 3 年折旧） | ≈ $139/月 |
| 边缘电费 | 10 × 25 W × 24 × 30 ≈ 180 kWh × $0.12 | ≈ $22/月 |
| 事件证据存储 | 300 事件/天 × 4 MB × 30 天 ≈ 36 GB | ≈ $1/月 |
| 上行带宽 | 0.11 Mbps 均值（事件证据） | 可忽略 |
| **VLM（Qwen2.5-VL-72B）** | 300 × 30 × 0.8 × $0.0083 | **≈ $60/月** |
| **VLM（GPT-4o）** | 300 × 30 × 0.8 × $0.0279 | **≈ $201/月** |
| **VLM（Qwen3-VL-30B-A3B）** | 300 × 30 × 0.8 × $0.0006 | **≈ $4/月** |
| **VLM（Gemini 2.5 Flash）** | 300 × 30 × 0.8 × $0.0015 | **≈ $11/月** |
| 云主机（FastAPI/DB/Redis） | 1 台 4C8G | ≈ $60/月 |
| **合计（Qwen2.5-VL-72B 档）** | | **≈ $280/月** |
| **合计（GPT-4o 档）** | | **≈ $420/月** |

**对照：全量 1 fps 上云 + VLM 全帧**

| 项目 | 数值 | 月成本 |
|---|---|---|
| 帧数/天 | 100 × 86,400 = 8.64 M | — |
| token/天（Qwen 720p） | 10.33 B | — |
| VLM（@$0.8/M） | 10.33 B × 0.8 / 1000 | **≈ $248,000** |
| 存储（30 天，65 TB） | 65,000 GB × $0.023 | ≈ $1,495 |
| 上行 | 200 Mbps 专线 | $1,000–$5,000（视地区）【假设】 |

**结论**：两条路差 **约 1,000 倍**。这不是「优化」，是「可行/不可行」的分界。

### 8.3 降本手段（按 ROI 排序）

| 手段 | 节省 | 代价 | 优先级 |
|---|---|---|---|
| **事件触发**（替代全帧） | 99%+ | 依赖边缘召回 | P0 |
| **ROI 裁剪**（只送目标区域） | token ∝ 面积，裁到 1/4 → 省 75% | 需 ROI 配置/自动检测 | P0 |
| **降分辨率**（720p→360p，Qwen 1196→299） | **省 75%** | 小目标/车牌不可读 | P0（按任务分级） |
| **模型分级**（小模型复核，大模型出报告） | 5–50× | 需要路由与验收 | P1 |
| **缓存/幂等** | 5–20% | 工程复杂度 | P1 |
| **场景变化触发**（替代均匀采样） | 50–90% | 漏短事件 | P1 |
| **批处理/异步**（非告警可等 5 分钟） | 30–50%（Batch API） | 延迟 | P2 |
| **自建推理**（替代 API） | 见 8.4 | 运维/利用率 | P2 |

### 8.4 盈亏平衡：API vs 自建

【测算】自建 1×H100 跑 Qwen2.5-VL-7B：Lambda 按需 **$3.99/小时** ≈ **$2,873/月**【官方价格页】。按 §8.2 的单价（$0.0083/事件），**盈亏平衡点 ≈ 34.6 万事件/月 ≈ 11,500 事件/天 ≈ 115 事件/路/天**（100 路）。

- 100 路 × 3 事件/天 = 300/天 → 月 9,000 事件，**API 比自建便宜约 38 倍**；
- 只有当「每路每天上百个事件」或「需要私有化/合规」时，自建才划算；
- 中间态：**批量离线任务**用 Batch API 或夜间自建 GPU，在线告警用 API。

---

## 9. 可观测性

### 9.1 指标：从「服务健康」到「业务可信」

| 层 | 指标 | 用途 |
|---|---|---|
| 接入 | 在线相机数、断流次数/时长、PTS 漂移、重连成功率 | 数据质量 |
| 边缘 | 推理 ms/p99、丢帧率、队列深度、盒子温度/功耗 | 容量与稳定性 |
| 事件 | 候选数、确认数、**确认率**、按相机/时段分布 | 规则调优 |
| VLM | 调用数、token、成本/事件、p50/p95 延迟、失败率、缓存命中率 | 成本与 SLA |
| 质量 | **误报率/漏报率**（需标注）、人工复核一致率 | 模型验收 |
| 业务 | 告警响应时长、报告生成时长、租户用量 | 运营 |

**误报率怎么算才算数**：
- 必须有**标注集**（按相机分层抽样，每层 ≥100 事件），否则「误报率」只是感觉；
- 定义要写死：`确认率 = VLM 确认 / 人工确认为真`、`误报率 = 人工判假 / 全部告警`；
- 置信区间用 Wilson，不要用「±0」；小样本（<30）不给百分比，只给「n/30」；
- 这与本仓库「不得把 fixture 结果说成真实召回」的约束一致。

### 9.2 事件回放

一次 VLM 复核必须能**完整重放**：
- 输入：帧列表（对象存储 URL + hash）、prompt 版本、模型 ID/版本、温度/最大 token；
- 输出：原始响应（JSON/文本）、解析后的结构化结果、token 与耗时；
- 决策：规则版本、阈值、人工复核记录。

存成 `vlm_calls` 表（含 `request_hash`），重放时可直接命中缓存——**既是审计，也是省钱**。

### 9.3 模型版本灰度与 A/B

- **灰度**：按 `hash(camera_id) % 100 < 5` 分流到新模型；新旧并行跑**影子模式**（新模型结果只记录不告警），对比 7 天。
- **A/B**：同一批事件（离线回放集）跑两个模型，比较确认率/误报率/成本；用配对样本 + Wilson 区间，避免「新模型看起来好」的采样偏差。
- **回滚**：模型档案带版本号，一键切回；已产生的告警保留原模型版本（不可篡改）。
- **漂移**：按周统计确认率，跌幅 >10% 触发告警（可能是相机移位、光照变化、模型退化）。

---

## 10. 落地路线图（贴合本仓库现状）

| 阶段 | 目标 | 关键改动 | 验收 |
|---|---|---|---|
| **P0（2–4 周）** | 单站 8–16 路实时接入 + 事件入库 | 新增 `ingest/`（ffmpeg 子进程、watchdog、PTS 归一）；`events` 表；边缘 Agent 复用 `platform/tasks.py` 的租约/幂等；Redis Streams | 断网 10 分钟恢复补传；事件 p95 < 30 s |
| **P1（4–8 周）** | 边缘规则 + 云端 VLM 复核闭环 | 复用 `perception/` 的检测/跟踪/规则；新增 `vlm_review` worker；`vlm_calls` 台账；ROI/置信度/停留时间过滤 | 标注集 200 事件，确认率/误报率有区间 |
| **P2（8–12 周）** | 记忆与检索 | 关键帧向量（pgvector）、滚动摘要、事件时间线 API、Agent 工具 | 「昨天下午 A 区有几人」可答且带引用 |
| **P3（按需）** | 多站点/多租户规模化 | Kafka、租户配额、模型分级路由、灰度 | 3 站点 100 路压测 |

**改造落点（复用现有代码，不重写）**：

| 现有模块 | 实时化后的角色 | 需要改什么 |
|---|---|---|
| `platform/tasks.py`（DB 租约、子进程、取消/超时/恢复） | 事件级任务队列 | 增加 `kind=stream_event`；输入从 `video_id` 变为 `event_id`；保留租约 fencing |
| `platform/idempotency.py` | 事件/调用幂等 | 复用为事件去重键（§6.2） |
| `platform/storage.py` | 证据存储（帧/短片） | 增加 `frames/`、`clips/` 前缀与生命周期规则 |
| `platform/edge.py`（Observation 同步/冲突保留） | 边缘→云同步 | 从「Observation 批量」扩展为「事件 + 证据 + 断网补传」 |
| `platform/alerts.py` | 告警状态机 | 接入实时事件源；增加「待复核/已复核/未复核」三态 |
| `pipeline/` | 片段/事件分析 | 输入从「整段视频」改为「事件窗口 + 证据帧」 |
| `perception/`（检测/跟踪/几何/决策） | 边缘感知核心 | **直接复用**，只需把「读文件」换成「读 ring buffer」 |
| `agent/`（检索/推理/报告/工具） | 云端深挖与报告 | 增加「按事件检索」「复核结论引用」工具 |
| `llm/`（OpenAI 兼容客户端 + 台账） | VLM 网关 | 增加 token/成本台账、缓存、模型分级路由 |
| `platform/modelconfig.py`（模型档案/SSRF） | 模型与租户路由 | 增加 VLM 档案、按租户/按任务档位选择 |

**明确不做（现阶段）**：DeepStream Python 绑定、自研 GB28181 协议栈、24×7 全量 VLM、自建 VLM 集群。

### 10.1 部署形态（docker compose）

| 关注点 | 边缘（`profile=edge`） | 云端（`profile=cloud`） |
|---|---|---|
| 服务 | go2rtc/ZLM、N 个 decoder worker、感知 worker、edge-agent（FastAPI） | api（FastAPI）、worker、Postgres、Redis、MinIO/S3 |
| GPU | `nvidia-container-toolkit` + `runtime: nvidia`；Jetson 用 JetPack runtime | 只有自建 VLM 时才需要 |
| 网络 | **只出不进**：仅允许出站 443 到云端；相机在独立 VLAN | 入站 443 + 管理白名单 |
| 镜像 | 可离线 `docker save/load`（与仓库现有离线包思路一致） | 正常拉取 |
| 升级 | 夜间窗口 + 失败自动回滚 + 版本上报 | 滚动升级 |
| 资源 | 每路 decoder `--cpus`/内存限额；OOM 优先级低于感知进程 | 按 QPS/队列深度水平扩 |

**关键约束**：边缘必须能在**断网**下独立完成「接入 + 检测 + 录像 + 事件落本地」，网络恢复后补传；不能设计成「云端不可用则边缘停止工作」。

---

## 11. 风险与未验证项（必须如实写进方案）

1. **边缘召回未验证**：本文所有成本都建立在「边缘规则能召回 90%+ 真事件」上；若召回只有 60%，云端 VLM 再准也没用。必须先在目标场景跑标注集。
2. **VLM 复核的准确率没有公开基线**：VSS 只说「用 VLM 降低误报」，未给数字；本文的「确认率」必须自测。
3. **token 公式会变**：Qwen/Gemini/GPT 的分辨率与计费口径随版本变化；本文按 2026-10 抓取的配置计算，落地前需复算。
4. **价格是第三方聚合价**：OpenRouter 价格不等同于厂商直签价（尤其国内有折扣/资源包），实际以合同为准。
5. **边缘硬件实测缺失**：本文的「路数」是官方基准 + 折损假设，**没有在真实 100 路现场跑过**；首个站点必须做 72 小时压测（断流、夜间、雨雾、高温降频）。
6. **GB28181 厂商差异**：不同厂商的 PS 封装、目录变更、NAT 行为有差异，WVP 也不能 100% 覆盖；需要现场联调清单。
7. **合规**：视频上云涉及个人信息/数据出境；边缘脱敏（人脸/车牌模糊）与区域化存储要在架构期就定，不是上线前补。

---

## 12. 官方宣称 vs 实测：一张对照表

| 对象 | 官方/厂商口径 | 实测或可复核事实 | 差距从哪来 |
|---|---|---|---|
| Jetson Orin Nano Super | **67 TOPS**（INT8，稀疏）【官方】 | YOLO26n 640 FP16 **4.57 ms/帧**（≈219 FPS 裸推理）【实测】 | TOPS 是峰值算力，与「能跑几路」之间差着解码、前后处理、跟踪、内存带宽 |
| Jetson AGX Orin | **275 TOPS**【官方】 | DeepStream 端到端 RT-DETR 640 **96 FPS**、Peoplenet **147 FPS**【官方基准】 | 端到端已含解码/批处理/跟踪；拿裸推理 ms 直接换算路数会高估 3–5 倍（§3.2 按此折损） |
| INT8 量化 | 「INT8 提速约 2×」【常见宣称】 | YOLO26n：FP32→INT8 **1.65–1.98×**，但 FP16→INT8 只有 **1.14–1.20×**（AGX 2.62→2.30、Nano 4.57→3.80）【实测】 | 收益被解码/跟踪/后处理摊薄；FP16 已拿走大部分加速 |
| VSS 蓝图 | 「实时视频分析 agent」【官方】 | 已验证平台为 H100/L40S/RTX PRO 6000 级，1–4 张 GPU【官方】 | 「实时」指 GPU 集群上的实时，不是边缘盒子 |
| Qwen2.5-VL | 「可理解 1 小时以上视频」【官方】 | 1 小时 @1 fps ≈ 3,600 帧 ≈ **430 万 token**（720p）【测算】 | 远超上下文窗口；必须抽帧/分段/记忆，不能「一次塞进去」 |
| Gemini 视频 | 「agentic 模式最多省 88% token」【官方宣称】 | 未做独立复现；默认仍是 1 fps × 258 token/帧【官方】 | 省 token ≠ 省时间；导航会增加 TTFT |
| Frigate 检测时延 | Coral/Hailo/RKNN 各家 ms【实测】 | 同一模型在 N100 上 30 ms、Arc A310 上 7–8 ms，差 4 倍【实测】 | 硬件/驱动/模型输入分辨率不同，不能跨平台套用 |
| GB/T 28181 | 「国标互联互通」 | 厂商 PS 封装/目录/NAT 行为有差异，需现场联调【工程经验】 | 标准只规定接口，不规定实现质量 |

**用法**：方案评审时，把「官方宣称」列在左、「我们要达到的实测指标」列在右，中间写「怎么测」。测不出来的指标，不要写进 SLO。

---

## 附录 A · URL 清单（按主题）

**接入协议**
- RTSP 2.0（RFC 7826）：https://www.rfc-editor.org/rfc/rfc7826.html
- FFmpeg 协议文档（RTSP/RTMP 选项、`rw_timeout`）：https://ffmpeg.org/ffmpeg-protocols.html
- ONVIF Profiles 总览：https://www.onvif.org/profiles/
- ONVIF Profile S（基础视频流/PTZ）：https://www.onvif.org/profiles/profile-s/
- ONVIF Profile M（元数据/分析/MQTT）：https://www.onvif.org/profiles/profile-m/
- SRT 套接字选项（`SRTO_LATENCY` 默认 120 ms）：https://github.com/Haivision/srt/blob/master/docs/API/API-socket-options.md
- SRT Alliance：https://www.srtalliance.org/
- WebRTC：https://webrtc.org/
- ZLMediaKit（GB28181/RTSP/RTMP/WebRTC 互转）：https://github.com/ZLMediaKit/ZLMediaKit
- WVP-PRO（GB28181-2016/级联/NAT）：https://github.com/648540858/wvp-GB28181-pro
- PyAV 文档（含「ffmpeg 够用就别用 PyAV」的官方表述）：https://pyav.org/docs/stable/
- GStreamer 文档：https://gstreamer.freedesktop.org/documentation/

**边缘推理**
- Jetson Orin 产品页（275/157/67 TOPS、编解码能力）：https://www.nvidia.com/en-us/autonomous-machines/embedded-systems/jetson-orin/
- Jetson 模块规格：https://developer.nvidia.com/embedded/jetson-modules
- Jetson 基准（MLPerf/LLM/VLM）：https://developer.nvidia.com/embedded/jetson-benchmarks
- DeepStream 概览（插件图/nvmsgbroker/Python 绑定废弃）：https://docs.nvidia.com/metropolis/deepstream/dev-guide/text/DS_Overview.html
- DeepStream 性能（AGX Orin/L40S 端到端 FPS）：https://docs.nvidia.com/metropolis/deepstream/dev-guide/text/DS_Performance.html
- DeepStream 参考应用：https://docs.nvidia.com/metropolis/deepstream/dev-guide/text/DS_ref_app_deepstream.html
- Ultralytics Jetson 指南（YOLO26 各精度实测 ms/mAP）：https://docs.ultralytics.com/guides/nvidia-jetson/
- RKNN Model Zoo：https://github.com/airockchip/rknn_model_zoo

**框架**
- NVIDIA VSS 蓝图仓库：https://github.com/NVIDIA-AI-Blueprints/video-search-and-summarization
- VSS 部署与 GPU 要求：https://docs.nvidia.com/vss/latest/prerequisites.html
- Metropolis：https://www.nvidia.com/en-us/autonomous-machines/intelligent-video-analytics-platform/
- Frigate 目标检测器（含各家实测 ms）：https://docs.frigate.video/configuration/object_detectors
- Frigate 硬件建议：https://docs.frigate.video/frigate/hardware
- Frigate 相机设置（5 fps 默认/10 fps 上限/公式）：https://docs.frigate.video/frigate/camera_setup
- Frigate 录像：https://docs.frigate.video/configuration/record
- Frigate MQTT：https://docs.frigate.video/integrations/mqtt
- Frigate 语义检索：https://docs.frigate.video/configuration/semantic_search
- Frigate 重流（go2rtc）：https://docs.frigate.video/configuration/restream
- Frigate 仓库：https://github.com/blakeblackshear/frigate
- Viseron：https://github.com/roflcoopter/viseron
- ZoneMinder：https://github.com/ZoneMinder/zoneminder
- Shinobi：https://shinobi.video/

**VLM / 计费**
- Qwen2.5-VL 博客（动态 FPS/绝对时间编码/小时级视频）：https://qwenlm.github.io/blog/qwen2.5-vl/
- Qwen2.5-VL-7B `preprocessor_config.json`（28×28/token、min/max pixels）：https://huggingface.co/Qwen/Qwen2.5-VL-7B-Instruct/blob/main/preprocessor_config.json
- Gemini 视频理解（1 fps、258/66 token per frame、agentic 模式省 88%）：https://ai.google.dev/gemini-api/docs/video-understanding
- Gemini 定价：https://ai.google.dev/gemini-api/docs/pricing
- OpenAI 定价：https://platform.openai.com/docs/pricing
- OpenAI 视觉输入（detail/patch 规则）：https://platform.openai.com/docs/guides/images-vision
- OpenRouter 模型价格 API（第三方聚合价，gpt-4o/qwen2.5-vl/qwen3-vl/gemini）：https://openrouter.ai/api/v1/models

**编排 / 存储 / 算力价格**
- Redis Streams（消费组/PEL/XAUTOCLAIM）：https://redis.io/docs/latest/develop/data-types/streams/
- Kafka 文档：https://kafka.apache.org/documentation/
- AWS S3 定价：https://aws.amazon.com/s3/pricing/
- Lambda GPU 定价（H100 $3.99/h 等）：https://lambda.ai/pricing

**长视频/流式论文**
- VideoLLM-online：https://arxiv.org/abs/2406.11816
- Video-MemComp：https://arxiv.org/abs/2610.32784
- EMMA（事件驱动多模态记忆）：https://arxiv.org/abs/2610.23892
- Constant-Memory Frame Packing：https://arxiv.org/abs/2610.16118
- Memory as Weights：https://arxiv.org/abs/2610.22070
- Video-MME：https://arxiv.org/abs/2405.21075
- MLVU：https://arxiv.org/abs/2406.04264

## 附录 B · 复算脚本

```python
import math
# Qwen2.5-VL: 28x28 px / token
def qwen_tokens(w, h, frames=1):
    return math.ceil(w/28) * math.ceil(h/28) * frames

# 事件触发月成本
def monthly(frames=8, w=1280, h=720, n_event_day=300,
            p_in=0.8, p_out=1.0, out_tok=300, cache=0.2):
    tin = qwen_tokens(w, h, frames) + 400
    per = tin/1e6*p_in + out_tok/1e6*p_out
    return per, per*n_event_day*30*(1-cache)

print(monthly())                        # (~0.0083, ~60)
print(monthly(w=640, h=360))            # ROI/降分辨率后
print(monthly(n_event_day=8640000, cache=0))  # 全量 1fps 对照
```

> 最后提醒：本文所有「路数」「成本」都是**可复算的模型**，不是现场实测。真正的数字只能来自首个站点的 72 小时压测 + 200 条标注事件。

---

**关联文件**：`01-industry-platforms.md`（工业界平台与厂商能力）、`05-prediction.md`（预测能力边界）。三篇合起来回答三个问题：**能不能做（01）→ 敢不敢承诺（05）→ 怎么搭、花多少钱（06）**。
