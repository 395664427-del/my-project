# Validation: 场景贯通与可执行计划（026）

**Date**: 2026-11-01 · **Env**: 本机平台 + 真实模型网关

## 1. 已落地

| 任务 | 状态 | 说明 |
|---|---|---|
| T001 场景先探 | ✅ | `core._scene_domain`：deep/ReAct 前读缓存，缺则 probe 并缓存 |
| T002 场景进计划 | ✅ | controller `scene`；`plan_tools(scene=…)`；`plan_recorded` 带 scene |
| T003 场景约束窗口 | ✅ | adapter `scene_policy` 过滤 + `clamp_window`；`honor_window` 执行计划 t0/t1 |
| T004 三轮/重算 | ✅ | 每轮后 `plan_revised`；开放式/时序至少 2 次工具轮（上限 3） |
| T005 plan vs actual | ✅ | `plan_recorded` / `plan_revised` / `plan_executed` 事件，含 planned/actual |
| T006 记忆读取 | ✅ | `_load_memory`：recall + negative_findings，负记忆按索引版本过滤 |
| T007 memory_reuse | ✅ | 覆盖窗口丢弃并记事件；摘要窗口进入计划提示词（不可当证据） |
| T008 probe_scene 工具 | ✅ | ToolSpec/ROLE_TOOLS/运行时/status；真实对话可调用 |
| T009 单测 | ✅ | `tests/unit/test_scene_plan.py` 5 条 |
| T010 真实 deep | ✅ | 见 §2.1 |
| T011 文档 | ✅ | 本文件、README、AGENTS、Runbook §13 |

## 2. 真实网关实测

### 2.1 deep（42.58s 路口，强制 `reasoning=deep`）

**50.4s**，`provider=reasoning`。run 事件：

```
memory_reuse   summaries=8, negative_windows=0, index_version=free_segment_v1
plan_recorded  scene=road_traffic,
               steps=[motion_map 0–42.58, dense_frames 0–42.58]   ← 模型计划
plan_executed  planned=[0, 42.58] actual=[0, 7.75] tool=dense_frames
plan_revised   steps=[motion_map, dense_frames 7.8–20.0]
plan_executed  planned=[7.8, 20.0] actual=[7.8, 15.55] tool=dense_frames
plan_revised   steps=[motion_map, dense_frames 15.6–25, zoom 25–42]
```

- **场景进入计划**：`scene=road_traffic`（不是空串）。
- **计划窗口被执行**：第二次 planned 7.8–20.0，actual 7.8–15.55（被 road_traffic 的 8s 窗口上限钳制，如实记录）。
- **两轮工具**：`min_tool_rounds=2` 使开放式问题走完第二次取证；仍受 3 轮上限。
- **记忆读取**：读到 8 条同视频摘要（未作为证据，只进计划提示词）。

### 2.2 probe_scene（Web 对话）

问「第 1 秒放大看看，这是什么场景？该用哪个场景包？」（铁路 19.29s）：

**28.0s**，`engine=openjiuwen.ReActAgent`，trace：

```
probe_scene            → 6 packs
inspect_video_window   → zoom 0.0–2.0s 12 frames
```

回答给出 `rail_transit`（依据“B 铁路轨道”），并列出
`rail_intrusion / zone_intrusion / flow_stats` 适配、`traffic/road_debris/wrong_way` 不适配；
明确“这是场景判定，不是事件结论；选包仍要你确认”。

## 3. 记忆消融（真实到什么程度）

- 单测：负记忆覆盖 0–5s（索引版本一致）→ 窗口被丢弃；10–12s 的负记忆版本过期 → 不丢弃。
- 真实 deep：`memory_reuse summaries=8`；但库中**没有**负记忆记录，所以真实运行没有发生窗口丢弃。
- **因此"少看/更快/不重复"目前只有单测级证明**，没有真实负记忆集上的消融曲线。这一点必须如实说。

## 4. 质量门

```
ruff check src tests scripts/eval_evidence_loop.py   # All checks passed
pytest tests/unit tests/contract -q                  # 全绿（新增 5 条）
NO_PROXY=127.0.0.1,localhost \
  pytest tests/integration/test_evidence_budget.py \
         tests/integration/test_platform_api.py \
         tests/integration/test_answer_ladder.py -q  # 82 passed
```

## 5. 未完成 / 边界

1. **"少看/更快"没有真实消融**：负记忆为空，只有 fake memory 单测证明丢弃逻辑。
2. **计划窗口被场景上限截断**：road/rail 8s；计划 12.2s 的窗口实际只执行 7.75s，
   这是策略决定，不是 bug，但会让"看全 7.8–20s"落空。
3. **deep 仍然没在 42.58s 里找到 4.333/17.5 的接触**：它 50s 内只看了 0–15.55s，
   且视觉判"无碰撞"。P1 解决的是"计划可执行/可审计"，不是"事件定性正确"。
4. **probe_scene 不自动执行包**：它只给 fit 建议；A3 确认门禁仍在，避免 agent 擅自跑管线。
5. **select_pack 未做写入**：agent 不能把选择持久化到计划；只能在回答里建议。
6. **3 次工具轮**：上限允许 3，但开放式问题当前强制至少 2；第 3 次只在评估仍不足时发生，
   本轮实测只到 2 次。
