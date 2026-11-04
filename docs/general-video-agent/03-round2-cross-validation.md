# Round 2 · 独立调研交叉验证（2026-10-31 第二轮）

> 状态：**讨论稿 v0.1（2026-10-31，同日第二轮）**。
> 本文是对 [`00-research-gap-roadmap.md`](00-research-gap-roadmap.md)（Round 1）结论的**独立重查**：
> 不改变其路线图（O0–O4）与 Round 1 决策记录（§11），只做四件事——
> ①用全新检索渠道独立验证 Round 1 的结论；②补充 Round 1 未覆盖的新证据（约 90 个来源）；
> ③标注需要微调的判断（M1–M5）；④给出 `00` §7 开放问题的建议答案。
>
> 方法：四路并行独立调研（商业平台 / 学术场景与异常检测 / Video-LLM 与视频智能体 / 系统研究与跨镜工程），
> 检索通道与 Round 1 不同（Round 1 走 curl + r.jina.ai；本轮走搜索引擎 + 官网/arXiv/GitHub 直抓）。
> 证据标注沿用仓库惯例：**[同行评议]** / **[论文自报]** / **[厂商宣称]** / **[官方文件]** / **[媒体]** / **[待验证]**（我们的推断）。
> 所有价格与产品状态以 2026-10-31 调研当日为准，采购前须复核。

---

## 0. TL;DR

1. **Round 1 的十条核心结论全部得到独立印证，无一被推翻。** 两轮调研在检索通道、检索词、
   时间窗都不同的情况下收敛到同一套判断——路线 C（边缘结构化 + VLM 复核）、两级注意力经济、
   "预判只承诺三级"、"跨机位只做线索级"、"VAD 不做主路径"、"长视频靠检索+定位"。
2. **两处修正**：
   - **M1**：不投入**专用流式 VLM 架构**。VSAS-Bench（Apple）显示"改造通用 VLM"反超专用流式模型；
     StreamingBench 天花板 66.01。流式能力用"通用 VLM + 滑窗 + 事件触发"实现。
   - **M2**：跨机位真实世界预期再收紧。真实世界 MTMC HOTA≈45【论文自报】vs AI City 2024
     真实集冠军 71.9——sim2real 鸿沟约 27 个 HOTA 点。
3. **三条新的强证据**：斯德哥尔摩地铁 14 站部署的**同行评议**结果（自杀性撞车 IRR 0.27）；
   Coronado 桥 $145M AI 防轻生项目开工；Genetec / Verkada / NVIDIA / 大华 / 宇视在 2024–2026
   全面把 LLM/VLM 叠加在"检索 + 告警 + 报告"层而**不替换检测器**。
4. **开放问题 #8（强模型支持图片输入）已有答案**：Qwen3-VL 全系 Apache-2.0（含 8B 档），
   默认 2 fps、原生 256K→1M 上下文、文本-时间戳对齐；可自托管或走 OpenAI 兼容网关。
5. **反面证据强化"不做秀"纪律**：Axon Draft One（RCT 未显示省时；公开记录核查发现报告事实
   出错）、Evolv（FTC 和解）、Verkada 打架检测第三方实测 5 次真实打斗只报 1 次。
   "自动报告生成""全自动判定"的对外承诺维持最保守档。
6. **`02-overall-system-design.md` 有三处待修**（见 M4）：YOLOv10 属 Ultralytics 系（AGPL，
   违反附录 B 许可白名单）应改为 RF-DETR；Qwen2-VL 应更新为 Qwen3-VL；其 Phase 0–3 与
   `00` 的 O0–O4 周期/验收标准需对齐为单一口径。

---

## 1. Round 1 结论 × Round 2 独立证据对照

| Round 1 结论（`00` §0/§2） | Round 2 独立证据 | 判定 |
|---|---|---|
| 两级注意力是经济学必然；VLM 不进逐帧路径 | 成本：Gemini Flash 档**连续** 1 fps ≈ **$78–86/路/月** vs **事件触发**（50 告警/日）≈ **$0.5/路/月**，量级差 100–500×；系统研究级联加速：NoScope 265–15,500×、Focus 100–1,000×、TASTI 24×（[arXiv:1703.02529](https://arxiv.org/abs/1703.02529) / [1801.03493](https://arxiv.org/abs/1801.03493) / [2009.04540](https://arxiv.org/abs/2009.04540)）；NVIDIA 官方明确"绝不要把 VLM 放进逐帧路径"（VSS 复核单 H100 147 路、1.01 s） | ✅ 印证并量化 |
| 路线 C（边缘结构化 + VLM 复核）是行业收敛点 | Genetec 2025-09 Security Center SaaS LLM 自然语言调查（[新闻稿](https://www.genetec.com/press-center/press-releases/2025/09/genetec-delivers-faster-smarter-investigations-in-security-center-saas)）；Verkada 2024-05 AI-Powered Search、2024-09 自由文本告警规则（[博客](https://verkada.com/blog/ai-powered-search/)）；NVIDIA Metropolis 转向 agent 化（VSS Blueprint / Cosmos / Switchyard，[developer.nvidia.com/metropolis](https://developer.nvidia.com/metropolis)）；大华星汉"AI 文图搜索 + LLM 交互"；宇视 SOP 智能体；开源 DeepCamera（3.1k★）自发采用"检测触发 + VLM 复核"同构 | ✅ |
| 云端全量视频 API 路线已死 | Google Video Intelligence API **官方弃用**（2026-09-14 起 deprecated，2027-09-14 关停，[官方文档](https://docs.cloud.google.com/video-intelligence/docs/deprecations)）；Azure Video Indexer 重心转向边缘 Arc + 生成式摘要 | ✅ |
| 端到端 VAD 不做主路径 | VAD 基准通胀审计 [arXiv:2608.21854]：视频级分类器 81–97% micro-AUROC 而 **within-video 仅 ≈50%**；Holmes-VAD UCF-Crime AUC 89.51 / XD AP 90.67【论文自报】，但仍无 FA/h 产品指标 | ✅ |
| 长视频单体模型不可靠；"分段索引 + 按需细看"路线正确 | VideoAgent：8.4 帧迭代选择胜过均匀采样 180 帧（EgoSchema 60.2% vs 59.6%，[arXiv:2403.10517](https://arxiv.org/abs/2403.10517)）；MoReVQA 三阶段分解（[2404.06511](https://arxiv.org/abs/2404.06511)）；与 Round 1 的 ExtremeWhenBench（开源 Video-LLM 全崩）互相印证 | ✅ |
| 流式：先把滑窗做对 | StreamingBench 最高总分仅 66.01（[arXiv:2411.03628](https://arxiv.org/abs/2411.03628)）；**VSAS-Bench：改造通用 VLM（Qwen3-VL-4B）反超专用流式模型 Dispider 约 3%**（[arXiv:2604.07634]） | ✅ + 修正 M1 |
| VLM 是法官不是摄像头（幻觉/计数/时序短板） | VideoHallucer：GPT-4o 总分 53.3（人类 85.0），**时序类接近随机**（[arXiv:2406.16338](https://arxiv.org/abs/2406.16338)）；POPE 目标幻觉普遍（[2305.10355](https://arxiv.org/abs/2305.10355)）；级联实证：零售盗窃检测把 VLM 调用降 240×（precision 89.5% @ recall 59.3%，[arXiv:2604.14846]）、车路误报 7.4%→2.8%（[2604.23934]） | ✅ |
| 跨机位 = 线索级，不做身份断言 | AI City 2023 合成数据冠军 IDF1 0.954 → 2024 真实集冠军 HOTA 71.9 → **真实世界 HOTA≈45**（ReWorld-Track，[arXiv:2609.36677]）【论文自报】；冠军方案共性 = 检测 + BoT-SORT + re-ID + 时空/拓扑硬门控，几乎全是规则式聚类 | ✅ + 修正 M2 |
| 火焰/烟雾必须专用小模型 + 时序确认 | D-FIRE 上轻量模型 mAP50 仅 0.61–0.66、mAP50-95 0.35–0.40（[2510.10108]），远低于 COCO 级；主因正是非刚体、无固定形状 | ✅ |
| 预判只承诺三级（A 运动学 / B 行为演进 / C 新奇度），不承诺"提前 N 秒" | 通用异常预判公开基准 NWPU Campus：模型 AUC 64–66% vs 人类 90.4%（3 s 前瞻，[arXiv:2305.13611]）；事故预期 LATTE R@80 提前 4.04 s（[2504.04103]）；行人意图观察窗仅 0.5 s（PIE 系）；**无可复现的">3 s 高 AUC"通用预判结果** | ✅ |
| 跳桥/轻生：行为可测、意图不可测；形态 = 风险排序 + 人审 | **[同行评议]** 斯德哥尔摩地铁 14 站 2021Q4 部署 AI CCTV：自杀性撞车 IRR 0.27、自杀死亡 IRR 0.3（BMC Public Health 2026，doi:10.1186/s12889-026-28358-1）；首尔汉江桥 AI 值守 [媒体]（Reuters 2021；Korea Times 2026 称"阻止 99% 尝试"，未独立复核）；站台风险模型 AUC 0.832 但真实基率下 PPV≈0.06%（[2605.22904]，Round 1 已录） | ✅ 强化 |
| 误报治理/人审才是真成本；"待复核/路/天"是一级指标 | Verkada 打架检测第三方实测 1/5（IPVM，Round 1 已录）；Evolv 金属探测 AI **FTC 和解** [媒体]；Axon Draft One **RCT 未显示省时**（[Springer 2024](https://link.springer.com/article/10.1007/s11292-024-09644-7)）且公开记录核查发现**事实错误**（[Forbes 2026-07](https://www.forbes.com/sites/thomasbrewster/2026/07/22/axon-says-ai-police-reports-save-time-public-records-show-they-get-facts-wrong/)）；EFF 分析（[2025-03](https://www.eff.org/deeplinks/2025/03/anchorage-police-department-ai-generated-police-reports-dont-save-time)） | ✅ 强化 |
| 边缘硬件与接入协议选型（RK3588/Jetson/Hailo；GB28181 不自研 SIP） | RK3588 是国内安防边缘最普及平台（RKNN + MPP 硬解，Frigate 0.17+ 官方支持）；Orin Nano Super $249/67 TOPS、Hailo-8 ~$149/26 TOPS（YOLOv6n ≈7 ms ⇒ ~140 fps）；GB28181 事实标准 = wvp-GB28181-pro（7.4k★，活跃）+ ZLMediaKit；RTSP/ONVIF/WebRTC 统一走 go2rtc（14.5k★） | ✅ |

---

## 2. 新增证据（按四域，标注对应 Round 1 主报告）

### 2.1 商业与产品（对应 `docs/research/01-industry-platforms.md`）

1. **LLM 化的落点 = 检索 / 告警 / 报告层，不是替换检测器**（本轮最重要的商业信号）：
   - Genetec：2025-09 GSX 发布 Security Center SaaS 的 LLM 自然语言调查（"按时间、衣着、logo
     描述查视频"）；2026-02 IPVM 分析其 Gen-AI 扩展。
   - Verkada：2024-05 AI-Powered Search（"多十亿参数图文对齐模型"自然语言查人/车）→
     2024-09 AI-Powered Alerts（**自由文本告警规则**）→ 2025-06 自建向量数据库支撑数十亿帧检索。
     注意其"语义宽严滑杆 + 预估日告警量"交互正是 `00` §5.2 D7 建议抄的哪个。
   - NVIDIA Metropolis：从 DeepStream 管线转向 **VSS Blueprint**（自然语言构建视频搜索/摘要
     agent）、Cosmos 世界模型、Multi-Camera Tracking skill、NeMo Switchyard 模型路由。
   - 国内：大华星汉（2025-11 SCEWC：统一城市运行中心 + AI 文图搜索 + LLM 交互）、
     宇视梧桐 2.0（文字/语音查"河边钓鱼的人"）与 2026 SOP 智能体全家桶、
     海康观澜（语义编码：24h 食堂场景码流省 49% [厂商宣称]）。
2. **自学习异常是真实产品形态**：Avigilon UMD（像素级运动学基线）/ UAD（对人车学典型速度与
   位置）；icetana（学习期约 1 周，宣称单操作员看 2000 路 [厂商宣称]，2026-07 被 Genetec 认证）。
   → 与路线 C 不冲突：自学习异常可当 L0 免费信号源之一。
3. **跨镜检索是成熟货架**：Avigilon Appearance Search（描述或照片跨相机检索）、BriefCam
   （2024 被 Milestone 收购，2025 整合；Video Synopsis + 属性/方向/速度/路径 + 跨摄像头搜索 +
   自训练类别）；Genetec Visual Tracking（相机自动学习视域关系）。
   **勘误**：Genetec 无名为 "Track & Trace" 的独立产品页，公开资料为 Visual Tracking——
   对外材料引用前需复核名称。
4. **垂直场景的部署与市场信号**：
   - 高速：Citilog（视频 AID，60,000+ 相机 / 70 国，2025-10 Vuache 隧道火灾提前封路案例）；
     TxDOT+UNT 路面异常检测（2026-01）；UDOT 逆行检测 2023-12 上线、**2025-12 有"报警失效
     致死"追责报道** [媒体]——部署 ≠ 可靠，是"评测与阴性抽样"必要性的活例。
   - 轨道：**NYC MTA 2026 仍在招标轨道侵入检测**（人/物/动物坠轨预警）——发达市场也无成熟
     货架，窗口真实存在。
   - 桥梁防轻生：Coronado 桥 $145M（AI 摄像机 + 8 英尺防跳栅栏，2026-10 开工、工期 2 年）。
   - 校园：ZeroEyes AI 枪支检测大量学区部署（自称首个获 DHS SAFETY Act 完全认定 [厂商宣称]）；
     反面教材 Evolv（FTC 和解 + 误报/盲区质疑）。
5. **视频语义理解 API 商业化**：Twelve Labs（Marengo 时空嵌入 + Pegasus 2 小时上下文 +
   MCP；定价转套餐制 $29/50GB 档，不再公开每分钟单价 [待复核]）；Lumana VIA-1（50,000+ 相机）。

### 2.2 学术：场景成熟度与部署证据（对应 `02` / `04` / `05`）

1. **弱监督 VAD 的数字水位（全部 [论文自报]）**：MIL 75.41 → RTFM 84.30 → MGFN 86.98 →
   VadCLIP 88.02（UCF AUC）；Holmes-VAD 89.51 / XD AP 90.67（VLM 融合 + 可解释 + 50k 指令集，
   [arXiv:2406.12235](https://arxiv.org/abs/2406.12235)）；training-free 的 LAVAD 仅 80.28/62.01。
   与补篇（LaAP、UCF-HN/MSAD-HN 场景过拟合）合并读：**分数通胀 + 无 FA/h + 换机位即崩**，
   维持"不做主路径"。
2. **暴力/打架**：RWF-2000（真实监控 2,000 段）视频级 ≈88–90%；但学术与产品的鸿沟在此最大
   （Verkada 1/5 实测）。维持 B 档"需人工确认"。
3. **自杀/轻生预警**：学术基准最弱（无公开跳桥/跳台基准；站台风险模型 AUC 0.832 / 灵敏度
   0.631 / FPR 0.098，真实基率下 PPV≈0.06%），**部署证据最强**（斯德哥尔摩 [同行评议] IRR 0.27、
   首尔汉江 [媒体]、Coronado 桥 [媒体]）。→ 产品形态维持"连续风险分 + 排序 + 人审 + VETO"。
4. **扶梯安全**：学术薄、无大型公开基准（多模块系统 [2103.07620]；日本电梯学会 2025 摔倒检测；
   KONE / 德里地铁为 [媒体]）。技术路线与"检测 + 区域规则"同构——归入第一层"只靠原语"
   （P01 + P11 + 扶梯区域状态）判断成立。
5. **火焰/烟雾**：D-FIRE（21,527 张）/ FIgLib（~25,000 张野外烟）；轻量模型 mAP50 0.61–0.66。
   维持 P15"专用小模型优先 + VLM 只做二次确认"。
6. **人群**：P2PNet ShanghaiTech A MAE 52.74；**人群压力 = 密度 × 速度方差**源自真实踩实的
   物理实证（Phys Rev E 2007）——可直接当 P09/P17 的组合判据。学术密度估计需要透视图输入，
   固定机位可用；换机位即失效（与 VAD 同病）。
7. **经典行为**：跌倒论文 acc/F1 普遍 >0.95，但补篇实测瓶颈是**距离 + 光照**（81% 漏报 >3 m）；
   遗留物（PETS2006/i-LIDS 后学术停更、工程成熟）；徘徊/尾随/翻越**无公开学术基准**，
   工业规则引擎为主——与 `00` §4.1 的可实现性评级一致。
8. **预判（anticipation）成熟度**：可靠提前量目前 **0.5–4 s**（事故/意图级）；通用异常预判
   模型 AUC 64–66% vs 人类 90.4%（NWPU Campus 3 s 前瞻）。**"提前 N 秒预判轻生"无可核验
   研究**——维持 `00` §5.3 的 B 级"风险演进状态机"而非"预测"话术。
9. **行为识别底座**：CTR-GCN NTU60 92.4（[2107.12213]）但强依赖 2D 姿态质量（俯拍远景失效，
   补篇 STG-NF 在 UCF-Crime 仅 51.6 印证）；**X3D 在三星 S10 约 8× 实时**（[2004.04730]）、
   MoViNet 移动端可用——边缘行为识别选 X3D/MoViNet 级，VideoMAE-V2 留在平台侧当特征器。

### 2.3 Video-LLM 与成本（对应 `02` / `06`）

1. **长视频 agent 的共同模式**（与 012/superpod 设计一致）：LLM 调度 + VLM 按需看 +
   query 自适应帧选择。VideoAgent 平均 8.4 帧 / 6–9 次调用；VideoTree 推理时间比逐帧
   caption 降 40%；MoReVQA 三阶段（事件解析→grounding→推理 + 外部记忆）。
2. **流式 VLM 现状**：VideoLLM-online 单 A100 ≈10 fps 单路；ReKV 免训练（滑窗注意力 + KV
   卸载 + 按查询回载，编码与 QA 可分 GPU）；StreamingBench 最高 66.01；**VSAS-Bench
   （Apple，CVPR-F 2026）：改造通用 VLM（Qwen3-VL-4B）反超专用流式模型**。
   → **修正 M1：不建专用流式架构**；跟踪 ReKV 的 KV+检索降本路线，值班级别不依赖。
3. **模型水位与价格（2026-10 调研，采购前复核）**：
   - Video-MME（无字幕）：Gemini-1.5-Pro 75.0 > Qwen2.5-VL-72B 73.3 > GPT-4o 71.9 >
     MiniCPM-V 4.5（8.7B）67.9 ≈ Qwen2.5-VL-7B 65.1。
   - **Qwen3-VL**（2025-09/10）：2B–235B，默认 2 fps、原生 256K→1M 上下文、
     **文本-时间戳对齐（秒级事件索引）**、8B ≈ 上代 72B、2 小时大海捞针 99.5% [厂商自报]；
     全系 Apache-2.0（与补篇 §1.7 的 HF API 实测一致）。
   - MiniCPM-V 4.5：约 21.3 token/帧，比 Qwen2.5-VL-7B 省 92% 推理时间/53% 显存 [厂商自报]。
   - Gemini 2.5 Flash：视频 1 fps 低清 ≈100 token/s 含音，$0.30/1M 输入 → **连续 1 路 ≈$78/月**；
     Live 视频输入 $0.002/min。OpenAI 需自行抽帧。
4. **两条路线成本结论（本轮独立测算，与 Round 1 的 ¥24.8 万/月 vs ¥74/月 互证）**：
   - 7×24 连续：API 口径 **$78–200/路/月**（Flash 档；Pro 档 ×4；GPT-4o 档 $150–600）；
     本地口径一台 Orin NX 常驻约 1 路 7–8B【推算】。
   - 事件触发复核：50 告警/日/路 ≈ **$0.5/路/月**（Flash 档）；500 告警/日仍 <$10/路/月。
   - **量级差 100–500×（API）／1:1 独占 vs 1:N 共享（边缘 GPU）。行业共识 = 触发式级联。**
5. **VLM 短板对值班场景的含义**：时序定位 TimeChat +27.5 R@1（[2312.02051]）、Qwen3-VL
   时间戳对齐是当前最好水位，但"秒级误差无公认评测"；计数必须确定性跟踪兜底；
   "画面没有但符合常识的事"（extrinsic factual）几乎必错（VideoHallucer 10–16 分）。
   → 012 的"计数遮挡保护 + 假前提门禁"方向正确，须保持。
6. **开源"监控值班员 agent"扫描**：最成熟是 DeepCamera（SharpAI，3.1k★，本地 Qwen/LLaVA +
   YOLO + LLM 安全 agent，Telegram/Discord 告警）与 glimpser（NVR + LLM 摘要）；**没有
   多摄像头值班级多智能体成熟开源框架**——差异化空间仍在，且已有项目全部自发收敛到
   "检测触发 + VLM 复核"。

### 2.4 系统研究、跨镜与工程（对应 `03` / `06`）

1. **级联省算力的公式化结论**（把 L0–L4 阶梯的经济学说清楚）：
   N 路 × f 帧率，级联过滤器成本 c1<…<ck、通过率 p1..pk，则
   **总成本 ≈ N·f·[c1 + p1·c2 + p1p2·c3 + …] + N·f·(Πpi)·ce**。
   实测加速范围：NoScope 100–10,000×、Focus 100–1,000×、BlazeIt 83×、Tahoma 98–280×、
   TASTI 24×；SUPG 提供带概率保证的稀有目标筛选（同成本质量 +30×）。
   **三条规律**：统计类用抽样 + 控制变量（有误差界）；稀有事件用级联 + 语义索引（TASTI 把
   "每查询训代理"变"一次建库多次复用"）；固定机位是前提。
2. **2025–2026 新系统工作**：STEG-OVR（自由格式视频对象检索：轨迹段 + 关系边证据图、有界
   查询成本）、DRAMA（SIGMOD 2026，检索与分析统一）；Daniel Kang 专著把领域总结为三问题
   （查询表达 / 贵模型成本 / ML 误差）。→ 观测可查询（Principle X 草案）与学界方向一致。
3. **MTMC 三年数字（选型必读）**：2023 冠军 IDF1 0.954（129 相机合成数据红利）→ 2024 冠军
   HOTA 71.9（真实 1080p，离线；在线最佳 67.2）→ **真实世界 HOTA≈45**（ReWorld-Track 2026
   [论文自报]）。组织者观察：跨镜关联几乎全是规则式聚类而非学习式；部分方案假设已知人数
   （真实部署不可行）。**工程性价比排序（AI City 2024 冠军验证）：质量选帧 > 相机对阈值
   标定 > 时空硬门控 > 更强的 ReID 模型**——与 Round 1 D5 的取舍完全一致。
4. **ReID 落地**：FastReID（~4k★，2021 后停更但支持 ONNX/TensorRT）+ OSNet（Orin NX TRT
   FP16 实测 4.2 ms/512 维）；跨域崩塌大（Market→Duke R1 92.5→30.5，补篇已录）——
   公开预训练权重直接上线必然失败，须自采微调 + embedding 健康度探针。
5. **开源工程栈现状**：Frigate 0.18.2（2026-10，37k★；go2rtc 接流 → 运动门控 → 检测 → 跟踪 →
   zones → 事件/复核 UI；检测器支持 TFLite/OpenVINO/ONNX/TensorRT/Hailo/RKNN/MemryX）——
   **工业版 L0 级联的活参考实现**；DeepStream 9.2 已 Apache-2.0 开源（JetPack 7.2.1）；
   Savant（其上 Python/YAML 框架）。ZoneMinder 老化。**Vatics 已无法定位**（改名或下线）。
6. **国标与协议**：GB28181 = wvp-GB28181-pro（7.4k★，SIP 信令/回放/PTZ/报警订阅/级联，压测
   宣称 5 万+设备 [厂商宣称]）+ ZLMediaKit（C++ 流媒体，RTSP/RTMP/HLS/WebRTC/GB28181）；
   付费版才含 GB28181-2022/ONVIF/ISUP。**摄像头侧智能事件上报的行业惯例**：海康 ISAPI
   （HTTP Listener 让相机 POST XML/JSON 报警，或拉 `/ISAPI/Event/notificationAlertStream`）、
   大华 HTTP 事件通知（同构）、国际标准 **ONVIF Profile M**（对象/车辆/人脸/人体元数据，
   经元数据流/事件服务/MQTT 下发）。
   → 我们平台的边缘接入适配层应**对齐 Profile M / ISAPI 语义**，这决定"消费客户既有边缘
   检测结果"的可行性（见 §4 建议）。
7. **边缘硬件（2026 价格/算力，路数按 Frigate 口径推算【推算】）**：
   Orin Nano Super 8GB $249/67 TOPS（TRT 20–40 ms/帧 ⇒ 运动门控 5 fps/路约 5–10 路）；
   Orin NX 16GB ~$599–699/117 TOPS；AGX Orin 64GB $1,999/275 TOPS（DeepStream 官方样例
   30×1080p）；Thor（$3,499）新一代；Hailo-8 $149/26 TOPS@2.5W（~140 fps YOLOv6n ⇒ ~20 路）；
   RK3588 整机 $60–160/6 TOPS（RKNN + MPP 多路硬解，**国内安防边缘最常用**）；
   地平线 RDK X5 ≈¥649/10 TOPS（官方模型库支持 YOLO 系与 YOLO-World）。

---

## 3. 对 Round 1 的修正（M1–M5）

**M1 · 不投入专用流式 VLM 架构（`00` §2.3"流式：先把滑窗做对"的加强版）。**
VSAS-Bench 显示"改造通用 VLM"反超专用流式模型（Qwen3-VL-4B 适配后超 Dispider 约 3%），
且专用流式路线（VideoLLM-online / Dispider / Flash-VStream）在 StreamingBench 上天花板 66.01、
单 A100 仅单路 10 fps。结论：**流式能力 = 通用 VLM + 滑窗 + 事件触发 +（后续）ReKV 式 KV
卸载**，不为"流式"单独立项训模型或改模型架构。012 的"分段索引 + 按需细看"已是正确形态。

**M2 · 跨机位对外口径再收紧（`00` §5.2 D5）。**
真实世界 MTMC HOTA≈45 与 AI City 2024 真实集 71.9 的差距 = sim2real 鸿沟。D5 中
"60–80% top-1（估计值）"只作为内部期望，**对外一律不给估计值**；跨镜交付物的默认文案
是"外观相似线索 + 时空一致性，需人工确认"（与 L2 合规措辞一致）。

**M3 · 开放问题 #8 已解决：强模型可以支持图片输入。**
Qwen3-VL 全系 Apache-2.0（含 8B/32B 等可自托管档），图文输入、默认 2 fps、时间戳对齐；
亦可走 OpenAI 兼容网关。建议：模型档案新增 **vision-strong** 档并做真实网关回归
（旧问题：`agent/zone_adjudication.py` 记录 strong 模型收 image_url 会 400——换档案后重测，
并保留 fast/strong 双档复核策略：fast 做初筛复核，vision-strong 做高优事件与深推理）。

**M4 · `02-overall-system-design.md` 三处待修（保持文档间一致）。**
① 边缘算法分工表写"YOLOv10-S / RT-DETR"——YOLOv10 属 Ultralytics 系（AGPL 传染），
   违反 `00` 附录 B 白名单，应改为 **RF-DETR（N/S/M/L，Apache-2.0）** 或沿用 YOLOX/D-FINE；
② "Qwen2-VL / LLaVA" 应更新为 **Qwen3-VL**（许可、上下文、时间戳对齐都更好；LLaVA 系
   部分权重为 CC-BY-NC，需按附录 B 复核）；
③ 其 Phase 0–3 与 `00` 的 O0–O4 是两套周期/验收口径，需对齐为单一口径（建议以 `00`
   的 O0–O4 为准，`02` 改为纯架构视角，不再自带排期）。

**M5 · "自动报告生成/全自动判定"对外承诺再收紧（`00` §8 反面清单的加强）。**
Axon Draft One：官方宣称省 70% 叙述时间，但 RCT 与独立记录核查均未支持，且发现事实错误；
Evolv：FTC 和解。我们的报告生成（P6/双语六章）保留，但**不对外承诺"无人参与的事实认定"**；
A/B/C 三档承诺（`00` §11.3）写进报价单与验收标准的纪律不变。

---

## 4. `00` §7 开放问题的建议答案

| # | 问题 | Round 2 建议 | 依据 |
|---|---|---|---|
| 2 | 是否必须 GB28181 | **项目制决定**：大站点/客户已有国标平台级联 → WVP-PRO + ZLMediaKit 网关（不自研 SIP）；小站点直接 RTSP。国标工程量限制在少数项目 | wvp 7.4k★ 活跃；付费版才含 2022 版/ONVIF |
| 5 | 实时性目标 | 维持 **SLO-1 首警 p95 ≤5 s（不含 VLM）**；SLO-2 复核 p95 ≤60 s | 海康 5 s 内推送、NVIDIA 复核 1.01 s、SLO 拆分是行业口径可比的前提 |
| 6 | 值班模型 | 仍需客户侧数字（1 人看几路、每天接受多少待复核）；建议以 **3–5 条/路/天** 为设计工作点 | 人审成本测算（`00` C.2）；icetana 称操作员实看约 50 路 [厂商宣称] |
| 7 | 承诺边界 | 维持 **A/B/C 三档 + 风险排序**，不自动派单、不做身份断言 | Axon/Evolv/Verkada 反面证据三连 |
| 8 | 模型接入 | **已可解**：新增 vision-strong 档（Qwen3-Vl 自托管或网关），实测收图链路 | M3 |
| 9 | 真实 GT 数据 | 仍需用户/客户提供（每场景 ≥30 段 + 硬负样本）；公开数据只能当烟雾测试 | 两轮调研均未找到可替代的真实误报率数据 |
| 10 | 宪法修订 | 按 `00` 附录 E 执行：Principle III 改"通用模型做语义、判别模型做测量" + 新增 Principle X（观测可查询） | O1/O2 前置；附录 B 许可核查已给出白名单 |

另增一条工程建议（对应"客户边缘已有 YOLO/DETR"的现实）：边缘接入适配层**同时支持两种
消费模式**——①我们自己的 `live/` 运行时拉流跑感知（小站点）；②消费第三方边缘已产出的
检测/跟踪元数据与关键帧（对齐 ONVIF Profile M / 海康 ISAPI 语义，大站点客户已有智能相机/
盒子时）。两种模式进同一套 Observation 流与事件层，不改下游。

---

## 5. 关键来源清单（节选，完整 URL 见各节内联）

**商业**：Genetec LLM 调查（2025-09 新闻稿）、IPVM Gen-AI 分析（2026-02）、Verkada
AI-Powered Search/Alerts（2024）、Verkada 向量库（2025-06）、Avigilon UMD/UAD 官方文档、
icetana、BriefCam（Milestone 收购）、NVIDIA Metropolis/DeepStream 9.2、Axon Draft One
（官网 + CNBC + EFF + Springer RCT + Forbes）、Evolv（FTC/KSL）、Coronado 桥、NYC MTA
招标、Citilog、TxDOT/UDOT、Google VIA 弃用文档、Azure Video Indexer、Twelve Labs、
Lumana、海康观澜/大华星汉/宇视梧桐（中文财经媒体）。

**学术（arXiv 编号）**：VAD 系 1801.04264 / 2211.15098 / 2308.11681 / 2404.01014 /
2406.12235 / 2608.21854（审计）；暴力 1911.05913 / 2506.03162；自杀预警 2605.22904 +
BMC Public Health 2026（doi:10.1186/s12889-026-28358-1）；扶梯 2103.07620；火焰
D-FIRE（github.com/gaiasd/D-FIRE）+ 2510.10108 + 2112.08598；人群 2107.12746 /
2004.03597 / PhysRevE.75.046109；跌倒 2107.14633 / 2401.11790 / 2507.03705；预判
2305.13611 / 2504.04103 / 2505.07611 / 2507.12433 / 2001.03093；底座 1801.07455 /
2107.12213 / 2004.04730 / 2103.11532 / 2303.16727 / 1811.08383。

**Video-LLM**：2403.10517（VideoAgent）/ 2405.19209（VideoTree）/ 2406.09396（LVNet）/
2404.06511（MoReVQA）；流式 2406.11816 / 2501.03218（Dispider）/ 2506.23825 /
2503.00540（ReKV）/ 2512.00891（STC）；基准 2411.03628（StreamingBench）/ 2604.07634
（VSAS-Bench）/ 2406.16338（VideoHallucer）/ 2305.10355（POPE）/ 2312.02051（TimeChat）；
模型 Qwen3-VL（github.com/QwenLM/Qwen3-VL + 报告 2511.21631）、MiniCPM-V 4.5
（2509.18154）；级联案例 2604.14846 / 2604.23934 / 2609.05782。

**系统/跨镜/工程**：1703.02529（NoScope）/ 1801.03493（Focus）/ 1805.01046（BlazeIt）/
1806.04226（Tahoma）/ 2009.04540（TASTI）/ 2004.00827（SUPG）/ 2108.06313（ABae）/
2511.03489（专著）/ 2609.23393（STEG-OVR）/ 2510.27238（DRAMA）；MTMC 1903.09254
（CityFlow）/ 2403.20225（MTMMC）/ 2304.07500（AIC23）/ 2404.09432（AIC24）/
2508.13564（AIC25）/ 2609.36677（ReWorld-Track）；工程 github：blakeblackshear/frigate、
648540858/wvp-GB28181-pro、ZLMediaKit/ZLMediaKit、AlexxIT/go2rtc、insight-platform/Savant、
JDAI-CV/fast-reid、SharpAI/DeepCamera；标准 onvif.org/profiles/profile-m/。

---

## 6. 本轮局限（如实说明）

1. 本轮四路调研由四个独立子任务完成，各自报告了检索通道受阻情况（部分搜索引擎反爬/限流），
   主要取证走官网直抓 + arXiv + GitHub；个别版本号/价格（如 Gemini Live 档位名、Twelve Labs
   套餐细节）仅单源，已标 [待复核]，采购前必须复核。
2. 厂商准确率/误报数字仍全部为 [厂商宣称]，无一有独立分母；两轮调研在"公开渠道几乎找不到
   每路每天误报次数"这一点上一致——自建 GT 与 FA/24h 指标不可替代。
3. 未覆盖（延续 `00` §9）：音频事件（喊叫/玻璃破碎）、热成像、PTZ 主动跟踪控制、
   GB28181 级联工程细节、多租户模型配额计费。
