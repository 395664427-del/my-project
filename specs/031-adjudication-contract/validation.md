# Validation：031 裁决契约（2026-11-04）

> 只记录**可核对的证据**。没有 GT 的准确率结论一律不写。

## 1. 结构与失败可见性

| 检查 | 结果 |
|---|---|
| 契约 schema（3 份） | `Draft202012Validator.check_schema` 通过；`TRAIN_CRITERIA.to_dict()` 与 `criteria.schema.json` 校验一致 |
| 6 类故障注入（超时/截断/空/无法解析/显式 null/判据冲突） | 全部落 `unreviewed`，原因各不相同，`confirmed is None`（不是 `False`） |
| 多次裁决不一致 | `attempts` 两条都保留，`consistency=inconsistent`，`final_state=null` |
| 报告口径 | 确认/否决/未复核分开统计；未复核带原因；缺原话进「已知局限」 |

## 2. SC-005（初筛输出 ≤ 裁决档 1/3）——真实网关实测

- 模型：`deepseek-v4.1-flash`，铁路样本 3 帧（11.6s / 14.5s / 16.5s），同一帧分别用 gate 与 verdict 提示词。
- 结果：

| 档位 | 次数 | 平均输出字符 | 实际输出样例 |
|---|---|---|---|
| gate | 3 | **5.0** | `false` |
| verdict | 3 | **192.3** | `{"train_present": false, "checks": {...}, "quote": ...}` |

**gate / verdict = 0.026 ≤ 0.333 → SC-005 通过（余量 12.8×）。**

## 3. 真实网关记录结构

铁路样本 t=12.8s 一次裁决，记录包含：

```
state=rejected, parse_mode=json, reason_code=None
criteria_ref={criteria_id: rail.train_presence, version: 2.0}
prompt_ref={name: rail.train_presence, version: 2.0}, tier=verdict
evidence={quote: "轨道上可见行人，无长条车体", checks:{P1:false,P2:false,P3:false}, negative_hit:N4}
```

## 4. 全量回归（2026-11-04）

- `ruff check src tests`：通过。
- `pytest tests/unit tests/contract tests/integration`：**1711 用例 / 3 失败 / 7 跳过**（1719s）。
- 失败分类：
  1. `test_player_package::schema_on_disk_matches_model` —— 存量漂移，已重新生成 schema，**已修复**。
  2. `test_perception_pipeline::motorcycle...` —— **真实断言失败**（正样本判成 `near_miss`，非环境问题），与 031 无关，待单独排查。
  3. `test_reasoning_workbench::browser_e2e` —— 本机缺 Playwright 浏览器（`~/Library/Caches` 被沙箱禁止写入），环境问题。

## 5. 未验证 / 不做声明

- **不宣称降误报**：没有"列车在场"的 GT 标注集。
- 判据冲突、预算耗尽等路径只有构造用例，没有真实网关样本。
- 历史版本读取（`Verdict.from_dict`）只有单测，未在真实报告中回放验证。
