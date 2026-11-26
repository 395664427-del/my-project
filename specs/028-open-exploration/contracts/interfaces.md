# Interface Contracts: 028 开放问题自主探索

> **范围**：028 **不新增端点、不新增表、不新增模型**。本文件只列增量字段、
> 工具契约、开关与不变量；其余契约（任务生命周期、鉴权、限流、双语协商）沿用既有实现。

## 1. `POST /api/agent/chat`（既有端点，[agent_api.py:232](../../../src/panoptes/platform/agent_api.py#L232)）

### 1.1 请求（与 028 相关的字段）

| 字段 | 类型 | 028 语义 |
|---|---|---|
| `text` | string ≤4000 | 开放问题原文（如「这个视频里到底有没有发生交通事故？」） |
| `video_ids` / `video_id` | string[] / string | **降档要求恰好 1 个**；多于 1 个不降档 |
| `mode` | `auto`\|`analysis`\|`deep`\|`statistics`\|`monitoring`\|`superpod` | 只有 `auto` 会进入开放探索；`deep` 是显式更深请求 |
| `ladder` | `A0..A4` | 显式档位。**当前缺陷（G6）**：传 `A3` 仍会被降档为 A2 |
| `conversation_id` | string | 追问沿用；跨轮预算重置 |
| `model_profile_id` | string | 决定视觉可用性（`vision_ok`）；无图像能力则不进 ReAct |
| `image_base64` | string | 有图片时 `image_count=1`，**目前未定义开放探索行为**（spec 待补） |

鉴权：`Authorization: Bearer <api_key>` 或浏览器会话 Cookie；租户/用户从主体解析，不接受 body 传入。

### 1.2 响应（028 断言的四组字段）

```json
{
  "ladder": {"level": "A2", "reason": {"zh": "开放问题：…", "en": "Open question: …"},
             "estimated_calls": 4, "estimated_duration_s": 60.0, "watched_frames": 24},
  "routing": {"schema_version": "routing@1", "requested": "auto", "policy": "auto",
              "level": "A2", "executed": "observe", "reason_code": "agent_explore",
              "reason": {"zh": "…", "en": "…"},
              "signals": {"intent": "analyze", "question_type": "T5", "video_count": 1,
                          "has_index": null, "prompt_requests_depth": false,
                          "vision_available": true}},
  "answer": {"level": "A2",
             "text": {"zh": "…", "en": "…"},
             "evidence_coverage": {"level": "A2", "scope": {"…": "…"},
                                   "watched_frames": 24,
                                   "observed_windows": [{"start_s": 2.0, "end_s": 6.0, "frames": 8}]},
             "limitations": ["本回答由 ReAct 取证环生成：只观察了工具返回的窗口，窗口外未看。", "…"],
             "tool_trace": [{"tool": "inspect_video_window", "latency_ms": 1832.0, "ok": true,
                             "summary": "2.0-6.0s 8 frames"}],
             "engine": "openjiuwen.ReActAgent", "model": "…"},
  "chat": {"engine": "openjiuwen.ReActAgent", "model": "…", "tool_trace": ["…"],
           "plan": {"complexity": "deep", "source": "model",
                    "steps": [{"tool": "zoom", "t0": 4.3, "t1": 6.0, "why": "看接触点"}],
                    "duration_s": 42.58, "scene": "road_traffic"}},
  "degradations": [{"code": "agent_observe_failed", "reason": "timeout", "step": "observe"}]
}
```

**028 补口新增字段（都是可选消费，旧前端可忽略）**

```json
{
  "answer": {"suggested_next": [{"level": "A3", "reason_code": "observation_only",
                                 "action": "submit_full_analysis",
                                 "estimated_calls": 40, "estimated_duration_s": 600.0,
                                 "zh": "…", "en": "…"}]},
  "routing": {"escalation": {"proposed_level": "A3", "reason_code": "observation_only",
                             "accepted": null, "reason": {"zh": "…", "en": "…"}}},
  "chat": {"plan": {"complexity": "…", "steps": ["…"], "source": "model|heuristic",
                    "duration_s": 42.58, "scene": "road_traffic"}}
}
```

- `suggested_next` 只在 A2 事件级问题且无成功任务时出现；**只是提议**，不触发执行。
- `routing.escalation.accepted` 只在下一轮真走到 A3 时为 `true`（`reason_code=escalation_accepted`）。
- `chat.plan` 不占取证预算；`source=heuristic` 表示规划调用失败已回退。

**兼容性承诺**
- 旧前端只读 `answer.text` / `answer.level`，新增字段（`tool_trace`、`routing.reason_code`）可选消费；
- `reason_code` 新增取值 `agent_explore` **必须**在 `routing.explain()` 里有 zh/en 文案，否则前端会显示裸码；
- 任何失败路径不得让 `ladder.level` 与 `routing.level` 不一致。

## 2. 工具契约：`inspect_video_window(tool, start_s, end_s, question)`

| 项 | 约定 |
|---|---|
| `tool` | `scan` \| `dense_frames` \| `zoom` \| `motion_map`；场景策略外的工具不注册（[eyes_tools.scene_policy](../../../src/panoptes/agent/eyes_tools.py)） |
| 窗口 | 由 `eyes_tools.clamp_window` 钳制；`scan` ≤12 帧均匀取样，`dense_frames` 4–12 fps 且 ≤12 帧 |
| 载荷 | 帧（JPEG q72、宽 ≤640）+ 时间戳 + `coverage.scope=window_only`（禁止把单窗口说成全片） |
| 失败码 | `budget_exceeded`（第 4 次，带 `calls`）、`unavailable`（无帧/无视觉档案）、`decode_failed` |
| 零 token 例外 | `motion_map` 纯帧差；`detect_window` / `measure_gap_window` 走本地判别式（宪法 II/III） |

**不变量**
1. 任何工具失败都**不得**转成"画面里没有"（宪法 V）。
2. 工具返回的窗口集合是 `evidence_coverage.observed_windows` 的**唯一**来源；
   模型自述"我看了全片"不算证据。
3. 单次观察不得跨窗口合并成"全片结论"。

## 3. 配置开关

| 开关 | 默认 | 说明 |
|---|---|---|
| `PANOPTES_AGENT_OPEN_EXPLORATION` | `true` | 置 `false` 时开放问题不降档、不进 ReAct（旧 A0–A3 契约测试用，保证确定性；[config.py:204-206](../../../src/panoptes/platform/config.py#L204-L206)） |
| `PANOPTES_AGENT_MAX_TOOL_CALLS` | `12` | 单轮工具调用总上限（HardnessBudget） |
| `PANOPTES_MODEL_URL_ALLOWED_HOSTS` | 空 | 本机网关 fake-IP 白名单；缺失时 ReAct 会静默回退单次回答 |

## 4. 反例契约（必须**不**降档）

| 输入 | 期望 | 现状 |
|---|---|---|
| 「到底有没有事故？**请出报告**」 | A3（`_is_explicit_report` 命中） | ✅ |
| 两个视频 + 开放问题 | A4（`video_count != 1`） | ✅ |
| 「到底有没有事故？**深度分析**」 | A3（显式更深） | ✅（G6 已修，2026-11-02） |
| `ladder="A3"` + 开放问题 | A3（显式档位） | ✅（G6 已修，2026-11-02） |
| 无视觉档案 | 确定性 A2（不进 ReAct） | ✅ |
| 元数据问题（「这个视频多长？」） | A0 | ✅ |

> G6 已由 `tests/unit/test_open_exploration_gate.py` 与
> `tests/integration/test_open_exploration_route.py`（穿透 `handle_turn`）固定；
> 表中 ❌ 已改为 ✅。

## 5. 不变量（028 补口）

1. 显式更深（`ladder=A3/A4` 或「深度分析/全流程/完整报告」）**永远不降档**；A3 仍须计划确认。
2. 升档只能**提议**：`suggested_next` / `routing.escalation` 是数据，不是执行指令；
   没有任何工具能"发起分析"。
3. `chat.plan` 是建议，计划调用失败必须回退 `source=heuristic` 且不中断本轮取证。
4. 提示词版本 `assistant@1.1` 必须出现在 `run.replay.requires_versions.assistant_prompt`；
   改提示词要递增（`run.versions` 键集由 011 schema 固定，不扩展）。
