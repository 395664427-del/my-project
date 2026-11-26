# Research: 开放问题自主探索（028）

**Date**: 2026-11-02 · **Input**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md)

> 目标：消解 plan Technical Context 里所有不确定项，并把 analyze 报告中的 CRITICAL 缺口
> 变成可执行决策（不是"以后再说"）。

---

## R1 开放问题判定放在哪里

**Decision**：确定性规则函数 `core._open_exploration(text, intent)`，先于意图模型生效，
与 `planning.is_metadata_question` 同一层（[core.py:605-629](../../src/panoptes/agent/core.py#L605-L629)）。

**Rationale**：
- 零 token、可单测、同输入同输出；判定错时能直接看代码改词表，不依赖模型随机性；
- 判定结果直接影响档位（A3→A2），必须可复现、可回放（宪法 IX「档位选择必须可解释可回放」）；
- 用例已覆盖正/负样本（[test_scene_plan.py:114-138](../../tests/unit/test_scene_plan.py#L114-L138)）。

**Alternatives considered**：
- 交给意图模型判 → 每次多一次模型调用，且失败/抖动会让同一问题时快时慢；
- 放进 `intent_rules.py` 词表 → 与"意图分类"耦合，`intent=analyze` 之外的开放问法（observe）会漏判。

## R2 降档到 A2 而不是新档位

**Decision**：`decision.level ∈ {A3, A4}` 且单视频、非显式报告时改写为 A2，
`reason_code=agent_explore`（[core.py:738-753](../../src/panoptes/agent/core.py#L738-L753)、[:1170](../../src/panoptes/agent/core.py#L1170)）。

**Rationale**：A2 已是「观察档」契约（`evidence_coverage` + `observed_windows` + `limitations`），
前端渲染、运行记录、契约测试全部现成；`routing.reason_code` 已有 `deep_reason` 通道，无需新字段。

**Alternatives considered**：新增 A5「探索档」→ 要同步 `LEVELS`、`routing.executed_for_level`、
前端映射与契约测试，收益仅是一个名字，风险大于收益。

## R3 工具顺序：提示词引导 + 运行时硬闸，而不是代码写死

**Decision**：规则 13 规定"先 `scan` 粗看、再 `dense_frames`/`zoom` 精看、≤3 次"，
真正的顺序由模型决定；预算由运行时硬闸（≤3 次/轮）兜底（[agent_runtime.py:261-298](../../src/panoptes/agent/agent_runtime.py#L261-L298)）。

**Rationale**：027 实测模型自选顺序优于写死（同一 42.58s 路口，模型先 `dense_frames` 后 `zoom`，
与启发式顺序不同且更快），说明"意图→窗口"应由模型判断；但**次数**必须由代码兜底，否则不可预算。

**Alternatives considered**：代码写死 `scan → motion_map → zoom` 流水线 → 变成确定性单次观察，
回到 024 之前的状态（无法"倒回去看另一段"）。

## R4 预算口径

**Decision**：`eyes_calls` 计数在单轮请求内，达 3 次即返回 `budget_exceeded`（含 `calls`），
并在 `agent_steps` 落一条失败步骤；单窗 ≤12 帧由 `eyes_tools` 钳制。

**Rationale**：宪法 V 要求预算断路器必须可见；integration 用例已断言第 4 次调用被拒且落库
（`tests/integration/test_evidence_budget.py`，见 [validation.md:48-57](./validation.md#L48-L57)）。

**Note**：spec FR-003 的"总取证 ≤3 次"应明确为"**每轮** ≤3 次"，跨轮不累计（追问会重置）。
该措辞差异进 spec 补条（与 G1/G2 同批）。

## R5 场景来源：复用缓存 probe，未探过走保守档

**Decision**：A2 取证环不强制调用 `probe_scene`；`agent_runtime` 读
`videos.media_meta_json.scene_probe` 缓存生成 `eyes_tools.scene_policy`，
未命中缓存时用保守档（允许工具最小集），并由模型自行决定是否调 `probe_scene`。

**Rationale**：场景探测本身是一次视觉调用（2–3 帧）；为观察问题再增加固定成本不划算，
且 026 已把 probe 做成可调工具。实测站厅 180s 的 trace 是模型自己先 `probe_scene` 再 `scan`。

**Alternatives considered**：A2 前强制 probe → 每次开放问题多 1 次视觉调用（约 +3–6 s），
且与 `scene_guard` "同一条视频只探一次"的缓存语义重复。

## R6 双语策略（G3）

**Decision**：本轮**不改** composer 的双语行为（改它会波及所有 A2 回答），但必须：
1. spec 增 FR「A2 回答双语完整」并标注当前为**已知技术债**；
2. 在 `answer.limitations` 增加机器可读标记（如 `single_language_source:<lang>`），
   让前端/审计能识别"这版回答只有一种语言"，而不是假装双语；
3. 修复另开 feature，登记在 `validation.md` 与 AGENTS 状态段。

**Rationale**：宪法 IV 是 NON-NEGOTIABLE，但静默违反不行、扩大 028 范围也不行——
宪法允许「与代码现状冲突时以宪法为准并登记技术债」，故取"显式标记 + 登记 + 另开修复"。

**Alternatives considered**：在 028 里顺手把 ReAct 回答翻成双语 → 每轮多一次翻译调用，
且属 025 路径的公共改动，回归面超出 028；否决。

## R7 回归门：gt_v2 不覆盖聊天提示词时的替代证据

**Decision**：规则 13 的改动**不跑** gt_v2（它测 P0–P6 事件召回，不经过聊天系统提示词），
替代证据为三件：
1. 025 窗口 GT `gt_20.json` 的取证环回归（`scripts/eval_evidence_loop.py`）；
2. 028 三问的真实网关记录（[validation.md:18-46](./validation.md#L18-L46)）；
3. 单测证明"开放问题不被误路由"（SC-004）与预算硬闸。

**Rationale**：宪法 VI 的意图是"变了的东西必须被回归覆盖"，不是"随便跑个表"。
把不适用的基准当合规证据，比不跑更糟（会制造假信心）。

**Follow-up**：三问的 `answer` + `tool_trace` 摘要应落盘为可重放夹具（tasks 增补），
否则"手工跑过一次"无法在下次改动时复用。
