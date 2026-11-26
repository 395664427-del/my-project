# 医疗视频 × 球赛问题：461s 降级运行系统性诊断（2026-11-25）

> 对象运行：`inv_df8e3736671d60aa0c7975e7` / `run_6012e36686a048e014fa889b` / trace `trc_e350a4187ccbac550a7fe483`
> 素材：`v_c3cd8861ebb2b49e`（文件名 `fight.mp4`，实际内容为医疗内镜近景，15.0s / 1280×720 / 30fps）
> 问题：「这个球赛看台上有没有人在上下楼梯，分别在什么时间，男的女的长成什么样子」
> 会话/消息：`c_efe10d5a69ccc242` / `m_868386fc1161a3dc`；平台 `localhost:18898`
> 所有数字取自 `var/platform.db`（agent_run_events / investigation_findings / investigation_working_sets / messages / videos），不是估算。

---

## 0. 结论摘要

1. **实际耗时 461s**（15:26:38→15:34:16 +08），38 次模型调用，约 **80 万输入 token**——为一段 15 秒、且第一眼看就知道"不是球赛"的视频。
2. **模型在 ~30s 内就得到了正确结论**：首次全片 scan 后即识别为内镜画面；假设 `hyp_1`（"该视频不是球赛画面，而是胃镜/内镜检查录像；没有看台、楼梯、观众"）最终被 **9 条观察支持**，两个"其实是球赛"的替代假设均被证伪。
3. 但这个正确结论**从未变成可交付的直接答案**，被四层机制依次卡死：
   - **路由层**：问题被正确分类为 `T6=假前提核查`，但 043 会话路径**没有任何假前提门禁**消费它；T6 反而命中 `SEQUENCE_QUESTION_TYPES` → 走完整勘查。
   - **停止门**：`alternative_hypotheses_unresolved` 因**簿记细节**触发（被证伪假设的"对立面"是 supported 状态的主假设，而主假设没被写进 body claim 的 `alternative_hypothesis_ids`），正确结论无法结案。
   - **复核层**：部署只有 1 个模型档案，独立复核结构性不可用；关键 negative 命题（"素材是内镜画面，不能回答球赛问题"）被降级为 `unreviewed / body_eligible=0`，正文只能写"无法确认"。
   - **交付层**：主循环 360s 墙钟触顶 → `BudgetExceeded("timeout")` → `reply.ok=False` → 套上"本轮调查**没有完成取证**…原因码: timeout"降级模板——与"未查看 0 秒、报告已完整生成"的事实自相矛盾。
4. 用户看到的"无法确认 ×4 + timeout 补充说明"不是模型没看懂视频，而是**系统把一条已经成立的假前提结论，加工成了一份'取证失败'报告**。

---

## 1. 运行重建（时间线与账本）

### 1.1 阶段耗时

| 阶段 | 时间（+08） | 耗时 | 说明 |
|---|---|---|---|
| 会话受理 + 首轮模型 | 15:26:38–15:26:43 | ~5s | `turn_started`，effort=high（explicit），mode auto→analysis |
| `probe_scene` | 15:26:43–15:26:52 | 8.4s | 判定 `domain=other`（D），缓存进 `videos.media_meta_json.scene_probe` |
| 全片 scan 0–15s（24 帧接触表） | 15:26:44–15:27:12 | 28.3s / 2 次调用 | 问句已含"这是球赛吗？有没有看台/楼梯？" |
| dense_frames ×4（0–6 / 4–10 / 8–14 / 12–15） | ~15:27:22–15:27:58 | 并行，单调用 26.4–35.9s | **此时（~70s）场景已确认为内镜** |
| detect_window person 0–15s | 15:28:14 | 2.1s wall / 13s cpu | YOLOX 本地，21 帧，person=2（低置信噪声，见 §2.6） |
| read_frame_text ×2（t=1 / t=13） | 15:28:23 / 15:28:31 | 11.3s / 18.6s | 读出设备钟 10:48:57 / 10:49:07 |
| zoom ×4 | 15:28:49–15:29:01 | 工具 ~0s，**全部失败** | 2× `roi_required`（没给 ROI）→ 2× `roi_too_large`（给全幅 [0,0,1,1] 被拒）；白耗 2 个模型轮次 |
| 假设/命题/问题图簿记 ×13 | 15:29:18–15:30:01 | 每轮 ~10–20s 模型思考 | update_hypotheses×7、update_question_graph×2、propose_claim×4，零 token 工具但各吃一轮主循环 |
| motion_map 0–15s + dense 复查 ×3 | 15:30:31–15:31:13 | 0.8s + 并行 29–32.8s | 找"镜头切换"，复查 10.7–12.8 / 6.3–8.4 / 1.2–3.4s |
| 第二轮簿记 + 上下文折叠 | 15:31:26–15:32:37 | ~70s | seq131 折叠 36 条消息；seq132 `task_completion_rail allow_stop`（budget_ok=false, no_progress=true） |
| **主循环小计** | 15:26:38–15:32:37 | **~359s** | 19 次模型调用，524,358 in / 16,690 out；在 360s 墙钟上限处被 `BudgetExceeded("timeout")` 终止 |
| 证据驱动综合（synthesis） | 15:32:38–15:33:33 | **55.0s** | 1 次调用，1,353 in / **7,889 out**——用户看到的整份报告来自这里 |
| 内容复核（verifier_judge） | 15:33:33–15:34:15 | **105.5s** | 6 次调用，152,423 in / 4,988 out |
| 终态落库 | 15:34:16 | — | `status=partial`，`stop_status=partial` |

**合计 461s = 主循环 ~359s + 综合 55s + 复核 105s。** "400 多秒"里只有约 160s 花在"看视频"的有效视觉调用上（且其中 4 个 dense 窗口是并行的），其余是主循环逐轮思考、簿记轮次、以及预算触顶后仍照常执行的收尾综合与复核。

### 1.2 预算账本（routing.budget，041 ledger `bl_d483eb4e7799a39596f6dadd`）

| 维度 | 限额 | 实际 | 备注 |
|---|---|---|---|
| wall_s | **360** | **447.05**（remaining −87.05） | 限额来自 `effort.py` high/short=(64,18,360)；账本 wall 是各条目求和（并行重复计、主循环思考计 0，T015 已知缺口），真实墙钟 461s |
| model_calls | 64 | 38 | 主循环 19 + 视觉 9 + OCR 2 + probe 1 + 综合 1 + 复核 6 |
| input_tokens | 无上限 | ≈800,094 | 主循环 524,358 + 复核 152,423 + 视觉 ~119,100 + OCR 2,860 + 综合 1,353 |
| decoded_frames | — | 146 | 回答 watched_frames=144 |
| stopped_by_budget | — | **true** | balance_state=closed |

停止原因码（routing.reason_codes）：
`alternative_hypotheses_unresolved`、`budget_limit_reached`、`independent_review_unavailable`、`no_progress_stop`。
终态 `terminal_reason.code = alternative_hypotheses_unresolved`（证据引用 hyp_1…hyp_4）。

### 1.3 覆盖与答案状态（message payload）

- 证据覆盖：**细看 15s/7 段，仅索引 15s/1 段，未查看 0s/0 段**——覆盖率 100%。
- `answer.stop_status=partial`，`execution_degraded=1`，`evidence_status=insufficient`，`self_reviewed_only=0`。
- `review_provenance.mode=self_reviewed_same_model`，layers_passed=[formal, content, reasoning]，independent_endorsement=false。
- 6 条命题（r2）：5 条"无法确认"类 `suspected / body_eligible=1`；**唯一能当直接答案的 negative 命题（p1："现有素材是医疗内镜近距离画面…不能回答该球赛问题"）`unreviewed / body_eligible=0`**，correction 原因："The same model or context is not independent; use a different method, model, sensor…"。
- limitations 同时包含"本轮调查**没有完成取证**…原因码: timeout"与"结论已通过内容复核…"——两条互相矛盾的用户可见声明。

---

## 2. 逐层根因

### 2.1 路由层：T6 假前提被识别，但没有任何下游消费它

- NLU 正确判型：`routing.signals.question_type=T6`，而 T6 的定义就是 **"假前提核查 / False-premise check"**（`src/panoptes/agent/reasoning/models.py:34`）。
- 但 `src/panoptes/agent/routing.py:18` 把 T6 放进 `SEQUENCE_QUESTION_TYPES`，`:155-156` 命中 `question_type_needs_sequence` → 需要完整时序勘查。**假前提题型被当成"需要更多证据的题"，而不是"需要先验证前提的题"。**
- 043 统一会话路径（`agent/session/`）** grep 不到任何 `T6 / premise / presupposition` 处理**。旧 ReasoningController 里完整的假前提机制——`reasoning/premise.py`（预设映射到场景本体，映射不上标 `unsupported_presupposition`）、`reasoning/interpreter.py:51`（coverage.sufficient 时才允许 `premise_status=refuted`）、`reasoning/answer_gate.py`、`compose.py:154-159`（"该预设不成立：…"直答模板）——随 043 fail-closed 一起**退出了生效路径**。`core.py:608` 仍保留 `premise_status==refuted` 的记忆写回，但会话答案里根本没有 `interpretation` 字段。
- `scene_probe` 在上传时已缓存 `domain=other`，但它只服务 A3 场景包门禁（`scene_guard`），**不参与"问题场景 vs 视频场景"匹配**。"医疗内镜 × 球赛看台"这种显式错配没有任何 cheap check。
- 结果：一个本可以 1–2 次调用、<30s 直答"前提不成立"的问题，进入了 360s/64 调用的完整勘查预算。

### 2.2 执行层：结论早已成立，循环却停不下来

- 首次 scan（~30s）+ 4 个 dense 窗口（~70s）后，模型已确认内镜场景；`hyp_1` 于 15:29:38 建立并最终获 9 条观察支持，`hyp_2/hyp_4`（"贴错标签的球赛/采样漏检"）均被证伪。
- 此后 ~290s 里循环在做：
  1. **13 次零 token 簿记工具**（hypotheses/question_graph/claim），每次都要一轮主循环模型思考（10–20s/轮）——这是停止门要求的"证据图完整性"成本；
  2. **4 次 zoom 全部失败**：先 `roi_required`（模型没给 ROI），再 `roi_too_large`（模型给全幅 bbox 被拒）。工具契约把模型逼进两轮无效重试，最后放弃 zoom 改用 dense_frames 全幅重问（`eyes.py` 的 ROI 硬约束，无"全幅精看"降级出口）；
  3. motion_map 找"切换点" + 3 个 dense 复查——为证伪"极短插入镜头漏检"假设，属于合理取证，但发生在结论已成立之后；
  4. 上下文逐轮膨胀：19 轮共 524k 输入 token（均 ~27.6k/轮），seq131 才折叠 36 条消息。
- 视觉调用本身不慢（单窗口 26–36s，4 窗口并行有效），**慢的是串行主循环轮次 × 每轮远端推理**，与 050 的实测结论一致；本轮没有并行取证收益损失，损失在"为不可回答的问题持续凑证据"。

### 2.3 停止门：正确假设被簿记细节判为"未解决"

`session/stop.py:805-848` 的逻辑：

- `_OPEN_HYPOTHESIS_STATES={proposed,active,undetermined}`（:58）——`supported/falsified` 不算 open，这一支没问题；
- 但对每条假设，检查其 `alternative_hypothesis_ids`：对立假设若不是 `falsified/withdrawn`，就**必须出现在 body claim 的 `alternative_hypothesis_ids` 里**，否则记 `alternative_hypotheses_unresolved`。
- 本轮：`hyp_2`（falsified）的对立面是 `hyp_1`（**supported**，非 falsified/withdrawn），而所有 claim 的 `alternative_hypothesis_ids=[]` → 触发；`hyp_4→hyp_3` 同理。终态证据引用恰为 hyp_1…hyp_4 这一对对偶。
- 即：**模型把"错误替代假设"证伪了，但系统要求"正确主假设"也要被正文命题显式列为替代解释**；propose_claim 没写这个字段，停止门就永远差一步。`hypothesis_set.status` 也停留在 `open`。
- 叠加 `budget_limit_reached`（wall 360 触顶）与 `no_progress_stop`，终态 `partial`。这不是"证据不够"，是**结案条件与命题簿记契约脱节**。

### 2.4 复核层：单档案部署 → 关键命题不可进正文

- 全库只有 1 个模型档案 `mp_mc_de55532291332706`（火山方舟；fast=deepseek-v4.1-flash / strong=glm-5.3-flash；本轮实际模型 `MiniMax-M3.1-Flash`），主循环、视觉、OCR、综合、复核、场景探测**全部走它**。
- verifier 6 次调用通过 formal/content/reasoning 三层，但独立层判 `self_reviewed_same_model` → negative 命题 p1 被 correction 降级 `unreviewed / body_eligible=0`。
- 后果链：**唯一能直答"这是医疗视频，球赛问题前提不成立"的命题被禁止作为已验证结论进入正文**；能进正文的 5 条全是"无法确认"。正文于是呈现为 4 个"无法确认"，而把场景错配写成"无法确认"的附属理由。
- 对照：同日篮球视频（真实球赛素材）那轮，停止原因只有 `independent_review_unavailable` 时走 `self_reviewed_only` 豁免（`core.py:1570-1576`），`execution_degraded=0 / evidence_status=sufficient`，拿到了直接答案。医疗轮因为多了 budget/no_progress/alternative_hypotheses 三个原因码，**豁免条件 `reason_codes ⊆ {independent_review_unavailable}` 不满足**，同样的单档案复核却导致降级。

### 2.5 交付层：timeout 模板覆盖了"已完成取证"的事实

- 墙钟执行：`harness/budget.py:53` `check_deadline()` 抛 `BudgetExceeded("timeout")` → `harness/runtime.py:740-746` 返回 `ok=False, reason="timeout"`。
- 051 T019 的证据驱动综合（`session/runtime.py:4237-4290` 触发判定 + `:4400-4530` 执行）**正确地**把已采集观察综合成了完整报告（55s，7,889 out）——报告本身是本轮真实证据的部分交付。
- 但 `reply.ok` 仍是 False：
  - `core.py:3611` `degraded=not reply.ok` → `core.py:806-815` 无条件追加"本轮调查**没有完成取证**：未能产出可用的取证结果…原因码: timeout"；
  - `core.py:1603-1628`：`budget_limit_reached ∈ operational_failure_codes` → `resource_truncated=True` → `visual_coverage_clean=False` → **即使未查看 0 秒，`evidence_status` 仍判 `insufficient`**；
  - 综合提示词把触发原因 `timeout` 直接写进系统消息（"综合触发原因：`timeout`"），模型据此在"覆盖范围与局限"里写出"本次任务因 timeout 仅留下已有窗口摘要"——与覆盖率 100% 矛盾。
- 于是用户看到三份互相打架的声明：①完整报告+复核通过；②没有完成取证/timeout；③未查看 0 秒。**"直接回答没有生成"的观感，正是这层降级模板 + 命题降权共同制造的**：答案文本存在，但被系统自己标注为"不可用的取证残片"。
- 同族失败佐证：同日 14:32 篮球轮的中间答案（`m_bd77a2d88462bce2`）`## 核心结论` 小节**为空**，正文泄漏"[仅思考无正文]"等思考碎片——与 probe 套件 `lead_empty / promise_as_answer` 门禁针对的缺陷同类。

### 2.6 证据质量旁支：COCO 检测器在医疗画面上输出噪声

- 证据帧卡片：tv 0.35 / parking meter 0.28 / wine glass 0.46 / tv 0.34 / person 0.25（YOLOX COCO 6 类兜底权重）。内镜画面上的这些标签全是域外误检；`person=2` 无位置/动作/身份关联。
- 报告对此的诚实处理是对的（"不能把该计数对应为看台上的男性和女性"），但**低置信域外检测仍被渲染成"关键证据帧 BBOX 标注"**，观感上像系统把医疗画面认成了电视/酒杯。016 已有 `detector_unverified` 降级先例（非卫星检测器标 partial），医疗/other 场景未套用。

---

## 3. "直接答案"到底卡在哪（一条链）

```
T6 假前提识别正确
  → 会话路径无前提门禁（§2.1）          ⇒ 进入完整勘查
  → 30–70s 内场景确认、hyp_1 成立        ⇒ 正确结论已存在
  → zoom 契约失败 + 13 轮簿记 + 复查     ⇒ 烧掉剩余预算（§2.2）
  → 停止门要求替代解释进正文簿记         ⇒ alternative_hypotheses_unresolved（§2.3）
  → 360s 触顶 BudgetExceeded("timeout")  ⇒ reply.ok=False
  → 单档案独立复核不可用                 ⇒ p1 命题 body_eligible=0（§2.4）
  → 降级模板 + evidence_status=insufficient ⇒ "没有完成取证/无法确认"（§2.5）
```

直接答案（"这是医疗内镜录像，不是球赛；看台/楼梯/观众不存在，问题前提不成立"）在 hyp_1 里已经成立，
但**没有任何一条路径把它变成 body-eligible 的已验证命题并据此结案**。

---

## 4. 修复建议（按优先级）

### P0-1 假前提/场景错配早期门禁（收益最大：461s → 预期 <40s）
- 在 `InvestigationSession` 入口消费 `question_type=T6` + `scene_probe` + 问题场景词（球赛/看台/楼梯…）：
  首轮 scan 后若"问题场景 ∉ 视频场景"且置信充分，走**前提 refute 直答分支**——复用 `reasoning/premise.py` / `compose.py:154-159` 的现成双语模板（"该预设不成立：…"），1–2 次调用结案，不进假设/命题簿记循环。
- 或等价地：在 question graph 里允许 `premise_refuted` 终态节点，使停止门可以按"前提不成立"结案（而不是按"槽位未填满=insufficient"）。
- 验收：本例复跑应 <40s、直答"素材为医疗内镜，问题前提不成立"，probe 门禁 `lead_empty/promise_as_answer` 通过。

### P0-2 停止门簿记契约修复
- `stop.py:830-848`：对立假设已 `falsified` 时，其"对立面主假设"为 `supported` 应视为已解决（证伪关系是对称的）；或要求 `propose_claim` 自动把关联假设写入 `alternative_hypothesis_ids`，并在 `hypothesis_set` 全终态时把 set.status 置 `resolved`。
- 验收：本例假设集（2 supported + 2 falsified）应能结案，不再产生 `alternative_hypotheses_unresolved`。

### P1-1 降级语义与事实对齐
- 区分"**预算触顶但取证完整**"与"**取证失败**"：synthesis 成功 + 覆盖完整（unseen=0）时，不得输出"没有完成取证/未能产出可用的取证结果"；原因码用 `budget_limit_reached`（真实）而非泛化 `timeout`。
- `core.py:1603-1628`：`resource_truncated` 不应一票否决 `visual_coverage_clean`；覆盖完整时至少给 `partial_verified` 口径（051 L3.1 已有该状态）。
- 综合提示词不应把内部触发码 `timeout` 暴露给模型写进正文；limitations 与 coverage 必须一致性校验（同批双语）。

### P1-2 预算口径
- 墙钟预算应**包含或预留**收尾综合+复核配额（本轮 360s 触顶后又花 160s，用户感知 461s）；或在触顶时按剩余配额裁剪复核层数。
- 修 T015 账本缺口：主循环 `wall_s=0` 入账、并行窗口 wall 重复求和，导致 ledger 447s ≠ 真实 461s，预算判定与审计都失真。

### P2-1 zoom 工具契约
- `roi_required / roi_too_large` 连续失败时给确定性降级（全幅 dense 精看或自动中心 ROI），避免模型用 2 轮主循环试错；工具描述里明示"全幅请用 dense_frames"。

### P2-2 独立复核可用性
- 配置第二模型档案供 verifier 使用（profile 已有 fast/strong 双模型位，但实际解析到同一模型）；若结构性不可用，扩展 `self_reviewed_only` 豁免到"预算触顶+覆盖完整"情形，而不是让单档案部署永远差一个原因码。

### P2-3 检测器域守卫
- `scene_probe ∈ {other, medical…}` 时对 COCO 检测输出套 `detector_unverified`（016 先例）：低置信域外标签不进"关键证据帧"卡片，或显式标注"域外检测器，标签不可信"。

---

## 5. 口径与边界

- 本诊断是**单次运行的取证重建**，数字来自 041 账本与消息载荷；账本 wall 存在已知记账缺口（T015），真实墙钟以 `elapsed_ms=461104` 与事件时间戳为准。
- 不构成准确率/召回率结论；"模型 30s 内识别场景"依据是工具问句与假设建立时间，不是独立 GT。
- 修复建议落地后应走 `panoptes-probe` 套件回归（同素材同问句，验 `lead_empty / promise_as_answer / degraded / timeout` 门禁与耗时），并补一条"假前提素材"固定探针。
- 同日另两次运行（11:14 / 14:23，`basketball.mp4` 82.5s 真实球赛素材）作为对照：篮球轮拿到了直接答案（`evidence_status=sufficient`），但 14:32 中间轮出现空核心结论+思考碎片泄漏，属同族交付缺陷，建议一并纳入回归。