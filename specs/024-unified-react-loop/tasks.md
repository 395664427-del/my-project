# Tasks: 统一 ReAct 取证环（024）

## Phase 1 · 规格与声明

- [x] T001 `specs/024-unified-react-loop/`：spec / plan / tasks（本文件）
- [x] T002 `harness/specs.py`：声明 `inspect_video_window`（description/boundary/read-only），
      加入 `ROLE_TOOLS["assistant"]`；启动自检通过
- [x] T003 `tests/unit/test_harness_specs.py` 或新测试：断言新工具已声明、只读、在装配表内

## Phase 2 · 工具层（P0）

- [x] T004 `agent/eyes_tools.py`：`ScenePolicy` / `scene_policy(domain)`，三档场景 + unknown
- [x] T005 `agent/eyes_tools.py`：`clamp_window(duration, start, end, policy)`，
      越界/倒序/超长返回窗口与 `window_note`
- [x] T006 `agent/eyes_tools.py`：`pose_available()` 能力门控（缺模型 → 不可用原因）
- [x] T007 `agent/eyes_tools.py`：`evidence_payload(...)` / `inspect_window(...)` 统一载荷
      （tool/window/frames/timestamps/observation/coverage/meta/note），`motion_map` 零 token
- [x] T008 `agent/agent_runtime.py`：注册 `inspect_video_window` 闭包
      （归属校验 + 场景缓存 + 3 次预算 + 视觉调用 + 超时）
- [x] T009 系统提示词：工具可用时新增"先取证再答"规则；不可用时如实说明
- [x] T010 `/api/agent/status`：`tools` 含新工具（可用时）+ `eyes` 段（场景/允许工具/pose 原因）

## Phase 3 · 场景与多轮（P1/P2）

- [x] T011 场景筛选：`rail_transit` 优先 `dense_frames`、`indoor_public` 窗口放宽、
      `unknown` 保守上限；`pose` 仅在可用时出现
- [x] T012 多轮：模型可在同一轮对话内二次调用（换工具），第 4 次 `budget_exceeded`
- [x] T013 回答契约：区间/帧数进正文；单窗口观察不得写成全片结论（提示词 + 返回字段）

## Phase 4 · 验证

- [x] T014 单测 `tests/unit/test_eyes_tools.py`：场景/窗口/门控/预算/降级/载荷
- [x] T015 契约：`REGISTRY`、状态接口、租户隔离（not_found 同形）
- [x] T016 真实网关 E2E：42.58s 路口视频，问必须看画面的一问；记录工具轨迹/耗时/原文（SC-001）
- [x] T017 文本档案负例：`vision=False` 不注册（SC-003，单测覆盖；未切换真实档案）
- [x] T018 `validation.md`：实测数字 + 未完成项（诚实地）
- [x] T019 文档：`specs/README.md` 行、`AGENTS.md` 当前状态、演示脚本（如适用）
