# 学术 SOTA 补充篇：VAD 事件级评估 / Video-LLM 许可与长视频 / 具身行为 / 专用检测 / 数据集许可

> **本文是 `02-academic-sota.md` 的补充篇，不是替代篇。** 主篇覆盖了 VAD 三大路线、Video-LLM 主表、开放词表检测主表、落地矩阵。本篇只补主篇**未覆盖或结论需要修正**的部分。
> 调研时间：2026-10-31。检索通道：arXiv 全文（`arxiv.org/html`）+ arXiv 检索页 + HuggingFace Model API（`huggingface.co/api/models`）+ 官方项目页/GitHub + 期刊原文。
> **本轮 `web_search` / `web_fetch` 均可用**，与主篇撰写时的环境不同。主篇 §10 列出的不确定性清单中，第 1、2、6、7 条在本篇得到部分或全部解决，第 4 条仍无公开数据。
> 交叉引用：`01-industry-platforms.md`（厂商边界）、`03-cross-camera-reid.md`（跨摄 ReID）、`05-prediction.md`（预判红线）、`06-engineering-runtime.md`（运行时/成本）、`docs/perception-models.md`（许可白名单）。

---

## 0. 本篇的证据分级与阅读方式

沿用主篇标记法：**【论文原文】**＝摘自论文正文/摘要的原话或原结论；**【论文表格】**＝摘自论文表格的数值，口径以该论文为准；**【API 实测】**＝本轮通过 HuggingFace Model API / GitHub API 实测得到的字段值（如 `license` tag）；**【推算】**＝本报告按公式算出来的数，公式写在正文，可复算；**【未核验】**＝取不到原页或论文未报，按「未知」处理；**【判断】**＝作者基于上述证据的工程推断，不是论文结论。

**本篇的核心增量（与主篇结论有出入的地方，标 ⚠️）**：

1. ⚠️ **「VAD 没有报警时刻评估」这个主篇结论需要修正。** `Rethinking VAD` (arXiv:2505.19022) 提出 **LaAP（Latency-aware Average Precision）**，本领域**第一个显式奖励早期检测的指标**，配套开源实现与两个「困难正常样本」基准 UCF-HN / MSAD-HN。主篇写于网络不可用时未核实到这篇。
2. ⚠️ **「Real-IAD 是视频 VAD 数据集」是分类错误。** Real-IAD / Real-IAD D³ 是**工业异常检测（IAD）**的 2D/3D 图像与点云数据集，与视频异常检测无关；排进 VAD 选型表会引入完全不相关的评测面。
3. ⚠️ **「TEAD」归属需澄清。** VAD 语境下它实际以 `TEVAD`（Transformer-Enhanced VAD）出现，**没有以 TEAD 为主名且被主流综述收录的代表作**。
4. ⚠️ **「DAEMON」「SN-VA」未定位到监控视频异常检测语境的对应数据集。** DAEMON 同名论文是网络安全方向（dynamic auto-encoders for contextualised anomaly detection）；两者**无可核验公开页面**，不应写进正式选型表。
5. **HourVideo 是最重磅的能力天花板证据**：Gemini 1.5 Pro 仅 **37.3%**，人类专家 **85.0%**，GPT-4 与 LLaVA-NeXT「仅略优于随机猜测」（[项目页](https://hourvideo.stanford.edu/)）。
6. **开放词表 HOI 检测天花板 44.43 mAP**（DA-HOI，HICO-DET UV 协议），传统闭集公开 SOTA 仅约 **27 mAP**（[SOTA2 榜](https://www.sota2.com/research/sota/human-object-interaction-detection-on-hico-det-uv)）。坐实主篇「HOI 检测器不如几何规则」的判断。
7. **StreamBridge 权重不发布**（代码 ASCL，数据集 CC-BY-NC-ND 4.0），是「论文宣称可流式 ≠ 可用」的典型案例。

---

## 1. 结论速览（本篇 11 条）

1. **LaAP 是目前唯一把「早报警」写进指标的 VAD 评估方法**，且它揭示了一个残酷事实：在 UCF-Crime 上，**AUC 排名与 LaAP 排名严重不一致**——MGFN 的 AUC 仅 0.820（弱监督组最低），LaAP 却达 0.761（弱监督组最高）；TEVAD 的 AUC 0.874，LaAP 仅 0.599。**只报 AUC 会把「报得早」和「报得晚」的方法排成同一档**（[表](https://arxiv.org/html/2505.19022v2)）。**且它已开源可商用**：代码 **MIT License**，只需 numpy + sklearn；两个困难正常基准 UCF-HN / MSAD-HN 是 **CC BY-NC 4.0**（**数据不可商用，代码可商用**），仓库 `github.com/Kamino666/RethinkingVAD`。
2. **「场景过拟合」被量化了**：在 UCF-HN 上，主流方法的 FAR 从原测试集的 0.005–0.055 暴涨到 0.180–**1.000**；MSAD-HN 上 MGFN 的 FAR@0.5 = **1.000**（原测试集 0.565）。**换机位就换分布，这条已被实验证明，不再是「判断」。**
3. **VAD 仍然没有「误报/小时（FA/hour）」这个产品指标。** LaAP 解决的是「早不早」，**不解决「一天报几次错」**；LaAP 的作者自己也只报 FAR（帧级比例）而非 FA/hour。**这一条在本轮仍未被解决，是本领域最大的方法学空白。**
4. **HF2-VAD 的真实定位是「无监督重构+预测混合」（ICCV 2021），不是 CVPR 2024 的新方法**；其公开数字是 UCSD Ped2 **99.31 AUROC** / CUHK Avenue **91.1**。作者自述的失效点是**远距离小目标的光流幅值太小**——这正是监控场景。
5. **STG-NF 是骨架路线里唯一值得记住的**：零样本设定下 ShanghaiTech **85.9**、UBnormal **71.8**，但 **UCF-Crime 仅 51.6**（接近随机 0.5）。**骨架在监控远景下基本失效**，这不是模型问题，是信息问题。
6. **Video-LLM 许可证实测结果（【API 实测】）**：Qwen 全系（Qwen2-VL / Qwen2.5-VL / Qwen3-VL）**全部 Apache-2.0**；VideoLLaMA3-7B **Apache-2.0**；InternVL3-8B **Apache-2.0**、InternVL2.5-8B **MIT**；MiniCPM-V-4.5 **Apache-2.0**；LLaVA-Video-7B **Apache-2.0**；VideoChat2_stage3_Phi3 **Apache-2.0 但 gated**；VideoChat-Flash **Apache-2.0**；Phi-4-multimodal **MIT**。**唯一需要特别注意的是 InternVL3 的 `-hf` 变体是 `other`（Qwen License），非 Apache。**
7. **Qwen2.5-VL 的硬上限是 768 帧 / 24,576 视频 token**（论文明确：所有 benchmark 上限均为 768 帧）。这意味着**「原生支持数小时视频」是营销表述，不是单次调用的能力**。单次调用上限约 **768 帧**，即 1 fps 下约 12.8 分钟、2 fps 下约 6.4 分钟。
8. **Qwen2.5-VL 的时序定位水位**：Charades-STA mIoU **43.6（7B）/ 50.9（72B）**，GPT-4o 35.7。**mIoU ≈ 0.5 意味着定位区间与真值只重合一半。**
9. **流式 VLM 的现状是「架构可抄、权重拿不到」**：StreamBridge（NeurIPS 2025，Apple）开源了框架与合成数据但**不发权重**（版权原因）；LiveCC 开源了代码与数据管线，权重走 HF。**两条路都要自己训。**
10. **跌倒检测的真实瓶颈是「距离 + 光照」，不是模型精度。** 单板机方案在 >3 m 距离时漏报显著上升，21 个漏报中 11 个发生在 15 lux、**81% 的漏报发生在 >3 m**。所有「98% 准确率」都建立在 3 m 内、100 lux 以上的受控条件下。
11. **人群密度估计（SOTA）是离线图像任务，不是视频任务**：PCC-Net 在 UCF_CC_50 上 MAE **240.0**，运行时 **89 ms**。**精度换算到「人数」是 ±200 级别的误差量级**，且需要透视图（perspective map）作为额外输入——固定监控机位用不上。

---

## 2. A 段补漏：视频异常检测的指标方法学与补漏方法

### 2.1 LaAP：把「早报警」写进指标（arXiv:2505.19022，MIT 代码）

这是本篇对主篇最重要的修正。**论文核心论点（原文摘要）**：「existing metrics fail to reward early detection of anomalies」。论文提出三样东西：**Prob-AUC / Prob-AP**（多轮标注得到概率真值，缓解单一标注偏差）、**LaAP**（奖励早期且准确的检测）、**UCF-HN / MSAD-HN**（两个「困难正常样本」基准，测场景过拟合）。

**LaAP 的形式化定义（【论文原文】+ 复述）**：传统 AP 的横轴是 Recall，LaAP 换成 **LaRecall**，后者对检测时刻做时间衰减：

$$\mathrm{LaAP} = \int_0^1 \mathrm{LaRecall}(\tau)\, d\mathrm{P}(\tau)$$

计算四步：① **阈值化** $\bar y_i^j = \mathbf{1}(\hat y_i^j \ge \tau)$；② **稀疏采样**，相邻采样点间隔至少 $\phi$（默认 **16**），避免对连续重复帧反复计分——**这一步同时惩罚「一个事件报 100 次」**；③ **时间衰减打分**，检测位置归一化到异常区间 $\Delta_k^j=(t_{det}-t_{start})/(t_{end}-t_{start})$，Sigmoid 型衰减 $s(\Delta)=1-\frac{1}{1+\exp[-\beta(2\Delta-1)]}$，异常开始后越早检测得分越接近 1；④ **跨视频聚合**，采样点用指数权重 $w(k)=\alpha^k$（默认 $\alpha=2$）。

**默认参数及其含义**（论文给出，可直接用于我们的门禁脚本）：

| 参数 | 默认 | 含义 | 论文给出的行为 |
|---|---:|---|---|
| $\phi$ | 16 | 采样点最小间隔（帧） | 防重复计分 |
| $\alpha$ | 2 | 指数权重底 | 第 6 个采样点后权重 < 1% |
| $\beta$ | 7 | Sigmoid 陡峭度 | 异常开始前 34% 区间内得分 > 0.9 |

**LaAP 有效性的证明实验（【论文表格】）**：作者只重排异常区间内的分数（不改变幅值），AUC 与 AP 保持不变，LaAP 随检测时刻变化：

| 方法 | 分数重排 | AUC | AP | LaAP |
|---|---|---:|---:|---:|
| VadCLIP | 提前 (Desc.) | 0.900 | 0.486 | **0.783** |
| VadCLIP | 原始 (Ori.) | 0.900 | 0.486 | 0.740 |
| VadCLIP | 推后 (Asc.) | 0.900 | 0.486 | **0.675** |
| PEL | 提前 | 0.886 | 0.439 | 0.744 |
| PEL | 原始 | 0.886 | 0.439 | 0.727 |
| PEL | 推后 | 0.886 | 0.439 | 0.645 |

**这张表就是「帧级 AUC 与事件级可用性差距」最干净的实证。** 同样的模型、同样的分数集合，只是报警时刻挪了挪：AUC 一个点没变，LaAP 掉了 10.8 个点。**论文宣称**：「AUC/AP 对时间位置不敏感，而 LaAP 能区分早期和晚期检测。」

**10 个 SOTA 方法的 AUC vs LaAP 对照（UCF-Crime，【论文表格】）**：

| 方法 | 监督 | AUC | AP | ProbAUC | ProbAP | **LaAP** |
|---|---|---:|---:|---:|---:|---:|
| Random | – | 0.499 | 0.075 | 0.500 | 0.135 | 0.129 |
| RTFM | 弱监督 | 0.835 | 0.239 | 0.864 | 0.434 | 0.480 |
| MGFN | 弱监督 | 0.820 | 0.216 | 0.868 | 0.428 | **0.761** |
| PEL | 弱监督 | 0.890 | 0.305 | 0.875 | 0.495 | 0.727 |
| UR-DMU | 弱监督 | 0.887 | 0.275 | 0.889 | 0.489 | 0.693 |
| VadCLIP | 弱监督 | 0.889 | 0.254 | 0.908 | 0.542 | 0.740 |
| TEVAD | 弱监督 | 0.874 | 0.265 | 0.861 | 0.455 | **0.599** |
| CLIP-TSA | 弱监督 | **0.900** | 0.272 | 0.920 | 0.526 | 0.695 |
| LAVAD | 零样本 | 0.856 | 0.336 | 0.847 | 0.491 | 0.592 |
| GlanceVAD | Glance 监督 | **0.937** | **0.484** | 0.902 | **0.612** | **0.818** |
| HolmesVAU | 全监督 | 0.893 | 0.321 | **0.921** | **0.610** | 0.800 |

**读表要点**：**AUC 第一（CLIP-TSA 0.900）的 LaAP 只有 0.695**，而 AUC 倒数第二（MGFN 0.820）的 LaAP 高达 0.761 —— **只看 AUC 会选错方法**；**GlanceVAD 同时拿下 AUC 与 LaAP 双第一**（0.937 / 0.818），是本篇找到的「唯一在两个指标上都第一」的方法，值得单独跟进；LAVAD 的 AUC 0.856 → LaAP 0.592，是**所有方法里 AUC→LaAP 跌幅最大的**（−26.4%），免训练 VLM 路线在及时性上劣势明显（LLM 逐帧推理天然慢）。

**MSAD 上的对照（【论文表格】）**：

| 方法 | AUC | ProbAUC | AP | ProbAP | LaAP |
|---|---:|---:|---:|---:|---:|
| RTFM | 0.868 | 0.870 | 0.662 | 0.665 | 0.713 |
| MGFN | 0.850 | 0.849 | 0.633 | 0.626 | 0.664 |
| PEL | 0.873 | 0.873 | 0.676 | 0.683 | 0.729 |
| UR-DMU | 0.873 | 0.873 | 0.697 | 0.678 | **0.729** |
| VadCLIP | **0.878** | 0.869 | 0.597 | 0.557 | **0.665** |

**UR-DMU 与 VadCLIP 的 AUC 几乎相同（0.873 vs 0.878），LaAP 却差 6.4 个点（0.729 vs 0.665）** —— 这是「AUC 掩盖及时性差异」在两个具体方法上的直接读数。

**LaAP 的适用限制（重要）**：论文假设**一个视频只有一个异常事件**，因此**没有在 XD-Violence 上计算 LaAP**（该数据集大量视频经重度剪辑、含多个逻辑无关事件）。多事件视频需先按事件拆分再算。**我们的场景（长时监控流、多事件）正好落在 LaAP 不适用的区域——这是必须自己扩展的地方。**

**Prob-AUC 的意义**：多轮标注得到概率真值 $\tilde y_i^j \in [0,1]$（该帧在不同轮标注中被判为异常的比例），算期望形式混淆矩阵；论文用几何解释 $\mathrm{ProbAUC/AP} = \frac{\text{Yellow Area}}{\text{Yellow Area} + \text{Red Area}}$。硬标签退化时 ProbAUC = AUC、ProbAP = AP。**它解决的是「不同标注员对异常起止点看法不同」——在监控场景里这是常态而非例外。**

### 2.2 场景过拟合的量化（UCF-HN / MSAD-HN）

**两个基准的构造**（【论文原文】）：从 UCF-Crime / MSAD **训练集**的异常视频中人工挑关键帧（不含异常事件、无运动模糊、尽量无水印，每视频只选一帧）→ 用**视频扩散模型**生成同一场景中的正常行为 → 质量不佳的重生成并人工剔除持续伪影帧 → 人工检查视觉真实性。生成视频长度 **10–16 秒**；规模：**UCF-HN = 100 段**，**MSAD-HN = 67 段**。

**FAR 对照表（【论文表格】，这是本篇最有工程价值的数字）**：

*UCF-HN（UCF-Crime 训练场景的合成正常视频）*

| 方法 | 监督 | 原 UCF FAR@0.5 | 原 UCF FAR@0.8 | **UCF-HN FAR@0.5** | UCF-HN FAR@0.8 |
|---|---|---:|---:|---:|---:|
| CLIP-TSA | 弱 | 0.055 | 0.034 | **1.000** | **1.000** |
| RTFM | 弱 | 0.129 | 0.049 | 0.823 | 0.625 |
| PEL | 弱 | 0.005 | 0.001 | 0.562 | 0.393 |
| VadCLIP | 弱 | 0.024 | 0.008 | 0.442 | 0.292 |
| MGFN | 弱 | 0.033 | 0.012 | 0.300 | 0.294 |
| UR-DMU | 弱 | 0.011 | 0.002 | 0.180 | 0.171 |
| GlanceVAD | Glance | 0.016 | 0.003 | 0.219 | 0.129 |
| HolmesVAU | 全 | 0.005 | 0.000 | **0.136** | **0.000** |

*MSAD-HN*

| 方法 | 原 MSAD FAR@0.5 | 原 MSAD FAR@0.8 | **MSAD-HN FAR@0.5** | MSAD-HN FAR@0.8 |
|---|---:|---:|---:|---:|
| RTFM | 0.050 | 0.020 | 0.236 | 0.046 |
| PEL | 0.001 | 0.000 | 0.145 | 0.063 |
| VadCLIP | 0.077 | 0.050 | **0.866** | **0.604** |
| MGFN | 0.565 | 0.382 | **1.000** | **1.000** |
| UR-DMU | 0.136 | 0.064 | 0.700 | 0.676 |

**汇总结论（【论文原文】）**：在 UCF-HN / MSAD-HN 上平均，阈值 0.5 时 FAR **增加 42%**，阈值 0.8 时 **增加 36%**，部分方法超过 70%。**这是本篇最该写进工程文档的一条**：主篇 §3.5 说「假设 VLM 在俯拍远景下能力打对折」没有数据支撑；现在有了——**不是打对折，是 FAR 涨 42 个百分点，极端情况从 0.005 涨到 0.136–1.000。**

**合成域差距排查（论文做得对，值得学）**：为排除「高 FAR 只是真实 vs 合成的域差距」，作者让在 UCF-Crime 训练的模型去测 **MSAD-HN**（该场景未出现在 UCF 训练集中）：

| 测试集 | RTFM | PEL | VadCLIP | MGFN |
|---|---:|---:|---:|---:|
| UCF / UCF-HN | 0.129 / 0.823 | 0.005 / 0.562 | 0.024 / 0.422 | 0.033 / 0.300 |
| **MSAD-HN** | **0.282** | **0.124** | **0.201** | **0.116** |

MSAD-HN 上的 FAR 明显低于对应的 UCF-HN。**结论：高 FAR 主要来自「与训练场景相关的过拟合」，而非普遍的合成域差距。** 合成质量指标也支持这点：FID / FVD 均为 UCF-HN / MSAD-HN 优于 UBNormal（149.5 / 530.2 与 140.4 / 461.0 vs 202.6 / 698.0），说明这两个基准与真实监控视频的分布差距比已有的 3D 动画方案更小。

**ShanghaiTech 重划分实验（【论文表格】）**：训练场景 01–06，easy test = 场景 11/12/13，hard test = 场景 01–06 但正常/异常属性反转：

| 模型 | easy test AUC | hard test AUC | easy FAR@0.5 | hard FAR@0.5 |
|---|---:|---:|---:|---:|
| PEL | 94.55 | **16.35** | 0.38 | **44.10** |
| VadCLIP | 77.13 | **36.46** | 17.53 | **53.86** |

**AUC 掉 16–36 个点，FAR 升到 44–54%。** 注意 PEL 在 easy test 上 AUC 94.55（远高于 VadCLIP 的 77.13），一到 hard test 就崩到 16.35（低于随机 0.5，意味着**系统性反向**）。**在公开 benchmark 上 AUC 更高的方法，在跨场景上可能完全反向。**

**许可与可用性（【API 实测】）**：

| 项目 | 许可 | 商用 | 说明 |
|---|---|---|---|
| `RethinkingVAD` 代码（`laap.py`, `prob_auc_ap.py`） | **MIT** | ✅ 可商用 | 只依赖 numpy + sklearn |
| UCF/MSAD/XD 重新标注；UCF-HN / MSAD-HN 视频 | **CC BY-NC 4.0** | ❌ 不可商用 | 仅用于评测（数据在 ModelScope / HF） |

**我们的用法建议**【判断】：**代码直接进我们的 `gt_v2` 门禁**（MIT 允许）；**基准视频不要拿去做产品训练**（NC 限制），但**可以拿来做「场景过拟合体检」——只用于内部诊断、不用于交付物**。若担心合规，可自行用同类流程（关键帧 + 扩散模型）生成自己的困难正常集。

### 2.3 补漏方法逐个核实

#### UR-DMU（AAAI 2023）— 已核实开源，许可宽松

- **论文**：「Dual Memory Units with Uncertainty Regulation for Weakly Supervised Video Anomaly Detection」，Hang Zhou, Junqing Yu, Wei Yang，AAAI 2023, vol 37, no 3, pp 3769–3777。**官方仓库**：`github.com/henrryzh1/UR-DMU`（7 次提交，最后更新 2025-01-06），**License: MIT**（社区 fork 的镜像页均显示 MIT）。
- **训练依赖**：**使用预抽取的 I3D 特征**——UCF-Crime 用 10-crop I3D，XD-Violence 用 5-crop I3D，仓库提供 `feature_extract` 脚本。这是主篇 §0 提醒 1 的又一例证：**论文里跑的表是「在预抽取特征上」的结果。**
- **指标**：UCF-Crime AUC 0.887 / LaAP 0.693；XD-Violence AUC 0.940 / AP 0.817（【论文表格】，口径为 RethinkingVAD 复现）。
- **工程判定**：🟡 **需改造**。代码质量可用，但**它是一个「特征级 MIL 模型」，不是端到端视频模型**。落地必须自建 I3D 特征提取流水线，且每个机位都要重训。**推荐用法：不做告警源，只作为「弱监督打分器」接在候选段后。**

#### HF2-VAD（ICCV 2021）— 定位澄清

- **论文**：「A Hybrid Video Anomaly Detection Framework via Memory-Augmented Flow Reconstruction and Flow-Guided Frame Prediction」，arXiv:2108.06852，ICCV 2021。**注意：不是 CVPR 2024。** **方法**：ML-MemAE-SC（多级记忆自编码器 + 跳连）做**光流重建**，再用 CVAE 基于**重建后的光流**预测未来帧，两个误差都用作异常线索。**公开数字（【论文表格】）**：UCSD Ped2 **99.31 AUROC**、CUHK Avenue **91.1**。代码：`github.com/LiUzHiAn/hf2vad`。
- **作者自述的失效点（关键）**：「Fails on far-away objects due to small absolute optical flow values」——**远距离目标的光流幅值太小，重建误差不显著**，这正是监控俯拍远景的核心失效模式。衍生工作 HF²-VAD_AD 是其在自动驾驶视角的变体（arXiv:2406.06423），说明思路被延续但未成为监控主流。
- **工程判定**：🔴 **论文阶段别碰**。2021 年的方法，目标是「学正常的光流模式」，需要目标场景的正常数据训练，且远距离失效已被作者承认。**监控远景下不要用。**

#### STG-NF（ICCV 2023）— 骨架路线，跨域崩溃最严重

方法：Skeleton-based Video Anomaly Detection，用 Graph + Normalizing Flow 建模正常骨架分布。**零样本性能（【论文表格】，来自 2025 年 Action Hints 论文的复现表）**：

| 方法 | 训练集 | ShanghaiTech | UBnormal | NWPU | UCF-Crime |
|---|---|---:|---:|---:|---:|
| HF2-VAD / Jigsaw-VAD | SHT | 76.2 / 84.3 | 59.5 / 58.6 | 58.3 / 61.1 | 52.9 / 53.3 |
| MocoDAD | SHT / UB | 77.6 / 76.0 | 67.0 / 68.4 | 56.4 / 56.6 | 51.8 / 52.0 |
| **STG-NF** | **SHT** | **85.9** | 68.8 | 57.6 | **51.6** |
| **STG-NF** | **UB** | 83.0 | **71.8** | **57.9** | **51.9** |

**UCF-Crime 上 51.6–51.9 = 随机水平** —— 骨架在网络/影视素材的监控视角上完全无效。**速度数据（来自 Action Hints 论文的运行时分析，【论文表格】）**：**骨架提取这一步只有 6.67 FPS**，是整条流水线的瓶颈；模型前向本身 45.12 FPS。
- **工程判定**：🟡 **需改造，且仅在近距离场景**。骨架路线对「近距离、遮挡少、分辨率够」的固定机位（门禁、电梯口、收银台）有意义；**对球机远景无效**。**骨架流水线的成本必须按 6.67 FPS 计算，不是按模型前向算。**

#### 名称对不上号的六个（引用前必查）

这批名字在二手资料里出现频率高，但**检索后无法定位到对应的、收录于主流 VAD 综述的代表作**。逐条核查结论：

| 名字 | 本轮核查结论 | 该引用什么 |
|---|---|---|
| **TEAD** | 未定位到以此为主名的代表作。VAD 语境下被广泛引用的是 **TEVAD**（Transformer-Enhanced VAD） | **TEVAD**（UCF AUC 0.874 / **LaAP 0.599**，及时性是明显短板） |
| **VideoAD** | 未定位到公认的同名代表作。若指 "Video Anomaly Detection" 则那是任务名不是方法 | 写具体方法名 |
| **AnomalyFormer** | 命中的是 **DCASE 2020 声音异常检测**（Audio anomaly），与视频无关 | 写 `HLGAtt`(CVPR'24W) / `MGEnet`(MM'24) / `MPT`(MM'24) / `CLIP-TSA` / `STPrompt` 等具体条目 |
| **HVSD** | 未定位到。最接近的是 **Holmes-VAU** 与 **Holmes-VAD**（arXiv:2412.06171） | **Holmes-VAU** 全称 + arXiv 链接 |
| **DAEMON** | 同名论文是**网络安全**方向的「dynamic auto-encoders for contextualised anomaly detection」 | **不要引用** |
| **SN-VA** | 未定位到任何可核验的数据集页面 | **不要引用** |

#### Real-IAD → **不是视频数据集，是工业异常检测数据集**

- **Real-IAD**（arXiv:2403.12574）：**工业异常检测（IAD）**数据集，**150K 张高分辨率图像、30 个物体、11 个类别**，多视角拍摄，提出 sample-level 评测指标与 Fully Unsupervised IAD (FUIAD) 设定；动机是 MVTec 已饱和（AUROC > 99%）。**Real-IAD D³**（arXiv:2504.14221）：**2D / 伪 3D / 3D** 三模态，**20 个类别**，RGB + 光度立体伪 3D + 微米级 3D 点云；**「publicly accessible for research purposes」——明确是研究用途。**
- **工程判定**：🔴 **与本平台无关**。这属于工业质检（表面划痕、凹陷）场景，与「监控视频事件理解」无交集；若被误放进 VAD 选型表，会误导整个技术选型。⚠️ Real-IAD D³ 的标注是像素级缺陷 mask，其「异常」语义是「偏离产品标准」，与 VAD 的「偏离行为常态」是不同的问题定义，**两者不可互相迁移。**

#### TrafficAnomaly → 是方向标签，不是方法名

本轮定位到该语境下的三个代表工作：

| 工作 | 关键结论 | 出处 |
|---|---|---|
| **MAVAD** | 首个真实场景音视频交通异常数据集 + AVACA（跨注意力融合视听）；**加音频最多提升 5.2%**；图像匿名化只降 1.7% | arXiv:2305.15084 |
| **TTHF** | 文本驱动 + 时域高频建模，**DoTA 上 +5.4% AUC** | arXiv:2401.03522 |
| **简化 TAD**（Video Foundation Models） | **简单 encoder-only Video ViT + 自监督 Masked Video Modeling 就能追平专用 SOTA**；弱监督/全监督预训练在 TAD 上**反而不如自监督**；域自适应预训练（DAPT）用无标注驾驶视频还能再涨。**开源了 code + domain-adapted encoders + fine-tuned models** | arXiv:2507.09338 |

**工程判定**：🟡 **需改造**。「简单 Video ViT + 自监督 MVM + DAPT」路线**值得认真试一次**：架构复杂度低、不需要异常样本、能在我们的场景上做域自适应预训练。**但评测集是行车视角，不是固定监控。**

### 2.4 VAD 的 2024–2026 新工作（补充主篇）

主篇覆盖了 VadCLIP / LAVAD / Holmes-VAU / ProDisc / EventVAD / Cerberus 等。补充以下本轮新确认的：

| 工作 | 关键点 | 出处 |
|---|---|---|
| **GlanceVAD** | **UCF-Crime 上 AUC 0.937 + LaAP 0.818 双第一**（本篇找到的唯一），使用「Glance 监督」信号 | [RethinkingVAD 表](https://arxiv.org/html/2505.19022v2) |
| **CLIP-TSA** | **UCF-Crime AUC 0.900 最高（弱监督组），但 UCF-HN FAR = 1.000（完全失效）**——**AUC 高与跨场景可用性无关的最强反例** | 同上 |
| **MocoDAD** | 多模态运动条件扩散，骨架 VAD，ICCV'23；骨架路线零样本 UBnormal 68.4 | [Awesome-VAD](https://github.com/Junxi-Chen/Awesome-Video-Anomaly-Detection) |
| **PE-MIL / MPT / MGEnet / STPrompt / MULDE / AED-MAE** | MIL 集成、Video Swin、CLIP 提示、CLIP+Hiera、MAE 等路线；UCF 81.3–88.6、XD-Violence 78.5–88.2、Avenue 91.3 / Ped2 95.4 | Awesome-VAD |
| **ADRM** | TII'25，MAEv2 特征 + 联邦/多视角消融，UCF **97.91**（口径特殊） | Awesome-VAD |
| **CoReVAD / HiProbe-VAD** | 上下文相关 / 探针式 VAD | Quo Vadis 综述 |
| **VANE-Bench** | 细微异常与视频不一致性评测（生成视频 + 真实异常） | VAD 指南 |
| **VAD-10 / BenchRev / WVAD-Review** | VAD 十年综述 / benchmark-based review（Intelligent Systems with Applications '23）/ 弱监督 VAD 综述 | arXiv'24 / '23 |

### 2.5 VAD 的「报警时刻」评估：本轮的最终结论

| 层次 | 是否有公开指标 | 是否有公开实现 | 覆盖度 | 判定 |
|---|---|---|---|---|
| 早期检测（早不早报警） | ✅ **LaAP** | ✅ MIT 开源 | 10 方法 × 2 数据集 | 🟢 **可直接用** |
| 多轮标注一致性 | ✅ **Prob-AUC/AP** | ✅ MIT 开源 | 同上 | 🟢 **可直接用** |
| 场景过拟合 | ✅ **UCF-HN / MSAD-HN + FAR** | ✅ MIT（数据 NC） | 同上 | 🟢 **可用于体检** |
| 帧级误报率 FAR | ✅ 部分（FAR@0.5 / @0.8） | ✅ | 同上 | 🟡 帧级非事件级 |
| **事件级 P/R** | ⚠️ 仅 Cerberus 报了（主篇 §2.3） | ❌ | 1 个方法 | 🟡 **需自建** |
| **误报次数/路/小时（FA/hour）** | ❌ **全领域空白** | ❌ | 0 | 🔴 **必须自建** |
| **MTTD（均值检测时延）** | ❌ 领域内空白（历史 AID 领域有） | ❌ | 0 | 🔴 **必须自建** |
| **事件级 tIoU** | ⚠️ 仅 DoTA 的 STAUC 涉及空间 | 部分 | 少 | 🟡 **需改造** |

**关于 MTTD 的历史锚点**：MTTD / FAR-per-hour 是**交通事件自动检测（AID）领域 1970–2004 年的标准指标**，定义见 McMaster 学位论文（MTTD = Σ(系统报警起始时刻 − 实际事件起始时刻) / 检出事件总数；FAR 建议按 FAR/hour 报告以抵消数据量差异）。**深度学习 VAD 领域把这套继承了又丢了**——这本身就是本领域方法学断层的一个清晰证据。

**结论**：**LaAP 补上了「早不早」，但「报几次错」和「多久能报」仍然全领域空白。** 我们必须自建这两个指标，且不能指望有论文数字可引用。

### 2.6 实时 VAD 的可用参考：MOVAD（在线记忆增强）

**MOVAD**（arXiv:2302.10719）：短期记忆用 Video Swin Transformer（在线模式）+ 长期记忆用 LSTM，**保证实时响应**，在 DoTA 上 AUC **82.11**（比当时 SOTA +2.81）。**意义**：这是少见的**明确面向在线/实时**的 VAD 架构，给出了「短期+长期记忆」的可抄结构。**工程判定**：🟡 **需改造**——DoTA 是行车视角，但「在线、保证响应时间」这个约束条件与我们的 7×24 场景完全一致，**架构值得参考，数字不可迁移**。

---

## 3. B 段补漏：Video-LLM 的许可、长视频能力与时序基准

### 3.1 许可证逐个核实（【API 实测】，via `huggingface.co/api/models`）

> 核实方式：`GET https://huggingface.co/api/models/{repo}` 读取 `cardData.license` 与 `gated` 字段。**注意 `license` tag 缺失 ≠ 无许可**（可能只写在 README 里），但缺失本身就是合规风险信号。

| 模型 | HF repo | license tag | gated | 商用判定 |
|---|---|---|---|---|
| **Qwen 全系**（Qwen2-VL / Qwen2.5-VL 7B·32B·72B / Qwen3-VL 4B·8B·32B） | `Qwen/Qwen*-VL-*` | **apache-2.0** | 否 | 🟢 可商用 |
| VideoLLaMA3-7B | `DAMO-NLP-SG/VideoLLaMA3-7B` | **apache-2.0** | 否 | 🟢 可商用（LVBench 45.3） |
| InternVL3-8B / InternVL3.5-8B | `OpenGVLab/InternVL3-8B`、`InternVL3_5-8B` | **apache-2.0** | 否 | 🟢 可商用（代码 MIT） |
| InternVL2.5-8B | `OpenGVLab/InternVL2_5-8B` | **mit** | 否 | 🟢 可商用 |
| **InternVL3-8B-hf** | `OpenGVLab/InternVL3-8B-hf` | **`other`** | 否 | 🟡 **Qwen License，非 Apache** |
| MiniCPM-V-4.5 | `openbmb/MiniCPM-V-4_5` | **apache-2.0** | 否 | 🟢 可商用（许可最干净的小型候选） |
| LLaVA-Video-7B-Qwen2 | `lmms-lab/LLaVA-Video-7B-Qwen2` | **apache-2.0** | 否 | 🟢 可商用（⚠️ 第三方重打包，商用应回溯官方许可） |
| VideoChat2_stage3_Phi3 | `OpenGVLab/VideoChat2_stage3_Phi3` | **apache-2.0** | **是 (auto)** | 🟡 需签署使用条款；权重 14.7 GB |
| VideoChat-Flash-Qwen2-7B_res448 | `OpenGVLab/VideoChat-Flash-Qwen2-7B_res448` | **apache-2.0** | 否 | 🟢 可商用（另有 1M 上下文版 `-Qwen2_5-7B-1M_res224`；⚠️ `-Qwen2_5-7B_res448` 这个 ID 不存在） |
| Phi-4-multimodal-instruct | `microsoft/Phi-4-multimodal-instruct` | **mit** | 否 | 🟢 可商用 |
| **gemma-3-12b-it** | `google/gemma-3-12b-it` | **`gemma`** | 否 | 🟡 **Gemma 条款，非标准 OSI** |
| GroundingDINO-base | `IDEA-Research/grounding-dino-base` | **apache-2.0** | 否 | 🟢 可商用 |
| GroundingDINO-tiny / SwinB | `IDEA-Research/grounding-dino-*` | **无 tag** | 否 | 🟡 **须读 README 确认** |
| OWLv2-base/large | `google/owlv2-*` | **apache-2.0** | 否 | 🟢 可商用 |
| SigLIP2-so400m-384 | `google/siglip2-so400m-patch14-384` | **apache-2.0** | 否 | 🟢 可商用 |
| SAM 2.1-hiera-large | `facebook/sam2.1-hiera-large` | **apache-2.0** | 否 | 🟢 可商用 |
| CLIP-ViT-H-14 (laion2B) | `laion/CLIP-ViT-H-14-laion2B-s32B-b79K` | **mit** | 否 | 🟢 可商用 |
| CLIP-ViT-L-14 (openai) / **Florence-2**-base·large | `openai/clip-vit-large-patch14`、`microsoft/Florence-2-*` | **无 tag** | 否 | 🟡 **须读 README** |
| **Chat-Uni3ify** | — | **HF 上未找到该 repo** | — | 🟡 **GitHub 有代码但权重 repo 未定位，不要按「开源」假设处理** |
| **Kimi-VL-A3B-Instruct** | `moonshotai/Kimi-VL-A3B-Instruct` | **无 tag** | 否 | 🟡 **须读 README**（MoE，3B 激活） |

**三条合规结论**：① **首选 Qwen 系**——全尺寸 Apache-2.0，无 gated、无条款陷阱，**Qwen3-VL-8B 是本项目默认候选**（256K 上下文）。② **InternVL3 有「同名双许可」陷阱**——原生 `OpenGVLab/InternVL3-8B` 是 Apache-2.0，但 `-hf` 变体是 `other`（Qwen License：可商用，需标注「Built with Qwen」，**月活超 1 亿需单独授权**）；代码本身是 MIT。**结论：优先用原生 repo 的 Apache-2.0 权重，或至少避开 `-hf`。** ③ **没有 license tag ≠ 允许商用**——Florence-2、Kimi-VL、grounding-dino-tiny 的 HF 元数据都无 tag，必须读仓库 LICENSE。**`docs/perception-models.md` 许可白名单流程应增加一条：「以 HF API 的 `cardData.license` 为第一证据源，缺失则人工核对 README/LICENSE 并记录结论」。**

### 3.2 长视频：真实能力边界（数字全部来自论文表格）

**Qwen2.5-VL 的硬上限（【论文原文】）**：
> "For all evaluated benchmarks, we capped the maximum number of frames analyzed per video at **768**, with the total number of video tokens not exceeding **24,576**."

这修正了主篇 §3.1 的「原生支持数小时视频」表述——768 帧覆盖时长【推算】：**0.2 fps → 64 分钟；0.5 fps → 25.6 分钟；1 fps → 12.8 分钟；2 fps → 6.4 分钟。**

**架构要点**：14×14 patch；**视频把连续两帧组成一个 3D patch**（故「帧数」与「3D patch 数」是 2:1）；MLP merger 合并 4 个空间相邻 patch；ViT 全局 self-attention 只用于第 7/15/23/31 层，其余用 Window Attention（窗口 112×112 = 8×8 patch）；时间位置用 **absolute-time-aligned MRoPE** 编码（不需额外时间戳 token）。

**Qwen2.5-VL 完整基准表（【论文表格】）**：

| 基准 | Qwen2.5-VL-7B | Qwen2.5-VL-72B |
|---|---:|---:|
| Video-MME **w/o sub** / **w/ sub** | 65.1 / **71.6** | 73.3 / **79.1** |
| EgoSchema (test) | 64.8 | **76.2** |
| MLVU (M-Avg) / LongVideoBench (val) | 70.2 / 54.2 | 74.6 / 60.7 |
| PerceptionTest (test) / MVBench | 66.9 / 69.6 | 73.2 / 70.4 |
| **Charades-STA (mIoU)** | **43.6** | **50.9** |

**Qwen2.5-VL-3B**：Charades-STA mIoU 38.8。

**⚠️ 口径修正（重要）**：主篇 §3.1 表中把 Qwen2.5-VL-7B 的 Video-MME 写成「71.6」、72B 写成「79.1（w/sub）」。**这两个数都是「有字幕」的版本；无字幕版本是 65.1 / 73.3。** **监控场景通常没有字幕，必须用无字幕口径做预期管理**——差 6.5 个点。

**LongVideoBench 与 MLVU 的含义**：LongVideoBench val 只有 54.2（7B），而该基准视频平均 15.2 分钟（设定 8–60 分钟）；**MLVU 的 70.2 明显更高，因为 MLVU 平均时长只有约 2 分钟**。「MLVU 70 分」与「LongVideoBench 54 分」的差距**主要是视频长度差，不是模型波动**。**引用时必须带视频时长。**

**Qwen3-VL（arXiv:2511.21631，Apache-2.0）**：
- 原生 **256K token** 交错上下文，可扩展至 **1M token**（YaRN）。
- 架构升级三点：**Interleaved-MRoPE**（时间/横/纵位置编码在所有频段交错）、**DeepStack**（多层 ViT 特征残差接入 LLM 早期层，保留低层细节）、**Text-Based Time Alignment**（用显式文本时间戳 token 替代抽象位置 ID，取代 T-RoPE）。
- 数据侧：**Length-Adaptive Sampling**（预训练时按序列长度约束动态调 fps 与最大帧数）；**Spatio-Temporal Video Grounding**（物体/动作/人物三级标注）。
- 主篇 §3.4 用「256K ≈ 30 分钟，1M ≈ 2 小时」推算 token 密度（约 142 token/秒），**这个口径本轮未能在 Qwen3-VL 原文中直接核到对应表述**（模型卡与摘要都只说 256K/1M token）。**建议引用时改述为「官方口径 256K / 1M token」，不做时长换算，或标注为【推算】。**

**HourVideo：本篇最重磅的天花板证据**（[项目页](https://hourvideo.stanford.edu/)，NeurIPS 2024 D&B）：**500 段** Ego4D 第一人称视频，时长 **20–120 分钟**，覆盖 **77 种日常活动**，**12,976 道五选一多选题**；任务套件 4 大类 18 子类：Summarization / Perception(recall, tracking) / Visual Reasoning(spatial, temporal, predictive, causal, counterfactual) / Navigation。**关键数字：Gemini 1.5 Pro（当时最强的长上下文多模态模型）37.3%；人类专家 85.0%；GPT-4 与 LLaVA-NeXT「仅略优于随机猜测」（marginal improvements over random chance）**，五选一随机基线 = 20%。每段视频约 26 题，专家标注耗时 **超 400 小时**，题目经过「双盲大模型过滤」（滤掉不看视频就能答对的）。**工程判定**：🔴 **「长视频端到端理解」目前没有可用的开源方案**——37.3% vs 85.0% 的差距不是「再调调 prompt」能填的。**这直接支持本仓库「免费信号分段 + 按需细看」的 superpod 设计**（与主篇 §1 第 9 条的 ExtremeWhenBench 证据同向）。

**LVBench（主篇已覆盖）与 HourVideo 的对照**：

| 基准 | 视频平均长度 | 题数 | 最强模型 | 人类 |
|---|---:|---:|---:|---:|
| LVBench | ~68 分钟 | 1,549 | GPT-4.1 60.1 | 未报 |
| **HourVideo** | **20–120 分钟** | **12,976** | **Gemini 1.5 Pro 37.3** | **85.0** |
| Video-MME (Long 子集) | ~39.8 分钟 | – | – | – |

**注意 LVBench 的 60.1（GPT-4.1）高于 HourVideo 的 37.3（Gemini 1.5 Pro），但两者不可比**：LVBench 题目类型单一（多为「发生了什么」类），HourVideo 覆盖因果/反事实/导航。**HourVideo 更能反映真实值班场景**（值班员要回答「为什么」「接下来会怎样」）。**我们的评测集应参考 HourVideo 的任务设计，而非 LVBench。**

### 3.3 时序定位（temporal grounding）的能力水位

| 模型 | Charades-STA mIoU | 出处 |
|---|---:|---|
| Qwen2.5-VL-72B / 7B / 3B | **50.9** / 43.6 / 38.8 | [表 8](https://arxiv.org/abs/2502.13923) |
| GPT-4o | 35.7 | 同上 |
| TimeChat-Captioner（微调后） | **79.8** | 中文媒体报道，⚠️ 未核到原论文表格 |

**读法**：mIoU ≈ 0.5 意味着**定位区间与真值只重合一半**。Qwen2.5-VL 72B 领先 GPT-4o 15 个点，**说明时序定位是 VLM 相对成熟的子任务，但「精确到秒」还做不到**。Qwen3-VL 的 Text-Based Time Alignment 声称「取代 T-RoPE」以获得更精确的 grounding，但**本轮未找到 Qwen3-VL 报告的 Charades-STA mIoU 数字**——⚠️ **不要写成「优于 Qwen2.5-VL 的 50.9」，没有数据支持。**

**补充基准（主篇未覆盖的）**：

| 基准 | 规模 | 考察点 | 我们的用途 |
|---|---|---|---|
| **QVHighlights / ActivityNet Captions** | 1 万 / 2 万条 | 视频 moment retrieval / 稠密描述的时序定位 | 定位能力标准集 |
| **TimeLens-Bench / TimeLens-100K** | 重新标注后的可靠集 | **修正主流基准的标注错误与查询歧义** | **优先于原基准做定位评测** |
| **AnyGroundBench**（arXiv:2607.02269） | **2,040 视频 / 3,522 QA** | **时空视频定位（STVG）= 时间 + 逐帧空间框**，含医学小鼠、美式橄榄球、手术室、工业车间、**公共安全监控** | **最接近我们需求的评测集** |
| **TimeChat-2 / TimeChat-Captioner** | 7B | 时序密集描述；**Charades-STA 79.8（微调后）**；OmniDCBench：场景边界 F1 61.2 / mIoU 69.6，SodaM 35.0（**超 Gemini-2.5-Pro 的 33.7**） | **「电影脚本」式描述，可作告警摘要生成器** |

**AnyGroundBench 值得单独强调**：它明确覆盖**公共安全监控**域，且要求「同时输出时间区间与逐帧空间框」；**15 个顶级模型（含 GPT-5.1、Gemini-3.1-Pro）集体翻车**（⚠️ 来自中文媒体报道，未核到原论文表格）。**这说明「时序 + 空间」联合定位是当前前沿未解问题，不要指望单靠 VLM 一次调用就拿到精确的时空框。**

**TimeChat-Captioner 的实用价值与限制**【判断】：**价值**——把视频转成「带时间戳的剧本」，天然适合生成告警的**可读摘要**与**证据链**（「00:34–00:41 白色轿车绕圈行驶，驾驶座男子正焦急劝说…」），**这正是我们事件告警卡片需要的形态**。**限制**——**32K 上下文窗口**，视频按 **2 fps** 采样 + 平均约 1000 词输出，窗口很快填满，**超过 1 分钟的视频必须分段处理**（切约 1 分钟片段逐段生成）。**许可**——⚠️ 未核到该模型的 HF license（检索不到确切 model repo），**使用前必须核实**。**判定**——🟡 **需改造**，适合做「离线/准实时的事件摘要生成」，不适合做在线告警发现。

### 3.4 细粒度时序推理与计数

#### TempCompass（arXiv:2403.00476）— 测的是「模型是否真的看时序」

**设计要点（【论文原文】）**：
> "we construct conflicting videos that share the same static content but differ in each specific temporal aspect, which prevents Video LLMs from leveraging single-frame bias or language priors."

视频来自 Shutterstock（非 YouTube——**商用素材来源本身是个信号**）；覆盖动作、运动、速度、时间顺序、属性变化等时序方面；构造**冲突视频对/三元组**（静态内容相同、仅某个时序方面不同）；**7,540 条任务指令**，4 种任务格式（多选 QA、是否题、caption 匹配、caption 生成），评测用 **gpt-3.5-turbo** 作评判 + 部分规则前置判断。

**结论（【论文原文】）**：
> "the Video LLMs demonstrate a deficiency in temporal perception skills, **failing to surpass their Image LLMs counterparts**."

**当前榜单（第三方聚合，⚠️ 非官方）**：Seed 1.8（闭源）**0.869** ＞ Seed 2.0 Mini 0.837 ＞ **Qwen2.5-VL-72B 0.748**（开源最高）＞ **Qwen2.5-VL-7B 0.717**。

**工程判定**：🟡 **需改造**。TempCompass 的价值不在追榜，而在**它的「冲突视频对」设计可移植到我们的自建评测**——构造「同一场景、仅时序不同」的对照集，测模型是否真在看时序而非猜答案。**测试设计值得抄，模型本身不用追。**

#### Countix / 重复动作计数 — **不能用来数人**

- **Countix**（arXiv:2006.15418，CVPR 2020）：**Kinetics 的子集**，标注「重复动作片段 + 重复次数」；train 4,588 / val 1,450 / test 2,719；平均时长 6.13 s；平均次数 6.84（min/max 2/73），约是此前最大重复计数集（QUVA，100 段）的 **90 倍**。其他：**RepCount-A** 1,041 段（758/131/152），平均时长 30.7 s，平均循环 15.0（max 141）；**UCFRep** 526 段。模型：RepNet，后续 IVAC-P²L。
- **⚠️ 关键澄清**：**Countix 数的是「重复动作做了几次」（如深蹲 12 次），不是「画面里有几个人」。** 若把「能数人数吗」指向 Countix，**这是任务错配**。**数人应该用**：**检测 + 跟踪计数**（逐个 ID 轨迹，最准，仓库已有）；**密度估计**（§5.3，人头总数但精度是 MAE 级）；**不要用 VLM 直接问「有几个人」**（大模型在密集小目标计数上不可靠）。
- **工程判定**：🟡 **需改造**。「数人数」用检测+跟踪；但**「数重复次数」在特定场景有价值**，如「电梯里有人反复进出 5 次」。

#### TimeChat（arXiv:2312.02051）与长时记忆

TimeChat 是较早的「视频时间戳对话」模型，提出**用 token 表示视频片段的时间信息**（基准角色主篇已覆盖）。**长时记忆的现状见 §3.6——2025–2026 学术共识是「先做对滑窗，再谈记忆」（SimpleStream）；TimeChat 式的显式时间 token 建模已被 Qwen3-VL 的 text-based time alignment 吸收进通用架构。**

### 3.5 开放词表检测在视频里的用法（补充主篇 §4 的工程细节）

主篇 §4 已给出选型表与「持物检测」的四步组合。这里补充**具体的视频用法模式**：

| 模型 | 许可 | 在视频中的定位 | 关键约束 |
|---|---|---|---|
| GroundingDINO | Apache-2.0（base）/ 无 tag（tiny, SwinB） | **帧级候选生成器**：对 N 个关键帧跑一次，产出候选框 | 慢（主篇 §4.1）；**零样本 COCO 52.5 AP，RefCOCO 需微调才到 90.56** |
| OWLv2 | Apache-2.0 | **批量类别的高效替代**：一次前向查多个类别 | **LVIS rare 从 31.2 → 44.6 AP**，仍远低于 common |
| YOLO-World / YOLOE | Apache-2.0 / 开源 | **词表固定时的实时方案**；YOLOE 是 2025 后更优的实时 OVD 起点 | 离线词表 52.0 FPS / 在线 17.6 FPS（V100）；YOLOE 比 YOLO-Worldv2-S **+3.5 AP**（LVIS），训练成本 1/3，T4 快 1.4× |
| SAM 2.1 | Apache-2.0 | **「持物贴合」**：把候选框切成 mask，判断是否真在手部 | 视频分割交互次数少 3× |
| Florence-2 | ⚠️ 无 tag | 统一视觉任务（检测/描述/定位） | 需核实许可 |

**「开放词表的持物/危险物检测」可行性——最终判定**【判断】：

**🟡 需改造，且必须拆成 4 层独立可测的环节：**

1. **候选生成**（名词级）：`person` / `knife` / `baton` / `rifle` / `bottle` 各自出框 → 用 **YOLO-World（离线词表，52 FPS）或 OWLv2**。**不要用文本提示直接问「人持棍」。**
2. **手部关联**（几何级）：RTMPose 手部 keypoint 与物体框的距离 + 物体长宽比 + 朝向。
3. **时序确认**：物体随人移动（IoU 轨迹一致）持续 N 帧以上 → 排除「人从旁边走过一个杆子」。
4. **语义复核**（VLM 级）：只对前三层通过的候选做裁剪图问询，要求输出依据。

**理由（数据支撑）**：开放词表检测器本质是「短语—区域」匹配器，**「人 + 持 + 棍」是关系/属性三元组，没有标准 benchmark，因此没有可信数字**；OWLv2 的 LVIS rare 44.6 AP 意味着**「稀有危险物」这一档本身就是「一半会漏」**；GroundingDINO 在 RefCOCO 上要微调才到 90.56，说明**「带属性的指代」与「类别检测」是两个难度档**。

### 3.6 流式 / 在线 VLM：现状是「架构可抄、权重拿不到」

#### StreamBridge（NeurIPS 2025，Apple + 复旦，arXiv:2505.05467）

**核心机制（三件套）**：① **Memory buffer + round-decayed compression**——每个新帧独立编码追加到缓冲区；收到查询时把缓冲区扁平化为单一输入嵌入序列送入 LLM；**若超出最大长度，从最早的对话轮次开始逐帧平均池化合并视觉 token 直到长度合规**（保留近期视觉上下文）。② **Decoupled lightweight activation model**——一个**独立的轻量 MLLM（0.5B）**与主 Video-LLM 并行运行，输入当前帧（+ 可选前几帧 + 用户查询），输出**二分类信号**决定主模型是否生成响应；训练时引入可学习的 activation token 监督激活时机。③ **Stream-IT 数据集**——约 **60 万样本**，含多种指令格式（密集视频字幕、顺序步骤识别、视频问答等）。

**结果（【论文表格】，仓库 README 复现值）**：

| 模型 | OVO-Bench 实时 (OCR/ACR/ATR/STU/FPD/OJR/**AVG**) | Video-MME (w/o sub) |
|---|---|---:|
| Qwen2-VL-StreamBridge | 85.24/67.89/75.00/52.25/70.30/72.28/**70.49** | 63.0 |
| Oryx-1.5-StreamBridge | 81.21/70.64/70.69/49.44/74.26/68.48/**69.12** | 64.2 |
| LLaVA-OV-StreamBridge | 74.50/78.90/72.41/52.81/78.22/68.68/**70.89** | 61.0 |

论文另称 StreamBridge **超过 GPT-4o 与 Gemini 1.5 Pro** 的流式表现。

**⚠️ 许可与可得性（关键）**：代码 **Apple Sample Code License (ASCL)**——**不是 OSI 开源许可**，含 Apple 专有条款；数据 `LICENSE_DATA` 为 **CC-BY-NC-ND 4.0**（不可商用、禁止改编）；**权重不发布**：「For copyright reasons, we can't release model weights trained on YouTube or other videos that may contain IP-protected content.」仓库 `checkpoints/` 为 **TBD**。附带 **StreamingQA-120K**（128 万视频来自 WebVid / InternVid / Panda-70M）。

**工程判定**：🟡 **需改造，但架构必须抄**。不能直接用（权重没有、许可不商用）。**必须抄两点**：(1) **「轻量激活模型（0.5B）决定何时说话，主模型（7B）决定说什么」的解耦结构**——这正是我们「事件触发式 VLM 判读」想要的形态：**用一个极便宜的门控模型替代「每帧问一次 VLM」**；(2) **round-decayed compression**（近期保真、早期池化）——长上下文记忆层可直接用。

#### LiveCC（CVPR 2025，arXiv:2504.16030，ByteDance + NUS Show Lab）

**路线完全不同：不靠记忆，靠 ASR 密集交织。**【论文原文】：「we propose a novel streaming training approach that densely interleaves the ASR words and video frames according to their timestamps.」

训练序列：视频帧（**2 FPS**）与 ASR 词按时间戳交织，LLM 在每个时间窗预测下一段 ASR 词，Loss 只在 ASR 词 token 上计算。**数据两阶段**：**Live-CC-5M**（500 万 YouTube 片段的 CC 字幕当 ASR 用，噪声大但量大）→ 预训练；**Live-WhisperX-526K**（WhisperX 重转录 52.6 万高质量片段 + GPT-4o 生成 QA）→ SFT。

**消融（【论文表格】）**：Caption 格式 **14.0%** → Streaming 格式 **32.9%**（+18.9 点）；去掉 ASR context 掉到 **14.7%**，保留 **32.0%**；1M 数据 29.1% → 5M 数据 32.9%。

**其他数字**：LiveCC-7B-Instruct VideoMME(Short) **70.1%**（Qwen2-VL-7B 69.4%）；**推理延迟 < 0.5 秒/帧 @ 2 FPS**；**7B 模型在实时解说上超过 Qwen2.5-VL-72B 与 LLaVA-Video-72B**。

**⚠️ 对我们场景的关键限制**【判断】：**LiveCC 的能力建立在「视频有连续语音」之上。** 监控场景**大部分时候没有人说话**，ASR 词根本不存在。**「去掉 ASR context」时胜率从 32.0% 掉到 14.7%（几乎等于非流式格式的 14.0%）——说明 LiveCC 的流式能力有一半来自 ASR。** 在无语音的监控流上增益会大幅缩水。

**许可与可得性**：代码 `github.com/hitminxuanwang/livecc`，⚠️ **LICENSE 文件未取到**（GitHub 页面 404 / 重定向），需人工确认；数据 `huggingface.co/datasets/chenjoya/Live-CC-5M`；权重走 HF。

**工程判定**：🟡 **需改造**。**但「密集交织（dense interleaving）」的数据格式设计值得学**——它用「时间上稠密的连续描述」而非「视频-问题-答案」三元组来训练流式能力。**我们的监控流没有 ASR，但可以有「密集交织的时间戳 + 事件描述」**——这正是 TimeChat-Captioner 的格式。**换句话说：LiveCC 的数据管线思路 + TimeChat-Captioner 的输出格式 = 「监控流专用流式 VLM」的训练配方。**

#### 其他流式工作

| 工作 | 关键点 | 出处 |
|---|---|---|
| **SimpleStream** | **只用最近 4 帧**滑窗即达 OVO-Bench 67.7% / StreamingBench 80.59%，追平复杂记忆模型 | 主篇 §1 第 14 条（arXiv:2604.02317） |
| **StreamChat / StreamBench** | 免训练、层级记忆压缩、多轮对话 | 主篇 §7（arXiv:2501.13468） |
| **DeltaStreamer** | 变化感知记忆 + 查询驱动规划 + 定向回放 | 主篇 §7（arXiv:2610.19849） |
| **VideoAgent** | 结构化记忆（事件描述 + 目标跟踪态）+ 工具调用；NExT-QA +6.6%、EgoSchema +26.0% | 主篇 §7（arXiv:2403.11481） |
| **StreamingQA-120K** | 128 万视频，相似度分组，StreamBridge 配套 | apple/ml-streambridge |

**流式能力的最终判定**【判断】：**没有一个「拿来就能值班」的开源流式视频理解方案。** 权重可商用的 LiveCC **依赖 ASR，监控场景打折**；StreamBridge **权重不发**。**2026 年的反转结论：先把「滑窗 + 触发」做对**（SimpleStream 的 4 帧滑窗就打平了复杂记忆模型）。**对我们的直接含义：不要先做记忆机制，先做对「免费信号分段 → 候选窗口 → 单次 VLM 判读」这条主链路**（与仓库 `specs/016` superpod 的 L0/L1/L3 分级一致）。

### 3.7 其它 Video-LLM 补漏

许可信息已并入 §3.1 表。补充三条：① **Video-LLaMA / Video-LLaMA2**——⚠️ **许可未核验**，Video-LLaMA2 基于 LLaMA-2 + Vicuna，**权重许可受 LLaMA 2 社区许可约束（非 Apache）**。② **VideoChat2**——代码 MIT、权重 Apache-2.0（Phi-3 基座继承 MIT），但 `gated: auto` **需签署「不用于伤害人类受试者的实验」+ 填姓名/机构/国家/邮箱**，权重约 14.7 GB（fp16），建议 24 GB+ 显存；MVBench 同源论文 arXiv:2311.17005。③ **Gemini / GPT-4o** 闭源——HourVideo：Gemini 1.5 Pro **37.3%** / 人类 **85.0%**。

---

## 4. C 段：具身与行为理解

### 4.1 姿态估计：RTMPose 是唯一「可直接用」的

**RTMPose（arXiv:2303.07399，OpenMMLab）—— 本节的推荐模型**。**官方基准表（【论文表格】，RTMPose README）**：

| 规格 | COCO AP | 参数量 (M) | FLOPs (G) | CPU 延迟 | GPU 延迟 |
|---|---:|---:|---:|---:|---:|
| RTMPose-t / s | 68.5 / 72.2 | 3.34 / 5.47 | 0.36 / 0.68 | 3.2 / 4.48 ms | 1.06 / 1.39 ms |
| **RTMPose-m** | **75.8** | 13.59 | 1.93 | 11.06 ms | 2.29 ms |
| RTMPose-l / l (384×288) | 76.5 / **78.3** | 27.66 / 27.79 | 4.16 / 9.35 | 18.85 ms / – | 3.46 / 6.05 ms |

硬件：Intel i7-11700 / GTX 1660 Ti，输入 256×192，ONNXRuntime + TensorRT FP16。**官方吞吐口径**：RTMPose-m **90+ FPS CPU / 430+ FPS GPU**；RTMPose-s 在骁龙 865 上 **70+ FPS**；RTMPose-l 在 COCO-WholeBody 上 **67.0% AP / 130+ FPS**。**移动端 ncnn FP16 延迟**：t 9.02 ms（~111 FPS）、s 13.89 ms（~72 FPS）、m 26.44 ms（~38 FPS）、l 45.37 ms（~22 FPS）。**许可**：**Apache-2.0**（`open-mmlab/mmpose`）。**部署**：MMDeploy 支持 CPU / GPU / Jetson / 移动端 / TensorRT / ONNXRuntime / ncnn / OpenVINO / RKNN。

**ViTPose / ViTPose++（NeurIPS 2022 / TPAMI 2023，Apache-2.0）**：256×192 下 ViTPose-B **75.8**（单任务）/ **77.1**（COCO+AIC+MPII 联合）、L **78.3 / 78.7**、H **79.1 / 79.5**；ViTPose-H 在 CrowdPose test **76.3 AP**、**hard 子集 65.6 AP**。**定位：GPU 服务器级高精度，不适合边缘。**

**AlphaPose（MVIG-SJTU）**：COCO **74.6 AP**、CrowdPose **68.3 AP**、MPII PCKh@0.5 **91.2**；V100 上 **30 FPS**；**top-down（先检测人再估姿态），遮挡与复杂背景下更稳**。许可 ⚠️ **本轮未核实**。**RTMPose 官方对比表明确说「AlphaPose 等缺少统一对比标准，各家 val 集筛选口径不同且未公开」——两者 AP 数字不可直接比较。**

**YOLO-Pose（Ultralytics）**：⚠️ **AGPL-3.0**——**按本仓库许可白名单不能进生产**。第三方实测（COCO）AP@0.5 78.2、62 FPS@2080Ti、12.4 M 参数（⚠️ 非官方）；另一篇 PLOS ONE 论文测得 YOLOv8-pose **33–36 FPS**（⚠️ 硬件未说明，与上表不可比）。**结论：许可劝退。**

**姿态模型选型速查**：

| 场景 | 推荐 | 理由 |
|---|---|---|
| 边缘/低算力 | **RTMPose-t / s** | 68.5–72.2 AP，CPU 3.2–4.48 ms，Apache-2.0 |
| 边缘均衡 / 全身 | **RTMPose-m** / RTMPose-l | 75.8 AP，CPU 11.06 ms / GPU 2.29 ms，**官方推荐**；l 覆盖 133 个 COCO-WholeBody keypoints（67.0 AP） |
| 服务器高精度 / 遮挡密集 | ViTPose-H / ++ | 79.1 AP（联合训练 79.5）；官方对比表中 CrowdPose hard 65.6 表现最强 |

**⚠️ 关键警告（承接主篇 §5 的判断，现在有数字了）**：STG-NF 的骨架路线在 UCF-Crime 上只有 **51.6–51.9 AUC（≈随机）**；论文自己实测**骨架提取只有 6.67 FPS**，是全流程瓶颈。**结论：监控远景下的姿态估计，「能不能从骨架里读出行为」不是模型精度问题，而是「骨架本身在远景里有没有信息」的问题。**【判断】

### 4.2 跌倒检测：真实可靠性（这是本篇最该警惕的一节）

**学术侧的典型数字（⚠️ 全部来自受控条件）**：

| 研究 | 方法 | 数据集 | 报告指标 | 条件 |
|---|---|---|---|---|
| Patel et al. (Image and Vision Computing, 2024-09) | 迁移学习 + XAI | 真实跌倒/非跌倒场景 | **test accuracy 98.15%** | **⚠️ 数据集自建，条件未公开** |
| Dutt et al. (Applied Sciences, 2024) | OpenPose + STFT + 1D-CNN + GradCAM | MCFD / URFD / NTU RGB+D | MCFD **0.98**、URFD **0.99**、NTU **0.98** | 60 FPS on GPU |
| Kang et al. (JKSIE, 2024-12) | MediaPipe + LSTM | 自建 | F1 **0.934**、precision 0.935、recall 0.932 | ⚠️ 条件未公开 |
| **低功耗 SBC 方案（MDPI Sensors）** | 轻量 CNN | 真实房间 | AUC **0.957**、accuracy 94.8%、sensitivity 93.1%、precision 96.4%、specificity 96.6% | **房间 < 4 m** |
| Missouri 大学（真实养老社区） | InceptionV3 + LSTM + 深度传感器 | TigerPlace 养老社区 | **误报减少 11%** | **真实长期部署** |
| 综述（Applied Sciences 2025-12） | — | — | — | **仅用 UCSD / Avenue / UCF-Crime 训练，不反映真实多样性** |

**这组数据的真实含义（关键）**：① **所有 98% 的准确率都建立在 3 米以内、光照良好的受控房间**——MDPI 那篇 SBC 方案给出失效的精确解剖：**21 个漏报中 11 个发生在 15 lux、8 个在 100 lux、2 个在 250 lux**；**81% 的漏报发生在距离 > 3 m**；作者归因「神经网络没有用包含更大距离的数据集训练过，因为房间通常不到 4 m 长」。② **唯一来自真实长期部署的数字是「误报减少 11%」**（Missouri 大学，用深度传感器而非 RGB，出于隐私考虑）——**连这个最好的案例也用了深度传感器**。③ **综述级别的结论**（MDPI, 2025-12）：「多数当前模型训练于 UCSD / CUHK Avenue / UCF-Crime 等传统数据集，**不能充分反映真实监控场景的多样性**」，并呼吁提供时间标记、空间定位、异常类型分类等更丰富标注。④ **两个可直接抄的工程手法**：Dutt 等人**只用 4 个关键点（颈、左肩、右肩、髋）比用全部 25 个点效果更好**——**点越少、缺失越少**，而这 4 个点在跌倒中位移最大；**STFT 只保留有显著运动的帧**以过滤非跌倒活动的误报。

**跌倒检测的最终判定**：

| 方案 | 判定 | 说明 |
|---|---|---|
| 通用跌倒检测模型直接用 | 🔴 **论文阶段别碰** | 98% 全部是受控条件下的数字 |
| **姿态 + 几何规则**（躯干角度突变 + 高度骤降 + 持续静止） | 🟡 **需改造，但最可行** | RTMPose-m（2.29 ms GPU）+ 规则；**远景需配合「区域 ROI」限定** |
| 姿态 + 频域特征（STFT）+ 小分类器 | 🟡 **需改造** | 借鉴 Dutt 的「只留显著运动帧」 |
| VLM 判读跌倒 | 🔴 **不做发现** | 俯拍远景下人只有几十像素；VLM 只能做候选复核 |

**我们的具体建议**【判断】：**用 RTMPose-m 出骨架 → 几何规则判定 → VLM 只在裁剪图上复核「是否真的摔倒了」**；**强制限定 ROI**（地面区域 + 摄像头距离），并在 ROI 外**主动降级为「疑似」**；**分档输出**：`< 3 m 且照度 > 100 lux` → 可自动告警，否则 → 进人工复核队列。**这个分档必须写进产品设计，不能用一个统一阈值。**

### 4.3 HOI（人-物交互）检测：数字坐实了主篇的判断

**HICO-DET 的两个协议要分清**：
- **闭集（Full）**：600 个固定三元组（人 × 物 × 动词），在 HICO-DET 5K 张图上训练测试。传统 SOTA 仅约 **26–27 mAP**。
- **开放词表（UV）**：120 个 rare 三元组作为 unseen，训练时不出现。

**HICO-DET UV 开放词表榜（【SOTA2 榜，2026-02 更新】）**：

| 方法 | 检测器 | mAP (Full) | mAP (Unseen) | mAP (Seen) | 训练方式 |
|---|---|---:|---:|---:|---|
| **DA-HOI** | **Grounding-DINO** | **44.43** | **36.88** | 45.66 | — |
| DA-HOI | Yolo-World / ResNet50 DETR | 43.88 / 42.88 | 36.25 / 36.89 | 45.13 / 43.84 | — |
| GRASP-HOI / BC-HOI | – / BLIP2 | 40.14 / 39.89 | 32.45 / 31.18 | 42.57 / 41.31 | 零样本 |
| LAIN / EZ-HOI | ViT-L / – | 37.2 / 36.84 | 32.05 / 28.82 | 38.04 / 38.15 | 零样本 |
| CMMP / HOICLIP / CLIP4HOI | ViT-B | 31.84 / 31.09 / 30.42 | 26.23 / 24.3 / 26.02 | 32.75 / 32.19 / 31.14 | 零样本 |
| DA-HOI / ADA-CM | – | **31.5** / 25.19 | – | – | **免训练** |
| CLIP | ViT-B | 23.36 | 26.16 | 22.9 | 零样本 |

**读表要点**：① **开放词表 HOI 的绝对天花板是 44.43 mAP**（DA-HOI + Grounding-DINO），**Unseen 子集只有 36.88**。② **闭集 HICO-DET Full 的传统 SOTA 仅约 26–27 mAP**（如 SGC-Net 报 27.22）。③ **DA-HOI 是「免训练」的（31.5），且它把 Grounding-DINO 当检测器**——**恰好印证主篇路线：开放词表 HOI 的可行实现是「开放词表检测器 + 关系推理」，不是一个专用 HOI 模型。** ④ **HOID-R1**（2025-08）：RL + 多模态推理做开放世界 HOI，HICO-DET unseen 上 **mAP ≈ 50.0**，比前作高 5–7 点，输出带 CoT 理由链、**可被 MLLM-as-a-Judge 审计**；⚠️ 该数字来自第三方综述站点（emergentmind），未核到原论文表格。⑤ **HOI 谓词空间是固定的 117 类**（hold / hold_with 等），标注是「人框-物框-谓词」三元组，**谓词错即整例错**——这解释了 mAP 长期低。

**HOI 检测的最终判定**：🔴 **专用 HOI 检测器：论文阶段别碰。** 理由（数据）：闭集 27 mAP / 开放词表 44 mAP → **意味着 50%+ 的交互会判错**；训练数据是 HICO-DET（5K 图、600 三元组），**与监控场景零重叠**；谓词空间固定，**新场景的交互类型（如「抱」「扛」「拖」「递」）不在其中**。

✅ **替代方案（主篇 §4.2 的组合，本篇补上具体实现）**：`person` 框 + 候选物框（检测器）→ **几何关联**（人框与物框的 IoU 持续 > 阈值 N 帧 + 物框相对人框的位置稳定，重心比）→ **时序确认**（物框随人框同向位移，速度向量相关性 > 0.8）→ VLM 只在裁剪图上问「这个人是否在搬运/持握这个物体」。**这四行规则可单测、可解释、可回归，精度会高于 27 mAP 的 HOI 模型**，而且能覆盖 HICO-DET 里根本没有的交互类型。

### 4.4 群体行为与异常群体行为

**综述结论（【论文原文】，Applied Sciences 2025-12 / ACM ASOC 2026）**：两篇 2025–2026 的系统综述把群体异常检测分为三类——**object detection / feature extraction / data reconstruction-prediction**；核心结论是「深度学习表征（CNN、autoencoder、graph-based NN）在**实用有效性与诊断准确性**上远优于传统统计方法，**但执行速度、因果推理与模型的实际应用仍是主要落地障碍**」。另一篇综述指出三大困难：**密集遮挡、连续高帧率、涉及上下文难推理的行为**（「现有异常检测系统在密集遮挡、连续高帧率视频和需要上下文推断的行为上表现不佳」）。**关于数据集**：NWPU Campus 被点名为解决「多场景覆盖、多视角、丰富异常/正常行为分类体系」的新基准；综述呼吁未来数据集提供**时间标记 + 空间定位 + 异常类型分类**。

**工业界已在做（综述引用的商业产品）**：**Avigilon（Motorola Solutions）UMD**（持续学习典型活动，**不依赖预定义规则**，标记异常运动引导运维人员聚焦关键片段）；**Axis Communications**（带 DLPU 的摄像机在**边缘侧**直接做异常检测）；**海康 / 大华**（HikCentral 平台实时异常模式检测，可在机场、车站等高人流场景对突然聚集或异常移动告警）；**Scylla AI**（多路视频流同时识别异常事件：偷窃、破坏等）。

**工程判定**：

| 方案 | 判定 | 说明 |
|---|---|---|
| 「群体异常」做成一个端到端模型 | 🔴 **论文阶段别碰** | 无标准 benchmark；综述明确说执行速度与可解释性是障碍 |
| **群体密度 → 分级告警** | 🟢 **可直接用** | 密度估计 + 阈值分级；「密度 > X 且持续 Y 秒」是清晰、可解释、可验收的规则 |
| **光流/群体运动统计**（如 collective motion 指标） | 🟡 **需改造** | 光流是免费信号，适合做**分段触发器**，不适合做判定器 |
| **可解释性要求** | 🔴 **硬约束** | 综述明确指出「可解释性退化」是待解决问题；**告警必须能说出「因为密度从 2.1 升到 6.8 人/㎡」** |

**关键区分【判断】**：「**人数超阈值**」和「**群体行为异常**」是两件事。前者可算、可验收、可商用；后者（人群突然恐慌、集体逃散、踩踏前兆）是**意图类事件**，学术上无可靠指标，工业上必须人工确认。**我们的产品里，前者做成自动告警，后者做成「异常候选 + 人工复核」。**

### 4.5 「持物/危险物」的开放词表可行性（补充 §3.5）

**再补一条具体证据**：DA-HOI 用 **Grounding-DINO** 做检测器拿到 HICO-DET UV 44.43 mAP（【SOTA2 榜】）。**这说明「开放词表检测器 + 后置关系推理」这条路线在学术上确实比专用模型走得远**，而且 Grounding-DINO 是 Apache-2.0。**最终组合（与主篇 §4.2 一致，本篇补充许可确认）**：L1 候选 = **YOLO-World**（离线词表，52 FPS）或 **OWLv2**（17.6 FPS V100）→ L2 掩码 = **SAM 2.1**（视频分割交互少 3×）→ L3 手部 = **RTMPose-m**（2.29 ms GPU / 11.06 ms CPU）→ L4 关系 = 几何 + 时序规则（自研，微秒级）→ L5 语义 = **Qwen3-VL-8B**（见 §3.2）。**全部 Apache-2.0 或更宽松，无许可风险。**

---

## 5. D 段：烟火、抛洒物、人群密度

### 5.1 火焰 / 烟雾检测：真实难度与误报源

**公开数据集巡礼（【论文表格】，Sensors 24(17):5597, Catargiu et al.）**：

| 数据集 | 类别 | 图像数 | 来源 | 内容 |
|---|---|---:|---|---|
| Foggia / Li et al. | Fire / Non-fire | 62,690 / 50,000 | 地面相机视频帧 + 静态图 | 室内/室外 |
| Dilshad et al. | Fire / Non-fire | 47,124 | 地面相机图像 | **雾天、低照度** |
| Yar et al.（×2） | Fire / Non-fire | 3,804 / 6,000 | 视频帧；**机载/星载** | 室外；**霾、雾、夜间** |
| Shamsoshoara / Wang et al. | Fire / **Smoke** / Other | 39,375 / **122,634** | 可见光+红外 / 地面+机载 | 森林火灾；室内外 |

**FireAndSmoke 新数据集（2024，Sensors 24(17):5597）**：**> 22,000 图像 / 93,000 实例**，来自 1200 段 YouTube 视频 + 公开网络资源；覆盖昼夜、室内外、城市/工业/森林、低/高分辨率、单/多实例；**专门包含「困难负样本」**——「curated set of challenging cases representing real-life circumstances when **specific image patches may be erroneously detected as fire/smoke**」，**这正是误报问题的公开数据化**；标注为两阶段（YOLOv8 自动初标 + 人工校正 + bbox 调整 + 清除标注错误）。**模型对比结果**：YOLOv5–v10 与 YOLO-NAS 比较 class-wise P/R/mAP/speed，**YOLO10 最优，accuracy 89%，mAP@50 > 91%**。

**误报源的完整清单（综合多源）**：

| 误报源 | 说明 | 对策 |
|---|---|---|
| **云 / 雾 / 白光 / 高光** | S-Firedata 特别加入 2,667 幅背景类影像（自然景观与城市街景）**专门用于降低算法对相似纹理的误判** | 困难负样本训练 |
| **夕阳 / 橙色物体 / 红色招牌** | BoWFire 的核心设计：把「日落」「红黄物体」作为负样本 | 同上 |
| **强逆光 / 低照度 / 夜间；动态遮挡（人群移动、机械干扰）** | S-Firedata 明确列为复杂条件 | 分场景模型或分档阈值；时序确认 |
| **异色烟雾（电厂爆炸的黑色烟）** | S-Firedata 明确列出——**「火焰/烟雾的颜色不是稳定的语义特征」** | 颜色不可作判据 |
| **烟 vs 雾的混淆** | MIVIA 数据集专门收集了「远镜头下的烟雾 + 天空/云雾/强阳光等天然干扰项」 | 专门负样本 |
| **域鸿沟** | 训练多为森林/野外（Dunnings），部署在化工厂、地下车库、城市楼宇 | 「合成+少量真实」预训练 → 纯真实微调 |

**视频级公开数据集**：**MIVIA Fire & Smoke**（烟雾总时长 **> 35 小时**，含大量远镜头烟雾 + 天空/云雾/强阳光干扰）；**VisFire**（更早）。**S-Firedata（2025，南京师范大学，国家地球系统科学数据中心）**：整合 BoWFire + D-Fire + 自制抽帧，共 **10,641 幅 ≥640×480** 影像，标注 **IoU ≥ 0.85**、**类别标签错误率 < 1%**，训练 7,447 / 验证 1,597 / 测试 1,597；**申请下载制**。

**火焰/烟雾检测的最终判定**：

| 方案 | 判定 | 理由 |
|---|---|---|
| **专用烟火检测器（YOLO 系 + 困难负样本训练）** | 🟢 **可直接用** | **这是本平台唯一「论文数字与工程现实差距最小」的方向**——因为它有 12 万量级的公开标注数据、明确的困难负样本设计、成熟的检测器架构 |
| **用通用 VLM 做火焰发现 / 做火焰确认** | 🔴 **不做发现** ／ 🟡 **需改造** | 主篇 §8 已定；本篇补证据：**S-Firedata 的「异色烟雾」「云雾混淆」正是 VLM 预训练语义偏置最易翻车的地方**；确认可用但要给依据帧 |
| **视频级烟雾（远镜头）** | 🟡 **需改造** | 必须用 MIVIA 这类视频集训，且困难负样本（云、雾）必须进训练集 |

**具体落地建议**【判断】：① **用** RF-DETR / D-FINE（Apache-2.0）做 backbone，**自训**烟火二分类/三分类（fire / smoke / other）——不要用 FireNet 等早期 CNN 论文权重（数据集与今天的数据分布差距太大）。② **训练集必须包含困难负样本**：云、雾、夕阳、红招牌、白光；**直接用 FireAndSmoke 的困难样本集 + S-Firedata 的背景集**。③ **视频侧用「颜色变化率 + 动态性 + 上升趋势」做触发**，因为静态烟火检测器对「缓慢出现的早期阴燃」不敏感——**烟火是「持续事件」，必须有时序状态机，不能只靠单帧检测**。④ **误报成本要按「误报/路/天」计**，而不是 mAP。

### 5.2 抛洒物（road debris）检测：公开方法与数据集

**这是本篇里「公开方法最不可靠」的方向。** **现有公开资源的实际状况**：

| 资源 | 内容 | 许可/可得性 |
|---|---|---|
| **RoLID-11K**（arXiv:2601.00398，2026-01） | **第一个行车记录仪视角的路面垃圾检测数据集**，**> 11k 标注图像**，英国驾驶条件，强长尾 + 高比例小物体。`github.com/xq141839/RoLID-11K` | ✅ GitHub 可得 |
| Roboflow 各类集合 | Traffic Cones / Fallen Trees / Road Debris / Barrels / Rocks，5 个独立集 | ✅ 公开，但**各自为政、标注标准不一** |
| TACO / TrashNet | ~1.5k 图像多类垃圾标注（街道级静态图）/ 小规模单物体分类 | ⚠️ 需申请 |
| UAVVaste / TrashCan / TrashICRA / SeaClear / FloW | 无机 / 水生场景 | ⚠️ 与地面抛洒物无关 |
| **STU** | 首个 3D LiDAR 道路异常分割数据集，点级标签 | ⚠️ LiDAR 专用，我们用不上 |

**RoLID-11K 的核心结论（⚠️ 来自中文转述的论文摘要，未核到原表格）**：「虽然 CO-DETR 和相关的 Transformer 实现了最佳的定位精度，但**实时模型仍然受到粗糙特征层次结构的限制**。」

**PLOS ONE 2026 的 YOLOv8-n 方案（数据要打折看）**：组合 5 个 Roboflow 公开集训练 YOLOv8-n，报告 **68 FPS @ NVIDIA P100**、precision **95.4%**、recall **93.9%**、F1 **94.6%**、**mAP@0.5 = 98.1%**；⚠️ **这些数字来自「合并 5 个各自为政的 Roboflow 集」**，测试集同源，**不能外推到真实监控场景**。

**STU（3D LiDAR）的结论（值得记住的负面结论）**：**基线方法在 OOD 异常上表现挣扎**（Deep Ensemble 能减少误报但**平均精度仍然低**）；**严重类别不平衡**（约 100,000 点中只有几十个异常点）；距离越远 LiDAR 分辨率越低，**小异常难以检测**；**模型倾向于自信地把异常误判为 inlier**。

**抛洒物检测的最终判定**：🟡 **需改造**（不要指望有现成的监控专用模型），但**这件事的难点不在模型，在「什么是抛洒物」。** **原因分析**【判断】：现有公开集全是**行车视角**（车载摄像头向前看），**与固定监控俯拍抛洒物是完全不同的视角与尺度**；抛洒物的「异常性」是**相对于背景的**，不是类别属性——一块石头在工地是正常的，在车道上是抛洒物；因此**「抛洒物检测」本质是「区域 + 停留 + 外观新颖性」问题**，不是目标检测问题。

**我们仓库已有方案是对的**（主篇 §8：MOG2/亮斑 + 检测 + 规则，约 7 s），应继续走这条路：① **区域规则先行**——抛洒物必然出现在车道/指定区域 → 限定 ROI；② **停留时间**——抛洒物不动，车辆动 → 轨迹差分；③ **无类别先验**——用「区域内的静止前景物」这一弱监督信号，而非训一个 debris 类别；④ **VLM 只在候选上问「这是不是路面上的掉落物（轮胎/碎块/货物）」**。**如果一定要训模型**：用 RF-DETR + 自建数据，**保留大量「看起来像但不是」的负样本**（路面标线、井盖、减速带、阴影、水渍、落叶、塑料袋）——**负样本质量决定这个场景的误报率。**

### 5.3 人群密度估计：精度与速度

**数据集规模（【论文表格】，多来源交叉）**：

| 数据集 | 分辨率 | 图像数 | 标注人数 ||---|---|---:|---:|
| ShanghaiTech Part_A / Part_B | 589×868 / 768×1024 | 482 / 716 | 241,677 / 88,488 |
| **UCF_CC_50** | 2101×2888 | **50** | **63,974**（人头 63,075） |
| **UCF-QNRF** | 2013×2902 | **1,535** | **1,251,642** |
| Beijing BRT | 640×360 | 1,280 | 16,795 |

**UCF_CC_50 上的 MAE / MSE（【论文表格】，多篇交叉）**：

| 方法 | 预训练 | MAE | MSE ||---|---|---:|---:|
| Idrees / Zhang et al. | ✗ | 419.5 / 467.0 | 541.6 / 498.5 |
| MCNN | ✗ | 377.6 | 509.1 |
| FCN / Onoro(Hydra-2s) / Walach | ✗ | 338.6 / 333.7 / 364.4 | 424.5 / 425.2 / 341.4 |
| Cascaded-MTL / ACSCP | ✗ | 322.8 / 291.0 | 341.4 / 404.6 |
| Switching-CNN / CP-CNN | ✓ | 318.1 / 295.8 | 439.2 / 320.9 |
| **CSRNet** | ✓ | **266.1** | 397.5 |
| IG-CNN / D-ConvNet / L2R | ✓ | 291.4 / 288.4 / 279.6 | 349.4 / 404.7 / 388.9 |
| **PCC-Net** | ✗ | **240.0** | **315.5** |
| ASNet / DA²Net (2021) | – | 174.8 / 169.5 | 251.6 / 237.0 |

**UCF-QNRF 上**：PCC-Net MAE **148.7** / MSE **247.3**；对比 MCNN 377.6 / 509.1。

**PCC-Net 的速度与成本（【论文表格】，罕见的完整对比）**：

| 方法 | MAE | MSE | PSNR | SSIM | 模型大小 | 参数量 | 运行时 (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|
| Cascaded-MTL / Switching-CNN / CP-CNN | 126.5 / 90.4 / 73.6 | 173.5 / 135.0 / 106.4 | – / 21.9 / 21.7 | – / 0.67 / 0.72 | 0.5 / 57.6 / >500 MB | 0.12 / 15.1 / 62.9 M | 3 / 153 / 5113 |
| **PCC-Net** | 73.5 | 124.0 | 22.7 | 0.74 | **42.0 MB** | **0.55 M** | **89** |

**人群密度估计的最终判定**：🟡 **需改造，且先明确「你要的是密度还是人数」。** **关键限制**：① **UCF_CC_50 上最好 MAE 约 169–240**（不同数据集口径差异大），**UCF-QNRF 上约 148**——**换算成人：场景真值 1,279 人时误差量级是 ±150–240 人，即 12–19% 相对误差**，「密集到看不出人头」的场景这个误差不可接受。② **PCC-Net 需要透视图（perspective map）作为额外输入**（论文贡献之一就是「数据集提供透视图，使所有方法能直接编码透视变化」）——**固定监控机位用不上这个输入**，除非我们自建透视图。③ **这些都是图像任务**，不是视频任务；视频里要加时序平滑，误差会累积或被平滑掩盖。④ **许可**：PCC-Net 论文基于 CSRNet 体系，代码在 GitHub，⚠️ **具体 license 未核验**。

**我们的建议**【判断】：**要「人数」→ 用检测 + 跟踪计数**（仓库已有，最准，可给逐人轨迹）；**要「密度等级」（稀疏/适中/拥挤）→ 用密度估计做分级**，并**只报等级不报精确人数**；**要「人群异常趋势」（突然涌入/骤散）→ 用光流/轨迹统计的变化率**，比密度模型更灵敏也更便宜；**不要在产品里显示「区域人数：1,247 人」这种数字**——MAE 是 ±150 的。

---

## 6. E 段：评测方法学与数据集

### 6.1 事件级评估指标：什么在用、什么该用

| 指标 | 定义 | 在哪出现 | 对我们的价值 |
|---|---|---|---|
| **帧级 AUC / AP** | 把每帧当独立样本排序 | 几乎所有 VAD 论文 | 🔴 **不可用于产品验收**（主篇 §2.3） |
| **事件级 P/R** | 预测区间与真值区间按 IoU≥0.3 或中心落在容差窗内匹配 | Cerberus（唯一）、RethinkingVAD 的 Prob-AP | 🟢 **必须进我们的门禁** |
| **tIoU / STAUC** | 空间-时间重叠 | **DoTA 的 STAUC**（唯一系统化的时空指标） | 🟡 **可借鉴其「空间重叠」思路** |
| **LaAP / FAR（帧级）** | 时间衰减的 AP / 正常帧被判异常的比例 | RethinkingVAD | 🟢 **LaAP 直接可用（MIT）**；FAR 是帧级代理，非事件级 |
| **FA/路/小时** | 每路每小时误报条数 | ❌ **深度学习 VAD 空白**（历史上交通 AID 领域标准） | 🔴 **必须自建** |
| **MTTD p50/p95** | 事件发生到告警可判读的时延 | ❌ **深度学习 VAD 空白**（历史上交通 AID 领域标准） | 🔴 **必须自建** |
| **HourVideo 任务套件** | 摘要/感知/推理/导航 18 子类 | HourVideo | 🟢 **我们的评测集应参考它的任务设计** |

**DoTA 的 STAUC（【论文原文】）**：Spatial-Temporal Area Under Curve，把预测的异常分数图与真值异常区域做空间重叠后算 AUC。**论文的关键论点**：「传统 AUC 指标可能产生误导，因为它跨帧平均异常分数，掩盖了糟糕的空间定位。」**实证（【论文表格】）**：AnoPred **AUC 67.5 但 STAUC 仅 24.4**；AnoPred+Mask **AUC 64.8（更低）但 STAUC 42.1（更高）**——**AUC 低 2.7 个点，定位能力高 17.7 个点。**

**DoTA 的其他关键数字**：4,677 段视频，**时序 + 空间 + 类别（18 类）** 三重标注，每段由 **3 名标注员**审阅；异常起始时刻定义为「**变得不可避免**的那一刻」，结束定义为「相关方完全停止或离开视野」；构成 ego-involved 51.9% + ego-only 6.3% + **non-ego 41.8%**；无监督 VAD SOTA 为 Ensemble **AUC 73.0 / STAUC 48.5**（TAD+ML 强于 AnoPred）；**VAR（异常类型分类）极难**，TRN 最高 mAP 仅 **15.3**。**论文结论**：「即使是 SOTA 的 VAR 模型，在分类交通异常时也表现挣扎，**尤其对非 ego 事件，或当异常在视觉上相似/被遮挡时**。」⚠️ **DoTA 的局限（与我们直接相关）**：它是**行车第一人称视角**，不是固定监控——**它的 STAUC 指标设计可以抄，数据不能直接用。**

**长视频 QA 正确率天花板（汇总）**：

| 基准 | 视频长度 | 最强模型 | 人类 |
|---|---|---:|---:|
| **HourVideo** | 20–120 min | **Gemini 1.5 Pro 37.3** | **85.0** |
| LVBench | ~68 min | GPT-4.1 60.1 | 未报 |
| Video-MME (Long) | ~39.8 min | — | — |
| MLVU / LongVideoBench | ~2 min / 8–60 min | Qwen2.5-VL-72B 74.6 / 60.7 | — |

**天花板区间：长视频（≥20 分钟）上，开源/闭源模型的准确率在 37–60%，人类在 85%。**

### 6.2 数据集逐个核实（规模 / 类别 / 可得性 / 许可）

| 数据集 | 规模 | 类别/异常类型 | 监督粒度 | 可得性 | 许可 | 工程评价 |
|---|---|---|---|---|---|---|
| **UCF-Crime** | **1,900 段 / 128 小时**（训练 810 异常 + 800 正常，测试 190 正常） | **13 类**异常 | **仅视频级标签**（训练）；测试集有帧级标注可申请 | Dropbox | ⚠️ 学术使用；RethinkingVAD 重新标注版为 **CC BY-NC 4.0** | 🟡 **不适合监控视角**（网络/影视素材）；**但 13 类异常类型的定义值得逐条读** |
| **XD-Violence** | **4,754 段 / 217 小时**（训练 1,905 异常 + 2,049 正常，测试 500 + 300） | **4 类**（暴力/异常行为/正常）+ 多模态（视听） | 视频级 + **段级标注** | OneDrive | 学术使用 | 🟡 **重度剪辑，多事件混排 → LaAP 不适用** |
| **ShanghaiTech Campus** | **437 段 / 330 训 + 107 测**，13 个场景 | 13 类异常 + 多背景类 | **帧级 + 像素级** | BaiduYun / Google Drive | 学术使用 | 🔴 **AUC 已饱和到 97–98，无区分度**；但**「场景 ID」字段对跨机位评测极有价值** |
| **NWPU Campus** | **547 段 / 305 训 + 124 测 + 118 正常** | **28 类** | 帧级 | BaiduYun / Google Drive | 学术使用 | 🟡 **多场景 + 多视角 + 分类体系丰富**，被 2025 综述点名为「解决跨场景问题」的新基准 |
| **UBnormal** | **543 段**（训练 82 异常 + 186 正常；测试 158 异常 + 53 正常；验证 38 + 26） | **22 类** | **帧级 + 像素级**，**全监督开放集** | Google Drive / ModelScope | 学术使用 | 🟡 **唯一全监督 + 开放集设定**；**但 3D 动画合成 → 域差距大**（其 FID 202.6 / FVD 698.0 是所有基准里最差的） |
| **MSAD** | **720 段 / 360 训 + 240 测 + 120 正常**，**14 个场景** | **55 类** | 帧级 | 需申请表单 | 学术使用 | 🟢 **跨场景评测的首选基准**（RethinkingVAD 的 LaAP 也报了它） |
| **DoTA** | **4,677 段**（10 FPS） | **18 类** | **时序 + 空间（轨迹框）+ 类别** | GitHub | 学术使用 | 🟡 **唯一三维标注的数据集**；但**行车视角**。**STAUC 指标值得抄** |
| **TAD (Traffic Anomaly Dataset)** | **500 段** | 7 类 | 弱监督 | Google Drive | 学术使用 | 🟡 交通向 |
| **MEVA** | IARPA DIVA 项目产物，**30 小时**活动视频 | 活动类型标注 | **活动级 + 多摄像机** | 需向 IARPA 申请 | ⚠️ **政府资助项目，许可最严格** | 🟡 **多摄活动检测的事实标准**，但获取门槛高 |
| **VIRAT 2.0** | **11 类**活动 | 活动 + 轨迹 | 事件 + 轨迹 | 公开 | 公开 | 🟢 **真实室外监控 + 含背景杂波**，与产品接近度高 |
| **TRECVID SED** | 多届 | 事件 | 事件级 | 公开 | NIST | 🟡 **SED 指标定义以当届说明为准**（主篇 §10 第 3 条未解决） |
| **NTU CCTV-Fights** | **1,000 段 / 17.68 小时 / 2,414 个打斗实例**（CCTV 280 段 8.54 h + 非 CCTV 720 段 9.13 h） | 打架 | **帧级起止时间** | 需注册 + 签 Release Agreement，ROSE Lab 审批 | ⚠️ **仅学术研究、非商业用途**；**禁止再分发 / 派生新数据集 / 任何商业使用**；图像仅限学术发表与演示 | 🟡 **内容对口但许可排除了商用**。7.2 GB |
| **AIST++** | **5.2 小时 3D 舞蹈 / 1,408 段序列 / 30 个主题 / 9 个视角 / 1,010 万张图像的 3D 关键点 + 相机参数** | 10 种舞蹈风格 | 2D + 3D 关键点 + SMPL 动作 | 需先同意 AIST 数据库使用条款 | 数据 **CC BY 4.0**；**API 代码 Apache-2.0**；**SMPL 模型另有许可** | 🟡 **与监控场景无关**；仅在需要 3D 动作参考时用 |
| **DAEMON / SN-VA / CCTV-Fights** | — | — | — | — | — | 🔴 DAEMON 同名论文是网络安全方向；SN-VA 无可核验页面；CCTV-Fights = NTU CCTV-Fights。**三者均不要单独引用** |
| **MSAD-HN / UCF-HN** | 100 / 67 段，10–16 s | 全部为**正常**视频 | 用于测 FAR | ModelScope / HF | **CC BY-NC 4.0** | 🟢 **可用于场景过拟合体检**（内部诊断用） |

**三条数据集结论**：① **许可的现实分布**【API 实测 + 官方页面】——**监控类数据集几乎全部是「学术使用 + 非商业」**（NTU CCTV-Fights 明确禁止任何商业使用与再分发）。**这意味着：我们的产品不能依赖任何公开监控数据集做训练或评测的数据来源，只能用它做「方法调研」与「内部 sanity check」。商业评测集必须自建。** 这一条主篇没有说透，是本篇的重要补充。② **视角覆盖的空白**——**所有主流 VAD 数据集都不是固定监控俯拍视角**：UCF-Crime/XD-Violence 是网络与影视，ShanghaiTech/Avenue/NWPU 是校园固定机位但分辨率与光照受控，DoTA 是行车第一人称；**我们的真实场景（球机夜视、俯拍、远距离）在公开数据里没有定量覆盖。** ③ **标注粒度排序**（对「事件级」越友好越好）：MEVA（活动级，多摄）> VIRAT（事件 + 轨迹）> DoTA（时序 + 空间 + 类别）> CCTV-Fights（帧级起止）> ShanghaiTech/UBnormal（帧级 + 像素）> XD-Violence（段级）> UCF-Crime（仅视频级）。

### 6.3 现有 benchmark 的已知缺陷（补充主篇）

| 缺陷 | 证据 | 影响 |
|---|---|---|
| **单一标注偏差** | LaAP/Prob-AUC 论文核心论点：「existing metrics are **significantly influenced by single annotation bias**」 | 单次标注的 AUC 不可靠 |
| **不奖励早期检测** | LaAP 证明 AUC/AP 对时间位置完全不敏感（0.900 的 AUC 对应 0.783/0.740/0.675 三种 LaAP） | **「早报警」和「晚报警」在 AUC 里同分** |
| **无法测场景过拟合** | UCF-HN / MSAD-HN 上 FAR 涨 42 个百分点 | **换机位 = 换分布**，已被实验证明 |
| **AUC 掩盖空间定位能力** | DoTA：AnoPred AUC 67.5 / STAUC 24.4 vs AnoPred+Mask AUC 64.8 / STAUC 42.1 | 只报 AUC 会选错方法 |
| **ShanghaiTech 已饱和** | AUC 97–98 | 无区分度，别做选型依据 |
| **PEL 在跨场景上系统性反向** | hard test AUC **16.35**（低于随机 0.5） | **AUC 高的方法在跨场景可能完全反向** |
| **弱监督数据只到视频级** | UCF-Crime 只有「是否异常」标签 | 无法监督细粒度事件边界 |
| **UBnormal 合成域差距最大** | FID 202.6 / FVD 698.0（UCF-HN 149.5/530.2，MSAD-HN 140.4/461.0） | 其上的数字对真实监控参考价值有限 |
| **XD-Violence 多事件混排** | LaAP 论文因此**放弃在 XD 上算 LaAP** | 长时多事件场景需自建指标 |
| **众包标注噪声** | Countix 拒绝「3 名标注员时间跨度重叠不足」的片段，取中位数 | 众包数据集的噪声是系统性的 |
| **HourVideo 揭示能力天花板** | Gemini 1.5 Pro 37.3% vs 人类 85.0% | 「长视频理解可用」是幻觉 |

---

## 7. 模型选型速查表（工程决策版）

> 图例：🟢 **可直接用** ｜ 🟡 **需改造** ｜ 🔴 **论文阶段别碰** ｜ 「许可」列均为本轮 **【API 实测】** 或官方页面确认结果。

### 7.1 事件理解与判读（L3 中心侧）

| 用途 | 模型 | 许可 | 规模 | 上下文 / 帧数 | 判定 |
|---|---|---|---|---|---|
| **主判读模型** | **Qwen3-VL-8B-Instruct** | **Apache-2.0** | 8B | **256K 原生 / 1M (YaRN)** | 🟢 **首选** |
| 边缘友好 | Qwen3-VL-4B-Instruct | Apache-2.0 | 4B | 256K / 1M | 🟢 |
| 上一代稳妥 / 大尺寸 | Qwen2.5-VL-7B / 32B-Instruct | Apache-2.0 | 7B / 32B | 32,768（YaRN 外推不推荐） | 🟢 32B 私有化部署 |
| **时序定位最强（开源）** | Qwen2.5-VL-72B-Instruct | Apache-2.0 | 72B | **768 帧 / 24,576 video token** | 🟡 Charades-STA **50.9 mIoU**，需多卡 |
| 轻量备选 / MIT 备选 | MiniCPM-V-4.5 / Phi-4-multimodal-instruct | Apache-2.0 / MIT | ~4B / ~5.6B | – | 🟢 |
| InternVL 系 | InternVL3-8B / InternVL3.5-8B / InternVL2.5-8B | Apache-2.0 / MIT | 8B | 32K | 🟢 **避开 `-hf` 变体** |
| ⚠️ 有条件 | InternVL3-8B-**hf** | **Qwen License** | 8B | – | 🟡 署名义务 + 月活 1 亿上限 |
| ⚠️ 有条件 | gemma-3-12b-it | **gemma** | 12B | – | 🟡 Gemma 专有条款 |
| ⚠️ 需签署 | VideoChat2_stage3_Phi3 | Apache-2.0 **+ gated** | 3B | 权重 14.7 GB，需 24 GB+ | 🟡 |
| ⚠️ 许可未核 | Chat-Uni3ify / Kimi-VL / TimeChat-Captioner | 无 tag 或未定位 repo | – | – | 🟡 **引用前必须核实** |

> **速度与显存**：官方模型卡**均未给出**推理速度或 VRAM 数值；§3.2 的 768 帧 / 24,576 token 是**输入上限**，不是速度指标。

### 7.2 检测 / 定位 / 姿态

| 用途 | 模型 | 许可 | 关键数字 | 速度 | 判定 |
|---|---|---|---|---|---|
| **闭集检测（首选）** | **RF-DETR-S/M/L** | **Apache-2.0**（N/S/M/L） | L: COCO 56.5 AP | **6.8 ms**（T4+TRT FP16, L） | 🟢 主篇已推荐 |
| 闭集检测 | D-FINE-L/X | Apache-2.0 | 54.0 / 55.8 AP | 7.5 / 11.5 ms | 🟢 仓库现役 |
| **开放词表（实时）** | **YOLO-World-L** | Apache-2.0 | LVIS 零样本 35.0 AP | **52.0 FPS**（离线词表）/ 17.6 FPS（在线） | 🟢 **候选生成器** |
| 开放词表 | YOLOE-v8-S / OWLv2-base·large | 开源 / Apache-2.0 | 比 YOLO-Worldv2-S **+3.5 AP**；LVIS rare 31.2 → **44.6 AP** | T4 快 1.4× / 快 | 🟢 2025 更优起点 / 批量类别首选 |
| 开放词表 | GroundingDINO-base（tiny/SwinB 无 tag） | Apache-2.0（tiny 待核） | 零样本 COCO 52.5 AP | 慢 | 🟡 只做候选 |
| 掩码 / 持物贴合 | **SAM 2.1-hiera-large** | Apache-2.0 | 图像比 SAM 快 6×；视频交互少 3× | 实时流式 | 🟢 |
| **姿态（边缘首选）** | **RTMPose-m** | **Apache-2.0** | COCO **75.8 AP** | **2.29 ms** GPU / 11.06 ms CPU | 🟢 **首选** |
| 姿态（轻量 / 服务器 / 拥挤） | RTMPose-t·s / ViTPose-H++ / AlphaPose | Apache-2.0 / Apache-2.0 / ⚠️未核 | 68.5·72.2 AP / 79.1·79.5（CrowdPose hard 65.6）/ COCO 74.6 CrowdPose 68.3 | 1.06·1.39 ms GPU / 慢 / 30 FPS V100 | 🟡 **AlphaPose 数字与 RTMPose 不可比** |
| 🔴 许可劝退 | YOLO-Pose | **AGPL-3.0** | – | – | 🔴 |
| 🔴 专用 HOI | DA-HOI / SGC-Net 等 | – | UV 44.43 / Full ~27 mAP | – | 🔴 **改用几何规则** |

### 7.3 VAD 与事件级评估

| 用途 | 方法 | 许可 | 关键数字 | 判定 |
|---|---|---|---|---|
| **事件级评估指标** | **LaAP**（`RethinkingVAD/laap.py`） | **MIT** | 把 10 个 SOTA 方法的 AUC↔LaAP 差异全暴露 | 🟢 **直接进 `gt_v2` 门禁** |
| **多轮标注一致性** | Prob-AUC/AP | **MIT** | 概率真值 + 归一化 | 🟢 直接用 |
| **场景过拟合体检** | UCF-HN / MSAD-HN | **CC BY-NC 4.0**（数据） | FAR 涨 42 个百分点 | 🟢 内部诊断用 |
| 弱监督打分器 | UR-DMU / VadCLIP | **MIT** / 见主篇 | UCF AUC 0.887·LaAP 0.693（**依赖预抽取 I3D**）/ 88.02 | 🟡 只做候选打分器 |
| 免训练 VAD | LAVAD | 见主篇 | UCF 80.28 AUC / **LaAP 0.592（跌最大）** | 🟡 及时性差 |
| **唯一双第一方法** | **GlanceVAD** | ⚠️ 未核 | UCF **AUC 0.937 + LaAP 0.818** | 🟡 **值得单独跟进** |
| ⚠️ 跨场景全失效反例 | CLIP-TSA | ⚠️ 未核 | AUC 0.900 最高但 **UCF-HN FAR = 1.000** | 🔴 不作选型依据 |
| 在线/实时架构参考 | MOVAD | ⚠️ 未核 | DoTA AUC 82.11；短期 Video Swin + 长期 LSTM | 🟡 架构可抄 |
| 🔴 远景失效 | HF2-VAD | ⚠️ 未核 | Ped2 99.31 AUROC；**作者自述远距离光流失效** | 🔴 |
| 🔴 骨架跨域崩溃 | STG-NF | ⚠️ 未核 | UCF-Crime **51.6**（≈随机）；**骨架提取仅 6.67 FPS** | 🔴 监控远景 |
| 🔴 交通向 | TTHF / MAVAD / arXiv:2507.09338 | ⚠️ 未核 | DoTA +5.4% AUC；AVACA 音频 +5.2% | 🟡 视角不同 |

### 7.4 专用检测（烟火 / 密度 / 跌倒）与 7.5 流式

| 用途 | 方案 | 许可 | 关键数字 | 判定 |
|---|---|---|---|---|
| **火焰/烟雾** | RF-DETR/D-FINE 自训 fire/smoke/other | Apache-2.0 | FireAndSmoke >22k 图 / 93k 实例；YOLO10 acc 89%、mAP@50 >91% | 🟢 **可直接用**（需困难负样本） |
| 火焰/烟雾训练数据 / 视频级烟雾 | FireAndSmoke / S-Firedata / MIVIA Fire & Smoke | 见平台条款 | S-Firedata 10,641 幅，IoU≥0.85，标签错误率<1%；MIVIA 烟雾 >35 h 含远镜头+云雾干扰 | 🟢 **申请制** / 🟡 |
| 跌倒 | **RTMPose-m + 几何规则 + ROI 分档**（VLM 直接判读：🔴 不做发现） | Apache-2.0 | 受控条件下 0.98–0.99；**真实 SBC 方案 AUC 0.957 但 81% 漏报在 >3 m** | 🟡 **需改造** |
| **人数计数** | 检测 + 跟踪（仓库已有） | Apache-2.0 | 逐 ID 轨迹，最准 | 🟢 **首选** |
| 密度分级 | CSRNet / PCC-Net 系 | ⚠️ 未核 | UCF_CC_50 MAE 240.0；运行时 89 ms | 🟡 **只报等级不报人数** |
| 抛洒物 | 区域 + 停留 + 轨迹差分（仓库已有） | 自研 | – | 🟢 **首选**，别训 debris 类别 |
| **StreamBridge** | 代码 **ASCL**（非 OSI）+ 数据 **CC-BY-NC-ND 4.0** | ❌ **不发权重**（版权） | OVO-Bench AVG 69.12–70.89；**轻量 0.5B 激活模型解耦** | 🟡 **架构必抄，代码不可商用** |
| **LiveCC** | ⚠️ LICENSE 未取到 | HF 上发布 | VideoMME 70.1；**<0.5 s/帧 @2 FPS**；7B 超 72B | 🟡 **依赖 ASR，监控打折** |
| SimpleStream / 流式训练数据 | 见主篇 / Stream-IT、StreamingQA-120K | – / 数据 NC-ND | **4 帧滑窗** OVO 67.7 / StreamingBench 80.59；60 万 / 128 万 | 🟡 **先做对滑窗**；数据仅研究 |
| **我们的选择** | superpod：免费信号分段 → 候选窗口 → 单次 VLM 判读 | 自研 | – | 🟢 **先做这个，别做记忆** |

## 8. 明确的劝退清单

### 🔴 论文阶段别碰

1. **专用 HOI 检测器**（DA-HOI / SGC-Net / HOTR / QPIC / PViC）——闭集 ~27 mAP、开放词表 ~44 mAP，且训练数据与监控零重叠。**改用「检测 + 几何 + 时序」四行规则。**
2. **弱监督 VAD 作为告警源**（VadCLIP / UR-DMU / Holmes-VAU / ProDisc）——需每机位重训 + 调阈值，且**不报误报率**。**降级为候选打分器。**
3. **HF2-VAD / STG-NF 等骨架与光流路线用于监控远景**——HF2-VAD 作者自述远距离光流失效；STG-NF 在 UCF-Crime 仅 51.6（≈随机），且骨架提取只有 6.67 FPS。**近距离固定机位可用，远景不可。**
4. **VLM 直接做火焰/烟雾发现**——云、雾、夕阳、异色烟雾是公开数据集明确标注的失败模式。**用专用检测器。**
5. **用 VLM / Countix 数人数**——Countix 数的是重复动作次数（任务错配）；VLM 在密集小目标计数上不可靠。**用检测 + 跟踪。**
6. **端到端长视频问答**——HourVideo 上 Gemini 1.5 Pro 仅 37.3%，GPT-4「略优于随机」。**先做检索，再做理解。**
7. **「让 VLM 在 1 小时视频里自己找事件」**——ExtremeWhenBench 证明 85% 失败源于检索；LaAP 证明及时性需要专门指标。**先切段。**
8. **把「群体行为异常」做成全自动告警**——意图类事件，无可靠指标。**只做「密度分级」自动告警，行为异常走人工复核。**
9. **跌倒检测的通用模型直接用**——所有 98% 数字都是 3 m 内 + 100 lux 以上的受控条件。**用姿态 + 规则 + 分档。** 另：**Real-IAD / Real-IAD D³ 进 VAD 选型表**——那是工业质检数据集，与视频异常检测无关。

### 🔴 许可劝退

10. **YOLO11 / YOLO26 / YOLO-Pose**（AGPL-3.0）——按 `docs/perception-models.md` 白名单不能进生产。
11. **StreamBridge 代码进产品**——Apple Sample Code License，非 OSI，数据 CC-BY-NC-ND 4.0。**抄架构，不抄代码。**
12. **任何以「学术用途」条款提供的监控数据集用于训练或商业评测**——NTU CCTV-Fights 明确禁止商业使用与再分发；UCF-Crime / XD-Violence / MSAD / DoTA 等均有类似条款。**商业评测集必须自建。**
13. **InternVL3 的 `-hf` 权重当作 Apache-2.0**——它是 Qwen License（月活 1 亿上限 + 署名义务）。**用原生 repo 的 Apache-2.0 权重。**
14. **把「HF 上没有 license tag」当作「可以商用」**——Florence-2、Kimi-VL、grounding-dino-tiny、VideoLLaMA2 都属于这一类，必须人工核对。

---

## 9. 本篇的行动建议（按优先级）

| # | 动作 | 依据 | 工作量 |
|---|---|---|---|
| 1 | **把 `laap.py` 与 `prob_auc_ap.py`（MIT）引入 `gt_v2` 门禁**，与事件级 P/R、FA/路/小时并列 | §2.1、§2.2 | 小（numpy + sklearn） |
| 2 | **自建 FA/路/小时 与 MTTD p50/p95 两个指标**——全领域空白，别指望有论文可引 | §2.5 | 中 |
| 3 | **改用「场景过拟合体检」流程**：从本机位正常视频生成困难正常集，测 FAR；并把该结论写进选型评审 checklist——任何模型必须报「在同场景正常视频上的 FAR」 | §2.2 | 中（可复用扩散模型生成流程） |
| 4 | **边缘检测器换 RF-DETR-S/M（L，Apache-2.0，6.8 ms）**，姿态上 RTMPose-m（Apache-2.0，2.29 ms） | §7.2 | 小 |
| 5 | **中心侧判读用 Qwen3-VL-8B（Apache-2.0）**，输入 ≤32 帧 / ≤30 s，输出必须带依据帧 | §3.1、§3.2 | 中 |
| 6 | **所有 Video-MME 预期改用「无字幕」口径**（7B 65.1 / 72B 73.3，非 71.6 / 79.1） | §3.2 | 零成本（改文档） |
| 7 | **烟火走「专用检测器 + 困难负样本 + 视频状态机」**，不用 VLM 发现 | §5.1 | 中 |
| 8 | **抄 StreamBridge 的「0.5B 激活模型决定何时说话」结构**，实现我们的事件触发门控 | §3.6 | 中 |
| 9 | **跌倒走「姿态 + 几何 + ROI 分档（<3 m 且 >100 lux 才自动告警）」** | §4.2 | 中 |
| 10 | **参照 HourVideo 的 4 类 18 子任务设计自建评测集**（摘要/感知/推理/导航），不要只测「发生了什么」 | §3.2、§6.1 | 大 |
| 11 | **停止在任何文档里引用 TEAD / VideoAD / AnomalyFormer / HVSD / DAEMON / SN-VA**（要么不存在，要么指别的东西） | §2.3、§6.2 | 零成本（改文档） |

---

## 10. 本篇的来源清单

### 论文（arXiv，本轮实际打开）
- **Rethinking VAD（LaAP）** — arxiv.org/abs/2505.19022 · arxiv.org/html/2505.19022v2 · github.com/Kamino666/RethinkingVAD
- **Qwen2.5-VL** — arxiv.org/abs/2502.13923 · arxiv.org/html/2502.13923v1 ｜ **Qwen3-VL** — arxiv.org/abs/2511.21631 · arxiv.org/pdf/2511.21631.pdf
- **HourVideo** — arxiv.org/abs/2411.04998 · hourvideo.stanford.edu/ ｜ **RTMPose** — arxiv.org/abs/2303.07399 · arxiv.org/pdf/2303.07399v1.pdf
- **TempCompass** — arxiv.org/abs/2403.00476 · arxiv.org/pdf/2403.00476.pdf · github.com/llyx97/TempCompass
- **Countix / RepNet** — arxiv.org/abs/2006.15418 ｜ **IVAC-P²L**（RepCount/UCFRep/Countix 统计）— arxiv.org/html/2403.11959v2
- **LiveCC** — arxiv.org/abs/2504.16030 · arxiv.org/html/2504.16030v1 ｜ **StreamBridge** — arxiv.org/abs/2505.05467 · github.com/apple/ml-streambridge
- **HF2-VAD** — arxiv.org/abs/2108.06852 ｜ **HF²-VAD_AD** — arxiv.org/abs/2406.06423 ｜ **Zero-Shot VAD**（STG-NF / MocoDAD 对照表与运行时）— arxiv.org/pdf/2509.11058v1
- **DoTA** — arxiv.org/abs/2004.03044 · github.com/MoonBlvd/Detection-of-Traffic-Anomaly ｜ **MOVAD** — arxiv.org/abs/2302.10719
- **简化 TAD** — arxiv.org/abs/2507.09338 ｜ **TTHF** — arxiv.org/abs/2401.03522 ｜ **MAVAD** — arxiv.org/abs/2305.15084
- **Real-IAD** — arxiv.org/abs/2403.12574 ｜ **Real-IAD D³** — arxiv.org/abs/2504.14221 ｜ **PCC-Net** — arxiv.org/abs/1905.10085 ｜ **AIST++** — arxiv.org/abs/2101.08779
- **VideoChat / MVBench** — arxiv.org/abs/2305.06355 · arxiv.org/abs/2311.17005 ｜ **VAD 综述** — arxiv.org/abs/2409.05383 ｜ **Quo Vadis** — arxiv.org/abs/2412.18298
- **AnyGroundBench**（⚠️ 详情经中文媒体转述）— arXiv:2607.02269 ｜ **RoLID-11K** — arXiv:2601.00398 ｜ **PoseC3D** — arxiv.org/abs/2104.13586 ｜ **CTR-GCN** — arxiv.org/abs/2107.12213

### 期刊与会议
- Catargiu et al., *YOLO-Type Detectors on a New Open Fire and Smoke Dataset*, Sensors 24(17):5597 — https://pmc.ncbi.nlm.nih.gov/articles/PMC11398105/
- 跌倒：Patel et al., Image and Vision Computing 149:105164 (2024-09) ｜ *Low-Cost Non-Wearable Fall Detection System*, MDPI Sensors — https://www.mdpi.com/resolver?pii=s24175592 ｜ Dutt et al., Applied Sciences (2024) ｜ Kang et al., JKSIE 47(4) (2024-12) ｜ *Reducing false fall alerts*, Missouri 硕士论文 (2024) — https://www.mospace.umsystem.edu/xmlui/handle/10355/105961
- 群体行为：*Detecting Abnormal Behavior Events and Gatherings in Public Spaces*, AI (2025-12) — https://www.mdpi.com/2224-2708/14/4/69 ｜ *A Survey on Crowd Scene Anomaly Detection*, Automation, Control and IT (2025-12) ｜ Zhang et al., Applied Soft Computing 201:115484 (2026) — https://dl.acm.org/doi/10.1016/j.asoc.2026.115484
- Tanveer et al., *Real-time detection of rare roadside obstacles using YOLOv8-n*, PLOS ONE 21(6):e0350732 (2026)
- Browne, *Evaluation of Automatic Incident Detection Algorithms*, McMaster 学位论文（**MTTD/FAR-per-hour 历史定义来源**）— https://macsphere.mcmaster.ca/bitstream/11375/24625/1/browne_roger_2004Aug_masters.pdf

### 数据集与榜单官方页
- NTU CCTV-Fights（ROSE Lab）— https://rose1.ntu.edu.sg/dataset/cctvFights ｜ AIST++ 下载与条款 — https://google.github.io/aistplusplus_dataset/download.html · API https://github.com/robotPin/aistplusplus_api
- MEVA — https://mevadata.org/ ｜ VIRAT — https://viratdata.org/ ｜ AI City — https://www.aicitychallenge.org/
- S-Firedata（国家地球系统科学数据中心）— https://nnu.geodata.cn/news/newsDetails.html?newsguid=91901887078000
- Awesome VAD — https://github.com/Junxi-Chen/Awesome-Video-Anomaly-Detection ｜ HICO-DET UV 榜 — https://www.sota2.com/research/sota/human-object-interaction-detection-on-hico-det-uv ｜ TempCompass 榜（第三方聚合）— https://llm-stats.com/benchmarks/tempcompass ｜ RoLID-11K — https://github.com/xq141839/RoLID-11K

### GitHub / HF（本轮实际打开或 API 查询）
- https://github.com/Kamino666/RethinkingVAD（MIT 代码 + CC BY-NC 4.0 数据）｜ https://github.com/henrryzh1/UR-DMU（MIT）｜ https://github.com/LiUzHiAn/hf2vad
- https://github.com/open-mmlab/mmpose/tree/dev-1.x/projects/rtmpose（Apache-2.0）｜ https://github.com/hitminxuanwang/livecc ｜ https://github.com/apple/ml-streambridge（ASCL + CC-BY-NC-ND 4.0）
- https://github.com/OpenGVLab/Ask-Anything/tree/main/video_chat2
- HuggingFace API 逐个核实（26 个 repo）：`Qwen/Qwen2-VL-7B-Instruct`、`Qwen/Qwen2.5-VL-{7B,32B,72B}-Instruct`、`Qwen/Qwen3-VL-{4B,8B,32B}-Instruct`、`DAMO-NLP-SG/VideoLLaMA3-7B`、`OpenGVLab/InternVL3-8B`、`OpenGVLab/InternVL3-8B-hf`、`OpenGVLab/InternVL3_5-8B`、`OpenGVLab/InternVL2_5-8B`、`openbmb/MiniCPM-V-4_5`、`lmms-lab/LLaVA-Video-7B-Qwen2`、`OpenGVLab/VideoChat2_stage3_Phi3`、`OpenGVLab/VideoChat-Flash-Qwen2-7B_res448`、`microsoft/Phi-4-multimodal-instruct`、`google/gemma-3-12b-it`、`IDEA-Research/grounding-dino-{base,tiny}`、`google/owlv2-{base,large}-patch{16,14}-ensemble`、`google/siglip2-so400m-patch14-384`、`facebook/sam2.1-hiera-large`、`laion/CLIP-ViT-H-14-laion2B-s32B-b79K`、`openai/clip-vit-large-patch14`、`microsoft/Florence-2-{base,large}`、`moonshotai/Kimi-VL-A3B-Instruct`

## 11. 本篇的不确定性清单（请勿当作已验证结论）

| # | 事项 | 缺口 |
|---|---|---|
| 1 | **VideoLLaMA / VideoLLaMA2 的权重许可** | LLaMA 2 社区许可的具体约束未核到原始 LICENSE 文件，标注【未核验】 |
| 2 | **Chat-Uni3ify / TimeChat-Captioner 的模型 repo 与许可** | HF 搜索无结果，GitHub 侧有代码但权重发布渠道不明 |
| 3 | **Kimi-VL / Florence-2 / grounding-dino-tiny / CLIP-ViT-L 的 license tag 为空** | 本篇只说「必须人工核对」，**未读 README/LICENSE 得出结论** |
| 4 | **VideoLLaMA3 / MiniCPM-V / Qwen 系列的推理速度与显存** | 官方模型卡未给出，本篇未提供实测数字；§7.1「速度」列留空 = 「官方未公开」，**不是「很快」** |
| 5 | **AlphaPose / PCC-Net / VadCLIP / LAVAD / GlanceVAD / MOVAD 的许可证** | 本篇未逐个核实（只有 UR-DMU 的 MIT 有镜像页佐证） |
| 6 | **Qwen3-VL 的 Charades-STA / Video-MME 等基准数字** | 未在原文中核到具体表格值；**主篇 §3.1 中 Qwen3-VL 行多为「–」，本篇维持这一处理** |
| 7 | **「256K token ≈ 30 分钟、1M ≈ 2 小时」的官方口径** | 未在 Qwen3-VL 论文或模型卡中核到该表述，§3.2 已标注为应改述 |
| 8 | **AnyGroundBench 的模型分数** | 来自中文媒体报道（搜狐），**未核到原论文表格** |
| 9 | **HOID-R1 的 mAP ≈ 50.0** | 来自第三方综述站点（emergentmind），未核到原论文 |
| 10 | **RoLID-11K 的「Transformer 精度最好但实时受限」** | 来自中文转述的论文摘要，未核到原表格 |
| 11 | **FireAndSmoke 的 YOLO10 accuracy 89% / mAP@50 >91%** | 来自 Sensors 论文摘要，**未核到完整对比表逐项数值** |
| 12 | **监控视角下的定量退化** | 补了 UCF-HN/MSAD-HN 的 FAR 证据（场景过拟合），**但那是「同场景不同正常样本」，不是「俯拍远景 vs 训练分布」**；§3.2「VLM 在俯拍远景能力打对折」的判断**依然没有直接数据支持** |
| 13 | **本篇未覆盖主篇全部内容** | VAD 三路线主干、Video-LLM 主表、开放词表主表、落地矩阵、token 成本模型请回主篇查阅 |

---

> **本篇与主篇的衔接**：主篇回答「哪些能力今天能落」，本篇回答「**怎么验收**」与「**许可能不能过**」。两份合起来才构成完整选型依据。
> **如果只记三条**：① **LaAP（MIT）把「早报警」变成了可计算指标，且它证明 AUC 会把早报警和晚报警排成同一档。** ② **场景过拟合不是猜测：同一场景的正常视频上，主流 VAD 方法的 FAR 会涨 42 个百分点，极端到 1.000。** ③ **HourVideo 上 Gemini 1.5 Pro 只有 37.3%，人类 85.0%——「让大模型看一小时视频然后判断」这条路，今天不成立；先做检索和切段。**
