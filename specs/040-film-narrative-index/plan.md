# Implementation Plan: 电影叙事索引（Film Narrative Index）

**Branch**: `040-film-narrative-index` | **Date**: 2026-11-09 | **Spec**: [spec.md](./spec.md) · **Design**: [design.md](./design.md)

**Input**: Feature specification from `/specs/040-film-narrative-index/spec.md`（45 FR / 15 SC / 4 US / 12 验收场景）

## Summary

**BUILD 一次（数十次到数百次模型调用）→ QUERY 多次（秒级）**。索引单位是**镜头/场景**，不是秒；结论单位是**叙事单元**（谁、什么时间、在哪里、做什么），**不是事件判定**。三件产物：场景表 / 角色泳道 / 共现关系图。

四条不可软化的硬线（源自 spec 范围表与 design D5/D8）：

1. **无对白**：不接 ASR、不接字幕、不解码音轨。角色只按外观特征命名（`角色03 · 深色大衣`、`男1/女1` 需性别高置信才用、`戴帽子的男人`），且产物顶部必须声明"无音频通道"。
2. **关系只有三类**：`CO_OCCURS` / `SAME_SHOT` / `ADJACENT`。亲属/敌对/恋人一类的语义关系**一次也不许出现**（含"推理"）。
3. **卡片禁三类字段**：`motive`（动机）、`emotion_cause`（情绪原因）、`plot_meaning`（剧情含义）。动作只描述**可见行为**。
4. **跨场景合并是双条件**：外观相似度 ≥ 0.86 **且** 描述相容（由确定性规则打分，不调用模型，见 R6），两者同时成立才合并；否则保留两簇并标 `可能同一人（未确认）` + 相似度与相容分。宁可多一簇，不可错并。

复用既有能力，不重造：`perception/`（检测/跟踪/几何）、`signals/`（帧差/相位相关/SSIM）、`temporal_segments`（V13 `level/parent_id` 树）、`retrieval/`（图像嵌入空间）、`agent/verdict.py`（三态）、`llm/client.py`（网关客户端）。新增 `src/panoptes/film/` 子包、V24 六张表、`graph_query` 工具、场景包资产 `scenario/packs/film_index.py`。

**本规格不新增分发分支**（FR-043 / 033 DI-1..4）：BUILD 是一次任务，QUERY 是工具注册，`agent/core.py` 与 `agent/routing.py` **零改动**，由冻结断言（SC-013）守护。

## Technical Context

**Language/Version**: Python >= 3.11（本机运行 3.13.9）

**Primary Dependencies**: **不新增运行时依赖**。复用 `opencv-python`/`numpy`/`Pillow`（解码、帧差、裁片、出图）、`panoptes.perception`（YOLOX-S ONNX 的 `person` 类，`var/models/yolox_s.onnx`）、`panoptes.retrieval.embeddings`（默认 `google/embeddinggemma-2` / `omni_v1`，legacy `siglip2_base_patch16_224_int8_v1`）、`panoptes.llm.client`（OpenAI 兼容网关）、`fastapi`（API）、`jsonschema`（卡片/契约校验）

**Storage**: 平台同一关系库（开发 SQLite / 生产 PostgreSQL），**新增 V24 六张表**；`temporal_segments`（V13）作为镜头→场景→幕的物理树；帧落 `var/film/<video_id>/frames/`，产物落 `var/tasks/<task_id>/artifacts/film/`（均不进 Git）。**不引入图数据库**（见 R3）

**Testing**: pytest（`tests/unit/film/`、`tests/contract/`、`tests/integration/`）；免费信号段必须确定性单测（同输入同输出）；合成夹具 + 真实影片人工 GT（GT 由人标注，不得用本平台产物当 gold）

**Target Platform**: Linux 服务器（CPU 为主，无 GPU 依赖）；免费信号段可完全离线

**Project Type**: 单仓库 Python 库 + CLI + Web 服务（既有结构；前端零构建）

**Performance Goals**: 2 小时影片 BUILD ≤90 min（SC-008，**provisional**）；已建索引的追问 ≤30s（SC-010）；镜头切分按 2 fps 抽样，2 小时 = 14,400 帧

**Constraints**: 无音频通道；无人脸识别/身份认定；关系仅三类；卡片禁三类字段；**镜头归属率 100%**；模型/代码许可白名单（AGPL / GPL / CC-BY-NC / 无声明一律不进产品路径）；租户 + 属主隔离，跨租户与"不存在"同形

**Scale/Scope**: 单部影片 800–2000 镜头 / 60–120 场景 / 8–12 幕 / 10–40 角色簇；200–400 次 VLM 调用（估算）；>3 小时影片为**非目标**（只声明未验证）

## Constitution Check

*GATE: 必须在 Phase 0 研究前通过；Phase 1 设计后复核。*

| 原则 | 判定 | 依据 |
|---|---|---|
| **I 证据链优先** | ✅ PASS | 场景卡强制 `evidence_frames[]`（FR-022），无证据卡片标 `low_evidence` 进局限；关系无证据**不入库**（FR-029）；追问 100% 带场景 id + 证据帧（SC-010）；实体一律"方位 + 颜色 + 服饰"锚定（沿用原则 I 的裸指代禁令） |
| **II 免费信号先行** | ✅ PASS（**2026-11-09 修正措辞**） | 镜头切分、场景合并、人物检测、外观嵌入、KMeans 幕聚类、关系生成**全部零 token 本地计算**，覆盖 100% 片长；模型只出现在两处：场景卡（每场景 1 次）与幕标题（每片 1 次）。**准确表述**：零 token 阶段全部跑完**才允许**第一次模型调用；其中幕 **KMeans** 排在卡片之前，而"每幕一句话标题"这一次模型调用排在卡片之后——原句"这些零 token 阶段都必须先于模型阶段执行完"与 DAG 里的 `cards → acts` 自相矛盾，已改为"零 token 全在首次模型调用之前完；标题是零 token 阶段之后的唯一幕级模型调用" |
| **III 分层模型** | ✅ PASS（有条件） | 测量层产出数值（切点时刻、框、轨迹、余弦相似度、同框秒数、共现次数），语义层只产出**描述与判断的文字**（地点推断、动作、幕标题）。**不引入任何视频专有语义模型**（动作识别/场景分类/VAD 网络）——故无需走 Complexity Tracking 的专有模型论证。条件：卡片提示词不得要求模型输出测量值（"间隙多少像素"），由契约测试断言 |
| **IV 双语完备** | ✅ PASS（有条件） | 所有可见字符串进 `i18n/strings.py` 新增 `FILM_*` 段（zh/en 成对）；角色标签双语（`角色03 · 深色大衣` / `Character 03 · dark coat`）；产物生成时即出双语两份。条件项由 `tests/unit/film/test_i18n_film.py` 落地，缺一即失败 |
| **V 诚实降级** | ✅ PASS | 五类不确定各有独立状态并进局限章节：`unprocessed`（未归属镜头）、`unrecognized`（角色不可辨认）、`low_evidence`（无证据卡）、`unreviewed`（两次解析失败）、`可能同一人（未确认）`。降级动作（每场景帧数 4→2、场景抽样出卡）必须写进产物与成本章节（FR-042） |
| **VI 对照组与回归** | ⚠️ **条件通过** | 结构正确性（归属率 100%、无证据边 = 0、重跑一致率 ≥95%）可自证；**准确率（SC-002/003/004）必须靠人工 GT**（10–20 场景 + 3 角色），未标注前一律标 `provisional`，不得对外称"已验证"。禁止用平台自己的产物当 gold |
| **VII 场景包边界** | ✅ PASS（已声明扩展点） | 领域词汇/阈值/提示词全在 `scenario/packs/film_index.py`；`src/panoptes/film/` 是**新的索引单位**，不进入也不改写 P0–P6 骨架（`pipeline/p0_*.py`…`p6_report.py` 零改动，由零领域词扫描断言）。新增 `analysis_mode="film"` 是**包声明的扩展**，不是分发分支 |
| **VIII 凭证与密钥纪律** | ✅ PASS | 卡片/幕标题调用一律经 `llm/client.py`，密钥只在运行时内存；产物与日志只记 provider/model/版本，不记密钥；提交前跑既有密钥扫描 |
| **IX 不以档位拒绝任务** | ✅ PASS | 用户问"第 42 分钟谁在场"时**永远给答案**：有索引走索引，无索引说明"这部片还没建索引，可补建 N 分钟"，不因内部阶段缺失而拒绝；索引粒度不够时回帧补看并标注（US4 场景 3） |

**门禁结论**：无阻塞项。两个条件项（IV 双语、VI 准确率）在任务中列为必做：IV 由测试强制，VI 由"最小人工 GT + 素材就位"两个任务阻塞 M0/M3 的对外结论。

## Post-Design Constitution Re-check

Phase 1（数据模型 + 契约 + 结构）产出后逐条复核：

| 原则 | 复核结论 |
|---|---|
| **I 证据链** | `entity_relations.evidence_frames` 与 `film_scenes.evidence_frames` 均非空校验；`card_status=low_evidence` 的卡片只能出现在局限清单，不得进入场景表正文 |
| **II 免费信号** | BUILD 阶段 DAG 强制顺序 `decode → shots → scenes → detect/embed/cluster → acts.kmeans → cards → acts.titles → assemble`（**模型调用只允许出现在 cards 与 acts.titles 两个节点**）；首次模型调用之前的所有阶段 `stage_tokens` 由 `cost.py` 断言为 0（T010） |
| **III 分层** | `film/contracts.py` 的卡片字段白名单不含任何测量字段（像素/距离/接触）；提示词版本 `v-film-card@1.0` 中不出现"测量/像素/多少米" |
| **IV 双语** | 卡片双语字段强制（`place.text_zh/text_en`、`action_zh/action_en`），缺英文即 `parse_failed`，不依赖人工自觉 |
| **V 降级** | 降级链固定在 `film/cost.py`：`card_frames 4→2` → 场景抽样 → 仍超时则中断并保留已完成产物（**永不降镜头归属**，那是 100% 硬约束） |
| **VI 回归** | 重跑一致率（SC-009）是**结构**指标，可自证；准确率指标全部标 `provisional` 并指向 GT 任务 |
| **VII 包边界** | 阈值（k=3、0.86、`desc_compat=0.6`、最小簇 5、8–12 幕、4 帧/场景）与提示词版本号**只**出现在 `scenario/packs/film_index.py`；`film/` 侧只读配置，不写死领域数值。`packs/contract.py`/`packs/builtin/manifests.py` 只放**模式名与装载规则**，不放任何领域数值（否则同样违反 VII） |

**结论**：无新增违反项，Phase 1 设计通过。

## Research & Decisions（R1–R11）

### R1 · 索引单位与覆盖口径（FR-009/031/032）

`film_shots` 是**覆盖分区**：每个镜头要么属于某场景，要么进 `unprocessed` 清单，两者之和 = 总数（**100% 硬约束**）。场景卡覆盖单独统计（有卡/总数/失败数）。秒级覆盖（033 六分区）**保留但不替代**：它回答"这段画面被逐帧看过没有"，本规格回答"这部片整理完了没有"，报告里两个口径分开写。

### R2 · 执行形态：BUILD / QUERY（FR-002/003/004）

- **BUILD** = 一次性平台任务（`mode="film"`），分块（按镜头批 + 场景批）执行，每块结束写 checkpoint；可断点续跑、可取消，中途失败保留已完成产物。
- **QUERY** = 既有 ReAct 循环 + `graph_query` 工具，不重扫。
- 代价对比（design §0.1）：2 小时片每次重扫 ≈40–70 min；问 10 个问题 = 7–12 小时。这不是优化，是可用性分界线。

### R3 · 存储：一张关系表 + 既有分段树，**不用图数据库**（FR-024/025）

- 结构表：`film_shots` / `film_scenes` / `film_characters` / `film_appearances` / `entity_relations` / `film_indexes`。
- 层级树：镜头（`level="shot"`）→ 场景（`level="scene"`，`parent_id` = 所属幕的 `segment_id`）→ 幕（`level="act"`），全部写进既有 `temporal_segments`（V13，`segment_repo.create_segments` + `validate_window_coverage`）。写入顺序是**场景先入树、幕随后补父指针**（`acts.py` 回填 `parent_id`）。
- 不引入 Neo4j 的依据：design §1.1（EGAgent 在 56 小时视频上以"一张表 + 9 个索引"验证）。**但 EGAgent 代码为 CC-BY-NC 4.0**，本规格只读其 schema 设计，代码逐行重写（登记见 `specs/_registry/README.md` D-5）。
- 五对象（holdings / transfers / instances）**首版不建**（D7 表先行），按真实失败再加表；加表不改分发。

### R4 · 镜头切分：自研免费信号，零新依赖（FR-005/006）

| 方案 | 判定 | 理由 |
|---|---|---|
| **自研 `film/shot_split.py`** | ✅ **采用** | 复用 `signals/frame_diff.py`（`frame_diff_series` / `robust_z` / `diff_spikes`）+ `signals/ssim_dedup.py`（`ssim_series`）+ 新增灰度高直方图相关；自适应阈值（全局中位数 × k，默认 k=3），硬切/渐变分离，闪白与快速摇镜用"关键帧相似则合并"兜底。**本仓代码，许可无争议，无新增依赖，可确定性单测** |
| PySceneDetect | ❌ 本版不引入 | 属可读可重写的外部库，但引入前须先过 `scripts/audit_model_licenses.py` 与 `perception/manifest.py` 白名单（`ALLOWED_LICENSES`）；为一件我们已有全部原语（帧差/直方图/相位相关）且约 300 行的事新增依赖与部署面，不划算。**若 A1 在真实影片上不达标再评估** |
| TransNetV2 类深度学习切分 | ❌ 拒绝（本版） | 属"视频专有语义模型"，宪法 III 要求先论证"通用模型 + agent 无法完成"并进 Complexity Tracking；本规格无此论证需求 |
| 闭源/云切分服务 | ❌ 拒绝 | 直接违反 FR-005（MUST NOT 依赖外部闭源服务） |

**许可判据（硬）**：`perception/manifest.py` 的 `ALLOWED_LICENSES` = MIT / Apache-2.0 / BSD-2 / BSD-3 / ISC / MPL-2.0；`_BLOCKED_MARKERS` 含 AGPL / GPL-2 / GPL-3 / CC-BY-NC / NONCOMMERCIAL / PROPRIETARY。**AGPL / GPL / CC-BY-NC / 未声明许可一律不进产品路径**（FR-044）。

### R5 · 人脸：首版**完全不接**（FR-011/017）

本机 `var/models/` 实际只有 `embeddinggemma-2`、`siglip2-base-patch16-224`、`yolox_s.onnx` + `manifest.yaml`——**没有** YuNet / SFace / insightface / ArcFace 权重。决定：

- 人物 = YOLOX-S 的 `person` 类检测框（已在 `perception/detector.py` 映射）+ 裁片外扩 20% → 图像嵌入 → 余弦聚类。
- **不做人脸检测、不做人脸比对、不做演员库匹配**（FR-017，合规红线）。即使将来引入可白名单化的人脸**检测器**，它也只能产出"脸区清晰度/可见性"这类**测量量**，不得产出身份或相似度用于合并。
- 后果如实写进产物局限：换装/黑白/低对比会显著降低簇纯度；跨外观不承诺同一人。

### R6 · 跨场景合并：双条件，缺一不可（FR-014）

```
merge(a, b) == True  ⇔  cosine(emb_a, emb_b) >= 0.86
                      AND description_compatible(desc_a, desc_b) == True
```

`description_compatible` 由**确定性规则**判定（颜色集合、服饰类别、体型、显著配饰的一致性打分 ≥ 阈值），**不调用模型**——否则"是否同一人"会变成不可复现的模型判断。不满足时：保留两簇，各写入 `possible_same_person: {candidate_id, similarity}`，标签追加"可能同一人（未确认）"。两个数（相似度、描述相容分）都必须落库，供人工复核。

### R7 · 关系：三类边 + 证据硬门槛（FR-024/025/029/030）

| 边 | 生成规则（确定性） | 权重 | 证据 |
|---|---|---|---|
| `CO_OCCURS` | 同场景内两角色 | 同场次数 | 场景 id 列表 + 时间区间 |
| `SAME_SHOT` | 同镜头内同时可见 | 同框秒数（由出场区间求交） | 镜头 id + 区间 + 帧 |
| `ADJACENT` | 相邻场景 A 退场 / B 入场 | 相邻次数 | 两场景 id + 交界时刻 |

无证据 → **不入库**。语义关系（亲属/敌对/恋人）既不在生成侧出现，也不在回答侧出现：问"这两个角色什么关系"时只回"共现 N 场景 / 同框 M 秒 / 相邻 K 次"并声明"语义关系需对白，本片未分析"。

### R8 · `graph_query` 契约与两条护栏（FR-026/027/028）

```
graph_query(kind: "entities" | "relations" | "timeline",
            conditions: {...},      # 首选：结构化条件
            sql: str | None,        # 备选：受限 SQL
            limit: int = 50)
```

护栏 1 **先结构后文本**：禁止 `SELECT *` 与"一次把 `action_text` 全拉回给模型"；必须先查"有哪些实体 / 多少条"，再取具体行。护栏 2 **实体名必须候选确认**：模型不得把 `戴帽子的男人` 当精确 `source_id`，必须先 `LIKE '%帽%'` 取候选再选一个。

严格→放松四级阶梯，每次记录放开了哪一维（`relaxed_dimension`）：① 精确时间窗 + 实体 + 类型 → ② 去时间窗 → ③ 实体改 LIKE → ④ 只按类型 + 时间窗。工具**只读**：SQL 侧走列白名单 + 强制 `LIMIT` + 语句类型白名单（只允许单条 `SELECT`），写操作直接 `readonly_violation`。

### R9 · 无对白：三条落地位置（FR-033）

1. **产物**：每个 HTML/SVG/CSV/JSON 头部都有 `无音频通道 / no audio channel` 横幅（唯一来源 `film/notices.py`）。
2. **提示词**：卡片与幕标题提示词显式写"你只有画面，没有对白与字幕；不得推断剧情因果"。
3. **能力目录**：`search_speech` 保持 `missing`（现有 FACT），不因本规格变成 `ready`。

**禁止**：任何 ASR/字幕/说话人分离代码、权重、依赖、`pyproject.toml` 条目。由 `tests/unit/film/test_no_audio.py` 断言（含"不得 import whisper/faster_whisper/vosk"的静态扫描）。

### R10 · 成本模型与降级顺序（FR-041/042）

| 阶段 | 量（2 小时片） | token | 时间 |
|---|---|---|---|
| 解码 + 2 fps 抽样 | 14,400 帧 | 0 | 3–6 min |
| 镜头切分 | 14,400 帧灰度差分 | 0 | 2–4 min |
| 人物检测 | ≈3,600 帧（每 2 s 1 帧） | 0 | 8–14 min (CPU) |
| 外观嵌入 | ≈3,600 裁片 | 0 | 2–4 min |
| 场景卡 | 60–120 场景 × 4 帧 | **200–400 次 VLM 调用** | 15–25 min |
| 幕聚类 + 装配 | 1 次 LLM | ≈1 次 | <1 min |
| **合计** | | **约 1–2M 输入 token** | **40–70 min（估算）** |

**这是估算，不是实测**。本机当前最长视频 **562.1 s**（`var/tasks/task_3b814a5ead07eeb3/jilin_loop_468s_11242/video_annotated.mp4`），`var/films/` **不存在**——没有任何 2 小时影片跑过。tasks 里有专门的"真实跑一次并记录实测"任务；实测与估算不符时**以实测为准并改估算**，不得反向粉饰。

降级顺序（超预算/超时）：`card_frames 4→2` → 场景抽样出卡 → 中止并保留产物 + 声明。**永不降镜头归属**（100% 硬约束）。

### R11 · 素材与 GT：当前真正的阻塞（M0 门槛）

| 缺口 | 现状（已核实） | 处置 |
|---|---|---|
| 真实影片 | `var/films/` 不存在；最长本地视频 562.1 s（合成/循环片段） | 需要一部**有授权**的影片（公版优先：*Metropolis* 1927 / *Charade* 1963 / *American Look* 1958）。下载时必须逐片核实许可并留证，**不得因为"应该公版"就当成公版** |
| 最小 GT | 无 | 人工标注 10–20 场景的（地点/人物/动作）+ 3 个角色的出场区间；**禁止用平台产物当 gold** |
| 电影节奏 | 未验证 | 先用 ≥10 分钟（CC BY 开放电影；30 分钟以上公版片在本机网络下不可获取，见 T059）切片跑通；在真实长片跑过之前，72 分钟与 2 小时一律标"未验证"，不得写成"已验证" |

**M0 判定规则**：没有一部至少 30 分钟的真实影片跑通 BUILD，且没有 10 个场景的人工核对记录时，**M0 不得宣称完成**，只能写"fixture 级通过"。这条写进 tasks 的收口任务，不允许被"代码写完了"替代。

## Data Model（V24 · 纯加法迁移）

> **单一事实源（2026-11-09 分析后固定）**：本节的 DDL 是**摘要**，`design.md §1.2` 才是唯一事实源（列类型、可空性、CHECK 全以 design 为准）；
> 两者不一致时**改本节**，不得改 design 就为了迁就本节。卡片覆盖口径同理：**只认 design §4 的“有卡 / 失败(parse_failed) / low_evidence / degraded_skipped”四分列**，
> 本文件与 tasks 只用这四个名字，不再出现“失败=parse_failed+unreviewed 合并”或“失败与 degraded_skipped 分列”这类第三、第四种写法。

```sql
-- 结构性产物（新增；不属于任何外部项目代码）
CREATE TABLE film_shots (
  shot_id TEXT PRIMARY KEY, video_id TEXT NOT NULL, tenant_id TEXT NOT NULL, user_id TEXT NOT NULL,
  t_start REAL NOT NULL, t_end REAL NOT NULL,
  keyframe TEXT, method TEXT NOT NULL, confidence REAL NOT NULL,
  scene_id TEXT,                       -- NULL/'' = unprocessed（FR-009）
  segment_id TEXT NOT NULL DEFAULT ''  -- temporal_segments 对应行
);

CREATE TABLE film_scenes (
  scene_id TEXT PRIMARY KEY, video_id TEXT NOT NULL, tenant_id TEXT NOT NULL, user_id TEXT NOT NULL,
  act_id TEXT, t_start REAL NOT NULL, t_end REAL NOT NULL,
  place_text_zh TEXT, place_text_en TEXT, place_inferred INTEGER NOT NULL DEFAULT 1,
  action_zh TEXT, action_en TEXT,
  card_status TEXT NOT NULL,           -- ok | parse_failed | unreviewed | low_evidence | degraded_skipped
  confidence REAL, evidence_frames TEXT NOT NULL DEFAULT '[]',
  merge_reasons TEXT NOT NULL DEFAULT '[]',  -- FR-007 合并依据
  segment_id TEXT NOT NULL DEFAULT ''
);

CREATE TABLE film_characters (
  character_id TEXT PRIMARY KEY, video_id TEXT NOT NULL, tenant_id TEXT NOT NULL, user_id TEXT NOT NULL,
  label_zh TEXT NOT NULL, label_en TEXT NOT NULL,          -- 角色03 · 深色大衣
  ordinal_label TEXT,                                     -- 男1/女1，性别不高置信时 NULL
  appearance_desc TEXT NOT NULL DEFAULT '{}',             -- 颜色/服饰/体型/配饰（结构化）
  first_seen_t REAL, total_duration_s REAL, scene_count INTEGER,
  naming_source TEXT NOT NULL,                            -- descriptive | inferred（FR-017）
  centroid TEXT NOT NULL DEFAULT '[]',                    -- 外观质心（JSON）
  possible_same_person TEXT NOT NULL DEFAULT '[]'         -- [{candidate_id, similarity}]
);

CREATE TABLE film_appearances (
  appearance_id TEXT PRIMARY KEY, video_id TEXT NOT NULL, tenant_id TEXT NOT NULL, user_id TEXT NOT NULL,
  scene_id TEXT NOT NULL, character_id TEXT,
  t_start REAL NOT NULL, t_end REAL NOT NULL,
  visibility TEXT NOT NULL,             -- visible | occluded | unrecognized（FR-016）
  confidence REAL NOT NULL, candidate_ids TEXT NOT NULL DEFAULT '[]',
  evidence_frames TEXT NOT NULL DEFAULT '[]'
);

-- 关系表：对齐 EGAgent 的 entity_graph_table 设计，补 video/scene/confidence/evidence
CREATE TABLE entity_relations (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tenant_id TEXT NOT NULL, user_id TEXT NOT NULL, video_id TEXT NOT NULL, scene_id TEXT,
  start_t REAL, end_t REAL,
  source_id TEXT, source_type TEXT,     -- Character | Location | Object
  target_id TEXT, target_type TEXT,
  rel_type TEXT NOT NULL,               -- CO_OCCURS | SAME_SHOT | ADJACENT
  CHECK (rel_type IN ('CO_OCCURS','SAME_SHOT','ADJACENT')),   -- 另有 4 个 CHECK（card_status / naming_source / visibility / status）以 design §1.2 为准
  weight REAL NOT NULL DEFAULT 0,
  evidence_frames TEXT NOT NULL,
  confidence REAL
);

CREATE TABLE film_indexes (             -- 一次 BUILD 的元数据（指纹/覆盖/成本）
  index_id TEXT PRIMARY KEY, video_id TEXT NOT NULL, tenant_id TEXT NOT NULL, user_id TEXT NOT NULL,
  fingerprint TEXT NOT NULL,            -- FR-035 七项拼装
  status TEXT NOT NULL,                 -- building | ready | failed | stale
  coverage_json TEXT NOT NULL DEFAULT '{}', cost_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
```

索引：`idx_film_shots_owner_video(tenant_id,user_id,video_id,t_start)`、`idx_film_scenes_owner_video`、`idx_film_app_owner_char`、`idx_rel_owner_video_time`、`idx_rel_source`、`idx_rel_target`、`idx_rel_type`、`idx_film_indexes_owner`。
**`film_characters` 故意不建索引**：一片只有 10–40 个角色簇，全表扫描成本可忽略，而所有按角色的查询都走 `film_appearances` 反查（`idx_film_app_owner_char`）——多建一个只为「看起来对称」的索引是负担不是能力（理由同 design §1.2）。

**DB 能可靠保证的**只做时间有序与枚举约束；"镜头不重叠""归属率 = 100%"这类跨行不变量由 `film/coverage.py` 写入前后校验（与 V13 的既有做法一致）。

**指纹七项**（对齐 `_registry` 术语表"指纹项 = 七项"）：内容哈希（`media/probe.py:video_hash`）/ 时间基准（解码实测 fps）/ 索引版本（本规格数据结构版本）/ 判据版本 / 模型档位 / 工具版本 / 提示词版本。

## Contracts

1. **场景卡 JSON**（`film/contracts.py` + `tests/unit/film/test_contracts.py`）
   - 必需：`place{text_zh,text_en,confidence,inferred}`、`characters[{character_id,visible,note}]`、`action_zh`、`action_en`、`notable_objects[]`、`confidence`、`refusal`
   - **禁字段**：`motive` / `emotion_cause` / `plot_meaning`（出现即 `parse_failed` 并记审计）
   - 缺字段 → `parse_failed` → 重试 1 次 → 仍失败标 `unreviewed`（FR-023）
2. **`graph_query` 工具**（`film/graph_query.py` + `agent/film_tools.py`）
   - 只读、结构化条件优先、受限 SQL 备选、`limit ≤ 200`、四步放宽阶梯 + `relaxed_dimension`
3. **产物清单**（`film/render/` + `film/export.py`）
   - `scene_table.html` / `lane.svg` / `graph.svg` + `scenes.csv` / `relations.csv` / `manifest.json`
   - 每份产物头部含无对白横幅与指纹；`manifest.json` 记覆盖、成本、局限
4. **API**（`platform/film_api.py`，全部带租户 + 属主收窄）
   - `POST /api/videos/{video_id}/film-index`（提交 BUILD，幂等键 = 视频 hash + 配置指纹）
   - `GET  /api/videos/{video_id}/film-index`（状态 / 覆盖 / 指纹 / 成本）
   - `GET  /api/videos/{video_id}/film-index/scenes|characters|relations`
   - `GET  /api/videos/{video_id}/film-index/artifacts`（三件产物 + 导出包）
   - `POST /api/videos/{video_id}/film-index/cancel`

## 覆盖口径（两个口径同时存在，报告里分开写）

| 指标 | 定义 | 硬约束 |
|---|---|---|
| 镜头归属率（结构） | 已归属镜头 / 总镜头 | **100%**，未归属进 `unprocessed` |
| 卡片覆盖 | 有卡场景 / 场景总数 | 失败也计数，且**失败与降级跳过必须分列**：`parse_failed` / `unreviewed` / `low_evidence` / `degraded_skipped` 各自单列（design 原文只列前四种；降级抽样跳过出卡的场景本规格补 `degraded_skipped`，否则「降级」会被读成「失败」或「已完成」） |
| 角色可识别率 | 有归属的出场 / 总出场 | 可 <100%，必须列出 `unrecognized` 与候选 |
| 秒级覆盖（033 六分区） | 视觉细看 / 已测量 / 仅索引 / 抽样 / 未看 / 取证失败 | 保留不变，**不替代**结构覆盖 |

**SC-002 计分口径（provisional，A2 执行时必须写进验收记录）**：spec 只写「四项齐全 + 三项准确率 ≥80%」，未定义计分方式，本计划补如下口径——① 时间：场景起止与 GT 边界误差 ≤2 s 记为命中；② 地点：人工判「语义等价」（同类空间即可，不要求字面一致）；③ 在场角色：GT 角色出现在卡片 `characters[]` 即命中；④ 动作：只判「是否只描述可见行为」（出现动机/情绪/剧情因果即不命中）。三项准确率取 ②③④，①只影响「四项齐全」。**该口径未经用户确认前，SC-002 一律标 provisional。**

## Project Structure

### Documentation (this feature)

```text
specs/040-film-narrative-index/
├── spec.md              # 需求源（45 FR / 15 SC / 4 US）
├── design.md            # D1–D8 决策 + 表结构 + 成本估算 + A1–A7
├── plan.md              # 本文件
└── tasks.md             # Phase 2 输出（/speckit-tasks 生成）
```

### Source Code (repository root)

```text
src/panoptes/
├── film/                        # 新增子包：索引单位是镜头/场景，不是秒
│   ├── __init__.py
│   ├── probe.py                 # FR-001 解码实测时长/分辨率/fps + 视频 hash
│   ├── frames.py                # 2 fps 帧库（分块、可续、落 var/film/<video_id>/frames/）
│   ├── shot_split.py            # FR-005/006 免费信号切分（复用 signals/）
│   ├── scene_index.py           # FR-007/009/010 镜头→场景合并 + 稳定 id + 树写入
│   ├── acts.py                  # FR-008 8–12 幕聚类 + 每幕一句话
│   ├── characters.py            # FR-011/012 人物检测→裁片→嵌入→增量聚类
│   ├── naming.py                # FR-013/014/017 三级命名 + 双条件合并
│   ├── appearances.py           # FR-015/016 出场记录 + 未识别候选
│   ├── cards.py                 # FR-018–023 场景卡（唯一重型成本）
│   ├── contracts.py             # 卡片/关系/命名的枚举与字段白名单（禁三类字段）
│   ├── relations.py             # FR-024/025/029 三类边 + 证据硬门槛（零 token）
│   ├── graph_query.py           # FR-026/027/028 只读查询 + 两条护栏 + 放宽阶梯
│   ├── coverage.py              # FR-031/032/034 结构覆盖与局限汇总
│   ├── fingerprint.py           # FR-035 七项指纹 + 失效判定
│   ├── cost.py                  # FR-041/042 阶段入账（token + CPU 秒）+ 降级链
│   ├── notices.py               # FR-033 无音频通道横幅与受限提示词片段（唯一来源）
│   ├── build.py                 # FR-002/003/004 BUILD 作业（分块/断点/取消/预估）
│   ├── store.py                 # V24 仓储（全部查询带 tenant_id + user_id）
│   ├── render/
│   │   ├── scene_table.py       # FR-036 场景表（可展开到证据帧）
│   │   ├── lane.py              # FR-037 角色泳道（断档区分未识别/未出场）
│   │   └── graph.py             # FR-038 关系图（权重过滤/聚焦/点边看场景）
│   └── export.py                # FR-039 静态导出（HTML/PNG/CSV，不依赖服务）
├── agent/
│   ├── film_tools.py            # 新增：graph_query / scene_lookup 工具（只读，会话内视频）
│   └── agent_runtime.py         # 改：工具注册条件（蓝图相同，不是分发分支）
├── scenario/
│   ├── packs/film_index.py      # 新增：阈值/提示词版本/双语名词（宪法 VII）
│   └── schema.py                # 改：analysis_mode 增加 "film" + FilmIndexSpec
├── packs/contract.py            # 改：AnalysisMode 增 "film" + 放宽 execution 的 event_types 必填（2026-11-09 补口）
├── packs/builtin/manifests.py   # 改：BUILTIN_PACK_IDS 增 film_index + _analysis_mode 显式映射 film（不得降级成 analyze）
├── packs/builtin/registry.py    # 改：登记 film_index（extend, never rename）
├── i18n/strings.py              # 改：新增 FILM_* 双语段
├── llm/client.py                # 不改：卡片调用复用
├── platform/
│   ├── migrations.py            # 改：V24 六表 + 索引
│   ├── film_api.py              # 新增：BUILD 提交/状态/表数据/产物/取消
│   ├── derive.py                # 改：FLOW_STAGE_ORDER["film"]
│   ├── tasks.py                 # 改：mode="film" 的子进程入口
│   └── app.py                   # 改：挂载 film 路由
└── cli.py                       # 改：panoptes film build（query/export 见 tasks）

scripts/
├── make_film_fixtures.py        # 合成夹具（硬切/渐变/闪白/摇镜）
├── fetch_film.py                # 授权影片入库 + 许可留证（var/films/）
├── eval_film_index.py           # A1–A7 判据脚本
└── check_film_relations.py      # 无证据边 = 0 检查

tests/
├── unit/film/                   # 切分/合并/幕/聚类/命名/合并双条件/卡片/关系/查询/覆盖
├── contract/test_film_api.py    # API + 租户隔离 + 指纹失效
├── contract/test_film_graph_query.py  # 工具 schema + 只读 + 作用域
└── integration/                 # build 续跑/重跑一致/查询链路/跨租户 404
```

**Structure Decision**: 沿用单仓库既有分层。**关键归位**：`film/` 是新索引单位的执行面（不进 P0–P6）；领域阈值/提示词/名词在 `scenario/packs/film_index.py`（宪法 VII）；分发模块（`agent/core.py`、`agent/routing.py`）零改动。

## Milestones

| 阶段 | 内容 | 对应 tasks 阶段 | 完成判据 |
|---|---|---|---|
| **M0** | 镜头切分 + 场景合并 + 角色聚类 + 场景卡（无对白） | Phase 1–3（US1） | 场景表 + 卡片；镜头归属率 100%；**需要真实影片**（R11） |
| **M1** | 泳道图 + 关系表 + `graph_query` | Phase 4–5（US2/US3） | 三件产物齐；无证据边 = 0 |
| **M2** | 追问（QUERY 复用既有循环）；幕聚类随 M0 落地（T023），M2 只验收追问 | Phase 6（US4） | 秒级问答 ≤30s，带场景 id + 证据帧 |
| **M3** | 最小 GT + A1–A7 验收 | Phase 7（Polish） | 人工 GT 与 A1–A7 记录齐；未验证项如实列出 |

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|---|---|---|
| 新增子系统 `src/panoptes/film/`（不进 P0–P6） | 电影的索引单位是镜头/场景，秒级覆盖回答不了"整理完没有"；硬塞进 P0–P6 骨架会破坏①原则 II 的全片免费信号口径、②已有的交通/监测语义 | 把电影当"更长的监控"跑 P0–P6：2 小时需逐窗扫，成本与时长都不可行（design §0.1），且会污染既有场景包的 GT 与报告模板 |
| 新增 `analysis_mode="film"`（第七个包模式） | 包契约需要合法的模式值才能装载与校验（`scenario/schema.py` 现只允许 collision/hazard/statistics/monitoring） | 复用 `statistics`/`monitoring`：两者都要求 `stats`/`zone` 口径，与电影无关，会变成"用错误的模式名骗过校验"，比新增模式更不诚实 |
| 关系表与卡片文案双份（zh/en 同批） | 宪法 IV 不可协商 | 先出中文后补英文：历史证明必然缺翻 |

## Non-Goals（明确不做，与 spec 范围表一致）

人脸识别 / 身份认定 / 演员库比对；亲属、敌对、恋人等语义关系；对白理解、ASR、字幕、说话人分离；端到端视频大模型或任何微调；>2 小时影片的时长承诺（>3h 只声明"未验证"）；图数据库；"理解了剧情"这类表述。
