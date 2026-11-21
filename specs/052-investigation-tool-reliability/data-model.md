# Data Model: 052 勘查工具链可靠性修复

**Date**: 2026-11-20 | **迁移槽**: 零新增（复用 V30/V31；无新表、无新列、无 041 schema 变更）

本 spec 的数据面影响只有**持久化枚举扩充**与**词表扩充**，全部为只增不删的向后兼容变更。

## 1. ReviewerIdentity.basis（持久化枚举：二值 → 三值）

写入位置：`investigation_evidence_edges` / `investigation_findings` 的复核记录（L5.1 落库路径）与 041 trace 的复核事件。

| 值 | 语义 | 变更 |
|---|---|---|
| `different_model` | 复核模型 ≠ 生产模型 | 不变 |
| `same_model_same_context` | 同模型且真正同上下文（复述，非复核） | 语义收窄：仅真同上下文时使用 |
| `same_model_isolated_context` | 同模型 + 隔离上下文 + 独立复核提示词 + 真实重看像素 | **新增**（R5） |

**校验规则**: 三处枚举登记同步（`session/independence.py`、`session/verify.py`、`eval/investigation/review.py`）；历史记录中的 `same_model_same_context` **不迁移**——其中同模型隔离复核的旧记录按当时口径解读（读侧宽容，不重写历史，宪法 XII）。

## 2. IndependenceAssessment.status（评估枚举扩充）

| 值 | 语义 | 变更 |
|---|---|---|
| `independent` | 存在独立证据维度（different_model / different_sensor / human_review / different_method） | 不变 |
| `isolated_review` | 同模型但隔离上下文 + 复核方法独立（原 reject `same_model` 的新归类） | **新增**（R5） |
| `rejected`（附 reason） | 同上下文复述 / 证据复用 / 输出复用等 | reason 枚举不变，`same_model` reason 不再由"同模型隔离复核"触发 |

**消费规则**: `review.py` `independent_ok = status ∈ {independent, isolated_review} or not require_independent`；`require_independent` 由 `EffortProfile.require_independent_review` 投影（medium=False / high=max=True），不再无条件 True。

## 3. EVENT_TERMS（词表扩充，非持久化）

`loop/question_facts.py` 开放探索事件词表追加 11 组 zh/en 同义词（见 spec FR-008）。校验规则：既有词零改动；zh/en 必须同批成对；判定语义不变（仍要求"事件词 ∩ 开放问法"双命中）。

## 4. 复核归一词表（_JUDGE_ALIASES 扩充，非持久化）

`roles/verifier.py` 追加映射：`verified/confirmed/yes/支持 → supported`；`不支持 → unsupported`；`partially supported/部分支持/无法判定/不能判定 → undecidable`（部分支持判 undecidable：三态无 partial 档，宁不确定，宪法 V）。未识别词仍返回 None → 该 aspect `undecidable`（不再整次作废）。

## 5. 轨迹载荷（不变式重申）

- 041 TraceEvent JSON Schema **冻结不动**（`EvidenceRefs.uniqueItems` 等约束原样）；净化发生在写入前的信封构造侧。
- `invocation-finished.payload.result.working_set` 不再携带 `coverage_cube`（整体剥离）；覆盖唯一权威 = `observed.coverage_delta` 增量 + 进程内 WorkingSet。
- `SessionStopStatus` / `StopDecision` 枚举与判定语义不变。

## 6. 实体关系图（本 spec 视角）

```text
TraceEvent(041, 冻结 schema)
  └─ observed.coverage_delta      ← 覆盖唯一权威（增量）
  └─ invocation-finished.result   ← 净化后载荷（无全量 cube）
EvidenceRecord ──produce──> ReviewerIdentity(basis ∈ 3 值)
  └─ IndependenceAssessment(status ∈ independent|isolated_review|rejected)
       └─ review.adjudicate → body_eligible → StopPolicy（语义不变）
```
