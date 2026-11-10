# 017 修订与设计补充 · 在线执行模型与 VSS 三段（2026-11-09）

**性质**：设计与需求补充，**不改已批准的 22 条 SC 的数值**，只补"怎么跑起来"的执行模型与三段职责。
**动机**：① 017 的 58 FR / 22 SC / 数据模型都齐了，但**后端与运行时一行未写**——缺的不是需求，是执行模型；
② 宪法 v1.3.0（草稿）修订 VII 后，"把阶段暴露为工具/外壳"有了合法前提；
③ 外部对标（NVIDIA VSS，Apache-2.0，1,971★，当天仍在更新）的三段架构与我们宪法 III 同构，但**我们只在 spec 里引用过语义，从未设计执行**。

**本文件不改变**：SLO-1（首警 p95 ≤5s，不含 VLM）、SLO-2（复核 p95 ≤60s）、`evidence_state` 四值、`lifecycle` 六值、`display_state` 24 格矩阵、相机健康 7 值。
**本文件新增**：FR-059～FR-070、SC-023～SC-028、§A 执行模型、§B 三段职责、§C 延迟预算、§D 背压、§E 去重与冷却、§F 数据模型增量、§G 验收协议。

---

## A. 执行模型：在线不是"第二个引擎"

017 最容易被做成两套代码：离线一套 P0–P6，在线再写一套。**必须避免**。

```
统一测量层（唯一）：perception/* + signals/*  ← 013/014 已在用，017 复用同一实现
        │
        ├── 离线外壳：任务队列 → 逐阶段跑 → 报告（001/013/014）
        └── 在线外壳：流调度器 → 逐帧窗 → 事件状态机 → 告警（017）
```

**硬约束（新增 FR-059）**：同一测量量在离线与在线两条链路上 MUST 调用同一实现；MUST NOT 为在线另写一份几何/间隙/停留计算。
**验收方式**：同一段视频分别走两条链路，测量值差异为 0（允许浮点末位）。

这是宪法 III「判别式做测量」在工程上的落地形态：**测量层共用，外壳不同**。

---

## B. 三段职责（对齐 VSS，但用我们的词）

| 段 | 谁做 | 产出 | 允许的结论 | 禁止 |
|---|---|---|---|---|
| **① 感知出候选** | L0 免费信号 + 判别式模型（YOLOX/跟踪/几何） | `candidate`：什么时间、哪个区域、什么类型、置信 | **只出候选**，不出结论 | 不许说"发生了事故" |
| **② 测量收口** | L4 确定性测量（同一实现） | `measurement`：间隙/停留/速度/轨迹一致性 + 有效性 | 数值与几何事实 | 不许输出语义判断 |
| **③ 语义复核** | VLM（异步） | `evidence_state`：`suspected / confirmed / refuted / verification-failed` + 原话 | 语义定性（仅限三态） | 不许无原话；不许把"没看清"写成"没有" |

**关键设计**：SLO-1（≤5s 首警）**只覆盖 ①②**；③ 异步，SLO-2（≤60s）。
**理由**：VLM 不可能在 5 秒内稳定返回；把复核塞进首警路径等于给自己定一个做不到的 SLO。

### B.1 三段与既有资产的对应

| 段 | 复用 | 新增 |
|---|---|---|
| ① | `perception/detector`、`mot`、`zone`、`signals/frame_diff` | 流调度器、帧窗环形缓冲 |
| ② | 013 `stats`、014 `zone` 的台账、`signals/gap_scan` | 在线模式的滚动测量（滑动窗而非整段） |
| ③ | `031` 的裁决契约（三态 / 判据 / 失败原因） | 异步复核队列 + 超时降级 |

**复用 031 是硬要求（FR-060）**：复核 MUST 复用 031 的裁决契约与失败原因分类，MUST NOT 另造第四套三态词（注册表已钉死映射）。

---

## C. 延迟预算（SLO-1 ≤5s p95 怎么算出来）

| 环节 | 预算 | 说明 |
|---|---|---|
| 帧到达 + 解码 | ≤ 400 ms | 1080p 单帧硬解；环形缓冲已有 |
| ① 检测 + 跟踪（5 fps 采样） | ≤ 1.2 s | YOLOX-S CPU 约 0.1–0.2 s/帧；只跑采样帧 |
| 事件状态机（窗口判决） | ≤ 300 ms | 纯 Python 状态机，无模型 |
| ② 滚动测量 | ≤ 1.5 s | 只对候选窗口测量，不是全片 |
| 前因回捞（触发前 10s） | ≤ 1.0 s | 需环形缓冲常驻；解码 GOP 对齐 |
| 落库 + 推送 | ≤ 400 ms | 本地库 + SSE |
| **合计（p95）** | **≈4.8 s** | 与 SLO-1 吻合；p50 目标 ≈2 s |

**风险点**：前因回捞依赖 GOP 长度。若相机 GOP=2s，回捞 10s 需要 5 个关键帧对齐——**必须在 FR 里要求"回捞允许起始略早于 10s，但不得晚于"**（宁可多给 2 秒）。

---

## D. 背压：实时系统真正的难点

VLM 慢于事件产生速率是**常态**，不是异常。三种策略必须显式选：

| 策略 | 行为 | 代价 | 采用 |
|---|---|---|---|
| 阻塞 | 等 VLM 返回再处理下一事件 | 延迟雪崩、丢帧 | ❌ |
| 丢弃 | 队列满即丢事件 | 漏告警（不可接受） | ❌ |
| **降级 + 排队**（FR-061） | 事件照常落 `suspected`，复核进有界队列；队列满时**先降复核精度**（帧数 8→4→2），再**跳过复核**并标 `verification-failed(reason=queue_overflow)` | 复核率下降，但**不漏告警、不谎报** | ✅ |

**硬约束**：任何丢弃必须落 `frame_drop_ratio` 与 `verification_skipped_ratio`，且这两个数进日报（SC-011 已要求 `frame_drop_ratio`，本文件补 `verification_skipped_ratio`）。

---

## E. 去重与冷却（SC-009 要求的"3 分钟 1 条"怎么实现）

```
candidate(t, type, zone)
   │
   ├─ 同类型 + 同区域 + 距上次告警 < 冷却窗（默认 180s）
   │      → 计入同一条事件的 escalation 计数，不新开告警
   │
   └─ 否则 → 新开 alert（lifecycle=open）
```

- **冷却窗可配**，但**必须记录**（否则"为什么没报警"无法回答）。
- **合并的是告警，不是证据**：每次 escalation 保留自己的测量与帧。
- **反向要求（FR-062）**：冷却期内若**升级**（如从"滞留"升级为"倒地"），MUST 新开事件，不得被冷却吞掉。

---

## F. 数据模型增量（**V23**，不改 V18/V19 既有字段）

```sql
-- 候选（①②段产物，SLO-1 内必须落库）
CREATE TABLE live_candidates (
  candidate_id TEXT PRIMARY KEY,
  camera_id TEXT, t_s REAL NOT NULL,
  type TEXT NOT NULL, zone_id TEXT,
  source TEXT NOT NULL,            -- free_signal | detector | rule
  measurement_json TEXT NOT NULL,  -- ②段的数值 + validity
  measurement_valid INTEGER NOT NULL,
  created_at TEXT NOT NULL
);

-- 复核（③段产物，异步）
CREATE TABLE live_verifications (
  verification_id TEXT PRIMARY KEY,
  candidate_id TEXT NOT NULL,
  verdict TEXT NOT NULL,           -- suspected/confirmed/refuted/verification-failed（对齐 031）
  reason TEXT,                     -- 031 的失败原因分类
  model_quote TEXT,                -- 原话，verdict=confirmed 时必填
  frames_json TEXT, evidence_ids_json TEXT,
  latency_ms INTEGER,
  prompt_version TEXT NOT NULL,
  created_at TEXT NOT NULL
);

-- 告警状态（对外唯一对象）。**表名必须是 live_alert_state**：平台已有一张 `alerts`（V6），
-- 用 live_alerts 既会与它混淆、也曾与 V19 的表清单撞车（2026-11-09 交叉核对修正）
CREATE TABLE live_alert_state (
  alert_id TEXT PRIMARY KEY,
  camera_id TEXT, type TEXT, zone_id TEXT,
  first_t REAL, last_t REAL,
  cooldown_hit INTEGER NOT NULL DEFAULT 0,
  escalation_count INTEGER NOT NULL DEFAULT 0,
  evidence_state TEXT NOT NULL,    -- 与 live_events 保持一致
  lifecycle TEXT NOT NULL,
  display_state TEXT NOT NULL,
  created_at TEXT
);

-- 运行指标（日报用，分钟粒度）
CREATE TABLE live_runtime_metrics (
  camera_id TEXT, minute TEXT,
  frames_seen INTEGER, frames_dropped INTEGER, frame_drop_ratio REAL,
  candidates INTEGER, verifications_attempted INTEGER, verifications_skipped INTEGER,
  verification_skipped_ratio REAL,
  queue_depth_p95 INTEGER, decode_latency_ms_p95 INTEGER
);
```

**为什么候选与告警分开**：候选是"机器看到的"，告警是"人需要处理的"。合并会让 FA/24h 无法计算（SC-021 要求可测）。

---

## G. 验收协议（把 22 条 SC 里"未验证"的部分变成可跑）

| SC | 现有判据 | 本文件补的执行口径 |
|---|---|---|
| SC-002 首警 p95 | ≤5s | 用 200 条**注入事件**（由已标注片段按时间轴喂入模拟流）；只计 ①②，不含 VLM |
| SC-006 证据三元组 | 100% | 判据：`live_verifications` 有三元组 **或** `verification-failed` 有 reason；二者皆无即失败 |
| SC-007 覆盖声明 | 100% | 判据：断流/丢帧/跳过复核三项比例都写进 `live_runtime_metrics` |
| SC-009 事件收敛 | 3 分钟 1 条 | 用 013 的滞留片段回放；同一事件重复派单数必须为 0 |
| SC-011 背压 | 2 倍负载 | 人为把 VLM 延迟拉到 30s，检查 `verification_skipped_ratio` 上升且**无漏告警** |
| SC-021 FA/24h | 可测即可 | 用 24 小时**回放**（不是实时）折算速率，必须标注"回放折算，非真实 24h" |
| **SC-023（新）** | 测量一致性 | 同一片段离线与在线测量值差异 = 0 |
| **SC-024（新）** | 复核队列不丢告警 | VLM 全下线 10 分钟，候选 100% 落库且 100% 标 `verification-failed` |
| **SC-025（新）** | 冷却不吞升级 | 冷却期内升级事件 100% 新开告警 |
| **SC-026（新）** | 前因回捞不晚于 | 回捞片段起始 ≤ 触发点 −10s（可早，不可晚） |
| **SC-027（新）** | 指标可算 | 上述四张表在 24h 回放后能算出 FA/24h、复核率、丢帧率，且与手工核对误差 ≤10% |
| **SC-028（新）** | 无第四套三态词 | 代码与产物中 verdict 取值集合 ⊆ {suspected, confirmed, refuted, verification-failed} |

---

## H. 与其它规格的边界

| 规格 | 边界 |
|---|---|
| 013 / 014 | 它们的管线是**离线批处理**；017 的在线外壳复用其测量，**不复用其调度** |
| 031 | 复核契约的唯一来源；017 MUST 引用而不得重定义 |
| 033 | 017 是"秒级流 + 常驻"，033 是"片段 + 作业"；**共享工具与证据，不共享执行形态** |
| 040 | 无关（电影索引是离线批处理）；若未来要"边看边索引"，属 040 的 build 复用，不进 017 |
| 042 | 无关（外部锚点是离线评测） |

---

## I. 明确不做（防止再次"规格漂亮、后端没动"）

1. **不在本文件承诺实时告警已实现**——代码未写，任何"实时"表述必须附"未实现/未验证"。
2. **不做多机/多协调器**（v1 单机多路）。
3. **不做在线训练/在线学习**（负记忆的在线化属后续）。
4. **不引入 CC-BY-NC 依赖或权重**（SC-018 已要求；VSS 是 Apache-2.0，可参考但需重写）。
5. **不把"回放折算"说成"真实 24 小时运行"**（SC-021 的口径纪律）。

---

## J. 落地顺序（建议）

| 步 | 内容 | 验收 |
|---|---|---|
| L0 | 流调度器 + 环形缓冲 + 相机健康 7 值 | 单路 1080p 跑 1 小时不断流，`health` 状态正确 |
| L1 | 段①（检测/跟踪/规则）+ `live_candidates` | 注入 200 条事件，候选召回 ≥ 阈值（先测基线） |
| L2 | 段②（滚动测量）+ 测量一致性（SC-023） | 与离线测量差异 = 0 |
| L3 | 段③（异步复核 + 队列 + 降级）+ `live_verifications` | VLM 下线 10 分钟不漏告警（SC-024） |
| L4 | 告警对象 + 冷却 + `display_state` | SC-009 / SC-025 |
| L5 | 指标表 + 日报 + FA/24h 口径 | SC-027 |
| L6 | 72h 稳定性 + 4 路资源 + 断网补传 | SC-001 / SC-005 / SC-010 |

---

## K. 交叉一致性修复（2026-11-09 `/speckit-analyze` 后）

| # | 问题 | 修法 |
|---|---|---|
| K-1 | `tasks.md` 的 DDL 表名与 `data-model.md` **系统性不一致**（9 处：`camera_calibrations`/`camera_health`/`live_tracklets`/`live_outbox`/`live_cost_ledger` 异名；`coverage_gaps`/`live_observations` 无 DDL；`evidence_clips`/`watch_rules` 无建表任务） | **以 data-model §4 为唯一事实源**：T010/T011 改用 `camera_configs`/`camera_states`/`tracklets`/`cost_ledger`/`sync_queue`，并把 `live_observations`/`coverage_gaps` 的 DDL 补进 data-model；`evidence_clips`/`watch_rules` 纳入 T011 |
| K-2 | 本文 §F 的 `live_alerts` 与 V19 表清单撞名；`tasks.md` T025 又写 `alerts.status`，而平台 **V6 已有一张 `alerts`** | 告警状态表定名 **`live_alert_state`**（V23）；T025/T053/T123/T124/T130/T131 与 spec Key Entities 同步；`alerts` 一律指平台既有表 |
| K-3 | 词表冲突：`verdict` 与 `evidence_state` 共用一个集合，导致 FR-060"复用 031"与 T126"从 `verdict.py` 取枚举"互相打架（031 没有 `suspected`） | 两列分工：`verdict` ⊆ 031 三值 `{confirmed, rejected, unreviewed}`；`evidence_state` ⊆ 四值，由 verdict + `reason` **派生**（映射见 spec FR-060 与 registry §3）；SC-028 改为双向禁串词 |

> 影响：本文件的 §F DDL 与 §B 的三态描述以本节为准；§A–§J 的其余内容不变。
