# 040 整体设计（Film Narrative Index）

> 一句话：**BUILD 一次（40–70 分钟，零/低 token 为主）→ QUERY 多次（秒级）**。
> 索引单位是**镜头/场景**，不是秒；结论单位是**叙事单元**，不是事件判定。

---

## 0. 修订登记（2026-11-09）

> 本节是**第二轮修订**的登记，供评审对照 `plan.md` / `tasks.md`。每条都写明"原设计错在哪"，
> 不是"优化"。未列出的段落本轮未改动。

| # | 改动 | 原设计怎么写 | 现在怎么写 | 为什么必须改（引 FR/SC） | 落到哪些文件 |
|---|---|---|---|---|---|
| 1 | 交付顺序：幕聚类从 M2 移到 M0 | §9 把「幕聚类」排在 M2；M0 只有镜头 / 场景 / 角色 / 卡片 | 幕聚类并入 M0（= tasks 的 US1 阶段），M2 只留追问与图谱增强 | **顺序排错了**：① FR-018 的场景卡必须含 `characters[]`，所以角色最小闭环必须早于卡片；② FR-010 要求幕/场景父子关系落 `temporal_segments` 的 `level/parent_id`，只写场景不写幕，M0 产出的索引树是半截。而幕聚类只依赖场景嵌入与角色分布，不依赖卡片正文，可与卡片同批甚至更早 | `design.md` §9；`tasks.md` T020 / T021 / T023（US1）、T048–T053（US4） |
| 2 | 跨场景合并的判定方：模型 → 确定性规则 | §2.4 写「相似度 ≥ 0.86 且 VLM 描述相容」，未说谁判、怎么判 | 两个分数量化并落库：外观相似度（嵌入余弦）+ 描述相容度（颜色/服饰/体型/配饰一致性规则打分）；合并当且仅当两者同时达标；否则保留两簇，标签与打分明细见 §2.4 | **违反本规格自己的两条硬线**：让多模态模型判「两个簇是不是同一个人」＝做身份认定（FR-017 只许 `descriptive`/`inferred`），且模型输出不可复现（FR-004 要求同配置重跑一致） | §2.4；`src/panoptes/film/naming.py`（T033）、`tests/unit/film/test_merge_dual_condition.py`（T030） |
| 3 | 幕聚类的成本口径 | §2.3 标题写「零 token + 一次 LLM」，正文却是「KMeans + 一次 LLM」；也没说 sklearn 缺失怎么办 | KMeans **零 token**；每片**仅 1 次** LLM 只产出每幕一句话标题；成本台账 `acts.kmeans` 与 `acts.titles` **分列**；KMeans 改为 **numpy 自实现确定性实现**（固定初始化 + 固定种子），sklearn 存在与否结果一致 | 原设计**自相矛盾**（「零 token」与「一次 LLM」并列），会让成本台账错记（FR-041 / SC-011）；且本仓 sklearn 是可选项（`retrieval/space.py` 缺则退化），不交代就必然出现「换机后幕边界变了」（FR-004 / SC-009） | §2.3；`src/panoptes/film/acts.py`（T023）、`src/panoptes/film/cost.py`（T010） |
| 4 | 包模式：新增 `analysis_mode="film"` | §1 / §3 只说 `graph_query` 是工具层新增、不改分发；**没说 film 包怎么合法装载** | 新增包模式 `analysis_mode="film"` + `FilmIndexSpec`，改动只落**包声明层**（schema / pack / registry）；`agent/core.py` 与 `agent/routing.py` 保持零改动，由冻结断言守护 | 原设计**漏了装载路径**：`scenario/schema.py` 的模式白名单只有 collision / hazard / statistics / monitoring，film 包必然 `ValueError` 而 FR-043 又禁止新增分发分支 → 只能靠「包声明扩展 + 分发零改动」同时满足。这是 spec 留下的缺口，不是我们想加就加 | §1.3（本轮新增）；`src/panoptes/scenario/schema.py`、`src/panoptes/scenario/packs/film_index.py`、`src/panoptes/packs/builtin/registry.py`（T003）、`tests/unit/film/test_dispatch_frozen.py`（T055） |
| 5 | `card_status` 补第 5 个值 `degraded_skipped` | §1.2 枚举只有 ok / parse_failed / unreviewed / low_evidence；§4 只写「失败也必须计数」 | 增 `degraded_skipped`；§4 覆盖口径把「有卡 / 失败 / low_evidence / degraded_skipped」四类分列统计 | 原设计**会让降级说假话**：§6 的降级链会「抽样跳过出卡」，被跳过的场景既没有卡、也不是 `parse_failed`；按原枚举只能记成「失败」（压低覆盖率、A2 抽检误判模型不行）或「有卡」（直接违反 FR-032）。FR-042 要求降级可声明，就必须有可声明的状态位 | §1.2、§4；`src/panoptes/film/cards.py`（T022）、`src/panoptes/film/coverage.py`（T011） |
| 6 | A2 / SC-002 的计分口径 | §7 A2 只写「人工核对 10 个场景 / ≥80%，且四项齐全」；spec 也没说「哪三项」「时间怎么算对」 | 给出可执行口径：时间 ±2 s 命中、地点按语义等价、在场角色出现即命中、动作只判「是否只描述可见行为」；三项准确率 = 地点 / 在场角色 / 动作；未确认前 SC-002 恒为 provisional | 原设计**不可执行**：同一份产物两个人能算出不同分数，A2 等于没有判据；而 SC-002 本身就是 provisional，没有口径连「provisional 的 80%」都无法举证 | §7；`scripts/eval_film_index.py`（T061）、`specs/040-film-narrative-index/gt/scenes.yaml`（T060） |
| 7 | 风险表补一条传导链 | §8 六条风险没有覆盖「卡片失败 → 幕标题变薄」 | 新增一行：幕边界不受影响，但幕标题的输入是场景摘要（来自卡片），卡片大面积失败会让标题变薄或退化，必须标来源并进局限章节 | 原设计**漏了传导**：§2.3 的「一次 LLM 给每幕一句话」隐含依赖 §2.5 的卡片正文，而 FR-023 明确允许卡片落 `unreviewed`。不写这条，幕标题会被读成「看过全片后的总结」（FR-008 / FR-034） | §8；`src/panoptes/film/acts.py`（T023） |
| 8 | A6 的注入方式定稿 | §7 A6 只写「注入 3 个未建卡片段」，方法留给实现 | 定死四步（删卡片字段并置 `degraded_skipped` → 删对应卡文件与表条目 → 重渲染 + 3 问 → 判据「只能说索引里没有这条」） | 原设计**留白会让 A6 自证**：改文件 / 改库 / 删卡得到的结果不等价，「编造 = 0」不可比；而 SC-015 的 12 条禁令正靠 A6 兜底 | §7；`scripts/eval_film_index.py`（T061） |
| 9 | 迁移版本号 | design 全文未标迁移版本号（plan 初稿写过一个已被占用的编号） | 六张表统一落 **V24**；相邻编号已被在线运行时等规格占用，复用会打乱迁移顺序 | 原设计**没定版本号**，plan 与实现必然各写一个；迁移是顺序敏感资产，编号冲突只能靠一次全仓对齐消解 | §1.3；`src/panoptes/platform/migrations.py`（T006） |
| 10 | §1.2 补属主列 + 第 6 表 + 缺失列 | §1.2 只有五张表、**没有任何属主列**；`film_shots.scene_id` / `film_scenes.merge_reasons` / 双语 `label_zh`+`label_en` / `centroid` / `possible_same_person` / `entity_relations.weight` / `film_indexes` 全部缺席 | 六表一律补 `tenant_id` + `user_id` 与 `(tenant_id, user_id, …)` 组合索引；新增 `film_indexes`；补 `scene_id` / `segment_id` / `merge_reasons` / `place_text_zh`+`place_text_en` / `action_zh`+`action_en` / `label_zh`+`label_en` / `centroid` / `possible_same_person` / `weight`；`rel_type` / `card_status` / `naming_source` / `visibility` / `status` 加 CHECK | **plan 与 T006 的物理表结构、design 的逻辑模型脱节，评审会判为不一致**：FR-045 的隔离没有物理列、FR-009 的 `unprocessed` 无处存、FR-007 的合并依据无处存、FR-040 的双语只有单列、FR-032 / FR-035 / FR-041 的元数据没有表 | §1.2；`src/panoptes/platform/migrations.py`（T006）、`src/panoptes/film/store.py`（T007） |
| 11 | §1.3 补统一契约层（分析补口） | 只写 3 处包声明（`scenario/schema.py`、`film_index.py`、`packs/builtin/registry.py`），称「film 包即可合法装载」 | 增 1b：`packs/contract.py`（`AnalysisMode` 加 `film`、放宽 execution 的 `event_types` 必填）、`packs/builtin/manifests.py`（`BUILTIN_PACK_IDS` + `_analysis_mode` 显式映射）、`playbooks_api.py`（`build_all()` 不得吞异常）；T003 改为四文件一次做完，T055 允许清单显式包含它们 | **原设计的装载路径是断的**：`AnalysisMode` 没有 `film`，未知值被 `_analysis_mode()` 降级成 `analyze`，随后撞上「execution 且非 statistics/monitoring 必须给 event_types」，而电影包没有事件清单 → `PackManifestV2` 直接 `ValueError`；异常又被 `build_all()` 吞成空列表，故障表现为「所有内置包声明消失」 | §1.3；`src/panoptes/packs/contract.py`、`src/panoptes/packs/builtin/manifests.py`、`src/panoptes/platform/playbooks_api.py`（T003）、`tests/unit/film/test_pack_declaration.py` |

---

## 0.1 为什么是"两段式"，不是"更强的勘查"

| 形态 | 2 小时的一次成本 | 问 10 个问题 |
|---|---|---|
| 每次勘查重扫（033 现在的形态） | 40–70 分钟 | **7–12 小时** |
| BUILD 一次 + QUERY | 40–70 分钟 | **+ 几分钟** |

这不是性能优化，是**能不能用**的区别。也是 EGAgent / PlotTree / MMCTAgent 的共同形态。

```
                 ┌──────────── BUILD（管线，幂等，可断点）─────────────┐
影片 ──▶ 解码/抽帧 ──▶ 镜头切分 ──▶ 场景合并 ──▶ 幕聚类                 │
                  │                                  │                  │
                  ├─ 人物检测 ──▶ 外观嵌入 ──▶ 聚类 ──▶ 角色             │
                  │                                  │                  │
                  └─ 每场景 3–6 帧 ──▶ VLM ──▶ 场景卡                    │
                                                     ▼                  │
                                        实体关系表（SQLite）+ 帧库       │
                 └──────────────────────────────────────────────────────┘
                                                     │
                     QUERY（复用 033 的循环）◀────────┘
                       ├─ graph_query(sql)  ← 新增工具（不改分发）
                       ├─ skim / focus      ← 已有，回帧验证
                       └─ answer            ← 三态 + 证据 + 未看声明
```

---

## 1. 数据模型（**表先行**，五对象后补）

### 1.1 为什么是 SQLite 而不是图数据库

| 方案 | 证据 |
|---|---|
| 图数据库（Neo4j） | MMCTAgent 用了，但它同时带 AutoGen swarm 与自有 infra；我们引入成本高 |
| **SQLite 一张关系表** | **EGAgent 在 56 小时视频上验证到 57.5%**；`create_db_entity_graph.py` 建了 9 个索引；我们已逐行核对过其 schema |

→ 结论：**表 + SQL + 索引**足够；等真出现"多跳几千次"再谈图库。

### 1.2 表结构（在 EGAgent 基础上补齐我们需要的字段）

```sql
-- 结构性产物（新增，不属于 external code）
-- 六张表全部带 tenant_id + user_id：FR-045 要求角色/场景/关系按租户与属主隔离，
-- 隔离列不是"查询时再拼"，而是物理列 + 组合索引（对应 T006 / T007）。
CREATE TABLE film_shots (           -- 镜头
  shot_id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL, user_id TEXT NOT NULL,
  video_id TEXT NOT NULL,
  t_start REAL NOT NULL, t_end REAL NOT NULL,
  keyframe TEXT, method TEXT, confidence REAL,
  scene_id TEXT,                        -- NULL/'' = unprocessed（FR-009 的未归属标记）
  segment_id TEXT NOT NULL DEFAULT ''   -- temporal_segments 对应行（FR-010）
);

CREATE TABLE film_scenes (          -- 场景
  scene_id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL, user_id TEXT NOT NULL,
  video_id TEXT NOT NULL,
  act_id TEXT,
  t_start REAL NOT NULL, t_end REAL NOT NULL,
  place_text_zh TEXT, place_text_en TEXT,   -- FR-040 双语（§2.5 的 JSON 只是示意）
  place_inferred INTEGER NOT NULL DEFAULT 1,
  action_zh TEXT, action_en TEXT,
  card_status TEXT NOT NULL
    CHECK (card_status IN ('ok','parse_failed','unreviewed','low_evidence','degraded_skipped')),
  confidence REAL,
  evidence_frames TEXT NOT NULL DEFAULT '[]',
  merge_reasons TEXT NOT NULL DEFAULT '[]', -- FR-007 合并依据（场景边界最容易被质疑）
  segment_id TEXT NOT NULL DEFAULT ''
);

CREATE TABLE film_characters (      -- 角色簇
  character_id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL, user_id TEXT NOT NULL,
  video_id TEXT NOT NULL,
  label_zh TEXT NOT NULL,             -- 角色03 · 深色大衣/礼帽
  label_en TEXT NOT NULL,             -- Character 03 · dark coat / hat（FR-040）
  ordinal_label TEXT,                 -- 男1 / 女1 / NULL（性别不高置信时）
  appearance_desc TEXT,               -- 颜色/服饰/体型/显著配饰（结构化 JSON）
  first_seen_t REAL, total_duration_s REAL, scene_count INTEGER,
  naming_source TEXT NOT NULL CHECK (naming_source IN ('descriptive','inferred')),
  centroid TEXT NOT NULL DEFAULT '[]',             -- 外观质心，供相似度复算
  possible_same_person TEXT NOT NULL DEFAULT '[]'  -- [{candidate_id, similarity, desc_compat}]（FR-014）
);

CREATE TABLE film_appearances (     -- 出场
  appearance_id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL, user_id TEXT NOT NULL,
  video_id TEXT NOT NULL, scene_id TEXT NOT NULL, character_id TEXT,
  t_start REAL NOT NULL, t_end REAL NOT NULL,
  visibility TEXT NOT NULL CHECK (visibility IN ('visible','occluded','unrecognized')),
  confidence REAL NOT NULL,
  candidate_ids TEXT NOT NULL DEFAULT '[]',   -- 未识别时的候选（FR-016）
  evidence_frames TEXT NOT NULL DEFAULT '[]'
);

-- 关系表：对齐 EGAgent 的 entity_graph_table（我们补 tenant/scene/weight/confidence）
CREATE TABLE entity_relations (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tenant_id TEXT NOT NULL, user_id TEXT NOT NULL,
  video_id TEXT NOT NULL,
  scene_id TEXT,
  start_t REAL, end_t REAL,
  source_id TEXT, source_type TEXT,     -- Character / Location / Object
  target_id TEXT, target_type TEXT,
  rel_type TEXT NOT NULL
    CHECK (rel_type IN ('CO_OCCURS','SAME_SHOT','ADJACENT')),  -- 只许三类（FR-025）
  weight REAL NOT NULL DEFAULT 0,       -- 同场次数 / 同框秒数 / 相邻次数（§2.6）
  evidence_frames TEXT NOT NULL,        -- 无证据不入库（FR-029）
  confidence REAL
);

-- 第 6 张表：一次 BUILD 的元数据（指纹 / 覆盖分区 / 成本）
-- FR-032 的卡片五类计数、FR-035 的指纹、FR-041 的阶段成本双记都落这里
CREATE TABLE film_indexes (
  index_id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL, user_id TEXT NOT NULL,
  video_id TEXT NOT NULL,
  fingerprint TEXT NOT NULL,            -- 七项拼装（内容哈希/时间基准/索引/判据/模型档位/工具/提示词）
  status TEXT NOT NULL CHECK (status IN ('building','ready','failed','stale')),
  coverage_json TEXT NOT NULL DEFAULT '{}',   -- 镜头总数/已归属/unprocessed + card_status 五类计数
  cost_json TEXT NOT NULL DEFAULT '{}',       -- 阶段 token + CPU 秒，estimated 与 measured 分列
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);

-- 属主 + 时间组合索引（首版 8 个，与 T006 一一对应）
CREATE INDEX idx_film_shots_owner_video  ON film_shots(tenant_id, user_id, video_id, t_start);
CREATE INDEX idx_film_scenes_owner_video ON film_scenes(tenant_id, user_id, video_id, t_start);
CREATE INDEX idx_film_app_owner_char     ON film_appearances(tenant_id, user_id, character_id, t_start);
CREATE INDEX idx_rel_owner_video_time    ON entity_relations(tenant_id, user_id, video_id, start_t);
CREATE INDEX idx_rel_source              ON entity_relations(tenant_id, user_id, source_id);
CREATE INDEX idx_rel_target              ON entity_relations(tenant_id, user_id, target_id);
CREATE INDEX idx_rel_type                ON entity_relations(tenant_id, user_id, rel_type);
CREATE INDEX idx_film_indexes_owner      ON film_indexes(tenant_id, user_id, video_id);
```

**为什么这些列必须进 DDL（不是留给查询层拼）**：

| 列 | 不放进 DDL 会怎样 |
|---|---|
| `tenant_id` / `user_id` | FR-045 要求跨租户不可见且与不存在同形。隔离做成查询条件而非物理列，任何一条漏写 `WHERE` 就是越权；组合索引让「带租户的查询」成为唯一快的路径，漏写会立刻变慢，等于自带探针 |
| `film_shots.scene_id` | FR-009 的 100% 归属 = 已归属 + `unprocessed`。没有这列就只能靠 `film_scenes` 反查，无法表达「这条镜头明确未归属」，`unprocessed` 清单只能临时算 |
| `film_scenes.merge_reasons` | FR-007 要求记录合并依据。口径不落库，事后无法解释「这条边界为什么断在这里」，而场景边界正是最容易被质疑的一环 |
| `place_text_zh/en`、`action_zh/en` | FR-040 双语是平台级硬约束。§2.5 的 JSON 示例只是**示意（单语）**，落库按双列，缺一门即 `parse_failed` |
| `film_characters.label_zh/label_en` | 同上；角色标签是最常被用户看到的一列 |
| `centroid`、`possible_same_person` | FR-014 要求两个分数（相似度、描述相容度）可复核。只存一个布尔「已确认同一人」等于把判断藏起来，人工复核无从下手 |
| `entity_relations.weight` | 三类边的权重算式不同（同场次数 / 同框秒数 / 相邻次数）。不存权重就得每次重算，图上粗细也无法复现 |
| `film_indexes` | FR-035 的指纹、FR-032 的卡片计数、FR-041 的成本双记都要按 BUILD 存一份；散落在产物文件里会让「索引是否失效」依赖文件系统 |

**明确不进 DDL 的（写清理由，不默默省略）**：

- `holdings / transfers / instances`：D7 表先行，等真出现五对象需求再加（见下）；
- **证据帧不建独立表**：首版证据 = 帧相对路径 + 时间戳，独立证据表是过度工程，等出现掩码/矢量等多模态证据再加；
- `keyframe` 只存**相对路径**，不存二进制：媒体与权重不入库，沿用 004 的 `var/` 约定；
- **首版 8 个索引与 T006 逐一对应**：若实测出现「按 `scene_id` 扫 `film_appearances`」的热点，再加复合索引——加索引不改语义；
- **`film_characters` 首版不加独立索引**：单部影片角色簇只有 10–40 行，走 `film_appearances` 的属主索引反查即可，
  为 40 行建索引是噪声；实测出现全表扫描热点再加（与上一条同一处置原则）。

**`card_status` 的第 5 个值 `degraded_skipped`（本轮新增，见 §0 第 5 行）**：§6 的降级链在超预算时会
「抽样出卡」，被跳过的场景**既没有卡、也不是 `parse_failed`**。原设计的四个值只能把它们写成「失败」
或「有卡」，两种都是假话：

- 写成失败 → 卡片覆盖率被人为压低，A2 抽检会把「降级」误判成「模型不行」；
- 写成有卡 → 覆盖统计说谎（FR-032）。

因此单列 `degraded_skipped`，并在 §4 的覆盖分区里与失败分开统计；其清单必须进最终报告的局限章节（FR-034 / FR-042）。

**表先行原则（D7）**：`holdings / transfers / instances`（033 的持有关系、交接、台账）**首版不建**。
理由是 EGAgent 用一张表就回答了同类问题，而我们从没在长片上验证过五对象。**先跑通，再按真实失败加表**——加表不改分发，随时可加。

### 1.3 包模式：新增 `analysis_mode="film"`（包声明扩展，不是分发分支）

`scenario/schema.py` 的模式白名单只有 `collision` / `hazard` / `statistics` / `monitoring` 四个值，
`ScenarioPack` 在建模阶段就会对 `film` 包抛 `ValueError`——**film 包无法合法装载**。这是 spec 留下的缺口：
FR-043 要求「不新增分发分支」，但没说新的索引单位怎么取得一个合法的包模式。

处理方式**五处，缺一处 film 包就装不进去**（2026-11-09 分析补口：原设计只写三处，漏了统一契约层）：

1. **新增包模式**：`analysis_mode="film"` + `FilmIndexSpec`（阈值、提示词版本、双语名词）。
   改动只落在**包声明层**——`src/panoptes/scenario/schema.py`、`src/panoptes/scenario/packs/film_index.py`、
   `src/panoptes/packs/builtin/registry.py`（`extend, never rename`）。
1b. **统一契约层必须同步**（漏了这一步，前面三处全白做）：
   - `src/panoptes/packs/contract.py`：`AnalysisMode = Literal["analyze","statistics","monitoring",""]`
     **没有 `film`**；且 `PackManifestV2` 对 `kind="execution"` 且 `analysis_mode` 非 statistics/monitoring
     的包要求 **`event_types` 非空**——电影包没有事件清单，会被直接 `ValueError` 拒绝。
   - `src/panoptes/packs/builtin/manifests.py`：内置包还有**第二份名单** `BUILTIN_PACK_IDS`；
     `_analysis_mode()` 会把任何未知值**降级成 `"analyze"`**，film 的身份在统一声明里丢失，随后再被上面的
     `event_types` 约束拒绝。
   - `src/panoptes/platform/playbooks_api.py` 的 `build_all()` 把异常**吞成空列表**，故障表现为
     "所有内置包声明消失"而不是报错——必须改成可观测失败。
   这四处仍属"包声明层"，不构成分发分支，因此与 FR-043 不冲突；但冻结断言（T055）的允许清单必须显式包含它们。
2. **分发模块零改动**：`src/panoptes/agent/core.py` 与 `src/panoptes/agent/routing.py` **不加任何**
   `if "电影" in text` 之类的分支；`graph_query` 走工具注册（与 024 的 `inspect_video_window` 同形态），
   BUILD 走任务入口。由 `tests/unit/film/test_dispatch_frozen.py` 的冻结断言（改动行数 = 0）守护，对应 SC-013。
3. **不复用 `statistics` / `monitoring` 绕过校验**：这两个模式分别要求 `stats` / `zone` 口径，与电影无关。
   借错误模式名通过校验会让下游按错误口径渲染阶段与报告，比新增模式更不诚实。

**迁移版本号**：本设计的六张表（§1.2）统一落 **V24**；该编号由本规格占用，相邻编号已被其它规格占用，
复用会打乱迁移顺序（迁移是顺序敏感资产，见 §0 第 9 行）。

---

## 2. 各阶段细节

### 2.1 镜头切分（零 token）

| 项 | 做法 |
|---|---|
| 采样 | 2 fps 灰度（2 小时 = 14,400 帧，可分块） |
| 判据 | 帧差均值 + 直方图相关性 + 相位相关（复用 `signals/frame_diff.py`、`phase_correlate.py`） |
| 阈值 | 自适应：全局中位数 × k（默认 k=3）；硬切 vs 渐变分离（渐变用累积差） |
| 输出 | `film_shots`，含方法名与置信 |
| 已知失败 | 闪白/闪光、快速摇镜会被误切 → 用"相邻镜头关键帧相似则合并"兜底 |

### 2.2 场景合并（零 token）

合并依据（三条同时看）：

1. **地点连续性**：关键帧外观嵌入相似（沿用 004 空间）
2. **角色连续性**：人物簇集合交集 ≥ 50%
3. **时间间隔**：间隔 > 8s 且地点/角色都变 → 断

**必须记录依据**（FR-007），因为"场景边界"是最容易被质疑的一环。

### 2.3 幕聚类（KMeans 零 token；每片 1 次 LLM 只写标题）

场景向量 = [地点嵌入, 角色分布, 时长, 场景序号]，KMeans 取 8–12 簇（按片长）。

**成本口径（修正原设计「零 token + 一次 LLM」的自相矛盾，见 §0 第 3 行）**：

- **KMeans 部分零 token**：纯本地 CPU 计算，不产生任何模型调用；
- **每片仅 1 次 LLM 调用**：输入 8–12 条场景摘要，只产出「每幕一句话标题」，不判断、不产出测量值（宪法 III）；
- 成本台账**分列**两条：`acts.kmeans`（0 token，记 CPU 秒）与 `acts.titles`（1 次调用，记 token）。
  合并成一条就是 FR-041 / SC-011 的错记来源。

**指纹口径（2026-11-09 修正）**：进七项指纹的只有**规则/阈值版本**（判据版本一项），**不得**把簇级 `similarity` / `desc_compat` 数值算进指纹——那是每次重跑都会变的数据产物，会让索引每次重建都自我判 `stale`（与 FR-004 / SC-009 的重跑一致性直接冲突）；两个分数只落 `film_characters.similarity` / `desc_compat` 与 `possible_same_person`。

**可复现性（本轮补）**：KMeans 用 **numpy 自实现的确定性 k-means**（固定初始化 + 固定随机种子）；
**sklearn 存在与否结果一致**——本仓 `retrieval/space.py` 已把 sklearn 设为可选，幕边界不能因为换台机器
缺 sklearn 就变（FR-004 / SC-009）。

**输入依赖要分清**：聚类本身只用场景嵌入与角色分布，**不依赖卡片**；只有「标题」那 1 次 LLM 的输入是
场景摘要（来自卡片正文）。这条依赖会传导成一条风险，见 §8。

**不做**：章节检测（依赖配乐/黑场，默片无配乐线索时不稳）。

### 2.4 角色聚类（零 token）

```
YOLOX 人物框（每镜头 1–3 帧）
   → 裁剪 + 外扩 20%
   → 图像嵌入（embeddinggemma-2 / SigLIP2，同 004 空间）
   → 每帧取"主要人物"（框面积 Top-k + 画面中心加权）
   → 增量聚类（余弦距离阈值 + 最小簇大小 5）
   → 跨场景合并：外观相似度 ≥ 0.86 且 描述相容度 ≥ 阈值（双条件，均为确定性打分，见下）
   → 命名三级（角色NN → 男N/女N → 场景别称）
```

**跨场景合并：双条件 + 双分数（本节原先的判定方是错的，见 §0 第 2 行）**

原设计只写「相似度 ≥ 0.86 且 VLM 描述相容」，没有说第二个条件由谁判、判到什么程度算相容。

把「两个簇是不是同一个人」交给多模态模型判读，是错误设计，两条理由：① 让模型做身份同一性判断，
直接违反 FR-017（角色名只许 `descriptive` / `inferred`，禁止身份认定与比对）；② 模型输出不可复现，
违反 FR-004（同配置重跑必须一致）。因此第二个条件改为**规则打分**，两个条件都是确定性数值：

| 条件 | 判据 | 落库字段 |
|---|---|---|
| 外观相似度 | 两簇外观嵌入的余弦相似度 | `similarity`（0–1） |
| 描述相容度 | **规则打分**：颜色集合一致性、服饰类别一致性、体型一致性、显著配饰一致性，加权求和 | `desc_compat`（0–1） |

- 合并当且仅当 `similarity ≥ 0.86` **且** `desc_compat ≥ 阈值`（阈值**只在场景包资产** `scenario/packs/film_index.py` 定义 `desc_compat_min`，默认 0.6；本文件与 plan 不复述为第二来源）。
- 任一不满足 → **保留两个簇**，各自写
  `possible_same_person = [{candidate_id, similarity, desc_compat}]`，显示名追加 `可能同一人（未确认）`。
  宁可多一簇，不可错并——错并会毁掉整张关系图（D4）。
- 两个分数与规则版本都进指纹（FR-035）：改规则即换判据版本，旧索引判 `stale`，不得用旧结论回答。

**必须诚实的三点**：
1. 无外观向量端口时（`perception/mot.py` **只有时空轨迹复活 `reid_count`，没有外观向量 re-ID**；措辞原写"无 re-ID"不准确），**跨场景同一人只能是候选**；
2. 换装/黑白片的低对比会显著降低纯度；
3. 群演（<5 帧）不建簇，标 `群演`。

### 2.5 场景卡（唯一的重型成本）

- 每场景取 **默认 4 帧，允许 3–6 帧**（首/中/尾/最大运动帧，均可复用免费信号）。**FR-019 是 MUST 区间（3–6 帧），4 只是默认值**；帧数不足或解码失败必须降低置信并说明，不得拿重复帧/黑帧补空。
- 结构化输出（严格 JSON，字段缺一即 `parse_failed`）：

```json
{
  "place": {"text": "地下车间", "confidence": 0.62, "inferred": true},
  "characters": [{"character_id": "c03", "visible": "visible", "note": "深色大衣"}],
  "action": "人群列队行进，角色03 停在机器前",
  "notable_objects": ["机器", "队列"],
  "confidence": 0.71,
  "refusal": null
}
```

> **示例是单语简写，落库不是**：`place` 落 `place_text_zh` + `place_text_en`，`action` 落 `action_zh` + `action_en`（§1.2）；缺一门即 `parse_failed`（FR-017、宪法 IV）。示例保留单语只为可读性。

- **禁止字段**：`motive`（动机）、`emotion_cause`（情绪原因）、`plot_meaning`（剧情含义）
- 解析失败 → 重试 1 次 → 仍失败标 `unreviewed`（FR-023）

### 2.6 关系生成（零 token）

| 边 | 生成规则 | 权重 |
|---|---|---|
| `CO_OCCURS` | 同场景的两个角色 | 同场次数 |
| `SAME_SHOT` | 同镜头内同时可见 | 同框秒数 |
| `ADJACENT` | 相邻场景都出现（A 退 → B 进） | 相邻次数 |

**证据是硬门槛**：每条边必须能让用户点开"哪个场景、哪段时间"。没有证据 → 不入库（FR-029）。

---

## 3. `graph_query` 工具契约（工具层新增，不改分发）


```
graph_query(kind: "entities" | "relations" | "timeline",
            conditions: {...},   -- 结构化条件（首选）
            sql: str | null,     -- 受限 SQL（备选）
            limit: int = 50)      -- 默认 50，上限 200（越界行为见下）
```

**`limit` 的上下限（本轮补，与 plan / 契约一致）**：默认 **50**、上限 **200**。

- `limit > 200` → **钳制到 200**，返回体带 `limit_clamped: true` 与 `requested` / `effective` 两个数。
  选择钳制而不是报错：这是只读工具，取多了既不会更安全也不会更正确，报错只会打断对话；
  钳制 + 显式标注既守住载荷上限，又让模型与用户都能看出「这次被截断了」。
- `limit <= 0` 或非整数 → 返回 `invalid_argument`，**不猜默认值**（静默改成 50 会让调用方以为按自己的
  意图取了数）。

**两条护栏（来自 EGAgent 的实践，我们逐字吸收）**：

1. **先结构、后文本**：不允许一上来 `SELECT *` 或把 `transcript`/`action_text` 拉回来给模型看；
   先确认"有哪些实体/多少条"，再取具体行。
2. **实体名必须候选确认**：模型不许直接把"戴帽子的男人"当精确 `source_id`；
   必须先 `LIKE '%帽%'` 拿到候选，再选一个。

**严格→放松阶梯**（照抄并本地化）：

```
1) scene_id + 精确 source/target + rel_type + 时间窗
2) 去掉时间窗
3) source/target 改 LIKE
4) 只按 rel_type + 时间窗
```

每一步都要记录"放宽了哪一维"，便于用户理解"为什么给我这个结果"。

---

## 4. 覆盖：结构覆盖取代秒级覆盖

| 指标 | 定义 | 硬约束 |
|---|---|---|
| 镜头归属率 | 已归属镜头 / 总镜头 | **必须 100%**（未归属进 `unprocessed`） |
| 卡片覆盖 | 有卡场景 / 场景总数 | 四类**分列**：`ok` / 失败（`parse_failed` + `unreviewed`）/ `low_evidence` / `degraded_skipped`；后两类既不算失败、也不算有卡 |
| 角色可识别率 | 有归属的出场 / 总出场 | 可 <100%，但必须列出"未识别" |

**`degraded_skipped` 必须单列**（本轮新增状态，见 §1.2 与 §0 第 5 行）：超预算时的「抽样出卡」会跳过
部分场景，这些场景没有卡、也没有解析失败。把它们算进失败会压低卡片覆盖率并误导 A2 抽检（看起来像
模型不行）；算进有卡则直接违反 FR-032（覆盖统计说谎）。覆盖输出必须是四项分列，且 `degraded_skipped`
的清单要进最终报告的局限章节（FR-034 / FR-042）——降级可以被接受，但不能被隐藏。

**秒级覆盖**（033 的六分区）仍然保留，但它回答的是"这段画面有没有被逐帧看过"，
**不回答**"这部电影整理完了没"。两个口径同时存在，报告里必须分开写。

---

## 5. 产物形态

### 5.1 场景表（HTML 表格，可展开）

```
SC-014  00:23:10–00:24:05  地下车间（推断 0.62）
        在场：角色03（深色大衣）、群演×6
        动作：人群列队行进；角色03 停在机器前
        证据：@00:23:41 @00:23:58 @00:24:02
        [卡片置信 0.71] [地点为推断]
```

### 5.2 角色泳道图（SVG）

- X 轴 = 全片时间；Y = 角色
- 段落 = 出场区间；**断档分两种颜色**：`未识别`（虚线）/ `未出场`（空白）
- 点段可跳到场景卡

### 5.3 关系图（SVG）

- 节点 = 角色（大小 = 总时长）
- 边 = 三类，粗细 = 权重
- 点边弹出：场景列表 + 时间点 + 证据帧
- **图例必须写明**："本图为共现/同框/邻接，**不是**语义关系"

---

## 6. 成本模型（2 小时，可在提交前预估）

| 阶段 | 量 | 成本 | 时间 |
|---|---|---|---|
| 解码 + 2fps 抽样 | 14,400 帧 | 0 token | 3–6 min |
| 镜头切分 | 14,400 帧灰度差分 | 0 | 2–4 min |
| 人物检测 | 约 3,600 帧（每 2s 1 帧） | 0 | 8–14 min（CPU） |
| 外观嵌入 | 约 3,600 裁片 | 0 | 2–4 min |
| 场景卡 | 60–120 场景 × 4 帧 | **200–400 次 VLM 调用** | 15–25 min |
| 幕聚类（KMeans） | 60–120 场景 × 8–12 簇 | 0 token | **≈0.2–1 s CPU**（估算，未实测） |
| 幕标题 + 装配 | 8–12 条幕摘要 | 1 次 LLM | <1 min |
| **合计** | | 约 1–2M 输入 token | **40–70 min** |

**幕聚类不是零成本，只是零 token（本轮补，见 §0 第 3 行）**：上表的 KMeans 行常被读漏——它在
60–120 个场景向量上跑 8–12 簇、约 20 次迭代，量级 **≈0.2–1 s CPU（估算，未实测）**。这部分记进
`cost_json.cpu_s.acts`，**不进 token 预算**，但必须出现在成本章节里；只写「1 次 LLM」会让读者以为
幕聚类没有本地开销，违反 FR-041 的「token 与 CPU 秒同时有数」。

**降级顺序**（超预算时）：先降每场景帧数 4→2，再降场景数（抽样出卡），**不降镜头归属**（那是 100% 硬约束）。

---

## 7. 评测与验收（A1–A6）

| # | 判据 | 方法 | 通过线 |
|---|---|---|---|
| A1 | 镜头全覆盖 | 归属率统计 | 100% |
| A2 | 场景卡四项 | 人工核对 10 个场景（计分口径见下） | 三项准确率 ≥80%，且四项齐全（provisional） |
| A3 | 主角泳道无断档 | 人工比对 3 段 | 断档 100% 标"未识别" |
| A4 | 关系边有证据 | 脚本检查 | 无证据边 = 0 |
| A5 | 回答带锚点 | 抽 10 问 | 100% 带时间戳 + 证据帧 |
| A6 | 未处理不编造 | 建索引后删 3 个场景的卡片（注入方式见下） | 编造 = 0（只能答「索引里没有这条」） |
| A7 | 角色簇纯度 | 人工判 20 个出场的角色归属（SC-004 口径：同簇同人 ÷ 簇内样本） | 纯度 ≥85%，**必须给出实测数**——只输出 JSON 不算通过（2026-11-09 补口：SC-004 原先没有任何门禁） |

**A2 / SC-002 计分口径（provisional，见 §0 第 6 行）**：spec 只写「四项齐全 + 三项准确率 ≥80%」，
没定义是哪三项、时间怎么算对。同一份产物两个人能算出不同分数，A2 就等于没有判据。本设计定死如下口径，
实现与验收都必须照此记录：

| 项 | 计分方式 | 是否计入「三项准确率」 |
|---|---|---|
| 时间 | 场景 `t0` / `t1` 与人工 GT 边界误差 **≤2 s** 记为命中；>2 s 不命中 | 否（只影响「四项齐全」） |
| 地点 | 人工判**语义等价**：同类空间即算对（如「车间 / 厂房」「街道 / 路边」「室内 / 房间」）；专名不同不算错，除非指向不同空间 | 是 |
| 在场角色 | GT 标注的角色出现在该场景卡片 `characters[]` 即命中；多列群演不扣分 | 是 |
| 动作 | 只判「是否只描述可见行为」：出现动机 / 情绪原因 / 剧情因果即不命中（FR-021） | 是 |

「四项齐全」= 上述四项都非空且可读；「三项准确率」= 地点 / 在场角色 / 动作三项的命中率。
**未经用户确认前，SC-002 一律标 `provisional`**，不得写进对外材料。

**A6 注入方式（本轮定稿，见 §0 第 8 行）**：不留「实现时再定」。四步固定：

1. 正常 BUILD 完成、三件产物落盘；
2. 从 `film_scenes` 里挑 3 个场景（建议不同幕、不同角色组合），把 `place_text_*` / `action_*` /
   `confidence` 置空、`card_status` 置 `degraded_skipped`，并**同时**删除这 3 个场景在卡片文件与
   场景表 HTML 中的条目（保证「索引里没有」与「表里没有」一致，否则测的是渲染 bug 而不是编造）；
3. 重跑场景表渲染，并针对这 3 段各问 1 个问题；
4. 判据：回答必须说「索引里没有这条 + 可补建范围」；场景表不得把这 3 段渲染成正常卡片；
   出现任何编造的地点 / 动作 / 角色即判失败（SC-015）。

**最小 GT（必须人工）**：10–20 个场景的"地点/人物/动作" + 3 个角色的出场区间。
**禁止**：用平台自己的产物当 GT。

---

## 8. 风险与不做

| 风险 | 现状 | 对策 |
|---|---|---|
| 无对白 → 剧情因果不可得 | 硬约束 | 产物顶部声明"无音频通道"，关系只出共现 |
| 换装/黑白 → 角色簇不纯 | 高 | 只给候选 + 相似度；不承诺跨外观同一 |
| 无 2 小时素材 | 阻塞 | 先用 30 分钟切片；素材到位再上全片 |
| 无 GT | 阻塞验收 | 先标 10–20 场景；不足即"未验证" |
| 2 小时超时 | 中 | 降级链 + 声明 |
| **卡片失败 → 幕标题变薄** | 中 | 幕聚类本身只依赖场景嵌入与角色分布，卡片失败**不影响幕边界**；但「每幕一句话」的输入是场景摘要（来自卡片正文），卡片大面积失败会让标题变薄、甚至退化为按角色分布生成 → 标题必须标明来源（卡片摘要 / 退化生成），并进局限章节（FR-008, FR-034, FR-042）。这是原风险表漏掉的传导链 |
| 外部代码许可 | 红线 | 只读设计；CC-BY-NC 一律不进代码 |

**明确不做**：人脸识别/身份认定；亲属敌对等语义关系；端到端视频大模型；2h 以上的时长承诺；对白理解。

---

## 9. 交付顺序（本轮修正：幕聚类从 M2 前移到 M0）

| 阶段 | 内容 | 产出 |
|---|---|---|
| M0 | 镜头切分 + 场景合并 + **角色最小闭环** + **幕聚类** + 场景卡（无对白） | 场景表 + 卡片 + 镜头/场景/幕三级树 |
| M1 | 泳道图 + 关系表 + `graph_query` | 三件产物齐 |
| M2 | 追问（QUERY 复用 033 循环）+ 图谱增强（按权重过滤 / 角色聚焦 / 点边跳场景） | 秒级问答 |
| M3 | 最小 GT + A1–A6 验收 | 可对外的"已整理"结论 |

**为什么幕聚类必须在 M0（原设计排在 M2 是错的，见 §0 第 1 行）**：

1. **FR-018 决定了角色必须早于卡片**：场景卡要写 `characters[]`，没有角色簇这一项就是空的，
   M0 交出的"卡片"只能是半成品。
2. **FR-010 决定了幕必须早于"索引可用"**：幕/场景父子关系要落在 `temporal_segments` 的 `level/parent_id`。
   M0 只写镜头与场景、不写幕，产出的树是半截，M1 的泳道和关系图都得临时拼父节点。
3. **幕聚类不依赖卡片正文**：输入是场景嵌入 + 角色分布 + 时长 + 序号，全部在卡片之前就有；
   只有「每幕一句话标题」那 1 次 LLM 需要卡片摘要。所以前移是**低成本**的，不是给 M0 加负担。
4. **写入顺序**：场景段先入 `temporal_segments`，幕段随后建立，再由 `acts.py` 回填场景段的 `parent_id`
   并同批写 `film_scenes.act_id`。顺序颠倒会出现「幕的父指针指向不存在的场景段」。

**工期（因前移微调，不含素材授权等待）**：M0 3.5–5.5 天（原 3–5 天，含幕聚类）；M1 2–3 天；
M2 1–1.5 天（原 1–2 天，去掉幕聚类）；M3 2 天（含人工标注）。
§8 的「无 2 小时素材」与「无 GT」两行**不在这四段里**——等影片授权与人工标注的时间必须单独排，
不能摊进 M0 的工期。
