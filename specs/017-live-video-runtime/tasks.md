---
description: "Task list for 017 在线视频运行时（live · O0 在线底座）"
---

# Tasks: 在线视频运行时（Live Video Runtime · O0）

**Input**: Design documents from `/specs/017-live-video-runtime/`
**Prerequisites**: [plan.md](./plan.md)（必需）· [spec.md](./spec.md)（用户故事）· [research.md](./research.md) · [data-model.md](./data-model.md) · [contracts/](./contracts/) · [quickstart.md](./quickstart.md) · [design/frontend.md](./design/frontend.md)

**Tests**: 本仓库的 CI 门禁是 `pytest tests/unit tests/integration tests/contract`（AGENTS.md「修改前检查」），
所以**契约与纯函数必须有测试**；业务链路的 E2E 以 `scripts/smoke_live.py` + quickstart 手工验收为准，不写 flaky 自动化。

**Organization**: 按用户故事分阶段，每个故事可独立验收。

## Format: `[ID] [P?] [Story] Description`

- **[P]**: 可并行（不同文件、无未完成依赖）
- **[Story]**: 所属用户故事（US1–US6），Setup/Foundational/Polish 阶段不标
- 每条都带**确切文件路径**

## 已落地的部分（不要重复实现）

| 已完成 | 位置 | 说明 |
|---|---|---|
| 值班台前端 | `web/duty.html` + `web/app/views/duty.js` + `web/app/duty.css` | 6 路机位墙、KPI 四卡、`alert/cam` 双模式证据卡、毛玻璃播放器、就地提问；**未接后端**，用内置演示数据并显示「示例数据 · 未接实时接口」徽章 |
| 视觉体系 v2 | `web/app/harmony.css` + `web/app/tokens.css` | 全局质感层，21 个页面已加载 |
| API/事件/UI 契约 | `contracts/api.md` · `observation|live-event|alert.schema.json` · `contracts/ui.md` | 设计产物，尚无实现 |
| 设计输入 | `docs/general-video-agent/00–10` | 研究/原语/数据/工程清单 |

> 因此 **US-Duty（值班台骨架）不单列用户故事**：它的"接线"任务分散在 US1（机位与实时画面）、
> US2（告警队列与证据卡）、US4（降级显示）里，指向 `web/app/views/duty.js` 的具体改造点。

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: 建包、建目录、建配置与脚本骨架；不写业务逻辑。

- [ ] T001 新建 `src/panoptes/live/__init__.py`，导出 `__all__`（`runtime/stream/ringbuf/sampler/observer/events/watch/health/sync/cost`），与 `pipeline/` 并列而不嵌套
- [ ] T002 [P] 在 `src/panoptes/cli.py` 增加 `live` 子命令占位（`--config`/`--profile`/`--once`），跑 `panoptes live --help` 不报错
- [ ] T003 [P] 在 `pyproject.toml` 增加 `av`（PyAV）依赖与 `[project.optional-dependencies].live` 分组；`panoptes doctor` 增加 av 探测项
- [ ] T004 [P] 新建 `src/panoptes/live/config.py`：`LiveSettings`（profile=edge|central、ring_seconds、sample_fps、api_port、queue_dir、token_budget_per_day），从 `var/` 与 env 读取，**不落任何凭证到磁盘**
- [ ] T005 [P] 在 `src/panoptes/platform/migrations.py` 注册 V18 / V19 迁移版本号（只占位，DDL 在 Phase 2）
- [ ] T006 [P] 新建 `tests/live/__init__.py` 与 `tests/live/conftest.py`：提供 30s 合成流（`var/demo_corpus/bulk/demo_subway_017678ae.mp4` 循环）与临时 SQLite
- [ ] T007 [P] 新建 `scripts/smoke_live.py` 骨架（mediamtx 起停 + ffmpeg 循环推流 + 健康检查），先只做 `--dry-run`
- [ ] T008 [P] 新建 `scripts/soak_live.py` 骨架（24/72h 采样 RSS/CPU/句柄，导出 CSV）
- [ ] T009 [P] 新建 `src/panoptes/live/retention.py` 与 `src/panoptes/live/acl.py` 模块骨架（docstring + `NotImplementedError`），在 `__init__.py` 的 `__all__` 登记

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: 数据模型、事件 v5、拉流/缓冲/采样内核。**任何用户故事开工前必须完成。**

**⚠️ CRITICAL**: US1–US6 全部依赖本阶段。

**⚠️ 2026-11-01 `/speckit-analyze` 补口说明**：本阶段末尾的 **T025–T033** 是分析后补的（对应 12 条零覆盖 MUST）。
其中 **T025（两套状态机）、T026（健康态 7 值）、T027–T031（6 张补口表）、T032（`live_events` 增列）
属于表结构，必须与 T010/T011 一批落地**，否则 DDL 要改两遍。T025/T026 是**口径冻结**：先定枚举再写表。

### 数据层

- [ ] T010 按 [data-model.md](./data-model.md) 的 V18 DDL 落地 `cameras` / `sites` / `camera_calibrations` / `camera_health` / `coverage_gaps` 五张表（`src/panoptes/platform/migrations.py`），含 `tenant_id + site_id` 索引
- [ ] T011 [P] 落地 V19 DDL：`live_observations`（1 Hz，**无 ReID 向量**）/ `live_tracklets` / `live_events`（v5 骨架）/ `live_alerts` / `live_outbox` / `live_cost_ledger`
- [ ] T012 [P] 在 `src/panoptes/models/event_v5.py` 实现 `EventV5`：开放 `event_type`、`primitives[]`、`capability_tier`(A/B/C)、`coverage`、`state`(suspected|confirmed|refuted|verification-failed)、`dedup_key`；与既有 `models/event.py`(v3) 之间只加 adapter，**不改 v3 语义**
- [ ] T013 [P] `EventV5` ↔ `contracts/live-event.schema.json` 的双向校验测试（`tests/contract/test_live_event_schema.py`）

### 采集内核

- [ ] T014 实现 `src/panoptes/live/stream.py`：RTSP 主通道、HLS 兜底、指数退避重连（1s→2s→4s→8s→30s 封顶）、PTS→墙钟换算、NTP 偏差测量（阈值 200 ms）
- [ ] T015 实现 `src/panoptes/live/ringbuf.py`：**包级** 60 s 环形缓冲（不是解码帧），按关键帧对齐切段，提供 `pull(before_s, after_s)` 回捞接口
- [ ] T016 [P] `tests/unit/test_ringbuf.py`：回捞边界（触发点恰在段首/段尾）、内存占用与 `ring_seconds` 成正比、丢包不崩
- [ ] T017 实现 `src/panoptes/live/sampler.py`：3–5 fps 抽帧 + 运动门控（静止画面降频）+ 丢帧/漂移统计
- [ ] T018 [P] `tests/unit/test_sampler.py`：静止 30 s 的抽帧数显著低于运动段；时间戳单调
- [ ] T019 实现 `src/panoptes/live/bus.py`：进程内 `asyncio.Queue` 的按相机分片队列 + 背压（满时丢弃**观测**而不是事件），保留 Redis Streams 的接口形状但不实现
- [ ] T020 实现 `src/panoptes/live/runtime.py`：每相机一个执行单元，串起 stream→sampler→`perception/`（复用 YOLOX/RF-DETR 适配）→tracklet 汇总；异常只影响本相机
- [ ] T021 [P] `tests/unit/test_runtime_isolation.py`：一路相机抛异常，其他相机观测仍连续

### 契约与骨架

- [ ] T022 [P] 在 `src/panoptes/platform/live_api.py` 建路由骨架并在 `platform/app.py` 挂载：`/api/cameras`（GET/POST）、`/api/cameras/{id}/health`、`/api/cameras/{id}/live.mjpg` 返回 501 + `capability_gap`
- [ ] T023 [P] `tests/contract/test_live_api.py`：路由存在、未鉴权 401、跨租户 404（与不存在同形）
- [ ] T024 [P] 定义 `Alert`（`contracts/alert.schema.json`）与 `Observation`（`observation.schema.json`）的 pydantic 模型，放在 `src/panoptes/live/contracts.py`，并加 schema diff 测试
- [ ] T025 **冻结两套状态机 + 对外单一状态**：`live_events.evidence_state`（4 值：`suspected|confirmed|refuted|verification-failed`）与 `alerts.status`（6 值：`open|acknowledged|dispatched|reviewing|resolved|false_positive`，**`escalated` 只做标记不入枚举**）分表分字段；实现 `src/panoptes/live/states.py::display_state()`（4×6=24 格矩阵，含 3 格不变量违例，见 data-model §3.4）+ zh/en 词条；**唯一写入入口** `transition_evidence()` / `transition_lifecycle()`，其它位置直写由 `tests/unit/test_state_write_path.py` 扫描源码判失败；`tests/unit/test_event_state_machine.py` 穷举 24 格（M1）
- [ ] T026 **冻结健康态 7 值枚举** `online|offline|degraded|frozen|occluded|blurred|shifted`：`src/panoptes/live/health.py::HealthState` + DDL CHECK 约束；**不含 `error`**（异常归 `offline` + 原因）（M2）
- [ ] T027 [P] V18 增表 `camera_acl`（相机级权限，`camera_id='*'` 表示全站）+ 权限判定纯函数 `src/panoptes/live/acl.py`（FR-031）
- [ ] T028 [P] V18 增表 `clip_access_audit`，`platform/live_api.py` 在片段下发处**同事务**写审计（FR-032 / SC-016）
- [ ] T029 [P] V18 增表 `config_audit`：相机配置写入必须同事务写 `{actor, diff_json, version}`（FR-048）
- [ ] T030 [P] V19 增表 `camera_subs`（订阅持久化，崩溃恢复读它）+ `retention_policy` / `deletion_receipt`（FR-040 / FR-058 的表侧）
- [ ] T031 [P] V19 增表 `disk_watermark`（磁盘水位与淘汰留痕，FR-012 的表侧）
- [ ] T032 `live_events` 增列 `timing_json` / `escalation_json`；`evidence_clips` 增 `transcode_params`（FR-046 / FR-009）
- [ ] T033 [P] `tests/integration/test_migrations_live.py`：V18/V19 up→down→up 幂等、枚举 CHECK 生效、跨租户索引存在（覆盖上面 8 条的表侧）

**Checkpoint**: 库表、事件 v5、拉流/缓冲/采样可用 —— 用户故事可以并行开工。

---

## Phase 3: User Story 1 - 接入一路真实流并让它 24 小时不掉线 (Priority: P1) 🎯 MVP

**Goal**: 登记一个站点与一路相机，`panoptes live` 起后 30 s 内值班台能看到画面与目标框，断流/重启能自愈。

**Independent Test**: 只跑这一路、不做告警，观察 24–72 h：`/api/cameras/{id}/health`、恢复次数、RSS/CPU、`live_observations` 条数。

### Implementation

- [ ] T034 [US1] `src/panoptes/live/health.py`：相机 6 态状态机（`online|degraded|offline|frozen|occluded|error`）+ 最近一次状态变化原因与时间
- [ ] T035 [US1] `src/panoptes/platform/live_api.py`：`GET /api/cameras`、`POST /api/cameras`（RTSP 地址仅存加密/掩码，返回时脱敏）、`GET /api/cameras/{id}`、`PATCH`、`DELETE`
- [ ] T036 [US1] `src/panoptes/platform/live_api.py`：`GET /api/cameras/{id}/live.mjpg`（multipart MJPEG，带目标框叠加，5 fps，鉴权 + 租户隔离）
- [ ] T037 [US1] `src/panoptes/live/daemon.py`：`panoptes live` 主循环，优雅退出（SIGTERM 落盘队列 + 关闭流）、单相机故障不退出进程
- [ ] T038 [US1] `src/panoptes/live/observer.py`：tracklet 汇总 + 1 Hz 观测落库（`live_observations`，**不写 ReID 向量**），观测 JSON 体积对齐 283 B 量级
- [ ] T039 [US1] `src/panoptes/live/stream.py`：断流 60 s 自动重连（≤10 s 恢复）+ 断流区间写 `coverage_gaps`
- [ ] T040 [US1] `web/app/views/duty.js`：把 `DEMO_CAMS` 换成 `GET /api/cameras`；`<video>` 换成 `live.mjpg`；保留无后端时的演示回退与「示例数据 · 未接实时接口」徽章
- [ ] T041 [US1] `web/app/views/duty.js`：机位格显示真实 `health` 与恢复状态（"已恢复 · 断流 43s"）
- [ ] T042 [P] [US1] `tests/integration/test_live_ingest.py`：合成流 60 s → 观测落库、health=online、断流 10 s 后恢复
- [ ] T043 [P] [US1] `tests/contract/test_cameras_api.py`：字段、脱敏（不返回 RTSP 明文密码）、跨租户 404
- [ ] T044 [US1] `scripts/smoke_live.py`：mediamtx + ffmpeg 循环推流 → 断言 30 s 内 health=online 且能看到 MJPEG 首帧
- [ ] T045 [US1] `scripts/soak_live.py`：跑 24 h 输出 RSS/CPU/句柄 CSV，含"相对起始增长"列
- [ ] T046 [US1] FR-040 崩溃恢复：`src/panoptes/live/daemon.py` 启动时读 `camera_subs` 恢复订阅，未完成事件按 `evidence_state` 续跑，**不重复派单**
- [ ] T047 [P] [US1] `tests/integration/test_crash_recovery.py`：`kill -9` 后重启 → 订阅恢复、事件不重复、缺口如实登记（FR-040）
- [ ] T048 [US1] FR-042 启动前置检查：源可达 / 磁盘余量 / 时钟偏差 / 模型可用；不通过则**拒绝启动或降级并声明**（`live/daemon.py` + `live/doctor.py`）
- [ ] T049 [US1] FR-041 `GET /live`、`GET /ready` + 单相机健康（含 `last_frame_at`）端点，接入 `platform/live_api.py` 与 deploy 健康检查

**Checkpoint**: 单路 24 h 不掉线可演示（E1 的一半）。

---

## Phase 4: User Story 2 - 告警自带"前因"，值班员 5 秒内能判断 (Priority: P1)

**Goal**: 滞留等原语触发时，1 s 内把"事件 + 前 10 s 片段 + 6 张裁片 + 测量 + 原话"推到值班台。

**Independent Test**: 构造一次 10 s 滞留，量"触发→可见"延迟与"前因片段是否覆盖触发前 10 s"。

### Implementation

- [ ] T050 [P] [US2] `src/panoptes/live/primitives.py`：实现 P01/P02/P04/P09/P12/P16 六个原语的**纯函数**判定（输入 tracklet + 区域 + 阈值，输出 primitive 结果 + 测量值），P10 留 TODO
- [ ] T051 [P] [US2] `tests/unit/test_primitives.py`：每个原语的正/负样本 + 阈值边界（滞留 9.9s vs 10.1s）
- [ ] T052 [US2] `src/panoptes/live/watch.py`：常驻规则求值（区域 + 原语 + 阈值）、规则热更新（版本号变更即生效，不重启）
- [ ] T053 [US2] `src/panoptes/live/events.py`：事件 v5 生命周期 `suspected→confirmed|refuted|verification-failed`、`dedup_key` 去重（同目标同区域连续滞留 → 1 条）、静默期（默认 10 min，`live_alerts.silenced`）
- [ ] T054 [US2] `src/panoptes/live/ringbuf.py` + `events.py`：**前因回捞**——事件落定时回捞触发前 10 s 包段，重封装成可播放片段
- [ ] T055 [US2] `src/panoptes/live/foveal.py`：中央凹裁片（bbox×1.5 → 256×128 与 512×512 两档），6 张 ≈60–90 KB，供 VLM 复核
- [ ] T056 [US2] `src/panoptes/live/events.py`：触发式 VLM 复核（只对 tier=A/B 的候选、每日 token 预算内），复核结果写 `state` + 原话，失败写 `verification-failed`
- [ ] T057 [US2] `src/panoptes/platform/live_api.py`：`GET /api/live/alerts?status=open`、`GET /api/live/events/{id}`、`POST /events/{id}/ack|reject`（幂等）、`GET /events/{id}/clip?token=`（受权、短 TTL）
- [ ] T058 [US2] `src/panoptes/platform/live_api.py`：SSE `GET /api/live/stream`（`event: alert`，带 `Last-Event-ID` 补拉）
- [ ] T059 [US2] `web/app/views/duty.js`：告警队列接 SSE（断线转 30 s 轮询 + 顶部黄条"实时连接中断"），ack/reject 改为乐观更新 + 失败回滚；**状态徽章只渲染后端给的 `display_state`**，不在前端拼状态词
- [ ] T060 [US2] `web/app/views/duty.js`：证据卡接真实裁剪片段、6 张裁片、测量值与原话；未复核显示"未复核"而不是空白
- [ ] T061 [P] [US2] `tests/integration/test_alert_flow.py`：合成滞留 → 事件 1 条（不是每帧一条）→ ack 幂等 → 静默期内不重复弹窗但入库
- [ ] T062 [P] [US2] `tests/contract/test_alerts_api.py`：`live-event.schema.json` / `alert.schema.json` 一致；`GET /events/{id}/clip` 无 token 401
- [ ] T063 [US2] 记录并写入 `quickstart.md` 的实测：触发→可见延迟（目标 p95 ≤5 s，**标 provisional**）
- [ ] T064 [US2] `web/app/views/duty.js`：`AskBar` 的上下文带上真实 `event_id/camera_id`（复用 `/api/agent/chat`，不新增对话通道）
- [ ] T065 [US2] FR-021 `uncertain` 作为合法结论：`live/primitives.py` 输出三态（是/否/看不清），`live/events.py` 落 `suspected` 且 `quotes` 写明"看不清"，**禁止强行二选一**
- [ ] T066 [US2] FR-025/FR-026 驳回原因枚举 `same_shape|legit_semantics|unclear|other` + **派单唯一索引**（同一 `live_event` 至多一行 `dispatched`，并发先到），补契约测试
- [ ] T067 [US2] FR-009/FR-010 证据片段：转码时记录 `transcode_params{codec,crf,preset,elapsed_ms}`；`sha256` 校验端点 + 篡改检测测试

**Checkpoint**: 值班台能"看一眼就判断"，无需回看录像。

---

## Phase 5: User Story 3 - 断网时边缘照常报警，恢复后不重不漏 (Priority: P1)

**Goal**: 断网 1 h 期间本地告警照常，恢复后 5 min 内补传完，中心重复事件 = 0。

**Independent Test**: 注入 1 h 断网，统计本地告警数 / 补传数 / 重复数 / 补传耗时。

### Implementation

- [ ] T068 [US3] `src/panoptes/live/sync.py`：本地 outbox（`live_outbox`）落盘、按 `event_id + content_hash` 幂等、指数退避重试
- [ ] T069 [US3] `src/panoptes/live/sync.py`：片段与裁片的分片上传（`/api/live/ingest`），断点续传（Range）
- [ ] T070 [US3] `src/panoptes/platform/live_api.py`：`POST /api/live/ingest`（幂等键 + 内容哈希），同 ID 不同内容 → 保留双方 + 冲突记录
- [ ] T071 [US3] `src/panoptes/live/sync.py`：补传速率限额与并发上限（默认 2 并发，避免把有限上行打满）
- [ ] T072 [P] [US3] `tests/integration/test_offline_sync.py`：断网 5 min（缩短版）→ 本地告警可见 → 恢复后补传，重复 0；篡改内容 → 冲突两条
- [ ] T073 [P] [US3] `tests/unit/test_outbox_idempotency.py`：同一事件重复入队只产生一条待传记录
- [ ] T074 [US3] `web/app/views/duty.js`：页脚显示"待补传 N 条 / 已同步"（`/api/live/sync/status`）
- [ ] T075 [US3] `docs/general-video-agent/`：把断网时长与补传实测写进 `validated` 段落，**未实测前标 provisional**

**Checkpoint**: 断网不再等于失明。

---

## Phase 6: User Story 4 - 相机坏了，系统要说"看不见"，而不是"没事" (Priority: P2)

**Goal**: 遮挡/失焦/冻结/偏移/偏色 1 min 内变 `degraded`，期间不产出"未检出"结论。

**Independent Test**: 注入遮挡/冻结帧，检查状态迁移与结论抑制。

### Implementation

- [ ] T076 [US4] `src/panoptes/live/health.py`：遮挡（大面积恒定）、冻结（帧差≈0）、失焦（高频能量骤降）、偏移（背景位移）、偏色（通道均值漂移）五个探测器
- [ ] T077 [US4] `src/panoptes/live/health.py`：NTP 偏差 >200 ms → 事件标 `time_untrusted`，跨机位关联不使用该时间戳
- [ ] T078 [US4] `src/panoptes/live/events.py`：`degraded` 期间**抑制**"未检出"型结论，并写 `coverage_gaps`（disabled/skipped/unmeasured 三态）
- [ ] T079 [US4] `src/panoptes/platform/live_api.py`：`GET /api/live/coverage?date=`（缺口列表 + 时长）
- [ ] T080 [US4] `web/app/views/duty.js`：降级格显示原因（遮挡/冻结/雨雾）+ 覆盖缺口计数；KPI「今日覆盖缺口」接真实值
- [ ] T081 [P] [US4] `tests/unit/test_health_probes.py`：五类注入各自能触发，误触发率（正常画面 10 min 不误报）
- [ ] T082 [P] [US4] `tests/integration/test_degradation.py`：遮挡 30 s → degraded → 期间无"未检出"结论 → 恢复后自动回 online
- [ ] T083 [US4] FR-012 磁盘水位与淘汰：`src/panoptes/live/retention.py` 按"最旧优先"淘汰缓冲与片段，写 `disk_watermark` 并**告警**，禁止静默停写
- [ ] T084 [US4] FR-049 标定失效闸门：镜头/位置/分辨率变化 → 置 `calibration_invalidated` + **暂停该相机自动事件** + 值班台提示"需重新标定"

**Checkpoint**: "看不见"永远可见。

---

## Phase 7: User Story 5 - 每一路每天花多少钱、看了多少，能算出来 (Priority: P2)

**Goal**: 24 h 后导出每路的观测字节/片段字节/调用次数/token/告警条数；到上限就降级不超支。

**Independent Test**: 跑 24 h 导出台账，与手工统计对账（±20%）。

### Implementation

- [ ] T085 [US5] `src/panoptes/live/cost.py`：逐项记账（观测字节、片段字节、上行字节、VLM 调用、token、告警数），写 `live_cost_ledger`
- [ ] T086 [US5] `src/panoptes/live/cost.py`：每日 token 上限熔断 → 停 VLM、降级为"规则判定 + 未复核"，**不静默超支**（超支写 `quota_overrun`）
- [ ] T087 [US5] `src/panoptes/platform/live_api.py`：`GET /api/live/cost?from=&to=&camera_id=` 与 `GET /api/live/cost/export.csv`
- [ ] T088 [US5] `web/app/views/duty.js`：KPI「今日 VLM」接真实调用次数与费用；页脚带宽改真实值
- [ ] T089 [P] [US5] `tests/unit/test_cost_ledger.py`：并发写入不丢、熔断后 `state=verification-failed` 而非 confirmed
- [ ] T090 [US5] `docs/general-video-agent/09-dataset-registry-and-readiness.md` 风格的容量表：按实测单路成本外推 100 路，**标注 estimated**
- [ ] T091 [US5] FR-043 `/metrics` 文本端点：每相机 `fps/latency_ms/frame_drop_ratio`、事件/告警计数、队列长度（Prometheus 文本格式）
- [ ] T092 [US5] FR-046 事件耗时分位：`timing_json` 写入（原语→告警、复核耗时）+ `GET /api/live/cost/timing` 汇总 p50/p95

**Checkpoint**: 能报价（含误差声明）。

---

## Phase 8: User Story 6 - 同一份代码，既能跑在盒子上，也能跑在机房 (Priority: P2)

**Goal**: 同一镜像 `edge` / `central` 两种 profile，同一批流产出可比。

**Independent Test**: 两 profile 跑同一批测试流，事件集合比对（允许 ms 级时间差）。

### Implementation

- [ ] T093 [US6] `src/panoptes/live/config.py`：profile 差异表（edge=本地缓存+本地告警+裁片上行；central=直连多路+观测入库）
- [ ] T094 [US6] `src/panoptes/live/daemon.py`：`--profile edge|central` 校验与启动自检（edge 要求可写队列目录，central 要求 DB 可达）
- [ ] T095 [US6] `src/panoptes/live/daemon.py`：profile 冲突检测（同一相机被两个 central 抢占 → 拒绝并给原因）
- [ ] T096 [P] [US6] `tests/integration/test_profiles.py`：两 profile 跑同一段合成流，事件集合一致（忽略时间戳毫秒）
- [ ] T097 [US6] `deploy/`：edge 与 central 两份 compose/环境样例（**不含任何凭证**，用 env 占位）
- [ ] T098 [US6] FR-052 干跑：用最近 10 分钟历史片段跑同一规则，输出"会产生几条"，**不写真实告警**（`live/watch.py --dry-run` + 报告）

**Checkpoint**: 一套代码两种形态。

---

## Phase 9: Polish & Cross-Cutting Concerns

**Purpose**: 宪法门禁、双语、降级文案、文档与演示收口。

- [ ] T099 [P] 双语完备：新增用户可见字符串（相机状态、缺口原因、告警动作、错误码）全部 zh/en，`panoptes audit` 缺翻 0
- [ ] T100 [P] 凭证纪律：`/api/cameras` 的 RTSP 地址落库加密、读出脱敏；日志/审计/测试快照不出现明文（`tests/contract/test_camera_secrets.py`）
- [ ] T101 [P] 租户隔离复查：`live_*` 所有查询强制 `tenant_id`（内容再加 `user_id`），跨租户与不存在同形 404
- [ ] T102 [P] 诚实降级文案统一：`degraded/verification-failed/time_untrusted/coverage_gap` 在 API、UI、报告三处口径一致
- [ ] T103 `src/panoptes/live/primitives.py`：P10（攀越/翻越）补实现或在包清单里显式标 `not_implemented`
- [ ] T104 [P] `specs/017-live-video-runtime/quickstart.md` 全流程走一遍并回填实测（E1：4 路 RTSP 的首警延迟/带宽/内存）
- [ ] T105 [P] 更新 `docs/frontend-visual-system.md`：值班台从"演示数据"变为"真接线"的差异点
- [ ] T106 更新 `AGENTS.md` 的 017 段：从"代码未动"改为实际状态（并把未验证项列清）
- [ ] T107 新增 `specs/017-live-video-runtime/validation.md`：E1（延迟/带宽/内存）、E2（30 段自拍 → FA/24h）实测记录；**未跑就写"未跑"**
- [ ] T108 `pytest tests/unit tests/integration tests/contract -q` + `python web/tools/smoke.py` 全绿，结果贴进 validation
- [ ] T109 宪法 Principle III 修订（边缘判别式模型做测量）落地或明确阻塞说明
- [ ] T110 [P] FR-053 `scripts/live_doctor.py`：30 s 内对"源可达/权限/磁盘/时钟/模型"给可读结论（SC-020），并用 4 类人为故障各验证一次
- [ ] T111 [P] FR-055 事件名与处置指引必须来自 `scenario/packs/` 双语词条，加测试禁止代码内硬编码领域词
- [ ] T112 [P] FR-057 许可白名单审计接入 CI：`scripts/audit_model_licenses.py` 跑 `var/models/manifest.yaml` + 依赖树，AGPL/GPL/CC-BY-NC 零阻塞（SC-018）
- [ ] T113 FR-058 保留期执行与删除：按 `retention_policy` 定期清理 + "立即删除某相机全部数据"（级联 + `deletion_receipt` 回执），带测试
- [ ] T114 SC-010 4 路 1080p@5fps 资源实测（CPU ≤70%、RSS ≤2 GB）+ 8 路**实测上限**（不是估算）
- [ ] T115 SC-013 值班台首屏 ≤3 s（局域网）与单条告警处置 ≤5 s 的实测记录，口径写进 validation
- [ ] T116 SC-021 FA/24h 口径与 E2 数据集：区域闯入/逆行/滞留三场景各 ≥8 段，产出"FA/24h/路 + 覆盖率"数字（不要求达标，要求**可测**且口径固定）

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup（Phase 1，T001–T009）**：无依赖，可立即开始
- **Foundational（Phase 2，T010–T033）**：依赖 Setup —— **阻塞所有用户故事**；末尾 10 条补口与建表同批
- **US1（Phase 3，T034–T049）**：依赖 Foundational；是 MVP
- **US2（Phase 4，T050–T067）**：依赖 Foundational；**与 US1 可并行**（共用 ringbuf/events，但文件不冲突）
- **US3（Phase 5，T068–T075）**：依赖 US2（要先有事件才谈补传）
- **US4（Phase 6，T076–T084）**：依赖 Foundational + US1（要 health 与 coverage 表）
- **US5（Phase 7，T085–T092）**：依赖 US1（要先有观测与调用）
- **US6（Phase 8，T093–T098）**：依赖 US1 + US5（profile 差异主要在缓存与上行）
- **Polish（Phase 9，T099–T116）**：依赖所有想发布的故事；其中 T114–T116 是**验收实测**，必须在对外演示前跑完

### 关键路径

```
Setup → Foundational(含 T025–T032 表结构补口)
          ├─→ US1 ─┬─→ US4
          │        ├─→ US5 → US6
          │        └─→ US2 → US3
          └─→ (并行) US2
```

### 并行机会

- 🔵 Setup 的 T001–T008 全部可并行（不同文件）
- 🔵 Foundational 的 T011–T015、T018、T021–T023、T026–T030 可并行
- 🟢 Foundational 结束后，**US1 与 US2 可双人并行**
- 🟡 每个故事内的 `[P]` 测试任务可与实现同时开
- 🔴 **同一文件不能并行的两处**：`platform/live_api.py`（US1 的机位/流端点 + US2 的告警/证据端点 + US4 的覆盖端点）、
  `web/app/views/duty.js`（US1 机位、US2 队列、US4 降级、US5 KPI）。按函数/区块分段提交，或先由一人建骨架。

### 补口任务的前置关系（2026-11-01）

| 补口 | 必须在…之前 | 原因 |
|---|---|---|
| T025 两套状态机 | T011 建 `live_events` 表 | 字段名/枚举一旦定错要迁移 |
| T026 健康态 7 值 | T010 建 `camera_health` 表 | 枚举进表 + CHECK 约束 |
| T027–T031 六张补口表 | Phase 3 开工 | 权限/审计/恢复/保留都要读它们 |
| T032 `timing_json` 等增列 | T011 | 同批 DDL |
| T033 迁移测试 | Phase 3 开工 | 保证 up/down 可回滚 |

---

## Parallel Example: US1 与 US2 双人并行

```bash
# 开发者 A（机位与画面）—— 约 T034/T040/T042/T046
Task: "live_api.py：GET/POST /api/cameras"
Task: "live_api.py：live.mjpg MJPEG 推流"
Task: "duty.js：机位列表接 GET /api/cameras"

# 开发者 B（告警与证据）—— 约 T050/T056/T060/T063
Task: "primitives.py：6 个原语纯函数"
Task: "events.py：v5 证据状态 + 去重"
Task: "live_api.py：/api/live/alerts + ack/reject"
```

> 文件冲突见上表；最省事的做法是先由 A 建好 `live_api.py` 路由骨架与 `duty.js` 的区块注释，再分头加实现。

---

## Implementation Strategy

### MVP First（US1）

1. Phase 1 + Phase 2（**含补口的表结构**）；
2. Phase 3（US1）；
3. **停下验收**：单路 24 h 不掉线 + 值班台能看到画面 + 崩溃重启能自愈；
4. 这一步就能对外演示"实时接入"，不需要等告警。

### 增量交付

- US1 → 演示"接入与在线"（含 kill -9 重启）
- US2 → 演示"前因回捞 + 5 s 判断"（**周三分享最需要的一段**）
- US3 → 演示"拔网线"
- US4 → 演示"挡住镜头，它说看不见"+"磁盘满了它告警而不是停写"
- US5 → 演示"每路每天多少钱"
- US6 → 演示"同一镜像两种形态"

### 风险前置

- **R2（包级缓冲）** 与 **R4（1 Hz 观测体积）**：Phase 2 的 ringbuf 与 observer 必须在 US2 之前跑出数字，否则 5 s 承诺不成立。
- **宪法 III（v1.2.0 已修订）**：`capability_tier=A` 现在有合法前提（测量层判别式模型）；但**语义结论仍必须由通用模型给原话或标未复核**，A 档不等于"自动定性"。
- **补口任务不要后置**：T025–T032 若拖到 US1 之后，等于 DDL 改两遍（这是本次分析的主要发现）。

---

## Notes

- `[P]` = 不同文件、无未完成依赖
- 涉及提示词/模型/管线参数的任务，提交前附 `gt_v2` 回归对比表（AGENTS.md「提交前」）
- 每个 checkpoint 停下可独立验收，不要攒到最后一起测
- 未实测的数字（延迟、带宽、FA/24h）**一律标 provisional**，不得写进对外材料当结论
- **本文件 2026-11-01 由 `/speckit-analyze` 补口**：原 87 项 → 116 项，新增 29 项覆盖 12 条零覆盖 MUST + 5 条 SC；
  同时按证据状态/处置生命周期拆分了两套状态机（M1）与健康态 7 值枚举（M2）
