# Quickstart: 裁决契约验收

**Feature**: 031-adjudication-contract | **Date**: 2026-11-04

本文件只给**可验证的场景**，不给实现代码。每条都对应 spec.md 的 FR/SC，跑完即可判断
"这套契约是否真的成立"。

---

## 前置

```bash
cd /Users/jameswang/Desktop/AIVideoPlatform
.venv/bin/python -V          # 期望 3.11+
ruff check src tests         # 期望 All checks passed
```

真实网关场景需要凭证（不得打印、不得写入日志）：

```bash
export PANOPTES_MODEL_URL_ALLOWED_HOSTS=<网关域名>
```

---

## 场景 1 · 契约与解析（不需要网关）

```bash
.venv/bin/python -m pytest tests/unit/agent/test_verdict.py \
  tests/unit/test_verdict_criteria.py tests/unit/test_prompt_tiers.py -q
```

**期望**：全绿。重点看三条断言：

- `state=unreviewed` 时 `confirmed is None`，且 `confirmed is not False`；
- `truncated=True` 时即使原始文本含 `true`，也必须落 `unreviewed`；
- 判据缺反例时构造失败。

> 对应：FR-001/002/003、SC-002（结构侧）。

---

## 场景 2 · 故障注入（不需要网关）

```bash
.venv/bin/python -m pytest tests/integration/test_verdict_failures.py -q
```

注入五类故障，逐一检查界面/报告口径：

| 注入 | 期望状态 | 期望原因 | 禁止出现 |
|---|---|---|---|
| 网关超时 | 未复核 | `timeout` | "无异常" |
| 输出截断 | 未复核 | `truncated` | 采信半截 JSON |
| 空响应 | 未复核 | `empty` | "未见异常" |
| 纯文本无 JSON | 未复核 | `unparsable` | 计入已排除 |
| 正例+反例同命中 | 未复核 | `criteria_conflict` | 默认确认 |

> 对应：FR-003、FR-013、SC-002。

---

## 场景 3 · 同一候选两次不一致

```bash
.venv/bin/python -m pytest tests/integration/test_verdict_failures.py -q -k inconsistent
```

**期望**：`attempts` 长度为 2、`consistency=inconsistent`、`final_state=null`；展示层出现"不一致"标记。

> 对应：FR-014、SC-006。

---

## 场景 4 · 真实网关冒烟（需要凭证）

用既有铁路样本跑一次列车在场裁决，检查记录结构（不是检查准确率）：

```bash
.venv/bin/python -m pytest tests/integration -q -k "verdict and gateway" \
  --run-gateway   # 该标记由实现阶段提供，未提供时跳过
```

**期望**：每条记录的 `verdict` 块含 `state`、`parse_mode`、`evidence.checks`、`evidence.quote`、
`criteria_ref`、`prompt_ref`、`model`。

**不得**据此宣称"准确率提升"——样本里可能根本没有正例（实测两段铁路样本均为负例）。

> 对应：FR-004/009、SC-001。

---

## 场景 5 · 新增一种事件类型（SC-003 的验证方式）

1. 在场景包里声明一份判据（正例/反例/反事实，中英双语）；
2. 渲染提示词并接入一个消费方；
3. 统计改动范围。

**期望**：分析流程与报告结构 **0 行改动**；新增文件只有判据资产（+ 测试）。

**反例检查**：把反例整段删掉再提交，安装/加载必须失败并指出"缺少反例"。

> 对应：FR-005/006/011、SC-003、SC-007。

---

## 场景 6 · 报告可追溯

打开任意一份包含裁决结论的报告：

- 每条正文结论都能指到：判据编号、时间点/帧区间、模型原话；
- 缺原话的结论只出现在"已知局限"章节；
- 判据升级后再看旧报告，显示的是**当时的版本**。

> 对应：FR-004/009/012、SC-004。

---

## 验收口径提醒

本规格只保证 **"结论结构正确、失败可见、可追溯"**。以下三件事**不在**验收范围：

1. 准确率是否提升（需要 GT 标注集，`gt_v2` 目前没有列车在场标注）；
2. 两次调用结论是否一致（模型非确定性是常态，只要求"不一致可见"）；
3. 单卡并发路数（那是 `017` 的容量指标，不是本规格）。
