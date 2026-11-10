# Tasks: 外部锚点评测（External Anchor Evaluation）

**Input**: Design documents from `specs/042-eval-external-anchor/`

**Prerequisites**: [plan.md](./plan.md)（必需）、[spec.md](./spec.md)（21 FR / 9 SC / US1–US3）、[design.md](./design.md)（D1–D6 与指标定义）

**Tests**: 不额外发明测试。本清单里的测试只有三类，均由规格或宪法要求：① 确定性计算必须有单测（宪法质量门：映射/判分/配对/洗牌）；② 报告契约（SC-002/SC-007/SC-008）；③ 许可红线（AGENTS.md + 本 spec 的 CC BY-NC 约束）。真实网关/真实媒体运行**不进默认 CI**。

**Organization**: 按 Phase 1 Setup → Phase 2 Foundational → US1 → US2 → US3 → Polish 排列；US 阶段按 spec 的优先级（US1 P1 → US2 P1 → US3 P2）。

> **完成语义**：全部任务均为 `- [ ]`。勾选只表示"实现与对应验收已做"，**不表示** SC 阈值已达标；SC-003/004/005/009 的结论一律以 `validation.md` 的实测为准，阈值仍是 provisional。

## Format: `[ID] [P?] [Story] Description`

- **[P]**: 不同文件、无未完成依赖、可并行
- **[Story]**: US1 / US2 / US3；Setup、Foundational、Polish 不加
- 每条任务都带精确文件路径与覆盖的 FR/SC

## Path Conventions

- 单仓 Python：`src/`、`scripts/`、`tests/`、`eval/` 在仓库根
- 规格与产物：`specs/042-eval-external-anchor/`；运行时数据：`var/anchors/tempcompass/`（不入库）
- Python 3.11+；不新增语言运行时

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: 目录、许可声明、忽略规则、依赖与脚本骨架；不写业务逻辑。

- [ ] T001 [P] 建立 `eval/anchor/README.md`（CC BY-NC 4.0、仅内部评测、不重分发、不构成产品准确率声明）与 `eval/anchor/prompt_v1.md`（锚点模式模板：列出选项、要求"直接给选项字母 + 本段证据时间"、版本号 `anchor-prompt@1.0`、zh/en 双行）（FR-003, FR-006, FR-018）
- [ ] T002 [P] 在 `.gitignore` 显式加入 `var/anchors/` 与注释（不依赖既有 `var/*`），验收：`git check-ignore -v var/anchors/tempcompass/videos/x.mp4` 命中（FR-002, SC-008）
- [ ] T003 [P] 新建 `tests/unit/test_anchor_boundary.py`：断言 `git ls-files var/anchors` 为空、`src/panoptes/{agent,pipeline,platform,scenario}` 不 import `panoptes.eval.anchor`、`src/panoptes/eval/anchor.py`（存在时）不 import `panoptes.llm`（FR-005, FR-008，许可红线 L1–L3）
- [ ] T004 [P] 在 `pyproject.toml` 增加可选依赖组 `anchor = ["pyarrow>=15"]`，并约定 parquet 读取缺失时由 `scripts/eval_anchor.py` 报明确安装提示、不得静默跳过题目（FR-001）
- [ ] T005 新建 `scripts/eval_anchor.py` 骨架：子命令 `prepare / items / run / score / report / replay / citation`，`--help` 可用、`--dry-run` 不触网不写数据（FR-001, FR-012）

**Checkpoint**: 目录与声明就绪，可进入数据与判分地基。

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: 数据落地、题表、映射、判分、报告与契约测试。任何用户故事开始前必须完成。

**⚠️ CRITICAL**: 本阶段不完成，US1–US3 的"数字"都不可信（题表错、判分错、报告缺口径）。

- [ ] T006 [P] 在 `src/panoptes/eval/anchor.py` 定义 manifest 读写与数据集版本：下载溯源复用 `SOURCE.json`（URL/时间/许可/文件 hash），manifest 记 `dataset version/commit`、四类题计数、视频数、manifest sha256；hash 复用 `src/panoptes/eval/fingerprint.py::data_sha256`（FR-001, FR-004）
- [ ] T007 [P] 在 `scripts/fetch_datasets.py` 登记 `tempcompass` 条目：`base=https://huggingface.co/datasets/lmms-eval/TempCompass/resolve/main/`、文件清单先用 HF API 实测后固定（4 个 parquet + `tempcompass_videos.zip`）、`usage_tier=dev`、`license_original="CC BY-NC 4.0（仅学术研究）"`、`dest="anchors/tempcompass"`，并让 `cmd_get/cmd_verify` 支持 per-entry `dest`（FR-001, FR-003）
- [ ] T008 在 `scripts/eval_anchor.py prepare` 解压 `tempcompass_videos.zip` 到 `videos/`，校验文件数/尺寸与 `SOURCE.json` 一致，并用 `src/panoptes/media/probe.py::probe` 抽查 ≥10 条可解码；缺文件即中止并打印缺哪个（FR-004）
- [ ] T009 在 `scripts/eval_anchor.py items` 把 parquet 规范化为 `items.jsonl`（`item_id/task/dim/question/options/answer_key/video/pair_id`），字段缺失跳过并计数；`--schema-dump` 把列名与 3 行样例写入 `eval/anchor/SCHEMA.md`（纯文本、无原始数据）（FR-009）
- [ ] T010 在 `src/panoptes/eval/anchor.py` 实现 `parse_choice` 三级规则：行首选项字母 / "答案：X" / 选项规范化字符串全等；多字母或歧义一律 `refusal`，不猜第一个；yes-no 用同一规则体系（是/否/yes/no）（FR-006, FR-008）
- [ ] T011 在 `src/panoptes/eval/anchor.py` 实现判分汇总：`acc / refusal_rate / pair_acc / same_answer_rate / evidence_rate / by_dim / shuffle / cost`，键名与 design §5 一致；分母=全部题，拒答与 error 都算错，不丢样本（FR-007, FR-012, FR-013, FR-014, FR-015, FR-020）
- [ ] T012 在 `src/panoptes/eval/anchor.py` 实现 `render_report`：首屏三行对照 + 许可头 + 四指标 + 分维度 + 证据覆盖率 + 洗牌 + 成本 + 已知局限；证据覆盖率必须附脚注（由回答契约强制，不是独立质量指标）；固定措辞 zh/en 双行常量（FR-003, FR-012, FR-014, FR-016, FR-018）
- [ ] T013 新建 `eval/anchor/comparison_sources.json`：三行来源与取值（外部行运行时填；内部行 `0/5` + 括注"4 段正样本均未定型、1 段负样本 0 事件正确"、来源 `specs/002-agent-runtime/validation-2026-10-20.md`；窗口级 `4/4`、`independent=false`、来源 `specs/025-unified-entry-eval/validation.md`；缺失=`null`）（FR-016, FR-017）
- [ ] T014 [P] 新建 `tests/unit/test_eval_anchor.py`：映射（行首/"答案："/全等/多字母→拒答）、拒答计错、error 计错、配对缺一、双拒答计"相同"、`|洗牌差|>5pp` 标记、token 缺失标 unknown（FR-006, FR-007, FR-012, FR-013, FR-015）
- [ ] T015 [P] 新建 `tests/contract/test_anchor_report.py`：`metrics.json` 必需键、报告必需章节（四指标/分维度/证据覆盖率/三行/许可头）、内部指标为 `null` 时渲染"未测"（SC-002, SC-007, SC-008）

**Checkpoint**: 注入假 predictions 即可离线产出完整 `metrics.json` + `report.md`。

---

## Phase 3: User Story 1 - 平台负责人：第一次能拿出"不是自己批的卷子" (Priority: P1) 🎯 MVP

**Goal**: 用现有勘查入口把外部题跑通，产出逐题记录、acc/拒答率，并证明同配置可复现。

**Independent Test**: 用已下载数据 + `replay` 连续判分两次差异为 0；有网关时同配置真实重跑 `acc` 差 ≤1pp（超出标"不稳定"，见 SC-006）。

- [ ] T016 [US1] 在 `scripts/eval_anchor.py run` 调既有入口 `panoptes.agent.loop.service.run_once(db=None, ...)`（video/rel_path/resolved 范式照 `scripts/eval_investigation_qa.py`），逐题追加写 `var/anchors/tempcompass/runs/<run_id>/predictions.jsonl`，已存在题号跳过、`--force` 重跑（FR-005, FR-009）
- [ ] T017 [US1] 补全逐题记录字段（video_id/dim/question/answer_text/choice/refusal/wall_s/tokens_in/tokens_out/tokens_unknown/evidence_frames/error），失败题写同一文件不丢；evidence_frames 取 `answer.claims[].evidence` 的 `frame_range` 与时间区间；写入 `src/panoptes/eval/anchor.py` 的记录器与 `var/anchors/tempcompass/runs/<run_id>/predictions.jsonl`（FR-009, FR-020, SC-005）
- [ ] T018 [US1] 产出 `run.json` 配置快照：模型 label/快强档、preset、prompt 版本与 sha256、工具开关、抽样方式、数据集 manifest hash、git commit（FR-010）
- [ ] T019 [US1] 实现 `--sample 300 --seed N --sample-by dim` 分层抽样，抽样结果与每维 n 写入 `run.json` 与报告；禁止抽样跑完后改口称"全量"（SC-001）
- [ ] T020 [US1] 实现 `scripts/eval_anchor.py replay`：只读已有 `predictions.jsonl` 重跑判分，零网络；用于验证判分确定性与离线复现（SC-001, SC-006）
- [ ] T021 [US1] 在 `scripts/eval_anchor.py` 实现 `score --compare <run_a> <run_b>`：输出总 `acc` 差与逐维差，>1pp 标"不稳定"并列出可能原因（模型抖动/超时/拒答波动）（FR-021, SC-006）
- [ ] T022 [US1] 用真实网关分批首跑 300 题（可断点续跑）并产出 `report.md`，把实测数字、抽样方式与未跑项写入 `specs/042-eval-external-anchor/validation.md`；无模型时记 `BLOCKED(no_model)` 不给分（SC-001, SC-002）
- [ ] T023 [US1] 新建 `tests/integration/test_eval_anchor_pipeline.py`：3 题 fixture（`tests/fixtures/anchor/items_min.jsonl`）+ 注入假 runner，零网络跑通 items→predictions→score→report，断言拒答计错、缺对不丢、三行表存在（SC-002, SC-007）

**Checkpoint**: 外部卷子有第一份可复现的成绩单。

---

## Phase 4: User Story 2 - 客户/评审：凭什么说你们真的在看"时间" (Priority: P1)

**Goal**: 用同题同视频的单帧基线作对照组，报出 `pair_acc` 与 `same_answer_rate`，并给出分维度对照与洗牌结果。

**Independent Test**: 同一批 300 题产出两组 `pair_acc`/`same_answer_rate`，差值可手工复算；`baseline_1frame` 块与主表并存。

- [ ] T024 [US2] 在 `src/panoptes/agent/loop/service.py` 给 `run_once` 增 `single_frame_t: float | None = None`：命中时只执行一次 1 帧 `focus`（`src/panoptes/media/frames.py::extract(max_frames=1, dedup=False)`），仍走 `transitions.answer` 同一契约；默认 None 不影响既有调用（FR-005, FR-011）
- [ ] T025 [US2] 在 `scripts/eval_anchor.py run --baseline-1frame --at mid` 实现基线臂：同题/同视频/同 prompt/同 preset，取中点帧，写 `predictions-1frame.jsonl`；断言主臂调用不含 `single_frame_t`（FR-011）
- [ ] T026 [US2] 在 `scripts/eval_anchor.py items` 落冲突对 `pair_id`：依据 parquet 原始对字段或数据集官方构造规则（同一素材的正放/倒放/变速/换序），规则写 `eval/anchor/SCHEMA.md`；不得由"答案相同"反推配对（FR-012, SC-003）
- [ ] T027 [US2] 在 `src/panoptes/eval/anchor.py` 实现 `pair_acc`（两段都对）与 `same_answer_rate`（映射后选项 token 相同；双拒答计相同），缺一段记 `pair_missing` 单列不丢（FR-012, SC-003, SC-004）
- [ ] T028 [US2] 在 `src/panoptes/eval/anchor.py` 增加单帧对照节：`pair_acc` 差、`same_answer_rate` 差、逐维对照；任何维度低于基线必须逐条列出并解释，不许只报平均（FR-013, FR-019）
- [ ] T029 [US2] 在 `scripts/eval_anchor.py` 实现选项重排（`--shuffle-seed`）、在 `src/panoptes/eval/anchor.py` 实现答案键重映射与 `delta_pp`：同一批题再跑一次，`|delta|>5pp` 记"存在位置偏见风险"（FR-015）
- [ ] T030 [US2] 用真实网关跑单帧基线（同 300 题集），数字写入 `validation.md`；SC-003 不到 15pp 或 SC-004 不成立时报告写"未证明跨时优势"，不调阈值迁就（SC-003, SC-004）
- [ ] T031 [US2] 用真实网关跑选项洗牌对照（同 300 题集），报 `delta_pp` 与位置偏见标记，数字写入 `validation.md`（FR-015）

**Checkpoint**: "跨时推理"这个卖点有了可证伪的实验（无论正负结果）。

---

## Phase 5: User Story 3 - 研究员：外部成绩与内部 0/5 同表并存 (Priority: P2)

**Goal**: 报告首屏三行对照，每行标 GT 来源与独立性；对外口径固定，引用可被 lint 拦住。

**Independent Test**: 内部指标全部置空时，报告首屏显示"未测"；`scripts/check_anchor_citations.py` 在仓库当前状态零违规退出。

- [ ] T032 [US3] 在 `src/panoptes/eval/anchor.py` 的 `render_report` 与 `metrics.json.comparison_table` 输出三行（外部/内部/窗口级），每行带 `gt_source` 与 `independent`；内部未测渲染"未测"（FR-016, FR-017, SC-007）
- [ ] T033 [US3] 在 `src/panoptes/eval/anchor.py` 固化口径常量 `LABEL_ZH/LABEL_EN`（"外部基准上的选择题准确率" / "multiple-choice accuracy on an external benchmark"），并在报告中禁止等同事件召回率或产品准确率（FR-018）
- [ ] T034 [P] [US3] 新建 `scripts/check_anchor_citations.py`：扫描 `docs/**/*.md` 与根 `*.md` 中的锚点数字，缺拒答率/单帧基线/许可声明任一项即非零退出；零命中视为通过（FR-019, SC-008）
- [ ] T035 [US3] 实现 `scripts/eval_anchor.py citation`：只产出含"外部 acc + 拒答率 + 单帧基线对照 + 许可声明 + 数据集版本"的 `citation.md` 片段，缺任一字段即报错不产出（FR-019, SC-008）

**Checkpoint**: 对外引用不再是口头保证，而是有片段与 lint 的产物。

---

## Phase 6: Polish & Cross-Cutting Concerns

**Purpose**: 全量、成本、阈值回填、文档现状与最终门禁。

- [ ] T036 跑全量 1580 题（可断点续跑、分批），产出 `var/anchors/tempcompass/runs/<run_id>/report.md`；抽样集与全量集不得混称（SC-001）
- [ ] T037 成本收口：由 300 题均值外推全量总时长/token（`scripts/eval_anchor.py report --estimate-full`），全量后对比实际；误差 >20% 修正模型并写入 `validation.md`（FR-020, SC-009）
- [ ] T038 阈值回填：用实测值回填 `specs/042-eval-external-anchor/validation.md` 与报告中的 SC-003/004/005/009 结论；不达标的写"未证明/未达标"，不改 spec 的 provisional 定义（SC-003, SC-004, SC-005, SC-009）
- [ ] T039 更新文档现状：`AGENTS.md` 增"042 外部锚点"条目（实跑数字/未跑项/CC BY-NC 边界）、`specs/README.md` 与 `specs/_registry/README.md` 的 042 状态改为实情（FR-018）
- [ ] T040 最终门禁：`ruff check src tests`、`pytest tests/unit tests/contract -q`、`pytest tests/integration/test_eval_anchor_pipeline.py -q`，并跑 `scripts/check_anchor_citations.py` 与 `git ls-files var/anchors`（须为空）（FR-002, SC-008）
- [ ] T041 在 `specs/042-eval-external-anchor/validation.md` 写"未验证项"：yes-no 子集未跑、caption 类未做、第二 benchmark 未做、全量/单帧基线的实际覆盖范围、离线推理仍依赖模型档案（宪法 V，不产 FR/SC 数字）

**Checkpoint**: 报告可对外引用（带局限），负结果也保留。

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: 无依赖，可立即开始
- **Foundational (Phase 2)**: 依赖 Setup；**阻塞** US1–US3
- **US1 (Phase 3)**: 依赖 Phase 2
- **US2 (Phase 4)**: 依赖 Phase 2 与 US1 的 `run`（要有可比的 predictions）
- **US3 (Phase 5)**: 依赖 Phase 2 的报告渲染骨架；引用 lint 可在 US1/US2 期间先写
- **Polish (Phase 6)**: 依赖 US1–US3 的真实运行结果

### Within Each User Story

- 先跑通记录与配置（T016–T018），再抽样/复跑（T019–T021），最后真实运行（T022）与离线集成测试（T023）
- 基线参数（T024）先于基线臂（T025）；配对（T026）先于配对指标（T027）；对照节（T028）先于洗牌（T029）；基线真实运行（T030）先于洗牌真实运行（T031）
- 三行（T032）与口径（T033）先于 citation 片段（T035）；lint（T034）可与它们并行

### Parallel Opportunities

- Phase 1 的 T001–T004 文件互不重叠，可并行；T005 依赖 T001 的模板名与 T004 的依赖约定
- Phase 2 的 T006（`anchor.py`）与 T007（`fetch_datasets.py`）可并行；T014 与 T015 两个测试文件可并行
- Phase 5 的 T034（新脚本）可与 T032/T033 并行
- 其余任务共享同一文件（`scripts/eval_anchor.py` 或 `src/panoptes/eval/anchor.py`），按顺序做

---

## Implementation Strategy

### MVP First

1. Phase 1 + Phase 2 → 注入假 predictions 就能出完整报告（证明判分与契约正确）
2. Phase 3 → 300 题真实首跑（第一份外部成绩）
3. **STOP & VALIDATE**：逐题记录可复核、replay 差异 0
4. Phase 4 → 单帧基线 + 配对指标（这是本规格唯一真正有价值的产出）
5. Phase 5 → 三行对照与引用门禁；Phase 6 → 全量与回填

### 诚实边界（贯穿所有任务）

- 任何"未跑""无模型""映射失败"都进记录与局限，**不得**用 0 分、空行或平均分掩盖
- SC-003 的 ≥15pp 是 provisional，不是承诺；达不到就写"未证明跨时优势"
- 数据与权重不入库；锚点代码不进产品路径；报告头永远带 CC BY-NC 声明

---

## 需求覆盖索引（供 `/speckit-analyze` 逐条对账）

| 需求 | 覆盖任务 |
|---|---|
| FR-001 可复现数据获取 | T004, T005, T006, T007 |
| FR-002 数据不入库 | T002, T040 |
| FR-003 许可登记与报告声明 | T001, T007, T012 |
| FR-004 完整性校验 | T006, T008 |
| FR-005 复用入口、不新增分发 | T003, T016, T024 |
| FR-006 锚点提示与映射失败=拒答 | T001, T010, T014 |
| FR-007 拒答计错并单列 | T011, T014 |
| FR-008 规则判定、禁 LLM 裁判 | T003, T010 |
| FR-009 逐题记录字段 | T009, T016, T017 |
| FR-010 配置快照可复现 | T018 |
| FR-011 单帧基线 | T024, T025 |
| FR-012 四项指标 | T005, T011, T012, T014, T026, T027 |
| FR-013 分维度报告 | T011, T014, T028 |
| FR-014 证据覆盖率 | T011, T012 |
| FR-015 选项洗牌对照 | T011, T014, T029, T031 |
| FR-016 首屏三行对照 | T012, T013, T032 |
| FR-017 未测写"未测" | T013, T032 |
| FR-018 固定对外措辞 | T001, T012, T033, T039 |
| FR-019 引用必须带拒答率与基线 | T028, T034, T035 |
| FR-020 成本可查询 | T011, T017, T037 |
| FR-021 重跑稳定性与归因 | T021 |
| SC-001 离线/抽样跑通并出逐题记录 | T019, T020, T022, T036 |
| SC-002 报告完整性 | T015, T022, T023 |
| SC-003 pair_acc 高于基线（provisional） | T026, T027, T030, T038 |
| SC-004 same_answer_rate 低于基线 | T027, T030, T038 |
| SC-005 证据覆盖率 | T017, T038 |
| SC-006 两次重跑 ≤1pp | T020, T021 |
| SC-007 三行表 100% 存在、未测可见 | T015, T023, T032 |
| SC-008 许可声明与引用门禁 | T002, T015, T034, T035, T040 |
| SC-009 单题成本与全量预估 | T037, T038 |
