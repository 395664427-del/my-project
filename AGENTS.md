# AGENTS.md · 给 AI 编码代理的仓库说明

你是本仓库的编码代理。先读：

1. `.specify/memory/constitution.md`（硬约束）
2. `docs/architecture.md`（当前实现边界与数据流）
3. `docs/agentic-video-platform/architecture.md`（011 目标架构；图见同目录 `architecture.html`，
   目录与依赖规则见 `structure.md`）
4. 当前 feature 的 `specs/NNN-*/spec.md`、`plan.md`、`tasks.md`

## 不可违反

- **绝不提交/打印/读取外泄**：`.env`、`var/secret.key`、`var/jwt.key`、`var/media.key`、
  `credentials/`、`oauth/`、任何真实 API Key。不要 `git add -A`。
- **凭证纪律**：模型 Key 只经运行时内存/加密库；日志、审计、报告、测试快照不得出现明文。
- **租户隔离**：新增查询必须同时带 `tenant_id + user_id`（内容）或 `tenant_id`（配置）；
  跨用户/跨租户与不存在同形 404。
- **诚实降级**：失败不得写成“未检出/成功”；agent 回退必须带 `engine` 与原因。
- **双语**：新增用户可见字符串必须同批补 zh/en。
- **场景包边界**：领域词汇/阈值/提示词放 `scenario/packs/`，不要写进 P0–P6 或平台层。

## 修改前检查

```bash
ruff check src tests
pytest tests/unit -q
```

改平台/任务/存储后跑：

```bash
pytest tests/integration tests/contract -q
python web/tools/smoke.py
```

## 当前真实状态（不要夸大）

- 003 平台后端：功能完整，云部署安全门已在本轮补齐（SSRF/登录限流/Cookie/子进程隔离/Compose 收口）。
- 002 Agent 运行时：**部分实现**。已落地 harness（`agent/harness/`：角色/工具规格/策略/预算/
  会话/运行记录）、对话 ReAct、证据帧 OCR/VQA、Opsis **P2** 裁决与 `agent_runs/steps/decisions` 落库；
  **未落地** P0/P1/P3–P6 阶段内 agent 裁决、Skopos 检索数据面（004）、跨轮上下文引擎、任务规划。
  不要把确定性 P0–P6 管线说成“agent 全链路调度”。2026-10-20 真实 5 段种子验证：
  harness 通过，但事件级召回未达 SC-001（见 `specs/002-agent-runtime/validation-2026-10-20.md`）。
- 002 通用工具：assistant 现有时间/计算/联网搜索/受控抓取/能力自描述（全部只读，`agent/general_tools.py`）；
  联网工具可用 `PANOPTES_AGENT_WEB_SEARCH/FETCH` 关闭，web_fetch 做公网/端口/重定向/体积收口，
  外部内容视为不可信。写操作（发起分析/导出/处置）仍未做成 chat 工具，需 UI 确认。
- 001 公路风险快速链路：`road_debris` / `wrong_way` **已实现并本机实跑**（L0 → L1 小模型候选 →
  P2 大模型复核 → P6 六章报告），实测抛洒物约 7s、逆行约 20s。小模型为 YOLOX-S ONNX +
  MOG2/亮斑；权重不随仓库提交，部署前跑 `scripts/fetch_smallmodel.sh`。**未实现**多摄像头
  轨迹/作案路径推演、3–5 分钟长时深析；抛洒物只覆盖固定机位，夜间逆行只有车灯时结论必须保持
  “疑似”。不要把快速链路说成完整 agent 工作流。
- 008 交通事故识别质量：**感知层骨架已落地**（`src/panoptes/perception/`：场景路由、D-FINE/YOLOX 检测适配、ByteTrack 风格跟踪、几何、GrabCut 掩码接触、确定性决策、ROI 裁片；事件 v3/观影包 1.1）。
  **已验证**：摩托车—MPV 正样本零提示确认（接触 1.75s，gap 0，impact true，测量有效）；白车超车硬负样本未 confirmed；
  单元/契约测试与 fixture 评测门禁通过。
  **2026-10-22 新增**：单方事故轨迹检测（`perception/single_party.py`，`impact_kind=barrier|rollover`；撞隔离墩样本在真实轨迹上检出）、
  同车道追尾 `sustained_contact` 边界（并排挤压不得 confirmed）、接触时刻回填、P5 奇数高度渲染修复、AR HUD 收拢到左下角。
  **未验证/未落地**：D-FINE 11 类权重（当前 YOLOX 6 类兜底）、30 段 VRU 召回、真实翻车正样本、同车道追尾正样本、
  ≥5 分钟长视频、真实 60 段分层评测、VLM 裁决的真实网关回归、单方事故的整条 P2–P6 真实网关重跑。
  不要把 fixture/synthetic 测试说成真实召回结论。
- 004 检索：**P0/P1 文本 + P2/P3 视觉已实现，模态仍不全**。`src/panoptes/retrieval/` 已落地事件/报告文本索引、
  词法检索（`lexical_v1`）、任意视频入库抽帧（`source_type=ingest`）、跨模态余弦（`clip_cosine_v1`）、
  词法+视觉 RRF（`rrf_fused_v2`）、库视频场景标签词法命中（`lexical_label_v1`）、视频级 `groups`、
  片段级 `clip`、事务性 outbox、历史任务回填、`/api/search`、`/api/search/capabilities`、
  `/api/index/status`、`/api/videos/{id}/index` 与受权播放/帧读取；前端检索页支持文/图/视频三模式，
  不再做本地关键词过滤。
  **默认编码器（2026-10-23 起）为 `google/embeddinggemma-2`**（740M，768 维，`omni_v1`；文本走
  query/document 非对称 prompt，图像/视频帧同一空间）；SigLIP 2 base 224 int8 ONNX 保留为 legacy 代际。
  权重在 `var/models/embeddinggemma-2/`（整体 gitignore），换型后用 `scripts/reindex_library.py` 重建，
  质量对照用 `scripts/eval_retrieval.py`。**未实现**：原生视频整段向量、音频塔、误报记忆、语义去重、
  场景包路由、pgvector（向量仍存 `index_vectors.vector_json`）、查询图片 24h 资产库、`services/embed` sidecar。
- 010 检索空间视图：**已实现**。`retrieval/space.py` + V5 `space_projections` 表给出按属主的离线
  二维投影（`pca64_tsne2_v1`，缺 sklearn 退化为 `pca2_v1`），`GET /api/index/space` 返回点云与簇，
  `POST /api/search/space` 复用同一次检索打分并追加逐记录余弦与查询落位；前端 `web/space.html`
  从检索页进入。**边界**：投影只做展示，不参与评分/排序（有单测门禁）；索引或编码器换代后返回
  `status=stale`，需手动跑 `scripts/build_space_projection.py` 重建，未做自动触发；二维距离不等于
  相似度，亮度是按查询归一的显示量，读数必须同时给原始余弦。语音仍为 0 点（音频塔未加载）。
  能力接口必须按 active profile 如实声明；视觉分是余弦，不是概率；阈值仍是初值、未跑 SC-016 标注查询集，
  不得宣称语义检索准确率。
  语料只登记不下载（媒体不入 Git/LFS）；本地演示语料放 `var/demo_corpus/`（当前 254 个片段 + 44 张查询图，已被忽略；抓取/入库/打标脚本在 `scripts/`）。
- 006 评测：规格阶段。
- 011 统一 Agent 入口：**实现任务全部完成（137/137）**；真实质量与网关验证仍有缺口。`/api/agent/chat`（A0–A4 意图/档位/计划确认）、
  Observation/Claim/Citation、Pack/Recipe（traffic + water_level draft）、能力清单/路由、
  Event v4、预警状态机、多视频 dossier、部署 profile/edge 冲突、MCP/A2A 最小适配器、CLI `agent`。
  首屏/对话/全局指令已统一走 `/api/agent/chat`；UI 只有 **Agent 一种模式**，删除档位切换，
  用户只选模型档案。**宪法 IX**：A0–A4/P0–P6/L0–L4 是内部成本/证据策略，不是拒绝用户的闸门；
  显式档位直接执行，缺对应 Recipe 时返回具体 `capability_gap` 并用 A2 抽样帧替代，不再拿默认
  事件检测顶替。A3 确认后 RunRecord 关联 `task_id`，报告页显示 Agent 轨迹。`LLMClient` 的
  `max_retries=0` 现在仍会发出一次请求（此前 A2/意图模型因此被误报 `model_error`）。
  **A3 仍提交既有 P0–P6**（Recipe 不驱动引擎内部阶段）；A2 只观察抽样帧，不是全视频人数统计；
  MCP/A2A 无官方 SDK 互通；`gt_v2` 5 段不足以证明 SC-005/015/016；未跑真实网关 A3 回归。详见
  `specs/011-agentic-video-platform/validation.md` 与 `tasks.md`（137/137 勾选；未验证项见 validation §5）。
- 012 视频深度推理：**代码与 fixture 级验证完成，真实评测未跑**。落地的是“可寻址 + 可审计 + 有界”：
  V13 `temporal_segments` / `memory_summaries` / `negative_findings`、`free_segment_v1` 免费信号分段
  （2 fps、块扫描与断点续建）、`/api/videos/{id}/segments|memory|segment-index`、`/api/agent/runs/{id}/trace`、
  CLI `index segments` / `agent trace` / `eval deep`、`agent ask --deep`；控制器（`agent/reasoning/`）
  三轮上限 + 每轮 locate/observe/link/assess，槽位充分性、覆盖声明（细看/仅索引/未查看）、
  假前提覆盖门禁、事件链 observed/inferred、计数遮挡保护、追问增量覆盖与 Claim 版本都已有单测/集成测试。
  聊天框默认 **auto（自动判档）**：不预设快/深，由 `agent/routing.py` 按提示词/题型/索引状态/视觉可用性
  判定并逐条给出理由码（A0 直接答、A1 检索、A2 单轮或深推理、A3 计划+管线、A4 多视频），
  判定结果随回答的 `routing` 字段返回并显示为协同链第一步；显式 **视频分析** / **深度推理** /
  **交通流统计** / **区域监测** 仍可直接选择（宪法 IX）。首页单按钮循环 自动→视频分析→深度推理，
  同一会话追问沿用最近视频附件（`context_video_id`），聊天页可下拉切换会话内视频，不必重复上传；
  **路由事实可审计但未评测**：`routing.signals` 只记录本轮真正读过的信号（没查的留 null），
  auto 判档的准确率没有标注集，不要把它说成"已验证的智能路由"；
  顶层 `mode=deep` 对单视频 observe/analyze 强制 A2，报告/全流程/多视频仍走 A3/A4；`mode=analysis`
  关闭自动深推理。**未做**：索引预检/自动建索引、异步进度（前端超时已放到 330s）、按次成本预览。
  **未验证**：真实网关下的准确率/时序误差/成本、45–60 分钟真实长视频、`dr_v1` 仅 60 题草稿（只有 T2
  有 gt_v3 时刻，无 10 段 5–15 分钟视频）、消融未跑、`gt_v2` 回归未跑。T3 未接 ROI 自动探测，T7 多视频未接，
  `unsupported_presupposition` 未自动判定。详见 `specs/012-video-deep-reasoning/validation.md`。
  **不得**把 fixture 结果说成 MINERVA 类准确率或“看完一小时视频”。
- 013 交通流统计（flow_stats）：**产品链路已落地，GT 评测待人工标注**。`analysis_mode="statistics"`
  第四场景包（`scenario/packs/flow_stats.py`）：确定性管线 `pipeline/stats_pipeline.py`
  （2fps 采样 + 3×3 切片检测 + 车辆/行人双跟踪 + 停车段状态机）→ `perception/stats.py`
  纯函数台账 → 双语报告（截图画廊）+ `pipeline/render_stats_video.py` 统计 HUD 标注视频
  （zh 字体内置 Noto Sans SC OFL）。入口：CLI `panoptes stats` / 平台 mode="statistics" /
  聊天 Recipe `flow_stats.ledger.v1`（统计类意图自动路由，宪法 IX）。US4 裁决
  （`agent/stats_adjudication.py`）有界可留痕，网关缺失如实"未复核"。实测：184s 道口片段
  371/132 与原型一致、重跑 diff 为空（SC-005）、端到端 ≈4.7min。平台前置已落地：
  已鉴权媒体/产物只读 GET 豁免会话限流、任务页标注/原始视频切换。
  **未完成**：GT v1 人工标注（T033，阻塞 SC-001/002/003）、eval 基线未出、聊天执行桥
  （Recipe 已声明可路由，runtime handler 桥接待接）、密集队漏检/大车多 ID 未收敛。
  **不得**把台账数说成精确车辆数（是轨迹数），不得把"未复核"说成"已复核"。
- 014 区域闯入监测（zone_intrusion）：**产品链路已落地，GT 评测待人工标注**。
  `analysis_mode="monitoring"` 第五场景包（`scenario/packs/zone_intrusion.py`）：确定性管线
  `pipeline/zone_pipeline.py`（2fps + 6×6 切片人员检测 + 低分建轨跟踪 + 区域脚点包含状态机
  `perception/zone.py`）→ 闯入事件时间线 + 逐事件截图对（裁剪+全景）+ 双语巡检记录 +
  `pipeline/render_zone_video.py` 区域 HUD（多边形/红灰框/列车横幅三态）。列车在场两级判定：
  `signals/train_presence.py` 免费信号提议 → `agent/zone_adjudication.py` 大模型逐区间三态裁决
  （confirmed/rejected/unreviewed，**视觉调用必须走 fast 模型**——strong 收图 400）。
  入口：CLI `panoptes zone` / 平台 mode="monitoring"（zones 必填 422）/ 聊天 Recipe
  `zone_intrusion.watch.v1` + mode="monitoring" 桥（缺区域明示默认示例区域）/
  区域预设 API `/api/videos/{id}/zones`（V15 迁移）。评测 `panoptes eval zone-intrusion`。
  **已验证**（真实网关回归，SC-008 初值集 3/3）：v1 真列车区间被确认（附原话）、v2/v3 手持
  晃动误报被否决；区域内行人滞留 13.0–14.5s 事件稳定检出（conf 0.56–0.83）。
  **未完成/未验证**：GT 标注（SC-001 事件级 P/R 未验证）、≥3 分钟视频 SC-003 实测（短片段
  4.6–7.4× 为固定成本主导，检测部分 3.2×）、web 首帧绘制区域 canvas UI（预设可经 API/聊天
  创建，绘制前端待补）、主体合并（ID 碎片化夸大事件数，如实声明）、夜间/雨雾未验证。
  **不得**把裁决三态说成列车检测精度，不得把固定成本外推说成实测性能，手持机位不保证
  列车判据可靠（免费信号误报靠大模型否决兜底）。

- 任务执行可见性（013/014 + 平台）：两条台账管线**逐阶段发终态**（`scan/ledger/crops/report/hud`
  的 done/failed + `facts` 计数），旧进度文件在解析侧按阶段顺序归一（后续阶段已开始 ⇒ 先前阶段已完成），
  所以跑完的任务不会再显示"进行中"；平台阶段集合按 mode 路由（`derive.FLOW_STAGE_ORDER`），
  统计/监测任务不再画 P0–P6。对话入口（`/api/agent/chat` 的 statistics/monitoring 分支）
  会先写 RunRecord（Recipe 步骤 + `task_id`）再提交队列，任务终态由 `tasks._finish` →
  `run_record.sync_task_status` 同步；启动恢复只重放带 `async_context` 且无 `task_id`
  的异步深推理记录（此前后者会把 A3 计划记录误改成 failed）。
  报告页对**提交页直提**（没有 Agent 轨迹）如实说明，不再暗示"改版不兼容"。

## 提交前

- 按主题分组；设计稿/截图/原型不要和代码混在一个提交。
- 涉及提示词/模型/管线参数：附 `gt_v2` 回归对比表。
- PR 使用 `.github/PULL_REQUEST_TEMPLATE.md`。
