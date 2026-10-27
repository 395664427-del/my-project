# Quickstart · Agentic Video Platform（011）

> Phase 1 验收指南。命令是**目标形态**：Phase 2–4 落地后应可直接执行；当前未实现的步骤会
> 明确标“尚未实现”，不得用旧行为冒充。所有命令默认零真实 token，除非显式 `--allow-cost`。

## 0. 前置

```bash
cd /Users/jameswang/Desktop/AIVideoPlatform
.venv/bin/python -V                 # >= 3.11
.venv/bin/pytest tests/unit -q      # 基线
.venv/bin/pytest tests/contract -q  # schema/契约
```

准备：

- 一段已入库视频（示例 `v_demo`）或本地文件；
- 一个可用的模型档案（对话/意图用 fast，复杂计划用 strong）；没有模型时验证诚实降级；
- 可选：`PANOPTES_AGENT_WEB_SEARCH/FETCH`、MCP/A2A interop extra（默认 cloud/on-prem 镜像安装，
  最小边缘可裁剪）；
- 不要把真实 Key 写入命令历史/报告；使用平台模型档案或环境变量。

## 1. 契约与兼容

```bash
.venv/bin/pytest tests/contract -q
.venv/bin/python - <<'PY'
import json, jsonschema
from pathlib import Path
schema = json.loads(Path("specs/011-agentic-video-platform/contracts/observation.schema.json").read_text())
jsonschema.validate({
  "observation_id": "obs_demo1",
  "tenant_id": "t1", "user_id": "u1",
  "source": {"type": "video", "id": "v_demo"},
  "time": {"start_s": 12.0, "end_s": 13.0, "timezone": "Asia/Shanghai", "alignment": "exact"},
  "modality": "visual",
  "content": {"summary": {"zh": "画面左上白色 MPV", "en": "white MPV at upper left"}},
  "method": {"capability_id": "perception.detect", "version": "1.0.0"},
  "confidence": {"score": 0.8, "calibrated": False, "source": "model"},
  "created_at": "2026-10-23T12:00:00Z"
}, schema)
print("observation schema ok")
PY
```

验收：

- Observation/Claim/Capability/PackManifest/Recipe/RunRecord/UISpec schema 均可校验；
- Event v3 历史事件仍可读；v3→v4→v3 往返不丢双语/证据/局限；
- 缺 `en`/`zh` 的文本必须校验失败。

## 2. A0 直接回答（不创建任务）

```bash
panoptes agent ask "这个平台支持哪些视频分析？" --json
```

预期：

- `level=A0`，`status=answered`；
- `evidence_coverage.watched_frames=0`，明确“未查看视频”；
- 不创建分析任务、不跑 P0–P6；
- 若模型不可用：`model_not_configured`/`capability_unavailable`，仍给平台使用引导，不假装分析。

## 3. A1 检索回答

```bash
panoptes agent ask "找白色面包车" --json
panoptes agent ask "上周有哪些交通事故" --json
```

预期：

- `level=A1`；`search_videos`/事件检索被调用；
- 命中含来源、时刻、分档、依据、citation；
- `evidence_coverage.searched_scope` 明确检索范围；
- 索引不可用 → `index_unavailable`，不是“没有找到”；
- 命中“相似”必须标明不是“同一目标”。

## 4. A2 轻量观察（指定帧/片段）

```bash
panoptes agent ask "12 到 14 秒画面里写的什么？" --video v_demo --json
panoptes agent ask "画面里大概有几个人？" --video v_demo --json
```

预期：

- `level=A2`；只对指定帧/短片段做 OCR/VQA；
- `evidence_coverage` 列出实际观察的帧/片段；
- 回答明确“只看了这些帧”，不声称看完整段视频；
- 不允许 A2 输出 `confirmed collision` 等事件定性；事件级问题应升级到 A3。

## 5. A3 深度分析：计划 → 确认 → 证据 → 报告

```bash
# 5.1 先拿计划（不执行）
panoptes agent ask "这个视频里有没有交通事故？" --video v_demo --json > /tmp/plan.json

# 5.2 检查计划字段
python - <<'PY'
import json
p=json.load(open('/tmp/plan.json'))
assert p["level"] == "A3"
assert p["status"] == "awaiting_confirmation"
assert p["plan"]["estimated_cost"]["calls"] > 0
assert "data_boundary" in p["plan"]
assert p["plan"]["steps"]
print("plan ok", p["plan"]["plan_id"])
PY

# 5.3 确认并执行（目标命令）
panoptes agent confirm --plan "$(python -c 'import json;print(json.load(open("/tmp/plan.json"))["plan"]["plan_id"])')" \
  --confirmation "$(python -c 'import json;print(json.load(open("/tmp/plan.json"))["confirmation"]["confirmation_id"])')"

# 5.4 跟踪状态
panoptes agent status run_... --follow

# 5.5 读取报告与证据
panoptes agent report run_... --format json
panoptes agent evidence obs_...
```

预期：

- 未确认前不创建任务/不调用模型；
- 计划包含范围、步骤、成本、时长、数据边界、降级风险；
- 运行中 SSE 显示阶段/步骤/成本/降级；
- 报告每条 Claim 带 citation；confirmed 至少两个独立证据（或 pack 例外 + 理由）；
- 测量与模型冲突时并列呈现，测量优先；
- 无模型/超时/预算不足 → 明确失败/降级，不写成“未检出”。

## 6. A4 多视频调查

```bash
panoptes agent ask "把这三段视频串起来，看看同一辆车可能的移动路线" \
  --video v_a --video v_b --video v_c --time-range "2026-10-20T08:00/2026-10-20T09:00" --json
```

预期：

- 统一时间线、每段视频的时间基准/时区/对齐误差；
- 候选关联标“外观相似线索，非身份结论”；
- 摄像头覆盖缺口/未解释时段显式列出；
- 不输出人脸/车牌身份确认或跨摄像头身份追踪；
- 需要确认后才执行；报告为 Dossier。

## 7. Pack / Recipe 干跑

```bash
panoptes agent packs --json
panoptes agent recipes --pack traffic_accident --json
panoptes agent plan --video v_demo --question "有没有交通事故" --dry-run --json
```

预期：

- traffic pack 的版本/成熟度/评测集可见；
- Recipe 是声明式 DAG；步骤引用能力，预算/检查点/失败策略可见；
- `--dry-run` 不调用模型、不写证据；只校验包/recipe/能力可用性；
- 未评测的 pack 标 `draft/shadow`，不得对外宣称指标；
- 第二个领域（crowd/water_level）只加 pack+recipe+eval，不改核心。

## 8. MCP / A2A

```bash
# MCP 工具列表（目标命令；需 interop extra）
panoptes mcp list-tools --json

# 通过 MCP 发起分析：必须返回确认要求，而不是直接执行
panoptes mcp call start_analysis --video v_demo --question "有没有交通事故" --json
```

预期：

- 工具 schema 与 `contracts/agent-api.md` 一致；
- `start_analysis` 返回 `confirmation_required` + 令牌；
- 未安装 interop extra → `capability_unavailable`，不假装可用；
- A2A `input-required` 状态可见；外部内容不执行指令。

## 9. 诚实降级

```bash
# 无模型档案
PANOPTES_MODEL_PROFILE=missing panoptes agent ask "有没有事故？" --video v_demo --json

# 索引不可用（或指向不可达检索服务）
panoptes agent ask "找白色面包车" --json

# 预算极低
PANOPTES_MAX_CALLS=1 panoptes agent ask "有没有事故？" --video v_demo --json
```

预期：

- 分别返回 `model_not_configured` / `index_unavailable` / `budget_exceeded`；
- 不创建成功任务、不伪造报告；
- 运行记录含 `degradations[]` 与已尝试路径；
- UI/CLI 显示“发生了什么/为什么/下一步”。

## 10. 回归与 Web

```bash
.venv/bin/pytest tests/unit -q
.venv/bin/pytest tests/integration tests/contract -q
.venv/bin/python web/tools/smoke.py
```

回归：

- `gt_v2` 五段种子：traffic pack 迁移前后指标不劣化；
- 提示词/模型/参数变更必须附对比表；
- Web 双语无缺翻、零控制台报错、计划/证据卡可渲染；
- 新事件/Claim/引用契约测试全绿。

## 11. 验收对照

| 场景 | 对应 SC |
|---|---|
| A0/A1/A2 简单问题不跑全管线 | SC-001、SC-016 |
| 证据 citation 可解析 | SC-002、SC-020 |
| Pack 零核心改动 | SC-003 |
| Web/CLI/API/MCP 对等 | SC-004 |
| 检索 Top-5 | SC-005 |
| 预警/人工复核 | SC-006、SC-017 |
| 部署/边缘 | SC-007 |
| 诚实降级 | SC-008 |
| 写操作确认 | SC-009、SC-021 |
| 租户隔离 | SC-010 |
| 可复现 | SC-011 |
| 黄金路径 | SC-012 |
| 双语 | SC-013 |
| 预算 | SC-014 |
| 任务成功 | SC-015 |
| 能力路由记录 | SC-018 |
| 重规划 diff | SC-019 |

## 12. 实现状态（2026-10-23）

**已实现**（有代码与测试）：

- 统一入口 `POST /api/agent/chat`：意图 → Answer Ladder → A0/A1/A2 直接回答 / A3/A4 计划+确认；
  A0 声明“未查看视频”，A1 区分不可用与无结果，A2 只观察指定帧，确认前不建任务。
- 证据链：Observation/Claim/Citation 持久化、独立证据门槛、测量优先、引用解析与租户隔离。
- Packet/Recipe：traffic/water_level 两个 manifest、声明式 DAG 执行器、预算/检查点/失败策略、
  dry-run、成熟度逐级 promote 与回滚、扩展注册（只登记元数据）。
- 能力清单与路由：10 个能力描述、真实 health、`quality=unknown`、路由候选/选择/降级链记录。
- Event v4 适配、SSE 运行事件、RunRecord 复现包、预警状态机/反馈/通知脱敏、
  多视频时间线/候选关联/覆盖缺口、部署 profile 与边缘冲突保留、MCP/A2A 最小适配器。
- Web：对话答案/计划/确认卡、预警复核队列；CLI：`panoptes agent ...`；A2UI 安全渲染器。

**任务已完成（137/137），但以下是必须如实保留的未验证边界**：

- A3 确认后仍提交既有 P0–P6 任务；Recipe 的逐步执行尚未替换整条交通管线（`agent_steps` 只记录
  计划/步骤摘要，不驱动引擎内部阶段）。
- MCP/A2A 是最小 JSON-RPC 实现，没有官方 SDK 互通与多副本 SSE。
- 边缘只做冲突合并测试，没有真实节点 24 小时断网/恢复演练。
- `gt_v2` 5 段种子只够回归对照；SC-005/015/016 的 100 查询/20 黄金路径/证据覆盖集尚未冻结，
  `eval/agent_baseline.json` 明确标为不足。
- 没有真实模型网关的 A3 端到端回归；`quality` 一律 `unknown`，不得宣称准确率。

验收命令见 §10；完整记录见 [validation.md](validation.md)。
