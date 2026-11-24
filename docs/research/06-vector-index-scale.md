# 06 · 向量索引扩展评估（056 T050 / FR-031）

**日期**: 2026-11-24 · **性质**: 评估报告，**不静默替换索引代际**。当前检索向量存 `index_vectors.vector_json`（TEXT），余弦在应用层扫描；本报告对照 pgvector 方案，给出口径/成本/迁移路径，供决策。**未做真实基准跑批处如实标 provisional。**

## 1. 现状（单一事实源）
- 存储：`index_vectors.vector_json`（TEXT，JSON 数组），代际 `omni_v1`（embeddinggemma-2，768 维）。
- 检索：应用层加载向量 → 余弦相似度 → 排序（`retrieval/search.py`，`clip_cosine_v1`/`rrf_fused_v2`）。
- 规模：库视频片段级向量；当前演示语料数百~数千条量级。
- 空间视图：`space.py` 离线 PCA/t-SNE 投影（仅展示，不参与评分）。

## 2. 候选方案对照
| 维度 | 现状 TEXT + 应用层余弦 | pgvector（PG 扩展） |
|---|---|---|
| 查询复杂度 | O(N) 全表加载+扫描 | IVFFlat/HNSW 近似最近邻，O(log N) 量级 |
| 内存 | 应用进程持有全量向量 | DB 侧索引，应用只取 top-k |
| 精度 | 精确余弦（无召回损失） | ANN 近似（需 ef_search/nprobe 调参，召回<100%） |
| 部署依赖 | 无（SQLite/PG 均可） | **仅 PG** + `CREATE EXTENSION vector`；SQLite 形态不可用 |
| 维度上限 | 无硬限 | vector 类型 ≤16000 维（768 维充裕） |
| 迁移成本 | — | 新列 `vector(768)` + 回填 + 索引构建 + 查询改写 + 双代际并存 |
| 华为 RDS 兼容 | 现状即可 | RDS PostgreSQL 需确认支持 pgvector 扩展（**待核实，U 槽**） |

## 3. 口径对照（FR-031 不静默替换）
- 余弦口径不变：`cosine = dot(a,b)/(|a||b|)`；pgvector `<=>` 是 cosine distance，`1 - (a<=>b)` 即余弦，**与现状同口径**。
- 若引入 ANN，**必须**声明召回近似（provisional），并保留精确余弦重排顶 k 的选项；不得把 ANN 分数当精确余弦宣称。
- 代际切换仍走 `scripts/reindex_library.py` 重建 + `eval_retrieval.py` 对照（沿用 004 纪律）。

## 4. 成本与触发条件（provisional，未真实基准）
- **当前规模（≤数千向量）**：应用层扫描延迟可接受，pgvector 收益不显著，**不建议现在迁移**（徒增 PG-only 依赖与 RDS 扩展不确定性）。
- **触发迁移阈值（建议）**：库向量 ≥ 5 万条，或检索 p95 延迟超目标，或内存占用成为瓶颈时，再评估 pgvector。
- 真实基准（N=1k/10k/100k 的查询延迟/召回/内存）**未跑**，标 provisional；迁移前必须补基准 + 独立 GT 召回对照。

## 5. 结论
- **v1 保持现状**（TEXT + 应用层精确余弦），零新依赖、SQLite/PG 双形态可用、华为 RDS 无扩展风险。
- pgvector 列为**后续可选演进**，触发条件与口径如上；引入须显式评审 + 基准 + 不静默替换代际（FR-031）。
- 本报告不构成"已支持向量扩展"的宣称。