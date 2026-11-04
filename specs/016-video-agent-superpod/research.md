# Research: 视频/大图并行分析（Video Agent Superpod）

**Date**: 2026-10-29 | **Spec**: [spec.md](./spec.md) | **Plan**: [plan.md](./plan.md)

本文件回答 plan 中 Technical Context 的全部未知项，并把"堆算力是否能换速度/精度"拆成可算的数字。
文献全表与引用见 [`docs/agentic-video-platform/video-agent-superpod.md`](../../docs/agentic-video-platform/video-agent-superpod.md)，
本文件只保留影响设计取舍的结论。

---

## 0. 结论摘要

1. **每帧一个通用 agent 不是可行默认**：1 小时 25fps = 90,000 帧 = 90,000 次调用，是宪法默认断路器
   （40 次/分钟）的 **37.5 倍**，瓶颈在调用数/限流而不是 token。它只在 3 秒窗口这种"75 帧"量级成立。
2. **真正的加速来自"并行解码 + 免费信号预筛 + 少而准的模型调用"**，不是把同一个稀疏帧集交给更多 agent。
3. **默认粒度 10–30s 片段、1fps、单次 ≤30 帧**，既落在宪法标准载荷档内，也让 1 小时视频的调用数
   停在国内 ~4 次/分钟。
4. **任务内并行**（引擎子进程里的池）足以拿到 3–4× 粗扫加速，且不需要给引擎子进程任何 DB/对象存储凭证。
5. 卫星大图与视频共用同一套"分解 → 批处理 → 候选 → 视觉 → 合并"骨架，但坐标/CRS 是独立风险面。

---

## 1. 执行位置：引擎子进程内做任务内并行

**Decision**: Superpod 作为 `analysis_mode="superpod"` 在**引擎子进程内**执行，使用本地池；
平台侧只增加 mode 分支、运行索引与只读 API。`task_concurrency` 不因本规格提高。

**Rationale**:
- `src/panoptes/platform/tasks.py` 的模块注释把"凭证隔离、崩溃隔离、可终止"定为 003 的边界；
  把 240 个片段拆成平台子任务会把这三点同时破坏（凭证要下发 N 次、任务表写放大、取消要跨任务传播）。
- `_ENV_PASSTHROUGH` 明确**不**把 DB/S3 凭证传给引擎；并行若发生在平台侧，就得新增一条凭证通道，
  属于安全回退。
- 引擎已经是"输入参数 → 产物"的纯函数形态，产物可由平台 `_ingest_usage` 模式统一收口。

**Alternatives considered**:
- 平台为每个片段建子任务：取消/租约/配额/汇总都变复杂，且 1 小时会产生数百行任务记录；
  在 v1 的单机 compose 下没有收益。
- API 进程内线程执行：绕过子进程隔离，OOM 会带走网关；直接否决。
- 独立调度服务（Celery/Temporal）：引入新中间件，违反"不新增运行时"的部署约束。

**Residual risk**: 单进程池的上限受一台机器 CPU/网卡约束；到 SP3 之后再评估多进程/多机分片，
不在 v1 承诺（对应 spec FR-036 分期）。

---

## 2. 粒度：片段是默认并行单位，帧级只做 L3 升档

**Decision**: L1 = 10–30s 片段、1fps 抽帧（≤30 帧/次，符合宪法标准档）；L2 = 3–5s 窗口、
8–16 帧/次多帧调用；L3 = 帧级验证，1–4 帧/次，必须绑定子问题 + ROI + gap trigger。

**Rationale（算术）**:

| 方案 | 60s 视频的调用数 | 输入帧数 | 1 小时视频的调用数 | 说明 |
|---|---|---|---|---|
| 012 单次均匀抽帧（12 帧） | 1 | 12 | 1 | 看不到中间过程，定位靠猜 |
| 20 × 3s，8 帧/次 | 20 | 160 | 1,200 | 覆盖提升 13×，调用仍在预算内 |
| 10–30s 片段，1fps，1 次/段 | 4（15s 段） | 60 | 240 | 默认；4 次/分钟，远低于 40 次/分钟 |
| 全片 25fps 每帧一个 agent | 1,500 | 1,500 | 90,000 | 37.5× 断路器；1h 需 9.4h（4 并发×1.5s） |
| 3s 窗口 75 帧逐帧验证 | 75 | 75 | — | 只在"确认接触时刻/信号灯颜色"时合理 |

- token 不是主要瓶颈：按 32 tok/帧估算，1 小时全片帧级 ≈ 2.9M 输入 token，成本可承受；不可承受的是
  **90,000 次 HTTP 往返与限流**。这决定了"堆 agent"必须堆在片段/窗口维度。
- 时序绑定：多帧放在同一上下文里不等于模型理解顺序（Vinoground 类反事实测试显示时序绑定很脆弱）。
  因此"把 75 帧串起来分析"必须配合**有序帧标记 + 时间码 + 反事实测试**，不能默认成立。

**Alternatives considered**:
- 全片 25fps 逐帧（用户原始设想）：算术上不可行（见上表），且无文献支持；降级为 L3 专用能力。
- 固定 3s 片段（用户第二设想）：比 10–30s 多 3–10× 调用，且短片段丢失动作上下文；作为可配置档位保留，
  不作为默认。
- 纯均匀抽帧（现状）：成本最低但覆盖/定位最差，保留为基线。

---

## 3. 池模型：线程 + ffmpeg 子进程 + ONNX

**Decision**: 感知池用 `ThreadPoolExecutor`（默认 `min(8, cpu_count)`），解码走 ffmpeg 子进程，
检测走 ONNX Runtime（`run()` 释放 GIL）；视觉池用独立 `ThreadPoolExecutor`（默认 4）+
每租户令牌桶。

**Rationale**:
- 三类工作都不吃 Python 字节码：ffmpeg 是外部进程、ONNX 是 native、HTTP 是等待；线程模型的
  GIL 争用主要落在 numpy 小操作上，可接受。
- macOS 的 `ProcessPoolExecutor` 默认 `spawn`，每个 worker 重新 import `panoptes`（含 pydantic 模型）
  约 0.5–1s；240 个片段若频繁重建进程，固定开销可达分钟级。
- 与既有 `llm.client.map_concurrent` 的并发模型一致，避免两套并发抽象。

**Alternatives considered**:
- `ProcessPoolExecutor`：CPU 真并行更好，但启动开销与内存复制（帧缓冲）抵消收益；SP0 实测后再决定
  是否对"解码+检测"单独切进程池（plan 风险表已登记）。
- `asyncio`：CPU 段仍需线程池，收益是语法而非吞吐；且与现有同步客户端不兼容。
- Celery/Redis 队列：新中间件，超出单机 compose 的部署边界。

**Measurement plan（SP0）**: 固定 10 分钟视频，测 1/2/4/8 线程的 L1 墙钟与 CPU 利用率；若 8 线程
相对 4 线程增益 <20%，默认降到 4 并在 `summary.json` 记录实测值。

---

## 4. 批处理：并发池化 + 可选适配器，不引入第二套接入

**Decision**: v1 的"批处理"= 现有 `map_concurrent` 的并发池化 + 同模型/同尺寸请求的分组；
自托管 continuous batching 只作为**可选适配器**，必须实现同一个 OpenAI 兼容客户端的内部接口，
默认关闭。`FR-030` 按此口径执行。

**Rationale**:
- 仓库已有 `map_concurrent(items, worker, concurrency=3)`、`ResultCache`、`calllog`，复用的边际成本最低。
- 自建 vLLM 会引入第二个部署组件、第二套健康检查与第二套凭证路径，违反附加技术栈约束；
  在没有实测吞吐数据前不值得。
- 外部 API 的 Batch 接口是异步小时级，不适合交互式粗扫。

**Alternatives considered**:
- vLLM/TGI 作为默认：需要 GPU 节点、模型权重分发与显存规划；v1 无 GPU 也能跑，不应绑死。
- 只做串行：1 小时 240 次调用 × 1.5s = 6 分钟，慢于 012 的索引承诺，不满足用户诉求。

**Guard**: 能力声明里必须写 `batching: gateway|adapter|off` 的真实值；`GET /api/superpod/capabilities`
不得把"未启用"写成"已支持"。

---

## 5. 协调器：单协调器 + 确定性策略，LLM 只做聚焦选择

**Decision**: 一个协调器维护任务图/黑板/预算，下一轮决策以确定性规则为主（覆盖缺口、增益阈值、
候选分数），LLM 只用于"从候选里选聚焦窗口/生成子问题"，且每次决策落 `events.jsonl`。

**Rationale**:
- 多 agent 自由协商的失败模式已有系统研究（MAST：规范/协调/验证三类失败）；在本平台，成本与
  可回放性优先。
- 候选排序、覆盖增量、停止条件都能用可测指标表达，不需要 LLM 拍板。
- 单协调器的吞吐上限 = 每秒决策数，相对 240 个片段是充足的；到 v1 规模不会成为瓶颈（SC-021 观测）。

**Alternatives considered**:
- 多协调器分片（FR-036）：需要共享状态与一致哈希，v1 不做，明确标注 not in v1。
- LLM 全权规划每轮：不可复现、成本随轮次增长、难以证明增益。

---

## 6. 覆盖：复用 012 的代数，只加维度

**Decision**: 直接复用 `src/panoptes/agent/reasoning/coverage_v2.py` 与
`contracts/coverage-report-v2.schema.json`；016 只增加 `scope_kind ∈ {segment, window, tile}`、
`camera_id`、`tile_id` 与负发现引用。

**Rationale**:
- 012 已定义 `fine/index_only/unscanned`、并集/最弱合并、`negation_eligible`；
  016 再写一套必然漂移（analyze 已指出两规格措辞重复）。
- SC-052（012）与 SC-004/SC-016（016）指向同一语义，测试可共用。

**Alternatives considered**:
- 016 自建 `CoverageLedger` 实现：短期灵活，长期是第二真相；否决。
- 只在 `summary.json` 里放一个百分比：直接违反"逐片段/逐 tile/逐机位"与"不得用总百分比掩盖"。

**Delta to implement**: 逐机位聚合（`group_by=camera_id`）、tile 维度、负发现外键；
`evidence_status` 与 `level` 的映射表写进 data-model。

---

## 7. 成本：复用 `reasoning.costs`，补 worker 级明细

**Decision**: 复用 `ModelCallRecord`/`CostLedger`，新增 `kind=perception|retrieval|memory` 的
记录类型与 `worker_id/node_id` 字段；未知金额用 `null`。

**Rationale**:
- 012 已实现"逐调用记账、总额=明细、未知不为 0"（FR-068/FR-106、SC-025/SC-058）；
  016 的 `CostLedger` 实体与之同义，重复实现会给出两套金额。
- 感知/检索调用目前不在 `ModelCallRecord` 的语义里，需要显式扩展而不是塞进 `purpose`。

**Alternatives considered**:
- 只记模型调用：粗扫的 CPU 成本不可见，无法比较"多池 vs 多调用"的取舍。
- 用外部計費系统：超出单机 compose 的范围。

**Guard**: 收尾断言 `sum(details) == total`；不等即 `failed`（内部一致性错误，不写"估算"糊过去）。

---

## 8. 持久化：产物是事实源，DB 只是索引

**Decision**: 产物目录（JSON/JSONL）是唯一事实源；V16 只建 `superpod_runs` /
`superpod_workers` / `superpod_baselines` 三张表。

**Rationale**:
- 引擎子进程拿不到 DB 凭证（`_ENV_PASSTHROUGH` 白名单），这是 003 的安全边界，不能为本规格放宽。
- 1 小时视频约 240–500 个节点；写成 DB 行并非不可，但会引入"子进程写库"的凭证通道与
  部分写入不一致问题，收益只有跨运行 SQL。
- 与 013/014 的进度文件解析模式一致：平台读产物、按阶段顺序归一。

**Alternatives considered**:
- 引擎直连 DB：需要把 DB 口令下发给最不可信的边界，直接否决。
- 全部塞进 `tasks` 表：污染平台任务队列语义（一个用户任务 = 一行），否决。
- 引入消息队列/事件总线：新中间件，超出 v1。

**Trade-off（如实声明）**: v1 不支持"跨运行按 worker 维度做 SQL 聚合"；汇总字段在 DB，明细按
run_id 读取。需要跨运行分析时走 `panoptes superpod eval` 而非在线查询。

---

## 9. 卫星/栅格：PIL/cv2 + 仿射，不做重投影

**Decision**: `src/panoptes/geo/` 只用 Pillow/OpenCV/numpy；tile 512–1024px、约 20% 重叠；
父图坐标 NMS/WBF 合并；有 affine+CRS 才输出地理坐标，否则只出像素并声明不可比；
单幅 >200 MP 或需要 COG 时显式拒绝。

**Rationale**:
- 当前环境无 rasterio/pyproj/shapely（已实测），引入它们会带 GDAL 二进制与平台 wheel 问题，
  违反"不新增必需依赖"。
- 8K（7680×4320 ≈ 33 MP）RGB 约 100 MB，PIL + 切片在 2 GB 堆内可跑；200 MP 约 600 MB，
  仍在单进程可控范围，超过则必须 COG，v1 不做。
- 跨 tile 目标用 20% 重叠 + 父图坐标 WBF 足够；不做重投影就不会产生"看起来有坐标其实错了"的结果。

**Alternatives considered**:
- rasterio/GDAL：COG、重投影、CRS 全套，但新增重型依赖；等 SP3 有真实遥感需求再评估。
- 全图缩放后检测：小目标直接消失；只能当 overview，不能当结果（spec FR-039 已禁止冒充）。

**Guard**: `tile-spec` 契约缺 `crs`/`affine` 时 `geo` 字段必须为 `null`；写了坐标即契约校验失败。

---

## 10. Hedge 与背压：只在有空闲容量时克隆

**Decision**: 任务超过该 worker 的 p95 且池空闲 ≥50% 时，克隆一次；克隆按
`(node_kind, scope, worker_version, input_hash)` 去重；队列上限 `2 × pool_size`；饱和区间不 hedge。

**Rationale**:
- 尾延迟由 straggler 主导时，hedge 有效；但 hedged 请求本身占用容量，在高利用率下会放大排队
  （"hedging increases load"）。SC-005 收紧后明确"利用率 ≤70%"才承诺 ≤1.5×。
- 去重键必须包含 worker 版本与输入哈希，否则会把不同版本的相同范围误合并。

**Alternatives considered**:
- 无 hedge：单个 8× 慢调用会拖住整轮（用户明确痛点）。
- 无条件 hedge：成本翻倍，且在最需要它的高负载区间反而更慢。

---

## 11. 失败分类与部分结果

**Decision**: worker 结果七态（`ok/unavailable/not_found/parse_error/timeout/budget_exceeded/
cancelled/rate_limited`），运行四终态（`succeeded/partial/failed/cancelled`）。

**Rationale**:
- 宪法 V 要求"失败不得写成未检出"；四终态让"有结果但有缺口"可表达，而不是被迫二选一。
- 与 013/014 的"逐阶段终态 + facts 计数"一致，前端解析逻辑可复用。

**Alternatives considered**:
- 只有 success/failed：部分结果只能藏进 error 文本，前端无法展示缺口。
- 把 `not_found` 与 `unscanned` 合并：直接违反 SC-004。

---

## 12. 评测优先：先登记基线，再谈加速与精度

**Decision**: SP0 先产出三件事再写并行代码——(a) `eval/sp_v1.yaml` 冻结集骨架，(b) 串行基线
（现有 012 深推理路径 + 单次 12 帧路径），(c) 指标采集（Recall@k、时序误差、覆盖诚实率、
重复/冲突、p50/p95、首证据时间、成本）。消融（粒度/池大小/批处理/协调器）在 SP4 完成。

**Rationale**:
- 012 的教训：SC-021–SC-027 是已复现缺陷，在关闭前任何新分数只是"缺陷基线"。016 若不在同一
  基线上对比，"更快/更准"无法归因。
- `provisional` 的 SC-001/013/014 需要分母，SP0 就是分母。

**Alternatives considered**:
- 先实现再补评测：无法区分"并行有效"与"换了提示词/模型"。
- 只用 fixture：只能证明契约与降级，不能证明召回；与 008/012 的 fixture 纪律一致。

**时序绑定测试设计（FR-048）**: 用同一窗口构造正序/倒序/打乱帧序三组输入，要求模型对
"先发生/后发生"的回答随顺序改变；若三组回答一致，则该能力标记为"未验证时序敏感"，不得用于
因果/先后结论。

---

## 13. 未解决项

无。以下三项属于**实测后回填**，不是规格歧义：

| 项 | 回填时点 | 回填位置 |
|---|---|---|
| 1 小时粗扫 p95 绝对秒数 | SP1 出口 | `spec.md` SC-001 + `validation.md` |
| 10 分钟首证据 p95 | SP1 出口 | SC-013 |
| 4K 首批 tile p95 | SP3 出口 | SC-014 |

未回填前，对外只能写"未校准"，不得写具体秒数。
