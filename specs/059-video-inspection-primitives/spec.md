# Feature Specification: 视频深度侦查原语、分层视觉记忆与数学调度引擎（`059-video-inspection-primitives`）

**Feature Branch**: `059-video-inspection-primitives`（规格分支名；沿仓库单工作树惯例，当前 git 工作分支 `kimi/agentic-video-deep-reasoning`，不另建分支）
**Created**: 2026-11-25
**Status**: Spec Complete · Plan & Tasks Ready
**Migration Slot**: **零新迁移槽**（复用 `V22`/`V25`/`V29`/`V30`/`V31`/`V35`/`V36`/`V37`，保留 **`V38`** 空闲给真正需新增 DDL 的特性；`WorkingSet.bookmarks` 走 `V30` 快照 Pydantic 兼容加法字段，`storage_objects`/`observations`/`index_vectors` 复用既有表及 PG/SQLite 适配层）
**Upstream Contracts**: [Constitution v1.6.0](../../.specify/memory/constitution.md)、[specs/_registry/README.md](../_registry/README.md)、[058 single-agent-video-workspace](../058-single-agent-video-workspace/spec.md)、[056 huawei-cloud-readiness](../056-huawei-cloud-readiness/spec.md)、[055 region-multisource-investigation](../055-region-multisource-investigation/spec.md)、[054 investigation-precision-speed-scale](../054-investigation-precision-speed-scale/spec.md)、[049 adaptive-investigation-effort](../049-adaptive-investigation-effort/spec.md)、[047 long-video-tiered-context](../047-long-video-tiered-context/spec.md)、[043 unified-investigation-session](../043-unified-investigation-session/spec.md)、[057 mcp-server](../057-mcp-server/spec.md)
**Input**: 基于对当前系统 7 类侦查工具（快进概览 / 真逐帧细看 / 倒放溯因 / 书签回看 / 动态跟随抠图放大 / 物理测距与同纵深校验 / 放大图数字暗房还原）、大模型视觉观测缓存与 1M 上下文分层引擎、预算约束下多保真数学优化，以及 16 项代码级红队门禁审计形成的完整工程规格。

---

## 0. 问题陈述与范围边界（承接 `058 P0` 已止血面，补齐原生侦查与架构闭环）

在 [058-single-agent-video-workspace](../058-single-agent-video-workspace/spec.md) 的 P0-A..F 止血修复完成后（`inspect_video_window` 已补入 `video_id`/`layout`/`adaptive_dedup`，`scan_video_segments` 已发射 `session_observations`，`detect_window` 已裁切 `tracks`，`recall_observation` 已可缓存并去重结构化摘要，A4 `investigate` 已切回同一 `InvestigationSession + VWM`），平台在复杂视频侦查、超长多路监控上下文治理与多工具精确调度上仍存在六组已核实的结构性缺口：

1. **工具参数面与执行密度未彻底收口**：`specs.py:518-531` 与 `eyes_tools.py` 中的工具契约仍缺 `video_id`/`layout`/`adaptive_dedup`/`target_handle` 新字段，系统提示词未对齐且易错传 `xywh`/`xyxy`；`measure_gap_window`（`agent_runtime.py:3553-3560`）虽接了 `video_id` 参数但体内部仍硬读 `eyes_video` 且固定抽 `count=8` 帧；`eyes.py:774` 在 `adaptive_dedup=True` 且 `span >= 6s` 时 `min(4.0, ...)` 仍暗降显式高 `fps`；缺原生物理帧号步进（`frame_step>=1`）、静态段感知与按运动信息分布的等弧长重采样。
2. **关键窗口“倒放溯因”全库缺失，且未穿透独立裁判**：所有取证链路均强制 `t0 < t1` 升序看图；面对“地上已有遗留物/人已倒地/车辆已撞”却起因不清的场景，模型无法主动倒放追溯，且直接送倒序帧给 `verify.py` 独立裁判会因时间序误解而误判 `unsupported`。
3. **抠图放大静止断框 & 无检测器兜底 & 测距能力残缺**：`zoom` 对整个时间窗只裁中点单个静态框，移动目标极易跑框；当目标是非 COCO 类别或远景小目标导致 YOLOX 漏检时无 `target_handle` 可用；`perception/geometry.py` 已有同纵深与単应基础却未暴露进 Agent 工具面，模型缺带误差边界的相对物理测距能力；低清模糊 ROI 仅靠 `cv2.INTER_CUBIC` 插值，无物理多帧亚像素复原（`darkroom/` 仍未建）。
4. **缺一等书签回看与跨轮 DB 全文唤醒**：折叠（VWM）后早期疑点缺结构化书签常驻载体；`_c0_observations` 仅存活于单轮内存，第 2 轮追问调 `recall_observation` 无法回查第 1 轮已落 `observations` 表的观察；`catalog/` 18 个 stage 尚未接通主流水线；`retrieval/search.py:411` 仍有 20K `vector_json` 暴力截断（且需同时兼容单机 SQLite 与 `056` 生产 PostgreSQL 多副本）。
5. **感知通道偏科（缺音频异常 & 静态变化）与跨源时钟假设脆弱**：L0 免费信号仅靠相邻帧差，面对遮挡期遗留物/拿走静物/慢变积水及声学突变（撞击/碎裂/呼救）存在盲区；`SubagentRail` 沿用 `0.5` 几何衰减；跨机位 `unknown` 时钟若当 `0` 会污染时空核，实拍分屏录像与烧录 OSD 时间戳缺识别映射。
6. **16 项门禁与运行期约束必须前置闭环**：包括严守 `check_session_architecture.py` 的 `fixed_prompt_tool_sequence` 规则（严禁在 `_system_prompt` 写“先 A 再 B 再 C”固定步骤）及 `*Planner`/`*Writer` 禁止规则；单视频活跃工具白名单严控 **≤15** 个（合并 `revisit_moment` 与 `mount/unmount`）；`WorkingSet.bookmarks` 向后兼容 `extra="forbid"`；`mark_moment` 隔离出 `_PARALLEL_READ_TOOLS`；贯通 `056 pts_us` `TimeBase` 与 `SourceFrameLocator`；禁止 054 累计 Token 硬限；禁止宪法 III 人脸生物特征恢复；禁止神经超分在 `classify_evidence_tier` 越级覆盖原生帧。

> **范围边界声明（明确不做）**：
> - **不建实时在线流链路**（归 `017-live-video-runtime`）；
> - **不新建第二执行循环或预规划器**（宪法 X，全功能通过工具参数、只读 `TaskPlanningRail` 投影与 `catalog/` 后台任务进入既有唯一 `InvestigationSession`）；
> - **不引入人脸恢复模型（GFPGAN/CodeFormer 等）或监控人员人脸库/生物特征比对**（宪法 III 隐私红线）；
> - **不以 `059` 占新 DB 迁移槽**（`V38` 保留空闲）；
> - **未完成独立人类双标 GT 评测集采标前，所有准确率/召回/OCR 提升率指标必须标 `provisional`**（宪法 VI）。

---

## User Scenarios & Testing *(mandatory)*

### User Story 1 - 收口 P0 工具契约、原生逐帧与关键窗口倒放（Priority: P1 · MVP）

侦查 Agent 在查看快速动作或追查因果起因时，可以调用参数与提示词完全对齐的 `inspect_video_window`（`dense_frames` / `zoom` / `scan`）与 `measure_gap_window`：支持显式 `fps` 不被静默降频、支持物理帧号原生步进 `frame_step >= 1`（`1` 为无跳帧逐帧）与按运动弧长动态分配帧数的等弧长采样（静帧期有固定最小兜底间隔）；在因果不清时可将 `order="reverse"` 启用帧内 `[REV k/N]` 水印倒放追溯；同时四层独立裁判与内容缓存严格隔离方向与采样参数，提示词严守声明式门禁规则。

**Why this priority**: P0 签名/提示词/采样密度断裂是模型选错工具或漏掉瞬间动作的直接原因；真逐帧与倒放则是复杂因果推理的基础感官能力，且必须在第一阶段就守住架构门禁和独立裁判不误杀。

**Independent Test**: 单视频/多视频沙箱测试中：① 校验 `TOOL_SPECS`、函数签名、JSON Schema 三者 100% 对齐，显式传 `fps=8.0` 在 ≥8s 窗不被压回 `4.0`，`measure_gap_window(video_id=...)` 真正读指定视频且抽帧满足 ≥2fps；② 校验 `frame_step=1` 基于实测 `TimeBase` 解出连续零跳帧且等弧长分配把帧优先压给突变峰值区而静态段不超 `max_gap_s`；③ 校验 `order="reverse"` 返回逆序帧带 `[REV]` 水印，同时写入裁判的 `review_payloads` 保持规范正序且缓存键区分 `forward/reverse`；④ 运行 `check_session_architecture.py --check --tree WORKTREE` 无 `fixed_prompt_tool_sequence` 告警。

**Acceptance Scenarios**:

1. **Given** 一段 ≥8s 的多视频会话（含 VFR 流），**When** 模型调用 `inspect_video_window(tool="dense_frames", start_s=10, end_s=20, fps=8, frame_step=1, video_id=vid_b)`，**Then** 系统解析 `vid_b` 实测 `pts_us` 时基（`TimeBase`），不被 `adaptive_dedup` 暗降到 4fps，顺序解码并返回严格递增的原生帧与真实时间戳，填入 `SourceFrameLocator`。
2. **Given** 模型在 `t=15s` 发现地面已有遗留包裹/人员已倒地但起因不明，**When** 模型调用 `inspect_video_window(tool="dense_frames", start_s=8, end_s=15, order="reverse")`，**Then** 物理层先正序解码再逆序封装帧并烧录 `[REV 1/N]` 高对比标识，视觉描述提示词要求逆向追踪起始阈值秒再按正向时序作答；而轮末独立裁判 `verify.py` 消费的是**规范正序帧**（或显式感知逆序标识），不会将正确倒序溯因误判为 `unsupported`。
3. **Given** 系统提示词已更新全部新能力说明与坐标纠偏卡，**When** 运行仓库四门检查，**Then** `_system_prompt` 不包含任何顺序规定用语（如“先…再…”/“order:”），100% 通过 `fixed_prompt_tool_sequence` 门禁，且 KV Cache 动态提示统一留在末尾动态 `UserMessage`。
4. **Given** 用户明确要求导出可播放的倒放证据片段，**When** 触发 `reverse_clip`（仅在导出意图下开放），**Then** 生成受最大时长 `MAX_REVERSE_SPAN_S=30s` 限制与 ffmpeg 超时保护的本地倒放 MP4 并记入双轨本地成本；超限诚实拒绝。

---

### User Story 2 - 动态跟随抠图放大、无检测器兜底与相对物理测距（Priority: P1 · MVP）

侦查 Agent 需要放大追踪移动行人/车辆或远景细微动作时，可直接传入 `target_handle`（或多关键帧锚点 `roi_keyframes`），系统自动基于 `WorkingSet.entity_graph` 轨迹经 **1€ Filter** 抗抖插值逐帧居中裁切放大（不跑出画面），并支持双目标动态并集框；若小模型漏检或面对非 COCO 目标导致没有 `target_handle`，可从 VLM 粗看给出的一帧 `roi` + `anchor_t` 启动零 Token 本地单目标跟踪兜底（或按需激活 `open_referring`），同时严禁在标清 SD 画面上盲目整帧 6×6 切片；涉及同纵深与物理距离判断时，模型调用 `measure_geometry_window` 获取受 `perception/geometry.py` 与 Jacobian 误差门约束的诚实测量。

**Why this priority**: 静态中心框放大在目标移动时必然头尾跑框，单靠 COCO 检测器必然漏掉安全帽/火苗/翻车/抛洒物，而脱离单应与误差校验的测距容易产生“远景伪精确米制”。

**Independent Test**: ① 用移动目标合成测试流验证 `Track-Following Zoom` 逐帧裁切框中心随目标移动且经过 1€ Filter 后高速段零滞后、静止段无高频抖动；验证未提供 `target_handle` 但给出 `roi` + `anchor_t` 时零 Token CSRT/光流兜底成功双向起轨，断轨 >0.5s 标 `[track_lost_pad]`；② 验证标清（SD ≤720×576）画面拒绝无条件 6×6 整帧切片；③ 验证 `measure_geometry_window` 在有≥4地面控制点单应标定时输出 `distance_m ± 2σ_d`，远景条件数爆炸（`2σ_d/d > 0.35`）时自动拒绝米制断言退回相对尺度，无标定时绝不编造米制（`metric_valid=False`）。

**Acceptance Scenarios**:

1. **Given** `detect_window` 同时返回 `bbox_xywh`、`bbox_xyxy` 及 `tracklet_id`，**When** 模型调用 `inspect_video_window(tool="zoom", target_handle="trk_12", start_s=10, end_s=14)`，**Then** 系统对 `[9.5, 14.5]` 内 `trk_12` 离散框用 1€ Filter 平滑并逐帧居中外扩 25% 裁切放大至统一稳定尺寸（短边 ≥256px、上采样 ≤2.5×），缺失或插值帧显式标注 `[trk_12·interp]` 或 `[track_lost_pad]`。
2. **Given** 目标为小模型未检出的“掉落快递袋”，**When** 模型传 `tool="zoom"` 与单帧粗框 `roi` 及 `anchor_t=12.4`，**Then** 系统优先启用本地零 Token 单目标跟踪器在窗内双向跟踪起轨；若跟踪置信过低或跟丢，则如实回落逐帧局部裁剪或提示接入 `open_referring`（无权重诚实返回 `referring_expression_unavailable`），不假装跟踪成功。
3. **Given** 模型需判定画面中前后两车是否真正并排还是远近透视重叠，**When** 调用 `measure_geometry_window(metric="ground_plane", track_pair=["trk_1", "trk_2"], video_id=vid)`，**Then** 复用 `geometry.py` 计算接地点底边比值并按 `GROUND_PLANE_TOL=0.30` 返回 `same_depth_plane`；若请求 `metric="distance"` 但无标定且无局部 `reference_scale`，返回 `metric_valid=False, reason_code="metric_uncalibrated"` 与纯像素尺度，禁止单目深度猜测。

---

### User Story 3 - 一等书签回看（不扩膨胀工具集）与跨轮持久观察回查（Priority: P1）

侦查 Agent 在长视频扫片发现可疑点但暂不细看时，可用轻量只写工具 `mark_moment` 将疑点钉入 `WorkingSet.bookmarks`（向后兼容历史 `WorkingSet` 快照，且隔离在只读并发池之外防止 CAS 竞态）；之后可一轮批量或按需调用既有的 `inspect_video_window(bookmark_id=...)` 直接展开该书签（不再新增 `revisit_moment` 独立工具，保证单视频常驻工具数严控 **≤15** 个），自动穿透 `043 M-3` 重复观察门并建立 `refines` 精化边；跨轮多轮追问时，`recall_observation` 能在内存未命中后安全回查 DB `observations` 表，且仅被 `Bookmark` / `PinnedVisualCard` / `Claim` 引用的关键帧走内容寻址归档进 `storage_objects`。

**Why this priority**: 书签回看解决了长片和并发场景下“边看边丢线索”的核心痛点，跨轮 DB `recall_observation` 解决了第 2 轮失忆问题，而合并参数守住 ≤15 工具红线可保 054 好不容易压下来的 KV Cache 性能不退化。

**Independent Test**: ① 校验单视频默认/多条件下 `_select_active_tool_names` 返回数量均 **≤15**，且 `mark_moment` 不在 `_PARALLEL_READ_TOOLS` 中；② 反序列化不含 `bookmarks` 字段的历史 `WorkingSet` 快照成功恢复为 `()`；③ 先标书签 `bm_01` 再调 `inspect_video_window(bookmark_id="bm_01", tool="dense_frames")` 成功通过重复观察门并写入 `refines` 边将 `bm_01` 置 `resolved`；④ 在第 2 个独立对话轮调 `recall_observation(obs_id_from_turn_1)` 命中 DB `observations`（跨用户/跨租户同形 404）；⑤ 同 SHA-256 关键帧写入 `storage_objects` 幂等去重并扣减租户配额。

**Acceptance Scenarios**:

1. **Given** 模型扫全片时在 3 处看到疑似交接与停留，**When** 依次或批末调用 `mark_moment(t_start, t_end, note, video_id, roi?, target_handle?, priority?)`，**Then** 零模型调用地记录 `bm_01..bm_03` 进 `WorkingSet.bookmarks`，并在上下文折叠（VWM）后以单行紧凑清单 `[OPEN BOOKMARKS]` 常驻焦点击发区，绝不因后续窗口折叠丢失早期疑点。
2. **Given** 工作集中存在 `open` 状态的 `bm_01`，**When** 模型调用 `inspect_video_window(bookmark_id="bm_01", tool="dense_frames", order="reverse")`（可同轮并行发出多个书签），**Then** 系统自动回填书签对应的 `video_id + [t_start-padding_s, t_end+padding_s] + roi/target_handle`、附带 `purpose="verify"` 通过重复观察门禁，完成后写入精化边并更新 `bm_01.status="resolved"`。
3. **Given** 用户在同一视频多轮会话中发起第 2 轮追问，**When** 模型调用 `recall_observation(obs_id)` 查阅第 1 轮折叠掉的长观察文本，**Then** 内存 `_c0_observations` 未命中时按 `tenant_id + user_id + investigation_id` 回查 DB `observations` 全文，查无或跨权一律同形 404/not_found；第 1 轮已标 `Pinned`/书签/`Claim` 的证据帧可在 `storage_objects` 按 TTL 期内稳定读回。

---

### User Story 4 - L0 全能雷达、1M 分层挂载卸载与双后端云兼容检索（Priority: P2）

面对 30–120 分钟单/多路视频，后台在入库后通过带分布式锁的异步 `catalog/` 流水线编译 L0 物理锚点、L1 全片缝合台账与 L2 `MacroSpine`（未编译完时诚实回退在线降级路径）；L0 雷达补齐**长跨度结构差分**（抓静态遗留物/消失/慢变）与**声学能量突变/ASR 三态**；`SubagentRail` 按显式分片配额调度并消解 `0.5^k` 衰减；主上下文以 **128K 为甜点水位（≤256K 自动折叠/卸载，绝不对累计总消耗设硬熔断，符合 054 FR-008）**，通过单一按需工具 `segment_context(action="mount"|"unmount")` 物理挂载/卸载 L2 分段；检索层抽象为 SQLite（FAISS/sqlite-vec）与生产 PG 多副本（`pgvector`）双后端并彻底消除 20K 截断；多源时钟 `unknown` 时强制 $\alpha_{cc'}=0$ 并标注分屏/OSD 时间锚。

**Why this priority**: 只有打通冷建档、双后端 ANN 与可控 `mount/unmount`，同时补全声学、静态物、OSD 时钟与 `unknown` 偏移防呆，平台才能真正在 1M 上下文模型上稳定、准确地处理多路长视频并兼容 `056` 华为云多副本栈。

**Independent Test**: ① 验证 `catalog BUILD` 仅由持有分布式锁（兼容 `056 RESUME_LEADER`）的单一副本编译 L0+L1+L2，输出 `MacroSpine` ≤3K tokens/30min；② 构造“中间静态放下包裹”和“含音轨撞击声/无音轨”测试片，验证 L0 长跨度 SSIM 通道捕获遗留物、音频三态诚实输出且不把 `audio_absent` 报成“无声音异常”；③ 在挂载某段再调 `segment_context(action="unmount", segment_id=...)` 后断言活跃消息列表移除该段载荷而 `agent_run_events` 与 `WorkingSet` 100% 保留；④ 在 SQLite 与 PostgreSQL 两种配置下运行 ≥25,000 向量条目检索测试验证无 20K 截断漏召回；⑤ 验证 `alignment="unknown"` 时跨机位先验传播为 0，烧录 OSD 时钟输出映射记录。

**Acceptance Scenarios**:

1. **Given** 两副本生产环境同时收到同一长视频入库或 `BUILD` 请求，**When** 异步编译器启动，**Then** 通过分布式租约/锁仅允许单副本执行解码与 `detect/stitch/embed/spine`，同时写入 L0 长跨度背景差分峰值与音频/ASR 三态记录（`audio_present / audio_absent / asr_unavailable`）。
2. **Given** 上下文接近 128K 甜点或某 5 分钟精细段落已摘录进 `CaseBoard`，**When** 模型调用 `segment_context(action="unmount", segment_id="seg_03")`（或系统触发超阈值 LRU 逐出），**Then** 对应挂载消息从下轮发往网关的 prompt 数组彻底移除，声明写入压缩日志，而 041 Trace 与 DB `observations`/`WorkingSet` 保留完整原文可供 `recall_observation` 唤醒。
3. **Given** 某多机位组 `cam_a` 与 `cam_b` 时钟对齐为 `unknown`，或画面左上角烧录 OSD 墙钟时间与流时间差 8 小时，**When** 进行选窗探测与多路分析，**Then** 跨机位时空耦合严格置 `alpha=0`（绝不把未知偏移当 `0`），OSD 映射在首帧 2 帧探查后写入锚点提示，避免模型把烧录时间当视频绝对秒。

---

### User Story 5 - 数学调度信号（BOCPD/CUSUM、只读 EIG、SPRT 折减）与纠错撤回联动（Priority: P2）

在不违背“唯一执行循环、不造 `*Planner`”宪法底线的前提下，L0 `motion_map` 升级为 **BOCPD + 双边 CUSUM** 联合变点雷达，并强制保留 P1 对照窗（2 随机未命中 + 1 命中窗，宪法 VI）；时空信念地图、分区拟阵覆盖、期望信息增益（EIG）排序与同前缀并发聚批以**只读建议信号包**投影给 `TaskPlanningRail` 与 `ResourcePools`（LPT + Work-Stealing），由主 Agent 决定何时收工；停止判定若参考 SPRT 似然比，必须计入相邻帧/单模型**有效样本相关性折减**，且**任何否定停止都必须受 `CoverageCube` 物理覆盖硬门兜底**；当发生用户纠错或 Claim `withdrawn/superseded` 时，同步重置对应时空单元格信念熵以便后续复查。

**Why this priority**: 数学方法能实质降低长视频空转与盲看浪费，但若独立成调度器会踩宪法 X 门禁，若忽略观察相关性会造成 SPRT 过早否定停机，若忽略撤回反馈会让信念图锁死误判区。

**Independent Test**: ① 验证 `check_session_architecture.py` 对提示与轨检改动 100% 绿（零新增 Planner/Writer）；② 合成阶跃缓变异常与微弱徘徊流验证 CUSUM/BOCPD 召回与耗时，且 `motion_map` P1 对照样本含 ≥2 个非峰值对照窗；③ 验证连续高相似帧注入使 SPRT 有效样本数显著小于名义帧数，且未达全片物理覆盖前即使对数似然比达下界也不触发否定停止；④ 提交一次 Claim `withdrawn` 后断言对应信念网格单元熵值恢复高位，EIG 排名重新推荐复查该窗。

**Acceptance Scenarios**:

1. **Given** 全片存在微弱缓慢渗水或渐进拥堵，**When** 运行增强型零 Token `motion_map`，**Then** 通过双边 CUSUM 与 BOCPD 输出连续突变概率 $P(r_t=0)$ 与跨时段（分区拟阵前/中/后保底）候选窗，附带对照基线窗送入上下文。
2. **Given** 主循环持有已读观测或遇单模型自我复核，**When** 评估停止充分性或下一候选窗 EIG 性价比，**Then** 相邻重叠帧按相关性权重折减有效独立样本数，仅作为 `TaskPlanningRail` 的只读 `[DynamicPlanningHints]` 推荐，不强制替代模型选工具；未达 `CoverageCube` 覆盖门槛绝不因负向 SPRT 停止。
3. **Given** 某条 `Claim` 被用户纠正或系统标为 `withdrawn/superseded`，**When** 下一轮模型呼叫前运行 `VisualWorkingMemoryProcessor`，**Then** 在逐出该文本记忆的同时逆向抬高信念地图中对应 `(source_id, [t_start, t_end])` 单元格的先验不确定度。

---

### User Story 6 - 数字暗房高清还原与双轨/隐私/阶梯隔离（Priority: P3 · GT 门控）

新建纯物理优先的数字暗房模块 `src/panoptes/darkroom/`：针对远景模糊车牌、标识牌或暗光细节，通过 `inspect_video_window(..., enhance="physical"|"neural")` 触发：先执行 6 维退化评估与**亚像素运动多样性门检**（H.264 宏块复制导致位移 `<0.15px` 时立即短路退回 `Lucky Frame + CLAHE`）；达标时在 2× Lanczos 网格上运行 `cv2.findTransformECC` / 密集光流 + 残差门控 weight $M_k$ MAP 多帧融合（带硬超时 4s 与 `_record_local_work` 双轨计时）；条件 `L_neural` 默认关闭（由特征开关与 20–30 例真实模糊 OCR GT 门控开放），**宪法 III 红线明确禁止任何人脸超分/恢复模型接入**；送交 VLM 采用 `LEFT: RAW NATIVE | RIGHT: ENHANCED` 对比图，同时向 `verify.py` 传入独立 `raw_frames`，且 `classify_evidence_tier` 严格禁止 `enhanced="neural"` 覆写任何原生细看/放大结论，也禁止将增强图用于测距/分割/ReID 计算。

**Why this priority**: 先通过零依赖、零幻觉的 `L_phys` 解决静止/刚性目标模糊与暗光问题，把风险更高的神经超分推迟到 GT 门控之后，并用双轨与阶梯限制从系统结构上杜绝伪证与隐私违规。

**Independent Test**: ① 验证位移 `<0.15px` 的静态编码流主动短路走 `Lucky Frame + CLAHE`，存在微抖动的模糊牌照多帧流运行 `L_phys` 无重影并超时守卫 ≤4s、`decoded_frames/cpu_s` 完整入账；② 验证启用 `enhance="neural"` 而未配置权重或未开灰度开关时诚实返回 `sr_model_unavailable`；尝试挂载人脸恢复类型插件被架构/单测直接拒绝；③ 验证 `classify_evidence_tier(tool="zoom", enhance="neural")` 返回 `visual_aid` 且 `supersedes_lower_density` 返回 `False`（绝不推翻原生 `l2_dense`）；④ 验证 `verify.py` 独立裁判读 `raw_frames`，测距/掩码/ReID 工具入口拒绝 `evidence_role="neural_visual_aid"` 产物。

**Acceptance Scenarios**:

1. **Given** 远景斜拍且运动轻微晃动的模糊车牌窗，**When** 模型调用 `inspect_video_window(tool="zoom", target_handle="trk_8", enhance="physical")`，**Then** 暗房先选最锐利参考帧，检验帧间有效亚像素偏移达标后执行 ECC + 残差门控 MAP 融合并透视校正，输出 `LEFT RAW | RIGHT ENHANCED (l_phys)` 对比图供视觉辅助读字，同时记录 `evidence_role="physical_visual_aid"` 与原生图句柄。
2. **Given** `PANOPTES_DARKROOM_MODE=physical`（默认），**When** 模型请求 `enhance="neural"` 且未通过 GT 门控开启开关，**Then** 诚实返回 `sr_model_unavailable` 并回退/提示可选 `physical` 或原生 `zoom`，不以 `INTER_CUBIC` 冒充神经超分；即便在灰度打开后产出 `neural_visual_aid`，亦不得参与物理测量、ReID 或推翻原生细看观察。

---

### Edge Cases

- **静态段遮挡遗留 / 搬离**：视频全程固定机位、无明显瞬时大动作但某人借路过遮挡放下/拿走小包 → L0 长跨度背景差分捕获前后净变化；等弧长采样保底 `max_gap_s` 间隔不漏采。
- **标清监控 6×6 盲目切片**：当视频分辨率处于标清范围（如 704×576）时，小目标放大或检测工具禁止整帧开 6×6 切片（按 `station_congestion` 实证纪律仅在局部 ROI 或 ≥1080p 时切片）。
- **无音轨 / 坏音轨 / 缺 ASR 权重**：沿用 `056` 入库丢弃损坏音轨元数据，报告与上下文明确输出 `audio_absent` / `asr_unavailable`，严禁表述为“未检测到声音异常”。
- **历史 `WorkingSet` 快照升级**：恢复 `058` 及更早期保存在 DB `investigation_working_sets` 中不含 `bookmarks` 键的 JSON，不得因 `extra="forbid"` 抛 Pydantic 校验崩溃（默认值 `()` 兼容）。
- **低码率零位移固定视频请求 `enhance="physical"`**：亚像素多样性 `<0.15px` 时自动短路仅取 Lucky Frame + CLAHE 并明示 `mfsr_skipped_low_parallax`，避免空烧 4 秒 CPU。
- **VFR 剧烈变帧流启用 `frame_step=1` / `order="reverse"`**：全程读取 `056` `TimeBase` 实测 `pts_us` 映射每帧时间戳；缺实测时基表时置 `boundary_eligible=False` 并如实标注。
- **非幂等写工具被错误并发调度**：一轮同时吐出 `mark_moment` 与多个 `inspect_video_window` 时，运行时先序列化提交 `mark_moment` CAS 更新，只将只读窗口放进 `_PARALLEL_READ_TOOLS` 并发池。
- **用户连续纠错 + 重问冲突**：用户撤回某 Claim 同时继续追问，系统优先在 `BEFORE_MODEL_CALL` 清理 VWM 文本、重置信念熵并单调推进 `WorkingSet` 版本号，阻止迟到分支写回旧状态。

---

## Requirements *(mandatory)*

### Functional Requirements

#### 工具契约补全、真逐帧与倒放（US1）

- **FR-001（P0 遗留参数面彻底对齐）**：系统 MUST 在 [harness/specs.py](../../src/panoptes/agent/harness/specs.py) 与 [eyes_tools.py](../../src/panoptes/agent/eyes_tools.py) 为 `inspect_video_window`、`measure_gap_window`、`read_frame_text` 完整公开 `video_id`/`layout`/`adaptive_dedup`/`target_handle`/`frame_step`/`order`/`enhance`/`bookmark_id` 契约且 `roi` 对非 `zoom` 保持 nullable；`measure_gap_window` MUST 按 `video_id` 解析目标视频（不再读死 `eyes_video`）并将抽帧密度提高到满足 ≥2fps；[eyes.py:774](../../src/panoptes/agent/eyes.py#L774) 在显式 `fps > 0` 且 `adaptive_dedup=True` 时 MUST 取 `max(eff_fps, 4.0)` 作为候选池采样率底线（不再 `min(4.0, ...)` 暗降）。
- **FR-002（单视频工具白名单严格 ≤15）**：`_select_active_tool_names`（[agent_runtime.py:2187](../../src/panoptes/agent/agent_runtime.py#L2187)）在单视频调查模式下暴露的活跃工具总量 MUST **≤15 个**；“回看书签”功能 MUST 通过 `inspect_video_window(bookmark_id=...)` 实现而非独立注册 `revisit_moment`；“段挂载/卸载” MUST 合并为单一工具 `segment_context(action="mount"|"unmount")` 且仅当 `video_duration_s >= 180` 并存在有效 L2 骨架时才加入活跃白名单。
- **FR-003（原生帧步进与等弧长重采样）**：`eyes` 层与 `frames.py` MUST 支持 `frame_step >= 1`（`1` = 物理无跳帧逐帧），通过先寻找 `t0` 前最近关键帧再用 `grab()/retrieve()` 顺序解码；所有帧时间戳与 `SourceFrameLocator` MUST 消费 `056` `pts_us` 实测 `TimeBase` 表；启用 `adaptive_dedup=True` 时，帧预算按累积运动弧长 $A(t) = \int_{t_0}^{t}(\varepsilon + v(u))du$ 等弧长分布，且保底系数 $\varepsilon$ MUST 保证任意相邻采样间距不超过当前档位 `max_gap_s`；单次解码受网关 ≤7MB/≤45 帧硬红线约束。
- **FR-004（关键窗口倒放与导出隔离）**：`inspect_video_window` 对 `dense_frames`/`zoom` MUST 支持 `order="forward"|"reverse"`（受灰度开关 `PANOPTES_ENABLE_REVERSE_INSPECT` 控制）；倒放时正序连续解码再内存中反转序列、烧录 `t=XX.XXs [REV k/N]` 水印，并在视觉描述提示中强制模型逆向定位再按正向时间还原汇报；面向用户导出的 `reverse_clip` MUST 归口媒体生产工具、受 `MAX_REVERSE_SPAN_S=30s` 限制，默认不在单视频基础观察白名单内常驻。
- **FR-005（独立裁判规范化时序兼容与缓存隔离）**：`SessionRuntimeAdapter` 写入 `scope.review_payloads` 供四层独立裁判（[verify.py:1674](../../src/panoptes/agent/session/verify.py#L1674)）检查时，对于 `order="reverse"` 观测 MUST 保证送交裁判的是按规范升序重排的原始帧（或显式透传 `frame_order="reverse"` 供裁判感知），防止时间误判导致 `unsupported` 误杀；`frame-cache@2` 与七项指纹 MUST 显式编码 `order`、`frame_step`、`enhance`、`target_handle` 与 `darkroom_version`。
- **FR-006（合规声明式系统提示词与 KV 前缀锁定）**：`_system_prompt`（[agent_runtime.py:5864](../../src/panoptes/agent/agent_runtime.py#L5864)）更新新能力契约、坐标防呆说明（优先 `target_handle`、区分 `xywh/xyxy`）及证据分辨力说明时，**严禁**写入任何规定固定工具顺序的 SOP（严守 `check_session_architecture.py:619-627` `fixed_prompt_tool_sequence` 门禁）；动态变化的书签/工作记忆/`MacroSpine`/规划提示统一放置于末尾动态 `UserMessage`，确保系统前缀 KV Cache 100% 稳定。

#### 动态跟随抠图、兜底跟踪与物理测距（US2）

- **FR-007（动态跟随抠图与 1€ Filter 平滑）**：`inspect_video_window(tool="zoom")` 收到 `target_handle` 或多关键帧 `roi_keyframes` 时，MUST 提取窗内前后 `±0.5s` 观测轨迹，应用 **1€ Filter**（$f_c = f_{c,\min} + \beta |\dot{\hat{x}}_t|$）按目标速度自适应滤波中心与宽高后逐帧外扩 25% 裁切至稳定输出尺寸（短边 ≥256px、上采样 ≤2.5×）；多目标/双目标 `pair` 传参时每帧实时计算并集居中框；插值点及断轨 >0.5s 帧 MUST 在帧内烧录 `[interp]` / `[track_lost_pad]`。
- **FR-008（无检测器单目标跟踪兜底与 SD 切片禁令）**：当 `detect_window` 因非 COCO 类别或远景小目标漏检未产出 `target_handle` 时，若调用方提供单帧 `roi` + `anchor_t`，`zoom` MUST 支持启动本地零 Token 单目标跟踪器（如 OpenCV CSRT / 光流模板）双向跟框裁剪（跟丢诚实标注，优先并接可配置的 `providers/open_referring.py` 开放词汇定位且缺权重 fail-closed）；`detect_window` 返回 MUST 双写 `bbox_xywh` 与 `bbox_xyxy`；且明确按 `station_congestion` 实证纪律**禁止对 SD 标清源（宽 ≤720）盲目开启 6×6 整帧切片**。
- **FR-009（相对物理测距工具与 Jacobian 误差边界门）**：新增 `measure_geometry_window(start_s, end_s, track_pair?, entity_pair?, target_handle?, metric="ground_plane|ttc|velocity|distance", reference_scale?, video_id?)` 加入 `ROLE_TOOLS["assistant"]` 与 `_PARALLEL_READ_TOOLS`，底层直接复用 [perception/geometry.py](../../src/panoptes/perception/geometry.py) 守住唯一几何事实源：`ground_plane` 输出同纵深比值与 `same_depth_plane`（阈值 0.30）；`ttc` 输出相对碰撞时间（`metric_valid=False`）；`distance` 仅在具备可靠单应（≥4 地面点、`reprojection_error_px <= 5.0`）时输出 `distance_m ± 2σ_d`（经一阶 Jacobian 误差传递，远景相对误差 $2\sigma_d / d > 0.35$ 自动拒绝精确米制输出），或凭显式局部 `reference_scale` 输出标注为估算值的参考距离；缺标定与缺参照时 MUST 返回 `metric_valid=False, reason_code="metric_uncalibrated"`，严禁单目深度估计编造米制。

#### 书签回看与跨轮持久记忆（US3）

- **FR-010（兼容扩充 `WorkingSet.bookmarks` 与状态写入隔离）**：在严格保留 `SessionContractModel` `extra="forbid", frozen=True` 契约与向后兼容默认值 `= ()` 的前提下，于 `WorkingSet`（[session/state.py:581](../../src/panoptes/agent/session/state.py#L581)）增设 `bookmarks: tuple[VisualBookmark, ...] = ()`；提供零模型调用工具 `mark_moment(...)` 将疑点钉入工作集（严格隔离在 `_PARALLEL_READ_TOOLS` 之外，同轮并发批中先顺序 CAS 提交）；书签回看统一由 `inspect_video_window(bookmark_id=...)` 执行，可进 `_PARALLEL_READ_TOOLS` 并发池。
- **FR-011（自动穿透 `M-3` 重复观察门与精化边）**：通过 `inspect_video_window(bookmark_id=...)` 执行回看时，系统 MUST 自动解析书签源视频、扩展窗口、目标句柄/ROI，强制携带 `purpose="verify"`（及升档参数 `scan -> dense_frames/zoom/reverse/enhance`）通过 `043 M-3/M-03a` 重复观察门禁，产出成功后自动建立 `refines(source_obs_id -> new_obs_id)` 证据边并将对应书签置 `resolved`；上下文发生 VWM 折叠后，未闭合书签 MUST 以极简 `[OPEN BOOKMARKS]` 清单留存在焦点区。
- **FR-012（`recall_observation` 跨轮 DB 唤醒与受控帧归档）**：`SessionRuntimeAdapter._make_recall_tool`（[session/runtime.py:2790](../../src/panoptes/agent/session/runtime.py#L2790)）在单轮内存 `_c0_observations` 未命中时，MUST 以 `tenant_id + user_id + investigation_id` 为窄作用域回查 DB `observations` 表全文（跨权或不存在统一同形 not_found）；关键证据帧归档到 `storage_objects` **仅针对**被 `VisualBookmark`、`PinnedVisualCard` 或已提交 `Claim` 引用的帧，MUST 按 SHA-256 去重、支持 TTL 清理策略，并同步计入 `056` 每用户 `storage_quota_bytes` 配额校验。

#### L0 多通道、1M 分层挂载卸载与双后端 ANN（US4）

- **FR-013（L0 静态结构变化 & 声学/ASR 三态双通道补齐）**：零 Token L0 雷达 MUST 在既有帧间差分之外增加 ① **长跨度背景/结构差分通道**（对比全局/局部参考帧 $B_0$ 与 $t-\Delta T$ 的网格 SSIM 变化，专抓遮挡期间放入/拿走的遗留物或缓慢变化）与 ② **声学能量突变通道**（接入 [media/audio.py](../../src/panoptes/media/audio.py)）；所有音频/ASR 输出及 L2 `MacroSpine` MUST 严格区分并保留三态 `audio_present / audio_absent / asr_unavailable`（承接 `056` 坏音轨丢弃元信息），禁止把无音轨或缺权重写为“无声音异常”。
- **FR-014（异步编译接线、分布式防重算与显式分片配额）**：接通 `catalog/` 异步 L0/L1/L2 编译流水线（由开关 `PANOPTES_CATALOG_AUTO_BUILD` 控制），在多副本部署下 MUST 绑定 `056 RESUME_LEADER` / DB 租约锁防止重复编译同一视频；未完成冷建档时诚实降级走在线 `motion_map`/`scan`；`SubagentRail.create_lease`（[subagent_rail.py:70](../../src/panoptes/agent/harness/rails/subagent_rail.py#L70)）取消默认 `0.5` 几何衰减，按片数或时长比分配显式独立预算配额（与 `058 FR-025` 一致）。
- **FR-015（按需条件工具 `segment_context` 卸载与零累计上限护栏）**：提供合并型条件工具 `segment_context(action="mount"|"unmount", segment_id, video_id?)`（仅在长片且具备 L2 骨架时进入白名单），允许读取并挂载局部片段精细摘要进上下文，核验写回 `CaseBoard` 后物理卸载出后续发送网关的 prompt 数组（**041 Trace 与 `WorkingSet` 全保真**）；运行时活跃上下文工作目标控制在 **≤128K tokens**（软触发动态折叠/LRU 卸载 ≥256K 防近 1M 溢出错位与 Lost-in-the-Middle），**同时严守 `054 FR-008` 红线：绝不对单次调查的累计总消耗输入 Token 设硬熔断中止推理**。
- **FR-016（双后端 ANN 检索去截断 & 时钟未知归零 & OSD/分屏）**：替换 [retrieval/search.py:411](../../src/panoptes/retrieval/search.py#L411) 20K `scan_limit` 暴力 JSON 扫描，通过后端抽象层同时支持 ① 单机 SQLite 模式（FAISS / sqlite-vec）与 ② `056` 生产多副本 **PostgreSQL `pgvector` + OBS 分片索引**（受 `PANOPTES_ANN_BACKEND=linear|faiss|pgvector` 控制，兼容降级）；多源时空核在 `alignment="unknown"` 时 MUST 强制跨机位耦合 $\alpha_{cc'}=0$（严禁把 `NULL` 偏移当 `0`）；L0 首帧/两帧探测识别多画面分屏模式及烧录 OSD 时钟与媒体秒数的转换锚点。

#### 数学调度信号、双轨记账与纠错重置（US5）

- **FR-017（CUSUM/BOCPD 与对照窗纪律）**：`eyes.py` `motion_map` 升级为双边 CUSUM（$O(T)$ 缓变漂移）与 BOCPD 变点概率联合输出，MUST 在候选集合中按分区拟阵保留前/中/后时段配额并强制插入 **2 随机未命中 + 1 命中**（如有）对照窗（宪法 VI）；`detect_window` 与 L1 统计延续同一事实源。
- **FR-018（只读 EIG 信号投影与无新增执行流）**：时空信念地图、EIG/Cost 排序及同前缀批聚提示 MUST 仅通过 `TaskPlanningRail` 产出的只读 `[DynamicPlanningHints]` 注入上下文供主 Agent 参考，复用 `ResourcePools` LPT + Work-Stealing 执行一轮多读并发；**严禁**新增 `*Planner` / `*Writer` / 预规划函数或旁路控制流（严守 `check_session_architecture.py`）。
- **FR-019（相关折减 SPRT 门控与纠错熵重置）**：基于序贯似然比计算停止建议时，对同源连续帧与同模型自审观测 MUST 引入有效样本相关性折减因子（防止虚高提前终止）；任何否定收口（$H_0$）**MUST 受 `CoverageCube` 物理覆盖完成门槛硬约束兜底**；每次发生 Claim `withdrawn`/`superseded` 或 `WorkingSet.invalidations` 时，VWM 与信念地图同步重置对应时空网格单元格的不确定度以便重查；未经独立 GT 标定前，所有权重与阈值统一标注 `provisional`。
- **FR-020（双轨本地成本全入账与 CPU/内存护栏）**：逐帧 `frame_step=1`、单目标本地跟踪、倒放转码、L0 差分与 `darkroom` 运算 MUST 统一调用 `_record_local_work` 写入 `decoded_frames`、`cpu_s`、`wall_s`、`storage_bytes`，并挂载独立受控异步执行池（限制并发 ≤2–4 及单次超时上限，防 FastAPI Worker CPU 饱和或 OOM）。

#### 数字暗房高清还原与隐私/阶梯防线（US6）

- **FR-021（物理多帧 `L_phys` 与低位移短路）**：新建 `src/panoptes/darkroom/`，实现 6 维退化评估、Lucky Frame 梯峰值优选及带运动残差软权重 $M_k$ 的 2× Lanczos ECC/光流 MAP 多帧融合 + 暗光亮通道自适应 CLAHE + 四角透视矫正；处理前 MUST 执行**亚像素运动多样性门检**——帧间真实有效位移 $<0.15\text{px}$（如固定低码率 H.264 拷贝宏块）立即短路退回 `Lucky Frame + CLAHE` 并标注；单次物理暗房受硬超时 4s 守卫保护。
- **FR-022（条件 `L_neural`、GT 门控与宪法 III 生物特征红线）**：`L_neural` 由 `PANOPTES_DARKROOM_MODE=off|physical|neural`（默认 `physical`）控制，仅可在 20–30 例真实模糊 OCR/识别独立对比 GT 验证净提升且低幻觉后开放；缺权重或未授权开启时诚实返回 `sr_model_unavailable`（严禁 `INTER_CUBIC` 冒充神经恢复）；**宪法 III 硬约束：明文禁止接入任何人脸超分/恢复模型（GFPGAN/CodeFormer 等），并禁止对任何监控人物画面输出做人脸建库或生物特征比对**。
- **FR-023（双轨对照、裁判锚定与证据阶梯防越级）**：`darkroom` 产出强制合并成 `LEFT: RAW NATIVE | RIGHT: ENHANCED (l_phys|l_neural)` 对比图送 VLM 读图，且向 `scope.review_payloads` 传独立 `raw_frames`（主裁决锚）与 `enhanced_frames`（辅助对照）；同步更新 [effort.py:475](../../src/panoptes/agent/effort.py#L475) `classify_evidence_tier`：`measure_geometry_window` 归 `l4_measure`，`zoom + enhance="none"` 归 `l3_zoom`，`enhance="physical"` 标为 `physical_visual_aid` 需与原生图相互印证，**`enhance="neural"` MUST 显式降权为 `neural_visual_aid` 且禁止在 `supersedes_lower_density` 中覆盖任何原生 `l2_dense`/`l3_zoom` 结论**；严禁将任何增强图回灌入 `measure_gap_window` / `measure_geometry_window` / `segment_mask` / `reid_compare`。

#### 可观测性、双语、工作台 UI 与能力对等（全局收口）

- **FR-024（事件注册白名单与审计追踪）**：所有新增运行期可观测事件（`bookmark_marked`、`bookmark_resolved`、`segment_mounted`、`segment_unmounted`、`darkroom_enhanced`、`belief_map_updated` 等）MUST 预先登记于 [run_events.py:18-60](../../src/panoptes/agent/run_events.py#L18-L60) `EVENT_TYPES` 与 `SAFE_PAYLOAD_KEYS`，保证 `041 append-only` 写入 100% 合规、不触发线上 500。
- **FR-025（中英双语完备与错误码校验）**：所有新增工具描述、边界、错误原因码（`metric_uncalibrated`、`sr_model_unavailable`、`reverse_span_exceeded`、`darkroom_timeout` 等）、图像水印标签辅助提示、工作台前端词条 MUST 中英成对提交并 100% 通过 `scripts/check_i18n.py --check`（`missing=0`）。
- **FR-026（前端工作台增强显示适配）**：扩展 [web/app/reasoning-workbench.js](../../web/app/reasoning-workbench.js) 在关键证据帧与执行时间线处渲染 `[REV]` 倒放徽章、`RAW vs ENHANCED` 辅助对比标识及 `VisualBookmark` 时间轴锚点，严守零构建 JS 栈并清晰区分辅助图与原始证据。
- **FR-027（能力目录、医生自检与 MCP 对等对齐）**：同步更新 [capabilities/catalog.py](../../src/panoptes/capabilities/catalog.py)、诊断自检命令及 [057 mcp-server](../057-mcp-server/spec.md) 对等矩阵与 `parity.py` 声明，反映新增侦查参数、暗房/ANN 后端状态及不可用时的诚实原因码；全部查询严格维持 `tenant_id + user_id` 隔离及跨租户同形 404。
- **FR-028（灰度开关与可逆回滚）**：所有高成本或试验性能力 MUST 提供显式环境变量开关实现零代码变更一键关闭与回滚，包括：`PANOPTES_ENABLE_REVERSE_INSPECT`、`PANOPTES_DARKROOM_MODE`、`PANOPTES_CATALOG_AUTO_BUILD`、`PANOPTES_ANN_BACKEND`、`PANOPTES_EIG_HINTS`、`PANOPTES_ENABLE_LOCAL_SOT_FALLBACK`。

---

### Key Entities *(include if feature involves data)*

- **`VisualBookmark`（一等视觉书签）**：挂载于 `WorkingSet.bookmarks: tuple[VisualBookmark, ...] = ()`（兼容历史空快照）；包含 `bookmark_id`、`source_id`、`t_start`、`t_end`、`roi`、`target_handle`、`priority`（`high|medium|low`）、`status`（`open|resolved|dismissed`）、`reason_code`、`note`、`source_observation_id`、`resolved_observation_ids`、`created_revision`。
- **`DarkroomArtifact`（暗房双轨证据产物）**：关联一次原生解码片段（`raw_artifact_ref`）、退化诊断摘要、`subpixel_parallax_px`、`method`（`l_phys_lucky_clahe | l_phys_mfsr | l_neural_vsr | l_neural_sr`）、`evidence_role`（`physical_visual_aid | neural_visual_aid`）、`duration_ms` 及父图对比拼接句柄；不可作测量或生物特征识别输入。
- **`GeometryMeasurementResult`（相对物理测距结果）**：包含 `metric`（`ground_plane|ttc|velocity|distance`）、`metric_valid`、`calibration_mode`（`ground_homography | local_reference_prior | uncalibrated`）、数值及由一阶 Jacobian 推导的误差区间 `uncertainty_2sigma`、`same_depth_plane`、`reason_code`。
- **`SegmentContextMount`（上下文工作段挂载状态）**：记录于工作集瞬态挂载表，标识 `segment_id`、`video_id`、`t_start`、`t_end`、`token_estimate`、`mounted_turn` 及 `unmounted_at_turn`（卸载仅影响发往模型消息列表，041 轨迹与 `WorkingSet` 不删除）。
- **`BeliefCell` & `AudioAvailabilityState`**：信念网格单元格（按 `source_id + 时间桶` 存先验概率、熵值及 `invalidated_revision`；`unknown` 时钟禁跨源传播）；L0 音频通道三态元数据（`audio_present | audio_absent | asr_unavailable`）。

---

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001（工具面契约零拒绝与 ≤15 上限）**：`inspect_video_window` / `measure_gap_window` / `read_frame_text` / `measure_geometry_window` 函数签名、`TOOL_SPECS`、JSON Schema、提示词四端 100% 一致；单视频活跃工具池实测严格 **≤15** 个；回归重放中因缺参数/结构拒绝导致的 `invocation_rejected` 次数为 **0**。
- **SC-002（逐帧与倒放真实准确且裁判不误杀）**：在 VFR 视频流上 `frame_step=1` 提取帧的时间偏差与 `pts_us` 时基对齐误差 `< 0.05s`；`order="reverse"` 观测在四层独立裁判（`verify.py`）下可正常通过正序证据验证（不出现因倒序引发的假 `unsupported`）。
- **SC-003（动态跟随抠图与无检测器兜底率）**：在含移动小目标与非 COCO 物体的对照合成/实拍集上，`Track-Following Zoom` 与 CSRT 局部兜底保持目标停留在裁剪框内的帧占比相比单框静态中心裁切实现可量化统计与记录（未过独立人工 GT 前结果标 `provisional`）。
- **SC-004（书签回看防遗漏与跨轮唤醒）**：多轮长片对话（≥3 轮跨 30 分钟视频）中，第 1 轮已标记 `Bookmark` 在触发上下文折叠后 100% 留存于焦点工作集且可经 `inspect_video_window(bookmark_id=...)` 过 `M-3` 门回看；第 2 轮调用 `recall_observation` 对第 1 轮 DB `observations` 全文唤醒命中率 100%（跨租户/跨用户 100% 同形 404）。
- **SC-005（1M 工作水位稳控与去截断检索）**：连续执行 50+ 次工具观察或 ≥30 分钟 × 4 路分析时，单次发出请求活跃上下文通过挂载卸载与折叠稳定控制在 **≤128K tokens**（软阈值 ≤256K，**零累计 Token 硬顶中止**）；在 ≥25,000 向量条目测试库中，SQLite/FAISS 与 PG/pgvector 两类后端均消除 20K `scan_limit` 静默漏召回。
- **SC-006（物理测距误差诚实拒绝率）**：有有效标定时距离输出附带 $\pm 2\sigma_d$；对极端远景（$2\sigma_d / d > 0.35$）与无标定/无局部参照场景，100% 拒绝输出虚假米制（`metric_valid=False`），严格遵循 `geometry.py` 红线。
- **SC-007（暗房 GT 门控与隐私零越界）**：`L_phys` 亚像素多样性门在低位移码流上 100% 短路免空耗；`L_neural` 在完成 20–30 例真实模糊 OCR/目标辨识对照 GT 测出净提升前默认开关为 `off`/`physical`；所有单测与红队检查确认 0 个人脸恢复调用、0 次 `neural_visual_aid` 越级推翻原生观测。
- **SC-008（感知 blind-spot 闭合与数学停机安全）**：L0 单元测试中，静态遮挡后遗留物与带声学突变片段均 100% 检出候选（音频三态绝不伪报）；跨机位 `unknown` 时钟传播系数 `alpha == 0.0`；SPRT 相关折减启用后，未完成 `CoverageCube` 物理覆盖绝不早停否定；纠错 `withdrawn` 100% 触发信念细胞熵重置。
- **SC-009（四门架构全绿与回归零破坏）**：`scripts/dispatch_fingerprint.py --check`（零新增调度分支）、`scripts/check_session_architecture.py --check --tree WORKTREE`（`count_growth=0`，受指纹符号 `_make_tools`/`_system_prompt` 显式评审入 `043` 基线）、`scripts/check_i18n.py --check`（`missing=0`）、`bash scripts/check-secrets.sh`（0 命中）全部通过；全量 unit + contract 测试零新增回归。

---

## Assumptions

- 本规格假设仓库已包含 `058 P0-A..F` 的离线代码修改及 `056` 的三源 PTS `TimeBase` 与 PostgreSQL 双方言迁移支持作为前序地基。
- 默认多模态 LLM 网关维持 ≤7MB / 每次标准精看 ≤45 帧 / `zoom` ≤24 帧、且不设整轮累计输入 Token 上限（`054 FR-008`）。
- 单机本地开发运行默认采用 SQLite + 本地磁盘/可选 FAISS/sqlite-vec，华为云多副本部署采用 RDS PostgreSQL + OBS + `RESUME_LEADER`；两种形态均使用同一套契约接口与环境变量开关。
- 所有尚未在独立盲标人类真值（GT）集上测得准确率/召回率的指标，在 `validation.md` 与能力目录中统一标注 `provisional`，绝不虚标产品精度。

---

## Feature Flags（灰度与一键回滚开关清单）

| 环境变量 | 允许取值 | 默认值 | 用途与回滚保障 |
|---|---|---|---|
| `PANOPTES_ENABLE_REVERSE_INSPECT` | `0 \| 1` | `1` | 控制 `order="reverse"` 倒放视图及水印；置 `0` 时显式拒绝倒放降级回正序 |
| `PANOPTES_DARKROOM_MODE` | `off \| physical \| neural` | `physical` | `off` 退回原 `cv2.INTER_CUBIC`；`physical` 仅开物理暗房；`neural` 未过 GT 门禁止默认开启 |
| `PANOPTES_CATALOG_AUTO_BUILD` | `0 \| 1` | `0`（渐进放量可设 `1`） | 控制上传后是否自动发起带分布式锁的异步 L0/L1/L2 冷建档 |
| `PANOPTES_ANN_BACKEND` | `linear \| faiss \| pgvector` | 按 DB 方言自动降级（SQLite=`faiss\|linear`，PG=`pgvector\|linear`） | 控制 ANN 检索后端；任意异常诚实降级并去 20K 静默截断 |
| `PANOPTES_EIG_HINTS` | `0 \| 1` | `1` | 控制是否向 `TaskPlanningRail` 注入只读 `[DynamicPlanningHints]` EIG/拟阵建议 |
| `PANOPTES_ENABLE_LOCAL_SOT_FALLBACK` | `0 \| 1` | `1` | 控制 `zoom` 无 `target_handle` 且给出 `roi+anchor_t` 时是否起本地零 Token 单目标跟踪器兜底 |
