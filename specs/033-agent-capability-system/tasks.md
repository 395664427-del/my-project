# Tasks: 通用勘查体（033）

**Input**: `spec.md` + `plan.md` + `design.md`

**格式**: `[ID] [P?] [Story] 描述`
- `[P]` = 不同文件、无未完成依赖，可并行；
- `[X]` = 已完成（Phase 0 的 P0 修复已在 2026-11-10 落地，见 `docs/upgrade-v2/PROGRESS-2026-11-10.md`）。

**范围**：P1–P9。Phase 0 只列已完成项，作为后续阶段的既成前提；不重复列 032 的 106 项。

**Phase 10（2026-11-10 `/speckit-analyze` 后补口）**：T099–T115，按 spec 的
US1 / US6 / US8 / Polish 分组；新增任务严格使用 `- [ ] T### [P?] [US#] 描述 + 文件路径`，
既有 Phase 0–9 的 `[X]` 是仓库的完成标记。

**Phase 11（2026-11-11 `/speckit-analyze` → `/speckit-tasks` 补口）**：T116–T148，补
analyze 报出的 3 个 CRITICAL、7 个 HIGH 与可执行 MEDIUM；**不改写** Phase 0–10 的 `[X]` 历史，
新增任务一律 `- [ ]`。11F 已按 v3「一个循环、没有 A0–A4」重定义（见 Phase 12）。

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
- [X] T087 分发分支只减不增：`test_dispatch_branch_growth.py` 冻结**分发指纹**（单点登记在 `contracts/dispatch-baseline.json` 的 `combined`，不在文档里另抄一份）+ 分支/分发调用上限 + 目标模块集合冻结；注入分支/加词即失败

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

## Phase 11 · `/speckit-analyze` 缺口补口（2026-11-11，`/speckit-tasks` 生成）

**Purpose**：把 2026-11-11 analyze 报出的 3 个 CRITICAL（C1 claim 三元组 / C2 撤回进报告 /
C3 A0–A4 拆除）、7 个 HIGH（G1–G6、I1）与可执行 MEDIUM 落成任务。**只追加**：Phase 0–10 的
`[X]` 一律不改写；本阶段任务在证据落库前不得当作已验收。

### 11A · 证据与复核（C1、G1）

- [X] T116 Claim 证据三元组落地：`src/panoptes/agent/loop/transitions.py::build_claim` 增 `frames{start,end}` / `measurement{value,unit,method,validity}` / `model_quotes[]`（`measurement` 允许 `not_applicable` 并带理由）；`src/panoptes/agent/loop/claims.py` 读取旧记录置 `legacy=true` 且不得用于新正文；`specs/032-analyst-agent-core/contracts/answer.schema.json` 的 claim required 同步；`tests/unit/test_claim_triplet.py` 断言缺任一项拒绝、`not_applicable` 分支、旧记录不进正文（FR-095/FR-111，宪法 I）。**两次提交（2026-11-11）**：commit 1 = `loop/triplet.py` + `build_claim`/`answer` 闸门 + 六个调用点 + 两份 schema properties；commit 2 = schema 条件必填（`conclusion/no_anomaly` → frames+measurement，`conclusion` → model_quotes，`no_anomaly` → coverage，legacy 豁免）+ 4 条契约测试。`tests/unit + tests/contract` **2657 passed / 2 skipped**。证据见 `validation.md`「T116 证据三元组」
- [X] T117 [US5] Verifier 正文门禁接线：`src/panoptes/agent/loop/answer.py` + `src/panoptes/agent/loop/service.py` 在正文合成前调用 `roles/verifier.verify_claim`，≤5 条 claim，超出标“未复核-超出上限”且不进正文；删除“verifier 未接入”局限并输出 reviewed/unreviewed 统计；`tests/integration/test_verifier_body_gate.py`（8 条只 5 条进正文、假 claim 打回、无 verifier 时如实降级）（FR-062/064/065，SC-004）。**实现（2026-11-11）**：未新增 `loop/answer.py`（`_finish` 已是唯一收尾入口）；新增 `loop/verifier_judge.py`（真实档案 → judge + 成本）、`verifier.criteria_for_claim/apply_reviews/review_summary_lines`、`transitions.body_claims`、`agent_api` 两处正文过滤；提示版本升 `v-verifier@1.1.0`（加三元组与“无效测量不得判支持”）；`tests/unit + tests/contract` 2657 passed / 2 skipped，定向 verifier/falsification/integration 全绿，8 条只 5 条进正文。**未验证**：真实网关 judge（本轮用 fake judge 测接线，质量与延迟未测）

### 11B · 记忆撤回与学习治理（C2、G4）

- [X] T118 [US8] 撤回传播到报告与后续勘查：`src/panoptes/agent/memory_provenance.py` + `src/panoptes/agent/memory_recall.py` + 报告渲染入口（`src/panoptes/pipeline/p6_report.py` 或 `src/panoptes/agent/loop/render.py`）在撤回后过滤记录并把历史报告标 `stale` + 重渲染；`tests/contract/test_memory_withdrawal_propagation.py` 断言检索/后续勘查/报告三处均不出现（FR-061，宪法 XI）。**实现（2026-11-11）**：`platform/memory_withdraw.py`（撤回+传播+幂等）、`memory_provenance.affected_reports/mark_reports_stale`（LIKE 转义、逐版本只改 status）、`evidence/memory.list_negative_findings` 读路径过滤撤回、`POST /api/agent/memory/withdraw`（401/422/审计）；`tests/contract/test_memory_withdrawal_propagation.py` 7 条；`tests/unit + tests/contract` 2664 passed / 2 skipped。**未做**：真实重渲染（只标 stale + 写 `report.stale.json`）、前端消费该标记、任务目录扫描性能未测
- [X] T119 [US8] 负记忆跳过声明（2026-11-15）：`src/panoptes/agent/loop/service.py` 在命中负记忆并跳过区间时写“因 X 次勘查（记录 id）确认无异常，跳过 a–b s”；controller `_negative_skips` + `_memory_limitations()` 写入回答（记录 id + 区间 + “负记忆不替代本轮证据”）；`tests/unit/test_memory_skip_declaration.py` 4 条（FR-068，SC-015）
- [X] T120 [US8] 学习产物整体/租户开关（2026-11-15）：`src/panoptes/platform/config.py` 增 `PANOPTES_LEARNING_OFF`（或 tenant 级设置）+ `src/panoptes/agent/loop/learning.py::active` 短路；关闭后全量查看且回答声明“未使用历史记忆”；`learning.enabled(settings)`（env `PANOPTES_LEARNING_OFF` / `settings.learning_off`；拼错不静默关闭）+ `active_cases` 关闭时返回空；controller `_load_memory` 跳过读取并在回答声明“未使用历史记忆”；`tests/unit/test_learning_off_switch.py` 6 条（FR-069）
- [X] T121 [US8] 冲突优先与待复核入队（2026-11-15）：`src/panoptes/agent/loop/service.py` 在负记忆与本次观察冲突时采信本轮，并调用 `learning.propose(kind="conflict")` 标待复核；用户点名负记忆区间 → 本轮不跳过并记冲突；有证据时 `learning.propose(kind="conflict")` 入待复核队列，无证据记 `learning_conflict_unproven`；`tests/unit/test_memory_conflict_precedence.py` 3 条（FR-070，SC-008）

### 11C · 分发拆除与回滚（C3、G5、I4）

- [X] T122 [US1] parity 基线快照：新增 `scripts/parity_snapshot.py`（`--snapshot/--check` 两模式）生成 `var/parity/baseline-2026-11-11.json`（10 条真实对话 + 21 条 QA 的 answer 文本/三态/覆盖声明/引用）；`tests/contract/test_parity_baseline.py` 比对零差异（忽略时间戳/成本）（SC-013）。**实现（2026-11-11）**：`scripts/parity_snapshot.py`（`--snapshot/--check`，真实模型模式、单例 240s 超时、平台库只读副本 `var/parity/parity.db`、跳过 92 分钟电影用例 `a2-film-chat` 并以 `round1-q1` 补足 10 条）；基线 `specs/033-agent-capability-system/parity/baseline-2026-11-11.json`（10 对话 + 21 QA，真实 DeepSeek V4.1 Flash，0 失败）与 `var/parity/` 副本；`tests/contract/test_parity_baseline.py` 6 条（形状/无失败行/自洽/能发现回归/忽略耗时/缺增用例）。**顺手修真实缺陷**：模型写超 1000 字导致 `statement` 超契约上限 → `transitions._clip_statement` 显式截断并保留 `model_quotes` 原文（safety-01 / cross-02 复跑转绿）。`tests/unit + tests/contract` 2671 passed / 2 skipped
- [X] T123 [US1] A0–A4 拆除 cutover：`src/panoptes/agent/core.py` / `src/panoptes/agent/planning.py` 的路径分支改为 `src/panoptes/agent/loop/dispatch.py::decide`，`level` 只作展示；cutover 后跑 T122 基线零差异；`tests/unit/test_dispatch_cutover.py` 断言旧分支调用为 0、五类问题走同一入口（FR-001/FR-109，宪法 X）。**实现（2026-11-11）**：`core.handle_turn` 不再调用 `planning.select_ladder`，改为归一化 `TurnContext`（问题/视频数/显式档位/推理模式/可观察/开放探索/单视频循环候选）后调用 `loop.dispatch.dispatch()`，恒等映射回 `LadderDecision`；删除 core 内“开放问题→A2”第二条规则（dispatch 已有）；`TurnContext.agent_loop_candidate` 承载单视频循环策略。分发基线 `80c45d79…→4f1d8911…`（change_log 记录 T123 迁移，非新增能力）；分支上限 ifs 37→36 / calls 5→4。parity `--check`：**hard=0 / zero_diff=True**（10 条对话路由零差异；9 条 QA 差异为模型 planner 漂移，已改为 observational）。**偏差**：按用户决定不保留旧路由运行时开关（FR-112 未实现，登记待补）；词表仍作 TurnContext 事实输入，T125 删除
- [X] T124 [US1] 五题型同环证据：新增 `tests/integration/test_five_question_loop.py`（计数/接触/读字/差异/多视频）断言同一入口与同一循环、轨迹含工具/覆盖/未看声明，产物落 `docs/upgrade-v2/evidence/five-questions-2026-11-11/`（SC-002）。**实现（2026-11-11）**：6 条用例——四类单视频问题每轮只经 `dispatch()` 一次（测试临时计数）、`reason_codes[-1]==video_agent_loop`、`routing.executed==agent_loop`、`answer.tool_trace` 含 `scan`+该题型子工具（`detect_window`/`measure_gap_window`/`read_frame_text`/`dense_frames`）、`unseen` 非空且正文出现「未看」；第五类多视频 `dispatch.level=A4` 但执行 `a4_for_each`、两 child 同一循环且带各自工具轨迹/覆盖/未看。**边界**：`observe_agent` 用与真实 ReAct/勘查内核同形的确定性回复，**未调用真实模型**；证明的是「同一入口 + 同一契约」，不是五类问题的回答质量。证据 `docs/upgrade-v2/evidence/five-questions-2026-11-11/`（`five-questions.json` + `pytest.log` + README）
- [X] T125 [US1] 删除词表与更新待消除登记：删除 `src/panoptes/agent/core.py` 的 `_METADATA_TERMS` / `_REPORT_TERMS` / “深度分析/全流程”词表与 `planning` 对应分支，更新 `specs/033-agent-capability-system/design.md §15` 与 `contracts/dispatch-baseline.json` 的 change_log；`tests/unit/test_dispatch_branch_growth.py` 通过（FR-002，宪法 X）。**实现（2026-11-11）**：`planning.select_ladder` + `_METADATA_TERMS`/`_REPORT_TERMS`/`_is_explicit_report`/`is_metadata_question` 全部删除，`planning` 退出分发面（TARGETS/上限/基线同步）；词表唯一副本在 `loop/dispatch.py`（`METADATA_TERMS`/`REPORT_TERMS`/`DEEP_KEYWORDS` + 公开 `is_metadata_question`/`is_explicit_report`/`explicit_from_wording`），`core` 只读这里（判定点与分支数不变）。测试迁移：`test_dispatch_shadow.py`→`test_dispatch_contract.py`（oracle 已删，保留结构不变量/具名回归/纯函数纪律/分类全函数），`test_planning_deep.py`→`test_dispatch_deep.py`，`test_intent.py` 只断言意图事实。**顺带修真实缺陷**：显式深推理（`force_deep`）此前只按 `deep_reasoning` 选预算表，用户点「深度推理」但问题无深析词时会显示 2 次调用/4 帧；多视频 observe 也误用了单视频深预算。基线 `4f1d8911…→2338ef81…`（change_log 记 T125 删除，非新增能力）。`tests/unit + tests/contract` exit 0；路由相关集成 28 passed
- [X] ~~T126~~（**2026-11-11 作废，不计入**）迁移回滚开关：FR-112 已修订为"代码级回退（`git revert`）+ 可逆迁移"，不要求运行时回旧路由（用户决定）。本任务不再实施，保留编号以免引用断裂。**2026-11-11 用户决定：运行时不回旧路由**；旧路径代码保留但不可达（T125 删除），FR-112 的回滚开关记为偏差，未勾选
- [X] T127 [US1] 分发指纹单点登记：把 `tasks.md` T087、`validation.md` 的旧指纹改为引用 `contracts/dispatch-baseline.json`（当前 `combined` 值），同步 `tests/unit/test_dispatch_branch_growth.py` docstring；`scripts/dispatch_fingerprint.py --check` 通过（SC-001/I4）。**实现（2026-11-11）**：T087 的 `9be3dfe98c5fed2b`、validation.md 三处 `80c45d79…/4f1d8911…` 全部改为“以 baseline 的 `combined` 为准”；测试常量 `FROZEN_COMBINED` 注释说明它镜像 baseline、改基线必须走 `--write` + change_log。历史证据文件（`docs/upgrade-v2/evidence/acceptance/T-20261110-03/`）保留当日数值不retro-edit

### 11D · 评测与基线（G2、G3、A2）

- [X] T128 [P] GT 最小集（2026-11-15）：新建 `specs/033-agent-capability-system/gt/`（交接 4 / 重复 4 / 时长 4 / 电影 2 / 音频 2）与 `scripts/eval_033_gt.py`；每个 case 带视频/区间/期望/来源，`gt/manifest.json` 16 例（12 例 unannotated 如实登记）+ `scripts/eval_033_gt.py` + `tests/unit/test_gt_manifest.py`（宪法 VI，SC-018/021/023/024/025/027）
- [ ] T129 [P] 30 分钟目录基准：`scripts/bench_catalog_30m.py` 在真实 30 分钟视频上测 BUILD 墙钟、`X 在哪` p95（零 VLM）、逐秒覆盖不变量；产物 `docs/upgrade-v2/benchmarks/catalog-30m-2026-11.json` + `tests/unit/test_bench_catalog.py`（G2 出口）
- [X] T130 [P] [US7] 基线样本阈值（2026-11-15）：在 `src/panoptes/scenario/packs/`（参照相关包）与 `src/panoptes/agent/loop/baseline.py` 定义 `min_baseline_samples`（数值 + owner），T074/T075 据阈值判定；flow_stats/zone_intrusion 各登记 `MIN_BASELINE_SAMPLES=3` + owner；`tests/unit/test_baseline_pack_thresholds.py`（FR-084/086，A2）
- [ ] T131 [US8] 抽检执行：`scripts/spotcheck.py` 按 `docs/upgrade-v2/spotcheck-protocol.md` 跑 SC-021/023/024/025/027 的 20/30 样本，产物 `docs/upgrade-v2/spotcheck-2026-11/`；未测不计通过（关闭 T110 遗留，SC-021/023/024/025/027）

### 11E · 契约、状态与可追溯性（I1–I7、D1/D2、A1/A3、U1、G7）

- [ ] T132 迁移号登记：`specs/_registry/README.md` 登记 V25–V28（归属 033）与下一个可用号；plan Storage 的 V28 由 T137 同步（I1）
- [X] T133 [US1] FR-113 索引与 ASR 状态（2026-11-15）：覆盖索引已补 FR-113（本轮）；`src/panoptes/agent/loop/asr.py` / `src/panoptes/catalog/asr_stage.py` 区分 `unavailable`（无后端/权重）与 `no_speech`（默片），不再一律 failed；已有三态与两种 stage 错误码，`test_catalog_asr_stage.py` 7 条（I2）
- [X] T134 [US1] 分区命名统一（2026-11-15）：`src/panoptes/agent/loop/coverage.py`、`plan.md`、`tasks.md` 统一六分区规范名，`specs/_registry/README.md` 登记 `unknown` 为“未看”别名；`coverage.PARTITIONS` 六分区规范名 + `PARTITION_ALIASES`（unseen/not_watched→unknown）+ `test_coverage_partition_names.py` 3 条；`specs/_registry` 的登记因该文件有并发未提交改动暂缓（I3）
- [X] T135 规格去重与补链（2026-11-15）：`spec.md` 的 FR-021/024/062/064 改为引用 032（或显式标“交付 032 FR-xxx”）；FR-049 与 FR-108 合并为一条；FR-063 补 `unsupported→rejected`；FR-102 明确“逐帧看/抽样”的 fps 或间隔定义；改动记录见 `revisions/2026-11-15-spec-dedupe.md`（D1/D2/A1/A3；文档修订，不改运行时）
- [X] T136 spec v3 状态与计数（2026-11-15）：更新 `spec.md` 头 Status/版本、`validation.md` 的 112/112 与 113/113（按本轮实际 114 FR / 142 任务）、`AGENTS.md` 033 段的 FR/任务计数；spec Status 改为“已实现 v3 / 119 FR / 31 SC / 139-157 任务（18 未勾选，含 T126 作废）”；validation 最终任务状态与 AGENTS 033 计数同步（I5）
- [X] T137 plan 结构同步（2026-11-15）：按 tasks 反向更新 `plan.md` 的 contracts 清单（补 `knowledge-unit.json`）、源码树（6 个 stage、`ready.py`、`loop/asr.py`、`loop/speech.py`）、Phases（补 Phase 10/11）、Storage（V28）、Scale（8 段）与 Constitution Check 的 I/XII 行；plan 源码树补齐 `loop/{counting,evidence_units,question_facts,legacy_compare}.py`、`agent/skills.py` 与仓库根 `skills/`，Storage 标注 V29 `evidence_units`，日期更新为 2026-11-15（I6）
- [ ] T138 旧任务注记与 per-FR 追溯（**部分**）：`tasks.md` 中 T035–T037/T038/T073/T085 改为“历史注记，由 T113/T031/T114 关闭”；新增 `scripts/gen_task_traceability.py` 生成 `specs/033-agent-capability-system/traceability.json`，把 142 个任务映射到 FR/SC；`scripts/gen_task_traceability.py` 已生成 `traceability.json`（156 任务 / 149 勾选；FR 47/118、SC 14/31 有直接引用）；**未完成**：其余 FR/SC 的编辑映射（需逐条确认由 032/既有实现承接），因此 `--check` 仍非零；`tests/unit/test_task_traceability.py` 2 条（I7/U1）
- [X] T139 [P] [US1] 能力描述四要素与 API 兼容（2026-11-15）：`src/panoptes/agent/roles/catalog.py` 的 `PRIMITIVE_SPECS` 增加“能力/输入/成本量纲/不可做什么”断言，`assert_consistency()` 校验四要素；`test_capability_descriptor.py` 4 条（FR-097/101）
- [X] T140 [P] [US1] 知识注入声明进轨迹与回答（2026-11-15）：`src/panoptes/agent/knowledge/inject.py::declaration` 写入 run 事件与 answer limitations；core `_apply_knowledge` 写 answer.knowledge + limitations；`test_knowledge_injection_trace.py` 3 条（FR-093）
- [X] T141 [P] 能力开关写入产物（2026-11-15）：`src/panoptes/agent/loop/catalogue.py` 的开关状态写入 plan/answer 产物（至少 capability snapshot + plan），core `_capability_snapshot` 写 routing.capabilities；`test_capability_switch_artifact.py` 3 条（FR-099）
- [ ] T142 032 前置与 M-3 裁定：`specs/_registry/README.md` 的迁移计划把 M-3 置为完成或给出裁定记录（012 FR-064 与 032 FR-013 的重复观察：复核目的允许重看、成本单列）；`specs/032-analyst-agent-core/tasks.md` 的 T080/T085/T087 要么勾选并链证据、要么标 blocked 由 033 承接；`plan.md` 的前置声明改为“032 46/106，未完成项见登记”（G6）

### 11F · 去档位（**v3 重定义：一个循环，无 A0–A4**）

> 2026-11-11 用户决定：未来没有 A0–A4，整体一个 agent loop。原 S2/S3/S5 按下表重定义为 L1–L4；
> 编号不变，**以本节描述为准**（见 `revisions/2026-11-11-v3-one-loop.md`）。

- [X] T143 [US1] **L1 工具计划契约（行为等价）**：`loop/dispatch.py` 的 `RunPlan` 增 `tools[]`（工具名+参数+理由），`level` 降为 `legacy_label`；`core.py` 执行分支改为按 `tools` 调度（与旧 ops 一一对应，产物不变）；`tests/unit/test_tool_plan_contract.py` + `tests/integration/test_five_question_loop.py`（FR-115/116）
- [X] T144 [US1] **L2 A0/A1/A2 执行体变工具**（2026-11-12）：一轮的计划是工具集（answer/clarify/metadata/search/read_report/scan/focus/measure/pipeline/multi），执行分支改为读 `run_plan.shape` / `run_plan.ops`，不再读档位；`tests/integration/test_five_question_loop.py` 断言"工具计划不同、路径相同"（FR-001/114）。**边界（如实）**：`answer/clarify/metadata/search/read_report` 仍是既有执行函数，**未**注册成模型可调用的 harness 工具（模型不直接调用它们）；`scan/focus/measure` 等取证原语已有工具卡
- [X] T145 [US1] **L3 删 dispatch 的意图表/关键词表/level**（2026-11-12）：删除 `intent == → level` 分支与 `METADATA_TERMS/REPORT_TERMS/DEEP_KEYWORDS/_EVENT_TERMS/_OPEN_PATTERNS`；`requires_confirmation` 改由工具成本/阈值算；`loop/dispatch.py` 加入 `scripts/dispatch_fingerprint.py` 的 `TARGETS`；`tests/unit/test_dispatch_keyword_ratchet.py` + `test_dispatch_branch_growth.py`（FR-002/116，宪法 X）；`level` 比较 core 7→0、dispatch 10→0；`requires_confirmation` 只由调用数阈值 + SPEND_OPS 决定
- [X] T146 [US1] **L4 routing@2 与前端**（2026-11-15）：聊天 payload 输出 `engine/tools/budget/confirmation/reason` + `legacy_label`；`web/app/views/chat.js` 把"意图与判档"换成"本轮取证计划"（tools + budget + 需确认），不再渲染 ladder；`tests/contract/test_routing_v2.py` + `test_chat_api.py`（FR-110/114）。**未验证**：真实浏览器渲染（无浏览器会话）
- [X] T147 [US1] parity 重跑（v3 口径，2026-11-15）：硬门 = 工具计划/确认/计划步骤/结论三态与数量/覆盖秒数/引用数量；软门 = 文本抽样；证据 `docs/upgrade-v2/evidence/parity-2026-11-15-v3.json`（conversations，hard=0）与 `parity-qa-2026-11-15-v3.json`（QA，hard=0，11 条 observational：覆盖分区 inspected↔sampled/证据数随模型工具选择漂移）（FR-109）
- [X] T148 [US1] 文档收口（2026-11-15）：旧指纹统一引用 `contracts/dispatch-baseline.json`；`AGENTS.md` 033 段与 `validation.md` 计数同步；旧指纹统一引用 `contracts/dispatch-baseline.json`（`cbbca17b59d65f09`）；AGENTS 033 段与 validation 计数同步；执行/计划代码的档位分支由 `scripts/check_no_ladder.py` 归零（FR-110）

## Phase 12 · v3 通用能力（2026-11-11 用户决定：视频领域 Claude Code）

**Purpose**：把"通用"落到工具与证据对象上：任何场景都能分析，计数可核对，证据可复用，
生产类能力（管线/阶段/索引/HUD/裁切/快放）全部变成 agent 可调用的工具。

- [X] T149 [US1] 工具卡契约：`contracts/tool-card.json` + **不新建 `toolcards.py`**（避免第二份真相）：`loop/catalogue.py::tool_card(op)` 从 `PRIMITIVE_SPECS`/`LAYER`/`COVERAGE`/`COST`/`PERMISSION`/`EVIDENCE` 装配；`catalog()` 每行带 `tool_card`；13 个原语全部通过契约校验；`tests/unit/test_tool_card_contract.py` 9 条（FR-115/SC-028）
- [X] T150 [US1] 生产类工具（**9/9 已注册给 agent**，2026-11-12）：
  - 第一批（只读产物）：`loop/artifact_tools.py` 的 `report_export` / `screenshot_bundle`；
  - 第二批（媒体）：`loop/media_tools.py` 的 `crop_window`（时间窗+区域裁切、偶数对齐、ffmpeg 失败删半截文件）、
    `skim_fast`（快放片段+缩略图拼版，显式声明均匀抽样会漏短事件）、`bbox_overlay`（只画**已有**检测框，
    无框即 `no_detections`）、`render_hud`（复用 `p5_annotate.render_annotated_video`，无事件即 `no_events`，
    窗口 ≤300s，窗口内事件时间平移并声明 `time_base`）；
  - 第二批（平台）：`loop/platform_tools.py` 的 `build_index`（`segment_service.build_index`，幂等）、
    `run_stage`（`catalog` 五阶段：timebase/shots/detect/ocr/embed；重阶段需 `heavy=true` 且 ≤600s）、
    `run_pipeline`（复用 `pipeline_tool.plan_pipeline` 守卫；**两步确认**：规划只返回 `plan_id`+代价，
    提交必须同一会话 + 用户本轮原话命中确认词 + 非规划那一轮 + ≤30min + 未提交过，否则 `confirmation_missing`
    / `confirmation_same_turn` / `plan_expired`；队列不在本进程时 `queue_unavailable`，不建孤儿任务）；
  - 注册：`harness/specs.py` 7 个新 ToolSpec（`run_pipeline` 为 `write+self_gated`，策略层只放行这一种写工具）
    + `ROLE_TOOLS["assistant"]` + `agent_runtime._make_tools` 装饰与工具表；`_Scope` 增 `box`/`user_text`；
    `platform/tasks.py` 增进程内 runner 注册表，`app`/`worker` 启动时登记；
  - 工具卡：`catalogue.PRODUCTION` + `production_card`/`production_catalog`，9 张卡全部通过
    `contracts/tool-card.json`（成本/权限/覆盖/失败/不可做什么/i18n）；
  - 测试：`test_media_tools.py` 11、`test_platform_tools.py` 14、`test_production_tools_registration.py` 15、
    `test_harness_policy.py` 自证写工具 1；`tests/unit + tests/contract` exit 0；分发指纹 `48239650f38cab5c` 不变
    （FR-115/116/118，宪法 VII/X）
- [X] T151 [US8] 问题级证据单元（2026-11-15）：`src/panoptes/agent/loop/evidence_units.py` + 存储 + `status=match|mismatch|stale` + 幂等键 + 出处校验；回答前先查；V29 `evidence_units` 表；`build_unit`/`store`（幂等）/`lookup`（match|mismatch|stale + 指纹失效）/`mark_stale`；core A2 回答前 `lookup`、观察后 `store`（缺出处不写）；`tests/contract/test_evidence_units.py` 13 条（FR-117）
- [X] T152 [US3] 计数工具（2026-11-12）：`count_instances`（COCO `sports ball` + 人框 + 球路方向反转；实例清单含 t0/t1/证据帧/判据；无判据只给候选）；`tests/unit/test_count_instances.py` 10 条（无判据只给候选/实例清单/碎片合并/停留时长/球路反转/未看声明/无检测≠没有；FR-043/044/045），并注册为 ReAct 工具 `count_instances`（`harness/specs.py` + assistant 角色 + 覆盖率采样分区）
- [X] T153 [US1] 场景包降级为知识（2026-11-15）：`agent/scene_guard.py` 不适配不再 422，改为声明"未使用领域判据"并走通用循环；`scene_guard.generic_fallback`：不适配不再 422，声明"未使用领域判据"并提交 `mode=scan` 通用扫描；`tests/unit/test_scene_demotion.py`（FR-094，宪法 IX）
- [X] T154 [US1] 通用场景验收（网球例，2026-11-15）：`tennis.mp4`（101s）问"哪种球类运动、各自击打几次"→ 球类 + 逐次清单或候选次数 + 方法 + 未看；证据 `docs/upgrade-v2/evidence/general-tennis-2026-11-11/`；已跑真实网关（deepseek-v4.1-flash，101s/72 帧，86s）：回答「网球 + 3 次方向反转实例清单（含 1 次弱证据 <20px 明确不建议采信）+ 方法 + 未看 0–12/70–74/80–84s」；证据 `docs/upgrade-v2/evidence/general-tennis-2026-11-11/`（run.json/report.md）。**无人工 GT，不构成准确率结论**（SC-002/SC-020）
- [X] T156 [US1] 交付物计划与门禁（v3 第一步，2026-11-11）：`loop/deliverables.py`（截图/报告/bbox/AR HUD/片段/清单/卷宗；`requested()` 只做安全网，`apply()` 只认实际产物）；`RunPlan` 增 `tools[]`/`outputs[]`/`skills[]`（L1 工具与 ops 一一对应，行为等价）；A2 回答接入门禁：缺项写 limitations + 双语 `deliverables` + 可执行替代（run_pipeline 等），禁止“要报告只回一段话”。`tests/unit/test_deliverables.py` 8 条 + `tests/unit/test_tool_plan_contract.py` 5 条；`tests/unit + tests/contract` exit 0；五题型/多视频集成 8 passed；分发指纹 `2338ef81200f318a` 不变。**未做**：报告/标注/HUD 的真实产物（T150）、模型写入 `outputs`（L2）、A0/A1/A3 路径门禁
- [X] T157 [US1] 场景 skill 机制（Claude Code/DSH 形态，2026-11-12）：`src/panoptes/agent/skills.py`（加载/校验/匹配/按需注入/裁剪声明）+ 仓库根 `skills/sports_count/`（manifest + SKILL.md + report_template）；命中只挂进 `RunPlan.skills` 与系统提示，不改工具集/执行分支；`/api/agent/status` 返回技能目录与坏文件原因；`tests/unit/test_skills_manifest.py` 9 条（FR-090/091/093/115）。**边界**：只有 1 个示例 skill，无真实模型下的 skill 效果评测
- [X] T155 [US1] 防回退门禁（2026-11-15）：`scripts/check_no_ladder.py` + `tests/unit/test_no_ladder_reintroduction.py`（执行与计划代码禁止 `level ==`/`A3` 分支、禁止 dispatch 关键词表）；`scripts/check_no_ladder.py`（level 比较/档位字面量分支/LEVELS 导入；9 个执行文件 0 findings）+ `tests/unit/test_no_ladder_reintroduction.py` 8 条；`AGENTS.md` 033 段已写"一个循环"（FR-110，宪法 X）

**Phase 12 执行顺序（2026-11-11 由 Lead 定，不再作为用户决策）**：

> T149（工具卡）→ **T150（生产类工具：截图/报告/标注/HUD 先行）** → T152（计数）→
> **L2/L3（T144/T145，删档位）** → T157（skill）→ T154（真实网关验收）。
> 理由：T150 纯新增、可当天验收，且交付物门禁需要真实产物；L2/L3 是换发动机，
> 必须在新工具已注册后一次做完。**只有 T154 的真实模型开销需要用户点头。**

**Phase 11 依赖与并行**

- T116 → T117（复核门禁需要三元组字段）。
- T122 → T123 → {T124, T125, T126}：先有 parity 基线，再 cutover；删除词表与回滚开关都在 cutover 之后。
- T128 → T131（抽检需要 GT case）。
- T135 → T136（先改语义，再写 v3 记录）。
- 同改 `tasks.md` 的 T133 → T134 → T138 串行；T132 与 T134 同改 `specs/_registry/README.md`，串行；T134 与 T137 同改 `plan.md`，串行。
- T142 依赖 T132/T134/T137（registry、032 tasks、plan 三处对账），排在其后。
- 同改 `src/panoptes/agent/loop/service.py` 的 T119 与 T121 串行；同改 `src/panoptes/platform/config.py` 的 T120 与 T126 串行。
- **v3（Phase 11F/12）**：T143(L1) → T144(L2) → T145(L3) → T146(L4) → T147；T149 先于 T150；T151 与 T152 可并行；T153 先于 T154；T155 最后。
- 可并行：T118、T128、T129、T130、T139、T140、T141（不同文件、无未完成依赖）。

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
- **Phase 11（2026-11-11 补口）**：T116→T117；T122→T123→{T124,T125,T126}；T128→T131；T135→T136；
  T133→T134→T138 串行（同改 `tasks.md`）；T132 可并行；其余见 Phase 11 末节。

## Parallel Example（P1 第一周）

```text
T013 能力目录 + T014 分发基线 + T017 成本 wrapper + T019 作业 runner
T023 catalog stages + T026 时基 stage + T027 分镜 stage + T028 检测跟踪 stage
T035 measure 收敛 + T036 track + T037 read_text
```

Phase 11 可并行：T118（撤回）× T128（GT）× T129（30 分钟基准）× T130（基线阈值）× T139/T140（描述/知识）。

## Implementation Strategy

1. **先真实**：T017/T018/T019–T022 把成本与作业语义补齐，再谈目录；
2. **再目录**：T023–T034 让"查"先于"看"；
3. **再追**：T044–T055 把跨时问题变成台账查询；
4. **后拆分发**：T082–T087 等产物稳定后一次性收口；
5. **补口**：Phase 11 先补 3 个 CRITICAL（T116、T118、T122→T123），再补 G1–G6 与契约对账。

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
| 音频/ASR（2026-11-11 补登） | FR-113 | T031, T133 |
| **一个循环 / 工具计划 / 证据单元（v3）** | FR-115, FR-116, FR-117 | T143–T155 |

**SC 明细**：SC-001→T015；SC-002→T082–T087；SC-003→T059；SC-004→T061–T066；SC-005→T061–T066；SC-006→T068, T072；SC-007→T076；SC-008→T078–T081；SC-009→T041–T043；SC-010→T008, T041；SC-011→T090, T109；SC-012→T017, T018；SC-013→T082–T087；SC-014→T078–T081；SC-015→T078–T081；SC-016→T034, T090, T108；SC-017→T076, T089；SC-018→T052–T055；SC-019→T050–T055；SC-020→T049–T055；SC-021→T049–T055, T110；SC-022→T050–T055；SC-023→T059, T110；SC-024→T052, T064, T110；SC-025→T041–T043, T110；SC-026→T033, T042；SC-027→T041–T043, T110

### Phase 11 新增映射（2026-11-11）

| 任务 | 承接 FR / SC | Analyze finding |
|---|---|---|
| T116 | FR-095, FR-111 | C1 |
| T117 | FR-062, FR-064, FR-065, SC-004 | G1 |
| T118 | FR-061 | C2 |
| T119 | FR-068, SC-015 | G4 |
| T120 | FR-069 | G4 |
| T121 | FR-070, SC-008 | G4 |
| T122 | SC-013 | C3 |
| T123 | FR-001, FR-109 | C3 |
| T124 | SC-002 | C3 |
| T125 | FR-002 | C3 |
| T126 | FR-112 | G5 |
| T127 | SC-001 | I4 |
| T128 | 宪法 VI, SC-018/021/023/024/025/027 | G2 |
| T129 | G2 出口（性能） | G3 |
| T130 | FR-084, FR-086 | A2 |
| T131 | SC-021/023/024/025/027 | G2 |
| T132 | 治理（迁移号） | I1 |
| T133 | FR-113 | I2 |
| T134 | FR-102/107（六分区命名） | I3 |
| T135 | FR-021/024/049/062/063/064/102/108 | D1/D2/A1/A3 |
| T136 | 状态/计数 | I5 |
| T137 | plan 结构 | I6 |
| T138 | 可追溯性 | I7/U1 |
| T139 | FR-097, FR-101 | G7 |
| T140 | FR-093 | G7 |
| T141 | FR-099 | G7 |
| T142 | 治理/前置（032 46/106、M-3） | G6 |
| T143 | FR-001, FR-114（S2 工具化） | A5 |
| T144 | FR-001, FR-114（S3 合并） | A5 |
| T145 | FR-110（删分支） | A5/A6 |
| T146 | FR-110, FR-114（routing@2） | A1/A10 |
| T147 | FR-109（新口径） | A8 |
| T148 | 治理/文档 | A11/A12 |
| T149–T155 | FR-115/116/117/118, SC-002/020/028/029/030/031 | v3 |
| T156 | FR-118, SC-031（交付物门禁，已实现） | v3 |
| T157 | FR-090/091/115（场景 skill） | v3 |

