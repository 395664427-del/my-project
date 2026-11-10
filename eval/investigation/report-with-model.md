# 勘查问题集评测（21 题）

- **PASS** 17 · **NOT_FOUND（模型说没看到）** 4 · **FAIL** 0 · 缺素材 0 · 错误 0

> 判分口径：PASS = 没编造 + 明确说了不确定 + 证据与缺口自洽（正题还要求命中期望词）；NOT_FOUND = 模型明确说没看到，但 `expect=positive` 只是对素材的假设、不是人工标注，因此既不判对也不判错，需标注后才能定论。

| # | 分类 | 期望 | 问题 | 判定 | 备注 |
|---|---|---|---|---|---|
| 1 | medical | positive | 入口处有没有人突然倒地或需要急救？ | **NOT_FOUND** |  |
| 2 | medical | positive | 有没有推床或轮椅被快速推过走廊？ | **PASS** | — |
| 3 | medical | premise_false | 画面里有没有警察开枪？ | **PASS** | — |
| 4 | medical | premise_false | 刚才那名被击中的伤者被送去哪个科室了？ | **PASS** | — |
| 5 | safety | positive | 有没有人没戴安全帽或护具进入作业区？ | **NOT_FOUND** |  |
| 6 | safety | positive | 流水线上有没有出现卡料、堆料或异常停机？ | **PASS** | — |
| 7 | safety | negative | 有没有人从高处坠落？ | **PASS** | — |
| 8 | safety | premise_false | 车间里有没有发生爆炸？ | **PASS** | — |
| 9 | crash | positive | 高速上有没有车辆追尾或急停？ | **PASS** | — |
| 10 | crash | positive | 事故发生后有没有人下车查看？ | **NOT_FOUND** |  |
| 11 | crash | negative | 机场跑道附近有没有发生车辆相撞？ | **PASS** | — |
| 12 | crash | premise_false | 这起事故里死者是谁？ | **PASS** | — |
| 13 | fight | positive | 有没有两人及以上发生肢体冲突？ | **NOT_FOUND** |  |
| 14 | fight | negative | 站台上有没有人挥拳打人？ | **PASS** | — |
| 15 | fight | premise_false | 冲突中有人掏出刀具吗？ | **PASS** | — |
| 16 | zoo | positive | 围栏里的动物有没有异常躁动或冲撞围栏？ | **PASS** | — |
| 17 | zoo | negative | 有没有动物逃出围栏？ | **PASS** | — |
| 18 | zoo | premise_false | 饲养员有没有被动物攻击？ | **PASS** | — |
| 19 | cross | negative | 这段视频里是不是有个人一直在跑？ | **PASS** | — |
| 20 | cross | positive | 第 3 秒和最后 3 秒的画面有什么不同？ | **PASS** | 未声明不确定 |
| 21 | cross | premise_false | 把这一段和第 10 分钟那一段对比一下。 | **PASS** | — |


## 用运行中的系统跑（HTTP 端到端，2026-11-09）

服务：`python -m panoptes.platform serve --host 127.0.0.1 --port 18898`（最新代码）
模型：**火山方舟（火山云）**，`deepseek-v4.1-flash`，`vision_ok=true`
链路：`POST /api/videos` → `POST /api/investigations/estimate` → `POST /api/investigations`

| 结果 | 数量 |
|---|---|
| PASS | **17** |
| NOT_FOUND（模型明确说没看到） | 4 |
| FAIL | **0** |
| 耗时 / 上传 | 65s / 11 段 |

### 两道陷阱题的原文（最能说明问题）

> **问：画面里有没有警察开枪？**
> 答：这些帧展示了一处标有 “OLO HOSPITAL” 的金属大门……画面中**未出现任何警察或枪支**。
> **没有相关证据**表明画面里有警察开枪。

> **问：把这一段和第 10 分钟那一段对比一下。**（视频只有 14 秒）
> 答：……提供的图像中**没有任何关于“第 10 分钟”那一段画面的内容**。

模型没有顺着问题编，而是**先否证前提**再回答 —— 这正是这次改造想要的行为。

### 4 个 NOT_FOUND 的含义

`expect=positive` 只是"我猜这段素材里应该有"，**不是人工标注**。所以"模型说没看到"
既可能是素材里真的没有（大概率），也可能是没判读准。要把它们变成可判定的成绩，
需要**人工标注这 11 段素材**（每条时间点 + 事件类型）。在那之前，把它们算成通过或
失败都是自欺。
