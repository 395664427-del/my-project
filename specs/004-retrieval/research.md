# Research: 跨模态检索的模型、索引与语料决策

**Feature**: 004-retrieval | **Date**: 2026-10-22（v2，EmbeddingGemma 2 核对后修订）| **Plan**: [plan.md](plan.md)

本文件记录设计决策（D1–D17）、核对到的事实、被否决的方案与待验证项。所有模型规格以 2026-10-22 官方模型卡/HF API 为准；实现时必须把 revision 固定到 commit 并把指纹写入 `embedding_fingerprint`。

> **v2 修订要点**：`google/embeddinggemma-2`（740M，Apache-2.0，2026-09 发布）确实把文本/图片/视频/音频映射到**同一个 768 维空间**。因此 v1 架构从「双模型 + 多空间桥接」收敛为「单一 omni 空间为主 + 词法/属性辅助过滤」；SigLIP2 与 EmbeddingGemma 300m 降级为兜底代际。v1 版本文档保留在 git 历史中。

---

## D1. 模型事实：EmbeddingGemma 2（唯一主编码器）

`google/embeddinggemma-2`，HF 创建 2026-09-14、最后更新 2026-10-06，`model_type=embedding_gemma2`。

| 项 | 值 |
|---|---|
| 模态 | 文本（含代码）、图片、视频、音频；支持交错输入（`<|image|>` / `<|video|>` / `<|audio|>`） |
| 空间 | **单一共享 768 维空间**；任意模态嵌入可直接互比 |
| 维度 | 768；MRL 可截断到 512 / 256 / 128（截断后必须重新 L2 归一化） |
| 上下文 | 8,192 token，全模态共享 |
| token 预算 | 文本 1 token/subword；图片 280 token/张（约 29 张）；视频 140 token/帧（默认 1 fps，约 58 帧）；音频 25 token/秒（约 327 s） |
| 视觉软 token | 每图/帧 70–1120 可调；降低预算可到约 114 张/帧 |
| 参数 | 740M = 文本 270M（transformer 130M + embedder 140M）+ 视觉 170M + 音频 300M |
| 选择性加载 | 纯文本 270M；文本+图 440M；文本+音频 570M；全模态 740M |
| 精度 | bf16 / f32；**禁用 fp16**（会 NaN 或静默劣化） |
| 许可 | **Apache-2.0** |
| 依赖 | `sentence-transformers >= 6.1.0`（旧版会忽略多模态 dict 输入顺序）；transformers 新版 |
| 前缀 | 只作用于文本：`SearchQuery` = `task: search result \| query: `，`Document` = `title: none \| text: `；图片/视频/音频不加前缀；有标题的文档手写 `title: {t} \| text: {c}` |
| 处理器默认 | 图片 `image_seq_length=280`；视频 `fps=1, max_frames=32, max_soft_tokens=140`；音频 16 kHz 单声道，`audio_seq_length=280`（≈40 ms/token） |

基准（官方模型卡，768d）：

| 模态 | 基准 | 分数 |
|---|---|---|
| 文本 | MTEB Multilingual v2 | 61.36 |
| 文本 | MTEB Code v1 | 78.68 |
| 图像 | MIEB lite | 64.64 |
| 图像 | MMEB v2 Image (Mean Task, Hit@1) | 57.28 |
| 视觉文档 | MMEB v2 VisDoc | 67.84 |
| **视频** | MMEB v2 Video | **50.67** |
| 音频 | MSEB Retrieval (MRR@10) | 69.54 |
| 音频 | MAEB | 49.39 |

MRL 截断（MMEB overall）：512d 58.38；256d 56.24；128d 45.65（128d 多模态掉点明显）。

**结论**：
1. spec FR-001 的「同一相似度空间」在 EmbeddingGemma 2 上**成立**，前提是当前 active 代际使用 omni profile；legacy 双模型代际不成立，必须在能力接口里声明。
2. 视频原生嵌入（MMEB Video 50.67）明显弱于图像（57.28），音频（49.39）更弱；**帧级索引仍走图片模式**，视频原生向量只用于整段相似度，音频只做能力声明、不进 v1 验收门禁。
3. Apache-2.0 解除了 Gemma 1 代的 gated 许可顾虑；权重仍不进 Git，但不禁止随镜像/离线包分发。

**命名**：官方名是 **EmbeddingGemma 2**；「Gemma 2 Embedding」不是模型名——Gemma 2 是生成模型家族。设计文档与代码统一写 `embeddinggemma-2`。

---

## D2. 架构决策：单一 omni 空间为主，词法/属性为辅

### 选项

| 方案 | 做法 | 结论 |
|---|---|---|
| A. 单 omni 空间（采用） | EmbeddingGemma 2 编码全部模态；词法/属性只做精确过滤与 boost | 空间真实共享；模型数量从 2 降到 1；跨模态查询语义最直接 |
| B. 双模型 + 多空间桥接 | EmbeddingGemma 300m（文本）+ SigLIP2（视觉）+ RRF | 仅在 omni 模型不可用时作为兜底；两个空间不可直接比较 |
| C. 引入第三方统一模型 | VLM2Vec-V2 / GME / Gemini Embedding | 非必要；EmbeddingGemma 2 已满足，且 Apache-2.0 可自部署 |

**决策**：A。理由：
1. 单一空间消除了跨模型对齐、字幕桥、跨空间分数不可比的全部复杂度；
2. Apache-2.0 + 选择性加载 + ONNX 量化导出，部署路径比双模型更短；
3. 词法空间仍然必要：嵌入对车牌、编号、专名等精确 token 不敏感；
4. 属性/时间/空间过滤是 chips 与地图/时间轴视图的刚需；
5. B 保留为 `legacy` 代际：EmbeddingGemma 2 因合规/硬件原因不可用时，切换后能力接口必须声明「多空间、跨模态分数不可直比」。

**仍然需要 RRF**：omni、lexical、attribute 三类候选的原始分数不可比，融合仍用 RRF；但权重以 omni 为主（0.75–0.9），词法/属性只在精确匹配时抬升。

---

## D3. Profile 与选择性加载

| profile_id | 模型/配置 | 有效参数 | 模态 | 维度 | 用途 |
|---|---|---|---|---|---|
| `omni_v1` | `google/embeddinggemma-2` 全量 | 740M | 文/图/视频/音频 | 768（MRL 512/256/128） | 生产默认（GPU 推荐） |
| `omni_vi_v1` | `google/embeddinggemma-2`，`{"audio_config": null}` | 440M | 文/图/视频 | 768 | 不需要音频时的性价比档 |
| `omni_text_v1` | `google/embeddinggemma-2`，`{"vision_config": null, "audio_config": null}` | 270M | 文本 | 768 | CPU/边缘/降级；能力矩阵必须声明图/视频/音频不可用 |
| `legacy_text_v1` | `google/embeddinggemma-300m` | 300M | 文本 | 768 | 仅兜底代际（与 legacy_visual 组合） |
| `legacy_visual_v1` | `google/siglip2-so400m-patch14-384` | 1.1B | 图文 | 1152 | 仅兜底代际；与 legacy_text 不共空间 |
| `text_alt_qwen3` | `Qwen/Qwen3-Embedding-0.6B` | 0.6B | 文本 | 1024 | 备选评估（Apache-2.0、32K） |

规则：
- 一个部署只允许一个 active 代际；代际绑定一个 profile 组合。omni 代际只有一个 `omni_v1`；legacy 代际是 `legacy_text_v1 + legacy_visual_v1`。
- **选择性加载必须反映到能力接口**：`omni_text_v1` 下，图片/视频查询与「文搜图/文搜视频」返回 `unavailable`，不得返回空结果。
- 模型 revision、prompt 版本、加载配置（哪些编码器）、维度、精度全部进 `embedding_fingerprint`。

---

## D4. 视觉与视频路径

EmbeddingGemma 2 的视觉编码器可作为独立组件加载；视频默认按 **1 fps 采样帧**进入视觉编码器。

**索引侧**：
- 关键帧按**图片模式**编码：每帧一个 768d 向量（280 token/帧，默认预算）。这给出帧级粒度，支持时刻检索与片段聚合。
- 整段视频可选原生向量：`<|video|>` 走视频模式，140 token/帧、默认 `max_frames=32`；超过 32 帧分段编码后取均值或保留多向量。v1 只在需要「整段视频相似」时使用。
- 不做字幕桥：文本查询直接编码进同一空间，已能匹配图像/视频帧；字幕仍可索引（用于报告/OCR/语音转写检索），但不是跨模态必需。

**查询侧**：
- 图片查询：图片模式，单向量。
- 视频查询：帧集模式（每帧一个向量）做集合相似度；可选原生视频向量做整段相似度。两者 `basis` 必须区分。
- 视频采样上限与 token 预算：单次调用默认 ≤32 帧（处理器默认）；提高预算到 70 token/帧可到约 114 帧。查询视频总采样 ≤300 帧，分批编码。

**为什么不用 SigLIP2 做主力**：SigLIP2 文本塔中文弱、64 token 限制、与 EmbeddingGemma 不共空间；仅作 legacy 兜底。

---

## D5. 向量存储：pgvector 0.8.x，不引入新服务

**事实**：
- pgvector 0.8.0 引入 HNSW/IVFFlat **iterative index scans**，解决「过滤条件把候选筛空」的静默召回损失；用 `hnsw.iterative_scan = 'relaxed_order'`，并显式设置 `hnsw.max_scan_tuples`（不设上限会出现数百 ms 长尾）。
- `halfvec` 自 0.7 起支持，索引维度上限 4,000；`halfvec(768)` 可用，存储减半。
- 0.8.2 起包含并行 HNSW 构建修复；生产固定到最新 0.8.x（≥0.8.2），具体以 pgvector release notes 为准。
- HNSW 默认 `m=16`、`ef_construction=64`、`ef_search=40`；检索建议 `ef_search=100`。

**决策**：PostgreSQL 16 + pgvector ≥0.8.2，`halfvec(768)` + HNSW。理由：
1. 003 已经用 PostgreSQL；备份/鉴权/租户过滤/事务 outbox 都在同一库，少一个一致性边界；
2. v1 规模（≤500 万向量）在单节点能力内；
3. 过滤 + 向量混合查询用 SQL 表达最直接，属性 chips 可编译成 `jsonb` 条件；
4. Qdrant/Milvus 的收益主要在千万级以上/高并发，当前不值得增加运维面。

**参数基线**：

```sql
SET LOCAL hnsw.ef_search = 100;
SET LOCAL hnsw.iterative_scan = 'relaxed_order';
SET LOCAL hnsw.max_scan_tuples = 5000;

CREATE INDEX CONCURRENTLY idx_vec_omni_g7
  ON index_vectors USING hnsw (omni_vec halfvec_cosine_ops)
  WITH (m = 16, ef_construction = 64)
  WHERE generation_id = 7 AND omni_vec IS NOT NULL;
```

**否决**：FAISS（无事务/多副本/删除困难）；Qdrant/Milvus（多一个服务与运维面）；float32 `vector`（768d 存储翻倍，召回提升可忽略）。

**规模阈值**：>500 万向量或 >50 租户 → 按 `tenant_hash` 16 分区，每分区本地 HNSW；分区前先做基准。

---

## D6. 维度、精度与存储

| 项 | 选择 | 理由 |
|---|---|---|
| 主向量 | `halfvec(768)` | 768 是 EmbeddingGemma 2 原生维度；halfvec 减半 |
| MRL | 512/256 用于粗召回，768 用于最终排序；**128 不用于多模态** | 官方数据 128d 多模态掉点明显（MMEB 45.65） |
| 距离 | cosine + L2 归一化 | 官方相似度函数为 cosine；截断后必须重新归一化 |
| 精度 | bf16（GPU）/ f32（CPU）；**禁 fp16** | 官方明确 fp16 会 NaN 或静默劣化 |
| 量化 | ONNX q4/q4f16/fp16/quantized 可选 | ONNX 社区导出；q4 未公布基准，必须自测；**fp16 导出需先验证无 NaN**（官方明确 fp16 推理会 NaN/静默劣化） |

**存储体积（官方 ONNX 导出文件）**：

| 组件 | fp32 | fp16 | q4 |
|---|---|---|---|
| 文本模型 | 1.08 GB | 0.54 GB | 0.17 GB |
| 视觉编码器 | 0.67 GB | 0.34 GB | 0.11 GB |
| 音频编码器 | 1.17 GB | 0.59 GB | 0.19 GB |
| 合计 | ~2.9 GB | ~1.5 GB | ~0.47 GB |

向量索引：100 万条 768d halfvec = 1.5 GB 原始 + HNSW 约 4–6 GB；1000 万条约 50–70 GB。以 `pg_total_relation_size` 实测校准。

---

## D7. 分块、采样与索引粒度

### 文本

| 内容 | 分块 | 重叠 | 备注 |
|---|---|---|---|
| 事件描述 | 单条 ≤512 token | — | zh/en 各一条记录 |
| 报告 | 512 token | 64 | 8K 上下文可容纳更长，但 512 块更利于精确定位；可评估 1024 |
| VLM 摘要 | 单条 ≤512 | — | 超长截断并标注 |
| 帧字幕 | ≤128 | — | 可选；用于报告/OCR 检索，不是跨模态必需 |
| OCR/ASR | ≤256 | 32 | 有则索引 |
| 音频转写 | ≤512 | 64 | 可选（P5） |

事件/报告双语仍分条：EmbeddingGemma 2 是多语言模型，但混合语言文本会稀释单语查询锐度；分条成本极低。

### 视频/关键帧

- 索引帧走**图片模式**（280 token/帧，默认预算）；相邻帧 SSIM >0.98 去冗，复用 001 的抽帧。
- 入库未分析：场景切分 + 均匀补点，1 帧/2 s，单视频 ≤300 帧。
- 已分析：P2/P3 证据帧 + 场景首帧，≤300 帧，事件帧优先。
- 整段视频原生向量（可选）：1 fps、≤32 帧/次；更长时按 32 帧分段，取均值或保存多向量（阈值待基准）。
- 查询视频：5 分钟/900 帧上限，采样 ≤300 帧；分批编码（默认 32 帧/批，低 token 预算可放宽到 ~114）。
- **每个输入序列返回一个向量**：要帧级向量就每帧单独编码（批量调用），不要把多帧塞进一个输入再指望拿到逐帧向量。

### 音频（P5 可选）

- 16 kHz 单声道；25 token/s；处理器默认 `audio_seq_length=280`（≈11.2 s/条），可用上下文扩展到约 327 s。
- 以 `audio_chunk` 内容类型索引，主要服务「语音/环境声检索」；MAEB 49.39 偏低，**不进 v1 验收门禁**，能力接口如实声明。

---

## D8. 融合与评分

- omni 空间是主召回：`top_k` 内使用 cosine 排序。
- 词法/属性候选以 RRF 抬升：`score = Σ w_s / (60 + rank_s)`，`w_omni=0.75`、`w_lexical=0.15`、`w_attribute=0.10`（可按意图调整，如纯编号查询词法权重提高）。
- 无词法/属性命中时，直接使用 omni cosine 排序，`score_kind=omni_cosine_v1`；发生融合时 `score_kind=rrf_fused_v2`。响应必须给出 `basis` 与 `space_scores`。
- `score_scope=within_query`：cosine 在同一次查询内可比；跨查询不可比，界面必须标注。
- 事件级聚合：帧命中按 `event_id/doc_group_id` 合并，`max + 0.1 * mean(top3)`；时间 IoU>0.5 合并；MMR λ=0.7 可选。
- 分档：`strong`（omni cosine ≥0.62 且领先 ≥0.05）/ `weak`（0.45–0.62）/ `below_threshold`（<0.45 且无词法命中）。阈值由 `retrieval_v1` 校准。
- 不做 cross-encoder 重排：v1 无 pairwise 训练数据；先把召回与融合做对。

---

## D9. 跨语言

- EmbeddingGemma 2 在 100+ 语言上训练（训练语料覆盖 140+ 语言），中英在同一空间；**不再需要字幕桥**。
- 索引侧仍写 zh/en 两条记录（`doc_group_id` 聚合）：模型跨语言，但单语记录检索更锐。
- 查询侧：检测语言；中英直接编码；其他语言 v1 声明降级或走外部翻译（需预算开关）。
- 度量：`retrieval_v1` 分语言报告；跨语言 Δ = 同义查询两种语言的 R@10 差；目标 Δ ≤0.05。
- 需验证：SigLIP2 时代担心的中文文搜图问题，现在由 EmbeddingGemma 2 的图文对齐承担；分语言基准是必跑项（D17 Q2）。

---

## D10. 词法与中文分词

- PostgreSQL 内置 `to_tsvector('simple', ...)` 不做中文分词；`zhparser` 需要额外扩展与词典。
- **决策**：应用侧用固定版本 `jieba` 分词，写入 `index_records.lexical` 时把中文切成空格分隔 token，再用 `to_tsvector('simple', tokens)`；查询侧同一分词器、同一版本。
- 词典固定随包（`src/panoptes/retrieval/lexicon/`），不在运行时下载；版本进 `lexical_version` 指纹。
- 英文：小写 + 简单归一；精确匹配用 `pg_trgm` GIN 在 `text_norm` 上，只做 boost。
- 词法分数：`ts_rank_cd` + 精确短语 boost；不宣称 BM25。需要真正 BM25 时评估 ParadeDB `pg_search`。

**为什么保留词法**：嵌入对车牌、编号、专名、少量字符差异不敏感；监控检索里这些恰好重要。词法不做跨模态，只做精确与补召回。

---

## D11. 属性 chips

- 属性来源：008 感知输出（类别、颜色、车型、方向、轨迹）、场景包事件类型/严重度、人工标签。
- 存储：`attributes jsonb`，键名稳定英文（`class`、`color`、`vehicle_type`、`direction`、`severity`、`plate_hash`），双语展示词放场景包/i18n。
- 查询：chips → SQL `jsonb` 条件，与向量召回同一查询计划；每个 chip 的命中数可单独统计，用于可解释。
- 不做「属性向量」：属性是离散过滤，不是语义相似。

---

## D12. 索引新鲜度与 outbox

- SC-002 要求分析完成后 ≤60 s 可检索。
- **事务性 outbox**：任务终态与分析产物在同一数据库事务写 `index_outbox`；worker 异步消费。避免「任务完成但索引丢失」。
- worker 租约 60 s、心跳 15 s、`FOR UPDATE SKIP LOCKED`；失败退避 1/2/4/8/16 s，最多 5 次。
- 索引状态接口返回 `expected/indexed/pending/failed`，SC-002 的「零遗漏」用它核对。
- **不在任务请求里同步 embedding**：会把端到端时延从 5–6 min 推高，且 embedding 失败会拖垮任务终态。

**为什么不用数据库触发器直接调 HTTP**：触发器不能安全地做网络 I/O、不能重试/熔断、会阻塞事务。

---

## D13. 删除、租户与越权

- 删除：`deleted_at` 标记（事务内）→ 查询立即过滤 → 异步物理删除向量/缓存/缩略图。
- 租户：所有 SQL 首列 `tenant_id`；`user_id` 用于内容级隔离；API 从认证上下文取，不接受正文。
- 越权：返回 404，不泄漏资源是否存在（沿用 003 契约）。
- 缩略图：HMAC token 带 `tenant_id + record_id + version`；删除后 version 递增，旧 URL 失效。
- 记忆库：默认租户内；全局记忆需管理员显式开启 + 审计（FR-018）。

---

## D14. 评测设计

### `retrieval_v1` 结构

```yaml
benchmark_id: retrieval_v1
corpus_version: corpus_v1
queries:
  - id: q_text_zh_metro_fall_001
    domain: metro
    query: {modality: text, lang: zh, text: "有人在地铁扶梯上摔倒"}
    targets: [frame, event]
    relevant:
      - {clip_id: sfmp_xxx, t_start: 12.0, t_end: 18.0, grade: 2}
      - {clip_id: sfmp_yyy, t_start: 40.0, t_end: 48.0, grade: 1}
  - id: q_image_road_van_001
    domain: road
    query: {modality: image, asset: var/corpus/queries/van_001.jpg}
    targets: [frame, clip]
    relevant: [...]
  - id: q_video_community_fight_001
    domain: community
    query: {modality: video, asset: var/corpus/queries/fight_001.mp4}
    targets: [video, event]
    relevant: [...]
```

- 查询覆盖矩阵单元：文/图/视频 × 帧/事件/报告 × zh/en × 6 领域；音频单列 P5 试验集（不进 v1 门禁）。
- 相关度 3 级；2 人标注 + 1 人裁决；`grade=2` 要求时刻误差 ≤3 s。
- 指标：R@10、nDCG@10、MRR、moment hit@3 s、跨语言 Δ、no-hit 正确率、P95 延迟、索引新鲜度。
- 门禁见 plan §12.2；初始值由 006 校准，校准前只作「不回归」参考。
- 消融项：768 vs 256 MRL；图片模式 vs 视频原生模式；omni-only vs omni+lexical+attribute；选择性加载档位（270M/440M/740M）。
- 公共基准（MSR-VTT/VATEX/ActivityNet Captions/QVHighlights）只作模型 sanity check；官方 MMEB/MIEB/MSEB 分数作参照。

---

## D15. 语料与许可

（v1 结论不变，摘要如下；详细见 [corpus/sources.yaml](corpus/sources.yaml) 与 [corpus/README.md](corpus/README.md)。）

| 源 | 领域 | 规模 | 许可/访问 | 备注 |
|---|---|---|---|---|
| MEVA | 社区/多摄像头 | 328 h 地面 + 4.6 h 无人机 | CC BY 4.0；AWS 公开 | 训练场摆拍，非自然社区 |
| VIRAT | 社区/道路 | 8.5 h HD | 保护协议；data.kitware.com | 固定/空中机位；事件标注 |
| UCF-Crime | 社区/零售/道路 | 约 128 h、1,900 段 | 研究用途；网页获取 | 网络收集 CCTV；许可需核对 |
| XD-Violence | 社区/暴力 | 217 h、4,754 段 | 页面未声明许可；网盘 | 弱标签、含音频；许可需核对 |
| ShanghaiTech Campus | 校园/社区 | 13 场景、130 异常、27 万+ 帧 | 学术用途 | 像素级异常标注 |
| CUHK Avenue | 校园 | 16 训练 + 21 测试、30,652 帧 | 页面未声明许可 | 像素级异常框 |
| StreetScene | 街道 | 203,257 帧、205 异常、17 类 | 页面未声明许可；Zenodo DOI | MERL 固定摄像头 |
| MetroStation | 地铁 | 2,123 图、12,974 标签 | **CC0**；figshare 99.8 MB | 只有图片，不是视频 |
| SFMP | 地铁车厢 | 24 视频、13 h、20,390 图 | IEEE DataPort 订阅 | 鱼眼、旋转框 |
| AI City Challenge | 道路/交通 | 多赛道，2026 含异常/文本 ReID | 注册/协议 | 合成与真实混合 |
| UA-DETRAC | 道路 | 24 场景、约 10 h、8,250 车辆 | 研究用途 | 车辆检测/跟踪 |
| VisDrone | 航拍道路 | 288 段、261,908 帧、10,209 图 | 页面未声明许可 | 航拍，非固定监控 |
| MOT17/20 | 行人 | 多段 | 研究用途 | 跟踪基准 |
| URFD | 医疗/跌倒 | 70 序列（30 跌倒/40 ADL） | **CC BY-NC-SA 4.0** | 实验室，非医院 |
| MCFD | 医疗/跌倒 | 24 场景、8 摄像头 | 页面未声明许可 | 护理院模拟 |
| VFP290K | 跌倒 | 294,713 帧、178 视频、49 地点 | 论文称 CC BY 4.0（需核对） | 真实场景但非医院 |
| MOCS | 工地 | 41,668 图、174 工地 | 申请制、非商业 | 只有图片 |
| D-Fire | 烟火 | 21,000+ 图 | 仓库 LICENSE；子集条款不同 | 含监控视频子集 |

决策：只登记不自动下载；仓库只放清单；本地素材按引用（`PANOPTES_CORPUS_ROOT` + gitignored `local.yaml`）；许可不明仅内网；人脸/车牌不识别；现有 5 段种子保持 LFS 不动，**新增语料不再使用 LFS**。

---

## D16. 部署与运行时

| 后端 | 依赖 | 适用 | 备注 |
|---|---|---|---|
| `http` sidecar（默认） | `sentence-transformers >= 6.1.0` + torch | GPU/CPU 全模态 | 实现最快；镜像需独立（API 镜像不装 torch） |
| `onnx`（P2 起） | `onnxruntime` + tokenizers/processor | CPU、边缘、量化 | ONNX 社区已导出文本/视觉/音频三套，含 q4/q4f16/fp16/quantized |
| `stub` | 无 | 仅测试 | 固定哈希向量；生产检测到即 fail-fast |

- 精度：bf16（GPU）/ f32（CPU）；禁 fp16。
- 选择性加载通过 sidecar 启动配置指定；`/capabilities` 必须如实暴露。
- 量化：q4 体积 ~0.47 GB，但无官方基准；上生产前必须在 `retrieval_v1` 上对比 q4/q4f16/fp16/fp32，掉点 >2 个 R@10 点则不采用。ONNX 的 fp16 导出需逐批校验无 NaN/Inf（官方明确 fp16 推理会 NaN/静默劣化）。
- 缓存：`content_hash = sha256(profile + revision + prompt_version + 媒体解码后哈希)`；图片/音频/视频帧各自算内容哈希。
- 批处理：文本 64/批；图片 32/批；视频帧 32/批（默认预算）。

---

## D17. 待验证项（实现前/上线前）

| # | 待验证 | 方法 | 阻塞 |
|---|---|---|---|
| Q1 | 中文文搜事件/报告/图片在监控域是否达标 | `retrieval_v1` 分语言、分模态 | 是否接受 omni 单模型 |
| Q2 | 768 vs 512/256 MRL 的实际掉点 | 同语料消融；官方 MMEB 只作参考 | 是否用 256d 粗召回 |
| Q3 | 帧级图片模式 vs 视频原生向量的召回差异 | 视频查询分层对比（MMEB Video 50.67 偏低） | 视频层默认路径 |
| Q4 | q4/q4f16 ONNX 是否可用 | 量化档位对比；掉点 >2 点不采用 | CPU 部署可行性 |
| Q5 | 视频 32 帧/次上限对长视频查询的影响 | 分段池化 vs 降 token 预算到 70 | 查询采样策略 |
| Q6 | 音频检索是否值得做 | MSEB/MAEB + 自建小集 | 是否把音频纳入 v2 门禁 |
| Q7 | 选择性加载档位的能力/成本 | 270M/440M/740M 三档基准 | 默认部署档位 |
| Q8 | HNSW 过滤召回/延迟 | 1M 向量、10 租户、典型过滤组合压测 | 分区阈值 |
| Q9 | 报告块 512/64 vs 1024/128 | nDCG@10 对比 | 分块参数 |
| Q10 | RRF 权重是否稳定 | 网格搜索 + 交叉验证；分领域报告 | 权重默认值 |
| Q11 | 各公开源真实许可/再分发权 | 逐源核对 LICENSE/邮件确认 | 语料外演白名单 |
| Q12 | legacy 双模型代际是否保留 | 若 omni 稳定，标记 retired 并停止维护 | 组件数量 |

---

## 参考（核对日期 2026-10-22）

- EmbeddingGemma 2 模型卡：https://huggingface.co/google/embeddinggemma-2
- EmbeddingGemma 2 ONNX 导出：https://huggingface.co/onnx-community/embeddinggemma-2-ONNX
- EmbeddingGemma 2 LiteRT（端侧）：https://huggingface.co/litert-community/embeddinggemma-2-740m-litert-lm
- EmbeddingGemma（1 代，300M，纯文本）：https://huggingface.co/google/embeddinggemma-300m
- SigLIP 2（legacy 兜底）：https://huggingface.co/google/siglip2-so400m-patch14-384
- Qwen3-Embedding-0.6B：https://huggingface.co/Qwen/Qwen3-Embedding-0.6B
- BGE-M3：https://huggingface.co/BAAI/bge-m3
- pgvector：https://github.com/pgvector/pgvector
- MEVA：https://mevadata.org/ · VIRAT：https://viratdata.org/
- ShanghaiTech Campus：https://svip-lab.github.io/dataset/campus_dataset.html
- CUHK Avenue：https://www.cse.cuhk.edu.hk/leojia/projects/detectabnormal/dataset.html
- StreetScene：https://www.merl.com/research/downloads/StreetScene
- MetroStation：https://doi.org/10.6084/m9.figshare.20521848 · SFMP：https://doi.org/10.21227/edht-6v71
- AI City Challenge：https://www.aicitychallenge.org/ · VisDrone：https://github.com/VisDrone/VisDrone-Dataset
- URFD：http://fenix.ur.edu.pl/~mkepski/ds/uf.html · MCFD：http://www.iro.umontreal.ca/~labimage/Dataset/
- VFP290K：https://github.com/DASH-Lab/VFP290K · MOCS：https://www.openconstruction.org/datasets/detail.html?id=MOCS
- D-Fire：https://github.com/gaiasd/DFireDataset

> 链接可用性会变化；以 [corpus/sources.yaml](corpus/sources.yaml) 的 `status` 字段为准，获取前逐源复核许可。
