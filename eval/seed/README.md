# 种子评测集

| 文件 | 状态 | 说明 |
|---|---|---|
| `gt_v2.yaml` | 只读 | 001/006 的历史种子 GT（5 段真实交通视频） |
| `gt_v3.yaml` | 现行 | 008 追加 `scene_type` / `camera_mode` / `visibility` / `hard_negative` |
| `index.json` | 索引 | 数据集清单与状态 |

## 约定

- 视频走 git-lfs；测试在文件缺失时 **skip**，不得用空文件冒充证据；
- GT 是活文档：修订必须新增版本并保留修订史，不覆盖旧版本；
- 白车段冲突见 `gt_v3.yaml` 的 `notes`，生产门禁前必须人工裁决；
- `eval/bench/traffic_quality_v1/manifest.yaml` 当前是 60 条 fixture 派生清单，
  只验证评测器结构，不代表真实召回结论。
