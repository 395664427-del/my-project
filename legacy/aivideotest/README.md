# legacy/aivideotest —— M1 重构来源（冻结，不维护）

这两个脚本是 AIVIDEOTEST 项目（`~/Desktop/AIVIDEOTEST`）里跑出 M1 方法论原型的**实战脚本**，
按设计文档附录 A.1 作为 M1 的**直接重构来源**存入本仓库。**它们是历史快照，冻结不改**。

| 文件 | 承载的方法论 | M1 去向 |
|------|-------------|---------|
| `validate_balanced.py` | 滑窗初筛（5s 窗/2s 步长/10fps/贴尾窗）+ 紧凑两行提示词 + `parse_verdict` 宽词表否定优先 + 并发/重试/指数退避 + 窗口缓存断点续跑 + 帧内时间戳叠加 | P0 策略决策 → T2/T3（抽帧+调用）→ 预算断路器；缓存键设计（视频 hash + 窗区间 + fps + 宽度 + 提示词版本） |
| `interrogate_spikes.py` | 15fps 专项审问（召回优先提示词）+ **阳性对照组**（已知事故段验证审问配置本身有效） | P2 聚焦审问 + 对照窗标定 |

## ⚠️ 两处必须知道的事实（复核过，与设计文档表述有出入）

### 1. 帧差 / SSIM / 模板匹配 / 相位相关**在 legacy 里没有实现**

设计文档附录 A.1 写"帧差突变检测 → `interrogate_spikes.py` 内"，但**实际检索两个脚本全文，
没有任何帧差、SSIM、模板匹配或相位相关的代码**——它们只留下了当时跑出的**结果常量**
（`interrogate_spikes.py` 的 `CASES` 里硬编码了"jilin 全片最大突变 39.2s""突变 28/30s"等时刻）。

**后果**：设计文档 A.1 所称的"M1 直接重构来源"对这些部件不成立——**L0/L4 必须从零实现并重新基线**
（已在 `src/panoptes/signals/` 实现，并在真实种子视频上复核：jilin 的四个突变时刻
在原始帧差榜上的排名为 1/3/4/20，见 `frame_diff.py` docstring）。

### 2. 内联 GT 与 `gt_v2` 直接冲突

`validate_balanced.py` 的 `VISUAL_GT` 把 motorcycle 事件记在 **24.0-30.0s**，
而权威真值 `eval/seed/gt_v2.yaml` 记在 **2.0-4.5s**。两者不可能同时正确。

- 以 **`eval/seed/gt_v2.yaml` 为唯一评测口径**（它来自 `generate_mincpm_notebook.py`
  的 `CRASH_GT`，是经 2026-10-19 审计修正后的版本）；
- legacy 脚本是**冻结的历史快照**，其中的 GT 常量**不得**用于任何评测。

## 重构纪律（务必遵守）

1. **不要照搬硬编码路径**：两脚本含 `/Users/jameswang/Desktop/AIVIDEOTEST/...` 绝对路径与 `sys.path.insert` 回退导入，重构时一律改为配置驱动。
2. **不要照搬密钥读取方式到不可控位置**：`validate_balanced.py` 头部从 `~/.kimi-code/config.toml` 正则取网关 key，这是**密钥纪律的既有范式**（宪法 Principle VIII：仅运行时注入内存、永不打印/持久化/提交）。重构后该逻辑收拢进模型路由层单点，其他模块不得自行读 key。
3. **保留的两条硬约束**：
   - `parse_verdict` 的**否定优先**语义与"输出截断要识别为解析失败而非无事故"（宪法 Principle V）；
   - 对照组必须随审问配置一同运行（宪法 Principle VI）。
4. **已知缺陷（M1 需修）**：两脚本的提示词为字符串常量、无版本号；时间戳叠加用 macOS 专有字体路径；无 SSIM 关键帧去冗；无结构化 JSON 输出要求。

## 种子评测集

5 段视频已复制到 `eval/videos/`（git-lfs 管理），真值见 `eval/seed/gt_v2.yaml`。
