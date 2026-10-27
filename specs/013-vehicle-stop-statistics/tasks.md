---
description: "Task list for 013 交通流统计场景包（全视频逐车计数与停车统计）"
---

# Tasks: 013 交通流统计场景包（flow_stats）

**Input**: Design documents from `/specs/013-vehicle-stop-statistics/`

**Prerequisites**: plan.md（必读，含 Constitution Check 与模块落点）、spec.md（用户故事 P1–P5）

**Tests**: 包含测试任务——宪法质量门要求确定性纯函数必须有同输入同输出单测，平台/契约层沿用既有测试体系；测试先写、先失败。

**Organization**: 按用户故事分组（US1 台账报告 → US2 HUD 标注视频 → US3 聊天入口 → US4 大模型裁决 → US5 评测门），每个故事独立可测、可交付。

## Format: `[ID] [P?] [Story] Description`

- **[P]**: 可并行（不同文件、无未完成依赖）
- **[Story]**: 所属用户故事（US1–US5）；Setup/Foundational/Polish 阶段无故事标签
- 描述必须带确切文件路径

## Path Conventions

- 单仓多组件：引擎与平台 `src/panoptes/`，前端 `web/`，测试 `tests/`，GT 标签 `specs/013-vehicle-stop-statistics/gt/`

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: 分支与场景包骨架就位

- [X] T001 从 main 创建并切换分支 `013-vehicle-stop-statistics`
- [X] T002 创建场景包骨架 `src/panoptes/scenario/packs/flow_stats.py`（先注册最小 ScenarioPack 声明，能被 `src/panoptes/scenario/loader.py` 发现加载；`panoptes packs` 可列出 flow_stats）

**Checkpoint**: 包骨架可加载，后续阶段可开始。

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: 场景包 schema 扩展与双语地基——所有用户故事的前置

**⚠️ CRITICAL**: 本阶段完成前不得开始任何用户故事

- [X] T003 在 `src/panoptes/scenario/schema.py` 扩展 `ScenarioPack.analysis_mode` 枚举增加 `"statistics"`（校验分支同步更新），新增 `StatisticsSpec` 模型：`speed_ratio=0.10`、`min_stop_s=3.0`、`merge_gap_s=2.0`、`min_hits=2`、`min_dets=3`、`count_classes=["car","bus","truck","motorcycle","bicycle"]`、`rider_policy="merge_with_vehicle"`、`vocabulary`（zh/en 双语必填）
- [X] T004 [P] 完成 `src/panoptes/scenario/packs/flow_stats.py` 包定义：StatisticsSpec 全字段填实测默认值、双语词汇（计数/停车/台账/已知局限等报告与任务文案）、GT 引用指向 `specs/013-vehicle-stop-statistics/gt/flow_stats_gt_v1.json`
- [X] T005 [P] 在 `src/panoptes/i18n/strings.py` 增加统计域双语字符串：报告章节名（汇总/停车 TOP/全量台账/已知局限）、任务文案（统计中/口径声明）、HUD 面板标签（VEHICLES/ON SCREEN/NOW STOPPED/STOPPED≥3s/PERSONS 的 zh/en 两版）
- [X] T006 编写 `tests/unit/scenario/test_flow_stats_pack.py`：flow_stats 可加载、analysis_mode="statistics" 合法、StatisticsSpec 默认值与 spec 一致、vocabulary zh/en 双语字段齐全（先写先失败）

**Checkpoint**: 包、schema、双语地基就绪——US1 可开始。

---

## Phase 3: User Story 1 - 提交视频获得逐车台账报告 (Priority: P1) 🎯 MVP

**Goal**: 对租户内视频发起统计任务，产出双语逐车台账报告（每车截图 + 停车段），异步可取消、失败诚实。

**Independent Test**: 对已登记的 184s 道口片段发起统计任务 → 任务成功 → 报告（zh/en）含台账与逐车截图、产物可受权取回；不需要 HUD 与聊天入口。

### Tests for User Story 1

- [X] T007 [P] [US1] 编写 `tests/unit/perception/test_stats.py`（先失败）：合成轨迹点序列 → 停车段判定（速度阈值/碎段合并/最短时长边界 2.9s vs 3.0s）、确认门槛过滤、**确定性**（同输入两次构建逐字段一致，含轨迹编号）
- [X] T008 [P] [US1] 编写 `tests/unit/pipeline/test_stats_pipeline.py`（先失败）：合成小视频（2 辆静止车 + 1 辆移动车，用 OpenCV 画框生成）→ 端到端产出台账（计数=3、静止车各有 ≥3s 停车段、移动车无）、run_dir 含 `report.zh.md`/`report.en.md`/`frames/`/`run_log.json`/`player_package.json`
- [X] T009 [P] [US1] 编写 `tests/contract/test_flow_stats_api.py`（先失败）：注册登录 → 上传小视频 → POST 建统计任务 → 轮询至成功 → 产物清单含 report/frames → 另一用户访问同任务得 404（租户/用户隔离）

### Implementation for User Story 1

- [X] T010 [US1] 实现 `src/panoptes/perception/stats.py`：`build_ledger(track_points, spec) -> list[LedgerRow]` 纯函数（无 IO）——停车段判定、碎段合并、确认门槛、累计停车时长；输入输出数据类与 plan.md"核心数据形态"一致（依赖 T003、T007）
- [X] T011 [US1] 实现 `src/panoptes/pipeline/stats_pipeline.py` 编排：ffprobe 实测→按包采样率 grab/retrieve→`RoadUserDetector.detect_tiled` 切片检测→`MultiObjectTracker` 车辆/行人双跟踪→T010 台账→原始分辨率最佳帧/停车中点裁图→run_dir 写 `frames/`+`report.zh.md`+`report.en.md`+`report.md`（=请求语言版）+`run_log.json`（参数/耗时/口径声明）+最小诚实 `player_package.json`（events=[]、provenance 声明，形态与 `src/panoptes/platform/artifacts.py` 白名单契约一致）（依赖 T004/T005/T008/T010）
- [X] T012 [US1] 平台分发：`src/panoptes/platform/tasks.py` TaskRunner 增加 `mode="statistics"` 分支调用 stats_pipeline（复用异步队列/进度/取消/审计），`src/panoptes/pipeline/orchestrator.py` 增加 statistics 入口分支；任务行 mode 注释同步（依赖 T011）
- [X] T013 [US1] `src/panoptes/platform/app.py` `_task_payload` 对 statistics 任务复用 pkg 分支：`summary.has.*` 按 run_dir 实际文件如实置位、报告正文读取 `report.md`、报告语言列表（依赖 T012）
- [X] T014 [US1] 失败路径（FR-008）：检测权重缺失/解码失败时任务 `failed` 且 `error` 说明缺失物与补救（提示 `scripts/fetch_smallmodel.sh`）；空结果必须带配置有效性说明而非空台账（依赖 T011）
- [X] T015 [US1] 报告双语渲染：按 T005 字符串生成 汇总/停车 TOP20/全量台账（逐车截图画廊，整行 `![…](frames/…)` 语法）/已知局限 章节；报告数字全部来自台账，不出现模型生成数字（依赖 T011）
- [X] T016 [US1] 实测回归：对 184s 道口片段（用户下载目录，跑前登记为租户资产）执行端到端；结果与原型基线（371 轨迹/132 停车）对照，偏差逐项记录进 `specs/013-vehicle-stop-statistics/baseline.md`（依赖 T012–T015）

**Checkpoint**: US1 独立可用——上传→任务→双语台账报告+截图，失败与空结果路径诚实。

---

## Phase 4: User Story 2 - 看带统计 AR HUD 的标注视频 (Priority: P2)

**Goal**: 统计任务产出 HUD 标注视频（车辆框两态分色+计时、行人框、左下角统计面板），任务页默认播放并可切回原始视频。

**Independent Test**: 打开已完成的统计任务详情页 → 播放器默认播标注视频，HUD 数字与台账一致；切"原始视频"可对照。

### Tests for User Story 2

- [X] T017 [P] [US2] 编写 `tests/unit/pipeline/test_render_stats_video.py`（先失败）：给定台账+轨迹点，t=固定值帧的框位置=线性插值期望值；处于停车段的轨迹用红色+计时文案；HUD 面板数字（cum/on-screen/now-stopped）与台账确定性推导一致；遮挡缺口 >1.5s 不画框
- [X] T018 [P] [US2] 准备 HUD 字体资产：内置 OFL 许可 CJK 字体（如 Noto Sans SC 子集）入 `src/panoptes/assets/fonts/`，提供 PIL 文本绘制工具与许可证文件

### Implementation for User Story 2

- [X] T019 [US2] 实现 `src/panoptes/pipeline/render_stats_video.py`：将已验证原型（帧插值、绿=行驶/红=停车加粗+实时计时、橙=行人、左下角统计面板、进度条、诚实声明）固化为产品模块；面板文案经 `src/panoptes/i18n/strings.py` 按 lang 出 zh/en（zh 走 T018 字体）；输出 H.264 mp4（libx264，宽高偶数）（依赖 T017/T018）
- [X] T020 [US2] `src/panoptes/pipeline/stats_pipeline.py` 集成 HUD：台账完成后渲染 `video_annotated.mp4` 入 run_dir，经 `src/panoptes/platform/artifacts.py` 既有白名单/同步体系入清单（依赖 T019）
- [X] T021 [US2] 前端验收补齐：`web/app/views/analysis.js` 播放源切换已落地——补 `web/app/i18n.js` 相关键检查与手动验收记录（默认标注版、切换、HUD 与台账一致抽查）到 `specs/013-vehicle-stop-statistics/quickstart.md`（依赖 T020）
- [X] T022 [US2] HUD/台账一致性断言入 T017 测试：抽 3 个时刻（t=10/45/155s）由台账推导 HUD 期望值，与渲染前中间态比对（依赖 T019）

**Checkpoint**: US1+US2 独立可用——报告 + 标注视频 + 播放切换。

---

## Phase 5: User Story 3 - 在对话里直接要统计结果 (Priority: P3)

**Goal**: 聊天里"数车/停车"类请求路由到 flow_stats Recipe，展示口径与成本预期，确认后执行并回链台账。

**Independent Test**: 聊天页对已登记视频发"有多少辆车、每辆停了多久" → 出现 flow_stats 执行计划 → 确认 → 完成后回答引用台账数字并附报告/HUD 链接。

### Tests for User Story 3

- [X] T023 [P] [US3] 编写 `tests/unit/agent/test_flow_stats_recipe.py`（先失败）：统计类意图命中 flow_stats（中英表述各若干）；计划含口径声明与成本预期；**宪法 IX 断言**——不出现"抽样估计"替代、不静默升档、更浅回答如实标注；网关不可用时不阻断计划展示

### Implementation for User Story 3

- [X] T024 [US3] 在 `src/panoptes/agent/recipes.py` builtin 注册 flow_stats Recipe：步骤=建统计任务→等待→汇总回答；计划文案来自包 vocabulary（口径+非抽样声明+预计耗时）（依赖 T004）
- [X] T025 [US3] 在 `src/panoptes/agent/planning.py` 增加统计类意图路由：中英关键词/意图分类（计数、停车、台账、"how many vehicles"/"stopped"）→ flow_stats；不命中既有事件意图（依赖 T024、T023）
- [X] T026 [US3] 完成回链：任务成功后聊天回答引用台账汇总（总数/分车型/停车辆数，带 Citation 指向 report.md 与 video_annotated.mp4），语言跟随用户；结果页与 011 Agent 轨迹打通（RunRecord 关联 task_id，沿用 011 既有机制）（依赖 T025）

**Checkpoint**: 聊天入口可用——US1–US3 全部独立成立。

---

## Phase 6: User Story 4 - 大模型裁决修正计数并留痕 (Priority: P4)

**Goal**: 可疑轨迹对经 VLM 有界裁决（merge/split+理由）落台账留痕；抽样质检入报告；降级如实标注。

**Independent Test**: 含已知"同车两轨"的片段 → 裁决后台账合并并记录理由与引擎；关网关重跑 → 台账照常、标注"未经复核"。

### Tests for User Story 4

- [X] T027 [P] [US4] 编写 `tests/unit/agent/test_stats_adjudication.py`（先失败）：可疑对挑选器（同类别/时空连续/断档 ≤ 阈值）命中合成案例；裁决结果解析（merge/split+理由）落台账且原轨迹可回溯；网关异常 → 台账不变、标注"未经复核"

### Implementation for User Story 4

- [X] T028 [US4] 实现 `src/panoptes/perception/stats.py` 可疑对挑选器：`suspect_pairs(ledger, track_points, spec)`（纯函数，阈值入包参数）（依赖 T010）
- [X] T029 [US4] 实现裁决执行器 `src/panoptes/agent/stats_adjudication.py`：为每对可疑轨迹取前后帧证据（复用 stats_pipeline 裁图），经 `src/panoptes/llm/` 既有封装做结构化调用（merge/split+理由，解析失败重试一次再降级），修正写台账 `reviewed_by`/`review_note` 并保留原始轨迹；调用次数有界并计入 run_log（依赖 T027/T028）
- [X] T030 [US4] 抽样质检：随机抽 N 条（默认 20，包参数）轨迹做"一帧一车"VLM 抽检，通过率写入报告与已知局限；网关不可用跳过并如实标注（依赖 T029）
- [X] T031 [US4] 报告集成：裁决/抽检状态进 report 模板（`reviewed_by` 汇总行 + 局限声明），禁止把"未经复核"表述为"已复核"（依赖 T030）

**Checkpoint**: US1–US4 成立；计数修正可审计。

---

## Phase 7: User Story 5 - 场景包 GT 回归与评测门 (Priority: P5)

**Goal**: flow_stats 携带 GT v1，评测命令输出三指标，参数变更必须附对比表。

**Independent Test**: 对 GT 片段跑 `panoptes eval flow-stats` 得基线表；改坏阈值重跑指标退化。

### Tests for User Story 5

- [X] T032 [P] [US5] 编写 `tests/unit/eval/test_flow_stats_eval.py`（先失败）：合成台账 vs 合成 GT → 分车型计数误差、停车段 F1（±1s 对齐）、截图可归属率的计算正确（边界：多检/漏检/碎段对齐）

### Implementation for User Story 5

- [ ] T033 [US5] 制作 `specs/013-vehicle-stop-statistics/gt/flow_stats_gt_v1.json`：184s 道口片段人工标注（分车型车辆数 + 每车停车段）——**需使用方确认口径与数字**；修订史按宪法评测契约留痕（依赖：用户提供/确认）
- [X] T034 [US5] 实现 `src/panoptes/eval/flow_stats.py`：GT 加载与校验（sha256 对应视频）、三指标计算、新旧对比表输出（依赖 T032）
- [X] T035 [US5] `src/panoptes/cli.py` 增加 `eval flow-stats` 子命令（对指定任务产物或重跑管线出指标表）（依赖 T034）
- [X] T036 [US5] 基线入库：跑 GT 评测写 `specs/013-vehicle-stop-statistics/baseline.md`（SC-001/002/003 实测值）；在 `.github/PULL_REQUEST_TEMPLATE.md` 增补"涉及统计参数/检测器/跟踪变更须附 flow-stats 对比表"勾选项（依赖 T034/T035）

**Checkpoint**: 全部用户故事完成；评测门生效。

---

## Phase 8: Polish & Cross-Cutting Concerns

**Purpose**: 跨故事收尾与质量门

- [X] T037 [P] 更新 `docs/architecture.md` 与 `AGENTS.md`：flow_stats 能力、边界（不做事件定性/超长视频不支持）、与 001/008 的并列关系、离线原型已废弃说明
- [X] T038 [P] 双语审计：`panoptes audit` 通过（统计域新增字符串无缺翻）
- [X] T039 编写 `specs/013-vehicle-stop-statistics/quickstart.md` 并按其走查：发起统计任务→报告→HUD→聊天→评测全链路
- [X] T040 质量门全量：`ruff check src tests`、`pytest tests/unit -q`、`pytest tests/integration tests/contract -q`、密钥扫描；SC-005 确定性验证（同参数重跑两次 diff 为空）
- [X] T041 清理：/tmp 原型脚本要点固化进 `scripts/`（如保留为调试工具需注明"非产品链路"），产品路径不再依赖任何手工导入

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup（Phase 1）**：无依赖，立即开始
- **Foundational（Phase 2）**：依赖 Setup；**阻塞所有用户故事**
- **US1（Phase 3）**：依赖 Foundational
- **US2（Phase 4）**：依赖 US1 的台账与产物结构（T010/T011）
- **US3（Phase 5）**：依赖 US1（有台账可回链）；T024 依赖 T004
- **US4（Phase 6）**：依赖 US1（台账结构）；与 US2/US3 无耦合，可并行
- **US5（Phase 7）**：T033 需用户确认 GT；其余依赖 Foundational；可与 US2–US4 并行开发
- **Polish（Phase 8）**：依赖全部目标故事完成

### Within Each User Story

- 测试先写先失败 → 纯函数/模型 → 编排/服务 → 平台与前端集成 → 实测回归

### Parallel Opportunities

- Phase 2 内 T004/T005 可并行
- US2 的 HUD 渲染（T017–T019）与 US3/US4 可与 US1 收尾并行（不同文件）
- US5 的指标实现（T032/T034）不依赖真实 GT，可先行；T033 等 GT 确认

---

## Implementation Strategy

### MVP First (US1 only)

1. Phase 1–2 → 地基
2. Phase 3（US1）→ **STOP**：用道口片段独立验证台账报告（对照 T016 基线）
3. 可演示/可交付（报告画廊已可展示）

### Incremental Delivery

- +US2 → 有"看得见"的标注视频；+US3 → 对话直达；+US4 → 计数修正可审计；+US5 → 调参有门

### Single Developer

按 P1→P5 顺序执行即可；[P] 任务在同阶段内随手并行。

---

## Notes

- 所有阈值/口径默认值以 plan.md 为准（实测原型），不得实现时另拍
- 产物名严格使用现有白名单契约（`report.*.md`、`frames/`、`video_annotated.mp4`、`run_log.json`、`player_package.json`）
- 台账数字生成路径永不经过大模型（宪法 III 论证 + FR-013）
- 每完成一个故事跑一次该故事的 Checkpoint 验证并提交（附"做了什么+为什么"）
