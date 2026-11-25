# 060 · 验证记录（validation）

**日期**：2026-11-25
**状态**：离线实现与验证完成；真实网关复测 `pending_service_restart`（T021）。

## 1. 交付物

| 文件 | 变更 |
|---|---|
| `src/panoptes/llm/client.py` | 保留 058 温度兼容重试（原未提交）；`_parse_response` thinking-only → `ok=False`（`thinking_only_no_content`，诊断前缀保留）；`_call` 对恒思考模型施加 `max_tokens` 地板 4096（`_THINKING_MIN_OUTPUT_TOKENS`，探测重试当次生效） |
| `src/panoptes/agent/harness/runtime.py` | `_temperature_unsupported` 学习集 + `_mentions_temperature_error` + `_main_loop_temperature`；`run()` 兼容重试扩至温度错误（仍限 attempt==1 且 model_calls==0）；`_should_disable_main_loop_thinking` 增 MiniMax 先验（网关 2013） |
| `src/panoptes/agent/session/runtime.py` | `_synthesize_partial_wrapup` 增 `turn_failed/error_detail`；失败轮且本轮无新观察 → `_failed_turn_answer_text` 诚实 lead + 历史观察标注（双语）；`_apply_failed_turn_notice` 失败轮无观察时替代空正文；调用点透传 |
| `tests/unit/test_model_compat_060.py` | 17 条新测试 |
| `specs/043-*/contracts/architecture-baseline.json` | 060 显式评审：`HarnessRuntime.run/_build_agent` 指纹更新 + combined 重算 |
| `specs/_registry/README.md` | 060 登记 |

## 2. 离线验证结果（全部实跑）

- **060 新测试**：`tests/unit/test_model_compat_060.py` **17/17 绿**。
- **受影响既有套件**：`test_llm_client.py` + `test_evidence_synthesis_051.py` +
  `test_runtime_ergonomics_053.py` + `test_full_duration_gate_and_tier.py` +
  `contract/test_translate_gateway_paths.py` + `contract/test_model_access.py`
  **129/129 绿**（051 兜底/058 温度探测/translate 前缀拒绝零回归）。
- **ruff**：`ruff check src tests` → All checks passed。
- **i18n**：`check_i18n.py` → STRINGS=745 keys，pairs_checked=1640，**missing=0**。
- **分发指纹**：`dispatch_fingerprint.py --check` → **OK dbc4c5f95a060fe5（零变化）**。
- **架构门禁**：`check_session_architecture.py --check --tree WORKTREE`：
  060 两符号经显式评审后**不再标记**；`count_growth=[]`、`unexpected_findings=[]`。
  剩余 3 处漂移（`agent_runtime._make_tools/_system_prompt`、`run_events.EVENT_TYPES`）
  属 **058/059 在途工作**，不由 060 评审覆盖（见 §3）。
- **全量单测**：`pytest tests/unit`（4,921 收集）**12 失败，零归因 060**（§3 逐条归因）。
- **scoped 契约/集成**：chat_api / chat_effort / chat_investigation_async /
  chat_live_progress_and_a2ui / investigation_cost / contract/session /
  integration/session / investigations_api 全绿；2 失败均非 060（§3）。

## 3. 失败归因（stash 对照实跑，非推演）

方法：将 060 触及的 3 个生产文件 `git stash` 回 HEAD 后重跑失败用例对比
（注意：这 3 个文件同时含 058/059 未提交在途改动，stash 会一并移除——恰好用于区分）。

| 失败用例 | 归因 | 证据 |
|---|---|---|
| `contract/test_investigation_session_api::…lifecycle_schema…` | **059 在途**：`WorkingSet.bookmarks`（059 T005）未更新 043 schema 契约 | `Additional properties … 'bookmarks' was unexpected`；`state.py` git diff 含 059 bookmarks |
| `integration/test_evidence_budget::test_fourth_evidence_call…` | **非 060**：mock 网关 502 → engine 缺失 | 060 三文件 stash 回 HEAD 后**同样失败**（同 502、同断言） |
| `unit/session/test_working_set::…authoritative_json_schema` | 059 bookmarks 同上 | 同 schema 断言 |
| `unit/session/test_stratified_context_kv::test_recall_observation…` | **059 T021**：`_lookup_db_observation` 假设 `adapter.invocations` 存在 | 单独跑仍失败；AttributeError 位于 059 T021 新代码（runtime.py:2918） |
| `unit/session/test_visual_working_memory` ×2 / `test_legacy_migration` / `test_provider_security::…memory_limit…` / `test_loop_adapters::test_focus…` | 058/059 在途（VWM 折叠/迁移/焦点取样） | 060 三文件 stash 后**仍失败**（10/12 复现） |
| `unit/session/test_check_session_architecture` ×2 / `test_region_architecture_guard` / `test_056_architecture_guard` | 基线漂移（058/059 未评审符号 + HEAD 模式既有红） | stash 后仍失败；HEAD 模式在 060 之前即红（`_make_tools`/`mount_agent_api`） |
| `unit/test_smart_sampling_pyramid::…domain_neutral…` | **套件顺序/污染效应**（非确定性） | 含 060 单独跑**通过**；仅全量套件中失败 |

**结论：12 个失败中 0 个由 060 引起。** 060 新增与受影响套件全绿。

## 4. 边界与未验证（不得宣称）

- **真实网关未复测**：运行中的服务（:18898，日志 `server-058-p0d`）仍加载旧代码。
  本批全部为离线机制验证；**重启服务前不得宣称线上行为已修复**（SC-006 pending）。
- MiniMax 4096 地板是**参数兼容措施**，不是质量/准确率声明；恒思考模型能否在
  4096/8192 内产出正文需真实网关确认（推理预算厂商协议未接入，spec §6 边界）。
- `propose_claim` 的 `invalid_claim_type`（模型用非法类型 `finding`）未修——工具已
  正确拒绝；错误提示附合法类型清单的改进另立任务。
- 架构门禁 WORKTREE 模式仍有 058/059 在途漂移（3 符号），HEAD 模式另有既有漂移；
  均不由 060 覆盖，待各自 spec 评审。
- 未跑 `web/tools/smoke.py`：本批不改平台/任务/存储面，且运行中服务为旧代码，
  冒烟应在重启后与 SC-006 一并执行。

## 5. 重启与复测指引（交用户执行）

1. 停止当前 :18898 服务（**确认无任务在跑**——AGENTS.md：运行时重启会如实标失败）。
2. 以原启动方式重启，保留 `PANOPTES_MODEL_URL_ALLOWED_HOSTS=st8tp3ajl0df3n8b8l8qu.apigateway-cn-beijing.volceapi.com`
   （否则 ReAct 仍会因 SSRF 白名单回退）。
3. 复测三例（SC-006）：
   - kimi-k3.1-pro 问「第一排有没有穿粉色衣服的」→ 应正常取证回答（首轮内部一次温度探测重试）；
   - MiniMax-M3.1-Flash 同问 → 观察应为真实正文；若仍 thinking-only，工具应报
     `vision_failed` 而非残尾证据；
   - 任一模型失败轮追问 → 回答应为「本轮取证未完成 + 原因 + 当前问题」，历史观察
     带「先前轮次」标注，不再冒充本轮答案。

## 6. 容器交付记录（2026-11-25 15:40，已实跑验证）

- **选择性提交**：`4de3f09`（HEAD `5e73e10` + 仅 060）——混合文件
  （session/runtime.py、注册表、架构基线）以「HEAD+060」重建内容生成补丁
  `git apply --cached` 选择性暂存；058/059 在途改动原样留在工作树未误提交。
  提交前导出暂存树实跑 060+llm_client+051 综合 **63/63 绿**。
- **构建方式（如实）**：常规 `docker build` 两次失败——本机代理 fake-IP
  （198.18.0.0/15）使构建容器内 apt 源（官方/阿里云）均不可达。改用**依赖层复用
  补丁构建**：`FROM panoptes-api:latest`（11:53 的 056 干净镜像）+ 覆盖
  src/web/scripts/specs/deploy-profiles。等价性依据：`git diff 5e73e10..4de3f09 --
  pyproject.toml uv.lock` 为空（060 零依赖变更），运行时 `PYTHONPATH=/app/src`
  直读覆盖后的源码。**不是从零重建**；网络恢复后建议跑一次完整
  `./scripts/up_stack.sh` 复核。
- **部署验证（实跑）**：`docker compose --env-file deploy/.env -f deploy/compose.yaml
  up -d --no-build` 重建 api/worker/migrate；migrate exit=0（版本 37→37，零新迁移）；
  api/worker **healthy**；`GET /api/health`（127.0.0.1:8080）**HTTP 200**；
  运行容器内修复标记齐全（thinking_only=1 / _temperature_unsupported=3 /
  _failed_turn_answer_text=3 / 058 温度探测=1 / minimax 先验=1）。
- **仍 pending**：本地 :18898（sqlite 环境）由用户以原命令重启；容器与本地的
  真实模型对话复测（SC-006）未跑，不得宣称线上质量已验证。

## 7. 真实网关第一轮实测（2026-11-25 16:0x，容器 :8080）与跟进修复

**实测方法**：容器内脚本以 jamespang 登录（口令经容器运行时内存，CLI reset-password
等效路径重置为 .env 引导值——用户批准；顺带发现 056 CLI `reset-password` 分支缺
`security` 导入的 UnboundLocalError，属 056 遗留，未在本批修），对 82.5s 篮球视频
（容器库 v_b6de87712657bd84）发起 medium 投入度异步对话。

**结果**：
- **Bug 3 修复确证生效**：kimi 轮失败后的回答是诚实 lead——「本轮取证未完成：模型
  调用失败（failed）…没有回答当前问题：「…」」+ 网关原话 + 重试建议；无旧证据顶替、
  无残尾（run_ad61bb8d2c31a066）。
- **Bug 1 修复暴露第二轮缺陷**：learned 模型跳过 temperature 赋值 → SDK 落回默认
  **0.95** → kimi-k3 同样 400 拒绝。读 SDK 源码确认 `base_model_client.
  _build_request_params` 仅在值为 None 时省略参数 → 跟进修复：抽
  `_configure_model_sampling` 助手，learned 模型**显式赋 None**；新增单测钉死。
  66 条相关测试绿、ruff 绿、`_build_agent` 指纹二次显式评审（run 未变）。
- **并发竞态（非 060，新发现）**：同一 conversation 的两个异步轮次并发创建同一
  investigation → Postgres `investigations_pkey` UniqueViolation，败者整轮失败
  （SQLite 被 INSERT-or-ignore 语义掩盖）。探针改为严格串行规避；真实用户顺序追问
  不触发。建议另立任务：create 冲突时回退 get/resume。
- **容器重建会杀死在跑异步轮次**：16:01:56 容器被 compose replace，T2/T3 随旧进程
  死亡、investigations 永久 running（启动恢复未覆盖此类 chat run）。重建须在无在跑
  轮次时进行。

## 8. SC-006 真实网关终验（2026-11-25 16:4x，容器 :8080，全部通过）

第四轮修复（kimi-k3 不可关思考先验 + tmpfs mode=1777）后，严格串行复测：

- **K1 kimi-k3.1-pro（run_f31f3a3079bb3b0b，446s）**：调度成功，ReAct 真实取证
  （dense_frames 逐帧观察落 041），产出结构化诚实报告：「无法确认第一排是否有人穿
  红色或粉色上衣」+ 分时段表格 + 逐窗推演 + 覆盖局限 + 同模型复核披露；超时如实标注。
  参数兼容链实测收敛：temperature 0.2→0.95→top_p 0.1 逐个学习省略，thinking 先验
  避免挂起。**Bug 1 修复确证。**
- **K2 失败追问（run_0679de1ffd281d48，同会话有 K1 的历史观察）**：假模型 404 →
  回答 = 诚实失败 lead（本轮未完成 + 原因 + 当前问题「上下楼梯」）+ **历史观察显式
  标注「来自本会话先前轮次，非本轮采集，共 7 条，仅供追溯，不构成本轮问题的答案」**。
  **Bug 3 修复确证（含历史标注路径，用户原始场景完整复现并修复）。**
- **T2 MiniMax-M3.1-Flash（390s，第一轮）**：真实结构化诚实报告，零「仅思考无正文」
  残尾，超时如实披露。**Bug 2 修复确证。**

**性能观察（非 bug，如实记录）**：kimi-k3.1-pro 每轮迭代 15–45s，medium 档 446s 内
密集覆盖仅 0–4s，其余区间如实标未细看；要全片细看需 high/max 档或更快模型。

**仍 pending**：本地 :18898（sqlite）由用户以原命令重启后加载同一修复（代码已提交，
重启即生效）；本地真实对话复测可选。

## 9. 交付提交链

`4de3f09`（首轮三修复）→ `56a3fd4`（temperature 显式 None）→ 第三轮（top_p + 链式
重试）→ 第四轮（kimi-k3 thinking 先验 + compose tmpfs mode=1777）。每轮均：单测绿 →
ruff 绿 → 受指纹符号显式评审 → 干净提交导出 → 依赖层复用补丁构建 → compose 重建 →
容器内标记/健康复核。058/059 在途改动全程未被误提交。