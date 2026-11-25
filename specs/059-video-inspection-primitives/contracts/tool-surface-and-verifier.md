# Contract: 工具面收敛、独立裁判与门禁耦合契约（`059`）

**Spec**: FR-001–028 | **Schema**: [visual-primitives.schema.json](visual-primitives.schema.json) | **Data Model**: [data-model.md](../data-model.md)

---

## 1. 架构门禁红线（不可违反，CI 硬拦）

1. **禁止顺序型 SOP 提示词**（[check_session_architecture.py:619-627](../../../scripts/check_session_architecture.py#L619-L627)）：
   - `_system_prompt`（[agent_runtime.py:5864](../../../src/panoptes/agent/agent_runtime.py#L5864)）内的 `_system_prompt` 常量中，**禁止**同时提及 ≥3 个 `_TOOL_SEQUENCE_NAMES` 并出现 `"先 … 再 …"` / `"顺序是"` / `"first, then"` / `"order:"`。
   - 正确写法：**声明式工具边界卡**（描述每个工具的参数语义、代价特征、坐标契约、适用条件与证据分辨率等级），动态规划信号一律放在尾部动态 `UserMessage` 中由 `TaskPlanningRail` 只读投影。
2. **禁止新增独立规划器/写入器**：
   - 不允许新建 `*Planner`、`*Writer`、`*RunStore` 类或 `_evidence_plan_hint` / `heuristic_plan` 等函数；
   - EIG / 分区拟阵 / SPRT 相关校正只作为纯计算辅助函数，投影成 `TaskPlanningRail` 的只读 `[DynamicPlanningHints]` 文本块。
3. **AST 指纹显式评审**：
   - 修改 `agent_runtime._make_tools` / `agent_runtime._system_prompt` 时，必须在同一提交周期运行 `scripts/check_session_architecture.py --check --tree WORKTREE`、验证 `count_growth=0` 且 `scripts/dispatch_fingerprint.py --check` (`dbc4c5f95a060fe5`) 不变，再经显式评审登记进 `specs/043-unified-investigation-session/contracts/architecture-baseline.json`。

---

## 2. 单视频工具白名单上限与并发安全锁

- **工具总量门**：单视频调查会话 `_select_active_tool_names` 返回活跃工具名数量 **严格 ≤15**（常用基线 15：原有 13 项去掉低频/按需项或合并 `revisit_moment` -> `inspect_video_window(bookmark_id=...)`；仅新增 `mark_moment` + `measure_geometry_window`；`segment_context` 仅当 `duration >= 180s` 且已有 L2 骨架时动态激活）。
- **并发与串行铁律**（[session/runtime.py:84-89](../../../src/panoptes/agent/session/runtime.py#L84-L89)）：
  - `_PARALLEL_READ_TOOLS` 允许加入：`measure_geometry_window`、`inspect_video_window`（含 `bookmark_id` 只读回看，回看后更新书签状态集中在主线程 CAS 落盘）。
  - `_PARALLEL_READ_TOOLS` **严禁加入**：`mark_moment`、`segment_context(action="unmount")`，防止并发修改 `WorkingSet` 触发 CAS 冲突（一轮多工具调 `mark_moment` 时，顺序前置提交）。

---

## 3. 四层独立裁判（Verifier）与证据分辨力阶梯

### 3.1 `verify.py`（[session/verify.py:1674](../../../src/panoptes/agent/session/verify.py#L1674)）
1. **倒放观测（`order="reverse"`）**：主推理使用逆序带 `[REV]` 水印帧；但写入 `scope.review_payloads[obs_id]["frames"]` 的必须是**按时间戳规范升序排列的原始帧**（并附 `frame_order="reverse"` 元字段说明），确保独立裁判按时间正向核对事实，消除 `unsupported` 误杀。
2. **暗房观测（`enhance="physical" | "neural"`）**：主推理接收 `LEFT: RAW NATIVE | RIGHT: ENHANCED` 对比拼图；`scope.review_payloads[obs_id]` MUST 同时保存独立 `raw_frames`（主核验锚）与 `enhanced_frames`（参考辅助），裁判提示明确**所有文字/外观实质判断以 `raw_frames` 为首要真值基准**。

### 3.2 `classify_evidence_tier`（[effort.py:475-504](../../../src/panoptes/agent/effort.py#L475-L504)）
- 新增 `enhance: str = "none"` 参量；阶梯严格如下：
  `l4_measure` (`measure_gap_window`, `measure_geometry_window`) ≥ `l3_zoom` (`zoom` + `enhance="none"`) > `l3_physical_aid` (`zoom` + `enhance="physical"`) >= `l2_dense` (`dense_frames`) > `visual_aid` (`zoom` + `enhance="neural"`) > `l1_coarse` (`scan`, `motion_map`)。
- `supersedes_lower_density` **硬约束**：`evidence_role == "neural_visual_aid"`（即 `visual_aid`）**永不允许**覆写任何 `l2_dense` 或 `l3_zoom` 原生结论。

### 3.3 测量 / 生物特征隔离红线
- `measure_gap_window`、`measure_geometry_window`、`segment_mask`、`reid_compare` 入口校验若传入的 `ArtifactRef` 或 `evidence_role` 标为 `physical_visual_aid` / `neural_visual_aid`，一律拒绝消费（强制回到原始 `raw_artifact_ref` 重计算）。
- `src/panoptes/darkroom/` 注册器拒绝任何带 `face_restoration` / `biometric_id` 标记的权重/后端（宪法 III）。

---

## 4. `M-3` 重复观察门、缓存家族与存储治理

- `inspect_video_window(bookmark_id="bm_xxx")` 调用前由工具适配器自动构造：
  - `purpose = "verify"`（或 `"fill_gap"`），
  - 继承/升档工具与参数（确保粒度优于 `source_observation_id`），
  - 完成后写 `EvidenceEdge(kind="refines", src=source_observation_id, dst=new_obs_id)`。
- `media/frame_cache.py` 缓存键必含 `order`、`frame_step`、`adaptive_dedup`、`target_handle` / `box_hash`、`enhance`、`darkroom_version`，`darkroom` 产物进独立族 `"darkroom"`。
- `storage_objects` 仅收 `VisualBookmark`、`PinnedVisualCard`、`Claim` 关联关键帧，带 `(tenant_id, user_id, sha256)` 查重幂等与 `056` 每用户配额校验。

---

## 5. 可观测性、前端、双语与能力对等同步清单

| 维度 | 目标落点 | 契约要求 |
|---|---|---|
| 041 事件白名单 | [agent/run_events.py](../../../src/panoptes/agent/run_events.py) | `EVENT_TYPES` 与 `SAFE_PAYLOAD_KEYS` 增补：`bookmark_marked`, `bookmark_resolved`, `segment_mounted`, `segment_unmounted`, `darkroom_enhanced`, `belief_map_updated` |
| 双语词表 | [i18n/strings.py](../../../src/panoptes/i18n/strings.py) + `reasoning-workbench.js` | 中英成对新增工具文案、错误码（`metric_uncalibrated`, `sr_model_unavailable`, `reverse_span_exceeded`, `darkroom_timeout`）与 `[REV]`/`RAW\|ENHANCED` 徽章；过 `check_i18n.py --check` |
| 工作台 UI | [web/app/reasoning-workbench.js](../../../web/app/reasoning-workbench.js) | 关键帧区渲染 `[REV]` 倒放标注、`RAW vs ENHANCED (l_phys/l_neural)` 辅助标签（不与原帧混淆）与书签锚点跳转，保持零构建 JS |
| 目录与 MCP 对等 | [capabilities/catalog.py](../../../src/panoptes/capabilities/catalog.py) & [interfaces/parity.py](../../../src/panoptes/interfaces/parity.py) | 如实反映新工具、ANN 后端（`faiss`/`pgvector`/`linear`）与暗房 GT 门控状态；未激活权重一律报 `unknown` + `no_weights`/`not_evaluated` |
| 灰度特性开关 | `config.py` / env | 全部 6 个 `PANOPTES_*` 开关可在不改代码、不退化基线的前提下即时回滚关闭 |
