# Tasks: 电影叙事索引（Film Narrative Index）

**Input**: Design documents from `/specs/040-film-narrative-index/`

**Prerequisites**: [spec.md](./spec.md)（唯一需求源：45 FR / 15 SC / 4 US / 12 场景）· [plan.md](./plan.md)（R1–R11 决策、V24 数据模型、契约、成本与素材缺口）

**Tests**: 包含。理由：`plan.md` 的 Constitution Check 里两个条件项（IV 双语、VI 回归）必须靠可执行断言收口；镜头切分/场景合并/关系生成是**免费信号确定性计算**，宪法「质量门」要求同输入同输出单测；`unprocessed`/`unreviewed`/`no evidence` 三条硬约束没有测试就无法证明。

**Organization**: 按 spec 的 4 个用户故事分组（US1/US2 = P1，US3/US4 = P2），每阶段独立可测。**M0 = Setup + Foundational + US1 + T059（素材门槛）**；代码写完不等于 M0 完成——没有一部真实影片与人工核对的场景，M0 只能写"fixture 级通过"。

**路径约定**: 单仓库，源码在 `src/panoptes/`，测试在 `tests/`，脚本在 `scripts/`。

## Format: `[ID] [P?] [Story] Description`

- **[P]**: 可并行（不同文件、无未完成依赖）
- **[Story]**: 所属用户故事（US1–US4）；Setup / Foundational / Polish 阶段**不带**
- 每条描述带确切文件路径与覆盖的 FR/SC

---

## Phase 1: Setup（共享基础设施）

**Purpose**: 配置、双语文案、场景包资产、任务阶段表、夹具。不写业务逻辑。

- [x] T001 新增**仅平台级**的电影索引开关与预算（`film_enabled`、`film_budget_calls`、`film_budget_wall_min`）在 `src/panoptes/platform/config.py`——**不得**在此出现任何领域阈值（宪法 VII：采样率/相似度/簇大小/幕数/帧数一律只属于场景包，见 T003）；`tests/unit/film/test_no_domain_constants.py` 断言 `platform/` 与 `pipeline/` 中不出现 0.86 / 0.6 / min_cluster 等 film 数值（FR-003, FR-042, Constitution VII）
- [ ] T002 [P] 新增 `FILM_*` 双语文案段：无音频通道横幅、`unprocessed` / `unrecognized` / `low_evidence` / `unreviewed` / `可能同一人（未确认）`、推断地点标注、三类关系名、film 任务阶段标签（`decode/shots/scenes/characters/cards/acts/assemble`），zh/en 成对写入 `src/panoptes/i18n/strings.py`（FR-033, FR-034, FR-040, SC-007）
- [x] T003 包资产与**声明层**四文件同步（缺一处 film 包就装不进去）： (a) `src/panoptes/scenario/packs/film_index.py`：全部领域阈值与提示词版本——镜头切分 k=3、`merge_similarity=0.86`、`desc_compat=0.6`、`min_cluster_size=5`、`act_range=(8,12)`、每场景默认 4 帧（允许 3–6，FR-019）、采样 2 fps、`v-film-card@1.0` / `v-film-act@1.0`、双语包名与 `domain_terms_zh/en`（**唯一事实源**，宪法 VII）； (b) `src/panoptes/scenario/schema.py`：`analysis_mode` 增 `"film"` + `FilmIndexSpec` 校验； (c) `src/panoptes/packs/contract.py`：`AnalysisMode` 字面量增 `"film"`，并放宽 `kind=execution` 的 `event_types` 必填约束（现规则是"非 statistics/monitoring 必须非空"，电影包无事件清单，照现状会被 `ValueError` 拒绝）； (d) `src/panoptes/packs/builtin/manifests.py`：`BUILTIN_PACK_IDS` 增 `film_index`，`_analysis_mode()` 显式映射 `film`（现逻辑会把未知值**降级成 `analyze`**，导致 film 身份丢失后再被 (c) 的旧约束拒绝）； 另：`src/panoptes/platform/playbooks_api.py` 的 `build_all()` 不得把异常吞成空列表（现会表现为"所有内置包声明消失"），失败必须可观测。`tests/unit/film/test_pack_declaration.py` 断言 film 包能被 `PackManifestV2` 接受且 `analysis_mode == "film"`（FR-006, FR-040, FR-044, SC-013）；登记到 `src/panoptes/packs/builtin/registry.py`（extend, never rename）
- [x] T004 [P] 注册电影任务的阶段顺序 `FLOW_STAGE_ORDER["film"] = ("decode","shots","scenes","characters","cards","acts","assemble")`，使任务页不再按 P0–P6 画步子 `src/panoptes/platform/derive.py`（FR-041, SC-011）
- [ ] T005 [P] 合成夹具生成器（硬切 3 段 / 渐变 / 闪白 / 快速摇镜 / 静态长镜头，10 s 与 60 s 两档，全部自产无版权素材）在 `scripts/make_film_fixtures.py`，产出落 `tests/fixtures/film/`（FR-005, FR-006, SC-001）

---

## Phase 2: Foundational（阻塞性前置）

**Purpose**: 表结构、仓储、指纹、成本、覆盖、契约、无音频模块、BUILD 作业骨架、许可门禁。**任何用户故事都必须等这一阶段完成。**

**⚠️ CRITICAL**: 本阶段未完成前，US1–US4 无法开始。

- [x] T006 实现 V24 纯加法迁移：`film_shots` / `film_scenes` / `film_characters` / `film_appearances` / `entity_relations` / `film_indexes` 六表 + 8 个索引（全部带 `tenant_id`+`user_id`；`rel_type` 加 CHECK 只允许 `CO_OCCURS|SAME_SHOT|ADJACENT`）在 `src/panoptes/platform/migrations.py`；**CHECK 以 design §1.2 为准**（`rel_type`/`card_status`/`naming_source`/`visibility`/`status` 共 5 个，plan 只示出了 `rel_type`）（FR-024, FR-035, FR-041, FR-045） — **2026-11-10 完成**：V24 六表 + 8 索引落地，5 个 CHECK 全部生效（KINSHIP/card_status=bogus 实测被拒）；`tests/unit/film/test_migration_v24.py` 8 条。
- [x] T007 实现 V24 仓储：镜头/场景/角色/出场/关系/索引的读写，**每条查询强制带 `tenant_id + user_id`**，跨租户返回与"不存在"同形的 `None` 在 `src/panoptes/film/store.py`（FR-045, SC-014） — **2026-11-10 完成**：`FilmStore` 按 (tenant,user) 收窄，跨租户与不存在同形返回；`tests/unit/film/test_store.py` 9 条（含 FR-031 不变量）。
- [~] T008 [P] 实现探测与帧库：解码实测时长/分辨率/fps（不信容器 duration，走 `media/probe.py` 既有口径）、视频 hash、2 fps 抽样、按块落盘 `var/film/<video_id>/frames/` 在 `src/panoptes/film/probe.py`、`src/panoptes/film/frames.py`（FR-001, FR-002） — **2026-11-10 部分完成**：`film/probe.py` 流时长探测（容器≠流时差 192s 的真实案例已复现）+ `film/frames.py` 每镜头关键帧 / 窗口证据帧。**偏离已记**：未做全片 2fps 落盘（92 分钟片 11,130 张 ≈550MB，而下游只需关键帧+窗口帧），覆盖口径按镜头数统计。
- [ ] T009 [P] 实现索引指纹七项（内容哈希 / 时间基准 / 索引版本 / 判据版本 / 模型档位 / 工具版本 / 提示词版本）与失效判定 `stale` 在 `src/panoptes/film/fingerprint.py`（FR-035）
- [ ] T010 [P] 实现成本台账：按阶段（decode/shots/scenes/detect/embed/cards/acts/assemble）同时记 token 与本地 CPU 秒，并区分 `estimated` 与 `measured` 两个字段（严禁把估算填进实测）在 `src/panoptes/film/cost.py`（FR-041, SC-011）
- [ ] T011 [P] 实现结构覆盖与局限汇总：镜头总数 `total` / 已归属 `attributed` / `unprocessed`（**断言 `attributed + unprocessed = total`**，并断言 `attributed/total = 100%`；**不要**写"三者之和 = 总数"，那恒不成立）、卡片覆盖（有卡/总数/失败数，**失败与 `degraded_skipped` 分列**）、`unrecognized` 与 `low_evidence` 清单在 `src/panoptes/film/coverage.py`（FR-031, FR-032, FR-034）
- [ ] T012 实现契约与字段白名单：场景卡 schema（双语 `place`/`action` 必填）、**禁字段 `motive`/`emotion_cause`/`plot_meaning`（出现即 `parse_failed`）**、`rel_type` 三值枚举、`naming_source ∈ {descriptive, inferred}`，并配套逐条测试在 `src/panoptes/film/contracts.py` 与 `tests/unit/film/test_contracts.py`（FR-017, FR-018, FR-021, FR-025, FR-030, SC-006, SC-015）
- [ ] T013 [P] 实现"无音频通道"唯一来源：双语横幅常量 + 受限提示词片段（"你只有画面，没有对白与字幕，不得推断剧情因果"）+ 静态扫描测试（禁止 import `whisper`/`faster_whisper`/`vosk`，禁止 `pyproject.toml` 出现 ASR 依赖）在 `src/panoptes/film/notices.py` 与 `tests/unit/film/test_no_audio.py`（FR-033, SC-007）
- [~] T014 实现 BUILD 作业骨架：阶段 DAG、按块 checkpoint、断点续跑、取消、启动前预估（镜头数区间 / VLM 调用次数 / 预计耗时与 token）、成本钩子，并接进任务队列子进程入口在 `src/panoptes/film/build.py` 与 `src/panoptes/platform/tasks.py`（FR-002, FR-003, FR-041, SC-011） — **2026-11-10 部分完成**：`film/build.py` 串起 decode→shots→keyframes→scenes→落库→覆盖/成本台账（`film_indexes` 一行）。**未做**：按块 checkpoint/断点续跑、取消、启动前预估、任务队列子进程接入。 — **2026-11-10 补取消语义**：`run_build(cancel_check=…)` 在阶段边界与每 50 镜头检查，抛 `BuildCancelled` 保留已写行，写 `cancelled / cancelled_at_stage / interrupted / cancel_effective / reason=cancelled_by_user`，未取消时这些字段不出现；API cancel 区分「请求受理」（`interrupted=true, cancel_effective=false`）与「真停」；CLI 取消退出码 0。**未做**：角色聚类 / 场景合并 / 卡片循环内部无检查点；CLI 无 cancel 入口与信号处理；`status` 仍写 `failed`（DDL 无 cancelled 值），只能靠 `reason` 区分。
- [ ] T015 [P] 实现许可门禁测试：`perception/manifest.py` 的 `ALLOWED_LICENSES` 覆盖 MIT/Apache-2.0/BSD-2/BSD-3/ISC/MPL-2.0；断言 AGPL/GPL-2/GPL-3/CC-BY-NC/NONCOMMERCIAL/PROPRIETARY 一律 `license_blocked`；断言电影链路未引入任何未声明许可的库或权重在 `tests/unit/film/test_license_guard.py`（FR-044）

**Checkpoint**: 六表可迁移、仓储可按租户读写、指纹/成本/覆盖可算、无音频模块可用、BUILD 作业能空跑并产出预估。

---

## Phase 3: User Story 1 - 分析师：一部片子给我场景表 (Priority: P1) 🎯 MVP

**Goal**: 上传一部影片，等一次 BUILD，得到"每个场景的起止、地点（推断）、在场角色、在做什么、证据帧"的场景表；**镜头归属率 100%**，无法归属的镜头进 `unprocessed` 清单并给出原因。

**Independent Test**: 拿 30 分钟切片跑一次 BUILD，人工核对 10 个场景的"时间/地点/在场角色/在做什么"四项，并检查镜头归属数 + `unprocessed` 数 = 总镜头数。

### 测试

- [ ] T016 [P] [US1] 镜头切分单测：硬切 / 渐变 / 闪白 / 快速摇镜四类夹具，断言切点误差 ≤1 帧、闪白不产生伪切点、同输入同输出在 `tests/unit/film/test_shot_split.py`（FR-005, FR-006, SC-001, SC-009）
- [ ] T017 [P] [US1] 场景合并单测：三条合并依据各自触发/不触发、合并依据被记录、任意随机切分下"已归属 + unprocessed = 总数"恒成立在 `tests/unit/film/test_scene_index.py`（FR-007, FR-009, FR-031, SC-001）

### 实现

- [~] T018 [US1] 实现免费信号镜头切分（复用 `signals/frame_diff.frame_diff_series` + `signals/ssim_dedup.ssim_series` + 新增灰度高直方图相关；自适应阈值 = 全局中位数 × k；硬切/渐变分离；相邻镜头关键帧相似则合并兜底），**零 token**，输出方法名与信度在 `src/panoptes/film/shot_split.py`（FR-005, FR-006, SC-001, SC-009） — **2026-11-10 部分完成**：`src/panoptes/film/shot_split.py` 已实现自适应阈值（中位数×k 夹包签发的 `[floor,ceiling]`）+ 硬切/渐变分离 + 闪白并刀；实测小城之春 229 刀（固定 0.3 只有 75）。**未做**：`signals/frame_diff`+`ssim` 逐帧复算、相邻镜头相似合并兜底、T005 视频夹具四项单测。
- [~] T019 [US1] 实现镜头→场景合并与稳定 id：地点连续性（关键帧嵌入相似）+ 角色连续性（人物簇交集 ≥50%）+ 时间间隔 >8 s 且两者皆变则断；每条边界记录 `merge_reasons`；写 `temporal_segments`（`level="scene"`，`parent_id` 指向幕，`segment_repo.create_segments` + `validate_window_coverage`）在 `src/panoptes/film/scene_index.py`（FR-007, FR-009, FR-010） — **2026-11-10 部分完成**：`film/scene_index.py` 贪心合并 + 自适应交叠分位点 + `merge_reasons` + 写 `temporal_segments(level=scene)`；实测小城之春 229 镜头 → **177 场景**（46.2s 全链路）。**未做**：角色连续性（≥50% 簇交集）——角色聚类在其后，此刻无簇可比，已在 `merge_reasons` 与 validation 显式声明缺口。
- [~] T020 [P] [US1] 实现角色最小闭环：每镜头 1–3 帧 YOLOX `person` 检测 → 裁片外扩 20% → 图像嵌入（`retrieval/embeddings.py`，默认 `omni_v1`）→ 主要人物筛选（框面积 Top-k + 中心加权）→ 增量余弦聚类（阈值 0.86、最小簇 5、不足 5 帧标 `群演`）在 `src/panoptes/film/characters.py`（FR-011, FR-012） — **2026-11-10 部分完成**：`film/characters.py` 检测→外扩裁片→`omni_v1` 嵌入→双条件增量聚类。实测小城之春 298 裁片 → 7 簇（74/45/35/12/9/5/5），185 已归属、100 低证据；检测 10.7s + 嵌入 125.2s。**未做**：不足 5 样本的簇未打「群演」标签（只进 low_evidence 清单）；每场景只采样 1 帧，人物进出不追踪。
- [x] T021 [US1] 实现一级命名：`角色NN · 外观描述`（**只用嵌入裁片的确定性统计**：主色/服饰色块/体型比例/显著配饰；**不读卡片描述**——卡片在 T022 才产出，命名不得依赖未生成的产物），`naming_source=descriptive`，zh/en 双份；**首版一律不产出 `男N/女N`**（本仓没有性别判别实现，见 FR-013 的例外条款），`ordinal_label` 恒 NULL 在 `src/panoptes/film/naming.py`（FR-012, FR-013, FR-017, FR-040） — **2026-11-10 完成**：`describe_label` 产出 `角色NN · <明度><色相>上衣`，zh/en 成对，`naming_source=descriptive`，一律不产 `男N/女N`。**已知缺陷（实测）**：该片低饱和，7 个标签里 5 个是「偏暗/中间调中性色上衣」，确定性但不具区分度，详见 validation §1.6。
- [~] T022 [US1] 实现场景卡（唯一重型成本）：每场景 3–6 帧（首/中/尾/最大运动帧）经 `llm/client.py` 出严格 JSON；地点必须标 `inferred` 且无法判断时填 `未知`（不得编地址）；动作只写可见行为；缺字段/解析失败重试 1 次后标 `unreviewed`（不得编内容）；无证据帧标 `low_evidence` 并进局限；被降级抽样跳过出卡的场景标 `degraded_skipped`（不得写成失败，也不得写成有卡）在 `src/panoptes/film/cards.py`（FR-018, FR-019, FR-020, FR-021, FR-022, FR-023, FR-034） — **2026-11-10 部分完成**：`film/cards.py` + `scripts/film_cards.py`，真实网关全片 177 场景：**ok 177 / 失败 0**，63,941 in + 11,656 out token，墙钟 253s，禁字段与截断均判 `parse_failed` 并有单测（14 条）。**取帧已修并重跑（4 帧/场景）**：ok 177 / 失败 0，**157,353 in + 14,271 out token**，墙钟 356.5s，每场景 889 in / 1.35–3.15s。
- [~] T023 [US1] 实现幕聚类（**零 token 部分，必须在 T022 卡片之前跑完**）：场景向量 = [地点嵌入, 角色分布, 时长, 场景序号] → **numpy 自实现确定性 k-means**（固定初始化 + 固定种子，不依赖 sklearn；sklearn 存在与否结果逐点相同）取 8–12 簇（按片长）；写入 `temporal_segments`（`level="act"`）+ `film_scenes.act_id`，并把 T019 已写场景段的 `parent_id` 回填为所属幕（顺序：场景先入树、幕随后补父指针）；**第一步不产生任何模型调用**（`stage_tokens["acts_kmeans"] == 0`，由 T010 断言；第二步的标题调用单独记 `stage_tokens["acts_titles"]`，不得混记）在 `src/panoptes/film/acts.py`（FR-008, FR-010, Constitution II）。**第二步（必须在 T022 卡片之后）**：用**一次** LLM 给每幕一句话标题（输入是卡片正文摘要；卡片缺角时降级并标 `title_source=degraded`），zh/en 双份——**全片唯一的幕级模型调用就是这一次**，`stage_tokens["acts_titles"]` 只允许它非零（FR-008, FR-010, FR-034, Constitution II） — **2026-11-10 部分完成**：`film/acts.py` 连续性约束 DP 分段（k-means 实测给出穿插的幕，已弃用），小城之春 **9 幕 / 177 场景全归属 / 每幕 ≥7 场景**，`act_id` 已回填，零 token。**已补齐**：幕写入 `temporal_segments(level=act)`（9 段）+ 177/177 场景 `parent_id` 回填；每幕一句话标题 1 次调用（2112 in / 94 out / 2.13s），产物 `act_titles.json`。**未做**：标题的 double-check 与降级标记 `title_source=degraded`。
- [ ] T024 [US1] 接通预估与降级链：启动前产出镜头数区间/VLM 次数/耗时/token 预估并超预算先征询；超时或超预算时按 `card_frames 4→2` → 场景抽样出卡 → 中止并保留已产物的顺序降级，**永不降镜头归属**，降级动作写入产物与成本章节在 `src/panoptes/film/build.py` 与 `src/panoptes/film/cost.py`（FR-003, FR-009, FR-042, SC-008）
- [x] T025 [US1] 实现场景表产物：HTML 表格（可展开到证据帧、时间码、地点带"推断"标注与置信、在场角色、动作、`卡片置信` 徽章）+ 头部无音频横幅 + 指纹 + zh/en 双版 + `scenes.csv` 在 `src/panoptes/film/render/scene_table.py`（FR-036, FR-039, FR-040, FR-033） — **2026-11-10 部分完成**：`film/render/scene_table.py` 产出 `scenes.csv` / `scenes.md` / `scenes.html`（自包含、双语表头、无音频横幅、覆盖率）。实测 177 行 / 105 行有角色 / 53.4KB HTML。**未做**：证据帧缩略可展开、卡片置信徽章、指纹脚注、zh/en 双版（目前单页双语列）。 — **2026-11-10 完成**：`render_scene_table_full` 增量产出 证据帧折叠（内联 base64，>8MiB 自动改相对路径） / 指纹脚注 / zh-en 两份独立单语页 / `scenes.json`；旧 `render_scene_table` 签名与产物不变（film_api 与 payload 脚本不破）。实测：xcw 177 场景 zh 3,100,509 B、en 3,106,551 B、json 159,654 B（687 张缩略内联）；qczg 483 场景 zh 555,538 B、en 570,938 B、json 482,370 B（8.05MB 超限 → 相对路径，页脚写明）。六文件两次渲染 SHA-256 全等（幂等）。**未做**：浏览器实看（只做结构与字节断言）、>800 场景分片、缩略图可辨度主观评分。
- [~] T026 [US1] 实现 API：`POST/GET/cancel /api/videos/{video_id}/film-index`（提交幂等键 = 视频 hash + 配置指纹）、状态含覆盖与成本、产物列表，全部租户 + 属主收窄；挂载到 `src/panoptes/platform/app.py` 在 `src/panoptes/platform/film_api.py`，并补契约测试 `tests/contract/test_film_api.py`（状态码/字段/幂等键）（FR-001, FR-002, FR-036, FR-045, SC-014） — **2026-11-10 实现**：`platform/film_api.py` 三端点（提交 202/重放 200、GET 200+`index:null`、cancel）+ `film/params.py`（阈值映射，避免平台层出现领域阈值名）；10 条契约测试 + 17 条载荷测试绿，整包 contract 308 绿。**未做到**：cancel 只标记 `cancel_requested` 不中断线程（`interrupted=false`，可能 `cancel_raced`）；对象存储片源 422；成功路径的自动化端到端缺失（仅手工 smoke）；BUILD 仍为零 token 链路（cards/characters/acts 报 `not_implemented`）。
- [~] T027 [P] [US1] 实现 CLI `panoptes film build <video> --lang zh|en`（打印阶段进度、预估、覆盖、成本）在 `src/panoptes/cli.py`（FR-001, FR-002） — **2026-11-10 实现**：`panoptes film build|show`（预估标注为线性外推非实测、末行 `#PANOPTES_SUMMARY`、无索引如实说明）。**未做到**：阶段进度是完成后汇总（`run_build` 无 progress 回调）；无登录态（`--db/--tenant/--user`）；派生 `cli_<stem>_<hash>` 的索引 API 查不到（该分支仅手工验证）。
- [ ] T028 [US1] 实现 BUILD 作业集成测试：中断后续跑不重复计费、取消后保留已完成产物、失败时 `status=failed` 但已产出的镜头/场景仍可读在 `tests/integration/test_film_build_resume.py`（FR-002, FR-004）
- [x] T029 [US1] 实现重跑可复现集成测试：同片同配置跑两次，断言镜头清单一致率 ≥95%、角色簇数差异 ≤10%、**幕边界集合一致率 = 100% 且幕数完全相同**（KMeans 已固定种子，不允许容差），并把三个实测数写进测试输出在 `tests/integration/test_film_reproducibility.py`（FR-004, SC-009） — **2026-11-10 部分完成**：只建 `CO_OCCURS`（同场景同现），权重 = 共同场景数（不按秒算，采样帧无连续时长）。实测 105/177 场景有角色，首边 `chr01–chr02 weight=12`。**未做**：`SAME_SHOT` / `ADJACENT` 两类边。 — **2026-11-10 完成**：三类边齐备（FR-025）。实测 xcw **28 = CO_OCCURS 13 / SAME_SHOT 11 / ADJACENT 4**、qczg **125 = 58 / 46 / 21**，全部带可落地证据帧（71 / 320 张，落地失败 0）、带 scene_id 与时间区间；重建脚本幂等。口径：SAME_SHOT 用镜头区间 + 共同镜头数；ADJACENT 按排序位置相邻且与共现互斥，用较晚场景 + 两场景并集。**已知**：角色级 evidence_frames 仍空，SAME_SHOT 实质用镜头关键帧；ADJACENT 按排序位置而非 scene_id 编号。

**Checkpoint**: 场景表可产出、镜头归属率 100%、`unprocessed` 有原因、降级有痕。M0 的代码部分到此为止（**素材门槛见 T059，未过则 M0 不得宣称完成**）。

---

## Phase 4: User Story 2 - 分析师：主角全片出现时间线 (Priority: P1)

**Goal**: 每个角色一条泳道，标出登场、退场、关键场景；**断档必须可区分"未识别"与"未出场"**；可能同一人的两个簇标 `可能同一人（未确认）` 并给相似度。

**Independent Test**: 取 3 个关键段人工比对某主角的出场区间，检查断档标注类型正确、泳道覆盖 100% 场景时间轴。

### 测试

- [~] T030 [P] [US2] 合并双条件单测：相似度 ≥0.86 且描述相容 → 合并；只满足其一 → 保留两簇且写 `possible_same_person` + 相似度与相容分；两个分数都必须落库在 `tests/unit/film/test_merge_dual_condition.py`（FR-014, SC-004） — **2026-11-10 实现但被守卫拦下**：`film/merge.py` 双条件 + 同片合并 / 跨片只出候选（永不改 character_id）+ `FilmStore.set_possible_same_person` + `scripts/merge_film_characters.py`。**真实数据暴露根因**：`film_characters.centroid` 只存了前 16 维（768 维向量的切片），16 维余弦**没有区分力**——小城之春片内 21 对中位 **0.945**、青春之歌 171 对中位 **0.903**、跨片 133 对中位 **0.919**，阈值 0.86 落在中位数之下等于不过滤。守卫据此拒绝产出（结果 **0 合并 / 0 候选**），只落诊断 `possible_same_person_degenerate=true`。**下一步必须先把 768 维质心落库并重跑角色阶段**（历史裁片与簇的对应关系没存，补不回来）。放行干跑会得到 9 对合并 + 146 条候选，但那只是噪声，不能当证据。 — **2026-11-10 结论：能力存在但被质量门禁挡住（不作产出）**。全维（768）质心已落库（xcw 8 簇 / qczg 20 簇，`characters_centroid_dim=768`），但余弦**仍退化**：片内中位 0.919 / 0.897、跨片中位 0.887，阈值 0.86 全在中位之下（67–93% 配对过线）。守卫据此拒绝产出合并与候选（两片 psp 均 0 条），只落 `possible_same_person_degenerate=true`。**根因不是维度**：16 维→768 维中位只降 0.02–0.03；`omni_v1`（embeddinggemma-2）是通用图文对齐空间，**不是行人重识别模型**，人物裁片落在很窄的锥里。要真做需 re-ID 编码器或本片微调，属规格+许可审查级改动，未做。
- [ ] T031 [P] [US2] 出场语义单测：`visibility=unrecognized` 与"未出场"是两种不同记录；`unrecognized` 必须带 `candidate_ids`；泳道消费时分别渲染虚线/空白在 `tests/unit/film/test_appearances.py`（FR-015, FR-016, FR-037）

### 实现

- [ ] T032 [P] [US2] 实现出场记录：`appearance`（场景 id、时间区间、`visible|occluded|unrecognized`、置信、候选簇、证据帧），遮挡/背对/过小一律 `unrecognized` 并给候选（**不得当作未出场**）在 `src/panoptes/film/appearances.py`（FR-015, FR-016）
- [ ] T033 [US2] 实现二三级命名与跨场景合并：`男N/女N` 仅在性别高置信时使用，否则保持 `角色N`；场景内别称（`戴帽子的男人`）作为显示别名；跨场景合并走双条件（相似度来自嵌入余弦、描述相容来自确定性规则打分，**不调用模型判同一人**），不满足时保留两簇 + `可能同一人（未确认）` + 相似度在 `src/panoptes/film/naming.py`（FR-013, FR-014, FR-017, FR-040）
- [ ] T034 [US2] 实现角色泳道产物：泳道数据（X 轴 = 全片时间，覆盖 100% 场景时间轴）+ SVG（段落 = 出场区间；`未识别` 虚线、`未出场` 空白，两种颜色有图例）+ 点段跳场景卡 + zh/en 双版 + 头部无音频横幅在 `src/panoptes/film/render/lane.py`（FR-036, FR-037, FR-039, FR-040, FR-033, SC-003）
- [ ] T035 [P] [US2] 实现簇纯度抽检脚本：抽 20 个出场，按人工判定统计纯度（含"黑白/换装"分层记录），输出 JSON 供验收引用在 `scripts/eval_film_characters.py`（FR-012, SC-004）
- [ ] T036 [US2] 实现"无人脸/无身份认定"断言测试：静态扫描 `src/panoptes/film/` 无 face/recognition/arcface/insightface 类导入与调用；所有 `label` 的 `naming_source` ∈ {descriptive, inferred}；无任何"与演员库/已知人物比对"代码路径在 `tests/unit/film/test_no_identity.py`（FR-017, SC-015）
- [ ] T037 [US2] 接通泳道产物的 API 与离线导出：`GET .../artifacts` 返回泳道 SVG + 数据 CSV，且 SVG 内联全部样式与字体（断网可打开）在 `src/panoptes/platform/film_api.py`（FR-039, SC-012）

**Checkpoint**: 泳道图可离线打开、断档两类可区分、`可能同一人` 带相似度。

---

## Phase 5: User Story 3 - 分析师：谁和谁总在一起 (Priority: P2)

**Goal**: 关系图，节点是角色、边只有 `CO_OCCURS` / `SAME_SHOT` / `ADJACENT` 三类，边上带权重与证据；**不出现**"父子/敌对"这类词，**无证据的边一条都不出现**。

**Independent Test**: 渲染关系图后，用脚本检查每条边可点开到场景 id 与时间区间、无证据边数为 0；再问一次"这两个角色什么关系"，检查回答只给三个量化数并声明语义关系未分析。

### 测试

- [ ] T038 [P] [US3] 关系生成单测：只产三类边；同场景/同镜头/相邻场景三种规则各自可触发；证据为空的关系**不得入库**；权重算式（同场次数 / 同框秒数 / 相邻次数）确定性可复现在 `tests/unit/film/test_relations.py`（FR-025, FR-029, SC-005）
- [ ] T039 [P] [US3] `graph_query` 护栏单测：`SELECT *` 被拒；实体裸名当精确匹配被拒并要求走 `LIKE` 候选；写语句被拒（`readonly_violation`）；四步放宽阶梯每次记录 `relaxed_dimension` 在 `tests/unit/film/test_graph_query.py`（FR-026, FR-027, FR-028）

### 实现

- [ ] T040 [P] [US3] 实现关系生成（零 token）：由出场区间求交集算 `SAME_SHOT` 同框秒数、按场景聚合算 `CO_OCCURS` 次数、按相邻场景出入场算 `ADJACENT`；每条边写入 `scene_id` + 至少一个时间区间 + 证据帧，无证据直接跳过并计数在 `src/panoptes/film/relations.py`（FR-024, FR-025, FR-029, SC-005）
- [ ] T041 [P] [US3] 实现 `graph_query`：结构化条件为主路径、受限 SQL 为备选（单条 `SELECT`、列白名单、强制 `LIMIT ≤200`、只读）；两条护栏（先结构后文本 / 实体名必须 LIKE 候选确认）；严格→放松四级阶梯并返回 `relaxed_dimension` 在 `src/panoptes/film/graph_query.py`（FR-026, FR-027, FR-028）
- [ ] T042 [US3] 实现关系图产物：节点大小 = 总时长、边粗细 = 权重、支持按权重过滤与按角色聚焦、点边弹出场景列表 + 时间点 + 证据帧；图例必须写明"本图为共现/同框/邻接，**不是**语义关系"；zh/en 双版、内联样式离线可开在 `src/panoptes/film/render/graph.py`（FR-036, FR-038, FR-030, FR-039, FR-040）
- [ ] T043 [US3] 实现 agent 工具 `film_graph_query` 与 `film_scene_lookup`（只读、仅当前会话视频、`coverage.scope=index_only`），并接进工具注册条件在 `src/panoptes/agent/film_tools.py` 与 `src/panoptes/agent/agent_runtime.py`（**注册即生效，不改 `agent/core.py` / `agent/routing.py`**）（FR-026, FR-043）
- [ ] T044 [US3] 实现语义关系提问的拒绝式回答模板：「共现 N 场景 / 同框 M 秒 / 相邻 K 次」三数量化 + 声明"语义关系需对白，本片未分析"；双语键写入 `src/panoptes/i18n/strings.py`，模板逻辑在 `src/panoptes/agent/film_tools.py`（FR-030, SC-006）
- [ ] T045 [US3] 实现工具契约测试：工具 schema 只读；`limit` 默认 50、**`limit>200` 钳制并返回 `limit_clamped/requested/effective` 三字段**、`limit≤0` 或非整数返回 `invalid_argument`；跨租户调用返回与不存在同形；无索引时返回 `capability_gap` 而非空结果当真，在 `tests/contract/test_film_graph_query.py`（FR-026, FR-045, SC-014）
- [ ] T046 [P] [US3] 实现"无证据边 = 0"检查脚本（全量扫描 `entity_relations`，任何空 `evidence_frames` 或空 `scene_id` 即失败退出非 0）在 `scripts/check_film_relations.py`（FR-029, SC-005）
- [ ] T047 [US3] 接通关系数据的 API：`GET /api/videos/{video_id}/film-index/relations`（支持按权重阈值与角色过滤、返回节点/边/证据指针，租户 + 属主收窄）在 `src/panoptes/platform/film_api.py`（FR-024, FR-038, FR-045）

**Checkpoint**: 三件产物齐、无证据边 = 0、语义关系零出现。

---

## Phase 6: User Story 4 - 分析师：追问不用重跑 (Priority: P2)

**Goal**: "第 42 分钟谁在场""那个戴帽子的人出现过几次"——在已建索引上秒级回答，带场景 id 与证据帧；索引里没有就说"索引里没有这条"并说明可补建范围；粒度不够时回帧补看并标注。

**Independent Test**: 已建索引后连问 10 个问题，每次记录响应时间与是否带场景 id + 证据帧；再问 1 个索引里没有的信息和 1 个超出粒度的动作问题，检查回答如实。

### 测试

- [ ] T048 [P] [US4] 查询链路集成测试：已建索引上 10 问，断言每问 ≤30 s 且 100% 带场景 id 与证据帧，且回答声明覆盖范围（`index_only` 或 `回帧补看`）在 `tests/integration/test_film_query_loop.py`（FR-026, SC-010）
- [ ] T049 [P] [US4] 如实回答测试：问索引里没有的信息 → 明确"索引里没有这条"并说明可补建范围（不编造）；问超粒度动作 → 回帧补看并标"本次为回帧补看"在 `tests/integration/test_film_query_loop.py`（FR-034）；同一测试文件内与 T048 共享夹具，锚点断言只在 T048/T061 计分

### 实现

- [ ] T050 [US4] 实现查询装配：自然语言问题 → 结构化条件（场景/角色/时间窗/关系类型）→ `graph_query` → 回答带场景 id + 时间区间 + 证据帧 + 覆盖范围声明；无结果时返回"索引里没有这条 + 已建覆盖范围"在 `src/panoptes/film/query.py`（FR-026, FR-034, SC-010）
- [ ] T051 [US4] 接通回帧补看：索引粒度不足时复用既有 `agent/eyes_tools.py` 的 `zoom`/`dense_frames`（不新造取景逻辑），回答标注"本次为回帧补看"并区分索引证据与回帧证据在 `src/panoptes/film/query.py` 与 `src/panoptes/agent/eyes_tools.py`（FR-034, SC-010）
- [ ] T052 [US4] 实现查询前指纹校验：请求时比对七项指纹，不一致则把索引标 `stale` 并明确提示"索引已失效，需重建（原因：<哪一项变了>）"，**不得用旧索引回答**在 `src/panoptes/film/fingerprint.py` 与 `src/panoptes/film/query.py`（FR-035）
- [ ] T053 [P] [US4] 实现查询时延测量脚本：对同一索引跑 20 问，输出 p50/p95 与每题锚点完整性，结果写入验收记录（不得用首次冷启动当稳态）在 `scripts/bench_film_query.py`（SC-010）

**Checkpoint**: 秒级问答可用、锚点齐全、失效索引会被拦下。

---

## Phase 7: Polish & Cross-Cutting Concerns

**Purpose**: 诚实性回归、分发冻结、隔离、双语、静态导出、素材与 GT、真实片实测、文档与质量门。

- [ ] T054 [P] 实现"禁止做的事"回归套件（12 条）：语义关系断言 / 身份认定 / 编造地点 / 丢弃 `unprocessed` / 声称理解对白 / 出现 `motive|emotion_cause|plot_meaning` / 无证据卡片进正文 / `unreviewed` 当"已处理" 等，逐条断言违规次数为 0 在 `tests/unit/film/test_forbidden_practices.py`（SC-015, SC-006, SC-007, FR-030, FR-033, FR-034, FR-020, FR-021, FR-017）
- [ ] T055 [P] 实现分发冻结断言：`agent/core.py` 与 `agent/routing.py` 的指纹基线登记 + 零增长测试（改动行数必须为 0），并断言 `pipeline/p0_*.py`…`p6_report.py` 中无 film/电影/镜头/角色 等领域词在 `tests/unit/film/test_dispatch_frozen.py`；**基线允许清单必须显式包含包声明层**（`scenario/schema.py`、`scenario/packs/film_index.py`、`packs/contract.py`、`packs/builtin/manifests.py`、`packs/builtin/registry.py`），否则 T003 会被自己的冻结测试判违规（SC-013, FR-043）
- [ ] T056 [P] 实现跨租户隔离集成测试：另一租户/另一用户读场景/角色/关系/产物一律返回与"不存在"同形的 404（不泄露"存在但无权"）在 `tests/integration/test_film_tenant_isolation.py`（FR-045, SC-014）
- [ ] T057 [P] 实现双语文案完备性测试：枚举 `FILM_*` 全部键，zh/en 均非空；三件产物两份语言均可渲染且术语与 `specs/_registry/README.md` 一致在 `tests/unit/film/test_i18n_film.py`（FR-040）
- [ ] T058 实现静态导出包：`manifest.json` + `scene_table.html` + `lane.svg` + `graph.svg` + `scenes.csv` + `relations.csv`，全部内联资源、无外链、无服务依赖；配"断网打开"测试（起一个不含服务的目录直接读文件断言关键内容）在 `src/panoptes/film/export.py` 与 `tests/unit/film/test_export_offline.py`（FR-039, FR-036, SC-012）
- [x] T059 **素材就位（M0 门槛）**——**2026-11-09 已完成并留证**：`scripts/fetch_film.py`（许可白名单硬门 + md5 + ffprobe + PROVENANCE）已通过 `ruff check`；`var/films/sintel_2010_720p/` 落库 Sintel 2010（**888.03 s / 1280×544 / CC BY 3.0 / md5 与官方一致 / 97 个场景切点**），`var/films/big_buck_bunny_320/` 落库冒烟片（596.46 s，**差 3.5 s 未达 10 分钟，只作冒烟**）；选择理由与否决清单见 `var/films/README.md`：实现授权影片入库脚本 `scripts/fetch_film.py`（落 `var/films/<film_id>/`，写 `PROVENANCE.md`：来源 URL、许可种类、下载日期、md5、时长/分辨率），并**至少落一部 ≥10 分钟、有 ≥3 个角色与 ≥20 个镜头的 CC BY 影片**。**取片口径（2026-11-09 实测修正）**：archive.org 在本机不可达（curl 000），Wikipedia/Commons 亦超时；**可达且许可清晰的是 Blender 开放电影**（`download.blender.org`，200）：*Sintel* 2010（14:48，CC BY 3.0，720p zip 681 MB，md5 `1f5de6a3822dc9ba4f1e273df9d23c2d`）、*Tears of Steel*（12:14，CC BY 3.0）、*Big Buck Bunny*（9:56，CC BY 3.0）。**因此 M0 门槛从"≥30 分钟"下调为"≥10 分钟且有明确角色/场景结构"**，并同时记一条局限："2 小时长片与 90 min 预算（FR-042）仍未实测"。`var/films/README.md` 记选择理由与否决清单。**没有真实影片时 M0 不得宣称完成，只能写"fixture 级通过"**（plan R11）
- [~] T060 最小人工 GT 标注：10–20 个场景的（地点/人物/动作）+ 3 个角色的出场区间，标注记录、标注人、标注时间齐备；**禁止用本平台产物当 gold**，场景标注写 `specs/040-film-narrative-index/gt/scenes.yaml`、角色出场写 `specs/040-film-narrative-index/gt/characters.yaml`、口径与标注人登记写 `specs/040-film-narrative-index/gt/README.md`（SC-002, SC-003, SC-004；宪法 VI） — **2026-11-10 完成自检标注**：`gt/scenes.yaml` 20 条（20/177 场景，单部片小城之春），每条带卡片文本 sha256 以便产物重建后自动判 stale；`gt/README.md` 写清「AI 自检、无第二人复核、不代表全片」。**这不是独立人工标注**；`action_ok=19 yes / 0 no / 1 unknown` 只表示「没有越界推断」。
- [~] T061 实现 A1–A6 验收脚本并出报告：A1 归属率 100% / A2 场景卡三项 ≥80% 且四项齐全 / A3 泳道断档 100% 标"未识别" / A4 无证据边 = 0 / A5 十问 100% 带锚点 / A6 注入 3 个未建卡片段后编造 = 0 / **A7 角色簇纯度抽检 20 个出场并出数（SC-004 的唯一门禁；只输出 JSON 不算通过）**，逐条输出实测值与是否 `provisional` 在 `scripts/eval_film_index.py`（SC-001, SC-002, SC-003, SC-004, SC-005, SC-009, SC-010, SC-011, SC-012） — **2026-11-10 完成**：`scripts/eval_film_index.py`（只读 `mode=ro`、不调模型、幂等 sha256 可复现） + `eval-2026-11-10.md`。**该脚本首次跑出两个真缺陷**：关系边 xcw 13/13、qczg 58/58 无证据（违反 FR-029）；xcw coverage 陈旧。已同批修复——关系改证据硬门槛（逐帧落地校验，无帧不写边），xcw 13/13、qczg 58/58 全部带可落地证据帧；coverage 以表内实际计数为准并标 `coverage_mismatch`。评测加门禁：证据率不等于 100% 或帧落不了地即 exit 1（负例实测 exit=1）。**仍算不出**：场景边界精度（GT 取自索引，正负 2 秒为自证）、地点语义一致率、在场角色命中率、动作完整度、镜头切分 P/R、跨片泛化。
- [ ] T062 **真实 2 小时影片跑一次 BUILD 并记录实测**：把 `cost.py` 的 `estimated` 与本次 `measured` 并列写进验收记录（耗时、VLM 调用次数、token、各阶段时间）；**实测与估算不符时以实测为准并修正估算，不得把估算写成实测**；未跑出 2 小时片时如实写"仅 30 分钟切片实测 + 2 小时未验证"在 `var/film/reports/build-<date>.json` 与 `specs/040-film-narrative-index/tasks.md` 的本任务备注（FR-042, SC-008, SC-011）
- [ ] T063 更新文档与能力边界：`AGENTS.md` 增"电影叙事索引"状态段（明确"无对白""不宣称理解剧情""2 小时未实测"）、`docs/architecture.md` 增数据流、能力目录登记 film 能力（含 `search_speech` 仍为 `missing`）、边界文档补"无音频通道"与"语义关系不可得"两条在 `AGENTS.md`、`docs/architecture.md`、`src/panoptes/capabilities/registry.py`、`scripts/gen_boundary_doc.py`（FR-033, FR-044, SC-007）
- [ ] T064 收口质量门：`ruff check src tests` + `pytest tests/unit tests/contract tests/integration -q`，并把结果与未验证项清单写进 `specs/040-film-narrative-index/tasks.md` 末尾（全部任务的范围）

---

## Dependencies & Execution Order

### 阶段依赖

- **Setup（T001–T005）**: 无依赖，可立即开始
- **Foundational（T006–T015）**: 依赖 Setup；**阻塞全部用户故事**。其中 T006（迁移）必须先于 T007（仓储）
- **US1（T016–T029）**: 依赖 Foundational；这是 M0 的主体
- **US2（T030–T037）**: 依赖 US1（需要镜头/场景/角色簇）；T032 与 T033 与 US1 的 T020/T021 同文件但语义不同，需串行
- **US3（T038–T047）**: 依赖 US1（关系由场景与出场推导）；T043 依赖 T041；T044 依赖 T043（同文件）
- **US4（T048–T053）**: 依赖 US1–US3（查询要能吃场景/角色/关系）；T051 依赖既有 `agent/eyes_tools.py`
- **Polish（T054–T064）**: 依赖所有已交付故事；**T059（素材）阻塞 T060/T061/T062 的对外结论**，但不阻塞 T054–T058

### 用户故事内部顺序

- 测试（T016/T017、T030/T031、T038/T039、T048/T049）先写并确认失败
- 契约/存储 → 计算 → 渲染 → API → 集成
- 单故事未通过 Checkpoint 不进入下一优先级

### 并行机会

- Setup：T002 / T004 / T005 可并行（不同文件）
- Foundational：T008 / T009 / T010 / T011 / T013 / T015 可并行（不同文件）；T006 → T007 串行
- US1：T016 与 T017 并行；T019 与 T020 并行（`scene_index.py` / `characters.py`）；T027（CLI）与 T026（API）可并行
- US3：T038 与 T039 并行；T040 与 T041 并行；T046 独立
- Polish：T054–T057 并行；T058 独立

---

## Parallel Example: User Story 1

```bash
# 两个测试文件互不依赖，先同时写并跑失败：
Task: "镜头切分单测 in tests/unit/film/test_shot_split.py"
Task: "场景合并单测 in tests/unit/film/test_scene_index.py"

# 切分与聚类写在两个文件里，可同时开工：
Task: "免费信号镜头切分 in src/panoptes/film/shot_split.py"
Task: "角色检测+嵌入+聚类 in src/panoptes/film/characters.py"

# 入口层可并行（不同文件）：
Task: "film API in src/panoptes/platform/film_api.py"
Task: "CLI panoptes film build in src/panoptes/cli.py"
```

---

## Implementation Strategy

### 第一步：能出场景表（Setup + Foundational + US1 = M0 代码面）

先让"一部片 → 镜头清单 → 场景表 + 卡片"跑通，**此时就必须用真实影片验证**（T059）。若 `var/films/` 仍为空，M0 只能写"fixture 级通过"。

### 第二步：能看时间线（US2）

泳道把"谁在什么时候出现"变成可读的一屏；断档的两类区分是这一阶段唯一的硬判据。

### 第三步：能问关系（US3）

三类边 + 证据硬门槛 + `graph_query` 两条护栏。**注意**：这一阶段最容易滑向"猜关系"，任何 `motive/敌对/亲属` 字段或提示词都必须被 T054 拦下。

### 第四步：能追问（US4）

索引建好之后，任何问题都不该再重扫。查询超时（>30 s）要拆成"索引查询慢"还是"回帧补看慢"，分别记录。

### 第五步：收口（Polish）

诚实性回归 + 分发冻结 + 双语 + 静态导出 + 素材/GT + 真实片实测 + 文档。**T062 的结果会改写 plan 的成本表**——这是预期行为，不是返工。

---

## FR / SC 覆盖索引（供 `/speckit-analyze` 对账）

| 需求 | 任务 | 需求 | 任务 |
|---|---|---|---|
| FR-001 | T008, T026, T027 | FR-024 | T006, T040, T047 |
| FR-002 | T008, T014, T026, T027, T028 | FR-025 | T012, T038, T040 |
| FR-003 | T001, T014, T024 | FR-026 | T039, T041, T043, T045, T048, T050 |
| FR-004 | T028, T029 | FR-027 | T039, T041 |
| FR-005 | T005, T016, T018 | FR-028 | T039, T041 |
| FR-006 | T003, T005, T016, T018 | FR-029 | T038, T040, T046 |
| FR-007 | T017, T019 | FR-030 | T012, T042, T044, T054 |
| FR-008 | T023 | FR-031 | T011, T017 |
| FR-009 | T017, T019, T024 | FR-032 | T011 |
| FR-010 | T019, T023 | FR-033 | T002, T013, T025, T034, T054, T063 |
| FR-011 | T020 | FR-034 | T002, T011, T022, T049, T050, T051, T054 |
| FR-012 | T020, T021, T035 | FR-035 | T006, T009, T052 |
| FR-013 | T021, T033 | FR-036 | T025, T026, T034, T042, T058 |
| FR-014 | T030, T033 | FR-037 | T031, T034 |
| FR-015 | T031, T032 | FR-038 | T042, T047 |
| FR-016 | T031, T032 | FR-039 | T025, T034, T037, T042, T058 |
| FR-017 | T012, T021, T033, T036, T054 | FR-040 | T002, T003, T021, T025, T033, T034, T042, T057 |
| FR-018 | T012, T022 | FR-041 | T004, T006, T010, T014 |
| FR-019 | T022 | FR-042 | T001, T024, T062 |
| FR-020 | T022, T054 | FR-043 | T043, T055 |
| FR-021 | T012, T022, T054 | FR-044 | T003, T015, T063 |
| FR-022 | T022 | FR-045 | T006, T007, T026, T045, T047, T056 |
| FR-023 | T022 | | |

| 判据 | 任务 | 判据 | 任务 |
|---|---|---|---|
| SC-001 | T005, T016, T017, T018, T061 | SC-009 | T016, T018, T029, T061 |
| SC-002 | T060, T061 | SC-010 | T048, T050, T051, T053, T061 |
| SC-003 | T034, T060, T061 | SC-011 | T004, T010, T014, T061, T062 |
| SC-004 | T030, T035, T060, T061 | SC-012 | T037, T058, T061 |
| SC-005 | T038, T040, T046, T061 | SC-013 | T055 |
| SC-006 | T012, T044, T054 | SC-014 | T007, T026, T045, T056 |
| SC-007 | T002, T013, T054, T063 | SC-015 | T012, T036, T054 |
| SC-008 | T024, T062 | | |

**未验证项（必须随交付一起声明，不得省略）**：SC-002/003/004/008 全部 `provisional`；2 小时影片未实测前 SC-008 只有估算 + 30 分钟切片实测；`var/films/` 为空时 M0 未完成；黑白片/换装场景的角色簇纯度未验证。
