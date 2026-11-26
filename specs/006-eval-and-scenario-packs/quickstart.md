# Quickstart: 评测回归与场景包扩展（006）

> 本文件是 **验收/运行指南**，不是实现代码。命令由 006 的 tasks 落地后可用；
> 在实现完成前，`panoptes eval` / `packs validate|register` 尚不存在时，命令会返回用法错误。

## 0. 前置

```bash
cd /Users/jameswang/Desktop/AIVideoPlatform
.venv/bin/python -m panoptes.cli doctor        # ffmpeg/ffprobe/依赖/场景包自检
.venv/bin/python -m panoptes.cli audit         # 双语缺翻 = 0
ls eval/videos                                  # 5 段种子视频必须存在
```

真实模型回归还需要：

- 运行时凭证已由现有机制注入（环境变量或本机配置）；
- 租户/模型档案已通过多模态测试（平台路径）；
- 明确接受费用：所有真实运行都要 `--allow-cost`。

**凭证纪律**：不要把 key 写进命令行、配置文件、评测产物；评测产物只记录模型名与指纹。

---

## 1. 零 token 验收：GT + fixture 回放

### 1.1 校验 GT

```bash
.venv/bin/python -m panoptes.cli eval gt validate \
  --gt eval/seed/gt_v2.yaml
```

期望：

```text
GT gt_v2: 5 videos, 5 event entries, 1 near-miss entry, status=approved
```

（具体计数以文件为准；jilin 两条 collision、highway 一条 near_miss。）

### 1.2 用 fixture 跑一次评测

fixture 目录由实现任务生成，示例结构：

```text
tests/fixtures/eval/case_a/
├── videos/
│   ├── accident_truck_hood/{events.json,run_log.json,llm_calls.jsonl}
│   ├── accident_motorcycle/…
│   ├── accident_van_lane/…
│   ├── accident_jilin/…
│   └── accident_highway_pileup/…
└── expected_metrics.json
```

```bash
.venv/bin/python -m panoptes.cli eval run \
  --runner fixture \
  --fixtures tests/fixtures/eval/case_a \
  --gt eval/seed/gt_v2.yaml \
  --pack traffic@1.0 \
  --out /tmp/panoptes-eval
```

期望：

- `eval_run.json` 的 `status=complete`；
- `event_recall`、`false_events_per_minute`、`localization_hit_rate`、
  `type_accuracy`、`calls_per_minute`、`tokens_per_minute`、
  `end_to_end_latency_s` 全部存在，且总体/逐视频可下钻；
- 事件指标与 `near_miss_*` 分行；
- `invalid_predictions` 单列；
- `fingerprint` 为 16 位十六进制。

### 1.3 与基线对比

```bash
.venv/bin/python -m panoptes.cli eval compare \
  --baseline tests/fixtures/eval/baseline \
  --candidate /tmp/panoptes-eval/<run_id> \
  --out /tmp/panoptes-eval
```

期望：

- `comparison.json` 与 `comparison.md`；
- 表头含两侧 `fingerprint`、`gt_version`、`pack@version`；
- 构造的回归项（jilin 召回归零）被标为 `critical`；
- 波动范围内的差异进入 `within_noise`，不进入 `regressions`。

**验收映射**：SC-005 / SC-006 / SC-007 / SC-012 的指标与核对；零 token。

---

## 2. 真实种子回归（会产生费用）

```bash
.venv/bin/python -m panoptes.cli eval run \
  --gt eval/seed/gt_v2.yaml \
  --pack traffic@1.0 \
  --repeats 2 \
  --allow-cost \
  --out eval/runs
```

期望：

- 5 段视频 × 2 次运行，全部 `status=complete`；
- 每次运行都有 `events.json` / `run_log.json` / `llm_calls.jsonl`；
- 成本按非缓存调用统计，缓存单列；
- 总耗时 ≤60 分钟（SC-001）；
- 阳性对照（truck_hood）检出；否则 `config_failure`，不得当作"无事件"。

**注意**：`--repeats 2` 会翻倍调用成本；先用 `--max-videos 1` 或 fixture 验证命令与配置。

---

## 3. 基线审批

```bash
.venv/bin/python -m panoptes.cli eval baseline approve \
  --run eval/runs/<run_id> \
  --reviewer <你的名字> \
  --note "交通包 gt_v2 基线；5 段 × 2 次；阳性对照通过" \
  --set-current
```

期望：

- `eval/baselines/index.json` 追加一条；同 `traffic@1.0 + gt_v2` 的 current 唯一；
- 输出 `baseline_id` 与 `fingerprint`；
- 不完整/配置失灵的运行被拒绝。

---

## 4. GT 修订（v2 → v3）

1. 复制 `gt_v2.yaml` 为 `gt_v3.yaml`，修改 `gt_version`、`supersedes`、
   `status: draft`，并在 `revision_history` 写入四要素（date/change/reason/evidence）。
2. 校验：

```bash
.venv/bin/python -m panoptes.cli eval gt validate --gt eval/seed/gt_v3.yaml
```

3. 批准并触发回归（真实运行需 `--allow-cost`）：

```bash
.venv/bin/python -m panoptes.cli eval gt approve \
  --proposal eval/seed/gt_v3.yaml \
  --reviewer <你的名字> \
  --run --allow-cost
```

期望：

- `eval/seed/index.json` 中 v3 标为 approved；
- 自动产出 v3 下的种子回归与"旧 GT vs 新 GT"归因说明；
- 没有证据的修订只能停在 draft；
- jilin 教学案例仍在案。

---

## 5. 新场景包接入（半天口径）

### 5.1 写包

以扶梯包为例（字段见 [scenario-pack.v2.schema.json](contracts/scenario-pack.v2.schema.json)）：

```yaml
id: elevator
version: "1.0"
status: pilot
extends: null
name_zh: 扶梯/电梯安全
name_en: Elevator & Escalator Safety
description_zh: 扶梯与电梯场景的异常事件
description_en: Anomalies on escalators and elevators
primitives: [fall, stationary, direction, density]
event_types:
  - id: child_unattended
    primitive: stationary
    name_zh: 小孩无人监管
    name_en: Unattended child
    guidance_zh: 建议复核监护人与停留时长。
    guidance_en: Review the guardian and dwell duration.
    label: near_miss
    severity: high
    l0_signals: [frame_diff_spikes]
    l4_criteria: [dwell_time]
    prompt_ref: {id: "v-gap@1.1", primitive: stationary, domain_injection: true}
  # …其余四类同理
free_signals:
  - id: frame_diff_spikes
    kind: frame_diff
    description_zh: 帧差突变榜
    description_en: Frame-difference spikes
prompts:
  P1: {id: "v-sweep@1.0", primitive: stationary, domain_injection: true}
  P2: {id: "v-gap@1.1", primitive: stationary, domain_injection: true}
measure_criteria: {gap_zero_tol: 2.0, impact_k: 3.0, impact_min_delta: 1.0, shrink_ratio: 0.5}
thresholds: {window_s_short: 5.0, stride_s_short: 2.0, fps_short: 10.0}
gt_ref: null
domain_terms_zh: [扶梯, 电梯, 儿童, 行李]
domain_terms_en: [escalator, elevator, child, luggage]
```

> 注意：`gt_ref: null` 且 `status: pilot` 的包只能是 `unevaluated` 冒烟；
> 要产生指标结论，必须补 GT 并走 `eval run`。

### 5.2 校验与注册

```bash
.venv/bin/python -m panoptes.cli packs validate --file elevator.yaml
.venv/bin/python -m panoptes.cli packs register --file elevator.yaml \
  --packs-dir var/packs --registered-by <你的名字>
.venv/bin/python -m panoptes.cli packs list
```

期望：

- 缺双语、悬空 prompt/L0/L4、非法 primitive、破坏性改名 → 明确错误 + JSON Pointer；
- 注册成功后 `var/packs/index.json` 有记录；
- 同名同版本不同内容被拒绝。

### 5.3 冒烟（无 GT）

```bash
.venv/bin/python -m panoptes.cli eval run \
  --smoke --pack elevator@1.0 \
  --video eval/videos/<sample>.mp4 \
  --allow-cost \
  --out eval/runs
```

期望：

- 产出事件 JSON / 标注视频 / 报告；
- `pack_status=unevaluated`（运行本身 `status=complete`），**不产出** `event_recall` 等指标；
- 人工抽查记录可写入 `eval/runs/<id>/smoke_review.md`。

**验收映射**：SC-003 / SC-004（半天口径：注册 + 1 段样本冒烟 ≤4h；GT 另计）。

---

## 6. 跨包回归

```bash
# 交通包基线（已批准）
.venv/bin/python -m panoptes.cli eval run \
  --gt eval/seed/gt_v2.yaml --pack traffic@1.0 --repeats 2 --allow-cost --out eval/runs

# 新增包或修改包后，重跑其自身 GT（若有），再与交通包基线对比
.venv/bin/python -m panoptes.cli eval compare \
  --baseline <traffic_baseline_id> \
  --candidate <new_traffic_run_id>
```

期望：

- 交通包关键指标（事件召回、jilin ≥1、误报率）不劣化；
- 劣化作为 `critical`/`major` 回归项，阻止静默合并；
- 无 GT 的新包只出冒烟，不参与指标对比。

---

## 7. 验收检查表

| 验收 | 命令/证据 |
|---|---|
| SC-001 一键出表 ≤60 min | `eval run --repeats 2 --allow-cost` + `eval compare`；记录实际耗时 |
| SC-002 变更可归因 | 对比表两侧 fingerprint；配置相同重复运行进入 `within_noise` |
| SC-003 新包半天 | 注册 + 1 段 smoke ≤4h；骨架改动数 0 |
| SC-004 两个试点包 | `packs list` 中 elevator/gov；双语字段齐全 |
| SC-005 六项指标 | `eval_run.json` 的 `metrics` + `videos[].metrics` |
| SC-006 口径正确 | 构造用例单测（1.2s、双向误判、零事件） |
| SC-007 两级不混算 | 事件指标与 `near_miss_*` 分行 |
| SC-008 GT 治理 | `gt validate/approve` + 修订四要素 + jilin 案例 |
| SC-009 extend 守卫 | `packs validate` 的破坏性改名用例 |
| SC-010 跨包隔离 | 交通包基线对比无 critical 回归 |
| SC-011 对照有效性 | `config_failure` 用例（阳性对照未检出） |
| SC-012 成本/时延 | `cost`/`latency_s` 与 `llm_calls.jsonl` 对账 |

---

## 8. 常见问题

- **`--allow-cost` 拒绝**：这是防止误触真实计费；测试请用 `--runner fixture`。
- **`config_failure`**：先看 `control.reasons`；阳性对照未检出或 L0 未先行时，
  "无事件"不可采信，先修配置，不要改指标。
- **对比不可比**：检查 `pack@version`、`gt_version`、`match_gate_s`、`noise_policy`、
  环境；跨 GT 版本必须显式 `--force-incomparable` 并接受归因警告。
- **指标 N/A**：零事件视频的事件召回、无匹配时的类型准确率是 N/A，不是 0。
- **缓存**：缓存命中不计成本；如果成本突然为 0，先确认是否命中缓存。
