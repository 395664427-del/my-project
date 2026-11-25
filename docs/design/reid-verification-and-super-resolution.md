# 设计分析（续 3）：跨机位特征向量校验（ReID）与低清视频高清修复（SR）

**日期**: 2026-11-24
**性质**: 设计分析。配套 [跨视频因果篇](cross-video-causal-reasoning.md)。
**诉求**: ① 各路看到的内容要不要特征向量校验？「看黄色衣服」可能不是同一个人。② 视频放大分辨率低，有没有高清修复算法？

---

## 1. 特征向量校验：要，而且「黄色衣服」正是典型失败模式

### 1.1 为什么语义描述不够

「黄衣人」是**粗粒度语义属性**——站台里穿黄衣的可能有几十个。靠颜色/语义匹配跨机位同一人，会大量误配。需要的是**判别式外观嵌入（ReID embedding）**：用度量学习训出的向量，捕捉细粒度身份（衣服纹理/版型、体态、配饰、步态），使「同一人向量近、不同人向量远」。

### 1.2 repo 现状（核实，含一个关键诚实发现）

**脚手架已有，但默认不激活、且现有向量空间不适合 ReID：**

| 项 | 落点 | 状态 |
|---|---|---|
| ReID 比对工具 | `reid_compare`（agent_runtime.py:3794）+ [`tools/reid.py`](../../src/panoptes/agent/tools/reid.py) | ✅ 已实现 |
| ReID Provider | [`providers/open_reid.py`](../../src/panoptes/providers/open_reid.py)：`OpenReIDProvider` | ⚠️ **默认 fail-closed `available=False`**，需配 `embed_fn` 或 `PANOPTES_REID_BACKEND=siglip2` 才激活 |
| 诚实纪律 | `candidate_only=True / identity_claim=False / calibrated=False / requires_human_review=True`；`disambiguation_margin` 内标 ambiguous 保留双方 | ✅ 已实现且正确 |
| **关键问题** | [`i18n region.reid.uncalibrated`](../../src/panoptes/i18n/strings.py#L1391) + [`film/merge.py:32`](../../src/panoptes/film/merge.py#L32) | ⚠️ **omni_v1 不是专用 re-ID 空间** |

**关键诚实发现**（repo 自己已记录）：当前外观嵌入用 `omni_v1`（embeddinggemma-2），但它的图像塔把人物裁片映得**余弦中位数 0.887–0.919，高于 0.86 阈值** → 「谁都像谁」，**无法判别身份**。`film/merge.py` 明言「阈值 0.86 仍落在中位数之下，原因不是维度，而是 embeddinggemma-2 的图像塔把人物裁片…」。i18n 也声明「omni_v1 特征空间不是专用 re-ID 空间，相似度仅作候选线索，严禁据此确认身份」。

> 所以你的直觉完全对：**靠现有通用向量（甚至语义「黄衣」）做跨机位同一性，不可靠**。这不是没做，而是**做了脚手架但缺一个真正判别的 ReID 特征空间**。

### 1.3 正确方案：专用判别式 ReID + 多线索校验

**(a) 专用 ReID 嵌入模型**（度量学习训练，替换/补充 omni_v1 作 ReID 空间）：
- 行人：**OSNet / TransReID / CLIP-ReID**（triplet / contrastive / ArcFace 损失，学「同人近、异人远」的判别空间）。
- 车辆：车辆 ReID 模型（车型/颜色/局部特征）。
- 数学：**度量学习** `d(同人) + margin < d(异人)`；嵌入归一化后余弦可分。omni_v1 适合**语义检索**（找「黄衣人」候选），专用 ReID 适合**身份判别**（是不是同一个）——两者分工，不是互相替代。

**(b) 多线索校验**（不是单余弦定身份）：
```
同一性假设 H 的证据 = 外观 ReID 余弦
                    × 时空可达（拓扑通行时间门控，camera_topology 已有）
                    × （可选）体态/步态/方向一致性
```
- 外观相似但时空不可达（通行时间不够）→ 拒绝（已有 reachability）。
- 时空可达但外观不像 → 拒绝。
- 两者都满足 → **候选**（candidate_only），需独立证据/人工复核才升级。

**(c) 校准与诚实**：
- 余弦**不是概率**；要变成概率需校准（Platt / isotonic），**需 GT**。
- 阈值（如 0.86）必须在**独立人工标注的跨机位同一性集**上校准，否则只是排序门槛。
- 低清 SD 机位裁片模糊 → ReID 退化（与 §2 高清修复直接相关）。
- 无 GT 前**不宣称 ReID 准确率**（宪法 VI）；恒 candidate_only（宪法 V）。

---

## 2. 高清修复：有成熟算法，但必须守住「增强≠原始证据」红线

### 2.1 repo 现状：当前放大只是插值，无细节恢复

- ROI zoom 上采样（021：≤2.5×、短边目标 256px）用的是 [`eyes.py`](../../src/panoptes/agent/eyes.py) / [`perception/roi.py:116`](../../src/panoptes/perception/roi.py#L116) 的 **`cv2.resize`（INTER_AREA / INTER_LINEAR）**——**经典插值，不恢复任何真实细节**。
- **无任何 SR 模型**（grep 无 esrgan/swinir/basicvsr/super_resolution）。
- 站台机位是 **SD 标清**（station_congestion 已记录「SD 站台机位切片检测虚增人数」）→ 放大 ROI 必然模糊。你的问题命中真实痛点。

### 2.2 可选算法（成熟、可本地推理）

| 类别 | 代表模型 | 特点 | 适用 |
|---|---|---|---|
| **单图 SR** | **Real-ESRGAN** | 建模真实退化（模糊/噪声/压缩）， surveillance 友好 | 单帧 ROI 增强 |
| 单图 SR（高质量）| SwinIR / HAT | Transformer，质量更高、更慢 | 关键帧精修 |
| **视频 SR（VSR）** | **BasicVSR++ / RealBasicVSR / EDVR** | **利用多帧时间冗余**，双向传播+对齐融合 | **视频首选** |
| 人脸修复 | GFPGAN / CodeFormer | 人脸先验 | 人脸（监控人脸小，受限）|
| 经典 | Lanczos | 插值，无细节恢复 | 基线（现状）|

**视频 SR 优于单图 SR 的关键原因**：你有同一场景的**多帧**。VSR 从相邻帧的亚像素位移/时间混叠中**融合出真实信息**（真正的多帧超分），比单图生成式 SR「凭空编纹理」**更少幻觉**。对监控视频，**优先 RealBasicVSR / BasicVSR++**。

### 2.3 宪法红线：生成式 SR 会「幻觉」，增强帧不是原始证据

这是本证据平台**不可违反**的约束（宪法 I 证据三元组 / III 判别式测量 / V 诚实）：

- **生成式 SR 编造合理纹理**：增强出的细节**可能不是真实存在的** → 增强像素**绝不能当原始证据**。
- **必须标注** `enhanced=True / method=vsr / inferred`，证据帧展示标「增强（非原始像素）」。
- **测量在真实像素上做**（宪法 III）：gap/count 等判别式测量用原始帧；SR 可辅助检测，但测量溯源必须诚实，不得拿 SR 幻觉细节当测量依据。
- **原始帧保留为证据权威**；SR 是「观看/识别辅助」，不是「证据制造」。
- **VLM 识别**：SR 可帮模型看清小目标（呼应 054 D5 高清小目标），但模型原话是针对增强图的，需披露。
- **VSR 比单图生成式更诚实**（多帧融合真实信息），但仍标 enhanced。

### 2.4 落地形态

- 在 eyes 工具链加可选 `enhance` 步：`zoom(ROI) → VSR(多帧) → VLM`，输出标 enhanced，原始帧并存。
- 权重不随仓库（仿 `fetch_smallmodel.sh` 模式，`fetch_sr.sh`），本地 ONNX/torch 推理。
- 能力目录如实声明 SR 可用/降级（缺权重 → unavailable，不静默插值冒充修复）。

---

## 3. 两问的内在联系与诚实边界

**联系**：低清是共同根因——SD 机位裁片模糊 → ① ReID 嵌入退化（匹配不准）② 小目标看不清。SR 提升裁片质量 → **同时帮 ReID 和识别**。

**但必须警惕的耦合风险**：SR 幻觉出的纹理可能**制造虚假外观相似** → 反而误导 ReID。所以：
- ReID 校验**优先用真实像素裁片**；若用 SR 增强裁片，须标注并降低其证据权重。
- SR 是「看得更清的辅助」，**不能创造不存在的信息**；ReID 同一性最终靠**外观 + 时空可达 + 独立证据**，不靠 SR 编出的细节。

**诚实边界汇总**：
- omni_v1 非 ReID 空间（已记录）→ 需专用判别式 ReID 模型。
- 余弦非概率、阈值需 GT 校准、恒 candidate_only。
- SR 增强帧非原始证据，测量用真实像素，enhanced 必标注。
- 无独立 GT 前不宣称 ReID 准确率 / SR 保真度（宪法 VI）。

---

## 4. 落地映射

| 缺口 | 方案 | 复用 |
|---|---|---|
| 判别式 ReID 空间 | 接 OSNet/TransReID/CLIP-ReID 作 `OpenReIDProvider` 后端（替换 omni_v1 作 ReID 空间）| open_reid 脚手架 + reid_compare + candidate_only 纪律 ✅ |
| 多线索同一性校验 | 外观余弦 × 时空可达 × 体态 → 候选 | camera_topology.reachability ✅ |
| ReID 阈值校准 | 独立跨机位同一性 GT + Platt/isotonic | 需 GT（阻塞准确率声明）|
| 视频高清修复 | RealBasicVSR/BasicVSR++ 作 eyes `enhance` 步，标 enhanced | eyes zoom 链 + 能力目录降级 |
| 单图关键帧精修 | Real-ESRGAN/SwinIR（可选）| 同上 |
| 证据红线 | 原始帧权威 + enhanced 标注 + 测量用真实像素 | 宪法 I/III/V 纪律 ✅ |

**一句话**：① 跨机位同一性**必须**用专用判别式 ReID 特征向量 + 时空可达多线索校验，「黄衣」语义和现有 omni_v1 都不够（repo 已记录 omni_v1 非 ReID 空间）；② 低清放大**有**成熟 SR 算法（视频优先 RealBasicVSR/BasicVSR++，单图 Real-ESRGAN），但**生成式 SR 会幻觉，增强帧必须标注、不能当原始证据、测量仍用真实像素**。两者共同受「无 GT 不宣称准确率、候选非身份、诚实降级」约束。