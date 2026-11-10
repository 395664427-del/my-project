# 从「一次分析」到「持续共同观看」：Agentic Video Understanding 交互模型

**日期**：2026-11-09 · **状态**：交互模型与接口契约设计，**本轮不产出原型**
**触发**：用户「我们是 Agentic video understanding，跟人一样看视频，可以有一个人一样的控制台……有在线 RTSP、离线上传持续作答、CLI + WebSocket 按需调度……很多视频到底怎么交互」
**核查口径**：`specs/017-live-video-runtime/*`、`src/panoptes/cli.py`、`platform/app.py` / `agent_api.py` / `events.py`、`agent/run_events.py`、`retrieval/*`、`evidence/memory.py`、`agent/investigation.py`、`specs/016/*`、`web/app/views/duty.js`（三路只读调研）

---

## 结论先行

1. 系统的主体不是「一次分析的结果页」，而是一个**持续存在的观看会话（Watch Session）**：一个画面、一条时间轴、一个坐在旁边的 Agent、**人和 Agent 共享同一个注意力指针**。人看得到画面，Agent 也"看得到"，两者的注意力互相可见、可互相拉动。
2. 在线 RTSP / 离线上传 / CLI+WS **不是三套产品**，是同一个 Watch Session 的三种**时间语义与生命周期**。差异只集中在三件事：时间能不能倒着走、结果什么时候到、此刻有没有人在看。
3. 「很多视频」不是列表管理问题，是**作用域（scope）问题**：用户必须随时看得见、说得清「我现在在看哪几路、我在问哪几路」；Agent 的注意力可以跨路，但结论**不跨路做身份认定**。
4. 你问的「深度推理慢一点出来」，仓库里已有精确设计：017 的**三段执行模型**——首警 ≤5s 不含 VLM，语义复核/深推理走 ≤60s 异步队列，绝不阻塞首警。但**017 后端代码一行未写**。
5. ⚠️ **一处与你要求冲突，需要你定**：你要求 WebSocket，但 `specs/017-live-video-runtime/research.md:120-129`（R9）明确写了「SSE 足够，且更易穿透代理」，并把它列为不采用 WebSocket 的理由；`src/` 全仓也确实**没有任何 `@app.websocket`**。见 §8 待拍板第 2 项。

> 我前几轮做错的本质：把「一次推理结果」当成界面主体，所以在线流、持续作答、程序化调度、多视频全都无处安放。

---

## 1. 核心抽象：Watch Session（一个观看席位）

```
WatchSession {
  session_id,  mode: live | offline | headless,
  scope:  { source_ids[], primary_source_id, time_base: wall|file|caller, alignment },
  focus:  { source_id, t, by: human|agent, reason, since },     ← 人/Agent 共享
  ledger: [ { anchor_id, source_id, t_video, t_wall?, kind, state, payload, provenance } ],
  agent:  { observing[], pending_verifications[], memory_ref, budget, autonomy },
  subscribers: [ web, cli, ws ]                                  ← 同一会话多个观察者
}
```

三个不可省的设计点：

| 设计点 | 为什么 | 缺了会怎样 |
|:--|:--|:--|
| **`focus` 是共享的** | 人 seek 到 00:12.4 → `by=human`，Agent 立刻知道你在看哪；Agent 找到证据 → `by=agent` 带 `reason` 把播放头拉过去，人可一键回退 | 人和 Agent 各看各的，无法「像人一样一起看」 |
| **所有产物挂时间锚点 `(source_id, t)`** | 观察、证据、结论、负证据、覆盖声明都落在 ledger 的时间轴上，不随页面切换或提问轮次丢失 | 「持续分析、持续作答」没有底座，每轮重新来过 |
| **一个会话可被多个客户端订阅** | Web 控制台、CLI、WS 程序看到的是同一条 ledger；人离开后会话仍在，Agent 继续看，人回来接着看 | CLI/WS 变成另一套系统，而不是同一系统的无界面入口 |

**这正是「人一样的控制台」的技术含义**：不是把仪表盘做成人形，而是人和 Agent 处在同一个观看位置、看同一条时间轴。

---

## 2. 三种模式：时间语义决定一切

| 维度 | 在线 RTSP | 离线上传 | CLI / WS 按需 |
|:--|:--|:--|:--|
| 时间基准 | 墙钟（PTS→NTP），单调递增 | 文件内秒 `0..duration` | 调用方指定 `range` 或 `continuous` |
| 时间方向 | **不能倒着走**，只能回捞历史片段 | 任意 seek、反复回看 | 调用方决定 |
| 生命周期 | 进程级 7×24，**不能失败** | 一次预处理 + 无限次问答 | 短作业或长订阅 |
| 预处理 | 无（常驻流） | probe → 分段 → 关键帧 → 可选向量 → **「可提问」** | 复用已有索引 |
| 首结果 | 「疑似」≤5s（SLO-1） | 预处理完成即可提问 | 事件流即时 |
| 慢结果 | 复核/深推理 **≤60s 异步追加**（SLO-2） | 深度推理秒~分钟，带进度 | `pending → ready` 状态对 |
| 失败语义 | 降级、断网自治、`verification-failed`，不标「无异常」 | 证据不足 → 诚实降级 | 事件里带 `degraded` |
| 人能否 seek | 不能到未来，可回看已缓冲片段 | 完全自由 | 不适用 |
| 交付物 | 告警 + 处置记录 + 证据片段 | 结论 + 带帧引用 + 未看清单 + 证据包 | 事件流 + ledger |

### 2.1 在线：结果会「迟到」，界面必须为它留位置

017 已经把这件事写得很完整（**但 `tasks.md:39-40` 自述「后端与运行时一行未写」**）：

| 段 | 做什么 | 延迟 | 产物 |
|:--|:--|:--|:--|
| ① 感知 | 检测/跟踪，5fps 采样 | ≤1.2s | 候选（不是结论） |
| ② 测量 | 间隙/停留/速度/面积 | ≤1.5s | 数值与几何有效性 |
| → 首警 | 落库 + 推送「疑似」 | **p95 ≤5s（SLO-1，不含 VLM）** | `live_candidates` → `live_alerts` |
| ③ 语义复核 / 深推理 | VLM 裁决、模型原话 | **p95 ≤60s（SLO-2，异步）** | `suspected → confirmed / refuted / verification-failed` |

- 背压策略是「**降级 + 排队**」：复核帧数 `8→4→2 → 跳过并标 verification-failed(queue_overflow)`，**绝不阻塞告警、绝不丢候选**（FR-061 / FR-064 / FR-067）。
- 界面必须遵守 `017/contracts/ui.md:76`：**模型未复核时显示「未复核」，不得显示为「无异常」**。

**人看到**：N 路画面墙 + 告警队列；每张告警卡的状态从「疑似 · 复核中（预计 ≤60s）」→「已确认 / 已驳回 / 未复核」。人可以先处置「疑似」，深推理结论到了**追加或纠正**，两版都保留、不静默覆盖。
**AI 做**：1Hz 结构化观测、触发候选、回捞触发前 10–30s 证据片段（包级 30–120s 环形缓冲）、异步复核、跨路关联提示、断网自治补传。

> 现状（诚实）：`web/app/views/duty.js` 是 6 路本地 mp4 循环 + 硬编码告警，页头自述「`/api/live/*` 尚未实现（017 后端未动），不连真实摄像头」；`src/` 全目录对 `rtsp / websocket / ringbuf / /api/live` **零命中**。所以这条模式目前只有规格和演示页。

### 2.2 离线：预处理完成后，才进入「持续作答」

链路：`POST /api/videos`（单文件上传）→ ffprobe 实测元数据 → 004 帧图像向量索引 + 012 `free_segment_v1` 时间分段索引 → **状态变为「可提问」** → 之后对这个视频无限次提问，复用 ledger 不重扫全片。

**人看到**：主画面占主要面积；时间轴上有三类锚点（已细看 / 有结论 / 未查看）；侧栏只有三块——Agent 此刻在看哪、刚发现什么（1–3 条）、输入框。追问时播放头不乱跳，只补看新增区间。
**AI 做**：按问题选窗口（不重扫）、自主决定回看几遍、记实体/负证据、纠错时保留旧 Claim 版本、显式声明未看区间。

> 现状（诚实）：索引里**没有 caption / subtitle / entity / OCR / ASR**——帧记录 `title_zh/title_en` 仍是视频文件名、`text_norm` 为空（`retrieval/indexer.py:580-584`）；语义记忆是「每次运行一条 `kind=semantic`、覆盖 `0..duration` 整片的答案字符串」+ 词重叠召回（`controller.py:1076-1089`、`evidence/memory.py:349-377`），且 `make_record` 强制单 `video_id`。012 验收 `validation.md:62` 把 SC-011「追问成本 ≤首轮 50%」记为**部分（成本未实测）**。所以「持续作答」的骨架有，记忆质量不够。

### 2.3 CLI + WS：不是另一套产品，是无界面订阅者

**现状（诚实）**：
- 服务端**唯一**流式端点是 `GET /api/agent/runs/{id}/events` 的 SSE（`agent_api.py:1143`）；全仓无 `@app.websocket`、无 `new WebSocket(...)`；其余进度走 2s 轮询（`analysis.js:1082`）。`web/showcase/player.html:383` 里的「WebSocket」只是展示文案。
- **三套事件契约不一致**：① DB `agent_run_events`（`created_at`/`round_index`/白名单 payload）；② 进程内 `RunEventBus`（`ts` float、`step.planned` 等 legacy 类型、自述跨副本不保证）；③ 032 `progress-event.schema.json`（只有 schema，**无推送端点**）。
- CLI 能直接驱动深推理（`agent ask --deep` / `agent plan|confirm` / `investigate` / `superpod run` / `eval deep`），但**不经过 HTTP**：进程内直调，用 `bootstrap_admin` 直连 DB，不走 JWT/API Key/限流/审计，也不产生 `app.state` 事件。真实方向是「REST 受理 → worker 子进程拉 CLI → CLI 写 JSONL → REST 轮询读」。
- 没有 `watch` / `mission` / `dispatch` 一类的按需调度 HTTP 抽象；`capability_id` 只作为记录字段，不作为调度入参。

**正确形态**：CLI 和 WS 订阅的是**同一个 WatchSession**。人不在场时会话继续存在、Agent 继续观察、ledger 继续写；人回来（或另一个程序接上）从 `last_seq` 续看。控制面用 REST，数据面用一条双向流，CLI 只是控制面+数据面的命令行客户端。

---

## 3. 人能看到什么 / AI 能做什么

| 人（观看者） | AI（同席分析员） |
|:--|:--|
| 主画面；seek / 逐帧 / 倍速 / 快进快退 / 回放窗口 | `sample_frames` / `seek` / `step_frame` / `crop_roi` / `compare_frames` |
| 框选一处放大、抠图、看 bbox/SAM（**按需出现**，不是常驻面板） | `detect` / `sam_segment` / `track` / `ocr` / `asr` / `measure` |
| 时间轴：已细看 / 未查看 / 有结论 / 待复核 锚点 | 往 ledger 写 `observation` / `evidence` / `claim(v1,v2)` / `negative_finding` / `coverage` |
| Agent 侧栏一句话：「我在看 00:12.4 白车右后角，因为间距收敛」 | 决定**看哪里、看几遍、何时收工**（agentic 判据） |
| 源选择器：哪几路在看台、哪一路是主画面、本次提问的 scope | **反向操作界面**：把 `focus` 拉到证据处、把某路举起来、打开标注层（UI as Tool） |
| 状态词：疑似 / 待复核 / 未复核 / 证据不足 | 不足时降级、自我纠正并保留旧版本 |
| 随时打断、纠正、指哪问哪 | 不做跨视频身份确认、不做责任认定、不把计划显示成执行 |

**共享的只有两个东西**：`focus`（现在一起看哪）和 `ledger`（到目前为止共同记下了什么）。界面首屏就该只围绕这两样组织，其余都是按需展开的第二层。

---

## 4. 很多视频：作用域与统一时间轴

### 三层组织

| 层 | 内容 | 现状 |
|:--|:--|:--|
| **Source 源** | 相机/文件，带 `camera_id / site_id / capture_time / timezone` | 列已有但默认空（`migrations.py:960-966`），**无 cameras/sites 主数据表** |
| **Watch Set 看台** | 运行时对象：用户此刻「摆上看台」的若干路 + 主画面 | **完全没有**，需要新建（建议运行时会话对象，不必是资产表） |
| **Unified Timeline 统一时间轴** | 在线=墙钟；离线=`capture_time + t`；无拍摄时间则并列、标 `unknown` | `agent/timeline.py:24,50` 已守「不伪造墙钟」纪律，但只在多视频调查里用 |

### 交互模型

1. 人把若干路**拖进看台**（不是「打开某个视频页」），选一路为主画面，其余是缩略；顶部明确显示当前对齐方式（exact / unknown）。
2. **提问作用域必须显式且可见**：`scope = primary | watch_set | selected[a,b] | all_library`。这是多视频最容易做错的地方——用户问「有没有可疑的人」时，必须知道系统听了哪几路。
3. Agent 注意力**跨路**：主画面之外仍在留意其它路；发现关联时把那一路「举起来」（提示 + 请求切主画面，不擅自切）。
4. 结论**不跨路做身份认定**：只给「外观相似候选（需人工复核）」+ 覆盖缺口（`agent/investigation.py:3`、`dossier.js` 已是这个口径）。
5. 结果按 `(source_id, t)` 挂到统一 ledger，可按路筛选、可跳回任意时刻。

> 现状缺口（诚实）：`videos` 是扁平列表；`tasks.video_id` 单值外键；Superpod 一次 run 只绑一个 `media_id`（`app.py:1468-1474`），**不是多视频组织方式**；深推理 `core.py:1139` 只取 `video_ids[0]`，而契约 `012/contracts/reasoning-api.md:26` 要求 `video_ids ≥2`；记忆表与 `recall()` 都强制单 `video_id`，**不存在跨视频记忆**；`baseline.md:15-16` 记「多视频调查黄金路径 0」。现有跨视频能力只有 `POST /api/agent/investigate` + `dossier.html`（≥2 视频统一时间线）。

---

## 5. 接口契约

### 5.1 统一事件 envelope（三种模式共用，先收口三套旧契约）

```json
{
  "session_id": "ws_01J...",
  "seq": 1842,
  "source_id": "cam03",
  "t_video": 12.40,
  "t_wall": "2026-11-09T20:31:07.420+08:00",
  "kind": "claim.confirmed",
  "state": "confirmed",
  "anchor_id": "anc_...",
  "payload": { "text": "...", "evidence_ids": ["EV-01","EV-02"], "confidence": 0.61 },
  "provenance": { "source": "P4|L1|agent", "observed": true, "version": 2, "supersedes": "claim_v1" },
  "verification": { "status": "ready", "slo": "SLO-2", "elapsed_ms": 18400 }
}
```
字段纪律：`state` 是单一事实源（前端不得自拼状态词，017 `data-model.md:219-250` 已有 24 格 `display_state` 矩阵）；`provenance.observed` 区分事实/推断；`verification` 表达「慢结果」。

### 5.2 在线的「慢结果」事件对（对应你说的深推理慢一点）

```
alert.suspected        ← ≤5s，state=suspected，verification.status=pending
verification.pending   ← 明确「复核中，预计 ≤60s」，界面留占位
verification.ready     ← ≤60s，state=confirmed|refuted，带模型原话
   或 verification.failed ← 超时/下线/队列溢出，state=verification_failed，进人工队列
```
人可以先对 `suspected` 处置；`ready` 到达时**追加或纠正**，旧版本保留在 ledger。绝不把 `pending` 渲染成「无异常」。

### 5.3 离线持续作答（REST 控制面 + WS/SSE 数据面）

```
POST /api/watch/sessions        { mode:"offline", source_ids:[...], scope:"watch_set" }
GET  /api/watch/sessions/{id}    → session + focus + ledger(last_seq)
WS   /api/watch/{id}/stream?after_seq=...
```
上行：`set_scope` / `seek` / `ask` / `correct` / `interrupt` / `ack` / `subscribe`
下行：`focus.changed` / `observation.created` / `claim.draft` / `claim.confirmed` / `coverage.updated` / `run.degraded` / `source.status`

```json
// 上行
{ "op":"ask", "text":"不是那辆白车，是后面那辆", "scope":"selected",
  "sources":["v_a","v_b"], "focus":{"source_id":"v_a","t":12.4} }
// 下行
{ "kind":"focus.changed", "by":"agent", "source_id":"v_a", "t":12.40,
  "reason":"EV-02 需要复核右后角", "revertable":true }
```

### 5.4 CLI 形态（对照现有命令）

现有可复用：`agent ask --deep`、`agent plan|confirm`、`investigate --video --question`、`superpod run`、`index segments`、`eval deep`、`serve --host --port`。**缺的是「常驻会话」这一层**：

```
panoptes watch create --mode live   --rtsp rtsp://... --name 北门      # 或 --mode offline --video-id ...
panoptes watch add-source <sid> --video-id v_b
panoptes watch scope      <sid> --sources cam01,cam03 --primary cam01
panoptes watch ls
panoptes ask    <sid> "这两路里有没有同一辆车" --scope watch_set --wait
panoptes seek   <sid> --source cam01 --t 12.4
panoptes correct <sid> "不是白车，是后面那辆"
panoptes follow <sid> --events --after-seq 1842       # 无界面订阅同一条 ledger
```
需要同时解决：CLI 与 HTTP **鉴权不同源**（CLI 直连 DB + `bootstrap_admin`，无 JWT/审计/限流），以及 CLI 不产生事件、断点续跑缺失（`/api/investigations` 明写 `resumable:false`）。

### 5.5 必须收口的一点

把 ① `agent_run_events` ② `RunEventBus` ③ 032 `progress-event.schema.json` 三套事件合并为 §5.1 的单一 envelope；否则无论加 WS 还是 SSE，不同客户端看到的「同一个会话」会不一致。

---

## 6. 观看席位的信息层级（一句话，不画原型）

**首屏只有**：源选择器（哪几路在看台）+ 主画面 + 时间轴（已看/未看/锚点/待复核）+ Agent 侧栏（此刻看哪 / 刚发现什么 / 输入框）。一屏一个主行动。
**按需展开的第二层**：六图层标注、bbox/SAM/抠图/放大镜、完整证据链、实体档案、8 步轨迹、组件库、场景矩阵、报告。
**永远常驻但不抢戏**：`scope` 指示、状态词（疑似/待复核/证据不足）、成本、诚实降级声明。

> 组件库/图层注册表/场景矩阵属于**配置域**，不在观看席位首屏。

---

## 7. 现状差距与落地顺序（诚实）

| 优先 | 事项 | 依据 |
|:--|:--|:--|
| **P0** | 定义 `WatchSession` + 统一事件 envelope，收口三套事件契约 | §5.5；这是三种模式能共存的前提 |
| **P1** | 离线「预处理完可反复问」：补 caption/subtitle/entity 索引、把整片字符串记忆改成锚点台账、实测 SC-011 | `indexer.py:580-584`、`controller.py:1076-1089`、`validation.md:62` |
| **P2** | 在线 017 落地：先接 1 路 RTSP + 环形缓冲 + 三段 + 异步复核占位 UI | `017/tasks.md:39-40` 代码未动；`src/` 零命中 |
| **P3** | 多视频作用域 + 真双向 WS + CLI `watch`；补跨视频记忆与 `video_ids≥2` 执行 | `core.py:1139` 只取第一个；无 `cameras` 主数据；无 WS |

---

## 8. 待你拍板（确认前我不画原型、不改界面文件）

1. **先落哪条模式**？我建议**离线**：索引/会话/追问已半套，最快能做出「上传一次、持续作答」的完整体验；在线 017 需要从零写运行时，周期长。
2. **WebSocket 是否必须真双向**？017 `research.md:120-129` 已拍板「SSE 足够、更易穿透代理」，现状也只有 SSE。若你确定要 WS，需要修订 017 的 R9 决策并补 `@app.websocket`；若 `SSE 下行 + REST 上行` 够用，则不改决策。
3. **「看台」是运行时概念，还是要做成可保存的「案件/卷宗」对象**？前者轻、后者能让多路视频与时间对齐长期复用（也对应现有 `dossier.html`）。

---

## 附：关键事实索引

| 结论 | 位置 |
|:--|:--|
| 首屏即对话、其余按需调出，不是并列菜单 | `specs/005-command-center/design/ia-map.md:4` |
| 在线三段 / SLO-1 ≤5s / SLO-2 ≤60s / 异步复核 | `017/spec.md:78-79,315-331`、`017/revisions/2026-11-09-...md:72`、`017/plan.md:28-31` |
| 017 后端一行未写 | `017/tasks.md:39-40`、`AGENTS.md:171` |
| 值班台是 6 路演示 mp4、无 `/api/live/*` | `web/app/views/duty.js:69-70,160-203,213-219` |
| 唯一 SSE 端点 / 无 WebSocket | `platform/agent_api.py:1143-1200`；`src/` 零命中 |
| 三套事件契约 | `agent/run_events.py`、`platform/events.py`、`032/contracts/progress-event.schema.json` |
| CLI 不走 HTTP 鉴权、方向是 worker 拉 CLI | `cli.py:1035-1051`、`platform/tasks.py:190,372` |
| 帧索引无 caption、记忆是整片字符串+词重叠 | `retrieval/indexer.py:580-584`、`controller.py:1076-1089`、`evidence/memory.py:349-377` |
| Superpod 单 media_id / 深推理只取第一个视频 | `app.py:1468-1474`、`core.py:1139` |
| 跨视频只有统一时间线+外观相似候选，不做身份确认 | `agent/investigation.py:3`、`web/app/views/dossier.js` |
