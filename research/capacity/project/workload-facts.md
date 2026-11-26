# 仓库实测负载锚点（容量评估用）

> 审计对象：`/Users/jameswang/Desktop/AIVideoPlatform`（只读业务代码）
> 审计时间：2026-11-10 · 审计员：workload-auditor（task-2）
> 方法：只读 `var/tasks/**/run_log.json`、`llm_calls.jsonl`、`du/find`、只读 sqlite、`deploy/compose.yaml`、`src/panoptes/**`、`specs/**`。**未跑任何新分析**。
> 结论性质：**单机、单样本为主**；不是可复现评测基线，不能直接当 50 并发 SLA。

## 0. 口径、标注与测量环境

| 项 | 值 | 证据 | 类型 |
|---|---|---|---|
| 标注约定 | `[实测]`=本次审计直接读产物/源码/du；`[文档]`=仓库文档单次声明（多数本身也是实测，但本次未复核产物）；`[估算]`=由前两者做算术推导 | 本文全篇 | 约定 |
| 测量机 | macOS arm64，**14 CPU / 48 GB** | `specs/016-video-agent-superpod/validation.md:51` | [文档] |
| 推理设备 | `device=cpu`（感知/YOLOX），无 GPU 生产路径 | `var/tasks/task_57b0fc895175c783/jilin_tonghua_rear_end_1022/run_log.json:515` | [实测] |
| 视觉模型 | `deepseek-v4.1-flash`（真实网关，非 mock） | `var/tasks/task_57b0fc895175c783/jilin_tonghua_rear_end_1022/run_log.json:496-497`、`HANDOFF-2026-10-31.md:189` | [实测] |
| 载荷硬上限 | 单次调用 ≤45 帧、帧宽 640、JPEG q=72 | `src/panoptes/config.py:14-17` | [实测]（代码常量） |
| 预算断路器 | **40 次调用/分钟视频**、**40 万输入 token/分钟视频** | `src/panoptes/config.py:19-20` | [实测]（代码常量） |
| 短片额度下限 | 42.58s 片：调用额度 30 次、token 额度 600,000（显式校准，非公式推导） | `run_log.json:463,465,468-472`（`floor_note`） | [实测] |
| 缓存语义 | 同一 (prompt_version, model, gateway) 命中则真实调用为 0；`cached_windows` 计入 run_log | `docs/upgrade-v2/recon/04-pipeline-coupling.md:68-69`；`run_log.json:467` | [文档]+[实测] |

**最重要的口径警告**：`run_log.budget.calls` = `llm_calls.jsonl` 真实调用数 **+** `run_log.adjudication[]` 行数；`input_tokens/output_tokens` 同样是**两表之和**。已逐位复核（§2）。A3 对话 / 深推理 / ReAct 的调用**两张表都没有记录**，因此本文 token 是**下界**。

---

## 1. 端到端与分阶段时延（A）

### 1.1 P0–P6 主链（真实产物，可复核）

| # | 链路 / 视频 | 视频时长 | 端到端 | 阶段拆分（s） | 类型 | 证据 / 备注 |
|---|---|---|---|---|---|---|
| A1 | traffic 路口（官方口径，缓存 28 窗口） | 42.583s / 1022 帧 / 24fps / 1280×720 | **507.157s**（8m27s） | P0 **3.515**（e2e−total 推导）· P1 0.939 · P2 13.885 · **P3P4 436.551** · P5 43.991 · render 8.245 · P6 0.031 | [实测] | `run_log.json:486-495`；P0 在 `stage_durations_s` 里没有键，由 `507.157−503.642` 得 3.515；文档口径 3.5s 见 `HANDOFF-2026-10-31.md:191` |
| A2 | 同 A1，**缓存重跑**（8 次） | 42.58s | 20.4 / 218.6 / 220.0 / 220.8 / 228.2 / 260.6 / 281.7 / 530.0s | P3P4 0.66–237.7 | [文档] | `04-pipeline-coupling.md:408`；**同一视频 e2e 差 26 倍** |
| A3 | traffic 铁路片，**真冷跑**（仅 3 窗口命中缓存） | 19.29s | **180.305s** | P1 5.428 · P2 22.801 · **P3P4 141.553** · P5 6.613 · render 2.486 · P6 0.040 | [实测] | `var/tasks/task_d39599e52c2ce847/…/run_log.json:444-453` |
| A4 | 同 A3，**全缓存** | 19.29s | **180.540s** | P1 0.503 · P2 13.695 · **P3P4 154.506** · P5 7.298 · render 2.658 | [实测] | `var/tasks/task_35f5e22425fa6ff4/…/run_log.json`（同构字段）；**省 token 不省墙钟**——见 §2 结论 |
| A5 | traffic 长视频（468.42s，跑 1） | 468.417s / 11242 帧 | **1246.045s** | P1 176.918 · P2 38.494 · **P3P4 918.391** · P5 18.304 · render 72.682 · P6 0.085 | [实测] | `var/tasks/task_0773cc75c81fb2c8/jilin_loop_468s_11242/run_log.json:1651,1657` |
| A6 | traffic 长视频（同片，跑 2） | 468.417s | **878.817s** | P1 306.194 · P2 42.461 · **P3P4 445.531** · P5 17.078 · render 39.392 · P6 0.039 | [实测] | `var/tasks/task_3b814a5ead07eeb3/jilin_loop_468s_11242/run_log.json:3006,3012` |

> A1 的 P3P4 = 436.551 / 507.157 = **86.1% 墙钟且 0 token**（`run_log.json:489` + `04-pipeline-coupling.md:443-444`）。这是容量测算里最关键的形状：**墙钟买的是 CPU 本地测量，不是模型吞吐**。

### 1.2 台账/监测/统计链（非 P0–P6，勿与上行混算）

| # | 链路 / 视频 | 视频时长 | 端到端 | 证据 | 类型 | 备注 |
|---|---|---|---|---|---|---|
| A7 | 交通流统计 `stats` | 183.83s / 2880×1620@24 | **279.6 / 254.5 / 283.1s**（三次）；≈4.7min | `specs/013-vehicle-stop-statistics/baseline.md:13-18`；`AGENTS.md:125` | [文档] | 扫描 ≈200s + HUD ≈40s（`specs/013-…/plan.md:25`）；模型调用 **0** |
| A8 | 区域侵入 `zone --adjudicate`（铁路） | 19.29s（3 段） | **70.4 / 141.9 / 133.3s**（含 HUD） | `specs/014-zone-intrusion/validation.md:30` | [文档] | 每段 1 次列车裁决 |
| A9 | 铁路侵入平台任务（monitoring） | 19.3s | **80s 完成** | `AGENTS.md:229` | [文档] | 与 A8 不是同一链路，不可互证 |
| A10 | 短片段外推结论 | 15–22s | 4.6–7.4× 实时，固定成本 ≈60s（ffmpeg/编码/模型加载） | `specs/014-zone-intrusion/validation.md:34-36` | [文档] | 检测部分 3.2× 实时 |

### 1.3 对话 / 深推理 / 取证链（A2–A4，单样本演示记录）

| # | 链路 | 样本 | 时延 | 证据 | 类型 |
|---|---|---|---|---|---|
| A11 | 深推理 `mode=deep`（一轮取证） | 42.58s 路口 | **34.7s** | `AGENTS.md:273` | [文档] |
| A12 | 深推理（两轮取证） | 42.58s | **42.2s** | `AGENTS.md:277` | [文档] |
| A13 | 深推理（模型给工具计划） | 42.58s | **34.4s** | `AGENTS.md:284` | [文档] |
| A14 | 深推理（场景化计划） | 42.58s | **50.4s** | `AGENTS.md:349` | [文档] |
| A15 | ReAct 取证 3 次 | 42.58s | **22.3s** | `AGENTS.md:306` | [文档] |
| A16 | ReAct 取证 2 次 | 19.29s | **19.1s** | `AGENTS.md:308` | [文档] |
| A17 | 带已完成任务（事件+视觉） | 42.58s | **50s**（区间 50–75s） | `AGENTS.md`（025 段，`DEMO-RUNBOOK:266/277` 原引用） | [文档] |
| A18 | 三工具体（检测+测量+OCR） | 42.58s | **122s**（OCR 两次 30s 超时）→ 改直读 **25.6s** | `AGENTS.md:362-364` | [文档] |
| A19 | 23 例窗口 GT（8 段视频） | 单例 | **26.8–67.4s**，首轮 22/23 | `AGENTS.md:366` | [文档] |
| A20 | 开放探索「有没有事故？」 | 42.58s / 180s / 19.29s | **51.2s / 48.7s / 46.7s** | `AGENTS.md:378-382` | [文档] |

### 1.4 并行分析（superpod，图像路径，唯一有并发扫描曲线的样本）

| 线程/并发 | 320 tile 检测（112.9MP） | 16 tile 纯视觉找船（11.5MP） | 证据 | 类型 |
|---|---|---|---|---|
| 1 | **15.8s** | **39.0s**（首命中 5.6s） | `specs/016-video-agent-superpod/validation.md:69,81` | [文档] |
| 2 | **14.7s** | **17.3s**（首命中 3.6s） | 同上 `:70,82` | [文档] |
| 4 | **12.9s** | **8.6s**（首命中 2.2s） | 同上 `:71,83` | [文档] |
| 8 | **11.6s** | **5.2s**（首命中 2.2s） | 同上 `:72,84` | [文档] |
| 说明 | 1→8 线程仅 **1.36×**（推理端多核已饱和） | 1→8 并发 **7.5×**（I/O+服务端并发） | 同上 `:72` | [文档] |

> 结论性事实：**视频主链的瓶颈是本地 CPU 测量（P3P4），图像并行链的瓶颈是 tile 推理端饱和**。两者都不能用"加线程"线性外推。

---

## 2. 每次分析的模型调用次数与 token（B）

### 2.1 逐位复核（42.58s 官方跑）

| 组成 | 输入 | 输出 | 证据 |
|---|---|---|---|
| `llm_calls.jsonl` 真实调用 2 条 | 2,269 + 3,547 = **5,816** | 109 + 684 = **793** | `var/tasks/task_57b0fc895175c783/llm_calls.jsonl:26`（P2 `v-gap@1.1` 2,269/109，lat 1.797s）、`:27`（`P2_AGENT` 3,547/684，lat 5.76s） |
| `run_log.adjudication[]` 3 条（P5 ROI 裁决） | 1,333 + 1,292 + 1,317 = **3,942** | 137 + 138 + 178 = **453** | `run_log.json:563-600`（evt_001/002/003；lat 39.695 / 1.590 / 1.802s） |
| **合计** | **9,758** | **1,246** | `run_log.json:462-466`；与 `HANDOFF-2026-10-31.md:192` 逐位吻合 |
| 缓存 | 28 窗口 `cached=true`（30 条日志中） | — | `llm_calls.jsonl` 全表；`run_log.json:467` `cached_windows=28` |

**因此"5 次调用"= 2 条 llm_calls + 3 条 adjudication；其中 28 个窗口命中了同视频历史缓存**。它不是一次完全冷启动的单次分析成本。

### 2.2 冷跑 / 缓存对照（19.29s 同片同包，仓库里最干净的一对）

| 项 | 冷跑 `task_d39599e52c2ce847` | 全缓存 `task_35f5e22425fa6ff4` | 变化 |
|---|---|---|---|
| 真实调用（llm_calls） | **26**（P1 8 / P2 9 / P3 8 / P2_AGENT 1） | **1**（P2_AGENT） | −96% |
| 输入 / 输出 token（llm_calls） | **68,580 / 4,033** | **6,630 / 1,320** | 输入 −90%，输出 −67% |
| 含裁决合计（run_log.budget） | **29 次 / 72,544 / 4,482** | **4 次 / 10,594 / 1,758** | — |
| 端到端 | **180.305s** | **180.540s** | **≈0**（+0.2s） |

> 证据：冷跑 `var/tasks/task_d39599e52c2ce847/30feb4d2b3cb72080b8220b66cbaa2a6_926/run_log.json:420,422-423,444-453` + `llm_calls.jsonl` 逐行；缓存跑同构路径。
> **结论（对容量评估最重要）**：缓存把调用与 token 砍掉 90% 以上，**墙钟纹丝不动**——因为 78–86% 的时间花在零 token 的 P3P4 本地测量。容量规划按"最坏冷跑 token + 固定 CPU 墙钟"算，不能按缓存态算。

### 2.3 长视频（468.42s）

| 跑次 | 真实调用（llm_calls） | 输入/输出 token（llm_calls） | 含裁决合计（budget） | 证据 | 类型 |
|---|---|---|---|---|---|
| 跑 1 | **137**（cached 2/139） | **328,325 / 7,743** | 142 次 / 335,072 / 8,447 | `var/tasks/task_0773cc75c81fb2c8/llm_calls.jsonl` + `run_log.json:1624-1628` | [实测] |
| 跑 2 | **248**（cached 2/250） | **603,673 / 8,820** | 253 次 / 610,255 / 9,506 | `var/tasks/task_3b814a5ead07eeb3/llm_calls.jsonl` + `run_log.json:2957-2962` | [实测] |
| 预算上限 | — | — | calls_budget **312** / token_budget **3,122,778** | `run_log.json:2958,2960` | [实测] |

> 预算公式实测反推：`calls_budget = round(468.417/60×40) = 312`；`token_budget = 468.417/60×40×10,000 = 3,122,778`（与代码常量 40 次/分钟、40 万 token/分钟同源，后者为**每调用 1 万 token 的等效换算**）。跑 2 已触发 `preflight_P1` 预算降级（fps 10→6，`run_log.json:2963-2968`），证明长视频**已接近撞线**。

### 2.4 视觉 token 的单价锚点（文档公式，非逐次实测）

| 项 | 值 | 证据 | 类型 |
|---|---|---|---|
| 单 tile 视觉调用 | **≈550 input tokens**，单次 2.5–6.9s | `specs/016-video-agent-superpod/validation.md:86` | [文档] |
| 图像 token 公式 | `tokens = 85 + 170×tiles`，`tiles = ceil(W/512)×ceil(H/512)`（最短边缩到 768）→ 1280×720 = 6 tiles = **1,105 token/帧** | `docs/research/06-engineering-runtime.md:339-342` | [文档] |
| 50 帧 / 512px 单次 VLM 调用 | **3–5 万图像 token**、**35–90s**（大头是服务端 prefill） | `docs/视频异常事件分析Agent平台方案.md:426` | [文档] |
| 推论 | **减帧比提并发更有效**（图像 token 线性于帧数，且是服务端 prefill 成本） | 同上 | [文档] |

### 2.5 产物文本量

| 项 | 值 | 证据 | 类型 |
|---|---|---|---|
| 42.58s 双语报告 | **14,044 字符 × 2 份** | `HANDOFF-2026-10-31.md:194`；`wc -m report.zh.md`=14044（本次复核一致） | [实测] |
| 468s 报告 | 39,231 字符（zh） | `var/tasks/task_0773cc75c81fb2c8/…/report.zh.md`（本次 `wc -m`） | [实测] |
| 事件数 | 3（确认 2 / 疑似 1），其中 1 条标"测量无效" | `run_log.json` `quality_gates`：`confirmed 2 / measurement_invalid_events 1` | [实测] |

---

## 3. 真实产物体积（C）

### 3.1 单任务产物实测（du/find，2026-11-10）

| 产物 | 42.58s 任务 | 468s 任务 | 证据 |
|---|---|---|---|
| 任务目录总计 | **11,228 KB / 37 文件** | **78 MB / 66 文件** | `du -sk var/tasks/task_57b0fc895175c783`；`du -sh var/tasks/task_0773cc75c81fb2c8` |
| 标注视频 `video_annotated.mp4` | 6,288,364 B（6.0 MiB） | **64,708,837 B**（61.7 MiB） | `find … -exec ls -l` |
| `perception.json` | 1,912,463 B | 7,575,413 B | 同上 |
| `player_package.json` | 1,376,982 B | 5,239,881 B | 同上 |
| 关键帧 `frames/` | 9 文件 / 640 KB | 30 文件 / 2,080 KB | `du -sk` + `ls \| wc -l` |
| ROI 证据帧 `roi/` | 12 文件 / 712 KB | 20 文件 / 812 KB | 同上 |
| 报告（md+html ×2 语种） | 4 文件，30–39 KB/份 | 4 文件，~100 KB/份 | `ls -l` |
| contact sheet | 227,142 B | 293,263 B | `ls -l` |
| 原始视频（对象库） | **14,223,166 B**（13.56 MiB） | **156,464,298 B**（149 MiB） | `var/objects/videos/t_4595b265729b0b22/u_aea06b77ab58b4e2/v_e1e5e5eb40c13eca/jilin_tonghua_rear_end.mp4`；`v_5687bf334f43b731/jilin_loop_468s.mp4` |

**每分析分钟产物（估算，由上表算术）**：

| 口径 | 42.58s 片（0.710 min） | 468.4s 片（7.807 min） | 建议取值 |
|---|---|---|---|
| 不含源视频 | 11,228 KB / 0.710 = **15.8 MB/min** | 78 MB / 7.807 = **10.0 MB/min** | **10–16 MB/分析分钟** |
| 含源视频 | (11,228+14,223) / 0.710 = **35.8 MB/min** | (78+156) / 7.807 = **30.0 MB/min** | **30–36 MB/分析分钟** |

> 两条独立样本落在同一区间，可作为一阶锚点；**但全部是 720p/单机产物，未验证 1080p/4K 与长视频分段策略**。

### 3.2 模型权重与部署依赖

| 项 | 值 | 证据 | 类型 |
|---|---|---|---|
| `var/models` 合计 | **1.8 GB** | `du -sh var/models`（1.8G） | [实测] |
| ├ embeddinggemma-2（默认检索编码器，740M） | 1.4 GB | `du -sh var/models/*` | [实测] |
| ├ siglip2-base-patch16-224（legacy） | 393 MB | 同上 | [实测] |
| └ yolox_s.onnx（检测主用） | 34 MB | 同上 | [实测] |
| 基础镜像 | `python:3.12-slim` + `pip install ".[storage,agent,redis]"`；ONNX 需 `.[perception]`，检索 `.[retrieval]` | `deploy/Dockerfile:3,18,26`；`pyproject.toml:42,45` | [实测]（代码声明） |
| 镜像实际体积 | **未记录**（仓库内无 image size 采样） | — | 缺口 |
| 单机数据盘 | `var/objects` 3.2 GB、`var/uploads` 2.2 GB（历史累积，非单任务） | `du -sh` | [实测] |

### 3.3 数据库行数量级（只读 sqlite，`var/platform.db` 104 MB）

| 表 | 行数 | 说明 |
|---|---|---|
| `tasks` | **128** | 任务数（单机历史） |
| `agent_runs` | **122** | Agent 运行记录 |
| `videos` | **442** | 视频资产 |
| `llm_calls` | **1,791** | 模型调用明细（**A3/深推理不写此表 → 下界**） |
| `agent_steps` | **590** | ReAct/harness 步骤 |
| 库文件 | `var/platform.db` **104 MB** / 1.0M（panoptes.db） | `ls -lh` |

> 每任务平均 1,791/128 ≈ **14 条 llm_calls**（受缓存与短任务稀释，不宜直接外推）。

---

## 4. 并发与队列控制（D）

### 4.1 部署面（compose 默认值）

| 参数 | 默认 | 证据 | 含义 |
|---|---|---|---|
| `PANOPTES_WORKERS` | **2** | `deploy/compose.yaml:200` | **每个 worker 容器 2 个并发执行线程** |
| `PANOPTES_TENANT_CONCURRENCY` | **2** | `deploy/compose.yaml:32` | 单租户同时 running ≤2（可被 `tenants.max_running_tasks` 覆盖） |
| `PANOPTES_AGENT_CONCURRENCY` | **2** | `deploy/compose.yaml:42` | 对话/Agent 并发单独限 |
| `PANOPTES_AGENT_TIMEOUT_S` | **40** | `deploy/compose.yaml:41`；`src/panoptes/agent/harness/budget.py:31` | Agent 单轮预算 |
| `PANOPTES_AGENT_MAX_ITERATIONS` | **6** | `deploy/compose.yaml:40` | ReAct 迭代上限 |
| `PANOPTES_RATE_LIMIT_PER_MIN` / `BURST` | **60 / 10** | `deploy/compose.yaml:33-34` | 会话/API 限流 |
| `PANOPTES_LOGIN_RATE_PER_MIN` / `MAX_FAILURES` | 20 / 8 | `deploy/compose.yaml:52,54` | 登录限流 |
| `PANOPTES_MAX_UPLOAD_MB` | **512** | `deploy/compose.yaml:31`；（`config.py` 同默认） | 单文件上传上限 |
| API 内嵌 worker | 关闭（`PANOPTES_EMBEDDED_WORKER=0`） | `deploy/compose.yaml:168,203` | API 只入队 |
| Redis | 仅 64 MB、`allkeys-lru`、只读+tmpfs | `deploy/compose.yaml:130-143` | 不是任务队列承载，属限流/缓存 |

### 4.2 worker 队列实现（单 worker 是否串行）

| 事实 | 证据 | 影响 |
|---|---|---|
| 每个 `--workers N` 起 **N 个线程**，每线程**同步**执行 `runner._run(task_id)` | `src/panoptes/platform/worker.py:72,81-85` | **线程数即并发上限**；单线程内一个任务跑完才取下一个 → 单线程严格串行 |
| 领取用 PG `FOR UPDATE SKIP LOCKED` / SQLite `BEGIN IMMEDIATE` | `worker.py:3-5`；`src/panoptes/platform/repo.py:938-956` | 多副本不重复领取 |
| **租户闸门写在领取 SQL 里**：`tenants.max_running_tasks`（0=不限，缺省用 default_concurrency=2） | `repo.py:941-943,951-953` | 租户并发在 DB 层强制，不依赖应用内信号量 |
| 租约 **60s**、心跳 **10s**、维护循环 15s | `src/panoptes/platform/health.py:20-21`；`worker.py:50,40` | 崩溃任务 60s 后可被重排 |
| 重排最多 **2 次**，之后如实置失败 | `worker.py:5`；`repo.release_expired_leases`（`worker.py:52`） | 失败任务不会无限重试 |
| 空队列轮询间隔 **1.0s** | `worker.py:70` | DB 轮询型队列，非事件驱动 |

**并发结论（估算）**：单副本 2 并发任务；50 并发分析需 **≥25 个 worker 副本**（或提高 `PANOPTES_WORKERS`，但受 CPU 核数硬约束）。租户并发默认 2 会把单租户卡在 2 个 running，50 并发必须同时上调 `tenants.max_running_tasks`，否则队列会堆积。**未实测 >2 并发下的资源竞争、p95 与 DB 争用**（缺口）。

---

## 5. 资源占用线索（E）

### 5.1 有直接证据的

| 项 | 值 | 证据 | 类型 |
|---|---|---|---|
| 感知设备 | `cpu`，`yolox_s_coco` | `run_log.json:515-516` | [实测] |
| **唯一有 CPU 秒的样本**：320 tile 检测，1 线程，墙钟 15.8s，`user` **115s** | **≈7.3 核持续占用**（OpenCV 内部已多线程） | `specs/016-video-agent-superpod/validation.md:69` | [文档] |
| onnxruntime 线程（仅检索编码器） | `intra_op_num_threads = max(1, min(4, …))` | `src/panoptes/retrieval/embeddings.py:166` | [实测]（代码） |
| 检测/测量路径的 ORT 线程数 | **未显式配置**（`detector.py` 只选 provider） | `src/panoptes/perception/detector.py:127-147` | [实测]（代码） |
| ffmpeg 线程参数 | **未显式配置**（源码内无 `-threads`） | 全仓 grep 无命中 | [实测]（代码） |
| 深推理 A2 超时 | 70s → **140s**（021 起精看），调用 1→2 次 | `AGENTS.md:258` | [文档] |
| OCR 单帧超时 | clamp 到 **5–25s** | `src/panoptes/agent/general_tools.py:415` | [实测]（代码） |
| LLM 重试语义 | `max_retries` 是"重试次数"，0 也发 1 次；有兼容性探测不计入重试 | `src/panoptes/llm/client.py:165-176` | [实测]（代码） |
| 单次 P5 裁决延迟离散 | 39.695s vs 1.590s / 1.802s（同 prompt 同模型） | `run_log.json:563-600` | [实测] |

### 5.2 未记录 + 保守估算

> **CPU 秒与内存峰值：视频主链未记录。** `run_log.json` 只有墙钟（`stats`/`perception.elapsed_s`），没有 RSS / CPU time / 上下文切换采样；无 cgroup 指标、无 Prometheus 抓取。

按"墙钟 × 核数"给保守区间（**估算，非实测**）：

| 场景 | 墙钟（实测） | 假设占用核数 | CPU 秒估算 | 备注 |
|---|---|---|---|---|
| 42.58s 冷链路 P3P4 | 436.6s | 1 / 4 / 8 | **437 / 1,746 / 3,492 CPU·s** | 上界 8 核依据是 superpod 实测 `user 115s / 15.8s wall ≈ 7.3 核`（同机同 OpenCV 路径，仅作量级参照，`specs/016:69`） |
| 42.58s 全链路 | 507.2s | 1 / 4 / 8 | **507 / 2,029 / 4,058 CPU·s** | 不含模型服务端算力 |
| 468s 全链路 | 878.8–1,246.0s | 1 / 4 / 8 | **879–1,246 / 3,515–4,984 / 7,030–9,968 CPU·s** | 同上 |
| 19.29s 冷链路 | 180.3s | 1 / 4 | **180 / 721 CPU·s** | — |

**内存**：无 RSS 采样。可用的下界只有权重体积——视频主链用 YOLOX **34 MB**，检索链另加 embeddinggemma **1.4 GB**（若同进程加载）。**峰值 RSS 未记录，缺口**。

---

## 6. 一次分析的阶段结构与成本分布（F）

| 阶段 | 干什么 | 42.58s 冷链路耗时（实测） | 占比 | 成本属性 |
|---|---|---|---|---|
| P0 | 解码/预处理/场景路由 | **3.5s**（e2e−total 推导） | 0.7% | **CPU-bound**（ffmpeg/解码），零 token |
| P1 | 全片扫描 `v-sweep`（每窗口 1 次视觉） | 0.939s（缓存态）/ 5.428s（19.29s 冷跑） | 0.2–3% | **模型调用**（1 次/窗口），含采帧 CPU |
| P2 | 事件候选 `v-gap` + P2_AGENT | 13.885s | 2.7% | **模型调用**（2–10 次） |
| **P3+P4** | 连续性校验 + **本地测量**（YOLOX/跟踪/几何） | **436.551s** | **86.1%** | **CPU-bound，零 token**（`perception.elapsed_s=436.275`，`run_log:514`） |
| P5 | 事件定型 + 证据帧 + ROI 裁决 | 43.991s | 8.7% | **混合**：3 次视觉裁决（延迟 1.6–39.7s）+ CPU 裁片 |
| render | AR/HUD 标注视频编码 | 8.245s | 1.6% | **CPU-bound**（编码），零 token |
| P6 | 双语报告（模板渲染） | 0.031s | 0.0% | CPU 极轻，零 token |

**长视频成本二次增长的原因（全部实测可复核）**：

| 指标 | 42.58s | 468.42s 跑 1 | 468.42s 跑 2 | 增长倍数 vs 时长 11.0× |
|---|---|---|---|---|
| 窗口数 | 20 | **116** | **233** | 5.8× / 11.7× |
| 真实调用（llm_calls） | 2（缓存残余；冷跑同片约 26） | **137** | **248** | 68× / 124×（对冷跑 26 为 5.3× / 9.5×） |
| 输入 token | 9,758（含 28 缓存窗口） | **328,325** | **603,673** | 34× / 62× |
| **每分析分钟调用** | 2.8/min（冷跑口径约 36/min） | **17.5/min** | **31.7/min** | 逼近 40/min 预算线 |
| **每分析分钟输入 token** | 13.7k/min | **43.0k/min** | **79.1k/min** | 3.1× / 5.8× 于短片 |
| P3P4（零 token 墙钟） | 436.6s | **918.4s** | **445.5s** | 2.1× / 1.0× |

**机制**：长视频不是"同一成本 × 时长"。窗口数随时长近线性增长，但**每个窗口的真实调用数从 0.1（缓存态）升到 1.06–1.18**，且裁决与 P2 调用增加，于是**每分析分钟 token 增长 3–6 倍**，触发 `reduce_fps` 降级链（42.58s：fps 8→3.75；468s 跑 2：fps 10→6，`preflight_P1`）。同时 P3P4 本地测量墙钟在同片两次跑之间差 **2.06×**（445.5 vs 918.4s）——说明**长视频墙钟对机器负载/窗口密度高度敏感**，单次样本不可外推。

---

## 7. 可直接用于测算的 6 个锚点

1. **42.58s 路口冷链路：e2e 507.2s，其中 P3P4 436.6s（86.1%）零 token 本地 CPU 测量**；5 次调用 / 9,758 输入 / 1,246 输出（`run_log.json:462-495`，已逐位复核）。
2. **缓存不省墙钟**：19.29s 同片 26→1 次真实调用、68.6k→6.6k 输入 token（−90%），e2e 180.305s→180.540s（**+0.2s**）。
3. **长视频二次增长**：468.4s 片 e2e 878.8–1,246.0s，真实调用 137/248，输入 token 328k/604k，每分析分钟 43k–79k token，逼近 40 次/分钟预算。
4. **产物体积**：10–16 MB/分析分钟（不含源视频），30–36 MB/min（含源视频）；模型权重 1.8 GB。
5. **并发控制**：worker 线程数=并发（默认 **2/副本**），DB 原子领取 + 60s 租约 + 10s 心跳 + 最多重排 2 次；租户并发默认 **2**；API 60/min burst 10；上传 512 MB。**50 并发 ≥25 副本（估算）**。
6. **资源**：`device=cpu`；视频主链**无 CPU 秒/内存采样**，唯一 CPU 线索是 superpod `user 115s / 15.8s wall ≈ 7.3 核`；42.58s 全链路 CPU 估算 **507 / 2,029 / 4,058 CPU·s**（1/4/8 核假设）。

## 8. 数据缺口（影响测算可信度，按优先级）

1. **无 CPU 秒与内存峰值**：`run_log` 只有墙钟；无 RSS / cgroup / Prometheus。所有 CPU·s 与内存数字只能"墙钟×核数"估算，**误差可达 8×**。
2. **短冷跑成本缺失**：42.58s 官方"5 次调用 / 9,758 token"有 28/30 窗口命中缓存，**不是冷启动成本**；仓库内唯一干净冷跑是 19.29s（26 次 / 68,580 token）。按窗口数外推，42.58s 冷跑约 **20–30 次调用、5–8 万输入 token（估算）**，需一次真冷跑校准。
3. **A3/深推理/ReAct 的 token 不入账**：`llm_calls` 与 `run_log.adjudication` 都不记录对话链调用 → 所有 token 是**下界**；对话链的成本曲线（A2 1–4 次、深推理 2–3 次工具+视觉）只有时延没有 token。
4. **并发与长稳未测**：无 >2 并发实测、无队列深度/p95、无 50 并发验证、无长稳内存增长；`PANOPTES_WORKERS` 提高后的 CPU 争用完全空白。
5. **镜像/依赖实际体积未记录**：只有 Dockerfile 依赖声明；无 image size、无冷启动加载时间。
6. **存储 IO 未记录**：对象存储（MinIO/S3）读写吞吐、`perception.json` 1.9–7.6 MB/任务 的落盘放大，会随 50 并发放大，但无实测 IOPS。

## 9. 证据索引（相对仓库根）

| 类别 | 路径 |
|---|---|
| 官方口径（文档） | `docs/general-video-agent/HANDOFF-2026-10-31.md:189-194` |
| 二次汇总（含口径警告，本次已逐条回源复核） | `docs/upgrade-v2/recon/04-pipeline-coupling.md:401-460,535` |
| 短冷跑 / 全缓存对照 | `var/tasks/task_d39599e52c2ce847/**/run_log.json`、`var/tasks/task_35f5e22425fa6ff4/**/run_log.json` + 各自 `llm_calls.jsonl` |
| 42.58s 官方跑产物 | `var/tasks/task_57b0fc895175c783/jilin_tonghua_rear_end_1022/{run_log.json,llm_calls.jsonl,report.zh.md}` |
| 468s 两次跑 | `var/tasks/task_0773cc75c81fb2c8/`、`var/tasks/task_3b814a5ead07eeb3/` |
| 统计管线基线 | `specs/013-vehicle-stop-statistics/baseline.md:11-18`、`plan.md:25` |
| 区域监测基线 | `specs/014-zone-intrusion/validation.md:30,34-36` |
| superpod 并发曲线 + tile token | `specs/016-video-agent-superpod/validation.md:51-86` |
| 图像 token 公式 / 3–5 万 token | `docs/research/06-engineering-runtime.md:339-342`、`docs/视频异常事件分析Agent平台方案.md:426` |
| 并发/队列/限流 | `deploy/compose.yaml:31-54,164-225`、`src/panoptes/platform/worker.py:1-101`、`repo.py:924-976`、`health.py:20-21` |
| 预算常量 | `src/panoptes/config.py:14-25` |
| 深推理/ReAct/OCR 时延 | `AGENTS.md:258,273-284,306-308,349-350,362-366,378-382` |
| 对话链 token 缺口 | `docs/upgrade-v2/recon/04-pipeline-coupling.md:456-458`（§6.1 口径警告） |
