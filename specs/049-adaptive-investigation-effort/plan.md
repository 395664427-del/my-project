# Implementation Plan: 通用视频勘查投入度、智慧抽帧与主动取证引擎（`049-adaptive-investigation-effort`）

**Branch**: `049-adaptive-investigation-effort`（基于 `kimi/agentic-video-deep-reasoning`） | **Date**: 2026-11-19 | **Spec**: [`spec.md`](./spec.md)  
**Input**: [`specs/049-adaptive-investigation-effort/spec.md`](./spec.md)、[`research.md`](./research.md)、[Constitution v1.6.0](../../.specify/memory/constitution.md)

---

## Summary

在严格保持唯一单执行循环（Constitution X）与零新增数据库迁移（复用 V30/V31）的前提下，本方案通过 6 个正交子系统彻底解决通用视频推理中的早退、漏检、223K 上下文爆炸、跨场景污染与前端模式割裂问题：

1. **显性投入度投影器（`agent/effort.py`）**：定义 `EffortLevel ∈ {medium, high(默认), max}` 与纯函数 `project_effort_profile(effort, duration_s)`，投影预算（解除 20 轮 / 24 次硬顶）、L0/L1/L2/L3 抽帧地板、有界并发度、完成门拦截上限与复核强度，并向后兼容旧 `mode / preset / budget_tier`。
2. **四层智慧抽帧金字塔（`eyes.py` + `eyes_tools.py` + `tools/detect.py`）**：升级 L0 `tool_motion_map` 为 4×3 空间网格零 Token 全片发现雷达（自适应 0.5–2fps，输出排序 `candidate_windows` + `hotspot_roi`）；升级 L1 `tool_scan` 支持 2×2 网格接触表粗扫（单次 48–96 时间点、严禁放大超原生宽、载荷 ≤5.5 MB）；升级 L2 `tool_dense_frames` 支持自适应 SSIM 静帧压缩、Effort 放宽窗长与显式 `truncated`/`uncovered_tail`；解除 `detect_window` 6 帧死锁至 1–2fps 并条件化碰撞分析。
3. **C0–C4 分层上下文与 Prefix KV Cache 友好改造（`agent_runtime.py` + `visual_working_memory.py` + `planning_rail.py`）**：净化回给主循环的 `ToolMessage`（剥离全量 `coverage_cube` / 重复 `session_observations` / 帧 sha256，旁路落盘零损失）；`VisualWorkingMemoryProcessor` 按 36K–48K Token 阈值立即动态折叠（不再锁死 `keep_recent=24`）并将动态案卷与规划提示**追加为尾部消息**（保持 `SystemMessage` 100% 静态不可变以命中服务端 Prefix KV Cache）；提供只读 `recall_observation(observation_id)`。
4. **通用视觉眼睛去污染（`eyes.py` + `agent_runtime.py`）**：拆分领域中立核心视觉提示词 + 按场景/提问按需注入的专项核验卡（道路交通事故、体育等），双语严格对等。
5. **全片长防早退完成门、有界并发与证据分辨率裁决阶梯（`session/runtime.py` + `completion_rail.py` + `session/verify.py` + `verifier_judge.py` + `graph_builder.py`）**：移除 `<=45s` 硬编码，构建短片连续覆盖 + 长片 L0 候选峰覆盖 + 粗细冲突/小目标 `zoom` 引导完成门；对只读观测工具启用受 `asyncio.Semaphore(max_parallel_windows)` 约束的线程池真并发 + 线程安全账本提交；落地 `L4/L3 zoom > L2 dense_frames ≥1fps > L1 contact_sheet/scan` 证据分辨率裁决阶梯，避免粗扫误杀细看结论并修复 `body_claim_missing`。
6. **纯 Agent Harness 前端收口（`web/app/views/chat.js` + `web/app/views/welcome.js`）**：移除聊天页 6 个旧模式按钮与底部场景包按钮（同步简化首页对应控件），上线简洁双语三档 Effort 选择器（默认 `High`）。

---

## Technical Context

**Language/Version**: Python 3.11+（本机 `.venv` Python 3.13.9）；前端零构建原生 ES Modules（HTML/JS/CSS）  
**Primary Dependencies**: FastAPI、OpenCV (`cv2`)、Pillow (`PIL`)、NumPy、Pydantic v2、`openjiuwen` ReActAgent + AgentRail + ContextEngine  
**Storage**: SQLite（`var/platform.db`，**零新增迁移**，复用 V30 `WorkingSet` / V31 `agent_run_events`）+ 现有 `ArtifactStore`  
**Testing**: `pytest`（unit / contract / integration）、`ruff check src tests`、`scripts/check_i18n.py --check`、`scripts/dispatch_fingerprint.py --check`、`scripts/check_session_architecture.py --check --tree WORKTREE`、真实模型网关 4 视频对照脚本  
**Target Platform**: macOS / Linux 单机与 Docker Compose 部署  
**Performance Goals**: 主循环峰值输入上下文 ≤50K tokens（降 ≥75%）；L0 30 分钟全片扫描 ≤10s CPU、0 Token；L1 接触表单次载荷 ≤5.5 MB 覆盖 48–96 点；单轮 3–4 窗并发提速 ≥2.5×  
**Constraints**: 严守宪法 v1.6.0（I–XII）；严禁硬编码领域分支进执行循环；严禁输出密钥/凭证；严格 `tenant_id + user_id` 隔离；所有新增可见文案 100% zh/en 双语完备

---

## Constitution Check

| 宪法原则 | 合规设计说明 | 状态 |
|---|---|---|
| **I. 证据链优先** | 接触表只落 `sampled` 分区不得单独定性；证据分辨率阶梯优先采信 L4/L3/L2 实证并留 `superseded_by_higher_density` 审计痕 | PASS |
| **II. 免费信号先行** | L0 `tool_motion_map` 升级为 4×3 空间网格 0 Token 全片发现雷达，30m 视频 0.5–1fps 先找全候选峰 | PASS |
| **III. 测量 vs 语义** | `detect_window` 解除 6 帧锁至 1–2fps 仅产出确定性框/轨迹数值，不输出语义定论 | PASS |
| **IV. 双语完备** | Effort 三档 UI、提示语、截断提示、完成门引导、眼睛提示词均同批补齐 zh/en，经 `check_i18n.py` 校验 | PASS |
| **V. 诚实降级** | 截断必报 `truncated=True` + `uncovered_tail`；静态长片不伪造事件；无进展 `NoProgressSignal` 释放防死循环 | PASS |
| **VI. 对照组与回归** | 保留 `stream.mp4` 碰撞核验回归；真网关 4 视频跑前后对照表，无独立人工双标 GT 前全部标 `[provisional]` | PASS |
| **VII. 场景包边界** | 彻底清除通用眼睛 `eyes.describe` 与 `detect_window` 里的行车记录仪/碰撞/记分牌硬编码污染，改按需注入 | PASS |
| **VIII. 凭证纪律** | 不触碰 `.env`/密钥文件，日志与净化后的 ToolMessage 不含任何凭证 | PASS |
| **IX. 不以阶段拒答（v1.6.0）** | 聊天 UI 收口为纯 Agent Harness + 显性 `effort`（默认 `high`），绝不按 `effort` 拒绝只读能力 | PASS |
| **X. 决策权归属（v1.6.0）** | `effort` 仅投影预算/采样地板/并发/完成门严格度；零新增意图路由分支，`dispatch-baseline.json` 零漂移 | PASS |
| **XI. 记忆与上下文（v1.6.0）** | 落地 C0–C4 五级分层、ToolMessage 彻底去重净化、Token 阈值动态折叠与静态 SystemMessage 保 Prefix KV Cache | PASS |
| **XII. 轨迹单一事实源** | `EffortProfile`、L0 候选窗、折叠声明、并发工具调用与证据覆写全部写入 041 Trace | PASS |

---

## Project Structure

### Documentation (this feature)
```text
specs/049-adaptive-investigation-effort/
├── spec.md                              # 功能规格（已完成）
├── research.md                          # Phase 0 实证研究与架构决策（已完成）
├── plan.md                              # 本文件（已完成）
├── contracts/
│   └── effort-profile.schema.json       # EffortProfile / L0 / 密度阶梯 JSON Schema（已完成）
└── tasks.md                             # Phase 2 任务拆解（下一步生成）
```

### Source Code & Tests Impacted
```text
src/panoptes/agent/
├── effort.py                            # [NEW] EffortLevel、EffortProfile 投影、兼容映射、EvidenceDensityTier 与覆写判定
├── eyes.py                              # [MOD] L0 4×3 空间网格雷达+波峰聚类、L1 2×2 接触表+禁放大低清源、L2 自适应 SSIM、领域中立 describe()
├── eyes_tools.py                        # [MOD] clamp_window 按 effort 放宽 + 显式 truncated/uncovered_tail；接触表/L0 参数透传
├── tools/detect.py                      # [MOD] 条件化 analyze_track_pairs（非碰撞场景不输出碰撞干扰）
├── agent_runtime.py                     # [MOD] EffortProfile 接通预算/迭代解除硬顶、ToolMessage 净化（旁路审计）、detect_window 1-2fps、recall_observation、领域核验按需注入
├── harness/
│   ├── visual_working_memory.py         # [MOD] C0-C4 分层折叠、Token 阈值即刻折叠（解除 keep_recent=24 死锁）、尾部动态注入保 Prefix KV Cache
│   └── rails/
│       ├── completion_rail.py           # [MOD] Effort 投影 max_steering_interceptions 与具体候选窗/ROI 引导
│       └── planning_rail.py             # [MOD] 静态前缀友好注入（尾部动态规划提示 + L0 候选峰缺口投影）
└── session/
    ├── runtime.py                       # [MOD] 全片长防早退完成门、有界并发只读工具包装 + 线程安全账本锁、Effort 透传与热上下文预算配置
    ├── graph_builder.py                 # [MOD] 证据分辨率阶梯（高密覆写粗扫）+ 保证合法观察正确形成正文 Claim
    ├── verify.py                        # [MOD] 复核时忽略已被高密细看覆写的粗扫观测冲突
    └── verifier_judge.py                # [MOD] 多模态复核提示词明确证据分辨率权重阶梯

src/panoptes/platform/
└── agent_api.py                         # [MOD] /api/agent/chat 受理 effort（默认 high）+ 旧 mode/preset/budget_tier 兼容映射

web/app/views/
├── chat.js                              # [MOD] 移除 6 个旧模式按钮与底部场景包按钮，上线三档 Effort 选择器（默认 High）+ 完整中英双语
└── welcome.js                           # [MOD] 同步收口首页旧模式/场景包按钮为三档 Effort 选择器（默认 High）

tests/unit/
├── test_effort_profile.py               # [NEW] US1/FR-001~004 投影、兼容映射、解除硬顶单测
├── test_smart_sampling_pyramid.py       # [NEW] US2/FR-005~009 L0 空间网格雷达、L1 接触表+禁放大、L2 截断显式化、detect 高密单测
├── test_stratified_context_kv.py        # [NEW] US3/FR-010~012 载荷净化、Token 阈值折叠、静态前缀 KV Cache、recall_observation 单测
├── test_eyes_domain_neutral.py          # [NEW] US4/FR-013~014 领域中立去污染与按需注入回归单测
└── test_full_duration_gate_and_tier.py  # [NEW] US5/FR-015~019 全片长完成门、有界并发安全、证据分辨率阶梯覆写单测
```

---

## Complexity Tracking

无宪法违背项。关于既有两个静态架构门禁的处理说明：
1. `scripts/dispatch_fingerprint.py`：零变更 `core.handle_turn` 分支与 `loop/dispatch.py` 计划函数，`dispatch-baseline.json` 保持原指纹通过。
2. `scripts/check_session_architecture.py`：将新增工具逻辑尽量抽离至非冻结辅助模块（如 `agent/effort.py`、独立载荷净化与并发包装函数），若涉及 `agent_runtime._make_tools` / `agent_api.mount_agent_api` 等已登记符号的最小接线改动，确认 `count_growth == 0` 且 `unexpected_findings == 0` 后，按 `architecture-baseline.json` 的显式评审流程更新对应符号的 AST 指纹并记录评审证据。
