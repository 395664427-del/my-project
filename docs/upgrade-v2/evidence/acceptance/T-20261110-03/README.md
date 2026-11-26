# T-20261110-03 · 多视频 A4 真实子执行器与四条真实轨迹

**日期**：2026-11-10 23:46 – 2026-11-11 00:30（Asia/Shanghai）
**环境**：真实模型网关（火山方舟 `*.volceapi.com`，档案 `deepseek-v4.1-flash`，vision=1）；
平台验收副本 `var/acceptance/`（`platform.db` + 密钥副本 + 媒体副本，均不入 Git）。
**口径**：只评「是否真的进入同一条循环、是否真的有子执行器、是否有粗看→定位→精看、
是否列出未看区间、合并是否三态」。**不评**行业召回/准确率；不宣称身份/责任。

## 结论表

| ID | 素材 | 问题 | 结果 | 轨迹 |
|---|---|---|---|---|
| T-multi | 两段同路口 42.58s（`v_e1e5e5eb40c13eca` / `v_b27051955b5b1a4d`） | 「这两段同路口视频里，那辆白车是不是同一线索？各自粗看再精看，给出联合时间线和外观相似候选。」 | **通过**：A4 `executed=a4_for_each`；2 个 child 均由同一 Video Agent Loop 真实执行（各 5 条工具轨迹，含 motion_map/scan/zoom/dense_frames）；4 个联合时间线窗口；6 条外观相似候选；merge=`insufficient_evidence`；两段未看区间分别列出；媒体 SHA-256 相同已声明「非独立佐证」；93.8s | `trace-multi.json` |
| T-road | `jilin_tonghua_rear_end.mp4` 42.58s | 到底有没有碰 | **通过**：A2 / `agent_loop`；motion_map 全片 → scan → dense/zoom；35.9s；回答列未看/未细看区间并引用平台 near_miss 事实 | `trace-road.json` |
| T-rail | `30feb…mp4` 19.29s | 有没有人上轨 | **通过**：A2 / `agent_loop`；motion_map → scan → dense/zoom；27.2s；不澄清、不误跑报告，列 0–10.5s 未细看 | `trace-rail.json` |
| T-film | 小城之春 1948 · 10min 切片（60–660s） | 主要人物和关系 | **通过（观察级）**：A2 / `agent_loop`；motion_map → scan → 13 次精看/OCR；95.9s；明确「无对白字幕、不编台词」，关系只写同场共现/互动 | `trace-film.json` |

**T-multi 的 `status=degraded` 是诚实降级**：两段媒体内容哈希相同（同一素材两个副本），
候选关联不能当独立证据；两个 child 均 `completed`，不是执行失败。`trace-multi.json`
的 `result=passed` 基于显式 `checks`，不把 `degraded` 写成失败或通过。

## 代码主路径（本卡）

- `src/panoptes/agent/multi_video.py`（新增）：把一次单视频 `Reply` 落成 child view
  （覆盖图、工具轨迹、未看/未细看、成本、未知态 claim、实际取证窗口），
  以及 HTTP A4 的 `runtime_child_runner`（同一个 ReAct 运行时）。
- `src/panoptes/agent/investigation.py`：新增 `executor_name=video_agent_loop` 与
  `unified_video_loop` 标注；真实子执行器时 `migration.status=for_each_loop_wired`；
  只读产物回退仍保留 `bypass_pending_migration`。新增媒体哈希重复声明。
- `src/panoptes/agent/loop/runtime.py`：`should_use_agent_loop` 对多视频返回
  `multi_video_for_each`（同一循环的外层 for-each，不是第二套引擎）。
- `src/panoptes/agent/core.py`：多视频通过既有 `observe_agent` 调用传入全部
  `video_ids`；API 包装层执行 A4 for-each，`core` 只把展示档位/执行形态投影为 A4。
  **分发指纹保持 `80c45d79c6392f61` 零变化**（`scripts/dispatch_fingerprint.py --check`）。
- `src/panoptes/platform/agent_api.py`：聊天 observe_agent 与 A4 计划确认/`/api/agent/investigate`
  都接同一个真实 child 执行器；运行时关闭时回退只读产物并保留标注。
- SDD：先修订 `specs/033-agent-capability-system/spec.md` FR-076a，再补 `plan.md`
  增量 Constitution Check 与 `tasks.md` T114/T115；验收后才勾选。

## 复现

```bash
# 1) 完整 unit+contract+property（完整输出，非 tail）
.venv/bin/python -m pytest tests/unit tests/contract tests/property -q -o addopts="" \
  > docs/upgrade-v2/evidence/acceptance/T-20261110-03/pytest-final.log 2>&1
echo "EXIT:$?" >> docs/upgrade-v2/evidence/acceptance/T-20261110-03/pytest-final.log

# 2) 真实轨迹（读取 var/acceptance；不打印密钥）
.venv/bin/python scripts/t20261110_03_trace.py --case multi
.venv/bin/python scripts/t20261110_03_trace.py --case road
.venv/bin/python scripts/t20261110_03_trace.py --case rail
.venv/bin/python scripts/t20261110_03_trace.py --case film

# 3) 分发指纹零增长
.venv/bin/python scripts/dispatch_fingerprint.py --check
```

T-multi 的外观相似候选需要真实视觉编码器。本次验收副本已用
`PANOPTES_RETRIEVAL_EMBEDDER=embeddinggemma2`、
`PANOPTES_RETRIEVAL_MODEL_DIR=var/models/embeddinggemma-2` 重建两段视频的 ingest 帧索引；
若模型目录缺失，`candidate_links=0`，轨迹会如实写「检索不可用/无命中」，**不得**把
0 候选写成「没有关联」。

## 测试结果

- 完整：`docs/upgrade-v2/evidence/acceptance/T-20261110-03/pytest-final.log`
  → **2667 passed, 2 skipped in 178.55s**，`EXIT:0`。
- 定向 integration/e2e：`pytest-integration-targeted.log` → **21 passed**，`EXIT:0`。
- 分发指纹：`80c45d79c6392f61`，未改基线。

## 边界（不得夸大）

- 这是观察级轨迹，不是事件定性；T-road 的「没看到接触」不等于「没有接触」。
- T-multi 两段媒体 SHA-256 相同：候选关联只说明副本相似，不能作为跨机位独立证据。
- merge=`insufficient_evidence` 是正确结果：单段外观观察不能确认同一车辆；
  **不给身份/责任结论**。
- 没有多机位 GT；没有准确率/召回率结论。
- T096 原有的 road+rail 混合多视频用例未重跑，不据此把 T096 写成全通过。
