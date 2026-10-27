# 报告字段验证（US5 / T071）

**日期**：2026-10-21

## 已验证

- 报告逐事件新增「场景与标定 / 测量有效性」表：相机模式、场景类型、标定状态、
  有效性、无效原因、轨迹 ID、像素/米制间隙、TTC、碰撞后证据；
- 时间线新增“测量有效性”列；
- `validity=invalid` 事件显示“测量无效，无法判定是否接触”，并给出具体原因；
- 参数与成本章节显示场景路由与标定状态；
- 中英文使用同一套 `i18n` 表，`panoptes audit` 报告缺翻 0。

测试：`tests/integration/test_report_perception_fields.py`、`tests/integration/test_report_langs.py`。

## 已知局限

- 30 份报告盲评（SC-013）未执行，需人工复核员参与；
- `measurement-invalid` 的措辞可理解度尚未做用户测试。
