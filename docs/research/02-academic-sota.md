# 学术 SOTA 与可落地性：视频异常检测 / 场景语义理解 / 开放词表检测 / 视频大模型

> 调研主题：边缘 YOLO/DETR 只出 box，缺的是**事件级 / 场景级语义**。本报告回答三件事——哪些能力今天用开源权重就能落、哪些必须上 VLM、哪些在学术上很热但工程上别做。
> 调研时间：2026-10-31。检索通道：arXiv 全文（`arxiv.org/html`）+ arXiv 检索页 + 官方项目页/GitHub。**本环境 `web_search` 与 `web_fetch` 不可用（provider 未注册 / DNS 劫持判非公网 IP），凡标「未核验」处即因此未取到原页。**
> 交叉引用：`01-industry-platforms.md`（厂商能力边界）、`05-prediction.md`（预判红线）、`06-engineering-runtime.md`（运行时/成本/延迟，本篇不重复）。

---

## 0. 证据分级（先读这个，否则会把数字用错）

| 标记 | 含义 |
|---|---|
| 【论文原文】 | 摘自论文正文/摘要的原话或原结论 |
| 【论文表格】 | 摘自论文表格的数值，**口径以该论文为准**，跨论文拼接时已注明 |
| 【推算】 | 本报告按公式算出来的数，公式写在正文，可复算 |
| 【未核验】 | 广为流传 / 论文未报 / 本环境取不到原页，按「未知」处理 |
| 【判断】 | 作者基于上述证据的工程推断，不是论文结论 |

三条贯穿全文的提醒：

1. **VAD 论文里的 fps 基本都不是端到端 fps。** 弱监督 VAD 普遍在**预抽取特征**（I3D / CLIP ViT）上训练和评测，表格里的「参数量 / 推理时间 / 模型体积」只统计可训练的那一小块。ProDisc-VAD 报 0.0004G 参数、1.7 MB、0.0009 s，而 VadCLIP 报 0.35G / 619.1 MB / 0.27 s——**两者都不是「解码+提特征+打分」的端到端成本**（[ProDisc-VAD 表 11](https://arxiv.org/abs/2505.02179)）。拿它做容量规划会低估一到两个数量级。
2. **帧级 AUC 是排序指标，不产生事件。** 它既没有「事件」这个对象，也没有时间容差和重复报警惩罚。第 5 节给出结构性论证和实测锚点。
3. **监控视角（俯拍/远距离/低照度）在公开 benchmark 里几乎没有定量覆盖。** UCF-Crime/XD-Violence 是网络视频与影视素材；ShanghaiTech/Avenue 是固定机位校园。**所以「模型在 UCF-Crime 上 88 AUC」推不出「在你的球机夜视图上可用」**——这是本报告最需要传达的结论，且我未找到能直接反驳它的公开评测。

---

## 1. 结论速览（15 条）

1. **VAD 学术 SOTA 的真实水平是「视频级判定 + 粗定位」，不是「事件级告警」。** 弱监督 SOTA 在 UCF-Crime 上 88.02 AUC（VadCLIP）、88.96（Holmes-VAU），但同一批方法在**跨场景**（MSAD 的 14 个场景）上精度/召回会塌：Cerberus 在其评测协议下 precision 89.34 / **recall 仅 48.24**（[Cerberus 表 22](https://arxiv.org/abs/2510.16290)）。**召回不到一半，不能做无人值守告警。**
2. **没有一篇主流 VAD 论文报告 per-video false alarm 或 FA/小时。** 本轮逐篇核对的 VadCLIP / LAVAD / Holmes-VAU / ProDisc / EventVAD / Cerberus / MSAD / UBnormal **均无此指标**【未核验：反例可能存在，但至少不是标配】。这正是「AUC 高、产品不可用」的根因——**没人对误报负责**。
3. **能算「事件级」的只有少数 2025 工作**：EventVAD 用统计边界检测切事件再做 MLLM 推理（UCF-Crime 82.03 AUC，免训练）；Cerberus 报 P/R；其余仍停在帧级 AUC【论文表格】。
4. **免训练 VLM 路线（LAVAD/EventVAD/AnomalyRuler）是可运维性最好的一档**，因为换场景不用重训。代价是精度掉 6–8 个 AUC 点（LAVAD 80.28 vs VadCLIP 88.02），且**每帧一次 caption + 一次 LLM 调用**的成本在 7×24 下不可接受。
5. **Holmes-VAU 是「VLM 做 VAD」目前最完整的公开实现**：2B 模型，XD-Violence AP 87.68 / UCF-Crime 88.96，8 帧延迟 244 ms、32 帧 1402 ms（[表 8](https://arxiv.org/abs/2412.06171)）。但注意：**它的时间分辨率是「每段 8–32 帧」**，对「1 秒内发生的持械挥击」这种事件，采样密度本身就不够。
6. **边缘侧最该换的不是 VAD 模型，是检测器。** RF-DETR-L 在 COCO 上 56.5 AP（AP50:95）、T4+TensorRT FP16 单帧 6.8 ms、**Apache-2.0**；RF-DETR-N 48.4 AP / 2.3 ms（[RF-DETR README 基准表](https://github.com/roboflow/rf-detr)）。这比仓库现用的 YOLOX-S（COCO 约 40 AP 量级）高一个档，且许可干净。
7. **开放词表检测可以作为「候选生成器」，不能作为「判定器」。** YOLO-World-L 零样本 LVIS 35.0 AP、V100 52.0 FPS（离线词表）/ 17.6 FPS（在线 LVIS 词表）（[表 4](https://arxiv.org/abs/2401.17270)）；GroundingDINO 零样本 COCO 52.5 AP，但 RefCOCO 要**微调**才到 90.56。**「持棍的人」是关系/属性，不是类别，公开 benchmark 不测，必须自建评测。**
8. **长视频 VLM 的绝对能力被严重高估。** LVBench（1549 题，平均 68 分钟）上 GPT-4.1 总分 60.1，GPT-4o 48.9，InternVL2-40B 39.6（[LVBench 表 1](https://arxiv.org/abs/2406.08035)）。也就是说**一小时视频的理解准确率在 40–60% 区间**，比人类值班员差得远。
9. **小时级时序定位的瓶颈是「检索」不是「识别」。** ExtremeWhenBench（194 段视频、平均 75.7 分钟、2273 条查询）结论：**所有开源 Video-LLM 都崩**，一个帧级检索基线反而超过它们；85% 的失败归因于「找不到相关片段」，检索+定位的混合方案相对单体 Video-LLM 提升 **6.7×**（[摘要](https://arxiv.org/abs/2606.12300)）。**这直接支持本仓库「免费信号分段 + 按需细看」的 superpod 设计。**
10. **token 成本决定了「不能全量上云」。** Qwen2.5-VL 每 28×28 像素 1 个 token【推算，依据其 2×2 合并 14×14 patch】：1080p 单帧约 2645 token，720p 约 1175 token；1 小时 @1 fps @1080p ≈ **950 万 token**。Qwen3-VL 官方口径是 256K token ≈ 30 分钟视频、1M token ≈ 2 小时（[§上下文](https://arxiv.org/abs/2511.21631)）。**所以在线链路只能是「事件触发 + 抽帧」。**
11. **动作识别在监控视角的可用性取决于「拍不拍得到人」**，不取决于模型。VideoMAEv2-g Kinetics-400 90.0%、InternVideo2-6B 92.1% 是**剪辑过的短视频**；监控的远景小目标、遮挡、低帧率会让这些数字失去意义【判断】。
12. **骨架路线（CTR-GCN NTU-60 X-Sub 92.4）在受控场景很强，但依赖 2D 姿态估计质量**；俯拍远景下 keypoint 置信度低，是主要失效点【判断】。
13. **步态识别在「野外」仍不实用。** OpenGait 作者的结论就是「室内结论不能推广到真实应用」，其 GaitBase 是「简单稳健基线」而非可用产品（[摘要](https://arxiv.org/abs/2211.06597)）。仓库若要做跨摄 ReID，合规风险也高于技术风险（见 `01-industry-platforms.md`）。
14. **流式视频理解 2026 年的反转结论值得抄**：SimpleStream 只用**最近 4 帧**滑窗，在 OVO-Bench 得 67.7%、StreamingBench 80.59%，**追平或超过一堆复杂记忆模型**（[摘要](https://arxiv.org/abs/2604.02317)）。**别先做记忆，先做对滑窗。**
15. **「暴力/打架」是全清单里最不该做全自动的一项**：学术界 AUC 好看，工业界第三方实测基本失效（Verkada 5 次真实打斗只报 1 次，见 `01-industry-platforms.md` 引 IPVM）。学术与产品的鸿沟在这里最大。

---

## 2. 视频异常检测（VAD）：三条路线与真实指标

### 2.1 三条技术路线

| 路线 | 代表 | 训练数据 | 换场景成本 | 工程友好度 |
|---|---|---|---|---|
| 单类/无监督（只学正常） | Conv-AE、MemAE、MNAD | 目标场景正常片段 | 需重训 | 低（阈值随场景漂移） |
| 弱监督（视频级标签） | Sultani、RTFM、MGFN、S3R、UR-DMU、VadCLIP、ProDisc | 带「是否异常」的视频级标签 | 需重训 + 调阈值 | 中 |
| 免训练 / VLM 推理 | LAVAD、AnomalyRuler、EventVAD、Flashback、Cerberus | 无（用现成 VLM/LLM） | 改 prompt 即可 | 高，但精度与成本是瓶颈 |

### 2.2 代表方法指标（口径：帧级 AUC / AP，均取自论文表格）

| 方法 | 年份/会议 | 监督 | UCF-Crime AUC | XD-Violence AP | ShanghaiTech AUC | 成本线索 | 出处 |
|---|---|---|---|---|---|---|---|
| Sultani et al. | CVPR 2018 | 弱监督 | 75.41 | – | – | 开山基线 | [UCF-Crime](https://arxiv.org/abs/1801.04264) |
| RTFM | ICCV 2021 | 弱监督 | 84.30 | 77.81 | 97.21 | I3D 特征 | 各对比表 |
| S3R | ECCV 2022 | 弱监督 | 85.99 | 80.26 | 97.48 | I3D | 各对比表 |
| MGFN | AAAI 2023 | 弱监督 | 86.98 | 79.19 | – | I3D/VideoSwin | [DOI](https://doi.org/10.1609/aaai.v37i1.25112) |
| UR-DMU | AAAI 2023 | 弱监督 | 86.97 | 81.66 | – | I3D | 各对比表 |
| **VadCLIP** | AAAI 2024 | 弱监督 | **88.02** | **84.51** | 97.49 | 0.35G / 619.1 MB / 0.27 s | [arXiv](https://arxiv.org/abs/2308.11681) · [code](https://github.com/nwpu-zxr/VadCLIP) |
| ProDisc-VAD | 2025 | 弱监督 | 87.12 | – | **97.98** | 0.0004G / **1.7 MB** | [arXiv](https://arxiv.org/abs/2505.02179) |
| LAVAD | CVPR 2024 | **免训练** | 80.28 | 62.01 | – | 每帧 caption + LLM 调用 | [arXiv](https://arxiv.org/abs/2404.01014) |
| EventVAD | 2025 | **免训练** | 82.03 | – | – | 图建模 + MLLM | [arXiv](https://arxiv.org/abs/2504.13092) |
| **Holmes-VAU** | CVPR 2025 | 弱监督 + 解释 | **88.96** | **87.68** | – | 2B 模型，244 ms@8 帧 | [arXiv](https://arxiv.org/abs/2412.06171) |
| Cerberus | 2025 | 免训练级联 | – | – | 82.73（MSAD 口径） | **57.68 fps@L40S**（1% 门控） | [arXiv](https://arxiv.org/abs/2510.16290) |

**读表注意（很重要）**：

- ShanghaiTech 的 AUC 已到 **97–98**，几乎饱和——这恰恰说明**这个数据集不再有区分度**，别再拿它做选型依据【判断】。
- UCF-Crime 从 2018 年的 75.41 涨到 2025 年的 88.96，**7 年涨 13.5 个点**，而产品可用性没有同比提升。这是「指标饱和但能力没到位」的典型。
- LAVAD 与 EventVAD 是同一档（免训练），但 EventVAD 82.03 vs LAVAD 80.28 的差异**不能直接比**：两者测试协议/采样不同，且 EventVAD 论文表里复现的 LAVAD 是 78.33 而非原作者报的 80.28（[EventVAD 表 14](https://arxiv.org/abs/2504.13092)）。**跨论文拼数字要减 1–3 个点看。**

### 2.3 为什么「帧级 AUC 高」不等于「事件级可用」

这是本报告最想让工程侧带走的一节。AUC 的产品失效不是「不够准」，而是**指标结构和产品目标不同构**：

1. **没有「事件」这个对象。** AUC 把每一帧当独立样本排序。产品要的是「一次事件 = 一个告警 + 一个时间区间 + 一张证据图」。帧级 TP 率再高，也不会自动聚合成事件。
2. **不惩罚「一个事件报 100 次」。** 同一段异常连续 100 帧都高分，AUC 不变；产品侧这是 100 条告警，值班员会直接关掉系统。
3. **不含时间容差。** 事件发生在 10:00，系统 09:50 报警和 10:00 报警得分完全相同；产品侧前者是误报。
4. **被「容易的负样本」主导。** UCF-Crime 测试集 800 段视频、绝大多数帧是正常；AUC 由海量正常帧的排序决定，**少数关键异常帧的定位精度几乎不影响总分**。
5. **跨域不可迁移。** MSAD 收了 14 个场景、多种机位与光照天气，其论文的核心论点就是「模型与数据集强耦合」（[摘要](https://arxiv.org/abs/2402.04857)）。换机位 = 换分布 = 阈值失效。
6. **没有成本维度。** AUC 不告诉你每路每小时要花多少 GPU、多少 token。

**实测锚点（唯一公开报了 P/R 的一份）**：Cerberus 在 MSAD 协议下 precision 89.34 / recall 48.24 / AUC 82.73（[表 22](https://arxiv.org/abs/2510.16290)）。precision 看起来能打，但 **recall 48% 意味着漏一半**。而它的吞吐是 4.76 fps（全帧过 VLM）→ 57.68 fps（CLIP 只放 1% 帧进 VLM），**用 151.79× 的加速换 0.5 个点 recall**——这是 2025 年工程与精度权衡的最好公开样本。

**关于「pooled AUC 审计」**：我专门检索过是否存在 2026 年针对 pooled/frame-level AUC 聚合方式的审计论文，**未找到公开数据**（检索词：`pooled AUC`、`AUC aggregation`、`evaluation audit` + video anomaly detection）。最接近的是三类间接批评，可引用但要注明「不是专门的 AUC 审计」：

- **MSAD** 指出模型与数据集强耦合、缺跨场景评测（[arXiv](https://arxiv.org/abs/2402.04857)）；
- **DUAL-VAD** 指出已有 benchmark 只有「帧级」或「视频级」单一粒度，缺同时覆盖两级的评测（[arXiv](https://arxiv.org/abs/2509.11605)）；
- **ExtremeWhenBench** 指出任务级瓶颈在检索而非识别（[arXiv](https://arxiv.org/abs/2606.12300)）。

结论：**「AUC 不可用于产品」在本领域是工程共识而非有单篇权威论文背书的定论**——引用时请按此措辞。

### 2.4 推理成本：三种量级

| 档位 | 代表 | 单路 1080p 实时可行性 | 说明 |
|---|---|---|---|
| 轻（特征+分类头） | ProDisc-VAD（1.7 MB） | 可行，但需前置 backbone 提特征 | 表内 0.0009 s 不含提特征 |
| 中（CLIP 双分支） | VadCLIP（619 MB） | 边缘 GPU 勉强，需抽帧 | 16 帧一段，段级打分 |
| 重（VLM 逐帧/逐段） | LAVAD / Holmes-VAU / Cerberus | **不可行**（除非门控） | Cerberus 用 CLIP 门控到 1% 才到 57 fps |

**工程结论**：VAD 不该是「每帧跑一个模型」，而应是「**免费信号切段 → 候选段 → 小模型打分 → 少量候选进 VLM**」。这正是 `06-engineering-runtime.md` 的四层记忆结构，也是 `specs/016` superpod 的 L0/L1/L3 分级。

---

## 3. 视频大模型（Video-LLM / VLM）

### 3.1 选型表（数字均为各论文自报）

| 模型 | 规模 | 上下文 / 视频长度 | LVBench | LongVideoBench | Video-MME | 开源 | 备注 |
|---|---|---|---|---|---|---|---|
| Qwen2.5-VL-72B | 72B | 动态 fps + 绝对时间编码，「小时级」 | 47.3 | 60.7 | 79.1(w/sub) | 是（Apache-2.0） | Charades-STA mIoU **50.9** |
| Qwen2.5-VL-7B | 7B | 同上 | 45.3 | 56.0 | 71.6 | 是 | 边缘/私有化首选尺寸 |
| Qwen3-VL | 2B/4B/8B/32B + MoE 30B-A3B/235B-A22B | **256K ≈ 30 min；1M ≈ 2 h**（YaRN） | – | – | – | 是 | 原生 256K 交错上下文 |
| InternVL3.5 | 多尺寸 | – | – | 63.8–72.6（多列） | – | 是 | 表格列名跨列，未逐列核验 |
| VideoLLaMA3 | 7B | – | 45.3 | – | – | 是 | LVBench 表内数据 |
| Video-XL | 7B | 训练用 <2 min，推理可到「近 1 小时」 | – | – | – | 是 | 提到典型 144 token/帧 |
| LLaVA-OneVision | 7B/72B | – | 26.9 | – | – | 是 | LVBench 上明显偏弱 |
| GPT-4o | 闭源 | – | 30.8 | 66.7 | 77.2 | 否 | 长视频反而弱 |
| Gemini 1.5-Pro | 闭源 | 长上下文强项 | 33.1 | 64.0 | 81.3 | 否 | Video-MME 最高 |
| GPT-4.1 | 闭源 | – | **60.1** | – | – | 否 | LVBench 目前最高档 |

出处：[Qwen2.5-VL](https://arxiv.org/abs/2502.13923)（表 8）、[Qwen3-VL](https://arxiv.org/abs/2511.21631)、[Video-XL](https://arxiv.org/abs/2409.14485)、[LVBench](https://arxiv.org/abs/2406.08035)、[Video-MME](https://arxiv.org/abs/2405.21075)、[InternVL3.5](https://arxiv.org/abs/2508.18265)、[VideoLLaMA3](https://arxiv.org/abs/2501.13106)。

### 3.2 长视频（>30 min）：绝对能力比想象低得多

- **Video-MME**：2700 题、900 段视频；Long 子集平均 **2385.5 秒（≈39.8 分钟）**（[表 3](https://arxiv.org/abs/2405.21075)）。
- **LVBench**：1549 题，平均 **4101 秒（≈68 分钟）**。总分：GPT-4.1 60.1 / GPT-4o 48.9 / GLM4V-Plus 48.7 / VideoLLaMA3-7B 45.3 / InternVL2-40B 39.6 / LLaVA-OneVision 26.9（[表 1](https://arxiv.org/abs/2406.08035)）。
- **口径警告**：LVBench 平均 68 分钟，意味着「一小时视频答对六成」。这不是「可用」，是「能答但不保证」。**做产品必须假设模型会漏 40%。**

### 3.3 时序定位（temporal grounding）：真正的水位在 50 mIoU

- Qwen2.5-VL-72B 在 Charades-STA 上 **mIoU 50.9**，7B 为 43.6；GPT-4o 只有 35.7（[表 8](https://arxiv.org/abs/2502.13923)）。**mIoU≈0.5 意味着定位区间和真值只重合一半**。
- 小时级更差：ExtremeWhenBench 的结论是**开源 Video-LLM 全线崩溃，帧级检索基线反而更强**，85% 失败源于「搜索」而非「识别」，检索+定位混合方案 **6.7×** 于单体模型（[arXiv](https://arxiv.org/abs/2606.12300)）。
- 【判断】因此「让 VLM 在 1 小时视频里自己找事件」是错误用法；正确用法是**先把搜索做掉**（免费信号 / 向量检索 / 规则），VLM 只在 ≤30 秒的窗口里做「确认 + 描述 + 给依据」。

### 3.4 token 成本模型【推算】

Qwen2.5-VL 用 14×14 patch，再 2×2 合并 → **每 28×28 像素 1 个 token**（[架构描述](https://arxiv.org/abs/2502.13923)）。

| 场景 | 单帧 token | 1 小时需要的 token |
|---|---|---|
| 720p @ 1 fps | 1280/28 × 720/28 ≈ **1175** | 3600 × 1175 ≈ **4.2 M** |
| 1080p @ 1 fps | 1920/28 × 1080/28 ≈ **2645** | 3600 × 2645 ≈ **9.5 M** |
| 1080p @ 0.2 fps（5 秒 1 帧） | 2645 | **1.9 M** |

与官方口径交叉验证：Qwen3-VL 说 256K token ≈ 30 分钟 → 约 **142 token/秒**，即 1 fps 时每帧约 142 token（说明官方在长视频场景做了更激进的降采样）。**两个数一起看，量级是「每帧百 token 到千 token」**，1 小时视频是「百万到千万 token」。

**结论**：全量上云在成本上不成立（`06-engineering-runtime.md` §8 已给出 100 路量级的月度测算）。在线链路必须是：**事件触发 → 取 8–32 帧 → 单次 VLM 调用**。Holmes-VAU 的 244 ms@8 帧就是这个量级的参考。

### 3.5 监控视角的退化：证据薄弱，但方向明确

这是我最想给准确数字、却**拿不到公开数字**的一项。诚实结论：

- **公开 benchmark 不覆盖监控视角**：UCF-Crime/XD-Violence 来自网络与影视，ShanghaiTech/Avenue 是固定机位校园且分辨率/光照受控。
- **唯一间接证据**是 Cerberus 的动机陈述：VLM 的 grounding 在复杂场景「不稳定」，因为预训练对齐偏向「大、亮、居中」的显著物体，会忽略细微但关键的线索（[正文](https://arxiv.org/abs/2510.16290)）。这与监控视角（目标小、画面灰、无显著主体）正好相反。
- 【判断】在没做自建评测前，**假设 VLM 在俯拍远景下能力打对折**，并按「VLM 只做复核、不做发现」来设计。

---

## 4. 开放词表检测 / 分割 / grounding

### 4.1 选型表

| 模型 | 类型 | 关键数字 | 速度 | 许可 | 工程结论 |
|---|---|---|---|---|---|
| **RF-DETR-L** | 实时检测（DINOv2 骨干） | COCO **56.5 AP**（AP50:95）/ 75.1 AP50 | **6.8 ms**（T4, TRT FP16, bs1） | Apache-2.0 | 当前性价比最优的闭集检测器 |
| RF-DETR-N | 同上（小号） | 48.4 AP | 2.3 ms | Apache-2.0 | 边缘可用 |
| YOLO11 / YOLO26 | 实时检测 | YOLO11-X 50.9 AP | 10.5 / 9.6 ms | **AGPL-3.0** | **许可被本仓库策略拒绝** |
| D-FINE-L/X | 实时检测（DETR） | 54.0 / 55.8 AP @124/78 FPS(T4)；+O365 到 57.1/59.3 | 7.5 / 11.5 ms | Apache-2.0 | 已在仓库使用，继续用合理 |
| DEIM | 训练加速 | RT-DETRv2 + DEIM = 53.2 AP，**1 天/4090**，训练时间 −50% | – | Apache-2.0 | **自训场景选它**，不是推理选它 |
| GroundingDINO | 开放词表检测 | 零样本 COCO **52.5 AP**；RefCOCO val 90.56（微调后） | 慢（表内 1.5 FPS 量级） | Apache-2.0 | 只做候选与验证 |
| YOLO-World-L | 实时开放词表 | 零样本 LVIS **35.0 AP** | **52.0 FPS**（离线词表）/ **17.6 FPS**（在线 LVIS 词表），V100 | Apache-2.0 | 词表固定时才实时 |
| OWLv2 | 开放词表检测 | OWL-ST 把 LVIS **rare 从 31.2 → 44.6 AP** | – | Apache-2.0 | rare 仍远低于 common |
| YOLOE-v8-S | 实时开放词表 | 比 YOLO-Worldv2-S **+3.5 AP**（LVIS），训练成本 1/3，T4 快 1.4× | – | 开源 | 2025 后更优的实时 OVD 起点 |
| SAM 2 | 可提示分割 | 图像比 SAM **快 6×**、更准；视频分割交互次数 **少 3×** | 实时流式 | Apache-2.0（代码） | 做掩码/抱持物贴合 |
| Florence-2 | 统一视觉任务 | 序列到序列，检测/描述/定位一把梭 | 中 | MIT | 可做 caption，精度一般 |
| DINOv2 / DINOv3 | 自监督骨干 | DINOv3 用 Gram anchoring 解决密集特征退化 | – | DINOv3 许可需逐权重核对 | 做特征/检索，不做检测 |
| SigLIP 2 | 图文编码器 | 多语言、定位与稠密特征改进 | 快 | Apache-2.0 | 仓库现役 embedding 的上游家族 |

出处：[RF-DETR README](https://github.com/roboflow/rf-detr)（COCO 全 5000 张 val2017、T4+TRT FP16 统一口径测量）、[D-FINE](https://arxiv.org/abs/2410.13842)、[DEIM](https://arxiv.org/abs/2412.04234)、[GroundingDINO](https://arxiv.org/abs/2303.05499)、[YOLO-World](https://arxiv.org/abs/2401.17270)、[OWLv2](https://arxiv.org/abs/2306.09683)、[YOLOE](https://arxiv.org/abs/2503.07465)、[SAM 2](https://arxiv.org/abs/2408.00714)、[Florence-2](https://arxiv.org/abs/2311.06242)、[DINOv3](https://arxiv.org/abs/2508.10104)、[SigLIP 2](https://arxiv.org/abs/2502.14786)。

### 4.2 「持棍的人」「抱箱子的人」到底能不能用文本提示做？

**短答：能生成候选，不能直接判定。** 依据：

1. **开放词表检测器本质是「短语—区域」匹配器**。GroundingDINO 的贡献点之一就是 sub-sentence 级文本特征，用来处理属性/关系（[§3.4](https://arxiv.org/abs/2303.05499)），但它的公开评测仍以**类别名**（COCO/LVIS）和**指代表达**（RefCOCO）为主。**「人 + 持 + 棍」这种三元关系没有标准 benchmark，也就没有可信数字。**
2. **指代表达需要微调才强**：GroundingDINO Swin-L 零样本 COCO 52.5 AP，但在 RefCOCO val 上要**用 RefC 数据微调**才到 90.56。这说明「带属性的指代」和「类别检测」是两个难度档。
3. **稀有类仍然差**：OWLv2 用十亿级自训练把 LVIS rare 从 31.2 提到 44.6 AP——**rare 44.6 依然是「一半会漏」的水平**。
4. **可用工程组合**【判断】：
   - 提示词拆成**名词短语**：`person` + `stick` / `bat` / `knife` / `rifle`，各自出框；
   - 用**几何关联**判定「持有」：手部 keypoint（RTMPose/RTMW）与物体框的距离 + 物体长宽比 + 物体朝向；
   - 用**时序**过滤：物体随人移动（IoU 轨迹一致）超过 N 帧；
   - 最后才让 VLM 在裁剪图上回答「这个人手里拿的是棍状物吗」，并要求给依据。
   - 这样每一环都可单测、可解释、可回归——**比直接问 VLM「有没有人持械」可靠一个量级**。

### 4.3 许可坑（对本仓库是硬约束）

`docs/perception-models.md` 的许可白名单是 Apache/MIT/BSD/ISC/MPL，明确拒绝 AGPL 与 CC-BY-NC。据此：

- **YOLO11 / YOLO26 是 AGPL-3.0**，不能进生产（RF-DETR README 的对比表也标了 AGPL-3.0）。
- **RF-DETR 只有 N/S/M/L 是 Apache-2.0**；Atto/Femto/Pico/XL/2XL 走 **PML 1.0**，商用自托管需企业版授权。**要选就选 N/S/M/L。**
- D-FINE、LW-DETR、GroundingDINO、YOLO-World、OWLv2、SAM2 均为 Apache-2.0。
- DINOv3 的权重许可是「按模型卡」，不能默认商用。

---

## 5. 细粒度动作 / 交互 / 骨架 / 步态

| 任务 | 代表方法 | 公开指标 | 监控视角可落地性【判断】 |
|---|---|---|---|
| 动作识别 | VideoMAEv2-g（64×266） | Kinetics-400 **90.0%** top-1 | 低：K400 是剪辑短视频、主体占画面大 |
| 动作识别 | InternVideo2-6B（16×224） | K400 **92.1%**，SSv2 77.4 | 低：6B 模型无法边缘部署 |
| 时序动作定位 | ActionFormer | THUMOS14 **71.0 mAP@tIoU0.5**；ActivityNet 36.6 avg mAP | 中：需要连续动作片段，适合「抱箱上扶梯」这类有始有终的动作 |
| 骨架动作 | CTR-GCN | NTU-60 X-Sub **92.4** / X-View 96.8 | 中高：**依赖 2D 姿态质量**，远景俯拍是死穴 |
| 骨架动作 | PoseC3D | NTU-60 X-Sub 约 93 | 同上，3D 热图对检测噪声更鲁棒 |
| 步态识别 | GaitBase / OpenGait | 室内好、野外差（作者自述） | 低 + 合规风险高 |
| HOI 检测 | HOTR / QPIC / PViC 系 | HICO-DET 上 mAP 个位数到二十几 | 低：HOI 的谓词空间细、标注少；不如「检测 + 几何」 |

出处：[InternVideo2 表 7](https://arxiv.org/abs/2403.15377)（其中 VideoMAEv2-g 90.0 一行亦出自该表）、[ActionFormer](https://arxiv.org/abs/2202.07925)、[CTR-GCN](https://arxiv.org/abs/2107.12213)、[PoseC3D](https://arxiv.org/abs/2104.13586)、[OpenGait](https://arxiv.org/abs/2211.06597)、[ST-GCN](https://arxiv.org/abs/1801.07455)。

**为什么 HOI 检测器不好用**：HICO-DET 的谓词是 117 类固定集合（hold/hold_with 等），且标注是「人框-物框-谓词」三元组。它的 mAP 计算极严（谓词错即错），公开 SOTA 也远低于检测任务。**做「抱箱子」不如做「person 框与 box 框持续重叠 + 相对位置稳定 + 随人位移」**——三行规则，可解释、可调阈值。

---

## 6. 评估方法学：AUC 为什么不能进产品

### 6.1 产品需要什么指标

| 指标 | 定义 | 为什么必须 |
|---|---|---|
| 事件级 Precision / Recall | 以 IoU≥0.3（或事件中心落在容差窗内）匹配预测区间与真值区间 | 唯一与「值班员看到几条告警」同构的指标 |
| **FA/小时（每路）** | 每路每小时误报条数 | 决定班次是否被淹没；业界可用阈值常在 <1–2 条/路/小时【判断】 |
| **MTTD** | 从事件发生到告警可判读的时延 | 决定是否还能干预 |
| 漏报率（分类别） | 按事件类别统计 | 「持械漏报」和「垃圾满溢漏报」代价不同 |
| 成本/路/小时 | GPU 秒 + token + 带宽 | 决定能不能规模化 |

### 6.2 公开 benchmark 的可用性排序

| Benchmark | 事件级标注 | 多机位 | 与产品接近度 | 说明 |
|---|---|---|---|---|
| **MEVA** | 是（活动检测，多摄像机） | 是 | **高** | IARPA DIVA 项目产物，专为多摄活动检测设计（[mevadata.org](https://mevadata.org/)） |
| **VIRAT** | 是（事件 + 轨迹） | 是 | **高** | 真实室外监控、含背景杂波（[viratdata.org](https://viratdata.org/)） |
| **AI City Challenge** | 视赛道而定 | 是 | 高（交通向） | 含交通流、异常、检索等赛道（[aicitychallenge.org](https://www.aicitychallenge.org/)） |
| **MSAD** | 场景级 | 是（14 场景） | 中高 | 专门解决「跨场景」问题（[arXiv](https://arxiv.org/abs/2402.04857)） |
| UBnormal | 帧级 | 否（合成/半合成） | 中 | 开放集异常（[arXiv](https://arxiv.org/abs/2111.08644)） |
| UCF-Crime | 仅视频级标签 | 否 | 低 | 网络/影视，非监控 |
| ShanghaiTech / Avenue | 帧级 | 否 | 低（已饱和） | 固定机位校园 |
| TRECVID（SED 类任务） | 是 | 视年份 | 高 | 【未核验】本环境取不到当届 task 页，具体指标定义请以 NIST 当届说明为准（[trecvid.nist.gov](https://trecvid.nist.gov/)） |

### 6.3 一份可执行的验收协议（建议写进 `gt_v2` 门禁）

1. **按事件类别分别报 P/R**，不要只报总 AUC。
2. **报 FA/路/小时**：取连续 24 小时真实流（含夜间），统计误报条数。
3. **报 MTTD 的 p50/p95**。
4. **报事件级 IoU 分布**，而不只是「命中/未命中」。
5. **固定阈值后再测**：不允许「按测试集调阈值」——那是 AUC 时代的坏习惯。
6. **跨机位留出**：训练/调参机位与测试机位必须不同（对应 MSAD 的跨场景设定）。

> 与仓库现状的关系：`specs/012` 的 `dr_v1` 只有 60 题、无 10 段 5–15 分钟视频；`specs/013/014` 的 GT 标注未完成。**在拿到事件级 GT 之前，任何「准确率」表述都应保持为 provisional。**

---

## 7. 2025–2026 新方向：streaming / agentic / memory

| 方向 | 代表工作 | 关键结论 | 对我们的意义 |
|---|---|---|---|
| 流式理解 + 分层记忆 | **StreamChat / StreamBench** | 免训练、层级记忆压缩、多轮对话（[arXiv](https://arxiv.org/abs/2501.13468)） | 可参考其「记忆分层」而非其模型 |
| **滑窗基线**（重要） | **SimpleStream** | **只用最近 4 帧**即达 OVO-Bench 67.7% / StreamingBench 80.59%，追平复杂记忆模型（[arXiv](https://arxiv.org/abs/2604.02317)） | **先做对滑窗与触发，再谈记忆** |
| Agentic 流式 | **DeltaStreamer** | 变化感知记忆 + 查询驱动规划 + 定向回放（[arXiv](https://arxiv.org/abs/2610.19849)） | 与本仓库「证据回放/可寻址」方向一致 |
| Agentic 视频理解 | **VideoAgent** | 结构化记忆（事件描述 + 目标跟踪态）+ 工具调用；NExT-QA +6.6%、EgoSchema +26.0%（[arXiv](https://arxiv.org/abs/2403.11481)） | 工具化编排优于端到端大模型 |
| 长视频 grounding | **ExtremeWhenBench** | 85% 失败是「搜索」；检索+定位 6.7×（[arXiv](https://arxiv.org/abs/2606.12300)） | 直接支持 superpod 的「免费信号分段」 |
| 评测 | LVBench / Video-MME / LongVideoBench | 长视频 40–60% 准确率（[LVBench](https://arxiv.org/abs/2406.08035)） | 别把「能答」当「可靠」 |
| 时间概念 | VITATECS | 细粒度时间概念 benchmark（[arXiv](https://arxiv.org/abs/2311.17404)） | 用于自查「模型是否真懂先后」 |

**一句总结**：2025–2026 的学术共识正在从「更大模型 + 更长上下文」转向「**更好的检索 + 更省的调用**」。这与边缘侧工程约束同向，是好消息。

---

## 8. 落地矩阵：今天能做什么

图例：🟢 开源直接落地 ｜ 🟡 必须 VLM 复核 ｜ 🔴 别做全自动

| 场景 | 结论 | 推荐技术组合 | 依据 |
|---|---|---|---|
| **逆行** | 🟢 已落地 | 检测+跟踪+方向状态机（仓库已实现） | `001` 实跑，约 20 s |
| **抛洒物** | 🟢 已落地（固定机位） | MOG2/亮斑 + 检测 + 规则（仓库已实现） | `001` 实跑，约 7 s |
| **异常停车** | 🟢 | 跟踪 + 停留时长状态机 | `013` 停车段状态机 |
| **人流/车流统计** | 🟢 | 2fps 采样 + 切片检测 + 跟踪 | `013`，371/132 与原型一致 |
| **区域闯入** | 🟢 | 脚点包含状态机 + VLM 三态裁决 | `014`，3/3 真实回归 |
| **持械（刀/棍/枪）** | 🟡 | 检测器出 `person`/`knife`/`baton` → 手部 keypoint 关联 → 轨迹一致性 → VLM 裁剪图复核 | §4.2；无公开 benchmark，须自建评测 |
| **抱箱上扶梯** | 🟡 | 检测 `box` + 区域（扶梯 ROI）+ 人箱持续重叠 → VLM 复核「是否抱持」 | HOI 检测器 mAP 太低，规则更稳 |
| **尾随** | 🟡 | 多目标跟踪 + 门禁事件 + 距离/时序规则 → VLM 描述 | 跟踪是主证据，VLM 只补语义 |
| **火焰/烟雾** | 🟢（专用模型） | 火焰/烟雾专用检测器（CNN） | VLM 对火焰的判定不稳定，不要用 VLM 做发现【判断】 |
| **暴力/打架** | 🔴 | 只做「候选 + 人工复核」 | Cerberus recall 48%；工业实测失效（`01` 引 IPVM） |
| **轻生跳桥** | 🔴 | 区域 + 停留 + 翻越姿态 → 人工确认 | 意图类事件，无公开数据支撑自动化 |

### 8.1 「论文 SOTA 但工程不可用」清单

1. **弱监督 VAD 端到端**（VadCLIP/Holmes-VAU）：需每机位重训 + 调阈值，且不报误报率。
2. **VLM 逐帧 VAD**（LAVAD）：每帧一次 caption + LLM，7×24 成本不可行。
3. **长视频端到端问答**：LVBench 40–60%，且「搜索」是瓶颈（ExtremeWhenBench 85%）。
4. **HOI 检测器**：谓词空间固定、mAP 低，不如几何规则。
5. **步态跨摄 ReID**：野外性能差 + 合规高压。
6. **6B 级视频基础模型**（InternVideo2-6B）：精度高但无法边缘/私有化。

### 8.2 与本仓库架构的接口建议【判断】

- **L0/L1（边缘）**：换检测器为 RF-DETR-N/S（Apache-2.0，2.3–3.5 ms@T4）或继续 D-FINE；保持「免费信号分段」（2 fps、切片、零模型调用）。
- **L2（候选）**：弱监督 VAD 只作为**打分器**，不作为告警源；分数进候选队列。
- **L3（云端 VLM）**：Qwen2.5-VL-7B/72B 或 Qwen3-VL，输入 ≤32 帧、≤30 秒窗口，输出必须带「原话 + 依据帧」。
- **门禁**：事件级 P/R + FA/路/小时 + MTTD 进 `gt_v2`；没有 GT 就写 provisional。

---

## 9. 参考清单（全部为本轮实际打开过的页面）

**VAD**
- VadCLIP — https://arxiv.org/abs/2308.11681 · https://github.com/nwpu-zxr/VadCLIP
- LAVAD — https://arxiv.org/abs/2404.01014 · https://lucazanella.github.io/lavad/
- Holmes-VAU — https://arxiv.org/abs/2412.06171
- MSAD — https://arxiv.org/abs/2402.04857
- UBnormal — https://arxiv.org/abs/2111.08644
- XD-Violence — https://arxiv.org/abs/2007.04687
- UCF-Crime — https://arxiv.org/abs/1801.04264
- EventVAD — https://arxiv.org/abs/2504.13092
- Flashback — https://arxiv.org/abs/2505.15205
- AnomalyRuler — https://arxiv.org/abs/2407.10299
- LaGoVAD — https://arxiv.org/abs/2503.13160
- Hawk — https://arxiv.org/abs/2405.16886
- ProDisc-VAD — https://arxiv.org/abs/2505.02179
- Cerberus — https://arxiv.org/abs/2510.16290
- AnyAnomaly — https://arxiv.org/abs/2503.04504
- VAU-R1 — https://arxiv.org/abs/2505.23504 ；Vad-R1 — https://arxiv.org/abs/2505.19877
- 综述：Quo Vadis, Anomaly Detection? — https://arxiv.org/abs/2412.18298
- MGFN — https://doi.org/10.1609/aaai.v37i1.25112

**Video-LLM**
- Qwen2.5-VL — https://arxiv.org/abs/2502.13923；Qwen3-VL — https://arxiv.org/abs/2511.21631
- InternVL2.5 — https://arxiv.org/abs/2412.05271；InternVL3 — https://arxiv.org/abs/2504.10479；InternVL3.5 — https://arxiv.org/abs/2508.18265
- VideoLLaMA3 — https://arxiv.org/abs/2501.13106；LongVA — https://arxiv.org/abs/2406.16852
- Video-XL — https://arxiv.org/abs/2409.14485；LLaVA-OneVision — https://arxiv.org/abs/2408.03326
- Gemini 2.5 — https://arxiv.org/abs/2507.06261；Cosmos-Reason1 — https://arxiv.org/abs/2503.15558；Molmo — https://arxiv.org/abs/2409.17146
- Video-MME — https://arxiv.org/abs/2405.21075；LVBench — https://arxiv.org/abs/2406.08035；LongVideoBench — https://arxiv.org/abs/2309.16956
- VITATECS — https://arxiv.org/abs/2311.17404；TimeChat — https://arxiv.org/abs/2312.02051
- ExtremeWhenBench — https://arxiv.org/abs/2606.12300

**开放词表 / 检测 / 分割**
- GroundingDINO — https://arxiv.org/abs/2303.05499；YOLO-World — https://arxiv.org/abs/2401.17270
- OWLv2 — https://arxiv.org/abs/2306.09683；YOLOE — https://arxiv.org/abs/2503.07465
- Florence-2 — https://arxiv.org/abs/2311.06242；SAM 2 — https://arxiv.org/abs/2408.00714
- DINOv2 — https://arxiv.org/abs/2304.07193；DINOv3 — https://arxiv.org/abs/2508.10104；SigLIP 2 — https://arxiv.org/abs/2502.14786
- D-FINE — https://arxiv.org/abs/2410.13842；DEIM — https://arxiv.org/abs/2412.04234
- RF-DETR — https://github.com/roboflow/rf-detr · https://arxiv.org/abs/2511.09554

**动作 / 骨架 / 步态**
- VideoMAE V2 — https://arxiv.org/abs/2303.16727；InternVideo2 — https://arxiv.org/abs/2403.15377
- ActionFormer — https://arxiv.org/abs/2202.07925
- ST-GCN — https://arxiv.org/abs/1801.07455；CTR-GCN — https://arxiv.org/abs/2107.12213；PoseC3D — https://arxiv.org/abs/2104.13586
- OpenGait / GaitBase — https://arxiv.org/abs/2211.06597

**Benchmark**
- VIRAT — https://viratdata.org/；MEVA — https://mevadata.org/；AI City — https://www.aicitychallenge.org/；TRECVID — https://trecvid.nist.gov/

**流式 / Agent**
- VideoAgent — https://arxiv.org/abs/2403.11481；StreamChat — https://arxiv.org/abs/2501.13468
- SimpleStream — https://arxiv.org/abs/2604.02317；DeltaStreamer — https://arxiv.org/abs/2610.19849

---

## 10. 本报告的不确定性清单（请勿当作已验证结论）

1. **S3R / UR-DMU / RTFM 的原始论文未逐篇打开**，其数字取自 VadCLIP、Holmes-VAU、ProDisc 的对比表，可能有 0.1–1 个点的复现差异。
2. **per-video false alarm / FA per hour 无公开数据**——不是「论文说没有」，而是「本轮抽查的论文都没报」，反例可能存在。**同样地，未找到专门审计 pooled AUC 聚合方式的 2026 论文**（见 §2.3 末段），相关批评只有间接来源。
3. **TRECVID SED 的当届指标定义未核验**（页面 404 / JS 渲染），只确认了 TRECVID 站点在线。
4. **监控视角退化没有公开定量结果**，§3.5 的「打对折」是判断而非测量。
5. **InternVL3.5 的多列数值未逐列对齐**，只给出区间。
6. **DINOv3 的参数量与许可**未核验到具体权重卡。
7. 所有【推算】项（token 数、口径换算）都可复算，公式已给出。
