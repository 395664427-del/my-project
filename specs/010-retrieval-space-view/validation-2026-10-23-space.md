# 验证记录 · 检索空间视图（2026-10-23）

**范围**：spec 010 全链路（投影构建 → 服务层 → 前端页）+ 本轮补充语料。
**环境**：本机 SQLite `var/platform.db`，EmbeddingGemma 2（`omni_v1`，768 维，MPS），
运行中的平台 `127.0.0.1:18898` 未重启。

## 1. 交付

| 层 | 文件 |
|---|---|
| 存储 | `migrations.py` V5：`space_projections`（`tenant_id + user_id + profile_id` 唯一） |
| 数据面 | `src/panoptes/retrieval/space.py`：`build / save / load / view / score / attach_vectors` |
| 门面 | `retrieval/service.py`：`space_view / space_query` |
| API | `GET /api/index/space`、`POST /api/search/space` |
| 离线构建 | `scripts/build_space_projection.py` |
| 语料导入 | `scripts/import_local_videos.py`（离线登记 + 建索引，与上传接口同构） |
| 前端 | `web/space.html`、`web/app/views/space.js`、检索页入口、`api.js` 两个方法 |
| 抓取 | `scripts/fetch_commons_corpus.py` 新增 `GAP_QUERIES` 与 `--set gap` |

## 2. 语料补充（本轮）

按"人物 + 衣着 / 职业角色"缺口抓取 10 组查询，实际入库 19 段（Commons，逐条记入
`var/demo_corpus/SOURCES-bulk.md`，许可随文件页）：

| 场景 | 段数 |
|---|---|
| 宇航员 · astronaut | 3 |
| 太空行走 · spacewalk | 3 |
| 士兵 · soldiers | 3 |
| 时装模特 · fashion model | 3 |
| 消防员 · firefighter | 3 |
| 西部牛仔 · cowboy | 2 |
| 飞行员 · pilot | 2 |

库规模：视频 331 → 350；active 索引记录 4,916 → 5,182（属主 `t_4595…/u_aea0…` 5,157 条）。
`rodeo` / `nurses` / `cyclist` 三组没有通过标题与格式过滤的可用素材，未入库。

**效果（同一查询、同一编码器）**：

| 查询 | 补语料前 | 补语料后 |
|---|---|---|
| 宇航员 | 最高 0.475，top-1 建筑工地 | 最高 0.562，top-1 **宇航员 · astronaut**（t=4.5s），余量 0.120 |
| 西部牛仔 | 最高 0.600，top-1 瀑布 | 最高 0.600，top-1 **西部牛仔 · cowboy** |
| 红色毛衣女人 | 0.580，top-1 红毛衣（原本就有） | 0.584，未退化 |

## 3. 投影构建

```
.venv/bin/python scripts/build_space_projection.py --all --profile omni_v1
  t_4595…/u_aea0…  记录 5157  投影 5157  簇 12  algo pca64_tsne2_v1  抽样 否  -> proj_9b0b22_omni_v1_2ffc8ed2
  t_201d…/u_753b…  记录   25  投影   25  簇  2  algo pca64_tsne2_v1  抽样 否  -> proj_63e54d_omni_v1_5fddb456
```

同规模数据上实测：PCA 0.0 s、t-SNE 5.1 s（`pca64_tsne2_v1`，seed=7）。
投影按属主分别计算，跨属主不共享坐标（spec FR-010）。

## 4. 服务层验证（真实库）

```
space_view   status=ok  point_count=5157  3.94s（含 3.5s 模型加载）
space_query「红色毛衣女人」 1.35s  stats={max:0.58, p90:0.45, margin:0.13, count:5157}
space_query「宇航员」       1.25s  stats={max:0.56, p90:0.44, margin:0.12, count:5157}
space_query「西部牛仔」     1.27s  stats={max:0.60, p90:0.53, margin:0.07, count:5157}
```

- 逐记录余弦与检索同源：`hits[0]` 与空间标注指向同一批记录（标注直接取 `hits[].record_id`，
  由实现构造保证，不再依赖排序巧合）。
- 双次编码的代价在文本查询上约 0.1 s×2，仍在 SC-009 的 2 s 预算内。

## 5. 前端与门禁

- `python3 web/tools/smoke.py`：17 个页面（新增 `space.html`）全部渲染通过，
  **零控制台报错、双语无缺翻**，截图 22 张。
- `pytest tests/unit tests/contract -q`：全绿（1 skip）。
- `tests/unit/retrieval/test_space.py` 新增 9 项：投影点数、状态机（missing/stale）、
  属主隔离、打分排序与落位、无向量时不点亮、投影确定性、检索链路不引用投影（FR-011）。
- `tests/contract/test_space_v1.py` 新增 4 项 HTTP 契约：未登录 401、正文带 `tenant_id` → 400
  `tenant_in_body`、缺投影时 `GET /api/index/space` 返回 `status=missing` 且不含 `points`、
  `POST /api/search/space` 在缺投影时返回状态而不是空 `hits`。
- `ruff check src tests scripts`：通过。
- 平台已按 EG2 重启（`PID 35723`，端口 18898，无在跑任务）：`/api/index/space` 从 404 变为 401
  （路由已挂载、鉴权生效）。

## 6. 未验证 / 已知边界

1. **真实登录会话下的浏览器端到端**未覆盖：smoke 跑的是 dev 只读模式，`space.html` 走的是
   "非 api 模式"分支；HTTP 层由 `tests/contract/test_space_v1.py` 覆盖到鉴权与状态码，
   但"登录后看到 5,157 个点亮起来"这一段还没有自动化证据。
2. **浏览器端 5,157 点的首次渲染耗时**未单独测量；canvas 逐帧绘制，理论上远低于 1.5 s，
   但没有 Playwright + 真会话的测量数据。
3. **> 20,000 点的抽样路径**未在真实规模上跑过，只有代码路径与声明文案。
4. **视频查询点亮**未压测：该路径会抽帧两次（检索一次、空间打分一次），P95 目标仍按 004 的
   10 s 口径，但没有实测。
5. 投影重建目前是**手动**步骤：索引或编码器换代后接口返回 `status=stale` 与重建命令，
   不会自动触发（自动触发需要 worker 钩子，留给后续）。
6. 三维/原生视频向量/音频塔仍不在本特性范围内（spec Out of Scope）。

## 7. 复现

```bash
# 1) 建/刷新投影
.venv/bin/python scripts/build_space_projection.py --all --profile omni_v1

# 2) 起平台（EG2 作为 active 编码器）
PANOPTES_RETRIEVAL_EMBEDDER=embeddinggemma2 \
PANOPTES_RETRIEVAL_MODEL_DIR=var/models/embeddinggemma-2 \
.venv/bin/python -m panoptes.platform

# 3) 登录后打开 web/space.html，或直接看接口
curl -s http://127.0.0.1:18898/api/index/space -H 'Cookie: panoptes_session=…' | python3 -m json.tool | head
```

## 8. T027 / T039 / T040（2026-10-23 补齐）

### T027 真实登录会话的浏览器端到端

新增 `web/tools/smoke_space_live.py`：以真实会话 Cookie 打开运行中的 `web/space.html`，
断言底图点数、查询点亮读数、canvas 尺寸与控制台无报错。

```
底图读数 : 全景：5,157 个向量，12 个场景团。滚轮缩放，拖拽平移，双击复位。
点亮读数 : 宇航员 · 最高余弦 0.560 · 90 分位 0.440 · 余量 0.120 · 命中 7 条 · 点击标注可跳到该时刻
canvas   : {'w': 2148, 'h': 1240, 'cssW': 1072}
✔ 真实会话下的空间视图通过：底图有点、查询点亮、零控制台报错
```

### T039 规模路径

新增 `tests/integration/test_space_scale.py`：抽样分支用 120 条 / `max_points=50` 验证
（点数 40 = `ceil(120/3)`，抽样确定性可复现）；20,100 条的真实规模用例由
`PANOPTES_SLOW_TESTS=1` 控制，实测通过，耗时 11 s（含建库与 t-SNE）。

顺带修掉一处不诚实的统计：`build()` 原先把"取回的条数"当 `source_count`，取数上限一卡，
5,000 条的库会自称 2,000 条、抽样比例也是错的。改为先按 `generation + profile` 精确计数，
再按真实总数算步长（上界 `SCAN_CAP = 200,000`）。

### T040 视频查询时延与双次抽帧

实测（同一段 14 s 素材，3 次取中位数）：`space_query` 视频查询 **17.65 s**，而单独
`search()` 只要 8.87 s——多出来的一倍来自"抽帧 + 编码"执行两次。超 SC-009 的 10 s 口径。

两项优化：

1. `search(..., query_vectors=...)`：`space_query` 只编码一次并透传（research D8）；
2. `space.score()` 改用矩阵乘：原实现逐条 Python 余弦，5,157 × 16 帧约 3 s，改为
   `X @ Q.T` 后降到毫秒级。

结果：视频查询 **9.18 s**（−47.9%）、文本查询 **1.07 s**（原 1.27 s）。

### 本轮顺带修掉的两个显示缺陷

- **模态计数串位**：后端把 `content_type` 压成 3 个码（frame/event/report），前端按 4 类着色，
  导致图例显示"视频帧 4,884 / 分析关键帧 6 / 事件 267 / 报告段落 0"。改为构建时按
  `(source_type, content_type)` 落 5 个码（帧 / 分析关键帧 / 事件 / 报告段落 / 语音）。
- **簇标签变成黑条**：视图用了宿主可视化的 CSS 变量（`--card`/`--border`/`--popover`），
  产品设计体系里叫 `--surface`/`--line-2`/`--ink`。改为产品 token，并把样式收进
  `web/app/app.css` 的 `.space-view` 段。

### 当前时延口径

| 查询类型 | P95 目标（004 SC-009） | 实测中位数 |
|---|---|---|
| 文本 | ≤ 2 s | 1.07 s |
| 图像 | ≤ 2 s | 未单独测（与文本同一路径，多一次图像编码约 0.3 s） |
| 视频 | ≤ 10 s | 9.18 s |

视频查询的余量只有 0.8 s。检索侧（004）逐条 Python 余弦扫 4,823 帧本身就是主要成本，
空间视图已不再额外放大它（打分为毫秒级）。
