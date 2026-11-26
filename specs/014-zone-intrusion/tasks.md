---
description: "Task list for 014 高价值区域闯入监测场景包（zone_intrusion）"
---

# Tasks: 014 高价值区域闯入监测场景包（zone_intrusion）

**Input**: Design documents from `/specs/014-zone-intrusion/`

**Prerequisites**: plan.md（必读，含 Constitution Check 与模块落点）、spec.md（用户故事 P1–P5）、research.md（10 项决策，含视觉路由踩坑）、data-model.md（实体与默认值）、contracts/interfaces.md、quickstart.md（验收步骤）

**Tests**: 包含测试任务——宪法质量门要求确定性纯函数（区域判定/风险分级/信号区间化）必须有同输入同输出单测，平台/契约层沿用既有测试体系；测试先写、先失败。

**Organization**: 按用户故事分组（US1 事件巡检记录 → US2 区域 HUD 视频 → US3 聊天入口 → US4 列车裁决 → US5 评测门），每个故事独立可测、可交付。

## Format: `[ID] [P?] [Story] Description`

- **[P]**: 可并行（不同文件、无未完成依赖）
- **[Story]**: 所属用户故事（US1–US5）；Setup/Foundational/Polish 阶段无故事标签
- 描述必须带确切文件路径

## Path Conventions

- 单仓多组件：引擎与平台 `src/panoptes/`，前端 `web/`，测试 `tests/`，GT 标签 `specs/014-zone-intrusion/gt/`

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: 分支与场景包骨架就位

- [X] T001 从 main 创建并切换分支 `014-zone-intrusion`
- [X] T002 创建场景包骨架 `src/panoptes/scenario/packs/zone_intrusion.py`（最小 ScenarioPack 声明，analysis_mode 暂用占位、下一阶段补 "monitoring"；在 `src/panoptes/scenario/loader.py` `_BUILTIN` 注册；`panoptes packs` 可列出 zone_intrusion）

**Checkpoint**: 包骨架可加载，后续阶段可开始。

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: 场景包 schema 扩展、免费信号模块与双语地基——所有用户故事的前置

- [X] T003 扩展 `src/panoptes/scenario/schema.py`：`analysis_mode` 增加 `"monitoring"`（监测型不要求 event_types/prompts，校验与 "statistics" 同构）；新增 `ZoneIntrusionSpec` 并挂到 ScenarioPack（字段与默认值严格按 data-model.md：`sample_fps=2.0`、`tile_grid=6`、`tile_overlap=0.2`、`conf_threshold=0.15`、`track_high_conf=0.2`、`person_classes=["person"]`、`train_fg_frac=0.08`、`train_blob_w_frac=0.35`、`train_min_s=2.0`、`train_warmup_s=2.0`、`max_duration_min=30.0`、`max_adjudication_intervals=3`）；`src/panoptes/scenario/packs/zone_intrusion.py` 填入 PACK（gt_ref 指向 `specs/014-zone-intrusion/gt/zone_intrusion_gt_v1.json`）
- [X] T004 [P] 免费信号模块 `src/panoptes/signals/train_presence.py`：信号曲线→候选列车区间纯函数（`train_fg_frac`/`train_blob_w_frac`/`train_min_s`/`train_merge_gap`/`train_warmup_s` 由调用方注入；只提议不定性——宪法 II 边界写进模块 docstring）；单测 `tests/unit/signals/test_train_presence.py` 用合成曲线覆盖：真列车段、手持晃动段（应提议，交裁决否决）、空段、预热期忽略
- [X] T005 [P] 双语字符串：`src/panoptes/i18n/strings.py` 新增 `_ZONE_STRINGS` 并并入 STRINGS（约 30 键，zh/en 同批：`zone.ack`、`zone.recipe.done`、`zone.queued/running/failed/finishing`、`zone.hud.title/banner_train/banner_suspect/inzone/missed`、`zone.risk.confirmed/suspected/none`、`zone.train.confirmed/rejected/unreviewed`、`zone.limit.*`（固定机位/最小可检高度/ID 碎片化/初值判据）、`zone.class.person`、`zone.error.*`）；**同批**补 `src/panoptes/platform/conversations.py` 本地 TEXT（该文件有独立 TEXT 与静默空回退——013 踩坑，缺一处会话即空文案）
- [X] T006 [P] GT 占位 `specs/014-zone-intrusion/gt/README.md`：gt_v1 格式说明（见 data-model.md ZoneIntrusionGT）、标注口径（脚点入区即算进入、±1s 对齐）、媒体不入 Git 纪律

**Checkpoint**: 包参数、信号模块、双语键、GT 格式就绪，US1–US5 可并行展开。

---

## Phase 3: User Story 1 - 划定区域并获得闯入事件巡检记录 (Priority: P1) 🎯 MVP

**Goal**: 用户带区域定义发起监测任务，得到事件时间线 + 截图证据 + 可复算台账的双语巡检记录；失败与空结果语义诚实。

**Independent Test**: `panoptes zone --video <铁路视频> --zones-json …` 端到端出报告；重跑 ledger 事件字段逐项一致；缺权重/缺区域/超时长诚实失败。

### Tests for User Story 1 ⚠️（先写，先失败）

- [X] T007 [P] [US1] 纯函数单测 `tests/unit/perception/test_zone.py`：底部中心点 `(x+w/2, y+h)` 多边形包含（射线法）、迟滞 ≥min_hits、间隔 ≤merge_gap_samples 合并、滞留 ≥min_dwell_s 事件化、多区域归属、`interval_state`（confirmed/suspected/""，被否决区间不挂状态、±risk_tolerance_s 相交）
- [X] T008 [P] [US1] 管线单测 `tests/unit/pipeline/test_zone_pipeline.py`：FakeDetector 合成视频（区域内行人轨迹 + 区域外干扰框 + 前景信号段）→ 事件数/区间/截图对（裁剪+全景）/ledger 字段断言；`--no-hud` 跳过渲染；错误码 `zones_missing`/`model_missing`/`video_too_long`

### Implementation for User Story 1

- [X] T009 [US1] 判定纯函数 `src/panoptes/perception/zone.py`：`point_in_zone` / `zone_segments`（迟滞+合并）/ `events_from_segments` / `interval_state`；无 IO，参数全部来自 ZoneSpec
- [X] T010 [US1] 编排管线 `src/panoptes/pipeline/zone_pipeline.py`：probe→按 `sample_fps` 采样→`detect_tiled(grid=spec.tile_grid)` 人员检测→`MultiObjectTracker(high_conf=spec.track_high_conf)` 跟踪（research R6：低分建轨靠 min_hits 过滤）→区域状态机→`signals/train_presence` 提议区间→事件截图对（入区帧裁剪 + 全景帧）→双语巡检记录→run_dir 产物（`ledger.json`/`run_log.json`/`report.zh.md`/`report.en.md`/`frames/`/`player_package.json` 最小诚实包）；进度回调与 013 stats 同构
- [X] T011 [US1] 报告渲染（并入 zone_pipeline 或独立模块）：巡检结论（事件数/高风险/疑似/最长滞留）、事件时间线表、证据截图引用（整行 `![alt](frames/…)` 走授权通道）、列车区间渲染（`_fmt_intervals`：confirmed/rejected/unreviewed 中文标签）、统计口径与已知局限声明（引用 `zone.limit.*`）
- [X] T012 [US1] CLI `src/panoptes/cli.py` 新增 `zone` 子命令（`--video --pack zone_intrusion --lang --zones-json --no-hud --adjudicate --out`；`--adjudicate` 构造裁决器：`RunConfig` + `LLMClient`，**视觉调用用 `cfg.fast_model`**——research R5 踩坑）；退出码 0/2/3 与 contracts 一致
- [X] T013 [US1] 平台分发：`src/panoptes/platform/tasks.py` 增加 `mode == "monitoring"` 分支（zones 传入子进程）；`src/panoptes/platform/app.py` 任务创建校验（`mode=monitoring` 且缺 `zones` → 422 `invalid_input` detail="zones"）；`_task_payload`/`artifacts.py` 复用 `annotated` 标志（白名单零改动）
- [X] T014 [US1] 区域预设持久层：`src/panoptes/platform/db.py` + `migrations.py` 新增 `zone_presets` 表（`id, tenant_id, user_id, video_id, name, polygon, params, created_at`；唯一约束 `(tenant_id, user_id, video_id, name)`）与 repo 函数（list/create/delete，全部带 tenant+user 过滤）
- [X] T015 [US1] 预设 API：`src/panoptes/platform/app.py` 增加 `GET/POST/DELETE /api/videos/{video_id}/zones`（polygon ≥3 顶点校验、同名 409、越权/不存在同形 404、审计日志）
- [X] T016 [US1] 集成测试 `tests/integration/test_zone_api.py`：注册登录→上传视频→建预设→带 zones 发 `mode=monitoring` 任务→轮询到 `succeeded`→`has.report/has.annotated` 为真→报告图片经 `/api/media/` 授权加载（限流豁免复用）→未登录 401/越权 404 同形→缺 zones 422→预设 CRUD 与 409
- [X] T017 [US1] 确定性验证：同一视频同一 zones 连跑两次，比较 `ledger.json` 事件字段（event_id/区间/dwell/train_state）逐项一致（集成测试断言；SC-002）

**Checkpoint**: US1 独立可用——CLI 与平台两条路都能出巡检记录；宪法 I/V 验收通过（每事件有截图证据、失败有原因、空结果带口径说明）。

---

## Phase 4: User Story 2 - 看带区域标注的 HUD 视频 (Priority: P2)

**Goal**: 任务详情页播放区域标注视频：多边形高亮、区域内红框、区域外灰框、列车横幅三态、事件计数与时间线一致。

**Independent Test**: 打开成功任务详情页播 `video_annotated.mp4`，抽查 10 个时刻 HUD 计数=时间线推导值（SC-004）；切换原始视频对照。

### Tests for User Story 2 ⚠️

- [X] T018 [P] [US2] 渲染单测 `tests/unit/pipeline/test_render_zone_video.py`：多边形半透明叠加、人框三色（区域内红/区域外灰/非人员不画）、横幅状态（confirmed→"列车在场"/unreviewed→"疑似列车（未确认）"/rejected→无）、事件计数、`_load_font` 缺失时 ASCII 回退不崩

### Implementation for User Story 2

- [X] T019 [US2] `src/panoptes/pipeline/render_zone_video.py`：复用 `render_stats_video` 的 `_load_font/_put_text`；输出名固定 `video_annotated.mp4`（research R8 白名单复用）；漏检目标不画框并在画面声明（`zone.hud.missed`）
- [X] T020 [US2] zone_pipeline 集成 HUD：渲染开关与帧生成（2fps 采样 ×12 帧编码 24fps，同 013）；HUD 事件计数按台账推导（SC-004 断言进 T018 单测）
- [X] T021 [US2] 前端验收：`web/app/views/analysis.js` 播放源切换对 monitoring 任务生效（既有能力，纳入验收）；`web/tools/smoke.py` 回归

**Checkpoint**: US1+US2 合起来是完整的产品体验：报告 + 视频 + 截图。

---

## Phase 5: User Story 3 - 在对话里直接要区域监测结果 (Priority: P3)

**Goal**: 聊天入口"闯入/围栏/敏感区域"意图命中 Recipe，确认后执行并回链；宪法 IX：显式请求不落泛化兜底。

**Independent Test**: 聊天页发"看下有没有人闯入铁路区域"→回明确认话术→任务创建→完成回话回链报告与标注视频。

### Tests for User Story 3 ⚠️

- [X] T022 [P] [US3] 单测 `tests/unit/agent/test_zone_recipe.py`：意图关键词路由命中 zone_intrusion（zh/en 关键词表）、Recipe 计划声明确定性口径与区域要求、能力清单含 `zone_intrusion.watch.v1` 前提（固定机位/≤30 分钟/需区域）
- [X] T023 [P] [US3] 集成测试 `tests/integration/test_zone_chat.py`：mode="monitoring" 发消息→ack 含任务 id→完成回话含"闯入/事件"措辞与回链（不套统计话术）；缺区域时 ack 明示默认区域或引导（宪法 IX 断言）

### Implementation for User Story 3

- [X] T024 [US3] Recipe 注册 `src/panoptes/agent/recipes/builtin.py`：`ZONE_WATCH`（`zone_intrusion.watch.v1`，镜像 FLOW_STATS_LEDGER 结构）
- [X] T025 [US3] 意图路由 `src/panoptes/agent/planning.py`：监测关键词（闯入/围栏/敏感区域/入侵/禁区/铁路沿线/zone/perimeter/intrusion/fence）→ zone_intrusion；复用 013 的"未匹配包兜底到对应 Recipe"模式
- [X] T026 [US3] 聊天桥 `src/panoptes/platform/agent_api.py` mode="monitoring" 分支（镜像 statistics：repo.create_task + runner.submit + ack `task_id`）；`src/panoptes/platform/conversations.py` 监测分支（ack 用 `zone.ack`、queued/running 不套统计话术、成功用 `zone.recipe.done` 回链）
- [X] T027 [US3] 前端 `web/app/views/chat.js` 第四模式按钮"区域监测"（data-mode="monitoring"，`chat.mode.monitoring(Hint)` i18n 双语；版本号 bump `chat.html`）

**Checkpoint**: US1–US3 全通：聊天/CLI/平台三入口一致。

---

## Phase 6: User Story 4 - 列车在场风险分级与裁决留痕 (Priority: P4)

**Goal**: 免费信号提议 → 大模型逐区间三态裁决；事件风险分级正确且裁决全程留痕；网关不可用时诚实降级。

**Independent Test**: 原型三段视频回归：v1 区间 confirmed、v2/v3 rejected（附模型原话）；断网重跑 unreviewed + 事件"疑似"。

### Tests for User Story 4 ⚠️

- [X] T028 [P] [US4] 裁决单测 `tests/unit/agent/test_zone_adjudication.py`：JSON 三态解析（true/false）、`truncated=True` 判失败（宪法 V）、空响应→unreviewed、`model_fn=None`→unreviewed 不调网关、区间数 >`max_adjudication_intervals` 截断并留痕、**裁决后事件 train_state 统一重算**（原型踩坑：先算后裁留过期状态——回归断言）

### Implementation for User Story 4

- [X] T029 [US4] `src/panoptes/agent/zone_adjudication.py`：区间级裁决器（镜像 stats_adjudication 结构）；峰值帧提取与 base64 载荷；留痕结构 `{start,end,state,peak_fg,peak_frame,model,calls,model_quote}`（无凭证——宪法 VIII）
- [X] T030 [US4] zone_pipeline 接入：`--adjudicate` 时裁决区间→事件 `interval_state` 统一重算→`train_crop` 同框帧截图→报告/台账写入裁决摘要；不可用时落 `unreviewed`（任务不失败）
- [X] T031 [US4] 真实网关回归（依赖网关可用）：原型三段视频跑三态全对（SC-008 初值集），结果与模型原话记入 `specs/014-zone-intrusion/validation.md`；fast 模型路由回归钉死（research R5）

**Checkpoint**: 列车风险分级可信且可审计；降级路径与确认路径都被测试覆盖。

---

## Phase 7: User Story 5 - 场景包 GT 回归与评测门 (Priority: P5)

**Goal**: GT v1 + eval 命令产出事件级召回/精确率与裁决正确率；参数变更必须附对比表（宪法 VI）。

**Independent Test**: 对 GT 片段跑 `panoptes eval zone-intrusion` 得量化指标；改阈值重跑可见退化标红。

### Tests for User Story 5 ⚠️

- [X] T032 [P] [US5] 评测单测 `tests/unit/eval/test_zone_eval.py`：版本守卫（非 `zone_intrusion_gt_v1` 拒绝）、±1s 区间对齐配对、分区域误报计数、裁决正确率计算（含 confirmed/rejected 混合）

### Implementation for User Story 5

- [X] T033 [US5] `src/panoptes/eval/zone_intrusion.py`：`load_gt`/`evaluate(ledger, gt)` → 指标结构（事件级 P/R、分区域误报、裁决正确率）
- [X] T034 [US5] CLI `src/panoptes/cli.py` 新增 `eval zone-intrusion` 子命令（`--run-dir --gt`；输出 JSON + 人读表，与 013 eval 同风格）
- [ ] T035 [US5] GT v1 标注（人工，依赖标注完成）：按 `gt/README.md` 口径标注首段铁路片段（区域多边形 + 人员进入区间 + 列车真值），落 `specs/014-zone-intrusion/gt/zone_intrusion_gt_v1.json`；跑通评测并记录基线
- [ ] T036 [US5] 对比表门记录：SC-001/SC-008 实测值写入 `specs/014-zone-intrusion/validation.md`（GT 未就绪前明确标注"待验证目标，不得宣称达成"）

**Checkpoint**: 参数可回归，指标可复现。

---

## Phase 8: Polish & Cross-Cutting Concerns

- [X] T037 [P] 能力声明：`src/panoptes/capabilities`（或既有注册点）登记 `zone_intrusion.monitoring.v1`（preconditions 双语：固定机位/≤30 分钟/需区域定义；列车判据标注初值——FR-016）
- [X] T038 [P] 双语完备抽查：枚举全部 `zone.*` 键验证 zh/en 双份（SC-005）；`web/` 页面新增文案同批双语
- [X] T039 审计与凭证抽查：ledger/run_log/报告/日志无凭证与明文密钥（宪法 VIII）；裁决留痕字段完整（SC-006）
- [X] T040 [P] 文档：`docs/architecture.md` 场景包清单与数据流补 014；`AGENTS.md` "当前真实状态"补 014 条目（**不夸大**：写明 GT 未标注前的边界、手持机位限制、远场最小可检高度）
- [X] T041 性能核对：记录 ≤5 分钟视频端到端耗时与实时倍数（SC-003 ≤4×）进 validation
- [ ] T042 quickstart 全流程走查：按 `specs/014-zone-intrusion/quickstart.md` 七步逐项验证并记录结果

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup（Phase 1）**：无依赖，立即可做
- **Foundational（Phase 2）**：依赖 Setup；**阻塞全部用户故事**（schema/i18n/信号模块）
- **US1（Phase 3）**：依赖 Foundational——是 US2/US3/US4 的地基（任务/报告/预设）
- **US2（Phase 4）**：依赖 US1 的 pipeline 与产物
- **US3（Phase 5）**：依赖 US1 的平台分发；与 US2 无依赖可并行
- **US4（Phase 6）**：依赖 US1 的 pipeline 事件与区间；T031 另依赖真实网关
- **US5（Phase 7）**：依赖 US1 的 ledger 结构；T035 依赖人工标注
- **Polish（Phase 8）**：依赖全部故事完成

### Parallel Opportunities

- Phase 2 内 T004/T005/T006 三路并行
- T007/T008（US1 测试）与 T009 之前的实现无文件冲突，可并行编写
- US2（T018–T021）与 US3（T022–T027）在 US1 完成后可两路并行
- T028（US4 测试）与 T029 实现可并行编写
- Polish 内 T037/T038/T040 并行

---

## Implementation Strategy

### MVP First（仅 US1）

1. Phase 1 + Phase 2 → 地基就绪
2. Phase 3（US1）→ **停下游**，按 quickstart §2–§3 独立验收（CLI + 平台 + 确定性）
3. 此时已可交付"划区域→事件巡检记录"的完整价值

### Incremental Delivery

- +US2 → 汇报/展示体验完整（视频证据）
- +US3 → 聊天入口闭环（宪法 IX）
- +US4 → 列车风险分级与审计（本包核心增量）
- +US5 → 回归门禁建立（宪法 VI）

### 风险与占位说明

- T031（真实网关回归）与 T035/T036（GT 标注）依赖外部输入，允许最后勾选；其余任务全部可本地闭环。
- 原型参数（`/tmp/zone_probe/zone_proto.py` 实测值）已在 data-model.md 固化为默认值；实现时**不得**未经 GT 对比擅自调整默认阈值（宪法 VI）。
