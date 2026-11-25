# 060 · 任务清单

状态标记：[x] 完成 / [ ] 未做 / [~] 部分 / [B] BLOCKED

## Setup
- [x] T001 注册表登记 060（`specs/_registry/README.md`）
- [x] T002 spec.md / plan.md（含 Constitution Check）

## US1 模型调度可用（B1）
- [x] T003 `harness/runtime.py`：`_temperature_unsupported` + `_mentions_temperature_error`
- [x] T004 `_build_agent`：learned 模型不设 temperature
- [x] T005 `run()` except：温度 400 兼容重试（attempt==1 且 model_calls==0）
- [x] T006 `_should_disable_main_loop_thinking`：MiniMax 先验（2013 实证）
- [x] T007 单测：温度重试/学习/后续跳过；MiniMax 先验

## US2 回答诚实可用（B2）
- [x] T008 `llm/client.py::_parse_response`：thinking-only → ok=False（thinking_only_no_content）
- [x] T009 `llm/client.py::_call`：恒思考模型 max_tokens 地板 4096（探测重试当次生效）
- [x] T010 单测：thinking-only 判失败、地板生效、普通模型不受影响、translate 前缀兼容

## US3 失败轮诚实收尾（B3）
- [x] T011 `session/runtime.py::_synthesize_partial_wrapup`：turn_failed/error_detail 入参 + 失败 lead + 历史观察标注（双语）
- [x] T012 调用点透传 result.ok/error；失败轮无观察时 `_failed_turn_answer_text` 通知
- [x] T013 单测：失败轮兜底 lead/当前问题/历史标注；成功轮零差异；空会话失败通知

## Polish / 门禁
- [x] T014 `ruff check src tests`（All checks passed）
- [x] T015 `pytest tests/unit -q` 全量（4,921 收集；12 失败**零归因 060**，stash 对照实跑归因见 validation §3）
- [x] T016 scoped contract/integration（chat/model_access/translate/session；2 失败均 058/059 在途或环境，见 validation §3）
- [x] T017 `dispatch_fingerprint --check` 不变（dbc4c5f95a060fe5）
- [x] T018 `check_session_architecture` 基线显式评审（run/_build_agent）后 060 符号转绿；剩余漂移属 058/059
- [x] T019 `check_i18n` missing=0
- [x] T020 validation.md（离线证据 + 边界 + 重启指引）
- [ ] T021 真实网关复测（SC-006）[B] 待用户重启服务加载本批修改；kimi/minimax 各一轮 + 失败轮兜底观察