# Implementation Plan: 跨模态检索子系统

**Branch**: `004-retrieval` | **Date**: 2026-10-22（v2，EmbeddingGemma 2 核对后修订）| **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/004-retrieval/spec.md`；设计文档 v1.2 §3 / §8.3 / §9 M4；
本轮追加要求：文本搜视频、文本搜图、以图搜图、视频搜视频等全矩阵检索；多模态 embedding 配置与多维数据空间设计；
监控语料只登记、不下载、不入库。

---

## Summary

**EmbeddingGemma 2（`google/embeddinggemma-2`，740M，Apache-2.0）把文本、图片、视频、音频映射到同一个 768 维空间**，因此 v1 收敛为 **单一 omni 向量空间为主 + 词法/属性辅助过滤**：

- omni 空间承担全部跨模态语义召回（文搜图、图搜图、文搜视频、视频搜视频、音频检索）；
- 词法空间处理车牌/编号/专名等精确 token；属性空间处理 chips 硬过滤；两者用 RRF 抬升，不参与跨模态语义；
- 时间/空间/租户/来源是结构化过滤维度，不是向量空间；
- 误报记忆复用 omni 向量，仅降权。

spec 的三处问题随之修正：

1. **「Gemma 2 Embedding」命名错误**：官方名是 **EmbeddingGemma 2**；Gemma 2 是生成模型家族，不提供 embedding。此前的 EmbeddingGemma 300m 是**纯文本**一代，与 SigLIP2 不共空间——shì 1 代的问题，不是 2 代的问题。
2. **FR-001「同一相似度空间」在 omni 代际下成立**；但如果部署退回 legacy 双模型代际（EmbeddingGemma 300m + SigLIP2），该声明不成立，能力接口必须显式声明「多空间、跨模态分数不可直比」。
3. **视频/音频能力要诚实分档**：官方基准 MMEB v2 Video 50.67、MAEB 49.39，明显弱于图像 57.28；因此帧级索引走图片模式，视频原生向量只做整段相似度，音频不进 v1 验收门禁。

检索对象从「视频」扩展为 **帧 / 片段 / 事件 / 报告块 / 轨迹 / 整段视频 / 独立图片 /（可选）音频块**；查询模态覆盖 **文本（中/英）、图片、视频、（可选）音频**。

视频语料策略：**只提交清单，不提交内容**。公开数据集登记 URL/许可/访问方式；本地素材（`AIVIDEOTEST`、`09_视频素材`）通过 `PANOPTES_CORPUS_ROOT` 引用，媒体、缩略图、embedding 全部落在 `var/` 或外部挂载，永不进入 Git/LFS。现有 5 段种子视频是历史 LFS 资产，保留不动；**新增语料一律不进 LFS**。

---

## Technical Context

**Language/Version**: Python 3.11+（部署镜像 3.12）；前端零构建，不改。

**Primary Dependencies**:
- 现有：`fastapi`、`psycopg[binary]`、`pydantic`、`PyYAML`、`numpy`、`Pillow`、`opencv-python`、`requests`；
- 新增可选 extra `retrieval`：`onnxruntime>=1.18`（CPU 推理）、`tokenizers`（ONNX 文本编码）、`jieba`（中文词法切分，词典随包固定版本）；
- **API 镜像不引入 torch**；全模态推理放可选 sidecar `services/embed/`（独立镜像、独立扩缩容）；CPU/边缘可用 ONNX 量化导出；
- 向量索引：**PostgreSQL 16 + pgvector ≥ 0.8.2**（`halfvec(768)`、HNSW、`hnsw.iterative_scan`）；不新增 Qdrant/Milvus/FAISS 服务；
- 对象存储：沿用 003 的 Local/S3（MinIO）；视频、缩略图、embedding 缓存均走对象存储或 `var/`。

**Storage**:
- 关系库：`index_records`（元数据）、`index_vectors`（每代模型一份向量列）、`index_generations`、`index_outbox`、`search_audit`、`false_alarm_memory`、`corpus_*` 登记表；
- 向量：主列 `omni_vec halfvec(768)`；legacy 代际可选 `legacy_text_vec halfvec(768)`、`legacy_visual_vec halfvec(1152)`；不存 float32 全量；
- 词法：`tsvector` + GIN；中文在写入侧用固定版本 jieba 切分后以空格连接，查询侧同一分词器，`simple` 配置；
- 属性：`jsonb` + GIN；时间/空间/来源用 btree/GiST；
- 模型权重：`var/models/embedding/`（gitignored），清单进 `var/models/manifest.yaml`（已存在的白名单）。Apache-2.0 允许随镜像/离线包分发，但仍不进 Git。

**Testing**:
- 单元：融合排序、去重、分档、RRF 权重、分词、游标、租户过滤、删除过滤、MRL 截断后归一化，全部确定性；
- 契约：`contracts/search-response.schema.json` 校验响应；错误形状与 003 对齐；
- 集成：`stub` embedder（确定性哈希向量，仅测试）跑通「入库 → 索引 → 四类查询 → 命中回溯」；真实模型走 `--allow-model` 显式开启；
- 评测：`retrieval_v1` 基准（见 §12），模型/提示词/维度/加载档位/融合权重任一变更必须出对比表（宪法 VI）。

**Target Platform**: Linux 服务器（GPU 推荐；CPU 可跑文本/图像，q4 量化可降内存）；macOS 开发机；Docker Compose。

**Project Type**: Single project（`src/panoptes/retrieval/` + `tests/`），API 侧不引入新进程；embedding 为可选 sidecar/ONNX 后端。

**Performance Goals**:
- 文本/图片查询 P95 ≤ 2 s、视频查询 P95 ≤ 10 s（100 万帧、单租户、缓存预热；SC-009 的初始口径）；
- 索引新鲜度 ≤ 60 s（SC-002）；单批 embedding 文本 64、图片 32、视频帧 32；失败重试 1 次；
- 索引写入不进入 P0–P6 主链路；分析任务完成只写 outbox，不同步等 embedding。

**Constraints**:
- 检索不得用于时刻定位/接触判定（宪法 I；spec FR-023）；命中必须能回溯到证据；
- 不新增视频专有模型（动作识别/VAD）；omni 编码器是通用多模态表示模型，属于允许范围；
- 精度禁 fp16（官方明确 NaN/静默劣化）；MRL 截断后必须重新归一化；
- 单查询最多跨 3 类召回（omni/lexical/attribute）、每类 top-100、融合后 top-100 再截断；禁止无界扫描；
- 中英双语的用户可见字段必须双份；缺翻即回归。

**Scale/Scope**:
- v1 设计容量：50 租户、1 万段视频、100 万关键帧、10 万事件、10 万报告块；
- 超过 500 万向量或 50 租户时启用按 `tenant_hash` 分区（见 §4.3）；
- 语料目标：6 大领域、≥120 段独立视频、≥120 条检索查询（见 §13）。

---

## Constitution Check

*GATE: 必须在 Phase 0 前通过；Phase 1 后复核。*

| 原则 | 本计划如何满足 | 结论 |
|---|---|---|
| **I. 证据链优先** | 检索只产出「相似线索 / 记忆」，不作为事件定性；命中携带 `event_id`、`report_id`、`evidence_refs`；误报记忆只降权不隐藏；视频查询的事件模式层在查询视频未分析时显式降级，不伪造事件描述。 | PASS |
| **II. 免费信号先行** | embedding 在入库/分析完成后异步执行，零 VLM token、零在线模型调用；不进入 P0–P6 决策链；离线/缺模型时如实不可用。 | PASS |
| **III. 通用模型优先** | EmbeddingGemma 2 是通用多模态表示模型，替代了「文本模型 + 视觉模型」两个专用编码器，模型家族从 2 降到 1；不引入动作识别/VAD 专用网络。 | PASS |
| **IV. 双语完备** | 事件/报告/摘要按 zh、en 各写一条记录，`doc_group_id` 聚合；查询语言协商；跨语言召回单独度量；缺翻进回归门禁。 | PASS |
| **V. 诚实降级** | 每空间返回 `ok/degraded/unavailable`；选择性加载导致模态缺失时能力接口显式声明；「未命中」只在所有必需空间可用时成立；视频无有效帧返回 422。 | PASS |
| **VI. 对照组与回归纪律** | 新增 `retrieval_v1` 基准与 `embedding_fingerprint`；模型、revision、维度、MRL、量化、加载档位、prompt、融合权重任一变更必须附对比表，否则不予合并。 | PASS |
| **VII. 场景包边界** | 领域词汇只在场景包的事件签名模板/同义词表里；检索代码不写死「地铁/医院/公路」词表；新增领域只加包参数与语料。 | PASS |
| **VIII. 凭证纪律** | 权重运行时挂载，日志不出现 token/密钥；embed sidecar 仅内网、Bearer token 从环境注入；查询日志不记录原图/原视频。 | PASS |

**Complexity Tracking**：

| 新增复杂度 | 为什么需要 | 更简方案为何不够 |
|---|---|---|
| 可选 embedding sidecar | 避免 API 镜像引入 torch；GPU/CPU 独立扩缩容 | 全部放 API 进程会让网关内存/启动时间不可控 |
| 词法 + 属性辅助空间 | 嵌入对车牌/编号/专名不敏感；chips 需要可解释硬过滤 | 纯向量会把「粤B12345」和「白色面包车」混为一谈，且 chips 无法解释 |
| 每代模型一份向量列/索引 | 换模型/换维度/切 legacy 必须可回滚、可灰度 | 原地覆盖会让新旧查询混用不同空间，分数不可复现 |
| legacy 双模型代际 | 合规/硬件导致 omni 不可用时的兜底 | 无兜底时整条检索链路不可用；但默认不启用，稳定后标记 retired |

---

## 1. 模型事实（2026-10-22 核对）

| 项 | `google/embeddinggemma-2` |
|---|---|
| 模态 | 文本（含代码）、图片、视频、音频；支持交错输入 |
| 空间 | **单一共享 768 维空间** |
| 维度 | 768；MRL 512/256/128（截断后重新归一化） |
| 上下文 | 8,192 token（全模态共享） |
| token 预算 | 文本 1/subword；图片 280/张（约 29 张）；视频 140/帧（1 fps，约 58 帧）；音频 25/s（约 327 s） |
| 参数 | 740M = 文本 270M（transformer 130M + embedder 140M）+ 视觉 170M + 音频 300M |
| 选择性加载 | 纯文本 270M / 文本+图 440M / 文本+音频 570M / 全模态 740M |
| 精度 | bf16 / f32；禁 fp16 |
| 许可 | **Apache-2.0**（2026-09-14 发布，2026-10-06 更新） |
| 基准 | MMEB v2 Image 57.28 / Video 50.67 / VisDoc 67.84；MIEB lite 64.64；MTEB multilingual v2 61.36；MSEB Retrieval 69.54；MAEB 49.39 |

命名规则：官方名 **EmbeddingGemma 2**；代码与文档统一用 `embeddinggemma-2`。不要写「Gemma 2 Embedding」（Gemma 2 是生成模型家族，不产出 embedding）。

---

## 2. 检索能力矩阵（v1 范围）

图例：✅ 直接支持；◐ 降级/间接支持（必须标明依据）；— 不在 v1。

| 查询 \ 目标 | 帧/图片 | 片段 | 事件 | 报告块 | 轨迹 | 整段视频 | 音频块 |
|---|---|---|---|---|---|---|---|
| **文本（zh/en）** | ✅ omni | ✅ | ✅ | ✅ | ◐ 事件/属性间接 | ◐ 视频级聚合 | ◐ P5 |
| **图片** | ✅ omni | ✅ | ◐ 关联证据 | ◐ 字幕/转写文本 | — | ◐ 聚合 | — |
| **视频** | ✅ 帧集 | ✅ 集合相似度 | ◐ 事件层 | ◐ | — | ✅ 帧集 + 原生 | ◐ P5 |
| **音频（P5）** | ◐ | ◐ | ◐ | ◐ 转写 | — | ◐ | ✅ 音频块 |
| **文本 + 属性 chips** | ✅ | ✅ | ✅ | ✅ | ◐ | ◐ | ◐ |

- **文本搜图** = 文本查询 × `content_type in (image, frame)`；omni 空间直接支持。
- **以图搜图**、**视频搜图** 同空间；任务内检索加 `filters.task_id`。
- 视频查询分两路：**帧集模式**（每帧一个 omni 向量，做集合相似度，支持时刻定位）与**原生视频模式**（1 fps、≤32 帧/次，得到整段向量，只做整段相似度）。响应必须标明 `basis` 是哪一个。
- 音频（P5）：模型支持，但 MAEB 49.39 偏低，能力声明但**不进 v1 验收门禁**。
- 人脸检索、车牌身份检索不在 v1；`plate_hash` 仅做同车去重/精确匹配。

---

## 3. 总体架构

```
                     ┌──────────────────────────────────────────────┐
 上传/分析完成 ──────▶│ 索引 outbox（与任务完成同事务写入）           │
                     └──────────────┬───────────────────────────────┘
                                    ▼
                     ┌──────────────────────────────────────────────┐
                     │ index worker（独立进程/租约队列）             │
                     │  · 关键帧采样/复用 P0 帧                      │
                     │  · 文本清洗/双语分条/报告分块                 │
                     │  · omni 编码（文本 / 图片 / 视频帧 / 音频）   │
                     │  · 属性抽取（复用 perception 输出）           │
                     │  · 写 index_records / index_vectors           │
                     └──────────────┬───────────────────────────────┘
                                    ▼
   ┌────────────────────────────────────────────────────────────────────┐
   │ PostgreSQL 16 + pgvector                                           │
   │  omni(HNSW halfvec 768)  lexical(GIN tsvector)                     │
   │  attribute(GIN jsonb)    temporal/spatial(btree/GiST)              │
   │  memory(false-alarm)     legacy_*(仅兜底代际)                       │
   └──────────────────────────────┬─────────────────────────────────────┘
                                  ▼
   ┌────────────────────────────────────────────────────────────────────┐
   │ 查询规划器（intent → 召回类 → 过滤 → RRF → 聚合/去重 → 分档）      │
   └──────────────────────────────┬─────────────────────────────────────┘
                                  ▼
                    POST /api/v1/search（003 网关落地）
```

组件职责：

| 组件 | 位置（建议） | 职责 |
|---|---|---|
| `retrieval/embedding` | `src/panoptes/retrieval/embedding/` | provider 抽象：`http`（sidecar）、`onnx`（本地 CPU）、`stub`（仅测试）；模态输入、批处理、超时、熔断、缓存 |
| `retrieval/indexer` | `src/panoptes/retrieval/indexer.py` | outbox 消费、帧采样、文本分块、幂等写入、代际切换 |
| `retrieval/spaces` | `src/panoptes/retrieval/spaces/` | omni/lexical/attribute 召回；统一 `Candidate` 形状 |
| `retrieval/fusion` | `src/panoptes/retrieval/fusion.py` | RRF、意图权重、事件级聚合、去重、MMR、分档 |
| `retrieval/query` | `src/panoptes/retrieval/query.py` | 查询解析、语言检测、chips 编译、计划生成 |
| `retrieval/service` | `src/panoptes/retrieval/service.py` | 对外用例；租户上下文、错误语义、审计 |
| `services/embed/` | 可选 sidecar | 加载 omni profile（可选编码器）；HTTP 契约见 `contracts/embedding-service.md` |

**不新增向量数据库服务**：pgvector 已满足 v1 规模；引入 Qdrant/Milvus 会增加备份、鉴权、租户隔离与运维面，收益不足。超过 500 万向量再评估。

---

## 4. 多维数据空间

「多维」不是把向量维度调大，而是给每条记录一个**可过滤、可解释、可分区**的坐标。v1 定义 10 个维度：

| # | 维度 | 取值示例 | 作用 | 落地 |
|---|---|---|---|---|
| 1 | 召回空间 | `omni` / `lexical` / `attribute` / `memory` / `legacy_text` / `legacy_visual` | 决定用哪个召回器 | 独立索引列/表 |
| 2 | 内容类型 | `frame` / `clip` / `event` / `report_chunk` / `summary` / `track` / `image` / `video` / `audio_chunk` | 目标过滤、动作语义 | `content_type` |
| 3 | 时间 | 绝对时间、视频内 `[t_start,t_end]` | 时刻定位、片段聚合 | btree + 区间条件 |
| 4 | 空间 | `site_id` / `camera_id` / `geo` / ROI | 地图视图、同机位检索 | btree/GiST（`geo` 可空） |
| 5 | 场景 | `scenario_pack` / `event_type` / `severity` | 场景包过滤、路由 | btree + jsonb |
| 6 | 实体/属性 | 类别、颜色、车型、衣着、方向、`plate_hash` | chips 二次过滤、可解释 | `jsonb` + GIN |
| 7 | 来源 | `ingest` / `analysis` / `upload` / `memory`；`task_id` / `event_id` / `report_id` | 回溯证据、任务内检索 | 关系列 + 索引 |
| 8 | 租户 | `tenant_id` / `user_id` / ACL | 隔离，所有查询强制 | 首列过滤；必要时分区 |
| 9 | 模型代际 | `generation_id` / `profile_id` / `mrl_dim` | 灰度、回滚、可复现 | 代际表 + 部分索引 |
| 10 | 生命周期 | `active` / `tombstoned` / `reembed_pending` / `stale` | 删除、重建、诚实新鲜度 | `deleted_at` / `status` |

一条记录的坐标示例：

```text
(tenant=acme, user=u42,
 space=omni, content=frame,
 t=12.4s, site=cam-07, scenario=traffic,
 entity={class:van, color:white},
 provenance=analysis/task-123/event-9,
 generation=g7, mrl=768, lifecycle=active)
```

### 4.1 召回空间清单

| 空间 | 编码器 | 记录内容 | 查询输入 | 主要用途 |
|---|---|---|---|---|
| `omni` | EmbeddingGemma 2（768d） | 关键帧、上传图片、事件描述、报告块、摘要、OCR/ASR、视频帧、可选音频 | 文本/图片/视频/音频 | 全部跨模态语义召回 |
| `lexical` | 无模型 | 双语文本、编号、专名 | 文本 | 精确词、车牌/编号、专名补召回 |
| `attribute` | 无模型 | 感知输出/人工标签 | chips | 二次过滤、可解释 |
| `memory` | 复用 omni | 已确认误报样本 | 候选向量 | 仅降权，不返回命中 |
| `structured` | 无模型 | 时间/空间/来源/租户 | 过滤条件 | 任务内、地图、时间轴、隔离 |
| `legacy_text` / `legacy_visual` | EmbeddingGemma 300m / SigLIP2 | 同 omni | 文本 / 图片 | 仅兜底代际；两空间不可直比 |

> omni 是唯一跨模态空间；lexical/attribute 是过滤与精确召回，不是「另一个语义空间」。

### 4.2 记录类型与向量

| `content_type` | omni 向量 | 说明 |
|---|---|---|
| `frame` | 必需（图片模式，280 token） | 关键帧；`t_start=t_end` |
| `clip` | 帧向量聚合 | 连续帧，gap ≤ 3 s |
| `event` | 必需（事件签名文本，zh/en 各一条） | 事件级检索 |
| `report_chunk` | 必需（zh/en 各一条） | 512 token / 64 overlap |
| `summary` | 必需 | VLM 摘要 |
| `track` | 可选 | v1 不做轨迹向量 |
| `image` | 必需 | 独立图片资产 |
| `video` | 可选（原生视频向量） | 1 fps、≤32 帧/次；只做整段相似度 |
| `audio_chunk` | 可选（P5） | 16 kHz 单声道；25 token/s |

### 4.3 分区与过滤策略

1. **租户**：所有 SQL 首列 `tenant_id = $ctx`；内容记录再带 `user_id`。API 永不接受客户端传入的 `tenant_id`。
2. **代际**：`index_vectors.generation_id` 指向当前 active 代；HNSW 索引按代建部分索引，切换后代际更新，旧代保留只读 7 天供回滚。
3. **内容类型/场景**：作为普通过滤列；不按类型拆表，避免跨类型融合时多次 JOIN。
4. **过滤召回不足**：`SET LOCAL hnsw.iterative_scan = 'relaxed_order'`，并显式 `hnsw.max_scan_tuples = 5000`（不设上限会导致长尾延迟）。
5. **规模阈值**：> 500 万向量或 > 50 租户时，按 `tenant_hash` 16 分区，每分区本地 HNSW；分区键不进入向量本身。

---

## 5. Embedding 配置

### 5.1 Profile 定义

| profile_id | 模型/配置 | 有效参数 | 模态 | 维度 | 距离/精度 | 许可 | 用途 |
|---|---|---|---|---|---|---|---|
| `omni_v1` | `google/embeddinggemma-2` 全量 | 740M | 文/图/视频/音频 | 768；MRL 512/256/128 | cosine；bf16/f32 | Apache-2.0 | 生产默认（GPU 推荐） |
| `omni_vi_v1` | `{"audio_config": null}` | 440M | 文/图/视频 | 768 | cosine；bf16/f32 | Apache-2.0 | 不要音频时的性价比档 |
| `omni_text_v1` | `{"vision_config": null, "audio_config": null}` | 270M | 文本 | 768 | cosine；f32/bf16 | Apache-2.0 | CPU/边缘；能力矩阵声明图/视频/音频不可用 |
| `legacy_text_v1` | `google/embeddinggemma-300m` | 300M | 文本 | 768 | cosine；bf16/f32 | Gemma Terms | 仅兜底代际 |
| `legacy_visual_v1` | `google/siglip2-so400m-patch14-384` | 1.1B | 图文 | 1152 | cosine；bf16/f32 | Apache-2.0 | 仅兜底代际；与 legacy_text 不共空间 |
| `text_alt_qwen3` | `Qwen/Qwen3-Embedding-0.6B` | 0.6B | 文本 | 1024；MRL 32–1024 | cosine；bf16 | Apache-2.0 | 备选评估（32K） |

规则：
- **一个部署只允许一个 active 代际**；omni 代际只含一个 omni profile；legacy 代际由 `legacy_text_v1 + legacy_visual_v1` 组成，能力接口必须声明多空间。
- **一个部署只允许一个 text profile + 一个 visual profile 同时 active**（legacy 模式下）。
- 维度、MRL、精度、加载配置、prompt 版本全部进 `embedding_fingerprint`；任一变化触发重建。
- **禁 fp16**；MRL 截断后重新 L2 归一化；查询与索引必须同维度。

### 5.2 Prompt 与输入模板（版本化，不内联）

```text
# omni_v1 / 文本检索
query:    "task: search result | query: {text}"
document: "title: {title_or_none} | text: {text}"

# omni_v1 / 事件签名（文本模态）
pattern:  "task: search result | query: 场景={scenario}; 类型={event_type}; 参与方={parties}; 动力学={dynamics}; 严重度={severity}; 描述={description}"

# omni_v1 / 报告块（文本模态）
report:   "title: {report_title} | section: {section} | text: {chunk}"

# 媒体输入（图片/视频/音频）不加前缀；交错输入用占位符：
#   "画面：<|image|> 与前一帧对比；音频：<|audio|>"
```

- Prompt 模板存 `src/panoptes/retrieval/prompts/` 并带版本号（如 `eg2-retrieval-v1`）；报告与评测记录版本。
- 事件/报告按 zh、en 各写一条记录；不要把两种语言拼进同一条文本。
- 报告块 512 token、overlap 64；事件描述 ≤512 token；字幕 ≤128 token；音频块按 25 token/s 控制，默认单条 ≤280 token（≈11.2 s）。
- 图片/视频帧默认 280 token/张；需要更多帧时降到 70 token/张（质量换容量），该选择进 fingerprint 并跑消融。

### 5.3 运行时

- **默认进程内后端（2026-10-23 已落地）**：`PANOPTES_RETRIEVAL_EMBEDDER=embeddinggemma2` + `PANOPTES_RETRIEVAL_MODEL_DIR`，sentence-transformers 直接加载 PyTorch 权重；`PANOPTES_RETRIEVAL_MODEL_DEVICE=auto|mps|cuda|cpu`，`PANOPTES_RETRIEVAL_MODEL_DTYPE=float32|bfloat16`（fp16 直接拒绝）。适合单机/开发；API 镜像体积与内存由部署侧决定。
- **Sidecar（生产推荐）**：`PANOPTES_EMBED_BACKEND=http`，指向内网 `PANOPTES_EMBED_URL`（Bearer token），把 torch 从 API 进程剥离、独立扩缩容。当前仓库尚未提交 `services/embed/`，属待补实现。
- **CPU/边缘**：`PANOPTES_EMBED_BACKEND=onnx` 仍是**未实现**路径——官方仓库只提供 safetensors，没有 ONNX 导出；不得把 `onnx` 写成可用后端。
- **测试**：`PANOPTES_EMBED_BACKEND=stub`，固定哈希向量；仅测试环境，生产启动时检测到 stub 直接 fail-fast。
- 权重与缓存：HF 缓存可在外部卷（符号链接也行），权重目录只要求运行时可读；不可读 → `EmbedderUnavailable` → `/capabilities` 降级，不回退 stub。
- 阈值：每个 profile 自带 `thresholds`（`text_weak/text_strong/media_weak/media_strong`）；配置值为 0 时按 profile 取，>0 才覆盖。换编码器必须重标定，不能沿用上一个模型的余弦刻度。
- 批处理：文本 64/批、图片 32/批、视频帧 32/批；单批超时 2 s；失败重试 1 次；连续 3 次失败熔断 30 s。
- 缓存：`content_hash = sha256(profile + revision + prompt_version + 文本规范化或媒体解码哈希)`；命中缓存不再调用模型。
- 模型加载：sidecar 启动时 warmup（文本 4 条 + 1 图 + 1 视频帧 + 1 音频）；`/health/ready` 只有已加载模态 warmup 成功才 200。

### 5.4 部署体积与量化

| 组件 | fp32 | fp16 | q4 |
|---|---|---|---|
| 文本模型 | 1.08 GB | 0.54 GB | 0.17 GB |
| 视觉编码器 | 0.67 GB | 0.34 GB | 0.11 GB |
| 音频编码器 | 1.17 GB | 0.59 GB | 0.19 GB |
| 合计 | ~2.9 GB | ~1.5 GB | ~0.47 GB |

- q4 无官方基准；上生产前必须在 `retrieval_v1` 对比 q4/q4f16/fp16/fp32，R@10 掉点 >2 点则不采用。
- **ONNX 的 fp16 导出只是体积档**：官方明确 fp16 推理会 NaN/静默劣化；采用前必须逐批校验无 NaN/Inf，并优先 fp32/bf16/q4f16。
- 选择性加载：不要音频 → 省 1.17 GB（fp32）；纯文本 → 再省 0.67 GB。
- 权重不进 Git；Apache-2.0 允许随镜像/离线包分发，镜像构建方式由部署决定。

---

## 6. 查询流水线

```text
1. 解析请求：模态、语言、目标类型、过滤、top_k、explain
2. 语言检测（zh/en/und）；非中英 → 能力声明 + 降级
3. 查询规划：
   - 文本 → [omni, lexical, attribute]
   - 图片 → [omni]
   - 视频 → 采样 ≤300 帧 → [omni 帧集] +（可选）[omni 原生视频] +（已分析时）[omni 事件签名]
   - 音频（P5）→ [omni 音频]
4. 每类召回 top-100（带结构化预过滤）
5. RRF 融合：score = Σ w_s / (60 + rank_s)
6. 事件级聚合/去重：同 doc_group_id / event_id / 时间 IoU>0.5 合并
7. MMR 多样性（可选，λ=0.7）
8. 分档与包装：basis、space_scores、degraded、freshness、actions
9. 审计：query_id、耗时、空间状态、命中数；不记录原图/原视频
```

### 6.1 意图权重（v1 默认，可配置）

| 查询意图 | omni | lexical | attribute |
|---|---|---|---|
| 文搜事件/报告 | 0.85 | 0.15 | — |
| 文搜图/帧 | 0.90 | 0.10 | — |
| 图搜图/帧 | 1.00 | — | — |
| 视频帧集 | 1.00 | — | — |
| 视频原生 | 1.00 | — | — |
| 含编号/车牌 | 0.45 | 0.55 | — |
| 含 chips | omni 召回 + attribute 硬过滤 | | |

- 无词法/属性命中时直接用 omni cosine：`score_kind=omni_cosine_v1`。
- 发生融合时 `score_kind=rrf_fused_v2`。
- 权重是排序先验，不是概率；响应必须说明「分数仅在同一次查询内可比」。

### 6.2 事件级聚合与时刻定位

- 帧命中先按 `(video_id, event_id/doc_group_id)` 聚合；片段边界 = 连续命中帧，gap ≤ 3 s。
- 事件得分 = `max(frame_score) + 0.1 * mean(top3 frame_score)`；上限 1.0。
- 命中时刻 = 最高分帧的 `t_start`；区间 = 聚合片段 `[min_t, max_t]`；`moment_precision_s` 在响应中声明。
- 同一事件不因 ingest/analysis 两条来源重复计数（`doc_group_id` + `event_id` 去重）。

### 6.3 视频查询

- 解码上限：5 分钟或 900 帧；采样 = 场景切分 + 均匀补点，最多 300 帧；超限在 `query_truncation` 声明（FR-014 建议值）。
- **帧集模式（默认）**：每帧一个 omni 向量（图片模式），对每个目标片段取 `max` over 查询帧；片段得分取 top-3 查询帧均值。
- **原生视频模式（可选）**：1 fps、≤32 帧/次（处理器默认；上下文可到约 58 帧），得到整段向量；更长视频分段后均值/多向量（策略待基准）。
- **事件模式层**：查询视频已分析（有事件描述）时，用事件签名做 omni 检索；否则返回 `event: unavailable(reason=query_video_not_analyzed)`，不得用视觉向量冒充。
- 无有效帧：422 `query_video_undecodable`。

### 6.4 分档与「未命中」

- `strong`：omni cosine ≥ 0.62 且与第 2 名有 ≥0.05 差距；
- `weak`：omni cosine ∈ [0.45, 0.62)，或融合分低但词法精确命中；
- `below_threshold`：全部 < 0.45 且无词法命中 → 默认不返回，响应给 `no_hit_reason` + 放宽建议。
- 阈值来自 `retrieval_v1` 校准，放配置表；变更走宪法 VI 回归。

---

## 7. 索引生命周期

### 7.1 触发点

| 事件 | 写入内容 | 时机 |
|---|---|---|
| 视频入库完成 | 关键帧 + 可选字幕/摘要 | 异步 outbox；不阻塞上传响应 |
| 分析任务完成 | 事件、关键帧、测量摘要、报告块 | 与任务终态同事务写 outbox（事务性 outbox） |
| 图片上传 | 图片记录 + omni 向量 | 同步校验、异步索引 |
| 音频（P5） | 音频块 + omni 向量 | 异步 |
| 误报确认/撤销 | `false_alarm_memory` 记录/撤销 | 同步写，下一次查询立即生效 |
| 视频删除/撤下 | tombstone + 异步物理删除向量/缩略图 | 事务内标记，查询立即过滤 |

### 7.2 Outbox 与幂等

```text
index_outbox(id, tenant_id, aggregate_type, aggregate_id, event, payload,
             status[pending|running|done|failed], attempts, next_run_at,
             last_error, created_at, updated_at)
```

- worker 以 `FOR UPDATE SKIP LOCKED` 领取，租约 60 s，心跳 15 s；失败指数退避，最多 5 次，之后 `failed` 并在索引状态接口暴露。
- 幂等键：`(tenant_id, aggregate_type, aggregate_id, embedding_fingerprint)`；重复事件不重复写。
- 单任务产物计数：`expected_events`、`indexed_events`、`expected_frames`、`indexed_frames`；SC-002 的「零遗漏」用这些计数核对。

### 7.3 代际与重建

1. 新 profile/维度/prompt/加载配置 → 创建 `index_generations(status=building)`；
2. 后台按租户/视频分页重算，写新代 `index_vectors`；
3. 建新代 HNSW 索引（`CREATE INDEX CONCURRENTLY`），校验计数与抽样一致性；
4. 原子切换 `index_generations.active`；查询只读 active 代；
5. 旧代保留 7 天只读，之后删除行与索引。
- 重建期间查询继续用旧代；响应 `freshness.generation` 声明所用代际。
- 重建失败：旧代继续服务，状态 `failed` + 原因；不得半切换。

### 7.4 删除与保留

- `deleted_at` 非空 → 所有查询过滤；缩略图 URL 立即失效（HMAC token 带版本）。
- 物理删除异步：向量行、缓存、缩略图；审计保留删除请求与操作者。
- 保留策略继承 003 的 `PANOPTES_RETENTION_DAYS` / `PANOPTES_VIDEO_RETENTION_DAYS`；派生向量不得比源视频活得更久。

---

## 8. 存储与容量估算

```sql
-- 元数据（每条可检索内容一行）
index_records(
  id bigserial primary key,
  tenant_id text not null,
  user_id text,
  content_type text not null,          -- frame|clip|event|report_chunk|summary|track|image|video|audio_chunk
  source_type text not null,
  video_id text, task_id text, event_id text, report_id text,
  doc_group_id text not null,
  lang text,                           -- zh | en | und
  t_start numeric, t_end numeric,
  site_id text, camera_id text, geo point,
  scenario_pack text, event_type text, severity text,
  attributes jsonb not null default '{}',
  text_zh text, text_en text,
  lexical tsvector,
  thumb_key text,
  content_hash text not null,
  status text not null default 'active',
  deleted_at timestamptz,
  created_at timestamptz not null default now()
);

-- 每代模型一份向量；列维度与 profile 绑定
index_vectors(
  record_id bigint references index_records(id) on delete cascade,
  generation_id bigint not null,
  omni_vec halfvec(768),               -- 主列：EmbeddingGemma 2
  legacy_text_vec halfvec(768),        -- 仅 legacy 代际
  legacy_visual_vec halfvec(1152),     -- 仅 legacy 代际
  primary key (record_id, generation_id)
);
```

索引：

- `HNSW (omni_vec halfvec_cosine_ops) WHERE generation_id = $active AND omni_vec IS NOT NULL`；
- legacy 代际各自 `HNSW` 部分索引；
- `GIN (lexical)`、`GIN (attributes)`、`btree (tenant_id, content_type, t_start)`、`btree (tenant_id, video_id, t_start)`、`btree (tenant_id, task_id)`；
- 部分索引谓词里的 `$active` 在 DDL 时固化为常量；切换代际时建新索引、切 active、再删旧索引。

容量估算（halfvec；HNSW 约 4–6× 向量体积）：

| 规模 | omni 向量 | 元数据 | HNSW/索引 | 合计（约） |
|---|---|---|---|---|
| 10 万条 | 0.15 GB | 0.06 GB | 0.6–0.9 GB | ~0.9 GB |
| 100 万条 | 1.5 GB | 0.6 GB | 4–6 GB | ~6–8 GB |
| 1000 万条 | 15 GB | 6 GB | 40–60 GB | ~60–80 GB |

事件/报告块（10 万条）约 0.2–0.3 GB；误报记忆 < 1 万条，忽略。实际以 `pg_total_relation_size` 与基准测试校准。

---

## 9. 契约

详见 [contracts/search-api.md](contracts/search-api.md) 与 [contracts/search-response.schema.json](contracts/search-response.schema.json)。

端点（语义由 004 定义，HTTP 落地归 003）：

| 方法 | 路径 | 作用 |
|---|---|---|
| POST | `/api/v1/search` | 文本/图片/视频（可选音频）检索；JSON 或先上传资产再引用 |
| POST | `/api/v1/search/assets` | 上传查询图片/视频/音频，返回 `asset_id`（租户隔离、TTL） |
| GET | `/api/v1/search/capabilities` | 返回能力矩阵、profile、模态、语言、空间状态 |
| GET | `/api/v1/index/status?task_id=` | 索引进度/遗漏/失败原因（SC-002 验收） |
| POST | `/api/v1/index/reindex` | 管理员触发代际重建（幂等、审计） |
| POST | `/api/v1/memory/false-alarms` | 写入误报记忆 |
| DELETE | `/api/v1/memory/false-alarms/{id}` | 撤销误报记忆 |

关键语义：
- `tenant_id` 只来自认证上下文；正文中出现即 400。
- 未命中返回 200 + `hits=[]` + `no_hit_reason` + `suggestions`；能力不可用返回 503 + `code=retrieval_unavailable` + `spaces[]` 原因。
- 视频无有效帧返回 422；资产不存在/越权返回 404（不泄漏存在性）。
- 分页用不透明 `cursor`；`top_k` 1–100；默认 20。
- 命中必须含 `basis[]`（`omni`/`lexical`/`attribute`/`legacy_text`/`legacy_visual`）与 `space_scores`；`score_kind` ∈ {`omni_cosine_v1`, `rrf_fused_v2`, `lexical_label_v1`}。

---

## 10. 降级与可观测

| 场景 | 行为 |
|---|---|
| sidecar/ONNX 不可用 | 所有 omni 召回 `unavailable`；检索入口 503；不得返回空列表 |
| 选择性加载缺视觉/音频 | `/capabilities` 声明对应模态 `unavailable`；文搜图/视频搜 → 503，文本检索正常 |
| 词法分词器缺失 | `lexical=degraded`；不阻断 omni 召回，但精确编号可能漏 |
| 索引落后 | 返回已有结果 + `freshness.pending_count` / `lag_s`；`degraded=true` |
| 代际重建中 | 旧代继续服务，`freshness.generation=old, rebuilding=true` |
| 查询视频无事件层 | `event=unavailable(reason=query_video_not_analyzed)`；视觉层正常返回 |
| legacy 双模型代际 | `/capabilities` 声明 `multi_space=true, cross_modal_scores_comparable=false` |

指标：`retrieval_index_lag_seconds`、`retrieval_index_pending_total`、`retrieval_embed_errors_total`、`retrieval_query_duration_seconds{modality}`、`retrieval_space_status{space}`、`retrieval_no_hit_total`、`retrieval_zero_result_with_error_total`（必须为 0）。

---

## 11. 安全、租户与合规

- 每条 SQL 强制 `tenant_id`；内容记录再带 `user_id`；配置类只带 `tenant_id`（遵循 AGENTS.md）。
- 查询资产（上传图片/视频/音频）落租户前缀，TTL 24 h；不进入公共索引，除非用户显式「入库」。
- 缩略图走 003 的 HMAC 媒体 token；删除后 token 版本失效。
- 查询日志默认只记 `query_sha256`、语言、模态、空间状态、命中数；原文/原图仅在调试开关下记录且 24 h 清理。
- 公网素材可能含人脸/车牌：仅内网评测；对外演示需脱敏或使用授权素材；`sensitive=true` 的源默认不进演示库。
- 误报记忆默认**租户内**共享；跨租户全局记忆是平台管理员操作，需审计与显式开关（FR-018 建议）。
- 权重与 sidecar token 不进日志。

---

## 12. 测试与评测

### 12.1 单元/契约/集成

- `tests/unit/retrieval/`：RRF、事件聚合、MMR、分档、游标、分词、MRL、租户过滤、删除过滤；
- `tests/contract/test_search_schema.py`：响应 JSON Schema；错误形状；
- `tests/integration/test_retrieval_flow.py`：入库 → outbox → stub embed → 查询 → 命中回溯；零真实 token；
- 真实模型测试：`--allow-model` + `PANOPTES_EMBED_BACKEND=http`，不进默认 CI。

### 12.2 `retrieval_v1` 基准

- 语料：6 领域、≥120 段独立视频/图片集（见 §13）；
- 查询：≥120 条，覆盖矩阵单元；zh/en 各半；文本/图片/视频三种查询；目标含帧/事件/报告；
- 标注：3 级相关度（2=精确片段，1=同事件/同场景，0=不相关），2 人标注 + 1 人裁决；
- 指标：Recall@10、nDCG@10、MRR、moment hit@3 s、跨语言 Δ、空结果正确率、P95 时延、索引新鲜度；
- 消融：768 vs 256 MRL；图片模式 vs 视频原生；omni-only vs omni+lexical+attribute；270M/440M/740M 加载档位；q4/q4f16/fp16/fp32；
- 初始门禁（006 校准后转正）：文搜事件 R@10 ≥ 0.85；文搜帧 R@10 ≥ 0.80；图搜帧 R@10 ≥ 0.75；视频帧集 R@10 ≥ 0.80；事件模式层 R@10 ≥ 0.70；跨语言 Δ ≤ 0.05；「不可用被误报为未命中」= 0；
- 音频（P5）单独报告，不进 v1 门禁；
- 公共检索基准（MSR-VTT/VATEX/ActivityNet Captions/QVHighlights）只用于模型 sanity check，不作为领域验收。

---

## 13. 语料策略（只登记，不下载、不提交）

详见 [corpus/README.md](corpus/README.md) 与 [corpus/sources.yaml](corpus/sources.yaml)。

硬规则：
1. **视频、图片、音频、缩略图、embedding 一律不进 Git/LFS**；只有清单与校验和进仓库。
2. 公开源只登记 URL/许可/访问方式；需要注册或签署协议的，由人手动获取，脚本不绕过。
3. 本地素材通过 `PANOPTES_CORPUS_ROOT` + `var/corpus/local.yaml`（gitignored）引用；仓库只留 `local.example.yaml`。
4. 每个片段登记 `sha256`、时长、分辨率、fps、领域、场景、机位、昼夜/天气、许可、可再分发标志、PII 标志。
5. 现有 5 段种子视频是历史 LFS 资产，保留；**新增语料不得使用 LFS**。
6. 外部演示只用 `redistribution=allowed` 且 `pii_review=done` 的片段；其余仅内网评测。

领域与配额（v1 目标，非一次性全下载）：

| 领域 | 片段目标 | 主要公开源 | 本地源 | 重点事件 |
|---|---|---|---|---|
| 地铁/车站 | 25 | SFMP、MetroStation、StreetScene | LTA、印尼国铁站台 | 扶梯跌倒、拥挤、站台越界、遗留物、逆行 |
| 公路交通 | 30 | AI City、UA-DETRAC、VisDrone、MOT | 09_视频素材/交通事故 257 段 | 碰撞、抛洒物、逆行、停车、行人闯入 |
| 医疗/养老 | 15 | URFD、MCFD、VFP290K | 合作方（NDA） | 跌倒、离床、游走、冲突 |
| 社区安防 | 25 | MEVA、VIRAT、UCF-Crime、XD-Violence、ShanghaiTech、Avenue | 园区/物业（授权） | 入侵、徘徊、打架、包裹盗窃、烟火 |
| 工地/工业 | 10 | MOCS、D-Fire | 客户现场（授权） | PPE、高处坠落、烟火、越界 |
| 零售/园区 | 10 | StreetScene、UCF-Crime、CAVIAR（如可获取） | 客户现场（授权） | 盗窃、遗留物、人群聚集 |

> 公共数据集的真实医院/社区监控很少；URFD/MCFD 是实验室/护理院模拟，MEVA/VIRAT 是训练场摆拍。报告与演示中必须写明「代理数据」，不得宣称真实医院召回。

---

## 14. 实施阶段

| 阶段 | 交付 | 验收 |
|---|---|---|
| **P0 契约与骨架** | `retrieval/` 包、stub embedder、SQL 迁移、outbox、能力接口 | 单元/契约测试通过；`/capabilities` 如实返回 unavailable |
| **P1 omni 文本空间** | EmbeddingGemma 2 文本模态、事件/报告/字幕入库、omni+lexical 检索 | 文搜事件/报告命中；跨语言可用；R@10 基线 |
| **P2 omni 视觉** | 图片模态、关键帧/图片入库、文搜图、图搜图、图搜视频 | 四类查询冒烟；图像命中可回溯 |
| **P3 视频查询** | 帧集 + 原生视频向量、事件签名层、截断/无帧错误 | 视频搜视频两层结果；未分析视频显式降级 |
| **P4 记忆与去重** | 误报记忆写/撤、降权、语义聚类去重 | SC-004/SC-005 种子集通过 |
| **P5 音频 + 路由 + 任务内** | 音频块（可选）、首帧+描述路由、`task_id` 过滤、索引状态 | 音频能力声明；SC-006；005 契约对齐 |
| **P6 语料与评测** | `retrieval_v1`、120 段语料登记、回归表 | 矩阵覆盖；宪法 VI 门禁 |

依赖：P0 → P1/P2 可并行；P3 依赖 P2；P4 依赖 P1/P2；P5 依赖 P1/P2/P3；P6 贯穿，最终门禁。

---

## 15. 风险与对策

| 风险 | 影响 | 对策 |
|---|---|---|
| 视频原生检索偏弱（MMEB Video 50.67） | 视频搜视频效果差 | 默认帧集模式；原生模式只做整段；`retrieval_v1` 分层门禁 |
| 音频偏弱（MAEB 49.39） | 音频检索不可用 | v1 不做门禁；P5 试验；能力声明 |
| 中文监控域未验证 | 文搜图/视频差 | 分语言基准；必要时评估 Qwen3-Embedding 仅文本空间 + 其他视觉模型 |
| q4 量化掉点未知 | CPU 部署不可用 | 四档量化对比；掉点 >2 点不采用 |
| 视频 32 帧/次上限 | 长视频查询丢信息 | 分段池化 + 降 token 预算（70/帧，约 114 帧）；消融后定策略 |
| 过滤后 HNSW 召回塌陷 | 过滤条件多时结果为空 | `iterative_scan` + `max_scan_tuples`；必要时先过滤再精确扫描 |
| 索引落后/失败被当成未命中 | 违反诚实降级 | `freshness` + `pending_count` + 503/降级状态 |
| 多租户下向量越权 | 严重安全事故 | 强制 tenant 过滤 + 契约测试 + 越权 404；分区阈值预案 |
| 语料许可不清 | 法务风险 | `license_status`/`redistribution` 字段；unknown 仅内网；外演白名单 |
| legacy 代际长期存在 | 组件数量与两套分数语义 | omni 稳定一个里程碑后标记 retired；能力接口强制声明 |

---

## 16. 必须的 spec 修订（实施前）

> **2026-10-22：S1–S16 已全部应用到 [spec.md](spec.md)**（FR-001/002/007/010/012/013/014/018/029/032–037、SC-001/009/012、Assumptions）；本表保留为追溯记录。实现仍须遵守 FR-033/034/035 的代际、outbox 与能力声明约束。
>
> **2026-10-23 实现口径（更新）**：P0/P1 文本检索（词法 + stub 降级）与 P2/P3 视觉检索已落地；任意视频入库、视频级 `groups`、片段级 `clip`、RRF 融合与 `clip_cosine_v1` 已接入。
> **EmbeddingGemma 2 已接入为默认编码器**（`PANOPTES_RETRIEVAL_EMBEDDER=embeddinggemma2`）：sentence-transformers + PyTorch，文本走 `encode_query`/`encode_document` 非对称 prompt，图像/视频帧走 `{"image": ...}` 多模态输入，profile 为 `omni_v1`（768 维，f32/bf16，Apache-2.0）。SigLIP 2 base 224 int8 ONNX 保留为 **legacy 代际**，用于回滚与 CPU-only 兜底。
> **仍未接入**：原生视频整段向量、音频塔；两者能力接口必须声明 `unavailable`。pgvector/halfvec 仍未启用，向量暂存 `index_vectors.vector_json`。换编码器后必须重跑 `scripts/reindex_library.py`——检索只读 active profile 的向量，换型期间"搜不到"是预期行为。

> **权重与缓存存放（2026-10-23）**：内置盘空间紧张，HF 缓存已迁到外置盘 HIKSEMI（`~/.cache/huggingface` 为符号链接）；EmbeddingGemma 2 权重落在仓库内 `var/models/embeddinggemma-2/`（整体 gitignore，1.49 GB，sha256 与 HF LFS oid 一致）。生产可改用外置盘路径，只要求 `PANOPTES_RETRIEVAL_MODEL_DIR` 可读。
> 目录缺失、盘未挂载、加载失败都必须映射为 `EmbedderUnavailable`，由 `/capabilities` 如实降级——不允许回退 stub 后仍宣称语义检索。

| # | 位置 | 现状 | 建议 |
|---|---|---|---|
| S1 | FR-001 | 「同一相似度空间」 | **保留**，但加限定：仅当 active 代际为 omni profile；lexical/attribute 是过滤通道；legacy 代际必须在能力接口声明 `cross_modal_scores_comparable=false` |
| S2 | FR-001/FR-002 | 目标只有帧/事件/片段/报告/摘要 | 增加 `image`、`video`、`track`、（可选）`audio_chunk` |
| S3 | US1/US3/FR-007/FR-010 | 文本搜图、图搜图、视频搜图未成条 | 增加「文本搜图/图搜图/视频搜图」验收场景；能力矩阵入 spec |
| S4 | FR-002 | 缺 `camera_id`/`site_id`/`geo`/`doc_group_id`/`language`/`generation` | 补齐字段；地图视图与去重依赖它们 |
| S5 | FR-012/FR-013 | 要求未入库查询视频也有事件描述 | 明确：未分析时事件模式层不可用并声明；原生视频向量只做整段相似度 |
| S6 | FR-014 | `[NEEDS CLARIFICATION]` | 采纳：5 分钟 / 900 帧 / 采样 ≤300 帧；并声明模型单次 ≤32 帧（默认）的分批策略；无帧 422 |
| S7 | FR-018 | `[NEEDS CLARIFICATION]` 记忆作用域 | 默认租户内；全局记忆为管理员显式操作 + 审计 |
| S8 | FR-029 | `[NEEDS CLARIFICATION]` 弱命中 | 采纳强/弱/低于阈值三档；阈值由 `retrieval_v1` 校准 |
| S9 | 新增 FR | 「任务内检索」在 002/005 有、004 无 | 增加 `filters.task_id` 与任务内检索验收 |
| S10 | 新增 FR | 无 profile/选择性加载/代际/重建要求 | 增加 profile 指纹、加载档位、代际切换、重建与回滚 |
| S11 | 新增 FR | 无索引新鲜度/outbox/失败重试 | 增加 ≤60 s、计数核对、失败暴露 |
| S12 | 新增 FR | 无分页/分数口径/能力声明 | 增加 cursor、`score_kind`、`/capabilities` |
| S13 | Assumptions | 「不新增模型选型」 | 改为「默认 EmbeddingGemma 2（Apache-2.0）；替换模型或新增模态需 spec 修订 + Complexity Tracking」 |
| S14 | SC-001/SC-009 | 只有 5 段种子、无检索查询集 | 增加 `retrieval_v1`（≥120 查询）+ 矩阵覆盖门禁 |
| S15 | 新增 FR | 音频能力未声明 | 明确 P5 可选、不进 v1 门禁、能力接口如实声明 |
| S16 | 新增 FR | MRL/精度未规定 | 768 主用；512/256 仅粗召回；128 不用于多模态；截断后归一化；禁 fp16 |

---

## 17. Out of Scope（本计划）

- 003 的网关/鉴权/限流实现；本计划只定义检索语义与契约。
- 005 的检索首屏/结果卡/地图/时间轴实现。
- 006 的评测 harness 本体；本计划只定义 `retrieval_v1` 口径与门禁。
- 001/002 的管线与 agent 装配；Skopos 只消费检索工具。
- 人脸识别、车牌身份识别、跨摄像头 ReID 训练。
- 新增专用视频模型（动作识别/VAD）；EmbeddingGemma 2 是通用表示模型，不属于此类。
- 语料下载器/爬虫；本计划只做登记与人工获取流程。

---

## 18. 交付物索引

| 文件 | 内容 |
|---|---|
| [research.md](research.md) | 模型、向量库、融合、分词、许可、语料的决策与依据（v2） |
| [data-model.md](data-model.md) | 实体、DDL、状态机、不变量 |
| [quickstart.md](quickstart.md) | 当前可跑的校验与目标开发流程 |
| [contracts/search-api.md](contracts/search-api.md) | 检索/索引/记忆 API 语义 |
| [contracts/search-response.schema.json](contracts/search-response.schema.json) | 响应 JSON Schema |
| [contracts/embedding-service.md](contracts/embedding-service.md) | sidecar 内部契约 |
| [corpus/README.md](corpus/README.md) | 语料策略、获取流程、合规 |
| [corpus/sources.yaml](corpus/sources.yaml) | 公开/本地源登记（无媒体） |
| [corpus/local.example.yaml](corpus/local.example.yaml) | 本机路径映射模板 |
