# Implementation Plan: 在线视频运行时（Live Video Runtime）

**Branch**: `017-live-video-runtime` | **Date**: 2026-10-31 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `/specs/017-live-video-runtime/spec.md`（58 FR / 22 SC / 6 用户故事）

---

## Summary

在**本仓**新增一条常驻在线链路，与既有"上传视频→P0–P6→报告"的离线链路并行：

```
RTSP/HLS → 流监督（重连/时钟） → 包级环形缓冲（60s） → 采样(3–5fps) → 检测+跟踪
   → 原语(6 个) → 事件 v5 骨架 + 生命周期 → 告警 → 值班台（SSE）→ 人审
   → 触发时回捞"前 10–30s + 后 10s"片段 + 6 张中央凹裁片 → 中心 VLM 复核（异步）
```

技术路线：**Python 3.11 + PyAV/ffmpeg 解码 + ONNX Runtime/TensorRT 推理 + 既有 `perception/` 复用**；
不引入 proto/gRPC、Kafka/NATS、Qdrant、Vue3（理由见 `research.md` R1–R13）。
交付形态为三个进程：`panoptes live`（新，边缘/集中双 profile）、`panoptes serve`（扩展）、`panoptes worker`（不动）。

### 执行模型（2026-11-09 补充，详见 `revisions/2026-11-09-online-execution-and-vss-three-stage.md`）

**在线不是"第二个引擎"，而是"同一测量层 + 不同外壳"**：`perception/*` + `signals/*` 是唯一测量实现，
离线外壳（任务队列 → P0–P6 → 报告）与在线外壳（流调度 → 逐帧窗 → 事件状态机 → 告警）都调它。

三段职责：**① 感知出候选**（只出候选，不出结论）→ **② 测量收口**（只出数值与几何有效性）→ **③ 语义复核**（VLM 异步，只出 031 的四值 + 原话）。
**SLO-1（≤5s 首警）只覆盖 ①②；③ 走 SLO-2（≤60s）**，把复核塞进首警路径等于给自己定一个做不到的 SLO。
背压策略是**降级 + 排队**（先降复核帧数 8→4→2，再跳过并标 `verification-failed(queue_overflow)`），
**绝不阻塞、绝不丢候选**；所有跳过必须进 `verification_skipped_ratio`。
本补充带来的 FR 是 spec §J 的 **FR-059–070**，SC 是 **SC-023–028**，表是 **V23 四表**（`live_candidates` / `live_verifications` / `live_alert_state` / `live_runtime_metrics`）。

---

## Technical Context

**Language/Version**: Python 3.11+（仓库既有）；前端零构建 HTML/JS（宪法硬约束）

**Primary Dependencies**:
- 新增：`av>=12`（PyAV，可选 extra `live`）、`onnxruntime`（已有 extra `perception`）
- 复用：FastAPI / Pydantic v2 / OpenCV / NumPy / SQLite-PG / 既有 `llm/` 网关客户端
- **禁止**：Ultralytics（AGPL）、BoxMOT（AGPL）、StrongSORT（GPL）、DINOv3（NOASSERTION）

**Storage**: 关系库（SQLite 开发 / PG 生产）新增 **V18–V19** 表 + **V23** 运行侧四表（见 `revisions/2026-11-09-…` §F；**V20=029、V21=030、V22=032 已占用，不得复用**，台账见 `specs/_registry/README.md` §4.1）；证据片段与裁片走既有 `storage_objects`（本地或 S3）

**Testing**: pytest（unit/integration/contract）；新增 `tests/unit/live/`、`tests/contract/test_live_api.py`、
`tests/integration/test_live_e2e.py`（用 mediamtx + 本地循环推流，不需要真实相机）

**Target Platform**: Linux（边缘盒子 Jetson Orin NX/Nano 或 x86 8 核；中心 x86 + 可选 GPU）；
开发机 macOS 可跑通（CPU/ORT）

**Project Type**: Web 服务 + 常驻守护进程（单仓，非新项目）

**Performance Goals**（`provisional`，待 E1/E2 回填）:
- 首警 SLO-1：p95 ≤5 s（不含 VLM）；复核 SLO-2：p95 ≤60 s
- 前因回捞：≤2 s；观测+裁片带宽：≤30 KB/s/路
- 单机：4 路 1080p @5 fps 稳定（验收），8 路给出实测上限；CPU ≤70%，常驻内存 ≤2 GB

**Constraints**:
- 环形缓冲**只存编码包**（不常驻解码帧：1080p 60 s 解码帧 ≈9–12 GB/路）
- 观测**不落逐帧**（tracklet 汇总）；不按秒上传 ReID 向量
- 断网 1 h 自治，恢复 ≤5 min 幂等补传
- 多租户隔离 + 相机级权限 + 片段短时签名令牌
- 双语完备（事件名/状态/按钮/错误/处置指引）

**Scale/Scope**:
- 017 验收：**1 站点 4 路**；上限实测 8 路
- 容量外推：100 路 ≈8–12 台 Orin NX/Nano（不写进 017 的 SC）
- 页面：3 个新页（值班台 / Zone Studio / 轨迹沙盘），本规格只交付**值班台最小版**

**未决（provisional，见 spec §Clarifications）**:
- Q1 硬件基线（建议：x86 先，Orin NX 次）
- Q2 首发规模（建议：4 路验收 / 8 路上限）
- Q3 值班台形态（建议：桌面 Web + SSE；大屏/移动后置）
- Q4 HLS（建议：SHOULD）
- Q5 SC 阈值何时转正（建议：E1/E2 实测后）

---

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| 原则 | 本计划的落实 | 判定 |
|---|---|---|
| **I 证据链优先** | 事件 v5 强制 `evidence{frames, clip, measurements, quotes}`；缺则 `evidence_state=verification-failed`（FR-016）；`uncertain` 合法（FR-021） | ✅ |
| **II 免费信号先行** | 运动门控采样（FR-006）；L0 帧差先行；环形缓冲零模型 | ✅ |
| **III 分层模型（v1.2.0）** | 测量层（YOLOX/D-FINE/跟踪/掩码）只出数值与几何；语义层（通用 VLM）出结论与原话；冲突以测量为准 | ✅（宪法已于 2026-11-01 修订，CT-1 关闭） |
| **IV 双语完备** | 包词条承载 zh/en；UI 文案同批补齐（FR-054/055） | ✅ |
| **V 诚实降级** | 相机健康 **7 态**（`online|offline|degraded|frozen|occluded|blurred|shifted`）、丢帧比、磁盘满、模型不可用全部可见（FR-035–037/047） | ✅ |
| **VI 对照组与回归** | 最小口径 FA/24h + 覆盖声明（SC-021）；完整对照在 020 | ✅（部分） |
| **VII 场景包边界** | 事件名/指引来自包；代码不写领域词（FR-055） | ✅ |
| **VIII 凭证纪律** | `stream_ref` 不存明文口令；短时令牌；子进程环境白名单 | ✅ |
| **IX 不以档位拒绝** | 在线/离线是能力不是档位；缺能力返回具体 `capability_gap` | ✅ |

**Gate 判定：通过（2026-11-01 重判）** —— Principle III 已按 v1.2.0 改写为「判别式做测量、通用模型做语义」，
CT-1 阻塞解除。新增验收门：每条模型调用路径须回答"属于哪一层 / 阶梯哪一档 / 产出是数值还是结论"。

---

## Project Structure

### Documentation (this feature)

```text
specs/017-live-video-runtime/
├── spec.md                 # 需求与验收（已完成）
├── plan.md                 # 本文件
├── research.md             # Phase 0：R1–R13 决策与备选
├── data-model.md           # Phase 1：11 个实体 + 状态机 + DDL
├── quickstart.md           # Phase 1：本地跑通 + E1 验证步骤
├── contracts/              # Phase 1：HTTP/SSE API、3 个 JSON Schema、UI 契约
├── design/frontend.md      # 前端设计（信息架构/线框/交互状态）
├── checklists/requirements.md
└── tasks.md                # Phase 2（$speckit-tasks 生成，本命令不产出）
```

### Source Code (repository root)

```text
src/panoptes/
├── live/                          # 新增（本规格主体）
│   ├── __init__.py
│   ├── stream.py                  # RTSP/HLS 拉流、重连、PTS→墙钟、NTP 偏差
│   ├── ringbuf.py                 # 包级环形缓冲 + 前因回捞 + 重封装
│   ├── sampler.py                 # 3–5fps + 运动门控 + 丢帧统计
│   ├── runtime.py                 # 每相机执行单元（复用 perception/）
│   ├── observer.py                # tracklet 汇总 + 1 Hz 观测
│   ├── primitives.py              # P01/P02/P04/P09/P12/P16（P10 SHOULD）
│   ├── foveal.py                  # 中央凹裁片（bbox×1.5 → 256×128/512×512）
│   ├── events.py                  # 事件 v5 骨架 + 证据状态机 + 去重（唯一写入入口）
│   ├── states.py                  # 两套状态机 + display_state() 24 格矩阵（§data-model 3.4）
│   ├── watch.py                   # 常驻规则求值 + 热更新 + 静默期 + 干跑
│   ├── health.py                  # 相机健康 7 态 + 覆盖缺口
│   ├── acl.py                     # 相机级权限判定（FR-031）
│   ├── retention.py               # 磁盘水位/淘汰 + 保留期清理/级联删除（FR-012/058）
│   ├── sync.py                    # 断网队列 + 幂等补传 + 冲突保留
│   ├── cost.py                    # 成本台账（观测/片段/调用/token/耗时）
│   ├── bus.py                     # 进程内队列（可选 Redis Streams）
│   ├── doctor.py                  # 启动前置检查（源/磁盘/时钟/模型）
│   ├── daemon.py                  # `panoptes live` 入口、崩溃恢复、信号处理
│   ├── config.py                  # LiveSettings（profile/ring/采样/冷却/队列/预算）（T004 补登记）
│   ├── contracts.py               # Alert/Observation/Candidate/Verification 的 pydantic 模型（T024 补登记）
│   ├── measure.py                 # **唯一测量层薄封装**：只调 perception/ + signals/，不复制公式（T117）
│   ├── stages.py                  # 三段边界类型 Candidate/Measurement/Verification（T120）
│   ├── candidates.py              # 候选落库，无结论字段（T125）
│   ├── verifications.py           # 复核记录读写，verdict 只取 031 三值（T126）
│   ├── verify_queue.py            # 有界复核队列 + 降级链 8→4→2→跳过（T127）
│   └── metrics.py                 # 分钟粒度运行指标（T136）
├── models/
│   ├── event_v5.py                # 新增：开放 event_type + primitives + coverage
│   └── event.py                   # 既有 v3（只加 adapter，不改语义）
├── platform/
│   ├── live_api.py                # 新增：/api/cameras、/api/live/*
│   ├── migrations.py              # V18 / V19 / V23（加法）
│   └── app.py                     # 挂载 live_api（少量改动）
├── perception/                    # 复用；仅新增 rfdetr 适配与 pose 实现
│   ├── detector.py                # +RF-DETR（N/S/M/L，Apache-2.0）
│   └── pose.py                    # 实现 RTMPose（当前 estimate() 返回 None）
└── cli.py                         # +`live` 子命令

web/
├── duty.html                       # 已有：薄页面（挂载视图），与 index/tasks 同构
├── app/views/duty.js               # 已有：值班台视图（6 路机位墙 + 告警队列 + alert/cam 双模式证据卡）
├── app/duty.css                    # 已有：页面级样式（只消费 token）
├── app/harmony.css                 # 已有：全局质感层（2026-11-01 v2，21 个页面加载）
└── app/{tokens,app,proto}.css      # 复用：**全浅色**设计体系（v2 起不再有"深色舞台"）

scripts/
├── smoke_live.py                   # 本地 mediamtx + 循环推流 + 端到端校验
├── soak_live.py                    # 24/72h 压测与指标导出（RSS/CPU/句柄）
├── live_doctor.py                  # 部署自检：源/权限/磁盘/时钟/模型（FR-053）
├── recompute_display_state.py      # 从两字段幂等重算 display_state（§data-model 3.4 规则 3）
└── audit_model_licenses.py         # 许可白名单审计（FR-057 / SC-018）
```

**结构决策**：`live/` 独立成包，**不塞进 `pipeline/`**——`pipeline` 是"文件→报告"的编排，
`live` 是"流→观测"的常驻运行时；两者只共享 `perception/`、`evidence/`、`llm/`。

---

## Phase 0：研究结论（详见 [`research.md`](./research.md)）

| # | 决策 | 一句话理由 |
|---|---|---|
| R1 | RTSP 主 + HLS 辅，**不上 proto/gRPC** | 单仓单语言，gRPC 无收益；公开流多为 HLS |
| R2 | PyAV/ffmpeg 解码，硬解优先 | Python 栈内最省事；DeepStream 的 Python 绑定已废弃 |
| R3 | 环形缓冲**存编码包**、GOP 对齐 | 解码帧 60 s ≈9–12 GB/路，不可行 |
| R4 | 观测 1 Hz、**不传 ReID 向量** | 512 维 f32 ≈2.7 KB/条，5 目标即 13.7 KB/s，超 2 KB/s 口径 6 倍 |
| R5 | 事件 v5：开放类型 + 原语引用 + coverage | 现有 4 值闭集导致抛洒物/逆行写成 `near_miss` |
| R6 | 裁决走**裁片**（6 张 ≈60–90 KB），切片异步 | 15 s 切片 4 Mbps=7.5 MB，10 Mbps 上行 6 s，破 3.5 s |
| R7 | 检测器 **RF-DETR**（N/S/M/L） | 56.5 AP、Apache-2.0；YOLOv10/11 是 AGPL |
| R8 | 姿态 **RTMPose** | 翻越/跌倒/持械的前提；当前 `pose.py` 是空壳 |
| R9 | 进程内队列 + HTTP/SSE；Redis Streams 可选 | 4–16 路无需 Kafka/NATS |
| R10 | 观测存 tracklet；片段只在事件时落盘 | 逐帧观测 86 万行/天/路 |
| R11 | 前端零构建三页；MJPEG→LL-HLS→WebRTC | 宪法硬约束；WebRTC 集群后置 |
| R12 | 两 profile 同镜像 | 小站点/大站点形态差异大 |
| R13 | **不采用**：每路常驻 VLM、Qdrant、Vue3、K8s | 成本/复杂度/宪法约束 |

---

## Phase 1：设计产物

- [`data-model.md`](./data-model.md) —— 11 个实体 + 6 张补口表、**两套正交状态机 + `display_state` 24 格矩阵**（§3.4）、V18–V19 DDL、保留期与容量纪律
- [`contracts/api.md`](./contracts/api.md) —— `/api/cameras`、`/api/live/*`、SSE 事件流
- [`contracts/observation.schema.json`](./contracts/observation.schema.json)
- [`contracts/live-event.schema.json`](./contracts/live-event.schema.json)
- [`contracts/alert.schema.json`](./contracts/alert.schema.json)
- [`contracts/ui.md`](./contracts/ui.md) —— 页面状态、事件、i18n 键、快捷键、失败态
- [`design/frontend.md`](./design/frontend.md) —— 信息架构、线框、交互流程
- [`quickstart.md`](./quickstart.md) —— 本地 1 路跑通 + E1 验证脚本

**Phase 1 后宪法复核（2026-11-01 更新）**：CT-1 已通过宪法 v1.2.0 修订关闭，Gate 无阻塞项。

---

## Complexity Tracking

| ID | 偏离/复杂度 | 为什么必须 | 更简方案为何不可行 |
|---|---|---|---|
| **CT-1** ~~关闭~~ | 边缘使用判别式专用模型（检测/跟踪/姿态/嵌入），与**旧版** Principle III 冲突 | 毫秒级边缘检测与姿态，通用 VLM 做不到实时 | **已于 2026-11-01 由宪法 v1.2.0 解决**：Principle III 改为「测量层用判别式、语义层用通用模型」，不再需要偏离豁免；本行保留仅为追溯 |
| **CT-2** | 新增常驻进程 `panoptes live`，不复用任务队列 | 任务队列是"一次性 + 租约 + 可重排"，流是"长生命周期 + 有状态" | 把流塞进任务队列会出现租约超时、重启丢状态、无法按相机查询 |
| **CT-3** | 新增 V18–V19 + V23 表（cameras/tracklets/live_events/… + live_candidates/live_verifications/live_alert_state/live_runtime_metrics） | 观测与事件必须有稳定实体与查询面 | 复用 `videos/tasks` 会让"一次分析"与"一路相机"语义混淆，且无法做相机级权限 |
| **CT-4** | 前端新增 `duty.html` + `views/duty.js` + `duty.css`（而非并入既有页面） | 值班台是全新作业面（视频墙/告警队列/证据），塞进现有历史页会破坏其 IA | 直接改 `history.html` 会与「任务列表」语义冲突；新页面仍复用既有 shell 与 token，不是新主题 |

---

## 风险与缓解（承接 spec）

| 风险 | 缓解 | 触发信号 |
|---|---|---|
| 性能不达标（E1） | 先 4 路；热路径下沉 TensorRT/C++ | 首警 p95 >10 s 或内存 >4 GB |
| 误报过高（E2） | 只上"几何可判"场景；静默期 + 去重 | FA >20 条/路/天 |
| 夜间/雨雾失效 | 相机健康 + 分级承诺；单列"不覆盖" | 夜间原语失效率 >50% |
| 许可混入 | `audit_model_licenses.py` 进 CI | 出现 AGPL/GPL 依赖 |
| 宪法未修订 | CT-1 单列，plan 评审时同步走修订 | 评审阻塞 |

---

## 验收路径（与 SC 对应）

1. `quickstart.md` 的本地 1 路 → 验证 SC-001/003/005/013 的工程部分；
2. `scripts/soak_live.py` 72 h → SC-001/010/011；
3. `scripts/smoke_live.py` 注入断网/时钟/遮挡 → SC-005/008；
4. E1/E2 实测 → 回填 SC-002/004/021 的阈值（Q5）。

---

## 复跑记录：2026-11-01 `/speckit-plan`

`setup-plan.sh` 检测到 `plan.md` 已存在（未覆盖模板），本次是对既有计划的**重评估**，不是重写。
触发变更：① 宪法 Principle III 修订至 v1.2.0；② `/speckit-analyze` 补口（87 → 116 任务）；
③ 状态机拆分为「证据状态 / 处置生命周期」两套。

| 项 | 复跑前 | 复跑后 |
|---|---|---|
| Constitution Check · III | ⚠️ 有条件通过（CT-1 待修订） | ✅ 通过（v1.2.0 分层模型） |
| Complexity Tracking · CT-1 | 活跃偏离 | ~~关闭~~（保留追溯） |
| 相机健康态 | 6 态（含 `error`） | **7 态**（去 `error`，异常归 `offline` + reason） |
| 状态机 | 一条链（suspected→confirmed→dispatched→resolved） | **两套正交 + `display_state` 24 格矩阵** |
| DDL | V18/V19 基础表 | +6 张补口表（acl/审计/订阅/水位/保留 ×2）+ **V23 四表**（候选/复核/告警/运行指标） |
| 代码树 | `live/` 11 个模块 | +`states.py` / `acl.py` / `retention.py` / `doctor.py`；`scripts/` +3 |
| Web 段 | "浅色控制台 + 深色舞台" | **全浅色 v2**（`harmony.css`） |

**Phase 0 / Phase 1 产物状态**：`research.md`（R1–R13）、`data-model.md`、`contracts/*`、`quickstart.md`、
`design/frontend.md` 均已存在，本次未重写；只把 data-model 的状态机口径与 plan 的结构同步。

**Gate 判定**：**PASS**，无非豁免项。新增验收门（宪法 III）：每条模型调用路径须能回答
「测量层还是语义层 / 阶梯哪一档 + 触发器 / 产出是数值还是结论」——已并入 `tasks.md` 中
测量层（Phase 2 的 `states.py`/`primitives.py`）与语义层（Phase 4 的触发式复核）任务的验收条件。

**仍挂起的 5 个口径**（Q1–Q5，见 spec §Clarifications）：本次按**建议默认值**推进并全部标 `provisional`，
不影响 Phase 1 产物定稿；但 **Q1（硬件基线）/ Q2（首发路数）** 会改 `SC-010` 的阈值表，
**Q3（值班台形态）** 决定是否把大屏/移动纳入 017 范围，**Q4（HLS）** 决定 `stream.py` 的
HLS 分支是必做还是 SHOULD——**这几条一旦推翻，需要重跑一次本命令**。
