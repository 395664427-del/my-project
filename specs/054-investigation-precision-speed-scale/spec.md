# Feature Specification: 勘查精准度、提速、零空转与 30 分钟+ 长视频可扩展性修复（`054-investigation-precision-speed-scale`）

**Feature Branch**: `054-investigation-precision-speed-scale`  
**Created**: 2026-11-22  
**Status**: Draft — Ready for Implementation  
**Migration Slot**: 无新增（复用 `043 V30` / `041 V31`）  
**Upstream Contracts**: [Constitution v1.6.0](../../.specify/memory/constitution.md)、[043 unified-investigation-session](../043-unified-investigation-session/spec.md)、[049 adaptive-investigation-effort](../049-adaptive-investigation-effort/spec.md)、[051 investigation-delivery-reliability](../051-investigation-delivery-reliability/spec.md)、[052 investigation-tool-reliability](../052-investigation-tool-reliability/spec.md)、[053 investigation-runtime-ergonomics](../053-investigation-runtime-ergonomics/spec.md)、[specs/_registry/README.md](../_registry/README.md)  
**Input**: User requirement: “先保证精准效果，尽量快一点，token 不空转浪费就行，但是 token 不设置上限；支持任意灵活视频提问及 30 分钟以上长视频；按 GitHub Spec-Kit 规则输出具体修复方案指导其他模型修改与测试。”

---

## 0. 背景、现场实证与核心红线（2026-11-21 / 2026-11-22 `var/platform.db`）

### 0.1 核心目标与不可违反红线

1. **精准第一**：消除因上下文折叠失忆、画质静默降清、`zoom` 拒签、假阴性记忆错标、裁判帧饥饿与长视频局部漏检导致的漏看、幻觉和误判。
2. **提速与零空转**：把端到端耗时与算力集中到真实看图与精细核查上，彻底消灭预算耗尽后的 29×–58× 死循环、每轮击穿 KV Cache、3 倍冗余 SQLite 写入锁与串行裁判黑洞。
3. **Token 严禁设硬上限（NON-NEGOTIABLE）**：
   - `HarnessBudget.max_input_tokens` 与 `HarnessBudget.max_output_tokens` **必须保持 `0`（无上限）**；
   - `TaskContract.budget_limits` 与 `BudgetLedger.limits` 的 `input_tokens`、`output_tokens` **必须保持 `None`（无上限）**；
   - 任何优化只能通过**去空转、去冗余、保 KV Cache、并发化**降耗时与降浪费，**严禁**以 token 截断上限在调查中途强行中止高精度推理。
4. **架构与宪法门禁红线**：
   - 严守宪法 X（唯一执行循环）：**禁止**修改 `core.py:handle_turn` 与 `loop/dispatch.py`，`scripts/dispatch_fingerprint.py --check` 必须维持 `dbc4c5f95a060fe5` 零漂移；
   - 严守宪法 IV（双语完备）：所有新增/修改用户可见文案必须同批提供 `zh`/`en`，`scripts/check_i18n.py` 必须 `missing=0`；
   - 严守宪法 V/VI（诚实降级与回归纪律）：不得把无 GT 样本包装成准确率结论；不得伪造 0 成本或静默吞错。

### 0.2 实测缺陷台账（`var/platform.db` 逐项代码实证）

基于 2026-11-21 的 15/30 分钟长片实跑（`1799.9s` / `901.1s`）与 2026-11-22 的 21 条灵活提问实跑（篮球观众席前排手机、公路外卖骑手斜穿、地铁大件行李与赶车、ESD 医疗内镜、行车记录仪、走廊暴力），锁定 **8 组代码级根因**：

| 编号 | 现场实证数据（`var/platform.db`） | 代码根因锚点 | 危害 |
|---|---|---|---|
| **D1** | Nov 21–22 共 15 条运行发生连续 **13–58 次**无工具空转：`run_75c89bf0` 连续 58 次、`inv_4d89a686` 35 次（56m / 7.0M in）、`inv_d5df678b` 33 次（45m / 5.9M in）、`inv_f3b4a9c0` 29 次（140s / `folded_messages: 21→133` 每轮 `+4` / `tokens_before: 78K→145K`） | [`ToolPolicy.wrap._precheck`](../../src/panoptes/agent/harness/policy.py#L146-L176) 捕获 `BudgetExceeded` 后只返回 JSON 错误文本而不终止 `ReActAgent._inner_invoke` 循环，模型继续按批次发 4 个工具调用被拒签直至撞满 `max_iterations` | 严重空转耗时（2–15 分钟）并白烧百万级 input tokens，最后被迫走兜底综合 |
| **D2** | 今日 8/21 次触发或尝试重入中，**5/8 是主循环忘掉自己 VLM 刚写下的事实**（`inv_58fe1b18` 漏黄衣外卖骑手、`inv_2f00f784` 误称撞上本车、`inv_eca450d5` 误称全员步行、`inv_6a9c6270` 称无法确认红/粉衣、`inv_3ee0b1d8` 漏跑动）；实证 `obs_cc56f666`（462 字）里“外卖”在第 122 字，`preserved_in_fold=False` 且 `win=na`；`recall_observation` 调用 `0/21` | [`_fold_tool_message_text`](../../src/panoptes/agent/harness/visual_working_memory.py#L821-L824) 硬截前 **90 字**（被 VLM 固定开头套话“① 视角与时钟…”吃光），且不能解析列表形 `window: [t0, t1]`；`keep_recent_tool_messages=5` 过早折叠 | 直接制造“VLM 看对 → 主循环失忆幻觉 → 裁判打回 → 重入加倍耗时”恶性闭环 |
| **D3** | 全库 `negative_findings` 表为 **0 行**，但今日 `inv_2f00f784` 注入 `pinned_negative_count=14`、`inv_eca450d5` 注入 `12`；Rail 发 `74` 次折叠事件（`inv_f3b4a9c0` 同版本 `25→26` 连发 29 次），但库内 `WorkingSet.compression.applied` 为 **`0/21`** | [`VisualWorkingMemoryProcessor.sync_working_set`](../../src/panoptes/agent/harness/visual_working_memory.py#L396-L410) 将所有 `partition=="inspected"`（由 [`_TOOL_LANES`](../../src/panoptes/agent/loop/runtime.py#L229-L243) 赋予 `dense_frames`/`zoom`/`read_frame_text`）无条件转成 `NegativeMemorySpan(negative_ready=True)`；折叠未写回 `WorkingSet.compression`（违宪 XI） | 常规细看被污染成假阴性记忆；持久化压缩声明失真 |
| **D4** | 15–30 分钟单次运行向 `investigation_working_sets` 写入 **`122–170 MB`**（单版本 `4.1–6.76 MB`），Phase-B 串行锁白烧 **`51.8s–93.0s`**（`inv_f37e3a0d` 93s、`inv_b103d557` 84.8s、`inv_88a12643` 82.8s）；即使 31s 短片也写 `25.8 MB` | `coverage_cube` 把同一份 `~29.8 KB`/窗的逐帧 `timestamps`（含冗长 `estimation_reason` 双语字典）**原样复制存了 3 份**：`records[].timestamps` + `source_observations[].timestamps` + `source_observations[].payload.fields.timestamps`，每步全量 `deepcopy` + Pydantic 校验 + SQLite INSERT | 30 分钟视频单靠 JSON 序列化就白白拖慢 1–2 分钟并极速撑爆 SQLite |
| **D5** | ① >45s 视频 `dense_frames`/`scan` 100% 静默降清；② 今日 `93` 次 `zoom` 失败 **`32` 次（34.4%）**，其中 **`23` 次**为 `roi_coordinate_space_mismatch`（模型传 `[0..1]` `{x,y,w,h}` 未传 `coordinate_space`），甚至连续 4 次同类失败 | ① [`LLMClient`](../../src/panoptes/llm/client.py#L80) 仅在 `len(b64_frames) <= 12` 时传 `detail="high"`，但 [`AgentRuntime._prepare`](../../src/panoptes/agent/agent_runtime.py#L5082-L5092) 对 >45s 要求传 `16–36` 帧；② [`_resolve_roi`](../../src/panoptes/agent/eyes.py#L518-L533) 对默认 `pixel` 空间下 `[0..1]` 坐标直接抛错且外层包成笼统 `tool_unavailable` | 小目标（手机/外卖箱/门牌/远距行李/内镜细节）既在高密细看被降清，又在局部放大高频撞墙 |
| **D6** | `31s` 短片主循环烧 `658K` input tokens，`30m` 烧 `1.86M–5.73M`（占总输入 **82%–91%**）；单条 `dossier_view` 达 `3,816` 字符且重复相同双份提问；`inv_6a9c6270` 因单次缺 usage 在 `19/108` 调用被锁死重入 | ① `prompt_builder` + 动态 `[VisualWorkingMemory]` 每步改 `system_messages` 击穿 KV Cache；② [`ROLE_TOOLS["assistant"]`](../../src/panoptes/agent/harness/specs.py#L854-L899) 无条件挂 **43 工具（19,656 字）**；③ [`_tool_response`](../../src/panoptes/agent/session/runtime.py#L2159) 每步重复内嵌 `dossier_view`；④ [`_session_contract`](../../src/panoptes/agent/core.py#L1895-L1898) 错读 `"consumed"`（实际 `"used"`）；⑤ [`StopPolicy`](../../src/panoptes/agent/session/stop.py#L921-L928) `not unknown_balance` 一票误杀重入 | 主循环上下文 $O(N^2)$ 滚雪球、缓存命中率为零、多轮预算继承归零 |
| **D7** | 结案裁判耗时黑洞：`inv_58fe1b18` **`142.1s`**（占全长 **43.1%**）、`inv_2f00f784` `61.7s`、`inv_eca450d5` `51.4s`、`inv_f3b4a9c0` `61.7s`，且费用**零入账**；`126` 条 `_r2` 命题有 **`67/126` 挂 ≥6 观测、`34/126` 挂 ≥10 观测（最高 19 条）**；`inv_61dd6a5f` 诚实说“画面模糊无法确认”反遭 `not_independent` 罚重入 | ① [`review_turn_evidence_graph`](../../src/panoptes/agent/session/graph_builder.py#L1139-L1178) 严格串行调多模态裁判；② [`verifier_judge._readable_content`](../../src/panoptes/agent/loop/verifier_judge.py#L160-L174) 把 `MAX_REVIEW_FRAMES=24` 均分到最多 19 组（每窗仅 1 帧）；③ 诚实模糊声明被归为 `negative` 强制独立复核；④ [`_adjudicate_evidence_graph`](../../src/panoptes/agent/session/runtime.py#L3687-L3704) 复核成本只入 `audit_only` 未入 `BudgetLedger` | 裁判既严重拖慢墙钟，又因盲审 1 帧和惩罚诚实不确定导致无效重入 |
| **D8** | 30m `inv_f3b4a9c0` 仅细看 `525–621s` 与 `1030–1126s`（**10.7%**），其余 26.8 分钟仅靠 72 帧（`max_gap_s=25.35s`）即结案；15m 4K 解码耗 `92–233s`；30m `inv_88a12643` 跑 25 个串行回合×每轮仅 2 窗（`811.9s`） | ① [`duration_bucket_for`](../../src/panoptes/agent/effort.py#L115-L121) 600s 封顶，与 `agent_runtime.py` 超时打架；② [`_cluster_l0_candidates`](../../src/panoptes/agent/eyes.py#L836-L930) 全片单阈值 + 全局 Top-8 截断；③ [`_build_contact_sheets`](../../src/panoptes/agent/eyes.py#L349-L366) 随机 `cap.set` 慢解码 + 最多 6 块（6.25–8.33s/格，`480×270px`）；④ `coarse_filtered_ok` 60s 假满足与提示词前后自相矛盾；⑤ 并发分片粗筛未以工具形态接入主调查环 | 30–60 分钟视频必定遗漏中后段稀疏小目标且解码/回合过慢 |

---

## User Scenarios & Testing *(mandatory)*

### User Story 1 - 零空转收敛与无失忆工作记忆 (Priority: P1) 🎯 MVP

当调查触达工具调用次数/墙钟上限，或连续采集了 6–30 段窗口观测时：系统立即有序转入基于已有证据的收尾综合（绝不发生 29×–58× 预算拒签空转）；工作记忆在折叠早期工具消息时保留时间区间与核心观察事实（不因 90 字套话截断而遗忘“黄衣外卖骑手/前排红衣观众/站台跑动”等已看事实），并且绝不把常规 `dense_frames`/`zoom` 细看误标成 `[NEG ready=True]`，压缩动作同步写入持久化 `WorkingSet.compression` 声明。

**Why this priority**: 根治 D1/D2/D3 同时解决“最严重的空转浪费（百万 token + 2–15 分钟）”与“最频繁的精准度反杀（5/8 重入源头）”，是所有后续加速与长片能力的前提。

**Independent Test**:
- 构造 `HarnessBudget(max_tool_calls=4)` 耗尽场景：第 5 次工具被拦截后，下一轮 ReAct 立即剥离非控制工具或触发 `force_finish`，额外空转迭代次数 `== 0`（严禁出现连续 2 次以上 `budget_exceeded` 拒签循环）。
- 用真实结构化 VLM 观察（含 80 字“① 视角与时钟…”开头、第 122 字出现目标关键词“外卖骑手”、`window=[42.0, 45.8]`）调用 `_fold_tool_message_text`：输出必须包含真实 `win=42.0-45.8s` 且保留核心目标事实句（关键词保留），绝不输出 `win=na` 或只剩开头套话。
- 向 `VisualWorkingMemoryProcessor` 提交 10 条普通 `dense_frames`/`zoom`（`partition="inspected"`，无否定判定）：注入文本中 `pinned_negative_count == 0`；仅显式标记否定/空白确认的观测才产出 `[NEG]`；发生折叠后 `WorkingSet.compression.applied == True` 且携带 `dropped_counts` 与 `recovery_refs`，同一 `working_set_revision` 不重复刷写相同 `context_budget_folded` 事件。

**Acceptance Scenarios**:
1. **Given** 一次调查已消耗完 `max_tool_calls`，**When** 模型尝试再次并发调用 4 个 `inspect_video_window`，**Then** 策略层拒绝执行并设置收尾信号，执行循环在 1 步内转入无工具收尾综合，不产生多轮空转和重复 `context_budget_folded` 事件。
2. **Given** 一段 120s 监控已执行 12 次视觉观测（第 2 次观测第 122 字记录了“黄衣骑手尾箱”），**When** 上下文触发动态折叠，**Then** 折叠后的指针保留 `[42.0–45.8s]` 精确窗号与关键观察句（非纯套话），且持久化 `WorkingSet.compression.applied` 更新为 `True`。
3. **Given** 10 条常规正样本细看进入 `CoverageCube`（`partition="inspected"`），**When** 工作记忆同步并渲染注入文本，**Then** 这些观测以 `[PIN]` / 已观测指针呈现，不产生任何 `[NEG]` 条目。

---

### User Story 2 - 轻量化 `WorkingSet` 持久化与高清小目标感知 (Priority: P1) 🎯 MVP

在任意灵活场景（篮球观众席前排手机、公路外卖箱、地铁车门号与大件行李、ESD 黏膜出血）和 15–30 分钟长片上：
1. `WorkingSet.coverage_cube` 消除帧时间戳 3 倍冗余，单版本 JSON 控制在轻量级（50 次工具调用下 `< 250 KB`），消除 52–93s 的 Phase-B 串行序列化锁；
2. 高密细看 `dense_frames` 与局部放大 `zoom` 不再因超过 12 帧而静默丢失 `detail="high"`；
3. 模型向 `zoom` 传 `[0..1]` 归一化 `{x,y,w,h}` 或 `[x0,y0,x1,y1]` 即使省略 `coordinate_space`，只要无歧义合法，系统自动按归一化空间解析并在返回中明确回显 `inferred_coordinate_space="normalized_..."`，把 `zoom` 坐标系拒签率压到接近 0。

**Why this priority**: 直接决定灵活问题“能不能看清小目标（精准）”以及 15–30 分钟视频“是不是白白锁死 1.5 分钟 CPU（速度）”。

**Independent Test**:
- 连续提交 50 次含 32 帧时间戳的视觉观测到 `CoverageCube` / `WorkingSet`：验证单版本 `len(state_json) < 300 KB`（较旧版 `4–6.7 MB` 压缩 `> 90%`），且 `source_observations` 与 `records` 不重复存三份完整 `timestamps` 数组；回读观测窗口、帧数、证据引用、`ArtifactRef` 与覆盖计算 100% 兼容。
- 调用 `inspect_video_window(tool="dense_frames", max_frames=24)` 对 `>45s` 视频请求：验证送往 `LLMClient.call_vision` 的批次自动保持高清策略（如 `detail="high"` 显式透传或受控分批 `≤12` 帧/批合并，严守单批 `≤7 MB` 宪法载荷红线），不再被 `len > 12` 静默降为 `detail=None`。
- 用 `roi={"x": 0.3, "y": 0.05, "w": 0.55, "h": 0.35}`（省略 `coordinate_space`）调用 `tool_zoom`：验证成功裁出正确像素区并在元数据标注 `normalized` 推断；而负数、越界、`<8px` 或 `≥92%` 全画幅仍严格返回对应双语 `RoiError`（不静默裁剪，遵循宪法 V）。

**Acceptance Scenarios**:
1. **Given** 一段 30 分钟视频执行 50 次工具调用，**When** 每次工具在 Phase-B 写入 `investigation_working_sets`，**Then** 最终版本 `state_json` 体积 `< 300 KB`，50 次累计序列化 + SQLite 落库耗时 `< 3s`（而非 `80–93s`）。
2. **Given** 用户询问 120s 公路监控中的“外卖骑手尾箱特征”，**When** Agent 调用 `dense_frames`（24 帧）或省略 `coordinate_space` 传 `[0.3, 0.05, 0.55, 0.35]` 调 `zoom`，**Then** 视觉调用维持高清细节且 `zoom` 一次成功返回原生像素裁片结果，不再抛出 `roi_coordinate_space_mismatch`。

---

### User Story 3 - 前缀 KV Cache 稳定化、`ToolMessage` 去重与账本精准继承 (Priority: P1) 🎯 MVP

主循环推理保持系统前缀（`messages[0]`）跨迭代逐字节稳定，使模型网关前缀 KV Cache 得以命中；绑定视频的调查会话按需裁剪无关工具，不再每轮重传 43 个全量工具描述；`ToolMessage` 不再逐条重复内嵌 `3.8KB` `dossier_view`（尤其是双份完整用户提问）；多轮续问准确继承历史消耗（修正 `"consumed"` → `"used"`）；单次偶发缺 usage 不再在调用次数与墙钟仍充足时一票锁死重入；同时**坚决不对 token 设置硬上限**。

**Why this priority**: 主循环纯文本推理占当前总输入 token 的 **82%–91%**（31s 烧 658K、30m 烧 1.86M–5.73M）并占大块墙钟延迟；修完后既大幅提速又消灭绝大部分空转浪费。

**Independent Test**:
- 捕获同一 ReAct 轮次连续 5 次 LLM 请求的 `messages[0]`（系统提示词）与 `tools` 列表：断言 `messages[0]` 逐字符完全一致（hash 恒等，动态规划/工作记忆注入位于动态尾部而非改写 `messages[0]`），且单视频调查轮注册工具数 `<= 16`（不含 `web_search`/`web_fetch`/`build_index`/`run_pipeline`/`search_videos_*` 等无关工具），所有证据/测量/认知核心工具仍完整可用。
- 检查 `SessionRuntimeAdapter._tool_response` 输出：不再包含重复的 `dossier_view` 完整对象（仅在必要拒绝/状态变更时返回精简指针或由尾部动态状态区统一提供一次最新摘要），单条 `ToolMessage` 体积显著收缩。
- 构造两轮同会话追问：验证第 2 轮 `_session_contract` 正确读取上一轮 `limits["model_calls"]["used"]` 与 `limits["wall_s"]["used"]` 进行增量累加，不再归零；确认 `budget_limits.input_tokens is None`、`HarnessBudget.max_input_tokens == 0`。
- 构造单次视觉调用缺 `input_tokens`/`output_tokens`（但 `model_calls` 和 `wall_s` 均已知且余量充足、且存在未闭环 `reopen` 假设）场景：验证 `StopPolicy` 允许继续重入补证，同时诚实保留 `input_tokens.used == None`（不伪造 0）。

**Acceptance Scenarios**:
1. **Given** 单视频调查进入第 1–8 次 ReAct 迭代，**When** 每次发出主循环 LLM 请求，**Then** 静态系统消息与工具列表哈希保持不变，动态工作记忆与规划提示作为尾部上下文块追加，工具集仅包含与当前视频调查相关的核心工具。
2. **Given** 第 1 轮已消耗 12 次模型调用和 85s 墙钟，**When** 用户在同一会话追问第 2 轮，**Then** 新合同 `budget_limits` 在已有 `used`（12 次 / 85s）基础上叠加本轮额度，且 `input_tokens`/`output_tokens` 限额保持 `None`。

---

### User Story 4 - 并发化四层裁判、防帧饥饿与诚实不确定保护 (Priority: P2)

结案前四层复核将多条候选命题的视觉/推理评审从串行改为有界并发（把 51–142s 串行黑洞压缩到 ~1 次 VLM 延迟）；每条命题只绑定与其时间锚点/关键词最相关的 Top-K 观测（消除 15–19 条观测均分 24 帧导致每窗只看 1 帧的盲审）；把“画面模糊/远距/遮挡无法确认”的**诚实局限声明**从强否定命题中区分开，在单模型部署下不再因 `not_independent` 误罚而触发无意义整轮重入；并将 `verifier_judge` 的真实调用次数、token 与墙钟耗时诚实记入统一 `BudgetLedger`（不设 token 截断上限，遵循宪法 XII）。

**Why this priority**: 直接砍掉单次运行高达 **43%** 的隐形裁判墙钟，同时让裁判真正看清关键帧、不再因为模型诚实承认看不清而罚跑第二遍。

**Independent Test**:
- 用 mock 延迟 0.3s 的 `judge` 对 6 条候选命题执行 `review_turn_evidence_graph`：验证总墙钟 `< 0.7s`（并发执行）而非 `>= 1.8s`（串行），且最终 `graph.claims` / `citations` / `verifications` 顺序与结果确定性一致。
- 构造含 16 条观测的会话与一条引用 `t=93.0–96.0s` 的命题：验证 `graph_builder` 绑定到该命题的 `evidence_ids` 优先选取时间重叠 + 高密度观测（`<= 4` 条），送入 `verifier_judge` 时每段关键观测获得充足帧配额（`>= 6` 帧/窗，而非 `1` 帧）。
- 构造包含 `**看不清的部分**：t=50–56s 画面模糊无法确认` 的诚实局限句（单模型档案）：验证其不会被归类为需要跨模型独立背书的强否定命题，不会因 `not_independent` 触发 `hyp_reopen_q_turn_1` 重入；而真正断定“全程未出现任何人/车辆”的强否定声明仍维持保守规则（宪法 V）。
- 执行带 `verifier_judge` 的完整回合后检查 `WorkingSet.budget_ledger.entries` 与 `review_cost_proof()`：验证复核调用真实写入 `BudgetLedger`（`capability_id="session.verifier_judge"` 或对应复核条目），`review_cost_proof()` 传入真实归因而非空元组 `()`。

**Acceptance Scenarios**:
1. **Given** 某回合提取出 6 条候选命题需要多模态复核，**When** 执行 `_adjudicate_evidence_graph`，**Then** 6 条复核在有界线程池内并发完成，所有复核调用的真实 `model_calls`、`input_tokens`、`output_tokens`、`wall_s` 进入统一 `BudgetLedger`。
2. **Given** 模型在回答中如实声明某 6 秒模糊片段“画面过糊无法确认”，**When** 单模型部署下执行复核与停止判定，**Then** 该局限声明不被误判为强否定失败，不触发 `reentry=1` 重跑，且整轮仍如实保持单模型自审口径披露。

---

### User Story 5 - 30–60 分钟+ 长视频全片发现不漏检与高速解码 (Priority: P3)

面对 30 分钟（1800s）乃至 60 分钟（3600s）的长监控/活动视频：
1. 时长分桶扩展支持 `long_30m`（`≥1800s`），`HarnessBudget.timeout_s` 与 `BudgetLedger.limits.wall_s` 墙钟投影口径统一；
2. L0 免费信号雷达 [`_cluster_l0_candidates`](../../src/panoptes/agent/eyes.py#L836-L930) 改为**分时段局部阈值 + 每时段保底候选配额**，不再被全片单一阈值 + 全局 Top-8 截断把中后段稀疏小目标挤掉；
3. [`_build_contact_sheets`](../../src/panoptes/agent/eyes.py#L349-L366) 与长视频抽帧改用顺序扫描/高效关键帧提取替代全片高频随机 `cap.set`，把 15–30 分钟 4K/高清解码从分钟级压到秒级；
4. 修正长视频 `coarse_filtered_ok` 仅看 `60s`（3.3%）即判满足的漏洞与系统提示词前后自相矛盾；并将分片并发粗扫地图能力（复用既有 `superpod` 切片并发池与 `temporal_segments` 索引）以**只读工具/复合原语**接入统一执行循环（严守宪法 X：绝不新增第二执行循环）。

**Why this priority**: 在 US1–US4 打牢单循环精度、速度与序列化底座后，彻底破除 30–60 分钟视频的发现盲区与解码瓶颈。

**Independent Test**:
- 构造一段 1800s 合成信号序列（前 300s 高幅周期车流噪声，1450s 处存在一次短时中等幅值局部突发）：验证旧全局 Top-8 会漏掉 1450s，新分时段局部归一 `_cluster_l0_candidates` 必能保底检出 1450s 候选窗。
- 对比同一长视频 `_build_contact_sheets` 顺序解码/seek 策略：验证产出接触表数量、时间戳精度与像素尺寸一致且耗时显著下降（无全帧倒退寻址）。
- 验证 `project_effort_profile("high", 1800.0)` 与 `project_effort_profile("high", 3600.0)` 返回分层的 `long_30m` 参数，且 `_session_contract` 与 `AgentRuntime._prepare` 的墙钟限额一致不再打架；验证 `coarse_filtered_ok` 在 1800s 视频上要求覆盖分时段代表候选窗，不再因 1 次 72 帧（25s 间隔）粗扫 + 仅 10% 局部细看就误判全片充分覆盖。
- 验证只读并发分片粗扫工具（或 `scan_segments` / `temporal_segments` 读取）在统一 `SessionRuntimeAdapter` 工具目录内可被模型自主调用，产出带起止秒与摘要的全片事件地图并走 041 Trace + `BudgetLedger` 单一记账，不新增旁路执行器。

**Acceptance Scenarios**:
1. **Given** 一段 30 分钟（1800s）地铁站台或公路监控视频，前 5 分钟人车密集而第 24 分钟出现推大件行李奔跑的目标，**When** 执行 L0 全片扫描与分段粗筛，**Then** 第 24 分钟所在时段保留局部候选并出现在事件地图中，不会被前 5 分钟高运动值挤出 Top-K。
2. **Given** `duration_s >= 1800.0`，**When** 启动 `InvestigationSession`，**Then** 提示词无“切 5–6 个 12–16s 窗”与长视频策略的冲突描述，`HarnessBudget` 与 `BudgetLedger` 墙钟预算一致，并支持按分片并发粗筛地图定点深入精查。

---

### Edge Cases

- **Token 永不熔断边界**：当视频特别复杂或长（例如 60 分钟多目标追查）导致单次调查消耗数百万合法视觉/推理 token 时，系统**绝不**因 token 数量触发 `BudgetExceeded("input_tokens")` 或 `BudgetExceeded("output_tokens")`；仅在 `max_tool_calls`、`max_iterations` 或 `timeout_s`/`wall_s` 触达时有序转入证据综合收尾。
- **单条极其冗长（>2000 字）的 VLM 观察**：`_fold_tool_message_text` 在剥离固定套话后仍需有界截断（如 ≤360–420 字核心事实），并确保 `recall_observation(observation_id=...)` 能零模型成本取回完整原文。
- **真正想裁左上角极小像素区的 `zoom`**：如果模型显式传了 `coordinate_space="pixel_xywh"` 或 `"pixel_xyxy"`，绝不强行改写成归一化空间——**仅当调用方省略 `coordinate_space`（使用默认值）且四值全在 `[0, 1]` 且构成有效矩形时**才自动推断为 `normalized`。
- **并发裁判中的部分模型超时/失败**：某个命题在并发线程内发生单次超时或 5xx 时，仅该命题诚实降级为 `unreviewed`/`reviewer_unavailable`，绝不抛未捕获异常打断其他命题的并发复核或丢失已完成复核成本。
- **老版本 `WorkingSet` 快照向后兼容**：数据库 `investigation_working_sets` 中已有旧格式（含 3 份重复 `timestamps` 的历史记录），瘦身后的反序列化/恢复逻辑必须 100% 兼容旧快照读取，不得因恢复历史会话而崩溃。
- **无可用视觉/单模型环境下的诚实口径**：US4 并发裁判与诚实模糊句保护**绝不**改变单模型 `independent_endorsement=False` 与 `stop_status="partial"`（`independent_review_unavailable`）的宪法 V 诚实披露红线。

---

## Requirements *(mandatory)*

### Functional Requirements

#### A. 零空转止血与工作记忆保真（US1 · 对应 D1/D2/D3）

- **FR-001（预算耗尽即时收尾，消灭空转死循环）**: 当 `HarnessBudget` 触发 `tool_calls` 或 `timeout` 耗尽（`_tool_budget_exhausted == True` 或 `remaining_s() <= 0`）后，执行循环（经由 Rail `before_model_call` / `after_tool_call`）**MUST** 立即阻止后续非控制工具继续被重复调用——在保留一次无工具总结机会或触发 `ctx.force_finish` 后直接进入证据驱动收尾综合，严禁以返回 JSON 错误的方式放任 `ReActAgent` 继续空转迭代。
- **FR-002（无失忆工具消息折叠与精准窗口解析）**: [`_fold_tool_message_text`](../../src/panoptes/agent/harness/visual_working_memory.py#L821-L824) **MUST**：
  1. 兼容解析 `result.window`（列表 `[t0, t1]` 或字典 `{t_start, t_end}`）与 `observations[0].window`，输出真实 `win=t0-t1s`，消除 `win=na`；
  2. 剥离 VLM 固定模板前导行（如“① 视角与时钟：固定机位…”等非目标场景套话），优先提取并保留含时间戳、实体特征与动作结论的核心事实句，单条折叠摘要上限从 90 字提升至有界核心事实长度（建议 320–400 字符）；
  3. 同步放宽热点保留窗口（如 `keep_recent_tool_messages` 在 `high/max` 档至少为 `8` 条），减少早期关键观测被过早折叠。
- **FR-003（消除 `[NEG]` 假阴性记忆错标）**: [`VisualWorkingMemoryProcessor.sync_working_set`](../../src/panoptes/agent/harness/visual_working_memory.py#L396-L410) **MUST NOT** 将普通 `partition == "inspected"` 记录一律转成 `NegativeMemorySpan(negative_ready=True)`；只有存在真实否定评估（`negative_assessments`）或显式标记 `negative_checked=True` 的覆盖记录方可进入 `[NEG]` 槽位。
- **FR-004（持久化 `WorkingSet.compression` 同步与折叠事件去重）**: 当 `VisualWorkingMemoryProcessor` 执行实际消息折叠（`folded_messages > 0`）时，**MUST** 将压缩声明（`applied=True`、`dropped_counts`、`recovery_refs`）同步回 `WorkingSet.compression`（满足宪法 XI「压缩必须声明」），并在同一 `working_set_revision` 且折叠集合未变化时去重，禁止连续刷出重复 `context_budget_folded` 轨迹事件。

#### B. `WorkingSet` 瘦身与小目标高清感知（US2 · 对应 D4/D5）

- **FR-005（消除 `coverage_cube` 帧元数据 3 倍冗余）**: 在 `CoverageCube` 序列化写入 `WorkingSet`（及 `agent_run_events`）时，**MUST** 消除同一批逐帧 `timestamps` 字典在 `records[].timestamps`、`source_observations[].timestamps`、`source_observations[].payload.fields.timestamps` 中的 3 倍重复存储：
  - `source_observations` 仅保留紧凑引用或去重后的必要字段（不复制 `timestamps` 两次）；
  - 逐帧 `timestamps` 中的重复静态字段（如每帧千篇一律的中英双语 `estimation_reason` 文本）改为记录级共享或紧凑编码，同时保留所有 `043` 审计必需字段（时间点、帧号/展示索引、artifact_id/sha256、可验证性标志）及对旧版快照的 100% 向后兼容反序列化。
- **FR-006（消除 `>45s` 视频 `dense_frames` 静默降清）**: [`LLMClient`](../../src/panoptes/llm/client.py#L80) 与 [`inspect_video_window`](../../src/panoptes/agent/agent_runtime.py) 对 `dense_frames` 和 `zoom` 调用 **MUST** 保障高清视觉输入：当调用为 `dense_frames` 或 `zoom` 且请求帧数 `> 12` 时，应通过显式 `detail="high"`（在满足宪法单次 ≤7 MB 载荷红线下）或按 `≤12` 帧自动分片并发视觉描述后合并结果，严禁仅因帧数为 `16–36` 而静默丢失 `detail="high"`。`scan`（`contact_sheet`）继续维持低成本宽域定位口径。
- **FR-007（`zoom` 归一化 ROI 容错与清晰报错透传）**: [`_resolve_roi`](../../src/panoptes/agent/eyes.py#L518-L533) 与 `inspect_video_window` **MUST**：
  1. 当调用方**未显式指定** `coordinate_space`（或传空/默认）且四个 ROI 数值均落在 `[0.0, 1.0]` 且宽/高 `> 0` 时，自动按 `normalized` 坐标空间解析（支持 `{x,y,w,h}` 与 `[x0,y0,x1,y1]`），并在返回 `roi` 元数据中显式标注 `coordinate_space_inferred=True`；
  2. 当调用方**显式指定** `pixel` 却传 `[0..1]`，或发生越界/`roi_too_small`/`roi_too_large`/`roi_required` 时，仍严格拒绝并在 `ToolMessage` 的 `error.code` 与 `error.detail` 中直接透出精确原因码与修正示例（不再被外层笼统 `tool_unavailable` 掩盖）。

#### C. KV Cache 稳定化、`ToolMessage` 去重与无上限透明账本（US3 · 对应 D6）

- **FR-008（Token 严禁设置硬熔断上限）**: [`HarnessBudget`](../../src/panoptes/agent/harness/budget.py#L31-L32)、[`AgentRuntime._prepare`](../../src/panoptes/agent/agent_runtime.py#L5146-L5150) 与 [`_session_contract`](../../src/panoptes/agent/core.py#L1923-L1926) **MUST** 保持 `max_input_tokens = 0`、`max_output_tokens = 0` 与 `budget_limits.input_tokens = None`、`budget_limits.output_tokens = None`，绝不因 token 累计值中断运行。
- **FR-009（绝对静态系统前缀以命中 KV Cache）**: 重构 OpenJiuwen `ReActAgent` 与 Rails（`TaskPlanningRail` / `SkillUseRail` / `VisualWorkingMemoryProcessor`）的上下文组装顺序：
  - `messages[0]`（系统静态指令 + 领域无关取证规范 + 静态技能卡）在单轮 ReAct 全生命周期内**逐字符不可变**；
  - 动态变化的 `[VisualWorkingMemory]` 与规划缺口提示 **MUST** 作为独立尾部动态注入块附加在最新消息位置，严禁每步改写 `messages[0]`。
- **FR-010（按上下文裁剪注册工具集）**: 绑定了 `video_ids` 且未请求外部检索/写管线的调查会话 **MUST** 动态收敛工具白名单（保留核心视觉/检测/测量/Wing A/状态/回忆/计算工具，剔除 `web_search`、`web_fetch`、`build_index`、`run_pipeline`、`run_stage`、`search_videos_*`、`search_speech`、`report_export`、`render_hud`、`list_scenario_packs` 等无关工具描述；用户问题明确提及任务/检索/全库/联网时按能力需求放开对应子集，严守宪法 IX 不拒绝用户显式需求）。
- **FR-011（移除 `ToolMessage` 中每步重复内嵌的 `dossier_view`）**: [`SessionRuntimeAdapter._tool_response`](../../src/panoptes/agent/session/runtime.py#L2138-L2160) **MUST NOT** 在每条成功工具返回中重复内嵌完整 `dossier_view`（尤其是把用户提问中英双份重复拷贝进每条消息）；当前案卷状态改由尾部动态工作记忆区单点呈现最新精简视图，仅在 `invocation_rejected` 需提示合法 ID 时附最小 `valid_ids`。
- **FR-012（修复重入倒灌膨胀与底层历史真压紧）**: `reentry > 0` 启动新上下文时，**MUST** 仅注入轻量“已覆盖区间清单 + 待复核缺口 + 折叠指针索引”（控制首步增量，不把全部历史观测原文重新倾倒进系统提示词），模型按需调用 `recall_observation` 取回细节；并避免 OpenJiuwen 底层 `context` 无界增长导致每步重扫上百条原始消息。
- **FR-013（修正跨轮预算继承键名与 `unknown_balance` 误杀）**:
  - [`_session_contract`](../../src/panoptes/agent/core.py#L1895-L1898) **MUST** 从 `prev_limits["model_calls"].get("used")` 与 `prev_limits["wall_s"].get("used")`（兼容旧 `"consumed"`）正确读取历史消耗；
  - [`StopPolicy`](../../src/panoptes/agent/session/stop.py#L921-L928) 在**所有受限维度**（即 `limit is not None` 的 `model_calls`、`wall_s`）均已知且余额充足时，**MUST NOT** 仅因为无限额维度（`input_tokens`/`output_tokens`）偶发单次网关缺返回 `None` 就将 `unknown_balance=True` 并锁死重入（该维度继续诚实保持 `None`，遵循宪法 V）。

#### D. 并发化四层裁判、精准绑定与完整入账（US4 · 对应 D7）

- **FR-014（四层裁判有界并发执行）**: [`review_turn_evidence_graph`](../../src/panoptes/agent/session/graph_builder.py#L1139-L1178) **MUST** 使用有界并发（如 `ThreadPoolExecutor(max_workers=min(4, len(initial_heads)))`）并发执行各 `initial_heads` 的 `adjudicate_candidate`，并按原始 `initial_heads` 确定性顺序归并 `citations`、`verifications` 与 `claims`，单条异常隔离不拖垮其余命题。
- **FR-015（命题观测精准绑定，消除 `24 // N` 帧饥饿）**: [`graph_builder.py`](../../src/panoptes/agent/session/graph_builder.py) 在为自动拆分的命题绑定 `evidence_ids` 时，**MUST** 优先按时间锚点重叠度 + 证据分辨率阶梯（`L4/L3 > L2 > L1`）+ 实体关键词相关性精选 Top-K（默认 `<= 4` 条最相关观测），严禁无差别把全片 15–19 条观测全部绑到单句总结上导致 `verifier_judge` 每段只分到 1 帧。
- **FR-016（区分“诚实不确定声明”与“强否定主张”）**: [`graph_builder.py`](../../src/panoptes/agent/session/graph_builder.py) 与 [`core.py`](../../src/panoptes/agent/core.py) **MUST** 将表达“画面模糊/过远/遮挡/未看清故无法确认”的局限陈述识别为 `limitation_disclosure`（或归入单模型自审可豁免独立背书的描述性声明），不再将其混同为“断定全片不存在某事件”的强否定 `negative` 主张，避免单模型下因 `not_independent` 误罚触发整轮重入。
- **FR-017（裁判真实成本纳入统一 `BudgetLedger`）**: [`_adjudicate_evidence_graph`](../../src/panoptes/agent/session/runtime.py#L3687-L3704) **MUST** 将 `verifier_judge.cost_entries(judge)` 经 041 synthetic invocation-finished 事件（对齐 `051 L0.2` 主循环入账范式）写入统一 `BudgetLedger`，并将真实归因传入 `build_review_cost_proof`（消除空元组 `()`），做到视觉、主循环、裁判三方账目完全闭环（宪法 XII）。

#### E. 30–60 分钟+ 长视频可扩展发现与高速解码（US5 · 对应 D8）

- **FR-018（扩展 `long_30m` 分桶并统一双处墙钟预算）**: [`effort.py`](../../src/panoptes/agent/effort.py#L115-L214) **MUST** 新增 `long_30m`（`duration_s >= 1800.0`）时长分桶（区别于 `600–1800s` 的 `long`），投影适配 30–60 分钟的调用预算、L0 采样上限、分片并发数与墙钟上限；并使 [`_session_contract`](../../src/panoptes/agent/core.py#L1883-L1926) 与 [`AgentRuntime._prepare`](../../src/panoptes/agent/agent_runtime.py#L4948-L4953) 读取同一权威墙钟预算，不再互相打架。
- **FR-019（分时段局部 L0 候选发现，破除全局 Top-8 截断）**: [`_cluster_l0_candidates`](../../src/panoptes/agent/eyes.py#L836-L930) 对 `span > 300s` 的视频 **MUST** 改用分时段（如每 180–300s 一桶）局部中位数/MAD 阈值与每桶保底候选配额（如每桶至少保留 1–2 个局部峰），再合并输出按时间排序的候选清单，彻底解决前段强噪声挤掉中后段稀疏小目标的问题。
- **FR-020（长视频接触表高速顺序抽帧）**: [`_build_contact_sheets`](../../src/panoptes/agent/eyes.py#L349-L366) 在相邻采样间隔合理或面对长视频/高分辨率（≥1080p）源时，**MUST** 避免低效逐帧随机 `cap.set(CAP_PROP_POS_FRAMES)`，优先使用顺序 `cap.grab()` 步进或 FFmpeg 快速关键帧/定点 seek 管道，确保 15–30 分钟高清视频接触表构建在秒级完成。
- **FR-021（修正长片完成门假满足与提示词自相矛盾）**:
  - 清理 [`_system_prompt`](../../src/panoptes/agent/agent_runtime.py#L4682-L4684) 中对长视频不适用的“全片切 5–6 个 12–16s 窗”硬编码规则（仅在 `<120s` 片段生效，与 `[长视频条件门控调查策略]` 保持一致）；
  - 收紧 [`session/runtime.py`](../../src/panoptes/agent/session/runtime.py#L1026-L1031) 长片 `coarse_filtered_ok`：当全片仅有 1 条超稀疏 `sampled`（`max_gap_s > 15s`）且已细看区间集中在单一时间块时，不得将其误判为全片充分覆盖，应引导按分时段未覆盖候选继续核查。
- **FR-022（统一循环内接入分片并发粗筛工具）**: 为长视频（`duration_s >= 300s`）提供一个声明在 `TOOL_SPECS` 内的只读分片粗筛/事件地图工具（例如复用 `superpod` 切片并发池与既有 `temporal_segments` 索引，单次并发扫描 60–90s 分片返回结构化分段事件地图），通过单一 `SessionRuntimeAdapter` 执行并经 041 Trace + `BudgetLedger` 记账，严守宪法 X（零新增第二执行循环）。

### Key Entities

- **StaticPrefixEnvelope（静态前缀契约）**: 主循环不可变系统指令与裁剪后的工具白名单，与尾部动态状态块严格解耦，用于保障跨迭代前缀哈希恒定（KV Cache 复用）。
- **CompactCoverageCube（紧凑覆盖立方体）**: 去除了 3 倍重复 `timestamps` 副本与每帧冗长双语 `estimation_reason` 的序列化表示，向后兼容旧版 `WorkingSet` 快照。
- **NegativeMemorySpan（真实否定记忆槽）**: 仅对应经过显式否定核查或空窗验证的覆盖跨度，不再由普通 `inspected` 观察自动生成。
- **StratifiedL0Candidates（分时段 L0 候选窗）**: 按时间桶局部归一并保底配额产生的候选突发区间集合，覆盖长视频前/中/后全段。
- **VerifierLedgerEntry（裁判成本账目）**: 经 041 synthetic invocation-finished 写入统一 `BudgetLedger` 的多模态复核真实消耗记录（`model_calls`/`input_tokens`/`output_tokens`/`wall_s`），不触发 token 截断。

---

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001（零空转死循环）**: 离线单测与真实回归中，`BudgetExceeded` 触发后连续预算拒签空转轮数 `== 0`（从历史最高 `58` 轮降至 `0`）；同一 `working_set_revision` 不再重复发射 `context_budget_folded` 事件。
- **SC-002（无失忆工作记忆与诚实压缩）**: 折叠后的工具观测保留真实时间窗（`win=na` 出现率 `0%`）且剥离固定套话，包含核心目标事实关键词（对照 `obs_cc56f666` 回归断言 `preserved_in_fold == True`）；常规 `inspected` 观察注入 `pinned_negative_count == 0`；触发折叠后 `WorkingSet.compression.applied == True`。
- **SC-003（`WorkingSet` 体积与序列化提速）**: 50 次工具调用的 `WorkingSet` 单版本 `state_json` `< 300 KB`（较基线 `4.1–6.76 MB` 下降 `> 90%`）；50 次连续提交总 CPU 序列化 + SQLite 耗时 `< 3s`（较基线 `52–93s` 下降 `> 95%`）。
- **SC-004（小目标高清与 `zoom` 成功率）**: `>45s` 视频 `dense_frames`（`16–36` 帧）请求不再静默丢失 `detail="high"`；省略 `coordinate_space` 的合法 `[0..1]` `zoom` 调用 100% 正常解析成功（对照今日 `23/93` `roi_coordinate_space_mismatch` 降为 `0`）。
- **SC-005（KV Cache 前缀恒定与负载瘦身）**: 单轮 ReAct 连续 5 次迭代 `messages[0]` SHA-256 100% 恒等；单视频会话工具描述字符数较 `19,656` 字符压缩 `>= 55%`；成功 `ToolMessage` 不再重复携带 `dossier_view`；`HarnessBudget.max_input_tokens == 0` 且 `BudgetLedger.limits.input_tokens == None`（严格零 token 上限）。
- **SC-006（账本闭环与跨轮继承）**: 多轮追问 `_session_contract` 准确累加前轮 `used`（调用数与墙钟误差 `0`）；单次偶发缺 usage 不再在 `model_calls`/`wall_s` 充足时阻断重入；`verifier_judge` 真实消耗 100% 进入统一 `BudgetLedger` 且 `review_cost_proof()` 归因非空。
- **SC-007（裁判提速与防误杀）**: 6 条候选命题并发复核耗时较串行下降 `>= 60%`（离线 mock `6 × 0.3s` 实测 `< 0.7s`）；自动拆分命题绑定的 `evidence_ids` 上限受控（`<= 4` 条高相关观测），每窗裁判帧数 `>= 6` 帧；诚实模糊/看不清局限句在单模型下不触发 `not_independent` 重入。
- **SC-008（30 分钟+ 长视频发现与解码）**: 1800s 合成信号测试中，后段局部突发（1450s）被分时段 L0 100% 检出；30m 视频 `HarnessBudget` 与 `BudgetLedger` 墙钟投影零冲突；顺序抽帧使长片接触表解码提速且像素/时间戳一致；分片并发粗筛工具在单一 `InvestigationSession` 环内可调、041 Trace 与账本全可审计。
- **SC-009（全仓库硬门禁全绿）**:
  - `scripts/dispatch_fingerprint.py --check` 维持 `dbc4c5f95a060fe5` 零漂移；
  - `scripts/check_i18n.py` `missing=0`；
  - `scripts/check_session_architecture.py --check --tree WORKTREE` 通过（若触及 043 指纹符号必须完成显式 `reviewed_fingerprint_changes` 评审登记）；
  - `.venv/bin/python -m pytest tests/unit tests/contract -q` 全绿，无回归。
- **SC-010（真实网关对照回归 · `provisional`）**: 在重启平台加载新代码后，使用相同 2026-11-22 灵活场景样本（篮球观众席、公路外卖骑手、地铁行李与赶车、行车记录仪）+ 1 段 30 分钟（`1799.9s`）地铁/交通长片对照复跑，在 `validation.md` 如实记录前后墙钟、主循环输入 token、裁判耗时、`zoom` 失败数、空转轮数与长片覆盖时段（严守宪法 VI：无独立人类 GT 前不宣称准确率百分比）。

---

## Assumptions

- 延续 `V30`/`V31` 既有数据库表结构，本规格不新增任何 SQLite DDL 迁移槽。
- 平台当前运行环境可能为单模型（`fast == strong`）或异构双模型（`fast != strong`）；所有改动在两种配置下均须保持宪法 V 诚实语义。
- 模型网关遵循 OpenAI 兼容协议并支持服务端前缀缓存（Prompt Prefix Caching）及 `image_url.detail="high"` 字段；当单批多图超过网关体积红线时仍严格服从宪法 `<= 7 MB` 载荷保护。
- 现有 `047`（五级上下文/冷建档 V33）与 `048`（站台客流统计场景包）尚未实施；本规格作为统一调查引擎的通用底座修复，与 `047/048` 完全正交兼容，不抢占 `V33` 迁移号，也不硬编码任何特定业务领域规则（宪法 VII）。
