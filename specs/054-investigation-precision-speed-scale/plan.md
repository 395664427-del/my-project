# Implementation Plan: 勘查精准度、提速、零空转与 30 分钟+ 长视频可扩展性修复（`054-investigation-precision-speed-scale`）

**Branch**: `054-investigation-precision-speed-scale` | **Date**: 2026-11-22 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/054-investigation-precision-speed-scale/spec.md`

---

## Summary

本计划面向**负责编码与测试的 AI 模型或工程师**，提供零歧义的模块级改造方案与架构护栏，围绕“**精准第一、尽量快、消灭空转、Token 不设硬上限**”解决 `var/platform.db` 实测暴露的 8 组根因（`D1–D8`）：
1. **零空转 + 无失忆工作记忆（US1）**：`ToolPolicy` 预算耗尽联动 Rail 立即收尾止循环；`_fold_tool_message_text` 解析真实区间并剥离套话保留核心事实；解除普通 `inspected` 观察对 `[NEG]` 的假阴性污染；同步 `WorkingSet.compression` 并去重折叠事件。
2. **`WorkingSet` 瘦身 + 小目标高清感知（US2）**：消除 `CoverageCube` 帧时间戳 3 倍冗余写入（压降 90%+ DB 体积与 52–93s Phase-B CPU 锁）；修复 >45s `dense_frames`/`zoom` 静默丢 `detail="high"`；修复 `_resolve_roi` 对默认 `[0..1]` 归一化坐标的高频拒签并透出精确错误码。
3. **KV Cache 前缀恒定 + `ToolMessage` 去重 + 账本闭环（US3）**：冻结 `messages[0]` 静态前缀并将动态工作记忆/规划提示移至尾部；按视频调查上下文裁剪 43 工具至核心子集；移除每条 `_tool_response` 中重复内嵌的 `dossier_view`；修复重入上下文倒灌、跨轮 `consumed/used` 键名错位与 `unknown_balance` 误杀重入；严守 `max_input_tokens=0` / `limit=None`。
4. **并发化四层裁判 + 防帧饥饿 + 诚实局限保护（US4）**：`review_turn_evidence_graph` 有界线程池并发复核并保持确定性合并顺序；命题按时间锚点与分辨率阶梯精选 Top-K 观测避免 `24 // 19` 帧饥饿；将“看不清/模糊无法确认”从强否定命题中解耦；`verifier_judge` 真实用量接入统一 `BudgetLedger`。
5. **30–60 分钟+ 长视频可扩展发现与高速解码（US5）**：新增 `long_30m`（`≥1800s`）时长分桶并统一双处墙钟口径；L0 `_cluster_l0_candidates` 分时段局部阈值 + 每段保底候选；`_build_contact_sheets` 顺序解码提速；清理长短片提示词矛盾与 `coarse_filtered_ok` 假满足；在单一循环内以只读工具接入分片并发粗筛地图。

---

## Technical Context

**Language/Version**: Python 3.11+（`src/panoptes/`），兼容本地 `.venv/bin/python`  
**Primary Dependencies**: OpenJiuwen `ReActAgent` / `ContextEngine` / `BaseRail`、Pydantic v2、OpenCV (`cv2`)、Pillow、FFmpeg/ffprobe、SQLite3  
**Storage**: 复用 SQLite `var/platform.db`（`V30/V31` 既有表结构），**零新增 DB DDL 迁移**  
**Testing**: `pytest`（`tests/unit/`、`tests/contract/`）、`scripts/dispatch_fingerprint.py`、`scripts/check_i18n.py`、`scripts/check_session_architecture.py`、`ruff`（若环境安装）  
**Target Platform**: macOS / Linux 服务端与本地工作站（单进程 FastAPI + 后台异步调查任务）  
**Project Type**: 既有单仓库服务与 Agent 运行时增量修复  
**Performance Goals**:
- 预算触顶后空转轮次 `0`；
- 50 次工具调用 `WorkingSet` 单版本 `< 300 KB`，累计序列化写库 `< 3s`；
- 6 条命题并发裁判墙钟降幅 `>= 60%`；
- 单轮 ReAct 前缀 `messages[0]` SHA-256 跨迭代 100% 恒等；
- 15–30 分钟接触表解码由分钟级降至秒级。

**Constraints**:
- **严禁为 token 设置阻断上限**：`HarnessBudget.max_input_tokens == 0`、`max_output_tokens == 0`、`BudgetLedger.limits["input_tokens"]["limit"] is None`、`["output_tokens"]["limit"] is None`；
- **严禁触碰冻结分发路径**：`src/panoptes/agent/core.py:handle_turn` 与 `src/panoptes/agent/loop/dispatch.py` 必须零改动；
- **单次网关图像载荷红线**：`<= 7 MB`（宪法 Additional Constraints）；
- **不得读取/输出密钥与 `.env`**：运行验证严禁打印 `var/*.key`、`api_key*` 或使用 `git add -A`。

**Scale/Scope**: 覆盖 15s 短片至 30–60 分钟+ 长视频；支持任意开放/灵活用户提问；修改集中在 `src/panoptes/agent/` 与 `src/panoptes/llm/client.py`，配套新增确定性单测 `tests/unit/*_054.py`。

---

## Constitution Check

*GATE: Must pass before implementation begins. Re-check after implementation.*

| 原则 | 合规判定 | 具体保障措施 |
|---|---|---|
| **I. 证据链优先** | ✅ 通过 | `CoverageCube` 瘦身保留每帧时间点、帧索引与 `ArtifactRef` 摘要，不丢失可追溯性；精选 Top-K 观测让裁判真正看到高密帧；`detail="high"` + `zoom` 容错提升帧证据清晰度 |
| **II. 免费信号先行** | ✅ 通过 | US5 强化 L0 `motion_map` 分时段局部发现与顺序解码，消除全局 Top-8 漏检；L0 仍 100% 覆盖视频时长且只产候选不做定性 |
| **III. 分层模型** | ✅ 通过 | 不新增语义专用模型或改变测量/语义边界；`detail="high"` 与并发复核仍走既有通用 VLM 语义层 |
| **IV. 双语完备** | ✅ 通过 | 所有新增错误提示、压缩声明、工具描述、状态文案均成对提供 `zh`/`en`；合并前强制跑 `scripts/check_i18n.py`（`missing=0`） |
| **V. 诚实降级** | ✅ 通过 | 诚实模糊/看不清局限句保护**不放宽**单模型 `independent_endorsement=False` / `partial` 披露红线；`unknown_balance` 解除误杀仍保持未知维度为 `None`（绝不伪造 0）；`zoom` 越界/极小/≥92% 全幅继续 fail-closed |
| **VI. 对照组与回归纪律** | ✅ 通过 | 每项修复先写失败单测（TDD）；涉及提示词/采样/裁判参数改动必须跑完整离线回归并按 `quickstart.md` 记录真实网关前后对照表（无 GT 时标 `provisional`） |
| **VII. 场景包边界** | ✅ 通过 | 全部改动保持领域中立，不把“篮球/外卖/地铁/内镜”领域逻辑硬编码进核心运行时；并清理 `_system_prompt` 中残留的硬编码 `82.5s` 短片规则冲突 |
| **VIII. 凭证与密钥纪律** | ✅ 通过 | 零接触凭证读取逻辑，日志/轨迹/单测严禁出现真实密钥 |
| **IX. 不以内部阶段拒绝任务** | ✅ 通过 | 工具按上下文裁剪仅去除与当前视频请求无关的噪音工具；用户问题提及检索/联网/任务管理时自动放行对应能力，绝不拒绝用户意图 |
| **X. 决策权归属** | ✅ 通过 | **唯一执行循环不变**；`handle_turn` 与 `loop/dispatch.py` 零改动；US5 分片并发粗筛以标准只读工具接入 `TOOL_SPECS` + `SessionRuntimeAdapter`，由模型自主调度，零新增第二执行器 |
| **XI. 记忆与时间线是一等产物** | ✅ 通过 | 彻底落实“禁止把重复快照/全量 `dossier_view` 塞进 `ToolMessage`”；折叠保留真实时间窗与核心事实；压缩同步写 `WorkingSet.compression` 声明；修复 `[NEG]` 假阴性语义污染 |
| **XII. 轨迹单一事实源** | ✅ 通过 | `verifier_judge` 真实消耗经 041 synthetic invocation-finished 进入统一 `BudgetLedger`，消除“账外裁判”；去重同版本重复 `context_budget_folded` 事件 |

---

## Architecture & Fingerprint Guardrails（给实现模型的关键红线）

实施前**必须先核对**两套仓库指纹门禁，避免无意触碰导致门禁失败：

### 1. 绝对禁止修改的冻结符号（`033 dispatch-baseline.json`，`combined = dbc4c5f95a060fe5`）
- `src/panoptes/agent/core.py`: `handle_turn`, `_LOOK_QUESTION_RE`, `_explicit_seconds`, `_open_exploration`, `_scene_domain`, `_should_react_observe`
- `src/panoptes/agent/loop/dispatch.py`: 所有符号
- `src/panoptes/agent/intent_rules.py`: 所有受控规则符号

> **规则**：本 spec 的所有 `core.py` 改动仅限**非受指纹辅助函数**（如 `_session_contract`、`_infer_session_claim_types`、`_SINGLE_MODEL_INDEPENDENCE_EXEMPT_CLAIM_TYPES`）。

### 2. `043 architecture-baseline.json` 受指纹保护符号（可改但必须最小化且显式评审）
当前基线追踪以下符号的 AST 指纹：
- `src/panoptes/agent/agent_runtime.py`: `PanoptesAgentRuntime.run`, `_evidence_plan_hint`, `_make_tools`, `_note_tool_coverage`, `_plan_block`, `_system_prompt`, `answer_with_fallback`
- `src/panoptes/agent/harness/runtime.py`: `HarnessRuntime._build_agent`, `HarnessRuntime.run`
- `src/panoptes/agent/harness/budget.py`: `HarnessBudget.before_tool`, `HarnessBudget.begin_iteration`, `HarnessBudget.observe_model`, `HarnessBudget.snapshot`
- `src/panoptes/agent/loop/runtime.py`: `EvidenceBudget`, `for_video`, `memory_state`, `note_coverage`, `should_use_agent_loop`

> **实现策略**：
> - **零指纹漂移优先**：`policy.py`、`visual_working_memory.py`、`rails/*.py`、`eyes.py`、`effort.py`、`llm/client.py`、`session/runtime.py`、`session/graph_builder.py`、`session/budget.py`、`session/stop.py`、`session/state.py`、`loop/verifier_judge.py` 均**不在** `symbol_fingerprints` 中，可直接修改；
> - 如需在 `agent_runtime.py`（如 `_make_tools` 裁剪工具、`_system_prompt` 清理长片规则冲突）或 `harness/runtime.py`（如 `_build_agent` 绑定静态前缀/动态尾部）做必要改动，应优先将复杂逻辑下沉到**新的独立模块级辅助函数**，仅做最小入口接线，并在全部测试全绿后按 `043` 流程更新 `specs/043-unified-investigation-session/contracts/architecture-baseline.json` 的 `symbol_fingerprints`、`combined_fingerprint` 与 `reviewed_fingerprint_changes` 评审条目，再验证 `scripts/check_session_architecture.py --check --tree WORKTREE` 返回 `ok=True, count_growth=0`。

---

## Project Structure

### Documentation (this feature)

```text
specs/054-investigation-precision-speed-scale/
├── spec.md                     # 需求规格（D1–D8 实证、US1–US5、FR-001–FR-022、SC-001–SC-010）
├── plan.md                     # 本文件（架构护栏 + 逐文件详细设计）
├── tasks.md                    # 依赖有序、TDD 驱动的可执行任务清单（T001–T035）
├── quickstart.md               # 离线单测 + 门禁 + 真实网关对照验证手册
├── checklists/
│   └── requirements.md         # 规格质量检查清单
└── validation.md               # （由实现/测试模型在完成后产出）
```

### Source Code & Test Targets

```text
src/panoptes/
├── llm/
│   └── client.py                             # US2: dense_frames/zoom 显式 detail="high" 支持
└── agent/
    ├── effort.py                             # US5: long_30m (>=1800s) 分桶、并行度与预算表
    ├── eyes.py                               # US2/US5: _resolve_roi 归一化推断、分时段 L0、顺序抽帧接触表
    ├── agent_runtime.py                      # US2/US3/US5: detail="high" 分片策略、工具集裁剪、长片提示词去冲突、分片粗筛工具注册
    ├── core.py                               # US3/US4: _session_contract 读 "used"、墙钟一致、诚实局限命题豁免
    ├── harness/
    │   ├── budget.py                         # US1/US3: 保持 max_input_tokens=0，暴露硬耗尽收尾状态
    │   ├── policy.py                         # US1: BudgetExceeded 触发收尾标志与即时停工具信号
    │   ├── runtime.py                        # US1/US3: 静态前缀与动态尾部隔离、耗尽时剥离非控制工具
    │   ├── specs.py                          # US5: 声明只读分片并发粗筛工具规格（若新增）
    │   ├── visual_working_memory.py          # US1/US3: 无失忆折叠、真窗口解析、修 [NEG] 错标、同步 WorkingSet.compression、去重折叠事件
    │   └── rails/
    │       ├── planning_rail.py              # US1/US3: 尾部动态规划提示（不动 messages[0]）+ 耗尽停止发工具提示
    │       └── completion_rail.py            # US1: 检测 _tool_budget_exhausted 即时放行或 force_finish 收尾
    ├── loop/
    │   └── verifier_judge.py                 # US4: 兼容分窗高配额采样与真实成本回传
    └── session/
        ├── runtime.py                        # US1/US2/US3/US4/US5: _tool_response 去 dossier_view、reentry 轻量注入、裁判入账、长片完成门校准
        ├── graph_builder.py                  # US4: 有界并发裁判、Top-K 观测绑定防帧饥饿、诚实局限句识别
        ├── state.py / coverage helpers       # US2: CoverageCube 紧凑 timestamps 序列化与旧快照兼容
        └── stop.py                           # US3: 受限维度已知时不因无限额维度 None 毒化锁死重入

tests/unit/
├── test_spin_loop_and_vwm_054.py             # US1: D1 空转终止 + D2 折叠保真/win 解析 + D3 [NEG]/compression
├── test_workingset_and_vision_054.py         # US2: D4 3倍冗余瘦身/旧快照兼容 + D5 detail="high"/zoom ROI 容错
├── test_kv_cache_and_budget_054.py           # US3: D6 前缀哈希恒等/工具裁剪/ToolMessage 去 dossier_view/used 继承/unknown_balance
├── test_parallel_verifier_054.py             # US4: D7 并发裁判/Top-K 防帧饥饿/诚实模糊句免重入/裁判入 BudgetLedger
└── test_long_video_scale_054.py              # US5: D8 long_30m 分桶/分时段 L0/顺序接触表/长片完成门与分片粗筛工具
```

---

## Detailed File-by-File Design

### Phase A (US1): 零空转死循环与无失忆工作记忆

1. **消除 `BudgetExceeded` 后的 29×–58× 空转死循环（D1）**
   - `src/panoptes/agent/harness/policy.py`:
     - `ToolPolicy.wrap._precheck` 捕获 `BudgetExceeded` 时除置位 `policy.budget._tool_budget_exhausted = True` 外，记录 `policy.budget._budget_exhausted_at_iter = policy.budget.iterations`。
   - `src/panoptes/agent/harness/rails/planning_rail.py` & `completion_rail.py`:
     - 在 `BEFORE_MODEL_CALL` 钩子检查 `budget._tool_budget_exhausted`（或 `not budget.can_afford(1)`）：
       - 第一次检测到耗尽时，在尾部注入一次性明确中文/英文收尾指令，并通过 `ctx.inputs.tools` 仅保留 `_BUDGET_EXEMPT_CONTROL_TOOLS`（或置空 `[]`），强迫模型本轮直接输出文本总结而不是再发 4 个必被拒的工具调用；
       - 若模型在耗尽后仍未产出有效文本或再次尝试调用工具（连续耗尽计数 `>= 1`），调用 `ctx.force_finish({"output": ..., "result_type": "budget_exhausted"})` 立即跳出 `ReActAgent._inner_invoke`，把收尾交给 `SessionRuntimeAdapter._synthesize_partial_wrapup` 基于原始已采观测综合。
   - **验收不变量**：预算触顶后最多允许 1 次“无工具总结生成”调用，严禁出现连续 2 次 `budget_exceeded` 拒签。

2. **无失忆折叠与真实窗口解析（D2）**
   - `src/panoptes/agent/harness/visual_working_memory.py`:
     - 修复 `_fold_tool_message_text`（L821 附近）：
       - 窗口提取逻辑依次尝试：`data["result"]["window"]`（支持 `[t0, t1]` 2-元素列表与 `{"t_start","t_end"}` 字典）、`data["result"]["actual_window"]`、`data["observations"][0]["window"]`、`data["coverage_delta"][0]["window"]`，格式化为 `f"{t0:.1f}-{t1:.1f}s"`，只在所有来源均缺失时退回 `na`；
       - 观测文本抽取后，新增 `_extract_salient_observation_snippet(text: str, max_chars: int = 360) -> str`：跳过开头纯机位/时钟模板句（如匹配 `^[①1][.、\s]*(?:视角与时钟|镜头|场景概述|Camera/Clock)` 且不含实体动作/异常词的整段首行），优先保留包含具体时间点（`t=...s` / `\d+:\d+`）、实体特征与动作结论的句子，按完整句界截取至 `<= 360` 字符；
     - 在 `effort.py` 调高 `keep_recent_tool_messages`（`medium: 6`、`high: 8`、`max: 10`），让常规短中视频的主要窗口在收尾前不被提前折叠。

3. **根除 `[NEG]` 假阴性误标与同步 `WorkingSet.compression`（D3）**
   - `src/panoptes/agent/harness/visual_working_memory.py`:
     - 修改 `sync_working_set`（L396–L410）：删除把 `record["partition"] == "inspected"` 无条件转 `NegativeMemorySpan(negative_ready=True)` 的逻辑；改为**仅从 `cube.get("negative_assessments")`（或记录显式含 `control.status == "verified_negative"` / `negative_checked is True`）生成 `NegativeMemorySpan`**；
     - 在 `apply_to_context_window` 中，当 `folded_messages > 0` 时：① 记录本轮实际折叠的 `observation_id` 集合与丢弃条数，通过回调/状态写回 `WorkingSet.compression`（`applied=True`、中英双语 `declaration`、`dropped_counts`、`recovery_refs`）；② 用 `(working_set_revision, frozenset(folded_obs_ids))` 做事件去重，相同状态不重复发 `context_budget_folded` 轨迹事件。

---

### Phase B (US2): `WorkingSet` 瘦身与小目标高清视觉

1. **消除 `coverage_cube` 帧时间戳 3 倍冗余（D4）**
   - 审查 `src/panoptes/agent/loop/runtime.py` / `src/panoptes/agent/session/state.py` / `src/panoptes/agent/session/runtime.py` 中 `coverage_cube` 构建与 `WorkingSet` 持久化路径：
     - `source_observations[cov_id]` 序列化前剔除与 `records[]` 完全重复的 `timestamps` 和 `payload.fields.timestamps`（保留 `observation_id`、`window`、`tool`、`observation` 正文、`summary`、`roi`、`artifact_refs` 摘要与 `frame_count`）；
     - `records[].timestamps` 中每帧冗余的固定 `estimation_reason: {"code": "legacy_unverified", "text": {"zh": ..., "en": ...}}`（每帧 ~220 字节 × 36 帧 × 50 窗）收口为紧凑结构（或在记录层保留 `clock_source`/`estimated`/`estimation_reason_code` 枚举，单帧仅存 `{t, frame_no, artifact_id, sha256_prefix_or_ref, normalized_t_s, boundary_eligible}`，还原读取函数兼容旧完整字典和新紧凑字典）。
     - **目标体积**：50 条观测（约 1600 帧）的 `WorkingSet.state_json` `< 250 KB`（原 `4.1–6.76 MB`），保持 `043` schema/单测与历史快照读取 100% 兼容。

2. **保障 >45s `dense_frames`/`zoom` 高清 `detail="high"`（D5a）**
   - `src/panoptes/llm/client.py`（L80）与 `src/panoptes/agent/agent_runtime.py`（`inspect_video_window`）：
     - 当 `tool == "zoom"` 时，显式传 `detail="high"`；
     - 当 `tool == "dense_frames"` 且实际抽帧数 `> 12`（例如 `16–36` 帧）时，改为：① 若总载荷允许且网关接受，按 `<= 12` 帧自动切成 2–3 个相邻子批次（共享同一 `question` 并附带明确子窗起止秒）并发调用 `call_vision(..., detail="high")`，再按时间顺序拼接子批次观察正文；或② 提供配置化高清批次上限 `HIGH_DETAIL_BATCH_FRAMES = 12` 并在单批 `<= 7 MB` 红线下保证每张精看帧均以 `detail="high"` 推理，彻底消除 `> 12` 帧静默降清。

3. **`zoom` 归一化 ROI 自动推断与透传精确错误（D5b）**
   - `src/panoptes/agent/eyes.py`（[`_resolve_roi`](../../src/panoptes/agent/eyes.py#L482-L576)）：
     - 在调用链中显式区分“用户/模型显式传入了 `coordinate_space`”与“省略 `coordinate_space`（默认空值）”；
     - 当 `explicit_space` 为空，且 `width >= 32`、`height >= 32`、`min(values) >= 0.0`、`max(values) <= 1.0` 时，自动按 `normalized`（默认 `xywh`，若收到 `bbox` 列表且 `x2 > x1` & `y2 > y1` 按 `xyxy`）换算像素坐标，并标记 `inferred=True` 写入返回 `roi` 元数据；
     - 显式传入 `pixel` 却给 `[0..1]`、越界、`<8px`、`>=92%` 全画幅时继续抛 `RoiError`，并确保 `SessionRuntimeAdapter._tool_response` 把 `reason_code` / `reason_zh` / `reason_en` 顶层透出，不再被 `tool_unavailable` 淹没。

---

### Phase C (US3): 前缀 KV Cache 稳定化、`ToolMessage` 去重与账本精准继承

1. **静态系统前缀 + 动态尾部块（D6a）**
   - `src/panoptes/agent/harness/rails/planning_rail.py`、`visual_working_memory.py`、`harness/runtime.py`:
     - `messages[0]` 仅含静态系统指令、取证原则与静态匹配技能卡，在单轮 ReAct 启动后不再修改；
     - `TaskPlanningRail` 的实时覆盖缺口提示与 `VisualWorkingMemoryProcessor` 的动态工作记忆（`[PIN]` / 折叠索引 / 最新精简案卷状态）统一在 `on_get_context_window` 中拼装为**位于最新历史消息之后的尾部 `UserMessage`/附注块**（或末尾独立状态消息），绝不改写 `messages[0]`；
     - 确认每轮前后 `hash(messages[0].content)` 与 `hash(serialized_tools)` 100% 恒等。

2. **按上下文裁剪工具集（D6b）**
   - 在 `src/panoptes/agent/agent_runtime.py` 新增辅助函数 `_select_active_tool_names(scope, all_tools)`：
     - 当存在 `video_ids`（视频勘查回合）时，默认白名单聚焦核心工具集（~12–16 个）：`inspect_video_window`、`detect_window`、`count_instances`、`measure_gap_window`、`refer_window`、`reid_compare`、`interact_attribute`、`segment_mask`、`read_frame_text`、`probe_scene`、`recall_observation`、`update_question_graph`、`update_hypotheses`、`propose_claim`、`propose_stop`、`calculate`、`get_current_time`（以及 US5 新增的分片粗筛工具；若多视频再加 `investigate_source`）；
     - 若上下文含 `task_id` 再加入 `get_task_status` / `get_task_events` / `get_task_report` / `inspect_evidence_frame`；若用户提问明确涉及全库检索/联网搜索/导出管线，动态放行对应子集（遵守宪法 IX，不拒绝用户需求）。

3. **去重 `ToolMessage` 与轻量重入（D6c）**
   - `src/panoptes/agent/session/runtime.py`（[`_tool_response`](../../src/panoptes/agent/session/runtime.py#L2138-L2160)）：
     - 移除成功返回中的 `"dossier_view": self._dossier_view()`；精简 `"confirmation"`（仅在 `required=True` 时包含）、移除与 `result` 重复的字段；
     - `build_dossier_view` 自身也去除相同文本的 `text_zh`/`text_en` 重复（按当前会话 `lang` 只保留单语或截断摘要），仅由尾部动态记忆区每轮注入 1 次；
     - `reentry > 0` 启动新上下文时，只向 `VisualWorkingMemoryProcessor` 写入紧凑覆盖索引表（`[t0–t1s | tool | obs_id | 核心摘要]`）+ 复核退回原因，不再全量倾倒原始长文本。

4. **跨轮预算继承与 `unknown_balance` 纠偏（D6d）**
   - `src/panoptes/agent/core.py`（[`_session_contract`](../../src/panoptes/agent/core.py#L1895-L1898)）：
     - 改读 `mc_info.get("used") if mc_info.get("used") is not None else mc_info.get("consumed")`（`wall_s` 同理）；
     - 显式断言 `BudgetUsage(model_calls=..., wall_s=...)` 不设 `input_tokens`/`output_tokens` 上限。
   - `src/panoptes/agent/session/stop.py`（[`StopPolicy`](../../src/panoptes/agent/session/stop.py#L921-L928)）：
     - `unknown_balance` 判定仅针对**配置了有限 `limit` 的维度**（即 `limit is not None and remaining is None`）；对于 `limit is None` 的无限额维度（如 `input_tokens`、`output_tokens`），单次网关缺返回 `None` 仍如实记录在账本中，但不翻红 `unknown_balance` 锁死重入。

---

### Phase D (US4): 并发化四层裁判、防帧饥饿与成本闭环

1. **有界并发裁判（D7a）**
   - `src/panoptes/agent/session/graph_builder.py`（[`review_turn_evidence_graph`](../../src/panoptes/agent/session/graph_builder.py#L1139-L1231)）：
     - 当 `len(initial_heads) > 1` 且存在 `judge` 时，先准备每个 claim 独立的只读 `ReviewCandidate` 与 `claim_citations`，使用 `concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(initial_heads)))` 并发调用 `adjudicate_candidate(...)`（确保 `judge.usage` / `judge.image_counts` 写入加线程锁，且每个线程独立只读访问 `graph`/`coverage_cube`/`raw_payloads`）；
     - 并发全部完成后，按 `initial_heads` 原下标顺序串行归并 `citations_by_id`、`verifications` 与 `graph.add_claim(...)`，确保结果完全确定性、无竞态。

2. **Top-K 相关观测绑定防帧饥饿（D7b）**
   - `src/panoptes/agent/session/graph_builder.py`:
     - 修改命题→观测匹配逻辑：每条命题先按时间锚点重叠过滤，再按 `(时间重合度, 分辨率权重 L4/L3>L2>L1, 实体词命中数)` 降序排序，**只绑定 Top-4（或最多 Top-6）条最直接支撑该命题的观测**（不再把全片 15–19 条观测全部绑到单条汇总句上）；
     - 在 `verifier_judge._readable_content`（[`verifier_judge.py:160-174`](../../src/panoptes/agent/loop/verifier_judge.py#L160-L174)）中，优先向高密度观测（`zoom`/`dense_frames`）倾斜帧配额，避免稀疏 `scan` 抢占高密细看帧额度。

3. **区分诚实模糊局限与强否定命题（D7c）**
   - `src/panoptes/agent/session/graph_builder.py` & `src/panoptes/agent/core.py`:
     - 在命题类型推断中识别显式诚实局限表达（如“看不清的部分 / 画面模糊 / 距离过远 / 遮挡无法确认 / blurred / too distant to confirm”），标记为描述性局限声明（如 `scene_attribute` 或 `limitation` 语义，纳入 `_SINGLE_MODEL_INDEPENDENCE_EXEMPT_CLAIM_TYPES`），不再被错标成需要跨模型独立背书的强否定 `negative`；
     - 真正声称“全程未发生/没有任何人或车出现”的强否定结论继续保持 `negative`（保守要求独立复核）。

4. **裁判成本入统一 `BudgetLedger`（D7d）**
   - `src/panoptes/agent/session/runtime.py`（[`_adjudicate_evidence_graph`](../../src/panoptes/agent/session/runtime.py#L3687-L3704) & 新增辅助 `session/verifier_accounting.py` 或复用 `main_loop_accounting.py`）：
     - 在 `review_turn_evidence_graph` 结束后，把 `verifier_judge.cost_entries(judge)` 封装为 041 synthetic invocation-finished 事件（`capability_id="session.verifier_judge"`、`kind="direct_model"`），经 `ledger.consume_trace_event(finished)` 纳入 `BudgetLedger` 并更新 `_runtime_updates["budget_ledger"]`；
     - 为每笔复核账目构造真实 `ReviewCostAttribution` 传入 `build_review_cost_proof(ledger, attributions, trace_events=...)`（替代原先空元组 `()`）。

---

### Phase E (US5): 30–60 分钟+ 长视频发现不漏检与高速解码

1. **`long_30m` 分桶与墙钟统一（D8a）**
   - `src/panoptes/agent/effort.py`:
     - `duration_bucket_for` 扩展为 `<=60s -> "short"`、`<=600s -> "medium"`、`<1800s -> "long"`、`>=1800s -> "long_30m"`；
     - 为 `long_30m` 配置充裕调用次数、并发度（`high/max`: `max_parallel_windows=6`）、L0 采样上限（如 `high: 3600`、`max: 4800`）与统一墙钟上限（如 `medium: 600s`、`high: 900s`、`max: 1500s`）；
     - `_session_contract` 与 `AgentRuntime._prepare` 统一以 `effort_prof.max_wall_s` 为准，消除 `660s vs 1500s` 冲突。

2. **分时段局部 L0 候选发现（D8b）**
   - `src/panoptes/agent/eyes.py`（[`_cluster_l0_candidates`](../../src/panoptes/agent/eyes.py#L836-L930) & [`tool_motion_map`](../../src/panoptes/agent/eyes.py#L938-L1128)）：
     - 放开 `tool_motion_map` 硬编码 `2400` 点上限至 `prof.l0_max_points`（最高 `4800`）；
     - 当 `span > 300.0` 时，将时间轴按 `bucket_s = max(180.0, min(300.0, span / 6.0))` 切分为 `B` 个时段，在每个时段内独立计算局部中位数/MAD/P80 与聚类，每段保底选出 `>= 1` 个最高局部峰（若有活动），再与全局高分峰合并去重、按时间排序返回（`top_k` 对 `long_30m` 放宽至 `16–20` 个候选窗）。

3. **高速顺序接触表抽帧（D8c）**
   - `src/panoptes/agent/eyes.py`（[`_build_contact_sheets`](../../src/panoptes/agent/eyes.py#L318-L398)）：
     - 计算相邻采样帧步长 `frame_step`：当 `frame_step <= 45` 时走顺序 `cap.grab()` + `cap.retrieve()`，避免 H.264 频繁回退寻址；当 `frame_step > 45` 且视频分辨率 ≥1080p 或 `span >= 300s` 时，优先调用轻量 `ffmpeg` fast-seek (`-ss` 放 `-i` 前) 或分段并发抽帧，保留原 `cap.set` 作为纯 OpenCV 回退路径。

4. **长片门禁纠偏、提示词去冲突与分片并发粗筛工具（D8d）**
   - `src/panoptes/agent/agent_runtime.py`:
     - `_system_prompt` 中“全片切 5–6 个 12–16s 窗”的短片计数建议限定仅当 `0 < video_duration_s < 120.0` 时注入，彻底消除与 `[长视频条件门控调查策略]` 的冲突；
   - `src/panoptes/agent/session/runtime.py`:
     - 更新 `_long_clip_completion_gap` / `coarse_filtered_ok`：在 `duration_s >= 600s` 时，检查 `sampled` 的 `max_gap_s` 与已细看区间的时间分布（如覆盖分桶比例），不再让 1 条 `max_gap_s=25s` 粗扫 + 集中在单一 3 分钟块的 `60s` 细看误判为全片充分覆盖；
   - `src/panoptes/agent/harness/specs.py` & `agent_runtime.py`:
     - 新增只读工具 `scan_video_segments`（或扩展 `inspect_video_window` 并发分片模式）：接受 `segment_s`（默认 90–120s）、`question`、`max_concurrency`（默认 6），内部复用并发线程池对全片分块跑接触表/摘要，一次工具调用即可返回全片结构化分段事件地图（带时间戳、异常标记与建议精查窗），全链路走单一 `SessionRuntimeAdapter` + 041 Trace + `BudgetLedger`（严守宪法 X）。

---

## Complexity Tracking

| Potential Friction | Why Needed | Simpler Alternative Rejected Because |
|---|---|---|
| 在 `agent_runtime.py` / `harness/runtime.py` 触及 `043` 指纹保护符号 | 工具裁剪（FR-010）、提示词去冲突（FR-021）与静态前缀冻结（FR-009）需要极小入口接线 | 若绕开现有入口另起执行器将直接违反宪法 X；通过“核心逻辑放新辅助函数 + 入口最小调用 + 显式 `reviewed_fingerprint_changes` 评审登记”可在完全合规前提下达成零架构分裂 |
| `dense_frames` >12 帧按 `<=12` 帧分片并发调 `detail="high"` | 模型网关与 `llm/client.py:80` 在 `>12` 帧时静默降清导致远距小目标失真 | 若强行单请求发 36 张高清图会触碰宪法 `<=7 MB` 单次网关载荷红线并触发网关 400/降采样；分片并发既保高清又控载荷且不增加总墙钟 |
