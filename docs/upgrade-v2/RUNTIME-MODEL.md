# 运行时模型 · 让勘查员"在脑子里跑起来"

> 配套：[`AGENT-V2-BLUEPRINT.md`](./AGENT-V2-BLUEPRINT.md)
> 目的：把蓝图里的七层压成**一个对象 + 五个转移**，做到两件事——
> ① 人可以逐步推演；② 代码可以逐步断言。

---

## 1. 为什么它能"在脑子里跑"

大多数 agent 架构图画得漂亮但推不动，是因为它们有**多个互相写的可变状态**：记忆在 A 处写、预算在 B 处改、覆盖在 C 处算，你在脑子里模拟三步就丢了。

这个架构的约束是：

> **只有一个可变对象 `InvestigationState`。其它一切都是纯函数或端口。**
>
> **每次循环只发生五件事**：决定 → 执行 → 并入 → 判定 → 作答。

`observe` 是唯一的 I/O。`decide / check / answer` 都是纯函数（同样的 state 必然给同样的结论）。`merge` 是唯一写状态的地方。

这条约束带来的直接好处：**你可以在每一步之后问"现在的 state 长什么样"，而答案只有一处。** 这就是"能推演"的定义。

```
                    question / role / scope
                              │
                              ▼
         ┌────────────────────────────────────────┐
         │          InvestigationState            │
         │  证据(只增) · 结论(可删) · 覆盖 · 预算     │
         └────────────────────────────────────────┘
              ▲            │             │
      merge(T3)│     decide(T1)    check(T4)
              │            │             │
         ┌────┴────┐  ┌────▼─────┐  ┌────▼──────┐
         │ observation│ │ action   │  │ 四态判定   │
         │  结果    │  │{op,args, │  │ sufficient│
         └────▲────┘  │ why,exp} │  │ insuff.   │
              │       └────┬─────┘  │ contradict│
              │            │        │ premise×  │
              │       execute(T2)    └────┬──────┘
              │            │              │ sufficient
              │            ▼              ▼
              │      ┌──────────┐   ┌───────────┐
              └──────┤ 5 个端口  │   │ answer(T5)│──▶ 结论+证据+缺口+纠正
                     │ catalog  │   └───────────┘
                     │ vision   │
                     │ measure  │   ← 任何一个端口可以是 Null
                     │ memory   │      系统仍然正确，只是答案更小
                     │ model    │
                     └──────────┘
```

---

## 2. 唯一的状态：长什么样、多大

```python
@dataclass
class InvestigationState:
    # ── 身份（T2 级，一次勘查内不变）─────────────────────
    role: Role                    # investigator / examiner / verifier / …
    question: Question            # 原句 + 分解出的子问题[]
    scope: Scope                  # video_id, t0, t1, duration

    # ── 证据（T3 级，只增，永不修改）─────────────────────
    observations: list[Obs]       # id, tool, span, frames[], payload, cost, ts
    entities: dict[str, Track]    # entity_id → 轨迹（只增）
    pointers: list[Hit]           # 指向 L0 的字幕/ASR/OCR 命中

    # ── 结论（可删、可改、可重推）────────────────────────
    findings: list[Finding]       # claim, t, evidence_ids[], conf, status
    falsified: list[Hypothesis]   # 只增：留着"别再推一遍"
    open_q: list[SubQ]            # 还没回答的子问题

    # ── 反说谎装置 ──────────────────────────────────────
    coverage: Coverage            # 四个互斥集合：inspected / indexed / unknown / failed
                                  # 四者之和恒等于 duration（见 §6）

    # ── 反空转装置 ──────────────────────────────────────
    visited: list[Visited]        # (span, tool, purpose) 全部执行过的动作

    # ── 预算（一等公民，不是包装器）──────────────────────
    budget: Budget                # {tokens, wall_s, cpu_s, frames} × {total, used}

    # ── 审计 ────────────────────────────────────────────
    steps: list[Trace]            # 每步：thought/action/cost/budget_after
```

**规模估算（20 分钟视频，一次完整勘查）**：20 条 observation × ~250B + 40 条 visited × 60B + 10 条 finding × 200B + 目录摘要 ≈ **10–20 KB**。

**这 10–20 KB 就是可以整段塞进提示词的东西。** 不需要向量库、不需要检索记忆——状态本身就是记忆。这是"能推演"的物理基础：**状态小到可以整体看**。

> 今天的对话循环没有这个东西。它只有一段被截断到 6000 字的对话历史（`harness/context.py:16-17`）。所以模型无法"读账再动手"。

---

## 3. 五个转移，各自是纯的

| 转移 | 签名 | 纯？ | 说明 |
|---|---|---|---|
| **T1 decide** | `state → Action \| Finish` | ✅ | 模型调用。输出 `{op, args, why, expect, cost_hint}`。可用工具集由 role 决定 |
| **T2 execute** | `Action → Observation` | ❌ | **唯一的 I/O**。五个端口在这里被调用。失败一律返回 `Obs(degraded=reason)`，不抛异常（沿用 `eyes.run` 的家规） |
| **T3 merge** | `(state, Obs) → state` | ✅（除持久化副作用） | 唯一写状态的地方。含：追加证据、更新覆盖、记账预算、必要时触发压缩/翻转结论 |
| **T4 check** | `state → {sufficient, insufficient(where), contradiction(ids), premise_false(what)}` | ✅ | 复用现有 `assess.py` + `premise.py` 的语义，扩成四态 |
| **T5 answer** | `state → Answer` | ✅ | 证据闸门 + 生成 `{claims[], evidence[], gaps[], corrections[]}` |

**T1 的三个约束**（写在提示词里，也校验在代码里）：

1. `op` 必须在 `role.tools` 白名单内，否则回 `tool_not_allowed` 并重试一次；
2. `(span, tool)` 若已在 `visited` 且 `purpose != "verify"`，直接拒绝，回 `already_looked`；
3. 返回体里**永远带** `budget_left` 和 `coverage_delta`——模型据此规划。

---

## 4. 三个时钟（这是今天最大的架构错误）

同一个系统在三个时间尺度上循环，今天的代码把它们搅在一起了。

| 时钟 | 周期 | 循环体 | 谁的属性 |
|---|---|---|---|
| **T1 动作级** | 秒 | 决定 → 执行 → 并入 | `decide/execute/merge` |
| **T2 勘查级** | 分钟 | many T1 → 压缩 → 复核 → 作答 | `findings/visited/falsified/预算` |
| **T3 素材级** | 一生 | 入库 → 建档 → N 次勘查 → 记忆累积 | `catalog/entities/events` |

今天的错位：

- **预算属于 T2，却在 T1 里检查**（`agent_runtime.py:277` 那个 `>= 3`）；
- **记忆属于 T3，却在 T2 结束时写成一个整片字符串**（`controller.py:1076-1107`）；
- **实体属于 T3，却根本没有表**。

v2 的规矩：**每个字段只属于一个时钟，跨越时钟的写入必须是一次显式的"晋升"**（observation → event，track → entity）。晋升是可审计的事件，不是副作用。

---

## 5. 一条设计公理：证据不朽，结论可弃

> **只持久化证据与它的来源；所有结论都可以从头再推一遍。**

这条公理一次解决三个难题：

1. **记忆压缩**：可以放心删结论（省 token），因为证据还在，删了能重推。
2. **复核可行**：verifier 只读证据就能独立判断，不需要相信推理链。
3. **可审计**：任何结论都能追问"你是从哪条证据推出来的"，答案是指针，不是叙事。

反过来，今天的设计是"持久化结论（整片字符串），证据散落成文件"——**恰好是反的**。

---

## 6. 覆盖地图：反说谎的唯一装置

```python
Coverage:
    inspected: [(t0,t1, 精度)]   # 我真的看过画面
    indexed:   [(t0,t1, 来源)]   # 我只读过字幕/目录，没看画面
    unknown:   [(t0,t1)]         # 我什么都没做
    failed:    [(t0,t1, 原因)]   # 我试过，工具失败
```

**不变量**：`inspected ∪ indexed ∪ unknown ∪ failed == [0, duration]`，四者互斥，且每次 merge 后仍然成立。

这条不变量就是"诚实"的形式化：
- 答案里的 `gaps` **必须**等于 `unknown ∪ failed`；
- 说"没有发生事故"**必须**要求 `unknown == ∅`；
- 只说"疑似"时，`indexed` 可以非空，但必须在答案里注明"仅索引，未看画面"。

今天的 `coverage.scope=window_only` 是这个东西的雏形（`eyes_tools.py:228-237`），但它只是**单次调用**的声明，没有全片账本。

---

## 7. 走一遍：20 分钟视频，用户只说"有没有值得看的事"

下面每一步都打印 state 的关键字段。这就是"在脑子里跑"的样子——你可以在任意一行停下来，检查不变量。

```
初始   duration=1200s
       coverage: inspected=∅  indexed=∅  unknown=[0,1200]
       budget: tokens 200k / wall 300s / cpu 120s / frames 400
       findings=∅  visited=∅  open_q=[Q1]

① T4  check → insufficient（没有任何证据，Q1 未分解）
   T1  decide → catalog()                                    cost≈0

② T2  execute catalog → 94 个镜头 + 每镜一句 + 37 个实体
③ T3  merge   coverage.indexed = 94 spans（全片被"索引"，但没"看"）
              findings += 5 个可疑镜头（来自目录里的运动/人群/静止线索）
              open_q  := {Q1a 12:41 人群聚集, Q1b 03:10 车辆急停, Q1c 17:55 静止物}
              budget.used ≈ 0 token，wall 2s

④ T4  check → insufficient(where=三个候选都只有一句字幕)
   T1  decide → skim(0, 1200, "倒地/碰撞/人群聚集")           cost≈0
⑤ T2  execute → 3 个候选窗口（带分数与理由）
⑥ T3  merge   visited += 3 spans；open_q 收敛到 2 个高分的
              budget.used ≈ 0

⑦ T1  decide → focus(761, 767, fps=8)   【12:41–12:47】
⑧ T2  execute → 49 帧 + 视觉观察："一个人躺在地上，周围 3 人站着"
⑨ T3  merge   obs#O1；coverage.inspected += [761,767]
              visited += (761,767,focus)；budget 61k→ 已用 9k

⑩ T4  check → contradiction(字幕说"人群聚集"，画面说"一人倒地")
              insufficient(where=看不到倒地瞬间)
⑪ T1  decide → track(E12)                                  cost≈0
⑫ T2  execute → 该实体 12:32 站立、12:41 倒地；同一 track_id
⑬ T3  merge   entities[E12] = 轨迹（**T3 级晋升**，跨勘查复用）

⑭ T1  decide → measure(759, 764)                           cost≈0（CPU）
⑮ T2  execute → gap=0.0px @12:41.6，但 validity=invalid
                 （两条轨迹落在同一物体上）
⑯ T3  merge   obs#O2；**判定与视觉口径冲突成立**

⑰ T4  check → contradiction（测量无效 vs 视觉"倒地"）
              insufficient(where=因果不明：自己倒还是被撞)
⑱ T1  decide → ascend(shot#41 的父窗口)      ← **今天完全不存在的一步**
⑲ T2  execute → 退回 12:30–13:00 重新粗看
⑳ T3  merge   coverage.inspected += [750,780]（粗）
              revisit_reason="ascend:因果不明"

㉑ T1  decide → focus(758,762, fps=12)  【12:38–12:42】
㉒ T2  execute → 12:39.2 有一辆车经过，未被遮挡
㉓ T3  merge   obs#O3；open_q 剩下"是否接触"

㉔ T1  decide → ask_verifier(claim="12:41 一人倒地", evidence=[O1,O2,O3])
㉕ T2  execute → **insufficient**："看不到倒地瞬间，只看到已倒地"
㉖ T1  decide → revisit(761.6) + dense_frames(fps=12)        ← 受 visited 约束，
                 purpose="verify" 才被允许
㉗ T3  merge   obs#O4（40 帧，12:41.4 接触、12:41.6 倒地）

㉘ T1  decide → ask_verifier(…, evidence=[O1,O2,O3,O4])
㉙ T2  execute → **supported**（附原话"右前方一人膝关节着地"）

㉚ T4  check → sufficient for Q1a；Q1b/Q1c 仍未看
    budget.used = 78%  → 未到 80%，可继续；若到 80% 必须二选一

㉛ T5  answer →
    claims:
      1. 12:41.6 一人倒地，伴随车辆经过；接触证据为测量无效 + 视觉两轮一致
      2. 疑似（未定性）：是否车辆接触，测量 validity=invalid，不得判碰撞
      3. 03:10 / 17:55 两个候选未细看（已索引，未看画面）
    evidence: [O1 帧 761–767, O2 测量 gap=0 invalid, O4 帧 12:41.4–12:41.6, 原话×2]
    gaps: unknown = [0,180] [190,750] [780,1075] …（逐段列出）
    corrections: 1 次 —— 第 ⑰ 步推翻第 ⑨ 步的"自己倒地"，改判"疑似接触"
    budget_used: 62k tokens / 5 次视觉 / 1 次复核重试 / 3.5 分钟
```

**在这条链上，你可以随时停下来问四件事，而答案都在 state 里**：

- 它现在"看过"多少？→ `coverage`
- 它"试过"什么？→ `visited`
- 它"排除了"什么？→ `falsified`
- 它还"欠"什么？→ `open_q`

**这就是"像人一样认真"的可执行定义**：不是看得多，是这四本账随时可查。

---

## 8. 五条失败分支，以及它们各自改写哪个字段

架构是否可靠，主要看失败时它写什么。

| 失败 | 触发 | state 变化 | 用户看到 |
|---|---|---|---|
| **预算到 80%** | `budget.used_ratio ≥ 0.8` | T1 只允许两个动作：`finish_with_gaps` 或 `request_extension(why)` | 要么答案带缺口，要么"我需要再看 2 个窗口，因为…"（可拒绝） |
| **重复看同一段** | `(span,tool) ∈ visited` 且 purpose≠verify | 拒绝执行 + `steps += already_looked` | 轨迹里能看到"第 5 步被拒：同区间已看过" |
| **工具失败** | 端口返回 unavailable | `coverage.failed += span`；`obs.degraded=reason` | "12:41–12:47 取证失败（网关超时），该段结论不成立" |
| **前提为假** | T4 → `premise_false` | `falsified += premise`；`open_q` 改写 | "这段画面里没有红绿灯，'闯红灯'的问题不适用；我改为回答…" |
| **复核两次不过** | verifier 连续 2 次 `unsupported` | `finding.status = "suspected"`；`limitations += 复核未通过` | "两次复核均未通过，只能作为疑似线索" |

**这五条里没有一条会静默产出"没有异常"。** 这就是 §5 那三类边界的工程落点：**允许它答不了，不允许它假装答了。**

---

## 9. 六条不变量（可以在代码里一条测试断言完）

如果这六条在每次 `merge` 之后都成立，这个系统就是自洽的——**不需要真跑就能验证**。

| # | 不变量 | 一句话 |
|---|---|---|
| I1 | `Σ coverage 四个集合 == duration`，且互斥 | 账本不漏时间 |
| I2 | 每个 `finding.evidence_ids ⊆ observations.id` | 结论不能引用不存在的证据 |
| I3 | `budget.used == Σ obs.cost`（±容差） | 花的钱和记的账对得上 |
| I4 | 每个已执行的 `(span,tool)` 都在 `visited` 里 | 不存在"偷偷看了一眼" |
| I5 | 每条 `falsified` 都指向至少一条 obs | 删结论必须有理由 |
| I6 | `answer.gaps == coverage.unknown ∪ failed` | 答案不能宣称比账本更大的覆盖 |

> 这六条用一个 `assert_invariants(state)` 挂在 `merge` 末尾，**开发期每步都跑**。它比任何架构评审都更能阻止系统长歪。

---

## 10. 五个端口 = 五个可以"先空着"的洞

这是能"先跑起来再加料"的关键：每个端口都有 Null 实现（沿用仓库家规 `NullVision` / `NullMemory`，`ports.py:180-210`）。

| 端口 | 今天 | Null 时的行为 | 有实现时 |
|---|---|---|---|
| `CatalogPort` | **无** | `catalog()` 返回"未建档"，T4 退回单纯视觉勘查 | 94 镜头 + 字幕 + 实体 |
| `VisionPort` | `eyes.py` 已有（需参数化帧数） | — | focus/zoom/dense/scan |
| `MeasurePort` | **假实现**（bbox_gap） | `measure()` 返回 unavailable，答案只能"疑似" | `perception.engine` 真测量 |
| `MemoryPort` | 整片字符串 | 只读本次 state | events/entities 跨勘查 |
| `ModelPort` | fast/strong 两档 | — | fast / mid / flagship 三档 |

**结论：五个端口里今天只有 1.5 个是好的，但循环本身可以今天就跑**——只是答案会小、会更多"看不清"。

而**变小且诚实**，恰恰是我们要的方向。

---

## 11. 落地：三天做出"行走骨架"

不写新功能，只把机器搭起来：

```bash
panoptes investigate --video var/demo/xxx.mp4 \
  --question "有没有值得看的事" \
  --trace-json var/runs/walk.jsonl --print-state
```

`--print-state` 每一步打一行 state 快照（就是 §7 那个格式）。然后：

- **Day 1**：写 `loop/`（state + 五个转移 + 六条不变量），端口全 Null，只接 `VisionPort`（现有 `eyes`）。
- **Day 2**：跑 3 段视频，看 trace。**不追求答对**，只看六条不变量是否每步成立、失败分支是否都留痕。
- **Day 3**：接第一个真端口（`MeasurePort` → `perception.engine`），看答案是否从"疑似"变成"有数"。

三天之后你会知道两件事：**这台机器转不转得动**，以及**换掉哪个端口最值钱**。

之后是两条独立推进的线，它们在端口处汇合，不需要大爆炸：

```
轨道 A（自顶向下）  034 循环 + 033 身份  ──┐
                                          ├─→ 在 5 个端口处汇合
轨道 B（自底向上）  032 索引 + 035 工具 + 036 记忆 ──┘
```

---

## 12. 这个模型改变了什么判断

跑完这一遍，我对蓝图的三个地方要改口：

1. **036 记忆不该排在最后。** 因为公理是"证据不朽、结论可弃"，`entities`（T3 级）必须在**第一次**勘查就写入，否则第二次勘查还要重新认人。它的优先级应该提前到和 034 同时。
2. **033 身份可以更轻。** 因为行为的正确性已经由 state 的五元组（role/tools/stop/contract/tier）承载，提示词只是它的**文本投影**。所以身份层不需要一次做完六个角色——先做 investigator + verifier 两个，其余用 `Role` 默认值占位。
3. **037 评测要更早。** 六条不变量本身就是评测的一部分（自洽性），它可以在第一天就进 CI，不需要等 gt_v4。

---

## 13. 一句话记住这个架构

> **一个账本（state），五步循环（decide/execute/merge/check/answer），
> 五个可空的端口，六条随时可断言的不变量。
> 证据不朽，结论可弃，覆盖必须平账。**

如果只能记一句：**"它说的每句话，都能在 state 里找到一个指针。"**
