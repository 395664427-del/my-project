# Implementation Plan: P2 只读工具与主场景评测（027）

## 模块

| 模块 | 职责 |
|---|---|
| `agent/agent_runtime.py` | 注册 `detect_window` / `measure_gap_window` / `read_frame_text` |
| `harness/specs.py` | ToolSpec + ROLE_TOOLS（read-only，边界写明） |
| `tests/unit/test_eyes_tools.py` | 注册/检测载荷 |
| `specs/025-unified-entry-eval/gt_20.json` | 20+ 例窗口 GT |
| `scripts/eval_evidence_loop.py` | 已有脚本直接跑 gt_20 |

## 关键决定

- **D1 检测/测量零 token**：本地 YOLOX + 几何，不花模型；`read_frame_text` 才花视觉。
- **D2 不冒充 L4**：`measure_gap_window` 输出像素间隙与 method，note 明确未标定。
- **D3 GT 来源诚实**：20 例 gold 来自已确认事件报告，不是人工标注；只测窗口/引用。
