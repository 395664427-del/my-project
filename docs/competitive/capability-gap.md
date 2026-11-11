# 能力对位审计：友商 Agent 轨迹 9 项能力 × 九问百目 Panoptes

**审计日期**：2026-11-11 · **审计方式**：只读仓库代码与规格（未启动服务、未跑 analyze/agent ask、未跑会写库的测试）。
`file:line` 以当日工作区快照为准。**状态判定以代码为准**：找不到实现就写「缺失」，只有桩/夹具/契约写「仅桩」。
`AGENTS.md` 中标「未验证」的条目，本文一律按**未验证**处理，不转写成通过。

状态定义：**已实现**（有生产调用路径）/ **部分**（有骨架或只覆盖一段）/ **缺失**（无代码）/ **仅桩**（只有契约、库层或夹具）。

---

## 0. 一页结论

| # | 友商轨迹能力 | 我方状态 | 差距层 | 一句话依据 |
|---|---|---|---|---|
| 1 | 资源（resource_id）元数据同步与资源库 | **部分（口径不同）** | 工程层 | 有 `videos` 资源库 + 上传解码实测 + 手工改 4 个字段（`app.py:769`、`agent_api.py:2396`）；没有 `resource_id` 概念、没有外部资源同步/定时重探 |
| 2 | 整片粗析（coarse file）+ 时间轴分段 | **部分** | 模型层 + 工程层 | 有确定性分段 `free_segment_v1` 与 `temporal_segments`（`segments.py:23`、`migrations.py:670`）；没有"整片一次粗析"的语义产物 |
| 3 | 按时间段查询视觉帧 | **部分** | 工程层 | 单帧点查 `/frames/{ts}` 已实现（`app.py:868`），区间批量只有 agent 内部工具（`eyes.py:124/150`），无 HTTP 区间查询 |
| 4 | 按问题编号的细粒度证据存证 | **部分** | 工程层 | Observation/Claim 有 `video_id + t_start/t_end + 帧路径 + citation`（`migrations.py:431`、`controller.py:1023`）；无 `qa_001` 这一层问题编号 |
| 5 | 证据写入后的 store 一致性校验 | **部分** | 工程层 | 写入门槛齐全（`store.py:188-193/293`、`reasoning/coverage.py:135`、`loop/invariants.py:194`）；没有全库 `validate` 巡检命令/任务 |
| 6 | 纠正语义（旧证据标 mismatch → 重取帧 → 新证据带版本） | **部分（缺 mismatch 语义）** | 工程层 | 有 corrections API 与版本关联（`execution.py:433/169`）；Claim 状态机无 `mismatch`（`models.py:263`），旧证据不被标失效 |
| 7 | 多轮上下文继承 | **已实现（效果未验证）** | 工程层（主体已做） | 前轮区间/覆盖/未看/最近 Claim/被否前提进下一轮（`core.py:1166`），V27 会话接续 + 指纹区间失效（`store.py:97`、`inherit.py:586`） |
| 8 | 覆盖声明（看过/没看/只看索引） | **已实现（我方更强）** | — | 三粒度 fine/index_only/未看 + 六分区账本 + 写入期不变量（`reasoning/coverage.py:99`、`loop/coverage.py:37`、`loop/invariants.py:194`） |
| 9 | 成本与耗时记录 | **部分** | 工程层（+ 无单价现实） | 逐调用 token/调用数/延迟有账（`costs.py:11`、`controller.py:416`）；金额多为 `unavailable`，A2 把 `amount` 写死 0.0（`core.py:788`） |

> 图例：完全缺失 **0** / 部分 **6** / 已实现 **2** / 口径不同 **1**；"部分"里多项只是契约或库层而非生产路径（§4）。

---

## 1. 逐项对位

### 1.1 资源（resource_id）元数据同步与资源库 —— 部分（口径不同）

**我们有的**

- 资源主体是 `videos`，不是 `resource_id`：`src/panoptes/platform/db.py:185`（id/name/rel_path/size/duration_s/fps/width/height/n_frames），`sha256` 由迁移补列 `src/panoptes/platform/migrations.py:112`。
- 元数据来自**上传时解码实测**，不采信容器 duration：`src/panoptes/platform/app.py:769`（注释「素材体检」）→ `app.py:773` 调 `probe(count_frames=True)`；`src/panoptes/media/probe.py:51`、`:64`（ffprobe -show_streams）、`:89`（-count_frames 精确计帧）。
- 资源库列表：`src/panoptes/platform/app.py:731`（`GET /api/videos`，按 `media_kind` 区分 video/image）；`repo.py:501` 附带 `task_count`、`media_meta`。
- 图像类资源独立入口（`media_kind`/`media_meta_json`）：`migrations.py:878-879`，并行分析用同一资源表。
- 元数据**可改**但只有白名单 4 列：`src/panoptes/platform/agent_api.py:2396`（`PATCH /api/videos/{id}/metadata`）→ `repo.py:567`、`:570`（`camera_id/site_id/capture_time/timezone`）。

**没有 / 做不到**

- 全仓库 **0 处** `resource_id`（`grep -rn resource_id src/` 无命中）：外部资源 ID、资源与外部 NVR/petrel 的映射不存在。
- **无同步**：没有订阅/定时/增量刷新任务，元数据只在入库时写一次；也没有"重探/修复技术元数据"入口（唯一 PATCH 只允许 4 个业务字段，`agent_api.py:2396`）。
- 没有资源级标签/场景/摘要字段（场景结论写在 `videos.media_meta_json.scene_probe`，`src/panoptes/agent/scene_guard.py:52`，只是缓存，不是资源元数据）。

**验证程度**：上传体检有单测/集成（`tests/integration/test_media_storage.py`）；无"外部资源同步"可验。

**归因**：**工程层**（缺连接器、缺 `resource_id` 映射与刷新接口）；命名口径是产品选择，不算能力差。

### 1.2 整片粗析（coarse file）+ 时间轴分段 —— 部分

**我们有的**

- 确定性分段：`src/panoptes/retrieval/segments.py:23`（`VERSION = "free_segment_v1"`）、`:24`（2 fps）、`:162`（帧差打分）；切段与断点续建在 `src/panoptes/retrieval/segment_service.py:220`。
- 落库：`src/panoptes/platform/migrations.py:670`（`temporal_segments`：tenant/user/video/level/t_start/t_end/method/version/change_score/keyframe_count）。
- 查询与建索引接口：`src/panoptes/platform/agent_api.py:2780`（`GET /api/videos/{id}/segments?start_s&end_s&level`）、`:2865`（`POST /segment-index`，202 表示构建中）。
- 深推理用它定位窗口：`src/panoptes/agent/reasoning/locate.py:1-13`（先分段/检索再抽帧，权重 `0.45 semantic + 0.25 event_hit + 0.20 motion + 0.10 prior`）。
- 粗看与细看在数据层分开：`src/panoptes/agent/reasoning/controller.py:786`（只有 `mode=fine` 算细看）、`:795`（`coarse` 记为 `index_only`，不冒充全片细看）。
- 全片零 token 粗覆盖：`src/panoptes/agent/superpod/plan.py:21`（`DEFAULT_SEGMENT_S = 15.0`），覆盖统计见 `src/panoptes/agent/superpod/coverage.py:179`。
- 整片结构化分段真有产品实例（电影域）：`src/panoptes/film/shot_split.py:400`（`Shot(t_start,t_end)`）、`migrations.py:1792`（`film_shots`），证据率/产物见 `specs/040-film-narrative-index/`。

**没有 / 做不到**

- 没有"coarse file"这份产物：不存在"对整片做一次粗析、按 0–5s / 5–12.73s 写章节描述"的对象；`memory_summaries` 只存本次回答的摘要（`controller.py:1076`），不是整片粗析。
- 深推理首轮粗看是**多窗口 VLM 观察**（`observe.py:111`），不是一次整片语义扫描；窗口外不产生描述。
- 分段是**信号驱动**（帧差/变化分），不是语义章节（无"谁在做什么"）。

**验证程度**：分段有单测与 API 契约（`tests/unit/test_segment_boundaries.py`、`tests/contract/test_segments_api.py`）；**真实长视频（45–60 分钟）未验证**（`specs/012-video-deep-reasoning/validation.md:57`「SC-008 未验证」）。

**归因**：**模型层 + 工程层**。整片一次过粗析受上下文窗口/成本限制（模型层）；把已有分段+窗口观察**收成一份章节化 coarse 产物**是纯工程（缺）。

### 1.3 按时间段查询视觉帧（frame query API）—— 部分

**我们有的**

- 单帧按时间点取：`src/panoptes/platform/app.py:868`（`GET /api/videos/{id}/frames/{name}`），文件名即秒（`4.333.jpg` / `4.333s.jpg`），未命中就 `ffmpeg -ss <t> -frames:v 1` 现抽（`app.py:884-899`），带租户收敛与 404 同形。
- 证据帧按 observation 取：`src/panoptes/platform/agent_api.py:2309`（`/api/agent/observations/{id}/frame`，先查库再回退到原视频该时刻抽帧）。
- citation 直接给帧地址：`src/panoptes/agent/reasoning/citations.py:30`（`frame_url = /api/videos/{id}/frames/{t}`）。
- agent 侧的"按区间取多帧"是工具：`src/panoptes/agent/eyes.py:88`（scan，均匀 ≤12 帧）、`:124`（zoom，裁切放大）、`:150`（dense_frames，4–12fps）、`:174`（motion_map，零 token）；ROI 精看 `src/panoptes/agent/roi_focus.py:178`。
- 帧缓存（避免二次解码）：`src/panoptes/media/frame_cache.py:66`，接在 ROI 精看 `roi_focus.py:192-218`。

**没有 / 做不到**

- 没有 HTTP 的**区间批量**帧查询（`?start_s=&end_s=&fps=&limit=`）与帧列表；也不返回帧清单/时间戳索引，只能一帧一请求。
- `GET /api/evidence` 未透出时间过滤：路由只传 run/task/video（`agent_api.py:2289-2298`），而底层 `list_observations` 是支持 `start_s/end_s` 的（`evidence/store.py:106`）——能力有、接口没接。
- 没有按画面内容返回**单帧**的检索入口：视觉检索（clip/图像相似）返回片段/事件粒度（`/api/search`，`retrieval/`）。

**验证程度**：帧接口有契约/集成测试（`tests/contract/test_media_v1.py`）；区间工具在真实网关下有用例（`specs/025-unified-entry-eval/validation.md` §2），但那是 A2 取证环，不是 API。

**归因**：**工程层**（接口少一层参数、缺清单化返回）。

### 1.4 按问题编号的细粒度证据存证（qa_001 / qa_002 绑定 resource + 时间段）—— 部分

**我们有的**

- 细粒度证据：Observation 带 `video_id + t_start/t_end + modality + evidence_ref + region`（`migrations.py:431-448`）；每帧一条、真实帧路径（`observe.py:200-226`，文件头三条纪律 `observe.py:5-8`）。
- 证据↔结论关联：`claims`（`migrations.py:450`）+ `claim_evidence(role=support|counter)`（`:472`）；写入时校验（`store.py:188`）。
- Claim 自带资源与时段：`controller.py:1037-1044`（`value.video_id / time_s / coverage / premise_status`）——等于"claim 绑定 resource_id + 时间段"。
- 答案版本化存证：`reasoning_answer_snapshots`（`migrations.py:748`）、版本化证据产物 `evidence_artifacts`（`:760`），写入 `review.py:195`（artifact_version / source_hash / overlay / 引用列）。问题身份目前是 **run_id**：一次深推理=一个 run（`agent_api.py:1613`），追问有父 claim 链（见 1.6）。

**没有 / 做不到**

- **没有 `qa_001` 这类问题编号**：`grep -rn "qa_0" src/` 无命中；也没把"问题编号 → 证据集合"做成一级对象。GT 里的 `road_explicit_4_17` 只是评测 JSON 的 id（`specs/025-unified-entry-eval/gt.json:6`），不进证据库。
- 子问题只有内部 id、且回填弱：`agent/loop/state.py:274` 生成 `subq_*`，`answered_by_claim_ids` 无生产回填路径。
- 没有"按问题列出证据"的查询面：`/api/evidence` 只能按 run/task/video；`/api/claims` 只能按 run/task/state（`agent_api.py:2353`）。

**验证程度**：存储与门槛有真实 DB 单测（`tests/unit/test_claim_state.py`、`tests/unit/test_evidence_time_query.py`）；深推理里 claim 落库有集成测试但用桩（`tests/integration/test_deep_reasoning_followup.py:17-52`）。

**归因**：**工程层**（加 question/question_no 维度与按问题查询即可，不依赖模型）。

### 1.5 证据写入后的 store 一致性校验（wiki validate）—— 部分

**我们有的（都是"写入门槛"，不是"全库巡检"）**

- Claim 发布门槛：`src/panoptes/evidence/models.py:229`（confirmed ≥2 独立证据；单证据例外必须给理由；高风险 confirmed 必须 `review.required`；confirmed 必须有 citation）。
- 独立证据去重：`evidence/store.py:305`（按 `source.type + source.id + capability_id` 去重，同模型同帧两次不算两条）。
- 引用可解析：`store.py:293`（`validate_citations`，不可解析即抛）；帧可打开不是恒真：`agent/reasoning/citations.py:8`。
- 覆盖报告自校验：`agent/reasoning/coverage.py:135`（`validate`，时间有序/无重叠/stale）。
- 账本六不变量在**写入路径**断言：`src/panoptes/agent/loop/invariants.py:11-19`（I1 覆盖平账、I2 证据存在、I3 预算=成本之和、I4 足迹、I5 否证有据、I6 缺口=未看∪失败），`check_all` 在 `:194`，由 `loop/snapshot.py:53`、`:72` 每次快照调用。
- 撤回传播：记忆撤回后把受影响报告标 `stale`，不改写历史正文（`platform/memory_withdraw.py:9-11`、`:36`、`:138`）。

**没有 / 做不到**

- 没有"对整库跑一次一致性校验"的命令/定时任务：CLI 的 `validate` 只校验 pack manifest（`src/panoptes/cli.py:214`）；`scripts/check_claims.py:1` 是**文档文案门禁**（禁止"更快/更准"），不是证据库校验。
- 没有外键级检查（claim 指向的 observation 被删/跨租户、artifact 与对象存储对不上）；SQLite/DB 层也无 FK 约束（`claim_evidence` 无 REFERENCES，`migrations.py:472`）。
- 深推理路径不做 loop 的六不变量（只有 investigation loop 调用 `check_all`），所以"claim 写了但 observation 丢了"这类错误在 deep 路径不会被本地断言。

**验证程度**：门槛有单测（`tests/unit/test_loop_invariants.py`、`tests/unit/test_claim_state.py`）；**全库巡检不存在，故无法验证**。

**归因**：**工程层**（缺一个 `panoptes doctor evidence` / `validate store` 与定时巡检；门槛本身已具备）。

### 1.6 纠正语义：用户否定 → 旧证据标 mismatch → 重新取帧 → 写新证据（含版本）—— 部分，缺 mismatch

**我们有的**

- 纠正入口：`src/panoptes/platform/agent_api.py:1741`（`POST /api/agent/runs/{id}/corrections`，需 `expected_plan_version`，幂等键支持）→ `execution.py:433`（`create_correction`）。
- 纠正有两种执行：运行中**原地改图重查受影响节点**（`execution.py:456-540`），已终态则**新建 run 重跑**（`execution.py:542-586`）；两处都写 `reasoning_corrections`（DDL `migrations.py:754`）。
- **重新取帧**由重跑实现：新 run 走 controller → observe → 新 Observation（`controller.py:153` 起），旧证据不删。
- **版本关联**：完成后回填 `target_answer_version`（`execution.py:169`），纠正记录从 `queued` → `completed`；答案快照按版本不可变（`reasoning_answer_snapshots`）。
- 新 Claim 显式指向被更正的旧 Claim：`controller.py:1046-1048`（`value.supersedes_claim_id = prior_claim_id`），并附注释"纠错不覆盖历史"。
- 前轮被否前提继承：`core.py:1171`（`prior_refuted_premises`）→ `controller.py:123`。

**没有 / 做不到**

- **没有 mismatch 状态**：`ClaimState = Literal["unverified","suspected","confirmed","refuted"]`（`models.py:23`）；`CLAIM_TRANSITIONS`（`models.py:263`）也没有"旧证据失效"这一迁移。旧 Claim 仍以原状态可查、可被报告引用。
- **旧证据不被标失效**：`observations.superseded_by` 列存在（`migrations.py:1762`）但**无人写入**（`grep superseded_by src/panoptes/agent` 只命中注释）。
- **用户否定与证据脱钩**：`record_feedback` 只落 `reasoning_feedback`（rating/text，`claim_id` 恒为空，`review.py:385-419`），不改 Claim 状态、不触发重取帧；否定只能走 §1.6 的 corrections API。
- `loop/claims.py` 的 `revise()`/`ClaimHistory`（`loop/claims.py:41`、`:112`，含 `superseded_by`/`as_of`）**未被 src 任何模块导入**（只被 `tests/unit/test_claim_versions.py:35` 使用）→ 「仅桩」。
- 调查循环的答案契约有 `corrections[]`（`loop/transitions.py:352`），但恒为空列表（无写入方），`specs/033-agent-capability-system/validation.md:292` 自认"库层历史，未落 DB、未接 `_finish`"；且纠正代价是**整轮重跑**，没有"只重看该时段"的增量路径。

**验证程度**：纠正 API 与版本回填有集成/契约测试（`tests/contract/test_reasoning_async_api.py`）；`test_claim_versions.py` 是纯内存库层，**不代表生产路径**。

**归因**：**工程层**（状态机 + 证据失效标记 + 接线，均为纯工程；模型层不阻塞）。

### 1.7 多轮上下文继承 —— 已实现（实际"少看"效果未验证）

**我们有的**

- 会话内前轮事实：`src/panoptes/agent/memory.py:50`（`prior_state`），字段 `scanned_ranges / coverage / unseen / last_claim_id / refuted_premises`（`:36-44`）。
- 注入本轮：`src/panoptes/agent/core.py:1166-1171`；深推理拿 `prior_scanned/prior_claim_id/prior_refuted`（`core.py:555`、`controller.py:123`）。
- 追问不重看已覆盖区间：`controller.py:786`（前轮 `prior_scanned` 并入 fine ranges），提醒词注入见 `_memory_note`（`controller.py:608`）。
- 记忆/摘要/负发现可读、且负记忆过索引版本：`/api/videos/{id}/memory`（`agent_api.py:2802`），`negative_findings`（`migrations.py:706`）带 `index_version`，`controller.py:634`（`_drop_negative_windows` 丢弃过期窗口）。
- 调查循环侧更严格：按"视频 + 会话"取上一轮账本 `loop/store.py:97`（V27 `investigations.conversation_id`，`migrations.py:1979`），指纹判定后做**区间级失效**而不是整份丢弃（`loop/inherit.py:349`、`:586`；`loop/fingerprint.py` 七项指纹）。
- 聊天层沿用最近视频：`agent_api.py:692`（`context_video_id`）。

**没有 / 做不到**

- 没有"沿用前文结论"的强制引用：下一轮回答不强制把旧 claim 作为前提列出（只作为 prior 提示词/缓存）。
- 跨会话不继承（设计如此，`store.load_latest` 要求 `conversation_id`，`loop/store.py:97-107`）。
- 继承的**省时效果**没有指标：`specs/033-agent-capability-system/validation.md:73` 明写"继承后的追问是否真的少看"未验证；`specs/012-video-deep-reasoning/validation.md:62`（SC-011 追问成本 ≤50%）只有"不重看"的集成测试，无真实成本对比。

**验证程度**：`tests/integration/test_deep_reasoning_followup.py`（StubIndex/StubVision/StubInterpreter，`:17-52`）= **夹具级**；V27 有单测（`tests/unit/test_loop_inherit.py` 等）。真实网关多轮未跑。

**归因**：**工程层已完成主体**，差的是效果验证与"旧结论显式引用"的展示。

### 1.8 覆盖声明：哪些时段看过 / 没看过 / 只看了索引 —— 已实现（我方最强项之一）

**我们有的**

- 三粒度模型：`src/panoptes/agent/reasoning/coverage.py:99`（`build_coverage`），`:57`/`:70`（`fine` 优先，`index_only` 次之），`:79`（gaps），`:174`（counts 分段统计），`:193`（`statement` 生成"细看 X 段、仅索引 Y 段、未查看 Z"）。
- 深推理的覆盖来源真实：`controller.py:802`（`_coverage`：fine 窗口 + coarse→`index_only` + 索引段 `index_only` + 实际帧时刻算有效 fps，注释明确"粗看不得支持否定结论"）。
- 覆盖声明进答案：`compose.py:204-224`（`coverage_statement` + `limitations`），`:110`（`fully_watched` 决定能否否定），`:160`（覆盖不足时禁止否定）。
- 严格六分区账本（调查循环）：`src/panoptes/agent/loop/coverage.py:7-12`（inspected/measured/sampled/indexed/failed/unknown 及各自可下的结论）、`:37`（LANES）、`:363`（`describe` 写进 limitations）。
- 工具载荷限制口径：`src/panoptes/agent/eyes_tools.py:247-248`（`coverage.scope = "window_only"`），`describe` 禁止把单窗口说成全片（`eyes.py:360`）。
- A2 回答的未看声明是**确定性生成**、不靠模型自觉：`core.py:743`（`not_fine`）、`:764`（unseen 列表）、`:780-782`（`unseen/not_fine/coverage_map` 进答案）。
- 对外可查：`GET /api/catalog/{video_id}/coverage`（`platform/catalog_api.py:51`）；前端"实际覆盖"面板（`web/app/reasoning-workbench.js:630`）。

**没有 / 做不到**

- 覆盖只描述"本次/本会话"，不做跨会话累计视图（除调查循环账本外）。
- 抽样密度是"窗口内有效 fps"，不是逐帧清单；不能回答"第 8372 帧看过吗"。

**验证程度**：覆盖有单测/属性测试（`tests/unit/test_coverage.py`、`tests/property/test_coverage_partition.py`）、契约（`tests/contract/test_catalog_api.py`）；真实长视频的覆盖率统计未验证。**这是本仓库质量最硬的一段**：不变量挂在写入路径（`loop/snapshot.py:53` 调 `check_all`），不是只写在测试里。

**归因**：不构成差距；属**我方优势**（见 §3）。

### 1.9 成本与耗时记录 —— 部分

**我们有的**

- 逐调用账本：`src/panoptes/agent/reasoning/costs.py:11`（`ModelCallRecord`：model/profile/prompt_version/round/frames/tokens/amount/amount_status/started_at/ended_at/error_code），汇总 `:74`（任一调用金额未知 → 整体 `amount_status="unavailable"`，**不把未知当 0**）。
- 深推理每轮耗时：`controller.py:416`（`latency_ms` 记在 round 上）；RunRecord 步骤级 `latency_ms`（`run_record.py:60`）。
- 预算与控制：`reasoning/budget.py:19`（rounds/frames/vision_calls）、费用上限 `controller.py:1111`（超限终止，单价不可用时降级并声明）。
- 轨迹里可读：`trace_v2.py:121-124`（`model_calls[] + cost`）；run 视图 `execution.py:315`；run 事件 `cost_updated`（`run_events.py:16`）。
- 调查循环的成本报表：`/api/investigations/{id}/cost`（`platform/investigations_api.py:239`，按能力归因 + SC-012 达标判定 + 无账本时显式 `available=false`），账本 `loop/cost.py:110`（reconcile）、`loop/state.py:307`（`cost_entries`）。
- 前端明确"未知成本 ≠ 免费"：`web/app/reasoning-workbench.js:92`、`:662-664`。

**没有 / 做不到**

- **深推理金额通常拿不到**：视觉适配器只回 tokens（`reasoning/adapters.py:124`），不填 amount → `amount=None`、`amount_status="unavailable"`（`costs.py:77`）。我们没有单价表。
- **A2（ReAct 取证环）把金额写死 0.0**：`agent/core.py:788`（`"amount": 0.0`），且该 cost 字典没有 `amount_status` 字段 → 下游无法区分"真 0"与"没记"。
- 没有独立 `model_calls` 表（只在 RunRecord/trace JSON 与事件里，无按模型/租户聚合），整轮墙钟只隐含在 `created_at/updated_at`，没有显式 `elapsed_ms`（超分有 `duration_ms`，`superpod/costs.py:35`；深推理没有）。
- `specs/012-video-deep-reasoning/validation.md:60`（SC-009）自认"实际视觉+解释调用曾少记，完整真实调用/金额未测"。

**验证程度**：预算/上限有单测（`tests/unit/test_harness_budget_enforced.py`）；成本报表有契约测试（`tests/contract/test_investigation_cost.py`）；**真实金额从未验证**。

**归因**：**工程层**（单价表、`model_calls` 表、A2 口径）+ **现实约束**（网关不给价，只能 `unavailable`）。

---

## 2. 差距归因

### 2.1 模型层：通用 VLM + 现有工程补不上

| 差距 | 为什么不是工程能补 | 我方证据（能力上限在哪） |
|---|---|---|
| 整片"一次粗析"的语义质量 | 需要模型一次吃下长视频并稳定输出章节级语义；我们的做法是分窗观察，窗口间语义不连续，靠工程拼不出"没看过的地方写了什么" | `controller.py:786-799`（粗看≠细看）、`observe.py:111`（逐窗口调用）；45–60 分钟未验证（`validation.md:57`） |
| 细粒度画面判读（接触/遮挡/小目标） | 42.58s 路口 deep 实测仍看不出 4.333/17.5s 接触，靠提示词与放大仍失败；这是视觉分辨率与帧密度的物理上限 | `AGENTS.md` 026 段实测（"deep 在 42.58s 仍没看出 4.333/17.5 的接触"）与 2026-11-01 晚"口径冲突"条（连续观察判"未接触"，ROI 精看/L4 测量才判接触） |
| 开放问题的自主定性（"到底有没有事故"） | 模型只能给"疑似+时间+还看不清什么"，不能给事故定性；我们刻意不让它冒充 confirmed | `core.py` 开放探索路径（028）与 `AGENTS.md` 028 段实测（"疑似碰撞，不支持已确认"） |
| 纠正意图的自然语言理解 | 目前纠正靠结构化 body（`kind ∈ entity/premise/evidence/scope` + `text`，`execution.py:433` 起），模型只把它拼进重跑问题，不理解"我指的是哪条证据" | `execution.py:454-455`（`corrected_text` 拼接，标注 unverified input） |
| 资源语义元数据（自动摘要/标签） | 需要模型给每个资源生成语义描述；我们用 `free_segment_v1` 只给时间与变化分 | `segments.py:23`；`videos` 无描述字段（`db.py:185`） |

### 2.2 工程层：我们没做 / 做了一半，可追赶

| 差距 | 状态 | 缺什么（可执行） |
|---|---|---|
| 资源 `resource_id` 与同步 | 缺失 | 外部 ID 映射列、同步 worker、元数据重探接口 |
| 整片 coarse 产物 | 缺失 | 把 `temporal_segments` + 窗口观察收成一份带章节的 artifact（数据都已有） |
| 帧区间 HTTP API | 部分 | `/frames?start&end&fps` 清单化 + 复用 `frame_cache`；`/api/evidence` 接 `start_s/end_s`（store 已支持） |
| 问题编号 `qa_*` | 缺失 | question 主表 + 证据按问题聚合查询；answer snapshot 已按版本，只差编号维度 |
| `mismatch`/证据失效 | 缺失 | Claim 状态机加 `mismatch`（或 `retracted`）+ `observations.superseded_by` 写入 + 报告层读失效 |
| Claim 版本接线 | **仅桩** | `loop/claims.py` 未落 DB（`validation.md:292`）；接线后才有 `as_of` 复现 |
| 全库一致性巡检 | 缺失 | `panoptes doctor evidence` / `validate store`：claim↔observation↔artifact↔对象存储 + 跨租户 |
| 成本金额 | 部分 | 单价表 + `model_calls` 表；修 A2 `amount: 0.0` 口径（`core.py:788`） |
| 追问省时指标 | 缺失 | 同一问题"有/无继承"的对照实验（成本/调用数/未看比例） |

### 2.3 口径不同，不算缺失但要说清

- **没有 wiki/知识库形态的 store，也没有 `resource_id`**：我们是 evidence/claim 关系库（`evidence/`），资源主键是 `video_id`（`v_x` 前缀，`app.py:777`）且与任务/证据强绑定；友商的 `wiki validate` 在我方对应"写入门槛 + 不变量"，换成 `resource_id` 只是命名与映射。
- **不做实时**：本平台定位事后深度取证（`AGENTS.md` boundary `bc_no_realtime_claim`），友商轨迹若含实时资源同步，我方不追。

---

## 3. 我们比友商强 / 不同的地方

1. **确定性测量与"测量优先"**：像素级间隙唯一口径 `gap_scan.v1`（`src/panoptes/signals/gap_scan.py:40`，适配层 `agent/tools/measure.py:3`），几何 `perception/geometry.py:160`（`pair_geometry`）/`:225`（`bbox_gap`）/`:279`（`scale_ttc`）；`evidence/binder.py:1-8` 明写"测量优先，模型原话只作佐证，冲突时并列不升级"。
2. **Claim 发布门槛是硬的**：confirmed 需 ≥2 独立证据（`models.py:229`）、高风险必须人审、confirmed 必须带 citation；独立证据按"帧/能力"去重（`store.py:305`）——不是"模型说了就算"。
3. **覆盖账本 + 六条不变量挂在写入路径**：`loop/invariants.py:11-19`、`:194`，由 `loop/snapshot.py:53/72` 每次快照调用；这使得"宣称比实际看得多"在运行期被抓（I6）。
4. **裁决三态与失败独立**：`agent/verdict.py:5-21`（`confirmed/rejected/unreviewed`，`unreviewed` 对应 VSS 的 verification-failed 绝不等于 rejected）、`:43`、`:107`（unreviewed 必须带 reason_code）、`:307`（按档位统计）；真实网关验证 SC-005 = 0.026 ≤ 0.333（`specs/031-adjudication-contract/validation.md` §2）。
5. **场景门禁与 `capability_gap`**：不适配就拒绝而不是硬跑——`agent/scene_guard.py:28`（`PACK_DOMAINS`）、`:148`（`fit`）；确认时 422 且不消耗确认令牌（`agent_api.py:1286`、`:1307`、`:1311`）；铁路自动改走 `rail_intrusion`（`agent_api.py:1300-1306`）。
6. **诚实降级写进代码不是口号**：观察失败不返回空观察冒充"没有"（`observe.py:5-8`），失败区间单列（`coverage.py:79` + `loop/coverage.py:11`），记忆撤回把报告标 `stale` 而非改写（`memory_withdraw.py:9-11`），成本未知显式 `unavailable`（`costs.py:74-86`）。
7. **双语是构造期硬约束**：`LocalizedText` zh/en 任一为空即失败（`evidence/models.py:40-56`）；`scripts/check_i18n.py` 门禁。
8. **可审计轨迹与同源报告**：`run_events` 事件类型白名单 + payload 白名单（`run_events.py:10-50`）、SSE/JSON 双形态（`agent_api.py:1624`）、答案快照按版本不可变（`migrations.py:748`）、报告只取固定快照（`review.py:35` 起 `create_report`）、`run_record` 记录"谁/意图/版本/证据/成本/降级"。
9. **资源库之上的检索**（友商轨迹未体现）：词法 + 视觉 RRF（`rrf_fused_v2`）、片段合并、空间视图（`specs/004`、`specs/010`）——这是"资源库"到"能用"的差别。

---

## 4. 验证状态矩阵（fixture ≠ 真实网关）

| # | 能力 | 单测/夹具 | 真实网关 | 结论 |
|---|---|---|---|---|
| 1 | 资源元数据/资源库 | 有上传体检集成测试（本次未执行） | 真实媒体本机 ffprobe（非网关） | 机制可用；同步能力不存在 |
| 2 | 粗析分段 | 有分段/定位/契约测试（未执行） | **未跑**（45–60 分钟长视频未验证） | 仅 fixture 级 |
| 3 | 帧查询 | 有帧/媒体契约测试（未执行） | A2 取证环在真实网关跑过窗口（025/027），**API 区间查询不存在** | 工具级真实、API 级部分 |
| 4 | 问题级存证 | claim/observation 真实 DB 单测 | 深推理 claim 落库仅桩测试 | fixture 级 |
| 5 | store 校验 | 有不变量/claim 门槛单测（未执行） | 不适用（无全库巡检） | 门槛可用、巡检缺失 |
| 6 | 纠正/版本 | 纯内存 `test_claim_versions`（未接线） | corrections API 有契约测试；**真实纠错未跑** | 部分 + 仅桩 |
| 7 | 多轮继承 | `test_deep_reasoning_followup`（Stub*） | **未跑**（033 validation §P1-C 自认） | fixture 级 |
| 8 | 覆盖声明 | 有单测 + 属性测试 + 契约（未执行） | A2 真实网关回答带窗口声明（025 §2） | 最强；长视频覆盖未验证 |
| 9 | 成本/耗时 | 预算/账本单测、成本报表契约 | 真实金额未记（`unavailable`） | 机制级 |

---

## 5. 最小追平清单（按性价比排序，均不改模型）

1. 修 A2 成本口径：`core.py:788` 的 `amount: 0.0` → `None + amount_status`（避免"免费"误读）。
2. 接口补三处：`/api/evidence` 透出 `start_s/end_s`（store 已实现，`agent_api.py:2289`）；新增 `GET /api/videos/{id}/frames?start_s&end_s&fps` 清单化区间帧；`qa_*` 问题编号与按问题查询（run_id/answer_version 已有）。
3. `mismatch`/`superseded_by` 语义：`models.py:263` 状态机 + `observations.superseded_by` 写入 + 报告读失效。
4. 把 `temporal_segments` + 首轮窗口观察收成 `coarse file` artifact（数据齐，只缺产物定义）。
5. `panoptes doctor evidence`（claim↔observation↔artifact↔对象存储 + 跨租户）接 CI；单价表 + `model_calls` 表把成本从 `unavailable` 变可核对。

**一句话**：友商轨迹里的 9 项，我方**没有一项是从零缺失**；真正的差距是**产物化与接口化**（coarse 文件、qa 编号、区间帧 API、mismatch 语义、全库校验、成本金额），而**覆盖声明、确定性测量、可审计 Claim、场景门禁**这四项我们已经领先——这些都是工程可追的，不需要换模型；换模型也补不上"模型看不出接触"和"整片一次粗析"这两件事。
