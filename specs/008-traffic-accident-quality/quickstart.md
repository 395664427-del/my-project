# Quickstart: 交通事故端到端识别质量提升

**Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) | **Research**: [research.md](research.md)

本指南是实现后的验收路径。当前仓库还没有 `perception/` 包与 `--perception` 参数；以下命令在 Phase 1/2 完成后可执行。视频与模型权重是运行时资产，不提交仓库。

---

## 0. 前置条件

```bash
# Python 3.11+；ffmpeg/ffprobe 可用
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,perception]"

# 模型清单（权重放 var/models/，文件 gitignore）
cat var/models/manifest.yaml
# 至少需要 road_user_dfine_s@0.1.0 [available]
# 可选 rtmpose_m@0.1.0 [available/missing]

# 视频目录（示例；实际可用对象存储或本地目录）
export VIDEO_DIR=/path/to/traffic_videos
ls "$VIDEO_DIR/motorcycle_into_van.mp4" "$VIDEO_DIR/white_van_overtake.mp4"
```

自检：

```bash
panoptes doctor
```

期望看到：

- `road_user_dfine_s` 状态 `available` 或许可/哈希不符的明确原因；
- 推理设备 `cuda` 或 `cpu`；
- 标定状态（未提供/包默认/CLI）；
- 任一不可用能力对应"会降级到什么"的一句话。

---

## 1. 关键正样本：不提示确认摩托车—MPV 碰撞

```bash
panoptes analyze "$VIDEO_DIR/motorcycle_into_van.mp4" \
  --concern "分析有没有交通事故" \
  --perception on \
  --scene-route auto \
  --out runs/008_moto \
  --lang zh
```

期望：

- `events.json` 中存在 `state=confirmed`、`type=collision` 的事件；
- `t_contact_est` 落在 GT 2.0–4.5s 内，定位误差 ≤1s；
- `perception.measurement_validity=valid`，`invalid_reason=null`；
- `post_impact_cue` 至少包含 `fall_aspect`/`deceleration`/`stop` 之一；
- `evidence.frames` ≥3、`evidence.measurement` 非空、`evidence.model_quotes` 非空；
- 报告执行摘要出现"场景：… / 测量：有效 / 最小间隙 / TTC"；
- `perception.json` 存在，含两条全局 track 与 gap 序列。

失败判据：

- 仍为 `suspected` 且原因为 `insufficient_track_coverage` → 检查 track 是否在倒地后重识别；
- `measurement_validity=invalid` 且 `identity_not_distinct` → 检查 tracker 是否把骑手与 MPV 合并；
- `perception_degraded=true` → 检查模型是否加载/GPU 是否可用。

---

## 2. 关键硬负样本：白车超车不得 confirmed

```bash
panoptes analyze "$VIDEO_DIR/white_van_overtake.mp4" \
  --concern "分析有没有交通事故" \
  --perception on \
  --scene-route auto \
  --out runs/008_white_van \
  --lang zh
```

期望：

- `events.json` 中 `type=collision` 且 `state=confirmed` 的事件数 = 0；
- 若有事件，应为 `near_miss`/`suspected`/`measurement-invalid`，且 `limitations`/`invalid_reason` 写明原因；
- 若 `invalid_reason=identity_not_distinct`，说明两条 track 落到同一辆车，符合预期（测量无效，不 confirmed）；
- 报告不得出现"已确认碰撞"。

失败判据：

- 出现 confirmed collision → 视为回归，退出码/评测门禁必须失败；
- 报告写"未接触"但 `measurement_validity=invalid` → 语义错误，必须改成"测量无效，无法判定"。

---

## 3. 降级路径：无新模型 / 无 GPU

### 3.1 强制 legacy

```bash
panoptes analyze "$VIDEO_DIR/motorcycle_into_van.mp4" \
  --perception off \
  --out runs/008_legacy \
  --lang zh
```

期望：

- 走既有模板匹配 + 框间距链路；
- `run_log.json`/报告出现 `perception_degraded=true` 与 `reason=perception_off`；
- 结论允许仍为 suspected（legacy 能力有限），但不得写成"无事故"。

### 3.2 模型缺失

```bash
panoptes analyze "$VIDEO_DIR/motorcycle_into_van.mp4" \
  --perception on \
  --model-manifest /tmp/empty_manifest.yaml \
  --out runs/008_missing_model \
  --lang zh
```

期望：

- 明确降级/失败原因（`model_unavailable`/`manifest_invalid`），任务时间线与报告可见；
- 不得静默使用旧模型冒充新链路；
- 若无法继续，退出码按 001 契约（5/4/3），不得输出"无事故"。

### 3.3 CPU-only

```bash
PANOPTES_PERCEPTION_DEVICE=cpu \
panoptes analyze "$VIDEO_DIR/motorcycle_into_van.mp4" \
  --perception on \
  --out runs/008_cpu \
  --lang zh
```

期望：

- 报告"推理设备：cpu、采样降级"；
- 允许更慢/更低召回，但测量有效性原因必须如实；
- 不得因 CPU 直接判"无事故"。

---

## 4. 标定注入与无标定

### 4.1 有效标定

`calibration.example.json`：

```json
{
  "method": "ground_homography",
  "control_points": [
    {"image_xy": [120, 610], "world_xy": [0.0, 0.0]},
    {"image_xy": [520, 610], "world_xy": [8.0, 0.0]},
    {"image_xy": [900, 615], "world_xy": [16.0, 0.0]},
    {"image_xy": [300, 430], "world_xy": [0.0, 20.0]},
    {"image_xy": [780, 430], "world_xy": [16.0, 20.0]}
  ]
}
```

```bash
panoptes analyze "$VIDEO_DIR/motorcycle_into_van.mp4" \
  --calibration calibration.example.json \
  --perception on \
  --out runs/008_calibrated \
  --lang zh
```

期望：

- `perception.calibration_status=valid`、`metric_valid=true`；
- 测量表出现 `gap_min_m`/`ttc_min_s`/`speed`；
- 报告写"米制几何可用"；
- 重投影误差 >5px 时自动判 invalid，不得使用。

### 4.2 无效标定

把控制点改成明显错误（例如全在同一行）：

```bash
panoptes analyze "$VIDEO_DIR/motorcycle_into_van.mp4" \
  --calibration calibration.bad.json \
  --perception on \
  --out runs/008_bad_calibration \
  --lang zh
```

期望：

- `calibration_status=invalid`、`metric_valid=false`；
- 报告"无度量/标定无效"；
- 像素接触仍可测，但不得显示米制距离；
- 不得把"标定失败"写成"未接触/无事故"。

---

## 5. 分层评测与门禁

> 依赖 spec 006 的 `eval` 框架。若尚未实现，先跑 006 的 fixture 评测；本命令在 008 Phase 3 完成后可用。

```bash
panoptes eval bench \
  --manifest eval/bench/traffic_quality_v1/manifest.yaml \
  --gt eval/seed/gt_v3.yaml \
  --out eval/runs/008_quality \
  --repeats 2 \
  --allow-cost \
  --lang zh
```

期望：

- `quality_report.md` 含 6 类场景/相机组合的分场景表；
- 每行含事件召回、误报/分钟、定位命中、类型准确率、测量有效率、ID switch、时延；
- 硬负样本 `confirmed_collision_count=0`；
- 摩托车—MPV `confirmed=1` 且 ±1s；
- `confirmed_with_invalid_measurement=0`；
- 任一门禁失败 → 退出码 9，报告顶部标红，不得以总体均值掩盖。

零 token 预演（fixture）：

```bash
panoptes eval bench \
  --manifest eval/bench/traffic_quality_v1/manifest.yaml \
  --out eval/runs/008_fixture \
  --lang zh
# 不带 --allow-cost：只读 fixture/录制产物，验证表格与门禁逻辑
```

---

## 6. 单测与契约

```bash
# 感知/几何/接触/有效性确定性单测
pytest tests/unit/perception -q

# 契约：事件 v1/v2/v3、perception.json、model manifest、benchmark manifest
pytest tests/contract -q

# 集成：两个关键样本 + 三条降级路径（fixture，不消耗 token）
pytest tests/integration/test_perception_pipeline.py \
       tests/integration/test_hard_negative_white_van.py \
       tests/integration/test_degradation_paths.py -q

# 全量回归
pytest tests/unit tests/integration tests/contract -q
ruff check src tests
```

期望：

- 合成轨迹夹具覆盖：正常超车、同车身份切换、遮挡丢失、倒地、夜间低对比度、无标定；
- 每条无效测量都有 `invalid_reason`；
- 旧 v1/v2 事件仍可读，未知字段不丢；
- 无密钥/凭证进入日志、报告、测试快照。

---

## 7. 产物检查清单

一次 `panoptes analyze` 后检查：

```text
runs/008_moto/
├── events.json            # 事件 + PerceptionSummary
├── perception.json        # 场景/标定/轨迹/测量序列
├── player_package.json    # perception 层（track_id/class/quality）
├── report.md / report.html
├── run_log.json           # 感知模型/设备/降级/二遍记录
└── frames/                # 关键帧
```

手工核对：

1. `events.json` 的 confirmed collision 是否满足 `event-v3.md` §3.1 十条；
2. `perception.json` 的两条 track 是否真的是两个不同物体（看框/掩码/ID）；
3. `measurement.validity=invalid` 时，报告是否写"无法判定"而不是"未接触"；
4. `metric_valid=false` 时，报告是否没有米制距离；
5. 中英文报告是否都完整，事件名/状态/原因无缺翻；
6. 报告是否仍写"初步线索/建议人工复核"，没有责任认定。

---

## 8. 验收映射

| 场景 | 对应 SC |
|---|---|
| 摩托车—MPV 零提示 confirmed | SC-005、SC-010 |
| 白车超车 confirmed=0 | SC-002、SC-005、SC-012 |
| 分层评测分场景表 | SC-001~004、SC-008 |
| 测量有效/无效原因 | SC-007、SC-013 |
| 时延与 token | SC-009 |
| 双语/证据三元组 | SC-010、SC-011 |
| 租户/凭证/降级 | NFR-001~003 |

---

## 8. 本轮实际执行记录（2026-10-21）

| 场景 | 命令 | 结果 |
|---|---|---|
| 包导入/契约 | `pytest tests/contract/test_perception_contracts.py -q` | 11 passed, 1 skipped（清单文件缺失时跳过） |
| 感知单测 | `pytest tests/unit/perception -q` | 36 passed |
| 正样本 | `pytest tests/integration/test_perception_pipeline.py -q` | passed：confirmed、contact 1.75s、valid、gap 0、impact true |
| 白车硬负样本 | `pytest tests/integration/test_hard_negative_white_van.py -q` | passed：无 confirmed collision |
| 完整管线（桩模型） | `python -m pytest tests/integration/test_pipeline_e2e.py -q` | passed |
| 降级路径 | `pytest tests/integration/test_degradation_paths.py -q` | 3 passed |
| 报告字段 | `pytest tests/integration/test_report_perception_fields.py -q` | 2 passed |
| fixture 评测 | `pytest tests/integration/test_benchmark_fixture.py -q` | 2 passed；门禁退出码 9 已验证 |
| 许可审计 | `python scripts/audit_model_licenses.py` | 通过（D-FINE 权重缺失仅警告） |

**未执行**：真实 60 段评测（`--allow-cost`）、30 段 VRU 召回、≥5 分钟长视频。
