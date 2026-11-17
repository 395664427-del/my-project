# 外部锚点（External Anchor）· 许可与使用边界

> 本目录只放**说明与模板**，不放数据。所有锚点数据落在 `var/anchors/`（已 gitignore），
> **不进仓库、不重分发**。

## 为什么需要锚点

我们自己的 GT（043 的 80 例独立标注）还没采集完，**在此之前我们没有任何外部尺子**，
无法回答"我们的 Agent 比简单方法强吗"。外部锚点提供**第三方题面 + 第三方答案**，
用于两件事：

1. **回归**：同一套题在不同版本上跑，看能力是否退化（这属于 `non_independent_regression`）。
2. **对照**：与**简单基线**（单帧 VLM / 均匀抽帧 / 固定密帧 / 无记忆 / 无复核）同题同预算比较，
   证明多轮调查是否值得。

## 许可

| 锚点 | 来源 | 许可 | 视频托管 |
|---|---|---|---|
| **MINERVA** | `neptune` 仓库（arXiv:2505.00681） | **CC BY 4.0**（标注与配套材料） | 不托管——只给 YouTube ID |
| Neptune | `neptune` 仓库（arXiv:2412.09582） | **CC BY 4.0** | 同上，只给 YouTube ID |
| TempCompass | HuggingFace `lmms-eval/TempCompass` | CC BY-NC 4.0（仅学术研究） | 随包提供 |

> **口径提醒**：数据集**页面上的许可标签不等于原始素材许可**。MINERVA / Neptune 的
> 标注按 DeepMind `neptune` 仓库声明为 CC BY 4.0；但**视频本身是 YouTube 上的第三方内容**，
> 本项目只把它们当作**内部学术评测的输入**，**不再分发**。

## 红线（由 `tests/unit/test_anchor_boundary.py` 逐条断言）

| # | 红线 | 断言方式 |
|---|---|---|
| **L1** | 锚点数据**不得进版本库** | `git ls-files var/anchors` 必须为空 |
| **L2** | **产品代码不得 import 锚点模块** | `src/panoptes/{agent,pipeline,platform,scenario}` 不得 import `panoptes.eval.anchor` |
| **L3** | 锚点评测器**不得直接依赖模型网关** | `src/panoptes/eval/anchor.py` 不得 import `panoptes.llm` |
| **L4** | **不得用锚点成绩宣称产品准确率** | 报告头必须带许可声明；`scripts/check_anchor_citations.py` 扫描 `docs/**/*.md` 与根 `*.md` 里的锚点数字，缺声明即非零退出 |

## 允许的表述

- ✅ "在 MINERVA（外部锚点，CC BY 4.0，仅学术研究）上，统一 Agent 的选择题准确率为 X，
  最强简单基线为 Y，Z 项未复核。"
- ✅ "锚点成绩只用于回归与对照，不构成产品准确率声明。"

## 禁止的表述

- ❌ "系统视频召回率达 78.8%"（MINERVA 是**选择题**口径，与事件级召回不是一回事）
- ❌ "准确率超过 Gemini / Seed"（跨模型比较必须同题同预算同提示，且锚点不是产品指标）
- ❌ 把锚点题目/视频**复制进仓库**或**对外分发**

## 数据获取

```bash
# MINERVA 标注（公开直连，无需鉴权）
curl -L -o var/anchors/minerva/minerva.json \
  https://storage.googleapis.com/neptunedata/minerva.json

# 规范化 + 分层抽样（不触网）
python scripts/anchor_minerva.py prepare --dataset minerva

# 视频（YouTube；本仓库只给 ID，需要能访问 YouTube 的网络；断点续传）
python scripts/anchor_minerva.py videos --selection var/anchors/minerva/selection.json
```

## 本地抽样口径（`prepare`）

- **时长三档**（沿用 MINERVA 论文 Fig. 3(c)）：`<5min` / `5–15min` / `>15min`，
  以 reasoning 轨迹里**最晚时间戳**作为视频长度的代理。
- **每个视频取几道题**，并尽量**题型不重复**（Counting / Temporal Reasoning / Reading…）。
- 抽样只用于**跑通管线**，**不构成准确率声明**。
