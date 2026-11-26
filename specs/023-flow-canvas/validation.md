# Validation: 技能包流程画布（023）

**Date**: 2026-11-01 · **Env**: 本机平台 + 真实模型网关

## 1. 已落地

| 任务 | 状态 | 说明 |
|---|---|---|
| T001 图投影 | ✅ | `agent/recipes/graph.py`：拓扑分层 `depth`、节点/边/meta |
| T002 租户覆盖 | ✅ | `var/recipe_overrides/<tenant>/<recipe>.json`；损坏回退并报告 |
| T003 补丁器 | ✅ | `rename/set/add/remove/reorder`，整体校验，绝不半应用 |
| T004–T006 API | ✅ | `GET /api/recipes`、`GET/POST /api/recipes/{id}/graph[/apply|/ask]`、`DELETE .../override` |
| T007 前端 | ✅ | `web/flow.html` + `views/flow.js` + `flow.css`（SVG 分层图 + 属性面板 + NL 改流程） |
| T008 单测 | ✅ | `tests/unit/test_recipe_flow.py` 10 条 |
| T009 实测 | ✅ | 见下 |

全部内置 Recipe 均可渲染：6 个 recipe，节点数=步骤数、边数=依赖数（单测断言）。

## 2. 实测（真实接口 + 真模型）

### 2.1 看图

`GET /api/recipes/traffic.deep_anomaly.v1/graph` →
`{node_count:6, edge_count:5, max_depth:5}`；前端竖排渲染（层数 ≥4 自动竖排，避免横向被切）。

截图：`docs/general-video-agent/shots-demo/11-flow-canvas.png`

### 2.2 自然语言改流程

**指令**：「把最后的报告步骤改名成"出报告"，并标成需要人工确认」

模型产出的补丁（原文）：

```json
{"ops":[{"op":"rename","step_id":"report","label":"出报告"},
        {"op":"set","step_id":"report","field":"checkpoint","value":true}],
 "summary":"将报告步骤改名为“出报告”并设为需要人工确认"}
```

diff 预览：

```
report 人工确认：False → True
report 标题：report.compose → 出报告
```

**应用后**再读图：`overridden: true`，`report` 节点 `label=出报告, checkpoint=true` ✅

### 2.3 非法补丁必须被拒

- 删除被依赖的步骤 → `PatchError: step_in_use`（单测）
- 新增步骤依赖不存在 → `missing_dependency`（单测）
- 改不可编辑字段/未知 op → 422（单测）
- 覆盖文件损坏 → 回退内置并返回 `invalid:<原因>`（单测）

## 3. 边界（未做）

1. **不做拖拽自由布局**：位置由分层算法决定（保 DAG 语义）；拖拽需要位置持久化，留 v2；
2. **不做版本/回滚**：只有"覆盖 / 恢复内置"两态；
3. **不改执行语义**：补丁只改结构（步骤、依赖、条件、checkpoint），不改 `use` 的实现；
4. **多人协同未做**：覆盖按租户一份。
