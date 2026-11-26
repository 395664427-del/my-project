# docs/design · 设计讨论稿索引（状态声明）

> **状态：设计讨论稿，非已验证实现。** 本目录 8 篇是 2026-11-24/25 多视频/海量视频分析的设计探索，
> 按用户逐次追问展开（并行结构→数学方法→跨视频因果→ReID/超分→对象中心→证据验证→产品→假设驱动）。
> **收敛后的权威工程文档是 [specs/058-single-agent-video-workspace](../../specs/058-single-agent-video-workspace/spec.md)**
> （spec/plan/tasks/validation），它把这里的方向收敛进仓库已有地基（047/054/056/catalog/providers/compound/session），
> 不新建第 10 套壳子。

## 证据纪律（贯穿全部，见 evidence-assessment 篇）
- 外部已验证 ≠ 本仓库已验证。本仓库真实跑过的多视频/长视频结果**均无独立 GT**，不得宣称准确率/召回。
- `omni_v1`（embeddinggemma-2）**不是 ReID 空间**（人物裁片余弦中位 0.887–0.919，谁都像谁，040 实测）。
- 候选 ≠ 确认；ReID 提议连续性不证明身份；增强图（SR）≠ 原始证据；空 ≠ 不存在。
- 子模性 (1-1/e) 保证**有条件**（贝叶斯 A/D/E-optimality 一般非子模，CMU-ML-07-108）——已自我纠正。

## 各篇状态
| 文档 | 主题 | 状态 |
|---|---|---|
| long-video-parallel-deep-inspection.md | 长视频并行深看结构 | 设计稿；收敛进 058 P1（compound 并发池） |
| smart-planning-mathematical-methods.md | 数学方法（子模/EIG/CUSUM/LPT/SPRT/DBN/Allen） | 设计稿；**未标定似然/无 GT 前不建**（058 §6 范围外） |
| cross-video-causal-reasoning.md | 跨视频因果/信念地图 | 设计稿；底座 loop/camera_topology+region_timeline 已在 |
| reid-verification-and-super-resolution.md | ReID 校验 + 超分 | 设计稿；058 P2 GT 门控（OSNet 先证 > omni_v1） |
| object-centric-entity-analysis.md | 对象中心实体分析 | 设计稿；底座 session/entity_tools+loop/ledger 已在 |
| evidence-assessment-what-is-validated.md | 证据分级 + 自我纠正 | **诚实基准篇**：区分外部验证/本仓库实跑/未验证设计 |
| video-investigation-copilot-product-thinking.md | 产品定位（视频侦查副驾） | 产品思考；宣传片脚本见 docs/product |
| hypothesis-driven-investigation-reasoning.md | 假设驱动推理（未知作案人） | 设计稿；底座 session/hypothesis_tools 已在；058 CaseBoard 扩展 |

## 与 058 的关系
058 P0（止血，已完成 A–E）修的是审计坐实的真实缺陷；P1（通电一条链）/P2（GT 门控算子）才逐步实现这里的结构。
**这里的算法广度（SAM2/RTMPose/DINOv2/SuperPoint/BasicVSR++ 等 20+ 模型）不一次铺开**，按 058 GT 门控逐个加，
测出真实增益才默认开启（避免「一套一套没效果」）。