# Quickstart: 004 检索子系统

**Status**: P0/P1 文本检索 + P2/P3 视觉检索已实现（2026-10-23）。文本走词法（stub 时 `lexical_v1`）；视觉默认走 **EmbeddingGemma 2**（`omni_v1`，`clip_cosine_v1` / `rrf_fused_v2`），支持文本、图片、视频三种查询与任意视频入库；SigLIP 2 base 224 int8 ONNX 保留为 legacy 代际。原生视频整段向量、音频塔、误报记忆、语义去重、场景包路由仍未实现；未加载视觉权重时图片/视频查询返回 `unsupported_modality`，不得用 stub 冒充视觉相似度。

当前默认编码器：`google/embeddinggemma-2`（740M，768 维，Apache-2.0，文本/图片/视频帧共享空间，音频塔未加载）。legacy：`onnx-community/siglip2-base-patch16-224-ONNX`（int8，768 维）。能力接口必须按 active profile 如实声明。

---

## 0. 当前可用（2026-10-23）

### 0.1 安装视觉编码器（只落本地 `var/`，不提交）

```bash
# EmbeddingGemma 2：PyTorch + sentence-transformers（可选依赖组 embeddinggemma）
uv pip install --python .venv/bin/python -e '.[embeddinggemma]'
# 权重放 var/models/embeddinggemma-2/（整体 gitignore）；也可以放外置盘
# 启动时注入（不要写进 .env 或提交）：
PANOPTES_RETRIEVAL_EMBEDDER=embeddinggemma2 \
PANOPTES_RETRIEVAL_MODEL_DIR=var/models/embeddinggemma-2 \
PANOPTES_RETRIEVAL_MODEL_DEVICE=auto \
python -m panoptes.platform serve

# 换编码器后必须重建索引（旧代际向量不会被新 profile 命中）：
PANOPTES_RETRIEVAL_EMBEDDER=embeddinggemma2 \
PANOPTES_RETRIEVAL_MODEL_DIR=var/models/embeddinggemma-2 \
.venv/bin/python scripts/reindex_library.py

# legacy：SigLIP 2 ONNX（CPU 兜底 / 回滚）
uv pip install --python .venv/bin/python -e '.[retrieval]'
bash scripts/fetch_retrieval_model.sh
PANOPTES_RETRIEVAL_EMBEDDER=siglip2 \
PANOPTES_RETRIEVAL_MODEL_DIR=var/models/siglip2-base-patch16-224 \
python -m panoptes.platform serve
```

未设置 `PANOPTES_RETRIEVAL_MODEL_DIR` 时 `retrieval_embedder=auto` 会如实降级到 stub（`omni=degraded`），文本仍可搜，图片/视频入口显示不可用。`auto` 不做模型推断：换型必须显式指定 backend。

### 0.2 调用

```bash
# 登录后带 Cookie；写操作还要 X-Panoptes-Client: web
curl -s http://127.0.0.1:18898/api/search/capabilities \
  -H 'Cookie: panoptes_session=...' | python3 -m json.tool

# 文本 → 视频/报告（有视觉编码器时词法+视觉 RRF）
curl -s http://127.0.0.1:18898/api/search \
  -H 'Cookie: panoptes_session=...' -H 'X-Panoptes-Client: web' \
  -H 'Content-Type: application/json' \
  -d '{"modality":"text","text":"穿红色毛衣和牛仔裤的人","top_k":20}' | python3 -m json.tool

# 图片 → 视频（base64 或 data URL；只在本请求内编码）
curl -s http://127.0.0.1:18898/api/search \
  -H 'Cookie: panoptes_session=...' -H 'X-Panoptes-Client: web' \
  -H 'Content-Type: application/json' \
  -d "{\"modality\":\"image\",\"image_base64\":\"$(base64 -i query.jpg | tr -d '\n')\",\"top_k\":10}" | python3 -m json.tool

# 视频 → 视频（asset_id 是 /api/videos 返回的 id）
curl -s http://127.0.0.1:18898/api/search \
  -H 'Cookie: panoptes_session=...' -H 'X-Panoptes-Client: web' \
  -H 'Content-Type: application/json' \
  -d '{"modality":"video","asset_id":"v_...","top_k":10}' | python3 -m json.tool

# 任意视频入库（不要求事故分析）：先 POST /api/videos，再入队索引
curl -s -X POST http://127.0.0.1:18898/api/videos/v_.../index \
  -H 'Cookie: panoptes_session=...' -H 'X-Panoptes-Client: web' | python3 -m json.tool
curl -s http://127.0.0.1:18898/api/videos/v_.../index \
  -H 'Cookie: panoptes_session=...' | python3 -m json.tool
```

当前实现边界：
- 索引内容：事件的名称/实体/理由/模型原话/处置指引 + 报告 Markdown 段落（中/英）+ 任务证据帧 + 任意入库视频的 1 fps 抽样帧。
- 检索：`lexical_v1`（词法）、`clip_cosine_v1`（跨模态余弦，EG2 或 legacy SigLIP）、`rrf_fused_v2`（词法+视觉融合）；`score_scope=within_query`。
- 结果：`groups` 是视频级导航（最佳片段/命中数），`hits` 是片段级 `clip`（时刻区间/缩略图/分数）。
- 索引触发：任务成功 → outbox；`POST /api/videos/{id}/index` → 视频 outbox；检索前有界回填历史任务（换模型后会补当前 profile 的向量）。
- 换编码器必须跑 `scripts/reindex_library.py`；质量对照用 `scripts/eval_retrieval.py`。
- 未实现：原生视频整段向量、音频塔、误报记忆、语义去重、场景包路由、pgvector（向量仍存 JSON）、查询图片 24h 资产库。

---

## 1. 现在能做的校验（无代码依赖）

```bash
cd "$(git rev-parse --show-toplevel)"

# 1) 语料清单与 schema
python3 - <<'PY'
import json, yaml
from jsonschema import Draft202012Validator
schema = json.load(open("specs/004-retrieval/corpus/corpus-manifest.schema.json"))
Draft202012Validator.check_schema(schema)
data = yaml.safe_load(open("specs/004-retrieval/corpus/sources.yaml"))
Draft202012Validator(schema).validate(data)
print("corpus sources OK:", len(data["sources"]), "public /", len(data["local_sources"]), "local")
PY

# 2) 检索响应 schema
python3 - <<'PY'
import json
from jsonschema import Draft202012Validator
Draft202012Validator.check_schema(json.load(open("specs/004-retrieval/contracts/search-response.schema.json")))
print("search response schema OK")
PY

# 3) 确认没有把媒体加进仓库
git status --short | grep -Ei '\.(mp4|avi|mov|mkv|jpg|jpeg|png|webp)$' || echo "no media staged"
git ls-files | grep -Ei '\.(mp4|avi|mov|mkv)$' || echo "no tracked video"
```

预期：schema 通过；`git status` 中只有文档/YAML/JSON；**不应出现任何新媒体文件**。

---

## 2. 设计阅读顺序

1. [spec.md](spec.md) —— 用户故事、FR、验收标准。
2. [plan.md](plan.md) —— 架构、能力矩阵、多维空间、embedding profile、阶段。
3. [research.md](research.md) —— 为什么是双模型 + 多空间、pgvector 参数、语料许可。
4. [data-model.md](data-model.md) —— 表、状态机、不变量。
5. [contracts/search-api.md](contracts/search-api.md) —— API 语义与错误。
6. [corpus/README.md](corpus/README.md) —— 语料只登记、不下载的规则。

---

## 3. 实现后的本地开发流程（目标态）

> 下列命令/环境变量是设计约定；实现时以实际 CLI/迁移编号为准。

### 3.1 依赖

```bash
# 基础依赖
uv sync

# 可选：本地 CPU embedding（onnxruntime）
uv sync --extra retrieval

# 可选：sidecar（GPU/Transformers）
docker compose -f deploy/compose.yaml --profile retrieval up -d embed
```

### 3.2 数据库

```bash
# PostgreSQL 16 + pgvector >= 0.8.2
psql "$PANOPTES_DB_URL" -c "CREATE EXTENSION IF NOT EXISTS vector;"
psql "$PANOPTES_DB_URL" -c "CREATE EXTENSION IF NOT EXISTS pg_trgm;"

# 迁移（编号以实现为准）
python -m panoptes.platform migrate
```

### 3.3 配置

| 变量 | 默认 | 说明 |
|---|---|---|
| `PANOPTES_RETRIEVAL_ENABLED` | `0` | 总开关；关闭时能力接口返回 unavailable |
| `PANOPTES_EMBED_BACKEND` | `http` | `http` / `onnx` / `stub`（stub 仅测试） |
| `PANOPTES_EMBED_URL` | `http://embed:8080` | sidecar 地址，仅内网 |
| `PANOPTES_EMBED_TOKEN` | — | sidecar Bearer token，环境注入 |
| `PANOPTES_OMNI_PROFILE` | `omni_v1` | 主 embedding profile（`omni_v1` 740M / `omni_vi_v1` 440M / `omni_text_v1` 270M） |
| `PANOPTES_EMBED_MODALITIES` | `text,image,video,audio` | 实际加载的模态；必须与能力矩阵一致 |
| `PANOPTES_EMBED_QUANTIZATION` | `none` | `none` / `fp16`（ONNX）/ `quantized` / `q4` / `q4f16`；q4 需基准验证 |
| `PANOPTES_CORPUS_ROOT` | `var/corpus` | 语料根；媒体不入 Git |
| `PANOPTES_RETRIEVAL_TOP_K_MAX` | `100` | 单查询上限 |
| `PANOPTES_RETRIEVAL_INDEX_WORKERS` | `1` | 索引 worker 并发 |
| `PANOPTES_RETRIEVAL_EF_SEARCH` | `100` | HNSW `ef_search` |
| `PANOPTES_RETRIEVAL_MAX_SCAN_TUPLES` | `5000` | 过滤召回的扫描上限 |

### 3.4 冒烟（stub 模式，零真实模型）

```bash
# 1) 初始化能力
curl -s localhost:8080/api/v1/search/capabilities | jq

# 2) 入库一段本地视频（走 003 的上传/任务；索引异步）
panoptes retrieval ingest --video eval/videos/motorcycle_into_van.mp4 --tenant dev

# 3) 等索引完成（<=60s）
curl -s "localhost:8080/api/v1/index/status?video_id=..." | jq

# 4) 文本检索
curl -s -X POST localhost:8080/api/v1/search \
  -H 'Content-Type: application/json' \
  -d '{"modality":"text","text":"摩托车与面包车碰撞","lang":"zh","targets":["event","frame"],"top_k":10}' | jq

# 5) 以图检索（先上传）
curl -s -X POST localhost:8080/api/v1/search/assets \
  -F kind=image -F file=@/path/to/query.jpg | jq
curl -s -X POST localhost:8080/api/v1/search \
  -H 'Content-Type: application/json' \
  -d '{"modality":"image","asset_id":"asset_...","targets":["frame"],"top_k":10}' | jq

# 6) 以视频检索
curl -s -X POST localhost:8080/api/v1/search/assets \
  -F kind=video -F file=@/path/to/query.mp4 | jq
curl -s -X POST localhost:8080/api/v1/search \
  -H 'Content-Type: application/json' \
  -d '{"modality":"video","asset_id":"asset_...","targets":["clip","event"],"top_k":10}' | jq
```

### 3.5 真实模型

```bash
export PANOPTES_EMBED_BACKEND=http
export PANOPTES_EMBED_URL=http://127.0.0.1:8080
export PANOPTES_EMBED_TOKEN=...   # 环境注入，不写文件
export PANOPTES_OMNI_PROFILE=omni_v1
docker compose -f deploy/compose.yaml --profile retrieval up -d embed
curl -s localhost:8080/health/ready | jq
```

- 权重是 Apache-2.0，允许随镜像/离线包分发，但仍不进 Git；首次启动由 sidecar 拉取或从 `var/models/embedding/` 挂载。
- `sentence-transformers >= 6.1.0`（旧版会忽略多模态输入顺序）；精度用 bf16/f32，**禁 fp16**。
- 纯文本档（`omni_text_v1`）只加载文本编码器；`/health/ready` 与 `/capabilities` 必须只声明 text，图片/视频/音频查询返回 400 `unsupported_modality`。
- `/health/ready` 只有已加载模态都 warmup 成功才 200；否则检索能力应为 unavailable，而不是返回空结果。

---

## 4. 评测（目标态）

```bash
# 语料登记 + 校验（不下载）
python -m panoptes.retrieval.corpus validate specs/004-retrieval/corpus/sources.yaml

# 生成 retrieval_v1 运行（需要本机媒体；缺失则 skip）
python -m panoptes.retrieval.bench run \
  --benchmark eval/retrieval/retrieval_v1.yaml \
  --generation 7 \
  --out eval/runs/retrieval/2026-10-22_omni_v1.json

# 对比表（宪法 VI）
python -m panoptes.retrieval.bench compare \
  eval/runs/retrieval/baseline.json eval/runs/retrieval/candidate.json
```

门禁：R@10、nDCG@10、跨语言 Δ、no-hit 正确率、P95 时延；任一模型/profile/prompt/权重变更必须附对比表。

---

## 4.5 本地演示语料（可选，不入库）

为了验证「以文/图/视频搜任意场景」，`scripts/` 提供一套只写 `var/` 的语料工具：

```bash
# 1) 从 Wikimedia Commons 抓取多场景视频与查询图（限速、断点续跑、记录许可）
.venv/bin/python scripts/fetch_commons_corpus.py --videos 150 --images 24

# 2) 上传并建立视觉索引（需平台已启动；凭证走运行时环境变量）
PANOPTES_ADMIN_PASSWORD=... .venv/bin/python scripts/ingest_demo_corpus.py

# 3) 给演示视频补中英场景标签（如「火车站 01 · train station」），让中文词法也能命中
.venv/bin/python scripts/label_demo_videos.py
```

当前本地库：254 个 14 秒片段、44 张查询图，覆盖 80+ 个场景 slug（医院、教室、考场、工厂、影院、东京/纽约/巴黎街景、车站、机场、工地、餐厅、公园、图书馆等）。原始文件、`manifest.jsonl` 与 `SOURCES-bulk.md` 都只在 `var/demo_corpus/`，不提交；再分发前按 `SOURCES-bulk.md` 核对署名与许可。视频级检索把库视频按 1 fps 抽帧、320px 编码为当前 profile 的向量（默认 EmbeddingGemma 2；legacy 为 SigLIP 2）；标签词法命中（`score_kind=lexical_label_v1`）与视觉余弦经 RRF 融合。

---

## 5. 常见问题

| 现象 | 先查 | 处理 |
|---|---|---|
| 查询返回 503 | `/search/capabilities` 的空间状态 | 模型未加载/索引不可用；不要当「未命中」 |
| 图片/视频查询返回 400 `unsupported_modality` | `/capabilities.profiles.omni.modalities` | 当前是纯文本档；换 `omni_vi_v1`/`omni_v1` 或改用文本查询 |
| 查询返回 200 空 | `no_hit_reason`、`freshness.pending_count` | `filters_excluded_all` → 去 chips；`pending>0` → 等索引；`all_below_threshold` → 放宽 |
| 过滤后结果很少 | `hnsw.iterative_scan` / `max_scan_tuples` | 启用迭代扫描；必要时先过滤再精确扫描 |
| 换模型/加载档位后结果全变 | `freshness.generation`、profile 指纹 | 新代际应完全重建；不要新旧混用 |
| 中文文搜图差 | `retrieval_v1` 分语言、`basis` | 先看分语言门禁；必要时降 token 预算/提高软 token 上限或评估其他视觉模型（新代际） |
| 视频查询没有事件层 | `layers.event.reason` | 查询视频未分析；先分析或显式降级，不得伪造 |
| 视频查询很慢 | `query_truncation.frame_batch_size` | 降低每帧 soft token（70–140）以减少批数；或缩短查询视频 |
| 媒体出现在 `git status` | 路径是否在 `var/` 外 | 立即移回 `PANOPTES_CORPUS_ROOT`；不要 commit |

---

## 6. 禁止事项

- 不要把视频/图片/缩略图放进 `eval/videos/`、`specs/`、`web/` 或任何 Git 路径；新增语料只用外部存储 + manifest。
- 不要用 `git add -A`；不要提交 `.env`、权重、sidecar token。
- 不要把「索引不可用」写成「未命中」，也不要用空结果冒充成功。
- 不要把检索相似度用于事件时刻/接触判定（宪法 I）。
- 不要在 CI 里自动下载数据集。
