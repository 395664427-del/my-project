# 012 性能与成本（本机实测）

**日期**：2026-10-23
**环境**：macOS (darwin 27.0.0 arm64)、Python 3.13.9（`.venv`）、OpenCV 5.0.0。
**口径**：索引构建 = 免费信号扫描 + 分段 + 关键帧抽取（**无模型调用**）；
问答时延 = 控制器 + 桩端口（**无模型调用**）。真实网关时延单独列为“未测”。

## 1. 分段索引构建（`free_segment_v1`，2 fps）

用 `ffmpeg testsrc` 生成的合成视频实测（每题 2–3 次取中位数）：

| 视频时长 | 分段数 | 关键帧 | 中位耗时 |
|---------|--------|--------|----------|
| 2 s | 1 | 3 | 0.017 s |
| 10 s | 1 | 3 | 0.036 s |
| 60 s | 1 | 3 | 0.124 s |
| 300 s | 3 | 9 | 0.558 s |

- 增长近似线性（扫描帧数随时长增长）；**45–60 分钟视频没有实测**，不可用外推值替代验收。
- 合成 `testsrc` 的变化分布与真实监控差异很大，分段数不代表真实视频；
  真实召回/分段质量需在 `dr_v1` 与库内视频上测。
- 关键帧写入视频原有 `frames/` 目录；有编码器时才写向量，否则 `semantic_indexed=0`
  并返回 `temporal_index_only_encoder_unavailable`。

## 2. 深推理问答（桩端口）

`tests/integration/test_deep_reasoning_temporal.py` 六条端到端用例（含一次索引查询、
一次视觉桩调用、一次解读桩、Claim/记忆落库）：

| 指标 | 值 |
|------|-----|
| 单题中位耗时 | 约 0.17–0.19 s |
| 视觉调用 | 1 次/轮（桩） |
| 输入/输出 token | 100 / 50（桩） |

这只能证明**编排与落库开销**，不代表真实模型时延。

## 3. 评测集

`python -m panoptes.cli eval deep --json`（dry-run，零模型调用）：60 题结构校验，
本机 < 1 s。真实模式（`--allow-cost`）未跑。

## 4. 对照 SC-008/SC-009

| 目标 | 状态 |
|------|------|
| 15 分钟视频 p95 ≤ 5 min | **未验证**（需要真实网关与真实长视频） |
| 60 分钟索引 p95 ≤ 15 min | **未验证**（仅测到 5 分钟 0.558 s） |
| ≤25 次模型调用 / 80K token | 预算代码固定为 3 轮、12 次视觉调用、80K 输入 token；**真实调用数未测** |
| ≤45 帧 | 预算与 `distribute_frames` 单测保证；真实运行未测 |

## 5. 复现命令

```bash
.venv/bin/python -m pytest tests/integration/test_deep_reasoning_temporal.py -q --durations=5
PYTHONPATH=src .venv/bin/python -m panoptes.cli eval deep --json
```

索引构建的实测脚本见本轮提交说明；它生成临时视频，不写入仓库。
