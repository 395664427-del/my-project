# Implementation Plan: 观察层 ROI 精看

**Feature**: `021-observe-roi-focus` · **Spec**: [spec.md](./spec.md) · **Date**: 2026-11-01

## 技术路线

在 A2 观察链路（`src/panoptes/agent/core.py::_vision_observations`）**之后**插入一个可选阶段，
不改动现有全片抽帧逻辑，失败可降级。

```
全片抽帧（已有，自适应 6–40 帧）
        │
        ├─ roi_focus.detect_motion_region(frames)  ── 无触发 ─→ 直接返回（现状不变）
        │
        ├─ roi_focus.extract_focus(video, region, t0, t1)  ── 失败 ─→ 记录降级，返回现状 + "精看未完成"
        │
        └─ 第二次 call_vision（只看放大区域）→ 追加"精看"小节 + 覆盖声明
```

## 模块

| 模块 | 职责 | 纯函数？ |
|---|---|---|
| `agent/roi_focus.py::detect_motion_region` | 帧差 + 连通域 → 焦点区域与触发区间 | 是（输入解码后的帧） |
| `agent/roi_focus.py::extract_focus_frames` | 裁切 + 上采样 + 时间戳叠加 → base64 帧 | 否（读视频） |
| `agent/roi_focus.py::FOCUS_TERMS` | 小目标词表（可被场景包覆盖） | 是（常量） |
| `agent/core.py::_vision_observations` | 编排：触发判断 → 二次调用 → 融合 | 否 |

## 关键决定

- **D1 只加一次调用**：精看一轮封顶，不做迭代；避免"无限看下去"。
- **D2 放大上限 2.5×**：再大就是插值噪声，模型会编细节。
- **D3 冲突并列**：精看与全片观察不一致时两段都保留，并写"口径冲突"（与 011 的处理一致），
  绝不静默择一。
- **D4 时钟一致**：精看帧的时间戳沿用源视频绝对秒数（与全片帧同口径），否则引用点会漂。
- **D5 降级可见**：任何一步失败都写入回答与 `degradations`，不静默省略。

## 测试策略

| 层 | 内容 |
|---|---|
| 单元 | `detect_motion_region`：合成帧序列（静止/移动块/全屏闪烁/过小区域）→ 区域与触发判定 |
| 单元 | `extract_focus_frames`：给定视频与区域，校验帧数、尺寸放大、时间戳单调 |
| 集成（离线） | 42.58s 路口视频：A2 输出必须含"精看"小节且时间点落在 0–20s；调用次数 ≤2 |
| 回归 | `tests/unit tests/contract` 全绿；既有 A2 在无运动视频上不得新增调用 |

## 风险

| 风险 | 缓解 |
|---|---|
| 静止但重要的小目标（放着的包）不触发 | 词表触发 FR-001(b) 覆盖"包裹/箱/遗留物"类问题 |
| 放大后模型编造细节 | 提示词禁止区域外推断 + 标注倍率与来源框 |
| 长视频精看窗口选错 | 取运动块**在触发区间内的并集**，不是单帧最大块 |
