# flow_stats GT v1（人工标注真值）

`flow_stats_gt_v1.json` 是 flow_stats 场景包的评测真值（T033），**必须人工标注/确认**，
机器产物不得冒充 GT。媒体文件不入 Git；本目录只放标签 JSON。

## 文件格式（flow_stats_gt_v1）

```json
{
  "version": "flow_stats_gt_v1",
  "video_sha256": "<源视频 sha256>",
  "video_name": "vlc-record-….mp4",
  "duration_s": 183.83,
  "counts": {"car": 0, "bus": 0, "truck": 0, "motorcycle": 0, "bicycle": 0},
  "stop_segments": [
    {"class": "truck", "start_s": 28.0, "end_s": 58.0}
  ],
  "notes": "标注口径：出现在画面内的车辆即计（无进出闸口线）；骑手与摩托车合为一辆；停车段 ≥3s，按起止秒记录。"
}
```

## 标注口径（与 spec 013 一致）

1. **计数**：画面内出现即计；骑手不单独计数；自行车计入车辆。
2. **停车段**：速度 < 阈值持续 ≥3s；起止时间精确到秒；同一辆车可有多段。
3. **修订留痕**：每次修订在 `notes` 追加修订原因与日期（宪法评测契约：GT 审计）。

## 待办（T033 blocker）

- [ ] 184s 道口片段人工标注（分车型车辆数 + 每车停车段）——由使用方标注或确认
- [ ] 确认后运行 `panoptes eval flow-stats --run-dir <统计产物目录>` 产出基线，写入 `../baseline.md`
