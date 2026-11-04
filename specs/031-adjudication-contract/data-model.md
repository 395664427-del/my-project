# Phase 1 Data Model: 裁决契约

**Feature**: 031-adjudication-contract | **Date**: 2026-11-04

实体只描述"记录什么、约束什么"，不规定存储形态（本规格不新增表，见 plan.md Storage）。

---

## 1. Criterion（判据条目）

一条可核对的事实描述。

| 字段 | 类型 | 约束 | 对应需求 |
|---|---|---|---|
| `code` | string | 必填；`P1..Pn` 或 `N1..Nn`；同一判据集内唯一 | FR-005 |
| `kind` | enum | `positive` \| `negative` | FR-005 |
| `text_zh` | string | 必填，非空 | FR-010 |
| `text_en` | string | 必填，非空 | FR-010 |

**校验**：`code` 重复 → 判据集无效；任一语言为空 → 判据集无效（不得机器翻译兜底）。

---

## 2. VerdictCriteria（判据集）

一组判据 + 一个反事实问题，属于某场景包。

| 字段 | 类型 | 约束 | 对应需求 |
|---|---|---|---|
| `criteria_id` | string | 必填，稳定标识（如 `rail.train_presence`） | FR-009 |
| `version` | string | 必填，语义化版本（如 `2.0`） | FR-009 |
| `subject_zh` / `subject_en` | string | 必填，非空 | FR-010 |
| `field` | string | 必填，判定字段名（解析用） | FR-001 |
| `positive` | Criterion[] | **≥ 1 条** | FR-005 |
| `negative` | Criterion[] | **≥ 1 条**；为空即判据不完整 | FR-005 |
| `counterfactual.question_zh/en` | string | 必填，必须是一个**可回答是/否**的问句 | FR-005/007 |
| `counterfactual.yes_zh/en` | string | 必填：答案为"是"时怎么处理 | FR-005 |
| `counterfactual.no_zh/en` | string | 必填：答案为"否"时怎么处理 | FR-005 |
| `quote_hint_zh/en` | string | 必填：要求模型写出的可见特征 | FR-004 |
| `tier` | enum | `gate` \| `verdict` \| `narrative` | FR-008 |

**校验（安装期与加载期同一套，FR-011）**：
1. `positive` 或 `negative` 为空 → 拒绝，错误指出缺哪一段；
2. `counterfactual.question` 不是问句（不含疑问标记或语义上不可回答是/否）→ 警告并拒绝（避免退化成开放问句）；
3. 任一 `text_zh`/`text_en` 为空 → 拒绝；
4. `tier=gate` 且判据要求结构化解释 → 拒绝（与 FR-008 一致）。

---

## 3. Verdict（一次裁决记录）

| 字段 | 类型 | 约束 | 对应需求 |
|---|---|---|---|
| `state` | enum | `confirmed` \| `rejected` \| `unreviewed`，**仅三值** | FR-001 |
| `reason_code` | enum \| null | `state=unreviewed` 时**必填**；否则必须为 null | FR-003 |
| `parse_mode` | enum | `json` \| `bare` \| `substring` \| `none` | FR-001 |
| `evidence.quote` | string | 可见特征原话；缺失则 `evidence_complete=false` | FR-004 |
| `evidence.checks` | map<string,bool> | 命中的正例编号 → 是否满足 | FR-004 |
| `evidence.negative_hit` | string \| null | 命中的反例编号 | FR-004 |
| `evidence.counterfactual_answer` | string | 反事实问题的回答 | FR-004 |
| `confidence` | enum | `high` \| `medium` \| `low`（模型未给则空） | — |
| `criteria_ref` | `{criteria_id, version}` | 必填 | FR-009/FR-012 |
| `prompt_ref` | `{name, version}` | 必填 | FR-009/FR-012 |
| `model` | string | 实际使用的模型标识 | FR-009 |
| `at` | timestamp | 产生时间 | FR-012 |
| `raw_excerpt` | string | 原文摘要，**≤ 400 字符** | 宪法 VIII |

**reason_code 封闭集合（FR-003）**：

| 值 | 触发条件 |
|---|---|
| `truncated` | 输出被截断（半截内容不作数） |
| `timeout` | 网关/模型超时 |
| `empty` | 空响应 |
| `unparsable` | 有内容但无法解析出判定 |
| `insufficient_evidence` | 模型明确回答"证据不足"（null） |
| `criteria_conflict` | 正例与反例同时命中（FR-013） |
| `budget_exhausted` | 预算耗尽未完成裁决 |

---

## 4. VerdictRecord（记录层，含多次尝试）

FR-014 要求"不一致不得只留最后一次"，因此记录与单次裁决分离。

| 字段 | 类型 | 约束 | 对应需求 |
|---|---|---|---|
| `attempts` | Verdict[] | 至少 1 条；按时间排序 | FR-014 |
| `consistency` | enum | `single` \| `consistent` \| `inconsistent` | FR-014 |
| `evidence_complete` | bool | 由 `attempts` 是否有 quote 推导 | FR-004 |
| `final_state` | enum \| null | 仅 `consistent` 时有值；`inconsistent` 时为 null（不替人决定） | FR-014 |

**规则**：
- 多次尝试结论相同 → `consistency=consistent`，`final_state` 取该结论；
- 结论不同 → `consistency=inconsistent`，`final_state=null`，展示层必须标"不一致"；
- 报告正文只允许引用 `final_state` 非空且 `evidence_complete=true` 的记录。

---

## 5. PromptTier（输出档位）

| 值 | 输出要求 | 典型用途 |
|---|---|---|
| `gate` | 一个判定（尽量一个 token），**不得**要求结构化解释 | 全片初筛、场景门禁 |
| `verdict` | 结构化判定 + 依据字段 | 事件复核 |
| `narrative` | 允许长文，把一段过程读完整 | 连续性校验 |

**约束**：`tier` 只影响输出形态，不改变模型路由（见 research R6）。

---

## 状态迁移

```text
模型输出
  ├─ 截断 ──────────────────────────────► unreviewed(truncated)
  ├─ 超时 / 空 ─────────────────────────► unreviewed(timeout | empty)
  ├─ 解析不出 ──────────────────────────► unreviewed(unparsable)
  ├─ 明确 null ─────────────────────────► unreviewed(insufficient_evidence)
  ├─ 判定 true 且未命中反例 ─────────────► confirmed
  ├─ 判定 false 或 命中反例 ─────────────► rejected
  └─ 判定 true 但命中反例 ───────────────► unreviewed(criteria_conflict)

记录层
  attempts=1 ──────────────────────────► consistency=single
  attempts≥2 且结论一致 ────────────────► consistency=consistent → final_state=结论
  attempts≥2 且结论不同 ────────────────► consistency=inconsistent → final_state=null
```

---

## 与现有实现的差异映射

| 现有 | 目标 | 迁移动作 |
|---|---|---|
| `Verdict.how`（单字段，混合解析来源与失败原因） | 拆成 `parse_mode` + `reason_code` | 破坏性小：解析器按状态填两字段；旧记录按 `how` 兜底读取 |
| `model_quote`（≤300 字符） | `evidence.quote` + `raw_excerpt`（≤400） | 保留 `model_quote` 作为兼容别名 |
| `TRAIN_PROMPT_VERSION` 常量 | `prompt_ref` 进每条记录 | 渲染时把版本一起传出 |
| 无 | `criteria_ref` | 判据集带 id/version，渲染时注入 |
| 无 | `VerdictRecord.attempts` | 同一候选多次裁决时追加，不覆盖 |
