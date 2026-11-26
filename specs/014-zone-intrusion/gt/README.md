# GT: zone_intrusion（spec 014）

人工标注基准集。**媒体不入 Git**：本目录只放标签 JSON；视频放 `var/demo_corpus/`（已 gitignore）。

## 格式（`zone_intrusion_gt_v1`，版本守卫，评测命令拒绝未知版本）

```json
{
  "version": "zone_intrusion_gt_v1",
  "video_sha256": "<视频文件 sha256>",
  "source": "var/demo_corpus/<file>.mp4（注释性引用，不入库）",
  "zones": [
    {"name": "track_corridor", "polygon": [[x, y], ...]}
  ],
  "intrusions": [
    {"zone": "track_corridor", "person_id": "p1",
     "interval_s": [12.0, 25.5], "note": "蓝衣儿童"}
  ],
  "trains": [
    {"interval_s": [2.5, 15.0], "present": true}
  ],
  "notes": ["固定机位", "标注口径：脚点入区即算进入"]
}
```

## 标注口径

- **进入/离开**：以人员 bbox 底部中心点（脚点）越过区域多边形边界的时刻为准；多边形在 1280×720 坐标系下标注。
- **区间对齐**：评测按 ±1s 容差做事件对配对（一个 GT 区间 ↔ 一个预测事件）。
- **列车真值**：`present: true/false` 逐区间给出，驱动裁决正确率（SC-008）。
- 同一人多次进出按多区间拆分标注；滞留 <3s 的极短进入也标注（评测口径区分事件阈值与 GT 事实）。

## 首段 GT（T035）

来源：原型已验证的铁路沿线片段（v2 `30feb4d2…mp4`，19.29s）。T035 由人工按上述口径
标注后落 `zone_intrusion_gt_v1.json`；在人工确认前，任何 SC-001/SC-008 数字只能写
"待验证目标"（宪法 V：不得把原型运行证据说成准确率结论）。
