# superpod fixtures（016）

**二进制不入库**：本目录只保留说明与假网关代码；视频/栅格由脚本生成。

```bash
.venv/bin/python scripts/make_superpod_fixtures.py          # 12s/60s 视频 + 4K 栅格（含无 CRS）
.venv/bin/python scripts/make_superpod_fixtures.py --long   # 追加 10 分钟 / 30 分钟
.venv/bin/python scripts/make_superpod_fixtures.py --8k     # 追加 8K（内存约 100MB）
```

产物：

| 文件 | 用途 |
|---|---|
| `clip_12s.mp4` / `clip_60s.mp4` | 快速粗扫、窗口细看、帧级验证 |
| `clip_10min.mp4` / `clip_30min.mp4` | 长视频切分与预算降档（`--long`） |
| `raster_4k.tif` | 4K + EPSG:32650 + 仿射；目标跨 tile 边界 |
| `raster_4k_nocrs.tif` | 无 CRS/仿射：必须只输出父图像素坐标（`geo=null`） |
| `raster_8k.tif` | 8K 内存上限（`--8k`） |

**纪律**：fixture 结果只证明契约与降级路径，**不得**作为召回/精度/性能结论
（与 008/012 的 fixture 纪律一致）。真实评测集见 `eval/sp_v1.yaml`。
