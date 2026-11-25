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