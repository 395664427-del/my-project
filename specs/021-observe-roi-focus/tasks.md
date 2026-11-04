# Tasks: 观察层 ROI 精看（021）

**Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md)

## Phase 1 · 纯函数与工具（先可测）

- [x] T001 `agent/roi_focus.py`：`FocusRegion` 数据类（bbox、t_start、t_end、ratio、reason）
- [x] T002 `detect_motion_region(frames, timestamps, *, min_area_ratio=0.005, min_span_s=0.3)`
      —— 帧差灰度 + 形态学闭运算 + 连通域，取面积最大且跨 ≥2 个采样间隔的块
- [x] T003 `extract_focus_frames(video_path, region, *, fps=6, max_frames=12, upscale_cap=2.5, pad=0.2)`
      —— 裁切、上采样、叠加绝对时间戳，返回 `(b64_list, timestamps, scale)`
- [x] T004 `FOCUS_TERMS` 词表 + `should_focus(question)`（中英）

## Phase 2 · 编排（A2 接入）

- [x] T005 `core._vision_observations`：全片观察后调用 `detect_motion_region`；
      无触发 → 原样返回（不新增调用）
- [x] T006 触发 → 取精看帧 → 第二次 `call_vision`（"只看放大区域"提示词）
- [x] T007 融合：回答追加 `精看（放大 ROI，t1–t2）` 小节；冲突并列 + 注明
- [x] T008 降级：预算/提取/调用失败写 `精看未完成：<原因>` + degradation code
- [x] T009 `composer.coverage` 记录两轮（全片 N 帧；精看 M 帧 + 区间 + 倍率）

## Phase 3 · 验证

- [x] T010 单测 `tests/unit/test_roi_focus.py`（检测 4 例 + 提取 2 例）
- [x] T011 集成：42.58s 路口视频 A2 输出含精看小节（SC-001）
- [x] T012 成本断言：单次 A2 模型调用 ≤2（SC-004）
- [x] T013 `validation.md` 记录实测数字与未验证项
