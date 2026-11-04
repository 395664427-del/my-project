# 开放世界视频异常分析中的预算化证据获取
### Budgeted Evidence Acquisition for Open-World Video Anomaly Analysis
**学术研讨底稿 · 2026-11-02 · Panoptes / 九问百目**

> 这是一份**研究议程**，不是产品说明，也不是已完成论文。
> 目的：把“视频异常分析”从“单次 VLM 问答”重述为一个可形式化、可证伪的问题，并说明我们已有的
> 工程 testbed 能支持哪些实验、不能支持哪些结论。
> 配套幻灯片：`PKU-RESEARCH-2026-11-02.pptx`；系统架构另见浅色架构图。

---

## 摘要

现有视频异常分析大致分为两条线：一条是闭集异常检测，输出 anomaly score 与时间定位；另一条是
长视频视觉语言模型/Agent，输出自然语言答案。前者假设异常分类固定、标注充足；后者假设答案可以由
模型语义直接给出。两者都很少把**“在预算内去哪里找证据、何时停、如何证明”**作为一等对象。

我们提出一个不同的抽象：把开放查询下的视频分析写成**预算约束下的部分可观测序贯决策**
（budgeted partially observable evidence acquisition）。系统在工具集（粗看、放大、密集帧、检测、
测量、OCR、记忆检索）上选择动作，维护证据与覆盖，输出分级结论（confirmed / suspected / absent /
unknown）以及时间区间、证据集和未看范围。核心假设是：**确定性测量与开放语义分离**，并用有界
Agent 循环组织证据，能在固定预算下提高事件级可靠性与可审计性。

我们有一个可运行的工程 testbed（真实网关、P0–P6 管线、18 个只读工具、run/step/trace、23 例窗口
GT、8 段视频），但**没有独立事件级 GT**，因此本文只报告 pilot 现象，不报告准确率。本文的重点是
研究问题、假设、评测协议、有效性威胁，以及与北大老师讨论的合作切入点。

---

## 1. 背景与动机

### 1.1 三个不可回避的事实

**（1）开放世界。** “异常”不是固定类别：同一段路口的“停车”可能是等红灯，也可能是事故后的滞留；
铁路上的“人”可能是巡检员、乘客或入侵者。闭集分类器（UCF-Crime、XD-Violence 等）可以给出
anomaly score，但无法回答用户临时提出的开放问题，也无法给出可复核的证据。

**（2）部分可观测。** 关键事件往往只占几秒；单次 VLM 看几帧，没有“倒回去逐帧/放大”的动作；
均匀抽帧在长视频上必漏。人类值班员的优势不是“看得多”，而是**知道什么时候该凑近看**。

**（3）成本与可验证性。** 7×24 流、上百路摄像头，token/延迟有硬预算；结论必须能被人复核：
看了哪一段、测了什么、模型原话是什么、哪些时段没看。否则“没看到”会被误读成“没有”。

### 1.2 一个更准确的抽象

> 不是“模型能不能看懂一帧”，而是：**在预算内，去哪里找证据、何时停、如何证明。**

这个抽象把“回答”变成“证据获取 + 校准 + 覆盖声明”，也把评测从答案准确率扩展到搜索轨迹与成本。

---

## 2. 相关工作与缺口

| 研究线 | 代表工作/数据 | 优化什么 | 假设 | 缺什么 |
|---|---|---|---|---|
| 闭集视频异常检测 | UCF-Crime (Sultani et al., CVPR'18)、XD-Violence (Wu et al., ECCV'20)、ShanghaiTech、Avenue | anomaly score / 时间定位 | 异常分类固定、标注充足 | 开放查询、证据、预算 |
| 长视频 VLM / Agent | Video-MME (Fu et al., 2024)、LongVideoBench (Wu et al., NeurIPS'24)、VideoAgent (Wang et al., ECCV'24) | QA 准确率 / 长上下文 | 答案可由语义直接给出 | 物理测量、覆盖、校准、成本 |
| 主动感知/序贯决策 | Bajcsy, Active Perception (1988)；Howard, Information Value Theory (1966) | 下一步看哪里 | 多在机器人/合成环境 | 开放世界异常语义、可复核证据、真实长视频 |

**Gap：** 缺少一个把“证据获取”作为一等对象的评测框架——预算 B、覆盖 cov、校准、事件级时空定位、
搜索轨迹，同时被度量。我们不主张“新基础模型”，主张一个新的 problem setting + 可复现 testbed +
评测协议。

---

## 3. 问题形式化

### 3.1 记号

- 视频 V = {f_t}, t = 1..T；开放查询 q；
- 潜在事件 e = (type, [s, e], participants, relation) 或 ∅；
- 工具动作 a ∈ A：scan / zoom / dense_frames / detect / measure / OCR / retrieve；
- 动作窗口 w；观测 o = (m, s, c)：测量 m、语义 s、覆盖 c；
- 策略 π；预算 B = (N_tool, N_frame, C_token, L_time)；
- 输出 y ∈ {confirmed, suspected, absent, unknown}、时间区间 [s, e]、
  证据集 E、覆盖声明 cov。

### 3.2 形式化

把它写成 POMDP ⟨S, A, O, T, Z, R, γ⟩：状态包含事件、场景与已有证据；belief b(s)；
动作的 **value of information** 决定下一步看哪里；当 VOI 低于成本时停止。

```
max_π  E[ U(y, e, E) − λ · cost(π) ]
s.t.   cost(π) ≤ B,  calibration ≤ ε,  cov 满足声明
```

U 可分解为：事件级 F1 / 时间 IoU / 证据可审计性 / 覆盖惩罚。

### 3.3 一个诚实的限定

当前系统不是 POMDP 求解器，而是它的一个 **heuristic instantiation**。形式化的价值在于把
“看哪里/何时停”变成可比较、可证伪的对象；不是声称已经解了 POMDP。

---

## 4. 核心假设

**H1（分离假设）**：在固定预算下，measurement-first + 有界证据获取，相比“均匀抽帧 + 单次 VLM”，
能提高事件级 F1 与证据可审计性，而不增加总成本。

这个假设允许竞争性解释：提升可能只来自更多帧。必须做**等帧数/等 token**消融，否则不成立。

**H2（策略假设）**：场景条件化的粗看→精看策略，在同等预算下优于固定均匀采样。
**H3（校准假设）**：测量与 VLM 冲突时，校准融合比任一单信号 ECE 更低、风险-覆盖更优。
**H4（停止假设）**：VOI/序贯停止比固定轮次更优。
**H5（代理假设）**：窗口级 GT 能预测事件级表现；若不能，评测本身需要重做。

---

## 5. 研究问题

- **RQ1 形式化**：预算化证据获取能否比“单次问答/均匀采样”更好地刻画开放视频分析？
- **RQ2 策略**：场景条件化的粗看→精看，能否在同等预算下提高 window recall？
- **RQ3 冲突**：测量与 VLM 冲突时，如何校准融合，减少“自信地看错”？
- **RQ4 停止**：证据充分性/停止条件能否用序贯检验或 VOI 形式化？
- **RQ5 评测**：如何评测搜索轨迹、覆盖与校准，而不只是最终答案？
- **RQ6 泛化**：策略与校准能否跨场景（道路/铁路/室内）与跨数据集迁移？

每个 RQ 都对应一个可操作实验；不是“再训一个更大的模型”。

---

## 6. 工程 testbed 与 pilot 现象

### 6.1 testbed 有什么

- 真实网关、P0–P6 管线、A2/A3、18 个只读工具（scan/zoom/dense/detect/measure/OCR 等）；
- run/step/trace、计划 vs 实际、预算/降级、覆盖声明；
- 23 例窗口 GT、8 段视频、开放问题轨迹；
- 单段 42.58s 路口：8m27s、3 事件（2 confirmed / 1 suspected）、14k 字报告。

### 6.2 三个 pilot 现象

1. **窗口可被找到**：23 例窗口 GT，首轮 22/23 命中；唯一失败是网关抖动。但 gold 来自报告回填，
   只能当 pilot。
2. **测量与语义冲突**：VLM 说“看不到接触”，L4 说 gap 0、接触 4.33s；报告只能并列 + 人工复核。
   → RQ3 校准融合。
3. **开放问题可自主探索**：“到底有没有事故”不提供秒数；agent 自己 scan/dense，46–52s，
   给出“疑似 + 未看时段”。→ RQ2/RQ4 策略与停止。

### 6.3 不能说什么

- 不能把 22/23 说成准确率/召回率；
- 不能把 8m27s 说成在线首警延迟；
- 不能把 46–52s 说成实时；
- 不能把 23 例说成独立人工事件 GT。

---

## 7. 评测设计

### 7.1 数据与标注

- **公共集**：UCF-Crime、XD-Violence、ShanghaiTech、Avenue；用于封闭集对照与迁移。
- **自建集**：30–60 段，按场景（道路/铁路/室内）× 事件类型 × 硬负样本分层；含夜间/雨雾。
- **标注**：事件类型、时间边界（帧/秒）、参与者、关系、证据充分性；2 人独立 + 仲裁。
- 先测 **IAA**（时间 IoU / 事件一致性），再谈模型指标。

关键不是“有没有事故”，而是：事件边界到哪一帧？多因一果/险情怎么标？证据不足时允许 unknown 吗？
两个标注员不一致如何仲裁？

### 7.2 指标

- 事件级 P/R/F1 @ tIoU 0.1/0.3/0.5；
- window recall@k；coverage / abstention；
- answer accuracy；ECE / risk-coverage；
- cost：token / calls / latency；human audit time。

### 7.3 基线与消融

- 基线：uniform sampling + VLM；one-shot VLM；retrieval + VLM；heuristic two-speed；ours；
  oracle window（上界）。
- 消融：去掉 measurement / scene / memory；去掉 coverage 约束；固定 3 轮 vs VOI 停止；
  等帧数/等 token 控制。

**关键控制**：任何“提升”必须在等帧数/等 token 下比较；否则只是看得更多。

### 7.4 统计

先做功效分析（区分 80% vs 90% 需要多少段）；配对 bootstrap 95% CI；按视频分层，不按片段独立；
预注册主指标；报告所有负结果；多模型版本重复测 prompt/版本漂移。

---

## 8. 有效性威胁

1. **标注主观性**：事件边界与“险情”定义不一致；
2. **数据泄漏**：同一视频跨 split；
3. **VLM 版本漂移 / prompt 敏感**；
4. **成本测量口径不一致**；
5. **小样本 + 多指标** → 假阳性。

如果只能做一件事：**先建立独立事件 GT 与 IAA**，否则后面所有数字都不可解释。

---

## 9. 合作切入点与开放问题

### 9.1 三个方向

- **A · Benchmark / 标注协议**：30–60 段，事件边界、硬负样本、证据充分性、IAA。
- **B · 预算化搜索策略**：POMDP / VOI / 序贯停止；与启发式、学习策略比较。
- **C · 测量-语义校准**：冲突检测、概率融合、conformal / 风险-覆盖。

### 9.2 想请教授拍板

1. 这个 problem setting 是否成立？还是只是工程包装？
2. 投哪个社区：CV / NLP / HCI / 系统？
3. 金标准应该是事件、证据还是决策？
4. 搜索策略能否独立于最终答案评测？有没有公认 benchmark？
5. 测量-语义冲突，应该用概率融合、证据理论，还是风险-覆盖？
6. 能否共建 30–60 段交通/校园/铁路 benchmark？

目标：把“工程集成”变成可证伪的研究问题；先做 A，B/C 并行小规模。

---

## 10. 结论

我们不主张一个新的视频基础模型。我们主张：

1. **问题重述**：开放视频分析 = 预算化证据获取，而不是单次问答；
2. **方法分工**：判别式测量 + 通用语义 + 有界 Agent；
3. **评测转向**：从答案准确率转向事件级定位、覆盖、校准、成本与搜索轨迹；
4. **可证伪**：先写清楚什么结果会推翻我们，再谈系统。

现有工程 testbed 足以支持 pilot 与实验平台，但**不足以支持准确率结论**。这正是希望与北大合作的地方：
一起把 GT、评测协议与统计设计做扎实。

---

## 参考文献（selected）

1. Sultani, Chen, Shah. Real-world Anomaly Detection in Surveillance Videos. CVPR 2018.
2. Wu et al. Not only the Whole Video: A Benchmark for Violence Detection. ECCV 2020.
3. Luo et al. A Revisit of Sparse Coding Based Anomaly Detection in Stacked RNN. ICCV 2017.
4. Mahadevan et al. Anomaly Detection in Crowded Scenes. CVPR 2010.
5. Fu et al. Video-MME: A Comprehensive Evaluation Benchmark for Multi-modal LLMs in Video Analysis. 2024.
6. Wu et al. LongVideoBench: Long-context Interleaved Video-Language Understanding. NeurIPS 2024.
7. Wang et al. VideoAgent: Long-form Video Understanding with LLM as Agent. ECCV 2024.
8. Bajcsy. Active Perception. Proceedings of the IEEE, 1988.
9. Howard. Information Value Theory. IEEE Trans. SSC, 1966.
10. Guo et al. On Calibration of Modern Neural Networks. ICML 2017.
11. Li et al. Evaluating Object Hallucination in Large Vision-Language Models. EMNLP 2023.
12. Angelopoulos, Bates. A Gentle Introduction to Conformal Prediction. 2021.

> 注：以上为与论证直接相关的 selected references；正式论文需补全 VAD / video-agent / calibration
> 三条线的系统综述。部分年份/ venue 以正式出版为准。
