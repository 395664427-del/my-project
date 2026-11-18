# 规格编号与术语注册表（Spec Registry）

> **唯一分配处。** 本文件是编号与术语的**规范来源**：新 spec 必须先在此登记再创建目录；
> 未登记的编号不得使用；`docs/` 下的蓝图/方案文档若出现 `NNN` 引用，**不具约束力**，与本表冲突时以本表为准。
> 建立动机：2026-11-09 系统评审（`docs/upgrade-v2/SDD-SYSTEMIC-REVIEW-2026-11-09.md` S-01/A-01）发现
> 同一组 `032–039` 在三处含义不同（蓝图 / 运行时模型 / 实际目录），且 `docs/` 不在 SDD 治理范围内，冲突不会被任何门禁拦下。

## 1. 编号登记（以目录存在为准）

| # | 目录 | 主题 | 状态 |
|---|---|---|---|
| 001 | `pipeline-engine` | 深度分析引擎（P0–P6 管线） | 已实现 |
| 002 | `agent-runtime` | Agent 运行时（部分实现） | 部分实现 |
| 003 | `platform-backend` | 平台后端与 API 网关 | 已实现 |
| 004 | `retrieval` | 跨模态检索子系统 | 已实现 |
| 005 | `command-center` | 视觉分析指挥中心前台 | 已实现 |
| 006 | `eval-and-scenario-packs` | 评测回归体系与场景包扩展 | **未实现**（宪法 VI 的死条款来源） |
| 007 | `accounts-and-model-profiles` | 账号、模型档案与用量台账 | 已实现 |
| 008 | `traffic-accident-quality` | 交通事故端到端识别质量 | 已实现（单段定性） |
| 009 | `recall-analysis` | 召回式识别与自主检索工作台 | 已实现 |
| 010 | `retrieval-space-view` | 检索空间视图 | 已实现 |
| 011 | `agentic-video-platform` | 统一入口与 Agent 编排（A0–A4） | 137/137 任务完成 |
| 012 | `video-deep-reasoning` | 视频深度推理（控制器 + 三元组） | 代码完成、真实评测未跑 |
| 013 | `vehicle-stop-statistics` | 交通流统计场景包 | 产品链路落地、GT 待标 |
| 014 | `zone-intrusion` | 区域闯入监测场景包 | 产品链路落地、GT 待标 |
| 015 | `skill-pack-studio` | 技能包 Studio | **仅 spec**（无 plan/tasks，未实现） |
| 016 | `video-agent-superpod` | 视频/大图并行分析 | 代码完成、真实评测部分 |
| 017 | `live-video-runtime` | 在线视频运行时 | 设计完成、代码未动；**2026-11-09 补执行模型与 VSS 三段**（见 `revisions/2026-11-09-online-execution-and-vss-three-stage.md`：新增 FR-059～070 / SC-023～028 / 四张在线表） |
| 021 | `observe-roi-focus` | 观察层 ROI 精看 | 已实现 |
| 022 | `eyes-tools` | 取证工具环 | 已实现 |
| 023 | `flow-canvas` | 技能包流程画布 | 已实现（无 plan.md） |
| 024 | `unified-react-loop` | 统一 ReAct 取证环 | 已实现（A2 场景） |
| 025 | `unified-entry-eval` | 统一入口与取证评测 | 已实现（窗口级 GT） |
| 026 | `scene-executable-plan` | 场景贯通与可执行计划 | 已实现 |
| 027 | `p2-readonly-tools` | P2 只读取证工具 | 已实现 |
| 028 | `open-exploration` | 开放问题自主探索 | 已实现 |
| 029 | `extension-contract` | 统一扩展契约与能力目录 | 契约落地、端到端未跑 |
| 030 | `scenario-playbook` | 场景 Playbook 与动态工作流 | 部分实现 |
| 031 | `adjudication-contract` | 裁决契约（三态 / 判据 / 分档） | 契约落地、准确率未验证 |
| 032 | `analyst-agent-core` | 勘查员内核（`InvestigationState` + 五转移） | **47 [X] + 49 [~]（已被 Const v1.4.0 + 043/046 吸收取代）+ 10 [ ] 开放 / 106**（含 `T068` `gap_scan.v1` 已归入 `046 T031`，详见 `032/tasks.md` 对账标记） |
| 033 | `agent-capability-system` | 能力系统（DI 判据 + 跨时五对象 + `dispatch-baseline.json`） | `plan`/`tasks`/`validation` 与指纹基线已补齐（`tasks` 151/156，余 5 项待真实 Gate） |

## 2. 作废与空缺

| 编号 | 处理 |
|---|---|
| **018 / 019 / 020** | **不存在**。017 曾把三者列为「前置」（事件 v5 字段、评测口径）→ 视为**未立项**，017 的前置条件改为「本 spec 自带最小口径」。 |
| **034 – 039** | **一律作废**（历史预留，曾同时被定义为「报告版式」「勘查循环」「身份层」「原语矩阵」「记忆引擎」「评测 v4」）。任何现有文档对这些编号的引用均无效。 |
| **040 起** | 按登记先后分配；未登记不得使用。规则：先在本表登记（写入主题）→ 再建目录；一次只登记一个；同一编号不得承载两个主题。 |

### 已登记的 040+ 

| # | 目录 | 主题 | 状态 |
|---|---|---|---|
| **040** | `film-narrative-index` | 电影叙事索引：镜头→场景→幕 + 角色簇/泳道 + 关系图 + build-query 双形态 | **规格完成**（45 FR / 15 SC + design） |
| 041 | `run-trace-single-source` | 单一追加式 TraceEvent 账本（对应宪法 XII） | **T001–T005、V31 与 `043` adapter 已实现；全量 `RunRecord` / `RunLog` cutover 待做** |
| **042** | `eval-external-anchor` | 外部锚点评测（TempCompass 冲突视频 + 单帧基线对照；**MINERVA 带人工 reasoning 轨迹的视频推理锚点**） | **`scripts/eval_anchor.py` 4 臂跑者与离线/隔离护卫已落地**（`T032` + `test_eval_anchor_runner.py`）；**真实网关 MINERVA 12 题实跑 `pending_real_gateway`**（本机 `var/panoptes.db` 无模型档案；见 `042/validation.md`） |
| **043** | `unified-investigation-session` | 统一调查会话：单一 ReAct 执行核、证据/覆盖正确性、复用恢复、长视频多源与独立评测 | **核心主链 + T170–T178/T180–T187 与 V30 已实现（156/187）**（已在 `046` 收口 `T186` `EntityRegistry` 8/8 全关键接线与 `T177` 单侧 95% Clopper-Pearson 统计门槛、`thresholds-v2.json` 重冻与 `pilot-20` `status="blocked"` 独立采标槽位）；**仍开放 T179、60 例盲测人类真值采标与真实网关回归**。唯一权威计数见 `specs/043-unified-investigation-session/tasks.md` 状态行 |
| **044** | `benchmark-vlx-harness` | 后台竞争结果对比与 Harness 成熟度评估：VLX-VR 外部基准适配、相似度/真实质量、规划与工具执行审计、报告专业性和遵从性；无前台、无生产执行入口 | **离线实现与验证完成（44/45）**：152 项测试、scoped Ruff、隔离与秘密扫描通过；真实外部调用在新凭证、endpoint、预算和素材批准前保持 BLOCKED |
| **045** | `dynamic-visual-harness` | 双翼动态视觉推理 Harness：Wing A 开放视觉感知原语（开放词汇/参考图指称、外观 ReID 候选、持握/交接归因、真实 GrabCut/诚实降级掩码） + Wing B `openjiuwen` Live 动态工作流 Rails（`TaskPlanningRail` / `TaskCompletionRail` / `SubagentRail` / `SkillUseRail` / `ContextEngine` + Visual Working Memory） | **双翼机制骨架与本地 HTTP `ReActAgent` 闭环验证完成**（Wing A 原语 + `cv2.grabCut` 真实分割与 `bbox_proxy.v1` 显式无效降级 + `openjiuwen` Live Rails 实改 Prompt/Steering/`ContextWindow` + 零伪造轨迹，详见 `specs/045-dynamic-visual-harness/validation.md`）；`open_referring`/`open_reid` 默认未挂载外部权重时诚实报不可用；`V32` 保持预留未占用；**真实大模型网关对照消融（含原始轨迹/媒体哈希/失败尝试）与独立 GT 评测待跑，不得作达标宣称** |
| **046** | `dossier-reducer-closure` | 动态案卷状态归约与通用视频推理闭环（收口 042/043/045：在线 Wing A 与检索工具接线、覆盖投影真相、案卷身份与 `QuestionGraph`、有界 `dossier_view`、确定性 Reducer 与 `T186` 实体台账、环内 `claim.propose`、去偏复核、`042` 对照跑者与前端案卷工作台接线） | **47/48 已实现并验证（`T001–T032, T034–T048`）**；**`T033` `pending_real_gateway`**（离线/契约/反事实/多源/`O(ΔN)`/SigLIP2 E2E/零改核双域/`8/8` 接线与 `T045–T047` 前端案卷抽屉+运行时错误透明已通过；真实 12 题网关基准与 Playwright 浏览器冒烟待环境完备；见 `046/validation.md`） |
| **047** | `long-video-tiered-context` | 通用长视频唯一时基、分层上下文引擎、产物固化复用与纠错自进化底座（按宪法 v1.5.0：MP4/MPEG-PS 归一化与三源 `TimeBase`、接通 `LongVideoCatalog` 与 `stitch_stage`、L0–L4 五级上下文权威与视觉逐出、截尾/增量重算、审批门控 `SkillCard` 场景相似度进化） | **规格与设计完成（待执行）**（`V33` 分配） |
| **048** | `station-passenger-analytics` | 车站站台/闸机精细客流分析场景包（按宪法 v1.5.0 VII/X 零改核接入 `047`：A/B 双区门波次切分与上下车状态转移计数、含左/右截尾的中位数/P90/均值等待时长分布、轨道级 `male/female/undeterminable` 三态属性与隐私门控、标清 704×576 坐姿行人适配、四证据被动滞留判定与独立人类 GT 评测） | **规格与设计中**（复用 `V15/V25/V30/V33`，不新增迁移槽） |

> **为什么不再"预留"**：预留是这次冲突的根因。未落目录的编号不进本表，最多在需求池里写成文字标题。

## 3. 术语注册表（规范来源 / 允许别名 / 禁止的第二套）

| 概念 | 规范取值 | 规范来源 | 允许别名 | 禁止 |
|---|---|---|---|---|
| 结论三态 | `confirmed` / `suspected` / `unreviewed` | 032 | 已确认 / 疑似 / 未复核 | 第四条状态 |
| 复核裁决 | `supported` / `unsupported` / `undecidable` | 033 | 支持 / 不支持 / 无法判定 | `unreviewed`（那是结论态，不是裁决态） |
| 场景包裁决（031） | `confirmed` / `rejected` / `unreviewed` | 031 | 确认 / 否决 / 未复核 | 与复核裁决混用 |
| 卡片处理状态（040） | `ok` / `parse_failed` / `unreviewed` / `low_evidence` / `degraded_skipped` | 040 spec FR-023 / plan | 有卡 / 解析失败 / 两次重试仍失败 / 证据不足 / 预算降级跳过 | 把这五值当**结论三态**用；`unreviewed` 在这里是"卡片处理"义（=两次解析失败），与结论态的"未复核"不是一回事 |
| 在线证据状态（017） | `suspected` / `confirmed` / `refuted` / `verification-failed` | 017 spec FR-060 | 疑似 / 已确认 / 已否决 / 复核失败 | 把它当**裁决**词用；`verdict` 列只准 031 三值 |
| 017→031 派生映射 | `confirmed→confirmed`；`rejected→refuted`；`unreviewed` 无原因→`suspected`；`unreviewed` 有 `reason`→`verification-failed` | 017 spec FR-060 / SC-028 | — | 反向派生（用 evidence_state 反推 verdict）；`verdict` 里出现 `suspected`/`refuted` |
| 覆盖分区（秒级） | 四分区：已细看 / 仅索引 / 未看 / 取证失败 | 032 | — | 三分区、五分区 |
| 覆盖分区（033 扩） | 六分区：视觉细看 / 已测量 / 仅索引 / 抽样 / 未看 / 取证失败 | 033 | — | 再拆第七类；把抽样并入细看 |
| 原语数量 | **13**（12 既有 + `trace` 复合） | 032 修订记录（2026-11-09） | — | 说"12"却用 13；新增第 14 个而不登记 |
| 指纹项 | **七项**：内容哈希 / 时间基准 / 索引 / 判据 / 模型档位 / 工具版本 / 提示词版本 | 033 | — | 六项（漏提示词）或八项 |
| WorkingSet | 043 会话级可恢复工作状态：TaskContract / QuestionGraph / EntityGraph / HypothesisSet / EvidenceGraph ref / CoverageCube / BudgetLedger / DeliveryState | 043 | 工作状态快照 | 旧 InvestigationState、聊天文本或多个子 run 各自成为权威；第二份平行计数 |
| TraceRef | 指向 041 唯一追加 Trace 的游标；空引用表示 `trace_upstream_unavailable/legacy_unmigrated` | 041/043 | 轨迹游标 | 在 043 新建事件表；把空引用当作有效新会话游标 |
| 评测执行协议 | `fresh_independent` / `longitudinal_memory` / `non_independent_regression` | 043 FR-004/005/062 | fresh / longitudinal / regression | longitudinal 混入 fresh 认证；预存案例级索引进 fresh；第四协议值 |
| HistoryManifest | longitudinal 的真实历史清单：origin run/attempt/task、artifact/hash、七项指纹、answer_like、gold 隔离、审批与撤回 | 043 | 历史清单 | 把系统自产历史当 gold；无 provenance 的“真实历史”；`answer_like=true` 仍标 fresh |
| B0 mutation 集合 | `b0-mutations-v1` = **24/24**（历史不变）；`b0-mutations-v2` = **32/32**（追加 M25–M32）；后续只增不减且全部符合预期 | 043 SC-001 | B0 信任门 | 用 v2 修改 v1 数量/预期；删除旧 mutation 让门变宽 |
| SourceFrameLocator | raw PTS/tick/time base、presentation/decode 顺序、源起始偏移、规范化媒体时间、decode/seek、clock_source、estimated 与 boundary_eligible | 043 FR-085 | 源帧定位 | 用未验证 `frame_no/fps` 冒充实测边界；把 raw PTS 强行当规范化秒 |
| 动作生命周期 | `candidate` / `ongoing` / `completed` / `interrupted` / `undeterminable`；与 Claim 三态、Coverage、QuestionNode 正交 | 043 FR-087 | activity_status | 用 confirmed/suspected/unreviewed 表示动作；由后态/接触/尝试自动完成或成功 |
| 时间分段结果状态 | `resolved` / `other` / `content_undeterminable` / `observation_unavailable` | 043 FR-088 | resolution_status | other 吸收未知；采样/视觉/Provider 失败冒充内容无法判断；unknown 当低置信 other |
| Provider 准入门 | `draft` / `disabled` / `evaluation_only` / `active` / `withdrawn`；evaluation_only 仅安全门通过、质量门 pending 的沙箱对照 | 043 FR-089 | Provider 状态 | evaluation_only 冒充生产 active/certified；real Provider 混入同模型简单基线 max |
| 外部基准适配器 | 仅在后台评测中调用外部竞品并保存可评分结果的适配器；不是生产 Provider，不参与 Agent 规划、工具执行或裁决 | 044 | 外部对照臂 / benchmark adapter | 注册为生产模型档案或聊天工具；竞品输出当 gold；另建第二执行循环 |
| Harness 审计结论 | `pass` / `fail` / `not_run`；每项必须带真实轨迹或产物证据，`not_run` 不得折算为 pass 或 0 分 | 044 | 机制审计状态 | 用 fixture 覆盖真实质量；用测试数量宣称成熟；隐藏未执行项 |
| 评测协议代际 | 当前 `043-evaluation-protocol@2` + `thresholds-v2`；v1 仅历史，配置/成本/成绩不混报 | 043 R26/R27 | v2 评测协议 | 名称同为 test_general_30 就宣称同一题集；fresh 使用 no_memory |
| 重复观察 | 探索性同区间同工具重复拒绝；`purpose=verify/fill_gap` 可有新证据目的地重看并单列成本 | 宪法 M-3、043 M-03a | 复核重看 / 补缺重看 | 以“复核”为名机械重复；一律禁止或一律允许 |
| 合并态 | `agree` / `conflict` / `insufficient_evidence` | 033 | 一致 / 冲突 / 缺证据 | `denied`（claim 词，不得用于合并） |
| 证据等级 | 视觉细看（≥0.5 fps）/ 已测量（≥2 fps）/ 抽样 | 033 | — | "看过"这类无等级的词 |
| 否定措辞 | 视觉未见异常 / 测量未见异常 / 抽样未发现 | 033 | — | 抽样段说"没有" |

**冲突处理**：本表与任何 spec 冲突时，以本表为准并开修订记录；本表本身变更需在此留一行变更日志。

## 4. 技术债登记（被评审指出、尚未修复）

| # | 债 | 证据 | 影响 | 处置 |
|---|---|---|---|---|
| D-1 | 引用"可访问率"是硬编码 `True` | `agent/reasoning/citations.py:17` | `citation_rate` 同义反复，评测失真 | 改真解析（`store.validate_citations` + 时间区间判定） |
| D-2 | 032 无 `revisions/`，而 033 FR-111 要求先修订 | `specs/032-analyst-agent-core/`（无该目录） | 033 被自己锁住 | **已补**：`revisions/2026-11-09-primitive-13-and-claim-triplet.md` |
| D-3 | 一张表承载四套运行记录；`run_record.steps` 由调用方传入 | `agent/run_record.py:46`；评审 D-06 | 前端可能展示"计划"而非"做过什么" | 待立项：单一追加式 `TraceEvent` 账本 |
| D-4 | 力场：`scan` 把整段记为已看 | `agent/tools/_pixels.py:97-101` | 长视频"合法地说没有" | 033 FR-102–107 已定义，待实现 |
| D-5 | **许可红线**：EGAgent（CC-BY-NC 4.0）、StoryTeller（CC BY-NC-SA 4.0）、VideoDeepResearch（未声明）**代码不得进商用产品** | `docs/upgrade-v2/BENCHMARK-LANDSCAPE.md` §3.2 | 直接复制会带来许可风险 | 只允许"读源码→按本仓规范重写"并在 PR 注明参考；代码/权重不入库 |
| D-8 | **所有准确率数字都来自自产 GT**：`dr_v1` 60 题 56 题期望拒答；`citation_rate` 的 `accessible` 硬编码 `True`；窗口级 GT 的 gold 取自平台报告 | `eval/dr_v1.yaml`、`agent/reasoning/citations.py:17`、`specs/025/gt.json` | 改进无法证伪；对外无法举证 | 042 装外部锚点（TempCompass，已核实可下载）；citation 改真解析属 M-4 |
| D-7 | 许可分级待落代码：白名单需覆盖 CC-BY-NC / 无声明 / MIT / Apache-2.0 四类 | `docs/architecture.md:200`（`perception/manifest.py` 白名单） | 外部模型/仓库引入时无统一判定 | 按 `BENCHMARK-LANDSCAPE.md` §8.5 的分级表补 `license_blocked` 规则 |
| D-6 | 电影场景缺音频通道 | 033 `search_speech` = missing | 叙事质量天花板 | 需 ASR 权重或 srt；首版产物必须声明"无音频通道" |
| D-9 | **`evidence_rate` 是同义反复**：`transitions.answer()` 强制 claim 必带 evidence，无 error 时该值恒为 100% | `src/panoptes/agent/loop/transitions.py:254`（`evidence_required` 闸门，无证据直接 `ValueError`；**不是** `agent/reasoning/transitions.py`，那个路径不存在） | 它测的是"运行有没有崩"，不是证据质量；与 D-1/D-8 同类 | 042 报告中降级为"回答契约的强制属性"并加脚注，不得当准确率指标；真指标待补（独立人工标注 or 外部锚点分维度） |

> 本表只在"有证据 + 有处置"时登记；口头风险不进表。

## 4.1 迁移版本台账（`src/panoptes/platform/migrations.py` 的 `_record` 为唯一事实源）

> **为什么单独登记**：2026-11-09 写 017 的 V20 四表时，V20 早已被 029 的 `pack_installations` 占用；
> 同时 040 的 plan 写了 V23。两处都会在实现时撞车并产生"要么改号、要么改别人的迁移"的局面。
> **规则：写 plan/tasks 前先查本表；号段一旦分配，不得复用。**

| 版本 | 内容 | 归属 |
|---|---|---|
| 1–9 | baseline → storage/leases → agent runs → retrieval → space → agent core → alert feedback → camera meta → edge conflicts | 001–011 |
| 10–12 | 扩展登记 → 边缘离线补传 → 包灰度 | 003/011 |
| 13 | `temporal_segments` / `memory_summaries` / `negative_findings` | 012 |
| 14 | 可恢复推理事件 / 答复快照 / 制品 / 反馈 | 012 |
| 15 | 区域入侵：区域预设 + 任务参数 | 014 |
| 16 | superpod：run 索引 / worker 登记 / 基线 | 016 |
| 17 | 图像分析：`media_kind` + 栅格元数据 | 016 |
| **18–19** | **未占用**（曾为 017 预留，实际未落地） | — |
| 20 | `pack_installations` + `extension.superseded_by` | 029 |
| 21 | playbook：版本/live/harness/数据集/评测/审计 + `recipe_runs` 增列 | 030 |
| 22 | 调查环：7 表 + `observations.thought/action/superseded_by` | 032 |
| **23** | **已分配未实现**：`live_candidates` / `live_verifications` / **`live_alert_state`** / `live_runtime_metrics` | **017** |
| **24** | **已实现（2026-11-10）**：`film_shots` / `film_scenes` / `film_characters` / `film_appearances` / `entity_relations` / `film_indexes` + 8 索引 | **040** |
| **25–29** | 时基/空间、调查作业、会话接续、记忆撤回、问题级 EvidenceUnit | **032/033（已实现）** |
| **30** | **已实现（043 T012）**：InvestigationSession 工作状态、问题/假设/证据图与交付状态（只增、可逆；Trace 仍归 041） | **043（已实现）** |
| **31** | TraceEvent envelope 加法扩列、`agent_trace_heads` 原子游标与 runtime 唯一索引；旧行保持 NULL/只读 | **041（T003 已实现）** |
| **32** | **预留（按需）**：`045 dynamic-visual-harness` 视觉工作记忆 / 外观特征 / Rails 持久化扩列（暂未定表结构；下一可用号） | **045（预留）** |
| **33** | **已分配（设计中）**：`long_video_spine_nodes` / `learning_candidates`（持久化审批进化队列）/ `scene_skill_bindings`（场景视觉指纹匹配绑定）/ `correction_invalidations`（纠错因果重算审计） | **047（规划中）** |

- 下一个可用号：**V34**（`V32` 维持预留给 `045` 按需使用；`V33` 分配给 `047`；实装时仍以 `_needs(db, N)` 幂等执行）。
- 042 明确**不建表、不迁移**（`run_once(db=None)`），不占号段。
- **2026-11-10 起，版本号之间不再有隐性顺序依赖**：迁移守卫从 `_version(db) < N`
  （`MAX(version)` 水位线）改为 `_needs(db, N)`（该 version 行是否存在）。
  原因：本仓是"规格先占号、后实现"，谁先 ship 谁把水位顶高，后写的低号块就永不执行，
  表现为"库显示已是最新、表却不存在"。改后晚到的 V23 会照常补跑。
  见 `tests/unit/test_migrations_version_ledger.py`。**这条也意味着：占号不必按实现顺序，
  但 `_record` 的号段仍不得复用。**

## 5. 变更日志

| 日期 | 变更 |
|---|---|
| 2026-11-17 | **045 `/speckit-tasks` 完成（45 项） + 043 真实网关 `different_model` 四层独立复核全绿验证**：① 产出 `specs/045-dynamic-visual-harness/tasks.md`（共 45 项任务，按 Setup → Foundational → Wing A US1–US3 → Wing B US5 `VisualWorkingMemory` → Wing B US4 `openjiuwen` Rails → Phase 8 三臂消融评测组织，附 FR-001～015 与 SC-001～006 可追溯矩阵）。② 修复三处真实网关复核与 Trace 细节：`agent_runtime._session_outcome` 剔除 `result.working_set.coverage_cube` 内重复嵌套的 `source_observations`（消除 `detect_window` 触发 041 Trace `depth > 12` 拒绝）；`llm/client.py` 对拒绝 `thinking={"type":"disabled"}`（错误码 1210）的模型自动切换 `reasoning_effort="low"`；`verifier_judge.py` 在多模态复核中一并附入同轮非图像工具摘要并将 `max_tokens` 放宽至 2400、`max_retries=2`。③ 在 `var/acceptance/platform.db` 配置 `fast_model="deepseek-v4.1-flash"`、`strong_model="glm-5.3-flash"` 实跑 `inv_e3d692f48f841d6f45f3a30c`（`run_ad9a6f28cfc7657358d7f131`），24 帧多模态独立复核（`8,074 in / 311 out tokens, 14.59s`）四层全部达成 **`performed / supported`**（`basis="different_model"`，`status="independent"`），产出 `body_eligible_claims=1`（`clm_e3d692f48f841d6f45f3a30c_0_r2`）、`citation_supports=["supported"]`、`budget_balance_state="closed"`、`stop_status="partial"`。 |
| 2026-11-17 | **043 真实模型网关多模态复核闭环修复 + 045 `/speckit-plan` 完成**：① 打通 `043` 多窗口/多工具协同到 `verifier_judge` 真实 24 帧多模态复核闭环——`loop/runtime.py` 抽提共享无冲突单调 `synthesized_source_frames`（解决多窗口 `presentation_index` 碰撞导致的 `frame_time_mismatch`）；`agent_runtime.py` 为 `detect`/`track`/`measurement` 补齐 `source_frame`、型化 `CoverageObservation(partition="indexed")` 与图谱/本机工具成本核算；`graph_builder.py` 将失败中间观察仅保留审计而不污染合法 Claim `CitationLocator`；`verify.py` `_parse_judge_response` 兼容 markdown JSON fence。在 `var/acceptance/platform.db` 实跑 `inv_b5e771adb256e287cb8fc052` 触发真实 24 帧视觉裁决（`formal=supported`、`content=supported`、`reasoning=supported`、`budget_balance_state=closed`，因档案 `fast==strong` 诚实保持 `independent=unsupported`/`same_model_same_context`）。② 完成 **045 `dynamic-visual-harness`** `/speckit-plan`（`research.md`、`data-model.md`、`contracts/wing-a-primitives.schema.json`、`contracts/wing-b-rails.schema.json`、`plan.md`、`quickstart.md`），代码未动、V32 维持按需预留。 |
| 2026-11-17 | **043 P0 接线与 SDD 治理对账 + 登记 045**：① `043` **T172/T174/T187** 实现并完成机制/集成验证（四层独立像素复核接入 `SessionRuntimeAdapter`/`graph_builder`/`agent_runtime`，摘除 `xfail`；`indexed` 禁止抵消语义复用；`detect_window` 解除 COCO-80 交通 6 类锁；`core.py#L2440` 收窄至 `status == "answered"` 才落 `EvidenceUnit`；`check_session_architecture.py` 支持无 `git-lfs` 排除 `.gitattributes` LFS 路径保持 `HEAD` 提交树指纹）；② 同步 `033`/`041`/`042`/`043`/`V30` 状态，迁移 `042` 至 `InvestigationSession` / Const v1.4.0，补 `032/tasks.md` 吸收标记，更新宪法 M-4/M-5/M-7 与 `session/README.md`；③ 正式登记 **045 `dynamic-visual-harness`**（开放视觉感知原语 + `openjiuwen` 动态工作流 Rails 与 Visual Working Memory）并新建 `specs/045-dynamic-visual-harness/spec.md`（预留 V32，代码未动）。 |
| 2026-11-17 | 登记 **044 `benchmark-vlx-harness`**：独立后台竞争结果对比与 Harness 成熟度评估；明确外部基准适配器不是生产 Provider，审计结论只使用 `pass/fail/not_run`。首版只接 VLX-VR，无前台和生产入口；真实调用需新凭证、endpoint、成本与素材批准。 |
| 2026-11-17 | **044 离线实现与验证完成（44/45）**：相似度、043 配对质量、九维 Harness 审计、报告盲评、SSE/stop、临时外发与 quarantine、L0 预检全部落地；152 项测试、scoped Ruff、隔离与秘密扫描通过。T044 真实回归继续 BLOCKED，未使用聊天中暴露的令牌，不宣称真实接入、双方优势或 Harness 成熟认证。 |
| 2026-11-16 | **041 T003–T005 基础实现**：登记并实现 V31 `agent_run_events` 12 个加法列、`agent_trace_heads` 与 runtime partial unique indexes；旧 `reasoning.run_event@1` 行和接口保持原行为。新增唯一 `append_trace_event` writer（schema/语义/递归安全、canonical request 幂等、head 同事务、因果/状态机、任意长度 parent 环与断链拒绝）及 tenant+user reader、`after_seq`、TraceRef 和只读投影；跨属主/不存在同形 `trace_not_found`。未改 RunRecord/RunLog/agent_api，后续 T006+ 与 043 联测仍未完成。T001–T005 已由 lead 复核并勾选：组合回归 116 passed，离线门 8/8 合法、7/7 非法，lint/diff 检查通过。 |
| 2026-11-16 | **043 通用时间分段充分性修订**：登记 SourceFrameLocator、动作五态、时间分段四态、Provider evaluation_only、B0 v2=32/32 与评测协议 v2；新增 T166–T169，FR/SC 调整为 91/27。原 80 例尚未采集，v2 收紧多段/五类反例配额、54 例双标和七注册基线；fresh/longitudinal 有效臂分离，source_group_id 同时用于 split/bootstrap，v1/v2 不混报。仅 SDD/离线契约，生产 T009+ 未启动。 |
| 2026-11-16 | **041 最小 SDD 建立**：`run-trace-single-source` 现有 spec/plan/21 项后续任务、TraceEvent Schema 与 8 合法/7 非法实例；离线验证 8/8、7/7 通过。状态改为“最小 SDD/契约完成，writer 未实现”；043 T003 可关闭，043 T009 仍被产品 writer/迁移/并发与迟到联测阻塞。本文档任务不占迁移号，下一候选仍为 V31。 |
| 2026-11-16 | 043 G0 对账：登记 WorkingSet、TraceRef、三种评测执行协议、HistoryManifest、B0=24/24 与重复观察 `verify/fill_gap` 裁定；032 任务计数核为 **46/106**；T132 的 V25–V30/V31 登记状态已解决，T142 的 032/033 前置链接改为逐项对账。V30 仅完成设计评审，未实现；T005 当前 parity 仍为 BLOCKED。 |
| 2026-11-16 | 登记 **043 `unified-investigation-session`**：依据 2026-11-16 深度审计，将唯一执行核、正确停止/覆盖、EvidenceGraph、复用恢复、长视频多源和独立评测收敛为一个 SDD 特性；明确复用 **041 Trace** 与 **042 外部锚点**，不新建第二套账本/评测框架；补登 033 已实现的 V25–V29，并给 043 分配 **V30（规划未实现）**，下一个可用号为 V31。 |
| 2026-11-09 | 初版：登记 001–033；宣布 018–020 未立项、034–039 作废；建立术语表与技术债表；补 032 修订记录 |
| 2026-11-10 | **迁移守卫语义修复**：20 个块由 `_version(db) < N` 改为 `_needs(db, N)`，消除"先 ship 高号 → 低号永不执行"的静默缺表风险；新增 `tests/unit/test_migrations_version_ledger.py`（4 条）。<br>**040 Setup 落地**：T001（平台级开关 `film_enabled` / `film_budget_calls` / `film_budget_wall_min` + 领域阈值禁入断言）、T003（`scenario/packs/film_index.py` 唯一阈值源、`scenario/schema.py` 增 `FilmIndexSpec` 与 film 模式校验、`packs/contract.py` `AnalysisMode` 增 `film` 并放宽空事件清单、`manifests._analysis_mode` 显式映射、`build_all_report()` 单包隔离）、T004（`FLOW_STAGE_ORDER["film"]` 七阶段）→ 040 完成 4/64。<br>**内置包 6→7**（`film_index`），`pack-manifest*.schema.json` 重新导出；`test_all_six_builtin_packs_convert` 更正为 7。<br>**新增真实语料登记**：`eval/film_corpus.yaml` + `scripts/scan_film_corpus.py`（27 部 / 46.23h / 18.30GB，实测；**发现 3 部容器时长≠视频流时长**：一江春水 192.2s、刘三姐 54.0s、林则徐 3.6s → 确认 `t→frame_no` 只能用流时长）；字幕轨仍为 **27/27 = 0** |
| 2026-11-09（晚） | 补 **§4.1 迁移版本台账**（V1–V24 归属；V18/V19 未占用；V23→017、V24→040，下一个 V25）；记 **D-9**（`evidence_rate` 同义反复）；040/042 的 plan.md + tasks.md 落地（64 + 41 条任务）；<br>017 tasks 重做为 **145 条**（116→145，含 Phase 2B 执行模型 10 条、复核队列/背压 9 条、运行指标 3 条、文档与门禁 7 条）；<br>**纠错**：017 原写的 V20 与 029 的 `pack_installations` 冲突 → 改 **V23**；040 原写 V23 → 改 **V24**；040/042 spec 里引用的「宪法 X」标注为**草案未生效** |
| 2026-11-09（深夜，/speckit-analyze 修复） | 按分析结论修四批：**040**（T001 移除领域阈值→宪法 VII；T003 补 `packs/contract.py`/`packs/builtin/manifests.py`，film 包原会被 `PackManifestV2` 拒绝）；**017**（表名统一到 data-model：`camera_configs`/`camera_states`/`tracklets`/`cost_ledger`/`sync_queue`，告警状态表定名 **`live_alert_state`** 以避开平台 `alerts`；data-model 补 `live_observations`/`coverage_gaps` DDL）；**017 词表**（`verdict` 只准 031 三值、`evidence_state` 四值由 verdict+reason 派生，映射登记于 §3）；**042**（SC-001 拆 replay/真实重跑两条口径；0/5 前提句加括注） |
| 2026-11-09（深夜，素材打通） | **040 M0 素材门槛达成**：新增 `scripts/fetch_film.py`（许可白名单硬门：只准 CC-BY/CC-BY-SA/CC0/PD；md5 + ffprobe + PROVENANCE 留证；断点续传）；入库 `var/films/sintel_2010_720p/`（**888.03 s / 1280×544 / CC BY 3.0 / md5 与官方一致 / 97 个场景切点**）与 `var/films/big_buck_bunny_320/`（596.46 s 冒烟片，**差 3.5 s 未达 10 分钟，只作冒烟**）；网络实测：archive.org 与 upload.wikimedia.org 不可达，仅 download.blender.org 可用（≈2.5 MB/s）——这就是 T059 门槛从 ≥30 min 下调到 ≥10 min 的**证据**。**2 小时长片与 FR-042 的 90 min 预算仍未实测** |
| 2026-11-10（第 2 批） | **040 进入实现**：V24 六表 + 8 索引落地（T006，5 个 CHECK 实测拦截亲缘关系与非法 `card_status`）；`src/panoptes/film/store.py` 落地（T007，9 条隔离/不变量测试）；`src/panoptes/film/probe.py` 落地视觉流时长探测 + 镜头切分 bootstrap（T008 部分，frames 未做）。**新增实测证据**：小城之春 1948（5565.28s / 25fps / 852×480，hash `bd97cba2c58d…`）固定阈值 0.3 只切出 **75 个镜头**（中位 13.5s，最长 1408s≈23 分钟），同段 5 分钟窗口阈值 0.2 / 0.1 分别切出 11 / 14 刀 → **固定阈值欠切，交付必须走 T018 的自适应阈值**；全片 ffmpeg 扫描耗时 **23.9s**（160 宽缩放）。040 进度 **6/64** |
| 2026-11-10（第 3 批） | **镜头切分进入自适应**：`src/panoptes/film/shot_split.py`（一次解码拿全片逐帧场景分 → 中位数×k 夹包签发区间 → 硬切/渐变分离 → 闪白并刀）。实测小城之春 1948：**229 刀**（固定 0.3 只有 75 刀、最长一段 23 分钟），逐帧场景分中位数 0.00182、阈值落在下限 0.06，全片 139,132 帧扫描 **19.2s**。**阈值参数从模块搬回场景包** `film_index.py` + `FilmIndexSpec`（`shot_score_floor/ceiling/min_gap_s/gradual_min_frames/gradual_floor_ratio`），模块内不留任何数字（宪法 VII）。新增 `specs/040-film-narrative-index/validation.md` 只记实测项；T018 标 `[~]` 部分完成（未做 signals/ssim 复算与相邻镜头合并兜底）。040 进度 **6 完成 / 1 部分 / 57 未动** |
| 2026-11-10（第 4 批） | **040 打通免费信号全链路**：`film/frames.py`（每镜头关键帧/窗口证据帧）、`film/scene_index.py`（贪心合并 + 自适应交叠分位点 + `merge_reasons` + 写 `temporal_segments(level=scene)`）、`film/build.py`（decode→shots→keyframes→scenes→落库→覆盖/成本）。实测小城之春 1948 全片 **46.2s / 零 token**：229 镜头 → **177 场景**，镜头归属 229/229，`film_indexes` 一行落 coverage+cost。**再推翻一个绝对阈值**：相邻镜头直方图交叠实测中位 0.729、最大 0.899，`scene_similarity_min=0.92` 导致 **0 次合并** → 改为 `scene_merge_quantile` + `scene_similarity_floor/ceiling`（包签发）。`temporal_segments.LEVELS` 追加 `scene`/`act`（纯加法）。040 进度 **6 完成 / 4 部分 / 54 未动** |
| 2026-11-10（第 5 批） | **角色与产物落地（零 token，真实模型）**：`film/characters.py`（YOLOX person → 外扩裁片 → `omni_v1` 嵌入 → 双条件增量聚类 → `角色NN·外观` 命名，不产 男N/女N） + `film/render/scene_table.py`（csv/md/html 同源，自包含、双语、无音频横幅）。实测小城之春全片 **158.8s**：298 裁片 → **7 角色簇**（74/45/35/12/9/5/5，185 归属 / 100 低证据），105/177 场景有在场角色，`CO_OCCURS` 首边 weight=12；产物 `var/tasks/film_xcw/{scenes.csv,scenes.md,scenes.html}`。**已知缺陷**：该片低饱和，7 个标签中 5 个为「偏暗/中间调中性色上衣」——确定性但不具区分度；无 GT，不得把簇数 7 当真实角色数。040 进度 **7 完成 / 7 部分 / 50 未动** |
| 2026-11-10（第 6 批） | **场景卡打通真实网关（唯一重型成本）**：`film/cards.py` + `scripts/film_cards.py`。小城之春 177 场景 **ok 177 / 失败 0**，**63,941 in + 11,656 out token**，墙钟 **253 s**，单次 1.1–2.6 s；禁字段/坏 JSON/截断一律 `parse_failed` 且不填默认值（14 条单测）。产物重渲染：`scenes.csv` 34.3KB / `scenes.md` 35.9KB / `scenes.html` 69.0KB，**177 场景全部有地点与动作**。**首次可算 2 小时片成本（外推非实测）**：≈8–10 万 token / 6–8 分钟。**偏离**：每场景只送 1 帧（单镜头场景取帧退化），未达 FR-019 的 3–6 帧。040 进度 **7 完成 / 8 部分 / 49 未动** |
| 2026-11-10（第 7 批） | **场景卡取帧修正并重跑**：`frames.scene_frame_paths`（镜头 ≥3 用关键帧，否则场景窗内均匀抽 4 帧）。小城之春全片 **ok 177 / 失败 0**，成本从单帧版 63,941 in 升到 **157,353 in + 14,271 out token**，墙钟 **356.5s**；2 小时片外推修正为 **≈18–20 万输入 token / 8–10 分钟**（外推非实测）。040 进度 **7 完成 / 8 部分 / 49 未动** |
| 2026-11-10（第 8 批） | **幕聚类落地（零 token）**：`film/acts.py`。**k-means 被实测否决**——无连续性约束会产生穿插的幕（第 1 幕 0–2709s / 第 2 幕 42–2605s，无结构意义），改用连续性约束 DP 分段 + `min_len` 下限，小城之春得 **9 幕 / 177 场景全归属 / 每幕 ≥7 场景**。新增 `tests/unit/film/test_acts.py`（7 条，钉死「幕必须连续」与「同输入同输出」）。040 进度 **7 完成 / 9 部分 / 48 未动** |
| 2026-11-10（第 9 批） | **幕的物理树与标题收尾**：`temporal_segments(level=act)` 9 段 + **177/177 场景 `parent_id` 回填**（FR-010 树完成）；幕标题 1 次调用 **2112 in / 94 out token / 2.13s**，9 条标题只描述可见内容（无动机判断），产物 `act_titles.json`。修正 `segment_id` 必须带视频令牌（否则跨片撞主键）。040 进度 **7 完成 / 9 部分 / 48 未动** |
| 2026-11-10（第 10 批） | **2 小时片首次全链路实测（FR-042 首次有数）**：青春之歌 1959（9417.88s / 852×480 / clean）。648 镜头（624 硬切 + 23 渐变，最长 132s）→ **483 场景** → **19 角色簇**（199 低证据）→ **9 幕**，归属 648/648 与 483/483。成本：卡片 **429,387 in + 40,952 out**、幕标题 2,198/112，合计 **≈47.3 万 token / ≈26.5 分钟模型侧**；角色阶段 476s 占 65% 时间。**远低于 90 分钟预算**，但只是**单例实测**（一部片、一次运行，无重跑与跨片对照）。040 进度 **7 完成 / 9 部分 / 48 未动** |
| 2026-11-10（第 11 批） | **原型开始接真实产物**：新增 `scripts/film_workbench_payload.py`（`film-workbench@1` 契约：coverage/cost/acts/scenes/characters/relations + `honesty` 块，`ground_truth=none`、`accuracy_claim=false`）。导出 `docs/upgrade-v2/prototypes/data/film-qczg.json`（483 场景/19 角色/9 幕/58 边，346KB）与 `film-xcw.json`（177/7/9/13，121KB）。原型末尾追加只做「加载 + 显示真实数字条 + 改徽标」的脚本，**不替换六个演示场景**，其余仍标 DEMO FIXTURE；数据边界写在 `prototypes/data/README.md`。040 进度 **7 完成 / 9 部分 / 48 未动** |
| 2026-11-10（第 12 批） | **真实产物页**：`scripts/render_film_page.py` 生成 `prototypes/film-index.html`（191KB，**483 行场景表** + 9 幕 + 19 角色 + 12 条关系 + 6 个实测 KPI + 诚实页眉页脚）；原型真实数字条加「查看真实场景表 →」链接。原型内部六图层仍为 DEMO FIXTURE，未宣称联动已通。040 进度 **7 完成 / 9 部分 / 48 未动** |
| 2026-11-10（第 13 批） | **原型可打开真实产物**：真实数字条加「打开真实场景表 →」，点击在原型之上盖全屏面板（iframe → `film-index.html`），Esc 关闭；两个 `<script>` 块 `new Function` 语法校验通过。原型内部六图层仍未替换，标注不变。040 进度 **7 完成 / 9 部分 / 48 未动** |
| 2026-11-10（第 14 批） | **040 API 与 CLI 落地**：`platform/film_api.py`（POST/GET/cancel 三端点，幂等键=内容哈希+配置指纹，跨租户同形 404，`film_enabled=false` → 422 `capability_gap`）+ `film/params.py`（阈值映射，守住宪法 VII 的守卫测试）+ `panoptes film build|show`。新增 10 条契约 + 17 条载荷单测；`ruff check src tests` 通过、`pytest tests/unit` 1385 passed、整包 contract 308 passed。**已知边界**：cancel 只标记不中断；对象存储片源 422；成功路径无自动化 E2E；BUILD 仍零 token 链路。040 进度 **7 完成 / 11 部分 / 46 未动** |
| 2026-11-10（第 15 批） | **三类关系边齐备 + 取消真中断**：`build.py` 增 `same_shot_rows`/`adjacent_rows`/`relation_rows`，沿用证据硬门槛（逐帧落地校验、相对 var/、无证据不写并分类型计数）。实测 xcw **28 = 13/11/4**、qczg **125 = 58/46/21**，证据帧 71/320 张全部可落地、落地失败 0；重建脚本幂等。取消改协作检查（阶段边界 + 每 50 镜头），区分「请求受理」与「真停」，`status=failed + reason=cancelled_by_user`（DDL 无 cancelled）。`pytest tests/unit` 1417 passed、contract 12 passed、eval 门禁 exit 0（sha256 两次一致）。040 进度 **8 完成 / 13 部分 / 43 未动** |
| 2026-11-10（第 16 批） | **场景表产物补全（T025 完成）**：`render_scene_table_full` 增量产出四项——证据帧折叠（内联 base64，超 8 MiB 自动转相对路径）/ 指纹脚注（fingerprint+index_id+coverage_updated_at+置信口径）/ zh-en 两份独立单语页（缺译写 `not available`）/ `scenes.json`。旧入口签名与产物未变。实测 xcw 177 场景（zh 3.10MB、en 3.11MB、json 159KB）、qczg 483 场景（zh 556KB、en 571KB、json 482KB，缩略改相对路径）；六文件两次渲染 SHA-256 全等。`pytest tests/unit` 1426 passed。**性能债**：API GET 每次重渲染约 1.6–6.4 MB，未测延迟。040 进度 **9 完成 / 12 部分 / 43 未动** |
| 2026-11-10（第 17 批） | **跨场景角色合并：实现完成但被数据拦下（重要负面结果）**。`film/merge.py` 双条件、同片合并 / 跨片只出候选；但真实数据显示 `film_characters.centroid` 只存了 768 维向量的**前 16 维**，切片余弦无区分力——片内中位 **0.903–0.945**、跨片中位 **0.919**，阈值 0.86 落在中位数之下。守卫据此**拒绝产出合并与候选**（0/0/0），只落 `possible_same_person_degenerate=true` 与跳过原因。**这是本轮最有价值的产出**：一个没有区分力的分数写进 `merged=true`，比交出 0 条候选更糟。下一步须先把全维质心落库并重跑角色阶段。040 进度 **9 完成 / 13 部分 / 42 未动** |
| 2026-11-10（第 18 批） | **角色合并最终归因：不是维度问题，是编码器问题**。全维 768 质心已落库（xcw 8 簇 / qczg 20 簇），但余弦仍退化——片内中位 0.919 / 0.897、跨片中位 0.887，阈值 0.86 全在中位之下。**16→768 维中位只降 0.02–0.03**，根因是 `omni_v1` 为通用图文对齐空间而非行人 re-ID 模型。守卫保持拒绝产出（两片 psp=0，落 `possible_same_person_degenerate=true`）。新增 `scripts/rebuild_film_characters.py`（幂等、质心维度 <32 拒写）。关系同步重建：xcw 35（17/13/5）、qczg 154（75/55/24），证据率 100%。`pytest tests/unit` 1439 passed。040 进度 **9 完成 / 13 部分 / 42 未动** |
| 2026-11-10（第 19 批） | **原型电影场景改为内部渲染真实产物（目标③）**：新增 `#filmRealPanel`（幕轴 9 段 + 场景列表分页 50/页 + 关系图 SVG 20 节点/154 边 + 覆盖成本卡），`renderAll()` 加钩子，移除 iframe 面板；**其余五个场景一行未动**，非电影场景直接 return。数据缺失 → 回退 DEMO FIXTURE 且显示「真实产物未加载」，不渲染空白。新增 `tools/check-workbench.mjs`（41 条 check，含 DOM 桩渲染断言：50 行/9 幕/20 节点/154 边/缺失回退），exit 0 且两次输出一致。**未验证**：真实浏览器观感与交互点击、首屏 fetch 时序、483 行滚动性能、`scenes[].act_id` 与 `acts[].act_id` 命名不一致（用 `acts[].scene_ids` 绕开，数据未修）。040 进度 **9 完成 / 12 部分 / 43 未动** |
| 2026-11-10（第 20 批） | **`act_id` 两套命名统一**：`acts.act_segment_id()` 成为唯一真值（`act_<令牌>_<4位>`），`act_segment_rows`/`parent_map` 改用它，`FilmStore.set_scene_act_ids` 逐值校验（非规范直接 `ValueError`），**`run_build` 新增幕阶段并回填 `film_scenes.act_id`**（原来根本没回填）。两部片数据修复（DB 实查）：xcw 177/177、qczg 483/483 场景有 act_id，**孤儿 0 / 无幕 0 / 非规范 0**，各 9 幕；原型过滤改回 `scenes[].act_id`（第 1 幕 23 条，与 scene_ids 口径一致）。`pytest tests/unit` 1446 passed、contract 14 passed、eval 门禁 exit 0、node check 全过。**未验证**：`run_build` 的幕阶段没在真实长片跑过（只单场景冒烟）；两片幕边界仍是旧脚本结果（只回填未重聚类）。040 进度 **9 完成 / 12 部分 / 43 未动** |
| 2026-11-10（第 21 批） | **`run_build` 生产路径首次在真实长片验证（刘三姐 1960）**：新增 `scripts/run_film_build.py`。七项核对通过——幕阶段 `done`（**9 幕**，每幕 95–477 场景）、`act_id` **1918/1918、孤儿 0**、镜头不变量 2587/2587/0、三类关系 **369/331/193 证据率 100%**、角色 **63 簇 / 质心 768**、两次运行结构一致。**但同时暴露严重过切**：2587 镜头 / **1918 场景**（设计 60–120），**49% 镜头压在 0.4s 下限**，根因是 `shot_score_floor=0.06` 为低对比《小城之春》所设、在《刘三姐》上阈值仍落到下限——**同一个坑第三次（绝对阈值不跨片源）**。另发现片源 4 处损坏（1281/3710/6612/6757s，`Invalid NAL unit size`），`frames.extract_frame` 加显式回退并记 `keyframes_fallback=4`。**顺手修掉 7 条历史 lint**，含 `p6_report.py:945` 的 `F821 Undefined name 'event'`（真 bug，该分支会 NameError，应为 `e`）。040 进度 **9 完成 / 13 部分 / 42 未动** |
| 2026-11-10（第 22 批） | **真实浏览器验收（首次）**：用本机 Chrome headless 截图 `web/studio.html`，证据存 `docs/upgrade-v2/evidence/studio/{qczg.png,xcw-annotations.png}`。**看到并修掉两个只有肉眼能发现的问题**：①卡片列被右侧裁切 → 表格外层 `overflow-x:auto` + `min-width:1120px` + 卡片列 `nowrap`；②`?film=` 深链不生效 → `populateFilms()` 会重建选项，选择必须在它之后应用。另修两处易误读：token 为 0 时显示「未记录」而非 `0+0`；幕列显示「第 N 幕」而非 id 末四位。**确认真实**：标注框正确套住人物（`角色01` 行），`scenes with annotations = scenes with characters = 109`，数据一致。040 进度 **9 完成 / 12 部分 / 43 未动** |
| 2026-11-10（第 23 批） | **问答链路真实浏览器验收（首次）**：新增 `?q=` 自动提问深链（便于分享单条回答、也便于无浏览器验收截图）。截图 `docs/upgrade-v2/evidence/studio/xcw-ask.png` 证实：问「第1幕里发生了什么？给出引用」→ `deepseek-v4.1-flash`、上下文 14 场景、**1409+568 token**、**引用 10 条**、**6 张证据帧**渲染出来、引用药丸可点、`来源：本地工具` 明示；回答末尾模型自述「记录中'在场'多为'无角色'，因此人物描述仅依据画面动作，未编造姓名或身份」——**与无 GT 的口径一致**。040 进度 **9 完成 / 12 部分 / 43 未动** |
| 2026-11-18（046 闭环） | **046 动态案卷归约、实时思考可视化与提交前评审闭环（47/48 完成；T033 `pending_real_gateway`）**：① 修复 `_make_tools` 漏注册 Wing A 四原语与只读检索/证据工具、真实帧裁剪 `reid_compare`（`rejected` enum）、`WorkingSet.coverage_cube` 覆盖投影与持续 tracker 跨窗 `frame_index_offset` 对齐；② `WorkingSetReducer` + `EntityRegistry` 接通主链（`043 T186`、`check_session_architecture --wiring-only` **8/8 critical**），零改核通过两非交通领域 `ScenarioPack + SkillCard`；③ 关闭 `043 T177` 单侧 95% Clopper-Pearson 上界门控；④ 拆除 `len(videos)>1` 旁路并接入 `SubagentRail` + 分页增量 Trace，抽离 `handle_turn` 非分发辅助函数将 `ifs` 由 21 收紧至 20（`dispatch-baseline` `dbc4c5f95a060fe5`）；⑤ 补全 `respond-async` + `ChatProgressRecorder` 实时思考过程可视化、A2UI 列表/指标卡片与多步骤通用视频推理，修复 `fast==strong` 同模型独立性越权绕过、`turn` 无审批预算扩展、`F821` 缺失引用、`test_no_secrets` 与 `check_pack_entrypoints` 误报，全量 `unit/contract/security/regression/property/falsification/e2e` 与离线核心 `integration` 套件验证通过；**诚实待办**：`T033` 真实网关 MINERVA 12 题实跑（`var/panoptes.db model_profiles=0`；本地代理假 IP `198.18.81.127` 启动 `:18898` 时需设 `PANOPTES_MODEL_URL_ALLOWED_HOSTS`）、`60` 例独立双标评测与 `smoke.py` 截图批处理。 |
| 2026-11-18（宪法 v1.5.0 & 立项 047） | 宪法升级至 `v1.5.0`；在 §1 登记 **`047 long-video-tiered-context`** 并在 §4.1 分配迁移槽 **`V33`**（保持 `V32` 预留给 `045`）。 |
| 2026-11-18（立项 048） | 在 §1 登记 **`048 station-passenger-analytics`**（声明式 `ScenarioPack + SkillCard` 挂载在 `047` 底座之上，复用 `V15/V25/V30/V33`，不占新迁移号）。 |
