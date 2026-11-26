# Specification Quality Checklist: 外部锚点评测

**Purpose**: Validate specification completeness before `/speckit-plan`
**Created**: 2026-11-09
**Feature**: [spec.md](../spec.md)

## Content Quality
- [x] 无实现细节泄漏（FR/SC 为行为与产物层；文件路径只出现在 design.md）
- [x] 聚焦用户价值（"第一次能拿出不是自己批的卷子"）
- [x] 无 [NEEDS CLARIFICATION] 残留（不确定项落在 Assumptions）
- [x] 必填章节完整

## Requirement Completeness
- [x] 21 条 FR 均可映射到 SC 或 design 的管线步骤
- [x] 9 条 SC 可测量（acc / pair_acc / same_answer_rate / 重跑差异 / 覆盖率）
- [x] SC 不含技术栈（不指定框架、不指定脚本名）
- [x] 3 个用户故事，7 条验收场景
- [x] 边界明确：不做 captioning 裁判、不做第二 benchmark（首版）、不宣称产品准确率

## 风险与诚实
- [x] 拒答计错、不丢样本、不用 LLM 判 MCQ —— 三条反作弊已写死
- [x] 单帧基线定义（同系统退化版，不是另一个模型）
- [x] 许可声明（CC BY-NC，仅研究）与"不得对外宣称准确率"已写死
- [x] 已知坑清单 7 条（位置偏见 / 丢弃失败题 / 只报平均 / 单段跑 / 分布差异 / LLM 判题 / 网络依赖）
- [x] 明确写出"本规格不解决的问题"（4 条）

## Notes
- 首值为 provisional 的是 SC-003（≥15pp）；达不到必须如实写"未证明跨时优势"。
- 数据 419MB，`var/anchors/` 必须进 `.gitignore`；仓库内只存脚本与 hash。
- 与 006 的分工：006 产领域 GT，本规格产外部锚点，互不替代。
