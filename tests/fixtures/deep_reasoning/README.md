# 深推理评测 fixture（012）

本目录存放**小型、可复现**的深推理夹具说明。二进制视频不入库（宪法与仓库纪律：
媒体只登记不下载）；真实评测片段登记在 `eval/dr_v1.yaml` 的 `video_ref` 里，
指向 `eval/videos/` 或本地 `var/demo_corpus/`。

## 期望文件

每个 fixture 场景一个目录：

```
tests/fixtures/deep_reasoning/<case>/
  expected.json      # 机器可读的期望（见下）
  README.md          # 该场景为什么这样期望（可选）
```

`expected.json` 字段：

| 字段 | 类型 | 说明 |
|------|------|------|
| `case_id` | string | `dr_###`，与 `eval/dr_v1.yaml` 对齐 |
| `duration_s` | number | 解码实测时长（不信容器 duration） |
| `event_time_s` | number \| null | 事件中心时刻；没有事件时为 null |
| `event_window_s` | [number, number] \| null | 允许命中的时间窗口 |
| `entities` | array | `{role, desc, color}`；只写可见外观，不写身份 |
| `false_premises` | array | `{text_zh, text_en, implied, expected_refutation}` |
| `must_not_claim` | array | 本次运行**不得**出现的结论（如“没有发生”而覆盖不足） |
| `coverage` | object | `{scope_s, must_be_unscanned_s}`，用于断言“未看不等于没有” |
| `notes` | object | 双语备注 |

## 硬约束

- `expected.json` 只描述**可核对的事实**：时刻、可见物体、覆盖边界。
  不写“责任”“动机”“身份”。
- 期望时间以解码帧为准；视频文件哈希写在 `eval/dr_v1.yaml` 的 `sha256`。
- 夹具用于单元/集成测试；真实召回与准确率只能由 `dr_v1` 人工标注集给出，
  fixture 结果不得冒充真实评测。
