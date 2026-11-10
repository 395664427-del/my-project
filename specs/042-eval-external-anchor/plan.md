# Implementation Plan: 外部锚点评测（External Anchor Evaluation）

**Branch**: `042-eval-external-anchor` | **Date**: 2026-11-09 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `/specs/042-eval-external-anchor/spec.md`；技术决策以 [design.md](./design.md) 的 D1–D6 与四个指标定义为准。

**Note**: 本轮只补 `plan.md` 与 `tasks.md`；`spec.md`、`design.md`、`checklists/` 未改动。design.md 已定的决策（只用一个 benchmark、锚点模式提示词、拒答计错、单帧基线、洗牌对照、数据不入库）**原样沿用**，本计划不另立决策，只把它们落成可执行的技术路径与检查。

---

## Summary

装一把不是自己造的尺子：把 TempCompass（CC BY-NC 4.0，仅学术研究）的题与视频下载到本机 `var/anchors/tempcompass/`，用**现有勘查入口**（`panoptes.agent.loop.service.run_once`，与 `scripts/eval_investigation_qa.py` 同一条调用范式）逐题跑；再跑一次**同入口的单帧基线**；产出逐题记录、`acc / refusal_rate / pair_acc / same_answer_rate`（外加分维度、证据覆盖率、洗牌差、成本）与**首屏三行对照表**（外部锚点 / 内部 0/5 / 窗口级 GT）。

MVP 是「300 题抽样 + 单帧基线 + 可对外引用的报告」；全量 1580 题是收口任务，不是前置。本规格只**测量**：不改系统行为、不新增意图/任务分发分支、不改原语、不新增数据库表、不迁移。

所有 SC 阈值（尤其 SC-003 的 ≥15pp）都是 **provisional**：由首轮实测回填到 `validation.md`，达不到就写「未证明跨时优势」，不得把目标值写成已达标。

---

## Technical Context

**Language/Version**: Python 3.11+（仓库既定；不新增语言运行时）

**Primary Dependencies**:
- 既有：`panoptes.agent.loop.service.run_once`（勘查入口）、`panoptes.media.frames.extract`（抽帧）、`panoptes.media.probe.probe`（解码体检）、`panoptes.platform.modelconfig`（模型档案解析）、`panoptes.eval.fingerprint`（`data_sha256` / `digest`）、`requests`（已装）。
- 新增**可选**依赖：`pyarrow`（只读 parquet）。放进 `pyproject.toml` 的 optional extra `anchor`，不进基础镜像；缺失时脚本报明确的安装提示，**不得**静默跳过题目。
- 下载复用 `scripts/fetch_datasets.py` 已有的 `curl -C -` 断点续传、`SOURCE.json`（URL/时间/sha256/许可）与 `--accept-research-only` 许可闸门；只新增一条数据集登记与 per-entry `dest` 支持。

**Storage**:
- 只写文件系统：`var/anchors/tempcompass/{parquet,videos}/`、`manifest.json`、`items.jsonl`、`runs/<run_id>/{run.json,predictions.jsonl,predictions-1frame.jsonl,metrics.json,report.md,citation.md}`。
- **不建表、不迁移、不写平台库**（`run_once(db=None)`，与 `eval_investigation_qa.py` 一致）。
- `var/anchors/` 显式进 `.gitignore`；仓库内只允许脚本、`README`、提示词模板、来源说明与 `SCHEMA.md`（纯文本，无原始数据）。

**Testing**: pytest（`tests/unit`、`tests/contract`、`tests/integration`）；真实网关与真实媒体运行**不进默认 CI**；集成测试用注入的假 runner + 3 题文本 fixture，零网络、零视频。

**Target Platform**: 开发者本机 macOS/Linux（单机，无 GPU 要求）；推理经已配置的 OpenAI 兼容模型档案。**「离线」只承诺数据与判分不依赖网络**，不承诺没有模型也能出分（无模型记 `BLOCKED(no_model)`，不给 0 分）。

**Project Type**: 单仓 Python 项目内的「离线评测装置」；主体在 `scripts/` + `src/panoptes/eval/`，不碰产品运行时。

**Performance Goals**: 不预设未经验证的目标值。单题耗时/token 以实测记录；全量成本由 300 题样本外推（SC-009），全量跑完后回填实测偏差。

**Constraints**:
- 许可红线：CC BY-NC 4.0，仅内部评测；**数据与权重不入库**；锚点代码不得进入产品运行路径；报告固定许可声明；不得把 MCQ 准确率说成事件召回率/产品准确率。
- 反作弊三条写死：拒答计错并计入分母；映射失败不丢题；MCQ/yes-no 用规则判定，**禁止 LLM 当裁判**。
- 不改分发：主路径只调用既有 `run_once`，不新增意图/任务/场景包分支；唯一的代码触点是一个默认关闭的证据策略参数（见 Complexity Tracking）。
- 规模：multi-choice 1580（主口径）/ yes-no 2453（只做判分支持，不排运行）/ 首跑抽样 ≥300；数据约 419MB。

---

## Constitution Check

*GATE: 已按仓库当前**已批准**的宪法 v1.2.0（原则 I–IX）逐条核对。*

| 原则 | 本规格如何满足 | 落点 / 证据 |
|---|---|---|
| **I 证据链优先** | 锚点结果只进评测产物，不进事件报告正文；逐题记录必须落系统原话与 `evidence` 指针（`claims[].evidence`，含 `frame_range`/`t_start/t_end`）；无证据的题记为错误，不写成"答对"。 | T011/T017；报告逐题表；`transitions.answer()` 现有证据闸门 |
| **II 免费信号先行** | 不新增管线、不绕过 L0；评测跑的是现有入口的既有路径；判分（字母/选项匹配、配对、分维度）是纯本地规则、零 token。 | T010/T011；`run_once` 未改免费信号路径 |
| **III 判别式做测量 / 通用模型做语义** | 本规格不引入任何新模型：语义仍由现有通用 VLM 产出；评测只做**规则测量**（映射、计数、差值）。单帧基线是"同系统退化版"，不是另一个模型。 | T010/T011/T024；T003 断言判分模块不 import `panoptes.llm` |
| **IV 双语完备** | 不新增产品 UI 字符串。报告正文中文；**固定口径句**（"外部基准上的选择题准确率" / "multiple-choice accuracy on an external benchmark"）与许可声明以 zh/en 双行常量固化；`metrics.json` 用英文键名（design §5 已定）。 | T001/T012/T033 |
| **V 诚实降级** | timeout/parse_error/refusal 全部落逐题记录并计入分母；无模型记 `BLOCKED`；内部指标缺失写"未测"；达不到 SC 写"未证明"；降级/跳过进报告"已知局限"。 | T013/T017/T021/T032/T041 |
| **VI 对照组与回归纪律** | 单帧基线就是本规格的对照组；prompt/模型/参数全部进 `run.json`；两次重跑差异 >1pp 标"不稳定"并归因；数据版本 + hash 固定。 | T006/T018/T021 |
| **VII 场景包边界** | 不新增/不改场景包、不改 P0–P6；锚点是评测装置，不进 `scenario/packs/`。 | 无改动 |
| **VIII 凭证纪律** | 模型 Key 只经既有 `modelconfig.resolve` 进内存；评测产物只记录模型 label/档位，不落 base_url 口令、不落任何 Key；不读 `.env`/`credentials/`。 | T018；`scripts/eval_investigation_qa.py::_resolve_model` 范式 |
| **IX 不以内部阶段/档位拒绝任务** | 锚点不新增档位闸门；系统给什么能力就测什么能力，能力缺口如实记 `error`/局限，不降级冒充通过。 | T016/T017 |

> **关于 spec 里的「宪法 X」**：FR-005 引用的 X 来自 `specs/_registry/constitution-v1.3.0-draft.md`（**尚未批准**）。本计划按已批准的 v1.2.0 过门禁，并把「不改分发、不改原语」当作 033 D1（能力目录单一真相源）与草案 X 的**架构约束**遵守；实现与文档中不得把草案条款当作已生效宪法引用。

**结论**: 无 MUST 级违反。两个需要显式记账的实现张力（单帧基线旋钮、离线重跑的语义）见 Complexity Tracking 与风险表。

---

## 许可红线的可执行检查（不是口号）

| # | 检查 | 实现 |
|---|---|---|
| L1 | 数据不入库 | `.gitignore` 显式 `var/anchors/`；`tests/unit/test_anchor_boundary.py` 断言 `git ls-files var/anchors` 为空 |
| L2 | 代码不进产品运行路径 | 断言 `src/panoptes/{agent,pipeline,platform,scenario}` 不 import `panoptes.eval.anchor`；anchor 只被 `scripts/eval_anchor.py` / `scripts/fetch_datasets.py`（数据登记）引用。`eval` 子包本身允许存在（现有 `eval.feedback` 被 `platform/agent_api.py` 使用，属在线反馈，不在本红线内） |
| L3 | MCQ 无 LLM 裁判 | 断言 `src/panoptes/eval/anchor.py` 不 import `panoptes.llm`；判分路径零模型调用 |
| L4 | 报告必须带许可与用途声明 | `render_report` 头部固定写 CC BY-NC 4.0 / 仅内部评测 / 不构成产品准确率；契约测试断言 100% 存在 |
| L5 | 对外引用必须三件套 | `scripts/check_anchor_citations.py` 扫描 `docs/**/*.md`、`specs/**/*.md` 与根 `*.md`：出现锚点数字但缺拒答率/单帧基线/许可声明即非零退出；`citation` 子命令只产出含三件套的片段 |

---

## Project Structure

### Documentation (this feature)

```text
specs/042-eval-external-anchor/
├── plan.md                      # 本文件
├── tasks.md                     # 任务清单
├── spec.md / design.md          # 既有，本轮未改
└── validation.md                # 实现阶段产出：实测数字 + 未验证项（新建，不在本轮）
```

> 本轮不新增 `research.md` / `data-model.md` / `contracts/`：产物字段与判分定义直接固化在本 plan §4，报告契约由 `src/panoptes/eval/anchor.py` 的常量 + 契约测试固化，避免多一份无人维护的 schema。

### Source Code (repository root)

```text
scripts/
├── fetch_datasets.py            # 改：登记 tempcompass（dest=anchors/tempcompass、许可、文件清单）+ per-entry dest
├── eval_anchor.py               # 新：prepare / items / run / score / report / replay / citation
└── check_anchor_citations.py    # 新：对外引用口径 lint

src/panoptes/
├── eval/
│   ├── anchor.py                # 新：manifest/items 规范化、答案映射、判分、报告、固定措辞常量
│   └── fingerprint.py           # 复用：data_sha256 / digest（不改）
└── agent/loop/service.py        # 改：run_once 增 single_frame_t（默认 None，仅基线臂使用）

eval/anchor/                     # 纯文本，入库；不含任何原始数据
├── README.md                    # 许可与用途声明（CC BY-NC 4.0，仅内部评测）
├── prompt_v1.md                 # 锚点模式提示词模板（zh/en，要求直接给选项字母 + 证据时间）
├── comparison_sources.json      # 三行对照的来源与取值（未测 = null，不猜）
└── SCHEMA.md                    # 实测 parquet 列名/配对规则/字段口径（无原始数据）

tests/
├── unit/test_eval_anchor.py             # 新：映射/判分/配对/分维度/洗牌/成本缺失
├── unit/test_anchor_boundary.py         # 新：许可红线（数据/产品路径/无 LLM 裁判）
├── contract/test_anchor_report.py       # 新：报告契约（四指标/分维度/覆盖率/三行/许可/未测）
├── integration/test_eval_anchor_pipeline.py  # 新：3 题 fixture + 假 runner，零网络
└── fixtures/anchor/items_min.jsonl      # 新：3 条纯文本题（无视频、无原始数据）

var/anchors/tempcompass/          # 运行时生成，不入库
├── parquet/  videos/  manifest.json  items.jsonl
└── runs/<run_id>/...
```

**Structure Decision**: 项目是单仓 Python 项目，沿用 `scripts/`（一次性/评测脚本）+ `src/panoptes/eval/`（可单测的纯逻辑）+ `tests/` 的既有布局。评测装置的"可复用逻辑"放 `src/panoptes/eval/anchor.py`，"跑数据"放 `scripts/eval_anchor.py`；不新增服务、不新增表、不动前端。

---

## 产物契约与判分定义（§4）

### 4.1 文件与关键字段

| 文件 | 关键字段 |
|---|---|
| `manifest.json` | `dataset`、`version`（如 `lmms-eval/TempCompass@<commit>`）、`manifest_sha256`、`counts{multi_choice,yes_no,caption_matching,captioning}`、`videos{zip,dir,count}`；下载溯源（URL/时间/许可/文件 hash）复用 `SOURCE.json`，不在 manifest 里重复 |
| `items.jsonl` | `item_id`、`task`（multi-choice / yes-no / …）、`dim`、`question`、`options[]`、`answer_key`、`video`（相对 `videos/`）、`pair_id` |
| `run.json` | `run_id`、`dataset{name,version,manifest_sha256}`、`config{entry,preset,model{fast,strong,label},prompt{version,sha256},tools,single_frame_t,shuffle_seed}`、`sampling{mode,seed,n,by_dim}`、`code{git_commit}`、`counts{done,refusal,error}` |
| `predictions*.jsonl` | `item_id`、`choice`（A/B/… 或 null）、`refusal`、`answer_text`、`wall_s`、`tokens_in`、`tokens_out`、`tokens_unknown`、`evidence_frames[{observation_id,t_start,t_end,frame_range}]`、`error`、`prompt_version` |
| `metrics.json` | 严格按 design §5：`dataset`、`config`、`overall{acc,refusal_rate,pair_acc,same_answer_rate,evidence_rate}`、`by_dim`、`baseline_1frame`、`shuffle{acc,delta_pp,position_bias_suspect}`、`cost{wall_s,tokens_in,tokens_out,per_item_s}`、`comparison_table[]`、`limitations[]`；本规格另加 `errors`、`pair_missing`、`same_answer_definition`、`evidence_rate_note`（只增不改，不替换 design 键）。`evidence_rate_note` 与 `evidence_rate` **同行渲染**固定措辞「回答契约的强制属性：无 error 时恒为 100%，不作准确率指标」——这正是它不能挪进 `limitations` 的原因：挪走之后读者会孤立地看到 `evidence_rate=1.0` 而不知道该值无信息量 |
| `report.md` | 首屏三行对照 → 许可头 → 四指标 → 分维度 → 单帧对照 → 洗牌 → 成本 → 已知局限 → 逐题表入口。**SC-002 与 SC-007 的分工**（避免两条验收同一件事）：SC-002 管“指标齐不齐”，SC-007 只管“未测时显示未测/三行表在不在”，二者断言不同字段，不重复 |

### 4.2 指标定义（写死，不许临时改）

- `acc` = 答对 / **全部题**；拒答与 error 都算错，计入分母（不丢样本）。
- `refusal_rate` = 拒答 / 全部题；`errors` 单列（timeout / parse / 无模型 / 解码失败），不与拒答混算。
- `pair_acc` = 冲突对**两段都答对** / 有完整两段预测的冲突对数；缺一段的记 `pair_missing` 并单列，不静默剔除。
- `same_answer_rate` = 两段映射后选项 token 相同的对数 / 同一分母。**拒答也是一个 token**：两段都拒答判"相同"（保守口径，宁可高估静态偏见），并在 `same_answer_definition` 字段与该节脚注写明。
- `evidence_rate` = 带 ≥1 个 `evidence` 指针的题数 / 全部题。**注意**：现有 `transitions.answer()` 强制"无证据不得成 claim"，所以该值在无 error 时必然 100%；报告必须把它写成"回答契约的强制属性"，不得当作独立质量成就（见风险 R6）。
- `shuffle.delta_pp` = 洗牌后 `acc` − 原 `acc`（百分点）；|delta| > 5 记 `position_bias_suspect=true`。
- `cost`：`wall_s` 由 runner 计时；token 取 `answer.budget_summary.used.tokens`；若模型确有调用但 token 为 0，记 `tokens_unknown`，不得写 0 充数。

**判分器自身的边界（必须进报告"已知局限"，不得省略）**：
- **判分器没有独立校验**：判定规则是我们自己写的，判分规则也是我们自己写的；唯一的外部约束是题库自带的多选答案串（长答/开放题不适用）。因此规则版本（`parse_choice` 的 `criteria_ref`/`prompt_ref` 同级）必须随报告公开，否则结论不可复核。
- **洗牌只测"顺序敏感"**：`shuffle.delta_pp` 能发现"靠位置猜"，**测不出"看了但看错"**——后者只有分维度准确率 + 单帧基线对照能部分暴露。这两条必须同时出现在 `report.md` 的已知局限段与 `limitations[]`。

### 4.3 锚点运行与单帧基线

- **主臂**：`run_once(db=None, settings, tenant_id="eval", user_id="eval", video={id:"local:<stem>", rel_path:"anchors/tempcompass/videos/<file>", duration_s, fps}, question=<锚点模式题面>, preset="standard", lang="zh", resolved=<平台档案>)`。除 `question` 文本外不向系统注入任何评测专用逻辑；不新增分发分支。
- **题面**：`eval/anchor/prompt_v1.md` 渲染 = 原题 + 选项 + "本节为外部基准评测：请直接输出选项字母与本段证据时间"。失败映射即拒答（T010）。
- **基线臂**：同一入口、同一 preset、同一题面、同一条视频，只把证据策略设为"中点 1 帧"（`single_frame_t`），工具退化为单次看图。基线不是另一个模型，也不重写答案契约。
- **公平性守卫**：集成/单测断言主臂调用不含 `single_frame_t`；基线臂必须恰好 1 帧证据。

### 4.4 首屏三行对照（FR-016/FR-017）

| 行 | 取值 | GT 来源 | 独立 |
|---|---|---|---|
| 外部锚点 | 运行时从 `metrics.json` 填 | 外部人工标注（TempCompass） | 是 |
| 内部事件级 | `0/5`，括注「4 段正样本均未定型；1 段负样本 0 事件正确」· 2026-10-20 | 人工事件 GT（5 段） | 是 |
| 窗口级 GT | `4/4` 窗口命中（±2s） | 平台自身报告（`specs/025-unified-entry-eval/validation.md`） | **否** |

- 内部行不写成"0/5 召回"：`validation-2026-10-20.md` 的逐段表是 4 段正样本未定型 + 1 段负样本 0 事件正确；`0/5` 保留为规格口径，必须带括注，避免把负样本算进召回分母。
- 任一内部值缺失 → `null` → 报告渲染"未测"（T013/T032）。
- 三行落在**报告首屏**与 `metrics.json.comparison_table`；**不改产品首页**（本规格是评测装置，首页展示属 005/033 的 UI 任务）。

---

## 阶段划分（对齐 design §8 的 A1–A5）

| 阶段 | 范围 | 任务 | 出口判据 |
|---|---|---|---|
| **A1 数据与判分地基** | 目录/许可/忽略规则、数据集登记与下载、完整性校验、题表、映射与判分核心、报告渲染、契约与红线测试 | T001–T015 | 离线可跑：`prepare`+`items` 产出题表；`score` 能对**注入的** predictions 出完整 `metrics.json`+`report.md`；红线测试绿 |
| **A2 主跑** | 主臂 runner、逐题记录、配置快照、分层抽样、replay、重跑对比、首轮 300 题 | T016–T023 | 300 题逐题记录字段齐全；replay 两次判分差 0；真实重跑差 ≤1pp（不达标如实标"不稳定"） |
| **A3 单帧基线** | 证据策略参数、基线臂、冲突对配对与两项指标、分维度对照（不许只报平均）、洗牌代码、基线真实运行 | T024–T030 | 同一批题产出两组 `pair_acc`/`same_answer_rate`，可复算；维度对照表存在 |
| **A4 洗牌与对外口径** | 选项洗牌真实运行、三行对照、固定措辞、引用 lint、citation 片段 | T031–T035 | 报告可对外引用（带拒答率+基线+许可）；引用 lint 零违规 |
| **A5 全量与收口** | 全量 1580、成本预估与回填、阈值回填、文档现状、最终门禁、未验证项 | T036–T041 | 全量报告 + `validation.md` 实测；SC-003/004 即使不达标也有明确结论 |

依赖：A1 完成前 A2–A5 都不可信；A2 完成前 A3 没有可比的预测；A3 完成前 A4 的对照无内容；A5 依赖 A2/A3/A4 的产物。

---

## 测试策略

- **单元（必跑，确定性）**：答案映射三级规则与拒答、拒答计错、error 计错、配对缺一、双拒答计"同"、洗牌阈值、token 缺失标 unknown。对应 T014。
- **契约（必跑）**：`metrics.json` 必需键；报告必需章节；内部值缺失渲染"未测"；许可头 100%。对应 T015。
- **集成（必跑，零网络）**：3 题文本 fixture + 注入假 runner，跑通 items → predictions → score → report；断言拒答计错、缺对不丢、三行表存在。对应 T023。
- **红线（必跑）**：数据未入库、产品路径无 import、判分无 LLM。对应 T003。
- **真实运行（手动/带网关，不进 CI）**：T022（300 题）、T030（基线）、T031（洗牌）、T036（全量）。无网关时 `BLOCKED`，不给分、不写"未检出"。

---

## 风险与回退

| # | 风险 | 缓解 | 回退 |
|---|---|---|---|
| R1 | 数据文件改名/不可达，下载失败 | T007 用 HF API 实测文件清单；`prepare` 校验文件数/尺寸/hash，缺哪个报哪个 | 只用已校验子集跑，报告标"子集"，不冒充全量 |
| R2 | 许可红线被破（数据/权重进库，或代码进产品路径） | L1–L5 五项检查；`git ls-files var/anchors` 为空；产品路径 import 守卫 | 任一检查失败即不合并；删除 `var/anchors/` 即回退数据 |
| R3 | 无模型/网关不可用 | 记 `BLOCKED(no_model)`，不给 0 分；`tokens_unknown` 如实记录 | 只跑 `replay` 验证判分，报告写"推理未跑" |
| R4 | 映射失败率高（系统不安格式作答） | 不洗数据：拒答计错并单列拒答率；prompt 迭代另立版本并重跑 | 报告如实给低 acc；不得只报映射成功子集 |
| R5 | `pair_acc` 达不到 SC-003 的 ≥15pp | 如实写"未证明跨时优势"；不调阈值迁就 | 结论保留为负结果，仍可对外引用（连同拒答率与基线） |
| R6 | `evidence_rate` 因契约强制恒为 100%，被误当质量指标 | 报告脚注写明"由回答契约强制，非独立质量指标"；真正的失败形态是 error/timeout | 不把 100% 当"证据质量已达标" |
| R7 | 位置偏见 | 洗牌对照 + |delta|>5pp 标风险 | 报告中逐维列出并解释 |
| R8 | 全量成本超预算 | 先 300 抽样；全量可断点续跑、分批。**量级**：1580 全量 + 300 基线 + 300 洗牌 ≈ **900+ 次模型运行**，单题几十秒 → **十几小时到一天**（T037 先估算、T038 实测回填）；**实测前不得对外承诺工期** | 只交抽样报告，明确"全量未跑" |
| R9 | `single_frame_t` 被质疑为"锚点专用捷径"（FR-005） | 默认 None、仅基线臂使用、主臂断言未传；不新增分发分支；在 Complexity Tracking 记账 | 退路：改用 A2 单帧观察路径，代价是提示词/流程一致性下降（公平性更弱） |
| R10 | 「离线重跑」语义含混（推理仍需网关） | 明确区分：`replay` = 判分离线；真实重跑 = 需模型档案 | 报告写清"离线指数据与判分" |

**总回退**：所有运行产物在 `var/anchors/`，删目录即清空；代码改动集中在 1 个新模块 + 2 个脚本 + `run_once` 的 1 个默认关闭参数；无 DB 迁移、无前端改动、无场景包改动。

---

## Complexity Tracking

| 偏离/新增 | 为什么需要 | 更简方案为何否决 |
|---|---|---|
| `run_once` 新增 `single_frame_t` 证据策略（默认 None） | FR-011 要求"同一系统的退化版"作对照；只有同入口、同题面、同 preset，差异才能归因到"时间信息" | ① 另写脚本/另选模型做基线 → 差异混入实现差异，对照失去意义；② 用 `max_steps=1` 逼循环自己选一帧 → 不可确定，基线不可复现；③ 用 A2 观察路径 → 提示词与综合步骤不同，公平性更弱。保留 guard test 限制其只服务基线臂 |
| `pyarrow` 作为可选依赖 | 题表来自 parquet；仓库现有依赖不含 parquet 读取能力 | 预先把 parquet 转成 JSONL 仍需一次 parquet 读取，且会把 419MB 数据的中间产物扩散到仓库；可选依赖 + 明确报错最小 |
| 报告首屏三行 vs 产品首页 | spec US3 写"打开首页"，design §5 写"报告首页"。本计划取 design 口径 | 改产品首页要动 005/033 的 UI 与双语字符串，超出"评测装置"范围；且首页展示不改变测量结论 |
