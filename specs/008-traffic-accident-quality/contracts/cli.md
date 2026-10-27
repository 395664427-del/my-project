# 契约：008 新增 CLI 面（analyze / doctor / eval bench）

**Feature**: 008-traffic-accident-quality | **Spec**: [../spec.md](../spec.md) | **Plan**: [../plan.md](../plan.md)
**基线**：[001 CLI 契约](../../001-pipeline-engine/contracts/cli.md)；本文件只记录**加法**，不改变既有命令语义。

---

## 1. analyze 新增选项

```text
panoptes analyze <video> \
  [--scene-route auto|fixed_intersection|fixed_highway|dashcam|ptz|night|fisheye|unknown] \
  [--calibration FILE] \
  [--perception auto|on|off] \
  [--model-manifest FILE] \
  [--second-pass auto|on|off] \
  [--roi-adjudication auto|on|off] \
  [原有选项...]
```

| 选项 | 默认 | 说明 |
|---|---|---|
| `--scene-route` | `auto` | 覆盖 P0 自动路由；`auto` 用 D1 的确定性分类器。显式值写入 `SceneProfile.source=cli` |
| `--calibration FILE` | 无 | JSON/YAML 标定文件：`{method, control_points, ...}`；校验失败 → 退出码 5，不得静默退回"无标定" |
| `--perception` | `auto` | `auto`：模型/onnxruntime 可用则启用，否则 legacy；`on`：强制启用，不可用则明确降级/失败；`off`：强制 legacy（模板+框间距），用于对照 |
| `--model-manifest FILE` | `var/models/manifest.yaml` | 模型清单路径；只允许白名单许可；缺失/哈希不符 → 降级 |
| `--second-pass` | `auto` | 长视频二遍回扫；`off` 用于消融 |
| `--roi-adjudication` | `auto` | top-K VLM ROI 裁决；`off` 用于消融/离线 |

**行为**：

- `--perception off` 必须走既有模板链路，报告写 `perception_degraded=true` + 原因；不得假装新链路已运行。
- `--scene-route` 只影响路由，不改变事件判定阈值；阈值仍来自场景包。
- `--calibration` 只提供几何控制点，不改变检测/跟踪模型。
- 所有新增选项在 `--help` 中中英双语；未知值 → 退出码 2。

## 2. doctor 新增输出

`panoptes doctor` 增加感知自检段（stdout，人类可读；JSON 摘要行沿用 `#PANOPTES_SUMMARY`）：

```text
感知:
  模型清单: var/models/manifest.yaml (ok)
  路用户检测: road_user_dfine_s@0.1.0 [available, Apache-2.0, sha256:ab12…]
  姿态(可选): rtmpose_m@0.1.0 [missing] — 倒地判定回退 bbox 长宽比
  推理设备: cuda (onnxruntime-gpu 1.18) / cpu
  标定: 未提供（fixed 路由将尝试包默认；无默认则 metric_valid=false）
```

**约束**：

- 不打印密钥、base_url 凭证、绝对路径；模型路径只显示相对 `var/models/` 的路径或 id。
- 任一模型 `status != available` 时，doctor 必须给出"哪些能力会降级"的一句话，不得只报错。

## 3. eval bench 子命令

```text
panoptes eval bench \
  --manifest eval/bench/traffic_quality_v1/manifest.yaml \
  --out eval/runs/<run_id> \
  [--gt eval/seed/gt_v3.yaml] \
  [--repeats 2] \
  [--allow-cost] \
  [--lang zh|en] \
  [--baseline <run_id|dir>]
```

| 选项 | 说明 |
|---|---|
| `--manifest` | 分层评测清单（见 [benchmark-manifest.schema.json](benchmark-manifest.schema.json)） |
| `--out` | 评测产物目录（gitignore） |
| `--gt` | GT 版本；默认从清单的 `gt_version` 解析 |
| `--repeats` | 每配置重复次数；默认 2，关键指标取中位数并保留 min/max |
| `--allow-cost` | **真实运行必须显式开启**；默认 fixture/离线模式，零 token |
| `--lang` | 报告语言；指标名/状态双语 |
| `--baseline` | 基线运行；缺省用同 benchmark/GT 的最新已批准基线 |

**产物**：

```text
<out>/
├── quality_report.json      # QualityReport（分场景 + 总体 + 硬负样本）
├── quality_report.md        # 中/英报告
├── runs/<case_id>/          # 每条视频的 events.json / perception.json / run_log.json
└── fingerprint.json         # 配置指纹（模型/版本/参数/GT，脱敏）
```

**退出码**（在 001 的 0–8 基础上新增）：

| 码 | 含义 |
|---|---|
| `0` | 评测完成，硬负样本门禁通过、无非预期回归 |
| `9` | 评测完成，但硬负样本门禁失败（任一硬负样本 confirmed collision）或关键回归（摩托车未 confirmed） |
| 其余 | 沿用 001：2 用法、3 不可解码、4 网关/凭证、5 场景包/标定/清单校验失败、6 预算耗尽、7 解析全失败、8 中断 |

**门禁规则**：

- `hard_negative_confirmed > 0` → 退出码 9，报告顶部标红。
- 摩托车—MPV 未 confirmed 或定位超出 ±1s → 退出码 9。
- `confirmed_with_invalid_measurement > 0` → 退出码 9。
- 运行不完整/预算耗尽 → 退出码 6，不得输出"通过"结论。

## 4. 兼容性

- 不传新增选项时，行为与 001 基线一致：`perception=auto` 在模型不可用时自动回退 legacy。
- 旧脚本的 stdout 摘要仍以 `#PANOPTES_SUMMARY` 开头；新增字段只追加，不删除。
- `--out` 目录布局保持 001 契约；`perception.json` 是新增文件，旧消费者可忽略。
