# Validation: P2 只读取证工具与主场景评测（027）

**Date**: 2026-11-01 · **Env**: 本机平台 + 真实模型网关

## 1. 已落地

| 任务 | 状态 | 说明 |
|---|---|---|
| T001 detect_window | ✅ | 窗口 ≤6 帧，YOLOX COCO，counts/boxes/method；零 token |
| T002 measure_gap_window | ✅ | ≤8 帧目标对，最小像素框间隙 + method/note |
| T003 read_frame_text | ✅ | 单帧落盘 + 视觉 OCR（25s 上限）；失败如实降级 |
| T004 注册 | ✅ | ToolSpec / ROLE_TOOLS / status；本地工具不依赖视觉档案 |
| T005 单测 | ✅ | 注册 + detect 载荷 + measure 降级 |
| T006 gt_20 | ✅ | 23 例，覆盖 8 段视频 |
| T007 主场景评测 | ✅ | 首轮 22/23，网络失败重跑后 23/23；见 §2 |
| T008 文档 | ✅ | 本文件、README、AGENTS、Runbook §14 |

## 2. 主场景评测（23 例）

`gt_20.json` 23 例覆盖 8 段视频（路口追尾 ×7、摩托车 ×3、car-into-truck ×3、
van 变道 ×3、铁路 ×3、accident_test、img 视频、c6d8 ×2）。

| 指标 | 结果 |
|---|---|
| 首轮 window_recall=100% | **22 / 23** |
| 首轮 answer_recall=100% | **22 / 23** |
| 唯一失败 | `rail_17`：网关瞬时 `Connection error` → 确定性回退（engine=deterministic，0 工具） |
| 失败重跑 | **100%**（4 次工具，14.0–19.3s / 15.0–18.5s，47.3s） |
| 单例耗时 | 26.8–67.4s（多数 30–45s） |
| 全量耗时 | ≈15 分钟 |

**结论**：窗口层面 23/23（含重跑）命中；一次网络故障被如实降级成 deterministic，
没有被算成"命中"，这是预期行为。

## 3. 工具真实对话

问「第 21 秒放大看看，画面里有几辆车？它们之间最小间隙多少？把画面文字也读一下。」
（motorcycle 37.8s）：

- **122s**（OCR 旧实现两次 30s 超时，已改为直接单帧视觉调用）；
- trace：`inspect_video_window`、`detect_window`、`measure_gap_window`、`read_frame_text`×2、`inspect_video_window`；
- 检测：第 21.4s 12 个 car 框 + 3 个 person 框；回答明确"框数与实际车数不是一回事"；
- 测量：最小像素框间隙 **0.0px @19.0s（car–car）**，回答明确"框重叠/遮挡也会 0，不是碰撞结论"；
- OCR 旧实现失败，改为直接 LLM 单帧后重测（25.6s）：

```
trace: inspect_video_window (zoom 20.0–22.0s), read_frame_text (ocr text)
文字：苏F·R23P2 / 360 记录仪 / 亚朵酒店 ATOUR / 2024/07/02 12:01:23
```

**边界**：同一车牌 OCR 两次读出 `R23P2` 与 `72P2` 的差异（不同窗口），说明 OCR 不能当唯一证据；
时间水印也有 12:01:23/24 的抖动。

## 4. 质量门

```
ruff check src tests scripts/eval_evidence_loop.py   # All checks passed
pytest tests/unit tests/contract -q                  # 全绿
NO_PROXY=127.0.0.1,localhost \
  pytest tests/integration/test_evidence_budget.py \
         tests/integration/test_platform_api.py \
         tests/integration/test_answer_ladder.py -q  # 82 passed
```

## 5. 未完成 / 边界

1. **detect/measure 是启发式**：YOLOX COCO 6 类，van/e-bike/rider 不可区分；像素框间隙未标定，
   遮挡/重叠会 0；**不是 L4 标定测量**。
2. **OCR 不稳定**：车牌/时间戳字符会抖；必须给原帧与人工复核建议。
3. **GT 非独立人工标注**：23 例 gold 来自平台已确认事件报告；只测窗口/引用，
   不测事件定性准确率。
4. **20+ 例耗时**：全量 23 例约 15 分钟（每例 30–60s），演示只跑 1–2 例。
5. 未做跨摄像头/多视频工具；未做 20 段人工标注（数据工作）。
