# Validation: 055 区域多路视频联合勘查与异常融合

**Date**: 2026-11-24 | **Status**: 离线实现与门禁完成（63/65 任务，T031/T059 BLOCKED）· 真实网关基线/T096 **BLOCKED** · 质量指标全 `provisional`
**Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) | **Tasks**: [tasks.md](tasks.md)

> 诚实纪律（宪法 V/VI）：fixture/离线测试通过 **不等于** 真实多机位召回结论；独立 GT 采标完成前所有准确率指标 `provisional`；跨源候选恒非身份（`calibrated=False`，omni_v1 非 re-ID 空间）。

## 1. 门禁状态（每次合并前）

| 门 | 结果 | 证据 |
|---|---|---|
| 分发指纹 | ✅ **OK `dbc4c5f95a060fe5` 不变** | core.handle_turn/loop.dispatch/intent_rules git 验证未动；新能力以工具/策略/知识进入 |
| 架构门禁 WORKTREE | ✅ **OK**（163 文件，wiring 8/8，count_growth=0，unexpected_findings=0） | 受指纹符号（_make_tools/mount_agent_api/EVENT_TYPES）加法变化经**显式评审 baseline**（043 architecture-baseline.json reviewed_fingerprint_changes 4 条 055 条目）；region_fusion/region_timeline 经 T047 接线脱离 wiring_gap |
| 双语 i18n | ✅ **missing=0**（697+ 键，1540+ 对） | 后端 STRINGS + 前端 registerDict 成对 |
| 密钥扫描 | ⚠️ 1 处**预存误报**（非 055） | `test_parallel_verifier_054.py:323` 函数名 `topk_` 子串匹配 `pk_` 模式，HEAD 逐字存在、工作树零 diff；055 新增 0 命中 |
| ruff | ✅ 改动文件全过 | |

## 2. 逐 US 离线验证证据

| US | 交付 | 测试证据 |
|---|---|---|
| US1 入口与继承 | chat `video_ids[]` 集合继承（context_video_ids）；三分支 N>1 capability_gap（消除静默取首段）；前端多附件 ≤8 路（多选/拖拽/逐路移除/上传循环/超限提示） | test_chat_multisource.py 5 passed；test_chat_multisource_session.py 1 passed（4 路→同会话→区域投影源计数=4→继承→缩窄=2）；前端浏览器实测多附件/单视频不回归 |
| US2 真实跨源子勘查 | investigate_source 去桩：扁平→NextSourceRequest 适配；_make_child_investigation_provider 经同一会话内核（独立 transport 防父 LoopThread 死锁）；parent_graph 真实 merge_source_graph；子成本投影父六键契约；partial 双语 failure_reason；缺 provider 诚实 failed_ranges | test_investigate_source_real.py 9 passed；test_cross_source_child.py 1 passed（041 父子/root 链接、子真实 inspect_video_window 轨迹、父图并轨含 B 路观察、子命题非 confirmed/body_eligible=False、子账本独立） |
| US3 有界并行+自动融合 | A4 for-each→Semaphore(max_parallel_children) 有界 gather（medium=1/high=2/max=4）+失败隔离+排队审计；每源 effort 分桶+成本双账（未知 null）；compose_dossier 后自动 fuse_region_events 落 V35+region_dossier；frame_cache 七项指纹+命中声明 | test_region_parallel_budget.py 20 passed；-k investigation/dossier/effort 53 passed 零回归 |
| US4 区域元数据+时钟 | regions_api 18 端点（组/机位/拓扑边/标定/reachability/时间线/案卷/fuse）；墙钟时间线三态（未知≠0，±60s）；修正→stale 传播；前端 region.html 登记页 | test_region_clock.py 14 passed；test_regions_api.py 19 passed（含 fuse 真实零模型融合+案卷 schema） |
| US5 融合与案卷 | region_fusion.py 确定性归约器（零模型，model_calls=0）：机位内去重+跨机位墙钟重叠+拓扑门控+独立性计数+confirmed 证据门+缺三元组只进局限；build_region_dossier 双语八段；接进 chat region_dossier_summary + /fuse + A4 自动融合 | test_region_fusion.py 33 passed；test_region_fusion_e2e.py 6 passed（V35 落库 round-trip+双收窄+可追溯率 100%） |
| US6 候选+检索/记忆 | reid_compare 跨源模式（恒候选非身份/calibrated=False/缺向量 skipped）；memory_recall 会话工具（代际门 fail-closed+撤回过滤+出处）；撤回传播到融合事件 stale；检索 camera/site 过滤+写侧元数据修复+回填 | test_reid_candidate.py 7 passed；test_memory_recall_tool.py 12 passed；test_retrieval_region_filter.py 15 passed；-k retrieval/search/indexer 87 passed 零回归 |
| US7 GT+评测 | 多机位独立双标 GT 协议+登记表（blocked 诚实）；provisional 门禁（score_region_fusion 拒绝未认证分数）；三臂融合对照（结构计数 provisional）；eval_region_baseline.py 基线脚本 | test_region_gt_registry.py 11 passed；test_region_compare.py 2 passed |
| 父上下文有界 | build_dossier_view 条目上限恒定（假设≤6/句柄有界），不随源数×时长膨胀；无原始帧/全量快照 | test_region_context_bounded.py 3 passed |

## 3. BLOCKED（诚实，需真实网关+素材）

- **T031 N×30min 真实网关基线**：`scripts/eval_region_baseline.py` 就绪（并行臂 effort 投影 + medium 串行对照臂 + 墙钟/调用/token/CPU秒/逐源覆盖/融合计数建账 + provisional + 调参声明）。真实预跑 **BLOCKED exit 2**（`sources_lt_4`）；`real_model_run=false`、`quality_conclusion=null`，**无伪造数字**。SC-003 提速≥1.5× 仅 provisional 参考（两档预算不同，非同预算加速结论）。**素材核实（var/platform.db，2026-11-24）**：无任一用户拥有 ≥4 路且 ≥1 路 ≥1800s 的注册素材——LTA 语料用户（u_aea06b77…）575 路但最长 **1799.94s**（恰低于 1800s long_30m 阈值，属 long 桶）；另一用户仅 1 路 5565s 影片。若用户授权真实网关实跑，可以 LTA ≥4 路（`--min-long-s 1799`）跑近 30min long 桶基线，但非严格 SC-003 long_30m 口径，须如实声明。
- **T059 T096 混合源重跑**：需真实网关 + road+rail 混合素材；离线 fixture 只验机制，不作验收通过声明。033 validation.md:381/458 不通过记录待真实重跑替换。
- **多机位独立 GT 采标**：registry.json 三槽位全 `blocked`；事件级 P/R/每分钟误报/去重正确率/跨源关联命中待独立人工双标（gold 必须独立，自产只作回归）。

## 4. 已知边界（不宣称）

- 跨源外观候选 `calibrated=False`（omni_v1 非 re-ID 空间，040 实测余弦中位 0.887–0.919 高于 0.6 阈值）；专用 ReID 权重/标定属 045 Wing A 后续。
- 融合测量轨 occupancy 是**估计值非精确人数**，逐机位分位数分级，**不跨机位求和/比较 level**。
- 未知时钟对齐源对**不跨机位合并**（仅候选重叠陈述）；缺拓扑边→reachability unknown（非 rejected）。
- 047 五级上下文冷建档复用为软依赖，055 只宣称同指纹帧缓存复用，不宣称跨问题零重算冷建档。
- mock 下子成功路径终态 partial（复核/wrap-up 调用未脚本化）；真实网关下复核正常。
- 并发实测峰值可能低于 effort 上限（HarnessRuntime agent_concurrency=2 信号量）；报告记录实测峰值不外推。

## 5. 预存失败归因（非 055，零归因本变更）

全量 `tests/unit tests/contract` 收口剩 **5 失败，均预存/环境性**：
- `test_memory_limit_reports_honest_failure`（unit+contract ×2）：macOS RLIMIT_AS 语义，期望 memory_limit 实得 timeout；providers/ git 未改，环境性。
- `test_focus_honours_requested_frame_count`：053 T020 roi_too_large 预存（054 validation 已录）。
- `test_snapshot_report_artifact_feedback_and_release`：reasoning report schema 额外字段预存（054 已录）。
- `test_repository_baseline_is_real_and_default_gate_passes`：HEAD vs WORKTREE baseline 断言（提交后消解）。
- 密钥扫描 `topk_` 误报（§1）。

**055 曾引入并已修复的回归**：`test_kv_cache_and_budget_054.py::test_single_video_tool_scoping_trims_irrelevant_tools`——US6 初把 `memory_recall` 加入 base keep，单视频工具线缆 9505 > 054 KV-cache 阈值 8845。修复：`memory_recall` 收窄到多视频会话 keep（跨视频记忆工具本色，与 investigate_source/reid_compare 同口径），单视频记忆仍经 GET `/api/agent/memory/search` 可达；修后该测试转绿，055 测试集 162 全绿。

## 6. 收口状态

**离线实现完成 63/65**（T031 真实基线 / T059 T096 BLOCKED 待网关+素材；T061–T064 Polish 完成）。
- T061 全门禁：dispatch `dbc4c5f9` 不变 / 架构 WORKTREE OK（163 文件 wiring 8/8 count_growth=0）/ i18n missing=0（697 键 1544 对）/ 密钥 0 新增命中 / 055 测试集 162 全绿 / 全量剩 5 预存失败。
- T062 文档：AGENTS.md 055 节已加（真实状态+BLOCKED+不得宣称）。
- T063 注册表：055 状态更新「离线实现与门禁完成」+ 变更日志。
- T064 本文件收口。
- **待用户实跑**：T031 N×30min 真实基线（≥4 路≥1800s 素材+网关，`scripts/eval_region_baseline.py` 就绪）、T059 T096 混合源重跑（网关+road+rail 素材）、多机位独立 GT 采标。
## 7. 真实素材测试（2026-11-24，用户授权，进行中）

用户以桌面 LTA 地铁站素材（`~/Desktop/videoTest/`）授权真实网关测试。本节记录真实 API 证据；模型勘查结果待 run 终态后补录。

### 7.1 素材与入口（真实产品路径）

- **素材**：HGN（后港）站同一 DVR（HGN-DVR03）4 机位、同一拍摄窗 2026-07-29 15:00–15:30（SGT，Asia/Singapore）：113 PC 1 / 114 B2ECP01 / 115 PC 2 / 222 PC 6。
- **时长诚实声明**：ffprobe 实测 **1799.94–1799.96s**，低于 1800s long_30m 阈值 0.04–0.06s ⇒ 平台 duration 桶为 **long**，非严格 long_30m。SC-003 严格口径仍 provisional；本测试是近 30min long 桶真实基线。
- **入口**：3 路经 `POST /api/videos` HTTP 直传（与界面同一接口；先前的离线登记已软删清理），222 PC 6 复用库中已有行 `v_4d9cff9f805b373c`。video_ids：`v_a98cf37998353d1d` / `v_a3d17606682ee280` / `v_18126bb635a615a6` / `v_4d9cff9f805b373c`。
- **元数据**：`repo.update_video_metadata` 写 camera_id/site_id=HGN/capture_time/timezone（与集成测试同一入口；上传接口本身不收相机字段）。
- **区域组**：`POST /api/regions/groups` → `rg_a682a20015534ddb`（后港地铁站区域 / Hougang MRT Station Region），4 机位经 `POST .../cameras` 关联（201×4）。

### 7.2 US4 墙钟对齐真实证据（零模型，已完成）

`POST /api/regions/timeline {group_id}`：
- **标定前**：4 items alignment=unknown、wall_start/end=null、uncertainty_s=60、lower/upper ±60s 扩窗、unaligned_sources=4（reason=clock_offset_unknown）——有拍摄时间但无标定记录时不声称对齐（FR-016 诚实降级）✓
- **标定后**：4 路经 `POST /api/regions/calibrations` 声明 shared（offset_source=manual，basis 双语注明「同一 DVR 多通道同步录像、用户声明非实测」）→ 4 items alignment=shared、unaligned=0、uncertainty=0、wall_start=2026-07-29T07:00:00Z（=15:00 SGT）；222 PC 6 正确早 3s（06:59:57Z，文件名 145957）✓

### 7.3 四路联合勘查（真实网关，进行中）

- `POST /api/agent/chat` + `Prefer: respond-async`，mode=auto、effort=high（explicit）、4 video_ids → **202**，`run_2e926c7072edee65`，conversation `c_c9ce038fa5893d72`，executed_mode=investigation_session。
- 问题：区域级异常联合分析（闯入/拥挤/遗留物/可疑），逐路覆盖声明。
- 监控：`var/region_test_monitor.py`（60s 轮询 run events，终态写 `var/region_test_final.json`）。
- **聊天异步路径结果（18:06 终态 completed，但降级——真实缺口，如实记录）**：
  - 真实模型工作发生：deepseek-v4.1-flash，输入 2,443,376 / 输出 18,312 token，199 条工具轨迹（inspect_video_window×30 / detect_window×23 / count_instances×4 / recall_observation×138 / probe_scene×2 / read_frame_text×2），网关零错误，elapsed 477s。
  - **缺口 1：跨源子勘查未派发**——`investigate_source` 调用 0 次；模型把 4 路当扁平观察集，无逐源子调查。
  - **缺口 2：覆盖聚合单视频化**——not_fine 只记第一路 0–1799.957s，终答声明"全片未细看"（与实际 61 次取证矛盾）；claims=0，答案文本泄漏重入模板（"I'll re-check the disputed points…"），非结论。
  - **缺口 3：区域案卷未生成**——`region_dossier_summary=null`，事件流零 region_* 事件；区域投影接线只在同步响应构建器（agent_api.py:1781），异步 `_build_chat_payload` 缺接线；A4 自动融合未触发（chat 走扁平会话，非 compose_dossier）。
  - payload 自带 `execution_consistency=bypass_pending_migration` 诚实标注（A4 聊天迁移未完成）。
  - **纠正先前声明**：「离线已串通」基于 fixture/同步路径测试，对真实聊天异步 N>1 路径**过度宣称**；该路径当前不产区域案卷，属已知未完成迁移，不是 055 新引入回归。
  - 成本/覆盖数字如上，无 GT 不作准确率声明。

### 7.4 已完成路径验证：/api/agent/investigate（200，263s，机制通但质量受限）

同 4 路经 `POST /api/agent/investigate`（真实子执行器 + A4 for-each + 三态合并 + 自动区域融合），18:08→18:12，**263s**，status=ok。

**机制实证（真实运行，非 fixture）**：
- `execution_consistency=unified_video_loop`，migration=for_each_loop_wired，real_executor_wired=true，children_submitted=4 / skipped=0。
- 调度：bounded_gather，effort=high，parallel_cap=2，**peak_concurrency=2**（真实并行），serial_fallback=false。
- effort 投影：long 桶（1799.957s），per_source max_model_calls=144 / max_iterations=36 / max_wall_s=660 / max_parallel_children=2，provisional=true。
- 区域时间线：4 源 alignment=**shared**（用了 §7.2 登记的标定），wall 07:00:00Z，uncertainty=0 ✓。
- 区域融合：**model_calls=0**（零模型确定性归约器 ✓），persisted 2 融合事件（fevt_9adff58a…/fevt_83811789…）+ **corroborations_written=2**，id_map 落库。
- 区域案卷：status=**partial**；per_source 覆盖六分区（inspected 30s/128s，sampled ~1770s/1672s，failed 0）；cross_source_candidates=0。
- 成本双账：parent model_calls=0 / cpu 118.3s / wall 262.9s；child v_18126… 7 calls / 1,538,353 in / 2,307 out / wall 171.9s；child v_4d9c… 9 calls / **0 in / 0 out（token 记账缺口）** / wall 91.0s。
- 合并：overall insufficient_evidence（agree 0 / conflict 0 / insufficient 1）。

**真实缺口（与聊天路径同源）**：
- **2/4 子勘查 failed**（v_a3d17… 114 B2ECP01、v_a98cf… 113 PC 1）：error="取证循环失败"。日志证实二者**真实取证发生**（dense_frames 1724–1750s 等，详细观察：无越线、无拥挤、长椅小物体待 zoom）——但 `child_view_from_reply` 判 `ok = reply.ok and bool(text)`，**ReAct 终答合成阶段未产出最终文字** ⇒ claims=0 ⇒ failed。与 §7.3 聊天 claims=0/重入模板泄漏**同根因**：长时多窗口勘查的 wrap-up 可靠性（050/051 家族）。
- **2 融合事件缺证据三元组**（宪法 I：帧区间/测量/模型原话）⇒ 诚实排除正文、进已知局限（门禁按设计工作）；子勘查产自由文本 claim 而非结构化 Event v4（camera_id/subject_key），融合可去重但正文空。
- token 记账缺口（v_4d9c child 9 calls 0 token）。

**结论**：055 区域机制（并行子勘查/墙钟对齐/零模型融合/案卷/覆盖成本双账）真实通电；**端到端质量受 wrap-up 可靠性与证据三元组产出限制**，dossier partial。无 GT，不作准确率/召回声明；融合事件仅在局限段，不宣称区域异常结论。

### 7.5 聊天异步 N>1 缺口（待修复，需用户确认范围）

1. 异步 payload 构建器补区域投影接线（`_region_dossier_summary`，与同步路径同口径）。
2. 多视频会话的逐源覆盖聚合（coverage/unseen 按 source 分账，非单视频时基）。
3. 多视频 wrap-up 结论合成（claims 产出 + 禁止重入模板泄漏为终答）。
4. 跨源子勘查派发义务（investigate_source 提示/策略引导，或 N>1 转 A4 for-each 真实子执行器）。
- 修复须过四门 + 新增回归测试；涉及受指纹符号须显式评审 baseline。

## 8. 修复轮真实复跑验证（2026-11-24 晚，T066–T072）

用户授权「4 项全修」后实现并重跑同 4 路 HGN 素材（真实网关）。

### 8.1 修复内容
- **T066 项2**：`_apply_region_summary` 同步/异步同口径区域投影接线（agent_api.py），契约回归绿。
- **T067 项1a**：`wrapup_synthesis.py` + `runtime.run` 截断/通用失败兜底综合（fork fix-wrapup-coverage）。**lead 复跑发现并修正**：初版仅对截断类（budget_exceeded/timeout/iteration）触发，真实子勘查失败码是通用 `agent_run_failed`（reason=failed）→ 不触发；放宽 `_is_truncation_reason` 含通用 failed（观察存在门保证不掩盖无证据失败；no_model/disabled/tool_policy_violation/sdk_unavailable 仍排除）。
- **T068 项1b**：`session/runtime.py` `_harness_result_observation_envelopes` 兼读 harness tool_trace/rail_events 真实观察（fork fix-chat-synthesis），21 测试绿。**诚实边界**：真实 run 工具轨迹多为精简形态（observation_not_found/invocation_rejected/裸工具名），富观察在 041 detection 结构无文本字段，兜底在携带真实观察信封时触发。
- **T069 项4a**：`multi_video._detector_measurement` 搬真实 detect_window/count_instances/measure_gap 测量进 claim.measurement，5 测试绿（confirmed 门不放宽）。
- **T070 项3**：`Reply.per_source_coverage` 多视频逐源覆盖（assistant.py 声明字段 + meta 序列化，单视频形状不变）。
- **T071 项4b**：失败 Reply token 记账（`_reply_usage` 优先 result.usage 回退 scope.cost_entries）。
- 受指纹符号 `PanoptesAgentRuntime.run` 889745b0→76cde8b4 显式评审入 baseline；dispatch dbc4c5f9 不变；四门绿。

### 8.2 investigate 路径复跑（258s，status=ok）
- **子勘查 3/4 completed**（claims=1）：v_18126 wall 167s / v_4d9c 114.5s / v_a3d17 133.3s；**v_a98cf failed**（wall 10.1s、0 调用、覆盖全 unknown——首调用前快速失败，疑似瞬时网关错误，非综合问题）。对比修复前 2/4→0/4→**3/4**。
- **token 记账修复实证**：completed 子勘查 in=11640/9267/11337、out=2579/3860/2353（修复前 0）。
- **融合**：fused_event_count=3、corroborations 落库、model_calls=0 ✓。
- **逐源覆盖**：3 源 inspected=128s / sampled≈1672s；v_a98cf unknown=1799.96s（失败如实）。
- **案卷正文仍 0（诚实门正确阻挡，非 bug）**：本次子勘查只用 inspect_video_window 视觉观察，**未调 detect_window 测量工具** → claim.measurement=None → 三元组缺测量 → body_eligible=False 进局限。且子 claim subject_key=claim_id（逐源唯一）→ 跨机位不聚类佐证（merge insufficient_evidence）。**不放宽门**；正文需测量证据或共享 subject_key 的跨机位佐证，属证据粒度/模型工具选择问题，留后续。

### 8.3 聊天异步路径复跑（run_73636b4e832ec2bb / c_d07bbaf3d3d5ee42，degraded）
- **项2 异步区域投影生效 ✓**：写回消息含 region_dossier_summary（source_count=4、timeline_items=4 全 shared 对齐 wall 07:00Z、222 PC 6 早 3s），dossier_summary.region_source_count=4。修复前 null。
- **结论仍 degraded（剩余深层阻塞，非本轮 wrap-up 修复范围）**：终答仍泄漏重入前导语（"我改用分段粗扫接口再试一次"）、claims=0、stop_status=unknown。根因实证：聊天会话路径 `inspect_video_window` 被 **invocation_rejected ×35**（会话 rail 拒绝调用，reason 空）→ 无真实观察摄入 → 综合无输入不触发。investigate 路径（runtime.run 直连，不经会话 rail）同工具正常 ⇒ 这是**会话工具接受/rail 集成**的独立深层 bug，需另查 session_tools 与 ToolObservationHook 接受策略，非综合兜底可解。
- fused_event_count=0（聊天扁平路径不跑 A4 融合）；per_source_coverage=null（项3 下游聊天投影尚未接线，Reply 字段已就绪）。

### 8.4 诚实边界
- 3/4 非 4/4；1 路瞬时失败如实记录。案卷正文空是证据粒度（视觉-only、唯一 subject_key）所致，诚实门按设计工作，**不宣称区域异常结论**；无 GT 不作准确率声明。综合兜底真实网关质量已实证（子勘查产出结论），但融合正文需更丰富测量/佐证证据。
