---
description: "Task list for 052 investigation-tool-reliability"
---

# Tasks: 052 勘查工具链可靠性修复

**Input**: Design documents from `/specs/052-investigation-tool-reliability/`

**Prerequisites**: plan.md ✅, spec.md ✅（含 2026-11-20 17:30 范围修订）, research.md ✅（R1–R8）, data-model.md ✅, quickstart.md ✅

**Organization**: 按用户故事分组；**批次结构是本 spec 的硬约束**（与 051/DSH 并行分工）：
- **Phase 2 安全批**：只动 DSH 未触碰文件（invocation / roles/verifier / planning_rail / question_facts / scene_guard），可立即执行；
- **Phase 3 排队批**：DSH 活跃文件（verify / core / runtime / agent_runtime），**阻塞条件 = 051 cube+豁免法落地 + 架构门禁转绿 + 050/051 波次已提交**；
- **Phase 4 验证批**：D2/D5 已移交 051，052 只保留验证判据。

**Tests**: 按 quickstart.md §1 明确要求（仓库质量门），每个缺陷先写失败测试再实现。

## Format: `[ID] [P?] [Story] Description`

- **[P]**: 可并行（不同文件、无未完成依赖）
- **[Story]**: 对应 spec.md 用户故事

---

## Phase 1: Setup（基线与协作前置）

- [x] T001 记录改动前基线：跑 `pytest tests/unit -q` 并把通过/失败数写入 `specs/052-investigation-tool-reliability/validation.md` 草稿；明确区分 DSH 遗留红项（架构 baseline 测试当前因 051 cube 评审为红，**安全批不依赖该门禁**，不修复不归因）
- [x] T002 启动安全批前 mtime 扫描确认无并发编辑：`find src/panoptes/agent/session/invocation.py src/panoptes/agent/roles/verifier.py src/panoptes/agent/harness/rails/planning_rail.py src/panoptes/agent/loop/question_facts.py src/panoptes/agent/scene_guard.py -mmin -5` 为空（DSH 协作纪律，结果记入 validation.md）

---

## Phase 2: 安全批（US1/US3a/US4/US8a —— DSH 未触碰文件）🎯 MVP

### User Story 1 - contact_sheet 证据引用去重 (P1)

**Goal**: ≥90s 分段粗扫不再因 `EvidenceRefs.uniqueItems` 被轨迹层拒绝（D1）。
**Independent Test**: `pytest tests/unit/test_artifact_refs_dedupe_052.py` 全绿——96 时间点/24 拼图信封无重复引用且 041 schema 校验通过。

- [x] T003 [P] [US1] 写失败测试 `tests/unit/test_artifact_refs_dedupe_052.py`：构造 96 时间点映射到 24 个 ArtifactRef 的 contact_sheet 观测（复现 `agent_runtime.py` `_frame_coverage` 的 `idx // panels_per_sheet` 展开形态），**走完整链路** `_frame_coverage 展开 → observation_envelope → append_trace_event（真实 JSON Schema 校验）`，断言 ① evidence 引用集合无重复且 `len(artifact_refs) == 24`；② `timestamps` 仍保留完整 96 个时间点、时间点→工件映射可由 `panels_per_sheet` 重建；③ 覆盖分区为 `sampled`；④ 不抛 `invalid_trace_event`。**先确认现状红**（重复引用被拒）
- [x] T004 [US1] `src/panoptes/agent/session/invocation.py`：`observation_envelope`（现 :218-224 区域）构造 artifacts 列表时按 `(kind, artifact_id)` 去重、保留首次出现顺序；不改 041 schema、不改 `agent_runtime._frame_coverage` 展开逻辑（依赖 T003 红）
- [x] T005 [US1] 回归确认：`pytest tests/unit/session tests/unit/test_trace_measurement_limit_051.py -q` 与既有 trace/writer 契约测试不回归；T003 转绿

### User Story 3a - 复核归一词表扩词 (P2 · DSH 未触碰的 roles/verifier.py 半部分)

**Goal**: judge 输出 verified/confirmed/支持等常见措辞不再解析失败（D3 前半）。
**Independent Test**: `pytest tests/unit/test_judge_alias_052.py` 全绿。

- [x] T006 [P] [US3] 写失败测试 `tests/unit/test_judge_alias_052.py`：对 `roles/verifier.parse_judgement` 逐一断言（按 data-model.md §4 词表）`verified/confirmed/yes/支持 → supported`；`不支持 → unsupported`；`partially supported/部分支持/无法判定/不能判定 → undecidable`；未识别词（如 "maybe"）→ `None`（不猜测，宪法 V）；既有 12 词零回归。**现状对新词全红**
- [x] T007 [US3] `src/panoptes/agent/roles/verifier.py`：`_JUDGE_ALIASES`（现 :140-146）按 data-model.md §4 扩词；同步更新该文件内词表注释双语说明（依赖 T006 红）

### User Story 4 - 覆盖缺口区间合并 (P2)

**Goal**: 拼接覆盖整段不再触发假缺口提示/重复观看（D4）。
**Independent Test**: `pytest tests/unit/test_planning_gap_merge_052.py` 全绿。

- [x] T008 [P] [US4] 写失败测试 `tests/unit/test_planning_gap_merge_052.py`：调 `TaskPlanningRail.build_hint_packet` 的区间判定输入（或抽出的纯函数）——① 已细看 {0–6, 4–10, 8–14, 12–16.6} 评估粗扫段 0–16.6：无 `coarse_only` 缺口（现状红：永真缺口）；② 仅 {0–10} 评估 0–16.6：仍如实产生 10–16.6 缺口（防合并漏报）；③ 空已细看集合：全部粗扫段都报缺口（现状保持）
- [x] T009 [US4] `src/panoptes/agent/harness/rails/planning_rail.py`：`build_hint_packet`（现 :104-119）判定改为**差集法**（2026-11-20 17:35 采纳外部 handoff 改进）：① `inspected_ranges` 排序 + 相邻/重叠合并（容差 0.25s）；② 对每个粗扫段计算被合并区间覆盖后的**残余子区间**，仅当存在长度 ≥1.5s 的真实残余时计入 gaps，且输出**精准残余子区间**（如 `10.0–16.6s`）而非整段（依赖 T008 红）

### User Story 8a - 事件词表补齐 + probe 重试 (P3 前半)

**Goal**: "有没有车祸/暴力/持刀伤人"同义问法命中开放探索；场景探测不被单次瞬时错误误杀（D8 前半）。
**Independent Test**: `pytest tests/unit/test_event_terms_052.py` 全绿 + scene_guard 既有测试不回归。

- [x] T010 [P] [US8] 写失败测试 `tests/unit/test_event_terms_052.py`：对 `loop/question_facts.mentions_event` 逐词断言新增词命中——zh：车祸/暴力/持刀/伤人/打人/群殴/袭击/抢劫/坠落/人流/客流；en：car accident/violence/assault/attack/robbery/brawl/crowd flow/passenger flow/fall from height/armed/knife；既有词（撞车/打架/fight/crash…）零回归；`asks_open_question` 双命中语义不变
- [x] T011 [US8] `src/panoptes/agent/loop/question_facts.py`：`EVENT_TERMS`（现 :121-127）按 spec FR-008 追加（zh/en 同批、extend-never-rename，只增不改不删）（依赖 T010 红）
- [x] T012 [P] [US8] `src/panoptes/agent/scene_guard.py`：场景 probe 的 `RunConfig`（现 :99 区域）`max_retries=0 → 1`；"判定失败一律放行"语义不动；补 1 条单测（mock 一次 5xx 后探测成功 → 正常缓存结论；两次失败 → 仍放行）进 `tests/unit/test_event_terms_052.py` 或既有 scene_guard 测试文件

**Checkpoint（安全批收口）**: `pytest tests/unit -q` 相对 T001 基线零新增失败；按主题分组提交安全批（禁 `git add -A`）；**不跑架构门禁**（当前红属 051 评审中，非本批变更）。

---

## Phase 3: 排队批（US3b/US6/US7/US8b —— DSH 活跃文件）

**⚠️ 阻塞条件（T014 前逐项确认并记 validation.md）**：① 051 cube 修复与豁免法已落地（`var/regression_cube_fix.log` 收尾、架构门禁 `check_session_architecture.py --check` 转绿）；② 050/051 波次已按主题提交（`git log` 确认）；③ mtime 扫描确认 DSH 不再编辑本批文件。

- [x] T014 [US3] `src/panoptes/agent/session/verify.py`：`_parse_judge_response`（现 :1202-1260）改逐 aspect 容错——单个 aspect 的 content/reasoning 解析失败 → 该 aspect 记 `{"content":"undecidable","reasoning":"undecidable"}`，其余 aspect 保留；整体结构非法（非 Mapping / 无 aspects / aspect 项非 Mapping）仍返回 `None`。同文件补测试 `tests/unit/test_judge_tolerance_052.py`：混合 aspects（1 个乱措辞 + 2 个正常）→ 2 个保留 1 个 undecidable；全坏 → 整体 None 语义不变
- [x] T015 [US6] `src/panoptes/agent/core.py`：`_infer_session_claim_types`（现 :1634 计数行）计数触发修复双管齐下（2026-11-20 17:35 增补）：① 裸子串 `"count"` 收敛为短语级匹配（`\bhow many\b`、`\bcount (of|the|number)\b`、`counting` + 既有中文词族零改动）；② 匹配前剥离输出模板区（`Output:` / `Table N` 表头行 / `| ... |` 结构段），只基于真实任务指令段推断。同提交补测试 `tests/unit/test_claim_type_wording_052.py`：提示词含表头 `Table 2 | Incident Type | Count` 且无计数问法 → 不产生 `unique_entity_count`；`how many people` / `多少人` → 仍命中（不回归）
- [x] T016 [US7] `src/panoptes/agent/session/runtime.py`：`_live_completion_evaluator`（现 :2627-2667）——① `known_rems` 为空（余额不可知）时不再跳过：照常评估 `_short_clip_uninspected_gaps` 与 `_long_clip_completion_gap`；② 剩余已知且 `<3` 且存在缺口 → 返回 `partial`（理由注明预算不足以补看），**任何存在缺口的分支不得返回 `answered`**。`tests/unit/session/test_stop_policy.py` 追加 2 场景（余额未知+缺口→非 answered；<3+缺口→partial 含未看声明）
- [x] T017 [US8] `src/panoptes/agent/agent_runtime.py`：观察主调用 `RunConfig`（现 :2042-2047 区域）`max_retries=0 → 1`（只读幂等；两次失败仍如实 `vision_failed`，hint 文案不变）；补 mock 单测（一次 5xx → 重试成功拿证据；两次 5xx → 失败路径不变）
- [x] T018 排队批门禁收口：`pytest tests/unit tests/contract -q` 全绿；`python scripts/check_session_architecture.py --check --tree WORKTREE` ——预期 `session/runtime.py` 指纹变化，按 043 流程在 `specs/043-unified-investigation-session/contracts/architecture-baseline.json` 显式登记评审（理由：D7 完成门收口）；`handle_turn` if 分支数不增；`python scripts/dispatch_fingerprint.py --check` 不变（dbc4c5f9）
- [x] T027 [US7] [FR-012] `src/panoptes/agent/session/service.py`：复核重入墙钟预算动态缩放（2026-11-20 17:35 采纳 handoff W1-A4）——`InvestigationSession.__init__` 增 `reentry_wall_budget_s: float | None = None`（显式传参严格优先，兼容单测注入小超时）；`_drive()`（现 :1532 区域）未显式指定时取 `max(370.0, contract_wall_s × 0.85)`。**MUST NOT 改 `handle_turn`**。补单测：wall_s=1800 且已耗时 544s → 允许重入；显式传 10.0 且耗时 15s → 拒绝
- [x] T028 [US7] [FR-013] 纯文本早退兜底（2026-11-20 17:35 采纳 handoff W1-B2）：`src/panoptes/agent/session/runtime.py`（ReAct 结束兜底，现 :2939 区域）+ `src/panoptes/agent/harness/rails/completion_rail.py`（拦截后纠正 steering）——模型仅输出过渡话术（<80 字符、无时间戳、无工具调用）且本轮已有 ≥2 条有效观察时，MUST 触发 `_synthesize_partial_wrapup` 合成完整答案，MUST NOT 把"收到，马上…"类话术交付用户。补单测 mock 过渡短句 → 触发合成

---

## Phase 4: 移交项验证批（US2/US5 —— 051 承接，052 只验证不实现）

- [ ] T019 [US2] D2 验证（依赖 051 cube fix 落地 + 平台重启）：复用 `scripts/sc006_subway_*.py` 同核心路径地铁重跑，判据 SC-001——`invalid_trace_event`=0、`unsafe_trace_payload: canonical_bytes`=0（对照基线 76）、≥90s 分段 contact_sheet 全部成功、未细看占比 ≤23% 且残余未看可归因（模型/预算而非工具被拒）；结果与归因如实记 `validation.md`
- [ ] T020 [US5] D5 验证（依赖 051 豁免法落地）：单模型档案真实回归确认——不再出现"三层全 supported 但 `body_eligible=False` 且原因仅为同模型"（SC-003）；同时确认 `negative`/`mechanism` 类命题仍要求独立复核（保守行为保持）；结果记 `validation.md`
- [ ] T021 三样片真实网关回归（依赖 Phase 2+3 全部落地 + 平台重启）：地铁（T019）/162s 暴力（复核与终态）/16.6s 事故（**假缺口提示=0**、同窗重复细看对照基线 4–6s×11 / 13–16.6s×7 下降，provisional 如实报数）；全部结果按宪法 V/VI 口径记 `validation.md`，**不宣称准确率**（无 GT）

---

## Phase 5: Polish & 收口

- [ ] T022 [P] 双语检查：`python scripts/check_i18n.py` missing=0（本批预期无新增用户可见字符串；如实现中新增任何文案，zh/en 同批补齐）
- [ ] T023 dispatch 指纹终检：`python scripts/dispatch_fingerprint.py --check` 输出不变（dbc4c5f9）；若意外变化 → 停下排查（宪法 X 红线）
- [ ] T024 撰写 `specs/052-investigation-tool-reliability/validation.md`：三层结果（离线单测逐缺陷 / 门禁含 baseline 评审记录 / 真实回归对照表）+ 与 051/DSH 分工边界声明（D2/D5 验证结果引用而非重复实现）
- [ ] T025 更新 `specs/_registry/README.md`：052 状态行（任务完成度）+ 变更日志条目（安全批/排队批/验证批落地情况，含"架构门禁红属 051 评审中"的协作记录）
- [ ] T026 按主题分组提交：安全批（T003–T012）/ 排队批（T014–T018）/ 验证与文档（T019–T025）分开提交；提交信息说明缺陷编号（D1/D3/D4/D6/D7/D8）；**禁 `git add -A`**（多会话工作区）

---

## Dependencies & Execution Order

### Phase Dependencies

- **Phase 1** → 无依赖，立即执行
- **Phase 2（安全批）** → 依赖 Phase 1；**四个故事相互独立可并行**（不同文件）
- **Phase 3（排队批）** → **阻塞于外部条件**（051/DSH 落地 + 门禁转绿 + 050/051 提交），与 Phase 2 无代码依赖但必须时序隔离（同文件 DSH 活跃）
- **Phase 4（验证批）** → T019/T020 依赖 051 对应修复落地；T021 依赖 Phase 2+3 全部完成 + 平台重启
- **Phase 5** → 依赖 Phase 2（最低）～ Phase 4（完整收口）

### User Story Dependencies

- US1 / US3a / US4 / US8a：完全独立（安全批内并行）
- US3b（T014）：依赖 T007 词表落地后语义更完整，但文件不同可并行；容错测试应覆盖扩词后的新映射
- US6/US7/US8b：相互独立，仅共享"排队批阻塞条件"
- US2/US5：052 内零实现任务，纯验证

### Parallel Opportunities

```bash
# 安全批四个故事的失败测试可同时启动（不同文件）：
Task T003: tests/unit/test_artifact_refs_dedupe_052.py
Task T006: tests/unit/test_judge_alias_052.py
Task T008: tests/unit/test_planning_gap_merge_052.py
Task T010: tests/unit/test_event_terms_052.py
# 对应实现 T004/T007/T009/T011 各自依赖自己的测试先红；T012 与 T010/T011 并行（scene_guard 独立文件）
```

---

## Implementation Strategy

### MVP First（安全批 only）

1. Phase 1 基线（T001–T002）
2. Phase 2 全部（T003–T012，四故事可并行）
3. **STOP and VALIDATE**：`pytest tests/unit -q` 相对基线零新增失败 → 提交安全批
4. 此时 D1/D3a/D4/D8a 四个用户可见缺陷已修复，独立可交付

### Incremental Delivery

1. 安全批（MVP）→ 提交
2. 排队批（等 051 信号）→ 提交 + baseline 评审
3. 验证批（D2/D5 判据 + 三样片回归）→ validation.md
4. 收口（Phase 5）

### 协作纪律（多会话工作区硬约束）

- 排队批启动前必须完成三项前置确认（见 Phase 3 阻塞条件）并留痕 validation.md
- 不修改 `specs/051-*`（DSH 名下）与本批无关的未提交文件
- 提交按主题分组，禁 `git add -A`

---

## Notes

- [P] = 不同文件且无未完成依赖
- [Story] 映射 spec.md 用户故事（含范围修订后的 US2/US5 = 纯验证）
- 每个实现任务依赖其失败测试先红（quickstart §1 表格是断言依据）
- 中断点：任一 Checkpoint 可停下独立验收；安全批与排队批之间是**外部依赖断点**（等 051），不是代码依赖
