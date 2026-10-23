# Implementation Plan: 检索空间视图

**Branch**: `010-retrieval-space-view` | **Date**: 2026-10-23 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/010-retrieval-space-view/spec.md`

## Summary

把已索引的 768 维向量离线投影到二维，在检索页提供一个可缩放的空间视图；用户选一条查询后，
与查询相近的片段按真实余弦点亮，二维位置只提供方向感、不参与排序。技术路径：离线
PCA(64)→t-SNE(2) 生成按属主隔离的投影快照并落库（`space_projections`），两个只读接口分别返回
点云与"检索结果 + 逐记录余弦"，前端用 canvas 渲染、按查询自身分布归一亮度。

**现状**：本计划对应的实现已完成并通过验证（见 [validation-2026-10-23-space.md](validation-2026-10-23-space.md)）；
本文件是 `$speckit-plan` 的正式产物，补全 Technical Context、宪法门禁与 Phase 0/1 设计文档。

## Technical Context

**Language/Version**: Python 3.13（后端与离线脚本）、ES2022（前端，零构建 ES 模块）

**Primary Dependencies**: FastAPI + Pydantic v2（API 与请求模型）、sentence-transformers 6.2 + torch 2.14（EmbeddingGemma 2）、
scikit-learn 1.9（PCA / t-SNE / KMeans，仅离线构建时使用）、无前端框架

**Storage**: SQLite（本机）/ PostgreSQL（部署）；新增 `space_projections` 表存投影快照（JSON 载荷）。
向量仍在 `index_vectors.vector_json`，本特性不引入 pgvector。

**Testing**: pytest（`tests/unit`、`tests/contract`、`tests/integration`）+ Playwright 页面自检 `web/tools/smoke.py`

**Target Platform**: 浏览器（桌面优先，支持 320px 窄屏与深浅色）+ FastAPI 服务端

**Project Type**: Web 应用（后端 `src/panoptes/` + 前端 `web/`）

**Performance Goals**: 本地库约 5,000 条时，底图首屏 P95 ≤ 1.5 s；查询点亮 P95 ≤ 2 s（spec FR-015 / SC-009）

**Constraints**: 投影坐标不得进入评分或排序；投影必须离线预计算并按（编码器代际, 索引代际）失效；
响应不得包含向量原文；单次构建内存峰值约 2 GB（5,000 × 768 float32 + PCA/t-SNE 中间量）

**Scale/Scope**: 当前语料 350 段视频 / 5,182 条向量（单属主 5,157 条）；单份快照上限 20,000 点，
超出走确定性抽样；每个属主一份投影

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| 原则 | 本特性的落点 | 结论 |
|---|---|---|
| **I 证据链优先** | 每个点携带 `record_id / video_id / t_start`；点击跳转 `library.html?id=&t=`，落点与索引记录时刻一致；空间视图不产出任何事件结论 | PASS |
| **II 免费信号先行** | 本特性不进入模型调用链；投影是离线特征计算，不替代也不跳过 L0/L4 | PASS（不适用，无新调用路径） |
| **III 通用模型优先** | 不新增感知模型；PCA/t-SNE/KMeans 是降维与聚类算法，不是检测模型，不涉及阶梯档位 | PASS |
| **IV 双语完备** | 视图全部可见字符串（标题/图例/状态/读数/近似声明/错误）中英双份，进 `registerDict`；烟测逐页切语言断言无缺翻 | PASS |
| **V 诚实降级** | 四种状态（missing / stale / 编码器无向量 / 索引为空）各有明确文案与原因；缺投影不画空图、过期不画旧图；亮度声明为显示归一 | PASS |
| **VI 对照组与回归** | 投影不参与评分（守卫测试断言检索链路不引用空间模块）；移除空间视图后检索输出不变（SC-009） | PASS |
| **VII 场景包边界** | 不含任何领域词汇或阈值；簇标签来自索引里的原视频名，不是领域分类 | PASS |
| **VIII 凭证与密钥** | 响应只含坐标、分数与记录标识；不含向量原文，不引入任何密钥读取路径 | PASS |

**Phase 0 后复核**：研究结论未改变任何门禁判断。"查询编码执行两次"最初记入复杂度追踪，
后由实测驱动改为透传复用（见 research.md D8），追踪项已关闭。

## Project Structure

### Documentation (this feature)

```text
specs/010-retrieval-space-view/
├── plan.md                       # 本文件
├── spec.md                       # 需求
├── research.md                   # Phase 0：10 项技术决策与备选
├── data-model.md                 # Phase 1：实体、不变量、状态机
├── quickstart.md                 # Phase 1：可执行的验证场景
├── contracts/space-api.md        # Phase 1：两个接口的请求/响应与不变式
├── tasks.md                      # Phase 2：任务分解
├── checklists/requirements.md    # 规格质量检查单
└── validation-2026-10-23-space.md  # 本机真实验证记录
```

### Source Code (repository root)

```text
src/panoptes/
├── platform/
│   ├── app.py                    # GET /api/index/space、POST /api/search/space
│   └── migrations.py             # V5：space_projections
└── retrieval/
    ├── space.py                  # 投影构建 / 落库 / 状态机 / 打分
    ├── service.py                # space_view() / space_query()
    └── search.py                 # query_vectors() 公开查询编码入口（复用，不改打分）

scripts/
├── build_space_projection.py     # 离线构建（--all / --tenant --user / --profile）
├── import_local_videos.py        # 语料离线登记（与上传接口同构）
└── fetch_commons_corpus.py       # 语料抓取（新增 GAP_QUERIES / --set gap）

web/
├── space.html                    # 检索页的第二视图
└── app/
    ├── api.js                    # getIndexSpace() / searchSpace()
    └── views/space.js            # canvas 点云、点亮、缩放平移、跳转

tests/
├── unit/retrieval/test_space.py        # 投影/状态机/隔离/打分/门禁（9 项）
└── contract/test_space_v1.py           # HTTP 鉴权/正文拒绝/缺投影状态（4 项）
```

**Structure Decision**: 沿用仓库既有的单仓双面结构（`src/panoptes` 后端 + `web` 零构建前端）。
空间视图属于检索子系统，数据面放在 `retrieval/space.py`，API 走 `platform/app.py` 既有模式，
前端作为检索页的独立页面（`space.html`）而非新一级导航，页壳高亮仍归 `search.html`。

## Design Decisions

### 为什么离线投影

5,000 条向量的 t-SNE 单次约 5 秒。放进请求路径必然违反 SC-009，且同一份索引反复算出的坐标
不稳定，用户会看到图在动。离线构建 + 按代际取用，代价是一次脚本运行，收益是"打开即出图"
与可复现坐标（固定 seed 与算法版本）。

### 为什么按属主投影

`index_records` 的可见性口径是 `tenant_id + user_id`。若做一张全租户公共底图，即使请求时
按属主过滤点位，点的数量与簇规模仍会泄露他人内容。因此每个属主一份快照，坐标只由该属主
可见的记录计算。

### 点亮语义

- 逐记录余弦与检索同源：同一编码器、同一 query prompt、同一 `index_vectors`。
- 显示亮度 = `(cos - p90) / max(0.06, max - p90)`，再做 `y^1.6` 压缩：分离度弱的查询整体偏暗，
  这是"缺口可见"（SC-004）的机制。
- 界面必须同时给原始 `max / p90 / margin`，亮度不得表述为概率（FR-007）。
- 查询落位 = 前 30 名的加权质心（权重 `(cos-0.35)^3`），标注为近似。

### 与检索列表的一致性

`POST /api/search/space` 内部调用同一次 `search()`，把结果原样返回（`hits`），另附 `space` 块；
前端标注直接取 `hits[].record_id`。因此"空间里标注的前 N 名"与"列表前 N 名"是同一份数据，
不靠排序巧合（SC-002）。

## Complexity Tracking

无宪法条款偏离，无新增模型、无新增依赖注入路径、无领域词汇进入平台层。

初版曾登记一项："查询编码在一次请求内执行两次"。2026-10-23 实测视频查询因此从 8.9 s
涨到 17.7 s（超过 SC-009 的 10 s 口径），已改为把 `query_vectors` 透传给 `search()`，
同一次请求只抽帧编码一次，视频查询回落到 9.2 s、文本查询 1.1 s。该登记项随之关闭。

## Phase 0 / Phase 1 产物

- Phase 0：[research.md](research.md)（10 项决策与备选）
- Phase 1：[data-model.md](data-model.md)、[contracts/space-api.md](contracts/space-api.md)、[quickstart.md](quickstart.md)

## Phase 2

任务分解见 [tasks.md](tasks.md)（T001–T040，全部完成）。
