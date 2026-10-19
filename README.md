# 九问百目 · Jiuwen Panoptes — AI 视频异常事件分析通用平台

> 中文名「九问百目」：「九问」承 openJiuwen 之问，「百目」即百眼——多路相机、多个 agent，每一眼都在看。
> 英文名 **Panoptes**（帕诺普提斯）：希腊语「百眼者」，「百目」的希腊语本尊；与 Jiuwen 家族神话命名风一致（JiuwenSwarm/Symbiosis）。
> Slogan：**A hundred eyes on every frame.** 百目所视，纤毫毕现。

> **BS 架构 · 多用户 · 对外 API · 中英双语** 的通用视频分析平台（v1.2）：上传视频提要求 → Agent 自主完成"体检 → 初筛 → 聚焦 → 校验 → 定量验证 → AR 标注 → 报告"；支持**以文搜视频 / 以图搜视频 / 以视频搜视频**；全栈 Docker 部署。
> **双语硬规则**：UI 每个可见字符串与 agent 产物（事件名/处置指引/报告）均中英双份，页内即时切换；品牌双语并排——中文语境「九问百目」，英文语境 **Panoptes**。
> 技术路线：通用多模态大模型（deepseek-v4.1-flash / GLM-5.3-flash，OpenAI 兼容）+ Agent 编排，**不用视频专有模型**；后台 openjiuwen，前台视觉分析指挥中心（风格对标 MetroGuard 并超越）。

## 项目定位

分析视频中**无需提问就该被发现的异常事件**：交通事故、违停、逆行、抛洒物、路面障碍、扶梯上小孩无人监管、大件行李、老人摔倒等，按行业场景包扩展（政务/工地/校园/医疗/消防/园区/零售…）。
与"视频问答"类工作（如港大 VideoAgent）的本质区别：**主动巡检式事件检测 + 跨模态检索**——输出不是一段回答，而是事件时刻 + 类型 + 证据链 + 标注视频，且分析产物自动进入可检索索引。

- 完整方案文档：[docs/视频异常事件分析Agent平台方案.md](docs/视频异常事件分析Agent平台方案.md)（**v1.2**：BS 平台形态 / 识别-聚焦-验证范式 / 升级阶梯 L0-L4 / 场景包+行业全景 / 重叠≠接触教训 / 时延预算）
- 架构图：[docs/diagrams/platform-architecture.html](docs/diagrams/platform-architecture.html) · 流程图：[docs/diagrams/agent-analysis-workflow.html](docs/diagrams/agent-analysis-workflow.html)
- 品牌视觉 / Logo 定稿：[docs/branding/品牌视觉-Logo.md](docs/branding/品牌视觉-Logo.md)（「盾中之眼」浅 SaaS 蓝白 / 深 MetroGuard 成对，含透明底、独立图形标与 light/dark 自动切换用法，资产在 `docs/branding/assets/`）
- 方法论原型：`~/Desktop/AIVIDEOTEST`（5 段真实事故视频的完整分析实战，jilin 两次低速碰撞的定位过程是核心方法论来源）

## 目录结构

```
AIVideoPlatform/
├── docs/                     # 方案文档 + 架构/流程图（archify 源 JSON 可改后重新生成）
├── notes/                    # 调研笔记、精读笔记
├── references/               # 对标项目与论文（只读借鉴，不修改）
│   ├── PANDA/                # NUS Show Lab, NeurIPS 2025 ⚠️ 代码未放出，见 papers/ 论文
│   ├── SeeUnsafe/            # NYU ai4ce，交通事故事故分析（GroundingDINO+SAM+GPT-4o）
│   ├── ai_video_stream/      # 工程形态参考：关键帧去冗余→VLM→告警→摘要→推送
│   └── papers/               # PANDA 论文、Cascading Multi-Agent VAD 论文 PDF
└── (后续) src/ eval/ scenarios/   # M1 起创建
```

## 对标项目与借鉴点

| 项目 | 现状 | 我们借鉴什么 |
|------|------|-------------|
| [PANDA](https://github.com/showlab/PANDA)（NeurIPS 2025） | ⚠️ 代码未放出（repo 只有 README）；论文已存 papers/ | 场景感知策略规划、异常知识 RAG、chain-of-memory——对应我们的"场景包+Agent 决策点"，是方法论对标 |
| [SeeUnsafe](https://github.com/ai4ce/SeeUnsafe)（AAP 2025） | 代码完整，需配 GroundingDINO+SAM+GPT-4o | **视觉提示增强**：检测框+分割叠加后再给 VLM 看——解决低速角落剐蹭（jilin 事件①型）漏检的强化版 ROI 方案 |
| [ai_video_stream](https://github.com/jin38324/ai_video_stream)（MIT） | 代码完整可跑（vLLM+Qwen2.5-VL） | SSIM 关键帧去冗余、事件分级告警、摘要聚合、WebSocket 推送——P1/P6 的工程雏形 |
| [LAVAD](https://github.com/lucazanella/lavad)（CVPR 2024）*第二梯队* | 代码完整 | caption→异常打分的免训练流程 |
| [AnomalyRuler](https://github.com/Yuchen413/AnomalyRuler)（ECCV 2024）*第二梯队* | 代码完整 | 从正常片段归纳规则——场景包提示词的规则化 |

**差异化定位**（GitHub 调研 2026-10 结论）：完整组合无人做过。我们的独门点：
1. **定量测量通道**（模板匹配位移曲线/相位相关/间隙归零判接触）——学术圈口径是分段 AUC，无人做时刻级定量验证；
2. **证据链报告 + 人工复核建议**（帧 + 测量值 + 模型原话三元组）；
3. **成本断路器与诚实降级**（超限自动降参并把降级写进报告）；
4. **场景包机制**（交通/扶梯/养老各一包：事件清单+提示词版本+GT 回归集）；
5. 国产大模型直连（deepseek-v4.1-flash / GLM-5.3-flash，OpenAI 兼容）。

## 实现载体（2026-10-19 决策）

**不另起代码库。** 桌面上的 `AgenticVideoPlatfrom`（CityGuard）就是本平台的底座——edge-to-center 架构、openjiuwen 多 agent 中心、Verifier 二次意见、eval 评测契约均已就绪，完成度远超 references/ 里的全部对标项目。增强清单：

1. **离线深分析管线 P0-P6** → 实现为 center 上第 6 个 openjiuwen agent（**Opsis**，ὄψις·「视」，百目之眼）：管线骨架确定、分支决策（升级复核/否决/降级）交给 ReAct 循环，P0-P6 各阶段注册为 tool（与现有 `TOOL_SPECS` 同款方式），确定性兜底路径保留（符合其 honesty contract）
2. **定量测量工具**（模板匹配位移/相位相关/间隙归零）→ 注册为 Opsis 的零 token tool
3. **AR 标注渲染器** → 交付物生成 tool（标注视频+关键帧 contact sheet）
4. **证据链事件 schema** → Verifier/Opsis 输出升级（帧+测量值+模型原话+置信度+人工复核建议）
5. **低速接触场景 + 困难样本回归** → `scenarios.py` 扩展（extend, never rename）+ AIVIDEOTEST gt_v2 五段并入 `validation_labels.yaml`
6. **场景包机制** → 逆行、抛洒物等新场景按 wire format 规则扩展

本仓库保留为：方案文档、调研笔记、精读笔记、评测种子。开工时按 CityGuard 的 spec-kit 惯例把方案落为 `specs/` 规格。

## 路线（详见方案文档 §9）

- **M1 CLI PoC**：把 AIVIDEOTEST 的 `validate_balanced.py`（滑窗）+ `interrogate_spikes.py`（专项审问）重构为 P0-P6 管线，种子集 = AIVIDEOTEST 5 段视频（gt_v2），验收：jilin 两事件至少检出 1 起
- M2 服务化（FastAPI + 队列 + 存储）→ M3 AR 标注渲染器 → M4 Web 前端 → M5 评测回归 + 场景包

## 精读笔记约定

`notes/` 下每个对标项目一篇 `<名字>-精读.md`：架构图、可复用部件清单、与 P0-P6 管线的映射、不能用的部分及原因。
