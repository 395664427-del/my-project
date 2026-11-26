# Feature Specification: 场景贯通与可执行计划（Scene Grounding & Executable Plan）

**Feature Branch**: `026-scene-executable-plan`

**Created**: 2026-11-01

**Status**: Draft

**Input**: P0-2「A2/深推理开始前探测场景；domain 传给 plan_tools；eyes_tools.scene_policy 约束 deep 的工具与窗口」；
P1-3「执行 t0/t1、允许 3 次工具轮、每轮后基于证据重算计划、计划 vs 实际写进 trace」；
P1-4「locate/plan 前读同视频摘要与负记忆（校验索引版本），用消融证明少看/更快/不重复」；
P1-5「场景包选择做成只读工具，agent 在取证前选包」。

## 背景

025 合并了「看画面」入口，但深推理的工具计划仍是**场景盲**的：
`plan_tools` 的 prompt 有 `scene` 字段，controller 却永远传 `scene=""`；
计划里的 `t0/t1` 也不执行（adapter 固定 0..duration 再找运动峰值）。
同时长期记忆只有写、没有读，"经验"不进入下一次分析。

## 功能需求

- **FR-001 场景先探**：进入 deep 或 ReAct 取证前，先读 `videos.media_meta_json.scene_probe`；
  没有则用 `scene_guard.probe` 探测并缓存；判定失败按 unknown 放行。
- **FR-002 场景进计划**：`plan_tools` 必须收到 `domain`，计划工具必须经
  `eyes_tools.scene_policy(domain)` 过滤（不允许的工具直接跳过并记 trace）。
- **FR-003 场景约束窗口**：deep 的 `tool_evidence` 窗口必须经 `clamp_window` 钳制；
  `zoom/dense/scan` 的计划 `t0/t1` 在显式给出时**必须执行**，不能总是回到运动峰值。
- **FR-004 三轮与重算**：一次 deep 运行最多 3 次工具轮；每次工具结果后，允许用
  "已看窗口 + 结论摘要"重算剩余计划；计划不可用时回退启发式。
- **FR-005 计划可审计**：run 事件必须记录 `plan_recorded` / `plan_revised`，
  计划步骤与实际执行窗口（planned vs executed）都落 trace。
- **FR-006 记忆读取**：locate/plan 前读同视频 `memory.recall` 与负记忆；负记忆
  必须校验索引版本，过期不得否定当前画面；命中时丢弃对应候选窗口并记 `memory_reuse`。
- **FR-007 记忆注入**：已看窗口/摘要作为"避免重复"的上下文进入计划提示词；
  摘要不可作为证据引用，回答里只能当"此前看过"的线索。
- **FR-008 选包工具**：新增只读 `probe_scene(video_id)`：返回 domain、依据、
  各场景包 `fit` 结果与建议；agent 可在取证前调用；不替代 A3 确认门禁。
- **FR-009 诚实降级**：场景探测失败/记忆不可用/计划非法 → 如实记 degradation，
  保持原有确定性路径。

## 验收标准

- **SC-001**：真实网关 deep 运行（42.58s 路口），`plan_recorded.scene=road_traffic`，
  工具窗口落在计划区间 ±1s，plan vs executed 在 trace 中可查。
- **SC-002**：deep 工具轮最多 3 次；第 4 次不再执行（预算/轮次都拒绝）。
- **SC-003**：单测：fake memory 负记忆覆盖窗口时，候选窗口被丢弃并写 `memory_reuse`；
  索引版本过期时不丢弃。
- **SC-004**：`probe_scene` 在 ReAct 中可调用，返回 rail/road 的 fit；A3 确认门禁不变。
- **SC-005**：`pytest tests/unit tests/contract`、相关 integration 与 `ruff` 全绿。

## 非目标

- 不自动提交 A3 任务；选包仍是建议 + 用户确认。
- 不做在线学习；记忆只用于"别重复看"，不自动改写结论。
- 不改 P0–P6 管线内部阶段。
