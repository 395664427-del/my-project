# 分层评测验证（US6 / T080）

**日期**：2026-10-21

## 已执行（零 token）

- 60 条 fixture 清单通过 `benchmark-manifest.schema.json` 校验，硬负样本 30/60；
- GT v3 通过 `gt_v3.yaml` 加载；
- 完美预测回放：TP=2、硬负 confirmed=0、门禁通过；
- confirmed + invalid 预测：门禁失败并返回退出码 9；
- 测试：`tests/integration/test_benchmark_fixture.py`。

## 未执行（必须诚实声明）

- **真实 60 段独立语料评测未执行**：仓库只有 5 段种子视频，60 条清单是
  fixture 派生（同一视频多次分桶），不能代表真实召回/误报；
- `--allow-cost` 真实评测未授权，未产生模型费用；
- **T099 尚未并入**：jilin（旁观行人 / 行驶撞停放）、摩托车—MPV、白车硬负样本还没有
  进入真实基准矩阵；它们与 60 段真实评测一并执行，不得只跑 fixture；
- SC-001/002/003/004/008 的真实数值因此**没有结论**。

## GT 冲突（必须人工裁决）

- `van_lane_change_rear_end.mp4`：gt_v2 登记 20–26s 追尾碰撞；spec 008 将
  19.9–26.9s 白车超车段定义为硬负样本。gt_v3 暂按 spec 008 记为空事件 +
  `hard_negative=true`，并在 `notes` 记录冲突。生产门禁前必须由人工复核裁决。

## 下一步

1. 准备 60 段独立视频，覆盖 6 类场景/相机分层，硬负样本 ≥50%；
2. 填 `manifest.yaml` 的真实 URI/sha256，替换 fixture 派生条目；
3. 在授权费用后运行：

   ```bash
   panoptes eval bench --allow-cost
   ```

   把 metrics.json / report.md 链接回本文件。
