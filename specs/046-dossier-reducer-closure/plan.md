# Implementation Plan: 动态案卷状态归约与通用视频推理闭环（`046-dossier-reducer-closure`）

**Branch**: `046-dossier-reducer-closure` (working on `kimi/agentic-video-deep-reasoning`) | **Date**: 2026-11-18 | **Spec**: [spec.md](./spec.md)  
**Input**: Feature specification from [`specs/046-dossier-reducer-closure/spec.md`](./spec.md)

---

## Summary

在 [`043`](./../043-unified-investigation-session/spec.md) 统一会话架构与 [`045`](./../045-dynamic-visual-harness/spec.md) 双翼机制底座之上，不新增执行循环、不新增行业专用分支、不占用新 DB 迁移槽（沿用 `V30`/`V31`），沿四个递增里程碑彻底修通“**工具可得 → 覆盖真实 → 案卷身份准确 → 观测自动归约为可寻址工作区 → 环内提案无偏复核 → `042` 外部锚点客观对照 → 多机位/长时增量扩展**”的视频领域 Claude Code 核心闭环。

---

## Technical Context

**Language / Version**: Python 3.11+（本机验证环境 `.venv` Python 3.13 + `openjiuwen==0.1.11`）  
**Primary Dependencies**: `openjiuwen` (`ReActAgent`, `AgentRail`, `ContextEngine`), `pydantic>=2.6`, `jsonschema>=4.21`, `opencv-python>=4.9`, `numpy>=1.26`, `onnxruntime`（本地可选 SigLIP2 / YOLOX）  
**Storage**: 现有 SQLite / PostgreSQL `V30` (`agent_investigations`, `agent_working_sets`, `evidence_*`) + `V31` (`agent_run_events`)；派生索引与制品复用 `SessionCatalog` / `ArtifactStore`  
**Testing**: `pytest`（unit / contract / integration / falsification）、`ruff`、`check-secrets.sh`、`check_i18n.py`、`dispatch_fingerprint.py`、`check_session_architecture.py`  
**Constraints**:
- 严禁改变 `core.handle_turn` 分发 AST 指纹；
- 严禁声明任何 `*Planner` / `*Writer` / `save_state` / `persist_state` 违反 `legacy-no-growth`；
- 在线工具与 Reducer 严禁包含 `DOMAIN_TERMS` 硬编码逻辑（领域知识仅经 `ScenarioPack + SkillCard` 注入）。

---

## Constitution Check

*GATE: Passed pre-research and verified against design invariants.*

| 原则 | 检查结果 | 设计落地机制 |
|---|---|---|
| **I. 证据链优先** | **PASS** | 强化环内 `propose_claim` 绑定已接受 `obs_*`/`mea_*`；取消复核前预设 `semantic_correct=True`；`EvidenceUnit` 仅在四层内容+引用核验全过时晋升 `approved`。 |
| **II. 免费信号先行** | **PASS** | `SessionCatalog.ready_for` 与 `ArtifactStore` 复用优先零重算；`WorkingSetReducer` 全程零模型调用。 |
| **III. 分层模型** | **PASS** | 测量/检测框/句柄/计数（`detection`/`tracklet`/`candidate`/`unique`）严格由感知+确定性 Reducer 产出；语义判断归 VLM 与复核。 |
| **IV. 双语完备** | **PASS** | 所有新增错误码、工具卡、`DossierView`/`ClaimProposal` 字段含完整 `zh/en` 文本并受 `check_i18n.py --check` 守护。 |
| **V. 诚实降级** | **PASS** | 修复覆盖投影倒挂（看过如实报告已看帧与精确剩余未看）；Wing A 缺失权重/裁片失败显式报 `capability_gap`/`crop_unavailable`。 |
| **VI. 对照组与回归纪律** | **PASS** | 实现 `042` 统一锚点 `scripts/eval_anchor.py` 四臂同模型同预算对照；所有准确率/延迟 SC 保持 `[provisional]` 直至实跑完成。 |
| **VII. 场景包边界** | **PASS** | 经 `SkillUseRail` 注入 `SkillCard`，零 `if domain ==` 硬分支；`check_session_architecture.py` 强制域边界无核心违规。 |
| **VIII. 凭证与密钥纪律** | **PASS** | 不持久化任何明文网关 Key；跑分结果独立脱敏输出至 `var/anchors/`（已 gitignore）。 |
| **IX. 不以内部阶段拒答** | **PASS** | 将检索/语音/证据查询/Wing A 原语全部开放给统一 `assistant`；能力缺失报具体缺少项。 |
| **X. 决策权归属（唯一循环）** | **PASS** | `core.handle_turn`、`SessionRuntimeAdapter` 与 `ReActAgent` 维持唯一循环，只做状态归约、工具装配与有界投影。 |
| **XI. 记忆与时间线一等产物** | **PASS** | 多轮区分父子追问 vs 新目标 vs 换片源，保留原问句不覆写；实体/句柄/否定跨越持久化至 `WorkingSet`。 |
| **XII. 轨迹单一事实源** | **PASS** | 所有提案、归约修订、外层 VLM 预算、子代理派发事件全数经 041 追加写，消除 `after_seq=0` $O(N^2)$ 重扫。 |

---

## Project Structure

### Documentation (this feature)

```text
specs/046-dossier-reducer-closure/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── tasks.md
└── contracts/
    ├── dossier-view.schema.json
    ├── reducer-and-handles.schema.json
    └── claim-proposal.schema.json
```

### Source Code Layout (touched / added)

```text
src/panoptes/
├── agent/
│   ├── agent_runtime.py          # Phase A/B: 补齐 Wing A & retrieval/evidence 注册、reid crop、轻量句柄解析、SkillCard/Catalog 接入
│   ├── core.py                   # Phase A/C/D: 覆盖投影修复、ClaimType 路由、问题不覆写/换片分支、记忆门槛、移除多视频旁路
│   ├── harness/
│   │   ├── specs.py              # Phase A/C: 扩展 ROLE_TOOLS["assistant"]，声明 propose_claim
│   │   └── rails/planning_rail.py# Phase A/B: 对齐 DossierView / 实ID列表 / 实体摘要投影
│   └── session/
│       ├── runtime.py            # Phase A/B/C/D: 严格 ID 绑定、_tool_response 携带 dossier_view、增量 trace 消费、SubagentRail 装配
│       ├── reducer.py            # Phase B: 新增确定性 WorkingSetReducer & EntityRegistry 桥接（关闭 043 T186）
│       ├── object_tools.py       # Phase C: 新增 apply_claim_proposal 与句柄检验
│       ├── graph_builder.py      # Phase C: 优先消耗提案 Claim、取消预设 semantic_correct=True
│       └── handles.py            # Phase B: 轻量视觉句柄（track_id/entity_id/frame_ref）与 xywh->xyxy 解析器
├── i18n/strings.py               # Phase A/B/C: 新增双语提示与绑定错误
scripts/
└── eval_anchor.py                # Phase C: 042 外部锚点统一跑者（core.handle_turn 驱动四臂对照）
tests/
├── unit/session/
│   ├── test_online_tool_wiring_and_coverage.py
│   ├── test_dossier_identity_and_view.py
│   ├── test_working_set_reducer.py
│   ├── test_target_handles.py
│   ├── test_claim_proposal.py
│   ├── test_verification_debias_and_memory_gate.py
│   └── test_incremental_trace_scaling.py
└── integration/
    ├── test_counterfactual_dynamic_workflow.py
    ├── test_eval_anchor_runner.py
    └── test_multisource_subagent_coordination.py
```

---

## Phased Delivery Plan

1. **Increment 1 — Phase A（US1 + US2，MVP 核心止血）**:
   - 修通 `_make_tools` 漏注册的 4 个 Wing A 原语与只读检索/证据工具，补 `reid_compare` 真实裁片与 `interact_attribute`/`segment_mask` 覆盖；
   - 修复 `_reply_from_runtime` → `_a2_answer_from_react` 覆盖真相投影；
   - 修复 `_infer_session_claim_types`、`_session_contract`（换片刷新 scope、剥离陈旧一次交付）、`_session_graph`（禁止覆盖 `QuestionNode.text`、区分追问 vs 新目标）；
   - 实施 `_question_id` / `hypothesis_id` 显式未知报错与 `_tool_response["dossier_view"]`。
2. **Increment 2 — Phase B（US3：归约器、`EntityRegistry T186`、轻量句柄与反事实门）**:
   - 实现 `session/reducer.py`、`session/handles.py` 及 `EntityRegistry` 接通（达成接线检查 `8/8`）；
   - 接入 `SessionCatalog.ready_for` / `ArtifactStore` 复用与 `SkillUseRail` 在线 `SkillCard`；
   - 通过 4 项 `ReActAgent` 反事实动态流集成测试。
3. **Increment 3 — Phase C（US4：环内 `propose_claim`、去偏复核与 `042` 对照跑者）**:
   - 新增 `propose_claim`，清理 `review_turn_evidence_graph` 乐观先验，统一 `gap_scan.v1`、统一事前预算与 `EvidenceUnit` 延迟晋升；
   - 实现并测通 `scripts/eval_anchor.py`，在具备网关配置后实跑 MINERVA 12 题对比报告。
4. **Increment 4 — Phase D（US5 + US6：多机位协同、长时增量扩展与跨领域证明）**:
   - 拆除多视频旁路，装配 `SubagentRail` 跨机位动态协同；
   - 完成 `ToolObservationHook` 增量游标消费（$O(\Delta N)$ 压测）；
   - 支持本地 `siglip2` ReID 校准报告、推进 `043` 独立双标 `20 → 80` 例与跨领域 `Pack + SkillCard` 零内核改动验证。
5. **Increment 5 — Phase 10（`T045–T048`：在线错误透明、041 Trace 投影与前端案卷工作台 Live 接线）**:
   - **错误透明（`T045`）**：`core.py:_default_runner` 不再将 `context["session_runtime_error"]`（如 `model_url_blocked` / `no_model` / `sdk_unavailable`）吞并改写为泛化 `capability_gap`，而如实透传原因码与中英修复指引（含代理假 IP `198.18.0.0/15` 场景下的 `PANOPTES_MODEL_URL_ALLOWED_HOSTS` 说明）；
   - **API 投影补齐（`T046`）**：`agent_api.py` 在 `/api/agent/chat` 响应与消息载荷持久写入顶层 `investigation_id`、`session_run_id`、`dossier_summary`，并修复 `GET /api/agent/runs/{run_id}/trace` 对 `plan.session_trace_id` 的 041 只读事件投影；
   - **前端工作台接线（`T047`）**：`web/app/session.js` 补全 `budget.limits` / `working_set` 实体与问题/假设概要展示；`web/app/views/chat.js` 在对话条与侧边抽屉接入「案卷工作台 / Session Dossier」按钮并挂载 `createSessionWorkbench`；`web/app/views/investigations.js` 并列读取 `/api/investigation-sessions` 与历史 `/api/investigations`。

---

## Complexity Tracking

> 无新增违反宪法条款项：不增加第二规划器/执行器，不创建第 2 套状态库，不申请新数据库表；前端仅只读投影服务端既有 `/api/investigation-sessions/*` 与 `/api/agent/runs/{id}/trace`。
