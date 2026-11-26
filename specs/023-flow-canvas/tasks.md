# Tasks: 技能包流程画布（023）

- [x] T001 `agent/recipes/graph.py`：Recipe → `{nodes, edges, depth}`（拓扑分层）
- [x] T002 `agent/recipes/overrides.py`：读/写/合并租户覆盖 + 校验 + 损坏回退
- [x] T003 `agent/recipes/patch.py`：`ops` 应用器（rename/set/add/remove/reorder）+ DAG 校验
- [x] T004 `GET /api/recipes`、`GET /api/recipes/{id}/graph`
- [x] T005 `POST /api/recipes/{id}/graph/apply`（校验 → 落盘 → 返回新图）
- [x] T006 `POST /api/recipes/{id}/graph/ask`（模型 → ops，不落盘）
- [x] T007 前端 `web/flow.html` + `web/app/views/flow.js` + `web/app/flow.css`（SVG 分层图 + 属性面板 + NL 输入 + diff 预览）
- [x] T008 单测：图分层、补丁合法性、覆盖回退
- [x] T009 `validation.md` 实测
