---

description: "Task list for 001-pipeline-engine (Opsis P0-P6 深析引擎)"
---

# Tasks: 深度分析引擎（Opsis P0-P6 管线）

**Input**: Design documents from `/specs/001-pipeline-engine/`

**Prerequisites**: [plan.md](plan.md)（必需）· [spec.md](spec.md)（用户故事）· [research.md](research.md) · [data-model.md](data-model.md) · [contracts/](contracts/)

**Tests**: 本规格要求测试——宪法「质量门」规定 L0/L4 纯本地计算必须有确定性单测（同一输入必得同一输出），且"验证后再声称完成"。

**Organization**: 任务按用户故事分组，每个故事可独立实现与验证。

## Format: `[ID] [P?] [Story] Description`

- **[P]**: 可并行（不同文件、无依赖）
- **[Story]**: 所属用户故事（US1-US8）
- 每条任务均给出确切文件路径

## Path Conventions

单项目结构：`src/panoptes/` + `tests/`（见 plan.md「Structure Decision」）。

---

## Phase 1: Setup（共享基础设施）

**Purpose**: 项目骨架与工具链

- [ ] T001 创建 `pyproject.toml`：包名 `panoptes`、Python ≥3.11、依赖 opencv-python/numpy/Pillow/requests/pydantic/PyYAML/jsonschema、dev 依赖 pytest；配置 `[project.scripts] panoptes = "panoptes.cli:main"`
- [ ] T002 [P] 创建包骨架 `src/panoptes/__init__.py` 与各子包 `models/`、`llm/`、`prompts/`、`media/`、`signals/`、`pipeline/`、`scenario/`、`i18n/` 的 `__init__.py`
- [ ] T003 [P] 配置 `pytest.ini`（或 pyproject 内 `[tool.pytest.ini_options]`）：testpaths=tests，markers 区分 unit/integration
- [ ] T004 [P] 在 `.gitignore` 补充运行产物目录（`runs/`、`outputs/`、`.eval-cache/` 已存在则确认覆盖）
- [ ] T005 校验外部依赖可用：`ffmpeg`/`ffprobe` 在 PATH，`python -c "import cv2, numpy, PIL, requests, pydantic, yaml, jsonschema"` 通过；失败则给出安装指引

**Checkpoint**: 包可安装、测试框架可跑、媒体依赖就绪

---

## Phase 2: Foundational（阻塞性前置 —— 任何用户故事都依赖）

**Purpose**: 数据模型、凭证、模型调用层、提示词注册、媒体基础、场景包加载、双语文案

**⚠️ CRITICAL**: 本阶段完成前不能开始任何用户故事的实现

- [ ] T006 [P] 数据模型：`src/panoptes/models/profile.py` —— `VideoProfile`（实测帧数/fps/分辨率/音轨/黑帧/时长口径差异）+ `AnalysisPlan`（窗长/步长/抽帧率/放大倍数/预算估计/计划阶段）
- [ ] T007 [P] 数据模型：`src/panoptes/models/signal.py` —— `FreeSignalResult`（突变榜/保留帧集/运动统计）**且不含任何事件定性字段**（宪法 II 的结构保证，需在类注释中写明此约束）
- [ ] T008 [P] 数据模型：`src/panoptes/models/candidate.py` —— `Window`（含 `kind: hit|miss|control`）、`Candidate`（来源 free_signal|model_sweep）、`GapTrigger` 枚举（9 类触发器 + 目标档位）、`LadderLevel` 枚举（L0/L1/L2/L3a/L3b/L3c/L4）
- [ ] T009 [P] 数据模型：`src/panoptes/models/evidence.py` —— `Measurement`（method/dx_series/gap_series/verdict=collision|near_miss|normal）、`Entity`（方位+颜色+车型锚定，含 bbox_track）、`Evidence`（frames/measurement/model_quotes 三字段，pydantic 层强制非空）
- [ ] T010 [P] 数据模型：`src/panoptes/models/event.py` —— `Event`（event_id/video_id/type/severity/t_start/t_end/t_contact_est/entities/evidence/confidence/rationale/human_review/局限字段），type 覆盖 collision|scratch|near_miss|abnormal_stop，含 `reportable` 属性（三元组齐全才可进正文）
- [ ] T011 [P] 数据模型：`src/panoptes/models/budget.py` —— `BudgetLedger`（按分钟视频计量的调用数与 token、降级事件列表、每次降级的触发原因与实际参数）
- [ ] T012 [P] 数据模型：`src/panoptes/models/report.py` —— `Report`（六章结构 + 提示词版本/模型/调用数/token/耗时/降级记录 + 语言）
- [ ] T013 `src/panoptes/config.py` —— 运行配置：预算阈值（默认 40 调用 / 400K token 每分钟视频）、并发数（默认 3-4）、重试次数（3）、载荷上限（45 帧/640px/q72）、缓存目录、输出目录；全部可被 CLI 覆盖
- [ ] T014 `src/panoptes/llm/credentials.py` —— 凭证单点读取（仅入内存、永不打印/落盘，宪法 VIII）。沿用 `legacy/aivideotest/validate_balanced.py` 头部的读取范式但**收拢为本模块唯一出口**，提供 `get_gateway()` 返回 base_url 与 key；日志脱敏
- [ ] T015 `src/panoptes/llm/client.py` —— OpenAI 兼容客户端：chat/completions POST、并发（ThreadPoolExecutor）、指数退避重试（3 次，5/10/15s）、超时、载荷封顶校验（>45 帧或宽度>640 直接拒绝并报错）、返回 `(text, latency, usage)`
- [ ] T016 `src/panoptes/llm/routing.py` —— 快/强两级模型路由：`fast` 用于全量粗筛与审问，`strong` 用于复核；模型名从配置读取，不硬编码在业务代码
- [ ] T017 `src/panoptes/llm/cache.py` —— 缓存键 = 视频 hash + 窗区间 + fps + 宽度 + 提示词版本；读写 JSON 缓存文件；命中即返回且**不发起调用**
- [ ] T018 [P] `src/panoptes/prompts/registry.py` —— 提示词版本注册表：以 `名称@版本` 取模板，模板携带 `domain_terms` 注入位；记录每次调用实际使用的版本号
- [ ] T019 [P] `src/panoptes/prompts/versions/v_sweep.py` —— V-sweep 紧凑两行提示词（≤25 字关键动态 + 判定行），含"行驶中画面突然被覆盖应判有事故"与"静止车辆盖车衣/正常跟车/变道不算"条款，标注 `@1.0`
- [ ] T020 [P] `src/panoptes/prompts/versions/v_gap.py` —— **V-gap 间距变化型**提示词：以领域无关判据表述（"逐帧对比目标间距变化；贴靠到零距离 + 停顿 = 轻微碰撞"），领域名词经 `domain_terms` 注入，**不写死交通事故词汇**（宪法 VII），标注 `@1.0`
- [ ] T021 [P] `src/panoptes/prompts/versions/v_track.py` —— V-track 连续轨迹版：要求输出全片过程"传记"，禁止只凭单帧下结论，标注 `@1.0`
- [ ] T022 [P] `src/panoptes/prompts/versions/v_verify.py` —— V-verify 定量引导版：输入测量曲线摘要，要求对"冲击 vs 平滑"做终局定性，标注 `@1.0`
- [ ] T023 [P] 全部提示词共用的**排歧与结构化输出段落**：要求 JSON 输出（`dynamics` + `verdict` + `entities`）；写明"静态反光/伪影不算事件"；写明实体须"方位+颜色+车型"锚定（FR-032/044）
- [ ] T024 `src/panoptes/pipeline/parse.py` —— 响应解析器：①先试结构化 JSON；②失败重试一次；③再降级自由文本**宽词表否定优先**解析（命中有义词且未命中否定词才判有）；④截断/空正文识别为 `parse_failed`（**不得**返回"无事故"）（FR-042/043）
- [ ] T025 [P] `src/panoptes/media/probe.py` —— P0/T1：ffprobe 取容器时长/流时长/fps/分辨率 + **解码实测帧数**（`-count_frames`）+ 音轨存在性 + 黑帧检测；以帧数为时间换算基准，容器与时长相悖时记录差异（FR-001/002）
- [ ] T026 [P] `src/panoptes/media/frames.py` —— T2 抽帧：按 `-ss/-t/-vf fps=..,scale=..` 抽帧 → PIL 叠加帧内秒级时间戳（黑底黄字，字体走跨平台查找而非 macOS 专有路径）→ JPEG 编码（FR-014）；提供 `dedup=False` 入参供 US2 接管
- [ ] T027 [P] `src/panoptes/media/transcode.py` —— 标准化转码（H.264 固定 GOP）+ 转码后**逐帧比对内容一致性**校验（FR-003）
- [ ] T028 [P] `src/panoptes/scenario/schema.py` —— 场景包结构定义：事件清单 + 严重度分级 + L0 信号定义 + 提示词模板与版本 + L4 测量判据 + GT 引用 + 升级阈值 + **强制中英双字段**（事件名/处置指引，缺失即校验失败）（FR-052/053）
- [ ] T029 [P] `src/panoptes/scenario/packs/traffic.py` —— 交通包实例：事件清单（碰撞/刮蹭/违停/逆行/抛洒物/路面障碍）、碰撞 vs 险情两级分级、L0 信号（帧差突变/碰撞动力学/停止异常）、V-gap 模板与版本、L4 判据（间隙归零=接触、冲击转折=碰撞）、gt_v2 引用、阈值缺省；中英双字段齐全
- [ ] T030 `src/panoptes/scenario/loader.py` —— 场景包加载与 schema 校验：加载失败/字段缺失时给出明确错误（尤其是双语字段缺失）
- [ ] T031 [P] `src/panoptes/i18n/strings.py` —— 双语文案表：事件类型名、严重度、处置指引、报告章节标题、CLI 提示与错误信息，全部中英双份；提供 `t(key, lang)` 与**缺翻检测函数**（枚举所有 key 并报告缺失语言）（FR-052）

**Checkpoint**: 模型可调用、提示词可版本化获取、媒体可探测抽帧、场景包可加载 —— 可以开始用户故事

---

## Phase 3: US1 —— walking skeleton（P1）🎯 MVP 骨架

**Goal**: 先把 P0→P6 串成一条能跑通的细线（阶段可空实现），产出三类交付物文件，后续故事逐段加厚。

**Independent Test**: 对任一种子视频运行 CLI，输出目录出现事件 JSON、标注视频、报告三个文件；日志显示 P0→P6 七个阶段均被经过。

- [ ] T032 [US1] `src/panoptes/pipeline/orchestrator.py` —— P0→P6 顺序编排 + 阶段结果传递 + 运行记录（各阶段耗时、调用数、token）；预留 P3∥P4 并行调度点
- [ ] T033 [US1] `src/panoptes/pipeline/p0_profile.py` —— 素材体检 + 依据时长/分辨率生成策略（≤60s: 5s窗/2s步长/10fps；60-300s: 10s窗/4s步长/8fps 两遍；<720p: 提高放大倍数）+ 预算估计（FR-004/005）
- [ ] T034 [US1] `src/panoptes/cli.py` —— CLI 入口：`panoptes analyze <video> [--concern TEXT] [--pack traffic] [--budget-calls N] [--budget-tokens N] [--out DIR] [--lang zh|en]`；输出运行摘要（FR-054）
- [ ] T035 [US1] `src/panoptes/pipeline/p5_annotate.py` —— 最小事件定型：把候选落为符合 `contracts/event.schema.json` 的事件 JSON 并落盘（渲染在 US6 加厚）
- [ ] T036 [US1] `src/panoptes/pipeline/p6_report.py` —— 最小报告：六章骨架 + 参数与成本章节（含提示词版本/模型/调用数/token/耗时）+ 语言参数（内容在 US7 加厚）
- [ ] T037 [US1] 产物目录结构：`runs/<video_hash>/`{`events.json`, `video_annotated.mp4`, `report.{md,html}`, `run_log.json`}；确保多次运行不互相覆盖且可重跑
- [ ] T038 [US1] `tests/integration/test_skeleton.py` —— 骨架 E2E：对 5 秒短视频片段运行，断言三类文件存在 + 运行记录含 P0-P6 七阶段

**Checkpoint**: 端到端细线可跑，产物文件齐备 —— MVP 骨架成立

---

## Phase 4: US2 —— 免费信号先行导航（P1）

**Goal**: L0 帧差全量突变榜 + SSIM 关键帧去冗，先于任何模型调用执行，把调用量压下来。

**Independent Test**: 对种子视频运行随机序检查——L0 计算在时间戳上早于首次模型调用；L0 覆盖 100% 时长；50 帧窗口经 SSIM 去冗后落到 8-15 帧。

- [ ] T039 [P] [US2] `src/panoptes/signals/frame_diff.py` —— T4：相邻帧差分突变检测，输出全片突变时刻榜（时间戳 + 强度，降序）；纯 OpenCV/numpy，零模型调用；**不输出任何事件定性**（FR-007）
- [ ] T040 [P] [US2] `src/panoptes/signals/ssim_dedup.py` —— SSIM 关键帧去冗：相邻帧结构相似度低于阈值才保留，目标把 50 帧压到 8-15 帧（FR-012）
- [ ] T041 [US2] 在 `src/panoptes/media/frames.py` 接入 SSIM 去冗为**默认行为**（`dedup=True`），并保证去冗后仍按时间顺序且保留首/中/末帧
- [ ] T042 [US2] `tests/unit/test_frame_diff.py` —— 确定性单测：构造合成帧序列（匀速/突变/静止）断言突变榜位置与排序稳定（同一输入两次运行结果完全一致）
- [ ] T043 [US2] `tests/unit/test_ssim_dedup.py` —— 确定性单测：合成"静止 40 帧 + 变化 10 帧"序列，断言保留帧数落在预期区间且包含变化帧
- [ ] T044 [US2] `tests/integration/test_l0_first.py` —— 断言 L0 时间戳早于首次模型调用 + L0 覆盖 100% 时长 + 相对关闭 L0 的基线调用数下降（FR/SC-004）

**Checkpoint**: 免费信号先行可被测试证明

---

## Phase 5: US3 —— 广域初筛与对照窗（P2）

**Goal**: 双路信号合并成候选，强制插入对照窗并标定假阳率基线；用户的关切作为加权因子注入。

- [ ] T045 [US3] `src/panoptes/pipeline/p1_sweep.py` —— 滑窗扫描（V-sweep）+ 贴尾窗补齐 + 相邻命中窗按区间合并（FR-006/011）
- [ ] T046 [US3] `src/panoptes/pipeline/p1_sweep.py` —— 双路信号合并：模型滑窗结果 ∪ 帧差突变榜 → 候选集合，每个候选标注来源；免费信号候选**不带定性**（FR-008）
- [ ] T047 [US3] `src/panoptes/pipeline/p1_sweep.py` —— 强制对照窗：随机 2 个未命中窗 + 1 个已命中窗（有命中时强制），产出 `ControlWindowResult` 与假阳率基线数值（FR-009）
- [ ] T048 [US3] `src/panoptes/pipeline/p1_sweep.py` —— 用户关切注入：作为初筛**加权因子**（改写提示词中的关注点段落）而非替换系统模板（FR-010）
- [ ] T049 [US3] `src/panoptes/pipeline/p2_focus.py` —— 聚焦审问：候选窗前后各扩展约 1s 重新抽帧（fps 提到 12-15、宽度 640-768），切换 V-gap 模板（FR-016/017）
- [ ] T050 [US3] `src/panoptes/pipeline/p2_focus.py` —— 三选一决策（升级复核/判险情/否决附理由）+ Gap 触发器判据实现（信号分歧/低置信度/解析失败/实体不清/间隙趋零/重叠歧义/小目标拥挤/伪影嫌疑/高严格度）+ 档位不跳档校验（FR-018/019）
- [ ] T051 [US3] `src/panoptes/pipeline/p2_focus.py` —— 伪影嫌疑识别与降档排除 + 报告标注（静态反光/水印类）（FR-020）
- [ ] T052 [US3] `src/panoptes/pipeline/p2_focus.py` —— 档位配置有效性校验：进入模型判读前确认该档已在已知正/负样本上验证；无法证明时把"未检出"结论降级表述（FR-021）
- [ ] T053 [US3] `tests/unit/test_gap_triggers.py` —— 每个 Gap 触发器的最小判据单测（含"不得跳档"的负例）
- [ ] T054 [US3] `tests/integration/test_control_windows.py` —— 断言每次运行都产出 ≥2 未命中 + 1 已命中对照窗与假阳率基线（SC-005）

**Checkpoint**: 初筛候选集 + 对照窗基线可产出，决策有据可查

---

## Phase 6: US4 —— 连续轨迹校验（P2）

**Goal**: 对升级候选做单次调用的连续过程描述，消除窗口化时序伪影；矛盾时以连续版为准并记录。

- [ ] T055 [US4] `src/panoptes/pipeline/p3_continuity.py` —— 取事件前后 ±10-15s、8fps 单次调用；帧数封顶 ≤90，超限自动降 fps 并记录（FR-022）
- [ ] T056 [US4] `src/panoptes/pipeline/p3_continuity.py` —— 连续版与窗口版矛盾检测：矛盾时采信连续版，并把矛盾写入事件局限字段（FR-023/024）
- [ ] T057 [US4] `src/panoptes/pipeline/orchestrator.py` —— 接入 P3 ∥ P4 并行调度（网络型调用与本地计算互不等待）（FR-026）
- [ ] T058 [US4] `tests/integration/test_continuity_resolves_artifact.py` —— 用录制回放 fixture 复现"滑窗报持续倒车 / 连续版报正常"场景，断言最终采信连续版且矛盾被记录（设计文档教训 1）

**Checkpoint**: 时序伪影可被系统性消除且过程可追溯

---

## Phase 7: US5 —— 定量测量收口（P1）🔬 本平台独门点

**Goal**: 三类零 token 测量给出位移与间隙硬数据；按固定判据收口；测量结论覆盖冲突的模型口供。

**Independent Test**: 对含低速接触的困难样本运行，断言每个疑似接触事件都带 `measurement` 对象，且结论与曲线自洽。

- [ ] T059 [P] [US5] `src/panoptes/signals/track.py` —— T5：模板匹配跟踪目标质心（10-24fps）→ 逐帧位移/速度曲线（FR-025①）
- [ ] T060 [P] [US5] `src/panoptes/signals/phase_correlate.py` —— T6：相位相关测两目标 ROI 相对位移，以背景区块为基准去抖动（FR-025②）
- [ ] T061 [P] [US5] `src/panoptes/signals/gap_scan.py` —— T6：像素边界扫描（暗/亮边界）→ 间隙-时间曲线（FR-025③）
- [ ] T062 [US5] `src/panoptes/pipeline/p4_measure.py` —— 判据实现：碰撞 = 位移曲线存在冲击型转折 **且** 间隙归零；险情 = 间隙未归零但急剧缩小；正常 = 平滑无突变（FR-027）；产出 `Measurement` 写入证据链（FR-028）
- [ ] T063 [US5] `src/panoptes/pipeline/p4_measure.py` —— 测量优先：与模型口供冲突时以测量为准，并保留冲突供报告并列展示（FR-029）
- [ ] T064 [US5] `src/panoptes/pipeline/p5_annotate.py` —— 强制门禁：L4 未完成前任何候选不得定型为 collision，只能 `suspected`（FR-030）
- [ ] T065 [US5] `tests/unit/test_track.py` + `tests/unit/test_phase_correlate.py` + `tests/unit/test_gap_scan.py` —— 合成序列确定性单测：匀速平移（期望位移线性、无冲击）、突变停顿（期望检出冲击转折）、间隙线性缩小至 0（期望判归零）
- [ ] T066 [US5] `tests/unit/test_verdict_rules.py` —— 判据边界单测：冲击转折但间隙未归零 → 必须判"险情"而非"碰撞"（防误定型）
- [ ] T067 [US5] `tests/integration/test_suspected_gate.py` —— 断言 L4 完成前产物中 0 例 collision（SC-006）

**Checkpoint**: 疑似接触有硬数据收口，"画面重叠 ≠ 接触"可被消解

---

## Phase 8: US6 —— 事件定型与 AR 标注渲染（P2）

**Goal**: 实体锚定规范化 + 标注视频/contact sheet 渲染。

- [ ] T068 [US6] `src/panoptes/pipeline/p5_annotate.py` —— 事件定型：类型/严重度/时间区间/t_contact_est/置信度/rationale；实体描述强制"方位 + 颜色/外观特征 + 车型/类别"，与 bbox 轨迹交叉校验（FR-031/032）
- [ ] T069 [US6] `src/panoptes/pipeline/p5_annotate.py` —— AR 渲染：半透明框 + 实体 ID + 角色标签；未绑定实体时用「测量目标 A/B」；不画无身份含义的尾迹；接触时刻高亮圈/闪光/时刻角标 + 每帧左上角绝对时间戳烧录；输出 H.264（FR-033）
- [ ] T070 [US6] `src/panoptes/pipeline/p5_annotate.py` —— 关键帧 contact sheet 大图输出（FR-034）
- [ ] T071 [US6] `src/panoptes/pipeline/p5_annotate.py` —— 险情类事件使用不同标记与文案（不做接触高亮）（FR-035）
- [ ] T072 [US6] `tests/unit/test_entity_anchor.py` —— 实体描述校验单测：裸指代（"出租车"）必须被拒绝，合法形式（"画面左上的白色 MPV"）通过（SC-014）
- [ ] T073 [US6] `tests/integration/test_annotated_video.py` —— 断言输出视频可被 ffprobe 识别为 H.264 且帧数与源一致、contact sheet 含接触时刻帧

**Checkpoint**: 交付物可看、可引用

---

## Phase 9: US7 —— 证据链报告生成（P2）

**Goal**: 六章报告 + 降级记录 + 已知局限 + 双语输出。

- [ ] T074 [US7] `src/panoptes/pipeline/p6_report.py` —— 六章生成：执行摘要/事件时间线/逐事件证据链（帧引用 + 测量曲线 + 模型原话）/已知局限/参数与成本/人工复核建议（FR-036）
- [ ] T075 [US7] `src/panoptes/pipeline/p6_report.py` —— 参数与成本章节：提示词版本号、模型、调用次数、token 消耗、耗时、**全部降级记录**（FR-037）
- [ ] T076 [US7] `src/panoptes/pipeline/p6_report.py` —— 已知局限章节：低置信度项、伪影嫌疑项、被跳过阶段、未完成定量验证的疑似事件（FR-038）
- [ ] T077 [US7] `src/panoptes/pipeline/p6_report.py` —— 双语输出：中文版/英文版同源生成（事件名、严重度、处置指引走 i18n 表）（FR-039）
- [ ] T078 [US7] `src/panoptes/pipeline/p6_report.py` —— 措辞红线检查：生成前扫描禁用表述（责任认定/赔偿/"已避免事故"），命中则拦截并报错（FR-040）
- [ ] T079 [US7] Markdown + HTML 双格式渲染共用同一份结构化报告对象
- [ ] T080 [US7] `tests/unit/test_report_chapters.py` —— 六章齐全 + 三元组不全的事件不进正文（SC-007）
- [ ] T081 [US7] `tests/unit/test_report_redline.py` —— 红线词拦截单测（含"建议人工复核"类合法措辞必须通过）
- [ ] T082 [US7] `tests/integration/test_report_bilingual.py` —— 中英两版章节与字段一一对应，缺翻数 = 0（SC-009）

**Checkpoint**: 报告可交付、可追溯、不越界

---

## Phase 10: US8 —— 预算断路器与诚实降级（P1）

**Goal**: 按分钟视频计量预算；超限按固定链降级；降级必须声张。

- [ ] T083 [US8] `src/panoptes/pipeline/budget.py` —— 账簿：按分钟视频计量调用数与输入 token；阈值取自配置，可被 CLI 覆盖（FR-045）
- [ ] T084 [US8] `src/panoptes/pipeline/budget.py` —— 降级链：降 fps → 加大窗长 → 砍连续性校验（只保留聚焦审问），严格按序；每次降级记录原因与实际参数（FR-046）
- [ ] T085 [US8] `src/panoptes/pipeline/budget.py` —— 预算耗尽的中途处理：保留已完成阶段结论，未完成阶段标记"因预算未执行"，并给出建议（短化视频/提高预算）
- [ ] T086 [US8] `src/panoptes/llm/client.py` —— 载荷自动减帧：超 45 帧时减帧而非放大载荷；记录减帧动作（FR-013/FR-045-SC-010）
- [ ] T087 [US8] `src/panoptes/pipeline/orchestrator.py` —— 各阶段接入预算检查点（进入每阶段前询问预算）
- [ ] T088 [US8] `tests/unit/test_budget_degrade.py` —— 低阈值下断言降级顺序正确、次数与参数被记录（SC-008）
- [ ] T089 [US8] `tests/unit/test_payload_limit.py` —— 载荷封顶单测：60 帧输入必须被减到 ≤45 帧且调用成功（SC-010）
- [ ] T090 [US8] `tests/unit/test_parse_failed_not_negative.py` —— 截断/空正文必须判 `parse_failed`，断言"无事故"返回值为 0 次（SC-013）
- [ ] T091 [US8] `tests/integration/test_cache_no_recharge.py` —— 同参数重跑一次断言新增模型调用数 = 0（SC-011）

**Checkpoint**: 成本封顶且降级全程可见

---

## Phase 11: Polish —— 种子集验收、回归与文档

**Purpose**: 用种子集验收 M1、出回归基线、补齐文档与安全门

- [ ] T092 [P] `eval/harness/run_seed.py` —— 对 `eval/videos/` 5 段视频批量运行引擎，汇总每段的检出区间、GT 命中、调用数、token、耗时（消费 `eval/seed/gt_v2.yaml`）
- [ ] T093 在种子集上跑通 5/5 出三类交付物（SC-001），并把结果落 `eval/results/m1-baseline.json`
- [ ] T094 验证 jilin 段**至少检出 1 起事件**（M1 验收硬线 SC-002）；若未达标，记录当前能力边界与已尝试的档位，作为诚实局限写入 README 的"当前局限"并登记后续任务（**不得**通过调 GT 或放宽判据凑数）
- [ ] T095 [P] 产出 M1 回归基线对比表：提示词版本 / 模型 / 管线参数 / 每段召回 / 误报数 / 定位误差 / 成本 / 时延（宪法 VI 的对比表模板，供 006 复用的雏形）
- [ ] T096 实测 P1 阶段耗时与端到端耗时，对照 SC-003（60s 视频 P1 ≤3 min；端到端 ≤15 min）并记录偏差原因
- [ ] T097 [P] `specs/001-pipeline-engine/quickstart.md` 校对：按文档步骤从零跑通一次，修正所有与实际不符之处
- [ ] T098 [P] 更新 `README.md`：目录结构（src/specs/eval/legacy）、SDD 工作流入口、M1 能力边界与已知局限
- [ ] T099 密钥扫描：全仓扫描密钥字面量，确认凭证读取仅存在于 `llm/credentials.py` 单点（宪法 VIII）
- [ ] T100 双语完备性扫描：用 `i18n.strings` 的缺翻检测函数枚举全部可见字符串，确认缺翻数 = 0（SC-009）
- [ ] T101 长视频策略：P0 对 >300s 视频给出分段策略决策；对超出能力范围的输入给出明确提示而非静默失败（Edge Case）
- [ ] T102 提交前自查：`pytest` 全绿；运行产物与缓存目录未被提交；`git status` 无意外文件
- [ ] T103 按宪法「分支与提交」把实现落到 `001-pipeline-engine` 分支并合并回 `main`；提交信息说明"做了什么 + 为什么"，附种子集回归结论

---

## Dependencies & Execution Order

### 阶段依赖

- **Setup（T001-T005）**：无依赖，可立即开始
- **Foundational（T006-T031）**：依赖 Setup —— **阻塞所有用户故事**
- **US1 骨架（T032-T038）**：依赖 Foundational —— 是其余故事的集成底座
- **US2 免费信号（T039-T044）**：依赖 Foundational；与 US3 起可并行
- **US3 初筛（T045-T054）**：依赖 US2（帧差突变榜作为第二路信号）
- **US4 连续性（T055-T058）**：依赖 US3（候选与决策）；T057 并行调度同时服务 US5
- **US5 测量（T059-T067）**：依赖 US3；T057 完成后与 US4 真并行
- **US6 标注（T068-T073）**：依赖 US5（要有定型的实体与测量值）
- **US7 报告（T074-T082）**：依赖 US6（事件与证据齐备）
- **US8 预算（T083-T091）**：依赖 Foundational；**建议在 US3 之后立即做**，因为降级会改变 US3-US7 的实际参数
- **Polish（T092-T103）**：依赖全部用户故事

### 关键路径（最短可交付）

T001 → T006-T031 → T032-T038 → T039-T044 → T045-T054 → T083-T091 → T059-T067 → T068-T073 → T074-T082 → T092-T103

> US4（连续性校验）不在最短路径上：它提升精度但不阻断交付，可在 US5 之后补齐。

### 并行机会

- Foundational 中 T006-T012（数据模型）全部可并行；T018-T023（提示词）可并行
- US2 的 T039/T040 可并行
- US5 的 T059/T060/T061（三类测量）可并行
- Polish 中 T092/T095/T097/T098 可并行

## Implementation Strategy

### 先窄后宽（推荐）

1. **先做 walking skeleton**（Setup + Foundational 最小集 + US1），确保端到端细线可跑
2. **再补 L0 与预算**（US2 + US8）—— 这两者决定成本可行性，越早越好
3. **然后加深精度**（US3 → US5 → US4）
4. **最后补齐交付物形态**（US6 → US7）
5. **收尾跑种子集验收**（Polish），未达标项如实登记为能力边界

### 诚实性约束（贯穿始终）

- T094 明确禁止"通过调 GT 或放宽判据凑验收"——若 jilin 未达标，写清能力边界而非掩盖。
- 任何降级/跳过/失败都必须留下可见痕迹，这条在测试中有独立断言（T088/T090）。
