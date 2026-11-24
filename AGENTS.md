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
  **2026-11-01 真实网关端到端**（`jilin_tonghua_rear_end.mp4`，42.58s/1280×720/1022 帧，本机平台
  `mode=analyze` + 真实模型网关）：跑通 P0–P6，总耗时 **8m27s**（P0 3.5s / P1 0.9s / P2 14s /
  **P3P4 7m17s 本地测量零 token** / P5 44s / 渲染 8.2s），**5 次模型调用、9,758 输入 + 1,246 输出 token**，
  产出 3 个事件（确认 2 / 疑似 1）、14k 字双语报告 + AR 标注视频 + 关键帧大图 + 证据包；
  evt_003 主动标「测量无效（两轨迹落在同一物体）」，未硬凑。**这是单段视频的定性结果，没有 GT，
  不构成召回率/准确率结论**；演示脚本见 `docs/general-video-agent/DEMO-90S.md`。
  **2026-10-22 新增**：单方事故轨迹检测（`perception/single_party.py`，`impact_kind=barrier|rollover`；撞隔离墩样本在真实轨迹上检出）、
  同车道追尾 `sustained_contact` 边界（并排挤压不得 confirmed）、接触时刻回填、P5 奇数高度渲染修复、AR HUD 收拢到左下角。
  **未验证/未落地**：D-FINE 11 类权重（当前 YOLOX 6 类兜底）、30 段 VRU 召回、真实翻车正样本、同车道追尾正样本、
  ≥5 分钟长视频、真实 60 段分层评测、VLM 裁决的真实网关回归、单方事故的整条 P2–P6 真实网关重跑。
  不要把 fixture/synthetic 测试说成真实召回结论。
- 004 检索：**P0/P1 文本 + P2/P3 视觉已实现，模态仍不全**。`src/panoptes/retrieval/` 已落地事件/报告文本索引、
  词法检索（`lexical_v1`）、任意视频入库抽帧（`source_type=ingest`）、跨模态余弦（`clip_cosine_v1`）、
  词法+视觉 RRF（`rrf_fused_v2`）、库视频场景标签词法命中（`lexical_label_v1`）、视频级 `groups`、
  片段级 `clip`、**同视频相邻片段合并 + 过短片段补到 1s（`_merge_adjacent_clips`，学 VSS 的 clip 合并规则）**、
  事务性 outbox、历史任务回填、`/api/search`、`/api/search/capabilities`、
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

- 016 视频/大图并行分析（superpod）：**代码、契约与 fixture 级验证完成；真实评测部分完成**。
  执行面在引擎子进程内并行（不新增平台级子任务）：`agent/superpod/`（计划/图/调度/池/协调/合并/覆盖/成本/缓存/产物/卫星/编排）
  + `geo/`（栅格/切片/坐标/合并）+ V16 三表 + `/api/superpod/*` + `web/superpod.html` +
  CLI `superpod run|trace|baseline|eval|cancel`。默认粒度 15s 片段/1fps（零模型调用），
  窗口细看 3–5s/8–16 帧/次，帧级只作为 L3 升档且必须带子问题/ROI/触发器；
  L0 覆盖 100% 时长且预算=1 也不跳过；冲突双方保留、`confirmed` 需细看覆盖 +（测量或 ≥2 独立证据）+ 原话；
  卫星 512–1024px/20% 重叠 + 父图坐标并集融合，无 CRS 只出像素坐标，>200MP 显式拒绝。
  **2026-10-30 真实卫星实测**（Maxar Open Data，两幅 GeoTIFF，112.9MP/11.5MP；本机 14 CPU）：
  `RasterReader` 修复后 320 tiles 读取 267s→0.1s；产品级 320-tile 扫描 1/2/4/8 并发
  15.8/14.7/12.9/11.6s（YOLOX 407 个目标，含 bottle/broccoli 等误报）；纯视觉找船 16 tiles
  1/2/4/8 并发 39.0/17.3/8.6/5.2s，首次命中 5.6/3.6/2.2/2.2s；YOLOX 门控的 30-tile 港口搜索
  11 次视觉调用/8.9s，视觉看到约 6 艘船但**没有进入结构化目标列表**（检测器漏检）。
  已加 `detector_unverified` 降级：YOLOX 等非卫星检测器配置标 `partial`，不得把 0 命中当无目标。
  **2026-10-30 平台图像入口已补齐**：V17 给 `videos` 加 `media_kind`/`media_meta_json`；
  `POST /api/superpod/images` 上传栅格（GeoTIFF/TIFF/PNG/JPEG/WebP/BMP，读尺寸/仿射/CRS），
  `POST /api/superpod/runs` 接受 `media_kind=image` 并把 `detector`/`vision`/`--image` 交给子进程；
  前端 `web/superpod.html` 有“新建并行分析”表单（视频选择/影像上传），聊天页新增 `superpod` 模式；
  无检测器但开启视觉时按 tile 顺序抽样（受预算限制），不再零候选直接结束。
  **未验证**：真实 1 小时视频、真实卫星目标级 GT/召回、DOTA 类卫星检测器、8K/多波段真实影像、
  `gt_v2` 回归、真实模型消融、平台图像入口的真实浏览器/S3 后端；SC-001/005/013/014 仍是 provisional；
  多机/多协调器不在 v1。**不得**把 fixture/单次样本数字说成召回/加速结论，也不得说成
  “已实现 agentic 视频分析”。详见 `specs/016-video-agent-superpod/validation.md` §2.1（含平台图像入口 E2E）。

- 017 在线视频运行时（live，**O0 在线底座，设计与规格完成、代码未动**）：
  `specs/017-live-video-runtime/`（spec 58 FR / 22 SC；plan / research R1–R13 / data-model V18–V19 /
  contracts 3 个 JSON Schema + api + ui / quickstart / design/frontend + `web/duty.html` + `web/app/views/duty.js` + `web/app/duty.css`）。
  5 个口径（Q1–Q5）仍待用户拍板，SC 阈值全部 `provisional`；`tasks.md` **116 项**（2026-11-01 `/speckit-analyze` 补口后：87 → 116，覆盖 12 条零覆盖 MUST 与 5 条 SC；
  按 US1–US6 分阶段，全部未勾选）。宪法已修订至 **v1.3.0**（Principle III = 判别式做测量、通用模型做语义；X = 决策权归属、XI = 记忆与时间线一等产物、XII = 轨迹单一事实源），
  原 CT-1 阻塞解除。
  **后端与运行时未动**；已落地**前端最小页面**（`web/duty.html` + `web/app/views/duty.js` +
  `web/app/duty.css` + `APP_NAV/nav.duty`，沿用 tokens.css，未连后端时用演示数据并显式标注）。
  **全站 v2 视觉体系**（全浅色 + HarmonyOS 对齐）：新增全局层 `web/app/harmony.css`
  （21 个 HTML 在 `proto.css` 之后加载，只做底色/圆角/阴影/按钮/输入/动效/表格/徽章/空状态统一，不改布局），
  `tokens.css` 增 `--h-*` 层并把语义色改为 `#E84026 / #ED6F21 / #64BB5C`；顶栏不再显示页面标题
  （页面 h1 是唯一标题，沉浸页 `analysis/report` 用 `body.keep-title` 保留顶栏标题）。
  体系、组件规则、逐页状态与截图见 `docs/frontend-visual-system.md`。
  另新增 `scripts/fetch_datasets.py`、`scripts/import_ucf_crime.py` 两个数据脚本。
  设计输入在 `docs/general-video-agent/00–10`，交接快照见 `docs/general-video-agent/HANDOFF-2026-10-31.md`。
  **不得**说"实时链路已实现"；**未验证**：首警 p95 ≤5 s、带宽 ≤30 KB/s/路、4 路资源占用、FA/24h。
  前置：宪法 Principle III 修订（边缘判别式模型做测量）。

- 任务执行可见性（013/014 + 平台）：两条台账管线**逐阶段发终态**（`scan/ledger/crops/report/hud`
  的 done/failed + `facts` 计数），旧进度文件在解析侧按阶段顺序归一（后续阶段已开始 ⇒ 先前阶段已完成），
  所以跑完的任务不会再显示"进行中"；平台阶段集合按 mode 路由（`derive.FLOW_STAGE_ORDER`），
  统计/监测任务不再画 P0–P6。对话入口（`/api/agent/chat` 的 statistics/monitoring 分支）
  会先写 RunRecord（Recipe 步骤 + `task_id`）再提交队列，任务终态由 `tasks._finish` →
  `run_record.sync_task_status` 同步；启动恢复只重放带 `async_context` 且无 `task_id`
  的异步深推理记录（此前后者会把 A3 计划记录误改成 failed）。
  报告页对**提交页直提**（没有 Agent 轨迹）如实说明，不再暗示"改版不兼容"。

- 推理工作台 / run 事件面的契约（2026-11-01 修）：`GET /api/agent/runs/{id}/events`
  **只有客户端显式 `Accept: text/event-stream` 才返回 SSE 流**；其它情况一律回 JSON 快照
  （含"该 run 没有持久事件"时返回空 `items` + `terminal:true`）。此前浏览器 `fetch` 默认
  `Accept: */*` 会落到流分支，拿到永不结束的 SSE，前端 `Promise.all` 卡死，
  表现是**右侧推理工作台空白**（`web/app/reasoning-workbench.js` 里 `render()` 前的 `refresh()` 永不返回）。
  改动同步了 `tests/contract/test_chat_api.py::test_sse_replays_finished_event`（现在显式带 Accept）。

- 异步聊天的运行记录必须**受理即落**（2026-11-19 修）：`/api/agent/chat` 的
  `Prefer: respond-async` 视频分支此前只回一个 `run_id` 却不落运行记录，而工作台的五个
  取数入口（`/api/agent/runs/{id}` 与 `plan`/`trace`/`artifacts`/`events`）全部按 run_id 读记录，
  于是**整轮运行期间一律 404**（跨用户/不存在同形 404），工作台直接显示"加载失败"，
  用户看到的就是"跑着跑着停了"；运行结束（`core._finish_run` 落终态）后才恢复 200。
  修法：`agent_api._accept_async_chat_run` 受理即落一条 `status=running` 的运行记录
  （`run_record.write`，041 append-only，终态仍由 `core._finish_run` 追加），
  `_fail_async_chat_run` 在后台异常时补 `failed` 终态（工作台不会永远停在 running）。
  结束后 `/trace` 经 `plan.session_trace_id` 回到 041 真实 Trace（`authority=041_append_only`）。
  回归测试 `tests/contract/test_chat_live_progress_and_a2ui.py::test_async_auto_video_chat_run_stays_readable_for_the_workbench`；
  架构门禁 baseline 按流程显式评审更新（`count_growth`/`unexpected_findings` 仍为零）。

- 场景适配门禁（2026-11-01）：A3 确认前先判场景，**包不适配就明确拒绝**，不再硬跑。
  `agent/scene_guard.py` 用 2–3 帧问一次闭集问题（A 道路 / B 铁路 / C 室内 / D 其他），
  结论缓存在 `videos.media_meta_json.scene_probe`（同一条视频只探一次）。
  `PACK_DOMAINS`：traffic/road_debris/wrong_way → 仅 road_traffic；flow_stats → 道路/铁路/室内；
  zone_intrusion → 全部。不适配时 `POST /api/agent/plans/{id}/confirm` 回 422 `capability_gap`
  （带 `detail_zh/detail_en` 与 `details.alternatives`），**确认令牌不被消耗**，计划保持待确认。
  判定失败（没模型/没帧/解析不出）一律放行——"判不出来"不等于"不适用"。
  实测：铁路 19s 视频确认被拦，原文"该视频判定为「铁路/轨道（铁轨、站台、列车）」，而场景包 traffic
  只适用于道路交通；继续执行会给出不适用的结论。（依据：B 铁路轨道）"。
  **已配套**：铁路场景不再只被拒绝——判定为 `rail_transit` 时自动改走 `rail_intrusion` 监测包
  （见下条）；其它场景（室内/其他）仍只拒绝。**尚未实现**：alternatives 只是建议，
  还没有手动"换包重试"按钮。
- 过度澄清修正（2026-11-01）：带视频 + 问题本身 ≥8 字说清了检查项时，不再因"缺 targets 槽"弹回 A0。
  `agent/core.py` 的澄清闸门加了 `_query_substantive()`。实测同一句"铁轨上的行人有没有进入危险区域？请完整分析"
  连续 5 次稳定判 A3（此前会间歇性返回"我还需要确认：检查项"）。

- 铁路轨道侵入场景包（`rail_intrusion`，2026-11-01）：第六个场景包，`analysis_mode="monitoring"`，
  与 `zone_intrusion` **同管线、不同口径**（`scenario/packs/rail_intrusion.py`）。铁路默认值：
  采样 2fps、6×6 切片、`min_dwell_s=1.0`（横穿只有 1–5s，沿用 3s 会漏）、只测 person。
  报告标题/口径走 `zone.report.title.rail` / `zone.report.provenance.rail`（i18n strings），
  默认轨道带时追加 `zone.report.default_band` 声明；**没有人工标注 GT**（`gt_ref` 空），不得宣称召回率。
  接入：A3 确认时若场景门禁判定为 `rail_transit` 且原包是 `traffic`，自动改走
  `mode=monitoring` + `pack=rail_intrusion` + 默认轨道带（画面中部 y 42%–74% 横带），
  并在审计里记 `scene=rail_transit pack=traffic->rail_intrusion`。
  实测（19.3s 铁路视频）：确认 202 → 任务 `mode=monitoring pack=rail_intrusion` → 80s 完成，
  报告《铁路轨道侵入巡检记录》：39 采样帧 / 20 条行人轨迹 / 15 起侵入 / 最长滞留 17.5s，
  11.5–19.0s 的列车信号被裁决**否决**（镜头移动/植被误报）。
  **轨迹碎片化（2026-11-01 已修一半）**：`perception/stitch.py` 两遍后处理——
  ① `stitch_tracks` 把"前后断档 2s 内 + 位移 ≤3 人高 + 框高比 ≤1.8"的两段拼接；
  ② `merge_concurrent` 合并"同时存在且脚点平均距离 ≤1 人高"的重复轨（切片检测常见的整体框+局部框）。
  接入点在 `pipeline/zone_pipeline.py`（监测类管线共用）；报告多一行
  `zone.metric.tracks_merged`，同时给原始与合并后计数。
  实测同一段 19.3s 铁路视频：**轨迹 20→10、事件 15→7、每秒并发峰值 17→9**。
  **仍未解决**：剩下的 10 条里含**前景植被/绿植误检**（画面右侧大叶片与背景树带被当成 person，
  框高 127–164px 且 in_zone=0），这是检测器领域问题不是跟踪问题；默认轨道带是兜底
  （y 42%–74% 中部横带，实测这段镜头实际股道在画面下半部），未绘制真实股道；铁路 GT 与召回未评测。
  证据帧（含轨道带叠加）见 `docs/general-video-agent/shots-demo/10-rail-zone-evidence.jpg`。

- 交通报告的"口径冲突"处理（2026-11-01 晚）：`v-track` 提示词升到 **1.1**（新增逐帧接触判定、
  `contact_time_s`/`contact_evidence` 字段）；P3 连续性对 **≤60s 片段**提到 12fps / 上限 160 帧。
  即便如此，宽幅俯拍下连续观察仍可能判"未见接触"，而 ROI 精看（放大）与 L4 测量判接触——
  `p6_report` 新增 `_resolution_note`：当 L4 最小间隙 ≈0 且连续观察原文含"未接触/未贴合"时，
  报告**显式写出"口径冲突（以精看为准）"**并保留原话供核对，不再让同一份报告自相矛盾。
  实测（42.58s 路口）：3 事件报告 13,715 字，冲突说明出现 2 次。
  **仍未解决**：连续观察本身看不出接触（分辨率/帧密度所限），根因是"粗看"档的物理上限；
  真正的解法是让精看（ROI/放大）成为**主判据**、连续观察只做上下文，这条留待明天之后。
  另：演示时不要在任务运行时重启服务（会如实把任务标失败）。

- 观察层 ROI 精看（021，2026-11-01 夜）：**先扫全片再凑近看**。`agent/roi_focus.py` 在 A2
  单次观察后，用帧差找"动得最厉害的一块"（逐间隔选峰，不是全片并集），裁切 + 外扩 20% +
  上采样（≤2.5×，短边目标 256px）→ 在 10–12 帧上做**第二次**视觉调用，回答追加
  `【精看（放大 ROI）】（起–止秒，N 帧，放大 k×）` 小节。触发条件：运动面积 ≥0.5%，
  或问句命中"刀/棍/箱/包裹/手机/看细节/放大"词表（静止小目标不产生帧差）。
  预算：A2 由 1 次调用放宽到 2 次、超时 70→140s；任何一步失败写「精看未完成：<原因>」。
  实测：铁路 19.29s 端到端 6.4s→**7.4s**（+1.0s），窗口落在 **10.0–11.9s**，精看给出
  "两人、蓝/白上衣、走在路基上**没踩钢轨**、面部看不清"——比全片观察细一档。
  **未接入**：深推理控制器（`agent/reasoning/observe.py`）的窗口观察仍不含精看，
  `mode=deep` 的输出看不到这一节；spec/plan/tasks/validation 在 `specs/021-observe-roi-focus/`。

- 取证工具环（022，2026-11-01 深夜）：把「看」变成 agent 可反复调用的**确定性工具**，
  `agent/eyes.py`：`zoom`（裁切放大连续帧）/ `dense_frames`（短区间 4–12fps）/
  `motion_map`（帧差曲线，**零 token**）/ `pose`（无模型时显式 unavailable）。
  `Doubt(kind=…)` → `choose_tool` → `run()` → `Evidence(frames, timestamps, meta)`，
  失败一律转 `unavailable` 不抛错；`describe()` 负责"只看这块，禁止推断区域外"的提示词，
  `meta_line()` 生成回答里的"我看了什么"（FR-004）。
  A2 已从 021 的内联精看**换成调用工具**（回答出现 `（zoom：10.0–11.9s，12 帧，放大 1.0×）`）。
  **已接入深推理**：`controller` 首轮全片扫完后调 `vision.tool_evidence`（adapter 内部先
  `motion_map` 找峰值、再回到峰值 ±2s 做 zoom），做一次视觉调用并把结论作为
  **【取证】段**并入回答。实测 42.58s 路口 `mode=deep`：34.7s，取证段为
  `（zoom：21.3–23.1s，12 帧）`，峰值由 motion_map 算出 23.29s。
  事件类型必须用 `run_events.EVENT_TYPES` 里的值（首次用了自定义 `tool_evidence` 直接 500）。
  **两轮取证**：第二轮放在评估之后（`dense_frames` 峰值 ±1.5s、4fps），实测 42.58s 路口
  `mode=deep` 返回 **42.2s**，回答里出现两段：`（zoom：21.3–23.1s）` 与
  `（dense_frames：21.8–24.5s，4.0fps）`，第二轮把结论从"没什么异常"推进到
  "出租车异常移动 + 地面污渍"。**仍未解决**：`pose` 空壳；第三轮未做（spec 允许 ≤3）；
  `motion_map` 曲线未写进正文。
  **TAO 的 Think（同夜间）**：`agent/plan_tools.py` 让模型按"问题+场景+复杂度"给工具计划
  `{complexity, steps:[{tool,t0,t1,why}]}`，经白名单/≤3 步/时间钳制校验后执行；
  模型不可用或计划非法 → 回退启发式（motion_map→zoom→dense_frames）。
  实测 42.58s 路口取证顺序变成 `dense_frames` 先、`zoom` 后（与写死顺序不同），34.4s 返回。
  tasks/validation 在 `specs/022-eyes-tools/`。

- 技能包流程画布（023，2026-11-01 深夜）：Recipe 已经是结构化 DAG，现在能**看、能改、能用一句话改**。
  后端 `agent/recipes/graph.py`（拓扑分层 → nodes/edges/meta）、`overrides.py`
  （`var/recipe_overrides/<tenant>/<recipe_id>.json`，坏文件回退内置并报 `invalid:<原因>`）、
  `patch.py`（rename/set/add/remove/reorder；整体校验，绝不半应用）。
  接口：`GET /api/recipes`、`GET /api/recipes/{id}/graph`、`POST .../graph/apply`、
  `POST .../graph/ask`（模型产补丁，**只预览不落盘**）、`DELETE .../override`。
  前端 `web/flow.html` + `views/flow.js` + `flow.css`：SVG 分层图（层数 ≥4 自动竖排）、
  checkpoint 虚线徽章、节点属性面板、自然语言改流程 + diff 预览 + 应用。
  实测：NL「把最后的报告步骤改名成出报告并标成需要人工确认」→ 产出
  `rename + set checkpoint` 两条补丁 → 应用后图里 `report` 节点 `label=出报告, checkpoint=true`。
  **未做**：拖拽自由布局（v2，位置需持久化）、版本/回滚、多人协同。
  `ruff check src tests` 通过；`tests/unit` 新增 10 条。

- 统一 ReAct 取证环（024，2026-11-01 深夜）：把 `eyes` 注册成 **openjiuwen ReActAgent 的运行时工具**
  `inspect_video_window(tool, start_s, end_s, question)`——模型自己决定"倒回去看哪一段、换哪种看法"。
  `agent/eyes_tools.py`：场景策略（rail/road/indoor/other/unknown → 允许工具、窗口上限、优先工具）、
  窗口钳制、证据载荷（`coverage.scope=window_only`，禁止把单窗口说成全片）、`pose` 能力门控；
  `agent_runtime` 注册条件 = 有视觉档案 + 会话里附了**本人的**视频；一次对话 ≤3 次取证、每次 ≤12 帧；
  工具描述会拼上本轮场景限制，`/api/agent/status` 增加 `vision_declared` 与 `agent.eyes`（场景策略/pose 原因）。
  **真实网关实测**：路口 42.58s（`v_e1e5e5eb40c13eca`）22.3s、3 次取证
  （dense_frames 19.0–22.8s / zoom 20.5–21.7s / motion_map 20.5–21.8s），answer 引用窗口并说明"不是全片结论"；
  铁路 19.29s（`v_12b77175b49fe537`）19.1s、2 次取证（dense_frames 11.0–13.0s 6fps → zoom 11.4–12.6s），
  第一轮就按 rail 场景选 `dense_frames`。`tests/unit/test_eyes_tools.py` 15 条。
  **2026-11-01 关键修复**：此前助手 ReAct **从未真正运行**（`agent_runs` 无 assistant 记录、`runs=0`）：
  本机网关域名经代理解析到 `198.18.81.127`（保留网段 fake-IP），`modelconfig.validate_endpoint` 判 SSRF，
  对话静默回退单次回答（`fallback_reason=model_url_blocked`）。现在**显式白名单主机放行**
  （`PANOPTES_MODEL_URL_ALLOWED_HOSTS`，协议/口令检查仍在前）；本机启动需带
  `PANOPTES_MODEL_URL_ALLOWED_HOSTS=st8tp3ajl0df3n8b8l8qu.apigateway-cn-beijing.volceapi.com`，
  否则 ReAct 仍会回退。
  **边界（2026-11-01 深夜由 025 补口）**：A2 的「看画面」问题（第 N 秒/放大/逐帧/倒回/看清…）
  已从 `/api/agent/chat` 进入同一个 ReAct 循环，并带 `payload.chat` 工具轨迹；
  普通观察/计数/元数据仍走确定性 A2，事件级仍走 A3。`pose` 关键点仍不可用（见 025 posture）。
  spec/plan/tasks/validation 在 `specs/024-unified-react-loop/`。

- 统一入口与取证评测（025，2026-11-01 深夜）：把「A2 看画面」接进同一个 ReAct 循环。
  `core.handle_turn(observe_agent=…)`：命中 `第 N 秒/放大/逐帧/倒回/看清/接触` 等词、
  单视频、auto、视觉可用时，走 ReAct；否则保持确定性 A2。回答落成 A2 合约
  （`observed_windows` + `watched_frames` + limitations），消息 payload 带 `chat`
  （engine/model/tool_trace），Web 复用既有 agent-trace 折叠块，**未改前端协议**。
  点名秒数时 `routing.reason_code=explicit_window`；失败回退确定性 A2 并记
  `agent_observe_failed`。同视频若有已完成任务，自动把 task_id 交给循环（可同时查事件）。
  **新增工具**：`scan`（均匀 ≤12 帧）进场景策略/计划/deep 工具轮；
  `posture`（YOLOX person 框高宽比，`method=bbox_geometry_heuristic`）——**不是关键点**，
  `pose` 仍不可用且不在可选工具。`/api/agent/status` 同时给出 pose/posture。
  **GT 与评测**：`specs/025-unified-entry-eval/gt.json`（4 案例）+ `scripts/eval_evidence_loop.py`；
  实测 `road_explicit_4_17` / `road_explicit_21` / `rail_explicit_11_13` 窗口命中/回答命中 100%（35.8–56.0s），
  `road_event_4_17` 在绑定已完成任务时 term_recall 100%（48.2s），回答并列"画面看似分开 vs 测量确认接触"。
  **第 4 次调用**：`tests/integration/test_evidence_budget.py` 用真实 HTTP+ReAct 循环 + mock 模型，
  第 4 次 `inspect_video_window` 返回 `budget_exceeded`，并断言 `agent_steps` 含该失败步骤。
  **边界**：GT 是窗口级 + 报告来源，不是独立人工事件标注；视觉在 4/17s 仍看不接触；
  入口只合并「看画面」类 A2；事件级仍走 A3；posture 是启发式；带任务时 50–75s。
  spec/plan/tasks/validation 在 `specs/025-unified-entry-eval/`。

- 场景贯通与可执行计划（026，2026-11-01 深夜）：把「场景分析 → 工具/窗口」接通到深推理。
  `core._scene_domain` 在 deep/ReAct 前读 `scene_probe`，缺则 probe 并缓存；domain 传入
  `ReasoningController(scene=…)` 与 `plan_tools`。`adapters.tool_evidence` 增加
  `scene/honor_window`：按 `eyes_tools.scene_policy` 过滤工具、`clamp_window` 钳窗；
  计划给了明确 t0/t1 就执行计划窗口，不再一律回运动峰值。run 事件新增
  `plan_recorded` / `plan_revised` / `plan_executed`（含 planned vs actual）与 `memory_reuse`；
  开放式/时序问题至少 2 次工具轮（上限 3）。`_load_memory` 读同视频摘要与负记忆，
  **负记忆必须过索引版本**，覆盖窗口丢弃并记事件；摘要只进计划提示词，不得当证据。
  新增只读 `probe_scene`（场景 + 各包 `fit`），agent 可在取证前选包，但 A3 确认门禁不变。
  **实测**：42.58s 路口 deep **50.4s**，`scene=road_traffic`，计划 7.8–20.0s 实际执行 7.8–15.55s
  （场景 8s 窗口上限），`memory_reuse summaries=8`；铁路 Web 对话 **28.0s**，trace
  `probe_scene(6 packs) + zoom 0.0–2.0s`，回答 `rail_intrusion/zone_intrusion/flow_stats` 适配。
  **边界**：负记忆库为空，"少看/更快"只有 fake-memory 单测，没有真实消融曲线；
  deep 在 42.58s 仍没看出 4.333/17.5 的接触；probe_scene 只给建议、不自动换包；
  第 3 次工具轮只在评估仍不足时发生（本轮实测 2 次）。spec 在 `specs/026-scene-executable-plan/`。

- P2 只读取证工具与主场景评测（027，2026-11-01 深夜）：新增三个 agent 工具：
  `detect_window`（窗口 ≤6 帧，YOLOX COCO，counts/boxes；零 token）、
  `measure_gap_window`（≤8 帧目标对最小像素框间隙，method=`bbox_gap_pixel_heuristic`）、
  `read_frame_text`（单帧 OCR，直接单帧视觉调用，25s 上限；失败如实降级）。
  检测/测量不依赖视觉档案；OCR 需要视觉档案。全部只读、租户+用户收窄、只当前会话视频。
  `harness/policy` 摘要补 counts/gap/ocr，聊天取证轨迹可读。
  **真实对话**：问「第 21 秒…几辆车？最小间隙？读文字？」→ 122s（旧 OCR 两次 30s 超时）；
  检测 12 car + 3 person @21.4s，最小像素间隙 `0.0px @19.0s (car–car)`，回答明确"框重叠也会 0，
  不是碰撞结论"；OCR 改直接单帧后重测 25.6s，读出 `苏F·R23P2 / 360 记录仪 / 亚朵酒店 / 12:01:23`。
  **23 例窗口 GT**：`specs/025-unified-entry-eval/gt_20.json`（8 段视频），首轮 22/23 100%，
  唯一失败是网关瞬时 `Connection error` → deterministic 回退，重跑后 100%；单例 26.8–67.4s。
  **边界**：检测器 COCO 6 类（van/e-bike/rider 不可区分）；像素间隙未标定、遮挡会 0；
  OCR 车牌/时间戳会抖（同车牌读出 R23P2/72P2），不能当唯一证据；
  GT 来自平台已确认报告，不是独立人工标注。spec 在 `specs/027-p2-readonly-tools/`。

- 开放问题自主探索（028，2026-11-02）：用户只说「到底有没有发生交通事故」这种开放问题，
  不再先弹 A3 计划、也不要求用户给秒数/截图。`core._open_exploration` 用事件词
  （事故/碰撞/闯入/异常/倒地…）+ 开放问法（有没有/是否/到底/检查…）或 intent=analyze 判定；
  单视频、非报告、有 observe_agent 时把 A3/A4 降为 **A2 + agent_explore**，在同一个 ReAct
  循环里自主 **scan 粗看 → dense/zoom 精看**（≤3 次），回答必须给
  「有/没有/疑似 + 时间 + 看到什么 + 还看不清什么」，不得写成已确认事故，需要定性时建议全流程。
  提示词规则 13 明确"不要向用户要秒数"；`routing.reason_code=agent_explore`。
  **实测**：路口 42.58s「到底有没有交通事故？」51.2s，A2/agent_explore/ReAct，
  查事件 + 看 2–6/15–19/4–8s，回答"疑似碰撞（4.33/17.5s 需人工复核），不支持已确认"；
  站厅 180s「有没有交通事故？」48.7s，probe_scene=室内、scan 0–12/84–96、第三段视觉失败，
  回答"已看窗口看不到事故"并列出未看时段；铁路 19.29s「有没有人进入轨道？」46.7s，
  scan 0–8 + dense 12–16/0–6，回答"轨道带/轨旁有人，未确认踩钢轨"，列出未看 6–12/16–19.3s。
  **边界**：开放问题仍是观察，不替代 A3 定性；模型自己选 2–3 个窗口，未看时段必须列出；
  一次视觉失败会降低覆盖（如实说）；显式报告/全流程/多视频仍走 A3/A4。
  spec 在 `specs/028-open-exploration/`。

- 029 统一扩展契约与能力目录（2026-11-04）：**契约/加载/目录/边界文档与两条 API 已落地；真实端到端未跑**。
  `packs/contract.py` 定义唯一契约 `PackManifestV2`（`tools[].layer` 必填=原则 III、
  `uses_free_signals`+`stages`=原则 II、双语强制=原则 IV、`analysis_mode=statistics/monitoring`
  时允许无事件清单）；`packs/hash_util.py` 实现 canonical 哈希（规则文件按路径前缀参与）；
  `packs/compatibility.py` 只支持 `>=x.y.z` 与 `>=x.y.z,<a.b.c`；`packs/loader.py` 新增
  `install_pack / load_pack / resolve_pack / list_installed / deprecate_pack / purge_pack`
  六个入口（V20 `pack_installations` 表），外部包**不改平台源码**即可装入；
  `packs/builtin/manifests.py` 把 6 个场景包映射成统一声明（SC-002 等价性有单测）；
  `capabilities/catalog.py` 白名单投影 + `unknown_reason` + 覆盖度自检；
  `scripts/gen_boundary_doc.py` 从结构化 `# boundary:` 注记生成双语《能力边界与降级说明》
  （9 条条款、可溯源率 100%、正文幂等）。CLI：`panoptes pack install|list|load|deprecate|purge`、
  `panoptes capabilities catalog|coverage`、`panoptes boundary gen`。
  **已补口（第二轮）**：`GET /api/capabilities/catalog|coverage` 已上线；
  `scenario/loader.py` 已真正委托 `packs.loader.load_execution`（别名表与
  `packs.builtin.registry.BUILTIN_MODULES` 是同一个 dict），**SC-005 白名单收敛为 1 个文件**；
  `extensions.py` 增加 `KIND_TARGETS` 与 `superseded_by`，缺包链接只警告不拒绝；
  `packs/schema.py` 标 deprecated。**未完成**：真实「装包→跑分析」端到端（T022 测试已写、
  需网关时启用，未跑）、示例包（T024）、boundary 进 CI（T047）、`capability_gap` 接线（T062）。
  **外部包是声明式的、没有 Python 实现**：`load_execution` 会明确报
  `pack_no_implementation`，不会回退默认包——这是当前的真边界，不要对外说"装个包就能跑新行业"。

- 030 场景 Playbook（2026-11-04，`/speckit-implement` 第二轮）：**IR/节点/运行时/API 读写/前端 harness（一句话改 IR）已落地；runs/trace、评测、发布未接**。
  `scenario/playbooks/`（PackFlow@1 + 6 份 YAML）、`capabilities/nodes.py`（22 节点）、
  `agent/playbook/{validate,lint,compile,execute,store,text}.py`、`platform/playbooks_api.py`
  （10 个读/validate/dry-run + 7 个写端点：创建草稿/保存草稿/harness/apply/cancel/diff）、
  `agent/playbook/{patch,harness}.py`（5 类补丁 + 五阶段作业；规则解析，不调用模型）、
  `web/playbook.html` + `views/playbook/{api.js,playbook.js}`
  （真实 IR/版本/validate；失败才回退示例数据；agent/knowledge 两个演示模式在真实模式禁用）、
  V21 8 表 + `recipe_runs` 7 增列、029 `playbook_ref`/`agent_policy_ref`。
  **已验证**：真实 E2E「把最后的报告步骤改成需要人工确认」→ 作业 201 → apply 200 → 画布 report 出现
  `checkpoint · 人工确认`、版本 1.0.1→1.0.2，刷新后仍读新版本（截图 `design/harness-live.png`）。
  **已显式化**：6 个 `skill.*` 节点用 `substeps` 声明真实内部阶段（6/4/4/6/7/7 步，含理由/验收），
  页面卡片显示 `+N步`、右栏展示步骤；外层 DAG 仍同骨架，**不假装内部阶段是独立可执行节点**。
  **未实现**：harness 的 `Idempotency-Key` 与高风险 422 硬门（T077/T098 部分）、runs/trace/SSE（T101）、
  数据集评测（T081–T085）、前端 trace overlay（T073）、CLI（T102）、合成（T041–T046/T100）、版本发布（T086–T090）；
  harness 指令只支持规则可解析的常用中英文（改名/加检查点/改 acceptance/删叶子/add/重排），
  **不是通用 LLM**；instructions 同步 201（非 202 轮询）；不发布、不移 live 指针。
  T023/T024 golden **6/6 已跑通**（`var/playbook_golden/manifest.json`；模型自由文本/token 计数按规定掩码，见 `docs/playbook/golden-2026-11.md`），这只是两条路径一致，不是召回率；T031 有界循环/子流程因 IR 无字段未做；
  `rail_intrusion` 缺 `zones` 默认带，直接跑会 `invalid_input`；内置 `skill.*` 声明 deterministic 但实际可能发模型调用，
  执行器按事实不缓存并标 `model_calls`。**不得**把读接口说成"工作流已可编辑"。

- 031 裁决契约（2026-11-04，`/speckit-implement` 第一轮）：**契约层落地，准确率未验证**。
  `agent/verdict.py`（三态 + 7 类失败原因 + 判据冲突 → unreviewed + `VerdictRecord` 不一致保留 +
  `tier_summary` + `Verdict.from_dict`）、`prompts/criteria.py`（双语判据必填、`RenderedPrompt` 带
  `criteria_ref`/`prompt_ref`、闸门档只出一个词）、`scenario/packs/train_verdict.py`（`v-train@2.0` 双语）+
  `escalator_verdict.py`（第二个事件类型，纯判据资产）、`packs/contract.py`+`loader.py`（manifest `verdict` 块 +
  安装期判据完整性校验）、`pipeline/zone_pipeline.py`（确认/否决/未复核分开统计、原话上报告、缺原话进已知局限）、
  `i18n` 增 `verdict.*` 双语键。测试：契约 schema 校验、6 类故障注入、不一致保留、报告可追溯、档位结构、包安装拒绝。
  **新增（同日 P0 批次）**：裁决调用加**显式超时预算** `timeout_s`（超时立即落 `unreviewed(timeout)`，
  不等待、不写成"无列车"）；SC-005 真实网关实测 **gate 5.0 字符 / verdict 192.3 字符 = 0.026 ≤ 0.333**（余量 12.8×）。
  证据见 `specs/031-adjudication-contract/validation.md`。
  **边界**：不宣称降误报（无 GT）；真实网关只验证记录结构。spec/plan/tasks 在 `specs/031-adjudication-contract/`。

- 032 勘查循环（`agent/loop/`）：**G1 通过（2026-11-10）**，任务 46/106。已落地：六分区覆盖与否定闸门、
  动作归一化（schema→端口形态）、`SegmentIndexAdapter` 注入、成本账本 `CostEntry`（与 90 秒 `calls.jsonl`
  对账 57 条/133,777 token）、作业化（V26 + `agent/jobs/runner.py`：202/lease/逐步快照/取消/恢复）、
  revise 绑定本次观察、F0 `units/timebase/intervals` + V25。**聊天层三态（P1-C/T093）已落地**：
  `legacy/shadow/investigation_only`（旧布尔 true 兼容映射为 shadow）+ 失败显式降级 + 引擎接线修正
  （`core` 接受 `panoptes.InvestigationLoop`，此前内核答复会被丢弃）；T097 已接会话接续（V27 +
  `store.load_latest` + 七项指纹）。**未做**：真实网关回归、服务重启自动重放（resume 为手动端点）；**T098 聊天 202 已落地**
（investigation_only + 长视频，后台作业 + 终态回写，阈值默认关闭）。
  90 秒证据在 `docs/upgrade-v2/evidence/90s/`，回归 `tests/regression/test_90s_invalid_gate.py`。
- 诊断入口：`panoptes doctor agent [--json] [--video ID]`（`agent/doctor.py`）只读检查
  模型网关/SSRF 白名单/视觉档案/本机权重/帧缓存/索引/ReAct 检索桩/ASR/内核开关；四态
  `ok/degraded/blocked/info`，`blocked` 非零退出。本机当前 8 ok / 1 degraded（检索桩）/ 0 blocked。
- 033 通用勘查体：**plan/tasks/validation 已补齐**（119 FR / 31 SC 逐个对照；2026-11-15 任务 139/157，未勾选 18 项含 1 作废；真实验收含多视频不通过）。已落地：
  能力目录 `agent/loop/catalogue.py`（投影 PRIMITIVES/registry/roles 规格，`assert_consistency()`）、
  分发基线 `specs/033-*/contracts/dispatch-baseline.json`（`scripts/dispatch_fingerprint.py --check`）、
  帧缓存 v0 `media/frame_cache.py`（frames/roi_focus 二次调用不再解码）、citation 真解析
  （`reasoning/citations.frame_accessible`，`citation_rate` 不再恒真）、聊天层三态 + 会话接续
  （`platform/config.py` / `agent_api.py` / `agent/core.py` / `loop/{store,fingerprint}.py` + V27）。
  **Phase 10**（T015/T099/T100/T101/T102/T108–T112）：能力目录契约、三领域零增长、知识单元
  （`agent/knowledge/` units/registry/inject + `contracts/knowledge-unit.json`，44 条测试）、
  `bench_60s.py`/`check_i18n.py`/`spotcheck.py`、SSE 契约验证（前端 EventSource 早在 011/012 落地）；
  BUILD 框架 `catalog/{stages,store,quality,artifacts}.py` + 时基/分镜/检测跟踪/OCR/嵌入 stage + 查询/`ready_for`；
  否定闸门进答案（覆盖密度声明 + 按最低证据等级订正措辞）；
  时间线六态/持有交接/实例台账/目标模板/对象到答案映射、继承投影与区间失效、
  trace 复合原语（12→13，分发指纹不变）、跨视频记忆检索与撤回传播、
  追溯回答并列因果、预算投影/3 轮追问/压缩声明、Verifier 隔离与词表映射、Claim 版本/as_of、
  参照基线差异提示、学习闭环三队列、父子 Run/三态合并/取消恢复、跨源时钟与 ReID 候选、
  A4 外层 for-each + dossier 骨架（真实单视频执行器未接）、
  分发影子层（960/960 一致；已接运行时影子 `dispatch_shadow`，`applied=false`，不替换 core）、run_pipeline 规划器、A0–A2 合并路径、
  机制级消融与发布文案门禁；真实 T-* 验收（回合/铁路/电影可用，多视频验收不通过）；
  ASR-0（可插拔 ASR 后端 + asr stage，本机无权重；真实转写未跑）；
  工具适配 `tools/{measure,track,read_text}.py`（measure 唯一口径 `gap_scan.v1`）且 **T113 已接
  `RealPorts`**（measure/track 需检测权重、read_text 需视觉档案；缺依赖仍 unavailable），
  `registry.STATUS` 三者已翻 `degraded` 并给 note；4s 素材冒烟过。**已知缺口**
  （已有任务）：FR-059/061 跨视频检索（T104/T105）、FR-076 A4 过渡标注（T103）、
  FR-096 成本报表（T106）、FR-099 开关（T107）、SC-016 基线（T108 脚本就绪但无 baseline）、
  FR-093 注入进轨迹（待首个真实知识单元）。**未做**：
  真实验收：T096 多视频不通过（A4 真实子执行器未接）；A4 仅 for-each 骨架。
  **2026-11-12 L2/L3（v3 去档位）**：`loop/dispatch.py` 只产出工具计划（`tools[]`/预算/确认/理由），
  删除了 `LEVELS`、档位代价表与四张意图词表（词表迁到 NLU 层 `loop/question_facts.py`）；
  `core.handle_turn` 的执行分支改为读 `run_plan.shape`/`run_plan.ops`，不再按档位分支；
  `requires_confirmation` 只由工具成本阈值与 SPEND_OPS 决定。生产类工具 9/9 已注册给 agent
  （裁切/快看/检测框标注/AR HUD/建索引/单阶段/整段管线+确认）。
  **2026-11-12 新增**：`count_instances`（实例清单+测量判据，无判据只给候选）与场景 skill 机制
  （`agent/skills.py` + 仓库根 `skills/<name>/`，命中只注入提示并挂进 `RunPlan.skills`，不改循环）。
  **未做**：routing@2 前端、parity 重跑（T147）、T154 真实网关验收；skill 只有 1 个示例、无真实模型效果评测。
- 040 电影叙事索引：**任务 9 完成 / 12 部分 / 43 未动**（工具口径见 `tasks.md`）。**已有真实产物**：
  小城之春 1948（92min，229 镜头/177 场景/8 角色/9 幕）、青春之歌 1959（2:36:58，648/483/20/9，卡片实测
  429,387 in + 40,952 out、墙钟 356s）、刘三姐 1960（113min，过切修复后 **861 镜头/641 场景/26 角色/9 幕**）。
  三类关系边（`CO_OCCURS`/`SAME_SHOT`/`ADJACENT`）**证据率 100%**（35/154/274 条，逐帧落地校验，无证据不写边）。
  落地：V24 六表 + `src/panoptes/film/`（probe/shot_split/frames/scene_index/characters/cards/acts/store/build/qa/params/render）、
  平台 API（索引/标注帧防穿越/`ask` 真实模型 + 引用 + 结构化降级）、CLI `panoptes film`、评测门禁（证据率/孤儿 act_id/卡片计数）。
  前端：主界面导航「电影叙事」→ `web/studio.html`（shell 视图，走平台端点，本地工具回退），支持 `?film=` 与 `?q=` 深链；
  证据截图在 `docs/upgrade-v2/evidence/studio/`。**未做/不得宣称**：角色身份合并已实现但被质量门禁挡住
  （`omni_v1` 不是 re-ID 空间，余弦中位 0.887–0.919 高于阈值 0.86）；**无 GT，不得宣称准确率**；
  2 小时片成本为单例实测非分布；`v_xcw` 在平台库中是合成 videos 行（`rel_path` 指仓库外），媒体端不可用；
  场景表 `place`/`action` 来自模型推断，`place_inferred=1`；ASR/对白仍缺。
- 042 外部锚点：**两个锚点源**——TempCompass（CC BY-NC 4.0，parquet+随包视频，冲突对/单帧基线，
  **代码未落地**）与 **MINERVA**（**CC BY 4.0**，JSON+YouTube ID+yt-dlp，**数据侧已落地**：
  1269 题题表 / 66 题·22 视频选集 / 30 个 mp4 / SOURCE.json；**判分与报告未做**）。
  tasks **53 项，已勾选 11**。**未跑过任何一次完整评测**（validation.md 不存在）；
  不得把锚点成绩说成产品准确率——固定口径为「外部锚点上的选择题准确率」；
  MINERVA **不进 043 的 SC-008/009 认证分母**。
- 043 统一调查会话：**离线机制已基本收口，真实质量与生产 cutover 未完成**。
  `agent/session/` 已是唯一生命周期/工具调用/证据/预算/停止恢复 facade；`core.handle_turn` 对视频
  统一进入同一个 `InvestigationSession`，聊天与后台作业共享按 tenant+user+conversation 稳定的
  Session ID；041 append-only Trace 是唯一事实源。旧 `InvestigationLoop`/`ReasoningController`
  默认 fail-closed，只保留显式离线回放或唯一 Session 委托；`loop.dispatch` 只投影预算/交付，
  不再产生静态工具计划。场景不适配只会形成 `capability_gap` 与工具上下文，**不再回退
  `task.mode=scan/pack=generic`**。知识/Provider 扩展仍只允许声明式 Pack + 真实签名沙箱 Provider；
  `pack_no_implementation` 是明确边界。**已验证**：unit/security/architecture/i18n 与 scoped
  integration/contract 通过；T157 的零裁片电影 BUILD 与 `gt_compare` 空集误报已修复并纳入回归。
  **未完成/不得宣称**：T005 同指纹 REAL_RUN parity、T064 生产 shadow→canary→session-only cutover、
  80 例独立 GT/54 例双标/n=5、真实长视频/多机位/ASR、PostgreSQL live、真实浏览器；
  T145/T148 仍只是 candidate/pilot 资产，不是真实 parity 或认证。fixture/离线测试不等于质量。
- 044 后台竞争结果对比与 Harness 成熟度评估：**SDD、离线实现与验证完成（44/45）**；真实 VLX-VR 回归 **BLOCKED**。
  实现位于 `src/panoptes/eval/benchmark/` 与 `scripts/eval_benchmark.py`，仅后台 CLI/评测库；
  **没有新增前台、生产模型档案、聊天工具、数据库迁移或第二执行路径**。已落地相似度、
  基于 043 Scorecard 的配对质量、九维 Harness 审计、报告去标识双评与追加裁决、VLX-VR SSE、
  公开请求 ID/远程 stop、临时 S3 外发副本、跨进程 quarantine 和 L0 预检。相似度不作准确率，
  回归不作独立质量声明，外部答案不作证据，推理增量只计数丢弃，未知成本保持 null。
  **已验证**：2026-11-17 全量离线 152 项测试通过，scoped Ruff、生产隔离与秘密扫描通过；
  五条 quickstart 离线命令实际执行成功。真实模式缺新凭证、endpoint、预算、素材、存储、
  L0 或未解决 quarantine 时在外部副作用前返回 BLOCKED。**未完成/不得宣称**：真实 VLX-VR 调用、
  独立 GT 下的双方准确率/优势、真实 Harness 成熟认证；聊天中暴露的令牌未使用且不得使用。
- 017 在线：规格 145 任务（1 勾选），**后端未动**。
- 站台拥挤与「上不了车」（`station_congestion@1.0`，2026-11-19）：**新场景包 + 专用管线 + CLI
  `panoptes station`，已在本机真实跑通 22 段 LTA 素材**。分层：免费信号（2fps **变化面积占比**曲线，
  零 token）→ 判别式测量（YOLOX **整帧** person 检测占用曲线，≈1 fps）→ 有界语义复核（最挤 K 个窗口
  送 3 帧问 `train_present/psd_state/car_load`，三态 `passive_retention / boarded_ok / unsure`）。
  **两个实测结论直接写进了设计**：① **切片检测在这批 SD 站台机位上会虚增人数**（目视 6 人 →
  6×6 切片检出 20+，地板/长椅/立柱被放大误检；整帧检测目视 20 人得 19）⇒ 本包固定 `tile_grid=1`，
  与 `zone_intrusion`/`rail_intrusion` 的 6×6 **有意不同**；② 活动度**必须用变化面积占比**，
  用"平均灰度差"会被明亮站台稀释（实测同一段全程 2.0–13.9、中位 7.6，门限取不到任何候选）。
  分级全部**相对本机位自身分布**（p40/p85/p97 + 人数地板 2/4/8），跨机位绝对阈值无效；
  整段等级取**中位数占用**（用 p90 或"曾达到过的最高等级"都会退化——实测 22 段里 21 段变 crowded）。
  **实测分类结果（22 段 × 30 min）**：典型状态全是"正常"、拥挤占比 15–25%，但**峰值占用 7→38（5.4×）、
  中位占用 2→25（12×）** ⇒ 这批素材**不是人山人海**，最挤的是 HGN 222 PC 6 站厅（峰值 38）
  与 KVN 115 PC 3 站台（26）。**诚实边界**：占用数是**估计值**不是精确人数；无人工标注 GT，
  **不得宣称拥堵检出率**；活动度突变候选**不等于**列车进站（须门态复核确认）；
  「上不了车」结论必须带门态证据，证据不足一律 `unsure`、网关不可用一律 `unreviewed`。
  平台侧**未接**：chat/平台任务入口、候选区标定 UI、GT 标注与分层评测。
- 050 勘查预算翻倍与诚实交付（2026-11-20，**补录 SDD，离线实现完成 12/17**）：用户实测 162s 走廊视频
  两条坏输出定位——① `run_9beb3d772aeaf974`（high 档）ReAct 在**第 480s 整**被墙钟杀掉，兜底清单把
  12 条观察各硬切 900 字符（断在词中间），45s 汇总调用失败被静默吞掉；② `run_537338a5f09cfc65`
  （max 档）**36 轮迭代耗尽**，SDK 返回 "Max iterations reached without completion"，旧判断只匹配
  "maximum iterations" 子串失配，错误串被当正常答案流入 claim/独立复核，显示为"未通过复核命题"。
  **本轮修订**：049 `_BUDGET_TABLE` 9 格整体翻倍（high/medium 480s/24 轮/32 调用→960s/48 轮/64 调用；
  max/long 1500→3000s）；平台 cap 600→3600s、迭代地板 10→20、工具地板 12→24、取证硬顶 24→48、
  每分钟率 16→32、重入墙钟 185→370s、HarnessBudget 默认 6/12/40→12/24/80；043 `HarnessRuntime.run`
  双措辞 + `result_type=="error"` 识别触顶（baseline 显式评审 b7347186→5f877418，count_growth=0）；
  收尾汇总改**结论先行**双语提示词、90s/8192token/重试一次/失败写日志、摘录配额 20k/900→60k/3000
  且先净化 markdown 再按句边界截断；前端 cards/ui/evidence 清除落单 `**` + 折叠跨行粗体对
  （缓存版本 →20261120a）。**并行未启用（如实）**：SDK `asyncio.gather` 被同步工具串行化
  （`LocalFunction.invoke` 直接在事件循环调同步函数）+ 实测模型每轮只发 1 个窗口调用；
  **VPN 带宽假设无日志证据**：本地解码 20–34 帧仅 0.25–0.63s，视觉调用 wall 10–35.5s vs cpu 0.2–0.6s，
  载荷 ≈1–1.7MB base64，无 TTFB 拆分/无连接错误——主要耗时是远端推理 + 主循环迭代（上下文增长，
  每轮 10–45s）。**未验证**：真实网关复测（T013）、30min 视频实测、并行取证（T014）、ledger 墙钟
  记账缺口（T015，实测 ledger 204s/250s vs 实际 436s/638s）、前端浏览器回归（T016）。
  **不得**把预算翻倍说成准确率提升，也不得把投影断言说成真实网关结论。
  spec/plan/tasks/validation 在 `specs/050-budget-uplift-honest-delivery/`。
- 051 勘查交付可靠性（2026-11-20，**22/22 全部离线实现完成：第一波 L0.1/L1.1/L5.1 + 第二波 L3.1/L2.1/L2.2/L0.2/T022 + L4/T019 证据驱动综合；SC-006 真实回归确证：暴力降级码 6→1、579 帧全片覆盖、正文真实结论+非独立披露、重入真跑**）：050 上午审计（`050/validation.md §5`）
  证明今早 run 均非预算触顶（暴力 331s/地铁 1248s/交通 278s « 1800s/3000s），降级来自停止门消费坏事实 + 不可履行义务 + 粒度过粗；
  恶性循环：并行工具共享 `scope.cost_entries` → 成本串账 + unknown 回退条 → ledger `balance_state=unknown` →
  StopPolicy fail-closed 且 `can_continue=False` → **已建好的定向补证重入被锁死**。系统求解设计见
  `050/design-degradation-resolution.md`（解耦执行覆盖/命题认知态/交付履行；**不放宽诚实门**）。**第一波已落地**：
  ① **L0.1** `agent_runtime` 逐调用成本 contextvar 隔离（`_COST_COLLECTOR`/`_cost_target`，handler 入口 set/reset；
  append+drain 同线程，同步/并行统一隔离，plain ReAct 走 scope 回退）→ 余额已知 → 重入通电；
  ② **L1.1** `run_events` 类型化测量数组键上限 256→4096（修地铁拥挤窗 detections 304/614 触发 `unsafe_trace_payload`
  使视觉工具中途失效、47% 时长未细看），canonical_bytes 1MiB 与 secrets 仍 fail-closed，拒绝落 `_LOG.warning`；
  ③ **L5.1** `core.py` 会话 facade 在 service.turn 后 best-effort `EvidenceGraphStore.save_graph`（claim+四层复核+全量观察落
  `investigation_evidence_edges`/`investigation_findings`，宪法 XII；此前均 0 行、复核原文进程后不可审计）。
  ④ **L3.1（第二波）** `stop.py` 扩 `SessionStopStatus` 增 `partial_verified` + `StopDecision.verified_claim_ids`：存在已验证命题子集
  **且**至少一条命题复核失败时输出 partial_verified（镜像答案 verified/[Unverified·Reopened] 并列），仅交付/开放问题/假设/撤回缺口
  或单命题被拒无剩余仍 partial、全验证仍 answered（**不放宽诚实门**，宪法 V；partial_verified 经 service 映射仍归 partial/degraded）。
  `service.py` 两映射 + `completion_rail` 校验集补 partial_verified；`core.py` 模块级 `_annotate_answer_stop_status`（条件在辅助函数内，
  handle_turn if 数保持 20，宪法 X）暴露 answer.stop_status；`cards.js` 双语徽章"部分验证（其余未通过复核）"明确非成功。
  stop_policy +5（35/35 绿）；架构门禁 handle_turn b3a69778→0fa1946e 显式评审（combined fa8afc94，count_growth=0）；033 分发指纹未变。
  **L3.1 仅细化判定粒度、本身不降低降级计数**（降级率下降靠 L0.1 通电重入 + L2 义务可履行）。
  ⑤ **L2.1（第二波）** 交付解析+履行校验消除结构性 `required_delivery_incomplete`：新 `session/fulfillment.py`（保守 markdown 表格/报告解析
  + `InlineDeliveryFulfiller`，唯一 delivered 决策点=`DeliveryValidator.validate_item` 真实文件校验，空 refs 永不 delivered，冻结契约不绕过；
  缺内容/无接线/失败→双语 declare_missing）+ `platform/session_delivery.py`（storage.put 原子写+repo.upsert_storage_object 持久注册+resolver 跨进程 re-resolve）；
  `session/runtime.py` 可选 fulfiller+`_fulfill_inline_deliveries`（条件全在方法内、run 无条件调用、写既有 _runtime_updates→service CAS 重跑 StopPolicy，**049 零改动**）；
  `core.py` 仅改非指纹 `_delivery_requirements`（Table 1/2 具名表→具体项，裸"列表/逐条"弱匹配退回 answer-only，**handle_turn 零改动 if 数 20**）；
  `investigations_api.py` 只读 GET 下载端点（tenant+user 双收窄/同形 404/重校验后流式）。`test_delivery_fulfillment_051.py` 30/30；session 1140 绿+2 预先存在/环境性；
  契约 18+106+91 绿；i18n missing=0。**dispatch 未变 dbc4c5f9；架构 ok=True、fingerprint_changes=[]（受指纹符号零变化，无需 baseline 评审）**。
  边界：S3/缺 root→诚实 missing；下载端点未跑真实 HTTP；EvidenceUnit 复用回合边缘路径不履行。
  离线测试：cost_isolation_051 4/4、graph_persistence_051 2/2、trace_measurement_limit_051 6/6、stop_policy T004 2/2、
  既有 cost/budget 44 + trace 安全 50 + chat/investigation/evidence 契约 160 + dispatch 15 无回归。**宪法 X**：L5.1 落库抽到模块级
  `_persist_reviewed_evidence_graph`（条件+try/except 在辅助函数内），handle_turn 仅无条件调用、if 分支数保持 20 不增 →
  **033 分发指纹完全未变**（dbc4c5f9/e13d3e1，--check OK，change_log 记 non_dispatch）；043 架构门禁 WORKTREE 转绿
  （`handle_turn` b497601c→b3a69778 显式评审，count_growth=0）。完整 unit+contract 回归剩 4 失败零归因本变更
  （repository_baseline=HEAD vs 未提交工作树提交后自愈、memory_limit×2=沙箱禁 /bin/ps 环境性、snapshot_report=他会话 schema 遗留）。
  **L0.2 主循环入账已实现（T021，记账精度精修）**：新 `session/main_loop_accounting.py` synthetic invocation-finished 链（call_mainloop，kind=direct_model）
  走既有 budget scope=invocation 摄入（**budget.py 零改动**，不选 scope=turn 因 041 转移校验器会锁重入+排序无解）；仅 usage_available 发射全 7 维已知 entry，
  tokens 不可得不发射+留痕保余额已知（**绝不 unknown 毒化/伪造 0**，宪法 V）；harness usage sink 计 model_calls（HarnessRuntime.run 5f877418→c3357627 显式评审，combined a07eee81）；
  runtime run() 末尾经 _runtime_updates→CAS→_stop 前消费（宪法 X handle_turn 不动）。27/27 测试绿、t175 转绿、dispatch 未变。**L0.2 非降级锁功能阻塞**（L0.1 已余额已知/重入解锁），真实墙钟另由 HarnessBudget.timeout_s 强制。
  **未实现/不得宣称**：L2.2 完整子问题分解（可选精修，终态枚举已暴露）、
  L4 证据驱动综合（折叠→矛盾因果未消融，原建议延期）未做，**内容质量问题尚未根治**（SC-006 暴力本轮 body_claim_missing：模型观察帧但未形成已验证结论）；L3.1 仅粒度细化；L2.1 已消除结构性 required_delivery_incomplete（local 存储+良构答案）；**T022 摘要化已实现**（SC-006 地铁证实必修：冻结 schema maxItems=256+canonical_bytes 1MiB 双关，measurement_summary 保 counts+样本+全量 ref，宪法 I 先持久化全量再摘要，23/23 测试绿；真实地铁重跑验证中）；
  无 GT 不宣称准确率；真实网关回归（SC-006，同样 3 视频+提示词前后对比）pending，需重启平台加载新代码。
  spec/plan/tasks/validation 在 `specs/051-investigation-delivery-reliability/`。
- 051 第三轮根因补全（2026-11-20 17:30，lead 会话，详见 `051/validation.md §8`）：**根因 F coverage_cube 派生状态撞 1MiB**——T022 轮地铁重跑 trace 实测 130 executed/48 finished，每个工具结果内嵌的累积 coverage_cube（~27–90KB/记录）使 finished 在第 38 条记录起全部被 canonical_bytes 拒绝（37 条=1,041,370B 刚好低于上限）→ 成功视觉调用被回 trace_rejected → 长视频后半必然未看、短视频时好时坏。修复：`measurement_summary._project_coverage_cube` trace 边界有界指针化（全量先持久化，宪法 I；模型侧/工具 payload 零改动），真实 2.6MB 载荷 3,323,328B→13,193B 双门禁过；`test_cube_trace_projection_051.py` 9/9。**根因 G 复核证据读取 frames:int 崩溃**→被吞成 evidence_not_found→input_complete=False→judge 永不调用→全命题 unreviewed→body_claim_missing；已修（仅 list/tuple 视为帧载荷）+三处 codes-only 审计日志（eval/review 吞异常处、verify unreviewed 分支、runtime judge wiring）；`test_review_evidence_read_051.py` 4/4。cube 修复后地铁重跑终态：**未看区间 23%（含 1390–1800s 全尾段）→仅 1790–1799.9s（0.6%）、观察帧 478→1648、窗口 30→84、canonical_bytes 拒绝 64+→0**（该进程早于 L4 落地，内容层仍降级属预期；全栈确认重跑 inv_64bda7dad23f0b63760751ac 进行中，中期 29/29 finished）。**暴力全栈重跑（inv_f626ecaedb89f708c1c69db9）：降级码 6→2→1，仅剩 independent_review_unavailable（单模型部署事实），6/6 头部命题 body_eligible=1、答案自动附「已复核、非独立验证」声明，698 帧/41 窗全片**；审计日志证实 judge=True 内容复核真实执行。**F2 追加**：count_instances `fragments` 超通用 256 数组上限→已加入类型化键+采样表（32），全 writer 测试+trace 安全 44/44 无回归。**平台已重启加载全部修复（pid 91186→13286，health 200）**。翻译功能（用户问题 2）P0/P1 已修**：整篇翻译首点零请求且原文标"机器翻译"→真启动；截断/空/仅思考译文拒绝且零缓存；空原文 422；超时 504 接线；RECIPE_VERSION v1→v2 清除中毒缓存；新增 gateway 真实路径契约测试 14 条（含变异验证），翻译全套 56 passed。**并行会话正在 core.py 实施 T019/L4 A1 单模型独立性豁免**（fast==strong 时描述类命题豁免独立性层），本会话未动 core.py；架构门禁 handle_turn 指纹漂移来自该并行改动，需其作者评审 baseline。
- 055 区域多路视频联合勘查与异常融合（2026-11-24，**离线实现与门禁完成 59/65，真实网关基线/T096 BLOCKED**）：同一区域 N 路（≤8）短/长视频（单段可达 30min）一次提交→区域级联合异常结论。**已落地**：① 聊天 `video_ids[]` 集合继承（`context_video_ids`）+ 前端多附件（≤8 路多选/拖拽/逐路移除/上传循环）+ statistics/monitoring/superpod 三分支 N>1 显式 `capability_gap`（消除静默取首段）；② **真实跨源子勘查去桩**：`investigate_source` 经 `_make_child_investigation_provider` 复用同一 InvestigationSession 内核（独立 transport 防父 LoopThread 死锁），扁平 args→NextSourceRequest 适配，parent_graph 真实 `merge_source_graph`，子成本投影父六键契约，子命题出生 suspected/body_eligible=False，缺 provider 诚实 failed_ranges（修复 5 层根因：macOS 系统代理劫持 loopback→502 需 NO_PROXY、mock 失败注入守卫、子复用父 HarnessRuntime 死锁、子成本审计键撞父六键校验、partial 缺双语原因）；③ **有界并行**：A4 for-each→`Semaphore(max_parallel_children)`（medium=1/high=2/max=4 effort 投影）+失败隔离+排队审计+每源分桶成本双账；④ **区域元数据**：V35 六表（region_groups/region_group_cameras/region_topology_edges/camera_clock_calibrations/region_fused_events/region_event_corroborations），`/api/regions/*` 18 端点，墙钟时间线三态（未知≠0 ±60s），修正→stale 传播，前端 region.html 登记页；⑤ **确定性区域融合**：`session/region_fusion.py` 零模型归约器（机位内去重 `(camera_id,subject_key,event_type)`+跨机位墙钟重叠+拓扑门控+独立性计数+confirmed 证据门+缺三元组只进局限），`build_region_dossier` 双语八段，接进 chat `region_dossier_summary` + `/api/regions/fuse` + A4 自动融合，前端 dossier 区域视图（202 异步+候选非身份红线）；⑥ **跨源候选+记忆**：`reid_compare` 跨源模式（恒 candidate_only/identity_claim=False/calibrated=False，omni_v1 非 re-ID 空间）、`memory_recall` 会话工具（代际门 fail-closed+撤回过滤+出处）、撤回传播到融合事件 stale、检索 camera/site 过滤+写侧元数据修复+回填；⑦ **GT 闭环**：多机位独立双标协议+登记表（blocked 诚实）+provisional 门禁+三臂融合对照+`eval_region_baseline.py`。**门禁**：dispatch `dbc4c5f9` 不变、架构 WORKTREE OK（count_growth=0/wiring 8/8，受指纹符号加法经显式评审 baseline）、i18n missing=0、密钥 0 新增命中。**不得宣称**：fixture/离线通过≠真实多机位召回；独立 GT 前质量指标全 provisional；跨源候选非身份、占用是估计值不跨机位求和；047 冷建档复用软依赖不宣称。**BLOCKED**：T031 N×30min 真实基线（缺≥4路≥1800s 素材+网关，脚本就绪 exit 2 无伪造）、T059 T096 混合源重跑（缺网关+素材）。详见 `specs/055-region-multisource-investigation/validation.md`。
- 056 华为云部署就绪整改（2026-11-24，**实现收口 62/67，5 项 BLOCKED 待环境**）：① **任意视频格式上传+入库归一化**（偿还 047 D1 CRITICAL）：服务端解码为唯一受理权威（前端门禁移除），ffprobe 真实容器/codec→真实 MIME（禁写死 video/mp4），`media/normalize.py` 决策树（cv2 实测 1 帧经验门，asis/remux faststart/H.264 分析副本/capability_gap/rejected），原件不可变 sha256 恒原件，PTS 三源时基（VFR>2% 禁线性估算），配额预检+入库溯源读取面；**真实 videoTest 28/28 归一化分析兼容 100%**。② **华为部署资产**：Dockerfile extras/digest、compose DB 心跳 healthcheck、`deploy/huawei/` override+双语指引、OBS/RDS 集成测试（skip-if-unset）。③ **模型接入**：白名单 DB 覆盖免重启+管理台 UI、huawei-maas 预设（base_url/模型待核实留空）、网关无关凭证候选、thinking 能力协商持久化 capabilities_json、兜底名单一源。④ **多用户加固**：注册限流+窗口锁定、邀请凭证一次性原子兑换（替代裸 tenant id）、每用户存储/并发配额、自助改密旧 JWT 立即失效+UI。⑤ **多副本密钥治理**：三钥 env>*_KEY_FILE>file 注入+物化 0600、生产 REPLICAS>1 禁自动生成 fail-fast、RESUME_LEADER 恢复门控、帧缓存逐副本。⑥ **一键安装+分发**：install.sh（预检/随机密钥/升级回滚卸载/purge）、离线包权重许可门、多源私有鉴权下载、发布流水线重包大小门（重包不入 git Release）、macOS/WSL2 指引、CI tag 发布。**门禁**：ruff/i18n/secrets/dispatch(dbc4c5f9)/architecture(count_growth=0) 全过；unit+contract 仅预存/环境/排序失败（memory_limit 计时、053 focus roi、provider chdir 单跑通过）。**BLOCKED 诚实**：T028 docker daemon、T029 华为 RDS/OBS/SWR/ELB、T037 真实 MaaS、T048 双副本实跑、T059 真机安装——离线能做全做，真实证待环境不冒充。V36 已实装（下一可用 V37）。详见 `specs/056-huawei-cloud-readiness/validation.md`。
- 仓库纪律补充：本机 `.venv` 无 ruff（`uv pip install -e '.[dev]'` 超时），提交前至少跑
  `pytest tests/unit tests/contract -q`；工作区可能同时有其他会话在写（capacity/film/格式化），
  不要 `git add -A`。

## 提交前

- 按主题分组；设计稿/截图/原型不要和代码混在一个提交。
- 涉及提示词/模型/管线参数：附 `gt_v2` 回归对比表。
- PR 使用 `.github/PULL_REQUEST_TEMPLATE.md`。

<!-- boundary: bc_no_realtime_claim | claim | 不宣称实时告警或毫秒级发现；本平台定位为事后深度取证与复核 | No real-time alarm or millisecond-level detection claims; the platform is positioned as post-event deep forensics and review | file:AGENTS.md -->
