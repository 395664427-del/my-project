# Research: 交通事故端到端识别质量提升

**Date**: 2026-10-20 | **Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md)

本文件记录 008 的技术决策。约束来自宪法（本地信号先行、证据三元组、诚实降级、场景包边界、凭证纪律）与现有 P0–P6 骨架；所有新增能力必须可确定性单测、可在 CPU-only 下降级、不得把交通领域参数写进管线。

---

## D1. 场景路由：先判相机模式，再选测量方法

**Decision**

- P0 用确定性的相机运动分类器：
  - 对前 2–3 秒抽 6–10 帧，缩到 320px 灰度；
  - 计算相邻帧 Farneback 光流的中位幅值、`cv2.findHomography`（RANSAC）内点率、单应矩阵的旋转/尺度变化；
  - 中位幅值 < 1.5px 且内点率 > 0.6 → `fixed`；中位幅值 > 2.5px → `dashcam`/`moving`；单应随时间显著变化但中位幅值不稳定 → `ptz`；其余 → `unknown`。
- 场景类型（路口/高速/隧道/停车场）优先由 `--scene-route` 或场景包默认路由给出；允许在预算允许时用一次单帧 VLM 场景标注作为**弱先验**，但不得作为测量依据。
- 路由结果写入 `SceneProfile`，包含 `camera_mode`、`scene_type`、`day_night`、`lens`、`calibration_status`、`route_id`、`confidence`、`degraded`、`notes`。
- `unknown` 走通用路由：固定机位默认尝试标定，车载默认 scale-TTC；无法判定时 `degraded=true`，报告中明示。

**Rationale**

- 现有 `hazard._is_dashcam()` 只用光流中位幅值，且只服务抛洒物链路；碰撞链路没有路由，导致固定机位/车载/PTZ 共用一套阈值。
- 相机模式决定几何方法：固定机位可用地平面单应得到米制距离；车载只能做尺度-TTC/相对距离；PTZ/手持连相对尺度都不稳定。
- 场景类型决定检测分辨率、tiling、事件先验；先路由再花钱，符合 Principle II。

**Alternatives considered**

- 只靠 VLM 判场景：多一次调用、可能幻觉，且不能给出几何可用性；仅作为弱先验。
- 只靠人工配置：无法覆盖"千奇百怪"的批量素材；保留 `--scene-route` 作为覆盖手段。
- 训练专用场景分类器：需要额外数据/模型，收益低于确定性运动分类；暂不做。

---

## D2. 检测器：D-FINE-S ONNX 为主，YOLOX 只做兜底

**Decision**

- 主检测器：**D-FINE-S**（Apache 2.0）导出 ONNX，固定机位输入 960×960、车载 640×640；letterbox 保持比例；NMS 后处理。
  - 若上游导出/算子对 960 不稳定，回退 640 + 2×2 tiling；960 不是硬依赖，**远场有效分辨率**才是验收目标。
- 类别表 11 类：`person, rider, bicycle, e-bike, tricycle, motorcycle, car, van, truck, bus, fallen_person`。
- 首版权重策略：
  1. 先用 COCO 预训练 D-FINE-S 做车辆/行人/自行车/摩托车映射（COCO 无 e-bike/tricycle/fallen_person）；
  2. 用 EBD（西安电动车 1,257 张）、OnSiteVRU（同济 17,429 条中国 VRU 轨迹）与自有标注微调 11 类；
  3. 保留 COCO 映射作为权重缺失/微调未完成时的 fallback。
- 远场小目标：当候选目标的检测高度 < 40px（960 输入）或面积比 < 0.0005 时，对候选 ROI 做 2×2 重叠 tiling（每块 960，重叠 20%），NMS 合并；只对候选窗执行，不做全片 tiling。
- 备选检测器：DEIM-S（Apache 2.0；DEIMv2 的 DINOv3 权重有许可注意，商用选 HGNetv2）、RT-DETRv2（Apache 2.0，拥挤场景更强但更重）；YOLOX-S（现有，Apache 2.0）只做 CPU/模型缺失兜底。
- **不引入** YOLO11/YOLO26（AGPL，闭源商用需企业许可）作为默认。

**Rationale**

- D-FINE-S 约 10M 参数，ONNX/TensorRT 友好，小目标定位优于同量级 YOLO；Apache 2.0 可商用。
- 当前 COCO YOLOX-S 只有 car/motorcycle/bus/truck，且 `traffic.py` 还把 bicycle/person 过滤掉；类别表是漏检的第一因，换架构不如换类别与分辨率。
- 960 输入 + tiling 直接解决"远场骑手只剩十几像素"的问题；比全片 4K 解码便宜。

**Alternatives considered**

- YOLO11/26：生态好，但 AGPL 许可与"闭源平台"冲突；除非购买企业许可，不进入生产。
- RT-DETR：全局上下文强，但 19.9M 参数、延迟更高；作为拥挤路口备选。
- 开放词表检测（Grounding DINO 等）：可补长尾类别，但速度/许可/稳定性不适合主链路；用于离线标注/教师模型。
- 只提高现有 YOLOX 输入分辨率：类别表仍缺电动车/三轮车/倒地人员，收益有限。

---

## D3. 跟踪器：ByteTrack 风格全局跟踪，替代模板匹配

**Decision**

- 实现 `perception/mot.py`：Kalman 滤波（bbox 中心/尺度/速度）+ **两阶段关联**（高分检测先关联，低分检测补关联）+ **GMC**（`cv2.estimateAffinePartial2D` 估计背景全局运动，先补偿再算 IoU/距离）。
- 轨迹状态：`tentative → confirmed → lost → removed`；丢失缓冲 0.5–1.0s（按 fps 换算帧数）；丢失期用 Kalman 预测位置但**不把预测位置当检测证据**；重新出现时用「位置 + 颜色直方图 + 宽高比/面积」做轻量重识别。
- 每个视频一个 `TrackStore`：按时间顺序喂入候选区间（含 ±margin），跨候选窗保持同一 ID；丢失缓冲内恢复 → 保持原 ID；超过 `max_lost` → 新建 ID，但记录 `previous_track_id` 供事件关联；同一目标不得同时存在两个 active track。场景切换时重置，不跨切关联。
- 输出 `TrackQuality`：检测支持率、丢失帧数、身份稳定性（IoU/IoU 突变次数）、尺度一致性（面积比跳变次数）。
- 可选增强（Phase 4）：OSNet/ReID ONNX 嵌入；不在 v1 引入。

**Rationale**

- 当前 `signals/track.py` 是"每个候选窗重新播种 + 模板匹配 + 丢失冻结"：没有全局关联、丢失后不重检测、两个 track 可以落到同一辆车。白车误报与骑手丢 32/34 帧都是这个结构的直接后果。
- ByteTrack 在 MOT17 上 MOTA 接近 BoT-SORT，速度极高；GMC 解决车载/PTZ 的全局运动；本地实现不需要 torch/boxmot。
- 重识别先做轻量外观（颜色/尺寸/位置），足够处理短遮挡；OSNet 作为数据/算力允许时的升级。

**Alternatives considered**

- 继续模板匹配：已证明会身份切换/丢失，且无法给出 track 质量；只保留为模型缺失 fallback。
- 直接引入 BoxMOT/BoT-SORT 官方实现：依赖 torch/torchvision/ultralytics，重且许可复杂；算法思想自实现更可控。
- 纯 IoU 贪心（现有 `SimpleTracker`）：速度快，但遮挡/交叉时 ID switch 多；不满足测量有效性要求。

---

## D4. 几何：固定机位单应优先，车载 scale-TTC，暂不引入单目深度

**Decision**

- 固定机位：
  - 场景包提供 4+ 个地面控制点（归一化图像坐标 + 真实世界坐标，单位米）；`--calibration` 可注入；
  - `cv2.findHomography` 求地平面单应；重投影误差 > 5px 判标定无效；
  - 用 track 框底边中心映射到地面，得到米制位置；差分得到速度/加速度；由相对运动算 TTC/PET。
- 车载/移动相机：
  - 用 bbox 高度/宽度的尺度变化算 scale-TTC（`τ ≈ s / (ds/dt)`）；GMC 补偿自运动；
  - 只输出相对 TTC/接近速度，不输出绝对米制距离；报告中明确"相对测量"。
- 单目深度（Depth Anything V2 等）不在 v1：需要尺度校准、权重许可（仅 Small 为 Apache 2.0）、额外 GPU；scale-TTC 已能回答"是否快速接近"。
- 无法标定/补偿：`metric_valid=false`，像素接触仍可测，但报告写"无度量"，不得伪造米制距离。

**Rationale**

- 透视重叠的本质是 2D 外观无法区分"接触"与"有间隙"；地平面单应是固定监控的标准解法，能给出真实距离/速度/TTC。
- 车载没有固定地面控制点，scale-TTC 不需要标定，且对追尾/切入更稳健；深度模型引入的尺度误差在这个任务上不一定优于 scale-TTC。
- 现有 `gap_scan` 只有像素量；没有几何层，报告里的"px"无法解释为物理距离。

**Alternatives considered**

- 只用框间距：粗框误差常达几十像素，恰好是"接触与否"的尺度；已被白车案例证伪。
- 单目深度：Base/Large 权重 CC-BY-NC，商用受限；Small 精度有限；需要额外标定。作为 Phase 4 评估项。
- 人工标定每个机位：不可扩展；保留为默认模板 + 可选注入。

---

## D5. 接触验证：像素/掩码边界 + 身份可分性，不再用框间距

**Decision**

- 接触扫描：
  - 用 `signals/gap_scan.scan_gap` 的多行采样，沿两 track 框/掩码的接触法线方向取灰度剖面；
  - 掩码：**分别**对每个 track 框运行 `cv2.grabCut`（一个框做 probable foreground，框外扩一圈做 probable background），得到两个独立前景掩码；再把掩码外的像素置为背景后做扫描。不得把两个框一起丢进一次 GrabCut——那会把两车合并成一团，恰好抹掉要测的间隙；
  - 只对 top-3 候选对、接触前后 3–5 帧执行；输出 `gap_min`、`gap_end`、退化标记（`no_content`/`low_contrast`/`band_empty`）。
- 身份可分性门（测量前）：
  - 两 track 的框/掩码 IoU 连续 2 帧 > 0.5 → `identity_not_distinct`，测量无效；
  - 同一 track 的框面积单帧跳变 > 3× → `scale_jump`，测量无效；
  - 任一 track 检测支持率 < 70% → `insufficient_track_coverage`，测量无效或降为疑似。
- 碰撞后证据（至少一项）：
  - 纵向减速度 > 3 m/s² 或速度下降 > 20%（米制可用时）；像素域用位移曲线冲击型转折；
  - 航向角变化 > 阈值（track 长轴/位移方向）；
  - bbox 长宽比从"高"变"宽" + 垂直速度突变（骑手/行人倒地）；
  - track 在接触后 0.5–1.5s 内停止/显著减速；
  - 抛洒物/碎片（运动前景团块）作为辅助，不作为唯一证据。
- 判定：
  - `contact`：`gap_min <= gap_zero_tol` 且持续 ≥2 帧，且至少一个碰撞后证据；
  - `near-miss`：TTC/PET 低于阈值或间隙收缩 ≥50%，但 `gap_min > tol`；
  - `measurement-invalid`：身份/覆盖/扫描退化/标定缺失导致无法判定；
  - 不得把 `gap_min=0`（框重叠）直接当接触；不得把退化扫描的 0 当接触。

**Rationale**

- 框间距的 0 只表示"框重叠"，不表示"物体接触"；白车超车误报正是框重叠 + 同一辆车。
- `scan_gap` 已实现像素边界扫描与退化标记，但当前 P4 未使用；接入它是零新模型、直接降低误报的改动。
- GrabCut 只对少量帧/少量候选运行，成本可控；SAM 2 需要 torch，暂不作为 v1 依赖。
- 身份可分性是比"间隙"更根本的检查：两个 track 落到同一物体时，任何间隙数值都无意义。

**Alternatives considered**

- 只用框间距：已证伪。
- 只用语义分割（SAM 2）：重、需 torch、许可需核对；作为 Phase 4 升级。
- 只用 VLM 判"碰没碰"：无像素测量、易幻觉；只做语义裁决。

---

## D6. 时序判据：确定性规则 v1，学习模型后置

**Decision**

- v1 用确定性规则 + 显式特征：
  - 每个 track-pair 在候选窗内构建时间序列：相对距离（米/像素）、TTC、PET、间隙、相对速度/加速度、航向变化、bbox 长宽比、track 质量；
  - 取**窗口最小间隙**而不是终点间隙（碰撞后可能分开）；
  - 决策顺序：先判 `measurement-invalid`（身份/覆盖/扫描退化），再判 `collision`（接触 + 碰撞后证据），再判 `near-miss`（TTC/收缩阈值），否则 `normal`；
  - `confidence` 不再取模板稳定度，而取 `min(track_coverage, identity_stability)` 再乘证据因子（碰撞后证据每项 +0.1，封顶 1.0）；`validity=invalid` 时 confidence=0；confirmed 门以 `validity` 为主，confidence 只做展示/排序；
  - 所有阈值来自场景包 `MeasureCriteria`/`thresholds`，不写死管线。
- v2（Phase 4）在规则到达天花板后，才评估 GBDT/逻辑回归/轻量 TCN；训练数据来自分层评测集与授权反馈；模型输出只做候选排序/类型辅助，不替代 `measurement-invalid` 门与证据三元组。

**Rationale**

- 规则可解释、可确定性单测、可在小数据下工作；当前失败是测量结构而非规则复杂度。
- 学习模型需要标注量与防过拟合；在 60–120 段基准建立前上线会重蹈"凭感觉"。
- 保留未来升级路径，但不在 v1 引入 scikit-learn/torch 依赖。

**Alternatives considered**

- 端到端视频分类/检测模型：只有 clip 级标签、定位差、数据偏置；不做主链路。
- 直接用 VLM verdict：无测量、易幻觉；只做语义裁决。
- 复杂概率模型：当前数据量不足，解释成本高。

---

## D7. VLM 裁决：原生 ROI 三连帧 + 测量表，top-K

**Decision**

- 只对 top-K（默认 3–5）候选调用强模型；输入：
  - 接触前 0.3–0.5s、接触时、接触后 0.3–0.5s 的 3 张 ROI 裁片；从原生像素裁出，单张宽 ≤640px（保持局部像素密度，不做整帧缩小）；
  - 1 张广角上下文（整帧缩到 640px，只用于场景语境；不用于测像素）；
  - 文本测量表：track 类别/ID、gap_min/end（px 与 m，若可用）、TTC/PET、速度/加速度、测量有效性、场景路由。
- 新提示词 `v-adjudicate@1.0`：要求输出 `verdict`（collision/near_miss/normal/suspected）、`entities`（方位+颜色+类别）、`dynamics`、`confidence`、`evidence_frames`；必须引用测量值与帧号。
- 解析复用 `pipeline/parse.py` 的结构化 JSON → 宽词表否定优先；解析失败/截断/低置信度 → 降级，不得写成"无事故"。
- VLM 只做语义/类型/实体裁决与叙述；接触判据以测量为准；冲突并列展示，VLM 不覆盖测量。

**Rationale**

- 当前 640px/45 帧整图，小骑手只剩十几像素；ROI 原生裁片才能让模型看清"人/车/接触"。
- 测量表让 VLM 的叙述有数值锚点，减少"看起来碰上了"的幻觉。
- top-K 控制成本；比全片逐帧调用便宜且更聚焦。

**Alternatives considered**

- 继续整图 45 帧：小目标看不清，且 token 成本高。
- VLM 直接判接触：无像素测量，和宪法 I 冲突。
- 不用 VLM：类型/实体/叙述质量下降，且现有报告依赖模型原话。

---

## D8. 长视频：二遍回扫 + 多候选保留

**Decision**

- `p0_profile.make_plan` 的 `two_pass` 真正执行：
  - 第一遍：现状（>60s：10s 窗/4s 步长/8fps；≤60s：5s/2s/10fps）；
  - 第二遍：取 L0 尖峰 top-N 与第一遍模型命中候选，在 ±3s 范围用 5s 窗/2s 步长/13fps/960px 回扫；
  - 预算不足时跳过第二遍，写 `second_pass_skipped` 降级记录。
- 候选合并：
  - 只合并时间重叠且实体/轨迹一致的候选；
  - 保留 top-3 不相交候选，不再"收窄到最强 L0 尖峰"而丢掉其他事件；
  - 多事件视频（jilin 双事件）分别输出。
- 场景切换：P1/P4 重置跟踪与背景模型，不跨切关联。

**Rationale**

- 当前 `two_pass=True` 只赋值未执行；长视频短碰撞容易被 8fps/10s 窗漏掉。
- `p1_sweep` 的收窄逻辑是为单事件设计的，多事件会丢 GT。
- 第二遍只对少量候选，成本可控。

**Alternatives considered**

- 全片高 fps/高分辨率：成本不可接受。
- 只靠 L0：短碰撞有尖峰，但无法区分事件类型/主体。
- 只靠第一遍：已实测漏检。

---

## D9. 评测：60–120 段分层集，分场景指标，硬负样本门禁

**Decision**

- 新建 `eval/bench/traffic_quality_v1/manifest.yaml`：
  - 6 类场景/相机组合：固定路口、固定高速、车载、夜间/低照度、鱼眼/PTZ、遮挡/小目标；
  - 总片段 ≥60（目标 60–120），正负均衡，硬负样本 ≥50%；
  - 每条含 `scene_type`、`camera_mode`、`visibility`、`hard_negative`、`gt_ref`、`video_uri`/`sha256`；
  - 视频放对象存储，清单进 git；不提交原始视频。
- GT 升 `gt_v3`：在 006 `GTEntry` 上增加 `scene_type`/`camera_mode`/`visibility`/`hard_negative`/`parties`/`measurement_contact`；gt_v2 只读保留。
- 指标在 006 六项基础上增加：
  - 分场景事件召回/误报/定位/类型；
  - `measurement_validity_rate`、`id_switch_count`、`confirmed_with_invalid_measurement`（必须为 0）；
  - 硬负样本 `confirmed_collision_count`（必须为 0）。
- 回归门禁：
  - 白车超车段 confirmed=0；
  - 摩托车—MPV confirmed 且 ±1s；
  - 旧 gt_v2 正样本不得从已检出转为漏检；
  - 对比表分场景呈现，不用总体均值掩盖弱场景。
- 复用 006 的 `SubprocessRunner`/`FixtureRunner`/配置指纹/基线；008 只加清单、GT 元数据、指标分组与报告表。

**Rationale**

- 5 段 gt_v2 无法支撑"千奇百怪"的泛化结论；分场景指标才能定位弱项。
- 硬负样本是误报控制的核心；只报总召回会奖励"多报"。
- 复用 006 避免第二套评测器。

**Alternatives considered**

- 只用公开数据集：域不匹配（车载为主、缺中国电动车/路口）。
- 合成数据：不能覆盖真实光照/遮挡/压缩。
- 只报总体准确率：掩盖弱场景与硬负样本。

---

## D10. 模型许可与供应链

**Decision**

- 生产候选：
  - D-FINE-S/M：Apache 2.0（代码与权重），ONNX 导出；
  - DEIM：Apache 2.0；DEIMv2 的 DINOv3 backbone 版本需逐权重核对，商用优先 HGNetv2；
  - RT-DETR：Apache 2.0；
  - ByteTrack/BoT-SORT/OC-SORT：MIT（算法思想自实现，保留 NOTICE）；
  - RTMPose/MMPose：Apache 2.0（Phase 4 可选）；
  - SAM 2：Apache 2.0（Phase 4 可选；SAM 3 为 gated/custom，不进入生产）；
  - ONNXRuntime：MIT。
- **不进入生产**：YOLO11/YOLO26（AGPL，除非企业许可）、Depth Anything V2 Base/Large（CC-BY-NC）、许可不明的“事故检测”权重。
- `var/models/manifest.yaml` 记录：id、version、path、sha256、license、source、input_size、class_map、hardware；报告只写模型 id/version/hash，不写路径凭证。
- 上线前法务复核；权重文件 gitignore，不提交。

**Rationale**

- 平台是闭源商业产品；AGPL/非商用权重会带来分发/合规风险。
- 清单化许可与 hash 让报告可复现、审计可追溯（Principle VI/VIII）。

**Alternatives considered**

- 直接用 Ultralytics YOLO 生态：部署方便但 AGPL；除非购买企业许可。
- 用非商用深度/分割权重：许可不允许商业使用。
- 不记录许可/版本：无法审计，回归不可复现。

---

## D11. 降级路径：模型/设备/标定/预算四类

**Decision**

- `--perception auto|on|off`：
  - `auto`：模型与 onnxruntime 可用则启用；否则回退 legacy（YOLOX 种子 + 模板跟踪 + 框间距），报告 `perception_degraded=true` 并写原因；
  - `on`：强制启用；不可用则明确失败/降级，不静默；
  - `off`：强制 legacy，用于对照实验。
- GPU 不可用：CPU 推理，降低采样 fps/输入（960→640），报告写设备与降级。
- 标定失败：`metric_valid=false`；像素接触 + 碰撞后证据仍可确认，但报告写"相对测量/无米制距离"；不得伪造距离。
- 接触扫描退化：`measurement-invalid`，事件 suspected，报告写具体退化标记。
- 预算不足：跳过第二遍/VLM 裁决/掩码，写 `skipped_due_to_budget`；不得把跳过写成"无事件"。
- 模型哈希不符/许可未批准：拒绝加载，按不可用降级。

**Rationale**

- 宪法 V：任何失败/跳过必须在产物中可见；不能把失败伪装成"未检出"。
- CPU-only 是开发/边缘场景的硬需求；不能因 GPU 缺失整个分析失败。
- 标定不是所有素材都有；无标定仍应能给出"像素接触 + 疑似/确认"的相对结论。

**Alternatives considered**

- 失败即终止：用户体验差，且丢失已有证据。
- 静默回退：报告不可信，违反宪法 V。
- 无标定也输出米制距离：伪造测量，绝对禁止。

---

## D12. 数据与训练：COCO 起步，中国路用户数据微调，主动学习

**Decision**

- 检测器训练：
  - 以 COCO 预训练 D-FINE-S 为起点；
  - 用 EBD（电动车，西安）、OnSiteVRU（中国 VRU 轨迹）与自有标注微调 11 类；
  - 硬负样本（超车、透视重叠、阴影、反光、空路、静止车）进入训练/回归；
  - 保留 holdout 场景，不用评测集调参。
- 主动学习：
  - 用户改判/误报标记经授权入库；
  - 每周挖 hard negative；
  - 用 VLM/SAM 3 离线做教师生成伪标签，人工复核后蒸馏到小模型；
  - 客户视频默认不训练；训练数据脱敏、按租户授权。
- 评测与训练分离：`traffic_quality_v1` 的 holdout 不进入训练。

**Rationale**

- COCO 缺 e-bike/tricycle/fallen_person；中国道路场景必须用本地数据。
- 公开事故数据集（DoTA/CADP/TAU-106K/Nexar/TUMTraf-Accid3nD）可做预训练/对照，但域不匹配，不能直接上线。
- 主动学习是把"千奇百怪"逐步收敛的唯一可持续方式。

**Alternatives considered**

- 零样本开放词表：长尾可用但速度/稳定性不足；只做离线教师。
- 只用公开数据：域不匹配，指标虚高。
- 用客户数据默认训练：隐私/租户隔离风险，禁止。

---

## D13. 事件/观影包 schema：加法升级，旧产物可读

**Decision**

- `event.schema.json` 升 v3（兼容 1.x/2.x）：
  - `Event` 增加 `scene`（SceneProfile 引用/快照）与 `perception`（PerceptionEvidence 引用）；
  - `Measurement` 增加 `validity`（valid/invalid/unknown）、`invalid_reason`、`track_ids`、`metric_gap_min_m`、`metric_gap_end_m`、`ttc_min_s`、`pet_s`、`post_impact_cue`；
  - `MeasurementVerdict` 增加 `invalid`（旧值不变）；
  - `confirmed` 规则：collision 需要 `verdict=collision` 且 `validity=valid`；near_miss 需要 `verdict=near_miss` 且 `validity=valid`；`invalid` 不得 confirmed。
- `player_package` 升 1.1：`LAYER_KEYS` 增加 `perception`；`PackageBoxTrack` 增加 `track_id`、`class`、`source`、`quality`；旧包缺该层时界面显示"待执行"。
- 旧事件/旧包读取：缺失字段用 `None`/空列表，报告写"未提供"；不得用默认值编造。
- 契约测试覆盖 v1/v2/v3 三版；`panoptes --version` 输出事件契约版本。

**Rationale**

- 001/003/005/006 已有消费者；大爆炸升级会破坏旧运行与前端。
- 加法字段能让新报告解释"为什么确认/为什么无效"，同时保留旧数据可读。
- `invalid` 是独立状态，不能映射成 `normal`（会把"没测到"伪装成"没碰撞"）。

**Alternatives considered**

- 直接升 v3 不兼容：旧运行/旧前端断裂。
- 把新字段塞进 `extensions`：结构化查询/校验困难，报告难以稳定消费。
- 用 `normal` 表示 invalid：语义错误，违反宪法 V。

---

## D14. 性能与成本：采样 + 级联 + top-K

**Decision**

- 检测采样 10–15 fps（场景包可调），不是 30fps 全帧；跟踪在同一采样序列上。
- 高分辨率/ tiling 只对候选窗；接触掩码只对 top-3 候选对；VLM 只对 top-3–5 候选。
- 预算估算（60s，1280×720）：
  - 检测 600–900 帧 @960：GPU 10–30s；CPU 2–5 min；
  - 跟踪/几何：秒级；
  - GrabCut/像素扫描：top-3 × 3–5 帧，秒级；
  - VLM：3–5 次调用（ROI 裁片），token 成本低于当前 8 次整图调用；
  - 端到端目标 ≤10 min，p95 ≤15 min。
- CPU-only：采样 5–8 fps、输入 640，报告写设备降级；仍可完成测量但召回/定位可能下降。
- 预算断路器不变；感知零 token，VLM 调用计入既有预算。

**Rationale**

- 事故是秒级事件，10–15 fps 足够捕捉接触前后；30fps 全帧检测成本翻倍但收益有限。
- 级联把重计算限制在候选；VLM top-K 控制 token。
- 与现有预算/载荷约束兼容。

**Alternatives considered**

- 30fps 全片检测：成本高、收益低。
- 6fps 全片：快速碰撞可能只有 1–2 帧，漏检。
- VLM 对每个候选调用：token 成本不可控。

---

## 决策汇总

| 编号 | 决策 | 主要替代方案（否决） |
|------|------|----------------------|
| D1 | 确定性相机运动 + 包默认场景路由 | VLM 场景分类、纯人工配置 |
| D2 | D-FINE-S ONNX 960 + 11 类 + tiling；YOLOX 兜底 | YOLO11/26（AGPL）、RT-DETR（重）、纯 YOLOX |
| D3 | ByteTrack 风格全局跟踪 + GMC + 轻量重识别 | 模板匹配、BoxMOT/torch、纯 IoU |
| D4 | 固定单应 + 车载 scale-TTC；暂不深度 | 框间距、单目深度、人工标定 |
| D5 | 像素/掩码扫描 + 身份可分性 + 碰撞后证据 | 框间距、SAM 2、VLM 判接触 |
| D6 | 确定性规则 v1；学习模型后置 | 端到端视频模型、VLM verdict |
| D7 | top-K 原生 ROI 三连帧 + 测量表 | 整图 45 帧、VLM 判接触、不用 VLM |
| D8 | 二遍回扫 + top-3 多候选 | 全片高 fps、只 L0、只第一遍 |
| D9 | 60–120 段分层集 + 分场景指标 + 硬负样本门禁 | 只用公开数据、合成数据、总体均值 |
| D10 | Apache/MIT 模型；AGPL/非商用不上生产 | Ultralytics 生态、非商用权重 |
| D11 | 模型/GPU/标定/预算四类显式降级 | 失败即终止、静默回退、伪造米制 |
| D12 | COCO 起步 + 中国路用户微调 + 主动学习 | 零样本开放词表、只用公开数据、客户数据默认训练 |
| D13 | 事件 v3/观影包 1.1 加法升级 | 大爆炸 v3、塞 extensions、invalid 当 normal |
| D14 | 10–15fps 采样 + 级联 + top-K | 30fps 全片、6fps 全片、每候选 VLM |
