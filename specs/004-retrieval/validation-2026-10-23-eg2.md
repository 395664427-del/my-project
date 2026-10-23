# 004 · EmbeddingGemma 2 接入验证（2026-10-23）

**范围**：把默认跨模态编码器从 SigLIP 2 base 224（int8 ONNX）换成 `google/embeddinggemma-2`，
完成权重落地、编码器实现、全量索引重建与前后质量对照。

**结论一句话**：EG2 已跑通、已全量索引、能力接口如实声明；但在当前 330 段语料上，
它的文搜图 top-1 **没有优于** SigLIP（0.65 vs 0.75，n=20，差异在噪声内），
且原始余弦分数**无法用单一阈值区分正确对与无匹配**。语料与属性级索引才是瓶颈，不是换模型。

---

## 1. 环境与权重

| 项 | 值 |
|---|---|
| 模型 | `google/embeddinggemma-2`，740M（文本 270M + 视觉 170M + 音频 300M），Apache-2.0 |
| 权重 | `var/models/embeddinggemma-2/model.safetensors`，1,488,915,288 B（1.49 GB） |
| 校验 | sha256 `197a32965d4b1105faf060417baa899e193fb73cd401f42ec9295234d5553d79`，与 HF LFS oid 一致 |
| 运行 | sentence-transformers 6.2.0 + torch 2.14.1，MPS（Apple M4 Pro，48 GB） |
| 精度 | float32（可选 bfloat16；fp16 在代码里直接拒绝） |
| 加载 | 3.4 s；文本查询约 0.7 s/条（冷启 2.2 s/3 条），图像约 0.42 s/帧 |
| 存储 | HF 缓存已迁至外置盘 HIKSEMI（`~/.cache/huggingface` 为符号链接）；权重放仓库内 `var/models/`，整体 gitignore |

模型仓库没有 ONNX 导出（只有 safetensors），所以走 PyTorch 而不是 ONNX Runtime。
`sentencepiece` 与 `torchvision` 是必需依赖（前者给 Gemma tokenizer，后者给视频/图像 processor）。

## 2. 索引重建

`scripts/reindex_library.py`，profile `omni_v1`：

| 项 | 结果 |
|---|---|
| 库视频 | 330 段全部成功（0 失败） |
| 帧向量 | 4,630（1 fps，320px） |
| 任务产物 | 85 个任务全部成功：279 个报告块 + 7 个事件 + 证据帧 |
| 总向量 | 4,916（`omni_v1`） |
| 旧代际 | SigLIP 4,110 条向量保留，可按 env 回滚 |
| 耗时 | 视频 1,695 s（≈28 min，5.1 s/段）；任务 458 s |

重建过程中修掉两个真实缺陷（都已提交）：

1. **图像批太大打爆 MPS**：一次喂 32 张（280 soft token/张）在 f32 下激活约 9 GB，
   60 张证据帧的任务必失败。改为固定 8 张/批。
2. **MPS 缓存分配器跨任务累积**：每批编码后主动 `torch.mps.empty_cache()`，
   否则跑到第 40 个任务后开始 OOM。修复后 85/85 全过。

## 3. 质量对照（同一批 24 条查询，中英各半 + 4 条无匹配）

### 3.1 全库口径

| profile | 帧 / 视频 | R@1 | R@5 | zh R@1 | en R@1 | 正确对最高分均值 | 无匹配最高分 |
|---|---|---|---|---|---|---|---|
| SigLIP 2 int8 | 3,837 / 291 | **0.75** | 0.85 | 0.70 | 0.80 | 0.129 | 0.124 |
| EmbeddingGemma 2 | 4,630 / 330 | 0.65 | 0.85 | 0.60 | 0.70 | 0.599 | **0.647** |

### 3.2 同视频集口径（275 段交集，排除语料规模差异）

| 方案 | R@1 | R@5 | 正确对最高分均值 | 无匹配最高分 |
|---|---|---|---|---|
| SigLIP 2 int8 | **0.75** | 0.85 | 0.129 | 0.124 |
| EG2 原始 | 0.65 | 0.85 | 0.599 | 0.647 |
| EG2 均值中心化 | 0.65 | 0.80 | 0.295 | 0.275 |

**解读**：

- 两个模型的 R@1 都受查询集规模限制（n=20），差 2 条查询就是 0.10，不能据此宣布谁更好；
  但可以确定的是 **EG2 没有带来可观测的提升**。
- SigLIP 的正确对（0.129）与无匹配（0.124）几乎贴在一起——它的阈值本来就在噪声带里，
  这是上一轮已发现的"穆斯林→市场"假阳性的来源。
- EG2 原始分数更糟：无匹配最高 0.647 **高于**正确对均值 0.599，单靠绝对阈值不可能分开。
- 中心化把分离度拉开（正确对 0.295 vs 无匹配 0.275），但正确对最低仍有 0.131，
  与无匹配重叠，属于"能用但不可靠"。

### 3.3 相对落差也救不了

对每条查询计算 z-score（最高分相对全库分布的偏离）与 p99 margin：

| 类别 | z 范围 | margin 范围 |
|---|---|---|
| 正确命中 | 3.37–6.74 | 0.013–0.115 |
| 排序错误但内容存在 | 2.41–3.35 | 0.008–0.027 |
| 无匹配 | 2.74–4.07 | 0.005–0.026 |

无匹配的"清真寺礼拜"z=4.07，高于若干真实命中（教室 3.37、医院 3.26）。
**结论：在当前语料上，没有任何标量门槛能同时保召回和压假阳性。**

### 3.4 分辨率与预处理

同一组 8 张图：

| 输入 | top-1 | 对角均值 | 非对角均值 | 余量 |
|---|---|---|---|---|
| 320px | 7/8 | 0.569 | 0.469 | +0.100 |
| 640px | 8/8 | 0.574 | 0.471 | +0.103 |

分辨率提升只改了那一条错例，余量基本不变。**不是主因**，而且 640px 会让帧存储翻倍，
暂不采用。

### 3.5 评测口径的已知缺陷

期望值用"视频名包含关键词"判定，会把语义正确的近邻判成错：例如
`a hospital corridor` 在 EG2 下 top-1 是「护士 01」，画面确实是医院内部，
但因为名字不含「医院」被记为 MISS。真实 R@1 应略高于表中数字。
这正说明需要 T115 的**标注查询集**（明确目标视频与可接受答案集），而不是关键词匹配。

## 4. 为什么换了更强的模型却没变好

按影响排序：

1. **语料里没有目标内容**。牛仔、宇航员、清真寺在 330 段里是 0 条；任何模型都搜不到。
   "红色毛衣"能命中，是因为语料里恰好有一段红毛衣。
2. **场景级查询本身区分度低**。"教室 / 医院走廊 / 火车站"这类粗粒度场景在单一向量空间里
   彼此接近；EG2 的分数带宽（0.46–0.67）比 SigLIP（0.10–0.15）更窄，排序更容易被噪声翻盘。
3. **属性绑定没有入口**。"穿黄色上衣和牛仔裤的女人"需要"人 + 颜色 + 衣物"的组合，
   单向量对比学习模型系统性偏弱；这是 CLIP 系架构的已知短板，EG2 不例外。
4. **帧分辨率与采样**对 EG2 的视觉塔不是最优，但实测收益有限（3.4 节）。

## 5. 存储方案调整（HIKSEMI）

- HF 缓存：`~/.cache/huggingface → /Volumes/HIKSEMI/AI模型缓存/huggingface`（46 GB）。
- 权重：`var/models/embeddinggemma-2/`（1.4 GB），`.gitignore` 改为整个 `var/models/*` 只放行 `manifest.yaml`，
  防止 `git add -A` 把权重带进仓库。
- 生产可把权重放外置盘，只要求 `PANOPTES_RETRIEVAL_MODEL_DIR` 可读；盘未挂载时
  `EmbedderUnavailable` → `/capabilities` 降级，不回退 stub。
- torch 装在 `.venv`（内置盘，约 1.2 GB）；生产建议用 `services/embed` sidecar 把 torch 从 API 镜像剥离（T114）。

## 6. 当前可运行状态

```bash
# 用 EG2 起服务（当前默认仍是 auto → SigLIP，避免静默换型）
PANOPTES_RETRIEVAL_EMBEDDER=embeddinggemma2 \
PANOPTES_RETRIEVAL_MODEL_DIR=var/models/embeddinggemma-2 \
PANOPTES_RETRIEVAL_MODEL_DEVICE=auto \
python -m panoptes.platform serve --port 18898
```

已验证（直接走 service 层，未重启正在跑的服务）：

- `/capabilities`：`omni_v1` / `google/embeddinggemma-2` / 768 / `mrl_dims=[512,256,128]` /
  `dtype=float32` / `modes.text,image,video=ok` / `cross_modal_scores_comparable=true`。
- 文搜：`红色毛衣的女人` 命中 3 条（1 strong）；`火车站` 5 条（4 strong，经 RRF 与词法融合）。
- 无匹配：`a cowboy on horseback` 仍返回 5 条 weak——这是"无分离度"的直接后果，
  已在阈值注释与本文档中标注为未解决。

## 7. 未验证 / 未落地

- 标注查询集与 SC-016 指标（T115）；当前 R@1 只基于 20 条粗标注查询。
- caption 索引与 VLM 重排（T116）——解决组合属性的唯一可靠路径。
- 原生视频整段向量（T117）、音频塔、sidecar（T114）。
- 中文长尾与监控域词汇：本次只测了 10 条中文场景查询。
- 生产 GPU 下的时延与并发；本机是 MPS、单进程。

## 8. 建议的下一步

1. **补语料优先**：AIVideo test 目录接入后，先补 20–40 段含人物/衣着/职业/宗教场所的片段，
   再跑本评测——否则所有指标都被"语料里没有"主导。
2. **建标注查询集**（≥60 条，明确目标视频 + 可接受近邻），重算 R@1/R@5 与中英差值。
3. **加 caption 索引**：入库时用 VLM 给关键帧生成中英描述，用 EG2 文本塔编码，
   与帧向量同空间。属性查询变成文本匹配，成本一次性、无查询侧 token。
4. **再决定默认编码器**：只有第 3 步把 EG2 的 R@1 稳定拉到 SigLIP 之上，才切换默认；
   否则保持 SigLIP 为默认、EG2 为可选项。
5. 可选：均值中心化（需重新索引，约 30 min），把分数分离度从 +0.03 提到可用区间。

## 9. 复现

```bash
# 重建索引
PANOPTES_RETRIEVAL_EMBEDDER=embeddinggemma2 \
PANOPTES_RETRIEVAL_MODEL_DIR=var/models/embeddinggemma-2 \
.venv/bin/python scripts/reindex_library.py

# 质量对照（两个 profile 同一批查询）
PANOPTES_RETRIEVAL_EMBEDDER=embeddinggemma2 \
PANOPTES_RETRIEVAL_MODEL_DIR=var/models/embeddinggemma-2 \
.venv/bin/python scripts/eval_retrieval.py --json var/log/eval-eg2.json
```
