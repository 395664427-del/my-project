# VRU 验证（US3 / T055）

**日期**：2026-10-21

## 已验证的机制

- 快速骑手在 12fps 下跨 `person`/`motorcycle` 类别抖动时保持**单条轨迹**（中心距二级关联）；
- 框长宽比塌缩 + 高度下降时，轨迹类别重分类为 `fallen_person`；
- 夜间/低分辨率会下调置信度并写限制，不会把“没看清”写成“无事故”。

测试：`tests/integration/test_vru_perception.py`（3 项全部通过）。

## 尚未验证

- **SC-006 的 30 段 VRU 召回 ≥90%、倒地骑手进入测量 ≥80% 未执行**：仓库没有 30 段独立
  VRU 视频，只有合成机制测试。不得用机制测试冒充召回结论。
- D-FINE 11 类权重尚未训练/导入；当前 YOLOX 兜底只能区分 6 类。

## 下一步

1. 采集/授权 30 段含电动车/自行车/行人的视频，覆盖白天/夜间/遮挡；
2. 导入 D-FINE-S 路用户权重并填 `var/models/manifest.yaml` 的 sha256；
3. 跑 `panoptes eval bench --allow-cost`，把 SC-006 结果写回本文件。
