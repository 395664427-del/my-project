# Quickstart · 030 场景 Playbook 与动态工作流

本文件是**可复现的验证指南**，不是实现代码。分两段：
**A. 今天就能跑（M0 已落地）**、**B. 后端接上后（M1–M5 预留，当前会 404）**。
不要跳过 A 直接照 B 的 curl 结果做结论。

---

## 0. 前置

```bash
cd /Users/jameswang/Desktop/AIVideoPlatform
python3 --version          # 3.11+
.venv/bin/python --version # 仓库若已有 venv，优先用 .venv/bin/python
ruff --version
```

依赖已存在（pydantic v2 / PyYAML / FastAPI），**不需要新增包**。
文档出图另需 `mmdc`（已安装：`which mmdc`）；它不进运行时依赖。

---

## A. 今天就能跑（M0）

### A1. 校验 IR schema + 6 份内置 Playbook

```bash
.venv/bin/python - <<'PY'
from panoptes.scenario.playbooks import loader
for pack_id in loader.list_builtin():
    flow = loader.load_builtin(pack_id)
    print(f"{pack_id:16s} {flow.flow_id:24s} v{flow.version}  nodes={len(flow.nodes):2d}  "
          f"ceiling={flow.claim_ceiling}  hash={flow.semantic_hash()[:12]}")
PY
```

**期望**：6 行全部打印，`hash` 每次运行一致；没有任何异常。

### A2. 跑校验器与 SOP lint

```bash
.venv/bin/python - <<'PY'
from panoptes.scenario.playbooks import loader
from panoptes.agent.playbook import validate, lint
flow = loader.load_builtin("traffic")
issues = validate.validate_flow(flow) + lint.sop_lint(flow)
for i in issues:
    print(i.severity, i.code, i.node_id, i.zh)
print("publishable:", validate.publishable(issues))
PY
```

**期望**：`publishable: True`（6 份内置 YAML 均通过）；若出现 `capability_gap`，检查节点注册表是否加载。

### A3. 编译执行计划

```bash
.venv/bin/python - <<'PY'
from panoptes.scenario.playbooks import loader
from panoptes.agent.playbook import compile as pb_compile
plan = pb_compile.compile_flow(loader.load_builtin("rail_intrusion"))
print(plan.as_dict())
PY
```

**期望**：`levels` 按 `needs` 深度分层，`budgets` 与 YAML 一致，`ir_hash` 稳定。

### A4. 跑最小解释器（无真实 handler 时应诚实降级）

```bash
.venv/bin/python - <<'PY'
from panoptes.scenario.playbooks import loader
from panoptes.agent.playbook.execute import execute_flow
trace = execute_flow(loader.load_builtin("traffic"), context={"video": {"id": "demo"}})
print(trace.as_dict())
PY
```

**期望**：`skill.traffic` 等节点因 **未注册真实 handler** 返回 `handler_missing`；
按 `on_failure` 标 `degraded` 或 `failed`，**不得**显示 `ok`。这是当前的真边界（T017 未做）。

### A5. 单测 + 契约测

```bash
.venv/bin/python -m pytest tests/unit/test_playbook_schema.py \
  tests/unit/test_playbook_lint.py tests/unit/test_playbook_loader.py \
  tests/unit/test_playbook_compile.py tests/unit/test_playbook_execute.py \
  tests/unit/test_node_registry.py tests/contract/test_playbook_contract.py -q
```

**期望**：全绿（M0 为 40 passed）。

### A6. 重新导出 JSON Schema（模型是源、schema 是产物）

```bash
.venv/bin/python scripts/export_playbook_contracts.py
git diff --stat specs/030-scenario-playbook/contracts/
```

**期望**：无 diff（或仅本次有意变更）；有 drift 说明模型改了没重导。

### A7. 打开前端设计页

```bash
.venv/bin/python web/server.py 8010
```

浏览器打开：<http://127.0.0.1:8010/web/playbook.html>

**期望**：页面显示 3 种模式、6 个包、6 个检查器 tab、版本切换、浅色 harness 输入坞；
顶部有「示例数据」徽章（当前未接后端）。**必须 HTTP 打开**，`file://` 会因 ES module CORS 白屏。

操作验证：
1. 左栏切包 → 画布/检查器跟着变；
2. 点节点 → 右栏「解释」显示 rationale / acceptance / on_failure；
3. 切 `v1.2 / v1.1 / v1.0` → `report` 节点在 v1.2 显示 `checkpoint · 人工确认`，旧版本恢复普通报告；
4. 顶栏最左 panel 按钮 → 左导航收起/展开，刷新后保持（localStorage）；
5. 底部输入坞输入一句话 → 发送 → 状态行 1.6s 模拟后台 → 右栏出现补丁预览（**模拟，不落库**）。

### A8. 生成/校验全部流程图

```bash
cd specs/030-scenario-playbook/design/flows
for f in *.mmd; do
  mmdc -i "$f" -o "${f%.mmd}.svg" -c mermaid-config.json -C archify-light.css -b "#F6F7FA" || echo "FAIL $f"
done
ls -lh *.svg | awk '{print $5, $9}'
```

浏览器打开 `specs/030-scenario-playbook/design/flows.html`（离线画廊）。
**期望**：13 张图全部渲染，无 `Syntax error`；SVG > 5KB 且含中文。

---

## B. 后端接上后（M1–M5，当前未实现）

> 以下端点当前**不存在**（`/api/playbooks` 会 404）。先看 §A；不要用下面的示例声称已可用。

### B1. 启动（同前）

```bash
.venv/bin/python web/server.py 8010
# 或项目既有启动方式；鉴权沿用 003 登录态
```

### B2. 登录拿 Cookie（沿用 003）

```bash
curl -s -c /tmp/pb.cookies -H 'Content-Type: application/json' \
  -d '{"email":"admin@example.com","password":"…"}' \
  http://127.0.0.1:8010/api/auth/login
```

（真实账号见本机 `var/`，**不要**把密码写进脚本/日志。）

### B3. 读 IR

```bash
curl -s -b /tmp/pb.cookies 'http://127.0.0.1:8010/api/playbooks'
curl -s -b /tmp/pb.cookies 'http://127.0.0.1:8010/api/playbooks/traffic.collision?version=1.0.0'
curl -s -b /tmp/pb.cookies 'http://127.0.0.1:8010/api/playbooks/traffic.collision/text?lang=zh'
```

**期望**：列表带 `flow_id / pack_id / live_version / maturity / status`；IR 字段与 `packflow@1` 一致；
`text` 由 IR 生成、双语。

### B4. 校验 / dry-run

```bash
curl -s -b /tmp/pb.cookies -H 'Content-Type: application/json' \
  -d '{}' 'http://127.0.0.1:8010/api/playbooks/traffic.collision/validate'
curl -s -b /tmp/pb.cookies -H 'Content-Type: application/json' \
  -d '{"sample_video_id":"v_demo"}' \
  'http://127.0.0.1:8010/api/playbooks/traffic.collision/dry-run'
```

**期望**：`validate` 返回 `issues[]`（`code/severity/node_id/field/zh/en/fix`），阻断项非空时
`publishable=false`；`dry-run` **零模型调用**，返回计划层级、预计 calls/frames/cost。

### B5. harness：一句话改流程

```bash
JOB=$(curl -s -b /tmp/pb.cookies -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: demo-1' \
  -d '{"instruction":"把最后的报告步骤改成需要人工确认","base_version":"1.2.0"}' \
  'http://127.0.0.1:8010/api/playbooks/traffic.collision/harness/instructions' | jq -r .job_id)

curl -s -b /tmp/pb.cookies \
  "http://127.0.0.1:8010/api/playbooks/traffic.collision/harness/jobs/$JOB" | jq

curl -s -b /tmp/pb.cookies -H 'Content-Type: application/json' \
  -H 'If-Match: <base_semantic_hash>' -d '{"confirm_high_risk":false}' \
  "http://127.0.0.1:8010/api/playbooks/traffic.collision/harness/jobs/$JOB/apply" | jq
```

**期望**：作业阶段 `read_ir→generate_patch→validate→dry_run→diff`；
补丁为 `rename + set checkpoint`；`If-Match` 不匹配返回 **409** 且带当前哈希；
非法指令/越权字段返回 **422**，不落库。

### B6. 运行 + trace

```bash
RUN=$(curl -s -b /tmp/pb.cookies -H 'Content-Type: application/json' \
  -d '{"video_id":"v_demo","mode":"pipeline"}' \
  'http://127.0.0.1:8010/api/playbooks/traffic.collision/runs' | jq -r .run_id)

curl -s -b /tmp/pb.cookies \
  "http://127.0.0.1:8010/api/playbooks/traffic.collision/runs/$RUN" | jq

# SSE 必须显式 Accept，否则是 JSON 快照（防工作台卡死）
curl -s -N -H 'Accept: text/event-stream' \
  "http://127.0.0.1:8010/api/playbooks/traffic.collision/runs/$RUN/events"
```

**期望**：trace 含 `plan_recorded / node.started / node.finished / plan_executed / flow.finished`；
覆盖字段列出未看区间；降级/失败可见。

### B7. 版本 / 发布 / 回滚 / 影子

```bash
curl -s -b /tmp/pb.cookies 'http://127.0.0.1:8010/api/playbooks/traffic.collision/versions' | jq
curl -s -b /tmp/pb.cookies -H 'Content-Type: application/json' \
  -d '{"maturity":"shadow","review_note":"灰度"}' \
  'http://127.0.0.1:8010/api/playbooks/traffic.collision/versions/1.2.1/publish' | jq
curl -s -b /tmp/pb.cookies -H 'Content-Type: application/json' -d '{}' \
  'http://127.0.0.1:8010/api/playbooks/traffic.collision/versions/1.2.0/rollback' | jq
```

**期望**：发布移动 live 指针；运行中任务 pin 不变；回滚只影响新任务；审计有记录。

### B8. 数据集评测

```bash
curl -s -b /tmp/pb.cookies 'http://127.0.0.1:8010/api/playbooks/datasets' | jq
curl -s -b /tmp/pb.cookies -H 'Content-Type: application/json' \
  -d '{"dataset_id":"ds_road_v1","version":"1.2.0","mode":"pipeline"}' \
  'http://127.0.0.1:8010/api/playbooks/traffic.collision/evals' | jq
```

**期望**：无 GT 数据集返回 `gt_status=missing`，指标只含覆盖/成本/时延，逐样本可进 trace。

### B9. CLI

```bash
panoptes playbook list
panoptes playbook validate traffic.collision --json
panoptes playbook dry-run traffic.collision --video v_demo
panoptes playbook run traffic.collision --video v_demo --mode pipeline
```

**期望**：与 HTTP 同结果；`validate` 不可发布时退出码非 0。

---

## C. 故障排查

| 现象 | 原因 | 处理 |
|---|---|---|
| 页面白屏 + CORS 报错 | 用 `file://` 打开 | 用 `python3 web/server.py 8010` 走 HTTP |
| 页面一直「示例数据」 | 后端未实现 `/api/playbooks` | 正常；M2 后才消失 |
| `handler_missing` | `skill.*` 真实 handler 未接 | 预期（T017）；不要当成功 |
| `pack_no_implementation` | 外部包只有声明没有 Python 实现 | 029 已知边界；不回退默认包 |
| SSE 请求不结束 | 未显式 `Accept: text/event-stream` 却落进流分支 | 前端默认走 JSON 快照；检查请求头 |
| `409 conflict` | `If-Match` 用了旧哈希 | 重新 GET 拿 `semantic_hash` 再重试 |
| mmdc 报语法错 | Mermaid 版本/标签含 `（）` 未转义 | 用引号包裹标签；`mmdc -i x.mmd` 单跑定位 |
| 全量测试有 1 个失败 | 既有 `test_player_package` schema 漂移 | 与本特性无关；不要宣称全量绿 |

---

## D. 验收清单（M0 当前可勾）

- [ ] A1 6 个内置包可加载，哈希稳定
- [ ] A2 validate + lint 可发布
- [ ] A3 compile 分层/预算正确
- [ ] A4 缺 handler 时诚实降级（不是 ok）
- [ ] A5 单测/契约测全绿
- [ ] A6 schema 无 drift
- [ ] A7 页面 3 模式 / 6 tabs / 版本切换 / 左导航收缩 / 输入坞可用（演示数据）
- [ ] A8 13 张图全部渲染，`flows.html` 离线可开
- [ ] 所有新增可见字符串 zh/en
- [ ] `ruff check src tests` 通过
