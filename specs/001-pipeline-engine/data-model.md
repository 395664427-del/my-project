# 数据模型：深度分析引擎（Opsis P0-P6 管线）

**Branch**: `001-pipeline-engine` | **Date**: 2026-10-19 | **Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md)

**范围**：本文给出 spec.md「Key Entities」中全部 **15 个实体**的字段级定义（用途 / 字段表 / 关系 / 关键不变量），以及实体关系图与「P0-P6 阶段 → 读写实体」映射表。字段名、模块路径、编号与 spec.md / plan.md / tasks.md 严格对齐；事件 JSON 的机器可校验版本见 [contracts/event.schema.json](contracts/event.schema.json)。

**建模语言**：Python 3.11 + pydantic v2（plan.md「Primary Dependencies」）；JSON Schema（draft 2020-12）作为对外契约与跨语言校验口径。JSON 键一律 `snake_case`；双语字段一律成对 `*_zh` / `*_en`。

**模块落点**（严格照 tasks.md T006-T012，不新增模块）：

| 实体 | 落点文件 | 出处 |
|------|---------|------|
| `VideoProfile`、`AnalysisPlan` | `src/panoptes/models/profile.py` | T006 |
| `FreeSignalResult` | `src/panoptes/models/signal.py` | T007 |
| `Window`、`Candidate`、`GapTrigger`、`LadderLevel` | `src/panoptes/models/candidate.py` | T008 |
| `Measurement`、`Entity`、`Evidence` | `src/panoptes/models/evidence.py` | T009 |
| `Event` | `src/panoptes/models/event.py` | T010 |
| `BudgetLedger`（含 `DegradationRecord`） | `src/panoptes/models/budget.py` | T011 |
| `Report` | `src/panoptes/models/report.py` | T012 |
| `ControlWindowResult` | `src/panoptes/models/candidate.py`（窗口族，见 §16 说明） | T047 产出，tasks 未指定模型文件 |
| `PromptVersion` | `src/panoptes/prompts/registry.py` | T018 |
| `ScenarioPack` | `src/panoptes/scenario/schema.py` | T028 |

---

## 0. 全局类型与枚举约定

| 枚举 | 取值 | 出处 |
|------|------|------|
| `LadderLevel` | `L0` \| `L1` \| `L2` \| `L3a` \| `L3b` \| `L3c` \| `L4` | 设计文档 §2.3、宪法 Principle III、T008 |
| `EventType` | `collision` \| `scratch` \| `near_miss` \| `abnormal_stop` | 设计文档 §6.1、FR-031 |
| `EventLevel`（两级标签） | `event`（事件级：有实质后果）\| `hazard`（险情级：无后果的危险行为） | 宪法「评测契约」、gt_v2 |
| `Severity` | `high` \| `medium` \| `low` | 设计文档 §6.1 |
| `WindowKind` | `hit` \| `miss` \| `control` | T008 |
| `CandidateSource` | `free_signal` \| `model_sweep` | T008、FR-008 |
| `ParseStatus` | `parsed_json` \| `parsed_text` \| `parse_failed` | FR-042/043、T024 |
| `MeasurementMethod` | `template_match` \| `phase_correlate` \| `gap_scan` | FR-025、T059-T061 |
| `MeasurementVerdict` | `collision` \| `near_miss` \| `normal` | FR-027、T009 |
| `GapTriggerCode` | 9 类，见 §6 | FR-019、宪法 Principle III |
| `GateAction` | `escalate` \| `downgrade_exclude` \| `tighten_thresholds` | 由设计文档 §2.3 触发器表推得（见 §6） |

**时间口径（全局唯一基准）**：一切时间换算以 `VideoProfile.decoded_frame_count` 与 `fps` 推导；`t = frame_index / fps`。容器 duration 只用于「差异报告」，不参与任何窗口边界、抽帧参数或缓存键计算（FR-001、宪法「技术栈与部署」、Edge Case「时长口径」）。

---

## 1. `VideoProfile`（素材档案）

**用途**：一段视频的客观技术事实，是一切时间换算的唯一基准（FR-001/002/005）。

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `video_id` | string | 是 | 视频标识，默认取 `source_sha256` 前 12 位；产物目录名与缓存键前缀 |
| `source_name` | string | 是 | 输入文件名（**不落盘绝对路径**，脱敏纪律 FR-051） |
| `source_sha256` | string | 是 | 视频文件内容 hash（缓存键组成部分，FR-047） |
| `container_duration_s` | float | 是 | ffprobe `format.duration`（仅用于差异报告） |
| `stream_duration_s` | float | 否 | 视频流 duration（无则 null） |
| `decoded_frame_count` | int | 是 | **解码实测帧数**（`ffprobe -count_frames`），唯一时间基准 |
| `fps` | float | 是 | 帧率（`r_frame_rate` 解析值） |
| `effective_duration_s` | float | 是 | `decoded_frame_count / fps`，全片内容时长 |
| `width` / `height` | int | 是 | 分辨率（像素） |
| `resolution_class` | string | 是 | `ge_720p` \| `lt_720p`（决定放大倍数，FR-004） |
| `audio_present` | bool | 是 | 音轨存在性（FR-002） |
| `black_frame_flags` | array<object> | 是 | `{t_s, position: head\|tail\|mid}`；无黑帧为空数组（FR-002） |
| `duration_discrepancy_s` | float | 是 | `effective_duration_s − container_duration_s` |
| `duration_discrepancy_flagged` | bool | 是 | `abs(duration_discrepancy_s) > 1/fps`（超过 1 帧即标记） |
| `needs_transcode` | bool | 是 | 是否需要标准化转码（FR-003） |
| `transcode` | object \| null | 否 | `{output_name, codec: "h264", gop, frame_compare: {checked, identical, diff_frames[], sampled}}` |
| `probe_tools` | object | 是 | `{ffprobe_version, ffmpeg_version, opencv_version}`（复现性） |
| `computed_at` | datetime | 是 | 体检完成时刻 |

**关系**：1—1 `AnalysisPlan`；其 `video_id`/`source_sha256` 被 `Window`、`FreeSignalResult`、`Candidate`、`Event`、`RunLog` 引用；缓存键的第一段。

**不变量**
1. `effective_duration_s == decoded_frame_count / fps`（同一事实的两种表达，必须自洽）。
2. `decoded_frame_count == 0` 或视频不可解码 ⇒ 立刻以失败退出（exit 3），**不得**产出"无事故"（Edge Case「损坏/异常输入」）。
3. `duration_discrepancy_flagged == true` ⇒ 运行记录与报告必须显示差异数值（FR-002、SC-012）。
4. 任何窗边界、抽帧、缓存键计算**禁止**读取 `container_duration_s`（宪法「技术栈与部署」）。
5. 种子集实测：5 段视频 `duration_discrepancy_s` 均在 1e-6 s 量级（详见 [research.md](research.md) 决策 11），本字段是**防御性口径**而非当前缺陷。

---

## 2. `AnalysisPlan`（分析策略）

**用途**：由档案推导的执行参数与预算估计，P1-P6 全部按此计划运行（FR-004/005）。

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `plan_version` | string | 是 | 策略模板版本（参数口径变化时递增） |
| `window_len_s` | float | 是 | 窗口长度：≤60s → 5.0；60-300s → 10.0 |
| `stride_s` | float | 是 | 步长：≤60s → 2.0；60-300s → 4.0 |
| `sample_fps` | float | 是 | 初筛抽帧率：≤60s → 10；60-300s → 8（第一遍 4 粗扫） |
| `focus_fps` | float | 是 | 聚焦审问抽帧率：12-15（FR-016） |
| `focus_width_px` | int | 是 | 聚焦审问宽度：640-768（FR-016） |
| `zoom_factor` | float | 是 | 放大倍数；`resolution_class == lt_720p` 时必须高于 `ge_720p` 情形（FR-004） |
| `tail_window` | bool | 是 | 是否补贴尾窗（默认 true，消除扫描盲区，FR-006） |
| `frame_payload` | object | 是 | `{max_frames: 45, max_width_px: 640, jpeg_quality: 72, triple_mode: {enabled: true, positions: ["first","mid","last"]}}`（FR-013/015） |
| `ssim_dedup` | object | 是 | `{enabled: true, target_min_frames: 8, target_max_frames: 15}`（**默认开启**，FR-012） |
| `continuity` | object | 是 | `{fps: 8.0, max_frames: 90, pad_before_s: 10-15, pad_after_s: 10-15}`（FR-022） |
| `planned_levels` | array<`LadderLevel`> | 是 | 计划使用的档位，M1 默认 `["L0","L1","L2","L3a","L4"]` |
| `available_levels` | array<`LadderLevel`> | 是 | 引擎**已实现**的档位；M1 = 计划档位（L3b/L3c 未实现，见不变量 4） |
| `budget_estimate` | object | 是 | `{calls, input_tokens}`，由「窗数 × 每窗调用数」推导，可复算 |
| `concern_injection` | object \| null | 否 | 用户关切：`{concern_text, weight_factor, focus_regions[], strictness}`，作为**加权因子**注入（FR-010），不替换模板 |
| `pack_ref` | object | 是 | `{pack_id, pack_version}`（场景包引用，FR-053） |
| `long_video_decision` | object \| null | 否 | >300s：`{decision: reject, max_supported_s: 300, note}`；M1 明确告知不支持（Edge Case） |
| `config_fingerprint` | string | 是 | 参数指纹（预算/并发/载荷/档位），供 006 回归对比表归因 |
| `planned_stages` | array<string> | 是 | `["P0","P1","P2","P3","P4","P5","P6"]` |

**关系**：`VideoProfile` 1—1 `AnalysisPlan`；`AnalysisPlan` 的参数被 `Window.frame_extraction`、`BudgetLedger.limits`、`Measurement.fps`、`Report.parameters_and_cost` 引用。

**不变量**
1. 策略必须来自分档规则（FR-004），不得硬编码单套参数。
2. `budget_estimate` 必须可复算：`plan` 无法推导出的数值不得出现。
3. 窗内原始帧数 = `window_len_s × sample_fps`（默认 5×10 = 50）；去冗后必须 ≤45，超限减帧而非放大载荷（FR-013）。
4. 若某 Gap 触发器的目标档 ∈ `L3b`/`L3c`（M1 未实现）：**不得静默替代**为其他档，必须记录 `level_unavailable` 局限并按 FR-021 降级表述或建议人工复核（宪法 Principle V）。
5. `concern_injection` 非空时，系统提示词模板仍按 `pack_ref` 的 `prompt_templates` 取用（FR-010）。

---

## 3. `Window`（分析窗口）

**用途**：一次抽帧与模型调用的时间单元；命中窗/未命中窗/对照窗统一记账（FR-006/009/011、T008）。

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `window_id` | string | 是 | `w_0001`，按 `t_start` 排序编号 |
| `video_id` | string | 是 | 所属视频 |
| `stage` | string | 是 | `P1` \| `P2` \| `P3`（本窗在哪一阶段被抽取） |
| `kind` | `WindowKind` | 是 | `hit` \| `miss` \| `control` |
| `control_role` | string \| null | 否 | 仅 `kind == control`：`already_hit` \| `random_miss` |
| `t_start` / `t_end` | float | 是 | 时间区间（秒，基于实测帧数口径） |
| `frame_extraction` | object | 是 | `{fps, width_px, jpeg_quality, dedup: bool, frames_in, frames_out, timestamp_overlay: bool}`（FR-012/014） |
| `prompt_version` | string | 是 | 形如 `v-sweep@1.0`（FR-041） |
| `payload_mode` | string | 是 | `full` \| `triple`（FR-015：定性用三元组、叙事用全长） |
| `judgment` | object | 是 | `{verdict_raw, dynamics, parse_status, hit, confidence}`；`hit` 为 `bool \| null` |
| `cost` | object | 是 | `{calls, input_tokens, output_tokens, latency_s}` |
| `cache` | object | 是 | `{key, hit: bool}`（FR-047） |
| `degraded` | object | 是 | `{fps_reduced_from: float\|null, frames_dropped: int}`（FR-013/046） |
| `merged_from` | array<string> | 是 | 被合并进本窗的窗 id（相邻命中窗合并，FR-011） |
| `created_at` | datetime | 是 | |

**关系**：`AnalysisPlan` 1—N `Window`；`Window` N—1 `VideoProfile`；`Window` 1—N `Candidate`（`model_sweep` 来源）；`kind == control` 的窗被 `ControlWindowResult` 引用；每个 `Window` 至少对应 0..1 次模型调用（缓存命中时 0 次）。

**不变量**
1. **无窗不入账**：任何模型调用必须归属某个 `Window`（或 P3 连续窗），否则 `BudgetLedger` 对账失败（FR-045/049）。
2. `judgment.parse_status == "parse_failed"` ⇒ `judgment.hit` 必须为 `null`，**绝不为 `false`**（FR-043、SC-013、宪法 Principle V）。
3. `kind == control` ⇒ 每次运行必须满足「随机未命中 ≥2 + 已命中 1（存在命中时）」（FR-009、SC-005）。
4. `payload_mode == "triple"` 仅允许用于定性调用；`stage == "P3"` 必须为 `full`（FR-015）。
5. `frame_extraction.dedup == true` 时为默认行为；去冗后仍保持时间顺序且保留首/中/末帧（T041）。
6. 缓存命中 ⇒ `cost.calls == 0` 且 `cache.hit == true`，本窗记录仍必须写出（可观测 FR-049）。
7. `frames_out ≤ frame_payload.max_frames`（45）；超限走减帧而非放大载荷（FR-013、SC-010）。

---

## 4. `FreeSignalResult`（免费信号结果）

**用途**：零 token 本地计算产出——突变时刻榜、SSIM 保留帧集、运动/静止统计；**只回答"哪里变了"，不做事件定性**（FR-007/012、宪法 Principle II）。

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `video_id` | string | 是 | 所属视频 |
| `coverage` | object | 是 | `{t_start: 0.0, t_end: effective_duration_s, coverage_ratio: 1.0}`（覆盖 100% 时长） |
| `spike_board` | array<object> | 是 | 突变时刻榜（降序）：`{rank, t_s, strength, method: "frame_diff"}`（FR-007） |
| `kept_frames` | array<object> | 是 | SSIM 去冗保留帧：`{t_s, frame_index, window_ref: string\|null, keep_reason: first\|mid\|last\|ssim_change}` |
| `dedup_stats` | object | 是 | `{input_frames, kept_frames, target_min: 8, target_max: 15}`（FR-012） |
| `motion_stats` | object | 是 | `{static_ratio, mean_abs_diff, max_abs_diff, motion_series_summary}`（运动/静止统计） |
| `elapsed_s` | float | 是 | 纯本机耗时 |
| `computed_at` | datetime | 是 | 必须早于首次模型调用（FR-007、SC-004） |
| `modules` | array<string> | 是 | `["signals/frame_diff.py", "signals/ssim_dedup.py"]` |

**结构保证（宪法 Principle II 的可验证落点）**：本实体**不存在**任何事件定性字段——没有 `verdict`、没有 `event_type`、没有 `severity`、没有 `qualification`、没有 `dynamics`。落实方式三条：
1. `models/signal.py` 顶层类注释写明该约束（T007 明确要求）；
2. 单测断言字段白名单（`FreeSignalResult` 的字段集合与预期集合严格相等，新增字段必须过评审）；
3. `signals/` 包不 import 任何 prompt/llm 模块（结构性隔离，plan.md「Structure Decision」）。

**关系**：1—N `Candidate`（`source == free_signal` 的候选由 `spike_board` 与 `kept_frames` 派生）；`Window.frame_extraction.frames_out` 的减帧依据。

**不变量**
1. `coverage.coverage_ratio == 1.0`（全片无差别全量跑，宪法 II：不得以"省算力"为由跳过）。
2. `computed_at < 首次模型调用的 started_at`（可被运行记录直接验证，SC-004）。
3. 确定性：同一输入两次运行，`spike_board` 与 `kept_frames` 逐元素相同（宪法「质量门」、T042/T043）。
4. 免费信号候选在进入 P2 之前，不得附带任何定性字段（FR-008）。

---

## 5. `ControlWindowResult`（对照窗结果）

**用途**：强制对照窗的判定记录与假阳率基线；"未检出"结论可信度的唯一依据（FR-009/021、宪法 Principle VI）。

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `video_id` / `run_id` | string | 是 | 归属 |
| `windows` | array<object> | 是 | `{window_id, control_role, t_start, t_end, judgment_hit, parse_status}` |
| `counts` | object | 是 | `{random_miss, already_hit, required_random_miss: 2, required_already_hit: 1, compliant: bool}` |
| `hit_exists` | bool | 是 | 本条视频初筛是否存在命中（无命中时 `already_hit` 不可取样） |
| `false_positive_baseline` | object | 是 | `{numerator, denominator, value, definition}`；`value = 未命中对照窗中被判"有事故"的窗数 ÷ 未命中对照窗总数` |
| `validity` | object | 是 | `{proven: bool, positive_control: {...}, negative_control: {...}, evidence_ref}`——本档配置在已知正/负样本上的有效性证明（FR-021） |
| `limitations` | array<string> | 是 | 例如 `small_sample_baseline`（分母仅 2，属基线指示值而非统计估计） |

**关系**：引用 `Window`（`kind == control`）；被 `Report.limitations`、`Report.summary`、`Report.parameters_and_cost` 引用；`validity` 与 006 的「对照标定结果」口径同源。

**不变量**
1. `counts.compliant == false` ⇒ 本次运行的一切"未检出"结论**必须降级表述**（"未检出但配置有效性未获证明"），并按 FR-021 处理（宪法 V/VI）。
2. `hit_exists == false` ⇒ `counts.already_hit == 0`，且报告须说明对照窗构成（不得伪造已命中窗）。
3. `false_positive_baseline` 必须可复算：分子/分母/窗列表三者一致（SC-005）。
4. 对照窗的抽帧与提示词配置必须与产生命中的配置同档，否则基线无效。

---

## 6. `Candidate`（候选）与 `GapTrigger`（升级触发器）

### 6.1 `Candidate`

**用途**：由免费信号或模型初筛产出的待查时刻/区间；携带来源、初步动态、三选一决策与理由（FR-008/011/018）。

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `candidate_id` | string | 是 | `cand_0007` |
| `video_id` | string | 是 | 所属视频 |
| `source` | `CandidateSource` | 是 | `free_signal` \| `model_sweep` |
| `t_start` / `t_end` | float | 是 | 候选区间（合并后） |
| `window_refs` | array<string> | 是 | 关联窗 id（`model_sweep` 必填 ≥1；`free_signal` 为触发突变所在窗，可为空） |
| `evidence_signals` | object | 是 | `free_signal`：`{spike_rank, spike_strength, ssim_change}`；`model_sweep`：`{hit_windows[], dynamics}` |
| `level_reached` | `LadderLevel` | 是 | 当前档位；`free_signal` 候选起点 L0，`model_sweep` 起点 L1 |
| `decision` | string \| null | 否 | `escalate` \| `near_miss` \| `reject`；P1 阶段为 `null`，P2 完成后必须为三选一 |
| `decision_reason` | string \| null | 否 | 理由（含模型原话或规则依据），与 `decision` 同时出现 |
| `gap_triggers` | array<`GapTrigger`> | 是 | 升级依据；可为空数组 |
| `confidence` | float \| null | 否 | 0-1 |
| `merged_from` | array<string> | 是 | 被合并的候选 id（FR-011） |
| `created_at` | datetime | 是 | |

**结构性约束**：`Candidate` **没有** `event_type` 字段——事件类型只存在于 `Event`，且在 L4 收口后由 P5 定型（FR-030、宪法 Principle I/II）。

**不变量**
1. `source == free_signal` ⇒ `level_reached` 起点为 L0，且 `evidence_signals` 只含时间/强度类事实，不含语义定性（FR-008）。
2. `decision == escalate` ⇒ `gap_triggers` 非空，且每个触发器的 `target_level` 与 `level_reached` 满足 §6.3 的档位规则（FR-019，不跳档）。
3. `decision != null` ⇒ `decision_reason != null`（FR-018）。
4. 相邻命中窗合并后候选区间不得重叠（FR-011）。
5. 每个候选至少有一个来源凭据：`window_refs` 非空（模型侧）或 `evidence_signals.spike_rank`（免费侧）。

### 6.2 `GapTrigger`

**用途**：驱动档位上升的具体判据；每个触发器必须有代码判据（宪法 III 验收门、FR-019）。

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `code` | `GapTriggerCode` | 是 | 9 类，见下表 |
| `action` | `GateAction` | 是 | `escalate` \| `downgrade_exclude` \| `tighten_thresholds` |
| `current_level` | `LadderLevel` | 是 | 触发时所在档 |
| `target_level` | `LadderLevel` \| null | 否 | `action == escalate` 时必填；否则为 null |
| `level_unavailable` | bool | 是 | 目标档在引擎 `available_levels` 之外时为 true（M1 的 L3b/L3c） |
| `observed` | object | 是 | 触发依据的观测值（数值/阈值），如 `{signal_a_verdict, signal_b_spike, confidence, threshold}` |
| `note` | string | 是 | 附注（含"实体锚定复核"等附加动作） |
| `created_at` | datetime | 是 | |

**9 类触发器 → 动作/目标档**（判据口径来自设计文档 §2.3 触发器表，档位命名沿用宪法 Principle III）：

| `code` | 中文名 | `action` | `target_level` | 说明 |
|--------|--------|----------|----------------|------|
| `signal_divergence` | 快慢信号结论分歧 | escalate | `L2` | 免费信号与模型滑窗结论不一致 |
| `low_confidence` | 置信度低于阈值 | escalate | `L2` | 阈值来自场景包 `escalation_thresholds` |
| `parse_failed` | 解析失败/输出截断 | escalate | `L2` | 先按 FR-042 重试一次，仍失败才升级 |
| `entity_ambiguous` | 实体归属不清 | escalate | `L2` | 附带"实体锚定复核"重问（FR-032） |
| `gap_approaching_zero` | 间隙趋零但未判定 | escalate | `L3a` | 后续按需推进至 `L4` |
| `overlap_ambiguity` | 画面重叠歧义 | escalate | `L3a` | 教训 11：2D 搭接无法消歧，必须 L4 收口 |
| `small_object_crowded` | 小目标 + 拥挤/低分辨率 | escalate | `L3b` 或 `L3c` | M1 两者均未实现 ⇒ `level_unavailable = true` |
| `artifact_suspected` | 伪影嫌疑 | downgrade_exclude | null | 降档排除 + 报告标注（FR-020） |
| `user_high_strictness` | 用户声明高严格度 | tighten_thresholds | null | 全线阈值收紧一档，不改档位（FR-010） |

**不变量**
1. 9 类触发器必须与 `pipeline/p2_focus.py` 中的判据函数一一对应（T050；宪法 III 验收门）。
2. **不跳档**：`action == escalate` 时 `target_level` 必须是 `current_level` 的相邻下一档，或同档重问。`L3a`/`L3b`/`L3c` 视为同一「L3 级」内的手段选择（ladder 记号 `L3a/L3b/L3c`），**跨级推进（L1→L3、L2→L4）一律禁止**。
   > [NEEDS CLARIFICATION: 「L3a→L3c 是否算跳档」——设计文档 §2.3 把「间隙趋零/重叠歧义」的目标写成 `L3a→L3c + L4`，未写是否必须途经 L3b（超分）。本文按「L3 级内不设跳档、跨级才判跳档」处理，需在实现前与 spec 006/评审确认。]
3. `level_unavailable == true` ⇒ 该档不得被静默替代，必须在事件 `limitations` 与报告「已知局限」中登记（宪法 Principle V）。
4. `artifact_suspected` 不得作为升级依据（只降档排除），且排除动作必须留痕（FR-020）。

---

## 7. `PromptVersion`（提示词版本）

**用途**：带版本号的提示词（V-sweep / V-gap / V-track / V-verify），运行时以版本引用而非内联字符串；所有调用与报告携带实际版本号（FR-041、宪法 VI、T018-T023）。

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `name` | string | 是 | `v-sweep` \| `v-gap` \| `v-track` \| `v-verify` |
| `version` | string | 是 | `主.次`（M1 首版一律 `1.0`） |
| `identifier` | string | 是 | `名称@版本`，如 `v-gap@1.0`（命名惯例 `v-用途@主.次`，见 006 FR-030） |
| `stage` | string | 是 | 用途绑定：`P1`（v-sweep）\| `P2`（v-gap）\| `P3`（v-track）\| `P4_verify`（v-verify） |
| `purpose` | string | 是 | 用途说明（内部字段，不直接呈现给用户） |
| `carries_domain_slot` | bool | 是 | 是否含领域名词注入位（v-gap 必须为 true；领域词汇只从场景包 `domain_terms` 注入，FR-017/044） |
| `artifact_clause` | bool | 是 | 是否含"静态反光/伪影不算事件"排歧条款（FR-044） |
| `structured_output` | object | 是 | `{required: true, fields: ["dynamics","verdict","entities"], retry: 1}`（FR-042） |
| `max_tokens` | int | 是 | 输出上限（v-sweep 紧凑两行用 100；宽词表解析需容忍小上限） |
| `template_ref` | string | 是 | 模板所在（`prompts/versions/v_gap.py`） |
| `registered_at` / `changelog` | datetime / string | 是 | 版本登记与变更说明 |

**关系**：`Window.prompt_version`、`Evidence.model_quotes[*].prompt_version`、`Report.parameters_and_cost.prompt_versions[]` 全部引用 `identifier`；`ScenarioPack.prompt_templates` 给出场景包侧的版本引用。

**不变量**
1. 每次调用与报告必须携带 `identifier`（FR-041）；报告中不得出现无版本号的提示词表述。
2. 版本变更 ⇒ 必须触发种子集回归并附对比表（宪法 VI 验收门）。
3. v-gap 模板正文不得出现领域专有名词（仅经 `domain_terms` 注入）——由禁用词静态扫描 + 单测保证（FR-017、宪法 VII 反例自检）。
4. 同一 `identifier` 的内容不得被静默改写（内容变则版本必须变）。

---

## 8. `Measurement`（测量结果）

**用途**：L4 零 token 测量产出——方法名、位移/相对位移序列、间隙-时间曲线、结论；事件证据链的收口依据（FR-025/027/028、T059-T062）。

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `method` | `MeasurementMethod` | 是 | 主导判据方法（设计文档 §6.1 的 `method`） |
| `methods_used` | array<`MeasurementMethod`> | 是 | 本事件实际跑过的测量通道（FR-025 三类） |
| `fps` | float | 是 | 测量帧率（10-24fps，与窗一致） |
| `t_start` / `t_end` | float | 是 | 测量窗区间 |
| `dx_series` | array<float> | 是 | 主目标逐帧位移序列（px，相对窗首帧） |
| `dy_series` | array<float> | 否 | 纵向位移（模板匹配可得时） |
| `rel_dx_series` | array<float> | 否 | 两目标相对位移（相位相关，背景区块去抖，FR-025②） |
| `gap_series` | array<float> | 是 | 间隙-时间曲线（px，像素边界扫描，FR-025③） |
| `gap_px_end` | float \| null | 是 | 末端间隙（设计文档 §6.1 字段）；无测量时为 null |
| `impact_detected` | bool | 是 | 位移曲线存在冲击型转折（FR-027 判据之一） |
| `gap_zeroed` | bool | 是 | 间隙归零（`gap_px_end ≤ thresholds.gap_zero_px`） |
| `verdict` | `MeasurementVerdict` | 是 | `collision` \| `near_miss` \| `normal` |
| `thresholds` | object | 是 | `{gap_zero_px, impact_ratio_min, shrink_ratio_min}`，取自场景包 `l4_criteria`（宪法 VII） |
| `entity_refs` | array<string> | 是 | 涉事实体 id（与 `Event.entities[].entity_id` 对应） |
| `background_block` | object \| null | 否 | 相位相关去抖基准区块 `{x, y, w, h, t_range}` |
| `degraded` | array<string> | 是 | 退化说明：低对比度/夜间/遮挡（research.md 决策 5） |
| `computed_at` / `elapsed_s` | datetime / float | 是 | 本地计算台账 |

**关系**：`Evidence.measurement` 的女儿（1—1）；`Event.type == collision` 的前置条件；`Report` 正文的曲线数据来源。

**不变量**
1. **判据自洽（FR-027）**：`collision` ⇒ `impact_detected == true` **且** `gap_zeroed == true`；`near_miss` ⇒ `gap_zeroed == false` 且间隙曲线呈急剧缩小；`normal` ⇒ 无冲击转折且间隙未归零。该约束同时写进 `contracts/event.schema.json` 的条件分支与单测 T066。
2. `verdict == collision` 是 `Event.type ∈ {collision, scratch}` 的必要条件（scratch 同属接触类，只是接触形态/严重度不同）；未完成测量时不得有 `collision` 结论（FR-030、SC-006）。
3. 阈值只能来自场景包（宪法 VII）；管线代码不得内联判据数值（宪法 VII 反例自检）。
4. 序列长度必须与测量帧数一致；`fps` 与窗参数一致（可复算）。
5. 任何退化（对比度不足、目标出画、遮挡）必须写进 `degraded` 并进入报告「已知局限」（宪法 V）。
6. 非接触型事件（如越线类 `near_miss`、`abnormal_stop`）的 `normal` 结论语义是"**测量未发现接触**"，**不是**"无异常"——异常由模型+rules 给出，测量在此提供的是"排除接触"的证据（口径见 [event.schema.json](contracts/event.schema.json) 的 `verdict` `$comment`）。

---

## 9. `Evidence`（证据链）

**用途**：`帧区间 + 测量值 + 模型原话` 三元组；事件进入报告正文的准入条件（宪法 Principle I、FR-028、T009）。

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `frames` | array<string \| object> | 是 | 帧引用。推荐对象形式 `{path, t_s, frame_index}`；允许设计文档 §6.1 的字符串形式（相对路径）。空数组 = 无帧证据 |
| `measurement` | `Measurement` \| null | 是（键必须存在） | 定量测量对象；允许为 `null` **仅当** `Event.suspected == true` |
| `model_quotes` | array<string \| object> | 是 | 模型原话。推荐对象形式 `{quote, stage, prompt_version, model, lang}` |

**关系**：`Event` 1—1 `Evidence`；`measurement` 与 `Measurement` 1—1；`model_quotes` 引用 P1/P2/P3 各阶段的原文与 `PromptVersion.identifier`。

**可空性规则与准入判定（本文的核心约定）**

| 情形 | `frames` | `measurement` | `model_quotes` | `Event.suspected` | 可否进报告正文 |
|------|----------|---------------|----------------|-------------------|---------------|
| L4 已完成、模型有原话（正常收口） | 非空 | 非空 | 非空 | `false` | ✅ 可 |
| L4 未完成（画面重叠歧义、预算耗尽、测量退化） | 非空 | **null** | 非空 | 必须 `true` | ❌ 只能进「已知局限」 |
| 模型侧全部解析失败 | 可为空 | 可为空 | **空** | 必须 `true` | ❌ 只能进「已知局限」 |
| 仅免费信号候选、未获任何模型表述 | 非空（可选） | null | **空** | `true` | ❌ 只能进「已知局限」 |

- **任一为空（空数组或 `null`）⇒ `Event.reportable = false`**，该事件不得出现在报告正文，只能出现在「已知局限」章节（宪法 I、FR-038、SC-007）。
- `Event.suspected == false` ⇒ 三元组必须**全部非空**（非疑似=已收口，schema 条件约束强制）。
- `model_quotes` 必须保留原文与出处（版本 + 模型）；**不得转写、不得翻译**——英文报告引用原文并标注语言（双语同源，FR-039）。

**不变量**
1. 三键必须存在（JSON Schema `required`）；"为空"是**语义**上的空（空数组 / null），不是键缺失。
2. `reportable = frames 非空 ∧ measurement 非空 ∧ model_quotes 非空`（派生只读属性 `Event.reportable`，不落盘为字段，避免客户端伪造）。
3. `measurement != null` ⇒ `measurement.verdict` 必须存在且自洽（§8 不变量 1）。
4. `frames` 中的每个引用必须能在产物目录中找到对应文件（可校验，SC-007）。
5. `suspected == true` ⇒ `human_review` 必须为 `true`（疑似必送人工复核）。

---

## 10. `Event`（事件）

**用途**：定型后的事件——类型、严重度、时间区间、涉事实体、证据链、置信度、判定理由、是否建议人工复核；**不含责任认定**（FR-031/032、设计文档 §6.1、T010）。

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `event_id` | string | 是 | `evt_003` |
| `video_id` | string | 是 | 所属视频 |
| `type` | `EventType` | 是 | `collision` \| `scratch` \| `near_miss` \| `abnormal_stop`（FR-031） |
| `level` | `EventLevel` | 是 | `event`（事件级）\| `hazard`（险情级）——两级标签，分开计算指标（宪法「评测契约」） |
| `severity` | `Severity` | 是 | `high` \| `medium` \| `low`，取自场景包分级集合 |
| `suspected` | bool | 是 | **疑似**（尚未经 L4 收口）；`true` 时不得定型碰撞（FR-030） |
| `t_start` / `t_end` | float | 是 | 事件区间（秒） |
| `t_contact_est` | float \| null | 是 | 接触时刻估计；`type ∈ {near_miss, abnormal_stop}` 时必须为 `null` |
| `entities` | array<`Entity`> | 是 | 涉事实体（≥1） |
| `evidence` | `Evidence` | 是 | 三元组证据（§9） |
| `confidence` | float | 是 | 0-1 |
| `rationale` | string | 是 | 判定理由（须可追溯到帧号与数值） |
| `human_review` | bool | 是 | 是否建议人工复核 |
| `name_zh` / `name_en` | string | 是 | 事件名（双语，非空；来自场景包事件名或细分名） |
| `guidance_zh` / `guidance_en` | string | 是 | 处置指引（双语，非空；来自场景包） |
| `limitations` | array<string> | 是 | 局限代码数组（可空）；**权威枚举见 [event.schema.json](contracts/event.schema.json) 的 `LimitationCode`**：`measurement_unavailable` \| `measurement_degraded_low_contrast` \| `measurement_degraded_occluded` \| `measurement_degraded_no_background_block` \| `low_confidence` \| `artifact_suspected` \| `entity_anchor_mismatch` \| `level_unavailable` \| `stage_skipped_budget` \| `resolution_insufficient` \| `config_validity_unproven` \| `small_sample_control_baseline` \| `parse_failed_after_retry` |
| `contradictions` | array<object> | 是 | `{code, note, resolution}`；`code` ∈ `window_vs_continuity` \| `model_vs_measurement` \| `signal_vs_model`；`resolution` ∈ `continuity_preferred` \| `measurement_preferred` \| `unresolved`（FR-023/029） |
| `extensions` | object | 否 | **显式扩展位**（草案 → 下游新增字段的唯一合法位置） |
| `reportable` | bool（派生） | — | `= 三元组齐全`，只读属性，不写入 JSON |

**关系**：由 `Candidate`（`decision == escalate` 或 `near_miss`）经 P5 定型产出；`entities[*].bbox_track` 供 AR 渲染；`evidence.measurement` 由 P4 写入；`evidence.model_quotes` 来自 P1/P2/P3；`limitations` 汇总 P2（伪影/档位不可用）、P3（矛盾）、P4（退化）、P6（跳过阶段）；`Report.events[*]` 只收录 `reportable == true` 者。

**不变量**
1. `type == collision` ⇒ `suspected == false` **且** `evidence.measurement.verdict == collision`（FR-030、SC-006、宪法 I）。
2. `suspected == true` ⇒ 不得定型 `collision`（只能 `near_miss` / `scratch` 待定 / 未定型态由 P5 决定），且 `human_review == true`。
3. `type ∈ {near_miss, abnormal_stop}` ⇒ `t_contact_est == null`（无接触不得给出接触时刻）。
4. `entities` 中每个实体的 `desc` 必须是"方位 + 颜色 + 车型/类别"形式；裸指代一律拒绝（FR-032、SC-014）。
5. `rationale` / `name_*` / `guidance_*` 不得含责任认定、赔偿建议、"已避免事故"类表述（FR-040，生成前扫描拦截 T078）。
6. `limitations` 中出现的每一项必须同时出现在报告「已知局限」章节（宪法 V、FR-038）。
7. 事件级与险情级标签分开统计，`level` 字段是评测入口（006 六项指标）；`collision`/`scratch` → `event`；`near_miss` → `hazard`；`abnormal_stop` → 由场景包给出。
   > [NEEDS CLARIFICATION: `abnormal_stop`（违停/异常停车）应归「事件级」还是「险情级」？gt_v2 两级标签只覆盖 collision 与 near_miss；本文暂按交通包「事件级（巡检事件）」处理，需在场景包（006）中固化。]

---

## 11. `Entity`（涉事实体）

**用途**：以"方位 + 颜色 + 车型/类别"锚定的目标，附 bbox 轨迹与中性角色标签（FR-032/033、设计文档 §6.1、T009）。

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `entity_id` | string | 是 | `E1`；AR 标注与 measurement 引用同一 id |
| `desc` | string | 是 | 中文锚定描述，如"画面左上的白色 MPV"（schema 有 pattern 约束） |
| `desc_en` | string | 是 | 英文同源锚定描述，如"white MPV at upper-left"（宪法 IV：agent 产物双语） |
| `anchor` | object | 是 | 结构化三要素：`{position, color, category}`——`position` ∈ 九宫格方位词表；`color` ∈ 颜色词表；`category` ∈ 车型/类别词表（场景包提供） |
| `role_code` | string | 是 | **中性**角色码：`a_vehicle` \| `b_vehicle` \| `other_vehicle` \| `cyclist` \| `pedestrian` \| `object` \| `unknown` |
| `role_label_zh` / `role_label_en` | string | 是 | AR 标签文本（如 `A车` / `Vehicle A`），由 `role_code` 经 i18n 生成 |
| `bbox_track` | array<array<float>> | 是 | `[[t, x, y, w, h], ...]`（相对源分辨率）；**允许空数组**（无轨迹时仅靠锚定描述） |
| `track_source` | string | 是 | `template_match` \| `model_reported` \| `manual` |
| `anchor_consistent` | bool | 是 | bbox 轨迹与锚定描述交叉校验结果（FR-032） |
| `first_seen_t` / `last_seen_t` | float | 是 | 出现区间 |

**关系**：`Event.entities` 1—N；`Measurement.entity_refs` 引用 `entity_id`；`p5_annotate.py` 依此绘制半透明框、实体 ID 与角色标签；实体未绑定轨迹时退回「测量目标 A/B」，且不绘制无身份含义的运动尾迹。

**不变量**
1. `desc` 必须匹配"方位 + 颜色/外观特征 + 车型/类别"形式；裸指代（"出租车"、"一辆车"）必须被拒绝（SC-014、T072 单测）。
2. `anchor` 三要素与 `desc` 必须一致（`desc` 由 `anchor` 按词表组装，可双向校验）。
3. `anchor_consistent == false` ⇒ 以锚定描述为准，标记进 `Event.limitations`（Edge Case「实体归属错误」）。
4. **禁止责任认定类角色词**（"责任方"/"被撞方"/"违规方"/"全责"）——产品红线（FR-040）。
   > 注：设计文档 §6.1 的示例角色写成 `A车(责任方初判)` / `B车(被撞方)`，与宪法「产品红线」及 FR-040 冲突；本文按宪法与 spec.md 取中性角色码，**示例文本不作为字段口径**。
5. `bbox_track` 为空数组时 AR 不绘制轨迹，但 `desc`/`desc_en` 仍必须完整（不可用"无框"为由省略锚定）。
6. `track_source == model_reported` 的 bbox 必须经锚定交叉校验（模型给的框可能张冠李戴，教训 7）。

---

## 12. `Report`（报告）

**用途**：六章固定的产物文档，含降级记录与已知局限；分中文版/英文版（FR-036~040、T012/T074-T079）。

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `report_id` / `run_id` / `video_id` | string | 是 | 归属 |
| `lang` | string | 是 | `zh` \| `en`（CLI `--lang`） |
| `chapters` | array<object> | 是 | 固定六章且顺序固定：`executive_summary` → `timeline` → `per_event_evidence` → `known_limitations` → `parameters_and_cost` → `human_review`（章节标题按 `lang` 取自 `i18n/strings.py`） |
| `summary` | object | 是 | `{event_count, hazard_count, overall_confidence, one_line_timeline, control_baseline}` |
| `timeline` | array<object> | 是 | `{t, type, name_zh, name_en, entities_brief, confidence, thumbnail_ref}` |
| `events` | array<`Event`> | 是 | **仅 `reportable == true`** 的事件进入正文（SC-007） |
| `limitations` | object | 是 | `{low_confidence[], artifacts[], skipped_stages[], incomplete_events[], unproven_config[], contradictions[], level_unavailable[]}` |
| `parameters_and_cost` | object | 是 | `{window_params, focus_params, calls, input_tokens, output_tokens, elapsed_s, prompt_versions[], models[], cache: {hits, misses}, degradations[], payload_stats, control_baseline}` |
| `human_review` | array<object> | 是 | `{t, reason, priority}`（建议重点人工复核的时刻与理由） |
| `outputs` | object | 是 | `{events_json, video_annotated, contact_sheet, report_md, report_html}`（相对产物目录的路径） |
| `redline_scan` | object | 是 | `{passed: bool, hits: []}`——措辞红线扫描结果（FR-040、T078） |
| `generated_at` | datetime | 是 | |

**关系**：引用 `Event`/`Measurement`/`BudgetLedger`/`ControlWindowResult`/`PromptVersion`；由 `p6_report.py` 生成 Markdown + HTML（共用同一 `Report` 对象，T079）。

**不变量**
1. 六章必须齐全且顺序固定（FR-036；T080 单测断言）。
2. `lang` **只影响渲染层**：数据同源（同一 `events.json` + `run_log.json`），中英两版字段一一对应（FR-039、SC-009、T082）。
3. 模型原话不翻译、不转写，英文版原样引用并标注语言（证据保真）。
4. `parameters_and_cost.degradations` 必须与 `BudgetLedger.degradations` 逐条一致（SC-008）。
5. `redline_scan.passed == false` ⇒ 生成过程必须报错拦截（T078），不得产出越界措辞的报告（FR-040）。
6. "未检出"结论必须同时给出 `control_baseline` 与 `validity`（FR-021、宪法 V：检测不到不等于没有）。
7. `limitations.incomplete_events` 必须覆盖全部 `reportable == false` 的事件（`events` 与 `limitations` 的并集 = 全部事件，不静默丢弃）。

---

## 13. `BudgetLedger`（预算账簿）

**用途**：按"每分钟视频"计量的调用次数与 token 消耗，以及降级链的执行记录（FR-045/046、T011/T083-T085）。

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `video_minutes` | float | 是 | `effective_duration_s / 60`（计量口径分母） |
| `limits` | object | 是 | `{calls_per_minute: 40, tokens_per_minute: 400000}`，可被 CLI 覆盖（FR-045） |
| `used` | object | 是 | `{calls, input_tokens, output_tokens, calls_per_minute, input_tokens_per_minute}` |
| `remaining` | object | 是 | `{calls, input_tokens}` |
| `exhausted` | bool | 是 | 是否已耗尽 |
| `abort_stage` | string \| null | 否 | 于哪一阶段耗尽 |
| `stage_costs` | array<object> | 是 | `{stage, calls, input_tokens, latency_s}`（FR-049） |
| `degradations` | array<`DegradationRecord`> | 是 | 降级链执行记录，顺序即执行顺序（FR-046、SC-008） |
| `skipped_stages` | array<string> | 是 | 因预算未执行的阶段（Edge Case「预算中途耗尽」） |
| `cache` | object | 是 | `{hits, misses}`；缓存命中不计调用与 token（FR-047、SC-011） |

**`DegradationRecord`**

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `seq` | int | 是 | 单调递增，从 1 开始 |
| `action` | string | 是 | `reduce_fps` \| `enlarge_window` \| `drop_continuity`（固定链顺序） |
| `trigger_reason` | string | 是 | 触发原因（超限项与超出量） |
| `params_before` / `params_after` | object | 是 | 降级前后的实际参数（如 `{"focus_fps": 15}` → `{"focus_fps": 12}`） |
| `stage` | string | 是 | 发生阶段 |
| `applied_at` | datetime | 是 | |
| `effective` | bool | 是 | 是否真正生效（未生效也必须记录，例如已到最低 fps） |

**关系**：横跨 P1-P4；`Report.parameters_and_cost.degradations` 逐条引用；`AnalysisPlan` 的初始参数被其覆写后成为"实际采用参数"。

**不变量**
1. 降级链顺序固定且严格：`reduce_fps` → `enlarge_window` → `drop_continuity`；同级可重复（多次降 fps），但**不得逆序、不得跳过前级直接用后级**（FR-046、宪法 V）。
2. 每一次降级必须记录原因与实际参数，并 100% 出现在报告（SC-008）。**绝不静默降级**。
3. 降级不得改变"已判定事件的证据完整性要求"：降级后仍未完成的阶段必须标 `skipped_stages`。
4. 预算耗尽 ⇒ 保留已完成阶段结论，未完成阶段标记"因预算未执行"并给建议（缩短视频/提高预算）（Edge Case、T085）。
5. 计量口径 = 每视频分钟：`calls_per_minute = calls / video_minutes`（FR-045、006 指标口径）。
6. 缓存命中不计费：同参数重跑 ⇒ `used.calls` 增量为 0（SC-011、T091）。

---

## 14. `ScenarioPack`（场景包）

**用途**：本 spec 只**消费**不实现领域可变参数集合（事件清单、严重度分级、L0 信号、提示词模板与版本、L4 判据、GT 引用、升级阈值、双语字段）；其完整机制由 spec 006 负责（FR-053、T028-T030、设计文档 §2.4）。

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `pack_id` / `pack_version` | string | 是 | 如 `traffic` / `1.0.0`（语义化版本） |
| `status` | string | 是 | `pilot` \| `evaluated` \| `unevaluated_no_gt`（006 口径） |
| `display_name_zh` / `display_name_en` | string | 否 | 包显示名（如"交通"/"Traffic"），宪法 IV |
| `domain_terms` | object | 是 | `{zh: [], en: []}`——唯一允许出现领域词汇的位置，注入提示词模板的注入位（FR-017/044） |
| `event_types` | array<object> | 是 | 事件清单：`{id, name_zh, name_en, guidance_zh, guidance_en, level, primitive, severity_levels[], l0_signals[], canonical_type?}`（**双语缺失即校验失败**） |
| `severity_levels` | array<object> | 是 | `{id: high\|medium\|low, name_zh, name_en, definition_zh, definition_en}` |
| `l0_signals` | array<object> | 是 | `{id, kind: frame_diff \| motion_stats \| rule, params, description_zh, description_en, binds_event_types?}` |
| `prompt_templates` | array<object> | 是 | `{name, version, stage, injection_slot, reference?}`——V-sweep/V-gap/V-track/V-verify 四类齐备，版本引用而非内联（FR-041） |
| `l4_criteria` | object | 是 | `{channels[], thresholds{gap_zero_px, impact_ratio_min, shrink_ratio_min}, collision{}, near_miss{}, normal{}}`（宪法 VII） |
| `gt_refs` | array<object> | 是 | `{set_id: "gt_v2", path: "eval/seed/gt_v2.yaml", version, control_refs?[]}`——`control_refs` 登记正/负对照（FR-021） |
| `escalation_thresholds` | object | 是 | `{confidence_min, strictness_modifier, small_object_area_ratio?, overlap_iou_min?, artifact_score_min?}`（FR-019） |
| `bilingual` | object | 是 | `{enforced: true, required_fields: [...]}`（宪法 IV：`enforced` 必须为 true） |

**关系**：`AnalysisPlan.pack_ref` 引用；`Event.type`/`severity`/`name_*`/`guidance_*` 词表来源；`PromptVersion` 的版本引用来源；`Measurement.thresholds` 来源；`Event.entities[].anchor.category` 词表来源。

**机器可校验版本**：见 [contracts/scenario-pack.schema.json](contracts/scenario-pack.schema.json)。

**不变量**
1. 事件清单 / 严重度 / L0 / L4 判据 / 阈值 / 提示词版本引用**全部**来自场景包；管线代码内出现领域名词即为违规（宪法 VII 验收门）。
2. 缺中英任一字段 ⇒ 加载失败并给出可定位错误（T030、FR-052、SC-009）。
3. `event_types[*].canonical_type` 必须 ∈ `EventType` 枚举；无法映射到既有枚举的条目必须显式标记待建，M1 不得对外定型。
   > [NEEDS CLARIFICATION: 交通包事件清单含"逆行/抛洒物/路面障碍"（设计文档 §2.4、T029），而事件 JSON 的 `type` 枚举只有 4 个值（§6.1、FR-031「至少覆盖」）。需在 006 中确定：扩充枚举，或这些条目仅以通用原语（方向异常/新增物体）+ `canonical_type: null` 登记为待建。]
4. `extend, never rename`：既有事件 id、参数键名只增不改名（006 FR-026）。

---

## 15. 实体关系图

```mermaid
erDiagram
    VIDEO_PROFILE ||--|| ANALYSIS_PLAN : "P0 体检后生成策略"
    VIDEO_PROFILE ||--o| FREE_SIGNAL_RESULT : "L0 全量免费信号"
    ANALYSIS_PLAN ||--o{ WINDOW : "按窗长/步长切窗"
    FREE_SIGNAL_RESULT ||--o{ CANDIDATE : "突变榜产出候选(source=free_signal)"
    WINDOW ||--o{ CANDIDATE : "滑窗命中产出候选(source=model_sweep)"
    WINDOW ||--o{ CONTROL_WINDOW_RESULT : "kind=control 的窗纳入对照"
    CANDIDATE ||--o{ GAP_TRIGGER : "升级由触发器驱动"
    CANDIDATE ||--o| EVENT : "P5 定型（escalate/near_miss）"
    EVENT ||--|{ ENTITY : "涉事实体(方位+颜色+车型)"
    EVENT ||--|| EVIDENCE : "三元组证据"
    EVIDENCE ||--o| MEASUREMENT : "measurement 可空=疑似"
    PROMPT_VERSION ||--o{ WINDOW : "版本引用"
    PROMPT_VERSION ||--o{ EVIDENCE : "model_quotes 标注版本"
    SCENARIO_PACK ||--o{ EVENT : "类型/严重度/双语文案词表"
    SCENARIO_PACK ||--o{ PROMPT_VERSION : "模板与版本引用+domain_terms"
    SCENARIO_PACK ||--o{ MEASUREMENT : "L4 判据与阈值"
    REPORT ||--o{ EVENT : "正文仅收 reportable=true"
    REPORT ||--|| BUDGET_LEDGER : "参数与成本章节"
    REPORT ||--|| CONTROL_WINDOW_RESULT : "已知局限/摘要引用基线"
```

ASCII 备用视图：

```text
VideoProfile ──1:1── AnalysisPlan ──1:N── Window ──N:1── VideoProfile
                                       │
                                       ├─(hit)──▶ Candidate ──0..1──▶ Event ──1:N── Entity
                                       │              │                 │
                                       │              └─1:N── GapTrigger │
                                       │                                └─1:1── Evidence ──0..1── Measurement
                                       └─(control)──▶ ControlWindowResult
FreeSignalResult ──1:N── Candidate(source=free_signal)
PromptVersion ──N:M── Window / Evidence.model_quotes / Report
ScenarioPack ──N:M── Event / PromptVersion / Measurement(L4 判据)
Report ──1:1── BudgetLedger / ControlWindowResult
```

---

## 16. 阶段 → 读写实体映射（P0-P6）

| 阶段 | 主要模块（plan.md / tasks.md） | 读 | 写 | 关键约束 |
|------|------------------------------|----|----|---------|
| **P0** 素材体检 | `pipeline/p0_profile.py`、`media/probe.py`、`media/transcode.py` | 输入视频文件 | `VideoProfile`、`AnalysisPlan` | 实测帧数定基准；差异报告；>300s 给分段决策或明确不支持（FR-001~005） |
| **P1** 广域初筛 | `pipeline/p1_sweep.py`、`signals/frame_diff.py`、`signals/ssim_dedup.py`、`media/frames.py` | `VideoProfile`、`AnalysisPlan`、`ScenarioPack.prompt_templates`、`PromptVersion` | `FreeSignalResult`、`Window[]`、`Candidate[]`、`ControlWindowResult`、`BudgetLedger`（增量） | **L0 必须先于任何模型调用**（FR-007）；免费候选不带定性（FR-008）；强制对照窗（FR-009）；相邻命中合并（FR-011） |
| **P2** 聚焦审问 | `pipeline/p2_focus.py` | `Candidate[]`（P1 产出）、`Window`、`ScenarioPack`（阈值/领域词）、`PromptVersion`（v-gap） | `Window[]`（P2 高 fps/宽）、`Candidate`（`decision`/`gap_triggers`/`confidence` 回填）、`GapTrigger[]` | 三选一决策 + 理由（FR-018）；目标档不跳档（FR-019）；伪影降档排除（FR-020）；档位有效性校验（FR-021） |
| **P3** 连续轨迹校验 | `pipeline/p3_continuity.py` | `Candidate[]`（`decision == escalate`）、`PromptVersion`（v-track）、`Event`（进行中的矛盾标记） | `Evidence.model_quotes[]`（连续版原话）、`Event.contradictions`、`Event.limitations`、`BudgetLedger`（增量） | 单次调用 ≤90 帧、超限降 fps 并记录（FR-022）；矛盾采信连续版（FR-023）；产出"一句话传记"（FR-024） |
| **P4** 定量验证（零 token，**与 P3 并行**） | `pipeline/p4_measure.py`、`signals/track.py`、`signals/phase_correlate.py`、`signals/gap_scan.py` | `Candidate[]`、`Window`、`ScenarioPack.l4_criteria` | `Measurement`（写入 `Evidence.measurement`）、`Event.limitations`（退化） | 三类测量全跑（FR-025）；`collision = 冲击转折 ∧ 间隙归零`（FR-027）；测量覆盖模型口供（FR-029） |
| **P5** 事件定型与 AR 标注 | `pipeline/p5_annotate.py` | `Candidate[]`、`Measurement`、`Evidence`、`ScenarioPack`（事件名/指引/严重度） | `Event`、`Entity`、事件 JSON 文件、标注视频、contact sheet | L4 未完成禁止定型 collision（FR-030）；实体锚定 + bbox 交叉校验（FR-032）；险情与事件标记区分（FR-035） |
| **P6** 报告生成 | `pipeline/p6_report.py`、`i18n/strings.py` | `Event[]`、`Entity`、`Measurement`、`Evidence`、`BudgetLedger`、`ControlWindowResult`、`PromptVersion`、`AnalysisPlan` | `Report`、`report.md`、`report.html` | 六章齐全（FR-036）；降级/局限全量入章（FR-037/038）；双语同源（FR-039）；措辞红线（FR-040） |
| **贯穿** | `pipeline/budget.py`、`llm/*`、`scenario/loader.py`、`prompts/registry.py` | `BudgetLedger`、`ScenarioPack`、`PromptVersion` | `BudgetLedger`（每次调用入账）、缓存文件 | 预算按分钟视频计量（FR-045）；降级链固定顺序（FR-046）；缓存键五元组（FR-047） |

---

## 17. 待澄清清单（跨文档）

1. `abnormal_stop` 的两级标签归属（§10 不变量 7）。
2. `L3a→L3c` 是否构成"跳档"（§6.2 不变量 2）。
3. 交通包事件清单（违停/逆行/抛洒物/路面障碍）与 `EventType` 四值枚举的映射关系（§14 不变量 3）。
4. `ControlWindowResult` 的模型文件归属（tasks.md T006-T012 未指定）——本文暂置于 `models/candidate.py`。
5. 设计文档 §6.1 示例角色文本（`A车(责任方初判)` / `B车(被撞方)`）与宪法产品红线冲突——本文以中性角色码为准（§11 不变量 4）。
6. 种子集真值口径差异：gt_v2 记 jilin 事件①为 4.6-5.8s，设计文档 §2.6 记 5.0-5.5s；videos 段记 `van_lane_change` 仅 20.0-26.0s，设计文档 §2.6 另记 ≈4.5-6s 未确认点。以 `eval/seed/gt_v2.yaml` 为评测口径（见 research.md 决策 11）。
