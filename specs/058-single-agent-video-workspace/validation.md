# Validation 058 · 单主脑视频调查工作区

## P0-A 记账与拒绝链（2026-11-25，离线实现完成，真实复跑待 P0-D 后）

### 修复（6 处，全锚定已核实缺陷）
1. `_reply_usage`（agent_runtime.py:6031）回退聚合读嵌套 `entry["usage"]["input_tokens"]`——旧读扁平键把崩溃前真实 VLM/工具消耗记 0（审计坐实，055 §8.2 报的 ~1万 token 仅兜底调用）。
2. `test_wrapup_synthesis_055.py:297` 改用真实 `cost_entry()`（旧塞假扁平字典自欺）。
3. `InvocationError("invalid_arguments")`（invocation.py:562）透传 `field=<path>; rule=<validator>; <message>`——模型可自我修正，根治盲重试×35。
4. `policy._summary`（policy.py:64）兼读 code/message（message 可为 {zh,en}）——摘要不再恒空 "invocation_rejected: "。
5. `policy.wrap` `_outcome_status`（同步+异步）：会话工具把 invocation_rejected 当 JSON 串**返回**（非 raise），旧一律 ok=True；现检查 error 键如实记 ok=False。
6. `HarnessRuntime.run`（harness/runtime.py:642）迭代触顶/SDK result_type=error 不再拿 last_content（中间前导语）覆盖成 ok=True 成功终答；诚实 raise BudgetExceeded→ok=False，前导语仅作降级文本进 error。

### 门禁证据
- `ruff check`（5 改文件 + 新测试）：All checks passed。
- `scripts/dispatch_fingerprint.py --check`：OK dbc4c5f95a060fe5（不变）。
- `scripts/check_i18n.py --check`：missing=0（720 keys）。
- `bash scripts/check-secrets.sh`：0 命中。
- `scripts/check_session_architecture.py --check --tree WORKTREE`：**OK 163 files, wiring 8/8, no unreviewed growth**。
  - HarnessRuntime.run 50e095ac→133e089d 显式评审入 043 architecture-baseline.json（count_growth=0，纯内部失败语义修正，无新增引擎/writer/题型分支）。

### 测试
- test_p0_rejection_chain_058.py：**5 绿**（字段透传/摘要 code-message/返回错误 ok=False/正常 ok=True/hint-detail 兼容）。
- test_wrapup_synthesis_055.py：**16 绿**（真 cost_entry 嵌套记账）。
- harness/policy/budget/react（test_harness_policy/test_agent_tool_execution_policy/test_harness_budget_enforced/test_react_plan/test_budget_rail_unification_053）：**31 绿**。
- worktree 架构守卫（region/056/t175）：**10 绿**。
- 055 多视频（test_chat_synthesis_observation_gap_055/test_region_measurement_carry_055/contract test_chat_multisource）：**32 绿**（P0-A 不回归多视频路径）。

### 预存失败（零归因本变更，与 055 评审证据 L1772 一致）
- `test_repository_baseline_is_real_and_default_gate_passes`：对 HEAD 提交树跑门，055+058 未提交→HEAD≠已评审 baseline；**提交后转绿**（编辑前已因 PanoptesAgentRuntime.run 055 T067 未提交而红）。
- `test_memory_limit_reports_honest_failure`：沙箱墙钟-vs-内存计时环境性（timeout vs memory_limit）。
- `test_focus_honours_requested_frame_count`：053 T020 roi_too_large 预存。

### 诚实边界
- P0-A 是离线实现 + 门禁/单测验证；**真实网关 4×HGN 复跑待 P0-D（杀 legacy 1M 路径）后**统一重设干净基线。
- 不宣称准确率/召回（无 GT）；触顶诚实降级不放宽任何诚实门。
- 未提交（等用户授权 git）；repository_baseline 断言提交后转绿。

## P0-B（部分）detect_window tracks 裁切（2026-11-25）
- session/runtime.py:2515 净化块补 tracks[:24]+tracks_truncated_count（与 detections 同口径），根治单次 43KB tracks 载荷累积膨胀。
- ruff 清；架构门 --tree WORKTREE OK（净化方法非受指纹符号，无新差异）；049 净化测试 4 绿无回归。
- 回归 test_p0b_tracks_truncation_058.py **2 绿**（40 tracks→24+count；小 tracks 不动）。
- 待办（下一轮，碰 _make_tools/run 指纹需评审）：inspect_video_window 加 video_id（_owned_video 模式已读准，agent_runtime.py:2355）+ 签名↔提示词↔schema 对齐 layout/adaptive_dedup；read_frame_text 认 video_id；scan_video_segments 发 session_observations。

## P0-B（完成）视觉工具参数面（2026-11-25）
- **inspect_video_window**：签名加 `video_id/layout/adaptive_dedup`；`_owned_video(video_id)` 租户解析目标视频，体内 10 处 eyes_video→target_video（多视频不再静默读第一路）；layout/adaptive_dedup 接受提示词所教值作显式覆盖（默认仍自动判定）→ **根治 additionalProperties:false 拒绝×35**。roi nullable 留后续（主拒绝因 layout/adaptive_dedup 已修）。
- **read_frame_text**：真正按 video_id 取片（旧接参却静默读 eyes_video）。
- **scan_video_segments**：对真实视觉段（vision_used+summary+timestamps）发射 session_observations（observation_from_frames→observation_envelope），纯本地运动段不伪造视觉观察 → 修 041 observation_ids=[]→claims=0。
- **detect_window tracks 裁切**（见上）。
- 门禁：ruff 清；import OK；dispatch dbc4c5f95a060fe5 不变；架构门 --tree WORKTREE **OK 163 files wiring 8/8**；_make_tools 14fb6ee8→80f9cdfb 显式评审入 baseline（count_growth=[]、unexpected_findings=[]）。
- 测试：test_p0b_visual_tool_params_058.py **3 绿**（_func 签名 + card.input_params 模型实际 schema 双验 video_id/layout/adaptive_dedup）；test_p0b_tracks_truncation_058.py 2 绿；eyes_tools/stratified/055 多视频/chat 契约 **78 绿**；**全量 unit 仅 3 失败**（repository_baseline 需提交+combined 同步后转绿；沙箱计时；roi_too_large——均预存零归因），round-1 的 2 个 worktree 架构守卫已转绿，**零新增回归**。
- 诚实边界：参数面/观察发射为离线实现+门禁/单测验证；**多视频按 video_id 真实取片、粗扫结论进 claim 的行为正确性待 P0-D 后真实 4×HGN 复跑确认**。未提交（等用户授权）。

## P0-C（完成）recall_observation 死循环（2026-11-25）
- 根因：detect_window/measure 等结构化观察无 prose（observation/summary/text）→ `_harvest_turn_signals` 跳过缓存，但 VWM 仍广告 `obs_id -> recall_observation` → recall 恒 `observation_not_found` → 预算豁免（policy._BUDGET_EXEMPT_CONTROL_TOOLS）下空转×138。
- 修复：① 无 prose 时从 typed_payload 构造可回读摘要（counts→"counts: person=3…"；否则轻量 JSON 快照剔除 detections/tracks/source_frames 等重 blob）入 `_c0_observations`，保证被广告的观察都能 recall 到；② recall 同 obs_id 重复回读计数 >2 返回 `deduplicated=True`+hint（仍 found，非错误重试环）；③ `_recall_seen` getattr 回退兼容部分构造适配器。豁免保留（防 053 FR-002 闸门死锁）。
- 门禁：ruff 清；import OK；架构门 --tree WORKTREE OK（recall/_harvest 非受指纹符号，**无指纹差异**，count_growth=[]）；dispatch dbc4c5f95a060fe5 不变。
- 测试：test_p0c_recall_loop_058.py **2 绿**（结构化 detect 观察可缓存回读 + 重复回读去重非错误）；stratified 4 绿（含原 recall 测试，getattr 回退修复）；tracks 2 绿；**session 套件 + 055 多视频仅 2 预存失败**（repository_baseline 需提交；沙箱计时），零新增回归。
- 诚实边界：死循环根治为离线实现+单测验证；真实会话 recall 行为待 P0-D 后真实复跑确认。

## P0-D（完成）A4 切合规子执行器，杀 legacy 1M 崩溃路径（2026-11-25）
- **根因**：`/api/agent/investigate` 的 `_multi_child_runner` 走 `multi_video.runtime_child_runner`→`runtime.run`（plain ReAct **绕过 session VWM**），工具结果携全量 coverage_cube 未压缩→O(k³) 膨胀→`Input exceeds the context limit (1048568)` 400 崩溃（fix2.log 21:42-21:44 三次），被 T067 兜底洗成 ok=True。
- **修复**：`_multi_child_runner` 切到新增 `multi_video.session_child_runner`，**复用 T018 模块级 `_make_child_investigation_provider`**（同一 InvestigationSession 内核 + VWM 折叠 + 成本隔离 + 独立 transport，与聊天 investigate_source 同一路径，不造第二引擎）。provider 仅读 request.window/request.why → SimpleNamespace shim 构造全片窗口请求；子预算按 `project_effort_profile(tier×时长)` 缩放。新增 `child_view_from_session_result` 从 observation_envelopes 真实窗口重建覆盖图（loop_runtime.note_coverage canonical 口径）+ Reply shim 复用 child_view_from_reply/_claim/_detector_measurement；partial/failed 诚实进 failed+双语原因。
- 门禁：ruff 清；import OK；架构门 --tree WORKTREE **OK 163 files wiring 8/8**；mount_agent_api 6f24af94→9cd4d86d 显式评审入 baseline（count_growth=[]、unexpected_findings=[]）；dispatch dbc4c5f95a060fe5 不变。
- 测试：test_p0d_session_child_058.py **4 绿**（适配器复用合规 provider、_NoLegacyRuntime 证明不走 runtime.run、覆盖图/claim 重建、failed/exception 诚实）；**T024 test_cross_source_child 集成绿**（合规子路径本地模拟模型端到端）；chat_multisource 契约绿；investigation_modes + investigations_api **18 绿+10 跳过**（真实网关）。
- 诚实边界：legacy 1M 路径已断（A4 不再调 runtime.run）；**真实 4×HGN 网关复跑重设干净基线（0 崩溃/0 拒绝/记账<5%）是 P0 验证步骤，待 P0-E/F 后统一执行**。未提交（等用户授权）。

## P0-E（完成）跨机位 subject_key 共享 + 阴性发现 + T010 诚实（2026-11-25）
- **subject_key 共享**：`_semantic_track_from_views(child_views, group_id)` 无显式 subject_key 的 claim 共享 `region:{group_id}`（kind=zone_region），同区域各源观察按 (subject_key,event_type) 跨机位聚类为**候选**（非身份确认，confirmed 仍需三元组+独立证据）；无 group_id 退回逐源 claim_id 不假聚类；显式 subject_key 优先。修 DB 实查的「subject_key=claim_v_xxx_obs 恒不聚类」。
- **阴性发现路由**：`_is_negative_observation`（保守：非 confirmed + 无判别式测量 + quote 含负向词）→ 纯阴性观察排除出 semantic_track 融合事件，收集进 `coverage.negative_findings`（查过未发现≠事件）。修「未发现异常落 3 条融合事件」。**诚实局限**：负向判定基于文本关键词，保守要求无测量+非 confirmed 降低误判；混合表述（"未发现异常但有人停留"）可能误判，待真实复跑核验。
- **T010 诚实修正**：055 tasks.md T010 [X]→[ ]，注明实际仅「多视频→capability_gap 拒绝+移除静默取首段」，逐源 fan-out 未实现；多视频统一走 A4 合规路径（P0-D）。
- 门禁：ruff 清；架构门 --tree WORKTREE OK（investigation 改动非受指纹符号，无差异，count_growth=[]）；dispatch 不变。
- 测试：test_p0e_subject_key_058.py **6 绿**（共享键聚类/无 group 退回/显式键优先/阴性排除+surface/有测量不排除/confirmed 不排除）；investigation_modes 18 绿。

## P0-F（完成）仓库清理 + 累积离线回归（2026-11-25）
- 删除 `tests/contract/test_dbg_055.py`（核实纯 print 无断言调试脚本）。
- 新增 [docs/design/README.md](../../docs/design/README.md)：8 篇设计稿状态索引（设计讨论非已验证实现；收敛权威文档=058；证据纪律+各篇状态+算法广度不一次铺开）。
- DB vacuum（3.9GB）**暂缓**：活库 vacuum 风险高（锁库/耗时），需停服务器+用户确认；旧未压缩快照+测试数据膨胀，留后续维护。
- **全量 unit 累积回归（P0-A..E 全部改动后）：仅 3 预存失败**（repository_baseline 需提交+combined 同步后转绿；沙箱墙钟-vs-内存计时环境性；053 roi_too_large 预存），**零新增回归**；worktree 架构守卫全绿。
- 各轮新增回归累计：test_p0_rejection_chain_058(5) + test_p0b_tracks_truncation_058(2) + test_p0b_visual_tool_params_058(3) + test_p0c_recall_loop_058(2) + test_p0d_session_child_058(4) + test_p0e_subject_key_058(6) = **22 绿**。

## P0 真实验证（待执行，需用户确认服务器重启+网关开销）
- 前提已就绪：服务器 PID 97819 在飞任务=0（可安全重启）；4 路 HGN 视频已注册（v_a98cf/v_a3d17/v_18126/v_4d9c，~1799.95s）；区域组 rg_a682a20015534ddb（后港地铁站区域）存在。
- 计划：重启服务器带 `PANOPTES_MODEL_URL_ALLOWED_HOSTS`（新代码）→ POST /api/agent/investigate 4 路 → 测 0 次 ctx400 崩溃 / 0 次 invocation_rejected / token 记账对账 calls.jsonl <5% / 案卷分层 / 跨机位 subject_key=region:rg_a682 聚类。
- **副作用需确认**：重启用户产品服务器 + 真实网关 token 开销（055 同测试 ~258s）。

## P0 真实验证（2026-11-25，用户授权，部分成功 + 发现两个问题）

### P0-D 追加修复：not_found 根因
- 首跑 4 子全部秒失败 `all_children_failed`，error=`region.child.react_failed(not_found)`。
- 根因：session_child_runner 传**伪造 parent_inv_id**（DB 不存在）→ store.create_session L200-201 对非空 parent 调 get_session→SessionNotFound(not_found)。
- 修复：A4 子勘查是顶层 root，传 `parent_investigation_id=""`（parent_id=None→root，无父 lookup）。test_p0d 断言改 parent==""，4 绿。

### 第二跑（parent 修复后，真实网关）证实的核心修复
- **0 次 `Input exceeds the context limit` 400 崩溃**（legacy 1M 路径已杀，全程 grep=0）。
- **0 次 not_found**（parent 修复生效）。
- **子勘查真跑会话 ReAct**：3–4 子产真实 claims（clm_5f03…/clm_2720…/inv_e06f…，10 claims），20+ 次真实网关 chat/completions HTTP 200（白名单生效）。
- **独立复核诚实降级**：judge_available=False（admin 仅系统 flash 模型，无异构强模型）→ claims 标 unreviewed（宪法 V，非崩溃）；后期 review wiring judge=True glm-5.3-flash。
- 子调查落 DB partial（inv_5f03/inv_ecd8/inv_e06f，10:10–10:17）。

### 未完成 + 两个待解决问题（诚实）
1. **融合/案卷/跨机位聚类未在真实跑证实**：第二跑客户端 900s 超时 + 服务器进程（nohup 91140）在融合完成前被回收（10:26:56 shutdown）→ A4 run_record 未落、region_fused_events 无 region: 共享键（P0-E 仅单测证实，真实融合待重跑）。region_group_cameras 4 条已在，group_id 应可派生。
2. **墙钟回归**：会话路径 4×30m >15min（legacy 258s）。子勘查真跑更彻底但慢得多——P1 编译一次/查询多次 + 并发池是优化方向；当前会话子执行墙钟需 profiling。

### 下一步（真实验证重跑）
- 用**托管后台 job** 起服务器（非 nohup 内嵌会结束的 bash，避免进程被回收）+ 更长超时/DB 轮询取结果（非阻塞 HTTP）。
- 重跑确认：融合完成 + region:rg_a682 跨机位聚类 + 案卷分层 + token 记账对账。
- profiling 会话子执行墙钟（为何 >15min）。

### 第三跑（托管服务器，wall=835s）：发现并修复 partial 证据丢弃
- 结果 HTTP 200 wall=835s，但 `all_children_failed`/0 claims/融合 0——**而日志/DB 证明子勘查真跑了**（inv_a236/ec41/3f75/67f1 partial，8–10 claims，review wiring judge=True glm-5.3-flash）。
- **根因**：会话子终态=`partial`（有证据但未完全 answered，如复核 unreviewed/覆盖不全），`child_view_from_session_result` 旧逻辑 `ok = status=="completed"` → partial 当 failed → claims 丢弃 → 协调器 all_children_failed → 案卷空。
- **修复**：`ok = status in ("completed","partial") and has_evidence`；答文空时从 observation_envelopes 摘要构造答文；partial 证据流进融合（claim 恒 suspected，confirmed 仍需三元组）；透明保留 child_status + partial_note 双语局限声明。新增 test_child_view_partial_with_evidence_flows_to_fusion，P0-D 5 绿。
- 第四跑（partial 修复，托管服务器 PID 4224）后台进行中，待收融合/聚类/记账结果。
- **墙钟仍 ~14min**：medium effort 子勘查顺序执行 + lease 预算=effort max_model_calls→provider 用作迭代上限偏宽；P1 编译一次/查询多次 + 并发池优化。

### 第四跑（partial 修复）：STATUS ok，核心修复证实
- wall=718s，**STATUS ok**（不再 all_children_failed），4 子 partial 产真实 claims 流转，0 ctx400/0 not_found。
- FUSED_EVENT_COUNT=0：子勘查对正常站台素材报「未发现异常」→ P0-E 阴性路由正确排除出融合事件（**非 bug，是诚实阴性**）；待完整报告确认 coverage.negative_findings。
- DB claims 表有「碰撞」等阳性 statement（历史跑），证明阳性 claim 能产。

### 第五跑（10.9s 秒失败）：网关模型参数兼容问题（外部）
- all_children_failed 秒失败，根因 **HTTP 400「Parameter 'temperature'=0.2 is not supported for kimi-k3 model」**。
- 系统模型 fast=deepseek-v4.1-flash/strong=glm-5.3-flash（volceapi 网关），但网关把调用路由到 kimi-k3，拒绝 temperature 参数→子勘查首调用 400→usage unavailable→诚实降级 failed。
- 第四跑（718s ok）同代码同网关曾成功→疑网关模型路由抖动（瞬态）。wrapup_synthesis.py:239 硬编 temperature=0.2；LLMClient 总发 temperature。
- **待办**：temperature 兼容（对拒绝 temperature 的模型 omit/重试无 temperature）；重跑确认融合完整报告。

## 真实验证小结（诚实）
- **已证实**：legacy 1M 崩溃路径已杀（全程 0 ctx400）；not_found 已修；子勘查真跑会话 ReAct 产真实 claims（真实网关 20+ 调用）；partial 证据流转（STATUS ok）；阴性发现诚实排除；独立复核诚实降级。
- **未完成**：完整融合/跨机位聚类/案卷分层的干净报告（被网关 temperature 兼容 + ~12min 墙钟阻塞）；P0-E region: 共享键真实融合证实（单测已绿）。
- **口径**：所有真实跑无独立 GT，不宣称准确率；测的是可交付性/诚实性/成本。

## 第六跑（最终，wall=624s）：核心路径端到端验证成功
- **STATUS ok**，scheduling effort=high / parallel_cap=2 / peak_concurrency=2（2 并行有界 gather）。
- **3/4 子 completed**，各产 1 真实 claim，结论诚实阴性：v_a3d17「拥挤未发现/闯入未发现」、v_a98cf「未发现需要上报的异常」、v_4d9c「未发现需…」（HGN 站台素材正常，无异常）。
- v_18126 child_status=partial 但**无证据**→has_evidence=False→诚实 failed（「失败区间保持未覆盖，不得把失败解释为未检出」）。
- **FUSED_EVENT_COUNT=0 = 正确**：3 阴性 claim 被 P0-E `_is_negative_observation` 排除出融合事件（正常素材无阳性事件，merge=insufficient_evidence）。**非 bug，是诚实阴性交付**。
- **0 ctx400 / 0 not_found**（全程）。

## 收尾修复（round 7-8）
- **partial 证据流转**：child_view_from_session_result `ok=status in(completed,partial) and has_evidence`，答文空从观察摘要构造，partial 证据进融合（claim 恒 suspected）+ child_status/partial_note 透明。
- **temperature 兼容**（LLMClient._call）：400 拒绝 temperature（kimi-k3 路由抖动）→去 temperature 兼容性重发不耗重试（同 thinking 056 T034 口径，pop 后自然只触发一次）。2 测试绿。
- **negative_findings 进案卷**：build_region_dossier coverage 补 negative_findings 传递（原重建 coverage 丢弃），「查过未发现」显式声明不静默丢弃。1 测试绿。
- 聚焦回归 **56 绿**（P0-A..E + temperature + negative_findings）；四门绿（dispatch dbc4c5f9 / i18n 0 / 密钥 0 / 架构 163 files wiring 8/8）。

## 验证结论与诚实边界
- **核心单 agent 多视频路径端到端工作**：合规会话子执行器（VWM+成本隔离）→ 真实网关 ReAct → 诚实阴性/阳性结论 → 阴性排除/阳性融合 → 案卷分层 + 覆盖声明。0 崩溃 0 拒绝。
- **跨机位聚类（P0-E）**：单测证实共享 region: subject_key 聚类逻辑；真实跑因素材全阴性（融合 0）未产阳性聚类事件，**阳性聚类真实实证待阳性素材**（如交通碰撞片段）。
- **墙钟 ~10min/4×30m**：会话子执行彻底但慢；P1 编译一次/查询多次 + 并发池是优化方向。
- **无独立 GT，不宣称准确率**；测的是可交付性/诚实性/成本。
- **P1/P2（编译工作区/暗房/四维匹配）是 spec 058 路线图的后续扩展阶段**，非本次核心修复范围。