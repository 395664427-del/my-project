# Quickstart: 028 开放问题自主探索

> 目的：**跑一遍就能判断 028 是否真的按契约工作**。命令都在仓库根执行（`/Users/jameswang/Desktop/AIVideoPlatform`）。
> 结构细节见 [data-model.md](./data-model.md) 与 [contracts/interfaces.md](./contracts/interfaces.md)。

## 0. 前置

```bash
cd /Users/jameswang/Desktop/AIVideoPlatform
.venv/bin/python -V                      # 期望 3.11+（本机 3.13.9）
.venv/bin/python -m panoptes.cli doctor  # 期望 ffmpeg/依赖/凭证/双语全绿（不打印凭证内容）
```

- 需要一个**支持图像输入**的模型档案（否则 `vision_ok=false`，不会进 ReAct）；
- 本机网关若解析到保留网段（fake-IP），**起服务时必须带白名单**，否则 ReAct 静默回退单次回答：
  `export PANOPTES_MODEL_URL_ALLOWED_HOSTS=<你的网关域名>`；
- 视频需属于当前登录用户（租户+用户收窄），且是**单条**视频。

## 1. 静态门（≈5 s，零 token）

```bash
ruff check src tests          # 仓库用全局 ruff（pyproject dev 依赖；.venv 里未必装）
.venv/bin/python -m pytest tests/unit/test_scene_plan.py -q
```

**期望**：`All checks passed!` + 028 的 3 条用例全绿（判定 / 单视频+auto / 提示词含 scan 与「不要向用户要秒数」）。

## 2. 契约与预算门（≈60 s，零 token）

```bash
NO_PROXY=127.0.0.1,localhost .venv/bin/python -m pytest \
  tests/contract/test_chat_api.py \
  tests/integration/test_evidence_budget.py -q
```

**期望**：全绿。其中 `test_evidence_budget` 断言第 4 次取证被拒、`agent_steps` 里有 `budget_exceeded` 失败步骤。

## 3. 起平台

```bash
.venv/bin/python -m panoptes.platform serve --port 18898
curl -s localhost:18898/api/agent/status | head -c 400   # 期望含 vision_declared / agent.eyes
curl -s -H "Authorization: Bearer $PANOPTES_API_KEY" localhost:18898/api/videos | head -c 400
```

## 4. 真实网关三问（每条 45–55 s）

```bash
API=http://127.0.0.1:18898
V=<你的视频 id>

curl -s -X POST $API/api/agent/chat \
  -H "Authorization: Bearer $PANOPTES_API_KEY" \
  -H "Content-Type: application/json" \
  -d "{\"text\":\"这个视频里到底有没有发生交通事故？\",\"video_ids\":[\"$V\"],\"mode\":\"auto\"}" \
  | .venv/bin/python -c "import json,sys; d=json.load(sys.stdin); print(d['ladder']['level'], d['routing']['reason_code']); print(d['answer']['evidence_coverage']['observed_windows']); print(d['answer']['text']['zh'][:600])"
```

| 场景 | 视频 | 期望 |
|---|---|---|
| 路口 ≈42.6 s | `v_e1e5e5eb40c13eca`（参考） | `ladder=A2` + `reason_code=agent_explore`；`observed_windows` 非空（如 2–6 / 15–19 s）；回答出现「疑似／不确认」+ 未看时段；**不得**向用户要秒数 |
| 站厅 ≈180 s | 见 [validation.md §2.2](./validation.md#L29-L36) | 场景=室内；回答「已看窗口内看不到交通事故」并列出未看时段；不得编造车辆碰撞 |
| 铁路 ≈19.3 s | `v_12b77175b49fe537`（参考） | 区分「轨道带/轨旁」与「踩钢轨」；列出未看时段 |

> 参考 ID 取自 [validation.md](./validation.md)，本地库若已清理请换成你自己视频；**不要**把某一条实测数字当召回率结论。

## 5. 反例（必须**不**降档）

```bash
# 5.1 显式要报告 → 仍走 A3（允许 requires_confirmation=true）
-d '{"text":"到底有没有发生交通事故？请出报告","video_ids":["<V>"],"mode":"auto"}'

# 5.2 多视频 → A4
-d '{"text":"这两段视频里到底有没有事故？","video_ids":["<V1>","<V2>"],"mode":"auto"}'

# 5.3 显式更深 → 期望 A3（G6 已修，2026-11-02）
-d '{"text":"到底有没有发生交通事故？深度分析","video_ids":["<V>"],"mode":"auto"}'

# 5.4 显式档位 → 期望 A3（G6 已修，2026-11-02）
-d '{"text":"到底有没有发生交通事故？","video_ids":["<V>"],"ladder":"A3"}'
```

**判定口径**：5.1–5.4 都应看到 `A3`/`A4`。若 5.3/5.4 返回 `A2 + agent_explore`，说明 G6 回归了
（阻断项，见 [plan.md](./plan.md#门禁状态与关闭顺序)）。

## 6. 升档提议与取证计划（028 补口）

```bash
# 提议：A2 回答带 suggested_next=A3，routing.escalation.accepted=null
curl -s -X POST $API/api/agent/chat -H "Authorization: Bearer $PANOPTES_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"text":"这个视频里到底有没有发生交通事故？","video_ids":["<V>"],"mode":"auto"}' \
  | .venv/bin/python -c "import json,sys; d=json.load(sys.stdin); a=d['answer']; \
print(a.get('suggested_next')); print(d['routing'].get('escalation')); \
print((d.get('chat') or {}).get('plan'))"
```

**期望**：
- `suggested_next[0]` = `{level: A3, action: submit_full_analysis, estimated_calls: 40, …}`；
- `routing.escalation` = `{proposed_level: A3, accepted: null, reason{zh,en}}`；
- `chat.plan` 有 `complexity` 与 `steps`（工具 + 时间窗）；无模型时 `source=heuristic`。

```bash
# 回滚开关：关掉规划调用后行为回到 028 主链路
PANOPTES_AGENT_REACT_PLAN=false ...
```

## 7. 失败排查

| 现象 | 最可能原因 | 处置 |
|---|---|---|
| `reason_code` 是 `deep_single_pass` 之类 | 没进 ReAct：`vision_ok=false`（模型档案不支持图像）或视频数 ≠1 | 换视觉档案；只传一条视频 |
| 回答是确定性单次观察、没有 `tool_trace` | 同上，或 `PANOPTES_AGENT_OPEN_EXPLORATION=false` | 检查开关与模型档案 |
| ReAct 静默回退（`fallback_reason=model_url_blocked`） | 网关 fake-IP 被 SSRF 拦 | 起服务时带 `PANOPTES_MODEL_URL_ALLOWED_HOSTS` |
| `tool_trace` 里出现 `budget_exceeded` | 单轮取证已 3 次 | 正常降级；追问换窗口继续看 |
| 回答带 `suggested_next` 但界面没有按钮 | 前端"一键提交"未做（已知） | 按提示再发一句"全流程/提交分析"，走 A3 计划确认 |
| `chat.plan` 缺失 | `PANOPTES_AGENT_REACT_PLAN=false` 或无视觉档案 | 检查开关与模型档案 |
| 回答声称「看了全片」但 `observed_windows` 只有 1–2 个 | 模型自述越界（契约违规） | 记为缺陷：observation 不得超出 trace 窗口 |
