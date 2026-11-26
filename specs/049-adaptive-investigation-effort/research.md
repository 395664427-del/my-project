# Phase 0 Research: 049 通用视频勘查投入度、智慧抽帧与上下文控载

**Feature**: `049-adaptive-investigation-effort`  
**Date**: 2026-11-19  
**Evidence Source**: 2026-11-19 `var/platform.db` 真实 041 Trace（`inv_e25b1e64e83284a162f304a5` 15m 车流、`inv_db7e61601c1fe23ca701197e` 30m 地铁、`inv_bb1a65c4dbab07ced3e929fc` 30m 地铁计数、`inv_1cb107ea9887493ec8baac3f` 15s ESD 内镜、`inv_32f2c9bbc2721572e86b3b2d` 31s `stream.mp4`）与源码核验。

---

## R1. 为什么高预算下 Agent 依然早退与漏检？

- **实证**：
  - 车流 15m：`model_calls = 8/34`（23.5%）、`wall_s = 121.5/600s`（20.2%）、细看覆盖 `15.5%`、`stopped_by_budget=False`、`interception_count=0`。
  - 地铁 30m：`model_calls = 15/34`（44.1%）、`wall_s = 160/600s`（26.7%）、细看覆盖 `15.8%`、`stopped_by_budget=False`、`interception_count=0`。
- **代码根因**：
  1. `src/panoptes/agent/session/runtime.py:824` (`_short_clip_uninspected_gaps`) 硬编码 `if not (5.0 <= total <= 45.0): return []`，所有 >45s 视频均绕过覆盖缺口拦截。
  2. `src/panoptes/agent/agent_runtime.py:4719` (`iterations = min(20, evidence_limit + 6)`) 与 `src/panoptes/agent/loop/runtime.py:36` (`DEFAULT_CALLS_CAP = 24`) 锁死了长片深挖上限。
- **决策**：建立纯函数模块 `src/panoptes/agent/effort.py`，由 `(effort, duration_s)` 投影四维 `EffortProfile`；解除 20 轮/24 次硬顶；把完成门升级为全片长、L0 候选峰驱动且带 `NoProgressSignal` 防死循环护栏。

## R2. 火山方舟真实视觉 Token 与单次帧数/载荷物理上限

从今天真实网关账本扣除约 `~700` 文本提示词 Token 后测得：
- `zoom` 局部裁切（12 帧）：`3,128–3,204` 总输入 → **~205 tokens/帧**，耗时 `7.8–9.7s`（清晰度最高且最便宜）。
- `scan` 800×450 16:9（24 帧）：`6,265–6,292` → **~232 tokens/帧**，耗时 `10.3–11.4s`。
- `dense_frames` 704×576 原生标清（32 帧）：`8,785–8,799` → **~253 tokens/帧**，耗时 `8.9–12.5s`。
- `scan` 800×654 强行放大标清（24 帧）：`8,768–8,771` → **~336 tokens/帧**（无意义放大浪费 33% 视觉 Token）。
- `dense_frames` 960×506（32 帧）：`10,731–10,756` → **~314 tokens/帧**，耗时 `9.9–16.8s`。
- `dense_frames` 1280×720（12 帧）：`7,619–7,676` → **~580 tokens/帧**，耗时 `8.5–14.4s`。

- **决策**：
  1. `tool_scan` 与 `tool_dense_frames` **禁止放大超过视频源原生宽度**（`width = min(target_w, source_w)`）。
  2. `tool_scan` 新增 **2×2 网格接触表模式（`layout="contact_sheet"`）**：将 4 张 `min(480, source_w)` 带绝对秒数水印缩略帧拼为 1 张 ≤960px 网格图，单次传 12–24 张网格（**48–96 个时间点**，HTTP 载荷 ≤3.5 MB / 绝对上限 ≤5.5 MB，视觉 Token 仅 6K–10K），30 分钟视频 2–3 次粗扫即可压到 **6–9 秒间隔**。
  3. 明确纪律：接触表仅落 `sampled` 分区用于宏观定位，绝不作定性或否证证据。

## R3. L0 免费发现雷达与本地检测为什么失灵？

- **实证**：
  - `tool_motion_map(video, doubt, points=24)` 参数名为 `points`，`eyes.run` 只透传签名匹配参数，静默丢弃模型传入的 `max_frames=40`；1800s 仅解 24 帧（每 75 秒 1 帧），且只算全画幅标量帧差。
  - `agent_runtime.py:1950` (`_sample_video_frames`) 硬锁 `n = max(2, min(8, int(count)))`，24 秒只检 6 帧（0.25 fps），并无条件运行交通碰撞 `analyze_track_pairs`。
- **决策**：
  1. `tool_motion_map` 同时接受 `points`/`max_frames` 并按 `(duration_s, effort)` 自适应步长（1800s 采 900–1800 点，使用 160×90 灰度快速解码 + 4×3 空间网格帧差 + 局部峰聚类），几秒内 0 Token 输出按强度排序的 `candidate_windows`（含 `peak_t`、`score`、`hotspot_roi`）。
  2. `_sample_video_frames` 放宽上限至 60 帧，按窗口与 `effort` 采样 `1.0–2.0 fps`；`detect_window` 新增 `include_collision_pairs: bool`（仅交通/碰撞相关任务启用）。
  3. `clamp_window` 按 `effort` 放宽单窗上限（24s / 32s / 45s），截断时在返回 JSON 显式暴露 `truncated=True` 与 `uncovered_tail=[t_end, req_end]`。

## R4. 223K 上下文爆炸与主循环 50%–61% 耗时根因

- **实证**：
  - 地铁 30m 总耗时 `316s` 中，看图 `150s` + 解码 `7s`，**`159s`（50%+）消耗在主循环规划与复核**；车流 15m 总耗时 `308s` 中，**`187s`（61%）消耗在主循环**。
  - `agent_runtime.py:1043-1044, 1177, 1909` 在每次 `inspect_video_window` 返回给 LLM 的 JSON 里塞入累积 `working_set.coverage_cube` 和重复 `session_observations` → $O(N^2)$ 膨胀至 `210,186 tokens`。
  - `session/runtime.py:2274` 硬设 `keep_recent=24`，导致 `visual_working_memory.py:573` 的 `over_budget and len(tool_indices) > 24` 条件永不为真、折叠零触发。
  - `visual_working_memory.py:615-619` 与 `planning_rail.py` 每步改写 `system_messages`（`rev=5→6→...`），**每轮打穿服务端 Prefix KV Cache**，触发全量重算 Prefill。
- **决策**：
  1. 彻底净化回给 LLM 的 `ToolMessage`（剥离 `coverage_cube`/`session_observations`/帧 sha256 列表，完整审计对象走旁路 `scope` → `SessionRuntimeAdapter` 落盘，零审计丢失）。
  2. `VisualWorkingMemoryProcessor` 实现 **C0–C4 五级分层**：默认 `token_budget_target=40000`、`keep_recent_tool_messages=5`；超 Token 阈值即刻折叠旧工具消息（最低保 2 条原文，不再锁死 24 条），并把动态 `[VisualWorkingMemory]` 与 `[DynamicPlanningHints]` **追加为尾部消息**，保持 `system_messages` 100% 静态不可变以吃满 Prefix KV Cache！
  3. 注册只读工具 `recall_observation(observation_id)`，零视觉成本回读被折叠到 C0 的原文。

## R5. 有界并发多窗执行的可行性验证

- **实证**：检查 `.venv/bin/python` 中 `openjiuwen.core.single_agent.ability_manager.AbilityManager.execute` 源码证实：框架本身已用 `await asyncio.gather(*tasks)` 并发调用工具，但因现有工具为同步 `def` 函数且未卸载到线程池，阻塞了事件循环导致退化为串行。
- **决策**：在工具包装层为只读观测类工具（`inspect_video_window`、`detect_window`、`measure_gap_window` 等）提供受 `asyncio.Semaphore(effort_profile.max_parallel_windows)` 约束的 `asyncio.to_thread` 异步执行路径，并用会话级 `threading.RLock` 保护共享状态/Trace/WorkingSet 写入，确保并发安全、结果确定性落账。

## R6. 跨场景眼睛去污染与证据分辨率仲裁

- **决策**：
  1. 将 `eyes.describe()` 拆分为通用核心层（≤250 字，无任何行车记录仪/引擎盖/车速/斑马线/记分牌污染词）+ 可选 `domain_hint` 场景核验卡（仅当场景探测为道路交通或提示词涉及碰撞/车祸时注入行车记录仪碰撞核验卡；体育仅在涉及比分时注入；中英双语严格对等）。
  2. 证据分辨率裁决阶梯 `L4_measure / L3_zoom > L2_dense_frames (≥1fps) > L1_contact_sheet / L1_scan (<0.5fps)` 写入 `effort.py` 并接入 `graph_builder.py` / `verify.py` / `verifier_judge.py`，高密度细看自动覆写同窗低密度粗扫并在判断时提示复核器按证据密度分权，消灭粗扫噪声误杀。
  3. 同步确保从回答生成候选图谱时合理构造并校验正文 `Claim`，避免无故落入 `body_claim_missing`。

## R7. 门禁与架构基线策略

- **`dispatch-baseline.json`**：不修改 `core.handle_turn` 分支结构及 `loop/dispatch.py` 的 `dispatch()` 路径，**保持既有分发指纹 100% 绿灯不动**。
- **`architecture-baseline.json`**：严格遵守 `count_growth == 0` 与 `unexpected_findings == 0`（零新增禁止模式，绝不在提示词写死 `motion_map → scan → dense_frames → zoom` 固定工具序列）；若评审修改了登记符号（如 `agent_runtime._make_tools`、`agent_api.mount_agent_api`），按基线策略完成显式评审更新并附变更说明。
