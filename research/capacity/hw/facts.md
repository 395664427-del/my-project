# 容量评估硬件 / LLM 事实底稿（hw-scout）

- 采集日期：2026-11-10（Asia/Shanghai）
- 采集方式：仅 web_search / web_fetch（本环境内置 `web_search` provider 未注册，实际走 search-mcp 的 web_search + web_fetch 抓原始页面）
- 用途：供 Lead 填写资源申请 Excel。**每条数字带 URL 与来源类型；标 `估算` 的行必须连同假设一起引用。**
- 来源类型：`官方`=厂商/云厂商自有域名文档或公告；`第三方`=媒体、代理商、政府采购公告、博客；`估算`=本文依据公开事实推导，非任何来源直接给出。
- 置信度：高 / 中 / 低。
- 价格币种：除特别标注外均为 **CNY（人民币）**；**含税与否、是否有折扣：未知**，Excel 中请单列口径。

---

## 0. 结论速览（Excel 可直接引用的 5 个数）

| # | 事实 | 数值 | 来源 |
|---|---|---|---|
| 1 | Atlas 300I Duo 单卡 INT8 算力 | 280 TOPS（FP16 140 TFLOPS） | 见 A-2 |
| 2 | Atlas 300I Duo 显存 / 功耗 | 96 GB LPDDR4X / 150 W | 见 A-3、A-5 |
| 3 | Atlas 800I A2（8×910B 64GB）整机成交价量级 | ¥67.95 万/台（挂牌 ¥75 万） | 见 E-2 |
| 4 | DeepSeek V4.1 Flash 官方规格 | 552B MoE，输入激活 8B / 输出激活 16B，1M 上下文 | 见 D-1 |
| 5 | DeepSeek 官方 API `deepseek-flash` 并发上限 | 2500 并发/账号（50 并发远低于此） | 见 F-2 |

---

## A. Atlas 300I Duo 推理卡

| ID | 指标 | 数值 | 单位 | 来源 URL | 来源类型 | 置信度 | as_of | 备注 |
|---|---|---|---|---|---|---|---|---|
| A-1 | AI 处理器 | 2 × Ascend 310P（310 系列），每颗 8 DaVinci AI Core + 8 自研 CPU 核，1.9 GHz | — | https://support.huawei.com/enterprise/zh/doc/EDOC1100245754?section=j00e | 官方（华为用户指南；抓取被 403，经搜索引擎摘要引用） | 中高 | 2025-04-25 | 官方原文摘要："2 x 310系列处理器，整卡包含 16个DaVinci AI Core、16个自研CPU核" |
| A-2 | AI 算力 | INT8 280 / FP16 140 | TOPS / TFLOPS | http://www.itsto.com/product/detail_325.html | 第三方（代理商，转述官方 datasheet） | 中高 | 2026-10-31 | 与官方营销口径一致（"单卡最大提供 280 TOPS INT8"） |
| A-3 | 显存 | 96（2 × 48 GB LPDDR4X） | GB | http://www.itsto.com/product/detail_325.html ；https://www.smzdm.com/p/168400695/ | 第三方 | 中 | 2026-10-31 | 代理商按"单芯片 48GB"列；整卡 96GB 与零售页一致。**官方 datasheet 未直接取到，建议投标前用官方 PDF 复核** |
| A-4 | 显存带宽 | 409.6（2 × 204.8） | GB/s | http://www.itsto.com/product/detail_325.html | 第三方 | 中 | 2026-10-31 | 同上，按双芯片相加推导 |
| A-5 | 功耗 | 150 | W | http://www.itsto.com/product/detail_325.html | 第三方 | 中高 | 2026-10-31 | 能效 1.86 TOPS/W（同页），与 280/150 自洽 |
| A-6 | 形态 / 总线 | 单槽位全高全长（10.5 英寸）；PCIe 4.0 x16 金手指 | — | https://support.huawei.com/enterprise/zh/doc/EDOC1100245754?section=j00e ；https://support.huawei.com/enterprise/zh/doc/EDOC1100245754/3f864075 | 官方（摘要引用） | 中高 | 2025-04-25 | 单槽 → 一台 2U 服务器可插多卡，机箱风道/供电需按 150W×N 核 |
| A-7 | 视频解码能力 | "支持 256 路高清视频实时分析"（1080p 口径未在来源中写明） | 路 | http://www.itsto.com/product/detail_325.html | 第三方（转述官方营销页） | 中低 | 2026-10-31 | **这是"实时分析"口径，不等于纯解码路数**；H.264/H.265 分列路数、帧率未取到官方数字 → 见 A-7b |
| A-7b | H.264/H.265 1080p 解码路数（分编码） | not found | — | — | — | — | 2026-11-10 | 华为官方 datasheet 被 403 拦截，本轮未取到分编码路数。**验证方式**：下载官方 datasheet PDF（https://e.huawei.com/cn/material/server/85fa6a5485964ea7881b479874e7f779）或问华为代表要 VD 规格 |
| A-8 | 典型适配服务器 | Atlas 800 推理服务器（型号 3000/3010）、Atlas 800I A2 等昇腾整机 | — | https://support.huawei.com/enterprise/zh/doc/EDOC1100260688?section=j00n | 官方（同类卡兼容性文档，摘要引用） | 中 | 2025-01-14 | 该条来自 Atlas 300V 兼容性页，300I Duo 需按"计算产品兼容性查询"逐机型确认 |
| A-9 | CANN / MindIE 对 ONNX / YOLO 的支持边界 | not found（本轮未取得官方支持矩阵） | — | — | — | — | 2026-11-10 | **不能凭印象写"支持"**。验证方式：查 CANN 版本说明的 ATC ONNX 算子支持列表 + MindIE 模型支持列表，或用 ATC 实测转换 YOLOX-S ONNX 看报错算子 |

---

## B. Ascend 310P 上 YOLO 时延 / CPU YOLOX-S 基线

> **结论：两类数字本轮均 not found（无官方 benchmark，第三方博客未取证）。Excel 里请填"待实测"，不要填估计值当事实。** 下面给可复现测法与保守估算假设。

| ID | 指标 | 数值 | 单位 | 来源 URL | 来源类型 | 置信度 | as_of | 备注 |
|---|---|---|---|---|---|---|---|---|
| B-1 | 310P 单芯片 YOLOv5s/YOLOX-S 640 FP16 时延 | not found | ms/帧 | — | — | — | 2026-11-10 | 华为官方不对单模型出 benchmark；第三方结果与 batch/预处理/后处理强相关，不可移植 |
| B-2 | 310P 单芯片 YOLOX-S 640 INT8 吞吐 | not found | FPS | — | — | — | 2026-11-10 | 同上 |
| B-3 | x86 / 鲲鹏 CPU 上 YOLOX-S ONNX 每帧时延 | not found | ms/帧 | — | — | — | 2026-11-10 | 强依赖核数/主频/线程绑定/onnxruntime 版本，必须本机实测 |
| B-4 | 建议实测方法（加速卡） | 用 ATC 将 YOLOX-S 640 ONNX 转 om（`--soc_version=Ascend310P3`，FP16 与 INT8 各一份，INT8 需校准集），用 `msprof`/`ais_bench` 跑 batch=1/4/8，记录 **端到端**（含前处理 resize/归一化与 NMS）与**纯推理**两套数字，各 ≥200 次取 P50/P99 | — | — | 方法 | — | — | 必须固定：输入尺寸 640×640、NMS 阈值、是否含 JPEG 解码 |
| B-5 | 建议实测方法（CPU） | onnxruntime CPU EP，`intra_op_num_threads` 分别取 1/物理核数，batch=1，640×640 FP32 与 INT8 动态量化各一份，同样记录 P50/P99 与端到端 | — | — | 方法 | — | — | 与 B-4 用同一段视频、同一后处理代码，才可横向比 |
| B-6 | 保守估算假设（仅供 Excel 先占位，必须标 `估算`） | 310P 单芯片 YOLOX-S 640 FP16：**假设** 8–15 ms/帧纯推理（依据：310P 约 70 TFLOPS FP16 量级、YOLOX-S 约 8.9 GFLOPs@640，按 15–25% MFU 反推）；CPU（16 核 x86）**假设** 60–120 ms/帧 | ms/帧 | — | 估算 | 低 | 2026-11-10 | **这是我方假设，不是来源数字**。50 路 2fps 场景下单卡余量足够，但必须用 B-4 实测替换 |

---

## C. 华为云 ModelArts Studio（MaaS）DeepSeek

| ID | 指标 | 数值 | 单位 | 来源 URL | 来源类型 | 置信度 | as_of | 备注 |
|---|---|---|---|---|---|---|---|---|
| C-1 | 在售 DeepSeek 型号（已取证） | DeepSeek-V4-Flash（MaaS 免部署、一键调用 API，Tokens 服务） | — | https://m.ithome.com/html/943186.htm | 第三方（IT之家，引华为云官方口径） | 中高 | 2026-04-24 | 原文："华为云 MaaS 模型即服务平台已为开发者提供免部署、一键调用 DeepSeek-V4-Flash API 的 Tokens 服务" |
| C-2 | 上下文长度（MaaS 上的 V4-Flash） | 1,000,000（原生百万 Token） | tokens | https://m.ithome.com/html/943186.htm | 第三方（引官方） | 中高 | 2026-04-24 | 华为云"首发适配模型分层注意力压缩机制…支持原生 100 万 Token 长上下文" |
| C-3 | 在售型号是否含 V4.1-Flash / V4-Pro / R1 | not found（本轮未取到 MaaS 在售清单页） | — | — | — | — | 2026-11-10 | **不要在 Excel 写"肯定有/没有"**。验证方式：登录华为云控制台 → ModelArts Studio → 模型广场，按 region 截屏 |
| C-4 | 单价（输入/输出/缓存命中，元/百万 tokens） | not found | 元/百万 tokens | — | — | — | 2026-11-10 | 华为云 MaaS 计费页为动态渲染，web_fetch 抓不到表格。验证方式：控制台"费用中心 → 价格详情 → MaaS"，或找客户经理要报价单 |
| C-5 | RPM / TPM / 并发配额 | not found | — | — | — | — | 2026-11-10 | 同上。**50 并发是否够用必须由商务确认**，不能假设与 DeepSeek 官方 2500 一致 |
| C-6 | 区域与 SLA | not found（仅知 MaaS 在中国站提供） | — | — | — | — | 2026-11-10 | 验证方式：控制台 region 列表 + SLA 条款页 |
| C-7 | 提额方式 | not found | — | — | — | — | 2026-11-10 | 华为云惯例是提工单/找客户经理，但本轮无来源 → 不写死 |
| C-8 | V4-Flash 一键部署的最小资源（官方参考配置） | 2 台 × 8×Snt9b23 节点，1P1D（推理单元1 Prefill 8 卡 + 推理单元2 Decode 8 卡）= 合计 16 卡 | 卡 | https://support.huaweicloud.com/bestpractice-modelarts/modelarts_ds4_001.html | 官方（华为云 ModelArts 最佳实践，更新 2026-10-30） | 高 | 2026-10-30 | **这是自建/专属资源池的部署下限，不是 MaaS 调用**。对容量评估很关键：284B 级模型官方参考要 16 卡 |
| C-9 | V4-Flash 参数量（该文档口径） | 284B（另 IT之家引 V4 预览版为 2840 亿总参 / 130 亿激活） | 参数 | https://support.huaweicloud.com/bestpractice-modelarts/modelarts_ds4_001.html | 官方 / 第三方 | 高 / 中 | 2026-10-30 | 注意：**V4-Flash(284B) ≠ V4.1-Flash(552B)**，两代不同，Excel 别混用 |
| C-10 | 计费模式 | 公共资源池按服务时长计费；专属资源池购买时付费、部署不再收费 | — | https://support.huaweicloud.com/bestpractice-modelarts/modelarts_ds4_001.html | 官方 | 高 | 2026-10-30 | 有用：专属资源池 = 一次性/包周期，适合写进资源申请 |
| C-11 | 推理超时 | 首 Token 等待默认 600 s；端到端固定 3600 s | s | https://support.huaweicloud.com/bestpractice-modelarts/modelarts_ds4_001.html | 官方 | 高 | 2026-10-30 | 对长视频分析任务有直接影响 |

---

## D. DeepSeek V4.1 Flash 是否存在（**存在，且已开源**）

| ID | 指标 | 数值 | 单位 | 来源 URL | 来源类型 | 置信度 | as_of | 备注 |
|---|---|---|---|---|---|---|---|---|
| D-1 | 存在性 | **存在**。2026-09-10 正式发布，模型名 `deepseek-flash`，当前版本 `DeepSeek-V4.1-Flash-1017` | — | https://www.deepseek.com/news/deepseek-v4-1-flash/ ；https://api-docs.deepseek.com/zh-cn/quick_start/pricing | 官方 | 高 | 2026-10-17（版本）/2026-09-10（发布） | 旧名 `deepseek-v4-flash`、`deepseek-v4-flash-vision-exp` 已下线并路由到 V4.1 Flash |
| D-2 | 总参数 | 552B（MoE） | 参数 | https://www.deepseek.com/news/deepseek-v4-1-flash/ | 官方 | 高 | 2026-09-10 | 全新 Causal-Encoder-Decoder 结构，输入输出不对称 |
| D-3 | 激活参数 | 输入 8B / 输出 16B | 参数 | https://www.deepseek.com/news/deepseek-v4-1-flash/ | 官方 | 高 | 2026-09-10 | **对显存估算很关键：权重按 552B 算，不是 8B** |
| D-4 | 上下文 / 最大输出 | 1,000,000 / 384,000 | tokens | https://api-docs.deepseek.com/zh-cn/quick_start/pricing | 官方 | 高 | 2026-10-17 | |
| D-5 | 多模态 | 原生多模态视觉理解（图像理解：支持） | — | https://www.deepseek.com/news/deepseek-v4-1-flash/ ；pricing 页 | 官方 | 高 | 2026-10-17 | 与项目"视觉大模型"用法一致 |
| D-6 | 功能 | JSON Output / Tool Calls / Responses API / Anthropic API / 前缀续写 / FIM（仅非思考）；思考模式默认开 | — | https://api-docs.deepseek.com/zh-cn/quick_start/pricing | 官方 | 高 | 2026-10-17 | |
| D-7 | KV Cache 相对上代 | HBM 需求降至 1/4，SSD 需求降至 1/8（相对上一代）；相对初代 KV Cache 累计缩小 437× | — | https://www.deepseek.com/news/deepseek-v4-1-flash/ | 官方 | 高 | 2026-09-10 | 有利长上下文视频任务 |
| D-8 | 自建部署门槛（官方口径） | 官方称"大规模部署需具备相应资源（**2k 卡 GPU、有存储集群**）" | 卡 | https://www.deepseek.com/news/deepseek-v4-1-flash/ | 官方 | 高 | 2026-09-10 | 官方自己给的量级是 2000 卡级 → 单机/单节点自建不现实 |
| D-9 | 开源 | 权重与技术报告已发布（HuggingFace） | — | https://huggingface.co/deepseek-ai/DeepSeek-V4.1-Flash | 官方（链接在官方公告内） | 高 | 2026-09-10 | 可自建，但见 D-8 |

**关于"V4.1 Flash 是 100B 级 MoE"这一前提：不成立。** 实际 552B 总参 / 8B–16B 激活。E 段的 1 节点可行性判断据此改写。

---

## E. 本地部署路线（Atlas 800I A2 + 910B）

| ID | 指标 | 数值 | 单位 | 来源 URL | 来源类型 | 置信度 | as_of | 备注 |
|---|---|---|---|---|---|---|---|---|
| E-1 | Atlas 800I A2 核心配置 | 4 × 鲲鹏920 48 核 2.6 GHz；8 × 昇腾 910 系列（8 × 64 GB = 512 GB HBM）；8 模组内部高速互联 | — | https://www.ema-tech.com/ProductDetail/10957665.html ；https://e.huawei.com/cn/products/computing/ascend/atlas-800i-a2 | 第三方（授权代理商参数页）+ 官方产品页（标题级） | 中高 | 2026-04 | 官方产品页正文为 JS 渲染，只取到"8 模组"表述；具体参数以代理商页为准 |
| E-2 | 整机价格量级 | 挂牌 ¥750,000/台，成交 ¥679,500/台（配置 4×48Core / 512G 内存 / 8×Ascend 910B） | CNY/台 | http://www.ccgp-hubei.gov.cn/xydd/202512/xydd_sjcg555476.html | 第三方（湖北省政府采购公告） | 中高 | 2025-12-15 | **含税与否未知、是否含 3 年维保未知**；这是政府采购口径，商业项目可能不同 |
| E-3 | 单卡 910B 规格（第三方口径，互相不一致） | 64 GB HBM2e；FP16 256 / 320 / 376 TFLOPS 三种说法；带宽 1.6 TB/s；功耗 310 W；单价约 ¥12 万 | — | https://xueqiu.com/3419171430/324929545 ；https://blog.csdn.net/DK_Allen/article/details/162224912 ；https://blog.csdn.net/2601_96690100/article/details/163824398 | 第三方（雪球/CSDN） | 低 | 2025-2026 | **910B 有 B1/B2/B3/B4 多个 SKU，算力不同**。Excel 里只写"64GB HBM2e"，算力留空或标低置信 |
| E-4 | DeepSeek-V4-Flash（284B）在昇腾上的官方参考部署 | 16 卡（2 节点 × 8 卡，1P1D） | 卡 | https://support.huaweicloud.com/bestpractice-modelarts/modelarts_ds4_001.html | 官方 | 高 | 2026-10-30 | 284B 级就要 16 卡，552B 只会更多 |
| E-5 | DeepSeek-V3/R1/V3.2 671B W8A8 所需卡数 | not found（无官方 per-model 卡数表） | 卡 | — | — | — | 2026-11-10 | **估算**：W8A8 ≈ 1 byte/param → 671 GB 权重；8×64 GB=512 GB < 671 GB ⇒ **单节点放不下，至少 2 节点（16 卡）**，考虑 KV/激活/框架开销建议 2 节点起。此为算术推导，非来源数字 |
| E-6 | 671B 单节点 prefill / decode 吞吐 | not found | tokens/s | — | — | — | 2026-11-10 | 本轮未取到可信实测。第三方博客有"910B 达 H100 82% 吞吐"之类说法，**来源不可靠，不引用** |
| E-7 | vLLM-Ascend / MindIE 成熟度 | 官方文档确认 ModelArts 用 **Ascend-vLLM** 作为 V4-Flash 推理框架，并有 MTP=2、Chunked Prefill、图模式、分离部署（1P1D）等生产特性 | — | https://support.huaweicloud.com/bestpractice-modelarts/modelarts_ds4_001.html | 官方 | 高 | 2026-10-30 | 说明"能跑生产"，但**具体模型支持矩阵/已知限制未取证** |
| E-8 | V4.1 Flash（552B）单节点可行性判断 | **不可行** | — | — | 估算 | 中高 | 2026-11-10 | **假设**：W8A8 权重量化 ≈ 1 byte/param ⇒ 552 GB；Atlas 800I A2 单节点 8×64 GB = 512 GB，扣掉框架/激活后可用 < 500 GB ⇒ 552 GB 权重放不下。**结论：至少 2 节点（16 卡）**，且需张量/专家并行调优；若用 FP16/BF16 则 ~1.1 TB，需 3–4 节点。**这不是官方数字，是容量下限推导** |
| E-9 | 1 节点（8×910B）可承载的模型尺寸上限（估算） | 约 400–450 B 参数（W8A8） | 参数 | — | 估算 | 中 | 2026-11-10 | 假设 512 GB 中留 15–20% 给 KV/激活/框架 |

---

## F. DeepSeek 官方 API 对照（基准价 / 基准配额）

| ID | 指标 | 数值 | 单位 | 来源 URL | 来源类型 | 置信度 | as_of | 备注 |
|---|---|---|---|---|---|---|---|---|
| F-1 | `deepseek-flash` 单价（缓存命中，空闲/高峰） | 0.02 / 0.04 | 元/百万 tokens | https://api-docs.deepseek.com/zh-cn/quick_start/pricing | 官方 | 高 | 2026-10-17 | 峰谷价：闲时=高峰的 50% |
| F-2 | `deepseek-flash` 单价（缓存未命中，空闲/高峰） | 1 / 2 | 元/百万 tokens | 同上 | 官方 | 高 | 2026-10-17 | |
| F-3 | `deepseek-flash` 单价（输出，空闲/高峰） | 4 / 8 | 元/百万 tokens | 同上 | 官方 | 高 | 2026-10-17 | |
| F-4 | `deepseek-v4-pro` 单价（命中/未命中/输出，空闲） | 0.15 / 4.5 / 13.5 | 元/百万 tokens | 同上 | 官方 | 高 | 2026-10-17 | 高峰为 2 倍：0.30 / 9.0 / 27.0 |
| F-5 | 并发限制 | `deepseek-flash` 2500，`deepseek-v4-pro` 500（账号粒度，与 API Key 无关，超限 429） | 并发 | https://api-docs.deepseek.com/zh-cn/quick_start/rate_limit | 官方 | 高 | 2026-10-17 | **50 并发 ⇒ 余量 50×**，无需提额 |
| F-6 | 峰谷时段定义 | 高峰=北京时间周一至周五（不含法定节假日）9:00–12:00、14:00–18:00；其余（含周末/节假日全天）为闲时 | — | https://api-docs.deepseek.com/zh-cn/quick_start/pricing | 官方 | 高 | 2026-10-17 | 视频分析任务可排到闲时省 50% |
| F-7 | 提额方式 | 提交"账号扩容申请工单"（飞书表单），**扩容不增加额外费用** | — | https://api-docs.deepseek.com/zh-cn/quick_start/rate_limit | 官方 | 高 | 2026-10-17 | 提额后按 user_id 再做单用户 2500/500 限制 |
| F-8 | 超时/保活 | 10 分钟内未开始推理则服务器关闭连接；期间持续返回空行或 SSE keep-alive | — | https://api-docs.deepseek.com/zh-cn/quick_start/rate_limit | 官方 | 高 | 2026-10-17 | |
| F-9 | Search / Fetch 附加 API | ¥5 / 每 1000 次成功请求 | 元 | https://api-docs.deepseek.com/zh-cn/quick_start/pricing | 官方 | 高 | 2026-10-17 | 若平台联网检索走 DeepSeek 内置搜索需计入 |
| F-10 | 第三方云同模型价格 | not found（本轮未取阿里云百炼/火山方舟的 V4 系价格） | — | — | — | — | 2026-11-10 | 可选补充项，未做 |

---

## G. 对 50 并发容量评估的直接影响（把事实接到 Excel）

1. **LLM 侧不是瓶颈**：DeepSeek 官方 API `deepseek-flash` 账号级并发 2500，50 并发占比 2%。见 F-5。
2. **成本按 token 走**：高峰/闲时差 2 倍（F-6）。若 50 并发按每人每天 N 次分析、每次 ~1.2 万 token（项目实测单段视频 5 次调用 9,758 in + 1,246 out，见 AGENTS.md），Excel 里应拆"输入命中/输入未命中/输出"三列，不要用单一均价。
3. **视觉卡侧是真实瓶颈**：300I Duo 的 280 TOPS INT8/96GB 是营销口径，**YOLOX-S 640 实际单帧时延没有官方数字（B-1）**，必须自测后再算单卡能扛几路 2fps。
4. **自建大模型不划算**：V4.1 Flash 552B ⇒ 单节点 8×910B（512GB）放不下（E-8），官方自己说大规模部署要 2k 卡级（D-8）。**建议路由：检测/OCR 走本地 300I Duo，语言/视觉理解走 MaaS 或 DeepSeek 官方 API。**
5. **若坚持本地推理**：按 E-4 的官方参考（284B 级 = 16 卡 1P1D）推算，552B 至少 2 节点起，且吞吐无公开数字 → 需 POC 实测，不能写进容量承诺。

---

## H. 未解决问题清单（交给 Lead 决策 / 需现场核实）

| # | 未决点 | 影响 | 建议动作 |
|---|---|---|---|
| H-1 | 300I Duo 官方 datasheet 被 403 拦截，分编码解码路数、96GB/带宽未取到官方原文 | 视频接入路数上限无法引用官方 | 让华为代表发官方 PDF，或用 e.huawei.com 材料页下载 |
| H-2 | 310P 上 YOLOX-S 640 实测时延 not found | 单卡路数无法算 | 按 B-4 在 OpenLab 现场跑 ais_bench，2 小时内可出数 |
| H-3 | 华为云 MaaS 的 DeepSeek 单价 / RPM / TPM / 提额全部 not found | 云上 LLM 成本与配额无法进 Excel | 控制台截屏 + 客户经理报价单 |
| H-4 | 910B 单卡算力口径三套（256/320/376 TFLOPS） | 整机算力写得不准 | 以合同/SKU 型号（910B2/B3/B4）为准 |
| H-5 | 671B 级模型在 910B 上的实测 prefill/decode 吞吐 not found | 本地部署性能无法承诺 | 要求华为提供同规模 POC 报告，或自己做小规模外推 |
