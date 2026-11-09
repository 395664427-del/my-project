# Validation: 032 勘查循环

**Branch**: `032-analyst-agent-core` · **Last updated**: 2026-11-09

本文件按阶段记录**真实跑过什么、没跑什么、结论有多强**。纪律沿用 012/031：
单样本不说成召回率，fixture 不说成真实结论，未验证的写"未验证"。

---

## Phase A · 拆墙（T001–T017）

**结论**：已实现并通过现有回归；**尚未做质量对比**（没有 GT，也没有跑 Kill 抽样）。
可以单独发布，但对外只能说"上限变得可见可配"，不能说"看懂了更多"。

### 已跑通的验证

| 项 | 命令 / 方式 | 结果 |
|---|---|---|
| 单元测试全量 | `.venv/bin/python -m pytest tests/unit -q` | 全绿 |
| 契约测试全量 | `.venv/bin/python -m pytest tests/contract -q` | 全绿（含新增 16 条勘查契约用例） |
| 取证预算集成测试 | `.venv/bin/python -m pytest tests/integration/test_evidence_budget.py -q` | 1 passed（显式设上限 3，验证机制而非数字） |
| Lint | `ruff check src tests` | All checks passed |
| CLI 就绪语义 | `panoptes investigate --video v1 --question "…"` | 退出码 3 + 明确说"缺 `loop/cli_bridge.py`"，不假装可跑 |
| 夹具生成 | `scripts/make_long_video_fixture.sh --duration 8` | 生成成功；当前 ffmpeg 无 `drawtext`，脚本降级并**明确告知** |

### 逐项落地情况

| 任务 | 落到 | 可观察结果 |
|---|---|---|
| T001 配置项 | `platform/config.py` | 新增 12 个勘查配置 + 补上 `agent_reasoning_frames_per_window`（T017 的死旋钮） |
| T002 事件类型 | `agent/run_events.py` | 新增 10 个 `investigation_*` 类型与 22 个载荷键（不登记会被 `_safe_payload` 静默丢弃） |
| T003 包骨架 | `agent/{loop,roles,tools,jobs}`、`memory/` | 导入可用；`loop.PHASE = "032-b"` |
| T004 契约加载 | `agent/loop/schema.py` | `jsonschema` 校验 + 缓存 + `ContractError(path)`（**偏离原任务**：未手抄 pydantic，避免第二套真相，理由见模块 docstring） |
| T005 契约测试 | `tests/contract/test_investigation_schemas.py` | 16 条：副本哈希一致、metaschema、行为门禁（空证据/缺双语/缺观测标识/unknown op） |
| T006 CLI | `cli.py` | `investigate` 子命令 + `EXIT_NOT_READY=3` |
| T007 能力目录 | `capabilities/registry.py` | `agent.investigation.loop`，health 随开关与视觉档案变化；kind 新增 `agent`（**跨规格**：同步 011/029 的 catalog schema，纯加法） |
| T008 夹具 | `scripts/make_long_video_fixture.sh` | 带 drawtext 探测与降级提示；自带"非证据素材"警告 |
| T009 迁移占位 | `platform/migrations.py` | `V22_TABLES` 等空常量，**故意不接迁移器**（先记版本会导致后续补表永不执行） |
| T010 Governor | `agent/loop/governor.py` | 五轴（tokens/wall/cpu/frames/calls），`total=0` 表示不跟踪；`extend()` 留痕 |
| T011 拆 3 次墙 | `agent_runtime.py` | 上限来自 `PANOPTES_AGENT_MAX_EVIDENCE_CALLS`（默认 12）；拒绝时返回 `limit`/`tightest`/`budget` |
| T012 scan 豁免 | `eyes_tools.clamp_window(..., tool=)` | `scan(0,180)` 现在覆盖 180s；`focus(0,180)` 仍按场景上限截断（实测 8s） |
| T013 帧数参数化 | `eyes.py` + `eyes_tools` + 工具 | `max_frames`/`fps` 透传；`fps` 优先；工具签名不匹配时自动过滤 kwargs |
| T014 传历史 | `platform/agent_api.py` | `history=None` → `compact_history(conversation_history(...before_id=当前消息))`；读取失败不阻塞取证 |
| T015 boundary 上线 | `agent_runtime._wire_description` | 线上工具描述 = `description + "\nLimits: " + boundary` |
| T016 清理死代码 | `reasoning/` | 删 `hypotheses.py`/`reliability.py`；**保留 `review.py`**（先前 grep 漏了 `from ..agent.reasoning import execution, review`） |
| T017 死配置 | `platform/config.py` | `agent_reasoning_frames_per_window` 生效（实测 10 → 可覆盖为 24） |

### 期间发现、但不属于本阶段修的问题

1. **`specs/029-extension-contract/contracts/capability-catalog.schema.json` 本身不合法**：
   `$defs.entry.allOf[0].if.properties.required` 被写在 `properties` 里，draft 2020-12
   metaschema 校验会报 `['quality'] is not of type 'object', 'boolean'`。运行时加载器
   不做 metaschema 检查，所以一直没暴露。**本次只做了最小加法（kind 加 `agent`），
  没有顺手改结构**——那是 029 的回归范围。
2. **`review.py` 的误判**：说明"零引用"这类结论必须以**导入语句**为准，
   不能用模块名做词匹配（`review.reason_*` 是 i18n key）。
3. 现有 `tests/unit/test_eyes_tools.py` 与 `test_react_plan.py` 断言的是"3 次"这个
   **数字**；已改为断言**机制**（配置可覆盖、提示词带当前上限）。

### 明确未验证

- 单轮取证从"36 秒"提升到"可配置"之后的**实际覆盖质量**：未跑任何真实视频对比。
- `scan` 覆盖全片时的帧密度是否足够（12 帧 / 20 分钟 ≈ 0.01 fps，只够建目录，不够判断）。
- 历史注入对多轮追问的实际收益：未做 A/B。
- 2 小时视频下的预算与投影行为：**Phase 2B 才涉及**。

---

## Phase B · 内核（T018–T032）

未开始。

## Phase C · 端口（US1）

未开始。

---

## 复现命令

```bash
cd <repo>
.venv/bin/python -m pytest tests/unit tests/contract -q
.venv/bin/python -m pytest tests/integration/test_evidence_budget.py -q
ruff check src tests
.venv/bin/python -m panoptes.cli investigate --video v1 --question "有没有值得看的事"
# 期望：退出码 3，并在 stderr 说明缺 agent/loop/cli_bridge.py
```
