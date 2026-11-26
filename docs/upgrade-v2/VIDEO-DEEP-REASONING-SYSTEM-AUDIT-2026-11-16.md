# 视频深度推理系统审计：距离“视频分析领域的 Claude Code”还有多远

> 日期：2026-11-16  
> 范围：当前工作树的代码、规格、已有真实验证记录与本地纯函数探针。  
> 口径：本文不重跑真实付费网关，不把已有 fixture、单次演示或工具轨迹当作准确率；所有“当前判断”均针对通用视频深度推理，而非否定交通等专用管线的已有价值。

---

## 0. 执行摘要

### 一句话结论

**当前项目已经跨过“会调工具看视频”的门槛，但还没有跨过“能围绕目标持续证明/否证假设并正确结案”的门槛。**

更准确的定位是：

> **具备真实 openjiuwen ReAct 取证能力、丰富 CV/报告/索引零件和良好证据意识的多引擎视频分析平台，正在向统一调查型 Agent 迁移。**

它还不是一个可通用承诺的“视频深度推理 Agent”，更不是“视频分析领域的 Claude Code”。

### 当前成熟度

| 阶段 | 定义 | 当前判定 |
|---|---|---|
| M0 固定检测与报告管线 | 场景明确的候选、测量、报告、产物 | **部分成立，交通最强；独立 GT 仍不足** |
| M1 工具增强的视频观察 | 模型能自主抽帧、回看、放大、检测、读字 | **基本成立** |
| M2 持续调查闭环 | 有子目标、动态工具选择、改判、停止、记忆、恢复 | **部分成立，控制面和状态仍分裂** |
| M3 可靠的单视频深度推理 | 对象关系、状态变化、事件链、计数、反证、校准 | **未成立** |
| M4 长时、多源、跨域联合推理 | 长视频增量处理、多摄像头联合、音频、跨域复用 | **仅有孤立 BUILD/for-each 骨架** |
| M5 Claude Code 级通用产品生态 | 未见任务可解、技能可扩展、质量可证、成本可控、工作可恢复 | **距离最远** |

**当前大致在 M1 向 M2 过渡期。** 如果一定要做非测量性的主观量化：平台与零件完成度约 55–65%，核心目标能力约 20–30%。用于通用深度推理的独立人工答案、证据、因果链和覆盖需求 GT 目前为 0 套；窄域交通事件 GT 只能用于专用回归。平台功能完成度、目标能力完成度和证据可信度必须分开，不能用功能数量代替目标完成度。

### 距离的本质

距离不是“再增加几个工具/场景包/页面”，而是三次能力跃迁：

1. **工具调用 → 持续调查**：一个执行器、一个工作状态、一个证据轨迹。
2. **持续调查 → 可靠推理**：对象级关系、假设与反证、正确停止、有效测量、可校准结论。
3. **可靠推理 → 长时多源通用**：增量目录、跨轮记忆、多视频联合、独立 GT、可复现的质量—成本曲线。

---

## 1. 先肯定：哪些资产是真实且应该保留的

### 1.1 openjiuwen 与工具循环不是贴牌

系统确实构造并运行 `ReActAgent`，模型可以在循环中选择工具，而不是全部输出都由固定脚本生成，见 [`harness/runtime.py:318-405`](../../src/panoptes/agent/harness/runtime.py#L318-L405)。默认聊天也已提供 ReAct 取证回调，见 [`platform/agent_api.py:1010-1147`](../../src/panoptes/platform/agent_api.py#L1010-L1147)。

**判断**：通用 Agent 的执行底座已经存在，不需要重写。

### 1.2 视频取证零件很丰富

已有 `scan / dense_frames / zoom / motion_map / detect_window / count_instances / measure_gap_window / read_frame_text / crop_window / skim_fast / bbox_overlay / render_hud / build_index / run_pipeline` 等工具。注册与权限边界见 [`harness/specs.py:120-219`](../../src/panoptes/agent/harness/specs.py#L120-L219)。

**判断**：粗看、细看、检测、测量、裁切、索引、生产管线的零件足够做第一阶段收编，缺的不是继续堆同类工具。

### 1.3 证据、降级和平台安全基础是优势

证据三元组、测量有效性、失败不等于没有、租户隔离、只读默认、写操作确认、成本与运行审计，都是正确方向。`run_pipeline` 的用户原话 + 新轮次 + 计划时效确认机制见 [`loop/platform_tools.py:422-474`](../../src/panoptes/agent/loop/platform_tools.py#L422-L474)。

**判断**：这些纪律应提升到通用 Agent 主循环，而不是只留在交通管线和规格里。

### 1.4 交通专用管线证明了“复杂证据链可交付”

交通感知、测量、报告、HUD 和双语产物是当前最完整的垂直能力。但 2026-10-20 的种子实测仍有四段正样本未按 GT 定型和定位、只有负样本正确为 0，见 [`002 validation:25-34`](../../specs/002-agent-runtime/validation-2026-10-20.md#L25-L34)。所以它是强资产，不是泛化正确性的证明。

### 1.5 长视频 BUILD 已有真实工程证据

电影线已经完成长片镜头/场景/角色簇/幕/关系边等真实构建。2:36:58 影片的一次卡片阶段约 429K 输入 + 41K 输出 token，整体约 26.5 分钟，见 [`040 validation:250-276`](../../specs/040-film-narrative-index/validation.md#L250-L276)。

**判断**：长片离线结构索引可行，但它证明的是 BUILD，不是 QUERY 质量、角色身份或剧情理解。

### 1.6 网球案例同时证明了“进展”和“边界”

真实网球运行出现运动图、扫描、检测、计数和多次窗口精看；最终系统承认无法可靠给出两名球员各自击球次数，见 [`T154 report:16-47`](./evidence/general-tennis-2026-11-11/report.md#L16-L47)。

**判断**：这是很好的诚实降级，但应记为“工具环与边界意识成立、球员级计数未完成”，而不是“通用体育推理成功”。

---

## 2. 最重要的概念纠偏：没有预置特征，不等于不需要感知

用户目标中的“没有特征值也能推理”，正确含义应该是：

> **不为每个目标预先训练闭集检测器，也不靠单一特征模板匹配；通过任务驱动的开放词汇感知、时序关系、场景知识、外部知识和多轮证据组合完成推理。**

它不意味着 Agent 可以绕过对象检测、跟踪、分割、姿态、OCR、ASR、时间对齐和有效性判断。

“谁移动了某个物体”这类通用问题至少需要：

1. 目标在某时刻存在/不存在；
2. 跨帧同一目标关联；
3. 人与物的持有、接触、遮挡和交接关系；
4. 状态变化的时间点；
5. 候选行为者及行为方向；
6. 掉落、主人移动、正常交接、遮挡、误检、相似目标等替代解释；
7. 支持、反证和仍未知部分的分别表达。

当前系统较强的是第 1 步和部分第 6 步的文字表述，最缺的是第 2–5 步的可验证结构。**深度推理不是更长的 VLM 描述，而是“对象状态 + 关系变化 + 假设检验”。**

---

## 3. 十个结构性问题

## 3.1 “去档位”没有等于“统一模型执行循环”

### 代码事实

- `dispatch()` 仍先计算 intent，再按 search/observe/compare/act/report 映射固定 ops，见 [`loop/dispatch.py:266-361`](../../src/panoptes/agent/loop/dispatch.py#L266-L361)。关键词被移到 NLU 文件，但路径选择语义仍在。
- `_tool()` 产生的 `args={}`，且所有工具使用同一个 `reasons[0]`，见 [`loop/dispatch.py:217-219`](../../src/panoptes/agent/loop/dispatch.py#L217-L219) 和 [`loop/dispatch.py:447-457`](../../src/panoptes/agent/loop/dispatch.py#L447-L457)。这不是带窗口、ROI、预算和逐工具理由的真实执行计划。
- `shape` 又成为 core 的真正执行分支依据，见 [`core.py:1403-1495`](../../src/panoptes/agent/core.py#L1403-L1495)。
- A0–A4 仍被旧选择器、循环准入和确认端点消费，见 [`loop/runtime.py:165-217`](../../src/panoptes/agent/loop/runtime.py#L165-L217) 和 [`platform/agent_api.py:1286-1347`](../../src/panoptes/platform/agent_api.py#L1286-L1347)。用户可见回答也仍出现 A0/A2/A4 文案，见 [`core.py:1507-1512`](../../src/panoptes/agent/core.py#L1507-L1512)。
- 计划至少来自静态 dispatch、ReAct 前计划器、InvestigationLoop Planner 和 ReAct 自身四处。ReAct 前计划器见 [`agent_runtime.py:1913-1955`](../../src/panoptes/agent/agent_runtime.py#L1913-L1955)，另一套 Planner 见 [`loop/service.py:117-126`](../../src/panoptes/agent/loop/service.py#L117-L126)。

### 判断

**当前是“确定性 Turn 路由器 + 多个可替换执行器”，不是一个统一 Agent Core。** openjiuwen 内部确实模型主导，但进入哪个引擎、是否走管线、是否旧深推理、是否多视频，仍由外部代码预先决定。

这也形成规格—代码漂移：任务记录宣称删除 intent→level，但代码仍完整保留 intent 分支。`check_no_ladder` 主要检查 level 比较，而不是 intent→固定路径，见 [`check_no_ladder.py:114-138`](../../scripts/check_no_ladder.py#L114-L138)。

---

## 3.2 停止条件可以在子目标未闭合时提前收工

### 代码事实

InvestigationLoop 的 `_should_stop()` 在存在一条判读且有一次 fine 观察后直接返回 true，不检查 open goals、全片覆盖或测量是否完成，见 [`loop/service.py:478-509`](../../src/panoptes/agent/loop/service.py#L478-L509)。`_drive()` 在每次观察后都会调用它，见 [`loop/service.py:420-430`](../../src/panoptes/agent/loop/service.py#L420-L430)。

本地纯函数探针：构造两个仍为 open 的子目标，加入一次 `interpreted=true` 的 fine 观察后，`_should_stop(state)` 返回 `True`。

此外：

- `planned=True` 即使没有实际生成子目标也会设置；`(planned and not _open_goal)` 又可结束循环，见 [`loop/service.py:361-371`](../../src/panoptes/agent/loop/service.py#L361-L371)。
- 最终复核发生在 `_finish`，不支持不会打回调查循环，见 [`loop/service.py:299-305`](../../src/panoptes/agent/loop/service.py#L299-L305) 和 [`loop/service.py:723-740`](../../src/panoptes/agent/loop/service.py#L723-L740)。
- 默认 ReAct 主要靠模型自行收尾和硬迭代/超时上限，没有统一的证据充分性停止契约。

### 判断

**会调用工具不等于会结案。** 正确停止必须依据“用户问题与子问题是否已回答、交付物是否完成、替代假设是否处理、剩余动作的证据增益”，而不是“已经有过一次细看”。

---

## 3.3 测量与因果关系可能沦为形式补边，且测量结果进不了综合推理

### 旧 012 控制器风险

- 事件链先按相邻节点加 `before`，随后只要“全局存在任一测量”或证据 ID 数达到两个，就增加 `triggers`，见 [`reasoning/link.py:121-129`](../../src/panoptes/agent/reasoning/link.py#L121-L129)。
- `_has_measurement()` 只检查方法前缀或模态，不要求测量对应当前节点、实体对或机制，见 [`reasoning/controller.py:1102-1104`](../../src/panoptes/agent/reasoning/controller.py#L1102-L1104)。
- 节点证据可由时间接近的观察补齐，见 [`reasoning/controller.py:1080-1094`](../../src/panoptes/agent/reasoning/controller.py#L1080-L1094)。

**判断**：时间共现不能被自动升级成因果机制。每条机制边至少需要主体/客体、作用关系、时间顺序、机制证据和替代解释。

### InvestigationLoop 的另一侧问题

- `track` 和 `measure` 的结果没有 `interpreted=true`，见 [`loop/adapters.py:196-242`](../../src/panoptes/agent/loop/adapters.py#L196-L242) 和 [`loop/adapters.py:244-295`](../../src/panoptes/agent/loop/adapters.py#L244-L295)。
- `_digest()` 只汇总 interpreted 观察，因此测量与轨迹被排除在最终综合文本之外，见 [`loop/service.py:469-475`](../../src/panoptes/agent/loop/service.py#L469-L475) 和 [`loop/service.py:512-538`](../../src/panoptes/agent/loop/service.py#L512-L538)。
- 子目标修订只读取本次观察的 `summary_zh`，轨迹/测量无法像视觉描述一样驱动修订，见 [`loop/service.py:405-424`](../../src/panoptes/agent/loop/service.py#L405-L424)。

**判断**：一边可能“测量乱补因果”，另一边可能“测量存在但不参与推理”。正确形态是**测量作为一等证据进入统一 EvidenceGraph，并绑定到具体对象、关系和 Claim**。

---

## 3.4 覆盖账本记录“碰到了多少秒”，不完全等于“看见了多少关键时刻”

### 代码事实

- `note_coverage()` 对 zoom/dense 的整个时间窗写入 `inspected`，见 [`loop/runtime.py:242-271`](../../src/panoptes/agent/loop/runtime.py#L242-L271)。
- `is_negative_ready()` 只要求没有 unknown/failed，且 sampled/indexed 为零，见 [`loop/coverage.py:313-325`](../../src/panoptes/agent/loop/coverage.py#L313-L325)。
- 本地探针：对 101 秒视频只调用一次 12 帧 zoom，账本会形成 `inspected=101s / unknown=0`，并使 `negative_ready=True`。这是语义探针，不是实际视频质量结果，但直接暴露了规则漏洞。
- `motion_map` 默认只有 24 个采样点和一个全局峰，见 [`eyes.py:174-210`](../../src/panoptes/agent/eyes.py#L174-L210)。一小时视频约每 150 秒才有一个点。
- `scan` 虽最终只保留少量帧，却先按 fps 解码整个区间，再均匀减帧，见 [`eyes.py:88-121`](../../src/panoptes/agent/eyes.py#L88-L121) 和 [`media/frames.py:193-215`](../../src/panoptes/media/frames.py#L193-L215)。因此“只看 12 帧”不等于“只解码 12 帧”。

### 判断

需要区分四种覆盖：

1. **时间跨度覆盖**：工具窗口触及了哪些秒数；
2. **采样密度覆盖**：窗口内实际看了哪些帧、最大空洞多大；
3. **空间/目标覆盖**：看了全图还是某个 ROI、是不是正确对象；
4. **问题证据覆盖**：对当前 Claim 必需的状态、关系和反证是否都有证据。

**全片时间轴被窗口拼满，不代表短事件没有漏。** 否定结论必须同时满足问题相关覆盖与该配置的漏检对照，不能只看分区秒数。

---

## 3.5 工具输出仍不足以支撑对象级动作、关系与计数

### 关键反例

- 默认 ReAct 的 `inspect_video_window` 没有 ROI/bbox 参数，见 [`agent_runtime.py:383-390`](../../src/panoptes/agent/agent_runtime.py#L383-L390)；`tool_zoom()` 未给框时只取画面中央 50%，见 [`eyes.py:131-147`](../../src/panoptes/agent/eyes.py#L131-L147)。用户说“放大左边那个目标”时无法保证裁对。
- `detect_window` 将各帧检测直接累加，见 [`agent_runtime.py:547-584`](../../src/panoptes/agent/agent_runtime.py#L547-L584)。这是 detection 数，不是唯一对象数。默认主检测器是 COCO 80 类，见 [`smallmodel/detector.py:21-36`](../../src/panoptes/smallmodel/detector.py#L21-L36)；交通适配才映射为 6 类，工具说明与实际默认路径存在漂移。
- `direction_reversal` 把所有 merged track 的点展平后计算，未保持 track_id 约束，见 [`loop/counting.py:309-326`](../../src/panoptes/agent/loop/counting.py#L309-L326)。多目标或 ID 切换会制造虚假反转。
- 默认 `measure_gap_window` 对窗口内所有检测对取最小像素间隙，而不是指定实体或持续轨迹对，见 [`agent_runtime.py:694-735`](../../src/panoptes/agent/agent_runtime.py#L694-L735)。
- InvestigationLoop 的 `track(entity_id=...)` 因没有实体登记表而拒绝，只能按类别过滤，见 [`loop/adapters.py:196-205`](../../src/panoptes/agent/loop/adapters.py#L196-L205)。
- 真正姿态关键点仍为空，见 [`perception/pose.py:47-52`](../../src/panoptes/perception/pose.py#L47-L52)。`posture` 只是最大 person 框高宽比启发式。
- 目标模板模块明确“接线前不注册成原语”，见 [`tools/target.py:18-24`](../../src/panoptes/agent/tools/target.py#L18-L24)。

### 判断

这些工具适合做弱候选，不能直接支撑“谁拿了什么”“谁导致状态变化”“各自做了几次”。当前尤其缺：

- 查询条件驱动的目标检测/分割与 referring expression；
- 稳定的 tracklet/entity ID 与人—物关系；
- 指定实体对的测量；
- 动作实例与行为者关联；
- 跨块、跨窗的实体连续性。

---

## 3.6 预处理与记忆尚未形成“少看但更准确”的经济闭环

### 代码事实

- 长视频无索引时，InvestigationLoop 原计划先建档，实际改成 `mode=direct` 并记录 `catalog_build_out_of_scope`，见 [`loop/service.py:241-249`](../../src/panoptes/agent/loop/service.py#L241-L249) 和 [`loop/service.py:196-206`](../../src/panoptes/agent/loop/service.py#L196-L206)。
- `build_index` 工具虽已存在，但它是另一条显式工具路径，不是默认调查前的统一自动阶段。
- 分段索引主要是 2fps 帧差/直方图变化与最长 120 秒分段，见 [`retrieval/segments.py:23-29`](../../src/panoptes/retrieval/segments.py#L23-L29)。它不是实体、动作或关系目录。
- 帧缓存只缓存 JPEG 抽帧，不缓存检测、跟踪、OCR、动作和语义判读；键是路径 + size + mtime，而不是内容 hash，见 [`media/frame_cache.py:1-14`](../../src/panoptes/media/frame_cache.py#L1-L14) 和 [`media/frame_cache.py:40-59`](../../src/panoptes/media/frame_cache.py#L40-L59)。
- BUILD 检测按 120 秒块处理，明确不做跨块 stitching，见 [`catalog/detect_stage.py:1-30`](../../src/panoptes/catalog/detect_stage.py#L1-L30) 和 [`catalog/detect_stage.py:330-340`](../../src/panoptes/catalog/detect_stage.py#L330-L340)。
- 通用会话记忆主要是 slots、最近文本与 coverage，见 [`agent/memory.py:70-104`](../../src/panoptes/agent/memory.py#L70-L104)。实体时间线/实例台账在继承投影中明确被丢弃，见 [`loop/inherit.py:77-83`](../../src/panoptes/agent/loop/inherit.py#L77-L83)。
- EvidenceUnit 命中 match 后仍明确重新取证，见 [`core.py:1808-1815`](../../src/panoptes/agent/core.py#L1808-L1815)。默认 ReAct 接受路径还清空正式 observations/evidence ids，见 [`core.py:1647-1653`](../../src/panoptes/agent/core.py#L1647-L1653)，使证据单元更难形成。
- ReAct 接续 coverage 主要以视频时长相近判断，未走完整七项指纹，见 [`agent_runtime.py:1897-1912`](../../src/panoptes/agent/agent_runtime.py#L1897-L1912)。

### 判断

当前是“有缓存、有表、有部分继承”，不是“同一视频可持续调查”。真正的预处理需要：

> 内容/时基/工具版本 → 可恢复 BUILD → 可查询目录 → 查询时按需补算 → 结果作为 EvidenceUnit 复用 → 版本变化局部失效。

如果命中证据仍重看，就无法证明预处理减少重复计算，更无法证明它提高准确率。

---

## 3.7 证据链“可追溯”不等于“内容为真”，复核员也没有独立看到像素

### 代码事实

- 默认 ReAct 的回答主要是 text + tool_trace，见 [`core.py:746-764`](../../src/panoptes/agent/core.py#L746-L764)。它没有像交通管线一样为每次观察生成统一的 Observation/Claim/引用集合。
- Verifier 的隔离上下文明确没有视频和工具，只有 Claim、证据指针与判据，见 [`roles/verifier.py:1-8`](../../src/panoptes/agent/roles/verifier.py#L1-8)。
- judge 使用 `call_text` 而不是视觉调用，见 [`loop/verifier_judge.py:42-46`](../../src/panoptes/agent/loop/verifier_judge.py#L42-L46)。
- 官方总结也承认同一模型复核不是第三方独立验证，见 [`roles/verifier.py:698-714`](../../src/panoptes/agent/roles/verifier.py#L698-L714)。

### 判断

当前复核能检查“有没有证据指针、测量是否声明有效、文本是否表面一致”，但不能可靠发现“窗口描述本身 hallucinate 了”。同一模型的第二次口头复核也不是独立证据。

需要把验证拆成四层：

1. **形式验证**：引用存在、时间一致、测量有效、schema 合法；
2. **内容验证**：复核者实际读取帧/片段/轨迹/OCR/ASR，确认观察内容；
3. **推理验证**：Claim 是否超出证据，替代解释是否被排除；
4. **独立验证**：不同测量方法、不同模型/传感器或人工复核。

---

## 3.8 多视频是 for-each 后合并，不是联合调查

### 代码事实

- 每路独立运行同一个 ReAct，child claim 固定 unknown，父级做三态合并与 dossier，见 [`multi_video.py:14-18`](../../src/panoptes/agent/multi_video.py#L14-L18) 和 [`multi_video.py:212-262`](../../src/panoptes/agent/multi_video.py#L212-L262)。
- 父级没有根据 A 视频的新证据动态决定 B 视频下一次看哪里，也没有共享假设驱动的跨源工具计划。
- 跨时钟/ReID 目前主要是库层输入接口，未接生产多视频入口，见 [`033 validation:338-353`](../../specs/033-agent-capability-system/validation.md#L338-L353)。
- 后续真实通过案例使用同一素材的两个副本，validation 明确它不能作为跨机位独立证据，见 [`033 validation:369-381`](../../specs/033-agent-capability-system/validation.md#L369-L381)。

### 判断

for-each 证明“同一执行器可复用”，不证明跨摄像头联合推理。真正的联合调查需要：

> 全局假设 → 每路局部证据 → 跨源关联与冲突 → 根据缺口选择下一路/下一窗口 → 统一时间线与候选关系 → 人审。

---

## 3.9 音频与跨模态仍未进入生产闭环

### 代码事实

- `search_speech` 仍标 missing，见 [`tools/registry.py:34-48`](../../src/panoptes/agent/tools/registry.py#L34-L48)。
- faster-whisper 适配器已存在，但需要额外安装和权重；无依赖时 unavailable，且不做说话人分离，见 [`loop/asr_faster_whisper.py:1-10`](../../src/panoptes/agent/loop/asr_faster_whisper.py#L1-L10) 和 [`loop/asr_faster_whisper.py:20-62`](../../src/panoptes/agent/loop/asr_faster_whisper.py#L20-L62)。
- ASR stage 不在生产 `run_stage.STAGES` 列表中，列表只有 timebase/shots/detect/ocr/embed，见 [`loop/platform_tools.py:35-48`](../../src/panoptes/agent/loop/platform_tools.py#L35-L48)。
- 检索层的音频查询仍直接 unsupported，见 [`retrieval/search.py:128-134`](../../src/panoptes/retrieval/search.py#L128-L134)。

### 判断

不能再简单说“仓库没有 ASR 代码”，正确说法是：**有适配器和 BUILD stage 骨架，但没有真实配置、生产工具暴露、音视关联和真实转写验收。** 影视、教学、审讯、会议等任务因此仍缺关键证据面。

---

## 3.10 最大治理问题是：机制验证与任务正确性没有分开

### 当前证据能证明什么

| 证据 | 可以证明 | 不能证明 |
|---|---|---|
| 大量 unit/contract/property 测试 | 状态机、schema、覆盖区间、门禁和降级机制 | 真实视频答案正确、跨域通用 |
| 网球真实网关 | ReAct 会组合工具，能承认无法可靠归因 | 球员各自击球次数、体育计数准确率 |
| 多视频 for-each | 同一执行器能处理多路输入 | 跨机位联合调查、身份关联 |
| 电影长片 BUILD | 长片结构索引和成本可落地 | 镜头/角色/剧情/关系准确率 |
| 交通真实报告 | 复杂专用产物可交付 | 开放域推理和全场景召回 |
| 窗口级 GT | 指定窗口会被工具覆盖、报告事实可被复读 | 独立事件判断、开放问题答案 |

### 独立尺子仍不足

- 025 窗口 GT 明确来自平台自身报告，不是独立人工标注，见 [`gt_20.json:1-4`](../../specs/025-unified-entry-eval/gt_20.json#L1-L4)。
- 033 最小 GT 共 16 例，12 例 unannotated；电影两例是系统结构计数，音频两例只是无音轨边界，见 [`033 gt/manifest.json:6-22`](../../specs/033-agent-capability-system/gt/manifest.json#L6-L22)。
- 042 外部锚点从真实运行到报告、单帧对照和成本验收仍是未勾选任务，见 [`042 tasks.md:62-124`](../../specs/042-eval-external-anchor/tasks.md#L62-L124)。
- `dr_v1` 大量问题的预期是“无法确定”，容易把合理拒答误当智能。其草稿边界见 [`dr_v1.yaml:1-8`](../../eval/dr_v1.yaml#L1-L8)。

### 判断

**当前最缺的不是新功能，而是能够否定自己的独立评测。** 没有这把尺子，每次新增 Planner、工具或场景包都可能只是增加演示复杂度。

---

## 4. Claude Code 类比应该怎样正确使用

### 4.1 可以类比的七个机制

| Claude Code | 视频 Agent 应对等物 | 当前缺口 |
|---|---|---|
| repo map | 多尺度 Media Catalog：时基、镜头、运动、OCR/ASR、tracklet、向量、质量 | 有分段和电影索引，未统一成通用目录 |
| Read / Glob / Grep | 按窗口/帧/目标/文本/语音/关系检索 | 有基础工具，但对象与关系索引弱 |
| Bash / tests | 确定性测量、独立对照、人工或跨模型验证 | 有测量，未统一进入 Claim；独立验证不足 |
| 主循环 | 评估目标 → 选工具 → 观察 → 更新状态 → 重规划 → 停止 | 多执行器并存，停止与状态不统一 |
| 工作区状态 | 实体时间线、假设、证据、覆盖、成本、未看与交付物 | 主要是覆盖和文本历史 |
| Skills | 交通报告、区域监测、统计、电影索引等可调用 SOP | 有多个扩展体系，尚未统一 |
| diff / patch | Claim 版本、证据增量、假设改判和失效传播 | 库层有部分实现，主循环未统一 |

### 4.2 不能简单类比的地方

代码库里的文本状态廉价、精确、可复制；视频语义状态昂贵、稀疏、随机且有观测误差。因此：

- Read 一次代码通常得到确定事实，Read 一次视频窗口只得到某种采样下的观察；
- Grep 没找到字符串通常可以证明不存在，抽帧没找到目标不能证明不存在；
- 测试通过可证明代码行为符合断言，VLM 自评不能证明视觉内容正确；
- 文件 diff 很清晰，视频里的对应物应是 Claim/Entity/Hypothesis 的版本和证据增量。

**视频 Agent 的核心不是“像 Claude Code 一样循环”，而是“循环中持续维护可信的语义状态”。**

---

## 5. 建议的目标架构：一个调查会话、一个执行核、一套工具、一本证据账

### 5.1 控制面

```text
用户目标 / 追问 / 人工框选与纠错
                │
                ▼
        InvestigationSession
        （目标、范围、交付物、证据政策、预算）
                │
                ▼
       openjiuwen ReAct（唯一执行核）
        assess → plan → act → observe → revise
                │
      ┌─────────┼─────────┬──────────┬──────────┐
      ▼         ▼         ▼          ▼          ▼
   Media     Perception Retrieval  Skills     Artifacts
   scan/seek detect/track text/ASR  traffic   clips/report
   zoom/ROI  measure/gap  catalog   zone/film  HUD/bundle
      │         │         │          │          │
      └─────────┴──── EvidenceGraph / WorkingSet ─┘
                     observations
                     entities + timelines
                     hypotheses + counter-evidence
                     claims + citations + versions
                     coverage + cost + open goals
```

P0–P6、统计、监测、superpod、电影索引不再作为平行执行终点，而是 **compound tools / Skills**；内部步骤进入同一 trace，结果回写同一 WorkingSet。

### 5.2 统一工作状态

每次调查必须可序列化以下内容：

1. **TaskContract**：目标、范围、硬约束、交付物、成本、证据严格度；
2. **QuestionGraph**：子问题、依赖、验收判据、open/answered/falsified/unknown；
3. **EntityGraph**：匿名实体、tracklet、外观候选、对象关系、场景区域；
4. **HypothesisSet**：候选解释、支持、反证、未知、为什么还需要看；
5. **EvidenceGraph**：Observation → Measurement → Relation → Claim → Citation；
6. **CoverageCube**：时间 × 帧点/密度 × 空间/ROI × 模态 × 方法 × 问题；
7. **BudgetLedger**：模型调用、真实 token、CPU、墙钟、帧数、剩余量与扩张；
8. **Trace**：planned/rejected/executed/observation/revised/finished，唯一 run id；
9. **DeliveryState**：截图、片段、报告、HUD、清单是否真实完成。

### 5.3 正确停止条件

只有满足以下条件才允许 `answered`：

- 所有必需子问题已回答，或明确标为 `unknown + 原因`；
- 每条 Claim 达到其类型的证据政策；
- 替代假设没有被静默丢弃，冲突已并列或解释；
- 否定结论具备问题相关覆盖和漏检对照；
- 用户要求的交付物真实存在；
- 继续看下一步的预计证据增益低于成本，或预算触顶后明确 `partial`。

“有一次细看”“有六条观察”“工具调用到上限”都不能独立成为成功停止条件。

### 5.4 按 Claim 类型定义证据政策

| Claim 类型 | 必需证据 |
|---|---|
| 场景/属性 | 可访问帧、时间、区域、观察方法、局限 |
| 时间定位 | 候选时刻 + 前后文 + 定位误差/采样密度 |
| 唯一对象计数 | 逐实例清单、track/分割依据、去重和遮挡口径 |
| 动作次数与归因 | 动作实例 + 行为者关联 + 时序 + 判据 + 反例 |
| 持有/交接 | 人—物关系的前后状态 + 交接窗口 + 遮挡/替代解释 |
| 机制/因果 | 实体对、时间顺序、机制证据、反证、不能排除的替代原因 |
| 跨源关联 | 各自独立证据 + 时钟/拓扑 + 外观候选 + 非身份声明 |
| 否定 | 问题相关覆盖 + 采样/检测对照 + 未看与漏检边界 |

统一“帧 + 测量 + 原话”可以保留为高风险事件的强约束，但通用系统不能为了形式完整而制造无意义测量。`not_applicable` 应解释为何不需要，而不是变成仪式化填充。

### 5.5 扩展体系只保留两类制品

1. **Knowledge Pack（声明式）**：领域词、阈值、SOP、提示词、判据、报告模板、评测引用。可以零核心改代码，但只能组合已有能力。
2. **Capability Provider（真实实现）**：新检测、跟踪、测量、ASR、ReID、专用模型。通过签名 sidecar / 沙箱子进程 ABI 提供，声明输入输出、成本、覆盖、有效性、取消、健康与版本。核心源码可以零改动，但部署 artifact 必须变化。

当前外部声明包没有实现时会 `pack_no_implementation`，见 [`packs/loader.py:762-787`](../../src/panoptes/packs/loader.py#L762-L787)。这不是缺陷，而是正确边界；问题在于不能把“可安装”包装成“可运行新行业”。

Recipe、Playbook、PackFlow、Skill、PRIMITIVES、PRODUCTION、ToolSpec 等应归并成：

> 一个 capability id → 一个 provider → 一个 typed schema → 一个 tool card → 多个 UI/Planner 投影。

---

## 6. 改造顺序：先修正确性，再做能力扩张

### Phase 0｜0–4 周：冻结新需求，先停止错误结案

1. **选一个唯一执行器**：建议 openjiuwen ReAct；InvestigationLoop 的状态、覆盖、预算、验证能力收编为库/工具，旧 ReasoningController 退出平行生产入口。
2. **删除 intent/shape 执行路由**：NLU 只提取目标、范围、约束，不再决定执行器。静态 dispatch 若保留，只做预算投影，不产固定 ops。
3. **修停止**：所有子目标和交付物未闭合不得 `answered`；空计划不得一轮结束；复核不支持必须重入调查。
4. **修覆盖**：保存实际帧点、最大采样空洞、ROI、模态、问题和测量有效性；否定门不得只看窗口秒数。
5. **修对象级正确性**：zoom 增加 ROI；检测区分 detection count 与 unique entity；反转按 track 计算；测量必须指定实体对；去掉“全局 measurement ⇒ 全链 triggers”。
6. **修测量进入推理**：track/measure 以一等 Observation 进入综合、子目标修订和 Claim，而不是旁路字段。
7. **统一 Run ID 与事件**：planned 与 executed 分开；每次工具调用写 why/args/budget_left/coverage_delta/真实成本。
8. **修证据复用**：match 真正短路，mismatch/stale 重取；lookup 传完整指纹；禁止“命中仍重看”。
9. **修长视频前置**：需要建档时必须真实建档或明确 queued，不得改成 direct 后假装完成了该策略。
10. **先建最小独立评测**：在新增功能之前冻结基线，见下一节。
11. **修学习纪律**：未经人审的负记忆不得影响跳过；撤回覆盖全部读路径；索引使用真实版本指纹；失败计入所有评测分母。

### Phase 1｜1–3 个月：把单视频调查做成可靠闭环

1. 落地 TaskContract、QuestionGraph、EntityGraph、HypothesisSet、EvidenceGraph；
2. 自动异步 BUILD，分阶段恢复，增量复用检测/OCR/向量/tracklet；
3. 统一 Observation/Claim/帧引用，让 ReAct 与交通管线共享证据契约；
4. 复核者实际读取像素和原始工具产物，区分形式复核、内容复核、独立复核；
5. 默认聊天和后台作业同一任务 ID，支持取消、恢复、迟到结果和逐步快照；
6. 打通三类通用题型：
   - 时间定位与状态变化；
   - 人—物关系/持有或交接；
   - 重复动作及行为者归因。

### Phase 2｜3–6 个月：长视频、多源和音频

1. 真实 30–60 分钟视频的完整调查与成本曲线，不再用 BUILD 或 fixture 替代；
2. 查询条件驱动的开放词汇检测/分割、目标跟踪、跨块实体拼接；
3. 实际 ASR 配置、词级时间戳、可选说话人分离、音视关联；
4. 多视频改为全局假设驱动的联合循环，而不是 for-each 后合并；
5. 使用真正不同机位、不同时间、不同场景的素材，完成时钟与拓扑验收；
6. 证明记忆收益：同题/追问减少重复媒体计算，同时正确性不下降。

### Phase 3｜6–12 个月及以后：领域复制与生态

1. 交通报告作为首个 certified compound skill；
2. 体育/工厂动作归因作为时序关系 skill；
3. 电影叙事作为长视频 + ASR + 人物图 skill；
4. 公共治安在身份/隐私/人工复核完备后扩展；
5. 教学需要课堂行为判据和独立 GT；
6. 医疗必须最后，需要专用数据、风险边界、人审 SOP 和合规评估；
7. 在线值守最后做，复用同一调查内核和工具，不另建 Agent。

---

## 7. 独立评测体系：先能证明自己错，才能谈通用

### 7.1 最小可行基准

先做一个可完成、可复核的小基准，而不是继续扩大草稿：

- **20 个时间定位/状态变化任务**；
- **20 个对象关系/持有或交接任务**；
- **20 个重复动作与行为者归因任务**；
- **20 个假前提、硬负样本、遮挡/镜头运动/多实例任务**；
- **10 个 30–60 分钟长视频任务**；
- **10 个真正多机位任务**。

每项包含：源视频与内容 hash、独立匿名实体 ID、关键区间、状态迁移、正确/可接受答案、不可接受答案、必须引用的证据、常见替代解释、标注者与复核者。关键样本双人标注并 adjudicate；按源视频/场景切分 dev/test，避免同片泄漏。

随后再扩到跨行业 300–500 个任务。TempCompass 等外部锚点用于时序对照，不替代自有产品 GT。

### 7.2 必须同时保留的简单基线

1. 单帧 VLM；
2. 均匀抽帧 + 同一 VLM；
3. 固定窗口/固定管线；
4. 无记忆 Agent；
5. 无索引 Agent；
6. 无复核 Agent。

如果统一 Agent 不能在同模型、同预算下稳定超过这些基线，就不能证明复杂控制面有价值。

### 7.3 指标分层

| 层 | 指标 |
|---|---|
| 定位 | window recall@k、时间 IoU、中心误差、短事件漏检率 |
| 对象 | entity/track 关联准确率、重复/碎片率、目标对选择准确率 |
| 实例 | 实例 F1、计数 MAE、行为者归因准确率 |
| 关系/状态 | 状态迁移 F1、持有/交接 F1、机制边 precision/recall |
| 答案 | 完整正确率、部分正确率、错误自信率、拒答率 |
| 证据 | 引用可访问率、引用支持率、证据完整性、测量有效率 |
| 覆盖 | 声明覆盖与实际帧点一致率、未声明空洞率 |
| 推理过程 | 子目标闭合率、无效动作率、重复动作率、错定位恢复率 |
| 校准 | selective accuracy、risk–coverage、假前提正确拒答、错误确认率 |
| 稳定性 | pass@1、pass^k、同题改写波动、重跑差异 |
| 成本 | 真实 token、模型调用、CPU 秒、墙钟 p50/p95、存储与重复解码 |
| 产品 | 人工复核接受率、复核耗时节省、每小时视频人审分钟数 |

### 7.4 结果分类必须分开

- 完整正确；
- 部分正确；
- 合理拒答；
- 错误拒答；
- 错误答案；
- 错误确认/过度自信；
- 证据正确但推理错误；
- 推理碰巧正确但证据不支持。

**对可解任务，合理拒答不能被等同为推理成功。** 网球案例应记为“运动类型正确、部分窗口观察有效、球员级计数未解决且诚实暴露”，而不是用“诚实”掩盖任务未完成。

### 7.5 B0：先验证评测器本身不会“放水”

在跑模型成绩之前，需要先过评测器可信性门。当前已能指到这些具体问题：

- `dr_v1` 的真实运行异常被放入 failures 后直接 continue，聚合只使用成功返回行，见 [`eval/deep_reasoning.py:352-374`](../../src/panoptes/eval/deep_reasoning.py#L352-L374)。网络失败、超时和崩溃因此可能不进入分母。
- 56/60 题期望拒答，且大量“无法确定”来自未标注状态；词面接受与拒答判定可能把保守话术变成高分，见 [`eval/deep_reasoning.py:38-68`](../../src/panoptes/eval/deep_reasoning.py#L38-L68)。
- 025 的 gold 来自平台报告，运行评测又会自动绑定同视频已完成任务，形成“平台报告 → gold → 系统读报告 → 判分”的 witness 回路，见 [`scripts/eval_evidence_loop.py:57-74`](../../scripts/eval_evidence_loop.py#L57-L74)。它只能做回归，不能做独立泛化。
- 032 调查题的 `expect=positive` 只是素材假设，`NOT_FOUND` 也不计 failed，见 [`scripts/eval_investigation_qa.py:201-215`](../../scripts/eval_investigation_qa.py#L201-L215) 和 [`scripts/eval_investigation_qa.py:269-292`](../../scripts/eval_investigation_qa.py#L269-L292)。17 PASS / 4 NOT_FOUND 不能换算成 81% 准确率。
- 覆盖完成率把 fine 与 index_only 都纳入，见 [`eval/deep_reasoning.py:103-111`](../../src/panoptes/eval/deep_reasoning.py#L103-L111)，与“没看画面不能否定”不是同一口径。
- 默认记忆消融每题新建 controller 且 db=None，两个对照臂都没有真实历史，见 [`eval/deep_reasoning.py:267-272`](../../src/panoptes/eval/deep_reasoning.py#L267-L272)，不能证明记忆收益。
- 交通 bench 捕获异常后返回空预测，可能把系统失败折成“无事件”，见 [`eval/bench.py:136-157`](../../src/panoptes/eval/bench.py#L136-L157)。

因此需要一组 **B0 mutation tests**：永远拒答、错时刻、空证据、无权限 citation、局部 zoom、VLM 失败、超时、错误记忆和索引换代。任何作弊臂都必须低分或失败，失败、拒答、超时、路由错误全部保留在分母，报告 `correct+valid / correct+invalid / incorrect+valid / failed` 四类，禁止“答案碰巧对但路径非法”被平均。

### 7.6 记忆与撤回还有几条必须立即收口的红线

1. **负记忆不能未经人审自动生效。** 旧控制器在模型否证后直接写 `negative_findings`，见 [`reasoning/controller.py:1189-1204`](../../src/panoptes/agent/reasoning/controller.py#L1189-L1204)，后续轮又可据此跳过窗口，见 [`reasoning/controller.py:648-676`](../../src/panoptes/agent/reasoning/controller.py#L648-L676)。这与学习队列“pending_review → approved 才 active”的纪律不一致，见 [`loop/learning.py:73-97`](../../src/panoptes/agent/loop/learning.py#L73-L97)。一次错误否证可能形成自证循环。
2. **索引版本需要真实版本，而不是 ready/missing。** 当前指纹只记录索引是否存在，见 [`loop/fingerprint.py:32-47`](../../src/panoptes/agent/loop/fingerprint.py#L32-L47)，同一 ready 状态下换代不会触发失效。生产 EvidenceUnit lookup 也没有传当前 fingerprint，见 [`core.py:1151-1162`](../../src/panoptes/agent/core.py#L1151-L1162)。
3. **VLM 失败必须回滚覆盖等级。** 当前在视觉判读之前已写入 inspected，VLM 失败后只返回错误，未把此前覆盖改为 failed，见 [`agent_runtime.py:424-449`](../../src/panoptes/agent/agent_runtime.py#L424-L449) 和 [`agent_runtime.py:462-487`](../../src/panoptes/agent/agent_runtime.py#L462-L487)。
4. **撤回必须覆盖所有读路径。** `list_negative_findings` 有撤回过滤，而 `list_summaries` 没有，见 [`evidence/memory.py:175-198`](../../src/panoptes/evidence/memory.py#L175-L198) 和 [`evidence/memory.py:248-259`](../../src/panoptes/evidence/memory.py#L248-259)。被撤回摘要不能继续进入后续规划。
5. **Claim 版本链仍未统一持久化。** `loop/claims.py` 有 revision/as_of 库层，但模块明确不写 DB，见 [`loop/claims.py:1-14`](../../src/panoptes/agent/loop/claims.py#L1-L14)。主循环与历史报告需要同一条可回放版本图，而不是部分 state 原地 UPDATE。
6. **记忆召回必须过滤零相关。** `evidence.memory.recall` 目前计算 overlap 后未过滤 score=0，见 [`evidence/memory.py:374-384`](../../src/panoptes/evidence/memory.py#L374-384)，无关记忆也可能进入规划上下文。

---

## 8. 产品与管理上应立即停止的事情

1. 暂停新增场景包、专用 `*_pipeline.py`、新 Planner、新 run store 和同主题 spec；
2. 暂停用 tasks.md 勾选数、FR 数量、测试数量衡量“像不像 Claude Code”；
3. 暂停用 for-each、电影镜头数、关系边证据率证明通用智能；
4. 暂停把声明式 Pack 安装成功说成新行业可运行；
5. 暂停用同一模型的第二次口头回答充当独立视觉验证；
6. 暂停把“命中证据仍重新取证”称为记忆已闭环；
7. 暂停在默认离线调查尚未稳定前推进 017 在线后端；
8. 暂停医疗、跨机位身份确认、实时告警等高风险能力承诺；
9. 不推倒重写平台，不训练一个“更大的通用 VLM”来替代证据和评测；
10. 不再让旧规格继续写“已完成”，而代码仍保留相反行为；规格、validation、代码必须三方对账。

---

## 9. 时间与资源的现实估计

以下仅是工程判断，不是承诺，假设有 4–6 人核心团队（Agent 后端、CV、数据评测、前端/产品），且冻结新需求：

| 目标 | 粗略周期 | 退出条件 |
|---|---:|---|
| 修 correctness 与建立最小独立尺子 | 4–8 周 | 唯一执行器、正确停止/覆盖、可复用证据、首批独立 GT |
| 有限场景的可信单视频调查 | 3–6 个月 | 三类题型真实达标、简单基线被稳定超过、成本可复现 |
| 长视频 + 多源 + 音频的可用版本 | 6–12 个月 | 真实 30–60 分钟、多机位非副本、ASR、恢复与增量复用 |
| 跨行业技能生态与产品化 | 12–24 个月持续建设 | 每领域独立 GT、Provider/Skill 可复制、灰度/回滚/人审成熟 |

如果团队只有 1–2 人，周期应按更保守估计。开放式因果、意图和跨域叙事理解仍有研究不确定性，**不能承诺在固定日期达到“任何视频都像人一样看懂”。**

---

## 10. 最终裁决

### 当前最准确的对外表述

> 已具备通用视频调查 Agent 的真实雏形：模型能自主调用多种视频取证工具，平台具备证据、降级、审计和若干专用分析产物；目前正在统一执行循环、对象级证据、工作记忆与独立评测。

### 不应该使用的表述

- “已经是视频分析领域的 Claude Code”；
- “能围绕任意视频做通用深度推理”；
- “多视频/长视频/电影理解已经验证”；
- “装一个场景包就能进入新行业”；
- “真实网球、多视频副本或 fixture 已证明通用准确率”。

### 最重要的一条建议

**不要先继续加能力，先让系统能够正确停止、正确引用、正确复用、正确承认自己错。**

如果只能做一个工程动作：把“多执行器 + 多计划 + 多账本”收成一个可恢复的 InvestigationSession。  
如果只能做一个管理动作：立即建立独立 GT 和简单基线，把所有后续评审从“功能是否增加”改为“真实任务是否更正确”。

---

## 11. 审计边界

- 本文没有重新运行真实模型网关、浏览器或长视频，不提出新的准确率数字。
- 两个本地纯函数探针只用于验证代码语义：① 12 帧 zoom 可使 101 秒区间全部进入 inspected 且 negative_ready=true；② 两个 open 子目标存在时 `_should_stop` 仍返回 true。它们不是视频效果测试。
- 既有真实运行结果均按原 validation 的时间与素材口径引用；旧诊断没有原样套用到当前代码。
- 本报告评估的是“通用视频深度推理目标”，不是对平台安全、交通专用管线、电影 BUILD 等单项资产的全盘否定。
