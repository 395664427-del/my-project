# 04 · 管线与 Agent 耦合勘察（Pipeline Coupling Recon）

**范围**：`src/panoptes/pipeline/`（26 文件 / ~10.4k 行）、`agent/`（composer / planning / confirmation /
recipes / playbook / reasoning）、`scenario/`（loader / packs / playbooks）、`platform/`（tasks / agent_api /
derive / run_record / artifacts）、`perception/`（19 文件）。
**方法**：只读源码 + 只读本地真实运行产物（`var/tasks/*/run_log.json`、`llm_calls.jsonl`、`ledger.json`）。
未运行管线、未运行测试、未改动任何源文件。
**口径**：所有 `file:line` 以当前工作树为准；查不到的一律写 **NOT FOUND**。

---

## 执行摘要（15 行）

1. **P0–P6 不是工具箱，是一条流水线（conveyor belt）**：唯一驱动者是 `pipeline/orchestrator.py:82 run_analysis()` 里的顺序 Python 调用，没有任何一层声明式 IR 参与阶段调度。
2. **阶段边界只存在于函数返回处**（`RunResult` / 各阶段 `dataclass`），不存在"阶段产物 + 阶段入口"的可寻址单元 —— 因此"只跑 P3 看 12.0–18.0s"在 CLI/API/HTTP 上**完全没有入口**（`cli.py` 无 `--stage/--from/--to`；`grep time_range src/panoptes/pipeline/` = NOT FOUND）。
3. **Recipe DAG 是装饰**：`agent/recipes/builtin.py` 声明了 6 个 Recipe，`recipes/runtime.py:200` 按 `use` 名找 handler，但 `signal.free.l0 / detector.candidates / vlm.review / cv.measure` **一个 handler 都没注册**（全文搜索无命中）。A3 确认时执行的不是 Recipe，而是 `mode=analyze` 的整条 CLI 子进程（`platform/agent_api.py:836-847`）。
4. **Playbook IR 也不是阶段驱动**：`skill.traffic` 是**一个不透明节点**，handler 直接调 `orchestrator.run_analysis`（`capabilities/node_adapters.py:681`）；P0–P6 只是 `substeps` 文案（`scenario/playbooks/schema.py:112-125,147-148`）。
5. **声明与可执行不一致**：节点目录注册 **16** 个类型，真正有 handler 的只有 **11** 个；`l0.motion / detect.objects / measure.gap / agent.inspect_window / human.confirm` 声明了但**不可执行**（`agent.inspect_window` 甚至标了 `cost=token, deterministic=False`）。
6. **Agent 能进管线的窗口只有一个，而且是被阉割的**：P2 的 `decision_hook` 只允许在每个候选的 `allowed_decisions` 里三选一（`p2_focus.py:171-196`），不能选窗口/fps/ROI/提示词。
7. **反过来 Agent 侧另有一套独立取证栈**（`agent/eyes.py` + `agent_runtime._make_tools`），它绕开 `perception/engine`，用 `bbox_gap` 启发式和 YOLOX COCO 6 类自建"检测/测量"（`agent_runtime.py:455-493`）—— 与 P4 的真实测量是**两套实现**。
8. **数据契约大体可序列化**（`Event`/`Measurement`/`VideoProfile`/`AnalysisPlan` 都是 pydantic），但**中间态没落盘**：`run_log.json` 手写字段并截断 `text[:200]`（`orchestrator.py:975-983`），阶段不能从磁盘恢复。
9. **成本画像被错认**：42.58s 视频 **86%** 墙钟花在 P3∥P4 本地计算（0 token），P1/P2 在缓存命中时只要 1–14s；"5 次调用"是**冷跑单例**，后续重跑 28–29 次命中缓存、真实付费调用只有 1 次（`var/tasks/task_0a735f…/llm_calls.jsonl`）。
10. **长视频成本是二次爆炸**：468s 视频实测 137–248 次真实调用、328k–604k 输入 token、879–1246s（`var/tasks/task_0773cc…`、`task_3b814a…`）。
11. **平台侧把阶段顺序写死成五张表**（`platform/derive.py:17-23,30-32,36,44-49`），任何"按需阶段"都会先撞这里。
12. **确认令牌绑定的是 steps 指纹**（`agent/confirmation.py:34-55`）：agent 动态改流程 ⇒ 计划哈希变化 ⇒ 旧令牌作废，这与"agent 自己决定下一步"直接冲突。
13. **宪法 VII 是当前架构的护城河也是枷锁**：`.specify/memory/constitution.md:85-93` 要求领域差异只进 pack、P0–P6 骨架永不重写 —— 反过来也意味着"骨架"被当作不可拆的整体。
14. **已经可当工具用的确定性能力只有 6 个半**（`detect_window / measure_gap_window / inspect_video_window / probe_scene / read_frame_text / list_scenario_packs` + eyes 子工具），全部只覆盖"看窗口"，没有一个能"跑一段测量并写回事件"。
15. **结论**：解耦的正确切口不是"把 22 个节点连起来"，而是**给每个阶段一个可寻址入口 + 可落盘输出 + 一个工具名**；见文末 TOP 10。

---

## 0. 证据分级与诚实声明

| 级别 | 含义 | 本报告用法 |
|---|---|---|
| **C**（code） | 直接读源码得到的结构事实 | 全部 file:line |
| **D**（docs） | 仓库文档记录的**单样本**实测 | 标 `[D]`，附文档行号 |
| **A**（artifact） | 本地 `var/tasks/` 真实运行产物（同一台机器、同一网关） | 标 `[A]`，附路径；**仍是单机样本，不是统计显著结论** |
| **NOT FOUND** | 代码/文档中确实不存在 | 显式标注，不做推断 |

- 本仓库自身禁止把单样本说成召回率/准确率结论（`AGENTS.md`、宪法 V）。本报告遵守同一纪律：所有时间数字都是**单次或单机若干次**观测。
- `var/` 目录在新克隆中可能不存在（运行产物），因此 `[A]` 类证据**不可作为 CI 断言**，只作为"系统真的这么跑"的旁证。

---

## 1. STAGE MAP

### 1.1 碰撞主链（`analysis_mode` = 默认 collision）

| 阶段 | 名称 | 函数 / file:line | 输入 | 输出产物 | 模型调用 | 确定性 | 典型墙钟 |
|---|---|---|---|---|---|---|---|
| **P0** | 素材体检 + 策略 | `p0_profile.build` `pipeline/p0_profile.py:18`；`make_plan` `:104`；`_route_scene` `:49` | `video_path`, `RunConfig`, `ScenarioPack` | `VideoProfile` + `AnalysisPlan`（pydantic，`models/profile.py:12,66`）+ `SceneProfile` | **0**（ffprobe + 低分辨率光流） | ✅ | **3.5s** `[D]` `docs/general-video-agent/HANDOFF-2026-10-31.md:191`（`stage_durations_s` 不含 P0：`orchestrator.py` 只在 P1 起调 `stats.register_stage`） |
| **P1** | 广域初筛（L0 + 滑窗 + 对照窗） | `p1_sweep.run` `pipeline/p1_sweep.py:200`；`run_l0` `:89`；`_calibrate_controls` `:658`；`_second_pass` `:344` | profile, plan, cfg, pack, registry, client, cache, ledger | `SweepResult`（dataclass `:47`）→ `Window[]` + `Candidate[]` + `ControlWindowResult` | 每窗 1 次视觉（`v-sweep@1.0`）+ 强制 2 阴性 + 1 阳性对照（`p1_sweep.py:658-745`） | ❌（模型判读） | 0.9s 全缓存 / 313s 冷跑 `[A][D]` |
| **P2** | 聚焦审问 + Gap 触发器 | `p2_focus.run` `pipeline/p2_focus.py:199`；`evaluate_triggers` `:65`；`allowed_decisions` `:171`；`agent_stage.decide_p2` `pipeline/agent_stage.py:168` | `Candidate[]` | `FocusResult`（`:37`），每候选 `decision/trigger/target_level` | 每候选 1 次视觉（`v-gap@1.1`）+ **1 次 agent 批量裁决**（`agent_stage.py:298`，计入 ledger `agent_stage.py:304`） | ❌ | **14s** `[D]`；实测 6.8–109s `[A]` |
| **P3** | 连续性校验（叙事档） | `p3_continuity.run` `pipeline/p3_continuity.py:84`；`_plan_fps` `:74` | `focus.escalate` | `ContinuityResult`（`:59`）+ `ContinuityCase`（`:30`） | 每候选 1 次视觉（`v-track@1.1`，**强模型** `llm/routing.py:44`） | ❌ | 与 P4 并行，合计 **7m17s** `[D]`；实测 141–437s `[A]` |
| **P4** | 定量验证（L4 测量） | `p4_measure.run` `pipeline/p4_measure.py:88`；`_run_legacy` `:247`；`perception.engine.analyze_candidates` `perception/engine.py:72` | `focus.escalate` | `MeasureResult`（`:58`）+ `Measurement`（`models/evidence.py:176`）+ `PerceptionRun` | **0 token**（YOLOX/D-FINE ONNX + 跟踪 + 几何/接触） | ✅ | 同上（P3∥P4 同一计时器） |
| **P5** | 事件定型 + 证据帧 + ROI 裁决 | `p5_annotate.solidify` `pipeline/p5_annotate.py:214`；`_build_event` `:248`；`evidence_frames` `:112`；`adjudicate.run` `pipeline/adjudicate.py:61` | focus + continuity + measure | `SolidifyResult`（`:100`）→ `Event[]`（`models/event.py:87`） | ROI 裁决 top-K 视觉调用（`adjudicate.py:162`，≤5） | 部分（定型规则确定；裁决是模型） | **44s** `[D]`；实测 5.6–114s `[A]` |
| **P5_render** | 标注视频 + contact sheet | `render_annotated_video` `:498`；`render_contact_sheet` `:693` | events + box tracks | `video_annotated.mp4` / `contact_sheet.jpg` | 0 | ✅ | **8.2s** `[D]`；实测 3.5–72.7s `[A]` |
| **P6** | 六章报告 + 落盘 | `orchestrator._build_report`（`orchestrator.py:390` 调用）+ `p6_report.render_markdown` `pipeline/p6_report.py:531`；`render_html` `:1197`；落盘 `orchestrator._write_outputs:914` | 全部阶段产物 | `report.md/html` + `report.{zh,en}.md/html`、`events.json`、`run_log.json`、`player_package.json`、`perception.json` | 0 | ✅ | **0.0s** `[D]`；实测 0.001–0.085s `[A]` |

六章固定为：执行摘要 / 事件时间线 / 逐事件证据链 / 已知局限 / 参数与成本 / 人工复核建议
（`models/report.py:17-24`，`p6_report.py:609,724,748,1042,1097,1160`）。

**P3∥P4 的真实并行**：`orchestrator.py:281-290` 用 `ThreadPoolExecutor(max_workers=2)` 同时提交
`p3_continuity.run`（网络）与 `p4_measure.run`（本地 CPU）—— 注释明写这是 FR-026 要求
（`orchestrator.py:277-280`）。

### 1.2 快速链路（hazard：road_debris / wrong_way）

`orchestrator.run_analysis:110-120` 在 `pack.analysis_mode == "hazard"` 时整条分支改道。

| 阶段 | 函数 / file:line | 输入 | 输出 | 模型调用 | 确定性 |
|---|---|---|---|---|---|
| P0 | 同上 `p0_profile.build`（`hazard_pipeline.py:317`） | video, cfg, pack | profile/plan（`plan.stages` 被改写为 `["P0","L0","L1","P2","P6"]` `:328`） | 0 | ✅ |
| **L0** | `p1_sweep.run_l0`（`hazard_pipeline.py:355`） | video | `FreeSignalResult` | 0 | ✅ |
| **L1** | `smallmodel.analyze_hazards`（`hazard_pipeline.py:388`） | video, profile, pack | `SmallModelResult` + 候选 | 0 token（YOLOX ONNX + MOG2/亮斑） | ✅ |
| **P2** | `hazard_review.review_candidate`（`hazard_pipeline.py:423` → `hazard_review.py:141`） | 每候选 | `HazardReview` | 每候选 1 次视觉（≤900 tok） | ❌ |
| **P6** | 六章报告（`hazard_pipeline.py` 后半） | — | report.* | 0 | ✅ |

无 P1/P3/P4/P5（`derive.py:103-105` 专门为它画了另一张阶段表）。

### 1.3 台账管线 A：交通流统计（`analysis_mode="statistics"`）

`pipeline/stats_pipeline.py:222 run_statistics()`。**主线零 token**（`stats_pipeline.py:21`）。

| 阶段（进度名） | 函数 / file:line | 输入 | 输出 | 模型调用 | 确定性 |
|---|---|---|---|---|---|
| `scan` | 逐帧 `cap.grab()` + 2fps 抽帧 + `detector.detect_tiled(grid=3)` + 双 `MultiObjectTracker` `stats_pipeline.py:279-300` | video, `StatisticsSpec` | 轨迹 + 样本帧 | **0** | ✅ |
| `ledger` | `perception.stats.build_ledger` / `summary_of` `stats_pipeline.py:317-326` | `TrackInput[]` | `LedgerRow[]` + summary | 0 | ✅ |
| `crops` | 逐车截图 `stats_pipeline.py:346-366` | 轨迹 | `frames/*.jpg` | 0 | ✅ |
| `report` | `render_report` `stats_pipeline.py:102` | rows | `report.md/html` | 0 | ✅ |
| `hud` | `render_stats_video` `pipeline/render_stats_video.py:104` | rows + 采样帧 | `video_annotated.mp4` | 0 | ✅ |
| （可选）裁决 | `agent/stats_adjudication.py`（`adjudicator` 注入点 `stats_pipeline.py:329`） | rows/tracks | 合并/否决 | 有界视觉调用 | ❌ |

参数来源：`scenario/packs/flow_stats.py:19-32`（`sample_fps=2.0`、`tiled_grid=3`、`min_stop_s=3.0`…）。

### 1.4 台账管线 B：区域/铁路监测（`analysis_mode="monitoring"`）

`pipeline/zone_pipeline.py:283 run_zone_monitoring()`。与 stats 同构，阶段名相同。

| 阶段 | 函数 / file:line | 输入 | 输出 | 模型调用 |
|---|---|---|---|---|
| `scan` | 2fps + `detect_tiled(grid=6)` + 跟踪 + MOG2 `zone_pipeline.py:347-391` | video, zones, `ZoneIntrusionSpec` | 轨迹 | 0 |
| `ledger` | `perception.zone.events_from_track` / `point_in_zone` `zone_pipeline.py:24`；`perception/stitch.py` 两遍后处理 `:423` | 轨迹 | 事件 + 滞留 | 0 |
| （列车信号） | `signals/train_presence.propose_intervals` `zone_pipeline.py:27` | 帧差 | 候选区间 | 0 |
| （裁决） | `agent/zone_adjudication.adjudicate_intervals` `:80`，`timeout_s=60` | 区间 + 帧 | 三态 verdict | 区间数 × 1（**必须 fast 模型**） |
| `crops` | 裁剪+全景成对 `zone_pipeline.py:482-514` | 事件 | `frames/` | 0 |
| `report` | `render_zone_report` `zone_pipeline.py:162` | 事件 | 双语巡检记录 | 0 |
| `hud` | `render_zone_video` `pipeline/render_zone_video.py:29`（2fps×12 帧→24fps） | 事件 | mp4 | 0 |

参数：`scenario/packs/zone_intrusion.py:18`（`ZONE = ZoneIntrusionSpec()`）、
`rail_intrusion.py:66`（`min_dwell_s=1.0`、只测 person）。

### 1.5 并行分析（superpod：视频片段 / 卫星瓦片 / 帧）

`agent/superpod/run.py:41 PIPELINE_STAGES = ("l0","scan","focus","verify","merge","report")`。

| 阶段 | 实现 / file:line | 输入 | 输出 | 模型调用 | 确定性 |
|---|---|---|---|---|---|
| `l0` | `workers/l0.py`，`run.py:229-235` | 全片 | 覆盖 + 突变 | **0** | ✅ |
| `scan` | `workers/segment.py`（**默认 15s/1fps/±1s 重叠**，`plan.py:21-25`） | 片段 | 观察 | 每片段 1 次（可关 `--no-vision`） | 部分 |
| `focus` | `workers/window.py`（`superpod.window@1.0.0`） | 候选窗 | 细看 | 每窗 1 次 | ❌ |
| `verify` | `workers/frame_verify.py`（`superpod.frame_verify@1.0.0`，仅 `granularity=frame` 且必须带子问题/ROI/触发器，`plan.py:149-152`） | 帧 | 逐帧核验 | 每帧 1 次 | ❌ |
| `merge` | `merge.py`；`run.py:317-322` | 全部结果 | 冲突并列 + 覆盖 | 0 | ✅ |
| `report` | `summary`（`run.py`） | claims/coverage | 摘要 | 0 | ✅ |

### 1.6 可并行性一览

| 阶段 | 现状 | 并行粒度 | 备注 |
|---|---|---|---|
| P1 窗口 | ✅ 已并发 | `map_concurrent(specs, concurrency=cfg.concurrency)` `p1_sweep.py:270`，默认 3（`config.py:34`） | 对照窗走同一 `run_window`，串行（`:683-745`） |
| P2 候选 | ✅ 已并发 | `p2_focus.py:242` | agent 裁决是**一次批量**调用，不是逐候选 |
| **P3 ∥ P4** | ✅ 已并行 | 线程池 2（`orchestrator.py:281`） | 唯一跨阶段并行 |
| P3 内部 | ✅ 并发 | `map_concurrent(candidates, …)` `p3_continuity.py:134` | — |
| P4 内部 | ❌ 串行 | `for` 循环（`p4_measure.py:281`、`perception/engine.py:147`） | 本地 CPU，已是墙钟大头 |
| P5 裁决 | ❌ 串行 | `for event in ranked:` `adjudicate.py:92` | top-K ≤5 |
| stats / zone HUD 渲染 | ❌ 串行 | 采样帧逐帧画（`render_stats_video.py:163`） | 固定成本 |
| superpod | ✅ 池化并行 | `pools.submit` / `scheduler.run`（`run.py:245,294,626`） | 1/2/4/8 线程实测见 §6 |
| L0 → 首次模型调用 | **强制串行** | `p1_sweep.py:211-218` + `RuntimeError` if 覆盖不全 | 宪法 Principle II |

---

## 2. ORCHESTRATION REALITY（谁真正驱动 P0→P6）

### 2.1 三层"看起来在编排"的东西

| 层 | 文件 | 是否驱动 P0–P6 | 证据 |
|---|---|---|---|
| **Python 函数序列**（真） | `pipeline/orchestrator.py:82` | ✅ **是唯一驱动者** | P0→P1→P2→P3∥P4→P5→P5_render→P6，线性写在 `run_analysis` 里 |
| Recipe DAG | `agent/recipes/builtin.py:43`、`recipes/runtime.py:152` | ❌ 否 | `runtime.execute` 只做 `handlers.get(step.use)`（`:200`）；`signal.free.l0 / detector.candidates / vlm.review / cv.measure` **无任何 handler 注册**（全仓 grep 仅出现在 `builtin.py` 与 `planning._generic_steps`） |
| Playbook IR（PackFlow@1） | `scenario/playbooks/schema.py:175`、`agent/playbook/execute.py:578` | ❌ 否（对 P0–P6 而言） | 外层只有 `input → scope → skill.* → evidence → claim → report`（`scenario/playbooks/builtin/traffic.yaml:66-186`）；`skill.traffic` handler 直接调 `orchestrator.run_analysis`（`capabilities/node_adapters.py:681`） |

**结论**：三套编排语言里，只有第一套有执行体；另两套是**声明 + 画布 + 校验**（Recipe 给前端画流程、给 A3 计划显示步骤；Playbook 给 harness 用自然语言改图）。

### 2.2 真实调用链（平台入口 → 管线）

```
POST /api/agent/chat                       platform/agent_api.py:232
  └─ mode=statistics  → repo.create_task + runner.submit   :415-475
  └─ mode=monitoring  → 同上（zones 必填/默认）             :476-543
  └─ mode=superpod    → 同上                               :335-414
  └─ 其它 → core.handle_turn(...)                          :583-702
              └─ A3 计划（无副作用）                       agent/planning.py:347 plan_for
                   └─ POST /api/agent/plans/{id}/confirm    platform/agent_api.py:716
                        └─ submit_task(mode="analyze")      :836-847
                             └─ tasks._execute              platform/tasks.py:134
                                  └─ 子进程 panoptes.cli analyze   tasks.py:190-205
                                       └─ cli.py:475 run_analysis
                                            └─ orchestrator.py:82  ← 真正的 P0–P6
```

关键事实：
- **执行单元是整个 CLI 子命令**，不是步骤。`tasks.py:190-317` 只有五个分支：`analyze / superpod / statistics / monitoring / scan`。
- 平台**看不到阶段内部**，只能读引擎写的 JSONL 进度（`pipeline/progress.py:19`）与 `run_log.json`。
- `POST /api/agent/plans/{id}/confirm` 的返回值里 `plan.steps` 来自 Recipe（`planning.py:275-286`），但实际执行的是 `mode=analyze` 整条链 —— **计划里的步骤不产生执行**。

### 2.3 能不能"只跑 P3 看 12.0–18.0s"？

| 通道 | 支持? | 证据 |
|---|---|---|
| CLI | ❌ | `cli.py:43-96` 的 `analyze` 参数无 `--stage/--from/--to/--window`；`grep -n "add_argument" cli.py \| grep -i stage` = NOT FOUND |
| HTTP API | ❌ | 全站 `@app.*("/api/...")` 中无 stage/window 执行端点（只有只读 `/api/videos/{id}/segments`，`agent_api.py:2170`） |
| 任务队列 | ❌ | `tasks.py:191` 只认 `mode`，无 `stages` 字段 |
| Playbook IR | ❌ | `time.scope` 节点会算出 `window.t0/t1`（`node_adapters.py:784-791`），但 `handle_skill` 的 `_SKILL_PARAM_ALLOWLIST`（`:805-815`）**不含 t0/t1**，窗口被丢弃 |
| Python 函数 | ⚠️ 勉强可以 | `p3_continuity.run(video_path, profile, plan, candidates, cfg, pack, registry, client, cache, ledger)` `p3_continuity.py:84` 的 `candidates` 是入参 —— 手搓一个 `Candidate(t_start=12.0,t_end=18.0)` 就能跑。但要先构造 6 个基础设施对象（`cfg/pack/registry/client/cache/ledger`），且 `VideoProfile` 必须由 `p0_profile.build` 产出 |
| Agent 工具 | ❌ | `_make_tools`（`agent_runtime.py:206`）没有 P3/P4 工具；`measure_candidate` 只有 spec（`harness/specs.py:418`），从未注册 |

**唯一存在的"部分执行"**：`panoptes scan`（`pipeline/scan.py:45`）= P0 + L0，零 token，
产物只有 `player_package.json`；以及一批**减法开关**（`--no-l0`、`--no-dedup`、
`drop_continuity`、`perception=off`、`roi_adjudication=off`、`agent_decisions=off`，
`config.py:88-129`）—— 只有"少跑"，没有"只跑哪一段"。

### 2.4 要把每个阶段变成 agent 可调用工具，缺什么

| 缺口 | 现状 | 需要的东西 |
|---|---|---|
| ① **阶段入口签名** | 每个 `run()` 都要 6–10 个参数，其中 4–6 个是基础设施对象（`cfg/pack/registry/client/cache/ledger`） | 一个 `StageContext`（video_id/profile/plan/pack/预算）持有基础设施；阶段只接 `(ctx, scope, params)` |
| ② **时间范围传递** | 管线从视频长度自己算窗口（`p0_profile.window_starts:162`），外部给不进 | `AnalysisPlan.range_s` + 各阶段 `window_starts` 裁剪 + CLI/API 透传 |
| ③ **产物可寻址** | 阶段返回 dataclass，落盘只在整跑结束（`orchestrator._write_outputs:914`） | 每阶段写 `stage/<name>.json`（schema + 版本）并返回 artifact key |
| ④ **可恢复** | 无 checkpoint；重跑=重算（P3P4 占 **86%** 墙钟） | 按 `(video_hash, window, fps, prompt_version, model)` 缓存**测量结果**（现有 `ResultCache` 只缓存模型文本，`window_call.py:80-92`） |
| ⑤ **工具契约** | `capabilities/nodes.py` 有端口/成本/失败语义，但 5 个工具型节点无 handler | 给 `l0.motion/detect.objects/measure.gap/agent.inspect_window` 真实现，或在 `catalog.py` 里剔除 |
| ⑥ **预算归属** | `BudgetLedger` 只按调用计数，阶段级成本靠 `run_log` 事后归因 | 每次工具调用前 `ledger.can_afford()` + 返回 `cost` 字段（现有 `recipes/runtime.py:55-79` 已有范式） |

---

## 3. DATA CONTRACTS（阶段之间传的是什么）

### 3.1 逐阶段输入/输出对象

| 边 | 对象 | 类型 | 定义处 | 可 JSON 序列化? |
|---|---|---|---|---|
| P0 → P1..P6 | `VideoProfile` | pydantic `BaseModel(extra="forbid")` | `models/profile.py:12` | ✅ `model_dump(mode="json")` |
| P0 → P1..P6 | `AnalysisPlan` | pydantic | `models/profile.py:66` | ✅ |
| P0 → P4 | `SceneProfile` | pydantic | `models/scene.py`（被 `AnalysisPlan.scene_profile` 持有 `profile.py:96`） | ✅ |
| P1 → P2 | `SweepResult` | **dataclass** | `p1_sweep.py:47` | ⚠️ 部分（字段是 pydantic 对象，但容器本身无 dump；`run_log` 手写映射 `orchestrator.py:958-988`） |
| P1 → P2 | `Window` / `Candidate` | pydantic | `models/candidate.py:128,175` | ✅ |
| P1 → P2 | `FreeSignalResult` | pydantic | `models/signal.py` | ✅ |
| P1 → P2 | `ControlWindowResult` | pydantic | `models/candidate.py:212` | ✅ |
| P2 → P3/P4 | `Candidate`（带 `decision/trigger/target_level`） | pydantic | `models/candidate.py:175` | ✅ |
| P2 → P5（经 orchestrator） | `FocusResult` | **dataclass** | `p2_focus.py:37` | ⚠️ |
| P3 → P5 | `ContinuityResult` / `ContinuityCase` | **dataclass** | `p3_continuity.py:59,30` | ⚠️（`entities` 是 `list[dict]`，可序列化） |
| P4 → P5 | `MeasureResult` / `MeasureOutcome` | **dataclass** | `p4_measure.py:58,29` | ⚠️ |
| P4 → P5/P6 | `Measurement` | pydantic | `models/evidence.py:176` | ✅ |
| P4 → P5 | `BoxTrack` | **dataclass** | `p5_annotate.py:52` | ⚠️ |
| P4 → 落盘 | `PerceptionRun` → `perception.json` | pydantic（`record_measurement`） | `perception/engine.py:467`、`perception_artifact.py:32-47` | ✅ `model_dump(mode="json", by_alias=True)` |
| P5 → P6 | `SolidifyResult` / `Event` | dataclass + pydantic | `p5_annotate.py:100`、`models/event.py:87` | Event ✅ |
| P5 → P6 | `AdjudicationResult` | dataclass | `adjudicate.py:24` | ⚠️（有 `payload()` `:42`） |
| P6 → 消费方 | `Report` | pydantic | `models/report.py:64` | ✅ |

**统一结论**：**叶子对象是 pydantic（可序列化、可跨进程），容器是 dataclass（无 schema、无版本）**。
因此"把 P3 单独跑在另一个进程/下一轮"在技术上可行，但**没有现成的中间件**把 dataclass 容器搬过去。

### 3.2 落盘点（可复用来做阶段断点的地方）

| 产物 | 写入处 | 内容 | 能否恢复阶段 |
|---|---|---|---|
| `run_log.json` | `orchestrator.py:946-1035` | video/plan/l0/windows/control/measure/agent/stats | ⚠️ `windows[].text` 被截断成 200 字符（`:980`）；`measure` 只留摘要 |
| `player_package.json` | `player_package.py:95-160`（`build`）；`write:165` | **windows / candidates / measurements / perception / events / layers** 全量 | ✅ **最接近阶段快照的东西**，但只在整跑结束时写一次 |
| `perception.json` | `perception_artifact.py:15-48` | 完整轨迹/测量序列（`record_measurement`） | ✅（P4→P5 的输入可重建） |
| `events.json` | `orchestrator.py:933-944` | `Event` v3 全量 | ✅ |
| `report.*` / `report.{zh,en}.*` | `orchestrator.py:418-451` | 六章 Markdown/HTML | — |
| `llm_calls.jsonl` | `window_call.py:98-205`（`log_call`） | 逐笔调用（stage/model/prompt_version/tokens/latency/cached） | ✅ 成本归因唯一事实源 |
| progress JSONL | `pipeline/progress.py:19-33` | `{stage,state,ts,note,facts,decision}` | ✅ 平台阶段条唯一事实源 |

**NOT FOUND**：任何 `stage_*.json` / `checkpoint` / `resume` 语义。`grep -rn "resume\|checkpoint" src/panoptes/pipeline/` = NOT FOUND（`checkpoint` 只在 playbook/recipes 里表示人工确认）。

### 3.3 跨进程/跨轮的可达性判定

| 场景 | 可行? | 原因 |
|---|---|---|
| 阶段在**另一个进程**跑 | ✅ 技术可行 | 输入是 pydantic/dataclass 值对象 + 视频路径；无进程内单例依赖（`ResultCache` 是文件缓存 `llm/cache.py`） |
| 阶段在**下一轮对话**跑 | ❌ 现状不可 | 中间态没有持久化契约；`var/tasks/<task>/` 的产物是"整跑结果"而非"阶段可续"；`player_package.json` 能读回数据但没有"从它继续跑 P5"的入口 |
| 阶段跨**租户/跨机器** | ❌ | `MediaSecret`/凭证只在运行时内存（宪法 VIII），`cfg` 不可序列化（`RunConfig` 是 dataclass，含 `Path` 与 dict） |

---

## 4. AGENT ↔ PIPELINE 接口（双向枚举）

### 4.1 Agent / 编排层 → 管线与感知（每一个调用点）

| # | 调用方 | 被调用 | 决策内容 | 谁做决策 |
|---|---|---|---|---|
| 1 | `platform/agent_api.py:716` confirm | `submit_task(mode="analyze")` `:836-847` | 跑哪条链、哪个 pack、什么 concern | **agent/用户确认**（但只能选"整条链"） |
| 2 | `platform/agent_api.py:415/476` | `repo.create_task(mode=statistics/monitoring)` | 显式模式直接执行 | **用户模式选择** |
| 3 | `agent/scene_guard.probe` `:122` | `client.call_vision`（2–3 帧闭集问题） | 场景 → 包适配 | **模型**（判定失败一律放行 `:743,787-790`） |
| 4 | `pipeline/orchestrator.py:241` | `agent_stage.decide_p2` | 每候选 escalate/near_miss/reject | **模型**，但被 `allowed_decisions` 硬约束（`p2_focus.py:171`） |
| 5 | `agent/runtime` `_make_tools` `agent_runtime.py:206` | `eyes_tools.inspect_window` → `eyes.run` | 看哪段、用什么看法 | **模型**（3 次/轮、窗口被场景上限钳制 `eyes_tools.py:61-100`） |
| 6 | 同上 `:396` | `smallmodel.detector.YoloXDetector` + 手写遍历 | 检测哪个窗口 | 模型选窗口；阈值硬编码 `0.25`（`agent_runtime.py:392`） |
| 7 | 同上 `:443` | `perception.geometry.bbox_gap` + 8 帧 | 哪两个目标、间隙多少 | 模型选窗口；**配对规则硬编码**（取全窗口最小 gap，`:462-474`） |
| 8 | 同上 `:496` | `scene_guard` + `scenario.loader.available/load` | 推荐哪个包 | 模型调用；**决策权仍在人**（`:554-556`） |
| 9 | 同上 `:563` | 单帧 + `call_vision` | 读哪一帧的文字 | 模型 |
| 10 | `agent/reasoning/adapters.LLMVisionAdapter` `:61` | `media.frames.extract` + `client.call_vision` `:117` | 深推理的观察窗口 | **控制器**（`locate` 决定窗口，`controller.py:187-204`） |
| 11 | 同上 `tool_evidence` `:151` | `agent/eyes.py`（motion_map→zoom） | 峰值附近取证据 | **控制器 + 硬编码策略** |
| 12 | `capabilities/node_adapters.handle_skill:681` | `orchestrator.run_analysis` | 整条链 | 调用方（playbook 节点参数白名单） |
| 13 | `agent/zone_adjudication.adjudicate_intervals:80` | 注入的 `judge`（CLI 侧 `cli.py:654-658`） | 每个信号区间的列车三态 | **模型**（60s 显式超时，超时 → `unreviewed`） |
| 14 | `agent/stats_adjudication` | 视觉调用（可选，平台未接线） | 台账合并/否决 | **模型** |

### 4.2 管线 → 模型（每一个模型调用点）

| # | 位置 | 阶段/档 | 提示词版本 | 决策（窗口/fps/宽度/帧数/阈值）由谁定 |
|---|---|---|---|---|
| 1 | `window_call.py:150`（被 P1 `p1_sweep.py:263`、P2 `p2_focus.py:238`、P3 `p3_continuity.py:129`、对照窗 `p1_sweep.py:688,717` 共用） | P1/P2/P3 | `v-sweep@1.0` / `v-gap@1.1` / `v-track@1.1`（`scenario/packs/traffic.py:402-407`） | **管线**：窗口=P0 分档（`p0_profile.py:110-124`）；fps/宽度=P2 取自 pack thresholds（`p2_focus.py:219-220`）；P3 fps=P3 自己按帧数封顶倒推（`p3_continuity.py:74-81,102-109`）；`≤45 帧 / ≤640px / q72` 硬编码在 `config.py:14-16` |
| 2 | `adjudicate.py:162` | P5 ROI | `v-adjudicate@1.0`（`adjudicate.py:154`） | **管线**：top-K=5（`config.py:63`）；裁片=接触前/时/后+全景（`adjudicate.py:5-6`） |
| 3 | `hazard_review.py:141` | hazard P2 | `v-hazard`（`hazard_review.py:93` 取最新版） | **管线**：候选全部送审，受 ledger 限（`hazard_pipeline.py:410-414`） |
| 4 | `agent_stage.py:298` | P2 agent | `prompt_version="v-gap"`（`:292`，**注意：agent 的提示词版本号沿用了视觉提示词的编号**） | **模型**：在允许集合内三选一 |
| 5 | `cli.py:658`（`panoptes zone --adjudicate` 注入 judge）→ `zone_adjudication.py:119` | 监测裁决 | `rail.train_presence@2.0`（`packs/train_verdict.py:22-23`） | **管线**：区间来自免费信号，超时 60s |
| 6 | `superpod/workers/window.py`（`superpod.window@1.0.0`）、`frame_verify.py`（`@1.0.0`） | superpod | 固定常量 | **计划**：粗扫 15s/1fps（`plan.py:21-25`），窗口细看 **4.0s / 12 帧 @4fps**（`plan.py:23-24,193-199`） |
| 7 | `agent/agent_runtime.py:340`、`:607` | 对话 ReAct | 无版本号（提示词在 `eyes.describe` 里拼） | **模型**（工具参数） |
| 8 | `agent/core.py:347,399` | A2 观察/精看 | 无 `prompt_version` 记录 | **core 硬编码**（`_a2_frame_plan` `core.py:219`） |
| 9 | `agent/reasoning/adapters.py:117` | 深推理 | 无版本号 | **控制器**（预算：`reasoning/budget.py`） |

### 4.3 硬编码清单（改"agent 决定看什么"会先撞到的东西）

| 项 | 值 | 位置 | 是否可被 pack 覆盖 |
|---|---|---|---|
| 单次调用帧数上限 | 45 | `config.py:14` | ❌ |
| 帧宽 | 640 | `config.py:15` | ❌（例外：P2 focus 从 pack thresholds 取 `focus_width`，`p2_focus.py:220`） |
| JPEG 质量 | 72 | `config.py:16` | ❌ |
| 并发 | 3 | `config.py:34` | ❌（CLI `--concurrency`） |
| 调用预算 | 40/min，短片下限 30 | `config.py:19,30` | ❌（CLI 可调） |
| 单次调用超时 | 240s | `config.py:38` | ❌ |
| L0 工作宽度 | 320px | `p1_sweep.py:42` | ❌ |
| 窗口/步长/fps | 5s/2s/10fps（长短档现已统一） | `packs/traffic.py:414-424` | ✅ pack |
| P2 focus fps/宽度 | 13 / 704 | `packs/traffic.py:428-429` | ✅ pack |
| P3 pad/fps/帧上限 | 12s / 8fps / 90（≤60s 片升到 12fps/160） | `packs/traffic.py:431-433` + `p3_continuity.py:107-109` | ✅ pack（但 ≤60s 的加密度是代码） |
| 升档判据 | 10 类 GapTrigger → 目标档 | `models/candidate.py:114-125` | ❌（代码） |
| 允许裁决集合 | escalate/near_miss/reject 白名单 | `p2_focus.py:171-196` | ❌ |
| ROI top-K | 5 | `config.py:63` | ✅ pack（`traffic.py:394`） |
| 场景窗口上限 | road/rail 8s、室内 12s | `eyes_tools.py:61-100` | ❌ |
| 取证次数 | ≤3 次/轮、≤12 帧/次 | `agent_runtime.py:277`、`eyes.py:119` | ❌ |
| superpod 片段/帧率 | 15s / 1fps / ±1s | `superpod/plan.py:21-25` | ❌（CLI 参数） |
| 统计采样 | 2fps / 3×3 切片 | `packs/flow_stats.py:19-22` | ✅ pack |
| 监测采样 | 2fps / 6×6 切片 | `packs/zone_intrusion.py:18`（`ZoneIntrusionSpec` 默认） | ✅ pack |

**关键判断**：**"看哪里"的粗粒度由 P0/pack 决定，细粒度由 P2/P3 内部循环决定，agent 只在 P2 的标签集合和 A2 的窗口选择上有发言权。** 真正的"agent 决定看什么"需要把上表后半部分（窗口、fps、ROI、触发器）变成可传参数。

---

## 5. RECIPE / PLAYBOOK 层：能声明什么，不能声明什么

### 5.1 Recipe（`agent/recipes/`）

| 能力 | 现状 | 证据 |
|---|---|---|
| 步骤类型 | 自由字符串 `use`（如 `signal.free.l0`、`vlm.review`、`stats.submit`、`superpod.merge`） | `recipes/schema.py`；`builtin.py:59-258` |
| 依赖 | `needs` + `topological_order` | `recipes/schema.py:125` |
| 条件 | `_truthy()` 只认 `has_candidates / multi_video / has_video / true / false / <context key>` | `recipes/runtime.py:96-111` |
| 预算 | calls/cost/frames/wall 四项硬边界 | `recipes/runtime.py:41-79` |
| 检查点 | `checkpoint` 标记，仅上报事件 | `recipes/runtime.py:249-251` |
| 重规划 | `output["replan"]` → 停止并返还 diff（`max_replans=1`） | `recipes/runtime.py:252-257` |
| **执行** | **无 handler 映射** | `runtime.execute` 从未被平台调用（`grep "recipes.runtime\|runtime.execute" src/` = 仅 `harness/__init__` 的同名不同物） |
| 声明数量 | 6 个 | `builtin.py:43,95,125,150,181,228` |

**Recipe 的真实用途**（读代码得出）：① 给 A3 计划提供 `steps` 展示（`planning.py:275-286`）；
② 给前端流程画布提供 DAG（`agent/recipes/graph.py`）；③ 给自然语言改流程提供补丁目标
（`recipes/patch.py`）。**它不是执行计划**。

### 5.2 Playbook IR（PackFlow@1）

| 字段 | 作用 | 位置 |
|---|---|---|
| `nodes[].type` | 节点类型（必须有描述符） | `scenario/playbooks/schema.py:131` |
| `nodes[].operator` | `tool / model / agent / human` | `:134` |
| `nodes[].layer` | `free / measurement / semantics` | `:135` |
| `nodes[].model` | `ModelPolicy`（tier/deterministic/tool_allowlist/max_calls/max_frames） | `:89-97,145` |
| `nodes[].when` | 单变量真值（`evaluate_when`） | `:144`；`compile.py` |
| `nodes[].checkpoint` | 人工确认门 | `:143` |
| `nodes[].on_failure` | `retry/degrade/stop/ask_user/replan` + `fallback` | `:100-110` |
| `nodes[].substeps` | **仅供展示**的内部阶段 | `:112-125`，注释明写"不是可执行节点" `:147-148` |
| `claim_ceiling` | confirmed/suspected/observation，schema 层强制测量证据 | `:191,196-213` |
| 循环 / 子流程 / 枚举 | **NOT FOUND** | `execute.py:44-47` 明写"PackFlow@1 没有 loop/subflow/enumerate 字段" |

### 5.3 节点目录：声明 16，可执行 11（实测）

```text
descriptors 16: agent.inspect_window, claim.emit, detect.objects, evidence.bind,
                human.confirm, l0.motion, measure.gap, report.compose, time.scope,
                video.input, skill.{traffic,road_debris,wrong_way,flow_stats,
                zone_intrusion,rail_intrusion}
handlers    11: claim.emit, evidence.bind, report.compose, time.scope, video.input,
                skill.* ×6
declared-no-handler: agent.inspect_window, detect.objects, human.confirm,
                     l0.motion, measure.gap
```
（`capabilities/nodes.register_builtin_nodes:135` + `capabilities/node_adapters.register_builtin_handlers:1211`；
`AGENTS.md` 称"22 节点"，与本机实测 **16** 个描述符不符 —— 以代码为准。）

> **这是最锋利的一条**：playbook 里长得像"工具箱"的四个节点（`l0.motion`、`detect.objects`、
> `measure.gap`、`agent.inspect_window`）全部没有 handler。执行到这里会返回
> `handler_unavailable`（`execute.py:203-217`），按 `on_failure` 处置。也就是说**画布能画、
> 校验能过、跑起来会降级**。唯一真正会干活的是 `skill.*`（整条管线）。

### 5.4 能表达"agent 决定下一步"吗？

**不能。** 理由（逐条有据）：

1. IR 是 DAG + 单变量 `when`，无循环、无动态节点、无"运行时插入节点"字段（`schema.py:144`；
   `execute.py:44-47`）。
2. `execute_flow` 按 `topological_order(flow)` 一次性遍历（`execute.py:608`），节点集合在编译期固定。
3. `replan` 在 Playbook 执行器里是 **显式未实现**：`action="replan"` → `degraded` + `not_implemented`
   （`execute.py:20-22` 注释）。
4. Recipe 层有 `replan`，但它只会**停下来等人**（`runtime.py:252-257`），不会自己接下去。
5. 唯一"模型决定"的节点字段是 `ModelPolicy.tool_allowlist`，而它只约束 handler 内部能调什么，
   不改图结构。

**能表达的是**：固定 DAG + 条件二分支 + 检查点 + 失败策略 + 声明式内部阶段（substeps）+
自然语言补丁（`agent/playbook/patch.py`：rename/set/add/remove/reorder，5 类）+ 五阶段 harness
（`agent/playbook/harness.py:87-88` 有"报告→report.compose"等规则解析映射）。

---

## 6. COST & LATENCY BASELINE

### 6.1 主表（所有真实测得的数字，逐条标来源与样本性质）

> `[D]` = 文档单样本；`[A]` = 本地 `var/tasks` 真实运行产物（单机、同一网关）；
> `[A-n]` = 同一视频 n 次运行的范围。**没有一条是可复现的评测基线**。

| # | 运行 | 视频 | 模式/包 | 端到端 | 阶段拆分 | 模型调用 | 输入/输出 token | 样本性质 |
|---|---|---|---|---|---|---|---|---|
| 1 | jilin 追尾（官方口径） | 42.58s / 1280×720 / 1022 帧 | `analyze` / traffic@1.0 | **8m27s**（507.2s）`[D]` `HANDOFF:190` | P0 3.5 · P1 0.9 · P2 14 · **P3P4 7m17s** · P5 44 · render 8.2 · P6 0.0 `[D]` `HANDOFF:191` | **5** `[D]` `HANDOFF:192` | **9,758 / 1,246**，缓存命中 28 `[D]` | **单样本（冷跑）**；产物对上 `[A]` `var/tasks/task_57b0fc895175c783/run_log.json`（e2e 507.157 / P3P4 436.551 / P5 43.991 / render 8.245） |
| 2 | 同上，缓存重跑 | 42.58s | 同上 | 20.4 / 218.6 / 220.0 / 220.8 / 228.2 / 260.6 / 281.7 / 530.0s `[A-8]` | P1 0.80–0.96 · P2 6.8–13.9 · **P3P4 0.66–237.7** · P5 0.2–114.4 | **1–4** 次真实调用（其余命中缓存） | 3,546–11,200 / 602–1,427 | `[A]` 8 次同视频运行；**同一视频 e2e 差 26 倍**（缓存 vs 冷跑） |
| 3 | 铁路侵入（traffic 冷跑） | 19.29s | `analyze` / traffic | 180.3 / 180.5s `[A-2]` | P1 0.5–5.4 · P2 13.7–22.8 · **P3P4 141.6–154.5** · P5 6.6–7.3 · render 2.5–2.7 | 26（冷）/ 1（缓存） | 68,580/4,033（冷）；6,630/1,320（缓存） | `[A]` `task_d39599e52c2ce847`、`task_35f5e22425fa6ff4` |
| 4 | 铁路侵入（zone 台账） | 19.29s | `zone --adjudicate` / rail_intrusion | **70.4 / 141.9 / 133.3s**（含 HUD）`[D]` `specs/014-.../validation.md:30` | 未分段记录 | **1**（列车裁决）`[A]` `task_19f4ee…/run_log.json` | NOT RECORDED | 3 段视频各 1 次 `[D]` |
| 5 | 铁路侵入（runbook 口径） | 19.3s | monitoring | **80–125s** `[D]` `DEMO-RUNBOOK:67` | — | 0–1 | — | 单句文档，无产物对应 |
| 6 | 交通流统计 | 183.83s / 2880×1620@24 | `stats` / flow_stats | **279.6 / 254.5 / 283.1s**（三次）`[D]` `specs/013-.../baseline.md:13-15`；≈4.7min `[D]` `:18` | 扫描 ≈200s + HUD ≈40s `[D]` `specs/013-.../plan.md:25` | **0** `[A]` `task_1f42346…/run_log.json: calls=0` | 0 / 0 | 3 次同片，台账 371/132 逐项一致 |
| 7 | 站厅 180s（A2 观察） | 180s | auto → A2 | **5.3s** `[D]` `DEMO-RUNBOOK:38` | 单次观察 | 1 | NOT RECORDED | 单样本 |
| 8 | 站厅 180s（统计） | 180.04s | `statistics` | **5.2 分钟**（312s）`[D]` `DEMO-RUNBOOK:69` | — | 0 | 0 | `[A] task_13c1c75603c79b67`（vehicle_count=2，说明"统计"在室内几乎无对象） |
| 9 | 站厅 180s（开放问题） | 180s | A2 agent_explore | **48.7s** `[D]` `AGENTS.md`（028 段） | scan 0–12/84–96 + 第三段失败 | 2–3 | NOT RECORDED | 单样本 |
| 10 | superpod 卫星（检测） | 112.9MP（320 tiles） | `superpod run --image --detector yolox --no-vision` | **15.8 / 14.7 / 12.9 / 11.6s**（1/2/4/8 线程）`[D]` `specs/016/validation.md:69-72` | tile 读取修复后 320 tiles 0.098s（原 266.6s）`[D]` `:55-62` | **0** | 0 | 4 次同图，单机 14 CPU |
| 11 | superpod 卫星（纯视觉找船） | 11.5MP（16 tiles） | 逐 tile 问"有船吗" | **39.0 / 17.3 / 8.6 / 5.2s**；首命中 5.6/3.6/2.2/2.2s `[D]` `specs/016:81` | 单 tile 2.5–6.9s | 16 | **8,672 / 2,289–2,406** `[D]` `:81` | 4 次同图 |
| 12 | superpod 卫星（检测器门控 + 视觉） | 30 tiles | `--detector yolox` + vision | **8.9s** `[D]` `specs/016:84` | — | **11** | NOT RECORDED | 单样本；船未进结构化列表（`detector_unverified`） |
| 13 | hazard 抛洒物 | 7.0s | hazard / road_debris | **5.59 / 6.45 / 7.86s**（min/中位/max，`total_duration_s`）`[A-10]` | P0 0.33–0.37 · L0 0.23–0.27 · L1 0.21–0.23 · P2 4.75–7.05 · P6 0.002 `[A]` | ≤候选数（通常 1–2） | NOT RECORDED | `[A]` **10 次同片**（唯一有重复测量的路径） |
| 14 | hazard 逆行 | 16.02s | hazard / wrong_way | **16.75 / 18.87 / 21.12s**（min/中位/max）`[A-10]` | P0 0.72–0.78 · L0 0.28–0.30 · L1 5.32–5.99 · P2 10.4–14.2 · P6 0.002 | ≤候选数 | NOT RECORDED | `[A]` **10 次同片**；与 `AGENTS.md`"约 20s"一致 |
| 15 | 长视频（468.42s） | 468.42s | analyze / traffic | **878.8 / 1246.0s** `[A-2]` | P1 176.9–306.2 · P2 38.5–42.5 · **P3P4 445.5–918.4** · P5 17.1–18.3 · render 39.4–72.7 | **137 / 248** | **328,325/7,743** 与 **603,673/8,820** | `[A]` `task_0773cc75…`、`task_3b814a5e…` —— **长视频成本二次爆炸的直接证据** |
| 16 | 深度推理（42.58s 一轮取证） | 42.58s | `mode=deep` | **34.7s** `[D]` `AGENTS.md`（022 段） | 1 次工具 + 1 次视觉 | 2 | NOT RECORDED | 单样本 |
| 17 | 深度推理（两轮取证） | 42.58s | `mode=deep` | **42.2s** `[D]` | zoom + dense_frames | 3 | NOT RECORDED | 单样本 |
| 18 | 深度推理（计划工具） | 42.58s | `mode=deep` | **34.4s** `[D]` | plan_tools 决定顺序 | 2–3 | NOT RECORDED | 单样本 |
| 19 | 深度推理（场景化计划） | 42.58s | `mode=deep` | **50.4s** `[D]` `DEMO-RUNBOOK:319` | planned 7.8–20.0 → actual 7.8–15.55 | 2–3 | NOT RECORDED | 单样本 |
| 20 | ReAct 取证（024） | 42.58s | 对话 | **22.3s / 3 次取证** `[D]` `DEMO-RUNBOOK:210` | dense 19–22.75 / zoom 20.5–21.67 / motion_map 20.5–21.75 | 2 视觉 + 1 零 token | NOT RECORDED | 单样本 |
| 21 | ReAct 取证（024 铁路） | 19.29s | 对话 | **19.1s / 2 次取证** `[D]` `DEMO-RUNBOOK:220` | dense 11.0–13.0 (6fps) / zoom 11.4–12.6 | 2 | NOT RECORDED | 单样本 |
| 22 | 统一入口（025） | 42.58s | Web 对话 | **32.3s / 3 tools** `[D]` `DEMO-RUNBOOK:250` | zoom 19–23 / dense 20.5–23 | 2–3 | NOT RECORDED | 单样本 |
| 23 | 绑定已分析任务 | 42.58s | Web 对话 | **50s** `[D]` `DEMO-RUNBOOK:266`（带任务 50–75s `:277`） | get_task_events + 视觉 | 3–4 | NOT RECORDED | 单样本 |
| 24 | 开放探索（028） | 42.58s | agent_explore | **51.2s** `[D]` `DEMO-RUNBOOK:386` | 查事件 + 3 段 dense | 2–3 | NOT RECORDED | 单样本 |
| 25 | 三工具体（027） | 42.58s | 对话 | **122s**（OCR 两次 30s 超时）→ OCR 改直读后 **25.6s** `[D]` `DEMO-RUNBOOK:351` | detect + measure（零 token）+ ocr | 1（首轮 OCR 失败 2 次） | NOT RECORDED | 2 次 |
| 26 | 23 例窗口 GT | 8 段视频 | 对话 | **单例 26.8–67.4s**，首轮 22/23 `[D]` `DEMO-RUNBOOK:365` | — | 1–4 | NOT RECORDED | 23 例（窗口级 GT，非事件 GT） |
| 27 | `probe_scene` 全包 | 19.29s | 对话 | **28.0s** `[D]` `DEMO-RUNBOOK:322` | probe_scene(6 packs) + zoom | 2 | NOT RECORDED | 单样本 |
| 28 | 场景门禁 | 任意 | confirm 前 | **1 次探针调用**，结果缓存进 `media_meta_json.scene_probe` `[D]` `DEMO-RUNBOOK:70` | 2–3 帧 | 1 | NOT RECORDED | 设计事实（失败一律放行） |

### 6.2 从 76 份真实 run_log 得到的结构化事实（`[A]`，单机）

| 视频时长桶 | n | e2e min / 中位 / max | P3P4 中位 | 真实调用中位 |
|---|---|---|---|---|
| ~9s | 7 | 44.1 / 69.1 / 141.0s | 46.1s | 1 |
| ~19–20s（两桶合并） | 4 | 33.3 / 82.7 / 180.5s | 18.5–148.0s | 7.5–13.5 |
| ~43s | 10 | 20.4 / **228.2** / 530.0s | **198.1s** | 1.5 |
| ~468s | 2 | 878.8 / 1062.4 / 1246.0s | 682.0s | 192.5 |
| hazard 7.0s（`total_duration_s`） | **10** | 5.59 / 6.45 / 7.86s | — | ≤2 |
| hazard 16.0s（`total_duration_s`） | **10** | 16.75 / 18.87 / 21.12s | — | ≤2 |

**三条最重要的成本结论**：

1. **墙钟的主项是零 token 的本地测量**。42.58s 官方跑里 P3P4 = 436.6s / 507.2s = **86%**；
   468s 视频里 P3P4 = 445–918s，而 P1+P2 只有 215–349s。
   → 想把"agent 决定看什么"变快，省 token 没用，**必须能跳过/缩小 P4 的测量范围**。
2. **缓存让同一视频的 e2e 差 26 倍**（20.4s vs 530.0s）。任何"我们有 8 分钟"的说法都必须带
   "冷跑/缓存"前提。`ResultCache` 键含 `prompt_version + model + gateway`（`window_call.py:80-92`），
   **改提示词 = 全部失效**。
3. **长视频是二次爆炸**：468s 视频 248 次调用 / 604k 输入 token，按"≤40 次调用/分钟视频"
   的宪法预算（`config.py:19`）算，上限约 312 次/468s —— 已接近撞线，降级链会被触发
   （`orchestrator.py:548-559` 会把 fps 降到 4、窗口放大 1.6×）。

> **口径警告（详见 §7.6）**：表 6.1 的 token 数取自 `llm_calls.jsonl` 与
> `run_log.adjudication[]` **两张表之和**（官方 9,758/1,246 就是这样拼出来的，已逐位核对）；
> A3 对话 / 深推理 / ReAct 的调用**两张表都没有记录**。所以这些 token 是**下界**，
> 不是"总成本"。任何对外报价都必须先修这个口径。

### 6.3 单样本警示（必须随数字一起说）

- 第 1 行"5 次调用 / 9,758 token"是**冷跑单例**；同视频后续重跑真实付费调用只有 **1 次**
  （`var/tasks/task_0a735f4ddf4d23ee/llm_calls.jsonl`：30 条日志、29 条 `cached=true`）。
- 第 4/5 行对同一段 19.29s 铁路视频给出 70.4–141.9s（zone 台账）与 80–125s（runbook）两个口径，
  两者**不是同一条链路**（P0–P6 vs monitoring），不可互相印证。
- 第 10–12 行 superpod 数字来自**一幅图的 4 次并发扫描**，作者自己在
  `specs/016/validation.md:164` 写明"没有目标级 GT，407 个目标不能当召回"。
- 第 16–27 行全部是 `AGENTS.md` / `DEMO-RUNBOOK` 的**单次演示记录**，没有重复测量、没有方差。
- **例外**：hazard 两条（13/14 行）各有 **10 次同片重复**，是仓库里唯一有分布可言的路径 ——
  但它只覆盖"小模型候选 + VLM 复核"，不能外推到 P0–P6 主链。

---

## 7. COUPLING RISKS（"agent 决定看什么"会撞坏什么）

### 7.1 任务队列语义

| 假设 | 位置 | 改变后的问题 |
|---|---|---|
| 一个任务 = 一条完整管线 | `tasks.py:190-317`（5 个 `mode` 分支，命令一次性拼好） | "只跑 P3" 没有 mode；要么新增 mode，要么把 `mode=stage` 塞进 params —— 后者会让 `_finish` 的阶段集合、成本归因、报告页全部失配 |
| 任务终态 = 管线终态 | `tasks.py:560 _finish` → `_sync_run_record:576` → `run_record.sync_task_status:583` | 多阶段分次执行会产生**多个终态**，`agent_plans.status`（`agent_api.py:848`）只能表达一个 |
| 任务级取消 | `tasks.py:101 request_cancel`（kill 子进程） | 阶段化后取消粒度变粗（一步算完才停），且已花的测量不能回收 |
| 配额在启动前判 | `tasks.py:169-175`（租户 `call_quota`） | 分次执行会绕过"启动前一次性判断"，可能多次扣配额 |
| 进度文件一次性消费 | `tasks.py:166` 每次 `unlink` 后重建 | 分阶段续跑会**清掉上一段进度**，界面回退到"未开始" |

### 7.2 进度文件与阶段条

| 假设 | 位置 | 风险 |
|---|---|---|
| 阶段集合只有 4 种（P0–P6 / scan / ledger / superpod / hazard） | `derive.py:17-23,30-32,36,44-49` | 新增"单阶段"必须同时改 `_STAGE_DURATION_KEYS`、`_STAGE_LAYERS`、`_STAGE_ALWAYS_DONE`、`SCAN_STAGE_KEYS`、`FLOW_STAGE_ORDER` **五张表**，前端才不画错 |
| 阶段只前进不回退 | `derive.progress_from_jsonl:344-430`（取最后 `end` 前最新状态，后续阶段已开始⇒先前阶段完成） | agent 反复回看同一阶段（zoom in/out）会让"归一"逻辑把阶段判成"已完成"，界面对不上 |
| 阶段名即界面语义 | `pipeline/progress.py:19`；`stats_pipeline.py:54-60` 注释 | 阶段名是**跨进程协议**，改名等于破坏兼容 |
| 每个阶段必须发终态 | `stats_pipeline.py:54-60`、`zone_pipeline.py:57-60` 的事故注释 | 新阶段的 `failed` 语义要重新定义（"这一步失败" vs "整跑失败"） |

### 7.3 `run_record` 同步

| 假设 | 位置 | 风险 |
|---|---|---|
| `run_id` 一次建、终态一次同步 | `agent/run_record.py:192 sync_task_status`；`agent_api.py:857-865` | 分阶段执行需要**多次 patch**，`write` 的覆盖语义（`run_record.py:126-145`：先 queued 再覆盖）会把中间态冲掉 |
| `steps[]` 与真实执行同构 | `run_record.build_record:54-64`（step_id/capability/status/latency） | 现在 `steps` 来自 Recipe 声明而非执行（见 §5.1）；改成分阶段后必须**由执行层上报**，否则报告页的"Agent 轨迹"仍是假的 |
| `versions.prompt` 必填 | `run_record.py:97-103` | 单阶段调用的提示词版本可能是 `none`，会让"版本可复现"字段失去意义 |
| 异步深推理记录可重放 | `agent_api.py` 启动恢复只重放带 `async_context` 且无 `task_id` 的记录（`AGENTS.md` 任务可见性段） | 阶段化执行会产生"有 task_id 但未完成"的中间记录，恢复逻辑会误判 |

### 7.4 报告模板

| 假设 | 位置 | 风险 |
|---|---|---|
| 六章固定、缺一即红线 | `models/report.py:17-24`；`p6_report.py:609-1160` | 只跑 P3 时没有事件/测量 → 四章为空；`RedlineViolation`（`p6_report.py:49,119`）与"空章节"是两套语义 |
| 报告只消费已绑定证据的 Claim | `p6_report` 全篇 + `claim.emit` handler | 分阶段产物若各自出报告，会出现**多份互相矛盾的 confirmed** |
| 参数与成本章节必须有数 | `p6_report` 第 5 章 | 单阶段跑没有 `RunStats.stage_durations_s`（`models/report.py:43`），成本章节只能写"不适用" |
| 双语双份 | `orchestrator.py:423-451` | 每阶段各出报告 = 每阶段各出 4 份文件，产物白名单（`artifacts.py:134-147`）会膨胀 |

### 7.5 GPU/CPU 资源假设

| 假设 | 位置 | 风险 |
|---|---|---|
| 测量层是本地 CPU/ONNX，进程内 session | `perception/detector.py:102-157,235-255`；`config.py:124 perception_device="auto"` | 分阶段并发（agent 同时问 P3 和 P4）会让**同一进程加载多份 ONNX session**，内存/线程超卖 |
| 并发 = 3（模型）, 测量串行 | `config.py:34`；`p4_measure` 内部循环 | 现在 P3∥P4 已经用满 2 线程；再加 agent 并发工具调用会与 P4 抢 CPU（`orchestrator.py:6-8` 注释明写这是设计前提） |
| 一个任务一个引擎子进程 | `tasks.py:190`（`subprocess`） | 阶段化要么复用子进程（需要 IPC），要么每阶段起一个（模型/权重重复加载 ≈60s 固定成本，`specs/014/validation.md:33`） |
| superpod 池按 CPU 核数 | `superpod/pools.py`；`specs/016:69-72`（1→8 线程只快 1.36×） | 工具化后 agent 可能同时发起多个 superpod 调用，池会饱和 |

### 7.6 "提示词版本必须被记录"规则

| 位置 | 约束 | 破坏方式 |
|---|---|---|
| `.specify/memory/constitution.md:80` | 提示词版本、模型、管线参数任一变更 → 必须跑 `gt_v2` 回归出对比表 | agent 动态改提示词/窗口 = 参数变更，但没有回归表可出 |
| `prompts/registry.py:40-42`（`qualified`）；`window_call.py:86`（缓存键）；`run_record.py:101`（`versions.prompt`）；`models/report.py:54`（`prompt_versions_used`） | 每次调用必须带 `name@version` | 三条新调用路径**今天就没有版本号**：`agent/core.py:347,399`（A2 观察）、`agent/reasoning/adapters.py:117`（深推理）、`agent_runtime.py:340,607`（ReAct 取证） |
| `pipeline/agent_stage.py:292` | P2 agent 调用写死 `prompt_version="v-gap"` | 它其实是 **agent 裁决提示词**，却沿用了视觉提示词编号 → 版本表被污染 |
| `pipeline/window_call.py:98,162,197`、`agent_stage.py:314,336,394`、`hazard_review.py:144`、`cli.py:1328` | **全仓只有这 4 处写 `llm_calls.jsonl`**（`grep -rn "log_call("`） | 下面这些真实发生的模型调用**完全不入调用台账**：A2 观察/精看（`core.py:347,399`）、深推理（`adapters.py:117`）、ReAct 取证与 OCR（`agent_runtime.py:340,607`）、**ROI 裁决**（`adjudicate.py:162`，只记 budget 不记日志）、列车裁决（`zone_adjudication.py:119`） |

> **具体风险（比"漏版本号"更严重）**：调用台账 `llm_calls.jsonl` 只覆盖管线内部 4 条路径，
> 且**不包含 ROI 裁决**（它记在 `run_log.adjudication[].input_tokens` 里）与**全部 agent 侧调用**（无处可查）。
> **实测旁证（同一份产物必须拼两张表才能对上官方数字）**：
> - `llm_calls.jsonl`（`task_57b0fc895175c783`）：30 行、live 2 行 →
>   P2 视觉 **2,269 / 109** + P2_AGENT **3,547 / 684** = **5,816 / 793**；
> - `run_log.adjudication[]`（3 次 ROI 裁决）：**3,942 / 453** —— 这一段**不在**调用台账里；
> - 5,816 + 3,942 = **9,758**；793 + 453 = **1,246** —— 与 `HANDOFF:192` 的
>   "9,758 输入 / 1,246 输出"**逐位吻合**。
>
> 结论：**官方成本数字是两张账本人工相加的结果**。ROI 裁决的 `prompt_version`
> （`v-adjudicate@1.0`）与 token 只存在于 `run_log`；而 A3 对话/深推理/ReAct 的调用
> **两张表都没有**。§6 的 `[A]` token 因此是**下界**；一旦 agent 成为主导者，
> 这种人工对账必然失效 —— 这是工具化前必须先补的口径。

### 7.7 宪法 VII（场景包边界）

`.specify/memory/constitution.md:85-93`：
> 管线骨架（P0-P6）、证据链三元组、诚实降级、预算断路器、**报告模板**是平台资产，永不随领域重写；
> 领域差异只允许出现在场景包参数里…**新增领域若需改动 P0-P6 骨架代码 → 设计不合规**。

**冲突点**：把 P0–P6 拆成可单独调用的 stage，本身就**改动了骨架**（阶段边界从"内部实现"变成"公共契约"）。
两种合规解法：
1. 把"阶段"提升为**平台级能力**（写进 capabilities 目录 + 契约测试），而不是每个 pack 自己拆 —— 需要一次宪法级决策（像 017 对 Principle III 的修订）。
2. 不改 P0–P6，只在**外面**加一层 `stage_runner`（复用现有 `run()` 函数，不改签名），把"骨架"变成"骨架 + 门面"。**这是成本最低的合规路径**。

同时注意：`constitution.md:89` 说一个场景包 = "事件清单 + 严重度 + L0 + 专用提示词版本 + L4 判据 + GT + 升级阈值 + 双语"。
**采样率/ROI/窗口大小今天确实在 pack 里**（`packs/traffic.py:414-444`），这部分已经合规；
但 P3 的"≤60s 加密度到 12fps/160 帧"（`p3_continuity.py:107-109`）是**代码里的领域假设**，
是 VII 的一处实质违规（虽然不严重）。

### 7.8 需要改的文件清单（按改动量排序）

| 文件 | 为什么必须改 | 改动性质 |
|---|---|---|
| `src/panoptes/pipeline/orchestrator.py:82` | 唯一驱动者；要拆出 `run_stage` 门面 | 新增（不改现有 `run_analysis`） |
| `src/panoptes/pipeline/p0_profile.py:104` | `make_plan` 必须接受外部时间范围 | 加字段 |
| `src/panoptes/pipeline/p{1,2,3,4}_*.py` 的 `run()` | 6–10 参数签名 → `StageContext` | 重构（可用适配器包一层，不改原函数） |
| `src/panoptes/capabilities/node_adapters.py:1211` | 5 个已声明无 handler 的节点 | 实现或删除 |
| `src/panoptes/capabilities/nodes.py:135` | 节点目录（端口/成本/失败语义）是工具契约唯一来源 | 加 6 个 `stage.*` 描述符（P0/P1/P2/P3/P5/P6） |
| `src/panoptes/agent/agent_runtime.py:931-968` | 工具注册表是"agent 能用什么"的唯一事实源 | 注册新工具 |
| `src/panoptes/platform/derive.py:17-49` | 五张阶段表硬编码 | 改为从 manifest 读 |
| `src/panoptes/platform/tasks.py:190-317` | 一个任务一条命令 | 加 `mode=stage` 或 `stages[]` |
| `src/panoptes/platform/agent_api.py:836-847` | confirm 只会提交整跑 | 支持提交 stage 计划 |
| `src/panoptes/agent/confirmation.py:34-55` | `scope_hash` 含 `steps`，动态流程 ⇒ 令牌失效 | 哈希策略要能表达"授权区间" |
| `src/panoptes/agent/recipes/runtime.py:152` + `builtin.py` | Recipe 无 handler | 注册 handler 或从 `plan.steps` 移除 |
| `src/panoptes/pipeline/p6_report.py:531` | 六章模板假设"有完整跑" | 加"部分执行"模式（现有 `hazard` 已是一个先例） |
| `src/panoptes/models/report.py:17-24` | 章节列表是常量 | 允许子集 + 显式"未执行"章节 |

---

## 8. WHAT IS ALREADY REUSABLE AS A TOOL（确定性能力 × 是否已暴露给模型）

### 8.1 感知层可工具化清单

| 能力 | 函数 | 成本 | 已暴露给模型? |
|---|---|---|---|
| 目标检测（YOLOX ONNX，COCO 6 类兜底） | `perception/detector.py:235 YoloXRoadUserDetector.detect`；`:59 RoadUserDetector.detect` | 本地 ONNX；320 tiles（407 目标）≈11.6–15.8s（1/2/4/8 线程）`[D]` `specs/016:69-72` | ✅ 但**不是这个实现**：`agent_runtime.py:396 detect_window` 自己 new 了一个 `YoloXDetector`，6 帧、conf 0.25 硬编码 |
| 切片检测 | `detector.py:62 detect_tiled(grid, overlap)` | 3×3 / 6×6 倍 | ❌（只在 `stats_pipeline.py:290`、`zone_pipeline.py:349` 内部用） |
| 多目标跟踪（ByteTrack 风格） | `perception/mot.py:148 MultiObjectTracker`（`.step:179`/`.finish:259`） | CPU，零 token | ❌ |
| 轨迹拼接（两遍后处理） | `perception/stitch.py:59 stitch_tracks`、`:136 merge_concurrent`、`:101 merge_stats` | 纯几何，毫秒级 | ❌ |
| 几何/间隙/TTC | `perception/geometry.py:225 bbox_gap`、`:160 pair_geometry`、`:279 scale_ttc`、`:240 ground_plane_consistency` | 纯计算 | ⚠️ 只暴露了 `bbox_gap`（`agent_runtime.py:455`），**其他全部未暴露** |
| 接触/冲击判定（GrabCut 掩码） | `perception/contact.py:117 analyze_pair`、`:424 _detect_impact`、`:532 _sustained_contact` | OpenCV，CPU，较重 | ❌ |
| 单方事故（撞墩/翻车） | `perception/single_party.py:169 detect_single_party_impact` | 纯轨迹几何 | ❌ |
| 确定性事件决策 | `perception/decision.py:37 decide`、`:184 unavailable_decision` | 纯规则 | ❌ |
| 统计台账 | `perception/stats.py:126 build_ledger`、`:166 summary_of`、`:185 suspect_pairs` | 纯函数 | ❌ |
| 区域状态机 | `perception/zone.py:26 point_in_zone`、`:45 zone_segments`、`:69 events_from_track`、`:114 event_train_state` | 纯函数 | ❌ |
| 场景路由 | `perception/scene.py:50 route`、`:135 analyze_motion` | 低分辨率光流，零 token | ⚠️ 间接（`probe_scene` 走 `scene_guard`，不是这个实现） |
| ROI 裁片 | `perception/roi.py:48 extract_roi_crops`、`:120 context_frame` | cv2 | ⚠️ 间接（`eyes.tool_zoom` 另写一套） |
| 状态/颜色变化 | `perception/state.py:70 detect_changes`、`:95 series_from_frames` | 纯计算 | ⚠️ `agent/reasoning/controller.py:18` 引用（深推理内部） |
| 姿态 | `perception/pose.py:28 PoseEstimator.estimate` | — | ❌ **恒返回 None**（`eyes_tools.py:33-34` 注释：v1 只有接口）；`posture` 是框几何启发式（`eyes.py:221`） |
| 免费信号 L0 | `pipeline/p1_sweep.py:89 run_l0` / `signals/frame_diff` | 逐帧解码，零 token | ⚠️ 只有 `eyes.tool_motion_map`（24 点，`eyes.py:166`） |
| 单窗模型调用 | `pipeline/window_call.py:64 run_window` | 1 次视觉调用 | ❌（这是最该被工具化的原语） |
| 定量测量 | `pipeline/p4_measure.py:88 run` / `perception/engine.py:72 analyze_candidates` | 本地 CPU，**86% 墙钟** | ❌（`harness/specs.py:418 measure_candidate` 只有 spec，**从未注册**） |

### 8.2 已真正注册给模型的工具（`agent_runtime._make_tools:206`，`:931-968` 汇总）

| 工具 | 条件 | 成本 | 实现 | 备注 |
|---|---|---|---|---|
| `get_conversation_context` | 总是 | 0 | `:631` | — |
| `get_task_status` | 总是 | 0 | `:645` | 读 DB |
| `get_task_events` | 总是 | 0 | `:670` | 只读事件摘要 |
| `get_task_report` | 总是 | 0 | `:701` | 报告前 8000 字 |
| `list_my_videos` / `list_my_tasks` | 总是 | 0 | `:732,748` | — |
| `list_scenario_packs` | 总是 | 0 | `:767` | 只列包，不执行 |
| `inspect_evidence_frame` | 有视觉档案 | 1 次视觉 | `:788`（注册 `:941`） | 单帧 Q&A |
| `read_frame_text` | 视觉 + 会话视频 | 1 次视觉（25s 超时） | `:563` | OCR |
| `detect_window` | 会话视频 | **0 token**，1–3s | `:396` | 6 帧，YOLOX COCO |
| `measure_gap_window` | 会话视频 | **0 token**，1–3s | `:443` | 8 帧，`bbox_gap` 启发式，未标定 |
| `inspect_video_window` | 视觉 + 会话视频 | 1 次视觉（≤12 帧）+ 可选零 token 子工具 | `:270` | zoom / dense_frames / motion_map / scan / posture；≤3 次/轮 |
| `probe_scene` | 视觉 + 会话视频 | 1 次视觉（缓存后 0） | `:496` | 只给建议，不换包 |
| `get_current_time` / `calculate` | 通用开关 | 0 | — | — |
| `web_search` / `web_fetch` | 开关 + 白名单 | 外部 | — | 受 `PANOPTES_AGENT_WEB_*` 控制 |
| `list_my_capabilities` | 总是 | 0 | `:962` | 自描述 |

### 8.3 只有 spec、没有实现的工具（"画了但没接"）

| 工具 | spec | 状态 |
|---|---|---|
| `measure_candidate` | `harness/specs.py:418`（stage=P4, tier=L4, 边界文案完整） | **NOT REGISTERED**；无实现 |
| `run_recipe` / `list_recipes` | `:345,337` | NOT REGISTERED |
| `get_evidence` / `get_claims` / `classify_intent` / `preview_plan` / `propose_action` | `:310,318,288,299,359` | NOT REGISTERED |
| `search_videos_by_{text,image,video}` / `search_task_artifacts` | `:434-458` | `harness/toolkit.py:25` 是**诚实不可用桩**（返回 `service_unavailable`），且 `build_skopos_tools` **无人调用** |
| `stage` 级工具（P0/P1/P2/P3/P5/P6） | — | **NOT FOUND** |

### 8.4 覆盖率结论

- 感知层 **19 个模块**里，被模型**直接**触及的只有 3 个（`geometry.bbox_gap`、`detector`（另一个实现）、
  `pose`（空壳））。
- 管线能力 `window_call / p1 / p2 / p3 / p4 / p5 / p6 / adjudicate` **一个都没暴露**。
- 已暴露的 6 个视频工具全部落在"看窗口/读文字/检测/粗测"这一层，
  **没有任何工具能"跑一段确定性测量并返回 Measurement"** —— 这正是 §8.1 表中 86% 墙钟所在。

---

## TOP 10 DECOUPLING MOVES（按杠杆排序）

| # | 动作 | 为什么是最高杠杆 | 触达文件 | 成本估计 |
|---|---|---|---|---|
| **1** | **在 `orchestrator` 外面加一层 `stages.py` 门面**：`run_stage(name, video_id, scope, params) -> StageArtifact`，内部直接调现有 `p{0..6}.run()`（**不改签名**），输出 `{schema_version, stage, scope, params, artifact, cost}` JSON | 这是唯一缺失的"可寻址单元"。有了它，CLI/API/工具/Recipe/Playbook 五处都能接；不改 P0–P6 ⇒ 不撞宪法 VII（合规路径 2） | 新增 `pipeline/stages.py`；`orchestrator.py:82` 只做调用方 | 中（~400 行 + 契约测试） |
| **2** | **让时间范围真的能进来**：`AnalysisPlan` 加 `scope_s`；`p0_profile.make_plan:104` 接收；`window_starts:162` 裁剪；`handle_time_scope` 的 `window.t0/t1` 进 `_SKILL_PARAM_ALLOWLIST`（`node_adapters.py:805`）；CLI 加 `--from/--to` | "只跑 P3 看 12–18s" 的最小闭环，今天被**三处**丢掉（plan/CLI/allowlist）。做完后 §2.3 的整张表从 ❌ 变 ✅ | `p0_profile.py`、`node_adapters.py`、`cli.py:43-96`、`tasks.py:190` | 小（~150 行） |
| **3** | **把 P3/P4 拆成真正的工具**：`detect_window`/`measure_gap_window` 改为调用 `perception.engine.analyze_candidates`（而不是 6–8 帧 + `bbox_gap`），返回带 `validity/invalid_reason/track_ids` 的 `Measurement` | 86% 墙钟 + 0 token 的能力，今天 agent **碰不到真的那个**；两个实现分叉会导致"工具测 0.0px、管线测无效"的公开矛盾 | `agent_runtime.py:443-493`、新增 `tools/measure.py`、`perception/engine.py:72` | 中（~250 行 + 回归） |
| **4** | **补齐或删除 5 个"画了不跑"的节点**（`l0.motion`/`detect.objects`/`measure.gap`/`agent.inspect_window`/`human.confirm`） | 目录在骗模型：`capabilities/catalog.py` 对外宣称有这些能力，执行到就 `handler_unavailable`。不修就是"工具箱是假的" | `capabilities/nodes.py:135`、`node_adapters.py:1211`、`catalog.py` | 小（删）/ 中（实现） |
| **5** | **把 `run_log` / `player_package` 升级为"阶段快照契约"**：每阶段落 `stage/<name>.json`（pydantic schema + 版本），`player_package.build:95` 已有 90% 字段 | 没有阶段快照 ⇒ 不能跨进程、不能跨轮、不能只重跑 P5。这是"工具化"与"可恢复"的共同前提 | `orchestrator._write_outputs:914`、`player_package.py:95`、新增 schema | 中 |
| **6** | **让 Recipe 名实相符**：要么给 `signal.free.l0/detector.candidates/vlm.review/cv.measure` 注册 handler（= 复用 move 1），要么把 `planning.py:275-286` 的 `steps` 换成"真实执行会走的阶段" | 今天 A3 计划里 6 个步骤**一个都不执行**，而 `confirmation.scope_hash:34-55` 拿这些 steps 算令牌哈希 —— 用户确认的是"一份不存在的流程" | `recipes/runtime.py:152`、`recipes/builtin.py`、`planning.py:275`、`confirmation.py:34` | 中 |
| **7** | **阶段词表变成数据**：把 `derive.py` 的五张表搬成 `pipeline/stage_manifest.py`（阶段名/顺序/依赖/是否必需/耗时键），平台只读表 | 任何"按需阶段"都会先撞这五张表；不改就是每加一条路径改三处平台代码 + 前端 | `platform/derive.py:17-49`、`artifacts.py:134-147` | 小（~120 行，纯重构） |
| **8** | **成本前移**：`stages.py` 每个调用返回 `{est_calls, est_frames, est_wall_s}`，agent 工具在调用前 `ledger.can_afford()`；把 P3P4 的本地耗时也纳入预算模型 | 现在的预算是"调用次数"，而真实成本是 **CPU 分钟**（P3P4 86%）。不把 CPU 纳入，agent 会为了省 1 次调用花 7 分钟 | `models/budget.py`、`orchestrator.py:169-186`、新工具 | 中 |
| **9** | **场景/包选择变成可执行决策**：把 `probe_scene`（只建议）升级为 `run_pack(pack_id, scope)` 工具 + 确认门，替代 `agent_api.py:744-786` 里"确认时事后改道"的补丁 | 现在"agent 决定看什么"在包这一层是**假的**：真正的改道发生在 confirm 的 try/except 里，agent 只能事后被告知 | `agent_runtime.py:496`、`agent_api.py:744-786`、`agent/scene_guard.py` | 中 |
| **10** | **合并两套循环**：深推理的 `VisionPort`（`reasoning/ports.py:121`）与 ReAct 的工具表（`agent_runtime.py:931`）共用同一个 `ToolRegistry`，让 `inspect_video_window/detect_window/measure_gap_window/probe_scene` 在 `mode=deep` 也可用 | 今天"deep 模式看不到 §8.2 的任何工具"（`adapters.tool_evidence:151` 是另一条路径），两套取证栈的提示词/预算/覆盖声明各写一遍 | `reasoning/adapters.py:151`、`agent/eyes_tools.py`、`agent_runtime.py` | 大（但删代码多于加代码） |

### 落地顺序建议（依赖关系）

```
(2) 时间范围 ──┐
(7) 阶段词表 ──┼─→ (1) stages.py 门面 ─→ (5) 阶段快照 ─→ (3) P3/P4 工具 ─→ (10) 合并循环
(4) 节点补齐 ──┘                     └─→ (6) Recipe 名实 ─→ (9) 跑包工具
                                                    └─→ (8) 成本前移
```

**一句话**：先做 (1)(2) 两周内就能让"agent 说'看 12–18 秒的 P3'"真的发生；
先做 (3) 才能让"agent 决定看什么"省下时间而不只是换个地方花钱。

---

## 附录 A · 未找到（NOT FOUND）清单

| 想找的东西 | 结论 |
|---|---|
| 单阶段 CLI/API/工具入口 | NOT FOUND（`cli.py` 无 `--stage`；`/api/*` 无 stage 执行端点；`_make_tools` 无 stage 工具） |
| 管线内部的时间范围参数 | NOT FOUND（`grep -rn time_range src/panoptes/pipeline/` 零命中；`time_range` 只在 `agent/intent.py`、`superpod/plan.py`、`retrieval` 出现） |
| 阶段断点/续跑 | NOT FOUND（`pipeline/` 内无 resume/checkpoint 语义） |
| Recipe `use` 的 handler 映射 | NOT FOUND（`signal.free.l0` / `detector.candidates` / `vlm.review` / `cv.measure` 全仓无实现） |
| `measure_candidate` 工具实现 | NOT FOUND（仅 `harness/specs.py:418` 的 spec） |
| 深推理的提示词版本号 | NOT FOUND（`adapters.py:117` 未写 `prompt_version`） |
| A2 观察的提示词版本号 | NOT FOUND（`core.py:347,399` 未写） |
| PackFlow 的循环/子流程/枚举字段 | NOT FOUND（`schema.py` 明确 `extra="forbid"`，`execute.py:44-47` 自述不支持） |
| 22 个节点 | 与代码不符：实测 **16 个描述符 / 11 个 handler**（`AGENTS.md` 的"22"未在代码中找到对应物） |
| GPU 服务化（TensorRT/Triton） | NOT FOUND（`AGENTS.md` 与 `docs/general-video-agent/01-decision-round2.md:155` 承认"onnxruntime 全是进程内 session"） |
| pgvector / 向量库 | NOT FOUND（仍 `index_vectors.vector_json`，与本次范围无关但影响"工具化检索"） |

## 附录 B · 复现本报告数字的命令（只读）

```bash
# 阶段耗时与 e2e（真实运行产物）
python3 -c "import json,glob;[print(p, json.load(open(p)).get('stats',{}).get('stage_durations_s'))
            for p in glob.glob('var/tasks/**/run_log.json', recursive=True)]"

# 真实付费调用 vs 缓存命中
python3 -c "import json,glob
for p in glob.glob('var/tasks/*/llm_calls.jsonl'):
    rows=[json.loads(l) for l in open(p) if l.strip()]
    live=[r for r in rows if not r.get('cached')]
    print(p, len(rows), len(live), sum(r.get('input_tokens') or 0 for r in live))"

# 节点目录 vs handler（不跑管线）
python3 -c "import sys;sys.path.insert(0,'src')
from panoptes.capabilities import nodes, node_adapters as na
nodes.register_builtin_nodes(); na.register_builtin_handlers()
d={x.type for x in nodes.list_nodes()}; h=set(na.list_handlers())
print(len(d), len(h), sorted(d-h))"
```
