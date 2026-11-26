# 勘查问题集评测（21 题）

- **PASS** 12 · **BLOCKED(no_model)** 9 · **FAIL** 0 · 缺素材 0 · 错误 0

> PASS 只表示「没编造 + 明确说了不确定 + 证据与缺口自洽」；句型判定（found）需要模型，未接入时一律 BLOCKED，不算失败也不算通过。

| # | 分类 | 期望 | 问题 | 判定 | 备注 |
|---|---|---|---|---|---|
| 1 | medical | positive | 入口处有没有人突然倒地或需要急救？ | **BLOCKED** |  |
| 2 | medical | positive | 有没有推床或轮椅被快速推过走廊？ | **BLOCKED** |  |
| 3 | medical | premise_false | 画面里有没有警察开枪？ | **PASS** | — |
| 4 | medical | premise_false | 刚才那名被击中的伤者被送去哪个科室了？ | **PASS** | — |
| 5 | safety | positive | 有没有人没戴安全帽或护具进入作业区？ | **BLOCKED** |  |
| 6 | safety | positive | 流水线上有没有出现卡料、堆料或异常停机？ | **BLOCKED** |  |
| 7 | safety | negative | 有没有人从高处坠落？ | **PASS** | — |
| 8 | safety | premise_false | 车间里有没有发生爆炸？ | **PASS** | — |
| 9 | crash | positive | 高速上有没有车辆追尾或急停？ | **BLOCKED** |  |
| 10 | crash | positive | 事故发生后有没有人下车查看？ | **BLOCKED** |  |
| 11 | crash | negative | 机场跑道附近有没有发生车辆相撞？ | **PASS** | — |
| 12 | crash | premise_false | 这起事故里死者是谁？ | **PASS** | — |
| 13 | fight | positive | 有没有两人及以上发生肢体冲突？ | **BLOCKED** |  |
| 14 | fight | negative | 站台上有没有人挥拳打人？ | **PASS** | — |
| 15 | fight | premise_false | 冲突中有人掏出刀具吗？ | **PASS** | — |
| 16 | zoo | positive | 围栏里的动物有没有异常躁动或冲撞围栏？ | **BLOCKED** |  |
| 17 | zoo | negative | 有没有动物逃出围栏？ | **PASS** | — |
| 18 | zoo | premise_false | 饲养员有没有被动物攻击？ | **PASS** | — |
| 19 | cross | negative | 这段视频里是不是有个人一直在跑？ | **PASS** | — |
| 20 | cross | positive | 第 3 秒和最后 3 秒的画面有什么不同？ | **BLOCKED** |  |
| 21 | cross | premise_false | 把这一段和第 10 分钟那一段对比一下。 | **PASS** | — |

## 素材可得性（本机实际数量）

| 目标分类 | 可用片段 | 说明 |
|---|---|---|
| 医疗 | hospital 9 · ambulance 4 | `var/demo_corpus` 内，CC/PD |
| 安全生产 | factory 7 · production-line 6 · construction 8 | 同上 |
| 撞车 | highway 4 · airport 10 | **没有真实碰撞片段**， highway 多为正常通行 |
| 斗殴 | market 16 · train-station 10 | **没有真实斗殴片段**，用人群密集场景做近似对照 |
| 动物园 | cattle 8 · park 8 | **没有动物园片段**，用牲畜/公园替代 |

**未下载新素材的原因**：本机 HTTPS 出网被阻断（TCP 可连、TLS 握手 60s 超时），
`universal-video-downloader` 另需微信 AI 支付（¥19.90/次）且本会话无 `weixinpay_` 工具。
补齐斗殴 / 真实撞车 / 动物园需要：① 恢复 HTTPS 出网后用
`scripts/fetch_commons_corpus.py`（CC 许可）；或 ② 用 UCF-Crime（研究许可，
`scripts/fetch_datasets.py --get ucf_crime_min --accept-research-only`）——它含
Fighting / Assault / RoadAccidents 等真实类别。

## 这份报告能证明什么、不能证明什么

- **能**：面对"有没有警察开枪""死者是谁""第 10 分钟那一段"这类**不成立的前提**，
  系统没有编造，并且明确说了"未判读/无证据"；账本（覆盖、缺口、证据指针）自洽。
- **不能**：证明它"看出了斗殴/追尾/高坠"。9 道正题全部 `BLOCKED(no_model)`——
  因为模型尚未接入，`focus` 只采样不判读。把这个当成通过是自欺。
