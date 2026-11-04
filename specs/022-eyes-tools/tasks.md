# Tasks: 取证工具环（022）

- [x] T001 `agent/eyes.py`：`Evidence` 数据类 + `TOOLS` 注册表 + `choose_tool(doubt)`
- [x] T002 `zoom` 工具：复用 `roi_focus.extract_focus_frames`，输出 10–12 帧 + meta
- [x] T003 `dense_frames` 工具：区间 4–12fps 取帧（复用 `media.frames.extract`）
- [x] T004 `motion_map` 工具：背景建模/帧差 → 运动曲线 + 峰值时刻（零 token）
- [x] T005 `pose` 工具：调 `perception/pose.estimate`，为空则 `unavailable`
- [x] T006 A2 接入：用 `eyes` 替换 021 的一次性精看（保持行为等价 + 支持第二轮）
- [x] T007 deep 控制器接入：第 2 轮起按 doubt 调工具，结论并入下一轮观察
- [x] T008 回答渲染：工具名 + 区间 + 帧数/倍率（FR-004）
- [x] T009 单测 `tests/unit/test_eyes.py`
- [x] T010 集成：42.58s 路口 `mode=deep` 触发工具调用（SC-001）
- [x] T011 `validation.md` 记录实测与未完成项
