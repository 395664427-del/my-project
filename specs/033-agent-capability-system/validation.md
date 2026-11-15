# Validation · 033（Phase 0 / G1）

日期：2026-11-10
范围：Phase 0（真实性 + 地基）与 G1 出口。**不含 P1 及之后的目录/追/复核效果验证。**

## G1 逐项证据

| 目标 | 证据 | 结论 |
|---|---|---|
| 冻结基线并分组提交 | 8 个基线提交（`6865f24`…`2d46944`）；工作树 0 项；外部会话的 2 个文件保留未提交 | ✅ |
| 90 秒证据入库 | `docs/upgrade-v2/evidence/90s/`（report zh/en、run_log、calls 57 条、progress、events、README）；`scripts/check_90s_evidence.sh` 可跑 | ✅ |
| 批准宪法 v1.3.0 | `.specify/memory/constitution.md` Version 1.3.0（I–XII）；042/AGENTS 引用同步 | ✅ |
| 90 秒红灯回归转绿 | `tests/regression/test_90s_invalid_gate.py` 6 条：摘要/标题/时间线不再出现"未接触"；质量门 `invalid_measurement_no_contact_claims=5`、`body_ready=false` 可复现；旧报告重渲染为"接触状态待判定" | ✅ |
| measurement_invalid 非零退出 | `orchestrator.EXIT_INVALID_EVIDENCE=8`：`body_ready=false` 时退出码 8 并写 warning | ✅ |
| 12 个 action op 契约矩阵 | `tests/unit/test_action_matrix.py` 24 条：12 op schema-valid → normalize → 记录型端口；focus roi dict / question str、read_text frames 数组、ascend from/parent span 均正确 | ✅ |
| SegmentIndexAdapter 注入 | `service._index_port` + `tests/unit/test_loop_index_wiring.py` 4 条；`plan.index_port=ready|missing` | ✅ |
| 覆盖六分区平账 | `agent/loop/coverage.py` 重写；`tests/property/test_coverage_partition.py` 300 组随机序列 + 6 条定向；scan=sampled(density)、indexed-only 不可否定、失败历史不朽 | ✅ |
| 禁止静默回退并留痕 | planner 无动作写 `phase=check, op=planner, decision=fallback` 步骤；收尾局限披露；`plan.planner=model|heuristic` | ✅ |
| CostEntry 全调用入账 | `agent/loop/cost.py`；planner 三角色 + synthesis + observation 全入账；I3 改为账本对账；`tests/unit/test_cost_ledger.py` 与 `test_planner_cost.py`；与 90 秒 `calls.jsonl` 对账 57 条 / 133,777 输入 token | ✅ |
| revise 绑定本次 observation | `_revise(observation=...)`；`tests/unit/test_loop_provenance.py` 2 条（不得借用旧观察） | ✅ |
| /api/investigations 作业化 | V26 六列；`agent/jobs/runner.py`；`async=true` 202 + 轮询；cancel 202 + 一致状态停止；`/{id}/resume` 从快照续跑；`tests/unit/test_job_runner.py` 5 条 + async 集成 1 条 | ✅ |
| units/timebase/intervals + V25 | 三模块；V25 `timebases`/`spatial_assertions`；`tests/property/test_timebase_intervals.py` 500 组区间定律 + 6 帧率/VFR；`tests/unit/test_migration_v25_timebase.py` 约束 5 条 | ✅ |
| 033 plan/tasks | `check-prerequisites.sh` 通过；FR 112/112、SC 27/27 在 plan/tasks 中逐个对照 | ✅ |

## 测试汇总（本机）

- `tests/unit`：全量通过
- `tests/contract`：全量通过
- `tests/property`：全量通过
- `tests/regression`：6 条通过
- `tests/integration/test_investigations_api.py`：全量通过（含 async 轮询）

## 明确未验证 / 未做

1. **ruff 未安装**：`uv pip install -e '.[dev]'` 长时间无输出已终止；pytest 可用，静态检查待补。
2. **真实模型网关回归未跑**：本轮全部为离线/fixture；90 秒样本是历史运行的重渲染，不是新生成。
3. **P0-6 对账口径**：`calls.jsonl` 57 条与运行预算 60 条之间的 3 条差额仍存在（历史运行漏账），本轮只是让新运行可对账，未回填旧样本。
4. **作业恢复**：进程内线程 + lease，未接平台 worker；服务重启后的自动重放未做（resume 端点手动触发）。
5. **GT 与消融**：P1 起才建；本阶段不宣称任何准确率/召回率。
6. **ASR**：未接入；`search_speech` 仍为 missing，按 FR-022 明确"不可用"。


---

## P1 第一批增量验证（2026-11-10）

| 项 | 证据 | 结论 |
|---|---|---|
| T013 能力目录 | `tests/unit/test_capability_catalogue.py` 7 条；`assert_consistency()` 12/12 | ✅ |
| T014 分发基线 | `scripts/dispatch_fingerprint.py --check`；`combined=de533fc3fd4b0a40`；4 条测试 | ✅ |
| P1-A 帧缓存 | `tests/unit/test_frame_cache.py` 7 条；二次抽帧不再解码；文件替换失效 | ✅ |
| P1-B citation | `tests/unit/test_citation_accessibility.py` 5 条；`frame_accessible` 以文件存在为准 | ✅ |
| T095 doctor | `tests/unit/test_doctor_agent.py` 6 条；本机实跑 `doctor agent --json`：8 ok / 1 degraded / 0 blocked（degraded=ReAct 检索桩） | ✅ |
| T096 四条 T-* | **未跑**（需真实对话与模型；不写成绩） | ⏳ |

**未验证**：doctor 的 `blocked` 分支只在单测注入过，未在真实 SSRF 拦截环境复跑；T-* 真实验收见 `docs/upgrade-v2/evidence/acceptance/README.md`（多视频不通过）。

---

## P1-C 增量验证（T093 + T097，2026-11-10）

| 项 | 证据 | 结论 |
|---|---|---|
| T093 三态开关 | `tests/unit/test_investigation_modes.py`：默认 legacy；旧布尔 true→shadow；非法值回退 legacy；采样稳定 | ✅ |
| T093 禁静默回退 | shadow 失败返回 None 且 `actual_engine=legacy`；investigation_only 失败返回 `ok=False`、原因双语、`actual_engine=investigation_degraded`，不调 `_vision_observations` | ✅ |
| T093 引擎接线修正 | `core._a2_answer_from_react` 接受 `panoptes.InvestigationLoop`；此前该引擎答复会被丢弃并回退确定性抽帧（已由测试锁定） | ✅ |
| T097 会话接续 | V27 `investigations.conversation_id` + `store.load_latest`；同视频不同会话互不可见；空会话不继承 | ✅ |
| T097 七项指纹 | `loop/fingerprint.py`：内容变化→`content_changed`；索引/判据/工具变化→`invalidated`；模型/提示词变化→`degraded`；无指纹→`no_fingerprint` | ✅ |
| T097 投影边界 | 继承覆盖/观察/结论/被否证假设/指纹；不继承步骤（推理链）与预算 | ✅ |
| doctor | 内核检查改读 `mode`，旧布尔仅作对照 | ✅ |
| T098 聊天 202 | **未做**：需前端轮询 `job_id` 契约；当前不假装已异步 | ⏳ |

**未验证**：真实网关下的三态对话（本机网关未跑）；继承后的追问是否真的少看（需 P3 的
时间线/台账投影与重复取证指标）；`investigation_only` 下长视频仍同步阻塞（T098 未做）。
**口径限定**：以上只证明"哪条路径执行、失败是否可见、指纹是否允许接续"，不构成回答质量结论。

---

## Phase 10 增量验证（T015 / T099 / T100，2026-11-10）

| 项 | 证据 | 结论 |
|---|---|---|
| T099 能力目录契约 | `contracts/capability-catalog.json`（12 op 的域/层/覆盖/成本量纲 + runtime 字段与允许枚举）；`tests/unit/test_capability_contract.py` 5 条：op 顺序 == `PRIMITIVES`、静态事实逐字段一致、运行时字段齐备、status 落在允许集、六分区词表一致 | ✅ |
| T015 分发零增长（三领域） | `tests/unit/test_dispatch_zero_growth.py` 3 条：注入 ocr_probe（读字）/ track_probe（跟踪）/ ref_probe（参照）后 `catalogue.assert_consistency()` 通过、目录出现条目、`combined` 指纹与基线一致（`9be3dfe98c5fed2b`） | ✅ |
| T100 032 修订记录 | `specs/032-analyst-agent-core/revisions/2026-11-09-primitive-13-and-claim-triplet.md` 已存在并覆盖原语 12→13 + claim 三元组；三处同步（schema/角色/目录）并入 T051 | ✅（记录层） |

**未验证**：契约未覆盖 `runtime_snapshot()` 的 `blocked_by` 分支（属 T016/T034）；三领域是运行时注入，不是真实新能力端到端；`trace` 仍未实现，目录里不含它（符合 FR-111）。

---

## Phase 10 增量验证（第二批，2026-11-10）

| 任务 | 证据 | 结论 |
|---|---|---|
| T035 measure 口径 | `tools/measure.py`：唯一主子 `gap_scan.scan_gap`（`METHOD/METHOD_OWNER` 常量），框间距只进 `cross_check`；退化像素+框重叠 → `invalid(box_overlap_unverified)`；`tests/unit/test_tool_measure.py` 18 条 | ✅ 适配层 |
| T036 track | `tools/track.py` 复用 `perception/mot`；断档/窗口末/场景切换出 `breaks`，合并只给建议、跨切 `merge_rejected`；无检测器 `available=False`；`test_track_window.py` 14 条 | ✅ 适配层 |
| T037 read_text | `tools/read_text.py` 批量窗口 + `ocr_fn` 注入，单窗失败隔离、三档 readability；`test_read_text_batch.py` 12 条 | ✅ 适配层 |
| T039 覆盖语义 | `coverage_partition/coverage_delta`：valid+≥2fps→measured，否则 failed 带原因，半覆盖按采样点切段 | ✅ helper |
| T101 知识单元 | `agent/knowledge/{units,registry}.py` + `contracts/knowledge-unit.json`；双语/版本/scope/哈希/停用/回滚；`test_knowledge_units.py` 31 条 | ✅ |
| T102 注入裁剪 | `agent/knowledge/inject.py`：确定性排序、单条/总预算裁剪、`declaration()` 五字段与双语 `note()`；`test_knowledge_injection.py` 13 条；AST 断言不 import 分发模块 | ✅ 注入层 |
| T108 性能基准 | `scripts/bench_60s.py` + `docs/upgrade-v2/benchmarks/2026-11.{md,json}`（48s / model=off / 3 次 median 0.013s）；`test_bench_stats.py` 9 条 | ✅ 脚本；**SC-016 未判定** |
| T109 双语门禁 | `scripts/check_i18n.py --check` → missing=0（STRINGS 508 keys + 17 对表/75 keys，pairs_checked=1166）；`test_check_i18n.py` 10 条 | ✅ |
| T110 抽检协议 | `docs/upgrade-v2/spotcheck-protocol.md` + `scripts/spotcheck.py`（seed 可复现、未测不计通过）；`test_spotcheck.py` 9 条 | ✅ 协议/脚本；**五类 SC 未测** |
| T112 SSE 前端 | `reasoning-workbench.js` 已用 EventSource（011/012 落地，本轮加契约注释）；`tests/contract/test_chat_api.py` 新增"普通 Accept 回 JSON 快照"与 EventSource 静态接线断言 | ✅ 关闭 T020 遗留 |

**测试**：本批新增 44（工具）+44（知识）+28（门禁）+2（SSE 契约）=118 条；`tests/unit + contract + property` 全绿。

**未验证 / 不得宣称**：

1. **T113 已接（历史注记）**：`RealPorts.{measure,track,read_text}` 已接工具适配层；当时本段记录的是初始状态，以 T035–T037/T113 小节为准。
2. **知识注入未接 core/轨迹**：`Injection.declaration()/note()` 已可用，但没有真实知识单元，也没有写进回答；FR-093 的"声明进轨迹与回答"待 P7/首个单元。
3. **SC-016 未判定**：无 60s 素材、无改造前基线；48s / model=off 的观测值（median 0.013s）不是通过证据。
4. **SC-021/023/024/025/027 未执行**：没有真实 `cases.jsonl` 与人工判定，抽检脚本只证明流程可复现、未测算通过。
5. **T096 已跑（历史注记）**：真实对话验收见 `docs/upgrade-v2/evidence/acceptance/README.md`；本段是当时状态。

---

## T113 端口接线（2026-11-10）

| 项 | 证据 | 结论 |
|---|---|---|
| measure 接线 | `RealPorts.measure`：`media.frames.extract`（2fps，复用缓存）→ YOLOX 检测 → 两标签逐帧框 → `tools/measure.measure_window`；不足两标签 `entities_required`；无效测量落 `failed` | ✅ 已接 |
| track 接线 | `RealPorts.track`：检测 → `track_window`；`entity_id` 无登记表时拒绝（改用 `classes`）；断档/合并建议透传 | ✅ 已接 |
| read_text 接线 | `RealPorts.read_text`：`VisionDescriber` 单/双帧读字 → `read_text_batch`；无视觉档案 `vision_unavailable` | ✅ 已接 |
| registry 口径 | `measure/track/read_text` → `degraded`；`describe()` 对非 ready 给双语 note；集成 `test_capabilities_are_honest` 断言 degraded + note | ✅ |
| 单测 | `tests/unit/test_ports_wired.py` 9 条（缺依赖/无效测量/轨迹映射/读字/目录口径） | ✅ |
| 真实素材冒烟 | `smoke_clip.mp4`（4s，本机权重）：measure → `invalid(no_target_boxes)` + failed 覆盖；track → ok/0 轨迹；read_text → `vision_unavailable` | ✅ 机制 |

**未验证 / 边界**：真实长视频上的检测质量、OCR 准确性、gateway 下的读字未测；无检测权重/视觉档案时三者仍如实 `unavailable`；`track` 的 `entity_id` 需实体登记表（P2/T044 才有）。

---

## T016 / T038（2026-11-10）

| 项 | 证据 | 结论 |
|---|---|---|
| T016 结构化缺口 | `loop/gaps.py`（missing_op/missing_port/missing_knowledge + alternatives + 双语）；`service._catalog_fallback_plan()` 写入 `plan.capability_gap`，经 `/api/investigations` 的 `plan` 返回；`op_not_wired()` 原因取自 registry 唯一真相源；`tests/unit/test_loop_gaps.py` 4 条 | ✅ |
| T038 语音可插拔 | `loop/speech.py`（`register_backend` / `PANOPTES_SPEECH_BACKEND`）；端口无后端 → `speech_backend_missing`（“不等于没有相关语音”），0 命中只报覆盖，后端异常 → `speech_backend_failed`；`tests/unit/test_speech_port.py` 5 条 | ✅ |

**边界**：T016 只在“超阈值需建档”的降级计划上真正接线；其它原语的缺口构建器已导出、由调用方决定何时使用（聊天 A3 仍走 `planning.capability_gap`）。T038 没有内置 ASR，配置后端前语音检索仍不可用（ASR-0/1 在 P2）。

---

## T023–T025 目录框架 + T040 测量对比（2026-11-10）

| 项 | 证据 | 结论 |
|---|---|---|
| T023 stages | `catalog/stages.py`：`stage_key`（sha256 16）、StageStatus/Record、`should_run`（ready 跳过/failed 重试/stale 重跑）、`run_stage` 失败留 error；`test_catalog_stages.py` | ✅ 框架 |
| T024 store | `catalog/store.py`：原子写、catalog_version、逐 stage 状态、质量报告、coverage、坏 JSON 抛 `CatalogCorruptError` 不覆盖；`test_catalog_store.py` | ✅ 框架 |
| T025 quality | `catalog/quality.py`：四项门 + `gate()`，中英双语，失败即 stage 失败；`test_catalog_quality.py` | ✅ 框架 |
| T040 测量对比 | `test_tool_measure_owner.py`（主子 gap_scan vs geometry/p4/features 参考实现；框重叠但无像素接触不得报接触）+ `test_track_identity.py`（断档/场景切换/无检测器）；17 条 | ✅ |

**边界**：T023–T025 只是框架，**没有** ffmpeg/检测/跟踪/OCR/ASR stage（T026–T031 待接）；T040 是测试，不证明真实素材上的测量一致性。

---

## T026/T027/T032/T033 目录查询闭环（2026-11-10）

| 项 | 证据 | 结论 |
|---|---|---|
| T026 时基 stage | `catalog/timebase_stage.py`：`TimeBase.constant_fps` 有理 fps、`drift_ms < 1 帧` 质量门、`write_timebase_row()` 写 V25（唯一约束幂等）；无 PTS 时只声明恒定帧率 | ✅ |
| T027 分镜 stage | `catalog/shots_stage.py`：复用 `film.probe.detect_shots`，覆盖 100% 与“至少 1 镜”两道门；空列表/异常一律 failed | ✅ |
| T032 目录查询 | `catalog/query.py`：`summary/timeline_query/skim/graph_query`；缺产物给 `catalog_missing/shots_missing/no_text_index/no_graph_artifact`，空结果不冒充“没有”；`coverage_level=indexed` | ✅ |
| T033 ready_for | `catalog/ready.py`：目标→所需 stage 映射；缺 stage 列 missing + 双语 + direct_pass 替代；未知 goal 抛错，不静默 direct | ✅ |

**测试**：`test_catalog_build_stages.py` 7 条 + `test_catalog_query.py`/`test_catalog_ready.py` 31 条。
**边界**：分镜/时基只在合成 profile 上测过（真实 ffmpeg 未跑）；`graph_query` 必然不可用（T044 才有 scenes/relations）；`skim` 只在有 OCR 产物时可用（T030 未接）。

---

## T034 只读目录接口（2026-11-10）

| 项 | 证据 | 结论 |
|---|---|---|
| coverage | `GET /api/catalog/{video_id}/coverage`：catalog_version/stages/coverage/ready_for（7 目标）；空目录如实 `ready:false` + missing + direct_pass | ✅ |
| quality | `GET /api/catalog/{video_id}/quality[?stage=]`：未建目录返回 `ok:false` + “未验证不等于通过” | ✅ |
| 安全 | 跨用户与不存在同形 404；坏 `catalog.json` → 409 `catalog_corrupt` 且**不覆盖**坏文件 | ✅ |
| 契约测试 | `tests/contract/test_catalog_api.py` 6 条 | ✅ |

**边界**：本机 `var/catalog/` 无真实 BUILD 产物，接口实际返回 `catalog_missing` 路径；未做真实视频 BUILD→查询端到端。

---

## T030 OCR stage / T031 ASR（ASR-0 已批准，2026-11-10）

| 项 | 证据 | 结论 |
|---|---|---|
| T030 OCR | `catalog/ocr_stage.py`：抽样 → `read_text_batch`；单帧失败不丢整批；覆盖不足/失败>30% → failed；无视觉档案或无帧 → 不写 ready；`tests/unit/test_catalog_ocr_stage.py` 6 条 | ✅ |
| T031 ASR | **ASR-0 已获用户批准（2026-11-10 按顺序执行）**：033 spec 增 FR-113，040 D8/FR-033/SC-007 改为“可选对白”；`loop/asr.py` 可插拔后端 + `catalog/asr_stage.py` + `asr_faster_whisper.py` 适配器（词级时间戳）；无后端/权重→failed，`no_speech`/0 段→`asr_no_speech_source`；7+4 条测试 | ✅（本机无后端/权重，真实转写未跑） |

**边界**：T030 的置信度门在 VLM 无 confidence 时显式标记“未参与通过判定”，不冒充达标；未跑真实视频 OCR。

---

## T028 检测+跟踪 stage（2026-11-10）

| 项 | 证据 | 结论 |
|---|---|---|
| 产物 | `catalog/detect_stage.py`：分块 2fps 全画幅检测 → 块内 `track_window` → `tracks.json`（chunks/tracks/breaks/coverage） | ✅ |
| 边界 | 轨道 ID 带块前缀；块结束显式 `chunk_boundary` break，**不做跨块拼接**；`note_*` 声明烧录时间戳污染与 2fps 采样局限 | ✅ |
| 质量门 | 检测覆盖 `processed/expected == 1.0` + 轨迹连续率 `1-breaks/detections ≥0.5`；0 轨迹不给连续率（failed），缺权重抛 `DetectUnavailable` | ✅ |
| 测试 | `tests/unit/test_catalog_detect_stage.py` 15 条（ready/fake detector/块边界/覆盖率不足/异常 failed） | ✅ |

**边界**：未跑真实视频与真实权重；2fps 只采样，不能用于接触级时序；跨块实体不声明连续（需 P2 时间线/台账）。

---

## T029 / T041–T043（2026-11-10）

| 项 | 证据 | 结论 |
|---|---|---|
| T029 嵌入 | `catalog/embed_stage.py` 复用 004 `index_library_video`；产物登记 expected/indexed/embedder/semantic/sample_fps；`indexed==expected` 质量门；5 条测试 | ✅ |
| T041 密度进答案 | `coverage.sampled_density()`（frames/span/fps，无样本 fps=None）；`describe()` 带密度；`_finish` 写覆盖声明；否定措辞按 measured/inspected/sampled/indexed/failed 订正 | ✅ |
| T042 四反例 | `tests/integration/test_negation_gate.py` 4 条（40min 12 帧、indexed-only、ROI 半覆盖、无效测量）走 `_finish` 全链 | ✅ 机制级 |
| T043 属性 | `test_coverage_partition.py` 1000 组 + 升级序列；平账/互斥/优先级不变量保持 | ✅ |

**边界**：T042 用合成状态而非真实 40 分钟视频；T029 未跑真实编码器/向量写入（fake indexer）；否定改写是“追加口径”，原句保留可审计。

---

## T098 聊天长任务 202（2026-11-10）

| 项 | 证据 | 结论 |
|---|---|---|
| 触发条件 | 仅 `investigation_only` + 单视频 + 时长 ≥ `investigation_chat_async_threshold_s`（默认 **0=关闭**，环境变量可开）；`shadow/legacy` 不受影响 | ✅ |
| 202 响应 | 返回 `job_id/investigation_id` + queued 助手消息；后台 `jobs.run_job` | ✅ |
| 终态回写 | 成功→claims 文本 + coverage；失败→“不等于没有异常”；取消→已取消；异常→failed（绝不停在 queued） | ✅ |
| 接续 | `conversation_id` 经 job params 传入 `run_once`，`store.save` 可写会话键 | ✅ |
| 测试 | `tests/contract/test_chat_investigation_async.py` 2 条（202+失败回写 / 短阈值不异步） | ✅ |

**边界**：前端仍是“下次加载会话时看到回写”，没有新增主动推送；未跑真实网关下的长视频成功路径（测试用缺失媒体验证失败回写）。

---

## P2 核心对象 / T103 / T106 / T107 / T104–T105 端点（2026-11-10）

| 项 | 证据 | 结论 |
|---|---|---|
| T044 时间线 | `loop/timeline.py` 六态；occluded/offscreen/reappeared 强制 inferred 且降置信；合并 before/after 审计；11 条测试 | ✅ |
| T045 台账 | `loop/ledger.py` Holding/Handover/Instance/InstanceLedger；无 measurement 不计数；unknown_holder+候选；ordinal_map；16 条测试 | ✅ |
| T046 目标模板 | `tools/target.py` image/text/clip；只给候选+理由；无 embedder/索引结构化 unavailable；23 条测试 | ✅ |
| T055 契约 | `contracts/timeline-ledger.json` 五对象+枚举+约束 + 自哈希；与 dataclass/枚举逐字段一致；4 条测试 | ✅ |
| T103 A4 标注 | `investigation.py`/`agent_api.py`：A4 各入口带 `bypass_pending_migration` + 双语 note；design.md 已登记“迁移后删除”；4 条契约测试 | ✅ |
| T106 成本报表 | `cost.by_capability()` + `GET /api/investigations/{id}/cost`；只读/租户隔离/无账本不编数字 | ✅ |
| T107 能力开关 | `catalogue.enabled/disabled_ops` 读 `PANOPTES_CAP_<OP>`；关闭能力 `blocked_by` 明确；10 条测试 | ✅ |
| T104/T105 端点 | `GET /api/agent/memory/search` + 撤回过滤；7 unit + 2 contract 测试 | ✅ |

**边界**：T044/T045 是机制层（无真实视频对象装配）；T046 未跑真实 embedder/索引；T103 只是显式标注，A4 迁移仍在 T073；T106 未跑真实长任务账本（契约测试用构造数据）；T107 开关尚未写入每个产物的 plan（只进 capability snapshot）。

---

## T051 复合原语 trace（2026-11-10）

| 项 | 证据 | 结论 |
|---|---|---|
| 编排 | `agent/tools/trace.py`：skim→track→measure（无实体对则 skipped，明写原因）→focus→时间线草稿；每步 `ok/frames/degraded`，覆盖增量按 lane 合并 | ✅ |
| 失败语义 | 部分失败→`trace_partial`（成功步骤仍有效）；全失败→`trace_failed`（“不能据此说没有目标”） | ✅ |
| 登记 | 13 个原语：`PRIMITIVES`/`registry`/`PRIMITIVE_SPECS`/role ops/`catalogue` 域层覆盖/`action.schema.json`/`investigation-state` toolkit 枚举；运行时与 032 设计副本同步 | ✅ |
| 红线 | `execute` 只多一个 `op=="trace"` 端口转发；分发指纹 `9be3dfe98c5fed2b` 不变 | ✅ |
| 测试 | `tests/unit/test_tool_trace.py` 5 条 + catalogue/contract/dispatch 回归绿 | ✅ |

**边界**：时间线草稿只来自本次跟踪窗口（`no_identity_claim=True`），不做跨镜身份/遮挡恢复；未接模型自由选步骤（步骤顺序固定）；未跑真实视频。

---

## T047–T050 对象到答案 / T056–T057 继承与区间失效（2026-11-10）

| 项 | 证据 | 结论 |
|---|---|---|
| T047 状态迁移 | `object_state_transitions` 可见性六态（inferred 降置信）+ `object_interaction_states` 交互六态（FR-035）；被接触无 valid measurement 只能 `candidate`+“候选接触（未测量）”；持有必须 holder/region | ✅ |
| T048 交接 | `transfer_events`：from/to/t/证据/置信；重叠/低置信/证据<2 → `unknown_holder=True`+候选 | ✅ |
| T049 计数 | `count_answer`：全部 valid measurement 才给数字；否则 count=None + 候选 + missing_measurement + ordinal_map | ✅ |
| T050 时长 | `duration_answer`：at_least/at_most ±3s；多段 `contiguous=False` + “不连续” | ✅ |
| T056 继承 | `inherit.project_inherited`：覆盖/观察/结论/被否证假设/待回看/未看/指纹；不继承推理链与预算；带继承/丢弃清单 | ✅ |
| T057 区间失效 | `interval_invalidation` 七项指纹差异→失效/降级区间；`resume_projection` refused 原因双语 | ✅ |
| 测试 | `test_object_answers.py` 22 条 + `test_loop_inherit.py` 30 条 | ✅ |

**边界**：object_answers 不检测/不跟踪/不做 re-ID，输入必须是调用方已建好的轨迹/台账；inherit 是库/作业侧，聊天侧仍走 T097 的既有入口；均未接真实视频端到端。

---

## T063 Claim 版本 / 改判 / as_of（2026-11-10）

| 项 | 证据 | 结论 |
|---|---|---|
| 版本 | `loop/claims.revise`：revision+1、`supersedes`、旧 claim 封存副本 `superseded_by`，历史对象不被改写 | ✅ |
| 改判 | `claims.correction`：强制 `basis_evidence` 非空 + 双语理由；`correction_id` 确定性 | ✅ |
| as_of | `ClaimHistory.answers_at(t)` 只取 t 时刻已记录且当时未被推翻的 claim；`active()` 给当前有效集 | ✅ |
| 契约 | answer `claim` 增 `revision/supersedes/superseded_by/superseded_at/as_of`；运行时与 032 设计副本同哈希 | ✅ |
| 测试 | `tests/unit/test_claim_versions.py` 4 条 + schema/state 回归绿 | ✅ |

**边界**：库层历史，未落 DB、未接 `_finish` 的更正输出（`corrections[]` 已有契约，接线是后续任务）；未跑真实追问。

---

## T052–T054 / T058–T060 / T061–T062（2026-11-10）

| 项 | 证据 | 结论 |
|---|---|---|
| T052 追溯回答 | `loop/trace_answer.py`：候选时段/交接/≥2 因果候选（`single_cause_claim=False`）/截图/未看；supported 需证据帧+置信>0 | ✅ |
| T053/T054 e2e | `tests/e2e/test_bag_handover.py` 6 条、`test_count_and_duration.py` 5 条（**合成轨迹/台账，不是真实视频**） | ✅ 机制级 |
| T058 预算投影 | `inherit.project_budget`：只投影余额（preset 重算 total，used=0）；不继承推理链/预算用量 | ✅ |
| T059 3 轮追问 | `test_inherit_multi_turn.py` 9 条：重复取证窗口 ≤20%，“第 3 次”命中 instance_id | ✅ 机制级 |
| T060 压缩声明 | `loop/compress.py`：结论→时间线按实体→台账；每层 original/kept/dropped/理由双语，预算可配 | ✅ |
| T061 Verifier | `roles/verifier.py`：隔离上下文、无工具、≤5 claim/2 轮；假 claim 不得 confirmed；19 条测试 | ✅ |
| T062 词表映射 | `loop/verdict_map.py`：三套词表双向唯一映射，未知值报错；9 条测试 | ✅ |

**边界**：T052–T054 与 T059 都是合成事实块/状态，不是真实视频验收；T061 未接真实模型复核调用（隔离库层）；T060 未接 state 落库。

---

## T074–T077 参照基线（2026-11-10）

| 项 | 证据 | 结论 |
|---|---|---|
| T074 口径 | `loop/baseline.build_baseline`：机位/场景/时段/密度四字段缺一即 ValueError；样本数 + 适用范围随基线保存 | ✅ |
| T075 流程 | `compare_flow`：retrieve→scope_check→（可比才）measure→difference_hints→focus；不可比/样本不足短路，不造差异 | ✅ |
| T076 只写提示 | `difference_hints` 输出方向/z/均值方差；`assert_hint_only` 拒绝“异常/违章/事故”等词 | ✅ |
| T077 测试 | `tests/unit/test_baseline.py` 8 条（可比/口径不匹配/样本不足 + 短路顺序 + 措辞门禁） | ✅ |

**边界**：库层纯函数，未接检索/测量端口真实调用；基线样本来自调用方，未做真实同机位分布估计；SC-007 的“统计偏离不写异常”是形式门禁，不是召回/准确率结论。

---

## T078–T081 学习闭环三队列（2026-11-10）

| 项 | 证据 | 结论 |
|---|---|---|
| T078 三队列 | `loop/learning.py`：负记忆/冲突样本/判据建议；propose 一律 `pending_review`，active() 只返回 approved | ✅ |
| T079 人审/版本/回滚 | approve/disable/rollback 追加 history 与 version；停用即回出厂（active 不返回）；`rollback_pointer` 指回上一版；历史不删 | ✅ |
| T080 出处 | run_id/investigation_id/evidence_ids/version 缺一即拒绝；claim_ids 只读 | ✅ |
| T081 测试 | `tests/unit/test_learning_queues.py` 6 条（未审批不生效/三次操作/历史 Claim 不改写/出处） | ✅ |

**边界**：库层 in-memory append-only，未落 DB、未接人审 UI、未接检索注入；"出厂判据"是状态语义，不是真实判据文件回滚。

---

## T064–T066 / T067–T073（2026-11-10）

| 项 | 证据 | 结论 |
|---|---|---|
| T064 错定位恢复 | `tests/falsification/test_error_localization_recovery.py` 20 例，两次动作内恢复 ≥18（合成） | ✅ 机制级 |
| T065 复核隔离 | 20 条假 claim 经 verifier 100% 不进 confirmed；supported 硬门 | ✅ |
| T066 stale revise | 旧观察+失败动作不得修订当前目标；断言拒绝/降级 | ✅ 机制级 |
| T067 父子 Run | `multisource.py`：独立预算/覆盖/claims/verifier_ref；父成本 Σchild+merge+review 分列；12 条 | ✅ |
| T068 三态合并 | agree/conflict/insufficient；冲突并列不投票；覆盖并集；确定性；14 条 | ✅ |
| T069 取消恢复 | 传播到未完成 child；resume 不重跑 completed；child 失败进父 failed 不抵消；12 条 | ✅ |
| T070 时钟偏移 | `camera_topology.py` offset_ms+confidence；未知扩窗；拓扑/通行时间门控；9 条 | ✅ |
| T071 ReID 候选 | 外观+时空可达，只给候选与理由，不确认身份；9 条 | ✅ |
| T072 多源 e2e | 一路命中/一路有效否定/一路损坏；失败不抵消；接力候选；8 条（合成） | ✅ 机制级 |
| T073 A4 迁移 | `investigate` 外层 for-each + merge + dossier；默认 child 只读既有产物；`migration.status=for_each_skeleton`，标注保留 | ✅ 骨架级（真实执行器未接） |

**边界**：T064/T065/T066/T072 是合成用例；T067–T071 是库层、未接平台多视频入口；T073 的真实 `run_once` 执行器未接；T096 的 A4 验收结论为**不通过**，不能对外说“ A4 已完全迁移”。

---

## T085 A4 for-each + merge（2026-11-10）

| 项 | 证据 | 结论 |
|---|---|---|
| for-each | `investigation.investigate`：每视频 ChildRun（独立账本/覆盖/claims），父级 merge；dossier 只读输出 | ✅ |
| 失败/未提交 | 失败子进父覆盖 failed、未提交视频按未看；children/merge/migration 字段进 dossier | ✅ |
| 测试 | `tests/e2e/test_multi_source.py` 8 条 + contract 20 条 | ✅ |

**边界**：默认 child 执行器只读既有产物（`artifacts_only_skeleton`），未接 `run_once` 真实模型执行；`execution_consistency=bypass_pending_migration` 保留。这是 T073/T085 的共同缺口，不能对外说"A4 已完全统一口径"。

---

## T-20261110-03 A4 真实子执行器（2026-11-11）

| 项 | 证据 | 结论 |
|---|---|---|
| 真实 child 执行器 | `agent/multi_video.py` + `investigation.investigate(executor_name=video_agent_loop)`：每个视频调用与单视频相同的 ReAct 循环，落覆盖/工具轨迹/未看/成本/未知态 claim | ✅ |
| 多视频默认执行 | `should_use_agent_loop` 对多视频返回 `multi_video_for_each`；`core.handle_turn` 走 A4 外层 for-each，不再停在计划待确认；分发指纹保持不变（当前值见 `contracts/dispatch-baseline.json` 的 `combined`，本文件不另抄） | ✅ |
| T-multi 真实轨迹 | 两段同路口 42.58s 素材：A4 `executed=a4_for_each`，两个 child 各 5 条工具轨迹（motion_map/scan/zoom/dense_frames），4 个联合时间线窗口，6 条外观相似候选，merge=`insufficient_evidence`，重复媒体已声明非独立佐证 | ✅ 观察级 |
| 三条回归 | T-road 35.9s / T-rail 27.2s / T-film 95.9s，均 `executed=agent_loop`，含 motion_map+scan+zoom/dense，回答列未看区间 | ✅ |
| 完整测试 | `tests/unit tests/contract tests/property`：2667 passed, 2 skipped, exit 0；定向 integration/e2e 21 passed | ✅ |

**证据目录**：`docs/upgrade-v2/evidence/acceptance/T-20261110-03/`（四条 trace + 完整 pytest 日志 + receipt）。

**边界**：T-multi 的两段媒体 SHA-256 相同，是同一素材的两个副本；候选关联只能说明副本相似，不能作为跨机位独立证据。结论是观察级，不含身份/责任认定，也没有多机位 GT；不得写成准确率或“A4 全场景迁移完成”。T096 原有的 road+rail 混合多视频用例未重跑，不据此把 T096 写成全通过。

---

## 消融与发布口径（T088–T090，2026-11-10）

**一句话**：本轮交付的是**机制级**消融与发布门禁；没有任何真实模型/真实视频效果数字。
SC-017 只约束"没有曲线不宣称收益"，不证明收益。

### 实测（机制级，可复现）

产物：`docs/upgrade-v2/benchmarks/ablation-2026-11.json`（`mode=mechanism`、`repeats=3`、`gateway_calls=0`）。生成命令：

```bash
.venv/bin/python scripts/run_ablation.py --repeats 3 \
    --out docs/upgrade-v2/benchmarks/ablation-2026-11.json
```

fixture 为确定性合成数据；三组对照都复用真实库代码路径（不是另写一套假实现）：

| 场景 | 对照 | 实测（中位数，3 次） | 结论边界 |
|---|---|---|---|
| 固定窗口 vs 动态规划 | `locate.fixed_windows` vs `locate.rank_candidates` + `candidate_windows_for` | 固定 3 窗/24 帧/覆盖 48s/目标帧占比 8.3%；候选 2 窗/16 帧/覆盖 4s/目标帧占比 50%；两臂 `target_hit=1` | 只说明窗口选择机制可聚焦，不是提速结论 |
| 无记忆 vs 时间线 | Null 记忆 vs `loop.timeline.EntityTimeline` 六态迁移 | 时间线 3/3 序数命中、0 次新取证、3 条置信；无记忆 0/3、3 窗/24 帧（机制建模） | 只说明跨时问题需要时间线载体；负记忆库为空 |
| 无复核 vs 复核 | 仅"有证据指针"结构检查 vs `roles.verifier.verify_claim`（fake judge） | 无复核 5 条进正文含 2 条错误（precision 0.6）；复核 3 条进正文、0 条错误（precision 1.0）、3 次 fake judge 调用 | 只说明判据门机制；fake judge 不是真实模型 |

**口径限定**：

- 机制指标是确定性计数，跨 repeat `variance=0` 是预期；`wall_ms` 只记录重复性噪声，不是端到端时延；
- 无记忆臂的 3 窗/24 帧是"每问重看 1 窗"的机制建模，不是实测；
- 三组均**不**包含 token、成本、召回、准确率、真实视频或真实网关结果；不能替代 `bench_60s.py` 的性能基线，也不能当 SC-016/019/020 的证据。

### 未测（明确未跑）

- **真实模型/真实视频消融：未跑**。`--real` 写 `docs/upgrade-v2/benchmarks/ablation-2026-11.real.json`
  （`status=blocked`、`blocked_reason=requires_model_gateway_and_real_video`、`gateway_calls=0`）；需要真实网关与真实素材，由人在获准环境执行。
- **真实 Verifier 模型判读：未跑**。本轮 `judge` 是确定性 `fake_judge`，不是网关复核模型；不能据此说误报率变化。
- **真实记忆/负记忆收益：未测**。当前负记忆库为空，"记忆让分析更快"没有数据。
- **端到端墙钟/成本：未测**。不属于本消融；性能基线见 `bench_60s.py`（同样没有改造前 baseline）。
- 以上未测项不得用"机制级通过"替代；报告正文与发布说明都必须保留"未测"字样。

### 发布口径（SC-017）

- 唯一允许引用的消融文件：`docs/upgrade-v2/benchmarks/ablation-2026-11.json`（机制级）。
- **允许**的表述：机制级对照（例如"候选窗口机制在 synthetic fixture 上把窗口从 3 个收敛到 2 个"），
  引用时必须同句给出文件名与数字。
- **禁止**的表述：更快 / 更准 / faster / more accurate（在给出对应消融曲线并区分机制级/真实级之前）；
  也不得把本报告写成召回率、准确率或端到端成本证据。
- **门禁**：`scripts/check_claims.py --check` 扫描 `docs/` 与 `web/`（`docs/research/` 外部文献与
  `vendor` 第三方库除外）。规则 = 主张必须在**同一行**出现 `*ablation*.json` 路径 + 一个数字
  （文件名里的日期不算）；禁止/否定语境（不得、禁止、SC-017、`without ablation` 等）不算主张；
  支持 allowlist（文件 / 行 / 子串）。本轮运行时全仓 docs/web 仍列出历史条目（输出逐条给
  `path:line`；本轮未修改这些历史文档，也未新增主张）；要清零必须补引用或显式 allowlist，不能关掉检查。
- **门禁边界**：只检查"有没有引用 + 数字"，不判断引用是否真的支撑该句；语义核验仍是评审责任。

---

## T082/T083/T084/T087（2026-11-10，P8）

| 项 | 证据 | 结论 |
|---|---|---|
| T082 分发影子 | `loop/dispatch.py`（TurnContext/Projection/RunPlan）；960 条合成用例 A0–A4 一致 960/960；11 类不一致分类；影子隔离（不 import core） | ✅ 影子层，未接线 |
| T083 run_pipeline | `loop/pipeline_tool.py`：包/能力/预算/任务关联校验 + cost_hint + requires_confirmation；不可执行 `capability_gap` | ✅ 库层，未接 A3 入口 |
| T084 A0/A1/A2 合并 | `loop/merge_paths.py`：direct/retrieval/observe + 缺槽/降级原因 | ✅ 库层，未替换 core |
| T087 分支只减不增 | 指纹 `9be3dfe98c5fed2b` 冻结 + 分支/调用上限 + 目标模块集合冻结；注入分支即失败 | ✅ |

**边界（2026-11-15 更新）**：v3 的 L2/L3 已完成——`dispatch` 只产出工具计划、`core` 执行分支只读工具集，
档位仅作 `legacy_label` 输出；但 `answer.level` 与旧记录字段仍在（T146 前端已不读，历史兼容保留），
routing@2 未做真实浏览器回归。

---

## 最终任务状态（2026-11-15：151/157 勾选；6 项未勾选，均为外部依赖/素材阻塞）

| 任务 | 阻塞条件 | 证据 |
|---|---|---|
| T086 产物零差异 | 已完成（影子口径）：14 条真实对话 level 14/14 一致；运行时已接影子 `dispatch_shadow`（`applied=false`，3 条真实 A0/A2/A3 全 match）；dispatch 未替换运行时，产物不变 | `dispatch-compare` / `shadow-runtime-2026-11-10.json` |
| T096 四条 T-* 真实对话验收 | 回合/铁路/电影可用；多视频同路口两段用例已由 T-20261110-03 真实验收通过（A4 for-each），原 road+rail 混合用例未重跑；不写成 T096 全通过 | `docs/upgrade-v2/evidence/acceptance/T-20261110-03/` |

---

## T116 证据三元组（两次提交，2026-11-11）

**动机**：033 analyze 报 C1（CRITICAL，宪法 I）——claim 只有 `evidence[]` 指针，
答不出"帧区间 / 测量值及有效性 / 模型原话"；旧格式无标记，可回流进新正文。

| 项 | 证据 | 结论 |
|---|---|---|
| 投影模块 | `src/panoptes/agent/loop/triplet.py`：`frames_of`（证据指针并集，不编 0）、`measurement_of`（只搬 `tools/measure` 的 fields，不重算几何）、`measurement_for`（区间重叠）、`model_quotes_of`、`coverage_of` | ✅ |
| 校验矩阵 | `conclusion`/`no_anomaly` 必填三元组；`premise_false`/`unobserved_candidate` 只要求帧（披露类强加原话会逼出"假装看过"）；`no_anomaly` 另要 `coverage`（FR-041/105）；`not_applicable` 必须双语理由 | ✅ |
| 闸门 | `transitions.answer()`：缺项抛 `evidence_triplet_missing:<字段>`；旧格式（无三元组或 `legacy=True`）抛 `legacy_claim_not_emittable`，仅 `allow_legacy=True` 的回放路径放行并打标 | ✅ |
| 调用点 | `service._finish` 四处、`cli_bridge` 两处：测量取区间内 measure 观测投影，原话取 `payload.quotes`（无逐观测原话时用综合段原话），抽样/失败类带 coverage | ✅ |
| 改判 | `claims.revise` 继承旧三元组；旧格式修订版标 `legacy=True`，不因"改判"洗白证据等级 | ✅ |
| 契约 | `answer.schema.json` 两份副本（运行时 + `specs/032/.../contracts`）同批加 `frames/measurement/model_quotes/coverage/legacy` properties，哈希一致 | ✅ commit 1 |
| 条件必填（commit 2） | claim `allOf` 合并三条规则：`conclusion/no_anomaly` → `frames`+`measurement`；`conclusion` → `model_quotes`；`no_anomaly` → `coverage`；`legacy=true` 豁免（旧记录仍可回放，但不得进新正文） | ✅ |
| 测试 | `tests/unit/test_claim_triplet.py` **17 条**（含 4 条 schema 契约：缺帧/缺原话/否定要覆盖/legacy 豁免）；`tests/unit` + `tests/contract`：**2657 passed, 2 skipped**（exit 0） | ✅ |

**边界（两处口径差，已登记）**：schema 只对 `conclusion/no_anomaly` 要求 `frames`，
运行时 `triplet.missing()` 对所有 kind 都要求帧区间；schema 是较弱的一道网，运行时更严。
**口径**：三元组齐备只证明"可追溯"，不证明判断正确；复核质量要等 T117（真实 judge）。


---

## T117 复核接线（2026-11-11）

**动机**：analyze 报 C1 的配套缺口（G1）——复核模块写好了但没接进回答流程，
回答里仍写着“未经独立复核（verifier 未接入）”。复核用的模型 = **DeepSeek V4.1 Flash**
（用户确认：实际生产只有这一档，GLM 5.3 Flash 的 strong 标签不准确）。

| 项 | 证据 | 结论 |
|---|---|---|
| judge 适配器 | `src/panoptes/agent/loop/verifier_judge.py::build_judge`：从已解析模型档案造 judge；无档案返回 `None`（不假装）；`cost_entries()` 把每次调用转 `CostEntry(role=verifier)` | ✅ |
| 复核员看得到证据 | `verifier.ALLOWED_CLAIM_FIELDS` 增 `frames/measurement/model_quotes/coverage`；`_render_triplet()` 渲染进提示；**无效测量显式提示“不得判 supported”**；提示版本升 `v-verifier@1.1.0` | ✅ |
| 可判定判据 | `verifier.criteria_for_claim()`：三元组齐备、测量有效性声明、否定结论要覆盖声明；`review_claims` 支持 `criteria=claim->判据`（不同 kind 不同底线） | ✅ |
| 正文门禁 | `service._finish` 在收尾前复核 ≤5 条 → `apply_reviews` 打 `promotable`/`promotion_blockers`；`transitions.body_claims()` 过滤；`agent_api` 两处正文渲染改用该过滤（不解 `promotable=False` 的结论） | ✅ |
| 诚实降级 | 无 judge → 局限写“未配置复核模型”，claim 保持 `unreviewed` 且无 `review`；超上限 → 不编 `review`，只标 `status_not_confirmed` | ✅ |
| 成本 | 复核调用逐笔记账（role=verifier）；扣预算失败时保留记录但不吞答案 | ✅ |
| 测试 | `tests/integration/test_verifier_body_gate.py` 8 条（支持进正文 / 不支持被挡 / 无 judge 如实 / 8→5 / 三元组进提示 / 无效测量警示 / body 过滤 / 无档案返回 None）；`tests/unit + tests/contract` **2657 passed / 2 skipped** | ✅ |

**契约边界（本轮决定，需后续确认）**：`answer.schema.json` 规定 claim 一旦是
`confirmed/suspected` 就必须带 `convert_card`（FR-034 晋升为事件卡）。`_finish` 的观察级结论
没有可填的卡，因此 `apply_reviews(keep_status=True)` **只记 `review` 与 `promotable`，不改
`status`**；正文由 `body_claims()` 按 `promotable` 过滤。这偏离了 FR-063 的
“supported→confirmed”字面映射，但避免了伪造 `convert_card`。**待 034 报告层或晋升流程确认**。

**未验证 / 不得宣称**：真实网关 judge 未跑（本轮是 fake judge，只证明接线与门禁）；
复核准确率、误杀率、额外延迟与 token 成本都没有真实数据；同模型复核**不是第三方独立验证**。

---

## T118 撤回传播（2026-11-11）

**动机**：analyze 报 C2（CRITICAL，宪法 XI）——检索侧已过滤（T105），但撤回前生成的报告
仍在原地，"撤回了但报告里还挂着"。本轮把传播补到**后续勘查**与**报告**两处。

| 项 | 证据 | 结论 |
|---|---|---|
| 后续勘查读路径 | `evidence/memory.list_negative_findings` 增 `NOT EXISTS memory_withdrawals`（`record_kind='negative' AND record_id=finding_id`）；`recall()` 经由它取负记忆，同一个过滤生效 | ✅ |
| 结构化报告 | `memory_provenance.affected_reports()` 按 `report_json LIKE`（转义 `%`/`_`）找引用；`mark_reports_stale()` 逐版本把 `status` 置 `stale`，只改状态不改正文，幂等 | ✅ |
| 任务报告目录 | `platform/memory_withdraw.py` 扫描 `tasks.run_dir` 的 `report*.md/html`、`events.json`、`player_package.json`（单文件 ≤8MB）；命中写 `report.stale.json`（撤回 id/原因/双语说明/命中文件），**不改写正文**；只读目录返回 `written=False`，不假装成功 | ✅ |
| 撤回入口 | `POST /api/agent/memory/withdraw`：401 未登录、`record_id` 缺失或未知 kind → 422、写审计；返回 ledger + 传播清单（`reasoning_reports` / `task_reports` / `rerun_required`） | ✅ |
| 幂等 | 重复撤回 `already=True`；报告 `already_stale=True`；ledger 仍只有一条 | ✅ |
| 租户隔离 | 报告与任务只扫本租户+属主；另一租户同形负记忆不受影响 | ✅ |
| 测试 | `tests/contract/test_memory_withdrawal_propagation.py` **7 条**（检索过滤 / 跨租户 / 报告只标命中的 / 任务标记不改正文 / 幂等 / 端点鉴权 / 端点 422）；`tests/unit + tests/contract` **2664 passed / 2 skipped** | ✅ |

**明确未做 / 未验证**：

- **未做真实重渲染**：只标 `stale` + 写标记文件，`rerun_required=True` 如实交给调用方；
  报告正文与产物不被改写（宪法 V：不伪造"已更新"）。
- **前端未消费**：报告页尚未读取 `report.stale.json` 或 `reasoning_reports.status=stale`，
  用户暂时看到的是"文件还在、但已标记"；界面提示是后续任务。
- **性能未测**：任务目录扫描按租户逐任务读文件，任务量大时的耗时与 IO 未测。
- **权限失败路径**：只读目录的 `written=False` 分支未在真实只读挂载上测过。

---

## T122 parity 基线（2026-11-11，真实模型）

**动机**：analyze 报 C3（CRITICAL，宪法 X）——A0–A4 拆除前必须先冻结"用户可见产物"，
否则无法证明重构前后等价（FR-109 / SC-013）。用户选择**真实模型全跑**（方案 B）。

| 项 | 证据 | 结论 |
|---|---|---|
| 快照脚本 | `scripts/parity_snapshot.py`：`--snapshot/--check`；会话走 `core.handle_turn`，QA 走 `agent.loop.service.run_once`；平台库复制到 `var/parity/parity.db` 再跑（不写生产库）；单例 `--case-timeout 240` | ✅ |
| 会话基线 | 10 条真实对话（A0×3 / A1×1 / A2×2 / A3×3 / A4×1），记录 level/reason_code/requires_confirmation/计划步骤名/结论状态与覆盖摘要；**跳过 92 分钟电影用例**（`a2-film-chat` 单例超时风险），以 `round1-q1` 补足 10 条 | ✅ |
| QA 基线 | 21 题全部真实模型跑通、**0 失败**；记录结论状态/覆盖六分区秒数/缺口与引用数量 | ✅ |
| 基线文件 | `specs/033-agent-capability-system/parity/baseline-2026-11-11.json`（28KB，`mode=real`，`model=deepseek-v4.1-flash`）+ `var/parity/` 副本 | ✅ |
| 对比口径 | 只比确定性字段；忽略 `elapsed_s`/`traceback`/`model_calls`/模型措辞/时间戳/token（`IGNORED`），防噪音误报 | ✅ |
| 契约测试 | `tests/contract/test_parity_baseline.py` 6 条：31 案例齐备、无失败行、自洽零差异、能发现 level 回归、忽略耗时、缺/增用例可检出；`tests/unit + tests/contract` **2671 passed / 2 skipped** | ✅ |

**顺手修掉的真实缺陷**：真实模型偶发写超 1000 字结论（`safety-01` / `cross-02`），
`answer.schema.json` 的 `statement` maxLength=1000 直接 500。新增
`transitions._clip_statement()`：按契约截断并显式标注「已截断，原文见 model_quotes」，
完整原话保留在 `model_quotes`；复跑两条转绿，并加单测锁住。

**边界 / 未验证**：

- 基线里的会话只覆盖"路由 + 计划 + A0/A1/A2 直接产物"；A3/A4 的**执行产物**（任务报告、
  标注视频）没有重跑入基线（成本与时长不可控），因此 parity 不等于"全部用户可见产物零差异"。
- 模型措辞、时间戳、耗时、token 不在判据内：真实模型有随机性，逐字比对只会产生噪音。
- 完整 `--check` 需要网关与约 6–10 分钟真实模型调用，属人工验收，不放进 CI；CI 只守基线形状与对比逻辑。
- `a2-film-chat`（92 分钟电影）被跳过，未证明该路径不回归。

---

## T123 路由 cutover（2026-11-11，真实模型验收）

**动机**：analyze 报 C3（CRITICAL，宪法 X）——`dispatch` 只是影子层，`core` 仍自己算路由。
用户决定：**运行时不回旧路由**，以 dispatch 为唯一来源。

| 项 | 证据 | 结论 |
|---|---|---|
| 唯一入口 | `core.handle_turn` 删除 `planning.select_ladder` 调用与 core 内“开放问题→A2”降档；改为 `TurnContext` → `loop.dispatch.dispatch()` → `LadderDecision` 恒等映射，下游执行代码不动 | ✅ |
| 单视频循环策略 | `TurnContext.agent_loop_candidate` 承载 `should_use_agent_loop` 的纯函数结论；dispatch 在单视频且非 A0/A1 时给 A2 观察档标签（多视频仍 A4） | ✅ |
| 分发基线 | `contracts/dispatch-baseline.json` 更新（T123 迁移，**非新增能力**；change_log 有记录，`combined` 以该文件为准）；`handle_turn` ifs 37→36、分发调用 5→4，上限同步收紧 | ✅ |
| parity 硬门 | `scripts/parity_snapshot.py --check`（真实模型，31 案例）：**hard=0 / zero_diff=True**；10 条对话的 level / reason_code / requires_confirmation / 计划步骤名**逐条零差异** | ✅ |
| 漂移口径 | 9 条 QA 差异全部在 coverage/claims/limitations 数量（如 `sampled 20 → inspected 20`），根因是 QA 路径用**模型 planner** 选动作；已改为 `observational`，不计回归（证据 `docs/upgrade-v2/evidence/parity-check-2026-11-11.json`） | ✅ |
| 回归 | `tests/unit + tests/contract` **2671 passed / 2 skipped** | ✅ |

**偏差 / 未做（必须知道）**：

1. **FR-112 回滚开关未实现**：按用户决定「不回旧路由」，运行时不保留旧分支；回退靠 `git revert`。
   这偏离 FR-112 的 MUST，已登记，若合规评审要求需补开关或改规格。
2. **词表仍在（已由 T125 关闭）**：本条目记录 cutover 当时的状态；T125 已删除
   `_METADATA_TERMS`/`_REPORT_TERMS`/“深度分析”词表副本与 `planning.select_ladder`，
   词表唯一副本改在 `loop/dispatch.py`（见下节）。
3. **A3/A4 执行产物未进 parity**：只覆盖路由/计划/A0–A2 直接产物；任务报告与标注视频未重跑比对。
4. **QA 路径天然不可逐字比对**：真实模型 + 模型 planner 每次动作不同；T122 基线的
   「回答文本/覆盖秒数零差异」在真实模型下不可达，parity 硬门限定为路由/计划（与 T123 的改动面一致）。
5. **历史指纹**：`validation.md` 早前条目里的 `de533f…/9be3d…/80c45…` 是当时登记值；
   当前唯一事实源是 `contracts/dispatch-baseline.json`（T127 收口）。

---

## T125 删除旧路由与词表副本（2026-11-11）

**动机**：T123 之后 `planning.select_ladder` 已是死代码，词表在 `core`/`planning`/`dispatch`
三处各一份；重复副本在 cutover 后只会与唯一路由漂移（FR-002 / 宪法 X）。

| 项 | 证据 | 结论 |
|---|---|---|
| 旧路由删除 | `planning.select_ladder` 删除；`planning` 从分发面（`scripts/dispatch_fingerprint.py` 的 `TARGETS`、上限表、基线模块列表）整体退出 | ✅ |
| 词表单一来源 | `loop/dispatch.py` 公开 `METADATA_TERMS` / `REPORT_TERMS` / `DEEP_KEYWORDS` 与 `is_metadata_question()` / `is_explicit_report()` / `explicit_from_wording()`；`core` 四个调用点只读这里，判定点与分支数不变 | ✅ |
| 四题型同环 | `tests/integration/test_five_question_loop.py` 6 条：四类单视频问题 level/reason/executed 完全一致，多视频 `a4_for_each`；证据 `docs/upgrade-v2/evidence/five-questions-2026-11-11/` | ✅ |
| 测试迁移 | `test_dispatch_shadow.py` → `test_dispatch_contract.py`（oracle 随旧路由删除；保留结构不变量/具名回归/纯函数纪律/分类全函数）；`test_planning_deep.py` → `test_dispatch_deep.py`；`test_intent.py` 只断言意图事实 | ✅ |
| 显式深推理预算修正 | 此前只按 `slots.deep_reasoning` 选预算表：用户点「深度推理」但问题无深析词 → 显示 2 次调用/4 帧；多视频 observe 也误用单视频深预算。现在 `force_deep` 也走深推理估值、多视频回到普通 A2 抽样 | ✅ |
| 分发基线 | `4f1d8911… → 2338ef81…`；change_log 记 T125（**删除/迁移**，非新增能力）；`planning` 五个符号从基线消失 | ✅ |
| 回归 | `tests/unit + tests/contract` exit 0；路由相关集成（答题阶梯/多视频/开放探索/五题型）**28 passed**；`scripts/dispatch_fingerprint.py --check` OK | ✅ |

**边界 / 未做**：

1. **词表仍有一份重复**：`core._EVENT_TERMS` / `_OPEN_PATTERNS` 与 `dispatch` 内副本仍在
   （只参与「开放问题」这一条判断），P8 前按待消除登记处理，本轮不动。
2. **oracle 消失**：960 条合成用例的逐条旧路对比随 `select_ladder` 删除；真实对话回归改由
   parity 快照守（T122/T147），本轮未重跑 parity（T125 只改判定来源与预算提示，不改路由结果）。
3. **A1/A8 之外的档位语义仍在**：`level` 仍作为执行标签存在（S5/T143–T146 才移除），
   本轮不能宣称「已经没有档位」。

---

## 2026-11-11 规格修订（去档位 / 等价判据 / 回滚）

**触发**：兄弟 agent 审计 A1/A8/A9 与 T123 实测冲突。本轮只改规格与死代码，不动执行语义。

| 项 | 处置 | 证据 |
|---|---|---|
| A2 重复分发层 | 删除 `src/panoptes/agent/loop/turn.py`（13KB，全仓 0 引用、无测试）；其 `routing@2` 形状与 TOOLS/BUDGETS 表并入修订记录作为 S5 输入 | `git status` 无残留；`grep -rn 'loop.turn' src tests` 无命中 |
| A3 shadow 二次计算 | core 把 RunPlan 摘要写进 `routing.dispatch`；`_attach_dispatch_shadow` 优先读同源（`source=core, applied=true`），旧结果才回退重算 | 新增 `test_shadow_reuses_core_dispatch_when_recorded`；shadow 旧测试全绿 |
| A11 过期注释 | `dispatch.py`/`routing.py` 头注释改为 cutover 后事实；`planning.select_ladder` 标 DEPRECATED | 全量测试绿 |
| A1/A8/A9 规格冲突 | 修订 FR-109（硬门/软门）、FR-110（legacy_level + routing@2）、FR-112（代码级回退），新增 FR-114；记 `revisions/2026-11-11-no-ladder-contract.md`；plan/design 增 S5；tasks 增 T143–T148、T126 作废 | 本节 + 修订记录 |
| 分支/指纹 | 删除 `if` 守卫后 `handle_turn` 结构计数不变，`scripts/dispatch_fingerprint.py --check` OK（指纹值见 baseline 的 `combined`） | `scripts/dispatch_fingerprint.py --check` OK |

**未做**：S2/S3 接线、删 level 分支、routing@2 前端改版（T143–T146）；本轮不宣称"已无档位"。

---

## 2026-11-11 v3 决策：一个循环，没有 A0–A4（用户决定）

**触发**：用户明确目标——视频领域的 Claude Code，足够通用；未来没有 A0–A4，整体一个 agent loop；
工具/抽帧/快进/回看/放大/抠图/AR HUD/小模型都由 agent 自行判断。此前 analyze 已报出规格仍冻结
"唯一分发入口"（C1）、`dispatch()` 仍是意图→档位表、`level` 仍是执行开关（C3）。

| 项 | 处置 | 证据 |
|---|---|---|
| 判据 | DI-1..4 由 DI-1'..4' 取代：唯一循环 / 无意图路径表 / 投影三列 / 可证伪 | `spec.md` §一条判据；`revisions/2026-11-11-v3-one-loop.md` |
| 需求 | FR-001/002/003/005 改写；FR-110/114 收紧（level 不得作为运行时概念）；新增 FR-115（生产类工具卡）/FR-116（确认按工具）/FR-117（问题级证据单元） | `spec.md` FR 段 |
| 验收 | SC-001（循环与计划零改动 + 真实自发调用）、SC-002（同环不同工具计划）、SC-013（v3 parity 硬/软门） | `spec.md` SC 段 |
| 设计 | 新增 `design.md §24`（一个循环的目标形状、工具卡、L1–L4、与网球例对位）；§15 S1–S5 标注为历史 | `design.md §24` |
| 计划 | 新增 v3 增量与 Constitution Check（X 由条件通过改为通过：循环决定工具） | `plan.md` |
| 任务 | 11F 重定义为 L1–L4（T143–T148）；新增 Phase 12（T149–T155：工具卡/生产类工具/证据单元/计数工具/包降级/网球验收/防回退门禁） | `tasks.md` |

**未做（必须知道）**：

1. **本轮只改规格与任务，未改代码**；`level` 仍在执行分支里（core 5 处）、`dispatch` 仍读意图与关键词表、
   场景包门禁仍会拒绝不适配场景。
2. **`loop/dispatch.py` 仍未进指纹**：不修这一条，"删表"后可能被重新加回来（T145/T155）。
3. **网球例未跑**：T154 未执行前，不得把友商 14/12 当对照，也不得宣称"任何场景都能分析"。
4. 计数工具未实现前，次数类问题仍按 FR-043 只给"候选次数（不计数）"。

---

## v3 第一步：工具计划 + 交付物门禁（2026-11-11，代码）

**动机**：用户要求「base 能力一定要强」——要截图就必须有截图，要报告就不能只回一段话，
要 bbox/HUD 就要有标注产物；且任务规划时就要清楚交付物。同时把计划从 `ops` 推进到 `tools`。

| 项 | 证据 | 结论 |
|---|---|---|
| 计划契约 | `RunPlan` 增 `tools[]`/`outputs[]`/`skills[]`；L1 阶段 `tools[].name == op` 一一对应（行为等价） | ✅ |
| 交付物识别 | `loop/deliverables.py` 识别截图/报告/bbox/AR HUD/片段/清单/卷宗（中英）；只作安全网，模型可追加 | ✅ |
| 交付物门禁 | A2 回答生成后 `apply()`：只认**实际产物**（可访问引用或产物路径），缺项写 `limitations` + 双语 `deliverables` + `suggested_next`（run_pipeline/multi_video） | ✅ |
| 不糊弄 | 观察窗口/时间点**不算**截图（单测断言） | ✅ |
| 回归 | `tests/unit + tests/contract` exit 0；五题型/多视频集成 8 passed；指纹 `2338ef81200f318a` 不变 | ✅ |

**未做**：报告/标注/HUD 的真实产物（T150）、模型写入 `outputs`（L2）、A0/A1/A3 路径门禁、skill 机制（T157）。

---

## v3 门禁与规格对齐（2026-11-11，`/speckit-analyze` 后）

**触发**：analyze 2026-11-11 报出 C2（入口不在指纹）与 H1–H7（规格/plan/契约未随 v3 同步）。

| 项 | 证据 | 结论 |
|---|---|---|
| 入口进指纹 | `scripts/dispatch_fingerprint.py` 的 `TARGETS` 增 `panoptes.agent.loop.dispatch`（14 个符号）；基线 `2338ef81… → 48239650…`；`change_log` 记 v3（治理修正，非新增能力） | ✅ |
| 禁回退棘轮 | `tests/unit/test_dispatch_keyword_ratchet.py`：`intent` 判断 9 处、词表读取 5 处，只减不增；L3 必须清零 | ✅ |
| scope 断言修正 | `test_dispatch_branch_growth` 允许入口进目标，仍禁止 `multisource` / `camera_topology` 等能力模块 | ✅ |
| 设计门禁 | `design.md §1.3` 第 3/4 条改为棘轮 + 入口同权；删除不存在的 `dispatch-rules.json` 要求 | ✅ |
| 规格对齐 | FR-115 补 `screenshot_bundle`/`bbox_overlay`/`report_export`；新增 FR-118（交付物兑现）与 SC-028–031；P8 口径改 L3；FR-109 基线改"L1 前" | ✅ |
| plan 对齐 | 宪法 v1.4.0、X 行、contracts（tool-card/evidence-unit/knowledge-unit）、V28/V29、Phase 10–12、源码树 | ✅ |
| 契约 | 新增 `contracts/tool-card.json`、`contracts/evidence-unit.json` + 两份契约测试 | ✅ |
| tasks 索引 | T149–T157 映射补全（含 T156/T157） | ✅ |

**未做**：L2/L3 代码迁移、T157 skill 机制、T154 真实网关验收（网球 101s）；
因此仍不得宣称"已无档位"或"任何场景都能分析"。

**执行顺序决定（2026-11-11）**：Phase 12 按 T149 → T150 → T152 → L2/L3（T144/T145）→ T157 → T154；
T150 先行是因为交付物门禁需要真实产物（截图/报告/标注），L2/L3 在工具注册后一次完成。
这是工程排期，不是产品选择；唯一需要用户确认的是 T154 的真实模型开销。

---

## T149 / T150 第一批（2026-11-11，代码）

| 项 | 证据 | 结论 |
|---|---|---|
| 工具卡（T149） | `catalogue.tool_card(op)` 从既有能力目录装配（**未新建第二份真相**）；13 个原语全部通过 `contracts/tool-card.json`；`catalog()` 每行带 `tool_card` | ✅ |
| 成本/权限/证据 | `COST`（模型类按 42 token/帧；本地测量 tokens=0、`small_model=True`）、`PERMISSION=read`、`EVIDENCE` 形状与契约枚举对齐（补 `free_signal` / `none`） | ✅ |
| 报告导出（T150 第一批） | `artifact_tools.report_export`：按语言选 primary，列 markdown/html；目录或报告缺失 → `ok=False` + 双语原因 | ✅ |
| 截图包（T150 第一批） | `artifact_tools.screenshot_bundle`：收 `frames/` + 根目录图片，可选拷贝并写 `manifest.json`，超限显式 `truncated`；无帧 → `ok=False(no_frames)` | ✅ |
| 回归 | `tests/unit + tests/contract` exit 0；分发指纹 `48239650f38cab5c` 不变 | ✅ |

**未做**：工具尚未注册进 ReAct/执行器（agent 还不能主动调用）；`run_pipeline` / `run_stage` / `build_index` / `render_hud` / `bbox_overlay` / `crop` / `skim_fast` 待做；L2/L3 未动。

### T150 注册（2026-11-11 补）

`report_export` / `screenshot_bundle` 已注册为 ReAct 工具：`harness/specs.py` 两个 ToolSpec（只读边界、`report_missing`/`no_frames` 语义）+ `ROLE_TOOLS["assistant"]` + `agent_runtime._make_tools` 装饰与工具表；`tests/unit/test_artifact_tools_registration.py` 4 条。回归：`tests/unit + tests/contract` exit 0。
**未做**：其余生产类工具（管线/阶段/索引/HUD/bbox/裁切/快放）、L2/L3 去档位。


---

## T150 第二批：生产类工具全部注册（2026-11-12）

| 工具 | 落点 | 关键边界（工具卡与代码同源） | 结论 |
|---|---|---|---|
| `crop_window` | `loop/media_tools.py` | 只裁像素不判读；区域钳到画面内并对齐偶数；ffmpeg 失败删除半截文件 | ✅ |
| `skim_fast` | 同上 | 快放片段无音轨；拼版均匀抽样会漏短事件，不得据此断言"没有" | ✅ |
| `bbox_overlay` | 同上 | **不新增检测**；`detections` 由 `detect_window` 给出；无框 → `no_detections`；像素框不是测量 | ✅ |
| `render_hud` | 同上 | 复用 `p5_annotate.render_annotated_video`；无事件 → `no_events`；窗口 ≤300s；窗口内事件平移并标 `time_base=window_relative` | ✅ |
| `build_index` | `loop/platform_tools.py` | `segment_service.build_index` 幂等（ready 同版本 → skipped）；媒体不在本机 → `media_missing` | ✅ |
| `run_stage` | 同上 | `catalog` 五阶段；重阶段需 `heavy=true` 且视频 ≤600s，否则 `heavy_opt_in_required`/`too_long_for_tool`；失败留 `failed` | ✅ |
| `run_pipeline` | 同上 | 规划只返回 `plan_id` + 代价；提交需同一会话 + 用户本轮原话确认 + 非规划轮 + ≤30min + 未提交；无队列不建孤儿任务 | ✅ |
| 注册 | `harness/specs.py` / `agent_runtime.py` | 7 个 ToolSpec + assistant 角色 + `_make_tools` 装饰；`run_pipeline` 为唯一 `write+self_gated`，策略层放行自证写工具、其余写工具仍拒 | ✅ |
| 工具卡 | `loop/catalogue.py` | `PRODUCTION` 9 张卡全部通过 `contracts/tool-card.json`；成本/权限/覆盖/失败/不可做什么/i18n 齐全 | ✅ |
| 队列 | `platform/tasks.py` / `app.py` / `worker.py` | 进程内 runner 注册表（不是第二份队列）；API 与 worker 启动时登记，关停清空 | ✅ |

**验证**：`tests/unit + tests/contract` **exit 0**（新增 41 条：媒体 11 / 平台 14 / 注册 15 / 策略 1）；
`_make_tools` 冒烟返回 19 个工具（含全部 7 个新工具）；分发指纹 `48239650f38cab5c` 不变。
**未验证/未做**：真实网关下的工具选择与口语确认（需 T154）；`run_stage` 重阶段在长视频上的墙钟；
`build_index` 长视频耗时；L2/L3 去档位、T152 计数、T157 skill。

---

## L2 / L3：去档位（2026-11-12，代码）

| 项 | 证据 | 结论 |
|---|---|---|
| 分发 = 工具计划（T143/T145） | `loop/dispatch.py` 重写：`RunPlan` 只有 `tools[] / outputs / skills / cost_hint / reasons / requires_confirmation`；`level` 不再存在，`legacy_label` 由计划形状反推（只给旧记录/旧界面）；`LEVELS/_LEVEL_COST/_DEEP_A2_COST/_ops_for` 删除 | ✅ |
| 词表离开分发（T145） | `DEEP_KEYWORDS/METADATA_TERMS/REPORT_TERMS/EVENT_TERMS/OPEN_PATTERNS` 迁到 NLU 层 `loop/question_facts.py`（新建）；`dispatch.py` AST 检查 0 处词表读取、0 处 `level` 比较（`coverage_level` 属性除外） | ✅ |
| 执行器只读工具（T144） | `core.handle_turn` 的 5 处执行分支改为 `run_plan.shape` / `run_plan.ops`（answer / clarify / search / observe / multi_loop / pipeline / multi）；`decision.level` 引用 0 处；`_record_route` 按 `cost_hint.calls` 是否 >0 决定 | ✅ |
| 确认按工具（FR-116 / SC-029） | `requires_confirmation = calls ≥ 20 或 (SPEND_OPS 且 shape ∈ pipeline/multi)`；单测在合成网格上逐条断言该等式 | ✅ |
| 策略层自证写工具（FR-116） | `ToolSpec.self_gated`：`write+self_gated`（run_pipeline）放行、普通 `write` 仍 `write_not_allowed`；`test_harness_policy.py` 覆盖 | ✅ |
| 指纹与棘轮 | `dispatch-baseline.json` 重定基线 `748e157fe476c8c5`（change_log 记 L3 重写）；`dispatch` 的 `level` 比较 10→0，core 7→0；词表读取 0；`if` 上限按重写后登记（19→23，工具选择替代了档位选择） | ✅ |
| 回归 | `tests/unit + tests/contract` exit 0；`tests/integration/test_five_question_loop.py`（单视频 4 类 + 同路 + 多视频 for-each）与 58 条 agent 相关集成通过；`dispatch_fingerprint --check` OK | ✅ |

**边界（不得夸大）**：
- `answer/clarify/metadata/search/read_report` 仍是既有执行函数，**未**注册成模型可调用的 harness 工具（模型不直接调用它们）；`scan/focus/measure` 等取证原语已有工具卡；
- `legacy_label` 与 `answer.level` 仍是旧输出（前端/旧记录继续读），**T146 routing@2/前端**与 **T147 parity 重跑**未做；
- `scripts/dispatch_compare.py` 改为比较 `legacy_label` 与旧 trace（历史对比），不再参与路由；
- 真实网关未跑（T154 需用户批准 token）；因此仍不得宣称“任何场景都能分析”。


---

## T152 / T157（2026-11-12，代码）

| 项 | 证据 | 结论 |
|---|---|---|
| 计数 = 实例清单（T152） | `loop/counting.py`：无判据 → 只给候选（`count=None`）；有判据 → 实例清单（`instance_id/t_start/t_end/measurement{value,unit,method,validity}/evidence`）；碎片合并保留 `before/after/log/ordinal_map`；球路方向反转单独计数并声明“不说明是谁击打”；有未看区间时措辞为“窗口内观察到 N 次”，并列出未看区间 | ✅ |
| 计数工具注册 | `harness/specs.py` `count_instances`（零 token、P2/L1）+ assistant 角色 + `agent_runtime` 装饰与工具表；覆盖率按 `sampled` 记账；`detect_window`/`count_instances` 共用本机 YOLOX；缺权重 → `detector_unavailable`（不编造数量） | ✅ |
| 计数测试 | `tests/unit/test_count_instances.py` 10 条（候选/非法判据/两人两实例/断档合并/短轨碎片/停留时长/方向反转/未看声明/无检测≠没有/注册） | ✅ |
| skill 机制（T157） | `agent/skills.py`：`load_skills`/`load_skill` 校验（名字、semver、双语 title/when_to_use、工具必须是已注册工具、steps.tool 必须在 tools 内、report_template 必须存在、SKILL.md 非空）；`match()` 词面匹配；`render_block()` 带 `name@version`、步骤、交付物、正文裁剪声明；`prompt_section()` 先列可用清单、命中才展开（≤2 个）；`catalog()` 暴露坏文件原因 | ✅ |
| 示例 skill | 仓库根 `skills/sports_count/`：manifest（5 个已注册工具、6 步 SOP、交付物、模板、eval_ref）+ `SKILL.md`（判据/步骤/不许做的事）+ `report_template.md` | ✅ |
| 接线与边界 | `core.handle_turn` 把命中 skill 挂进 `RunPlan.skills`（不改工具集/分支）；`agent_runtime` 追加系统提示并记录 `scope.context.skills_used`；`/api/agent/status` 返回技能目录；坏目录不阻断对话 | ✅ |
| 回归 | `tests/unit + tests/contract` exit 0（新增 19 条）；5 个 agent 集成文件 15 passed；指纹重算 `846d5202bb08076e`（change_log 记“能力接入，非路由变化”） | ✅ |

**未做/不得夸大**：只有 1 个示例 skill，没有真实模型下的 skill 效果评测；T154 网球真实网关未跑；
`count_instances` 的方向反转/轨迹判据来自合成检测单测，**没有人工标注 GT**，不得宣称计数准确率；
检测器缺权重时只返回 `detector_unavailable`。

**2026-11-12 真实检测器冒烟（零 token，非准确率）**：`task_demo_report01/video_annotated.mp4`（20.4s）
抽 12 帧得 120 条检测（car 99 / person 18 / bus 1 / bottle 1 / truck 1）；`count_instances(car, trajectory)`
只得到 2 个实例、95 条碎片——因为 12 帧/20.4s（≈0.6fps）太稀，IoU/中心距关联不上。
据此补了两处：① 工具采样上限 24→48 帧；② 计数载荷强制带 `sampling{frames,fps,window_s}`，
低于 2fps 时写 `sampling_below_2fps` 并进回答措辞。**这不是准确率结论**，只证明接线与"稀采样会
拆实例"的声明是真实的；网球/车辆召回仍需 T154 与人工 GT。


---

## T146 / T151 / T153 / T155（2026-11-15）

| 项 | 证据 | 结论 |
|---|---|---|
| routing@2（T146） | `routing.record` 输出 `schema_version=routing@2` + `engine/tools/budget/confirmation/reason/legacy_label`；`confirmation.by=tool_cost`；core 四条返回路径都带 tools/budget；chat.js 的“意图与判档”改为“本轮取证计划”（tools + 预算 + 需确认），删除 ladder 渲染 | ✅ |
| 证据单元（T151） | V29 `evidence_units`；`build_unit` 校验 12 个必填字段/出处/窗口/三态；`store` 幂等（重复 → `stored=False`）；`lookup` 支持问题归一化、method/window mismatch、指纹变化自动 `stale`；core A2 回答前查、观察后写（缺证据帧/引用不写） | ✅ |
| 场景降级（T153） | `scene_guard.generic_fallback`：fit=False 时声明“未使用领域判据”，提交 `mode=scan/pack=generic`；确认端点删除旧 422 文案；`tests/unit/test_scene_demotion.py` | ✅ |
| 防回退门禁（T155） | `scripts/check_no_ladder.py`：执行/计划 9 文件禁止 `level` 比较、档位字面量分支、`LEVELS` 导入；仓库 0 findings；注入用例逐类被抓；AGENTS 033 段记为“一个循环” | ✅ |
| 回归 | `tests/unit + tests/contract` exit 0（新增 25 条）；指纹重算 `cbbca17b59d65f09`（change_log 记 T146/T151/T155） | ✅ |

**未验证/边界**：routing@2 只做了源码与契约断言，**未在真实浏览器点开验证**；证据单元的“复用后跳过取证”
未做（本轮只是先查+标注，仍重新取证）；场景降级只做通用 scan，不产出领域结论。


---

## T119 / T120 / T121（2026-11-15，学习闭环）

| 项 | 证据 | 结论 |
|---|---|---|
| 负记忆跳过声明（T119） | `ReasoningController._negative_skips` 记录 `record_id/start_s/end_s`；`_memory_limitations()` 写“因 N 条负记忆（记录 id）已跳过 a–b s；负记忆不替代本轮证据”；全部候选被覆盖时不空转并保留窗口 | ✅ |
| 学习开关（T120） | `learning.enabled(settings)`：`PANOPTES_LEARNING_OFF` / `settings.learning_off`，显式关闭值 0/false/off，拼错不关闭；关闭时 controller 不读摘要/负记忆，回答声明“未使用历史记忆”；`active_cases()` 返回空 | ✅ |
| 冲突优先（T121） | 用户点名负记忆区间 → 本轮重新取证（不跳过）并记冲突；有证据时 `propose(kind="conflict")` 入 `pending_review`，无证据记 `learning_conflict_unproven`（不编造证据） | ✅ |
| 回归 | `tests/unit` 新增 13 条；`unit+contract` exit 0 | ✅ |

**边界**：学习队列是内存 `LearningStore`，未接入 DB 人审 UI；冲突入队只在深推理控制器路径（聊天 ReAct 路径未接）。


---

## T154 网球真实网关验收（2026-11-15）

- 视频：`tennis.mp4`（101s，真实上传到本机平台库，`v_378b0de715ac89ac`）。
- 问题：「这段视频是什么球类运动？画面里的两个人各自击打了几次？请给观察记录，看不清就说看不清。」
- 结果（真实网关，engine=openjiuwen.ReActAgent，82.5s，11 次取证，104,302 in / 4,715 out token）：
  - 运动类型：网球（依据 TENNIS 背景墙、球网、两名球员）；
  - `count_instances(sports ball, direction_reversal)` 给 3 次反转实例清单（47.3s / 67.7s / 79.5s），
    其中 67.7s 的 |dx|≈6.8px **主动标注低于 20px 判据、不建议单独采信**；
  - 明确列出未看/取证失败区间 0–12s、70–74s、80–84s，并写“不能当作没有”；
  - 工具链可见：motion_map → scan → detect_window(77 objects) → count_instances → 多次 inspect_video_window。
- 证据：`docs/upgrade-v2/evidence/general-tennis-2026-11-11/run.json` + `report.md`。
- **过程中发现并修复**：默认 `max_iterations=6` 会让 101s 视频在“取证完但还没作答”时被截断
  （首次运行返回 "Max iterations reached without completion"）；已把默认提到 10，并在有取证工具时
  取 `max(10, min(16, evidence_limit+4))`。第二次运行正常收口。
- **边界**：没有人工标注 GT，3 次反转只是该判据下的观察，不是“真实击打次数”的准确率结论；
  两名球员各自击打次数**无法归因**（工具只判轨迹反向，不关联球员），回答已如实说明。


---

## T128 / T130 / T133 / T139 / T140 / T141 / T147（2026-11-15）

| 项 | 证据 | 结论 |
|---|---|---|
| GT 最小集（T128） | `gt/manifest.json` 16 例（handover/repeat/duration 各 4、film 2、audio 2），每例带视频/区间/期望/来源/状态；12 例 `unannotated`（素材缺口）；`eval_033_gt.py` 结构+可用性，`--score` 明确未接 | ✅（草稿级） |
| 基线阈值（T130） | flow_stats / zone_intrusion 登记 `MIN_BASELINE_SAMPLES=3` + owner + 说明；不足只输出“样本不够” | ✅ |
| ASR 状态（T133） | 三态 + `asr_unavailable` / `asr_no_speech_source` 区分；`test_catalog_asr_stage.py` 7 条 | ✅（无新代码） |
| 四要素（T139） | `assert_consistency()` 校验 7 字段；`test_capability_descriptor.py` 4 条 | ✅ |
| 知识声明（T140） | `_apply_knowledge` 写 `answer.knowledge` 与 limitations；空输入不写 | ✅（seam：`context.knowledge_units`） |
| 开关产物（T141） | `_capability_snapshot` 写 `routing.capabilities`（计划/回答） | ✅ |
| parity v3（T147） | conversations：`hard=0`、1 个新增用例（a2-film-chat）observational；QA：`hard=0`、11 条 observational（覆盖分区 inspected↔sampled、证据条数随模型工具选择漂移） | ✅（硬门 0 差异；软门有漂移，已登记） |
| 回归 | `tests/unit + tests/contract` exit 0（新增 16 条） | ✅ |

**边界**：GT 12 例未标注、不能评分；parity 的覆盖分区漂移需要人工确认是否接受；知识注入尚无自动装配入口。


### 剩余 6 项（如实登记，不勾选）

| 任务 | 阻塞条件 | 需要什么才能关闭 |
|---|---|---|
| T129 30 分钟目录基准 | 本机没有 30 分钟真实素材（仅 Sintel 14 分钟）；目录尚无实体级“X 在哪”检索（query 模块只有 ready_for） | 一段 ≥30 分钟真实视频 + 实体索引/查询接口 |
| T131 抽检执行 | GT 12 例 `unannotated`（见 `gt/manifest.json`）；抽检协议要求人工样本 | 人工标注 20/30 样本 |
| T132 迁移号登记 | `specs/_registry/README.md` 有其它会话未提交的 040 记录；直接提交会混入他人工作 | 先提交/清理该文件的并发改动 |
| T138 per-FR 追溯 | 脚本与 `traceability.json` 已生成；FR 47/118、SC 14/31 有直接引用，其余需逐条确认由 032/既有实现承接 | 逐 FR 编辑映射（纯文档，需评审） |
| T142 032 前置与 M-3 裁定 | 同 T132：目标文件被并发改动占用；032 tasks 的 T080/T085/T087 需核对证据 | 清理 `_registry` 并发改动 + 032 证据核对 |
| T126 | 2026-11-11 用户决定作废（不计入） | — |


---

## 2026-11-15 演示回归：回答形状（用户反馈“还是 A2”）

- 用户反馈：系统已是单一 agent loop，但回答仍以“看完了/预算用满/只能观察 + 覆盖声明”开头，像 A2 观察档。
- 修复：`agent_runtime` 规则 11–14 改为“结论先行 → 推理链（时间/因果/证据）→ 最后一行才写未看”；
  `loop/runtime.answer_footer` 由整段覆盖统计改为一行“未看：…”（无未看则不追加）；结构化覆盖仍在 `evidence_coverage`。
- 演示（管理员账号，真实网关，系统内可见）：classroom 33.5s / fashion_runway 25.9s，
  回答均以结论开头，给出时间→依据；证据 `docs/upgrade-v2/evidence/demo-2026-11-15/`。
- **仍未解决**：场景探测仍是 4 类闭集（走秀/机房被判“室内公共场所”）；“各自击打几次”还不能按球员归因。
