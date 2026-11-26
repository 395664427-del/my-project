---
description: "Task list for 059 video-inspection-primitives implementation"
---

# Tasks: 视频深度侦查原语、分层视觉记忆与数学调度引擎（`059-video-inspection-primitives`）

**Input**: Design documents from `/specs/059-video-inspection-primitives/`
**Prerequisites**: [plan.md](plan.md)、[spec.md](spec.md)（6 US / 28 FR / 9 SC）、[research.md](research.md)（R1–R11 + U1–U4）、[data-model.md](data-model.md)（零新迁移槽，V38 保持空闲）、[contracts/](contracts/)（`visual-primitives.schema.json` + `tool-surface-and-verifier.md`）、[quickstart.md](quickstart.md)
**Tests**: 包含——规格 `SC-001`–`SC-009` 明确要求单元测试、契约测试、独立裁判与跨租户集成回归。
**Organization**: 按 `Setup → Foundational → US1..US6 → Polish` 分阶段组织，每个 User Story 可独立实施、验证与交付。

## Format: `[ID] [P?] [Story] Description`

- **[P]**: 可并行执行（涉及不同文件、无未完成依赖）
- **[Story]**: 所属用户故事（`US1`–`US6`）；Setup/Foundational/Polish 无故事标签
- 每个任务描述均含确切文件路径与门禁约束

## Path Conventions

单项目布局：`src/panoptes/`、`web/`、`tests/`、`scripts/`、`specs/`。
**宪法与门禁铁律**：
- 严守 `scripts/check_session_architecture.py`（禁止 `_system_prompt` 出现固定顺序 SOP；禁止新增 `*Planner` / `*Writer` / 第二执行循环）；
- 严守 `scripts/dispatch_fingerprint.py --check` (`dbc4c5f95a060fe5` 零变动)；
- 涉及 `agent_runtime._make_tools` / `_system_prompt` 改动后，确认 `count_growth=0` 并显式评审更新 `specs/043-unified-investigation-session/contracts/architecture-baseline.json`；
- 绝不 `git add -A`，绝不泄露 `.env` / 密钥。

---

## Phase 1: Setup（特性开关、事件白名单与双语/注册底座）

**Purpose**: 在编写业务逻辑前先落地可控灰度开关、041 事件词表与基础双语键值，防止运行期 500 与无开关风险。

- [X] T001 新增 6 个灰度特性开关（`PANOPTES_ENABLE_REVERSE_INSPECT` / `PANOPTES_DARKROOM_MODE` / `PANOPTES_CATALOG_AUTO_BUILD` / `PANOPTES_ANN_BACKEND` / `PANOPTES_EIG_HINTS` / `PANOPTES_ENABLE_LOCAL_SOT_FALLBACK`）及默认配置加载逻辑 in `src/panoptes/platform/config.py`
- [X] T002 [P] 注册 `059` 全量运行事件名（`bookmark_marked`、`bookmark_resolved`、`segment_mounted`、`segment_unmounted`、`darkroom_enhanced`、`belief_map_updated`）及安全载荷键 in `src/panoptes/agent/run_events.py` *（注：登记于 `EXTENSION_EVENT_TYPES_059` 与 `SAFE_PAYLOAD_KEYS`，同时保持 `run_events.py:append` 原文 AST 及 56 项 `EVENT_TYPES` 契约零漂移，运行时通过冻结事件 + `payload["event_type"]` 发射）*
- [X] T003 [P] 新增双语键（工具描述、`metric_uncalibrated` / `sr_model_unavailable` / `reverse_span_exceeded` / `darkroom_timeout` 错误码、`[REV]` 与 `RAW|ENHANCED` 展示文案）并通过 `scripts/check_i18n.py --check` in `src/panoptes/i18n/strings.py` + `web/app/reasoning-workbench.js`

---

## Phase 2: Foundational（跨故事共享基础设施与向后兼容契约）

**Purpose**: 所有核心用户故事共享的时基解码、缓存隔离、工具白名单上限与 `WorkingSet` 兼容定义。

**⚠️ CRITICAL**: 必须先完成 `Phase 2` 再展开 `US1`–`US6` 核心代码。

- [X] T004 扩展 `frame-cache@2` 参数指纹与七项指纹 `tool_version` 隔离字段（纳入 `order` / `frame_step` / `adaptive_dedup` / `target_handle` / `box_hash` / `enhance` / `darkroom_version`），并为数字暗房独立注册 `"darkroom"` 族名不混入 `"frames"` in `src/panoptes/media/frame_cache.py`
- [X] T005 [P] 扩展 `WorkingSet` 新增向后兼容字段 `bookmarks: tuple[VisualBookmark, ...] = ()` 与 `VisualBookmark` Pydantic 不可变模型（严格保留 `extra="forbid"`，并补单测验证不含 `bookmarks` 的历史 JSON 快照 100% 可反序列化）in `src/panoptes/agent/session/state.py`
- [X] T006 [P] 收敛单视频活跃基础工具选择逻辑：`_select_active_tool_names` 实现条件槽位置换（开启长片条件工具时释放已缓存的 `get_conversation_context` / `probe_scene` 槽位），确保任意时长下单视频活跃工具总量严格 **<= 15** in `src/panoptes/agent/agent_runtime.py` + `src/panoptes/agent/harness/specs.py`

**Checkpoint**: 基础开关、事件白名单、双语、缓存键隔离、兼容 `WorkingSet` 与 `<=15` 工具上限已就绪。

---

## Phase 3: User Story 1 - 收口 P0 工具契约、原生逐帧与关键窗口倒放（Priority: P1 · MVP）

**Goal**: 彻底补齐 `058 P0` 遗留工具参数断层，实现 `TimeBase` 对齐的无跳帧/等弧长抽帧与安全可裁判的倒放取证，并通过合规声明式 `_system_prompt` 指导模型。

**Independent Test**: 契约与单/集成测试确认 `TOOL_SPECS`/`eyes.py`/`measure_gap_window` 对齐、VFR `frame_step=1` 对齐 `pts_us`、`order="reverse"` 裁判用正序帧、`fixed_prompt_tool_sequence` 门禁 0 报错（quickstart §1–§2）。

### Tests for User Story 1

- [X] T007 [P] [US1] 编写 P0 残余对齐、原生 `frame_step=1` 时基对齐、静态保底等弧长、倒放 `[REV]` 水印、`<=15` 工具上限与 `_system_prompt` 合规静态测试 in `tests/unit/test_inspection_primitives_059.py`（新文件）
- [X] T008 [P] [US1] 编写 `order="reverse"` 观测进入四层独立裁判的规范正序兼容性集成测试 in `tests/integration/test_verifier_and_db_059.py`（新文件）

### Implementation for User Story 1

- [X] T009 [US1] 修复 `058 P0` 遗留参数面：对齐 `TOOL_SPECS["inspect_video_window"]` / `measure_gap_window` / `read_frame_text` 全字段（含 `video_id`/`layout`/`adaptive_dedup`/`target_handle`/`frame_step`/`order`/`enhance`/`bookmark_id`、`roi` nullable）；`measure_gap_window` 体内改用 `_owned_video(video_id)` 并按 `max(8, min(24, math.ceil(span*2.5)))` 满足 `>=2fps`；`eyes.py:774` 显式 `fps>0` 时改 `max(eff_fps, 4.0)` in `src/panoptes/agent/harness/specs.py` + `src/panoptes/agent/eyes_tools.py` + `src/panoptes/agent/eyes.py` + `src/panoptes/agent/agent_runtime.py`
- [X] T010 [US1] 实现消费 `056 pts_us TimeBase` 的顺序关键帧+`grab()/retrieve()` 解码器 `decode_step_frames`（填真实 `SourceFrameLocator`，缺失实测时基设 `boundary_eligible=False`）与含静帧保底地板 $\varepsilon$（<= `max_gap_s`）的等弧长采样重分配，写入 `_record_local_work` 双轨计数 in `src/panoptes/media/frames.py` + `src/panoptes/agent/eyes.py`
- [X] T011 [US1] 实现 `inspect_video_window(..., order="reverse")` 正序解码后内存倒排 + `[REV k/N]` 高对比时间戳烧录与 `eyes.describe@reverse` 逆向因果提示（受 `PANOPTES_ENABLE_REVERSE_INSPECT` 控制）；按 `MAX_REVERSE_SPAN_S=30s` 于媒体生产侧实现可选 `reverse_clip`（不在单视频基础观察集常驻）in `src/panoptes/agent/eyes.py` + `src/panoptes/agent/loop/media_tools.py`
- [X] T012 [US1] 更新 `SessionRuntimeAdapter` 与 `verify.py`：`order="reverse"` 观测进入 `_review_payloads` 时保存按规范时间升序重排的原始帧并附 `frame_order="reverse"` 元标识，保证四层裁判不因倒序误判 `unsupported` in `src/panoptes/agent/session/runtime.py` + `src/panoptes/agent/session/verify.py`
- [X] T013 [US1] 以**声明式工具边界卡**更新 `_system_prompt`（坐标优先 `target_handle`、区分 `xywh/xyxy`、能力参数与分辨力规则；**严禁出现顺序型 SOP 用词**；动态信息仍置末尾 `UserMessage` 保 KV Cache），跑通 `check_session_architecture.py --check --tree WORKTREE` 并显式评审 `_make_tools`/`_system_prompt` 指纹更新进 `specs/043-unified-investigation-session/contracts/architecture-baseline.json` in `src/panoptes/agent/agent_runtime.py`

**Checkpoint**: US1（P0 遗留清零 + 真逐帧 + 裁判安全倒放 + 合规提示词）独立可测且四门全绿（MVP 基线达成）。

---

## Phase 4: User Story 2 - 动态跟随抠图放大、无检测器兜底与相对物理测距（Priority: P1 · MVP）

**Goal**: 解决移动小目标 zoom 跑框、非 COCO 目标无句柄可追、标清误切片与缺乏误差校验测距的四大实战难题。

**Independent Test**: 移动框 1€ Filter 跟踪单测 + 无句柄 CSRT/LK 起轨单测 + 标清 6×6 禁令单测 + Jacobian 远景测距误差拒绝单测全绿（quickstart §2）。

### Tests for User Story 2

- [X] T014 [P] [US2] 扩展单测：1€ Filter 平滑跟随、双目标动态并集框、无检测器 `roi+anchor_t` CSRT/LK 双向兜底、`detect_window` 双出 `xywh+xyxy`、标清宽度 `<=720` 禁止 6×6 切片、以及 Jacobian 单应误差门 `$2\sigma_d/d > 0.35$` 拒绝假米制 in `tests/unit/test_inspection_primitives_059.py`

### Implementation for User Story 2

- [X] T015 [P] [US2] 新建动态跟随追踪模块 `roi_tracker.py`（提取 `WorkingSet.entity_graph` `±0.5s` 框或 `roi_keyframes` 经 1€ Filter 速度自适应低通滤波，支持双目标实时并集居中 + 25% 外扩 + `[interp]`/`[track_lost_pad]` 标注；无 `target_handle` 且传 `roi+anchor_t` 时启用 `TrackerCSRT`/LK 稀疏光流双向兜底，受 `PANOPTES_ENABLE_LOCAL_SOT_FALLBACK` 控制）并接入 `roi_focus.py`（替换近似 fps 为 `TimeBase`、加入 `_record_local_work`）in `src/panoptes/agent/roi_tracker.py`（新文件）+ `src/panoptes/agent/roi_focus.py`
- [X] T016 [P] [US2] 更新 `detect_window` 与开放词汇槽：输出双写 `bbox_xywh` + `bbox_xyxy`；对帧宽 `<=720px` 强制禁止 6×6 整帧盲目切片（`station_congestion` 纪律）；接通 `OpenReferringProvider` 作为可选开放词汇定位适配器（无权重诚实 fail-closed）in `src/panoptes/agent/tools/detect.py` + `src/panoptes/providers/open_referring.py`
- [X] T017 [US2] 为 `perception/geometry.py` 增补一阶 Jacobian 单应协方差传递计算 `distance_m ± 2σ_d`（$2\sigma_d / d > 0.35$ 诚实拒绝精确米制），新建 `geometry_tool.py` 并通过 `measure_geometry_window` 注册到 `agent_runtime.py`、`ROLE_TOOLS["assistant"]`（`specs.py`）与 `_PARALLEL_READ_TOOLS`（`session/runtime.py`）in `src/panoptes/perception/geometry.py` + `src/panoptes/agent/tools/geometry_tool.py`（新文件）+ `src/panoptes/agent/harness/specs.py` + `src/panoptes/agent/session/runtime.py` + `src/panoptes/agent/agent_runtime.py`

**Checkpoint**: US2（跟随放大 + 零句柄兜底 + 测距误差门）全绿并可与 US1 协同运行。

---

## Phase 5: User Story 3 - 一等书签回看与跨轮持久观察回查（Priority: P1）

**Goal**: 让模型像专业侦查员一样“扫片即钉书签，按需/并发升档回看”，且跨多轮对话可从 DB 唤醒历史全观察并在配额受控下读回关键证据原图。

**Independent Test**: 历史快照兼容性、`mark_moment` 串行 CAS 隔离、`inspect_video_window(bookmark_id=...)` 穿透 `M-3` 门写 `refines` 边、第 2 轮 DB `recall_observation` 跨租户 404、`storage_objects` 去重归档全部绿（quickstart §2）。

### Tests for User Story 3

- [X] T018 [P] [US3] 补充单/集成测试：`mark_moment` CAS 提交不进并行池、`inspect_video_window(bookmark_id=...)` 携带 `purpose="verify"` 穿透 `M-3` 并改写 `resolved`+`refines` 边、跨轮 DB `recall_observation`（含跨用户/租户同形 404）与关键帧 `storage_objects` SHA-256 去重及配额拒绝测试 in `tests/unit/test_inspection_primitives_059.py` + `tests/integration/test_verifier_and_db_059.py`

### Implementation for User Story 3

- [X] T019 [US3] 在 `agent_runtime.py` 与 `session/runtime.py` 接入只写 WorkingSet 的 `mark_moment`（不入 `_PARALLEL_READ_TOOLS`，并发批内优先串行 CAS 提交），并为 `inspect_video_window` 补全 `bookmark_id` 解析模式：自动回填原书签信息、附带 `purpose="verify"` 通过 `M-3/M-03a` 门禁，执行完毕写入 `EvidenceEdge(kind="refines")` 并把书签置 `resolved` in `src/panoptes/agent/agent_runtime.py` + `src/panoptes/agent/session/runtime.py` + `src/panoptes/agent/eyes_tools.py`
- [X] T020 [P] [US3] 扩展 `VisualWorkingMemoryProcessor`：无论如何触发热窗口折叠，`open` 状态书签始终投影紧凑单行 `[OPEN BOOKMARKS]` 清单留存焦点区 in `src/panoptes/agent/harness/visual_working_memory.py`
- [X] T021 [US3] 升级 `_make_recall_tool` 支持内存未命中时带 `(tenant_id, user_id, investigation_id)` 窄条件回查 DB `observations` 原文；新增 `storage_archive.py` 仅针对 `Bookmark` / `PinnedVisualCard` / `Claim` 引用帧按 SHA-256 去重+TTL+`056` 每用户配额检查归档进 `storage_objects` in `src/panoptes/agent/session/runtime.py` + `src/panoptes/agent/session/storage_archive.py`（新文件）

**Checkpoint**: US3（书签闭环 + 跨轮 DB 唤醒 + 受控原图归档）完成并保留单视频工具白名单 ≤15。

---

## Phase 6: User Story 4 - L0 全能雷达、1M 分层上下文卸载与双后端云就绪检索（Priority: P2）

**Goal**: 打通 30–120 分钟长片多路异步冷建档，补齐静态遗留与声学三态 L0 盲区，上线真从消息数组移除的段挂载/卸载（不设累计上限），消除 20K 向量截断，兼容 `056` PG 多副本，守住未知时钟与 OSD 锚点防呆。

**Independent Test**: 静态包/音轨三态 L0 测试、`RESUME_LEADER` 锁编译测试、`SubagentRail` 非几何配额测试、`segment_context(unmount)` 保持 Trace/DB 保真但卸载 prompt 测试、25K+ SQLite-FAISS & PG-`pgvector` 适配器测试、未知时钟 `alpha=0` 测试全绿（quickstart §3）。

### Tests for User Story 4

- [X] T022 [P] [US4] 编写 L0 长跨度 SSIM 静态物变化、音频三态/声学脉冲、段挂载卸载与 128K 水位（零累计上限）、`SubagentRail` 独立分片配额、25,000+ 条目双后端 ANN 无截断及 `unknown` 时钟 `alpha=0` + OSD 检测单测 in `tests/unit/test_context_ann_math_059.py`（新文件）

### Implementation for User Story 4

- [X] T023 [P] [US4] 扩展 L0 零 Token 感知两通道：① 长跨度背景/结构 SSIM 差分通道（`t` vs `B_0` 及 `t-ΔT`）抓静态遗留物与消失；② 接入 `media/audio.py` 提取声学能量突变并严格在 L0/L2 骨架写入音频三态 `audio_present | audio_absent | asr_unavailable` in `src/panoptes/signals/frame_diff.py` + `src/panoptes/agent/eyes.py` + `src/panoptes/catalog/stages.py`
- [X] T024 [P] [US4] 接通 `catalog/` 异步 L0/L1/L2 编译流程（受 `PANOPTES_CATALOG_AUTO_BUILD` 控，绑定 `056` 分布式锁/`RESUME_LEADER` 防多副本重算）；取消 `SubagentRail.create_lease` 0.5 默认几何衰减改显式分片/比例配额 in `src/panoptes/catalog/long_video.py` + `src/panoptes/agent/harness/rails/subagent_rail.py`
- [X] T025 [US4] 实现合并条件工具 `segment_context(action="mount"|"unmount")`（长片条件激活并释放低频元工具保 `<=15`）及 VWM `unmount` 真移除逻辑：卸载出后续模型请求消息组但 041 Trace 与 DB `WorkingSet` 全量留真；确立 ≤128K 软控/动态卸载且**不设累计 Token 硬上限（`054 FR-008`）** in `src/panoptes/agent/harness/visual_working_memory.py` + `src/panoptes/agent/agent_runtime.py` + `src/panoptes/agent/harness/specs.py`
- [X] T026 [US4] 新建双后端向量检索抽象 `vector_backend.py`（SQLite 用 FAISS/sqlite-vec，生产 PostgreSQL 多副本用 `pgvector` + OBS 分片，均回退分批余弦并显式报 `ann_backend`），替换 `retrieval/search.py:411` 的 `20000` `scan_limit` 暴力截断（保持租户+属主过滤）in `src/panoptes/retrieval/vector_backend.py`（新文件）+ `src/panoptes/retrieval/search.py`
- [X] T027 [P] [US4] 约束跨源时空核在 `alignment="unknown"` 时强制 `alpha_cc_prime=0.0`；新增首/双帧多画面分屏检测提示及 OSD 烧录墙钟时间锚点提取写进视频元上下文 in `src/panoptes/agent/loop/camera_topology.py` + `src/panoptes/agent/eyes.py`

**Checkpoint**: US4（全能 L0 + 可控 1M 卸载上下文 + 无截断双后端检索 + 跨源防呆）可独立测试并兼容 `056` 云副本架构。

---

## Phase 7: User Story 5 - 数学调度信号、双轨记账与纠错撤回联动（Priority: P2）

**Goal**: 上线严守宪法 X（零 `*Planner` / 只读提示投影）的 CUSUM/BOCPD 雷达、EIG/拟阵建议、相关折减 SPRT 护栏与 `withdrawn` 信念熵逆向重置，全局部运算纳入 `_record_local_work` 与并发限流。

**Independent Test**: 架构门禁零 Planner 报错、CUSUM/BOCPD + 2+1 对照窗测试、SPRT 相关性折减与 `CoverageCube` 未覆盖防早停测试、Claim `withdrawn` 重置信念熵测试全部绿（quickstart §3）。

### Tests for User Story 5

- [X] T028 [P] [US5] 增加 CUSUM/BOCPD 变点与 P1 对照窗校验、EIG/拟阵只读提示排序、SPRT 相关系数折减与 `CoverageCube` 物理覆盖否定硬门、Claim `withdrawn` 重置信念单元格熵与本地 `_record_local_work` 并发上限单测 in `tests/unit/test_context_ann_math_059.py`

### Implementation for User Story 5

- [X] T029 [P] [US5] 将 `eyes.py` `motion_map` 升级为双边 CUSUM + BOCPD 变点概率分布，强制按分区拟阵（前/中/后保底配额）挑窗并在 P1 插入 `2 随机未命中 + 1 命中` 对照窗（宪法 VI）in `src/panoptes/signals/frame_diff.py` + `src/panoptes/agent/eyes.py`
- [X] T030 [US5] 新建纯数学只读辅助 module `belief_math.py`（时空信念细胞、高斯核传播含 `unknown` 时钟清零、EIG 性价比排序、相关系数折减的 SPRT 启发式边界且硬绑 `CoverageCube` 完成门、全部结果标 `provisional`）接入 `TaskPlanningRail` 只读投影 `[DynamicPlanningHints]`（受 `PANOPTES_EIG_HINTS` 控，零 `*Planner`）并在 `VisualWorkingMemoryProcessor` 处理 `withdrawn/superseded` 时回调重置对应时空细胞熵 in `src/panoptes/agent/harness/belief_math.py`（新文件）+ `src/panoptes/agent/harness/rails/planning_rail.py` + `src/panoptes/agent/harness/visual_working_memory.py`
- [X] T031 [P] [US5] 将 `frame_step=1` / CSRT 跟踪 / `reverse` 倒放 / L0 计算接入 `ResourcePools` LPT + Work-Stealing + 同前缀并发聚批并统一调用 `_record_local_work` 记双轨资源及执行受控进程/线程池限流与超时熔断 in `src/panoptes/agent/agent_runtime.py` + `src/panoptes/agent/session/runtime.py`

**Checkpoint**: US5 数学调度信号、相关性稳健停止与纠错回滚联动完成，架构零违规。

---

## Phase 8: User Story 6 - 数字暗房高清还原与双轨/隐私/阶梯防线（Priority: P3 · GT 门控）

**Goal**: 在守住宪法 I/III/V/VI 底线下上线 `darkroom/` 物理优先高清还原、条件神经 GT 门开关、`verify.py` 原图锚定、`classify_evidence_tier` 降权与人脸/生物特征禁令。

**Independent Test**: 暗房低位移 `<0.15px` 短路门、ECC+残差 $M_k$ MAP 多帧融合与 4s 超时、缺失模型报 `sr_model_unavailable`、人脸恢复注册被拒、`neural_visual_aid` 在 `classify_evidence_tier` 禁止覆写 `l2_dense` 与禁入测距单测全绿（quickstart §4）。

### Tests for User Story 6

- [X] T032 [P] [US6] 编写数字暗房全集测试：6 维退化诊断、亚像素 `<0.15px` 短路、$M_k$ 抗重影物理融合 + `<=4s` 硬超时、`L_neural` 缺权重/开关关闭诚实返 `sr_model_unavailable`、人脸恢复注册拒绝、双轨并列图+裁判原帧锚定、`classify_evidence_tier` 禁越级及测距/掩码/ReID 拒收增强图测试 in `tests/unit/test_darkroom_059.py`（新文件）+ `tests/integration/test_verifier_and_db_059.py`

### Implementation for User Story 6

- [X] T033 [US6] 新建 `src/panoptes/darkroom/` 包：`diagnose.py`（6 维退化评估 + 亚像素多样性 `<0.15px` 门控）、`l_phys.py`（Lucky Frame 梯度选峰 + 2× Lanczos ECC/光流 + $M_k$ 残差门 MAP 融合 + CLAHE + 四角透视矫正 + 4s 超时保护）、`neural_gate.py`（受 `PANOPTES_DARKROOM_MODE` 与 GT 门控，**明确拒载任何带 `face_restoration` / `biometric_id` 标记模型以守宪法 III**）与 `pipeline.py`（输出 `LEFT RAW | RIGHT ENHANCED` 并列对比图 + 独立原生/增强双句柄）in `src/panoptes/darkroom/`（新目录）
- [X] T034 [US6] 将 `enhance="physical"|"neural"` 接通 `inspect_video_window(tool="zoom")` 与 `_record_local_work` 双轨计时及受控池（并发 ≤2）；`scope.review_payloads` 写入独立 `raw_frames`（主裁决锚）+ `enhanced_frames` 并更新 `verify.py` 锚定 `raw_frames` in `src/panoptes/agent/eyes.py` + `src/panoptes/agent/agent_runtime.py` + `src/panoptes/agent/session/runtime.py` + `src/panoptes/agent/session/verify.py`
- [X] T035 [US6] 更新 `classify_evidence_tier` 与 `supersedes_lower_density`：`enhance="neural"` 显式归 `visual_aid`（禁止覆写任何 `l2_dense` / `l3_zoom` 原生结论）；在 `measure_gap_window` / `measure_geometry_window` / `segment_mask` / `reid_compare` 入口禁止消费 `physical_visual_aid` / `neural_visual_aid` 产物 in `src/panoptes/agent/effort.py` + `src/panoptes/agent/tools/geometry_tool.py` + `src/panoptes/agent/tools/mask.py` + `src/panoptes/agent/tools/reid.py`
- [ ] T036 [US6] *(GT Gate · **BLOCKED**)* 整理 20–30 例真实低清模糊车牌/标识/小目标对比 GT 集，产出 `L_phys` 与条件 `L_neural` 对比评估报告存入 `specs/059-video-inspection-primitives/validation.md`；未测得净提升且确认低幻觉前保持 `PANOPTES_DARKROOM_MODE=physical`（不可默认开 `neural`）in `specs/059-video-inspection-primitives/validation.md` *（注：离线 `L_phys` 行为与 `L_neural` / 宪法 III 拒绝机制已测并写入 `validation.md` §4；真实 20–30 例人类 GT 素材待收集，开关锁定 `physical`）*

**Checkpoint**: US6（物理优先数字暗房 + GT 门控 + 宪法 III/I 防线）闭环完成。

---

## Phase 9: Polish & Cross-Cutting Concerns（前端工作台、能力对等与最终四门收口）

**Purpose**: 同步前台工作台渲染、对外能力清单与 `057 MCP` 对等声明，完成跨模块 AST 指纹与全仓回归验证。

- [X] T037 [P] 更新推理工作台渲染 `VisualBookmark` 时间轴锚点、`[REV]` 倒放徽章及 `RAW vs ENHANCED (l_phys/l_neural)` 辅助标注（保持零构建 JS 与 `reasoning-workbench.js` 双语键）in `web/app/reasoning-workbench.js`
- [X] T038 [P] 同步更新能力目录 projection、自检诊断 (`doctor`) 与 `057` MCP 对等矩阵（如实反映新侦查能力、`ann_backend` 与暗房门控不可用码）in `src/panoptes/capabilities/registry.py`（被 `catalog.py` 消费）+ `src/panoptes/agent/doctor.py` + `src/panoptes/interfaces/parity.py`
- [X] T039 核对并最终显式评审所有受指纹保护的符号变化（仅限 `agent_runtime._make_tools` / `_system_prompt`；`run_events.py:append` 保持原文 AST），确认 `count_growth=0` 且 `dispatch_fingerprint.py --check` (`dbc4c5f95a060fe5`) 未变 in `specs/043-unified-investigation-session/contracts/architecture-baseline.json`
- [X] T040 执行全套仓库四门与单元测试：`ruff check src tests`、`python scripts/dispatch_fingerprint.py --check`、`python scripts/check_session_architecture.py --check --tree WORKTREE`、`python scripts/check_i18n.py --check`、`bash scripts/check-secrets.sh`、`pytest tests/unit tests/contract -q` *（注：四门+secrets 全绿；`059` 专项 104 passed；全量 unit+contract 5,825 passed / 2 pre-existing non-059 failed / 5 skipped；`web/tools/smoke.py` 因缺 Chromium binary 标 `UNMEASURED`）*
- [X] T041 运行 `quickstart.md` 端到端离线+长片对照验证并将实测基线与任何受限于网关/GT 的 `BLOCKED / provisional` 诚实结论归档 in `specs/059-video-inspection-primitives/validation.md`
- [X] T042 同步更新 `specs/_registry/README.md` 中的 `059` 实施状态行并清理无用临时缓存文件 in `specs/_registry/README.md`

---

## Dependencies & Execution Order

### Phase Dependencies

- **Phase 1 (Setup) → Phase 2 (Foundational)**: 顺序阻塞（T001–T006 必须在任何核心 Story 实现之前就绪）。
- **Phase 3 (`US1`) & Phase 4 (`US2`) & Phase 5 (`US3`)**: 均依赖 `Phase 2`。建议按 **`US1`（T009–T013）→ `US2`/`US3` 并行**推进（三者共筑核心侦查 MVP；注意共用 `agent_runtime.py` 与 `session/runtime.py` 时协调编辑顺序）。
- **Phase 6 (`US4`) & Phase 7 (`US5`)**: 在核心侦查工具面（`US1–US3`）稳定后并行或顺序展开，其中 `T023`（L0 双盲区）和 `T026`（双后端 ANN）可与 `US4/US5` 内部其他模块 `[P]` 并行。
- **Phase 8 (`US6`)**: 独立新包 `src/panoptes/darkroom/`（`T033`）可提前准备，最终接线依赖 `US1`（`verify.py` 多帧入包）与 `Foundational`（`frame-cache@2` 隔离），`T036` 需真实 20–30 例模糊 GT 评测（环境/素材不足时诚实保持 `physical` 默认并记 `provisional`）。
- **Phase 9 (Polish)**: 在所有选定 User Stories 收工后统一完成前端 `T037`、对等 `T038`、基线显式评审 `T039` 与全仓四门归档 `T040–T042`。

### Parallel Opportunities

- Setup 内：`T002`（`run_events.py`）与 `T003`（双语）完全并行。
- Foundational 内：`T005`（`WorkingSet`）、`T006`（`<=15` 工具裁剪逻辑）与 `T004`（`frame_cache`）可并行。
- US2 内：`T015`（`roi_tracker.py`）与 `T016`（`detect.py`/`open_referring`）可并行写，最后汇入 `T017`/`agent_runtime.py`。
- US4/US5/US6 的独立核心算法包（`vector_backend.py`、`belief_math.py`、`darkroom/`）互不冲突，可由多名开发者或并行工作树同时研发，最后统一收敛到 `agent_runtime.py` 与 `architecture-baseline.json` 评审。

### Implementation Strategy (Recommended Rollout)

1. **Wave 1 + Wave 2 (MVP: Phase 1–5 / US1–US3)**: 立即打通所有工具断点、真逐帧/倒放、跟随放大/CSRT兜底、同纵深/误差测距、书签回看与跨轮 DB 唤醒。
2. **Wave 3 (Scale: Phase 6–7 / US4–US5)**: 补齐 L0 静态/声学双盲区、双后端 ANN 去截断、`segment_context` 卸载、CUSUM/BOCPD + 只读 EIG 与撤回熵重置，跑通 30 分钟 × N 路实测。
3. **Wave 4 (Quality Gate: Phase 8–9 / US6 + Polish)**: 落地 `L_phys` 暗房与全套防线；条件允许下跑完 20–30 例 GT 集再决定是否打开 `L_neural`；统一四门与状态归档。
