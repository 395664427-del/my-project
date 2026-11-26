# Quickstart & Validation Guide: `047-long-video-tiered-context`

> 本指南记录 `047` 在真实实现后必须跑通的端到端验收场景与回滚守则（实现前为目标验收命令）。

## 前置条件
1. 本地具备 `/opt/homebrew/bin/ffmpeg` 与 `ffprobe`。
2. 桌面测试素材就绪：`/Users/jameswang/Desktop/videoTest`（含 22 段 30 分钟 MPEG-PS 样本与 `130_4K...mp4` 15 分钟样本），以及本地检测权重 `var/models/yolox_s.onnx`。
3. 数据库迁移应用至 `V33`（兼容旧 `V30/V31` 快照；未占用 `V32`）。

## 验证场景一：MPEG-PS / VFR 归一化与三源唯一时基（SC-001）
```bash
# 1. 验证原 MPEG-PS 与带损坏 mp2 音轨的文件入库不报 500、自动无损转封并产实测 PTS 时基
PATH="/opt/homebrew/bin:/usr/local/bin:$PATH" PYTHONPATH=src .venv/bin/pytest -q \
  tests/unit/test_tri_source_timebase.py tests/integration/test_ingest_normalization_and_probe.py

# 2. 抽样对桌面 30 分钟素材运行实测探针，核对 duration_s ≈ 1800.0s（而非 612.04s）、且与 CV 路径一致
PATH="/opt/homebrew/bin:/usr/local/bin:$PATH" PYTHONPATH=src .venv/bin/python -c '
from panoptes.media.probe import probe
p = probe("/Users/jameswang/Desktop/videoTest/HGN-DVR03_HGN 113 PC 1_20260729150000_20260729153000.mp4")
assert 1798.0 <= p.duration_s <= 1802.0, p.duration_s
print("OK duration_s=", p.duration_s, "vfr=", getattr(p, "vfr", None))
'
```

## 验证场景二：分片冷建档断点续跑 & 五级上下文逐出（SC-002 ~ SC-004）
```bash
# 验证 LongVideoCatalog 平台组合根接线、中断恢复零重算、L2 体积受控与 L4 历史图片零泄漏
PATH="/opt/homebrew/bin:/usr/local/bin:$PATH" PYTHONPATH=. .venv/bin/pytest -q \
  tests/unit/session/test_five_tier_context_eviction.py \
  tests/integration/test_long_video_catalog_platform_wiring.py
```

## 验证场景三：用户纠错零重解码重算 & 审批进化门控（SC-005 ~ SC-006）
```bash
# 验证规则改写零重解码/零感知重算 + 学习队列 pending_review 隔离 + active 后相似视角建议注入与一键停用
PATH="/opt/homebrew/bin:/usr/local/bin:$PATH" PYTHONPATH=. .venv/bin/pytest -q \
  tests/unit/session/test_causal_invalidation_and_recompute.py \
  tests/integration/test_learning_approval_and_scene_evolution.py
```

## 架构守卫回归（必过）
```bash
PATH="/opt/homebrew/bin:/usr/local/bin:$PATH" ruff check src tests
.venv/bin/python scripts/check_session_architecture.py --check --tree WORKTREE
.venv/bin/python scripts/dispatch_fingerprint.py --check
.venv/bin/python scripts/check_i18n.py --check
./scripts/check-secrets.sh
```
