# Validation: 统一 ReAct 取证环（024）

**Date**: 2026-11-01 · **Env**: 本机平台（`serve --port 18898`）+ 真实模型网关（`st8tp3ajl…volceapi.com`）

## 1. 已落地

| 任务 | 状态 | 说明 |
|---|---|---|
| T001 规格/计划/任务 | ✅ | `specs/024-unified-react-loop/` |
| T002 工具声明 | ✅ | `inspect_video_window` 进 `TOOL_SPECS` + `ROLE_TOOLS["assistant"]`，read-only |
| T003 声明自检 | ✅ | 单测断言已声明、只读、在装配表内 |
| T004 场景策略 | ✅ | `agent/eyes_tools.py`：rail/road/indoor/other/unknown 五档 |
| T005 窗口钳制 | ✅ | 越界/倒序/超长/空窗全部有单测 |
| T006 pose 门控 | ✅ | 显式 `pose_unavailable`，原因双语 |
| T007 证据载荷 | ✅ | `tool/window/frames/timestamps/observation/coverage/meta/note` |
| T008 运行时注册 | ✅ | 归属 + 场景 + 3 次预算 + 视觉调用 + 超时 |
| T009 提示词 | ✅ | 有工具：先取证再答；无工具：明说没有 |
| T010 状态接口 | ✅ | `tools` 含新工具；`eyes.scenes` + `pose` 原因 |
| T011 场景筛选 | ✅ | 工具描述带 `本轮场景/优先/窗口上限`；非法工具拒绝 |
| T012 多轮 | ✅ | 实测同一轮 2–3 次不同工具；第 4 次 `budget_exceeded`（单测） |
| T013 回答契约 | ✅ | 回答写"只看了 X–Y 秒；不是全片结论"；冲突并列 |
| T014 单元测试 | ✅ | `tests/unit/test_eyes_tools.py` 15 条 |
| T015 契约/隔离 | ✅ | `REGISTRY` 自检；`repo.get_video=None` → 工具不注册（同形） |
| T016 真实网关 E2E | ✅ | 两条（路口/铁路），见 §2 |
| T017 文本档案负例 | ⚠️ 部分 | 单测覆盖"不注册"；未切换真实档案做端到端 |
| T018 本文件 | ✅ | — |
| T019 文档 | ✅ | `specs/README.md`、`AGENTS.md`、演示 Runbook §11 |

## 2. 真实网关实测

### 2.1 路口 42.58s（`v_e1e5e5eb40c13eca`，场景缓存 `road_traffic`）

问题：「请把视频第 21 秒附近放大，逐帧看看那一瞬间到底发生了什么？先看画面再回答。」

`POST /api/conversations/{id}/messages`（无 task，`context.video_ids` 带视频）→ **22.3s**，
`engine=openjiuwen.ReActAgent`，**3 次取证**：

| # | 工具 | 窗口 | 帧数/参数 | 耗时 |
|---|---|---|---|---|
| 1 | `dense_frames` | 19.00–22.75s | 12 帧，4.0fps | 3.40s |
| 2 | `zoom` | 20.50–21.67s | 8 帧，区域 320,180–640,360 | 3.38s |
| 3 | `motion_map` | 20.50–21.75s | 29 个采样点，**零 token** | 0.81s |

回答原文（截取）：

> 我先看了画面，再看细节，一共做了三次只读取证，都只覆盖第 19–23 秒这一小段，不是全片结论。
> …没有看到任何接触、碰撞、倒地或新的抛洒物…出租车持续位移…
> …两次观察对出租车行进方向的描述不一致…我不拿这个当结论…
> …当前对话没有绑定分析任务，所以我没有事件条目…

### 2.2 铁路 19.29s（`v_12b77175b49fe537`，场景缓存 `rail_transit`）

问题：「第 11 秒到 13 秒之间，铁轨上有没有人走进去？请逐帧看，先说看了哪一段。」

→ **19.1s**，`engine=openjiuwen.ReActAgent`，**2 次取证**：

| # | 工具 | 窗口 | 帧数/参数 | 耗时 |
|---|---|---|---|---|
| 1 | `dense_frames` | 11.0–13.0s | 12 帧，6fps | 5.18s |
| 2 | `zoom` | 11.4–12.6s | 8 帧 | 2.85s |

回答明确写「只看了第 11.00–12.83 秒这一个窗口」「他们走在路基上，没有踏上钢轨」，
并主动说明「窗口外我没看」「不是平台的事件结论」。**场景策略生效**：
rail 档 `prefer=dense_frames`、窗口 ≤8s，模型第一轮就选了 `dense_frames`。

### 2.3 状态接口

`GET /api/agent/status`（冷启动、未跑过对话）：

```json
{"vision_declared": true,
 "tools": ["...", "inspect_evidence_frame", "inspect_video_window"],
 "eyes": {"available": true, "source": "profile",
          "scenes": {"rail_transit": {"tools": ["dense_frames","zoom","motion_map"],
                                       "max_window_s": 8.0, "prefer": "dense_frames"}},
          "pose": {"available": false, "reason": "姿态模型未接入…"}}}
```

## 3. 关键发现：ReAct 此前根本没跑起来

第一次实测返回 `engine=chat.completion`、`fallback_reason=model_url_blocked`。
`agent_runs` 里只有 `opsis` 的记录、**没有一条 assistant 记录**——与早先
`/api/agent/status` 的 `runs=0` 一致。

根因：本机模型网关域名经代理解析到 **198.18.81.127**（保留网段 fake-IP），
`modelconfig.validate_endpoint` 判为 SSRF 拦截；而深推理/管线用的是 `LLMClient` 直连，
不经过这道校验，所以一直"看起来正常"。

修复（`modelconfig.validate_endpoint`）：**显式白名单主机放行**，不再被后续保留地址
判断推翻（协议与账号口令检查仍在前）。本机启动需带：

```bash
PANOPTES_MODEL_URL_ALLOWED_HOSTS="st8tp3ajl0df3n8b8l8qu.apigateway-cn-beijing.volceapi.com" \
  .venv/bin/python -m panoptes.platform serve --port 18898
```

单测：`tests/unit/test_model_url_guard.py::test_explicit_allowlist_overrides_reserved_proxy_addresses`。

## 4. 质量门

```
.venv/bin/python -m pytest tests/unit    -q   # 全绿（含新增 15 条）
.venv/bin/python -m pytest tests/contract -q  # 全绿
ruff check src tests                          # All checks passed
NO_PROXY=127.0.0.1,localhost \
  .venv/bin/python -m pytest tests/integration/test_platform_api.py \
      tests/integration/test_answer_ladder.py -q   # 81 passed
```

**测试环境注记**：本机 macOS 系统代理会让 `httpx`（openjiuwen/OpenAI SDK 底层）把
`127.0.0.1` 的 mock 服务也走代理，表现为 `Error code: 502`；加 `NO_PROXY=127.0.0.1,localhost`
后通过。这是环境问题，与本改动无关（先用最小脚本复现：`urllib` 200 / `httpx` 502 /
`httpx(trust_env=False)` 200）。完整 `tests/integration` 超过 10 分钟未跑完，本次只跑与本改动
相关的两个文件；不要据此声称"全量集成通过"。

## 5. 未完成 / 边界（必须如实说）

1. **入口已在 025 补口（2026-11-01 深夜）**：`/api/agent/chat` 的 A2「看画面」问题
   （第 N 秒/放大/逐帧/倒回/看清…）现在进入同一个 ReAct 循环，并带 `payload.chat`
   工具轨迹；普通观察/计数/元数据仍走确定性 A2。024 当时的边界"入口未合并"已部分关闭，
   剩余边界（事件级仍走 A3、GT 仍是窗口级）见 `specs/025-unified-entry-eval/validation.md` §6。
2. **场景策略只验证了 road/rail**；`indoor_public`/`other`/`unknown` 只有单测，没有真实视频 E2E。
3. **pose 仍是空壳**：`perception/pose.PoseEstimator.estimate` 恒返回 None，
   状态接口与工具都如实报不可用（SC-003 满足，但没有真正姿态判断）。
4. **没有 GT**：两条实测只能证明"工具被调用、窗口在视频内、回答引用了窗口"，
   不能证明"找对了事件"。不要把这组数字说成召回率/准确率。
5. **第 4 次调用拒绝**只有单测，没有在真实对话里逼模型调 4 次。
6. 42.58s 那条回答里，逐帧与放大对出租车方向描述不一致——两段都保留并注明，
   符合"冲突并列"，但也说明单次视觉观察仍有方向误判。
