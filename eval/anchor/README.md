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

## 锚点源（本仓库登记了两个）

| 锚点 | 来源 | 许可 | 视频托管 | 形态 |
|---|---|---|---|---|
| **MINERVA** | `neptune` 仓库（arXiv:2505.00681） | **CC BY 4.0**（标注与配套材料） | 不托管——只给 YouTube ID | 公开 JSON + YouTube ID + yt-dlp |
| Neptune | `neptune` 仓库（arXiv:2412.09582） | **CC BY 4.0** | 同上，只给 YouTube ID | 同上 |
| TempCompass | HuggingFace `lmms-eval/TempCompass` | **CC BY-NC 4.0（仅学术研究）** | 随包提供 | parquet + 随包 zip |

> **口径提醒**：数据集**页面上的许可标签不等于原始素材许可**。MINERVA / Neptune 的
> 标注按 DeepMind `neptune` 仓库声明为 **CC BY 4.0**；但**视频本身是 YouTube 上的第三方内容**，
> 本项目只把它们当作**内部学术评测的输入**，**不再分发**。
> TempCompass 的许可与之**不同**（CC BY-NC 4.0，仅学术研究）——**两个源的许可不得混写**。

## 固定口径句（唯一允许的说法）

| 语言 | 固定措辞 |
|---|---|
| zh | **外部锚点上的选择题准确率**（同义写法：外部基准上的选择题准确率） |
| en | **multiple-choice accuracy on an external anchor (external benchmark)** |

- 这是 **MCQ（选择题）口径**：锚点给的是第三方题面与第三方选项答案，**不是**事件级 GT。
- 因此该数字**只能**表述为"外部锚点上的选择题准确率"，
  **不得**写成产品准确率、事件召回率、时间定位准确率或安防结论（宪法 VI；042 FR-018 / FR-025）。
- **MINERVA 属 `non_independent_regression` / 外部锚点**，**不进 043 的 SC-008 / SC-009 认证分母**
  （043 的认证分母只能由独立人工标注案例构成）。
- 两个锚点源的成绩**不得合并成一个分母**，也**不得互相替对方背书**：
  TempCompass 是冲突对口径，MINERVA 是带人工轨迹口径。

## 红线（由 `tests/unit/test_anchor_boundary.py` 逐条断言）

| # | 红线 | 断言方式 |
|---|---|---|
| **L1** | 锚点数据**不得进版本库** | `git ls-files var/anchors` 必须为空 |
| **L2** | **产品代码不得 import 锚点模块** | `src/panoptes/{agent,pipeline,platform,scenario}` 不得 import `panoptes.eval.anchor` |
| **L3** | 锚点**不得直接依赖模型网关** | `src/panoptes/eval/anchor.py`（存在时）与 `scripts/anchor_minerva.py` 都不得 import `panoptes.llm`——判分必须可离线重放 |
| **L4** | **不得用锚点成绩宣称产品准确率** | 报告头必须带许可声明（**按锚点源分别**）；`scripts/check_anchor_citations.py` 扫描 `docs/**/*.md` 与根 `*.md` 里的锚点数字，缺声明即非零退出 |
| **L5** | **锚点成绩不进 043 认证分母** | 本文件与锚点运行器的产物必须显式声明 MINERVA 不进 043 的 SC-008 / SC-009 |

## 允许的表述

- ✅ "在 MINERVA（外部锚点，CC BY 4.0，仅学术研究）上，统一 Agent 的**外部锚点上的选择题准确率**为 X，
  最强简单基线为 Y，Z 项未复核。"
- ✅ "锚点成绩只用于回归与对照，不构成产品准确率声明。"
- ✅ "MINERVA 属外部锚点 / `non_independent_regression`，不进 043 的 SC-008 / SC-009 认证分母。"

## 禁止的表述

- ❌ "系统视频召回率达 X%"（MINERVA 是**选择题**口径，与事件级召回不是一回事）
- ❌ "准确率超过 Gemini / Seed"（跨模型比较必须同题同预算同提示，且锚点不是产品指标）
- ❌ 把锚点题目/视频**复制进仓库**或**对外分发**（视频是 YouTube 第三方内容）
- ❌ 把 MINERVA 与 TempCompass 的数字**加在一起**当一个"锚点准确率"
- ❌ 把 MINERVA 成绩**计入 043 的认证分母**

> 注：论文里各模型在 MINERVA / TempCompass 上报出的成绩是**外部文献数字**，不是我们系统的数字，
> 引用时必须写明出处，不得省略成"我们达到了 X%"。

## 数据获取

```bash
# MINERVA 标注（公开直连，无需鉴权）
curl -L -o var/anchors/minerva/minerva.json \
  https://storage.googleapis.com/neptunedata/minerva.json

# 规范化 + 分层抽样（不触网）
python scripts/anchor_minerva.py prepare --dataset minerva

# 视频（YouTube；本仓库只给 ID，需要能访问 YouTube 的网络；断点续传）
python scripts/anchor_minerva.py videos --selection var/anchors/minerva/selection.json

# 当前状态（许可、notice、已下载计数）
python scripts/anchor_minerva.py status
```

## 本地抽样口径（`prepare`）

- **时长三档**（沿用 MINERVA 论文 Fig. 3(c)）：`<5min` / `5–15min` / `>15min`，
  以 reasoning 轨迹里**最晚时间戳**作为视频长度的代理；**按视频统一**（同一视频的所有题合并计算），
  不按单题计算。
- **每个视频取几道题**，并尽量**题型不重复**（Counting / Temporal Reasoning / Reading…）。
- `--require-local` 只选**本地已有视频**的题，保证选集现在就能跑。
- 抽样只用于**跑通管线**，**不构成准确率声明**。

## 本机现状（2026-11-17 核实）

| 项 | 值 |
|---|---|
| 标注 | `minerva.json` **1269 题 / 184 视频**（100% 带人工 reasoning 轨迹与时间戳）；`neptune_full.json` **2955 题 / 2175 视频**（带技能标签，无轨迹） |
| 题表 | `items_minerva.jsonl` **1269 行** |
| 选集 | `selection.json` **66 题 / 22 视频**，三档 **18 / 24 / 24**，**22/22 本地齐备** |
| 视频 | `videos/` **30 个 mp4（约 1.5GB）**，全部 gitignore、不入库、不重分发 |
| 溯源 | `SOURCE.json`（URL / 获取时间 / sha256 / 许可 / notice）、`videos.manifest.json`（每个 YouTube ID 的 ok / failed + 原因） |

> 论文报告的 MINERVA 规模是 1515 题 / 223 视频；**本机 `minerva.json` 是其子集**（1269 题 / 184 视频）。
> 引用时必须写清用的是哪一份，不得混用论文量级。

## 已知边界（必须写进任何报告的"已知局限"）

- **YouTube 下载在早期一轮 24 个视频里有 3 个失败**：`videos.manifest.json` 记 `timeout` 与分片残留，
  终端原始报错是 `Please sign in` / `The page needs to be reloaded` 的**登录墙与机器人校验**。
  **无 cookie 无解**，因此选集用 `--require-local` 收敛到 **22 视频 / 66 题**。
  这是**可复现性限制**，**不是"已跑全量"**——收敛后的子集不得被称作全量。
- **"可复现"的准确含义**是"给定本地已落盘的视频 + 已记录的 sha256 可复现"，
  **不是**"任何人重跑都能拿到同一批视频"（视频不随数据集托管）。
- **MINERVA 侧目前只有数据侧是真的**：判分器与报告渲染器尚未实现，
  **因此 MINERVA 目前没有任何成绩**，任何产物里都不得出现 MINERVA 的准确率数字。
- 锚点提示词模板见 [`prompt_v1.md`](./prompt_v1.md)，版本 **`anchor-prompt@1.0`**（zh/en 双行，
  要求"选项字母 + 证据时间"；**两个锚点共用同一套输出契约**）。
