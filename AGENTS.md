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

## 提交前

- 按主题分组；设计稿/截图/原型不要和代码混在一个提交。
- 涉及提示词/模型/管线参数：附 `gt_v2` 回归对比表。
- PR 使用 `.github/PULL_REQUEST_TEMPLATE.md`。
