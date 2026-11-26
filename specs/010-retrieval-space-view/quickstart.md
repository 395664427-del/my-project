# Quickstart: 检索空间视图

Phase 1 产物。按顺序执行即可验证从投影到界面的整条链路；每步给出可观察的结果。
契约细节见 [contracts/space-api.md](contracts/space-api.md)，字段与不变式见 [data-model.md](data-model.md)。

## 0. 前置

```bash
# 依赖齐全（torch / sentence-transformers / scikit-learn）
.venv/bin/python -c "import torch, sentence_transformers, sklearn; print('ok')"

# 编码器权重在位（缺失时构建仍可用 --profile 跳过，但点亮会 degraded）
ls var/models/embeddinggemma-2/model.safetensors

# 索引已有内容
sqlite3 var/platform.db "select count(*) from index_records where status='active';"
# 预期：> 0（本机当前 5,182）
```

## 1. 构建投影

```bash
# 只为所有属主构建（不加载模型，直接指定代际）
.venv/bin/python scripts/build_space_projection.py --all --profile omni_v1
```

预期输出（每个属主一行）：

```
  t_4595…/u_aea0…  记录 5157  投影 5157  簇 12  algo pca64_tsne2_v1  抽样 否  -> proj_9b0b22_omni_v1_2ffc8ed2
  t_201d…/u_753b…  记录   25  投影   25  簇  2  algo pca64_tsne2_v1  抽样 否  -> proj_63e54d_omni_v1_5fddb456
```

先干跑可以只看规模不动库：

```bash
.venv/bin/python scripts/build_space_projection.py --all --profile omni_v1 --dry-run
```

同规模实测耗时：PCA 0.0 s、t-SNE 5.1 s。

## 2. 起平台

```bash
PANOPTES_RETRIEVAL_EMBEDDER=embeddinggemma2 \
PANOPTES_RETRIEVAL_MODEL_DIR=var/models/embeddinggemma-2 \
.venv/bin/python -m panoptes.platform serve --port 18898
```

未登录访问新接口应得到 401（路由存在、鉴权生效）：

```bash
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:18898/api/index/space
# 预期：401
```

## 3. 看界面

登录后打开 `http://127.0.0.1:18898/web/space.html`（也可从「检索」页头部的「空间视图」进入，会带上当前查询）。

应看到：

1. 标题下方显示真实点数（如 `5,157 个已索引向量`），点云按内容类型着色，簇上有场景名；
2. 图例含「语音 0 · 音频塔未加载」这一行，而不是被省略；
3. 输入「宇航员」回车：点云左上角一团亮起，读数给出 `最高余弦 / 90 分位 / 余量`；
4. 输入本库没有的内容（如「深海潜水艇」）：整体几乎不亮，读数余量很小；
5. 点击最亮的标注：跳到 `library.html?id=…&t=…` 对应时刻；
6. 滚轮缩放、拖拽平移、双击复位；
7. 切到英文：标题、图例、读数、近似声明全部为英文，无残留中文。

## 4. 接口自检（需要会话 Cookie）

```bash
# 底图
curl -s http://127.0.0.1:18898/api/index/space -H 'Cookie: panoptes_session=…' \
  | python3 -c "import sys,json;d=json.load(sys.stdin);print(d['status'],d['projection']['point_count'],len(d['clusters']))"

# 查询点亮
curl -s -X POST http://127.0.0.1:18898/api/search/space \
  -H 'Cookie: panoptes_session=…' -H 'Content-Type: application/json' \
  -d '{"modality":"text","text":"宇航员","top_k":10}' \
  | python3 -c "import sys,json;d=json.load(sys.stdin);s=d['space'];print(s['stats']);print(d['hits'][0]['title'],d['hits'][0]['t_start'])"
```

预期 `stats` 形如 `{'max': 0.562, 'p90': 0.44, 'margin': 0.122, 'count': 5157}`，
`hits[0]` 是「宇航员 · astronaut」。

## 5. 自动化验证

```bash
pytest tests/unit/retrieval/test_space.py -q     # 投影 / 状态机 / 隔离 / 打分 / 门禁
pytest tests/contract/test_space_v1.py -q        # 401 / tenant_in_body / 缺投影状态
pytest tests/unit tests/contract -q              # 全量门禁
pytest tests/integration -q                      # 平台与存储集成
python3 web/tools/smoke.py                       # 17 页渲染 + 双语 + 零控制台报错
python3 web/tools/smoke_space_live.py --expect-points 5157   # 真实会话：底图有点、查询点亮
PANOPTES_SLOW_TESTS=1 pytest tests/integration/test_space_scale.py -q  # 20,100 条的抽样路径
ruff check src tests scripts
```

## 6. 故障对照

| 现象 | 判定 | 处理 |
|---|---|---|
| 页面显示「还没有投影快照」 | `projection_missing` | 跑第 1 步 |
| 页面显示「投影已过期」 | 索引或编码器换代，`generation_id` 不匹配 | 重新跑第 1 步 |
| 图例有 0 个语音点 | 音频塔未加载（按能力声明） | 属正常；加载音频塔才会有点 |
| 查询后读数带 `degraded` | 当前 profile 没有这批记录的向量（刚换型） | 用 `scripts/reindex_library.py` 重建向量后重跑第 1 步 |
| 点云只有寥寥几点 | 索引里内容很少 | 先入库视频或跑分析任务 |
| 接口 404 | 平台进程未重启到含该路由的版本 | 重启 `panoptes.platform serve` |

## 7. 验证依据

本机实测数据与未覆盖项见 [validation-2026-10-23-space.md](validation-2026-10-23-space.md)。
