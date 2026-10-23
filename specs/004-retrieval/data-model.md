# Data Model: 跨模态检索子系统

**Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) | **Research**: [research.md](research.md)

> v2（2026-10-22）：主编码器改为 `google/embeddinggemma-2`（文本/图片/视频/音频同一 768 维空间）；
> 主向量列 `omni_vec halfvec(768)`；`legacy_text`/`legacy_visual` 仅用于兜底代际。
>
> **实现现状（2026-10-23）**：P0/P1 文本（词法 + stub 降级）与 P2/P3 视觉已落地。
> 视觉默认编码器为 **EmbeddingGemma 2**（PyTorch/sentence-transformers，`omni_v1`，768 维）；
> SigLIP 2 base 224 int8 ONNX 保留为 legacy 代际，可在 `PANOPTES_RETRIEVAL_EMBEDDER=siglip2` 下回滚。
> V4 迁移用 `index_vectors.vector_json`（JSON 文本）存向量，未启用 pgvector；记录表与 API 形状不变。
> 视觉查询的 `score_kind=clip_cosine_v1`、词法+视觉融合的 `score_kind=rrf_fused_v2`；
> 未加载视觉编码器时仍是 `lexical_v1`，不得用 stub 向量冒充视觉相似度。
> `clip` 是**查询时聚合结果**，不单独写表；`groups` 是视频级导航，不是证据记录。
> 原生视频层与音频层未接入，能力接口必须声明 `unavailable`。

所有业务模型用 pydantic 实现；SQL 只出现在 `src/panoptes/retrieval/repo.py`。本文件定义逻辑实体、DDL 基线、状态机与不变量。字段命名统一 `snake_case`；用户可见双语文案不落在向量列，而落在 `text_zh`/`text_en` 与场景包/i18n 表。

---

## 1. 实体关系

```
embedding_profiles 1──n index_generations 1──n index_vectors n──1 index_records
                                                         │
                                                         ├── video/task/event/report refs
                                                         └── doc_group_id（去重/双语聚合）

index_outbox ──(消费)──> index_records / index_vectors
false_alarm_memory ──(降权)──> search hits
corpus_sources 1──n corpus_clips 1──n corpus_assets
search_audit / retrieval_runs / retrieval_metrics（评测与审计）
```

---

## 2. 枚举

### 2.1 ContentType

`frame | clip | event | report_chunk | summary | track | image | video | audio_chunk`

- `frame`：视频关键帧（omni 向量走图片模式）；`t_start = t_end`。
- `clip`：连续命中帧聚合，gap ≤ 3 s；向量由帧向量聚合。
- `event`：分析产物；必须带 `event_id` 与 `evidence_refs`；omni 向量来自事件签名文本（zh/en 各一条）。
- `report_chunk`：报告分块；必须带 `report_id` 与 `section`。
- `summary`：VLM 摘要；必须带来源引用。
- `track`：轨迹；v1 不建向量，只做结构化检索。
- `image`：独立图片资产（上传/截图库）。
- `video`：整段视频；可选原生视频向量（1 fps、≤32 帧/次），只做整段相似度。
- `audio_chunk`：音频块（P5 可选）；16 kHz 单声道，25 token/s，默认单条 ≤280 token。

### 2.2 SourceType

`ingest | analysis | upload | memory | corpus`

- `ingest`：视频入库产生；可回溯 `video_id`。
- `analysis`：分析任务产物；可回溯 `task_id`/`event_id`/`report_id`。
- `upload`：查询资产或独立图片库；默认不进公共索引。
- `memory`：误报记忆样本；只用于降权，不返回命中。
- `corpus`：评测语料导入；带 `corpus_clip_id`。

### 2.3 SemanticSpace

`omni | lexical | attribute | memory | legacy_text | legacy_visual`

- `omni`：跨模态语义空间。当前实现为 SigLIP 2 base 224（int8，768d），承载文本/图片/视频帧；EmbeddingGemma 2（含音频）是目标空间，未接入前不得在接口中写成 `omni_v1`。
- `clip_cosine_v1` / `rrf_fused_v2` / `lexical_label_v1`：响应中的视觉分、融合分与库标签精确命中口径；`clip` 不落 `index_records`，由同视频相邻帧在查询时聚合。
- `lexical`/`attribute`：精确 token 与 chips 硬过滤，不是「另一个语义空间」。
- `memory`：误报记忆，只做惩罚，不返回命中。
- `legacy_text`/`legacy_visual`：仅兜底代际；两空间不可直接比较，能力接口必须声明 `cross_modal_scores_comparable=false`。
- 响应中的 `basis` 只允许 `omni`/`lexical`/`attribute`（legacy 代际下允许 `legacy_text`/`legacy_visual`）。

### 2.4 IndexStatus / RecordStatus

| 实体 | 状态 |
|---|---|
| `index_generations.status` | `building | validating | active | retired | failed` |
| `index_records.status` | `active | tombstoned | reembed_pending | stale` |
| `index_outbox.status` | `pending | running | done | failed` |
| `false_alarm_memory.status` | `active | revoked` |
| `corpus_sources.access` | `open | registration | agreement | request | internal` |
| `corpus_sources.license_status` | `verified | unclear | prohibited` |
| `corpus_sources.redistribution` | `allowed | prohibited | unknown` |

### 2.5 QueryModality / TargetType

`QueryModality = text | image | video | audio`（`audio` 为 P5 可选；能力未开启时 400 `unsupported_modality`）

`TargetType = frame | clip | event | report_chunk | summary | track | image | video | audio_chunk`

`ContentType` 与 `TargetType` 同值域；`image` 目标只匹配 `content_type=image` 或 `frame`（可配置）。

### 2.6 ConfidenceBand

`strong | weak | below_threshold`

分档规则见 plan §6.4；存进响应，不落库（可进审计）。

---

## 3. 核心表

### 3.1 embedding_profiles

```sql
CREATE TABLE embedding_profiles (
  id                    text PRIMARY KEY,              -- omni_v1 / omni_text_v1 / legacy_text_v1 / ...
  family                text NOT NULL,                 -- embeddinggemma2 | embeddinggemma | siglip2 | qwen3
  model_id              text NOT NULL,                 -- google/embeddinggemma-2
  revision              text NOT NULL,                 -- commit hash，部署时固化
  modalities            text[] NOT NULL,               -- {text,image,video,audio} 实际加载的模态
  encoder_config        jsonb NOT NULL DEFAULT '{}',   -- 选择性加载：{"vision_config":null,...}
  dimension             int  NOT NULL,                 -- 768（omni）/ 1152（legacy visual）
  mrl_dims              int[] NOT NULL DEFAULT '{}',   -- {512,256,128}
  max_tokens            int  NOT NULL,                 -- 8192（omni）
  normalize             boolean NOT NULL DEFAULT true,
  distance              text NOT NULL DEFAULT 'cosine',
  dtype                 text NOT NULL,                 -- bf16 | f32（禁 fp16）
  quantization          text NOT NULL DEFAULT 'none',  -- none | fp16 | quantized | q4 | q4f16
  prompt_version        text NOT NULL,
  license               text NOT NULL,
  fingerprint           text NOT NULL,                 -- sha256(model_id+revision+dim+modalities+encoder_config+prompt+dtype+quantization)
  status                text NOT NULL DEFAULT 'active',-- active | retired
  created_at            timestamptz NOT NULL DEFAULT now(),
  UNIQUE (model_id, revision, dimension, prompt_version, dtype, quantization, encoder_config)
);
```

不变量：
- `fingerprint` 唯一；同 fingerprint 不允许两种行为。
- `status=retired` 的 profile 不能被新代际引用。
- `dimension` 必须与 `index_vectors` 列宽一致；omni = 768，legacy_visual = 1152。
- `modalities` 必须与 `encoder_config` 一致（如 `omni_text_v1` 的 modalities 只能是 `{text}`）。
- `dtype` 不允许 `fp16`（EmbeddingGemma 2 官方明确 NaN/静默劣化）。

### 3.2 index_generations

```sql
CREATE TABLE index_generations (
  id                bigserial PRIMARY KEY,
  text_profile_id   text NOT NULL REFERENCES embedding_profiles(id),
  visual_profile_id text NOT NULL REFERENCES embedding_profiles(id),
  schema_version    int  NOT NULL,
  status            text NOT NULL DEFAULT 'building',
  active            boolean NOT NULL DEFAULT false,
  expected_records  bigint,
  indexed_records   bigint NOT NULL DEFAULT 0,
  failed_records    bigint NOT NULL DEFAULT 0,
  started_at        timestamptz NOT NULL DEFAULT now(),
  validated_at      timestamptz,
  activated_at      timestamptz,
  retired_at        timestamptz,
  last_error        text,
  CHECK (NOT active OR status = 'active')
);
CREATE UNIQUE INDEX uq_generation_active ON index_generations (active) WHERE active;
```

不变量：
- 同一时刻最多一个 `active=true`。
- `active` 只能从 `validating` 进入；`validated_at` 非空。
- `building`/`validating` 失败 → `failed`，旧代继续 active。

### 3.3 index_records

```sql
CREATE TABLE index_records (
  id                bigserial PRIMARY KEY,
  tenant_id         text NOT NULL,
  user_id           text,
  content_type      text NOT NULL,
  source_type       text NOT NULL,
  video_id          text,
  task_id           text,
  event_id          text,
  report_id         text,
  corpus_clip_id    text,
  doc_group_id      text NOT NULL,
  lang              text NOT NULL DEFAULT 'und',      -- zh | en | und
  t_start           numeric(12,3),
  t_end             numeric(12,3),
  site_id           text,
  camera_id         text,
  geo               point,
  scenario_pack     text,
  event_type        text,
  severity          text,
  attributes        jsonb NOT NULL DEFAULT '{}'::jsonb,
  text_zh           text,
  text_en           text,
  text_norm         text,                              -- 小写/去标点/编号归一，供 trigram
  lexical           tsvector,
  thumb_key         text,
  evidence_refs     jsonb NOT NULL DEFAULT '[]'::jsonb,-- frames/measurement/model_quotes 引用
  confidence        numeric(6,4),
  content_hash      text NOT NULL,
  status            text NOT NULL DEFAULT 'active',
  deleted_at        timestamptz,
  created_at        timestamptz NOT NULL DEFAULT now(),
  updated_at        timestamptz NOT NULL DEFAULT now(),
  CHECK (t_start IS NULL OR t_end IS NULL OR t_end >= t_start),
  CHECK (content_type IN ('frame','clip','event','report_chunk','summary','track','image','video','audio_chunk')),
  CHECK (source_type IN ('ingest','analysis','upload','memory','corpus')),
  CHECK (status IN ('active','tombstoned','reembed_pending','stale'))
);
```

索引：

```sql
CREATE INDEX idx_records_tenant_time
  ON index_records (tenant_id, content_type, t_start);
CREATE INDEX idx_records_video_time
  ON index_records (tenant_id, video_id, t_start) WHERE deleted_at IS NULL;
CREATE INDEX idx_records_task
  ON index_records (tenant_id, task_id) WHERE task_id IS NOT NULL AND deleted_at IS NULL;
CREATE INDEX idx_records_event
  ON index_records (tenant_id, event_id) WHERE event_id IS NOT NULL AND deleted_at IS NULL;
CREATE INDEX idx_records_group
  ON index_records (tenant_id, doc_group_id) WHERE deleted_at IS NULL;
CREATE INDEX idx_records_attrs ON index_records USING gin (attributes);
CREATE INDEX idx_records_lexical ON index_records USING gin (lexical);
CREATE INDEX idx_records_trgm ON index_records USING gin (text_norm gin_trgm_ops)
  WHERE text_norm IS NOT NULL;
CREATE INDEX idx_records_geo ON index_records USING gist (geo) WHERE geo IS NOT NULL;
```

不变量：
- `tenant_id` 必填；`user_id` 对内容类记录必填（配置类可空）。
- `content_type=event` → `event_id` 必填，且 `evidence_refs` 至少含 `frames`/`measurement`/`model_quotes` 中可用的项；缺失只允许进「已知局限」，不允许作为 confirmed 事件检索展示。
- `content_type=report_chunk` → `report_id` 必填。
- `content_type=image` → `source_type` 为 `ingest|upload|corpus`；`omni` 向量必需（图片模式）。
- `content_type=video` → `omni` 向量可选（原生视频模式，1 fps、≤32 帧/次）；缺失时只做帧集检索。
- `content_type=audio_chunk` → `omni` 向量必需；16 kHz 单声道；未开启音频模态时代际不得包含该类型。
- `lang=zh` 时 `text_zh` 必填；`lang=en` 时 `text_en` 必填；`und` 只用于无文本记录（纯图/轨迹）。
- `doc_group_id` 同一逻辑内容跨语言/跨来源一致；去重按它聚合。
- `content_hash` 与 profile 无关（内容本身），幂等键另加 fingerprint。

### 3.4 index_vectors

```sql
CREATE TABLE index_vectors (
  record_id        bigint NOT NULL REFERENCES index_records(id) ON DELETE CASCADE,
  generation_id    bigint NOT NULL REFERENCES index_generations(id) ON DELETE CASCADE,
  omni_vec         halfvec(768),       -- 主列：EmbeddingGemma 2（文/图/视频/音频同一空间）
  legacy_text_vec  halfvec(768),       -- 仅 legacy 代际（EmbeddingGemma 300m）
  legacy_visual_vec halfvec(1152),     -- 仅 legacy 代际（SigLIP2 so400m）
  PRIMARY KEY (record_id, generation_id),
  CHECK (omni_vec IS NOT NULL OR legacy_text_vec IS NOT NULL OR legacy_visual_vec IS NOT NULL)
);
```

索引（每代一套；示例 generation_id=7）：

```sql
CREATE INDEX CONCURRENTLY idx_vec_omni_g7
  ON index_vectors USING hnsw (omni_vec halfvec_cosine_ops)
  WITH (m = 16, ef_construction = 64)
  WHERE generation_id = 7 AND omni_vec IS NOT NULL;

-- legacy 代际才需要：
CREATE INDEX CONCURRENTLY idx_vec_legacy_text_g9
  ON index_vectors USING hnsw (legacy_text_vec halfvec_cosine_ops)
  WITH (m = 16, ef_construction = 64)
  WHERE generation_id = 9 AND legacy_text_vec IS NOT NULL;

CREATE INDEX CONCURRENTLY idx_vec_legacy_visual_g9
  ON index_vectors USING hnsw (legacy_visual_vec halfvec_cosine_ops)
  WITH (m = 16, ef_construction = 64)
  WHERE generation_id = 9 AND legacy_visual_vec IS NOT NULL;
```

不变量：
- 每条记录最多一行/代；重建写新代，不覆盖旧代。
- omni 代际只写 `omni_vec`；legacy 代际只写 `legacy_*`；同一代际不允许混用两种空间。
- 维度列宽由 `embedding_profiles.dimension` 决定；换维度 → 新表/新代（DDL 迁移），不是 ALTER COLUMN。
- 向量写入前 L2 归一化；MRL 截断后重新归一化；**禁止 fp16 计算**。
- 查询与索引必须同维度；服务端启动时校验，不一致 → `profile_mismatch`。

### 3.5 index_outbox

```sql
CREATE TABLE index_outbox (
  id              bigserial PRIMARY KEY,
  tenant_id       text NOT NULL,
  aggregate_type  text NOT NULL,       -- video | task | report | asset | memory
  aggregate_id    text NOT NULL,
  event           text NOT NULL,       -- upsert | delete | reembed
  payload         jsonb NOT NULL DEFAULT '{}'::jsonb,
  status          text NOT NULL DEFAULT 'pending',
  attempts        int NOT NULL DEFAULT 0,
  next_run_at     timestamptz NOT NULL DEFAULT now(),
  lease_owner     text,
  lease_until     timestamptz,
  last_error      text,
  created_at      timestamptz NOT NULL DEFAULT now(),
  updated_at      timestamptz NOT NULL DEFAULT now(),
  CHECK (status IN ('pending','running','done','failed'))
);
CREATE INDEX idx_outbox_ready ON index_outbox (next_run_at)
  WHERE status = 'pending';
CREATE UNIQUE INDEX uq_outbox_event ON index_outbox (tenant_id, aggregate_type, aggregate_id, event);
```

不变量：
- 同一 `(tenant, aggregate_type, aggregate_id, event)` 只允许一条未完成事件；重复写入用 upsert。
- 领取：`FOR UPDATE SKIP LOCKED`，租约 60 s；`lease_until < now()` 可被重新领取。
- `attempts >= 5` → `failed`，不再自动重试；管理接口可重置。

### 3.6 false_alarm_memory

```sql
CREATE TABLE false_alarm_memory (
  id              bigserial PRIMARY KEY,
  tenant_id       text NOT NULL,
  sample_record_id bigint REFERENCES index_records(id),
  source_video_id text,
  t_start         numeric(12,3),
  t_end           numeric(12,3),
  alarm_type      text NOT NULL,
  omni_vec        halfvec(768),
  scope           text NOT NULL DEFAULT 'tenant',      -- tenant | global
  status          text NOT NULL DEFAULT 'active',
  confirmed_by    text NOT NULL,
  confirmed_at    timestamptz NOT NULL DEFAULT now(),
  revoked_by      text,
  revoked_at      timestamptz,
  note            text,
  CHECK (scope IN ('tenant','global')),
  CHECK (status IN ('active','revoked'))
);
CREATE INDEX idx_memory_tenant_active ON false_alarm_memory (tenant_id)
  WHERE status = 'active';
```

不变量：
- `scope=global` 只允许平台管理员写入；普通用户只能 `tenant`。
- 撤销是软状态；查询立即过滤 `status='active'`。
- 记忆只影响排序/提示，不得改变 `is_event` 或隐藏证据（宪法 I/V）。

### 3.7 search_audit

```sql
CREATE TABLE search_audit (
  id            bigserial PRIMARY KEY,
  query_id      uuid NOT NULL,
  tenant_id     text NOT NULL,
  user_id       text,
  modality      text NOT NULL,
  lang          text NOT NULL,
  query_sha256  text NOT NULL,          -- 原文默认不落库
  targets       text[] NOT NULL,
  filters       jsonb NOT NULL DEFAULT '{}'::jsonb,
  spaces        jsonb NOT NULL DEFAULT '[]'::jsonb, -- 每空间 status/took_ms/candidates
  hit_count     int NOT NULL DEFAULT 0,
  degraded      boolean NOT NULL DEFAULT false,
  took_ms       int NOT NULL,
  created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_audit_tenant_time ON search_audit (tenant_id, created_at DESC);
```

不变量：
- 不记录原图/原视频；`query_sha256` 用于去重/调试关联。
- 审计保留期继承 003；不得比源数据活得更久。

### 3.8 corpus_sources / corpus_clips / corpus_assets

```sql
CREATE TABLE corpus_sources (
  id                text PRIMARY KEY,
  name              text NOT NULL,
  domain            text NOT NULL,        -- metro | station | road | medical | community | construction | retail
  url               text NOT NULL,
  access            text NOT NULL,        -- open | registration | agreement | request | internal
  license           text,
  license_status    text NOT NULL,        -- verified | unclear | prohibited
  redistribution    text NOT NULL,        -- allowed | prohibited | unknown
  commercial_use    text NOT NULL,        -- allowed | prohibited | unknown
  sensitive         boolean NOT NULL DEFAULT false,
  notes             text,
  verified_at       date,
  CHECK (license_status IN ('verified','unclear','prohibited')),
  CHECK (redistribution IN ('allowed','prohibited','unknown')),
  CHECK (commercial_use IN ('allowed','prohibited','unknown'))
);

CREATE TABLE corpus_clips (
  id                text PRIMARY KEY,
  source_id         text NOT NULL REFERENCES corpus_sources(id),
  logical_path      text NOT NULL,        -- 相对 PANOPTES_CORPUS_ROOT；不含绝对路径
  sha256            text NOT NULL,
  duration_s        numeric(10,3),
  width             int,
  height            int,
  fps               numeric(6,2),
  camera_mode       text,                 -- fixed | ptz | dashcam | drone | handheld | fisheye
  scene_type        text,
  day_night         text,                 -- day | night | mixed | unknown
  weather           text,
  annotations       jsonb NOT NULL DEFAULT '{}'::jsonb,
  pii               boolean NOT NULL DEFAULT false,
  demo_allowed      boolean NOT NULL DEFAULT false,
  status            text NOT NULL DEFAULT 'registered', -- registered | present | missing | rejected
  created_at        timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE corpus_assets (
  id                bigserial PRIMARY KEY,
  clip_id           text NOT NULL REFERENCES corpus_clips(id),
  kind              text NOT NULL,        -- video | frame | thumbnail | embedding | annotation
  uri               text NOT NULL,        -- 对象存储键或 var/ 相对路径
  sha256            text,
  bytes             bigint,
  derived           boolean NOT NULL DEFAULT true,
  created_at        timestamptz NOT NULL DEFAULT now()
);
```

不变量：
- `corpus_clips.logical_path` 不允许绝对路径或 `..`；实际路径由 `PANOPTES_CORPUS_ROOT` 拼接。
- `present` 必须通过 sha256 校验；缺失时测试 skip，不得用空文件/占位视频。
- `demo_allowed` 只在 `license_status=verified AND redistribution=allowed AND pii=false` 时为 true。
- 媒体/缩略图/embedding 的 `uri` 不得指向 Git 仓库内路径。

### 3.9 retrieval_runs / retrieval_metrics

```sql
CREATE TABLE retrieval_runs (
  id                uuid PRIMARY KEY,
  benchmark_id      text NOT NULL,        -- retrieval_v1
  corpus_version    text NOT NULL,
  generation_id     bigint NOT NULL,
  config_fingerprint text NOT NULL,       -- profiles + fusion weights + thresholds
  status            text NOT NULL,        -- running | done | failed
  started_at        timestamptz NOT NULL DEFAULT now(),
  finished_at       timestamptz,
  summary           jsonb NOT NULL DEFAULT '{}'::jsonb,
  notes             text
);

CREATE TABLE retrieval_metrics (
  run_id            uuid NOT NULL REFERENCES retrieval_runs(id) ON DELETE CASCADE,
  stratum           text NOT NULL,        -- domain|modality|language|target
  stratum_value     text NOT NULL,
  metric            text NOT NULL,        -- recall@10|ndcg@10|mrr|moment_hit@3s|...
  value             numeric(10,6) NOT NULL,
  n                 int NOT NULL,
  PRIMARY KEY (run_id, stratum, stratum_value, metric)
);
```

不变量：
- 每次运行必须记录 `config_fingerprint` 与 `generation_id`；否则结果不可复现。
- 指标变更/阈值变更也进 fingerprint。

---

## 4. 状态机

### 4.1 IndexGeneration

```text
building ──校验通过──> validating ──抽样一致──> active ──新代激活──> retired
   │                      │
   └────失败──────────────┴────失败────> failed（旧代仍 active）
```

- 只有 `validating` 能转 `active`；`active` 唯一。
- `retired` 保留 7 天只读，之后删行/索引。
- 失败不得半切换；查询永远读 active。

### 4.2 IndexRecord

```text
active ──视频删除/撤下──> tombstoned ──物理清理──> (删除)
active ──模型换代──> reembed_pending ──新代写入──> active(新代)
active ──索引失败/过期──> stale ──重试/重建──> active
```

- `tombstoned` 立即从查询消失；物理删除异步。
- `reembed_pending`/`stale` 仍在旧代可检索，但 `freshness.degraded=true`。

### 4.3 IndexOutbox

```text
pending ──领取──> running ──成功──> done
   ▲                 │
   └──退避重试◀──────┘（attempts<5）
                     └──attempts>=5──> failed
```

### 4.4 FalseAlarmMemory

```text
active ──撤销──> revoked
revoked ──重新确认（新记录）──> active（新 id，保留历史）
```

撤销立即生效；不删除历史，审计可查。

---

## 5. 不变量总表

| # | 不变量 | 违背后果 |
|---|---|---|
| I1 | 所有查询带 `tenant_id`；内容查询再带 `user_id` | 越权/数据泄漏，CRITICAL |
| I2 | `deleted_at IS NULL AND status='active'` 才能被检索 | 撤下内容仍出现，违反 FR-005 |
| I3 | 只读 active generation | 新旧模型分数混用，不可复现 |
| I4 | 向量写入前 L2 归一化；MRL 截断后重新归一化 | 余弦失真 |
| I5 | `text_profile.dimension` = 向量列宽 | 写入失败/错位 |
| I6 | 事件记录必须有 `event_id` + 可回溯证据引用 | 违反宪法 I |
| I7 | `doc_group_id` 跨语言/来源一致 | 重复计数（US2/US6） |
| I8 | 双语记录成对；用户可见字段无缺翻 | 违反宪法 IV |
| I9 | 不可用 ≠ 未命中 | 违反宪法 V |
| I10 | 记忆降权只改排序/提示 | 违反宪法 I/V |
| I11 | 语料媒体不入 Git/LFS；`logical_path` 相对 | 违反用户数据策略/仓库膨胀 |
| I12 | `content_hash + fingerprint` 幂等 | 重复索引/成本翻倍 |
| I13 | `/capabilities` 的模态矩阵必须等于 `embedding_profiles.modalities` | 声明了不能用的模态（违反宪法 V） |
| I14 | 向量计算禁 fp16；MRL 截断后重新归一化 | NaN/静默劣化/余弦失真 |
| I15 | legacy 代际必须声明 `cross_modal_scores_comparable=false` | 用户误把跨空间分数当可比 |

---

## 6. Pydantic 模型（概念）

```python
class SearchQuery(BaseModel):
    modality: Literal["text", "image", "video", "audio"]
    text: str | None = None
    asset_id: str | None = None
    lang: Literal["zh", "en", "und"] = "und"
    targets: list[TargetType] = ["frame", "event"]
    filters: SearchFilters = SearchFilters()
    top_k: int = Field(20, ge=1, le=100)
    cursor: str | None = None
    explain: bool = True
    diversity: Literal["on", "off"] = "on"

class SearchFilters(BaseModel):
    video_ids: list[str] = []
    task_ids: list[str] = []
    scenario_packs: list[str] = []
    content_types: list[TargetType] = []
    time_range: TimeRange | None = None
    attributes: dict[str, list[str]] = {}
    source_types: list[SourceType] = []
    languages: list[str] = []

class SearchHit(BaseModel):
    record_id: int
    content_type: ContentType
    video_id: str | None
    task_id: str | None
    event_id: str | None
    report_id: str | None
    t_start: float | None
    t_end: float | None
    thumb_url: str | None
    title: BilingualText
    snippet: BilingualText | None
    score: float
    score_kind: Literal["omni_cosine_v1", "clip_cosine_v1", "rrf_fused_v2", "lexical_label_v1", "lexical_v1"]
    score_scope: Literal["within_query"]
    band: ConfidenceBand
    basis: list[SemanticSpace]
    space_scores: dict[str, float]
    attributes: dict[str, Any]
    degraded: bool = False
    memory_penalty: MemoryPenalty | None = None
    actions: list[SearchAction] = []

class LayerStatus(BaseModel):
    layer: Literal["frames", "native_video", "event"]
    status: Literal["ok", "degraded", "unavailable", "skipped"]
    reason: str | None
    hits: int

class QueryTruncation(BaseModel):
    duration_s: float
    decoded_frames: int
    sampled_frames: int
    strategy: Literal["scene_change+uniform", "uniform", "scene_change"]
    truncated: bool
    frame_batch_size: int

class VideoGroup(BaseModel):
    video_id: str
    name: BilingualText
    task_id: str | None
    thumb_url: str | None
    score: float
    score_kind: Literal["clip_cosine_v1", "rrf_fused_v2"]
    best_t_start: float | None
    best_t_end: float | None
    hit_count: int
    library: bool

class SearchResponse(BaseModel):
    query_id: str
    hits: list[SearchHit]
    groups: list[VideoGroup] = []
    layers: list[LayerStatus] = []
    query_truncation: QueryTruncation | None = None
    spaces: list[SpaceStatus]
    degraded: bool
    freshness: Freshness
    no_hit_reason: str | None
    suggestions: list[str] = []
    next_cursor: str | None
```

约束：
- `modality=text` 必须 `text`；`modality=image` 必须 `image_base64`；`modality=video` 必须 `asset_id`（已上传视频）。
- `top_k` 1–100；`filters.content_types` 为空时用 `targets`。
- `title`/`snippet` 必须双语；缺失时用 `und` 并显式 `translation_missing=true`（v1 不允许，回归拦截）。
- `groups` 只在视觉通道参与时返回；`clip` 的 `t_start/t_end` 必须落在来源视频时长内（SC-014）。

---

## 7. 与 spec Key Entities 的映射

| spec 实体 | 本模型 |
|---|---|
| 跨模态索引条目 Index Entry | `index_records` + `index_vectors` |
| 索引来源 Index Source | `source_type` + `video_id/task_id/event_id/report_id` |
| 检索请求 Search Request | `SearchQuery` + `SearchFilters` |
| 命中项 Search Hit | `SearchHit` |
| 查询理解条件 chips | `SearchFilters.attributes` + 响应 `applied_chips`（后续加） |
| 视频查询描述符 Video Query Descriptor | `query_asset` + `query_truncation`（响应字段） |
| 误报记忆条目 False-Alarm Memory Entry | `false_alarm_memory` |
| 候选事件簇 Candidate Cluster | v1 用 `doc_group_id` + 事件聚合；独立 `cluster` 表留 US6 实现时加 |
| 场景包路由结论 Scenario Routing Decision | 路由审计表（005/006 使用；v1 可复用 `search_audit` 或独立表） |

> US6 的「候选簇可拆回」需要独立的 `candidate_clusters` / `cluster_members` 表；本计划不把它塞进 `doc_group_id`（后者是内容去重，不是人工可拆的聚类）。实现 US6 时新增迁移。

---

## 8. 迁移与兼容

- 迁移文件：`src/panoptes/platform/migrations/`（沿用 003 的编号体系）；本特性新增 `004_retrieval_*`。
- 迁移必须可在 SQLite 开发库回退？003 的迁移策略以 PostgreSQL 为准；SQLite 仅开发/测试，向量功能在 SQLite 下不可用，能力状态返回 `unavailable`。
- pgvector 扩展：`CREATE EXTENSION IF NOT EXISTS vector;`；`pg_trgm` 同。
- 代际重建不删旧表；只切 `active`。
- 任何 DDL 变更都要更新本文件与 `contracts/search-response.schema.json`（如涉及响应）。

---

## 9. 容量与清理

- `index_vectors` 按代际增长；`retired` 代 7 天后 `DELETE`，再 `VACUUM`（低峰）。
- `index_outbox` 完成记录保留 30 天，之后归档/删除；失败记录保留至人工处理。
- `search_audit` 保留 90 天（可配置），不含原文/原图。
- `corpus_assets` 的派生文件（缩略图/embedding）随 clip 删除；原始媒体由外部存储生命周期管理。
- 误报记忆撤销记录保留 1 年，供审计。
