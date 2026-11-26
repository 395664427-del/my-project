# 感知模型与许可（spec 008）

本文件记录生产链路允许的模型、权重来源、许可与降级行为。**权重不进仓库**；
清单在 `var/models/manifest.yaml`，加载器会校验 sha256 与许可白名单。

## 允许进入生产的许可

`Apache-2.0` / `MIT` / `BSD-2-Clause` / `BSD-3-Clause` / `ISC` / `MPL-2.0`。

以下许可默认 **拒绝**（加载器标记 `license_blocked`）：

- AGPL / GPL：YOLO11 / YOLO26（Ultralytics）等；
- CC-BY-NC：Depth Anything V2 Base/Large、部分 DINOv3 变体；
- 任何要求“非商业使用/仅研究”的权重。

## 模型清单

| 用途 | 首选 | 许可 | 输入 | 说明 |
|---|---|---|---|---|
| 路用户检测 | D-FINE-S ONNX | Apache-2.0 | 960×960（导出失败回退 640+2×2 tiling） | 11 类：person/rider/bicycle/e_bike/tricycle/motorcycle/car/van/truck/bus/fallen_person |
| 检测兜底 | YOLOX-S COCO ONNX | Apache-2.0 | 640×640 | 只区分 6 类；van/e-bike/rider/fallen_person 不可区分，必须在报告标注 |
| 跟踪 | 本地 ByteTrack 风格实现 | 仓库代码 | — | 不依赖 BoxMOT/torch |
| 分割 | OpenCV GrabCut | OpenCV 许可（Apache-2.0） | — | 每个 track 独立分割，退化时回退框掩码 |
| 姿态（可选） | RTMPose/RTMW ONNX | Apache-2.0 | 模型清单声明 | v1 未内置 top-down 预处理；缺失时用框长宽比线索 |
| 深度 | 不进入 v1 | — | — | 单目深度在无标定时是相对值，不能当真实距离 |

## 细调数据来源

- COCO（Apache-2.0 工具链）；
- EBD（电动车图像，研究用途；**仅用于内部评估/微调前需确认条款**）；
- OnSiteVRU（中国 VRU 轨迹，研究用途）；
- 租户授权数据（必须脱敏、可撤回、按租户隔离）。

细调后的权重必须重新记录 `sha256`、训练数据版本与许可；没有记录的权重不得上线。

## 降级矩阵

| 场景 | 行为 | 报告 |
|---|---|---|
| manifest 缺失 | 回退 YOLOX；无 YOLOX 则回退模板链路 | 写“感知模型不可用/回退模板链路” |
| sha256 不符 | 不使用该权重 | `hash_mismatch` |
| 许可被禁 | 不使用该权重 | `license_blocked` |
| onnxruntime 未安装 | 尝试 OpenCV DNN；失败则回退 | `onnxruntime unavailable` |
| CUDA 不可用 | 回退 CPU | `device=cpu` |
| 标定缺失/误差>5px | `metric_valid=false`，只输出像素/相对值 | 写“无米制标定” |
| 掩码退化>50% | `validity=invalid, gap_scan_degenerate` | 写“测量无效，无法判定” |

## 许可审计

```bash
python scripts/audit_model_licenses.py
```

脚本退出码非 0 表示存在被禁许可或清单缺字段；CI 应把它作为门禁。
