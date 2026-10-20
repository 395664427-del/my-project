# 契约：证据链报告结构

**Feature**: 001-pipeline-engine | **Spec**: [../spec.md](../spec.md)（FR-036~040、US7）| **Plan**: [../plan.md](../plan.md)（`src/panoptes/pipeline/p6_report.py`、`i18n/strings.py`）| **模板基线**: 设计文档 §6.2

本文件是报告产物的**结构契约**：六章各章的必含内容、每个字段的数据来源、双语同源规则、Markdown/HTML 渲染一致性，以及**措辞红线**。机器可校验的数据结构见 [event.schema.json](event.schema.json)，运行数据来源见 [cli.md](cli.md) §5。

产物文件：`runs/<video_hash>/report.md` 与 `runs/<video_hash>/report.html`（同一 `Report` 对象渲染，T079）。语言由 `--lang` 决定（FR-039）。

---

## 0. 通用规则

1. **数据同源**：报告中出现的每个数字、每句原话、每个版本号，都必须能追溯到 `events.json` 或 `run_log.json` 中的具体字段。报告**不得**引入新的计算（除展示用的百分比换算与单位换算）。
2. **六章齐全、顺序固定**（FR-036）：缺失任一章节视为报告不合格（T080 单测断言）。
3. **正文准入**：只有 `Event.reportable == true`（三元组齐全）的事件可进入第三章正文；证据不全者一律进第四章「已知局限」（宪法 I、FR-038、SC-007）。
4. **不静默丢弃**：全部事件（含疑似/证据不全/未完成定量验证者）必须出现在报告的某处（正文或已知局限），二者并集 = `events.json` 的全部事件。
5. **模型原话保真**：`evidence.model_quotes` 原样引用（不翻译、不润色、不断章取义），并标注 `prompt_version` 与 `model`。
6. **红蓝双通道**：Markdown 与 HTML 必须由同一 `Report` 对象渲染，章节标题、事件条目、数值、因果结构**一一对应**（HTML 可增加样式与图表，不得增加/删减结论）。
7. **报告页眉**：品牌双语并排（中文语境「九问百目」/ 英文语境 **Panoptes**，宪法 IV）；页眉含视频名、场景包与版本、语言、分析时间、模型标识、`event.schema.json` 的 `schema_version`。

---

## 1. 页眉（六章之前）

| 行 | 内容 | 数据来源 |
|----|------|---------|
| 标题 | 视频异常事件分析报告 / Video Anomaly Analysis Report | i18n 章节标题表 |
| 场景包 | `traffic@1.0.0`（包 id + 版本） | `AnalysisPlan.pack_ref` |
| 视频 | 文件名、`帧数`、`fps`、`分辨率`、`有效时长`（实测帧数口径） | `VideoProfile` |
| 分析时间 / 模型 | 起止时间、`fast`/`strong` 模型标识 | `run_log.json`（`models`） |
| 拍摄时间 / 地点 | 视频元数据有则显示；无则**显式写"未提供/未知"**，不得猜测 | `VideoProfile.capture_time/location_text`（可为空） |
| 场景类型 / 摄像头视角 | 从模型连续/窗口描述取词（如"高速/车道/行车记录仪"），标注"未独立核验"；无法判定则写"未判定" | `Event.rationale` / `evidence.model_quotes` |
| 环境与天气 | 只写证据中出现的道路/天气词；未出现则写"未提供" | `Event.rationale` / `evidence.model_quotes` |
| 提示词版本 | `v-sweep@1.0 / v-gap@1.0 / v-track@1.0` | `run_log.json.prompt_versions_used`（FR-037） |
| 运行标识 | `run_id` + `video_id` | `run_log.json` |

---

## 2. 第一章：执行摘要（executive_summary）

**必含内容**
1. 结论句：检出的事件级/险情级数量（两级分开表述，宪法「评测契约」），整体置信度（高/中/低，取事件置信度的保守口径并注明依据）。
2. **场景概述**：场景类型（道路交通/未判定）、判断依据（模型描述，未独立核验）、摄像头视角、环境与天气；地点与拍摄时间未知时必须显式写出。
3. **综合判断**：在事件类型与 L4 测量之外，给出可读的定性结论（疑似碰撞/交通事故、疑似险情或未检出）；模型描述出现碰撞线索但 L4 未收口时，只能写"疑似"，并注明冲突。
4. 一句话时间线（按时间顺序罗列「时刻 + 类型 + 位置锚定」）。
3. **对照与有效性的明确声明**（宪法 V/VI，不可省）：
   - 若**检出**：给出所用档位配置的阳性对照有效性证据（`ControlWindowResult.validity.positive_control`，如"该配置在已知阳性段 `car_into_truck_hood.mp4` 上检出"）。
   - 若**未检出**：必须同时给出 ① 假阳率基线（`false_positive_baseline`，含分子/分母，附"分母小"的局限说明）；② 配置有效性证明；③ 明确表述"未检出 ≠ 不存在"。
4. 本次运行的降级计数与跳过的阶段（有则在摘要即点明，不能只藏在第五章）。

**数据来源**：`Report.summary`、`ControlWindowResult`、`BudgetLedger.degradations`。

---

## 3. 第二章：事件时间线（timeline）

**必含内容**
1. 表格，一行一个事件：`时刻（区间 + 接触估计）| 类型（中英名）| 涉事实体（锚定描述）| 严重度 | 置信度 | 缩略图`。
2. 疑似事件与证据不全事件同样成行，但必须带**可见标记**（如 `疑似` 前缀与 `†` 脚注），并在行末指回第四章。
3. 时间线按 `t_start` 升序；同一时刻多个事件按置信度降序。

**数据来源**：`Event.t_start/t_end/t_contact_est`、`Event.name_zh/name_en`、`Event.severity`、`Event.confidence`、`Entity.desc`、`Evidence.frames[0]`（缩略图）。

---

## 4. 第三章：逐事件证据链（per_event_evidence）

每个进入正文的事件一个小节，标题格式：`事件 <event_id>（<t_start>-<t_end>s，<name>）`。

**每个事件的必含条目**

| # | 条目 | 必含内容 | 数据来源 |
|---|------|---------|---------|
| 1 | 时间与地点 | 区间、`t_contact_est`、置信度；画面位置（实体锚定描述）+ "具体地理位置未知"（无 GPS 元数据时） | `Event` + `Entity.desc` + `VideoProfile.location_text` |
| 2 | 场景描述 | 连续观察（P3）与窗口观察（P2）分列；模型原文，标注来源；不得把窗口描述冒充连续描述 | `Event.rationale` 的 `连续过程/窗口动态` 段 |
| 3 | 周边情况 | 涉事目标（锚定描述）；窗口描述中的周边动态；其余未覆盖项显式写"未完整覆盖" | `Event.entities[]` + `Event.rationale` |
| 4 | 定性分析 | 疑似/已确认、事件/险情、是否出现碰撞线索、与 L4 结论的差异、冲突并列 | `Event.state/label` + `Event.contradictions` |
| 5 | 定量分析 | 方法名、测量结论、`impact_detected`、`gap_px_end`、测量置信度；无测量时写"只能疑似" | `Evidence.measurement`（FR-027/028） |
| 6 | 涉事实体 | 每个实体的锚定描述（中/英）、角色标签、出现区间；标注 `anchor_consistent=false` 者 | `Event.entities[]`（FR-032） |
| 7 | AR 标注帧 | 接触/险情时刻的标注帧（内嵌图），帧内已烧录绝对时间戳 | `Evidence.frames[]` + `video_annotated.mp4` |
| 8 | 判定理由 | `rationale` 原文（作为原始记录，不替代上面的结构化叙述） | `Event.rationale` |
| 9 | 矛盾与局限 | `contradictions[]`（并列展示冲突双方，注明采信规则与采信结果）、`limitations[]` 逐条展开 | `Event.contradictions/limitations`（FR-023/029、宪法 I） |
| 10 | 处置指引 | `guidance_zh/guidance_en`（按 `--lang` 选取） | `Event.guidance_*`（FR-052） |

**对齐规则**
- 条目 4 的曲线图必须随数据落盘（Markdown 用相对路径图片、HTML 内嵌），图与 `dx_series`/`gap_series` 数值同源可复核。
- 模型口供与测量冲突时：**先展示测量结论，再并列展示模型原话**，并明确写出"本次以测量为准"（FR-029）。
- 若事件带 `suspected = true`（正常不该进正文，但若因历史产物进入），必须首行醒目标注"疑似，未经定量收口"。

---

## 5. 第四章：已知局限（known_limitations）

**必含内容（缺一类即为不合格）**

| 子节 | 内容 | 数据来源 |
|------|------|---------|
| 证据不全 / 未完成定量验证 | 每个 `reportable=false` 事件的 `event_id`、区间、为何不可进正文、当前证据缺口 | `Event.limitations`（含 `measurement_unavailable`） |
| 低置信度项 | 置信度低于场景包阈值的事件与数值 | `Event.confidence` + `pack.escalation_thresholds.confidence_min` |
| 伪影嫌疑项 | 被判伪影/降档排除的候选（静态反光、水印类），含时刻与处置（降档排除而非静默过滤） | `RunLog.candidates`（`artifact_suspected`）、FR-020 |
| 跳过的阶段 | 因预算未执行的阶段 + 建议（缩短视频 / 提高预算） | `BudgetLedger.skipped_stages`（Edge Case、T085） |
| 降级记录摘要 | 每条降级的动作与原因（详表在第五章） | `BudgetLedger.degradations`（FR-038） |
| 未实现档位 | Gap 触发器目标档不可用（M1：L3b/L3c）导致的能力缺口 | `GapTrigger.level_unavailable` |
| 配置有效性未获证明 | 该档未在已知正/负样本上验证时的明确声明（此时"未检出"必须降级表述） | `ControlWindowResult.validity`（FR-021、宪法 VI） |
| 源与测量退化 | 源分辨率不足（<720p）、低对比度/夜间/遮挡导致的测量退化、跟踪冻结 | `VideoProfile.resolution_class`、`Measurement.degraded` |
| 对照基线样本量 | 假阳率基线分母过小的声明（M1 分母为 2） | `ControlWindowResult.limitations` |
| 解析失败 | 解析失败窗口数与其后续处置（重试/升级/疑似） | `run_log.json.parse_failures`（FR-043） |

---

## 6. 第五章：参数与成本（parameters_and_cost）

**必含内容**

| 子节 | 条目 | 数据来源 |
|------|------|---------|
| 窗口参数 | 窗长、步长、初筛 fps、聚焦 fps/宽度、连续性 fps/帧数上限、放大倍数 | `AnalysisPlan`（**实际采用值**，即降级后） |
| 载荷参数 | 单次调用帧数上限、宽度、JPEG 质量、去冗目标帧区间（8-15）、实际去冗统计 | `AnalysisPlan.frame_payload/ssim_dedup`、`run_log.json.payload_stats` |
| 提示词版本 | 全部实际使用的 `名称@版本` | `run_log.json.prompt_versions_used`（FR-037） |
| 模型 | fast/strong 的模型标识与各自的调用数 | `run_log.json.models` |
| 调用与 token | 调用次数、输入/输出 token、按分钟视频的归一值、缓存命中数 | `BudgetLedger.used`（FR-045） |
| 耗时 | 端到端耗时 + 各阶段耗时（P0-P6 逐行） | `run_log.json.stages`（FR-049） |
| **降级记录** | 逐条：`seq`、动作、触发原因、发生阶段、降级前/后参数、是否生效 | `BudgetLedger.degradations`（**逐条一致**，SC-008） |
| 对照与有效性 | 对照窗构成、假阳率基线、正/负对照结果 | `ControlWindowResult`（FR-009/021） |
| 时间口径 | 容器时长、实测帧数、`帧数/fps`、差异值与是否标记 | `VideoProfile`（FR-002、SC-012） |
| 复现性 | `run_id`、`config_fingerprint`、场景包版本、GT 版本引用 | `run_log.json`（FR-049，006 对比表归因） |

**约定**：本章是**审计章节**——出现"配置降级"而本章未列，即为发布阻断缺陷（宪法 V 验收门）。

---

## 7. 第六章：人工复核建议（human_review）

**必含内容**
1. 建议重点复核的时刻列表（按优先级排序）：每条含**时刻**、**理由**（引用具体证据缺口或冲突，如"间隙归零但物体出画，测量退化"）、**建议动作**（如"调阅原始视频 12.2-14.8s 段"）。
2. 复核优先级判据：疑似事件 > 证据不全 > 低置信度 > 测量退化 > 伪影嫌疑；同级按严重度。
3. 明确一句话边界声明（中英双语，措辞与 §8 一致）：本报告仅为初步线索，不构成任何责任认定，最终结论以人工复核为准。

**数据来源**：`Report.human_review[]`、`Event.human_review`、`Event.limitations`。

---

## 8. 措辞红线（FR-040、宪法「产品红线」）

**强制口径**
- 允许：**初步线索**、**疑似**、**建议人工复核**、**监测到**、**检出**、**未能确认**、**证据不足**、**需进一步核验**。
- 禁止（生成前扫描并**拦截报错**，T078）：
  1. **责任认定类**：责任方、全责、主责、次责、主要责任、次要责任、过错方、违规方、起因认定、定责、追责、判定责任；
  2. **赔偿/理赔类**：赔偿、赔付、理赔、索赔、损失金额、保险责任；
  3. **越界结论类**：已避免事故、避免了事故、成功拦截、零事故（作为本次分析结论时）；
  4. **人身/法律定性类**：犯罪、违法（作为定性结论时除外的场景包事件名词）、肇事；
  5. **伪确信类**：一定、必然、可以肯定（用于事件定性时）。
- **事件定型的表述边界**：可以写"检测到接触（测量：间隙归零 + 冲击转折）"，不得写"某某负有责任"或"某某全责"。
- **实体角色中性**：报告中的角色只允许 A车/B车/前车/后车/骑行者/行人等中性标签（`Event.entities[].role_*`），禁止"责任方/被撞方"式表述（与 [event.schema.json](event.schema.json) 的 `role_code` 枚举一致）。

**扫描实现约定**：`p6_report.py` 在渲染前对全部待输出文本（含 `rationale`、`name_*`、`guidance_*`、模型原话之外的生成文本）执行禁用词扫描；命中即中断生成并给出字段路径（`Report.redline_scan = {passed: false, hits: [...]}`，不得产出"带毒"报告）。模型原话**不参与**扫描（属引证，不是平台表述），但必须在报告中与平台结论视觉区分（引用块 + 出处标注）。

---

## 9. 双语同源规则（FR-039、FR-052、宪法 IV）

1. **同源**：中文版与英文版由**同一 `Report` 对象**渲染；差异只允许出现在文案层（章节标题、表头、模板句、类型名/严重度/处置指引的 i18n 取值）。
2. **不翻译部分**：`evidence.model_quotes`（原话 + 语言标注）、`rationale`（模型/管线生成的原始表述）、脚本路径、模型标识、`run_id`、`prompt_version`、代码类标识符。
3. **必须双语的部分**：章节标题、表头、事件类型名（`name_zh/name_en`）、严重度（`severity_levels.*`）、处置指引（`guidance_zh/guidance_en`）、实体描述（`desc/desc_en`）、局限代码文案、退出/降级原因说明。
4. **缺翻即失败**：渲染前校验报告所需 key 在目标语言下均存在；缺一即报错（`i18n.strings` 的缺翻检测，T031/T100），不得以原文降级填充（宪法 IV 验收门）。
5. **语言参数不改变模型行为**：`--lang` 只影响 P6（见 [cli.md](cli.md) §1.2），因此中英两版的数据、调用数与 token 完全一致。

---

## 10. 渲染一致性检查单（实现与评审共用）

- [ ] 六章齐全且顺序固定（T080）。
- [ ] 正文事件的 `evidence` 三元组全部非空（SC-007）；证据不全者出现在第四章。
- [ ] `events.json` 的全部事件 id 在报告中出现且仅出现在一处语义位置（正文或局限）。
- [ ] 每条降级出现在第五章，且与 `run_log.json.degradations` 逐条一致（SC-008）。
- [ ] 页眉含提示词版本、模型、`schema_version`（FR-037）。
- [ ] 中英两版章节与字段一一对应，缺翻数 = 0（SC-009、T082）。
- [ ] 措辞红线扫描通过（`redline_scan.passed == true`，FR-040、T081）。
- [ ] 未检出场景下：假阳率基线 + 配置有效性 + "未检出 ≠ 不存在"三件套齐备（宪法 V/VI）。
- [ ] Markdown 与 HTML 的结论条目一一对应（T079）。
