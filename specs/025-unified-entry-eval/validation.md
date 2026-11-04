# Validation: 统一入口与取证评测（025）

**Date**: 2026-11-01 · **Env**: 本机平台 + 真实模型网关（`st8tp3ajl…volceapi.com`）

## 1. 已落地

| 任务 | 状态 | 说明 |
|---|---|---|
| T001–T005 入口合并 | ✅ | `core.handle_turn(observe_agent=…)`；A2 的"看画面"问题走 ReAct；失败回退确定性 A2 |
| T006–T009 scan | ✅ | `eyes.scan`（均匀 ≤12 帧）；进场景策略、计划白名单、deep 工具轮 |
| T010 第 4 次拒绝 | ✅ | `tests/integration/test_evidence_budget.py`（真实 HTTP+ReAct，mock 模型） |
| T011–T013 GT 评测 | ✅ | `gt.json` 4 案例 + `scripts/eval_evidence_loop.py`；实测见 §2 |
| T014–T016 posture | ✅ | `eyes.posture`（YOLOX 框几何，`method=bbox_geometry_heuristic`）；`pose` 仍不可用且不在可选工具 |
| T017 Web E2E | ✅ | `/api/agent/chat` 返回 `payload.chat.engine=openjiuwen.ReActAgent` + 工具轨迹 |
| T018–T019 文档 | ✅ | 本文件、README、AGENTS、Runbook §12 |

## 2. 真实网关实测

### 2.1 入口合并（Web `/api/agent/chat`）

问「第 21 秒那辆出租车在干什么？放大看一下。」（视频 42.58s）：

- **32.3s**，`level=A2`，`engine=openjiuwen.ReActAgent`；
- `payload.chat.tool_trace` = `zoom 19.0–23.0s 12 帧`、`dense_frames 20.5–23.0s 12 帧`；
- `evidence_coverage.observed_windows` 两段，声明"未看完整视频"；
- `routing.reason_code=explicit_window`（点名秒数，不再声称"单轮足够"）；
- Web 复用既有 `agent-trace` 折叠块，**未改前端协议**。

普通观察不受影响：问「画面里有哪些人？」（站厅 180s）→ **12.8s**，`engine=vision`，
无 `payload.chat`，仍走确定性 A2。

### 2.2 点名窗口 + 已有任务（事件口径）

问「第 4 秒和第 17 秒的画面里，车辆之间是挨着还是分开？倒回去放大看看。」：

- **50.0s**，`engine=openjiuwen.ReActAgent`；
- 工具：`get_task_events`（3 events）→ `zoom 2.0–6.0s` → `zoom 15.0–19.0s` → `dense_frames 16.8–17.9s`；
- 回答**并列**两种口径：画面"看似分开"，平台测量 evt_001/evt_002 为 **已确认接触**（4.333s / 17.5s，最小间隙 0.0px），并明确"不能用单帧否定测量"。
- 这是本次最重要的质量修正：模型不再只凭视觉否定已有测量。

### 2.3 GT 评测（脚本实测）

`specs/025-unified-entry-eval/gt.json` 4 个案例；指标为窗口命中（±2s）与回答文本命中：

| case | 工具窗口 | window_recall | answer_recall | term_recall | 耗时 |
|---|---|---|---|---|---|
| `road_explicit_4_17` | 3.0–5.0s / 16.0–18.0s / 4.0–4.8s | 100% | 100% | — | 56.0s |
| `road_explicit_21` | 19.0–23.0s / 20.0–23.0s | 100% | 100% | — | 38.0s |
| `rail_explicit_11_13` | 11.0–13.0s / 11.5–12.5s | 100% | 100% | — | 35.8s |
| `road_event_4_17` | 3.0–5.0s / 16.0–18.0s / 3.8–4.8s | 100% | 100% | 100% | 48.2s |

评测 JSON 落在 `var/eval/evidence_loop_*.json`。
更大规模的窗口集见 `gt_20.json`（23 例，覆盖 8 段视频；结果见 027 validation）。

## 3. 第 4 次调用（真实循环）

`tests/integration/test_evidence_budget.py`：本地 mock OpenAI 模型 → 真实
`POST /api/conversations/{id}/messages` → 真实 ReAct 循环 → 真实 mp4 解码 →
第 4 次 `inspect_video_window` 返回 `budget_exceeded`；断言 `agent_steps` 中
4 条工具步骤且含 `budget_exceeded`。通过。

此前只有闭包单测，现在覆盖了 HTTP、SDK 循环、策略、预算与运行记录。

## 4. posture（不再空转）

`eyes.posture` 用 YOLOX person 框的高宽比：

- 铁路 19.29s：`verdict=standing`，`samples=3`，`method=bbox_geometry_heuristic`；
- 路口 42.58s：`verdict=standing`，`samples=8`，同一 method。

**它不是关键点姿态**：`pose` 仍 `available=false`，且不在 `TOOL_NAMES` / 场景可选工具里。
`/api/agent/status` 同时返回 `eyes.pose`（不可用原因）与 `eyes.posture`（可用、方法）。

## 5. 质量门

```
ruff check src tests scripts/eval_evidence_loop.py   # All checks passed
pytest tests/unit    -q                              # 全绿（新增 scan/posture/覆盖/桥接测试）
pytest tests/contract -q                             # 全绿
NO_PROXY=127.0.0.1,localhost \
  pytest tests/integration/test_evidence_budget.py \
         tests/integration/test_platform_api.py \
         tests/integration/test_answer_ladder.py -q  # 82 passed
```

## 6. 未完成 / 边界（必须如实说）

1. **事件级 GT 不是独立人工标注**：`road_event_4_17` 的 gold 来自平台自己已确认的报告
   （evt_001 4.333s / evt_002 17.5s）。它能测"有没有引用已确认测量"，**不能**证明
   "独立事件定性准确率"。真正的事件级 GT 仍需人工标注语料。
2. **视觉与测量仍冲突**：4s/4.33s 的帧上视觉仍说"看似分开"，报告测量说"接触"。
   现在回答会并列并保留测量，但视觉本身看不出接触的物理上限没变。
3. **GT 只有 4 个案例、2 段视频**，且都是"指名窗口"或"已有报告"；开放式发现
   （不给秒数、问"哪里出事了"）还没进 GT。
4. **入口合并没有覆盖全部 A2**：只有命中"第 N 秒/放大/逐帧/倒回/看清…"的问题走 ReAct；
   普通观察、计数、元数据仍走确定性 A2（这是有意为之，避免拖慢演示主路径）。
5. **事件级请求仍走 A3**：问「碰撞发生在第几秒」这样的 analyze 意图会生成计划并要确认；
   本规格没有放开"对话里直接定性事件"（宪法 I/IX 的边界）。
6. **posture 是框几何启发式**：无人、遮挡、俯拍会 `unknown`；不能替代关键点，
   也不能据此判定"摔倒"。
7. **慢**：任务上下文 + 多工具时 50–75s；普通 A2 仍是 12.8s。演示时点名窗口更稳。
8. `pose` 关键点模型仍无权重/许可确认，保持不可用；没有伪造。
