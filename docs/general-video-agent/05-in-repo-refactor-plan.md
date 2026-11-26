# 05 · 本仓重构与开发落地方案（不另起炉灶）

> 决策（2026-10-31，用户确认）：**在本仓（`AIVideoPlatform` / `src/panoptes`）重构并开发，
> 不新建 `panoptes-sentinel` 独立项目。**
> 本文把 [`02-overall-system-design.md`](02-overall-system-design.md) 的组件逐个映射到本仓落点，
> 给出数据库/进程/前端/重构清单与两周 spike 计划。原 02 §9 的"新项目目录结构/技术栈"
> 由本文取代（02 保留架构视角，不再规定工程结构）。

---

## 0. 原则：重构，不重写；加法为主，改名最少

| 原则 | 含义 | 出处 |
|---|---|---|
| **extend, never rename** | 旧模块与旧字段只增不改名；新增能力进新包 | 宪法 VII |
| **旁路，不打断** | 现有 `pipeline/`（P0–P6 离线报告）保持不动；实时链路走新的 `live/`，两者共用 `perception/`、`evidence/`、`llm/` | 001/008 |
| **单一口径** | 事件、证据、评测、审计只有一套；live 与离线共用 `Event v5` 与 `Claim` | 00 附录 D |
| **契约优先，但用 Python 契约** | 用 pydantic 模型 + JSON Schema 做契约（仓库已有 `contracts/` 模式），**不引入 proto/gRPC** | 见 §2 |
| **不可替换的技术栈先不动** | Python 3.11+ / FastAPI / 零构建前端 / docker compose；要换先修宪 | 宪法「技术栈与部署」 |

**为什么不另起炉灶（一句话）**：本仓已有 71k LOC 的**证据链、Claim 生命周期、Agent 运行时、
多模态检索、任务队列与子进程隔离、多租户、预警状态机与反馈表、评测集**；新仓等于把这些
重造一遍（9–15 个月），而它们恰恰是"不做秀"的部分。

---

## 1. 02 组件 → 本仓落点映射

| 02 组件 | 本仓落点 | 动作 | 说明 |
|---|---|---|---|
| `StreamSupervisor`（RTSP/GB28181 解码、重连） | `src/panoptes/live/stream.py` | **新建** | PyAV/ffmpeg 子进程解码；GB28181 走外部 WVP+ZLMediaKit 网关转 RTSP |
| `RingBuffer`（60s 包级缓冲 + 前因回捞） | `src/panoptes/live/ringbuf.py` | **新建** | 存编码包 + 关键帧索引；按需硬解 25fps 切片 |
| `EdgePerceptionRuntime` | `src/panoptes/live/runtime.py` | **新建** | 复用 `perception/detector.py`、`perception/mot.py`、`perception/geometry.py` |
| `PrimitiveEngine`（17 原语） | `src/panoptes/live/primitives.py` + `src/panoptes/perception/{zone,stats,features}.py` | **新建 + 改造** | 复用 014 的滞留状态机、013 的停车段、008 的间隙/TTC |
| `EdgeGateway`（纳管、场景包下发） | `platform/app.py` 扩展 + `platform/live_api.py` | **新建/改造** | 复用鉴权、租户隔离、`zone_presets`、`modelconfig` |
| 时空湖仓 + 向量库 | 现有 PG/SQLite + `index_vectors` | **改造** | 新增 `tracklets`/`live_events` 等表；向量先沿用 `vector_json`，上量再 pgvector |
| `MTMCEngine`（跨机位轨迹反演） | `src/panoptes/retrieval/identity.py` | **新建** | 复用 `retrieval/` 的向量与检索设施 |
| `VLMFarm` | 现有 `llm/`（OpenAI 兼容网关） | **复用** | 可选加本地 vLLM（边缘/私有化）；先不建 GPU 农场 |
| `GuardConsole`（值班台） | `web/duty.html` | **新建** | 复用 `prototypes/duty/` 的交互原型与现有 shell |
| `Zone Studio` | `web/studio.html` + 现有 `/api/videos/{id}/zones` 扩展 `/api/cameras/{id}/zones` | **新建** | canvas 绘制 + 历史片段 dry-run |
| 四平面（控制/观测/媒体/直播） | HTTP / WebSocket+SSE / 现有对象存储预签名 / MJPEG→LL-HLS（WebRTC 后置） | **改造** | 不引入新中间件 |
| `proto/gRPC` | **不用** | — | 见 §2 |
| `NATS / Kafka` | **不用**（先进程内队列 + Redis Streams，`redis` 已是可选依赖） | — | 见 §2 |
| `Qdrant / PostGIS` | **后置**（先用现有关系库 + 向量列） | — | 见 §2 |
| `Vue3 / TS` | **不用**（零构建多页） | — | 宪法硬约束 |
| `cmd/ + internal/`（Go 布局） | `src/panoptes/live/` + `tests/` | — | Python 包结构 |

---

## 2. 为什么放弃 02 §9 的四个技术选型（以及何时再引入）

| 02 选型 | 不采用的理由 | 何时再引入 |
|---|---|---|
| **proto + gRPC** | 单仓、单语言（Python）、单团队；gRPC 的跨语言收益为 0，反而多一套代码生成/版本兼容负担。仓库已有 pydantic + JSON Schema 契约与契约测试（`contracts.py`、`tests/contract`），直接沿用即可 | 边缘改用 C++/Go 实现热路径，或引入第三方边缘厂商对接时 |
| **NATS / Kafka** | 单站点 8–64 路，进程内队列 + DB 租约已够（现有 `platform/tasks.py` 就是这个模型）；多两个中间件 = 多两个故障面与运维成本。**例外**：第三方边缘设备（对齐 ONVIF Profile M）若只吐 MQTT，则加一个**适配器**接入，不把 MQTT 作为核心总线 | 多站点/跨机房、需要 7 天以上回放、或边缘与中心解耦部署时（上 Redis Streams → Kafka） |
| **Qdrant / PostGIS** | 现有 `index_vectors.vector_json` + 余弦足够到十万级；换库要重跑索引与评测，先不换 | 向量 >50 万条，或需要带标量过滤的 ANN 时（先 pgvector，再 Qdrant） |
| **Vue3 / TS 前端** | 宪法硬约束：前端零构建（单文件 HTML/JS，多页化后仍零构建） | 不引入；如确需组件化，先修宪 |

> 一句话：**02 §9 的工程选型是为"新团队 + 新仓 + 多语言"设计的；在单仓单语言前提下，
> 它们增加的是复杂度而不是能力。**

---

## 3. 数据库迁移 V18+（加法，不改旧表语义）

> 现有迁移到 V17（`migrations.py`）。V18 起新增实时域，**全部是加法**。

```sql
-- V18 站点与相机
CREATE TABLE IF NOT EXISTS sites (
  id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, name TEXT NOT NULL,
  timezone TEXT NOT NULL DEFAULT 'Asia/Shanghai', geo_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cameras (
  id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, site_id TEXT NOT NULL,
  name TEXT NOT NULL, rtsp_url_ref TEXT NOT NULL DEFAULT '',   -- 只存引用，不存明文口令
  profile TEXT NOT NULL DEFAULT '{}',                          -- 分辨率/码率/帧率/编解码
  zones_json TEXT NOT NULL DEFAULT '[]',                       -- 多边形/绊线/方向场/标定
  state TEXT NOT NULL DEFAULT 'offline',                       -- online/offline/degraded
  last_seen_at TEXT, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS camera_states (                     -- 高时效状态，带 TTL
  camera_id TEXT PRIMARY KEY, state_json TEXT NOT NULL DEFAULT '{}',
  updated_at TEXT NOT NULL
);
-- V19 轨迹与实时事件
CREATE TABLE IF NOT EXISTS tracklets (
  id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, camera_id TEXT NOT NULL,
  t_start REAL NOT NULL, t_end REAL NOT NULL, class TEXT NOT NULL,
  polyline_json TEXT NOT NULL DEFAULT '[]', attrs_json TEXT NOT NULL DEFAULT '{}',
  crops_json TEXT NOT NULL DEFAULT '[]', reid_vec BLOB,
  site_id TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS live_events (
  id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, site_id TEXT NOT NULL,
  camera_id TEXT NOT NULL, event_type TEXT NOT NULL, capability_tier TEXT NOT NULL,
  t_start REAL NOT NULL, t_end REAL NOT NULL, severity TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'suspected',                      -- suspected/confirmed/refuted/verification-failed
  primitives_json TEXT NOT NULL DEFAULT '[]', subjects_json TEXT NOT NULL DEFAULT '[]',
  scene_json TEXT NOT NULL DEFAULT '{}', evidence_json TEXT NOT NULL DEFAULT '{}',
  coverage_json TEXT NOT NULL DEFAULT '{}', alert_id TEXT, claim_id TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS watch_rules (
  id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, camera_id TEXT NOT NULL,
  skill_id TEXT NOT NULL, params_json TEXT NOT NULL DEFAULT '{}',
  enabled INTEGER NOT NULL DEFAULT 1, version INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_live_events_owner_time
  ON live_events(tenant_id, site_id, t_start DESC);
CREATE INDEX IF NOT EXISTS idx_tracklets_cam_time
  ON tracklets(tenant_id, camera_id, t_start);
```

**与旧表的关系**：`live_events.alert_id → alerts.id`、`live_events.claim_id → claims.id`；
`tracklets → retrieval.index_records`（裁片可复用现有抽帧索引）；证据片段落 `storage_objects`
（复用预签名与保留期）。

**容量纪律**：观测不落逐帧表；`tracklets` 每路每天 1k–3k 行；`reid_vec` 先存 BLOB（512×f32=2KB），
每 tracklet 一条，不按秒存。

---

## 4. 进程形态：三个进程，一个仓

```
panoptes live --config <edge.yaml>     # 边缘常驻（新）：拉流/感知/原语/Watch/本地告警/断网缓存
panoptes serve                          # 中心 API（现有）：新增 /api/live/*、WS/SSE
panoptes worker                         # 中心执行器（现有）：离线任务队列，不变
```

- **edge profile**：`live` 进程 + 本地 SQLite（断网自治）+ NVMe 片段缓存；上行只发观测与裁片。
- **center profile**：`serve` + `worker` + PG + 对象存储；`live` 可作为"集中解码"模式跑在中心
  （大站点直接拉流，不用边缘盒子）——**同一份 `live/` 代码两种 profile**，与 00 §11.1 一致。
- **不新增第 4 个进程**：VLM 裁决走现有 `llm/` 网关调用，不另建推理服务（私有化时再上 vLLM）。

`pyproject.toml` 增加可选 extra：`live = ["av>=12", "redis>=5"]`（PyAV 解码；redis 可选）。

---

## 5. 事件与证据：复用为主，Event v5 是唯一破坏性改动

### 5.0 术语冻结（O0 契约包的第一条）

现在文档里有**三套 L0–L3**：`00`/宪法的注意力阶梯、`02` 的审思通路、第三方综合报告的处理级。
现场按错编号调参 = 直接调错层。**冻结为下表**，任何文档首次出现必须写全称：

| 编号 | 唯一含义 | 触发/输入 | 输出 | 谁在用 |
|---|---|---|---|---|
| **L0 免费信号** | 零模型本地计算（帧差/SSIM/单应/光流） | 全量帧 | 时间导航与候选 | 00、宪法、`signals/` |
| **L1 粗筛** | 窗口级 VLM 初筛（现有 P1） | L0 候选 | 有无异常 | 00、`pipeline/p1_sweep.py` |
| **L2 聚焦审问** | 局部帧 + 定向提问（现有 P2） | L1 命中 | 结构化判读 | 00、`pipeline/p2_focus.py` |
| **L3 视觉增强** | ROI 裁切/超分/视觉提示（L3a/b/c） | L2 需要细看 | 更清晰的证据 | 00、宪法 |
| **L4 测量收口** | 确定性测量（间隙/TTC/质心/姿态角） | L2/L3 | 可辩驳的数值 | 00、`perception/` |

**改名（不再是 L 系列）**：

- `02` 的审思通路 → **R1 时序回溯 / R2 中央凹抠图 / R3 VLM 判读**（Retrieve / Refine / Reason）；
- 第三方报告的「四级」→ **S0 粗扫 / S1 二检 / S2 判读 / S3 关联**（Stage）。

### 5.1 事件与证据的复用与迁移

| 对象 | 处理 | 迁移策略 |
|---|---|---|
| `Observation` / `Claim` / `Citation` | **复用**（`evidence/models.py`） | 新增 `source.type = "camera"`，无需改结构 |
| `Event`（v3，4 值闭集） | **升 v5**（00 附录 D） | 新增 `models/event_v5.py`；v3 读取走 adapter；旧产物不重写 |
| `alerts` 状态机 | **复用**（`platform/alerts.py`） | 新增 `live_event_id`；状态机与转换表不改 |
| 证据三元组 | **复用** | live 事件必须带 `clip + measurement + quote`，或显式 `verification-failed` |
| 场景包 | **升 pack v2** | 在 `scenario/schema.py` 增 `primitives/skills/records` 字段（加法），旧包默认空 |

**破坏性改动的边界**：只有 `models/event.py` 的 `EventType` 闭集需要放宽。做法：
`EventType` 保留为"核心类型"（兼容旧代码），新增 `event_type: str` + 注册表校验；
旧字段 `type` 继续存在（由 `event_type` 映射），**报告与检索不需要改**。

---

## 6. 前端：零构建四页，不重写 shell

| 页面 | 文件 | 复用 | 优先级 |
|---|---|---|---|
| 值班台 | `web/duty.html` + `web/duty.js` | `prototypes/duty/` 的布局与交互、现有 i18n/主题/登录态 | P0 |
| Zone Studio | `web/studio.html` | 现有 `web/analysis.html` 的播放器、`zone_presets` API | P0 |
| 轨迹沙盘 | `web/trajectory.html` | 检索页（`search.html`/`space.html`）的交互；地图先用 SVG/Canvas | P1 |
| 案卷复盘 | 复用 `web/report.html` + `dossier.html` | 现有报告页 | P1 |

**播放方案（不引入 WebRTC 集群）**：第一版用 **MJPEG over HTTP**（2–5 fps 预览，实现 20 行）
+ **LL-HLS/片段回放**（证据回看）；点击"实时"再按需拉高帧率。WebRTC 只在客户要求低延迟直播时
再引入 ZLMediaKit（外部组件，不进核心仓）。

---

## 7. 重构清单（按模块，含动作/风险/顺序）

| 顺序 | 模块 | 动作 | 风险 | 备注 |
|---|---|---|---|---|
| 1 | `models/event.py` | 放宽 `EventType` + 新增 `event_type`/`primitives`/`coverage` | **中**（全局引用多） | 先加字段与 adapter，不改旧序列化 |
| 2 | `platform/migrations.py` | V18–V19 新表 | 低 | 全部加法 |
| 3 | `live/`（新包） | stream/ringbuf/runtime/primitives/watch | 中 | 复用 perception，不复制算法 |
| 4 | `platform/app.py` | `/api/cameras`、`/api/cameras/{id}/zones|state|health`、`/api/live/events`(SSE) | 低 | 走现有鉴权与租户隔离 |
| 5 | `perception/pose.py` | 补 RTMPose（当前 `estimate()` 返回 None） | 低 | Apache-2.0，ONNX |
| 6 | `perception/detector.py` | 增加 RF-DETR 适配（N/S/M/L） | 低 | 许可白名单内；保留 YOLOX 兜底 |
| 7 | `retrieval/identity.py` | tracklet gallery + 时空门控 | 中 | 先站点级，后跨站 |
| 8 | `agent/harness/specs.py` | 新增只读工具：`list_cameras`/`query_observations`/`get_clip`/`get_camera_state` | 低 | 写操作（启停 Watch）需确认 |
| 9 | `eval/` | live 指标：FA/24h、MTTD、人审通过率、影子模式 | 中 | 必须与 O0 同步，不能后置 |
| 10 | `web/` | duty/studio/trajectory 三页 | 中 | 零构建 |

**不动**：`pipeline/`（P0–P6）、`scenario/packs/*` 的领域词、`platform/tasks.py` 的任务模型、
`evidence/` 的 Claim 状态机、`llm/` 的路由与台账。

---

## 8. 两周 in-repo spike（先验证，不立项）

| 天 | 落地文件 | 产出 | 验收 |
|---|---|---|---|
| D1–D2 | `models/event_v5.py`、`live/contracts.py`（pydantic） | 契约 + 校验器 + 单测 | 旧事件能读、新事件能写 |
| D3–D5 | `live/stream.py`、`live/ringbuf.py`、`live/runtime.py` | 1 路 RTSP（mediamtx 模拟）跑通检测+跟踪 | 24h 内存平稳；CPU/带宽有数 |
| D6–D7 | `live/primitives.py`（P01/P02/P04）、`live/watch.py` | 区域滞留 + 逆行 + 去重/静默 → `live_events` | 端到端一条事件 |
| D8–D9 | `live/foveal.py` + 现有 `llm/` | 6 张裁片 → VLM `yes/no/uncertain` | P50/P95 裁决时延、token 实测 |
| D10 | `platform/live_api.py` + `web/duty.html`（最小） | SSE 推送 + 告警卡片 | 浏览器可见、可点开证据 |
| D11–D14 | `scripts/soak_live.py` | 24h soak + 断网 1h + 误报计数 | **一张真实数字表** |

**spike 退出标准**（达不到就改假设，不改验收）：

1. 1 路 1080p RTSP 连续 24 h 不掉线，内存增长 <5%；
2. 原语触发 → 告警落库 p95 ≤5 s（对齐 00 SLO-1）；
3. 前因回捞（触发前 10 s）生成 25 fps 切片 ≤2 s；
4. 裁片裁决 p95 ≤3.5 s；
5. 观测流 + 裁片带宽 ≤30 KB/s/路；单路内存 ≤300 MB（x86 8 核，不含 GPU）；
6. 一天内可手动标注并统计出 **FA/24h/路** 与样本量。

---

## 9. 与 00 路线图的映射（O0–O4 不变）

| 阶段 | 本仓交付 | 验收（沿用 00） |
|---|---|---|
| O0 | `live/` + V18 表 + `/api/live/*` + duty 最小页 + live 指标 | 1 路 24h、首警 p95 ≤5 s、可回放可标注 |
| O1 | Event v5 全量 + 17 原语 + pack v2 + 三套旧结构迁移 | 新增场景零核心改动；旧报告不回归 |
| O2 | `retrieval/identity.py` + 站点级 MTMC + 合规分级 | IDF1/纯度/人审工作量实测 |
| O3 | 触发式 VLM + 多尺度记忆 + 事件链 + 风险分级 | 三类难场景有数字 |
| O4 | 风险评分 + 影子模式 + 多站点 + 成本账本 | 每路每天成本；FA/h |

---

## 10. 不做什么（本次决策后的明确边界）

- ❌ 不新建 `panoptes-sentinel` 仓、不引入 Go/C++ 边缘（先用 Python 验证，CPU 成瓶颈再优化热路径）；
- ❌ 不引入 proto/gRPC、NATS/Kafka、Qdrant/PostGIS、Vue3（见 §2）；
- ❌ 不重写 `pipeline/` 与报告体系（P0–P6 保持）；
- ❌ 不做"全城"（v1 站点级 8–64 路；全城作为 L2 项目制）；
- ❌ 不做安全联锁（GPIO 急停移出 v1，只输出请求信号给客户既有安全 PLC）；
- ❌ 不按秒上传 ReID 向量（按 tracklet，裁片随行）。

---

## 11. 文档同步状态

| 文档 | 动作 | 状态 |
|---|---|---|
| `02-overall-system-design.md` | 顶部加"实施前必读"横幅；§9 标注"已被 05 取代"；§10.1 标注"已拍板 B" | ✅ 已完成 |
| `04-design-review-02.md` | §6 标注决策已定（B+ 本仓重构），A/B/C 降级为决策依据 | ✅ 已完成 |
| `00-research-gap-roadmap.md` | 文档地图加 05；§11.3 记录"不另起炉灶"；§5.4/§6 吸收前因回捞/中央凹/Zone Studio | ✅ 已完成 |
| `01-primitive-catalog.md` | 17 原语与 02 §1.1 的编号一致，无需改 | ✅ 无需改 |
| `.specify/memory/constitution.md` | Principle III 修订（边缘允许判别式模型做测量）+ 新增 Principle X（观测可查询） | ⏳ **待执行**（O1 前置） |

**下一步建议**（按仓库 SDD 纪律，规格先于代码）：

1. 写 `specs/017-live-video-agent/spec.md`（用户故事 + 验收标准，约 1–2 天）；
2. 跑 `speckit-plan` 出 `plan.md`（含 Constitution Check 与 Complexity Tracking）；
3. 再执行 §8 的两周 spike——spike 的产物直接作为 017 的 fixture 与基线数字；
4. 同时开一条**并行的零风险线**：`perception/detector.py` 加 RF-DETR 适配、`perception/pose.py` 补
   RTMPose（两项都不改现有链路，可独立合并）。
