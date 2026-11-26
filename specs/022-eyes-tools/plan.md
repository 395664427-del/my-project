# Implementation Plan: 取证工具环（022）

## 技术路线

```
用户问题
  → 全片扫（已有：A2 自适应抽帧 / deep 首轮全片均匀窗）
  → 判定"缺什么"（doubt）：运动峰值 / 小目标词 / 低置信 / 计数争议
  → 选工具（zoom | dense_frames | motion_map | pose）
  → 工具产出 Evidence（本地计算，零 token）
  → 一次视觉调用看图说话
  → 结论并入证据；若仍不足且预算允许 → 下一轮换个工具
```

## 模块

| 模块 | 职责 | 复用 |
|---|---|---|
| `agent/eyes.py` | 工具注册 + 选择策略 + 统一调用 | `roi_focus.extract_focus_frames`、`media.frames` |
| `agent/core.py`（A2） | 单次观察后用 `eyes` 补一轮（替换 021 里的一次性精看） | 021 |
| `agent/reasoning/controller.py`（deep） | 第 2 轮起允许调 `eyes` 工具 | 012 控制器 |
| `perception/pose.py` | 姿态（当前空壳）→ 返回 `unavailable` | 既有 |

## 关键决定

- **D1 工具先本地**：motion_map 完全不花 token，应该先跑，用它的结果决定要不要调视觉。
- **D2 一次工具一次调用**：不在一个视觉调用里混两种看法（模型会串）。
- **D3 工具返回结构化 meta**：时间区间/帧数/倍率/是否降级，供回答引用与审计。
- **D4 预算硬上限**：轮次与调用数写死在 spec，不允许"模型想继续就继续"。

## 测试策略

- 单元：工具选择的纯函数（doubt → tool）；每个工具的 meta 形状；pose 缺模型的降级。
- 集成：42.58s 路口 `mode=deep` 触发 ≥1 次工具调用（SC-001）。
- 回归：tests/unit + tests/contract 全绿；无运动视频不新增调用。

## 风险

| 风险 | 缓解 |
|---|---|
| 工具太多导致回答变长变慢 | 每轮只调一个工具；预算写死 |
| 工具结论与窗口观察冲突 | 并列 + 注明（FR-005） |
| pose 空壳被当成"看过姿态" | 明确 `unavailable` 且写进回答（SC-003） |
