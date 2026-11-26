# Implementation Plan: 裁决契约（三态结论 / 可证伪判据 / 输出分档）

**Branch**: `031-adjudication-contract` | **Date**: 2026-11-04 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `/specs/031-adjudication-contract/spec.md`

## Summary

把"模型对证据的判断"从各场景自己写的提示词与解析，收敛成平台契约：**三态结论**（确认/否决/未复核）、**可证伪判据**（正例+反例+反事实，由场景包声明）、**输出分档**（初筛/裁决/叙事）、**可追溯**（判据编号+时间点+原话+版本）。

技术路径不是新建一套系统，而是**给已存在的三个模块补规格、补缺口**：

- 已落地：`agent/verdict.py`（三态契约与解析）、`prompts/criteria.py`（判据渲染）、`PromptTemplate.tier`（分档）、`scenario/packs/train_verdict.py`（第一个消费方）。
- 待补齐：判据双语（FR-010）、包契约字段与安装期校验（FR-011）、历史版本不覆盖（FR-012）、正反例冲突（FR-013）、裁决不一致保留（FR-014）、版本进报告（FR-009）。

**关键约束**：不新增外部依赖；不改 `004`/`017`/`029` 的既有边界；判据内容只允许放 `scenario/packs/`（宪法 VII）。

## Technical Context

**Language/Version**: Python >= 3.11（本机运行 3.13.9）

**Primary Dependencies**: 无新增依赖。复用 `pydantic>=2.6`（契约模型）、既有 `panoptes.agent` / `panoptes.prompts` / `panoptes.scenario.packs` 模块

**Storage**: 不新增表。裁决记录随事件 JSON 内嵌字段（`verdict` 块 + `criteria_version` / `prompt_version`）；历史版本靠内嵌版本号保留，不回溯重算

**Testing**: pytest（`tests/unit`、`tests/contract`、`tests/integration`）；故障注入用于 SC-002

**Target Platform**: Linux 服务器 + 边缘盒子（离线可运行，不依赖云 API）

**Project Type**: 单仓库 Python 库 + CLI + Web 服务（既有结构）

**Performance Goals**: 初筛档单次输出长度 ≤ 裁决档的 1/3（SC-005）；三态解析为纯本地计算，零模型调用

**Constraints**: 判据必须中英双语；判据内容不得进入平台层；外部包仍只允许声明式内容；`unreviewed` 不得进入"已排除"统计

**Scale/Scope**: 现有 6 个内置提示词、1 个判据消费方（列车在场）；本规格目标把消费方扩到 2–3 个（新增 1 个真实事件类型作为 SC-003 验证）

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| 原则 | 判定 | 依据 |
|---|---|---|
| **I 证据链优先** | ✅ PASS | FR-004 要求每条结论带判据编号 + 可见特征原话 + 时间点，比现有"一句 note"更强；缺原话的结论只能进"已知局限" |
| **II 免费信号先行** | ✅ PASS | 本规格不触碰 L0/L4；裁决只在免费信号给出候选之后发生 |
| **III 分层模型** | ✅ PASS | 裁决属**语义层**，只输出判断与理由，不产出数值；测量结论仍以 L4 为准（FR 未授权模型输出测量值） |
| **IV 双语完备** | ⚠️ 条件通过 | 现行 `train_verdict` 判据只有中文，FR-010 要求补齐英文；若不补，本规格视为未完成（不得以"模型只看中文"为由豁免） |
| **V 诚实降级** | ✅ PASS | 这是本规格的核心：未复核 ≠ 否决，截断/超时/空响应/解析失败各有独立原因 |
| **VI 对照组与回归** | ✅ PASS（有条件） | 结构正确性用故障注入 + 契约测试证明；**不承诺准确率提升**——没有 GT 的话不得宣称"降误报" |
| **VII 场景包边界** | ✅ PASS | 判据内容全部在 `scenario/packs/`；平台侧渲染器与解析器经测试断言零领域词 |
| **VIII 凭证与密钥纪律** | ✅ PASS | 裁决记录不含凭证；`raw` 截断保留 ≤400 字符 |
| **IX 不以档位拒绝任务** | ✅ PASS | 分档只影响输出形态与成本，不构成拒绝理由；任何档位都可执行 |

**门禁结论**：无阻塞项。唯一条件项是 Principle IV（判据双语），在任务分解中列为 P1 必做。

## Post-Design Constitution Re-check

Phase 1 设计产出（data-model + 3 份 JSON Schema + quickstart）完成后逐条复核：

| 原则 | 复核结论 |
|---|---|
| **IV 双语** | 条件项已消解：`criteria.schema.json` 把 `text_zh/text_en`、`question_zh/en`、`yes/no_zh/en`、`quote_hint_zh/en` 全部设为必填，缺英文在 schema 层即失败，不依赖人工自觉 |
| **VII 场景包边界** | 判据以数据形式存在（`criteria.schema.json`），渲染器保持零领域词；设计未把任何行业词写进平台层 |
| **I 证据链** | `verdict-record.schema.json` 把 `evidence` 设为必填对象；`evidence_complete=false` 的记录由使用方排除出正文（quickstart 场景 6 验证） |
| **V 诚实降级** | `allOf` 条件：`state=unreviewed` 时 `reason_code` 必填且为封闭枚举；`confirmed/rejected` 时 `reason_code` 必须为 null，语义不可混淆 |
| **VI 回归纪律** | quickstart 明确"不验收准确率"，只验收结构与失败可见性；避免无 GT 时夸大 |

**结论**：无新增违反项，Phase 1 设计通过。

## Project Structure

### Documentation (this feature)

```text
specs/031-adjudication-contract/
├── plan.md              # 本文件
├── research.md          # Phase 0：7 个设计决策
├── data-model.md        # Phase 1：实体与校验规则
├── quickstart.md        # Phase 1：可执行验证场景
├── contracts/
│   ├── verdict-record.schema.json   # 裁决记录
│   ├── criteria.schema.json         # 判据集（场景包资产）
│   └── pack-verdict.schema.json     # 包契约中的 verdict 块（与 029 对接）
└── tasks.md             # Phase 2（/speckit-tasks 生成，本命令不创建）
```

### Source Code (repository root)

```text
src/panoptes/
├── agent/
│   ├── verdict.py               # 已有：三态契约与解析（FR-001~004, 013, 014）
│   └── zone_adjudication.py     # 已有：第一个消费方（列车在场）
├── prompts/
│   ├── criteria.py              # 已有：判据渲染（FR-005~007）
│   └── registry.py              # 已有：PromptTemplate.tier（FR-008）
├── scenario/packs/
│   └── train_verdict.py         # 已有：判据资产（FR-006）
├── packs/
│   └── contract.py              # 待改：PackManifestV2 增 verdict 块（FR-011）
└── i18n/                        # 待改：未复核原因与结论标签双语（FR-010）

tests/
├── unit/agent/test_verdict.py           # 已有：解析矩阵
├── unit/test_verdict_criteria.py        # 已有：判据完整性
├── unit/test_prompt_tiers.py            # 已有：分档 lint
├── contract/test_verdict_contract.py    # 新增：三态/证据/版本字段契约
└── integration/test_verdict_failures.py # 新增：故障注入（超时/截断/空/冲突/不一致）
```

**Structure Decision**: 沿用单仓库既有分层（`agent/` 执行面、`prompts/` 提示词资产、`scenario/packs/` 领域资产、`packs/` 扩展契约），不新增子项目、不新增服务。

## Complexity Tracking

> 无宪法违反项，本节留空。

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| — | — | — |
