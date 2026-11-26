---
description: "Task list for 004 跨模态检索子系统"
---

# Tasks: 跨模态检索子系统（Cross-Modal Retrieval）

**Input**: Design documents from `/specs/004-retrieval/`
**Prerequisites**: plan.md（v2，S1–S16 已应用）、spec.md、research.md、data-model.md、contracts/
**Tests**: 本仓库要求回归覆盖（AGENTS.md），因此每个用户故事都包含测试任务；先写失败测试，再实现。

**Organization**: 按用户故事分阶段，保证每个故事可独立实现与验证。P0/P1 先交付 US1（文搜）+ US2（产物自动入库），其余按优先级增量。

## Format: `[ID] [P?] [Story] Description`

- **[P]**: 可并行（不同文件、无未完成依赖）
- **[Story]**: 所属用户故事（US1…US7）
- 描述包含确切文件路径；涉及数据约束时引用 spec/data-model 的字段名。

## Path Conventions

单项目：`src/panoptes/retrieval/`、`src/panoptes/platform/`、`tests/`、`web/`。

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: 建立检索包边界与配置入口，不写业务逻辑。

- [x] T001 创建 `src/panoptes/retrieval/__init__.py`，声明 `models/text/embeddings/repo/indexer/search/capabilities/service` 模块边界（不得把 SQL 放到包外）。
- [x] T002 [P] 在 `pyproject.toml` 增加可选依赖组 `retrieval = ["onnxruntime>=1.18", "tokenizers>=0.20", "jieba>=0.42"]`；P1 不安装、不导入。
- [x] T003 [P] 在 `src/panoptes/platform/config.py` 增加检索配置：`retrieval_enabled`、`retrieval_top_k_max=100`、`retrieval_strong_threshold`、`retrieval_weak_threshold`、`retrieval_freshness_s=60`、`retrieval_embedder=stub|onnx`（默认 stub）。
- [x] T004 [P] 创建 `tests/unit/retrieval/__init__.py` 与 `tests/integration/test_retrieval_api.py` 的空壳，登记到 pytest 收集范围。

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: 索引表、模型、embedder、文本处理、能力声明与 API 骨架。**阻塞所有用户故事**。

- [x] T005 在 `src/panoptes/platform/migrations.py` 增加 V4 迁移：`embedding_profiles`、`index_generations`、`index_records`、`index_vectors`、`index_outbox`、`search_audit`；SQLite/PostgreSQL 双 DDL，幂等，版本记录 `retrieval-v4`。
- [x] T006 在 `src/panoptes/retrieval/models.py` 定义 Pydantic 模型：`SearchRequest`、`SearchFilters`、`SearchHit`、`SearchResponse`、`CapabilitiesResponse`、`IndexStatus`；字段与 `contracts/search-response.schema.json` 对齐；`tenant_id/user_id` 不出现在请求正文。
- [x] T007 [P] 在 `src/panoptes/retrieval/text.py` 实现 `normalize_text`、`tokenize`（CJK 单字+双字、拉丁词/数字）、`snippet`、`highlight_terms`；固定分词版本，查询/索引用同一函数。
- [x] T008 [P] 在 `src/panoptes/retrieval/embeddings.py` 实现 `Embedder` Protocol、`StubEmbedder`（确定性字符 n-gram 哈希，768 维，L2 归一化）、`profile_fingerprint()`；显式标注 `semantic=False`，不得冒充 EmbeddingGemma。
- [x] T009 在 `src/panoptes/retrieval/repo.py` 实现租户隔离 CRUD：`create_generation`、`upsert_record`、`upsert_vector`、`enqueue_outbox`、`claim_outbox`、`finish_outbox`、`list_records`、`tombstone_task`、`write_search_audit`、`index_counts`；所有内容查询带 `tenant_id + user_id`。
- [x] T010 在 `src/panoptes/retrieval/capabilities.py` 实现能力矩阵：`omni`（stub → `degraded`，reason `stub_embedder_not_semantic`）、`lexical`（`ok`）、`attribute`（`ok`）；图片/视频/音频在模型未接入时 `unavailable`；返回 limits/freshness。
- [x] T011 在 `src/panoptes/retrieval/service.py` 实现门面：`search()`、`capabilities()`、`index_status()`、`backfill()`；API 与 worker 只依赖该门面。
- [x] T012 在 `src/panoptes/platform/app.py` 注册 `/api/search`（POST）、`/api/search/capabilities`（GET）、`/api/index/status`（GET）；复用 `principal_of/_lang/lang_response/ApiError`，统一错误形状；`/api/v1/*` 由既有中间件自动别名。
- [x] T013 [P] 在 `tests/unit/retrieval/test_text.py` 覆盖中英分词、大小写、全角/半角、空查询、超长查询（>512 字符截断并声明）。
- [x] T014 [P] 在 `tests/unit/retrieval/test_embeddings.py` 覆盖 stub 确定性、维度 768、L2 归一化、同文本同向量、不同文本不同向量、`semantic=False`。
- [x] T015 [P] 在 `tests/contract/test_search_contract.py` 用 `contracts/search-response.schema.json` 校验 200/400/422 响应形状。
- [x] T016 在 `tests/integration/test_retrieval_api.py` 建立 fixture：临时 SQLite + bootstrap 管理员 + 两个租户/用户 + 一个已完成任务产物（复制 `runs/demo_zh_debris` 或最小 player_package）。

**Checkpoint**: 迁移可跑、`/api/search/capabilities` 可得、契约测试通过；未实现任何召回前，搜索返回 `503 search_unavailable` 而不是空列表。

---

## Phase 3: User Story 1 - 以文搜视频与统一索引 (Priority: P1) 🎯 MVP

**Goal**: 事件/报告文本真实入库，文本查询返回可回溯命中（时刻、来源、分数口径、证据动作）。P1 先交付词法通道；omni 真实语义通道由 T025 的模型适配任务保持显式降级。

**Independent Test**: 用已完成的 jilin/motorcycle 任务产物（或 fixture）以「白色面包车」「碰撞」「倒车」等词检索，命中对应事件/报告块；换租户查询同一关键词返回空；命中可跳回 `analysis.html?id=...&event=...`。

### Tests for User Story 1

- [x] T017 [P] [US1] 契约测试：`POST /api/search` 文本查询返回 `hits[].score_kind/score_scope/band/basis/actions/freshness`，未命中返回 `no_hit_reason` 与 `suggestions`，`task_ids` 越权返回 404 且不泄露存在性。
- [x] T018 [P] [US1] 单元测试：`src/panoptes/retrieval/search.py` 的词法评分、字段权重（标题/摘要/正文）、短语加分、过滤条件、分档阈值、稳定排序。
- [x] T019 [P] [US1] 集成测试：完成任务的 `player_package.json` + `report.zh.md`/`report.en.md` 入库后，中英文关键词均可命中；命中条目可回溯 `task_id/event_id`。

### Implementation for User Story 1

- [x] T020 [US1] 在 `src/panoptes/retrieval/indexer.py` 实现 `records_from_package()`：事件（name/entities/rationale/model_quotes/guidance）与报告块（按 Markdown 标题切分）生成 `index_records` + 文本向量；`content_type=event|report_chunk`，`source_type=analysis`。
- [x] T021 [US1] 在 `src/panoptes/retrieval/indexer.py` 实现 `index_task()`：读取 `player_package.json`、`report.{zh,en}.md`/`report.md`，幂等写入；记录 `expected_events`/`expected_report_chunks` 计数。
- [x] T022 [US1] 在 `src/panoptes/retrieval/search.py` 实现词法召回与评分：查询词命中标题 ×3、实体/摘要 ×2、正文 ×1；短语命中加成；返回 `basis=["lexical"]`、`score_kind="lexical_v1"`、`score_scope="within_query"`。
- [x] T023 [US1] 在 `src/panoptes/retrieval/search.py` 实现过滤：`task_ids`/`video_ids`/`scenario_packs`/`content_types`/`source_types`/`time_range`；越权任务 404；时间按 `t_start/t_end` 交集。
- [x] T024 [US1] 在 `src/panoptes/retrieval/search.py` 实现分档与空态：`strong>=0.62`、`weak>=0.30`、其余 `below_threshold` 不返回；空结果给 `no_hit_reason`（`no_match`/`all_below_threshold`/`filters_excluded_all`）与中英 `suggestions`。
- [x] T025 [US1] 在 `src/panoptes/retrieval/embeddings.py` 增加 ONNX 后端接口占位（`EmbeddingGemmaOnnx`），未配置权重时抛 `EmbedderUnavailable`；capabilities 必须如实降级，不下载权重。
- [x] T026 [US1] 在 `src/panoptes/retrieval/search.py` 实现 `actions`：`seek`（video_id + t）与 `create_task`（video_id + t_start/t_end）；不直接建任务。
- [x] T027 [US1] 在 `src/panoptes/retrieval/repo.py` 实现 `write_search_audit()`：query_id、租户/用户、模态、过滤摘要、命中数、耗时、降级原因；不得记录查询原文中的凭证或个人敏感信息。
- [x] T028 [US1] 在 `src/panoptes/platform/app.py` 对接 `service.search()`，校验 `top_k<=100`、`query<=512`、正文出现 `tenant_id/user_id` → 400 `tenant_in_body`。
- [x] T029 [US1] 在 `web/app/api.js` 增加 `searchText()`、`searchCapabilities()`、`indexStatus()`，沿用现有 `request()`/`Store` 约定。
- [x] T030 [US1] 重写 `web/app/views/search.js`：删除客户端 `toLowerCase().includes()` 过滤，改为调用 `/api/search`；渲染 `score_kind`（明确「关键词检索，非语义相似度」）、`band`、`freshness`、`degraded`；保留时间轴/地图空态与中英文案。
- [x] T031 [US1] 在 `web/app/views/search.js` 实现查询参数/分页/范围保持：`q`、`mode`、`task`、`cursor` 写入 URL；返回页面恢复条件（005 FR-008）。
- [x] T032 [US1] 在 `tests/integration/test_retrieval_api.py` 增加跨租户隔离测试：A 租户检索不到 B 的事件/报告；指定 B 的 `task_id` 返回 404 而非空列表。

**Checkpoint**: 文搜可用（词法）；能力接口明确 `omni=degraded (stub_embedder_not_semantic)`；图片/视频模式不可用且 UI 如实说明。

---

## Phase 4: User Story 2 - 分析沉淀即索引 (Priority: P1)

**Goal**: 任务完成自动入索引，零人工操作；失败/待处理可见；删除即失效。

**Independent Test**: 提交并完成一个任务后不执行任何索引操作，直接检索事件描述即可命中；`/api/index/status` 的 expected/indexed/pending 与产物计数一致。

### Tests for User Story 2

- [x] T033 [P] [US2] 单元测试：outbox 状态机 `pending→running→done/failed`、重试次数、幂等（同一 task 重复入队不产生重复记录）。
- [x] T034 [P] [US2] 集成测试：任务完成钩子写入 outbox，后台处理后有记录；索引失败时任务仍成功，但 `/api/index/status` 暴露 `failed/last_error`。
- [x] T035 [P] [US2] 集成测试：无事件的报告仍可被检索（报告块），不得伪造事件条目。

### Implementation for User Story 2

- [x] T036 [US2] 在 `src/panoptes/retrieval/indexer.py` 实现 `enqueue_task()`：在任务终态事务后写入 outbox（只写 outbox，不同步等 embedding）。
- [x] T037 [US2] 在 `src/panoptes/retrieval/indexer.py` 实现 `process_outbox()`：claim 租约、索引、写记录/向量、更新计数、失败重试（1 次）并保留 `last_error`。
- [x] T038 [US2] 在 `src/panoptes/platform/tasks.py` 的任务成功收口处调用 `indexer.enqueue_task()`（best-effort，异常不得改变任务终态）。
- [x] T039 [US2] 在 `src/panoptes/retrieval/indexer.py` 实现 `backfill_missing()`：检索/能力查询前扫描本租户已完成任务，补齐未入索引的产物；限制批量与超时，失败只记录不阻塞查询。
- [x] T040 [US2] 在 `src/panoptes/retrieval/repo.py` 实现删除失效：任务软删/视频软删时 `tombstone_task()`，检索过滤 `status='active'`；缩略图引用随条目失效。
- [x] T041 [US2] 在 `src/panoptes/platform/repo.py` 的 `soft_delete_task`/`soft_delete_video` 路径调用 `tombstone_task()`；`purge_task_content` 同时清理索引记录与 outbox。
- [x] T042 [US2] 在 `src/panoptes/platform/app.py` 的 `/api/index/status` 返回 expected/indexed/pending/failed/complete/freshness；任务内检索参数 `task_ids` 生效。
- [x] T043 [US2] 在 `web/app/views/search.js` 显示索引新鲜度/待处理数；`degraded=true` 时给出可见原因，不把 pending 当无命中。

**Checkpoint**: 新任务自动可检索；历史任务在首次搜索时回填；删除任务后检索不到。

---

## Phase 5: User Story 3 - 以图搜视频与「再精确一点」 (Priority: P2)

**Goal**: 图片上传、视觉相似召回、属性 chips 过滤。**依赖真实视觉编码器。**

> **Implemented（2026-10-23，lean P2）**：本轮用 SigLIP 2 base 224（int8 ONNX）接入图片/视频帧编码，**不是** EmbeddingGemma 2。
> 查询图片以 base64 在内存中编码（T045 的 24h 资产库未做），结果返回视频级 `groups` + 片段级 `clip`；属性硬过滤复用 P1 的 `attributes` 过滤，chips UI 未做。

- [x] T044 [P] [US3] 图片/视频查询的确定性单元测试：`tests/unit/retrieval/test_visual.py` 覆盖图搜视频、片段聚合、视频查询分层、RRF。
- [ ] T045 [US3] 查询图片上传资产库（TTL 24h、对象存储引用）。本轮刻意不落库：`image_base64` 只在请求内编码，减少图片留存面；若要做 24h 资产库需另起隐私评审。
- [x] T046 [US3] 在 `src/panoptes/retrieval/embeddings.py` 接入 `Siglip2OnnxEmbedder`（文本/图像双塔，768 维，int8）；未配置权重时 `EmbedderUnavailable`，不静默回退 stub。
- [x] T047 [US3] 在 `src/panoptes/retrieval/indexer.py` 实现证据帧（任务）与抽样帧（库视频）入库；独立图片 `content_type=image` 尚未索引。
- [ ] T048 [US3] 图片查询已实现；命中的属性过滤复用 `attributes` 硬过滤，颜色/车型/方向 chips 的交互未做。
- [x] T049 [US3] 在 `web/app/views/search.js` 实现图片上传、预览、视觉命中标注；未加载视觉模态时禁用入口并显示原因。
- [x] T050 [US3] `tests/integration/test_visual_retrieval_real.py` 覆盖真实 SigLIP 权重的图片查询、契约形状与能力声明；stub 下的 400 仍由 `test_retrieval_api.py` 覆盖。

---

## Phase 6: User Story 4 - 以视频搜视频（两层比对） (Priority: P2)

**Goal**: 查询视频采样/截断、视觉层与事件模式层分离；未分析查询视频的事件层显式不可用。

> **Implemented（2026-10-23，lean P2）**：查询视频复用 `/api/videos` 上传，按最多 `retrieval_query_frames` 帧均匀采样后与索引帧比较；
> 视觉层可用，原生视频层 `unavailable`，事件层在视频查询下 `skipped`。5 分钟/900 帧的硬上限未单独测试，当前由 `retrieval_index_max_frames` 与 `cap_fps` 控制。

- [x] T051 [P] [US4] `tests/unit/retrieval/test_visual.py` 覆盖视频查询分层、采样时间与片段聚合；900 帧硬上限用例未单独写。
- [x] T052 [US4] 查询视频复用 `/api/videos` 上传与本地文件，`search._query_vectors` 用 `frames.py` 均匀采样；不新建独立资产表。
- [x] T053 [US4] 在 `search.py` 实现帧集视觉层与分层状态；原生视频/事件层按真实能力返回 `unavailable` / `skipped`。
- [x] T054 [US4] 在 `search.js` 实现视频上传/选择、采样截断声明与视频级/片段级结果。
- [x] T055 [US4] `tests/integration/test_visual_retrieval_real.py` 覆盖视频查询端到端；坏文件/超限由 `unprocessable_media` 与 `image_max_mb`/采样上限兜底。

---

## Phase 7: User Story 5 - 误报记忆降权 (Priority: P2)

**Goal**: 已确认伪影写入记忆库，新候选/检索结果降权且可撤销；不隐藏证据。

- [ ] T056 [P] [US5] 在 `tests/unit/retrieval/test_memory.py` 写失败测试：写入/撤销、降权只影响排序、可见理由、租户隔离。
- [ ] T057 [US5] 在 `src/panoptes/retrieval/repo.py`/`memory.py` 实现 `false_alarm_memory` CRUD 与近邻惩罚。
- [ ] T058 [US5] 在 `src/panoptes/platform/app.py` 增加 `POST /api/memory/false-alarms`、`DELETE /api/memory/false-alarms/{id}`；审计操作者/时间。
- [ ] T059 [US5] 在 `web/app/views/search.js`/事件处置流显示「与已确认误报相似」标记与理由，支持撤销。
- [ ] T060 [US5] 在 `tests/integration/test_retrieval_api.py` 增加记忆写入→检索降权→撤销恢复测试。

---

## Phase 8: User Story 6 - 候选语义去重 (Priority: P3)

**Goal**: 同事件多窗口候选语义合并、可展开、可拆回，消除重复计数。

- [ ] T061 [P] [US6] 在 `tests/unit/retrieval/test_dedup.py` 写失败测试：三条同事件合并为 1、不同事件不误合并、拆回成员完整。
- [ ] T062 [US6] 在 `src/panoptes/retrieval/dedup.py` 实现描述向量聚类、阈值可配置、成员与依据留痕。
- [ ] T063 [US6] 在 `src/panoptes/retrieval/dedup.py` 实现拆回 API/服务；与 P2 事件计数对接（001）。
- [ ] T064 [US6] 在 `web/app/views/search.js`/报告事件列表显示合并成员与拆分入口。
- [ ] T065 [US6] 在 `tests/integration/test_retrieval_api.py` 增加去重计数与拆回测试。

---

## Phase 9: User Story 7 - 场景包路由 (Priority: P3)

**Goal**: 上传即推荐场景包，依据可见、可覆盖、低置信度显式回退。

- [ ] T066 [P] [US7] 在 `tests/unit/retrieval/test_routing.py` 写失败测试：交通视频正确路由、低置信度回退留痕、可覆盖。
- [ ] T067 [US7] 在 `src/panoptes/retrieval/routing.py` 实现首帧+描述嵌入比对与回退策略。
- [ ] T068 [US7] 在 `src/panoptes/platform/app.py` 的提交任务路径返回推荐包与依据；`web/app/views/submit.js` 显示并可覆盖。
- [ ] T069 [US7] 在 `tests/integration/test_retrieval_api.py` 增加路由推荐/回退/覆盖测试。

---

## Phase 10: Polish & Cross-Cutting Concerns

- [x] T070 [P] 更新 `specs/004-retrieval/quickstart.md` 状态为「P0/P1 已实现（词法），语义/视觉待模型权重」，附真实命令与降级说明。
- [x] T071 [P] 更新 `web/README.md` 的检索边界：从「关键词过滤」改为「API 词法检索 + 能力接口降级」，不得夸大为语义检索。
- [x] T072 [P] 能力矩阵一致性测试：`/api/search/capabilities` 声明的 `ok/degraded/unavailable` 与实测一致（SC-012）。
- [ ] T073 性能基线：1000 条记录、top_k=20 的 P95 测量并记录到 `validation-benchmark`/quickstart；超过 2s 必须说明。
- [ ] T074 安全复核：租户隔离、越权 404、`tenant_in_body`、查询日志脱敏、无凭证入日志（FR-031/035）。
- [x] T075 运行 `ruff check src tests`、`pytest tests/unit tests/contract -q`、`pytest tests/integration -q`、`python web/tools/smoke.py`；全绿后更新任务勾选。

---

## Phase 11: 任意视频素材库与跨模态检索（2026-10-23 追加）

**Goal**: 不只检索事故报告；任意街头/医院/学校/考场/工厂/影院视频也能按文字、图片、视频检索，
并返回视频级 + 片段级结果。

- [x] T101 在 `src/panoptes/retrieval/frames.py` 实现统一抽帧（ffmpeg，cv2 回退，1 fps / 300 帧上限，帧中心时间戳）。
- [x] T102 在 `src/panoptes/retrieval/indexer.py` 实现 `index_library_video`：抽帧、SigLIP 图像编码、`source_type=ingest` 帧记录、重入库 tombstone。
- [x] T103 在 `src/panoptes/platform/app.py` 增加 `POST/GET /api/videos/{id}/index`、受权 `/api/videos/{id}/stream` 与 `/api/videos/{id}/frames/{name}`；删除视频时清理本地帧。
- [x] T104 在 `search.py` 实现视频级 `groups`、片段级 `clip`、RRF 融合、`clip_cosine_v1` 与 `rrf_fused_v2`；更新契约 schema。
- [x] T105 在 `web/app/views/search.js` 实现三模式、图片/视频查询、素材入库与视频级/片段级结果；新增 `web/library.html` 与 `views/library.js` 播放命中片段。
- [x] T106 用 SigLIP 2 base 224 int8 ONNX 接入真实视觉编码器（`PANOPTES_RETRIEVAL_EMBEDDER=siglip2` + `PANOPTES_RETRIEVAL_MODEL_DIR`），并在能力接口如实声明模型/量化，不冒充 EmbeddingGemma 2。
- [ ] T107 视觉精度基准：准备多场景公开视频语料，记录 text/image/video 查询的命中率与误报；未执行前不得宣称“语义检索准确率”。

---

## Phase 12: EmbeddingGemma 2 接入与换型（2026-10-23 追加）

**Goal**: 把默认编码器从 SigLIP 2 换成 EmbeddingGemma 2（文本/图片/视频帧同一 768 维空间），
补上非对称 prompt 与按模型校准的阈值，并保证可回滚。

**现状**: 编码器、配置、迁移脚本与全量重建已落地；阈值仍是初值，SC-016 的标注查询集未建。

- [x] T108 修订 spec：FR-040（默认编码器改为 EmbeddingGemma 2、SigLIP 降为 legacy）、SC-015、Assumptions，并新增 SC-016（组合属性 + 跨语言 + 无匹配假阳性）。
- [x] T109 在 `src/panoptes/retrieval/embeddings.py` 实现 `EmbeddingGemma2Embedder`：`encode_query`/`encode_document` 非对称 prompt、`{"image": ...}` 多模态输入、MRL 截断、设备/精度解析；fp16 直接拒绝。
- [x] T110 在 `src/panoptes/platform/config.py` 增加 `retrieval_model_device/dtype/mrl_dim`；视觉阈值改为 0=按 profile 校准值，`search._visual_limits` 负责解析。
- [x] T111 在 `scripts/reindex_library.py` 实现换型迁移：库视频抽帧重编码 + 任务产物重编码，逐条失败可见、不中断整批。
- [x] T118 用 EG2 全量重建：330 段库视频（4,630 帧）、85 个任务产物（279 报告块 + 7 事件）全部写入 `omni_v1`；SigLIP 旧向量保留可回滚。
     重建中修掉两个真实缺陷：图像批 32 张会打爆 MPS 显存（改为 8 张/批）；MPS 缓存分配器跨任务累积（每批后 `empty_cache()`）。
- [x] T119 新增 `scripts/eval_retrieval.py`：同一批 24 条中英查询在两个 profile 上出 R@1/R@5/分数分布，作为换型对照与阈值标定依据。
- [x] T112 修正能力声明诚实性：SigLIP profile 不再声明 MRL（`mrl_dims=[]`），`max_tokens` 按真实 64 声明。
- [ ] T113 阈值重标定：已量出 EG2 的分数分布（见 `validation-2026-10-23-eg2.md`），但正确对与无匹配重叠，单靠绝对阈值不可分；当前 `text_weak=0.55/text_strong=0.63` 只是保守初值，待 T115 的标注集与 T116 的 caption 索引落地后重做。
- [ ] T114 生产形态 sidecar：`services/embed/`（HTTP `/embed/{text,images,video}` + Bearer + warmup），把 torch 从 API 镜像剥离。
- [ ] T115 标注查询集与基线：≥60 条（人物衣着/职业物件/场景/无匹配，中英各半），出 R@5、nDCG@10、假阳性率与中英差值。
- [ ] T116 caption 索引：VLM 给关键帧/片段生成描述后用文本塔编码，解决"女人+黄色上衣+牛仔裤"这类多属性绑定。
- [ ] T117 原生视频整段向量：用 `{"video": [frames]}` 生成整段向量，只做整段相似度，不用于时刻定位。

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: 无依赖。
- **Foundational (Phase 2)**: 依赖 Setup；阻塞所有用户故事。
- **US1 (Phase 3)**: 依赖 Foundational；P1 MVP。
- **US2 (Phase 4)**: 依赖 Foundational；与 US1 共享索引器/仓储，但可独立验证自动入库。
- **US3/US4 (Phase 5/6)**: 依赖 US1 + 真实视觉编码器；模型未接入时只能完成接口/降级与测试骨架。
- **US5/US6/US7 (Phase 7–9)**: 依赖 US1/US2 的索引与检索底座。
- **Polish (Phase 10)**: 依赖已交付故事。

### Within Each User Story

- 先写失败测试 → 模型/仓储 → 服务 → API → 前端 → 集成测试。
- P1 的 `omni` 语义通道在模型权重未就位前必须保持 `degraded/unavailable`；不得用 stub 向量冒充语义相似度。

### Parallel Opportunities

- T002/T003/T004 可并行。
- T007/T008 可并行；T013/T014/T015 可并行。
- US1 的 T017/T018/T019 可并行；US3/US4 的测试可与 US1 实现并行准备。
- 不同用户故事在 Foundational 完成后可由不同人并行推进；共享文件（`search.py`/`app.py`/`search.js`）需串行合并。

---

## Parallel Example: User Story 1

```bash
# Tests first (different files):
Task: "Contract test for POST /api/search in tests/contract/test_search_contract.py"
Task: "Unit test lexical ranking in tests/unit/retrieval/test_search.py"
Task: "Integration test search over task artifacts in tests/integration/test_retrieval_api.py"

# Then implementation:
Task: "Implement indexer.records_from_package in src/panoptes/retrieval/indexer.py"
Task: "Implement lexical recall/scoring in src/panoptes/retrieval/search.py"
Task: "Wire POST /api/search in src/panoptes/platform/app.py"
```

---

## Implementation Strategy

### MVP First (US1 + US2)

1. Phase 1 + Phase 2（迁移/模型/embedder/repo/能力/API 骨架）。
2. US1 文搜：索引事件/报告文本 → 词法召回 → 结果卡与动作。
3. US2 自动入库：outbox + 任务完成钩子 + 历史回填 + 删除失效。
4. **STOP & VALIDATE**：真实任务产物可搜、跨租户隔离、能力降级如实。
5. 再进入图片/视频/记忆/去重/路由。

### Incremental Delivery

- 每个故事完成即跑 `ruff` + 对应测试 + smoke；不把未完成模态写成可用。
- 004 的 P0/P1 完成前，界面必须显示「关键词检索（非语义）」与「图片/视频待接入」，不得对外宣称语义检索已交付。

---

## Notes

- `[P]` = 不同文件、无未完成依赖；共享 `search.py`/`app.py`/`search.js` 的任务不标 P。
- 任何检索参数变更必须附回归对比（宪法 VI）；004 的 `retrieval_v1` 基准在 T073/006 接入。
- 不提交任何媒体/凭证；语料只登记 URL 与本地路径映射。
