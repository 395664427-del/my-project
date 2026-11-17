# SDD 路线建议：视频深度推理补齐计划（按 speckit Spec-Driven Development 组织）

> 日期：2026-11-17
> 输入：`VIDEO-CLAUDE-CODE-GAP-ANALYSIS-2026-11-17.md`（差距分析）、二版审计 `VIDEO-DEEP-REASONING-SYSTEM-AUDIT-2026-11-17.md`、`.specify/memory/constitution.md` v1.4.0、`specs/_registry/README.md`。
> 本文回答一个问题：**这些缺口在 speckit SDD 流程里应该落到哪个 spec、走哪一步门禁、按什么顺序做。**
> 口径：不新建无主编号；现有 spec 能消化的缺口不开新 spec；新立项必须先登记 registry。

---

## 0. 结论先行

1. **绝大多数缺口属于"现有 spec 的未完成任务"，不是新需求。** 043 承担接线与长视频/多源/音频，032 剩余可用项经边界澄清后保留 `gap_scan.v1` 真引擎与长期向量召回（已实现部分及平行台账由 043 吸收取代，见 `specs/032-analyst-agent-core/tasks.md`），042/044/043-GT 承担评测尺子。**045 `dynamic-visual-harness` 正式登记为双翼升级特性**：Wing A = 开放视觉感知原语（开放词汇/参考图指称、外观 ReID 候选、持握/交接归因、轻量掩码），Wing B = 基于 `openjiuwen` 的动态工作流 Rails（`TaskPlanningRail` / `TaskCompletionRail` / `SubagentRail` / `SkillUseRail` / `ContextEngine`）与 Visual Working Memory。
2. **SDD 顺序必须是：先修评测器可信度 → 再接主链可完成性 → 然后才谈新感知能力与动态工作流扩域。** 对应 speckit 门禁：每个 Track 都要过 `specify → review-spec → plan → review-plan → tasks → implement → validate`，不允许跳过 plan/tasks 直接写代码。
3. **当前进度（2026-11-17 更新）**：**044** 已补齐 `tasks.md` 且离线实现/验证 **44/45 完成**（T044 真实外部回归继续 BLOCKED）；**043** **T170–T172 / T174 / T176 / T180–T185 / T187** 已实现并完成机制与集成验证（含四层像素复核接线、COCO-80 闭集解锁、`indexed` 过滤与提交树 LFS 修复），剩余 `T173`（旧评测退役）、`T175`（接线门禁 CI）、`T177–T179`、`T186`（`EntityRegistry`）与真实网关/独立 GT；**042** 入口契约已迁至 `InvestigationSession` / Const v1.4.0；**045** `spec.md` 初稿已建（代码未动）。
4. **冻结项不进 SDD**：新场景包专用 `*_pipeline.py`、新平行 Planner、第二份 Run Store、无 GT 的准确率声明。

---

## 1. 本仓库 SDD 治理约束（立项前必须遵守）

| 约束 | 来源 | 执行要点 |
|---|---|---|
| 宪法先行 | constitution.md | 任何 FR/SC 不得违反：唯一执行循环（X）、判别式做测量/通用模型做语义（III）、双语（IV）、租户隔离、诚实降级、证据三元组 |
| 编号唯一登记 | `specs/_registry/README.md` | 先在 registry 登记主题 → 再建目录；一次只登记一个；禁止预留编号；034–039 已作废不可复用 |
| 产物结构 | `.specify/templates/` | 每个 spec：`spec.md`（User Story + FR/SC）、`plan.md`、`tasks.md`、`research.md`、`data-model.md`（如需）、`contracts/`（如需）、`validation.md`、`checklists/` |
| 完成状态唯一权威 | 043 T176 | 以 `tasks.md` 勾选为准；spec/validation/registry 不得内嵌第二套计数；状态行由脚本派生 |
| 门禁可判定 | 宪法 Governance | 每条 SC 必须有可判定验收；provisional 阈值不得写成已达标 |
| 评测协议隔离 | 043 FR-004/005/062 | `fresh_independent` / `longitudinal_memory` / `non_independent_regression` 三协议不得混；自产报告只能进回归对照 |

### 1.1 speckit 标准生命周期（本仓库 workflow.yml）

```
/speckit-specify  →  review-spec 门禁(approve/reject)
→ /speckit-plan   →  review-plan 门禁
→ /speckit-tasks  →  /speckit-implement  →  /speckit-validate
```

- `spec.md`：User Story 按 P1/P2/P3 排序，每条独立可测，Acceptance Scenarios 用 Given/When/Then。
- `plan.md`：技术上下文、依赖、数据迁移、阶段切分、风险。
- `tasks.md`：任务带 `[P]` 优先级、US 归属、FR/SC 追溯；勾选只代表实现+验收已做，不代表 SC 阈值达标。
- `validation.md`：已验证 / 未验证 / 未实现三分区；未测一律留在未验证，不得进对外材料。

---

## 2. 缺口 → SDD 归属矩阵

> 把差距分析 §3 的全部条目映射到现有 spec 或新立项。"现状"列引用上一轮报告代码走查结论。

| 缺口 | 归属 spec | SDD 动作 | 优先级 |
|---|---|---|---|
| 四层复核进生产（T172） | **043** | **已完成（2026-11-17 机制/集成）**：已接通 `adjudicate_candidate` / `_TurnScopedEvidenceResolver` / `verifier_judge` 并摘 `xfail`；真实网关复核待跑 | P0（机制已绿） |
| 实体/假设/问题三工具接进模型工具带 | **043** | `question_tools`/`hypothesis_tools`（T184）+ ROI（T183/T185）+ COCO-80 解锁（T187）已落地；`EntityRegistry` 归属（T186）待接 | P0 |
| StopPolicy 可达 answered | **043** | **机制已通**：独立多模态复核集成测试验证 `body_eligible=True → StopDecision.status=="answered"`；真实模型 Turn 待跑 | P0 |
| typed 否定门生产生效 | **043** | T181 + `runtime.py` `source_frame` 回填已落地，`CoverageCube.from_snapshot` 与 12 帧/101s 强否定集成通过 | P0 |
| Claim 版本链进聊天 | **043** | 修订链 + `EvidenceUnit` 写门收窄至 `status == "answered"`（`core.py#L2440`）已落地 | P0 |
| 复用按证据等级过滤（T174） | **043** | **已完成（2026-11-17）**：`policies.check_coverage_reuse_eligibility` + 移除 `indexed` 语义抵消 | P0（已绿） |
| 接线门禁 CI（T175） | **043** | 现有任务（T175 仍开放）；H2 无 `git-lfs` 提交树修复已通过（T187） | P0 |
| 旧放水评测器退役 + 零调用不得 measured（T173） | **043**（评测器代码在 `eval/`） | 现有任务；硬门单测 | P0 |
| 测量口径收口（三套 gap） | **032** T068 + **043** 生产扫描 | 032 换真引擎；043 补生产链扫描门禁 | P1 |
| 复核角色/六段式提示/review 原语/两次不过降级 | **032** US2（T048–T057） | 现有任务实现；契约测试先行 | P1 |
| 记忆仓储（events/entities/晋升撤回/压缩/向量召回/跨轮持久化） | **032** US3（T058–T066/T069） | 现有任务；032 plan 需复核是否覆盖实体跨轮继承（宪法 XI） | P1 |
| 预算治理（三档预设/80% 二选一/不限确认/配额断路器） | **032** US4（T070–T076） | 现有任务 | P1 |
| track/measure 真引擎接入 | **032** US3（T067/T068） | 现有任务；缺依赖显式 unavailable | P1 |
| 外部锚点（TempCompass + Minerva 下载/判分/基线） | **042** | 现有 42 任务实现；spec 已就绪 | P1（与 P0 并行） |
| VLX-VR 后台对照 + Harness 成熟度审计 | **044** | **补 `tasks.md`**（spec/plan 已有），再 implement | P1 |
| 独立人工标注 GT（54 例四类题型） | **043** US1（T039–T044） | 标注协议已在 `eval/annotation-protocol.md`；采集与双人 adjudicate | P1（关键路径） |
| 开放词汇指称（文本/图片指称定位） | **045（新立项）** | 新 spec：感知原语层 | P1 |
| ReID / 外观嵌入 / 跨帧同一性 | **045（新立项）** | 新 spec | P1 |
| 实例↔行为者归因 | **045（新立项）** + 043 消费 | 045 出 actor_candidate_ids，043 进实体台账 | P1 |
| 分割/实例掩码 | **045（新立项）** | 新 spec（v1 可只做掩码接触辅助，不承诺通用分割） | P2 |
| 跨块实体缝合进生产 STAGES | **043** US6（T119） | 现有任务 | P2 |
| 多源协调器接线 / 时钟偏移 / ReID 候选 / 单源失败父级覆盖 | **043** US6（T125–T127/T137） | 现有任务；依赖 045 ReID 候选 | P2 |
| 长视频 BUILD/恢复/局部补算/成本基准 | **043** US6（T116–T118/T136） | 现有任务 | P2 |
| 真实 ASR 与音视关联 | **043** US6（T135） | 现有任务；权重与素材到位后启动 | P2 |
| 循环内检索接生产（catalog/skim 去桩） | **043** / 004 既有检索 | 043 补接线任务；004 不改架构 | P2 |
| 知识单元注入进回答与轨迹（FR-093） | **033** 剩余 8 项 | 现有任务；待首个真实知识单元 | P2 |
| 领域复制（交通收编 compound skill；非交通试点） | **043** US7（T145/T148） | 主链可信后启动 | P3 |
| 017 在线值守 | **017** | **不在本轮立项**；离线调查稳定后另起 SDD | 冻结 |
| 040 电影叙事索引 | **040** | 支线，独立推进；不阻塞通用内核 | 支线 |

---

## 3. 六条 Track 的 SDD 拆解

### Track A · 043 主链可完成性接线（P0，最先做）

**speckit 状态**：spec/plan/tasks 已存在；本轮是 `/speckit-implement` + `/speckit-validate`，不是重写 spec。

**要回答的 spec 问题**：默认聊天路径能否在证据充分时合法 `answered`，证据不足时诚实 `partial/unknown` 且原因码精确。

| 顺序 | 任务簇 | 对应未勾项 | 门禁验收 |
|---|---|---|---|
| A1 | 四层复核进生产：`adjudicate_candidate` 进会话轮次；formal+content 两层真实执行；复核者真读像素；同模型同上下文不算独立证据 | T172 | verification 记录非全 `not_performed`；xfail 测试转 XPASS 后摘标记；纯文本证据不得进正文 |
| A2 | 对象三工具接入工具带：register_entity / declare_hypothesis / close_question；角色子集与 `harness/specs.py` 同步 | 043 对象工具接线项 | ReAct 可见三项；工作集出现实体表/假设集/问题状态迁移；探针可登记实体并闭合子问题 |
| A3 | 停止门可达 answered：core 路径回写证据与问题状态；问题有真实关闭路径；首轮单一 required 节点 | T171 后续 | 四态反例：简单视觉问题→answered；覆盖不足→partial+精确原因码；假前提→拒答；无解→partial 不永久 investigating |
| A4 | 复用等级过滤：成功分区白名单要求 inspected + semantic succeeded + 与 Claim policy 相容 | T174 | indexed-only 反例不得抵消语义缺口；跨类型 Claim 不得复用 |
| A5 | Claim 版本链进聊天 + 撤回传播 | 043 证据链任务 | Claim 可按 revision/as_of 回放；撤回后后续回答不再命中 |
| A6 | 接线门禁 CI：session/evidence/eval-investigation 公开能力无生产调用者即判红 | T175 | 门禁对当前树报出未接线清单；新库无调用者不能合入 |
| A7 | 旧评测器退役：零模型调用不得写 measured；无记忆臂硬编码 0 分改 blocked | T173 | `model_calls==0 → blocked(no_model_call)`；ablation 未跑臂标 not_run |

**依赖**：A1 是 A3 的前置（`answered` = T171+T172 联合出口，见二版 §11.1）；A2 是 A3 闭合路径的前置。
**退出条件（validate）**：一个端到端 Demo（"这段视频有没有人拿了不该拿的东西"）自主选窗取证 → 登记实体/假设 → 复核 → 结案或诚实说看不清；轨迹可回放；无证据 Claim 不进正文。

### Track B · 032 勘查内核地基补完（P1，与 Track A 部分并行）

**speckit 状态**：spec/plan/tasks 已存在，60 项未勾，分 US2–US6。先 `/speckit-analyze` 复核 plan 与 043 接线的边界（哪些已被 043 取代，避免双份实现），再 implement。

| 簇 | 未勾项 | 交付 |
|---|---|---|
| B1 复核隔离 | T048–T057 | 角色五元组目录、勘查/复核六段式提示、稳定前缀渲染器、review 原语独立上下文、confirmed 进正文必须 supported、两次不过降级疑似、角色标识落库 |
| B2 记忆仓储 | T058–T066/T069 | events/entities 仓储、observations 扩 thought/action/superseded_by、晋升撤回传播、记忆压缩、向量召回替换词重叠、跨轮状态持久化、撤回后检索/报告不命中 |
| B3 工具真引擎 | T067/T068 | track 接 `perception/mot.py`；measure 换 `gap_scan.v1` 真引擎，删 bbox_gap 假实现 |
| B4 预算治理 | T070–T076 | 三档预设、80% 二选一 finish_with_gaps/request_extension、不限知情确认 ack、租户配额断路器、估算端点 |
| B5 路由接入 | T044 | core 开放问题分支走 loop，保留 reason_code |

**边界提醒**：B2 实体跨轮继承必须与 043 WorkingSet 的 EntityGraph 对齐，不得建第二份实体台账（宪法 XII 单一事实源）。`inherit.py` 当前主动丢弃 entities，是 B2 要修的核心点。

### Track C · 评测尺子（P1，与 A/B 并行，标注人力是关键路径）

这一 Track 对应三个已有 spec，**不新立项**：

| 子轨 | spec | SDD 动作 | 退出条件 |
|---|---|---|---|
| C1 外部锚点 | **042** | `/speckit-implement` 现有 42 任务：Minerva/TempCompass 下载校验、parquet 规范化、三级解析、判分汇总（acc/refusal/pair_acc/same_answer/evidence_rate/by_dim/cost）、许可红线 L1–L3 | 视频可解码抽检；冲突对 same_answer_rate 可出；`eval/anchor/` 不 import llm；产物不入 Git |
| C2 竞品对照 + Harness 审计 | **044** | **44/45 离线完成**：相似度、043 配对、九维审计、报告盲评、152 测试、隔离/秘密门全通过；**T044 真实外部回归继续 BLOCKED**（待凭证/预算/素材批准） | 配对相似度只描述"像不像"；轨迹审计逐项可回溯；计划≠执行可被识别 |
| C3 独立人工标注 GT | **043** US1 T039–T044 | 采集四类共 80 题（时间定位/状态变化 20、对象关系/交接 20、重复动作/归因 20、假前提/硬负/遮挡/多实例 20）+ 54 例双人标注 adjudicate；dev/test 按 source group 切分 | manifest 冻结；含可接受/不可接受答案、必引证据、替代解释、标注者/复核者；witness 回路在评测入口切断 |
| C4 六基线真跑 | 043 评测设施 | 单帧 VLM / 均匀抽帧+同 VLM / 固定窗口 / 无记忆 / 无索引 / 无复核；同模型同预算 | 基线与 Agent 同表；七分类结果；失败/超时/路由错误留分母 |

**纪律**：C3 未冻结前，Track A/B 的质量结论一律标 UNMEASURED；C1/C2 的相似不得写成"谁更正确"。

### Track D · 新 spec 045 动态视觉推理与开放感知底座（P1，`spec.md` 初稿已建）

**为什么需要双翼 045**：
1. **Wing A · 开放视觉感知原语**：现有 `detect_window` 已解除 COCO-80 闭集交通 6 类人工锁，但仍缺少**开放词汇/参考图指称**（任意未见过物品/小偷背包/动作线索）、**外观 ReID 候选**（跨窗口/遮挡重入同一性）、**持握/交接 actor 归因**与**轻量实例/接触掩码**——这是"没有固定特征值时的深度线索推理"的感知底座；043/032 是会话与内核层，不承载 CV 模型能力。
2. **Wing B · `openjiuwen` 动态工作流 Rails + Visual Working Memory**：对标 Claude Code，视频探索是非线性/动态分叉的——遇到关键帧后需要反查"丢失前后发生了什么"、回粗重检、拉起轻量隔离视觉子代理或按领域加载可组合技能，并在多轮查看中维护带溯源、不爆窗口的**视觉工作记忆（Visual Working Memory）**。Wing B 严格挂载在 `043 SessionRuntimeAdapter` 与 `041 Trace` 之内（Const X/XII），用 `openjiuwen` `TaskPlanningRail` / `TaskCompletionRail` / `SubagentRail` / `SkillUseRail` / `ContextEngine` 实现动态控制流，不建第二套 Executor / Planner / Run Store。

**立项状态（2026-11-17）**：`044` 离线 44/45 收口后，已按注册纪律在 `specs/_registry/README.md` 正式登记 **045 `dynamic-visual-harness`** 并生成 [`specs/045-dynamic-visual-harness/spec.md`](../../specs/045-dynamic-visual-harness/spec.md)（预留迁移号 V32；代码尚未动）。

**双翼 User Story 与边界**（详见 `specs/045-dynamic-visual-harness/spec.md`）：

- **US1（P1）开放指称定位**：自然语言/参考图指称非闭集目标（如"桌角蓝色帆布包"）；定位失败明确 `capability_gap`，绝不静默落闭集猜测。
- **US2（P1）外观 ReID 候选与跨块关联**：外观嵌入+时空约束输出带相似度/阈值的 ReID 候选与冲突标记，服务 043 实体台账但不做身份 confirmed。
- **US3（P2）行为者—客体归因 + 轻量掩码**：持握/交接等交互返回可空 `actor_candidate_ids`（无解报 `direction_only_no_actor`）与实例/接触掩码供 `gap_scan.v1` / `verifier` 复核消费。
- **US4（P1）动态工作流 Rails**：基于观测增益而非预设剧本动态重规划（正向取证→异常倒追→死路回退→隔离视觉子代理→`StopPolicy` 完备门）。
- **US5（P1）Visual Working Memory**：由 `ContextEngine` 维护受控可溯源视觉工作记忆，钉住高价值关键帧/外观卡片、裁剪重复帧、及时清退已撤回断言依赖上下文，与 `WorkingSet` / `CoverageCube` 单一事实源严格同步。
- **明确不在 v1**：训练/微调新模型；跨机位身份 confirmed 判决；人脸识别；独立于 `SessionRuntimeAdapter` 的第二执行器或场景包专用管线。

### Track E · 长视频 / 多源 / 音频（P2，043 US6）

**speckit 状态**：spec FR/SC 已存在（T115–T137），属 implement + 真实验收，不重写 spec。

- 长视频：≥10 个 30–60 分钟真实任务；分阶段 BUILD、取消恢复、局部补算、逐秒覆盖；BUILD/QUERY 成本分报。
- 多源：≥10 个非副本多机位任务；时钟偏移、拓扑、ReID 候选（依赖 045）接生产；父级按 A 路证据决定 B 路看哪；单源失败父级覆盖。
- 音频：≥5 段真实音轨素材；词级时间戳；音视关联；检索音频进闭环。
- **前置**：Track A 主链可信 + Track C 基线出数 + 045 ReID 候选就绪。

### Track F · 领域复制（P3，043 US7）

- 交通报告收编为 certified compound skill，内部步骤进同一 Trace，parity 零差异；certified 只能由独立评测（T147/T159）授予。
- 选一个非交通时序关系领域试点，只加 Pack/Provider/评测，不写新 pipeline/Planner。
- **前置**：Track C 独立 GT 可用；一个领域一套独立标注与人审 SOP。

---

## 4. 推荐执行顺序与 speckit 命令序列

### 4.1 阶段一：收口与评测器可信度（本周，Track A7 + 治理）

```
1. 提交剩余电影支线改动（主题分批，不 git add -A）
2. /speckit-implement 043 T173（旧评测器退役 + 零调用硬门）
3. [DONE 2026-11-17] 032/042/033/constitution/registry SDD 治理对账 + 045 登记
```

### 4.2 阶段二：主链可完成性（Track A1–A6，核心代码机制已落地，待收口）

```
[DONE] 043：A1 T172 四层像素复核接线 + A4 T174 indexed 过滤 + T187 COCO-80/EvidenceUnit/LFS 修复
[OPEN] 043：A2 T186 EntityRegistry 归属 → A6 T175 接线门禁 CI → T177–T179 认证门槛/影子/parity
/speckit-validate 043：四态反例 + 真实网关端到端轨迹回放，写 validation.md
```

门禁：A6 门禁（T175）未绿与 T177–T179 未收口前不得 cutover 或进入 Track E。

### 4.3 阶段三：尺子就位（并行，Track C）

```
[DONE 离线 44/45] 044（T044 真实回归待凭证/预算审批）
/speckit-implement 042（外部锚点 TempCompass + MINERVA 判分，已迁移至 SessionRuntimeAdapter）
/speckit-implement 043 C3（独立标注采集与双人 adjudicate）
/speckit-implement 043 C4（六基线 + 七分类判分）
```

### 4.4 阶段四：内核剩余项与双翼 045 落地（Track B + D）

```
032 剩余可用项（T067/T068 gap_scan.v1 真引擎、T065 向量召回、T073/T078/T093/T099）
045：spec.md 初稿已就绪 → review-spec → /speckit-plan → review-plan → /speckit-tasks
→ /speckit-implement（Wing A 开放指称/ReID/交互归因/掩码 + Wing B openjiuwen Rails 与 Visual Working Memory）
```

### 4.5 阶段五：长视频/多源/音频与领域复制（4–9 个月+，Track E/F）

```
/speckit-implement 043 US6 → /speckit-validate（真实长视频/多机位/ASR 验收）
/speckit-implement 043 US7（compound skill 收编 + 非交通试点）
```

### 4.6 并行关系图

```
阶段一 收口/评测器退役
   ├─→ 阶段二 043 接线（A1→A2→A3→A4→A5→A6）
   │         │
   │         └─→ 阶段四 032 地基（B1/B3/B4 先行，B2 记忆仓储接 043 实体台账）
   └─→ 阶段三 评测尺子（042 / 044 / 043-GT / 六基线）
                 │
                 └─→ 阶段四 045 感知原语（specify 待 A 收敛、C 出基线）
                              │
                              └─→ 阶段五 043 US6/US7
```

---

## 5. 验证与门禁安排（SDD validate 阶段统一规则）

1. **每个 spec 的 validation.md 分三区**：已验证（带素材/时间/网关口径）、未验证、未实现；fixture/synthetic 不得写成真实召回结论。
2. **SC 阈值 provisional**：未跑标注集前全部标 provisional；错误确认率类声明 n≥60 source groups 且报 CI 上界，n=30 的 0 错误单侧上界约 9.5%，撑不起 ≤5%。
3. **B0 变异测试**继续作为评测器防放水回归；新评测臂必须过 9+2 作弊臂检测。
4. **接线门禁（A6）**：`agent/session/`、`agent/evidence/`、`agent/eval/investigation/` 公开能力在生产路径无调用者即 CI 判红；能力声明数 == 生产调用者数。
5. **复用门禁**：indexed-only 不得抵消语义缺口；复用必须匹配证据等级与 Claim policy。
6. **每阶段退出条件可判定**：不接受"基本完成""接近可用"作为 validate 通过理由。

---

## 6. 冻结清单（本轮不进入 SDD、不立 spec）

1. 新场景包、专用 `*_pipeline.py`、新 Planner、新 Run Store、同主题重复 spec。
2. 017 在线值守：离线调查稳定、独立 GT 出数后另起 SDD。
3. 医疗、跨机位身份确认、实时告警等高风险能力：需专用数据、合规评估与人审 SOP，最后做。
4. 任何无独立 GT 支撑的准确率/召回率/错误确认率数字；parity 自比对不得当质量证据。
5. 声明式 Pack 安装成功不等于新行业可运行；外部包无 Python 实现这一现状不得对外改写。

---

## 7. 待拍板事项（需要用户决策后再 specify）

| # | 事项 | 选项 | 建议 |
|---|---|---|---|
| D1 | 045 范围与立项 | a. 双翼（开放感知 + openjiuwen Rails/工作记忆）独立 045；b. 拆成两个 spec；c. 仅感知 | **已定（a）**：已登记并建 `specs/045-dynamic-visual-harness/spec.md` 初稿，Rails 严格嵌在 043 `SessionRuntimeAdapter` 与 041 Trace 内 |
| D2 | 独立标注人力 | 内部标注 / 外包双人标注 / 学术合作 | 至少 54 例双人 adjudicate；预算是阶段三关键路径 |
| D3 | 044 竞品凭证与素材批准 |  blocked 等待 | 先完成 tasks 与离线配对审计，真实竞品调用待凭证/预算批准 |
| D4 | 032 与 043 边界 | 032 复核/记忆/预算保留；实体台账归 043 | 按 §3 Track B 边界执行，避免双份台账 |
| D5 | 长视频/多机位素材来源 | 采集 / 公开数据集 / 合作提供 | 阶段五前确定；非副本、带时钟与标注 |
