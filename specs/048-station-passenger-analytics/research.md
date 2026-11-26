# Research: `048-station-passenger-analytics`

## R1. 从“单区闯入 + 车辆统计”到“A/B 门区转移 + 波次切分”的几何与门槛差异
- **历史实现痛点**：
  1. [`perception/zone.py`](../../src/panoptes/perception/zone.py) 与 `rail_intrusion` 的 `min_dwell_s` 分别为 `3.0s` / `1.0s`，目的在于监测异常逗留；而在站台屏蔽门前，正常行人跨过门线只需 `0.3–1.0s`。若沿用旧滞留门槛，上下车人数几乎全部丢失。
  2. [`zone_pipeline.py`](../../src/panoptes/pipeline/zone_pipeline.py#L28-L30) 早期区域规范化参考框假定 `1280×720`，而桌面 `videoTest` 22 段 LTA 素材全部为 `704×576`；必须以入库归一化的相对归一化多边形 `[0..1]`（或附带 `ref_width × ref_height` 自动重缩放）表达 `platform_buffer_A` 与 `train_door_B`。
  3. 2026-11-01 真实站厅实测（[`13-real-scene-test-2026-11-01.md`](../../docs/general-video-agent/13-real-scene-test-2026-11-01.md)）发现 YOLOX 通用检测在 `704×576` 下会把长椅低头坐姿行人误分为 `car`（进车辆台账）。
- **决策**：
  - 将通用“**双区有向转移（A↔B）** + **周期事件波次切分** + **左/右截尾停留时长**”抽成领域无关的纯测量算子（置于 [`src/panoptes/perception/`](../../src/panoptes/perception/)，不含站台/列车硬编码分支），所有门线 `cross_min_dwell_s=0.3`、候车门槛 `wait_min_dwell_s=5.0`、类别过滤与反例规则全部放在 `scenario/packs/station_passenger.py` + `scenario/playbooks/builtin/station_passenger.yaml` 中，遵循宪法 VII。
  - 在 `station_passenger` 包配置中强制禁用交通车辆计入统计，并对低自信度静态类车轮廓触发门面语义复核或排除掩码提示。

## R2. 截尾感知等待时长（Survival/Censoring-Aware Dwell Estimation）
- **观察**：30 分钟 DVR 片段在 `t=0` 时画面长椅与缓冲区已经有人在等候（开始时间未知 ⇒ 左截尾）；在 `t=1800s` 时依然站在门口等下一趟车的人离开时间未知（右截尾）；跨过 `300s` 冷建档分片边界的人若在 [`stitch_stage.py`](../../src/panoptes/catalog/stitch_stage.py) 成功维持匿名连续候选，则拼接成同一连贯等待段，否则标 `tracking_interrupted`。
- **决策**：
  - 严禁把“片尾刚出现 20 秒的人”和“完整等了 240 秒上车的人”混在一起直接除以总人数得“平均等待”；
  - 台账精确区分四态：`complete`（入区时间 > 片首裕度 且 通过上车/主动撤离结束）、`left_censored`、`right_censored`、`tracking_interrupted`；汇报分列 `complete` 的 `{mean_s, median_s, p90_s, max_s, count}` 与各截尾集合的数量及观测下界总和，确保可审计与零虚伪偏差。

## R3. 704×576 标清远景下的轨道级三态属性（男 / 女 / 无法判定）与隐私合规
- **物理与合规双约束**：
  - 参照本仓 [`constitution.md` v1.5.0 III](../../.specify/memory/constitution.md#L64-L66) 与伴随研究 [MetroGuard 003](file:///Users/jameswang/Desktop/MetroGuard/specs/003-station-behavior-semantics/spec.md#L9)：标清监控远处行人高度经常仅 `20–60 px`，强行二分类必然制造大量噪音甚至偏见。
  - **决策**：
    1. 测量层引入可选、离线、确定性、非生物识别的通用行人属性分类器适配（例如仅基于衣着轮廓与姿态特征的轻量级 ONNX/OpenVINO 行人属性小模型，权重不入 git、部署拉取、许可白名单审核，无权重时诚实输出 100% `undeterminable` + `attribute_model_unavailable`）；
    2. 按每条确认的 `stitched_group_id / tracklet` 挑选面积最大且未被遮挡的前 $K$（默认 5）张前景裁片聚合加权投票；若可用框高 `< min_box_height_px`（如 `56px`）或 `|p_male - p_female| < confidence_margin`，**强制判定 `undeterminable`**；
    3. 默认开启隐私保护门控 `demographics_enabled=false`；显式授权启用后也只产出匿名分布计数，**严禁生成个人身份 ID 或保留面部特征向量**。

## R4. 与 `047` 五级上下文 & `SkillUseRail` 的零改核融合
- **决策**：
  - 车站周期波次（列车到→开→关→离，结合 [`signals/train_presence.py`](../../src/panoptes/signals/) 免费信号提议 + [`train_verdict.py`](../../src/panoptes/scenario/packs/train_verdict.py) 现有双端反事实裁决）直接物化为 `047` 的 [`MacroSpineNode`](../047-long-video-tiered-context/data-model.md#12-macrospinenodev33-long_video_spine_nodes)（`node_kind="activity_wave"`）；
  - 面对开放问法（“第 3 波那么多人没上车是车满了吗？”），`SessionRuntimeAdapter` 通过 `SkillUseRail` 读取声明式 `station_passenger.yaml` 指导先查 L2 波次表再抓关门窗 L4 帧做四证据归因；
  - 若用户在前端改绘 A/B 门区或添加 `ignore_reflection` 玻璃反光排除多边形，直接触发 `047` `rule_only_from_l1`，重算波次和等待分布全程秒级完成且支持沉淀进 `SceneSkillBinding` 下次同机位复用。
