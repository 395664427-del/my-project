# Agentic Video Understanding 系统诊断与目标架构报告

> 日期：2026-11-10  
> 诊断快照：2026-11-10 12:30（UTC+8）  
> 代码基线：HEAD `e4209da46a113cc03bd93fda5c6e00dc25e5ea44` + 当前工作树  
> 目标：把项目建设成「视频层面的 Claude Code」——围绕任务目标，自主决定看哪里、怎么看、看几遍、调用什么工具、何时停止，并以可核对的证据、记忆、覆盖和成本完成作答。

---

## 0. 结论先行

### 0.1 一句话诊断

**当前不是「整个项目跑不起来」，而是「基础平台能跑、若干真实能力能跑，但多套执行架构没有收敛，目标 Agent 链路在契约、工具接线、覆盖语义、成本、作业生命周期和验收上均未闭环」。**

因此，继续在现有系统上增加 planner、场景包、页面或规格，不会自动得到视频版 Claude Code；反而会增加并行真相和隐性回退。正确方向是：

> **保留已有视频处理、检索、播放器、证据和报告资产；以新 `agent/loop` 为唯一 Investigation Kernel 的候选底座，先修真实性和可恢复性，再逐步收编旧 pipeline、reasoning、harness、superpod 与 A4，而不是再写第六套系统。**

### 0.2 本次实测得到的关键事实

| 检查          | 实测结果                                                                         | 正确解释                        |
| ----------- | ---------------------------------------------------------------------------- | --------------------------- |
| 基础运行环境      | Python 3.13.9；FastAPI、OpenCV 可`导入`；ffmpeg/ffprobe 可用                         | 不是基础 Python 或媒体依赖整体缺失       |
| 隔离应用启动      | `/api/health/live=200`，`/api/health/ready=200`；DB、LocalStorage、内嵌 worker 均正常 | 平台骨架可以启动                    |
| 新 loop 定向测试 | 70 项通过                                                                       | 仅证明已测机制，不证明真实视频语义正确或动态规划有效  |
| 源码语法        | `python -m compileall -q src/panoptes` 通过                                    | 新模块不是整体语法损坏                 |
| 合法 ROI 精看   | schema 接受 `[x,y,w,h]`，执行后返回 `focus 执行失败：AttributeError`                      | 真实契约—执行断点，现有测试未覆盖           |
| 仅目录覆盖       | 60 秒全部只有 `indexed`，`is_full=True`，`inspected=0`                              | 当前覆盖停止条件会把「只有索引」误判为「全片已覆盖」  |
| 默认路由        | 隔离配置中 `investigation_enabled=True`，但 `investigation_default_mode=False`      | 新内核存在，但不默认接管主聊天             |
| 电影/并行开关     | 隔离配置中 `film_enabled=False`、`superpod_enabled=False`                          | 相关能力默认不开放，不能因代码存在就认定产品已上线   |
| 静态检查工具      | 当前 `.venv` 未安装 `ruff`                                                        | 开发依赖不完整；不是核心业务失败，但应补齐 CI 环境 |

### 0.3 最重要的产品判断

「支持任何视频」应拆成两个不同承诺：

1. **输入通用性**：任何可解码、可授权访问的视频或流，都能进入统一的 Source / WatchSession / BUILD / QUERY 体系。
2. **问题可答性**：系统只能根据当前可用工具、素材质量、目标判据和实际证据作答；不具备能力时必须说「不能判断」，不能把通用架构宣传成通用准确率。

「完全模拟人看片」也不应理解为宣称等同人类智能，而应落成可观察、可验收的行为：

- 会先建立目录和整体印象；
- 会围绕假设选择候选窗口；
- 会粗看、精看、逐帧、回放、放大、裁切、抠图、测量；
- 后续动作依赖此前观察；
- 定位错了会回粗、换窗口、换目标或换工具；
- 记得看过什么、没看什么、哪些结论被改判；
- 证据足够才停止，证据不足会降级而不是硬答。

---

## 1. 诊断范围、证据边界与快照风险

### 1.1 本次做了什么

- 核对后端固定 pipeline、旧 reasoning、openjiuwen harness、superpod、新 `agent/loop` 的真实调用关系。
- 核对上传、任务、A3 确认、异步 deep、SSE、播放器、电影、调查、在线规格的 implementation boundary。
- 在隔离临时目录创建应用并执行健康检查，不触碰现有业务数据库。
- 运行 70 项新 loop 定向测试、源码编译检查。
- 用临时合成视频复现合法 ROI 的执行失败。
- 用覆盖对象直接复现 `indexed-only → is_full=True`。
- 读取已有真实模型运行报告、90 秒真实管线失败样本和最新电影结构自检。

### 1.2 本次没有做什么

- 没有重新消耗真实模型 token 跑全量影片或 21 题调查集。
- 没有把 fixture、契约测试、AI 自检或关键词命中当成准确率。
- 没有验证 RTSP 在线、WebSocket、多副本事件分发或 24/72 小时稳定性，因为对应生产运行时尚未实现。
- 没有修改现有业务实现；本报告只新增诊断文档。

### 1.3 快照风险

诊断时工作树有 **104 个 git porcelain 条目**，大量 loop、film、032/033/040/042 规格与测试尚未提交；审查期间电影实现和自检产物仍有更新。故本报告结论绑定上述工作树快照，**不能表述为某个已发布版本的结论**。继续开发前必须先整理并固定可归因基线。

---

## 2. 目标与现状能力矩阵

| 能力域        | 当前真实状态                                                     | 距目标的核心差距                                    | 判定            |
| ---------- | ---------------------------------------------------------- | ------------------------------------------- | ------------- |
| 离线上传与任务    | 上传、ffprobe、对象存储、worker、CLI 子进程、产物、报告链完整                    | 主要是固定任务，不等于持续观看会话                           | 已有可复用底座       |
| 目标驱动动态规划   | 新 loop 有 `make_plan/next_action/revise/synthesis` 和真实模型客户端 | 非默认、失败静默回退、轨迹来源与成本不全、无合格行为验收                | 原型级，不可生产验收    |
| 粗看/精看      | `scan/focus` 可真实解码；旧路径另有 ROI 精看                            | 合法 ROI 契约实测失败；采样覆盖语义错误                      | 部分可用          |
| 快进/回放/逐帧   | Web 播放器已有 seek、倍速、stepFrames、filmstrip、时间轴                 | Agent 没有完整等价工具原语，UI as Tool 未统一             | 人有、Agent 未长齐  |
| 放大/裁切/抠图   | ROI 像素能力存在局部实现                                             | 新 loop ROI bug；无生产 SAM/SAM2 接入；空间覆盖未独立记账    | 缺失/断链         |
| 小模型与 CV    | 检测、跟踪、几何、感知引擎在 pipeline/superpod 中存在                       | `track/measure` 未接新内核；多实现口径未收敛              | 有资产，未统一调用     |
| OCR/ASR    | 有局部视觉读字或规格；无统一音频管线                                         | `read_text/search_speech` 在新 loop 为 missing | 关键缺口          |
| 检索         | 分段、词法/向量/RRF 等已有实现                                         | 新服务固定 `index=None`，`skim` 实际不可用             | 一行级接线暴露出架构未收口 |
| 记忆         | run 内状态、`memory_summaries`、`negative_findings` 已存在         | 追问不能可靠继承时间线/实例/覆盖；跨会话和失效传播不足                | 半成品           |
| 证据与覆盖      | 证据指针、覆盖账本、降级意识是现有强项                                        | 四分区过粗，indexed/scan 可虚高；失败历史被覆盖合并擦除          | 方向对，语义需重做     |
| 独立复核       | 旧深推理有部分充分性/答案门机制                                           | 新 loop `review` missing，无独立上下文 Verifier     | 未闭环           |
| 多视频        | 旧 A4 可汇总已有任务事件并生成 dossier                                  | 不为每路运行同一内核；无独立子账本、冲突三态、父取消传播                | 演示/汇总，不是联合深析  |
| 电影结构       | 两片已有真实镜头、场景、角色簇、出场采样、关系边与幕级结构产物                            | ASR 缺失；统一 BUILD/QUERY 未完成；连续人物时间线缺失；无独立 GT  | 有实质进展，未达剧情理解  |
| 在线 RTSP    | 有详细 017 规格和演示值班页                                           | 生产 ingest、ring、live API、背压、在线复核未实现          | 仅规格           |
| CLI/SSE/WS | CLI 多命令、Agent run SSE 已存在                                  | 无统一 WatchSession 客户端；无 WS；三套事件契约未收口         | 部分实现          |
| 运行作业       | 普通任务有 worker/lease；deep 有异步执行与恢复                           | 新 `/api/investigations` 同步、结束才落库、运行中无法真取消   | 新内核不具备生产作业语义  |
| 验收         | 大量单测/契约/fixture，存在真实模型调用产物                                 | 缺独立 GT、观察—动作因果实验、外部锚点和可复现配置绑定               | 无法证明目标效果      |

---

## 3. 根因诊断：不是单点 bug，而是七个结构性问题

### 3.1 根因一：五套执行架构并存，没有唯一决策权与唯一账本

当前至少存在：

1. `panoptes analyze` / 平台 analyze → 固定 P0–P6；
2. 主聊天 deep → 旧 `ReasoningController`；
3. 主聊天 ReAct → openjiuwen harness；
4. superpod → 静态 DAG + 并行 worker；
5. `/api/investigations` → 新 `agent/loop.service.run_once()`；
6. 另有旧 A4 investigation 与 film 旁路。

关键证据：

- 固定管线：`src/panoptes/pipeline/orchestrator.py:82-489`。
- 主聊天编排：`src/panoptes/platform/agent_api.py:292-395,641-702`。
- 新 loop：`src/panoptes/agent/loop/service.py:141-224,245-311`。
- superpod 静态计划：`src/panoptes/agent/superpod/plan.py:148-260`。
- 旧 A4：`src/panoptes/agent/investigation.py:66-132`。

**后果**：同一问题在不同入口会得到不同工具集、覆盖、成本、证据和停止语义；测试其中一套，不能证明另一套；新 loop 出错还会被旧路径接住，用户看不出真实失败。

### 3.2 根因二：有「循环外形」，但工具链和动作契约没有端到端一致性

新 loop 的真实模型规划已经存在，不是 stub：

- `make_plan`：`agent/loop/planner.py:199-215`；
- `revise`：`:217-233`；
- `next_action`：`:235-256`；
- 真实网关 POST：`llm/client.py:158-195`。

但合法动作无法可靠执行：

- schema 的 `focus.roi` 是四元素数组：`agent/loop/schemas/action.schema.json:150-166`；
- `_pixels.py:30-39` 却调用 `roi.get(...)`；
- 本次实测因此产生 `AttributeError`，被转成普通 `unavailable`。
- `focus.question` 是对象，`execute.py:92-96` 直接 `str(...)`；
- `read_text.frames` schema 是整数数组，`execute.py:103-105` 却 `int(...)`；
- `search_speech.query`、`revisit.note` 同样是对象被字符串化；
- planner 示例 `ascend.reason_code=no_new_evidence` 不在 schema 枚举中，示例 `track.entity_id=e1` 也不符合 `^ent_...`。

**后果**：模型即使按提示输出合法动作，也会被自己的契约或适配器拒绝；随后启发式/旧路径回退，把实现 bug 隐藏成「能力不可用」。

### 3.3 根因三：「看过、检索过、测量过、测量有效」被混成一种覆盖

当前覆盖只有 `inspected/indexed/unknown/failed`：`agent/loop/coverage.py:1-14`。

- `is_full()` 只检查 unknown/failed 为空：`coverage.py:224-226`；本次实测 indexed-only 也返回 True。
- `scan/focus` 把整个 span 写成 inspected：`_pixels.py:77-81,97-101`，即使实际只抽少量帧。
- `_should_stop()` 可在「全片覆盖 + 一次 fine + 有判读」时停止：`service.py:369-387`。
- `ascend` 只回粗，却把 parent span 标成 indexed：`adapters.py:106-120`。
- 成功重试后 failed 被相减删除：`coverage.py:160-180`；当前资格可恢复，但失败历史不应消失。

**后果**：系统可以从「有目录/有抽样」跳成「全片无异常」，也可以在测量无效时产出与证据相反的否定结论。

### 3.4 根因四：已有 CV/检索能力没有进入同一个观察—决策闭环

- 新服务构造 `RealPorts(..., index=None, ...)`：`service.py:191-194`；即使数据库有 ready 索引，`skim` 仍不可用。
- `track/measure/read_text/search_speech/review` 在注册表中均为 missing：`agent/tools/registry.py:15-38`。
- 真实检测、跟踪、测量主要存在于旧 pipeline/superpod，而不是新内核工具。
- 长视频需要建档时，当前直接改写成 direct：`service.py:174-181`，并未先 BUILD。

**后果**：Agent 看不到已有专业工具，只能反复用 VLM 看少量帧；所谓「通用 Agent」退化为更贵的窗口描述器。

### 3.5 根因五：成本、决策来源和失败原因没有统一入账

- `make_plan/next_action/revise/synthesis` 的模型调用没有进入统一观察成本：`planner.py:199-256`、`service.py:403-416`。
- 像素工具显式写 `wall_ms=0/cpu_s=0`：`_pixels.py:75-76,96`；执行层 `setdefault` 不会纠正已有零值：`execute.py:194-201`。
- 执行前预算检查没有完整覆盖 wall：`transitions.py:133-151`。
- planner 异常统一返回空值：`planner.py:208-256`，服务随即启发式回退：`service.py:269-277`。
- `_revise()` 使用全局最后一条 interpreted，而不是本次动作观察：`service.py:321-330`。
- 最终答案固定写「脚本策略 + 真实取样」：`service.py:497-498`，即使实际用了模型 planner，也无法区分来源。

**后果**：无法回答「谁决定看这帧、依据哪条观察、模型是否失败、这次到底花了多少」；也无法证明 agentic 收益或做成本 SLO。

### 3.6 根因六：新调查不是生产作业，取消/恢复/持久化语义不成立

- API 自己声明同步且不可恢复：`platform/investigations_api.py:11-12,160-163`。
- 请求在线程池内直接执行到结束：`:122-129`。
- 状态只在执行结束后保存：`service.py:205-223`，保存异常还会被吞掉。
- cancel 只能加载已存状态做迁移：`investigations_api.py:225-244`，不能中断正在运行的 planner/工具。
- 现有取消测试只覆盖同步完成后的 409，不是运行中取消：`tests/integration/test_investigations_api.py:148-159`。

**后果**：分钟级长任务断线即失控；无法安全恢复、审计、多视频并行，也无法承载 7×24 在线复核。

### 3.7 根因七：测试和报告能变绿，但没有证明目标行为与结论正确

#### 真实失败样本：90 秒管线

已有真实运行中：

- 46 窗初筛、7 个候选、5 个疑似事件；
- 5 个 ROI 裁决全部 `measurement_invalid`；
- 总耗时 295 秒，60 次模型调用，140,498 输入 token；
- 最后仍 `exit_code=0`，5 起全部进正文。

证据：`film_xcw_stdout.log:17-48`。

报告同时出现互相矛盾的内容：

- 摘要写「未接触（5 起）」：`runs/film_xcw_90s/.../report.md:30-45`；
- 时间线写「测量无效」：`:62-68`；
- 单事件明确写「无法判定是否接触，这不是未接触/无事故」：`:93-105`；
- 随后写「不进入正文」，但它已经在正文：`:148-155`。

这是**会直接改变结论语义的生产阻断缺陷**，不是文案小问题。

#### 调查 21 题

`eval/investigation/report-with-model.md:1-61` 记录 17 PASS、4 NOT_FOUND，但正题 expectation 是素材假设，不是人工 GT；评分主要是词面命中与证据字段自洽。已有结果还存在「回答明确未看到，却因命中关键词被判 PASS」的例子。因此不能写成 81% 准确率。

#### 电影自检

最新 `specs/040-film-narrative-index/eval-2026-11-10.md` 已有实质结构结果：

- 《小城之春》229 镜头、177 场景、7 角色簇、28 条关系边；
- 另一部 2:36:58 影片 648 镜头、483 场景、19 角色簇、125 条关系边；
- 两片关系边均有可落地证据；
- 20 个《小城之春》样本为 AI 单人弱判据自检，19 yes、1 unknown。

该文件明确：这不是准确率/召回率；无独立场景边界 GT、角色纯度、关系精度或动作完整率。结合 040 spec/tasks 与当前实现可进一步确认：ASR、连续人物泳道和统一 BUILD/QUERY 仍未完成。

---

## 4. 直接阻断清单与修改优先级

### P0：先修真实性与可执行性，否则不能扩大流量

| 编号   | 问题                                 | 必须怎么改                                                                                               | 验收                                                           |
| ---- | ---------------------------------- | --------------------------------------------------------------------------------------------------- | ------------------------------------------------------------ |
| P0-1 | ROI 与多个 action 参数契约不一致             | 用 typed command 统一 schema→normalize→port；修 ROI、question、frames、query、note、reason_code、entity_id 全矩阵 | 每个 op 的合法参数穿过真实适配器；内部 bug 标 `internal_error`，不伪装 unavailable |
| P0-2 | `index=None` 导致 skim 永远不可用         | 注入既有 SegmentIndexAdapter；按当前素材生成 runtime capability snapshot                                        | ready 索引可被 skim 实际命中；无索引明确 blocked                           |
| P0-3 | indexed/scan 被当作全片已看               | 稀疏 scan 记 sampled；ascend 不新增证据覆盖；废弃全局 `is_full` 作为答案充分条件                                            | indexed-only、12 帧 scan、ROI focus、invalid measure 均不得支撑全片否定   |
| P0-4 | measurement_invalid 被写成未接触且 exit 0 | 在结构化 verdict、claim gate、report gate、CLI 出口统一有效性门禁                                                   | 90 秒样本中 5 个 invalid 不得写成未接触/无事故；必需 invalid 未解决时非零退出          |
| P0-5 | 新 loop 失败被静默回退旧路径                  | 显式 `legacy/shadow/investigation_only`；CI/canary 禁 fallback；记录 requested/actual/reason               | 契约错误、AttributeError、不变量失败必须可见；能力缺失只能显式 degraded              |
| P0-6 | planner/revise/synthesis/失败调用成本漏记  | 在模型网关外建立统一 invocation wrapper，所有角色和失败/迟到调用写 CostEntry                                               | `run.used = Σ CostEntry`；provider 有用量时逐笔一致；未知不能写 0           |
| P0-7 | 同步不可恢复调查                           | 受理即持久化 queued run，202 返回；worker lease；每步事务；取消请求与生效分离                                                | decide/tool/merge/verify/answer 各阶段 kill/cancel 后可恢复且不重复记账   |
| P0-8 | revise 使用陈旧观察，收尾来源失真               | revise 必须绑定刚执行动作的 observation_id；无有效观察时传空/失败状态，不得借用旧视觉观察；收尾文案使用真实 planner/fallback 来源               | 注入「旧观察 A + 本次非视觉/失败动作」时不得拿 A 修订当前目标；轨迹与答案的来源一致               |

### P1：形成真正的视频 Agent，而不是会规划的窗口描述器

| 编号   | 问题                              | 改造方向                                                                                  |
| ---- | ------------------------------- | ------------------------------------------------------------------------------------- |
| P1-1 | track/measure/OCR/ASR/review 未接 | 复用唯一 perception/measurement owner；接 OCR/ASR；Verifier 独立上下文；新工具只注册，不改内核分支              |
| P1-2 | 无目标模板、实体时间线、实例台账                | 建 TargetTemplate、Tracklet、EntityTimeline、EventInstance、Holding/Transfer；计数从台账查询而非模型口述 |
| P1-3 | 多轮追问重新勘查                        | WatchSession 应用 MemoryDelta；新 run 继承 memory snapshot，只补目标所需缺口                         |
| P1-4 | 多视频只是旧产物汇总                      | parent/children run；独立子覆盖和预算；merge 输出 agree/conflict/insufficient；父取消传播               |
| P1-5 | 人与 Agent 不共享操作面                 | 统一 WatchSession focus + ledger + event envelope；播放器 seek/ROI/图层/回放成为同一动作的可视投影         |
| P1-6 | 电影 BUILD 与 QUERY 分裂             | 将 film 现有镜头/场景/角色实现收编为幂等 BUILD stages；补 ASR、连续出场、按目标 ready_for；QUERY 走同一内核            |


### P2：最后落在线与规模化

- 单路 RTSP ingest + GOP 对齐 ring + 证据 pin；
- 确定性候选与共享测量，首警 p95 ≤5 秒；
- 语义复核作为同一 InvestigationRun，p95 ≤60 秒；
- 背压、迟到结果、断网恢复、多副本事件；
- 4 路实测后再扩 8 路；
- CLI/WS/SSE 只做同一 WatchSession 的客户端，不另建调度器。

---

## 5. 目标方案架构

### 5.1 总体形状

```mermaid
flowchart TB
    subgraph Clients[统一客户端]
        WEB[Web 控制台]
        CLI[CLI]
        API[REST / SSE / WS 客户端]
    end

    subgraph Interaction[持续交互与控制面]
        WA[Watch API]
        WS[WatchSession<br/>scope + focus + subscriptions]
        EV[Unified Event Log<br/>session_seq / run_seq]
        WA --> WS --> EV
    end

    subgraph Build[离线 BUILD / 在线滚动目录]
        BP[Idempotent Build Stages]
        CAT[CatalogSnapshot<br/>shots / scenes / OCR / ASR / tracks / entities]
        BP --> CAT
    end

    subgraph Kernel[唯一 Investigation Kernel]
        RC[Run Coordinator<br/>lease / cancel / resume / parent-child]
        PP[Policy + Planner<br/>propose next action]
        GATE[Gates + Goal-aware Stop]
        TG[Tool Gateway<br/>typed invocation envelope]
        VER[Independent Verifier]
        RC --> PP --> GATE --> TG
        TG --> PP
        PP --> VER
    end

    subgraph Tools[共享工具实现]
        PIX[scan / focus / frame / revisit / zoom / crop]
        CV[detect / segment / track / measure]
        SM[OCR / ASR / quality / action small models]
        RET[catalog / skim / timeline / graph query]
        OLD[P0-P6 / superpod worker adapters]
        TG --> PIX
        TG --> CV
        TG --> SM
        TG --> RET
        TG --> OLD
    end

    subgraph Truth[唯一持久化事实]
        SNAP[Run snapshots + observations]
        COV[Coverage assertions]
        COST[Invocation cost ledger]
        MEM[Session memory projection]
    end

    subgraph Live[在线三段]
        IN[RTSP ingest + packet ring]
        CAND[1 Perception candidate]
        MEA[2 Shared measurement + first alert]
        VQ[3 Bounded verification queue]
        IN --> CAND --> MEA --> VQ
    end

    Clients --> WA
    WA --> RC
    CAT --> RET
    RC --> SNAP
    TG --> COV
    TG --> COST
    SNAP --> MEM --> PP
    EV --> Clients
    VQ --> RC
    MEA --> EV
    IN -.rolling segments.-> BP
```

### 5.2 唯一内核，不等于唯一进程或唯一模型

唯一内核只拥有：

```text
Goal / Hypothesis
  → propose Action
  → policy gates
  → execute through Tool Gateway
  → normalize Observation / Failure / Cost
  → update Evidence, Coverage, Timeline, Goals
  → check goal-aware stop criteria
  → independent Verify
  → Answer or Partial Answer
```

现有组件的目标位置：

| 现有组件           | 保留什么                    | 收回什么权力                                 |
| -------------- | ----------------------- | -------------------------------------- |
| 新 `agent/loop` | 状态、转移、契约、覆盖与快照的候选底座     | 不再静默回退；不再同步执行                          |
| 固定 P0–P6       | 检测、测量、证据渲染、报告等实现        | 不再自己决定何时运行、独立作答、独立记覆盖                  |
| 旧 reasoning    | locate、观察、链接、记忆等适配器     | ReasoningController 不再作为第二套 Agent loop |
| openjiuwen     | 可作为 Planner 实现          | 不持有独立 run、成本、轨迹和答案生命周期                 |
| superpod       | 并行 worker、缓存、局部调度       | 不再持有独立 DAG/结论/成本真相；结果回统一内核             |
| 旧 A4           | dossier 展示与已有事件读取       | 不再是多视频联合分析执行体                          |
| film           | 镜头、场景、角色、共现等真实 BUILD 资产 | 不再以全局 ready 掩盖未完成 stage                |

**关键原则**：新增能力只能增加工具、策略参数或知识，不得增加 `core.handle_turn` 或 planner 中的问题类型分支。

### 5.3 WatchSession 与 InvestigationRun 的关系

二者是一对多，不可互相替代：

- **WatchSession**：持续存在的观看席位。管理 sources、scope、主画面、时间基准、共享 focus、订阅者、事件序号、活跃 run 和记忆快照。
- **InvestigationRun**：一次有明确目标、预算、证据和终态的执行。管理目标树、假设、动作、观察、成本、覆盖、Verifier 和答案版本。

生命周期必须区分：

1. 崩溃/断线恢复：恢复同一个 `run_id`，从最后一致快照继续。
2. 用户新追问：创建新 `run_id`，通过 `successor_of + memory_snapshot_id` 继承；不得把 answered 旧 run 改回 running。
3. 改判：新增 Claim 版本并 `supersedes`，不覆盖旧事实。

### 5.4 离线 BUILD 与 QUERY

#### BUILD：确定性、幂等、按阶段恢复

```text
probe/timebase
→ shots/segments/keyframes
→ embeddings
→ detection/tracklets
→ OCR/ASR（可用时）
→ entity clusters / appearances / co-occurrence
→ scene cards / narrative summaries
→ catalog quality report
```

每个 stage 的幂等键：

```text
(content_hash, stage_name, stage_version, params_hash, upstream_artifact_hash)
```

BUILD 不是 Agent loop，不要求模型逐动作规划。它是可复用的素材目录。

#### QUERY：目标驱动的 InvestigationRun

- 只读指定 `catalog_version` 中真正 ready 的能力；
- 缺必要 stage 时返回「需要补建什么」，或经确认触发补充 BUILD；
- 不得把 `build_index_first` 静默改成 direct；
- 每轮追问复用目录、时间线、实例台账和负证据；
- `ready_for(goal)` 取代全局 `status=ready`。

### 5.5 在线三段

1. **候选感知**：RTSP 解码、采样、检测、跟踪、运动门控，产出 Candidate，不产出事故结论。
2. **共享测量与首警**：调用与离线相同的 measurement owner，输出数值与 validity；`suspected + verification=pending`，p95 ≤5 秒，无 VLM。
3. **异步 InvestigationRun**：候选与回捞片段进入同一内核，使用 focus/revisit/measure/Verifier；结果追加为确认、驳回或未复核版本，p95 ≤60 秒。

在线主时钟不可倒退，但可在保留缓冲中创建回看分支，主时钟继续。被复核引用的证据片段必须 pin，不能因 ring 淘汰而无法复核。背压 `8→4→2→verification-failed(queue_overflow)`，绝不把队列溢出写成无异常。

### 5.6 多视频父子 Run

```text
ParentRun(question, scope, total budget)
├── ChildRun(source A, independent ledger)
├── ChildRun(source B, independent ledger)
├── ChildRun(source C, independent ledger)
└── merge_investigations
    ├── agree
    ├── conflict
    └── insufficient_evidence
```

约束：

- 每个 child 使用同一内核，独立预算、覆盖和 Verifier；
- parent 成本 = 所有 child + parent planning + merge + parent Verifier；
- child 失败必须进入父覆盖，不能被其它 child 成功抵消；
- 冲突不取多数票、不平均；
- 跨视频只输出外观相似候选，不做未经规则允许的身份确认；
- parent cancel 传播到全部 children；恢复时不重跑已完成 child。

---

## 6. 核心数据契约

### 6.1 Goal：停止条件来自任务，不来自全片涂色

```json
{
  "goal_id": "goal_...",
  "question": "是否发生接触？",
  "claim_type": "existential | exhaustive_count | duration | narrative",
  "required_evidence": [
    {"modality": "visual", "scope": "candidates", "min_fps": 2},
    {"modality": "measurement", "metric": "gap", "required_validity": "valid"}
  ],
  "completeness": "candidate_only | full_scope",
  "status": "open | satisfied | falsified | blocked"
}
```

「有没有」与「一共几次」不能共享同一停止规则；「第 42 分钟谁在场」通常不需要全片视觉覆盖。

### 6.2 ActionProposal：每次决策必须绑定依据

```json
{
  "action_id": "act_...",
  "goal_id": "goal_...",
  "op": "focus",
  "args": {},
  "based_on_observation_ids": ["obs_..."],
  "basis_refs": [
    {"kind": "goal | catalog | memory | human_focus", "id": "..."}
  ],
  "state_hash_before": "sha256:...",
  "expect": {
    "supports_hypothesis_ids": ["hyp_..."],
    "falsifies_hypothesis_ids": ["hyp_..."],
    "information_gain": "接触瞬间是否可见"
  },
  "estimated_cost": {},
  "planner": {
    "kind": "model | heuristic | human",
    "model": "...",
    "prompt_version": "...",
    "fallback_reason": null
  }
}
```

这解决「漂亮 trace 实际来自固定脚本」的问题。首次 catalog/scan 可以没有历史观察，此时 `based_on_observation_ids=[]`，并通过 `basis_refs` 显式引用用户目标、目录、记忆或人工 focus；不得为满足契约伪造观察引用。

### 6.3 ToolResult：执行状态与证据有效性正交

```json
{
  "invocation_id": "call_...",
  "action_id": "act_...",
  "status": "ok | empty | invalid | unavailable | timeout | cancelled | internal_error",
  "observations": [],
  "validity": {
    "status": "valid | invalid | unknown | not_applicable",
    "reason_code": "...",
    "quality": {}
  },
  "coverage_assertions": [],
  "cost_entry_ids": ["cost_..."],
  "provenance": {
    "implementation": "measure.gap_scan",
    "implementation_version": "...",
    "input_artifact_refs": [],
    "provider_request_id": "...",
    "error_type": null
  }
}
```

必须区分：

- `status=empty`：工具执行成功，但未发现候选；
- `unavailable`：当前没有能力；
- `internal_error`：实现 bug；
- `validity=invalid`：执行了，但结果不能支撑结论；
- `measurement_invalid`：不能转译为「未接触」。

### 6.4 EvidencePointer：所有结论可回到相应模态的原始证据

必须包含：`evidence_id / observation_id / source_id / content_hash / timebase_version / span / modality / artifact_ref / producer_invocation_id`；视觉证据另含 `frame_refs / roi`，语音证据另含音频片段或词/句级时间引用。处理后的放大、增强或抠图必须同时保留原图引用与处理参数。

### 6.5 CoverageAssertion：按目标、模态、空间与判据记覆盖

```json
{
  "source_id": "src_a",
  "goal_id": "goal_...",
  "modality": "visual | measurement | ocr | speech | index",
  "evidence_grade": "indexed | sampled | dense | measured | invalid",
  "span": {"t_start": 0, "t_end": 90},
  "spatial_scope": "full_frame | roi",
  "roi": null,
  "sample": {"count": 12, "actual_fps": 0.133, "timestamps_ref": "..."},
  "criteria_version": "...",
  "tool_version": "...",
  "catalog_version": "...",
  "supersedes": null
}
```

覆盖断言应 append-only；当前 eligibility 由投影派生。有效重试可以恢复作答资格，但不得删除失败历史。

### 6.6 CostEntry：所有模型与工具调用统一入账

字段至少包括：`run_id / parent_run_id / step_seq / invocation_id / role / status / provider / provider_request_id / model / prompt_version / input_tokens / output_tokens / cached_tokens / image_count / wall_ms / cpu_s / amount`。

`role` 覆盖：`make_plan / next_action / revise / vision / verifier / synthesis / merge / tool`。取消后迟到响应标 `late_after_cancel`，仍计成本，但不得再改已取消 run 的证据状态。

### 6.7 状态正交

```text
run.execution_status = queued | running | cancelling | succeeded | failed | cancelled
run.outcome          = null | complete | partial | degraded
claim.status         = suspected | unreviewed | confirmed
verification.verdict = supported | unsupported | undecidable
```

`degraded` 是结果质量，不是 worker 生命周期；`cancel_requested` 也不等于已经停止。

---

## 7. 目标驱动的完整观看循环

### 7.1 循环步骤

1. **目标归一**：把问题编译成 Goal、Hypothesis、交付物、所需证据、范围与预算，而不是选择固定管线。
2. **读目录与记忆**：catalog/skim/已有时间线/负证据先行，只产生 indexed 或候选，不产生「已看」。
3. **粗看定位**：scan、小模型、变化点与质量信号建立场景印象；记录真实帧数、fps、时间戳和空间范围。
4. **精看候选**：focus 提高时间密度，围绕明确假设提问，要求具体帧证据。
5. **空间细看**：zoom/crop/ROI/SAM/图像增强；ROI 证据只覆盖对应空间区域。
6. **专业补证**：track/measure/OCR/ASR/姿态/动作/质量模型按目标调用；测量无效时修轨迹、换目标对、放大或换窗口。
7. **合并与反思**：用本次 observation 更新目标、假设、覆盖、时间线和实例台账，再决定下一动作。
8. **回看与回粗**：冲突时 revisit；持续无收益或定位错误时 ascend/replan；不得在同一 ROI 反复问同一模型。
9. **独立 Verifier**：只输入 Claim、必要证据、判据和 validity，不输入主 Agent 的推理链。
10. **合成与版本化**：数字来自实例台账；每个断言有证据；否定措辞匹配覆盖；改判保留旧版。

### 7.2 停止条件

| 条件                             | 行为                                   |
| ------------------------------ | ------------------------------------ |
| 必需 Goal 的证据要求均满足，正文 Claim 复核通过 | 正常完成                                 |
| 纯存在性问题已获得充分正证据，且用户未要求完备清单      | 可提前完成，但只声明已证明范围                      |
| 否定、全片计数、完整时间线                  | 必须满足相应范围和模态覆盖；indexed-only 永远不能停止    |
| 连续两步无新增有效信息                    | 先 ascend/replan，不直接当作没有              |
| 没有正信息增益动作、能力缺失或测量失效            | partial/degraded，列出 blocked goal 与缺口 |
| Verifier 两次打回                  | Claim 保持 suspected/unreviewed，不进确认正文 |
| 达到预算、步数或 deadline              | 明确停止原因，保留部分答案与已发生成本                  |
| 用户取消                           | 不再启动新副作用；保存一致快照；迟到调用只记成本             |
| Planner 连续非法输出或内部异常            | 显式失败/降级，禁止静默回退冒充 agentic 成功          |

### 7.3 工具设计原则

每个工具必须自描述：

- 输入/输出 schema；
- 当前实现与运行时可用性；
- 成本模型与超时；
- 产生何种 observation/evidence；
- 能写何种 coverage assertion；
- 能支撑的最高 claim 等级；
- 取消、重试与幂等语义；
- 失败与有效性原因码。

工具数量不是架构目标；稳定、可组合、可审计才是目标。`frame_at` 与 `compare_frames` 应成为一等能力，因为它们分别对应代码 Agent 的精确 Read 与 Diff。

---

## 8. 记忆、实体与跨时推理

### 8.1 四层记忆

| 层               | 内容                                | 复用条件                               |
| --------------- | --------------------------------- | ---------------------------------- |
| Catalog         | 镜头、场景、ASR/OCR、tracklet、角色簇、共现、嵌入  | content/timebase/stage/params 指纹匹配 |
| L1 Run          | 动作、观察、Claim、覆盖、成本、Verifier、快照     | 同 run 恢复与回放                        |
| L2 WatchSession | 实体时间线、实例台账、Claim 版本、负证据、待回看项、覆盖投影 | 同 session、同素材与判据指纹                 |
| L3 Library      | 跨会话事件、参照基线、外观相似候选、人审知识            | 租户隔离、出处、适用范围、审批状态                  |


L2 是 Run 提交的 MemoryDelta 的幂等物化投影，不是第二套可独立修改的真相。

### 8.2 记忆单位必须是时间线与台账，不是整片摘要

- 「谁拿走包」：目标模板 → 候选 → 轨迹 → 持有/交接事件 → 多假设证据。
- 「等了多久」：进入/离开与可见/推断边界 → 至少/至多时长。
- 「抽了几次/摔倒几次」：EventInstance 清单、合并/拆分留痕、判定方法与未看声明。
- 「第 3 次」：稳定 instance id + ordinal map，而不是重新让模型数一遍。
- 电影人物：匿名角色簇、连续 visibility/tracklet、对白/场景/共现；不得把共现直接写成亲属、敌对或恋人。

### 8.3 失效传播

内容、timebase、工具、判据、prompt 或索引版本变化时，应按对象失效，不是整库全删或全部盲信。重建索引必须保存稳定实体 ID、`merged_from/split_reason`、来源 artifact 版本和 ordinal map，避免旧回答中的「这个角色/第 3 次」悄悄指向新对象。

### 8.4 跨视频参照与学习闭环

这两类能力都应是既有工具组合，不是新增问题分支：

- **参照式差异提示**：检索同机位/同场景参照 → 校验时间、视角、密度等基线口径 → measure 当前与基线差异 → focus 细看差异窗口。基线不足或口径不一致时只能输出「无法建立可比基线」；统计偏离只能先写成「差异提示」，不能直接写成「异常/违规」。
- **学习闭环**：负记忆、冲突样本、判据建议分别进入可审计队列；未经人审不得改变生产判据。生效条目必须带版本、适用范围、审批人和回滚指针，可一键停用并回到出厂判据。模型反复看同一段不等于学习；只有被验证的记忆复用、冲突样本回流和判据版本迭代才可能产生跨 run 改进。

---

## 9. 从现状到目标的迁移路线

### M0：固定基线，停止在 104 项改动上继续叠加不可归因变更

- 按 loop / film / specs / unrelated 分组整理工作树；保留其他会话改动，不做整仓重置。
- 固定代码、视频内容 hash、模型、prompt、工具与预算配置。
- 把本报告 P0 缺陷先变成红灯回归，再修实现。
- 暂停新增同主题规格；以 033 为内核目标、017 为在线、040 为电影、042 为外部评测锚点，消除重叠口径。

### M1：完成 P0 真实性修复

顺序固定：

1. action/port 类型矩阵；
2. 90 秒 invalid 与报告/退出门禁；
3. 覆盖反例；
4. 真实索引接线与 runtime capability；
5. 禁止隐性 fallback；
6. 全调用成本与 planner 来源留痕；
7. revise 绑定本次观察，无新有效观察时不得借用旧视觉内容。

此阶段**不打开** `investigation_default_mode`。

### M2：把 InvestigationRun 改为可恢复作业

- `POST /api/investigations` 事务写 queued run + 初始快照，返回 202 + run_id；
- worker lease 领取；
- 每步将 observation、coverage、cost、snapshot、outbox event 同事务提交；
- 本地工具支持取消；远端迟到响应不得改变已取消状态；
- 按 `run_id + action_id + attempt` 幂等恢复。

先复用现有数据库和 worker，不需要为这一步引入 Kafka。

### M3：用 strangler 方式收口唯一内核

1. `/api/investigations` 作为规范 API；`/api/agent/chat` 保留兼容形状，内部创建 InvestigationRun。
2. 旧 reasoning 先拆为端口；P0–P6 包成可分解、成本可见的复合工具。
3. superpod 只作为并行工具实现；openjiuwen 只作为可选 Planner。
4. 旧 A4 迁移为 parent/children + merge；dossier 仅作视图。
5. 对同一批真实查询做 shadow 比较，但 shadow 不得充当用户请求失败后的隐藏回退。
6. P0、持久化、离线真实 GT 全过后才逐步打开默认路由；最后删除旧业务语义，而不是永久维护五套开关。

### M4：统一 BUILD/QUERY，收编电影现有资产

- 复用 film 的 probe、镜头、场景、角色和共现实现；
- 每 stage 独立幂等、恢复、成本和质量报告；
- 补 ASR/OCR、连续人物 visibility/tracklet；
- 卡片、幕、组装按 stage 标状态，不再全局 ready；
- QUERY 使用同一内核，围绕目标决定补看与补建。

### M5：WatchSession、L2 记忆、多视频和 UI as Tool

- 统一事件 envelope 与 `session_seq`；
- WatchSession 接管 scope/focus/subscription；
- 每次 ask 创建新 run 并继承 memory snapshot；
- 多视频 parent/children 与三态 merge；
- L3 参照基线采用「检索→口径校验→measure→focus」组合；负记忆/冲突样本/判据建议经人审、版本化和可停用回滚后才生效；
- Agent 的 seek、focus、ROI、图层、回放、导出均通过同一动作协议，并在 Web 播放器产生可见副作用；
- AVW 原型继续标 DEMO FIXTURE，只有接入真实事件与 ledger 后才转为生产页面。

### M6：最后实现在线运行时

单路 RTSP → ring + 证据 pin → 首警 → 同一内核复核 → 背压/恢复 → 4 路实测 → 扩路。CLI/SSE/WS 只复用同一 WatchSession 与事件契约。

---

## 10. 可证伪验收门

以下是**建议发布门**，不是当前成绩。

| 验收项            | 实验                                                                 | 通过条件                                                                          |
| -------------- | ------------------------------------------------------------------ | ----------------------------------------------------------------------------- |
| 契约完整性          | 每个 op 的合法/非法参数穿过 schema、normalize、真实端口                             | 合法 ROI/question/frames/query 无类型异常；非法输入执行前拒绝；internal_error 不伪装 unavailable   |
| 90 秒无效测量回归     | 重放已有真实样本                                                           | 5 个 invalid 全保留；出现未接触/无事故即失败；必需 invalid 未解决时非零                                |
| 覆盖反例           | 全片仅 catalog；40 分钟 scan 12 帧；ROI focus；invalid measure              | 均不得支撑全片否定；分别显示 indexed/sampled/ROI/invalid                                    |
| 观察改变下一动作       | 同一 state 快照分别注入「42 秒有接触候选」与「无候选」                                   | 下一动作分别指向 42 秒精看/测量与回粗/其它候选；完全相同且无理由则失败                                        |
| 观察真实进入 Planner | 检查每次 next_action 输入                                                | state hash、最新 observation ids 与内容 hash 一致；不是只更新 UI                            |
| 错误定位恢复         | 20 个首选窗口错误/目标对错误/测量冲突用例                                            | 至少 18 个在两次额外动作内 revisit/ascend/换目标并恢复到正确 GT 窗口；其余必须 degraded                  |
| Verifier 独立性   | 注入证据与主张不符的 Claim                                                   | 100% 不进入 confirmed；打回理由、版本和改判链完整                                              |
| 取消与恢复          | 在 decide/tool/merge/verify/answer 各阶段 cancel 和 kill worker         | 受理即 202；本地工具及时停止；恢复后观察、成本、事件无重复，已提交增量不丢失                                      |
| 迟到副作用          | 模型在 cancel 后返回                                                     | 不改 Claim/coverage；成本标 late_after_cancel；不在终态后追加新证据事件                          |
| 成本对账           | 注入 planner/vision/verifier/synthesis/失败/迟到调用                       | 100% 有 CostEntry；provider 有用量时汇总一致；parent=children+merge+verifier             |
| 多视频            | 一路命中、一路有效否定、一路损坏                                                   | 父结果不得写全部没有；保留逐路引用、失败源和覆盖；冲突不多数票                                               |
| 多轮记忆           | 同视频连续三轮，第三轮问第 3 次                                                  | 实例 id/序号稳定；重复取证调用占比 ≤20%；指纹变化按失效表重看                                           |
| 真实 GT          | 独立人工标注，非平台或同类模型自产                                                  | 输出 P/R、时间误差、计数 MAE、未支撑否定数；无 GT 只能称机制验证                                        |
| Agentic 收益     | 与固定窗口、无记忆、无 Verifier 做消融                                           | 不优于基线就不能宣称动态规划或记忆带来收益                                                         |
| 参照式差异          | 可比基线、口径不匹配、基线不足三组输入                                                | 可比时才输出差异及参照证据；口径不匹配/不足时明确无法比较；统计偏离不得直接写成异常                                    |
| 学习治理           | 未审批判据、审批后启用、停用回滚三次操作                                               | 未审批不生效；启用有版本/范围/审批人；停用后回到出厂判据且历史 Claim 不改写                                    |
| 042 外部锚点       | 按 `specs/042-eval-external-anchor/spec.md` 跑冲突视频对、单帧基线、选项洗牌，拒答计入分母 | 报告 `pair_acc / same_answer_rate / refusal_rate` 及单帧对照；未跑不得写成绩，外部选择题成绩不等于产品准确率 |
| 在线 SLO         | ≥200 候选；VLM 下线 10 分钟；2 倍负载                                         | 首警 p95 ≤5s；复核 p95 ≤60s；候选落库率 100%；溢出全部 verification-failed                    |
| 在线证据保留         | 触发后强制 worker 重启                                                    | 前 10 秒证据可播放；pin 不被 ring 提前淘汰；恢复后可复核                                           |

### 10.1 首批真实 GT 最小集合

1. 物体交接：至少 4 段 ≥60 秒真实授权视频，含静止、接触、持有、离开和遮挡，并有相似硬负例。
2. 重复事件：至少 4 段 ≥60 秒，每段 3 次，含遮挡和易混淆动作。
3. 持续时间：至少 4 段 3–5 分钟，人工标可见与推断边界。
4. 电影：至少两部，每部独立标 20 个场景、3 个角色出场区间，并抽标至少 100 个镜头边界；边界不得从索引导出。
5. 音频/文字：有对白与无对白、有字幕与无字幕对照，标句级时间区间。

可先用作机制发布门的示例阈值：未支撑身份/责任/全片否定为 0；重复事件计数 MAE ≤0.5；时长边界 MAE ≤3 秒；事件定位 recall@±2s ≥80%。这些只适用于所选 GT，不外推为全场景准确率。

---

## 11. 最容易被忽略、会导致二次失败的五个设计点

1. **把追问与恢复混成同一 run 状态反转**：会覆盖历史答案和成本。恢复同 run；追问新 run；改判新 Claim 版本。
2. **用全局 BUILD ready 或全局时间覆盖代替 ready_for(goal)**：场景 ready 不代表 ASR ready；全片有索引不代表当前目标有有效测量。
3. **只实现取消状态，不实现副作用幂等与证据保留**：取消后迟到写回、恢复重复计费、ring 淘汰证据、child 重跑都会破坏账本。
4. **索引重建后实体 ID 与历史记忆漂移**：必须有稳定 ID、merge/split 和 ordinal 留痕。
5. **只证明调用过工具，不证明观察影响决策，同时漏记非工具模型调用**：会把固定 P0–P6 变成更昂贵、更难审计的「看似 Agentic 固定脚本」。

---

## 12. 最终建议：到底要怎么改

### 应保留并复用

- 平台上传、存储、鉴权、任务 worker、CLI 子进程和健康检查；
- 真实模型网关与多模态配置；
- 现有检索、检测、跟踪、测量和感知产物；
- 旧 reasoning 的 locate/记忆等适配资产；
- superpod 的并行 worker 与缓存；
- Web 播放器、证据定位、报告与 SSE；
- film 已跑通的镜头、场景、角色与共现结构；
- 新 loop 的状态/契约/快照方向。

### 必须收回决策权或退出独立账本

- `core.handle_turn` 对问题类型的路径分发；
- 旧 ReasoningController 的独立主循环；
- openjiuwen 独立持有的 run/成本/答案生命周期；
- superpod 独立计划/结论/覆盖真相；
- 旧 A4 作为多视频执行体；
- 新 loop 的隐性 heuristic/legacy fallback。

### 现在最应该做的三件事

1. **先修 P0 真实性**：ROI/契约、索引接线、覆盖反例、invalid 报告门、fallback 可见、全成本入账。
2. **再把新调查改成异步可恢复作业**，并用观察反事实、错误定位恢复、取消恢复和 90 秒真实失败样本做发布门。
3. **然后才打开默认路由并扩电影、多视频和在线**，全程用 strangler 收编旧能力，不做第六套重写。

### 最终架构判据

> 不是「系统有没有 planner、有没有聊天框、有没有很多工具」，而是：**同一本持久化账上，每次后续观看都能引用此前观察；每个结论都能回到证据；每个否定都不超过实际覆盖；每次模型/工具调用都可归因；每个任务都能取消、恢复和复算。**

达到这五条，才是在向「视频版 Claude Code」靠近。

---

## 附录 A：关键代码与产物索引

| 主题                 | 位置                                                                               |
| ------------------ | -------------------------------------------------------------------------------- |
| 新 loop 生产服务        | `src/panoptes/agent/loop/service.py:141-224,245-311`                             |
| 新 loop 工具状态        | `src/panoptes/agent/tools/registry.py:15-38`                                     |
| 动作执行               | `src/panoptes/agent/loop/execute.py:78-130,188-219`                              |
| ROI 像素实现           | `src/panoptes/agent/tools/_pixels.py:20-101`                                     |
| 动作 schema          | `src/panoptes/agent/loop/schemas/action.schema.json:130-340`                     |
| 当前覆盖语义             | `src/panoptes/agent/loop/coverage.py:1-14,128-181,224-233`                       |
| 同步调查 API           | `src/panoptes/platform/investigations_api.py:1-13,88-164,225-244`                |
| 主聊天与回退             | `src/panoptes/platform/agent_api.py:220-255,292-781`                             |
| 固定 P0–P6           | `src/panoptes/pipeline/orchestrator.py:82-489`                                   |
| 旧多视频 A4            | `src/panoptes/agent/investigation.py:66-132`                                     |
| 在线未实现说明            | `specs/017-live-video-runtime/tasks.md:26-55`                                    |
| 90 秒真实失败运行         | `film_xcw_stdout.log:17-48`；`runs/film_xcw_90s/xichengzhihun_90s_2250/report.md` |
| 调查自报与口径            | `eval/investigation/report-with-model.md:1-61`                                   |
| 最新电影结构自检           | `specs/040-film-narrative-index/eval-2026-11-10.md`                              |
| 既有目标能力分析           | `docs/upgrade-v2/CLAUDE-CODE-FOR-VIDEO.md`                                       |
| 既有 WatchSession 设计 | `docs/upgrade-v2/AVW-INTERACTION-MODEL-2026-11-09.md`                            |
| 既有内核设计             | `specs/033-agent-capability-system/design.md`                                    |

## 附录 B：本报告的可复核命令

```bash
# 环境与导入
.venv/bin/python --version
.venv/bin/python -c "import panoptes, fastapi, cv2"
ffmpeg -version
ffprobe -version

# 定向机制测试（本次 70 项通过）
.venv/bin/python -m pytest \
  tests/unit/test_loop_adapters.py \
  tests/unit/test_loop_transitions.py \
  tests/unit/test_loop_invariants.py \
  tests/contract/test_loop_state_machine.py \
  tests/integration/test_investigations_api.py -q

# 语法检查
.venv/bin/python -m compileall -q src/panoptes
```

隔离启动检查使用临时 `PANOPTES_VAR_DIR` 和 FastAPI TestClient，未写入现有业务数据库。ROI 与覆盖反例均使用临时合成视频或内存对象，不消耗真实模型 token。
