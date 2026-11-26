# Tasks 058 · 单主脑视频调查工作区

> 配套 [spec.md](spec.md) / [plan.md](plan.md)。原则：先止血→通电一条完整链→GT 门控逐个加算子。
> 每批改动走四门 + 受指纹符号显式评审；绝不 git add -A；无 GT 不宣称准确率。

## P0 止血

- [X] **P0-A 记账与拒绝链**（不碰 run 装配指纹，仅 HarnessRuntime.run 内部失败语义）
  - [X] `_reply_usage` 读嵌套 `entry["usage"]`（agent_runtime.py:6031）；单测改用真实 `cost_entry()`
  - [X] `InvocationError("invalid_arguments")` 透传字段路径+规则（invocation.py:562）
  - [X] `policy._summary` 兼读 code/message（message 可为 {zh,en}），摘要不再空（policy.py:64）
  - [X] `policy.wrap` 对返回（非 raise）错误载荷记 ok=False（_outcome_status，同步+异步）
  - [X] 迭代触顶/SDK error 不伪装 ok=True，诚实 raise BudgetExceeded（harness/runtime.py:642）
  - [X] HarnessRuntime.run 指纹 50e095ac→133e089d 显式评审入 043 baseline（count_growth=0）
  - [X] 回归 test_p0_rejection_chain_058.py 5 绿 + test_wrapup_synthesis_055.py 16 绿
- [X] **P0-B 视觉工具参数面**（_make_tools 指纹 14fb6ee8→80f9cdfb 显式评审，count_growth=0）
  - [X] inspect_video_window 加 video_id（_owned_video 解析，体内 10 处 eyes_video→target_video）；接受提示词所教 layout/adaptive_dedup 作显式覆盖（根治拒绝×35）；roi nullable 留后续（主拒绝因已修）
  - [X] read_frame_text 真正按 video_id 取片（agent_runtime.py:4199）
  - [X] scan_video_segments 对真实视觉段发射 session_observations（仅 vision_used+summary+timestamps，纯运动段不伪造）
  - [X] detect_window ToolMessage 净化裁 tracks（session/runtime.py:2515）+ 回归 test_p0b_tracks_truncation_058.py 2 绿
  - [X] 回归 test_p0b_visual_tool_params_058.py 3 绿（签名+schema input_params 双验）；全量 unit 仅 3 预存失败零新增回归
- [X] **P0-C recall_observation 死循环**：结构化观察（detect/measure 无 prose）构造可回读摘要入缓存（根治 VWM 广告 obs_id 却 recall 恒 not_found）+ 同 obs_id 重复回读去重提示（仍 found 非错误环）；豁免保留防闸门死锁（session/runtime.py:2452/2790）；回归 test_p0c_recall_loop_058.py 2 绿，无指纹差异
- [X] **P0-D A4 investigate 切 session 合规子执行器**：_multi_child_runner→multi_video.session_child_runner（复用 T018 模块级 _make_child_investigation_provider，同一 InvestigationSession+VWM+成本隔离+独立 transport）；child_view_from_session_result 从观察信封重建覆盖图复用 child_view_from_reply；杀 legacy runtime_child_runner plain ReAct 1M 崩溃路径；mount_agent_api 6f24af94→9cd4d86d 评审；test_p0d_session_child_058 4 绿 + T024 跨源集成绿 + investigate API/模式 18 绿；**追加 parent 修复**：A4 子勘查传 parent_investigation_id=""（顶层 root，避免伪造 parent 触发 store.create_session SessionNotFound/not_found）
- [X] **P0-E 跨机位 subject_key 共享 + 阴性→覆盖层 + T010 诚实勾选**：_semantic_track_from_views 接 group_id，无显式键的 claim 共享 region:{group_id}（zone_region，同区域观察聚类为候选非身份确认；无 group 退回 claim_id 不假聚类）；纯阴性观察（无测量+负向词+非 confirmed）排除出融合事件→coverage.negative_findings；T010 [X]→[ ] 诚实修正（fan-out 未实现，仅 capability_gap）；test_p0e_subject_key_058 6 绿，无指纹差异
- [X] **P0-F 仓库清理**：test_dbg_055.py 移除（核实无断言）/ docs/design/README.md 状态索引 / DB vacuum 暂缓（活库风险，需停服+确认）；全量 unit 累积回归仅 3 预存失败零新增回归
- [ ] **P0 验证**：四门 + 指纹评审 + 单测全绿（离线已完成，零新增回归）+ 真实 4×HGN 复跑（**部分成功**：0 崩溃/0 not_found/子真产 claims 已证实；融合/聚类/记账待稳定重跑完成——首跑 not_found 已修[parent 空]，第二跑服务器进程被回收+墙钟>15min；托管 job 重跑进行中）

## P1 通电一条完整链
- [ ] catalog BUILD 接线 + 二进制 ANN（去 scan_limit）+ tracklets + ONE 原语族 + 单级 spine
- [ ] dispatch_parallel_inspect（compound skill，Semaphore 4-6+LPT）
- [ ] 三区硬上下文强化 + 焦点 CaseBoard + 四层案卷
- [ ] 取消 SubagentRail 50% 几何衰减（独立显式配额）
- [ ] P1 验证：4×HGN 编译覆盖/漏斗收缩/原语 precision 实测/案卷非空诚实分层/重基线

## P2 GT 门控逐个加算子（一次一个，测出增益才默认开启）
- [ ] 暗房物理多帧融合（静态刚性 ROI 优先）+ 双轨溯源
- [ ] OSNet-AIN ReID GT > omni_v1（20-30 组真实跨机位）
- [ ] 条件 Part-ReID / 局部 DINOv2+SuperPoint-LightGlue / 神经超分
- [ ] 开放词汇/SAM2/RTMPose Provider 激活

## 预存失败（零归因 058，记录在案）
- test_repository_baseline_is_real_and_default_gate_passes：HEAD vs 未提交工作树，**提交后转绿**（055 评审证据已记录）
- test_memory_limit_reports_honest_failure：沙箱墙钟-vs-内存计时环境性
- test_focus_honours_requested_frame_count：053 T020 roi_too_large 预存