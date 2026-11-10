# Tasks: 通用勘查体（033）

**Input**: `spec.md` + `plan.md` + `design.md`

**格式**: `[ID] [P?] [Story] 描述`
- `[P]` = 不同文件、无未完成依赖，可并行；
- `[X]` = 已完成（Phase 0 的 P0 修复已在 2026-11-10 落地，见 `docs/upgrade-v2/PROGRESS-2026-11-10.md`）。

**范围**：P1–P9。Phase 0 只列已完成项，作为后续阶段的既成前提；不重复列 032 的 106 项。

**Phase 10（2026-11-10 `/speckit-analyze` 后补口）**：T099–T112，按 spec 的
US1 / US6 / US8 / Polish 分组；新增任务严格使用 `- [ ] T### [P?] [US#] 描述 + 文件路径`，
既有 Phase 0–9 的 `[X]` 是仓库的完成标记。

---

## Phase 0 · 既成前提（2026-11-10 已完成）

- [X] T001 冻结基线：109 项脏改动按主题分 8 组提交；写 `docs/upgrade-v2/BASELINE-2026-11-10.md`（HEAD/模型档位/prompt/测试结果）
- [X] T002 90 秒证据入库：`docs/upgrade-v2/evidence/90s/`（report zh/en、run_log、calls、progress、events、README）+ `scripts/check_90s_evidence.sh`
- [X] T003 批准宪法 v1.3.0（原则 X/XI/XII + VII 阶段门面 + 迁移计划）；同步 042 与 AGENTS.md
- [X] T004 P0-4 validity 门禁：`pipeline/contact_status.py`、taxonomy/报告归一、`quality_gates.body_ready`、`EXIT_INVALID_EVIDENCE=8`
- [X] T005 P0-1 动作归一化：`agent/loop/normalize.py`（roi/question/frames/query/note/from_span），校验后下发端口形态
- [X] T006 P0-2 检索接线：`service._index_port` 注入 `SegmentIndexAdapter`，`plan.index_port=ready|missing`
- [X] T007 P0-8/P0-5 revise 绑定本次观察；planner provenance；fallback 步骤与局限披露
- [X] T008 P0-3 覆盖六分区：`coverage.py` 五可写 + unknown；`sampled(density)`；`failed_history`；`is_negative_ready`；契约扩展 + 032 修订记录
- [X] T009 F0 时基：`units.py` / `timebase.py`（整数微秒、VFR PTS、指纹、漂移）
- [X] T010 F0 区间代数：`intervals.py`（Allen 13 关系、并/差/补、平账）
- [X] T011 V25 迁移：`timebases`（fps 有理数/PTS/指纹）与 `spatial_assertions`（SRID 必填、CHECK）
- [X] T012 回归：90 秒 6 条、覆盖属性测试 300 组、时基/区间 500 组、契约与集成全绿

**Phase 0 未完成、并入下方阶段**：P0-6 成本账本（T017）、P0-7 作业化（T018）。

---

## Phase 1 · 看齐与接线（P1，W4–W7）

**Goal**：让 Agent 的"手"长齐——目录可查、测量可用、读字可读、ASR 可插拔；能力目录成为唯一真相。

### 1A 能力目录与冻结基线

- [X] T013 [P] 能力目录投影 `agent/loop/catalogue.py`：op/层/成本量纲/覆盖语义/失效条件/状态/缺失原因（FR-006/007/008）
- [X] T014 [P] 登记 `contracts/dispatch-baseline.json`：`core.handle_turn` 路径段、`planning.select_ladder`、关键词表的归一化 AST 指纹（FR-001..005）
- [X] T015 [P] 分发零增长测试：注册 read_text / track / reference **三领域**各一项能力后 `combined` 指纹不变、目录各出现条目；用例 `tests/unit/test_dispatch_zero_growth.py`（SC-001，FR-013）
- [X] T016 能力缺失结构化缺口：`loop/gaps.py`（missing_op/port/knowledge + alternatives，双语）+ `service._catalog_fallback_plan()` 写入 `plan.capability_gap`（经 `/api/investigations` 返回）；`op_not_wired()` 复用 registry 唯一真相源；`tests/unit/test_loop_gaps.py` 4 条（FR-008/009，宪法 IX）

### 1B 成本与作业（P0-6 / P0-7）

- [X] T017 [P] `agent/loop/cost.py` 成本账本 + planner/synthesis/observation 全量入账（原计划 `llm/invocation.py` 收敛到此）：make_plan/next_action/revise/vision/verifier/synthesis/merge/tool 全写 `CostEntry`；`run.used=Σ`；失败/迟到标状态（FR；SC-012）
- [X] T018 [P] `tests/unit/test_cost_ledger.py` + `test_planner_cost.py`：与 `evidence/90s/calls.jsonl` 的 57 条/133,777 token 逐笔对账；未知不得写 0
- [X] T019 `agent/jobs/runner.py`：受理即持久化 queued run，202；worker lease；每步同事务写 observation/coverage/cost/snapshot/outbox（FR-053/055/057）
- [X] T020 取消/恢复端点与 202 受理（受理持久化见 T019）；SSE 只留后端契约：仅显式 `Accept: text/event-stream` 开流，快照 JSON 兜底；**前端 EventSource 接线见 T112（已完成）**
- [X] T021 取消 token：decide/tool/merge/verify/answer 各阶段可中断；迟到响应不改已取消状态（FR-056）
- [X] T022 `tests/unit/test_job_runner.py` + 集成 async 轮询：5 阶段 kill/cancel/重启；观察/成本/事件无重复

### 1C BUILD 目录 v1

- [X] T023 [P] `catalog/stages.py`：幂等键 `(content_hash, stage, stage_version, params_hash, upstream_hash)`；断点续跑；`should_run`（ready+同键跳过 / failed 重试 / stale 重跑）；`run_stage` 失败必落 failed 并留 error；`tests/unit/test_catalog_stages.py`
- [X] T024 [P] `catalog/store.py`：`CatalogStore` 原子写（tmp+replace）、`catalog_version`、逐 stage 状态、质量报告、coverage；坏 JSON 抛错不覆盖；`tests/unit/test_catalog_store.py`
- [X] T025 [P] `catalog/quality.py`：时基漂移 <1 帧、镜头覆盖 100%、轨迹连续率、OCR 置信中位数 + `gate()`（任一 fail 即失败，双语）；`tests/unit/test_catalog_quality.py`
- [X] T026 [P] 时基 stage：`catalog/timebase_stage.py` 复用 `timebase.TimeBase`（有理 fps）；漂移 <1 帧质量门；`write_timebase_row()` 写 V25 `timebases`（`ON CONFLICT DO NOTHING`，幂等）；无 PTS 时声明恒定帧率、不称 VFR；`tests/unit/test_catalog_build_stages.py` 覆盖
- [X] T027 [P] 分镜 stage：`catalog/shots_stage.py` 复用 `film.probe.detect_shots`；镜头覆盖 100% 质量门；空镜头/异常必 failed；`tests/unit/test_catalog_build_stages.py` 覆盖
- [X] T028 [P] 检测+跟踪 stage：`catalog/detect_stage.py` 分块 2fps 全画幅 YOLOX 检测 + 块内 `track_window`；块边界显式 `chunk_boundary` break（不做跨块拼接）；产物 `tracks.json`；检测覆盖 100% + 轨迹连续率 ≥0.5；缺权重/检测异常 → failed；15 条测试
- [X] T029 [P] 嵌入 stage：`catalog/embed_stage.py` 复用 004 `index_video_now`（抽帧→语义编码→`index_records/index_vectors`）；产物登记 expected/indexed/embedder/sample_fps；`indexed==expected` 质量门；编码器失败/无帧 → failed；5 条测试。索引代际仍由 004 `index_generations` 维护，目录不复制向量
- [X] T030 [P] OCR stage：`catalog/ocr_stage.py` 抽样帧 → `read_text_batch`（可注入 frames_fn/ocr_fn/describer）；单帧失败不丢整批；覆盖不足或失败 >30% → failed；无视觉档案 → `vision_unavailable` 不写 ready；`tests/unit/test_catalog_ocr_stage.py` 6 条
- [X] T031 [P] ASR stage（ASR-0 已获用户批准，2026-11-10）：`agent/loop/asr.py` 可插拔后端（`PANOPTES_ASR_BACKEND`/`register_backend`）+ `catalog/asr_stage.py`（片段级时间戳 + covered_s/duration_s）；无后端/权重 → `asr_backend_missing/asr_unavailable` failed，`no_speech`/0 段 → `asr_no_speech_source` failed；`asr_faster_whisper.py` 适配器（词级时间戳并入片段；缺依赖/失败→unavailable）；7+4 条测试。**本机未装 faster-whisper/未下载权重：真实转写未跑**
- [X] T032 目录查询工具：`catalog/query.py`（`summary`/`timeline_query`/`skim`/`graph_query`）读 `ArtifactStore`；缺产物 → `catalog_missing`/`shots_missing`/`no_text_index`/`no_graph_artifact`，不用空结果冒充“没有”；结果带理由与 `coverage_level=indexed`；31 条测试
- [X] T033 `ready_for(goal)`：`catalog/ready.py` 按目标声明所需 stage（locate/timeline/measure/count/read_text/speech/reference）；缺 stage 返回 missing + 双语提示 + `direct_pass` 替代路径，**不静默 direct**；未知 goal 抛 ValueError（FR-049）
- [X] T034 前端/接口：`GET /api/catalog/{video_id}/coverage|quality`（只读、双语）；租户+属主 404 同形；目录损坏 409 `catalog_corrupt` 不折成空目录；`/api/catalog/goals` 列出可查询目标；`tests/contract/test_catalog_api.py` 6 条

### 1D 工具接线

- [X] T035 [P] `measure` 唯一口径：`tools/measure.py` 以 `signals/gap_scan.scan_gap` 为唯一主子（`METHOD_OWNER`/`METHOD` 常量），框间距只进 `cross_check`；像素扫描退化且框重叠 → `invalid(box_overlap_unverified)`，不报接触；18 条测试。**`RealPorts.measure` 未接，运行时仍 unavailable（T113）**（FR-014/015/016）
- [X] T036 [P] `track`：`tools/track.py` 窗口建轨（复用 `perception/mot`），断档/窗口末/场景切换出 break，合并只给建议、跨切进 `merge_rejected`；无检测器 → `available=False` + 双语原因；14 条测试。**`RealPorts.track` 未接（T113）**（FR-017/018）
- [X] T037 [P] `read_text`：`tools/read_text.py` 批量窗口 OCR（`ocr_fn` 注入），单窗失败不影响其他窗，三档 readability；无后端 → `available=False`；12 条测试。**`RealPorts.read_text` 未接（T113）**（FR-019/020）
- [X] T038 [P] `search_speech`：`loop/speech.py` 可插拔后端（`register_backend` / `PANOPTES_SPEECH_BACKEND=module:fn`）；无后端 → `speech_backend_missing` 双语“不等于没有相关语音”；0 命中只报覆盖范围；后端异常 → `speech_backend_failed`；`tests/unit/test_speech_port.py` 5 条。**内置 ASR 仍未交付（P2 ASR-0/1）**（FR-022）
- [X] T039 `measure` 覆盖语义：`tools/measure.coverage_partition/coverage_delta`（valid+≥2fps → measured，否则 failed 带原因，半覆盖按采样点切段）；**loop 覆盖写入随 T113 接线**
- [X] T040 测试：`tests/unit/test_tool_measure_owner.py`（主子 gap_scan vs geometry/p4/features 参考实现；框重叠≠接触）+ `tests/unit/test_track_identity.py`（断档/场景切换/无检测器）；17 条

### 1E 否定闸门与回归

- [X] T041 `scan` 抽样密度声明进答案：`coverage.sampled_density()` + `describe()` 追加“N 帧 / M 秒 / D fps”；`_finish` 把覆盖声明写进 limitations；抽样段否定措辞按最低证据等级订正（FR-102..107，SC-025/027）
- [X] T042 `tests/integration/test_negation_gate.py`：四类反例（40 分钟 12 帧 / indexed-only / ROI 半覆盖 / 无效测量）走账本→claim→answer 全链；**合成状态，非真实 40 分钟视频**
- [X] T043 `tests/property/test_coverage_partition.py` 扩到 **1000 组** + `sampled→inspected→measured` 升级序列（只升不降、不重复计时）

### 1F P1 增量（复核报告采纳）

- [X] T091 帧缓存 v0：`media/frame_cache.py` + `frames.extract` / `roi_focus.extract_focus_frames` 接入；key = 文件指纹 + 参数；空/失败不缓存
- [X] T092 citation 真解析：`reasoning/citations.frame_accessible`；`compose/core/composer/event_v4` 去掉恒 True；`citation_rate` 可证伪
- [X] T093 P0-5 聊天层三态：`legacy / shadow / investigation_only` + requested/actual/reason + CI 禁静默回退
- [X] T094 能力目录与分发基线测试：`tests/unit/test_capability_catalogue.py`、`test_dispatch_baseline.py`
- [X] T095 `panoptes doctor agent`：`agent/doctor.py` + 四态输出（网关/SSRF/视觉/权重/索引/缓存/检索桩/ASR/内核开关）
- [X] T096 四条 T-* 真实对话验收（2026-11-10 真实网关实跑）：回合（A3 确认后任务 161.6s/24 calls/56,593+1,747 tokens）、铁路（A2 答出轨道人员+zoom 10.03–11.86s）、电影（film ask `ok=true` 带 4 citations，明确说索引没有）、多视频（A4 确认后 dossier 重复事件/无子执行，**验收结论=不通过**）；证据 `docs/upgrade-v2/evidence/acceptance/README.md`
- [X] T097 聊天接续（提前到 P1）：V27 `investigations.conversation_id` + `store.load_latest` + `loop/fingerprint.py` 七项指纹判定；`_investigation_reply` 传 `initial_state` 并在 `plan.inheritance` 声明 inherited/refused 与原因；**不继承预算与推理链**（余额投影留 T058）
- [X] T098 聊天长任务 202：`investigation_only` + 单视频 ≥ `investigation_chat_async_threshold_s`（默认 0=关闭）时立即 202，返回 `job_id/investigation_id`；后台 `jobs.run_job`，成功/失败/取消都回写助手消息（失败写“不等于没有异常”）；`conversation_id` 经 job params 传入 `run_once`（接续可用）；`tests/contract/test_chat_investigation_async.py` 2 条

**Checkpoint（G2）**：30 分钟视频"X 在哪"<10s 零 VLM；任意 1 秒有覆盖等级；BUILD ≤15 分钟；质量门失败即 stage 失败。

---

## Phase 2 · 追（P2，W8–W11）

**Goal**：跨时问题有载体——目标模板、时间线、持有/交接、实例台账；计数与时长从台账回答。

- [X] T044 [P] `agent/loop/timeline.py`：六态状态机（appearing/visible/occluded/offscreen/reappeared/lost），迁移带 t/evidence/confidence/source；occluded/offscreen/reappeared 强制 inferred 且降置信；合并保留 before/after 审计、不静默拼接；11 条测试
- [X] T045 [P] `agent/loop/ledger.py`：Holding/Handover/Instance/InstanceLedger；无 measurement 判据不计数（只候选）；unknown_holder + 候选；合并/拆分保留 ordinal_map；时长上下界 ±3s；16 条测试
- [X] T046 [P] `agent/tools/target.py`：TargetTemplate（image/text/clip + 外观特征/置信/属性）；match 只给候选+分数+理由，不断言“就是它”；无 embedder/索引 → 结构化 unavailable；23 条测试
- [X] T047 物体状态迁移：`loop/object_answers` 两套口径——`object_state_transitions` 可见性六态（遮挡/离画/重出现 inferred 降置信）+ `object_interaction_states` 交互六态（静止/被接触/被持有/被移动/离开/未知，FR-035）；**被接触必须有 valid measurement**，否则 `candidate=True`+“候选接触（未测量）”，禁止写“被拿起”；持有必须给 holder/region（FR-037）；22 条测试
- [X] T048 交接事件：`object_answers.transfer_events` 从持有区间给 from/to/t/证据/置信；重叠/低置信/证据不足 → `unknown_holder=True` + 候选，不硬断身份；双语措辞
- [X] T049 实例台账：`object_answers.count_answer` 仅全部实例 valid measurement 才给数字；否则 count=None + candidates + missing_measurement + ordinal_map + 实例清单
- [X] T050 时长：`object_answers.duration_answer` 给 at_least/at_most ±3s、进入/离开、分段；多段 contiguous=False 并声明“不连续”
- [X] T051 `agent/tools/trace.py`：复合原语 skim→track→measure→focus→时间线草稿；每步记录 ok/degraded/覆盖增量，`trace_partial`/`trace_failed` 不冒充“没有”；登记 13 个原语（catalogue/registry/roles/action+state schema），execute 仅一个端口转发、无分发分支；5 条测试
- [X] T052 追溯回答：`loop/trace_answer.py` 候选时段/交接/≥2 条因果候选（每条证据+置信，`single_cause_claim=False`）/截图引用/未看声明；因果状态 supported 必须同时有证据帧与置信>0，否则 not_excluded；双语措辞
- [X] T053 `tests/e2e/test_bag_handover.py`：包的图片→候选/交接/因果/截图/未看声明（**合成轨迹/台账，非真实视频**，6 条）
- [X] T054 `tests/e2e/test_count_and_duration.py`：抽几支/摔倒几次清单、等多久上下界（合成，5 条）
- [X] T055 契约 `contracts/timeline-ledger.json`：五对象字段 + 枚举 + 约束；文件自哈希（sha256）与代码 dataclass/枚举逐字段一致；4 条测试

**Checkpoint（G3）**：包场景端到端；计数清单；时长上下界。

---

## Phase 3 · 记（P3，W12）

- [X] T056 三级记忆接续：`loop/inherit.project_inherited` 投影覆盖/观察/结论/被否证假设/待回看/未看区间/指纹；**不继承推理链与预算**，带继承/丢弃清单
- [X] T057 区间级失效：`inherit.interval_invalidation` 按七项指纹差异给出失效/降级区间与可复用区间；`resume_projection` 组合 store.load_latest + fingerprint.compare，拒绝原因双语
- [X] T058 继承投影：`inherit.project_budget(prev, settings)` 只投影余额（preset 重算 total，new run used=0）；不继承推理链/预算用量
- [X] T059 追问测试：`tests/unit/test_inherit_multi_turn.py` 3 轮 synthetic，重复取证窗口 ≤20%，“第 3 次”命中 `instance_id`（机制级证据）
- [X] T060 压缩声明：`loop/compress.py` 结论优先→时间线按实体→台账最后；每层 original/kept/dropped/理由双语；预算可配；压缩必须声明

**Checkpoint**：3 轮追问不重看；"第 3 次"可命中。

---

## Phase 4 · 想（P4，W13）

- [X] T061 Verifier 角色：`roles/verifier.py` 隔离上下文（只读 claim+evidence+criteria，无工具）、≤5 条 claim、≤2 轮；supported/unsupported/undecidable + 理由 + evidence ids；假 claim 不得 confirmed（19 条测试）
- [X] T062 三套词表唯一映射：`loop/verdict_map.py` confirmed/suspected/unreviewed ↔ supported/unsupported/undecidable ↔ 031 `VerdictStatus`；双向校验、未知值报错（9 条测试）
- [X] T063 Claim 版本：`loop/claims.py` revise（revision+1、supersedes、旧记录封存不改写）/ correction（强制 basis_evidence + 双语理由）/ ClaimHistory.as_of 复现；answer claim schema 增 revision/supersedes/as_of 字段（运行时与 032 设计副本同步）；4 条测试
- [X] T064 错误定位恢复：`tests/falsification/test_error_localization_recovery.py` 20 例（错窗/错目标对/测量冲突），两次动作内恢复 ≥18——**合成用例**
- [X] T065 `tests/falsification/test_verifier_isolation.py`：20 条假 claim 经 `roles/verifier.verify_claim`（judge 可注入）100% 不进 confirmed；覆盖 supported 硬门
- [X] T066 `tests/falsification/test_stale_revise.py`：旧观察+失败动作不得修订当前目标；断言拒绝/降级（合成）

**Checkpoint（G4）**：复核独立；错误定位恢复；无支撑否定=0。

---

## Phase 5 · 并行（P5，W14–W15）

- [X] T067 Parent/Child Run：`loop/multisource.py` 每源独立 budget/coverage/claims/verifier_ref；父成本=Σchildren+merge+review 分列（缺测轴 None 不写 0）；12 条测试
- [X] T068 三态 merge：agree/conflict/insufficient_evidence；冲突并列不投票；覆盖并集（六类求和+补集）；确定性排序；14 条测试
- [X] T069 取消/恢复：cancel 传播到未完成 child；resume 不重跑 completed；child 失败进父覆盖 failed 且不抵消其它 child；12 条测试
- [X] T070 跨源时钟偏移：`loop/camera_topology.py` offset_ms+confidence；未知 offset 扩大窗；拓扑/通行时间门控；9 条测试
- [X] T071 跨源 ReID 候选：外观相似+时空可达，只输出候选/理由（candidate_only，不确认身份）；9 条测试
- [X] T072 `tests/e2e/test_multi_source.py`：一路命中/一路有效否定/一路损坏（合成）；三态合并、失败不抵消、两机位接力候选；8 条
- [X] T073 A4 迁移（**骨架级**）：`investigation.investigate` 改为外层 for-each + 三态合并 + dossier 视图；默认 child 执行器只读既有产物（`artifacts_only_skeleton`），**未接 `run_once` 真实执行**，因此 `execution_consistency=bypass_pending_migration` 保留并写 `migration.status=for_each_skeleton`；测试可注入合成 run_child

**Checkpoint（G5）**：三态合并正确；失败不被抵消；两机位接力。

---

## Phase 6 · 参照（P6，W16）

- [X] T074 参照基线口径：`loop/baseline.build_baseline` 强制四口径（机位/场景/时段/密度）+ 样本数 + 适用范围；缺一即 ValueError
- [X] T075 差异提示：`baseline.compare_flow` 检索→口径校验→measure→focus；不可比/样本不足时**短路**，不进入测量与细看，只写“无法建立可比基线”
- [X] T076 只写差异提示：`difference_hints` 仅输出方向/z/均值方差；`assert_hint_only` 拒绝“异常/违章/事故”等定性词（发布门禁）
- [X] T077 测试：`tests/unit/test_baseline.py` 8 条——可比/口径不匹配/样本不足三组 + 短路与顺序 + 措辞门禁

---

## Phase 7 · 学（P7，W17）

- [X] T078 三队列：`loop/learning.py` negative_memory/conflict/criterion_suggestion；propose 只登记 `pending_review`，不自动生效；未知队列拒绝
- [X] T079 人审+版本+范围+回滚：approve/disable/rollback 全留痕；每次状态变化 version+1，`rollback_pointer` 指回上一版；停用即回出厂（active() 不返回），历史不删
- [X] T080 记忆出处：`REQUIRED_PROVENANCE`（run_id/investigation_id/evidence_ids/version）缺一即 LearningError；case 带 claim_ids（只读引用）
- [X] T081 测试：`tests/unit/test_learning_queues.py` 6 条——未审批不生效/启用停用回滚三次/历史 Claim 不被改写/出处必填

---

## Phase 8 · 拆分发（P8，W17）

- [X] T082 S1：`loop/dispatch.py` 影子层（TurnContext/Projection/RunPlan + 11 类不一致分类）；960 条合成影子用例 A0–A4 一致率 100%；纯函数、不 import core，**未接线**
- [X] T083 S2：`loop/pipeline_tool.py` `plan_pipeline`：包/能力/预算/任务关联校验 + cost_hint + requires_confirmation；不可执行返回 capability_gap（双语）；库层，未接 A3 入口
- [X] T084 S3：`loop/merge_paths.py` `merged_path`：direct/retrieval/observe 三路径 + 缺槽/降级原因；库层，未替换 core
- [X] T085 S4：A4 外层 for-each + 三态 merge + dossier 降级为输出格式（由 T073 骨架实现：`investigation.investigate` 每视频一条 ChildRun、父 merge、dossier 只读输出）；**真实单视频执行器仍未接**（默认 artifacts_only_skeleton，与 T073 同一缺口）
- [X] T086 产物零差异（**影子口径**）：`scripts/dispatch_compare.py` 对 14 条真实对话做 level 对比，**14/14 一致**；**已接运行时影子** `agent_api._attach_dispatch_shadow`（每条聊天写 `dispatch_shadow`、`applied=false`），3 条真实对话 A0/A2/A3 全 match；dispatch 未替换 `core.handle_turn`，产物不变，`level` 仍为展示标签；对比补了“无索引 T2→A2”规则；证据 `dispatch-compare` + `shadow-runtime` JSON
- [X] T087 分发分支只减不增：`test_dispatch_branch_growth.py` 冻结指纹 9be3dfe98c5fed2b + 分支/分发调用上限 + 目标模块集合冻结；注入分支/加词即失败

---

## Phase 9 · 消融与知识回流（P9，持续）

- [X] T088 消融：`scripts/run_ablation.py` 三组机制级对照（固定窗口 vs 动态规划 / 无记忆 vs 时间线 / 无复核 vs 复核门），3 次中位数/方差；产物 `benchmarks/ablation-2026-11.json`（mode=mechanism，gateway_calls=0）；`--real` 未跑 → `ablation-2026-11.real.json status=blocked`（需网关）
- [X] T089 发布文案门禁：`scripts/check_claims.py`（无消融引用不许“更快/更准/faster/more accurate”）+ `scripts/claims_allowlist.txt`（历史研究/设计稿，逐文件理由）；`--check --allowlist` 当前仓库 0 违规
- [X] T090 文档：`validation.md` 追加“消融与发布口径”（实测=机制级、未测=真实模型/视频、口径限定）；`PROGRESS` 追加 Round 25

---

## Phase 10 · 分析缺口补口（`/speckit-analyze` 2026-11-10）

**Purpose**：把 analyze 报出的"有 MUST、无任务"缺口落成可执行任务。编号从 T099 起；
Phase 0–9 的 `[X]` 是仓库既有完成标记，本节新增任务一律用
`- [ ] T### [P?] [US#] 描述 + 文件路径` 格式。

### 10A · US1 加能力不改分发

- [X] T099 [P] [US1] 登记能力目录契约 `specs/033-agent-capability-system/contracts/capability-catalog.json`（op/层/成本量纲/覆盖语义/失效条件/状态/缺失原因），并加 `tests/unit/test_capability_contract.py` 断言 `agent/loop/catalogue.py::catalog()` 的投影与契约逐字段一致（FR-006/007/008）
- [X] T100 [US1] 032 修订记录：`specs/032-analyst-agent-core/revisions/2026-11-09-primitive-13-and-claim-triplet.md` 已提交（原语 12→13 + claim 三元组）；**三处同步（action schema 枚举/角色子集/`agent/loop/catalogue.py`）并入 T051 的 DoD**，不得先行声明 `trace` 可用（FR-111）
- [X] T101 [P] [US1] 知识单元契约：`src/panoptes/agent/knowledge/units.py` + `contracts/knowledge-unit.json`（id/版本/生效范围/停用状态/正文哈希）；`tests/unit/test_knowledge_units.py` 断言注入只进提示与策略参数、不改分发指纹（FR-090/091/094）
- [X] T102 [US1] 知识注入裁剪与回滚：`src/panoptes/agent/knowledge/inject.py` 长度上限 + `Injection.declaration()/note(lang)` 裁剪声明 API；`disable/rollback` 回到出厂（含持久化历史）；测试并入 `tests/unit/test_knowledge_injection.py` 13 条。**轨迹/回答接线待首个真实知识单元（P7）**，当前不假装已注入（FR-092/093）
- [X] T112 [US1] 进度 SSE 前端接线：前端 EventSource 已在 011/012 落地（`web/app/reasoning-workbench.js` connect() 自动带 `Accept: text/event-stream`）；本轮补契约验证：普通 Accept 回 JSON 快照 + EventSource 静态接线断言（`tests/contract/test_chat_api.py` 2 条），关闭 T020 遗留

### 10A2 · US1 工具端口接线（T035–T037 的运行时半边）

- [X] T113 [US1] `RealPorts.{measure,track,read_text}` 已接 `tools/*`：measure 抽帧+检测→`measure_window`（两标签，缺一即 `entities_required`）；track 检测→`track_window`（`entity_id` 无登记表时拒绝，改用 `classes`）；read_text 经 `VisionDescriber` 读字；三者缺依赖返回 `unavailable` 双语原因。`registry.STATUS` 翻为 `degraded` 且 `describe()` 对非 ready 给 note；集成断言更新；`tests/unit/test_ports_wired.py` 9 条。**运行时仍需检测权重/视觉档案**；T096 仍受真实网关与真实对话素材约束。

### 10B · US6 多视频

- [X] T103 [US6] A4 过渡标注：`investigation.investigate` dossier 与 `/api/agent/chat` A4 响应写 `execution_consistency="bypass_pending_migration"` + 双语 note；4 条契约测试；T073 完成前一直保留
- [X] T114 [US6] A4 真实子执行器（FR-076a）：`investigation.investigate` 接受真实 `run_child` + `executor_name=video_agent_loop`，每个视频调用与单视频相同的 Video Agent Loop，落独立覆盖/工具轨迹/未看/成本/未知态 claim；`core.handle_turn` 多视频默认走 A4 外层 for-each（不再停在待确认计划）；只读产物回退保留 `bypass_pending_migration`。证据：`docs/upgrade-v2/evidence/acceptance/T-20261110-03/`（T-multi 两 child 各 5 条工具轨迹，A4 `a4_for_each`，`unified_video_loop`；分发指纹保持 `80c45d79c6392f61`）。
- [X] T115 [US6] T-multi 真实轨迹 + 回归（FR-076a/FR-080/FR-082）：两段同路口视频自然语言目标一次执行出真实 child 轨迹、统一时间线、候选关联、合并三态与未看区间；T-road/T-rail/T-film 仍为默认 agent_loop；完整 unit+contract+property pytest 日志 exit 0；证据目录 `docs/upgrade-v2/evidence/acceptance/T-20261110-03/`。证据：`docs/upgrade-v2/evidence/acceptance/T-20261110-03/`（multi/road/rail/film 四条 `result=passed`；完整 pytest `2667 passed, 2 skipped`，exit 0，日志 `pytest-final.log`）。

### 10C · US8 越用越快、但可审计

- [X] T104 [US8] 跨视频记忆检索：`agent/memory_recall.py` + `GET /api/agent/memory/search`（只读、租户+属主隔离）；事件/实体/时间线/负结论四类；默认 settings→004 embedder 语义重排，缺 embedder 显式 `degraded=lexical_only`；空查询/0 命中都声明“未命中不等于不存在”；7+2 条测试（FR-059）
- [X] T105 [US8] 记忆出处与撤回传播：`agent/memory_provenance.py` + V28 `memory_withdrawals`；`validate_source` 三项缺一不落库；撤回 append-only、幂等、检索侧 NOT EXISTS 过滤；传播要求列明（检索已过滤/报告需重渲染/需重跑），不伪造历史报告已更新（FR-060/061）
- [X] T106 [US8] 按能力成本报表：`cost.by_capability()` + `GET /api/investigations/{id}/cost`（只读、租户+属主 404 同形、双语、无账本不编数字）；测试覆盖聚合与端到端
- [X] T107 [P] [US8] 能力独立开关：`catalogue.enabled/disabled_ops` 读 `PANOPTES_CAP_<OP>`（0/false/off）；关闭能力 `blocked_by` 明确；开/关/非法值 10 条测试

### 10D · Polish（跨故事门禁）

- [X] T108 [P] 性能基准：`scripts/bench_60s.py` 同素材同配置跑 3 次取中位数并写 `docs/upgrade-v2/benchmarks/2026-11.md` + json；本机已跑 48s 视频/model=off（median 0.013s）。**改造前基线缺失，SC-016 仍未判定**，观测值不得当通过证据
- [X] T109 [P] 双语文案门禁：`scripts/check_i18n.py` 校验 `STRINGS`（508 keys，tuple 形态）+ 17 个 `*_ZH/*_EN` 成对表（75 keys），空串/结构不符即缺失，`--check` 非零；本机实跑 missing=0（pairs_checked=1166）（FR-100，SC-011）
- [X] T110 抽检协议：`docs/upgrade-v2/spotcheck-protocol.md` + `scripts/spotcheck.py`（确定性分层抽样/seed、样本表、判定人、结果 JSON；未测/不可审计不计通过），覆盖 SC-021/023/024/025/027。**五类 SC 尚无真实 cases/人工判定，仍为未测**（FR-105）
- [X] T111 [P] 文档同步：`plan.md` Storage 增 V26/V27；`spec.md` 素材缺口假设改为"040 电影可用于长视频场景"；`tasks.md` T031 标 ASR-0 前置（口径修正，无 FR）

---

## Dependencies & Execution Order

- **Phase 0** 已完成；P0-6（T017/T018）与 P0-7（T019–T022）并入 P1，且 T017 必须先于任何多角色调用。
- **P1**：1A/1B/1C 可并行（不同文件）；1D 依赖 T035 口径收敛；1E 依赖 T008（已完成）。
- **P2** 依赖 P1 的 `measure` 与目录；T051 是 T044–T050 的复合层。
- **P3** 依赖 P2 的时间线/台账。
- **P4** 依赖 P1 的答案闸门与 P2 的证据形态。
- **P5** 依赖 P4 的复核与 P2 的实体模型；A4 迁移在 G5 后。
- **P6/P7** 依赖 P5 的合并口径。
- **P8** 依赖 P1–P7 的产物稳定；每步只减分支。
- **P9** 与所有阶段并行，但对外口径必须等消融。
- **Phase 10（缺口补口）**：T099/T101/T107/T108/T109/T111 可并行；T100 必须先于 T051；
  T104→T105 有先后（先检索、再撤回传播）；T106 依赖 T017；T112 依赖 T020；T103 先于 T073；T113 是 T096 的前置，依赖 T035–T037 的适配层（已完成）。

## Parallel Example（P1 第一周）

```text
T013 能力目录 + T014 分发基线 + T017 成本 wrapper + T019 作业 runner
T023 catalog stages + T026 时基 stage + T027 分镜 stage + T028 检测跟踪 stage
T035 measure 收敛 + T036 track + T037 read_text
```

## Implementation Strategy

1. **先真实**：T017/T018/T019–T022 把成本与作业语义补齐，再谈目录；
2. **再目录**：T023–T034 让"查"先于"看"；
3. **再追**：T044–T055 把跨时问题变成台账查询；
4. **后拆分发**：T082–T087 等产物稳定后一次性收口。

**不得**：以 fixture 通过宣称真实效果；无 GT 时写"更快/更准"；把 `run_pipeline` 当默认路径。

---

## FR / SC 覆盖索引（供 `/speckit-analyze` 对账）

| 主题 | FR（逐个） | 承接任务 |
|---|---|---|
| 判据与架构 | FR-001, FR-002, FR-003, FR-004, FR-005, FR-006, FR-007, FR-008, FR-009, FR-010, FR-011, FR-012, FR-013 | T013–T016, T041–T043, T082–T087, T099, T100 |
| 看（感知） | FR-014, FR-015, FR-016, FR-017, FR-018, FR-019, FR-020, FR-021, FR-022, FR-023, FR-024, FR-025, FR-026, FR-027, FR-028 | T035–T040, T041–T043, T058 |
| 追（跨时） | FR-029, FR-030, FR-031, FR-032, FR-033, FR-034, FR-035, FR-036, FR-037, FR-038, FR-039, FR-040, FR-041, FR-042, FR-043, FR-044, FR-045, FR-046, FR-047, FR-048, FR-049, FR-050, FR-051, FR-052 | T044–T055 |
| 记（三级记忆） | FR-053, FR-054, FR-055, FR-056, FR-057, FR-058, FR-059, FR-060, FR-061 | T056–T060, T080, T104, T105 |
| 想（复核与纠错） | FR-062, FR-063, FR-064, FR-065, FR-066 | T061–T066 |
| 学（学习闭环） | FR-067, FR-068, FR-069, FR-070, FR-071, FR-072, FR-073, FR-074, FR-075 | T078–T081 |
| 并行（多视频） | FR-076, FR-077, FR-078, FR-079, FR-080, FR-081, FR-082, FR-083 | T067–T073, T103 |
| 参照（跨视频差异） | FR-084, FR-085, FR-086, FR-087, FR-088, FR-089 | T074–T077 |
| 知识注入 | FR-090, FR-091, FR-092, FR-093, FR-094 | T101, T102 |
| 证据、成本与可观测 | FR-095, FR-096, FR-097, FR-098, FR-099, FR-100, FR-101 | T017–T022, T032, T041, T090, T106, T107, T109 |
| 抽样与否定闸门 | FR-102, FR-103, FR-104, FR-105, FR-106, FR-107, FR-108 | T041–T043, T008, T033 |
| 兼容与迁移 | FR-109, FR-110, FR-111, FR-112 | T082–T087, T013, T100 |

**SC 明细**：SC-001→T015；SC-002→T082–T087；SC-003→T059；SC-004→T061–T066；SC-005→T061–T066；SC-006→T068, T072；SC-007→T076；SC-008→T078–T081；SC-009→T041–T043；SC-010→T008, T041；SC-011→T090, T109；SC-012→T017, T018；SC-013→T082–T087；SC-014→T078–T081；SC-015→T078–T081；SC-016→T034, T090, T108；SC-017→T076, T089；SC-018→T052–T055；SC-019→T050–T055；SC-020→T049–T055；SC-021→T049–T055, T110；SC-022→T050–T055；SC-023→T059, T110；SC-024→T052, T064, T110；SC-025→T041–T043, T110；SC-026→T033, T042；SC-027→T041–T043, T110

