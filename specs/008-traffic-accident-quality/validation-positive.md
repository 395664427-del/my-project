# 正样本验证：摩托车—MPV 碰撞（US1 / T040）

**日期**：2026-10-21  
**视频**：`eval/videos/motorcycle_into_van.mp4`（1280×720，30fps，37.77s）  
**命令（零 token）**：感知引擎直接跑候选窗 0.5–3.5s；完整管线用 `StubLLMClient` 跑全片。

## 1. 感知引擎（候选 0.5–3.5s）

| 项 | 结果 |
|---|---|
| 场景路由 | fixed / intersection（光流 0.04px，单应内点率 1.00） |
| 轨迹 | car（0.50–3.42s，检测支持 0.97）、motorcycle（1.33–2.75s，0.89） |
| 测量方法 | pixel_scan（无标定，无米制） |
| 测量有效性 | `valid` |
| gap_min | 0.0 px |
| 冲击 | true（间隙 21.4px → 0 在 ≤0.42s 内归零） |
| 碰撞后证据 | deceleration + yaw_change |
| 决策 | `confirmed_collision` |
| 接触时刻 | 1.75s |
| 置信度 | 0.79 |

相关测试：`tests/integration/test_perception_pipeline.py`（通过）。

## 2. 完整管线（P0–P6，桩模型）

| 事件 | 类型/状态 | 区间 | 接触时刻 | 测量有效性 | 备注 |
|---|---|---|---|---|---|
| evt_001 | collision / confirmed | 0.0–4.5s | 1.75s | valid | 与 GT 事件 2.0–4.5s 重叠；事件中心 2.25s vs GT 中心 3.25s，差 1.00s |
| evt_002 | collision / confirmed | 19.93–26.93s | 22.10s | valid | gt_v2 未登记该事件；需人工复核是否为真实碰撞 |

`perception.json`、`events.json`、`run_log.json`、`player_package.json` 均生成；
`perception.json` 通过 008 契约校验。

## 3. 局限（必须随结论一起读）

- 当前使用 YOLOX-S COCO 兜底，**不是** 11 类路用户模型；van/e-bike/rider 不可区分。
- 无标定：所有间隙/TTC 都是像素/相对值，报告不得写米制。
- 感知阶段约 13–18s/5s 候选（CPU），尚未达到 D-FINE 的精度与速度目标。
- evt_002 与 gt_v2 不一致；在人工复核前不得把它当作已确认的真实事故。

## 4. 固定机位回归：jilin 轿车—MPV 碰撞（2026-10-21）

**视频**：`eval/videos/jilin_tonghua_rear_end.mp4`（1280×720，24fps，42.58s，海康固定枪机）
**现象**：真实碰撞发生在约 4.5–5.0s（白色 MPV 追尾/侧擦灰色轿车）。旧管线 20 个 P1 窗口全部判
“无异常”，P2 把 5s 候选否决，反而在 38.8s 输出一起“疑似碰撞”；用户看到的是“没有识别到碰撞”。

### 4.1 根因（按链路顺序）

1. **模型单方面否决了 L0 突变**：L0 在 5.0s 有强度 2.56 的突变（全片第 7），P1 窗口因前景
   提灭火器的女子吸走注意力而判“无异常”；P2 没有测量依据却直接 reject。
2. **配对排序被二维重叠误导**：旧 `rank_pairs` 只看最小框间隙，行人从停放车辆前走过
   （类别+VRU 加成）排到第一，真正的轿车—MPV 对因同类无加成被 top-3 截掉。
3. **掩码贴零不等于接触**：GrabCut 掩码受阴影/外溢影响，两辆停放车辆、正常驶过另一车道的
   SUV、出租车旁的行人都能出现 `gap=0`。
4. **仅偏航被当成碰撞后证据**：正常转弯/变道也会 `yaw_change`，旧门禁据此把车—车“驶过”
   确认成碰撞。
5. **无效测量被提升为碰撞**：测量 `invalid` 时旧逻辑按模型口供默认登记 collision，38.8s
   因此出现高置信度“疑似碰撞”。

### 4.2 修复

| 层 | 修改 | 文件 |
|---|---|---|
| P1/P2 | 新增 `GapTrigger.MOTION_SPIKE`：L0 突变 ≥2.0 且模型判 normal 时只允许 escalate，模型不得否决 | `models/candidate.py`、`pipeline/p1_sweep.py`、`pipeline/p2_focus.py` |
| 配对 | 动态接触优先（窗内从分离收敛到贴近）、运动责任（静止车旁走过的行人不算）、接地点高度差、接触时刻框间隙 ≤6px | `perception/features.py`、`perception/geometry.py`、`perception/motion.py` |
| 接触 | 冲击必须建立在真实接近 + 同一地平面 + 框贴近之上；接近速度 <10px/s 视为蠕行 | `perception/contact.py` |
| 决策 | 碰撞必须有强碰撞后证据（急减速/停止/倒地/抛洒物）；仅偏航按险情；无接近过程/接地点不一致按正常 | `perception/decision.py`、`models/evidence.py` |
| 报告 | confirmed 事件的“一句话结论”以测量为准；无效测量置信度上限 0.50；机位以 P0 场景路由为准 | `pipeline/p6_report.py`、`pipeline/report_narrative.py`、`pipeline/p5_annotate.py` |

### 4.3 验证（模型盲跑：`StubLLMClient(always_miss=True)` 让 P1/P2/P3 全部判正常）

| 项 | 结果 |
|---|---|
| 候选 | 2.5–7.5s（L0 2.56）、17.5–32.1s（L0 3.40）、36.1–42.6s（L0 3.86） |
| 5s 事件 | `confirmed_collision`；窗口 1.5–8.5s；接触估计 3.92s；gap_min 0.0px；冲击 true；碰撞后证据 deceleration + stop + yaw；置信度 0.98 |
| 截图 | 证据帧 `f_0005_00s.jpg`（候选窗中点）可见白色 MPV 撞上灰色轿车 |
| 20s 候选 | `near_miss`（gap 0，仅偏航，无强碰撞后证据）——按险情登记，不冒充碰撞 |
| 38s 候选 | `near_miss / suspected`（测量无效：身份不可分；置信度上限 0.50） |
| 误报门禁 | `quality_gates.confirmed_with_invalid_measurement=0`、`confirmed_collision_without_post_cue=0` |

测试：`ruff check src tests`、`pytest tests/unit tests/contract`、`pytest tests/integration` 全部通过；
`python web/tools/smoke.py` 15 页零控制台报错。

### 4.4 仍需诚实登记的局限

- 当前生产回退仍是 YOLOX-S COCO 6 类，D-FINE 11 类权重未就位；小目标/遮挡场景的召回上限受此限制。
- 接触时刻估计 3.92s 早于视觉接触（约 4.8–5.0s）：掩码/减速曲线在低分辨率下会提前；
  报告把区间与截图并列，接触时刻标注为估计值。
- 20s/38s 两个低等级险情仍进入报告，需人工复核；真实 60 段独立基准（T080）尚未执行。

## 5. 固定机位回归二：jilin 报告写成“机动车—行人碰撞”（2026-10-21 晚）

**现象**：用户重新跑同一段 jilin 视频后，报告写的是
`疑似道路交通事故 · 机动车—行人碰撞（形态待定）；待 L4 定量确认`（窗口 5.0–12.0s，测量无效）。
真实情况是**一辆行驶中的白色 MPV 撞上停在路边的灰色轿车**，应为机动车—机动车碰撞。

### 5.1 根因

1. **当事方来自模型文本，而不是测量对象**：`_match_party` 先扫描事件文本与实体描述，
   “行人”在词表里排在“机动车—机动车”之前；画面右侧确实有一个旁观行人，于是两车碰撞
   被改写成“机动车—行人碰撞”。测量轨迹对 `[car, car]` 完全没有参与分类。
2. **模型候选窗从撞击后开始**：模型命中的窗口合并为 5.0–12.0s，真实接触在 ~4.33s；
   P1 又把与之重叠的 L0 免费候选（1.5–8.5s）直接丢弃，导致 L4 只看得到两车停着，
   看不到“从分离到贴合”的接近过程，测量判无效。
3. **轨迹坐标系不一致**：检测在 640px 工作帧上跑，但 `RoadUserTrack.bbox` 按契约应是
   源视频像素（1280px）；旧代码没有换算。接触分析再按 `width/profile.width` 缩放，
   GrabCut 掩码切到了错误位置；HUD 框位也随之偏到左上。这个 bug 同时让摩托车正样本
   的框间隙从 6.8px 变成 3.4px，掩盖了阈值问题。
4. **配对仍是“框擦过”优先**：白 MPV 先驶过白色轿车（框间隙 3.67s 归零、轿车 4.25s 丢失），
   再撞上灰色轿车（4.33s）。旧排序把前者排第一，后者排在后面；两者同为 car，靠优先级
   平局时保留下错的一对。

### 5.2 修复

| 层 | 修改 | 文件 |
|---|---|---|
| P1 | 模型候选与 L0 突变窗重叠时，向前补最多半个窗的接近上下文（jilin：6–13s → 2.5–14s）；免费信号仍不桥接远距离模型命中 | `pipeline/p1_sweep.py` |
| 配对 | 接触发生在共同可见窗末尾（<1.0s）且随后目标消失的配对降权：没有碰撞后证据，无法与“驶过擦框”区分 | `perception/features.py` |
| 坐标 | `tracks_to_models` 把检测帧框换算成源视频像素；跨候选复用的轨迹按帧号去重、按时间排序，契约不再因重识别点乱序而崩 | `perception/mot.py`、`perception/engine.py` |
| 接触 | 接触时刻优先取**框间隙首次归零**（jilin 4.333s），不再被提前的最大减速度带偏；框接触容差 6px→12px（摩托车/骑手框在撞击瞬间常留几像素）；单帧掩码归零但框间隙已确认时也按冲击处理 | `perception/contact.py` |
| 分类 | 当事方优先由测量轨迹对决定（`pair_labels`：car/car → 机动车—机动车）；只有无测量时才回退文本关键词；实体描述按轨迹类别过滤，旁观行人不进入当事方 | `models/evidence.py`、`pipeline/p4_measure.py`、`scenario/taxonomy.py` |
| 结论 | 新增运动关系：双方均为机动车且接触前一方行驶、一方静止时，写“行驶车辆 × 静止/停放车辆”；轨迹太短则留空，不猜 | `perception/motion.py`、`scenario/taxonomy.py` |
| 证据帧 | 有可靠接触时刻时取「起点 / 接触 / 终点」，不再固定取区间中点（前补后中点会落在碰撞后静止画面） | `pipeline/p5_annotate.py`、`pipeline/orchestrator.py` |

### 5.3 验证（真实感知 + 桩模型，候选来自模型命中窗 6–13s）

| 项 | 结果 |
|---|---|
| P1 候选 | 2.5–14.0s（模型窗 6–13s 前补，承接 L0 免费窗 1.5–8.5s） |
| L4 轨迹对 | `[1, 8]`，均为 car；track 1 静止（灰色轿车），track 8 行驶（白色 MPV） |
| 测量 | `valid`；gap_min 0.0px；冲击 true；碰撞后证据 yaw_change + deceleration + stop |
| 接触时刻 | 4.333s（框间隙首次归零） |
| 决策 | `confirmed_collision`，置信度 0.974 |
| 合同结论 | `道路交通事故 · 机动车—机动车碰撞（形态待定；行驶车辆 × 静止/停放车辆）` |
| 过错分类 | 不再出现“机动车—行人”；旁观行人文本/实体不改变当事方 |
| 证据帧 | 2.50s / 4.33s / 14.00s；4.33s 帧可见白色 MPV 与灰色轿车的侧面接触 |
| 质量门禁 | `confirmed=1`、`confirmed_with_invalid_measurement=0`、`confirmed_collision_without_post_cue=0` |

测试：`ruff check src tests`、`pytest tests/unit tests/contract`、`pytest tests/integration`、
`python web/tools/smoke.py` 全部通过。

### 5.4 仍需诚实登记的局限

- 5.3 的完整管线验证使用桩模型（sweep/审问/裁决均为脚本响应），真实网关下的模型措辞
  仍需用户重跑平台任务确认；分类逻辑本身已与模型文本解耦。
- 事故形态仍是“形态待定”：测量能证明接触与运动关系，但不能仅凭像素判定追尾/侧面/刮擦；
  需要 ROI 裁决或人工复核。
- 16.5–33s 的候选在桩模型“一律裁决碰撞”的设置下仍以疑似碰撞出现；真实模型若判未接触，
  应落为险情。该候选的配对与运动关系已按测量填写，不再冒充已确认事故。
- 生产检测器仍是 YOLOX-S COCO 6 类；D-FINE 11 类权重与 T080 真实 60 段基准仍未完成。

### 5.5 防复发护栏（已固化）

> 正式约束见 `spec.md` FR-041~047、SC-014/015；任务见 `tasks.md` T093~T100；数据结构见 `data-model.md` §4.1/§4.5/§4.6。

- **强突变覆盖不变量**：P1 合并/收窄后逐条检查强 L0 突变是否落在某个候选窗内；
  未覆盖的自动补 free 候选，并把 `spike_audit`（强突变数、修复前未覆盖数/时刻、
  修复后覆盖率）写入 `run_log.l0`。"模型窗截掉撞击前/后"从此会被机制修复并留下审计记录。
- **上下文扩展只认附近强突变**：模型窗向前/向后最多补半个窗，且必须有一个强突变
  （≥ `motion_escalate_min`）落在模型窗之外、前后一个窗以内。远处 21s 的强突变不得
  污染 8–13s 候选的 `motion_strength`。回归测试：
  `test_free_signal_does_not_bridge_distant_model_hits`、`test_model_window_extends_forward_to_cover_l0_context`。
- **坐标契约测试**：`tracks_to_models` 的工作帧→源像素换算有单测
  （`test_tracks_to_models_scales_workspace_boxes_to_source_pixels`），框位/掩码错位
  不再靠用户截图发现。
- **失败可审计**：每个事件保留测量轨迹对（`pair_labels`）、运动状态（`track_motion`）、
  无效原因与质量门禁；候选的升级/否决触发器与 `motion_strength` 写进 player package。

仍未固化的两项（下一轮）：

- 每个候选的 top-K 配对和每条 gate 的"实测值 vs 阈值"尚未全量落盘；目前只有最终测量
  notes。这会让"差 0.8px 被拒"仍需人工翻 `perception.json`。
- T080 分层基准未跑；阈值仍是 jilin/摩托车等少量视频校准的结果。没有基准之前，不再调阈值。

---

## 6. 2026-10-22 回归：撞固定物/翻车/追尾、P5 渲染与 HUD

### 6.1 P5 渲染失败（已复现并修复）

任务 `task_d5b0f8116046275c` 的 `engine.out` 明确记录：

```
标注视频渲染失败：ffmpeg 编码失败：height not divisible by 2 (960x561)
```

根因不是模型或测量，而是源视频 1232×720 → 960 宽时高度算出 561（奇数），
libx264 拒绝编码；P5 还把 0 字节 mp4 留在产物目录里。

修复（`p5_annotate.py`）：

- 输出宽高统一裁到偶数（561 → 560），x/y 分别换算，框位不再因缩放漂移；
- 编码失败删除 0 字节/半截输出，报告与时间线继续如实登记失败；
- 回归测试 `tests/integration/test_p5_render.py` 用 320×241 源视频验证输出为 320×240 且可解码。

**注意**：旧任务的 P5 失败记录不会自动重算；需要重新提交/重跑该任务才会生成新的标注视频。

### 6.2 AR HUD 低遮挡改造（已落地）

原 HUD 把时刻/帧、场景、实体长描述、事件徽标分散在四角，长实体描述会在左下角铺开，
遮挡路面与目标框。现改为**单一左下角面板**：

- 最大宽度 46% 画面、字号 10.5–11px；
- 只保留时刻/帧、场景、事件名/状态/等级、单行省略的实体描述；
- 测量目标说明与“无框/旧版轨迹”提示也收进同一面板；
- 顶部/右侧不再放浮层；目标框、间隙线与接触圈仍在视频坐标上绘制。

实机截图见 `specs/005-command-center/design/shots/web-analysis.png`（重跑 smoke 后更新）。

### 6.3 单方撞固定物（真实视频，感知层验证）

任务 `task_d5b0f8116046275c`（广西柳州高速，车辆撞中央隔离墩）：

- 旧结果：`near_miss / invalid`，配对是两辆无关车（gap 归零来自掩码/框重叠），
  `t_contact_est=null`，报告没有“撞固定物”。
- 新单轨迹检测（在真实 `perception.json` 轨迹上复算）：
  `track 6 (car)` 最大航向变化 **62.7°**、横向位移 **3.6×车宽**、
  轨迹覆盖 **1.0**、中位速度 22.6px/s → `impact_kind=barrier`，冲击时刻约 7.9s。
- 已接入 `p4_measure` 的 pair 缺失/无效兜底：写 `Measurement(method=single_track,
  verdict=collision, impact_kind=barrier, cues=[yaw_change, loss_of_control])`；
  taxonomy 据此写“机动车—固定物”，P5 允许“测量 + 帧”进入报告（不要求 VLM 原话）。
- **未完成**：没有用真实 VLM 重跑整条 P2–P6（会产生模型费用）；因此“报告正文已出现
  撞固定物”尚未在平台任务上复验。感知层与 taxonomy/P5 路径已由单测覆盖。

### 6.4 追尾/并排挤压的边界（重要诚实记录）

任务 `task_2363b34deab0d643`（高速多车，蓝色卡车与银色轿车并排挤压）：

- 第一版“间隙持续贴零”规则把 3.4s 的并排贴框判成 confirmed collision；逐帧查看
  3.4s 两车仍有可见间隔，5.6–6.2s 才发生挤压。该版本**已撤回**。
- 现规则：`sustained_contact` 只有在同车道前后车几何（横向重叠≥0.40、
  纵向中心错开≥0.30 倍较大框高）且 `impact_kind=rear_end` 时才计为强证据；
  并排挤压/正常超车最多 near_miss。`test_single_party.py` 覆盖两种 impact_kind。
- 该任务的现有轨迹几何是并排挤压，不是同车道追尾，因此不会 confirmed 为追尾；
  这不等于“没看到事故”，而是按可见几何保留疑似。用户描述的“前车急停被大卡追尾、
  小汽车被遮挡”需要对应任务 id/视频做同车道前后车验证；当前任务集里没有该正样本。

### 6.5 翻车（实现但缺真实正样本）

`single_party.py` 的翻车分支要求：中位速度≥10px/s、框纵横比变化≥45% 且翻转、
框高度塌缩到 <0.8 倍、并伴随速度骤降/停止。合成轨迹单测通过；当前任务集中没有
可确认的翻车正样本（`task_7a46...` 是车辆停靠路肩，不是翻车），因此**不能宣称
真实翻车召回已达标**。需要一条独立翻车视频加入验证集后再调阈值。

### 6.6 本轮回归

- `ruff check src tests` 全绿；
- `pytest tests/unit tests/contract -q` 全绿；
- `pytest tests/integration -q` 全绿（含新增 P5 奇数高度测试）；
- `python web/tools/smoke.py` 15 页零控制台报错、双语无缺翻。
