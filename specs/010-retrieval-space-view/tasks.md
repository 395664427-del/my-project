# Tasks: 检索空间视图

**Input**: Design documents from `/specs/010-retrieval-space-view/`

**Prerequisites**: plan.md（技术栈与结构）、spec.md（US1–US5）、research.md（12 项决策）、data-model.md（实体与不变量）、contracts/space-api.md

**Tests**: spec 的 SC-002/SC-005/SC-009 要求可机械判定，因此本特性包含单元与契约测试；测试任务与实现任务同阶段。

**Organization**: 按用户故事分组，每个故事可独立验收。本文件记录的是**已完成实现的任务分解**：
全部任务已落地并有 `validation-2026-10-23-space.md` 的实测证据。

## Format: `[ID] [P?] [Story] Description`

- **[P]**: 可并行（不同文件、无未完成依赖）
- **[Story]**: US1–US5，对应 spec.md 的用户故事
- 每条任务给出确切文件路径

## Path Conventions

单仓双面：后端 `src/panoptes/`、前端 `web/`、脚本 `scripts/`、测试 `tests/`。

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: 规格与存储地基

- [x] T001 写 spec / plan / research / data-model / contracts / quickstart / 质量检查单 in `specs/010-retrieval-space-view/`
- [x] T002 新增 V5 迁移 `space_projections`（唯一键 `tenant_id + user_id + profile_id`）in `src/panoptes/platform/migrations.py`
- [x] T003 [P] 建离线构建脚本 CLI（`--all` / `--tenant --user` / `--profile` / `--dry-run` / `--max-points` / `--seed`）in `scripts/build_space_projection.py`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: 投影数据面与打分；任何用户故事都依赖它

**⚠️ CRITICAL**: 本阶段不完成，US1–US5 都无法验收

- [x] T004 实现 `project()`（PCA 64 → t-SNE 2，`pca64_tsne2_v1`；缺 sklearn 退化 `pca2_v1`）与 `cluster_labels()` in `src/panoptes/retrieval/space.py`
- [x] T005 实现 `build()`：取 active 记录与该 profile 向量、确定性步长抽样（`source_count >= point_count`）、坐标保留 4 位小数 in `src/panoptes/retrieval/space.py`
- [x] T006 实现 `save()` / `load()`：同一事务先删后插，`id = proj_<tenant 尾 6>_<profile 前 8>_<generation 尾 8>` in `src/panoptes/retrieval/space.py`
- [x] T007 实现 `view()` 状态机（`ok` / `missing` / `stale`）与响应打包（`points` 七元组、`titles`/`videos` 字典池化） in `src/panoptes/retrieval/space.py`
- [x] T008 实现 `attach_vectors()` / `score()` / `anchor`（前 30 名加权质心，权重 `(cos−0.35)³`）/ `stats`（`max/p90/margin`） in `src/panoptes/retrieval/space.py`
- [x] T009 [P] 暴露与检索同源的查询编码入口 `query_vectors()` in `src/panoptes/retrieval/search.py`
- [x] T010 实现门面 `space_view()` / `space_query()`（结果原样返回，追加 `space` 块；无向量时 `degraded=true`） in `src/panoptes/retrieval/service.py`

**Checkpoint**: 数据面可独立验证——`GET /api/index/space` 能返回点云或明确的缺失/过期状态。

---

## Phase 3: User Story 1 - 全景看索引 (Priority: P1) 🎯 MVP

**Goal**: 打开即见全库点云、模态着色、簇标签与悬浮读数

**Independent Test**: 不输入查询打开空间视图，一屏内看清模态分布与场景簇，悬浮任意点能读到视频名与时刻。

### Implementation for User Story 1

- [x] T011 [US1] 新增 `GET /api/index/space`（鉴权、只读、不触发回填） in `src/panoptes/platform/app.py`
- [x] T012 [P] [US1] 建页面壳与模块挂载 in `web/space.html`
- [x] T013 [US1] 实现 canvas 点云渲染、缩放/拖拽/双击复位、悬浮读数 in `web/app/views/space.js`
- [x] T014 [P] [US1] 图例与各模态真实计数 in `web/app/views/space.js`
- [x] T015 [P] [US1] 空态与"非 api 模式"降级文案（不显示空白画布） in `web/app/views/space.js`
- [x] T016 [P] [US1] 单测：投影点数与记录数一致、坐标可复现、`view` 打包结构 in `tests/unit/retrieval/test_space.py`

**Checkpoint**: US1 可独立演示——点云出得来、看得懂、点得动。

---

## Phase 4: User Story 2 - 查询点亮 (Priority: P1)

**Goal**: 选一条查询，相近片段按真实余弦点亮，标注与检索列表一致，点击可回溯

**Independent Test**: 查询「红色毛衣女人」，有一团相邻片段整体点亮；空间标注前 N 名与列表前 N 名同源；点击标注跳到该视频时刻。

### Tests for User Story 2

- [x] T017 [P] [US2] 契约测试：未登录 401、正文带 `tenant_id` → 400、缺投影返回状态而非空 `hits` in `tests/contract/test_space_v1.py`
- [x] T018 [P] [US2] 单测：打分按余弦降序、`anchor` 落在点云范围内、无向量时 `scores` 为空 in `tests/unit/retrieval/test_space.py`

### Implementation for User Story 2

- [x] T019 [US2] 新增 `POST /api/search/space`（复用 `SearchRequest` 校验，拒绝正文身份） in `src/panoptes/platform/app.py`
- [x] T020 [US2] 标注直接取 `hits[].record_id`，不使用另行排序的 top-N in `web/app/views/space.js`
- [x] T021 [US2] 查询输入、回车执行、读数为 `max/p90/margin` 与命中数 in `web/app/views/space.js`
- [x] T022 [US2] 点击标注跳 `library.html?id=&t=` in `web/app/views/space.js`
- [x] T023 [P] [US2] 前端 API 封装 `getIndexSpace()` / `searchSpace()` in `web/app/api.js`

**Checkpoint**: US2 可独立演示——点亮与列表一致，点击可回溯。

---

## Phase 5: User Story 3 - 缺口看得见 (Priority: P2)

**Goal**: 库内没有的内容几乎不亮，读数如实给出原始分数与分布差距

**Independent Test**: 用「深海潜水艇」这类无对应内容的查询，确认没有形成成片高亮，且读数含 `max/p90/margin`。

### Implementation for User Story 3

- [x] T024 [US3] 亮度归一 `(cos−p90)/max(0.06, max−p90)` 再取 `^1.6`，分离度弱时整体变暗 in `web/app/views/space.js`
- [x] T025 [US3] 读数展示原始余弦与余量，不使用"命中/未命中"二元结论 in `web/app/views/space.js`
- [x] T026 [US3] `degraded=true` 时不点亮，说明当前 profile 无向量 in `web/app/views/space.js`
- [x] T027 [US3] 真实登录会话下的浏览器端到端验证（Playwright + 会话 Cookie，断言 5,157 点与点亮读数）in `web/tools/smoke_space_live.py`

**Checkpoint**: US3 可独立演示——"该不亮的时候不亮"。

---

## Phase 6: User Story 4 - 多模态同处一图 (Priority: P2)

**Goal**: 帧/关键帧/事件/报告同图可辨，语音未加载时如实显示 0

**Independent Test**: 图例五类计数准确（含语音 0 与原因），至少两类点在空间上可区分。

### Implementation for User Story 4

- [x] T028 [US4] `content_type` 编码（0 帧 / 1 关键帧 / 2 事件 / 3 段落 / 4 语音）与传输七元组 in `src/panoptes/retrieval/space.py`
- [x] T029 [P] [US4] 模态配色与图例计数（含"语音 0 · 音频塔未加载"行） in `web/app/views/space.js`
- [x] T030 [P] [US4] 双语标题按界面语言取段 `pick()`，簇标签同规则 in `web/app/views/space.js`

**Checkpoint**: US4 可独立演示——同一张图里能数清各模态。

---

## Phase 7: User Story 5 - 代际与快照 (Priority: P3)

**Goal**: 索引/编码器换代后旧图不可见，明确给出重建动作

**Independent Test**: 人为把投影代际改旧，确认界面显示"投影已过期"与重建命令，且不渲染旧点云。

### Implementation for User Story 5

- [x] T031 [US5] `stale` 判定（`generation_id` 不一致）不返回 `points`，附 `remediation` in `src/panoptes/retrieval/space.py`
- [x] T032 [US5] 页脚展示编码器标识、代际、生成时间与抽样声明 in `web/app/views/space.js`
- [x] T033 [P] [US5] 单测：换代后 `view` 返回 `stale` 且不含坐标 in `tests/unit/retrieval/test_space.py`

**Checkpoint**: US5 可独立演示——过期就是过期，不画旧图。

---

## Phase 8: Polish & Cross-Cutting Concerns

**Purpose**: 门禁、文档与尚未覆盖的验证

- [x] T034 [P] 守卫测试：检索链路不引用空间模块（FR-011） in `tests/unit/retrieval/test_space.py`
- [x] T035 [P] `web/tools/smoke.py` 纳入 `space.html`，断言渲染与双语无缺翻 in `web/tools/smoke.py`
- [x] T036 [P] 更新 `AGENTS.md`（真实边界）与 `specs/README.md`（010 状态、004 陈旧状态） in `AGENTS.md`
- [x] T037 [P] 写验证记录（构建耗时、点数、接口读数、已知边界） in `specs/010-retrieval-space-view/validation-2026-10-23-space.md`
- [x] T038 [P] `ruff check src tests scripts` + 全量 `pytest tests/unit tests/contract tests/integration`
- [x] T039 大库抽样路径验证（120 条验分支；20,100 条由 `PANOPTES_SLOW_TESTS=1` 控制，确认 `sampled=true`、点数与步长一致）in `tests/integration/test_space_scale.py`
- [x] T040 视频查询点亮的时延实测与优化：透传 `query_vectors` + 矩阵乘打分，17.65 s → 9.18 s in `src/panoptes/retrieval/{service,space,search}.py`

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: 无依赖
- **Foundational (Phase 2)**: 依赖 Setup；**阻塞所有用户故事**
- **US1 (Phase 3)**: 依赖 Foundational；是其余故事的可视化载体
- **US2 (Phase 4)**: 依赖 US1（需要底图）；点亮与列表一致性是它自己的验收点
- **US3 / US4 (Phase 5–6)**: 依赖 US2 的 `space` 块；两者互不依赖，可并行
- **US5 (Phase 7)**: 只依赖 Foundational（状态机在服务端），可与 US2–US4 并行
- **Polish (Phase 8)**: 依赖所需故事完成

### User Story Dependencies

- **US1 (P1)**: 独立可交付的 MVP
- **US2 (P1)**: 需要 US1 的底图；点亮逻辑与列表一致性可单独验收
- **US3 (P2)**: 需要 US2 的读数字段
- **US4 (P2)**: 基本独立（图例与配色在 US1 的渲染层内）
- **US5 (P3)**: 独立于 US2–US4

### Parallel Opportunities

- T003 与 T004/T005 可并行（脚本骨架 vs 纯函数）
- T009 与 T010 可与 T011/T012 并行（后端契约与前端壳互不阻塞）
- T017/T018 测试可并行编写
- T019 与 T022 可并行（后端路由 vs 前端跳转）
- T029/T030 可并行（配色与文案）
- T034–T038 全部可并行（不同文件）

---

## Parallel Example: User Story 2

```bash
# 测试先行，两条互不依赖
Task: "契约测试 401 / tenant_in_body / 缺投影状态 in tests/contract/test_space_v1.py"
Task: "单测 打分排序与落位 in tests/unit/retrieval/test_space.py"

# 前后端并行
Task: "POST /api/search/space in src/panoptes/platform/app.py"
Task: "标注取 hits[].record_id in web/app/views/space.js"
```

---

## Implementation Strategy

### 交付顺序（已执行）

1. Setup + Foundational → 数据面可验证
2. **US1** → 点云出图（MVP，可演示"看清库里有什么"）
3. **US2** → 点亮与列表一致（本特性的核心诉求）
4. **US3** → 缺口可见（诚实降级在可视化上的落点）
5. **US4 / US5** → 模态同图与代际失效
6. Polish → 门禁、文档、验证记录

### 当前状态

全部 40 条已完成。最后三项验证任务（T027 / T039 / T040）的证据见
[validation-2026-10-23-space.md](validation-2026-10-23-space.md) §8，其中 T040 顺带暴露并修掉
两项实现缺陷：查询向量重复编码（视频查询 17.65 s → 9.18 s）与逐条 Python 余弦打分。

## Notes

- 每条任务都指向确切文件；跨文件重复出现的任务已拆到各自故事，避免同文件并发改动。
- 投影坐标不得进入评分路径（T034 为门禁）；任何新增排序逻辑都要先过这条测试。
- 剩余三项待办不影响规格验收（SC-001–SC-008 已有证据），但会影响"能否宣称全规模可用"。
