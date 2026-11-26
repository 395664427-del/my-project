# Quickstart: 013 交通流统计（flow_stats）

## 前置

- 权重：`scripts/fetch_smallmodel.sh`（`var/models/yolox_s.onnx`）
- 字体（zh HUD）：`src/panoptes/assets/fonts/NotoSansSC-Regular.otf`（已随仓库）

## 1. CLI 直接统计

```bash
.venv/bin/python -m panoptes.cli stats <video.mp4> --out runs/stats_demo --lang zh
```

产物（runs/stats_demo/）：`report.zh.md`/`report.en.md`/`report.md`、`ledger.json`、
`frames/`（逐车截图）、`video_annotated.mp4`（统计 HUD）、`run_log.json`、
`player_package.json`。

## 2. 平台任务

```bash
curl -X POST http://127.0.0.1:18898/api/tasks -H "Content-Type: application/json" \
  -d '{"video_id": "v_…", "mode": "statistics", "pack": "flow_stats"}'
```

任务详情页播放器默认播标注视频（可切原始）；报告页渲染截图画廊。

## 3. 聊天入口

对已登记视频问"数一下有多少辆车、每辆停了多久" → flow_stats Recipe 计划 → 确认执行。

## 4. 评测

```bash
.venv/bin/python -m panoptes.cli eval flow-stats --run-dir runs/stats_demo
```

GT 待人工标注（见 `gt/README.md`）。

## 验收走查清单

- [ ] 台账三指标口径与报告一致；重跑 diff 为空（SC-005）
- [ ] HUD 面板数字在 t=10/45/155s 与台账推导一致
- [ ] 0 检出视频 → 报告给"0 检出 + 配置有效性"而非"没有车"（诚实空）
- [ ] 权重缺失 → 任务 failed 且 error 指向 fetch_smallmodel.sh
- [ ] 聊天统计请求 → flow_stats 计划（非抽样兜底，宪法 IX）
