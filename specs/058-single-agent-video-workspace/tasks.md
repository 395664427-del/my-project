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
- [ ] **P0-B 视觉工具参数面**（碰 _make_tools/run 指纹，需评审）
  - [ ] inspect_video_window 加 video_id（_owned_video 解析）；签名↔提示词↔schema 对齐 layout/adaptive_dedup；roi nullable
  - [ ] read_frame_text 真正按 video_id 取片（agent_runtime.py:4199）
  - [ ] scan_video_segments 发射 session_observations（agent_runtime.py:3082）
  - [X] detect_window ToolMessage 净化裁 tracks（session/runtime.py:2515）+ 回归 test_p0b_tracks_truncation_058.py 2 绿
- [ ] **P0-C recall_observation 死循环**：缓存 detect 观察 + 同 obs_id 去重 + 单轮软上限（session/runtime.py:2452 / policy.py:97）
- [ ] **P0-D A4 investigate 切 session 合规子执行器**（agent_api.py:1244→T018 _make_child_investigation_provider），杀 legacy 1M 崩溃路径
- [ ] **P0-E 跨机位 subject_key 共享**（multi_video.py:188 / region_fusion.py:440）+ 阴性→覆盖层 + T010 诚实勾选
- [ ] **P0-F 仓库清理**：test_dbg_055.py 移除 / DB 瘦身 / 8 篇设计文档标状态
- [ ] **P0 验证**：四门 + 指纹评审 + 单测全绿 + 真实 4×HGN 复跑重设干净基线（0 崩溃/0 拒绝/记账<5%）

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