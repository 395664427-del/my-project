# Video Anomaly Analysis Report

> 九问百目 · Panoptes — A hundred eyes on every frame

- Scenario pack: `traffic@1.0`  |  Language: `en`  |  Model: `deepseek-v4.1-flash, qwen3.7-max`
- Video: `xichengzhihun_90s` — 90.00s / 25fps / 960×540
- Analyzed at: 2026-11-09T23:11:19

### Report basics

| Item | Value |
|---|---|
| Capture time | Not provided (no capture time in video metadata) |
| Location | Exact location unknown (no GPS/location metadata in the video) |
| Scene type | Road traffic |
| Camera view | Fixed camera |
| Environment & weather | Road/venue type not labelled; Weather/lighting not provided |
| Duration / FPS / resolution | 90.00s / 25fps / 960×540 |

> Basis: model continuous/window descriptions, not independently verified

Scene, surroundings and process descriptions come from raw model output or event rationale and are not independently verified; critical conclusions require human review.

---

## 1. Executive Summary

**At a glance**

> **Explicit conclusion: Road traffic accident risk · near conflict (party pending); no contact (5 event(s))**

| Item | Value |
|---|---|
| Verdict | Road traffic accident risk · near conflict (party pending); no contact (5 event(s)) |
| Judgement status | Suspected |
| Consequence class | No contact or loss observed in the video; on the available footage this is not a traffic accident. Casualties/property loss still require on-site verification |
| Classification basis | Accident form (collision/sideswipe/run-over/rollover, etc.) + parties (motor vehicle/non-motor vehicle/pedestrian); consequence class per Article 3 of the Road Traffic Accident Handling Procedures (property loss/injury/fatal) requires on-site verification; no liability determination |
| Checked scope | Collision, Scratch, Near miss, Abnormal stop, Illegal parking, Wrong-way driving, Spilled cargo, Road obstacle |
| Not detected | Collision, Scratch, Abnormal stop, Illegal parking, Wrong-way driving, Spilled cargo, Road obstacle |
| Key period | evt_001 00:05.50–00:12.40; evt_002 00:25.30–00:32.00; evt_003 01:02.50–01:08.35; evt_004 01:10.42–01:17.42; evt_005 01:23.59–01:30.00 |
| On-screen location | Exact location unknown (no GPS/location metadata in the video) |
| Evidence level | L4 quantitative measurement |
| Confidence | evt_001 0.50; evt_002 0.50; evt_003 0.50; evt_004 0.50; evt_005 0.50 |
| Events / near misses | 0 / 5 |
| Recommended action | Risky behaviour without contact (e.g. lane straddling, hard braking, rapid gap closure); recommend reviewing the traffic behaviour in this period. |

- **Overall assessment**: Suspected traffic accident/collision: the model/window output contains contact, rear-end impact, a strike, or impact clues such as airbag deployment/rapid stop, but L4 measurement did not confirm contact. The event is registered as a suspected collision and needs human review of the contact area and sequence.
- **Scene overview**: Road traffic (model continuous/window descriptions, not independently verified)
- **Surroundings**: No anchored entity available; Other surrounding objects and environment are not fully covered by structured evidence
- **Structured counts**: Detected 0 event(s), 5 near-miss(es) (Event/near-miss counts are conservative labels from L4 measurement and do not replace the overall assessment above.)

**One-line finding**

- **evt_001**: 测量结论：invalid（方法 template_fallback，冲击转折 False，最小间隙 0.0px，终点间隙 0.0px）；窗口动态：画面由暗转亮，出现残墙与植被，一深色行人从左侧入画走向远处，未见与其他目标间距突变。；ROI 裁决：画面中仅见石砌矮墙与植被，未见机动车、非机动车或行人等交通参与者，无法判定事故形态。 (00:05.50–00:12.40, Confidence 0.50, Suspected)
- **evt_002**: 测量结论：invalid（方法 template_fallback，冲击转折 False，最小间隙 0.0px，终点间隙 0.0px）；窗口动态：画面中央蓝衣行人沿土路向镜头走来，与左侧残墙间距平稳缩小，无接触突变；ROI 裁决：画面中仅见一名行人沿草地行走，未见与其他车辆或目标发生物理接触。 (00:25.30–00:32.00, Confidence 0.50, Suspected)
- **evt_003**: 测量结论：invalid（方法 template_fallback，冲击转折 False，最小间隙 0.0px，终点间隙 0.0px）；窗口动态：画面中仅见一名提篮女子，无其他关注对象，间距无变化趋势。；ROI 裁决：画面中仅见一名提篮女性行人，未见任何车辆或碰撞接触过程。 (01:02.50–01:08.35, Confidence 0.50, Suspected)
- **evt_004**: 测量结论：invalid（方法 template_fallback，冲击转折 False，最小间隙 0.0px，终点间隙 0.0px）；窗口动态：画面右侧白墙门口，深色行人走出后停步低头，与墙体间距无突变，无车辆参与。；ROI 裁决：行人手持物品从墙边走出，未见与其他目标发生物理接触。 (01:10.42–01:17.42, Confidence 0.50, Suspected)
- **evt_005**: 测量结论：invalid（方法 template_fallback，冲击转折 False，最小间隙 0.0px，终点间隙 0.0px）；窗口动态：画面右侧深色行人沿墙行走，与左侧树木及墙体间距保持稳定，无突变；ROI 裁决：画面中仅见一名骑行者驾驶深色摩托车沿残墙旁土路行驶，未见与其他车辆或行人发生接触。 (01:23.59–01:30.00, Confidence 0.50, Suspected)

## 2. Event Timeline

| # | Time | Type | On-screen location | Event nature | State / Confidence | Measurement validity |
|---|---|---|---|---|---|---|
| evt_001 | 00:05.50–00:12.40 | Road traffic accident risk · near conflict (party pending); no contact | — | Near-miss level (no contact) | Suspected / 0.50 | Measurement invalid（Insufficient track coverage） |
| evt_002 | 00:25.30–00:32.00 | Road traffic accident risk · near conflict (party pending); no contact | — | Near-miss level (no contact) | Suspected / 0.50 | Measurement invalid（Identity not distinct (two tracks on the same object)） |
| evt_003 | 01:02.50–01:08.35 | Road traffic accident risk · near conflict (party pending); no contact | — | Near-miss level (no contact) | Suspected / 0.50 | Measurement invalid（Identity not distinct (two tracks on the same object)） |
| evt_004 | 01:10.42–01:17.42 | Road traffic accident risk · near conflict (party pending); no contact | — | Near-miss level (no contact) | Suspected / 0.50 | Measurement invalid（Identity not distinct (two tracks on the same object)） |
| evt_005 | 01:23.59–01:30.00 | Road traffic accident risk · near conflict (party pending); no contact | — | Near-miss level (no contact) | Suspected / 0.50 | Measurement invalid（Identity not distinct (two tracks on the same object)） |

## 3. Per-Event Evidence Chains

### evt_001 · Road traffic accident risk · near conflict (party pending); no contact (00:05.50–00:12.40)

**One-line finding**

测量结论：invalid（方法 template_fallback，冲击转折 False，最小间隙 0.0px，终点间隙 0.0px）；窗口动态：画面由暗转亮，出现残墙与植被，一深色行人从左侧入画走向远处，未见与其他目标间距突变。；ROI 裁决：画面中仅见石砌矮墙与植被，未见机动车、非机动车或行人等交通参与者，无法判定事故形态。

**Time & location**

- Event time: **00:05.50–00:12.40**
- Location: On-screen location: No anchored entity available; exact geographic location unknown
- State: Suspected  |  Confidence: 0.50

**Scene description**

- Continuous view (full-clip temporal check): 测量结论：invalid（方法 template_fallback，冲击转折 False，最小间隙 0.0px，终点间隙 0.0px）；窗口动态：画面由暗转亮，出现残墙与植被，一深色行人从左侧入画走向远处，未见与其他目标间距突变。；ROI 裁决：画面中仅见石砌矮墙与植被，未见机动车、非机动车或行人等交通参与者，无法判定事故形态。
- Window view (candidate-window check): 画面由暗转亮，出现残墙与植被，一深色行人从左侧入画走向远处，未见与其他目标间距突变。；ROI 裁决：画面中仅见石砌矮墙与植被，未见机动车、非机动车或行人等交通参与者，无法判定事故形态。

**Surroundings**

Involved objects: No anchored entity available; 画面由暗转亮，出现残墙与植被，一深色行人从左侧入画走向远处，未见与其他目标间距突变。；ROI 裁决：画面中仅见石砌矮墙与植被，未见机动车、非机动车或行人等交通参与者，无法判定事故形态。; Other surrounding objects and environment are not fully covered by structured evidence

**Scene & calibration / Measurement validity**

| Item | Value |
|---|---|
| Scene & calibration | Fixed camera / Intersection |
| Calibration | Uncalibrated |
| Measurement validity | Measurement invalid |
| Invalid reason | Insufficient track coverage |
| Track IDs | 2, 4 |
| Pixel minimum gap | 0.0 px |
| Minimum TTC | 0.08 s |

> ⚠️ **Measurement invalid; contact cannot be determined** — This is not a 'no contact / no accident' finding. Reason: Insufficient track coverage. Human review recommended.

**Evidence frames**

![t=5.50s](frames/f_0005_50s.jpg)
![t=8.95s](frames/f_0008_95s.jpg)
![t=12.40s](frames/f_0012_40s.jpg)

**Evidence chain**

| Stage | Result | Basis |
|---|---|---|
| L4 quantitative measurement | `invalid`；Impact turn detected: No；Minimum gap (px): 0.0px；Final gap (px): 0.0px | `template_fallback` |
| Evidence completeness | 3 frames + Quantitative measurement + Model statements | L4 quantitative measurement |

**Qualitative analysis**

| Item | Value |
|---|---|
| Observed phenomenon | 测量结论：invalid（方法 template_fallback，冲击转折 False，最小间隙 0.0px，终点间隙 0.0px）；窗口动态：画面由暗转亮，出现残墙与植被，一深色行人从左侧入画走向远处，未见与其他目标间距突变。；ROI 裁决：画面中仅见石砌矮墙与植被，未见机动车、非机动车或行人等交通参与者，无法判定事故形态。 |
| Possible source | No explicit source from the model |
| Surroundings | Involved objects: No anchored entity available; 画面由暗转亮，出现残墙与植被，一深色行人从左侧入画走向远处，未见与其他目标间距突变。；ROI 裁决：画面中仅见石砌矮墙与植被，未见机动车、非机动车或行人等交通参与者，无法判定事故形态。; Other surrounding objects and environment are not fully covered by structured evidence |
| Large-model rationale | 画面由暗转亮，出现残墙与植被，一深色行人从左侧入画走向远处，未见与其他目标间距突变。；ROI 裁决：画面中仅见石砌矮墙与植被，未见机动车、非机动车或行人等交通参与者，无法判定事故形态。 |
| Event nature | Near-miss level (no contact) |
| Risk assessment | Impact must be assessed against the source video; this report does not determine liability. |

**Quantitative analysis**

| Metric | Value | Note |
|---|---|---|
| Method | `template_fallback` |  |
| Small-model engine | `perception` |  |
| Measurement targets | Two auto-selected targets, not bound to the event parties; gap values describe only these two targets |  |
| Event verdict | `invalid` |  |
| Minimum gap | 0.0px |  |
| Maximum gap | 215.2px |  |
| Measurement confidence | 0.00 |  |
| Event state | Suspected | L4 quantitative measurement |

**Original rationale**

> 测量结论：invalid（方法 template_fallback，冲击转折 False，最小间隙 0.0px，终点间隙 0.0px）; Review: 画面由暗转亮，出现残墙与植被，一深色行人从左侧入画走向远处，未见与其他目标间距突变。；ROI 裁决：画面中仅见石砌矮墙与植被，未见机动车、非机动车或行人等交通参与者，无法判定事故形态。

**Model statements**

> 画面中仅见石砌矮墙与植被，未见机动车、非机动车或行人等交通参与者，无法判定事故形态。（v-adjudicate@1.0, deepseek-v4.1-flash）

- ⚠️ 测量无效（insufficient_track_coverage）：不能判定是否接触，也不能写成“未接触/无事故”。
- ⚠️ L4 测量置信度 0.00 低于定型门槛 0.50（跟踪丢失较多）——事件保持疑似
- ⚠️ 本事件无可用的锚定实体描述（模型输出未满足「方位+颜色+类别」规范）——已按诚实降级处理，不作为可引用的实体结论
- ⚠️ 证据三元组不完整（缺 model_quotes）——本事件不进入报告正文，只在「已知局限」中登记

### evt_002 · Road traffic accident risk · near conflict (party pending); no contact (00:25.30–00:32.00)

**One-line finding**

测量结论：invalid（方法 template_fallback，冲击转折 False，最小间隙 0.0px，终点间隙 0.0px）；窗口动态：画面中央蓝衣行人沿土路向镜头走来，与左侧残墙间距平稳缩小，无接触突变；ROI 裁决：画面中仅见一名行人沿草地行走，未见与其他车辆或目标发生物理接触。

**Time & location**

- Event time: **00:25.30–00:32.00**
- Location: On-screen location: No anchored entity available; exact geographic location unknown
- State: Suspected  |  Confidence: 0.50

**Scene description**

- Continuous view (full-clip temporal check): 测量结论：invalid（方法 template_fallback，冲击转折 False，最小间隙 0.0px，终点间隙 0.0px）；窗口动态：画面中央蓝衣行人沿土路向镜头走来，与左侧残墙间距平稳缩小，无接触突变；ROI 裁决：画面中仅见一名行人沿草地行走，未见与其他车辆或目标发生物理接触。
- Window view (candidate-window check): 画面中央蓝衣行人沿土路向镜头走来，与左侧残墙间距平稳缩小，无接触突变；ROI 裁决：画面中仅见一名行人沿草地行走，未见与其他车辆或目标发生物理接触。

**Surroundings**

Involved objects: No anchored entity available; 画面中央蓝衣行人沿土路向镜头走来，与左侧残墙间距平稳缩小，无接触突变；ROI 裁决：画面中仅见一名行人沿草地行走，未见与其他车辆或目标发生物理接触。; Other surrounding objects and environment are not fully covered by structured evidence

**Scene & calibration / Measurement validity**

| Item | Value |
|---|---|
| Scene & calibration | Fixed camera / Intersection |
| Calibration | Uncalibrated |
| Measurement validity | Measurement invalid |
| Invalid reason | Identity not distinct (two tracks on the same object) |
| Track IDs | 8, 9 |
| Pixel minimum gap | 0.0 px |
| Minimum TTC | 0.08 s |

> ⚠️ **Measurement invalid; contact cannot be determined** — This is not a 'no contact / no accident' finding. Reason: Identity not distinct (two tracks on the same object). Human review recommended.

**Evidence frames**

![t=25.30s](frames/f_0025_30s.jpg)
![t=28.65s](frames/f_0028_65s.jpg)
![t=32.00s](frames/f_0032_00s.jpg)

**Evidence chain**

| Stage | Result | Basis |
|---|---|---|
| L4 quantitative measurement | `invalid`；Impact turn detected: No；Minimum gap (px): 0.0px；Final gap (px): 0.0px | `template_fallback` |
| Evidence completeness | 3 frames + Quantitative measurement + Model statements | L4 quantitative measurement |

**Qualitative analysis**

| Item | Value |
|---|---|
| Observed phenomenon | 测量结论：invalid（方法 template_fallback，冲击转折 False，最小间隙 0.0px，终点间隙 0.0px）；窗口动态：画面中央蓝衣行人沿土路向镜头走来，与左侧残墙间距平稳缩小，无接触突变；ROI 裁决：画面中仅见一名行人沿草地行走，未见与其他车辆或目标发生物理接触。 |
| Possible source | No explicit source from the model |
| Surroundings | Involved objects: No anchored entity available; 画面中央蓝衣行人沿土路向镜头走来，与左侧残墙间距平稳缩小，无接触突变；ROI 裁决：画面中仅见一名行人沿草地行走，未见与其他车辆或目标发生物理接触。; Other surrounding objects and environment are not fully covered by structured evidence |
| Large-model rationale | 画面中央蓝衣行人沿土路向镜头走来，与左侧残墙间距平稳缩小，无接触突变；ROI 裁决：画面中仅见一名行人沿草地行走，未见与其他车辆或目标发生物理接触。 |
| Event nature | Near-miss level (no contact) |
| Risk assessment | Impact must be assessed against the source video; this report does not determine liability. |

**Quantitative analysis**

| Metric | Value | Note |
|---|---|---|
| Method | `template_fallback` |  |
| Small-model engine | `perception` |  |
| Measurement targets | Two auto-selected targets, not bound to the event parties; gap values describe only these two targets |  |
| Event verdict | `invalid` |  |
| Minimum gap | 0.0px |  |
| Maximum gap | 20.0px |  |
| Measurement confidence | 0.00 |  |
| Event state | Suspected | L4 quantitative measurement |

**Original rationale**

> 测量结论：invalid（方法 template_fallback，冲击转折 False，最小间隙 0.0px，终点间隙 0.0px）; Review: 画面中央蓝衣行人沿土路向镜头走来，与左侧残墙间距平稳缩小，无接触突变；ROI 裁决：画面中仅见一名行人沿草地行走，未见与其他车辆或目标发生物理接触。

**Model statements**

> 画面中仅见一名行人沿草地行走，未见与其他车辆或目标发生物理接触。（v-adjudicate@1.0, deepseek-v4.1-flash）

- ⚠️ 测量无效（identity_not_distinct）：不能判定是否接触，也不能写成“未接触/无事故”。
- ⚠️ L4 测量置信度 0.00 低于定型门槛 0.50（跟踪丢失较多）——事件保持疑似
- ⚠️ 本事件无可用的锚定实体描述（模型输出未满足「方位+颜色+类别」规范）——已按诚实降级处理，不作为可引用的实体结论
- ⚠️ 证据三元组不完整（缺 model_quotes）——本事件不进入报告正文，只在「已知局限」中登记

### evt_003 · Road traffic accident risk · near conflict (party pending); no contact (01:02.50–01:08.35)

**One-line finding**

测量结论：invalid（方法 template_fallback，冲击转折 False，最小间隙 0.0px，终点间隙 0.0px）；窗口动态：画面中仅见一名提篮女子，无其他关注对象，间距无变化趋势。；ROI 裁决：画面中仅见一名提篮女性行人，未见任何车辆或碰撞接触过程。

**Time & location**

- Event time: **01:02.50–01:08.35**
- Location: On-screen location: No anchored entity available; exact geographic location unknown
- State: Suspected  |  Confidence: 0.50

**Scene description**

- Continuous view (full-clip temporal check): 测量结论：invalid（方法 template_fallback，冲击转折 False，最小间隙 0.0px，终点间隙 0.0px）；窗口动态：画面中仅见一名提篮女子，无其他关注对象，间距无变化趋势。；ROI 裁决：画面中仅见一名提篮女性行人，未见任何车辆或碰撞接触过程。
- Window view (candidate-window check): 画面中仅见一名提篮女子，无其他关注对象，间距无变化趋势。；ROI 裁决：画面中仅见一名提篮女性行人，未见任何车辆或碰撞接触过程。

**Surroundings**

Involved objects: No anchored entity available; 画面中仅见一名提篮女子，无其他关注对象，间距无变化趋势。；ROI 裁决：画面中仅见一名提篮女性行人，未见任何车辆或碰撞接触过程。; Other surrounding objects and environment are not fully covered by structured evidence

**Scene & calibration / Measurement validity**

| Item | Value |
|---|---|
| Scene & calibration | Fixed camera / Intersection |
| Calibration | Uncalibrated |
| Measurement validity | Measurement invalid |
| Invalid reason | Identity not distinct (two tracks on the same object) |
| Track IDs | 10, 11 |
| Pixel minimum gap | 0.0 px |

> ⚠️ **Measurement invalid; contact cannot be determined** — This is not a 'no contact / no accident' finding. Reason: Identity not distinct (two tracks on the same object). Human review recommended.

**Evidence frames**

![t=62.50s](frames/f_0062_50s.jpg)
![t=65.42s](frames/f_0065_42s.jpg)
![t=68.35s](frames/f_0068_35s.jpg)

**Evidence chain**

| Stage | Result | Basis |
|---|---|---|
| L4 quantitative measurement | `invalid`；Impact turn detected: No；Minimum gap (px): 0.0px；Final gap (px): 0.0px | `template_fallback` |
| Evidence completeness | 3 frames + Quantitative measurement + Model statements | L4 quantitative measurement |

**Qualitative analysis**

| Item | Value |
|---|---|
| Observed phenomenon | 测量结论：invalid（方法 template_fallback，冲击转折 False，最小间隙 0.0px，终点间隙 0.0px）；窗口动态：画面中仅见一名提篮女子，无其他关注对象，间距无变化趋势。；ROI 裁决：画面中仅见一名提篮女性行人，未见任何车辆或碰撞接触过程。 |
| Possible source | No explicit source from the model |
| Surroundings | Involved objects: No anchored entity available; 画面中仅见一名提篮女子，无其他关注对象，间距无变化趋势。；ROI 裁决：画面中仅见一名提篮女性行人，未见任何车辆或碰撞接触过程。; Other surrounding objects and environment are not fully covered by structured evidence |
| Large-model rationale | 画面中仅见一名提篮女子，无其他关注对象，间距无变化趋势。；ROI 裁决：画面中仅见一名提篮女性行人，未见任何车辆或碰撞接触过程。 |
| Event nature | Near-miss level (no contact) |
| Risk assessment | Impact must be assessed against the source video; this report does not determine liability. |

**Quantitative analysis**

| Metric | Value | Note |
|---|---|---|
| Method | `template_fallback` |  |
| Small-model engine | `perception` |  |
| Measurement targets | Two auto-selected targets, not bound to the event parties; gap values describe only these two targets |  |
| Event verdict | `invalid` |  |
| Minimum gap | 0.0px |  |
| Maximum gap | 0.0px |  |
| Measurement confidence | 0.00 |  |
| Event state | Suspected | L4 quantitative measurement |

**Original rationale**

> 测量结论：invalid（方法 template_fallback，冲击转折 False，最小间隙 0.0px，终点间隙 0.0px）; Review: 画面中仅见一名提篮女子，无其他关注对象，间距无变化趋势。；ROI 裁决：画面中仅见一名提篮女性行人，未见任何车辆或碰撞接触过程。

**Model statements**

> 画面中仅见一名提篮女性行人，未见任何车辆或碰撞接触过程。（v-adjudicate@1.0, deepseek-v4.1-flash）

- ⚠️ 测量无效（identity_not_distinct）：不能判定是否接触，也不能写成“未接触/无事故”。
- ⚠️ L4 测量置信度 0.00 低于定型门槛 0.50（跟踪丢失较多）——事件保持疑似
- ⚠️ 本事件无可用的锚定实体描述（模型输出未满足「方位+颜色+类别」规范）——已按诚实降级处理，不作为可引用的实体结论
- ⚠️ 证据三元组不完整（缺 model_quotes）——本事件不进入报告正文，只在「已知局限」中登记

### evt_004 · Road traffic accident risk · near conflict (party pending); no contact (01:10.42–01:17.42)

**One-line finding**

测量结论：invalid（方法 template_fallback，冲击转折 False，最小间隙 0.0px，终点间隙 0.0px）；窗口动态：画面右侧白墙门口，深色行人走出后停步低头，与墙体间距无突变，无车辆参与。；ROI 裁决：行人手持物品从墙边走出，未见与其他目标发生物理接触。

**Time & location**

- Event time: **01:10.42–01:17.42**
- Location: On-screen location: No anchored entity available; exact geographic location unknown
- State: Suspected  |  Confidence: 0.50

**Scene description**

- Continuous view (full-clip temporal check): 测量结论：invalid（方法 template_fallback，冲击转折 False，最小间隙 0.0px，终点间隙 0.0px）；窗口动态：画面右侧白墙门口，深色行人走出后停步低头，与墙体间距无突变，无车辆参与。；ROI 裁决：行人手持物品从墙边走出，未见与其他目标发生物理接触。
- Window view (candidate-window check): 画面右侧白墙门口，深色行人走出后停步低头，与墙体间距无突变，无车辆参与。；ROI 裁决：行人手持物品从墙边走出，未见与其他目标发生物理接触。

**Surroundings**

Involved objects: No anchored entity available; 画面右侧白墙门口，深色行人走出后停步低头，与墙体间距无突变，无车辆参与。；ROI 裁决：行人手持物品从墙边走出，未见与其他目标发生物理接触。; Other surrounding objects and environment are not fully covered by structured evidence

**Scene & calibration / Measurement validity**

| Item | Value |
|---|---|
| Scene & calibration | Fixed camera / Intersection |
| Calibration | Uncalibrated |
| Measurement validity | Measurement invalid |
| Invalid reason | Identity not distinct (two tracks on the same object) |
| Track IDs | 15, 17 |
| Pixel minimum gap | 0.0 px |
| Minimum TTC | 27.31 s |

> ⚠️ **Measurement invalid; contact cannot be determined** — This is not a 'no contact / no accident' finding. Reason: Identity not distinct (two tracks on the same object). Human review recommended.

**Evidence frames**

![t=70.42s](frames/f_0070_42s.jpg)
![t=73.92s](frames/f_0073_92s.jpg)
![t=77.42s](frames/f_0077_42s.jpg)

**Evidence chain**

| Stage | Result | Basis |
|---|---|---|
| L4 quantitative measurement | `invalid`；Impact turn detected: No；Minimum gap (px): 0.0px；Final gap (px): 0.0px | `template_fallback` |
| Evidence completeness | 3 frames + Quantitative measurement + Model statements | L4 quantitative measurement |

**Qualitative analysis**

| Item | Value |
|---|---|
| Observed phenomenon | 测量结论：invalid（方法 template_fallback，冲击转折 False，最小间隙 0.0px，终点间隙 0.0px）；窗口动态：画面右侧白墙门口，深色行人走出后停步低头，与墙体间距无突变，无车辆参与。；ROI 裁决：行人手持物品从墙边走出，未见与其他目标发生物理接触。 |
| Possible source | No explicit source from the model |
| Surroundings | Involved objects: No anchored entity available; 画面右侧白墙门口，深色行人走出后停步低头，与墙体间距无突变，无车辆参与。；ROI 裁决：行人手持物品从墙边走出，未见与其他目标发生物理接触。; Other surrounding objects and environment are not fully covered by structured evidence |
| Large-model rationale | 画面右侧白墙门口，深色行人走出后停步低头，与墙体间距无突变，无车辆参与。；ROI 裁决：行人手持物品从墙边走出，未见与其他目标发生物理接触。 |
| Event nature | Near-miss level (no contact) |
| Risk assessment | Impact must be assessed against the source video; this report does not determine liability. |

**Quantitative analysis**

| Metric | Value | Note |
|---|---|---|
| Method | `template_fallback` |  |
| Small-model engine | `perception` |  |
| Measurement targets | Two auto-selected targets, not bound to the event parties; gap values describe only these two targets |  |
| Event verdict | `invalid` |  |
| Minimum gap | 0.0px |  |
| Maximum gap | 0.0px |  |
| Measurement confidence | 0.00 |  |
| Event state | Suspected | L4 quantitative measurement |

**Original rationale**

> 测量结论：invalid（方法 template_fallback，冲击转折 False，最小间隙 0.0px，终点间隙 0.0px）; Review: 画面右侧白墙门口，深色行人走出后停步低头，与墙体间距无突变，无车辆参与。；ROI 裁决：行人手持物品从墙边走出，未见与其他目标发生物理接触。

**Model statements**

> 行人手持物品从墙边走出，未见与其他目标发生物理接触。（v-adjudicate@1.0, deepseek-v4.1-flash）

- ⚠️ 测量无效（identity_not_distinct）：不能判定是否接触，也不能写成“未接触/无事故”。
- ⚠️ L4 测量置信度 0.00 低于定型门槛 0.50（跟踪丢失较多）——事件保持疑似
- ⚠️ 本事件无可用的锚定实体描述（模型输出未满足「方位+颜色+类别」规范）——已按诚实降级处理，不作为可引用的实体结论
- ⚠️ 证据三元组不完整（缺 model_quotes）——本事件不进入报告正文，只在「已知局限」中登记

### evt_005 · Road traffic accident risk · near conflict (party pending); no contact (01:23.59–01:30.00)

**One-line finding**

测量结论：invalid（方法 template_fallback，冲击转折 False，最小间隙 0.0px，终点间隙 0.0px）；窗口动态：画面右侧深色行人沿墙行走，与左侧树木及墙体间距保持稳定，无突变；ROI 裁决：画面中仅见一名骑行者驾驶深色摩托车沿残墙旁土路行驶，未见与其他车辆或行人发生接触。

**Time & location**

- Event time: **01:23.59–01:30.00**
- Location: On-screen location: No anchored entity available; exact geographic location unknown
- State: Suspected  |  Confidence: 0.50

**Scene description**

- Continuous view (full-clip temporal check): 测量结论：invalid（方法 template_fallback，冲击转折 False，最小间隙 0.0px，终点间隙 0.0px）；窗口动态：画面右侧深色行人沿墙行走，与左侧树木及墙体间距保持稳定，无突变；ROI 裁决：画面中仅见一名骑行者驾驶深色摩托车沿残墙旁土路行驶，未见与其他车辆或行人发生接触。
- Window view (candidate-window check): 画面右侧深色行人沿墙行走，与左侧树木及墙体间距保持稳定，无突变；ROI 裁决：画面中仅见一名骑行者驾驶深色摩托车沿残墙旁土路行驶，未见与其他车辆或行人发生接触。

**Surroundings**

Involved objects: No anchored entity available; 画面右侧深色行人沿墙行走，与左侧树木及墙体间距保持稳定，无突变；ROI 裁决：画面中仅见一名骑行者驾驶深色摩托车沿残墙旁土路行驶，未见与其他车辆或行人发生接触。; Other surrounding objects and environment are not fully covered by structured evidence

**Scene & calibration / Measurement validity**

| Item | Value |
|---|---|
| Scene & calibration | Fixed camera / Intersection |
| Calibration | Uncalibrated |
| Measurement validity | Measurement invalid |
| Invalid reason | Identity not distinct (two tracks on the same object) |
| Track IDs | 18, 19 |
| Pixel minimum gap | 0.0 px |
| Minimum TTC | 7.04 s |

> ⚠️ **Measurement invalid; contact cannot be determined** — This is not a 'no contact / no accident' finding. Reason: Identity not distinct (two tracks on the same object). Human review recommended.

**Evidence frames**

![t=83.59s](frames/f_0083_59s.jpg)
![t=86.80s](frames/f_0086_80s.jpg)
![t=89.96s](frames/f_0089_96s.jpg)

**Evidence chain**

| Stage | Result | Basis |
|---|---|---|
| L4 quantitative measurement | `invalid`；Impact turn detected: No；Minimum gap (px): 0.0px；Final gap (px): 0.0px | `template_fallback` |
| Evidence completeness | 3 frames + Quantitative measurement + Model statements | L4 quantitative measurement |

**Qualitative analysis**

| Item | Value |
|---|---|
| Observed phenomenon | 测量结论：invalid（方法 template_fallback，冲击转折 False，最小间隙 0.0px，终点间隙 0.0px）；窗口动态：画面右侧深色行人沿墙行走，与左侧树木及墙体间距保持稳定，无突变；ROI 裁决：画面中仅见一名骑行者驾驶深色摩托车沿残墙旁土路行驶，未见与其他车辆或行人发生接触。 |
| Possible source | No explicit source from the model |
| Surroundings | Involved objects: No anchored entity available; 画面右侧深色行人沿墙行走，与左侧树木及墙体间距保持稳定，无突变；ROI 裁决：画面中仅见一名骑行者驾驶深色摩托车沿残墙旁土路行驶，未见与其他车辆或行人发生接触。; Other surrounding objects and environment are not fully covered by structured evidence |
| Large-model rationale | 画面右侧深色行人沿墙行走，与左侧树木及墙体间距保持稳定，无突变；ROI 裁决：画面中仅见一名骑行者驾驶深色摩托车沿残墙旁土路行驶，未见与其他车辆或行人发生接触。 |
| Event nature | Near-miss level (no contact) |
| Risk assessment | Impact must be assessed against the source video; this report does not determine liability. |

**Quantitative analysis**

| Metric | Value | Note |
|---|---|---|
| Method | `template_fallback` |  |
| Small-model engine | `perception` |  |
| Measurement targets | Two auto-selected targets, not bound to the event parties; gap values describe only these two targets |  |
| Event verdict | `invalid` |  |
| Minimum gap | 0.0px |  |
| Maximum gap | 0.0px |  |
| Measurement confidence | 0.00 |  |
| Event state | Suspected | L4 quantitative measurement |

**Original rationale**

> 测量结论：invalid（方法 template_fallback，冲击转折 False，最小间隙 0.0px，终点间隙 0.0px）; Review: 画面右侧深色行人沿墙行走，与左侧树木及墙体间距保持稳定，无突变；ROI 裁决：画面中仅见一名骑行者驾驶深色摩托车沿残墙旁土路行驶，未见与其他车辆或行人发生接触。

**Model statements**

> 画面中仅见一名骑行者驾驶深色摩托车沿残墙旁土路行驶，未见与其他车辆或行人发生接触。（v-adjudicate@1.0, deepseek-v4.1-flash）

- ⚠️ 测量无效（identity_not_distinct）：不能判定是否接触，也不能写成“未接触/无事故”。
- ⚠️ L4 测量置信度 0.00 低于定型门槛 0.50（跟踪丢失较多）——事件保持疑似
- ⚠️ 本事件无可用的锚定实体描述（模型输出未满足「方位+颜色+类别」规范）——已按诚实降级处理，不作为可引用的实体结论
- ⚠️ 证据三元组不完整（缺 model_quotes）——本事件不进入报告正文，只在「已知局限」中登记

## 4. Known Limitations

- 伪影嫌疑：t=9.0s 极强帧间突变（z=7.6），可能是镜头被遮挡或剧变
- 源分辨率不足（960x540），放大受源上限约束
- 源分辨率 960x540 低于 720p：聚焦阶段应提高放大倍数
- 额度（60 次）低于 P0 预算估计（66 次）：已按降级链下调参数，成本下降但召回可能受损——报告已记录
- Event evt_001 is marked suspected only — quantitative measurement incomplete
- Event evt_002 is marked suspected only — quantitative measurement incomplete
- Event evt_003 is marked suspected only — quantitative measurement incomplete
- Event evt_004 is marked suspected only — quantitative measurement incomplete
- Event evt_005 is marked suspected only — quantitative measurement incomplete
- evt_001: This is not a 'no contact / no accident' finding. Reason: Insufficient track coverage. Human review recommended.
- evt_002: This is not a 'no contact / no accident' finding. Reason: Identity not distinct (two tracks on the same object). Human review recommended.
- evt_003: This is not a 'no contact / no accident' finding. Reason: Identity not distinct (two tracks on the same object). Human review recommended.
- evt_004: This is not a 'no contact / no accident' finding. Reason: Identity not distinct (two tracks on the same object). Human review recommended.
- evt_005: This is not a 'no contact / no accident' finding. Reason: Identity not distinct (two tracks on the same object). Human review recommended.
- Stage P3 was not executed (budget)

### Control windows & false-positive baseline

- False-positive baseline: 0.00 (2 negative control windows)
- Positive control passed: 未通过 / failed
- 以初筛命中窗（0.0-5.0s）作为「代理阳性对照」（无外部真值时的替代，非真值对照），用聚焦审问配置复跑：未复现命中 → 该档配置有效性存疑，本次「未检出」结论需谨慎

## 5. Parameters & Cost

| Item | Value |
|---|---|
| Scene & calibration | Fixed camera / Intersection / Uncalibrated |
| Window parameters | window=5s / stride=2s / fps=10 / width=640px |
| Prompt versions | `v-adjudicate@1.0`, `v-gap@1.1`, `v-sweep@1.0` |
| Model calls | 60 / 60 |
| Input tokens | 140498 / 600000 |
| Output tokens | 3963 |
| Cached windows | 2 |
| End-to-end time | 295.0s |
| Sum of measured stages | 292.1s |

> The stage sum only covers registered stages; end-to-end is the engine wall clock, including startup, rendering and artifact writes that are not split into stages.

**Stage durations**

| Stage | Seconds |
|---|---|
| Window sweep | 39.73s |
| Focused review | 22.18s |
| Temporal check & quantitative measurement | 212.06s |
| Event solidification | 9.53s |
| AR annotation render | 8.49s |
| Report generation | 0.10s |

**Degradation log**

- [reduce_fps] fps=10 -> fps=6 (reason: 预算超限（调用次数或输入 token 触顶）)
- [grow_window] window=5s -> window=8s (reason: 预算超限（调用次数或输入 token 触顶）)
- [drop_continuity] P3=on -> P3=off (reason: 预算超限（调用次数或输入 token 触顶）)

## 6. Human Review Recommendations

| Priority | Time window | Event | What to verify |
|---|---|---|---|
| High | 00:05.50–00:12.40 | evt_001 · Road traffic accident risk · near conflict (party pending); no contact | Review the event window and check whether the model description matches the video. |
| High | 00:25.30–00:32.00 | evt_002 · Road traffic accident risk · near conflict (party pending); no contact | Review the event window and check whether the model description matches the video. |
| High | 01:02.50–01:08.35 | evt_003 · Road traffic accident risk · near conflict (party pending); no contact | Review the event window and check whether the model description matches the video. |
| High | 01:10.42–01:17.42 | evt_004 · Road traffic accident risk · near conflict (party pending); no contact | Review the event window and check whether the model description matches the video. |
| High | 01:23.59–01:30.00 | evt_005 · Road traffic accident risk · near conflict (party pending); no contact | Review the event window and check whether the model description matches the video. |
| Routine | Full clip | — | Review the event window and check whether the model description matches the video. |

> ⚠️ This report provides preliminary leads for human review only and does not constitute any determination of liability.
