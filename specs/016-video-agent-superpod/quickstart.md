# Quickstart: 视频/大图并行分析（Video Agent Superpod）

**Date**: 2026-10-29 | **Spec**: [spec.md](./spec.md) | **Plan**: [plan.md](./plan.md)

本文件是**验证指南**，不是实现说明。所有命令在仓库根目录执行；默认使用 `.venv/bin/python`。
真实网关与真实长视频属于"联调/评测"，不进默认 CI。

## 0. 前置

```bash
# 依赖与基础检查
.venv/bin/python -c "import panoptes, cv2, numpy, PIL; print('ok')"
ruff check src tests
.venv/bin/pytest tests/unit -q
```

需要的开关（默认关，SP1 出口后才建议打开）：

```bash
export PANOPTES_SUPERPOD=1                 # 启用 superpod 模式
export PANOPTES_SUPERPOD_PERCEPTION_WORKERS=8   # 感知池大小（默认 min(8, cpu)）
export PANOPTES_SUPERPOD_VISION_WORKERS=4       # 视觉池大小（默认 4）
export PANOPTES_SUPERPOD_QUEUE_LIMIT=8          # 队列上限（默认 2× 池大小）
export PANOPTES_SUPERPOD_MAX_MEDIA_MP=200       # 单幅影像像素上限
```

模型凭证沿用既有引擎路径（`llm/credentials.py`），**不要**在本文件或任何脚本里写字面量密钥。

## 1. 无模型冒烟（最快路径）

用合成 fixture 验证"分解 → 调度 → 覆盖 → 成本 → 汇总"的契约，不产生费用：

```bash
# 0) 先生成 fixture（二进制不入库）
.venv/bin/python scripts/make_superpod_fixtures.py

# 1) 契约测试：7 个 schema 的正/负样例
.venv/bin/pytest tests/contract/test_superpod_contracts.py -q

# 2) 单元测试：覆盖代数、图校验、准入、去重、tile 坐标、成本一致性
.venv/bin/pytest tests/unit -q -k superpod

# 3) CLI dry-run：只出计划与估算，不派发
.venv/bin/python -m panoptes.cli superpod run \
  tests/fixtures/superpod/clip_60s.mp4 \
  --question "找出值得细看的时间段" \
  --deadline-s 120 --budget-calls 20 \
  --out /tmp/sp-dry --dry-run --json
```

**预期**：

- 计划打印到 stdout（`--json` 给机器读），**不写文件**：dry-run 不产生运行产物；
- `plan.json` 形态含一个 `L0.scan` 根节点 + N 个 `L1.segment`（15s/±1s → 60s 视频 5 段，末段贴齐 60s）；
- `--granularity frame` 且没有 `--frame-justification` 时输出结构化 `capability_gap` 与替代路径
  （宪法 IX：不拒绝用户，返回缺口），退出码 0；
- 正常 dry-run 退出码 0，且目录里没有 `summary.json`。

## 2. 假网关下的端到端

用 `tests/fixtures/superpod/fake_gateway.py` 起一个本地假网关（可注入慢响应/429/坏 JSON），
验证失败语义：

```bash
.venv/bin/python tests/fixtures/superpod/fake_gateway.py --port 18080 --mode ok &
export PANOPTES_LLM_BASE_URL=http://127.0.0.1:18080/v1
export PANOPTES_LLM_API_KEY=dummy

.venv/bin/python -m panoptes.cli superpod run tests/fixtures/superpod/clip_60s.mp4 \
  --question "找出值得细看的时间段" --deadline-s 120 --budget-calls 20 \
  --out /tmp/sp-ok --json
```

**必须断言**（等价自动化用例：`tests/integration/test_superpod_focus.py` 与
`tests/integration/test_superpod_api.py`；假网关只证明契约，不证明模型质量）：

| 断言 | 期望 |
|---|---|
| `summary.status` | `succeeded`（假网关全 ok） |
| `coverage.json` 中视频 0–60s | `level=fine` 或 `index_only`，且 `frames_seen>0` |
| `costs.json` | `sum(detail.amount) == total`（允许浮点误差 <1e-9） |
| `tasks.jsonl` | 每个 `L1.segment` 都有 `started_at`/`finished_at`（真实执行，不是展示图） |

注入故障后改为期望 `partial`：

```bash
.venv/bin/python tests/fixtures/superpod/fake_gateway.py --port 18081 --mode timeout &
# 重新指向 18081 跑同一命令
```

- `summary.status == "partial"`；
- 超时段落在覆盖账本里是 `unscanned` 或 `index_only`，**不得**写成"未检出"；
- `degradations` 含 `timeout` 且 zh/en 都有。

## 3. 预算与取消

```bash
# 预算=1：L0 仍必须覆盖全片（FR-061），模型阶段被裁
.venv/bin/python -m panoptes.cli superpod run tests/fixtures/superpod/clip_60s.mp4 \
  --question "有哪些值得看" --budget-calls 1 --out /tmp/sp-budget --json

# 取消：另一个终端发起后，运行不得是 succeeded
.venv/bin/python -m panoptes.cli superpod cancel <run_id>
```

**预期**：预算=1 时 `L0.scan` 仍 `done` 且覆盖 100%；`L1.segment` 为 `skipped`
（`skip_reason=budget_exceeded`）；取消后 `status=cancelled`，已完成的 result 保留。

## 4. 平台 API 冒烟

```bash
# 启动体量最小的开发服务（embedded worker）
.venv/bin/python -m panoptes.platform --dev &

# 提交（需先登录拿会话 Cookie；具体登录流程见 docs/quickstart 或平台既有脚本）
curl -s -X POST http://127.0.0.1:8000/api/superpod/runs \
  -H 'Content-Type: application/json' -b cookie.txt \
  -d '{"media_id":"vid_demo","media_kind":"video","mode":"scan",
       "question":"找出值得细看的时间段",
       "budget":{"max_calls":20,"deadline_s":120}}'

curl -s http://127.0.0.1:8000/api/superpod/runs/<run_id> -b cookie.txt
curl -s http://127.0.0.1:8000/api/superpod/runs/<run_id>/tasks -b cookie.txt
curl -s http://127.0.0.1:8000/api/superpod/capabilities -b cookie.txt
```

**平台图像入口（2026-10-30 起）**：

```bash
# 1) 上传栅格（返回 media_kind=image 与尺寸/CRS 元数据；不混进视频列表）
curl -s -X POST http://127.0.0.1:8000/api/superpod/images \
  -H 'X-Panoptes-Client: web' -b cookie.txt -F 'file=@scene.tif'

# 2) 受理图像运行；detector=none + vision=true 时由视觉模型逐 tile 抽样
curl -s -X POST http://127.0.0.1:8000/api/superpod/runs \
  -H 'Content-Type: application/json' -b cookie.txt \
  -d '{"media_kind":"image","media_id":"img_...","mode":"scan",
       "question":"找出所有船只","detector":"none","vision":true,
       "budget":{"max_calls":16,"deadline_s":180}}'

# 3) 只跑确定性检测（YOLOX 是 COCO 街景兜底，结果会被标 partial）
curl -s -X POST http://127.0.0.1:8000/api/superpod/runs \
  -H 'Content-Type: application/json' -b cookie.txt \
  -d '{"media_kind":"image","media_id":"img_...","mode":"scan",
       "question":"找出所有车辆","detector":"yolox","vision":false}'
```

**断言**：

- `/api/videos` 默认不返回图像；`/api/videos?media_kind=image` 才列出影像；
- 图像运行返回 `granularity=tile`、`estimated.tiles`，且 `detector`/`vision` 原样回显；
- 图像只允许 `mode=superpod`；拿影像 ID 提交 `scan/analyze` 返回 422 `media_kind_mismatch`；
- `detector=none` 且 `vision=false` 返回 422 `capability_gap`（等于不扫描）；
- 未配置可用模型且 `vision=true` 时返回 422 `capability_gap`，并给出 `vision=false` 的替代路径；
- 跨租户/他人的 `run_id` 返回 **404**，与"不存在"同形；
- `/tasks` 的 `pool.queue_depth`、`pool.in_flight`、`pool.utilization(_peak)`、
  `pool.straggler_ratio`、`pool.p50_s/p95_s` 存在（SC-021）；
- `/capabilities.batching` 形如 `{supported: bool, detail_zh, detail_en}`，未启用批处理时
  `supported=false`（只做同网关并发池化，不假装支持 batch API）。

## 5. 卫星/大图

```bash
.venv/bin/python -m panoptes.cli superpod run tests/fixtures/superpod/raster_4k.tif \
  --image --mode satellite \
  --question "找出所有疑似车辆" --budget-calls 40 --out /tmp/sp-sat --json

# 有检测器时：YOLOX 只是 COCO 街景兜底，卫星上会标 detector_unverified / partial
.venv/bin/python -m panoptes.cli superpod run <scene.tif> --image --mode satellite \
  --detector yolox --pools '{"perception_workers":4,"vision_workers":4}' \
  --question "找出所有船只" --out /tmp/sp-sat-gpu

# 只跑确定性扫描，不调用视觉模型
.venv/bin/python -m panoptes.cli superpod run <scene.tif> --image \
  --detector yolox --no-vision --out /tmp/sp-sat-scan
```

**注意**：没有卫星/俯视专用检测器时：

- `--detector none` + 视觉可用：视觉模型按 tile 顺序抽样（受 `--budget-calls` 限制），
  结果仍是 `partial`（确定性检测器缺席），但不会"一个 tile 都没看"；
- `--detector none --no-vision`：全部 tile 为 `unscanned` / `partial`，这是正确行为；
- YOLOX 的 0 命中**不能**当作“没有目标”，其运行固定标 `detector_unverified` / `partial`。

**断言**：

- `tile-spec` 数量 ≥ 覆盖全图所需的最小瓦片数，`overlap_px ≈ 0.2 × min(w,h)`；
- 跨 tile 同一目标只出现一次（`method=union` 融合 tile 片段），剩余重复率 ≤5%；
- 无 CRS 的 fixture：`geo` 全部为 `null`，`summary` 有一行"只输出像素坐标"的说明；
- 8K fixture：进程常驻内存不超过配置上限，不因整图解码 OOM。

## 6. 基线登记与评测（SP0/SP4）

```bash
# SP0：先采基线（串行 012 路径 + 单次 12 帧）
.venv/bin/python -m panoptes.cli superpod baseline \
  --set eval/sp_v1.yaml --kind serial_012 --out eval/runs/sp0-serial

# 再跑 superpod 同预算对比
.venv/bin/python -m panoptes.cli superpod run --set eval/sp_v1.yaml \
  --baseline eval/runs/sp0-serial --json

# 全量消融（粒度/池大小/批处理/协调器）
.venv/bin/python -m panoptes.cli superpod eval --set eval/sp_v1.yaml \
  --ablations granularity,pool,batching,coordinator --allow-cost
```

**发布门禁**：没有同预算基线的结果只能写"未验证"；`gt_v2` 回归未跑的提示词/参数变更不得合并
（宪法 VI / FR-062）。fixture 级结果只能证明契约，**不能**作为召回/精度结论。

## 7. 产物树（最小断言用）

```text
runs/<task_id>/superpod/
├── plan.json        # SuperpodPlan + plan_hash
├── tasks.jsonl      # 每行一个 AnalysisTask，状态来自真实调度
├── events.jsonl     # 调度/决策/降级（追加式）
├── results.jsonl    # 每行一个 WorkerResult（含 model_quotes/cost）
├── coverage.json    # CoverageLedger（逐片段/逐 tile/逐机位 + 负发现）
├── costs.json       # 明细 + total + amount_status
├── summary.json     # SuperpodRun（状态/覆盖/成本/降级/首证据时间）
└── artifacts/       # 裁片、tile 图（经受权 API 读取，不存直链）
```

## 8. 常见失败与含义

| 现象 | 含义 | 处理 |
|---|---|---|
| `metadata_unreadable` | 时长/帧率读取失败 | 修媒体；**不要**用默认 25fps 继续 |
| `capability_gap:frame_granularity` | 请求了帧级但没有子问题/ROI/预算 | 补 `frame_justification`，或改用 `3s` 粒度 |
| `baseline_missing` | 没有同预算基线 | 先跑第 6 节；不得直接宣称加速 |
| `index_missing` | 索引未建且 `index_reuse=reuse` | 先建索引，或显式 `--index off` 并接受 `degradations` 记录 |
| `partial` | 有缺口但结果可用 | 看 `coverage.json.unscanned` 与 `degradations` |
| `cost_mismatch` | 总额≠明细求和 | 视为内部错误（运行 `failed`），不要手工改产物 |

## 9. 本指南不承诺的事

- 不给出任何绝对性能数字：SC-001/013/014 是 provisional，需 SP0/SP3 基线回填。
- 不证明"每帧一个 agent"有效：该能力默认关闭，只在 L3 且有子问题时开启。
- 不覆盖多协调器、分布式队列、COG/重投影、实时流（均 not in v1）。
