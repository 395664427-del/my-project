# Feature Specification: P2 只读取证工具与主场景评测

**Feature Branch**: `027-p2-readonly-tools`

**Created**: 2026-11-01

**Status**: Draft

**Input**: P2-6「扩 2–3 个高价值只读工具：窗口检测、L4 测量、证据帧 OCR/检索」；
P2-7「建 20–30 段“正确时间窗 + 正确工具 + 答案要点”标注集，先测窗口召回/工具命中」。

## 功能需求

- **FR-001 detect_window**：对附加视频的一个窗口（≤6 帧）跑本地 YOLOX，返回逐帧
  label/conf/bbox、类别计数、方法；零 token；检测器不可用如实失败。
- **FR-002 measure_gap_window**：对窗口（≤8 帧）检测目标对，返回最小像素框间隙、
  时间、类别对、方法；必须标注"像素、未标定、不是碰撞结论"。
- **FR-003 read_frame_text**：读取附加视频某一秒的单帧，走视觉 OCR/VQA 返回可见文字；
  视觉不可用如实失败。
- **FR-004 工具边界**：三个工具都只读、租户+用户收窄、只能看当前会话视频；
  `detect/measure` 不依赖视觉模型；`read_frame_text` 依赖视觉档案。
- **FR-005 20 例评测集**：`specs/025-unified-entry-eval/gt_20.json` 覆盖 8 段视频、
  道路/铁路/多车场景；gold 来自平台已确认事件报告，标明"非独立人工标注"。
- **FR-006 主要场景实测**：至少跑 20 例窗口级评测，报告 window_recall / answer_recall /
  耗时；未命中必须如实列出。

## 验收标准

- **SC-001**：`detect_window` 在真实视频上返回 counts/method，或 `detector_unavailable`。
- **SC-002**：`measure_gap_window` 返回 gap_px 且 note 明确"未标定/不是碰撞结论"。
- **SC-003**：`read_frame_text` 成功返回文字，视觉不可用时明确失败。
- **SC-004**：20 例评测跑完并给出汇总；不把报告来源 gold 说成人工 GT。
- **SC-005**：unit/contract/相关 integration + ruff 全绿。

## 非目标

- 不把 `measure_gap_window` 说成 L4 标定测量；不做跨摄像头关联。
- 不新增卫星/多波段检测器。
- 不做 20 段独立人工标注（数据工作，非代码）。
