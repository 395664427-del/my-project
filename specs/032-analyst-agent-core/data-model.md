# Phase 1 Data Model: 有身份的勘查循环（勘查员 Agent 核心）

**Feature**: 032-analyst-agent-core | **Date**: 2026-11-09 | **Spec**: [spec.md](specs/032-analyst-agent-core/spec.md) | **Runtime**: [RUNTIME-MODEL.md](docs/upgrade-v2/RUNTIME-MODEL.md) | **Schemas**: [contracts/](specs/032-analyst-agent-core/contracts/)

本文件只描述"记录什么、约束什么、什么时候变"，不规定实现代码与存储细节（落库建议见 §7）。

---

## 0. 摘要（十行读懂这个模型）

1. 一次勘查 = 一个**可恢复作业**（Job）+ 一个**唯一可变状态** `InvestigationState`；`decide / check / answer` 是纯函数，`execute` 是唯一外部 I/O，`merge` 是唯一写状态的地方（FR-008）。
2. 每次循环只发生五件事：**决定 → 执行 → 并入 → 判定 → 作答**；状态之外没有第二份真值（RUNTIME-MODEL §1/§3）。
3. **证据不朽，结论可弃**：观测只增不改，结论可删可改且删除留溯源，被否证假设只增不删（FR-030/031/032）。
4. **覆盖四分区是反说谎装置**：inspected / indexed / unknown / failed 互斥且之和恒等于时长；`answer.gaps` 严格等于 `unknown ∪ failed`（FR-038/039）。
5. **十二个原语**是模型可见的全部动作面；预算分支（收尾 / 申请扩张）不新增第 13 个原语，由 `answer` 原语的 `decision` 承载（FR-016/046）。
6. 预算是一等公民但只是**软墙**：四维、三档预设 + 不限；扩张必须带理由、增量与批准来源，并在界面可见（FR-044/047）。
7. **事件只能由结论晋升**，三个门槛同时成立才可写：已确认、证据指针完整、版本戳齐备；晋升可撤回，撤回传播到检索、报告与记忆复用（FR-034/035）。
8. 复核与勘查共用状态但**不共享上下文**：复核输入只含结论与证据，不含推理链（FR-027/052）；连续两次不支持 → 降级为疑似并写入局限（FR-051）。
9. 六条不变量在每次 `merge` 后断言；违反即回滚到上一一致性快照并重试一次，再违反则终止整次勘查且**不产出结论**（FR-061）。
10. 落库不引入第二份可变状态：状态以**版本化快照**为主，证据 / 结论 / 事件各占一张表；本规格**不新建任何离线建库表**（§7.3）。

---

## 1. 实体总表

| 实体 | 用途 | 关键字段 | 生命周期（创建 / 更新 / 删除） | 约束来源 |
|---|---|---|---|---|
| **Investigation 勘查** | 一次勘查的身份与状态容器；作业的用户面视图 | `investigation_id`、`tenant_id`+`user_id`、`question{text,lang,sub_questions[]}`、`role`、`scope{video_id,t0,t1,time_base}`、`status`、`state_version`、`steps[]`、`answer_version` | 创建：受理时一次写入（`created`）。更新：只经 `merge`/T5 改状态字段并递增 `state_version`。删除：不硬删；归档仅置终态。终态不可回 `running`，唯一例外是 `failed`（T-12 续跑，同一 `investigation_id`，`resume_count++`） | FR-007 / FR-053 / FR-056 / FR-061 |
| **Observation 观测** | 一次原语执行产生的证据（唯一 I/O 的产物） | `observation_id`、`op`、`tool`、`span{t_start,t_end}`、`frames{start,end,count,fps}`、`source`、`payload{summary,quotes,fields}`、`cost`、`budget_left`、`coverage_delta`、`purpose`、`degraded`、`ts` | 创建：`execute` 返回即写。更新：**无 UPDATE 路径**（append-only）；迟到补写一律新建 id。删除：不单删，随作业归档 | FR-014 / FR-030 / FR-031 / FR-043 |
| **Finding 结论** | 从证据推出的判断，可被复核、可被改判 | `finding_id`、`statement_zh`+`statement_en`、`t_start`+`t_end`、`evidence_pointers[]`、`status{confirmed,suspected,unreviewed}`、`kind`、`conflict`、`review`、`promotion_blockers[]`、`revision` | 创建：T4 判定或 T5 组稿时写。更新：**可改**（改判产生 `correction` 并留旧 `revision`，不覆盖历史）。删除：软删 `deleted_at` + `deleted_reason`，溯源指针保留 | FR-029 / FR-031 / FR-034 / FR-041 / FR-042 |
| **Event 事件** | 结论晋升后的长期资产，进检索与报告 | `event_id`、`version`、`source_finding_ids[]`、`event_state`、`evidence_pointers[]`、`index_version`、`criteria_ref{criteria_id,version}`、`pack_version`、`retracted{at,by,why_zh,why_en}` | 创建：**只由晋升产生**，模型不得直写（FR-030）。更新：只允许追加 `version`（重晋升）或写 `retracted`。删除：不提供删除；撤回即失效并留痕 | FR-030 / FR-034 / FR-035 |
| **Entity 实体** | 跨镜头保持身份一致性的对象（T3 素材级） | `entity_id`、`video_id`、`class`、`first_seen_s`、`track[{t,frame,bbox}]`、`appearance_zh`+`appearance_en`、`consistency` | 创建：首次 `track` 命中时写（跨勘查复用）。更新：轨迹追加，身份一致性可被后续观测修正但保留旧版 `track_version`。删除：不删实体，只标记 `consistency=broken` | FR-021 / FR-030 / FR-036 |
| **Coverage 覆盖地图** | 时间轴的互斥四分区，反说谎的唯一装置 | `inspected[{t0,t1,precision,fps}]`、`indexed[{t0,t1,source}]`、`unknown[{t0,t1}]`、`failed[{t0,t1,reason_code}]`、`duration_s`、`accounted_s` | 创建：受理时 `unknown=[0,duration]`。更新：每次 `merge` 重算，覆盖**单调增大**、`unknown` 单调减小；精度单调不降。删除：仅随快照回滚 | FR-038 / FR-039 / FR-040 / FR-043 / FR-061（I1） |
| **Budget 预算** | 四维软预算 + 扩张 + 知情确认 | `preset{fast,standard,thorough,unlimited}`、`dims{tokens,wall_s,cpu_s,frames}×{total,used}`、`used_ratio`、`expansions[]`、`acknowledgement`、`stopped_by_budget` | 创建：受理时按档位与时长推导。更新：每次 `merge` 记账；扩张只在批准后追加。删除：不删，`stopped_by_budget` 只置位 | FR-044 / FR-045 / FR-046 / FR-047 / FR-048 |
| **Visited 足迹** | 已执行过的（区间 × 原语 × 目的）集合，反空转依据 | `visited_id`、`span{t0,t1}`、`op`、`purpose{explore,verify,fill_gap}`、`step_seq`、`observation_id` | 创建：每次成功执行追加。更新：无（同一 `(span,op,purpose≠verify)` 不允许追加，见 FR-013）。删除：仅随快照回滚 | FR-013 / FR-025 / FR-061（I4） |
| **Role 角色** | 五元组行为单元（平台资产，非包资产） | `role_id`、`name_zh`+`name_en`、`prompt_ref{name,version}`、`sections`（六段，各双语）、`tools[]`、`stop_criteria`、`output_contract`、`model_tier` | 创建：随平台版本发布（`investigator` / `verifier` / `examiner`）。更新：**只增版本**，不原地改（改身份提示 = 新 `prompt_ref.version`）。删除：不删，标记 `deprecated` 且不得出现在可选列表 | FR-001–FR-006 |
| **Catalog 目录** | 镜头级摘要与实体清单；**可缺失** | `catalog_version`、`index_version`、`shots[{shot_id,t0,t1,summary_zh,summary_en}]`、`entities[]`、`availability{available,reason_code}` | 创建：由离线建库产生（**不在本规格**）。更新：版本化，勘查只读并校验 `catalog_version`。删除：外部删除 → 本勘查标 `index_stale`，不得静默沿用 | FR-017 / FR-069 / FR-070 |
| **EvidencePointer 证据指针** | 从结论回到观测与时间的可解析引用 | `observation_id`、`t_start`+`t_end`、`source{kind,ref}`、`frame_range{start,end}`、`time_base_version` | 创建：结论落库时一并写，签发后不可变。更新：无。删除：不单删；被引用的观测不可删（I2），故指针天然稳定 | FR-041 / FR-058 / FR-060 / FR-072 |
| **Job 作业** | Investigation 的执行面（同一对象的执行视图，不是第二份状态） | `job_id`（进度事件的 `agent_run_events.run_id` 复用它）、`status`、`idempotency_key`、`resume_count`、`last_consistent_version`、`cancel_requested_at`、`failure_reason`、`started_at`、`ended_at` | 创建：受理时随 Investigation 一起写。更新：状态迁移 + `resume_count`。删除：不删 | FR-053 / FR-054 / FR-055 / FR-056 / FR-057 |
| **Hypothesis 被否证假设** | 留着"别再推一遍"的否定记忆 | `hypothesis_zh`+`hypothesis_en`、`span{t0,t1}`、`reason_code`、`evidence_ids[]`、`premise_ref` | 创建：T4 返回 `premise_false` 或结论被推翻时写。更新：**无**。删除：**不允许**（FR-032）；撤回结论也不删否证 | FR-032 / FR-061（I5） |
| **Step / Trace 轨迹** | 可回放轨迹：每步的动作、成本、预算余额、覆盖变化 | `step_seq`、`phase{decide,execute,merge,check,answer}`、`op`、`action`、`observation_id`、`cost`、`budget_after`、`coverage_after`、`decision{accepted,rejected,applied,superseded}`、`rejection_code`、`invariant_check` | 创建：每步一次写入。更新：回滚时旧步标 `superseded`（不删）。删除：不删 | FR-009 / FR-013 / FR-061 / FR-063 / FR-072 |

### 1.1 标识与命名

| 项 | 约定 | 理由 |
|---|---|---|
| 勘查标识 | `inv_<ulid>` | 与既有 `run_` / `task_` / `spr_` 前缀并列，避免与 011 的多视频调查混用 |
| 观测标识 | `obs_<ulid>` | 与 `observations.observation_id` 同形，便于复用既有索引 |
| 结论标识 | `fnd_<ulid>` | 与既有 `claims.claim_id` 区分（两者不是同一对象，见 §7.2） |
| 事件标识 | `evt_<ulid>` + `version` | 版本戳是撤回与重晋升的前提 |
| 时间 | 对外**只用秒**（float，`t_end` 半开区间）；内部记帧号（FR-058/060） | 多解码器下唯一基准 |

> **命名冲突提醒**：仓库已有 `src/panoptes/agent/investigation.py`，它是 011 的**多视频调查（dossier）**，与本文的 `Investigation` 不是同一个对象。本规格不改名、不复用其标识，两种对象以 `inv_` 前缀与 `dossier` 语义区分；接口路径见 [api.md](specs/032-analyst-agent-core/contracts/api.md) §0.1。

### 1.2 三处"看起来是两个对象"的地方

| 看似两个 | 实为一个 | 为什么不能拆 |
|---|---|---|
| `Investigation` 与 `Job` | 同一行的**状态面 / 执行面**两个投影 | 拆开就要双写 `status`，正是 RUNTIME-MODEL §1 点名的"多个互相写的可变状态" |
| `Step` 与"进度事件" | `Step` 是落库的完整轨迹，进度事件是它的**外发子集**（FR-054/063） | 两套账会导致审计与界面不一致 |
| `Coverage` 与"内部账本" | 单一有序账本才是校验形态，四分区是**对外契约** | 见 §3.6：双写两份覆盖就会漏平账 |

---

## 2. 状态机（Investigation / Job）

### 2.1 状态定义

| 状态 | 含义 | 允许离开的理由 | 是否终态 |
|---|---|---|---|
| `created` | 已受理、未开始（`202` 之后、worker 领取之前） | 领取成功 / 受理后超时 / 用户取消 | 否 |
| `running` | 五步循环执行中（T1–T4 自环） | 判定充分 / 预算阈值 / 失败 / 取消 / 重启 | 否 |
| `awaiting_extension` | 预算达阈值，模型已申请扩张，等批准（FR-046） | 批准 / 拒绝 / 计时到期 | 否 |
| `verifying` | 判定充分，进入复核（≤5 条，FR-049） | 全部通过 / 有结论被打回 / 复核失败 | 否 |
| `answered` | 已产出答案（T5 完成） | — | **是** |
| `failed` | 不可恢复失败（端口/模型不可用），保留已完成状态（FR-057） | 只允许 `resume` 续跑 | **是**（可 qualification 续跑） |
| `terminated` | 不变量二次违反，强制终止且**不产出结论**（FR-061） | — | **是** |
| `cancelled` | 用户主动取消（与"客户端断开"不同，FR-053） | — | **是** |

> **`resumed` 不是状态**，而是两条边上的一次标记：服务重启续跑（`running → running`）与失败续跑（`failed → running`），都递增 `resume_count` 并写 `resumed_from_version`。把它做成状态会让状态机出现"同一时刻既 running 又 resumed"的二义性。

### 2.2 转移表

| # | 从 → 到 | 触发条件 | 守卫（不满足则拒绝并留痕） | 可逆性 |
|---|---|---|---|---|
| T-01 | `created → running` | worker 领取作业，初始化 `budget`、`coverage.unknown=[0,duration]`、`visited=∅` | 角色六段齐备（FR-004）；`duration_s > 0` 且来自**实测解码**（FR-059）；**首轮必须落下免费信号留痕** `free_signal_passed=true` + `free_signal_detail`（宪法 II / research R11，未留痕的 `running` 状态在契约层非法） | 不可逆，不回 `created` |
| T-02 | `running → running` | 每次 `merge` 成功（T3） | 不变量六条成立（FR-061）；`state_version++` | 自环。**不设独立步数上限**（FR-011 禁止以轮次作判据），收敛由四维预算触发的 T-03 二选一保证 |
| T-03 | `running → awaiting_extension` | `budget.used_ratio ≥ 阈值`（默认 0.8）**且** T1 选 `answer.decision=request_extension`（FR-046） | 必须带 `why_zh`+`why_en` 与四维增量（FR-047） | 可逆：批准 → `running`；拒绝/超时 → `running` 且置 `extension_locked` |
| T-04 | `awaiting_extension → running` | 扩张被批准 | 按 `expansion_id` 原子批准，不支持部分批准；记 `approval_source=user` | 不可逆（批准后不能再拒） |
| T-05 | `awaiting_extension → running` | 被拒绝 **或** 计时到期（默认 300s） | 置 `extension_locked=true`，此后 T1 只允许 `answer.decision=finish` | 不可逆（同一阈值点不得二次申请） |
| T-06 | `running → verifying` | T4 返回 `sufficient`（FR-011 由判据决定，**不由轮次/帧数/预算决定**） | 至少 1 条 `finding` 且证据指针非空（FR-028/041） | 可逆（见 T-07） |
| T-07 | `verifying → running` | 任一将进正文的结论复核为 `unsupported`（FR-050 打回循环） | 该结论 `review.attempts < 2` **且** 复核次数未超 5 条上限（FR-049） | **唯一的结构性后退边**；两次不过改走 T-08 的降级路径 |
| T-08 | `verifying → answered` | 将进正文的结论全部 `supported`，或已按 FR-051 降级为 `suspected` | 答案证据闸门通过（`answer.claims[].evidence` 非空）；`projection.declared=true` 若发生过投影（FR-015） | 终态 |
| T-09 | `running / verifying → failed` | 端口返回不可用且已试过诚实降级（FR-067）；模型档位全部不可用 | 不得把失败写成"未检出"（FR-043） | 终态，可 `resume` |
| T-10 | `running / verifying / awaiting_extension → terminated` | 回滚重试一次后不变量**仍**违反（FR-061） | 必须报出违反项名与步号 | 终态，**不产出结论** |
| T-11 | `created / running / verifying / awaiting_extension → cancelled` | 用户 `POST /cancel` | 已发出的外部调用不回收（钱已花），但不再发起新调用 | 终态，保留 state（FR-057 语义） |
| T-12 | `failed → running` | `POST /retry`，从 `last_consistent_version` 续跑（FR-055） | `resume_count < 3`；同参数外部调用必须命中缓存，不重复计费 | 可逆（单次续跑，可再失败） |
| T-13 | `running → running`（`resumed`） | 服务重启后发现 `status=running` 且 `last_consistent_version` 有效 | 恢复前先做一次不变量校验；不一致按 T-10 处理 | 自环，`resume_count++` |

### 2.3 状态图

```text
                     ┌──────────── T-02 (merge 自环, state_version++) ─────────────┐
                     │                                                             ▼
created ──T-01──► running ──T-03──► awaiting_extension ──T-04 (批准) ───────► running
   │                 │  ▲                    │
   │                 │  └────T-05 (拒绝/超时, extension_locked)────┘
   │                 │
   │                 ├──T-06──► verifying ──T-07 (不支持, 打回) ──► running
   │                 │              │
   │                 │              └──T-08──► answered        【终态】
   │                 ├──T-09 (端口不可用) ──► failed           【终态】 ──T-12 /retry──► running
   │                 ├──T-10 (不变量二次违反) ► terminated      【终态，无结论】
   │                 └──T-11 (用户取消) ────► cancelled        【终态，保留 state】
   └──T-11──────────────────────────────────► cancelled
```

**不可逆性汇总**：`answered` / `terminated` / `cancelled` 严格终态；`failed` 只能经 `T-12` 续跑（预算按增量重算，不退回已用量），且续跑失败一次即不再允许。只有 `T-07`（复核打回）与 `T-12`（失败续跑）是后退边——前者是 FR-050 的强制要求，后者是 FR-055 的强制要求，其余一律前向。

**回滚不是状态迁移**：`merge` 后不变量违反 → 状态回到 `last_consistent_version` 快照，旧步标 `superseded`，`rollback_count++`；重试一次仍违反才走 `T-10`（FR-061、SC-016）。

---

## 3. 覆盖四分区

### 3.1 定义

| 分区 | 判定标准（一句话） | 载荷（除 `t0`/`t1`） |
|---|---|---|
| `inspected` **已细看** | 我**解码并看过画面**（帧进了模型或进了检测/测量/OCR） | `precision` ∈ `coarse` / `fine` / `frame`；`fps`（实际送出的帧率） |
| `indexed` **仅索引** | 我只读过目录 / 字幕 / 检索命中 / 免费信号（帧差、运动统计），**没有看画面** | `source` ∈ `catalog` / `subtitles` / `segments` / `retrieval` / `speech` |
| `unknown` **未看** | 我什么都没做 | — |
| `failed` **取证失败** | 我试过，端口返回不可用 / 超时 / 被拒 | `reason_code`（封闭枚举，见 §3.4） |

> **与既有文档的口径差异**：RUNTIME-MODEL §2 的 dataclass 注里写"三个互斥集合"，§6 正文与恒等式写四个。**以 §6 与 FR-038 为准（四分区）**；§2 的"三"是 `failed` 分区落地前的旧稿，落库与契约一律按四个。

### 3.2 恒等式与互斥

- **恒等式（I1）**：`Σ inspected + Σ indexed + Σ unknown + Σ failed == duration_s`，容差 ±1ms；`accounted_s` 字段承载求和结果，便于断言而不必重算。
- **互斥**：任意 `t ∈ [0, duration_s)` 恰好属于且仅属于一个分区（区间半开，首尾相接不重叠）。
- **完备**：`unknown == ∅ ∧ failed == ∅` 才允许 `no_anomaly` 类结论（FR-040）。
- **单调性**：`inspected` / `indexed` 只增不减；`unknown` 只减不增；`failed` 可减（重试成功后移出）但**不会**直接变成 `unknown`。
- **精度单调不降**：同一区间再次记账时取**最高**精度（`frame > fine > coarse`），不允许粗看擦掉细看。

### 3.3 每次 `merge` 的更新规则

`merge` 拿到的 `observation.coverage_delta` **不直接覆盖**账本，而是走四步：

1. **扣未知**：对 `delta` 覆盖到的每个区间，先从 `unknown` 中扣除（`unknown -= Δ`）。
2. **清失败**：若某段此前在 `failed`，且本次是**重试成功**（`degraded == null`），先移出 `failed`；若本次仍失败，只更新 `reason_code` 与区间，不重复计数。
3. **入分区**：按 §3.5 的落区表把 `Δ` 记入 `inspected` / `indexed` / `failed`；相邻、同 `precision`、同 `source`/`reason_code` 的段**合并**。
4. **平账断言**：重算 `accounted_s` 并与 `duration_s` 比对；不等则 `merge` 失败并触发回滚（FR-061），**不得**把误差摊到 `unknown` 里假装平账。

**失败即取证失败**（FR-043）：端口返回不可用时，`delta.failed` 必须非空且带 `reason_code`；同一 `merge` 里不得同时把该段写进 `inspected`。

### 3.4 `failed.reason_code` 封闭集合

| 值 | 触发 | 用户可见文案来源 |
|---|---|---|
| `timeout` | 网关 / 模型超时 | i18n 键 `coverage.failed.timeout` |
| `unavailable` | 能力缺失（如 `track`、`search_speech`、`pose`） | `coverage.failed.unavailable` |
| `model_error` | 网关 5xx / 解析失败（截断） | `coverage.failed.model_error` |
| `tool_denied` | 策略拒绝（白名单外、`span_not_allowed`） | `coverage.failed.tool_denied` |
| `too_large` | 请求超出平台上限（帧数 / 时长 / 体积） | `coverage.failed.too_large` |
| `budget_exhausted` | 该维度预算耗尽 | `coverage.failed.budget_exhausted` |
| `index_stale` | 目录 / 索引版本失效（视频被替换、索引换代） | `coverage.failed.index_stale` |

> 用户可见文案**不在**数据里手写，而是由 `reason_code` 经 i18n 表生成——封闭集合 ⇒ 可枚举 ⇒ 双语可 CI 校验（宪法 IV、FR-064）。这也是本规格唯一允许"非模型产物但用户可见"的文本来源。

### 3.5 每个原语的落区（写进 `coverage_delta` 的规则）

| 原语 | 落区 | 说明 |
|---|---|---|
| `catalog` 全片目录 | `indexed(source=catalog)` | 只读目录，全片变"已索引"但**不**变"已看"（RUNTIME-MODEL §7 ③） |
| `skim` 候选检索 | `indexed(source=retrieval)` | 免费信号（帧差 / 运动统计）算过但**没看画面**，因此只能记索引、不能记已看；全片已被 `catalog` 标为 indexed 时覆盖不变，只更新 `open_questions` 与 `visited`（FR-018） |
| `scan` 全片粗看 | `inspected(precision=coarse, fps)` | 必须覆盖整段时长，**无窗口上限**（FR-019） |
| `focus` 精看 | `inspected(precision=fine, fps)` | 成本按"时长 × 帧率"表达（FR-020） |
| `track` 实体跟踪 | `inspected(precision=frame)` | 轨迹区间即已解码区间；能力缺失时 `failed(unavailable)`（FR-021） |
| `measure` 测量 | `inspected(precision=frame)` | 解码过就算看过（诚实记账，不许"偷偷测一段没看过的画面"） |
| `read_text` 读字 | `inspected(precision=frame)` | 单帧/帧集；不可读 → `failed(unavailable)`（FR-023） |
| `search_speech` 语音检索 | `indexed(source=speech)` | 转写不可用 → `failed(unavailable)`，**不得**返回空结果冒充"没有语音"（FR-024） |
| `revisit` 回看 | `inspected`（按新精度） | 受 `visited` 约束，`purpose` 必填（FR-025） |
| `ascend` 回粗 | 不改变分区 | 只改选路；若随后执行 `scan`，由 `scan` 落区（FR-026） |
| `review` 复核 | **不改变分区** | 复核只读既有证据，不接触视频（FR-052 独立上下文） |
| `answer` 作答 | 不改变分区 | 缺口由 §3.7 导出（FR-028） |

> 免费信号（帧差 / 运动统计 / 光流）属于 `execute` 内部实现，**不是第 13 个原语**（宪法 II 要求免费信号先跑）。两条与之配套的记账规矩：
>
> 1. **落索引，不落已看**：免费信号只把时段记进 `indexed`，绝不记 `inspected` —— 没有任何模型或人看过那些像素，记成"已看"就是虚报覆盖。
> 2. **可审计**：它产生的候选必须写进 `observation.payload.candidates`（含分数与理由）与 `method`，否则用户无法回答"它为什么选这段"；首轮零 token 动作另由 `free_signal_passed` + `free_signal_detail` 留痕（宪法 II / research R11）。

### 3.6 内部形态与外对形态

- **外对形态 = 四分区**（FR-038 契约，报告与 `answer.coverage` 都用它）。
- **内部校验形态 = 单一有序账本**：把四分区摊平成按 `t0` 排序、首尾相接、互不重叠的段，每段带 `partition`。这样 I1 从"算术求和相等"退化为**结构性质**（连续覆盖 + 无重叠），一次线性扫描即可断言，不必依赖浮点容差。
- **不双写**：账本由四分区派生，不落第二份数据；只在断言前后在内存里物化。

### 3.7 `answer.gaps` 如何由它导出（FR-038/039/040）

```text
gaps := sort(unknown ∪ failed, by t0)
        相邻且同 kind 的段合并
        每段带 kind ∈ {unknown, failed}
        kind=failed 必带 reason_code，并可由 i18n 生成 reason_zh / reason_en
```

三条硬规则：

1. **相等而非子集**：`gaps` 的并集必须**等于** `unknown ∪ failed`（I6）。体积过大时只允许**合并相邻区间**（并集不变），**不允许丢弃**——丢弃就是把 I6 变成"小于"，等于宣称比账本更大的覆盖。
2. **不得镜像到 `claims`**：缺口不是结论，`claims[]` 里不得出现"其余时段未看"这类把缺口写成结论的条目；缺口只在 `gaps[]`。
3. **`no_anomaly` 的准入**：`claims[].kind = no_anomaly` 时，`coverage.unknown` 与 `coverage.failed` 必须同时为空（FR-040；schema 用 `contains` + `maxItems: 0` 硬顶）。

---

## 4. 晋升与撤回

### 4.1 Finding → Event 的晋升门槛（FR-034）

三条**同时**成立才可写 `Event`，缺一即不得晋升：

| # | 门槛 | 判定字段 | 缺省后果 |
|---|---|---|---|
| P1 | 三态为**已确认** | `finding.status == confirmed` 且 `review.verdict == supported` | `suspected` / `unreviewed` / 已确认但**尚未复核**，一律不晋升（它们可以进正文，但不能进检索与跨勘查记忆） |
| P2 | **证据指针完整** | 每个 pointer 的 `observation_id` 在 `observations` 中存在（I2）、`t_start<t_end`、`source` 可解析、`time_base_version` 与当前一致 | 不晋升，写 `promotion_blockers += evidence_incomplete` |
| P3 | **版本戳齐备** | `index_version`、`criteria_ref{criteria_id,version}`、`prompt_ref{name,version}`、`pack_version`、`state_version` 全部非空且相互对应 | 不晋升，写 `promotion_blockers += version_missing` |

补充规则：

- 晋升**不是副作用**，是一次显式的、可审计的事件（写入 `agent_run_events` 的 `event.promoted`），带 `source_finding_ids`、`promoted_at`、`promoted_by`（`system` 或用户）。
- 同一 `finding` 重复晋升 → 幂等：命中相同 `source_finding_ids` + 相同版本戳则返回既有 `event_id`，不产生第二个事件。
- 晋升失败**不得**静默：`promotion_blockers` 必须出现在界面的"为什么这条没进记忆"里（双语，来自封闭枚举）。

### 4.2 版本戳字段

| 字段 | 谁写 | 失效后果 |
|---|---|---|
| `index_version` / `catalog_version` | 离线建库（本规格外） | 不匹配 → 不得晋升、不得复用记忆，覆盖标 `index_stale` |
| `criteria_ref {criteria_id, version}` | 场景包 / 判据资产（031 契约同形） | 不匹配 → 结论不得进正文，复核重跑 |
| `prompt_ref {name, version}` | 角色资产（FR-006） | 缺失 → **不得落库**（FR-006 原文） |
| `pack_version` | 场景包清单 | 不匹配 → 领域词表/阈值不同源，结论标 `context_mismatch` |
| `time_base_version` | 时间基准（FR-059 实测帧间隔表） | 不匹配 → 证据指针不得互指（D4），拒绝跨版本比对 |
| `state_version` | `merge` | 回滚锚点；`answer.state_version` 必须等于其依据的最后一步 |
| `event.version` | 晋升 / 重晋升 | 撤回后重新晋升必须递增，不复用旧号 |
| `answer_version` | T5 | 同一 `inv` 可多次作答（追问、复核后重出），只增不改 |

### 4.3 撤回传播（FR-035）

撤回 = 写 `event.retracted{at, by, why_zh, why_en}`（**不删除**），必须在**同一次事务/同一批**里传播到三处：

| 传播目标 | 动作 | 失败后果 |
|---|---|---|
| 检索 | `index_records` 该事件删除或写 tombstone；`index_outbox` 发 `event.retracted` 以触发重建 | 检索仍命中 → 违反 FR-035，必须在下一轮重建中恢复并记 `retraction_pending` |
| 报告 | 报告层（033）按 `event_state` 过滤；已生成报告标 `superseded_by_retraction` | 报告仍引用 → 撤回未完成，不得对外宣称已撤回 |
| 记忆复用 | 引用该事件的 `memory_summaries` 标 `stale`；下次召回跳过并写 `memory_reuse` 的 `dropped_retracted` | 复用已撤回结论 = 记忆投毒，**必须**计入不变量检查 |

不撤回的东西：证据（观测不删）、`falsified` 假设（否证依然成立）、`steps` 轨迹（审计需要）。

### 4.4 与 031 裁决契约的映射（两个三态不要混）

| 031 `verdict.state` | 本规格 `finding.status` | 说明 |
|---|---|---|
| `confirmed` | `confirmed` | **且**复核 `supported` 才可晋升（§4.1 P1） |
| `rejected` | **无对应状态** | 被否定的主张不落成 `finding`：打回循环（FR-050）或写成 `falsified` 假设 |
| `unreviewed` | `unreviewed` | 两者都是 7 值封闭集合但取值不同，**不合并**：031 的 `reason_code` 描述"这次裁决为什么没成"（truncated / timeout / empty / unparsable / insufficient_evidence / criteria_conflict / budget_exhausted），本文 §3.4 的 `failed.reason_code` 描述"这次取证为什么没成" |
| — | `suspected` | 仅本规格有：初始怀疑，或复核两次不过降级（FR-051）。**不得**写成 `verdict.state=suspected` |

判定为 `contradiction`（FR-010/042）时：`finding.conflict` 必须列出双方（测量侧原话 + 视觉侧原话 + 各自指针），保留 `rule=measurement_first` 标记但**不**据此删除任一方（宪法 I）。

---

## 5. 视图投影（FR-015）

### 5.1 投影字段与优先级

`state → prompt view` 是纯函数 `project(state, budget_tokens)`。**保留顺序**（从上到下，先保留）：

| 优先级 | 内容 | 投影形态 | 上限（默认） |
|---|---|---|---|
| 1 | `question` / `scope` / `role` / `status` | 原样 | 不变 |
| 2 | `findings`（结论 + 三态 + 冲突标记） | 逐条原样（**永不压缩**） | 12 条，超出按 `status`（confirmed > suspected > unreviewed）+ 时间近因 |
| 3 | `coverage` | **摘要四行**：四分区各自段数 + 秒数 + `accounted_s` | 固定 |
| 4 | `open_questions` | 原样（模型靠它决定下一步） | 全部 |
| 5 | `budget` | 四维余额 + `used_ratio` + `extension_locked` | 固定 |
| 6 | `observations` | **近因** 8 条（summary 保留原文，字段化数值全留） | 8 条 |
| 7 | `visited` | 折叠成计数 + 最近 5 条明细 | 5 条明细 |
| 8 | `falsified` | 折叠成计数 + 最近 3 条 | 3 条 |
| 9 | `steps` | 折叠成"共 N 步" + 最近 5 步（phase/op/decision） | 5 步 |

### 5.2 投影不是截断

| 截断（禁止） | 投影（要求） |
|---|---|
| 把第 9 条的观测砍掉半句 | 要么整条保留，要么**不选它**，并给出被省条数 |
| 让覆盖看起来更小 | 覆盖永远是**摘要 + 平账数**，缩的是段的展开粒度，不是秒数 |
| 把省略悄悄藏起来 | 必带 `projection` 元数据：`declared=true`、各段 `dropped` 计数、`est_tokens` |
| 丢掉结论 | 结论**永不被投影掉**（优先级 2）；只可能因数量上限被"选出 12 条"，其余计入 `projection.dropped.findings`（计数可见，恢复路径仍在 state 里） |
| 静默改语言 | 引文单语（`lang` 标记），平台文案双语；投影不改语言 |

**回答里的声明**：一旦 `projection.declared=true`，T5 产出的 `answer` 必须带 `projection` 段（见 [answer.schema.json](specs/032-analyst-agent-core/contracts/answer.schema.json)），否则视为"假装看过全部"，与 FR-015 冲突。

**为什么要它**：2 小时视频会有数百条观测（D1），`unknown` 才刚起步；没有投影层，要么撑爆上下文，要么被迫截断——后者就是静默说谎。

---

## 6. 校验规则汇总（数据约束，写 schema 用）

只抽 FR 中"属于数据形状"的 MUST；纯粹的行为时序类（如"必须由模型决定"）不在本表，另见 §2 与 spec。

| # | 对象.字段 | 约束 | 违反表现 | FR |
|---|---|---|---|---|
| V-01 | `state` 根 | 必含 `question` / `role` / `scope` / `observations` / `findings` / `falsified` / `coverage` / `visited` / `budget` 九项 | 拒绝落库 | FR-007 |
| V-02 | `role.sections` | 六段（role / environment / state / flow / toolkit / rules）全齐，各含 `_zh` 与 `_en` | 拒绝以该角色启动并报缺段 | FR-004 |
| V-03 | `role.tools[]` | 非空，且 ⊆ 12 原语；`toolkit` 段必须逐原语声明"能力/输入/成本量纲/不可做什么" | 角色无效 | FR-005 / FR-016 |
| V-04 | `action.op` | 封闭 12 值 | `tool_not_allowed` 拒一次并重试 | FR-016 |
| V-05 | `action.purpose` | 封闭 3 值 `explore` / `verify` / `fill_gap` | 拒绝（无法判重） | FR-013 / FR-025 |
| V-06 | `visited` 唯一性 | `(span.t0, span.t1, op)` 唯一，除非 `purpose=verify` | `already_looked` 拒绝 + 记步 | FR-013 |
| V-07 | `observation` | 无 `updated_at`/`revision` 字段；只有 `ts` | 出现即说明有 UPDATE 路径 | FR-031 |
| V-08 | `observation.cost` + `state.budget.used` | `Σ obs.cost ≈ budget.used`（±1%，各维度分别比） | I3 违反 → 回滚重试 → 终止 | FR-044 / FR-061 |
| V-09 | `observation.degraded` | 非空时 `degraded.reason_code` 必填，且 `coverage_delta.failed` 至少 1 段 | 失败被写成"未检出" | FR-043 |
| V-10 | `degraded.reason_code` | 封闭 7 值（§3.4） | 无法生成双语文案 | FR-043 / FR-064 |
| V-11 | `coverage` 四分区 | 四数组必填（可为空）；区间 `t0 < t1`、`0 ≤ t0`、`t1 ≤ duration_s` | 越界即视为账本损坏 | FR-038 |
| V-12 | `coverage.accounted_s` | 必须等于四分区秒数之和，且等于 `duration_s` | I1 违反 | FR-038 / FR-061 |
| V-13 | `coverage.inspected[].precision` | 封闭 3 值 `coarse` / `fine` / `frame`；`fps ≤ 60` | 精看成本不可复算 | FR-020 |
| V-14 | `coverage.indexed[].source` | 封闭 5 值（§3.1） | "仅索引"来源不可审计 | FR-017 |
| V-15 | `answer.claims[]` | 至少 1 条（含 `no_anomaly` / `premise_false` 情形） | 空答案 = 拒绝执行的产物 | FR-028 |
| V-16 | `answer.claims[].evidence[]` | 每条 ≥1 个完整指针（`observation_id` + `t_start` + `t_end` + `source` + `frame_range`） | 无证据结论进正文 | FR-028 / FR-041 / SC-005 |
| V-17 | `answer.claims[].status` | 封闭 3 值 `confirmed` / `suspected` / `unreviewed` | 状态词混用（031 的 `rejected` 不得出现） | FR-029 |
| V-18 | `answer.claims[].status=confirmed` | 必须同时有 `review.verdict=supported` 且 `review.attempts ≥ 1` | 未经复核的"已确认"进正文 | FR-049 / FR-050 |
| V-19 | `answer.claims[].kind=no_anomaly` | `coverage.unknown` 与 `coverage.failed` 必须同时为**空数组** | "未发现异常"覆盖非全片 | FR-040 / SC-003 |
| V-20 | `answer.gaps[]` | 必填；`coverage.unknown ∪ failed` 非空时 `minItems ≥ 1`；每段 `kind ∈ {unknown, failed}`；`kind=failed` 必带 `reason_code` + `reason_zh` + `reason_en`（文案由 i18n 从原因码生成，不由模型写） | 缺口被藏起来 / 无法解释失败 | FR-039 / FR-043 |
| V-21 | `answer.gaps` 集合相等 | `gaps` 并集 == `unknown ∪ failed`（跨字段，schema 不可表达 → `assert_invariants` I6） | 答案宣称比账本更大的覆盖 | FR-039 / FR-061 |
| V-22 | `answer.coverage` | 四分区 + `duration_s` + `accounted_s` 快照必带 | 报告层无法复核覆盖 | FR-072 |
| V-23 | `answer.corrections[]` | 每条含 `from_claim_ids[]`、`to_claim_id`、双语理由、`basis_evidence[] ≥1` | 改判无依据 | FR-032 / FR-072 |
| V-24 | `answer.role_id` + `answer.prompt_version` | 全部必填 | 结果不落库（FR-006 原文） | FR-006 |
| V-25 | `finding.evidence_pointers` | ≥1；每个指针的 `observation_id` ∈ `observations`（I2） | 结论引用不存在的证据 | FR-041 / FR-061 |
| V-26 | `finding.status` 与晋升 | `suspected` / `unreviewed` 不得写 `Event` | 疑似污染跨勘查记忆 | FR-034 |
| V-27 | `event.retracted` | 撤回置位后 `event_state=retracted`；不提供物理删除 | 撤回变删库，审计断链 | FR-035 |
| V-28 | `falsified[]` | 每条 ≥1 `evidence_ids`；数组只增不删（I5） | 否证无据 / 被静默丢弃 | FR-032 / FR-061 |
| V-29 | `budget.dims` | 四个维度全部必填（`tokens` / `wall_s` / `cpu_s` / `frames`），各含 `total` + `used`；`used ≥ 0`、`total ≥ 0`（`total=0` 表示"不限"仅当 `preset=unlimited`） | 缺维度 → 无法判断扩张增量 | FR-044 |
| V-30 | `budget.preset` | 封闭 4 值 `fast` / `standard` / `thorough` / `unlimited` | 预算来源不可解释 | FR-045 |
| V-31 | `budget.acknowledgement` | `preset=unlimited` 时**必填**，且含 `estimate` + `quota_snapshot` + `accepted_at` + `accepted_by` | 静默开启不限 | FR-045 / SC-015 |
| V-32 | `budget.expansions[]` | 每条含 `why_zh` + `why_en` + 四维 `delta` + `approval_source` + `at` | 加钱没有理由 | FR-047 / SC-008 |
| V-33 | `budget.stopped_by_budget=true` | 必须出现对应 `limitations_zh/en` 条目 | "因预算收尾"未写明 | FR-048 / SC-015 |
| V-34 | `review` 次数 | 单次勘查 `count(claims where status=confirmed) ≤ 5`（FR-049 上限；schema 无法做过滤计数 → 运行期断言） | 复核成本翻倍 | FR-049 |
| V-35 | `action.args`（`review`） | 只允许 `finding_id` + `evidence_ids`；`additionalProperties:false` 保证**无法**塞入推理链 | 复核被推理链污染 | FR-027 / FR-052 |
| V-36 | `action.args`（`focus`） | `fps` 或 `frames` 至少一个 | 固定帧数封顶（FR-020 禁止） | FR-020 |
| V-37 | `action.args`（`scan`） | 只接受 `span`，**不接受** `max_frames` / `window_limit` | 全片粗看被静默截断 | FR-019 |
| V-38 | `evidence_pointer.frame_range` | 整数、`start ≤ end`；与 `t_start/t_end` 同 `time_base_version` | 同一时刻指向不同帧 | FR-058 / FR-060 |
| V-39 | `progress_event` | 必含 `step` + `op` + `budget_used` + `coverage_delta` + `ts` | 进度不可订阅 | FR-054 |
| V-40 | 用户可见文案 | 角色名、拒绝原因、扩张理由、缺口说明、局限说明一律 `_zh` + `_en` 双份；**引文**（模型原话）例外，单语 + `lang` | 缺翻 | FR-064 / 宪法 IV |
| V-41 | `free_signal_passed` + `free_signal_detail` | `status ∈ {running, awaiting_extension, verifying, answered}` 时两者必填，且 `free_signal_passed=true`；`first_op ∈ {catalog, skim, measure, track}`（零 token 原语）；`coverage_ratio` 未达 1.0 必须在答案局限里声明 | 循环第一手就调视觉模型，成本归因失真 | 宪法 II / research R11 |

---

## 7. 迁移与落库

### 7.1 结论先行：一个原则、六张新表 + 一张只写投影

原则：**唯一可变状态的落库形态是"版本化快照"，不是一组可写的规范化表。** 把 `findings` / `visited` / `coverage` / `budget` 各自拆成可写表，等于把"一个可变对象"退化成"多个互相写的可变状态"（RUNTIME-MODEL §1 明确禁止），而且回滚（FR-061）会变成跨表事务。

因此：状态整体进快照表（`investigation_states`，采纳 plan.md Storage 里的"状态内嵌 JSON + 索引列"选项，等价覆盖 `coverage_snapshots` 的用途）；只有**跨勘查长期资产**（证据、结论、实体、事件）才单独成表。轨迹表 `investigation_steps` 是**只写投影**，永不被转移回读。

### 7.2 建议形态与既有表的关系

表名与 plan.md Storage 一致；标注为"扩展"的列均为可空加法。

| 数据 | 建议形态 | 关系 | 说明 |
|---|---|---|---|
| 勘查身份（`Investigation`） | 新建 `investigations`（`investigation_id`、`tenant_id`+`user_id`、`video_id`、`question_text`、`question_lang`、`role_id`、`prompt_version`、`scope_json`、`preset`、`media_version`、`catalog_version`、`created_at`） | **新建** | "问了什么"。租户隔离首列 `tenant_id`，与既有 `idx_*_owner` 约定一致 |
| 作业执行面（`Job`） | 新建 `investigation_jobs`（`job_id`、`investigation_id`、`status`、`idempotency_key`、`resume_count`、`rollback_count`、`last_consistent_version`、`cancel_requested_at`、`failure_reason`、`started_at`、`ended_at`） | **新建** | "跑到哪"。与身份分表：一次勘查可有多次续跑尝试（FR-055），身份不因重跑而变 |
| 状态快照（**唯一真值**） | 新建 `investigation_states`（`investigation_id`、`state_version`、`parent_version`、`state_json`、`accounted_s`、`duration_s`、`invariants_ok`、`created_at`；唯一键 `(investigation_id, state_version)`） | **新建** | 只追加；回滚 = 读 `parent_version`；`state_json` 10–20 KB（RUNTIME-MODEL §2 的量级估算）。覆盖四分区在 `state_json` 内，`accounted_s` / `duration_s` 提为列供平账查询 |
| 轨迹投影 | 新建 `investigation_steps`（`investigation_id`、`job_id`、`step_seq`、`phase`、`op`、`decision`、`rejection_code`、`cost_json`、`budget_after_json`、`coverage_after_json`、`created_at`） | **新建（只写投影）** | 供跨作业查询与运营报表（FR-063/072）。**不得回读进转移**：`visited` 去重与回滚锚点仍以 `state_json` 为准，否则立刻出现第二份真值（I4 会不可断言） |
| 观测（`Observation`） | `observations` + 新增 `investigation_id`、`op`、`purpose`、`frames_json`、`cost_json`、`budget_left_json`、`degraded_code`、`superseded_by`、`thought_ref`、`action_ref` | **复用 + 扩展** | 已有 `t_start/t_end`、`source_type/source_id`、`content_json`、`method_json`、`evidence_ref_json`，形状已对。`superseded_by` 承接回滚（FR-061）；`thought_ref`/`action_ref` 承接 plan 的 thought/action 留痕，但**只存引用不存提示词原文**（宪法 VIII） |
| 结论（`Finding`） | 新建 `findings`（`finding_id`、`investigation_id`、`statement_zh`+`statement_en`、`t_start/t_end`、`kind`、`status`、`revision`、`deleted_at`、`deleted_reason_zh/en`、`evidence_json`、`review_json`、`conflict_json`、`promotion_blockers_json`） | **新建** | **不与 `claims` 合并**：`claims` 是 011 跨 run 的断言层（状态含 `unverified`，由 `claim_evidence` 多对多挂观测），而 `finding` 是"可删可改 + 版本 + 晋升来源"，两者生命周期不同；合并会让 `claims` 承担两套语义 |
| 实体 / 轨迹（`Entity`） | 新建 `entities`（`entity_id`、`tenant_id`+`user_id`、`video_id`、`class`、`first_seen_s`、`track_json`、`track_version`、`consistency`、`appearance_zh/en`） | **新建** | 今天"实体根本没有表"（RUNTIME-MODEL §4）；research R3 明确否掉了"只加 events 表"的方案——没有实体表就只能每次重新认人 |
| 事件（`Event`） | 新建 `events`（`event_id`、`version`、`tenant_id`+`user_id`、`source_finding_ids_json`、`event_state`、`evidence_json`、`index_version`、`criteria_ref_json`、`prompt_ref_json`、`pack_version`、`retracted_json`、`created_at`） | **新建** | 今天事件只活在 `run_dir/events.json` 产物里（无版本戳、不可撤回、不可按租户过滤）；FR-034/035 要求可撤回与版本化，产物文件做不到。对应 plan 的 `memory/events.py` |
| 被否证假设（`Hypothesis`） | `negative_findings` + 新增 `subject_en`、`evidence_ids_json`、`investigation_id` | **复用 + 扩展** | 012 的负记忆语义正是"这段排除了什么"（`subject` + `method` + `coverage_json` + `index_version` + `reason`），与 FR-032 同构；`subject` 单语需补 `subject_en`（FR-064）。**不新建第四张记忆表** |
| 目录（`Catalog`）/ 分段 | `temporal_segments`（`level`/`parent_id`/`t_start/t_end`/`method`/`version`）+ `memory_summaries`（每镜一句 `content_zh/en`）+ `index_records`（版本） | **复用，不新建** | 目录由 012 的分层分段与索引承担；本规格只读并校验版本（FR-017/069） |
| 记忆压缩（FR-033） | `memory_summaries` + 新增 `event_id`、`state_version`；写入粒度从"一次运行一条整片字符串"改为**按事件/按结论** | **复用 + 语义改造** | FR-033 要求"重写记忆（合并已确认结论、折叠已确认观测）"，禁止仅截断；`event_id` 让撤回（FR-035）能定位到要作废的摘要 |
| 答案 | `reasoning_answer_snapshots`（`run_id`、`answer_version`、`answer_json`、`trace_json`） | **复用** | 已有"不可变答案 + 轨迹 + 版本"三件套；`run_id` 复用 `job_id` 列，避免双写 |
| 进度事件（FR-054） | `agent_run_events`（`run_id`、`seq`、`type`、`payload_json`） | **复用 + 扩展类型** | `run_id = job_id`。见 §7.4 的两个坑 |
| 幂等（FR-056） | `idempotency_keys` | **复用** | 请求体指纹 + 同键同体返回同一 `investigation_id` |
| 记忆召回（FR-037） | 既有 004 检索（`lexical_v1` → `rrf_fused_v2`，默认编码器 `google/embeddinggemma-2`） | **复用，不新建** | FR-037 明确禁止"仅词面重叠"：跨语言/改写提问必须走向量召回。本规格只规定**召回输入**（问题文本 + 三态过滤 + 版本校验），不新建索引表、不做离线建库 |
| 跨轮状态（FR-036） | 会话消息 `payload.agent`（既有 `memory.py` 的槽位约定） | **复用 + 扩展** | 只存**指针**（`investigation_id`、已看窗口摘要、未覆盖摘要），不复制账本 |

**迁移版本**：建议 `V22`（当前最高 `V21`），**纯加法**（新表 + 可空新列 + 新索引），无破坏性变更，符合 FR-065/066/068。

### 7.3 出范围：不新建离线建库表

本规格**不新建**任何离线证据基座的表：不做分镜表、不做镜头字幕表、不做实体抽取表、不做 ASR 转写表、不新建 `catalog_*`。目录缺失即按 FR-017 返回"未建档"、按 FR-069/070 走时长分流。这是范围边界（spec「范围与边界」表），也是"目录可缺失"这一假设的落点。

### 7.4 三个落地坑（来自本仓库既有经验）

1. **`agent_run_events` 有载荷白名单**：`run_events.SAFE_PAYLOAD_KEYS` 会把未列入的键**静默过滤**。新增 `investigation_id`、`op`、`purpose`、`budget_used`、`coverage_delta`、`accounted_s` 等必须同步进白名单，否则进度事件看起来"成功但没内容"。
2. **事件类型必须注册**：`run_events.EVENT_TYPES` 是封闭集合，用未注册的类型写事件会直接 500（024 踩过）。本规格需要新增至少：`investigation_accepted`、`step_recorded`、`coverage_updated`、`extension_requested`、`extension_decided`、`invariant_violated`、`rollback_applied`、`review_recorded`、`event.promoted`、`event.retracted`。
3. **SSE 只在显式 `Accept: text/event-stream` 时开流**：其它一律回 JSON 快照（2026-11-01 的既有修复）。`GET /api/investigations/{id}/events` 必须沿用同一分支，否则前端 `fetch` 的 `Accept: */*` 会拿到永不结束的流并卡死。

### 7.5 索引建议（只列必要项）

| 索引 | 目的 |
|---|---|
| `investigation_states(investigation_id, state_version)` 唯一 | 回滚定位 |
| `investigation_jobs(investigation_id, started_at DESC)` | 续跑历史与「重复计费 0 次」核对 |
| `investigation_jobs(tenant_id, user_id, idempotency_key)` 唯一 | 幂等命中（FR-056） |
| `investigation_steps(investigation_id, step_seq)` 唯一 | 轨迹回放与运营报表（只读） |
| `findings(investigation_id, status)` | 组稿与「为什么没晋升」 |
| `findings(tenant_id, user_id, deleted_at)` | 软删过滤 + 租户隔离 |
| `observations(tenant_id, user_id, investigation_id, t_start)` | 证据回放与 I2 校验（复用既有 `idx_observations_owner/video` 的前缀习惯） |
| `entities(tenant_id, user_id, video_id, class)` | 跨勘查认人 |
| `events(tenant_id, user_id, event_state)` | 检索/报告排除已撤回 |
| `events(tenant_id, user_id, index_version)` | 索引换代失效 |

所有新索引首列均为 `tenant_id`（必要时 `user_id`），与既有 `idx_*_owner` 约定一致（AGENTS.md 租户隔离硬约束）。
