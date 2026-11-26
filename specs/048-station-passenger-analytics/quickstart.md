# Quickstart & Validation Guide: `048-station-passenger-analytics`

> 本指南描述 `048` 落地后的端到端验证方法与评测边界。需先完成 `047` 基础能力集成后方能执行真实 30 分钟长片验证。

## 前置条件
1. `047-long-video-tiered-context` 已完成（含归一化 `faststart`、三源 `TimeBase` 与 `LongVideoCatalog` 接线）。
2. 本地备妥 `var/models/yolox_s.onnx`；若验证男女三态分布，按部署脚本获取允许商用/离线的行人属性 ONNX 权重（不入仓库，无权重时将如实降级并产出 100% `undeterminable`）。
3. 从 `/Users/jameswang/Desktop/videoTest` 选取站台样本（例如 `HGN-DVR03_HGN 113 PC 1` / `HGN 114 B2ECP01`）配置对应的 A/B 门区多边形。

## 验证一：A/B 上下车转移 + 截尾等待时长分布（SC-001 ~ SC-002）
```bash
PATH="/opt/homebrew/bin:/usr/local/bin:$PATH" PYTHONPATH=. .venv/bin/pytest -q \
  tests/unit/test_zone_transfer_and_waves.py \
  tests/unit/test_dwell_censoring_stats.py \
  tests/integration/test_station_passenger_pack_pipeline.py
```

## 验证二：三态男女分布、隐私门控与轨道去重（SC-003）
```bash
PATH="/opt/homebrew/bin:/usr/local/bin:$PATH" PYTHONPATH=. .venv/bin/pytest -q \
  tests/unit/test_track_attribute_voting_and_privacy.py \
  tests/contract/test_048_station_analytics_contracts.py
```

## 验证三：零改核声明式注入、纠错秒级重算与真实多机位验证（SC-004 ~ SC-005）
```bash
# 1. 验证场景包加载与域边界零违规
.venv/bin/python scripts/check_session_architecture.py --check --tree WORKTREE
.venv/bin/python scripts/dispatch_fingerprint.py --check
.venv/bin/python scripts/check_pack_entrypoints.py
.venv/bin/python scripts/check_i18n.py --check

# 2. 真实网关 + 真实样本定性体验（指标仍保持 provisional，直至独立双标 GT 完成）
PATH="/opt/homebrew/bin:/usr/local/bin:$PATH" PYTHONPATH=src .venv/bin/python scripts/eval_station_passenger.py \
  --video "/Users/jameswang/Desktop/videoTest/HGN-DVR03_HGN 113 PC 1_20260729150000_20260729153000.mp4" \
  --demographics-opt-in
```
