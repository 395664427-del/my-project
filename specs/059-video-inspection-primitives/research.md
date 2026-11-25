# Phase 0 Research: 视频深度侦查原语、分层视觉记忆与数学调度引擎（`059`）

**Date**: 2026-11-25 | **Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md)
**Audit Basis**: 基于对本仓源码、宪法 v1.6.0 与四条 CI 门禁脚本的逐行代码级核查（区分 `058 P0` 已修复项与 `059` 待开发增量）。

---

## R1 · `058 P0` 现状与未尽参数/密度缺口（US1 / FR-001, FR-002）

**Verified Current State**:
- `inspect_video_window`（[agent_runtime.py:2535-2541](../../src/panoptes/agent/agent_runtime.py#L2535-L2541)）已在 `058 P0-B` 加入 `video_id`, `layout`, `adaptive_dedup`，`scan_video_segments`（`:2866`）已发射 `session_observations`，`read_frame_text`（`:4259`）已按 `video_id` 解析，`detect_window` 已在 `session/runtime.py:2533` 裁切 `tracks`，`recall_observation` 已在 `session/runtime.py:2454-2465` 缓存结构化观察。
- **仍残留 4 处缺口**：
  1. [harness/specs.py:518-531](../../src/panoptes/agent/harness/specs.py#L518-L531) `TOOL_SPECS["inspect_video_window"]` 未更新 `video_id`/`layout`/`adaptive_dedup`/`target_handle` 说明；
  2. `measure_gap_window`（[agent_runtime.py:3525-3560](../../src/panoptes/agent/agent_runtime.py#L3525-L3560)）函数签名加了 `video_id=""`，但 `:3553` 仍硬写 `count=8` 且 `:3560,3586` 仍传死 `eyes_video`（跨视频调用会静默误读第一路）；
  3. [eyes.py:774](../../src/panoptes/agent/eyes.py#L774) `pool_fps = min(4.0, max(eff_fps * 1.6, 2.0))` 会在 `span >= 6.0` 且 `adaptive_dedup=True` 时把显式高 `fps`（如 `8fps`）静默压死成 `4fps`；
  4. `_select_active_tool_names`（[agent_runtime.py:2187-2208](../../src/panoptes/agent/agent_runtime.py#L2187-L2208)）当前为 13–14 个单视频基础工具（054 FR-010 为锁 KV Cache 将上限控在 ≤16）。

**Decision**:
- 收口上述 4 处残余（显式 `fps>0` 时候选池改 `max(eff_fps, 4.0)`，`measure_gap_window` 走 `_owned_video(video_id)` 且抽帧 `max(8, min(24, math.ceil(span * 2.5)))`）；
- **合并工具防止工具集膨胀**：把 `revisit_moment` 合并为 `inspect_video_window(bookmark_id=...)`；把 `mount_segment`/`unmount_segment` 合并为条件工具 `segment_context(action="mount"|"unmount")`。单视频常驻白名单严格控制为 **14–15 个**。

---

## R2 · 门禁约束：`fixed_prompt_tool_sequence` 与禁止 `*Planner`/`*Writer`（US1, US5 / FR-006, FR-018）

**Verified Code Anchor**:
- [check_session_architecture.py:619-627](../../scripts/check_session_architecture.py#L619-L627) 对任何 `_system_prompt` 常量做 AST 检查：若字符串同时出现 ≥3 个 `_TOOL_SEQUENCE_NAMES`（`motion_map`, `scan`, `dense_frames`, `zoom`）并包含顺序词（`"先 " + "再 "`、`"first, then"`、`"order:"`、`"顺序是"`），CI 直接 fail（规则 `fixed_prompt_tool_sequence`）。
- `:628-651` 同时禁止新增任何 `*Planner`、`*Writer`、`*RunStore` 类及 `_evidence_plan_hint`、`heuristic_plan` 等函数。
- [specs/043-unified-investigation-session/contracts/architecture-baseline.json:73-93](../../specs/043-unified-investigation-session/contracts/architecture-baseline.json#L73-L93) 对 `agent_runtime._make_tools`、`agent_runtime._system_prompt`、`HarnessRuntime.run` 做 docstring-stripped AST 指纹追踪。

**Decision**:
- `_system_prompt` 增补的新能力描述**必须采用声明式工具边界卡**（描述每个工具/参数的物理作用、适用前提、坐标契约与分辨力等级），绝不写顺序式 SOP；
- EIG / 分区拟阵 / 相关折减 SPRT 全部写成纯计算辅助模块并在 `TaskPlanningRail`（[planning_rail.py:58](../../src/panoptes/agent/harness/rails/planning_rail.py#L58)）内投影为只读 `[DynamicPlanningHints]`；
- 修改 `_make_tools`/`_system_prompt` 后按仓库标准流程显式评审更新 `043 architecture-baseline.json`（确认 `count_growth=0` 且 `dispatch_fingerprint.py --check` `dbc4c5f9` 不变）。

---

## R3 · 真逐帧、`TimeBase` 与倒放对独立裁判 `verify.py` 的影响（US1 / FR-003..005）

**Verified Code Anchor**:
- [media/frames.py:126-175](../../src/panoptes/media/frames.py#L126-L175) 当前仅调 ffmpeg `-vf fps=...`；[roi_focus.py:134,156](../../src/panoptes/agent/roi_focus.py#L134) 与 [agent_runtime.py:4283](../../src/panoptes/agent/agent_runtime.py#L4283) 仍用 `CAP_PROP_FPS` 与 `CAP_PROP_POS_MSEC`。
- [evidence/graph.py:146-190](../../src/panoptes/evidence/graph.py#L146-L190) `SourceFrameLocator` 模型校验严格要求 `decoded_pts`/`packet_pts` 时 `pts_ticks`/`pts_time_s`/`normalized_t_s` 三者一致，`synthesized_unverified` 时 `boundary_eligible` 必须 `False`。
- [session/verify.py:1674-1687](../../src/panoptes/agent/session/verify.py#L1674-L1687) 与 [session/runtime.py:4224](../../src/panoptes/agent/session/runtime.py#L4224) 中四层独立裁判仅消费 `scope.review_payloads[obs_id]` 原始帧列表，不读主循环对话历史。

**Decision**:
- 新增 `decode_step_frames` 消费 `056` `TimeBase` 表，定位起始关键帧后顺序 `cap.grab()/retrieve()` 解出真实物理帧并填 `SourceFrameLocator`；等弧长分配 $A(t)$ 对静态区强制设置保底步距以防跳过静止异常；
- 当 `order="reverse"` 执行时，送交 VLM 主推理的是带 `[REV k/N]` 水印的倒序帧，但注入 `self._review_payloads[obs_id]` 的帧列表必须同步提供**规范升序帧**（及显式 `frame_order="reverse"` 标记），防止独立裁判按正序脑补而错判真实因果陈述。

---

## R4 · 动态跟随缩放、无检测器兜底跟踪与 SD 切片红线（US2 / FR-007, FR-008）

**Verified Code Anchor**:
- [agent/session/handles.py:26-100](../../src/panoptes/agent/session/handles.py#L26-L100) `resolve_target_handle` 只取单个 `t_s` 时刻的最近点，未返回整窗平滑轨迹。
- [agent/roi_focus.py:116-160](../../src/panoptes/agent/roi_focus.py#L116-L160) 只做整窗静态区域裁切且内部用 `CAP_PROP_FPS`。
- [providers/open_referring.py:38-80](../../src/panoptes/providers/open_referring.py#L38-L80) 已有 `OpenReferringProvider` 沙箱接口（默认未挂外部权重时 fail-closed）。

**Decision**:
- 新建 [roi_tracker.py](../../src/panoptes/agent/roi_tracker.py)（或扩展 `roi_focus.py`）：对 `[start_s - 0.5, end_s + 0.5]` 内 `entity_graph` 离散点或关键帧锚点执行 **1€ Filter** 抗抖插值，支持双目标联合包围框，插值/断轨帧清晰水印标 `[interp]`/`[track_lost_pad]`；
- 无 `target_handle` 时，允许凭单帧 `roi + anchor_t` 调零 Token 本地 `cv2.TrackerCSRT`（或稠密光流模板）双向起轨，受 `PANOPTES_ENABLE_LOCAL_SOT_FALLBACK` 控制，并按 `open_referring` 配置可接开放词汇定位；
- 将 `detect_window` 输出扩为同时包含 `bbox_xywh` 与 `bbox_xyxy`，并在帧宽 `<=720px` 时硬关闭整帧 6×6 切片，规避标清误检倍增。

---

## R5 · 相对物理测距与 Jacobian 不确定度传递（US2 / FR-009）

**Verified Code Anchor**:
- [perception/geometry.py:27-273](../../src/panoptes/perception/geometry.py#L27-L273) 已有 `GROUND_PLANE_TOL=0.30`、单应映射框架与禁止单目深度猜测规范，但未对 Agent 暴露工具。

**Decision**:
- 在 `src/panoptes/agent/tools/geometry_tool.py` 包装 `perception/geometry.py` 暴露为 `measure_geometry_window`（加入 `_PARALLEL_READ_TOOLS` 与 `ROLE_TOOLS["assistant"]`）；
- 对单应矩阵 $H$ 实现一阶数值/解析 Jacobian $J(\mathbf{u})$ 协方差传播 $\Sigma_{\mathbf{w}} = J\Sigma_{\mathbf{u}} J^T$，当远景 $2\sigma_d / d > 0.35$ 或缺标定时，严格置 `metric_valid=False`，返回 `metric_uncalibrated` / `high_perspective_uncertainty`。

---

## R6 · 一等书签 schema 兼容性、并发防竞态与 `M-3` 门（US3 / FR-010, FR-011）

**Verified Code Anchor**:
- [session/contracts.py:45-53](../../src/panoptes/agent/session/contracts.py#L45-L53) `SessionContractModel` 设 `extra="forbid", frozen=True`，`WorkingSet`（[session/state.py:581](../../src/panoptes/agent/session/state.py#L581)）继承该基类。
- [session/runtime.py:84-89](../../src/panoptes/agent/session/runtime.py#L84-L89) `_PARALLEL_READ_TOOLS` 仅允许幂等只读工具并发运行，写工具必须顺序提交 WorkingSet CAS revision。
- [specs/_registry/README.md:102](../../specs/_registry/README.md#L102) 规范 `043 M-3/M-03a` 门：无新目的的同区间重复检查会被拦，只有携带 `purpose="verify"` 或 `"fill_gap"` 方可重看并写入精化关系。

**Decision**:
- `WorkingSet` 新增 `bookmarks: tuple[VisualBookmark, ...] = ()`（严格默认空元组以 100% 兼容 `V30` 历史 JSON 快照）；
- `mark_moment` **严禁**进 `_PARALLEL_READ_TOOLS`，并在 `SessionRuntimeAdapter` 并发组调度时作为状态写前置串行落盘；
- `inspect_video_window(bookmark_id=...)` 解析原书签参数后自动填充 `purpose="verify"` 及升档策略，完成后更新 `bookmarks` 中状态为 `resolved` 并记录 `refines` 边；VWM `[OPEN BOOKMARKS]` 以 compact 单行列表常驻。

---

## R7 · 跨轮 DB `recall_observation` 与受控 `storage_objects` 存储治理（US3 / FR-012）

**Verified Code Anchor**:
- [session/runtime.py:2466-2473,2790](../../src/panoptes/agent/session/runtime.py#L2466-L2473) `_c0_observations` 是进程单轮内存字典，跨轮对话不继承；
- [platform/migrations.py:43-90](../../src/panoptes/platform/migrations.py#L43-L90) `storage_objects` 表已有 `sha256`, `tenant_id`, `user_id`, `size_bytes`, `kind`, `deleted_at`（且 SQLite/PG 双方言均已存在）；本机工作区 DB 已膨胀至 3.9GB（`058 plan.md` 记录）。

**Decision**:
- `_make_recall_tool` 在 `_c0_observations` 未命中时回查 DB `observations`（强制带 `tenant_id + user_id + investigation_id`，跨属主返回同形 not_found）；
- 关键帧持久化严格限定在 **Bookmark / `PinnedVisualCard` / `Claim` 引用帧**，写 `storage_objects` 前先按 `(tenant_id, user_id, sha256)` 查重幂等，校验 `056` `storage_quota_bytes` 余额并带可配置 TTL 标记用于后续 GC 清理。

---

## R8 · L0 静态盲区与声学通道、段卸载与双后端 ANN（US4 / FR-013..016）

**Verified Code Anchor**:
- [signals/frame_diff.py:31-48](../../src/panoptes/signals/frame_diff.py#L31-L48) 只算 `np.diff` 相邻帧差，不抓长间隔静态物体变动；
- [media/audio.py:36-99](../../src/panoptes/media/audio.py#L36-L99) 已有 `TranscriptionStatus` 严格区分无音轨/无语音/缺权重/失败；
- [retrieval/search.py:411](../../src/panoptes/retrieval/search.py#L411) `retrieval_visual_scan_limit = 20000` 读 JSON；`056` 生产部署采用 RDS PostgreSQL + `REPLICAS > 1`。

**Decision**:
- L0 新增长跨度网格 SSIM 变化通道（对比背景基线与 $t-\Delta T$）+ 基于 `audio.py` 与短时能量的声学异常/三态报告；
- `catalog/` 后台 `BUILD` 接主链并复用 `056` 分布式锁 / `RESUME_LEADER`；`SubagentRail.create_lease`（[subagent_rail.py:70](../../src/panoptes/agent/harness/rails/subagent_rail.py#L70)）取消 `0.5` 默认衰减；
- `segment_context(action="mount"|"unmount")` 物理移出热消息序列（041 Trace 与 DB 不动），热窗控在 ≤128K 且**不设任何累计总 token 硬停止**（符合 `054 FR-008`）；
- ANN 检索抽象拆 SQLite（`faiss` / `sqlite-vec`）与 PostgreSQL（`pgvector`），失败自动诚实回退 `linear`（移去静默 `20000` 硬斩断或标明全扫描）。

---

## R9 · 数学停机边界、局部重算与纠错熵重置（US5 / FR-017..020）

**Decision**:
- `eyes.py` 变点雷达用 BOCPD + 双边 CUSUM + 分区拟阵覆盖并固定保留对照窗；
- SPRT 增量引入组内相关系数 $\rho$ 校正有效样本 $n_{\text{eff}} = n / (1 + \rho(m-1))$，否定停止前硬检 `CoverageCube` 未看占比；
- `VisualWorkingMemoryProcessor`（[visual_working_memory.py:13](../../src/panoptes/agent/harness/visual_working_memory.py#L13)）在驱逐 `withdrawn/superseded` 条目时同时回调重置对应信念单元格熵；
- 所有本地重算（逐帧、跟踪、暗房、倒放）全面调 `_record_local_work`（[agent_runtime.py:516](../../src/panoptes/agent/agent_runtime.py#L516)）记录双轨成本并设局部并发槽限流。

---

## R10 · 数字暗房与证据阶梯/宪法 III 防线（US6 / FR-021..023）

**Verified Code Anchor**:
- [effort.py:475-503](../../src/panoptes/agent/effort.py#L475-L503) `classify_evidence_tier` 目前只识别 `tool="zoom"` 一律归为 `l3_zoom`；如果给 `zoom` 加 `enhance="neural"` 而不改该函数，神经超分幻觉帧会被系统判为 `L3` 并推翻 `dense_frames`（`L2`）证据！

**Decision**:
- 新建 `src/panoptes/darkroom/` 实现 6 维诊断 → 亚像素位移 `<0.15px` 短路门 → ECC/光流 + $M_k$ MAP 多帧融合（≤4s 超时守卫）→ `LEFT RAW | RIGHT ENHANCED` 双轨图；
- 更新 `classify_evidence_tier` 签名增 `enhance: str = "none"`：`neural` 返回新等级 `l3_neural_aid`（或 `visual_aid`），并在 `supersedes_lower_density` 明文禁止其覆写任何原生 `l2_dense` / `l3_zoom`；`physical` 标注为 `l3_physical_aid` 需与 `raw_frames` 对照；
- 独立裁判 `verify.py` 默认锚定 `raw_frames`；测距/掩码/ReID 工具入口加守卫拒收 `enhanced` 图像；单元测试断言严禁注册/加载人脸恢复模型。

---

## R11 · 跨源时钟、OSD 锚点与工程运维闭环（全局 / FR-016, FR-024..028）

**Verified Code Anchor**:
- [agent/run_events.py:18-60](../../src/panoptes/agent/run_events.py#L18-L60) 严格校验事件白名单，漏登记即报错；
- [web/app/reasoning-workbench.js:49-80](../../web/app/reasoning-workbench.js#L49-L80) 已支持叠加帧/原帧切换，可微扩 `[REV]`、`RAW|ENHANCED` 与书签锚点展示；
- [capabilities/catalog.py:18-85](../../src/panoptes/capabilities/catalog.py#L18-L85) 负责向客户端与 `057 mcp-server` 投影真实可用与未知原因码。

**Decision**:
- 跨机位 `SharedWindow.alignment == "unknown"` 强制 `alpha=0`；首帧探测识别四分屏裁切提示与 OSD 时间锚映射；
- 同步登记 `EVENT_TYPES`、i18n 词条、`capabilities/catalog.py`、`parity.py`（`057` 对齐）与 6 个 `PANOPTES_*` 开关。

---

## 未决核查项（实施期确认，不阻塞规划与 Wave 1 启动）

| # | 项 | 处置 |
|---|---|---|
| U1 | 生产镜像是否预装 `opencv-contrib-python`（含 `TrackerCSRT`） | 若仅装标准 `opencv-python` 无 contrib 追踪器，`roi_tracker.py` 自动优雅降级为 Lucas-Kanade 稀疏光流 + 模板相关匹配，并在工具文档中如实标注追踪方法。 |
| U2 | 生产 RDS PostgreSQL `pgvector` 扩展授权状态 | `retrieval/vector_backend.py` 在 PG 上启动探测 `CREATE EXTENSION IF NOT EXISTS vector` 权限，若缺扩展或开关关闭则诚实回退分块 `linear` 扫描（不再静默 20K 截断）并置 capability 为 `degraded`。 |
| U3 | `L_neural` 20–30 例真实模糊 OCR/识别对比 GT 数据集准备 | 在完成独立人工真值收集前，`PANOPTES_DARKROOM_MODE` 严守默认 `physical`，`neural` 默认不可用并在目录显式标 `not_evaluated`。 |
| U4 | 多路 4×30 分钟真实网关长片对照复跑 | 需在 `058 P0` 全套提交并加载真实网关环境后，与 `059` Wave 3 完成端到端基线对比表。 |
