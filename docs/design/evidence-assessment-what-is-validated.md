# 证据评估：前面那些方法，到底哪些被验证过、作用如何

**日期**: 2026-11-24
**性质**: 诚实证据分级。回应「别一套一套的结果没有效果」。
**立场**: 前面四篇大量是**设计**，不是本系统验证过的结论。本篇区分「外部学术界验证 / 本 repo 真实跑过 / 纯设计」三层，并列出**负面与谨慎证据**。外部来源为不可信网络数据，仅作证据引用。

---

## 0. 先认账 + 纠正一个过度断言

- 前面的子模/EIG/DBN/Allen/全局实体/SR/ReID 框架，**大部分在本系统是设计，未验证**。怀疑合理。
- **纠正**：数学篇我说「信息价值 F 是子模，贪心有 (1−1/e) 保证」——**说过头了**。CMU Krause 等的报告明确指出：**「Bayesian A-、D-、E-optimality 一般不是子模的」**，只有在特定条件（如 conditional suppressor-freeness / 近独立观测结构）下才成立。所以 (1−1/e) 保证**有条件**，不是普适。子模贪心对「近独立候选窗的互信息」近似成立，但对一般贝叶斯实验设计目标不成立。([CMU-ML-07-108](http://reports-archive.adm.cs.cmu.edu/anon/anon/home/ftp/home/anon/usr/ftp/ml2007/CMU-ML-07-108.pdf))

---

## 1. 三层证据分级

### A. 外部学术界验证过（有真实出处，含负面发现）

| 方法 | 证据 | 作用 | 谨慎 |
|---|---|---|---|
| **SR 助检测** | Bistroń & Piotrowski 2023（Real-ESRGAN + Faster R-CNN）：退化（模糊/噪声/压缩）下 SR **显著提升检测 precision/mAP（多数干扰场景）** ([MDPI e25020284](https://ouci.dntb.gov.ua/en/?backlinks_to=10.3390%2Fe25020284)) | 真实有效 | 「多数」非全部；助**检测**≠助**身份**；非盲 SR 有 domain-gap，现代 VSR 上性能下降（[VSR thesis](https://core.ac.uk/download/590921776.pdf)）|
| **跨分辨率 ReID** | CR-ReID（ICML 2026）：LR query vs HR gallery 分辨率差导致特征失配；**SR/分辨率不变学习增加复杂度、未必直接解决失配**；分辨率诱导偏移是结构化语义方向 ([ar5iv 2510.00936](https://ar5iv.labs.arxiv.org/html/2510.00936)) | 问题被证实很难 | **SR 不是 ReID 的干净解**——印证我对 SR↔ReID 耦合的警告 |
| **低清/航拍 ReID** | UAV ReID survey：航拍/低清匹配**显著难于常规监控** ([ScienceDirect S1077314224003424](https://www.sciencedirect.com/science/article/pii/S1077314224003424)) | 难是共识 | SD 站台机位 ReID 退化是真实风险 |
| **MTMCT 跨机位跟踪** | Tseng/Su/Lin 2025（YOLOv9+attention）：**真实动态环境跟踪仍困难**，attention 提升精度 ([Multimedia Tools Appl 2025](https://scholar.ntpu.edu.tw/zh/publications/enhancing-multi-target-multi-camera-vehicle-tracking-with-yolov9-/)) | 有进展 | 真实世界仍未解决 |
| **主动感知/信念规划** | UTS thesis：信息增益驱动 belief space planning，**维数灾** ([UTS thesis](https://opus.cloud1.lib.uts.edu.au/bitstream/10453/187551/1/thesis.pdf)) | 框架成立 | 计算重，需近似 |
| **子模传感器布点** | Krause/Guestrin：近独立结构下子模+贪心有效，**但一般贝叶斯目标非子模** ([CMU-ML-07-108](http://reports-archive.adm.cs.cmu.edu/anon/anon/home/ftp/home/anon/usr/ftp/ml2007/CMU-ML-07-108.pdf)) | 有条件有效 | 保证有条件，非普适 |

### B. 本 repo 真实跑过（但**全部无独立 GT**，只是执行/覆盖改善，非准确率）

| 项 | 真实证据 | 诚实 limit |
|---|---|---|
| 054 精准/提速 | subway_30m 墙钟 812→103s（7.87×）、主输入 -88.7%、WS -98.5%（[054 validation §3](../../specs/054-investigation-precision-speed-scale/validation.md)）| **细看覆盖率仍 10.7%**，sufficient=False；无 GT |
| station_congestion | 22 段 LTA 真实素材跑通，占用估计/相对分级 | **占用是估计非精确人数；无 GT，不宣称拥堵检出率** |
| 055 多视频 | 真实 3/4 子勘查完成、融合 3 事件、token 记账 | 案卷正文空、1/4 失败、**无 GT** |
| **ReID（omni_v1）** | **实测失败**：人物裁片余弦中位 0.887–0.919 > 0.86 阈值，「谁都像谁」（[film/merge.py:32](../../src/panoptes/film/merge.py#L32)）| **现有向量空间不能判别身份**——这是已证的负面结果 |
| SR | **未实现、未验证** | 无 |
| 四级实体模型 | 单元/契约测试绿 | 机位内逻辑验证；**跨视频全局同一性无真实 GT 验证** |

### C. 纯设计，本系统未验证（前面四篇的主体）

DBN 全局实体信念、跨机位 EIG 主动规划、Allen 区间因果推理、信念地图、跨视频对象搜索、专用 ReID 后端接线、SR enhance 步——**都是设计，没有本系统真实效果数据**。

---

## 2. 诚实风险排序（在「这批 SD 站台监控」上）

**大概率有用（外部强证据 + 本 repo 已部分验证）**：
- LPT 调度并行（Graham 界成熟，repo 已在用 lpt_greedy）——压墙钟，确定性收益。
- 免费信号变点/分时段候选（station_congestion 已真实跑通）——零 token 覆盖。
- SR 助**检测/观看**（MDPI 实证）——但标 enhanced、不造证据。
- 054 式去空转/保 KV Cache/瘦身——本 repo 已真实验证提速。

**风险高 / 未证（外部证据显示难，本 repo 未验证或已失败）**：
- **跨机位 ReID 同一性**：omni_v1 已实测失败；专用 ReID 在 SD 低清上仍退化（CR-ReID/UAV 证据）。**这是你「黄衣可能不是同一人」担忧的命门，最该先验证而非先建。**
- **SR 助身份判别**：CR-ReID 证据表明 SR 未必解决分辨率特征失配，可能增复杂度。
- **EIG/DBN 主动规划**：似然模型需校准，无 GT 无法确认是否真改善；维数灾。
- **Allen 因果推理**：因果链是假设，无 GT 不宣称准确率。

---

## 3. 证据先行的建议（别整套建）

1. **不要一次性建完整栈**。先在**真实素材 + 独立 GT** 上做小消融，逐件验证。
2. **最该先验证的一件事**：拿这批 SD 站台机位，标注一小批**跨机位同一人 GT**，测「专用 ReID（OSNet/TransReID）到底能不能区分黄衣 A vs 黄衣 B」。因为 omni_v1 已失败，这是整个跨视频分辨的**地基是否成立**的问题——地基不成立，上层因果/搜索都白搭。
3. **SR 验证要测下游任务**（检测 mAP / ReID 准确率），不只 PSNR/观感；并测「SR 是否制造虚假外观相似」。
4. **复用 repo 已有评测设施**：042 外部锚点、044 benchmark、`scripts/eval_*`、054 §3 前后对照范式。
5. **每件给「有效/无效/不确定」三态结论**，无 GT 一律 provisional（宪法 VI）。无效就砍，不堆框架。

---

## 4. 一句话

> 这些方法**在学术界有真实验证**（SR 助检测有实证、LPT/子模有条件保证、主动感知/MTMCT 是活跃领域），**但都有谨慎边界**：子模性不普适（我纠正了）、跨分辨率 ReID 很难且 SR 不是干净解、SD 低清 ReID 退化、MTMCT 真实世界仍难。
> **本 repo 真实验证的只有执行/覆盖改善（054 提速、station_congestion 跑通），全部无 GT；ReID 用 omni_v1 已实测失败；DBN/EIG/Allen/SR/全局实体都是未验证设计。**
> 所以正确做法不是堆框架，而是**证据先行**：先标一小批跨机位同一人 GT，验证专用 ReID 在这批 SD 机位能否真正区分个体——地基成立再建上层，无效就砍。