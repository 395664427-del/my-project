# Quickstart: 在线视频运行时（本地 1 路 → 4 路）

**Date**: 2026-10-31 | **Spec**: [spec.md](./spec.md) | **Plan**: [plan.md](./plan.md)

> 目标：**不接真实相机**，用本地循环推流把在线链路跑起来，验证 SC-001/003/005/013 的工程部分。
> 全程约 30 分钟；不需要 GPU（CPU + ONNX Runtime 即可，帧率会低）。

---

## 0. 前置

| 项 | 要求 |
|---|---|
| Python | 3.11+，已装 `.venv` |
| 依赖 | `pip install -e '.[perception,live]'`（`av` 可能与系统 ffmpeg 冲突，失败则退回 `opencv` 解码） |
| 模型 | `var/models/yolox_s.onnx`（已有）；可选 `rfdetr_n.onnx` |
| 视频 | `eval/videos/*.mp4` 或 `var/demo_corpus/bulk/*.mp4` |
| 端口 | 8554（mediamtx）、18898（平台默认） |

---

## 1. 起一个本地 RTSP 服务器

```bash
docker run --rm -p 8554:8554 bluenviron/mediamtx
```

## 2. 把本地视频循环推成 1 路"模拟相机"

```bash
ffmpeg -re -stream_loop -1 -i eval/videos/jilin_tonghua_rear_end.mp4 \
  -c copy -f rtsp rtsp://127.0.0.1:8554/cam01
```

4 路：重复命令，换 `-i` 与 `cam02..cam04`。**注意**：`-c copy` 保留原始时间戳节奏；
若源是 30 fps、你想压到 5 fps 采样，由运行时 `sampler` 负责，不要在 ffmpeg 侧改。

## 3. 启动平台与 live 守护

```bash
# 终端 A：平台 API
panoptes serve --port 18898

# 终端 B：在线运行时（edge profile）
panoptes live --profile edge --config var/live.yaml
```

`var/live.yaml` 最小示例：

```yaml
site:
  id: st_local
  name: 本地验证站
cameras:
  - id: cam01
    name: 测试-01
    stream_kind: rtsp
    stream_ref: rtsp://127.0.0.1:8554/cam01
    zones:
      - id: zone_a
        name_zh: 测试区域
        name_en: Test zone
        polygon: [[200, 400], [1700, 400], [1700, 1000], [200, 1000]]
    rules:
      - primitive_ids: ["P02", "P04"]
        params: { "P02.min_dwell_s": 8, "P04.tol_deg": 90 }
```

## 4. 验证清单（逐条打勾）

| # | 验证 | 命令/操作 | 期望 |
|---|---|---|---|
| 1 | 相机登记 | `curl -s localhost:18898/api/cameras \| jq` | 返回 `cam01`，`state` 变 `online` |
| 2 | 值班台 | 浏览器开 `http://localhost:18898/duty.html`（登录后） | 4 宫格 + 告警队列；未连后端时标注「演示数据」 |
| 3 | 观测落库 | `sqlite3 var/panoptes.db "select count(*) from tracklets"` | 持续增长 |
| 4 | 事件生成 | 让目标在 `zone_a` 停留 >8 s | `live_events` 出现 1 条 `person_dwell` |
| 5 | 前因回捞 | `curl .../events/{id}` 看 `evidence.clip` | 片段覆盖触发前 ≥10 s |
| 6 | 去重 | 持续停留 3 分钟 | 仍只有 **1 条**事件（多次升级） |
| 7 | SSE | `curl -N .../api/live/stream` | 收到 `event: alert` |
| 8 | 驳回静默 | `POST .../reject` 后再触发 | 不重复推送；库里 `refuted` |
| 9 | 断流恢复 | `docker stop mediamtx` 30 s 后重启 | 自动重连，覆盖缺口记录 |
| 10 | 时钟偏差 | 人为改系统时间 +2 s（或注入） | 事件标 `clock_untrusted` |

## 5. E1 压测（4 路，30 分钟）

```bash
python scripts/smoke_live.py --cameras 4 --duration 1800 --report var/live_e1.json
```

产出指标（写入 `var/live_e1.json`）：

- 首警延迟 p50/p95（从原语触发到 `live_events` 落库）
- 前因回捞耗时 p50/p95
- CPU / 常驻内存 / 带宽（观测与裁片）
- 丢帧率、解码错误、重连次数

**判定**：首警 p95 >10 s 或 4 路内存 >4 GB → 触发 `plan.md` 的"性能不达标"缓解路径。

## 6. 常见问题

| 现象 | 原因 | 处理 |
|---|---|---|
| `av` 装不上 | 系统 ffmpeg 版本冲突 | 退回 `opencv` 解码路径（性能下降，功能不变） |
| 相机一直 `offline` | 凭据/端口/网络 | `GET /api/cameras/{id}/health` 看 `checks.stream` |
| 事件不生成 | 区域为空/阈值过高/采样过低 | 看 `primitives` 是否触发；调 `P02.min_dwell_s` |
| 片段 409 | 仍在生成 | 10 s 后重试，最多 3 次 |
| 内存持续涨 | 环形缓冲未按 GOP 释放 | 检查 `ringbuf` 的 `max_bytes` 与释放日志 |

## 7. 与 GPU/边缘盒子的差异

- 本机 CPU：YOLOX-S 约 **26 inf/s**（[实测]），4 路 @5 fps 需 20 inf/s，刚好够；
- Orin NX/Nano：用 TensorRT + INT8，预期 3–5× 吞吐（**未实测**，需 E1 在目标硬件复跑）；
- 无 GPU 时建议 3 fps + 运动门控，并如实声明采样率与漏检风险。
