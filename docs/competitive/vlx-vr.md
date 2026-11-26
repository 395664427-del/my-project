# 友商研究：OmAI 联汇 VLX-VR 与 om-agent 视频深析方案

> 研究日期：2026-11-11 ｜ 范围：公开网页、官方博客/论文、开发者平台文档与静态资源 ｜ 方式：只读抓取，未登录、未调用付费 API ｜ 标注：`【原文可证】`= 公开材料或用户提供的轨迹原文直接支持；`【推断】`= 我的架构推断；`【轨迹】`= 用户提供的友商 Agent 轨迹原文（无公开 URL）。文内 `[来源]` 均为文末可点击的链接定义。

## 0. 一页结论

- **VLX-VR 是真实存在的“视频深度推理模型”，但把它简单归为“端侧流式模型”是错的。** 官方文档明确写的是“端云协同深度推理”，实时流场景应改用 VLX-Flow。[模型页][VLX-Flow 博客]
- **78.79 是 MINERVA 五选一 MCQ 准确率，不是产品准确率；96.20% 是“答对样本中的轨迹一致性”，不是全样本可靠率。** 两者不能混用。[模型页][论文]
- **模型层与 harness 层必须分开看。** VLX-VR 模型本身被训练成在 Think–Memory–Observation 循环里调用 `read_memory`/`write_memory`；资源 15327、coarse file、qa_001/qa_002、wiki 校验、mismatch 重取，是产品层对这套记忆语义的工程化。[论文][GitHub]【轨迹】
- **真正的护城河在 harness 层，不在榜单。** 证据对象、版本、纠正传播、校验门禁是工程可追赶但产品粘性最高的部分；模型分数是自报且无第三方复现。[论文][模型页]
- **我方策略应是“模型做语义，测量做裁决”。** 不跟他们在参数/榜单上硬拼；用确定性检测/跟踪/几何补他们的计数、状态变化、因果、空间弱项。[论文]

## A. 公开事实层

### A1 发布与公司

- 2026-09-01，杭州联汇科技股份有限公司（OmAI 联汇）发布视频深度推理模型 VLX-VR，宣称在 MINERVA 上以 78.8% 视频问答准确率登顶，超过 Gemini 3.5、GPT-4.1 等。[科技日报][虎嗅]
- 官方技术博客发布于 2026-09-07，论文 `arXiv:2609.09985` 于 2026-09-09 提交，GitHub 仓库 2026-09-21 建立；作者含 Om AI Research 的 Sheng Li、Peng Liu、Qianqian Zhang、Tiancheng Zhao。[官方博客][论文][GitHub]
- 技术血脉：VLM-R1（2025-02 开源，把 DeepSeek-R1 的 RL 推理框架引入视觉）→ VLX-Seek/Flow/Go → VLX-VR；官方材料称团队方向从“单帧视觉理解”延伸至“长时序视频推理”，论文进一步定义为 agentic-aware video reasoning。[科技日报][论文][GitHub]

### A2 模型形态：VLX-VR 不是“端侧流式”，是“端云协同深度推理”

| 问题 | 公开事实 | 来源 |
| --- | --- | --- |
| 家族构成 | VLX-Seek（图像细粒度，1.5-3B）、VLX-Flow（流式视频，1.5-10B）、VLX-Go（导航，0.6B）、VLX-VR（视频推理） | [TOM][模型列表][Om AI Lab] |
| 模型形态 | 一个被训练成在 Think–Memory–Observation 循环中调用 `read_memory`/`write_memory` 的视频推理 VLM；不是外挂 agent，也不是纯 prompt wrapper | [论文][GitHub] |
| VLX-VR 参数 | **未公开**；平台只给模型 ID `vlx-vr`，没有参数量、上下文窗口、最大视频时长/分辨率 | [模型页][模型列表] |
| 部署形态 | 官方文档：“端云协同深度推理模型”，适合允许等待、追求完整语义理解的视频文件分析；需要持续采样、快速反馈或实时告警时优先用 VLX-Flow | [模型页] |
| “端侧流式”标签 | 媒体讲的是 VLX **家族**“端侧原生/端侧流式”；VLX-VR 自身不是流式端侧模型，官方文档也否认可当实时检测/追踪/告警替代品 | [TOM][上证报][模型页] |
| 开源性 | GitHub 有论文、README、案例视频、notebook；Open-Source Status 未列“权重”，仓库未见权重文件 | [GitHub] |

**口径纠偏**：用户提供的“属于端侧流式多模态 VLX 家族”只对“家族”成立；对 VLX-VR 单体不成立。VLX-Flow 才是流式/端侧那条线，VLX-VR 是异步深推理那条线。[VLX-Flow 博客][模型页]

### A3 输入、输出与 API

| 项 | 事实 | 来源 |
| --- | --- | --- |
| 输入 | 一个 `video_url.url` + 文本问题；OpenAI 风格 `messages`；**不提供文件上传**，不接受 `file_id`、本地路径、平台文件柜；一次请求最多一个视频 | [模型页][API 页] |
| 输出 | SSE 流：`choices[0].delta.reasoning_content`（推理增量）+ `choices[0].delta.content`（答案增量）；`[DONE]` 结束；停止接口用首帧返回的 `id` | [API 页] |
| 参数 | `temperature` 0–2，默认 0.7；`thinking` 布尔；`reasoning_effort` 为 low/medium/high/max，默认 medium；`top_p` 仅兼容保留 | [模型页] |
| 接入 | 平台创建访问令牌，`Authorization: Bearer {OM_API_KEY}`；endpoint 在控制台“鉴权信息”查看；示例路径 `{API_ENDPOINT}/os/v2/chat/completions` | [首次调用] |
| VLX-VR 路径 | 前端 bundle 把 `vlx-vr` 映射到 `/v2/vlx/vr/stream`（文档未直接写全路径，标“前端可证、文档未确认”） | [前端 bundle] |
| 限流/计费 | 429 `rate_limit_exceeded`；按“输入+输出 Token × 模型系数”扣额度 | [限流][计费] |

### A4 MINERVA 的题量、评测口径与 78.79 的真实含义

| 项 | 事实 | 来源 |
| --- | --- | --- |
| 数据集 | 由 Google DeepMind 与哥伦比亚大学联合推出（作者 affiliations 可证）；223 段视频、约 1.5K 道 QAD、5 个选项、每题至少组合 2 项技能、均值约 12 分钟；论文写最短 <2 分钟、最长 100 分钟，官方 README 写“可超过 1.5 小时”（口径有差异） | [MINERVA 论文][论文 HTML][MINERVA 数据] |
| 题量口径 | OmAI 博客写“1000+ 题、200+ 视频”；与官方 README 的 ~1.5K/223 段是取整/版本差异，不是矛盾 | [官方博客][MINERVA 数据] |
| 人类/前沿 | 人类 92.5（92.54）；论文中 Gemini 2.5 Pro Thinking 66.2；媒体称“此前最好 70.7”，官方对照表中对应 Seed2.1 Pro 70.7 | [MINERVA 论文][官方博客][科技日报] |
| 78.79 含义 | 五选一 MCQ 准确率；随机基线 20%；**不是**开放场景产品准确率；媒体写 78.8，官方文档/论文精确到 78.79 | [模型页][论文][科技日报] |
| 96.20 含义 | **仅在答对样本上**，模型 reasoning 与 MINERVA 参考轨迹及其证据描述的一致率；不是全样本可靠率 | [论文][模型页] |
| 75.80 含义 | 全样本中同时满足“答对 + 证据 grounded”的比例（78.79 × 96.20 ≈ 75.80） | [论文][GitHub] |

### A5 信源独立性与未验证项

- 已核到 4 家媒体（科技日报、虎嗅、上海证券报、TOM）+ 官方博客 + arXiv 论文 + GitHub；满足“≥3 个独立信源”的字面要求。但科技日报/虎嗅/TOM 对 VLX-VR 发布口径高度同源（同一发布会），上证报是 6 月 VLX 家族发布，**均不构成独立评测**。[科技日报][虎嗅][上证报][TOM]
- 78.79 / 96.20 / 75.80 均为厂商自测或自报；截至 2026-11-11，**未查到第三方复现、公开 leaderboard 或独立评测**。
- **未查到**：VLX-VR 参数量、上下文窗口、训练数据规模、权重；只查到 VLX-Seek 1.5-3B、VLX-Flow 1.5-10B 的参数量。[模型列表]
- 官方文档自己声明：“96.20% 是答对样本中的轨迹一致性，不代表所有视频任务的可靠率”；并警告不要写成“纯端侧实时模型”“全球第一”“可直接替代安防/工业检测系统”。[模型页]

## B. 平台层：platform.om-agent.cn 能查到什么

### B1 站点结构与发现路径

- `https://platform.om-agent.cn/developer-web/` 是 Vue SPA；直接 GET 只返回 913 字节壳（标题“OmAI | 开发者平台”），`/docs`、`/robots.txt`、`/api`、`/openapi.json` 均 404。[开发者平台]
- 文档路由实际是 iframe：中文 `s.apifox.cn/46c7...`，英文 `s.apifox.cn/d7fe...`；从静态 chunk 可见，不是平台自有页面。[文档 iframe]
- 文档公开可读，覆盖产品简介、首次调用、限流、选择模型、计费、鉴权、SDK、VLX-VR 模型页/API 页。[产品简介][模型页][API 页]
- 产品简介明确：“本文档当前仅介绍‘模型’相关能力，不包含应用构建、工作流、设备、知识库等应用类功能。”**这解释了为什么轨迹里的资源库/证据库/wiki 在公开文档里查不到。** [产品简介]

### B2 模型广场与文档

- 模型广场：VLX-Seek-1.5-3B、VLX-Flow-1.5-10B、VLX-VR；模型列表按当前租户权限展示，看不到即无权限。[模型列表][产品简介]
- 体验页：预设视频/上传视频 + 自然语言问题；VLX-VR 体验页还支持 RTSP，但 **API 只接受 `video_url`**，体验 UI 比 API 宽。[产品简介][模型页]
- 鉴权/额度/用量/性能监控在平台内；`https://api.om-agent.cn/os/` 直接访问返回 `401 {"message":"缺失token,鉴权失败"}`，说明 API 服务存在但必须带令牌。
- 没有公开的“Agent 轨迹/资源库/证据库”文档；开发者平台是模型 API，不是应用工作流平台。[产品简介]

### B3 API、鉴权、限流

- endpoint 由控制台“鉴权信息”给出；文档示例路径 `{API_ENDPOINT}/os/v2/chat/completions`。[首次调用]
- VLX-VR 走 `/v2/vlx/vr/stream`（前端 bundle 映射；文档未写全路径）。[前端 bundle]
- 鉴权 `Authorization: Bearer {OM_API_KEY}`；429 表示限流；停止接口用首帧 `id`。[首次调用][限流][API 页]
- **没有公开的按时间段取帧 API**；公开 API 只有“整段视频 + 问题”。[模型页][API 页]

### B4 计费

- 公式：`消耗额度 = (输入 Token + 输出 Token) × 模型系数 / 10000`；VLX-VR 系数 1.6，VLX-Flow 1，VLX-Seek 2。[计费]
- 额度 ≠ Token；新账号有免费额度；失败请求是否计费取决于是否实际进入模型处理。[计费]
- 文档**未给**“每 1K token 多少元”；只给额度系数。前端文案称“160 credits = ¥1”，未在计费文档确认，标**未验证**。[前端 bundle]
- 限流维度：请求频率、并发任务、模型服务状态；视频任务更易触发。[限流]

### B5 明确未查到

- VLX-VR 参数量、上下文窗口、最大视频时长/分辨率。
- 公开 leaderboard、第三方复现、独立评测。
- Agent 轨迹相关文档：resource、coarse file、fine evidence、wiki store。
- 开放权重；GitHub 仓库只有 paper/README/notebook/demos。
- 按时间段取帧 API；公开 API 只有整段 `video_url`。
- 每 token 的人民币单价；只有额度系数。

## C. 架构推断：模型层 vs 产品/harness 层

```text
开发者/业务
  └─ 产品/harness 层：资源库、粗析分段、帧查询、证据库、校验、纠正、报告渲染
       └─ 模型层 VLX-VR：Think → read_memory / write_memory → Observation → … → answer
            └─ 多模态记忆：视频、音频、证据、时间戳、中间状态
```

【推断】这个分层是从公开 API、论文和轨迹反推的；公开材料没有画出产品层。论文只给“Memory 直接提供 read_memory/write_memory”的抽象契约，没给资源 15327、coarse file、qa_001 这套具体 schema。[论文][GitHub]【轨迹】

### C1 模型层（VLX-VR 本身）

| 能力/事实 | 证据 | 标注 |
| --- | --- | --- |
| 在 Think–Memory–Observation 循环中训练；模型自己决定要什么证据、调用 `read_memory` 或 `write_memory`、何时终止 | [论文][GitHub] | 【原文可证】 |
| 用多模态数据 + agent 轨迹做强化学习；奖励含 task/evidence/memory/consistency/cost 五项 | [论文] | 【原文可证】 |
| 长视频时序推理：MINERVA 三档 76.70/78.73/80.92；强项阅读 90.76、情境 90.32、时间 85.95、数值 85.71 | [论文][官方博客] | 【原文可证】 |
| 弱项：计数 66.67、状态变化 69.23、因果 72.73、空间 73.47（均低于总体 78.79） | [论文] | 【原文可证】 |
| 公开 API 只有“一个 video_url + 问题”，没有开发者可调用的 memory/frame 工具 | [模型页][API 页] | 【原文可证】 |
| memory 语义被封装在模型服务内部，调用方看不到 read/write 过程 | [模型页][API 页] | 【推断】 |
| 官方定位：不是实时流检测、传统检测/追踪/告警系统的替代品 | [模型页] | 【原文可证】 |

### C2 产品/harness 层（对用户轨迹逐条）

| 轨迹能力 | 公开材料对应 | 标注 |
| --- | --- | --- |
| 资源 15327、先同步资源元数据 | 论文案例同样用 `resource-169422`、`resource-169908` 等编号；资源库/元数据不在开发者文档 | 【原文可证·轨迹/论文】；资源库归属【推断】 |
| coarse file：整片粗析，含 0–5000ms、5–12.73s 分段 | 论文称“full-video overview supports coarse temporal localization”；具体文件 schema 未公开 | 【原文可证·轨迹/论文】；schema【推断】 |
| 按时间段查询视觉帧 | 论文的 `read_memory` 可取视频/音频/证据；公开 API 无按时间段取帧接口 | 【原文可证·轨迹/论文】；接口【推断】 |
| fine evidence：qa_001 / qa_002，绑定 resource_id | 论文的 `write_memory` 存 Observation/证据/状态；qa 编号与绑定 schema 未公开 | 【原文可证·轨迹/论文】；schema【推断】 |
| 写完 validate wiki store | 论文有“证据 grounded / 轨迹一致性”校验；公开材料没有出现“wiki store”一词 | 【原文可证·轨迹】；wiki【推断】 |
| 用户纠正“不是大货车导致”→ 旧证据 mismatch → 重取帧 → 新 qa_002 | 论文说证据不足/冲突时回到 Think 再走 Memory；没有证据版本化/失效传播 schema | 【原文可证·轨迹/论文】；版本化【推断】 |
| 报告里有红/黄/绿后期标注箭头 | 公开材料未提；更像产品报告渲染层 | 【原文可证·轨迹】；渲染【推断】 |
| 资源库/证据库/工作流整体 | 产品简介明确开发者文档“不包含应用构建、工作流、设备、知识库” | 【原文可证·产品简介】；归属【推断】 |

### C3 耦合关系与边界

- **模型与 harness 是共设计关系，不是“模型 + 外挂 prompt”。** 论文反复强调：VLX-VR 是在 Think–Memory–Observation 框架里训练的，Memory 直接提供 read/write；外部 loop 未训练过的通用 VLM 会重复取证、忘记状态、过早终止。[论文][GitHub] 【原文可证】
- **但公开 API 把 memory 藏起来了。** 开发者只传视频 URL + 问题，看不到 read/write；这说明“Agent 感”是模型服务内部的，不是 API 暴露给集成方的。[模型页][API 页] 【推断】
- **轨迹里的 coarse/fine/qa/wiki 是产品化后的“证据工作台”。** 它把论文的抽象 Memory 落成可审计的文件、证据记录、校验和版本；论文没有给这套 schema。[论文]【轨迹】 【推断】
- **不能把 78.79 当成这套工作台的能力。** 78.79 是模型层在 MINERVA 上的 MCQ；证据版本/纠正传播是 harness 层，二者评测口径不同。[论文][模型页] 【推断】
- **反过来，也不能因为 API 简单就低估产品。** 真正的复杂度在资源同步、粗析分段、帧查询、证据绑定、校验、失效传播、报告渲染；这些是工程壁垒。【轨迹】 【推断】

## D. 护城河判断：该抄什么、不该抄什么

1. **模型层有真领先，但不是不可逾越。** 真正难复刻的是 agent 轨迹 + RL 训练出的“取证/记忆/终止”策略，以及长视频时序推理；但 78.79 为自报、无第三方复现，计数/状态变化/因果/空间仍是弱项（66.67/69.23/72.73/73.47），仓库未发布权重、平台只提供 API。**不要自研通用视频大模型去追分**，应把 VLX-VR 类模型当“语义推理引擎”接入。[论文][模型页][GitHub]
2. **harness 层才是护城河。** 证据对象、版本、纠正传播、校验门禁是工程可追赶但产品粘性最高的部分；轨迹里“用户一句纠正 → 旧证据 mismatch → 重取帧 → 新 qa_002”就是典型。【轨迹】 【推断】
3. **该抄的 3 件事：** ① 证据对象 schema（`resource_id` + 时间段 + 问题号 + 观察 + 状态 + 版本 + `supersedes`）；② 粗到细检索与覆盖声明（整片粗析 → 定点帧 → 精看）；③ 回答前的证据校验门禁与纠正失效传播。【轨迹】[论文] 【建议】
4. **不该抄的 3 件事：** ① 把 MINERVA 分数当产品准确率、宣称“全球第一/替代安防”；② 把 VLX-VR 说成“端侧流式实时模型”（官方文档自己否认）；③ 让模型自由发挥、不用确定性测量兜底（他们的弱项正是测量/计数/空间）。[模型页][论文] 【建议】
5. **我方差异化：模型做语义，测量做裁决。** 用检测/跟踪/几何/OCR 等确定性工具产出可复核的数字与时间，再用 VLX-VR 类模型做跨片段语义串联；证据门禁与诚实降级保留。这样既不跟他们在参数/榜单上硬拼，又能覆盖他们弱项。[论文][模型页] 【建议】

## E. 2026-11-17 后台对照外挂（044）落地边界

已将 VLX-VR 接入为**独立后台基准适配器**，而不是生产 Provider、聊天工具或替代执行器。实现位于 `src/panoptes/eval/benchmark/` 与 `scripts/eval_benchmark.py`，规格见 `specs/044-benchmark-vlx-harness/`。没有新增前台页面、生产模型档案、数据库迁移或 Agent 执行路径。

当前可验证能力：

- 双方录制答案的结构化相似度、三类计数、半开区间时间比较和差异原因；
- 基于 043 Scorecard 的语义/证据/时间/测量/成本配对质量结果，回归与独立协议隔离；
- 我方规划、工具、实际执行、证据、覆盖、测量、生命周期和交付的九维 Harness 审计；
- 来源隐藏的报告盲评、双评者与追加裁决；
- VLX-VR 专用 SSE 解析、公开请求 ID、远程 stop、迟到隔离、临时 S3 外发副本、quarantine 和 L0 预检。

**2026-11-17 联合离线验证为 152 项测试通过，scoped Ruff 与生产隔离/秘密扫描通过。** 这些是模拟流、契约和故障注入证据，不是 VLX 真实调用结果，也不是双方准确率或 Harness 成熟度认证。

真实回归仍 `BLOCKED`：需要轮换后的 `OM_API_KEY`、实际 `OM_API_ENDPOINT`、hash 绑定成本批准、逐案媒体外发批准、公网临时 S3 存储和有效 L0 attestation。聊天中暴露的令牌未使用且不得使用。真实模式只有在这些条件全部满足后才能运行，任一缺失都在外部副作用前返回 `BLOCKED`。

## 来源

[科技日报]: https://www.stdaily.com/web/gdxw/2026-09/04/content_575499.html
[虎嗅]: https://m.huxiu.com/moment/1276867.html
[上证报]: https://www.cnstock.com/commonDetail/736226
[TOM]: https://tech.tom.com/202607/4941001457.html
[官方博客]: https://om-ai-lab.github.io/2026_09_07_vlx_vr_zh.html
[Om AI Lab]: https://om-ai-lab.github.io/
[VLX-Flow 博客]: https://om-ai-lab.github.io/2026_06_26_vlx_flow_zh.html
[论文]: https://arxiv.org/abs/2609.09985
[论文 HTML]: https://arxiv.org/html/2609.09985v1
[GitHub]: https://github.com/om-ai-lab/VLX-VR
[模型页]: https://s.apifox.cn/46c7cae8-f2d7-4780-a960-e531d6c5eaa8/9598788m0
[API 页]: https://s.apifox.cn/46c7cae8-f2d7-4780-a960-e531d6c5eaa8/9598752m0
[模型列表]: https://s.apifox.cn/46c7cae8-f2d7-4780-a960-e531d6c5eaa8/9597773m0
[产品简介]: https://s.apifox.cn/46c7cae8-f2d7-4780-a960-e531d6c5eaa8/9589185m0
[首次调用]: https://s.apifox.cn/46c7cae8-f2d7-4780-a960-e531d6c5eaa8/9589186m0
[限流]: https://s.apifox.cn/46c7cae8-f2d7-4780-a960-e531d6c5eaa8/9589187m0
[计费]: https://s.apifox.cn/46c7cae8-f2d7-4780-a960-e531d6c5eaa8/9589189m0
[MINERVA 论文]: https://arxiv.org/abs/2505.00681
[MINERVA 数据]: https://github.com/google-deepmind/neptune
[开发者平台]: https://platform.om-agent.cn/developer-web/
[文档 iframe]: https://platform.om-agent.cn/developer-web/assets/index-BZteWCvH.js
[前端 bundle]: https://platform.om-agent.cn/developer-web/assets/index-SoMqDPr-.js
