# 迁移与追溯矩阵：032/033 → 043

**Status**: G0 reviewed baseline · 2026-11-16；迁移实现与真实验收仍未开始  
**目的**: 规定 [043 统一调查会话](spec.md) 如何承接 032/033 的需求、代码、任务与证据；本文件不代表任何迁移或验收已经完成。

权威顺序：项目宪法 v1.4.0 → [043 spec](spec.md) / [plan](plan.md) / [research](research.md) → [2026-11-16 系统审计](../../docs/upgrade-v2/VIDEO-DEEP-REASONING-SYSTEM-AUDIT-2026-11-16.md) → 032/033 历史规格与 validation。旧任务勾选与审计结论冲突时，保留历史记录，但按 **migrate-revalidate** 重新验收，不得直接继承完成结论。

## 1. 处置口径与基线

| 标记 | 含义 | 是否可据此勾选 043 任务 |
|---|---|---|
| **retain** | 旧需求、约束或历史证据仍有效；不表示实现已完成 | 仅作输入，仍需对应 043 验收 |
| **reuse** | 现有代码、schema、测试或产物可经适配复用 | 通过新契约/conformance 后方可 |
| **migrate-revalidate** | 需要改接线或语义，并用 043 的新门重新验证；旧 `[X]` 不继承 | 必须重新实施与验收 |
| **supersede** | 043 明确替换旧目标语义或契约；旧文仅作历史 | 按新 FR 验收，不得双口径并存 |
| **retire** | 退出生产或不再实施；只保留只读历史/离线回归 | 不得换个名称重新引入 |
| **blocked** | 被上游契约、独立素材/标注、真实 Provider 或注册所有权阻塞 | 记 `blocked/unmeasured`，不得记 0 分、静默 direct 或假通过 |

### 当前基线

- 032 的 [tasks.md](../032-analyst-agent-core/tasks.md) 为 **46/106**：T001–T043、T045–T047 勾选；T044、T048–T106 未勾选。后续 033 已承接部分实现，不能把全部未勾选项理解为“代码不存在”。
- 033 的 [tasks.md](../033-agent-capability-system/tasks.md) 实际为 **151 项完成 + 5 项未完成 + T126 作废**；未勾选项是 T129/T131/T132/T138/T142，与 [validation.md:859-868](../033-agent-capability-system/validation.md#L859-L868) 一致。[033 spec.md:7](../033-agent-capability-system/spec.md#L7) 的“139/157、18 项未勾选”是过期状态，**supersede** 该计数。
- 033 的大量 `[X]` 只证明库层、fixture、接线或单例观察。043 的质量、统一执行和真实任务完成，只能由 043 SC 与独立证据关闭。

## 2. 领域迁移矩阵

| ID / 043 范围 | 032/033 旧 FR、任务与证据 | 处置 | 实施对账要求 |
|---|---|---|---|
| **M-01 独立评测与质量门**；043 FR-001–012 | 032 T097–T098、T101、T105–T106；033 T088–T090、T096、T108–T110、T128、T131、T147、T154；033 SC-016–031 | **retain + migrate-revalidate** | 复用 parity、消融、抽检协议和旧 GT 结构，但自产 gold、fixture、网球、多视频副本只进回归/反例。先过 B0，再冻结 80 个独立任务与七类注册基线（按协议选有效臂）；所有启动案例保留分母。T131 的吸收见 §4。 |
| **M-02 唯一 ReAct 与生产入口**；043 FR-013–024 | 032 FR-009、FR-065、FR-068–071，T044、T102；033 FR-001–005、FR-109–112、FR-114，T082–T087、T093、T123–T125、T127、T143–T148、T153、T155 | **retain 目标 + supersede 静态路由 + migrate-revalidate** | 保留 openjiuwen ReAct；[`core.py`](../../src/panoptes/agent/core.py) 只留协议适配，[`dispatch.py`](../../src/panoptes/agent/loop/dispatch.py) 删除 intent/shape→ops，[`agent_runtime.py`](../../src/panoptes/agent/agent_runtime.py) 移除第二 Planner 与局部状态所有权。生产不再消费 A0–A4；旧 level 仅历史导出。新增能力仍须循环/计划生成指纹零变化。 |
| **M-03 子目标、正确停止与交付**；043 FR-025–032 | 032 FR-010–015、FR-046、FR-050–051，T025、T031、T080–T087；033 FR-021、FR-024、FR-040、FR-064–065、FR-118，T052、T064–T066、T117、T156 | **migrate-revalidate；部分 supersede** | QuestionGraph/StopPolicy/DeliveryState 取代“一次 fine 即可停止”和空计划成功。复核拒绝、撤回、交付缺失必须 reopen/partial。033 FR-040 的“至少两种因果候选”不得逼造解释，改为保留所有有证据候选；不足时明确未知。重复观察按 M-03a 裁定。 |
| **M-03a 重复观察裁定**；宪法 M-3、043 FR-030 | 032 FR-013、FR-025；033 FR-024；033 T142 | **retain + supersede 未决状态** | 探索性同区间同工具重复仍拒绝；`purpose=verify/fill_gap` 允许重看，但必须给新证据目的、独立成本和轨迹。不得用“复核”名义机械重复。此裁定是关闭 T142 的必要部分。 |
| **M-04 WorkingSet 与旧状态**；043 FR-013、FR-020–026、FR-055、FR-061 | 032 FR-007–015、FR-058–063，T018–T032；033 FR-053–058，T056–T060、T097 | **reuse + migrate-revalidate；旧生产所有权 supersede** | 复用 InvestigationState、六不变量、时基、快照、投影和 reducer；WorkingSet 成为新会话状态权威，旧 InvestigationState 只作迁移输入/只读投影。继承必须包含实体、时间线、台账、假设、Claim 版本、交付与预算，不得只带 slots/文本/覆盖。 |
| **M-05 单一 Trace**；043 FR-020–021、FR-061；TraceRef | 032 FR-053–057、FR-063，T027–T032、T088–T096；033 FR-098，T017–T022、T112 | **reuse + supersede 多 writer + blocked(041)** | 041 TraceEvent 是唯一追加式执行事实源；043 不新建第二 run store。investigation_states 仅为可恢复投影，investigation_steps、RunRecord、chat payload、dossier、SSE/UI 均为只读投影。planned/rejected/executed/revised/finished 分离，取消与迟到结果不覆盖新状态。**041 最小契约已就位，但产品 writer 未就绪前，统一切换仍 blocked。** |
| **M-06 EvidenceGraph 与 Claim**；043 FR-033–036、FR-049–050、FR-061 | 032 FR-028–043、FR-058–060、FR-072；033 FR-095、FR-111；032 修订 [primitive-13-and-claim-triplet](../032-analyst-agent-core/revisions/2026-11-09-primitive-13-and-claim-triplet.md)；033 T044–T055、T061–T063、T092、T116 | **reuse + migrate-revalidate** | 复用 Observation、证据指针、三元组、时间线/台账和 revision/as_of 结构；建立 Observation→Measurement/Relation→Claim→Citation。track/measure 必须进入综合与 revise；机制边绑定实体对、时序、机制和替代解释。Claim/假设版本必须持久化，不得只在库层或原地 UPDATE。 |
| **M-07 CoverageCube 与否定门**；043 FR-037–040 | 032 FR-038–043、T041；032 修订 [coverage-six-partitions](../032-analyst-agent-core/revisions/2026-11-10-coverage-six-partitions.md)；033 FR-023、FR-102–108，T008、T041–T043、T134 | **retain 六分区 + supersede 秒数充分性 + migrate-revalidate** | 六分区只作最高等级投影，不新增第七类。底层保存实际帧点、最大空洞、ROI、模态、方法、问题、语义状态和测量有效性；视觉失败回滚成功覆盖。否定还需问题相关覆盖与对照，101s/12 帧不得 negative-ready。FR-108 是 FR-049 的重复编号，**retire 重复工作**，归 043 FR-051。 |
| **M-08 对象级工具与时序推理**；043 FR-035–036、FR-041–048 | 032 FR-016–026、T067–T068；033 FR-014–021、FR-024–052，T035–T040、T044–T055、T113、T152、T154 | **reuse + migrate-revalidate；固定原语数 supersede** | 复用现有媒体/检测/跟踪/测量/OCR 实现，但 zoom 必须有 ROI/坐标基准；detection/track/entity 分开；反转按单轨；测量指定实体对；tracklet/实体登记支持跨窗/跨块。目标模板、姿态、开放词汇等无 Provider 时给 capability gap。旧“12→13 原语”保留为历史修订，043 以 capability id/typed schema 为准，不再冻结数量。 |
| **M-09 作业、预算与成本**；043 FR-022–023、SC-012/019 | 032 FR-044–048、FR-053–057，T010–T011、T070–T079、T088–T096；033 FR-096、FR-098，T017–T022、T058、T097–T098、T106、T108、T112 | **reuse + migrate-revalidate** | 复用 Governor、CostEntry、job lease、取消/快照/幂等/SSE；所有直接工具内 VLM、媒体计算和子调用进入 BudgetLedger/041 Trace。重启需自动恢复，迟到结果隔离，未知成本写 unknown 而非 0。T108 无改造前基线，SC-016 不得继承通过。 |
| **M-10 BUILD、EvidenceUnit 与跨轮复用**；043 FR-051–055、FR-059–062 | 032 FR-030–037、FR-069–070，T058–T069；033 FR-049–061、FR-117，T023–T034、T056–T060、T091、T097、T104、T129、T151 | **reuse + migrate-revalidate；真实素材部分 blocked** | 复用 BUILD stage、CatalogStore、会话仓储和 EvidenceUnit schema；缺目录必须真实 queued/building/blocked，不得静默 direct。缓存键升级为内容/时基/真实索引代际等七项指纹；match 真正跳过媒体与模型计算，mismatch/stale 局部重取；QUERY 只补缺失窗口/ROI/实体/模态。 |
| **M-11 学习、撤回与记忆治理**；043 FR-056–058、FR-061–062 | 032 FR-030–037，T063–T066、T069、T099–T100；033 FR-067–075，T078–T081、T105、T118–T121 | **reuse + migrate-revalidate；自动生效 retire** | 保留 pending_review→approved→active、版本、出处、停用与冲突优先本轮证据。旧 ReasoningController 自动写负记忆并跳过必须退出生产。撤回统一过滤摘要、负结论、检索、规划、追问、报告；零相关/越权/失配不得入上下文。旧 in-memory LearningStore 不等于持久人审闭环。 |
| **M-12 四层内容复核**；043 FR-029、FR-063–066 | 032 FR-027、FR-049–052，T048–T057；033 FR-062–066，T061–T066、T116–T117 | **reuse 三态 + supersede text-only + migrate-revalidate** | 保留 supported/unsupported/undecidable、正文门与改判留痕；复核上下文仍隔离历史/CoT，但内容复核必须能只读访问像素和原始轨迹/测量/OCR/ASR。形式/内容/推理/独立验证分记；同模型同上下文不算独立证据。033 FR-063 的 `supported→confirmed` 与实际 `promotable` 漂移须由新 Claim/晋升状态契约明确 supersede。 |
| **M-13 长视频与 MediaCatalog**；043 FR-051–052、FR-059–060、FR-074 | 032 FR-017–020、FR-069–070，T035–T038、T046、T103；033 FR-049，T023–T034、T091、T129 | **reuse + migrate-revalidate + blocked(真实长素材)** | 时基/分镜/检测/OCR/embed stage 保留；补自动异步生命周期、跨块 stitching、内容 hash、全模态增量缓存和 QUERY 补算。T129 同时要求真实 ≥30 分钟素材与实体级“X 在哪”查询，不能只写 benchmark。2 小时压测与 30–60 分钟真实任务未做前不得称长视频验收。 |
| **M-14 多来源联合调查与参照**；043 FR-067–070、FR-074 | 033 FR-076–089，T067–T077、T096、T103、T114–T115、T130 | **reuse + supersede for-each 终点 + migrate-revalidate** | [`multi_video.py`](../../src/panoptes/agent/multi_video.py) 改为 `investigate_source` 复合工具；父子共享全局 QuestionGraph/HypothesisSet，后续来源/窗口由新证据驱动。保留三态合并、失败点名、时钟/拓扑、ReID 候选和参照基线口径。child claim 不得固定 unknown；副本不算独立证据。 |
| **M-15 ASR 与音视证据**；043 FR-071–074 | 032 FR-024；033 FR-022、FR-113，T031、T038、T133 | **reuse + migrate-revalidate + blocked(真实后端/素材)** | 复用可插拔 adapter/stage；真实后端进入生产 stage/tool registry，保存后端/权重版本、词/段时间戳与覆盖。无音轨、无语音、后端缺失、转写失败、speaker unknown 五态分开；音视关联引用双方证据，diarization 缺失不得猜说话人。未真实转写前不得继承完成。 |
| **M-16 工具目录、Knowledge Pack、Provider 与专用技能**；043 FR-017–018、FR-024、FR-075–081 | 032 FR-001–006、FR-065–068、FR-071；033 FR-006–020、FR-090–101、FR-111、FR-115–118，T013–T016、T035–T040、T094–T095、T099–T102、T107、T111、T139–T141、T149–T150、T156–T157 | **reuse + supersede 多控制面 + migrate-revalidate** | Recipe/Playbook/PackFlow/Skill/PRIMITIVES/PRODUCTION/ToolSpec 只作迁移投影；统一 capability id→provider→typed schema→tool card。P0–P6、统计、监测、superpod、电影 BUILD 保留为 compound tools/Skills，实际子步骤回写 WorkingSet/041 Trace。Knowledge Pack 只组合已有工具，真实算法必须 Provider；声明包安装不等于新行业可运行。 |
| **M-17 安全、双语、隔离与专用回归**；043 FR-082–084、SC-020–021 | 032 FR-064–068、T045、T101、T104、T106；033 FR-100–101、T109、T111、T150；既有租户/凭证/SSRF/写确认纪律 | **retain + reuse** | 所有新状态/错误/理由/报告字段同批 zh/en；内容查询 tenant+user、配置 tenant，越权与不存在同形。只读默认、写操作按工具确认，外部内容不可信。交通及现有专用产物做硬回归；通用 Agent 新指标不得掩盖专用退化。 |

## 3. 旧任务快速索引

下表用于从旧任务反查本矩阵；默认处置不替代 §2 的具体要求。

### 3.1 032 T001–T106

| 旧任务 | 去向 | 默认处置 |
|---|---|---|
| T001–T017 | M-02、M-09、M-16、M-17 | reuse；配置、事件、工具边界和拆墙保留，需统一契约检查 |
| T018–T032 | M-03、M-04、M-05、M-13 | reuse + migrate-revalidate；不得继续作为第二生产内核 |
| T033–T043、T045–T047 | M-03、M-06、M-07、M-13 | reuse + migrate-revalidate；覆盖与目录语义按 043 重验 |
| T044 | M-02 | migrate-revalidate；原“保留 agent_explore 路由”目标 **retire** |
| T048–T057 | M-12 | migrate-revalidate；角色/三态可 reuse，text-only 验收不继承 |
| T058–T066、T069 | M-10、M-11 | migrate-revalidate；持久记忆、晋升、撤回与真实复用重验 |
| T067–T068 | M-08 | migrate-revalidate；真 track/measure 及对象绑定重验 |
| T070–T079 | M-09 | reuse + migrate-revalidate；预算/扩张/双语和真实成本重验 |
| T080–T087 | M-03、M-03a、M-07 | migrate-revalidate；回粗、反空转、改判与覆盖重验 |
| T088–T096 | M-05、M-09 | reuse + migrate-revalidate；自动重启恢复和同一 Trace 重验 |
| T097 | M-01、M-16 | retain；作为专用能力回归，不作通用质量证明 |
| T098、T105 | M-01 | retain + migrate-revalidate；Kill/quickstart 更新为独立证据门 |
| T099–T100 | M-11 | migrate-revalidate；冲突/负记忆必须人审后生效 |
| T101、T104、T106 | M-01、M-17 | retain + reuse；i18n、文档和质量门 |
| T102 | M-02 | retire 旧 A2 分支；由统一切换任务吸收 |
| T103 | M-13 | blocked(真实 2 小时素材) + migrate-revalidate |

### 3.2 033 T001–T157

| 旧任务 | 去向 | 默认处置 |
|---|---|---|
| T001–T012 | M-04、M-06、M-07、M-13 | retain + reuse；基线、时基、区间和六分区 |
| T013–T016 | M-16 | reuse + migrate-revalidate；目录/缺口保留，静态分发指纹不足以证明单循环 |
| T017–T022 | M-05、M-09 | reuse + migrate-revalidate；成本/作业接入 041 与 Session |
| T023–T034 | M-10、M-13、M-15 | reuse + migrate-revalidate；BUILD 自动生命周期与真实版本化 |
| T035–T040、T113 | M-08、M-15 | reuse + migrate-revalidate；工具语义与 Provider 依赖重验 |
| T041–T043 | M-06、M-07 | migrate-revalidate；六分区平账不等于问题覆盖充分 |
| T044–T055 | M-06、M-08 | reuse schema/pure functions + migrate-revalidate；合成轨迹不是实片验收 |
| T056–T060 | M-04、M-09、M-10 | migrate-revalidate；完整 WorkingSet 继承与真实复用 |
| T061–T066 | M-06、M-12 | reuse + migrate-revalidate；复核和 Claim 持久化重验 |
| T067–T077、T103、T114–T115、T130 | M-14 | reuse + supersede for-each 终点 + migrate-revalidate |
| T078–T081、T119–T121 | M-11 | reuse + migrate-revalidate；人审、持久化与所有入口统一 |
| T082–T087、T122–T125、T127、T143–T148、T153、T155 | M-01、M-02 | retain parity 证据 + migrate-revalidate；旧路由/parity 目标按 §5 处置 |
| T088–T090、T096、T108–T110、T128、T131、T147、T154 | M-01 | retain 仅回归/历史证据；独立质量结论重新验收 |
| T091 | M-10、M-13 | migrate-revalidate；path+mtime 缓存键不能继承为内容指纹 |
| T092 | M-06 | reuse；真 citation 解析保留并接入 EvidenceGraph |
| T093 | M-02、M-09 | supersede；三态引擎开关只作迁移期灰度，不作目标态 |
| T094–T095、T099–T102、T107、T111、T139–T141、T149–T150、T157 | M-16、M-17 | reuse + migrate-revalidate；统一目录/Provider/知识与嵌套 Trace |
| T097–T098、T112 | M-05、M-09、M-10 | reuse + migrate-revalidate；会话/202/SSE 与自动恢复重验 |
| T104、T151 | M-10 | migrate-revalidate；跨视频召回与 match 真短路 |
| T105、T118 | M-11 | migrate-revalidate；撤回须覆盖摘要和报告等全部读路径 |
| T106 | M-09 | reuse + migrate-revalidate；按能力成本与直接工具内调用对账 |
| T116–T117 | M-06、M-12 | reuse + migrate-revalidate；三元组保留，真实内容复核重验 |
| T129、T131、T132、T138、T142 | §4 | 未完成任务显式吸收，不得标为已关闭 |
| T126 | §4、§5 | **retire** |
| T133 | M-15 | retain 状态语义 + migrate-revalidate；真实 ASR 未验收 |
| T134 | M-07、M-17 | retain 六分区术语 + migrate-revalidate |
| T135–T137 | 本文件与 043 Setup | retain；历史去重/状态/plan 同步，不继承旧完成计数 |
| T152、T154 | M-01、M-08 | migrate-revalidate；网球只作已知边界回归，不作归因成功 |
| T156 | M-03、M-16 | reuse + migrate-revalidate；全入口交付门与真实产物重验 |

## 4. 未完成任务的吸收与关闭条件

| 旧任务 | 043 去向与处置 | 关闭条件 |
|---|---|---|
| **T129 30 分钟目录基准** | M-01、M-10、M-13；**migrate-revalidate + blocked(真实素材/实体查询)** | 真实 ≥30 分钟素材具备合法使用权；实体级“X 在哪”查询可运行；完成 BUILD 墙钟、QUERY p95、逐秒覆盖、CPU/解码/存储与恢复报告。不能只交 `bench_catalog_30m.py`。 |
| **T131 抽检执行** | M-01；**retain + blocked(独立标注)** | 按 043 标注协议完成所需人工样本与 adjudication；SC 对应结果可审计。旧 12 个 unannotated case 不得计通过，未测写 unmeasured。 |
| **T132 迁移号登记** | 043 Setup、M-16；**retain + resolved(G0)** | 已核对 V25–V29 历史归属、043 V30 与下一可用 V31；采用定点编辑保留其他会话改动，注册所有权冲突已解除。实际 V30 DDL 仍归 T012，不因登记完成而视为已实现。 |
| **T138 per-FR 追溯** | 本文件 + 043 Setup；**migrate-revalidate** | 本矩阵只是编辑基线；实施前还需逐 FR 确认 032/既有实现承接关系、把 043 新任务/Gate 链回本行，并令自动 traceability 检查通过。旧“FR 47/118、SC 14/31 直接引用”不能当完成。 |
| **T142 032 前置与 M-3** | M-03a、§3；**migrate-revalidate；G0 对账链接已闭合** | M-3 按本文件裁定；[032 T080](../032-analyst-agent-core/tasks.md)、[T085](../032-analyst-agent-core/tasks.md)、[T087](../032-analyst-agent-core/tasks.md) 已分别链接 043 T046/T058、T058、T069–T071 并保持未关闭；[033 Dependencies](../033-agent-capability-system/plan.md) 已改为逐项对账，不再笼统称“032 前置已完成”。 |
| **T126 运行时回滚开关** | M-02；**retire** | 不实施。043 回滚采用代码 revert + 可逆加法迁移，不保留运行时双引擎开关；旧编号只为历史引用保留。 |

## 5. 旧勾选但不得继承完成结论的项目

| 旧任务/证据 | 为什么不能继承 | 043 重新关闭所需证据 |
|---|---|---|
| **033 T082–T087、T123–T125、T143–T146、T155** | 审计仍发现 intent→固定 ops、shape 执行分支、A0–A4 消费和多个 Planner；level 比较归零不等于执行器唯一，见 [审计 §3.1](../../docs/upgrade-v2/VIDEO-DEEP-REASONING-SYSTEM-AUDIT-2026-11-16.md#L106-L120) | FR-014–024、SC-004：生产只有一个 ReAct writer；无 intent/shape/场景→执行器；新增能力指纹零变化 |
| **033 T093、T146、T153** | 三态引擎开关是迁移措施；routing@2 未做真实浏览器验收；`generic_fallback→mode=scan` 仍是固定路径 | Session-only cutover、浏览器/契约回归、无固定场景 fallback、无运行时引擎选择开关 |
| **032 T025/T031；033 T117** | 四态/复核接线未阻止 `_should_stop` 在 open goals 下早停；最终复核不支持不能重入，见 [审计 §3.2](../../docs/upgrade-v2/VIDEO-DEEP-REASONING-SYSTEM-AUDIT-2026-11-16.md#L124-L140) | FR-025–032、SC-005：空计划、两个 open goals、未交付、复核拒绝、撤回、预算耗尽六类停止测试 |
| **032 T041；033 T008、T041–T043、T134** | 六分区及平账仍允许整窗秒数冒充有效细看，见 [审计 §3.4](../../docs/upgrade-v2/VIDEO-DEEP-REASONING-SYSTEM-AUDIT-2026-11-16.md#L164-L183) | FR-037–040、SC-006：实际帧点/空洞/ROI/问题/对照完整，101s/12 帧反例失败关闭 |
| **033 T035–T040、T113、T152、T154** | measure/track 未完整进入综合；track(entity_id) 无登记表；检测数/唯一实体、跨轨反转、任意检测对和球员归因仍有缺口，见 [审计 §3.3–3.5](../../docs/upgrade-v2/VIDEO-DEEP-REASONING-SYSTEM-AUDIT-2026-11-16.md#L144-L207) | FR-035–048、SC-007/008/009：对象级反例全绿，独立三类任务真实达标；网球继续标归因未完成 |
| **033 T044–T055** | 包交接、计数、时长主要是合成轨迹/台账，不能证明真实视频对象关系 | 真实对象关系/持有/交接、重复动作与状态变化 GT；合成用例只保留机制回归 |
| **033 T056–T060、T097、T104、T151** | match 后仍重看；继承丢实体/台账；ReAct 接续未走完整指纹；EvidenceUnit lookup 未传完整版本，见 [审计 §3.6](../../docs/upgrade-v2/VIDEO-DEEP-REASONING-SYSTEM-AUDIT-2026-11-16.md#L211-L230) | FR-053–055、SC-010/011：match 零媒体/模型重算、完整 WorkingSet、真实索引代际和真实历史消融 |
| **033 T061–T066、T116–T117** | fake judge 只证明门禁；复核无像素/工具；Claim revision/as_of 未统一持久化；`supported→confirmed` 与 `promotable` 有契约漂移 | FR-061、FR-063–066、SC-014：20 个内容复核对抗例、版本图可回放、四层验证分记、拒绝可 reopen |
| **033 T067–T073、T114–T115** | for-each+merge 不是联合调查；child claim 固定 unknown；T-multi 是同一内容副本，原 T096 混合素材未重跑，见 [033 validation:369-381](../033-agent-capability-system/validation.md#L369-L381) | FR-067–070、SC-015：至少 10 个真实非副本多机位任务，A 的证据改变 B 的后续动作 |
| **033 T031、T038、T133** | 只有可插拔 adapter/stage 与状态语义；本机无真实转写，生产 stage/tool 和音视关联未闭环 | FR-071–074、SC-016：至少 5 个真实有音轨素材、五态区分、时间戳与音视关联 |
| **033 T078–T081、T105、T118–T121** | LearningStore 主要是内存/无人审 UI；旧控制器可绕过人审；撤回只标 stale、未真实重渲染/前端消费，摘要读路径仍需统一 | FR-056–058、FR-061：所有写入入口 pending_review，所有读路径撤回/零相关过滤，报告过期与重建可审计 |
| **033 T088–T090、T108、T110、T128、T147、T154** | 机制消融、无基线 benchmark、协议/草稿 GT、parity 和单例真实运行均不是独立任务正确性 | FR-001–012、SC-001–003/008–011：B0、独立 GT、七注册基线、逐例答案×证据与成本报告 |
| **033 T150、T156** | 工具注册与部分交付门已完成，但直接工具内模型调用成本、嵌套 Trace、全入口交付门和真实产物仍需重验 | FR-018、FR-020–022、FR-032、SC-017/019/021：复合步骤同 Trace、成本可归因、20 个真实交付案例、专用 parity |
| **033 T091** | 帧缓存只缓存 JPEG，键为路径+size+mtime，不是内容指纹，也不能减少检测/跟踪/OCR/语义重算 | FR-052–054、FR-060：内容/版本键、全模态增量复用、局部补算与重复计算实测 |

## 6. 明确的 supersede / retire / blocked 清单

### Supersede（旧文保留，目标语义以 043 为准）

- 033 的“已实现 v3”总体完成表述、过期任务计数，以及“`agent/loop` 是唯一生产 Investigation Kernel”；043 选择 openjiuwen ReAct 为唯一生产核。
- 静态 dispatch、RunPlan.shape/ops、intent/题型/场景→执行器、以旧 level/路由名为硬门的 parity；043 比较实际工具事件、证据、覆盖、交付、成本与用户结果。
- 032 的固定 12 原语及其后 13 原语 closed inventory；043 统一 capability id/typed schema，不再以数量冻结能力面。
- 仅靠六分区秒数/fps 的否定充分性、text-only 复核、for-each 即联合调查、命中证据仍重取即记忆闭环。
- 033 FR-040 的机械“至少两种解释”；043 只保留有证据的候选，禁止为凑数制造假设。

### Retire（不得进入新生产路径）

- **033 T126** 运行时回旧路由开关；以及任何长期 `legacy/shadow/investigation_only` 双/三引擎生产开关。
- [`loop/service.py`](../../src/panoptes/agent/loop/service.py) InvestigationLoop 与 [`reasoning/controller.py`](../../src/panoptes/agent/reasoning/controller.py) 的生产平行入口；组件只可按 M-04/M-06/M-07/M-12 收编，旧服务仅 shadow/离线回放。
- [`reasoning/link.py`](../../src/panoptes/agent/reasoning/link.py) 的“全局任一 measurement ⇒ triggers”机制补边。
- 未经人审负记忆自动影响跳过、ReAct 接受回答时清空正式 observations/evidence IDs、UI 把 planned 当 executed。
- 033 FR-108 的重复任务（已由 FR-049 合并）；声明式 Pack 无实现却按新算法能力发布。

### 符号级旧消费者关闭表（防止“清理旧入口”漏项）

| 生产符号 | 当前问题 | 043 显式任务 | 必须保留的反例 |
|---|---|---|---|
| [`agent_runtime.py::_evidence_plan_hint/_plan_block`](../../src/panoptes/agent/agent_runtime.py) | ReAct 前另发规划调用，失败还用启发式工具序列；系统提示固定 `motion_map→scan→dense/zoom` | **T050** | ReAct 前额外规划调用为 0；两次不同观察可产生不同下一工具，不存在预排序列 |
| [`core.py` ReAct `route=accept/investigation_degraded`](../../src/panoptes/agent/core.py) | 接受或显式降级时清空 `observations/evidence_ids`，正式证据无法进入最终 run | **T051** | 成功与降级路径都保留实际 Observation/Measurement/Citation；planned 不算 executed |
| [`scene_guard.py::generic_fallback`](../../src/panoptes/agent/scene_guard.py) | 场景不适配直接返回 `task.mode=scan/pack=generic`，形成场景→执行器映射 | **T064** | 场景只影响知识/能力声明；不产生固定执行路径，同一 ReAct 决定后续工具 |

### Blocked（不得伪装完成）

- **M-05**：041 最小 Trace 契约已就位；权威产品 writer、迁移和并发/迟到联测未就绪，Session-only cutover 阻塞；043 不得另建账本绕过。
- **M-01**：独立素材、双人标注/adjudication、七类注册基线（按协议选有效臂）未就绪，质量/泛化/记忆收益发布阻塞；机制工作可继续。
- **M-13/M-14/M-15**：真实 30–60 分钟、非副本多机位、真实 ASR 后端与音轨素材未就绪，对应真实 Gate 阻塞；BUILD/for-each/fixture 不替代。
- **M-08/M-16**：开放词汇、真实姿态、ReID、diarization 等 Provider 未配置或未过许可/签名/沙箱/质量门，相应能力阻塞并返回具体 gap。

## 7. 实施关闭规则

1. 每个 043 任务必须链接本文件至少一个 M-ID；若涉及旧任务，再列 `Source: 032 T… / 033 T…` 与旧证据路径。
2. 旧 `[X]` 只能证明“有资产可复用”，不能证明 043 完成；**migrate-revalidate** 项必须由新 Gate 重新关闭。
3. validation 分开记录 **机制测试 / 真实单例 / 独立 GT / blocked / unmeasured**；不得以任务数、测试数、诚实拒答或演示替代严格任务成功。
4. Shadow/Canary 只比较，不双写权威状态；Session-only 后删除旧生产 writer 与入口。回滚用代码 revert，不删除已产生证据，也不恢复双引擎常态。
5. 任何行若同时涉及 retain 与 supersede，保留的是约束或历史证据，替换的是目标语义/生产所有权；实施者不得只取较宽松的一半。
