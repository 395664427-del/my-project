# Implementation Plan: 视频/大图并行分析（Video Agent Superpod）

**Branch**: `016-video-agent-superpod` | **Date**: 2026-10-29 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `specs/016-video-agent-superpod/spec.md`（含 2026-10-29 修订）

## Summary

把长视频/大幅影像的"单链路顺序分析"改为**任务内并行执行面**：确定性 L0 免费信号覆盖全片 →
片段级（10–30s）粗扫并行 → 协调器按证据增益挑窗口 → 3–5s 多帧细看 → 只在有明确子问题时派帧级
验证 → 证据合并/覆盖账本/成本账本 → 带缺口的结论。

技术路线（详见 [research.md](./research.md)）：

1. **执行位置**：在既有引擎子进程内做**任务内并行**，不新增平台级子任务队列。平台仍以
   `TaskRunner` → `panoptes.cli` 子进程调用引擎；`task_concurrency` 不变。理由：保留凭证隔离与
   崩溃隔离（`platform/tasks.py` 模块注释已把这两点定为 003 的边界）。
2. **并行单位**：默认片段/块；帧级 worker 只能作为 **L3 升档**（FR-065），由 gap 触发器发起。
3. **两类池**：确定性感知池（线程 + ffmpeg 子进程 + ONNX，默认 `min(8, cpu)`）与视觉池
   （HTTP，默认 4，受每租户速率令牌桶约束）。批处理 = 现有 `llm.client.map_concurrent` 的并发
   池化 + 可选批处理适配器，**不引入 vLLM/第二套模型接入**。
4. **持久化**：运行产物（JSON/JSONL）是唯一事实源；DB 只存运行索引与汇总（V16）。
   引擎子进程拿不到 DB 凭证（`_ENV_PASSTHROUGH` 白名单），这一约束**不得**为了本规格放宽。
5. **证据/覆盖/成本**：复用 012 的 `coverage_v2`、`reasoning/costs.py` 与 `evidence/` 契约；
   本规格只补逐机位/逐 tile 维度与 worker 级明细。两处措辞不一致时以 012 为准。

## Technical Context

**Language/Version**: Python 3.11+（仓库既定；不引入新运行时）

**Primary Dependencies**: 块内复用 `opencv-python` / `numpy` / `Pillow` / `requests` / `pydantic` /
`jsonschema`；感知 worker 复用 `perception/`（ONNX Runtime 为 `perception` extra，缺失时如实
`unavailable`）；模型调用复用 `llm/`（网关、缓存、调用台账、`map_concurrent`）。
**不新增必需依赖**；不引入 rasterio / pyproj / shapely / GDAL / vLLM。

**Storage**:
- 运行产物（事实源）：`var/runs/<task_id>/superpod/{plan.json,tasks.jsonl,events.jsonl,
  results.jsonl,coverage.json,costs.json,summary.json,artifacts/*}`；裁片/tile 经既有 artifacts
  上传与受权读取路径。
- 关系库：新增 **V16** 迁移，仅 3 张表——`superpod_runs`（运行索引/汇总）、
  `superpod_workers`（worker 注册与健康快照）、`superpod_baselines`（同预算基线对比）。
  任务/证据明细**不落库**：按 run_id 从产物读取，避免与 `temporal_segments`/`agent_runs` 形成
  第二套真相。跨运行的明细级 SQL 分析列为 v2 缺口并如实声明。

**Testing**: `pytest`（`tests/unit`、`tests/contract`、`tests/integration`）；契约用 JSON Schema
校验；真实网关与真实长视频不进默认 CI；评测入口 `panoptes superpod eval`。

**Target Platform**: Linux 容器（`docker compose`）；macOS 本地开发。纯 CPU 可跑；GPU 只影响
感知 worker 吞吐，不改变契约。

**Project Type**: 单项目（`src/` + `web/` + `deploy/`），与 001–015 一致。

**Performance Goals**（provisional，SP0 基线登记后回填，见 spec SC-001/013/014）:
- 1 小时 25fps 粗扫：p95 ≤ SP0 串行基线的一半；候选 Recall@k 不低于基线；成本 ≤1.2×。
- 10 分钟视频首条可行动证据 p95 ≤60s（初值）。
- 4K 栅格首批候选 tile p95 ≤30s（初值）。
- 协调/合并开销 ≤ 总成本 15%、≤ 端到端墙钟 10%（SC-012 收紧后按实测判定）。

**Constraints**:
- 宪法载荷档：单次视觉调用 ≤45 帧（标准档）/ ≤90 帧（仅叙事档）；宽度 ≤640px、JPEG q72。
  → L1 默认 1fps × ≤30s = ≤30 帧；若配置 2fps，片段长度必须压到 ≤22s 或拆成两次调用。
- 默认预算上限：≤40 次调用 / ≤400K 输入 token 每分钟视频（宪法性能基线）。1 小时 15s 片段 +
  每段 1 次视觉调用 ≈ 4 次/分钟，安全；全片帧级 fan-out 为 1500 次/分钟，必须走 FR-065 升档。
- 引擎子进程只继承 `_ENV_PASSTHROUGH`；不得向其传 DB/S3 凭证。
- 引擎侧不 import `platform` 的 API/仓储模块；运行期只写产物（DB/S3 凭证不下发到子进程）。

**Scale/Scope**: 单次运行 1 路视频（≤60 分钟）或 1 幅影像（≤200 MP）；默认池 8 感知 + 4 视觉；
并发任务数仍由 `task_concurrency`（默认 1）决定。多机分布式与多协调器 **not in v1**。

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| 原则 | 本规格如何满足 | 验收/证据 |
|---|---|---|
| **I. 证据链优先** | 终端结论只经 `evidence/` 的 Observation/Claim 写入；FR-066 要求 `model_quotes` 与测量并存；合并器拒绝无证据 Claim | 单测：缺原话/缺测量的事件级 Claim 被拒；契约测试校验三要素 |
| **II. 免费信号先行** | FR-061：L0 永远覆盖 100% 时长且不可因预算跳过；调度器把 `L0.scan` 设为所有运行的必选前置 | 集成测试：预算=1 时仍先跑完全片 L0；覆盖账本区分 L0 已扫/未细看 |
| **III. 通用模型优先** | 不新增模型/权重；帧级只作为 L3 升档（FR-065）且必须绑 gap 触发器；批处理不改变模型接口 | 代码审查：无新权重、无第二套网关；单测：帧级节点缺 trigger 即校验失败 |
| **IV. 双语完备** | 新增运行状态、缺口、降级、覆盖、成本、错误文案同批补 zh/en | `i18n` 审计 + SC-015；UI 快照检查 |
| **V. 诚实降级** | FR-014 错误分类、FR-027 `partial` 终态、FR-052 四态区分；降级写 `summary.json.degradations` | 故障注入测试：worker 失败/限流/超时后运行不得为 `succeeded` |
| **VI. 对照组与回归** | FR-062：worker/提示词/模型/参数变更必须附 `gt_v2` 对比；SP0 先建基线再谈加速 | 提交模板检查 + `panoptes eval bench` 门禁 |
| **VII. 场景包边界** | FR-063：平面领域无关，阈值/词表/提示词/判据全部来自 `scenario/packs/` | pack lint：`agent/superpod/` 出现领域词即失败 |
| **VIII. 凭证与密钥** | 复用 `llm/credentials.py` 的既有路径；产物只存模型名/版本，不存密钥；日志脱敏 | 密钥扫描；产物快照断言无 `sk-`/`Bearer` |
| **IX. 不以阶段拒绝任务** | FR-065 显式请求必执行或返回具体 `capability_gap` + 替代路径 | 集成测试：`mode=superpod` + 帧级请求返回计划或结构化缺口，不返回泛化拒绝 |
| **附加·技术栈** | Python/FastAPI/零构建前端/compose/ffmpeg/OpenAI 兼容接口全部不变；无新服务 | 依赖检查：`pyproject.toml` 不变（v1 不新增依赖） |
| **附加·成本基线** | 默认路径 ≤40 次/分钟；超限只能通过 FR-065 的显式升档与预算覆盖 | 成本台账与预算断路器单测 |
| **附加·产品红线** | 不做人脸/车牌/步态/跨机位身份；报告措辞"初步线索/建议人工复核" | 红线用例：请求身份识别返回拒绝与原因 |

**结论**：设计阶段无未解释的宪法冲突。两项"看似越界"的能力（全片帧级 fan-out、自托管批处理）
在本计划中被写成**默认关闭、需显式升档/显式部署、且保留原有接口**的例外，见 Complexity Tracking。

## Project Structure

### Documentation (this feature)

```text
specs/016-video-agent-superpod/
├── plan.md              # 本文件
├── spec.md              # 需求（含 2026-10-29 修订）
├── research.md          # Phase 0：执行位置/粒度/池/批处理/持久化/卫星/并发算术
├── data-model.md        # Phase 1：实体/状态机/校验/V16
├── contracts/           # Phase 1：7 个 JSON Schema + api.md
├── quickstart.md        # Phase 1：可执行验证路径
├── checklists/          # 规格质量清单
└── tasks.md             # Phase 2 output（已生成：114 项，按 US1–US6 分组）
```

### Source Code (repository root)

```text
src/panoptes/
├── agent/
│   └── superpod/                 # 执行面（编排属于"决定做什么"）
│       ├── __init__.py           # 边界：可依赖 perception/retrieval/llm/evidence/geo；
│       │                         # 不依赖 platform API；不含领域词
│       ├── plan.py               # SuperpodPlan：问题/预算/时限 → 不可变计划 + plan_hash
│       ├── graph.py              # TaskGraph：节点类型、依赖、范围、校验（真执行，不是展示图）
│       ├── scheduler.py          # 准入、优先级、deadline、背压、hedge、取消
│       ├── pools.py              # 感知池/视觉池/速率令牌桶/熔断
│       ├── coordinator.py        # 外层循环：评估 → 派 L2/L3 → 停止条件
│       ├── merge.py              # 证据图、去重、冲突保留、Claim 组装
│       ├── coverage.py           # 逐片段/逐 tile/逐机位覆盖账本（复用 reasoning.coverage_v2）
│       ├── costs.py              # worker 级成本明细（复用 reasoning.costs.CostLedger）
│       ├── cache.py              # 确定性 worker 的内容寻址缓存（复用 llm.cache）
│       ├── artifacts.py          # run 目录布局、JSONL 追加、summary 收尾校验与回放
│       ├── contracts.py          # 产物 pydantic 模型（与 contracts/*.json 对齐）
│       ├── sat.py                # 卫星/大图编排（overview → tiles → merge）
│       ├── run.py                # 端到端入口（CLI/引擎模式共用）
│       └── workers/
│           ├── base.py           # Worker 协议、WorkerResult、错误分类、版本
│           ├── registry.py       # 注册表：能力/成本档/延迟画像/确定性/健康
│           ├── l0.py             # 全片免费信号（signals/）
│           ├── index_reuse.py     # 复用 temporal_segments / 索引 / 已登记帧
│           ├── segment.py        # L1 片段：抽帧 + 检测/跟踪 + 活动摘要
│           ├── window.py         # L2 3–5s 多帧视觉调用（8–16 帧/次）
│           ├── frame_verify.py   # L3 帧级验证（绑定子问题 + ROI）
│           └── measure.py        # 确定性测量（几何/间隙/停留，复用 perception/）
├── geo/                          # 新增确定性栅格原子包（无 agent/platform 依赖）
│   ├── raster.py                 # 尺寸/波段/GeoTIFF 标签/分块读取/内存上限
│   ├── tiling.py                 # tile 网格 + overlap + 原点/仿射
│   ├── crs.py                    # 仿射应用；无 CRS 时只输出像素并声明不可比
│   └── merge.py                  # 父图坐标 NMS/WBF、跨 tile 去重
├── platform/
│   ├── superpod.py               # 运行索引（V16）+ 产物读取 + 同形 404
│   ├── tasks.py                  # + `mode == "superpod"` 分支（argv 组装）
│   ├── derive.py                 # + FLOW_STAGE_ORDER["superpod"]
│   ├── agent_api.py              # + mode 白名单 / 对话入口桥
│   └── migrations.py             # + V16
├── capabilities/registry.py      # + superpod.scan / superpod.focus 能力描述
└── cli.py                        # + `superpod run|trace|baseline|eval`

web/app/views/superpod.js         # 运行详情：任务图、worker 状态、覆盖、成本、降级
web/app/views/tasks.js            # 任务页入口链接（不复制阶段顺序，读 API）

tests/
├── unit/test_superpod_*.py       # coverage/graph/scheduler/merge/tiling/costs
├── contract/test_superpod_contracts.py
├── integration/test_superpod_run.py
└── fixtures/superpod/            # 合成 60s 视频 + 假网关 + 4K 栅格

eval/sp_v1.yaml                   # 6 视频 + 4 栅格的冻结评测集（版本化）
scripts/superpod_baseline.py      # SP0 串行/单次基线采集
scripts/superpod_ablate.py        # 粒度/池/批处理/协调器消融
scripts/superpod_report.py        # 指标汇总（FR-047）
scripts/superpod_pool_bench.py    # 池扩展实测（1/2/4/8 线程）
```

**Structure Decision**: 执行面放 `agent/superpod/`（"决定做什么"属于 agent 层，且 `platform` 已在
`agent_api.py` 依赖 agent，不新增反向依赖）；栅格原子能力放新包 `geo/`，与 `perception/` 平级、
只依赖 numpy/Pillow/OpenCV，可被 worker 与 CLI 复用。`platform/` 只做运行索引与 API，不 import
`agent.superpod` 的内部实现（只读产物），避免把调度细节带进网关。

## Complexity Tracking

| 例外 | 为什么需要 | 更简方案为何不够 | 保持合规的护栏 |
|---|---|---|---|
| 全片帧级通用视觉 fan-out（FR-005 / FR-065） | 用户明确要求"每帧一 agent"的极限能力；某些子问题（信号灯颜色、接触边界、OCR）确实需要逐帧确认 | 只做片段级会漏掉单帧级判据；只做片段级又无法验证"堆算力能否换精度" | 默认关闭；只能由 gap 触发器发起；必须声明 ROI/子问题/预算/消融；无 trigger 时 graph 校验直接失败；不进入粗扫路径 |
| 可选自托管批处理适配器（FR-030） | 外部网关限流下，1 小时粗扫的吞吐可能不足；批处理可显著降 p95 | 只靠外部 API 并发：吞吐受供应商配额约束，无法通过扩容 worker 提升 | 默认关闭；必须保持 OpenAI 兼容接口与同一凭证路径；启用需在部署 profile 显式声明；不新增第二套模型接入代码 |

两项都不是宪法 III 的"引入视频专有模型"：没有新权重、没有新模型族，只是执行方式与部署选项。

## 设计与执行模型

### 运行生命周期（S0–S10）

| 阶段 | 动作 | 产物 | 失败语义 |
|---|---|---|---|
| S0 受理 | 读真实时长/帧率/分辨率/帧数；校验租户/授权/配额；估算成本 | `summary.json` 草案 | 元数据读取失败 → `failed`，不用默认 25fps |
| S1 契约 | 问题 → `TaskContract`（范围、题型、可否定性、覆盖要求） | `plan.json.question` | 不可执行 → `capability_gap`（不拒绝用户） |
| S2 计划 | 粒度/池大小/预算/时限 → `SuperpodPlan` + `plan_hash` | `plan.json` | 预算不足以覆盖全片 → 先给抽样计划待确认 |
| S3 建图 | 生成 `TaskGraph`（L0 必选 → L1 分片 → 可选 L2/L3 → merge） | `tasks.jsonl`（初始） | 图校验失败 → `failed`（含具体节点） |
| S4 调度 | 准入、优先级、背压、hedge、取消 | `events.jsonl` | 限流 → 排队/降档并记录 |
| S5 粗扫 | L0 全片 + L1 片段并行（含索引复用） | `results.jsonl`（L0/L1） | 片段失败 → 缺口，不写"未检出" |
| S6 协调 | 评估候选、信息增益、覆盖增量；决定 L2/L3 或停止 | `events.jsonl`（decision） | 边际增益不足 → 停止并声明 |
| S7 细看 | L2 多帧 + L3 帧级验证（带 ROI/子问题） | `results.jsonl`（L2/L3） | 解析失败 → `parse_error`，不静默 |
| S8 合并 | 去重、冲突保留、覆盖合并（并集/最弱）、Claim | `coverage.json` + Claims | 无测量支持的 `confirmed` → 降为 `suspected` |
| S9 报告 | 双语摘要 + 缺口 + 成本 + 降级 + 引用 | `summary.json` + 前端视图 | 部分完成 → `partial` |
| S10 收尾 | 账本汇总校验（总额=明细）、索引回写、缓存落盘 | `costs.json` | 对不上 → `failed`（内部一致性错误） |

**与 012 的关键区别**：012 的 `TaskGraph` 目前是展示物（`reasoning/execution.py` 在
`core.handle_turn` 之后把节点一律标完成）。本规格的图**逐节点真执行**：节点状态、attempts、
worker、耗时、成本都来自真实调度，前端读到的"进行中"必须对应真实在飞任务。

### 调度策略（v1）

- **准入**：`estimate(plan) = Σ node.est_cost / est_wall`，用注册表的 p50/p95 与当前池大小估算
  （Little's law，见 research §7）。超预算 → 先降档（减 L2 窗口/降 fps）再排队，不静默超支。
- **优先级**：`priority = activity_score × expected_gain / est_cost`；L0 与 L1 固定最高，L2 次之，
  L3 只由子问题触发。
- **背压**：有界队列（默认 `2 × pool_size`）；队列满时停止生成新节点，不堆积 future。
- **Hedge**：仅当任务超过该 worker 的 p95 且池空闲 ≥50% 时克隆一次；克隆结果按
  `(node_kind, scope, worker_version, input_hash)` 去重；饱和区间不 hedge（SC-005 收紧）。
- **取消**：停止派发新节点；在飞 HTTP 调用不强制中断（记录结果与费用）；运行终态 `cancelled`。

### 覆盖与证据

- 覆盖条目：`(scope_kind ∈ {video,segment,window,frame,tile}, scope_id, t0,t1, level, camera_id,
  frames_seen, frames_dedup, max_gap_s, negative_finding_id)`。
- 合并：时间取并集、`level` 取最弱（`fine` > `index_only` > `unscanned`）；逐机位/逐 tile 分别算，
  不用总百分比掩盖。
- 否定：`not_found` 必须挂负发现且 scope 内每段 ≥`index_only`；否则只能 `undetermined`。
- Claim：`confirmed` 需要 `fine` 覆盖 + 测量或 ≥2 条独立证据 + `model_quotes`；冲突双方保留。

### 成本

- 每条 worker 结果写一条成本明细：`kind(model|perception|retrieval|memory)`, `calls`, `input_tokens`,
  `output_tokens`, `frames`, `amount`, `amount_status ∈ {exact, estimated, unavailable}`。
- 未知金额写 `null`（不是 0）；收尾断言 `sum(details) == total`，不等即 `failed`。
- 运行前预估用注册表 + 本租户最近 20 次同 worker 的 EWMA；预估与实测差异进 `summary.json`。

### 失败分类与终态

| 分类 | 触发 | 运行后果 |
|---|---|---|
| `unavailable` | 权重/模型/网关缺失 | 节点 `skipped`，覆盖标缺口，运行可 `partial` |
| `rate_limited` | 429/配额 | 退避重排；持续则降档 |
| `timeout` | deadline/单次超时 | 重试 1 次 → `failed` 节点；hedge 可选 |
| `parse_error` | 输出不可解析 | `failed` 节点（不重试超过 1 次），不写"没有" |
| `budget_exceeded` | 预算触顶 | 停止派发，运行 `partial` |
| `cancelled` | 用户取消 | 停止派发，运行 `cancelled` |

运行终态：`succeeded`（无缺口）/ `partial`（有缺口且已声明）/ `failed`（无可用结果或内部不一致）/
`cancelled`。**不存在 "succeeded 但有未完成任务"**（SC-007）。

## 数据与持久化

- 事实源 = 产物目录；DB 只做索引（V16）：
  - `superpod_runs(run_id, tenant_id, user_id, task_id, media_kind, media_id, mode, plan_hash, status,
    budget_json, deadline_at, started_at, finished_at, cost_total, cost_status,
    coverage_summary_json, degradations_json, error)`
  - `superpod_workers(worker_id, version, kind, deterministic, cost_tier, latency_p50_ms,
    latency_p95_ms, health, enabled, updated_at)`
  - `superpod_baselines(run_id, baseline_kind, metrics_json, created_at)`
- 索引与产物不一致时以产物为准，并在 API 响应里带 `index_stale=true`（不静默修补）。
- 详细字段、校验与状态机见 [data-model.md](./data-model.md)；对外形状见
  [contracts/](./contracts/)。

## API / CLI / 前端

**API**（全部要求会话鉴权；跨租户/跨用户与不存在同形 404）：

| 方法 | 路径 | 用途 |
|---|---|---|
| POST | `/api/superpod/runs` | 受理：media_id / question / time_range / deadline_s / budget / granularity |
| GET | `/api/superpod/runs/{id}` | 状态、汇总、覆盖、成本、降级 |
| GET | `/api/superpod/runs/{id}/tasks` | 分页任务图与 worker 状态（读产物） |
| GET | `/api/superpod/runs/{id}/coverage` | 覆盖账本（逐片段/逐 tile/逐机位） |
| GET | `/api/superpod/runs/{id}/baseline` | 同预算基线对比（无基线时 404 + 具体缺口） |
| POST | `/api/superpod/runs/{id}/cancel` | 取消（幂等） |
| GET | `/api/superpod/capabilities` | worker 注册表、健康、批处理支持与否 |

对话入口：`/api/agent/chat` 的 `mode` 白名单加入 `superpod`；统计/监测分支的既有写法
（先写 RunRecord 再提交队列）照搬，不新造路径。

**CLI**：`panoptes superpod run|trace|baseline|eval`；`run` 支持 `--deadline-s`、`--budget-calls`、
`--budget-tokens`、`--granularity segment|3s|1s|frame`、`--index reuse|off`、`--json`。
**平台 argv**：`platform/tasks.py` 增加 `elif task["mode"] == "superpod"` 分支，参数与 013/014 同构
（`--out`、`--pack`、`--lang`、`--progress-file`、`--call-log`）。

**前端**：新增 `web/app/views/superpod.js`（运行详情：任务图/池利用率/覆盖热区/成本/降级/引用），
`tasks.js` 只加跳转；阶段顺序读 `derive.FLOW_STAGE_ORDER["superpod"]`，前端不复制一份。

## 阶段计划（SP0–SP4）

| 阶段 | 范围 | 主要交付 | 退出闸门 |
|---|---|---|---|
| **SP0 地基** | 无并行 | V16、7 个契约、`eval/sp_v1.yaml` 骨架、`superpod baseline` 串行采集、`coverage`/`costs` 适配、单测 | 契约测试全绿；基线数字登记进 `specs/016.../validation.md`；未达标前不得宣称加速 |
| **SP1 粗扫**（US1+US3） | L0/L1 + 感知池 + 准入 | `plan/graph/scheduler/pools`、`workers/l0|segment|index_reuse`、`run.py`、CLI、API 读、运行索引、阶段顺序 | 60s/10min/1h 三段视频跑通；L0 覆盖 100%；未覆盖写法 100% 正确；预算/时限降档可复现 |
| **SP2 细看**（US2） | L2/L3 + 合并 | `workers/window|frame_verify|measure`、`merge.py`、冲突保留、`model_quotes`、Claim/覆盖联动 | 已知接触时刻误差 ≤0.2s 或 ≤1 采样帧；无测量 `confirmed`=0；帧级必须带子问题 |
| **SP3 卫星**（US4） | 栅格 | `geo/*`、`sat.py`、tile 覆盖、坐标合并、8K 内存上限 | 跨 tile 重复 ≤5%；坐标误差 ≤1 tile px；无 CRS 只出像素坐标 |
| **SP4 收口**（US5+US6） | 韧性/可审计 | hedge/背压/熔断、回放、基线对比 UI、粒度/池化/协调器消融、发布门禁 | SC-005（≤70% 利用率）/SC-009/SC-011/SC-019 达标或如实未达标 |

依赖顺序：SP0 → SP1 → SP2 → SP3；SP4 的观测与回放可在 SP1 后并行起步，但消融必须等 SP2 完成。

## Testing Strategy

- **unit**：覆盖代数（并集/最弱/逐机位）、图校验（缺 trigger 的帧级节点被拒）、准入与降档、
  hedge 去重、tile 坐标与跨 tile 合并、成本总额一致性、L0 必选。
- **contract**：5 个 JSON Schema 的正/负样例；RunRecord 读取白名单包含新字段；API 形状。
- **integration**：合成 60s 视频 + 假网关（可注入慢/429/坏 JSON）；取消；预算=1；worker 崩溃；
  断言"未覆盖"不写成"没有"、`partial` 不被显示为成功。
- **eval**：`sp_v1` 粒度/池化/协调器消融；`gt_v2` 回归作为任何提示词/参数变更的门禁。
- **fixture 纪律**：合成结果只能证明契约与降级路径，**不得**作为召回/精度结论（与 008/012 一致）。

## Migration & Rollback

- V16 只增表，不改既有表；回滚 = 停用 `PANOPTES_SUPERPOD`（默认 off 直到 SP1 出口）+ 保留表。
- 运行产物目录新增子目录，不影响 001–015 的解析；旧任务无产物时 API 返回 `not_found` 而非 500。
- 灰度：先 CLI，再平台 `mode=superpod`，最后对话入口；每一步都有独立回退开关。

## Dependencies & Boundaries

- **012**：覆盖/记忆/成本/停止条件以 012 为准（FR-100/101/104/106）；016 只做执行面与逐机位/
  逐 tile 扩展。012 的 SC-021–SC-027 缺陷未关闭前，superpod 的对比数字同样只能标"缺陷基线"。
- **004**：索引复用（FR-064）读 `temporal_segments`/索引状态；不复制索引实现。
- **008/013/014**：确定性 worker 的首批实现（检测/跟踪/测量/统计/区域）。
- **011**：能力注册表加 `superpod.scan`/`superpod.focus`；不在 011 的 A0–A4 里新增档位。
- **015**：节点契约（`superpod.scan`/`superpod.focus`）列为 **后续增量**；015 无 plan/tasks 前，
  016 以内部模式发布，不阻塞。
- **006**：评测集与回归门禁由 006 承接。
- **not in v1**：多协调器分片、分布式任务队列、COG/重投影、vLLM 默认部署、实时流。

## Risks

| 风险 | 影响 | 缓解 |
|---|---|---|
| 网关吞吐低于预期，池越大越慢 | 加速不成立 | SP0 先测吞吐；准入按真实 EWMA；池上限可配；如实报"未加速" |
| 线程 + GIL 让感知池无收益 | 粗扫不提速 | 解码走 ffmpeg 子进程、ONNX 释放 GIL；SP0 做 1/2/4/8 线程实测，必要时切进程池 |
| 覆盖语义再次漂移 | 结论不可信 | 复用 012 `coverage_v2` + 单测门禁；016 只加维度不改代数 |
| 产物即事实源导致跨运行分析弱 | 运维查询受限 | v1 明确声明；汇总进 DB；明细按需读产物 |
| 帧级能力被误用为默认 | 成本爆炸 | 图校验 + 默认关闭 + 预算确认 + 消融记录 |
| 卫星无 CRS 却给地理坐标 | 误导性结论 | FR-067 + 契约层校验（affine 缺失即禁止 geo 字段） |
| 与 012 的停止条件/成本措辞分叉 | 两套真相 | 016 规范性引用 012；评审清单检查重复定义 |

## Post-Design Constitution Check

Phase 1 产物（data-model/contracts/quickstart）复核后：

- 覆盖条目带 `camera_id` 与 `level` 枚举，否定必须挂负发现 → 不削弱 I/II。
- 帧级节点契约强制 `sub_question` + `roi` + `trigger` 三字段，缺失即 schema 校验失败 → III/IX 守住。
- `worker-result` 契约强制 `model_quotes`（模型型 worker）→ I 守住。
- 产物中不出现密钥、路径、永久签名 URL；API 只回受权地址 → VIII 守住。
- 成本契约 `amount_status` 三态 + 总额断言 → 附加成本基线守住。

**结论**：无新增未解释冲突，可进入 `$speckit-tasks`。
