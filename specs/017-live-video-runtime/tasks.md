---
description: "Task list for 017 在线视频运行时（live · O0 在线底座）"
---

# Tasks: 在线视频运行时（Live Video Runtime · O0）

**Input**: Design documents from `/specs/017-live-video-runtime/`
**Prerequisites**: [plan.md](./plan.md)（必需）· [spec.md](./spec.md)（用户故事）· [research.md](./research.md) · [data-model.md](./data-model.md) · [contracts/](./contracts/) · [quickstart.md](./quickstart.md) · [design/frontend.md](./design/frontend.md) · [revisions/2026-11-09-online-execution-and-vss-three-stage.md](./revisions/2026-11-09-online-execution-and-vss-three-stage.md)

**Tests**: 本仓库的 CI 门禁是 `pytest tests/unit tests/integration tests/contract`（AGENTS.md「修改前检查」），
所以**契约与纯函数必须有测试**；业务链路的 E2E 以 `scripts/smoke_live.py` + quickstart 手工验收为准，不写 flaky 自动化。

**Organization**: 按用户故事分阶段，每个故事可独立验收。**Phase 2B 是 2026-11-09 补的执行模型阶段，不带 story 标签**——
它不是用户故事，而是"同一份测量怎么被两种外壳共用"的施工前提。

## Format: `[ID] [P?] [Story] Description`

- **[P]**: 可并行（不同文件、无未完成依赖）
- **[Story]**: 所属用户故事（US1–US6），Setup/Foundational/Polish 阶段不标
- 每条都带**确切文件路径**

> **编号说明（很重要）**：本文件的 T 编号是**批次追加顺序**，不是数字大小顺序。
> 2026-11-01 `/speckit-analyze` 追了 T025–T033，2026-11-09 又追了 T117–T143，其中 **Phase 2B（T117–T126）在实施顺序上排在 US1 之前**。
> **执行顺序以「Phase 顺序 + Dependencies & Execution Order」为准，不以 ID 大小为准**。

## 已落地的部分（不要重复实现）

| 已完成 | 位置 | 说明 |
|---|---|---|
| 值班台前端 | `web/duty.html` + `web/app/views/duty.js` + `web/app/duty.css` | 6 路机位墙、KPI 四卡、`alert/cam` 双模式证据卡、毛玻璃播放器、就地提问；**未接后端**，用内置演示数据并显示「示例数据 · 未接实时接口」徽章 |
| 视觉体系 v2 | `web/app/harmony.css` + `web/app/tokens.css` | 全局质感层，21 个页面已加载 |
| API/事件/UI 契约 | `contracts/api.md` · `observation|live-event|alert.schema.json` · `contracts/ui.md` | 设计产物，尚无实现 |
| 设计输入 | `docs/general-video-agent/00–10` | 研究/原语/数据/工程清单 |
| 执行模型补充 | `revisions/2026-11-09-online-execution-and-vss-three-stage.md` | 三段职责、延迟预算、背压、冷却、V23 四表 DDL、SC-023–028 验收协议；**同步回写 spec.md §J 与 Key Entities** |

> 因此 **US-Duty（值班台骨架）不单列用户故事**：它的"接线"任务分散在 US1（机位与实时画面）、
> US2（告警队列与证据卡）、US4（降级显示）里，指向 `web/app/views/duty.js` 的具体改造点。

> **规格现状（勿夸大）**：spec 已 70 FR / 28 SC，plan / data-model / contracts / 前端骨架齐备，
> **后端与运行时一行未写**。本文件所有任务默认未勾选；任何对外表述都必须带"未实现/未验证"。

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: 建包、建目录、建配置与脚本骨架；不写业务逻辑。

- [ ] T001 新建 `src/panoptes/live/__init__.py`，导出 `__all__`（`runtime/stream/ringbuf/sampler/observer/events/watch/health/sync/cost`），与 `pipeline/` 并列而不嵌套
- [ ] T002 [P] 在 `src/panoptes/cli.py` 增加 `live` 子命令占位（`--config`/`--profile`/`--once`），跑 `panoptes live --help` 不报错
- [ ] T003 [P] 在 `pyproject.toml` 增加 `av`（PyAV）依赖与 `[project.optional-dependencies].live` 分组；`panoptes doctor` 增加 av 探测项
- [ ] T004 [P] 新建 `src/panoptes/live/config.py`：`LiveSettings`（profile=edge|central、ring_seconds、sample_fps、api_port、queue_dir、token_budget_per_day、**cooldown_s=180**、**verify_queue_max**、**verify_frames_ladder=[8,4,2]**），从 `var/` 与 env 读取，**不落任何凭证到磁盘**
- [ ] T005 [P] 在 `src/panoptes/platform/migrations.py` 注册 V18 / V19 / **V23** 迁移版本号（V20=029、V21=030、V22=032 已占用，**不得复用**）（只占位，DDL 在 Phase 2 与 Phase 2B）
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

- [ ] T010 按 [data-model.md](./data-model.md) 的 V18 DDL 落地 `sites` / `cameras` / `camera_configs` / `camera_states` / `coverage_gaps` 五张表（`src/panoptes/platform/migrations.py`），含 `tenant_id + site_id` 索引。**表名以 data-model §4 为唯一事实源**（`camera_configs`/`camera_states`，不要再写 `camera_calibrations`/`camera_health`）；`coverage_gaps` 与 `live_observations` 的 DDL 由本任务先补进 data-model §4 再落库
- [ ] T011 [P] 落地 V19 DDL（`src/panoptes/platform/migrations.py`）：`live_observations`（1 Hz，**无 ReID 向量**）/ `tracklets` / `live_events`（v5 骨架）/ `evidence_clips` / `watch_rules` / `cost_ledger` / `sync_queue`——**七个表名全部照 data-model §4**（旧稿写的 `live_tracklets`/`live_outbox`/`live_cost_ledger` 一并作废）；`live_alert_state` **不在这里建**，它在 V23（T123）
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
- [ ] T025 **冻结两套状态机 + 对外单一状态**：`live_events.evidence_state`（4 值：`suspected|confirmed|refuted|verification-failed`）与 `live_alert_state.status`（6 值：`open|acknowledged|dispatched|reviewing|resolved|false_positive`；**不得写 `alerts.status`**——平台已有一张 `alerts` 表（V6），语义完全不同，**`escalated` 只做标记不入枚举**）分表分字段；实现 `src/panoptes/live/states.py::display_state()`（4×6=24 格矩阵，含 3 格不变量违例，见 data-model §3.4）+ zh/en 词条；**唯一写入入口** `transition_evidence()` / `transition_lifecycle()`，其它位置直写由 `tests/unit/test_state_write_path.py` 扫描源码判失败；`tests/unit/test_event_state_machine.py` 穷举 24 格（M1）
- [ ] T026 **冻结健康态 7 值枚举** `online|offline|degraded|frozen|occluded|blurred|shifted`：`src/panoptes/live/health.py::HealthState` + DDL CHECK 约束；**不含 `error`**（异常归 `offline` + 原因）（M2）
- [ ] T027 [P] V18 增表 `camera_acl`（相机级权限，`camera_id='*'` 表示全站）+ 权限判定纯函数 `src/panoptes/live/acl.py`（FR-031）
- [ ] T028 [P] V18 增表 `clip_access_audit`，`platform/live_api.py` 在片段下发处**同事务**写审计（FR-032 / SC-016）
- [ ] T029 [P] V18 增表 `config_audit`（`src/panoptes/platform/migrations.py`）：相机配置写入必须同事务写 `{actor, diff_json, version}`（FR-048）
- [ ] T030 [P] V19 增表 `camera_subs`（`src/panoptes/platform/migrations.py`；订阅持久化，崩溃恢复读它）+ `retention_policy` / `deletion_receipt`（FR-040 / FR-058 的表侧）
- [ ] T031 [P] V19 增表 `disk_watermark`（`src/panoptes/platform/migrations.py`；磁盘水位与淘汰留痕，FR-012 的表侧）
- [ ] T032 `live_events` 增列 `timing_json` / `escalation_json`；`evidence_clips` 增 `transcode_params`（`src/panoptes/platform/migrations.py`）（FR-046 / FR-009）
- [ ] T033 [P] `tests/integration/test_migrations_live.py`：V18/V19 up→down→up 幂等、枚举 CHECK 生效、跨租户索引存在（覆盖上面 8 条的表侧）

**Checkpoint**: 库表、事件 v5、拉流/缓冲/采样可用 —— 用户故事可以并行开工（Phase 2B 是其中"测量与三段"那一半）。

---

## Phase 2B: 执行模型与三段职责 (Blocking, 无 story 标签)

**Purpose**: 落实 FR-059～FR-068 的**施工前提**——在线不是"第二个引擎"，而是**同一测量层 + 不同外壳**；
段①只出候选、段②只出数值、段③只出三态词。**这一阶段不做完就写 US1/US2，等于把在线再实现一遍。**

**来源**: [revisions/2026-11-09-online-execution-and-vss-three-stage.md](./revisions/2026-11-09-online-execution-and-vss-three-stage.md) §A/§B/§F/§J，以及 spec.md §J。

**⚠️ CRITICAL**: T123 的四张表必须与 T010/T011 **同一批 DDL 落地**，否则 DDL 要改两遍（与 T025–T031 同理）。

- [ ] T117 唯一测量层收口：新建 `src/panoptes/live/measure.py`，**只做薄封装**——直接调用既有实现（`src/panoptes/perception/geometry.py`、`src/panoptes/signals/gap_scan.py`、`src/panoptes/pipeline/p4_measure.py` 的纯函数），**不得复制公式**；`tests/unit/live/test_measure_single_source.py` 扫描 `src/panoptes/live/` 断言不存在第二份间隙/停留/几何实现（FR-059）
- [ ] T118 滚动测量：`src/panoptes/live/measure.py` 只对候选窗口测量（滑窗，不是整段），窗口内同一区间数值与离线整段测量一致；窗口外必须显式"未测量"（FR-059, SC-023）
- [ ] T119 [P] SC-023 一致性测试：同一片段分别走离线（013/014 管线）与在线（`live/measure.py`）两条链路，逐测量项差异 = 0（浮点容差 1e-9），差异非零即 fail（SC-023）
- [ ] T120 三段边界类型：新建 `src/panoptes/live/stages.py`，定义 `Candidate`（段①产物，**无结论字段**）/ `Measurement`（段②产物，含 `validity`）/ `Verification`（段③产物，**复用 `src/panoptes/agent/verdict.py` 的 `VerdictRecord` 与失败原因枚举**；`verdict` 字段类型直接引用 `verdict.py` 的常量，**不在 `live/` 里重新定义字面量**）；`tests/unit/live/test_stage_boundaries.py` 断言三者字段互不越界（FR-060, FR-063）
- [ ] T121 段①禁语义：`src/panoptes/live/runtime.py` 与 `src/panoptes/live/candidates.py` 产出的候选对象不得带 `conclusion/verdict/label_zh/incident_type` 等语义字段；`tests/unit/live/test_stage1_no_semantics.py` 做静态 + 运行时双断言（FR-063）
- [ ] T122 SLO-1 路径不含 VLM：告警落库与推送链路上**不得出现任何模型调用**，`tests/unit/live/test_slo_path_no_vlm.py` 用 AST/依赖扫描断言；同时把 §C 的 6 段延迟预算写进 `plan.md` 便于对账（FR-064, SC-002）
- [ ] T123 V23 DDL：`live_candidates` / `live_verifications` / **`live_alert_state`** / `live_runtime_metrics` 四表落地 `src/panoptes/platform/migrations.py`（启用 T005 的 V23 占位）；**告警状态表叫 `live_alert_state`**，不得叫 `live_alerts`（避免与平台既有 `alerts` 表及 V19 冲突），字段按 revision §F；索引覆盖 `(camera_id, t_s)`、`(candidate_id)`、`(camera_id, minute)`；**候选与告警不做强制外键**（候选可以没有告警）（FR-067, FR-068）
- [ ] T124 [P] `tests/integration/test_migrations_live_v23.py`：V23 up→down→up 幂等；候选无告警也能落库；`live_alert_state` 与 `live_candidates` 不成对不报错；跨租户索引存在（FR-067）
- [ ] T125 候选落库：`src/panoptes/live/candidates.py` 在 SLO-1 内**独立落库**（不等复核结果），`measurement_json` 必带 `validity` 与 `source∈free_signal|detector|rule`（FR-067, FR-063）
- [ ] T126 [P] 复核记录读写：`src/panoptes/live/verifications.py` 的 `verdict` 一律取 031 的三值 `confirmed|rejected|unreviewed`（从 `src/panoptes/agent/verdict.py` 取，**不新增任何枚举**，**不得写 `suspected`/`refuted`**）；`evidence_state` 由 verdict + `reason` 按 FR-060 映射派生；`created_at`/`prompt_version` 必填（FR-060）

**Checkpoint**: 测量层唯一、三段边界类型化、四张运行表就位 —— 之后写 US1/US2 才是"接外壳"而不是"再写一遍"。

---

## Phase 3: User Story 1 - 接入一路真实流并让它 24 小时不掉线 (Priority: P1) 🎯 MVP

**Goal**: 登记一个站点与一路相机，`panoptes live` 起后 30 s 内值班台能看到画面与目标框，断流/重启能自愈。

**Independent Test**: 只跑这一路、不做告警，观察 24–72 h：`/api/cameras/{id}/health`、恢复次数、RSS/CPU、`live_observations` 条数。

### Implementation

- [ ] T034 [US1] `src/panoptes/live/health.py`：相机健康 **7 态**状态机（`online|degraded|offline|frozen|occluded|blurred|shifted`，**与 T026 同一枚举、不含 `error`**）+ 最近一次状态变化原因与时间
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

**Goal**: 滞留等原语触发时，把"事件 + 前 10 s 片段 + 6 张裁片 + 测量 + 原话"推到值班台：**SLO-1 是 p95 ≤5 s（典型 1–2 s）**——不是 1 s；且"慢下来"时**降级不丢告警**。

**Independent Test**: 构造一次 10 s 滞留，量"触发→可见"延迟、前因片段是否覆盖触发前 10 s；
再把 VLM 延迟拉到 30 s，检查 `verification_skipped_ratio` 上升而告警一条不少。

### Implementation

- [ ] T050 [P] [US2] `src/panoptes/live/primitives.py`：实现 P01/P02/P04/P09/P12/P16 六个原语的**纯函数**判定（输入 tracklet + 区域 + 阈值，输出 primitive 结果 + 测量值），P10 留 TODO
- [ ] T051 [P] [US2] `tests/unit/test_primitives.py`：每个原语的正/负样本 + 阈值边界（滞留 9.9s vs 10.1s）
- [ ] T052 [US2] `src/panoptes/live/watch.py`：常驻规则求值（区域 + 原语 + 阈值）、规则热更新（版本号变更即生效，不重启）
- [ ] T053 [US2] `src/panoptes/live/events.py`：事件 v5 生命周期 `suspected→confirmed|refuted|verification-failed`、`dedup_key` 去重（同目标同区域连续滞留 → 1 条）、静默期（默认 10 min，`live_alert_state.silenced`）
- [ ] T054 [US2] `src/panoptes/live/ringbuf.py` + `events.py`：**前因回捞**——事件落定时回捞触发前的包段（**默认 10 s，可配到 30 s**，见 FR-008），重封装成可播放片段
- [ ] T055 [US2] `src/panoptes/live/foveal.py`：中央凹裁片（bbox×1.5 → 256×128 与 512×512 两档），6 张 ≈60–90 KB，供 VLM 复核
- [ ] T056 [US2] `src/panoptes/live/events.py`：触发式复核——**只把候选投递到有界队列（T127），不得同步调用 VLM**；只对 tier=A/B 的候选、每日 token 预算内投递；复核结果（异步回填）写 `verdict` + 原话，失败写 `unreviewed(reason)` 并由 FR-060 映射成 `verification-failed`（与 FR-061 一致）
- [ ] T057 [US2] `src/panoptes/platform/live_api.py`：`GET /api/live/alerts?status=open`（**默认排序 `order=severity DESC, first_t ASC`**，与 FR-023 一致，并有契约断言）、`GET /api/live/events/{id}`、`POST /events/{id}/ack|reject`（幂等）、`GET /events/{id}/clip?token=`（受权、短 TTL）
- [ ] T058 [US2] `src/panoptes/platform/live_api.py`：SSE `GET /api/live/stream`（`event: alert`，带 `Last-Event-ID` 补拉）
- [ ] T059 [US2] `web/app/views/duty.js`：告警队列接 SSE（断线转 30 s 轮询 + 顶部黄条"实时连接中断"），ack/reject 改为乐观更新 + 失败回滚；**状态徽章只渲染后端给的 `display_state`**，不在前端拼状态词
- [ ] T060 [US2] `web/app/views/duty.js`：证据卡接真实裁剪片段、6 张裁片、测量值与原话；未复核显示"未复核"而不是空白
- [ ] T061 [P] [US2] `tests/integration/test_alert_flow.py`：合成滞留 → 事件 1 条（不是每帧一条）→ ack 幂等 → 静默期内不重复弹窗但入库
- [ ] T062 [P] [US2] `tests/contract/test_alerts_api.py`：`live-event.schema.json` / `alert.schema.json` 一致；`GET /events/{id}/clip` 无 token 401
- [ ] T063 [US2] 记录并写入 `quickstart.md` 的实测：触发→可见延迟（目标 p95 ≤5 s，**标 provisional**）
- [ ] T064 [US2] `web/app/views/duty.js`：`AskBar` 的上下文带上真实 `event_id/camera_id`（复用 `/api/agent/chat`，不新增对话通道）
- [ ] T065 [US2] FR-021 `uncertain` 作为合法结论：`live/primitives.py` 输出三态（是/否/看不清），`live/events.py` 落 `suspected` 且 `quotes` 写明"看不清"，**禁止强行二选一**
- [ ] T066 [US2] FR-025/FR-026 驳回原因枚举 `same_shape|legit_semantics|unclear|other`（`src/panoptes/live/events.py`）+ **派单唯一索引**（`src/panoptes/platform/migrations.py`，同一 `live_event` 至多一行 `dispatched`，并发先到），补 `tests/contract/test_alert_dispatch_uniqueness.py`
- [ ] T067 [US2] FR-009/FR-010 证据片段：转码时记录 `transcode_params{codec,crf,preset,elapsed_ms}`（`src/panoptes/live/events.py`）；`sha256` 校验端点（`src/panoptes/platform/live_api.py`）+ 篡改检测测试 `tests/unit/test_clip_integrity.py`
- [ ] T127 [US2] `src/panoptes/live/verify_queue.py`：**有界复核队列**（`verify_queue_max`）+ 优先级（severity 高的先进）+ 单条超时预算；队列是复核的唯一入口，`live/events.py` 不得直接同步调 VLM（FR-061）
- [ ] T128 [US2] 降级链：队列深度超阈值时复核帧数按 `[8,4,2]` 逐级下降，仍满则**跳过复核**并标 `verification-failed(reason=queue_overflow)`；`tests/unit/live/test_verify_degrade_chain.py` 覆盖三级降级 + 跳过（FR-061）
- [ ] T129 [US2] `verification_skipped_ratio` 计入分钟指标（`src/panoptes/live/metrics.py` 的 `verifications_attempted/skipped`）并在日报与 `/metrics` 可见；**跳过必须可见，不得当成"已看"**（FR-070, FR-068）
- [ ] T130 [US2] 冷却窗可配 + 命中必落库：`src/panoptes/live/events.py` 用 `live/config.py` 的 `cooldown_s`（默认 180），命中时写 `live_alert_state.cooldown_hit=1`；`tests/unit/test_cooldown.py` 断言"为什么没报警"可回答（FR-066）
- [ ] T131 [US2] 升级不受冷却抑制：冷却期内若 `event_type` 升级（滞留→倒地），MUST 新开 `live_alert_state` 行且 `escalation_count` 递增保留在原行；`tests/integration/test_cooldown_escalation.py`（FR-062, SC-025）
- [ ] T132 [US2] 前因回捞起点：`src/panoptes/live/ringbuf.py::pull()` 的起始 MUST ≤ 触发点 −10 s（GOP 对齐只允许**更早**，绝不允许更晚）；`tests/unit/test_precause_window.py` 覆盖触发点恰在关键帧后 0.1 s 的极坏情形（FR-065, SC-026）
- [ ] T133 [US2] 额外回捞时长记入事件：`live_events.timing_json` 增 `precause_extra_s`（`src/panoptes/platform/migrations.py`），报告与证据卡（`web/app/views/duty.js`）如实显示"多给了 X 秒"（FR-065）
- [ ] T134 [US2] 两套词表都不越界：`tests/unit/test_verdict_vocab.py` 断言 ①`verdict` 取值 ⊆ `{confirmed,rejected,unreviewed}` 且枚举来源是 `src/panoptes/agent/verdict.py`（`verdict` 里出现 `suspected`/`refuted` 即 fail）；②`evidence_state` 取值 ⊆ `{suspected,confirmed,refuted,verification-failed}` 且每个值都能由 FR-060 的映射派生；③跨文件扫描 `live_verifications` 写入点、报告模板、`web/app/views/duty.js` 状态词，任一处出现第三种拼法即 fail（FR-060, SC-028）
- [ ] T135 [US2] SC-024 演练脚本：`scripts/live_vlm_offline_drill.py` 把网关停 10 分钟 → 断言候选 100% 落库、100% 标 `verification-failed`、漏告警 0；结果写入 `validation.md`（SC-024）

**Checkpoint**: 值班台能"看一眼就判断"，无需回看录像；VLM 挂了也不聋不哑。

---

## Phase 5: User Story 3 - 断网时边缘照常报警，恢复后不重不漏 (Priority: P1)

**Goal**: 断网 1 h 期间本地告警照常，恢复后 5 min 内补传完，中心重复事件 = 0。

**Independent Test**: 注入 1 h 断网，统计本地告警数 / 补传数 / 重复数 / 补传耗时。

### Implementation

- [ ] T068 [US3] `src/panoptes/live/sync.py`：本地 outbox（`sync_queue`）落盘、按 `event_id + content_hash` 幂等、指数退避重试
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
- [ ] T084 [US4] FR-049 标定失效闸门：`src/panoptes/live/health.py` 检测镜头/位置/分辨率变化 → 置 `calibration_invalidated` + **暂停该相机自动事件**（`src/panoptes/live/watch.py`）+ `web/app/views/duty.js` 提示"需重新标定"

**Checkpoint**: "看不见"永远可见。

---

## Phase 7: User Story 5 - 每一路每天花多少钱、看了多少，能算出来 (Priority: P2)

**Goal**: 24 h 后导出每路的观测字节/片段字节/调用次数/token/告警条数；到上限就降级不超支；
指标足以算出 FA/24h 与"到底复核了多少"。

**Independent Test**: 跑 24 h 导出台账，与手工统计对账（±20%）；四张运行表能独立算出 FA/24h 与复核跳过率。

### Implementation

- [ ] T085 [US5] `src/panoptes/live/cost.py`：逐项记账（观测字节、片段字节、上行字节、VLM 调用、token、告警数），写 `cost_ledger`
- [ ] T086 [US5] `src/panoptes/live/cost.py`：每日 token 上限熔断 → 停 VLM、降级为"规则判定 + 未复核"，**不静默超支**（超支写 `quota_overrun`）
- [ ] T087 [US5] `src/panoptes/platform/live_api.py`：`GET /api/live/cost?from=&to=&camera_id=` 与 `GET /api/live/cost/export.csv`
- [ ] T088 [US5] `web/app/views/duty.js`：KPI「今日 VLM」接真实调用次数与费用；页脚带宽改真实值
- [ ] T089 [P] [US5] `tests/unit/test_cost_ledger.py`：并发写入不丢、熔断后 `state=verification-failed` 而非 confirmed
- [ ] T090 [US5] `docs/general-video-agent/09-dataset-registry-and-readiness.md` 风格的容量表：按实测单路成本外推 100 路，**标注 estimated**
- [ ] T091 [US5] FR-043 `/metrics` 文本端点（`src/panoptes/platform/live_api.py`）：每相机 `fps/latency_ms/frame_drop_ratio`、事件/告警计数、队列长度（Prometheus 文本格式）
- [ ] T092 [US5] FR-046 事件耗时分位：`timing_json` 写入（`src/panoptes/live/events.py`，原语→告警、复核耗时）+ `GET /api/live/cost/timing` 汇总 p50/p95（`src/panoptes/platform/live_api.py`）
- [ ] T136 [US5] `src/panoptes/live/metrics.py`：分钟粒度聚合写 `live_runtime_metrics`（`frames_seen/frames_dropped/frame_drop_ratio/candidates/verifications_attempted/verifications_skipped/verification_skipped_ratio/queue_depth_p95/decode_latency_ms_p95`），落库幂等（同一分钟重算覆盖而非重复）（FR-068）
- [ ] T137 [US5] `scripts/live_metrics_reconcile.py`：只从四张运行表算出 FA/24h、复核率、丢帧率、复核跳过率，并与手工统计核对（误差 ≤10%），差异列出逐项原因（SC-027）
- [ ] T138 [US5] 回放折算标注：任何 24 h 量级数值必须带 `basis=replay|live`；`basis=replay` 时在 `src/panoptes/live/metrics.py`、`src/panoptes/platform/live_api.py`、值班台 KPI（`web/app/views/duty.js`）三处显示"回放折算，非真实 24 小时运行"（FR-069）

**Checkpoint**: 能报价（含误差声明），且"看了多少"可以自证。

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

- [ ] T099 [P] 双语完备：新增用户可见字符串（相机状态、缺口原因、告警动作、错误码）全部 zh/en 落 `src/panoptes/i18n/strings.py`，`panoptes audit` 缺翻 0
- [ ] T100 [P] 凭证纪律：`/api/cameras` 的 RTSP 地址落库加密、读出脱敏；日志/审计/测试快照不出现明文（`tests/contract/test_camera_secrets.py`）
- [ ] T101 [P] 租户隔离复查：`src/panoptes/platform/live_api.py` 与 `src/panoptes/live/*` 所有查询强制 `tenant_id`（内容再加 `user_id`），跨租户与不存在同形 404；`tests/contract/test_live_tenant_isolation.py`
- [ ] T102 [P] 诚实降级文案统一：`degraded/verification-failed/time_untrusted/coverage_gap` 在 API（`src/panoptes/platform/live_api.py`）、UI（`web/app/views/duty.js`）、报告（`src/panoptes/pipeline/`）三处口径一致，词条落 `src/panoptes/i18n/strings.py`
- [ ] T103 `src/panoptes/live/primitives.py`：`P10 static_object`（遗留物/抛洒物候选，FR-022 的 SHOULD 项）补实现或在包清单里显式标 `not_implemented`
- [ ] T104 [P] `specs/017-live-video-runtime/quickstart.md` 全流程走一遍并回填实测（E1：4 路 RTSP 的首警延迟/带宽/内存）
- [ ] T105 [P] 更新 `docs/frontend-visual-system.md`：值班台从"演示数据"变为"真接线"的差异点
- [ ] T106 更新 `AGENTS.md` 的 017 段：从"代码未动"改为实际状态（并把未验证项列清）
- [ ] T107 新增 `specs/017-live-video-runtime/validation.md`：E1（延迟/带宽/内存）、E2（30 段自拍 → FA/24h）实测记录；**未跑就写"未跑"**
- [ ] T108 `pytest tests/unit tests/integration tests/contract -q` + `python web/tools/smoke.py` 全绿，结果贴进 validation
- [x] T109 宪法 Principle III 修订（边缘判别式模型做测量）——**2026-11-01 已修订至 v1.2.0 并生效**（`.specify/memory/constitution.md`），CT-1 阻塞已解除
- [ ] T110 [P] FR-053 `scripts/live_doctor.py`：30 s 内对"源可达/权限/磁盘/时钟/模型"给可读结论（SC-020），并用 4 类人为故障各验证一次
- [ ] T111 [P] FR-055 事件名与处置指引必须来自 `scenario/packs/` 双语词条，加测试禁止代码内硬编码领域词
- [ ] T112 [P] FR-057 许可白名单审计接入 CI：`scripts/audit_model_licenses.py` 跑 `var/models/manifest.yaml` + 依赖树，AGPL/GPL/CC-BY-NC 零阻塞（SC-018）
- [ ] T113 FR-058 保留期执行与删除：`src/panoptes/live/retention.py` 按 `retention_policy` 定期清理 + "立即删除某相机全部数据"（`src/panoptes/platform/live_api.py` 级联 + `deletion_receipt` 回执），`tests/integration/test_retention_deletion.py`
- [ ] T114 SC-010 4 路 1080p@5fps 资源实测（`scripts/soak_live.py` 出数，CPU ≤70%、RSS ≤2 GB）+ 8 路**实测上限**（不是估算），结果写 `specs/017-live-video-runtime/validation.md`
- [ ] T115 SC-013 值班台首屏 ≤3 s（局域网）与单条告警处置 ≤5 s 的实测记录（`web/app/views/duty.js` + `web/tools/smoke.py` 计时），口径写进 `specs/017-live-video-runtime/validation.md`
- [ ] T116 SC-021 FA/24h 口径与 E2 数据集：区域闯入/逆行/滞留三场景各 ≥8 段（`var/eval/live_fa/`），产出"FA/24h/路 + 覆盖率"数字写 `specs/017-live-video-runtime/validation.md`（不要求达标，要求**可测**且口径固定）
- [ ] T139 [P] `data-model.md` 补 V23 四表与字段口径（当前只写在 revision §F），并让 T123 的 DDL 与文档逐字段对账
- [ ] T140 [P] `contracts/` 增 `candidate.schema.json` 与 `verification.schema.json`，并在 `tests/contract/` 加 schema diff 测试（FR-060, FR-067）
- [ ] T141 SC-023 进 CI 门禁：测量层（`perception/`、`signals/`、`pipeline/p4_measure.py`）任一改动都重跑离线/在线一致性（SC-023）
- [ ] T142 把 revision §J 的 L0–L6 落地顺序与本文 US1–US6 的映射写进 `validation.md`，明确"两条轴不是同一件事"（L 轴=施工顺序，US 轴=可验收增量）
- [ ] T143 [P] `quickstart.md` 补三段验收步骤：SC-023 一致性、SC-024 VLM 下线、SC-025 冷却升级、SC-026 回捞窗口、SC-027 指标对账、SC-028 三态词扫描的**具体跑法**
- [ ] T144 [P] FR-056 界面声明：值班台（`web/app/views/duty.js`）与报告页必须明示"辅助线索，不作为执法/处分依据"且不做责任认定；词条双语落 `src/panoptes/i18n/strings.py`；`tests/unit/test_safety_disclaimer.py` 扫描并禁止出现责任认定措辞（FR-056）
- [ ] T145 SC-014 成本对账：用一天真实（或回放）流量把 `src/panoptes/live/cost.py` 的 `cost_ledger` 与手工统计对账（误差 ≤±20%），"超预算却未降级"案例数必须为 0；结果与口径写 `specs/017-live-video-runtime/validation.md`（SC-014, FR-045）

---

## 需求覆盖对账

> 2026-11-01 `/speckit-analyze` 已对过一轮（补 29 项覆盖 12 条零覆盖 MUST + 5 条 SC）。
> 2026-11-09 本轮**重做逐条对账**：spec 的 70 条 FR 与 28 条 SC **全部**在下方有归属；
> 对账时发现两处真缺口（FR-056 界面免责声明、SC-014 成本对账）**已补 T144 / T145**。
> 标注 **「隐式」** 的条目：确有任务在做，但任务行里没有写 FR 号——不影响执行，只影响可审计性，后续补 tag 即可。

### 7.1 FR-001～058

| 需求 | 覆盖任务 | 备注 |
|---|---|---|
| FR-001 RTSP/HLS/模拟流 | T014 | |
| FR-002 断流自动重连 | T014, T039 | |
| FR-003 PTS→墙钟 | T014 | |
| FR-004 NTP 偏差 | T014, T077 | |
| FR-005 相机登记唯一/可达 | T035, T043, T048 | |
| FR-006 每相机采样策略 | T017, T018 | |
| FR-007 包级环形缓冲 | T015 | |
| FR-008 回捞前后片段 | T015, T054 | |
| FR-009 流拷贝/记录转码 | T067 | |
| FR-010 内容哈希与防篡改 | T067, T070 | |
| FR-011 GOP 对齐不花屏 | T015, T132 | SC-026 同批 |
| FR-012 磁盘淘汰 + 告警 | T031, T083 | |
| FR-013 1 Hz 结构化观测 | T038 | |
| FR-014 tracklet 不存逐帧 | T038, T020 | |
| FR-015 事件 v5 骨架 | T012, T013 | |
| FR-016 证据三元组或 failed | T053, T056, T135 | |
| FR-017 dedup_key 合并 | T053 | |
| FR-018 处置生命周期 | T025, T053 | |
| FR-019 覆盖声明 | T078 | |
| FR-020 绑定规则/模型版本 | T052, T056 | |
| FR-021 uncertain 合法 | T065 | |
| FR-022 六原语 + P10 | T050, T103 | |
| FR-023 严重度排序 | T024, T057 | 隐式：`Alert` 契约有 severity，排序口径需在 T057 明确 |
| FR-024 一键确认/驳回 ≤5 s | T057, T059, T115 | |
| FR-025 驳回原因枚举 | T066 | |
| FR-026 派单唯一 | T066 | |
| FR-027 SSE / Webhook 重试 | T058 | Webhook 为 MAY，未单列任务 |
| FR-028 静默期可配 | T053 | |
| FR-029 事件回放定位到秒 | T060 | |
| FR-030 租户隔离 | T023, T101 | |
| FR-031 相机级权限 | T027 | |
| FR-032 访问审计 | T028 | |
| FR-033 短时签名令牌 | T057, T100 | |
| FR-034 不存人脸向量 | T011, T038 | |
| FR-035 健康 7 态 + 抑制 | T026, T034, T078 | |
| FR-036 模型不可用降级 | T056, T135 | |
| FR-037 丢帧 + ratio | T017, T019, T091 | |
| FR-038 断网自治 | T068, T072 | |
| FR-039 冲突保留双方 | T070, T072 | |
| FR-040 崩溃恢复不重复派单 | T046, T047 | |
| FR-041 /live /ready + 相机健康 | T049 | |
| FR-042 启动前置检查 | T048 | |
| FR-043 基础指标文本 | T091 | |
| FR-044 每日字节/调用/token | T085 | |
| FR-045 预算降级不超支 | T086, T145 | |
| FR-046 生成/复核耗时 | T092 | |
| FR-047 覆盖缺口导出 | T079 | |
| FR-048 配置版本化 | T029 | |
| FR-049 标定失效闸门 | T084 | |
| FR-050 规则热更新 | T052 | |
| FR-051 edge/central profile | T093, T094 | |
| FR-052 历史干跑 | T098 | |
| FR-053 部署自检命令 | T110 | |
| FR-054 双语完备 | T099 | |
| FR-055 词条来自场景包 | T111 | |
| FR-056 界面免责声明 | **T144（本轮补）** | 原对账为零覆盖 |
| FR-057 许可白名单 | T112 | |
| FR-058 保留期与删除 | T030, T113 | |

### 7.2 SC-001～022

| 判据 | 覆盖任务 | 备注 |
|---|---|---|
| SC-001 72 h 无重启 / 内存增长 | T045, T114 | |
| SC-002 首警 p95 ≤5 s | T063, T122 | 阈值 provisional |
| SC-003 回捞 p95 ≤2 s / 花屏 0 | T054, T132 | |
| SC-004 上行带宽 ≤30 KB/s | T069, T088, T114 | |
| SC-005 断网补传 100% / 重复 0 | T072 | |
| SC-006 证据三元组 100% | T053, T056, T135 | |
| SC-007 覆盖声明 100% | T078, T079 | |
| SC-008 注入故障 100% 标记 | T077, T081, T082 | |
| SC-009 3 min 收敛 1 条 | T053, T130, T131 | |
| SC-010 4 路资源 / 8 路上限 | T114 | |
| SC-011 2 倍负载背压 | T019, T128, T129 | 本轮补 T128/T129 才闭环 |
| SC-012 热更新 ≤5 s | T052 | |
| SC-013 首屏 ≤3 s / 处置 ≤5 s | T115 | |
| SC-014 成本对账 ±20% | **T145（本轮补）** | 原对账为零覆盖 |
| SC-015 跨租户/未授权/密钥 0 | T023, T100, T101 | |
| SC-016 审计可回答抽查 | T028 | |
| SC-017 双语完备 100% | T099 | |
| SC-018 许可审计零阻塞 | T112 | |
| SC-019 两 profile 事件一致 | T096 | |
| SC-020 自检 30 s 结论一致 | T110 | |
| SC-021 FA/24h 与覆盖率 | T116, T137 | |
| SC-022 VLM 全不可用仍出事件 | T056, T135 | |

### 7.3 本轮新增 FR-059～070 / SC-023～028

| 需求 | 覆盖任务 | 判据 |
|---|---|---|
| FR-059 唯一测量层 | T117, T118, T119, T141 | 两条链路测量值差异 = 0 |
| FR-060 复用 031 契约 | T120, T126, T134, T140 | verdict 取值 ⊆ 四值 |
| FR-061 有界队列 + 降级 | T127, T128 | 队列满时降精度→跳过，候选不丢 |
| FR-062 冷却不吞升级 | T131 | 升级 100% 新开告警 |
| FR-063 三段职责分离 | T120, T121, T125 | 段①产物无语义字段 |
| FR-064 SLO-1 不含 VLM | T122 | 告警路径零模型调用 |
| FR-065 回捞起点不晚于 | T132, T133 | 起始 ≤ 触发点 −10 s |
| FR-066 冷却可配且留痕 | T130 | "为什么没报警"可回答 |
| FR-067 候选与告警分表 | T123, T124, T125, T139, T140 | 候选可独立于告警存在 |
| FR-068 分钟粒度运行指标 | T123, T129, T136 | 十项字段齐全且幂等 |
| FR-069 回放折算标注 | T138 | `basis=replay` 三处可见 |
| FR-070 复核跳过比可见 | T129 | `verification_skipped_ratio` 进日报 |
| SC-023 测量一致性 | T118, T119, T141 | 差异 = 0 |
| SC-024 VLM 下线不漏告警 | T135 | 候选 100% 落库 + 100% failed |
| SC-025 冷却期升级新开 | T131 | 被吞升级数 = 0 |
| SC-026 回捞不晚于 −10 s | T132 | 晚于案例数 = 0 |
| SC-027 指标可算可对账 | T137 | 与手工核对误差 ≤10% |
| SC-028 无第五套三态词 | T134 | 全仓 verdict 枚举扫描 |

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup（Phase 1，T001–T009）**：无依赖，可立即开始
- **Foundational（Phase 2，T010–T033）**：依赖 Setup —— **阻塞所有用户故事**；末尾 10 条补口与建表同批
- **Phase 2B 执行模型（T117–T126）**：依赖 Foundational 的表与事件骨架；与 T010/T011 **同批 DDL**（V23）；**阻塞 US1/US2 的测量与复核代码**
- **US1（Phase 3，T034–T049）**：依赖 Foundational（可与 Phase 2B 并行开工拉流部分，但 MJPEG 叠加框要用 T117 的测量层）
- **US2（Phase 4，T050–T067 + T127–T135）**：依赖 Foundational + **Phase 2B**；**与 US1 可并行**（共用 ringbuf/events，但文件不冲突）
- **US3（Phase 5，T068–T075）**：依赖 US2（要先有事件才谈补传）
- **US4（Phase 6，T076–T084）**：依赖 Foundational + US1（要 health 与 coverage 表）
- **US5（Phase 7，T085–T092 + T136–T138）**：依赖 US1 + Phase 2B（要先有候选与复核记录才谈指标）
- **US6（Phase 8，T093–T098）**：依赖 US1 + US5（profile 差异主要在缓存与上行）
- **Polish（Phase 9，T099–T116 + T139–T145）**：依赖所有想发布的故事；其中 T114–T116、T137、T141 是**验收实测**，必须在对外演示前跑完

### 关键路径

```
Setup → Foundational(含 T025–T032 表结构补口)
          └─→ Phase 2B(唯一测量层 + 三段 + V23 四表)
                   ├─→ US1 ─┬─→ US4
                   │        ├─→ US5 → US6
                   │        └─→ US2 → US3
                   └─→ (并行) US2
```

### 并行机会

- 🔵 Setup 的 T001–T008 全部可并行（不同文件）
- 🔵 Foundational 的 T011–T015、T018、T021–T023、T026–T030 可并行
- 🔵 Phase 2B 的 T119/T124/T126 可与 T117/T118/T120 并行（不同文件、只读被测对象）
- 🟢 Phase 2B 结束后，**US1 与 US2 可双人并行**
- 🟡 每个故事内的 `[P]` 测试任务可与实现同时开
- 🔴 **同一文件不能并行的三处**：`platform/live_api.py`（US1 机位/流 + US2 告警/证据 + US4 覆盖 + US5 成本）、
  `web/app/views/duty.js`（US1 机位、US2 队列、US4 降级、US5 KPI）、**`live/events.py`**（US2 的 T053/T054/T056 与 T127/T130/T132 都改它）。按函数/区块分段提交，或先由一人建骨架。

### 补口任务的前置关系

| 补口 | 必须在…之前 | 原因 |
|---|---|---|
| T025 两套状态机 | T011 建 `live_events` 表 | 字段名/枚举一旦定错要迁移 |
| T026 健康态 7 值 | T010 建 `camera_states` 表 | 枚举进表 + CHECK 约束 |
| T027–T031 六张补口表 | Phase 3 开工 | 权限/审计/恢复/保留都要读它们 |
| T032 `timing_json` 等增列 | T011 | 同批 DDL |
| T033 迁移测试 | Phase 3 开工 | 保证 up/down 可回滚 |
| **T117 唯一测量层** | **T118 与 US1 的 MJPEG 叠加、US2 的全部测量** | 先收口再调用，否则在线会各写一份公式 |
| **T120 三段边界类型** | T121、T123、T125、T126 | 类型定了才知道表字段该有哪些 |
| **T123 V23 四表** | US2 的 T125/T129/T130、US5 的 T136 | 与 V18/V19 同批，避免 DDL 改两遍 |
| **T127 复核队列** | T056 的同步 VLM 调用必须先改成入队 | 否则背压无处可挂 |

---

## Parallel Example: US1 与 US2 双人并行

```bash
# 开发者 A（机位与画面）—— 约 T034/T040/T042/T046
Task: "live_api.py：GET/POST /api/cameras"
Task: "live_api.py：live.mjpg MJPEG 推流"
Task: "duty.js：机位列表接 GET /api/cameras"

# 开发者 B（告警与证据）—— 约 T050/T056/T060/T063/T127
Task: "primitives.py：6 个原语纯函数"
Task: "events.py：v5 证据状态 + 去重"
Task: "verify_queue.py：有界队列 + 降级链"
Task: "live_api.py：/api/live/alerts + ack/reject"
```

> 文件冲突见上表；最省事的做法是先由 A 建好 `live_api.py` 路由骨架与 `duty.js` 的区块注释，再分头加实现。

---

## Implementation Strategy

### MVP First（Phase 2B + US1）

1. Phase 1 + Phase 2（**含补口的表结构**）；
2. **Phase 2B**（唯一测量层 + 三段边界 + V23 四表）——这一步不做，后面每个故事都会各写一份测量；
3. Phase 3（US1）；
4. **停下验收**：单路 24 h 不掉线 + 值班台能看到画面 + 崩溃重启能自愈 + SC-023 一致性为 0；
5. 这一步就能对外演示"实时接入"，不需要等告警。

### 增量交付

- US1 → 演示"接入与在线"（含 kill -9 重启）
- US2 → 演示"前因回捞 + 5 s 判断"+"VLM 挂了照样报警"（**最需要的一段**）
- US3 → 演示"拔网线"
- US4 → 演示"挡住镜头，它说看不见"+"磁盘满了它告警而不是停写"
- US5 → 演示"每路每天多少钱"+"复核跳过比"
- US6 → 演示"同一镜像两种形态"

### 风险前置

- **R2（包级缓冲）** 与 **R4（1 Hz 观测体积）**：Phase 2 的 ringbuf 与 observer 必须在 US2 之前跑出数字，否则 5 s 承诺不成立。
- **R14（测量双写）**：T117 若只写成"另写一份更快的在线几何"，SC-023 必挂，且两份公式会长期漂移——这是 Phase 2B 存在的唯一理由。
- **R15（复核塞进首警路径）**：任何把 VLM 同步调用放进告警路径的实现都会让 SLO-1 破功（T122 用静态断言挡住）。
- **宪法 III（v1.2.0 已修订）**：`capability_tier=A` 现在有合法前提（测量层判别式模型）；但**语义结论仍必须由通用模型给原话或标未复核**，A 档不等于"自动定性"。
- **补口任务不要后置**：T025–T032、T123 若拖到 US1 之后，等于 DDL 改两遍（这是本次分析的主要发现）。

---

## Notes

- `[P]` = 不同文件、无未完成依赖
- 涉及提示词/模型/管线参数的任务，提交前附 `gt_v2` 回归对比表（AGENTS.md「提交前」）
- 每个 checkpoint 停下可独立验收，不要攒到最后一起测
- 未实测的数字（延迟、带宽、FA/24h、复核跳过比）**一律标 provisional**，不得写进对外材料当结论
- **2026-11-01 由 `/speckit-analyze` 补口**：原 87 项 → 116 项，新增 29 项覆盖 12 条零覆盖 MUST + 5 条 SC；
  同时按证据状态/处置生命周期拆分了两套状态机（M1）与健康态 7 值枚举（M2）
- **2026-11-09 由 `/speckit-tasks` 补口**：116 项 → **145 项**，新增 29 项（T117–T126 执行模型与三段、T127–T135 复核队列/背压/冷却/回捞、
  T136–T138 运行指标与口径、T139–T145 文档/门禁/免责声明/成本对账）；同步把 FR-059～070 / SC-023～028 的正文**补进 `spec.md` §J**
  （此前 revision 只声明了编号，063–070 无正文），重做 70 FR + 28 SC 的逐条覆盖对账（查出 FR-056、SC-014 两条真缺口并补上），
  并修正 T034 健康态 6→7 值与 T103 的 P10 语义错配
